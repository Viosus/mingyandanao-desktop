"""P4 改版（得到式外壳）对抗式复核里「外壳 / 对话」这一组的修正（2026-09-24）。

每一条用例都对着复核清单上的一个编号，**没修之前会红**：
- #11 回答途中点「新建对话」/ 换会话：原先把正在写的那条回答删了，收尾时撞上已释放的控件，
  输入框一直只读、「停止」一直亮着；
- #12 把眼前这一页开到单独窗口：主窗口落在一页从没进过门的邻居上；
- #13 「返回」漏了 `_go` 的两步（还浮层借走的控件、借之前占满工作区的对话降成收起）；
- #14 对话页自己发的跳转（功能栏、「打开合同表单」）把对话整个收掉了；
- #16 从明言AI 页按 Alt+左，跳过了底下那一页；
- #17 关主窗口时单独开着的页面窗口还开着，进程不退；
- #19 去一页开在单独窗口里的页面，把人最大化的那扇窗弄回普通大小；
- #20 首页开在单独窗口里时，发出去 / 展开 / 问 AI 不把主窗口拉到眼前；
- #3 / #15 首页带附件发送、「展开」时对话接不住（正在回答、框里有半句），话被静默丢掉；
- #25 窄 AI 栏里示例问题被裁掉；#29 关窗时收养来的查询线程只等 3 秒；
- #42 每次 resize 都现读 ui.yaml；#44 空对话引导说了一句在明言AI 页上不成立的话。
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QThread  # noqa: E402
from PySide6.QtGui import QResizeEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

_app = QApplication.instance() or QApplication([])


class _FakeWorker:
    """假装一轮回答正在跑（只要壳层与对话页会碰到的那几样）。"""

    state = None

    def isRunning(self) -> bool:  # noqa: N802 - 照 QThread 的名字
        return False

    def requestInterruption(self) -> None:  # noqa: N802
        pass

    def wait(self, *_a) -> bool:
        return True


@pytest.fixture
def win():
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _app.processEvents()
    yield w
    chat = w._chat                                                  # noqa: SLF001
    if chat._worker is not None:                                    # noqa: SLF001
        chat._on_worker_finished()                                  # noqa: SLF001
    w.close()


def _flush_deletes() -> None:
    """把 deleteLater 排着的删除当场做掉（离屏测试里没有事件循环替我们做）。"""
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    _app.processEvents()


def _answering(chat, first_piece: str = "正在回答的半句"):
    """让对话页进入「正在回答」：假 worker、忙态、已经写出来一段。返回那条回答的块。"""
    chat._worker = _FakeWorker()                                    # noqa: SLF001
    chat._set_busy(True)                                            # noqa: SLF001
    chat._on_chunk(first_piece)                                     # noqa: SLF001
    chat._flush_chunks()                                            # noqa: SLF001
    return chat._current_block                                      # noqa: SLF001


# ---------------------------------------------------------------- #11 回答途中换会话


def test_new_chat_is_refused_while_the_ai_is_answering(win) -> None:
    chat = win._chat                                                # noqa: SLF001
    win.open_ai_panel(focus=False)
    _app.processEvents()
    sid = chat._session_id                                          # noqa: SLF001
    assert sid is not None
    block = _answering(chat)

    chat._header._new_btn.click()                                   # noqa: SLF001 - 面板头「新建对话」
    _flush_deletes()
    assert chat._session_id == sid, "回答途中不许换到新对话"            # noqa: SLF001
    assert chat._current_block is block                             # noqa: SLF001
    assert block.parentWidget() is not None, "正在写的那条回答被删了"
    assert block.text() == "正在回答的半句"
    assert "正在回答" in chat._hint.text() and "新对话" in chat._hint.text()  # noqa: SLF001
    # 侧栏那颗「开始新会话」走的是 _new_session，一样拦
    chat._new_session()                                             # noqa: SLF001
    assert chat._session_id == sid                                  # noqa: SLF001

    chat._on_worker_finished()                                      # noqa: SLF001
    assert not chat._input.isReadOnly(), "收尾之后输入框要解锁"        # noqa: SLF001
    assert chat._stop_btn.isHidden()                                # noqa: SLF001
    # 不忙了就照常开
    assert chat.new_session() == ""
    assert chat._session_id != sid                                  # noqa: SLF001


def test_switching_sessions_is_refused_while_answering_and_the_row_goes_back(win) -> None:
    from PySide6.QtCore import Qt

    chat = win._chat                                                # noqa: SLF001
    win.open_ai_panel(focus=False)
    _app.processEvents()
    sid = chat._session_id                                          # noqa: SLF001
    other = chat._service.create_session()                          # noqa: SLF001
    chat._reload_sessions(select_id=sid)                            # noqa: SLF001
    block = _answering(chat)

    lst = chat._session_list                                        # noqa: SLF001
    item = next(lst.item(i) for i in range(lst.count())
                if lst.item(i).data(Qt.ItemDataRole.UserRole) == other)
    lst.setCurrentItem(item)
    chat._on_session_clicked(item)                                  # noqa: SLF001
    _flush_deletes()
    assert chat._session_id == sid                                  # noqa: SLF001
    assert block.text() == "正在回答的半句"
    assert lst.currentItem().data(Qt.ItemDataRole.UserRole) == sid, "列表高亮要挪回正在回答的那一个"
    assert "正在回答" in chat._hint.text()                           # noqa: SLF001


def test_deleting_another_session_while_answering_does_not_reopen_the_stream(win) -> None:
    """右键删掉别的会话会重载列表：回答途中只刷列表、不重开会话（重开会清掉正在写的回答）。"""
    chat = win._chat                                                # noqa: SLF001
    win.open_ai_panel(focus=False)
    _app.processEvents()
    chat._service.create_session()                                  # noqa: SLF001 - 列表里多一个，重载时排在最前
    block = _answering(chat)
    chat._reload_sessions()                                         # noqa: SLF001
    _flush_deletes()
    assert chat._current_block is block                             # noqa: SLF001
    # 碰一下 C++ 那一侧：块被清掉的话这里就抛「Internal C++ object already deleted」
    assert block.parentWidget() is not None, "正在写的那条回答被清出了消息区"
    assert block.text() == "正在回答的半句"


def test_opening_a_session_drops_the_stale_stream_pointers(win) -> None:
    """换会话清消息区时，指着被清掉那条回答的引用、攒着的分片、计时器一并放掉。"""
    chat = win._chat                                                # noqa: SLF001
    win.open_ai_panel(focus=False)
    _app.processEvents()
    _answering(chat, "上一个会话的回答")
    chat._on_chunk("还没写进去的一段")                                  # noqa: SLF001
    assert chat._flush_timer.isActive()                             # noqa: SLF001

    chat._open_session(chat._service.create_session())              # noqa: SLF001
    _flush_deletes()
    assert chat._current_block is None                              # noqa: SLF001
    assert chat._chunk_buffer == []                                 # noqa: SLF001
    assert not chat._flush_timer.isActive()                         # noqa: SLF001
    chat._on_worker_finished()                                      # noqa: SLF001 - 原先这里撞上已释放的控件抛异常
    assert not chat._input.isReadOnly()                             # noqa: SLF001
    assert chat._stop_btn.isHidden()                                # noqa: SLF001


# ---------------------------------------------------------------- #3 / #15 首页交接


def test_home_send_with_files_keeps_everything_when_the_chat_has_a_draft(win, monkeypatch) -> None:
    chat = win._chat                                                # noqa: SLF001
    offered = []
    monkeypatch.setattr(chat, "offer_files", lambda paths: offered.append(list(paths)))
    win.open_ai_panel(focus=False)
    _app.processEvents()
    chat._input.setPlainText("聊天框里没发的半句")                      # noqa: SLF001

    said = win.submit_to_ai("看看这份料单", ["D:/x/料单.xls"])
    assert "没发的半句" in said, "接不住就要回原因，首页才不清框"
    assert offered == [], "接不住就一样都不放，免得再发一次多出一套附件卡"
    assert chat._input.toPlainText() == "聊天框里没发的半句"          # noqa: SLF001
    assert "没发的半句" in win._footer._alarm_text.text()            # noqa: SLF001


def test_home_send_with_files_is_refused_while_the_ai_is_answering(win, monkeypatch) -> None:
    chat = win._chat                                                # noqa: SLF001
    offered = []
    monkeypatch.setattr(chat, "offer_files", lambda paths: offered.append(list(paths)))
    win.open_ai_panel(focus=False)
    _app.processEvents()
    chat._worker = _FakeWorker()                                    # noqa: SLF001

    said = win.submit_to_ai("再看看这份", ["D:/x/a.xls"])
    assert "正在回答" in said and offered == []
    assert chat._input.toPlainText() == ""                          # noqa: SLF001
    # 只有附件、没有话：放附件卡碰不到输入框，照常放
    assert win.submit_to_ai("", ["D:/x/a.xls"]) == ""
    assert offered == [["D:/x/a.xls"]]


def test_expand_returns_the_reason_and_keeps_the_draft(win) -> None:
    chat = win._chat                                                # noqa: SLF001
    win.open_ai_panel(focus=False)
    _app.processEvents()
    chat._input.setPlainText("半句没发的话")                          # noqa: SLF001
    win.hide_ai_panel()

    said = win.expand_to_ai("接着写")
    assert isinstance(said, str) and "没发的半句" in said
    assert chat._input.toPlainText() == "半句没发的话", "人自己那半句不许被覆盖"   # noqa: SLF001
    assert not win.is_chat_page(), "没带过去就别离开首页（话还留在首页框里）"
    assert win.current_page_key() == "home"
    assert win.chat_mode() == "panel", "右边打开，人看得见那半句"
    assert "没发的半句" in win._footer.status_text                   # noqa: SLF001

    chat._input.clear()                                             # noqa: SLF001
    assert win.expand_to_ai("接着写") == ""
    assert win.is_chat_page() and chat._input.toPlainText() == "接着写"   # noqa: SLF001


def test_expand_is_refused_while_the_ai_is_answering(win) -> None:
    chat = win._chat                                                # noqa: SLF001
    win.open_ai_panel(focus=False)
    _app.processEvents()
    chat._worker = _FakeWorker()                                    # noqa: SLF001
    said = win.expand_to_ai("接着写")
    assert "正在回答" in said
    assert chat._input.toPlainText() == ""                          # noqa: SLF001


def test_submit_and_the_handoffs_share_one_refusal_wording(win) -> None:
    """三条路说同一句话：判据只在 ChatActivity.refusal_reason 一处。"""
    chat = win._chat                                                # noqa: SLF001
    win.open_ai_panel(focus=False)
    _app.processEvents()
    chat._worker = _FakeWorker()                                    # noqa: SLF001
    assert chat.submit("问一句") == chat.refusal_reason() == \
        "明言AI 正在回答上一个问题，等它说完或先点输入框旁边的「停止」图标再发。"
    chat._worker = None                                             # noqa: SLF001
    chat._input.setPlainText("半句")                                 # noqa: SLF001
    assert chat.submit("问一句") == chat.refusal_reason() == \
        "对话框里还有你没发的半句，先处理掉再从这里发。"


# ---------------------------------------------------------------- #12 眼前这一页开到单独窗口


def test_opening_the_current_page_in_a_window_lands_on_an_entered_page(win, monkeypatch) -> None:
    from activity.home_activity import HomeActivity

    entered = []
    monkeypatch.setattr(HomeActivity, "on_enter",
                        lambda self, params=None: entered.append("home") or "")
    win._go("check")                                                # noqa: SLF001
    history = list(win._history)                                    # noqa: SLF001

    win._content_header.window_requested.emit()                     # noqa: SLF001 - 内容区顶上的「开窗」
    try:
        assert win.windowed_pages() == ["check"]
        assert win.current_page_key() == "home", "主窗口要落在首页，不是栈里随便一个邻居"
        assert entered == ["home"], "落脚页要正经进门（on_enter）"
        assert win._sidebar.current() == "home"                     # noqa: SLF001
        assert win._history == history, "不许把一页没进过门的邻居压进历史"   # noqa: SLF001
    finally:
        for w in list(win._windows.values()):                       # noqa: SLF001
            w.close()


def test_opening_the_start_page_itself_lands_on_orders(win, monkeypatch) -> None:
    from activity.orders_activity import OrdersActivity

    entered = []
    monkeypatch.setattr(OrdersActivity, "on_enter",
                        lambda self, params=None: entered.append("orders") or "")
    assert win.current_page_key() == "home"
    win.open_in_window("home")
    try:
        assert win.current_page_key() == "orders" and entered == ["orders"]
    finally:
        for w in list(win._windows.values()):                       # noqa: SLF001
            w.close()


def test_back_skips_a_history_entry_that_is_the_page_already_in_front(win, monkeypatch) -> None:
    """先 A 再 B，B 拎进单独窗口、主窗口落回 A：历史末尾就是 A，「返回」不许原地再进一次 A。"""
    from activity.home_activity import HomeActivity

    monkeypatch.setattr(HomeActivity, "on_enter", lambda self, params=None: "")
    win._go("check")                                                # noqa: SLF001
    win.open_in_window("check")
    try:
        assert win.current_page_key() == "home"
        assert win.go_back() is False
    finally:
        for w in list(win._windows.values()):                       # noqa: SLF001
            w.close()


# ---------------------------------------------------------------- #13 「返回」与 _go 同一份切栈


def test_back_returns_the_widgets_the_eye_dock_borrowed(win) -> None:
    win._go("format")                                               # noqa: SLF001
    win._go("check")                                                # noqa: SLF001
    win._dock.open_for("format", win._eye)                          # noqa: SLF001
    assert win._dock.current_key() == "format"                      # noqa: SLF001
    assert win.go_back()
    assert win.current_page_key() == "format"
    assert win._dock.current_key() == "", "回到一页缺了几块的页面上"      # noqa: SLF001


def test_back_from_a_chat_docked_off_the_ai_page_does_not_recover_the_page(win) -> None:
    win._go("orders")                                               # noqa: SLF001
    win._go("format")                                               # noqa: SLF001
    win._go("chat")                                                 # noqa: SLF001
    assert win.is_chat_page()
    # 对话借进眼睛的小窗。2026-09-25（P7）起主窗口摆在桌面上时「明言AI」那个泡开的是窗里右半边，
    # 借进小窗走的是眼睛右键的「打开小对话框」（它字面上就是小窗）
    win._on_eye_menu("chat")                                        # noqa: SLF001
    assert win.chat_mode() == "dock" and win._chat_docked_mode == "page"   # noqa: SLF001

    assert win.go_back()
    assert win.current_page_key() == "orders"
    win._dock.close_dock()                                          # noqa: SLF001
    assert win.is_workspace_open(), "浮窗一收，对话又把人刚回到的那一页整个盖住了"
    assert win.chat_mode() == "closed"


def test_go_and_go_back_share_one_switch_helper() -> None:
    """两条路各写一份迟早走岔：切栈只在 `_switch_stack` 一处。"""
    import inspect

    from activity.main_window import MainWindow

    go = inspect.getsource(MainWindow._go)                          # noqa: SLF001
    back = inspect.getsource(MainWindow.go_back)
    assert "_switch_stack(" in go and "_switch_stack(" in back
    assert "setCurrentWidget" not in go and "setCurrentWidget" not in back


# ---------------------------------------------------------------- #14 对话页自己发的跳转


def test_navigation_from_inside_the_chat_keeps_the_chat_on_the_right(win) -> None:
    win._go("check")                                                # noqa: SLF001
    win._go("chat")                                                 # noqa: SLF001
    assert win.chat_mode() == "page"
    win._chat.navigate.emit("format", None)                         # noqa: SLF001 - 「打开合同表单」那一类
    assert win.current_page_key() == "format"
    assert win.chat_mode() == "panel", "人正跟 AI 说着话，对话要留在右边"

    win._go("chat")                                                 # noqa: SLF001
    win._chat._side_panel.navigate.emit("check", {})                # noqa: SLF001 - 功能栏
    assert win.current_page_key() == "check"
    assert win.chat_mode() == "panel"


def test_other_pages_navigation_still_goes_the_generic_way(win) -> None:
    """别的页面发的跳转不变：从明言AI 页之外来的，照旧不替人开 AI 栏。"""
    win._go("orders")                                               # noqa: SLF001
    win._pages["orders"].navigate.emit("check", None)               # noqa: SLF001
    assert win.current_page_key() == "check"
    assert win.chat_mode() == "closed"


# ---------------------------------------------------------------- #16 从明言AI 页返回


def test_back_from_the_ai_page_reveals_the_page_underneath(win) -> None:
    win._go("orders")                                               # noqa: SLF001
    win._go("format")                                               # noqa: SLF001
    win._go("chat")                                                 # noqa: SLF001
    history = list(win._history)                                    # noqa: SLF001
    assert win.go_back()
    assert win.is_workspace_open() and not win.is_chat_open()
    assert win.current_page_key() == "format", "人是从整理页来的，不许跳过它"
    assert win._history == history, "只是把底下那一页露出来，不弹历史"      # noqa: SLF001


def test_back_from_the_ai_page_takes_back_what_the_dock_borrowed(win) -> None:
    """明言AI 页占满时泡借走了底下那一页的控件：返回露出来的那一页不许缺几块（复核 #16 补）。"""
    win._go("format")                                               # noqa: SLF001
    win._go("chat")                                                 # noqa: SLF001
    win._on_bubble_picked("format")                                 # noqa: SLF001
    assert win._dock.current_key() == "format"                      # noqa: SLF001
    assert win.go_back()
    assert win.current_page_key() == "format" and win.is_workspace_open()
    assert win._dock.current_key() == "", "浮层还借着这一页的控件"      # noqa: SLF001


def test_back_from_the_ai_page_works_without_history(win) -> None:
    win._go("chat")                                                 # noqa: SLF001
    assert win._history == []                                       # noqa: SLF001
    win._back_shortcut.activated.emit()                             # noqa: SLF001 - Alt+左
    assert win.is_workspace_open() and win.current_page_key() == "home"


# ---------------------------------------------------------------- #17 关主窗口


def test_closing_the_main_window_closes_the_page_windows(win) -> None:
    win.open_in_window("format")
    win.open_in_window("check")
    wins = list(win._windows.values())                              # noqa: SLF001
    win._arm_sweep_timer()                                          # noqa: SLF001
    timer = win._sweep_timer                                        # noqa: SLF001
    assert timer.isActive()

    win.close()
    assert win.windowed_pages() == []
    assert all(w.isHidden() for w in wins), "单独开着的窗还在，进程退不了"
    assert win._stack.indexOf(win._pages["format"]) >= 0, "页面要还回主窗口"  # noqa: SLF001
    assert not timer.isActive(), "周期补传的计时器要停"


# ---------------------------------------------------------------- #19 别把最大化的单独窗口弄小


def test_going_to_a_windowed_page_keeps_it_maximized(win) -> None:
    win.open_in_window("format")
    pw = win._windows["format"]                                     # noqa: SLF001
    try:
        pw.showMaximized()
        _app.processEvents()
        assert pw.isMaximized()
        win._go("format")                                           # noqa: SLF001
        assert pw.isMaximized(), "人自己最大化的窗被弄回了普通大小"
        win.open_in_window("format")
        assert pw.isMaximized()
        # 最小化着就拉回来，而且回到最小化之前的最大化
        pw.showMinimized()
        _app.processEvents()
        win._go("format")                                           # noqa: SLF001
        assert not pw.isMinimized() and pw.isMaximized()
    finally:
        pw.close()


# ---------------------------------------------------------------- #20 首页在单独窗口里


def test_home_in_its_own_window_brings_the_main_window_forward(win, monkeypatch) -> None:
    from activity.orders_activity import OrdersActivity

    monkeypatch.setattr(OrdersActivity, "on_enter", lambda self, params=None: "")
    chat = win._chat                                                # noqa: SLF001
    monkeypatch.setattr(chat, "submit", lambda text, **kw: "")
    win.open_in_window("home")
    try:
        win.showMinimized()
        _app.processEvents()
        assert win.isMinimized()
        assert win.submit_to_ai("你好") == ""
        assert not win.isMinimized(), "发出去了，回答却在最小化着的主窗口里流"

        win.showMinimized()
        _app.processEvents()
        assert win.expand_to_ai("接着写") == ""
        assert not win.isMinimized()

        chat._input.clear()                                         # noqa: SLF001
        win.showMinimized()
        _app.processEvents()
        win._ask_ai("问一句")                                        # noqa: SLF001
        assert not win.isMinimized()
    finally:
        for w in list(win._windows.values()):                       # noqa: SLF001
            w.close()


# ---------------------------------------------------------------- #29 收养来的查询线程


class _StuckQuery(QThread):
    """卡在一次连库上的查询：不看中断标志，要跑满这么久才停。"""

    def run(self) -> None:  # noqa: D102
        time.sleep(0.5)


def test_closing_waits_for_adopted_workers_past_the_short_deadline(win) -> None:
    worker = _StuckQuery()
    worker.start()
    win._adopted_workers.append(worker)                             # noqa: SLF001
    win._CLOSE_WAIT_MS = 30                                         # noqa: SLF001 - AI 与补传线程的短时限
    try:
        win.close()
        assert not worker.isRunning(), "还在跑的 QThread 被丢下，进程退出时 Qt 会 qFatal"
    finally:
        worker.wait()


def test_the_adopted_list_drops_workers_that_already_finished(win) -> None:
    done = _StuckQuery()
    done.start()
    done.wait()
    win._adopted_workers.append(done)                               # noqa: SLF001
    assert win._still_running(done) is False                        # noqa: SLF001

    class _Gone:
        def isRunning(self) -> bool:  # noqa: N802
            raise RuntimeError("Internal C++ object already deleted")

    assert win._still_running(_Gone()) is False                     # noqa: SLF001


# ---------------------------------------------------------------- #42 resize 不读盘


def test_resize_does_not_reread_the_ui_config(win, monkeypatch) -> None:
    reads = []
    real = win._sidebar_setting                                     # noqa: SLF001
    monkeypatch.setattr(win, "_sidebar_setting", lambda key: reads.append(key) or real(key))
    for width in (1300, 1250, 1500):
        win.resize(width, 900)
        _app.processEvents()
    win.resizeEvent(QResizeEvent(win.size(), win.size()))
    assert "autofold_below" not in reads, "每个 resize 事件都现读了一遍 ui.yaml"

    # 记下的数照样管用
    win._autofold_below = 99999                                     # noqa: SLF001
    win.resizeEvent(QResizeEvent(win.size(), win.size()))
    assert win._sidebar.is_rail()                                   # noqa: SLF001


def test_reloading_the_ui_config_rereads_the_autofold_width(win, monkeypatch) -> None:
    monkeypatch.setattr(win, "_sidebar_setting",
                        lambda key: 99999 if key == "autofold_below" else False)
    win.refresh_theme()
    assert win._autofold_below == 99999                             # noqa: SLF001
    assert win._sidebar.is_rail()                                   # noqa: SLF001


# ---------------------------------------------------------------- #25 / #44 空对话引导


def test_example_chips_wrap_instead_of_being_clipped() -> None:
    from ui.widgets.chat_bubbles import EXAMPLE_QUESTIONS, EmptyHint

    hint = EmptyHint()
    got = []
    hint.picked.connect(got.append)
    widest = max(c.sizeHint().width() for c in hint.chips)
    narrow = max(140, widest // 2)
    assert hint.minimumSizeHint().width() <= narrow, "最窄的 AI 栏里整张引导被最长那颗撑宽了"

    hint.resize(narrow, hint.heightForWidth(narrow))
    hint.show()
    _app.processEvents()
    for chip in hint.chips:
        assert chip.objectName() == "suggestChip"
        assert chip.geometry().right() < hint.width(), "问题的后半句被裁掉了"
    assert any("\n" in c.text() for c in hint.chips), "窄了就该折行"
    # 折行只是摆法：字一个不少，点了发出去的是原句
    assert [c.text().replace("\n", "") for c in hint.chips] == list(EXAMPLE_QUESTIONS)
    hint.chips[0].click()
    assert got == [EXAMPLE_QUESTIONS[0]]

    # 宽了就回到一行
    wide = widest + 40
    hint.resize(wide, hint.heightForWidth(wide))
    _app.processEvents()
    assert not any("\n" in c.text() for c in hint.chips)
    hint.close()


def test_example_chips_fit_the_narrowest_ai_panel(win) -> None:
    chat = win._chat                                                # noqa: SLF001
    win.open_ai_panel(focus=False)
    _app.processEvents()
    hint = chat._empty_hint                                         # noqa: SLF001
    assert hint is not None, "空会话该摆引导"
    total = sum(win._split.sizes())                                 # noqa: SLF001
    win._split.setSizes([total - 320, 320])                         # noqa: SLF001 - 拖到最窄
    _app.processEvents()
    _app.processEvents()
    viewport = chat._scroll.viewport()                              # noqa: SLF001
    for chip in hint.chips:
        right = chip.mapTo(viewport, chip.rect().topRight()).x()
        assert right < viewport.width(), (right, viewport.width())


def test_empty_hint_does_not_promise_the_ai_stays_on_sidebar_clicks() -> None:
    from ui.widgets.chat_bubbles import EmptyHint

    hint = EmptyHint()
    tails = [lb.text() for lb in hint.findChildren(QLabel) if lb.property("class") == "emptyTail"]
    assert len(tails) == 1
    tail = tails[0]
    assert "点左边的导航" not in tail, "在明言AI 页上点侧栏，AI 栏是跟着收起的"
    assert "吩咐我" in tail and "我留在右边" in tail
