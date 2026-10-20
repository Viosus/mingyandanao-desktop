"""知识库「AI 规矩」「公司知识」的编辑小窗（2026-10-20，`activity/page_editor_window.py`）。

用户原话：「现在的ai规则界面以及公司知识界面同时显示了输入框和规则，能否做成默认只显示规则，只有选中规则或者
新建规则的时候才出现小窗口显示所有的输入框。」

锁：
- 进页面只看得到列表：输入框不在页面里，在一扇藏着的小窗里（格式页「转换规则」小窗照旧把编辑区摆在自己里面）；
- 人点一行（左键、没按 Ctrl / Shift）才开窗、摆的是那一行；按着 Ctrl 多选不开；程序自己选中一行不开；
- 「新增一页」开一扇空窗、光标在标题框；
- 存成了窗就关、结果在列表下面那一行；没存成窗留着、原因摆在窗底下；
- 换页签窗藏起来，改了一半的字照留，再点同一行接着改；
- 在标题框里按回车不会按下保存（窗里的键一律不当缺省键）；
- 收件箱「看规则」带编号跳过来时窗打开；列表上删掉正在改的那一条时窗关掉。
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

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from tests.probes_pages import refresh_pages  # noqa: E402

_app = QApplication.instance() or QApplication([])

pytestmark = pytest.mark.usefixtures("no_slot_errors")


@pytest.fixture
def page(monkeypatch, tmp_path):
    from activity.dict_activity import DictActivity
    from activity.knowledge_pages_panel import PagesPanel
    from bll.store import db

    monkeypatch.setattr(db, "default_db_path", lambda: tmp_path / "erpf.db")
    monkeypatch.setattr(PagesPanel, "_conflict_threads", False)
    monkeypatch.setattr(PagesPanel, "_judge_threads", False)
    p = DictActivity()
    p._exec_dialogs = False            # noqa: SLF001
    p._confirm_dialogs = False         # noqa: SLF001
    p.resize(1200, 800)
    p.show()
    _app.processEvents()
    yield p
    for panel in (p._rules, p._pages):              # noqa: SLF001
        panel.editor_window.close()
    p.hide()
    p.deleteLater()
    _app.processEvents()


def _click_row(panel, row: int, modifier=Qt.KeyboardModifier.NoModifier) -> None:
    rect = panel.table.visualRect(panel.table.model().index(row, 0))
    QTest.mouseClick(panel.table.viewport(), Qt.MouseButton.LeftButton, modifier, rect.center())
    if modifier != Qt.KeyboardModifier.NoModifier:
        # 离屏平台上带修饰键的事件之后全局修饰键会停在那一档（CLAUDE.md 外壳那条），补一次不带修饰键的松开
        QTest.keyRelease(panel.table, Qt.Key.Key_Control, Qt.KeyboardModifier.NoModifier)
    _app.processEvents()


def _shown_pages(page):
    """切到「公司知识」页签（真摆在眼前，点得着）并读一遍。"""
    page.apply_params({"focus": "pages"})
    _app.processEvents()
    panel = page._pages                             # noqa: SLF001
    assert panel.isVisible()
    assert len(panel.rows) >= 2, "随程序发的公司知识页至少两页"
    return panel


def test_entering_the_page_shows_only_the_list(page) -> None:
    from activity.page_editor_window import PageEditorWindow

    for panel in (page._rules, page._pages):        # noqa: SLF001
        win = panel.editor_window
        assert isinstance(win, PageEditorWindow) and win.isHidden()
        # 输入框都在小窗里，不在页面那一扇窗里
        for w in (panel.title, panel.body, panel.feature, panel.save_btn, panel.conflict_box):
            assert w.window() is win, w
        assert panel.table.window() is page.window() and panel.hint.window() is page.window()
    refresh_pages(page)
    assert page._pages.editor_window.isHidden()     # noqa: SLF001


def test_the_format_rules_window_keeps_its_editor_inline() -> None:
    from activity.format_rules_window import FormatRulesWindow
    from bll.knowledge.assemble import Context

    win = FormatRulesWindow("转 Excel · 加工承揽合同", scope=Context(feature="format", layout="contract", owner=""))
    try:
        panel = win.panel
        assert panel.editor_window is None
        assert panel.title.window() is win and panel.body.window() is win
    finally:
        win.stop_workers()
        win.deleteLater()


def test_clicking_a_row_opens_the_window_with_that_row(page) -> None:
    panel = _shown_pages(page)
    _click_row(panel, 1)
    win = panel.editor_window
    assert win.isVisible()
    assert panel.edit_id == panel.rows[1].id and panel.title.text() == panel.rows[1].title
    assert win.windowTitle() == panel.rows[1].title
    # 窗开着时换一行：窗里跟着换
    _click_row(panel, 0)
    assert panel.title.text() == panel.rows[0].title and win.windowTitle() == panel.rows[0].title


def test_ctrl_click_to_multi_select_does_not_open_the_window(page) -> None:
    panel = _shown_pages(page)
    _click_row(panel, 0, Qt.KeyboardModifier.ControlModifier)
    _click_row(panel, 1, Qt.KeyboardModifier.ControlModifier)
    assert len(panel.selected()) == 2
    assert panel.editor_window.isHidden()


def test_selecting_a_row_from_code_fills_the_editor_but_does_not_open_it(page) -> None:
    panel = _shown_pages(page)
    panel.table.selectRow(1)
    _app.processEvents()
    assert panel.title.text() == panel.rows[1].title
    assert panel.editor_window.isHidden()


def test_the_new_button_opens_an_empty_window_with_the_cursor_in_the_title(page) -> None:
    panel = _shown_pages(page)
    _click_row(panel, 0)
    panel.editor_window.close()
    panel.new_btn.click()
    _app.processEvents()
    win = panel.editor_window
    assert win.isVisible() and win.windowTitle() == "新增一页"
    assert panel.edit_id == "" and panel.title.text() == "" and panel.body.toPlainText() == ""
    assert win.focusWidget() is panel.title
    assert page._rules.editor_window.isHidden()     # noqa: SLF001
    page._rules.new_btn.click()                     # noqa: SLF001
    _app.processEvents()
    assert page._rules.editor_window.windowTitle() == "新增一条"   # noqa: SLF001


def test_a_saved_page_closes_the_window_and_the_result_is_under_the_list(page) -> None:
    panel = _shown_pages(page)
    panel.new_btn.click()
    panel.title.setText("冠鲁的编号习惯")
    panel.body.setPlainText("冠鲁的料单同一个编号常分两批下。")
    panel.save_btn.click()
    _app.processEvents()
    assert panel.editor_window.isHidden()
    assert "待确认" in panel.hint.text()
    assert any(p.title == "冠鲁的编号习惯" for p in panel.rows)


def test_a_save_that_does_not_go_through_keeps_the_window_and_says_why(page, monkeypatch) -> None:
    panel = _shown_pages(page)
    panel.new_btn.click()
    panel.title.setText("连不上库时写的一页")
    panel.body.setPlainText("正文。")
    from bll.store import db
    from bll.store.dbapi import DbUnavailable

    def refuse():
        raise DbUnavailable("公司数据库没连上")

    monkeypatch.setattr(db, "connect", refuse)
    panel.save_btn.click()
    _app.processEvents()
    win = panel.editor_window
    assert win.isVisible()
    assert "公司数据库没连上" in win.note.text() and win.note.text() == panel.hint.text()
    # 字照留，人改好了还能接着存
    assert panel.title.text() == "连不上库时写的一页"


def test_switching_tabs_hides_the_window_and_keeps_what_was_typed(page) -> None:
    panel = _shown_pages(page)
    _click_row(panel, 1)
    panel.body.setPlainText("改了一半的正文")
    page.apply_params({"focus": "normalize"})
    _app.processEvents()
    assert panel.editor_window.isHidden()
    page.apply_params({"focus": "pages"})
    _app.processEvents()
    # 回来再点同一行：编辑区摆的还是它，改了一半的字还在
    row = next(i for i, p in enumerate(panel.rows) if p.id == panel.edit_id)
    _click_row(panel, row)
    assert panel.editor_window.isVisible() and panel.body.toPlainText() == "改了一半的正文"


def test_enter_in_the_title_does_not_press_save(page) -> None:
    panel = _shown_pages(page)
    panel.new_btn.click()
    _app.processEvents()
    panel.title.setText("按回车不该存")
    panel.body.setPlainText("正文。")
    QTest.keyClick(panel.title, Qt.Key.Key_Return)
    _app.processEvents()
    assert panel.editor_window.isVisible()
    assert not any(p.title == "按回车不该存" for p in panel.rows)


def test_jumping_here_to_look_at_one_rule_opens_the_window(page) -> None:
    from bll.store import db
    from tests.rules_fixtures import insert_rule

    conn = db.connect()
    try:
        rid = insert_rule(conn, "精磨四边。", feature="format", title="磨边写法", slug="edge", status="pending")
    finally:
        conn.close()
    said = page.apply_params({"focus": "skills", "select": rid})
    _app.processEvents()
    panel = page._rules                             # noqa: SLF001
    assert "磨边写法" in said
    assert panel.editor_window.isVisible() and panel.title.text() == "磨边写法"


def test_deleting_the_row_being_edited_closes_the_window(page) -> None:
    panel = _shown_pages(page)
    panel.new_btn.click()
    panel.title.setText("要删的一页")
    panel.body.setPlainText("正文。")
    panel.save_btn.click()
    _app.processEvents()
    row = next(i for i, p in enumerate(panel.rows) if p.title == "要删的一页")
    _click_row(panel, row)
    assert panel.editor_window.isVisible()
    panel.delete_selected()
    _app.processEvents()
    assert panel.editor_window.isHidden()
    assert not any(p.title == "要删的一页" for p in panel.rows)


def test_rules_tab_lists_rules_without_any_input_box_on_the_page(page) -> None:
    from PySide6.QtWidgets import QLineEdit, QPlainTextEdit

    page.apply_params({"focus": "skills"})
    _app.processEvents()
    panel = page._rules                             # noqa: SLF001
    # 页面那一扇窗里露着的输入框只剩检索框（数据的筛子），标题框、正文框都不在
    boxes = [*panel.findChildren(QLineEdit), *panel.findChildren(QPlainTextEdit)]
    shown = [w for w in boxes if w.window() is page.window() and w.isVisible()]
    assert shown == [panel.keyword], shown
