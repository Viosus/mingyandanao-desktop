"""按住页签拖——控件那一半（离屏，2026-09-28）。

用户：「虽然有了标签页，但是没法拖拽标签页进行左右分页或者客户端多开。」拖的手势在
`ui/widgets/tab_strip.py`（按住页签的鼠标抓取，不用 QDrag），影子与落点那块在
`ui/widgets/tab_drag.py`；拖到哪儿算什么由壳层判，不在这里测。

锁的事：
1. 没挪够 `startDragDistance` 仍是一次点击；挪够了才拖起来，拖过的那一下永远不发 `activated`
   （光标拖回签上也不会把按下态再点亮）；
2. `drag_started / drag_moved / drag_released` 带的是**全局**坐标，拖到窗口外面也照样送回来；
3. 取消的每一条路（Esc 走键盘抓取、左键没按着的移动、应用不在前台、正拖的签被拿掉、这排藏起来、
   关掉拖、壳层直接取消）都只发一次 `drag_cancelled`，取消之后的松手不会变成点击；
4. 每一条收尾的路都把光标还回去（只还自己压的那一层）、放开键盘、收掉插入线；
5. `insert_index_at` 数缝（按滚动量换算），`moved_order` 换成新先后，插入线竖在那个缝上；
6. `set_visible_keys`：摆在屏幕上的几签都铺底，底边那道强调色只给当前那一签；"split" 状态签上多一枚
   画出来的小标；
7. 右键一签发 `context_requested(key, 全局点)`；这排空白处 `chromeDrag="on"`、边缘指路标 `"off"`；
8. 影子：不透明的顶层单例、只藏不删、从不抢焦点、鼠标穿过去、不压在光标底下、没有字；
   落点：工作区里的子控件、对鼠标透明、半透明强调色 + 2px 描边、没有字；另一种样子是居中一扇小窗的轮廓
   （工作区中间那一段 = 开到单独的窗口，2026-09-28 第三波），与半边分得开；
9. 这排记得这一趟是在哪儿按下去的（`drag_press_global`，单独窗口跟着光标走时拿它当原点）。

**鼠标一律从 `windowHandle()` 送（或手搓 QMouseEvent 直接送给按钮）**：`QTest.mouseMove(widget)`
在 PySide2 上什么都不送（Qt5 那边只是 `QCursor::setPos`），Win7 版就测不到了。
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
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QSize, Qt  # noqa: E402
from PySide6.QtGui import QColor, QContextMenuEvent, QMouseEvent, QPixmap  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QAbstractButton, QApplication, QWidget  # noqa: E402
from tests import probes_shell as ps  # noqa: E402

_app = QApplication.instance() or QApplication([])

_LEFT = Qt.MouseButton.LeftButton
_NOMOD = Qt.KeyboardModifier.NoModifier


# ---------------------------------------------------------------- 帮手

def _make_strip(width: int = 600, count: int = 3, title: str = "页"):
    from ui.widgets.tab_strip import TabStrip

    strip = TabStrip()
    strip.resize(width, strip.height())
    strip.set_tabs([(f"k{i}", f"{title}{i}", "") for i in range(count)])
    strip.show()
    _app.processEvents()
    return strip


@pytest.fixture
def strip():
    s = _make_strip()
    yield s
    s.cancel_drag()
    s.close()
    _app.processEvents()


class _Rec:
    """把这排的每个信号记下来。"""

    def __init__(self, strip) -> None:
        self.activated, self.closed = [], []
        self.started, self.moved, self.released, self.cancelled, self.context = [], [], [], [], []
        strip.activated.connect(self.activated.append)
        strip.close_requested.connect(self.closed.append)
        strip.drag_started.connect(self.started.append)
        strip.drag_moved.connect(lambda k, p: self.moved.append((k, QPoint(p))))
        strip.drag_released.connect(lambda k, p: self.released.append((k, QPoint(p))))
        strip.drag_cancelled.connect(self.cancelled.append)
        strip.context_requested.connect(lambda k, p: self.context.append((k, QPoint(p))))


def _at(strip, key: str, fx: float = 0.25) -> QPoint:
    """某一签上一个点，换算成这排（它就是顶层窗）的坐标；缺省在左边四分之一处，避开关闭标。"""
    btn = strip.tab_button(key)
    return btn.mapTo(strip, QPoint(max(2, int(btn.width() * fx)), btn.height() // 2))


def _press(strip, pos: QPoint) -> None:
    QTest.mousePress(strip.windowHandle(), _LEFT, _NOMOD, pos)
    _app.processEvents()


def _move(strip, pos: QPoint) -> None:
    QTest.mouseMove(strip.windowHandle(), pos)
    _app.processEvents()


def _release(strip, pos: QPoint) -> None:
    QTest.mouseRelease(strip.windowHandle(), _LEFT, _NOMOD, pos)
    _app.processEvents()


def _start_drag(strip, key: str = "k0") -> QPoint:
    """按住某一签往下拖一大截（够起拖距离），回拖到的那个点（这排的坐标）。"""
    p = _at(strip, key)
    _press(strip, p)
    far = p + QPoint(0, QApplication.startDragDistance() + 30)
    _move(strip, far)
    return far


def _cursor_shape():
    cur = QApplication.overrideCursor()
    return None if cur is None else cur.shape()


def _near(a: QColor, b: QColor, tol: int = 10) -> bool:
    return (abs(a.red() - b.red()) <= tol and abs(a.green() - b.green()) <= tol
            and abs(a.blue() - b.blue()) <= tol)


def _token(name: str) -> QColor:
    from ui.widgets.line_icons import token_color

    return token_color(name)


# ---------------------------------------------------------------- 1. 点与拖

def test_a_move_below_the_drag_distance_is_still_a_click(strip) -> None:
    rec = _Rec(strip)
    p = _at(strip, "k1")
    _press(strip, p)
    _move(strip, p + QPoint(QApplication.startDragDistance() - 1, 0))
    assert ps.dragging_key(strip) == "" and rec.started == []
    _release(strip, p + QPoint(QApplication.startDragDistance() - 1, 0))
    assert rec.activated == ["k1"], "手抖一下仍是一次点击"
    assert rec.released == [] and rec.cancelled == []


def test_dragging_past_the_distance_reports_global_points_and_is_not_a_click(strip) -> None:
    rec = _Rec(strip)
    btn = strip.tab_button("k0")
    base = _cursor_shape()
    far = _start_drag(strip, "k0")
    assert rec.started == ["k0"] and ps.dragging_key(strip) == "k0" and strip.is_dragging()
    assert not btn.isDown(), "拖起来那一刻按下态就收了"
    assert btn.is_dragging()
    assert rec.moved and rec.moved[-1] == ("k0", strip.mapToGlobal(far))
    assert _cursor_shape() == Qt.CursorShape.ClosedHandCursor
    assert QWidget.keyboardGrabber() is btn, "拖着的时候键盘抓在这颗签上（Esc 取消）"
    # 拖到窗口外面很远：隐式抓取照样把移动送回来，坐标是全局的
    outside = QPoint(2000, -300)
    _move(strip, outside)
    assert rec.moved[-1] == ("k0", strip.mapToGlobal(outside))
    _release(strip, outside)
    assert rec.released == [("k0", strip.mapToGlobal(outside))]
    assert rec.activated == [] and rec.cancelled == [], "拖过的那一下不是点击"
    assert ps.dragging_key(strip) == "" and not btn.is_dragging() and not btn.isDown()
    assert _cursor_shape() == base and QWidget.keyboardGrabber() is None
    # 收干净了：再普通地点一下照样是点击
    p = _at(strip, "k2")
    _press(strip, p)
    _release(strip, p)
    assert rec.activated == ["k2"]


def test_moving_back_over_the_tab_during_a_drag_does_not_press_it_again(strip) -> None:
    rec = _Rec(strip)
    btn = strip.tab_button("k1")
    p = _at(strip, "k1")
    _start_drag(strip, "k1")
    _move(strip, p)                                  # 光标回到签上
    assert not btn.isDown(), "QAbstractButton 不许把按下态再点亮"
    _release(strip, p)
    assert rec.activated == [] and rec.released and rec.released[-1][0] == "k1"


def test_the_close_mark_press_never_starts_a_drag(strip) -> None:
    rec = _Rec(strip)
    btn = strip.tab_button("k0")
    p = btn.mapTo(strip, btn.close_rect().center())
    _press(strip, p)
    _move(strip, p + QPoint(0, 60))
    assert rec.started == [] and ps.dragging_key(strip) == ""
    _release(strip, p + QPoint(0, 60))
    assert rec.closed == [] and rec.activated == [], "按在关闭标上、松在别处：什么都不算"
    _press(strip, p)
    _release(strip, p)
    assert rec.closed == ["k0"]


def test_a_middle_press_and_move_is_not_a_drag() -> None:
    s = _make_strip()
    try:
        rec = _Rec(s)
        p = _at(s, "k2")
        wh = s.windowHandle()
        QTest.mousePress(wh, Qt.MouseButton.MiddleButton, _NOMOD, p)
        QTest.mouseMove(wh, p + QPoint(0, 5))
        QTest.mouseRelease(wh, Qt.MouseButton.MiddleButton, _NOMOD, p + QPoint(0, 5))
        _app.processEvents()
        assert rec.started == [] and rec.closed == ["k2"], "中键松在签上照旧是关"
    finally:
        s.close()


def test_hand_built_mouse_events_drive_the_same_state_machine(strip) -> None:
    """不经过窗口、直接把手搓的 QMouseEvent 送给按钮：两个绑定上都走得通（Win7 版的测法）。"""
    rec = _Rec(strip)
    btn = strip.tab_button("k2")
    local = QPointF(8, btn.height() / 2)
    glob = QPointF(btn.mapToGlobal(QPoint(8, btn.height() // 2)))

    def send(kind, pos, gpos, button, buttons):
        QApplication.sendEvent(btn, QMouseEvent(kind, pos, gpos, button, buttons, _NOMOD))

    send(QMouseEvent.Type.MouseButtonPress, local, glob, _LEFT, _LEFT)
    step = QPointF(0, QApplication.startDragDistance() + 5)
    send(QMouseEvent.Type.MouseMove, local + step, glob + step, Qt.MouseButton.NoButton, _LEFT)
    assert rec.started == ["k2"]
    far = QPointF(1500, 900)
    send(QMouseEvent.Type.MouseMove, far, far, Qt.MouseButton.NoButton, _LEFT)
    assert rec.moved[-1] == ("k2", QPoint(1500, 900))
    send(QMouseEvent.Type.MouseButtonRelease, far, far, _LEFT, Qt.MouseButton.NoButton)
    assert rec.released == [("k2", QPoint(1500, 900))] and rec.activated == []


# ---------------------------------------------------------------- 2. 取消的每一条路

def _cancel_by_escape(strip, rec, far):
    QTest.keyClick(strip.windowHandle(), Qt.Key.Key_Escape)
    _app.processEvents()


def _cancel_by_lost_grab(strip, rec, far):
    btn = strip.tab_button("k0")
    pos = QPointF(btn.mapFrom(strip, far))
    glob = QPointF(strip.mapToGlobal(far))
    QApplication.sendEvent(btn, QMouseEvent(QMouseEvent.Type.MouseMove, pos, glob,
                                            Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
                                            _NOMOD))


def _cancel_by_app_inactive(strip, rec, far):
    _app.applicationStateChanged.emit(Qt.ApplicationState.ApplicationInactive)
    _app.applicationStateChanged.emit(Qt.ApplicationState.ApplicationActive)


def _cancel_by_removing_the_tab(strip, rec, far):
    strip.set_tabs([("k1", "页1", ""), ("k2", "页2", "")])
    _app.processEvents()


def _cancel_by_hiding(strip, rec, far):
    strip.hide()
    _app.processEvents()


def _cancel_by_disabling(strip, rec, far):
    strip.set_drag_enabled(False)


def _cancel_by_shell(strip, rec, far):
    assert strip.cancel_drag() is True
    assert strip.cancel_drag() is False, "没在拖了：再取消一次什么都不做"


@pytest.mark.parametrize("how", [_cancel_by_escape, _cancel_by_lost_grab, _cancel_by_app_inactive,
                                 _cancel_by_removing_the_tab, _cancel_by_hiding,
                                 _cancel_by_disabling, _cancel_by_shell],
                         ids=["esc", "lost-grab", "app-inactive", "tab-removed", "strip-hidden",
                              "drag-disabled", "shell"])
def test_every_cancel_path_cancels_once_and_cleans_up(how) -> None:
    s = _make_strip()
    try:
        rec = _Rec(s)
        base = _cursor_shape()
        far = _start_drag(s, "k0")
        s.set_insert_marker(1)
        assert ps.insert_marker_index(s) == 1
        how(s, rec, far)
        assert rec.cancelled == ["k0"], "取消只发一次"
        assert rec.released == []
        assert ps.dragging_key(s) == "" and not s.is_dragging()
        assert _cursor_shape() == base, "光标还回去了"
        assert QWidget.keyboardGrabber() is None, "键盘放开了"
        assert ps.insert_marker_index(s) == -1 and s._marker.isHidden(), "插入线收掉了"
        # 取消之后人手里的左键多半还按着：再移动、松在签上，不许变成一次点击
        if not s.isHidden() and s.tab_button("k0") is not None:
            p = _at(s, "k0")
            _move(s, p)
            _release(s, p)
        else:
            _release(s, QPoint(5, 5))
        assert rec.activated == [] and rec.released == [], "取消之后的松手被吞掉"
        assert rec.cancelled == ["k0"]
    finally:
        s.show()
        s.set_drag_enabled(True)
        s.close()
        _app.processEvents()


def test_after_a_cancel_the_next_click_works_again(strip) -> None:
    rec = _Rec(strip)
    far = _start_drag(strip, "k0")
    _cancel_by_escape(strip, rec, far)
    _release(strip, far)
    p = _at(strip, "k1")
    _press(strip, p)
    _release(strip, p)
    assert rec.activated == ["k1"]


def test_a_disabled_strip_turns_a_long_move_back_into_a_click(strip) -> None:
    rec = _Rec(strip)
    strip.set_drag_enabled(False)
    p = _at(strip, "k1")
    _press(strip, p)
    _move(strip, p + QPoint(QApplication.startDragDistance() + 3, 0))
    assert rec.started == []
    _release(strip, p + QPoint(QApplication.startDragDistance() + 3, 0))
    assert rec.activated == ["k1"], "关掉拖之后仍是 QAbstractButton 那一套：松在签上就是点击"


# ---------------------------------------------------------------- 3. 光标

def test_the_cursor_turns_forbidden_where_nothing_can_land_and_comes_back(strip) -> None:
    base = _cursor_shape()
    strip.set_drag_allowed(False)
    assert _cursor_shape() == base, "没在拖：不碰光标"
    far = _start_drag(strip, "k1")
    strip.set_drag_allowed(False)
    assert _cursor_shape() == Qt.CursorShape.ForbiddenCursor
    strip.set_drag_allowed(True)
    assert _cursor_shape() == Qt.CursorShape.ClosedHandCursor
    strip.set_drag_allowed(False)
    _release(strip, far)
    assert _cursor_shape() == base, "松手：只还自己压的那一层"


def test_the_cursor_restore_leaves_someone_elses_override_alone(strip) -> None:
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        far = _start_drag(strip, "k0")
        assert _cursor_shape() == Qt.CursorShape.ClosedHandCursor
        _release(strip, far)
        assert _cursor_shape() == Qt.CursorShape.WaitCursor, "别人压的那一层原样留着"
    finally:
        QApplication.restoreOverrideCursor()


# ---------------------------------------------------------------- 4. 插到哪个缝

def test_insert_index_at_counts_gaps_and_follows_the_scroll_offset() -> None:
    from bll.widgets.theme import T

    # 2026-10-26 页签放大（一签最宽 220）：这排要露得出前三签，又放不下八签
    s = _make_strip(width=T.px(720), count=8, title="很长的页面标题第")
    try:
        assert s.content_width() > s.width()
        for i, key in enumerate(s.keys()[:3]):
            btn = s.tab_button(key)
            left = s.mapToGlobal(btn.geometry().topLeft() + QPoint(3, 5))
            right = s.mapToGlobal(btn.geometry().topRight() + QPoint(-3, 5))
            assert s.insert_index_at(left) == i, key
            assert s.insert_index_at(right) == i + 1, key
        assert s.insert_index_at(s.mapToGlobal(QPoint(-500, 5))) == 0, "左边之外贴到最前一个露着的缝"
        # 滚到最后一签：同一个屏幕位置指的是后面的缝
        s.set_current("k7")
        assert s.offset() > 0
        last = s.tab_button("k7")
        assert s.insert_index_at(s.mapToGlobal(last.geometry().topRight() + QPoint(-2, 5))) == 8
        assert s.insert_index_at(s.mapToGlobal(QPoint(s.width() + 400, 5))) == 8
        # 左边之外：贴到这排左边沿，按滚过之后露在那儿的那一签的中线分缝
        first_shown = next(k for k in s.keys() if s.tab_button(k).geometry().right() > 0)
        idx = s.keys().index(first_shown)
        g = s.tab_button(first_shown).geometry()
        want = idx if 0 < g.left() + g.width() / 2.0 else idx + 1
        assert s.insert_index_at(s.mapToGlobal(QPoint(-50, 5))) == want
    finally:
        s.close()


def test_moved_order_turns_a_gap_into_the_new_order() -> None:
    from ui.widgets.tab_strip import moved_order

    order = ["a", "b", "c"]
    assert moved_order(order, "a", 3) == ["b", "c", "a"]
    assert moved_order(order, "c", 0) == ["c", "a", "b"]
    assert moved_order(order, "b", 1) == order and moved_order(order, "b", 2) == order, "自己左右两个缝 = 没动"
    assert moved_order(order, "a", 2) == ["b", "a", "c"]
    assert moved_order(order, "x", 1) == ["a", "x", "b", "c"], "不在名单里的插进去"
    assert moved_order(order, "a", 99) == ["b", "c", "a"] and moved_order(order, "c", -5) == ["c", "a", "b"]
    assert order == ["a", "b", "c"], "不改传进来的那一份"


def test_the_insert_marker_stands_in_the_gap_and_follows_scrolling() -> None:
    from bll.widgets.theme import T
    from ui.widgets import tab_strip as ts

    s = _make_strip(width=T.px(420), count=8, title="很长的页面标题第")
    try:
        marker = s._marker
        assert marker.isHidden() and ps.insert_marker_index(s) == -1
        assert marker.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        s.set_insert_marker(1)
        a, b = s.tab_button("k0").geometry(), s.tab_button("k1").geometry()
        g = marker.geometry()
        assert not marker.isHidden() and ps.insert_marker_index(s) == 1
        assert g.width() == max(2, T.px(ts.MARKER_W)) and g.height() == s.height()
        assert a.right() - 2 <= g.center().x() <= b.left() + 2, "竖在第 0、1 两签之间的缝上"
        # 滚一下：还指着同一个缝（跟着挪）
        s.scroll_by(T.px(40))
        a, b = s.tab_button("k0").geometry(), s.tab_button("k1").geometry()
        g = marker.geometry()
        if b.left() >= 0:
            assert a.right() - 2 <= g.center().x() <= b.left() + 2
        s.scroll_by(-10000)
        s.set_insert_marker(0)
        assert marker.geometry().left() == 0, "最前那个缝贴着左边"
        s.set_current("k7")
        s.set_insert_marker(8)
        last = s.tab_button("k7").geometry()
        assert marker.geometry().right() >= last.right() - 2 and marker.geometry().right() <= s.width()
        s.set_insert_marker(-1)
        assert marker.isHidden()
        s.set_insert_marker(99)
        assert marker.isHidden() and ps.insert_marker_index(s) == -1, "越界的缝也收掉"
        # 插入线是画的强调色（颜色画的时候现取）
        s.set_insert_marker(2)
        img = marker.grab().toImage()
        assert _near(img.pixelColor(marker.width() // 2, marker.height() // 2), _token("accent.primary"))
    finally:
        s.close()


# ---------------------------------------------------------------- 5. 摆在屏幕上的几签、split 小标

def test_visible_tabs_are_filled_but_only_the_current_one_is_underlined(strip) -> None:
    from bll.widgets.theme import T
    from ui.widgets import tab_strip as ts

    strip.set_current("k0")
    strip.set_visible_keys(["k0", "k2", "nope", "k2"])
    assert strip.visible_keys() == ["k0", "k2"], "不认得的与重复的丢掉"
    k0, k1, k2 = (strip.tab_button(k) for k in ("k0", "k1", "k2"))
    assert ps.is_on_screen(k0) and ps.is_on_screen(k2) and not ps.is_on_screen(k1)

    def sample(btn):
        img = btn.grab().toImage()
        fill = img.pixelColor(max(1, T.px(ts.PAD_L) // 2), btn.height() // 2)
        bar = img.pixelColor(btn.width() // 2, btn.height() - 2)
        return fill, bar

    active, accent = _token("bg.active"), _token("accent.primary")
    f0, b0 = sample(k0)
    f1, _b1 = sample(k1)
    f2, b2 = sample(k2)
    assert _near(f0, active) and _near(f2, active), "摆在屏幕上的两签都铺底"
    assert not _near(f1, active), "没摆出来的那一签不铺"
    assert _near(b0, accent), "当前那一签底边一道强调色"
    assert not _near(b2, accent), "另一格那一签只铺底、没有那道强调色"
    # set_tabs 拿掉了的签也从名单里拿掉
    strip.set_tabs([("k0", "页0", ""), ("k1", "页1", "")])
    assert strip.visible_keys() == ["k0"]
    strip.set_visible_keys([])
    assert not ps.is_on_screen(strip.tab_button("k0"))


def test_the_split_state_paints_a_mark_like_the_window_state(strip) -> None:
    from bll.widgets.theme import T
    from ui.widgets import line_icons
    from ui.widgets import tab_strip as ts

    from PySide6.QtGui import QFontMetrics

    assert "split" in line_icons.ICON_NAMES
    btn = strip.tab_button("k1")
    plain_w = btn.sizeHint().width()
    plain = btn.grab().toImage()
    # 按标题实际的字宽算（2026-10-26 一签最窄 88 之后，「页1」这种短标题的普通签会被最窄值卡住，
    # 拿卡住之后的宽再加小标就不对了；全套跑时字体比单跑窄，正好卡住，单跑却过——别再按 plain_w 加）
    raw = (T.px(ts.PAD_L) + QFontMetrics(btn._text_font()).horizontalAdvance(btn.title())   # noqa: SLF001
           + T.px(ts.GAP) + T.px(ts.CLOSE_SIDE) + T.px(ts.PAD_R))
    clamp = lambda w: max(T.px(ts.TAB_MIN_W), min(w, T.px(ts.TAB_MAX_W)))      # noqa: E731
    assert plain_w == clamp(raw)
    strip.set_tab_state("k1", ts.STATE_SPLIT)
    assert btn.state() == "split"
    want = clamp(raw + T.px(ts.MARK_SIDE) + T.px(ts.GAP))
    assert btn.sizeHint().width() == want and want > plain_w, "小标占了标题前面那一截"
    assert btn.grab().toImage() != plain
    assert btn.text() == "" and btn.accessibleName() == "页1", "签上仍然不写字"
    strip.set_tab_state("k1", "")
    assert btn.sizeHint().width() == plain_w


# ---------------------------------------------------------------- 6. 右键与标题栏的拖窗属性

def test_right_click_reports_the_key_and_the_global_point(strip) -> None:
    rec = _Rec(strip)
    btn = strip.tab_button("k2")
    local = QPoint(6, 6)
    QApplication.sendEvent(btn, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, local,
                                                  btn.mapToGlobal(local)))
    assert rec.context == [("k2", btn.mapToGlobal(local))]
    assert rec.activated == [], "右键不切页"
    # 拖着的时候不冒菜单
    far = _start_drag(strip, "k0")
    QApplication.sendEvent(btn, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, local,
                                                  btn.mapToGlobal(local)))
    assert len(rec.context) == 1
    strip.cancel_drag()
    # 左键还按着：松开它（取消之后的松手被吞掉，不会变成点击）。不松的话 QTest 记着的
    # 「按着左键」会一直带到同一进程后面的用例里，它们的每一下 mouseMove 都成了拖着左键移动
    _release(strip, far)
    assert rec.activated == []
    assert QApplication.mouseButtons() == Qt.MouseButton.NoButton


def test_the_strip_background_drags_the_window_and_the_edge_zones_do_not(strip) -> None:
    from ui.widgets import tab_strip as ts

    assert ts.CHROME_DRAG_PROP == "chromeDrag"
    assert strip.property("chromeDrag") == "on"
    for side in ("left", "right"):
        assert ps.edge_zone(strip, side).property("chromeDrag") == "off"
    for key in strip.keys():
        assert isinstance(strip.tab_button(key), QAbstractButton), "签是按钮：标题栏那边当成可点的"


# ---------------------------------------------------------------- 7. 影子与落点

def _pixmap(w: int, h: int, color: str) -> QPixmap:
    pm = QPixmap(w, h)
    pm.fill(QColor(color))
    return pm


def test_the_ghost_is_an_opaque_top_level_singleton_that_never_takes_focus() -> None:
    from ui.widgets.tab_drag import TabDragGhost

    ghost = TabDragGhost.instance()
    assert TabDragGhost.instance() is ghost, "单例"
    assert ghost.isWindow() and ghost.parentWidget() is None
    flags = ghost.windowFlags()
    for flag in (Qt.WindowType.Tool, Qt.WindowType.FramelessWindowHint,
                 Qt.WindowType.WindowStaysOnTopHint, Qt.WindowType.WindowTransparentForInput,
                 Qt.WindowType.WindowDoesNotAcceptFocus):
        assert (flags & flag) == flag, flag
    assert ghost.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert not ghost.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground), "Win7 没有合成器：不透明"
    assert ghost.focusPolicy() == Qt.FocusPolicy.NoFocus
    assert ghost.windowTitle() == "" and ghost.toolTip() == "" and ghost.accessibleName() == ""


def test_the_ghost_follows_the_cursor_without_sitting_under_it_and_hides_on_finish() -> None:
    from bll.widgets.theme import T
    from ui.widgets import tab_drag as td

    ghost = td.TabDragGhost.instance()
    try:
        tab = _pixmap(80, 28, "#336699")
        thumb = _pixmap(1200, 800, "#996633")
        cursor = QPoint(100, 100)
        ghost.start(tab, thumb, at=cursor)
        _app.processEvents()
        assert ghost.is_showing() and not ps.thumbnail_shown(ghost)
        pad = T.px(td.GHOST_PAD)
        assert ghost.size() == QSize(80 + 2 * pad, 28 + 2 * pad)
        assert ghost.pos() == cursor + QPoint(T.px(td.GHOST_OFFSET[0]), T.px(td.GHOST_OFFSET[1]))
        assert not ghost.geometry().contains(cursor), "影子不压在光标底下"
        # 拖出窗口外：缩略图露出来，等比缩进上限
        ghost.set_thumbnail_shown(True)
        assert ps.thumbnail_shown(ghost)
        assert ghost.width() <= max(80, T.px(td.THUMB_MAX_W)) + 2 * pad
        assert ghost.height() > 28 + 2 * pad
        assert ghost.height() <= 28 + T.px(td.THUMB_MAX_H) + 3 * pad
        # 不透明：底是实色，签的样子画在留白里面
        img = ghost.grab().toImage()
        assert img.pixelColor(pad // 2 + 1, pad // 2 + 1).alpha() == 255
        assert _near(img.pixelColor(pad // 2 + 1, pad // 2 + 1), _token("bg.card"))
        assert _near(img.pixelColor(pad + 10, pad + 10), QColor("#336699"))
        ghost.move_to(QPoint(300, 200))
        assert not ghost.geometry().contains(QPoint(300, 200))
        ghost.finish()
        assert not ghost.is_showing() and td.TabDragGhost.instance() is ghost, "只藏不删"
    finally:
        ghost.finish()


def test_the_ghost_is_rebuilt_when_qt_has_collected_it() -> None:
    """会话收尾 conftest 会 close + deleteLater 全部顶层窗：再要影子时认得它没了、另建一扇。"""
    from ui.widgets.tab_drag import TabDragGhost

    old = TabDragGhost.instance()
    old.close()
    old.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)   # 把 deleteLater 真正跑掉
    _app.processEvents()
    with pytest.raises(RuntimeError):
        old.isHidden()                               # 底下的 C++ 对象确实没了
    fresh = TabDragGhost.instance()
    fresh.isHidden()                                 # 新的那一扇是活的
    fresh.start(_pixmap(40, 20, "#ffffff"), at=QPoint(10, 10))
    assert fresh.is_showing()
    fresh.finish()


def test_ghost_position_flips_at_the_screen_edges() -> None:
    from ui.widgets.tab_drag import ghost_position

    screen = QRect(0, 0, 1000, 800)
    size = QSize(100, 40)
    assert ghost_position(QPoint(100, 100), size, screen, (12, 16)) == QPoint(112, 116)
    assert ghost_position(QPoint(950, 100), size, screen, (12, 16)) == QPoint(950 - 12 - 100, 116), "右边放不下翻到光标左边"
    assert ghost_position(QPoint(100, 790), size, screen, (12, 16)) == QPoint(112, 790 - 16 - 40), "下边放不下翻到光标上边"
    assert ghost_position(QPoint(100, 100), size, None, (12, 16)) == QPoint(112, 116)


def test_the_drop_indicator_is_a_mouse_transparent_translucent_half() -> None:
    from bll.widgets.theme import T
    from ui.widgets import tab_drag as td

    host = QWidget()
    host.resize(600, 400)
    host.setAutoFillBackground(True)
    pal = host.palette()
    pal.setColor(host.backgroundRole(), QColor("#ffffff"))
    host.setPalette(pal)
    try:
        ind = td.DropIndicator(host)
        host.show()
        _app.processEvents()
        assert not ind.is_showing() and ind.isHidden()
        assert ind.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        assert ind.focusPolicy() == Qt.FocusPolicy.NoFocus
        assert ind.toolTip() == "" and ind.accessibleName() == ""
        ps.show_half(ind, "left")
        gap = T.px(td.HALF_GAP)
        assert ind.is_showing() and ind.geometry() == td.half_rect(host.rect(), "left", gap)
        assert ind.geometry().left() == 0 and ind.geometry().width() == (600 - gap) // 2
        ps.show_half(ind, "right")
        assert ind.geometry().right() == 599 and ind.geometry().left() == (600 - gap) // 2 + gap
        assert host.childAt(ind.geometry().center()) is not ind, "对鼠标透明：点不到它"
        # 半透明强调色：中间是强调色与底色的混合，描边是强调色本身
        img = host.grab().toImage()
        accent = _token("accent.primary")
        mid = img.pixelColor(ind.geometry().center())
        assert not _near(mid, QColor("#ffffff"), 2) and not _near(mid, accent, 2), "半透明"
        edge = img.pixelColor(ind.geometry().left() + 1, ind.geometry().center().y())
        assert _near(edge, accent, 24), "2px 描边是强调色"
        ind.show_rect(QRect())
        assert not ind.is_showing(), "空的矩形 = 收掉"
        ind.show_rect(QRect(10, 10, 50, 50))
        ind.hide_indicator()
        assert not ind.is_showing()
    finally:
        host.close()


def _drain(rounds: int = 6) -> None:
    """把排着的重画都跑掉（露出来那一下的重画落在下一轮事件循环里，一轮不够）。"""
    for _ in range(rounds):
        _app.processEvents()


def test_showing_the_same_spot_again_does_not_repaint_the_page_underneath() -> None:
    """壳层每挪一下鼠标就调一次 `show_rect`：位置没变时底下那一页不许跟着重画
    （落点不是实底，`update()` 一次就把底下的卡片格 / 报价表整块重画一次，拖起来一卡一卡的）。"""
    from ui.widgets import tab_drag as td

    class _Page(QWidget):
        def __init__(self, parent) -> None:
            super().__init__(parent)
            self.paints = 0

        def paintEvent(self, event) -> None:  # noqa: N802, ARG002
            self.paints += 1

    host = QWidget()
    host.resize(800, 600)
    page = _Page(host)
    page.setGeometry(host.rect())
    try:
        ind = td.DropIndicator(host)
        host.show()
        _drain()
        left = QRect(0, 0, 396, 600)
        ind.show_rect(left)
        _drain()
        assert ind.is_showing()
        page.paints = 0
        for _ in range(30):
            ind.show_rect(left)
            _app.processEvents()
        _drain()
        assert page.paints == 0, "同一块、已经露着：什么都不做"
        # 对照：挪到另一块时底下确实重画了（不然上面那个 0 什么都证明不了）
        ind.show_rect(QRect(404, 0, 396, 600))
        _drain()
        assert page.paints > 0 and ind.geometry() == QRect(404, 0, 396, 600)
        # 藏起来之后同一块再要：得重新露出来，而且压在最上面
        ind.hide_indicator()
        page.raise_()
        ind.show_rect(QRect(404, 0, 396, 600))
        assert ind.is_showing() and host.childAt(QPoint(500, 300)) is not ind
        kids = [w for w in host.children() if isinstance(w, QWidget)]
        assert kids[-1] is ind, "刚露出来就压在最上面"
    finally:
        host.close()


def test_the_window_outline_style_is_a_small_centred_window_not_a_half() -> None:
    """工作区中间那一段（开到单独的窗口，2026-09-28 第三波）的落点：居中一扇小窗的轮廓——顶上一道实一些的
    「标题栏」、里面几乎透明，与半边（整块半透明底）一眼分得开；换样子时不挪也要重画。"""
    from ui.widgets import tab_drag as td

    host = QWidget()
    host.resize(900, 600)
    host.setAutoFillBackground(True)
    pal = host.palette()
    pal.setColor(host.backgroundRole(), QColor("#ffffff"))
    host.setPalette(pal)
    try:
        ind = td.DropIndicator(host)
        host.show()
        _app.processEvents()
        rect = td.window_rect(host.rect(), 270, 8)
        assert abs(rect.center().x() - host.rect().center().x()) <= 1
        assert abs(rect.center().y() - host.rect().center().y()) <= 1
        assert rect.width() == 270 - 16 and rect.height() == round(rect.width() * td.WINDOW_ASPECT)
        ind.show_rect(rect, td.STYLE_WINDOW)
        assert ind.is_showing() and ps.indicator_style(ind) == td.STYLE_WINDOW
        img = host.grab().toImage()
        accent = _token("accent.primary")
        g = ind.geometry()
        band = img.pixelColor(g.center().x(), g.top() + 6)
        body = img.pixelColor(g.center())
        assert not _near(band, QColor("#ffffff"), 20), "顶上那一道看得出来"
        assert _near(body, QColor("#ffffff"), 20), "里面几乎透明（不是整块铺底）"
        assert band.alpha() == 255 and not _near(band, body, 20)
        edge = img.pixelColor(g.left() + 1, g.center().y())
        assert _near(edge, accent, 24), "描边是强调色"
        # 同一块换成半边的样子：里面铺了底
        ind.show_rect(rect, td.STYLE_HALF)
        assert ps.indicator_style(ind) == td.STYLE_HALF
        _app.processEvents()
        img = host.grab().toImage()
        assert not _near(img.pixelColor(ind.geometry().center()), QColor("#ffffff"), 2)
        assert td.window_rect(QRect(), 100, 8) == QRect()
        assert td.window_rect(QRect(0, 0, 100, 40), 1000, 8).height() <= 40 - 16, "不超出那一块"
    finally:
        host.close()


def test_the_strip_remembers_where_the_drag_was_pressed(strip) -> None:
    """单独窗口那一枚签拖起来时壳层让窗口跟着光标走、原点是**按下的那一点**（不是起拖那一下）：
    这排在 `drag_started` 那一刻就交得出按下点（全局），信号签名不变；拖完 / 取消就清掉。"""
    seen = []
    strip.drag_started.connect(lambda key: seen.append((key, strip.drag_press_global())))
    assert strip.drag_press_global() is None
    p = _at(strip, "k1")
    far = _start_drag(strip, "k1")
    assert seen == [("k1", strip.mapToGlobal(p))]
    assert strip.drag_press_global() == strip.mapToGlobal(p) != strip.mapToGlobal(far)
    _release(strip, far)
    assert strip.drag_press_global() is None
    _start_drag(strip, "k0")
    strip.cancel_drag()
    assert strip.drag_press_global() is None


def test_half_rect_splits_with_a_gap() -> None:
    from ui.widgets.tab_drag import half_rect

    r = QRect(0, 0, 101, 50)
    assert half_rect(r, "left", 8) == QRect(0, 0, 46, 50)
    assert half_rect(r, "right", 8) == QRect(54, 0, 47, 50)
    assert half_rect(r, "middle", 8) == r
    assert half_rect(QRect(20, 5, 200, 10), "right", 0) == QRect(120, 5, 100, 10)


# ---------------------------------------------------------------- 8. 源码护栏

def test_the_drag_code_writes_no_text_and_uses_no_qdrag() -> None:
    from tests.test_plain_text_ui import _pictograph_in

    drag_src = (ROOT / "ui" / "widgets" / "tab_drag.py").read_text(encoding="utf-8")
    strip_src = (ROOT / "ui" / "widgets" / "tab_strip.py").read_text(encoding="utf-8")
    for name, src in (("tab_drag", drag_src), ("tab_strip", strip_src)):
        assert not _pictograph_in(src), name
        assert "QDrag(" not in src and ".exec(" not in src, f"{name}：拖用鼠标抓取，不走 QDrag 的嵌套事件循环"
        assert "installEventFilter" not in src, f"{name}：不装事件过滤器（应用级的更不行）"
    for bad in ("setText(", "drawText(", "setToolTip(", "setAccessibleName(", "setWindowTitle("):
        assert bad not in drag_src, f"影子与落点一个字都不写：{bad}"
    assert "setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground" not in drag_src
