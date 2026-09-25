"""P7 复核（2026-09-25）逮到的几处，逐条锁住。

1. 配置里写了无穷大（yaml 的 `.inf` / `1.0e+400`）不许把眼睛、浮窗、启动拖垮——当天真 ui.yaml 被写成
   `eye: offset: [.inf, 0]`，程序起不来；偏移写成一句话「16,96」不许逐字取成 [1, 6]；
2. 数据盘上还没有 ui.yaml 的老机器读的是装机那天冻住的老模板：那个按主窗口量的 [16, 96] 当没设过
   （与迁移同一条判据），人明确存过的新版本配置里的 [16, 96] 照用；
3. 设置页拎到单独窗口里时，改字号 / 登录之后要通知主窗口的那几处走壳层注入的回调，不靠 window()；
4. 从眼睛右键关掉眼睛之后，设置页那一格要跟着写「不显示」（原先还写着「显示」，再选「显示」没动静）。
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

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _write_ui(text: str) -> None:
    import bll.config as cfg

    path = cfg.user_config_dir() / "ui.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _user_dir_is_sandboxed() -> None:
    """这一组用例写 ui.yaml：先确认写的是 conftest 给的沙箱，绝不是数据盘上那份真配置。"""
    import tempfile

    import bll.config as cfg

    assert str(cfg.user_config_dir()).startswith(tempfile.gettempdir()) or "pytest" in str(
        cfg.user_config_dir()), cfg.user_config_dir()


# ---------------------------------------------------------------- 1 无穷大 / 写歪了

@pytest.mark.parametrize("key", ["offset", "alert_hold_ms", "edge_snap", "bubble_leave_ms", "notice_ms"])
def test_an_infinite_eye_value_falls_back_to_the_default(key) -> None:
    from ui.widgets.eye_assistant import EYE_DEFAULTS, eye_setting

    _user_dir_is_sandboxed()
    value = "[.inf, 0]" if key == "offset" else ".inf"
    _write_ui(f"ui_version: 2\neye:\n  {key}: {value}\n")
    assert eye_setting(key) == EYE_DEFAULTS[key]


def test_an_offset_written_as_a_sentence_is_not_read_letter_by_letter() -> None:
    from ui.widgets.eye_assistant import EYE_DEFAULTS, eye_setting

    _user_dir_is_sandboxed()
    _write_ui('ui_version: 2\neye:\n  offset: "16,96"\n')
    assert eye_setting("offset") == EYE_DEFAULTS["offset"]


def test_the_window_still_starts_with_an_infinite_offset() -> None:
    from activity.main_window import MainWindow

    _user_dir_is_sandboxed()
    _write_ui("ui_version: 2\neye:\n  offset: [.inf, 0]\n")
    win = MainWindow()             # 原先在 _load_eye_position 里 OverflowError，整个程序起不来
    win.close()


def test_the_panel_settings_survive_infinite_values() -> None:
    from ui.widgets.eye_dock import PANEL_DEFAULT, _panel_setting

    for name in ("width", "height", "min_box_height", "half_min_width"):
        assert _panel_setting({name: float("inf")}, name) == PANEL_DEFAULT[name]


# ---------------------------------------------------------------- 2 老模板的 [16, 96]

def test_the_old_template_offset_counts_as_not_set() -> None:
    from ui.widgets.eye_assistant import EYE_DEFAULTS, eye_setting

    _user_dir_is_sandboxed()
    _write_ui("eye:\n  corner: br\n  offset: [16, 96]\n")          # 没有 ui_version = 老模板
    assert eye_setting("offset") == EYE_DEFAULTS["offset"]


def test_an_offset_saved_under_the_new_version_is_kept_even_if_it_is_16_96() -> None:
    from ui.widgets.eye_assistant import eye_setting

    _user_dir_is_sandboxed()
    _write_ui("ui_version: 2\neye:\n  corner: br\n  offset: [16, 96]\n")   # 人自己拖到这儿存的
    assert eye_setting("offset") == [16, 96]


# ---------------------------------------------------------------- 3 设置页在单独窗口里

def test_settings_in_its_own_window_still_tells_the_main_window(monkeypatch) -> None:
    from activity.main_window import MainWindow

    _user_dir_is_sandboxed()
    win = MainWindow()
    try:
        settings = win._pages["settings"]                               # noqa: SLF001
        hooks = getattr(settings, "shell_hooks", {})
        assert set(hooks) >= {"refresh_theme", "refresh_identity", "refresh_footer_stats"}
        called = []
        monkeypatch.setitem(hooks, "refresh_theme", lambda: called.append("theme"))
        monkeypatch.setitem(hooks, "refresh_identity", lambda: called.append("identity"))
        win.open_in_window("settings")
        assert settings.window() is not win, "设置页应当在单独的窗口里"
        settings._on_appearance_changed()                               # noqa: SLF001
        settings._refresh_account()                                     # noqa: SLF001
        assert "theme" in called and "identity" in called
    finally:
        win.close()


# ---------------------------------------------------------------- 4 设置页那一格跟着眼睛走

def _shown_window():
    from activity.main_window import MainWindow

    _user_dir_is_sandboxed()
    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    for _ in range(3):
        _app.processEvents()
    return w


def _minimize(w) -> None:
    w.showMinimized()
    for _ in range(3):
        _app.processEvents()
    assert w.isMinimized()


def _close(w) -> None:
    from PySide6.QtCore import QCoreApplication, QEvent

    try:
        if w.isMinimized():
            w.showNormal()
        w.close()
    except RuntimeError:
        pass
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


# ---------------------------------------------------------------- 5 半屏对话交还窗里、跳转途中

def test_ai_navigation_from_a_half_dock_opened_off_the_ai_page_keeps_the_chat() -> None:
    """对话原先占满工作区，最小化后双击眼睛进了半屏浮窗，AI 这时开知识库：窗口被拉回来，
    对话要留在右边——原先照「占满」原样还回去，紧接着那一切页就把它收掉，回答写进看不见的对话里。"""
    win = _shown_window()
    try:
        win.show_chat_page(focus=False)
        _minimize(win)
        win._eye_ctl.on_eye_double_clicked()                           # noqa: SLF001
        assert win._dock.current_key() == "chat" and win._dock.mode() == "half"  # noqa: SLF001
        win._chat.navigate_handler("kb", {})                            # noqa: SLF001
        _app.processEvents()
        assert not win.isMinimized() and win.current_page_key() == "kb"
        assert win.is_chat_open() and win.chat_mode() == "panel", win.chat_mode()
    finally:
        _close(win)


def test_restoring_hands_a_half_chat_back_to_the_right_panel() -> None:
    win = _shown_window()
    try:
        win.show_chat_page(focus=False)
        _minimize(win)
        win._eye_ctl.on_eye_double_clicked()                           # noqa: SLF001
        win.showNormal()
        for _ in range(3):
            _app.processEvents()
        assert win._dock.current_key() == "" and win.chat_mode() == "panel"  # noqa: SLF001
    finally:
        _close(win)


def test_jumping_out_of_a_borrowed_page_while_minimized_does_not_misjudge_the_page_in_front() -> None:
    """核对是当前页、最小化时从泡开了核对小窗，再从小窗里跳去别的页：跳之前那一刻摆着的是核对，
    不许据此把核对小窗收掉、再说一句「放回这一页」（眼前已经是别的页了）。"""
    win = _shown_window()
    try:
        win._go("check")                                                # noqa: SLF001
        _minimize(win)
        win._eye_ctl.on_bubble_picked("check")                          # noqa: SLF001
        assert win._dock.current_key() == "check"                       # noqa: SLF001
        win._pages["check"].go("kb", None)                              # noqa: SLF001
        _app.processEvents()
        assert win.current_page_key() == "kb"
        assert win._dock.current_key() == "check", "核对小窗被收掉了，而核对并不在眼前"  # noqa: SLF001
    finally:
        _close(win)


def test_the_ai_bubble_says_where_the_chat_really_is() -> None:
    win = _shown_window()
    try:
        win.show_chat_page(focus=False)
        said = win._eye_ctl._open_chat_in_window()                     # noqa: SLF001
        assert "右边" not in said, "对话占满工作区时不该说「开在右边」"
    finally:
        _close(win)


# ---------------------------------------------------------------- 6 眼睛窗口那一路复核

def test_the_floating_windows_show_their_tooltips_although_never_active() -> None:
    """不抢焦点的窗从来不是活动窗口，Qt 缺省不给它们弹悬停说明——眼睛上那句「双击打开明言AI、
    拖我换位置」在真机上一次都不会出现。"""
    from PySide6.QtCore import Qt

    win = _shown_window()
    try:
        for w in (win._eye, win._bubbles):                               # noqa: SLF001
            assert w.testAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips), w
        win._eye.say("试一句")                                           # noqa: SLF001
        bubble = win._eye._bubble                                       # noqa: SLF001
        assert bubble is not None
        assert bubble.testAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips)
    finally:
        _close(win)


def test_the_half_dock_follows_a_shrinking_available_area() -> None:
    """任务栏挪了 / 改了高（可用区变了）：半屏窗要照新可用区重摆，别还顶着老高度压在任务栏上。"""
    from PySide6.QtCore import QRect

    win = _shown_window()
    try:
        area = [("", QRect(0, 0, 1600, 900))]
        win._eye_ctl.set_screens_provider(lambda: list(area))           # noqa: SLF001
        _minimize(win)
        win._eye_ctl.on_eye_double_clicked()                           # noqa: SLF001
        assert win._dock.mode() == "half"                               # noqa: SLF001
        area[0] = ("", QRect(0, 0, 1600, 700))
        win._eye._on_area_changed()                                     # noqa: SLF001 - 真信号调的就是它
        assert QRect(0, 0, 1600, 700).contains(win._dock.geometry()), win._dock.geometry()  # noqa: SLF001
    finally:
        _close(win)


@pytest.mark.parametrize("size", [(1600, 860), (1366, 728)])
def test_the_compact_dock_never_covers_the_eye_on_a_small_screen(size) -> None:
    """小屏上眼睛上下都放不下小窗、钳回屏内时压在眼睛上：眼睛只剩 4px 一条露着，双击开半屏、
    右键都点不到了。改摆到眼睛旁边。"""
    from PySide6.QtCore import QRect

    win = _shown_window()
    try:
        win._eye_ctl.set_screens_provider(lambda: [("", QRect(0, 0, *size))])  # noqa: SLF001
        win._eye_ctl.on_screens_changed()                               # noqa: SLF001
        _minimize(win)
        win._eye_ctl.on_bubble_picked("format")                         # noqa: SLF001
        assert win._dock.current_key() == "format"                      # noqa: SLF001
        body = win._eye.body_geometry()                                 # noqa: SLF001
        assert not win._dock.geometry().intersects(body), (win._dock.geometry(), body)  # noqa: SLF001
    finally:
        _close(win)


def test_hiding_the_bubbles_forgets_that_the_mouse_was_over_them() -> None:
    win = _shown_window()
    try:
        bubbles = win._bubbles                                          # noqa: SLF001
        bubbles.show_at(win._eye)                                       # noqa: SLF001
        bubbles._over_menu = True                                       # noqa: SLF001 - 点了泡、泡在鼠标底下藏起来
        bubbles.hide()
        assert bubbles._over_menu is False                              # noqa: SLF001
    finally:
        _close(win)


def test_hiding_the_eye_from_its_menu_is_reflected_in_settings() -> None:
    from activity.settings_activity import SettingsActivity
    from bll.config import update_ui_config

    _user_dir_is_sandboxed()
    page = SettingsActivity()
    assert page._eye_box.currentData() is True                          # noqa: SLF001
    update_ui_config(eye={"enabled": False})     # 眼睛右键「不显示眼睛助手」走的就是这一格
    page.refresh()                               # 设置页露出来时会走到这里（showEvent）
    assert page._eye_box.currentData() is False, "设置页还写着「显示」，再选「显示」就没动静"  # noqa: SLF001
