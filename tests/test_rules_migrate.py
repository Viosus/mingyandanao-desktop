# -*- coding: utf-8 -*-
"""规则从 `knowledge_pages` 搬进规则中心（`bll/rules/migrate.py`，2026-10-09）。

钉住的口径：
- 搬家前后，合进装配的规则逐条相同（slug、正文、生效与否、关掉的照样关掉随包那一条）；
- 同一条规则的几个版本（S 与 S-数字）并成一条、组里每一行是它的一版；生效的那一行的编号沿用；
- 一组里几行同时在生效 / 在等审：留一行、其余记成被替下的版本，并在报告里点名；
- 规则表里已经有东西就不再搬；单机库搬完删旧行，公司库只复制；旧表里的公司知识页一行不动。
"""

from __future__ import annotations

import pytest

from bll.knowledge.sources import load_shipped, merge
from bll.rules import migrate, store

SHIPPED_SLUG = "fmt-date-style"


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(tmp_path / "move.db")
    yield c
    c.close()


def _old(conn, slug, title, body, *, status="confirmed", owner="", feature="format", layout="contract",
         kind="rule", source_ref="", by="甲") -> int:
    cur = conn.execute(
        "INSERT INTO knowledge_pages(slug, owner, feature, layout, stage, doc_kind, customer, match_terms, kind,"
        " title, body, priority, status, source_ref, heading_path, updated_at, updated_by)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (slug, owner, feature, layout, "global", "", "", "", kind, title, body, 2, status, source_ref, "",
         "2026-10-01 10:00:00", by))
    conn.commit()
    return int(cur.lastrowid)


def _old_merged(conn):
    """搬之前装配读到的那一份：旧的 `load_for_prompt` 就是这一句（2026-10-09 起它不再读规则行，这里照原样读）。"""
    from bll.knowledge.store import row_to_page

    shipped, _bad = load_shipped()
    rows = conn.execute("SELECT * FROM knowledge_pages WHERE status IN ('confirmed', 'hidden')"
                        " AND (owner = '' OR owner = ?) ORDER BY id", ("",)).fetchall()
    db_pages = [row_to_page(r) for r in rows]
    return {(p.slug, p.body, p.status) for p in merge(shipped, db_pages) if p.kind == "rule"}


def _new_merged(conn):
    shipped, _bad = load_shipped()
    pages, why = store.live_pages(conn, "")
    assert not why
    return {(p.slug, p.body, p.status) for p in merge(shipped, pages) if p.kind == "rule"}


def test_what_goes_to_the_model_is_the_same_before_and_after_the_move(conn):
    _old(conn, "hetong-hao", "合同号照抄", "合同号逐字照抄。")
    _old(conn, "dai-shen", "待审的", "还没确认。", status="pending")
    _old(conn, SHIPPED_SLUG, "日期写法", "日期写成 2026-09-18。", layout="forms")
    _old(conn, "fmt-delivery-mode", "提货方式", "关掉随包那一条。", status="hidden", layout="forms")
    _old(conn, "zhishi", "公司知识", "这是一页知识。", kind="doc")
    before = _old_merged(conn)
    n, said = migrate.copy_rules(conn)
    assert n == 4 and said[0].startswith("搬了 4 条规则")
    assert _new_merged(conn) == before, "搬家前后发给模型的规则必须逐条相同"
    kinds = [r[0] for r in conn.execute("SELECT kind FROM knowledge_pages").fetchall()]
    assert kinds.count("doc") == 1 and kinds.count("rule") == 4, "公司库只复制，不删旧行；知识页一行不动"


def test_versions_of_one_rule_become_one_rule_and_the_live_id_is_kept(conn):
    live = _old(conn, SHIPPED_SLUG, "日期写法", "改法一。", layout="forms")
    wait = _old(conn, f"{SHIPPED_SLUG}-2", "日期写法", "改法二。", status="pending", layout="forms")
    migrate.copy_rules(conn)
    rule = store.get_rule(conn, live)
    assert rule.slug == SHIPPED_SLUG and rule.status == "confirmed"
    assert rule.live.body == "改法一。" and rule.pending.body == "改法二。"
    assert rule.legacy_ids == (live, wait)
    assert store.get_rule(conn, wait) is None, "组里另一行的旧编号只记在 legacy_ids"


def test_two_live_rows_of_one_rule_keep_the_one_at_home_and_say_so(conn):
    home = _old(conn, SHIPPED_SLUG, "日期写法", "在基名上的。", layout="forms")
    stray = _old(conn, f"{SHIPPED_SLUG}-2", "日期写法", "没落回基名的。", layout="forms")
    _n, said = migrate.copy_rules(conn)
    rule = store.get_rule(conn, home)
    assert rule.live.body == "在基名上的。"
    assert [v.decision for v in store.versions_of(conn, home)] == ["confirmed", "superseded"]
    assert any(f"编号 {stray}" in s and "同时在生效" in s for s in said), "残局要在报告里点名"


def test_a_hidden_only_group_stays_closed_but_no_longer_hides_the_program_rule(conn):
    """关掉随包那一条的老标记照旧搬过来、照旧关着；2026-10-12 起随程序发的是程序规则、关不掉，它不再把那一条藏掉。"""
    mask = _old(conn, "fmt-delivery-mode", "提货方式", "关掉。", status="hidden", layout="forms")
    migrate.copy_rules(conn)
    rule = store.get_rule(conn, mask)
    assert rule.closed and rule.status == "hidden"
    assert [s[2] for s in _new_merged(conn) if s[0] == "fmt-delivery-mode"] == ["confirmed"]


def test_inbox_rules_move_as_inbox_rules(conn):
    rid = _old(conn, "shoujian", "收件：封胶不算缺", "收件规则\n封胶：不算缺", feature="inbox", layout="any")
    migrate.copy_rules(conn)
    assert store.get_rule(conn, rid).live.enforce == "inbox"


def test_it_never_moves_twice_and_sqlite_moves_for_good(conn):
    _old(conn, "a", "甲", "甲的正文。")
    assert migrate.copy_rules(conn)[0] == 1
    assert migrate.copy_rules(conn) == (0, ["规则表里已经有 1 条，没有再搬。"])
    assert migrate.drop_old_rules(conn) == 1
    assert conn.execute("SELECT COUNT(*) FROM knowledge_pages WHERE kind = 'rule'").fetchone()[0] == 0


def test_drop_refuses_before_anything_was_moved(conn):
    _old(conn, "a", "甲", "甲的正文。")
    with pytest.raises(RuntimeError):
        migrate.drop_old_rules(conn)


def test_move_sqlite_copies_and_deletes_in_one_go(conn):
    rid = _old(conn, "a", "甲", "甲的正文。")
    _old(conn, "k", "知识", "一页知识。", kind="doc")
    n, _said = migrate.move_sqlite(conn)
    assert n == 1 and store.get_rule(conn, rid).live.body == "甲的正文。"
    kinds = [r[0] for r in conn.execute("SELECT kind FROM knowledge_pages").fetchall()]
    assert kinds == ["doc"]
    assert migrate.move_sqlite(conn) == (0, []), "搬过了就什么都不做"
