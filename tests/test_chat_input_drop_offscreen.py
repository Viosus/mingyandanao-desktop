"""会话输入框收文件（2026-09-26 第二轮 S2 第 7 步）：拖到输入框上 / 粘贴进来的本机文件是交文件，不是插路径。

堵的洞：QPlainTextEdit 缺省把带文件网址的 mime 当成能插的文字，丢到正在打字的那个框上，正文里
多出一行 `file:///C:/x/料单.xls`——页面上唯一一块「收下了却办错事」的地方（`drag_feedback` 文件头
2026-09-15 那版还把它记成既成事实）。

锁：
- `ChatInput.insertFromMimeData` 收到带本机文件的 mime：发 `files_dropped`、正文一个字不动；
  纯文字 mime 照旧插进正文；`canInsertFromMimeData` 两种情形各答各的；
- 对话页：一次**真的** Drop 事件落在 `_input` 上 → 出 FileDropCard（走 offer_files）、正文不变、
  页面的拖放灯当场灭（不等那 120ms）；
- 首页：Drop 落在会话框的输入框上 → 挂成一条附件（`PromptBox.paths()` 与 AttachmentChip 各一）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ui.widgets.prompt_box import AttachmentChip, ChatInput  # noqa: E402
from tests import probes_shell as ps  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _file_mime(*paths: Path) -> QMimeData:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    return mime


def _text_mime(text: str) -> QMimeData:
    mime = QMimeData()
    mime.setText(text)
    return mime


def _drop(box, mime: QMimeData) -> QDropEvent:
    """给输入框投一次真的拖放（DragEnter 再 Drop，走 viewportEvent → dropEvent → 文字控件那两个口），
    不是直接调方法。

    两条离屏实测出来的规矩（2026-09-26），改这里之前先读：
    - **投给 viewport，不是投给 QPlainTextEdit 本身**：真实拖放落在 viewport 上，
      QAbstractScrollArea 只把 viewport 收到的转给 `dropEvent`；投给外层控件 `sendEvent` 返回 False；
    - **先 DragEnter 再 Drop**：没进过场的 Drop 会被 Qt 丢掉（`sendEvent` 返回 False、正文不动），
      拿它当依据会把「没堵洞」也测成绿——同一份事件序列打在裸 QPlainTextEdit 上，
      正文前面就多出 `file:///…/a.xls`，这正是本文件要锁的洞。
    """
    enter = QDragEnterEvent(QPoint(6, 6), Qt.DropAction.CopyAction, mime,
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(box.viewport(), enter)
    event = QDropEvent(QPointF(6, 6), Qt.DropAction.CopyAction, mime,
                       Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(box.viewport(), event)
    _app.processEvents()
    return event


def test_the_same_events_on_a_bare_text_box_do_insert_the_path(tmp_path) -> None:
    """对照组：证明上面那套事件序列真能把洞照出来——裸 QPlainTextEdit 会把路径插进正文。
    这条红了说明事件没送到，其余用例的绿就不作数。"""
    from PySide6.QtWidgets import QPlainTextEdit

    box = QPlainTextEdit()
    box.setPlainText("半句")
    mime = _file_mime(tmp_path / "a.xls")
    _drop(box, mime)
    assert "a.xls" in box.toPlainText() and box.toPlainText().endswith("半句")


def _norm(paths) -> list:
    # QUrl.toLocalFile 在 Windows 上给的是正斜杠，比字符串前先归一
    return [Path(p) for p in paths]


# ---------------------------------------------------------------- ChatInput 本身

def test_file_mime_is_handed_over_and_never_inserted_as_text(tmp_path) -> None:
    box = ChatInput()
    box.setPlainText("已经打了半句")
    got: list = []
    box.files_dropped.connect(got.append)

    box.insertFromMimeData(_file_mime(tmp_path / "料单.xls", tmp_path / "合同.pdf"))

    assert [_norm(b) for b in got] == [[tmp_path / "料单.xls", tmp_path / "合同.pdf"]]
    assert box.toPlainText() == "已经打了半句", "文件的路径被插成了正文"


def test_text_mime_still_goes_into_the_box() -> None:
    box = ChatInput()
    got: list = []
    box.files_dropped.connect(got.append)

    box.insertFromMimeData(_text_mime("你好"))

    assert box.toPlainText() == "你好"
    assert got == [], "一段文字被当成了文件"


def test_can_insert_answers_for_both_kinds(tmp_path) -> None:
    box = ChatInput()
    assert box.canInsertFromMimeData(_file_mime(tmp_path / "a.xls")) is True
    assert box.canInsertFromMimeData(_text_mime("字")) is True
    # 什么都没带的 mime 交给 Qt 缺省：既没字也没文件，不能插
    assert box.canInsertFromMimeData(QMimeData()) is False


def test_a_real_drop_event_on_the_box_goes_the_same_way(tmp_path) -> None:
    """走真的 Drop 事件（不是直接调 insertFromMimeData）：拖放那条路在 Qt 里也落到这两个口上。"""
    box = ChatInput()
    box.setPlainText("半句")
    got: list = []
    box.files_dropped.connect(got.append)

    mime = _file_mime(tmp_path / "a.xls")
    _drop(box, mime)

    assert [_norm(b) for b in got] == [[tmp_path / "a.xls"]]
    assert box.toPlainText() == "半句"


# ---------------------------------------------------------------- 对话页

def test_a_drop_on_the_chat_input_makes_a_card_and_turns_the_light_off(tmp_path) -> None:
    """2026-12-14 起落在输入框上的文件先挂在输入框上面那一格（`AttachTray`），发出那一句时才摆进消息列。"""
    from activity.chat_activity import ChatActivity
    from ui.widgets.chat_attach_tray import TrayChip

    page = ChatActivity()
    page._exec_dialogs = False                                   # noqa: SLF001
    f = tmp_path / "料单.xls"
    f.write_bytes(b"x")

    # 指针先从页面上过：灯亮着
    page.page_drag_over(True)
    assert page.property("dragOver") == "true"

    mime = _file_mime(f)
    _drop(page._input, mime)                                     # noqa: SLF001

    chips = page._tray.findChildren(TrayChip)                     # noqa: SLF001
    assert len(chips) == 1 and not page._tray.isHidden(), "文件落在输入框上没挂上"  # noqa: SLF001
    entries = [e for rows in page._tray_items.values() for e in rows]   # noqa: SLF001
    assert _norm([entries[0].path]) == [f]
    assert page._input.toPlainText() == "", "路径被插进了正文"     # noqa: SLF001
    assert page.property("dragOver") == "false", "文件收下了灯还亮着"
    assert not page._drag_off_timer().isActive(), "灯是延迟灭的——文件已经到手，该当场灭"  # noqa: SLF001
    page.deleteLater()
    _app.processEvents()


def test_the_file_button_is_a_plus_icon_that_still_says_file(tmp_path) -> None:
    """「文件」键换成加号图标：属性名、读屏名、点了走 _pick_from_disk 一样不变。

    2026-09-28 铁律 12：图标键的悬停就是它的名字「文件」，不再接「：从电脑上选……也可以拖……」。
    交给模型的那句（apply_params 的返回值）不在射程里，照旧说得出两种放法。"""
    from activity.chat_activity import ChatActivity
    from ui.widgets.line_icons import IconButton

    page = ChatActivity()
    btn = page._file_btn                                         # noqa: SLF001
    assert isinstance(btn, IconButton) and ps.icon_name(btn) == "plus"
    assert btn.accessibleName() == "文件"
    assert btn.toolTip() == "文件"
    # 指路的话跟着换：界面上已经没有写着「文件」两个字的键了
    said = page.apply_params({"focus": "import"})
    assert "加号" in said and "「文件」" not in said
    page.deleteLater()
    _app.processEvents()


# ---------------------------------------------------------------- 首页

def test_a_drop_on_the_home_prompt_input_becomes_an_attachment_chip(tmp_path) -> None:
    from activity.home_activity import HomeActivity

    home = HomeActivity()
    home._exec_dialogs = False                                   # noqa: SLF001
    home._prompt._exec_dialogs = False                           # noqa: SLF001
    f = tmp_path / "下单资料.pdf"
    f.write_bytes(b"x")

    mime = _file_mime(f)
    _drop(home._prompt._input, mime)                             # noqa: SLF001

    assert _norm(home._prompt.paths()) == [f]                    # noqa: SLF001
    chips = home._prompt.findChildren(AttachmentChip)            # noqa: SLF001
    assert [_norm([c.path]) for c in chips] == [[f]]
    assert home._prompt.text() == "", "路径被插进了会话框的正文"   # noqa: SLF001
    home.deleteLater()
    _app.processEvents()
