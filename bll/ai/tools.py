"""AI 对话的工具注册表：白名单工具 + 读写分级（规则 > AI 的落地点之一）。

口径（铁律 1/2）：
- readonly=True 的工具由对话服务自动执行（查库/检索，不改任何状态）；
- readonly=False 的**写操作**必须经确认卡片：参数原值回显给用户，点「确认」才执行——
  数字与改动永远经人眼过目，LLM 不能静默落地。
- 工具入参就是模型给的 JSON：执行前逐项校验，非法值如实报错给模型重试，不猜不改。
- 单价/金额等敏感字段：查询工具一律不返回（M4 接权限后按角色放开）。

handler 签名有两种（按 ToolSpec.needs_ctx 区分）：
- 缺省两参：fn(conn: sqlite3.Connection, args: dict) -> str（返回给模型的结果文本，
  JSON 串或中文短语）；conn 由对话服务按 db_path 建（测试可指向临时库）。
- needs_ctx=True 时三参：fn(conn, args, ctx: ToolContext) -> str——需要知道
  「这是哪个会话的哪一轮」的工具（skill 的 source_ref）用它。**不整体改签名**：
  有多处测试直接调 spec.handler(conn, args)，一刀切会全红。

2026-10-11 新增只读工具 `app_guide`（常驻）：交回 `bll/onboarding/tour.py` 读的那一份新手引导文案
（与界面气泡同一份 `config/prompt_tour.md`），用户问「X 在哪 / 怎么用」时模型照原话转述——它不碰库，
是 `prompt_chat.md` 第七条「不许编界面上没有的功能」唯一的例外来源。

2026-10-12 新增只读工具 `web_search`（常驻，handler 在 `bll/ai/web_tools.py`）：资料库里没有的标准（ASTM / EN /
ISO…）与网上才有的事由百炼联网搜一次。它是第一个 `needs_db=False` 的工具——`chat_service._exec_tool` 不为它开
数据库连接，库连不上时照样能查（原先任何工具都先开库、连不上一律回「要读数据库」）。
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from bll import clock
# 读任意文件 / 转格式 / 核对三条的 handler 在隔壁（2026-09-20）：本文件已经一千多行，
# 而那三条各自要拖进格式页与核对页的一大摞模块。**它不在模块层 import 本文件**
# （取件那个 `_library_file` 在函数里现取），所以不会绕成环。
from bll.ai import agent_tools as _agent_tools
from bll.ai import assist_tools as _assist_tools
from bll.ai import biz_tools as _biz_tools
from bll.ai import brain_tools as _brain_tools
from bll.ai import company_data as _company_data
from bll.ai import core_briefs as _core_briefs
from bll.ai import edit_tools as _edit_tools
from bll.ai import file_tools as _file_tools
from bll.ai import inbox_tools as _inbox_tools
from bll.ai import kb_guide_tools as _kb_guide_tools
from bll.ai import kb_tools as _kb_tools
from bll.ai import library_tools as _library_tools
from bll.ai import memory_tools as _memory_tools
from bll.ai import plant_tools as _plant_tools
from bll.ai import price_tools as _price_tools
from bll.ai import project_tools as _project_tools
from bll.ai import rule_learn_tools as _rule_learn_tools
from bll.ai import web_tools as _web_tools
from bll.check.focus import ASPECT_KEYS as _CHECK_ASPECTS
from bll.config import load_remark_slots


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def _rows(cur) -> list[dict]:
    return [dict(r) for r in cur.fetchall()]


# ---------------------------------------------------------------- 只读工具

def _db_stats(conn: sqlite3.Connection, args: dict) -> str:
    out = {}
    # 「常用功能条目」那一项 2026-10-08 随常用功能（kb_entries）删了
    for table, zh in (("orders", "订单"), ("contracts", "合同"), ("material_lists", "料单"),
                      ("task_sheets", "生产任务单"), ("files", "文件")):
        out[zh] = conn.execute(f"SELECT COUNT(1) n FROM {table}").fetchone()["n"]
    return _dump(out)


# 原先这里有 `_CLOUD_PROBE_TABLES`（db_status 顺手试读三张若依表），2026-10-14 随若依整套删了（用户「若依相关的都可以删了」）


def _db_status(conn: sqlite3.Connection, args: dict) -> str:  # noqa: ARG001
    """现在连的是本机库还是公司云数据库（只读，不改任何东西）。

    2026-09-11 用户报「内置 AI 无法查看云数据库」之后加的。根因是配置层的**静默降级**
    （见 bll/store/db.connection_status 的文件内说明），当时 AI 手里没有任何工具能
    分辨「云库里真没这条数据」和「我压根没连上云库」，只能照着空库如实答「没有」，
    看着就像它读不了云库。有了这个工具，它能把实话说清楚。
    """
    from bll.store.db import connection_status

    st = connection_status(conn)
    lines: list[str] = []
    if st["cloud"]:
        lines.append(f"数据库：公司云数据库 MySQL（主机 {st['host'] or '未提供'}，"
                     f"库 {st['database'] or '未提供'}，本程序的表前缀 {st['prefix'] or '未提供'}）")
    else:
        lines.append(f"数据库：本机 SQLite（{st['path'] or '未提供'}）")
        lines.append(st["reason"])
        lines.append("要连公司云数据库：先核对 config/app.yaml 的 data_root 指向真实存在的"
                     "数据盘目录，再到设置页「账号与权限」登录公司账号取回连接配置。")

    counts: list[str] = []
    for table, zh in (("orders", "订单"), ("files", "文件"), ("contracts", "合同"),
                      ("material_lines", "料单明细行"), ("task_sheets", "生产任务单")):
        try:
            counts.append(f"{zh} {conn.execute(f'SELECT COUNT(1) n FROM {table}').fetchone()['n']}")
        except Exception:  # noqa: BLE001 - 某张表读不到不该把整份体检拖垮
            counts.append(f"{zh} 读不到")
    lines.append("本程序自己的表：" + "、".join(counts))
    return "\n".join(lines)


# ---------------------------------------------------------------- 指一单（2026-10-23 只用订单号）
#
# 用户「把现有结构里的合同号和任务单号都弃用，只用订单号，也就是 JX 开头的 erp 系统里的唯一号」：
# 工具里指一单只认订单号（`orders.order_no`）。还没有订单号的单（ERP 里还没开单）由 `order_id` 指——
# 不再有 LS 临时号，没号的单只能这样点名；get_order / search_files / create_order 交回的都带「订单 id」。

#: 指一单的两个参数（各工具的 parameters 里照抄这两格）
ORDER_NO_PROP = {"type": "string", "description": "订单号（JX 开头）"}
ORDER_ID_PROP = {"type": "integer",
                 "description": "订单 id：还没有订单号的单用它（get_order、search_files 交回的「订单 id」）"}
#: 报价时选的材料品牌与利润系数（2026-12-04 报价改版）
BRANDS_PROP = {"type": "object", "description": "可空：流动价格表里每一类用哪家，{类别名: 品牌}（类别名与品牌名照 brand_prices 写；"
               "用户没说就不给，照表上的缺省）"}
PROFIT_PROP = {"type": "string", "description": "可空：利润系数（大于 0、不大于 1；用户没说就不给，照本厂缺省）"}

#: 参数都没给时那一句
_ORDER_ARG_MISSING = "参数缺失：order_no（订单号，JX 开头；还没有订单号的单传 order_id）"


def find_order_arg(conn: sqlite3.Connection, args: dict, *, tail: str = "") -> tuple[dict | None, str]:
    """按工具参数找一单：`order_no`（订单号）优先，没有就看 `order_id`。返回 (订单, 找不到时那一句)。

    这个账号看不见的那一单当找不到（`order_ops.find_visible_order` 与 `bll/auth/limits`，2026-10-20）。
    `order_no` 写成「未提供」（照着显示抄回来的）当没给。**判据只此一份**：tools / library_tools /
    biz_tools / inbox_tools 里凡是按参数找一单的都调它。"""
    from bll.store.order_ops import NO_ORDER_NO, find_visible_order, missing_order_said

    text = str(args.get("order_no") or "").strip()
    if text == NO_ORDER_NO:
        text = ""
    if text:
        order = find_visible_order(conn, text)
        return (order, "") if order is not None else (None, missing_order_said(conn, text, tail))
    raw = args.get("order_id")
    if raw in (None, ""):
        return None, _ORDER_ARG_MISSING
    try:
        oid = int(raw)
    except (TypeError, ValueError):
        return None, f"order_id 要是整数，收到的是「{raw}」"
    row = conn.execute("SELECT * FROM orders WHERE id = ?", (oid,)).fetchone()
    if row is None:
        return None, f"没有订单 id 为 {oid} 的订单{tail}"
    from bll.auth import limits

    if not limits.can_see(conn, dict(row)):
        return None, f"订单 id {oid} 那一单{limits.hidden_tail()}{tail}"
    return dict(row), ""


def order_ref(order: dict) -> str:
    """交给模型的一单的叫法：有号「订单号「JX…」」；没号「「客户 · 项目」这一单（订单号未提供，订单 id N）」
    ——没号的单下一步只能按 id 点名，叫法里得带着它。"""
    from bll.store.order_ops import order_said

    said = order_said(order)
    if str(order.get("order_no") or "").strip() or order.get("id") is None:
        return said
    if said.endswith("）"):
        return f"{said[:-1]}，订单 id {int(order['id'])}）"
    return f"{said}（订单 id {int(order['id'])}）"


def _order_nos_of(conn: sqlite3.Connection, order_ids) -> dict[int, str]:
    """几单的订单号（id → 号，没号的是空串）。"""
    ids = sorted({int(i) for i in order_ids if i is not None})
    out: dict[int, str] = {}
    for k in range(0, len(ids), 900):
        part = ids[k:k + 900]
        for r in conn.execute(f"SELECT id, order_no FROM orders WHERE id IN ({','.join('?' * len(part))})", part):
            out[int(r["id"])] = str(r["order_no"] or "")
    return out


def _sheet_order_no(row: dict, nos: dict[int, str]) -> str:
    """一张任务单属于哪个订单号：挂着单的照那一单的订单号；没挂单的照单上印的号去掉分单序（`JX260801004.1` 就是
    `JX260801004`）；都没有写「未提供」。任务单上印的那个号本身不当号用（2026-10-23）。"""
    from bll.store.order_ops import NO_ORDER_NO, is_order_no, normalize_order_no

    oid = row.get("order_id")
    if oid is not None and nos.get(int(oid)):
        return nos[int(oid)]
    printed = str(row.get("task_no") or "")
    return normalize_order_no(printed) if is_order_no(printed) else NO_ORDER_NO


def _query_task_sheets(conn: sqlite3.Connection, args: dict) -> str:
    keyword = str(args.get("keyword") or "").strip()
    limit = min(int(args.get("limit") or 20), 50)
    # WHERE 逻辑与订单页筛选栏共用 bll/store/order_filter.py 的构建器：
    # 同一概念只有一套叫法与一条入口，改口径不用满仓库找（2026-08-31）。
    # 关键词照旧也找单上印的那个号（那是单据上的字）；交回的只有订单号，不摆任务单号（2026-10-23）
    from bll.store.order_filter import build_task_sheet_where

    where, params = build_task_sheet_where(keyword=keyword)
    sql = ("SELECT task_no, order_id, quality_grade, customer, project_name, salesman,"
           " order_date, delivery_date, packaging, product_name, total_qty, total_area_m2"
           " FROM task_sheets " + where + " ORDER BY task_no LIMIT ?")
    params.append(limit)
    rows = _rows(conn.execute(sql, params))
    if not rows:
        return "没有找到匹配的任务单"
    nos = _order_nos_of(conn, [r.get("order_id") for r in rows])
    out = []
    for r in rows:
        item = {"订单号": _sheet_order_no(r, nos)}
        if r.get("order_id") is not None:
            item["订单 id"] = int(r["order_id"])
        item.update({k: v for k, v in r.items() if k not in ("task_no", "order_id")})
        out.append(item)
    return _dump({"count": len(out), "task_sheets": out})


#: get_task_sheet 一次最多给几张（一单的生产任务单常常几十张、上百张分单）
_TASK_SHEET_CAP = 10


def _get_task_sheet(conn: sqlite3.Connection, args: dict) -> str:
    """一单的生产任务单全文（单头 + 明细行 + 备注），按订单号取（2026-10-23：任务单号不再当号用）。
    一单几十张分单时分批给，`offset` 接着取。还没挂单的任务单按单上印的号去掉分单序认（同导入时认订单号的口径）。"""
    from bll.auth import limits   # 只看标过「信息收集完全」的文件夹的账号（2026-10-20）：只认挂在已确认的单上的任务单
    from bll.store.order_ops import normalize_order_no

    order, why = find_order_arg(conn, args)
    if order is None and not str(args.get("order_no") or "").strip():
        return why
    try:
        offset = max(0, int(args.get("offset") or 0))
    except (TypeError, ValueError):
        offset = 0
    cols = ("SELECT id, order_id, task_no, quality_grade, customer, project_name, salesman, order_date,"
            " delivery_date, packaging, product_name, process_flow_json, remark_raw,"
            " total_qty, total_area_m2, total_perimeter_m FROM task_sheets")
    if order is not None:
        where, params = " WHERE order_id = ?", [int(order["id"])]
        said = order_ref(order)
    else:
        # 那个号库里没有这一单：还没挂单的任务单上印着它的也算（单上印的是「订单号.分单序」）
        no = normalize_order_no(args.get("order_no"))
        where = " WHERE order_id IS NULL AND (task_no = ? OR task_no LIKE ?)"
        params = [no, no + ".%"]
        said = f"订单号「{no}」"
    where += limits.order_id_clause("order_id")
    total = int(conn.execute("SELECT COUNT(*) AS n FROM task_sheets" + where, params).fetchone()[0])
    if not total:
        return why if order is None else f"{said}名下没有生产任务单"
    sheets = _rows(conn.execute(cols + where + " ORDER BY task_no, id LIMIT ? OFFSET ?",
                                [*params, _TASK_SHEET_CAP, offset]))
    if not sheets:
        return f"{said}一共 {total} 张生产任务单，第 {offset + 1} 张往后没有了"
    nos = _order_nos_of(conn, [s.get("order_id") for s in sheets])
    out_sheets = []
    for i, sheet in enumerate(sheets, offset + 1):
        lines = _rows(conn.execute(
            "SELECT seq, glass_no, width_mm, height_mm, qty, area_m2, perimeter_m,"
            " process_req, flow_card FROM task_lines WHERE task_sheet_id = ? ORDER BY id",
            (sheet["id"],),
        ))
        item = {"第几张": f"{i}/{total}", "订单号": _sheet_order_no(sheet, nos)}
        item.update({k: v for k, v in sheet.items() if k not in ("id", "order_id", "task_no")})
        item["lines"] = lines
        out_sheets.append(item)
    out: dict = {"订单": said, "一共几张": total, "生产任务单": out_sheets}
    if offset + len(out_sheets) < total:
        out["后面还有"] = f"{total - offset - len(out_sheets)} 张，接着取传 offset={offset + len(out_sheets)}"
    return _dump(out)


def _search_material_lines(conn: sqlite3.Connection, args: dict) -> str:
    from bll.auth import limits

    seen = (" AND material_list_id IN (SELECT id FROM material_lists WHERE 1 = 1"
            + limits.order_id_clause("order_id") + ")") if limits.filtering() else ""
    keyword = str(args.get("keyword") or "").strip()
    limit = min(int(args.get("limit") or 20), 50)
    if not keyword:
        return "参数缺失：keyword（玻璃编号/配置/图号关键词）"
    rows = _rows(conn.execute(
        "SELECT sheet_name, seq, glass_no, product_config, width_mm, height_mm, qty,"
        " piece_area_m2, total_area_m2, drawing_no, frame_drawing_no, remark"
        " FROM material_lines"
        " WHERE (glass_no LIKE ? OR product_config LIKE ? OR drawing_no LIKE ?"
        "    OR frame_drawing_no LIKE ?)"
        # 只看标过「信息收集完全」的文件夹的账号（2026-10-20）：只认挂在已确认的单上的料单
        + seen + " ORDER BY id LIMIT ?",
        (f"%{keyword}%", f"%{keyword}%", f"%{keyword}%", f"%{keyword}%", limit),
    ))
    # 单价是敏感字段：本工具一律不返回（M4 接权限后按角色放开）
    return _dump({"count": len(rows), "lines": rows}) if rows else "没有找到匹配的料单行"


def _get_contract(conn: sqlite3.Connection, args: dict) -> str:
    """一单的合同基本信息（按订单号或订单 id；都不给取最近一份）。2026-10-23 起合同上的合同号不读不存
    （用户「只用订单号」），交回的是这份合同挂在哪个订单号上。"""
    from bll.auth import limits   # 只看标过「信息收集完全」的文件夹的账号（2026-10-20）：只认挂在已确认的单上的合同
    from bll.store.order_ops import order_no_text

    seen = limits.order_id_clause("order_id")
    cols = ("SELECT order_id, supplier, customer, order_date, delivery_date,"
            " total_area_m2, requirements_text FROM contracts")
    pointed = bool(str(args.get("order_no") or "").strip() or args.get("order_id") not in (None, ""))
    if pointed:
        order, why = find_order_arg(conn, args)
        if order is None:
            return why
        row = conn.execute(cols + " WHERE order_id = ?" + seen + " ORDER BY id DESC LIMIT 1",
                           (int(order["id"]),)).fetchone()
        if row is None:
            return f"{order_ref(order)}名下没有合同记录"
    else:
        row = conn.execute(cols + " WHERE 1 = 1" + seen + " ORDER BY id DESC LIMIT 1").fetchone()
        if row is None:
            return "库里没有合同记录"
    out = dict(row)
    oid = out.pop("order_id", None)
    if oid is None:
        out = {"订单号": "还没挂单", **out}
    else:
        hit = conn.execute("SELECT id, order_no FROM orders WHERE id = ?", (int(oid),)).fetchone()
        out = {"订单号": order_no_text(dict(hit)) if hit is not None else "未提供", "订单 id": int(oid), **out}
    # 金额/单价/定金是敏感字段：本工具不返回（M4 接权限后放开）
    return _dump(out)


def _run_check(conn: sqlite3.Connection, args: dict) -> str:
    """重新跑一遍核对（**写操作**：会往库里写一次 check_run）。

    真正的逻辑在 `bll/check/from_db.py`——界面上那枚「跑核对」按钮走同一个函数，
    口径只有一份。这里是 data 面的工具（不是 ui 面），所以 handler 在工作线程里
    直接跑；`readonly=False` 保证它先弹确认卡片（铁律 2）。
    """
    from bll.check.from_db import run_check_from_db

    order_id = args.get("order_id")
    if isinstance(order_id, int):
        from bll.auth import limits

        if not limits.visible_order_ids(conn, [order_id]):     # 这个账号看不见那一单（限制 / 文件夹范围）
            hit = conn.execute("SELECT 1 FROM orders WHERE id = ?", (order_id,)).fetchone()
            if hit is not None:
                return f"订单编号 {order_id} 那一单{limits.hidden_tail()}，没有核对"
    run_id, said = run_check_from_db(
        conn, int(order_id) if isinstance(order_id, int) else None)
    if run_id is None:
        return said
    return f"{said}（本次核对记录编号 {run_id}）"


def _library_file(conn: sqlite3.Connection, args: dict) -> tuple[str, str, int | None]:
    """工具入参 `file_id` → 本机一个能打开的路径，**需要时从云端取回**。

    返回 (路径, 中文说明, file_id)；拿不到时路径为空串，说明就是要回灌给模型的那句话。

    **只认 file_id，不认本机路径**（2026-09-15 用户两条：「qwen3.8 还是没法读 oss 里面的东西」
    与「把整个应用里面所有链接本地盘的接口全都弃用」）。在此之前 excel_read /
    read_drawing_text 都只吃 `path`，第一句就是 `Path(path).is_file()`，不成立就回
    「找不到文件」——而真库里绝大多数文件本机根本没有实体，只在 OSS 上。那句话是**假的**：
    文件在，只是不在这台机器上；模型照铁律二转述，就成了「库里没有这份文件」。
    同一批 2026-09-12「去本地化」的改造，核对页 / 接单页 / 格式页 / 右键菜单全改过来了，
    唯独 AI 这一层漏了（`bll/ai/` 里 blobs / files_open 零命中）。

    取件走 `blobs.materialize`——用 handler 手上现成的 `conn`，别走 `files_open.local_path_for`
    （它自己 `db.connect()` 不带参数，连的是缺省库而不是本会话的 `_db_path`）。
    第二格的说明**必须原样交给模型**：「这份文件还没上云，打开的是本机那份」「本机改过还没同步」
    这些都是实话（铁律 3），不是可以丢掉的噪音。
    """
    fid = args.get("file_id")
    if fid in (None, ""):
        return "", "参数缺失：file_id（库里的文件编号）。先用 order_files 列出这一单有哪些文件。", None
    try:
        fid = int(fid)
    except (TypeError, ValueError):
        return "", f"file_id 要是整数，收到的是 {fid!r}。先用 order_files 列出这一单有哪些文件。", None
    row = conn.execute("SELECT id, doc_kind FROM files WHERE id = ?", (fid,)).fetchone()
    if row is None:
        return "", f"库里没有编号为 {fid} 的文件。用 order_files 查这一单实际有哪些。", fid
    from bll.store.customer_overview import hidden_file_ids, hidden_file_said

    # 只看标过「信息收集完全」的文件夹的账号（2026-10-20）；知识库原件按它自己那几条判、按原因说（2026-11-08）。
    # 这一行带着 doc_kind 交进去：不是原件就不为原件多查一次
    if fid in hidden_file_ids(conn, [fid], rows=[dict(row)]):
        return "", f"{hidden_file_said(conn, fid)}，没有打开（编号 {fid}）。", fid
    from bll.store import blobs

    path, note = blobs.materialize(conn, {"id": fid})
    return path, note, fid


def name_of(row: dict) -> str:
    """一条 files 行显示成什么文件名。**取法只此一份**（原先 order_files / file_label /
    recent_files 各抄了一遍，改一处另两处就不一样了）。

    顺序：归档名 → 原始路径名 → 云端对象键的最后一截。都没有就返回空串，由调用方说「无文件名」
    ——**别在这里编一个名字**。
    """
    raw = str(row.get("archive_path") or row.get("src_path") or "")
    name = Path(raw.replace(chr(92), "/")).name if raw else ""
    if not name and row.get("oss_key"):
        name = str(row["oss_key"]).rsplit("/", 1)[-1]
    return name


def _shown_row(conn: sqlite3.Connection, file_id) -> dict | None:
    """按 file_id 取一行给人看名字用（`file_name` / `file_label` 共用）：查不到、**这个人看不见**都交 None（2026-11-08 复核）。

    看不见的当库里没有（同 `library_tools._file_rows`）：确认卡、卡片预览不摆它的名字与单据类型——原先看不到知识库的人
    在 `excel_set_cells` / `file_set_kind` / `file_parse` 的卡上照样读到那份知识库原件叫什么、是「知识库原件」；
    只看收集完全的账号同样读得到别处文件夹里的文件名。判据只在 `customer_overview.hidden_file_ids`，这一行带着
    doc_kind 交进去：业务文件、没有限制的账号一条语句都不多跑。"""
    from bll.store.customer_overview import hidden_file_ids

    try:
        fid = int(file_id)
        row = conn.execute("SELECT id, src_path, archive_path, oss_key, doc_kind FROM files WHERE id = ?",
                           (fid,)).fetchone()
    except (TypeError, ValueError, sqlite3.Error):
        return None
    if row is None:
        return None
    row = dict(row)
    if fid in hidden_file_ids(conn, [fid], rows=[row]):
        return None
    return row


def file_name(conn: sqlite3.Connection, file_id) -> str:
    """按 file_id 取这份文件在库里的名字。查不到、这个人看不见（`_shown_row`）返回空串。

    **不能拿取件回来那条路径的名字当它**：云端缓存按 `oss_key` 落盘（ERPF 自己传的那批
    就叫 sha256、插件写的那批是 UUID），照那个名字说话，用户听到的是
    「841eccaf…….xls」——既看不出是哪一单，也看不出是什么单据。
    """
    row = _shown_row(conn, file_id)
    return name_of(row) if row is not None else ""


def file_label(conn: sqlite3.Connection, file_id) -> str:
    """一份文件给人看的一句话：「文件 #37《T6-01 玻璃提料单.xls》（料单）」。查不到、这个人看不见（`_shown_row`）就返回空串。

    给确认卡片用（铁律 2：参数原值回显）——写操作的参数里只有 `file_id: 37`，
    人看不出是哪份表，得把文件名一起摆出来。文件名与单据类型的取法和 order_files 一份口径。
    """
    from bll.store.customer_overview import doc_kind_zh

    r = _shown_row(conn, file_id)
    if r is None:
        return ""
    return f"文件 #{int(file_id)}《{name_of(r) or '无文件名'}》（{doc_kind_zh(r.get('doc_kind'))}）"


def _order_files(conn: sqlite3.Connection, args: dict) -> str:
    """列一单名下库里登记的文件（含只在云端的），给模型 file_id（只读）。

    在此之前 40 个工具里**没有一个**把 files 表的行交给模型：它能数出「客户资料文件 1 份」，
    却拿不到任何一份的编号，于是 excel_read / read_drawing_text / assign_to_order 要的
    file_id 无处可得。**只交 file_id / 单据类型 / 文件名 / 在哪儿**，不交 src_path 与
    archive_path——交了模型就会拿去当路径用，绕回本机优先那条死路。
    单据类型翻中文走 `doc_kind_zh` 并兜住没见过的码（共库那条：插件会写我们没有的码）。

    **哪几份算这一单的，只认 `customer_overview.order_file_rows`**（2026-10-04 第五波 W21）：原先这里
    只认 files.order_id，一份任务单 PDF 采用了几单时那一列是空的（资源页文件夹里却列着它），
    模型拿不到它的 file_id、还对用户说「名下库里没有登记任何文件」。本系统出的文件照旧列
    （`include_outputs=True`）：get_order 报的「本系统导出与转出的文件 N 份」叫模型来这里拿编号。
    """
    from bll.store import blobs
    from bll.store.customer_overview import doc_kind_zh, order_file_rows
    from bll.store.order_ops import order_no_text

    order, why = find_order_arg(conn, args)
    if order is None:
        return why
    rows = order_file_rows(conn, int(order["id"]), include_outputs=True)
    if not rows:
        return f"{order_ref(order)}名下库里没有登记任何文件。"
    out = []
    for r in rows:
        name = name_of(r)
        kind_zh = doc_kind_zh(r.get("doc_kind"))
        if r.get("oss_key"):
            where = "本机缓存（马上能读）" if blobs.is_cached(r) else "云端（读的时候自动取回）"
        else:
            where = "还没上云（只在导入它的那台机器上）"
        out.append({"file_id": int(r["id"]), "单据类型": kind_zh,
                    "文件名": name or "（无文件名）", "在哪儿": where})
    return _dump({"订单号": order_no_text(order), "订单 id": int(order["id"]),
                  "文件": out,
                  "说明": "读内容用 read_file（Excel 细看或要改用 excel_read）并传 file_id；"
                          "转格式用 convert_file，核对用 check_files。文件本体在云端，会自动取回本机。"})


def _excel_read(conn: sqlite3.Connection, args: dict) -> str:
    """读一份 Excel 的内容（只读）。AI 编辑表格前先用这个看清现状。按 file_id 取件，云端自动取回。"""
    from bll.excel.session import read_sheet

    path, note, _fid = _library_file(conn, args)
    if not path:
        return note
    # 2026-10-14 用户「一次把用户要改的东西改完」：原先最多读 300 行、读不到后面的。现在一次最多 2000 行，
    # 读不完的用 start_row 接着读（读表那一步照旧从头读到 start_row + max_rows，再切出这一段）
    try:
        want = max(1, min(int(args.get("max_rows") or 300), _EXCEL_READ_CAP))
    except (TypeError, ValueError):
        want = 300
    try:
        start = max(0, int(args.get("start_row") or 0))
    except (TypeError, ValueError):
        start = 0
    data, said = read_sheet(path, str(args.get("sheet") or ""), max_rows=start + want)
    if data is None:
        return said
    rows = data["rows"][start:start + want]
    out = {"sheet": data["sheet"], "rows": rows}
    if start:
        out["这次从第几行起"] = start + 1
        out["说明"] = f"rows 里第一行是表上的第 {start + 1} 行（改格时地址照表上的行号写）"
    if note:
        out["取件说明"] = note
    if data["truncated"]:
        out["note"] = data["truncated"] + (f"；接着读传 start_row={start + len(rows)}" if rows else "")
    if not data["editable"]:
        out["readonly"] = data["why_readonly"]
    return _dump(out)


#: excel_read 一次最多读几行
_EXCEL_READ_CAP = 2000


def visible_kb_original(conn: sqlite3.Connection, file_id) -> bool:
    """这个编号是知识库原件、而且这个人看得见它（2026-11-08）。编号认不出、库里没有、看不见都是 False。
    只读一格 doc_kind，不取件；不是原件就不为原件多查一次（这一行带着 doc_kind 交给 `hidden_file_ids`）。"""
    try:
        fid = int(file_id)
    except (TypeError, ValueError):
        return False
    row = conn.execute("SELECT id, doc_kind FROM files WHERE id = ?", (fid,)).fetchone()
    if row is None:
        return False
    from bll.store.customer_overview import hidden_file_ids, is_kb_original

    row = dict(row)
    return is_kb_original(row) and fid not in hidden_file_ids(conn, [fid], rows=[row])


def kb_readonly_refusal(conn: sqlite3.Connection, args: dict) -> str:
    """`file_id` 指的是知识库原件、而且这个人看得见它时回 `blobs.KB_READONLY_SAID`（2026-11-08），否则空串。
    原件只读：改了也回传不了（`blobs.resync_if_changed` 拒 kb 行），本机缓存里那份却已经被改了，下一次取件按哈希
    核出来又删掉重取，人看到的是「改过了」又「没改」。
    看不见的原件交给 `_library_file` 说它那一句（不在这里先说「是原件」——那等于告诉他那一份存在、是什么）；
    编号认不出、库里没有也交给它说。只读一格 doc_kind，不取件。"""
    if not visible_kb_original(conn, args.get("file_id")):
        return ""
    from bll.store.blobs import KB_READONLY_SAID

    return KB_READONLY_SAID


def _precheck_excel_set_cells(conn: sqlite3.Connection, args: dict) -> str:
    """弹确认卡之前（`ToolSpec.precheck`）：别让人确认一张一定改不成的卡。知识库原件（2026-11-08）；
    要写的格落在合并格中间（2026-12-15，锦绣前程把合计写进「合计金额」那块 A27:B27 的 B27，点了两次确认都没成）——
    这一句回给模型，它照着换一格再交。取件与确认卡上摆原值那一步同一条（`_library_file`），看不见的不取。"""
    refused = kb_readonly_refusal(conn, args)
    if refused:
        return refused
    path, _note, _fid = _library_file(conn, args)
    if not path:
        return ""
    from bll.excel.session import merged_refusal

    return merged_refusal(path, str(args.get("sheet") or ""), args.get("cells"))


def _excel_set_cells(conn: sqlite3.Connection, args: dict) -> str:
    """改 Excel 单元格（**写操作**：readonly=False 先弹确认卡片，参数原值回显）。

    真正的逻辑在 `bll/excel/session.set_cells`——界面上的「保存」走同一个函数：
    先备份原件再写、坏地址整批拒绝、一次上限 `max_cells_per_write()`（缺省 5000，2026-10-14 前是 20）。
    知识库原件不改（2026-11-08，`kb_readonly_refusal`）：取件之前就拒，一格都不写。
    """
    from bll.excel.session import inspect_book, set_cells

    refused = kb_readonly_refusal(conn, args)
    if refused:
        return refused
    path, note, fid = _library_file(conn, args)
    if not path:
        return note
    # 保存会把表里的东西丢掉（WPS 嵌入格的图片、图形、WMF 这些 openpyxl 存不回去）就直接拒：
    # 界面那边能先问人一句「照样保存？」，工具不能追问（铁律 1），只能不改（2026-10-12）
    info, _why = inspect_book(path)
    lossy = list(info.get("lossy") or []) if info else []
    if lossy:
        return f"这份表里的{'、'.join(lossy)}程序存不进去，没有改。"
    ok, said = set_cells(path, str(args.get("sheet") or ""),
                         args.get("cells") if isinstance(args.get("cells"), list) else [])
    if not ok or fid is None:
        return said
    # **写完必须回传**：改的是 cache/blobs/<键> 那份缓存，不回传就只留在本机、云端仍是旧内容，
    # 别的机器取件核哈希对得上旧对象——人以为 AI 改过了，实际谁都看不见。
    # 回传的是**刚才编辑的那条路径**（同 activity/excel_activity._resync_to_cloud）。
    # 回传失败只是多一句话，不把「已保存」说成失败：文件确实已经写到磁盘上了（铁律 3）。
    from bll.store import blobs

    try:
        _changed, sync_note = blobs.resync_if_changed(conn, fid, local_path=path)
    except Exception as exc:  # noqa: BLE001 - 回传是旁路
        import sys

        print(f"[ai] excel 回传失败 {fid}: {exc!r}", file=sys.stderr, flush=True)
        sync_note = "没能回传云端，改动只在这台机器上。"   # 确认卡上会印这一句（铁律 12：只说结果）
    return f"{said}　{sync_note}" if sync_note else said


# 原先这里还有 `_read_hint_propose`（AI 提议一条读图认知进 read_hints），2026-09-28 随
# 读图纠错整个删掉（用户「把读图纠错的整个功能删掉」）。记 AI 读图的错处仍走 skill_propose。

# ---------------------------------------------------------------- skill（第 13、14 条）
# 2026-09-30 起 skill_* 五个工具读写的是**规则库**（公司知识表里「类型 = 规矩」的页 + 随程序发的那几条），
# 处理函数在 `bll/ai/kb_tools.py`；原先的 skill_entries 表停用、md 册子不再生成。


def _get_check_report(conn: sqlite3.Connection, args: dict) -> str:
    from bll.auth import limits   # 只看标过「信息收集完全」的文件夹的账号（2026-10-20）

    limit = min(int(args.get("limit") or 30), 100)
    run = conn.execute(
        "SELECT id, started_at, passed, summary FROM check_runs WHERE 1 = 1"
        + limits.order_id_clause("order_id") + " ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if run is None:
        return "还没有核对记录（先在资源页导入单据并跑核对）"
    findings = _rows(conn.execute(
        "SELECT severity, rule_id, where_text, message, expected, actual"
        " FROM check_findings WHERE check_run_id = ? AND dismissed = 0"
        " ORDER BY CASE severity WHEN 'error' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END, id"
        " LIMIT ?",
        (run["id"], limit),
    ))
    total = conn.execute(
        "SELECT COUNT(1) n FROM check_findings WHERE check_run_id = ? AND dismissed = 0",
        (run["id"],)).fetchone()["n"]
    ignored = conn.execute(
        "SELECT COUNT(1) n FROM check_findings WHERE check_run_id = ? AND dismissed = 1",
        (run["id"],)).fetchone()["n"]
    note_bits = []
    if total > limit:
        note_bits.append(f"仅列出前 {limit} 条")
    if ignored:
        note_bits.append(f"另有 {ignored} 条被用户忽略（不在列表里，问了再展开）")
    return _dump({
        "started_at": run["started_at"], "passed": bool(run["passed"]),
        "summary": run["summary"], "total_findings": total, "findings": findings,
        "note": "；".join(note_bits),
    })


def _compose_remark(conn: sqlite3.Connection, args: dict) -> str:
    """把条目按工序主链顺序排成规范备注块（确定性排序，包装永远在注之前的末位）。"""
    entries = args.get("entries")
    if not isinstance(entries, list) or not entries:
        return '参数缺失：entries（[{"process": 工序名, "text": 正文}] 列表）'
    order = [str(s) for s in (load_remark_slots().get("canonical_order") or [])]
    pos = {p: i for i, p in enumerate(order)}
    cleaned: list[tuple[int, str, str]] = []
    for i, e in enumerate(entries):
        if not isinstance(e, dict):
            continue
        process = str(e.get("process") or "").strip()
        text = str(e.get("text") or "").strip()
        if not text:
            continue
        cleaned.append((pos.get(process, -1 if not process else len(order)), process, text))
    if not cleaned:
        return "entries 里没有有效条目"
    cleaned.sort(key=lambda t: (t[0],))
    lines = [f"{p}：{t}" if p else t for _, p, t in cleaned]
    return "\n".join(lines)


def _read_drawing_text(conn: sqlite3.Connection, args: dict) -> str:
    """读图纸文字 + 小图 + 玻璃清单（DWG 需配好 CAD 通道；读不到如实说，不猜图里有什么）。

    按 file_id 取件，云端自动取回。2026-09-21 起一次解析读全三样（`open_drawing_full`）：
    `texts` 是图上的文字（含图纸空间布局里的，此前只读 Model、真实编号图 0 片玻璃），
    `sheets` 是切出来的小图（图号 / 图名 / 比例 / 项目），`pieces` 是模块按块属性 / 轮廓
    读出来的玻璃（编号 / 数量 / 宽高 / 配置 / 加工图号）。**pieces 未经核对**——转述时要说
    「图上读出来的」，不许当成料单里的数（铁律 3）。
    """
    path, note, _fid = _library_file(conn, args)
    if not path:
        return note
    p = Path(path)
    from bll.dwg.service import open_drawing, open_drawing_full

    got = open_drawing_full(p)
    if got.doc is not None:
        doc = got.doc
    else:
        # 通道没配好 / DWG 转不了：退回老路，拿到版本号 + 缩略图 + 中文原因（不抛）
        try:
            doc = open_drawing(p, convert_dwg=bool(args.get("convert_dwg", True)))
        except ValueError as e:
            return str(e)
        except OSError as e:
            return f"读取图纸出错：{e}"
        if got.why and got.why not in doc.warnings:
            doc.warnings.append(got.why)
    limit = min(int(args.get("limit") or 120), 400)
    texts = [t.text for t in doc.texts][:limit]
    payload = {
        "file": p.name,
        "取件说明": note,
        "dwg_version": doc.dwg_version,
        "dxf_version": doc.dxf_version,
        "layouts": list(getattr(doc, "layouts", []) or []),
        "layers": doc.layers[:40],
        "drawing_nos": doc.drawing_nos,
        "text_count": len(doc.texts),
        "texts": texts,
        "truncated": len(doc.texts) > limit,
        "warnings": doc.warnings,
    }
    if got.sheets is not None:
        idx = got.sheets
        payload["sheets_note"] = idx.note
        payload["sheets"] = [
            {"idx": s.idx, "title": s.title, "fields": dict(s.fields), "space": s.space,
             "how": "图框块" if s.kind == "frame" else "视口"}
            for s in idx.sheets[:limit]]
        payload["sheets_truncated"] = len(idx.sheets) > limit
        if idx.unreadable or idx.caveats:
            payload["sheets_caveats"] = list(idx.unreadable) + list(idx.caveats)
    if got.pieces is not None:
        px = got.pieces
        payload["pieces_note"] = px.note
        payload["pieces"] = [
            {"glass_no": x.glass_no, "qty": x.qty, "width": x.width, "height": x.height,
             "config": x.config, "drawing_no": x.drawing_no, "note": x.note,
             "sheets": x.sheets, "size_from": x.size_from, "flags": x.flags}
            for x in px.pieces[:limit]]
        payload["pieces_truncated"] = len(px.pieces) > limit
        if px.labels_only:
            payload["labels_only"] = [{"glass_no": x.glass_no, "qty": x.qty}
                                      for x in px.labels_only[:60]]
        if px.others:
            payload["others"] = [x.glass_no for x in px.others[:30]]
        if px.drawing_refs:
            payload["drawing_refs"] = dict(list(px.drawing_refs.items())[:80])
        if px.config_texts:
            payload["config_texts"] = px.config_texts[:20]
        payload["pieces_说明"] = ("玻璃清单是模块从图上按块属性 / 轮廓读出来的，未经核对；"
                                "转述时说明来自图纸，不要当成料单里的数")
    return _dump(payload)


def _link_drawing_no(conn: sqlite3.Connection, args: dict) -> str:
    """按图号查库里对应的料单行与任务单行（图纸↔单据的连接键）。"""
    nos = args.get("drawing_nos")
    if isinstance(nos, str):
        nos = [nos]
    if not isinstance(nos, list) or not nos:
        return "参数缺失：drawing_nos（图号，字符串或字符串数组）"
    from bll.dwg.service import link_drawing_nos, summarize_links

    links = link_drawing_nos(conn, [str(n).strip() for n in nos if str(n).strip()])
    return _dump({
        "summary": summarize_links(links),
        "links": [
            {"drawing_no": x.drawing_no,
             "material_lines": x.material_lines[:20],
             "task_lines": x.task_lines[:20]}
            for x in links
        ],
    })


# ---------------------------------------------------------------- 写操作（必过确认卡片）

# 常用功能（原记录库，kb_entries）的 kb_search / kb_add / kb_update / kb_confirm 四个工具 2026-10-08 删了
# （用户：「常用功能这个库直接删掉，用户的操作习惯可以 ai 总结直接存进个人记忆」，见 bll/knowledge/profile.py）。


# 可改字段白名单：金额/单价/明细行不在此列——那些走导入重建，不开放单点改
_ORDER_FIELDS = ("status", "order_date", "delivery_date", "project_name", "customer")


def _update_order_field(conn: sqlite3.Connection, args: dict) -> str:
    from bll.store.order_ops import order_field_zh, order_said, validate_order_field

    fld = str(args.get("field") or "").strip()
    value = str(args.get("value") or "").strip()
    if not fld:
        return "参数缺失：field（要改哪个字段）"
    if fld not in _ORDER_FIELDS:
        return validate_order_field(fld, value)  # 「字段「x」不允许改（可改：状态、制单日期…）」，名单写中文名（2026-12-06）
    why = validate_order_field(fld, value)      # 日期格式 / 客户名不许抹空（2026-09-04）
    if why:
        return why
    from bll.ai.role_gate import deny

    denied = deny("orders.edit", "，没有改。")   # 这个岗位用不了「改订单信息」（2026-11-02）
    if denied:
        return denied
    # 指一单走 find_order_arg（2026-10-23 只用订单号；看不见的那一单当找不到，2026-10-20）
    row, why = find_order_arg(conn, args, tail="，没有改")
    if row is None:
        return why
    if fld == "status":
        # 状态走界面同一个口子（2026-10-12）：只收那五个、记变更日志
        from bll.store.order_ops import set_status

        try:
            return set_status(conn, [row["id"]], value)
        except ValueError as exc:
            return str(exc)
    conn.execute(
        f"UPDATE orders SET {fld} = ?, updated_at = datetime('now', '+8 hours') WHERE id = ?",
        (value, row["id"]),
    )
    conn.commit()
    return f"{order_said(row)}的{order_field_zh(fld)}已改为「{value}」"


def _export_task_sheets_csv(conn: sqlite3.Connection, args: dict) -> str:
    from bll.exports import export_task_sheets

    try:
        path = export_task_sheets(conn, keyword=str(args.get("keyword") or "").strip())
    except ValueError as e:
        return str(e)
    except OSError as e:
        return f"导出文件写不出去：{e}"
    return f"已导出任务单到 {path}"


def _export_material_list(conn: sqlite3.Connection, args: dict) -> str:
    """导出料单。with_price=True 需账号有看价权限；下车间分单恒不含价格。"""
    from bll.exports import export_material_list

    with_price = bool(args.get("with_price", False))
    if with_price:
        try:
            from bll.auth.service import can_see_price

            allowed = can_see_price()
        except Exception as exc:  # noqa: BLE001 - 判不出权限一律按没有权限（同 price_allowed）
            import sys

            print(f"[tools] 看价权限判定失败: {exc!r}", file=sys.stderr, flush=True)
            return ("判不出当前账号有没有看价权限（权限模块没加载起来），带单价的料单先不导。"
                    "把 with_price 设为 false 可以导不含单价的提料分单。")
        if not allowed:
            return "当前账号没有查看价格的权限，只能导出不含单价的提料分单（把 with_price 设为 false）"
    try:
        path = export_material_list(conn, with_price=with_price)
    except ValueError as e:
        return str(e)
    except OSError as e:
        return f"导出文件写不出去：{e}"
    kind = "带单价料单" if with_price else "提料分单（下车间版，不含价格）"
    return f"已导出{kind}到 {path}"


# ---------------------------------------------------------------- 单号与归属（2026-09-04）
#
# 用户第 6 条：「可以通过 AI 去进行存储、管理和改写的操作，但是不能用于删除」。
# 所以这里只有新建单号 / 归属 / 记一条沟通记录 / 出订单文书；**本文件不 import
# bll/store/deletes.py**（tests/test_ai_no_delete.py 锁着）。都是写操作，走确认卡片。

def _create_order(conn: sqlite3.Connection, args: dict) -> str:
    """新建一单（写操作，过确认卡片）。订单号（JX 开头，ERP 出的）可以不给——ERP 里还没开单就空着，
    界面写「未提供」；2026-10-23 起不再出 LS 临时号（用户「只用订单号」）。"""
    from bll.store.order_ops import create_order

    customer = str(args.get("customer") or "").strip()
    try:
        oid, no = create_order(
            conn, customer=customer,
            project_name=str(args.get("project_name") or ""),
            order_date=str(args.get("order_date") or ""),
            delivery_date=str(args.get("delivery_date") or ""),
            order_no=str(args.get("order_no") or ""))
    except ValueError as exc:
        return str(exc)
    # 结果印在确认卡上：只说结果（2026-10-15 删了后面那句「文件、任务单、沟通记录可以归到它名下。」——那是下一步）。
    # 订单 id 照写：没有订单号的单，下一步只能按它点名
    no_said = f"订单号「{no}」" if no else "订单号未提供"
    return f"已新建订单（客户 {customer}，{no_said}，订单 id={oid}）。"


#: get_order 按关键词一次最多列几单
_ORDER_LIST_CAP = 20


def _list_orders(conn: sqlite3.Connection, keyword: str) -> str:
    """按客户名 / 项目名 / 订单号里的字列几单（只读）：不知道订单号、或那一单还没有订单号时先用它拿订单 id。"""
    from bll.auth import limits
    from bll.store.order_ops import order_no_text

    like = f"%{keyword}%"
    rows = _rows(conn.execute(
        "SELECT id, order_no, customer, project_name, status, order_date, delivery_date FROM orders"
        " WHERE (customer LIKE ? OR customer_raw LIKE ? OR project_name LIKE ? OR order_no LIKE ?)"
        + limits.order_clause() + " ORDER BY order_date DESC, id DESC LIMIT ?",
        (like, like, like, like, _ORDER_LIST_CAP + 1)))
    if not rows:
        return f"没有客户、项目或订单号里带「{keyword}」的订单"
    out = [{"订单 id": int(r["id"]), "订单号": order_no_text(r), "客户": r.get("customer") or "未提供",
            "项目": r.get("project_name") or "未提供", "状态": r.get("status") or "未提供",
            "下单日期": r.get("order_date") or "未提供", "交货日期": r.get("delivery_date") or "未提供"}
           for r in rows[:_ORDER_LIST_CAP]]
    payload: dict = {"订单": out}
    if len(rows) > _ORDER_LIST_CAP:
        payload["说明"] = f"只列了最近的 {_ORDER_LIST_CAP} 单，关键词再具体一点能缩小"
    return _dump(payload)


def _get_order(conn: sqlite3.Connection, args: dict) -> str:
    """按订单号（或订单 id）查一单（只读）：基本信息、名下单据数量。只给 keyword 时按客户 / 项目列几单
    （2026-10-23 只用订单号之后，没号的单只能这样先拿到订单 id）。"""
    from bll.store.customer_overview import order_summary
    from bll.store.order_ops import order_no_text

    keyword = str(args.get("keyword") or "").strip()
    pointed = bool(str(args.get("order_no") or "").strip() or args.get("order_id") not in (None, ""))
    if keyword and not pointed:
        return _list_orders(conn, keyword)
    order, why = find_order_arg(conn, args)
    if order is None:
        from bll.store.order_ops import is_order_no

        text = str(args.get("order_no") or "").strip()
        # 模型把客户名、项目名当订单号传进来（「冠鲁那单」）：说一句没找到，再按这几个字列几单
        probe = keyword or (text if text and not is_order_no(text) else "")
        if probe:
            return why + "\n" + _list_orders(conn, probe)
        return why
    from bll.store.order_ops import extra_order_nos

    oid = int(order["id"])
    counts = order_summary(conn, oid)
    # 一份合同分几单录进 ERP 的文件夹多记的几个号（2026-12-07 第 2 条）：都是这一单的，按哪个号查都落到这儿
    extra = extra_order_nos(conn, oid)
    lines = [
        f"订单号：{order_no_text(order)}" + (f"（这个文件夹另记的订单号：{'、'.join(extra)}）" if extra else ""),
        f"订单 id：{oid}",
        f"客户：{order.get('customer') or '未提供'}",
        f"项目：{order.get('project_name') or '未提供'}",
        f"状态：{order.get('status') or '未提供'}　来源：{order.get('source') or '未提供'}",
        f"下单日期：{order.get('order_date') or '未提供'}　交货日期：{order.get('delivery_date') or '未提供'}",
        # 文件两个数照 order_files 那一份判据数（`order_summary`，2026-10-04 第五波 W21），
        # 两数之和就是 order_files 列出来的份数；「导出与转出的」= `outputs`，含导出文书、台账、
        # 图纸文字清单、转格式产物（`exports` 只数导出文书，是资源页概况那一句的数，这里不用）
        f"任务单 {counts['task_sheets']} 张、料单 {counts['material_lists']} 份、合同 {counts['contracts']} 份、"
        f"报价 {counts['quotes']} 份、客户资料文件 {counts['files']} 份、本系统导出与转出的文件 {counts['outputs']} 份",
        # 不再报本机归档目录（2026-09-15 用户「所有链接本地盘的接口全都弃用」）：原先这里按
        # `folder.is_dir()` 写「还没建，没有文件归到它名下」，而上一行刚说过「客户资料文件 1 份」
        # ——文件全在云端、本机目录没建时两句必然对打，模型照后一句答就是「这一单没有文件」。
        (f"文件本体在云端：用 order_files 列出这 {counts['files'] + counts['outputs']} 份的编号，"
         "再按 file_id 读" if counts['files'] + counts['outputs'] else "这一单名下还没有任何文件"),
    ]
    # 「已制合同」里每一份录没录进 ERP（2026-12-12 一个文件夹几份已制合同各录一次，`erp_entry.attach_states`）：
    # erp_push 不给 file_id 时用的是唯一一份还没录的那一份，模型要知道是哪几份
    from bll.store.customer_overview import final_contract_rows

    finals = final_contract_rows(conn, oid)
    if finals:
        def erp_said(row: dict) -> str:
            nos = "、".join(str(n) for n in row.get("erp_nos") or [] if str(n or "").strip())
            if str(row.get("erp_status") or "") == "done":
                head = f"录进 ERP：{nos}" if nos else "录进 ERP 了"
                return head + ("，审核没走完" if row.get("erp_waiting") else "")
            return f"录到一半：{nos}" if nos else "没录进 ERP"
        lines.append("已制合同：" + "；".join(f"#{r.get('id')} {r.get('file_name') or '未提供'}（{erp_said(r)}）"
                                             for r in finals))
    return "\n".join(lines)


# 「填单据号」`set_doc_no` 2026-10-23 删了：单据号（S 打头）随「只用订单号」一起弃用（用户拍板），
# 工具名只在 `ui/widgets/chat_bubbles.ToolStrip._NAME_ZH` 里留个中文名，回放老对话时不摆英文码。

_ASSIGN_KINDS = ("file", "task_sheet", "chat_message")


def _assign_to_order(conn: sqlite3.Connection, args: dict) -> str:
    from bll.store.order_ops import bind_chat_messages, bind_files, bind_task_sheets

    kind = str(args.get("kind") or "").strip()
    ids = args.get("ids")
    unbind = bool(args.get("unbind", False))
    if kind not in _ASSIGN_KINDS:
        return f"kind 只能是 {' / '.join(_ASSIGN_KINDS)}"
    if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids) or not ids:
        return "参数缺失：ids（整数 id 列表）"
    if str(args.get("order_no") or "").strip() or args.get("order_id") not in (None, ""):
        order, why = find_order_arg(conn, args)
        if order is None:
            return why
        order_id = int(order["id"])
    elif unbind:
        order_id = None          # 显式要求取消归属
    else:
        # 漏传订单号不能静默变成「取消归属」（2026-09-04 复核意见）
        return _ORDER_ARG_MISSING + "。要取消归属请显式传 unbind=true"
    try:
        if kind == "file":
            # 看不见的那几份不挪、按原因说（2026-11-08 复核，`library_tools.split_hidden`）：原先照挪——
            # 只看收集完全的账号能把别处文件夹里的文件挪进自己看得见的一单，看不到知识库的人听到「是知识库里的原件」
            shown, hidden = _library_tools.split_hidden(conn, ids)
            said = bind_files(conn, order_id, shown) if shown else ""
            return said + _library_tools.hidden_refusal(conn, hidden, "没有动")
        if kind == "task_sheet":
            return bind_task_sheets(conn, order_id, ids)
        return bind_chat_messages(conn, order_id, ids)
    except ValueError as exc:
        return str(exc)


def _precheck_assign_to_order(conn: sqlite3.Connection, args: dict) -> str:
    """弹卡之前：要归的那几份文件（连同它们解析出的料单 / 合同 / 任务单）本来就全在这一单名下，当场回「本来就在」——
    2026-12-15 助手真跑：新文件进了单、它照做法又要「归到这一单」，卡上摆着挪到它本来就在的那一单等人点。
    只看文件；看不见的、编号认不出的、取消归属的、没点哪一单的交给 handler 说。"""
    from bll.store.order_ops import order_said

    ids = args.get("ids")
    if (str(args.get("kind") or "").strip() != "file" or args.get("unbind") or not isinstance(ids, list) or not ids
            or len(ids) > 900 or not all(isinstance(i, int) for i in ids)):
        return ""
    if not (str(args.get("order_no") or "").strip() or args.get("order_id") not in (None, "")):
        return ""
    order, _why = find_order_arg(conn, args)
    if order is None or _library_tools.split_hidden(conn, ids)[1]:
        return ""
    want = int(order["id"])
    ids = sorted(set(ids))
    holes = ",".join("?" * len(ids))
    rows = conn.execute(f"SELECT order_id FROM files WHERE id IN ({holes})", ids).fetchall()
    if len(rows) != len(ids):
        return ""
    for sql, params in ((f"SELECT order_id FROM material_lists WHERE file_id IN ({holes})", ids),
                        (f"SELECT order_id FROM task_sheets WHERE file_id IN ({holes})", ids),
                        (f"SELECT order_id FROM contracts WHERE file_id IN ({holes}) OR scan_file_id IN ({holes})", ids + ids)):
        rows = list(rows) + list(conn.execute(sql, params).fetchall())
    if any(r["order_id"] is None or int(r["order_id"]) != want for r in rows):
        return ""
    return f"本来就在{order_said(order)}名下，没有动。"


def _add_chat_note(conn: sqlite3.Connection, args: dict) -> str:
    from bll.store.chat_records import add_message
    from bll.store.order_ops import order_said

    customer = str(args.get("customer") or "").strip()
    content = str(args.get("content") or "").strip()
    if not customer or not content:
        return "参数缺失：customer（客户名）与 content（内容）都必填"
    order_id = None
    order = None
    if str(args.get("order_no") or "").strip() or args.get("order_id") not in (None, ""):
        order, why = find_order_arg(conn, args)
        if order is None:
            return why
        order_id = int(order["id"])
    sent_at = str(args.get("sent_at") or "").strip()
    if sent_at:
        from bll.store.chat_records import normalize_stamp

        sent_at = normalize_stamp(sent_at) or ""
        if not sent_at:
            return f"sent_at 格式不对，请用 YYYY-MM-DD HH:MM:SS（给的是「{args.get('sent_at')}」）"
    else:
        sent_at = clock.now_str()
    try:
        mid = add_message(conn, customer=customer, sender=str(args.get("sender") or "运营"),
                          content=content, sent_at=sent_at, order_id=order_id, source="ai")
    except ValueError as exc:
        return str(exc)
    where = f"，已归到{order_said(order)}" if order is not None else ""
    return f"已记入「{customer}」的沟通记录（id={mid}{where}）。"


# 原先这里还有 `_sync_crm`（从综合管理系统同步），2026-10-14 随若依的三个 AI 工具一起删了
# （用户「若依的工具全删」：若依 2026-10-09 起弃用）。同日第二轮若依整套删了（`bll/erp_link/` 与设置页那颗同步键）。


def _order_export_readiness(conn: sqlite3.Connection, args: dict) -> str:
    """「导出订单」/「导出合同」前的体检（只读）：明细有没有、价格齐不齐、甲方资料缺什么。
    单据本身由界面出（接单页那两个按钮 → 报价页 / 表单），AI 只能带路：open_page / open_form。"""
    from bll.exports_order import collect_order_sheet, price_status
    from bll.store.customers import get_customer

    order, why = find_order_arg(conn, args)
    if order is None:
        return why
    oid = int(order["id"])
    status = price_status(conn, oid)
    _data, missing = collect_order_sheet(conn, oid)
    lines = [f"{order_ref(order)}出订单文书的准备情况："]
    if status["lines"] == 0:
        lines.append("还没有料单明细，先在资源页导入料单。")
    elif status["missing"]:
        lines.append(f"共 {status['lines']} 片，其中 {status['missing']} 片没有价格"
                     "（料单不带价、报价也没算出来）——请用 open_page 打开报价页（pricing）报价。")
    else:
        note = f"，其中 {status['quote_covers']} 片取自最新一版报价" if status["quote_covers"] else ""
        lines.append(f"共 {status['lines']} 片，价格齐了{note}。")
    profile = get_customer(conn, str(order.get("customer") or ""))
    if profile is None:
        lines.append(f"客户「{order.get('customer') or '未提供'}」还没有客户资料，合同落款的甲方地址 / 开户行 / 电话要人工填。")
    else:
        blank = [label for key, label in (("contact", "联系人"), ("address", "地址"), ("bank", "开户行"),
                                         ("bank_account", "账号"), ("phone", "电话"))
                 if not str(profile.get(key) or "").strip() and not (key == "phone" and profile.get("mobile"))]
        lines.append("客户资料缺：" + "、".join(blank) + "。" if blank else "客户资料齐全，甲方落款能自动带出。")
    if missing:
        lines.append("其他缺项：" + "；".join(missing))
    lines.append("准备好了就用 open_form 打开表单，用户填完点生成即出单据。"
                 "**订单和合同是两种单据**：form=order 出厂里那份《订单》"
                 "（Excel 逐片明细，没有合同条款）；form=contract 出合同，表单顶上的"
                 "「合同版式」决定出加工承揽合同（Excel 逐片明细）还是大合同（Word 按配置汇总），"
                 "缺省两份都出。")
    return "\n".join(lines)


def _get_customer_info(conn: sqlite3.Connection, args: dict) -> str:
    from bll.store.customers import get_customer, list_customers, profile_lines

    name = str(args.get("customer") or "").strip()
    if not name:
        return "参数缺失：customer（客户名，可以是简称）"
    row = get_customer(conn, name)
    if row is None:
        hits = list_customers(conn, name, limit=8)
        if not hits:
            return f"没有叫「{name}」的客户资料"
        return "没有精确叫这个名字的客户，相近的有：" + "、".join(h["name"] for h in hits)
    return "\n".join(profile_lines(row))


def price_allowed() -> str:
    """AI 工具的看价门控（只此一份，对话里凡是交出单价金额的工具都调它）。返回空串 = 放行，否则是中文拒绝理由。

    原名 `_finance_allowed`，给若依那两个财务工具用；2026-10-14 那两个工具删了，报价、价目表那几个工具接着用它，
    改成公开名（`bll/ai/biz_tools.py` 在函数体里延迟导入）。

    **判不出就拒绝，不放行（2026-09-13 修）**：原先写的是 `except ImportError: allowed = True`，
    注释说「账号模块未就绪 = 单机模式」——这个前提是错的。单机模式的信号是 `auth.yaml` 的
    `enabled: false`，而 `can_see_price()` 自己已经处理了它（`via == "standalone"` 直接 True）；
    `bll.auth.service` 在本仓一直存在，所以那条分支只在**导入链真的坏掉**时触发，
    而它一触发就把回款、应收、发票逐笔明细静默发出去。判不出权限是「缺值」不是「无限制」，
    按铁律 3 该如实说不确定并拒绝。写法对齐 `activity/deliver_activity._sync_price_permission`
    ——那一处本来就是 `except Exception: allowed = False`「按保守处理」。
    """
    try:
        from bll.auth.service import can_see_price

        allowed = can_see_price()
    except Exception as exc:  # noqa: BLE001 - 判不出权限一律按没有权限
        import sys

        print(f"[tools] 看价权限判定失败: {exc!r}", file=sys.stderr, flush=True)
        return "判不出当前账号有没有看价权限，价格先不显示。"
    return "" if allowed else "当前账号没有查看价格的权限，价格不予显示。"


# 原先这里还有 `_get_customer_finance` / `_get_receivables`（读若依 CRM 的回款与应收），2026-10-14 删了，
# 连同只给它们用的 bll/erp_link/finance.py（用户「若依的工具全删」）。


def _update_customer_info(conn: sqlite3.Connection, args: dict) -> str:
    """改 / 录客户资料（写操作，确认卡片回显）。只增改不删；字段名册在 bll/store/customers.EDITABLE_FIELDS。"""
    from bll.store.customers import EDITABLE_FIELDS, create_customer, get_customer, update_customer

    name = str(args.get("customer") or "").strip()
    fields = args.get("fields")
    if not name:
        return "参数缺失：customer（客户全名）"
    # 2026-11-05 用户「没法通过 AI 会话成功添加客户」：只给一个名字（「新建客户 X」）原先一律回「参数缺失：fields」，
    # 模型交中文键（「联系人」「电话」）也整份被拒。现在新建时 fields 可以不给，中文名照名册换成键
    fields = _customer_fields(fields)
    row = get_customer(conn, name)
    if row is not None and not fields:
        return ("参数缺失：fields（要改的项，键 → 值），可用的键：" +
                "、".join(f"{k}（{v}）" for k, v in EDITABLE_FIELDS))
    try:
        if row is None:
            _cid, said = create_customer(conn, name, fields)
            return said
        return update_customer(conn, int(row["id"]), fields)
    except ValueError as exc:
        return str(exc)


#: 客户资料的中文叫法 → 列名（名册 `EDITABLE_FIELDS` 的中文名之外，再认几个常说的）
_CUSTOMER_FIELD_ALIASES = {"电话": "phone", "手机号": "mobile", "手机号码": "mobile", "邮箱": "email",
                           "账号": "bank_account", "开户银行": "bank", "业务员": "salesman", "分类": "category"}


def _customer_fields(fields) -> dict:
    """工具交来的 fields → {列名: 值}：键是名册里的列名或中文名都认；值是空的（None）不算要改的项。"""
    from bll.store.customers import EDITABLE_FIELDS

    by_label = {label: key for key, label in EDITABLE_FIELDS}
    out: dict = {}
    if not isinstance(fields, dict):
        return out
    for raw_key, value in fields.items():
        key = str(raw_key or "").strip()
        key = by_label.get(key) or _CUSTOMER_FIELD_ALIASES.get(key) or key
        if value is None:
            continue
        out[key] = value
    return out


# ---------------------------------------------------------------- 注册表

@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict
    handler: Callable[[sqlite3.Connection, dict], str]
    readonly: bool
    #: 作用面：
    #: - "data"：碰数据库/文件的工具，handler 在工作线程里跑（原有的全部）
    #: - "ui"：**操作界面**的工具（切页、定位、开表单）。handler 拿不到任何 Qt
    #:   对象，且工作线程禁碰控件——所以这类工具**不执行 handler**，改由
    #:   chat_service 抛 ui_action 事件，UI 在主线程里执行完再把中文结果回灌。
    surface: str = "data"
    #: surface="ui" 时的动作名（**字符串常量**——bll 不许 import ui，铁律 9）
    ui_action: str = ""
    #: 权限门槛（2026-08-30，用户反馈第 13 条）：
    #: "" = 任何会话可用；"maintenance" = 只有维护模式会话可用。
    #: 闸门在 chat_service（tool_schemas 过滤 + _process_queue + _exec_tool 两道硬拦）。
    requires_mode: str = ""
    #: 要哪一项维护权限（2026-09-29，`bll/auth/caps.py`：kb.edit / rules.edit / kb.review）；"" = 不要。
    #: 没有的人：tool_schemas 不给模型看（软闸），chat_service._denial 出卡片前与执行前各拦一次（硬闸）。
    #: 权限的真正判据在 bll 写函数里，这一格只是让模型别白出一张卡片。
    requires_cap: str = ""
    #: True = handler 是三参签名 fn(conn, args, ctx: ToolContext)——
    #: 需要知道「这是哪个会话的哪一轮」的工具（skill 的 source_ref）用它。
    #: 缺省 False 保持两参签名，既有工具与直接调 handler 的测试都不用动。
    needs_ctx: bool = False
    #: False = handler 不碰数据库（2026-10-12 联网查 `web_search`）：chat_service._exec_tool 不为它开连接，
    #: conn 传 None——库连不上时别的工具都回「要读数据库」，联网查不该被库挡住。缺省 True，既有工具一个不动。
    needs_db: bool = True
    #: **过渡件**（2026-12-06 起确认卡上那一句由 `brief` 交）：老的确认卡预览 fn(conn, args) -> list[str]，第一行
    #: 「动的是：…」。只剩 `normalize_add` 还挂着（它的登记行夹着术语库那批没提交的改动）；chat_service 把这几行读成
    #: 一个 Brief（`_preview_lines` → `tool_brief.from_card_lines`）。等术语库那批落库后迁成 brief，这一格连同那条通路一起删。
    preview: Callable | None = None
    #: True = 只给管理员（2026-10-14 用户「只给管理员删」：删价目行）。判据 `bll.auth.service.can_admin`（单机模式放行）；
    #: 不是管理员的人 tool_schemas 不给模型看，chat_service._denial 出卡片前与执行前各拦一次
    requires_admin: bool = False
    #: 写操作弹卡之前的检查（2026-10-14）：fn(conn, args) -> str，回一句原因 = 这一次做不了、不弹卡（原因回灌给模型）；
    #: 空串放行。给「此刻做不了」的情形用（比如那一场正从这台电脑上传）——别让人确认一个执行不了的操作
    precheck: Callable | None = None
    #: 写操作要不要弹确认卡（2026-11-05 用户「会话中对于指令的放行过于繁琐，最好让用户尽量少点按钮」，
    #: 拍板「只新增的直接做」）：True = 弹卡（缺省，改已有的、删除、让规则生效的都是这一种）；
    #: False = 只新增一条或只产一份文件的，不弹卡、直接执行，工具条照摆参数原值与结果；
    #: fn(conn, args) -> bool = 按这一次的参数判（比如交规则时带了 rule_id 是改已有的那一条，要弹卡）。
    #: 判不出（函数抛了）一律弹卡。readonly 的工具不看这一格
    asks: Callable | bool = True
    #: 写操作「要做的事」那一句（2026-12-06 用户：确认卡上「每次都不用自然语言告诉用户执行的指令和代码是什么意思」）：
    #: fn(conn, args, ctx) -> `bll.ai.tool_brief.Brief`——一句人话（编号换成名字、码换成中文）+ 逐项「中文名：值」+
    #: 逐件那几行 + 这一次动作的名字。确认卡第一行、直接执行的写操作的工具条上摆的就是它，随对话存档。
    #: `conn`：`needs_db=False` 的工具是 None；`ctx`：执行时那份 `ToolContext`（直接调用时可以是 None）。
    #: 契约（只读不写、句子与 handler 同源、看得见才点名、金额过同一道闸、只说事实）写在 `bll/ai/tool_brief.py` 文件头。
    #: 每个写工具都要写（`tests/test_tool_brief.py` 盯着；唯一还没迁的 `normalize_add` 由老的 `preview` 那几行读成
    #: 同一个形状，见上面 `preview` 那一格）。这一句出不来（抛了、句子是空的）就照参数逐项摆（`bll/ai/arg_labels.py`）
    brief: Callable | None = None
    #: 要这家厂的公司库里有哪一类数据才摆（2026-12-12，`bll/ai/company_data.KEYS`）："" = 不要；"price_adjust" = 联动调价台账；
    #: "order_package" = 订单包规则。库里没有那一类：tool_schemas 不给模型看（读的是对话服务一轮开头记下的那一份，不碰库），
    #: chat_service._denial 出卡片前与执行前各拦一次。一家厂、一份合同自己的约定，别的厂的工具表里不该有它们
    needs_data: str = ""


def cap_allowed(cap: str) -> bool:
    """工具上的 `requires_cap` 这个人有没有。「维护价格」走 `bll.pricing.books.can_edit_prices`（2026-12-03，管理员 + 授权的人，
    同设置页那道门）；别的照 `bll/auth/caps.has`。判不出一律当没有。"""
    try:
        from bll.auth import caps

        if cap == caps.PRICE_EDIT:
            from bll.pricing.books import can_edit_prices

            return bool(can_edit_prices())
        return bool(caps.has(cap))
    except Exception as exc:  # noqa: BLE001
        import sys

        print(f"[tools] 判权限失败: {exc!r}", file=sys.stderr, flush=True)
        return False


def admin_allowed() -> bool:
    """这个人是不是管理员（判不出一律当不是，fail closed）。"""
    try:
        from bll.auth.service import can_admin

        return bool(can_admin())
    except Exception as exc:  # noqa: BLE001
        import sys

        print(f"[tools] 判管理员权限失败: {exc!r}", file=sys.stderr, flush=True)
        return False


# ---------------------------------------------------------------- 要不要弹确认卡（ToolSpec.asks 的几个判据）
# 2026-11-05 用户拍板「只新增的直接做」：只新增一条、只产一份文件的写操作不弹卡；改已有的、删除、让规则生效的照旧弹。
# 同一个工具两种情形都有时按这一次的参数判。判据只看参数与库里有没有，不问模型（铁律 1）。

def _skill_propose_asks(conn, args: dict) -> bool:  # noqa: ARG001
    """交规则：给已有的那一条交改法（rule_id）、或交完当场生效（confirm_now）要弹卡；新提一条（含「我自己」的）直接交。"""
    args = args if isinstance(args, dict) else {}
    return bool(str(args.get("rule_id") or "").strip()) or bool(args.get("confirm_now"))


def _normalize_add_asks(conn, args: dict) -> bool:  # noqa: ARG001
    """归一词典加一条：有「维护 AI 规则」的人加进去当场生效（同确认规则），弹卡；没有的存成待确认，直接交。"""
    from bll.auth import caps

    return bool(caps.has(caps.RULES_EDIT))


def _customer_info_asks(conn, args: dict) -> bool:
    """本机客户资料：这家还没有就是新建，直接做；已经有了是改，弹卡。"""
    from bll.store.customers import get_customer

    name = str((args or {}).get("customer") or "").strip()
    if not name:
        return False                     # 名字都没给，handler 只会回一句参数缺失
    return get_customer(conn, name) is not None


#: 会删东西的工具（2026-12-14 从 `tests/test_ai_no_delete.py` 的名单挪进代码，那份名单照这一份核）。
#: 用户 2026-12-14：「明言ai需要能自动调用所有存在在明言大脑的功能……只要用户要求它调用，不需要确认直接调用就行。」
#: 拍板「除了删除都直接做」：用户这一句里要求了的写操作不弹确认卡（`chat_service._user_asked` 逐字核那几个字），
#: **这几个照旧恒弹卡**。新加一个会删东西的工具同一笔加进来（名单外的工具名不许像删除，测试盯着）。
DELETERS = frozenset({
    "file_delete", "order_delete", "kb_page_delete", "skill_delete", "memory_forget",
    "todo_delete", "price_rows_delete", "normalize_delete", "chat_session_delete",
    "brain_customer_delete", "brain_meeting_delete",
    "rule_sample_delete",          # 2026-10-16 规则学习：删规则样本（原件与员工那份文件不动）
    "kb_folder_edit",              # 2026-11-08 知识库文件夹：改名或删文件夹（页挪到上一层，页本身一字不动）
    "brand_table_edit",            # 2026-12-06 改流动价格表：其中删一类、删一个品牌、并回「其他」会删行
    "agent_delete",                # 2026-12-15 删一个人建的助手（它自己跑的设置一起关掉）
})

#: 写工具多带的那一格（2026-12-14）：用户这一句里要你做这件事的原话。程序核这几个字逐字在用户这一句里，核上了就不弹卡、直接做
#: （`chat_service._user_asked`）；交给 handler 之前拿掉，参数原值、确认卡、工具条都看不见它。删除类（`DELETERS`）不带这一格
USER_SAID = "user_said"
_USER_SAID_PROP = {
    "type": "string",
    "description": "用户这一句话里要你做这件事的原话（逐字摘几个字，例如「帮我把单价改成 260」里的「把单价改成 260」）。"
                   "用户这一句要求了这件事才填，填了系统核对后直接执行、不弹确认卡；是你自己判断要做的、用户没说，就别填（会弹确认卡）。",
}


def offers_user_said(spec) -> bool:
    """这个工具带不带 `user_said` 那一格：写工具、不是删除类。"""
    return spec is not None and not getattr(spec, "readonly", True) and getattr(spec, "name", "") not in DELETERS


def _with_user_said(parameters: dict) -> dict:
    """参数表里加上 `user_said`（不进 required）。不改原表。"""
    params = dict(parameters or {"type": "object", "properties": {}})
    props = dict(params.get("properties") or {})
    props[USER_SAID] = _USER_SAID_PROP
    params["properties"] = props
    return params


def asks_card(spec, conn_getter, args: dict) -> bool:
    """这一次调用要不要弹确认卡（`ToolSpec.asks`，见那一格的说明）。`conn_getter` 只在按参数判、又要读库时才调；
    判不出（抛了）一律弹卡——宁可多问一次，不许把该问的放过去。"""
    rule = getattr(spec, "asks", True)
    if rule is True or rule is False:
        return rule
    if not callable(rule):
        return True
    try:
        conn = conn_getter() if getattr(spec, "needs_db", True) else None
        return bool(rule(conn, args if isinstance(args, dict) else {}))
    except Exception as exc:  # noqa: BLE001 - 判不出就问人
        import sys

        print(f"[tools] {getattr(spec, 'name', '?')} 判要不要弹卡出错: {exc!r}", file=sys.stderr, flush=True)
        return True


@dataclass(frozen=True)
class ToolContext:
    """执行一次工具时的会话上下文（needs_ctx=True 的 handler 的第三参）。"""

    session_id: int
    mode: str
    #: 「session:12/turn:47」——skill 条目记这个就能追溯到哪次会话哪一轮
    source_ref: str
    #: 本轮工具**产出的文件**：[{file_id, name, path, note}]。handler 往里 append，
    #: chat_service 取走发 file_ready 事件，对话页摆成一张点得开的卡片
    #: （2026-09-20 用户「可以在会话中给到用户加工好的文件」）。
    #: frozen 的是这几个字段本身，列表内容照样可以改——这正是要的：handler 只往里塞，
    #: 换不掉整个口袋。
    outputs: list = field(default_factory=list)
    #: 用户点了「停止」没有。转格式那几条会调模型、跑几十秒，不接这个就停不下来
    #: （「停下来不写半截文件」的前提是停得下来）。拿不到就是 None = 不会停。
    should_stop: object = None
    #: **这个会话里用户刚放进对话的文件**，新的在前：[{file_id, name}]（2026-09-23 用户
    #: 「如果一个两个或者三个文件被前后脚放进对话框，然后马上要求使用功能，那么默认只读这几个」）。
    #: read_file / convert_file / check_files 不传编号时默认用它们，不去库里翻历史文件。
    context_files: list = field(default_factory=list)
    #: 这个会话里 `skill_check` 查过的草稿（`bll/rules/assistant.draft_key`）。chat_service 每个会话一份、跨轮留着，
    #: 交规则之前按它认「交的是不是查过的那一份」（2026-10-10 真 qwen 实测：3 次里 2 次没查就交了）。
    checked: set = field(default_factory=set)
    #: 「优化转换规则」那种对话的任务（`bll/rules/optimize.Task`，2026-11-01）；别的对话是 None。
    #: `rule_trial` / `contract_diff` 不写人工那份、原件、临时信息时按它与 `context_files` 里的角色挑
    rule_task: object = None
    #: 这一轮壳层交来的环境快照（`bll/agent/env.Snapshot` 的字典形，2026-12-12）：`screen_read` 从这里读屏幕上的页；
    #: 确认卡回程时换成点卡那一刻重新拼的那一份（`ChatService.resume(env=)`）。没交是空
    env: dict = field(default_factory=dict)


def _p(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or []}


def _ui_only(conn: sqlite3.Connection, args: dict) -> str:  # noqa: ARG001
    """surface="ui" 工具的兜底 handler——正常路径永远走不到这里。

    chat_service 见 surface="ui" 就改抛 ui_action 事件交给主线程执行（工作线程
    禁碰 Qt 控件）。留这个兜底是为了：万一有人绕过 chat_service 直接调 handler，
    得到的是一句实话，而不是一个假的成功（铁律 3）。
    """
    return "这条是界面动作，要由界面在主线程执行，后台不能代劳。"


def _app_guide(conn: sqlite3.Connection, args: dict) -> str:  # noqa: ARG001
    """软件自带的新手引导文案（2026-10-11）：某一页在侧栏哪儿、里面几件东西怎么用。

    读的是 `config/prompt_tour.md`——与界面第一次打开时冒的气泡同一份，所以「忘了就问明言AI」
    答出来的和当初看到的一个字不差。不碰库、不碰界面；`page` 认不得时交回能答的页名，不猜。
    """
    from bll.onboarding.tour import guide_text

    page = str(args.get("page") or "")
    question = str(args.get("question") or "").strip()
    parts = []
    if page or not question:
        parts.append(guide_text(page))
    if question:
        # 2026-10-14：新手引导只有十页、每页两三行，「怎么设提醒时间」「报价在哪」这类答不上；
        # 按问题从随包的《使用手册》里找最相关的几节原文（`bll/onboarding/manual.py`，零模型）
        try:
            from bll.onboarding import manual

            found = manual.answer_text(question)
        except Exception as exc:  # noqa: BLE001 - 手册读不出就只交引导文案
            import sys

            print(f"[tools] 使用手册检索出错: {exc!r}", file=sys.stderr, flush=True)
            found = ""
        parts.append(found or f"使用手册里没找到和「{question}」对得上的一节。")
    return "\n\n".join(p for p in parts if p)


def _screen_read(conn, args: dict, ctx) -> str:  # noqa: ARG001
    """此刻摆在屏幕上的页上写着什么（2026-12-12 用户第 8 条：「起码要读得到另外半边屏幕上的任务」）。

    读的是壳层这一轮交来的那一份（`ToolContext.env` 的 `screens`，`bll/agent/env.screen_text`）：发这一句那一刻、
    或点确认卡那一刻在界面线程上摘的字。不碰库、不碰界面、不问模型；这一轮没交（网页版）照实说没拿到。"""
    from bll.agent import env as env_mod

    if not env_mod.enabled():
        # `agent.env_note` 关着：界面上的字一个都不交（复核 2026-12-12：原先只是不摆这个工具，模型照名字调照样拿得到）
        return env_mod.NO_SCREENS
    return env_mod.screen_text(getattr(ctx, "env", None) or {}, str(args.get("page") or ""))


#: 知识库那几个带「段」（页签 = 文件夹的那两棵树）的工具共用的参数（2026-11-08，`bll/ai/kb_tools.py`）
_KB_SECTION_PROP = {"type": "string",
                    "description": "哪个页签：pages 公司知识（缺省）/ industry 行业通识（国标这类）"}

# 提议启用某个助手（2026-12-14，`bll/ai/assistant_tools.py`）
from bll.ai import assistant_tools as _assistant_tools  # noqa: E402
# 同一客户几单的返利汇总（2026-12-13，`bll/ai/rebate_tools.py`）
from bll.ai import rebate_tools as _rebate_tools  # noqa: E402
# 读公司 ERP 里的单子、按 ERP 的单汇总返利与出返利审批表（2026-12-14，`bll/ai/erp_tools.py`）
from bll.ai import erp_tools as _erp_tools  # noqa: E402
from bll.ai import relay_tools as _relay_tools  # noqa: E402


TOOLS: dict[str, ToolSpec] = {t.name: t for t in (
    ToolSpec("db_stats", "统计数据库里订单/合同/料单/任务单/文件的条数",
             _p({}), _db_stats, True),
    ToolSpec("db_status",
             "查现在连的是本机库还是公司云数据库（主机/库名/各表条数）。"
             "用户问「你能看到云数据库吗」「怎么查不到数据」「是不是没连上」，"
             "或者你查出来的条数明显不对（比如库里一单都没有）时，先用这个查清楚再回答。只读",
             _p({}), _db_status, True),
    ToolSpec("app_guide",
             "软件自带的用法说明：新手引导文案（某一页在侧栏哪儿、里面几件东西怎么用）+ 使用手册里和问题最相关的几节原文。"
             "用户问「X 在哪」「X 怎么用」「怎么做某件事」「忘了怎么操作」时先调它（把用户的问题原样放进 question），"
             "再照它的原话转述——它交回的是人写的说明，不是你编的；它没写的按钮、步骤一个字不补。只读，不碰库",
             _p({"page": {"type": "string",
                          "description": "页 key 或侧栏上的名字：首页 / 待办 / 资源 / 明言AI / 整理 / 核对 / "
                                         "知识库 / 客户 / 会话记录 / 设置；不给就每页一行「在哪」"},
                 "question": {"type": "string",
                              "description": "用户问的那件事（如「怎么设提醒时间」「报价在哪」），按它从使用手册里找"}}),
             _app_guide, True),
    # 2026-12-14 用户第 1、3 条：说到工作流程时相关的助手跳出来问要不要启用（`bll/ai/assistant_tools.py`）。
    # 只摆一张「启用 X？」的小卡，人点了才换；只在电脑版（`needs_data="desktop"`）
    ToolSpec("assistant_offer",
             "在对话里摆一张「启用某个助手？」的小卡（订单助手、总结规则、填设备参数、知识库引导、知识库维护、价目表维护、创建助手、"
             "用户自己建的助手——【他能用的助手】那一段列着），"
             "用户点「启用」才换过去，你不替他换。用户说到的事对得上某个助手、而眼前这个对话不在那个助手里时调：说到某一单的下单资料、"
             "审单缺什么、出合同、放进已制合同、录进 ERP 这一串 = 订单助手（带上那一单的 order_no 或 order_id，认不出是哪一单先问）；"
             "想照一单的原件和员工那份总结写法 = 总结规则；说到设备能做多大多厚 = 填设备参数；要把资料建进知识库 = 知识库引导；"
             "要整理改好知识库已有的东西 = 知识库维护；要改价、整理价目表 = 价目表维护；想把自己天天做的一件活建成助手 = 创建助手；"
             "说的事对得上他自己建的哪个助手的「什么时候用」= 那一个。用户明说要打开某个助手也调它。"
             "一句话里最多提一个，调完接着照常回答他这一句。只读，不改任何东西",
             _p(_assistant_tools.PROPS, ["assistant"]),
             _assistant_tools.assistant_offer, True, needs_ctx=True, needs_data="desktop"),
    ToolSpec("screen_read",
             "看此刻摆在屏幕上的页上写着什么：明言AI 旁边那一页、分屏的左右两格、单独窗口里的页、明言AI 占满窗口时底下那一页。"
             "每一轮「应用此刻的样子」那一段里每一页只摆了前几行，要看全（整张报告、全部文件、全部条目）调它。"
             "交回的是发这一句（或点确认卡）那一刻界面上的字，不是库里的记录；不在屏幕上的页照实说不在。只读，不碰库",
             _p({"page": {"type": "string",
                          "description": "页名（整理 / 核对 / 报价 / 资源…）或 左边 / 右边 / 单独窗口 / 小窗；不给就交全部在屏幕上的页"}}),
             _screen_read, True, needs_ctx=True, needs_db=False),
    ToolSpec("query_task_sheets", "按关键词查生产任务单（订单号/客户/项目/产品/业务员），返回单头列表（每张带它属于的订单号）",
             _p({"keyword": {"type": "string", "description": "检索关键词，空=全部"},
                 "limit": {"type": "integer", "description": "最多返回条数，默认 20"}}),
             _query_task_sheets, True),
    ToolSpec("get_task_sheet",
             "取一单的生产任务单完整内容（单头+明细行+备注）。一单的任务单常分成好几张，一次最多给 10 张，"
             "其余用 offset 接着取",
             _p({"order_no": ORDER_NO_PROP, "order_id": ORDER_ID_PROP,
                 "offset": {"type": "integer", "description": "从第几张接着取（0 起数）"}}),
             _get_task_sheet, True),
    ToolSpec("search_material_lines", "按玻璃编号/配置/图号关键词查料单明细行（不含价格）",
             _p({"keyword": {"type": "string"}, "limit": {"type": "integer"}}, ["keyword"]),
             _search_material_lines, True),
    ToolSpec("get_contract", "取一单的合同基本信息（不含金额价格；不指哪一单就取最近一份）",
             _p({"order_no": ORDER_NO_PROP, "order_id": ORDER_ID_PROP}), _get_contract, True),
    ToolSpec("get_check_report", "取最近一次信息核对的结果（规则/发现/级别）",
             _p({"limit": {"type": "integer", "description": "最多返回发现条数，默认 30"}}),
             _get_check_report, True),
    ToolSpec("order_files",
             "列出某一单名下库里登记的全部文件：file_id、单据类型、文件名、在哪儿（云端/本机缓存）。"
             "要读任何一份文件之前先调这个拿 file_id",
             _p({"order_no": ORDER_NO_PROP, "order_id": ORDER_ID_PROP}),
             _order_files, True),
    ToolSpec("recent_files",
             "列出文件编号：先列本会话里用户刚放进对话的那几份（标着「本会话刚放进来的」），"
             "再列库里最近登记的：file_id、文件名、单据类型、登记时间、挂在哪一单。"
             "用户说「刚才那份」「我放进来的文件」而你手上没有 file_id 时用它；刚放进来的优先",
             _p({"limit": {"type": "integer", "description": "库里最近登记的最多列几份，默认 10"}}),
             _file_tools.recent_files, True, needs_ctx=True),
    ToolSpec("read_file",
             "读一份文件的内容：PDF、Word（含老版 .doc）、RTF、txt、CSV、Excel（含老版 .xls、网页改名的假 Excel、"
             "Excel 2003 XML）、PowerPoint（.pptx，逐页）、CAD 图纸都认，返回正文与表格。"
             "用户让你看某份单据、问它里面写了什么时用这个。file_id 不传 = 用户最近放进来的那一份。"
             "长的读不完时结果里写着怎么接着读（offset / start_row），要处理整份就读完整份再动手。"
             "扫描件与照片没有电子文字，这条会如实说读不出并告诉你走哪条路",
             _p({"file_id": {"type": "integer", "description": "库里的文件编号（order_files / search_files / recent_files 查得到）；不传 = 用户最近放进来的那份"},
                 "max_chars": {"type": "integer", "description": "这次最多返回多少字正文，默认 6000，最多 40000"},
                 "offset": {"type": "integer", "description": "正文从第几个字接着读（0 起数）"},
                 "max_rows": {"type": "integer", "description": "每张表这次最多返回多少行，默认 200，最多 2000"},
                 "start_row": {"type": "integer", "description": "表格从第几行接着读（0 起数）"},
                 "table": {"type": "string", "description": "只读哪一张表（表名或序号 1、2…）；不给就几张表一起给"},
                 "pages": _file_tools.PAGES_PROP}),
             _file_tools.read_file, True, needs_ctx=True),
    ToolSpec("convert_file",
             "把一份或几份文件转成另一种格式（与整理页同一条路）：target 填 text 提取文字 / "
             "excel / pdf / word / images。转 Excel 时 layout 可以指定厂里的单据版式——"
             "order 订单、contract 加工承揽合同（附明细）、contract_flat 合同（不附明细）、"
             "detail 订货明细、statement 对账单（带序号）、statement_plain 对账单（不带序号）；"
             "转 Word 时 layout 填 big_contract 是工程玻璃定作加工合同（大合同）；"
             "另外四种不经过版式表：same 照原样排版（一份 PDF 搬成一模一样的 Excel）、"
             "glass_takeoff 玻璃尺寸统计（DWG/DXF 幕墙立面图）、drawing_sheets 图纸清单（DWG/DXF：玻璃 / 小图 / 图号对照）、"
             "detail_takeoff 玻璃尺寸表（DWG/DXF 加工图：插件出的一片一张详图，直接出配置 / 编号 / 弯钢半径 / 宽 / 高 / 数量 / 面积那张表），"
             "这四种 target 都填 excel；留空就由模型看着整理。转出来的文件会直接摆在对话里让用户点开。"
             "转 CAD（DXF）这里做不了，要去整理页定比例。直接执行，不弹确认卡",
             _p({"file_ids": {"type": "array", "items": {"type": "integer"},
                              "description": "要转的文件编号，可以几份一起转成一份；不传 = 用户本会话刚放进来的那几份"},
                 "target": {"type": "string",
                            "description": "text / excel / pdf / word / images"},
                 "layout": {"type": "string",
                            "description": "厂里的单据版式，只在 target=excel 时管用（big_contract 大合同只在 target=word 时管用）；"
                                           "留空=不指定"},
                 "notes": {"type": "string",
                           "description": "用户在对话里对这次转换的更正或补充，逐字转述（与原件冲突时以它为准）；没有就不传"},
                 "merge": {"type": "boolean",
                           "description": "几份 CAD 图纸转 PDF 时用：true = 并成一份，false = 分开转（每份一份）。"
                                          "先问用户要哪一种，问清了再填；别的情况不传"},
                 "pages": _file_tools.PAGES_PROP},
                ["target"]),
             _file_tools.convert_file, False, needs_ctx=True, precheck=_file_tools.precheck_convert_file,
             asks=False, brief=_file_tools.brief_convert_file),
    ToolSpec("check_files",
             "拿几份文件互相核对（与核对页的核对框同一条路，只读、不落库），"
             "出一份简单版报告。file_ids 是第一个框，compare_with 是第二个框"
             "（要「这两份对一对」时填它）；file_ids 不传 = 用户本会话刚放进来的那几份一起核对。"
             "扫描件与照片也读：先让视觉模型抄成文字（恒需人工核对）。"
             "use_ai=true 会让 AI 先看懂文件语义再让模块算数，慢一些。"
             "用户只要核几样、几片（「只核尺寸和数量」「BL-501 到 BL-510」「单价不用核」）时：focus 填他的原话，"
             "能读成的再填 aspects / skip / items；他没提就都不传（= 全部核）",
             _p({"file_ids": {"type": "array", "items": {"type": "integer"},
                              "description": "第一个核对框里放哪几份文件；不传 = 本会话刚放进来的那几份"},
                 "compare_with": {"type": "array", "items": {"type": "integer"},
                                  "description": "第二个核对框；只核对一批文件时留空"},
                 "use_ai": {"type": "boolean",
                            "description": "true = 叫 AI 先理解语义（数字仍由模块算）"},
                 "focus": {"type": "string",
                           "description": "用户这一次的核对要求，照他的原话；没提就不传"},
                 "aspects": {"type": "array", "items": {"type": "string", "enum": list(_CHECK_ASPECTS)},
                             "description": "只核哪几样（pieces 编号缺没缺重没重、size 尺寸、qty 数量、area 面积、"
                                            "price 单价金额、config 配置、total 合计、head 抬头（客户 项目 供方）、"
                                            "drawing 图号、text 文字（加工要求 备注）、process 工序）"},
                 "skip": {"type": "array", "items": {"type": "string", "enum": list(_CHECK_ASPECTS)},
                          "description": "不核哪几样（键同 aspects）"},
                 "items": {"type": "array", "items": {"type": "string"},
                           "description": "只核哪几片：玻璃编号，照文件里的写法（文件里没有的会在报告里照实说）"},
                 "pages": _file_tools.PAGES_PROP}),
             _file_tools.check_files, True, needs_ctx=True),
    ToolSpec("excel_read",
             "读一份 Excel 表格的内容（xlsx/xls）。用户让你看或改某份表时，"
             "先用这个把现状读出来——要改哪几行就读到哪几行，表长就用 start_row 接着读，别只看前面一段就动手。"
             "文件本体在云端，按 file_id 自动取回，不需要路径",
             _p({"file_id": {"type": "integer", "description": "库里的文件编号（order_files / search_files 查得到）"},
                 "sheet": {"type": "string", "description": "工作表名，空=第一张"},
                 "max_rows": {"type": "integer", "description": "这次读几行，缺省 300，最多 2000"},
                 "start_row": {"type": "integer", "description": "从第几行接着读（0 起数，缺省 0）"}}, ["file_id"]),
             _excel_read, True),
    ToolSpec("excel_set_cells",
             "改一份 xlsx 原件本身的若干单元格并保存（保存前自动备份原件）。只在用户明说要改原件本身时用；"
             "要加工一份表（改格、算数、插删行、排序、替换、格式）用 excel_process，另出一份、不弹卡。"
             "用户要改的格子**一次全交上来**（最多几千格，一张确认卡逐格摆原值与新值），别拆成好几批；"
             "单元格地址写 D5 这种格式；值以 = 开头就是写公式。写操作，需用户确认",
             _p({"file_id": {"type": "integer", "description": "库里的文件编号（order_files 查得到）；改完自动回传云端"},
                 "sheet": {"type": "string", "description": "工作表名，空=第一张"},
                 "cells": {"type": "array", "description": "要改的格",
                           "items": {"type": "object", "properties": {
                               "cell": {"type": "string"},
                               "value": {}}, "required": ["cell"]}}},
                ["file_id", "cells"]),
             _excel_set_cells, False, precheck=_precheck_excel_set_cells,
             brief=_core_briefs.brief_excel_set_cells),
    # 2026-12-16 用一句话加工一份 Excel / Word（`bll/ai/edit_tools.py` + `bll/docedit/`）：另出一份、原件不动，只产一份文件 → 不弹卡
    ToolSpec("excel_process", _edit_tools.EXCEL_DESCRIPTION,
             _p({"file_id": {"type": "integer",
                             "description": "要加工的那份表的文件编号；不传 = 用户本会话刚放进来的最近那一份"},
                 "sheet": {"type": "string", "description": "各步缺省在哪张工作表（不填 = 第一张）"},
                 "ops": {"type": "array", "description": "要做的几步，按顺序",
                         "items": {"type": "object", "properties": _edit_tools.EXCEL_OP_PROPS, "required": ["op"]}},
                 "name": {"type": "string", "description": "新文件叫什么（不带后缀）；用户没说就不传"}},
                ["ops"]),
             _edit_tools.excel_process, False, needs_ctx=True, asks=False, brief=_edit_tools.brief_excel_process),
    ToolSpec("word_read", _edit_tools.WORD_READ_DESCRIPTION,
             _p({"file_id": {"type": "integer",
                             "description": "Word 的文件编号；不传 = 用户本会话刚放进来的最近那一份"},
                 "start": {"type": "integer", "description": "从第几块接着读（一段或一张表算一块，从 1 数），缺省 1"},
                 "max_chars": {"type": "integer", "description": "这次最多读多少字，缺省 6000，最多 40000"}}),
             _edit_tools.word_read, True, needs_ctx=True),
    ToolSpec("word_process", _edit_tools.WORD_DESCRIPTION,
             _p({"file_id": {"type": "integer",
                             "description": "要加工的那份 Word 的文件编号；不传 = 用户本会话刚放进来的最近那一份"},
                 "ops": {"type": "array", "description": "要做的几步",
                         "items": {"type": "object", "properties": _edit_tools.WORD_OP_PROPS, "required": ["op"]}},
                 "name": {"type": "string", "description": "新文件叫什么（不带后缀）；用户没说就不传"}},
                ["ops"]),
             _edit_tools.word_process, False, needs_ctx=True, asks=False, brief=_edit_tools.brief_word_process),
    ToolSpec("skill_propose",
             "把一条 AI 规则记成待确认的提议（发现 AI 哪里做错了、厂里有新的写法要求，就用这个记下来）。"
             "确认之后才会真正约束 AI。任何人都能提议。已有一条说的是同一件事时，给 rule_id 交一份那一条的改法，"
             "别另起一条。交之前必须用 skill_check 查过要交的这一份（参数一模一样），没查过的交不上去。"
             "AI收件箱里「哪一项不算缺」的收件规则不在这里提（只在资源页那一单的「审单详情」页签上交）。新提一条直接执行，不弹确认卡；给已有那一条交改法（rule_id）或 confirm_now 当场生效的要用户确认",
             # 键的词表以 bll/knowledge/model.py 为准（FEATURES / LAYOUTS / STAGES）；inbox（收件核对）这一档
             # 对话里不收（kb_tools 文件头最后一条，2026-10-04）
             _p({"title": {"type": "string", "description": "一句话标题（规则之间互相指的时候靠它认）"},
                 "body": {"type": "string", "description": "规则正文：什么情况下该怎么写 / 怎么做"},
                 "feature": {"type": "string",
                             "description": "用在哪：chat 对话 / format 转格式 / check 核对 / scan 识图 / any 都用；"
                                            "缺省 chat；给了 rule_id 时不填就照那一条原来的。inbox（收件核对）不在这里提"},
                 "layout": {"type": "string",
                            "description": "转格式时用在哪种单据：contract 合同 / order 订单 / statement 对账单 / "
                                           "detail 订货明细 / drawing 图纸，几种用逗号接（如 contract,order,detail）；"
                                           "forms = 合同、订单、对账单；any = 都适用，缺省 any；"
                                           "给了 rule_id 时不填就照那一条原来的"},
                 # 规则不再按客户挑（2026-10-08 用户「客户这一栏，直接在规则里全局弃用」）：没有 customer / match_terms
                 "stage": {"type": "string",
                           "description": "对话时属于哪一步：intake 接单 / format 格式 / check 核对"
                                          " / quote 报价 / deliver 交付 / global 全阶段通用；只对用在对话里的规则"
                                          "才有意义，拿不准就填全阶段通用"},
                 "severity": {"type": "string",
                              "description": "must 必守（原文之后再点一次名）/ should 应当 / hint 提示；拿不准就 should"},
                 # 2026-10-09 规则中心：给已有的那一条交改法（人人可，确认之前生效的那一版不动）
                 "rule_id": {"type": "string",
                             "description": "改已有的那一条时填 skill_list 里它的 id（rule:N 或 shipped:…）；新提一条不填"},
                 # 2026-10-09 规则中心第 ⑧ 件：程序执行的规则与用户原话
                 "enforce": {"type": "string",
                             "description": "prompt（缺省，发给 AI 照做）/ program（程序执行：原件的加工要求里没写某一项工序时"
                                            "补本厂写法或问一句，不发给 AI；钱、数量、日期、抬头这些格子管不了；"
                                            "转出来的单据起什么文件名也是程序执行（type=file_name）；"
                                            "参数先用 skill_check 问清并校验）"},
                 "type": {"type": "string", "description": "enforce=program 时的类型：when_missing（加工要求里某一项工序原件没写）/ config_default（产品名称里没写钢化程度、胶片颜色或玻璃颜色）/ field_default（大合同上定金几天内付、付款方式、生产工期原件没写时预填）/ file_name（转出来的单据起什么文件名，参数 pattern）/ config_word（产品名称里某一种写法换成本厂的写法，参数 find / replace / where）/ req_numbering（加工要求编不编号，参数 how）/ size_order（没标宽高、只写了两个数的尺寸照书写先后填高宽，参数 first）"},
                 "params": {"type": "object",
                            "description": "enforce=program 时的参数：name / detect / value / mode / when（/ n），"
                                           "格式见 skill_check 交回的类型目录"},
                 "source_text": {"type": "string",
                                 "description": "用户在这段对话里说这条规则时的原话（逐字摘抄，分几句说的每句照抄、"
                                                "用「／」隔开，别改写、别加自己的话；只留档、不发给 AI）"},
                 "mine": {"type": "boolean",
                          "description": "true = 记成用户「我自己」的规则（只管他自己、不用审核、交了就生效）；"
                                         "用户说「我自己这么写」「只对我」时才填；缺省是公司共享、待确认"},
                 "confirm_now": {"type": "boolean",
                                 "description": "true = 交完当场确认生效（只对有「审核确认」权限的人管用，没有的照旧待确认）。"
                                                "用户明说「直接生效 / 直接确认」才填"}},
                ["title", "body"]),
             _kb_tools.skill_propose, False, needs_ctx=True, asks=_skill_propose_asks,
             brief=_kb_tools.brief_skill_propose),
    ToolSpec("skill_check",
             "交一条规则之前先查草稿（只读）：和已有的规则、等审的规则、程序护栏一起体检，交回和它矛盾 / 重复 / 与护栏相反的那几条；"
             "像「原件没写就补默认值 / 先问一句」的，交回程序执行的规则能做什么、参数怎么填；带了程序参数的当场校验。"
             "要花一次模型调用。skill_propose 交的必须是查过的这一份（参数一模一样，改过就再查）",
             _p({"title": {"type": "string"}, "body": {"type": "string"},
                 "feature": {"type": "string", "description": "同 skill_propose"},
                 "layout": {"type": "string", "description": "同 skill_propose"},
                 "stage": {"type": "string"},
                 "rule_id": {"type": "string", "description": "改已有的那一条时它的 id（它自己那一条不拿来比）"},
                 "enforce": {"type": "string"}, "type": {"type": "string"},
                 "params": {"type": "object"}}, ["body"]),
             _kb_tools.skill_check, True, needs_ctx=True),
    # 收件核对的规矩用一句话写（2026-10-18，`bll/inbox/plain`）：先翻译（只读），用户点头再存（写操作、过卡片）
    ToolSpec("inbox_rule_draft",
             "把用户关于 AI收件箱的一句话翻成程序认得的改动（某一项没收到算不算缺、只这一单不算缺、清单上加一项 / 停一项 / 改级别、"
             "撤掉某一条），交回程序读到的那一句、试跑结果、存不进去的原因和一份草稿。只读，要花一次模型调用。"
             "用户在说某一单时把订单号填进 order_no（还没有订单号的单填 order_id）",
             _p({"text": {"type": "string", "description": "用户那一句原话"},
                 "order_no": {"type": "string", "description": "他在说的那一单的订单号（JX 开头）；没点名就不填"},
                 "order_id": {"type": "integer", "description": "那一单还没有订单号时填它的订单 id；没点名就不填"}},
                ["text"]),
             _inbox_tools.inbox_rule_draft, True, needs_ctx=True),
    ToolSpec("inbox_rule_save",
             "把 inbox_rule_draft 交回的「草稿」原样存进去（一字不改，加上 order_no）。程序会重新认一遍再存。写操作，需用户确认",
             _p({"kind": {"type": "string", "description": "草稿里的 kind"},
                 "item": {"type": "string"}, "action": {"type": "string"},
                 "customers": {"type": "array", "items": {"type": "string"}},
                 "conds": {"type": "array", "items": {"type": "object"}},
                 "reason": {"type": "string"}, "name": {"type": "string"}, "type": {"type": "string"},
                 "options": {"type": "array", "items": {"type": "string"}}, "required": {"type": "boolean"},
                 "when": {"type": "object"}, "hint": {"type": "string"}, "level": {"type": "string"},
                 "ref": {"type": "string"}, "also_waive": {"type": "boolean"},
                 "order_no": {"type": "string"}, "order_id": {"type": "integer"}}, ["kind"]),
             _inbox_tools.inbox_rule_save, False, needs_ctx=True,
             brief=_inbox_tools.brief_inbox_rule_save, precheck=_inbox_tools.precheck_inbox_rule_save),
    ToolSpec("skill_list", "查看规则库里的规则（随程序发的与公司库里的都在；按适用 / 阶段 / 状态 / 关键词筛）",
             _p({"feature": {"type": "string",
                             "description": "chat / format / check / scan / inbox（收件规则：程序照它判 AI收件箱"
                                            "里哪一项算不算缺，不发给 AI），空=全部"},
                 "stage": {"type": "string"},
                 "status": {"type": "string",
                            "description": "pending 待确认 / confirmed 已确认 / hidden 已关掉，空=全部"},
                 "keyword": {"type": "string"},
                 "limit": {"type": "integer", "description": "这次列几条，缺省 50，最多 100"},
                 "offset": {"type": "integer", "description": "从第几条接着列（0 起数）"}}),
             _kb_tools.skill_list, True),
    ToolSpec("skill_get", "读一条规则的全文（skill_list 只给正文开头）：标题、正文、用在哪、状态、谁交的、程序执行的参数。只读",
             _p({"id": {"type": "string", "description": "skill_list 里 id 那一格（rule:N / ver:N / local:…）"}}, ["id"]),
             _kb_tools.skill_get, True),
    ToolSpec("skill_confirm",
             "把等审的规则确认（开始约束 AI）。要「审核确认」权限。确认之前会看一眼 AI 体检的结果，和别的规则打架的不确认、说出和谁打架。"
             "写操作，需用户确认",
             _p({"ids": {"type": "array", "items": {"type": "string"},
                         "description": "skill_list 里 id 那一格：等审的那一版 ver:N（或它那一条 rule:N）"}}, ["ids"]),
             _kb_tools.skill_confirm, False, requires_cap="kb.review",
             brief=_kb_tools.brief_skill_ids("确认")),
    ToolSpec("skill_reject",
             "驳回等审的规则：新提的整条没了；给已有那一条交的改法驳回之后，生效的那一版不动。要「审核确认」权限。写操作，需用户确认",
             _p({"ids": {"type": "array", "items": {"type": "string"},
                         "description": "skill_list 里 id 那一格：等审的那一版 ver:N（或它那一条 rule:N）"}}, ["ids"]),
             _kb_tools.skill_reject, False, requires_cap="kb.review",
             brief=_kb_tools.brief_skill_ids("驳回")),
    ToolSpec("skill_close",
             "关掉生效的规则（不再发给 AI，能重新打开）。要「维护 AI 规则」权限（自己的个人规则不用）。写操作，需用户确认",
             _p({"ids": {"type": "array", "items": {"type": "string"},
                         "description": "skill_list 里 id 那一格：rule:N 或 local:…"}}, ["ids"]),
             _kb_tools.skill_close, False, requires_cap="rules.edit",
             brief=_kb_tools.brief_skill_ids("关掉")),
    ToolSpec("skill_reopen",
             "重新打开关掉的规则（那一版重新发给 AI）。要「审核确认」权限。写操作，需用户确认",
             _p({"ids": {"type": "array", "items": {"type": "string"},
                         "description": "skill_list 里 id 那一格：rule:N"}}, ["ids"]),
             _kb_tools.skill_reopen, False, requires_cap="kb.review",
             brief=_kb_tools.brief_skill_ids("重新打开")),
    ToolSpec("skill_update",
             "修改一条规则（只改给到的字段）：交一份新的改法，确认之前生效的那一版不动。"
             "收件规则（收件核对）不在这里改。要「维护 AI 规则」权限（没有的人用 skill_propose 给 rule_id 交改法）。写操作，需用户确认",
             _p({"id": {"type": "string",
                        "description": "skill_list 里 id 那一格：rule:N / ver:N，随程序发的是 shipped:… 那一串"},
                 "title": {"type": "string"}, "body": {"type": "string"},
                 "feature": {"type": "string"}, "layout": {"type": "string"},
                 "stage": {"type": "string"}, "severity": {"type": "string"}}, ["id"]),
             _kb_tools.skill_update, False, requires_cap="rules.edit", brief=_kb_tools.brief_skill_update),
    ToolSpec("skill_delete",
             "删除规则库里的规则（程序规则删不了）；ver:N 是撤回那一份等审的改法。要「维护 AI 规则」权限（自己的个人规则不用）。"
             "删了就找不回来；只是不想让它生效用 skill_close。写操作，需用户确认",
             _p({"ids": {"type": "array", "items": {"type": "string"},
                         "description": "skill_list 里 id 那一格：rule:N（整条删）/ ver:N（撤回等审的改法）"}}, ["ids"]),
             _kb_tools.skill_delete, False, requires_cap="rules.edit",
             brief=_kb_tools.brief_skill_ids("删除")),
    ToolSpec("run_check",
             "重新跑一遍信息核对（拿库里的合同、料单、任务单互相对）。"
             "用户说「重新核对一下」「再对一遍」时用这个；只是想看上次结果就用"
             "get_check_report。会往库里写一次核对记录，直接执行，不弹确认卡",
             _p({"order_id": {"type": "integer",
                              "description": "只核对某一单；不给就核对最新的那一单"}}),
             _run_check, False, asks=False, brief=_core_briefs.brief_run_check),
    ToolSpec("compose_remark", "把若干工序备注条目按标准工序顺序排成一个规范备注块（不落库，仅排版）",
             _p({"entries": {"type": "array", "items": {"type": "object", "properties": {
                 "process": {"type": "string"}, "text": {"type": "string"}}}}}, ["entries"]),
             _compose_remark, True),
    ToolSpec("read_drawing_text",
             "读 DWG/DXF 图纸：图上文字与图号、切出的每张小图（图号/图名/比例/项目）、"
             "模块从图上读出的玻璃清单（编号/数量/宽高/配置/加工图号，未经核对）。"
             "DWG 需已配好 CAD 通道，未配则只返回版本信息与说明",
             _p({"file_id": {"type": "integer", "description": "库里的文件编号（order_files 查得到）；云端图纸自动取回"},
                 "limit": {"type": "integer", "description": "文字 / 小图 / 玻璃各最多返回多少条，默认 120"}},
                ["file_id"]),
             _read_drawing_text, True),
    ToolSpec("link_drawing_no", "按图号查库里对应的料单行与任务单行（图纸与单据的连接键）",
             _p({"drawing_nos": {"type": "array", "items": {"type": "string"},
                                 "description": "图号列表，如 [\"BLJG-201\"]"}},
                ["drawing_nos"]),
             _link_drawing_no, True),
    # 公司知识（2026-09-29）：查、提议、改、关掉、确认。提议人人可；关掉能恢复（AI 不能删）
    ToolSpec("kb_page_search",
             "查公司知识里的页（公司库里的 + 随程序发的 + 本机文件里的；按关键词找标题、正文、客户、命中词、标签；可按状态、"
             "文件夹（含子文件夹）、标签筛；能翻页）。每页带它在哪个文件夹、标签、原件（原文件名与大小，没有写「未提供」）。"
             "用户问公司知识里写了什么、想改哪一页时先用这个找到编号，要全文用 kb_page_get。只读",
             _p({"keyword": {"type": "string"},
                 "status": {"type": "string", "description": "pending 待确认 / confirmed 已确认 / hidden 已关掉，空=全部"},
                 "folder": {"type": "string",
                            "description": "只找这个文件夹里的（含它下面的子文件夹），如「工艺/钢化」；「未分类」= 没放进文件夹的"},
                 "tag": {"type": "string", "description": "只找带这个标签的"},
                 "limit": {"type": "integer", "description": "这次列几页，缺省 20，最多 100"},
                 "offset": {"type": "integer", "description": "从第几页接着列（0 起数）"}}),
             _kb_tools.kb_page_search, True),
    ToolSpec("kb_page_get",
             "读公司知识一页的全文（kb_page_search 只给开头），连同它在哪个文件夹、标签和原件。长的分段读：结果里写着下一次传多少 offset。"
             "「原件」带着 file_id 时，要看原件的内容用 read_file 传这个 file_id。只读",
             _p({"id": {"type": "string", "description": "kb_page_search 列出来的 id（公司库里的是数字，文件里的是一串）"},
                 "offset": {"type": "integer", "description": "从第几个字接着读（0 起数）"}}, ["id"]),
             _kb_tools.kb_page_get, True),
    # 参考资料检索（2026-09-30 第二期）：国标、作业指导书全文按条款切好，按问题找几段原文、带出处
    ToolSpec("search_reference",
             "按问题从资料库（国家标准、本厂作业指导书与公司知识）里检索几段原文，每段带出处"
             "（标准号 + 条号 / 资料名）。问国标或工艺怎么规定时用；一次没找到就换个说法再查。只读",
             _p({"query": {"type": "string", "description": "想查什么，用标准里可能出现的词，如「中空玻璃 露点」"},
                 "top_k": {"type": "integer", "description": "最多返回几段，默认 5"}}, ["query"]),
             _kb_tools.search_reference, True),
    # 联网查（2026-10-12）：由百炼在模型服务那边搜，handler 在 bll/ai/web_tools.py，不碰库
    ToolSpec("web_search",
             "联网搜索（由模型服务那边完成）：资料库里没有的标准（ASTM / EN / ISO 这类国外标准、没收录的国标）"
             "与网上才有的事用它。国标与工艺先用 search_reference 查资料库，没有再联网。"
             "回答时要说明来自网上并带上它给的来源（资料标题或网站名；平台多半不给网址），内容未经核实也要说一句。只读，不碰库",
             _p({"query": {"type": "string", "description": "要搜什么，一句话"},
                 "recency_days": {"type": "integer", "description": "只要最近多少天内的，不填不限"}}, ["query"]),
             _web_tools.web_search, True, needs_ctx=True, needs_db=False),
    ToolSpec("kb_page_propose",
             "提议一页公司共享的知识（存成待确认，确认之前不发给 AI）。任何人都能提议。新页落在「未分类」，"
             "这里不收文件夹与标签——要放进文件夹、打标签接着用 kb_page_classify。直接执行，不弹确认卡",
             _p({"title": {"type": "string"}, "body": {"type": "string"},
                 "kind": {"type": "string",
                          "description": "profile 客户档案 / case 案例 / doc 制度文档（缺省）；规则请用 skill_propose"},
                 "feature": {"type": "string",
                             "description": "适用哪个功能：any 都适用 / chat 对话 / format 转格式 / check 核对 / scan 识图 / "
                                            "quote 报价（报价页「相关知识」摆它、报价试算时交给你；只说口径，不改算出来的钱）"},
                 "match_terms": {"type": "string", "description": "命中词，顿号或逗号分开；原文里出现才带上这一页"}},
                ["title", "body"]),
             _kb_tools.kb_page_propose, False, asks=False, brief=_kb_tools.brief_kb_page_propose),
    ToolSpec("kb_page_update",
             "改公司知识的一页（只改给到的字段，改完退回待确认）。要「维护知识库」权限。写操作，需用户确认",
             _p({"id": {"type": "integer"}, "title": {"type": "string"}, "body": {"type": "string"},
                 "feature": {"type": "string"}, "match_terms": {"type": "string"}}, ["id"]),
             _kb_tools.kb_page_update, False, requires_cap="kb.edit",
             precheck=_kb_tools.precheck_kb_page_ids("改"), brief=_kb_tools.brief_kb_page_update),
    ToolSpec("kb_page_hide",
             "关掉公司知识的几页（不再发给 AI，能恢复）。要「维护知识库」权限。写操作，需用户确认",
             _p({"ids": {"type": "array", "items": {"type": "integer"}}}, ["ids"]),
             _kb_tools.kb_page_hide, False, requires_cap="kb.edit",
             precheck=_kb_tools.precheck_kb_page_ids("改"), brief=_kb_tools.brief_kb_page_ids("关掉")),
    ToolSpec("kb_page_delete",
             "删除公司知识的几页（只删公司库里的；随程序发的、本机文件里的删不了，只能关掉）。"
             "公司共享的要「维护知识库」权限，自己的个人页不用。删了找不回来；只是不想发给 AI 用 kb_page_hide。写操作，需用户确认",
             _p({"ids": {"type": "array", "items": {"type": "integer"}, "description": "kb_page_search 列出来的数字 id"}},
                ["ids"]),
             _kb_tools.kb_page_delete, False, brief=_kb_tools.brief_kb_page_ids("删除", owner=True),
             precheck=_kb_tools.precheck_kb_page_ids("删")),
    ToolSpec("kb_page_confirm",
             "把公司知识里待确认的页确认（开始发给 AI）。要「审核确认」权限。写操作，需用户确认",
             _p({"ids": {"type": "array", "items": {"type": "integer"}}}, ["ids"]),
             _kb_tools.kb_page_confirm, False, requires_cap="kb.review",
             precheck=_kb_tools.precheck_kb_page_ids("改"), brief=_kb_tools.brief_kb_page_ids("确认")),
    # 知识页的文件夹与标签、把文件存进知识库（2026-11-08 计划第七节，handler 在 kb_tools；写入口是 `bll/knowledge/classify.py`
    # 与 `doc_digest`）。分类只给人管资料、给明言AI 查资料，不改哪一页进提示词。弹不弹卡照计划那张表：新建文件夹、存文件
    # 只新增，直接做；改名删文件夹、给页分类改的是已有的，弹卡（卡上「动的是：…」由 preview 写）
    ToolSpec("kb_folder_list",
             "看公司知识（或行业通识）那一页签的文件夹树：全部、未分类、每个文件夹里有几页（含子文件夹），"
             "外加已有的标签与各带几页。要按文件夹或标签找页用 kb_page_search 的 folder / tag。只读",
             _p({"section": _KB_SECTION_PROP}),
             _kb_tools.kb_folder_list, True),
    ToolSpec("kb_folder_create",
             "在公司知识（或行业通识）里新建文件夹：路径一层一层用「/」隔开（「工艺/钢化」），缺的那几层一起建、已有的不重建。"
             "要「维护知识库」权限。只新增，直接执行，不弹确认卡",
             _p({"section": _KB_SECTION_PROP,
                 "folder": {"type": "string", "description": "要建的文件夹，如「工艺/钢化」"}}, ["folder"]),
             _kb_tools.kb_folder_create, False, requires_cap="kb.edit", asks=False,
             brief=_kb_tools.brief_kb_folder_create),
    ToolSpec("kb_folder_edit",
             "改一个文件夹的名字，或删掉它（连同下面的子文件夹；里面的页挪到上一层，顶层的进「未分类」，页本身一个字不动）。"
             "要「维护知识库」权限。写操作，需用户确认",
             _p({"section": _KB_SECTION_PROP,
                 "folder": {"type": "string", "description": "要改的那个文件夹，照 kb_folder_list 列出来的写法，如「工艺/钢化」"},
                 "action": {"type": "string", "description": "rename 改名 / delete 删除"},
                 "new_name": {"type": "string", "description": "改名时这一层的新名字（只写这一层，不带「/」）"}},
                ["folder", "action"]),
             _kb_tools.kb_folder_edit, False, requires_cap="kb.edit",
             brief=_kb_tools.brief_kb_folder_edit, precheck=_kb_tools.precheck_kb_folder_edit),
    ToolSpec("kb_page_classify",
             "给公司知识 / 行业通识的几页分类：放进一个已有的文件夹（folder；「未分类」= 从文件夹里拿出来）、加标签、去标签。"
             "只改分类，页本身一个字不动、不退回待确认。文件夹还没有就先用 kb_folder_create 建。"
             "公司共享的页要「维护知识库」权限，自己的个人页不用。写操作，需用户确认",
             _p({"ids": {"type": "array", "items": {"type": "string"},
                         "description": "kb_page_search 列出来的 id（公司库里的是数字，文件里的是一串）"},
                 "folder": {"type": "string",
                            "description": "放进哪个文件夹，如「工艺/钢化」；「未分类」= 从文件夹里拿出来；不给 = 不动文件夹"},
                 "add_tags": {"type": "array", "items": {"type": "string"}, "description": "要加的标签"},
                 "remove_tags": {"type": "array", "items": {"type": "string"}, "description": "要去掉的标签"}},
                ["ids"]),
             _kb_tools.kb_page_classify, False,
             brief=_kb_tools.brief_kb_page_classify, precheck=_kb_tools.precheck_kb_page_classify),
    ToolSpec("kb_file_import",
             "把库里的文件存进公司知识（或行业通识）：读出全文存一页参考资料、另写一页要点（行业通识只存全文），原件一起存。"
             "file_ids 不传 = 用户最近放进对话的那几份。已经导过的同一份只报「已有」的那一页、一个字不改。"
             "这里不收文件夹与标签，新存的页落在「未分类」；要放进文件夹、打标签接着用 kb_page_classify。"
             "没有「审核确认」权限的人存进去是待确认。只新增，直接执行，不弹确认卡",
             _p({"file_ids": {"type": "array", "items": {"type": "integer"},
                              "description": "库里的文件编号（recent_files / search_files 查得到）；不传 = 用户最近放进对话的那几份"},
                 "section": _KB_SECTION_PROP}),
             _kb_tools.kb_file_import, False, needs_ctx=True, asks=False, brief=_kb_tools.brief_kb_file_import),
    ToolSpec("update_order_field",
             "改订单主档的一个字段（仅限 status/order_date/delivery_date/project_name/customer；"
             "status 只能手改成 collecting 信息收集中 / complete 信息收集完全——信息补充中、信息N次补充完成由收件箱按资料自动标）。"
             "写操作，需用户确认",
             _p({"order_no": ORDER_NO_PROP, "order_id": ORDER_ID_PROP, "field": {"type": "string"},
                 "value": {"type": "string"}}, ["field", "value"]),
             _update_order_field, False, brief=_core_briefs.brief_update_order_field),
    ToolSpec("export_task_sheets_csv", "把任务单导出成 Excel 文件（存到数据盘 exports 目录）。直接执行，不弹确认卡",
             _p({"keyword": {"type": "string", "description": "只导匹配关键词的任务单，空=全部"}}),
             _export_task_sheets_csv, False, asks=False, brief=_core_briefs.brief_export_task_sheets_csv),
    ToolSpec("export_material_list",
             "导出料单 Excel。with_price=false 出下车间提料分单（不含单价，任何人可导）；"
             "with_price=true 出带单价版（需账号有看价权限）。直接执行，不弹确认卡",
             _p({"with_price": {"type": "boolean",
                                "description": "是否含单价列；下车间用一律 false"}}),
             _export_material_list, False, asks=False, brief=_core_briefs.brief_export_material_list),

    # ---- 订单与归属（2026-09-04 起；2026-10-23 只用订单号）----
    ToolSpec("create_order",
             "新建一单。order_no 是 ERP 里给这一单的订单号（JX 开头）：用户给了或单据上写着才填，不能编；"
             "ERP 里还没开单就不填，订单号空着（显示「未提供」），号到了再用 order_rename 填上。"
             "同一个订单号已经有一单会拒绝。新建直接执行，不弹确认卡",
             _p({"customer": {"type": "string", "description": "客户名（必填）"},
                 "project_name": {"type": "string"},
                 "order_date": {"type": "string", "description": "下单日期 YYYY-MM-DD，空=今天"},
                 "delivery_date": {"type": "string", "description": "交货日期 YYYY-MM-DD"},
                 "order_no": {"type": "string", "description": "订单号（JX 开头）；还没有就不填"}},
                ["customer"]),
             _create_order, False, asks=False, brief=_core_briefs.brief_create_order),
    ToolSpec("get_order",
             "按订单号（JX 开头；还没有订单号的单用 order_id）查一单：客户 / 项目 / 状态 / 日期、"
             "名下任务单 / 料单 / 合同 / 报价 / 文件数量。不知道订单号、或那一单还没有订单号时，"
             "只给 keyword（客户名或项目名里的字）列出几单和它们的订单 id。只读",
             _p({"order_no": ORDER_NO_PROP, "order_id": ORDER_ID_PROP,
                 "keyword": {"type": "string", "description": "客户名 / 项目名 / 订单号里的字（按它列几单）"}}),
             _get_order, True),
    ToolSpec("assign_to_order",
             "把文件 / 任务单 / 沟通记录归到某一单名下（文件会连带它解析出的料单/合同/任务单）。"
             "只改归属，不动内容。取消归属要显式传 unbind=true。写操作，需用户确认",
             _p({"order_no": {"type": "string", "description": "订单号（JX 开头；取消归属时可空，但须 unbind=true）"},
                 "order_id": ORDER_ID_PROP,
                 "kind": {"type": "string", "description": "file 文件 / task_sheet 任务单 / chat_message 沟通记录"},
                 "ids": {"type": "array", "items": {"type": "integer"},
                         "description": "要归属的记录 id 列表"},
                 "unbind": {"type": "boolean", "description": "true = 取消这些记录的订单归属"}},
                ["kind", "ids"]),
             _assign_to_order, False, brief=_core_briefs.brief_assign_to_order,
             precheck=_precheck_assign_to_order),
    ToolSpec("add_chat_note",
             "给某客户记一条沟通记录（如电话/口头沟通的要点），可归到某一单。直接执行，不弹确认卡",
             _p({"customer": {"type": "string"}, "content": {"type": "string"},
                 "sender": {"type": "string", "description": "发送人，空=运营"},
                 "sent_at": {"type": "string", "description": "YYYY-MM-DD HH:MM:SS，空=现在"},
                 "order_no": ORDER_NO_PROP, "order_id": ORDER_ID_PROP},
                ["customer", "content"]),
             _add_chat_note, False, asks=False, brief=_core_briefs.brief_add_chat_note),
    ToolSpec("order_export_readiness",
             "出订单文书（客户的大合同版式）前的体检：明细有没有、价格齐不齐、甲方资料缺什么，"
             "并告诉你下一步该用 open_page 去报价页还是 open_form 开合同表单。只读",
             _p({"order_no": ORDER_NO_PROP, "order_id": ORDER_ID_PROP}),
             _order_export_readiness, True),
    ToolSpec("get_customer_info",
             "查一个客户的资料：联系人、电话、地址、税号、开户行、账号、分类等。只读",
             _p({"customer": {"type": "string"}}, ["customer"]),
             _get_customer_info, True),
    ToolSpec("update_customer_info",
             "录入或修改**本机「客户资料」**（资源页「更多」里那一份，合同落款带甲方信息用；不是侧栏「客户」页）："
             "联系人 contact、联系电话 phone、手机 mobile、地址 address、"
             "税号 tax_no、开户行 bank、银行账号 bank_account、简称 short_name、备注 note 等。"
             "客户不存在就新建档案（fields 可以不给），新建直接执行；已有的改资料是写操作，需用户确认。"
             "用户只说「添加 / 新建客户」时用 brain_customer_create，不用这个",
             _p({"customer": {"type": "string"},
                 "fields": {"type": "object", "additionalProperties": {"type": "string"}}},
                ["customer"]),
             _update_customer_info, False, asks=_customer_info_asks,
             brief=_core_briefs.brief_update_customer_info),

    # ---- 界面动作（surface="ui"）----
    # 这几个的 handler 永远不会被调用（chat_service 见 surface="ui" 就改抛事件），
    # 但仍给一个诚实的兜底：万一将来有人绕过 chat_service 直接调 handler，
    # 得到的是一句「这条要由界面执行」，而不是一个假的成功。
    # 2026-09-24 改版（P5 并页）：页名换成侧栏上的新名字，并说清哪几页收在别的页里——
    # 用户只看得见侧栏，模型说「已打开订单页」「去词典页」，人照着找是找不到的。
    # **key 一个没改**（AI 侧的对外契约），`dwg` 删掉：图纸页 2026-09-05 就裁了，
    # 写在这里只会让模型去开一个不存在的页、被 ui_actions.resolve 拒掉。
    # 这里列的 key 必须覆盖 activity/ui_actions.KNOWN_PAGES（tests/test_p5_contract_text.py 锁着）。
    ToolSpec("open_page",
             "切换到某个界面。侧栏上的：首页、待办、资源、AI审单、报价、明言AI、整理、核对、知识库、客户、会话记录、车间、设置；"
             "交付收在资源里，归一词典、AI 规矩、公司知识、用户记忆收在知识库里，关于收在设置里；"
             "Excel 编辑和表单不在侧栏上，按需打开",
             _p({"page": {"type": "string",
                          "description": "页面 key：home 首页 / todos 待办（手写待办与提醒时间、会后待办） /"
                                         " orders 资源 / audit AI审单（各云文件夹缺什么、几份散文件先审） /"
                                         " chat 明言AI（就是你所在的对话） /"
                                         " format 整理 / check 核对 / kb 知识库 / settings 设置 /"
                                         " customers 客户（明言大脑服务器上的客户档案，与手机端同一份） /"
                                         " meetings 会话记录（手机上录的拜访录音、转写与复盘） /"
                                         " shop 车间（生产任务单的下发、勾单与标注） /"
                                         " pricing 报价（报价单；focus=prices 是价目表那一段：流动价格、加工费、"
                                         "约定价、本厂参数） / deliver 交付（在资源里） /"
                                         " dict 归一词典、AI 规矩、公司知识、用户记忆（在知识库里，打开 kb 落到的就是这一页；"
                                         "要定位到其中一栏用 focus_dict） /"
                                         " about 关于（在设置里） /"
                                         " excel Excel 编辑（按需打开） /"
                                         " form 表单（按需打开，开合同表单用 open_form）"}},
                ["page"]),
             _ui_only, True, surface="ui", ui_action="open_page"),
    ToolSpec("show_check_errors",
             "打开核对页并定位到问题列表（用户问「有什么问题/错在哪」时，先调 get_check_report"
             "读出内容再用这个把界面带过去）",
             _p({"severity": {"type": "string",
                              "description": "只看哪一级：error 错误 / warning 提醒，空=全部"}}),
             _ui_only, True, surface="ui", ui_action="show_check_errors"),
    ToolSpec("open_order",
             "打开资源页并进某一单的文件夹（它就成为当前单）。认得出是哪一单时给 order_id（get_order 列出来的编号；"
             "**没有订单号的单只能这样点名**）；否则给 keyword（订单号 JX…/客户名/项目名），几单都命中时打开的是第一个",
             _p({"order_id": {"type": "integer", "description": "订单编号（get_order / search_files 列出来的 id）"},
                 "keyword": {"type": "string", "description": "订单号（JX 开头）/客户名/项目名"}}),
             _ui_only, True, surface="ui", ui_action="open_order"),
    # 录进 ERP（2026-11-18，`bll/erp_api`）：只替人打开资源页那一单的「录进 ERP」那一窗——客户、产品、销售合同、审核到哪一级
    # 都在窗里给人看、给人挑，人点了「录进 ERP」才录，所以这里不弹确认卡（窗就是那一道确认）。网页版没有（ERP 口令只在本人电脑上）
    ToolSpec("erp_push",
             "把某一单录进公司的 ERP（不用人打开 ERP）：读 ERP、逐格对上，对不上的（客户、项目、业务员、产品、单价、销售合同、"
             "包装、交货日期…）在右边订单助手卡上一项一项问用户，最后一题摆要录的摘要，用户点了「录进 ERP」才录、录完审核"
             "（订单助手用不了时照旧打开「录进 ERP」那一窗）。**只录这一单「已制合同」里放着的最终合同**"
             "（order_files 里单据类型是已制合同的那几份）：几份已制合同各录一次 ERP、录出来的号都记在这个文件夹上；"
             "给 file_id 点名其中一份；不给就用唯一一份还没录进 ERP 的（get_order 列着哪几份录过了）。"
             "几份一起录给 file_ids，并给 merge：true = 这几份合成一张 ERP 单（合同一份、明细另一份，或几张加工单是同一单），"
             "false = 一份录一张、录完一张接着下一张；用户没说清是哪一种先问用户，别替用户定。"
             "已制合同里还没有合同时录不了——转出来的合同、合同草稿、待录入单都不算。**打开窗不写任何数据**，ERP 那边也没动",
             _p({"order_id": {"type": "integer", "description": "订单编号（get_order / search_files 列出来的 id）"},
                 "file_id": {"type": "integer",
                             "description": "要录的那份已制合同的文件编号（只有一份还没录进 ERP 时可不给）"},
                 "file_ids": {"type": "array", "items": {"type": "integer"},
                              "description": "几份已制合同一起录时它们的文件编号（要同时给 merge）"},
                 "merge": {"type": "boolean",
                           "description": "给了 file_ids 时：true 合成一张 ERP 单，false 一份录一张"}},
                ["order_id"]),
             _ui_only, True, surface="ui", ui_action="erp_push"),
    # 同一客户几单的返利（2026-12-13 用户：「能在明言AI里面汇总几个订单的返利，逻辑在于同一客户多订单」）：每一单就是那一单
    # 「返利明细」页签上那张返利审批表（人改过存过的照存的，没改过的照已制合同带出），几单合起来。带价：要看价权限
    ToolSpec("rebate_summary",
             "汇总同一个客户几单的返利：给 customer 汇总这一家的订单（全称、简称、别名都认），或给 order_nos / order_ids 只汇总"
             "那几单，可用 since / until 按下单日期筛。每一单就是订单文件夹「返利明细」页签上那张返利审批表（人改过存过的照存的，"
             "没改过的照已制合同、再照库里的明细带出；返利单价照录 ERP 时填的「返利平方单价」带，别的空着）：交回每一单的结算面积与"
             "返利总计、按产品（产品名称 + 合同单价 + 返利单价）并起来的、算得出的几单相加。有一行没填返利单价或没写全高宽数量的那一单"
             "算不出、不算进合计，交回里写着原因——照实转述，别替它补数。客户名对不上时交回相近的几家，问用户是哪一家。"
             "要看价权限。只读",
             _p(_rebate_tools.PROPS), _rebate_tools.rebate_summary, True, needs_ctx=True),
    ToolSpec("rebate_summary_file",
             "把 rebate_summary 那一份汇总出成一份返利汇总表 xlsx（汇总 / 按产品 / 明细三张表）放进对话里，参数同 rebate_summary。"
             "不登记进库。要看价权限。只产一份文件，直接执行",
             _p(_rebate_tools.PROPS), _rebate_tools.rebate_summary_file, False, needs_ctx=True, asks=False,
             brief=_rebate_tools.brief_rebate_summary_file),
    # 读 ERP（2026-12-14 用户：「很多erp里面的信息不知道能不能读到，今天锦绣前程张迪尝试用明言AI读取erp中某公司11月的所有订单
    # 然后出返利审批表，没有成功」）：用这个人自己存在电脑上的 ERP 账号读，不碰公司库；只在电脑版、本厂资料配了 ERP 地址时摆
    ToolSpec("erp_orders",
             "列公司 ERP 里的订单（读 ERP，不是明言大脑里的订单文件夹）：给 customer + since / until 列这一家这段日期的单，"
             "只给 since / until 列这段日期所有客户的单，给 order_nos 只读那几单。date_type 定按哪种日期筛（单据日期 = 下单那天，"
             "缺省；交货日期；审核日期）。交回每一单的订单号、几种日期、客户、项目、审核状态、片数、面积、结算面积、业务员、"
             "挂的销售合同，有看价权限时带金额。**不给订单号时必须给起始日期**（ERP 不带日期只交最近几天）。客户名在 ERP 客户档案里"
             "认不定时交回相近的几家，问用户是哪一家，不替他挑。只读",
             _p({k: _erp_tools.PROPS[k] for k in ("customer", "since", "until", "date_type", "order_nos")}),
             _erp_tools.erp_orders, True, needs_ctx=True, needs_db=False, needs_data="erp"),
    ToolSpec("erp_order_lines",
             "读 ERP 里几单的明细（一次最多 20 单）：每一行的序号、楼层编号、产品、宽、高、数量、面积、结算面积、挂的销售合同、"
             "加工要求；有看价权限时带单价、销售合同单价、返利平方单价。只读",
             _p(_erp_tools.LINE_PROPS, ["order_nos"]), _erp_tools.erp_order_lines, True, needs_ctx=True,
             needs_db=False, needs_data="erp"),
    ToolSpec("erp_rebate",
             "照 ERP 里的单汇总返利（ERP 里直接录的单也算，不用在明言大脑里有文件夹）：参数同 erp_orders。每一行的返利单价照"
             "那一行挂的销售合同上的「返利平方单价」，合同上读不到用订单行上的；两边写的不一样的那一行空着，交回里两边都摆、"
             "点名哪一单第几行——照实告诉用户、问他用哪一个，别替他挑。交回每一单的结算面积与返利总计、算得出的几单相加；"
             "有一行返利单价空着或高宽数量没写全的那一单算不出、不算进合计。要看价权限。只读",
             _p({k: _erp_tools.PROPS[k] for k in ("customer", "since", "until", "date_type", "order_nos")}),
             _erp_tools.erp_rebate, True, needs_ctx=True, needs_db=False, needs_data="erp"),
    ToolSpec("erp_rebate_file",
             "把 erp_rebate 那一份出成一张返利审批表 xlsx（厂里那张表原样：客户、项目、逐片、产品名称并格、合计、三行审批意见），"
             "这几单的行全并在一张表里、项目名称写这几单的项目，放进对话，不登记进库。参数同 erp_rebate。"
             "返利单价对不上、空着的格在表上空着等人填。要看价权限。只产一份文件，直接执行",
             _p({k: _erp_tools.PROPS[k] for k in ("customer", "since", "until", "date_type", "order_nos")}),
             _erp_tools.erp_rebate_file, False, needs_ctx=True, needs_db=False, needs_data="erp", asks=False,
             brief=_erp_tools.brief_erp_rebate_file),
    # ERP 中转库（2026-12-17 用户：「需要能用明言AI读取并调用任何这个库里的信息。」，`bll/ai/relay_tools.py`）：别人把这家厂的 ERP
    # 同步出来的一份 PostgreSQL 只读副本；只在公司库配置里有 relay 段时摆（`needs_data="relay"`）
    ToolSpec("relay_tables",
             "看 ERP 中转库里有哪些表、每张表有哪些列。中转库是这家厂的 ERP 同步出来的只读副本（PostgreSQL 方言），"
             "表和列都是 ERP 原样的名字。不给参数 = 列所有表（名字、估计行数、大小、列数、表注释）；给 tables = 列这几张表的列"
             "（列名、类型、列注释）。要查中转库里的东西，先用它看清表和列，再用 relay_query。要看价权限。只读",
             _p({"tables": {"type": "array", "items": {"type": "string"},
                            "description": "要看列的表名（不分大小写，可写成 schema.表名）；不给 = 列所有表"}}),
             _relay_tools.relay_tables, True, needs_ctx=True, needs_db=False, needs_data="relay"),
    ToolSpec("relay_query",
             "在 ERP 中转库里跑一条查询（只读副本，PostgreSQL 方言，只能写一条 SELECT 或 WITH ... SELECT）。"
             "**列名大小写混着、有中文，SQL 里表名和列名一律加双引号**。先用 relay_tables 看表和列；不清楚某一列装的是什么，"
             "先少取几行看看（LIMIT 5）。结果有行数上限（缺省 200、最多 1000）且总长有限，要合计、计数、分组就在 SQL 里做"
             "（sum / count / group by），别把大量明细取回来自己算；大表（几百万行）一定要带条件或聚合，查询有时限，超时会被停。"
             "交回 columns、rows、row_count、truncated（truncated 为真说明还有行没给）。要看价权限。只读",
             _p({"sql": {"type": "string", "description": "一条 PostgreSQL 的 SELECT 或 WITH 查询；表名列名加双引号"},
                 "max_rows": {"type": "integer", "description": f"最多给几行，缺省 {_relay_tools.DEFAULT_ROWS}，"
                              f"最多 {_relay_tools.MAX_ROWS}"}}, ["sql"]),
             _relay_tools.relay_query, True, needs_ctx=True, needs_db=False, needs_data="relay"),
    ToolSpec("relay_export",
             "把 ERP 中转库里的一条查询出成一张 xlsx（表头一行，数字、日期照数字、日期写）放进对话，不登记进库。sql 的写法同 "
             "relay_query（一条 SELECT 或 WITH，表名列名加双引号），最多出 10 万行，时限比 relay_query 长。title 是文件名。"
             "要看价权限。只产一份文件，直接执行",
             _p({"sql": {"type": "string", "description": "一条 PostgreSQL 的 SELECT 或 WITH 查询；表名列名加双引号"},
                 "title": {"type": "string", "description": "文件名里写什么，可以不给"}}, ["sql"]),
             _relay_tools.relay_export, False, needs_ctx=True, needs_db=False, needs_data="relay", asks=False,
             brief=_relay_tools.brief_relay_export),
    # 订单助手（2026-12-09，`bll/order_assist`）：让整理功能填合同预览（同预览上「填写」，只产一份草稿、不登记，不弹卡）；
    # 放进已制合同（同卡上那颗键，存进本单并改成已制合同——写操作，恒弹卡）
    ToolSpec("contract_fill",
             "让整理功能照这一单的原件把合同预览填出来（同资源页那一单文件夹里合同预览上的「填写」）：只产一份草稿，"
             "不登记、不放进已制合同；填好后人在预览上看、补空格。资料还缺的时候也能填，缺的格空着",
             _p({"order_id": {"type": "integer", "description": "订单编号（get_order / search_files 列出来的 id）"}},
                ["order_id"]),
             _ui_only, True, surface="ui", ui_action="contract_fill", brief=_assist_tools.brief_contract_fill),
    ToolSpec("contract_finalize",
             "把这一单眼前那一份合同预览存进本单并放进「已制合同」（同订单助手卡上的「放进已制合同」）。"
             "只在用户明说要放时发起；放进去之后才能录进 ERP。写操作，需用户确认",
             _p({"order_id": {"type": "integer", "description": "订单编号（get_order / search_files 列出来的 id）"}},
                ["order_id"]),
             _ui_only, False, surface="ui", ui_action="contract_finalize", brief=_assist_tools.brief_contract_finalize),
    ToolSpec("open_form",
             "在会话里打开一张可填写的表单（目前只有 contract 加工承揽合同）。"
             "表单会按库里的订单与报价预填，带不出来的字段留空并说明原因，用户填完"
             "再确认生成。**开表单不写任何数据**，生成时另有确认闸门",
             _p({"form": {"type": "string", "description": "表单名，如 contract"}}),
             _ui_only, True, surface="ui", ui_action="open_form"),
    # 2026-09-24 并页：词典与话术库那一页收进了知识库，描述跟着改；三个页签名与 tab 的取值一个没动
    #（ui_actions.resolve 认 remarks / normalize / skills 三个，原先这里漏了 skills）
    # 「我的记忆」（2026-10-06，`bll/knowledge/memory.py`）：只记这个人的习惯与说法，库里的事实不记
    ToolSpec("memory_list", "列出这个人记下的「用户记忆」（编号、用在哪、内容）。只读",
             _p({}), _memory_tools.memory_list, True),
    ToolSpec("memory_save",
             "把这个人的一条习惯或说法记进「用户记忆」，以后的对话 / 整理都会带上（换电脑登录同一个账号也在）。"
             "只记他自己的习惯与说法（「称呼我张工」「回答先说结论」「我出的单制单人写我的名字」），**不记库里的事实**（订单、金额、订单号——"
             "那些一律查库）。**单据怎么写、原件没写时补什么不记在这里**，哪怕只对他自己——那是 AI 规则"
             "（skill_check / skill_propose，只对他自己的带 mine=true）；他说「记一条规则」就是规则。"
             "用户明说「记住 / 以后都这样」才发起，别自己替他决定记什么。直接执行，不弹确认卡",
             _p({"text": {"type": "string", "description": "要记的那句话，用用户自己的说法"},
                 "scope": {"type": "string", "description": "用在哪：chat 对话 / format 整理 / any 都用；缺省 any"},
                 "layout": {"type": "string", "description": "只对某一种单据（contract / order / statement…）；不填=都适用"},
                 "customer": {"type": "string", "description": "只对某一家客户（写客户名）；不填=不分客户"}},
                ["text"]),
             _memory_tools.memory_save, False, asks=False, brief=_memory_tools.brief_memory_save),
    ToolSpec("memory_forget", "删掉「用户记忆」里的几条（先用 memory_list 拿编号）。只能删自己的。写操作，需用户确认",
             _p({"ids": {"type": "array", "items": {"type": "integer"}, "description": "要删的记忆编号"}},
                ["ids"]),
             _memory_tools.memory_forget, False, brief=_memory_tools.brief_memory_forget),
    ToolSpec("focus_dict",
             "打开知识库里的归一词典 / AI 规矩 / 公司知识 / 行业通识 / 用户记忆 / 原件并定位"
             "（用户问归一词典、AI 规矩、公司知识页怎么用或想改一条时带他过去）；公司知识、行业通识还能定位到某个文件夹",
             _p({"tab": {"type": "string",
                         "description": "normalize 归一词典 / skills AI 规矩 / pages 公司知识 / industry 行业通识（国标这类）/ "
                                        "memory 用户记忆 / originals 原件（知识库全部原件的管理页签）"},
                 "keyword": {"type": "string", "description": "定位关键词，可空"},
                 "folder": {"type": "string",
                            "description": "公司知识 / 行业通识里定位到哪个文件夹，如「工艺/钢化」；「未分类」也行；可空"}}),
             _ui_only, True, surface="ui", ui_action="focus_dict"),

    # ---- 2026-10-14：找文件、删除放开、换号、改单据类型（`bll/ai/library_tools.py`）----
    # 用户拍板「删除要放开到所有，可以推翻 9.04 的那一条，用户确定就行」：每个删除都是写操作、过确认卡片，
    # 卡片上由 `preview` 摆出删的是什么、删了能不能找回
    ToolSpec("search_files",
             "在全库里找文件：按文件名（关键词）、客户、订单号、单据类型、登记日期筛，新的在前，能翻页。"
             "用户说「找一下某某客户那份合同」「上个月的料单」时用它拿 file_id（只认一单名下的用 order_files）。只读",
             _p({"keyword": {"type": "string", "description": "文件名里的字"},
                 "customer": {"type": "string", "description": "客户名（按文件挂着的那一单找）"},
                 "order_no": {"type": "string", "description": "订单号（JX 开头）里的字"},
                 "doc_kind": {"type": "string", "description": "单据类型：合同 / 料单 / 任务单 / 底单 / 图纸 / 报价 / 转格式产物…（中文或码都行）"},
                 "date_from": {"type": "string", "description": "登记日期起 YYYY-MM-DD"},
                 "date_to": {"type": "string", "description": "登记日期止 YYYY-MM-DD（含这一天）"},
                 "limit": {"type": "integer", "description": "这次列几份，缺省 20，最多 100"},
                 "offset": {"type": "integer", "description": "从第几份接着列（0 起数）"}}),
             _library_tools.search_files, True),
    ToolSpec("file_delete",
             "删除库里的几份文件：档案记录连同由它解析出的任务单、料单、合同一起删（与资源页「删除」同一条路；原件不动）。"
             "删了找不回来。写操作，需用户确认",
             _p({"file_ids": {"type": "array", "items": {"type": "integer"}, "description": "要删的文件编号"}},
                ["file_ids"]),
             _library_tools.file_delete, False, brief=_library_tools.brief_file_delete),
    ToolSpec("file_parse",
             "把库里已经登记的一份文件解析入库：读成料单 / 合同 / 生产任务单的明细写进业务库（与对话里拖进文件点「解析入库」"
             "同一套解析，写回原来那条档案、不重复登记）。order_no / order_id 指挂到哪一单（合同也挂到这一单）；"
             "不填就照这份文件原来挂的。扫描件、图片、Word 不解析。写操作，需用户确认",
             _p({"file_id": {"type": "integer"},
                 "order_no": {"type": "string", "description": "挂到哪一单（订单号，JX 开头）；不填就照原来挂的"},
                 "order_id": ORDER_ID_PROP},
                ["file_id"]),
             _library_tools.file_parse, False, brief=_library_tools.brief_file_parse,
             precheck=_library_tools.precheck_file_parse),
    ToolSpec("file_set_kind",
             "改一份文件的单据类型（与资源页「改单据类型」同一条路）：合同 / 料单 / 任务单 / 底单 / 图纸 / 报价 / 未分类。写操作，需用户确认",
             _p({"file_id": {"type": "integer"},
                 "doc_kind": {"type": "string", "description": "改成哪一种（中文或码都行）"}}, ["file_id", "doc_kind"]),
             _library_tools.file_set_kind, False, brief=_library_tools.brief_file_set_kind,
             precheck=_library_tools.precheck_file_set_kind),
    ToolSpec("order_delete",
             "删除几单（订单）：只删订单那一行，名下的文件、任务单、料单、合同、报价、核对记录都解绑、内容都还在"
             "（与资源页删订单同一条路）。写操作，需用户确认",
             _p({"order_nos": {"type": "array", "items": {"type": "string"}, "description": "订单号（JX 开头）"},
                 "order_ids": {"type": "array", "items": {"type": "integer"},
                               "description": "还没有订单号的单用订单 id"}}),
             _library_tools.order_delete, False, brief=_library_tools.brief_order_delete),
    ToolSpec("order_rename",
             "填 / 改 / 清一单的订单号（ERP 里开了单、号到了就填上；填错了改成对的；new_no 传空串 = 清掉）。"
             "一个文件夹可以记几个订单号（几份已制合同各录一次 ERP），第一个是订单号、后面是另记的：只改订单号那一个用 new_no；"
             "加一个、删一个、换哪一个当订单号，用 new_nos 交这一单该记的全部号（第一个当订单号；空表 = 都清掉）。"
             "订单号只能照用户给的或单据上写的填，不能编；号的形态与一号一单由程序判（与资源页同一条路）。"
             "还没有订单号的单用 order_id 指。写操作，需用户确认",
             _p({"order_no": {"type": "string", "description": "这一单现在的订单号（JX 开头）"},
                 "order_id": ORDER_ID_PROP,
                 "new_no": {"type": "string", "description": "填成哪个订单号（JX 开头）；空串 = 清掉"},
                 "new_nos": {"type": "array", "items": {"type": "string"},
                             "description": "这一单该记的全部订单号（第一个当订单号；空表 = 都清掉）"}}),
             _library_tools.order_rename, False, brief=_library_tools.brief_order_rename,
             precheck=_library_tools.precheck_order_rename),
    ToolSpec("sessions_list", "列明言AI 的对话（编号、名字、最后更新、几条记录），删对话之前拿编号用。只读",
             _p({"keyword": {"type": "string", "description": "对话名字里的字"},
                 "limit": {"type": "integer", "description": "最多列几个，缺省 30"}}),
             _library_tools.sessions_list, True),
    ToolSpec("chat_session_delete",
             "删除几个明言AI 对话（连同里面的全部记录；眼前这个对话删不了）。删了找不回来。写操作，需用户确认",
             _p({"session_ids": {"type": "array", "items": {"type": "integer"}, "description": "sessions_list 里的编号"}},
                ["session_ids"]),
             _library_tools.chat_session_delete, False, needs_ctx=True,
             brief=_library_tools.brief_chat_session_delete),

    # ---- 2026-10-14：待办、AI 收件箱、报价与价目表、归一词典（`bll/ai/biz_tools.py`）----
    ToolSpec("todo_list", "列自己的待办（电脑版、网页版、手机同一张清单：个人待办与会后待办）：key、内容、提醒时间、到点没有、"
             "做完没有、来源、能不能改内容。只读",
             _p({"include_done": {"type": "boolean", "description": "true = 做完的也列；缺省只列没做完的"}}),
             _biz_tools.todo_list, True, needs_db=False),
    ToolSpec("todo_add",
             "记一条待办（个人待办，电脑版、网页版、手机都看得见），可以带提醒时间（到点会弹出来提醒）。直接执行，不弹确认卡",
             _p({"title": {"type": "string", "description": "要做的事"},
                 "remind_at": {"type": "string", "description": "提醒时间「YYYY-MM-DD HH:MM」（北京时间）；不提醒就不填"}},
                ["title"]),
             _biz_tools.todo_add, False, needs_db=False, brief=_biz_tools.brief_todo_add, asks=False),
    ToolSpec("todo_update",
             "改一条待办：内容、提醒时间（传空串 = 清掉提醒）、做完没有（todo_list 里拿 key；AI 提的会后待办只能改提醒、勾掉）。"
             "写操作，需用户确认",
             _p({"key": {"type": "string"}, "title": {"type": "string"},
                 "remind_at": {"type": "string", "description": "「YYYY-MM-DD HH:MM」；空串 = 清掉提醒"},
                 "done": {"type": "boolean"}}, ["key"]),
             _biz_tools.todo_update, False, needs_db=False, brief=_biz_tools.brief_todo_update),
    ToolSpec("todo_delete", "删掉几条待办（todo_list 里拿 key；AI 提的会后待办删不了）。删了找不回来。写操作，需用户确认",
             _p({"keys": {"type": "array", "items": {"type": "string"}}}, ["keys"]),
             _biz_tools.todo_delete, False, needs_db=False, brief=_biz_tools.brief_todo_delete),
    ToolSpec("inbox_status",
             "看一单的 AI 收件箱核对结论：收到了哪些项、没收到的、可推断的（还没人确认）、有冲突的、工厂能不能做 / 要外协。"
             "零模型、只读，与资源页文件夹里「审单详情」页签同一份判法",
             _p({"order_no": ORDER_NO_PROP, "order_id": ORDER_ID_PROP}),
             _biz_tools.inbox_status, True),
    ToolSpec("inbox_answer",
             "替用户补一单审单详情里的几项（同资源页「审单详情」页签上的补答）：answers 一项一条——key 是 inbox_status 里那一项的键"
             "（也认名字），action 是 fill（填写，给 value；单选只许选清单上的选项，「其他」写成「其他：具体那一句」）/ "
             "confirm（确认推断的那个值）/ waive（这一单不算缺，value 写理由）/ clear（撤回人答过的）。"
             "**值只照用户说的或资料里写的填，不许编**；用户说「照推荐来」就照订单助手卡上标了推荐的那几个值填。"
             "填空着的、确认推断的直接做；改人答过的、撤回、这一单不算缺会弹确认卡片",
             _p({"order_no": ORDER_NO_PROP, "order_id": ORDER_ID_PROP,
                 "answers": {"type": "array", "items": {"type": "object", "properties": {
                     "key": {"type": "string", "description": "哪一项（inbox_status 里的键或名字）"},
                     "action": {"type": "string", "description": "fill / confirm / waive / clear，缺省 fill"},
                     "value": {"type": "string", "description": "填的值；不算缺时写理由"},
                     "detail": {"type": "string", "description": "选了「其他」之类要写具体那一句时写在这里"}},
                     "required": ["key"]}}}, ["answers"]),
             _assist_tools.inbox_answer, False, precheck=_assist_tools.precheck_inbox_answer,
             asks=_assist_tools.asks_inbox_answer, brief=_assist_tools.brief_inbox_answer),
    ToolSpec("quote_preview",
             "按报价页的算法算一单的报价（逐行配置、面积、单价、金额，算不出的写原因，再给合计），不存。要看价权限。只读",
             _p({"order_no": ORDER_NO_PROP, "order_id": ORDER_ID_PROP,
                 "book_id": {"type": "integer", "description": "按哪一张价目表算（price_books 里拿）；不给照报价页的挑法"},
                 "brands": BRANDS_PROP, "profit": PROFIT_PROP}),
             _biz_tools.quote_preview, True),
    ToolSpec("quote_from_text",
             "照一段规格试算报价（还没建单的散单），不存、不建单。text 一行一种：配置 尺寸 片数，孔、孔径、门夹、弯钢半径照写"
             "（同报价页「规格」那一格的读法）；customer 可空（按这家客户挑价目表）。算法同报价页，算不出的写原因。"
             "要看价权限。只读",
             _p({"text": {"type": "string", "description": "规格原文，一行一种"},
                 "customer": {"type": "string", "description": "客户名（可空）"},
                 "brands": BRANDS_PROP, "profit": PROFIT_PROP}, ["text"]),
             _biz_tools.quote_from_text, True),
    ToolSpec("quote_save",
             "算一单的报价并存成新的一版（与报价页「报价」同一条路）。要看价权限。写操作，需用户确认",
             _p({"order_no": ORDER_NO_PROP, "order_id": ORDER_ID_PROP, "book_id": {"type": "integer"}}),
             _biz_tools.quote_save, False, brief=_biz_tools.brief_quote_save,
             precheck=_biz_tools.precheck_quote_save),
    ToolSpec("price_books",
             "看约定价的价目表：不给 book_id 列全部价目表（给谁用、现在在不在用、单价与另加的费用各几条）；给了列那一张的"
             "单价与另加的费用（带 id 与读成的一句）。只找某一条用 price_search。要看价权限。只读",
             _p({"book_id": {"type": "integer"}}),
             _biz_tools.price_books, True),
    ToolSpec("price_rows_delete",
             "删约定价的条目或加工费的格子：table 填 price_items（约定价的单价）或 price_rules（约定价里另加的费用、加工费的格子），"
             "ids 从 price_search / price_books / cost_cells 里拿。流动价格表的类别与品牌不用它删（用 brand_table_edit）。"
             "要有「维护价格」权限（管理员恒有）。删了找不回来。写操作，需用户确认",
             _p({"table": {"type": "string", "description": "price_items / price_rules"},
                 "ids": {"type": "array", "items": {"type": "integer"}}}, ["table", "ids"]),
             _biz_tools.price_rows_delete, False, brief=_biz_tools.brief_price_rows_delete,
             precheck=_biz_tools.precheck_price_rows_delete, requires_cap="price.edit"),
    # ---- 价目表维护（2026-12-06，`bll/ai/price_tools.py`）：搜条目、流动价格表改价以外的改动、加工费加一格、约定价加改、本厂参数。
    # 四个写工具恒弹确认卡（`asks` 缺省 True，新增也弹：价钱是全厂报价的底），卡上那一句与执行同一个计划函数
    ToolSpec("price_search",
             "在价目表里找条目：一个词搜流动价格（类别、品牌、「其他」里包含的品牌）、加工费（哪一格、厂家）、约定价（价目表名、给谁用、"
             "每一条读成的那一句）。keyword 里空格隔开的几个词都要有；where 只搜一处（brands 流动价格 / fees 加工费 / books 约定价），"
             "不写都搜。每条交回：在哪、编号（改价、改、删的时候用）、读作（带数与单位的一句）、在用。流动价格与加工费是内部成本价，"
             "要「维护价格」权限；约定价要看价权限。只读",
             _p({"keyword": {"type": "string", "description": "要找的词，空格隔开表示都要有"},
                 "where": {"type": "string", "description": "brands / fees / books，不写都搜"},
                 "limit": {"type": "integer", "description": "最多列几条，缺省 30，最多 100"}}, ["keyword"]),
             _price_tools.price_search, True),
    # ---- 联动调价（2026-12-10；2026-12-12 台账从随包配置挪进各厂自己的公司库，`bll/pricing/price_adjust.py`）：
    # 有的合同约定玻璃单价跟一个原片价联动，一份合同一份台账（原合同单价表 + 一版一版的价格确认书）。三个工具只给库里有台账的
    # 厂摆（`needs_data`）；数字全由程序照台账与公式算，模型不碰钱。描述里不写哪一家、哪份合同、哪个价格网站（随包发给每一家）
    ToolSpec("price_lookup",
             "查联动调价台账里的适用单价：有的合同约定玻璃单价跟一个原片价联动，公司库里记着那份合同的调价台账"
             "（原合同单价表 + 一版一版的价格确认书）。给下单日期与规格（照台账写法），程序照台账取那一天生效的版次、"
             "照公式算，交回适用单价（元/㎡）、版次与依据；规格写不对时交回台账里有的规格。公司库里有好几份台账时给 ledger"
             "（台账编号），只有一份不给。台账最新一版之后的原片价要用户给，或用 web_search 联网查。要看价权限。只读",
             _p({"order_date": {"type": "string", "description": "下单日期 YYYY-MM-DD"},
                 "spec": {"type": "string", "description": "规格，照台账写法"},
                 "ledger": {"type": "string", "description": "台账编号；公司库里只有一份台账时不填"}},
                ["order_date", "spec"]),
             _biz_tools.price_lookup, True, needs_data="price_adjust"),
    ToolSpec("wl_price_draft",
             "按一个新的原片价 B 出《价格确认书（草案）》xlsx：给下单日期与原片价 B（元/重箱，用户给的数，或联网查到、"
             "用户认了的数），程序照公司库里的联动调价台账算涨跌超没超阈值、每个原合同规格的新单价，出一份价格确认书草案，"
             "放进对话里。公司库里有好几份台账时给 ledger。要看价权限。只产一份文件，直接执行",
             _p({"order_date": {"type": "string", "description": "下单日期 YYYY-MM-DD"},
                 "b_per_crate": {"type": "number", "description": "原片价 B（元/重箱）"},
                 "ledger": {"type": "string", "description": "台账编号；公司库里只有一份台账时不填"}},
                ["order_date", "b_per_crate"]),
             _biz_tools.wl_price_draft, False, needs_ctx=True, asks=False, brief=_biz_tools.brief_wl_price_draft,
             needs_data="price_adjust"),
    ToolSpec("price_adjust_add_version",
             "给联动调价台账加一版（来了一份新的价格确认书）：confirm_date 确认日期、effective_date 生效日期（不早于台账里"
             "最新的一版）。按公式调价的一版：给原片价 B（b_per_crate 元/重箱，或 b_per_ton 元/吨）并把 by_formula 设成 true，"
             "公式参数和台账里的不一样才给 formula；单独定价的一版：给 items（每条一个规格的单价、厚度、备注）；两样可以都有。"
             "价格确认书上印着的调整后单价放进 examples（规格与单价），程序照公式重算比对，对不上不加。no 不给 = 接着台账里"
             "最大的版号往下编。数只照价格确认书上写的或用户说的填，不补、不换算、不自己算。公司库里有好几份台账时给 ledger。"
             "要有「维护价格」权限。写操作，需用户确认",
             _p({"ledger": {"type": "string", "description": "台账编号；公司库里只有一份台账时不填"},
                 "no": {"type": "integer", "description": "第几版；不填 = 接着最大的版号"},
                 "confirm_date": {"type": "string", "description": "确认日期 YYYY-MM-DD"},
                 "effective_date": {"type": "string", "description": "生效日期 YYYY-MM-DD（自这一天起下单的按这一版）"},
                 "b_per_crate": {"type": "number", "description": "原片价 B（元/重箱）"},
                 "b_per_ton": {"type": "number", "description": "原片价 B（元/吨）；只有元/吨时填它"},
                 "by_formula": {"type": "boolean", "description": "这一版按联动公式调价"},
                 "formula": {"type": "object", "description": "可空：这一版的公式参数和台账里的不一样时才给",
                             "properties": {
                                 "a_price_per_ton": {"type": "number", "description": "基准 A（元/吨）"},
                                 "threshold_pct": {"type": "number", "description": "涨跌不超过这么多（%）不调价"},
                                 "kg_per_m2_per_ton": {"type": "number", "description": "公式折算系数（kg/㎡）"},
                                 "cut_rate": {"type": "number", "description": "取材率"}}},
                 "items": {"type": "array", "description": "单独定价的规格（不参与联动公式）",
                           "items": {"type": "object", "properties": {
                               "spec": {"type": "string", "description": "规格，照台账写法"},
                               "price": {"type": "number", "description": "单价（元/㎡）"},
                               "thickness_mm": {"type": "number", "description": "玻璃厚度（mm），可空"},
                               "note": {"type": "string", "description": "备注，可空"}}}},
                 "examples": {"type": "array", "description": "价格确认书上印着的调整后单价，程序拿来核公式",
                              "items": {"type": "object", "properties": {
                                  "spec": {"type": "string", "description": "原合同规格，照台账写法"},
                                  "price": {"type": "number", "description": "调整后单价（元/㎡）"}}}},
                 "note": {"type": "string", "description": "这一版的备注"}},
                ["confirm_date", "effective_date"]),
             _biz_tools.price_adjust_add_version, False, brief=_biz_tools.brief_price_adjust_add_version,
             precheck=_biz_tools.precheck_price_adjust_add_version, requires_cap="price.edit",
             needs_data="price_adjust"),
    # ---- 订单包（2026-12-10；2026-12-12 规则从代码挪进各厂自己的公司库，`bll/parsers/wl_settle.py`）：总包发来的批次采购计划表、
    # 玻璃提料单、加工图。哪几张是补单、哪一张是送检、结算要附哪几样，是那一家总包、那一个项目自己的约定——
    # 三个工具只给配了订单包规则的厂摆（`needs_data`）；判据全在规则里，描述里不写哪个项目的编号
    ToolSpec("wl_classify_package",
             "给订单包里的一张玻璃提料单分类：补单 / 送检 / 常规。照公司库里的订单包规则判：编号在补单编号里、"
             "或应用部位写着补单记号的是补单；编号在送检编号里、或应用部位 / 发运地 / 备注写着送检记号的是送检；其余常规。只读",
             _p({"takeoff_no": {"type": "string", "description": "提料单编号"},
                 "application": {"type": "string", "description": "应用部位"},
                 "dispatch": {"type": "string", "description": "发运地（可多个拼在一起），可选"},
                 "remarks": {"type": "string", "description": "备注（可多行拼在一起），可选"}},
                ["takeoff_no", "application"]),
             _biz_tools.wl_classify_package, True, needs_data="order_package"),
    ToolSpec("wl_supplement_lookup",
             "补单按玻璃编号反查原单：在一单的玻璃提料单快照里找这几块玻璃，交回在哪份文件、第几行、配置与数量。"
             "原单不在这一单、或还没解析入库时照实说，不瞎连。只读",
             _p({"order_no": ORDER_NO_PROP, "order_id": ORDER_ID_PROP,
                 "glass_nos": {"type": "array", "items": {"type": "string"}, "description": "玻璃编号列表"}},
                ["glass_nos"]),
             _biz_tools.wl_supplement_lookup, True, needs_data="order_package"),
    ToolSpec("wl_settlement_check",
             "办结算要附的资料缺哪几样：照公司库里订单包规则写的那几样（名字、文件名里认哪几个词、要原件还是复印件），"
             "按一单的文件名查在不在；看不出是原件还是复印件。只读",
             _p({"order_no": ORDER_NO_PROP, "order_id": ORDER_ID_PROP}),
             _biz_tools.wl_settlement_check, True, needs_data="order_package"),
    # ---- 项目文件夹（2026-12-13，`bll/projects`、handler 在 `bll/ai/project_tools.py`）：一份框架合同下面挂几批订单文件夹，
    # 项目这一层串起来算（每批算价、合同累计、对账结算、改价影响、新规格、补单查原单）。数字全由程序照提料单与联动调价台账算；
    # 带钱的过看价闸；只读与只产文件的直接做，改项目 / 改批次 / 改行 / 移出 / 挪项目 / 建项目弹卡。描述里不写哪一家、哪个项目
    ToolSpec("project_list",
             "列公司库里的项目文件夹（一份框架合同一个项目，下面挂一批批订单文件夹）：编号、名字、需方、合同号、挂了几批。只读",
             _p({}), _project_tools.project_list, True),
    ToolSpec("project_overview",
             "一个项目的总览：挂了几批、累计面积、算进金额的累计与合同额（含补充协议）、超没超、保函要加多少、各规格累计对合同暂估量、"
             "台账里没有的规格、待定事项（一条一条：哪一批、缺什么）。project 给项目编号或项目名，只有一个项目时不给。"
             "金额要看价权限。只读",
             _p({"project": _project_tools.PROJECT_PROP}), _project_tools.project_overview, True, needs_data="project"),
    ToolSpec("project_batches",
             "一个项目的批次表：一批一行——文件夹编号（order_id，改批次时用）、提料单编号、下单日期与它从哪来（包名 / 人填的 / 导入那天）、"
             "计划到货、类别（常规 / 补单 / 送检）、几行几平方、取的是台账第几版的价、金额或收不收没定、待定几条。只读",
             _p({"project": _project_tools.PROJECT_PROP}), _project_tools.project_batches, True, needs_data="project"),
    ToolSpec("project_batch_detail",
             "一批逐行：每一行的行键与玻璃编号、配置、片数、计费面积、对到台账哪个规格（程序对上 / 人定）、单价与版次、金额、"
             "附加计费（卡槽、均质…）、缺什么；外加这一批的重发、并到别的批次、日期可疑这些说明。给 order_id，或 batch"
             "（提料单编号、文件夹名的一截）。只读",
             _p({"project": _project_tools.PROJECT_PROP, "order_id": {"type": "integer", "description": "文件夹编号"},
                 "batch": {"type": "string", "description": "提料单编号或文件夹名的一截"}}),
             _project_tools.project_batch_detail, True, needs_data="project"),
    ToolSpec("project_new_specs",
             "台账里没有的规格（按结构归成一组：几行、几片、多少平方、在哪几批）与要人挑规格的行（对上了台账里好几个）。"
             "新规格要谈价时接着用 project_new_spec_draft 出价格确认书草案。只读",
             _p({"project": _project_tools.PROJECT_PROP}), _project_tools.project_new_specs, True, needs_data="project"),
    ToolSpec("project_supplement_lookup",
             "补单按玻璃编号在整个项目里反查原单：这几块玻璃在哪几批（下单日期、类别、配置、片数、当时的单价与版次）。只读",
             _p({"project": _project_tools.PROJECT_PROP,
                 "glass_nos": {"type": "array", "items": {"type": "string"}, "description": "玻璃编号"}}, ["glass_nos"]),
             _project_tools.project_supplement_lookup, True, needs_data="project"),
    ToolSpec("project_price_impact",
             "改价影响试算（不改台账）：联动调价台账多一版之后，项目里哪几批的单价变、每批差多少、合计差多少、哪几个月的对账单"
             "出过要重出。给 version（一整版，写法同 price_adjust_add_version），或只给原片价 b_per_crate（元/重箱）与生效日期"
             " effective_date 试一版按公式调的。原片价只照用户给的或价格确认书上的。要看价权限。只读",
             _p({"project": _project_tools.PROJECT_PROP, "version": {"type": "object", "description": "试算的一整版（同 price_adjust_add_version 的参数）"},
                 "b_per_crate": {"type": "number", "description": "原片价 B（元/重箱）"},
                 "effective_date": {"type": "string", "description": "生效日期 YYYY-MM-DD"}}),
             _project_tools.project_price_impact, True, needs_data="project"),
    ToolSpec("project_statement",
             "出一个项目某个月的对账单 xlsx：这个月记了发货的、收钱那几批的每一行（单价、金额、附加计费），放进对话里；"
             "不收钱 / 收不收没定的那几批照实说没算进来。发货要先用 project_batch_set 记。要看价权限。只产一份文件，直接执行",
             _p({"project": _project_tools.PROJECT_PROP, "month": {"type": "string", "description": "月份 YYYY-MM"}}, ["month"]),
             _project_tools.project_statement, False, needs_ctx=True, asks=False,
             brief=_project_tools.brief_project_file, needs_data="project"),
    ToolSpec("project_supply_detail",
             "出一个项目的供货明细表 xlsx（结算要附的那一份：每一行发了什么、哪天发、单价金额），给了 months 只出那几个月。"
             "要看价权限。只产一份文件，直接执行",
             _p({"project": _project_tools.PROJECT_PROP,
                 "months": {"type": "array", "items": {"type": "string"}, "description": "月份 YYYY-MM，不给 = 全部"}}),
             _project_tools.project_supply_detail, False, needs_ctx=True, asks=False,
             brief=_project_tools.brief_project_file, needs_data="project"),
    ToolSpec("project_settlement_draft",
             "出一个项目的结算审定单草稿 xlsx：截到 until（含，不给 = 全部）发出去的、收钱那几批，按规格、单价、版次与附加计费归，"
             "含税 / 不含税 / 税金。没记发货、收不收没定、算不出的照实列出来。要看价权限。只产一份文件，直接执行",
             _p({"project": _project_tools.PROJECT_PROP, "until": {"type": "string", "description": "截到哪一天 YYYY-MM-DD"}}),
             _project_tools.project_settlement_draft, False, needs_ctx=True, asks=False,
             brief=_project_tools.brief_project_file, needs_data="project"),
    ToolSpec("project_new_spec_draft",
             "给台账里没有的规格出一份新增规格价格确认书草案 xlsx：每个新规格一行，单价只填用户给的（prices，spec 照"
             " project_new_specs 交回的结构一串写），没给的空着。要看价权限。只产一份文件，直接执行",
             _p({"project": _project_tools.PROJECT_PROP,
                 "prices": {"type": "array", "items": {"type": "object", "properties": {
                     "spec": {"type": "string", "description": "新规格（结构一串）"},
                     "price": {"type": "number", "description": "单价（元/㎡）"}}}}}),
             _project_tools.project_new_spec_draft, False, needs_ctx=True, asks=False,
             brief=_project_tools.brief_project_file, needs_data="project"),
    ToolSpec("project_create",
             "新建一个项目文件夹（一份框架合同）：key 项目编号（小写字母数字）、name 项目名，合同上有的照合同填——需方、工程名称、"
             "合同号、合同额、补充协议、税率、联动调价台账编号、各规格暂估量（键照台账的规格键）、附加计费（名字、单位、单价、数量从哪来："
             "u_total U 槽个数 / area 面积 / area_mm 面积乘厚度 / pieces 片数，when 是备注里认的词）、认批次用的提料单编号前缀与项目名称写法、"
             "下单后几天到货、账期几个月、保函百分比、备料算不算钱（合同没写就不填，等人定）。数只照合同或用户说的填。"
             "要看价权限。写操作，需用户确认",
             _p({**_project_tools.FIELD_PROPS, "key": {"type": "string", "description": "项目编号：小写字母、数字、_ . -"}},
                ["key", "name"]),
             _project_tools.project_create, False, brief=_project_tools.brief_project_create,
             precheck=_project_tools.precheck_project_create),
    ToolSpec("project_set",
             "改一个项目文件夹的记录：只给要改的那几格（写法同 project_create）；暂估量与设置逐项改，补充协议、附加计费、"
             "编号前缀、项目名称写法整串换。要看价权限。写操作，需用户确认",
             _p({**_project_tools.FIELD_PROPS, "project": _project_tools.PROJECT_PROP}),
             _project_tools.project_set, False, brief=_project_tools.brief_project_set,
             precheck=_project_tools.precheck_project_set, needs_data="project"),
    ToolSpec("project_link",
             "把订单文件夹挂进项目（一包一个批次文件夹）：order_ids 是文件夹编号。新挂的直接做；已经挂在别的项目里的挪过来（弹确认卡）。"
             "导入订单包时程序自己认得出的会自己挂。写操作",
             _p({"project": _project_tools.PROJECT_PROP,
                 "order_ids": {"type": "array", "items": {"type": "integer"}, "description": "文件夹编号"}}, ["order_ids"]),
             _project_tools.project_link, False, asks=_project_tools.project_link_asks,
             brief=_project_tools.brief_project_link, precheck=_project_tools.precheck_project_link),
    ToolSpec("project_unlink",
             "把订单文件夹移出项目（文件夹与里面的文件都还在，只是不再算进这个项目）。写操作，需用户确认",
             _p({"order_ids": {"type": "array", "items": {"type": "integer"}, "description": "文件夹编号"}}, ["order_ids"]),
             _project_tools.project_unlink, False, brief=_project_tools.brief_project_unlink, needs_data="project"),
    ToolSpec("project_batch_set",
             "按这一次的情况改一批：order_date 下单日期（人填的压过包名；给空串 = 退回照包名认）、category 类别（常规 / 补单 / 送检；"
             "空串 = 照订单包规则认）、charge 补单送检收不收钱（收 / 不收；空串 = 待定）、bill_spare 这一批的备料算不算钱（null = 照项目）、"
             "delivered_on 记一次发货（加 glass_nos 只记那几块，不给 = 剩下的全部）、separate 这几张提料单不是重发、单算。"
             "只给要改的那几格。写操作，需用户确认",
             _p({"order_id": {"type": "integer", "description": "文件夹编号"},
                 "order_date": {"type": "string", "description": "下单日期 YYYY-MM-DD"},
                 "category": {"type": "string", "description": "常规 / 补单 / 送检"},
                 "charge": {"type": "string", "description": "收 / 不收"},
                 "bill_spare": {"type": "boolean", "description": "备料算不算钱"},
                 "delivered_on": {"type": "string", "description": "发货日期 YYYY-MM-DD"},
                 "glass_nos": {"type": "array", "items": {"type": "string"}, "description": "这次发了哪几块玻璃"},
                 "note": {"type": "string", "description": "发货备注"},
                 "separate": {"type": "array", "items": {"type": "string"}, "description": "单算的提料单编号"}},
                ["order_id"]),
             _project_tools.project_batch_set, False, brief=_project_tools.brief_project_batch_set,
             precheck=_project_tools.precheck_project_batch_set, needs_data="project"),
    ToolSpec("project_line_set",
             "按这一次的情况改一批里几行的算法：glass_nos（或 all_lines 整批）挑行；spec 按台账哪个规格算（空串 = 照程序对）、"
             "skip 这几行不算钱、extras 附加计费开关（{名字: true/false}，名字照项目里写的）。只给要改的。写操作，需用户确认",
             _p({"order_id": {"type": "integer", "description": "文件夹编号"},
                 "glass_nos": {"type": "array", "items": {"type": "string"}, "description": "玻璃编号或行键"},
                 "all_lines": {"type": "boolean", "description": "整批每一行"},
                 "spec": {"type": "string", "description": "台账里的规格键"},
                 "skip": {"type": "boolean", "description": "不算钱"},
                 "extras": {"type": "object", "description": "附加计费开关 {名字: true/false}"}},
                ["order_id"]),
             _project_tools.project_line_set, False, brief=_project_tools.brief_project_line_set,
             precheck=_project_tools.precheck_project_line_set, needs_data="project"),
    # 2026-12-14 用户：助手要能在项目的时间线里新加一批（同时间线最后那张「+」）。只新建、只挂新建的那一个，直接做
    ToolSpec("project_batch_new",
             "在项目里新建一批：新建一个订单文件夹（需方照项目），挂进这个项目的时间线。title 是文件夹名（订单包的包名，"
             "或用户说的叫法；不给 = 项目名）；order_no 只填用户给的或单据上写着的订单号；order_date 下单日期 YYYY-MM-DD"
             "（不给 = 今天）。文件放进去用 assign_to_order。只新建一个，直接执行，不弹确认卡",
             _p({"project": _project_tools.PROJECT_PROP,
                 "title": {"type": "string", "description": "文件夹名（订单包的包名）"},
                 "order_no": {"type": "string", "description": "订单号；没有就不填"},
                 "order_date": {"type": "string", "description": "下单日期 YYYY-MM-DD"}}),
             _project_tools.project_batch_new, False, asks=False, brief=_project_tools.brief_project_batch_new,
             precheck=_project_tools.precheck_project_batch_new, needs_data="project"),
    ToolSpec("brand_table_edit",
             "改流动价格表（改价以外的）：加一类、改一类、删一类、加一个品牌、改「其他」里包含谁、把「其他」里的一家单列出来、"
             "把单列的一家并回「其他」、设缺省品牌、品牌改名、删一个品牌、上移下移。ops 一次交几处、照先后做；"
             "类别与品牌写表上的名字（照 brand_prices / price_search），不写编号，对不上、重名不猜。改价不用它（用 cost_price_update）。"
             "价 amount 只照用户说的填，没说就不写（先空着）。要有「维护价格」权限（管理员恒有）。写操作，需用户确认",
             _p({"ops": {"type": "array", "items": {"type": "object", "properties": {
                     "op": {"type": "string",
                            "enum": ["add_category", "edit_category", "delete_category", "add_brand", "set_members",
                                     "split_out", "merge_back", "set_default", "rename_brand", "delete_brand", "move"],
                            "description": "add_category 加一类 / edit_category 改一类的名字、颜色、厚度 / delete_category 删一类连同它的品牌 / "
                                           "add_brand 加一个品牌 / set_members 改「其他」里包含谁（全量）/ split_out 把「其他」里的一家单列出来 / "
                                           "merge_back 把单列的一家并回「其他」/ set_default 设缺省品牌 / rename_brand 品牌改名 / "
                                           "delete_brand 删一个品牌 / move 上移下移"},
                     "category": {"type": "string", "description": "类别名，照表上写；add_category 时是新名字"},
                     "brand": {"type": "string",
                               "description": "品牌名；split_out 是要单列的那一家；set_members 不写就是「其他」；"
                                              "move 不写是挪这一类；set_default 空串是不设缺省"},
                     "new_name": {"type": "string", "description": "edit_category / rename_brand 的新名字"},
                     "amount": {"type": "number", "description": "add_brand / split_out 的价；用户没说就不写"},
                     "members": {"type": "array", "items": {"type": "string"},
                                 "description": "set_members：包含的品牌（全量）；add_brand 也可带"},
                     "kind": {"type": "string",
                              "description": "add_category 的种类：原片 / 铝条 / 不锈钢条 / 暖边条 / 结构胶 / 胶片PVB / 胶片SGP"},
                     "glass": {"type": "string", "description": "原片的颜色：超白 / 白玻"},
                     "thickness_min": {"type": "number", "description": "原片的厚度下限 mm"},
                     "thickness_max": {"type": "number", "description": "原片的厚度上限 mm"},
                     "brands": {"type": "array", "description": "add_category 时一并加的品牌",
                                "items": {"type": "object", "properties": {
                                    "brand": {"type": "string"}, "amount": {"type": "number"},
                                    "members": {"type": "array", "items": {"type": "string"}}}}},
                     "delta": {"type": "integer", "description": "move：负数上移、正数下移几位"}}}}}, ["ops"]),
             _price_tools.brand_table_edit, False, brief=_price_tools.brief_brand_table_edit,
             precheck=_price_tools.precheck_brand_table_edit, requires_cap="price.edit"),
    ToolSpec("cost_cell_add",
             "给加工费加一格（成本模型价表里钢化、中空、镀膜、打孔这些加工费的一档）：charge 写哪一类（名字或码，照 cost_cells），"
             "values 写这一格各填什么（{格名: 值}，这一类可填的格看 cost_cells 带 charge 时交回的「这一类可填的格」），amount 写价。"
             "和已有的一格只差一两样的，给 like_rule_id（照那一格填好），values 只写不一样的。已经有一样的一格不加。"
             "原片、胶片、间隔条、结构胶的价不在这里（在流动价格表）。数只照用户说的填。"
             "要有「维护价格」权限（管理员恒有）。写操作，需用户确认",
             _p({"charge": {"type": "string", "description": "哪一类：名字或码"},
                 "values": {"type": "object", "description": "{格名: 值}"},
                 "amount": {"type": "number", "description": "价"},
                 "like_rule_id": {"type": "integer", "description": "照哪一格填（cost_cells / price_search 里的编号）"},
                 "note": {"type": "string", "description": "来由"}}, ["amount"]),
             _price_tools.cost_cell_add, False, brief=_price_tools.brief_cost_cell_add,
             precheck=_price_tools.precheck_cost_cell_add, requires_cap="price.edit"),
    ToolSpec("agreed_price_save",
             "存约定价：给一张价目表加 / 改单价与另加的费用。book 写价目表的名字（照 price_books / price_search），或 new_book=true "
             "新建一张通用价目表再存。items 是单价：config 配置、match（一模一样 / 配置里包含，不写是一模一样）、unit_price 元/㎡，"
             "可带 thickness_mm、area_min_m2 / area_max_m2（单片面积档）、min_charge_m2（最小计费面积）。fees 是另加的费用：name 名字、"
             "kind 怎么算（按面积 / 按片 / 按孔 / 按缺口 / 按门夹 / 按延米 / 按基价百分比 / 一口价）、amount 金额、"
             "when（每一行 / 整单一次 / 符合条件的行），条件：words（备注或配置里有这几个词之一）、config_has（配置里包含）、"
             "area_* / length_* / width_*（单片面积㎡、长边米、短边米的上下限）。带 id 是改那一条（id 从 price_search / price_books 拿，"
             "只写要改的格，要「维护价格」权限）；不带是新增。数只照用户说的填。要看价权限。写操作，需用户确认",
             _p({"book": {"type": "string", "description": "价目表的名字或编号"},
                 "new_book": {"type": "boolean", "description": "true = 新建一张通用价目表再存"},
                 "items": {"type": "array", "items": {"type": "object", "properties": {
                     "id": {"type": "integer"}, "config": {"type": "string"}, "match": {"type": "string"},
                     "thickness_mm": {"type": "number"}, "unit_price": {"type": "number"},
                     "area_min_m2": {"type": "number"}, "area_max_m2": {"type": "number"},
                     "min_charge_m2": {"type": "number"}}}},
                 "fees": {"type": "array", "items": {"type": "object", "properties": {
                     "id": {"type": "integer"}, "name": {"type": "string"}, "kind": {"type": "string"},
                     "amount": {"type": "number"}, "when": {"type": "string"},
                     "words": {"type": "array", "items": {"type": "string"}}, "config_has": {"type": "string"},
                     "area_min_m2": {"type": "number"}, "area_max_m2": {"type": "number"},
                     "length_min_m": {"type": "number"}, "length_max_m": {"type": "number"},
                     "width_min_m": {"type": "number"}, "width_max_m": {"type": "number"}}}}}),
             _price_tools.agreed_price_save, False, brief=_price_tools.brief_agreed_price_save,
             precheck=_price_tools.precheck_agreed_price_save),
    ToolSpec("cost_params",
             "看本厂参数（报价用的那一份）：缺省利润系数、取材率、破损率、薄于多少按多少算、厚于多少交给人、超过多长拼接胶片、"
             "没写颜色按什么、面积怎么算与保留几位、起算面积、整单起步价、让价上限…每项现在的值，下拉与开关可选什么，存在哪、"
             "最近几笔改动。keyword 按名字筛。要有「维护价格」权限（管理员恒有）。只读",
             _p({"keyword": {"type": "string"}}),
             _price_tools.cost_params, True, requires_cap="price.edit"),
    ToolSpec("cost_params_update",
             "改本厂参数：changes 写 {参数名: 新值}，名字照 cost_params；只交要改的几项，别的照旧。下拉项写名字，开关写开 / 关。"
             "数只照用户说的填（利润系数不是算出来的）。存进公司库，全公司下一次报价起按新的算。note 写来由。"
             "要有「维护价格」权限（管理员恒有）。写操作，需用户确认",
             _p({"changes": {"type": "object", "description": "{参数名: 新值}"},
                 "note": {"type": "string", "description": "来由"}}, ["changes"]),
             _price_tools.cost_params_update, False, brief=_price_tools.brief_cost_params_update,
             precheck=_price_tools.precheck_cost_params_update, requires_cap="price.edit"),
    ToolSpec("brand_prices",
             "看流动价格表（原片、胶片 PVB / SGP、铝条 / 不锈钢条 / 暖边条、结构胶各家的价，内部成本价）：每一类有哪几家、"
             "各多少钱、「其他」里包含哪些品牌、缺省用哪家、生效日期与最近改动（带 rule_id，改价时用）。keyword 按类别或品牌筛。"
             "要有「维护价格」权限（管理员恒有）。只读",
             _p({"keyword": {"type": "string"}}),
             _biz_tools.brand_prices, True, requires_cap="price.edit"),
    ToolSpec("cost_cells",
             "看成本模型价表里的加工费格子（钢化、中空、镀膜、打孔、磨边……内部成本价）：rule_id、哪一格、金额、厂家、生效日期、"
             "现在作数没有、最近一笔改动。原片、胶片、间隔条、结构胶的价不在这里（看 brand_prices）。charge 只看一类"
             "（raw_float 原片长度上浮、insulate、hole…），keyword 按名字筛，supplier 只看一家。要有「维护价格」权限（管理员恒有）。只读",
             _p({"charge": {"type": "string"}, "keyword": {"type": "string"}, "supplier": {"type": "string"}}),
             _biz_tools.cost_cells, True, requires_cap="price.edit"),
    ToolSpec("cost_price_update",
             "按调价通知改价，一次交一批。changes 每一条：要么 rule_id（price_search、brand_prices 或 cost_cells 里拿）指一行 / 一格，"
             "要么原片的 glass（白玻 / 超白）+ thickness_mm + supplier（厂家，通知上写的）——原片改到流动价格表里那一类"
             "（那一类各厚度一个价，通知分厚度报了不同的价就不改、说原因；厂家是「其他」里的就单列出来）；"
             "amount 写新价，或 delta 写涨跌（上调 50 = 50，下调 30 = -30）；通知写了从哪天起执行就写 valid_from（YYYY-MM-DD），"
             "那天在今天之后的到那天才生效；text 抄通知上那一句。note 写来由。数只照通知上写的，不许自己算或补。"
             "要有「维护价格」权限（管理员恒有）。写操作，需用户确认",
             _p({"changes": {"type": "array", "items": {"type": "object", "properties": {
                     "rule_id": {"type": "integer"}, "glass": {"type": "string"}, "thickness_mm": {"type": "number"},
                     "supplier": {"type": "string"}, "amount": {"type": "number"}, "delta": {"type": "number"},
                     "valid_from": {"type": "string"}, "text": {"type": "string"}}}},
                 "note": {"type": "string"}}, ["changes"]),
             _biz_tools.cost_price_update, False, brief=_biz_tools.brief_cost_price_update,
             requires_cap="price.edit"),
    ToolSpec("normalize_list",
             "查知识库里的归一词典（行业术语库：同一个东西的几种写法、缩写、代号 → 标准写法）：本厂的词条（有 id）"
             "与随程序发的那一批（没有 id，改不了删不了），每条有类型、别写法、标准写法、状态，带「哪家的写法」的只在那家的单据上才用。只读",
             _p({"keyword": {"type": "string"},
                 "status": {"type": "string", "description": "pending 待确认 / confirmed 生效 / 空=全部"},
                 "limit": {"type": "integer", "description": "最多列几条，缺省 50，最多 500"}}),
             _biz_tools.normalize_list, True),
    ToolSpec("normalize_add",
             "往归一词典里加一条（别写法 → 标准写法）。没有「维护 AI 规则」权限的人加进去是待确认（直接交，不弹确认卡）；有权限的人加了当场生效，要用户确认",
             _p({"dict_type": {"type": "string",
                               "description": "客户名 / 品名 / 工序名 / 膜系 / 玻璃颜色 / 钢化程度 / 胶片 / 单位 / 其他；"
                                              "「上下位」= 别写法是标准写法的一种（膜系号是「双银Low-E」的一种）"},
                 "variant": {"type": "string", "description": "别写法（缩写、代号照单据上的原样）"},
                 "standard": {"type": "string", "description": "标准写法"},
                 "scope": {"type": "string",
                           "description": "哪家的写法：这个代号只在某一家公司的单据上是这个意思时填那家的名字；本厂自己的、不分哪家的不填"},
                 "after_thickness": {"type": "boolean",
                                     "description": "代号只有紧跟在厚度数字后面才是这个意思时填 true（「6C」里的 C）"}},
                ["dict_type", "variant", "standard"]),
             _biz_tools.normalize_add, False, preview=_biz_tools.preview_normalize_add,
             asks=_normalize_add_asks),
    ToolSpec("normalize_delete", "删归一词典里的几条（normalize_list 里拿 id）。删了找不回来。写操作，需用户确认",
             _p({"ids": {"type": "array", "items": {"type": "integer"}}}, ["ids"]),
             _biz_tools.normalize_delete, False, brief=_biz_tools.brief_normalize_delete),
    ToolSpec("normalize_confirm", "把归一词典里待确认的几条确认生效。要「审核确认」权限。写操作，需用户确认",
             _p({"ids": {"type": "array", "items": {"type": "integer"}}}, ["ids"]),
             _biz_tools.normalize_confirm, False, brief=_biz_tools.brief_normalize_confirm),

    # ---- 2026-10-14：明言大脑服务器上的客户与会话记录（与手机端同一份，`bll/ai/brain_tools.py`）----
    ToolSpec("brain_customers",
             "列明言大脑服务器上的客户（客户页那一份，与手机端同一份；不是本机「客户资料」）：id、名称、主联系人、电话、归属人。只读",
             _p({"keyword": {"type": "string", "description": "名称、简称、联系人、电话里的字"},
                 "limit": {"type": "integer", "description": "最多列几家，缺省 20（别一次列太多）"}}),
             _brain_tools.brain_customers, True, needs_db=False),
    ToolSpec("brain_customer",
             "看明言大脑服务器上一家客户的详情与复盘摘要（联系人、没做完的会后待办、最近几场记录）。只读",
             _p({"customer_id": {"type": "integer", "description": "brain_customers 里的 id"}}, ["customer_id"]),
             _brain_tools.brain_customer, True, needs_db=False),
    ToolSpec("brain_meetings",
             "列会话记录（销售在手机上录的拜访）：id、标题、客户、状态、时间。可按客户、关键词筛。只列这个账号自己录的。只读",
             _p({"customer_id": {"type": "integer"}, "keyword": {"type": "string"},
                 "limit": {"type": "integer", "description": "最多列几场，缺省 20"}}),
             _brain_tools.brain_meetings, True, needs_db=False),
    ToolSpec("brain_meeting",
             "看一场会话记录的详情：状态、纪要、总结、要点、会后待办（有什么给什么）。只读",
             _p({"meeting_id": {"type": "integer"}}, ["meeting_id"]),
             _brain_tools.brain_meeting, True, needs_db=False),
    # 2026-11-05 用户「没法通过 AI 会话成功添加客户」：原先客户页这一份只能查、删，建不了
    ToolSpec("brain_customer_create",
             "在侧栏「客户」页新建一家客户（明言大脑服务器上那一份，与手机端同一份）。用户说「添加 / 新建 / 录一个客户」就用这个。"
             "只给名称也行；联系人、电话这些用户说了才填，不许编。建之前程序按名称查重：已有同名的不再建；"
             "名字和已有的几家相近（像简称 / 全称）也不建，交回那几家——问清用户是不是另一家，是另一家再带 force=true 重调一次。"
             "新建直接执行（不弹确认卡），工具条上摆着交的参数与结果",
             _p({"name": {"type": "string", "description": "客户名称（全称）"},
                 "short_name": {"type": "string"}, "address": {"type": "string"},
                 "tax_no": {"type": "string", "description": "税号"},
                 "bank": {"type": "string", "description": "开户银行"},
                 "bank_account": {"type": "string", "description": "银行账号"},
                 "industry": {"type": "string"}, "source_channel": {"type": "string", "description": "来源渠道"},
                 "credit_note": {"type": "string", "description": "账期 / 信用备注"},
                 "contact": {"type": "string", "description": "主联系人姓名"},
                 "phone": {"type": "string", "description": "主联系人电话"},
                 "role": {"type": "string", "description": "主联系人职务"},
                 "wechat": {"type": "string", "description": "主联系人微信"},
                 "contacts": {"type": "array", "description": "还有别的联系人时一位一项",
                              "items": {"type": "object", "properties": {
                                  "name": {"type": "string"}, "phone": {"type": "string"},
                                  "role": {"type": "string"}, "wechat": {"type": "string"},
                                  "note": {"type": "string"}}}},
                 "force": {"type": "boolean", "description": "名字与已有的几家相近、用户确认是另一家时填 true"}},
                ["name"]),
             _brain_tools.brain_customer_create, False, needs_db=False,
             brief=_brain_tools.brief_brain_customer_create, asks=False),
    ToolSpec("brain_customer_update",
             "改侧栏「客户」页上一家客户的资料（明言大脑服务器上那一份）：名称、简称、地址、税号、开户行、账号、联系人与电话……"
             "只给要改的那几格；contact 写已有联系人的名字就改那一位（phone / role / wechat 跟着改他的），"
             "没写 contact 时 phone 这些改主联系人的；add_contacts 加新的联系人。只有归属人和管理员能改。写操作，需用户确认",
             _p({"customer_id": {"type": "integer", "description": "brain_customers 里的 id"},
                 "name": {"type": "string", "description": "改名时填新名称"},
                 "short_name": {"type": "string"}, "address": {"type": "string"},
                 "tax_no": {"type": "string"}, "bank": {"type": "string"}, "bank_account": {"type": "string"},
                 "industry": {"type": "string"}, "source_channel": {"type": "string"},
                 "credit_note": {"type": "string"},
                 "contact": {"type": "string", "description": "要改的那位联系人的名字（没有这位就加一位）"},
                 "phone": {"type": "string"}, "role": {"type": "string"}, "wechat": {"type": "string"},
                 "add_contacts": {"type": "array", "items": {"type": "object", "properties": {
                     "name": {"type": "string"}, "phone": {"type": "string"},
                     "role": {"type": "string"}, "wechat": {"type": "string"}, "note": {"type": "string"}}}}},
                ["customer_id"]),
             _brain_tools.brain_customer_update, False, needs_db=False,
             brief=_brain_tools.brief_brain_customer_update),
    ToolSpec("brain_customer_delete",
             "删除明言大脑服务器上的一家客户（手机和电脑上都不再显示；只有归属人和管理员能删）。写操作，需用户确认",
             _p({"customer_id": {"type": "integer"}}, ["customer_id"]),
             _brain_tools.brain_customer_delete, False, needs_db=False,
             brief=_brain_tools.brief_brain_customer_delete),
    ToolSpec("brain_meeting_delete",
             "删除一场会话记录（录音原件一起删掉，找不回来；正从这台电脑上传的那一场删不了）。写操作，需用户确认",
             _p({"meeting_id": {"type": "integer"}}, ["meeting_id"]),
             _brain_tools.brain_meeting_delete, False, needs_db=False,
             brief=_brain_tools.brief_brain_meeting_delete,
             precheck=_brain_tools.precheck_brain_meeting_delete),
)}


# ---------------------------------------------------------------- 规则学习（2026-10-16，`bll/ai/rule_learn_tools.py`）
# 用户「现在的ai会话框里面可不可以进行我们现在的规则总结……通过发给你三份文件，然后自己总结规则」→「这些都做吧」：
# 哪儿不一样由程序对出来、按草稿试转由程序跑，为什么不一样、该不该写成规则由模型判、由人拍板（铁律 1）

#: 一份草稿规则的参数（同 skill_propose 那一套）
_DRAFT_RULE = {"type": "object", "properties": {
    "rule_id": {"type": "string", "description": "改已有的那一条时它的 id（skill_list 里 id 那一格）；新加一条不填"},
    "close": {"type": "boolean", "description": "true = 这一次试转不带 rule_id 那一条（看它关掉之后怎样）"},
    "title": {"type": "string"}, "body": {"type": "string"},
    "feature": {"type": "string", "description": "同 skill_propose；转格式的规则填 format"},
    "layout": {"type": "string", "description": "同 skill_propose：contract / order / statement / detail / drawing，"
                                                "几种用逗号接；forms / any"},
    "stage": {"type": "string"},
    "enforce": {"type": "string", "description": "program = 程序执行的规则"},
    "type": {"type": "string"}, "params": {"type": "object"},
    "mine": {"type": "boolean", "description": "true = 当成用户「我自己」的规则试（只管他自己）"}}}

for _spec in (
    ToolSpec("contract_diff",
             "拿员工开的单据和明言大脑转出的那份逐格对照（只读；加工承揽合同、订单、对账单、订货明细都认，Excel 和"
             "合同另存成的 PDF 都认，员工那份是扫描件时先照原样把字认一遍再对，认过的记着）：抬头、产品名称、逐片、"
             "加工要求逐行、合计与付款哪儿不一样；同时交回程序本来就怎么做、本厂资料里配了什么。给了原件（不给就用这段对话里"
             "放进来的别的文件）就在原件的字里给员工那几行找最像的一句（原件是扫描件时程序找不了，交回里写着）。"
             "明言大脑转出的那份没进库、是 rule_trial 刚试转出来的，就把它的文件名填进 trial_file。"
             "总结规则先调它，别自己从两张表里找差异",
             _p({"human_file_id": {"type": "integer", "description": "员工开的那份（库里的文件编号）"},
                 "machine_file_id": {"type": "integer", "description": "明言大脑转出的那份（库里的文件编号）"},
                 "trial_file": {"type": "string",
                                "description": "rule_trial 试转出来的那份的文件名（它的结果里「」里那个），代替 machine_file_id"},
                 "original_file_ids": {"type": "array", "items": {"type": "integer"},
                                       "description": "原件（下单资料、料单…）；不传 = 这段对话里放进来的别的文件"}},
                ["human_file_id"]),
             _rule_learn_tools.contract_diff, True, needs_ctx=True),
    ToolSpec("rule_trial",
             "按草稿规则把原件重转一遍（草稿不进规则库，转出来的文件不存进库，会摆进对话），和员工开的那份对照；"
             "再拿样本库里同一种单据照现有规则、照草稿各转一遍，报新冒出来的与修好了的差异；"
             "顺带查草稿里有没有带着这一单上的原话（带着就会被抄到别的单上）。"
             "drafts 每一份照 skill_propose 的参数写；改已有那一条带 rule_id，看关掉它会怎样带 close=true；"
             "drafts 留空 = 照现有规则转一份（没有明言大脑转出的那份时先这样转一份，再拿它的文件名调 contract_diff）。"
             "要花好几次模型调用、一两分钟。只产文件，直接执行，不弹确认卡",
             _p({"drafts": {"type": "array", "items": _DRAFT_RULE,
                            "description": "要试的几份草稿规则；留空 = 照现有规则转一份"},
                 "file_ids": {"type": "array", "items": {"type": "integer"},
                              "description": "原件；不传 = 这段对话里刚放进来的那几份（去掉 human_file_id）"},
                 "layout": {"type": "string",
                            "description": "转成哪种单据：contract（附明细）/ contract_flat（不附明细）/ order / statement / "
                                           "statement_plain / detail，缺省 contract；照员工那份是哪种填"},
                 "human_file_id": {"type": "integer", "description": "员工开的那份；给了就拿试转出来的和它对照"},
                 "notes": {"type": "string", "description": "这一单转的时候要一起交进去的临时信息（员工开单时手边那几句人写的话，可空）"},
                 "regress": {"type": "boolean", "description": "拿样本库回归，缺省 true"},
                 "sample_ids": {"type": "array", "items": {"type": "integer"},
                                "description": "回归用哪几份样本（rule_sample_list 的编号）；不传 = 最近的几份"}}),
             _rule_learn_tools.rule_trial, False, needs_ctx=True, brief=_rule_learn_tools.brief_rule_trial,
             asks=False),
    ToolSpec("rule_sample_list",
             "列规则样本库：每份是一单的原件 + 员工开的那份单据，试转草稿规则时拿来回归。只读",
             _p({"layout": {"type": "string", "description": "只列哪一种单据（contract / order …）；空 = 全部"}}),
             _rule_learn_tools.rule_sample_list, True),
    ToolSpec("rule_sample_add",
             "存一份规则样本：一单的原件 + 员工开的那份单据（库里的文件编号），以后试转草稿规则时拿来回归。"
             "总结完一单的规则、员工那份确认是对的时存。写操作，需用户确认",
             _p({"file_ids": {"type": "array", "items": {"type": "integer"},
                              "description": "原件；不传 = 这段对话里刚放进来的那几份（去掉 human_file_id）"},
                 "human_file_id": {"type": "integer", "description": "员工开的那份"},
                 "layout": {"type": "string", "description": "员工那份是哪种单据：contract / contract_flat / order / "
                                                             "statement / statement_plain / detail，缺省 contract"},
                 "title": {"type": "string", "description": "叫什么（客户 + 项目，例如「某某 9.16」）"},
                 "note": {"type": "string", "description": "这一单有什么特别的（可空）"},
                 "notes": {"type": "string", "description": "转这一单时要和原件一起交进去的临时信息"
                                                            "（员工开单时手边那几句人写的话；回归时照它转，可空）"}},
                ["human_file_id"]),
             _rule_learn_tools.rule_sample_add, False, needs_ctx=True,
             brief=_rule_learn_tools.brief_rule_sample_add),
    ToolSpec("rule_sample_delete",
             "删规则样本（只删样本那一条，原件与员工开的那份文件不动）。写操作，需用户确认",
             _p({"ids": {"type": "array", "items": {"type": "integer"}, "description": "rule_sample_list 的编号"}},
                ["ids"]),
             _rule_learn_tools.rule_sample_delete, False, brief=_rule_learn_tools.brief_rule_sample_delete),
):
    TOOLS[_spec.name] = _spec


# ---------------------------------------------------------------- 填设备参数（2026-11-15，`bll/ai/plant_tools.py`）
# 用户「ai引导填设备参数的工作是要做的」→ 先联网调研、再拍板：答案存公司知识那一页，工艺审核直接用；数由程序换算、判（铁律 1）

for _spec in (
    ToolSpec("plant_params",
             "看设备参数表（只读）：每一格现在是什么、从哪来（问卷记下的 / 知识库里写的 / 还没填）、第一批还是第二批问、"
             "该怎么问、path 是什么（plant_answer 照抄 path）。缺省只列还没填的；问之前先调它，别凭记忆编格子",
             _p({"batch": {"type": "string", "description": "1 = 第一批（三台热端设备、Low-E、3C 证书这些多数单子都会撞上的）/ "
                                                          "2 = 第二批（单子用到了再问）/ 不填 = 全部"},
                 "only_missing": {"type": "boolean", "description": "缺省 true：只列还没填的；false = 填过的也列出来（复述确认时用）"},
                 "device": {"type": "string", "description": "只看某一台设备（名字里的字，比如「钢化」「夹胶」），可空"}}),
             _plant_tools.plant_params, True),
    ToolSpec("plant_answer",
             "把厂里的回答记进公司知识「本厂设备参数（问卷记下的）」那一页（AI收件箱工艺审核直接按它判）。"
             "value 照用户原话交：数可以带单位（米、厘米、公斤、吨、平方米，程序换成表上的单位），不限写「不限」，"
             "能不能写「能 / 不能」「有 / 没有」，几个数写成列表或「4、6、8」；说不清的不要记、不要替他估。"
             "第一次记（那一页还没建）直接执行；之后改那一页要用户确认。几个回答攒在一起一次交",
             _p({"answers": {"type": "array", "items": {"type": "object", "properties": {
                 "path": {"type": "string", "description": "plant_params 交回的 path"},
                 "value": {"description": "用户的回答（数 / 带单位的数 / 能不能 / 不限 / 几个数；「清掉」= 这一格作废）"}},
                 "required": ["path", "value"]}}}, ["answers"]),
             _plant_tools.plant_answer, False, brief=_plant_tools.brief_plant_answer,
             asks=_plant_tools.plant_answer_asks),
    ToolSpec("plant_backtest",
             "拿最近做完的单子（文件夹里放了已制合同的）按现在的设备参数逐片重判（只读）：列出判成外协 / 要确认 / 判断不了的片、"
             "还缺哪几格、每种玻璃厂里做过的最大一片。厂里做过的却判成外协，多半是参数填小了；系统里不记哪几片外协，"
             "要问用户对着外协单说是填错了还是那一片本来就外协了",
             _p({"days": {"type": "integer", "description": "看最近几天放了已制合同的单，缺省 180"},
                 "limit": {"type": "integer", "description": "最多看几单，缺省 30，最多 60"}}),
             _plant_tools.plant_backtest, True),
):
    TOOLS[_spec.name] = _spec


# ---------------------------------------------------------------- 知识库引导（2026-11-22，`bll/ai/kb_guide_tools.py`）
# 用户「很多用户根本不知道要放什么文件和内容进什么库。需要有一个让明言助手对他们进行输入引导的流程」→ 联网调研
# （`docs/知识库引导调研/`）→ 资料类目清单在 `config/knowledge_guide.example.yaml`，「现在有了哪几类」由程序认（铁律 1）

for _spec in (
    ToolSpec("kb_guide_status",
             "看知识库引导的资料类目清单（只读）：一家厂该往知识库里放哪几类资料，每一类现在有没有（已有哪几份 / 还没有 / "
             "厂里说没有 / 以后再说）、是什么、厂里通常叫它什么、放哪儿、放进去有什么用、怎么问、没有成文的怎么办；"
             "外加哪几样东西不放知识库、该放哪儿。用户问知识库该放什么、某份文件该放哪儿、知识库还缺什么时先调它，别凭记忆编类目",
             _p({"batch": {"type": "string", "description": "1 = 第一批（多数单子都用得上的）/ 2 = 第二批 / 不填 = 全部"},
                 "only_missing": {"type": "boolean", "description": "缺省 true：细列接下来该问的几类、后面还没有的只列名字；false = 每一类都列出来（只列名字与现在的样子）"},
                 "category": {"type": "string", "description": "只细看一类（key 或名字）：是什么、有什么用、怎么问，连它已有的那几份一起列出来"}}),
             _kb_guide_tools.kb_guide_status, True),
    ToolSpec("kb_guide_put",
             "把资料放进知识库引导的一类（category 照 kb_guide_status 交回的 key 抄）。两种用法："
             "① 放文件：file_ids 不传 = 用户最近放进对话的那几份；程序照这一类定存成公司知识 / 行业通识 / 内控标准、"
             "写不写要点、放进哪个文件夹，已经导过的同一份只报「已有」。② 记口述的：用户说、你整理成 title + body"
             "（只写他说过的，数照他的原话），记成这一类的一页待确认的知识（待确认的页确认之前不会被带上）；"
             "他有「审核确认」权限的带 confirm_now=true（弹确认卡，卡上摆着标题与正文，点了当场生效）。这份资料是某一家客户的（技术协议、验收标准、固定要求）就填 customer。"
             "这一类不存知识库时（AI 规矩、归一词典、设备参数、价目表、订单文件夹……）它只回该放哪儿、什么都不写",
             _p({"category": {"type": "string", "description": "哪一类（kb_guide_status 交回的 key）"},
                 "file_ids": {"type": "array", "items": {"type": "integer"},
                              "description": "库里的文件编号；不传 = 用户最近放进对话的那几份"},
                 "customer": {"type": "string", "description": "这份资料是哪家客户的（客户名）；不是某一家的不填"},
                 "title": {"type": "string", "description": "口述的内容记成一页时的标题"},
                 "body": {"type": "string", "description": "口述的内容整理成的正文（只写用户说过的）"},
                 "terms": {"type": "array", "items": {"type": "string"},
                           "description": "命中词：填了，这一页只在对话或单据里出现这些词时才带上（不填 = 照这一类的缺省）"},
                 "confirm_now": {"type": "boolean",
                                 "description": "口述的那一页当场生效（要「审核确认」权限，会弹确认卡）；缺省 false = 待确认"}},
                ["category"]),
             _kb_guide_tools.kb_guide_put, False, needs_ctx=True,
             brief=_kb_guide_tools.brief_kb_guide_put, asks=_kb_guide_tools.kb_guide_put_asks),
    ToolSpec("kb_guide_mark",
             "记厂里对知识库引导里一类资料的回答：none = 厂里没有这类资料 / later = 以后再说 / clear = 清掉记号。"
             "记了之后 kb_guide_status 不再把它算成「还没有」，下次也不再问。只记引导的进度，直接执行，不弹确认卡",
             _p({"category": {"type": "string", "description": "哪一类（kb_guide_status 交回的 key）"},
                 "status": {"type": "string", "description": "none 厂里没有这类资料 / later 以后再说 / clear 清掉记号"},
                 "note": {"type": "string", "description": "用户补的一句（比如「在老厂长电脑里，下周拿」），可空"}},
                ["category", "status"]),
             _kb_guide_tools.kb_guide_mark, False, brief=_kb_guide_tools.brief_kb_guide_mark, asks=False),
):
    TOOLS[_spec.name] = _spec


# ---------------------------------------------------------------- 助手（2026-12-15，`bll/ai/agent_tools.py`）
# 用户「系统性构建一套"agent创建"的0学习成本的模式」：明言AI 带着建（问清、看样本、写做法、念给他听），用着改，能自己跑。
# 写什么由模型照人的话写，程序核名字 / 长度 / 重名 / 组、剥 emoji 与箭头，写操作照铁律 2 过卡（见 `work_modes.py` 文件头「助手」）

for _spec in (
    ToolSpec("agent_catalog",
             "建助手之前看一眼（只读）：他的岗位能用的功能组（key、名字、能干什么）、常驻就有的本事、随程序发的助手（别重复建）、"
             "他看得见的人建助手（名字、键、什么时候用、自己跑没有）、名字与做法的字数上限、能不能建公司共享的、能不能让助手自己跑。"
             "写做法之前先调它，只写这里真有的本事",
             _p({}), _agent_tools.agent_catalog, True, needs_ctx=True),
    ToolSpec("agent_get",
             "看一个人建助手的全文（只读）：做法、一开始开着的组、全程强模型没有、什么时候用、归属、改不改得了、自己跑的设置",
             _p(_agent_tools.PROPS_GET), _agent_tools.agent_get, True, needs_ctx=True),
    ToolSpec("agent_save",
             "建一个助手，或改一个已有的（给 assistant）。name、instructions、groups、when 照他的话写；改的时候没给的格照旧。"
             "新建只给他自己的直接执行；建公司共享的、改已有的要用户确认（他这一句要求了的带 user_said）。"
             "存之前用三四句人话念给他听，他说对了再存",
             _p(_agent_tools.PROPS_SAVE), _agent_tools.agent_save, False, needs_ctx=True,
             brief=_agent_tools.brief_agent_save, asks=_agent_tools.agent_save_asks),
    ToolSpec("agent_delete",
             "删一个人建的助手（用它的老对话以后照普通对话答，他给它设的自己跑一起关掉）。写操作，需用户确认",
             _p(_agent_tools.PROPS_DELETE, ["assistant"]), _agent_tools.agent_delete, False, needs_ctx=True,
             brief=_agent_tools.brief_agent_delete),
    ToolSpec("agent_trigger_set",
             "让一个人建的助手自己跑：daily 每天几点、weekly 每周几几点、files 订单文件夹里有新文件进来（可限客户、单据类型）、"
             "off 不再自己跑。只在他这台电脑开着、他登录着时跑；跑出来的是一个新对话，要他确认的改动等他回来点。"
             "新设直接执行；改已有的、关掉要用户确认（他这一句要求了的带 user_said）",
             _p(_agent_tools.PROPS_TRIGGER, ["assistant", "kind"]), _agent_tools.agent_trigger_set, False,
             needs_ctx=True, brief=_agent_tools.brief_agent_trigger_set, asks=_agent_tools.agent_trigger_set_asks),
    # 常驻：让人在几个明确的答案里挑（点一颗 = 那几个字当他的下一句发出去）；建助手问话时用得最多，别的对话也能用
    ToolSpec("ask_choices",
             f"在对话里摆几个可点的选项（2～{_agent_tools.CHOICES_MAX} 个，每个不超过 {_agent_tools.CHOICE_CHARS} 个字），"
             "他点一个就当他回答了那几个字，也可以自己打字。只在让他在几个明确的答案里挑时用（几点、哪一种、要不要），"
             "一次只问一件事。要说的话（念给他听的、问的那一句）写在调它的这一条回答的正文里：摆完这一轮就结束，"
             "不会再轮到你说话，选项摆在你这段话下面。只读，不改任何东西",
             _p(_agent_tools.PROPS_CHOICES, ["options"]), _agent_tools.ask_choices, True,
             needs_ctx=True, needs_db=False),
):
    TOOLS[_spec.name] = _spec


# ---------------------------------------------------------------- 工具按需分组（2026-10-06）
#
# 由来：用户「对话工具按需分组是要做的」「现在比较重要的是做一个固定开销的瘦身」，并拍板
# 「先全交给模型自己打开」。当天真 qwen 实测：一句「你好」的输入就是 10916 token，
# 其中 49 个工具的说明约占四分之三——每次模型调用都整份发一遍，而一次对话真用到的通常只有一两个。
#
# 现在：常驻一小组（查库、查单、查文件、读文件、查资料、开页面），其余分组，模型要用哪组
# 先调 `open_tools` 打开，下一次调用就带上那一组。**挑哪组全由模型决定，程序不按关键词预选**
# （拍板）。程序只做两件确定性的事：① 模型直接调了一个没打开的组里的工具（名字在历史里见过），
# 替它打开那一组，这一次照常执行（参数 handler 自己校验，写操作照样过确认卡片）；
# ② 维护模式对话本来就是来管规矩的，开轮就打开「知识库与规则」组。
#
# 常驻组是按「估计的调用频率」挑的——软件还在测试、没有真实用量（用户 10-06「完全没数据，
# 你可以估计一下」）。投入使用后 `<data_root>/对话用量记录.log` 会记每次开了哪几组、调了哪几个，
# 拿那份数再调这张表。
#
# **每个工具恰好在一处**：要么在 `CORE_TOOLS`，要么在某一个组里（`tests/test_tool_groups.py` 锁着）。
# 组里每个工具怎么用的那段话不在这里，在 `config/prompt_chat.md` 末尾的「## 工具组：<key>」几节——
# 组打开时才随 open_tools 的结果交给模型（chat_service._group_guides）。

#: 常驻：估计每天都会用、而且多半是一句话里第一步就要调的
CORE_TOOLS: tuple[str, ...] = (
    "db_stats", "db_status", "get_order", "order_files", "recent_files", "search_files", "read_file",
    "get_contract", "query_task_sheets", "get_task_sheet", "search_material_lines",
    "get_check_report", "search_reference", "web_search", "open_page", "app_guide", "screen_read", "open_tools",
    # 2026-12-14 提议启用某个助手（`bll/ai/assistant_tools.py`）：人说到哪件事都可能要它，不进组
    "assistant_offer",
    # 2026-12-15 摆几个可点的选项（`bll/ai/agent_tools.py`）：哪个对话问话时都用得上
    "ask_choices",
)

#: key → (中文名, 能干什么（一句话，给模型挑组用）, 组里的工具)
TOOL_GROUPS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "check": ("核对",
              "重新跑核对、拿几份文件互相核对、把界面带到核对出的问题上",
              ("check_files", "run_check", "show_check_errors")),
    "files": ("文件转换与表格",
              "转格式（转 Excel / PDF / Word / 文字 / 图片，套合同订单对账单版式，照原样排版、立面图玻璃尺寸统计、图纸清单）、"
              "用一句话加工一份 Excel 或 Word（改格、算数、插删行列、排序、替换、格式…，另出一份、原件不动）、"
              "按工作表读改 Excel、读图纸文字与图号、库里的文件解析入库、删文件、改单据类型",
              ("convert_file", "excel_read", "excel_process", "excel_set_cells", "word_read", "word_process",
               "read_drawing_text", "link_drawing_no",
               "file_parse", "file_delete", "file_set_kind")),
    "orders": ("订单与出单",
               "新建订单、填 / 改订单号、删订单、把文件挂到某一单、改订单字段、看能不能出单、打开某一单或合同表单、"
               "导出任务单与料单、记一条客户沟通、看一单的 AI 收件箱结论、补审单详情的几项、让整理功能填合同预览、"
               "把合同预览放进已制合同、汇总同一客户几单的返利（出返利汇总表）；配了订单包规则的厂：订单包里的提料单分补单 / 送检 / 常规、"
               "补单反查原单、查结算要附的资料缺哪几样",
               ("create_order", "order_rename", "order_delete", "assign_to_order", "update_order_field",
                "order_export_readiness", "open_order", "open_form", "erp_push", "rebate_summary", "rebate_summary_file",
                "export_task_sheets_csv", "export_material_list", "add_chat_note", "inbox_status",
                "inbox_answer", "contract_fill", "contract_finalize",
                "wl_classify_package", "wl_supplement_lookup", "wl_settlement_check")),
    "pricing": ("报价与价目表",
                "算一单的报价（只算 / 存成一版）、照一段规格试算（散单），可选材料品牌与利润系数；"
                "价目表四块的搜、看、改：约定价（给客户的单价与另加的费用，要看价权限）加改删，流动价格、加工费、本厂参数"
                "（内部成本价，要「维护价格」）——按调价通知改价、流动价格表加类加品牌单列并回设缺省、加工费加一格、改本厂参数；"
                "有联动调价台账的厂：查适用单价、按新的原片价出价格确认书草案、给台账加一版（来了新的价格确认书）",
                ("quote_preview", "quote_from_text", "quote_save", "price_books", "price_rows_delete", "brand_prices",
                 "cost_cells", "cost_price_update", "price_search", "price_lookup", "brand_table_edit", "cost_cell_add",
                 "agreed_price_save", "cost_params", "cost_params_update", "wl_price_draft",
                 "price_adjust_add_version")),
    "customers": ("客户与会话记录",
                  "侧栏「客户」页的客户（明言大脑服务器上，与手机端同一份）的查看、新建、修改、删除；"
                  "会话记录（手机上录的拜访）的查看与删除；本机客户资料（合同落款用）的查改",
                  ("get_customer_info", "update_customer_info", "brain_customers", "brain_customer",
                   "brain_customer_create", "brain_customer_update",
                   "brain_meetings", "brain_meeting", "brain_customer_delete", "brain_meeting_delete")),
    "todos": ("待办",
              "看、记、改、删自己手写的待办（能带提醒时间）",
              ("todo_list", "todo_add", "todo_update", "todo_delete")),
    "chats": ("对话管理",
              "列明言AI 的对话、删对话",
              ("sessions_list", "chat_session_delete")),
    # 话术库 2026-10-08 撤了（与 AI 规矩重合），这一组只剩排版；组 key 不变（open_tools 的契约）
    "remarks": ("备注排版",
                "按工序把几条备注排成一段规范备注",
                ("compose_remark",)),
    "knowledge": ("知识库与规则",
                  "查公司知识页与全文、看 AI 规则全册与全文、提议 / 修改 / 确认 / 驳回 / 关掉 / 重新打开 / 删除规则与知识页、"
                  "知识页的文件夹与标签（看、建、改名、删文件夹，把页放进文件夹、加去标签）、把对话里的文件存进知识库、"
                  "用一句话改 AI收件箱的收件核对规矩（哪一项不算缺、加项停项改级别）、查改归一词典、打开知识库页签",
                  ("kb_page_search", "kb_page_get", "kb_page_propose",
                   "kb_page_update", "kb_page_hide", "kb_page_confirm", "kb_page_delete",
                   "kb_folder_list", "kb_folder_create", "kb_folder_edit", "kb_page_classify", "kb_file_import",
                   "inbox_rule_draft", "inbox_rule_save",
                   "skill_list", "skill_get", "skill_check", "skill_propose",
                   "skill_confirm", "skill_reject", "skill_close", "skill_reopen", "skill_update", "skill_delete",
                   "normalize_list", "normalize_add", "normalize_delete", "normalize_confirm", "focus_dict")),
    "memory": ("用户记忆",
               "看、记、删这个人自己的习惯与说法（以后的对话与整理都会带上）",
               ("memory_list", "memory_save", "memory_forget")),
    # 2026-10-16：拿员工开的单据总结规则（`bll/ai/rule_learn_tools.py`）。交规则仍走「知识库与规则」那一组
    "rule_learn": ("规则学习",
                   "拿员工开的合同和明言大脑转出的逐格对照、按草稿规则试转并拿样本库回归（草稿不进规则库）、"
                   "存 / 列 / 删规则样本（一单的原件 + 员工开的那份）",
                   ("contract_diff", "rule_trial", "rule_sample_list", "rule_sample_add", "rule_sample_delete")),
    # 2026-11-15：明言AI 引导填设备参数（`bll/ai/plant_tools.py`；「填设备参数」工作模式一开始就开着这一组）
    "plant": ("设备参数",
              "看设备参数表哪几格还没填、把厂里的回答记进公司知识（AI收件箱工艺审核按它判能不能做、要不要外协）、"
              "拿做完的单子回测参数填得对不对",
              ("plant_params", "plant_answer", "plant_backtest")),
    # 2026-11-22：明言AI 引导往知识库里放资料（`bll/ai/kb_guide_tools.py`；「知识库引导」工作模式一开始就开着这一组）
    "kb_guide": ("知识库引导",
                 "看一家厂该往知识库里放哪几类资料、每一类现在有没有、放哪儿、有什么用，把文件或口述的内容放进对应的那一类、"
                 "记下厂里没有哪一类；用户问知识库该放什么、这份文件该放哪儿、知识库还缺什么时打开",
                 ("kb_guide_status", "kb_guide_put", "kb_guide_mark")),
    # 2026-12-13：项目文件夹（`bll/ai/project_tools.py`）：一份框架合同下面挂几批订单文件夹，项目这一层串起来算
    "project": ("项目文件夹",
                "长期框架合同（一个项目下面一批批订单包）：批次表、每批按下单日期取联动调价的价、合同累计与超额、"
                "月份对账单、供货明细、结算审定单、改价影响、台账里没有的规格、补单查原单，按每一次的情况改一批的下单日期、"
                "类别、收不收钱、发货、几行按哪个规格算，在项目里新建一批",
                ("project_list", "project_overview", "project_batches", "project_batch_detail", "project_new_specs",
                 "project_supplement_lookup", "project_price_impact", "project_statement", "project_supply_detail",
                 "project_settlement_draft", "project_new_spec_draft", "project_create", "project_set",
                 "project_link", "project_unlink", "project_batch_set", "project_line_set", "project_batch_new")),
    # 2026-12-14：读公司 ERP（`bll/ai/erp_tools.py`）。只在电脑版、本厂资料配了 ERP 地址时摆（`needs_data="erp"`）
    "erp": ("ERP 查询",
            "读公司 ERP 里的单子（ERP 里直接录的也算）：按客户、日期（单据日期 / 交货日期 / 审核日期）或订单号列订单，"
            "读几单的明细（产品、宽高数量、单价、返利平方单价、挂的销售合同），照 ERP 的单汇总返利、出一张返利审批表",
            ("erp_orders", "erp_order_lines", "erp_rebate", "erp_rebate_file")),
    # 2026-12-17：ERP 中转库（`bll/ai/relay_tools.py`）。只在公司库配置里有 relay 段时摆（`needs_data="relay"`）
    "relay": ("ERP 中转库",
              "查这家厂 ERP 同步出来的只读副本：看有哪些表和列、自己写 SELECT 查（合计、分组、明细都行）、把查到的出成一张 xlsx",
              ("relay_tables", "relay_query", "relay_export")),
    # 2026-12-15：助手（`bll/ai/agent_tools.py`；「创建助手」一开始就开着这一组）
    "agents": ("助手",
               "把他天天做的一件活建成一个助手（问清、看一份样本、写做法、存下）、看 / 改 / 删人建的助手、"
               "让助手每天定时或有新文件进来时自己跑；他说「以后都这么办」「存成助手」、要改某个助手的做法时打开",
               ("agent_catalog", "agent_get", "agent_save", "agent_delete", "agent_trigger_set")),
}

#: 维护模式对话开轮就打开的组（它本来就是来管规矩的）
MAINTENANCE_GROUPS: tuple[str, ...] = ("knowledge",)


def group_of(name: str) -> str:
    """工具在哪个组；常驻的回 ""。不认得的也回 ""（由调用方按「没有这个工具」处理）。"""
    for key, (_zh, _what, names) in TOOL_GROUPS.items():
        if name in names:
            return key
    return ""


def group_label(key: str) -> str:
    entry = TOOL_GROUPS.get(key)
    return entry[0] if entry else key


def visible(name: str, groups) -> bool:
    """在给定的开着的组下，这个工具模型看不看得见（权限另算）。"""
    if name in CORE_TOOLS:
        return True
    key = group_of(name)
    return bool(key) and key in set(groups or ())


def _open_tools_description(keys=None) -> str:
    """`keys`：只列这几组（2026-11-02 按岗位：用不了那一页的人，连那一组的名字都不给模型看）；None = 全部。"""
    # 「看屏幕上的页面」只在这一轮拿到屏幕上的页时才摆（`chat_service._env_screens`），这里照实说（复核 2026-12-12：
    # 原先写成常驻，网页版、开关关着时模型照着去调一个不在的工具）
    lines = ["打开一组或几组工具。常驻的只有查库、查订单、查文件、在全库找文件、读文件、查国标与资料、联网查、开页面、查软件用法"
             "这几个（电脑版拿到屏幕上的页时还有看屏幕上的页面）；",
             "下面这些组要先打开，下一步才看得到组里的工具与用法（可以一次打开几组）："]
    wanted = None if keys is None else set(keys)
    for key, (zh, what, _names) in TOOL_GROUPS.items():
        if wanted is not None and key not in wanted:
            continue
        lines.append(f"{key}「{zh}」：{what}")
    lines.append("打开之后这个对话接下来几轮都开着。只读，不改任何东西")
    return "\n".join(lines)


def allowed_groups() -> list[str]:
    """这个岗位能打开的组（`TOOL_GROUPS` 的先后；判据 `bll/auth/features.group_allowed`）。单机 / 没登录 / 没岗位 = 全部。"""
    from bll.auth import features

    return [key for key in TOOL_GROUPS if features.group_allowed(key)]


def feature_of(name: str) -> str:
    """这个工具归哪一个功能管（`features.TOOL_FEATURES` 里的常驻工具，或它那一组对应的功能）；不归岗位管的回空串。"""
    from bll.auth import features

    need = features.TOOL_FEATURES.get(str(name or ""))
    if need:
        return need
    return features.GROUP_FEATURES.get(group_of(str(name or "")), "")


def feature_allowed(name: str) -> bool:
    """这个工具按岗位能不能用（2026-11-02，`bll/auth/features.tool_allowed`）。不归岗位管的恒能用。"""
    from bll.auth import features

    return features.tool_allowed(str(name or ""))


def open_tools_schema() -> dict:
    """`open_tools` 给模型看的那一份：组的 enum 与说明只列这个岗位能打开的组。全部能用时就是登记的那一份（逐字节不变）。"""
    spec = TOOLS["open_tools"]
    groups = allowed_groups()
    if len(groups) == len(TOOL_GROUPS):
        return {"type": "function", "function": {
            "name": spec.name, "description": spec.description, "parameters": spec.parameters}}
    return {"type": "function", "function": {
        "name": spec.name, "description": _open_tools_description(groups),
        "parameters": _p({"groups": {"type": "array", "items": {"type": "string", "enum": list(groups)},
                                     "description": "要打开的组"}}, ["groups"])}}


def _open_tools_marker(conn, args: dict) -> str:  # noqa: ARG001
    """真正的打开由 chat_service 做（它手上有这一轮的状态）；直接调 handler 只得到一句实话。"""
    return "打开工具组要由对话服务处理，后台直接调用不会打开任何东西。"


TOOLS["open_tools"] = ToolSpec(
    "open_tools", _open_tools_description(),
    _p({"groups": {"type": "array", "items": {"type": "string", "enum": list(TOOL_GROUPS)},
                   "description": "要打开的组"}}, ["groups"]),
    _open_tools_marker, True)


#: 看不到公司知识库 / AI 规则的人（2026-11-01 权限管理，`bll/auth/limits.py` 的 kb.hidden / rules.hidden）这几个工具
#: 不给模型看、调了也拦（`view_allowed`）。「只管看」（用户拍板）：转格式照样按规则转、回答照样用公司知识（每一轮自动带的
#: 那一段不在这里），只是不替他列 / 读 / 改这些页。新加一个列 / 读 / 改知识页或规则的工具，同一笔加进这张表
TOOL_VIEW: dict[str, str] = {
    **{n: "kb.hidden" for n in ("kb_page_search", "kb_page_get", "search_reference", "kb_page_propose",
                                "kb_page_update", "kb_page_hide", "kb_page_delete", "kb_page_confirm",
                                # 2026-11-08 知识库文件夹、标签与原件（计划第七节）
                                "kb_folder_list", "kb_folder_create", "kb_folder_edit", "kb_page_classify",
                                "kb_file_import",
                                # 2026-11-15 填设备参数：读知识库里写的设备参数、往公司知识那一页里记回答
                                "plant_params", "plant_answer",
                                # 2026-11-22 知识库引导：列知识库里已有哪几类资料、往里放文件与口述的内容
                                "kb_guide_status", "kb_guide_put", "kb_guide_mark")},
    **{n: "rules.hidden" for n in ("skill_propose", "skill_check", "skill_list", "skill_get", "skill_confirm",
                                   "skill_reject", "skill_close", "skill_reopen", "skill_update", "skill_delete",
                                   "inbox_rule_draft", "inbox_rule_save", "normalize_list", "normalize_add",
                                   "normalize_delete", "normalize_confirm", "contract_diff", "rule_trial",
                                   "rule_sample_list", "rule_sample_add", "rule_sample_delete")},
}


def view_allowed(name: str) -> bool:
    """这个工具这个人能不能用（看不到公司知识库 / AI 规则的人，`TOOL_VIEW` 里那几个不能）。"""
    lim = TOOL_VIEW.get(name)
    if not lim:
        return True
    from bll.auth import limits

    return not limits.has(lim)


def tool_schemas(session_mode: str = "normal", groups=None) -> list[dict]:
    """OpenAI tools 数组（给 chat 的 tools 参数）。

    按会话模式过滤：`requires_mode` 不满足的工具**不进表**——这是软闸门
    （模型看不见就不会去调），硬闸门在 chat_service 的 _denial 两处。
    `requires_cap`（2026-09-29 维护权限）同理：这个人没有那一项，工具不给模型看。

    `groups`（2026-10-06 按需分组）：None = 全部工具（老口径，权限类用例照它测）；
    给了就只发常驻的 + 这几组里的。顺序固定（常驻在前、组按 TOOL_GROUPS 的顺序）——
    前缀不变，平台的前缀缓存才命中得上。
    岗位（2026-11-02，`feature_allowed`）同理：用不了那一页的人，那一组的工具不给模型看，`open_tools` 的组 enum 也只列
    能打开的组（`open_tools_schema`）；硬调由 chat_service._denial 拦。
    `needs_data`（2026-12-12）：这家厂的公司库里没有那一类数据，工具不给模型看——判的是对话服务一轮开头记下的那一份
    （`bll/ai/company_data`），这里一条语句都不发；一次都没查过就不摆。
    """
    from bll.auth import caps

    if groups is None:
        names = [n for n in TOOLS]
    else:
        opened = [g for g in TOOL_GROUPS if g in set(groups)]
        names = list(CORE_TOOLS) + [n for g in opened for n in TOOL_GROUPS[g][2]]
    out = []
    for name in names:
        t = TOOLS.get(name)
        if t is None:
            continue
        if t.requires_mode and t.requires_mode != session_mode:
            continue
        if t.needs_data and not _company_data.offered(t.needs_data):
            continue
        if t.requires_cap and not cap_allowed(t.requires_cap):
            continue
        if t.requires_admin and not admin_allowed():
            continue
        if not view_allowed(t.name):
            continue
        if not feature_allowed(t.name):
            continue
        if t.name == "open_tools":
            out.append(open_tools_schema())
            continue
        description = t.description
        if t.name == "convert_file":
            # 这家厂的出单格式（2026-12-03）：没有就一个字不加，有了才接一句（同一个对话里不变）
            description += _file_tools.company_formats_note()
        parameters = _with_user_said(t.parameters) if offers_user_said(t) else t.parameters
        out.append({"type": "function", "function": {
            "name": t.name, "description": description, "parameters": parameters}})
    return out
