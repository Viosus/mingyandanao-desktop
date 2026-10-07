"""进文件夹、首页列文件夹挪到后台之后的复核修补（2026-10-04 W13 复核）。

后台那一趟读回来时若已经被顶掉（整页刷新、又进了别的文件夹、又列了一遍），读回来的**数据**不摆——
但这一趟里**已经做成了的事**不能跟着不吭声：
1. 补号：列文件夹那一趟里 `assign_missing_order_nos` 已经把临时号写进库，顶掉它的那一遍再补时已经没有可补的，
   不在这儿说就没人说了（「补号要如实报，号不许自己悄悄冒出来」，2026-09-11）。整页刷新顶掉、
   列着的那一单被筛掉转去整页刷新，两条路都要说；
2. 回传：进文件夹那一趟里本地改过的文件已经传上云端，读回来作废了也要说「已回传…」；
   正常摆上时那句也不许被「已打开…」盖掉；
3. 检索栏写错的整页刷新顶掉首页那一趟列：要通知首页，不然首页那个圈一直转；
4. 按关键词定位、按 id 进文件夹时开库抛的不是 OSError（SQLite 的「database is locked」）：
   不许从槽里冒出去，说人话、不说「没找到」。
这里**真起线程**（`upload_tasks.SYNC = False`）。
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
from tests.probes_pages import folder_loading  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _seed(db_path: str) -> dict:
    from bll.store import db as db_mod

    conn = db_mod.connect(db_path)
    ids: dict = {}
    for key, no, customer in (("A", "JX-A", "山东冠鲁玻璃"), ("B", "JX-B", "别家")):
        ids[key] = conn.execute(
            "INSERT INTO orders(contract_no, customer, project_name, order_date) VALUES(?,?,?,?)",
            (no, customer, "项目", "2026-09-10")).lastrowid
    for key, name, order_key in (("a1", "A的合同.pdf", "A"), ("b1", "B的图.dxf", "B")):
        ids[key] = conn.execute(
            "INSERT INTO files(order_id, sha256, src_path, doc_kind, customer, size_bytes)"
            " VALUES(?,?,?,?,?,?)",
            (ids[order_key], key, f"D:/客户/{name}", "contract", "客户", 2048)).lastrowid
    conn.commit()
    conn.close()
    return ids


class _Gate:
    """后台线程上的那一趟停在门口（界面线程上的调用不拦）。"""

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

    db_path = str(tmp_path / "review.db")
    db_mod.connect(db_path).close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    ids = _seed(db_path)
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False        # noqa: SLF001
    page._confirm_dialogs = False     # noqa: SLF001
    monkeypatch.setattr(page.inbox_board, "recheck", lambda oid, **k: None)
    if listed:
        page.refresh()
    monkeypatch.setattr(upload_tasks, "SYNC", False)
    return page, ids, db_path


def _add_blank_order(db_path: str, customer: str = "新客户") -> int:
    from bll.store import db as db_mod

    conn = db_mod.connect(db_path)
    oid = conn.execute("INSERT INTO orders(contract_no, customer, project_name) VALUES('', ?, '新项目')",
                       (customer,)).lastrowid
    conn.commit()
    conn.close()
    return int(oid)


def _contract_no(db_path: str, oid: int) -> str:
    from bll.store import db as db_mod

    conn = db_mod.connect(db_path)
    try:
        return str(conn.execute("SELECT contract_no FROM orders WHERE id=?", (oid,)).fetchone()[0] or "")
    finally:
        conn.close()


def _gate_worker_listing_after_numbering(monkeypatch) -> _Gate:
    """列文件夹那一趟补完号之后、列订单之前停住（后台线程上；界面线程上的整页刷新照常）。"""
    from bll.store import customer_overview

    gate = _Gate()
    real = customer_overview.list_orders

    def gated(*a, **k):
        gate.wait()
        return real(*a, **k)

    monkeypatch.setattr(customer_overview, "list_orders", gated)
    return gate


# ---------------------------------------------------------------- 1. 补号那句话

def test_numbers_assigned_by_a_superseded_listing_are_still_reported(monkeypatch, tmp_path) -> None:
    page, _ids, db_path = _page(monkeypatch, tmp_path)
    try:
        blank = _add_blank_order(db_path)
        gate = _gate_worker_listing_after_numbering(monkeypatch)
        page.refresh_folders()
        assert gate.entered.wait(5)
        no = _contract_no(db_path, blank)
        assert no.startswith("LS"), "后台那一趟已经补了号"
        page.refresh()                 # 整页刷新顶掉它；这一遍已经没有可补的
        assert no not in page._hint.text()                               # noqa: SLF001
        gate.event.set()
        _settle()
        assert "自动补上临时号" in page._hint.text() and no in page._hint.text(), page._hint.text()  # noqa: SLF001
        assert no in page.take_notice(), "攒给首页的那句也要有"
    finally:
        _settle()
        page.close()
        page.deleteLater()


def test_numbers_are_reported_when_the_listing_hands_over_to_a_full_refresh(monkeypatch, tmp_path) -> None:
    """列着的那一单（开着它的文件夹）被检索栏筛掉：`_apply_listing` 转去整页刷新，那一遍已经补不到号了。"""
    page, ids, db_path = _page(monkeypatch, tmp_path)
    try:
        from activity import upload_tasks

        monkeypatch.setattr(upload_tasks, "SYNC", True)
        page.enter_folder(ids["A"])
        assert page.folder_key() == ids["A"]
        monkeypatch.setattr(upload_tasks, "SYNC", False)
        blank = _add_blank_order(db_path, customer="别家")
        page._f_customer.blockSignals(True)                              # noqa: SLF001
        page._f_customer.setText("别家")                                 # noqa: SLF001
        page._f_customer.blockSignals(False)                             # noqa: SLF001
        page.refresh_folders()
        assert _wait(lambda: not page.feed_state()["listing"])
        _settle()
        no = _contract_no(db_path, blank)
        assert no.startswith("LS")
        assert page.folder_key() is None, "A 被筛掉了，回到列表"
        assert no in page._hint.text(), page._hint.text()               # noqa: SLF001
        assert "回到了资源列表" in page._hint.text()                     # noqa: SLF001
    finally:
        _settle()
        page.close()
        page.deleteLater()


def test_numbers_are_reported_even_when_the_search_box_is_wrong(monkeypatch, tmp_path) -> None:
    """补号在解析检索栏之前就落了库：检索栏写错（日期格式）那一路也照说，检索栏的错仍单独记。"""
    page, _ids, db_path = _page(monkeypatch, tmp_path)
    try:
        blank = _add_blank_order(db_path)
        page._f_date_from.blockSignals(True)                             # noqa: SLF001
        page._f_date_from.setText("2026/1/1")                            # noqa: SLF001
        page._f_date_from.blockSignals(False)                            # noqa: SLF001
        page.refresh_folders()
        assert _wait(lambda: not page.feed_state()["listing"])
        _settle()
        no = _contract_no(db_path, blank)
        assert no.startswith("LS")
        assert no in page._hint.text(), page._hint.text()               # noqa: SLF001
        assert no not in page._filter_error, "检索栏的错只记检索栏的错"  # noqa: SLF001
        assert page._filter_error                                        # noqa: SLF001
        assert no in page.take_notice()
    finally:
        _settle()
        page.close()
        page.deleteLater()


# ---------------------------------------------------------------- 2. 回传那句话

def _fake_resync(monkeypatch) -> list:
    from activity.orders_activity import OrdersActivity

    calls: list = []

    def resync(conn, opened):
        calls.append(1)
        return [f"已回传第{len(calls)}份"]

    monkeypatch.setattr(OrdersActivity, "_resync_files", staticmethod(resync))
    return calls


def test_resync_note_is_not_overwritten_by_the_opened_sentence(monkeypatch, tmp_path) -> None:
    page, ids, _db = _page(monkeypatch, tmp_path)
    try:
        _fake_resync(monkeypatch)
        page.enter_folder(ids["A"])
        assert _wait(lambda: not folder_loading(page))
        _settle()
        assert page._hint.text() == "已打开合同号「JX-A」的文件夹，1 份文件；已回传第1份。"  # noqa: SLF001
    finally:
        _settle()
        page.close()
        page.deleteLater()


def test_resync_note_of_a_superseded_open_is_said_with_the_next_folder(monkeypatch, tmp_path) -> None:
    from activity.orders_activity import OrdersActivity

    page, ids, _db = _page(monkeypatch, tmp_path)
    try:
        _fake_resync(monkeypatch)
        gate = _Gate()
        real = OrdersActivity._folder_load_data                          # noqa: SLF001

        def gated(self, conn, oid, filters, opened):
            if oid == ids["A"]:
                gate.wait()
            return real(self, conn, oid, filters, opened)

        monkeypatch.setattr(OrdersActivity, "_folder_load_data", gated)
        page.enter_folder(ids["A"])
        assert gate.entered.wait(5)
        page.enter_folder(ids["B"])
        assert _wait(lambda: not folder_loading(page))
        gate.event.set()
        _settle()
        hint = page._hint.text()                                         # noqa: SLF001
        assert hint.startswith("已打开合同号「JX-B」的文件夹，1 份文件"), hint
        assert "已回传第1份" in hint and "已回传第2份" in hint, "A 那一趟作废了，回传那句照说"
    finally:
        _settle()
        page.close()
        page.deleteLater()


def test_resync_note_of_a_load_dropped_by_leaving_is_said(monkeypatch, tmp_path) -> None:
    from activity.orders_activity import OrdersActivity

    page, ids, _db = _page(monkeypatch, tmp_path)
    try:
        gate = _Gate()
        real = OrdersActivity._folder_load_data                          # noqa: SLF001

        def gated(self, conn, oid, filters, opened):
            gate.wait()
            load = real(self, conn, oid, filters, opened)
            load.synced = ["已回传「A的合同.pdf」"]
            return load

        monkeypatch.setattr(OrdersActivity, "_folder_load_data", gated)
        page.enter_folder(ids["A"])
        assert gate.entered.wait(5)
        assert page.leave_folder() == "已回到资源列表"
        gate.event.set()
        _settle()
        assert page.folder_key() is None
        assert "已回传「A的合同.pdf」" in page._hint.text(), page._hint.text()  # noqa: SLF001
    finally:
        _settle()
        page.close()
        page.deleteLater()


# ---------------------------------------------------------------- 3. 检索栏写错顶掉首页那一趟列

def test_bad_filter_refresh_stops_the_home_spinner(monkeypatch, tmp_path) -> None:
    from activity.home_activity import HomeActivity

    page, _ids, _db = _page(monkeypatch, tmp_path, listed=False)
    home = HomeActivity()
    try:
        home.bind_folder_feed(page.folder_feed())
        gate = _gate_worker_listing_after_numbering(monkeypatch)
        home.refresh()
        assert gate.entered.wait(5)
        assert not home._list_spinner.isHidden()                         # noqa: SLF001
        page._f_date_from.blockSignals(True)                             # noqa: SLF001
        page._f_date_from.setText("2026/1/1")                            # noqa: SLF001
        page._f_date_from.blockSignals(False)                            # noqa: SLF001
        page.refresh()
        assert page._filter_error, "日期写错走的是检索栏写错那一路"     # noqa: SLF001
        assert not page.feed_state()["listing"]
        assert home._list_spinner.isHidden(), "首页那一趟被顶掉了：圈要停"  # noqa: SLF001
        gate.event.set()
        _settle()
        assert home._list_spinner.isHidden()                             # noqa: SLF001
    finally:
        _settle()
        home.close()
        home.deleteLater()
        page.close()
        page.deleteLater()


# ---------------------------------------------------------------- 4. 开库抛的不是 OSError

def test_keyword_locate_survives_a_non_oserror_on_connect(monkeypatch, tmp_path) -> None:
    import sqlite3

    from bll.store import db as db_mod

    page, _ids, _db = _page(monkeypatch, tmp_path)
    try:
        def locked(p=None):
            raise sqlite3.OperationalError("database is locked")

        monkeypatch.setattr(db_mod, "connect", locked)
        said = page.apply_params({"keyword": "JX-A"})
        assert "没能按「JX-A」定位" in said, said
        assert "没找到" not in said
        assert "locked" not in said and "OperationalError" not in said
    finally:
        _settle()
        page.close()
        page.deleteLater()


def test_ensure_visible_survives_a_non_oserror_on_connect(monkeypatch, tmp_path) -> None:
    import sqlite3

    from bll.store import db as db_mod

    page, _ids, db_path = _page(monkeypatch, tmp_path)
    try:
        other = _add_blank_order(db_path, customer="另一家")      # 不在列表里：要开库问它
        monkeypatch.setattr(db_mod, "connect",
                            lambda p=None: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
        ok, said = page._ensure_visible(other)                           # noqa: SLF001
        assert ok is False
        assert "开库时出了错" in said and "locked" not in said, said
    finally:
        _settle()
        page.close()
        page.deleteLater()
