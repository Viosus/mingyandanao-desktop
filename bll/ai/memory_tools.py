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
        return ("这句话里有金额或一长串数字，像是库里的事实——事实一律查库，不记成记忆。"
                "只记这个人的习惯与说法（「回答先说结论」「这家客户合同需方写全称」）。")
    scope = str(args.get("scope") or "any").strip()
    ok, said = memory.save(conn, body=text, feature=scope if scope in memory.FEATURES else "any",
                           layout=str(args.get("layout") or "any").strip() or "any",
                           customer=str(args.get("customer") or "").strip(), source_ref="chat")
    return said


def memory_forget(conn: sqlite3.Connection, args: dict) -> str:
    from bll.knowledge import memory

    ids = args.get("ids")
    if not isinstance(ids, list):
        ids = [ids] if ids is not None else []
    return memory.forget(conn, ids)
