"""眼睛助手的三个毛病（用户反馈第 18 条），换到桌面上之后再锁一遍（2026-09-25，P7）。

原话：「小眼睛没法放在除了四个角之外其他的位置，点它之后它也没有任何功能提供，
也没有选项让他不要出现」。三条各有各的根因，实测确认过：

1. **只能停四角**：松手时只更新了吸附角，`_margin` **从来没跟着更新过**
   （用户的 ui.yaml 里 corner 变了 offset 一直是 16,16）→ 拖到哪儿都弹回角上。
2. **点了没反应**：`clicked` 接的是 `show_chat(focus=True)`，而 v0.2 起对话栏常驻
   展开，`is_chat_open()` 恒为真 → 整段跳过；且 `setFocus` 打在容器上不是输入框
   → 界面零变化。
3. **关不掉**：`eye.enabled` 这个配置项一直在，但设置页 grep「eye」零命中，
   且它只在启动时读一次。

2026-09-25 起眼睛是桌面上的顶层窗、位置按屏幕的可用区量：坐标一律从 `win._eye.area()` 起算
（离屏平台只有一块屏，两个绑定上大小还不一样），主窗口怎么挪、怎么缩，眼睛都不跟着动。

注：本文件不写真实 ui.yaml——`tests/conftest.py` 已把可写配置目录重定向到临时路径
（2026-08-28 有一次拖动测试真把开发机的 corner 改掉了）。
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

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRect  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from tests import probes_shell as ps  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def win():
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _app.processEvents()
    yield w
    # 眼睛、泡、小窗是桌面上的顶层窗：关主窗口把它们一起收干净，别漏进后面的用例
    w.close()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _inside(area: QRect, rect: QRect) -> bool:
    return (rect.x() >= area.x() and rect.y() >= area.y()
            and rect.x() + rect.width() <= area.x() + area.width()
            and rect.y() + rect.height() <= area.y() + area.height())


# ---------------------------------------------------------------- 任意位置

def test_the_eye_shows_up_with_the_main_window(win) -> None:
    """主窗口露面，眼睛就在桌面上（它是没有父控件的窗，不是主窗口里的一块）。"""
    eye = win._eye                                 # noqa: SLF001
    assert eye.parentWidget() is None and eye.isWindow()
    assert not eye.isHidden()
    assert _inside(eye.area(), eye.geometry())


def test_eye_stays_where_it_was_dropped(win) -> None:
    """拖到屏幕中间松手，它就该待在那儿——不许弹回角上。"""
    eye = win._eye                                 # noqa: SLF001
    area = eye.area()
    target = QPoint(area.x() + 300, area.y() + 200)
    eye.drop_at(target)
    assert eye.pos() == target, "松手后被弹回角上了"


def test_eye_does_not_follow_the_main_window(win) -> None:
    """主窗口变大、挪位置，眼睛一动不动——它浮在桌面上，量的是屏幕不是窗口。
    （「锚点 + 距离经得起尺寸变化」那一半挪到了 test_eye_offscreen 的假屏幕用例里。）"""
    eye = win._eye                                 # noqa: SLF001
    area = eye.area()
    eye.drop_at(QPoint(area.x() + 300, area.y() + 250))
    before = eye.pos()
    win.resize(1600, 1000)
    win.move(win.x() + 300, win.y() + 200)
    _app.processEvents()
    assert eye.pos() == before


def test_eye_is_clamped_back_into_view(win) -> None:
    """跑到屏幕外去了（屏幕刚变小、存下来的数来自一块更大的屏）：一摆就钳回可用区，否则再也点不着。"""
    eye = win._eye                                 # noqa: SLF001
    eye.move(10000, 10000)
    eye.reposition()
    assert _inside(eye.area(), eye.geometry())


def test_margin_is_actually_saved(win) -> None:
    """边距要真的写进配置——只存角不存边距正是原来那个 bug。哪块屏也一起存。"""
    from bll.config import load_ui_config

    eye = win._eye                                 # noqa: SLF001
    area = eye.area()
    eye.drop_at(QPoint(area.x() + 250, area.y() + 150))
    saved = (load_ui_config() or {}).get("eye") or {}
    assert list(saved.get("offset") or []) == list(eye.margin())
    assert saved.get("corner") == eye.corner()
    assert saved.get("screen") == ps.screen_name(eye)


# ---------------------------------------------------------------- 点它有反应

def test_clicking_the_eye_shows_something(win) -> None:
    """点眼睛必须有看得见的变化：头上冒四个泡（2026-09-23 用户拍板）。"""
    win._eye_ctl.on_eye_clicked()                  # noqa: SLF001
    _app.processEvents()
    assert win._bubbles.isVisible(), "点了眼睛，头上什么都没冒出来"      # noqa: SLF001


def test_picking_the_ai_bubble_focuses_the_input(win) -> None:
    """点「明言AI」那个泡：主窗口摆在桌面上时开**窗里右半边**的明言AI 栏（改版计划定稿），
    光标落进输入框本身（不是容器）。"""
    win._eye_ctl.on_eye_clicked()                  # noqa: SLF001
    win._bubbles.buttons()[0].click()              # noqa: SLF001
    _app.processEvents()
    assert win.chat_mode() == "panel", "主窗口在桌面上，明言AI 该开在窗里右边"
    assert win._dock.current_key() == ""           # noqa: SLF001
    assert win._chat._input.hasFocus(), "开了明言AI，输入框却没拿到焦点"  # noqa: SLF001


def test_the_small_chat_window_focuses_its_input(win) -> None:
    """右键「打开小对话框」：小窗出来，光标落进小窗里的输入框（它是能拿焦点的窗）。"""
    win._eye_ctl.on_eye_menu("chat")               # noqa: SLF001
    _app.processEvents()
    assert win._dock.current_key() == "chat"       # noqa: SLF001
    assert win._dock.isAncestorOf(win._chat._input)  # noqa: SLF001
    assert win._chat._input.hasFocus(), "开了小对话框，输入框却没拿到焦点"  # noqa: SLF001


def test_chat_focus_input_targets_the_editor_not_the_container(win) -> None:
    """`focus_input()` 要把焦点放到输入框本身——放在容器上等于什么都没做。

    2026-09-24 改版起启动在首页、明言AI 收着（原先对话栏常驻展开，建窗就能放焦点）。
    收着的时候 `focus_input()` 要如实返回 False：看不见的输入框放了焦点也没用，
    不许报「放进去了」。打开右边的 AI 栏之后才放得进去，而且落在输入框上、不在容器上。
    （2026-09-25 眼睛成了桌面上的窗之后这一条照样成立：眼睛出来不抢主窗口的焦点。）
    """
    assert not win.is_chat_open()
    assert win._chat.focus_input() is False, "明言AI 收着，却说光标放进去了"  # noqa: SLF001

    win.open_ai_panel(focus=False)
    _app.processEvents()
    assert win._chat.focus_input() is True         # noqa: SLF001
    assert win._chat._input.hasFocus()             # noqa: SLF001
    assert not win._chat.hasFocus(), "焦点落在了容器上"  # noqa: SLF001


# ---------------------------------------------------------------- 关得掉

def test_eye_can_be_turned_off_and_takes_effect_at_once(win) -> None:
    """右键「不显示眼睛助手」→ 当场消失，且配置里记下来。"""
    from bll.config import load_ui_config

    win._eye_ctl.on_eye_menu("hide")               # noqa: SLF001
    assert win._eye.isHidden()                     # noqa: SLF001
    assert ((load_ui_config() or {}).get("eye") or {}).get("enabled") is False


def test_settings_page_has_an_eye_switch(win) -> None:
    """设置页要有开关——之前只能改配置文件，界面上 grep「eye」零命中。"""
    from bll.config import load_ui_config

    page = win._pages["settings"]                  # noqa: SLF001
    assert hasattr(page, "_eye_box"), "设置页没有眼睛助手开关"

    page._eye_box.setCurrentIndex(1)               # noqa: SLF001 - 选「不显示」
    _app.processEvents()
    assert ((load_ui_config() or {}).get("eye") or {}).get("enabled") is False
    assert win._eye.isHidden(), "设置里关了，界面上还在——说明没有当场生效"  # noqa: SLF001

    page._eye_box.setCurrentIndex(0)               # noqa: SLF001 - 再打开
    _app.processEvents()
    assert not win._eye.isHidden()                 # noqa: SLF001


def test_settings_in_its_own_window_still_reaches_the_eye(win) -> None:
    """设置页开在单独窗口里（`self.window()` 是那扇窗）：开关照样当场生效——走的是注入的回调。"""
    page = win._pages["settings"]                  # noqa: SLF001
    win.open_in_window("settings")
    try:
        assert page.window() is not win
        page._eye_box.setCurrentIndex(1)           # noqa: SLF001
        _app.processEvents()
        assert win._eye.isHidden(), "设置页开在单独窗口里，关眼睛没反应"  # noqa: SLF001
        page._eye_box.setCurrentIndex(0)           # noqa: SLF001
        _app.processEvents()
        assert not win._eye.isHidden()             # noqa: SLF001
    finally:
        for w in list(win._windows.values()):      # noqa: SLF001
            w.close()


def test_settings_shows_the_eyes_own_default_corner(monkeypatch) -> None:
    """没存过吸附角的机器上，设置页显示的角就是眼睛真待着的那个角（原先写死「左下角」）。"""
    import bll.config as cfg_mod
    from activity.settings_activity import SettingsActivity
    from ui.widgets.eye_assistant import EYE_DEFAULTS

    monkeypatch.setattr(cfg_mod, "load_ui_config", lambda: {"eye": {"enabled": True}})
    page = SettingsActivity()
    assert page._eye_corner_box.currentData() == EYE_DEFAULTS["corner"]   # noqa: SLF001


def test_eye_context_menu_exists() -> None:
    """右键菜单本身要在（用户原话：点它之后没有任何功能提供）。"""
    from ui.widgets.eye_assistant import EyeAssistant

    eye = EyeAssistant()
    try:
        assert hasattr(eye, "contextMenuEvent")
        assert hasattr(eye, "show_menu")
        assert hasattr(eye, "menu_action")
    finally:
        eye.dispose()
        eye.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_eye_defaults_match_the_config_template() -> None:
    """代码里的缺省要和 ui.example.yaml 的 eye 段逐格一致，否则两处会悄悄分叉——
    升级上来的机器那份 ui.yaml 读不到新加的键，照的就是代码这一份。"""
    import yaml

    from ui.widgets.eye_assistant import EYE_DEFAULTS

    template = yaml.safe_load(
        (ROOT / "config" / "ui.example.yaml").read_text(encoding="utf-8"))
    for key, value in EYE_DEFAULTS.items():
        assert key in template["eye"], f"模板里没有 eye.{key}"
        assert template["eye"][key] == value, key


def test_the_old_window_relative_default_is_gone() -> None:
    """`_EYE_DEFAULT_OFFSET` / `_EYE_DEFAULT_CORNER` 退休：缺省只剩眼睛自己那一份（两处各写一份迟早分叉）。"""
    import activity.main_window as mw

    assert not hasattr(mw, "_EYE_DEFAULT_OFFSET")
    assert not hasattr(mw, "_EYE_DEFAULT_CORNER")


# ---------------------------------------------------------------- 退出收尾

def test_window_waits_for_the_worker_on_close(win) -> None:
    """退出要等在跑的工作线程收尾（B7），然后把桌面上的眼睛、泡、小窗收干净。

    模块注释从 v0.2 起就写着「工作线程收尾在 closeEvent 里等待完成」，
    而这个方法**一直不存在**——退出时 worker 还在跑就会被析构。
    """
    calls = []

    class _FakeWorker:
        def isRunning(self):        # noqa: N802
            return True

        def requestInterruption(self):   # noqa: N802
            calls.append("interrupt")

        def wait(self, ms=None):
            calls.append(("wait", ms))
            return True

    win._eye_ctl.on_eye_clicked()          # noqa: SLF001 - 泡露着
    win._chat._worker = _FakeWorker()      # noqa: SLF001
    win.close()
    win._chat._worker = None               # noqa: SLF001
    assert calls and calls[0] == "interrupt", "退出时没有请求中断工作线程"
    assert calls[1][0] == "wait", "请求了中断却没等它收尾"
    # 2026-10-04：等到停，不设 3 秒上限——3 秒一过就放手，进程退出时析构还在跑的线程就是 0xC0000409
    assert calls[1][1] is None, calls
    assert win._eye.isHidden(), "主窗口关了，眼睛还留在桌面上"      # noqa: SLF001
    assert win._bubbles.isHidden()                               # noqa: SLF001
    assert not win._eye._timer.isActive(), "眼睛的计时器还在跑"    # noqa: SLF001
