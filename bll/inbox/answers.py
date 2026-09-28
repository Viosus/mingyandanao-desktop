"""AI 收件箱的人工填写与确认（2026-09-28 用户拍板「能直接填，也能确认」）。

存在现有的 `form_drafts`（`form_key="inbox"`，一单一行，`values_json` = {项的键: 这一格}），
走 `bll/forms.save_draft` / `load_draft`——**不建新表、不用管理员**。一格长这样：

    {"mode": "fill" | "confirm", "value": "…", "by": "账号@机器", "at": "2026-09-28 10:30"}

- fill：人填的答案（没收到 / 有冲突时打电话问到了）。最可信，但与原文对不上时照样判冲突，不盖掉原文。
- confirm：人点了确认的推断值。推断值后来变了（又来了一份文件），确认就不再作数，回到「可推断」。

`save_draft` 是整行覆盖，所以每次改一格都**先读、只合这一格、马上写**——两台机器同时改同一单的
不同格时互相盖掉的窗口压到最小（整行读出来改完再存，会把别人刚存的那一格冲掉）。
每次改动记一笔 `change_log`（动作 `inbox_answer`）。填空题不预填任何猜的值（铁律 3），清空 = 撤回。
"""

from __future__ import annotations

import sqlite3

FORM_KEY = "inbox"
FILL = "fill"
CONFIRM = "confirm"


def load(conn: sqlite3.Connection, order_id: int, *, strict: bool = False) -> dict:
    """这一单的人工答案：{项的键: 一格}。读不出返回 {}——**写之前读（`strict=True`）读不出就抛**：
    当成「没人填过」再整行存回去，会把别人（或自己先前）填的几格一起冲掉，还没有更改记录（2026-09-28 复核）。"""
    from bll.forms import load_draft

    try:
        values, _ = load_draft(conn, FORM_KEY, order_id=int(order_id))
    except Exception:  # noqa: BLE001 - 看的时候读不出就当没人填过；写的时候不行
        if strict:
            raise
        return {}
    return {str(k): v for k, v in (values or {}).items() if isinstance(v, dict)}


def _write(conn: sqlite3.Connection, order_id: int, key: str, cell: dict | None, *,
           label: str, actor: str) -> dict:
    from bll import clock
    from bll.forms import save_draft
    from bll.store import changelog

    current = load(conn, order_id, strict=True)
    old = current.get(key) or {}
    if cell is None:
        current.pop(key, None)
    else:
        cell = dict(cell)
        cell["by"] = actor or changelog.actor_name()
        cell["at"] = clock.now_str()
        current[key] = cell
    save_draft(conn, FORM_KEY, current, order_id=int(order_id), title="AI收件箱")
    changelog.record(conn, action="inbox_answer", entity_kind="order", entity_id=int(order_id),
                     order_id=int(order_id), field=label or key,
                     old=str(old.get("value") or ""), new="" if cell is None else str(cell.get("value") or ""),
                     note={FILL: "人工填写", CONFIRM: "确认推断"}.get((cell or {}).get("mode", ""), "撤回"),
                     actor=actor)
    return current


def fill(conn: sqlite3.Connection, order_id: int, key: str, value: str, *,
         label: str = "", actor: str = "") -> dict:
    """人工填一格。值为空 = 撤回这一格。"""
    text = str(value or "").strip()
    if not text:
        return clear(conn, order_id, key, label=label, actor=actor)
    return _write(conn, order_id, key, {"mode": FILL, "value": text}, label=label, actor=actor)


def confirm(conn: sqlite3.Connection, order_id: int, key: str, shown_value: str, *,
            label: str = "", actor: str = "") -> dict:
    """确认一格推断值（记下确认时看到的那个值，值变了确认就不作数）。"""
    return _write(conn, order_id, key, {"mode": CONFIRM, "value": str(shown_value or "")},
                  label=label, actor=actor)


def clear(conn: sqlite3.Connection, order_id: int, key: str, *, label: str = "", actor: str = "") -> dict:
    """撤回这一格（人工填写或确认都撤）。"""
    return _write(conn, order_id, key, None, label=label, actor=actor)
