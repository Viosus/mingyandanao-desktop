"""AI 对话的工具注册表：白名单工具 + 读写分级（规则 > AI 的落地点之一）。

口径（铁律 1/2）：
- readonly=True 的工具由对话服务自动执行（查库/检索，不改任何状态）；
- readonly=False 的**写操作**必须经确认卡片：参数原值回显给用户，点「确认」才执行——
  数字与改动永远经人眼过目，LLM 不能静默落地。
- 工具入参就是模型给的 JSON：执行前逐项校验，非法值如实报错给模型重试，不猜不改。
- 单价/金额等敏感字段：查询工具一律不返回（M4 接权限后按角色放开）。

handler 签名：fn(conn: sqlite3.Connection, args: dict) -> str（返回给模型的结果文本，
JSON 串或中文短语）；conn 由对话服务按 db_path 建（测试可指向临时库）。
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from bll.config import load_remark_slots


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def _rows(cur) -> list[dict]:
    return [dict(r) for r in cur.fetchall()]


# ---------------------------------------------------------------- 只读工具

def _db_stats(conn: sqlite3.Connection, args: dict) -> str:
    out = {}
    for table, zh in (("orders", "订单"), ("contracts", "合同"), ("material_lists", "料单"),
                      ("task_sheets", "生产任务单"), ("files", "文件"),
                      ("remark_templates", "话术模板"), ("kb_entries", "记录库条目")):
        out[zh] = conn.execute(f"SELECT COUNT(1) n FROM {table}").fetchone()["n"]
    return _dump(out)


def _query_task_sheets(conn: sqlite3.Connection, args: dict) -> str:
    keyword = str(args.get("keyword") or "").strip()
    limit = min(int(args.get("limit") or 20), 50)
    sql = ("SELECT task_no, quality_grade, customer, project_name, salesman,"
           " order_date, delivery_date, packaging, product_name, total_qty, total_area_m2"
           " FROM task_sheets")
    params: list = []
    if keyword:
        sql += (" WHERE task_no LIKE ? OR customer LIKE ? OR project_name LIKE ?"
                " OR product_name LIKE ? OR salesman LIKE ?")
        params = [f"%{keyword}%"] * 5
    sql += " ORDER BY task_no LIMIT ?"
    params.append(limit)
    rows = _rows(conn.execute(sql, params))
    return _dump({"count": len(rows), "task_sheets": rows}) if rows else "没有找到匹配的任务单"


def _get_task_sheet(conn: sqlite3.Connection, args: dict) -> str:
    task_no = str(args.get("task_no") or "").strip()
    if not task_no:
        return "参数缺失：task_no（任务单号）"
    sheet = conn.execute(
        "SELECT id, task_no, quality_grade, customer, project_name, salesman, order_date,"
        " delivery_date, packaging, product_name, process_flow_json, remark_raw,"
        " total_qty, total_area_m2, total_perimeter_m, page_no"
        " FROM task_sheets WHERE task_no = ?", (task_no,)
    ).fetchone()
    if sheet is None:
        return f"没有找到任务单 {task_no}"
    lines = _rows(conn.execute(
        "SELECT seq, glass_no, width_mm, height_mm, qty, area_m2, perimeter_m,"
        " process_req, flow_card FROM task_lines WHERE task_sheet_id = ? ORDER BY id",
        (sheet["id"],),
    ))
    out = dict(sheet)
    out.pop("id", None)
    out["lines"] = lines
    return _dump(out)


def _search_material_lines(conn: sqlite3.Connection, args: dict) -> str:
    keyword = str(args.get("keyword") or "").strip()
    limit = min(int(args.get("limit") or 20), 50)
    if not keyword:
        return "参数缺失：keyword（玻璃编号/配置/图号关键词）"
    rows = _rows(conn.execute(
        "SELECT sheet_name, seq, glass_no, product_config, width_mm, height_mm, qty,"
        " piece_area_m2, total_area_m2, drawing_no, frame_drawing_no, remark"
        " FROM material_lines"
        " WHERE glass_no LIKE ? OR product_config LIKE ? OR drawing_no LIKE ?"
        "    OR frame_drawing_no LIKE ?"
        " ORDER BY id LIMIT ?",
        (f"%{keyword}%", f"%{keyword}%", f"%{keyword}%", f"%{keyword}%", limit),
    ))
    # 单价是敏感字段：本工具一律不返回（M4 接权限后按角色放开）
    return _dump({"count": len(rows), "lines": rows}) if rows else "没有找到匹配的料单行"


def _get_contract(conn: sqlite3.Connection, args: dict) -> str:
    contract_no = str(args.get("contract_no") or "").strip()
    if contract_no:
        row = conn.execute(
            "SELECT contract_no, supplier, customer, order_date, delivery_date,"
            " total_area_m2, requirements_text FROM contracts WHERE contract_no = ?",
            (contract_no,),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT contract_no, supplier, customer, order_date, delivery_date,"
            " total_area_m2, requirements_text FROM contracts ORDER BY id DESC LIMIT 1",
        ).fetchone()
    if row is None:
        return "库里没有合同记录" if not contract_no else f"没有找到合同 {contract_no}"
    # 金额/单价/定金是敏感字段：本工具不返回（M4 接权限后放开）
    return _dump(dict(row))


def _get_check_report(conn: sqlite3.Connection, args: dict) -> str:
    limit = min(int(args.get("limit") or 30), 100)
    run = conn.execute(
        "SELECT id, started_at, passed, summary FROM check_runs ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if run is None:
        return "还没有核对记录（先在订单页导入单据并跑核对）"
    findings = _rows(conn.execute(
        "SELECT severity, rule_id, where_text, message, expected, actual"
        " FROM check_findings WHERE check_run_id = ?"
        " ORDER BY CASE severity WHEN 'error' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END, id"
        " LIMIT ?",
        (run["id"], limit),
    ))
    total = conn.execute(
        "SELECT COUNT(1) n FROM check_findings WHERE check_run_id = ?", (run["id"],)
    ).fetchone()["n"]
    return _dump({
        "started_at": run["started_at"], "passed": bool(run["passed"]),
        "summary": run["summary"], "total_findings": total, "findings": findings,
        "note": f"仅列出前 {limit} 条" if total > limit else "",
    })


def _search_remarks(conn: sqlite3.Connection, args: dict) -> str:
    keyword = str(args.get("keyword") or "").strip()
    process = str(args.get("process") or "").strip()
    status = str(args.get("status") or "").strip()
    limit = min(int(args.get("limit") or 20), 50)
    sql = "SELECT id, process, text, status, seen_count FROM remark_templates WHERE 1=1"
    params: list = []
    if keyword:
        sql += " AND text LIKE ?"
        params.append(f"%{keyword}%")
    if process:
        sql += " AND process = ?"
        params.append(process)
    if status:
        sql += " AND status = ?"
        params.append(status)
    sql += " ORDER BY seen_count DESC, id LIMIT ?"
    params.append(limit)
    rows = _rows(conn.execute(sql, params))
    return _dump({"count": len(rows), "templates": rows}) if rows else "话术库里没有匹配条目"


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
    """读图纸文字（DWG 需配好 CAD 通道；读不到如实说，不猜图里有什么）。"""
    path = str(args.get("path") or "").strip()
    if not path:
        return "参数缺失：path（图纸文件路径）"
    p = Path(path)
    if not p.is_file():
        return f"找不到图纸文件：{path}"
    try:
        from bll.dwg.service import open_drawing

        doc = open_drawing(p, convert_dwg=bool(args.get("convert_dwg", True)))
    except ValueError as e:
        return str(e)
    except OSError as e:
        return f"读取图纸出错：{e}"
    limit = min(int(args.get("limit") or 120), 400)
    texts = [t.text for t in doc.texts][:limit]
    return _dump({
        "file": p.name,
        "dwg_version": doc.dwg_version,
        "dxf_version": doc.dxf_version,
        "layers": doc.layers[:40],
        "drawing_nos": doc.drawing_nos,
        "text_count": len(doc.texts),
        "texts": texts,
        "truncated": len(doc.texts) > limit,
        "warnings": doc.warnings,
    })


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


def _kb_search(conn: sqlite3.Connection, args: dict) -> str:
    keyword = str(args.get("keyword") or "").strip()
    if not keyword:
        return "参数缺失：keyword"
    rows = _rows(conn.execute(
        "SELECT id, kind, title, body FROM kb_entries"
        " WHERE title LIKE ? OR body LIKE ? ORDER BY updated_at DESC LIMIT 10",
        (f"%{keyword}%", f"%{keyword}%"),
    ))
    # 检索为空拒答不编造（kb_qa.py 口径）
    return _dump({"count": len(rows), "entries": rows}) if rows else "记录库里没有相关条目"


# ---------------------------------------------------------------- 写操作（必过确认卡片）

def _kb_add(conn: sqlite3.Connection, args: dict) -> str:
    kind = str(args.get("kind") or "note").strip()
    title = str(args.get("title") or "").strip()
    body = str(args.get("body") or "").strip()
    if not title or not body:
        return "参数缺失：title 与 body 都必填"
    if kind not in ("note", "action"):
        return "kind 只能是 note（知识条目）或 action（常用功能）"
    cur = conn.execute(
        "INSERT INTO kb_entries(kind, title, body) VALUES(?,?,?)", (kind, title, body)
    )
    conn.commit()
    return f"已记入记录库（条目 id={cur.lastrowid}）"


def _add_remark_template(conn: sqlite3.Connection, args: dict) -> str:
    process = str(args.get("process") or "").strip()
    text = str(args.get("text") or "").strip()
    if not text:
        return "参数缺失：text（话术正文）"
    aliases = load_remark_slots().get("process_aliases") or {}
    if process and process not in set(aliases.values()):
        return f"process「{process}」不在工序名册里（可用：{'、'.join(sorted(set(aliases.values())))}）"
    dup = conn.execute(
        "SELECT id FROM remark_templates WHERE process = ? AND text = ?", (process, text)
    ).fetchone()
    if dup is not None:
        conn.execute(
            "UPDATE remark_templates SET seen_count = seen_count + 1,"
            " updated_at = datetime('now', 'localtime') WHERE id = ?", (dup["id"],))
        conn.commit()
        return f"话术已存在（id={dup['id']}），出现次数 +1"
    cur = conn.execute(
        "INSERT INTO remark_templates(process, text, status) VALUES(?,?, 'pending')",
        (process, text),
    )
    conn.commit()
    return f"已入话术库（id={cur.lastrowid}，状态：待确认；词典页人工确认后转正）"


def _confirm_remark_template(conn: sqlite3.Connection, args: dict) -> str:
    tid = args.get("template_id")
    if not isinstance(tid, int):
        return "参数缺失：template_id（整数）"
    row = conn.execute("SELECT id, status FROM remark_templates WHERE id = ?", (tid,)).fetchone()
    if row is None:
        return f"没有找到话术模板 id={tid}"
    conn.execute(
        "UPDATE remark_templates SET status = 'confirmed',"
        " updated_at = datetime('now', 'localtime') WHERE id = ?", (tid,))
    conn.commit()
    return f"话术模板 id={tid} 已确认（{row['status']} → confirmed）"


# 可改字段白名单：金额/单价/明细行不在此列——那些走导入重建，不开放单点改
_ORDER_FIELDS = ("status", "order_date", "delivery_date", "project_name", "customer")


def _update_order_field(conn: sqlite3.Connection, args: dict) -> str:
    contract_no = str(args.get("contract_no") or "").strip()
    fld = str(args.get("field") or "").strip()
    value = str(args.get("value") or "").strip()
    if not contract_no or not fld:
        return "参数缺失：contract_no 与 field 都必填"
    if fld not in _ORDER_FIELDS:
        return f"字段「{fld}」不允许改（可改：{'、'.join(_ORDER_FIELDS)}）"
    row = conn.execute("SELECT id FROM orders WHERE contract_no = ?", (contract_no,)).fetchone()
    if row is None:
        return f"没有找到合同号为 {contract_no} 的订单"
    conn.execute(
        f"UPDATE orders SET {fld} = ?, updated_at = datetime('now', 'localtime') WHERE id = ?",
        (value, row["id"]),
    )
    conn.commit()
    return f"订单 {contract_no} 的 {fld} 已改为「{value}」"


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

            if not can_see_price():
                return "当前账号没有查看价格的权限，只能导出不含单价的提料分单（把 with_price 设为 false）"
        except ImportError:
            pass  # 账号模块未就绪时按单机模式放行（缺省口径）
    try:
        path = export_material_list(conn, with_price=with_price)
    except ValueError as e:
        return str(e)
    except OSError as e:
        return f"导出文件写不出去：{e}"
    kind = "带单价料单" if with_price else "提料分单（下车间版，不含价格）"
    return f"已导出{kind}到 {path}"


# ---------------------------------------------------------------- 注册表

@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict
    handler: Callable[[sqlite3.Connection, dict], str]
    readonly: bool


def _p(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or []}


TOOLS: dict[str, ToolSpec] = {t.name: t for t in (
    ToolSpec("db_stats", "统计数据库里订单/合同/料单/任务单/文件/话术/记录库的条数",
             _p({}), _db_stats, True),
    ToolSpec("query_task_sheets", "按关键词查生产任务单（单号/客户/项目/产品/业务员），返回单头列表",
             _p({"keyword": {"type": "string", "description": "检索关键词，空=全部"},
                 "limit": {"type": "integer", "description": "最多返回条数，默认 20"}}),
             _query_task_sheets, True),
    ToolSpec("get_task_sheet", "按任务单号取一张生产任务单的完整内容（单头+明细行+备注）",
             _p({"task_no": {"type": "string", "description": "任务单号，如 JX260801004.1"}},
                ["task_no"]),
             _get_task_sheet, True),
    ToolSpec("search_material_lines", "按玻璃编号/配置/图号关键词查料单明细行（不含价格）",
             _p({"keyword": {"type": "string"}, "limit": {"type": "integer"}}, ["keyword"]),
             _search_material_lines, True),
    ToolSpec("get_contract", "取合同基本信息（不含金额价格；不给合同号则取最近一份）",
             _p({"contract_no": {"type": "string"}}), _get_contract, True),
    ToolSpec("get_check_report", "取最近一次信息核对的结果（规则/发现/级别）",
             _p({"limit": {"type": "integer", "description": "最多返回发现条数，默认 30"}}),
             _get_check_report, True),
    ToolSpec("search_remarks", "在备注话术库里检索模板（按关键词/工序/状态）",
             _p({"keyword": {"type": "string"}, "process": {"type": "string",
                 "description": "工序名：切割/磨边/打孔/彩釉/钢化/均质/夹层/中空/粘副框/膜系/标签/包装/注"},
                 "status": {"type": "string", "description": "seed/pending/confirmed，空=全部"},
                 "limit": {"type": "integer"}}),
             _search_remarks, True),
    ToolSpec("compose_remark", "把若干工序话术条目按标准工序顺序排成一个规范备注块（不落库，仅排版）",
             _p({"entries": {"type": "array", "items": {"type": "object", "properties": {
                 "process": {"type": "string"}, "text": {"type": "string"}}}}}, ["entries"]),
             _compose_remark, True),
    ToolSpec("read_drawing_text",
             "读 DWG/DXF 图纸里的文字与图号（DWG 需已配好 CAD 通道，未配则只返回版本信息与说明）",
             _p({"path": {"type": "string", "description": "图纸文件完整路径"},
                 "limit": {"type": "integer", "description": "最多返回多少条文字，默认 120"}},
                ["path"]),
             _read_drawing_text, True),
    ToolSpec("link_drawing_no", "按图号查库里对应的料单行与任务单行（图纸与单据的连接键）",
             _p({"drawing_nos": {"type": "array", "items": {"type": "string"},
                                 "description": "图号列表，如 [\"BLJG-201\"]"}},
                ["drawing_nos"]),
             _link_drawing_no, True),
    ToolSpec("kb_search", "在记录库（常用功能与罕见情况）里检索",
             _p({"keyword": {"type": "string"}}, ["keyword"]), _kb_search, True),
    ToolSpec("kb_add", "往记录库添加条目（kind=note 罕见情况知识 / action 常用功能）。写操作，需用户确认",
             _p({"kind": {"type": "string"}, "title": {"type": "string"},
                 "body": {"type": "string"}}, ["title", "body"]),
             _kb_add, False),
    ToolSpec("add_remark_template", "把一条新话术加入话术库（状态=待确认）。写操作，需用户确认",
             _p({"process": {"type": "string"}, "text": {"type": "string"}}, ["text"]),
             _add_remark_template, False),
    ToolSpec("confirm_remark_template", "把话术模板标记为已确认。写操作，需用户确认",
             _p({"template_id": {"type": "integer"}}, ["template_id"]),
             _confirm_remark_template, False),
    ToolSpec("update_order_field",
             "改订单主档的一个字段（仅限 status/order_date/delivery_date/project_name/customer）。写操作，需用户确认",
             _p({"contract_no": {"type": "string"}, "field": {"type": "string"},
                 "value": {"type": "string"}}, ["contract_no", "field", "value"]),
             _update_order_field, False),
    ToolSpec("export_task_sheets_csv", "把任务单导出成 Excel 文件（存到数据盘 exports 目录）。写操作，需用户确认",
             _p({"keyword": {"type": "string", "description": "只导匹配关键词的任务单，空=全部"}}),
             _export_task_sheets_csv, False),
    ToolSpec("export_material_list",
             "导出料单 Excel。with_price=false 出下车间提料分单（不含单价，任何人可导）；"
             "with_price=true 出带单价版（需账号有看价权限）。写操作，需用户确认",
             _p({"with_price": {"type": "boolean",
                                "description": "是否含单价列；下车间用一律 false"}}),
             _export_material_list, False),
)}


def tool_schemas() -> list[dict]:
    """OpenAI tools 数组（给 chat 的 tools 参数）。"""
    return [
        {"type": "function", "function": {
            "name": t.name, "description": t.description, "parameters": t.parameters}}
        for t in TOOLS.values()
    ]
