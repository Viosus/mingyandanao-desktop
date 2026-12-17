"""打开 / 预览 / 右键打开文件挪下界面线程（2026-10-04 卡顿与瘦身 W05，`activity/file_fetch.py`）。

锁的几件事：
- `fetch_then` 在 `upload_tasks.SYNC` 下当场跑完，返回的是打开之后那句话（materialize 的说明在里面）；
- 同一份正在取时再双击一次，这一下不算（materialize 只跑一次、打开只发生一次）；
- 被后来的打开顶掉的那一次取回来也不再打开；
- 取件失败（job 抛了 / 连不上库）也要清掉「正在取」，连不上库的中文原因原样交到提示条；
- `SYNC` 关掉时，界面线程上一次库都不连（资源页双击、交付页双击、右键打开所属文件三处）；
- 右键菜单弹出之前一句库都不连：没有所属文件的表照旧置灰，文件行 / 任务单行照旧亮着；
- 预览窗用完就收：真 exec 过一次图片预览、一次 PDF 预览之后，页面下面一扇 QDialog 都不剩；
- 「同步到云端」列着 500 份只在云上的文件：开一次库、一条 `IN (…)`、零条逐份主键查询。

零联网：取件全打桩 `blobs.materialize`；库是临时 sqlite。
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QTableWidget, QTableWidgetItem, QWidget  # noqa: E402

from tests import probes_pages as pp  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])


def _use_temp_db(monkeypatch, tmp_path, name: str = "ff.db") -> str:
    from bll.store import db as db_mod

    db_path = str(tmp_path / name)
    db_mod.connect(db_path).close()
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real_connect(db_path))
    return db_path


class _ConnCounter:
    """数 `db.connect()` 在哪条线程上被调了几次。"""

    def __init__(self, monkeypatch) -> None:
        from bll.store import db as db_mod

        self.by_thread: dict = {}
        real = db_mod.connect

        def counted(*a, **k):
            name = threading.current_thread().name
            self.by_thread[name] = self.by_thread.get(name, 0) + 1
            return real(*a, **k)

        monkeypatch.setattr(db_mod, "connect", counted)

    @property
    def gui(self) -> int:
        return self.by_thread.get(threading.main_thread().name, 0)

    @property
    def total(self) -> int:
        return sum(self.by_thread.values())


def _wait(cond, timeout: float = 8.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        _app.processEvents()
        if cond():
            return True
        time.sleep(0.005)
    return cond()


def _drain() -> None:
    from activity import upload_tasks

    upload_tasks.wait_all(5000)
    for _ in range(5):
        _app.processEvents()


class _Owner(QWidget):
    pass


_UNKNOWN_BYTES = bytes(range(256)) * 4                          # 认不出是什么的二进制


def _fake_materialize(tmp_path, calls: list, *, gate: threading.Event | None = None,
                      note: str = "已从云端取回 x.pdf。", data: bytes = b"x"):
    target = tmp_path / "取回的.bin"
    target.write_bytes(data)

    def fake(conn, row, **kw):
        calls.append(int(row["id"]))
        if gate is not None:
            gate.wait(8)
        return str(target), note
    return fake, target


# ---------------------------------------------------------------- fetch_then 本身

def test_sync_returns_the_sentence_after_opening_with_materialize_note(monkeypatch, tmp_path):
    from activity import file_fetch
    from bll.store import blobs

    _use_temp_db(monkeypatch, tmp_path)
    calls: list = []
    fake, target = _fake_materialize(tmp_path, calls)
    monkeypatch.setattr(blobs, "materialize", fake)
    said_box: list = []
    owner = _Owner()
    got = file_fetch.fetch_then(owner, {"id": 7, "file_name": "x.pdf"},
                                lambda path, note, extra: f"{note} 开了 {Path(path).name}",
                                say=said_box.append)
    assert calls == [7]
    assert "已从云端取回" in got and "开了" in got and target.name in got
    assert said_box[-1] == got
    assert pp.busy_keys() == frozenset()


def test_a_row_without_an_id_is_refused_without_a_task(monkeypatch, tmp_path):
    from activity import file_fetch

    counter = _ConnCounter(monkeypatch)
    got = file_fetch.fetch_then(_Owner(), {"src_path": str(tmp_path / "a.pdf")},
                                lambda *a: "不该到这里")
    assert got == file_fetch.NO_ID and counter.total == 0


def test_a_failing_fetch_clears_the_in_flight_mark_and_says_so(monkeypatch, tmp_path):
    from activity import file_fetch
    from bll.store import blobs

    _use_temp_db(monkeypatch, tmp_path)

    def boom(conn, row, **kw):
        raise RuntimeError("驱动的英文报错")

    monkeypatch.setattr(blobs, "materialize", boom)
    got = file_fetch.fetch_then(_Owner(), 3, lambda *a: "不该到这里")
    assert got == "取文件时出错了。"
    assert "RuntimeError" not in got and pp.busy_keys() == frozenset()


def test_db_unavailable_reason_reaches_the_hint(monkeypatch, tmp_path):
    from activity import file_fetch
    from bll.store import db as db_mod

    reason = "公司云库要登录之后才连：这台机器还没登录公司账号。"

    def refuse(*a, **k):
        from bll.store.dbapi import DbUnavailable

        raise DbUnavailable(reason)

    monkeypatch.setattr(db_mod, "connect", refuse)
    said: list = []
    got = file_fetch.fetch_then(_Owner(), 3, lambda *a: "不该到这里", say=said.append)
    assert reason in got and got.startswith("取文件没做成：") and said[-1] == got
    assert pp.busy_keys() == frozenset()


def test_a_second_double_click_while_fetching_is_ignored(monkeypatch, tmp_path):
    from activity import file_fetch, upload_tasks
    from bll.store import blobs

    _use_temp_db(monkeypatch, tmp_path)
    monkeypatch.setattr(upload_tasks, "SYNC", False)
    gate = threading.Event()
    calls: list = []
    fake, _target = _fake_materialize(tmp_path, calls, gate=gate)
    monkeypatch.setattr(blobs, "materialize", fake)
    opened: list = []
    owner = _Owner()
    first = file_fetch.fetch_then(owner, {"id": 9, "file_name": "图.dwg"},
                                  lambda path, note, extra: opened.append(path) or "开了")
    assert "正在取回" in first and 9 in pp.busy_keys()
    second = file_fetch.fetch_then(owner, {"id": 9, "file_name": "图.dwg"},
                                   lambda path, note, extra: opened.append(path) or "开了")
    assert second == "", "同一份正在取，再双击一次不算"
    gate.set()
    assert _wait(lambda: bool(opened))
    _drain()
    assert calls == [9] and len(opened) == 1
    assert pp.busy_keys() == frozenset()


def test_a_superseded_open_does_not_pop_up_later(monkeypatch, tmp_path):
    from activity import file_fetch, upload_tasks
    from bll.store import blobs

    _use_temp_db(monkeypatch, tmp_path)
    monkeypatch.setattr(upload_tasks, "SYNC", False)
    slow = threading.Event()
    target = tmp_path / "f.bin"
    target.write_bytes(b"x")

    def fake(conn, row, **kw):
        if int(row["id"]) == 1:
            slow.wait(8)
        return str(target), ""

    monkeypatch.setattr(blobs, "materialize", fake)
    opened: list = []
    owner = _Owner()
    file_fetch.fetch_then(owner, 1, lambda p, n, e: opened.append(1) or "1")
    file_fetch.fetch_then(owner, 2, lambda p, n, e: opened.append(2) or "2")
    assert _wait(lambda: opened == [2])
    slow.set()
    _drain()
    assert opened == [2], "先双击、后被顶掉的那一份取回来不该再打开"
    assert pp.busy_keys() == frozenset()


# ---------------------------------------------------------------- 三处入口：界面线程零连库

def test_resources_preview_opens_no_connection_on_the_gui_thread(monkeypatch, tmp_path):
    from activity import upload_tasks
    from activity.orders_activity import OrdersActivity
    from bll.store import blobs

    _use_temp_db(monkeypatch, tmp_path)
    page = OrdersActivity()
    page._exec_dialogs = False                                     # noqa: SLF001
    page._confirm_dialogs = False                                  # noqa: SLF001
    monkeypatch.setattr(upload_tasks, "SYNC", False)
    calls: list = []
    # 认不出的二进制才交电脑程序；看得出是文本 / 表 / PDF 的进半屏预览（2026-12-16）
    fake, target = _fake_materialize(tmp_path, calls, data=_UNKNOWN_BYTES)
    monkeypatch.setattr(blobs, "materialize", fake)
    opened: list = []
    monkeypatch.setattr("bll.files_open.open_file", lambda p: (opened.append(str(p)), (True, "已打开"))[1])
    counter = _ConnCounter(monkeypatch)
    said = page._preview_file({"id": 5, "file_name": "a.bin", "preview_kind": "other"})   # noqa: SLF001
    assert "正在取回" in said
    assert counter.gui == 0, "双击预览时界面线程上连了库"
    assert _wait(lambda: bool(opened))
    _drain()
    assert counter.gui == 0 and counter.total == 1
    assert opened == [str(target)] and "已打开" in page._hint.text()            # noqa: SLF001

    # 「用电脑程序打开」：同样零连库，打开过的记进 _opened_file_ids（同步到云端据它回传）
    opened.clear()
    page._open_file_row({"id": 6, "file_name": "b.bin"})                         # noqa: SLF001
    assert counter.gui == 0
    assert _wait(lambda: bool(opened))
    _drain()
    assert page._opened_file_ids.get(6) == str(target)                           # noqa: SLF001
    assert counter.gui == 0


def test_deliver_double_click_opens_no_connection_on_the_gui_thread(monkeypatch, tmp_path):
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
    calls: list = []
    fake, target = _fake_materialize(tmp_path, calls, note="已从云端取回", data=_UNKNOWN_BYTES)
    monkeypatch.setattr(blobs, "materialize", fake)
    opened: list = []
    monkeypatch.setattr("bll.files_open.open_file", lambda p: (opened.append(str(p)), (True, "已打开"))[1])
    counter = _ConnCounter(monkeypatch)
    page._open_row(item)                                                        # noqa: SLF001
    assert counter.gui == 0
    assert _wait(lambda: bool(opened))
    _drain()
    assert calls == [42] and opened == [str(target)] and counter.gui == 0
    assert "已从云端取回" in page._hint.text()                                    # noqa: SLF001


def _menu_table(kind: str, row: dict, said: list):
    from ui.widgets.table_menu import install_row_menu

    table = QTableWidget(1, 1)
    table.setItem(0, 0, QTableWidgetItem("x"))
    menu = install_row_menu(table, kind=kind, row_getter=lambda i: row if i == 0 else None,
                            on_result=said.append)
    return table, menu


def _action(menu, text: str):
    return next((a for a in menu.actions() if a.text() == text), None)


@every_row("kind,row", [
    ("kb_entry", {"id": 1, "title": "精磨"}),
    ("price_rule", {"id": 2}),
    ("knowledge_page", {"id": 3, "title": "国标"}),
    ("scan_row", {"id": 4}),
    ("check_finding", {"source_file": "D:/不存在/料单.xls"}),     # 不落库的发现：路径在行里
])
def test_right_click_on_rows_that_need_no_lookup_opens_no_connection(monkeypatch, kind, row):
    from bll.store import db as db_mod

    def refuse(*a, **k):
        raise AssertionError("弹菜单之前连了库")

    monkeypatch.setattr(db_mod, "connect", refuse)
    table, menu = _menu_table(kind, row, [])
    built = menu.build_menu(QPoint(1, 1), only=[0])
    act = _action(built, "打开所属文件")
    assert act is not None, "这一项照旧摆着"
    assert not act.isEnabled(), "没有所属文件 / 找不到就灰着"
    built.deleteLater()
    table.deleteLater()


def test_right_click_on_file_and_task_rows_opens_no_connection_but_stays_enabled(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    def refuse(*a, **k):
        raise AssertionError("弹菜单之前连了库")

    monkeypatch.setattr(db_mod, "connect", refuse)
    for kind, row in (("file", {"id": 3, "src_path": "D:/x/图.dwg", "file_name": "图.dwg"}),
                      ("task_sheet", {"id": 8, "task_no": "JX1.1"})):
        table, menu = _menu_table(kind, row, [])
        built = menu.build_menu(QPoint(1, 1), only=[0])
        # 文件表那一行本身就是文件，叫「用电脑程序打开」（2026-12-07 第 9 条）；别的表照旧「打开所属文件」
        act = _action(built, "用电脑程序打开" if kind == "file" else "打开所属文件")
        assert act is not None and act.isEnabled(), kind
        if kind == "file":
            assert _action(built, "用 CAD 打开") is not None, "CAD 那一项只看文件名后缀，不取件"
        built.deleteLater()
        table.deleteLater()


def test_a_knowledge_row_with_its_original_is_enabled_without_connecting(monkeypatch):
    """知识库「公司知识」一行挂着原件（2026-11-08）：行里带着原件编号与原名（`originals.describe` 判过看得见），
    「打开所属文件」「另存为…」亮着、一句库都不查；「另存为…」的缺省名是原名。"""
    from bll.store import db as db_mod

    def refuse(*a, **k):
        raise AssertionError("弹菜单之前连了库")

    monkeypatch.setattr(db_mod, "connect", refuse)
    got: list = []
    monkeypatch.setattr("activity.save_as.save_as", lambda parent, items, say=None: got.extend(items) or "")
    row = {"id": "db:7", "title": "中空玻璃国标", "page_id": "db:7", "file_id": 41, "file_name": "GB-T 11944-2025.pdf"}
    table, menu = _menu_table("knowledge_page", row, [])
    built = menu.build_menu(QPoint(1, 1), only=[0])
    act = _action(built, "打开所属文件")
    save = _action(built, "另存为…")
    assert act is not None and act.isEnabled()
    assert save is not None and save.isEnabled()
    save.trigger()
    assert [(i.name, i.file_id) for i in got] == [("GB-T 11944-2025.pdf", 41)]
    built.deleteLater()
    table.deleteLater()


def test_task_sheet_owner_file_is_resolved_on_click_in_the_background(monkeypatch, tmp_path):
    from activity import upload_tasks
    from bll.store import blobs
    from bll.store import db as db_mod

    db_path = _use_temp_db(monkeypatch, tmp_path)
    conn = db_mod.connect(db_path)
    fid = conn.execute("INSERT INTO files(src_path, sha256, kind) VALUES('D:/单据/任务单.pdf','t','task')").lastrowid
    tid = conn.execute("INSERT INTO task_sheets(task_no, file_id) VALUES('JX1.1', ?)", (fid,)).lastrowid
    empty = conn.execute("INSERT INTO task_sheets(task_no) VALUES('JX2.1')").lastrowid
    conn.commit()
    conn.close()

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    calls: list = []
    fake, target = _fake_materialize(tmp_path, calls, note="")
    monkeypatch.setattr(blobs, "materialize", fake)
    opened: list = []
    monkeypatch.setattr("bll.files_open.open_file", lambda p: (opened.append(str(p)), (True, "已打开"))[1])
    counter = _ConnCounter(monkeypatch)
    said: list = []
    table, menu = _menu_table("task_sheet", {"id": tid}, said)
    built = menu.build_menu(QPoint(1, 1), only=[0])
    _action(built, "打开所属文件").trigger()
    assert counter.gui == 0
    assert _wait(lambda: bool(opened))
    _drain()
    assert calls == [fid] and opened == [str(target)] and counter.gui == 0
    assert said[-1] == "已打开"
    built.deleteLater()

    # 这张任务单没有关联文件：点下去如实说，不静默
    said.clear()
    table2, menu2 = _menu_table("task_sheet", {"id": empty}, said)
    built2 = menu2.build_menu(QPoint(1, 1), only=[0])
    _action(built2, "打开所属文件").trigger()
    assert _wait(lambda: any("没有关联到任何文件" in s for s in said))
    _drain()
    built2.deleteLater()
    table.deleteLater()
    table2.deleteLater()


# ---------------------------------------------------------------- 预览窗用完就收（真 exec）

def _close_modal_soon() -> None:
    def close():
        w = QApplication.activeModalWidget()
        if w is not None:
            w.reject()
        else:
            QTimer.singleShot(20, close)
    QTimer.singleShot(50, close)


def _flush_deletes() -> None:
    kind = QEvent.Type.DeferredDelete
    kind = int(getattr(kind, "value", kind))       # PySide6 是 Python 枚举，PySide2 本身就是整数
    for _ in range(3):
        QApplication.sendPostedEvents(None, kind)
        _app.processEvents()


def test_previews_leave_no_dialog_behind_after_a_real_exec(monkeypatch, tmp_path):
    from PySide6.QtGui import QImage

    from activity.orders_activity import OrdersActivity

    _use_temp_db(monkeypatch, tmp_path)
    page = OrdersActivity()
    page._exec_dialogs = True                                       # noqa: SLF001 - 真 exec
    img = tmp_path / "照片.png"
    QImage(64, 48, QImage.Format.Format_RGB32).save(str(img))
    _close_modal_soon()
    said = page._show_fetched({"id": 1}, "image", str(img), "")     # noqa: SLF001
    assert "已预览" in said

    try:
        from ui.widgets.pdf_viewer import available
        pdf_ok = available()[0]
    except ImportError:
        pdf_ok = False
    if pdf_ok:
        from tests.test_orders_workbench_offscreen import _minimal_pdf

        pdf = tmp_path / "合同.pdf"
        _minimal_pdf(pdf)
        _close_modal_soon()
        said = page._show_fetched({"id": 2}, "pdf", str(pdf), "")   # noqa: SLF001
        assert "已预览" in said

    from docx import Document

    doc = tmp_path / "说明.docx"
    d = Document()
    d.add_paragraph("加工要求：精磨四边")
    d.save(str(doc))
    _close_modal_soon()
    said = page._show_fetched({"id": 3}, "docx", str(doc), "", "加工要求：精磨四边")   # noqa: SLF001
    assert "已预览" in said

    _flush_deletes()
    left = [d for d in page.findChildren(QDialog)]
    assert left == [], f"预览窗用完没收：{[type(d).__name__ for d in left]}"


def test_pdf_preview_connects_no_self_capturing_lambdas() -> None:
    for rel in ("ui/widgets/pdf_viewer.py", "ui/widgets/half_preview.py"):
        src = (ROOT / rel).read_text(encoding="utf-8")
        code = "\n".join(line for line in src.splitlines() if not line.strip().startswith("#"))
        assert "connect(lambda" not in code, rel


# ---------------------------------------------------------------- 同步到云端：一条 IN、零逐份

def test_sync_with_500_cloud_only_rows_makes_one_connect_and_no_per_file_select(monkeypatch, tmp_path):
    from activity.orders_activity import OrdersActivity
    from bll.store import db as db_mod

    db_path = _use_temp_db(monkeypatch, tmp_path)
    conn = db_mod.connect(db_path)
    rows = []
    for i in range(500):
        fid = conn.execute(
            "INSERT INTO files(src_path, sha256, kind, oss_key) VALUES(?,?,?,?)",
            (f"D:/别的机器/{i}.xls", f"s{i}", "material", f"erpf/blobs/{i:02d}/x{i}.xls")).lastrowid
        rows.append({"id": fid, "file_name": f"{i}.xls", "src_path": f"D:/别的机器/{i}.xls",
                     "archive_path": ""})
    conn.commit()
    conn.close()

    page = OrdersActivity()
    page._exec_dialogs = False                                       # noqa: SLF001
    page._files = rows                                               # noqa: SLF001
    monkeypatch.setattr(page, "_selected_files", lambda: [])
    monkeypatch.setattr(page, "refresh", lambda: None)                # 只数按钮这一趟自己的

    stmts: list = []
    real = db_mod.connect
    connects: list = []

    def traced(*a, **k):
        c = real(*a, **k)
        connects.append(1)
        c.set_trace_callback(stmts.append)
        return c

    monkeypatch.setattr(db_mod, "connect", traced)
    said = page.sync_files_to_cloud()
    assert "检查了 500 份文件" in said, said
    assert len(connects) == 1
    selects = [s for s in stmts if "FROM files" in s and s.lstrip().upper().startswith("SELECT")]
    assert len(selects) == 1 and " IN (" in selects[0], selects[:3]
    assert not [s for s in stmts if "WHERE id = " in s], "还在逐份按主键查"


def test_sync_resyncs_the_copy_opened_this_session(monkeypatch, tmp_path):
    """本会话「用电脑程序打开」过的那份（缓存副本）改了，同步按钮要查的是它，不再只看归档 / 原件。"""
    from activity.orders_activity import OrdersActivity
    from bll.store import blobs
    from bll.store import db as db_mod

    db_path = _use_temp_db(monkeypatch, tmp_path)
    opened = tmp_path / "cache_copy.xls"
    opened.write_bytes(b"v1")
    old = opened.stat().st_mtime
    conn = db_mod.connect(db_path)
    fid = conn.execute(
        "INSERT INTO files(src_path, sha256, kind, oss_key, mtime, size_bytes) VALUES(?,?,?,?,?,?)",
        ("D:/别的机器/a.xls", blobs.content_sha256(opened), "material", "erpf/blobs/aa/a.xls",
         old, 2)).lastrowid
    conn.commit()
    conn.close()
    opened.write_bytes(b"v2 changed")
    os.utime(opened, (old + 5, old + 5))

    seen: list = []

    def fake_resync(conn, file_id, *, client=None, local_path="", row=None):
        seen.append((int(file_id), local_path, row is not None))
        return True, "已回传"

    monkeypatch.setattr(blobs, "resync_if_changed", fake_resync)
    page = OrdersActivity()
    page._files = [{"id": fid, "file_name": "a.xls", "src_path": "D:/别的机器/a.xls",   # noqa: SLF001
                    "archive_path": ""}]
    page._opened_file_ids[fid] = str(opened)                          # noqa: SLF001
    monkeypatch.setattr(page, "_selected_files", lambda: [])
    monkeypatch.setattr(page, "refresh", lambda: None)
    said = page.sync_files_to_cloud()
    assert seen == [(fid, str(opened), True)]
    assert said.startswith("已回传 1 份改过的文件：a.xls"), said
