"""归一词典（`normalize_dict`）的写入口，只此一处（2026-09-29）。

由来：用户 2026-09-29「话术库和归一词典其实就是 ai 规则」，维护要有权限、权限能分发。在此之前归一词典
**没有 bll 写层**——词典页的「添加」「删除选中」各写一条 SQL，新增一律直接生效。收到这里之后：

- **新增**（`add`）：有「维护 AI 规则」直接生效（`confirmed`）；没有就存成待确认（`pending`，= 提议）——
  `bll/check/semantics.Vocabulary.from_db` 本来就只读非待确认的，提议不会影响核对；
- **删**（`delete`）：要「维护 AI 规则」；
- **确认**（`confirm`）：待确认 → 生效，要「审核确认」。
判据在 `bll/auth/caps.py`。
"""

from __future__ import annotations

from bll.auth import caps

CONFIRMED = "confirmed"
PENDING = "pending"
STATUS_ZH = {CONFIRMED: "生效", PENDING: "待确认"}


def add(conn, dict_type: str, variant: str, standard: str) -> tuple[bool, str]:
    """新增一条映射。返回 (存了没有, 一句话)。"""
    dict_type = str(dict_type or "").strip()
    variant, standard = str(variant or "").strip(), str(standard or "").strip()
    if not dict_type or not variant or not standard:
        return False, "类型、原词与标准词都要填。"
    status = CONFIRMED if caps.has(caps.RULES_EDIT) else PENDING
    conn.execute(
        "INSERT INTO normalize_dict(dict_type, variant, standard, status) VALUES(?,?,?,?)",
        (dict_type, variant, standard, status))
    conn.commit()
    if status == PENDING:
        return True, f"已记下「{variant}」（待确认：没有「维护 AI 规则」权限）。"
    return True, f"已添加：「{variant}」统一写成「{standard}」。"


def delete(conn, ids: list[int]) -> str:
    if not ids:
        return "没有选中任何词条。"
    ok, why = caps.check(caps.RULES_EDIT)
    if not ok:
        return f"{why}，没有删。"
    conn.executemany("DELETE FROM normalize_dict WHERE id=?", [(int(i),) for i in ids])
    conn.commit()
    return f"已删除 {len(ids)} 条。"


def confirm(conn, ids: list[int]) -> str:
    if not ids:
        return "没有选中任何词条。"
    ok, why = caps.check(caps.KB_REVIEW)
    if not ok:
        return f"{why}，没有确认。"
    conn.executemany("UPDATE normalize_dict SET status='confirmed' WHERE id=? AND status='pending'",
                     [(int(i),) for i in ids])
    conn.commit()
    return f"已确认 {len(ids)} 条。"


def list_entries(conn) -> list[dict]:
    """归一词典全表（按类型、编号排）：知识库那一页与网页版同一条查询（2026-10-26 从知识库页挪来）。"""
    rows = conn.execute(
        "SELECT id, dict_type, variant, standard, status FROM normalize_dict ORDER BY dict_type, id").fetchall()
    return [dict(r) for r in rows]
