# -*- coding: utf-8 -*-
"""规则中心的写入口（`bll/rules/store.py`，2026-10-09）。

钉住的口径：
- 一条规则一个身份，同一条最多一版生效、一版等审——两种写法一起生效从结构上不会发生；
- 发给模型的就是那一版的正文，写规则的人的原话只留档；
- 提议人人可（给已有的规则交改法也算提议），确认 / 驳回 / 回滚要「审核确认」，关掉 / 删掉要「维护 AI 规则」，
  自己的个人规则提了就生效；替掉别人那份等审的改法要「维护 AI 规则」；
- 随程序发的那一条：改法确认之后盖住它，关掉缺省是「退回随程序发的」，`with_shipped` 才连它一起关；
- 每一版只增不改，驳回、被替下的版本与审计都留着。
"""

from __future__ import annotations

import sqlite3
from dataclasses import replace

import pytest

from bll.auth import caps
from bll.auth.service import Identity
from bll.knowledge.model import Page
from bll.rules import store
from bll.rules.model import fingerprint, ref_kind

SHIPPED_SLUG = "fmt-date-style"          # 随程序发的一条（config/prompt_knowledge_rules.md）


def _who(*granted, membership="basic", username="sales"):
    return Identity(username, membership, "cloud", "jxqc", caps=tuple(granted))


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(tmp_path / "rules.db")
    yield c
    c.close()


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: ident.username)
    return use


def _rule(title="合同号照抄", body="合同号逐字照抄原件，不要自己编。", **kw) -> Page:
    p = Page(slug=kw.pop("slug", ""), title=title, body=body, kind="rule", feature=kw.pop("feature", "format"),
             layout=kw.pop("layout", "contract"))
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def _live(conn, owner=""):
    pages, why = store.live_pages(conn, owner)
    assert not why
    return pages


def _shipped_page(slug=SHIPPED_SLUG) -> Page:
    from bll.knowledge.sources import load_shipped

    pages, _bad = load_shipped()
    got = [p for p in pages if p.slug == slug]
    assert got, f"随程序发的规则里没有 {slug}"
    return got[0]


# ---------------------------------------------------------------- 提议、确认

def test_a_proposal_is_not_live_until_a_reviewer_confirms_it(conn, as_user):
    as_user(_who())
    ok, said, ref = store.propose(conn, _rule(), updated_by="张三（sales）", source_text="合同号不许编")
    assert ok and "待确认" in said and ref.startswith("ver:")
    assert _live(conn) == []
    assert "没有「审核确认」权限" in store.confirm(conn, [ref], updated_by="张三（sales）")
    as_user(_who("kb.review", username="boss"))
    assert store.confirm(conn, [ref], updated_by="老板（boss）").startswith("已确认 1 条")
    live = _live(conn)
    assert [p.body for p in live] == ["合同号逐字照抄原件，不要自己编。"], "发给模型的就是那一版的正文，一个字不改"
    assert live[0].id.startswith("rule:")
    v = store.get_version(conn, ref_kind(ref)[1])
    assert v.decision == "confirmed" and v.source_text == "合同号不许编"
    assert "合同号不许编" not in live[0].body, "原话只留档，不发给模型"


def test_a_change_waits_beside_the_live_version_and_only_one_is_ever_live(conn, as_user):
    as_user(_who("kb.review"))
    _ok, _s, ref = store.propose(conn, _rule())
    store.confirm(conn, [ref])
    rid = _live(conn)[0].db_id
    as_user(_who())
    ok, said, ref2 = store.propose(conn, _rule(body="合同号照抄原件；原件没写就空着。"), base=f"rule:{rid}")
    assert ok and "改法" in said
    assert [p.body for p in _live(conn)] == ["合同号逐字照抄原件，不要自己编。"], "改法等审时，生效的那一版不动"
    rows, _why = store.list_entries(conn)
    assert [p.status for p in rows] == ["pending", "confirmed"], "等审的那一版与生效的那一版各摆一行，等审的在前"
    as_user(_who("kb.review"))
    store.confirm(conn, [ref2])
    live = _live(conn)
    assert len(live) == 1 and live[0].body == "合同号照抄原件；原件没写就空着。"
    versions = store.versions_of(conn, rid)
    assert [(v.no, v.decision) for v in versions] == [(1, "superseded"), (2, "confirmed")]


def test_anyone_may_propose_a_change_but_replacing_someone_elses_needs_rules_edit(conn, as_user):
    as_user(_who("kb.review"))
    _ok, _s, ref = store.propose(conn, _rule())
    store.confirm(conn, [ref])
    rid = _live(conn)[0].db_id
    as_user(_who())
    assert store.propose(conn, _rule(body="甲的改法"), base=f"rule:{rid}", updated_by="甲")[0]
    as_user(_who(username="other"))
    ok, said, _r = store.propose(conn, _rule(body="乙的改法"), base=f"rule:{rid}", updated_by="乙")
    assert not ok and "已经有一份等审的改法（甲 交的）" in said and "维护 AI 规则" in said
    assert store.propose(conn, _rule(body="甲又改了一遍"), base=f"rule:{rid}", updated_by="甲")[0], \
        "替掉自己交的那一份不用权限"
    as_user(_who("rules.edit", username="other"))
    assert store.propose(conn, _rule(body="乙的改法"), base=f"rule:{rid}", updated_by="乙")[0]
    decisions = [v.decision for v in store.versions_of(conn, rid)]
    assert decisions == ["confirmed", "superseded", "superseded", ""], "被替下的等审版本留在历史里"


def test_my_own_rule_is_live_at_once_without_review(conn, as_user):
    as_user(_who(username="zhang"))
    ok, said, ref = store.propose(conn, _rule(owner="zhang"))
    assert ok and "直接生效" in said and ref.startswith("rule:")
    assert [p.owner for p in _live(conn, "zhang")] == ["zhang"]
    assert _live(conn, "someone-else") == [], "个人规则只发给他自己"


def test_a_new_rule_never_takes_a_shipped_slug_by_accident(conn, as_user):
    as_user(_who())
    _ok, _s, ref = store.propose(conn, _rule(slug=SHIPPED_SLUG, title="日期写法"))
    rule = store.get_rule(conn, store.get_version(conn, ref_kind(ref)[1]).rule_id)
    assert rule.slug != SHIPPED_SLUG, "新提的规则恰好起了随包规则的名字，不许因此盖住它"


# ---------------------------------------------------------------- 随程序发的那一条

def _old_edit(conn, body: str, *, owner: str = "", slug: str = SHIPPED_SLUG) -> int:
    """公司库里给随程序发的那一条留着的一份已生效的改法（2026-10-12 之前交上来的；之后交不出了，这里直接写两张表）。"""
    from tests.rules_fixtures import insert_rule

    base = _shipped_page(slug)
    return insert_rule(conn, body, feature="format", layout=base.layout, title=base.title, slug=slug, owner=owner)


def test_a_program_rule_takes_no_edits(conn, as_user):
    """2026-10-12 用户「默认的部分全部都变成硬规则」：随程序发的那几条交不出改法、关不掉，库里一行都不多。"""
    base = _shipped_page()
    as_user(_who("kb.review", "rules.edit", membership="admin"))
    ok, said, ref = store.propose(conn, _rule(title=base.title, body="日期一律写成 2026-09-18。", layout="forms"),
                                  base=base)
    assert not ok and said == f"「{base.title}」是程序规则，改不了也关不掉，没存。" and ref == ""
    ok, said = store.close_file_rule(conn, base, updated_by="甲")
    assert not ok and said == f"「{base.title}」是程序规则，改不了也关不掉，没有关。"
    ok, said = store.add_file_edit(conn, replace(base, body="改"), updated_by="甲")
    assert not ok and "是程序规则" in said
    assert conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0] == 0


def test_an_old_edit_still_covers_the_program_rule_and_closing_it_brings_the_rule_back(conn, as_user):
    """之前交上来的改法照旧代替程序里那一条（同日拍板「照旧代替默认那条」）；关掉它 = 程序规则回到原位（那一行摆成已关掉，
    重新打开又代替回去）。原先关掉缺省是「退回随程序发的」，另有一种「连随程序发的一起关」——后一种从此没有了。"""
    from bll.knowledge.sources import load_shipped, merge

    shipped, _bad = load_shipped()
    base = _shipped_page()
    rid = _old_edit(conn, "日期一律写成 2026-09-18。")
    assert [p.body for p in merge(shipped, _live(conn)) if p.slug == SHIPPED_SLUG] == ["日期一律写成 2026-09-18。"]
    as_user(_who("rules.edit"))
    said = store.close(conn, [f"rule:{rid}"])
    assert said == f"已关掉 1 条。 「{base.title}」改用程序里的通用写法。", said  # 2026-10-15 起不接「确认之前不会…」「…开始生效」（铁律 12 延伸）
    assert store.get_rule(conn, rid).status == "hidden"
    assert [(p.source, p.body) for p in merge(shipped, _live(conn)) if p.slug == SHIPPED_SLUG] == \
        [("shipped", base.body)], "关掉的只是那一份改法，程序规则照常生效"
    as_user(_who("kb.review"))
    assert store.reopen(conn, [f"rule:{rid}"]).startswith("已重新打开 1 条")
    assert [p.body for p in merge(shipped, _live(conn)) if p.slug == SHIPPED_SLUG] == ["日期一律写成 2026-09-18。"]


def test_closing_for_myself_drops_the_company_edit_for_me_but_never_the_program_rule(conn):
    """这个人对他自己关掉同名的公司改法：对他来说公司那一份不带了，程序规则回到原位（关不掉）——
    原先个人关掉会连随包那一条一起对他关掉。先后不动：程序规则还在它原来那个位置上。"""
    from bll.knowledge.sources import load_shipped, merge

    shipped, _bad = load_shipped()
    base = _shipped_page()
    _old_edit(conn, "公司的改法。")
    _old_edit(conn, "公司的改法。", owner="zhang")
    conn.execute("UPDATE rules SET closed = 1, status = 'hidden' WHERE owner = 'zhang'")
    conn.commit()
    got = merge(shipped, _live(conn, "zhang"))
    assert [(p.source, p.body) for p in got if p.slug == SHIPPED_SLUG] == [("shipped", base.body)]
    order = [p.slug for p in got if p.source == "shipped" and p.kind == "rule"]
    assert order == [p.slug for p in shipped if p.kind == "rule"], "程序规则的先后不变"


def test_an_old_edit_of_a_must_keep_program_rule_rides_along_but_does_not_replace_it(conn):
    """必守的那几条推不翻：库里同名那一份当一条另加的规则一起发，程序里那一条照旧在。"""
    from bll.knowledge.sources import load_shipped, merge

    shipped, _bad = load_shipped()
    base = _shipped_page("fmt-delivery-mode")
    assert int(base.priority) >= 3
    _old_edit(conn, "提货方式一律勾自提。", slug="fmt-delivery-mode")
    got = [(p.source, p.body) for p in merge(shipped, _live(conn)) if p.slug == "fmt-delivery-mode"]
    assert got == [("shipped", base.body), ("db", "提货方式一律勾自提。")]


# ---------------------------------------------------------------- 驳回、回滚、删掉

def test_rejecting_a_new_proposal_removes_it_but_keeps_its_history(conn, as_user):
    as_user(_who())
    _ok, _s, ref = store.propose(conn, _rule(), updated_by="甲")
    vid = ref_kind(ref)[1]
    rid = store.get_version(conn, vid).rule_id
    assert "没有「审核确认」权限" in store.reject(conn, [ref])
    as_user(_who("kb.review"))
    assert store.reject(conn, [ref], updated_by="审").startswith("驳回了 1 条提议：「合同号照抄」")
    assert store.get_rule(conn, rid) is None
    assert store.get_version(conn, vid).decision == "rejected"
    assert [e["action"] for e in conn.execute(f"SELECT action FROM {store.EVENTS} WHERE rule_id = ? ORDER BY id",
                                              (rid,))] == ["propose", "reject"]
    logged = conn.execute("SELECT action, field, new_value FROM change_log").fetchall()
    assert [(r["action"], r["field"]) for r in logged] == [(store.REJECT_ACTION, "合同号照抄")]


def test_rejecting_a_change_leaves_the_live_version_alone(conn, as_user):
    as_user(_who("kb.review"))
    _ok, _s, ref = store.propose(conn, _rule())
    store.confirm(conn, [ref])
    rid = _live(conn)[0].db_id
    _ok, _s, ref2 = store.propose(conn, _rule(body="改法"), base=f"rule:{rid}")
    store.reject(conn, [ref2])
    assert [p.body for p in _live(conn)] == ["合同号逐字照抄原件，不要自己编。"]
    assert store.get_rule(conn, rid).pending is None


def test_rollback_puts_an_earlier_version_back(conn, as_user):
    as_user(_who("kb.review"))
    _ok, _s, ref = store.propose(conn, _rule(body="第一版"))
    store.confirm(conn, [ref])
    rid = _live(conn)[0].db_id
    _ok, _s, ref2 = store.propose(conn, _rule(body="第二版"), base=f"rule:{rid}")
    store.confirm(conn, [ref2])
    first = store.versions_of(conn, rid)[0]
    as_user(_who("rules.edit"))
    assert store.rollback(conn, f"rule:{rid}", first.id)[0] is False, "回滚要「审核确认」"
    as_user(_who("kb.review"))
    ok, said = store.rollback(conn, f"rule:{rid}", first.id)
    assert ok and "第 1 版" in said
    assert [p.body for p in _live(conn)] == ["第一版"]
    _ok, _s, ref3 = store.propose(conn, _rule(body="第三版"), base=f"rule:{rid}")
    store.reject(conn, [ref3])
    assert store.rollback(conn, f"rule:{rid}", ref_kind(ref3)[1])[0] is False, "驳回过的那一版不能回滚到"


def test_delete_needs_rules_edit_and_keeps_versions(conn, as_user):
    as_user(_who("kb.review"))
    _ok, _s, ref = store.propose(conn, _rule())
    store.confirm(conn, [ref])
    rid = _live(conn)[0].db_id
    assert "没有「维护 AI 规则」权限" in store.delete(conn, [f"rule:{rid}"])
    as_user(_who("rules.edit"))
    assert store.delete(conn, [f"rule:{rid}"]).startswith("已删掉 1 条")
    assert _live(conn) == [] and store.versions_of(conn, rid), "这一条不再生效，它的每一版留着"


# ---------------------------------------------------------------- 杂项

def test_the_fingerprint_is_the_same_as_the_effect_ledgers():
    from bll.knowledge.rule_stats import version_of

    page = Page(slug="x", title="  标题 ", body="正文\n第二行  ")
    assert fingerprint(page.title, page.body) == version_of(page)


def test_a_missing_table_is_said_plainly(tmp_path):
    raw = sqlite3.connect(tmp_path / "bare.db")
    raw.row_factory = sqlite3.Row
    pages, why = store.list_entries(raw)
    assert pages == [] and why == store.MISSING_SAID
    raw.close()
