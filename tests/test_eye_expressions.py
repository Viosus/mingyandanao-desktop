"""小眼睛的表情与眨眼（2026-11-02 用户：「给明言大脑的小眼睛加几个表情，比如眨眼、笑、惊讶（眼睛旁边出现
红色感叹号）等等，想办法多加几个，然后把眨眼做成循环播放」）。

画法在 `ui/widgets/eye_paint.py`，什么时候换在 `ui/widgets/eye_assistant.py`。锁这几条：
1. 表情只有登记的那几种，每一种真画出不一样的东西（按像素验：眼皮盖住的地方是底盘色、笑眼是月牙、
   惊讶眼白更大、困与难过往下看、难过眼角有泪、惊讶配红色感叹号、疑惑配问号）；没有表情、不眨时画出来与原先一字不差；
2. 眨眼循环缺省关着（`eye.blink: false`，2026-11-03 用户「眨眼的动画先关掉」）；开着时露着的排下一次、眨完再排，
   藏起来就停；笑与困本来闭着，不眨；
3. 表情谁来定按分量：出错的惊讶压过一切，心情与壳层点名同档，困最低；回到闲着不收心情，新的一轮活收心情与困；
4. 心情经 `set_state` 进来但不是状态：外圈照闲着画、`state()` 是 idle；
5. 闲着又很久没人动鼠标就犯困，鼠标一动就醒；眨眼开着时醒来眨一下，关着就只是睁眼；
6. 眼睛仍然一个字不说：悬停只有名字；画法模块里一个图形字符都没有（铁律 5）；
7. 测试与自检不自己眨（`BLINK_AUTO` 关着），要眨的用例自己点名、并把 `eye.blink` 打开；
8. 鼠标停在眼睛上、点它、点它冒出来的圆钮都不换表情（2026-11-03 用户「点击眼睛的时候也不要有任何表情」
   「包括指着眼睛的时候也不要有表情」）。
"""

from __future__ import annotations

import math
import os
import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QEnterEvent, QImage, QMouseEvent, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.widgets import theme  # noqa: E402
from tests import probes_shell as ps  # noqa: E402
from ui.widgets import eye_assistant as eye_mod  # noqa: E402
from ui.widgets import eye_paint  # noqa: E402
from ui.widgets.eye_assistant import EYE_DEFAULTS, EyeAssistant, eye_setting  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])

A = QRect(0, 0, 1600, 900)
C = QPointF(50, 50)
R = 40.0


# ---------------------------------------------------------------- 画出来看

def _canvas(w: int = 100, h: int = 100) -> QImage:
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    return img


def _paint(draw, w: int = 100, h: int = 100) -> QImage:
    img = _canvas(w, h)
    p = QPainter(img)
    try:
        draw(p)
    finally:
        p.end()
    return img


def _eye(expression: str = "", blink: float = 0.0, angle: float = 0.0, offset: float = 0.0,
         tk: dict | None = None) -> QImage:
    tk = tk or theme.tokens("light")
    return _paint(lambda p: eye_paint.paint_eye(p, C, R, angle, offset, tk, expression=expression,
                                                blink=blink))


def _close(img: QImage, x: int, y: int, hex_color: str, tol: int = 12) -> bool:
    got, want = img.pixelColor(x, y), QColor(hex_color)
    return (got.alpha() == 255 and abs(got.red() - want.red()) <= tol
            and abs(got.green() - want.green()) <= tol and abs(got.blue() - want.blue()) <= tol)


def _same(a: QImage, b: QImage) -> bool:
    return a.size() == b.size() and all(a.pixel(x, y) == b.pixel(x, y)
                                        for y in range(a.height()) for x in range(a.width()))


@pytest.fixture
def light():
    before = theme.current_mode()
    theme.set_mode("light")
    try:
        yield theme.tokens()
    finally:
        theme.set_mode(before)


def test_the_expression_roster_is_fixed() -> None:
    assert eye_paint.EXPRESSIONS == ("", "smile", "surprised", "puzzled", "sleepy", "asleep", "sad")
    assert eye_paint.BADGE_OF == {"surprised": "bang", "puzzled": "question"}
    assert set(eye_paint.BADGE_OF) <= set(eye_paint.EXPRESSIONS)


def test_no_expression_and_no_blink_paints_exactly_what_it_used_to(light) -> None:
    """老调用（不传新参数）一个像素都不变；认不得的表情名按平常画。"""
    old = _paint(lambda p: eye_paint.paint_eye(p, C, R, 0.0, 0.0, light))
    assert _same(old, _eye("", 0.0, tk=light))
    assert _same(old, _eye("莫名其妙", 0.0, tk=light))


def test_every_expression_looks_different_from_neutral_and_from_each_other(light) -> None:
    looks = {name: _eye(name, tk=light) for name in eye_paint.EXPRESSIONS}
    names = list(looks)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            assert not _same(looks[a], looks[b]), f"{a!r} 与 {b!r} 画出来一模一样"


def test_blink_covers_the_eye_from_the_top_and_draws_a_closed_line_when_shut(light) -> None:
    # 平常看右下不用力（offset 0 按 0.25 算）：眼白圆心 (50+1.8, 50)，半径 21.6
    half = _eye("", 0.5, tk=light)
    assert _close(half, 52, 50 - 14, light["eye.body"]), "眨到一半：眼白上半截被眼皮（底盘色）盖住"
    assert _close(half, 52 - 16, 50 + 8, light["eye.sclera"]), "下半截还是眼白"
    shut = _eye("", 1.0, tk=light)
    assert _close(shut, 52 - 16, 50 + 8, light["eye.body"]), "闭上：整个眼白都盖住了"
    assert _close(shut, 52, 50, light["eye.pupil"], tol=40), "闭着的那道线在眼白正中"
    assert _close(shut, 52, 50 - 14, light["eye.body"])


def test_smile_is_an_upward_crescent_with_no_pupil(light) -> None:
    img = _eye("smile", tk=light)
    assert _close(img, 50, 50 - 17, light["eye.sclera"]), "月牙的顶上是眼白"
    assert _close(img, 50, 50, light["eye.body"]), "中间没有瞳孔、没有眼白：底盘色"
    assert _close(img, 50, 50 + 12, light["eye.body"])
    # 眨眼对笑眼不起作用（本来就闭着）
    assert _same(img, _eye("smile", 1.0, tk=light))


def test_surprised_opens_the_eye_wider_with_a_smaller_pupil(light) -> None:
    plain = _eye("", angle=0.0, offset=0.0, tk=light)
    wide = _eye("surprised", angle=0.0, offset=0.0, tk=light)
    # 眼白圆心 x 约 52：往上 23 像素处，平常（半径 21.6）已经是底盘，惊讶（半径 24）还是眼白
    assert _close(plain, 52, 50 - 23, light["eye.body"])
    assert _close(wide, 52, 50 - 23, light["eye.sclera"])
    # 瞳孔：平常半径 9.6、惊讶 6.8——离瞳孔中心 8 像素处只有平常还是瞳孔
    assert _close(plain, 53 + 8, 51, light["eye.pupil"])
    assert not _close(wide, 53 + 8, 51, light["eye.pupil"])


def test_sleepy_droops_the_lid_halfway_and_looks_down(light) -> None:
    img = _eye("sleepy", angle=0.0, offset=1.0, tk=light)
    assert _close(img, 50, 50 - 10, light["eye.body"]), "上半截被眼皮盖住"
    assert _close(img, 50 - 14, 50 + 10, light["eye.sclera"]), "下半截还露着眼白"
    # 往下看：瞳孔在中心偏下
    assert _close(img, 50, 50 + 10, light["eye.pupil"])
    assert not _close(img, 50, 50 - 2, light["eye.pupil"])


def test_sad_tilts_the_lid_and_hangs_a_tear(light) -> None:
    img = _eye("sad", angle=0.0, offset=1.0, tk=light)
    # 看着右边：眼皮往左边低——眼白左上角盖得比右上角深
    left_covered = sum(_close(img, 50 - 12, y, light["eye.body"]) for y in range(36, 50))
    right_covered = sum(_close(img, 50 + 12, y, light["eye.body"]) for y in range(36, 50))
    assert left_covered > right_covered, (left_covered, right_covered)
    # 眼角底下那滴泪：眼白圆（半径 21.6）外面、左下方，有一块眼白色
    tear = [(x, y) for x in range(28, 46) for y in range(66, 84)
            if math.hypot(x - 50, y - 51) > 23.0 and _close(img, x, y, light["eye.sclera"])]
    assert tear, "难过的眼角该挂着一滴泪"
    assert not [(x, y) for x in range(28, 46) for y in range(66, 84)
                if math.hypot(x - 50, y - 51) > 23.0
                and _close(_eye("", tk=light), x, y, light["eye.sclera"])], "平常那儿什么都没有"


def test_puzzled_looks_up(light) -> None:
    img = _eye("puzzled", angle=0.0, offset=1.0, tk=light)
    plain = _eye("", angle=0.0, offset=1.0, tk=light)
    above = sum(_close(img, x, 50 - 9, light["eye.pupil"]) for x in range(40, 70))
    plain_above = sum(_close(plain, x, 50 - 9, light["eye.pupil"]) for x in range(40, 70))
    assert above > plain_above, "疑惑往上斜看：瞳孔该挪到中心上面"


# ---------------------------------------------------------------- 徽记

def test_badge_sits_at_the_top_right_and_flips_to_the_inside_when_the_eye_hugs_the_right_edge() -> None:
    at, big = eye_paint.badge_geometry(C, R, "")
    assert at.x() > C.x() and at.y() < C.y(), "圆盘：右上"
    assert 0 < big < R / 2
    at_left, big_left = eye_paint.badge_geometry(C, R, "left")
    assert at_left.x() > C.x() and at_left.y() < C.y(), "贴着左边屏幕边：还是右上（那一侧是屏幕里面）"
    at_right, _ = eye_paint.badge_geometry(C, R, "right")
    assert at_right.x() < C.x() and at_right.y() < C.y(), "贴着右边屏幕边：左上（右上是屏幕外面）"
    assert big_left == big
    # 一半在盘外：圆心离底盘圆心不到一个半径，最远那一点超出底盘
    reach = math.hypot(at.x() - C.x(), at.y() - C.y())
    assert reach < R < reach + big


@every_row("kind", ["bang", "question"])
@every_row("mode", ["light", "dark"])
def test_badge_is_a_red_disc_with_a_pale_mark_and_a_halo(kind: str, mode: str) -> None:
    tk = theme.tokens(mode)
    img = _paint(lambda p: eye_paint.paint_badge(p, QPointF(30, 30), 16.0, kind, tk), 60, 60)
    red = tk["brand.alarmRed"]
    assert _close(img, 30 + 12, 30, red) or _close(img, 30 + 13, 30 + 2, red), "圆片是红的"
    pale = tk["text.onDanger"]
    marks = [(x, y) for y in range(14, 46) for x in range(14, 46) if _close(img, x, y, pale, tol=30)]
    assert marks, "圆片上该有浅色的记号"
    if kind == "bang":
        assert _close(img, 30, 30 - 4, pale, tol=30), "感叹号那根竖条在正中"
        assert _close(img, 30, 30 + int(16 * 0.48), pale, tol=30), "底下那个点"
        assert _close(img, 30, 30 + 4, red), "竖条与点之间是断开的"
    else:
        assert _close(img, 30, 30 + int(16 * 0.56), pale, tol=30), "问号底下那个点"
        assert _close(img, 30, 30 - int(16 * 0.52), pale, tol=30), "钩子的顶"
    halo = tk["bg.app"]
    assert _close(img, 30 + 16, 30, halo, tol=20), "圆片外面垫一道 bg.app（半径 16 之外那一圈）"
    assert img.pixelColor(30 + 19, 30).alpha() == 0, "垫底之外什么都不画"


def test_only_surprised_and_puzzled_carry_a_badge(light) -> None:
    for name in eye_paint.EXPRESSIONS:
        img = _paint(lambda p, n=name: eye_paint.paint_eye_badge(p, C, R, n, "", light))
        at, _big = eye_paint.badge_geometry(C, R, "")
        x, y = int(at.x()), int(at.y())
        if name in eye_paint.BADGE_OF:
            # 圆心那一格可能正压在记号的抗锯齿边上：只认「画了东西、不透明」，颜色由上面那条徽记用例验
            assert img.pixelColor(x, y).alpha() == 255, name
        else:
            assert img.pixelColor(x, y).alpha() == 0, f"{name!r} 不该有徽记"


def test_unknown_badge_kind_and_zero_radius_draw_nothing() -> None:
    img = _paint(lambda p: (eye_paint.paint_badge(p, QPointF(30, 30), 16.0, "star"),
                            eye_paint.paint_badge(p, QPointF(30, 30), 0.0, "bang")), 60, 60)
    assert all(img.pixelColor(x, y).alpha() == 0 for y in range(60) for x in range(60))


def test_painter_state_survives_the_new_painters() -> None:
    img = _canvas()
    painter = QPainter(img)
    try:
        painter.setBrush(QColor("#123456"))
        painter.setPen(QColor("#654321"))
        for name in eye_paint.EXPRESSIONS:
            eye_paint.paint_eye(painter, C, R, 0.3, 0.8, expression=name, blink=0.4)
        eye_paint.paint_eye_badge(painter, C, R, "surprised", "right")
        assert painter.brush().color().name() == "#123456"
        assert painter.pen().color().name() == "#654321"
        assert painter.clipRegion().isEmpty() or not painter.hasClipping()
    finally:
        painter.end()


def test_the_paint_module_still_has_no_pictographs() -> None:
    from tests.test_plain_text_ui import _pictograph_in

    for name in ("eye_paint.py", "eye_assistant.py"):
        src = (ROOT / "ui" / "widgets" / name).read_text(encoding="utf-8")
        assert not _pictograph_in(src), f"{name}：一个图形字符都不许有（铁律 5），记号是画的"


# ---------------------------------------------------------------- 眼睛本体

def _fake(*screens):
    state = [(name, QRect(rect)) for name, rect in screens]
    return state, (lambda: list(state))


@pytest.fixture
def make_eye():
    made: list[EyeAssistant] = []

    def _make(**kw) -> EyeAssistant:
        _state, provider = _fake(("A", A))
        eye = EyeAssistant(screens_provider=provider)
        eye.set_screen_name("A")
        eye._rng = random.Random(7)                                 # noqa: SLF001
        for key, value in kw.items():
            setattr(eye, key, value)
        made.append(eye)
        return eye

    yield _make
    for eye in made:
        try:
            eye.dispose()
            eye.hide()
            eye.deleteLater()
        except RuntimeError:
            pass
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _enter(eye) -> None:
    pos = QPointF(10, 10)
    eye.enterEvent(QEnterEvent(pos, pos, pos))


def _leave(eye) -> None:
    eye.leaveEvent(QEvent(QEvent.Type.Leave))


def _click(eye) -> None:
    pos = QPointF(10, 10)
    press = QMouseEvent(QEvent.Type.MouseButtonPress, pos, pos, Qt.MouseButton.LeftButton,
                        Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    release = QMouseEvent(QEvent.Type.MouseButtonRelease, pos, pos, Qt.MouseButton.LeftButton,
                          Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    eye.mousePressEvent(press)
    eye.mouseReleaseEvent(release)


def _blink_on(monkeypatch, **more) -> None:
    """把配置 `eye.blink` 打开（缺省关着），别的键照旧；`more` 里的键一并盖上。"""
    real = eye_mod.eye_setting
    settings = {"blink": True, **more}
    monkeypatch.setattr(eye_mod, "eye_setting", lambda key: settings[key] if key in settings else real(key))


def test_blinking_is_off_by_default_even_with_the_test_switch_on(make_eye) -> None:
    assert EyeAssistant.BLINK_AUTO is False, "conftest 会话级把眨眼循环关着"
    assert eye_setting("blink") is False, "配置缺省：不眨（2026-11-03 用户「眨眼的动画先关掉」）"
    eye = make_eye(BLINK_AUTO=True)
    eye.show()
    assert not ps.blink_pending(eye) and not ps.blinking(eye), "配置关着：露面不排眨眼"
    eye.set_state("answered")
    eye.set_state("idle")
    eye._expr_timer.timeout.emit()                                   # noqa: SLF001
    assert not ps.blink_pending(eye), "表情收掉之后也不排"


def test_tests_run_with_the_blink_loop_off_and_it_can_be_turned_on_per_eye(monkeypatch, make_eye) -> None:
    _blink_on(monkeypatch)
    assert EyeAssistant.BLINK_AUTO is False, "conftest 会话级把眨眼循环关着"
    eye = make_eye()
    eye.show()
    assert not ps.blink_pending(eye), "测试开关关着时露面不排眨眼"
    eye.hide()
    on = make_eye(BLINK_AUTO=True)
    on.show()
    assert ps.blink_pending(on), "两个开关都开着：一露面就排下一次眨眼"
    lo, hi = eye_setting("blink_every_ms")
    assert lo <= on._blink_timer.interval() <= hi                    # noqa: SLF001
    on.hide()
    assert not ps.blink_pending(on) and not ps.blinking(on), "藏起来就停"
    on.show()
    assert ps.blink_pending(on)


def test_a_blink_closes_then_opens_and_the_loop_schedules_the_next_one(monkeypatch, make_eye) -> None:
    _blink_on(monkeypatch)
    eye = make_eye(BLINK_AUTO=True, _DOUBLE_BLINK_ODDS=0.0)
    eye.show()
    eye._blink_now()                                                 # noqa: SLF001
    assert ps.blinking(eye) and not ps.blink_pending(eye)
    anim = eye._blink_anim                                           # noqa: SLF001
    anim.setCurrentTime(anim.duration() // 2)
    assert ps.blink_level(eye) > 0.9, "走到一半：闭上了"
    anim.setCurrentTime(anim.duration())
    assert not ps.blinking(eye)
    assert ps.blink_level(eye) == 0.0, "眨完睁开"
    assert ps.blink_pending(eye), "眨完排下一次——循环播放"


def test_a_double_blink_runs_the_animation_twice(monkeypatch, make_eye) -> None:
    _blink_on(monkeypatch)
    eye = make_eye(BLINK_AUTO=True, _DOUBLE_BLINK_ODDS=1.0)
    eye.show()
    eye._blink_now()                                                 # noqa: SLF001
    anim = eye._blink_anim                                           # noqa: SLF001
    anim.setCurrentTime(anim.duration())
    assert ps.blinking(eye), "连眨两下：第一下完了接着第二下"
    anim.setCurrentTime(anim.duration())
    assert not ps.blinking(eye) and ps.blink_pending(eye)


def test_smiling_and_sleepy_eyes_do_not_blink(monkeypatch, make_eye) -> None:
    _blink_on(monkeypatch)
    eye = make_eye(BLINK_AUTO=True)
    eye.show()
    ps.set_expression(eye, "smile")
    eye._blink_now()                                                 # noqa: SLF001
    assert not ps.blinking(eye), "笑着本来就闭着眼，不眨"
    assert ps.blink_pending(eye), "但循环不断：下一次照排"
    ps.set_expression(eye, "")
    eye._blink_now()                                                 # noqa: SLF001
    assert ps.blinking(eye)
    ps.set_expression(eye, "sleepy")
    assert not ps.blinking(eye) and ps.blink_level(eye) == 0.0, "换成困：正眨着的那一下停掉"


def test_alert_makes_the_eye_surprised_and_idle_clears_it_when_the_ring_goes(make_eye) -> None:
    eye = make_eye()
    eye.set_state("alert")
    assert ps.expression(eye) == "surprised" and ps.expression_source(eye) == "state"
    eye.set_state("idle")                       # 红圈还要亮一阵（alert_hold_ms）：表情跟着留
    assert eye.state() == "alert" and ps.expression(eye) == "surprised"
    eye._alert_timer.timeout.emit()                                  # noqa: SLF001
    assert eye.state() == "idle" and ps.expression(eye) == ""
    eye.set_state("alert")
    eye.set_state("thinking")                   # 新的一轮当场换：惊讶也收
    assert ps.expression(eye) == ""


def test_moods_change_the_face_but_are_not_states(make_eye) -> None:
    eye = make_eye()
    eye.set_state("answered")
    assert eye.state() == "idle", "心情不是状态，外圈照闲着画"
    assert ps.expression(eye) == "smile" and ps.expression_source(eye) == "mood"
    assert eye._expr_timer.isActive() and eye._expr_timer.interval() == eye.MOOD_HOLD_MS  # noqa: SLF001
    eye.set_state("idle")
    assert ps.expression(eye) == "smile", "回到闲着不收心情（它有自己的计时器）"
    eye._expr_timer.timeout.emit()                                   # noqa: SLF001
    assert ps.expression(eye) == ""
    eye.set_state("stopped")
    assert ps.expression(eye) == "sad" and eye.state() == "idle"
    eye.set_state("asking")
    assert ps.expression(eye) == "puzzled"
    assert not eye._expr_timer.isActive(), "等人确认的疑惑留到下一轮活开始"   # noqa: SLF001
    eye.set_state("thinking")
    assert ps.expression(eye) == "", "新的一轮活：收掉"


def test_an_error_outranks_moods_and_sleep(make_eye) -> None:
    eye = make_eye()
    eye.set_state("alert")
    eye.set_state("answered")
    assert ps.expression(eye) == "surprised", "答完了的笑压不过出错的惊讶"
    assert eye.state() == "alert"
    _enter(eye)
    assert ps.expression(eye) == "surprised"
    _leave(eye)
    assert ps.expression(eye) == "surprised", "鼠标进出不动它"
    ps.set_expression(eye, "sad")
    assert ps.expression(eye) == "surprised"


def test_hovering_and_clicking_the_eye_leave_the_face_alone(make_eye) -> None:
    """2026-11-03 用户「点击眼睛的时候也不要有任何表情」「包括指着眼睛的时候也不要有表情」。"""
    eye = make_eye()
    eye.show()
    seen: list[bool] = []
    eye.hovered.connect(seen.append)
    clicks: list[int] = []
    eye.clicked.connect(lambda: clicks.append(1))
    _enter(eye)
    assert ps.expression(eye) == "" and ps.expression_source(eye) == "", "鼠标停上来：没有表情"
    _click(eye)
    assert clicks == [1], "点了一下（冒泡的那一下）"
    assert ps.expression(eye) == "" and not ps.blinking(eye), "点它：没有表情、也不眨"
    _leave(eye)
    assert ps.expression(eye) == ""
    assert seen == [True, False], "进出照旧只报信号"
    assert "hover" not in eye_mod._EXPR_RANK, "没有「悬停」这一档"    # noqa: SLF001
    eye.set_state("answered")
    _enter(eye)
    _click(eye)
    _leave(eye)
    assert ps.expression(eye) == "smile" and ps.expression_source(eye) == "mood", "别人定的表情进出、点一下都不动"


def test_set_expression_holds_and_clears_only_its_own(make_eye) -> None:
    eye = make_eye()
    ps.set_expression(eye, "sad", 100)
    assert ps.expression(eye) == "sad" and ps.expression_source(eye) == "api"
    assert eye._expr_timer.isActive()                                # noqa: SLF001
    eye._expr_timer.timeout.emit()                                   # noqa: SLF001
    assert ps.expression(eye) == ""
    ps.set_expression(eye, "莫名其妙")
    assert ps.expression(eye) == "", "认不得的表情当没有"
    eye.set_state("asking")
    ps.set_expression(eye, "")
    assert ps.expression(eye) == "puzzled", "空串只收壳层自己点名的那一个"
    ps.set_expression(eye, "smile")
    assert ps.expression(eye) == "smile", "同档可以换"
    ps.set_expression(eye, "")
    assert ps.expression(eye) == ""


def test_it_gets_sleepy_when_nobody_moves_the_mouse_and_wakes_with_a_blink(monkeypatch, make_eye) -> None:
    eye = make_eye(BLINK_AUTO=True, _DOUBLE_BLINK_ODDS=0.0)
    clock = [1000.0]
    cursor = [QPoint(5, 5)]
    eye._now = lambda: clock[0]                                      # noqa: SLF001
    monkeypatch.setattr(eye_mod, "_cursor_pos", lambda: cursor[0])
    _blink_on(monkeypatch, sleep_after_s=5)
    eye.show()
    cursor[0] = QPoint(300, 300)
    eye._tick()                                                      # noqa: SLF001
    clock[0] += 3.0
    eye._tick()                                                      # noqa: SLF001
    assert ps.expression(eye) == "", "才 3 秒：还醒着"
    clock[0] += 3.0
    eye._tick()                                                      # noqa: SLF001
    assert ps.expression(eye) == "sleepy" and ps.expression_source(eye) == "sleep"
    eye.set_state("thinking")
    assert ps.expression(eye) == "", "新的一轮活：醒了"
    eye.set_state("idle")
    clock[0] += 10.0
    eye._tick()                                                      # noqa: SLF001
    assert ps.expression(eye) == "sleepy"
    cursor[0] = QPoint(301, 300)                # 有人动鼠标
    eye._tick()                                                      # noqa: SLF001
    assert ps.expression(eye) == "" and ps.blinking(eye), "醒来眨一下"


def test_sleep_can_be_switched_off(monkeypatch, make_eye) -> None:
    eye = make_eye()
    clock = [1000.0]
    eye._now = lambda: clock[0]                                      # noqa: SLF001
    monkeypatch.setattr(eye_mod, "_cursor_pos", lambda: QPoint(5, 5))
    real = eye_mod.eye_setting
    monkeypatch.setattr(eye_mod, "eye_setting",
                        lambda key: 0 if key in ("sleep_after_s", "asleep_after_s") else real(key))
    eye.show()
    eye._tick()                                                      # noqa: SLF001
    clock[0] += 100000.0
    eye._tick()                                                      # noqa: SLF001
    assert ps.expression(eye) == "", "两格都写 0：既不犯困也不睡着"


def test_waking_up_does_not_blink_while_blinking_is_off(monkeypatch, make_eye) -> None:
    """眨眼缺省关着：醒来那一下也不眨，只是睁眼（2026-11-03 用户「眨眼的动画先关掉」）。"""
    eye = make_eye(BLINK_AUTO=True)
    clock = [1000.0]
    cursor = [QPoint(5, 5)]
    eye._now = lambda: clock[0]                                      # noqa: SLF001
    monkeypatch.setattr(eye_mod, "_cursor_pos", lambda: cursor[0])
    real = eye_mod.eye_setting
    settings = {"sleep_after_s": 0, "asleep_after_s": 5}
    monkeypatch.setattr(eye_mod, "eye_setting", lambda key: settings.get(key, real(key)))
    assert eye_setting("blink") is False
    eye.show()
    eye._tick()                                                      # noqa: SLF001
    clock[0] += 6.0
    eye._tick()                                                      # noqa: SLF001
    assert ps.expression(eye) == "asleep"
    cursor[0] = QPoint(301, 300)                # 有人动鼠标：醒
    eye._tick()                                                      # noqa: SLF001
    assert ps.expression(eye) == ""
    assert not ps.blinking(eye) and not ps.blink_pending(eye), "睁眼就是睁眼，不眨、也不排下一次"


def test_the_badge_is_painted_inside_the_window_when_alerted(make_eye) -> None:
    from bll.widgets.theme import T, tokens

    eye = make_eye()
    eye.set_corner("br", (40, 200))             # 离边远：圆盘，徽记在右上
    eye.set_state("alert")
    img = eye.grab().toImage()
    at, big = eye_paint.badge_geometry(eye._eye_center(), T.px(eye._DISC) / 2.0, "")   # noqa: SLF001
    assert eye.rect().contains(QPoint(int(at.x() + big), int(at.y() - big))), "徽记整个在窗口里"
    assert _close(img, int(at.x()), int(at.y()), tokens()["brand.alarmRed"]) \
        or _close(img, int(at.x()), int(at.y()), tokens()["text.onDanger"], tol=30)
    eye.set_state("thinking")
    img = eye.grab().toImage()
    body = tokens()["eye.body"]
    assert not _close(img, int(at.x()), int(at.y()), tokens()["brand.alarmRed"]), "红圈灭了徽记就没了"
    eye.set_corner("br", (0, 200))              # 贴着右边：徽记翻到左上
    assert eye.edge() == "right"
    eye.set_state("alert")
    at2, _ = eye_paint.badge_geometry(eye._eye_center(), T.px(eye._DISC) / 2.0, "right")   # noqa: SLF001
    assert at2.x() < eye._eye_center().x()                           # noqa: SLF001
    assert eye.rect().contains(QPoint(int(at2.x() - big), int(at2.y() - big)))
    assert body


def test_the_eye_still_says_nothing_with_a_face_on(make_eye) -> None:
    from bll.version import AI_NAME

    eye = make_eye()
    for state in ("alert", "answered", "stopped", "asking"):
        eye.set_state(state)
        assert eye.toolTip() == AI_NAME, state
        assert eye.accessibleName() == AI_NAME


def test_dispose_stops_the_face_and_blink_timers(monkeypatch, make_eye) -> None:
    _blink_on(monkeypatch)
    eye = make_eye(BLINK_AUTO=True)
    eye.show()
    eye.set_state("answered")
    eye._blink_now()                                                 # noqa: SLF001
    eye.dispose()
    assert not eye._expr_timer.isActive()                            # noqa: SLF001
    assert not ps.blink_pending(eye) and not ps.blinking(eye)


def test_the_new_settings_have_defaults_and_bad_values_fall_back() -> None:
    assert EYE_DEFAULTS["blink"] is False, "2026-11-03 用户「眨眼的动画先关掉」：缺省不眨"
    assert eye_mod._coerce("blink", True) is True                    # noqa: SLF001
    assert eye_mod._coerce("blink", 1) is True                       # noqa: SLF001
    assert eye_mod._coerce("blink", "yes") is False, "写成字的当没设过"   # noqa: SLF001
    assert eye_mod._coerce("blink", None) is False                   # noqa: SLF001
    assert EYE_DEFAULTS["blink_every_ms"] == [2500, 6000]
    assert EYE_DEFAULTS["sleep_after_s"] == 180
    assert eye_mod._coerce("sleep_after_s", -5) == 0                 # noqa: SLF001
    assert eye_mod._coerce("sleep_after_s", 10 ** 9) == 86400         # noqa: SLF001
    assert eye_mod._coerce("sleep_after_s", "三分钟") == 180           # noqa: SLF001
    assert eye_mod._coerce("blink_every_ms", "2500,6000") == [2500, 6000]   # noqa: SLF001
    assert eye_mod._coerce("blink_every_ms", [100, 50]) == [100, 50]  # noqa: SLF001


def test_blink_span_never_goes_below_the_floor(monkeypatch, make_eye) -> None:
    eye = make_eye()
    real = eye_mod.eye_setting
    monkeypatch.setattr(eye_mod, "eye_setting",
                        lambda key: [10, 20] if key == "blink_every_ms" else real(key))
    lo, hi = eye._blink_span()                                       # noqa: SLF001
    assert lo == eye_mod._BLINK_FLOOR_MS and hi == lo               # noqa: SLF001


# ---------------------------------------------------------------- 对话页与壳层怎么报心情

@pytest.fixture
def windows():
    """主窗口也收干净（它名下的眼睛、泡、小窗是桌面上的顶层窗）。"""
    made: list = []
    yield made
    for win in made:
        try:
            win.close()
        except RuntimeError:
            pass
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _make_page(tmp_path):
    from activity.chat_activity import ChatActivity
    from bll.ai.chat_service import ChatService
    from bll.store import db

    db_path = str(tmp_path / "eye_mood.db")
    db.connect(db_path).close()
    page = ChatActivity()
    svc = ChatService(db_path=db_path, cfg={"mock": True})
    page._service = svc                                              # noqa: SLF001
    page._session_id = svc.create_session()                          # noqa: SLF001
    page._session_titled = True                                      # noqa: SLF001
    return page


def test_the_chat_page_reports_answered_stopped_and_asking(tmp_path) -> None:
    """答完报 answered（笑）、人按过停止的那一轮报 stopped（难过）、弹确认卡时报 asking（疑惑）——
    都走原来那条 `eye_state_handler`，不另开一条线。"""
    import inspect
    import types

    page = _make_page(tmp_path)
    states: list[str] = []
    page.eye_state_handler = states.append
    try:
        page._on_done("答完了。")                                       # noqa: SLF001
        assert states[-1] == "answered"
        page._worker = types.SimpleNamespace(requestInterruption=lambda: None)   # noqa: SLF001
        page._stop()                                                 # noqa: SLF001
        page._worker = None                                          # noqa: SLF001
        assert page._stop_asked is True                              # noqa: SLF001
        page._on_done("说到一半\n（已停止）")                          # noqa: SLF001
        assert states[-1] == "stopped"
        assert page._stop_asked is False, "报过一次就清掉，下一轮不算数"   # noqa: SLF001
        page._on_done("又答完了。")                                     # noqa: SLF001
        assert states[-1] == "answered"
        src = inspect.getsource(page._on_confirm_required)           # noqa: SLF001
        assert '_sync_eye("asking")' in src, "弹确认卡那一步要报 asking"
        page._on_error("连不上模型服务")                                # noqa: SLF001
        assert states[-1] == "alert"
    finally:
        page.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_picking_a_bubble_leaves_the_face_alone(windows) -> None:
    """2026-11-03 用户「点击眼睛的时候也不要有任何表情」：点圆钮不再笑（11-02 那版在这儿笑一下）。"""
    from activity.main_window import MainWindow

    win = MainWindow()
    windows.append(win)
    win.show()
    _app.processEvents()
    ctl = win._eye_ctl                                               # noqa: SLF001
    assert ps.expression(ctl.eye) == ""
    ctl.on_bubble_picked("workbench")
    assert ps.expression(ctl.eye) == "" and ps.expression_source(ctl.eye) == ""
    assert not ps.blinking(ctl.eye)
    assert ctl.eye.toolTip() == "明言AI", "悬停仍只有名字"


# ---------------------------------------------------------------- 睡着（2026-11-02 用户「做一个睡着的动画，如果10分钟没动鼠标，就睡着」）

def test_asleep_is_a_closed_eye_that_breathes_with_z_marks_floating_up(light) -> None:
    shut = _eye("asleep", angle=0.0, offset=1.0, tk=light)
    # 闭着：眼白整个被盖住、正中一道闭着的线；眼球往下看（线在中心偏下）
    assert _close(shut, 50 - 14, 50 + 6, light["eye.body"])
    line_rows = [y for y in range(40, 64) if _close(shut, 50, y, light["eye.pupil"], tol=40)]
    assert line_rows and min(line_rows) >= 50, f"闭着的线该在中心偏下：{line_rows}"
    # 呼吸：相位走到四分之一（眼球挪到最低）与四分之三（最高）那道线不在同一行
    low = _eye("asleep", angle=0.0, offset=1.0, tk=light)
    img_q = _paint(lambda p: eye_paint.paint_eye(p, C, R, 0.0, 1.0, light, expression="asleep", phase=0.25))
    img_3q = _paint(lambda p: eye_paint.paint_eye(p, C, R, 0.0, 1.0, light, expression="asleep", phase=0.75))
    rows_q = [y for y in range(40, 64) if _close(img_q, 50, y, light["eye.pupil"], tol=40)]
    rows_3q = [y for y in range(40, 64) if _close(img_3q, 50, y, light["eye.pupil"], tol=40)]
    assert rows_q and rows_3q and min(rows_q) > min(rows_3q), (rows_q, rows_3q)
    assert not _same(low, img_q)
    # 别的表情不看 phase
    assert _same(_eye("", tk=light), _paint(lambda p: eye_paint.paint_eye(p, C, R, 0.0, 0.0, light, phase=0.5)))
    # 小 z：底盘右上角外面有眼白色的笔画，而且随相位挪动
    z0 = _paint(lambda p: eye_paint.paint_sleep_marks(p, C, R, 0.0, "", light))
    z1 = _paint(lambda p: eye_paint.paint_sleep_marks(p, C, R, 0.4, "", light))
    marks0 = [(x, y) for x in range(55, 100) for y in range(0, 45) if z0.pixelColor(x, y).alpha() > 60]
    assert marks0, "睡着时头上该飘着小 z"
    assert all(math.hypot(x - 50, y - 50) > R * 0.5 for x, y in marks0), "小 z 在眼白外面"
    assert not _same(z0, z1), "相位变了小 z 要挪"
    assert all(z0.pixelColor(x, y).alpha() == 0 for x in range(0, 40) for y in range(0, 100)), "只在右上，左边不画"
    left = _paint(lambda p: eye_paint.paint_sleep_marks(p, C, R, 0.0, "right", light))
    assert [(x, y) for x in range(0, 45) for y in range(0, 45) if left.pixelColor(x, y).alpha() > 60], \
        "贴着右边屏幕边时小 z 飘在左上"
    assert eye_paint.BADGE_OF.get("asleep") is None, "睡着不配徽记"


def test_it_falls_asleep_after_ten_minutes_and_wakes_with_a_double_blink(monkeypatch, make_eye) -> None:
    _blink_on(monkeypatch)
    eye = make_eye(BLINK_AUTO=True, _DOUBLE_BLINK_ODDS=0.0)
    clock = [1000.0]
    cursor = [QPoint(5, 5)]
    eye._now = lambda: clock[0]                                      # noqa: SLF001
    monkeypatch.setattr(eye_mod, "_cursor_pos", lambda: cursor[0])
    eye.show()
    cursor[0] = QPoint(300, 300)
    eye._tick()                                                      # noqa: SLF001
    assert eye_setting("sleep_after_s") == 180 and eye_setting("asleep_after_s") == 600, "缺省：3 分钟困、10 分钟睡着"
    clock[0] += 200.0
    eye._tick()                                                      # noqa: SLF001
    assert ps.expression(eye) == "sleepy"
    assert not eye._sleep_timer.isActive(), "犯困还没睡着：呼吸动画不跑"   # noqa: SLF001
    clock[0] += 300.0                           # 共 500 秒：还没到 10 分钟
    eye._tick()                                                      # noqa: SLF001
    assert ps.expression(eye) == "sleepy"
    clock[0] += 120.0                           # 620 秒：睡着
    eye._tick()                                                      # noqa: SLF001
    assert ps.expression(eye) == "asleep" and ps.expression_source(eye) == "sleep"
    assert eye._sleep_timer.isActive(), "睡着了呼吸动画才跑"            # noqa: SLF001
    assert eye._sleep_timer.interval() == eye._SLEEP_FRAME_MS         # noqa: SLF001
    phase = eye._sleep_phase                                         # noqa: SLF001
    eye._on_sleep_frame()                                            # noqa: SLF001
    assert eye._sleep_phase != phase, "一帧一帧往前走"                  # noqa: SLF001
    eye._blink_now()                                                 # noqa: SLF001
    assert not ps.blinking(eye), "睡着不眨眼"
    cursor[0] = QPoint(301, 300)                # 有人动鼠标：醒
    eye._tick()                                                      # noqa: SLF001
    assert ps.expression(eye) == ""
    assert not eye._sleep_timer.isActive() and eye._sleep_phase == 0.0   # noqa: SLF001
    assert ps.blinking(eye) and eye._blink_again, "睡着被叫醒：连眨两下"   # noqa: SLF001


def test_asleep_can_come_straight_from_awake_and_can_be_switched_off(monkeypatch, make_eye) -> None:
    eye = make_eye()
    clock = [1000.0]
    eye._now = lambda: clock[0]                                      # noqa: SLF001
    monkeypatch.setattr(eye_mod, "_cursor_pos", lambda: QPoint(5, 5))
    real = eye_mod.eye_setting
    settings = {"sleep_after_s": 0, "asleep_after_s": 5}
    monkeypatch.setattr(eye_mod, "eye_setting", lambda key: settings.get(key, real(key)))
    eye.show()
    eye._tick()                                                      # noqa: SLF001
    clock[0] += 6.0
    eye._tick()                                                      # noqa: SLF001
    assert ps.expression(eye) == "asleep", "不犯困也能直接睡着"
    eye.set_state("thinking")
    assert ps.expression(eye) == "" and not eye._sleep_timer.isActive(), "新的一轮活：醒"   # noqa: SLF001
    eye.set_state("idle")
    settings["asleep_after_s"] = 0
    clock[0] += 100000.0
    eye._tick()                                                      # noqa: SLF001
    assert ps.expression(eye) == "", "写 0 就从不睡着"


def test_hiding_or_disposing_stops_the_breathing(make_eye) -> None:
    eye = make_eye()
    eye.show()
    eye._set_expression("asleep", "sleep", 0)                        # noqa: SLF001
    assert eye._sleep_timer.isActive()                               # noqa: SLF001
    eye.hide()
    assert not eye._sleep_timer.isActive()                           # noqa: SLF001
    eye.show()
    assert eye._sleep_timer.isActive(), "再露面接着呼吸"              # noqa: SLF001
    eye.dispose()
    assert not eye._sleep_timer.isActive()                           # noqa: SLF001
    assert eye_mod._coerce("asleep_after_s", -1) == 0                 # noqa: SLF001
    assert EYE_DEFAULTS["asleep_after_s"] == 600
