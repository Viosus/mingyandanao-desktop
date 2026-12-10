"""所有放文件的框都能粘贴（2026-11-24 用户：「在所有可以放文件的框里加上黏贴功能」）。

锁：
- 文件框右键（空白处与文件那一行）都有「粘贴」：设了 `paste_handler` 才有，剪贴板上没有收得下的东西时灰着；
  文件那一行照旧有「另存为…」、「粘贴」排在后面；没设的框右键照旧；
- 「当版式的空白表」不收截图、库里的文件；
- AI审单「要审的文件」收 Ctrl+V 的本机文件、库里的文件（取回本机、不再登记一份）、截图；
- 资源页 Ctrl+V 的本机文件同拖进来（库里的文件不收）；
- 报价「要报价的文件」收截图、框菜单有「粘贴」；
- 模态的「优化转换规则」窗自己接 Ctrl+V（主窗口那一份进不来）：真按 Ctrl+V 进「输入的文件」，人工那份只装一份。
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
from PySide6.QtCore import QCoreApplication, QEvent, QMimeData, QPoint, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ui.widgets.check_drop_box import PASTE, CheckDropBox  # noqa: E402
from ui.widgets.library_mime import make_library_mime  # noqa: E402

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


def _put_local(paths) -> None:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    QApplication.clipboard().setMimeData(mime)


def _put_library(rows) -> None:
    QApplication.clipboard().setMimeData(make_library_mime(rows))


def _put_image() -> None:
    img = QImage(40, 30, QImage.Format.Format_RGB32)
    img.fill(QColor("#3366cc"))
    QApplication.clipboard().setImage(img)


def _is_pasted(path: str) -> bool:
    return Path(path).name.startswith("粘贴的图片") and Path(path).suffix == ".png"


def _box_menu_actions(box: CheckDropBox) -> dict:
    box.exec_menus = False
    box.show_box_menu(QPoint(0, 0))
    return {a.text(): a for a in box.last_menu.actions()}


# ---------------------------------------------------------------- 框本身

def test_a_box_with_a_paste_handler_has_paste_in_its_right_click_menu(tmp_path) -> None:
    box = CheckDropBox("要审的文件")
    _MADE.append(box)
    got: list = []
    box.paste_handler = lambda rows, paths, image: got.append((rows, paths, image)) or "收下了"
    QApplication.clipboard().setText("只是一段字")
    assert not _box_menu_actions(box)[PASTE].isEnabled(), "剪贴板上没有文件：灰着"
    f = tmp_path / "料单.xlsx"
    f.write_bytes(b"x")
    _put_local([f])
    act = _box_menu_actions(box)[PASTE]
    assert act.isEnabled()
    said: list = []
    box.notice.connect(said.append)
    act.trigger()
    assert got and got[-1][1] and Path(got[-1][1][0]).name == "料单.xlsx" and said == ["收下了"]
    _put_library([{"id": 3, "name": "合同.pdf"}])
    assert not box.can_paste(), "框不收库里的文件（没设 library_handler）"
    box.library_handler = lambda rows: None
    assert box.can_paste()
    _put_image()
    assert box.can_paste()
    box.takes_images = False
    assert not box.can_paste(), "不收截图的框（当版式的空白表）"


def test_a_file_row_menu_has_save_as_then_paste(tmp_path) -> None:
    box = CheckDropBox("要转的文件")
    _MADE.append(box)
    box.paste_handler = lambda rows, paths, image: ""
    f = tmp_path / "合同.xlsx"
    f.write_bytes(b"x")
    box.add_paths([str(f)])
    box.exec_menus = False
    box.show_file_menu(str(f), QPoint(0, 0))
    names = [a.text() for a in box.last_menu.actions() if a.text()]
    assert names[0].startswith("另存为") and names[-1] == PASTE


def test_a_box_without_a_paste_handler_shows_no_box_menu() -> None:
    box = CheckDropBox("别的框")
    _MADE.append(box)
    box.exec_menus = False
    box.show_box_menu(QPoint(0, 0))
    assert box.last_menu is None and box._paste_actions() == []           # noqa: SLF001


# ---------------------------------------------------------------- 整理页「当版式的空白表」

def test_the_template_box_takes_local_files_only(tmp_path) -> None:
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    page._exec_dialogs = False                                              # noqa: SLF001
    _MADE.append(page)
    tpl = page._tpl_box                                                     # noqa: SLF001
    _put_image()
    assert not tpl.can_paste()
    _put_library([{"id": 3, "name": "版式.xlsx"}])
    assert not tpl.can_paste()
    f = tmp_path / "版式.xlsx"
    f.write_bytes(b"x")
    _put_local([f])
    assert tpl.can_paste()
    tpl.paste_clipboard()
    assert [Path(p).name for p in tpl.paths()] == ["版式.xlsx"]
    assert page._src_box.paths() == []                                      # noqa: SLF001
    _put_image()
    assert page._src_box.can_paste(), "「要转的文件」照旧收截图"                     # noqa: SLF001
    page._src_box.paste_clipboard()                                         # noqa: SLF001
    assert any(_is_pasted(p) for p in page._src_box.paths())                 # noqa: SLF001


# ---------------------------------------------------------------- AI审单「要审的文件」

def _audit_page():
    from activity.audit_activity import AuditActivity

    page = AuditActivity()
    page._exec_dialogs = False                                              # noqa: SLF001
    _MADE.append(page)
    return page


def test_the_audit_page_takes_pasted_local_files_and_screenshots(tmp_path) -> None:
    page = _audit_page()
    f = tmp_path / "下单资料.txt"
    f.write_text("业务员：张三", encoding="utf-8")
    page.paste_files([], [str(f)])
    assert page._tabs.current() == "files"                                  # noqa: SLF001
    assert [Path(p).name for p in page._box.paths()] == ["下单资料.txt"]      # noqa: SLF001
    assert len(page.file_ids()) == 1, "登记成散件"
    page.paste_image(QImage(20, 20, QImage.Format.Format_RGB32))
    assert any(_is_pasted(p) for p in page._box.paths())                    # noqa: SLF001
    _put_local([f])
    assert PASTE in _box_menu_actions(page._box)                            # noqa: SLF001


def test_library_files_pasted_into_the_audit_page_are_fetched_not_registered_again(tmp_path, monkeypatch) -> None:
    from bll.store import blobs, db
    from tests.inbox_builders import add_file

    conn = db.connect()
    try:
        fid = add_file(conn, None, "库里的料单.txt")
        before = int(conn.execute("SELECT COUNT(*) FROM files").fetchone()[0])
    finally:
        conn.close()
    cached = tmp_path / "0f0f0f.txt"
    cached.write_text("业务员：张三", encoding="utf-8")
    monkeypatch.setattr(blobs, "ensure_local", lambda conn, row, **kw: (str(cached), ""))
    page = _audit_page()
    page.paste_files([{"id": fid, "name": "库里的料单.txt"}], [])
    assert page.file_ids() == [fid]
    assert page._box.display_name(str(cached)) == "库里的料单.txt"           # noqa: SLF001
    conn = db.connect()
    try:
        assert int(conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]) == before, "不再登记一份"
    finally:
        conn.close()


# ---------------------------------------------------------------- 资源页

def test_the_resources_page_pastes_local_files_like_a_drop(tmp_path, monkeypatch) -> None:
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False                                              # noqa: SLF001
    _MADE.append(page)
    dropped: list = []
    monkeypatch.setattr(page, "on_files_dropped", lambda paths: dropped.append(paths))
    f = tmp_path / "合同.xlsx"
    f.write_bytes(b"x")
    page.paste_files([], [str(f)])
    assert dropped == [[str(f)]]
    assert page.paste_files([{"id": 3, "name": "合同.pdf"}], []) == "" and len(dropped) == 1, "库里的文件不收"


# ---------------------------------------------------------------- 报价

def test_the_quote_box_takes_screenshots_and_has_paste_in_its_menu(monkeypatch) -> None:
    from PySide6.QtWidgets import QMenu

    from activity.pricing_activity import PricingActivity

    page = PricingActivity()
    page._exec_dialogs = False                                              # noqa: SLF001
    _MADE.append(page)
    bench = page._workbench                                                 # noqa: SLF001
    got: list = []
    monkeypatch.setattr(bench, "new_from_paths", lambda paths: got.append(list(paths)) or "收下了")
    page.paste_image(QImage(20, 20, QImage.Format.Format_RGB32))
    assert got and _is_pasted(got[-1][0])
    made: list = []
    real = QMenu.addAction

    def spy(self, *args, **kwargs):
        act = real(self, *args, **kwargs)
        made.append(act)
        return act

    monkeypatch.setattr(QMenu, "addAction", spy)
    _put_image()
    bench._show_box_menu()                                                  # noqa: SLF001
    acts = {a.text(): a for a in made}
    assert acts[PASTE].isEnabled()


# ---------------------------------------------------------------- 优化转换规则窗

def test_the_rule_optimize_dialog_takes_a_real_ctrl_v(tmp_path) -> None:
    from ui.widgets.rule_optimize_dialog import RuleOptimizeDialog

    dlg = RuleOptimizeDialog()
    _MADE.append(dlg)
    a, b = tmp_path / "底单.pdf", tmp_path / "聊天.png"
    a.write_bytes(b"%PDF-1.4")
    b.write_bytes(b"x")
    _put_local([a, b])
    dlg.show()
    dlg.activateWindow()
    QCoreApplication.processEvents()
    dlg._start.setFocus()                                                   # noqa: SLF001
    QCoreApplication.processEvents()
    QTest.keyClick(dlg._start, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)   # noqa: SLF001
    QTest.keyRelease(dlg._start, Qt.Key.Key_Control)                        # noqa: SLF001 - 离屏上修饰键会停住
    assert sorted(Path(p).name for p in dlg._inputs.paths()) == ["底单.pdf", "聊天.png"]   # noqa: SLF001
    assert dlg._human.paths() == []                                         # noqa: SLF001
    dlg._paste_into(dlg._human, [], [str(a), str(b)])                       # noqa: SLF001
    assert [Path(p).name for p in dlg._human.paths()] == ["聊天.png"], "人工那份只装一份"   # noqa: SLF001
    _put_image()
    dlg._human.paste_clipboard()                                            # noqa: SLF001
    assert _is_pasted(dlg._human.paths()[0])                                # noqa: SLF001
    dlg.hide()
