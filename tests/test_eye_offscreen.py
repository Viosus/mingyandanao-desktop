"""眼睛助手（离屏）。用户反馈第 3 条「互动感太弱，也不能调位置」、第 5 条「起指引作用」。

锁四条：
- **能拖动且位置记得住**（v0.1 放在布局里，move() 会被复位）；
- **窗口缩小后不许跑到可视区外**，否则再也点不着；
- **首次进入某页冒引导、点「别再提示」之后不再冒**；
- 引导文案在 config 里，不硬编码——现场改文案不该动代码。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from ui.widgets.eye_assistant import EyeAssistant  # noqa: E402

_app = QApplication.instance() or QApplication([])


#: 保住宿主控件的引用——否则 Python 回收了它，子控件（眼睛）就成了野指针，
#: 一碰就 RuntimeError（2026-08-28 被这个坑了两条测试）
_HOSTS: list[QWidget] = []


def _host(w: int = 800, h: int = 600) -> QWidget:
    host = QWidget()
    host.resize(w, h)
    _HOSTS.append(host)
    return host


def _press(widget, pos: QPoint) -> None:
    widget.mousePressEvent(QMouseEvent(
        QMouseEvent.Type.MouseButtonPress, QPointF(pos), QPointF(pos),
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier))


def _move(widget, pos: QPoint) -> None:
    widget.mouseMoveEvent(QMouseEvent(
        QMouseEvent.Type.MouseMove, QPointF(pos), QPointF(pos),
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier))


def _release(widget, pos: QPoint) -> None:
    widget.mouseReleaseEvent(QMouseEvent(
        QMouseEvent.Type.MouseButtonRelease, QPointF(pos), QPointF(pos),
        Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier))


# ---------------------------------------------------------------- 位置

def test_snaps_to_the_nearest_corner():
    """拖到哪儿，松手吸附最近的角。"""
    host = _host()
    eye = EyeAssistant(host)
    eye.set_corner("bl", (16, 16))
    assert eye.corner() == "bl"
    assert eye.x() == 16
    assert eye.y() == host.height() - eye.height() - 16

    # 拖到右上角附近
    _press(eye, QPoint(20, 20))
    _move(eye, QPoint(700, -400))
    _release(eye, QPoint(700, -400))
    assert eye.corner() == "tr"
    assert eye.x() > host.width() / 2
    assert eye.y() < host.height() / 2


def test_a_click_is_not_a_drag():
    """手抖几个像素不算拖动，否则点一下就被当成拖。"""
    host = _host()
    eye = EyeAssistant(host)
    eye.set_corner("bl")
    clicked: list[int] = []
    eye.clicked.connect(lambda: clicked.append(1))

    _press(eye, QPoint(20, 20))
    _move(eye, QPoint(21, 21))         # 抖 1px
    _release(eye, QPoint(21, 21))
    assert clicked == [1]
    assert eye.corner() == "bl"        # 位置没变


def test_stays_inside_when_window_shrinks():
    """**窗口缩小后不许跑到可视区外**，否则再也点不着。"""
    host = _host(1400, 900)
    eye = EyeAssistant(host)
    eye.set_corner("br", (16, 16))
    assert eye.x() + eye.width() <= host.width()

    host.resize(400, 300)
    eye.reposition()
    assert 0 <= eye.x() <= host.width() - eye.width()
    assert 0 <= eye.y() <= host.height() - eye.height()


def test_position_is_saved(monkeypatch):
    """拖完位置要存下来，下次还在那儿。"""
    saved: list[dict] = []
    import bll.config as cfg_mod

    monkeypatch.setattr(cfg_mod, "update_ui_config",
                        lambda **kw: saved.append(kw) or {})

    host = _host()
    eye = EyeAssistant(host)
    eye.set_corner("bl")
    _press(eye, QPoint(20, 20))
    _move(eye, QPoint(700, -400))
    _release(eye, QPoint(700, -400))

    assert saved and "eye" in saved[0]
    assert saved[0]["eye"]["corner"] == "tr"


def test_saving_failure_does_not_break_dragging(monkeypatch):
    """配置存不下（只读盘）也不该让眼睛拖不动。"""
    import bll.config as cfg_mod

    def _boom(**kw):
        raise OSError("盘满了")

    monkeypatch.setattr(cfg_mod, "update_ui_config", _boom)
    host = _host()
    eye = EyeAssistant(host)
    eye.set_corner("bl")
    _press(eye, QPoint(20, 20))
    _move(eye, QPoint(700, -400))
    _release(eye, QPoint(700, -400))
    assert eye.corner() == "tr"          # 拖动照样生效


# ---------------------------------------------------------------- 状态

def test_states_change_color_token():
    eye = EyeAssistant(_host())
    for state in ("idle", "thinking", "speaking", "alert", "busy"):
        eye.set_state(state)
        assert eye.state() == state
    eye.set_state("莫名其妙的状态")
    assert eye.state() == "idle"        # 认不出就回落，不炸


def test_look_at_points_the_pupil():
    host = _host()
    eye = EyeAssistant(host)
    eye.set_corner("bl")
    before = eye._angle          # noqa: SLF001
    eye.set_look(before + 1.5)
    assert eye._angle != before  # noqa: SLF001


# ---------------------------------------------------------------- 气泡

def test_bubble_says_and_hushes():
    host = _host()
    host.show()
    eye = EyeAssistant(host)
    eye.set_corner("bl")
    assert not eye.is_talking()

    eye.say("这页管两件事。", actions=(("知道了", "ok"), ("别再提示", "never")))
    assert eye.is_talking()
    assert eye.state() == "speaking"

    got: list[str] = []
    eye.bubble_action.connect(got.append)
    eye._bubble.acted.emit("never")     # noqa: SLF001
    assert got == ["never"]
    assert not eye.is_talking()
    assert eye.state() == "idle"


def test_bubble_stays_inside_the_window():
    """气泡不许跑到窗口外——跑出去就等于没说。"""
    host = _host(600, 400)
    host.show()
    eye = EyeAssistant(host)
    eye.set_corner("br", (8, 8))
    eye.say("一段挺长的引导文案，长到足以把气泡撑开好几行，看看它会不会跑出窗口。")

    bubble = eye._bubble            # noqa: SLF001
    assert bubble.x() >= 0
    assert bubble.y() >= 0
    assert bubble.x() + bubble.width() <= host.width() + 1
    assert bubble.y() + bubble.height() <= host.height() + 1


def test_empty_text_says_nothing():
    eye = EyeAssistant(_host())
    eye.say("   ")
    assert not eye.is_talking()


# ---------------------------------------------------------------- 引导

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


def test_shell_guides_on_first_visit_then_remembers(monkeypatch, tmp_path):
    """首次进入某页冒引导；点「别再提示」之后记进配置，不再冒。"""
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
    win._maybe_guide("dict")            # noqa: SLF001
    assert win._eye.is_talking()        # noqa: SLF001

    # 走气泡自己的按钮路径（它会先收气泡再发信号），而不是直接调回调
    win._eye._bubble.acted.emit("never")   # noqa: SLF001
    assert "dict" in store["eye"]["seen"]
    assert not win._eye.is_talking()       # noqa: SLF001 - 气泡收了

    win._maybe_guide("dict")            # noqa: SLF001
    assert not win._eye.is_talking()    # noqa: SLF001 - 记住了，不再啰嗦


def test_no_tip_no_bubble(monkeypatch):
    """没写引导文案的页面不冒空气泡。"""
    import bll.config as cfg_mod

    monkeypatch.setattr(cfg_mod, "load_ui_config",
                        lambda: {"eye": {"enabled": True, "seen": []}})
    # 文案 2026-09-24 起从模板读：把模板打成「这一页没文案」，别靠模板里恰好没写 orders
    monkeypatch.setattr(cfg_mod, "load_ui_template", lambda: {"eye": {"tips": {}}})
    from activity.main_window import MainWindow

    win = MainWindow()
    win._maybe_guide("orders")          # noqa: SLF001
    assert not win._eye.is_talking()    # noqa: SLF001


def test_eye_can_be_turned_off(monkeypatch):
    import bll.config as cfg_mod

    monkeypatch.setattr(cfg_mod, "load_ui_config", lambda: {"eye": {"enabled": False}})
    from activity.main_window import MainWindow

    win = MainWindow()
    assert win._eye.isHidden()          # noqa: SLF001
    win._maybe_guide("dict")            # noqa: SLF001
    assert not win._eye.is_talking()    # noqa: SLF001


def test_clicking_the_eye_offers_four_things_to_do(monkeypatch):
    """点眼睛 = 头上冒四个泡（2026-09-23 用户改的口径）。

    在此之前这一下是「展开对话栏」，而 v0.2 起对话栏常驻展开，于是那一下多半什么都没变。
    现在它是四样功能的入口；点「对话」那个泡才开对话（小浮层）。
    完整的行为锁在 `tests/test_eye_dock_offscreen.py`，这里只钉住「点它有东西出来」。
    """
    from activity.main_window import MainWindow

    win = MainWindow()
    # 这一份用例不 show 窗口，所以判 isHidden 不判 isVisible（后者在隐藏窗口下恒为假）
    assert win._bubbles.isHidden()                 # noqa: SLF001
    win._eye.clicked.emit()                        # noqa: SLF001
    assert not win._bubbles.isHidden()             # noqa: SLF001
    assert [b.text() for b in win._bubbles.buttons()] == [   # noqa: SLF001
        "对话", "格式", "核对", "工作台"]
