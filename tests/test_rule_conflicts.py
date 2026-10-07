# -*- coding: utf-8 -*-
"""新规则和已有规则的冲突：AI 按意思查、审核的人二选一（2026-09-30 用户：「检测到新规则本身和已有规则冲突
再提出二选一，这个检测完全要用语义去理解，不要靠标签和模块」；同日「让张浩雨和李群的账号有审理权限」）。

锁住的：
- **判断全交给模型**：待确认的每一条和**全部**已有规则一起摆出去，程序不按标签预先筛；
- 程序只做确定性的那一半：编号对不上 / 自己冲突自己 / 类型不认得的整条丢掉并计数，理由里的编号换成标题；
- 同一批规则查过就走缓存，mock 模式如实说没查；
- 二选一要「审核确认」权限：留下的待确认的确认、不要的提议驳回、已生效的关掉、随包的另存一行盖住
  （同 slug 的新提议确认了就已经盖住，不另外关）；
- 谁交的记成「姓名（账号）」；
- 「AI 规矩」页签：有待确认规则、看的人有审核权限才查；冲突列、二选一框、点下去真改了；
- **收件规则不进 AI 那一批**（2026-10-04 评审）：待确认的不放、已有的也不放，交一条收件规则这一批的指纹不变；
  调用方自己塞进来也一条都不交给模型；收件规则之间的冲突由程序查（`program_conflicts`，标「程序查出」）。
模型全是假的（`chat_fn` 打桩），库是临时 SQLite。
"""

from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.knowledge import conflicts  # noqa: E402
from bll.knowledge.model import Page  # noqa: E402
from tests.probes_pages import refresh_skills  # noqa: E402


def _who(*granted, membership="basic", username="czzhy"):
    return Identity(username, membership, "cloud", "jxqc", caps=tuple(granted))


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(tmp_path / "conflicts.db")
    yield c
    c.close()


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: ident.username)
    return use


def _rule(pid, title, body="正文", *, status="confirmed", slug="", layout="forms", source="db"):
    p = Page(slug=slug or pid.replace(":", "-"), title=title, body=body, feature="format", layout=layout,
             kind="rule", status=status, source=source, id=pid)
    if pid.startswith("db:"):
        p.db_id = int(pid[3:])
    return p


def _fake_chat(reply: dict, seen: list):
    def fn(messages, **kw):
        seen.append(messages[0]["content"])
        return SimpleNamespace(content=json.dumps(reply, ensure_ascii=False), stopped=False, truncated=False)
    return fn


_REAL_CFG = {"text": {"model": "qwen3.8-max", "api_key": "x", "base_url": "https://example"}}


# ---------------------------------------------------------------- 让模型按意思判断

def test_every_rule_goes_to_the_model_regardless_of_tags() -> None:
    """不按标签预先筛：对账单的规则、图纸的规则都摆出去，范围由模型按意思判断。"""
    pending = [_rule("db:1", "交货时间往后 12 天", status="pending")]
    existing = [_rule("shipped:a", "日期写法", layout="forms"),
                _rule("shipped:b", "对账单表尾由程序拼", layout="statement"),
                _rule("shipped:c", "图签上有什么", layout="drawing")]
    seen: list = []
    rep = conflicts.check(pending, existing, llm_cfg=_REAL_CFG, chat_fn=_fake_chat({"conflicts": []}, seen),
                          use_cache=False)
    assert rep.ok and rep.conflicts == [] and rep.checked == ["db:1"]
    prompt = seen[0]
    for title in ("日期写法", "对账单表尾由程序拼", "图签上有什么", "交货时间往后 12 天"):
        assert f"【{title}】" in prompt
    assert "只看规则的意思" in prompt


def test_only_what_the_model_can_prove_is_kept() -> None:
    pending = [_rule("db:1", "新规则甲", status="pending"), _rule("db:2", "新规则乙", status="pending")]
    existing = [_rule("shipped:a", "已有规则子")]
    reply = {"conflicts": [
        {"new": "N1", "old": "E1", "kind": "矛盾", "why": "N1 要求写死 12 天，E1 按配置补"},
        {"new": "N1", "old": "N2", "kind": "重复", "why": "说的是同一件事"},
        {"new": "N2", "old": "N1", "kind": "重复", "why": "反过来又报一次"},     # 同一对只留一次
        {"new": "N9", "old": "E1", "kind": "矛盾", "why": "编号不存在"},          # 丢
        {"new": "E1", "old": "N1", "kind": "矛盾", "why": "新的那一格不是待确认的"},  # 丢
        {"new": "N1", "old": "N1", "kind": "矛盾", "why": "自己和自己"},          # 丢
        {"new": "N2", "old": "E1", "kind": "冲突", "why": "类型不认得"},          # 丢
        {"new": "N2", "old": "E1", "kind": "矛盾", "why": ""},                   # 丢
    ]}
    rep = conflicts.check(pending, existing, llm_cfg=_REAL_CFG, chat_fn=_fake_chat(reply, []), use_cache=False)
    assert [(c.new_id, c.old_id, c.kind) for c in rep.conflicts] == [
        ("db:1", "shipped:a", "矛盾"), ("db:1", "db:2", "重复")]
    assert rep.dropped == 5
    assert rep.conflicts[0].why == "「新规则甲」要求写死 12 天，「已有规则子」按配置补", "理由里的编号换成标题"
    assert rep.for_page("db:2") == [rep.conflicts[1]]


def test_the_same_batch_is_asked_once(monkeypatch, tmp_path) -> None:
    from bll.knowledge import snapshot

    monkeypatch.setattr(snapshot, "path", lambda: tmp_path / "pages.json")
    pending = [_rule("db:1", "甲", status="pending")]
    existing = [_rule("shipped:a", "乙")]
    seen: list = []
    reply = {"conflicts": [{"new": "N1", "old": "E1", "kind": "矛盾", "why": "说反了"}]}
    first = conflicts.check(pending, existing, llm_cfg=_REAL_CFG, chat_fn=_fake_chat(reply, seen))
    again = conflicts.check(pending, existing, llm_cfg=_REAL_CFG, chat_fn=_fake_chat(reply, seen))
    assert len(seen) == 1 and not first.cached and again.cached
    assert [c.why for c in again.conflicts] == ["说反了"]
    pending[0].body = "改过了"
    conflicts.check(pending, existing, llm_cfg=_REAL_CFG, chat_fn=_fake_chat(reply, seen))
    assert len(seen) == 2, "有一条变了就重问"


def test_mock_mode_and_bad_replies_say_so() -> None:
    pending = [_rule("db:1", "甲", status="pending")]
    rep = conflicts.check(pending, [], llm_cfg={"mock": True}, use_cache=False)
    assert not rep.ok and "mock" in rep.note
    bad = conflicts.check(pending, [], llm_cfg=_REAL_CFG, use_cache=False,
                          chat_fn=lambda *_a, **_k: SimpleNamespace(content="不是 JSON", stopped=False,
                                                                     truncated=False))
    assert not bad.ok and "没查成" in bad.note
    assert conflicts.check([], [], llm_cfg=_REAL_CFG).ok, "没有待确认的就不问模型"


def test_gather_takes_every_rule_and_lets_a_proposal_meet_the_rule_it_overrides(conn, as_user) -> None:
    from bll.knowledge import store

    as_user(_who(membership="admin"))
    store.add_page(conn, Page(slug="fmt-date-style", title="日期照原件抄", body="照原件", feature="format",
                              kind="rule", status="pending"))
    store.add_page(conn, Page(slug="k1", title="一页知识", body="b", kind="doc", status="confirmed"))
    pending, existing, _why = conflicts.gather(conn, "")
    assert [p.title for p in pending] == ["日期照原件抄"]
    assert any(p.slug == "fmt-date-style" and p.source == "shipped" for p in existing), \
        "待确认的新提议还没盖住随包那条，随包那条要在「已有」里和它比"
    assert all(p.kind == "rule" for p in existing), "知识页不算规则"
    assert len(existing) == 17


def _inbox_body(item: str, action: str = "不算缺") -> str:
    from bll.inbox import policy

    return f"{policy.HEADER}\n项：{item}\n处理：{action}\n客户：所有客户\n条件：无\n理由：本厂习惯"


def _insert_inbox(conn, body: str, *, title: str, slug: str, status: str = "pending", feature: str = "inbox") -> int:
    """直接写库（不过 store 写入口那道闸、不看开关）：查冲突这一侧只管读。"""
    from bll.knowledge.model import INBOX_SENTINEL

    cur = conn.execute("INSERT INTO knowledge_pages(slug, owner, feature, kind, title, body, status, match_terms)"
                       " VALUES(?,?,?,?,?,?,?,?)", (slug, "", feature, "rule", title, body, status, INBOX_SENTINEL))
    conn.commit()
    return int(cur.lastrowid)


def test_the_ai_batch_never_carries_inbox_rules(conn, as_user) -> None:
    """收件规则之间的冲突交给程序查；AI 按意思查的那一批里一条都不放——放进来的话，每交一条收件规则转格式那一批的
    指纹就变一次，审核的人每打开一次「AI 规矩」就再花一次强模型。"""
    from bll.inbox import policy
    from bll.knowledge import store

    as_user(_who(membership="admin"))
    store.add_page(conn, Page(slug="fmt-x", title="新写法", body="照原件抄", feature="format", kind="rule",
                              status="pending"))
    a = _insert_inbox(conn, _inbox_body("封胶"), status="confirmed", title="收件：封胶不算缺", slug="inbox-a")
    b = _insert_inbox(conn, _inbox_body("封胶", "算缺"), title="收件：封胶算缺", slug="inbox-b")
    forced = _insert_inbox(conn, _inbox_body("胶膜颜色"), title="被老版存过一下", slug="inbox-c", feature="any")

    pending, existing, _why = conflicts.gather(conn, "")
    assert [p.title for p in pending] == ["新写法"]
    assert not [p for p in existing if p.slug.startswith("inbox-")]
    key = conflicts.batch_key(pending, existing)
    # 再交一条收件规则：这一批的指纹不变，不重查
    d = _insert_inbox(conn, _inbox_body("是否有返利"), title="收件：是否有返利不算缺", slug="inbox-d")
    pending2, existing2, _why = conflicts.gather(conn, "")
    assert conflicts.batch_key(pending2, existing2) == key

    got = conflicts.gather_all(conn, "")
    assert sorted(p.db_id for p in got.inbox_pending) == sorted([b, forced, d])
    assert [p.db_id for p in got.inbox_existing] == [a]
    # 调用方自己把收件规则塞进来，也一条都不交给模型；只剩收件规则待确认时一次都不问
    seen: list = []
    rep = conflicts.check(got.pending + got.inbox_pending, got.existing + got.inbox_existing,
                          llm_cfg=_REAL_CFG, chat_fn=_fake_chat({"conflicts": []}, seen), use_cache=False)
    assert rep.ok and rep.checked == [p.id for p in got.pending]
    assert policy.HEADER not in seen[0] and "收件：" not in seen[0]
    none = conflicts.check(got.inbox_pending, got.inbox_existing, llm_cfg=_REAL_CFG, use_cache=False,
                           chat_fn=lambda *_a, **_k: pytest.fail("只剩收件规则不该问模型"))
    assert none.ok and none.checked == []
    assert conflicts.batch_key(pending + got.inbox_pending, existing + got.inbox_existing) == key
    assert conflicts.cached_report(got.inbox_pending, got.existing).ok, "只有收件规则时没有要查的"

    # 收件规则那一份由程序查：说法相反的那一对进冲突列、标明程序查出；冲突列认得出「另一条是谁」
    found = {(c.new_id, c.old_id): (c.kind, c.by) for c in conflicts.program_conflicts(got)}
    assert found[(f"db:{b}", f"db:{a}")] == ("矛盾", "program")
    assert {f"db:{a}", f"db:{b}"} <= set(got.pages)


# ---------------------------------------------------------------- 二选一

def test_pick_one_needs_the_review_cap(conn, as_user) -> None:
    from bll.knowledge import store

    as_user(_who())
    new = _rule("db:5", "新", status="pending")
    ok, said = store.resolve_conflict(conn, new, _rule("shipped:a", "旧", source="shipped"))
    assert not ok and "审核确认" in said


def test_keeping_the_new_one_confirms_it_and_switches_the_old_one_off(conn, as_user) -> None:
    from bll.knowledge import store

    as_user(_who(membership="admin"))
    store.add_page(conn, Page(slug="old", title="旧的", body="旧", kind="rule", status="confirmed"))
    store.add_page(conn, Page(slug="new", title="新的", body="新", kind="rule", status="pending"))
    rows = {r["slug"]: store.row_to_page(r) for r in conn.execute("SELECT * FROM knowledge_pages")}
    as_user(_who("kb.review"))
    ok, said = store.resolve_conflict(conn, rows["new"], rows["old"], updated_by="张浩雨（czzhy）")
    assert ok, said
    got = {r["slug"]: (r["status"], r["updated_by"]) for r in conn.execute("SELECT * FROM knowledge_pages")}
    assert got == {"new": ("confirmed", "张浩雨（czzhy）"), "old": ("hidden", "张浩雨（czzhy）")}


def test_keeping_the_old_one_rejects_the_proposal(conn, as_user) -> None:
    from bll.knowledge import store

    as_user(_who(membership="admin"))
    store.add_page(conn, Page(slug="new", title="新的", body="新", kind="rule", status="pending"))
    new = store.row_to_page(conn.execute("SELECT * FROM knowledge_pages").fetchone())
    shipped = _rule("shipped:rules/fmt-date-style", "日期写法", slug="fmt-date-style", source="shipped")
    as_user(_who("kb.review"))
    ok, said = store.resolve_conflict(conn, shipped, new)
    assert ok and "驳回" in said
    assert conn.execute("SELECT COUNT(*) FROM knowledge_pages").fetchone()[0] == 0


def test_keeping_a_proposal_over_a_shipped_rule(conn, as_user) -> None:
    from bll.knowledge import store

    as_user(_who(membership="admin"))
    store.add_page(conn, Page(slug="fmt-date-style", title="日期照原件抄", body="新", kind="rule",
                              status="pending"))
    store.add_page(conn, Page(slug="other", title="另起一条", body="新", kind="rule", status="pending"))
    rows = {r["slug"]: store.row_to_page(r) for r in conn.execute("SELECT * FROM knowledge_pages")}
    shipped_same = _rule("shipped:rules/fmt-date-style", "日期写法", slug="fmt-date-style", source="shipped")
    shipped_other = _rule("shipped:rules/fmt-delivery-date", "交货时间", slug="fmt-delivery-date",
                          source="shipped")
    as_user(_who("kb.review"))
    ok, said = store.resolve_conflict(conn, rows["fmt-date-style"], shipped_same)
    assert ok and "盖住" in said
    ok, said = store.resolve_conflict(conn, rows["other"], shipped_other)
    assert ok, said
    got = {r["slug"]: r["status"] for r in conn.execute("SELECT * FROM knowledge_pages")}
    assert got == {"fmt-date-style": "confirmed", "other": "confirmed", "fmt-delivery-date": "hidden"}, \
        "同 slug 的确认了就盖住了；不同 slug 的另存一行「已关掉」盖住随包那条"


# ---------------------------------------------------------------- 谁交的

def test_the_proposer_is_named(monkeypatch) -> None:
    from bll.knowledge import sources

    monkeypatch.setattr(sources, "current_owner_name", lambda: "czzhy")
    monkeypatch.setattr("bll.auth.service.display_name", lambda cfg=None: "张浩雨")
    assert sources.current_proposer_label() == "张浩雨（czzhy）"
    monkeypatch.setattr("bll.auth.service.display_name", lambda cfg=None: "")
    assert sources.current_proposer_label() == "czzhy"
    monkeypatch.setattr(sources, "current_owner_name", lambda: "")
    assert sources.current_proposer_label() == "本机"


# ---------------------------------------------------------------- 「AI 规矩」页签

def test_the_rules_tab_shows_conflicts_and_picks_one(monkeypatch, tmp_path, as_user) -> None:
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity import knowledge_pages_panel as panel_mod
    from activity.dict_activity import DictActivity
    from bll.knowledge import store
    from bll.store import db

    real_connect = db.connect
    path = tmp_path / "ui.db"
    monkeypatch.setattr(db, "connect", lambda *_a, **_k: real_connect(path))
    monkeypatch.setattr(panel_mod.PagesPanel, "_conflict_threads", False)
    as_user(_who(membership="admin"))
    c = db.connect()
    store.add_page(c, Page(slug="fmt-delivery-date", title="交货时间往后 12 天", body="中空的往后 12 天",
                           feature="format", layout="forms", kind="rule", status="pending"), updated_by="李群（czlq）")
    c.close()
    asked: list = []

    def fake_check(pending, existing, **_kw):
        asked.append([p.title for p in pending])
        shipped = next(p for p in existing if p.slug == "fmt-delivery-date")
        return conflicts.Report(ok=True, checked=[p.id for p in pending], conflicts=[
            conflicts.Conflict(pending[0].id, shipped.id, "矛盾", "一条写死 12 天，一条按本厂资料配的天数")])

    monkeypatch.setattr(conflicts, "check", fake_check)
    as_user(_who("kb.review"))
    page = DictActivity()
    try:
        refresh_skills(page)
        panel = page._rules                                                    # noqa: SLF001
        assert asked == [["交货时间往后 12 天"]]
        assert "1 处和别的规则冲突" in panel.conflict_note.text()
        i = next(i for i, p in enumerate(panel.rows) if p.title == "交货时间往后 12 天")
        heads = [panel.table.horizontalHeaderItem(k).text() for k in range(panel.table.columnCount())]
        assert panel.table.item(i, heads.index("冲突")).text().startswith("矛盾：「交货时间原件没写就填 null」")
        assert panel.table.item(i, heads.index("提议人")).text() == "李群（czlq）"
        panel.table.selectRow(i)
        assert not panel.conflict_box.isHidden() and "AI 看出来的，需人工核实" in panel.conflict_text.text()
        assert panel.keep_a_btn.isEnabled(), "有审核确认权限就能二选一"
        panel.keep_b_btn.click()                                              # 留随程序发的那条
        assert "驳回" in panel.hint.text()
        assert all(p.title != "交货时间往后 12 天" for p in panel.rows)
        assert panel.conflict_box.isHidden()
    finally:
        page.deleteLater()


def test_no_review_cap_no_model_call(monkeypatch, tmp_path, as_user) -> None:
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity import knowledge_pages_panel as panel_mod
    from activity.dict_activity import DictActivity
    from bll.knowledge import store
    from bll.store import db

    real_connect = db.connect
    path = tmp_path / "ui2.db"
    monkeypatch.setattr(db, "connect", lambda *_a, **_k: real_connect(path))
    monkeypatch.setattr(panel_mod.PagesPanel, "_conflict_threads", False)
    as_user(_who())
    c = db.connect()
    store.add_page(c, Page(slug="x", title="提议", body="b", kind="rule", status="pending"))
    c.close()
    monkeypatch.setattr(conflicts, "check", lambda *_a, **_k: pytest.fail("没有审核权限不该花钱查"))
    page = DictActivity()
    try:
        refresh_skills(page)
        assert page._rules.conflict_note.isHidden()                           # noqa: SLF001
    finally:
        page.deleteLater()
