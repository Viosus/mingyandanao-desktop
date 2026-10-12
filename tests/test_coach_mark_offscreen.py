"""新手引导的气泡（`ui/widgets/coach_mark.py`）与侧栏的 `hold_open`（2026-10-11）。

锁的都是**意图**：
- 它是主窗口名下的一扇 `Tool | 无边框 | 不抢焦点` 小窗，不半透明（Win7 没开桌面合成时透明的地方会变黑）；
- `mark_anchor` / `find_anchor` 一来一回找得回同一个控件；
- `set_step` 换文案、「N / M」从 1 数起、最后一步键上写「知道了」；
- 锚点贴着可用区左边、右边、底边时气泡照样整个落在可用区里；`point_at(None)` 居中压在主窗口上，
  主窗口挪了 `reposition()` 跟着挪；
- 「下一步」「跳过」两颗键、Esc 各发各的信号；
- 铁律 5 / 12：键上只有名字（够短、不带句读）、标签里一个图形记号都没有；
- 侧栏 `hold_open(True)` 当场展开、`_maybe_collapse` 到点也不收；`hold_open(False)` 鼠标不在栏上就收。

等事件一律 `processEvents`（PySide2 的 QTest 没有 `qWait`）。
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

from PySide6.QtCore import QEvent, QRect, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget  # noqa: E402

from bll.onboarding.tour import BTN_DONE, BTN_NEXT, BTN_SKIP  # noqa: E402
from bll.widgets.theme import T  # noqa: E402
from ui.widgets.coach_mark import TOUR_ANCHOR_PROP, CoachMark, find_anchor, mark_anchor  # noqa: E402
from ui.widgets.sidebar import SIDEBAR_WIDTH, Sidebar  # noqa: E402
from tests.test_no_hints_ui import _is_name  # noqa: E402
from tests.test_plain_text_ui import _offenders  # noqa: E402

_app = QApplication.instance() or QApplication([])

#: 一块够大的「屏幕」：离屏平台的屏只有 800x600，主窗口摆大一点就会被钳位，所以可用区一律明给
AREA = QRect(0, 0, 1600, 900)


@pytest.fixture()
def owner():
    w = QWidget()
    w.setGeometry(300, 200, 800, 500)
    w.show()
    _app.processEvents()
    yield w
    w.close()


@pytest.fixture()
def mark(owner):
    m = CoachMark(owner)
    m.set_step("订单都住在「资源」里，一单一个文件夹。合同、料单、图纸往里拖就行。", 1, 11, False)
    yield m
    m.hide()
    m.deleteLater()
    _app.processEvents()


def _inside(area: QRect, w: QWidget) -> bool:
    g = w.frameGeometry()
    return area.contains(g, False)


# ---------------------------------------------------------------- 窗口本身

def test_mark_is_an_owned_tool_window_that_takes_no_focus(owner, mark) -> None:
    flags = mark.windowFlags()
    # 窗口类型那几位正好是 Tool（不是 Popup——Popup 会抓走键盘）
    assert (flags & Qt.WindowType.WindowType_Mask) == Qt.WindowType.Tool
    assert flags & Qt.WindowType.FramelessWindowHint
    assert flags & Qt.WindowType.WindowDoesNotAcceptFocus
    assert not (flags & Qt.WindowType.WindowStaysOnTopHint), "不置顶（会盖住别的程序）"
    assert mark.parent() is owner and mark.isWindow()
    assert not mark.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert mark.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert not mark.testAttribute(Qt.WidgetAttribute.WA_QuitOnClose)
    assert mark.objectName() == "coachMark"
    # 两颗键不要焦点也点得动（同眼睛的圆钮）
    for btn in mark.findChildren(QPushButton):
        assert btn.focusPolicy() == Qt.FocusPolicy.NoFocus


def test_anchor_roundtrip() -> None:
    root = QWidget()
    inner = QWidget(root)
    deep = QPushButton("x", inner)
    assert mark_anchor(deep, "confirm") is deep
    assert deep.property(TOUR_ANCHOR_PROP) == "confirm"
    assert find_anchor(root, "confirm") is deep
    assert find_anchor(root, "nope") is None
    assert find_anchor(None, "confirm") is None
    assert find_anchor(root, "") is None
    # 根自己打了记号也认
    mark_anchor(root, "page")
    assert find_anchor(root, "page") is root
    # 不动 objectName、不动它的字
    assert deep.objectName() == "" and deep.text() == "x"


# ---------------------------------------------------------------- 内容

def test_set_step_fills_text_counter_and_last_button(mark) -> None:
    text = mark.findChild(QLabel, "tourText")
    step = mark.findChild(QLabel, "tourStep")
    primary = mark.findChild(QPushButton, "tourPrimary")
    secondary = mark.findChild(QPushButton, "tourSecondary")
    assert "一单一个文件夹" in text.text()
    assert step.text() == "2 / 11"                     # index 从 0 起，显示从 1 起
    assert primary.text() == BTN_NEXT and secondary.text() == BTN_SKIP
    mark.set_step("认完了。", 10, 11, True)
    assert step.text() == "11 / 11"
    assert primary.text() == BTN_DONE
    mark.set_step("又回来了", 0, 11, False)
    assert primary.text() == BTN_NEXT and step.text() == "1 / 11"


def test_text_wraps_within_the_width_cap(mark) -> None:
    text = mark.findChild(QLabel, "tourText")
    assert text.wordWrap()
    assert text.maximumWidth() == T.px(360)
    assert mark.width() <= T.px(360) + 2 * T.px(14) + T.px(36) + 3 * T.px(10) + 8


# ---------------------------------------------------------------- 摆位

@pytest.mark.parametrize("anchor", [
    QRect(0, 300, 200, 40),              # 贴着左边（侧栏项那种窄锚）
    QRect(1400, 300, 200, 40),           # 贴着右边
    QRect(300, 860, 600, 40),            # 贴着底边（宽锚：头上）
    QRect(300, 0, 600, 40),              # 贴着顶边（宽锚：头上放不下，摆脚下）
    QRect(1560, 860, 40, 40),            # 右下角那一小块
    QRect(0, 0, 1600, 900),              # 锚点就是整块屏
])
def test_point_at_keeps_the_mark_inside_the_area(mark, anchor) -> None:
    mark.point_at(anchor, AREA)
    mark.show()
    _app.processEvents()
    assert _inside(AREA, mark), (anchor, mark.frameGeometry())


def test_narrow_anchor_gets_the_mark_beside_it_and_wide_anchor_above(mark) -> None:
    narrow = QRect(20, 300, 200, 40)
    mark.point_at(narrow, AREA)
    g = mark.frameGeometry()
    assert g.x() >= narrow.x() + narrow.width(), "窄锚：摆在它右边"
    assert g.y() < narrow.center().y() < g.y() + g.height(), "竖向居中"
    assert mark._side == "left"                          # noqa: SLF001 - 三角朝左指着锚
    wide = QRect(300, 600, 800, 200)
    mark.point_at(wide, AREA)
    g = mark.frameGeometry()
    assert g.y() + g.height() <= wide.y(), "宽锚：摆在它头上"
    assert mark._side == "bottom"                        # noqa: SLF001
    assert g.x() < wide.center().x() < g.x() + g.width()
    # 头上放不下就摆脚下，三角翻到顶上
    mark.point_at(QRect(300, 0, 800, 40), AREA)
    assert mark._side == "top"                           # noqa: SLF001
    assert mark.frameGeometry().y() >= 40
    # 右边放不下换到左边，三角翻到右边
    mark.point_at(QRect(1500, 300, 100, 40), AREA)
    assert mark._side == "right"                         # noqa: SLF001
    assert mark.frameGeometry().x() + mark.width() <= 1500


def test_point_at_none_centres_over_the_owner_and_reposition_follows_it(owner, mark) -> None:
    mark.point_at(None, AREA)
    own = owner.frameGeometry()
    g = mark.frameGeometry()
    assert abs(g.center().x() - own.center().x()) <= 1
    assert abs(g.center().y() - own.center().y()) <= 1
    assert mark._side == ""                              # noqa: SLF001 - 没有三角

    owner.move(owner.x() + 100, owner.y() + 60)
    _app.processEvents()
    mark.reposition()
    g2 = mark.frameGeometry()
    assert g2.center().x() - g.center().x() == 100
    assert g2.center().y() - g.center().y() == 60


def test_reposition_without_a_point_at_does_nothing(owner) -> None:
    m = CoachMark(owner)
    before = m.pos()
    m.reposition()
    assert m.pos() == before
    m.deleteLater()


def test_set_step_while_shown_keeps_the_mark_pointed(mark) -> None:
    anchor = QRect(20, 300, 200, 40)
    mark.point_at(anchor, AREA)
    mark.show_quietly()
    _app.processEvents()
    mark.set_step("短的", 2, 11, False)
    g = mark.frameGeometry()
    assert g.x() >= anchor.x() + anchor.width() and _inside(AREA, mark)


# ---------------------------------------------------------------- 信号

def test_buttons_and_escape_emit_the_signals(owner, mark) -> None:
    got: list[str] = []
    mark.advance.connect(lambda: got.append("advance"))
    mark.skip.connect(lambda: got.append("skip"))
    mark.point_at(None, AREA)
    mark.show_quietly()
    _app.processEvents()
    mark.findChild(QPushButton, "tourPrimary").click()
    mark.findChild(QPushButton, "tourSecondary").click()
    QTest.keyClick(mark, Qt.Key.Key_Escape)
    assert got == ["advance", "skip", "skip"]
    # 主窗口上的 Esc 也算跳过（气泡不抢焦点，键盘在主窗口那边）——只在气泡露着时
    owner.activateWindow()
    _app.processEvents()
    QTest.keyClick(owner, Qt.Key.Key_Escape)
    assert got == ["advance", "skip", "skip", "skip"]
    mark.hide()
    _app.processEvents()
    QTest.keyClick(owner, Qt.Key.Key_Escape)
    assert got == ["advance", "skip", "skip", "skip"], "藏着的时候主窗口的 Esc 与它无关"


def test_show_quietly_hands_activation_back(owner, mark) -> None:
    owner.activateWindow()
    _app.processEvents()
    mark.point_at(None, AREA)
    mark.show_quietly()
    _app.processEvents()
    assert not mark.isHidden()
    assert QApplication.activeWindow() is owner


# ---------------------------------------------------------------- 铁律 5 / 12

def test_button_texts_are_names_and_labels_carry_no_pictographs(mark) -> None:
    for btn in mark.findChildren(QPushButton):
        assert _is_name(btn.text()), btn.text()
        assert btn.toolTip() == "", "键上只有名字，没有悬停（铁律 12）"
    mark.set_step("认完了。忘了随时来问我。", 10, 11, True)
    pairs = [("按钮", b.text()) for b in mark.findChildren(QPushButton)]
    pairs += [("文字", lb.text()) for lb in mark.findChildren(QLabel)]
    assert _offenders(pairs) == []


def test_the_module_writes_no_eye_token_literals() -> None:
    """眼睛的蓝只在 eye_* 模块里取（tests/test_single_accent.py 扫的就是这一条）。"""
    src = (ROOT / "ui" / "widgets" / "coach_mark.py").read_text(encoding="utf-8")
    assert '"eye.' not in src and "'eye." not in src


# ---------------------------------------------------------------- 侧栏 hold_open

_ALL = ["home", "orders", "chat", "format", "check", "kb", "customers", "meetings", "settings"]


@pytest.fixture()
def bar():
    b = Sidebar(pages=_ALL)
    b.resize(b.width(), 800)
    b.move(400, 300)                   # 离开离屏光标停着的 (10, 10)，别一露面就 underMouse
    b.show()
    _app.processEvents()
    b.set_collapsed(True)
    QApplication.sendEvent(b, QEvent(QEvent.Type.Leave))
    yield b
    b.close()


def test_hold_open_expands_and_blocks_the_collapse(bar) -> None:
    assert bar.is_rail()
    widths: list[int] = []
    bar.width_changed.connect(widths.append)
    bar.hold_open(True)
    assert not bar.is_rail()
    assert bar.width() == T.px(SIDEBAR_WIDTH)
    assert widths and widths[-1] == T.px(SIDEBAR_WIDTH), "宽度变了照旧发 width_changed"
    # 鼠标走开：收起计时器到点也不收，只是再等一轮
    QApplication.sendEvent(bar, QEvent(QEvent.Type.Leave))
    bar._maybe_collapse()                                 # noqa: SLF001
    assert not bar.is_rail() and bar.width() == T.px(SIDEBAR_WIDTH)
    assert bar._collapse_timer.isActive()                 # noqa: SLF001
    # 展开计时器到点也无事（已经展开着）
    bar._on_expand_timer()                                # noqa: SLF001
    assert not bar.is_rail()


def test_hold_open_off_collapses_when_the_mouse_is_away(bar) -> None:
    bar.hold_open(True)
    assert not bar.is_rail()
    QApplication.sendEvent(bar, QEvent(QEvent.Type.Leave))
    bar.hold_open(False)
    assert bar.is_rail() and bar.width() == T.sider_width
    # 松开之后鼠标走开那条路照常收
    bar.set_collapsed(False)
    QApplication.sendEvent(bar, QEvent(QEvent.Type.Leave))
    bar._maybe_collapse()                                 # noqa: SLF001
    assert bar.is_rail()
