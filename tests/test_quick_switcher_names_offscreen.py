"""快速跳转（Ctrl+K）上只有名字、数据与结果（离屏，2026-09-28 铁律 12「界面上不写提示」）。

删掉的：输入框占位里那串「搜项目、合同号、客户、文件、知识库、页面」（占位只许是名字「搜索」）、
关闭键悬停里的「（Esc 也行）」、窗底那行「上下键选择，回车打开，Esc 关闭」、查无结果那句的
「和…相关的东西」、「页面」条目下面「在「资源」里」这类指路的副标题。
留着的：「正在查「X」…」（进度）与「X 列不出来：原因」（结果，列不出 ≠ 没有，那条在
`tests/test_db_gate_messages_offscreen.py`），以及查成了一条都没有时的「没有找到「X」」。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402
from tests import probes_shell as ps  # noqa: E402

_app = QApplication.instance() or QApplication([])


def test_the_switcher_has_only_names_on_it() -> None:
    from ui.widgets.quick_switcher import QuickSwitcher

    dlg = QuickSwitcher(pages=[], run_search=False)
    try:
        assert dlg._input.placeholderText() == "搜索"              # noqa: SLF001
        close = dlg._close_btn                                     # noqa: SLF001
        assert close.toolTip() == close.accessibleName() == "关闭"
        labels = [w.text() for w in dlg.findChildren(QLabel) if w.text()]
        assert labels == [], f"窗上挂着说明：{labels}"
        assert not any("回车" in t or "Esc" in t for t in dlg.all_texts()), dlg.all_texts()
    finally:
        dlg.deleteLater()


def test_nothing_found_is_a_bare_fact() -> None:
    from ui.widgets.quick_switcher import QuickSwitcher

    dlg = QuickSwitcher(pages=[], run_search=False)
    try:
        dlg._input.setText("冠鲁")                                 # noqa: SLF001
        ps.set_results(dlg, [], [])
        texts = [dlg._list.item(i).text() for i in range(dlg._list.count())]  # noqa: SLF001
        assert texts == ["没有找到「冠鲁」"], texts
    finally:
        dlg.deleteLater()


def test_page_entries_carry_no_where_to_find_it_line() -> None:
    from activity.main_window import _SWITCHER_PAGES
    from ui.widgets.quick_switcher import QuickSwitcher

    dlg = QuickSwitcher(pages=_SWITCHER_PAGES, run_search=False)
    try:
        dlg._input.setText("报价")                                 # noqa: SLF001
        titles = ps.visible_titles(dlg)
        assert "报价" in titles, titles
        assert not any("里" in t and "「" in t for t in titles), titles
    finally:
        dlg.deleteLater()
