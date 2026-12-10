"""「我的记忆」：一个人跨会话的长期记忆（2026-10-06，计划 wobbly-popping-storm 第 3 段）。

用户：「跨会话的个人长期记忆库很重要，这主要要作用于 ai 会话和用户在整理功能里面的意见管理。」
拍板：临时信息 > 原件 > 记忆；人勾选，AI 可提议（走确认卡片）；先修链路再做记忆。

这一份锁存取与隔离：只按人存取、没登录不记、常用值只能记那几格、同一格同一范围不另存、
不进规则 / 公司知识的挑法、不进参考资料检索、不在知识库那两个页签里列出来。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.knowledge import memory, sources, store
from bll.knowledge.model import Page
from bll.store import db


@pytest.fixture()
def conn(tmp_path):
    c = db.connect(str(tmp_path / "mem.db"))
    yield c
    c.close()


@pytest.fixture()
def me(monkeypatch):
    monkeypatch.setattr(sources, "current_owner_name", lambda: "zhang")
    monkeypatch.setattr(sources, "current_proposer_label", lambda: "张三（zhang）")
    return "zhang"


def _rows(conn):
    return conn.execute(f"SELECT owner, kind, status, slug, body, customer, feature, layout "
                        f"FROM {store.TABLE}").fetchall()


def test_not_logged_in_refuses_to_remember(conn, monkeypatch) -> None:
    monkeypatch.setattr(sources, "current_owner_name", lambda: "")
    ok, said = memory.save(conn, body="回答先说结论")
    assert not ok and said == memory.NOT_LOGGED_IN
    assert _rows(conn) == []


def test_a_preference_is_saved_confirmed_and_personal(conn, me) -> None:
    ok, said = memory.save(conn, body="回答先说结论，不要客套", feature="chat")
    assert ok, said
    (owner, kind, status, _slug, body, _c, feature, _l), = _rows(conn)
    assert (owner, kind, status, feature) == ("zhang", "memory", "confirmed", "chat")
    assert body == "回答先说结论，不要客套"


def test_a_value_is_updated_in_place_not_duplicated(conn, me) -> None:
    assert memory.save(conn, key="salesman", value="张三", feature="format", layout="order")[0]
    ok, said = memory.save(conn, key="salesman", value="李四", feature="format", layout="order")
    assert ok, said
    rows = _rows(conn)
    assert len(rows) == 1 and rows[0][4] == "格：salesman\n值：李四" and rows[0][2] == "confirmed"


def test_order_facts_can_never_be_remembered_as_values(conn, me) -> None:
    for key in ("customer", "contract_no", "delivery_date", "requirements"):
        ok, _said = memory.save(conn, key=key, value="X", feature="format")
        assert not ok
        assert not memory.rememberable(key, customer="甲公司")
    assert memory.rememberable("salesman")
    assert memory.rememberable("customer_tel", customer="甲公司")
    assert not memory.rememberable("customer_tel", customer=""), "认不出需方时不许按客户记"


def test_select_by_feature_layout_and_customer(me) -> None:
    def page(i, body, **kw):
        return Page(slug=f"m{i}", title=f"t{i}", body=body, kind="memory", owner="zhang",
                    db_id=i, id=f"db:{i}", **kw)

    pages = [
        page(1, "回答先说结论", feature="chat"),
        page(2, "加工要求按工序先后排", feature="format", layout="contract"),
        page(3, "需方写全称", feature="format", customer="冠鲁"),
        page(4, "格：preparer\n值：王五", feature="format", layout="order"),
        Page(slug="x", title="x", body="别人的记忆", kind="memory", owner="li", feature="any"),
        Page(slug="r", title="r", body="一条规则", kind="rule", owner="zhang", feature="format"),
    ]
    got = memory.select(pages, owner="zhang", feature="format", layout="contract", probe="山东冠鲁百川")
    assert [p.body for p in got.prefs] == ["加工要求按工序先后排", "需方写全称"]
    assert got.values == {}
    got = memory.select(pages, owner="zhang", feature="format", layout="order", customer="")
    assert got.values == {"preparer": "王五"} and got.prefs == []
    chat = memory.select(pages, owner="zhang", feature="chat")
    assert [p.body for p in chat.prefs] == ["回答先说结论"]
    assert memory.select(pages, owner="", feature="chat").empty


def test_memory_stays_out_of_rules_knowledge_and_search(conn, me) -> None:
    from bll.knowledge.assemble import Context, assemble
    from bll.knowledge.retrieve import searchable

    assert memory.save(conn, body="需方写全称", feature="any")[0]
    pages = sources.load_pages(conn, owner="zhang")[0]
    mine = [p for p in pages if p.kind == "memory"]
    assert mine, "自己的记忆要在按人取的那一份里（整理离线靠快照）"
    got = assemble(Context(feature="format", layout="contract", owner="zhang"), conn=conn)
    assert "需方写全称" not in got.text
    assert not [p for p in searchable(pages) if p.kind == "memory"]
    listed, _why = store.list_pages(conn, owner="zhang", rules=False)
    assert not [p for p in listed if p.kind == "memory"], "「公司知识」页签不摆记忆"
    listed, _why = store.list_pages(conn, owner="zhang", kind="memory")
    assert [p.body for p in listed] == ["需方写全称"]


def test_forget_only_deletes_your_own(conn, me, monkeypatch) -> None:
    assert memory.save(conn, body="我的")[0]
    monkeypatch.setattr(sources, "current_owner_name", lambda: "li")
    assert memory.save(conn, body="别人的")[0]
    ids = [r[0] for r in conn.execute(f"SELECT id FROM {store.TABLE} ORDER BY id")]
    monkeypatch.setattr(sources, "current_owner_name", lambda: "zhang")
    said = memory.forget(conn, ids)
    assert "另有 1 条不是你的记忆" in said
    left = [r[0] for r in conn.execute(f"SELECT body FROM {store.TABLE}")]
    assert left == ["别人的"]


def test_memory_without_owner_fails_validation() -> None:
    from bll.knowledge.model import validate_keys

    bad = validate_keys(Page(slug="m", title="t", body="b", kind="memory", owner=""))
    assert any("用户记忆" in b for b in bad)


def test_a_missing_table_is_said_as_memory_not_company_knowledge(me, tmp_path) -> None:
    """表没建时记一条记忆没成，不许说「公司知识的页存不进去」（0.14.0 放行审 ⑦，2026-10-14 收）。"""
    import sqlite3

    bare = sqlite3.connect(str(tmp_path / "bare.db"))           # 一张表都没有
    ok, said = memory.save(bare, body="称呼我张工")
    assert not ok and said == memory.MISSING_SAID, said
    assert memory.edit(bare, 1, "x") == memory.MISSING_SAID
    assert memory.forget(bare, [1]) == memory.MISSING_SAID
    assert "公司知识" not in memory.MISSING_SAID
    denied = memory._as_memory(f"没存进去：{store.DENIED_SAID}")
    assert "存记忆的那张表" in denied and "存公司知识的那张表" not in denied
