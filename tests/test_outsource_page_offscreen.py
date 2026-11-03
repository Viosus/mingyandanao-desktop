# -*- coding: utf-8 -*-
"""侧栏「外协管理」页（2026-11-02 外协，`activity/outsource_activity.py`）。

由来：用户「制作一个外协管理界面，让用户可以把指定的云文件夹里的指定文件变得"外协人员可见"……需要能选择哪个或者哪几个
外协人员可见」。判据与写法只在 `bll/store/file_shares.py`，这一页只摆、只调它。

锁：
- 没有「外发给外协」权限的人进门只有一句（`caps.denied_said`）、一次请求都不发、一行库都不读、两颗键灰着；
- 有权限的人进门列出**他看得见**的订单文件夹（只看收集完全的人少看几单）与各发出去几份；选一单右边列这一单的文件，
  「外协可见」那一列是姓名用「、」接；
- 填小窗 → 写进 `form_drafts`（拿 `file_shares.shares_of_order` 核）、记一笔更改记录、状态行是 `SHARED_SAID` 那句、
  左边那一格份数跟着换；一个都不勾 = 收回（`UNSHARED_SAID`、`unshare_files`）；
- 外协名单空着 / 读不出：那一句写在状态行、页照摆、点「外协可见…」不开窗；
- 搜索框只筛已经读回来的行，不再查库；选中那一单被筛掉了右边跟着清；
- 切了别的单，晚回来的文件列表不摆（代次）；列文件夹在后台线程上跑。
零联网：账号服务那一次请求打桩；库是临时 SQLite；`upload_tasks.SYNC`（conftest）当场跑完。
"""

from __future__ import annotations

import os
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.auth import caps, limits, outsource_admin  # noqa: E402
from bll.auth.outsource_admin import Outsourcer  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.store import file_shares  # noqa: E402
from tests import probes_pages  # noqa: E402

_app = QApplication.instance() or QApplication([])

pytestmark = pytest.mark.usefixtures("no_slot_errors")

SHARER = Identity("ops", "pro", "cloud", "jxqc", caps=(caps.SHARE_OUT,))
SALES = Identity("sales", "basic", "cloud", "jxqc", caps=())
LIMITED = Identity("wds", "pro", "cloud", "jxqc", caps=(caps.SHARE_OUT,), limits=(limits.CONFIRMED_ONLY,))
PEOPLE = [Outsourcer("wx1", "外协甲"), Outsourcer("wx2", "外协乙")]


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr("bll.auth.service.current_identity", lambda cfg=None: ident)
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr(limits, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
    return use


@pytest.fixture
def temp_db(monkeypatch, tmp_path):
    """三单：JX1（收集完全，三份文件）、JX2（收集中，一份）、JX3（收集完全，没有文件）。`connects` 数开了几次库。"""
    from bll.store import db as db_mod

    path = str(tmp_path / "outsource.db")
    conn = db_mod.connect(path)
    ids: dict = {}
    for no, status, customer in (("JX1", "complete", "甲客户"), ("JX2", "collecting", "甲客户"),
                                 ("JX3", "complete", "乙客户")):
        ids[no] = conn.execute("INSERT INTO orders(order_no, customer, project_name, status) VALUES(?,?,?,?)",
                               (no, customer, f"项目{no}", status)).lastrowid
    files: dict = {}
    for name, kind, order in (("合同.pdf", "contract", "JX1"), ("料单.xls", "material_list", "JX1"),
                              ("图纸.dwg", "drawing", "JX1"), ("别的.pdf", "contract", "JX2")):
        files[name] = conn.execute(
            "INSERT INTO files(order_id, src_path, doc_kind, created_at) VALUES(?,?,?,?)",
            (ids[order], f"D:/来件/{name}", kind, "2026-11-02 09:00:00")).lastrowid
    conn.commit()
    conn.close()
    real = db_mod.connect
    state = {"path": path, "orders": ids, "files": files, "connects": 0, "threads": []}

    def connect(p=None):
        state["connects"] += 1
        state["threads"].append(threading.current_thread() is threading.main_thread())
        return real(path)

    monkeypatch.setattr(db_mod, "connect", connect)
    return state


@pytest.fixture
def server(monkeypatch):
    """打桩的账号服务：外协名单那一次请求。`people=None` = 没取到（`why` 是原因）。"""
    state = {"people": list(PEOPLE), "why": "", "calls": 0}

    def list_outsourcers(**_kw):
        state["calls"] += 1
        return (None if state["people"] is None else list(state["people"])), state["why"]

    monkeypatch.setattr(outsource_admin, "list_outsourcers", list_outsourcers)
    return state


def _page():
    from activity.outsource_activity import OutsourceActivity

    page = OutsourceActivity()
    page._exec_dialogs = False                 # noqa: SLF001
    return page


def _cells(table, row):
    return [table.item(row, c).text() if table.item(row, c) else "" for c in range(table.columnCount())]


def _folder_rows(page) -> dict:
    t = page._folder_table                     # noqa: SLF001
    return {_cells(t, i)[0]: _cells(t, i) for i in range(t.rowCount())}


def _pick_folder(page, order_no: str) -> None:
    t = page._folder_table                     # noqa: SLF001
    for i in range(t.rowCount()):
        if t.item(i, 0).text() == order_no:
            t.selectRow(i)
            return
    raise AssertionError(f"左边那张表里没有「{order_no}」")


def _pick_files(page, *names: str) -> None:
    from PySide6.QtCore import QItemSelectionModel

    t = page._file_table                       # noqa: SLF001
    model = t.selectionModel()
    model.clearSelection()
    for i in range(t.rowCount()):
        if t.item(i, 0).text() in names:
            model.select(t.model().index(i, 0),
                         QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)


def _share(conn, oid, fids, users, said_people=""):
    ok, said = file_shares.set_shares(conn, oid, fids, users, said_people=said_people)
    assert ok, said


def _last_log(conn, oid):
    row = conn.execute("SELECT action, field, new_value, note FROM change_log WHERE order_id = ? ORDER BY id DESC LIMIT 1",
                       (oid,)).fetchone()
    return tuple(row) if row is not None else None


# ---------------------------------------------------------------- 没权限

def test_without_the_cap_only_one_fact_and_nothing_is_fetched(as_user, temp_db, server):
    as_user(SALES)
    page = _page()
    page.on_enter()
    assert page._state.text() == caps.denied_said(caps.SHARE_OUT) == "没有「外发给外协」权限"   # noqa: SLF001
    assert server["calls"] == 0 and temp_db["connects"] == 0
    assert page._folder_table.rowCount() == 0 and page._file_table.rowCount() == 0   # noqa: SLF001
    assert not page._share_btn.isEnabled() and not page._refresh_btn.isEnabled()      # noqa: SLF001
    # 硬调也不开窗、不写
    assert page.share_files() == outsource_admin.NO_FOLDER
    assert page._last_dialog is None                                                   # noqa: SLF001


# ---------------------------------------------------------------- 列表

def test_folders_with_counts_then_the_files_of_the_picked_one(as_user, temp_db, server):
    from bll.store import db

    as_user(SHARER)
    conn = db.connect()
    try:
        _share(conn, temp_db["orders"]["JX1"], [temp_db["files"]["合同.pdf"]], ["wx1", "wx2"])
    finally:
        conn.close()
    page = _page()
    page.on_enter()
    assert server["calls"] == 1
    assert page._state.text() == ""                                                    # noqa: SLF001
    t = page._folder_table                                                             # noqa: SLF001
    assert [t.horizontalHeaderItem(c).text() for c in range(t.columnCount())] == list(outsource_admin.FOLDER_COLUMNS)
    rows = _folder_rows(page)
    assert set(rows) == {"JX1", "JX2", "JX3"}
    assert rows["JX1"] == ["JX1", "甲客户", "项目JX1", "1 份"], "发给两个人也只算一份"
    assert rows["JX2"][3] == "" and rows["JX3"][3] == "", "一份都没发的写空串"
    assert page._folders_note.text() == "共 3 个订单文件夹，其中 1 个有发给外协的文件。"   # noqa: SLF001
    assert page._file_table.rowCount() == 0 and not page._share_btn.isEnabled()       # noqa: SLF001
    assert page._files_note.text() == ""                                               # noqa: SLF001
    _pick_folder(page, "JX1")
    f = page._file_table                                                               # noqa: SLF001
    assert [f.horizontalHeaderItem(c).text() for c in range(f.columnCount())] == list(outsource_admin.FILE_COLUMNS)
    got = {_cells(f, i)[0]: _cells(f, i) for i in range(f.rowCount())}
    assert set(got) == {"合同.pdf", "料单.xls", "图纸.dwg"}
    assert got["合同.pdf"] == ["合同.pdf", "合同", "2026-11-02 09:00:00", "外协甲、外协乙"]
    assert got["料单.xls"] == ["料单.xls", "料单", "2026-11-02 09:00:00", ""]
    assert page._files_note.text() == "共 3 份文件，其中 1 份发给了外协。"              # noqa: SLF001
    assert not page._share_btn.isEnabled(), "还没选中文件"                               # noqa: SLF001
    _pick_files(page, "料单.xls")
    assert page._share_btn.isEnabled()                                                 # noqa: SLF001
    # 换一单：右边跟着换
    _pick_folder(page, "JX2")
    assert [_cells(f, i)[0] for i in range(f.rowCount())] == ["别的.pdf"]


def test_a_limited_user_lists_only_the_folders_he_can_see(as_user, temp_db, server):
    as_user(LIMITED)
    page = _page()
    page.on_enter()
    assert set(_folder_rows(page)) == {"JX1", "JX3"}, "只看标过信息收集完全的"


# ---------------------------------------------------------------- 发给外协 / 收回

def test_sharing_writes_form_drafts_and_the_change_log(as_user, temp_db, server):
    from bll.store import db

    as_user(SHARER)
    page = _page()
    page.on_enter()
    _pick_folder(page, "JX1")
    _pick_files(page, "合同.pdf", "料单.xls")
    assert page.share_files() == file_shares.NO_CHANGE_SAID, "小窗开着时什么都没勾 = 没改"
    dlg = page._last_dialog                                                            # noqa: SLF001
    assert dlg is not None
    assert dlg.windowTitle() == outsource_admin.SHARE_TITLE.format(name=outsource_admin.FILES_COUNT_TEXT.format(n=2))
    assert dlg.windowTitle() == "「2 份文件」给哪几个外协看"
    assert dlg.keys() == ["wx1", "wx2"] and dlg.values() == (False, [])
    probes_pages.picker_check(dlg, "wx1", True)
    said = page.apply_share_dialog(dlg)
    assert said == file_shares.SHARED_SAID.format(files=2, people=1) == "已把 2 份文件发给 1 个外协。"
    assert page._state.text() == said                                                  # noqa: SLF001
    oid, files = temp_db["orders"]["JX1"], temp_db["files"]
    conn = db.connect()
    try:
        assert file_shares.shares_of_order(conn, oid) == {files["合同.pdf"]: ["wx1"], files["料单.xls"]: ["wx1"]}
        assert _last_log(conn, oid) == (file_shares.ACTION_SHARE, "外协可见", "外协甲", "2 份文件")
    finally:
        conn.close()
    # 两张表跟着换：右边那一列写姓名、左边那一格份数
    f = page._file_table                                                               # noqa: SLF001
    got = {_cells(f, i)[0]: _cells(f, i)[3] for i in range(f.rowCount())}
    assert got == {"合同.pdf": "外协甲", "料单.xls": "外协甲", "图纸.dwg": ""}
    assert _folder_rows(page)["JX1"][3] == "2 份"
    assert page._files_note.text() == "共 3 份文件，其中 2 份发给了外协。"              # noqa: SLF001
    assert page._order_id == oid, "重列之后还停在这一单上"                              # noqa: SLF001
    # 一份：先勾着的就是它发给了的人；窗题是它的文件名（`_exec_dialogs=False` 当场照原样写回 = 没改）
    _pick_files(page, "合同.pdf")
    assert page.share_files() == file_shares.NO_CHANGE_SAID
    assert page._last_dialog.values() == (False, ["wx1"])                              # noqa: SLF001
    assert page._last_dialog.windowTitle() == outsource_admin.SHARE_TITLE.format(name="合同.pdf")   # noqa: SLF001
    # 一份已经发了、一份没发：先勾着的是交集（空）；照这个空交集确定 = 整份换成谁都不给，那一份被收回
    # （`set_shares` 整份换的本意，与权限管理页「指定相关的人」同一口径）
    _pick_files(page, "合同.pdf", "图纸.dwg")
    assert page.share_files() == file_shares.UNSHARED_SAID.format(files=2)
    assert page._last_dialog.values() == (False, [])                                   # noqa: SLF001
    conn = db.connect()
    try:
        assert file_shares.shares_of_order(conn, oid) == {files["料单.xls"]: ["wx1"]}
    finally:
        conn.close()


def test_unchecking_everyone_takes_the_files_back(as_user, temp_db, server):
    from bll.store import db

    as_user(SHARER)
    oid, files = temp_db["orders"]["JX1"], temp_db["files"]
    conn = db.connect()
    try:
        _share(conn, oid, [files["合同.pdf"], files["图纸.dwg"]], ["wx1", "wx2"])
    finally:
        conn.close()
    page = _page()
    page.on_enter()
    _pick_folder(page, "JX1")
    _pick_files(page, "合同.pdf")
    page.share_files()
    dlg = page._last_dialog                                                            # noqa: SLF001
    assert dlg.values() == (False, ["wx1", "wx2"])
    probes_pages.picker_check(dlg, "wx1", False)
    probes_pages.picker_check(dlg, "wx2", False)
    said = page.apply_share_dialog(dlg)
    assert said == file_shares.UNSHARED_SAID.format(files=1) == "已收回 1 份文件的外协可见。"
    conn = db.connect()
    try:
        assert file_shares.shares_of_order(conn, oid) == {files["图纸.dwg"]: ["wx1", "wx2"]}
        assert _last_log(conn, oid)[:2] == (file_shares.ACTION_UNSHARE, "外协可见")
    finally:
        conn.close()
    f = page._file_table                                                               # noqa: SLF001
    got = {_cells(f, i)[0]: _cells(f, i)[3] for i in range(f.rowCount())}
    assert got == {"合同.pdf": "", "料单.xls": "", "图纸.dwg": "外协甲、外协乙"}
    assert _folder_rows(page)["JX1"][3] == "1 份"


def test_nothing_picked_is_said_and_nothing_opens(as_user, temp_db, server):
    as_user(SHARER)
    page = _page()
    page.on_enter()
    assert page.share_files() == outsource_admin.NO_FOLDER
    _pick_folder(page, "JX3")
    assert page.share_files() == outsource_admin.NO_FILES_PICKED
    assert page._last_dialog is None                                                   # noqa: SLF001


# ---------------------------------------------------------------- 外协名单

def test_an_empty_roster_is_said_and_opens_no_window(as_user, temp_db, server):
    as_user(SHARER)
    server["people"], server["why"] = [], outsource_admin.NO_OUTSOURCERS
    page = _page()
    page.on_enter()
    assert page._state.text() == outsource_admin.NO_OUTSOURCERS == "这家公司还没有外协人员。"   # noqa: SLF001
    assert set(_folder_rows(page)) == {"JX1", "JX2", "JX3"}, "页照摆"
    _pick_folder(page, "JX1")
    _pick_files(page, "合同.pdf")
    assert page.share_files() == outsource_admin.NO_OUTSOURCERS
    assert page._last_dialog is None                                                   # noqa: SLF001


def test_a_roster_that_cannot_be_read_is_said_and_names_fall_back_to_accounts(as_user, temp_db, server):
    from bll.store import db

    as_user(SHARER)
    server["people"], server["why"] = None, "连不上账号服务。"
    conn = db.connect()
    try:
        _share(conn, temp_db["orders"]["JX1"], [temp_db["files"]["合同.pdf"]], ["wx1"])
    finally:
        conn.close()
    page = _page()
    page.on_enter()
    assert page._state.text() == "连不上账号服务。"                                   # noqa: SLF001
    _pick_folder(page, "JX1")
    f = page._file_table                                                               # noqa: SLF001
    got = {_cells(f, i)[0]: _cells(f, i)[3] for i in range(f.rowCount())}
    assert got["合同.pdf"] == "wx1", "名单没有就照账号写"
    _pick_files(page, "合同.pdf")
    assert page.share_files() == "连不上账号服务。"
    assert page._last_dialog is None                                                   # noqa: SLF001


# ---------------------------------------------------------------- 搜索 / 代次

def test_search_filters_the_loaded_rows_without_the_db(as_user, temp_db, server):
    as_user(SHARER)
    page = _page()
    page.on_enter()
    _pick_folder(page, "JX1")
    before = temp_db["connects"]
    page._search.setText("jx2")                                                        # noqa: SLF001
    assert list(_folder_rows(page)) == ["JX2"]
    assert page._order_id is None and page._file_table.rowCount() == 0, "选中那一单被筛掉了，右边跟着清"   # noqa: SLF001
    page._search.setText("乙客户")                                                     # noqa: SLF001
    assert list(_folder_rows(page)) == ["JX3"]
    page._search.setText("项目")                                                       # noqa: SLF001
    assert set(_folder_rows(page)) == {"JX1", "JX2", "JX3"}
    page._search.setText("")                                                           # noqa: SLF001
    assert set(_folder_rows(page)) == {"JX1", "JX2", "JX3"}
    assert temp_db["connects"] == before, "筛的是读回来的行，一次库都没开"


def test_a_late_file_list_for_the_previous_folder_is_not_shown(as_user, temp_db, server):
    as_user(SHARER)
    page = _page()
    page.on_enter()
    captured: list = []

    def fake_run_db(key, job, *, label, on_done, ask_on_quit=False):
        captured.append((key, job, on_done))
        return True

    page._run_db = fake_run_db                                                         # noqa: SLF001
    _pick_folder(page, "JX1")
    _pick_folder(page, "JX2")
    assert [k.split(":")[0] for k, _j, _d in captured] == ["files", "files"]
    from bll.store import db

    conn = db.connect()
    try:
        first, second = (job(conn) for _k, job, _d in captured)
    finally:
        conn.close()
    captured[0][2](first, "")                        # JX1 的晚回来：不摆
    assert page._file_table.rowCount() == 0                                            # noqa: SLF001
    captured[1][2](second, "")                       # JX2 的：摆
    assert [_cells(page._file_table, i)[0] for i in range(page._file_table.rowCount())] == ["别的.pdf"]   # noqa: SLF001


def test_folders_are_listed_off_the_gui_thread(monkeypatch, as_user, temp_db, server):
    from activity import upload_tasks

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    as_user(SHARER)
    page = _page()
    page._load_folders()                                                               # noqa: SLF001
    assert upload_tasks.wait_all(5000)
    for _ in range(5):
        _app.processEvents()
        loop = QEventLoop()
        QTimer.singleShot(20, loop.quit)
        loop.exec()
    assert temp_db["threads"] == [False], "列文件夹那一次连库不在界面线程上"
    assert set(_folder_rows(page)) == {"JX1", "JX2", "JX3"}
    page.stop_workers()
