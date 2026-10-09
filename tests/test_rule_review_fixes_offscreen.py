# -*- coding: utf-8 -*-
"""知识库「AI 规矩 / 公司知识」页签那一侧的复核修补（2026-10-04，离屏；每条一个修之前红的用例）。

锁住的（`activity/knowledge_pages_panel.py` / `activity/dict_activity.py`）：
- 编辑区摆着的那一条被眼前的筛选筛掉之后再存一次：slug 与来历照摆进来时那一份（原先按标题另起 slug、来历清空，
  随包改法离开 S 那个位置，版本那道闸也认不出它，确认之后两种写法一起生效）；
- 「适用」换成收件核对再换回来：锁住的那几格照换进去之前的值摆回去（原先清空，存一次范围就悄悄变宽）；
- 二选一留下的 S-2（老客户端留下的）右键给「退回随程序发的 / 连随程序发的一起关」，关掉缺省退回随包那条；
- 文件那一行再改一遍不另存 -2（待确认的库行不再盖住它之后，它一直摆着）；
- 「驳回选中」那一扇写「确认驳回」「驳回」，取消了就什么都不动；没选、只选了文件里的照实说；
- 二选一那两颗键有对象名（键上是数据，铁律 12 那道运行时扫描登记得了）；
- 保存收件规则时点名客户资料与订单里都找不到的客户。
库是临时 SQLite（`db.default_db_path` 钉到它上面），零模型。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402
from tests import probes_shell as ps  # noqa: E402
from tests.probes_pages import refresh_pages, refresh_skills  # noqa: E402

_app = QApplication.instance() or QApplication([])

S = "fmt-product-config-full-name"
T = "玻璃配置写全称，不照抄简写"
SHIPPED_ID = f"shipped:rules/{S}"
MOVED = "从张浩雨（czzhy） 这台电脑上的转换规则迁来（旧 common 节第三条）"


@pytest.fixture
def page(monkeypatch, tmp_path):
    from activity import knowledge_pages_panel as panel_mod
    from activity.dict_activity import DictActivity
    from bll.knowledge import conflicts
    from bll.store import db

    monkeypatch.setattr(db, "default_db_path", lambda: tmp_path / "erpf.db")
    monkeypatch.setattr(panel_mod.PagesPanel, "_conflict_threads", False)
    monkeypatch.setattr(conflicts, "check", lambda pending, existing, **_k: conflicts.Report(
        ok=True, checked=[p.id for p in pending]))
    p = DictActivity()
    p._exec_dialogs = False            # noqa: SLF001
    p._confirm_dialogs = False         # noqa: SLF001
    yield p
    p.deleteLater()


@pytest.fixture
def inbox_switch(monkeypatch):
    """按公司下发的收件规则开关（本厂资料 company.yaml 的 `inbox.rules_enabled`）。"""
    from bll import company
    from bll.inbox import policy

    policy.reset_cache()

    def use(on: bool) -> None:
        monkeypatch.setattr(company, "load_company_config", lambda: {"inbox": {"rules_enabled": on}})

    use(False)
    yield use
    policy.reset_cache()


def _as(monkeypatch, *granted) -> None:
    from bll.auth import caps
    from bll.auth.service import Identity

    ident = Identity("czlq", "basic", "cloud", "jxqc", caps=tuple(granted))
    monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)


def _db():
    from bll.store import db

    return db.connect()


def _add(slug, title, body, *, status="pending", source_ref="", layout="forms", customer="", terms=(),
         priority=2) -> int:
    from bll.knowledge import store
    from bll.knowledge.model import Page

    conn = _db()
    try:
        p = Page(slug=slug, title=title, body=body, feature="format", layout=layout, kind="rule",
                 status="pending", source="db", source_ref=source_ref, customer=customer,
                 match_terms=tuple(terms), priority=priority)
        ok, said = store.add_page(conn, p, updated_by="测试")
        assert ok, said
        if status != "pending":
            conn.execute("UPDATE knowledge_pages SET status = ? WHERE id = ?", (status, p.db_id))
            conn.commit()
        return p.db_id
    finally:
        conn.close()


def _row(pid):
    from bll.knowledge import store

    conn = _db()
    try:
        got = conn.execute("SELECT * FROM knowledge_pages WHERE id = ?", (pid,)).fetchone()
        return store.row_to_page(got) if got is not None else None
    finally:
        conn.close()


def _live() -> list:
    from bll.knowledge import sources, store

    conn = _db()
    try:
        shipped, _ = sources.load_shipped()
        db_pages, _ = store.load_for_prompt(conn, "")
        return sorted(p.id for p in sources.merge(shipped, db_pages) if p.slug == S or p.slug.startswith(S + "-"))
    finally:
        conn.close()


def _select(panel, pred) -> int:
    """点一下那一行（先清掉选中：点在已经选中的那一行上不换选中，编辑区就不重摆）。"""
    i = next(i for i, p in enumerate(panel.rows) if pred(p))
    panel.table.clearSelection()
    panel.table.selectRow(i)
    return i


# ======================================================================= 被筛掉之后再存一次

def test_saving_twice_under_a_filter_keeps_the_slug_and_the_origin(page) -> None:
    """「状态」筛着「已确认」、改一条迁来的已确认随包改法：第一次存完它退回待确认、从列表里消失（编辑区还摆着它）；
    再改一个字再存——原先在列表里找不到那一行，slug 换成按标题生的、来历清空，确认之后随包原条和它一起生效。"""
    from activity.knowledge_pages_panel import _pick
    from bll.knowledge import store

    eight = _add(S, T, "补 mm、钢写成钢化。", status="confirmed", source_ref=MOVED)
    refresh_skills(page)
    panel = page._rules                                                              # noqa: SLF001
    _pick(panel.status, "confirmed")
    _select(panel, lambda p: p.db_id == eight)
    panel.body.setPlainText("补 mm、钢写成钢化，夹胶写全。")
    panel.save()
    assert not any(p.db_id == eight for p in panel.rows), "退回待确认之后被「已确认」筛掉了"
    panel.body.setPlainText("补 mm、钢写成钢化，夹胶要写全。")
    panel.save()
    row = _row(eight)
    assert (row.slug, row.source_ref, row.status) == (S, MOVED, "pending"), (row.slug, row.source_ref)
    conn = _db()
    try:
        assert store.set_status(conn, [eight], "confirmed").startswith("已确认 1 页")
    finally:
        conn.close()
    assert _live() == [f"db:{eight}"], "它盖住随包那一条，不是两种写法一起生效"


def test_a_filtered_out_second_version_still_cannot_escape_the_version_gate(page) -> None:
    """#8 已确认、第二台的 S-2 待确认：选中 S-2、换到「已确认」筛选（它被筛掉）再存——原先 slug 换掉，版本闸放行，两条一起生效。"""
    from activity.knowledge_pages_panel import _pick
    from bll.knowledge import store

    _eight = _add(S, T, "补 mm、钢写成钢化。", status="confirmed")
    two = _add(S, T, "照原件原样抄。")
    refresh_skills(page)
    panel = page._rules                                                              # noqa: SLF001
    _select(panel, lambda p: p.db_id == two)
    _pick(panel.status, "confirmed")
    panel.body.setPlainText("照原件原样抄，不补 mm。")
    panel.save()
    assert _row(two).slug == f"{S}-2"
    conn = _db()
    try:
        said = store.set_status(conn, [two], "confirmed")
    finally:
        conn.close()
    assert "没确认" in said and not said.startswith("已确认"), said


# ======================================================================= 「适用」换过去再换回来

def test_flipping_the_feature_to_inbox_and_back_keeps_the_scope(page, inbox_switch) -> None:
    from activity.knowledge_pages_panel import _pick

    inbox_switch(True)
    rid = _add("fmt-x", "精磨四边写法", "写精磨四边。", status="confirmed", layout="contract",
               customer="某某门窗", terms=("精磨", "四边"), priority=3)
    refresh_skills(page)
    panel = page._rules                                                              # noqa: SLF001
    _select(panel, lambda p: p.db_id == rid)

    def scope():
        return (panel.layout_combo.currentData(), panel.priority.currentData(), panel.customer.text(),
                panel.terms.text())

    before = scope()
    # 2026-10-08 规则弃用客户与命中词：存进来时就清掉了，只剩版式与级别要照原样摆回去
    assert before == ("contract", 3, "", "")
    _pick(panel.feature, "inbox")
    assert scope() == ("any", 2, "", ""), "收件核对时那几格摆缺省"
    _pick(panel.feature, "format")
    assert scope() == before, "换回来照原样摆回去"
    panel.save()
    row = _row(rid)
    assert (row.layout, row.priority, row.customer, row.match_terms) == ("contract", 3, "", ())


# ======================================================================= 老客户端留下的 S-2：右键与关掉

def test_the_right_click_offers_both_ways_on_a_kept_suffixed_edit(page) -> None:
    first = _add(S, T, "补 mm、钢写成钢化。", status="hidden")
    second = _add(S, T, "照原件原样抄，不补 mm。", status="confirmed")
    pending = _add(S, T, "第三种写法。")
    assert _row(second).slug == f"{S}-2" and _row(pending).slug == f"{S}-3"
    refresh_skills(page)
    panel = page._rules                                                              # noqa: SLF001

    def extra(pid) -> list:
        i = next(i for i, p in enumerate(panel.rows) if p.db_id == pid)
        menu = QMenu()
        try:
            panel._menu_extra(menu, [panel.row_dict(i)])                             # noqa: SLF001
            return [a.text() for a in menu.actions() if a.text()]
        finally:
            menu.deleteLater()

    assert extra(second) == ["退回随程序发的", "连随程序发的一起关"]
    assert extra(pending) == [], "待确认的 S-数字 关掉碰不到随包那一条"
    _select(panel, lambda p: p.db_id == second)
    panel.hide_selected()
    assert f"退回了待确认，随程序发的「{T}」重新生效" in panel.hint.text(), panel.hint.text()
    assert _live() == [SHIPPED_ID]
    assert any(p.source == "shipped" and p.slug == S for p in panel.rows), "随包那一行回到列表里"
    assert _row(first).status == "hidden"


# ======================================================================= 文件那一行再改一遍

def test_editing_the_file_row_again_does_not_store_a_second_copy(page) -> None:
    from bll import config

    path = config.user_config_dir() / "prompt_knowledge_本厂客户.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("## stamp-names 某客户：红章上的字样与全称\n- 适用：转格式\n- 类型：客户档案\n"
                    "章上认出某个简称的，需方写全称。\n", encoding="utf-8")
    refresh_pages(page)
    panel = page._pages                                                              # noqa: SLF001
    _select(panel, lambda p: p.slug == "stamp-names" and p.source == "local")
    panel.body.setPlainText("需方写全称甲。")
    panel.save()
    refresh_pages(page)
    assert [(p.source, p.status) for p in panel.rows if p.slug.startswith("stamp-names")] == [
        ("local", "confirmed"), ("db", "pending")]
    first = next(p.db_id for p in panel.rows if p.source == "db")
    _select(panel, lambda p: p.slug == "stamp-names" and p.source == "local")      # 又点了文件那一行
    panel.body.setPlainText("需方写全称乙。")
    panel.save()
    said = panel.hint.text()
    assert said.startswith("「某客户：红章上的字样与全称」没存：同一个位置上已经有一条待确认的改法"), said
    assert f"（编号 {first}）" in said
    conn = _db()
    try:
        rows = conn.execute("SELECT slug, body FROM knowledge_pages").fetchall()
    finally:
        conn.close()
    assert [tuple(r) for r in rows] == [("stamp-names", "需方写全称甲。")]


# ======================================================================= 驳回那一扇

def test_the_reject_window_says_reject_and_cancelling_changes_nothing(page, monkeypatch) -> None:
    from activity import knowledge_pages_panel as panel_mod

    monkeypatch.setattr(panel_mod.PagesPanel, "_conflict_threads", False)
    rid = _add("r1", "合同号别编", "没有就填 null。")
    _as(monkeypatch, "kb.review")                                     # 只有审核：「删除选中」对他是灰的
    page._confirm_dialogs = True                                                     # noqa: SLF001
    refresh_skills(page)
    panel = page._rules                                                              # noqa: SLF001
    assert panel.reject_btn.isEnabled() and not panel.delete_btn.isEnabled()
    panel.table.clearSelection()
    panel.reject_selected()
    assert panel.hint.text() == "没有选中规则。"
    _select(panel, lambda p: p.db_id is None)
    panel.reject_selected()
    assert panel.hint.text() == "随程序发的 1 条不是提议。"
    _select(panel, lambda p: p.db_id == rid)
    panel.reject_selected()                                          # 不 exec：等于人点了「取消」
    dlg = page._last_confirm                                                         # noqa: SLF001
    assert dlg is not None and dlg.windowTitle() == "确认驳回" and dlg._ok.text() == "驳回"   # noqa: SLF001
    assert ps.body_text(dlg) == "驳回选中的 1 条提议？驳回后不可恢复。"
    assert _row(rid) is not None, "没点「驳回」就不该驳回"


# ======================================================================= 二选一那两颗键：对象名

def test_the_pick_buttons_carry_object_names_the_rule12_scan_can_register(page, monkeypatch) -> None:
    from bll.knowledge import conflicts
    from tests import hint_allowlist as allow
    from tests.test_no_hints_ui import runtime_offenders

    a = _add("ca", "合同：加工要求怎么排", "按工序排。")
    b = _add("cb", "合同：加工要求另一种排法", "按面积排。")

    def fake_check(pending, existing, **_kw):
        return conflicts.Report(ok=True, checked=[p.id for p in pending], conflicts=[
            conflicts.Conflict(f"db:{a}", f"db:{b}", "矛盾", "两条说法相反")])

    monkeypatch.setattr(conflicts, "check", fake_check)
    refresh_skills(page)
    panel = page._rules                                                              # noqa: SLF001
    _select(panel, lambda p: p.db_id == a)
    assert not panel.conflict_box.isHidden()
    assert panel.keep_a_btn.text() == f"留「合同：加工要求怎么排」#{a}"
    assert (panel.keep_a_btn.objectName(), panel.keep_b_btn.objectName()) == ("dictRuleKeepA", "dictRuleKeepB")
    for name in ("dictRuleKeepA", "dictRuleKeepB"):
        monkeypatch.setitem(allow.DATA_LABELS, name, "二选一那两颗键：留哪一条（规则标题 + 编号，数据）")
    offenders = [o for o in runtime_offenders(panel, "AI 规矩") if "留「" in o]
    assert offenders == [], offenders


# ======================================================================= 保存收件规则时点名找不到的客户

def test_saving_an_inbox_rule_names_customers_nobody_knows(page, inbox_switch) -> None:
    from activity.knowledge_pages_panel import _pick
    from bll.inbox import policy

    inbox_switch(True)
    refresh_skills(page)
    panel = page._rules                                                              # noqa: SLF001
    panel.new_page()
    _pick(panel.feature, "inbox")
    rule = policy.InboxRule(item="sealant", action=policy.EXCUSE, customers=("谁都不认识的门窗",),
                            reason="这家一律黑胶")
    panel.body.setPlainText(policy.format_body(rule))
    panel.save()
    said = panel.hint.text()
    assert "确认之前不会拿来判缺" in said and "规则里的客户「谁都不认识的门窗」在客户资料和订单里都找不到。" in said, said
