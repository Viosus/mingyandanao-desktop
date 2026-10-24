"""进文件夹、首页列文件夹挪到后台（2026-10-04 卡顿与瘦身 W13）。

用户报「双击以后卡」：只列文件夹那一层之后，双击一张卡片在界面线程上还剩两次连库、十几条往返（这一单那一行、
文件、概况、更改记录一次，收件箱当场核对一次），40～60 毫秒一个来回的共库上照样僵一秒多；开机那一下首页列文件夹
也在界面线程上。这里**真起线程**（`upload_tasks.SYNC = False`）锁的是：
1. 双击那一下界面线程上不连库、立刻回来；文件那一排键灰着、转圈，读回来才放开；
2. 先进 A 又进 B：A 那一趟晚到了不摆（不许把 A 的文件摆在 B 名下）；出来了再到也不摆；
3. 读着的时候这一单被删了：退回列表、说一句；
4. 收件箱当场零模型核对随这一趟回来（不排进后台那一轮），再交给调度补读；
5. 「已打开…，N 份文件」只在这一单的文件到了之后才说；读着的时候回「正在打开…」；
6. 首页列文件夹：列着的时候转圈、头一回没列回来时不写数、不说「没有」；晚到的一份（整页刷新摆过了）不摆；
7. 程序正在退出时读回来的一律不摆。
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
from tests import probes_shell as ps  # noqa: E402
from tests.probes_pages import folder_grid, folder_loading  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _seed(db_path: str) -> dict:
    from bll.store import db as db_mod

    conn = db_mod.connect(db_path)
    ids: dict = {}
    for key, no, customer, project in (("A", "JX-A", "山东冠鲁玻璃", "歇甲庄"),
                                       ("B", "JX-B", "别家", "项目二")):
        ids[key] = conn.execute(
            "INSERT INTO orders(order_no, customer, project_name, order_date) VALUES(?,?,?,?)",
            (no, customer, project, "2026-09-10")).lastrowid
    for key, name, order_key, kind in (("a1", "A的合同.pdf", "A", "contract"),
                                       ("a2", "A的料单.xls", "A", "material_list"),
                                       ("b1", "B的图.dxf", "B", "drawing")):
        ids[key] = conn.execute(
            "INSERT INTO files(order_id, sha256, src_path, doc_kind, customer, size_bytes)"
            " VALUES(?,?,?,?,?,?)",
            (ids[order_key], key, f"D:/客户/{name}", kind, "客户", 2048)).lastrowid
    conn.commit()
    conn.close()
    return ids


class _Gate:
    """后台线程上的那一趟停在门口，等测试放行（界面线程上的调用不拦，整页刷新照常）。"""

    def __init__(self) -> None:
        self.event = threading.Event()
        self.entered = threading.Event()

    def wait(self) -> None:
        if threading.current_thread() is not threading.main_thread():
            self.entered.set()
            self.event.wait(10)


def _wait(pred, timeout: float = 10.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        _app.processEvents()
        if pred():
            return True
        time.sleep(0.005)
    _app.processEvents()
    return pred()


def _settle() -> None:
    from activity import upload_tasks

    assert _wait(lambda: not upload_tasks.live_tasks()), "后台那一趟没停"
    for _ in range(5):
        _app.processEvents()
        time.sleep(0.01)


def _page(monkeypatch, tmp_path, *, listed: bool = True):
    from activity import upload_tasks
    from bll.store import db as db_mod

    db_path = str(tmp_path / "async.db")
    db_mod.connect(db_path).close()
    real = db_mod.connect
    gui_connects: list = []

    def connect(p=None):
        if threading.current_thread() is threading.main_thread():
            gui_connects.append(1)
        return real(db_path)

    monkeypatch.setattr(db_mod, "connect", connect)
    ids = _seed(db_path)
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False        # noqa: SLF001
    page._confirm_dialogs = False     # noqa: SLF001
    rechecks: list = []
    monkeypatch.setattr(page.inbox_board, "recheck", lambda oid, **k: rechecks.append(oid))
    if listed:
        page.refresh()                # 列表那一层先列好（当场，SYNC 还开着）
    monkeypatch.setattr(upload_tasks, "SYNC", False)
    return page, ids, gui_connects, db_path, rechecks


def _gate_folder_load(monkeypatch) -> _Gate:
    from activity.orders_activity import OrdersActivity

    gate = _Gate()
    real = OrdersActivity._folder_load_data            # noqa: SLF001

    def gated(self, conn, oid, filters, opened):
        gate.wait()
        return real(self, conn, oid, filters, opened)

    monkeypatch.setattr(OrdersActivity, "_folder_load_data", gated)
    return gate


def _file_ids(page) -> set:
    return {int(f["id"]) for f in page._files}         # noqa: SLF001


# ---------------------------------------------------------------- 1. 双击立刻回来

def test_double_click_returns_at_once_with_spinner_and_files_greyed(monkeypatch, tmp_path) -> None:
    page, ids, gui_connects, _db, rechecks = _page(monkeypatch, tmp_path)
    try:
        gate = _gate_folder_load(monkeypatch)
        gui_connects.clear()
        t0 = time.perf_counter()
        said = page.enter_folder(ids["A"])
        took = time.perf_counter() - t0
        assert took < 0.05, f"双击在界面线程上花了 {took * 1000:.1f} 毫秒"
        assert gui_connects == [], "双击那一下界面线程上不连库"
        assert said == "正在打开订单号「JX-A」的文件夹", said
        assert "份文件" not in said, "文件还没到，不许报份数"
        assert page.folder_key() == ids["A"] and page.current_section() == "files"
        assert folder_loading(page)
        assert not page._folder_spinner.isHidden()                          # noqa: SLF001
        assert all(not b.isEnabled() for b in page._files_buttons)          # noqa: SLF001
        assert page._files == [] and page._files_table.rowCount() == 0      # noqa: SLF001
        assert "份文件" not in page._hint.text()                            # noqa: SLF001
        assert gate.entered.wait(5)
        gate.event.set()
        assert _wait(lambda: not folder_loading(page))
        _settle()
        assert page.folder_key() == ids["A"]
        assert _file_ids(page) == {ids["a1"], ids["a2"]}
        assert page._hint.text() == "已打开订单号「JX-A」的文件夹，2 份文件。"  # noqa: SLF001
        assert page._folder_spinner.isHidden()                              # noqa: SLF001
        assert all(b.isEnabled() for b in page._files_buttons)              # noqa: SLF001
        assert "当前单「JX-A」" in page._summary_title.text()               # noqa: SLF001
        # 收件箱当场零模型核对随这一趟回来，再交给调度补读（不是排进后台那一轮等它）
        assert page.inbox_board.result(ids["A"]) is not None
        assert rechecks == [ids["A"]]
        assert gui_connects == [], "读库全在后台那一趟里"
    finally:
        _settle()
        page.close()
        page.deleteLater()


# ---------------------------------------------------------------- 2. 被顶掉的那一趟不摆

def test_a_superseded_open_is_dropped(monkeypatch, tmp_path) -> None:
    from activity.orders_activity import OrdersActivity

    page, ids, _gui, _db, rechecks = _page(monkeypatch, tmp_path)
    try:
        gate = _gate_folder_load(monkeypatch)
        applied: list = []
        real_apply = OrdersActivity._apply_folder_load                  # noqa: SLF001

        def spy(self, oid, load):
            applied.append(oid)
            return real_apply(self, oid, load)

        monkeypatch.setattr(OrdersActivity, "_apply_folder_load", spy)
        page.enter_folder(ids["A"])
        assert gate.entered.wait(5)
        page.enter_folder(ids["B"])
        assert page.folder_key() == ids["B"]
        assert all(not b.isEnabled() for b in page._files_buttons)      # noqa: SLF001
        gate.event.set()
        assert _wait(lambda: not folder_loading(page))
        _settle()
        assert applied == [ids["B"]], applied
        assert _file_ids(page) == {ids["b1"]}, "A 那一趟晚到了，A 的文件不许摆在 B 名下"
        assert page._hint.text() == "已打开订单号「JX-B」的文件夹，1 份文件。"  # noqa: SLF001
        assert rechecks == [ids["B"]]
    finally:
        _settle()
        page.close()
        page.deleteLater()


def test_leaving_the_folder_drops_the_load(monkeypatch, tmp_path) -> None:
    page, ids, _gui, _db, rechecks = _page(monkeypatch, tmp_path)
    try:
        gate = _gate_folder_load(monkeypatch)
        page.enter_folder(ids["A"])
        assert gate.entered.wait(5)
        assert page.leave_folder() == "已回到资源列表"
        assert not folder_loading(page)
        assert page._folder_spinner.isHidden()                          # noqa: SLF001
        listed = _file_ids(page)
        hint = page._hint.text()                                        # noqa: SLF001
        gate.event.set()
        _settle()
        assert page.folder_key() is None
        assert _file_ids(page) == listed and page._hint.text() == hint  # noqa: SLF001
        assert rechecks == []
    finally:
        _settle()
        page.close()
        page.deleteLater()


# ---------------------------------------------------------------- 3. 读着的时候这一单没了

def test_an_order_deleted_meanwhile_goes_back_to_the_list_and_says_so(monkeypatch, tmp_path) -> None:
    from bll.store import db as db_mod

    page, ids, _gui, db_path, rechecks = _page(monkeypatch, tmp_path)
    try:
        gate = _gate_folder_load(monkeypatch)
        page.enter_folder(ids["A"])
        assert gate.entered.wait(5)
        conn = db_mod.connect(db_path)
        conn.execute("DELETE FROM files WHERE order_id=?", (ids["A"],))
        conn.execute("DELETE FROM orders WHERE id=?", (ids["A"],))
        conn.commit()
        conn.close()
        gate.event.set()
        assert _wait(lambda: not folder_loading(page))
        _settle()
        assert page.folder_key() is None, "这一单没了：退回列表"
        assert page._hint.text() == "这一单已不在当前范围里（被筛掉或删了），回到了资源列表"  # noqa: SLF001
        assert ids["A"] not in [int(o["id"]) for o in page._order_rows]  # noqa: SLF001
        assert rechecks == []
    finally:
        _settle()
        page.close()
        page.deleteLater()


# ---------------------------------------------------------------- 4. 连不上库：原因原样说

def test_db_down_reason_reaches_the_hint(monkeypatch, tmp_path) -> None:
    from bll.store import db as db_mod

    page, ids, _gui, _db, rechecks = _page(monkeypatch, tmp_path)
    try:
        real = db_mod.connect

        def down(p=None):
            if threading.current_thread() is not threading.main_thread():
                raise OSError("连不上公司云库（测试）")
            return real(p)

        monkeypatch.setattr(db_mod, "connect", down)
        said = page.enter_folder(ids["B"])
        assert said.startswith("正在打开")
        assert _wait(lambda: not folder_loading(page))
        _settle()
        assert page.folder_key() == ids["B"]
        assert page._hint.text() == \
            "打开了这一单的文件夹，但列不出文件：打不开数据库——连不上公司云库（测试）。"  # noqa: SLF001
        assert page._files == [] and "列不出" in page._files_note.text()   # noqa: SLF001
        assert rechecks == [ids["B"]], "页签照样交给调度（它自己会说没核对成）"
    finally:
        _settle()
        page.close()
        page.deleteLater()


# ---------------------------------------------------------------- 5. 退出中读回来的不摆

def test_nothing_is_applied_while_quitting(monkeypatch, tmp_path) -> None:
    from activity import file_fetch

    page, ids, _gui, _db, rechecks = _page(monkeypatch, tmp_path)
    try:
        gate = _gate_folder_load(monkeypatch)
        page.enter_folder(ids["A"])
        assert gate.entered.wait(5)
        monkeypatch.setattr(file_fetch, "quitting", lambda: True)
        gate.event.set()
        _settle()
        assert page._files == [] and rechecks == []                     # noqa: SLF001
        assert "份文件" not in page._hint.text()                        # noqa: SLF001
    finally:
        _settle()
        page.close()
        page.deleteLater()


# ---------------------------------------------------------------- 6. 首页列文件夹

def _gate_listing(monkeypatch) -> _Gate:
    from activity.orders_activity import OrdersActivity

    gate = _Gate()
    real = OrdersActivity._folder_layer_data            # noqa: SLF001

    def gated(self, conn, src, folder_key):
        gate.wait()
        return real(self, conn, src, folder_key)

    monkeypatch.setattr(OrdersActivity, "_folder_layer_data", gated)
    return gate


def test_home_listing_runs_in_the_background_and_says_nothing_until_it_lands(monkeypatch, tmp_path) -> None:
    from activity.home_activity import HomeActivity

    orders, ids, gui_connects, _db, _r = _page(monkeypatch, tmp_path, listed=False)
    home = HomeActivity()
    try:
        home.bind_folder_feed(orders.folder_feed())
        gate = _gate_listing(monkeypatch)
        gui_connects.clear()
        t0 = time.perf_counter()
        home.refresh()
        took = time.perf_counter() - t0
        assert took < 0.05, f"首页进门在界面线程上花了 {took * 1000:.1f} 毫秒"
        assert gui_connects == []
        assert not home._list_spinner.isHidden()                         # noqa: SLF001
        assert home._count_badge.isHidden(), "还没数过：不写数"           # noqa: SLF001
        assert ps.empty_text(folder_grid(home)) == "", "没数过：不说「没有订单文件夹」"
        assert "订单文件夹" not in home.apply_params({}), "没数过的 0 不许回给 AI"
        # 进门那一下又来一次：不另起一趟
        assert orders.folder_feed().refresh() is False
        assert gate.entered.wait(5)
        gate.event.set()
        assert _wait(lambda: not orders.feed_state()["listing"])
        _settle()
        assert home._list_spinner.isHidden()                             # noqa: SLF001
        assert home._count_badge.text() == "2" and not home._count_badge.isHidden()  # noqa: SLF001
        assert {int(o["id"]) for o in orders._order_rows} == {ids["A"], ids["B"]}  # noqa: SLF001
        assert "订单文件夹 2 个" in home.apply_params({})
        assert not orders.folders_stale()
    finally:
        _settle()
        home.close()
        home.deleteLater()
        orders.close()
        orders.deleteLater()


def test_a_stale_listing_is_dropped(monkeypatch, tmp_path) -> None:
    from activity.orders_activity import OrdersActivity

    orders, ids, _gui, db_path, _r = _page(monkeypatch, tmp_path, listed=False)
    try:
        gate = _gate_listing(monkeypatch)
        applied: list = []
        real_apply = OrdersActivity._apply_listing                      # noqa: SLF001
        monkeypatch.setattr(OrdersActivity, "_apply_listing",
                            lambda self, p, s: (applied.append(1), real_apply(self, p, s)))
        orders.refresh_folders()
        assert gate.entered.wait(5)
        orders.refresh()                    # 整页刷新（界面线程）摆的比后台那一份新
        assert not orders.feed_state()["listing"]
        listed = [int(o["id"]) for o in orders._order_rows]             # noqa: SLF001
        gate.event.set()
        _settle()
        assert applied == [], "晚到的那一份不摆"
        assert [int(o["id"]) for o in orders._order_rows] == listed     # noqa: SLF001
    finally:
        _settle()
        orders.close()
        orders.deleteLater()


def test_home_listing_leaves_a_numberless_order_blank_and_says_nothing(monkeypatch, tmp_path) -> None:
    """2026-10-23 只用订单号：首页列文件夹那一趟只读——没有号的单空着、不补 LS 临时号，也没有「补了号」那句话
    （原先这里锁的是「补号那句话由首页说出来」）。"""
    from activity.home_activity import HomeActivity
    from bll.store import db as db_mod

    orders, _ids, _gui, db_path, _r = _page(monkeypatch, tmp_path, listed=False)
    home = HomeActivity()
    try:
        conn = db_mod.connect(db_path)
        conn.execute("INSERT INTO orders(order_no, customer, project_name) VALUES('', '新客户', '新项目')")
        conn.commit()
        conn.close()
        home.bind_folder_feed(orders.folder_feed())
        home.refresh()
        assert _wait(lambda: not orders.feed_state()["listing"])
        _settle()
        assert "临时号" not in home._note.text(), home._note.text()       # noqa: SLF001
        assert orders.take_notice() == ""
        conn = db_mod.connect(db_path)
        try:
            assert conn.execute("SELECT order_no FROM orders WHERE customer = '新客户'").fetchone()[0] == ""
        finally:
            conn.close()
    finally:
        _settle()
        home.close()
        home.deleteLater()
        orders.close()
        orders.deleteLater()


# ---------------------------------------------------------------- 8. 单机 SQLite 上撞上别的线程正在建表

def test_listing_waits_out_a_locked_sqlite_read(monkeypatch, tmp_path) -> None:
    """换了新版本头一回开库时几条线程一起建表，撞上的那条报「database is locked」：读的时候撞上就等一下再读。"""
    import sqlite3

    from activity.orders_activity import OrdersActivity

    orders, ids, _gui, _db, _r = _page(monkeypatch, tmp_path, listed=False)
    try:
        real = OrdersActivity._folder_layer_data                        # noqa: SLF001
        calls: list = []

        def flaky(self, conn, src, folder_key):
            calls.append(1)
            if len(calls) == 1:
                raise sqlite3.OperationalError("database is locked")
            return real(self, conn, src, folder_key)

        monkeypatch.setattr(OrdersActivity, "_folder_layer_data", flaky)
        orders.refresh_folders()
        assert _wait(lambda: not orders.feed_state()["listing"])
        _settle()
        assert len(calls) == 2
        assert orders.feed_state()["db_why"] == ""
        assert {int(o["id"]) for o in orders._order_rows} == {ids["A"], ids["B"]}  # noqa: SLF001
    finally:
        _settle()
        orders.close()
        orders.deleteLater()


def test_listing_tries_once_more_when_opening_the_db_hits_a_lock(monkeypatch, tmp_path) -> None:
    import sqlite3

    from bll.store import db as db_mod

    orders, ids, _gui, _db, _r = _page(monkeypatch, tmp_path, listed=False)
    try:
        real = db_mod.connect
        hits: list = []

        def locked_once(p=None):
            if threading.current_thread() is not threading.main_thread() and not hits:
                hits.append(1)
                raise sqlite3.OperationalError("database is locked")
            return real(p)

        monkeypatch.setattr(db_mod, "connect", locked_once)
        orders.refresh_folders()
        assert _wait(lambda: hits == [1])
        assert orders.feed_state()["listing"], "撞上锁之后还在列（过一会儿再来一次），不说列不出"
        assert _wait(lambda: not orders.feed_state()["listing"])
        _settle()
        assert orders.feed_state()["db_why"] == ""
        assert {int(o["id"]) for o in orders._order_rows} == {ids["A"], ids["B"]}  # noqa: SLF001
    finally:
        _settle()
        orders.close()
        orders.deleteLater()


def test_listing_says_it_could_not_list_when_the_lock_does_not_go_away(monkeypatch, tmp_path) -> None:
    import sqlite3

    from bll.store import db as db_mod

    orders, _ids, _gui, _db, _r = _page(monkeypatch, tmp_path, listed=False)
    try:
        real = db_mod.connect

        def always_locked(p=None):
            if threading.current_thread() is not threading.main_thread():
                raise sqlite3.OperationalError("database is locked")
            return real(p)

        monkeypatch.setattr(db_mod, "connect", always_locked)
        orders.refresh_folders()
        assert _wait(lambda: not orders.feed_state()["listing"])
        _settle()
        assert orders.feed_state()["db_why"] == "开库时出了错"
        assert "locked" not in orders.feed_state()["db_why"]
    finally:
        _settle()
        orders.close()
        orders.deleteLater()


def test_full_refresh_says_why_when_opening_the_db_raises_something_else(monkeypatch, tmp_path) -> None:
    """开库时抛的不是 OSError（SQLite 的 `OperationalError`）：不许从槽里冒出去，说列不出、英文原文只进日志。"""
    import sqlite3

    from bll.store import db as db_mod

    page, _ids, _gui, _db, _r = _page(monkeypatch, tmp_path)
    try:
        def locked(p=None):
            raise sqlite3.OperationalError("database is locked")

        monkeypatch.setattr(db_mod, "connect", locked)
        page.refresh()
        assert page._hint.text() == "打不开数据库：开库时出了错"                 # noqa: SLF001
        assert page.feed_state()["db_why"] == "开库时出了错"
    finally:
        _settle()
        page.close()
        page.deleteLater()
