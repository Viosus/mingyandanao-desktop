# -*- coding: utf-8 -*-
"""车间草稿本：排单人电脑上的同步调度（`activity/shop_board.py`，2026-12-02）。

钉住：
- 不是排单的人，一个字都不往库里写；定时那一趟记住这个账号、之后不再起线程，换了账号重来；
- 这台电脑开不出 ERP 会话（没存账号、没配地址）时人点的那一趟说原因，定时那一趟看一眼就不起；
- 定时那一趟不上屏（不发 `said`）；人点的那一趟交回一句结果；库里的任务单变了发 `changed`；
- 一次只跑一条线程，后来的排队；请停时把 ERP 会话关掉（等着的那一次请求马上断）；
- 测试与自检关着 `AUTO`：`start()` 不起定时器。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QObject  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from activity import shop_board  # noqa: E402
from bll.shop import access, model, sheet_page, sources, store, text  # noqa: E402
from bll.store import db  # noqa: E402

_app = QApplication.instance() or QApplication([])

pytestmark = pytest.mark.usefixtures("no_slot_errors")

ORDER = "JX260801004"


def _task(n: int = 1, uid: str = "9001") -> model.ShopTask:
    task = model.ShopTask(task_no=f"{ORDER}.{n}", order_no=ORDER, order_uid=uid, customer="某客户", product="6mm钢化",
                          flow=["切割", "钢化"])
    task.rows.append(model.TaskRow(seq=1, glass_no="BL-01", width_mm=1000, height_mm=2000, qty=2))
    model.assign_row_keys(task.rows)
    return task


def _has_font() -> bool:
    return bool(sheet_page.render(_task()).ok)


needs_font = pytest.mark.skipif(not _has_font(), reason="这台电脑上没有可用的中文字体，任务单页排不出来")


class _Session:
    closed = 0

    def close(self) -> None:
        type(self).closed += 1


@pytest.fixture
def erp(monkeypatch):
    """能开出会话的假 ERP：`from_erp` 交回一张任务单。"""
    from bll.erp_api import session as erp_session

    _Session.closed = 0
    monkeypatch.setattr(erp_session, "open_session", lambda **_k: _Session())
    monkeypatch.setattr(sources, "from_erp", lambda _s, order_no: SimpleNamespace(
        order_no=order_no, state="ok", order_uid="9001", tasks=[_task()], said=""))
    return _Session


def _sheets() -> list:
    conn = db.connect()
    try:
        return store.list_sheets(conn)
    finally:
        conn.close()


@needs_font
def test_a_manual_sync_writes_the_sheets_and_says_one_line(erp) -> None:
    got = shop_board.run_job(shop_board.Job(shop_board.KIND_SYNC, (ORDER,)))
    assert got.ok and got.changed and got.said == f"{ORDER}：新读入 1 张。"
    assert [s.task_no for s in _sheets()] == [f"{ORDER}.1"] and erp.closed == 1
    again = shop_board.run_job(shop_board.Job(shop_board.KIND_SYNC, (ORDER,)))
    assert again.ok and not again.changed and again.said == f"{ORDER}：1 张没有变化。"


def test_someone_who_is_not_the_planner_writes_nothing(erp, monkeypatch) -> None:
    monkeypatch.setattr(access, "viewer", lambda _c, *_a, **_k: access.Viewer(ok=True, username="w1"))
    got = shop_board.run_job(shop_board.Job(shop_board.KIND_SYNC, (ORDER,)))
    assert got.not_planner and not got.ok and got.said == text.NOT_PLANNER
    assert _sheets() == [] and erp.closed == 0


def test_no_erp_account_on_this_pc_is_said_plainly(monkeypatch) -> None:
    from bll.erp_api import session as erp_session

    def boom(**_k):
        raise erp_session.ErpError("这台电脑上还没有填 ERP 账号。", code="config")

    monkeypatch.setattr(erp_session, "open_session", boom)
    got = shop_board.run_job(shop_board.Job(shop_board.KIND_SYNC, (ORDER,)))
    assert not got.ok and got.said == "没有同步：这台电脑上还没有填 ERP 账号。"


@needs_font
def test_reading_imported_task_sheets_needs_no_erp(monkeypatch) -> None:
    local = _task(uid="local:0")
    local.source = model.SOURCE_PDF
    monkeypatch.setattr(sources, "from_pdf", lambda _c, **_k: [local])
    got = shop_board.run_job(shop_board.Job(shop_board.KIND_PDF, (ORDER,)))
    assert got.ok and got.changed and [s.order_uid for s in _sheets()] == ["local:0"]


@needs_font
def test_the_board_says_the_result_of_what_a_person_asked_for_and_stays_quiet_on_its_own(erp, monkeypatch) -> None:
    board = shop_board.ShopBoard(QObject())
    said, changed = [], []
    board.said.connect(said.append)
    board.changed.connect(lambda: changed.append(1))
    board.sync_now([ORDER])
    assert said == [f"{ORDER}：新读入 1 张。"] and changed == [1] and not board.is_busy()

    assert board.tick() is False                                   # 测试里 AUTO 关着：定时那一趟不跑
    monkeypatch.setattr(shop_board, "AUTO", True)
    monkeypatch.setattr(shop_board, "can_auto", lambda: False)
    assert board.tick() is False                                   # 这台电脑没存 ERP 账号：看一眼就不起
    monkeypatch.setattr(shop_board, "can_auto", lambda: True)
    monkeypatch.setattr("bll.shop.sync.scope", lambda *_a, **_k: [ORDER])
    monkeypatch.setattr("bll.erp_api.tasks.step_names", lambda _s: ["切割", "钢化"])
    assert board.tick() is True
    assert said == [f"{ORDER}：新读入 1 张。"]                       # 定时那一趟一个字都不上屏
    board.stop()
    board.sync_now([ORDER])
    assert len(said) == 1                                          # 关窗之后不再跑


def test_the_timed_run_remembers_who_is_not_the_planner(erp, monkeypatch) -> None:
    monkeypatch.setattr(shop_board, "AUTO", True)
    monkeypatch.setattr(shop_board, "can_auto", lambda: True)
    monkeypatch.setattr(shop_board.ShopBoard, "_who", staticmethod(lambda: "w1"))
    calls = []

    def viewer(_c, *_a, **_k):
        calls.append(1)
        return access.Viewer(ok=True, username="w1")

    monkeypatch.setattr(access, "viewer", viewer)
    board = shop_board.ShopBoard(QObject())
    assert board.tick() is True and calls == [1]
    assert board.tick() is False and calls == [1]                  # 判出不是排单的人：之后不再起
    board.on_identity_changed()
    assert board.tick() is True and len(calls) == 2
    board.stop()


def test_start_does_nothing_while_auto_is_off() -> None:
    board = shop_board.ShopBoard(QObject())
    board.start()
    assert not board._timer.isActive()  # noqa: SLF001
    board.stop()


@needs_font
def test_jobs_run_one_at_a_time_on_a_thread_and_stopping_closes_the_erp_session(erp, monkeypatch, qtbot=None) -> None:
    import threading

    monkeypatch.setattr(shop_board, "SYNC", False)
    gate = threading.Event()
    order = []

    def slow(_s, order_no):
        order.append(order_no)
        gate.wait(10)
        return SimpleNamespace(order_no=order_no, state="ok", order_uid="9001", tasks=[], said="")

    monkeypatch.setattr(sources, "from_erp", slow)
    parent = QObject()
    board = shop_board.ShopBoard(parent)
    said, busy = [], []
    board.said.connect(said.append)
    board.busy_changed.connect(busy.append)
    board.sync_now(["JX260801001"])
    board.sync_now(["JX260801002"])
    assert board.is_busy() and busy == [True]
    for _ in range(200):                                           # 第一条开了会话、正等着 ERP
        if order:
            break
        _app.processEvents()
        threading.Event().wait(0.01)
    assert order == ["JX260801001"]                                # 第二条在排队，没并着跑
    board.request_stop()
    assert erp.closed >= 1                                         # 请停：会话当场关掉
    gate.set()
    for _ in range(600):
        _app.processEvents()
        if not board.is_busy() and len(said) == 2:
            break
        threading.Event().wait(0.01)
    assert len(said) == 2 and busy[-1] is False and order == ["JX260801001", "JX260801002"]
    board.stop()
