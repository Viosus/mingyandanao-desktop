"""单据导出：料单 / 提料分单（下车间版）/ 任务单 → xlsx 或 CSV。

价格口径（两道闸，别混）：
1. **视图属性**：提料分单是"下车间版"，按定义就不含单价与金额——不论谁导出、什么权限，
   一律不出价格列（真实业务里分单就是把带价料单删掉单价列做出来的）；
2. **账号权限**：带价版要求账号能看价格（bll.auth.service.can_see_price）；单机模式缺省可见。
调用方要显式指定 with_price，本模块不替调用方猜。

Excel 惯例（公司踩坑，见 CLAUDE.md 铁律 8）：
- 颜色值必须 8 位（FF 前缀），否则 WPS 渲染成透明；
- 列分组必须设 max_outline=1，否则 WPS/Excel 判文件损坏；
- openpyxl 不可用时降级 CSV（utf-8-sig，Excel/WPS 打开中文不乱码）。
"""

from __future__ import annotations

import csv
import io
import json
import sqlite3
from pathlib import Path

from bll import clock

# 表头底色与字色（8 位 ARGB；工控绿黑的表头绿）
_HEADER_FILL = "FF0C1422"
_HEADER_FONT = "FF53E7A6"

_MATERIAL_COLUMNS_PRICED = (
    ("seq", "序号"), ("glass_no", "玻璃编号"), ("product_config", "玻璃配置"),
    ("width_mm", "宽度W(mm)"), ("height_mm", "高度H(mm)"), ("qty", "数量(块)"),
    ("piece_area_m2", "单件面积(m2)"), ("total_area_m2", "总面积(m2)"),
    ("unit_price", "单价"), ("drawing_no", "玻璃加工图编号"),
    ("frame_drawing_no", "副框加工图编号"), ("remark", "备注"),
)
# 下车间版：删掉单价列（与真实提料分单一致）
_MATERIAL_COLUMNS_PLAIN = tuple(
    c for c in _MATERIAL_COLUMNS_PRICED if c[0] != "unit_price"
)


def export_root() -> Path:
    """导出目录 = `<data_root>/exports`，**不可配**。

    **全项目唯一的导出目录真值源**——`bll/exports_docx.py` 与格式页都调这个函数。
    2026-08-29 之前 exports_docx 里另写了一份同样的逻辑，改设置只会对一半导出生效。
    2026-09-15 起 `paths.yaml` 的 `export_root` 整项删掉（用户「指向本地目录的配置全不留」）：
    导出产物登记进 files 并上云，交付页按 file_id 从云端取，这个目录只是写文件那一刻的落点，
    没有理由让人把它指到别处（2026-09-12 实见两份导出物因目录被改到 data_root 之外而永远补传不上）。
    """
    from bll.config import data_path      # 数据盘只认这一处（2026-10-04），延迟 import 好让隔离换得到

    out = data_path("exports")
    out.mkdir(parents=True, exist_ok=True)
    return out


def doc_file_name(kind: str, customer, project, suffix: str = ".xlsx", fallback: str = "", *,
                  layout: str = "", order_no="") -> Path:
    """合同、订单、订货明细缺省的产物名。

    2026-11-14 起照「AI 规矩」里「文件起名」那一类的规则起（`bll/naming.py`，程序执行的规则 `file_name`；锦绣前程的合同是
    「两位年月日 + 需方全称」）；这一种单据没有那类规则时照缺省的样子 `<北京时间 yyyymmdd><客户><项目><合同 / 订单 / 订货明细>`
    （2026-11-05 写死的那一种，行为一字不变）。客户、项目没有就不写那一截，两样都没有时那两块空着
    （2026-11-21 用户「没有客户和项目就空着，不要自己脑补」）；撞名接「_2」（`fresh_path`）。`layout` 不给就照 `kind` 的叫法认是哪一种单据
    （`naming.KIND_LAYOUT`）。"""
    from bll import naming

    stem = naming.doc_stem(kind, customer, project, fallback=fallback, layout=layout, order_no=order_no)
    return fresh_path(export_root() / f"{stem}{suffix}")


def fresh_path(path: Path | str) -> Path:
    """缺省产物名撞上已有的文件时接「_2」「_3」……，绝不盖掉一份已经出过的产物（2026-10-23 放行审）。

    缺省名是「单据_客户_订单号_秒级时间」：几份委外单拆开出（同一家客户、都没订单号）的几份合同在同一秒里落盘，
    原先后一份把前一份整份盖掉，档案里两条记录指着同一个文件。只给程序自己起的缺省名用，调用方点名的路径照原样写。"""
    p = Path(path)
    if not p.exists():
        return p
    n = 2
    while True:
        cand = p.with_name(f"{p.stem}_{n}{p.suffix}")
        if not cand.exists():
            return cand
        n += 1


def _stamp() -> str:
    return clock.stamp()


def export_material_list(
    conn: sqlite3.Connection,
    *,
    with_price: bool,
    material_list_id: int | None = None,
    out_path: str | Path | None = None,
) -> Path:
    """导出料单。with_price=False 即下车间提料分单（无单价列）。

    with_price=True 时调用方必须已确认账号有看价权限（本模块不做鉴权，只忠实执行）。
    """
    columns = _MATERIAL_COLUMNS_PRICED if with_price else _MATERIAL_COLUMNS_PLAIN
    sql = (
        "SELECT sheet_name, " + ", ".join(c[0] for c in columns) +
        " FROM material_lines"
    )
    from bll.auth import limits

    # 只看标过「信息收集完全」的文件夹的账号（2026-10-20）：只导挂在已确认的单上的料单
    sql += (" WHERE material_list_id IN (SELECT id FROM material_lists WHERE 1 = 1"
            + limits.order_id_clause("order_id") + ")")
    params: list = []
    if material_list_id is not None:
        sql += " AND material_list_id = ?"
        params.append(material_list_id)
    sql += " ORDER BY id"
    rows = [dict(r) for r in conn.execute(sql, params)]
    if not rows:
        raise ValueError("库里没有料单明细可导出")

    kind = "料单带单价" if with_price else "提料单-分单"
    if out_path is None:
        out_path = export_root() / f"{kind}_{_stamp()}.xlsx"
    written = _write_sheets(rows, columns, Path(out_path), title=kind,
                            footers=material_notes(conn, material_list_id))
    # 登记进档案，交付阶段才可能 done（见 stores.register_export 头部）。
    # order_id 只在**能唯一确定**时才填：导出可能混了多单的料单行，猜错了会把
    # 别人的交付算到这一单头上（铁律 3）。
    from bll.store.stores import register_export

    register_export(conn, written,
                    order_id=_sole_order_of_material(conn, material_list_id))
    return written


def _sole_order_of_material(conn: sqlite3.Connection,
                            material_list_id: int | None) -> int | None:
    """这次料单导出属于哪一单。只有恰好一个非空 order_id 时才给，否则 None。"""
    if material_list_id is not None:
        row = conn.execute("SELECT order_id FROM material_lists WHERE id = ?",
                           (material_list_id,)).fetchone()
        return int(row["order_id"]) if row and row["order_id"] is not None else None
    ids = {r[0] for r in conn.execute(
        "SELECT DISTINCT ml.order_id FROM material_lines l"
        " JOIN material_lists ml ON ml.id = l.material_list_id")}
    ids.discard(None)
    return int(next(iter(ids))) if len(ids) == 1 else None


def material_notes(conn: sqlite3.Connection,
                   material_list_id: int | None = None) -> dict[str, list[str]]:
    """取料单的**表尾备注**，按工作表分组。

    为什么单独一个函数（用户反馈第 19 条）：表尾备注里有
    「待现场复尺、尺寸无误后方可下单!」这种**下生产的闸门条件**，
    真实的提料分单就把它印在每张表的表尾。导出漏了它，车间就看不到。
    逐行的 `remark` 列是另一回事（源文件里本来就大多为空，不编）。
    """
    sql = "SELECT notes_json FROM material_lists"
    params: list = []
    if material_list_id is not None:
        sql += " WHERE id = ?"
        params.append(material_list_id)
    out: dict[str, list[str]] = {}
    for row in conn.execute(sql, params):
        raw = str(row["notes_json"] or "").strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            continue          # 坏 JSON 不该拦住导出
        if not isinstance(data, dict):
            continue
        for sheet_name, notes in data.items():
            bucket = out.setdefault(str(sheet_name), [])
            for note in notes or []:
                if str(note) not in bucket:
                    bucket.append(str(note))
    return out


#: 任务单单头列（导出任务单与导出台账共用）。
#: **2026-10-23 只用订单号**（用户「把合同号和任务单号都弃用，只用订单号」）：不再有「任务单号」一列，
#: 第一列是**订单号**（挂着的那一单的订单号；没挂单时取任务单号去掉分单序，`order_ops.normalize_order_no`），
#: 一单分几张任务单时靠「分单序」（任务单号末尾 `.n` 的那个数，这一张单据上印着的数据）分得开。
#: `order_no` / `split` 两列不在库里，由 `_task_sheet_tables` 算出来；SELECT 只取库里有的列（`_TS_DB_COLUMNS`）
_TS_HEAD_COLUMNS = (
    ("order_no", "订单号"), ("split", "分单序"), ("quality_grade", "质量等级"), ("customer", "客户名称"),
    ("project_name", "项目名称"), ("salesman", "业务员"), ("order_date", "制单日期"),
    ("delivery_date", "交货日期"), ("packaging", "包装方式"),
    ("product_name", "产品名称"), ("total_qty", "数量"), ("total_area_m2", "面积㎡"),
    ("process_flow", "工艺流程"), ("remark_raw", "备注/加工要求"),
)
#: 单头列里不是库里的列（算出来的）
_TS_DERIVED = frozenset({"order_no", "split", "process_flow"})
#: 任务单明细列：逐片的加工要求（`process_req`）以前完全不导。头两列同单头（订单号 + 分单序），连得回是哪一张
_TS_LINE_COLUMNS = (
    ("order_no", "订单号"), ("split", "分单序"), ("seq", "订序"), ("glass_no", "楼层编号"),
    ("width_mm", "宽(mm)"), ("height_mm", "高(mm)"), ("qty", "数量"),
    ("area_m2", "面积㎡"), ("perimeter_m", "周长m"),
    ("process_req", "加工要求"), ("flow_card", "流程卡"),
)
#: 订单头列（台账导出用；**没有金额列**——台账走接单页，不分权限）。2026-10-23 起第一列是订单号
_ORDER_COLUMNS = (
    ("order_no", "订单号"), ("customer", "客户名称"), ("project_name", "项目名称"),
    ("status", "状态"), ("order_date", "下单日期"), ("delivery_date", "交货日期"),
    ("created_at", "入库时间"),
)


def _split_of(task_no) -> str:
    """任务单号末尾的分单序（`JX260801004.2` → `2`）；没有就空串。是单据上印着的数据，不是号。"""
    import re

    got = re.search(r"\.(\d+)\s*$", str(task_no or ""))
    return got.group(1) if got else ""


def _sheet_order_no(task_no, linked: str) -> str:
    """一张任务单的订单号：挂着的那一单的订单号优先；没挂单时任务单号去掉分单序后是订单号的形态就用它；
    都没有写「未提供」（铁律 3）。"""
    from bll.store import order_ops

    if str(linked or "").strip():
        return str(linked).strip()
    no = order_ops.normalize_order_no(task_no)
    return no if order_ops.is_order_no(no) else order_ops.NO_ORDER_NO


def _task_sheet_tables(conn: sqlite3.Connection, where: str,
                       params: list) -> tuple[list[dict], list[dict]]:
    """任务单单头 + 明细行。`where` 形如 " WHERE ..."（可空）。"""
    select = ", ".join(c[0] for c in _TS_HEAD_COLUMNS if c[0] not in _TS_DERIVED)
    rows = [dict(r) for r in conn.execute(
        f"SELECT id, order_id, task_no, process_flow_json, {select}"
        f" FROM task_sheets{where} ORDER BY task_no",
        params)]
    linked = _linked_order_nos(conn, {r.get("order_id") for r in rows})
    by_id: dict[int, dict] = {}
    for row in rows:
        row["sheet_name"] = "任务单"
        row["process_flow"] = _flow_text(row.pop("process_flow_json", ""))
        row["order_no"] = _sheet_order_no(row.get("task_no"), linked.get(row.get("order_id"), ""))
        row["split"] = _split_of(row.get("task_no"))
        by_id[int(row["id"])] = row

    ids = [r["id"] for r in rows]
    lines: list[dict] = []
    for chunk in _chunks(ids, 400):        # SQLite 变量数有上限，分批取
        holes = ",".join("?" * len(chunk))
        lines += [dict(r) for r in conn.execute(
            "SELECT l.task_sheet_id, t.task_no, l.seq, l.glass_no, l.width_mm, l.height_mm, l.qty,"
            " l.area_m2, l.perimeter_m, l.process_req, l.flow_card"
            " FROM task_lines l JOIN task_sheets t ON t.id = l.task_sheet_id"
            f" WHERE l.task_sheet_id IN ({holes}) ORDER BY t.task_no, l.seq", chunk)]
    for line in lines:
        head = by_id.get(int(line.get("task_sheet_id") or 0)) or {}
        line["order_no"] = head.get("order_no") or _sheet_order_no(line.get("task_no"), "")
        line["split"] = head.get("split") if head else _split_of(line.get("task_no"))
    return rows, lines


def _linked_order_nos(conn: sqlite3.Connection, order_ids) -> dict:
    """{order_id: 那一单的订单号}（没号的不在里面）。"""
    ids = sorted(int(i) for i in order_ids if i is not None)
    out: dict = {}
    for chunk in _chunks(ids, 400):
        holes = ",".join("?" * len(chunk))
        for r in conn.execute(f"SELECT id, order_no FROM orders WHERE id IN ({holes})", chunk):
            no = str(r["order_no"] or "").strip()
            if no:
                out[int(r["id"])] = no
    return out


def _sole_order_of_rows(rows: list[dict]) -> int | None:
    """380 张任务单来自 77 个客户：只有这些行恰好同属一单时才给 order_id。"""
    oids = {r.get("order_id") for r in rows}
    oids.discard(None)
    return int(next(iter(oids))) if len(oids) == 1 else None


def export_task_sheets(
    conn: sqlite3.Connection,
    *,
    keyword: str = "",
    out_path: str | Path | None = None,
) -> Path:
    """导出生产任务单（单头清单 + 明细，任务单本身不含价格，无权限分支）。

    **备注与加工要求必须在里面**（用户反馈第 19 条，他原话：备注是整个环节中
    最重要的一环）。2026-08-29 之前这个导出只有 11 列单头，
    实测库里 380 张任务单有 364 张带备注、1653 条明细有 1169 条带加工要求，
    **一个字都没导出去**。现在：单头带「备注/加工要求」与「工艺流程」两列，
    另出一张「明细」表把逐片的加工要求带上。
    """
    from bll.auth import limits

    where = " WHERE 1 = 1" + limits.order_id_clause("order_id")   # 只看标过「信息收集完全」的文件夹的账号（2026-10-20）
    params: list = []
    if keyword:
        # 关键词照旧也比任务单号那一列：那是单据上印着的字（2026-10-23 起它不再是一个号，不当检索字段摆出来）
        where += " AND (task_no LIKE ? OR customer LIKE ? OR project_name LIKE ?)"
        params = [f"%{keyword}%"] * 3

    rows, lines = _task_sheet_tables(conn, where, params)
    if not rows:
        raise ValueError("没有匹配的任务单可导出")

    if out_path is None:
        out_path = export_root() / f"生产任务单_{_stamp()}.xlsx"
    tables = [("任务单", _TS_HEAD_COLUMNS, rows)]
    if lines:
        tables.append(("明细", _TS_LINE_COLUMNS, lines))
    written = _write_tables(tables, Path(out_path))
    from bll.store.stores import register_export

    register_export(conn, written, order_id=_sole_order_of_rows(rows))
    return written


def _safe_file_part(text: str, limit: int = 20) -> str:
    bad = '<>:"/\\|?*'
    out = "".join("_" if ch in bad else ch for ch in (text or "").strip()).strip(". ")
    return out[:limit]


def export_ledger(
    conn: sqlite3.Connection,
    *,
    task_sheet_ids: list[int],
    customer: str = "",
    out_path: str | Path | None = None,
) -> Path:
    """接单页「导出订单」：把台账上筛出来的任务单（含明细）连同该客户的订单头一起导出。

    与交付页的四条出口**不是一回事**（2026-09-04 口径）：交付页出的是给车间/客户的
    交付物（分单 / 任务单 / 合同文书），登记为 doc_kind='export'、交付阶段数它；
    这里出的是**台账本身**（给运营自己或管理层看的清单），登记为 doc_kind='ledger'，
    不影响交付阶段。v0.4 第 5 条「接单不管导出」指的是交付物，与本函数不冲突。

    价格：台账没有价格列（任务单本无价格；订单头也不带金额），无权限分支。
    `customer` 为空 = 全部客户：订单表出全部，任务单只出传进来的 ids。
    """
    ids = [int(i) for i in task_sheet_ids or []]
    rows: list[dict] = []
    lines: list[dict] = []
    for chunk in _chunks(ids, 400):
        holes = ",".join("?" * len(chunk))
        r, ln = _task_sheet_tables(conn, f" WHERE id IN ({holes})", list(chunk))
        rows += r
        lines += ln
    rows.sort(key=lambda r: str(r.get("task_no") or ""))
    lines.sort(key=lambda r: (str(r.get("task_no") or ""), r.get("seq") or 0))

    from bll.store.customer_overview import match_names

    from bll.auth import limits

    names = match_names(conn, customer)
    where, params = " WHERE 1 = 1" + limits.order_clause(), []   # 只看标过「信息收集完全」的文件夹的账号（2026-10-20）
    if names:
        where += f" AND customer IN ({','.join('?' * len(names))})"
        params = list(names)
    orders = [dict(r) for r in conn.execute(
        "SELECT " + ", ".join(c[0] for c in _ORDER_COLUMNS) +
        f" FROM orders{where} ORDER BY order_date DESC, id DESC", params)]
    from bll.store.order_ops import order_no_text

    for o in orders:
        o["order_no"] = order_no_text(o)          # 没号写「未提供」（铁律 3）

    if not rows and not orders:
        raise ValueError("台账上没有可导出的单据")

    tables: list[tuple[str, tuple, list[dict]]] = []
    if orders:
        tables.append(("订单", _ORDER_COLUMNS, orders))
    if rows:
        tables.append(("任务单", _TS_HEAD_COLUMNS, rows))
    if lines:
        tables.append(("明细", _TS_LINE_COLUMNS, lines))

    if out_path is None:
        tag = _safe_file_part(customer) or "全部客户"
        out_path = export_root() / f"订单台账_{tag}_{_stamp()}.xlsx"
    written = _write_tables(tables, Path(out_path))
    from bll.store.stores import register_export

    register_export(conn, written, order_id=_sole_order_of_rows(rows), doc_kind="ledger")
    return written


def _chunks(items: list, size: int):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def _flow_text(raw) -> str:
    """`process_flow_json` → 「切割→磨边→切孔→包装」。读不出就留空，不编。"""
    try:
        steps = json.loads(str(raw or "") or "[]")
    except (ValueError, TypeError):
        return ""
    return "→".join(str(s) for s in steps) if isinstance(steps, list) else ""


def _write_sheets(rows: list[dict], columns: tuple, out_path: Path, *, title: str,
                  footers: dict[str, list[str]] | None = None) -> Path:
    """按 sheet_name 分表写 xlsx。`footers` 是各表的表尾备注（工作表名 → 若干行）。"""
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(str(r.get("sheet_name") or title), []).append(r)
    tables = [(name, columns, items) for name, items in groups.items()]
    return _write_tables(tables, out_path, footers=footers)


def _write_tables(tables: list[tuple[str, tuple, list[dict]]], out_path: Path, *,
                  footers: dict[str, list[str]] | None = None) -> Path:
    """写多张工作表（每张有自己的列集）；openpyxl 不可用则降级 CSV。"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
    except ImportError:
        return _write_csv(tables, out_path.with_suffix(".csv"), footers=footers)

    wb = Workbook()
    wb.remove(wb.active)
    header_fill = PatternFill("solid", fgColor=_HEADER_FILL)   # 8 位色值（铁律 8）
    header_font = Font(color=_HEADER_FONT, bold=True)
    note_font = Font(bold=True)
    for name, columns, items in tables:
        ws = wb.create_sheet(_safe_sheet_name(name))
        ws.append([zh for _key, zh in columns])
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
        for item in items:
            ws.append([item.get(key) for key, _zh in columns])
        ws.freeze_panes = "A2"
        for i, (_key, zh) in enumerate(columns, start=1):
            # 备注类列写的是整段话，给宽一点；其余按表头长度
            wide = zh.startswith("备注") or "加工要求" in zh or zh == "工艺流程"
            width = 48 if wide else max(10, min(42, len(zh) * 2 + 4))
            ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = width
        for cell_row in ws.iter_rows(min_row=2):
            for cell in cell_row:
                if isinstance(cell.value, str) and "\n" in cell.value:
                    cell.alignment = Alignment(wrap_text=True, vertical="top")

        # 表尾备注：空一行再逐条写在 A 列（与真实提料分单版式一致）
        for note in (footers or {}).get(name, []):
            ws.append([])
            ws.append([note])
            ws.cell(row=ws.max_row, column=1).font = note_font
            ws.cell(row=ws.max_row, column=1).alignment = Alignment(
                wrap_text=True, vertical="top")
        # 注：本导出不使用列分组（outline），故不涉及铁律 8 的 max_outline 坑。
        # 日后若给某几列加 outline_level 折叠，必须同时设 column_dimensions.max_outline = 1，
        # 否则 WPS/Excel 会判文件损坏。
    wb.save(str(out_path))
    return out_path


def _write_csv(tables: list[tuple[str, tuple, list[dict]]], out_path: Path, *,
               footers: dict[str, list[str]] | None = None) -> Path:
    buf = io.StringIO()
    writer = csv.writer(buf)
    for idx, (name, columns, items) in enumerate(tables):
        if idx:
            writer.writerow([])
        writer.writerow(["工作表", *[zh for _key, zh in columns]])
        for r in items:
            writer.writerow([name, *[r.get(key) for key, _zh in columns]])
        for note in (footers or {}).get(name, []):
            writer.writerow([name, note])
    out_path.write_text(buf.getvalue(), encoding="utf-8-sig")   # 中文不乱码（铁律 7）
    return out_path


def _safe_sheet_name(name: str) -> str:
    """Excel 工作表名限制：≤31 字符且不含 : \\ / ? * [ ]。"""
    cleaned = "".join("_" if ch in r':\/?*[]' else ch for ch in name).strip() or "Sheet"
    return cleaned[:31]
