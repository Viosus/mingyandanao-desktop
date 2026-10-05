"""真无边框窗框（`ui/widgets/window_chrome.py`，2026-09-28 第三轮第 2 条）的离屏用例。

用户原话：「“明言大脑电脑版V0.9”这几个字还是显示了，说明还没做到无边框。以及右上角的最小化，
全屏化和关闭都用的是windows给的ui，而不是自己设计的。」

离屏平台没有 HWND（`winId` 是个假句柄），所以 `nativeEvent` 这条路在这里一次都走不到——
Win32 那一半由 `tests/test_window_chrome_native.py` 在子进程里对一扇从不显示的真窗口验。
这里盯的是能离屏判定的那一半：

1. `hit_code`：四边四角、最大化时没有边、标题栏空白算 HTCAPTION、按钮 / 输入框 / 滚动区 /
   `chromeDrag="off"` 算客户区、贴靠布局开着时最大化键算 HTMAXBUTTON；
2. `WM_NCCALCSIZE` 的那笔账（`nccalc_rect` / `maximized_client_rect`）：最大化夹进工作区、
   最小化与常态原样、自动隐藏的任务栏那一边让 2px；
3. 三颗窗口键：画出来的（没有字、没有悬停说明、读屏名就是名字）、信号、最大化 / 还原换图形与名字；
4. 离屏退路：最小化 / 最大化 / 还原 / 关闭（关闭那一刻 `closing_from_titlebar()` 为真）；
   `apply_native` 与 `native_event` 在离屏一律不做事、不抛。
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
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QRegion  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QFrame,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from bll.widgets import theme  # noqa: E402
from bll.widgets.theme import T  # noqa: E402
from ui.widgets import window_chrome as wc  # noqa: E402

_app = QApplication.instance() or QApplication([])

W, H = 800, 600
BORDER, CORNER = 8, 16


class _Win(QWidget):
    """一扇装着标题栏的顶层窗，nativeEvent 照主窗口那样转给窗框。"""

    def __init__(self, *, snap: bool = False, wire: bool = True) -> None:
        super().__init__(None)
        self.setObjectName("pageWindow")
        self.bar = wc.TitleBar(self)
        self.chrome = wc.FramelessChrome(self, self.bar.caption, snap_layouts=snap, wire_caption=wire)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.bar)
        self.label = QLabel("页签")
        self.bar.add_left(self.label)
        self.edit = QLineEdit()
        self.edit.setFixedWidth(120)
        self.bar.add_left(self.edit)
        self.button = QPushButton("返回")
        self.bar.add_left(self.button)
        self.zone = QWidget()
        self.zone.setFixedWidth(60)
        self.zone.setProperty(wc.DRAG_PROP, "off")
        zone_row = QVBoxLayout(self.zone)
        zone_row.setContentsMargins(0, 0, 0, 0)
        self.zone_label = QLabel("区")
        zone_row.addWidget(self.zone_label)
        self.bar.add_left(self.zone)
        self.body = QFrame()
        lay.addWidget(self.body, 1)
        self.scroll = QScrollArea(self.body)
        self.scroll.setGeometry(400, 100, 200, 200)
        self.closes = []

    def nativeEvent(self, event_type, message):  # noqa: N802 - Qt 的名字
        chrome = getattr(self, "chrome", None)
        r = chrome.native_event(event_type, message) if chrome is not None else None
        return r if r else (False, 0)

    def closeEvent(self, event) -> None:  # noqa: N802
        self.closes.append((self.chrome.closing_from_titlebar(), event.spontaneous()))
        super().closeEvent(event)


def _shown(**kw) -> _Win:
    win = _Win(**kw)
    win.resize(W, H)
    win.show()
    _app.processEvents()
    return win


def _center(win: QWidget, widget: QWidget) -> QPoint:
    return widget.mapTo(win, widget.rect().center())


def _empty_band_x(win: _Win) -> int:
    """标题栏里左边那几件与三颗窗口键之间那段空白的正中。"""
    return (win.zone.mapTo(win, QPoint(0, 0)).x() + win.zone.width()
            + win.bar.caption.mapTo(win, QPoint(0, 0)).x()) // 2


def lay_out_without_showing(win: QWidget) -> None:
    """没显示过的窗：子控件的布局要等 show 才排，这里自上而下逐层排一遍
    （原生窗口在显示之前就可能收到 WM_NCHITTEST）。"""
    for w in [win] + win.findChildren(QWidget):
        if w.layout() is not None:
            w.layout().activate()


def _hit(win: _Win, pos, *, maximized: bool = False, snap: bool = False) -> int:
    return wc.hit_code(win, pos, border=BORDER, corner=CORNER, maximized=maximized,
                       max_button=win.bar.caption.max_button, snap_layouts=snap)


# ═══════════════════════════════════════════════════════════════════ 1. hit_code

def test_edges_and_corners_resize_when_not_maximized() -> None:
    win = _shown()
    try:
        cases = {
            (2, 300): wc.HTLEFT, (W - 2, 300): wc.HTRIGHT,
            (300, 2): wc.HTTOP, (300, H - 2): wc.HTBOTTOM,
            (2, 2): wc.HTTOPLEFT, (W - 2, 2): wc.HTTOPRIGHT,
            (2, H - 2): wc.HTBOTTOMLEFT, (W - 2, H - 2): wc.HTBOTTOMRIGHT,
            # 角区沿边伸出去 corner 那么长：贴着上边、离左角 12px 仍是斜向
            (12, 3): wc.HTTOPLEFT, (3, 12): wc.HTTOPLEFT,
            (W - 12, H - 3): wc.HTBOTTOMRIGHT, (W - 3, 12): wc.HTTOPRIGHT,
            # 边宽之内、但已过角区
            (40, 3): wc.HTTOP, (3, 40): wc.HTLEFT,
        }
        for (x, y), want in cases.items():
            assert _hit(win, QPoint(x, y)) == want, f"({x},{y})"
        # 不最大化时，贴着上边的那几个像素压在窗口键上也是缩放（同 Windows 自己）
        close_btn = win.bar.caption.close_button
        top_of_close = close_btn.mapTo(win, QPoint(10, 2))
        assert _hit(win, top_of_close) in (wc.HTTOP, wc.HTTOPRIGHT)
    finally:
        win.close()


def test_maximized_has_no_resize_border() -> None:
    win = _shown()
    try:
        for x, y in ((2, 300), (W - 2, 300), (300, H - 2), (2, 2), (W - 2, H - 2)):
            code = _hit(win, QPoint(x, y), maximized=True)
            assert code in (wc.HTCLIENT, wc.HTCAPTION), f"最大化时 ({x},{y}) 还是缩放区：{code}"
        # 最大化时右上角那一个像素就是关闭键（Fitts 定律）
        assert win.childAt(QPoint(W - 1, 0)) is win.bar.caption.close_button
        assert _hit(win, QPoint(W - 1, 0), maximized=True) == wc.HTCLIENT
        # 标题栏空白处最上一行也能拖（最大化时没有上边）
        assert _hit(win, QPoint(_empty_band_x(win), 1), maximized=True) == wc.HTCAPTION
        assert _hit(win, QPoint(_empty_band_x(win), 1)) == wc.HTTOP, "不最大化时那一行是上边"
    finally:
        win.close()


def test_empty_band_and_plain_labels_drag_the_window() -> None:
    win = _shown()
    try:
        band_y = win.bar.height() // 2
        empty_x = _empty_band_x(win)
        assert win.childAt(QPoint(empty_x, band_y)) is win.bar, "那一点该是标题栏的空白"
        assert _hit(win, QPoint(empty_x, band_y)) == wc.HTCAPTION
        assert _hit(win, _center(win, win.label)) == wc.HTCAPTION, "标题栏里的字也能拖"
        assert _hit(win, QPointF(empty_x + 0.4, band_y + 0.6)) == wc.HTCAPTION, "逻辑坐标可以带小数"
        assert _hit(win, (empty_x, band_y)) == wc.HTCAPTION
    finally:
        win.close()


def test_interactive_things_in_the_band_stay_client() -> None:
    win = _shown()
    try:
        for widget in (win.edit, win.button, win.zone, win.zone_label,
                       win.bar.caption.min_button, win.bar.caption.max_button,
                       win.bar.caption.close_button):
            assert _hit(win, _center(win, widget)) == wc.HTCLIENT, widget.objectName() or type(widget).__name__
        assert _hit(win, QPoint(200, 300)) == wc.HTCLIENT, "正文是客户区"
        assert _hit(win, _center(win, win.scroll)) == wc.HTCLIENT, "滚动区是客户区"
    finally:
        win.close()


def test_max_button_is_htmaxbutton_only_with_snap_layouts() -> None:
    win = _shown()
    try:
        max_btn = win.bar.caption.max_button
        at = _center(win, max_btn)
        assert _hit(win, at) == wc.HTCLIENT
        assert _hit(win, at, snap=True) == wc.HTMAXBUTTON
        assert _hit(win, at, snap=True, maximized=True) == wc.HTMAXBUTTON
        # 别的两颗照旧是客户区
        assert _hit(win, _center(win, win.bar.caption.min_button), snap=True) == wc.HTCLIENT
        assert _hit(win, _center(win, win.bar.caption.close_button), snap=True) == wc.HTCLIENT
        max_btn.setEnabled(False)
        assert _hit(win, at, snap=True) == wc.HTCLIENT, "置灰的最大化键不弹贴靠布局"
        max_btn.setEnabled(True)
        max_btn.hide()
        assert _hit(win, at, snap=True) != wc.HTMAXBUTTON, "藏起来的最大化键不算"
    finally:
        win.close()


def test_hit_code_works_on_a_window_that_was_never_shown() -> None:
    """原生窗口在 show 之前就要答 WM_NCHITTEST（探针实测 childAt 在没显示过的窗上照常可用）。"""
    win = _Win()
    try:
        win.resize(W, H)
        lay_out_without_showing(win)
        assert _hit(win, QPoint(2, 300)) == wc.HTLEFT
        assert _hit(win, _center(win, win.bar.caption.close_button)) == wc.HTCLIENT
        assert _hit(win, _center(win, win.label)) == wc.HTCAPTION
    finally:
        win.close()


# ═══════════════════════════════════════════════════════════════════ 2. NCCALCSIZE 那笔账

def test_nccalc_rect_only_clamps_a_maximized_window() -> None:
    proposed = (-8, -8, 1928, 1048)
    work = (0, 0, 1920, 1040)
    assert wc.nccalc_rect(proposed, maximized=False, minimized=False, work=work) == proposed, \
        "常态：整扇窗都是客户区，原样"
    assert wc.nccalc_rect(proposed, maximized=True, minimized=True, work=work) == proposed, "最小化不动"
    assert wc.nccalc_rect(proposed, maximized=True, minimized=False, work=None) == proposed, "取不到工作区不动"
    assert wc.nccalc_rect(proposed, maximized=True, minimized=False, work=work) == work, \
        "最大化：系统把窗往屏幕外多放了一圈边框，客户区要夹回工作区，不然任务栏被盖住"
    # Qt 那边已经夹过（给的就是工作区）：取交集，结果一样
    assert wc.nccalc_rect(work, maximized=True, minimized=False, work=work) == work


def test_nccalc_looks_up_the_work_area_only_when_it_will_clamp() -> None:
    """答 `WM_NCCALCSIZE` 的那一份（`_on_nccalcsize`）只交事实、找工作区交给 `lookup`（2026-10-04）：
    找工作区要跨进程问一次任务栏，常态窗拖边缩放时每动一下都来一条消息——**不夹就不找**；
    要夹时找一次，找回来的自动隐藏边照样让 2px；找不到（矩形在屏幕外）不夹。"""
    proposed = (-8, -8, 1928, 1048)
    work = (0, 0, 1920, 1040)
    calls: list = []

    def lookup(answer=(work, ())):
        calls.append(1)
        return answer

    assert wc.nccalc_rect(proposed, maximized=False, minimized=False, lookup=lookup) == proposed
    assert wc.nccalc_rect(proposed, maximized=True, minimized=True, lookup=lookup) == proposed
    assert calls == [], "不夹的时候不许去找工作区"
    assert wc.nccalc_rect(proposed, maximized=True, minimized=False, lookup=lookup) == work
    assert calls == [1], "要夹时找一次"
    assert wc.nccalc_rect(proposed, maximized=True, minimized=False,
                          lookup=lambda: (work, (wc.ABE_BOTTOM,))) == (0, 0, 1920, 1040 - wc.AUTOHIDE_RESERVE_PX)
    assert wc.nccalc_rect(proposed, maximized=True, minimized=False,
                          lookup=lambda: (None, ())) == proposed, "找不到工作区不夹"


def test_the_real_handler_takes_its_decision_from_nccalc_rect(monkeypatch) -> None:
    """真正答消息的 `_on_nccalcsize` 不自己判「最大化且不是最小化」——判断只此一份（`nccalc_rect`），
    它只交事实。用一个假的 Win32 层喂一条常态窗、矩形压着任务栏的消息：照 `nccalc_rect` 的答案原样，
    工作区一次都不去找；同一条消息在最大化时夹进工作区。（真 HWND 上的同一组探针在
    `test_window_chrome_native.py`。）"""
    import ctypes
    from ctypes import wintypes

    work = (0, 0, 2560, 1392)
    seen: list = []

    class _Api:
        RECT = wintypes.RECT

        def __init__(self, zoomed: bool, iconic: bool) -> None:
            self._z, self._i = zoomed, iconic

        def IsZoomed(self, _h):            # noqa: N802 - 照 Win32 的名字
            return 1 if self._z else 0

        def IsIconic(self, _h):            # noqa: N802
            return 1 if self._i else 0

        def work_area(self, _h, rect):
            seen.append((rect.left, rect.top, rect.right, rect.bottom))
            return work, ()

    class _Msg:
        def __init__(self, address: int) -> None:
            self.lParam = address

    decisions: list = []
    real = wc.nccalc_rect

    def spy(*a, **k):
        decisions.append((k.get("maximized"), k.get("minimized")))
        return real(*a, **k)

    monkeypatch.setattr(wc, "nccalc_rect", spy)
    win = _Win()
    try:
        chrome = win.chrome
        straddle = (100, 1092, 900, 1692)              # 常态窗压着下边的任务栏：不许被夹
        rc = wintypes.RECT(*straddle)
        assert chrome._on_nccalcsize(_Api(False, False), _Msg(ctypes.addressof(rc))) == (True, 0)  # noqa: SLF001
        assert (rc.left, rc.top, rc.right, rc.bottom) == straddle
        assert seen == [], "常态窗不许去找工作区"
        rc = wintypes.RECT(*straddle)
        chrome._on_nccalcsize(_Api(True, True), _Msg(ctypes.addressof(rc)))                     # noqa: SLF001
        assert (rc.left, rc.top, rc.right, rc.bottom) == straddle, "最小化不动"
        assert seen == []
        rc = wintypes.RECT(-8, -8, 2568, 1400)
        chrome._on_nccalcsize(_Api(True, False), _Msg(ctypes.addressof(rc)))                    # noqa: SLF001
        assert (rc.left, rc.top, rc.right, rc.bottom) == work, "最大化夹进工作区"
        assert seen == [(-8, -8, 2568, 1400)], "按提议的矩形找、只找一次"
        assert decisions == [(False, False), (True, True), (True, False)], "三条都由 nccalc_rect 判"
    finally:
        win.close()


def test_maximized_rect_respects_taskbar_position_and_second_monitor() -> None:
    # 任务栏在左边（工作区从 48 起）
    assert wc.maximized_client_rect((-8, -8, 1928, 1088), (48, 0, 1920, 1080)) == (48, 0, 1920, 1080)
    # 副屏在主屏左边，坐标是负的
    assert wc.maximized_client_rect((-1928, -8, 8, 1088), (-1920, 0, 0, 1040)) == (-1920, 0, 0, 1040)


def test_autohide_taskbar_keeps_two_pixels_on_its_edge() -> None:
    work = (0, 0, 1920, 1080)
    proposed = (-8, -8, 1928, 1088)
    r = wc.AUTOHIDE_RESERVE_PX
    assert r == 2
    assert wc.maximized_client_rect(proposed, work, autohide_edges=(wc.ABE_BOTTOM,)) == (0, 0, 1920, 1080 - r)
    assert wc.maximized_client_rect(proposed, work, autohide_edges=(wc.ABE_TOP,)) == (0, r, 1920, 1080)
    assert wc.maximized_client_rect(proposed, work, autohide_edges=(wc.ABE_LEFT,)) == (r, 0, 1920, 1080)
    assert wc.maximized_client_rect(proposed, work, autohide_edges=(wc.ABE_RIGHT,)) == (0, 0, 1920 - r, 1080)
    assert wc.nccalc_rect(proposed, maximized=True, minimized=False, work=work,
                          autohide_edges=(wc.ABE_BOTTOM,)) == (0, 0, 1920, 1078)


def test_degenerate_rects_never_go_negative() -> None:
    assert wc.maximized_client_rect((100, 100, 90, 90), (0, 0, 50, 50)) == (100, 100, 100, 100)


def test_border_is_drawn_only_where_the_system_does_not() -> None:
    wb = wc.wants_border
    assert not wb(native=False, composited=True, build=19045, maximized=False), "离屏 / 非 Windows 不画"
    assert wb(native=True, composited=True, build=19045, maximized=False), "Win10：DWM 不给扩进客户区的窗画边"
    assert not wb(native=True, composited=True, build=22631, maximized=False), "Win11：系统画"
    assert wb(native=True, composited=False, build=7601, maximized=False), "Win7 没开合成"
    assert wb(native=True, composited=False, build=22631, maximized=False)
    assert not wb(native=True, composited=True, build=19045, maximized=True), "最大化不画"
    assert not wb(native=True, composited=False, build=7601, maximized=True)


# ═══════════════════════════════════════════════════════════════════ 3. 三颗窗口键

def test_caption_buttons_are_named_and_carry_no_text() -> None:
    caption = wc.CaptionButtons()
    try:
        names = [(b.objectName(), b.accessibleName()) for b in caption.buttons()]
        assert names == [("captionMin", "最小化"), ("captionMax", "最大化"), ("captionClose", "关闭")]
        for b in caption.buttons():
            assert b.text() == "", "图形是画的，按钮上一个字都没有"
            assert b.toolTip() == "", "没有悬停说明（第三轮第 4 条）：读屏名就是名字"
            assert b.focusPolicy() == Qt.FocusPolicy.NoFocus
            assert b.cursor().shape() == Qt.CursorShape.ArrowCursor, "原生的样子，不是手型"
            assert b.size() == b.sizeHint()
            assert b.width() == T.px(wc.BUTTON_WIDTH) and b.height() == T.px(wc.BAR_HEIGHT)
        assert caption.layout().spacing() == 0
    finally:
        caption.close()


def test_caption_buttons_emit_their_own_signal_once() -> None:
    caption = wc.CaptionButtons()
    got = []
    caption.minimize_requested.connect(lambda: got.append("min"))
    caption.maximize_requested.connect(lambda: got.append("max"))
    caption.close_requested.connect(lambda: got.append("close"))
    try:
        caption.min_button.click()
        caption.max_button.click()
        caption.close_button.click()
        assert got == ["min", "max", "close"]
    finally:
        caption.close()


def test_set_maximized_switches_the_glyph_and_the_name() -> None:
    caption = wc.CaptionButtons()
    try:
        caption.set_maximized(True)
        assert caption.is_maximized()
        assert caption.max_button.accessibleName() == "还原"
        assert caption.min_button.accessibleName() == "最小化"
        assert caption.close_button.accessibleName() == "关闭"
        caption.set_maximized(False)
        assert caption.max_button.accessibleName() == "最大化"
    finally:
        caption.close()


def test_names_are_plain_text() -> None:
    """铁律 5：读屏名是字，不许有象形 / 箭头 / 几何图形字符（图形一律是画的）。"""
    import unicodedata

    for name in (wc.NAME_MIN, wc.NAME_MAX, wc.NAME_RESTORE, wc.NAME_CLOSE):
        for ch in name:
            assert unicodedata.category(ch).startswith("L"), f"{name!r} 里有非文字字符 {ch!r}"


def _paint(btn: wc.CaptionButton, fill: str = "#00ff00") -> QImage:
    """不带窗口底色地画一遍：底透明的地方留着 `fill`。"""
    img = QImage(btn.size(), QImage.Format.Format_ARGB32)
    img.fill(QColor(fill))
    btn.render(img, QPoint(0, 0), QRegion(), QWidget.RenderFlag.DrawChildren)
    return img


def _is(img: QImage, x: int, y: int, token: str) -> bool:
    return img.pixelColor(x, y).name().lower() == T.token(token).lower()


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_glyphs_are_painted_in_the_theme_colors(mode: str) -> None:
    theme.set_mode(mode)                      # conftest 跑完还回去
    caption = wc.CaptionButtons()
    caption.resize(caption.sizeHint())
    try:
        mn, mx, cl = caption.buttons()
        x0, y0, s = mn.glyph_box()
        assert s == T.px(wc.GLYPH)

        img = _paint(mn)
        mid = y0 + s // 2
        assert _is(img, x0 + s // 2, mid, "text.secondary"), "最小化：一道横线，常态次要文字色"
        assert img.pixelColor(x0 + s // 2, y0).name() == "#00ff00", "常态底透明"
        assert img.pixelColor(2, 2).name() == "#00ff00"

        img = _paint(mx)
        assert _is(img, x0, y0, "text.secondary") and _is(img, x0 + s - 1, y0 + s - 1, "text.secondary"), \
            "最大化：一个方块"
        assert img.pixelColor(x0 + s // 2, y0 + s // 2).name() == "#00ff00", "方块是空心的"

        mx.set_maximized(True)
        img = _paint(mx)
        d = max(2, round(2 * mx._dpr()))                                     # noqa: SLF001
        assert img.pixelColor(x0, y0).name() == "#00ff00", "还原：左上角空着（前面那个方块往下挪了）"
        assert _is(img, x0, y0 + d, "text.secondary"), "前面那个方块的左上角"
        assert _is(img, x0 + s - 1, y0, "text.secondary"), "后面那个方块露出来的右上角"

        img = _paint(cl)
        assert img.pixelColor(x0 + s // 2, y0 + s // 2).alpha() > 0
        assert img.pixelColor(x0 + s // 2, y0 + s // 2).name() != "#00ff00", "关闭：叉在正中交叉"
    finally:
        caption.close()


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_hover_and_press_backgrounds(mode: str) -> None:
    theme.set_mode(mode)
    caption = wc.CaptionButtons()
    caption.resize(caption.sizeHint())
    try:
        mn, _mx, cl = caption.buttons()
        mn.set_nc_state(hover=True)
        img = _paint(mn)
        assert _is(img, 2, 2, "bg.captionHover"), "悬停换一块底"
        x0, y0, s = mn.glyph_box()
        assert _is(img, x0 + s // 2, y0 + s // 2, "text.primary"), "悬停时图形提一档"
        mn.set_nc_state(down=True)
        assert _is(_paint(mn), 2, 2, "bg.captionPress"), "按下再深一档"
        mn.set_nc_state(hover=False, down=False)
        assert _paint(mn).pixelColor(2, 2).name() == "#00ff00"

        cl.set_nc_state(hover=True)
        img = _paint(cl)
        assert _is(img, 2, 2, "state.errorBg"), "关闭键悬停是危险红底"
        assert _is(img, x0 + s // 2, y0 + s // 2, "text.onBrand"), "配白叉"
        cl.set_nc_state(down=True)
        pressed = _paint(cl).pixelColor(2, 2)
        assert pressed.name().lower() != T.token("state.errorBg").lower()
        assert pressed.red() > pressed.green(), "按下仍是那支红，只深一点"
    finally:
        caption.close()


def test_colors_follow_a_theme_switch_without_rebuilding() -> None:
    theme.set_mode("light")
    caption = wc.CaptionButtons()
    caption.resize(caption.sizeHint())
    try:
        caption.min_button.set_nc_state(hover=True)
        assert _is(_paint(caption.min_button), 2, 2, "bg.captionHover")
        theme.set_mode("dark")
        assert _is(_paint(caption.min_button), 2, 2, "bg.captionHover"), "颜色是画的时候现取的"
        assert T.token("bg.captionHover") == theme.tokens("dark")["bg.captionHover"]
    finally:
        caption.close()


def test_disabled_button_paints_faint_without_background() -> None:
    caption = wc.CaptionButtons()
    caption.resize(caption.sizeHint())
    try:
        btn = caption.min_button
        btn.setEnabled(False)
        btn.set_nc_state(hover=True)
        img = _paint(btn)
        x0, y0, s = btn.glyph_box()
        assert img.pixelColor(2, 2).name() == "#00ff00"
        assert _is(img, x0 + s // 2, y0 + s // 2, "text.faint")
    finally:
        caption.close()


def test_caption_buttons_get_no_press_ripple() -> None:
    from ui.widgets import press_feedback as pf

    bar = wc.TitleBar()
    try:
        for b in bar.caption.buttons():
            assert pf.excluded(b), f"{b.objectName()} 不该荡波纹"
        assert pf.attach(bar) == 0, "标题栏上的三颗一颗都不接"
        assert {"captionMin", "captionMax", "captionClose"} <= pf.EXCLUDED
    finally:
        bar.close()


# ═══════════════════════════════════════════════════════════════════ 4. 标题栏那一条

def test_title_bar_shape() -> None:
    win = _shown()
    try:
        bar = win.bar
        assert bar.objectName() == "titleBar"
        assert bar.property(wc.DRAG_PROP) == "on"
        assert bar.height() == T.px(wc.BAR_HEIGHT)
        cap = bar.caption
        at = cap.mapTo(win, QPoint(0, 0))
        assert at.y() == 0 and at.x() + cap.width() == win.width(), "三颗键贴着右上角"
        assert [b.x() for b in cap.buttons()] == [0, T.px(46), T.px(92)]
        assert cap.close_button.mapTo(win, QPoint(0, 0)).x() + cap.close_button.width() == win.width()
    finally:
        win.close()


def test_add_left_with_stretch_takes_the_blank_and_keeps_the_buttons_right() -> None:
    bar = wc.TitleBar()
    strip = QFrame()
    strip.setProperty(wc.DRAG_PROP, "on")
    bar.add_left(strip, stretch=1)
    bar.resize(900, bar.height())
    bar.show()
    _app.processEvents()
    try:
        assert strip.width() > 600, f"给了 stretch 的那一件该吃掉中间的空白：{strip.width()}"
        assert bar.caption.x() + bar.caption.width() == bar.width()
        assert bar.left_layout().indexOf(strip) >= 0
        assert bar.caption_buttons() is bar.caption
    finally:
        bar.close()


def test_stylesheet_has_the_title_bar_and_border_rules() -> None:
    from ui.styles.loader import load_app_stylesheet

    for mode in ("light", "dark"):
        theme.set_mode(mode)
        qss = load_app_stylesheet()
        assert "#titleBar" in qss
        assert '#shellRoot[chromeBorder="on"]' in qss and '#pageWindow[chromeBorder="on"]' in qss


# ═══════════════════════════════════════════════════════════════════ 5. 窗框：离屏退路

def test_chrome_sets_frameless_and_never_goes_native_offscreen() -> None:
    win = _shown()
    try:
        assert win.windowFlags() & Qt.WindowType.FramelessWindowHint
        assert not wc.on_native_windows(), "离屏不是 Windows 平台插件"
        assert win.chrome.apply_native() is False
        assert not win.chrome.is_native()
        # 离屏 nativeEvent 本来就不会被调；就算被调也直接放行，连消息指针都不碰
        assert win.chrome.native_event(b"windows_generic_MSG", 0) is None
        assert win.nativeEvent(b"windows_generic_MSG", 0) == (False, 0)
        assert win.mask().isEmpty(), "主窗 / 双开窗绝不切遮罩（会把缩放边切掉）"
        assert not win.chrome.border_on(), "离屏不画那道 1px 边"
        assert win.chrome.window is win
        assert win.chrome.caption() is win.bar.caption
    finally:
        win.close()


def test_snap_layouts_flag_defaults_to_win11() -> None:
    win = _Win(snap=True)
    try:
        assert win.chrome.snap_layouts_enabled()
    finally:
        win.close()
    plain = QWidget()
    try:
        chrome = wc.FramelessChrome(plain)
        assert chrome.snap_layouts_enabled() == wc.is_win11()
        assert wc.is_win11() == (wc.windows_build() >= wc.WIN11_BUILD)
    finally:
        plain.close()


def test_window_state_change_switches_the_max_glyph() -> None:
    win = _shown()
    try:
        cap = win.bar.caption
        win.showMaximized()
        _app.processEvents()
        assert cap.is_maximized() and cap.max_button.accessibleName() == "还原"
        win.showNormal()
        _app.processEvents()
        assert not cap.is_maximized() and cap.max_button.accessibleName() == "最大化"
        assert win.mask().isEmpty()
    finally:
        win.close()


def test_offscreen_fallbacks_minimize_maximize_restore() -> None:
    win = _shown()
    try:
        cap = win.bar.caption
        cap.max_button.click()
        _app.processEvents()
        assert win.isMaximized(), "离屏退回 showMaximized"
        assert cap.max_button.accessibleName() == "还原"
        cap.max_button.click()
        _app.processEvents()
        assert not win.isMaximized(), "再点一次还原"
        cap.min_button.click()
        _app.processEvents()
        assert win.isMinimized(), "离屏退回 showMinimized"
        win.showNormal()
        _app.processEvents()
        assert not win.isMinimized()
    finally:
        win.close()


def test_close_button_marks_the_close_as_coming_from_the_title_bar() -> None:
    win = _shown()
    win.bar.caption.close_button.click()
    _app.processEvents()
    assert win.closes == [(True, False)], "离屏：关闭那一刻 closing_from_titlebar() 为真（真 Windows 上是 spontaneous）"
    assert not win.chrome.closing_from_titlebar(), "关完就放下"
    assert win.isHidden()

    other = _shown()
    other.close()                                  # 代码里关的：不是标题栏发起的
    assert other.closes == [(False, False)]


def test_wire_caption_false_leaves_the_signals_to_the_caller() -> None:
    win = _shown(wire=False)
    try:
        win.bar.caption.max_button.click()
        _app.processEvents()
        assert not win.isMaximized(), "没让窗框接信号，它就不该自作主张"
        win.bar.caption.close_button.click()
        _app.processEvents()
        assert not win.isHidden()
    finally:
        win.close()


def test_start_move_offscreen_does_not_raise() -> None:
    win = _shown()
    try:
        assert win.chrome.start_move() in (True, False)
    finally:
        win.close()


def test_border_toggle_adds_and_restores_one_pixel_of_margin() -> None:
    """边开着时给那一层留 1px：QSS 的 border 不挤子控件，不留就被铺满的子控件盖住（离屏探针实测）。"""
    win = _shown()
    try:
        win.setContentsMargins(2, 3, 4, 5)
        chrome = win.chrome
        chrome._set_border(True)                                                   # noqa: SLF001
        m = win.contentsMargins()
        assert (m.left(), m.top(), m.right(), m.bottom()) == (3, 4, 5, 6)
        assert chrome.border_on() and win.property(wc.BORDER_PROP) == "on"
        chrome._set_border(True)                                                   # noqa: SLF001
        m = win.contentsMargins()
        assert (m.left(), m.top(), m.right(), m.bottom()) == (3, 4, 5, 6), "重复开不重复加"
        chrome._set_border(False)                                                  # noqa: SLF001
        m = win.contentsMargins()
        assert (m.left(), m.top(), m.right(), m.bottom()) == (2, 3, 4, 5)
        assert not chrome.border_on()
        # 状态一变，按真实情形重算：离屏恒不画
        chrome._set_border(True)                                                   # noqa: SLF001
        chrome.refresh_state()
        assert not chrome.border_on()
    finally:
        win.close()


class _PlainWindow(QWidget):
    """同 PageWindow：QWidget 的子类、自己不打 WA_StyledBackground。"""


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_border_is_really_painted_on_a_plain_qwidget_window(mode: str) -> None:
    """复核实测：QWidget 的子类不打 WA_StyledBackground 时 QSS 的 border 一笔不画，
    边那一列露出来的是 bg.work。窗框开边时自己打上，这里按像素钉着。"""
    from ui.styles.loader import load_app_stylesheet

    theme.set_mode(mode)
    win = _PlainWindow(None)
    win.setObjectName("pageWindow")
    win.setStyleSheet(load_app_stylesheet())
    lay = QVBoxLayout(win)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    bar = wc.TitleBar(win)
    lay.addWidget(bar)
    body = QFrame()
    body.setStyleSheet("background-color: #00ff00;")
    lay.addWidget(body, 1)
    chrome = wc.FramelessChrome(win, bar.caption)
    win.resize(300, 200)
    win.show()
    _app.processEvents()
    try:
        assert not win.testAttribute(Qt.WidgetAttribute.WA_StyledBackground), "前提：和 PageWindow 一样没打"
        chrome._set_border(True)                                                   # noqa: SLF001
        _app.processEvents()
        img = win.grab().toImage()
        mid = img.height() // 2
        border = T.token("border.main").lower()
        for x, y in ((0, mid), (img.width() - 1, mid), (150, img.height() - 1), (150, 0)):
            assert img.pixelColor(x, y).name().lower() == border, \
                f"({x}, {y}) 该是 border.main {border}，实为 {img.pixelColor(x, y).name()}"
        assert img.pixelColor(1, mid).name() == "#00ff00", "边里面紧挨着的就是内容（留了 1px）"

        chrome._set_border(False)                                                  # noqa: SLF001
        _app.processEvents()
        img = win.grab().toImage()
        assert img.pixelColor(0, mid).name() == "#00ff00", "关了边：内容铺到最边上"
    finally:
        win.close()


def test_border_widget_can_be_a_child() -> None:
    win = QWidget()
    inner = QWidget(win)
    inner.setObjectName("shellRoot")
    try:
        chrome = wc.FramelessChrome(win, border_widget=inner)
        chrome._set_border(True)                                                   # noqa: SLF001
        assert inner.property(wc.BORDER_PROP) == "on"
        assert win.property(wc.BORDER_PROP) is None
    finally:
        win.close()


def test_short_sign_extends_screen_coordinates() -> None:
    """WM_NCHITTEST 的坐标是有符号的 16 位：副屏在主屏左边 / 上边时是负数。"""
    assert wc.FramelessChrome._short(0x0010) == 16                                # noqa: SLF001
    assert wc.FramelessChrome._short(0xFFF6) == -10                               # noqa: SLF001
    assert wc.FramelessChrome._short(0x18000) == -32768                           # noqa: SLF001


def test_native_descendants_are_reported() -> None:
    """自己带 HWND 的子控件会把 WM_NCHITTEST 截走（窗边在那一块上拖不动），能查出来。

    查法 2026-10-04 起在 `tests/chrome_probe.py`（程序自己从来不调它，只有用例拿它钉着这条规矩）。"""
    from tests.chrome_probe import native_descendants

    assert not hasattr(wc, "native_descendants"), "查法挪进了 tests/chrome_probe.py，窗框模块里不留第二份"
    win = _Win()
    try:
        assert native_descendants(win) == []
        win.body.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        found = native_descendants(win)
        # Qt 顺手把它的兄弟（这里是标题栏）也建成原生的：一个 winId() 就传染一片，正是要防的
        assert win.body in found and win.bar in found, [type(w).__name__ for w in found]
    finally:
        win.close()


def test_event_filter_bails_out_when_the_python_half_was_cleared() -> None:
    """垃圾回收清掉窗框 Python 那一半的属性、C++ 那一半还在发事件（2026-09-28 复核实见：PageWindow 与
    窗框互相攥着，留给回收）：过滤器什么都不做、不抛、也不当成出错记一笔。"""
    win = _Win()
    try:
        chrome = win.chrome
        wc._LOGGED.discard("eventFilter")                                          # noqa: SLF001
        del chrome.__dict__["_window"]
        assert chrome.eventFilter(win, QEvent(QEvent.Type.Show)) is False
        win.show()
        _app.processEvents()
        assert "eventFilter" not in wc._LOGGED                                     # noqa: SLF001
    finally:
        win.close()
