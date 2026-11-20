# -*- coding: utf-8 -*-
"""「AI 规矩」页签上的规则体检（2026-10-09 规则中心；接 2026-09-30「检测到新规则本身和已有规则冲突再提出二选一，
这个检测完全要用语义去理解」那两条界面用例，原先测的是只拿待确认对已生效比的旧查法 `bll/knowledge/conflicts.check`）。

钉住的：
- 看的人有「审核确认」才让 AI 体检（体检一次花一次强模型，没权限的人看了也处理不了），没有就一次都不调模型；
- 体检结果进冲突列（「矛盾：「另一条」…」）、选中一行摆出那一对（2026-10-15 起不挂「AI 看出来的，需人工核实」）；
- 二选一点下去真改了：留随程序发的那一条，新提的那一条驳回、从列表上没了；
- 提议人那一列写的是「姓名（账号）」。
模型全是假的（`audit.run` 打桩），库是临时 SQLite，身份用 monkeypatch 钉住。
"""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.knowledge.model import Page  # noqa: E402
from tests.probes_pages import refresh_skills  # noqa: E402

SHIPPED_SLUG = "fmt-date-style"          # 随程序发的一条（config/prompt_knowledge_rules.md）


def _who(*granted, membership="basic", username="czzhy"):
    return Identity(username, membership, "cloud", "jxqc", caps=tuple(granted))


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: ident.username)
    return use


@pytest.fixture
def ui_db(monkeypatch, tmp_path):
    """页面自己开库（`db.connect()` 不带参数）：钉到这一条用例的临时库上；体检不开线程（当场跑完）。"""
    from activity import knowledge_pages_panel as panel_mod
    from bll.store import db

    real_connect = db.connect
    path = tmp_path / "rules_panel.db"
    monkeypatch.setattr(db, "connect", lambda *_a, **_k: real_connect(path))
    monkeypatch.setattr(panel_mod.PagesPanel, "_conflict_threads", False)
    return db.connect


def _shipped(connect):
    """和待确认那一条打架的那一条：照随程序发的「日期写法」抄一条公司库里已确认的本厂规则。2026-10-12 起随程序发的
    是程序规则、不进体检（本厂规则和它说法不一样是允许的），体检里另一边只会是本厂规则或护栏。"""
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


def _propose(connect, title="日期写成 2026.09.18", body="日期照原件写成 2026.09.18 这种点隔开的样子。"):
    from bll.rules import store

    c = connect()
    try:
        ok, said, ref = store.propose(c, Page(slug="", title=title, body=body, feature="format", layout="forms",
                                              kind="rule"), updated_by="李群（czlq）")
        assert ok, said
        return ref
    finally:
        c.close()


def test_the_rules_tab_shows_the_audit_and_picks_one(monkeypatch, ui_db, as_user) -> None:
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity.dict_activity import DictActivity
    from bll.rules import audit

    as_user(_who())
    ref = _propose(ui_db)
    shipped = _shipped(ui_db)
    asked: list = []

    def fake_run(live, pending, **_kw):
        asked.append(sorted(p.id for p in pending))
        return audit.Audit(ok=True, checked=len(live) + len(pending), findings=[
            audit.Finding(ref, shipped.id, "矛盾", "一条写成点隔开，一条写成「年 月 日」")])

    monkeypatch.setattr(audit, "run", fake_run)
    as_user(_who("kb.review"))
    page = DictActivity()
    try:
        refresh_skills(page)
        panel = page._rules                                                    # noqa: SLF001
        assert asked == [[ref]], "已生效的与待确认的一起交给体检"
        assert "1 处说法打架" in panel.conflict_note.text(), panel.conflict_note.text()
        i = next(i for i, p in enumerate(panel.rows) if p.id == ref)
        heads = [panel.table.horizontalHeaderItem(k).text() for k in range(panel.table.columnCount())]
        assert panel.table.item(i, heads.index("冲突")).text().startswith(f"矛盾：「{shipped.title}」")
        assert panel.table.item(i, heads.index("提议人")).text() == "李群（czlq）"
        panel.table.selectRow(i)
        # 2026-11-19 起框里为什么打架那一段不摆（用户「这些灰色提示文字其实可以完全不显示」），只剩二选一那几颗键
        assert not panel.conflict_box.isHidden() and panel.conflict_text.text() == ""
        from bll.knowledge.maintain import short_title

        assert short_title(shipped) in panel.keep_b_btn.text()
        assert "AI" not in panel.conflict_note.text()
        assert panel.keep_a_btn.isEnabled(), "有审核确认权限就能二选一"
        panel.keep_b_btn.click()                                              # 留已生效的那条
        assert "驳回" in panel.hint.text(), panel.hint.text()
        assert all(p.id != ref for p in panel.rows)
        assert panel.conflict_box.isHidden()
    finally:
        page.deleteLater()


def test_no_review_cap_no_model_call(monkeypatch, ui_db, as_user) -> None:
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity.dict_activity import DictActivity
    from bll.rules import audit

    as_user(_who())
    _propose(ui_db, title="提议", body="b")
    monkeypatch.setattr(audit, "run", lambda *_a, **_k: pytest.fail("没有审核权限不该花钱体检"))
    page = DictActivity()
    try:
        refresh_skills(page)
        assert page._rules.conflict_note.isHidden()                           # noqa: SLF001
    finally:
        page.deleteLater()
