"""无边框顶层窗的圆角（离屏）。2026-09-26 用户拍板：**只给无边框的顶层窗切圆角**，
带系统边框的对话框一律不动。

2026-09-28 起主窗口与双开窗口也是无边框的了（`ui/widgets/window_chrome.py`，hybrid：Windows 那边
照样留着缩放边）。它们**绝不许切遮罩**（遮罩会把缩放边切掉、把最大化弄坏），只许请 Win11 的合成器切
——`dwm_round_corners`，离屏回 "none" 且一个遮罩都不设，末尾两条用例盯着。

眼下两扇：眼睛头上的小窗（`eye_dock.py`，小窗那一种圆、半屏那一种贴着屏幕边是直角）
与 Ctrl+K 快速跳转（`quick_switcher.py`）。这两扇窗被明确拒绝了半透明（D5：Win7 分层窗口的重画
代价），所以圆角不是画出来的，是切出来的：Win11 请合成器切（DWM），别处退回遮罩。

离屏平台没有 DWM（winId 是个假句柄，DwmSetWindowAttribute 回 E_HANDLE），所以这里跑到的
恒是遮罩那条路——用例盯的是：角真的切掉了、中间还在、遮罩跟着大小走、还原直角真的清干净。
DWM 那条路在这台机器上没法离屏验，只保证「回 0 才算成、否则退回遮罩、永不抛」。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402
from tests import probes_shell as ps  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _frameless() -> QWidget:
    w = QWidget(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
    w.resize(300, 200)
    w.show()
    _app.processEvents()
    return w


def _four_corners(widget: QWidget):
    r = widget.rect()
    return (QPoint(0, 0), QPoint(r.width() - 1, 0),
            QPoint(0, r.height() - 1), QPoint(r.width() - 1, r.height() - 1))


def _corners_cut(widget: QWidget) -> bool:
    """遮罩非空、四个角都不在里面、中间在里面。"""
    mask = widget.mask()
    if mask.isEmpty():
        return False
    if any(mask.contains(p) for p in _four_corners(widget)):
        return False
    return mask.contains(widget.rect().center())


def _qss_block(selector: str) -> str:
    text = (ROOT / "ui" / "styles" / "base.qss").read_text(encoding="utf-8")
    start = text.index(selector + " {")
    # 块里的 @{token} 也带花括号，收尾要找**行首**那个 }
    return text[start:text.index("\n}", start)]


def test_round_corners_falls_back_to_a_mask_offscreen_and_square_clears_it() -> None:
    from ui.widgets.window_corners import round_corners, square_corners

    w = _frameless()
    try:
        assert round_corners(w, 10) == "mask", "离屏没有 DWM，只能是遮罩"
        assert _corners_cut(w), "角没切掉，或者中间也被切了"
        assert w.mask().boundingRect() == w.rect()

        # 遮罩是按大小切的：窗变了要重切（这一层由各窗的 resizeEvent 负责，这里只证明函数按新大小切）
        w.resize(360, 240)
        _app.processEvents()
        assert round_corners(w, 10) == "mask"
        assert w.mask().boundingRect() == w.rect()
        assert _corners_cut(w)

        assert square_corners(w) == "mask"
        assert w.mask().isEmpty(), "还原直角要把遮罩清干净"
    finally:
        w.close()


def test_shaped_mask_is_the_rounded_body_plus_the_polygon() -> None:
    """`shaped_mask(body, radius, polygon)` = 圆角本体 ∪ 多边形（2026-10-12 新手引导的气泡：三角伸出本体）。
    本体的四个角切掉、本体中间在、多边形里的点在、多边形之外本体之外的点不在；不给多边形就等于 `rounded_mask`。"""
    from PySide6.QtCore import QPointF, QRect
    from PySide6.QtGui import QPolygon, QPolygonF

    from ui.widgets.window_corners import rounded_mask, shaped_mask

    body = QRect(14, 0, 200, 120)                               # 左边留 14px 的带子给三角
    tri = QPolygonF([QPointF(0, 60), QPointF(14, 48), QPointF(14, 72)])
    mask = shaped_mask(body, 10, tri)
    assert mask.contains(QPoint(1, 60)), "三角尖那一列要在遮罩里"
    assert mask.contains(QPoint(100, 60)), "本体中间"
    assert not mask.contains(QPoint(14, 0)) and not mask.contains(QPoint(213, 119)), "本体的角切掉了"
    assert not mask.contains(QPoint(1, 1)) and not mask.contains(QPoint(1, 118)), "三角之外的带子不在"
    assert mask.boundingRect().left() == 0 and mask.boundingRect().right() == 213
    # QPolygon（整数）也收；空多边形 / 不给 = 只是圆角本体
    assert shaped_mask(body, 10, QPolygon(tri.toPolygon())) == mask
    assert shaped_mask(body, 10, None) == rounded_mask(body, 10)
    assert shaped_mask(body, 10, QPolygonF()) == rounded_mask(body, 10)


def test_corner_helpers_never_raise() -> None:
    """它们跑在 showEvent / resizeEvent 里，抛了那扇窗就开不出来。"""
    from ui.widgets.window_corners import round_corners, square_corners

    assert round_corners(None, 10) == "none"
    assert square_corners(None) == "none"

    class _Dead:
        def winId(self):
            raise RuntimeError("Internal C++ object already deleted.")

        def rect(self):
            raise RuntimeError("Internal C++ object already deleted.")

    assert round_corners(_Dead(), 10) == "none"
    assert square_corners(_Dead()) == "none"


def test_eye_dock_is_rounded_as_a_small_window_and_square_as_half_screen() -> None:
    from ui.widgets.eye_dock import EyeDock

    dock = EyeDock(lambda key: None)
    try:
        dock.set_mode("compact")
        dock.show()
        _app.processEvents()
        assert dock.property("dockMode") == "compact"
        assert ps.corner_style(dock) in ("mask", "dwm"), ps.corner_style(dock)
        if ps.corner_style(dock) == "mask":
            assert _corners_cut(dock)

        dock.set_mode("half")
        _app.processEvents()
        assert dock.property("dockMode") == "half"
        assert ps.corner_style(dock) == "square", ps.corner_style(dock)
        assert dock.mask().isEmpty(), "半屏贴着屏幕边，是直角，不该留着遮罩"

        dock.set_mode("compact")
        _app.processEvents()
        assert ps.corner_style(dock) in ("mask", "dwm"), ps.corner_style(dock)
        if ps.corner_style(dock) == "mask":
            assert _corners_cut(dock)
            # 遮罩要跟着大小走：窗变大之后角还在角上，不是留在老尺寸的位置
            dock.resize(dock.width() + 40, dock.height() + 30)
            _app.processEvents()
            assert dock.mask().boundingRect() == dock.rect()
            assert _corners_cut(dock)
    finally:
        dock.close()


def test_quick_switcher_is_rounded_when_shown() -> None:
    from ui.widgets.quick_switcher import QuickSwitcher

    dlg = QuickSwitcher(pages=[], run_search=False)
    try:
        dlg.show()
        _app.processEvents()
        assert _corners_cut(dlg), "快速跳转显示出来就该是圆角"
        dlg.resize(dlg.width() + 50, dlg.height() + 20)
        _app.processEvents()
        assert dlg.mask().boundingRect() == dlg.rect(), "遮罩没跟着大小走"
        assert _corners_cut(dlg)
    finally:
        dlg.close()


def test_the_stylesheet_draws_the_same_corners_the_mask_cuts() -> None:
    """QSS 画的边框半径要与切出来的角一致：小窗与快速跳转 10px，半屏 0。"""
    assert "border-radius: 10px" in _qss_block("#eyeDock")
    assert "border-radius: 0px" in _qss_block('#eyeDock[dockMode="half"]')
    assert "border-radius: 10px" in _qss_block("#quickSwitcher")


def test_the_mask_radius_is_not_font_scaled() -> None:
    """遮罩的半径要和 QSS 那个 10px 一样大，而 QSS 的 border-radius 不随字号缩放
    （loader 只缩 font-size / min-height / max-height）。原先两扇窗传的是 `T.px(10)`：
    字号 1.5 倍时是 15，遮罩比 QSS 画的边框圆得多，四个角上那 1px 描边就被裁掉了
    （2026-09-26 复核）。字号放大之后再切，遮罩仍等于按 10 切的那一份、不等于按 `T.px(10)` 切的。
    """
    from bll.widgets import theme
    from ui.widgets.eye_dock import EyeDock
    from ui.widgets.quick_switcher import QuickSwitcher
    from ui.widgets.window_corners import rounded_mask

    theme.set_font_scale(1.5)                     # conftest 跑完把字号还回去
    assert theme.px(10) != 10, "1.5 倍字号下 T.px(10) 该不是 10，否则这条用例什么都证明不了"

    dlg = QuickSwitcher(pages=[], run_search=False)
    try:
        dlg.show()
        _app.processEvents()
        assert dlg.mask() == rounded_mask(dlg.rect(), 10), "快速跳转的遮罩没按 QSS 那个 10px 切"
        assert dlg.mask() != rounded_mask(dlg.rect(), theme.px(10)), "遮罩跟着字号放大了"
    finally:
        dlg.close()

    dock = EyeDock(lambda key: None)
    try:
        dock.set_mode("compact")
        dock.show()
        _app.processEvents()
        if ps.corner_style(dock) == "mask":       # 离屏恒是遮罩；真 Win11 上合成器切的半径由系统定
            assert dock.mask() == rounded_mask(dock.rect(), 10), "小窗的遮罩没按 QSS 那个 10px 切"
            assert dock.mask() != rounded_mask(dock.rect(), theme.px(10)), "遮罩跟着字号放大了"
    finally:
        dock.close()


def test_dwm_round_corners_never_falls_back_to_a_mask() -> None:
    """主窗 / 双开窗用的那一件：离屏没有 DWM，回 "none"，**不许**退回遮罩。"""
    from ui.widgets.window_corners import dwm_round_corners

    w = _frameless()
    try:
        assert dwm_round_corners(w) == "none", "离屏没有 DWM"
        assert w.mask().isEmpty(), "它从不切遮罩"
        w.resize(400, 300)
        _app.processEvents()
        assert dwm_round_corners(w) == "none"
        assert w.mask().isEmpty()
    finally:
        w.close()
    assert dwm_round_corners(None) == "none"

    class _Dead:
        def winId(self):
            raise RuntimeError("Internal C++ object already deleted.")

    assert dwm_round_corners(_Dead()) == "none"


def test_a_window_with_the_frameless_chrome_never_gets_a_mask() -> None:
    """装了窗框的窗（主窗 / 双开窗那种）显示、最大化、还原一圈，遮罩始终是空的。"""
    from ui.widgets.window_chrome import FramelessChrome, TitleBar

    w = QWidget()
    bar = TitleBar(w)
    FramelessChrome(w, bar.caption)
    try:
        w.resize(600, 400)
        w.show()
        _app.processEvents()
        assert w.mask().isEmpty()
        w.showMaximized()
        _app.processEvents()
        assert w.mask().isEmpty()
        w.showNormal()
        _app.processEvents()
        assert w.mask().isEmpty()
    finally:
        w.close()
