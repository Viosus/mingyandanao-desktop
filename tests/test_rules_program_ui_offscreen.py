# -*- coding: utf-8 -*-
"""程序执行的规则在界面上（2026-10-09 规则中心第 ⑦ 件的界面那一半）。

钉住的口径：
- 知识库「AI 规矩」页签选中一条程序执行的规则：标题与正文改不了（由程序按参数写，改了存的时候也会被写回去，
  那就成了「改了没反应」），参数摆在正文下面那一行（数据）；改了「用在哪」再存，交上去的那一版**还是程序执行的、参数不变**
  ——原先编辑器不带它们，存一下就成了一条发给模型的规则，正文是「这一条由程序执行，不发给 AI」；
- 格式页「转换规则」小窗把键对得上的程序执行规则也列出来（组「程序执行」，排在最后），
  不算进「下一次会带 N 条」，另说一句「程序执行 N 条」（2026-10-12 小窗收窄后的短说法）；
- `rules_for` 里程序执行的那几行 `carried` 恒假（「carried 的那几条恒等于装配真带的」那条口径不破），`executes` 说程序照不照它做。
库是临时 SQLite，模型全是假的（存的时候问阶段级别那一步打桩）。
"""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.knowledge.model import Page  # noqa: E402
from bll.rules import program  # noqa: E402
from tests.probes_pages import refresh_skills  # noqa: E402

_app = QApplication.instance() or QApplication([])

GRIND = {"name": "磨边", "detect": ["磨"], "value": "精磨四边", "mode": "fill", "when": "always"}


@pytest.fixture
def db_file(tmp_path, monkeypatch):
    from activity.knowledge_pages_panel import PagesPanel
    from bll.store import db

    real = db.connect
    path = tmp_path / "prog_ui.db"
    monkeypatch.setattr(db, "connect", lambda *_a, **_k: real(path))
    monkeypatch.setattr(PagesPanel, "_conflict_threads", False)
    monkeypatch.setattr(caps, "_identity", lambda ident_=None: Identity("rev", "admin", "cloud", "jxqc"))
    monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: "rev")
    from bll.knowledge import rule_keys

    monkeypatch.setattr(rule_keys, "judge", lambda *_a, fallback=("global", 2), **_k: rule_keys.decide(
        {}, feature="format", fallback=fallback))
    return path


def _program_rule(layout="contract") -> int:
    from bll.knowledge import sources
    from bll.rules import store
    from bll.store import db

    conn = db.connect()
    try:
        page = Page(slug="", title="x", body="y", kind="rule", feature="format", layout=layout)
        page.extra = {"enforce": "program", "type_code": "when_missing", "params": GRIND}
        ok, said, ref = store.propose(conn, page)
        assert ok, said
        assert store.confirm(conn, [ref]).startswith("已确认 1 条")
        sources.refresh_snapshot(conn, "rev")
        return store.get_version(conn, int(ref[4:])).rule_id
    finally:
        conn.close()


def test_the_rules_tab_keeps_a_program_rule_a_program_rule(db_file) -> None:
    from activity.dict_activity import DictActivity
    from activity.knowledge_pages_panel import _pick
    from bll.rules import store
    from bll.store import db

    rid = _program_rule()
    page = DictActivity()
    page._exec_dialogs = False                                                       # noqa: SLF001
    try:
        refresh_skills(page)
        panel = page._rules                                                          # noqa: SLF001
        panel.table.selectRow(next(i for i, p in enumerate(panel.rows) if p.db_id == rid))
        title, body = program.render("when_missing", GRIND)
        assert (panel.title.text(), panel.body.toPlainText()) == (title, body)
        assert panel.title.isReadOnly() and panel.body.isReadOnly()
        assert not panel.readout.isHidden()
        assert panel.readout.text() == "程序执行：工序 磨边｜认 磨｜补「精磨四边」｜总是"
        _pick(panel.layout_combo, "order")
        panel.save()
        conn = db.connect()
        try:
            v = store.get_rule(conn, rid).pending
        finally:
            conn.close()
        assert v is not None and (v.enforce, v.type_code, v.params, v.layout) == ("program", "when_missing", GRIND,
                                                                                  "order"), v
        assert (v.title, v.body) == (title, body)
        panel.new_page()
        assert not panel.title.isReadOnly() and not panel.body.isReadOnly()
    finally:
        page.deleteLater()


def test_the_format_window_lists_program_rules_apart_and_does_not_count_them(db_file) -> None:
    from activity.format_rules_window import FormatRulesWindow
    from bll.knowledge.assemble import Context, assemble, rules_for

    rid = _program_rule()
    scope = Context(feature="format", layout="contract")
    lines = rules_for(scope)
    prog = [line for line in lines if line.group == "program"]
    assert [(line.page.id, line.carried, line.executes) for line in prog] == [(f"rule:{rid}", False, True)]
    assert [line.page.id for line in lines if line.carried] == assemble(scope).rules, "carried 照旧只是进提示词的"

    win = FormatRulesWindow("转 Excel · 加工承揽合同", scope, "")
    try:
        panel = win.panel
        panel.owner_tabs.buttons["shared"].click()   # 打开时先摆「我自己」（2026-10-12）；这一条是公司共享的
        i = next(k for k, p in enumerate(panel.rows) if p.db_id == rid)
        assert panel.table.item(i, 0).text() == "程序执行"         # 2026-10-15 起组名不带括号里的说明
        assert i == len(panel.rows) - 1, "排在最后"
        n = sum(1 for line in panel.lines if line.carried)
        assert f"下一次会带 {n} 条规则" in win.count.text() and "程序执行 1 条" in win.count.text()
    finally:
        win.deleteLater()
    other = rules_for(Context(feature="format", layout="statement"))
    assert not [line for line in other if line.group == "program"], "版式对不上的不列"
