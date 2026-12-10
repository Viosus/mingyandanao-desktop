"""文件框粘贴图片（2026-10-21 用户：「给所有文件框加上可以粘贴图片的功能」）。

锁（口径在 `ui/widgets/paste_files` 文件头「粘贴图片」那一段）：
- 剪贴板上**只有一张图**才算图片：带一段字的（Excel / Word 复制的表格附着一张图）不算，带文件的按文件收；
- 图存成 `<data_root>/cache/pasted/粘贴的图片_<北京时间>.png`，同一秒两张不撞名；数据根目录不在时不替它建；
- `PasteFiles` 只有图片时也接 Ctrl+V，交给眼前那一页的 `paste_image`；没有这个方法的页不收；
- 整理页文件框里「临时信息」那个小框粘进图片 = 交一份文件；对话页与首页的输入框不收图片（缺省关）；
- 整理页、核对页、眼睛的「新建订单文件夹」把图片放进各自的文件框，框菜单里的「粘贴」有图片时也点得动。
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
from PySide6.QtCore import QCoreApplication, QEvent, QMimeData, QUrl  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget  # noqa: E402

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


def _image(color: str = "#3366cc") -> QImage:
    img = QImage(40, 30, QImage.Format.Format_RGB32)
    img.fill(QColor(color))
    return img


def _image_mime(text: str = "", urls=()) -> QMimeData:
    mime = QMimeData()
    mime.setImageData(_image())
    if text:
        mime.setText(text)
    if urls:
        mime.setUrls([QUrl.fromLocalFile(str(u)) for u in urls])
    return mime


def _put_image() -> None:
    QApplication.clipboard().setImage(_image())


def _pasted_dir() -> Path:
    from bll.config import data_path

    return data_path("cache", "pasted")


# ---------------------------------------------------------------- 认图片

def test_only_an_image_without_text_or_files_counts_as_an_image(tmp_path) -> None:
    from ui.widgets.paste_files import image_in

    assert image_in(_image_mime()) is not None
    assert image_in(_image_mime(text="单价\t数量\n700\t2")) is None, "Excel 复制的一段表格附着的那张图不算"
    f = tmp_path / "图.png"
    f.write_bytes(b"x")
    assert image_in(_image_mime(urls=[f])) is None, "有文件就按文件收"
    text = QMimeData()
    text.setText("一段字")
    assert image_in(text) is None and image_in(None) is None


def test_clipboard_image_reads_a_screenshot_and_not_a_text_copy() -> None:
    from ui.widgets.paste_files import clipboard_image, has_clipboard_files, has_clipboard_image

    _put_image()
    assert has_clipboard_image() and not has_clipboard_files()
    assert clipboard_image().size().width() == 40
    QApplication.clipboard().setText("只是一段字")
    assert not has_clipboard_image()


# ---------------------------------------------------------------- 存图

def test_save_image_writes_a_png_under_the_data_disk_cache(monkeypatch) -> None:
    from bll import clock
    from ui.widgets.paste_files import save_image

    monkeypatch.setattr(clock, "stamp", lambda: "20261021_153012")
    path, why = save_image(_image())
    assert why == "" and Path(path).parent == _pasted_dir()
    assert Path(path).name == "粘贴的图片_20261021_153012.png"
    assert QImage(path).size().width() == 40, "存的是那张图本身"
    second, _ = save_image(_image("#cc3333"))
    assert Path(second).name == "粘贴的图片_20261021_153012_2.png", "同一秒两张不撞名"


def test_save_image_does_not_create_a_missing_data_root(monkeypatch, tmp_path) -> None:
    import bll.config as cfg_mod
    from ui.widgets.paste_files import save_image

    gone = tmp_path / "不在的盘"
    monkeypatch.setattr(cfg_mod, "_data_root", lambda: gone)
    path, why = save_image(_image())
    assert path == "" and str(gone) in why
    assert not gone.exists(), "数据根目录不在时不替它建（2026-09-11 那次事故）"


# ---------------------------------------------------------------- PasteFiles

class _ImagePage(QWidget):
    def __init__(self):
        super().__init__()
        self.files: list = []
        self.images: list = []

    def paste_files(self, rows, paths):
        self.files.append((rows, paths))
        return "收下了文件"

    def paste_image(self, image):
        self.images.append(image)
        return "收下了图片"


class _FilesOnlyPage(QWidget):
    def __init__(self):
        super().__init__()
        self.files: list = []

    def paste_files(self, rows, paths):
        self.files.append((rows, paths))
        return "收下了文件"


def _window(page):
    from ui.widgets.paste_files import PasteFiles

    win = QWidget()
    QVBoxLayout(win).addWidget(page)
    paster = PasteFiles(win, lambda: page)
    _MADE.append(win)
    return paster


def test_the_shortcut_is_armed_for_an_image_and_hands_it_to_paste_image() -> None:
    page = _ImagePage()
    paster = _window(page)
    QApplication.clipboard().setText("只是一段字")
    assert not paster._shortcut.isEnabled()                               # noqa: SLF001
    _put_image()
    assert paster._shortcut.isEnabled()                                   # noqa: SLF001
    assert paster.paste() == "收下了图片"
    assert len(page.images) == 1 and page.files == [], "图片不当文件交给 paste_files"
    QApplication.clipboard().setMimeData(_image_mime(text="一段字"))
    assert not paster._shortcut.isEnabled(), "带字的不算图片"            # noqa: SLF001


def test_pages_without_paste_image_do_not_take_images() -> None:
    page = _FilesOnlyPage()
    paster = _window(page)
    _put_image()
    assert paster.paste() == "" and page.files == []
    assert not _pasted_dir().exists(), "没人收就不存图"


# ---------------------------------------------------------------- 输入框

def test_the_notes_input_turns_a_pasted_image_into_a_file() -> None:
    from ui.widgets.prompt_box import ChatInput

    box = ChatInput(takes_images=True)
    _MADE.append(box)
    got = []
    box.files_dropped.connect(got.append)
    mime = _image_mime()
    assert box.canInsertFromMimeData(mime)
    box.insertFromMimeData(mime)
    assert len(got) == 1 and Path(got[0][0]).parent == _pasted_dir()
    assert box.toPlainText() == "", "不插字"
    text = QMimeData()
    text.setText("一段话")
    box.insertFromMimeData(text)
    assert box.toPlainText() == "一段话" and len(got) == 1


def test_the_notes_input_says_why_when_the_image_cannot_be_saved(monkeypatch, tmp_path) -> None:
    import bll.config as cfg_mod
    from ui.widgets.prompt_box import ChatInput

    monkeypatch.setattr(cfg_mod, "_data_root", lambda: tmp_path / "不在的盘")
    box = ChatInput(takes_images=True)
    _MADE.append(box)
    got, failed = [], []
    box.files_dropped.connect(got.append)
    box.paste_failed.connect(failed.append)
    box.insertFromMimeData(_image_mime())
    assert got == [] and failed and "不在的盘" in failed[0]


def test_chat_and_home_inputs_still_ignore_images() -> None:
    from ui.widgets.prompt_box import ChatInput

    box = ChatInput()
    _MADE.append(box)
    got = []
    box.files_dropped.connect(got.append)
    mime = _image_mime()
    assert not box.canInsertFromMimeData(mime)
    box.insertFromMimeData(mime)
    assert got == [] and box.toPlainText() == ""


# ---------------------------------------------------------------- 各页的文件框

def _is_pasted(path: str) -> bool:
    p = Path(path)
    return p.parent == _pasted_dir() and p.suffix == ".png" and p.is_file()


def test_the_organize_page_puts_a_pasted_image_into_the_source_box(monkeypatch) -> None:
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    page._exec_dialogs = False                                          # noqa: SLF001
    _MADE.append(page)
    # 指针停在「当版式的空白表」那个框上也不放进那里：那个框只收 xlsx
    monkeypatch.setattr(page._tpl_box, "underMouse", lambda: True)      # noqa: SLF001
    monkeypatch.setattr(page._tpl_box, "isVisible", lambda: True)       # noqa: SLF001
    page.paste_image(_image())
    paths = page._src_box.paths()                                       # noqa: SLF001
    assert len(paths) == 1 and _is_pasted(paths[0])
    assert page._tpl_box.paths() == []                                  # noqa: SLF001
    # 「临时信息」那个小框上粘一张图：同样进框
    page._src_box._notes.insertFromMimeData(_image_mime())              # noqa: SLF001
    assert len(page._src_box.paths()) == 2                              # noqa: SLF001
    assert page._src_box.notes_text() == ""                             # noqa: SLF001


def test_the_organize_page_says_why_when_the_image_cannot_be_saved(monkeypatch, tmp_path) -> None:
    import bll.config as cfg_mod
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    page._exec_dialogs = False                                          # noqa: SLF001
    _MADE.append(page)
    monkeypatch.setattr(cfg_mod, "_data_root", lambda: tmp_path / "不在的盘")
    said = page.paste_image(_image())
    assert "不在的盘" in said and page._hint.text() == said            # noqa: SLF001
    page._src_box._notes.insertFromMimeData(_image_mime())              # noqa: SLF001
    assert "不在的盘" in page._hint.text() and page._src_box.paths() == []   # noqa: SLF001


def test_the_organize_source_menu_pastes_an_image(monkeypatch) -> None:
    from PySide6.QtWidgets import QMenu

    from activity.format_activity import FormatActivity

    page = FormatActivity()
    page._exec_dialogs = False                                          # noqa: SLF001
    _MADE.append(page)
    made = []
    real = QMenu.addAction

    def spy(self, *args, **kwargs):
        act = real(self, *args, **kwargs)
        made.append(act)
        return act

    monkeypatch.setattr(QMenu, "addAction", spy)
    _put_image()
    page._show_source_menu()                                            # noqa: SLF001
    acts = {a.text(): a for a in made}
    assert acts["粘贴"].isEnabled(), "只有一张图时「粘贴」也点得动"
    page._on_source_menu_picked(acts["粘贴"], acts["从这一单的文件里选（含云端）"],   # noqa: SLF001
                                acts["从电脑上选"], acts["清空这个框"], acts["粘贴"])
    paths = page._src_box.paths()                                       # noqa: SLF001
    assert len(paths) == 1 and _is_pasted(paths[0])


def test_the_check_page_pastes_an_image_into_a_box(monkeypatch) -> None:
    from activity.check_activity import CheckActivity

    page = CheckActivity()
    page._exec_dialogs = False                                          # noqa: SLF001
    page.set_auto_box_check(False)
    _MADE.append(page)
    page.paste_image(_image())
    first, second = page._boxes[0], page._boxes[1]                      # noqa: SLF001
    assert len(first.paths()) == 1 and _is_pasted(first.paths()[0]), "指针不在框上：第一个空框"
    assert second.paths() == []
    # 框菜单里的「粘贴」：放进点开的那个框
    _put_image()
    menu = page.show_box_menu(second)
    paste = next(a for a in menu.actions() if a.text() == "粘贴")
    assert paste.isEnabled()
    paste.trigger()
    assert len(second.paths()) == 1 and _is_pasted(second.paths()[0])
    assert len(first.paths()) == 1


def test_the_new_folder_panel_takes_pasted_images_and_local_files(tmp_path) -> None:
    from activity.eye_new_folder import NewFolderPanel

    panel = NewFolderPanel()
    panel._exec_dialogs = False                                         # noqa: SLF001
    _MADE.append(panel)
    panel.paste_image(_image())
    paths = panel._box.paths()                                          # noqa: SLF001
    assert len(paths) == 1 and _is_pasted(paths[0])
    f = tmp_path / "合同.pdf"
    f.write_bytes(b"%PDF-1.4")
    assert "收进 1 份文件" in panel.paste_files([], [str(f)])
    assert len(panel._box.paths()) == 2                                  # noqa: SLF001
    # 资源页复制的库里的文件不收（那些已经挂在别的单上）
    assert panel.paste_files([{"id": 3, "name": "合同.pdf"}], []) == ""
    assert len(panel._box.paths()) == 2                                  # noqa: SLF001


def test_ctrl_v_in_the_main_window_puts_a_screenshot_into_the_organize_box() -> None:
    from activity.main_window import MainWindow

    win = MainWindow()
    _MADE.append(win)
    win._go("format")                                                   # noqa: SLF001
    _put_image()
    assert win._paste_files._shortcut.isEnabled()                       # noqa: SLF001
    win._paste_files.paste()                                            # noqa: SLF001
    paths = win._pages["format"]._src_box.paths()                       # noqa: SLF001
    assert len(paths) == 1 and _is_pasted(paths[0])
