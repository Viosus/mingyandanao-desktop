# -*- coding: utf-8 -*-
"""规则中心：二选一、用合并稿（`bll/rules/store.resolve_pair` / `merge_pair`、`bll/rules/merge.py`，2026-10-09）。

钉住的口径：
- 合并稿只给「重复」、只给用在同一处的两条；两条正文里的数字与引号里的字一个都不许丢，也不许多出原文没有的数字；
- 用合并稿：合并稿作为留下那一条的新一版直接生效（人读过点了才换），另一条退场；
- 二选一：留下的若在等审就换上去，另一条退场——等审的驳回、生效的关掉、文件里的记一行关法；
- 留下的是自己的个人规则、不要的是公司共享的：只对自己关；不许「留收件规则、关别的规则」；都要「审核确认」；
- 体检不把一条规则生效的那一版和它自己等审的改法报成冲突。
"""

from __future__ import annotations

import json

import pytest

from bll.auth import caps
from bll.auth.service import Identity
from bll.knowledge.model import Page
from bll.rules import audit, merge, store

SHIPPED_SLUG = "fmt-date-style"


def _who(*granted, username="rev"):
    return Identity(username, "basic", "cloud", "jxqc", caps=tuple(granted))


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(tmp_path / "pair.db")
    yield c
    c.close()


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: ident.username)
    return use


def _page(title, body, **kw) -> Page:
    p = Page(slug=kw.pop("slug", ""), title=title, body=body, kind="rule", feature="format", layout="contract")
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def _live_one(conn, title, body, owner=""):
    _ok, _s, ref = store.propose(conn, _page(title, body, owner=owner))
    if ref.startswith("ver:"):
        store.confirm(conn, [ref])
    rid = store.get_version(conn, int(ref[4:])).rule_id if ref.startswith("ver:") else int(ref[5:])
    return store.page_of(conn, f"rule:{rid}")


class _Reply:
    def __init__(self, content):
        self.content, self.stopped, self.truncated = content, False, False


# ---------------------------------------------------------------- 合并稿的闸

def test_the_merge_gate_keeps_every_number_and_quote():
    a = _page("中空交期", "中空玻璃交期「12天」，原件写了按原件。")
    b = _page("中空交期写法", "中空玻璃原件没写交期时按 12 天。")
    assert merge.gate(a, b, "中空交期", "中空玻璃原件写了交期按原件；没写按「12天」。") == []
    assert merge.gate(a, b, "中空交期", "中空玻璃没写交期按两周。")[0].startswith("丢了数字 12")
    assert any("丢了原文" in p for p in merge.gate(a, b, "中空交期", "中空玻璃原件没写交期按 12 天。"))
    assert any("多出了原文里没有的数字 15" in p
               for p in merge.gate(a, b, "中空交期", "按「12天」，最多 15 天。"))


def test_a_merge_draft_is_not_offered_across_scopes_or_in_mock_mode():
    a = _page("甲", "正文")
    b = _page("乙", "正文", layout="order")
    assert merge.draft(a, b, llm_cfg={"text": {"model": "m"}}).note.startswith("两条用在的地方不一样")
    c = _page("丙", "正文")
    # 2026-10-15 起没写成说「合并稿没写成：原因」，不拿 AI 当主语
    note = merge.draft(a, c, llm_cfg={"mock": True, "text": {"model": "m"}}).note
    assert note.startswith("合并稿没写成") and "演示模式" in note and "AI" not in note


def test_a_merge_draft_that_passes_the_gate_is_offered():
    a = _page("中空交期", "中空玻璃交期「12天」。")
    b = _page("中空交期写法", "原件写了交期按原件。")

    def chat(messages, **kw):
        assert "【第一条】【中空交期】" in messages[0]["content"]
        return _Reply(json.dumps({"title": "中空交期", "body": "原件写了交期按原件；没写按「12天」。"},
                                 ensure_ascii=False))

    got = merge.draft(a, b, llm_cfg={"text": {"model": "m", "base_url": "x", "api_key": "k"}}, chat_fn=chat)
    assert got.ok and got.body == "原件写了交期按原件；没写按「12天」。"


# ---------------------------------------------------------------- 写进库

def test_merge_pair_puts_the_draft_live_and_retires_the_other(conn, as_user):
    as_user(_who("kb.review", "rules.edit"))
    keep = _live_one(conn, "中空交期", "中空玻璃交期「12天」。")
    drop = _live_one(conn, "中空交期写法", "原件写了交期按原件。")
    as_user(_who("rules.edit"))
    assert store.merge_pair(conn, keep, drop, "中空交期", "合并")[0] is False, "合并要「审核确认」"
    as_user(_who("kb.review"))
    ok, said = store.merge_pair(conn, keep, drop, "中空交期", "原件写了交期按原件；没写按「12天」。",
                                updated_by="审")
    assert ok and "合并稿" in said
    live, _why = store.live_pages(conn, "")
    bodies = {p.title: (p.body, p.status) for p in live}
    assert bodies["中空交期"] == ("原件写了交期按原件；没写按「12天」。", "confirmed")
    assert bodies["中空交期写法"][1] == "hidden", "另一条关掉了，不再发给模型"
    actions = [e["action"] for e in conn.execute(f"SELECT action FROM {store.EVENTS} WHERE rule_id = ? ORDER BY id",
                                                  (keep.db_id,))]
    assert "merge" in actions


def test_resolve_pair_confirms_a_pending_keep_and_rejects_a_pending_drop(conn, as_user):
    as_user(_who())
    _o, _s, ref_a = store.propose(conn, _page("甲", "甲的正文。"))
    _o, _s, ref_b = store.propose(conn, _page("乙", "乙的正文。"))
    keep, drop = store.page_of(conn, ref_a), store.page_of(conn, ref_b)
    assert store.resolve_pair(conn, keep, drop)[0] is False
    as_user(_who("kb.review"))
    ok, said = store.resolve_pair(conn, keep, drop, updated_by="审")
    assert ok and "确认了" in said and "驳回了" in said
    live, _why = store.live_pages(conn, "")
    assert [p.title for p in live] == ["甲"]
    assert store.get_rule(conn, drop.db_id) is None, "新提的那一条驳回之后整条没了"


def test_resolve_pair_never_touches_a_program_rule(conn, as_user):
    """随程序发的那几条 2026-10-12 起是程序规则：关不掉、改不了，二选一与合并都不许动它（体检本来也不拿它比）。"""
    from bll.knowledge.sources import load_shipped, merge as merge_pages

    shipped, _bad = load_shipped()
    file_page = [p for p in shipped if p.slug == SHIPPED_SLUG][0]
    as_user(_who("kb.review", "rules.edit"))
    keep = _live_one(conn, "日期写法（本厂）", "日期写成 2026-09-18。")
    for a, b in ((keep, file_page), (file_page, keep)):
        ok, said = store.resolve_pair(conn, a, b, updated_by="审")
        assert not ok and said == f"「{file_page.title}」是程序规则，改不了也关不掉，没有改。", said
    ok, said = store.merge_pair(conn, keep, file_page, "合并", "合并稿。", updated_by="审")
    assert not ok and "是程序规则" in said
    live, _why = store.live_pages(conn, "")
    assert [p.source for p in merge_pages(shipped, live) if p.slug == SHIPPED_SLUG] == ["shipped"]
    assert store.find_slot(conn, "", SHIPPED_SLUG) is None


def test_keeping_my_own_rule_only_closes_the_company_one_for_me(conn, as_user):
    as_user(_who("kb.review", "rules.edit", username="zhang"))
    company = _live_one(conn, "公司那条", "公司的写法。")
    mine = _live_one(conn, "我那条", "我的写法。", owner="zhang")
    ok, said = store.resolve_pair(conn, mine, company, updated_by="张")
    assert ok and "只对你自己关掉了" in said
    assert [p.title for p in store.live_pages(conn, "")[0] if p.status == "confirmed"] == ["公司那条"], \
        "全公司那一条不动"
    personal = store.find_slot(conn, "zhang", company.slug)
    assert personal is not None and personal.closed


def test_an_error_halfway_through_a_pick_rolls_the_whole_pick_back(conn, as_user, monkeypatch):
    """二选一是一笔事务：不要的那一条已经退场、留下的那一条换上去时出了错，整笔回滚——不许留下「一条驳回了、
    另一条也没生效」（原先 knowledge_pages 那一份二选一撞唯一索引时就留过这种半截）。"""
    as_user(_who("kb.review"))
    _o, _s, ref_a = store.propose(conn, _page("甲", "甲的正文。"))
    _o, _s, ref_b = store.propose(conn, _page("乙", "乙的正文。"))
    keep, drop = store.page_of(conn, ref_a), store.page_of(conn, ref_b)

    def boom(*_a, **_k):
        raise RuntimeError("换上去的时候断了")

    monkeypatch.setattr(store, "_make_live", boom)
    ok, said = store.resolve_pair(conn, keep, drop, updated_by="审")
    assert not ok and said == "没改成。"
    assert store.page_of(conn, ref_a).status == "pending" and store.page_of(conn, ref_b).status == "pending"
    assert store.get_rule(conn, drop.db_id) is not None, "不要的那一条也照旧在等审"


def test_an_inbox_rule_cannot_push_out_another_rule(conn, as_user):
    as_user(_who("kb.review"))
    keep = Page(slug="s", title="收件：封胶不算缺", body="收件规则\n封胶：不算缺", kind="rule", feature="inbox")
    keep.id, keep.db_id = "rule:99", 99
    drop = _page("写单据的", "正文。")
    drop.id, drop.db_id = "rule:98", 98
    ok, said = store.resolve_pair(conn, keep, drop)
    assert not ok and "收件规则只管收件箱" in said


def test_the_audit_does_not_flag_a_rule_against_its_own_pending_change():
    live = Page(slug="a", title="甲", body="旧写法", kind="rule", status="confirmed")
    live.id, live.db_id = "rule:5", 5
    change = Page(slug="a", title="甲", body="新写法", kind="rule", status="pending")
    change.id, change.db_id = "ver:12", 5
    other = Page(slug="b", title="乙", body="别的", kind="rule", status="confirmed")
    other.id, other.db_id = "rule:6", 6

    def chat(messages, **kw):
        return _Reply(json.dumps({"conflicts": [
            {"a": "E1", "b": "N1", "kind": "矛盾", "why": "旧写法和新写法不一样"},
            {"a": "E2", "b": "N1", "kind": "矛盾", "why": "乙和甲的新写法说法相反"},
        ]}, ensure_ascii=False))

    got = audit.run([live, other], [change], llm_cfg={"text": {"model": "m", "base_url": "x", "api_key": "k"}},
                    chat_fn=chat, use_cache=False, guards=[])
    assert [(f.a, f.b) for f in got.findings] == [("rule:6", "ver:12")]
