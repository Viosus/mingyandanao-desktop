"""眼睛不说话（离屏，2026-09-25）。

用户原话：「眼睛气泡不要切到一个页面就自己开始说话，最好一句话都不说，只当一个桌面助手的作用。」
由此删掉的：切页的引导气泡（`maybe_guide` / `eye.tips` / `eye.seen`）、`EyeAssistant.say / hush / EyeBubble`、
主窗口最小化时在眼睛旁边说一句结果（`notice_ms`）、右键菜单的「重新显示各页引导」。这里钉住：

- 人切页，眼睛名下不冒任何气泡；`EyeAssistant` 身上连 `say` 都没有（别人想让它说话，当场 AttributeError，
  而不是悄悄又长回来）；
- 壳层要交代的话一律进主窗口的状态条（`_tell`）；主窗口最小化着又出了问题，眼睛只亮红圈、把那句话挂在
  自己的悬停说明里（`set_note`），回到闲着或人点它就摘掉；
- 右键菜单里没有「引导」；
- 模板的 `eye` 段里没有 `tips / seen / notice_ms`，代码缺省与它逐格相等（那条在 test_eye_free_position 里）。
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

from PySide6.QtCore import QCoreApplication, QEvent, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _settle(n: int = 3) -> None:
    for _ in range(n):
        _app.processEvents()


@pytest.fixture
def win():
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _settle()
    yield w
    try:
        if w.isMinimized():
            w.showNormal()
        w.close()
    except RuntimeError:
        pass
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _eye_windows(eye) -> list:
    """眼睛名下此刻露着的顶层窗（四个泡、小窗、以及任何又长回来的气泡）。"""
    return [w for w in eye.findChildren(QWidget) if w.isWindow() and not w.isHidden()]


# ---------------------------------------------------------------- 切页不说话

def test_navigating_creates_no_bubble_and_the_eye_cannot_say(win):
    eye = win._eye                                                     # noqa: SLF001
    assert not hasattr(eye, "say"), "眼睛不说话：say 不该再长回来"
    assert not hasattr(eye, "bubble")
    assert not hasattr(win, "_maybe_guide"), "切页冒引导那条路整个删了"
    before = _eye_windows(eye)
    for key in ("kb", "format", "check", "home"):
        win._on_nav(key)                                               # noqa: SLF001
        _settle()
        assert _eye_windows(eye) == before, f"切到 {key} 眼睛名下多出了窗"
        assert eye.state() == "idle"


def test_the_bubble_class_is_gone():
    import ui.widgets.eye_assistant as mod

    assert not hasattr(mod, "EyeBubble")
    for name in ("say", "hush", "is_talking", "bubble", "bubble_action"):
        assert not hasattr(mod.EyeAssistant, name), name


# ---------------------------------------------------------------- 有话进状态条；最小化时眼睛只亮红圈

def test_tell_writes_the_footer_and_only_alerts_when_minimized(win):
    ctl = win._eye_ctl                                                 # noqa: SLF001
    eye = win._eye                                                     # noqa: SLF001
    said: list[str] = []
    win.show_status = said.append

    ctl._tell("小窗口里的东西已经放回这一页。")                            # noqa: SLF001
    assert said == ["小窗口里的东西已经放回这一页。"]
    assert eye.state() == "idle" and eye.note() == ""

    ctl._tell("这一页正开在单独的窗口里，两边摆不了。", problem=True)       # noqa: SLF001
    assert said[-1] == "这一页正开在单独的窗口里，两边摆不了。"
    assert eye.state() == "idle", "主窗口在桌面上：状态条看得见，眼睛不用亮红圈"
    assert eye.note() == ""

    win.showMinimized()
    _settle()
    assert win.isMinimized()
    ctl._tell("小窗口开不出来。", problem=True)                          # noqa: SLF001
    assert said[-1] == "小窗口开不出来。", "最小化着也照写状态条，恢复窗口就看得见"
    assert eye.state() == "alert"
    assert eye.note() == "小窗口开不出来。"
    assert eye.toolTip().endswith("\n小窗口开不出来。")
    # 底稿那一行就是它的名字（2026-09-28 铁律 12：原先「单击选功能…双击打开…拖我换位置」是用法说明）
    assert eye.toolTip().split("\n", 1)[0] == eye.accessibleName() == "明言AI", "底稿那一行还在"
    assert _eye_windows(eye) == [], "眼睛名下一扇窗都没冒"


def test_the_note_clears_when_idle_returns_or_the_eye_is_clicked(win):
    eye = win._eye                                                     # noqa: SLF001
    base = eye.toolTip()
    assert base == eye.accessibleName() == "明言AI", "闲着时悬停只是名字（铁律 12）"
    eye.set_state("alert")
    eye.set_note("有一件事没成。")
    assert eye.toolTip() == base + "\n有一件事没成。"

    # 紧跟着的「闲着」被 alert_hold_ms 挡一阵，挡的期间那句话还挂着；等过了才摘
    eye.set_state("idle")
    assert eye.state() == "alert" and eye.note() == "有一件事没成。"
    eye._alert_timer.stop()                                            # noqa: SLF001
    eye._on_alert_hold_over()                                          # noqa: SLF001
    assert eye.state() == "idle"
    assert eye.note() == "" and eye.toolTip() == base

    eye.set_state("alert")
    eye.set_note("又一件。")
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    pos = QPoint(20, 20)
    eye.mousePressEvent(QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(pos), QPointF(pos),
                                    Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                    Qt.KeyboardModifier.NoModifier))
    eye.mouseReleaseEvent(QMouseEvent(QMouseEvent.Type.MouseButtonRelease, QPointF(pos),
                                      QPointF(pos), Qt.MouseButton.LeftButton,
                                      Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
    assert eye.note() == "" and eye.toolTip() == base, "人点了它，挂着的那句话算看过了"


def test_a_failed_menu_save_goes_to_the_footer_not_the_eye(win, monkeypatch):
    import bll.config as cfg_mod

    def _boom(**_kw):
        raise OSError("盘只读")

    monkeypatch.setattr(cfg_mod, "update_ui_config", _boom)
    said: list[str] = []
    win.show_status = said.append
    win._eye.menu_action.emit("hide")                                  # noqa: SLF001
    assert said == ["这个设置没能存下来"]
    assert not win._eye.isHidden(), "没存下来就不该照「关掉」执行"       # noqa: SLF001


# ---------------------------------------------------------------- 右键菜单与配置

def test_the_menu_has_no_guide_entry(win):
    def close_popup() -> None:
        w = QApplication.activePopupWidget()
        if w is not None:
            w.close()

    for ms in (120, 350, 800):
        QTimer.singleShot(ms, close_popup)
    menu = win._eye.show_menu()                                        # noqa: SLF001
    texts = [a.text() for a in menu.actions() if not a.isSeparator()]
    assert texts == ["显示主窗口", "后台运行", "打开小对话框", "回到左下角", "回到右下角", "不显示眼睛助手", "退出"]
    assert not any("引导" in t for t in texts)


def test_the_template_eye_section_has_no_speech_keys():
    from tests.probes_shell import load_ui_template
    from ui.widgets.eye_assistant import EYE_DEFAULTS, _LIMITS

    eye = load_ui_template().get("eye") or {}
    for key in ("tips", "seen", "notice_ms"):
        assert key not in eye, f"模板 eye 段里不该再有 {key}"
        assert key not in EYE_DEFAULTS and key not in _LIMITS, f"代码缺省里不该再有 {key}"
    assert eye.get("panel"), "小窗那一段照旧"
