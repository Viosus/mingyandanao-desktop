# -*- coding: utf-8 -*-
"""规则冲突对照窗（2026-10-12 用户：「需要有一个办法搞清楚AI规则之间的冲突具体在哪里，可以有一个小窗口，左边放原文，
右边放和其起冲突的规则，让用户可以对照着改」；保存拍板「有审核权限就存即生效」）。

钉住的：
- 冲突框里多一颗「对照着改」，点了开对照窗：左 = 选中的这一条、右 = 和它冲突的那一条，顶上一行是那句理由；
- 打架的那一句（体检逐字摘的）在两边都标亮，改着字改没了就不标；
- 和几条冲突就能在右栏顶上换着看；护栏那一栏只读、没有保存键、不给二选一；
- 有审核权限的人在窗里改了存下：当场生效，体检重跑后这一对不再打架，窗里写「这一对没有再查出冲突。」；
  没有审核权限的照旧存成待确认。
模型全是假的（`audit.run` 打桩，按「这一批里还有没有这两条」回结果，同真体检重跑），库是临时 SQLite。
"""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.knowledge.model import Page  # noqa: E402
from tests.probes_pages import refresh_skills  # noqa: E402

_app = QApplication.instance() or QApplication([])

SHIPPED_SLUG = "fmt-date-style"
LEFT_QUOTE = "点隔开"
RIGHT_QUOTE = "绝不用今天顶替"           # 随包「日期写法」那一条 2026-12-08 删成一句之后还在的半句


def _who(*granted, username="czzhy"):
    return Identity(username, "basic", "cloud", "jxqc", caps=tuple(granted))


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: ident.username)
    return use


@pytest.fixture
def ui_db(monkeypatch, tmp_path):
    from activity import knowledge_pages_panel as panel_mod
    from bll.store import db

    real_connect = db.connect
    path = tmp_path / "rules_conflict_window.db"
    monkeypatch.setattr(db, "connect", lambda *_a, **_k: real_connect(path))
    monkeypatch.setattr(panel_mod.PagesPanel, "_conflict_threads", False)
    monkeypatch.setattr(panel_mod.PagesPanel, "_judge_threads", False)
    return db.connect


def _shipped(connect):
    """右边那一条：照随程序发的「日期写法」抄一条公司库里已确认的本厂规则。2026-10-12 起随程序发的是程序规则、
    不进体检（本厂规则和它说法不一样是允许的），对照窗右边只会是本厂规则或护栏。"""
    from bll.knowledge.sources import load_shipped
    from bll.rules import store
    from tests.rules_fixtures import insert_rule

    pages, _bad = load_shipped()
    src = next(p for p in pages if p.slug == SHIPPED_SLUG)
    c = connect()
    try:
        rid = insert_rule(c, src.body, feature="format", layout="forms", title=src.title, slug="co-date-style")
        return store.page_of(c, f"rule:{rid}")
    finally:
        c.close()


def _propose(connect, title="日期写成 2026.09.18", body="日期照原件写成 2026.09.18 这种点隔开的样子。", by="czzhy"):
    from bll.rules import store

    c = connect()
    try:
        ok, said, ref = store.propose(c, Page(slug="", title=title, body=body, feature="format", layout="forms",
                                              kind="rule"), updated_by=by)
        assert ok, said
        return ref
    finally:
        c.close()


def _fake_audit(monkeypatch, pairs):
    """体检打桩：`pairs` = [(a 的编号, b 的编号, 种类, a 摘句, b 摘句)]；这一批里两条都还在才报（同真体检重跑）。"""
    from bll.rules import audit

    def fake_run(live, pending, **_kw):
        ids = {p.id for p in live + pending} | {g.code for g in audit.guardrails()}
        found = [audit.Finding(a, b, kind, "两条说法相反", a_text=qa, b_text=qb)
                 for a, b, kind, qa, qb in pairs if a in ids and b in ids]
        return audit.Audit(ok=True, checked=len(live) + len(pending), findings=found)

    monkeypatch.setattr(audit, "run", fake_run)


def _open(page, ref):
    panel = page._rules                                                     # noqa: SLF001
    refresh_skills(page)
    i = next(i for i, p in enumerate(panel.rows) if p.id == ref)
    panel.table.selectRow(i)
    _app.processEvents()
    assert not panel.compare_btn.isHidden(), "冲突框里有「对照着改」"
    panel.compare_btn.click()
    win = panel._conflict_window                                            # noqa: SLF001
    assert win is not None and win.isVisible()
    return panel, win


def _marked(pane) -> str:
    sels = pane.body.extraSelections()
    return sels[0].cursor.selectedText() if sels else ""


def test_the_window_puts_the_two_rules_side_by_side_and_marks_the_clash(monkeypatch, ui_db, as_user) -> None:
    from activity.dict_activity import DictActivity

    as_user(_who("kb.review", "rules.edit"))
    ref = _propose(ui_db)
    shipped = _shipped(ui_db)
    _fake_audit(monkeypatch, [(ref, shipped.id, "矛盾", LEFT_QUOTE, RIGHT_QUOTE)])
    page = DictActivity()
    try:
        _panel, win = _open(page, ref)
        assert win.left.title.text() == "日期写成 2026.09.18"
        assert win.right.title.text() == shipped.title
        # 只摆冲突本身（2026-10-15 起不挂「AI 看出来的，需人工核实：」，铁律 12 延伸）
        assert win.why.text() == "矛盾——两条说法相反" and "AI" not in win.why.text()
        assert _marked(win.left) == LEFT_QUOTE and _marked(win.right) == RIGHT_QUOTE
        assert win.others.isHidden(), "只和一条冲突时不摆下拉"
        # 改着字把那一句改没了，就不再标亮
        win.left.body.setPlainText("日期照原件写成年月日的样子。")
        assert _marked(win.left) == ""
        assert not win.left.save_btn.isHidden() and not win.right.save_btn.isHidden()
    finally:
        page.deleteLater()


def test_a_reviewer_saves_in_the_window_and_it_takes_effect_and_the_pair_goes_away(
        monkeypatch, ui_db, as_user) -> None:
    from activity.dict_activity import DictActivity
    from bll.rules import store

    as_user(_who("kb.review", "rules.edit"))
    ref = _propose(ui_db)
    shipped = _shipped(ui_db)
    _fake_audit(monkeypatch, [(ref, shipped.id, "矛盾", LEFT_QUOTE, RIGHT_QUOTE)])
    page = DictActivity()
    try:
        _panel, win = _open(page, ref)
        win.left.body.setPlainText("日期一律写成「2026 年 09月 18日」这个样子，不照抄原件的点隔开写法。")
        win.left.save_btn.click()
        _app.processEvents()
        assert win.result.text() and "没有改动" not in win.result.text(), win.result.text()
        c = ui_db()
        try:
            live = [p for p in store.list_entries(c, owner="czzhy", limit=500)[0]
                    if p.title == "日期写成 2026.09.18"]
        finally:
            c.close()
        assert live and all(p.status == "confirmed" for p in live), "有审核权限就存即生效"
        assert "不照抄原件的点隔开写法" in live[0].body
        assert win.why.text() == "这一对没有再查出冲突。", win.why.text()
        assert win.keep_left_btn.isHidden() and win.dismiss_btn.isHidden()
    finally:
        page.deleteLater()


def test_without_the_review_right_a_save_stays_pending(monkeypatch, ui_db, as_user) -> None:
    from activity.dict_activity import DictActivity
    from activity.rule_conflict_window import RuleConflictWindow
    from bll.rules import store

    as_user(_who())
    ref = _propose(ui_db)
    page = DictActivity()
    try:
        panel = page._rules                                                 # noqa: SLF001
        refresh_skills(page)
        row = next(p for p in panel.rows if p.id == ref)
        win = RuleConflictWindow(panel, row)
        win.left.body.setPlainText("日期照原件写成 2026-09-18。")
        win.left.save_btn.click()
        _app.processEvents()
        c = ui_db()
        try:
            got = [p for p in store.list_entries(c, owner="czzhy", limit=500)[0] if p.title == row.title]
        finally:
            c.close()
        assert got and all(p.status == "pending" for p in got), "没有审核权限照旧存成待确认"
        win.close()
    finally:
        page.deleteLater()


def test_a_guard_side_is_read_only_and_several_conflicts_can_be_switched(monkeypatch, ui_db, as_user) -> None:
    from activity.dict_activity import DictActivity
    from bll.rules import audit

    as_user(_who("kb.review", "rules.edit"))
    ref = _propose(ui_db, title="默认精磨四边", body="磨边，底单中如无特殊要求则默认精磨四边。")
    shipped = _shipped(ui_db)
    guard = next(g for g in audit.guardrails() if g.feature == "format")
    _fake_audit(monkeypatch, [(ref, shipped.id, "重复", "默认精磨四边", RIGHT_QUOTE),
                              (ref, guard.code, "与护栏相反", "默认精磨四边", guard.text[:10].strip())])
    page = DictActivity()
    try:
        _panel, win = _open(page, ref)
        assert not win.others.isHidden() and win.others.count() == 2
        texts = [win.others.itemText(i) for i in range(2)]
        gi = next(i for i, t in enumerate(texts) if t.startswith("与护栏相反"))
        win.others.setCurrentIndex(gi)
        assert win.right.body.isReadOnly() and win.right.save_btn.isHidden(), "护栏那一栏只读"
        assert win.keep_left_btn.isHidden() and win.keep_right_btn.isHidden(), "与护栏相反不给二选一"
        assert _marked(win.right) == guard.text[:10].strip()
        win.others.setCurrentIndex(1 - gi)
        assert win.right.title.text() == shipped.title and not win.right.body.isReadOnly()
        assert not win.keep_left_btn.isHidden()
    finally:
        page.deleteLater()


def test_find_span_tolerates_whitespace() -> None:
    from activity.rule_conflict_window import find_span

    assert find_span("1.切割，底单有要求", "1. 切割，底单") == (0, 7)
    assert find_span("abc", "") == (-1, -1)
    assert find_span("abc", "xyz") == (-1, -1)
