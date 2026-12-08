"""Ctrl+V 收文件（2026-10-13 用户：「以及现在所有的功能界面里面不能直接黏贴在资源页里复制的文件」）。

锁：
- 资源页文件列表的 Ctrl+C / 右键「复制文件」往剪贴板里放「库里的文件」（{id, name}）+ 原来那段文字；
- `PasteFiles` 只在剪贴板上有文件时才接 Ctrl+V；有文件时输入框照旧自己粘贴文字，别处的 Ctrl+V
  交给眼前那一页的 `paste_files`；
- 整理页放进「要转的文件」框、核对页放进指针下面那个框（不在框上时第一个空框）、明言AI 记成这一回的
  文件、首页挂成附件（发出去时按编号交给明言AI、不再登记）、Excel 页打开它；
- 对话页、首页、整理页「临时信息」那几个输入框认得库里的文件（不插那段文字）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent, QMimeData, Qt, QUrl  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QLineEdit,
    QPushButton,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui.widgets.library_mime import library_rows, make_library_mime  # noqa: E402

_app = QApplication.instance() or QApplication([])

_MADE: list = []


@pytest.fixture(autouse=True)
def _release_and_clear():
    yield
    QApplication.clipboard().clear()
    for w in _MADE:
        try:
            w.deleteLater()
        except RuntimeError:
            pass
    _MADE.clear()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _put_library(rows, text: str = "") -> None:
    mime = make_library_mime(rows)
    if text:
        mime.setText(text)
    QApplication.clipboard().setMimeData(mime)


def _put_local(paths) -> None:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    QApplication.clipboard().setMimeData(mime)


# ---------------------------------------------------------------- 资源页：复制

def _orders_page():
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False                                         # noqa: SLF001
    page._confirm_dialogs = False                                      # noqa: SLF001
    _MADE.append(page)
    return page


def test_ctrl_c_on_the_file_list_copies_the_files_and_keeps_the_text() -> None:
    page = _orders_page()
    row = {"id": 3, "name": "合同.pdf", "doc_kind": "contract"}
    page._files = [row]                                                # noqa: SLF001
    table = page._files_table                                          # noqa: SLF001
    table.setRowCount(1)
    table.setItem(0, 0, QTableWidgetItem("合同.pdf"))
    table.setCurrentCell(0, 0)
    table.selectRow(0)
    page._files_menu.copy_selection()                                  # noqa: SLF001
    mime = QApplication.clipboard().mimeData()
    assert library_rows(mime) == [{"id": 3, "name": "合同.pdf"}]
    assert mime.text() == "合同.pdf", "粘进输入框还是原来那段文字"
    assert not mime.hasUrls(), "不带网址：粘回资源页不是再导入一遍"


def test_the_file_menu_has_copy_files_and_the_folder_menu_does_not() -> None:
    page = _orders_page()
    row = {"id": 3, "name": "合同.pdf"}
    page._files = [row]                                                # noqa: SLF001
    table = page._files_table                                          # noqa: SLF001
    table.setRowCount(1)
    table.setItem(0, 0, QTableWidgetItem("合同.pdf"))
    table.selectRow(0)
    menu = page._files_menu.build_menu(table.visualItemRect(table.item(0, 0)).center())  # noqa: SLF001
    acts = {a.text(): a for a in menu.actions() if a.text()}
    # 2026-12-07 第 9 条：复制那几项从资源页文件的右键拿掉了，Ctrl+C 照旧连文件一起复制
    assert "复制文件" not in acts
    page._files_menu.copy_selection()                                  # noqa: SLF001
    assert library_rows(QApplication.clipboard().mimeData()) == [{"id": 3, "name": "合同.pdf"}]
    assert page._file_grid_menu._copy_mime is not None                # noqa: SLF001
    # 文件夹那张表复制的是文字，不是文件
    assert page._orders_menu._copy_mime is None                         # noqa: SLF001


# ---------------------------------------------------------------- PasteFiles

class _Page(QWidget):
    def __init__(self):
        super().__init__()
        self.got: list = []

    def paste_files(self, rows, paths):
        self.got.append((rows, paths))
        return "收下了"


def _window_with_page():
    from ui.widgets.paste_files import PasteFiles

    win = QWidget()
    lay = QVBoxLayout(win)
    page = _Page()
    lay.addWidget(page)
    inner = QVBoxLayout(page)
    edit = QLineEdit()
    button = QPushButton("按钮")
    inner.addWidget(edit)
    inner.addWidget(button)
    paster = PasteFiles(win, lambda: page)
    _MADE.append(win)
    return win, page, edit, button, paster


def test_the_shortcut_is_only_armed_while_the_clipboard_has_files(tmp_path) -> None:
    _win, _page, _edit, _button, paster = _window_with_page()
    QApplication.clipboard().setText("只是一段字")
    assert not paster._shortcut.isEnabled(), "没有文件时 Ctrl+V 照旧交给有焦点的控件"   # noqa: SLF001
    _put_library([{"id": 3, "name": "合同.pdf"}], "合同.pdf")
    assert paster._shortcut.isEnabled()                                   # noqa: SLF001
    f = tmp_path / "料单.xls"
    f.write_bytes(b"x")
    _put_local([f])
    assert paster._shortcut.isEnabled()                                   # noqa: SLF001


def test_paste_hands_library_rows_or_local_paths_to_the_page(tmp_path) -> None:
    _win, page, _edit, _button, paster = _window_with_page()
    _put_library([{"id": 3, "name": "合同.pdf"}], "合同.pdf")
    assert paster.paste() == "收下了"
    assert page.got == [([{"id": 3, "name": "合同.pdf"}], [])], "库里的文件优先，文字不算"
    f = tmp_path / "料单.xls"
    f.write_bytes(b"x")
    _put_local([f])
    paster.paste()
    assert page.got[-1] == ([], [str(f).replace("\\", "/")]) or page.got[-1] == ([], [str(f)])
    QApplication.clipboard().setText("只是一段字")
    assert paster.paste() == "" and len(page.got) == 2


def test_a_real_ctrl_v_goes_to_the_line_edit_but_off_a_button_to_the_page() -> None:
    win, page, edit, button, _paster = _window_with_page()
    win.show()
    win.activateWindow()
    QCoreApplication.processEvents()
    _put_library([{"id": 3, "name": "合同.pdf"}], "合同.pdf")
    edit.setFocus()
    QCoreApplication.processEvents()
    QTest.keyClick(edit, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert edit.text() == "合同.pdf" and page.got == [], "输入框照旧自己粘贴文字"
    button.setFocus()
    QCoreApplication.processEvents()
    QTest.keyClick(button, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert page.got == [([{"id": 3, "name": "合同.pdf"}], [])]
    QTest.keyRelease(button, Qt.Key.Key_Control)        # 离屏平台上修饰键会停住（CLAUDE.md），补一次松开


# ---------------------------------------------------------------- 输入框认文件

def test_chat_input_takes_library_files_instead_of_their_text() -> None:
    from ui.widgets.prompt_box import ChatInput

    box = ChatInput()
    _MADE.append(box)
    got = []
    box.library_dropped.connect(got.append)
    mime = make_library_mime([{"id": 5, "name": "图.dwg"}])
    mime.setText("图.dwg")
    assert box.canInsertFromMimeData(mime)
    box.insertFromMimeData(mime)
    assert got == [[{"id": 5, "name": "图.dwg"}]] and box.toPlainText() == ""
    plain = QMimeData()
    plain.setText("一段话")
    box.insertFromMimeData(plain)
    assert box.toPlainText() == "一段话"


def test_the_home_prompt_attaches_library_files_and_sends_them_as_rows() -> None:
    from ui.widgets.prompt_box import PromptBox

    box = PromptBox()
    _MADE.append(box)
    sent = []
    box.submitted.connect(lambda text, files: sent.append((text, files)))
    assert box.add_library([{"id": 5, "name": "图.dwg"}, {"id": 5, "name": "图.dwg"}, {"name": "没编号"}]) == 1
    assert box._send_btn.isEnabled()                                    # noqa: SLF001
    box.set_text("看看这份")
    box._on_send()                                                      # noqa: SLF001
    assert sent == [("看看这份", [{"id": 5, "name": "图.dwg"}])]
    assert box.paths() == [], "库里的文件不是本机路径"
    box.remove_path("library:5")
    assert box.attachments() == []


def test_submit_to_ai_records_library_rows_and_sends_the_words() -> None:
    from activity.main_window import MainWindow

    calls = []

    class _Chat:
        def refusal_reason(self):
            return ""

        def on_library_files_dropped(self, rows):
            calls.append(("rows", rows))

        def offer_files(self, paths):
            calls.append(("cards", paths))

        def prefill_input(self, text):
            calls.append(("prefill", text))

        def submit(self, text):
            calls.append(("send", text))
            return ""

    class _Footer:
        def notice(self, text):
            calls.append(("notice", text))

    class _Shell:
        _chat = _Chat()
        _footer = _Footer()

        def _bring_forward(self):
            pass

        def open_ai_panel(self, focus=False):
            pass

    said = MainWindow.submit_to_ai(_Shell(), "看看这份", [{"id": 5, "name": "图.dwg"}])
    assert said == "" and calls == [("rows", [{"id": 5, "name": "图.dwg"}]), ("send", "看看这份")]


# ---------------------------------------------------------------- 各页收

def test_the_organize_page_takes_pasted_files_into_its_box(monkeypatch, tmp_path) -> None:
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    page._exec_dialogs = False                                          # noqa: SLF001
    _MADE.append(page)
    got = []
    monkeypatch.setattr(page, "take_library_files", lambda rows: got.append(("lib", rows)) or "取回中")
    monkeypatch.setattr(page, "open_paths", lambda paths: got.append(("local", paths)) or "收下了")
    assert page.paste_files([{"id": 3, "name": "合同.pdf"}], []) == "取回中"
    assert page.paste_files([], [str(tmp_path / "a.pdf")]) == "收下了"
    assert got == [("lib", [{"id": 3, "name": "合同.pdf"}]), ("local", [str(tmp_path / "a.pdf")])]
    # 临时信息那个小框上粘贴库里的文件：同拖到框上（框的 library_handler 建页时就绑好了，
    # 换的是它最后那一步取件）
    fetched = []
    monkeypatch.setattr(page, "_fetch_order_file", lambda row, which: fetched.append(row) or "取回中")
    notes = page._src_box._notes                                        # noqa: SLF001
    notes.insertFromMimeData(make_library_mime([{"id": 9, "name": "图.dwg"}]))
    assert fetched == [{"id": 9, "name": "图.dwg"}] and notes.toPlainText() == ""


def test_the_organize_source_menu_offers_paste_only_with_files_on_the_clipboard(monkeypatch) -> None:
    from PySide6.QtWidgets import QMenu

    from activity.format_activity import FormatActivity

    page = FormatActivity()
    page._exec_dialogs = False                                          # noqa: SLF001
    _MADE.append(page)
    menus = []
    real = QMenu.addAction

    def spy(self, *args, **kwargs):
        act = real(self, *args, **kwargs)
        menus.append(act)
        return act

    monkeypatch.setattr(QMenu, "addAction", spy)
    QApplication.clipboard().setText("字")
    page._show_source_menu()                                            # noqa: SLF001
    paste = next(a for a in menus if a.text() == "粘贴")
    assert not paste.isEnabled()
    menus.clear()
    _put_library([{"id": 3, "name": "合同.pdf"}])
    page._show_source_menu()                                            # noqa: SLF001
    assert next(a for a in menus if a.text() == "粘贴").isEnabled()


def test_the_check_page_pastes_into_the_box_under_the_mouse_else_the_first_empty(monkeypatch, tmp_path) -> None:
    from activity.check_activity import CheckActivity

    page = CheckActivity()
    page._exec_dialogs = False                                          # noqa: SLF001
    page.set_auto_box_check(False)
    _MADE.append(page)
    got = []
    monkeypatch.setattr(page, "take_library_files", lambda box, rows: got.append((box, rows)) or "取回中")
    a = tmp_path / "合同.txt"
    a.write_text("合同号 1", encoding="utf-8")
    page.paste_files([], [str(a)])
    assert page._boxes[0].paths() and not page._boxes[1].paths(), "指针不在框上：放进第一个空框"   # noqa: SLF001
    page.paste_files([{"id": 7, "name": "料单.xls"}], [])
    assert got == [(page._boxes[1], [{"id": 7, "name": "料单.xls"}])]   # noqa: SLF001
    got.clear()
    monkeypatch.setattr(page._boxes[0], "underMouse", lambda: True)     # noqa: SLF001
    monkeypatch.setattr(page._boxes[0], "isVisible", lambda: True)      # noqa: SLF001
    page.paste_files([{"id": 8, "name": "图.dwg"}], [])
    assert got == [(page._boxes[0], [{"id": 8, "name": "图.dwg"}])], "指针下面那个框"   # noqa: SLF001
    # 框菜单里有「粘贴」
    menu = page.show_box_menu(page._boxes[1])                            # noqa: SLF001
    assert any(act.text() == "粘贴" for act in menu.actions())


def test_chat_home_and_excel_pages_take_pasted_files(monkeypatch, tmp_path) -> None:
    from activity.chat_activity import ChatActivity
    from activity.excel_activity import ExcelActivity
    from activity.home_activity import HomeActivity

    chat = ChatActivity()
    _MADE.append(chat)
    chat._session_id = 42                                               # noqa: SLF001
    chat.paste_files([{"id": 3, "name": "合同.pdf"}], [])
    assert chat.context_files() == [{"file_id": 3, "name": "合同.pdf", "batch": True}]
    # 输入框上粘贴：同拖到页面上
    chat._input.insertFromMimeData(make_library_mime([{"id": 4, "name": "料单.xls"}]))   # noqa: SLF001
    assert {"file_id": 4, "name": "料单.xls", "batch": True} in chat.context_files()

    home = HomeActivity()
    _MADE.append(home)
    said = home.paste_files([{"id": 3, "name": "合同.pdf"}], [str(tmp_path / "b.pdf")])
    assert said == "已附上 2 份文件。"
    assert home._prompt.attachments() == [str(tmp_path / "b.pdf"), {"id": 3, "name": "合同.pdf"}]   # noqa: SLF001

    excel = ExcelActivity()
    _MADE.append(excel)
    opened = []
    monkeypatch.setattr(excel, "on_library_files_dropped", lambda rows: opened.append(rows) or "打开了")
    assert excel.paste_files([{"id": 6, "name": "表.xlsx"}], []) == "打开了"
    assert opened == [[{"id": 6, "name": "表.xlsx"}]]


def test_windows_route_paste_to_the_page_they_hold() -> None:
    from activity.main_window import MainWindow

    win = MainWindow()
    _MADE.append(win)
    assert win._paste_files is not None                                 # noqa: SLF001
    win._go("format")                                                   # noqa: SLF001
    assert win._paste_target() is win._pages["format"]                  # noqa: SLF001
