"""知识库一进门就有东西（2026-10-12 用户：「AI规矩界面里默认显示全部的规则，现在虽然是默认显示『全部归属』，
但是是一片空白，只有跳到公司共享再调回来才会显示」）。

病根：`DictActivity` 原先没有 `refresh()` / `on_enter()`（基类的 `refresh` 是空的），切页签的 `_sync_header`
只刷「用户记忆」——「AI 规矩」「公司知识」「归一词典」都要等人动一下筛选（换归属下拉触发 `refresh`）才读。
这里走真主窗口与人点的那条路（侧栏「知识库」→ 点页头那一段），**筛选一下都不碰**，看列表有没有东西；
另锁一次进门只读一遍（带参数进门不先按旧筛选读一遍）、建页不碰库。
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

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def win(monkeypatch):
    from activity.knowledge_pages_panel import PagesPanel
    from activity.main_window import MainWindow

    monkeypatch.setattr(PagesPanel, "_conflict_threads", False)
    monkeypatch.setattr(PagesPanel, "_judge_threads", False)
    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _app.processEvents()
    yield w
    w.close()


def _click_segment(win, key: str) -> None:
    win._pages["dict"]._header.tabs.buttons[key].click()             # noqa: SLF001
    _app.processEvents()


def test_the_rules_tab_lists_rules_without_touching_any_filter(win) -> None:
    """库里有规则，一进「AI 规矩」就得列出来。随程序发的那几条 2026-10-12 起是程序规则、不摆，
    所以这里先往（隔离出来的）库里交一条。"""
    from bll.knowledge.model import Page
    from bll.rules import store as rules_store
    from bll.store import db

    conn = db.connect()
    try:
        ok, said = rules_store.add_page(conn, Page(slug="first-entry", title="进门就看得见", body="b",
                                                   feature="format", kind="rule"))
        assert ok, said
    finally:
        conn.close()
    win._go("kb")                                                    # noqa: SLF001
    _click_segment(win, "skills")
    panel = win._pages["dict"]._rules                                # noqa: SLF001
    assert panel.owner_filter.currentData() == ""                    # 全部归属，没动过
    assert [p.title for p in panel.rows] == ["进门就看得见"]
    assert len(panel.rows) == panel.table.rowCount()


def test_the_knowledge_tab_reads_on_first_switch(win, monkeypatch) -> None:
    win._go("kb")                                                    # noqa: SLF001
    page = win._pages["dict"]                                        # noqa: SLF001
    calls: list = []
    monkeypatch.setattr(page._pages, "refresh", lambda: calls.append("pages"))  # noqa: SLF001
    _click_segment(win, "pages")
    assert calls == ["pages"]


def test_entering_reads_the_tab_on_show_once(monkeypatch) -> None:
    """不带参数进门读眼前那一格；带参数时只走 apply_params，它切过去之后读一遍——不先按旧筛选读一遍。"""
    from activity.dict_activity import DictActivity

    page = DictActivity()
    calls: list = []
    monkeypatch.setattr(page, "refresh_dict", lambda: calls.append("normalize"))
    monkeypatch.setattr(page._rules, "refresh", lambda: calls.append("skills"))  # noqa: SLF001
    monkeypatch.setattr(page._pages, "refresh", lambda: calls.append("pages"))   # noqa: SLF001
    assert calls == [], "建页不读"
    page.on_enter(None)
    assert calls == ["normalize"]
    calls.clear()
    page.on_enter({"focus": "skills"})
    assert calls == ["skills"]
    calls.clear()
    page.on_enter({"focus": "pages", "keyword": "钢化"})
    assert calls == ["pages"]
    calls.clear()
    page.on_enter({"focus": "normalize"})
    assert calls == ["normalize"]


def test_a_user_switch_reads_the_new_tab(monkeypatch) -> None:
    from activity.dict_activity import DictActivity

    page = DictActivity()
    calls: list = []
    monkeypatch.setattr(page._rules, "refresh", lambda: calls.append("skills"))  # noqa: SLF001
    monkeypatch.setattr(page._memory, "refresh", lambda: calls.append("memory"))  # noqa: SLF001
    page._on_pick_segment("skills")                                  # noqa: SLF001
    page._on_pick_segment("memory")                                  # noqa: SLF001
    assert calls == ["skills", "memory"]
