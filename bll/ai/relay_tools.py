"""明言AI「ERP 中转库」那一组工具：看表和列、自己写 SELECT 查、把查到的出成一张 xlsx（2026-12-17）。

由来：用户 2026-12-17「需要能用明言AI读取并调用任何这个库里的信息。」——所以做成通用的，不替模型决定查什么。三个工具
（登记在 `bll/ai/tools.py` 的 `relay` 组）：
- `relay_tables`（只读）：不给参数列所有表；给 `tables` 列这几张表的列（名、类型、注释）；
- `relay_query`（只读）：一条 PostgreSQL 的 SELECT / WITH，交回列名、行、行数、有没有截断；
- `relay_export`（只产一份文件，不弹卡）：同一种查询出成 xlsx 放进对话，不登记进库。

口径
----
- 连与查全在 `bll/erp_relay.py`（只读事务、语句时限、说人话的错），这里只清参数、过闸、把格子转成字、交回 JSON。
- **三个工具一进来先过两道闸**，不过就一句话交回、一个请求都不发给中转库：没有看价权限（中转库里什么都有，含单价金额，
  没法逐列拦）；账号上有少给的订单（含外协人员，中转库里是全厂的单）。没配中转库也一句话说。
- `needs_db=False`（不碰公司库）；`needs_data="relay"`；组归 `features.GROUP_FEATURES["relay"]`（用不了 ERP 那一项的岗位不给）。
- 工具面没有 path 参数。
"""

from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation

#: relay_query 一次最多给模型几行（缺省 / 上限）
DEFAULT_ROWS = 200
MAX_ROWS = 1000
#: 单格最多几个字；整份 JSON 最多约几个字
CELL_CHARS = 300
JSON_CHARS = 60000
#: relay_export 最多几行
EXPORT_ROWS = 100000
#: relay_tables 一次最多列几张表的列
MAX_TABLES_DETAIL = 30

SAID_PRICE = "没有看价权限，读不了 ERP 中转库。"
SAID_RESTRICTED = "这个账号只看得见一部分订单，读不了 ERP 中转库。"
SAID_NOT_CONFIGURED = "这家厂没有配 ERP 中转库。"

_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


def _gate() -> str:
    """没过闸时那一句话；过了交回空串。"""
    from bll import erp_relay
    from bll.ai.tools import price_allowed
    from bll.auth import limits

    if price_allowed():
        return SAID_PRICE
    if limits.restricted():
        return SAID_RESTRICTED
    if not erp_relay.configured():
        return SAID_NOT_CONFIGURED
    return ""


def _failed(exc) -> str:
    return f"ERP 中转库没读成：{_s(getattr(exc, 'said', '')) or '原因不明'}"


def _beijing(value):
    """带时区的时间转北京时间的没时区时间（铁律：时间一律北京时间）。"""
    from datetime import timedelta, timezone

    if getattr(value, "tzinfo", None) is not None:
        return value.astimezone(timezone(timedelta(hours=8))).replace(tzinfo=None)
    return value


def _decimal_text(value: Decimal) -> str:
    from bll.numfmt import fmt_num

    text = fmt_num(value)
    try:
        if Decimal(text) == value:
            return text
    except (InvalidOperation, ValueError):
        pass
    return format(value, "f") if value.is_finite() else str(value)


def _cell_text(value) -> str:
    """一格 → 给模型看的字（None 写空；数不丢精度；单格超长截断）。"""
    import datetime as dt

    from bll.numfmt import fmt_num

    if value is None:
        return ""
    if isinstance(value, bool):
        text = "true" if value else "false"
    elif isinstance(value, Decimal):
        text = _decimal_text(value)
    elif isinstance(value, float):
        text = fmt_num(value) or str(value)
    elif isinstance(value, int):
        text = str(value)
    elif isinstance(value, dt.datetime):
        text = _beijing(value).strftime("%Y-%m-%d %H:%M:%S")
    elif isinstance(value, dt.date):
        text = value.strftime("%Y-%m-%d")
    elif isinstance(value, (bytes, bytearray, memoryview)):
        text = f"二进制 {len(bytes(value))} 字节"
    else:
        text = str(value)
    return text if len(text) <= CELL_CHARS else text[:CELL_CHARS] + "（后面略）"


def _sheet_value(value):
    """一格 → 写进 xlsx 的值（数照数、日期照日期）；写不进的转成字。"""
    import datetime as dt

    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, Decimal):
        return float(value) if value.is_finite() else str(value)
    if isinstance(value, dt.datetime):
        return _beijing(value)
    if isinstance(value, (dt.date, dt.time)) and not isinstance(value, dt.datetime):
        return value if isinstance(value, dt.date) else value.replace(tzinfo=None)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"二进制 {len(bytes(value))} 字节"
    return _ILLEGAL.sub("", str(value))[:32000]


def _pos_int(value, default: int, top: int) -> int:
    try:
        return max(1, min(top, int(value)))
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- 看表和列

def relay_tables(conn, args: dict, ctx=None) -> str:  # noqa: ARG001 - needs_db=False，conn 是 None
    """列表，或列几张表的列（见文件头）。"""
    from bll import erp_relay

    why = _gate()
    if why:
        return why
    raw = args.get("tables") if isinstance(args, dict) else None
    names = [_s(n) for n in (raw if isinstance(raw, (list, tuple)) else [raw]) if isinstance(n, str) and _s(n)]
    try:
        if not names:
            rows = erp_relay.tables()
            out = {"表数": len(rows),
                   "表": [{"schema": t["schema"], "表名": t["name"], "类型": t["kind"],
                           "估计行数": t["rows_est"] if t["rows_est"] is not None else "未统计",
                           "大小": _size(t["size_bytes"]), "列数": t["columns"], "注释": t["comment"]} for t in rows]}
            return json.dumps(out, ensure_ascii=False)
        cols = erp_relay.columns(names[:MAX_TABLES_DETAIL])
    except erp_relay.RelayError as exc:
        return _failed(exc)
    found: dict = {}
    for c in cols:
        found.setdefault((c["schema"], c["table"]), []).append(
            {"列名": c["name"], "类型": c["type"], "注释": c["comment"]})
    out = {"表": [{"schema": s, "表名": t, "列": lst} for (s, t), lst in found.items()]}
    given = {n.replace('"', "").split(".")[-1].lower() for n in names}
    missing = sorted(n for n in given if n not in {t.lower() for (_s_, t) in found})
    if missing:
        out["没找到的表"] = missing
    if len(names) > MAX_TABLES_DETAIL:
        out["说明"] = f"一次最多看 {MAX_TABLES_DETAIL} 张表的列，后面 {len(names) - MAX_TABLES_DETAIL} 张没看。"
    return json.dumps(out, ensure_ascii=False)


def _size(n: int) -> str:
    if n >= 1 << 30:
        return f"{n / (1 << 30):.1f} GB"
    if n >= 1 << 20:
        return f"{n / (1 << 20):.1f} MB"
    return f"{max(1, n // 1024) if n else 0} KB"


# ---------------------------------------------------------------- 查

def relay_query(conn, args: dict, ctx=None) -> str:  # noqa: ARG001
    """跑一条 SELECT（见文件头）。"""
    from bll import erp_relay

    why = _gate()
    if why:
        return why
    sql = _s(args.get("sql")) if isinstance(args, dict) and isinstance(args.get("sql"), str) else ""
    if not sql:
        return "没给查询语句，没有查。"
    limit = _pos_int(args.get("max_rows"), DEFAULT_ROWS, MAX_ROWS) if args.get("max_rows") not in (None, "") \
        else DEFAULT_ROWS
    try:
        names, rows, cut = erp_relay.run_select(sql, limit)
    except erp_relay.RelayError as exc:
        return _failed(exc)
    shown, used = [], len(json.dumps(names, ensure_ascii=False)) + 200
    for r in rows:
        one = [_cell_text(v) for v in r]
        used += len(json.dumps(one, ensure_ascii=False)) + 2
        if used > JSON_CHARS and shown:
            cut = True
            break
        shown.append(one)
    out = {"columns": names, "rows": shown, "row_count": len(shown), "truncated": cut}
    if cut:
        out["说明"] = f"结果被截断，只给了前 {len(shown)} 行；要合计、计数、分组请在 SQL 里做，或加条件缩小范围。"
    return json.dumps(out, ensure_ascii=False)


# ---------------------------------------------------------------- 出表

def relay_export(conn, args: dict, ctx=None) -> str:  # noqa: ARG001
    """把查询出成一张 xlsx 放进对话（见文件头）。一行都没有时照实说、不出文件。"""
    from pathlib import Path

    from bll import clock, erp_relay, errtext
    from bll.exports import export_root, fresh_path

    why = _gate()
    if why:
        return why
    sql = _s(args.get("sql")) if isinstance(args, dict) and isinstance(args.get("sql"), str) else ""
    if not sql:
        return "没给查询语句，没有出表。"
    title = _s(args.get("title")) if isinstance(args.get("title"), str) else ""
    try:
        names, rows, cut = erp_relay.run_select(sql, EXPORT_ROWS, erp_relay.export_timeout_s())
    except erp_relay.RelayError as exc:
        return _failed(exc)
    if not rows:
        return "查询没有查到一行，没有出表。"
    who = re.sub(r'[\\/:*?"<>|\s]+', "", title)[:40] or "中转库查询"
    try:
        path = fresh_path(export_root() / f"{clock.now().strftime('%y%m%d')}{who}.xlsx")
        _write_xlsx(path, names, rows)
    except OSError as exc:
        return f"表没有出：{errtext.said(exc)}"
    outputs = getattr(ctx, "outputs", None)
    if outputs is not None:
        outputs.append({"file_id": None, "name": Path(path).name, "path": str(path), "note": "中转库导出"})
    said = f"{len(rows)} 行出成了「{Path(path).name}」放进了对话。"
    if cut:
        said += f"查到的行数超过 {EXPORT_ROWS} 行，只出了前 {EXPORT_ROWS} 行。"
    return said


def _write_xlsx(path, names, rows) -> None:
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell

    wb = Workbook(write_only=True)
    ws = wb.create_sheet("查询结果")
    ws.freeze_panes = "A2"
    ws.append([_ILLEGAL.sub("", str(n)) for n in names])
    for r in rows:
        cells = []
        for v in r:
            v = _sheet_value(v)
            if isinstance(v, str) and v.startswith("="):
                c = WriteOnlyCell(ws, value=v)
                c.data_type = "s"          # 不让写进格子的字被当成公式
                v = c
            cells.append(v)
        ws.append(cells)
    wb.save(str(path))


def brief_relay_export(conn, args: dict, ctx=None):  # noqa: ARG001
    """「把中转库里查到的出成一张表」那一句（工具条上摆的，`ToolSpec.brief`）。"""
    from bll.ai.tool_brief import Brief, Row

    args = args if isinstance(args, dict) else {}
    sql = _s(args.get("sql")) if isinstance(args.get("sql"), str) else ""
    title = _s(args.get("title")) if isinstance(args.get("title"), str) else ""
    shown = sql[:200]
    return Brief("把中转库里查到的出成一张表。",
                 rows=(Row("查询语句", shown, sql if len(sql) > 200 else ""), Row("文件名", title)), unit="份")


__all__ = ["relay_tables", "relay_query", "relay_export", "brief_relay_export"]
