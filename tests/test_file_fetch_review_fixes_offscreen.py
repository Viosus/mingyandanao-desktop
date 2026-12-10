"""W03 / W05 复核修掉的几条（2026-10-04 卡顿与瘦身，`activity/file_fetch.py` 与资源页、交付页）。

锁的几件事：
1. 程序正在退出（`brain_tasks.quitting()`）时取回来的文件不打开、不说话；「同步到云端」、交付页导出
   跑完不再连库刷新——关完窗还弹模态预览窗，进程就退不掉了；
2. 先 A、再 B、再 A：第三下把 A 那一趟认回来，A 取回来照样打开（原先第三下被当成重复丢掉，
   A 又因为被 B 顶掉而不打开，人点了等于没点）；A 只取一次；
3. 离开资源页 / 交付页 = 还在取的那几份取回来不再打开（不把人从别的页拽去 Excel 编辑页）；
4. 点名一单进文件夹而库里没有这一单、本页又从没列过：整页列一遍，别留一张空白页；
5. 别的页报过「库里变了」（`_folders_dirty`）时进文件夹照旧整页刷新；
6. 连库的原因本身就是「打不开数据库」时不再说成「打不开数据库：打不开数据库」。

零联网：取件全打桩 `blobs.materialize`；库是临时 sqlite。
"""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from tests import probes_pages as pp  # noqa: E402
from tests.test_file_fetch_offscreen import (  # noqa: E402
    _drain, _fake_materialize, _Owner, _use_temp_db, _wait)
from tests.test_folder_entry_budget import _page, _spy_refresh  # noqa: E402

_app = QApplication.instance() or QApplication([])


# ---------------------------------------------------------------- 1. 正在退出

def test_a_fetch_finishing_while_quitting_opens_nothing(monkeypatch, tmp_path):
    from activity import brain_tasks, file_fetch, upload_tasks
    from bll.store import blobs

    _use_temp_db(monkeypatch, tmp_path)
    monkeypatch.setattr(upload_tasks, "SYNC", False)
    gate = threading.Event()
    calls: list = []
    fake, _target = _fake_materialize(tmp_path, calls, gate=gate)
    monkeypatch.setattr(blobs, "materialize", fake)
    opened: list = []
    said: list = []
    owner = _Owner()
    first = file_fetch.fetch_then(owner, {"id": 11, "file_name": "大图.dwg"},
                                  lambda p, n, e: opened.append(p) or "开了", say=said.append)
    assert "正在取回" in first
    monkeypatch.setattr(brain_tasks, "_QUITTING", True)          # 人点了 ×，壳层打开了「正在退出」
    gate.set()
    _drain()
    assert calls == [11], "取件照样跑完（缓存落盘）"
    assert opened == [], "正在退出：取回来不再打开"
    assert said == [first], "也不再往提示条上说话"
    assert pp.busy_keys() == frozenset()


def test_sync_to_cloud_finishing_while_quitting_does_not_refresh(monkeypatch, tmp_path):
    from activity import brain_tasks, upload_tasks
    from activity.orders_activity import OrdersActivity
    from bll.store import blobs

    _use_temp_db(monkeypatch, tmp_path)
    page = OrdersActivity()
    page._exec_dialogs = False                                     # noqa: SLF001
    page._files = [{"id": 1, "file_name": "a.pdf"}]               # noqa: SLF001
    monkeypatch.setattr(upload_tasks, "SYNC", False)
    gate = threading.Event()

    def slow_rows(conn, ids):
        gate.wait(8)
        return {}

    monkeypatch.setattr(blobs, "rows_for_resync", slow_rows)
    refreshes = _spy_refresh(monkeypatch, page)
    assert page.sync_files_to_cloud() == "正在同步到云端……"
    monkeypatch.setattr(brain_tasks, "_QUITTING", True)
    gate.set()
    _drain()
    assert refreshes == [], "正在退出：跑完不再在界面线程上连库刷新"
    assert not page._sync_running                                  # noqa: SLF001


def test_deliver_export_finishing_while_quitting_does_not_refresh(monkeypatch, tmp_path):
    from activity import brain_tasks, upload_tasks
    from activity.deliver_activity import DeliverActivity

    _use_temp_db(monkeypatch, tmp_path)
    page = DeliverActivity()
    monkeypatch.setattr(upload_tasks, "SYNC", False)
    gate = threading.Event()
    out = tmp_path / "分单.xlsx"
    out.write_bytes(b"x")

    def write(conn):
        gate.wait(8)
        return out

    refreshes = _spy_refresh(monkeypatch, page)
    assert page._run_export(write, lambda p: f"已导出:{p}") == "正在导出……"   # noqa: SLF001
    monkeypatch.setattr(brain_tasks, "_QUITTING", True)
    gate.set()
    _drain()
    assert refreshes == []
    assert not page._export_running                                # noqa: SLF001


# ---------------------------------------------------------------- 2. 先 A、再 B、再 A

def test_a_then_b_then_a_again_opens_a(monkeypatch, tmp_path):
    from activity import file_fetch, upload_tasks
    from bll.store import blobs

    _use_temp_db(monkeypatch, tmp_path)
    monkeypatch.setattr(upload_tasks, "SYNC", False)
    slow = threading.Event()
    calls: list = []
    target = tmp_path / "f.bin"
    target.write_bytes(b"x")

    def fake(conn, row, **kw):
        calls.append(int(row["id"]))
        if int(row["id"]) == 1:
            slow.wait(8)
        return str(target), ""

    monkeypatch.setattr(blobs, "materialize", fake)
    opened: list = []
    said: list = []
    owner = _Owner()
    file_fetch.fetch_then(owner, 1, lambda p, n, e: opened.append("A1") or "1", say=said.append)
    file_fetch.fetch_then(owner, 2, lambda p, n, e: opened.append("B") or "2", say=said.append)
    assert _wait(lambda: opened == ["B"])
    again = file_fetch.fetch_then(owner, 1, lambda p, n, e: opened.append("A2") or "又开了 A",
                                  say=said.append)
    assert "正在取回" in again, "第三下不能一声不响地丢掉"
    slow.set()
    _drain()
    assert opened == ["B", "A2"], "A 取回来按最后那一次打开"
    assert calls.count(1) == 1, "A 只取一次，不另起一趟"
    assert said[-1] == "又开了 A"
    assert pp.busy_keys() == frozenset()


# ---------------------------------------------------------------- 3. 离开那一页

def test_leaving_the_resources_page_drops_the_late_excel_jump(monkeypatch, tmp_path):
    from activity import upload_tasks
    from activity.orders_activity import OrdersActivity
    from bll.store import blobs

    _use_temp_db(monkeypatch, tmp_path)
    page = OrdersActivity()
    page._exec_dialogs = False                                     # noqa: SLF001
    monkeypatch.setattr(upload_tasks, "SYNC", False)
    gate = threading.Event()
    calls: list = []
    fake, _target = _fake_materialize(tmp_path, calls, gate=gate)
    monkeypatch.setattr(blobs, "materialize", fake)
    jumps: list = []
    monkeypatch.setattr(page, "go", lambda *a, **k: jumps.append(a))
    said = page._preview_file({"id": 21, "file_name": "表.xlsx", "preview_kind": "excel"})   # noqa: SLF001
    assert "正在取回" in said
    page.on_leave()                                                # 人切去了对话页
    gate.set()
    _drain()
    assert calls == [21] and jumps == [], "人已经离开资源页：不再把他拽去 Excel 编辑页"


def test_leaving_the_deliver_page_drops_the_late_open(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QTableWidgetItem

    from activity import upload_tasks
    from activity.deliver_activity import DeliverActivity
    from bll.store import blobs

    _use_temp_db(monkeypatch, tmp_path)
    page = DeliverActivity()
    page._rows = [{"id": 42, "src_path": "D:/别的机器/分单.xlsx"}]               # noqa: SLF001
    page._table.setRowCount(1)                                                  # noqa: SLF001
    item = QTableWidgetItem("x")
    page._table.setItem(0, 0, item)                                             # noqa: SLF001
    monkeypatch.setattr(upload_tasks, "SYNC", False)
    gate = threading.Event()
    calls: list = []
    fake, _target = _fake_materialize(tmp_path, calls, gate=gate)
    monkeypatch.setattr(blobs, "materialize", fake)
    opened: list = []
    monkeypatch.setattr("bll.files_open.open_file", lambda p: (opened.append(str(p)), (True, "已打开"))[1])
    page._open_row(item)                                                        # noqa: SLF001
    page.on_leave()
    gate.set()
    _drain()
    assert calls == [42] and opened == []


# ---------------------------------------------------------------- 4 / 5. 进文件夹

def test_named_missing_order_on_a_never_listed_page_lists_the_page(monkeypatch, tmp_path):
    page, ids, _count, _ = _page(monkeypatch, tmp_path, listed=False)
    said = page.on_enter({"order_id": 99999, "focus": "folder"})
    assert "库里已经找不到这一单了" in said
    listed = [int(o["id"]) for o in page._order_rows]                              # noqa: SLF001
    assert ids["A"] in listed, "从没列过的页不能留一张空白页"


def test_a_dirty_list_layer_takes_the_full_refresh(monkeypatch, tmp_path):
    page, ids, _count, _ = _page(monkeypatch, tmp_path)
    page.mark_folders_dirty()                                       # 别的页报了「阶段变了」
    refreshes = _spy_refresh(monkeypatch, page)
    said = page.enter_folder(ids["A"])
    assert "已打开订单号「JX-A」的文件夹" in said
    assert refreshes == [1], "标了「变了」：照旧整页刷新"
    assert not page._folders_dirty                                  # noqa: SLF001


def test_a_clean_list_layer_still_takes_the_lean_entry(monkeypatch, tmp_path):
    page, ids, _count, _ = _page(monkeypatch, tmp_path)
    assert not page._folders_dirty                                  # noqa: SLF001
    refreshes = _spy_refresh(monkeypatch, page)
    page.enter_folder(ids["A"])
    assert refreshes == []


# ---------------------------------------------------------------- 6. 不叠两遍「打不开数据库」

def test_db_down_reason_is_not_doubled_in_the_ledger_export(monkeypatch, tmp_path):
    from activity import upload_tasks
    from activity.orders_activity import OrdersActivity

    _use_temp_db(monkeypatch, tmp_path)
    page = OrdersActivity()
    monkeypatch.setattr(upload_tasks, "SYNC", True)

    def fake_run(owner, job, *, label, on_done, **kw):
        on_done([], f"{label}没做成：打不开数据库", False)       # UploadTask 连库抛了非 OSError

    monkeypatch.setattr(upload_tasks, "run_task", fake_run)
    said = page.export_ledger()
    assert said == "打不开数据库", said
    assert "打不开数据库：打不开数据库" not in page._hint.text()                  # noqa: SLF001

    def fake_run2(owner, job, *, label, on_done, **kw):
        on_done([], f"{label}没做成：网络不通", False)

    monkeypatch.setattr(upload_tasks, "run_task", fake_run2)
    assert page.export_ledger() == "打不开数据库：网络不通"


def test_db_down_reason_is_not_doubled_in_the_deliver_export(monkeypatch, tmp_path):
    from activity import upload_tasks
    from activity.deliver_activity import DeliverActivity

    _use_temp_db(monkeypatch, tmp_path)
    page = DeliverActivity()

    def fake_run(owner, job, *, label, on_done, **kw):
        on_done([], f"{label}没做成：打不开数据库", False)

    monkeypatch.setattr(upload_tasks, "run_task", fake_run)
    said = page._run_export(lambda conn: None, lambda p: "")                    # noqa: SLF001
    assert said == "打不开数据库", said

    def fake_run2(owner, job, *, label, on_done, **kw):
        on_done([], f"{label}没做成：网络不通", False)

    monkeypatch.setattr(upload_tasks, "run_task", fake_run2)
    assert page._run_export(lambda conn: None, lambda p: "") == "打不开数据库:网络不通"   # noqa: SLF001
