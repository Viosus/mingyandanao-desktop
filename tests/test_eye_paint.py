"""小眼睛的画法（ui/widgets/eye_paint.py，2026-09-25）：颜色对、形状对、换主题跟着变、Win7 兜底不抛。

用户 2026-09-25 拍板「把小眼睛换回本来的蓝配色，现在的橙色配色弃用了」；2026-10-12 换成拂晓蓝 + Slate 之后
眼睛跟主色（浅色底盘 = accent.primary blue-7，深色退一档 blueDark-7，口径见 theme.py 文件头）——这里锁的是：
1. eye.* 那一族深浅两套都在、值就是定下来的那几个，浅色底盘就是主色；
2. 瞳孔两套都比眼白深（P3 那版浅色主题下瞳孔成了白的）；
3. 真画进 QImage 看像素：底盘蓝、眼白、瞳孔跟着看的方向走、贴边半胶囊平的一侧贴死边、
   状态外圈各是各的颜色；
4. 颜色画的时候现取：换主题再画一次，底盘颜色跟着变（不缓存）；
5. composition_enabled() 只在明确「没开合成」时答 False，其余一律 True 且不抛；circle_mask 是圆。
"""

from __future__ import annotations

import math
import os
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.widgets import theme  # noqa: E402
from ui.widgets import eye_paint  # noqa: E402

_app = QApplication.instance() or QApplication([])

#: 2026-10-12 定下来的值（theme.py 里那一段：拂晓蓝，眼睛跟主色）
_EXPECTED = {
    "dark": {"eye.body": "#3c89e8", "eye.soft": "#112545", "eye.sclera": "#e8edf4",
             "eye.pupil": "#05070c", "eye.speaking": "#8dc5f8"},
    "light": {"eye.body": "#0958d9", "eye.soft": "#e6f4ff", "eye.sclera": "#ffffff",
              "eye.pupil": "#0b1220", "eye.speaking": "#1677ff"},
}


@pytest.fixture
def mode_guard():
    """用例里切过主题的，结束时还回原来那套，别让后面的用例在另一套主题里跑。"""
    before = theme.current_mode()
    try:
        yield
    finally:
        theme.set_mode(before)


def _canvas(w: int = 100, h: int = 100) -> QImage:
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    return img


def _paint(img: QImage, draw) -> QImage:
    painter = QPainter(img)
    try:
        draw(painter)
    finally:
        painter.end()
    return img


def _close(img: QImage, x: int, y: int, hex_color: str, tol: int = 12,
           min_alpha: int = 255) -> bool:
    """那一格是不是这个颜色（不透明、每个通道差在 tol 以内）。圆弧最外那一圈抗锯齿会让
    不透明度差几个点，那种格子传 min_alpha 放宽。"""
    got, want = img.pixelColor(x, y), QColor(hex_color)
    return (got.alpha() >= min_alpha and abs(got.red() - want.red()) <= tol
            and abs(got.green() - want.green()) <= tol and abs(got.blue() - want.blue()) <= tol)


def _clear(img: QImage, x: int, y: int) -> bool:
    return img.pixelColor(x, y).alpha() == 0


def _luminance(hex_color: str) -> float:
    c = QColor(hex_color)

    def lin(v: float) -> float:
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(c.redF()) + 0.7152 * lin(c.greenF()) + 0.0722 * lin(c.blueF())


# ---------------------------------------------------------------- 1. token

@pytest.mark.parametrize("mode", ["dark", "light"])
def test_eye_tokens_exist_with_the_decided_values(mode: str) -> None:
    t = theme.tokens(mode)
    for key, value in _EXPECTED[mode].items():
        assert key in t, f"{mode} 缺 {key}"
        assert t[key].lower() == value, f"{mode} {key}={t[key]}，定下来的是 {value}"


def test_eye_body_follows_the_accent() -> None:
    """2026-10-12 起眼睛跟主色：浅色底盘就是 accent.primary（blue-7）；深色主色 blueDark-8 #65A9F3 上眼白只有
    2.09:1、白字 2.46:1，底盘退一档到 blueDark-7 #3C89E8（test_theme_tokens 的配对是闸门，见 theme.py 文件头）。"""
    light, dark = theme.tokens("light"), theme.tokens("dark")
    assert light["eye.body"].lower() == light["accent.primary"].lower() == "#0958d9"
    assert dark["eye.body"].lower() == "#3c89e8"
    assert dark["eye.body"].lower() != dark["accent.primary"].lower(), "深色退了一档，别又改回主色那一档"


@pytest.mark.parametrize("mode", ["dark", "light"])
def test_pupil_is_darker_than_the_sclera_in_both_themes(mode: str) -> None:
    t = theme.tokens(mode)
    assert _luminance(t["eye.pupil"]) < _luminance(t["eye.sclera"]) / 4, \
        f"{mode}：瞳孔 {t['eye.pupil']} 不比眼白 {t['eye.sclera']} 深"


def test_the_state_ring_colours_are_the_decided_ones() -> None:
    assert eye_paint.RING_TOKENS == {"thinking": "state.warn", "busy": "state.warn",
                                     "alert": "state.error", "speaking": "eye.speaking"}
    for mode in ("dark", "light"):
        t = theme.tokens(mode)
        assert t["state.warn"].lower() != t["accent.primary"].lower(), "在想 / 在忙用黄，不用强调色"


# ---------------------------------------------------------------- 2. 眼球

@pytest.mark.parametrize("mode", ["dark", "light"])
def test_paint_eye_draws_body_sclera_and_pupil(mode: str, mode_guard) -> None:
    theme.set_mode(mode)
    t = theme.tokens()
    img = _paint(_canvas(), lambda p: eye_paint.paint_eye(p, QPointF(50, 50), 40, 0.0, 0.0, t))
    assert _close(img, 50, 50 - 34, t["eye.body"]), "底盘边上那一圈该是眼睛蓝"
    assert _close(img, 50 + 34, 50, t["eye.body"])
    assert _close(img, 50 - 16, 50, t["eye.sclera"]), "中心附近（瞳孔背后那一侧）该是眼白"
    assert _close(img, 53, 51, t["eye.pupil"]), "中心该是瞳孔"
    assert _clear(img, 2, 2), "底盘外面是透明的"


def test_pupil_follows_where_the_eye_looks(mode_guard) -> None:
    theme.set_mode("light")
    t = theme.tokens()
    right = _paint(_canvas(), lambda p: eye_paint.paint_eye(p, QPointF(50, 50), 40, 0.0, 1.0, t))
    left = _paint(_canvas(), lambda p: eye_paint.paint_eye(p, QPointF(50, 50), 40, math.pi, 1.0, t))
    # 往右看：瞳孔中心在 +0.28r = +11.2 像素处；往左看则在 -11.2
    assert _close(right, 63, 51, t["eye.pupil"]) and _close(right, 40, 50, t["eye.sclera"])
    assert _close(left, 38, 51, t["eye.pupil"]) and _close(left, 60, 50, t["eye.sclera"])


def test_paint_eye_can_skip_the_body_for_callers_that_drew_it() -> None:
    t = theme.tokens("dark")
    img = _paint(_canvas(), lambda p: eye_paint.paint_eye(p, QPointF(50, 50), 40, 0.0, 0.0, t,
                                                          body=False))
    assert _clear(img, 50, 50 - 34), "body=False 时不该再画一层底盘"
    assert _close(img, 50 - 16, 50, t["eye.sclera"])


def test_painter_state_is_left_as_it_was() -> None:
    """每个画法都 save / restore：画完不改调用方的笔、刷子、变换。"""
    img = _canvas()
    painter = QPainter(img)
    try:
        painter.setBrush(QColor("#123456"))
        painter.setPen(QColor("#654321"))
        eye_paint.paint_eye(painter, QPointF(50, 50), 30, 0.2, 0.5)
        eye_paint.paint_eye_body(painter, QRectF(10, 10, 40, 40), "right", shadow=True)
        eye_paint.paint_state_ring(painter, QRectF(10, 10, 40, 40), "", "thinking", 30.0)
        assert painter.brush().color().name() == "#123456"
        assert painter.pen().color().name() == "#654321"
    finally:
        painter.end()


# ---------------------------------------------------------------- 3. 底盘：圆盘与贴边半胶囊

def test_disc_body_is_blue_inside_with_a_darker_edge(mode_guard) -> None:
    theme.set_mode("dark")
    t = theme.tokens()
    img = _paint(_canvas(64, 64),
                 lambda p: eye_paint.paint_eye_body(p, QRectF(10, 10, 44, 44), "", t))
    assert _close(img, 32, 32, t["eye.body"])
    assert _close(img, 32, 10, QColor(t["eye.body"]).darker(125).name(), tol=20), "1 像素略深的边"
    assert _clear(img, 11, 11) and _clear(img, 52, 52), "圆盘四角是透明的"
    assert _clear(img, 32, 8), "不开阴影时圆外一个像素都不画"


@pytest.mark.parametrize("edge", ["right", "left"])
def test_tab_is_flush_on_the_flat_side_and_round_on_the_inner_side(edge: str, mode_guard) -> None:
    theme.set_mode("light")
    t = theme.tokens()
    rect = QRectF(20, 10, 44, 44) if edge == "right" else QRectF(0, 10, 44, 44)
    img = _paint(_canvas(64, 64), lambda p: eye_paint.paint_eye_body(p, rect, edge, t))
    flat_x = 63 if edge == "right" else 0
    round_x = 18 if edge == "right" else 45           # 圆的那一侧外面两个像素
    corner_x = 21 if edge == "right" else 42          # 圆的那一侧的角
    assert _close(img, flat_x, 32, t["eye.body"]), "平的一侧贴死边：那一列就是底盘蓝，不描深边"
    assert _close(img, flat_x, 20, t["eye.body"])
    assert _clear(img, round_x, 32), "圆的那一侧外面是透明的"
    assert _clear(img, corner_x, 11), "圆的那一侧没有直角"
    assert not _clear(img, flat_x, 11), "平的那一侧是直角，一直铺到上边"


def test_tab_shadow_stays_off_the_flat_side(mode_guard) -> None:
    theme.set_mode("light")
    img = _paint(_canvas(64, 64), lambda p: eye_paint.paint_eye_body(
        p, QRectF(20, 10, 40, 44), "right", shadow=True))
    assert img.pixelColor(18, 32).alpha() > 0, "圆的那一侧外面有阴影"
    assert _clear(img, 62, 32), "平的那一侧不往外扩阴影"


# ---------------------------------------------------------------- 4. 状态外圈

_BODY = QRectF(10, 10, 44, 44)      # 外圈中线半径 22+1+1 = 24，正上方那一格在 y = 32-24 = 8


@pytest.mark.parametrize("mode", ["dark", "light"])
@pytest.mark.parametrize("state", ["thinking", "busy", "alert", "speaking"])
def test_state_ring_colour_per_state(state: str, mode: str, mode_guard) -> None:
    theme.set_mode(mode)
    t = theme.tokens()
    img = _paint(_canvas(64, 64),
                 lambda p: eye_paint.paint_state_ring(p, _BODY, "", state, 0.0, t))
    want = t[eye_paint.RING_TOKENS[state]]
    assert _close(img, 32, 8, want), f"{state} 外圈该是 {want}，画出来 {img.pixelColor(32, 8).name()}"
    assert _close(img, 32, 6, t["bg.app"], tol=20, min_alpha=200), "外圈外面垫一道 bg.app"
    assert _clear(img, 32, 32), "外圈画在底盘外面，不压底盘"


def test_idle_and_unknown_states_draw_no_ring() -> None:
    for state in ("idle", "no-such-state", ""):
        img = _paint(_canvas(64, 64),
                     lambda p, s=state: eye_paint.paint_state_ring(p, _BODY, "", s, 0.0))
        assert all(_clear(img, x, y) for y in range(64) for x in range(64)), state


def test_thinking_is_a_270_degree_arc_that_turns_with_spin(mode_guard) -> None:
    theme.set_mode("dark")
    t = theme.tokens()
    # 两格都正好落在外圈中线上（离圆心 24.0 像素），一个在右下（约 -31 度）、一个在左上（约 149 度）
    lower_right = (52, 44)
    upper_left = (11, 19)

    def ring(spin: float) -> QImage:
        return _paint(_canvas(64, 64),
                      lambda p: eye_paint.paint_state_ring(p, _BODY, "", "thinking", spin, t))

    first = ring(0.0)
    assert _clear(first, *lower_right), "270 度弧：spin 0 时右下那一段空着"
    assert _close(first, *upper_left, t["state.warn"])
    turned = ring(180.0)
    assert _close(turned, *lower_right, t["state.warn"]), "转半圈之后右下那一段亮起来"
    assert _clear(turned, *upper_left)
    full = _paint(_canvas(64, 64),
                  lambda p: eye_paint.paint_state_ring(p, _BODY, "", "alert", 0.0, t))
    assert _close(full, *lower_right, t["state.error"]) and _close(full, *upper_left, t["state.error"])


def test_tab_ring_follows_the_round_side_and_skips_the_flat_side(mode_guard) -> None:
    theme.set_mode("light")
    t = theme.tokens()
    img = _paint(_canvas(64, 64), lambda p: eye_paint.paint_state_ring(
        p, QRectF(20, 10, 44, 44), "right", "alert", 0.0, t))
    assert _close(img, 17, 32, t["state.error"]), "沿圆的那一侧画"
    assert _close(img, 50, 8, t["state.error"]), "沿上边画"
    assert _clear(img, 63, 32), "平的那一侧（贴屏幕边）不画外圈"
    spins = [_paint(_canvas(64, 64), lambda p, s=s: eye_paint.paint_state_ring(
        p, QRectF(20, 10, 44, 44), "right", "thinking", s, t)) for s in (0.0, 90.0, 180.0)]
    lit = [[not _clear(img, x, y) for (x, y) in ((50, 8), (17, 32), (50, 55))] for img in spins]
    assert len({tuple(row) for row in lit}) > 1, "半胶囊上的弧也要跟着 spin 转"


# ---------------------------------------------------------------- 5. 换主题跟着变（不缓存）

def test_switching_theme_changes_the_painted_colour(mode_guard) -> None:
    got = {}
    for mode in ("light", "dark"):
        theme.set_mode(mode)
        img = _paint(_canvas(64, 64),
                     lambda p: eye_paint.paint_eye_body(p, QRectF(10, 10, 44, 44), ""))
        got[mode] = img.pixelColor(32, 32).name()
        assert got[mode] == theme.tokens(mode)["eye.body"].lower(), mode
    assert got["light"] != got["dark"], "换了主题，画出来的底盘颜色要跟着变"


# ---------------------------------------------------------------- 6. 软阴影

def test_soft_shadow_fades_out_and_falls_downward() -> None:
    rect = QRectF(20, 20, 40, 40)
    img = _paint(_canvas(80, 80), lambda p: eye_paint.paint_soft_shadow(
        p, lambda g: eye_paint.eye_body_path(rect, "", g), QColor("#ff0000"), 8, 2))
    below = [img.pixelColor(40, y).alpha() for y in range(61, 72)]
    assert 12 <= below[0] <= 40, f"贴着形状那一圈约 {eye_paint.SHADOW_PEAK}：{below}"
    assert below == sorted(below, reverse=True), f"往外越来越淡：{below}"
    assert img.pixelColor(40, 71).alpha() == 0, "扩到 spread 之外就没有了"
    assert img.pixelColor(40, 18).alpha() < img.pixelColor(40, 62).alpha(), "阴影往下落"
    assert img.pixelColor(40, 62).red() > 200, "颜色用的是传进来的那一支"


def test_soft_shadow_defaults_to_the_shadow_token() -> None:
    img = _paint(_canvas(80, 80), lambda p: eye_paint.paint_soft_shadow(
        p, lambda g: eye_paint.eye_body_path(QRectF(20, 20, 40, 40), "", g)))
    assert img.pixelColor(40, 62).alpha() > 0


# ---------------------------------------------------------------- 7. Win7 兜底

def test_composition_enabled_is_a_bool_and_never_raises() -> None:
    assert isinstance(eye_paint.composition_enabled(), bool)


def _fake_windll(result: int, flag_value: int):
    def query(ref) -> int:
        ref._obj.value = flag_value              # ctypes.byref 的底下就是那个 c_int
        return result

    return types.SimpleNamespace(dwmapi=types.SimpleNamespace(DwmIsCompositionEnabled=query))


def test_composition_disabled_is_reported_as_false(monkeypatch) -> None:
    monkeypatch.setattr(eye_paint, "_on_windows", lambda: True)
    monkeypatch.setattr(eye_paint.ctypes, "windll", _fake_windll(0, 0), raising=False)
    assert eye_paint.composition_enabled() is False
    monkeypatch.setattr(eye_paint.ctypes, "windll", _fake_windll(0, 1), raising=False)
    assert eye_paint.composition_enabled() is True


def test_composition_query_errors_fall_back_to_true(monkeypatch) -> None:
    monkeypatch.setattr(eye_paint, "_on_windows", lambda: True)

    class Boom:
        def __getattr__(self, name):
            raise OSError("没有 dwmapi.dll")

    monkeypatch.setattr(eye_paint.ctypes, "windll", Boom(), raising=False)
    assert eye_paint.composition_enabled() is True
    # 调用本身失败（HRESULT 不为 0）时回报的「没开」不可信
    monkeypatch.setattr(eye_paint.ctypes, "windll", _fake_windll(-2147467259, 0), raising=False)
    assert eye_paint.composition_enabled() is True


def test_not_windows_means_composition(monkeypatch) -> None:
    monkeypatch.setattr(eye_paint, "_on_windows", lambda: False)
    assert eye_paint.composition_enabled() is True


@pytest.mark.parametrize("size", [44, 64])
def test_circle_mask_is_a_circle_of_that_size(size: int) -> None:
    region = eye_paint.circle_mask(size)
    assert region.boundingRect() == QRect(0, 0, size, size)
    mid = size // 2
    assert region.contains(QPoint(mid, mid))
    assert region.contains(QPoint(mid, 1)) and region.contains(QPoint(1, mid))
    for corner in ((0, 0), (size - 1, 0), (0, size - 1), (size - 1, size - 1)):
        assert not region.contains(QPoint(*corner)), f"四角要切掉：{corner}"


def test_circle_mask_takes_a_rect_too() -> None:
    region = eye_paint.circle_mask(QRect(10, 10, 44, 44))
    assert region.boundingRect() == QRect(10, 10, 44, 44)
    assert region.contains(QPoint(32, 32)) and not region.contains(QPoint(11, 11))


# ---------------------------------------------------------------- 8. 铁律 5 与分工

def test_module_contains_no_pictographs_and_no_second_icon_set() -> None:
    from tests.test_plain_text_ui import _pictograph_in

    src = (ROOT / "ui" / "widgets" / "eye_paint.py").read_text(encoding="utf-8")
    assert not _pictograph_in(src), "画法模块里一个图形字符都不许有（铁律 5）"
    assert "def line_icon" not in src, "线条图标只有 line_icons.py 一处（统一接口约定）"


def test_the_bubble_icons_exist_in_line_icons() -> None:
    from ui.widgets import line_icons

    for name in ("chat", "format", "check", "workbench"):
        assert name in line_icons.ICON_NAMES, name
