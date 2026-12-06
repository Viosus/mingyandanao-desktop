"""对话里的「我的记忆」三个工具（2026-10-06，计划 wobbly-popping-storm 第 3 段）。

用户拍板「人勾选，AI 可提议」：`memory_save` / `memory_forget` 是**写操作**，走确认卡片、原文回显，
人点了才存 / 才删（铁律 2）；`memory_list` 只读。记的只有**偏好**（这个人的习惯与说法），
库里的事实（订单、文件、金额）不许记——那会变成「凭记忆答」，违背提示词铁律一。
存取与隔离都在 `bll/knowledge/memory.py`。
"""

from __future__ import annotations

import json
import re
import sqlite3

from bll.ai.tool_brief import SHOWN_IN_SAID, Brief, Row, int_list, listed

#: 记忆里不许有的东西：像金额、像单号的一串数字（铁律 1：库里的事实只从查询来，记下来就成了「凭记忆答」）
_FACTISH = re.compile(r"\d{5,}|\d+(?:\.\d+)?\s*(?:元|万|㎡|平方)")


def memory_list(conn: sqlite3.Connection, args: dict) -> str:  # noqa: ARG001
    from bll.knowledge import memory

    pages, why = memory.load_mine(conn)
    if why and not pages:
        return why
    if not pages:
        return "这个人还没有记下任何记忆。"
    rows = []
    for p in pages:
        # 码翻成中文再交给模型：它会照原样转述给人（2026-10-07 放行审）
        rows.append({"id": p.db_id, "用在": memory.FEATURE_ZH.get(p.feature, "都用"),
                     "版式": memory.layout_label(p.layout), "客户": p.customer or "",
                     "内容": memory.shown_text(p)})
    return json.dumps({"共": len(rows), "记忆": rows}, ensure_ascii=False)


def memory_save(conn: sqlite3.Connection, args: dict) -> str:
    from bll.knowledge import memory

    text = str(args.get("text") or "").strip()
    if not text:
        return "要记的话是空的，没记。"
    if _FACTISH.search(text):
        # 结果印在确认卡上：只说没记与原因（2026-10-15 删了后面那句「只记这个人的习惯与说法（…）」——那是教法，
        # 工具描述里写着给模型看）
        return "这句话里有金额或一长串数字，像是库里的事实——事实一律查库，不记成记忆。"
    scope = str(args.get("scope") or "any").strip()
    ok, said = memory.save(conn, body=text, feature=scope if scope in memory.FEATURES else "any",
                           layout=str(args.get("layout") or "any").strip() or "any",
                           customer=str(args.get("customer") or "").strip(), source_ref="chat")
    return said


#: 那一句里一条记忆最多摆几个字（全文在下面那一行里）
_SAID_TEXT_MAX = 60


def _cut(text) -> str:
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= _SAID_TEXT_MAX else flat[:_SAID_TEXT_MAX] + "…"


def brief_memory_save(conn: sqlite3.Connection, args: dict, ctx=None) -> Brief:
    """工具条上那一句（`ToolSpec.brief`）：要记的是哪一句、用在哪、只对哪种单据 / 哪家客户。不读库。
    范围照 handler 的认法：认不得的当都用。"""
    from bll.ai import arg_labels
    from bll.knowledge import memory

    text = str(args.get("text") or "").strip()
    scope = str(args.get("scope") or "any").strip()
    scope = scope if scope in memory.FEATURES else "any"
    where = "对话和整理都用" if scope == "any" else f"用在{memory.FEATURE_ZH.get(scope, scope)}"
    layout = memory.layout_label(str(args.get("layout") or "").strip())
    customer = str(args.get("customer") or "").strip()
    said = "记进用户记忆：" + (f"「{_cut(text)}」" if text else "（没给要记什么）") + f"，{where}"
    if layout:
        said += f"，只对{layout}"
    if customer:
        said += f"，只对客户「{customer}」"
    rows = (Row(arg_labels.label("memory_save", "text"), text), Row(arg_labels.label("memory_save", "scope"), where),
            Row(arg_labels.label("memory_save", "layout"), layout),
            Row(arg_labels.label("memory_save", "customer"), customer))
    return Brief(said + "。", rows=rows)


def memory_forget(conn: sqlite3.Connection, args: dict) -> str:
    from bll.knowledge import memory

    ids = args.get("ids")
    if not isinstance(ids, list):
        ids = [ids] if ids is not None else []
    return memory.forget(conn, ids)


def brief_memory_forget(conn: sqlite3.Connection, args: dict, ctx=None) -> Brief:
    """确认卡上那一句（`ToolSpec.brief`）：删的是哪几条用户记忆。只认自己的（同 `memory.forget`）；
    别人的、不在的、没登录时一律写没查到，不摆内容。"""
    from bll.knowledge import memory, store

    want = int_list(args.get("ids"))
    if not want:
        return Brief("删掉用户记忆（没给是哪几条）。", unit="条")
    owner = memory.who()
    found: dict[int, str] = {}
    if owner:
        marks = ",".join("?" for _ in want)
        found = {int(r["id"]): str(r["body"] or r["title"] or "") for r in conn.execute(
            f"SELECT id, title, body FROM {store.TABLE} WHERE id IN ({marks}) AND owner = ? AND kind = ?",
            (*want, owner, memory.MEMORY_KIND))}
    names = [f"「{_cut(found[i])}」（编号 {i}）" if i in found else f"记忆（编号 {i}，没查到）" for i in want]
    return Brief(f"删掉 {len(want)} 条用户记忆：{listed(names, '条')}。",
                 lines=tuple(names) if len(names) > SHOWN_IN_SAID else (), unit="条")
