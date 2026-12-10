# -*- coding: utf-8 -*-
"""测试造规则用的帮手（2026-10-09 规则中心）：直接往 `rules` / `rule_versions` 里写一条，绕过写入口的闸门——
原先各份测试直接往 `knowledge_pages` 里 INSERT 规则行，规则搬进规则中心之后改写这里。

不是测试文件（文件名不以 test_ 开头），各份测试 `from tests.rules_fixtures import insert_rule` 用。
"""

from __future__ import annotations

from bll.rules.model import enforce_of, fingerprint, status_of


def insert_rule(conn, body: str, *, status: str = "confirmed", feature: str = "inbox", owner: str = "",
                title: str = "收件规则", slug: str | None = None, updated_at: str = "2026-10-04 09:00:00",
                layout: str = "any", stage: str = "global", priority: int = 2, who: str = "",
                source_ref: str = "", doc_kind: str = "", enforce: str = "", type_code: str = "",
                params_json: str = "{}", source_text: str = "") -> int:
    """写一条规则，回它的编号（= 身份编号，`rule:N` 的 N）。

    `status`：confirmed = 有一版在生效；pending = 只有等审的那一版；hidden = 关掉了（生效过的那一版留着）。"""
    slug = slug or f"inbox-{title}"
    closed = status == "hidden"
    cur = conn.execute(
        "INSERT INTO rules(slug, owner, closed, status, created_by, created_at, updated_at) VALUES(?,?,?,?,?,?,?)",
        (slug, owner, 1 if closed else 0, "pending", who, updated_at, updated_at))
    rid = int(cur.lastrowid)
    cur = conn.execute(
        "INSERT INTO rule_versions(rule_id, version_no, enforce, type_code, params_json, title, body, feature, layout,"
        " stage, doc_kind, priority, source_text, source_ref, fingerprint, decision, decided_by, decided_at,"
        " created_by, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (rid, 1, enforce or enforce_of(feature), type_code, params_json, title, body, feature, layout, stage,
         doc_kind, int(priority), source_text, source_ref, fingerprint(title, body),
         "" if status == "pending" else "confirmed", who if status != "pending" else "",
         updated_at if status != "pending" else "", who, updated_at))
    vid = int(cur.lastrowid)
    if status == "pending":
        conn.execute("UPDATE rules SET pending_version_id = ? WHERE id = ?", (vid, rid))
    else:
        conn.execute("UPDATE rules SET live_version_id = ? WHERE id = ?", (vid, rid))
    conn.execute("UPDATE rules SET status = ? WHERE id = ?",
                 (status_of(closed=closed, live=status != "pending", pending=status == "pending", shipped=False), rid))
    conn.commit()
    return rid


def rule_rows(conn) -> list[tuple]:
    """规则中心里每一条的 (编号, slug, 归属, 状态, 生效那一版的标题, 等审那一版的标题)，按编号排（断言用）。"""
    rows = conn.execute(
        "SELECT r.id, r.slug, r.owner, r.status, lv.title AS live_title, pv.title AS pending_title FROM rules r"
        " LEFT JOIN rule_versions lv ON lv.id = r.live_version_id"
        " LEFT JOIN rule_versions pv ON pv.id = r.pending_version_id ORDER BY r.id").fetchall()
    return [(int(r["id"]), r["slug"], r["owner"], r["status"], r["live_title"], r["pending_title"]) for r in rows]


def set_rule_status(conn, rid: int, status: str) -> None:
    """改一条的状态（测试里模拟确认 / 关掉）：confirmed = 等审的那一版换上去（没有等审的就照旧生效、打开）；
    hidden = 关掉；pending = 生效的那一版退成等审的（只给测试造数据用，写入口没有这一步）。"""
    row = conn.execute("SELECT pending_version_id FROM rules WHERE id = ?", (rid,)).fetchone()
    pending = row["pending_version_id"]
    if status == "confirmed":
        if pending is not None:
            conn.execute("UPDATE rule_versions SET decision = 'confirmed' WHERE id = ?", (pending,))
            conn.execute("UPDATE rules SET live_version_id = ?, pending_version_id = NULL, closed = 0,"
                         " status = 'confirmed' WHERE id = ?", (pending, rid))
        else:
            conn.execute("UPDATE rules SET closed = 0, status = 'confirmed' WHERE id = ?", (rid,))
    elif status == "hidden":
        conn.execute("UPDATE rules SET closed = 1, status = 'hidden' WHERE id = ?", (rid,))
    elif status == "pending":
        conn.execute("UPDATE rules SET pending_version_id = COALESCE(pending_version_id, live_version_id),"
                     " live_version_id = NULL, closed = 0, status = 'pending' WHERE id = ?", (rid,))
    conn.commit()


def set_rule_body(conn, rid: int, body: str, updated_at: str = "") -> None:
    """改一条眼前那一版的正文（测试里模拟改过一条；生效的那一版优先，没有就改等审的那一版）。"""
    row = conn.execute("SELECT live_version_id, pending_version_id FROM rules WHERE id = ?", (rid,)).fetchone()
    vid = row["live_version_id"] if row["live_version_id"] is not None else row["pending_version_id"]
    title = conn.execute("SELECT title FROM rule_versions WHERE id = ?", (vid,)).fetchone()["title"]
    conn.execute("UPDATE rule_versions SET body = ?, fingerprint = ? WHERE id = ?",
                 (body, fingerprint(title, body), vid))
    if updated_at:
        conn.execute("UPDATE rules SET updated_at = ? WHERE id = ?", (updated_at, rid))
    conn.commit()


def delete_rules_titled(conn, title: str) -> None:
    """删掉标题是这个的规则（测试里模拟删了一条）。"""
    conn.execute("DELETE FROM rules WHERE id IN (SELECT rule_id FROM rule_versions WHERE title = ?)", (title,))
    conn.commit()
