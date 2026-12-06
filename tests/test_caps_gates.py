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


# 记录库 / 常用功能那两条 2026-10-08 随常用功能删了（写入口 kb_entries.add / update / delete / confirm 一起删）。


# ---------------------------------------------------------------- 归一词典

def test_normalize_dict_proposal_does_not_reach_the_checker(conn, as_user):
    from bll.store import normalize_dict
    from bll.terms.library import vocabulary

    def knows():
        # 词表里别的词是随程序发的行业术语（2026-12-05）；这里只看这一条本厂的提议进没进去
        return vocabulary(conn)[0]._syn.get("防爆玻璃")

    as_user(_who())
    ok, said = normalize_dict.add(conn, "synonym", "防爆玻璃", "夹丝玻璃")
    assert ok and said.endswith("（待确认：没有「维护 AI 规则」权限）。"), said
    assert knows() is None, "提议不许影响核对"
    rid = conn.execute("SELECT id FROM normalize_dict").fetchone()[0]
    assert "没有「维护 AI 规则」权限" in normalize_dict.delete(conn, [rid])
    as_user(_who("kb.review"))
    assert normalize_dict.confirm(conn, [rid]).startswith("已确认")
    assert knows() == "夹丝玻璃"
    as_user(_who("rules.edit"))
    assert normalize_dict.delete(conn, [rid]).startswith("已删除")


# ---------------------------------------------------------------- AI 规矩

def test_ai_rule_gates(conn, as_user):
    """AI 规则（2026-10-09 起在规则中心）：提议人人可——**给已有的规则交改法也算提议**（原先改一条要「维护 AI 规则」，
    没有的人只能另起一条，同一件事越攒越多条）；删 / 关掉要「维护 AI 规则」，确认要「审核确认」。"""
    from bll.knowledge.model import Page
    from bll.rules import store

    as_user(_who())
    ok, said = store.add_page(conn, Page(slug="r", title="标题", body="正文", kind="rule",
                                         status="confirmed"), updated_by="sales")
    assert ok and "待确认：没有「审核确认」权限" in said, "直接存成已确认要审核权限，没有就降级"
    rid = f"rule:{store.find_slot(conn, '', 'r').id}"
    assert store.get_rule(conn, int(rid[5:])).status == "pending"
    changed = Page(slug="r", title="新标题", body="正文", kind="rule")
    ok, said = store.update_page(conn, rid, changed, updated_by="sales")
    assert ok and "待确认" in said, "交改法是提议，人人可"
    assert "没有「维护 AI 规则」权限" in store.delete_pages(conn, [rid])
    assert "没有「审核确认」权限" in store.set_status(conn, [rid], "confirmed")
    as_user(_who("kb.edit"))
    assert "没有「维护 AI 规则」权限" in store.delete_pages(conn, [rid]), "维护知识库管不了规则"
    as_user(_who("rules.edit", "kb.review"))
    assert store.set_status(conn, [rid], "confirmed").startswith("已确认")
    assert store.get_rule(conn, int(rid[5:])).live.title == "新标题"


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
    assert ok and "待确认：没有「审核确认」权限" in said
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
    # 原先拿记录库（kb_entries）验，2026-10-08 常用功能删了，改拿归一词典验同一件事
    from bll.store import normalize_dict

    as_user(_who(membership="admin", username="boss"))
    ok, said = normalize_dict.add(conn, "synonym", "精磨", "精磨边")
    assert ok and "待确认" not in said
    rid = conn.execute("SELECT id FROM normalize_dict").fetchone()[0]
    as_user(Identity("本机", "admin", "standalone"))
    assert normalize_dict.delete(conn, [rid]).startswith("已删除")
