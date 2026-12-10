"""车间草稿本的两个来源：ERP 直读、已导入的生产任务单 PDF，都归一成 `model.ShopTask`（2026-12-02）。零 Qt。

- `from_erp(session, 订单号)`：排单的人用他自己的 ERP 账号读（读法与字段映射全在 `bll/erp_api/tasks.py`，这里只把它交回的
  归一 dict 装进 `ShopTask`）。**读不出照抛 `ErpError`**，不交回空——车间那边拿「没有」当任务单被撤了。
  订单不在（`missing`）、没审到生效（`not_placed`）是 `ErpOrder.state`，不是异常。
  `order_uid` 是 ERP 订单内码：ERP 会把删掉的单号再发给别的新单，号一样、内码不一样就是另一张单。
  字段 2026-12-02 用一位营运的 ERP 账号在真 ERP 上探过（见 `tasks.py` 文件头）。行上的流程卡号由 `tasks` 照流程卡对好
  （`flow_cards`，三位序），这里用逗号连成一格——与 ERP 打出来的任务单 PDF 上印的一样（一张张列全，不写成「001-005」）。
- `from_pdf(conn, …)`：已经导进库的任务单 PDF（`task_sheets` 一页一行、`task_lines`）。
  同一个任务单号在同一份文件里的几页并成一张（行照页序接起来，备注取非空的那几页接起来）；同一个任务单号有几份文件时
  取最新导入的那一份（`files.created_at`，再按编号）。`order_uid` 是 `local:<orders.id>`（没挂单是 `local:0`）、
  `finished` 恒是 None（PDF 上读不出走没走完流程）。没有任务单号的页不是一张能下发的任务单，不交。

两个来源的口径（别退回去）
------------------------
- 一个数都不编：数字读不出是 None、字是空串，没读到的格记进 `ShopTask.missing`（任务单的格写字段名，
  行里的格写 `rows[第几行].字段名`，行从 1 数）。
- ERP 的 `Length` 是宽、`Width` 是高——这一步在 `tasks.FIELD_MAP` 里对好了，这里照字段名抄。
- 行的面积是**这一行的合计**。PDF 那一路库里存的是每片面积（解析时除过数量、留两位），这里乘回数量——
  和原件上印的合计可能差在第二位小数（原件 441.13、60 片，库里每片 7.35，乘回来是 441）；有一样缺就是 None。
- 图号只从这一行的加工要求里读（`refs.refs_in`）；行键最后由 `model.assign_row_keys` 给。
- 类里没有价格：ERP 那边单价金额读回来就丢了，任务单 PDF 上本来就不印价。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from bll.shop import model, refs

#: 任务单上这几格空着就记进 `missing`（备注、质量等级本来就常常空着，不算）
_TASK_CELLS = ("customer", "project", "product", "flow", "delivery_date", "packaging")
#: 行上这几格读不出就记进 `missing`
_ROW_CELLS = ("width_mm", "height_mm", "qty", "area_m2")
#: `IN (…)` 一次最多多少个（老 SQLite 的上限是 999）
_IN_CHUNK = 900
#: 分单序最大到几（一到两位）
_MAX_SEQ = 99


@dataclass
class ErpOrder:
    """一张订单在 ERP 里读到的任务单。`state` 同 `bll/erp_api/tasks.py` 的那三个：`ok`（读到了，也可能一张都没有）/
    `missing`（ERP 说没有这张订单）/ `not_placed`（订单在、没审到生效，任务单不存在）。"""

    order_no: str = ""
    state: str = "ok"
    order_uid: str = ""
    tasks: list = field(default_factory=list)          # list[model.ShopTask]
    said: str = ""


def _text(value) -> str:
    return str(value).strip() if value is not None else ""


def _number(value):
    """数原样留着（int / float）；不是数的一律 None。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if value == value and value not in (float("inf"), float("-inf")) else None


def _whole(value):
    number = _number(value)
    return int(number) if number is not None and float(number).is_integer() else None


def _missing(task: model.ShopTask) -> list:
    """这张任务单没读到的格。"""
    out = [name for name in _TASK_CELLS if not getattr(task, name)]
    if not task.rows:
        out.append("rows")
    for index, row in enumerate(task.rows, 1):
        out.extend(f"rows[{index}].{name}" for name in _ROW_CELLS if getattr(row, name) is None)
    return out


def _finish(task: model.ShopTask) -> model.ShopTask:
    for row in task.rows:
        row.drawing_refs = refs.refs_in(row.process_req)
    model.assign_row_keys(task.rows)
    task.missing = _missing(task)
    return task


# ---------------------------------------------------------------- ERP

def _erp_task(got: dict, order_no: str, order_uid: str) -> model.ShopTask:
    finished = got.get("finished")
    progress = got.get("step_progress")
    task = model.ShopTask(
        task_no=model.norm_task_no(got.get("task_no")) or model.clean_no(got.get("task_no")),
        order_no=order_no,
        order_uid=_text(order_uid) or _text(got.get("order_uid")),
        erp_uid=_text(got.get("erp_uid")),
        customer=_text(got.get("customer")),
        project=_text(got.get("project")),
        product=_text(got.get("product")),
        flow=[_text(step) for step in (got.get("flow") or []) if _text(step)],
        delivery_date=_text(got.get("delivery_date")),
        packaging=_text(got.get("packaging")),
        quality=_text(got.get("quality")),
        remark=_text(got.get("remark")),
        source=model.SOURCE_ERP,
        finished=finished if isinstance(finished, bool) else None,
        step_progress=dict(progress) if isinstance(progress, dict) else {},
    )
    for row in got.get("rows") or ():
        if not isinstance(row, dict):
            continue
        task.rows.append(model.TaskRow(
            seq=_whole(row.get("seq")), glass_no=_text(row.get("glass_no")),
            width_mm=_number(row.get("width_mm")), height_mm=_number(row.get("height_mm")),
            qty=_whole(row.get("qty")), area_m2=_number(row.get("area_m2")),
            process_req=_text(row.get("process_req")),
            flow_card_text=_text(row.get("flow_card_text")) or ",".join(_text(c) for c in row.get("flow_cards") or ()),
            line_uid=_text(row.get("line_uid"))))
    return _finish(task)


def from_erp(session, order_no) -> ErpOrder:
    """用这次 ERP 会话读一张订单的全部生产任务单。读不出抛 `ErpError`（不交回空）。"""
    from bll.erp_api import tasks as erp_tasks

    read = erp_tasks.read_order(session, order_no)
    no = model.clean_no(read.order_no or order_no)
    out = ErpOrder(order_no=no, state=read.state, order_uid=_text(read.order_uid), said=read.said)
    out.tasks = [_erp_task(got, no, out.order_uid) for got in read.tasks]
    return out


# ---------------------------------------------------------------- 已导入的任务单 PDF

_SHEET_SQL = (
    "SELECT ts.id AS id, ts.order_id AS order_id, ts.file_id AS file_id, ts.page_no AS page_no,"
    " ts.task_no AS task_no, ts.quality_grade AS quality_grade, ts.customer AS customer,"
    " ts.project_name AS project_name, ts.delivery_date AS delivery_date, ts.packaging AS packaging,"
    " ts.product_name AS product_name, ts.process_flow_json AS process_flow_json, ts.remark_raw AS remark_raw,"
    " f.created_at AS file_at, o.order_no AS order_no"
    " FROM task_sheets ts LEFT JOIN files f ON f.id = ts.file_id LEFT JOIN orders o ON o.id = ts.order_id"
)
_LINE_COLUMNS = "task_sheet_id, seq, glass_no, width_mm, height_mm, qty, area_m2, process_req, flow_card"


def _holes(n: int) -> str:
    return ",".join("?" * int(n))


def _task_variants(task_no: str) -> list:
    """一个任务单号在库里可能的几种写法：原样、规范的 `订单号.序`、序补成两位的（`.1` 与 `.01` 是同一张）。"""
    raw = model.clean_no(task_no)
    out = [raw] if raw else []
    norm = model.norm_task_no(raw)
    if norm:
        order, _dot, seq = norm.rpartition(".")
        for text in (norm, f"{order}.{int(seq):02d}"):
            if text not in out:
                out.append(text)
    return out


def _order_variants(order_no: str) -> list:
    """一张订单名下的任务单号能长成的样子：`订单号.1` … `订单号.99`，外加 `.01` … `.09`（不用 LIKE）。"""
    order = model.clean_no(order_no)
    if not order:
        return []
    out = [f"{order}.{n}" for n in range(1, _MAX_SEQ + 1)]
    out += [f"{order}.{n:02d}" for n in range(1, 10)]
    return out


def _flow_of(text) -> list:
    try:
        got = json.loads(text or "[]")
    except (TypeError, ValueError):
        return []
    return [_text(step) for step in got if _text(step)] if isinstance(got, list) else []


def _row_area(per_piece, qty):
    """这一行的面积合计 = 每片 × 数量；有一样缺就是 None。"""
    per, count = _number(per_piece), _whole(qty)
    if per is None or count is None:
        return None
    return round(per * count, 4)


def _pdf_task(key: str, pages: list, lines: dict) -> model.ShopTask:
    """同一份文件里同一个任务单号的几页 → 一张任务单。"""
    def first(column: str) -> str:
        return next((_text(page[column]) for page in pages if _text(page[column])), "")

    order_id = next((page["order_id"] for page in pages if page["order_id"] is not None), None)
    norm = model.norm_task_no(key)
    remarks: list = []
    for page in pages:
        remark = _text(page["remark_raw"])
        if remark and remark not in remarks:
            remarks.append(remark)
    task = model.ShopTask(
        task_no=norm or key,
        order_no=model.split_no(norm)[0] if norm else model.clean_no(first("order_no")),
        order_uid=f"local:{int(order_id) if order_id is not None else 0}",
        customer=first("customer"), project=first("project_name"), product=first("product_name"),
        flow=next((flow for flow in (_flow_of(page["process_flow_json"]) for page in pages) if flow), []),
        delivery_date=first("delivery_date"), packaging=first("packaging"), quality=first("quality_grade"),
        remark="\n".join(remarks), source=model.SOURCE_PDF, finished=None)
    for page in pages:
        for line in lines.get(int(page["id"]), ()):
            task.rows.append(model.TaskRow(
                seq=_whole(line["seq"]), glass_no=_text(line["glass_no"]),
                width_mm=_number(line["width_mm"]), height_mm=_number(line["height_mm"]), qty=_whole(line["qty"]),
                area_m2=_row_area(line["area_m2"], line["qty"]), process_req=_text(line["process_req"]),
                flow_card_text=_text(line["flow_card"])))
    return _finish(task)


def from_pdf(conn, *, order_id=None, order_no: str = "", task_no: str = "") -> list:
    """已导入的任务单 PDF → `list[ShopTask]`（照订单号、分单序排）。三个条件都不给 = 库里全部。
    `order_id`：挂在这一单上的；`order_no`：任务单号是「这个订单号.序」的，或挂在订单号是它的那一单上的；`task_no`：这一张。"""
    where, params = [], []
    if order_id is not None:
        where.append("ts.order_id = ?")
        params.append(int(order_id))
    if _text(order_no):
        names = _order_variants(order_no)
        where.append(f"(ts.task_no IN ({_holes(len(names))}) OR o.order_no = ?)")
        params += names + [model.clean_no(order_no)]
    if _text(task_no):
        names = _task_variants(task_no)
        where.append(f"ts.task_no IN ({_holes(len(names))})")
        params += names
    sql = _SHEET_SQL + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY ts.task_no, ts.page_no, ts.id"
    pages = conn.execute(sql, params).fetchall()

    lines: dict = {}
    ids = [int(page["id"]) for page in pages]
    for start in range(0, len(ids), _IN_CHUNK):
        part = ids[start:start + _IN_CHUNK]
        for line in conn.execute(
                f"SELECT {_LINE_COLUMNS} FROM task_lines WHERE task_sheet_id IN ({_holes(len(part))}) ORDER BY id",
                part):
            lines.setdefault(int(line["task_sheet_id"]), []).append(line)

    # 任务单号 → {文件编号: [页…]}
    by_task: dict = {}
    for page in pages:
        key = model.norm_task_no(page["task_no"]) or model.clean_no(page["task_no"])
        if not key:
            continue
        by_task.setdefault(key, {}).setdefault(page["file_id"], []).append(page)

    out: list = []
    for key, files in by_task.items():
        def newest(file_id, files=files):
            return (_text(files[file_id][0]["file_at"]), -1 if file_id is None else int(file_id))

        chosen = files[max(files, key=newest)]
        chosen = sorted(chosen, key=lambda p: (p["page_no"] is None, p["page_no"] or 0, int(p["id"])))
        out.append(_pdf_task(key, chosen, lines))
    return sorted(out, key=lambda t: (t.order_no, model.task_seq(t.task_no), t.task_no))
