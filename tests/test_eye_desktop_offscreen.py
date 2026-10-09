"""小眼睛浮在桌面上（离屏）：主窗口在不在桌面上，是两套规矩（2026-09-25，P7「小眼睛上桌面」）。

用户原话：「右下角一直存在着一个ai助手的图标，点击就可以展开ai会话界面（我们的助手点击是展开
功能气泡，双击是展开会话页面，默认半屏展开）……这个助手就是我们的小眼睛，功能以及设计好了，
就是美术风格要统一，以及要在所有窗口之上悬浮，可以像豆包ai一样在应用最小化的时候依然存在于桌面上。」

改版计划「统一接口约定」定稿的规矩，这里一条一条钉：
- 主窗口最小化了，眼睛还在桌面上；
- 主窗口在桌面上：「明言AI」那个泡、双击眼睛，都开**窗里右半边**的明言AI 栏，不开浮窗；
- 主窗口最小化了：泡开眼睛头上的小窗；双击开**桌面右半边**的半屏对话（眼睛那块屏的可用区、整高）；
- 主窗口一恢复，半屏对话交还窗里；小窗借着的恰好是窗里此刻摆着的那一页，还回去并说一句；
- 眼睛**只在半屏对话开着时**让开；
- 跳页（AI 的、工作台、在工作台打开）会把最小化着的主窗口拉回来，原先最大化的还原成最大化；
  例外：AI 要开明言AI 而对话正开在小窗里，对话留在小窗里；
- 关窗把桌面上的几扇收干净；主窗口没关就被析构了，眼睛跟着它走。

离屏平台只有一块屏（两个绑定上大小还不一样），所以期望值一律从 `win._eye.area()` 现算。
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

from PySide6.QtCore import QCoreApplication, QEvent, QRect, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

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
        pass                    # 那一条自己把窗口删了
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _minimize(w) -> None:
    w.showMinimized()
    _settle()
    assert w.isMinimized()


def _seat(widget):
    """这件控件此刻坐在哪一格（照 test_eye_dock_offscreen 那一份）。"""
    from PySide6.QtWidgets import QBoxLayout

    parent = widget.parentWidget()
    if parent is None or parent.layout() is None:
        return None
    stack = [parent.layout()]
    while stack:
        lay = stack.pop()
        for i in range(lay.count()):
            item = lay.itemAt(i)
            if item is None:
                continue
            if item.widget() is widget:
                stretch = lay.stretch(i) if isinstance(lay, QBoxLayout) else 0
                return (lay, i, stretch, widget.isHidden())
            if item.layout() is not None:
                stack.append(item.layout())
    return None


# ---------------------------------------------------------------- 眼睛常驻桌面

def test_eye_waits_for_the_main_window_and_does_not_take_its_focus():
    """建窗口（自检、用例、Win7 排查）不许凭空弹出一只眼睛；主窗口一露面它才出来，
    而且不把主窗口的活动状态抢走（离屏平台上显示任何窗都会把它变成活动窗口）。"""
    from activity.main_window import MainWindow

    w = MainWindow()
    try:
        assert w._eye.isHidden(), "主窗口还没露面，眼睛就出来了"       # noqa: SLF001
        w.show()
        _settle()
        assert not w._eye.isHidden()                                   # noqa: SLF001
        assert QApplication.activeWindow() is w, "眼睛一出来把主窗口的焦点抢走了"
    finally:
        w.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_eye_survives_minimizing_the_main_window(win):
    eye = win._eye                                                     # noqa: SLF001
    win._eye_ctl.on_eye_clicked()                                      # noqa: SLF001
    assert not win._bubbles.isHidden()                                 # noqa: SLF001
    _minimize(win)
    assert not eye.isHidden() and eye.isVisible(), "主窗口一最小化眼睛就没了"
    assert win._bubbles.isHidden(), "主窗口下去了，泡该收起来"          # noqa: SLF001
    win._eye_ctl.on_eye_clicked()                                      # noqa: SLF001
    assert not win._bubbles.isHidden(), "主窗口最小化着，点眼睛照样冒泡"  # noqa: SLF001


# ---------------------------------------------------------------- 主窗口在桌面上

def test_double_click_with_the_window_up_opens_the_ai_panel(win):
    """双击眼睛（走窗口句柄，真鼠标那条路）：窗里右半边的明言AI 栏，不是浮窗；泡收掉；
    主窗口是活动窗口、光标在输入框里。"""
    from PySide6.QtTest import QTest

    eye = win._eye                                                     # noqa: SLF001
    QTest.qWaitForWindowExposed(eye)
    assert not win.is_chat_open()
    QTest.mouseDClick(eye.windowHandle(), Qt.MouseButton.LeftButton,
                      Qt.KeyboardModifier.NoModifier, eye.rect().center())
    _settle()
    assert win.is_chat_open() and win.chat_mode() == "panel"
    assert win._bubbles.isHidden(), "双击之后泡还悬着"                 # noqa: SLF001
    assert win._dock.current_key() == "", "主窗口在桌面上，不该开浮窗"  # noqa: SLF001
    assert QApplication.activeWindow() is win
    assert win._chat._input.hasFocus()                                 # noqa: SLF001


def test_double_click_again_never_closes_the_chat(win):
    win._eye_ctl.on_eye_double_clicked()                               # noqa: SLF001
    win._eye_ctl.on_eye_double_clicked()                               # noqa: SLF001
    assert win.chat_mode() == "panel", "双击是「打开」，再双击也不许把它收掉"
    win.show_chat_page(focus=False)
    win._eye_ctl.on_eye_double_clicked()                               # noqa: SLF001
    assert win.chat_mode() == "page", "明言AI 正占满工作区：只放光标，不改摆法"


def test_the_ai_bubble_with_the_window_up_opens_the_panel_not_the_dock(win):
    win._eye_ctl.on_eye_clicked()                                      # noqa: SLF001
    win._bubbles.buttons()[0].click()                                  # noqa: SLF001 - 「明言AI」
    _settle()
    assert win.chat_mode() == "panel"
    assert win._dock.current_key() == ""                               # noqa: SLF001


def test_a_chat_in_the_small_window_comes_back_when_you_ask_for_it_in_the_window(win):
    """对话正借在小窗里、主窗口在桌面上时双击眼睛：对话还回窗里，不开第二份。"""
    win._eye_ctl.on_eye_menu("chat")                                   # noqa: SLF001
    assert win.chat_mode() == "dock"
    win._eye_ctl.on_eye_double_clicked()                               # noqa: SLF001
    assert win._dock.current_key() == ""                               # noqa: SLF001
    assert win._chat_holder.isAncestorOf(win._chat)                    # noqa: SLF001
    assert win.is_chat_open()


# ---------------------------------------------------------------- 主窗口最小化了

def test_a_bubble_while_minimized_opens_the_compact_window(win):
    _minimize(win)
    win._eye_ctl.on_bubble_picked("chat")                              # noqa: SLF001
    dock = win._dock                                                   # noqa: SLF001
    assert dock.current_key() == "chat" and dock.mode() == "compact"
    assert not win._eye.isHidden(), "小窗开着时眼睛不让开（只有半屏才让）"   # noqa: SLF001
    assert win.isMinimized(), "点个泡不该把主窗口拉起来"


def test_the_page_in_front_rule_only_holds_while_the_window_is_up(win):
    """「那一页正摆在人眼前时不借」只在主窗口摆在桌面上时成立：最小化了谁都看不见它，照借。"""
    win._go("check")                                                   # noqa: SLF001
    win._eye_ctl.on_bubble_picked("check")                             # noqa: SLF001
    assert win._dock.current_key() == ""                               # noqa: SLF001
    _minimize(win)
    win._eye_ctl.on_bubble_picked("check")                             # noqa: SLF001
    assert win._dock.current_key() == "check"                          # noqa: SLF001


def test_refusing_a_bubble_says_why_without_a_next_step(win):
    """借不了（那一页正摆在眼前 / 开在单独窗口里）时只说开不了与原因（2026-09-28 铁律 12）：
    原先后面接「先关掉那扇窗再点这个泡」「要用小窗口，先切到别的页面再点这个泡」，是下一步。"""
    said: list[str] = []
    win.show_status = said.append
    win._go("check")                                                   # noqa: SLF001
    win._eye_ctl.on_bubble_picked("check")                             # noqa: SLF001
    assert win._dock.current_key() == ""                               # noqa: SLF001
    assert said[-1] == "「核对」这一页正摆在眼前，小窗口开不了"
    win.open_in_window("format")
    try:
        win._eye_ctl.on_bubble_picked("format")                        # noqa: SLF001
        assert win._dock.current_key() == ""                           # noqa: SLF001
        assert said[-1] == "「整理」正开在单独的窗口里，小窗口开不了"
    finally:
        win._windows["format"].close()                                 # noqa: SLF001
        _settle()
    for text in said:
        assert "再点" not in text and "先关掉" not in text and "先切到" not in text, text


def test_double_click_while_minimized_opens_the_half_screen_panel(win):
    from bll.widgets.theme import T

    _minimize(win)
    win._eye_ctl.on_eye_double_clicked()                               # noqa: SLF001
    _settle()
    dock = win._dock                                                   # noqa: SLF001
    assert dock.current_key() == "chat" and dock.mode() == "half"
    a = win._eye.area()                                                # noqa: SLF001
    w = min(a.width(), max(T.px(420), int(a.width() * 0.5)))
    assert dock.geometry() == QRect(a.x() + a.width() - w, a.y(), w, a.height())
    assert win._eye.isHidden(), "半屏对话开着，眼睛该让开"               # noqa: SLF001
    assert dock.isAncestorOf(win._chat._input)                         # noqa: SLF001
    assert win._chat._input.hasFocus(), "半屏对话开出来，光标不在输入框里"  # noqa: SLF001

    dock.close_dock()
    assert not win._eye.isHidden(), "半屏收了，眼睛该回来"               # noqa: SLF001


def test_double_click_turns_the_small_chat_into_the_half_screen(win):
    _minimize(win)
    win._eye_ctl.on_bubble_picked("chat")                              # noqa: SLF001
    assert win._dock.mode() == "compact"                               # noqa: SLF001
    win._eye_ctl.on_eye_double_clicked()                               # noqa: SLF001
    assert win._dock.current_key() == "chat" and win._dock.mode() == "half"   # noqa: SLF001
    win._eye_ctl.on_eye_double_clicked()                               # noqa: SLF001
    assert win._dock.current_key() == "chat", "双击是「打开」，再双击也不许把它关掉"   # noqa: SLF001


def test_the_eye_hides_only_for_the_half_screen(win):
    _minimize(win)
    ctl, dock, eye = win._eye_ctl, win._dock, win._eye                 # noqa: SLF001
    ctl.on_bubble_picked("format")
    assert dock.current_key() == "format" and not eye.isHidden()
    ctl.on_eye_double_clicked()
    assert dock.mode() == "half" and eye.isHidden()
    dock.close_dock()
    assert not eye.isHidden()


def test_a_switched_off_eye_stays_off_after_the_half_screen_closes(win, monkeypatch):
    """半屏收了眼睛回来——但人在设置里关掉了的眼睛不许跟着回来。"""
    import bll.config as cfg_mod

    _minimize(win)
    win._eye_ctl.on_eye_double_clicked()                               # noqa: SLF001
    monkeypatch.setattr(cfg_mod, "load_ui_config", lambda: {"eye": {"enabled": False}})
    win._load_eye_position()                                           # noqa: SLF001
    assert win._dock.current_key() == ""                               # noqa: SLF001
    assert win._eye.isHidden()                                         # noqa: SLF001


# ---------------------------------------------------------------- 主窗口恢复

def test_restoring_the_window_hands_the_chat_back(win):
    _minimize(win)
    win._eye_ctl.on_eye_double_clicked()                               # noqa: SLF001
    assert win._dock.mode() == "half"                                  # noqa: SLF001
    win.showNormal()
    _settle()
    assert win._dock.current_key() == "", "主窗口回来了，半屏对话该交还窗里"   # noqa: SLF001
    assert win._chat_holder.isAncestorOf(win._chat)                    # noqa: SLF001
    assert win.is_chat_open()
    assert not win._eye.isHidden(), "对话交还之后眼睛该回来"             # noqa: SLF001


def test_restoring_keeps_the_small_chat_floating(win):
    """小对话窗（不是半屏）照旧浮着——那是人右键点出来的，主窗口回来不替他收。"""
    _minimize(win)
    win._eye_ctl.on_bubble_picked("chat")                              # noqa: SLF001
    win.showNormal()
    _settle()
    assert win._dock.current_key() == "chat" and win._dock.mode() == "compact"   # noqa: SLF001


def test_restoring_the_window_returns_the_page_in_front(win):
    """小窗借着的恰好是窗里此刻摆着的那一页：主窗口一回来就还，并说一句。"""
    page = win._pages["check"]                                         # noqa: SLF001
    win._go("check")                                                   # noqa: SLF001
    before = _seat(page._boxes[0])                                     # noqa: SLF001
    _minimize(win)
    win._eye_ctl.on_bubble_picked("check")                             # noqa: SLF001
    assert win._dock.current_key() == "check"                          # noqa: SLF001
    win.showNormal()
    _settle()
    assert win._dock.current_key() == ""                               # noqa: SLF001
    assert _seat(page._boxes[0]) == before, "主窗口回来了，眼前那一页还缺着几块"  # noqa: SLF001
    assert "放回这一页" in win._footer.status_text                       # noqa: SLF001


# ---------------------------------------------------------------- 跳页把主窗口拉回来

def test_ai_navigation_while_minimized_restores_the_window(win):
    _minimize(win)
    said = win._chat.navigate_handler("kb", {})                        # noqa: SLF001
    _settle()
    assert said.startswith("已打开"), said
    assert not win.isMinimized(), "AI 开了一页，主窗口还缩在任务栏上"
    assert win.current_page_key() == "dict"


def test_ai_asking_for_chat_keeps_the_floating_chat(win):
    """D8 的例外：对话正开在小窗里（人正对着它说话），AI 要开明言AI——留在小窗里，
    不在一轮回答的半中间把小窗收掉，也不把主窗口拉起来。"""
    _minimize(win)
    win._eye_ctl.on_eye_double_clicked()                               # noqa: SLF001
    said = win._chat.navigate_handler("chat", {})                      # noqa: SLF001
    assert win._dock.current_key() == "chat", "对话被从小窗里收走了"     # noqa: SLF001
    assert "小窗口" in said
    assert win.isMinimized()


def test_asking_ai_from_a_page_fills_the_floating_chat_without_restoring(win):
    _minimize(win)
    win._eye_ctl.on_eye_double_clicked()                               # noqa: SLF001
    win._ask_ai("这一单的料单有几行？")                                  # noqa: SLF001
    assert "料单" in win._chat._input.toPlainText()                    # noqa: SLF001
    assert win._dock.current_key() == "chat"                           # noqa: SLF001
    assert win.isMinimized(), "问一句不该把主窗口拉起来"


def test_workbench_and_open_full_restore_the_window(win):
    _minimize(win)
    win._eye_ctl.on_bubble_picked("workbench")                         # noqa: SLF001
    _settle()
    assert not win.isMinimized(), "点了「工作台」，主窗口没回来"

    _minimize(win)
    win._eye_ctl.on_bubble_picked("format")                            # noqa: SLF001
    assert win._dock.current_key() == "format"                         # noqa: SLF001
    win._dock._full_btn.click()                                        # noqa: SLF001 - 在工作台打开
    _settle()
    assert not win.isMinimized()
    assert win.current_page_key() == "format"
    assert win._dock.current_key() == ""                               # noqa: SLF001


def test_show_main_window_from_the_eye_menu(win):
    _minimize(win)
    win._eye.menu_action.emit("show_main")                             # noqa: SLF001
    _settle()
    assert not win.isMinimized()


def test_maximized_window_restores_maximized(win):
    win.showMaximized()
    _settle()
    _minimize(win)
    assert win._eye_ctl.restore_main_window() is True                  # noqa: SLF001
    _settle()
    assert not win.isMinimized()
    assert win.isMaximized(), "原先是最大化的，拉回来却成了普通大小"
    assert win._eye_ctl.restore_main_window() is False, "没最小化就不动它"   # noqa: SLF001


# ---------------------------------------------------------------- 状态

def test_eye_state_follows_the_floating_chat(win):
    """对话借在小窗里时（`window()` 是小窗）眼睛照样知道它在想、出了错——原先靠 `self.window()`
    找眼睛，借走之后就一声不吭地停了。出错的红圈不许被紧跟着的「闲着」冲掉。"""
    win._eye_ctl.on_eye_menu("chat")                                   # noqa: SLF001
    chat = win._chat                                                   # noqa: SLF001
    assert chat.window() is win._dock                                  # noqa: SLF001
    chat._set_busy(True)                                               # noqa: SLF001
    assert win._eye.state() == "thinking"                              # noqa: SLF001
    chat._on_error("连不上模型服务，请检查网络后重试")                    # noqa: SLF001
    chat._set_busy(False)                                              # noqa: SLF001
    assert win._eye.state() == "alert", "出错的红圈被紧跟着的「闲着」冲掉了"   # noqa: SLF001


# ---------------------------------------------------------------- 收尾

def test_closing_the_window_disposes_all_floating_pieces(win):
    page = win._pages["format"]                                        # noqa: SLF001
    before = _seat(page._src_box_w)                                    # noqa: SLF001
    win._dock.open_for("format", win._eye)                             # noqa: SLF001
    win._eye_ctl.on_eye_clicked()                                      # noqa: SLF001
    assert win._bubbles._filtering is True                             # noqa: SLF001
    win.close()
    assert _seat(page._src_box_w) == before, "关窗时借走的没还"          # noqa: SLF001
    assert win._bubbles._filtering is False, "泡的应用级过滤器没摘"       # noqa: SLF001
    assert not win._eye._timer.isActive()                              # noqa: SLF001
    for widget in (win._eye, win._bubbles, win._dock):                 # noqa: SLF001
        assert widget.isHidden()


def test_quitting_is_not_blocked_by_any_floating_window(win):
    """Qt 退出程序时挨个关每一扇露着的顶层窗，一扇不肯关整个退出就作废（`--shots` 卡死过）。
    眼睛、泡、借着东西的小窗都得答应关——小窗关的时候照样把借走的东西还回去。"""
    page = win._pages["format"]                                        # noqa: SLF001
    before = _seat(page._src_box_w)                                    # noqa: SLF001
    win._eye_ctl.on_eye_clicked()                                      # noqa: SLF001
    win._dock.open_for("format", win._eye)                             # noqa: SLF001
    _settle()
    floating = [win._eye, win._bubbles, win._dock]                     # noqa: SLF001
    for widget in floating:
        assert not widget.isHidden()
    for widget in floating:
        if not widget.isHidden():
            assert widget.windowHandle().close() is True, widget.objectName()
    assert _seat(page._src_box_w) == before, "小窗被关掉时借走的没还"      # noqa: SLF001


def test_destroying_the_window_takes_the_eye_with_it():
    """主窗口没走 closeEvent 就被删了（用例里常见）：眼睛当场藏起来，下一轮事件循环跟着删掉，
    它名下的泡与小窗一起走——不许露在后面几千个用例的桌面上。"""
    from activity.main_window import MainWindow

    w = MainWindow()
    w.show()
    _settle()
    eye, bubbles = w._eye, w._bubbles                                  # noqa: SLF001
    assert not eye.isHidden()
    w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    with pytest.raises(RuntimeError):
        eye.isHidden()
    with pytest.raises(RuntimeError):
        bubbles.isHidden()
