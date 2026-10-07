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
from bll.ai import file_tools as _file_tools
from bll.ai import kb_tools as _kb_tools
from bll.ai import memory_tools as _memory_tools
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


#: db_status 探测云库时读的若依表（只 SELECT 1，不取数据）。
#: 这三张分别代表客户、ERP 订单、补片号——读得到就说明共库这条路是通的。
_CLOUD_PROBE_TABLES = ("tb_hrmcrm_customer", "tb_hrmpdteam_order", "tb_api_erp_bupian")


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

    # 综合管理系统（若依）那边读不读得到——财务与 JX 号都靠它
    probed: list[str] = []
    for table in _CLOUD_PROBE_TABLES:
        try:
            conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
            probed.append(f"{table} 读得到")
        except Exception as exc:  # noqa: BLE001
            args_ = getattr(exc, "args", ())
            code = args_[0] if args_ and isinstance(args_[0], int) else None
            why = ("没有授权" if code == 1142 else
                   "这个库里没有这张表" if (code == 1146 or "no such table" in str(exc)) else "读不了")
            probed.append(f"{table} {why}")
    lines.append("综合管理系统（若依）的表：" + "、".join(probed))
    return "\n".join(lines)


def _query_task_sheets(conn: sqlite3.Connection, args: dict) -> str:
    keyword = str(args.get("keyword") or "").strip()
    limit = min(int(args.get("limit") or 20), 50)
    # WHERE 逻辑与订单页筛选栏共用 bll/store/order_filter.py 的构建器：
    # 同一概念只有一套叫法与一条入口，改口径不用满仓库找（2026-08-31）。
    from bll.store.order_filter import build_task_sheet_where

    where, params = build_task_sheet_where(keyword=keyword)
    sql = ("SELECT task_no, quality_grade, customer, project_name, salesman,"
           " order_date, delivery_date, packaging, product_name, total_qty, total_area_m2"
           " FROM task_sheets " + where + " ORDER BY task_no LIMIT ?")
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


def _run_check(conn: sqlite3.Connection, args: dict) -> str:
    """重新跑一遍核对（**写操作**：会往库里写一次 check_run）。

    真正的逻辑在 `bll/check/from_db.py`——界面上那枚「跑核对」按钮走同一个函数，
    口径只有一份。这里是 data 面的工具（不是 ui 面），所以 handler 在工作线程里
    直接跑；`readonly=False` 保证它先弹确认卡片（铁律 2）。
    """
    from bll.check.from_db import run_check_from_db

    order_id = args.get("order_id")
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
    row = conn.execute("SELECT id FROM files WHERE id = ?", (fid,)).fetchone()
    if row is None:
        return "", f"库里没有编号为 {fid} 的文件。用 order_files 查这一单实际有哪些。", fid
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


def file_name(conn: sqlite3.Connection, file_id) -> str:
    """按 file_id 取这份文件在库里的名字。查不到返回空串。

    **不能拿取件回来那条路径的名字当它**：云端缓存按 `oss_key` 落盘（ERPF 自己传的那批
    就叫 sha256、插件写的那批是 UUID），照那个名字说话，用户听到的是
    「841eccaf…….xls」——既看不出是哪一单，也看不出是什么单据。
    """
    try:
        row = conn.execute(
            "SELECT src_path, archive_path, oss_key FROM files WHERE id = ?",
            (int(file_id),)).fetchone()
    except (TypeError, ValueError, sqlite3.Error):
        return ""
    return name_of(dict(row)) if row is not None else ""


def file_label(conn: sqlite3.Connection, file_id) -> str:
    """一份文件给人看的一句话：「文件 #37《T6-01 玻璃提料单.xls》（料单）」。查不到就返回空串。

    给确认卡片用（铁律 2：参数原值回显）——写操作的参数里只有 `file_id: 37`，
    人看不出是哪份表，得把文件名一起摆出来。文件名与单据类型的取法和 order_files 一份口径。
    """
    from bll.store.customer_overview import doc_kind_zh

    try:
        r = conn.execute("SELECT src_path, archive_path, oss_key, doc_kind FROM files WHERE id = ?",
                         (int(file_id),)).fetchone()
    except (TypeError, ValueError, sqlite3.Error):
        return ""
    if r is None:
        return ""
    r = dict(r)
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
    from bll.store.order_ops import find_order_by_any_no

    text = str(args.get("order_no") or "").strip()
    if not text:
        return "参数缺失：order_no（合同号或单据号）"
    order = find_order_by_any_no(conn, text)
    if order is None:
        return f"没有找到合同号或单据号「{text}」"
    rows = order_file_rows(conn, int(order["id"]), include_outputs=True)
    if not rows:
        return f"合同号 {order.get('contract_no') or '未提供'} 名下库里没有登记任何文件。"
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
    return _dump({"合同号": order.get("contract_no") or "未提供",
                  "文件": out,
                  "说明": "读内容用 read_file（Excel 细看或要改用 excel_read）并传 file_id；"
                          "转格式用 convert_file，核对用 check_files。文件本体在云端，会自动取回本机。"})


def _excel_read(conn: sqlite3.Connection, args: dict) -> str:
    """读一份 Excel 的内容（只读）。AI 编辑表格前先用这个看清现状。按 file_id 取件，云端自动取回。"""
    from bll.excel.session import read_sheet

    path, note, _fid = _library_file(conn, args)
    if not path:
        return note
    data, said = read_sheet(path, str(args.get("sheet") or ""),
                            max_rows=min(int(args.get("max_rows") or 100), 300))
    if data is None:
        return said
    out = {"sheet": data["sheet"], "rows": data["rows"]}
    if note:
        out["取件说明"] = note
    if data["truncated"]:
        out["note"] = data["truncated"]
    if not data["editable"]:
        out["readonly"] = data["why_readonly"]
    return _dump(out)


def _excel_set_cells(conn: sqlite3.Connection, args: dict) -> str:
    """改 Excel 单元格（**写操作**：readonly=False 先弹确认卡片，参数原值回显）。

    真正的逻辑在 `bll/excel/session.set_cells`——界面上的「保存」走同一个函数：
    先备份原件再写、坏地址整批拒绝、一次上限 20 格。
    """
    from bll.excel.session import set_cells

    path, note, fid = _library_file(conn, args)
    if not path:
        return note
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
    limit = min(int(args.get("limit") or 30), 100)
    run = conn.execute(
        "SELECT id, started_at, passed, summary FROM check_runs ORDER BY id DESC LIMIT 1"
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


def _kb_search(conn: sqlite3.Connection, args: dict) -> str:
    keyword = str(args.get("keyword") or "").strip()
    if not keyword:
        return "参数缺失：keyword"
    from bll.store.kb_entries import LIVE

    rows = _rows(conn.execute(
        "SELECT id, kind, title, body FROM kb_entries"
        f" WHERE (title LIKE ? OR body LIKE ?) AND {LIVE} ORDER BY updated_at DESC LIMIT 10",
        (f"%{keyword}%", f"%{keyword}%"),
    ))
    # 检索为空拒答不编造（kb_qa.py 口径）
    return _dump({"count": len(rows), "entries": rows}) if rows else "记录库里没有相关条目"


# ---------------------------------------------------------------- 写操作（必过确认卡片）

#: kb_add 可绑定的页面（与 activity/ui_actions.KNOWN_PAGES 保持一致，测试锁定；
#: 不含 chat——对话常驻左侧，绑它没有意义）
_ACTION_PAGES = ("orders", "format", "check", "pricing", "deliver",
                 "excel", "form", "dict", "kb", "settings", "about",
                 "home", "customers", "meetings")


def _kb_add(conn: sqlite3.Connection, args: dict) -> str:
    kind = str(args.get("kind") or "note").strip()
    title = str(args.get("title") or "").strip()
    body = str(args.get("body") or "").strip()
    if not title or not body:
        return "参数缺失：title 与 body 都必填"
    if kind not in ("note", "action"):
        return "kind 只能是 note（知识条目）或 action（常用功能）"
    # 常用功能可绑页面（第 8 条）：绑了之后侧栏「搜索」（Ctrl+K）的「常用功能」里点一下就带参数跳过去
    # （原先是索引栏，2026-09-24 改版退休）。
    # 页面名册与界面动作同一份（activity/ui_actions.KNOWN_PAGES 是 UI 层的表，
    # bll 不许 import ui/activity——这里按约定复刻同一组 key，有测试锁两边一致）。
    action_json = ""
    page = str(args.get("page") or "").strip()
    if kind == "action" and page:
        if page not in _ACTION_PAGES:
            return (f"没有叫「{page}」的页面，可绑定的是：" + "、".join(_ACTION_PAGES))
        params: dict = {}
        keyword = str(args.get("keyword") or "").strip()
        if keyword:
            params["keyword"] = keyword
        action_json = _dump({"page": page, "params": params})
    # 写入口收在 bll/store/kb_entries（2026-09-29 维护权限）：没有「维护知识库」时存成待确认的提议
    from bll.store import kb_entries

    new_id, said = kb_entries.add(conn, kind, title, body, action_json, source_ref="AI 提议")
    if new_id is not None and action_json:
        said += f"，已绑定到「{page}」页——侧栏「搜索」（Ctrl+K）的「常用功能」里点一下就能跳"
    return said


def _add_remark_template(conn: sqlite3.Connection, args: dict) -> str:
    """新增话术。真正的逻辑在 `bll/remarks/library.py`——词典页的「新增话术」
    按钮调的是同一个函数，口径只有一份（2026-08-29 提出去的，见该文件头部）。"""
    from bll.remarks.library import add_template

    _created, said = add_template(conn, str(args.get("process") or ""),
                                  str(args.get("text") or ""), source_ref="AI 提议")
    return said


def _confirm_remark_template(conn: sqlite3.Connection, args: dict) -> str:
    tid = args.get("template_id")
    if not isinstance(tid, int):
        return "参数缺失：template_id（整数）"
    row = conn.execute("SELECT id, status FROM remark_templates WHERE id = ?", (tid,)).fetchone()
    if row is None:
        return f"没有找到话术模板 id={tid}"
    # 走 bll/remarks/library（2026-09-29）：原先这里自己写一条 UPDATE，权限闸门只能落在一处
    from bll.remarks.library import confirm_templates

    said = confirm_templates(conn, [tid])
    if said.startswith("已确认"):
        return f"话术模板 id={tid} 已确认（{row['status']} → confirmed）"
    return said


# 可改字段白名单：金额/单价/明细行不在此列——那些走导入重建，不开放单点改
_ORDER_FIELDS = ("status", "order_date", "delivery_date", "project_name", "customer")


def _update_order_field(conn: sqlite3.Connection, args: dict) -> str:
    from bll.store.order_ops import validate_order_field

    contract_no = str(args.get("contract_no") or "").strip()
    fld = str(args.get("field") or "").strip()
    value = str(args.get("value") or "").strip()
    if not contract_no or not fld:
        return "参数缺失：contract_no 与 field 都必填"
    if fld not in _ORDER_FIELDS:
        return f"字段「{fld}」不允许改（可改：{'、'.join(_ORDER_FIELDS)}）"
    why = validate_order_field(fld, value)      # 日期格式 / 客户名不许抹空（2026-09-04）
    if why:
        return why
    row = conn.execute("SELECT id FROM orders WHERE contract_no = ?", (contract_no,)).fetchone()
    if row is None:
        return f"没有找到合同号为 {contract_no} 的订单"
    conn.execute(
        f"UPDATE orders SET {fld} = ?, updated_at = datetime('now', '+8 hours') WHERE id = ?",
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

            allowed = can_see_price()
        except Exception as exc:  # noqa: BLE001 - 判不出权限一律按没有权限（同 _finance_allowed）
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
    from bll.store.order_ops import create_order

    customer = str(args.get("customer") or "").strip()
    try:
        oid, no = create_order(
            conn, customer=customer,
            project_name=str(args.get("project_name") or ""),
            order_date=str(args.get("order_date") or ""),
            delivery_date=str(args.get("delivery_date") or ""),
            contract_no=str(args.get("contract_no") or ""))
    except ValueError as exc:
        return str(exc)
    said = f"已新建合同号「{no}」（客户 {customer}，订单 id={oid}）。文件、任务单、沟通记录可以归到它名下。"
    # 接单时一口气报了 S 打头的单据号：同一张确认卡片里一并落地（2026-09-07 审计）
    doc_no = str(args.get("doc_no") or "").strip()
    if doc_no:
        from bll.store.order_ops import set_doc_no

        try:
            said += " " + set_doc_no(conn, oid, doc_no)
        except ValueError as exc:
            said += f" 单据号没有记上：{exc}"
    return said


def _get_order(conn: sqlite3.Connection, args: dict) -> str:
    """按单号或单据号查一单（只读）：基本信息、名下单据数量、归档文件夹在哪（2026-09-07：
    「拿着单据号能到那一单的整个文件夹」——AI 要答得出路径）。"""
    from bll.store.customer_overview import order_summary
    from bll.store.order_ops import find_order_by_any_no

    text = str(args.get("order_no") or "").strip()
    if not text:
        return "参数缺失：order_no（合同号或单据号）"
    order = find_order_by_any_no(conn, text)
    if order is None:
        return f"没有找到合同号或单据号「{text}」"
    oid = int(order["id"])
    counts = order_summary(conn, oid)
    lines = [
        f"合同号：{order.get('contract_no') or '未提供'}",
        f"单据号：{order.get('doc_no') or '未提供'}",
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
    return "\n".join(lines)


def _set_doc_no(conn: sqlite3.Connection, args: dict) -> str:
    """给某单填 / 改 / 清「单据号」（ERP 给的 S 打头号，与单号一一对应；2026-09-07）。写操作，走确认卡片。"""
    from bll.store.order_ops import find_order_by_any_no, set_doc_no

    order_no = str(args.get("order_no") or "").strip()
    if not order_no:
        return "参数缺失：order_no（合同号）"
    if "doc_no" not in args:
        return "参数缺失：doc_no（S 打头的单据号；要清掉请显式传空串）"
    order = find_order_by_any_no(conn, order_no)
    if order is None:
        return f"没有找到合同号或单据号「{order_no}」"
    try:
        return set_doc_no(conn, int(order["id"]), str(args.get("doc_no") or ""))
    except ValueError as exc:
        return str(exc)


_ASSIGN_KINDS = ("file", "task_sheet", "chat_message")


def _assign_to_order(conn: sqlite3.Connection, args: dict) -> str:
    from bll.store.order_ops import (
        bind_chat_messages,
        bind_files,
        bind_task_sheets,
        find_order_by_any_no,
    )

    order_no = str(args.get("order_no") or "").strip()
    kind = str(args.get("kind") or "").strip()
    ids = args.get("ids")
    unbind = bool(args.get("unbind", False))
    if kind not in _ASSIGN_KINDS:
        return f"kind 只能是 {' / '.join(_ASSIGN_KINDS)}"
    if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids) or not ids:
        return "参数缺失：ids（整数 id 列表）"
    if order_no:
        order = find_order_by_any_no(conn, order_no)     # 单号或单据号都认（2026-09-07）
        if order is None:
            return f"没有找到合同号或单据号「{order_no}」"
        order_id = int(order["id"])
    elif unbind:
        order_id = None          # 显式要求取消归属
    else:
        # 漏传单号不能静默变成「取消归属」（2026-09-04 复核意见）
        return "参数缺失：order_no（合同号）。要取消归属请显式传 unbind=true"
    try:
        if kind == "file":
            return bind_files(conn, order_id, ids)
        if kind == "task_sheet":
            return bind_task_sheets(conn, order_id, ids)
        return bind_chat_messages(conn, order_id, ids)
    except ValueError as exc:
        return str(exc)


def _add_chat_note(conn: sqlite3.Connection, args: dict) -> str:
    from bll.store.chat_records import add_message
    from bll.store.order_ops import find_order_by_any_no

    customer = str(args.get("customer") or "").strip()
    content = str(args.get("content") or "").strip()
    if not customer or not content:
        return "参数缺失：customer（客户名）与 content（内容）都必填"
    order_id = None
    order_no = str(args.get("order_no") or "").strip()
    if order_no:
        order = find_order_by_any_no(conn, order_no)
        if order is None:
            return f"没有找到合同号或单据号「{order_no}」"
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
    where = f"，已归到合同号「{order_no}」" if order_no else ""
    return f"已记入「{customer}」的沟通记录（id={mid}{where}）。"


def _sync_crm(conn: sqlite3.Connection, args: dict) -> str:  # noqa: ARG001
    """从综合管理系统同步（只读对方表，写自己的镜像表；本包无删除）。"""
    from bll.erp_link.sync import sync_all

    return sync_all(conn)


def _order_export_readiness(conn: sqlite3.Connection, args: dict) -> str:
    """「导出订单」/「导出合同」前的体检（只读）：明细有没有、价格齐不齐、甲方资料缺什么。
    单据本身由界面出（接单页那两个按钮 → 报价页 / 表单），AI 只能带路：open_page / open_form。"""
    from bll.exports_order import collect_order_sheet, price_status
    from bll.store.customers import get_customer
    from bll.store.order_ops import find_order_by_any_no

    order_no = str(args.get("order_no") or "").strip()
    if not order_no:
        return "参数缺失：order_no（合同号或单据号）"
    order = find_order_by_any_no(conn, order_no)
    if order is None:
        return f"没有找到合同号或单据号「{order_no}」"
    oid = int(order["id"])
    order_no = str(order.get("contract_no") or order_no)
    status = price_status(conn, oid)
    _data, missing = collect_order_sheet(conn, oid)
    lines = [f"合同号「{order_no}」出订单文书的准备情况："]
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


def _finance_allowed() -> str:
    """财务数据的看价门控。返回空串 = 放行，否则是中文拒绝理由。

    口径同「导出带价文书」：单价金额受 can_see_price 管，回款欠款比单价更敏感，同样受它管。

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
        return ("判不出当前账号有没有看价权限（权限模块没加载起来），财务数据先不显示。"
                "请联系管理员检查安装是否完整。")
    return "" if allowed else "当前账号没有查看价格的权限，财务数据不予显示。需要请联系管理员。"


def _get_customer_finance(conn: sqlite3.Connection, args: dict) -> str:
    """查一个客户的钱（只读，来自综合管理系统 CRM）。"""
    from bll.erp_link.finance import FinanceUnavailable, customer_finance

    why = _finance_allowed()
    if why:
        return why
    customer = str(args.get("customer") or "").strip()
    if not customer:
        return "参数缺失：customer（客户名）"
    try:
        data = customer_finance(conn, customer, limit=int(args.get("limit") or 20))
    except FinanceUnavailable as exc:
        return str(exc)
    except ValueError as exc:
        return str(exc)
    if not data.get("found"):
        return str(data.get("note") or f"查不到「{customer}」的财务数据")
    return _dump(data)


def _get_receivables(conn: sqlite3.Connection, args: dict) -> str:
    """全厂应收概览（只读）。"""
    from bll.erp_link.finance import FinanceUnavailable, receivables_overview

    why = _finance_allowed()
    if why:
        return why
    try:
        data = receivables_overview(conn, limit=int(args.get("limit") or 20))
    except FinanceUnavailable as exc:
        return str(exc)
    return _dump(data) if data["count"] else "综合管理系统里还没有任何客户的合同或回款记录。"


def _update_customer_info(conn: sqlite3.Connection, args: dict) -> str:
    """改 / 录客户资料（写操作，确认卡片回显）。只增改不删；字段名册在 bll/store/customers.EDITABLE_FIELDS。"""
    from bll.store.customers import EDITABLE_FIELDS, create_customer, get_customer, update_customer

    name = str(args.get("customer") or "").strip()
    fields = args.get("fields")
    if not name:
        return "参数缺失：customer（客户全名）"
    if not isinstance(fields, dict) or not fields:
        return ("参数缺失：fields（要改的项，键 → 值），可用的键：" +
                "、".join(f"{k}（{v}）" for k, v in EDITABLE_FIELDS))
    row = get_customer(conn, name)
    try:
        if row is None:
            _cid, said = create_customer(conn, name, {str(k): v for k, v in fields.items()})
            return said
        return update_customer(conn, int(row["id"]), {str(k): v for k, v in fields.items()})
    except ValueError as exc:
        return str(exc)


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
    #: 没有的人：tool_schemas 不给模型看（软闸），chat_service._deny_reason 出卡片前与执行前各拦一次（硬闸）。
    #: 权限的真正判据在 bll 写函数里，这一格只是让模型别白出一张卡片。
    requires_cap: str = ""
    #: True = handler 是三参签名 fn(conn, args, ctx: ToolContext)——
    #: 需要知道「这是哪个会话的哪一轮」的工具（skill 的 source_ref）用它。
    #: 缺省 False 保持两参签名，既有工具与直接调 handler 的测试都不用动。
    needs_ctx: bool = False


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


def _p(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or []}


def _ui_only(conn: sqlite3.Connection, args: dict) -> str:  # noqa: ARG001
    """surface="ui" 工具的兜底 handler——正常路径永远走不到这里。

    chat_service 见 surface="ui" 就改抛 ui_action 事件交给主线程执行（工作线程
    禁碰 Qt 控件）。留这个兜底是为了：万一有人绕过 chat_service 直接调 handler，
    得到的是一句实话，而不是一个假的成功（铁律 3）。
    """
    return "这条是界面动作，要由界面在主线程执行，后台不能代劳。"


TOOLS: dict[str, ToolSpec] = {t.name: t for t in (
    ToolSpec("db_stats", "统计数据库里订单/合同/料单/任务单/文件/话术/记录库的条数",
             _p({}), _db_stats, True),
    ToolSpec("db_status",
             "查现在连的是本机库还是公司云数据库（主机/库名/各表条数/综合管理系统的表读不读得到）。"
             "用户问「你能看到云数据库吗」「怎么查不到数据」「是不是没连上」，"
             "或者你查出来的条数明显不对（比如库里一单都没有）时，先用这个查清楚再回答。只读",
             _p({}), _db_status, True),
    ToolSpec("query_task_sheets", "按关键词查生产任务单（合同号/客户/项目/产品/业务员），返回单头列表",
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
    ToolSpec("order_files",
             "列出某一单名下库里登记的全部文件：file_id、单据类型、文件名、在哪儿（云端/本机缓存）。"
             "要读任何一份文件之前先调这个拿 file_id",
             _p({"order_no": {"type": "string", "description": "合同号或单据号"}}, ["order_no"]),
             _order_files, True),
    ToolSpec("recent_files",
             "列出文件编号：先列本会话里用户刚放进对话的那几份（标着「本会话刚放进来的」），"
             "再列库里最近登记的：file_id、文件名、单据类型、登记时间、挂在哪一单。"
             "用户说「刚才那份」「我放进来的文件」而你手上没有 file_id 时用它；刚放进来的优先",
             _p({"limit": {"type": "integer", "description": "库里最近登记的最多列几份，默认 10"}}),
             _file_tools.recent_files, True, needs_ctx=True),
    ToolSpec("read_file",
             "读一份文件的内容：PDF、Word、txt、CSV、Excel、CAD 图纸都认，返回正文与表格。"
             "用户让你看某份单据、问它里面写了什么时用这个。file_id 不传 = 用户本会话刚放进来的"
             "最近那一份。扫描件与照片没有电子文字，这条会如实说读不出并告诉你走哪条路",
             _p({"file_id": {"type": "integer", "description": "库里的文件编号（order_files / recent_files 查得到）；不传 = 本会话刚放进来的最近那份"},
                 "max_chars": {"type": "integer", "description": "最多返回多少字正文，默认 3000"},
                 "max_rows": {"type": "integer", "description": "每张表最多返回多少行，默认 30"}}),
             _file_tools.read_file, True, needs_ctx=True),
    ToolSpec("convert_file",
             "把一份或几份文件转成另一种格式（与整理页同一条路）：target 填 text 提取文字 / "
             "excel / pdf / word / images。转 Excel 时 layout 可以指定厂里的单据版式——"
             "order 订单、contract 加工承揽合同（附明细）、contract_flat 合同（不附明细）、"
             "detail 订货明细、statement 对账单（带序号）、statement_plain 对账单（不带序号）；"
             "留空就由模型看着整理。转出来的文件会直接摆在对话里让用户点开。"
             "转 CAD（DXF）这里做不了，要去整理页定比例。写操作，需用户确认",
             _p({"file_ids": {"type": "array", "items": {"type": "integer"},
                              "description": "要转的文件编号，可以几份一起转成一份；不传 = 用户本会话刚放进来的那几份"},
                 "target": {"type": "string",
                            "description": "text / excel / pdf / word / images"},
                 "layout": {"type": "string",
                            "description": "厂里的单据版式，只在 target=excel 时管用；留空=不指定"},
                 "notes": {"type": "string",
                           "description": "用户在对话里对这次转换的更正或补充，逐字转述（与原件冲突时以它为准）；没有就不传"}},
                ["target"]),
             _file_tools.convert_file, False, needs_ctx=True),
    ToolSpec("check_files",
             "拿几份文件互相核对（与核对页的核对框同一条路，只读、不落库），"
             "出一份简单版报告。file_ids 是第一个框，compare_with 是第二个框"
             "（要「这两份对一对」时填它）；file_ids 不传 = 用户本会话刚放进来的那几份一起核对。"
             "扫描件与照片也读：先让视觉模型抄成文字（恒需人工核对）。"
             "use_ai=true 会让 AI 先看懂文件语义再让模块算数，慢一些",
             _p({"file_ids": {"type": "array", "items": {"type": "integer"},
                              "description": "第一个核对框里放哪几份文件；不传 = 本会话刚放进来的那几份"},
                 "compare_with": {"type": "array", "items": {"type": "integer"},
                                  "description": "第二个核对框；只核对一批文件时留空"},
                 "use_ai": {"type": "boolean",
                            "description": "true = 叫 AI 先理解语义（数字仍由模块算）"}}),
             _file_tools.check_files, True, needs_ctx=True),
    ToolSpec("excel_read",
             "读一份 Excel 表格的内容（xlsx/xls）。用户让你看或改某份表时，"
             "先用这个把现状读出来。文件本体在云端，按 file_id 自动取回，不需要路径",
             _p({"file_id": {"type": "integer", "description": "库里的文件编号（order_files 查得到）"},
                 "sheet": {"type": "string", "description": "工作表名，空=第一张"},
                 "max_rows": {"type": "integer"}}, ["file_id"]),
             _excel_read, True),
    ToolSpec("excel_set_cells",
             "改一份 xlsx 的若干单元格并保存（保存前自动备份原件）。"
             "一次最多 20 格；单元格地址写 D5 这种格式；值以 = 开头就是写公式。"
             "写操作，需用户确认",
             _p({"file_id": {"type": "integer", "description": "库里的文件编号（order_files 查得到）；改完自动回传云端"},
                 "sheet": {"type": "string", "description": "工作表名，空=第一张"},
                 "cells": {"type": "array", "description": "要改的格",
                           "items": {"type": "object", "properties": {
                               "cell": {"type": "string"},
                               "value": {}}, "required": ["cell"]}}},
                ["file_id", "cells"]),
             _excel_set_cells, False),
    ToolSpec("skill_propose",
             "把一条 AI 规则记成待确认的提议（发现 AI 哪里做错了、厂里有新的写法要求，就用这个记下来）。"
             "确认之后才会真正约束 AI。任何人都能提议。"
             "AI收件箱里「哪一项不算缺」的收件规则不在这里提（只在资源页 AI收件箱那一单上交）。写操作，需用户确认",
             # 键的词表以 bll/knowledge/model.py 为准（FEATURES / LAYOUTS / STAGES）；inbox（收件核对）这一档
             # 对话里不收（kb_tools 文件头最后一条，2026-10-04）
             _p({"title": {"type": "string", "description": "一句话标题（规则之间互相指的时候靠它认）"},
                 "body": {"type": "string", "description": "规则正文：什么情况下该怎么写 / 怎么做"},
                 "feature": {"type": "string",
                             "description": "用在哪：chat 对话 / format 转格式 / check 核对 / scan 识图 / any 都用；"
                                            "缺省 chat。inbox（收件核对）不在这里提"},
                 "layout": {"type": "string",
                            "description": "转格式时用在哪种单据：forms 各种单据 / contract 合同 / order 订单 / "
                                           "statement 对账单 / detail 明细 / drawing 图纸 / any；缺省 any"},
                 "stage": {"type": "string",
                           "description": "对话时属于哪一步：intake 接单 / format 格式 / check 核对"
                                          " / quote 报价 / deliver 交付 / global 全阶段通用"},
                 "customer": {"type": "string", "description": "只对某一家客户：写客户全称，缺省空"},
                 "match_terms": {"type": "string",
                                 "description": "命中词，顿号或逗号分开；原文里出现了才带这一条"},
                 "severity": {"type": "string",
                              "description": "must 必守（原文之后再点一次名）/ should 应当 / hint 提示"}},
                ["title", "body"]),
             _kb_tools.skill_propose, False, needs_ctx=True),
    ToolSpec("skill_list", "查看规则库里的规则（随程序发的与公司库里的都在；按适用 / 阶段 / 状态 / 关键词筛）",
             _p({"feature": {"type": "string",
                             "description": "chat / format / check / scan / inbox（收件规则：程序照它判 AI收件箱"
                                            "里哪一项算不算缺，不发给 AI），空=全部"},
                 "stage": {"type": "string"},
                 "status": {"type": "string",
                            "description": "pending 待确认 / confirmed 已确认 / hidden 已关掉，空=全部"},
                 "keyword": {"type": "string"}}),
             _kb_tools.skill_list, True),
    ToolSpec("skill_confirm",
             "把规则标记为已确认（开始约束 AI）。只有维护模式对话可用。写操作，需用户确认",
             _p({"ids": {"type": "array", "items": {"type": "integer"}}}, ["ids"]),
             _kb_tools.skill_confirm, False, requires_mode="maintenance", requires_cap="kb.review"),
    ToolSpec("skill_update",
             "修改一条规则（只改给到的字段，改完退回待确认）。随程序发的规则会另存一条盖住它。"
             "收件规则（收件核对）不在这里改。只有维护模式对话可用。写操作，需用户确认",
             _p({"id": {"type": "string",
                        "description": "skill_list 里 id 那一格：公司库里的是数字，随程序发的是 shipped:… 那一串"},
                 "title": {"type": "string"}, "body": {"type": "string"},
                 "feature": {"type": "string"}, "layout": {"type": "string"},
                 "stage": {"type": "string"}, "customer": {"type": "string"},
                 "match_terms": {"type": "string"}, "severity": {"type": "string"}}, ["id"]),
             _kb_tools.skill_update, False, requires_mode="maintenance", requires_cap="rules.edit"),
    ToolSpec("skill_delete",
             "删除公司库里的规则（随程序发的删不了）。只有维护模式对话可用。写操作，需用户确认",
             _p({"ids": {"type": "array", "items": {"type": "integer"}}}, ["ids"]),
             _kb_tools.skill_delete, False, requires_mode="maintenance", requires_cap="rules.edit"),
    ToolSpec("run_check",
             "重新跑一遍信息核对（拿库里的合同、料单、任务单互相对）。"
             "用户说「重新核对一下」「再对一遍」时用这个；只是想看上次结果就用"
             "get_check_report。写操作，需用户确认",
             _p({"order_id": {"type": "integer",
                              "description": "只核对某一单；不给就核对最新的那一单"}}),
             _run_check, False),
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
    ToolSpec("kb_search", "在记录库（常用功能与罕见情况）里检索",
             _p({"keyword": {"type": "string"}}, ["keyword"]), _kb_search, True),
    ToolSpec("kb_add",
             "往记录库添加条目（kind=note 罕见情况知识 / action 常用功能）。"
             "常用功能可用 page（+可选 keyword）绑定一个页面，"
             "侧栏「搜索」（Ctrl+K）的「常用功能」里点一下就跳。"
             "写操作，需用户确认",
             _p({"kind": {"type": "string"}, "title": {"type": "string"},
                 "body": {"type": "string"},
                 # 照 _ACTION_PAGES 生成（2026-09-24）：原先手抄一份，里面还留着早就不存在的 dwg，
                 # 模型照着填只会被 _kb_add 拒掉；新加的 home 也没跟上
                 "page": {"type": "string",
                          "description": "常用功能要打开的页面 key：" + "/".join(_ACTION_PAGES)},
                 "keyword": {"type": "string", "description": "打开后定位的关键词"}},
                ["title", "body"]),
             _kb_add, False),
    # 记录库的改与确认（2026-09-29 知识库维护权限）。AI 不能删（test_ai_no_delete），删回界面上删
    ToolSpec("kb_update",
             "改记录库的一条（只改给到的字段）。要「维护知识库」权限。写操作，需用户确认",
             _p({"id": {"type": "integer"}, "kind": {"type": "string"},
                 "title": {"type": "string"}, "body": {"type": "string"}}, ["id"]),
             _kb_tools.kb_update, False, requires_cap="kb.edit"),
    ToolSpec("kb_confirm",
             "把记录库里待确认的提议转成生效。要「审核确认」权限。写操作，需用户确认",
             _p({"ids": {"type": "array", "items": {"type": "integer"}}}, ["ids"]),
             _kb_tools.kb_confirm, False, requires_cap="kb.review"),
    # 公司知识（2026-09-29）：查、提议、改、关掉、确认。提议人人可；关掉能恢复（AI 不能删）
    ToolSpec("kb_page_search",
             "查公司知识里的页（按关键词找标题、正文、客户、命中词；可按状态筛）。"
             "用户问公司知识里写了什么、想改哪一页时先用这个找到编号。只读",
             _p({"keyword": {"type": "string"},
                 "status": {"type": "string", "description": "pending 待确认 / confirmed 已确认 / hidden 已关掉，空=全部"}}),
             _kb_tools.kb_page_search, True),
    # 参考资料检索（2026-09-30 第二期）：国标、作业指导书全文按条款切好，按问题找几段原文、带出处
    ToolSpec("search_reference",
             "按问题从资料库（国家标准、本厂作业指导书与公司知识）里检索几段原文，每段带出处"
             "（标准号 + 条号 / 资料名）。问国标或工艺怎么规定时用；一次没找到就换个说法再查。只读",
             _p({"query": {"type": "string", "description": "想查什么，用标准里可能出现的词，如「中空玻璃 露点」"},
                 "top_k": {"type": "integer", "description": "最多返回几段，默认 5"}}, ["query"]),
             _kb_tools.search_reference, True),
    ToolSpec("kb_page_propose",
             "提议一页公司共享的知识（存成待确认，确认之前不发给 AI）。任何人都能提议。写操作，需用户确认",
             _p({"title": {"type": "string"}, "body": {"type": "string"},
                 "kind": {"type": "string",
                          "description": "profile 客户档案 / case 案例 / doc 制度文档（缺省）；规则请用 skill_propose"},
                 "feature": {"type": "string",
                             "description": "适用哪个功能：any 都适用 / chat 对话 / format 转格式 / check 核对 / scan 识图"},
                 "match_terms": {"type": "string", "description": "命中词，顿号或逗号分开；原文里出现才带上这一页"}},
                ["title", "body"]),
             _kb_tools.kb_page_propose, False),
    ToolSpec("kb_page_update",
             "改公司知识的一页（只改给到的字段，改完退回待确认）。要「维护知识库」权限。写操作，需用户确认",
             _p({"id": {"type": "integer"}, "title": {"type": "string"}, "body": {"type": "string"},
                 "feature": {"type": "string"}, "match_terms": {"type": "string"}}, ["id"]),
             _kb_tools.kb_page_update, False, requires_cap="kb.edit"),
    ToolSpec("kb_page_hide",
             "关掉公司知识的几页（不再发给 AI，能恢复）。要「维护知识库」权限。写操作，需用户确认",
             _p({"ids": {"type": "array", "items": {"type": "integer"}}}, ["ids"]),
             _kb_tools.kb_page_hide, False, requires_cap="kb.edit"),
    ToolSpec("kb_page_confirm",
             "把公司知识里待确认的页确认（开始发给 AI）。要「审核确认」权限。写操作，需用户确认",
             _p({"ids": {"type": "array", "items": {"type": "integer"}}}, ["ids"]),
             _kb_tools.kb_page_confirm, False, requires_cap="kb.review"),
    ToolSpec("add_remark_template", "把一条新话术加入话术库（状态=待确认）。写操作，需用户确认",
             _p({"process": {"type": "string"}, "text": {"type": "string"}}, ["text"]),
             _add_remark_template, False),
    ToolSpec("confirm_remark_template", "把话术模板标记为已确认。要「审核确认」权限。写操作，需用户确认",
             _p({"template_id": {"type": "integer"}}, ["template_id"]),
             _confirm_remark_template, False, requires_cap="kb.review"),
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

    # ---- 单号与归属（2026-09-04；只存、只改、不删）----
    ToolSpec("create_order",
             "新建一个合同号（订单）。contract_no 留空就按厂里的规则出临时号（前缀见配置，如 LS）；"
             "JX 开头的是 ERP 出的号，只能在库里或综合管理系统里查得到时采用、不能编。"
             "已存在会拒绝。写操作，需用户确认",
             _p({"customer": {"type": "string", "description": "客户名（必填）"},
                 "project_name": {"type": "string"},
                 "order_date": {"type": "string", "description": "下单日期 YYYY-MM-DD，空=今天"},
                 "delivery_date": {"type": "string", "description": "交货日期 YYYY-MM-DD"},
                 "contract_no": {"type": "string", "description": "指定合同号；空=自动出号"},
                 "doc_no": {"type": "string", "description": "ERP 给的 S 打头单据号（有就一并记上；与合同号是两套号）"}},
                ["customer"]),
             _create_order, False),
    ToolSpec("get_order",
             "按合同号或单据号（S 打头）查一单：客户 / 项目 / 状态 / 日期、名下任务单 / 料单 / 合同 / 报价 / 文件数量、"
             "以及这一单的归档文件夹路径（客户/项目/合同号）。只读",
             _p({"order_no": {"type": "string", "description": "合同号或单据号"}}, ["order_no"]),
             _get_order, True),
    ToolSpec("set_doc_no",
             "给某单填 / 改 / 清「单据号」——ERP 给的、S 打头的号，与合同号一一对应，一个单据号只能对一单；"
             "单据号对应的是这一单整个归档文件夹。order_no 可填合同号或该单已有的单据号；doc_no 传空串 = 清掉。"
             "只改这一格，名下资料不动。写操作，需用户确认",
             _p({"order_no": {"type": "string", "description": "合同号（或该单已有的单据号）"},
                 "doc_no": {"type": "string", "description": "S 打头的单据号；空串 = 清掉"}},
                ["order_no", "doc_no"]),
             _set_doc_no, False),
    ToolSpec("assign_to_order",
             "把文件 / 任务单 / 沟通记录归到某个合同号名下（文件会连带它解析出的料单/合同/任务单）。"
             "只改归属，不动内容。取消归属要显式传 unbind=true。写操作，需用户确认",
             _p({"order_no": {"type": "string", "description": "合同号（取消归属时可空，但须 unbind=true）"},
                 "kind": {"type": "string", "description": "file 文件 / task_sheet 任务单 / chat_message 沟通记录"},
                 "ids": {"type": "array", "items": {"type": "integer"},
                         "description": "要归属的记录 id 列表"},
                 "unbind": {"type": "boolean", "description": "true = 取消这些记录的合同号归属"}},
                ["kind", "ids"]),
             _assign_to_order, False),
    ToolSpec("add_chat_note",
             "给某客户记一条沟通记录（如电话/口头沟通的要点），可归到某合同号。写操作，需用户确认",
             _p({"customer": {"type": "string"}, "content": {"type": "string"},
                 "sender": {"type": "string", "description": "发送人，空=运营"},
                 "sent_at": {"type": "string", "description": "YYYY-MM-DD HH:MM:SS，空=现在"},
                 "order_no": {"type": "string"}},
                ["customer", "content"]),
             _add_chat_note, False),
    ToolSpec("order_export_readiness",
             "出订单文书（客户的大合同版式）前的体检：明细有没有、价格齐不齐、甲方资料缺什么，"
             "并告诉你下一步该用 open_page 去报价页还是 open_form 开合同表单。只读",
             _p({"order_no": {"type": "string"}}, ["order_no"]),
             _order_export_readiness, True),
    ToolSpec("get_customer_info",
             "查一个客户的资料：联系人、电话、地址、税号、开户行、账号、分类等。只读",
             _p({"customer": {"type": "string"}}, ["customer"]),
             _get_customer_info, True),
    ToolSpec("get_customer_finance",
             "查一个客户的钱：合同总额、已开票、已回款、还欠多少，以及逐笔回款、发票、回款计划。"
             "数据来自综合管理系统 CRM，只读。需要账号有看价权限",
             _p({"customer": {"type": "string"}, "limit": {"type": "integer"}}, ["customer"]),
             _get_customer_finance, True),
    ToolSpec("get_receivables",
             "全厂应收概览：按客户列出合同总额、已回款、欠款，欠得多的排前面。"
             "用户问「谁还欠钱」「应收情况」时用它。只读，需要看价权限",
             _p({"limit": {"type": "integer"}}),
             _get_receivables, True),
    ToolSpec("update_customer_info",
             "录入或修改客户资料（联系人 contact、联系电话 phone、手机 mobile、地址 address、"
             "税号 tax_no、开户行 bank、银行账号 bank_account、简称 short_name、备注 note 等）。"
             "客户不存在就新建档案；只增改不删。写操作，需用户确认",
             _p({"customer": {"type": "string"},
                 "fields": {"type": "object", "additionalProperties": {"type": "string"}}},
                ["customer", "fields"]),
             _update_customer_info, False),
    ToolSpec("sync_crm",
             "从综合管理系统（若依 CRM）同步客户、ERP 的 JX 订单与图纸链接、跟进记录到本库。"
             "只读对方的表、写本库的镜像，不删任何东西。写操作，需用户确认",
             _p({}), _sync_crm, False),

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
             "切换到某个界面。侧栏上的：首页、资源、明言AI、整理、核对、知识库、客户、会话记录、设置；"
             "报价和交付收在资源里，话术库、归一词典、AI 规矩收在知识库里，关于收在设置里；"
             "Excel 编辑和表单不在侧栏上，按需打开",
             _p({"page": {"type": "string",
                          "description": "页面 key：home 首页 / orders 资源 / chat 明言AI（就是你所在的对话） /"
                                         " format 整理 / check 核对 / kb 知识库 / settings 设置 /"
                                         " customers 客户（明言大脑服务器上的客户档案，与手机端同一份） /"
                                         " meetings 会话记录（手机上录的拜访录音、转写与复盘） /"
                                         " pricing 报价（在资源里） / deliver 交付（在资源里） /"
                                         " dict 话术库、归一词典、AI 规矩（在知识库里，"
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
    ToolSpec("open_order", "打开资源页并定位到某张单据（关键词命中订单时打开那一单的文件夹，它就成为当前单）",
             _p({"keyword": {"type": "string", "description": "任务单号/合同号/单据号（S 打头）/客户名"}},
                ["keyword"]),
             _ui_only, True, surface="ui", ui_action="open_order"),
    ToolSpec("open_form",
             "在会话里打开一张可填写的表单（目前只有 contract 加工承揽合同）。"
             "表单会按库里的订单与报价预填，带不出来的字段留空并说明原因，用户填完"
             "再确认生成。**开表单不写任何数据**，生成时另有确认闸门",
             _p({"form": {"type": "string", "description": "表单名，如 contract"}}),
             _ui_only, True, surface="ui", ui_action="open_form"),
    # 2026-09-24 并页：词典与话术库那一页收进了知识库，描述跟着改；三个页签名与 tab 的取值一个没动
    #（ui_actions.resolve 认 remarks / normalize / skills 三个，原先这里漏了 skills）
    # 「我的记忆」（2026-10-06，`bll/knowledge/memory.py`）：只记这个人的习惯与说法，库里的事实不记
    ToolSpec("memory_list", "列出这个人记下的「我的记忆」（编号、用在哪、内容）。只读",
             _p({}), _memory_tools.memory_list, True),
    ToolSpec("memory_save",
             "把这个人的一条习惯或说法记进「我的记忆」，以后的对话 / 整理都会带上（换电脑登录同一个账号也在）。"
             "只记习惯与写法（「回答先说结论」「这家客户合同需方写全称」），**不记库里的事实**（订单、金额、单号——"
             "那些一律查库）。用户明说「记住 / 以后都这样」才发起，别自己替他决定记什么。写操作，需用户确认",
             _p({"text": {"type": "string", "description": "要记的那句话，用用户自己的说法"},
                 "scope": {"type": "string", "description": "用在哪：chat 对话 / format 整理 / any 都用；缺省 any"},
                 "layout": {"type": "string", "description": "只对某一种单据（contract / order / statement…）；不填=都适用"},
                 "customer": {"type": "string", "description": "只对某一家客户（写客户名）；不填=不分客户"}},
                ["text"]),
             _memory_tools.memory_save, False),
    ToolSpec("memory_forget", "删掉「我的记忆」里的几条（先用 memory_list 拿编号）。只能删自己的。写操作，需用户确认",
             _p({"ids": {"type": "array", "items": {"type": "integer"}, "description": "要删的记忆编号"}},
                ["ids"]),
             _memory_tools.memory_forget, False),
    ToolSpec("focus_dict",
             "打开知识库里的话术库 / 归一词典 / AI 规矩 / 公司知识并定位"
             "（用户问话术、归一词典、AI 规矩、公司知识页怎么用或想改一条时带他过去）",
             _p({"tab": {"type": "string",
                         "description": "remarks 话术库 / normalize 归一词典 / skills AI 规矩 / pages 公司知识 / memory 我的记忆"},
                 "keyword": {"type": "string", "description": "定位关键词，可空"}}),
             _ui_only, True, surface="ui", ui_action="focus_dict"),
)}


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
    "db_stats", "db_status", "get_order", "order_files", "recent_files", "read_file",
    "get_contract", "query_task_sheets", "get_task_sheet", "search_material_lines",
    "get_check_report", "kb_search", "search_reference", "open_page", "open_tools",
)

#: key → (中文名, 能干什么（一句话，给模型挑组用）, 组里的工具)
TOOL_GROUPS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "check": ("核对",
              "重新跑核对、拿几份文件互相核对、把界面带到核对出的问题上",
              ("check_files", "run_check", "show_check_errors")),
    "files": ("文件转换与表格",
              "转格式（转 Excel / PDF / Word / 文字 / 图片，套合同订单对账单版式）、按工作表读改 Excel、读图纸文字与图号",
              ("convert_file", "excel_read", "excel_set_cells", "read_drawing_text", "link_drawing_no")),
    "orders": ("订单与出单",
               "新建订单、填单据号、把文件挂到某一单、改订单字段、看能不能出单、打开某一单或合同表单、导出任务单与料单、记一条客户沟通",
               ("create_order", "set_doc_no", "assign_to_order", "update_order_field",
                "order_export_readiness", "open_order", "open_form",
                "export_task_sheets_csv", "export_material_list", "add_chat_note")),
    "customers": ("客户与账款",
                  "本机客户资料（联系人、电话、地址、税号）的查改、客户回款与应收、同步 CRM",
                  ("get_customer_info", "update_customer_info", "get_customer_finance",
                   "get_receivables", "sync_crm")),
    "remarks": ("备注话术",
                "查备注话术模板、按工序排一段规范备注、把新话术记进话术库",
                ("search_remarks", "compose_remark", "add_remark_template", "confirm_remark_template")),
    "knowledge": ("知识库与规则",
                  "查公司知识页、看 AI 规则全册、提议 / 修改 / 确认规则与知识页、往记录库加条目、打开知识库页签",
                  ("kb_page_search", "kb_add", "kb_update", "kb_confirm", "kb_page_propose",
                   "kb_page_update", "kb_page_hide", "kb_page_confirm", "skill_list", "skill_propose",
                   "skill_confirm", "skill_update", "skill_delete", "focus_dict")),
    "memory": ("我的记忆",
               "看、记、删这个人自己的习惯与说法（以后的对话与整理都会带上）",
               ("memory_list", "memory_save", "memory_forget")),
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


def _open_tools_description() -> str:
    lines = ["打开一组或几组工具。常驻的只有查库、查订单、查文件、读文件、查记录库与国标、开页面这几个；",
             "下面这些组要先打开，下一步才看得到组里的工具与用法（可以一次打开几组）："]
    for key, (zh, what, _names) in TOOL_GROUPS.items():
        lines.append(f"{key}「{zh}」：{what}")
    lines.append("打开之后这个对话接下来几轮都开着。只读，不改任何东西")
    return "\n".join(lines)


def _open_tools_marker(conn, args: dict) -> str:  # noqa: ARG001
    """真正的打开由 chat_service 做（它手上有这一轮的状态）；直接调 handler 只得到一句实话。"""
    return "打开工具组要由对话服务处理，后台直接调用不会打开任何东西。"


TOOLS["open_tools"] = ToolSpec(
    "open_tools", _open_tools_description(),
    _p({"groups": {"type": "array", "items": {"type": "string", "enum": list(TOOL_GROUPS)},
                   "description": "要打开的组"}}, ["groups"]),
    _open_tools_marker, True)


def tool_schemas(session_mode: str = "normal", groups=None) -> list[dict]:
    """OpenAI tools 数组（给 chat 的 tools 参数）。

    按会话模式过滤：`requires_mode` 不满足的工具**不进表**——这是软闸门
    （模型看不见就不会去调），硬闸门在 chat_service 的 _deny_reason 两处。
    `requires_cap`（2026-09-29 维护权限）同理：这个人没有那一项，工具不给模型看。

    `groups`（2026-10-06 按需分组）：None = 全部工具（老口径，权限类用例照它测）；
    给了就只发常驻的 + 这几组里的。顺序固定（常驻在前、组按 TOOL_GROUPS 的顺序）——
    前缀不变，平台的前缀缓存才命中得上。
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
        if t.requires_cap and not caps.has(t.requires_cap):
            continue
        out.append({"type": "function", "function": {
            "name": t.name, "description": t.description, "parameters": t.parameters}})
    return out
