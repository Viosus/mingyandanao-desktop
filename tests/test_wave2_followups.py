"""卡顿与瘦身第二波的两处收尾（2026-10-04）。

- 底栏的环：`total < 0` = 不知道总量（明言AI 解析入库之后的自动核对没有字节数可报），像转圈一样转、
  字里不写百分比——原先一直挂着「自动核对 <文件名>　0%」，看着像卡住了。
- 退出确认：不搬字节的后台活（`run_task(..., transfer=False)`）说「还没做完」，不说「还没传完」。
"""

from __future__ import annotations

import threading

from PySide6.QtWidgets import QApplication
from tests import probes_shell as ps

_app = QApplication.instance() or QApplication([])


def test_footer_ring_spins_without_a_percentage_when_the_total_is_unknown():
    from ui.widgets.footer_bar import FooterBar

    bar = FooterBar()
    bar.set_progress(0, -1, "冠鲁料单.xls", "自动核对")
    assert ps.is_indeterminate(bar._ring)                                # noqa: SLF001
    text = bar._ring_text.text()                                          # noqa: SLF001
    assert text.startswith("自动核对") and "冠鲁料单.xls" in text and "%" not in text
    bar.set_progress(1, 2, "冠鲁料单.xls", "正在上传")                     # 换回定进度：照旧写百分比
    assert not ps.is_indeterminate(bar._ring) and "50%" in bar._ring_text.text()  # noqa: SLF001
    bar.clear_progress()
    assert bar._ring.isHidden()                                           # noqa: SLF001


def test_quit_note_says_not_done_for_work_that_moves_no_bytes(monkeypatch):
    from activity import upload_tasks

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    gate = threading.Event()

    def job(conn, report):
        gate.wait(5)
        return [], "", False

    monkeypatch.setattr("bll.store.db.connect", lambda *a, **k: _NoConn())
    task = upload_tasks.run_task(None, job, label="自动核对", on_done=lambda *a: None, transfer=False)
    try:
        for _ in range(100):
            if task.isRunning():
                break
            threading.Event().wait(0.01)
        note = upload_tasks.busy_quit_note()
        assert note.startswith("自动核对还没做完") and "传完" not in note
    finally:
        gate.set()
        task.wait(5000)
    assert upload_tasks.busy_quit_note() == ""


def test_quit_note_keeps_the_upload_wording_for_transfers(monkeypatch):
    from activity import upload_tasks

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    gate = threading.Event()

    def job(conn, report):
        gate.wait(5)
        return [], "", False

    monkeypatch.setattr("bll.store.db.connect", lambda *a, **k: _NoConn())
    task = upload_tasks.run_task(None, job, label="正在上传", on_done=lambda *a: None)
    try:
        for _ in range(100):
            if task.isRunning():
                break
            threading.Event().wait(0.01)
        assert "还没传完" in upload_tasks.busy_quit_note()
    finally:
        gate.set()
        task.wait(5000)


def test_read_only_jobs_do_not_ask_on_quit_and_never_hide_an_upload(monkeypatch):
    """进文件夹、列文件夹这类只读的一两秒的活（ask_on_quit=False）关窗时不为它先问；同时有上传在跑时，
    退出那句话说的是上传那一趟（「还没传完」），不被只读的那一趟顶掉（2026-10-04 第四波复核）。"""
    from activity import upload_tasks

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    monkeypatch.setattr("bll.store.db.connect", lambda *a, **k: _NoConn())
    gate = threading.Event()

    def job(conn, report):
        gate.wait(5)
        return [], "", False

    read = upload_tasks.run_task(None, job, label="打开文件夹", on_done=lambda *a: None,
                                 transfer=False, ask_on_quit=False)
    tasks = [read]
    try:
        for _ in range(100):
            if read.isRunning():
                break
            threading.Event().wait(0.01)
        assert upload_tasks.busy_quit_note() == "", "只读的活不该让关窗先问一句"
        up = upload_tasks.run_task(None, job, label="正在上传", on_done=lambda *a: None)
        tasks.append(up)
        for _ in range(100):
            if up.isRunning():
                break
            threading.Event().wait(0.01)
        note = upload_tasks.busy_quit_note()
        assert note.startswith("正在上传还没传完"), note
    finally:
        gate.set()
        for t in tasks:
            t.wait(5000)
    assert upload_tasks.busy_quit_note() == ""


class _NoConn:
    def close(self):
        pass
