"""得到式外壳（activity/main_window.py，2026-09-24 明言大脑电脑版改版）。

锁的都是**意图**，不是像素：
- 启动在首页、AI 栏收着（照得到1；取代 v0.4「启动即全屏对话」）；
- 分栏只有两格 [工作区 | AI 栏]，对话在右边；`_chat_holder` 那个空壳还在（眼睛要借它）；
- 打开 AI 栏 = **五五分**（v0.4.1 那条，得到2 也是半屏）；侧栏点「明言AI」= 占满工作区；
- AI 开别的页面时对话留在右边（`_go_keep_chat`）；人从明言AI 页点去别处，AI 栏跟着收起；
- 「返回」从明言AI 页回去先把工作区露出来；
- 首页会话框的交接：发出去 = 空串；带附件只放进对话不替人发；展开 = 去明言AI 页、不发；
- 建窗口不碰任何一页的 refresh（资源页那里有补 LS 号的写库）。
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


@pytest.fixture
def win():
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _app.processEvents()
    yield w
    w.close()


def test_start_is_home_with_the_ai_panel_closed(win) -> None:
    assert win.current_page_key() == "home"
    assert win.is_workspace_open() and not win.is_chat_open()
    assert win._sidebar.current() == "home"                       # noqa: SLF001
    assert win.chat_mode() == "closed"


def test_building_the_window_refreshes_no_page(monkeypatch) -> None:
    """建窗口不碰库：资源页的 refresh 里有「补 LS 号」这条写操作（2026-09-11 那次事故的一族）。"""
    from activity.main_window import MainWindow
    from activity.orders_activity import OrdersActivity

    calls = []
    monkeypatch.setattr(OrdersActivity, "refresh", lambda self: calls.append(1))
    w = MainWindow()
    assert calls == [], "建窗口时资源页被 refresh 了"
    w.close()


def test_the_splitter_is_two_cells_work_then_chat(win) -> None:
    assert win._split.count() == 2                                # noqa: SLF001
    assert win._split.widget(0) is win._work_cell                 # noqa: SLF001
    assert win._split.widget(1) is win._chat_holder               # noqa: SLF001
    assert win._chat.parentWidget() is win._chat_holder, "对话页要在空壳里（眼睛借的是壳里那一页）"  # noqa: SLF001
    assert win._split.handleWidth() >= 8, "面板之间那条缝（得到2 的 8px）"   # noqa: SLF001


def test_opening_the_ai_panel_splits_fifty_fifty(win) -> None:
    said = win.open_ai_panel(focus=False)
    _app.processEvents()
    assert "明言AI" in said
    assert win.chat_mode() == "panel"
    assert abs(win.work_width() - win.chat_width()) <= 4, (win.work_width(), win.chat_width())
    assert win._chat.host_mode() == "panel"                       # noqa: SLF001
    win.hide_ai_panel()
    assert win.chat_mode() == "closed" and win.is_workspace_open()


def test_the_ai_nav_item_fills_the_workspace(win) -> None:
    said = win._go("chat")                                        # noqa: SLF001
    _app.processEvents()
    assert "对话" in said
    assert win.is_chat_page() and not win.is_workspace_open()
    assert win._sidebar.current() == "chat"                       # noqa: SLF001
    assert win._chat.host_mode() == "page"                        # noqa: SLF001


def test_leaving_the_ai_page_closes_it(win) -> None:
    win._go("chat")                                               # noqa: SLF001
    win._go("check")                                              # noqa: SLF001
    _app.processEvents()
    assert win.is_workspace_open() and not win.is_chat_open()
    assert win.current_page_key() == "check"


def test_ai_navigation_keeps_the_chat_on_the_right(win) -> None:
    """人在明言AI 页让 AI「打开核对页」：页面在左边打开、对话留在右边（五五分）。"""
    win._go("chat")                                               # noqa: SLF001
    said = win._chat.navigate_handler("check", None)              # noqa: SLF001
    _app.processEvents()
    assert said
    assert win.current_page_key() == "check"
    assert win.chat_mode() == "panel"
    assert win.work_width() >= 560


def test_toggle_chat_opens_and_closes(win) -> None:
    assert win.toggle_chat() is True and win.chat_mode() == "panel"
    assert win.toggle_chat() is False and win.chat_mode() == "closed"
    win._go("chat")                                               # noqa: SLF001
    assert win.toggle_chat() is False and win.is_workspace_open()


def test_the_content_header_toggle_follows_the_state(win) -> None:
    head = win._content_header                                    # noqa: SLF001
    head.chat_toggled.emit()
    _app.processEvents()
    assert win.is_chat_open() and head._chat_btn.isChecked()      # noqa: SLF001
    head.chat_toggled.emit()
    assert not win.is_chat_open() and not head._chat_btn.isChecked()  # noqa: SLF001


def test_going_back_from_the_ai_page_shows_the_workspace(win) -> None:
    """从明言AI 页返回 = 回到人来的那一页（明言AI 底下压着的那一页），不是再往前翻一页。"""
    win._go("check")                                              # noqa: SLF001
    win._go("orders")                                             # noqa: SLF001
    win._go("chat")                                               # noqa: SLF001
    assert win.go_back()
    assert win.is_workspace_open()
    assert win.current_page_key() == "orders"


def test_home_submit_sends_and_reports_empty(win, monkeypatch) -> None:
    sent = []
    monkeypatch.setattr(win._chat, "submit", lambda text, **kw: sent.append(text) or "")  # noqa: SLF001
    assert win.submit_to_ai("最近一次核对发现了什么？") == ""
    assert sent == ["最近一次核对发现了什么？"]
    assert win.chat_mode() == "panel", "发出去要把右边的 AI 栏展开（得到2）"


def test_home_submit_with_files_prefills_but_does_not_send(win, monkeypatch) -> None:
    """带附件只放进对话：附件卡上「让 AI 读 / 解析入库」要人自己选（人在环）。"""
    offered, prefilled, sent = [], [], []
    monkeypatch.setattr(win._chat, "offer_files", lambda paths: offered.append(list(paths)))  # noqa: SLF001
    monkeypatch.setattr(win._chat, "prefill_input", prefilled.append)                         # noqa: SLF001
    monkeypatch.setattr(win._chat, "submit", lambda *a, **k: sent.append(a) or "")            # noqa: SLF001
    assert win.submit_to_ai("看看这份料单", ["D:/x/料单.xls"]) == ""
    assert offered == [["D:/x/料单.xls"]] and prefilled == ["看看这份料单"] and sent == []


def test_a_refused_submit_is_said_in_the_footer(win, monkeypatch) -> None:
    monkeypatch.setattr(win._chat, "submit", lambda text, **kw: "明言AI 正在回答上一个问题")  # noqa: SLF001
    said = win.submit_to_ai("再问一句")
    assert said == "明言AI 正在回答上一个问题"
    assert "正在回答" in win._footer._alarm_text.text()             # noqa: SLF001


def test_expand_goes_to_the_ai_page_without_sending(win, monkeypatch) -> None:
    prefilled, sent = [], []
    monkeypatch.setattr(win._chat, "prefill_input", prefilled.append)                         # noqa: SLF001
    monkeypatch.setattr(win._chat, "submit", lambda *a, **k: sent.append(a) or "")            # noqa: SLF001
    win.expand_to_ai("接着写")
    assert win.is_chat_page() and prefilled == ["接着写"] and sent == []


def test_the_sidebar_drives_navigation(win) -> None:
    win._sidebar.nav_requested.emit("check")                      # noqa: SLF001
    _app.processEvents()
    assert win.current_page_key() == "check"
    assert win._sidebar.current() == "check"                      # noqa: SLF001
    win._go("pricing")                                            # noqa: SLF001
    assert win._sidebar.current() == "orders", "报价收进了资源，侧栏亮资源"   # noqa: SLF001
    win._go("dict")                                               # noqa: SLF001
    assert win._sidebar.current() == "kb"                         # noqa: SLF001


def test_ctrl_k_opens_the_quick_switcher(win) -> None:
    win._exec_dialogs = False                                     # noqa: SLF001
    win._switch_shortcut.activated.emit()                         # noqa: SLF001
    dlg = win._last_switcher                                      # noqa: SLF001
    assert dlg is not None
    titles = dlg.visible_titles()
    assert any("资源" in t for t in titles) and any("报价" in t for t in titles), titles


def test_window_title_and_minimum_width(win) -> None:
    from bll.version import APP_TITLE
    from bll.widgets.theme import T

    assert win.windowTitle() == APP_TITLE
    assert win.minimumWidth() >= T.sider_width + T.px(600 + 320)
