"""明言AI 的对话按人分：每个对话记下主人，只给主人看（2026-12-08 起电脑版、网页版同一份）。

由来
----
对话存在公司库的 `chat_sessions` / `chat_turns`，表里没有「谁的」那一列。2026-10-27 网页版第 4 期起网页上
按人分（编号记在网页服务器上这个人自己的目录里），电脑版一直列全部——同一家厂里谁都列得出、点得开
全公司的对话，问过 AI 的录音、待办、报价也跟着漏。2026-12-08 用户：「现在ai会话历史、录音记录、待办事项
没有做到用户之间隔离，需要马上做」；问老对话怎么办，拍板「老会话全删了吧，所有的都重新开始记」。

怎么记（零 DDL）
---------------
给 `chat_sessions` 加一列要先求管理员 ALTER（`erpf_app` 没有 ALTER 权，往 `_ADDED_COLUMNS` 加列会让所有客户端在
补列之前连不上库——2026-09-08 那条），所以主人记在本来就有的 `form_drafts` 里，**一个对话一行**：
`form_key = "chat-owner:<对话编号>"`、`order_id` 空着、`title` = 主人账号（没登录是空串）、`values_json` 记一份同样的。
`order_id` 恒空：按订单清草稿的那几处（删订单、外协页签…）都按 `order_id` 认，碰不到这几行。
建对话与记主人同一个事务（`claim` 不提交），删对话连这一行一起删（`forget` 不提交）。

口径
----
- **谁是「我」**（`who()`）：单机模式（没开账号系统，一台机器一个人）= **不筛**；没登录 = 空串；登录了 = 登录账号。
  网页版绑了请求上下文时 `current_identity()` 交的就是那个人，所以两端同一套：同一个人在电脑上建的对话网页上
  也看得见，反过来也一样。
- **没记主人的对话谁都看不见**：升级之前的老对话、还没升级的电脑建的对话。库里那几行不归这里删，
  由 `tools/purge_unowned_chats.py` 删（用户拍板「全删、重新开始记」）。
- 判不出「我」是谁（账号模块自己出错）= 按没登录算（空串），不放行。
- 读主人那一句出错照抛（连不上库是调用方的事，同 `db.connect()`）；`allows` 自己开的连接自己关。

这里不碰 Qt、不碰网络。改口径时 `tests/test_chat_owner.py` 一起改。
"""

from __future__ import annotations

import json
from typing import Iterable, Optional

#: 记主人那一行的 form_key 前缀（后面接对话编号）。**不许带下划线**：MySQL 的 LIKE 把它当通配
FORM_PREFIX = "chat-owner:"
#: 一次 IN 最多几个编号（Win7 那套 SQLite 上限 999）
_CHUNK = 900


def who() -> tuple[bool, str]:
    """(要不要按人筛, 我是谁)。单机模式回 (False, "")；没登录回 (True, "")；登录了回 (True, 账号)。"""
    try:
        from bll.auth.service import current_identity

        ident = current_identity()
    except Exception:  # noqa: BLE001 - 判不出是谁：按没登录算，不放行
        return True, ""
    if getattr(ident, "via", "") == "standalone":
        return False, ""
    if not getattr(ident, "authenticated", False):
        return True, ""
    return True, str(getattr(ident, "username", "") or "").strip()


def scope_key() -> str:
    """「现在是谁在看对话」的一个字串，界面拿它判换没换人（单机模式是 `*`）。"""
    filtered, owner = who()
    return "*" if not filtered else "u:" + owner


def _key(session_id) -> str:
    return f"{FORM_PREFIX}{int(session_id)}"


def _sid_of(form_key) -> Optional[int]:
    text = str(form_key or "")
    if not text.startswith(FORM_PREFIX):
        return None
    try:
        return int(text[len(FORM_PREFIX):])
    except ValueError:
        return None


def owned_ids(conn, owner: str) -> set[int]:
    """这个账号名下的对话编号（只看主人那一行，不管对话本身还在不在）。"""
    rows = conn.execute("SELECT form_key FROM form_drafts WHERE title = ? AND form_key LIKE ?",
                        (str(owner or ""), FORM_PREFIX + "%")).fetchall()
    out: set[int] = set()
    for r in rows:
        sid = _sid_of(r["form_key"])
        if sid is not None:
            out.add(sid)
    return out


def visible_ids(conn) -> Optional[set[int]]:
    """我看得见的对话编号；单机模式回 None（= 不筛）。"""
    filtered, owner = who()
    if not filtered:
        return None
    return owned_ids(conn, owner)


def owner_of(conn, session_id) -> Optional[str]:
    """这个对话的主人账号；没记主人回 None。"""
    try:
        key = _key(session_id)
    except (TypeError, ValueError):
        return None
    row = conn.execute("SELECT title FROM form_drafts WHERE form_key = ? AND order_id IS NULL",
                       (key,)).fetchone()
    return None if row is None else str(row["title"] or "")


def allows(session_id, conn=None) -> bool:
    """这个对话是不是我的（单机模式恒真）。没给连接就自己开一条、用完关掉。"""
    filtered, owner = who()
    if not filtered:
        return True
    try:
        int(session_id)
    except (TypeError, ValueError):
        return False
    if conn is not None:
        return owner_of(conn, session_id) == owner
    from bll.store import db

    own = db.connect()
    try:
        return owner_of(own, session_id) == owner
    finally:
        own.close()


def claim(conn, session_id, owner: Optional[str] = None) -> None:
    """记下「这个对话是 owner 的」（缺省是我）。**不提交**——调用方与建对话那一句一起提交。

    同一个编号已经有一行（库里删过对话又把编号发了出来，SQLite 的 AUTOINCREMENT 与 MySQL 8 不会，老 MySQL 重启会）
    就先删掉再记，不许让上一个主人留着。"""
    if owner is None:
        owner = who()[1]
    key = _key(session_id)
    conn.execute("DELETE FROM form_drafts WHERE form_key = ? AND order_id IS NULL", (key,))
    conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json) VALUES(?, NULL, ?, ?)",
                 (key, str(owner or ""), json.dumps({"owner": str(owner or "")}, ensure_ascii=False)))


def forget(conn, session_id) -> None:
    """删对话时把主人那一行一起删。**不提交**（调用方的事务里）。"""
    try:
        key = _key(session_id)
    except (TypeError, ValueError):
        return
    conn.execute("DELETE FROM form_drafts WHERE form_key = ? AND order_id IS NULL", (key,))


def filter_ids(conn, ids: Iterable) -> list[int]:
    """一串对话编号里我看得见的那几个（顺序照原样；单机模式原样交回）。"""
    clean: list[int] = []
    for v in ids:
        if isinstance(v, bool):
            continue
        try:
            clean.append(int(v))
        except (TypeError, ValueError):
            continue
    mine = visible_ids(conn)
    if mine is None:
        return clean
    return [i for i in clean if i in mine]


def my_sessions(conn, columns: str = "id, title, mode, updated_at") -> list[dict]:
    """我看得见的对话（新的在前）。单机模式列全部。"""
    order = " ORDER BY updated_at DESC, id DESC"
    mine = visible_ids(conn)
    if mine is None:
        return [dict(r) for r in conn.execute(f"SELECT {columns} FROM chat_sessions{order}").fetchall()]
    if not mine:
        return []
    ids = sorted(mine)
    out: list[dict] = []
    for start in range(0, len(ids), _CHUNK):
        part = ids[start:start + _CHUNK]
        marks = ",".join("?" * len(part))
        out.extend(dict(r) for r in conn.execute(
            f"SELECT {columns} FROM chat_sessions WHERE id IN ({marks})", tuple(part)).fetchall())
    out.sort(key=lambda r: (str(r.get("updated_at") or ""), int(r.get("id") or 0)), reverse=True)
    return out
