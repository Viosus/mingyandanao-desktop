# -*- coding: utf-8 -*-
"""规则中心认得收件规则，并且永远不进提示词（2026-10-04 用户拍板「收件箱的检查规则写进规则库」，实现计划第 5 步；
2026-10-09 规则搬进规则中心之后改成测 `bll/rules/store.py` 那几道闸）。

收件规则就是规则中心里「适用」是收件核对的那一条（`rule_versions.enforce = inbox`），程序照它判 AI收件箱
「这一项算不算缺」（`bll/inbox/policy.py`），不发给 AI。这一步锁住的是规则中心那一侧：
- **写入口**（新增、交改法、导入）：按公司下发的开关关着时只说一句事实、不存；开着时核句式（点名第几行）与列值
  ——归属空（收件规则不能归个人）、版式 / 阶段 / 单据缺省（「客户」「命中词」两格规则里已经弃用，写了也清掉）；
  收件规则一律存成待确认；
- **确认时再核一遍**：开关、句式、「适用」（被老版编辑器强转成「都适用」的拒）；和已确认的收件规则说法相反的
  不确认（评审第 5 条），同一批选了互相说法相反的几条都不确认；**关掉的重新打开也过这一道**；
- **二选一的方向闸**：不许「留收件规则、关别的规则」，反过来照常；二选一的两条都是收件规则时，不要的那条先退场，
  留下的那条再过确认那一道；收件规则不用合并稿；
- **永远不进提示词**：装配一律不带（强转成「都适用」的、只剩记号的也认得出），知识文件里写的不接、点名原因；
  公司知识那一边存不进带收件规则记号的页、也存不进规则；
- **审计**：每一次新增、修改、状态变化、删除各记一笔 change_log（实体 = 规则，正文写进「改后」），
  中文动作名齐全；理由末尾记下是谁、几点、从哪一单提的；
- 保存提醒不拿转格式那几条去烦收件规则，只提醒没写理由；
- 对话里：收件规则不能提议、不能改，列出来时标明「程序判缺用」、按 inbox 筛时只列收件规则，确认走 store 那几道闸。
库是临时 SQLite，身份与开关用 monkeypatch 钉住（开关走真读法：本厂资料 company.yaml 的 inbox.rules_enabled），零模型。
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import replace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.ai import kb_tools, tools  # noqa: E402
from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.inbox import policy  # noqa: E402
from bll.knowledge import assemble as A  # noqa: E402
from bll.knowledge import lint, pagefile, sources  # noqa: E402
from bll.knowledge.model import INBOX_SENTINEL, Page  # noqa: E402
from bll.rules import store  # noqa: E402
from bll.store import changelog  # noqa: E402
from tests.rules_fixtures import insert_rule  # noqa: E402

_WHO = "李群（czlq）"


def _who(*granted, membership="basic", username="czlq"):
    return Identity(username, membership, "cloud", "jxqc", caps=tuple(granted))


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(tmp_path / "inbox_rules_store.db")
    yield c
    c.close()


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: ident.username)
    monkeypatch.setattr("bll.auth.service.display_name", lambda cfg=None: "李群")
    return use


@pytest.fixture
def switch(monkeypatch):
    """按公司下发的收件规则开关：夹具先关着（代码层 1.0 起缺省开）；`switch(True)` 打开。"""
    from bll import company

    def use(on: bool) -> None:
        monkeypatch.setattr(company, "load_company_config", lambda: {"inbox": {"rules_enabled": on}})

    use(False)
    return use


def _body(item, action="不算缺", customer="所有客户", cond="无", why="本厂习惯，单据上一般不写"):
    return f"{policy.HEADER}\n项：{item}\n处理：{action}\n客户：{customer}\n条件：{cond}\n理由：{why}"


def _inbox_page(item="封胶", action="不算缺", customer="所有客户", cond="无", why="本厂习惯") -> Page:
    rule, bad = policy.parse_body(_body(item, action, customer, cond, why))
    assert rule is not None, bad
    return policy.make_page(rule)


def _insert(conn, body, *, status="pending", feature="inbox", title="收件规则", slug=None, owner="") -> int:
    """直接写库（不过写入口那道闸）：老版本交进来的、开关关上之前交的、被老版编辑器存过一下的那种。回规则编号。"""
    return insert_rule(conn, body, status=status, feature=feature, owner=owner, title=title, slug=slug, who=_WHO)


def _row(conn, rid):
    """这一条眼前那一行（生效 / 关掉的那一行；还没生效过的是等审的那一版）。整条没了回 None。"""
    return store.page_of(conn, f"rule:{rid}")


def _status(conn, rid):
    got = _row(conn, rid)
    return got.status if got is not None else None


def _count(conn) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0])


def _log(conn) -> list[tuple]:
    return [tuple(r) for r in conn.execute(
        "SELECT action, entity_kind, entity_id, field, old_value, new_value, note FROM change_log ORDER BY id")]


# ---------------------------------------------------------------- 写入口

def test_an_inbox_rule_is_saved_only_with_a_good_body_and_is_marked_as_one(conn, as_user, switch):
    switch(True)
    as_user(_who())
    bad = _inbox_page("封胶")
    bad.body = _body("封胶", action="无所谓")
    ok, said = store.add_page(conn, bad, updated_by=_WHO)
    assert not ok and said.startswith("没存：") and "第 3 行「处理」写的是「无所谓」" in said, said
    assert _count(conn) == 0 and _log(conn) == []

    good = _inbox_page("封胶", cond="加工是中空")
    good.match_terms = ()                    # 编辑区不摆命中词：收件规则认的是「适用」，记号不再要
    ok, said = store.add_page(conn, good, updated_by=_WHO)
    assert ok and said.endswith("确认之前不会拿来判缺。") and "发给 AI" not in said, said
    row = conn.execute("SELECT v.feature, v.enforce, r.owner, r.status FROM rules r"
                       " JOIN rule_versions v ON v.id = r.pending_version_id").fetchone()
    assert tuple(row) == ("inbox", "inbox", "", "pending")
    assert _log(conn) == [("kb_inbox_rule_add", "rule", good.db_id, good.title, "", good.body,
                           f"状态：待确认；{_WHO}")]


def test_a_reviewer_cannot_save_an_inbox_rule_straight_as_confirmed(conn, as_user, switch):
    """确认只走 confirm / 二选一那一条路：那里有确认闸（说法相反的不确认）。"""
    switch(True)
    as_user(_who("kb.review"))
    page = _inbox_page("是否有返利")
    page.status = "confirmed"
    ok, said = store.add_page(conn, page)
    assert ok and said.startswith("收件规则存成了待确认（确认时程序再核一遍）；已记下"), said
    assert _status(conn, page.db_id) == "pending"


def test_the_switch_off_refuses_inbox_rules_with_one_fact_and_nothing_else(conn, as_user, switch):
    """拍板第 4 条：开关关着时存不进收件规则，只说一句事实；别的规则照常。已经在库里的照样能驳回、关掉、删，
    就是确认不了（确认 = 让它开始管收件箱）。"""
    as_user(_who("rules.edit", "kb.review"))
    ok, said = store.add_page(conn, _inbox_page("封胶"))
    assert (ok, said) == (False, "没存：这家公司还没开收件规则。")
    ok, said = store.add_page(conn, Page(slug="", title="合同号别编", body="没有就空着", feature="format",
                                         kind="rule", status="pending"))
    assert ok and said.endswith("确认之前不会发给 AI。")

    rid = _insert(conn, _body("封胶"), title="收件：封胶不算缺", slug="inbox-a")
    said = store.set_status(conn, [rid], "confirmed")
    assert said == f"「收件：封胶不算缺」（编号 {rid}）没确认：这家公司还没开收件规则。"
    assert _status(conn, rid) == "pending"
    live = _insert(conn, _body("飞边"), status="confirmed", title="收件：飞边不算缺", slug="inbox-c")
    assert store.set_status(conn, [live], "hidden") == "已关掉 1 条，下一轮收件核对开始生效。"
    assert _status(conn, live) == "hidden"
    # 关掉的再打开 = 让它重新管收件箱：开关关着，打不开
    said = store.set_status(conn, [live], "confirmed")
    assert said == f"「收件：飞边不算缺」（编号 {live}）没确认：这家公司还没开收件规则。"
    assert _status(conn, live) == "hidden"
    assert store.delete_pages(conn, [rid]).startswith("已删掉 1 条")
    other = _insert(conn, _body("胶膜颜色"), title="收件：胶膜颜色不算缺", slug="inbox-b")
    assert store.reject_pending(conn, [other]).startswith("驳回了 1 条提议")


@pytest.mark.parametrize("change, said", [
    (dict(owner="czlq"), "不能归个人"),                 # 自己的个人规则 store._denied 不拦：这一道必须拦
    (dict(layout="contract"), "只能是缺省的"),
    (dict(stage="intake"), "只能是缺省的"),
    (dict(doc_kind="contract"), "只能是缺省的"),
    (dict(feature="any"), "「适用」却是「都适用」"),
])
def test_column_rules_are_checked_on_the_way_in(conn, as_user, switch, change, said):
    """「类型只能是规矩」那一条在规则中心这边用不着拦（存进来的一律是规则）；公司知识那一边拦，见下一条。"""
    switch(True)
    as_user(_who("rules.edit", "kb.edit"))
    page = _inbox_page("封胶")
    for key, value in change.items():
        setattr(page, key, value)
    ok, got = store.add_page(conn, page)
    assert not ok and got.startswith("没存：") and said in got, got
    assert _count(conn) == 0


def test_company_knowledge_takes_neither_rules_nor_inbox_marked_pages(conn, as_user, switch):
    """2026-10-09 起规则只在规则中心：公司知识那一边（knowledge_pages）存不进规则，也存不进带收件规则记号的页
    ——那种页在知识那边既不会被收件箱读到，也不该发给 AI。"""
    from bll.knowledge import store as knowledge

    switch(True)
    as_user(_who("rules.edit", "kb.edit"))
    ok, said = knowledge.add_page(conn, Page(slug="", title="封胶写全称", body="封胶写成黑色结构胶",
                                             feature="format", kind="rule", status="pending"))
    assert not ok and "规则中心" in said, said
    doc = _inbox_page("封胶")
    doc.kind = "doc"
    ok, said = knowledge.add_page(conn, doc)
    assert not ok and said.startswith("没存：") and "收件规则的「类型」只能是规矩" in said, said
    assert int(conn.execute("SELECT COUNT(*) FROM knowledge_pages").fetchone()[0]) == 0


def test_customer_and_terms_on_a_rule_are_dropped_not_refused(conn, as_user, switch):
    """2026-10-08 规则弃用客户与命中词：写进来的一律清掉再存（`model.normalize`）——原先这两格写了字就拒存
    （「「客户」那一格要空着」），现在它们根本到不了那一道。规则中心不存这两格，收件规则认的是「适用」。"""
    switch(True)
    as_user(_who("rules.edit", "kb.edit"))
    page = _inbox_page("封胶")
    page.customer, page.match_terms = "某某门窗", ("封胶",)
    ok, got = store.add_page(conn, page)
    assert ok, got
    row = _row(conn, page.db_id)
    assert row.customer == "" and row.feature == "inbox" and row.extra["enforce"] == "inbox"


def test_update_rechecks_and_keeps_the_body_before_and_after(conn, as_user, switch):
    switch(True)
    as_user(_who("rules.edit"))
    page = _inbox_page("封胶")
    ok, _said = store.add_page(conn, page, updated_by=_WHO)
    pid = page.db_id
    old_body, old_title = page.body, page.title

    # 老版编辑器那种「存一下」：适用落到都适用、正文不动——写入口拒
    forced = replace(_row(conn, pid), feature="any")
    ok, said = store.update_page(conn, pid, forced, updated_by=_WHO)
    assert not ok and "「适用」却是「都适用」" in said and _row(conn, pid).feature == "inbox"

    edited = _row(conn, pid)
    edited.body = _body("封胶", cond="加工是中空")
    edited.title = "收件：封胶不算缺（加工是中空）"
    edited.match_terms = ()
    ok, said = store.update_page(conn, pid, edited, updated_by=_WHO)
    assert ok and said.endswith("确认之前不会拿来判缺。"), said
    assert _status(conn, pid) == "pending"
    action, kind, eid, field, old, new, note = _log(conn)[-1]
    assert (action, kind, eid, field, old, new) == (
        "kb_inbox_rule_edit", "rule", pid, "收件：封胶不算缺（加工是中空）", old_body, edited.body)
    assert note == f"仍是待确认；原标题「{old_title}」；{_WHO}"

    # 开关关上之后改不了（和新增同一句事实）
    switch(False)
    ok, said = store.update_page(conn, pid, _row(conn, pid), updated_by=_WHO)
    assert (ok, said) == (False, "没存：这家公司还没开收件规则。")

    # 一条收件规则改成写单据的规则：照常能存，那一笔也记着它原来是收件规则
    plain = _row(conn, pid)
    plain.feature, plain.title, plain.body, plain.match_terms = "format", "合同号别编", "没有就空着", ()
    ok, said = store.update_page(conn, pid, plain, updated_by=_WHO)
    assert ok and said.endswith("确认之前不会发给 AI。"), said
    assert _log(conn)[-1][:6] == ("kb_inbox_rule_edit", "rule", pid, "合同号别编", edited.body, "没有就空着")


def test_editing_a_live_inbox_rule_keeps_it_live_until_the_change_is_confirmed(conn, as_user, switch):
    """规则中心的口径：给生效的收件规则交改法，生效的那一版照旧判缺，改法等审；「改前」记的是生效的那一版。"""
    switch(True)
    as_user(_who("rules.edit"))
    rid = _insert(conn, _body("封胶"), status="confirmed", title="收件：封胶不算缺", slug="inbox-a")
    edited = _row(conn, rid)
    edited.body = _body("封胶", why="改了理由")
    ok, said = store.update_page(conn, f"rule:{rid}", edited, updated_by=_WHO)
    assert ok and said.startswith("已交上「收件：封胶不算缺」的改法"), said
    assert _status(conn, rid) == "confirmed" and _row(conn, rid).body == _body("封胶")
    action, _kind, eid, _field, old, new, note = _log(conn)[-1]
    assert (action, eid, old, new) == ("kb_inbox_rule_edit", rid, _body("封胶"), edited.body)
    assert note == f"改法待确认，生效的那一版不动；{_WHO}"


def test_importing_a_file_says_why_the_inbox_pages_stayed_out(conn, as_user, switch):
    """导入别人给的一份（`parse_export` 照收）也过写入口那一道：开关关着时那一句就是事实，不许只数成「已有同名的」。"""
    as_user(_who("rules.edit", "kb.edit"))
    page = _inbox_page("封胶")
    text = pagefile.export_text([page, Page(slug="fmt-x", title="合同号别编", body="没有就空着", feature="format",
                                            kind="rule")])
    pages, problems, _origin = pagefile.parse_export(text)
    assert not problems and [p.slug for p in pages] == ["inbox-sealant", "fmt-x"]
    kept, skipped, said = store.import_pages(conn, pages)
    assert (kept, skipped) == (1, 1)
    assert "；收件规则那几条没存：这家公司还没开收件规则" in said and "已有同名的" not in said, said


# ---------------------------------------------------------------- 确认时再核一遍

def test_confirming_rechecks_the_body_and_the_feature(conn, as_user, switch):
    switch(True)
    as_user(_who("kb.review"))
    forced = _insert(conn, _body("封胶"), feature="any", title="收件：封胶不算缺", slug="inbox-a")   # 被老版存过一下
    broken = _insert(conn, _body("封胶", action="无所谓"), title="写坏了", slug="inbox-b")              # 老版交进来的
    good = _insert(conn, _body("是否有返利"), title="收件：是否有返利不算缺", slug="inbox-c")
    said = store.set_status(conn, [forced, broken, good], "confirmed", updated_by=_WHO)
    assert said.startswith("已确认 1 条，下一轮收件核对开始生效。"), said
    assert f"「收件：封胶不算缺」（编号 {forced}）没确认：正文是收件规则，「适用」却是「都适用」。" in said
    assert f"「写坏了」（编号 {broken}）没确认：第 3 行「处理」写的是「无所谓」" in said
    assert [_status(conn, i) for i in (forced, broken, good)] == ["pending", "pending", "confirmed"]
    assert [r[:4] for r in _log(conn)] == [("kb_inbox_rule_confirm", "rule", good, "收件：是否有返利不算缺")]
    assert _log(conn)[0][6] == f"从待确认改成已确认；{_WHO}"


def test_opposite_rules_in_one_tier_are_not_confirmed(conn, as_user, switch):
    """评审第 5 条：同一档说法相反的两条原先能一条条确认，确认之后收件箱按「算缺」判，审核的人当场看不到另一条被压住。"""
    switch(True)
    as_user(_who("kb.review"))
    a = _insert(conn, _body("封胶", cond="加工是中空"), status="confirmed", title="收件：封胶不算缺（加工是中空）",
                slug="inbox-a")
    b = _insert(conn, _body("封胶", "算缺", cond="加工是中空"), title="收件：封胶算缺（加工是中空）", slug="inbox-b")
    c = _insert(conn, _body("封胶", "算缺", cond="运输是客户自提"), title="收件：封胶算缺（运输是客户自提）",
                slug="inbox-c")
    d = _insert(conn, _body("封胶", "算缺", customer="某某门窗"), title="收件：封胶算缺（某某门窗）", slug="inbox-d")
    said = store.set_status(conn, [b], "confirmed")
    assert said == (f"「收件：封胶算缺（加工是中空）」（编号 {b}）和已确认的「收件：封胶不算缺（加工是中空）」"
                    f"（编号 {a}）说法相反，这一条没确认。")
    # 同样具体、可能套在同一单上的也拦；更具体的（写了客户）不算冲突
    said = store.set_status(conn, [c, d], "confirmed")
    assert said.startswith("已确认 1 条") and f"（编号 {c}）和已确认的" in said, said
    assert [_status(conn, i) for i in (a, b, c, d)] == ["confirmed", "pending", "pending", "confirmed"]

    # 同一批选了互相说法相反的两条：两条都不确认（不按选的先后挑一条）
    e = _insert(conn, _body("是否有返利"), title="收件：是否有返利不算缺", slug="inbox-e")
    f = _insert(conn, _body("是否有返利", "算缺"), title="收件：是否有返利算缺", slug="inbox-f")
    said = store.set_status(conn, [f, e], "confirmed")
    assert said == (f"「收件：是否有返利不算缺」（编号 {e}）和「收件：是否有返利算缺」（编号 {f}）都没确认："
                    "这几条说法相反，这一次一起选了。")
    assert _status(conn, e) == _status(conn, f) == "pending"

    # 关掉过的再打开回来也要查
    g = _insert(conn, _body("封胶", "算缺", cond="加工是中空"), status="hidden", title="关掉过的", slug="inbox-g")
    assert "说法相反，这一条没确认" in store.set_status(conn, [g], "confirmed")
    assert _status(conn, g) == "hidden"
    # 被老版强转成「都适用」的已确认那条不生效，不拿它拦人
    _insert(conn, _body("胶膜颜色", "算缺"), status="confirmed", feature="any", title="强转过的", slug="inbox-h")
    h2 = _insert(conn, _body("胶膜颜色"), title="收件：胶膜颜色不算缺", slug="inbox-i")
    assert store.set_status(conn, [h2], "confirmed").startswith("已确认 1 条")


def test_reopening_needs_the_review_permission_and_says_when_it_takes_effect(conn, as_user, switch):
    """打开 = 那一条重新管收件箱（重新发给模型的同理），要「审核确认」；关掉只要「维护 AI 规则」。"""
    switch(True)
    as_user(_who("rules.edit"))
    rid = _insert(conn, _body("封胶"), status="confirmed", title="收件：封胶不算缺", slug="inbox-a")
    assert store.set_status(conn, [rid], "hidden") == "已关掉 1 条，下一轮收件核对开始生效。"
    said = store.set_status(conn, [rid], "confirmed")
    assert "没有重新打开" in said and _status(conn, rid) == "hidden", said
    as_user(_who("kb.review"))
    assert store.set_status(conn, [rid], "confirmed") == "已重新打开 1 条，下一轮收件核对开始生效。"
    assert _status(conn, rid) == "confirmed"
    assert _log(conn)[-1][0] == "kb_inbox_rule_confirm" and _log(conn)[-1][6] == "从已关掉改成已确认"


# ---------------------------------------------------------------- 二选一

def test_pick_one_never_keeps_an_inbox_rule_over_another_kind_of_rule(conn, as_user, switch):
    switch(True)
    as_user(_who("kb.review"))
    inbox = _insert(conn, _body("封胶"), title="收件：封胶不算缺", slug="inbox-a")
    fmt = Page(slug="", title="封胶写全称", body="封胶写成黑色结构胶", feature="format", kind="rule",
               status="confirmed")
    ok, _said = store.add_page(conn, fmt)
    assert ok and _status(conn, fmt.db_id) == "confirmed"
    before = _log(conn)

    ok, said = store.resolve_conflict(conn, _row(conn, inbox), _row(conn, fmt.db_id), updated_by=_WHO)
    assert (ok, said) == (False, "收件规则只管收件箱，留它关掉一条写单据或对话的规则不对，没有改。")
    shipped = next(p for p in sources.load_shipped()[0] if p.kind == "rule")
    ok, said = store.resolve_conflict(conn, _row(conn, inbox), shipped, updated_by=_WHO)
    assert not ok and "收件规则只管收件箱" in said
    assert [_status(conn, i) for i in (inbox, fmt.db_id)] == ["pending", "confirmed"]
    assert _count(conn) == 2 and _log(conn) == before, "随包那条也没被一行「已关掉」盖住"
    ok, said = store.merge_pair(conn, _row(conn, fmt.db_id), _row(conn, inbox), "合并", "合并稿", updated_by=_WHO)
    assert (ok, said) == (False, "收件规则不用合并稿，没有改。")

    # 反过来：留写单据的规则、驳回收件规则的提议照常
    ok, said = store.resolve_conflict(conn, _row(conn, fmt.db_id), _row(conn, inbox), updated_by=_WHO)
    assert ok and "「收件：封胶不算缺」驳回了" in said, said
    assert said.endswith("下一次装配与下一轮收件核对开始生效。"), said
    assert _row(conn, inbox) is None and _log(conn)[-1][0] == store.REJECT_ACTION


def test_pick_one_between_inbox_rules_logs_both_and_rechecks_the_kept_one(conn, as_user, switch):
    switch(True)
    as_user(_who("kb.review"))
    a = _insert(conn, _body("封胶", cond="加工是中空"), status="confirmed", title="收件：封胶不算缺（加工是中空）",
                slug="inbox-a")
    b = _insert(conn, _body("封胶", "算缺", cond="加工是中空"), title="收件：封胶算缺（加工是中空）", slug="inbox-b")
    ok, said = store.resolve_conflict(conn, _row(conn, b), _row(conn, a), updated_by=_WHO)
    assert ok and said == ("「收件：封胶算缺（加工是中空）」确认了，「收件：封胶不算缺（加工是中空）」关掉了，"
                           "下一轮收件核对开始生效。"), said
    assert (_status(conn, a), _status(conn, b)) == ("hidden", "confirmed")
    got = {r[0]: (r[2], r[6]) for r in _log(conn)}
    assert got["kb_inbox_rule_hide"] == (a, f"从已确认改成已关掉；二选一留下「收件：封胶算缺（加工是中空）」；{_WHO}")
    assert got["kb_inbox_rule_confirm"] == (b, f"从待确认改成已确认；二选一不要「收件：封胶不算缺（加工是中空）」；{_WHO}")

    # 留下的那条还和第三条已确认的说法相反：不要的那条照关，留下的那条不确认、点名是谁
    c = _insert(conn, _body("飞边", cond="加工是中空"), status="confirmed", title="收件：飞边不算缺（加工是中空）",
                slug="inbox-c")
    d = _insert(conn, _body("飞边", "算缺", cond="运输是客户自提"), title="收件：飞边算缺（运输是客户自提）",
                slug="inbox-d")
    e = _insert(conn, _body("飞边", "算缺", cond="加工是中空"), status="confirmed", title="收件：飞边算缺（加工是中空）",
                slug="inbox-e")
    ok, said = store.resolve_conflict(conn, _row(conn, d), _row(conn, e), updated_by=_WHO)
    assert ok and (f"「收件：飞边算缺（运输是客户自提）」（编号 {d}）和已确认的「收件：飞边不算缺（加工是中空）」"
                   f"（编号 {c}）说法相反，这一条没确认") in said, said
    assert said.startswith("「收件：飞边算缺（加工是中空）」关掉了，"), said
    assert (_status(conn, c), _status(conn, d), _status(conn, e)) == ("confirmed", "pending", "hidden")


# ---------------------------------------------------------------- 永远不进提示词

def _never_prompted_pages() -> list[Page]:
    def p(pid, **kw):
        base = dict(slug=f"s{pid}", title=f"页{pid}", body="写法规矩", kind="rule", status="confirmed", source="db",
                    id=f"rule:{pid}", db_id=pid)
        base.update(kw)
        return Page(**base)

    return [
        p(1, title="收件：封胶不算缺", body=_body("封胶"), feature="inbox", match_terms=(INBOX_SENTINEL,)),
        p(2, title="被老版存过一下", body=_body("胶膜颜色"), feature="any"),               # 命中词也被清掉了
        p(3, title="只剩那个记号", feature="any", match_terms=(INBOX_SENTINEL,)),
        p(4, title="适用写着收件核对的知识页", body="说明", feature="inbox", kind="doc", id="db:4"),
        p(5, title="合同号别编", body="没有就空着", feature="any"),
    ]


@pytest.mark.parametrize("ctx", [
    A.Context(feature="chat", owner=""), A.Context(feature="chat", mode="maintenance", owner=""),
    A.Context(feature="format", layout="contract", owner=""), A.Context(feature="check", owner=""),
    A.Context(feature="scan", owner=""), A.Context(feature="inbox", owner=""),
])
def test_assemble_never_carries_an_inbox_rule(ctx):
    probe = f"{INBOX_SENTINEL} 收件规则 封胶 胶膜颜色 说明"
    got = A.assemble(replace(ctx, text_probe=probe), pages=_never_prompted_pages())
    assert got.rules + got.included == ["rule:5"], (got.rules, got.included)
    assert policy.HEADER not in got.text and "收件：" not in got.text


def test_assemble_through_the_database_leaves_inbox_rules_out(conn, as_user):
    as_user(_who())
    rid = _insert(conn, _body("封胶"), status="confirmed", title="收件：封胶不算缺", slug="inbox-a")
    forced = _insert(conn, _body("胶膜颜色"), status="confirmed", feature="any", title="被老版存过", slug="inbox-b")
    plain = _insert(conn, "没有就空着", status="confirmed", feature="any", title="合同号别编", slug="plain")
    for ctx in (A.Context(feature="chat", mode="maintenance", owner=""),
                A.Context(feature="format", layout="contract", owner="")):
        got = A.assemble(ctx, conn=conn)
        assert f"rule:{plain}" in got.rules and f"rule:{rid}" not in got.rules and f"rule:{forced}" not in got.rules
        assert policy.HEADER not in got.text


def test_knowledge_files_do_not_take_inbox_rules():
    text = ("文件头\n\n"
            "## inbox-a 收件：封胶不算缺\n- 适用：收件核对\n- 类型：规矩\n" + _body("封胶") + "\n\n"
            "## inbox-b 被改成都适用的\n- 适用：都适用\n- 类型：规矩\n" + _body("胶膜颜色") + "\n\n"
            "## inbox-c 适用写着收件核对的知识页\n- 适用：收件核对\n- 类型：制度文档\n说明\n\n"
            "## note-a 正文碰巧以这四个字开头的知识页\n- 适用：对话\n- 类型：制度文档\n收件规则这件事由营运部定。\n\n"
            "## plain 合同号别编\n- 适用：转格式\n- 类型：规矩\n没有就空着\n")
    for source in ("shipped", "local"):
        pages, problems = pagefile.parse(text, source=source, file_label="t")
        assert [p.slug for p in pages] == ["note-a", "plain"], source
        assert problems == [f"t ## {slug}：收件核对的规则只认公司库里的，这一页没接进去"
                            for slug in ("inbox-a", "inbox-b", "inbox-c")]
    # 别人导出给你的那一份照收（来源是公司库），交给 store 写入口那道闸
    pages, problems, _origin = pagefile.parse_export(text)
    assert [p.slug for p in pages] == ["inbox-a", "inbox-b", "inbox-c", "note-a", "plain"] and not problems


def test_a_local_knowledge_file_with_an_inbox_rule_is_named():
    from bll import config as cfg

    path = cfg.user_config_dir() / "prompt_knowledge_mine.md"
    path.write_text("## inbox-a 收件：封胶不算缺\n- 适用：收件核对\n- 类型：规矩\n" + _body("封胶") + "\n",
                    encoding="utf-8")
    pages, problems = sources.load_shipped()
    assert not any(p.slug == "inbox-a" for p in pages)
    assert "本机数据盘上的 mine ## inbox-a：收件核对的规则只认公司库里的，这一页没接进去" in problems


# ---------------------------------------------------------------- 审计

def test_every_move_of_an_inbox_rule_leaves_a_change_log_row(conn, as_user, switch):
    switch(True)
    as_user(_who("rules.edit", "kb.review"))
    page = _inbox_page("封胶")
    ok, _said = store.add_page(conn, page, updated_by=_WHO, order_id=42)
    pid = page.db_id
    for status in ("confirmed", "hidden", "confirmed", "hidden"):
        store.set_status(conn, [pid], status, updated_by=_WHO)
    store.delete_pages(conn, [pid], updated_by=_WHO)
    rows = _log(conn)
    assert [r[0] for r in rows] == ["kb_inbox_rule_add", "kb_inbox_rule_confirm", "kb_inbox_rule_hide",
                                    "kb_inbox_rule_confirm", "kb_inbox_rule_hide", "kb_inbox_rule_delete"]
    assert all(r[1:4] == ("rule", pid, page.title) and r[5] == page.body for r in rows)
    assert [r[6] for r in rows[1:]] == [f"从待确认改成已确认；{_WHO}", f"从已确认改成已关掉；{_WHO}",
                                        f"从已关掉改成已确认；{_WHO}", f"从已确认改成已关掉；{_WHO}",
                                        f"删掉时已关掉；{_WHO}"]
    assert not [r for r in rows if any(0x2190 <= ord(ch) <= 0x21FF for ch in r[6])], \
        "备注在「更改记录」里上屏，不用箭头（铁律 5）"
    # 交上来的那一笔挂在那一单上：那一单的更改记录里看得见
    mine = changelog.list_changes(conn, order_id=42)
    assert [r["action"] for r in mine] == ["kb_inbox_rule_add"] and mine[0]["text"].startswith("新增收件规则，")
    # 驳回待确认的收件规则：同别的规则提议记 kb_rule_reject（正文留着）
    other = _inbox_page("是否有返利")
    store.add_page(conn, other, updated_by=_WHO)
    store.reject_pending(conn, [other.db_id], updated_by=_WHO)
    assert _log(conn)[-1][0] == store.REJECT_ACTION and _log(conn)[-1][5] == other.body
    # 删掉一条还没生效过的收件规则：同样记驳回（收件箱按它说「交上去的规则被驳回了」）
    third = _inbox_page("胶膜颜色")
    store.add_page(conn, third, updated_by=_WHO)
    store.delete_pages(conn, [third.db_id], updated_by=_WHO)
    assert _log(conn)[-1][0] == store.REJECT_ACTION and _log(conn)[-1][5] == third.body
    # 不是收件规则的规则改状态不另记（照旧）
    plain = Page(slug="", title="合同号别编", body="没有就空着", feature="format", kind="rule", status="pending")
    store.add_page(conn, plain)
    n = len(_log(conn))
    store.set_status(conn, [plain.db_id], "confirmed")
    assert len(_log(conn)) == n
    # 每一行的动作、实体都是中文
    for row in changelog.list_changes(conn):
        assert row["action_zh"] != row["action"] and row["entity_zh"] != row["entity_kind"], row


def test_new_actions_have_chinese_names():
    # 收件箱这一单的两种人工判断照旧记 inbox_answer（2026-10-04 复核，老客户端认得的那一个），不在这里
    codes = [*store.INBOX_ACTIONS.values(), store.REJECT_ACTION]
    for code in codes:
        assert changelog.ACTION_ZH.get(code, code) != code, code
    assert len({changelog.ACTION_ZH[c] for c in codes}) == len(codes), "中文名不许撞"
    assert changelog.ENTITY_ZH["knowledge_page"] == "知识库条目", "搬家之前记下的那几笔照旧翻得出"
    assert changelog.ENTITY_ZH["rule"] == "规则"


def test_the_proposal_line_records_who_when_and_which_order(conn, as_user, switch):
    switch(True)
    as_user(_who())
    rule, _bad = policy.parse_body(_body("封胶", why="本厂一律黑色结构胶"))
    page = policy.make_page(rule, updated_by=_WHO, order="JX260904001", at="2026-10-04 10:30")
    line = "提议：李群（czlq） 2026-10-04 10:30（从 JX260904001 那一单）"
    assert page.body.endswith(f"理由：本厂一律黑色结构胶\n{line}")
    back, bad = policy.parse_body(page.body)
    assert not bad and back.reason == f"本厂一律黑色结构胶\n{line}"
    assert policy.make_page(back, updated_by=_WHO, order="JX260904001").body.count("提议：") == 1, "拼两遍不会出两行"
    ok, said = store.add_page(conn, page, updated_by=_WHO, order_id=7)
    assert ok, said
    assert conn.execute("SELECT body FROM rule_versions").fetchone()[0].endswith(line)
    assert re.fullmatch(r"提议：张浩雨（czzhy） \d{4}-\d{2}-\d{2} \d{2}:\d{2}", policy.proposal_line("张浩雨（czzhy）"))
    assert policy.proposal_line("", "JX1", "2026-10-04 10:30") == "提议：本机 2026-10-04 10:30（从 JX1 那一单）"
    assert "提议" not in policy.make_page(rule).body, "不是交规则（没给谁、没给单）就不接这一行"


# ---------------------------------------------------------------- 保存提醒

def test_lint_keeps_model_side_reminders_off_inbox_rules_and_asks_for_a_reason():
    noisy = _inbox_page("封胶", why="照第三条，合计 93395.15 元")
    forced = replace(noisy, feature="any")
    assert lint.lint_pages([noisy, forced]) == []
    bare = _inbox_page("封胶", why="")
    notes = lint.lint_pages([bare])
    assert [n.what for n in notes] == ["没写理由，审核的人看不出这一项为什么这样判"]
    assert "没写理由" in lint.say(notes)
    # 程序接在理由末尾的「提议：谁 时间（从哪一单）」那一行不算理由
    rule, _bad = policy.parse_body(bare.body)
    proposed = policy.make_page(rule, updated_by=_WHO, order="JX1", at="2026-10-04 10:30")
    assert "提议：" in proposed.body and len(lint.lint_pages([proposed])) == 1
    # 对照：同样的话写在转格式的规则里照旧提醒
    assert lint.lint_pages([Page(slug="f", title="f", body="照第三条，合计 93395.15 元", feature="format",
                                 kind="rule")])


# ---------------------------------------------------------------- 对话

def test_chat_neither_proposes_nor_rewrites_inbox_rules(conn, as_user, switch):
    switch(True)
    as_user(_who("rules.edit", "kb.edit", "kb.review"))
    # 规则不再有命中词（2026-10-08），对话里认收件规则看「适用」与正文首行
    for args in ({"title": "封胶不算缺", "body": _body("封胶"), "feature": "inbox"},
                 {"title": "封胶不算缺", "body": _body("封胶"), "feature": "any"}):       # 正文首行就认得出
        said = kb_tools.skill_propose(conn, args)
        assert said.startswith("没有记下：收件核对的规则不从对话里交——"), said
    assert kb_tools.kb_page_propose(conn, {"title": "t", "body": "b", "feature": "inbox"}).startswith("没有记下")
    assert _count(conn) == 0
    assert int(conn.execute("SELECT COUNT(*) FROM knowledge_pages").fetchone()[0]) == 0

    rid = _insert(conn, _body("封胶"), title="收件：封胶不算缺", slug="inbox-a")
    said = kb_tools.skill_update(conn, {"id": rid, "body": _body("封胶", customer="某某门窗")})
    assert said.startswith("没有改：收件核对的规则不从对话里改——"), said
    # 公司知识那个工具根本够不着规则（规则在规则中心，不在 knowledge_pages）
    assert kb_tools.kb_page_update(conn, {"id": rid, "title": "新标题"}) == f"没有编号为 {rid} 的页。"
    assert _row(conn, rid).body == _body("封胶") and _row(conn, rid).title == "收件：封胶不算缺"
    # 把一条普通规则改成收件规则也不行
    plain = Page(slug="", title="合同号别编", body="没有就空着", feature="format", kind="rule", status="pending")
    store.add_page(conn, plain)
    assert kb_tools.skill_update(conn, {"id": plain.db_id, "feature": "inbox"}).startswith("没有改")
    assert _row(conn, plain.db_id).feature == "format"
    # 工具说明里也写着
    assert "收件规则" in tools.TOOLS["skill_propose"].description
    assert "inbox" in tools.TOOLS["skill_propose"].parameters["properties"]["feature"]["description"]
    assert "inbox" in tools.TOOLS["skill_list"].parameters["properties"]["feature"]["description"]


def test_skill_list_marks_inbox_rules_and_filters_them_strictly(conn, as_user):
    as_user(_who())
    _insert(conn, _body("封胶"), title="收件：封胶不算缺", slug="inbox-a")
    _insert(conn, _body("胶膜颜色"), feature="any", title="被老版存过", slug="inbox-b")
    store.add_page(conn, Page(slug="", title="合同号别编", body="没有就空着", feature="any", kind="rule",
                              status="pending"))
    inbox = json.loads(kb_tools.skill_list(conn, {"feature": "inbox"}))
    assert sorted(r["title"] for r in inbox["rules"]) == ["收件：封胶不算缺", "被老版存过"], "都适用的那些不列"
    assert all(r["feature"] == "收件核对（收件规则，程序判缺用，不发给 AI）" for r in inbox["rules"])
    fmt = [r["title"] for r in json.loads(kb_tools.skill_list(conn, {"feature": "format"}))["rules"]]
    assert "合同号别编" in fmt and "收件：封胶不算缺" not in fmt and "被老版存过" not in fmt
    every = {r["title"]: r["feature"] for r in json.loads(kb_tools.skill_list(conn, {}))["rules"]}
    assert every["收件：封胶不算缺"].startswith("收件核对（") and every["合同号别编"] == "都适用"


def test_skill_confirm_runs_inbox_rules_through_the_store_gates(conn, as_user, switch):
    switch(True)
    as_user(_who("kb.review"))
    a = _insert(conn, _body("封胶"), status="confirmed", title="收件：封胶不算缺", slug="inbox-a")
    b = _insert(conn, _body("封胶", "算缺"), title="收件：封胶算缺", slug="inbox-b")
    c = _insert(conn, _body("是否有返利"), title="收件：是否有返利不算缺", slug="inbox-c")
    store.add_page(conn, Page(slug="", title="合同号别编", body="没有就空着", feature="format", kind="rule",
                              status="pending"))                      # 体检那一批里有一条没查过的
    said = kb_tools.skill_confirm(conn, {"ids": [b]})
    assert (f"「收件：封胶算缺」（编号 {b}）和已确认的「收件：封胶不算缺」（编号 {a}）说法相反" in said
            and "还没让 AI 体检过" not in said), said
    said = kb_tools.skill_confirm(conn, {"ids": [c]})
    assert said == "已确认 1 条，下一轮收件核对开始生效。", "收件规则不在体检那一批里，不说「还没体检过」"
    assert (_status(conn, b), _status(conn, c)) == ("pending", "confirmed")
