"""「审几个文件」那一页上人填的答案（2026-12-12 用户：「审单查出几份文件说法不一样时，人要能在审单里挑对的那一个」——
AI审单页「审几个文件」那一半同样要能挑、能填；几份还没放进任何文件夹的散件，`bll/inbox/loose.py`）。

存在哪
------
现有的 `form_drafts`（零 DDL）：`form_key = "inbox-loose:<审单键>"`、`order_id` 空着、标题「审几个文件」。审单键按几份文件的内容算
（`loose.audit_key`），同样几份文件恒是同一行——换了编号重新登记、谁打开都是同一份填过的答案（同 `loose_preview` 那一份
「人填的字按审单键存」）。键的前缀不带下划线（MySQL 的 LIKE 当通配）；老客户端只按 `form_key="inbox"` + 订单读，碰不到这几行。

    values_json = {"v": 1, "files": [这几份文件各自的内容键…], "cells": {项的键: 一格}}

一格的样子与订单那一份**一模一样**（`answers._fill_cell`：mode / value / detail / **seen** / by / at）——判法照用
`checklist._resolve_one`，人在这一行上填的那一刻文件上写着的几种值记进 `seen`，那几种从此不和他比冲突；之后放进来的文件上
新出来的说法照旧比（框里加了一份文件，审单键变了，答案抄过去之后新那份的说法不在 `seen` 里，照旧标红）。
这一页只有三种写法：填写（fill）、确认推断（confirm）、撤回（clear）——「不算缺」「还是要问」是这一单的判断，散件没有这一单。

三件事
------
1. **读写**：`load` / `fill` / `fill_many` / `confirm` / `clear`。写一律「先读、只合这几格、马上写」（同 `answers`），
   读不出就抛、不当成「没人填过」整行存回去。散件上的答案**不记更改记录**（没有这一单可挂）；放进文件夹那一刻带进那一单时才记。
2. **框里的文件变了**（`carry_over`）：新的那一组还一格都没有、又和上一组有同一份文件，就把上一组的答案整份抄过去
   （拿掉一份、加一份，人刚挑的那几项不丢）；两组一份都不重合不抄（那是另一批东西）。
3. **放进云文件夹**（`carry_into_order`）：那一单**还没有**的项才带进去（那一单自己已经有人填过的一格不动），
   每一项记一笔 `inbox_answer`，备注「审几个文件时填的」。

纯 bll、零 Qt、零模型；连接由调用方开、调用方关。
"""

from __future__ import annotations

import logging
import sqlite3

_log = logging.getLogger(__name__)

#: 表单草稿里这一份的键前缀（`form_drafts.form_key`，后面接「:<审单键>」）
FORM_PREFIX = "inbox-loose"
#: 那一行的标题
TITLE = "审几个文件"
#: values_json 的版本
VERSION = 1
#: 带进订单那一笔更改记录的备注
CARRIED_NOTE = "审几个文件时填的"
#: 这一页上能写的三种（`answers.FILL` / `answers.CONFIRM`；撤回 = 这一格删掉）
_MODES = ("fill", "confirm")
#: 没有审单键（一份文件都没收下）时那一句（结果，不指路）
NO_KEY_SAID = "这几份文件还没审出结果，不能补答"


def form_key(audit_key: str) -> str:
    """这几份文件的答案存在哪一行。"""
    return f"{FORM_PREFIX}:{str(audit_key or '').strip()}"


def _key(audit_key) -> str:
    return str(audit_key or "").strip()


def _shape(values) -> dict:
    """存着的那一份整理成 {"v", "files", "cells"}；形状不对的当空的（只认是字典的格）。"""
    values = values if isinstance(values, dict) else {}
    cells = values.get("cells")
    files = values.get("files")
    return {"v": VERSION,
            "files": [str(f) for f in files if str(f)] if isinstance(files, list) else [],
            "cells": {str(k): dict(v) for k, v in (cells.items() if isinstance(cells, dict) else ()) if isinstance(v, dict)}}


def _read(conn: sqlite3.Connection, audit_key: str, *, strict: bool = False) -> dict:
    """那一行整份（`_shape` 的样子）。没有就是空的；读不出：看的时候当空的，写之前（`strict`）照抛。"""
    from bll.forms import load_draft

    key = _key(audit_key)
    if not key:
        return _shape({})
    try:
        values, _at = load_draft(conn, form_key(key), order_id=None)
    except Exception:  # noqa: BLE001 - 看的时候读不出就当没人填过；写的时候不行（会把别人填的冲掉）
        if strict:
            raise
        _log.warning("散件审单的人工答案没读出来", exc_info=True)
        return _shape({})
    return _shape(values)


def _save(conn: sqlite3.Connection, audit_key: str, whole: dict) -> None:
    from bll.forms import save_draft

    save_draft(conn, form_key(audit_key), _shape(whole), order_id=None, title=TITLE)


def load(conn: sqlite3.Connection, audit_key: str, *, strict: bool = False) -> dict:
    """这几份文件的人工答案：{项的键: 一格}（形状同 `answers.load`）。读不出：`strict` 照抛，不然当没人填过。"""
    return dict(_read(conn, audit_key, strict=strict)["cells"])


def _write(conn: sqlite3.Connection, audit_key: str, cells: dict, *, actor: str = "", files=()) -> dict:
    """先读、只合这几格（值为 None = 撤回那一格）、马上写；回写完之后的全部格。"""
    from bll import clock
    from bll.store import changelog

    key = _key(audit_key)
    if not key:
        raise ValueError(NO_KEY_SAID)
    whole = _read(conn, key, strict=True)
    current = whole["cells"]
    who = actor or changelog.actor_name()
    at = clock.now_str()
    for k, cell in cells.items():
        if cell is None:
            current.pop(str(k), None)
            continue
        cell = dict(cell)
        cell["by"] = who
        cell["at"] = at
        current[str(k)] = cell
    got = [str(f) for f in files or () if str(f)]
    if got:
        whole["files"] = list(dict.fromkeys(got))
    whole["cells"] = current
    _save(conn, key, whole)
    return dict(current)


def fill(conn: sqlite3.Connection, audit_key: str, key: str, value: str, *, actor: str = "", detail: str = "",
         seen=(), files=()) -> dict:
    """人工填一格（值为空 = 撤回这一格）。`seen`：这一行此刻文件上写着的几种值（`ItemResult.heard`），`files`：这几份的内容键。"""
    from bll.inbox import answers

    cell = answers._fill_cell(value, detail, seen)   # noqa: SLF001 - 一格的样子只此一份
    return _write(conn, audit_key, {str(key): cell}, actor=actor, files=files)


def fill_many(conn: sqlite3.Connection, audit_key: str, picks: dict, *, actor: str = "", seen: dict | None = None,
              files=()) -> dict:
    """一次填几项（「是」那扇小窗）：{项的键: (值, 具体)}，值为空的那一格不动（小窗里空着的就是没填，不是撤回）。"""
    from bll.inbox import answers

    seen = seen or {}
    cells: dict = {}
    for key, pick in (picks or {}).items():
        if isinstance(pick, (tuple, list)):
            value = pick[0] if pick else ""
            detail = pick[1] if len(pick) > 1 else ""
        else:
            value, detail = pick, ""
        cell = answers._fill_cell(value, detail, seen.get(str(key)) or ())   # noqa: SLF001
        if cell is not None:
            cells[str(key)] = cell
    if not cells:
        return load(conn, audit_key)
    return _write(conn, audit_key, cells, actor=actor, files=files)


def confirm(conn: sqlite3.Connection, audit_key: str, key: str, shown_value: str, *, actor: str = "",
            files=()) -> dict:
    """确认一格推断值（记下确认时看到的那个值，值变了确认就不作数，同订单那一份）。"""
    return _write(conn, audit_key, {str(key): {"mode": "confirm", "value": str(shown_value or "")}},
                  actor=actor, files=files)


def clear(conn: sqlite3.Connection, audit_key: str, key: str, *, actor: str = "", files=()) -> dict:
    """撤回这一格。"""
    return _write(conn, audit_key, {str(key): None}, actor=actor, files=files)


# ---------------------------------------------------------------- 框里的文件变了

def carry_over(conn: sqlite3.Connection, old_key: str, new_key: str, files) -> int:
    """框里的文件变了（审单键从 `old_key` 换成 `new_key`，`files` 是新那一组的内容键）：新那一组还一格都没有、
    又和上一组至少有一份同样的文件，就把上一组的答案整份抄过去（`seen` 照抄：新文件上的新说法照旧比冲突）。
    回抄了几格；不抄回 0。写之前读不出就不抄（不拿一份空的盖掉别人填过的）。"""
    old_key, new_key = _key(old_key), _key(new_key)
    if not old_key or not new_key or old_key == new_key:
        return 0
    old = _read(conn, old_key)
    cells = {k: c for k, c in old["cells"].items() if str(c.get("mode") or "") in _MODES}
    if not cells:
        return 0
    files = [str(f) for f in files or () if str(f)]
    if not set(old["files"]) & set(files):
        return 0
    try:
        new = _read(conn, new_key, strict=True)
    except Exception:  # noqa: BLE001 - 读不出就不抄
        _log.warning("散件审单抄人工答案时没读出新那一组", exc_info=True)
        return 0
    if new["cells"]:
        return 0
    _save(conn, new_key, {"v": VERSION, "files": list(dict.fromkeys(files)), "cells": cells})
    return len(cells)


# ---------------------------------------------------------------- 放进云文件夹

def carry_into_order(conn: sqlite3.Connection, audit_key: str, order_id: int, *, actor: str = "") -> int:
    """这几份文件上人填的答案带进那一单：那一单还没有的项才带（已经有人填过的一格不动），每一项记一笔 `inbox_answer`
    （备注「审几个文件时填的」）。回带进去几项。那一单的答案读不出就一项都不带（照抛给调用方，调用方说一句）。"""
    from bll.forms import save_draft
    from bll.inbox import answers
    from bll.store import changelog

    try:
        oid = int(order_id)
    except (TypeError, ValueError):
        return 0
    if oid <= 0:
        return 0
    cells = {k: c for k, c in load(conn, audit_key).items()
             if str(c.get("mode") or "") in _MODES and str(c.get("value") or "").strip()}
    if not cells:
        return 0
    current = answers.load(conn, oid, strict=True)
    add = {k: dict(c) for k, c in cells.items() if k not in current}
    if not add:
        return 0
    current.update(add)
    save_draft(conn, answers.FORM_KEY, current, order_id=oid, title="AI收件箱")
    labels = answers._labels()                       # noqa: SLF001 - 项的键 → 名字只此一份
    for key, cell in add.items():
        changelog.record(conn, action="inbox_answer", entity_kind="order", entity_id=oid, order_id=oid,
                         field=labels.get(key) or key, old="", new=answers.said(cell), note=CARRIED_NOTE, actor=actor)
    return len(add)


__all__ = ["CARRIED_NOTE", "FORM_PREFIX", "NO_KEY_SAID", "TITLE", "VERSION", "carry_into_order", "carry_over",
           "clear", "confirm", "fill", "fill_many", "form_key", "load"]
