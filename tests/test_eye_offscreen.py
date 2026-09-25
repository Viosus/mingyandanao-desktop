"""眼睛助手（离屏）。用户反馈第 3 条「互动感太弱，也不能调位置」、第 5 条「起指引作用」；
2026-09-25（P7）起它浮在桌面最上层（没有父控件的顶层窗），位置按屏幕的可用区量。

锁这几条：
- **能拖动且位置记得住**（记的是「角 + 到那个角的真实距离 + 哪块屏」）；
- **屏幕变小 / 拔掉之后不许跑到可视区外**，否则再也点不着；拔掉的那块屏名字留着，插回来回到那块上；
- **单击发 clicked、双击发 double_clicked**，双击后面那一次松手不许再算一次单击；
- **出错的红圈不许被紧跟着的「闲着」当场冲掉**（原先一次都没被人看见过）；
- 追鼠标的计时器藏起来就停、鼠标不动就退到慢档；
- **首次进入某页冒引导、点「别再提示」之后不再冒**；引导文案在 config 里，不硬编码。

用例不再借一个宿主控件当爹（`_HOSTS` 那一套删了）：眼睛自己就是窗，「屏幕」由一个可以改的假名单给
（`_fake`），多屏、负坐标、拔屏都在这儿测，不用真开几块屏。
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

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QRect, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ui.widgets import eye_assistant as eye_mod  # noqa: E402
from ui.widgets.eye_assistant import EYE_DEFAULTS, EyeAssistant, eye_setting  # noqa: E402

_app = QApplication.instance() or QApplication([])

A = QRect(0, 0, 1600, 900)


def _fake(*screens):
    """一份可以改的屏幕名单（名字, 可用区）。返回 (名单, provider)——改名单就等于插拔屏。"""
    state = [(name, QRect(rect)) for name, rect in screens]
    return state, (lambda: list(state))


@pytest.fixture
def make_eye():
    """建眼睛的工厂。**每只都收干净**：它是顶层窗，漏一只就露在后面几千个用例的桌面上。"""
    made: list[EyeAssistant] = []

    def _make(*screens, name: str = "A") -> EyeAssistant:
        state, provider = _fake(*(screens or (("A", A),)))
        eye = EyeAssistant(screens_provider=provider)
        eye._fake_screens = state                     # noqa: SLF001 - 用例改它来插拔屏
        eye.set_screen_name(name)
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


def _mouse(kind, pos: QPoint, button=Qt.MouseButton.LeftButton,
           buttons=Qt.MouseButton.LeftButton) -> QMouseEvent:
    return QMouseEvent(kind, QPointF(pos), QPointF(pos), button, buttons,
                       Qt.KeyboardModifier.NoModifier)


def _press(widget, pos: QPoint) -> None:
    widget.mousePressEvent(_mouse(QMouseEvent.Type.MouseButtonPress, pos))


def _move(widget, pos: QPoint) -> None:
    widget.mouseMoveEvent(_mouse(QMouseEvent.Type.MouseMove, pos, Qt.MouseButton.NoButton))


def _release(widget, pos: QPoint) -> None:
    widget.mouseReleaseEvent(_mouse(QMouseEvent.Type.MouseButtonRelease, pos,
                                    buttons=Qt.MouseButton.NoButton))


def _dblclick(widget, pos: QPoint) -> None:
    widget.mouseDoubleClickEvent(_mouse(QMouseEvent.Type.MouseButtonDblClick, pos))


def _drag(eye, dx: int, dy: int) -> None:
    _press(eye, QPoint(20, 20))
    _move(eye, QPoint(20 + dx, 20 + dy))
    _release(eye, QPoint(20 + dx, 20 + dy))


def _inside(area: QRect, rect: QRect) -> bool:
    return (rect.x() >= area.x() and rect.y() >= area.y()
            and rect.x() + rect.width() <= area.x() + area.width()
            and rect.y() + rect.height() <= area.y() + area.height())


# ---------------------------------------------------------------- 窗口本身

def test_eye_is_a_parentless_tool_window(make_eye):
    """D1：没有父控件的工具窗、无边框、置顶、不抢焦点、半透明、关窗不算「最后一扇窗」。"""
    eye = make_eye()
    assert eye.parentWidget() is None
    assert eye.isWindow()
    assert eye.windowType() == Qt.WindowType.Tool
    flags = eye.windowFlags()
    for flag in (Qt.WindowType.FramelessWindowHint, Qt.WindowType.WindowStaysOnTopHint,
                 Qt.WindowType.WindowDoesNotAcceptFocus):
        assert bool(flags & flag), flag
    assert eye.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert eye.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert not eye.testAttribute(Qt.WidgetAttribute.WA_QuitOnClose)


def test_closing_the_eye_is_never_refused(make_eye):
    """Qt 退出程序（quit、Windows 注销 / 关机）是挨个去关每一扇露着的窗，**只要有一扇不肯关，
    整个退出就作废**——设计稿里「不是 dispose 就不理 close」那条让 `main.py --shots` 拍完照当场
    卡死（2026-09-25 实跑逮到）。所以关它的请求一律答应；走的是 Qt 退出时用的那一条（窗口句柄的 close）。"""
    eye = make_eye()
    eye.show()
    eye.say("一句话。")
    assert eye.windowHandle().close() is True, "眼睛不肯关，程序就退不出去"
    assert eye.isHidden()
    assert not eye.is_talking()
    assert not eye._timer.isActive()                         # noqa: SLF001


# ---------------------------------------------------------------- 位置

def test_snaps_to_the_nearest_corner(make_eye):
    """拖到哪儿，松手锚到那块屏上最近的角。"""
    eye = make_eye()
    eye.set_corner("bl", (16, 16))
    assert eye.corner() == "bl"
    assert eye.x() == A.x() + 16
    assert eye.y() == A.y() + A.height() - eye.height() - 16

    _drag(eye, 1200, -500)                  # 拖到右上那一片
    assert eye.corner() == "tr"
    assert eye.x() + eye.width() / 2 > A.width() / 2
    assert eye.y() + eye.height() / 2 < A.height() / 2


def test_a_click_is_not_a_drag(make_eye):
    """手抖几个像素不算拖动，否则点一下就被当成拖。"""
    eye = make_eye()
    eye.set_corner("bl", (16, 16))
    clicked: list[int] = []
    doubled: list[int] = []
    eye.clicked.connect(lambda: clicked.append(1))
    eye.double_clicked.connect(lambda: doubled.append(1))

    _press(eye, QPoint(20, 20))
    _move(eye, QPoint(21, 21))         # 抖 1px
    _release(eye, QPoint(21, 21))
    assert clicked == [1]
    assert doubled == []
    assert eye.corner() == "bl"        # 位置没变
    assert eye.margin() == (16, 16)


def test_double_click_emits_once_and_swallows_the_trailing_release(make_eye):
    """真鼠标双击的事件序列是 按下、松开、双击、松开（两个绑定实测一样）。

    第一下松开照常发 clicked（冒泡）；双击发 double_clicked；**后面那一次松开没有对应的按下，
    不许再算一次单击**——不然双击眼睛会先开对话、紧跟着又冒一列泡。
    """
    eye = make_eye()
    clicked: list[int] = []
    doubled: list[int] = []
    eye.clicked.connect(lambda: clicked.append(1))
    eye.double_clicked.connect(lambda: doubled.append(1))
    p = QPoint(30, 30)
    _press(eye, p)
    _release(eye, p)
    _dblclick(eye, p)
    _release(eye, p)
    assert clicked == [1]
    assert doubled == [1]


def test_stays_inside_when_the_screen_shrinks(make_eye):
    """**屏幕变小之后不许跑到可视区外**，否则再也点不着。"""
    eye = make_eye(("A", QRect(0, 0, 1400, 900)))
    eye.set_corner("br", (16, 16))
    assert _inside(eye.area(), eye.geometry())

    eye._fake_screens[:] = [("A", QRect(0, 0, 400, 300))]     # noqa: SLF001
    eye.reposition()
    assert _inside(QRect(0, 0, 400, 300), eye.geometry())


def test_anchor_and_margin_survive_a_screen_that_grows(make_eye):
    """屏幕变大后仍锚在同一个角上、相对距离不变——这就是记角 + 记距离的意义
    （原先 test_eye_free_position 里「窗口变大」那一条，改按屏幕量之后挪到这儿）。"""
    eye = make_eye(("A", QRect(0, 0, 1200, 800)))
    eye.set_corner("bl", (300, 150))
    eye._fake_screens[:] = [("A", QRect(0, 0, 1920, 1080))]   # noqa: SLF001
    eye.reposition()
    assert eye.corner() == "bl" and eye.margin() == (300, 150)
    assert eye.x() == 300
    assert 1080 - eye.y() - eye.height() == 150


def test_position_is_saved(monkeypatch, make_eye):
    """拖完位置要存下来（角、距离、哪块屏），下次还在那儿。"""
    saved: list[dict] = []
    import bll.config as cfg_mod

    monkeypatch.setattr(cfg_mod, "update_ui_config",
                        lambda **kw: saved.append(kw) or {})

    eye = make_eye()
    eye.set_corner("bl")
    _drag(eye, 1200, -500)

    assert saved and "eye" in saved[-1]
    assert saved[-1]["eye"]["corner"] == "tr"
    assert saved[-1]["eye"]["screen"] == "A"
    assert saved[-1]["eye"]["offset"] == list(eye.margin())


def test_saving_failure_does_not_break_dragging(monkeypatch, make_eye):
    """配置存不下（只读盘）也不该让眼睛拖不动。"""
    import bll.config as cfg_mod

    def _boom(**kw):
        raise OSError("盘满了")

    monkeypatch.setattr(cfg_mod, "update_ui_config", _boom)
    eye = make_eye()
    eye.set_corner("bl")
    _drag(eye, 1200, -500)
    assert eye.corner() == "tr"          # 拖动照样生效


def test_drop_near_the_edge_snaps_to_a_tab(make_eye):
    """松手时离屏幕边不到 `eye.edge_snap` 像素：吸成贴边，画成得到那种半胶囊的边签。"""
    eye = make_eye()
    snap = EYE_DEFAULTS["edge_snap"]
    x = A.x() + A.width() - eye.width() - (snap - 4)          # 离右边还差几像素
    eye.drop_at(QPoint(x, 400))
    assert eye.corner() in ("br", "tr")
    assert eye.margin()[0] == 0, "离边这么近该吸上去"
    assert eye.edge() == "right"
    assert eye.x() + eye.width() == A.x() + A.width(), "边签要贴着屏幕边"

    eye.drop_at(QPoint(A.x() + 200, 400))                   # 离边远：圆盘
    assert eye.edge() == ""


def test_the_default_position_is_a_tab_on_the_right_edge(make_eye):
    """缺省：右下角、贴着屏幕右边（横向 0）、离可用区底边 200。"""
    eye = make_eye()
    offset = EYE_DEFAULTS["offset"]
    eye.set_corner(EYE_DEFAULTS["corner"], (offset[0], offset[1]))
    assert eye.edge() == "right"
    assert eye.x() + eye.width() == A.x() + A.width()
    assert A.y() + A.height() - eye.y() - eye.height() == 200


def test_drag_to_another_screen_records_it(make_eye):
    """两块屏并排：拖到右边那块上松手，记下的是那块屏；锚点与距离按那块屏的可用区量。"""
    b = QRect(1600, 0, 1920, 1080)
    eye = make_eye(("A", A), ("B", b))
    eye.drop_at(QPoint(2000, 300))
    assert eye.screen_name() == "B"
    assert _inside(b, eye.geometry())
    assert eye.geometry().topLeft() == QPoint(2000, 300)

    # 副屏在主屏左边：坐标是负的，照样认得出、照样停得住
    c = QRect(-1920, 0, 1920, 1080)
    eye._fake_screens.append(("C", c))                       # noqa: SLF001
    eye.drop_at(QPoint(-1000, 500))
    assert eye.screen_name() == "C"
    assert eye.geometry().topLeft() == QPoint(-1000, 500)
    assert _inside(c, eye.geometry())


def test_removed_screen_falls_back_to_primary_and_keeps_the_saved_name(make_eye):
    """那块屏拔了：眼睛落在还在的屏上（绝不停在一块不存在的屏上点不着），名字留着；插回来回原处。"""
    b = QRect(1600, 0, 1920, 1080)
    eye = make_eye(("A", A), ("B", b), name="B")
    eye.set_corner("br", (40, 200))
    assert _inside(b, eye.geometry())

    eye._fake_screens[:] = [("A", A)]                        # noqa: SLF001 - 拔掉 B
    eye.reposition()
    assert _inside(A, eye.geometry())
    assert eye.screen_name() == "B", "拔屏不许把存下来的名字冲掉"

    eye._fake_screens.append(("B", b))                       # noqa: SLF001 - 插回来
    eye.reposition()
    assert _inside(b, eye.geometry())


# ---------------------------------------------------------------- 状态

def test_states_change_and_unknown_ones_fall_back(make_eye):
    eye = make_eye()
    for state in ("idle", "thinking", "speaking", "alert", "busy"):
        eye.set_state(state)
        assert eye.state() == state
    eye.set_state("莫名其妙的状态")
    assert eye.state() == "idle"        # 认不出就回落，不炸


def test_alert_is_not_wiped_by_the_idle_that_follows(make_eye):
    """对话页出错先报 alert、紧跟着这一轮收尾又报 idle——原先 idle 当场把红圈冲掉，
    一次都没被人看见过。现在 alert 之后的 idle 要等 `eye.alert_hold_ms`；新的事照常当场生效。"""
    eye = make_eye()
    eye.set_state("alert")
    eye.set_state("idle")
    assert eye.state() == "alert", "红圈被紧跟着的「闲着」冲掉了"
    assert eye._alert_timer.isActive()                       # noqa: SLF001
    eye._alert_timer.timeout.emit()                          # noqa: SLF001 - 等够了
    assert eye.state() == "idle"

    eye.set_state("alert")
    eye.set_state("thinking")                   # 新的一轮开始了：当场换
    assert eye.state() == "thinking"
    assert not eye._alert_timer.isActive()                   # noqa: SLF001


def test_look_at_points_the_pupil(make_eye):
    eye = make_eye()
    before = eye._angle          # noqa: SLF001
    eye.set_look(before + 1.5)
    assert eye._angle != before  # noqa: SLF001


def test_tracker_stops_when_hidden_and_backs_off_when_the_cursor_rests(monkeypatch, make_eye):
    """追鼠标：鼠标 2 秒内动过 60ms 一拍，歇着就退到 400ms；在想的时候（外圈要转）照样快；
    藏起来就停——常驻的 60ms 计时器会让整个进程永远闲不下来。"""
    eye = make_eye()
    clock = [1000.0]
    cursor = [QPoint(5, 5)]
    eye._now = lambda: clock[0]                              # noqa: SLF001
    monkeypatch.setattr(eye_mod, "_cursor_pos", lambda: cursor[0])
    eye.show()
    assert eye._timer.isActive()                             # noqa: SLF001

    cursor[0] = QPoint(300, 300)                # 鼠标动了
    eye._tick()                                              # noqa: SLF001
    assert eye._timer.interval() == eye._TRACK_MS            # noqa: SLF001

    clock[0] += 3.0                             # 歇了 3 秒
    eye._tick()                                              # noqa: SLF001
    assert eye._timer.interval() == eye._IDLE_MS             # noqa: SLF001

    eye.set_state("thinking")                   # 外圈要转：快档
    assert eye._timer.interval() == eye._TRACK_MS            # noqa: SLF001
    spin = eye._spin                                         # noqa: SLF001
    eye._tick()                                              # noqa: SLF001
    assert eye._spin != spin, "在想的时候外圈没转"             # noqa: SLF001
    eye.set_state("idle")
    eye._tick()                                              # noqa: SLF001
    assert eye._timer.interval() == eye._IDLE_MS             # noqa: SLF001

    eye.hide()
    assert not eye._timer.isActive(), "藏起来了计时器还在跑"   # noqa: SLF001
    eye.show()
    assert eye._timer.isActive()                             # noqa: SLF001


# ---------------------------------------------------------------- 画出来的样子

def test_the_eye_body_is_the_eye_blue(make_eye):
    """底盘是眼睛那一族蓝（2026-09-25 用户「把小眼睛换回本来的蓝配色」）。取圆盘上缘里一点。"""
    from bll.widgets.theme import tokens

    eye = make_eye()
    eye.set_corner("br", (40, 200))                          # 离边远：圆盘
    assert eye.edge() == ""
    img = eye.grab().toImage()
    pad, disc = eye._PAD, eye._DISC                          # noqa: SLF001
    from bll.widgets.theme import T

    got = QColor(img.pixel(T.px(pad + disc // 2), T.px(pad + 4)))
    want = QColor(tokens()["eye.body"])
    assert max(abs(got.red() - want.red()), abs(got.green() - want.green()),
               abs(got.blue() - want.blue())) <= 24, (got.name(), want.name())


def test_without_desktop_composition_the_eye_is_a_masked_disc(monkeypatch, make_eye):
    """Win7 经典主题 / 关了 Aero：半透明窗口的透明像素会变黑——退回圆形遮罩、按圆盘画，
    贴边的位置也不画半胶囊（遮罩是圆的）。"""
    from ui.widgets import eye_paint

    monkeypatch.setattr(eye_paint, "composition_enabled", lambda: False)
    eye = make_eye()
    eye.set_corner("br", (0, 200))
    eye.show()
    assert not eye.mask().isEmpty(), "没开合成却没有遮罩：四角会是黑的"
    assert eye.edge() == ""

    monkeypatch.setattr(eye_paint, "composition_enabled", lambda: True)
    eye._sync_composition()                                  # noqa: SLF001
    assert eye.mask().isEmpty()
    assert eye.edge() == "right"


# ---------------------------------------------------------------- 气泡

def test_bubble_says_and_hushes(make_eye):
    eye = make_eye()
    eye.set_corner("bl")
    eye.show()
    assert not eye.is_talking()

    eye.say("这页管两件事。", actions=(("知道了", "ok"), ("别再提示", "never")))
    assert eye.is_talking()
    assert eye.state() == "speaking"
    assert eye.bubble().isWindow() and eye.bubble().parentWidget() is eye

    got: list[str] = []
    eye.bubble_action.connect(got.append)
    eye.bubble().acted.emit("never")
    assert got == ["never"]
    assert not eye.is_talking()
    assert eye.state() == "idle"


def test_hush_hides_the_bubble_window_at_once(make_eye):
    """收起就是当场藏起来——不能等 deleteLater（没有事件循环的时候一直露着）。"""
    eye = make_eye()
    eye.show()
    eye.say("一句话。")
    bubble = eye.bubble()
    assert not bubble.isHidden()
    eye.hush()
    assert bubble.isHidden()
    assert eye.bubble() is None


def test_bubble_waits_for_the_eye_to_show_up(make_eye):
    """眼睛还没露面时（主窗口还没显示过）说的话先等着，眼睛一出来它跟着出来。"""
    eye = make_eye()
    eye.say("先等等。")
    assert eye.is_talking() and eye.bubble().isHidden()
    eye.show()
    assert not eye.bubble().isHidden()


def test_bubble_stays_inside_the_screen_area(make_eye):
    """气泡不许跑到屏幕外——跑出去就等于没说。"""
    area = QRect(0, 0, 600, 400)
    eye = make_eye(("A", area))
    eye.set_corner("br", (8, 8))
    eye.show()
    eye.say("一段挺长的引导文案，长到足以把气泡撑开好几行，看看它会不会跑出屏幕。")

    bubble = eye.bubble()
    assert bubble.isWindow()
    assert _inside(area, bubble.geometry()), (bubble.geometry(), area)


def test_bubble_auto_hides(make_eye):
    eye = make_eye()
    eye.show()
    eye.say("主窗口最小化时的一句说明。", auto_hide_ms=3000)
    assert eye._hush_timer.isActive()                        # noqa: SLF001
    eye._hush_timer.timeout.emit()                           # noqa: SLF001
    assert not eye.is_talking()


def test_empty_text_says_nothing(make_eye):
    eye = make_eye()
    eye.say("   ")
    assert not eye.is_talking()


# ---------------------------------------------------------------- 右键菜单

def test_the_menu_offers_show_main_window_and_is_plain_text(make_eye):
    """右键菜单真 exec 一遍（同自检：定时器关掉它），第一条是「显示主窗口」——主窗口最小化了，
    桌面上唯一还看得见的就是这只眼睛。字守纯文字铁律。"""
    from tests.test_plain_text_ui import _MARKDOWN_MARKERS, _pictograph_in

    eye = make_eye()
    eye.show()

    def close_popup() -> None:
        w = QApplication.activePopupWidget()
        if w is not None:
            w.close()

    for ms in (120, 350, 800):
        QTimer.singleShot(ms, close_popup)
    menu = eye.show_menu()
    texts = [a.text() for a in menu.actions() if not a.isSeparator()]
    assert texts == ["显示主窗口", "打开小对话框", "回到左下角", "回到右下角",
                     "重新显示各页引导", "不显示眼睛助手"]
    for text in texts + [eye.toolTip()]:
        assert not _pictograph_in(text), text
        for marker in _MARKDOWN_MARKERS:
            assert marker not in text


def test_snapping_back_uses_the_default_distance(make_eye):
    eye = make_eye()
    eye.drop_at(QPoint(600, 300))
    eye._snap_to("br")                                       # noqa: SLF001
    offset = EYE_DEFAULTS["offset"]
    assert eye.corner() == "br" and eye.margin() == (offset[0], offset[1])


# ---------------------------------------------------------------- 配置

def test_eye_setting_reads_fresh_and_survives_bad_values(monkeypatch):
    """现读、按缺省的类型收、夹进上下限；写歪了给缺省，绝不抛。"""
    import bll.config as cfg_mod

    store = {"eye": {"edge_snap": 500, "bubble_leave_ms": "abc", "alert_hold_ms": 0,
                     "corner": "中间", "offset": [-5, "30"], "enabled": 0, "screen": None}}
    monkeypatch.setattr(cfg_mod, "load_ui_config", lambda: store)
    assert eye_setting("edge_snap") == 64
    assert eye_setting("bubble_leave_ms") == EYE_DEFAULTS["bubble_leave_ms"]
    assert eye_setting("alert_hold_ms") == 0, "0 = 红圈不留，是合法的"
    assert eye_setting("corner") == EYE_DEFAULTS["corner"]
    assert eye_setting("offset") == [0, 30]
    assert eye_setting("enabled") is False
    assert eye_setting("screen") == ""
    store["eye"]["edge_snap"] = 5
    assert eye_setting("edge_snap") == 5, "每次现读，改完即生效"

    def _boom():
        raise OSError("读不出来")

    monkeypatch.setattr(cfg_mod, "load_ui_config", _boom)
    assert eye_setting("offset") == EYE_DEFAULTS["offset"]


# ---------------------------------------------------------------- 引导（壳层）

def test_guidance_text_lives_in_config_not_code():
    """引导文案在 config/ui.example.yaml 里——现场改文案不该动代码。

    2026-09-24 起文案一律从模板读（`load_ui_template`），不从用户 ui.yaml 读——
    用户那份是当初抄下来的旧文案。"""
    from bll.config import load_ui_template

    tips = ((load_ui_template() or {}).get("eye") or {}).get("tips") or {}
    assert tips, "config 里应当有 eye.tips"
    for key in ("dict", "pricing", "format"):
        assert key in tips, key
        assert len(str(tips[key]).strip()) > 20
    assert "dwg" not in tips, "图纸页 2026-09-05 已裁掉，引导文案不该还留着"

    # 文案里不许写「点右上角那个按钮」这类会过期的指路
    from tests.test_plain_text_ui import _pictograph_in

    for text in tips.values():
        assert not _pictograph_in(str(text))


def test_shell_guides_on_first_visit_then_remembers(monkeypatch, windows):
    """首次进入某页冒引导；点「别再提示」之后记进配置，不再冒。
    主窗口没显示过也照冒（眼睛还没露面，气泡等着它）。"""
    import bll.config as cfg_mod

    store: dict = {"eye": {"enabled": True, "corner": "bl", "offset": [16, 16],
                           "seen": [], "tips": {"dict": "词典页管两件事。"}}}
    monkeypatch.setattr(cfg_mod, "load_ui_config", lambda: store)

    def _update(**kw):
        for k, v in kw.items():
            if isinstance(v, dict) and isinstance(store.get(k), dict):
                store[k].update(v)
            else:
                store[k] = v
        return store

    monkeypatch.setattr(cfg_mod, "update_ui_config", _update)

    from activity.main_window import MainWindow

    win = MainWindow()
    windows.append(win)
    win._maybe_guide("dict")            # noqa: SLF001
    assert win._eye.is_talking()        # noqa: SLF001

    # 走气泡自己的按钮路径（它会先收气泡再发信号），而不是直接调回调
    win._eye.bubble().acted.emit("never")   # noqa: SLF001
    assert "dict" in store["eye"]["seen"]
    assert not win._eye.is_talking()       # noqa: SLF001 - 气泡收了

    win._maybe_guide("dict")            # noqa: SLF001
    assert not win._eye.is_talking()    # noqa: SLF001 - 记住了，不再啰嗦


def test_no_tip_no_bubble(monkeypatch, windows):
    """没写引导文案的页面不冒空气泡。"""
    import bll.config as cfg_mod

    monkeypatch.setattr(cfg_mod, "load_ui_config",
                        lambda: {"eye": {"enabled": True, "seen": []}})
    # 文案 2026-09-24 起从模板读：把模板打成「这一页没文案」，别靠模板里恰好没写 orders
    monkeypatch.setattr(cfg_mod, "load_ui_template", lambda: {"eye": {"tips": {}}})
    from activity.main_window import MainWindow

    win = MainWindow()
    windows.append(win)
    win._maybe_guide("orders")          # noqa: SLF001
    assert not win._eye.is_talking()    # noqa: SLF001


def test_eye_can_be_turned_off(monkeypatch, windows):
    import bll.config as cfg_mod

    monkeypatch.setattr(cfg_mod, "load_ui_config", lambda: {"eye": {"enabled": False}})
    from activity.main_window import MainWindow

    win = MainWindow()
    windows.append(win)
    win.show()
    _app.processEvents()
    assert win._eye.isHidden()          # noqa: SLF001
    win._maybe_guide("dict")            # noqa: SLF001
    assert not win._eye.is_talking()    # noqa: SLF001


def test_clicking_the_eye_offers_four_things_to_do(windows):
    """点眼睛 = 头上冒四个泡（2026-09-23 用户改的口径；泡上的字 2026-09-24 随页面改名）。

    完整的行为锁在 `tests/test_eye_dock_offscreen.py` 与 `test_eye_desktop_offscreen.py`，
    这里只钉住「点它有东西出来」。
    """
    from activity.main_window import MainWindow

    win = MainWindow()
    windows.append(win)
    win.show()
    _app.processEvents()
    assert win._bubbles.isHidden()                 # noqa: SLF001
    win._eye.clicked.emit()                        # noqa: SLF001
    assert not win._bubbles.isHidden()             # noqa: SLF001
    assert [b.text() for b in win._bubbles.buttons()] == [   # noqa: SLF001
        "明言AI", "整理", "核对", "工作台"]
