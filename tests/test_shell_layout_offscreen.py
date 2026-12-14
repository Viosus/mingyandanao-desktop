"""得到式外壳（activity/main_window.py，2026-09-24 明言大脑电脑版改版）。

锁的都是**意图**，不是像素：
- 启动在首页、AI 栏收着（照得到1；取代 v0.4「启动即全屏对话」）；
- 分栏只有两格 [工作区 | AI 栏]，对话在右边；`_chat_holder` 那个空壳还在（眼睛要借它）；
- 打开 AI 栏 = **五五分**（v0.4.1 那条，得到2 也是半屏）；侧栏点「明言AI」= 占满工作区；
- AI 开别的页面时对话留在右边（`_go_keep_chat`）；人从明言AI 页点去别处，AI 栏跟着收起；
- 「返回」从明言AI 页回去先把工作区露出来；
- 首页会话框的交接：发出去 = 空串；带附件只放进对话不替人发；展开 = 去明言AI 页、不发；
- 建窗口不碰任何一页的 refresh（资源页那里有补 LS 号的写库）；
- 2026-09-28 铁律 12「界面上不写提示」：壳层自己的字只有名字、数据与结果（标题栏那几颗键、页签的悬停、
  开窗的结果、快速跳转的页面条目、退出确认框的标题）。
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
    assert abs(ps.work_width(win) - win.chat_width()) <= 4, (ps.work_width(win), win.chat_width())
    assert ps.host_mode(win._chat) == "panel"                       # noqa: SLF001
    win.hide_ai_panel()
    assert win.chat_mode() == "closed" and win.is_workspace_open()


def test_the_ai_nav_item_fills_the_workspace(win) -> None:
    said = win._go("chat")                                        # noqa: SLF001
    _app.processEvents()
    assert "对话" in said
    assert win.is_chat_page() and not win.is_workspace_open()
    assert win._sidebar.current() == "chat"                       # noqa: SLF001
    assert ps.host_mode(win._chat) == "page"                        # noqa: SLF001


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
    assert ps.work_width(win) >= 560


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


def test_home_submit_with_files_puts_them_in_and_sends(win, monkeypatch) -> None:
    """带附件照样发（2026-12-13 用户：放文件同 Claude Code，放进去就读、不要人确认）：先放附件、再发那句话，不只填进输入框。"""
    order, prefilled = [], []
    monkeypatch.setattr(win._chat, "offer_files", lambda paths: order.append(("offer", list(paths))))  # noqa: SLF001
    monkeypatch.setattr(win._chat, "prefill_input", prefilled.append)                                  # noqa: SLF001
    monkeypatch.setattr(win._chat, "submit", lambda text, **k: order.append(("send", text)) or "")     # noqa: SLF001
    assert win.submit_to_ai("看看这份料单", ["D:/x/料单.xls"]) == ""
    assert order == [("offer", ["D:/x/料单.xls"]), ("send", "看看这份料单")] and prefilled == []
    order.clear()
    assert win.submit_to_ai("", ["D:/x/图纸.dwg"]) == ""                   # 只有附件：放进去，不发空话
    assert order == [("offer", ["D:/x/图纸.dwg"])]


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
    win._go("deliver")                                            # noqa: SLF001
    assert win._sidebar.current() == "orders", "交付收进了资源，侧栏亮资源"   # noqa: SLF001
    win._go("pricing")                                            # noqa: SLF001
    assert win._sidebar.current() == "pricing", "报价 2026-10-21 起是侧栏上自己的一项"   # noqa: SLF001
    win._go("dict")                                               # noqa: SLF001
    assert win._sidebar.current() == "kb"                         # noqa: SLF001


def test_the_sidebar_still_has_the_knowledge_item_although_kb_is_only_an_alias(win) -> None:
    """2026-10-11 0.15.0 发出去才被用户看见：10-09 删掉 kb 页后它只是落到 dict 的别名，侧栏按页表筛项，
    「知识库」整项没建出来（侧栏九项只剩八项）。别名的目标页在，这一项就得在，点它落到 dict 页、亮「知识库」。"""
    from PySide6.QtWidgets import QAbstractButton

    names = {b.accessibleName() or b.text() for b in win._sidebar.findChildren(QAbstractButton)}   # noqa: SLF001
    assert "知识库" in names, sorted(names)
    win._sidebar.nav_requested.emit("kb")                         # noqa: SLF001
    _app.processEvents()
    assert win.current_page_key() == "dict"
    assert win._sidebar.current() == "kb"                         # noqa: SLF001


def test_ctrl_k_opens_the_quick_switcher(win) -> None:
    win._exec_dialogs = False                                     # noqa: SLF001
    win._switch_shortcut.activated.emit()                         # noqa: SLF001
    dlg = win._last_switcher                                      # noqa: SLF001
    assert dlg is not None
    titles = ps.visible_titles(dlg)
    assert any("资源" in t for t in titles) and any("报价" in t for t in titles), titles


def test_window_title_and_minimum_width(win) -> None:
    from bll.version import APP_TITLE
    from bll.widgets.theme import T

    assert win.windowTitle() == APP_TITLE
    assert win.minimumWidth() >= T.sider_width + T.px(600 + 320)


# ---------------------------------------------------------------- 铁律 12：壳层自己的字

def test_the_title_band_keys_carry_only_their_names(win) -> None:
    """标题栏左边那一截：「开窗」「明言AI」两颗图标键悬停就是名字；灰着（明言AI 占满工作区时的「开窗」）**不说为什么**。
    「返回」2026-10-12 起是工作区右下角的圆钮，只有图形，悬停就是名字「返回」。"""
    from bll.version import AI_NAME

    head = win._content_header                                   # noqa: SLF001
    assert head._window_btn.toolTip() == head._window_btn.accessibleName() == "开窗"  # noqa: SLF001
    assert head._chat_btn.toolTip() == head._chat_btn.accessibleName() == AI_NAME      # noqa: SLF001
    assert win._back_fab.toolTip() == win._back_fab.accessibleName() == "返回"  # noqa: SLF001
    win.show_chat_page(focus=False)
    _app.processEvents()
    assert not head._window_btn.isEnabled()                      # noqa: SLF001
    assert head._window_btn.toolTip() == "开窗", "灰着不说为什么（原先「明言AI 不单独开窗」）"  # noqa: SLF001
    assert head._chat_btn.isChecked() and head._chat_btn.toolTip() == AI_NAME  # noqa: SLF001
    win.show_workspace()


def test_tab_tooltips_are_only_the_titles_even_for_a_windowed_page(win) -> None:
    """页签的悬停只是标题（原先「切到「X」」「…开在单独的窗口里，点它把那扇窗提到前面」）；
    开窗的结果只说结果（原先后面接「可以和主窗口并排摆着用；关掉那扇窗它就回到主窗口」）。"""
    win._go("orders")                                            # noqa: SLF001
    said = win.open_in_window("orders")
    try:
        assert said == "已把「资源」开到单独的窗口", said
        strip = win._content_header.tab_strip()                  # noqa: SLF001
        for key in ps.open_tabs(win):
            btn = strip.tab_button(key)
            assert btn.toolTip() == btn.title() == btn.accessibleName(), (key, btn.toolTip())
        assert win.open_in_window("chat") == "明言AI 不单独开窗"
    finally:
        win._windows["orders"].close()                           # noqa: SLF001
        _app.processEvents()


def test_switcher_page_entries_have_no_where_to_find_it_subtitle() -> None:
    """快速跳转的「页面」条目下面不再挂「在「资源」里」这类指路的副标题（格子留着、一律空）。"""
    from activity.main_window import _SWITCHER_PAGES
    from bll.search.quick import match_pages

    assert all(len(row) == 4 and row[3] == "" for row in _SWITCHER_PAGES), _SWITCHER_PAGES
    hits = match_pages("报价", _SWITCHER_PAGES)
    assert hits and all(not h.subtitle for h in hits if h.page == "pricing"), hits


def test_the_exit_question_is_titled_with_its_name(win, monkeypatch) -> None:
    """退出确认框：标题就是这件事的名字「退出」（原先「提示」），正文是问题本身。"""
    from ui.widgets import confirm_dialog

    seen = []
    monkeypatch.setattr(confirm_dialog, "ask",
                        lambda parent, title, body, **kw: seen.append((title, body)) or False)
    win._confirm_exit()                                          # noqa: SLF001
    assert seen and seen[0][0] == "退出", seen
    assert seen[0][1].endswith("是否确认退出软件？"), seen
    assert not win.isHidden(), "取消了就不许关"
