# -*- coding: utf-8 -*-
"""五样东西的维护权限闸门（2026-09-29）：公司知识、记录库、AI 规矩、话术库、归一词典。

口径（方案表，用户拍板「人人可提议」「只有 admin 默认有」）：
- 提议（新增为待确认）人人可；没有维护权限时新增自动降成待确认、并说清；
- 维护（改、删、关掉、导入、新增直接生效）要 kb.edit / rules.edit；
- 审核（待确认 → 已确认 / 生效）要 kb.review；
- 公司知识里**自己的个人页**不拦；
- 读的地方跳过记录库里待确认的提议。
身份用 monkeypatch 钉住（`bll.auth.caps._identity`），库是临时 SQLite。
"""

from __future__ import annotations

import pytest

from bll.auth import caps
from bll.auth.service import Identity


def _who(*granted, membership="basic", username="sales"):
    return Identity(username, membership, "cloud", "jxqc", caps=tuple(granted))


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(tmp_path / "gates.db")
    yield c
    c.close()


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        # 公司知识「自己的个人页」要知道我是谁
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: ident.username)
    return use


# ---------------------------------------------------------------- 记录库

def test_kb_entries_proposal_maintain_review(conn, as_user):
    from bll.store import kb_actions, kb_entries

    as_user(_who())
    new_id, said = kb_entries.add(conn, "action", "查单", "按合同号查", '{"page": "orders", "params": {}}')
    assert new_id and "待确认的提议" in said
    assert kb_actions.list_actions(conn) == [], "待确认的提议不许出现在常用功能里"
    assert kb_entries.update(conn, new_id, "action", "改", "改")[0] is False
    assert "没有「维护知识库」权限" in kb_entries.delete(conn, [new_id])
    assert "没有「审核确认」权限" in kb_entries.confirm(conn, [new_id])

    as_user(_who("kb.review"))
    assert kb_entries.confirm(conn, [new_id]).startswith("已确认")
    assert [a["title"] for a in kb_actions.list_actions(conn)] == ["查单"]

    as_user(_who("kb.edit"))
    new2, said = kb_entries.add(conn, "note", "罕见", "正文")
    assert "待确认" not in said
    assert conn.execute("SELECT status FROM kb_entries WHERE id=?", (new2,)).fetchone()[0] == "active"
    assert kb_entries.update(conn, new2, "note", "罕见 2", "正文 2")[0] is True
    assert kb_entries.delete(conn, [new2]).startswith("已删除")


def test_search_and_ai_lookup_skip_pending(conn, as_user):
    from bll.ai.tools import _kb_search
    from bll.search.quick import _kb
    from bll.store import kb_entries

    as_user(_who())
    kb_entries.add(conn, "note", "玻璃自爆怎么处理", "先看均质")
    assert _kb(conn, "自爆", 5) == []
    assert "没有相关条目" in _kb_search(conn, {"keyword": "自爆"})


# ---------------------------------------------------------------- 归一词典

def test_normalize_dict_proposal_does_not_reach_the_checker(conn, as_user):
    from bll.check.semantics import Vocabulary
    from bll.store import normalize_dict

    as_user(_who())
    ok, said = normalize_dict.add(conn, "synonym", "精磨", "精磨边")
    assert ok and "待确认的提议" in said
    assert Vocabulary.from_db(conn)._syn == {}, "提议不许影响核对"
    rid = conn.execute("SELECT id FROM normalize_dict").fetchone()[0]
    assert "没有「维护 AI 规则」权限" in normalize_dict.delete(conn, [rid])
    as_user(_who("kb.review"))
    assert normalize_dict.confirm(conn, [rid]).startswith("已确认")
    assert Vocabulary.from_db(conn)._syn == {"精磨": "精磨边"}
    as_user(_who("rules.edit"))
    assert normalize_dict.delete(conn, [rid]).startswith("已删除")


# ---------------------------------------------------------------- 话术库

def test_remark_templates_confirm_and_delete_are_gated(conn, as_user):
    from bll.remarks import library

    as_user(_who())
    created, _said = library.add_template(conn, "", "发货前付清余款")
    assert created, "提议人人可"
    tid = conn.execute("SELECT id FROM remark_templates").fetchone()[0]
    assert "没有「审核确认」权限" in library.confirm_templates(conn, [tid])
    assert "没有「维护 AI 规则」权限" in library.delete_templates(conn, [tid])
    assert conn.execute("SELECT status FROM remark_templates WHERE id=?", (tid,)).fetchone()[0] == "pending"
    as_user(_who("kb.review", "rules.edit"))
    assert library.confirm_templates(conn, [tid]).startswith("已确认")
    assert library.delete_templates(conn, [tid]).startswith("已删除")


def test_the_ai_confirm_tool_goes_through_the_library(conn, as_user):
    from bll.ai.tools import _confirm_remark_template
    from bll.remarks import library

    as_user(_who())
    library.add_template(conn, "", "发货前付清余款")
    tid = conn.execute("SELECT id FROM remark_templates").fetchone()[0]
    assert "没有「审核确认」权限" in _confirm_remark_template(conn, {"template_id": tid})


# ---------------------------------------------------------------- AI 规矩

def test_ai_rule_gates(conn, as_user):
    """AI 规则（2026-09-30 起是公司知识表里「类型 = 规矩」的页）：改 / 删要「维护 AI 规则」，确认要「审核确认」。"""
    from bll.knowledge import store
    from bll.knowledge.model import Page

    as_user(_who())
    ok, said = store.add_page(conn, Page(slug="r", title="标题", body="正文", kind="rule",
                                         status="confirmed"))
    assert ok and "待确认的提议" in said, "直接存成已确认要审核权限，没有就降级"
    rid, status = conn.execute("SELECT id, status FROM knowledge_pages").fetchone()
    assert status == "pending"
    changed = Page(slug="r", title="新标题", body="正文", kind="rule")
    assert store.update_page(conn, rid, changed)[0] is False
    assert "没有「维护 AI 规则」权限" in store.delete_pages(conn, [rid])
    assert "没有「审核确认」权限" in store.set_status(conn, [rid], "confirmed")
    as_user(_who("kb.edit"))
    assert store.update_page(conn, rid, changed)[0] is False, "维护知识库管不了规则"
    as_user(_who("rules.edit", "kb.review"))
    assert store.update_page(conn, rid, changed)[0] is True
    assert store.set_status(conn, [rid], "confirmed").startswith("已确认")


# ---------------------------------------------------------------- 公司知识

def _page(**over):
    from bll.knowledge.model import Page

    base = dict(slug="p", title="一页", body="正文", feature="chat", status="pending", owner="")
    base.update(over)
    return Page(**base)


def test_knowledge_pages_company_shared_are_gated(conn, as_user):
    from bll.knowledge import store

    as_user(_who())
    ok, said = store.add_page(conn, _page(status="confirmed"))
    assert ok and "待确认的提议" in said
    pid = conn.execute("SELECT id, status FROM knowledge_pages").fetchone()
    assert pid[1] == "pending"
    assert store.update_page(conn, pid[0], _page(title="改"))[0] is False
    assert "没有「审核确认」权限" in store.set_status(conn, [pid[0]], "confirmed")
    assert "没有「维护知识库」权限" in store.set_status(conn, [pid[0]], "hidden")
    assert "没有「维护知识库」权限" in store.delete_pages(conn, [pid[0]])
    assert store.add_page(conn, _page(slug="h", status="hidden"))[0] is False, "关掉随包的页要维护权限"
    kept, _skipped, said = store.import_pages(conn, [_page(slug="i")])
    assert kept == 0 and "一页都没有导" in said

    as_user(_who("kb.edit", "kb.review"))
    assert store.update_page(conn, pid[0], _page(title="改"))[0] is True
    assert store.set_status(conn, [pid[0]], "confirmed").startswith("已确认")
    assert store.delete_pages(conn, [pid[0]]).startswith("已删除")


def test_my_own_personal_pages_are_not_gated(conn, as_user):
    from bll.knowledge import store

    as_user(_who(username="sales"))
    ok, _said = store.add_page(conn, _page(owner="sales", status="confirmed"))
    assert ok
    pid, status = conn.execute("SELECT id, status FROM knowledge_pages").fetchone()
    assert status == "confirmed", "自己的个人页直接确认，不降级"
    assert store.update_page(conn, pid, _page(owner="sales", title="改"))[0] is True
    assert store.delete_pages(conn, [pid]).startswith("已删除")
    # 别人的个人页照样要权限
    store_ok, _ = store.add_page(conn, _page(owner="boss", slug="b"))
    other = conn.execute("SELECT id FROM knowledge_pages WHERE owner='boss'").fetchone()[0]
    assert store_ok and "没有「维护知识库」权限" in store.delete_pages(conn, [other])


def test_admin_and_standalone_have_everything(conn, as_user):
    from bll.store import kb_entries

    as_user(_who(membership="admin", username="boss"))
    new_id, said = kb_entries.add(conn, "note", "a", "b")
    assert "待确认" not in said
    as_user(Identity("本机", "admin", "standalone"))
    assert kb_entries.delete(conn, [new_id]).startswith("已删除")
