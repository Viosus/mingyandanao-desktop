"""记录库（`kb_entries`：罕见情况、常用功能）的写入口，只此一处（2026-09-29）。

由来：用户 2026-09-29「记录库和公司知识应属于知识库，都是需要建表云保存、云维护的，而且用户需要有可以维护的
权限（具体权限需要能分发）」。在此之前记录库**没有 bll 写层**——知识库页的保存 / 删除、对话工具 `kb_add`
各自写一条 SQL，而且写进去立刻生效（`status` 恒为 `active`，没有「待确认」这一档）。权限的闸门要落在一处，
所以把三处写法收到这里，并补上「待确认」：

- **新增**（`add`）：有「维护知识库」直接生效（`active`）；没有就存成待确认（`pending`，= 提议），
  确认之前常用功能、Ctrl+K 搜索、对话检索都看不见它；
- **改 / 删**（`update` / `delete`）：要「维护知识库」，没有就不改不删；
- **确认**（`confirm`）：待确认 → 生效，要「审核确认」。
判据在 `bll/auth/caps.py`，这里只调它。

读的地方跳过待确认的，条件只写一份：`LIVE`（常用功能 `kb_actions.list_actions`、侧栏快捷动作、
`bll/search/quick._kb`、对话 `kb_search`）。知识库页自己列全部，并标出待确认。
"""

from __future__ import annotations

from bll.auth import caps

ACTIVE = "active"
PENDING = "pending"
#: 读的地方拼进 WHERE 的那一截：待确认的不算数（提议还没人看过）
LIVE = "status != 'pending'"
STATUS_ZH = {ACTIVE: "生效", PENDING: "待确认"}


def add(conn, kind: str, title: str, body: str, action_json: str = "", *,
        source_ref: str = "") -> tuple[int | None, str]:
    """新增一条。返回 (编号 | None, 一句话)。有「维护知识库」直接生效，没有存成待确认的提议。"""
    title, body = str(title or "").strip(), str(body or "").strip()
    if not title or not body:
        return None, "标题与正文都要填。"
    status = ACTIVE if caps.has(caps.KB_EDIT) else PENDING
    cur = conn.execute(
        "INSERT INTO kb_entries(kind, title, body, action_json, status, source_ref) VALUES(?,?,?,?,?,?)",
        (kind, title, body, action_json or "", status, source_ref))
    conn.commit()
    new_id = int(cur.lastrowid)
    if status == PENDING:
        return new_id, (f"没有「维护知识库」权限，已作为待确认的提议记下（条目 id={new_id}），"
                        "确认之前不生效。")
    return new_id, f"已记入记录库（条目 id={new_id}）"


def update(conn, entry_id: int, kind: str, title: str, body: str, action_json: str = "") -> tuple[bool, str]:
    """改一条（整条覆盖）。要「维护知识库」。"""
    ok, why = caps.check(caps.KB_EDIT)
    if not ok:
        return False, f"{why}，这一条没有改。"
    title, body = str(title or "").strip(), str(body or "").strip()
    if not title or not body:
        return False, "标题与正文都要填。"
    cur = conn.execute(
        "UPDATE kb_entries SET kind=?, title=?, body=?, action_json=?,"
        " updated_at=datetime('now', '+8 hours') WHERE id=?",
        (kind, title, body, action_json or "", int(entry_id)))
    conn.commit()
    if not cur.rowcount:
        return False, f"没有编号为 {entry_id} 的条目。"
    return True, f"已修改条目 {entry_id}。"


def delete(conn, ids: list[int]) -> str:
    """删几条。要「维护知识库」。"""
    if not ids:
        return "没有选中任何条目。"
    ok, why = caps.check(caps.KB_EDIT)
    if not ok:
        return f"{why}，没有删。"
    conn.executemany("DELETE FROM kb_entries WHERE id=?", [(int(i),) for i in ids])
    conn.commit()
    return f"已删除 {len(ids)} 条记录。"


def confirm(conn, ids: list[int]) -> str:
    """待确认 → 生效。要「审核确认」。"""
    if not ids:
        return "没有选中任何条目。"
    ok, why = caps.check(caps.KB_REVIEW)
    if not ok:
        return f"{why}，没有确认。"
    conn.executemany(
        "UPDATE kb_entries SET status='active', updated_at=datetime('now', '+8 hours')"
        " WHERE id=? AND status='pending'", [(int(i),) for i in ids])
    conn.commit()
    return f"已确认 {len(ids)} 条记录。"
