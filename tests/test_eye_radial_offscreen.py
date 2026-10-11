"""眼睛头上那四颗圆钮：图标圆钮、环形排布、带动画（`ui/widgets/eye_bubbles.py` +
`eye_geometry.radial_layout`，2026-09-27 第二轮 S6 #15）。

用户原话（2026-09-25）：「眼睛冒出的泡改成只有图标的圆形按钮，环形围着眼睛排开，带动画。」

锁的几件事：
- **摆位是纯算术**（`radial_layout` 只吃 QRect / QPoint）：四颗在张开 120 度的弧上等距、从左到右、
  缺省朝上；头上放不下翻到脚下；贴着屏幕左 / 右边时扇面往里转 30 度；窗口是几个圆的外接矩形加
  阴影边，钳进可用区；**一颗都不压到眼睛**——拿几百个锚点扫遍整块屏，含负坐标的副屏。
- **圆钮只有图标不写字**：`text()` 为空，那四个词在读屏名里，悬停说明是「名：一句说明」；直径 `T.px(40)`；
  不用布局；objectName 仍是 `eyeBubbleKey`（`press_feedback.EXCLUDED` 按它不接波纹）。
- **动画**：冒出来时后面那颗晚于前面那颗（`local_progress`）、真跑到头四颗都到位；`hide_animated`
  倒着放完才藏、`_finish_now` 一步到头；藏起来那一刻动画停。
- **Win7 没开桌面合成**：遮罩 = 四个圆的并集，且不放动画（直接到位）。
- **真鼠标**（`QTest.mouseClick(win.windowHandle(), …)`）点第二颗，整理那扇小窗真开出来
  ——2026-09-23 复核那条：`btn.click()` 不经过应用级过滤器，照不出「按下那一刻泡就没了」。
- 铁律 5：模块源码、每颗的读屏名与悬停说明里一个图形字符、一个 Markdown 记号都没有；
  `base.qss` 里那几条胶囊规则已经删干净。
- Win7 版（Python 3.8 + PySide2）：模块里没有运行时会炸的 3.9+ 写法，只用两个绑定都有的 Qt API。

等动画不用 `QTest.qWait`（Win7 垫片没有它）：自己转事件循环到条件成立或超时（`_spin_until`）。
"""

from __future__ import annotations

import ast
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import (  # noqa: E402
    QCoreApplication,
    QElapsedTimer,
    QEvent,
    QEventLoop,
    QLineF,
    QPoint,
    QRect,
    Qt,
    QVariantAnimation,
)
from PySide6.QtGui import QRegion  # noqa: E402
from PySide6.QtWidgets import QAbstractButton, QApplication, QPushButton  # noqa: E402

from bll.widgets.theme import T  # noqa: E402
from ui.widgets import eye_bubbles as bubbles_mod  # noqa: E402
from ui.widgets import eye_paint  # noqa: E402
from ui.widgets.eye_assistant import EyeAssistant  # noqa: E402
from ui.widgets.eye_bubbles import (  # noqa: E402
    BUBBLES,
    CHIP_PX,
    GAP_PX,
    EyeBubbleMenu,
    chip_diameter,
    eye_disc,
    local_progress,
)
from ui.widgets.eye_geometry import FAN_TURN_DEGREES, radial_layout, ring_radius  # noqa: E402
from tests import probes_shell as ps  # noqa: E402

_app = QApplication.instance() or QApplication([])

#: 一块 1600x900 的屏，外加一块摆在它左边、坐标是负的副屏
AREA = QRect(0, 0, 1600, 900)
LEFT_OF = QRect(-1920, 0, 1920, 1080)
#: 几何用例统一用的尺寸：眼睛半径 22、圆钮 40、间隙 8 → 圆心离眼睛圆心 50；阴影边 10
EYE_R, CHIP, PAD = 22, 40, 10
RADIUS = EYE_R + 8 + CHIP // 2
NAMES = ["明言AI", "整理", "核对", "新建订单文件夹", "工作台"]


def _spin_until(pred, ms: int = 3000) -> bool:
    """转事件循环直到 `pred()` 成立或超时（不用 QTest.qWait：Win7 垫片没有它）。"""
    clock = QElapsedTimer()
    clock.start()
    while not pred() and clock.elapsed() < ms:
        _app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
        time.sleep(0.004)
    return bool(pred())


def _angle(anchor: QPoint, centre: QPoint) -> float:
    """锚点到圆心的角（Qt 约定：逆时针为正、90 度朝上）。"""
    return QLineF(anchor, centre).angle()


def _dist(a: QPoint, b: QPoint) -> float:
    return QLineF(a, b).length()


def _circle_rect(centre: QPoint, chip: int) -> QRect:
    lo = chip // 2
    return QRect(centre.x() - lo, centre.y() - lo, chip, chip)


# ---------------------------------------------------------------- 1. 纯算术：radial_layout

def _steps(angles: list) -> list:
    return [((a - b) + 180.0) % 360.0 - 180.0 for a, b in zip(angles, angles[1:])]


#: 传 50 进去、四颗 40 像素的圆钮要互不相压，模块会把半径加大到这个数（`ring_radius`）
RING = ring_radius(4, RADIUS, CHIP, 0)


def test_four_chips_sit_on_a_120_degree_arc_evenly_spaced_left_to_right_and_apart() -> None:
    """120 度、左右对称正对上方、等分；相邻两颗不许压在一起（复核抓到：40 像素的圆钮在半径 50 的
    120 度弧上均分只剩 34 像素，每颗压着左邻 6 像素）——放不下就加大半径，扇面不张大。"""
    anchor = QPoint(800, 600)
    _rect, centres = radial_layout(AREA, anchor, 4, CHIP, RADIUS, PAD)
    assert len(centres) == 4
    angles = [_angle(anchor, c) for c in centres]
    assert angles == pytest.approx([150.0, 110.0, 70.0, 30.0], abs=1.5), angles
    assert RING > RADIUS
    for c in centres:
        assert _dist(anchor, c) == pytest.approx(RING, abs=1.0)
    for a, b in zip(centres, centres[1:]):
        assert _dist(a, b) >= CHIP - 0.5, f"相邻两颗压在一起：{_dist(a, b)}"
    xs = [c.x() for c in centres]
    assert xs == sorted(xs), "顺序要从左到右（明言AI 在最左）"


@pytest.mark.parametrize("chip, radius, spacing", [(40, 50, 4), (50, 62, 5), (60, 75, 6), (40, 40, 4), (40, 200, 4)])
def test_adjacent_chips_keep_the_asked_spacing_at_any_size(chip: int, radius: int, spacing: int) -> None:
    """留不下 `spacing` 就加大半径；本来就够的半径不动；哪种字号都不许压。"""
    anchor = QPoint(800, 600)
    _rect, centres = radial_layout(AREA, anchor, 4, chip, radius, PAD, spacing=spacing)
    for a, b in zip(centres, centres[1:]):
        assert _dist(a, b) >= chip + spacing - 0.5, (chip, radius, _dist(a, b))
    want = ring_radius(4, radius, chip, spacing)
    assert want >= radius
    if radius >= 200:
        assert want == radius, "本来就留得下的半径不该被动"
    assert all(_dist(anchor, c) == pytest.approx(want, abs=1.0) for c in centres)


def test_the_fan_points_up_when_there_is_room() -> None:
    anchor = QPoint(800, 600)
    _rect, centres = radial_layout(AREA, anchor, 4, CHIP, RADIUS, PAD)
    assert all(c.y() < anchor.y() for c in centres)


def test_the_fan_flips_below_when_there_is_no_room_above() -> None:
    anchor = QPoint(800, EYE_R)
    rect, centres = radial_layout(AREA, anchor, 4, CHIP, RADIUS, PAD)
    assert all(c.y() > anchor.y() for c in centres), "头上放不下该翻到脚下"
    angles = [_angle(anchor, c) for c in centres]
    assert angles == pytest.approx([210.0, 250.0, 290.0, 330.0], abs=1.5), angles
    assert AREA.contains(rect)


@pytest.mark.parametrize("side", ["left", "right"])
def test_near_a_side_edge_the_fan_turns_inward_by_thirty_degrees(side: str) -> None:
    """锚点离边 70 像素（半径已加大到 RING）：不转的扇面伸出可用区，往里转 30 度之后正好放得下
    ——所以这一条只有「转」在起作用、没有钳位平移，角度可以逐颗核。"""
    from ui.widgets import eye_geometry as geo

    anchor = QPoint(70, 600) if side == "left" else QPoint(1600 - 70, 600)
    plain = geo._circles_box(geo._round_centres(anchor, geo._fan_offsets(4, RING, True, 0.0)), CHIP, PAD)   # noqa: SLF001
    assert not AREA.contains(plain), "这个锚点得是「不转就伸出去」的，不然这条用例什么都没验"
    rect, centres = radial_layout(AREA, anchor, 4, CHIP, RADIUS, PAD)
    base = [150.0, 110.0, 70.0, 30.0]
    turn = -FAN_TURN_DEGREES if side == "left" else FAN_TURN_DEGREES
    want = [a + turn for a in base]
    got = [_angle(anchor, c) for c in centres]
    for g, e in zip(got, want):
        assert abs(((g - e) + 180.0) % 360.0 - 180.0) < 1.5, (side, got, want)
    for c in centres:
        assert _dist(anchor, c) == pytest.approx(RING, abs=1.0), "转了但没被钳位平移"
    assert AREA.contains(rect)


def test_flush_against_the_edge_the_ring_is_shifted_but_stays_off_the_eye_and_its_status_ring() -> None:
    """眼睛贴死屏幕右边（缺省位置就是这样）：转 30 度之后仍伸出去一截，整扇被钳位平移；
    平移之后最近那颗离眼睛底盘仍有一段——不只不压底盘，连底盘外 4 像素的状态环也不压
    （复核抓到半径 50 时只剩 1 像素；半径加大之后够了）。"""
    anchor = QPoint(1600 - EYE_R, 600)
    rect, centres = radial_layout(AREA, anchor, 4, CHIP, RADIUS, PAD)
    assert AREA.contains(rect)
    assert rect.x() + rect.width() == AREA.x() + AREA.width(), "贴着右边钳住"
    assert min(_dist(anchor, c) for c in centres) >= EYE_R + CHIP / 2.0 + 4.0 + 4.0
    assert all(c.x() < anchor.x() + RING for c in centres), "整扇往屏幕里挪了"


def test_in_the_middle_of_the_screen_the_fan_is_not_turned() -> None:
    anchor = QPoint(800, 600)
    _rect, centres = radial_layout(AREA, anchor, 4, CHIP, RADIUS, PAD)
    angles = [_angle(anchor, c) for c in centres]
    assert abs(angles[0] + angles[-1] - 180.0) < 3.0, "不贴边时扇面该左右对称、正对上方"


def test_the_window_is_the_bounding_box_plus_pad_and_holds_every_circle() -> None:
    anchor = QPoint(800, 600)
    rect, centres = radial_layout(AREA, anchor, 4, CHIP, RADIUS, PAD)
    for c in centres:
        assert rect.adjusted(PAD, PAD, -PAD, -PAD).contains(_circle_rect(c, CHIP)), (rect, c)
    lo = CHIP // 2
    assert rect.x() == min(c.x() for c in centres) - lo - PAD
    assert rect.y() == min(c.y() for c in centres) - lo - PAD
    assert rect.x() + rect.width() == max(c.x() for c in centres) + (CHIP - lo) + PAD
    assert rect.y() + rect.height() == max(c.y() for c in centres) + (CHIP - lo) + PAD


@pytest.mark.parametrize("area", [AREA, LEFT_OF, QRect(200, -900, 1600, 900)])
def test_every_anchor_on_the_screen_keeps_the_window_inside_and_off_the_eye(area: QRect) -> None:
    """拿几百个锚点扫遍整块屏（含四个角与贴死边的）：窗口在可用区里，一颗都不压眼睛。"""
    step = 61
    xs = list(range(area.x() + EYE_R, area.x() + area.width() - EYE_R + 1, step)) + \
        [area.x() + EYE_R, area.x() + area.width() - EYE_R]
    ys = list(range(area.y() + EYE_R, area.y() + area.height() - EYE_R + 1, step)) + \
        [area.y() + EYE_R, area.y() + area.height() - EYE_R]
    for x in xs:
        for y in ys:
            anchor = QPoint(x, y)
            rect, centres = radial_layout(area, anchor, 4, CHIP, RADIUS, PAD)
            assert area.contains(rect), (anchor, rect)
            for c in centres:
                assert rect.contains(_circle_rect(c, CHIP)), (anchor, c)
                assert _dist(anchor, c) >= EYE_R + CHIP / 2.0, f"锚点 {anchor} 上圆钮压到眼睛：{c}"
            for a, b in zip(centres, centres[1:]):
                assert _dist(a, b) >= CHIP - 0.5, f"锚点 {anchor} 上相邻两颗压在一起：{a} {b}"


@pytest.mark.parametrize("count", [0, 1, 2, 3, 5])
def test_other_counts_do_not_break_the_arithmetic(count: int) -> None:
    anchor = QPoint(800, 600)
    rect, centres = radial_layout(AREA, anchor, count, CHIP, RADIUS, PAD)
    assert len(centres) == count
    assert AREA.contains(rect)
    if count == 1:
        assert _angle(anchor, centres[0]) == pytest.approx(90.0, abs=1.5), "只有一颗摆在正上方"
    if count >= 2:
        angles = [_angle(anchor, c) for c in centres]
        assert angles[0] - angles[-1] == pytest.approx(120.0, abs=2.0)
        for a, b in zip(centres, centres[1:]):
            assert _dist(a, b) >= CHIP - 0.5, (count, _dist(a, b))          # 几颗都不许压在一起


def test_local_progress_staggers_the_chips() -> None:
    assert local_progress(0.0, 0) == 0.0
    assert local_progress(0.0, 3) == 0.0
    assert local_progress(1.0, 3) == 1.0
    assert local_progress(0.2, 0) > local_progress(0.2, 1) > local_progress(0.2, 2)
    assert local_progress(0.76, 0) == 1.0
    assert 0.0 < local_progress(0.5, 3) < 1.0
    assert local_progress(1.4, 2) == 1.0, "OutBack 会冲过 1，进度要钳住"


# ---------------------------------------------------------------- 2. 控件：一只裸眼睛

@pytest.fixture
def eye_and_menu():
    """一只桌面上的眼睛 + 它名下的一圈圆钮。**都收干净**：它们是顶层窗。"""
    eye = EyeAssistant()
    eye.set_corner("br", (16, 96))
    eye.show()
    _app.processEvents()
    menu = EyeBubbleMenu(eye)
    try:
        yield eye, menu
    finally:
        menu.hide()
        eye.hide()
        eye.close()
        eye.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_chips_are_icon_only_circles_with_names_and_tips(eye_and_menu) -> None:
    _eye, menu = eye_and_menu
    chips = menu.buttons()
    assert [c.accessibleName() for c in chips] == NAMES
    for chip, (key, name) in zip(chips, BUBBLES):
        assert isinstance(chip, QAbstractButton) and not isinstance(chip, QPushButton)
        assert chip.text() == "", "圆钮上不写字"
        # 悬停只是名字（2026-09-28 铁律 12：原先「名：一句说明」）
        assert chip.toolTip() == chip.accessibleName() == name
        assert chip.property("bubbleKey") == key
        assert chip.objectName() == "eyeBubbleKey", "press_feedback.EXCLUDED 按这个名字不接波纹"
        assert chip.width() == chip.height() == T.px(CHIP_PX) == chip_diameter()
    assert menu.layout() is None, "不用布局，位置由 radial_layout 算"
    assert EyeBubbleMenu.keys() == ["chat", "format", "check", "new_folder", "workbench"]


def _centre_of(chip) -> QPoint:
    """圆钮的圆心（屏幕坐标）。按 `宽 // 2` 算：`rect().center()` 对 40 像素的方块给 19。"""
    return chip.mapToGlobal(QPoint(chip.width() // 2, chip.height() // 2))


def _gaps(menu, eye) -> list:
    """每颗圆钮的边到眼睛底盘边的距离（像素）。"""
    anchor, eye_r = eye_disc(eye)
    d = chip_diameter()
    return [_dist(anchor, _centre_of(chip)) - eye_r - d / 2.0 for chip in menu.buttons()]


def test_chips_ring_the_eye_and_never_cover_it(eye_and_menu) -> None:
    """屏幕中间：每颗离底盘至少 GAP_PX、四颗一样远（圆钮之间留得下 SPACING_PX 的那个半径）；
    贴着屏幕边（缺省位置就是）：扇面被钳位平移过，间隙会小一点，但**一颗都不压到眼睛**。"""
    eye, menu = eye_and_menu
    eye.set_corner("br", (300, 300))                         # 离右下角远，扇面不转不钳
    menu.show_at(eye)
    menu._finish_now()                                       # noqa: SLF001
    gaps = _gaps(menu, eye)
    anchor, eye_r = eye_disc(eye)
    d = chip_diameter()
    want = ring_radius(len(BUBBLES), eye_r + T.px(GAP_PX) + d // 2, d, T.px(bubbles_mod.SPACING_PX)) - eye_r - d / 2.0
    for gap in gaps:
        assert gap >= T.px(GAP_PX) - 1.5, f"圆钮离眼睛底盘至少 {GAP_PX} 像素：{gap}"
        assert abs(gap - want) <= 1.5, f"四颗该一样远（{want}）：{gap}"
    assert eye.area().contains(menu.geometry())

    eye.set_corner("br", (0, 200))                           # 缺省：贴死右边的半胶囊
    menu.point_at(eye)
    for gap in _gaps(menu, eye):
        assert gap >= 0.0, f"圆钮压到眼睛了：{gap}"
    assert eye.area().contains(menu.geometry())


def test_the_pop_animation_staggers_and_reaches_the_end(eye_and_menu) -> None:
    eye, menu = eye_and_menu
    menu.show_at(eye)
    chips = menu.buttons()
    assert not menu.isHidden()
    assert ps.animating(menu)
    assert all(c.progress() == 0.0 for c in chips), "刚冒出来那一刻一颗都还没露"
    # 跑到一半：前面那颗比后面那颗先露
    assert _spin_until(lambda: chips[0].progress() > 0.0)
    if ps.animating(menu):
        assert chips[0].progress() >= chips[-1].progress()
    assert _spin_until(lambda: not ps.animating(menu))
    assert all(c.progress() == 1.0 for c in chips), [c.progress() for c in chips]
    assert not menu.isHidden()


def test_finish_now_jumps_the_pop_to_the_end(eye_and_menu) -> None:
    eye, menu = eye_and_menu
    menu.show_at(eye)
    menu._finish_now()                                       # noqa: SLF001
    assert not ps.animating(menu)
    assert all(c.progress() == 1.0 for c in menu.buttons())
    assert not menu.isHidden()


def test_hide_animated_plays_backwards_then_hides(eye_and_menu) -> None:
    """离屏上鼠标从不在眼睛上，`bubble_leave_ms`（2.5 秒）会替动画把它藏掉——复核用变异证明过这条
    原先靠那个计时器蒙混：把离开计时拨远、只给动画自己不到一秒。"""
    eye, menu = eye_and_menu
    menu.set_leave_ms(60000)
    menu.show_at(eye)
    menu._finish_now()                                       # noqa: SLF001
    menu.hide_animated()
    assert not menu.isHidden(), "倒着放的这段时间它还在"
    assert ps.animating(menu)
    assert _spin_until(menu.isHidden, 900), "倒放 180ms 之后该自己藏起来"
    assert not ps.animating(menu)


def test_hide_animated_mid_pop_reverses_from_where_it_is(eye_and_menu) -> None:
    """冒到一半又收：从此刻这一帧倒着放，不先跳到头（复核抓到那一跳）。"""
    eye, menu = eye_and_menu
    menu.set_leave_ms(60000)
    menu.show_at(eye)
    chips = menu.buttons()
    assert _spin_until(lambda: 0.0 < chips[0].progress() < 1.0, 900)
    before = [c.progress() for c in chips]
    menu.hide_animated()
    after = [c.progress() for c in chips]
    assert all(abs(a - b) <= 0.35 for a, b in zip(before, after)), (before, after)
    assert menu.collapsing()
    assert _spin_until(menu.isHidden, 900)


def test_finish_now_while_hiding_hides_at_once(eye_and_menu) -> None:
    eye, menu = eye_and_menu
    menu.show_at(eye)
    menu._finish_now()                                       # noqa: SLF001
    menu.hide_animated()
    menu._finish_now()                                       # noqa: SLF001
    assert menu.isHidden()
    # 藏着的时候再叫一次什么都不做
    menu.hide_animated()
    assert menu.isHidden() and not ps.animating(menu)


def test_hiding_stops_the_animation_and_a_new_show_starts_from_nothing(eye_and_menu) -> None:
    eye, menu = eye_and_menu
    menu.show_at(eye)
    assert ps.animating(menu)
    menu.hide()
    assert not ps.animating(menu)
    menu.show_at(eye)
    assert all(c.progress() == 0.0 for c in menu.buttons())
    assert ps.animating(menu)


def test_without_desktop_composition_the_mask_is_the_union_of_the_circles(
        eye_and_menu, monkeypatch) -> None:
    """Win7 经典主题：透明的地方会变黑，只留四个圆；眼睛不在这扇窗里，照常点得着。
    那时不放动画（缩小的圆钮周围会露黑），直接到位。"""
    monkeypatch.setattr(eye_paint, "composition_enabled", lambda: False)
    eye, menu = eye_and_menu
    menu.show_at(eye)
    _app.processEvents()
    assert not ps.animating(menu)
    assert all(c.progress() == 1.0 for c in menu.buttons())
    want = QRegion()
    for chip in menu.buttons():
        want = want.united(eye_paint.circle_mask(chip.geometry()))
    assert not menu.mask().isEmpty()
    assert menu.mask() == want
    # 眼睛的圆盘不在遮罩里（它是另一扇窗）
    anchor, _r = eye_disc(eye)
    assert not menu.mask().contains(anchor - menu.geometry().topLeft())
    # 合成回来了：遮罩清掉
    monkeypatch.setattr(eye_paint, "composition_enabled", lambda: True)
    menu.point_at(eye)
    assert menu.mask().isEmpty()


def test_painting_never_raises_at_any_progress(eye_and_menu) -> None:
    """每一帧都真画一次（缩小的、悬停的、按下的）——画不出来的表现是「点了没反应」。"""
    eye, menu = eye_and_menu
    menu.show_at(eye)
    for t in (0.0, 0.1, 0.5, 0.9, 1.0):
        menu._apply(t)                                       # noqa: SLF001
        menu.grab()
        for chip in menu.buttons():
            chip.setDown(True)
            chip.grab()
            chip.setDown(False)


# ---------------------------------------------------------------- 3. 真鼠标点第二颗

_OPEN: list = []


@pytest.fixture(autouse=True)
def _close_windows():
    yield
    while _OPEN:
        win = _OPEN.pop()
        try:
            win.close()
        except RuntimeError:
            pass
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _win():
    from activity.main_window import MainWindow

    win = MainWindow()
    win.resize(1440, 900)
    win.show()
    _app.processEvents()
    _OPEN.append(win)
    return win


def test_a_real_mouse_click_on_the_second_chip_opens_the_format_dock() -> None:
    """走窗口系统那条路点「整理」那颗圆钮，不是 `btn.click()`（理由见 test_eye_dock_offscreen 同名那条）。"""
    from PySide6.QtTest import QTest

    win = _win()
    QTest.qWaitForWindowExposed(win)
    win._eye.clicked.emit()                                  # noqa: SLF001
    bubbles = win._bubbles                                   # noqa: SLF001
    QTest.qWaitForWindowExposed(bubbles)
    bubbles._finish_now()                                    # noqa: SLF001
    _app.processEvents()
    assert not bubbles.isHidden()

    chip = bubbles.buttons()[1]                              # 「整理」
    assert chip.accessibleName() == "整理"
    at = chip.mapTo(bubbles, chip.rect().center())
    QTest.mouseClick(bubbles.windowHandle(), Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, QPoint(at.x(), at.y()))
    _app.processEvents()
    assert win._dock.current_key() == "format", "真鼠标点了圆钮，小窗没开出来"  # noqa: SLF001
    assert bubbles.isHidden()


def test_the_shell_collapses_the_ring_with_the_reverse_animation() -> None:
    """壳层那条「再点一次收起来」走 `hide_animated()`：倒放弹出动画、放完才藏；
    点了别处 / 鼠标走开那两条路照旧即时 `hide()`（`test_eye_dock_offscreen` 钉着）。"""
    from PySide6.QtCore import QVariantAnimation

    win = _win()
    bubbles = win._bubbles                                   # noqa: SLF001
    win._eye.clicked.emit()                                  # noqa: SLF001
    bubbles.set_leave_ms(60000)                              # 离屏上鼠标不在眼睛上，别让离开计时替动画藏掉它
    bubbles._finish_now()                                    # noqa: SLF001
    assert not bubbles.isHidden()
    win._eye.clicked.emit()                                  # noqa: SLF001
    assert ps.animating(bubbles)
    assert bubbles._anim.direction() == QVariantAnimation.Direction.Backward   # noqa: SLF001
    assert not bubbles.isHidden(), "倒放没放完就藏了，那就不叫动画"
    assert _spin_until(lambda: bubbles.isHidden(), 900), "倒放 180ms 之后该自己藏起来"
    assert not ps.animating(bubbles)
    # 收完再点一次：重新冒泡（藏着 = 开关又回到「开」）
    win._eye.clicked.emit()                                  # noqa: SLF001
    assert not bubbles.isHidden()
    bubbles.hide()


def test_clicking_the_eye_while_the_ring_is_collapsing_reopens_it() -> None:
    """收到一半又点眼睛：人是想重新冒泡（复核抓到这一下原先被吞掉——正在收时 hide_animated 什么都不做）。"""
    win = _win()
    bubbles = win._bubbles                                   # noqa: SLF001
    win._eye.clicked.emit()                                  # noqa: SLF001
    bubbles.set_leave_ms(60000)
    bubbles._finish_now()                                    # noqa: SLF001
    win._eye.clicked.emit()                                  # noqa: SLF001
    assert bubbles.collapsing()
    win._eye.clicked.emit()                                  # noqa: SLF001
    assert not bubbles.isHidden()
    assert ps.animating(bubbles) and not bubbles.collapsing(), "第三下该重新往外冒"
    bubbles._finish_now()                                    # noqa: SLF001
    assert all(c.progress() == 1.0 for c in bubbles.buttons())
    bubbles.hide()


# ---------------------------------------------------------------- 4. 铁律 5 与 Win7 版

_SRC = (ROOT / "ui" / "widgets" / "eye_bubbles.py").read_text(encoding="utf-8")


def test_module_and_every_chip_text_are_plain(eye_and_menu) -> None:
    from tests.test_plain_text_ui import _MARKDOWN_MARKERS, _pictograph_in

    assert not _pictograph_in(_SRC), "模块里一个图形字符都不许有（图标是画出来的）"
    _eye, menu = eye_and_menu
    for chip in menu.buttons():
        for text in (chip.accessibleName(), chip.toolTip()):
            assert text and not _pictograph_in(text), text
            assert not any(m in text for m in _MARKDOWN_MARKERS), text


def test_the_old_capsule_qss_is_gone() -> None:
    qss = (ROOT / "ui" / "styles" / "base.qss").read_text(encoding="utf-8")
    body = "\n".join(line for line in qss.splitlines() if not line.lstrip().startswith(("*", "/*")))
    assert "#eyeBubbleKey" not in body, "圆钮改由控件自己画，QSS 里的胶囊规则该删干净"
    assert "@{eye." not in body, "eye.* 那一族蓝在 QSS 里没有用处了"
    assert "#eyeBubbleMenu" in body, "圆钮那扇窗的透明底还要留着"


def test_bubbles_do_not_get_the_press_ripple() -> None:
    from ui.widgets import press_feedback

    assert "eyeBubbleKey" in press_feedback.EXCLUDED


def test_module_has_no_runtime_syntax_that_breaks_python_38() -> None:
    """Win7 版是 Python 3.8：`tuple[...]`、`X | None` 写在注解外面就当场抛；不用 match。"""
    from tests.test_eye_geometry import _runtime_nodes

    tree = ast.parse(_SRC, feature_version=(3, 8))
    assert any(isinstance(n, ast.ImportFrom) and n.module == "__future__"
               and any(a.name == "annotations" for a in n.names) for n in tree.body)
    bad = []
    for node in _runtime_nodes(tree):
        if (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name)
                and node.value.id in {"tuple", "list", "dict", "set", "frozenset", "type"}):
            bad.append(f"第 {node.lineno} 行：{node.value.id}[...]")
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            bad.append(f"第 {node.lineno} 行：X | Y")
    assert not bad, "\n".join(bad)
    assert "QTest.qWait(" not in _SRC and "event.position()" not in _SRC
    assert "QVariantAnimation" in _SRC and "OutBack" in _SRC


def test_the_animation_is_one_variant_animation_with_out_cubic(eye_and_menu) -> None:
    """OutCubic 不是 OutBack：进度钳在 0..1、圆钮画在自己的方框里，OutBack 冲过 1 的那一段既画不出来
    又白占最后几十毫秒（复核量过）。"""
    _eye, menu = eye_and_menu
    anim = menu._anim                                        # noqa: SLF001
    assert isinstance(anim, QVariantAnimation)
    assert anim.duration() == bubbles_mod.POP_MS == 180
    assert anim.easingCurve().type() == anim.easingCurve().Type.OutCubic
    # 最后一颗恰好在动画放完时到位（2026-10-08 加第五颗之后 SPAN 由颗数算）
    assert bubbles_mod.STAGGER * (len(bubbles_mod.BUBBLES) - 1) + bubbles_mod.SPAN == pytest.approx(1.0)
    assert bubbles_mod.local_progress(1.0, len(bubbles_mod.BUBBLES) - 1) == pytest.approx(1.0)
    assert bubbles_mod.STAGGER > 1000.0 / 60.0 / bubbles_mod.POP_MS, "错峰得比 60Hz 的一帧长，相邻两颗才分得开"


# ================================================================ 复核补的（2026-09-27）

def test_the_hit_area_is_the_circle_not_the_square(eye_and_menu) -> None:
    """控件是方的、画的是圆：方角上那一点不算点了这颗（两颗挨着时方角盖在邻居的圆上，会抢邻居的点）。"""
    eye, menu = eye_and_menu
    menu.show_at(eye)
    menu._finish_now()                                       # noqa: SLF001
    chip = menu.buttons()[1]
    side = chip.width()
    assert chip.hitButton(QPoint(side // 2, side // 2))
    assert not chip.hitButton(QPoint(0, 0)), "方角不在圆里"
    assert not chip.hitButton(QPoint(side - 1, side - 1))
    assert not chip.hitButton(QPoint(side - 1, 0))
    assert chip.hitButton(QPoint(side // 2, 1)), "圆的最上沿在圆里"


def test_no_shadow_is_painted_without_desktop_composition(eye_and_menu, monkeypatch) -> None:
    """Win7 经典主题：遮罩外是黑的，软阴影画出来只会是一圈黑边——一笔都不画。"""
    calls: list = []
    monkeypatch.setattr(eye_paint, "paint_soft_shadow", lambda *a, **k: calls.append(1))
    monkeypatch.setattr(eye_paint, "composition_enabled", lambda: False)
    eye, menu = eye_and_menu
    menu.show_at(eye)
    _app.processEvents()
    menu.repaint()
    _app.processEvents()
    assert calls == [], "没开桌面合成还在画阴影"
    monkeypatch.setattr(eye_paint, "composition_enabled", lambda: True)
    menu.point_at(eye)
    menu._finish_now()                                       # noqa: SLF001
    menu.repaint()
    _app.processEvents()
    assert calls, "开着合成却一笔阴影都没画"


def test_tooltips_show_on_a_window_that_never_takes_focus(eye_and_menu) -> None:
    _eye, menu = eye_and_menu
    assert menu.testAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips)


def test_the_shadow_margin_covers_the_shadow() -> None:
    """窗口四周留给阴影的空必须盖得住散开 + 下沉，不然阴影被窗边裁成一道直线。"""
    assert bubbles_mod.SHADOW_PX >= bubbles_mod.SHADOW_SPREAD_PX + bubbles_mod.SHADOW_DY_PX + 1


def test_chips_keep_clear_of_the_status_ring_at_the_default_flush_position(eye_and_menu) -> None:
    """缺省位置贴死屏幕右边：原先整扇被钳位平移，离眼睛底盘只剩 1 像素、压在状态环（盘外 4 像素）上。
    现在一档一档往里转到放得下为止，间隙仍是 GAP_PX（12 像素）。"""
    eye, menu = eye_and_menu
    eye.set_corner("br", (0, 200))
    menu.point_at(eye)
    for gap in _gaps(menu, eye):
        assert gap >= T.px(GAP_PX) - 1.5, f"贴边时圆钮压到状态环上：{gap}"
    assert eye.area().contains(menu.geometry())


def test_the_chat_chip_tooltip_names_both_places_it_can_open() -> None:
    """0.9.0 放行审那条（「明言AI」泡的悬停要把两种去处都说对）的意图：**悬停不许说错话**。
    2026-09-28 铁律 12 起悬停只是名字，一句说明都没有了，也就不可能说错——锁的是这张表只剩名字，
    谁再给某一颗加回一句说明（三元组）这里当场红。"""
    assert all(len(row) == 2 for row in bubbles_mod.BUBBLES), bubbles_mod.BUBBLES
    names = dict(bubbles_mod.BUBBLES)
    # 名字要短（「新建订单文件夹」七个字是最长的那个名字，2026-10-08），不带句读
    assert names["chat"] == "明言AI" and all(len(n) <= 7 for n in names.values()), names
    assert not any(c in n for n in names.values() for c in "，。：；（"), names
