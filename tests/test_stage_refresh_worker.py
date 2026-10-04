"""阶段角标 / 待办 / 底栏统计挪到后台一趟（2026-10-04 卡顿与瘦身 W04）的护栏。

锁的几件事：
1. 一阵子报五次「阶段变了」：最多两趟后台、界面线程上一次库都不连，首页文件夹照样同步标脏；
2. 连不上库：`DbUnavailable` 的原因照样写到底栏上（诚实闸门不许丢）；
3. 晚回来的旧结果不许盖掉新的（同步调用摆上去的比还在跑的那趟新）；
4. 报价阶段正常库上不再先问一趟「quotes 表在不在」，表真不在时降级说法不变；
5. 关窗时还在跑的那一趟被等到停（不留会被析构的 QThread）；自检 / 截图 / 测试缝当场同步算。
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _use_temp_db(monkeypatch, tmp_path):
    """临时库 + 记下每次连库发生在哪条线程上。"""
    from bll.store import db as db_mod

    db_path = str(tmp_path / "w04.db")
    db_mod.connect(db_path).close()
    conn = db_mod.connect(db_path)
    conn.execute("INSERT INTO orders(contract_no, customer, project_name, source) "
                 "VALUES('JX260801001', '演示客户', '演示项目', 'lkd')")
    conn.commit()
    conn.close()
    real_connect = db_mod.connect
    threads: list = []

    def counted(p=None):
        threads.append(threading.current_thread() is threading.main_thread())
        return real_connect(db_path)

    monkeypatch.setattr(db_mod, "connect", counted)
    return threads


def _real_threads(monkeypatch) -> None:
    from activity import upload_tasks

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    monkeypatch.setattr(sys, "argv", [sys.argv[0]])


def _wait(pred, timeout_s: float = 10.0) -> bool:
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        _app.processEvents()
        if pred():
            return True
        time.sleep(0.005)
    _app.processEvents()
    return pred()


def _idle(win) -> bool:
    return win._stage_worker is None                                   # noqa: SLF001


def test_a_burst_of_five_runs_at_most_two_background_refreshes_and_no_gui_connect(monkeypatch, tmp_path) -> None:
    _real_threads(monkeypatch)
    threads = _use_temp_db(monkeypatch, tmp_path)
    from activity import stage_refresh
    from activity.main_window import MainWindow

    runs = []
    real_compute = stage_refresh.compute

    def counted_compute():
        runs.append(threading.current_thread() is threading.main_thread())
        time.sleep(0.05)              # 让后面四次请求落在这一趟还在跑的时候
        return real_compute()

    monkeypatch.setattr(stage_refresh, "compute", counted_compute)
    win = MainWindow()
    try:
        orders = win._pages["orders"]                                   # noqa: SLF001
        marked = []
        monkeypatch.setattr(orders, "mark_folders_dirty", lambda: marked.append(1))
        threads.clear()
        for _ in range(5):
            orders.stage_changed.emit()
        assert len(marked) >= 5, "首页文件夹要同步标脏（每次都标，不等后台；资源页自己也接着同一个信号）"
        assert True not in threads, "界面线程上连了库"
        assert _wait(lambda: _idle(win))
        assert 1 <= len(runs) <= 2, f"一阵子五次请求跑了 {len(runs)} 趟后台"
        assert True not in runs, "那一趟跑在了界面线程上"
        assert True not in threads, "界面线程上连了库"
        assert win._footer._stats.text().startswith("订单 1 个")          # noqa: SLF001
    finally:
        win.close()


def test_when_the_db_is_down_the_reason_reaches_the_footer(monkeypatch) -> None:
    _real_threads(monkeypatch)
    from bll.store import db
    from bll.store.dbapi import DbUnavailable

    reason = "这台机器还没登录过公司账号。公司数据库要登录之后才能连。"

    def refuse(*_a, **_k):
        raise DbUnavailable(reason)

    from activity.main_window import MainWindow

    win = MainWindow()
    try:
        monkeypatch.setattr(db, "connect", refuse)
        win._request_stage_refresh()                                    # noqa: SLF001
        assert _wait(lambda: _idle(win))
        assert _wait(lambda: "公司数据库未连接" in win._footer._stats.text())  # noqa: SLF001
        assert "这台机器还没登录过公司账号" in win._footer._stats.text()   # noqa: SLF001
    finally:
        win.close()


def test_an_older_result_never_overwrites_a_newer_one(monkeypatch, tmp_path) -> None:
    _real_threads(monkeypatch)
    _use_temp_db(monkeypatch, tmp_path)
    from activity import stage_refresh
    from activity.main_window import MainWindow
    from activity.stage_refresh import StageSnapshot

    gate = threading.Event()

    def slow_old():
        gate.wait(10)
        return StageSnapshot(states=None, stats="旧的那份")

    monkeypatch.setattr(stage_refresh, "compute", slow_old)
    win = MainWindow()
    try:
        win._request_stage_refresh()                                    # noqa: SLF001
        assert win._stage_worker is not None                            # noqa: SLF001
        win.refresh_footer_stats()          # 同步这一趟后开始读，比后台那趟新
        fresh = win._footer._stats.text()                                # noqa: SLF001
        assert fresh.startswith("订单 1 个")
        gate.set()
        assert _wait(lambda: _idle(win))
        assert win._footer._stats.text() == fresh, "晚回来的旧结果盖掉了新的"   # noqa: SLF001

        # 按序号摆：新的照摆，比已摆的旧就扔
        win._apply_stage_refresh(win._stats_applied_seq + 1, StageSnapshot(stats="第二份"))  # noqa: SLF001
        assert win._footer._stats.text() == "第二份"                     # noqa: SLF001
        win._apply_stage_refresh(1, StageSnapshot(stats="更早的"))       # noqa: SLF001
        assert win._footer._stats.text() == "第二份"                     # noqa: SLF001
    finally:
        gate.set()
        win.close()


def test_rerun_requested_while_running_runs_once_more_with_fresh_data(monkeypatch, tmp_path) -> None:
    _real_threads(monkeypatch)
    _use_temp_db(monkeypatch, tmp_path)
    from activity import stage_refresh
    from activity.main_window import MainWindow
    from bll.store import db

    gate = threading.Event()
    real_compute = stage_refresh.compute
    calls = []

    def gated():
        calls.append(1)
        if len(calls) == 1:
            gate.wait(10)
        return real_compute()

    monkeypatch.setattr(stage_refresh, "compute", gated)
    win = MainWindow()
    try:
        win._request_stage_refresh()                                    # noqa: SLF001
        conn = db.connect()
        conn.execute("INSERT INTO orders(contract_no, customer, project_name, source) "
                     "VALUES('JX260801002', '演示客户', '演示项目', 'lkd')")
        conn.commit()
        conn.close()
        win._request_stage_refresh()                                    # noqa: SLF001
        win._request_stage_refresh()                                    # noqa: SLF001
        gate.set()
        assert _wait(lambda: _idle(win) and len(calls) >= 2)
        assert _wait(lambda: _idle(win))
        assert len(calls) == 2
        assert win._footer._stats.text().startswith("订单 2 个")          # noqa: SLF001
    finally:
        gate.set()
        win.close()


def test_closing_the_window_waits_for_a_running_refresh(monkeypatch, tmp_path) -> None:
    _real_threads(monkeypatch)
    _use_temp_db(monkeypatch, tmp_path)
    from activity import stage_refresh
    from activity.main_window import MainWindow
    from activity.stage_refresh import StageSnapshot

    gate = threading.Event()

    def slow():
        gate.wait(10)
        return StageSnapshot()

    monkeypatch.setattr(stage_refresh, "compute", slow)
    win = MainWindow()
    win._request_stage_refresh()                                        # noqa: SLF001
    worker = win._stage_worker                                          # noqa: SLF001
    assert worker is not None and worker.isRunning()
    threading.Timer(0.3, gate.set).start()
    win.close()
    assert not worker.isRunning(), "关窗时没等后台那一趟停下"


def test_selftest_shots_and_the_test_seam_run_inline(monkeypatch, tmp_path) -> None:
    from activity import stage_refresh, upload_tasks

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    monkeypatch.setattr(sys, "argv", [sys.argv[0], "--selftest"])
    assert stage_refresh.run_inline()
    monkeypatch.setattr(sys, "argv", [sys.argv[0], "--shots", "x"])
    assert stage_refresh.run_inline()
    monkeypatch.setattr(sys, "argv", [sys.argv[0]])
    assert not stage_refresh.run_inline()
    monkeypatch.setattr(upload_tasks, "SYNC", True)
    assert stage_refresh.run_inline()

    # 测试缝开着时一次请求当场算完、照样摆上去，不起线程
    threads = _use_temp_db(monkeypatch, tmp_path)
    from activity.main_window import MainWindow

    win = MainWindow()
    try:
        threads.clear()
        win._pages["orders"].stage_changed.emit()                        # noqa: SLF001
        assert win._stage_worker is None                                 # noqa: SLF001
        assert threads == [True]
        assert win._footer._stats.text().startswith("订单 1 个")          # noqa: SLF001
    finally:
        win.close()


def test_quote_stage_does_not_ask_whether_the_table_exists_on_a_normal_db(monkeypatch, tmp_path) -> None:
    from bll.store import db
    from bll.workflow import stages

    conn = db.connect(str(tmp_path / "q.db"))
    try:
        def boom(*_a, **_k):
            raise AssertionError("正常库上不该先问 quotes 表在不在")

        real = stages._table_exists
        monkeypatch.setattr(stages, "_table_exists", boom)
        st = {s.key: s for s in stages.stage_states(conn)}["quote"]
        assert "尚未启用" not in st.detail
        monkeypatch.setattr(stages, "_table_exists", real)
        conn.execute("DROP TABLE IF EXISTS quotes")
        st = {s.key: s for s in stages.stage_states(conn)}["quote"]
        assert st.state == "pending" and "尚未启用" in st.detail
    finally:
        conn.close()


# ---------------------------------------------------------------- W04 复核（2026-10-04）


def test_the_startup_request_does_not_mark_the_home_folders_dirty(monkeypatch, tmp_path) -> None:
    """开机那一下首页刚列过文件夹：标脏的话第一次回首页又在界面线程上重列（复核实测 0.8 秒）。
    后台与当场同步两条路都不许标；`stage_changed` 信号那条照旧标。"""
    _real_threads(monkeypatch)
    _use_temp_db(monkeypatch, tmp_path)
    from activity import upload_tasks
    from activity.main_window import MainWindow

    win = MainWindow()
    try:
        orders = win._pages["orders"]                                   # noqa: SLF001
        marked = []
        monkeypatch.setattr(orders, "mark_folders_dirty", lambda: marked.append(1))

        win._request_stage_refresh(mark_dirty=False)                    # noqa: SLF001
        assert _wait(lambda: _idle(win))
        assert marked == [], "开机那一趟（后台）把首页文件夹标脏了"
        assert win._footer._stats.text().startswith("订单 1 个")          # noqa: SLF001

        monkeypatch.setattr(upload_tasks, "SYNC", True)
        win._request_stage_refresh(mark_dirty=False)                    # noqa: SLF001
        assert marked == [], "开机那一趟（当场同步）把首页文件夹标脏了"

        win._request_stage_refresh()                                    # noqa: SLF001
        assert marked, "写库之后的请求照旧要标脏"
    finally:
        win.close()


def test_first_enter_asks_for_the_startup_refresh_without_marking() -> None:
    src = (ROOT / "main.py").read_text(encoding="utf-8")
    assert "_request_stage_refresh(mark_dirty=False)" in src
    assert "_request_stage_refresh()" not in src


def test_a_late_background_result_keeps_a_status_line_written_meanwhile(monkeypatch, tmp_path) -> None:
    """后台那趟晚到：只清自己那句「公司数据库未连接」，别处这段时间写上去的结果不许抹掉。"""
    _real_threads(monkeypatch)
    _use_temp_db(monkeypatch, tmp_path)
    from activity import stage_refresh
    from activity.main_window import MainWindow

    gate = threading.Event()
    real_compute = stage_refresh.compute

    def gated():
        gate.wait(10)
        return real_compute()

    monkeypatch.setattr(stage_refresh, "compute", gated)
    win = MainWindow()
    try:
        win._request_stage_refresh()                                    # noqa: SLF001
        win._footer.set_status("已在单独窗口打开：核对")                   # noqa: SLF001
        gate.set()
        assert _wait(lambda: _idle(win))
        assert win._footer._stats.text().startswith("订单 1 个")          # noqa: SLF001
        assert win._footer.status_text == "已在单独窗口打开：核对"          # noqa: SLF001

        # 同步那条同一口径
        win.refresh_footer_stats()
        assert win._footer.status_text == "已在单独窗口打开：核对"          # noqa: SLF001
    finally:
        gate.set()
        win.close()


def test_reconnecting_clears_only_the_db_down_line(monkeypatch, tmp_path) -> None:
    _real_threads(monkeypatch)
    _use_temp_db(monkeypatch, tmp_path)
    from activity.main_window import MainWindow
    from activity.stage_refresh import StageSnapshot

    win = MainWindow()
    try:
        win._apply_stage_refresh(win._stage_seq + 1, StageSnapshot(unreachable=True, reason="连不上。"))  # noqa: SLF001
        assert win._footer.status_text == "公司数据库未连接"               # noqa: SLF001
        win._apply_stage_refresh(win._stats_applied_seq + 1, StageSnapshot(stats="订单 3"))  # noqa: SLF001
        assert win._footer.status_text == "", "连上了还挂着「公司数据库未连接」"   # noqa: SLF001

        win._say_db_unreachable("连不上。")                              # noqa: SLF001
        win.refresh_footer_stats()
        assert win._footer.status_text == ""                            # noqa: SLF001
    finally:
        win.close()
