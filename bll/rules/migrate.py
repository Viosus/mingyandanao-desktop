"""把 AI 规则从 `knowledge_pages` 搬进规则中心（2026-10-09）。

谁来跑：
- **公司库**：管理员在切换那一天用 `tools/db_migrate_to_mysql.py --migrate-rules` 跑（只复制、不删）；
  所有电脑当天升级之后，再用 `--drop-old-rules` 删掉 `knowledge_pages` 里的旧规则行（先备份）。
- **单机库**：新版第一次连库时自动跑一次（`move_sqlite`：复制并删掉旧行，同一个事务）。

怎么搬：
- **同一条规则的几个版本并成一条**：按 `bll/knowledge/versions.same_rule` 的认法（随包那一组 S 与 S-数字、公司库
  那一组 X 与 X-数字）连成几组，一组就是一条规则、组里每一行是它的一版——这是那一套认法最后一次被用到。
- **一条规则的编号沿用旧的**（生效的那一行的编号，没有就用等审的、再没有用关掉的）：收件箱里「这一单不算缺」那一格、
  `change_log` 里收件规则那几笔记的都是旧编号，沿用了就不断。组里其余几行的旧编号记在 `legacy_ids`。
- 一组里**有几行同时在生效**（老客户端两条一起确认过的残局）：留落在基名上的那一行（没有就留编号最小的），
  其余记成被替下的版本，并在审计与报告里点名；**有几行同时在等审**：留最新的一行，其余记成被替下的版本。
- 一组里只有「已关掉」的：这一条记成关掉的（随包规则的关法、个人关掉公司那一条，原样）。
- 原话（`source_text`）旧库里没有，空着。

纯 bll、零 Qt。**会抛**——调用方（管理员工具、`db.connect`）各自说原因。
"""

from __future__ import annotations

from bll import clock
from bll.knowledge.model import RULE_KIND, Page
from bll.rules.model import enforce_of, fingerprint, status_of
from bll.rules.store import EVENTS, RULES, VERSIONS

OLD_TABLE = "knowledge_pages"


def _groups(pages: list[Page], shipped: dict) -> list[list[Page]]:
    """按 `versions.same_rule` 连成几组（并查集）。每组按旧编号排。"""
    from bll.knowledge import versions

    parent = {p.db_id: p.db_id for p in pages}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, a in enumerate(pages):
        for b in pages[i + 1:]:
            if versions.same_rule(a, b, shipped):
                parent[find(a.db_id)] = find(b.db_id)
    out: dict[int, list[Page]] = {}
    for p in pages:
        out.setdefault(find(p.db_id), []).append(p)
    return [sorted(g, key=lambda p: int(p.db_id)) for g in sorted(out.values(), key=lambda g: min(p.db_id for p in g))]


def _home(group: list[Page], shipped: dict) -> str:
    """这一组该叫的 slug：随包那一组的 S；公司库那一组的基名；都不是就用组里第一行的。"""
    from bll.knowledge import versions

    for p in group:
        root = versions.shipped_root(p, shipped)
        if root:
            return root
    for p in group:
        base = versions.base_name(p)
        if base:
            return base
    return group[0].slug


def plan(pages: list[Page], shipped: dict) -> list[dict]:
    """搬家计划（不碰库，测试与 `--dry-run` 用）。每条：{id, slug, owner, closed, live, pending, others, notes, rows}。"""
    out = []
    for group in _groups([p for p in pages if p.kind == RULE_KIND], shipped):
        home = _home(group, shipped)
        confirmed = [p for p in group if p.status == "confirmed"]
        pending = [p for p in group if p.status == "pending"]
        hidden = [p for p in group if p.status == "hidden"]
        notes: list[str] = []
        live = None
        if confirmed:
            at_home = [p for p in confirmed if p.slug == home]
            live = (at_home or confirmed)[0]
            if len(confirmed) > 1:
                rest = "、".join(str(p.db_id) for p in confirmed if p is not live)
                notes.append(f"同一条有 {len(confirmed)} 行同时在生效，留了编号 {live.db_id}，编号 {rest} 记成被替下的版本")
        wait = None
        if pending:
            wait = pending[-1]
            if len(pending) > 1:
                rest = "、".join(str(p.db_id) for p in pending if p is not wait)
                notes.append(f"同一条有 {len(pending)} 行在等审，留了最新的编号 {wait.db_id}，编号 {rest} 记成被替下的版本")
        closed = not confirmed and not pending and bool(hidden)
        shown_closed = hidden[-1] if closed else None
        rep = live or wait or shown_closed or group[0]
        out.append({"id": int(rep.db_id), "slug": home, "owner": rep.owner or "", "closed": closed,
                    "live": live, "pending": wait, "closed_row": shown_closed, "rows": group, "notes": notes,
                    "shipped": home in shipped})
    return out


def _read_old(conn) -> list[Page]:
    from bll.knowledge.store import row_to_page

    rows = conn.execute(f"SELECT * FROM {OLD_TABLE} WHERE kind = ? ORDER BY id", (RULE_KIND,)).fetchall()
    return [row_to_page(r) for r in rows]


def _write(conn, item: dict) -> None:
    now = clock.now_str()
    rows: list[Page] = item["rows"]
    first = rows[0]
    conn.execute(f"INSERT INTO {RULES}(id, slug, owner, closed, status, legacy_ids, created_by, created_at, updated_at)"
                 " VALUES(?,?,?,?,?,?,?,?,?)",
                 (item["id"], item["slug"], item["owner"], 1 if item["closed"] else 0, "pending",
                  ",".join(str(p.db_id) for p in rows), first.updated_by or "", first.updated_at or now, now))
    live_vid = pending_vid = None
    for no, p in enumerate(rows, start=1):
        if p is item["live"]:
            decision = "confirmed"
        elif p is item["pending"]:
            decision = ""
        elif p is item.get("closed_row"):
            decision = "confirmed"
        else:
            decision = "superseded"
        cur = conn.execute(
            f"INSERT INTO {VERSIONS}(rule_id, version_no, enforce, type_code, params_json, title, body, feature, layout, stage,"
            " doc_kind, priority, source_text, source_ref, fingerprint, decision, decided_by, decided_at,"
            " created_by, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (item["id"], no, enforce_of(p.feature), "", "{}", p.title, p.body, p.feature, p.layout, p.stage,
             p.doc_kind, int(p.priority or 2), "", p.source_ref, fingerprint(p.title, p.body), decision,
             p.updated_by if decision else "", p.updated_at if decision else "", p.updated_by or "",
             p.updated_at or now))
        vid = int(cur.lastrowid)
        if p is item["live"] or p is item.get("closed_row"):
            live_vid = vid
        elif p is item["pending"]:
            pending_vid = vid
    status = status_of(closed=item["closed"], live=live_vid is not None and not item["closed"],
                       pending=pending_vid is not None, shipped=item["shipped"])
    conn.execute(f"UPDATE {RULES} SET live_version_id = ?, pending_version_id = ?, status = ? WHERE id = ?",
                 (live_vid, pending_vid, status, item["id"]))
    note = "从 knowledge_pages 搬来（旧编号 " + "、".join(str(p.db_id) for p in rows) + "）"
    if item["notes"]:
        note += "；" + "；".join(item["notes"])
    conn.execute(f"INSERT INTO {EVENTS}(at, actor, rule_id, version_id, action, note) VALUES(?,?,?,?,?,?)",
                 (now, "搬家", item["id"], live_vid or pending_vid, "migrate", note))


def already_moved(conn) -> int:
    """规则表里已经有几条（不是 0 就不再搬，免得搬两遍）。"""
    row = conn.execute(f"SELECT COUNT(*) AS n FROM {RULES}").fetchone()
    return int(row["n"] if row is not None else 0)


def copy_rules(conn, *, shipped: dict | None = None) -> tuple[int, list[str]]:
    """把旧表里的规则复制进规则中心（不删旧行）。返回 (搬了几条, 报告里要说的几句)。规则表里已经有东西就一条都不搬。"""
    if shipped is None:
        from bll.knowledge.versions import shipped_titles

        shipped = shipped_titles()
    n = already_moved(conn)
    if n:
        return 0, [f"规则表里已经有 {n} 条，没有再搬。"]
    items = plan(_read_old(conn), shipped)
    for item in items:
        _write(conn, item)
    conn.commit()
    said = [f"搬了 {len(items)} 条规则（旧表里 {sum(len(i['rows']) for i in items)} 行）。"]
    for item in items:
        for note in item["notes"]:
            said.append(f"编号 {item['id']}：{note}。")
    return len(items), said


def drop_old_rules(conn) -> int:
    """删掉 `knowledge_pages` 里的旧规则行（所有电脑都升级之后、备份之后再跑）。返回删了几行。
    规则表里一条都没有时不删——那说明还没搬过。"""
    if not already_moved(conn):
        raise RuntimeError("规则表里一条都没有，旧规则行没删（先搬家）。")
    cur = conn.execute(f"DELETE FROM {OLD_TABLE} WHERE kind = ?", (RULE_KIND,))
    conn.commit()
    return int(cur.rowcount or 0)


def move_sqlite(conn) -> tuple[int, list[str]]:
    """单机库：复制进规则中心、删掉旧行，一个事务。规则表里已经有东西、或旧表里没有规则就什么都不做。"""
    if already_moved(conn):
        return 0, []
    row = conn.execute(f"SELECT COUNT(*) AS n FROM {OLD_TABLE} WHERE kind = ?", (RULE_KIND,)).fetchone()
    if not int(row["n"] if row is not None else 0):
        return 0, []
    try:
        from bll.knowledge.versions import shipped_titles

        items = plan(_read_old(conn), shipped_titles())
        for item in items:
            _write(conn, item)
        conn.execute(f"DELETE FROM {OLD_TABLE} WHERE kind = ?", (RULE_KIND,))
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        finally:
            pass
        raise
    said = [f"搬了 {len(items)} 条规则。"] + [f"编号 {i['id']}：{n}。" for i in items for n in i["notes"]]
    return len(items), said
