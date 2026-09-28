"""AI 收件箱：2026-09-28 对抗式复核（界面与调度那一路）确认的问题，逐条锁住（离屏）。

复核代理每条都用探针真跑过：原先的离屏用例全绿，而这些情形下是错的。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from activity import inbox_board  # noqa: E402
from bll.inbox import service  # noqa: E402
from bll.widgets import card_text as ct  # noqa: E402
from tests.inbox_builders import add_order  # noqa: E402
from tests.test_inbox_resources_offscreen import page  # noqa: E402,F401 - 同一个页面夹具
from ui.widgets.inbox_panel import InboxAnswerDialog, InboxPanel  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _db_down(monkeypatch):
    from bll.store import db as db_mod

    def boom(p=None):
        raise OSError("打不开数据库（测试）")
    monkeypatch.setattr(db_mod, "connect", boom)


# ---------------------------------------------------------------- 1 连库失败时进文件夹

def test_entering_a_folder_while_the_db_is_down_does_not_show_the_previous_order(page, monkeypatch):
    a, b = page.ids["A"], page.ids["B"]
    page.refresh()
    page.enter_folder(b)
    assert page._inbox_panel.result().order_id == b                 # noqa: SLF001
    page.leave_folder()
    from bll.store import db as db_mod

    real = db_mod.connect
    _db_down(monkeypatch)
    page._folder_key = a                                            # noqa: SLF001 - 模拟连库失败时进了 A
    page._inbox_enter(a)                                            # noqa: SLF001
    shown = page._inbox_panel.result()                              # noqa: SLF001
    assert shown is None or shown.order_id == a
    monkeypatch.setattr(db_mod, "connect", real)
    # 页签上摆的若不是这一单，补答拒写
    page._inbox_panel._result = page.inbox_board.result(b)          # noqa: SLF001
    page._inbox_fill("salesman", "张三")                             # noqa: SLF001
    assert "页签上摆的不是这一单" in page._hint.text()                 # noqa: SLF001
    from bll.inbox import answers

    conn = real()
    assert answers.load(conn, a) == {}
    conn.close()


# ---------------------------------------------------------------- 2 关窗之后不再起线程

def test_no_thread_after_shutdown(page, monkeypatch):
    monkeypatch.setattr(inbox_board, "SYNC", False)
    board = page.inbox_board
    board.shutdown()
    board.scan([page.ids["A"]])
    board.recheck(page.ids["A"])
    page._after_import("导入完了", True)                              # noqa: SLF001 - 排在队里的导入回调
    assert not board.is_busy()


# ---------------------------------------------------------------- 3 人点的一单让路；补答当场看得见

class _FakeWorker:
    def __init__(self):
        self.yielded = False
        self.remaining: list[int] = []
        self._old: set[int] = set()

    def request_yield(self):
        self.yielded = True

    def request_stop(self):
        pass

    def isRunning(self):  # noqa: N802
        return False

    def deleteLater(self):  # noqa: N802
        pass


def test_recheck_while_busy_asks_the_round_to_yield_and_requeues_the_rest(page):
    board = page.inbox_board
    fake = _FakeWorker()
    board._worker = fake                                            # noqa: SLF001
    board.recheck(page.ids["A"])
    assert fake.yielded and board._queue[0] == page.ids["A"]        # noqa: SLF001
    fake.remaining = [page.ids["B"]]
    started = []
    board._start_next = lambda: started.append(list(board._queue))  # noqa: SLF001
    board._on_finished()                                            # noqa: SLF001
    assert started and started[0] == [page.ids["A"], page.ids["B"]]
    assert page.ids["B"] in board._queue_force                      # noqa: SLF001


def test_an_answer_shows_up_immediately_even_while_a_round_is_running(page):
    page.refresh()
    page.enter_folder(page.ids["A"])
    page.inbox_board._worker = _FakeWorker()                        # noqa: SLF001 - 后台正跑着一轮
    page._inbox_panel.fill_requested.emit("salesman", "张三")        # noqa: SLF001
    assert page._inbox_panel.row_for("salesman").text(1) == "张三"   # noqa: SLF001
    page.inbox_board._worker = None                                 # noqa: SLF001


# ---------------------------------------------------------------- 4 一单出错不拖垮整轮；一时没成的排最后

def test_one_failing_order_does_not_sink_the_round(page, monkeypatch):
    a, b = page.ids["A"], page.ids["B"]
    real = service.evaluate

    def flaky(conn, oid, **kw):
        if oid == a:
            raise TypeError("坏数据（测试）")
        return real(conn, oid, **kw)
    monkeypatch.setattr(service, "evaluate", flaky)
    page.refresh()
    assert page.inbox_board.chip(b)[0]
    assert page.inbox_board.ai_said(a) == "这一单这次没核对成"


def test_retry_marked_orders_go_last(monkeypatch):
    order = []

    class W(inbox_board.InboxWorker):
        def _one(self, conn, oid, *a):
            order.append(oid)
            return False
    monkeypatch.setattr(service, "fingerprints", lambda conn, ids, extra="": ({i: "new" for i in ids}, {}))
    from bll.store import db

    conn = db.connect()
    w = W([1, 2, 3], known={1: "old|retry", 2: "old", 3: "old"})
    w._work(conn)                                                   # noqa: SLF001
    conn.close()
    assert order == [2, 3, 1]


# ---------------------------------------------------------------- 5 第一轮就没核对成：页签能重试

def test_first_failure_leaves_a_retry_button(page):
    page.refresh()
    page._folder_key = page.ids["A"]                                # noqa: SLF001
    page.inbox_board._results.clear()                               # noqa: SLF001
    page._on_inbox_failed("打不开数据库")                              # noqa: SLF001
    panel = page._inbox_panel                                       # noqa: SLF001
    assert panel.summary_text() == "没核对成：打不开数据库"
    assert panel._recheck_btn.isEnabled()                           # noqa: SLF001


# ---------------------------------------------------------------- 6 换库之后卡片重摆

def test_switching_database_redraws_every_card(page, monkeypatch):
    page.refresh()
    a = page.ids["A"]
    assert page._folder_model.item(page._folder_model.row_of_key(a)).status   # noqa: SLF001
    monkeypatch.setattr(inbox_board, "db_key", lambda: "another-database")
    monkeypatch.setattr(inbox_board, "AUTO", False)                 # 只看换库那一下，不让它重算
    page.inbox_board._ensure_loaded()                               # noqa: SLF001
    assert page._folder_model.item(page._folder_model.row_of_key(a)).status == ""   # noqa: SLF001


# ---------------------------------------------------------------- 7 范围视图之后、连库失败时进文件夹：页签亮出来

def test_inbox_tab_is_visible_after_scope_view_even_if_the_db_hiccups(page, monkeypatch):
    from activity.orders_activity import _FOLDER_TABS

    page.refresh()
    page.enter_scope_view()
    _db_down(monkeypatch)
    page._folder_key = page.ids["A"]                                # noqa: SLF001
    page._inbox_enter(page.ids["A"])                                # noqa: SLF001
    assert page._folder_tabs.isTabVisible(_FOLDER_TABS.index("inbox"))   # noqa: SLF001


# ---------------------------------------------------------------- 8 同一份结果不重摆、滚动与展开留着

def test_rerendering_the_same_result_keeps_scroll_and_expansion(page):
    page.refresh()
    page.enter_folder(page.ids["A"])
    panel = page._inbox_panel                                       # noqa: SLF001
    panel.resize(500, 200)
    tree = panel.tree()
    res = panel.result()
    from PySide6.QtCore import Qt

    QApplication.processEvents()
    mark = Qt.ItemDataRole.UserRole + 7
    tree.topLevelItem(0).setData(0, mark, "还是那一个")      # PySide2 每次取都造新包装，不能用 is 比
    tree.verticalScrollBar().setValue(min(3, tree.verticalScrollBar().maximum()))
    before = tree.verticalScrollBar().value()
    panel.show_result(res, ai_said=page.inbox_board.ai_said(page.ids["A"]))    # 与页签上摆着的逐字相同
    QApplication.processEvents()
    assert tree.topLevelItem(0).data(0, mark) == "还是那一个"   # 同一份结果：没重摆
    assert tree.verticalScrollBar().value() == before


# ---------------------------------------------------------------- 9 窄卡片上日期留得住

def test_chip_leaves_room_for_the_date_on_a_narrow_card():
    from PySide6.QtCore import QRect

    from ui.widgets.card_grid import CardGridView

    view = CardGridView(kind="folder")
    item = ct.folder_card({"id": 1, "project_name": "乙", "order_date": "2026-09-23"},
                          inbox=("有冲突 12 项", "error", ""))
    geo = view.itemDelegate()._geometry(item, QRect(0, 0, 180, 150))   # noqa: SLF001
    assert geo.footer.width() >= geo.status.width() * 0.6


# ---------------------------------------------------------------- 11 两处空结果

def test_empty_answer_disables_save_and_copy_says_the_truth():
    dlg = InboxAnswerDialog(None, label="业务员姓名", kind="text")
    assert not dlg._save.isEnabled()                                # noqa: SLF001
    dlg.set_value("张三")
    assert dlg._save.isEnabled()                                    # noqa: SLF001
    dlg.deleteLater()
    panel = InboxPanel()
    panel.show_result(service.InboxResult(order_id=1, order={}))    # 清单没读到
    assert panel.copy_followup() == "没有核对结果，没有追问清单"
