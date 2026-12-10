"""关窗时还在跑的后台线程：等到停，不许被析构（2026-10-04 卡顿排查实锤的闪退）。

页面起的 QThread 以页面为父；进程退出时窗口析构、里面还在跑的线程跟着被析构就是 qFatal
（0xC0000409，PySide6 与 Win7 的 PySide2 都复现过：整理页转换、明言AI 回答、文件补传、设置页 CAD 测试
四种情形）。锁的口径：
- `stop_child_threads` 请停、等到停；跑着自己事件循环的线程（缺省 `run()`）也要叫 `quit()`，不然永远等；
- 整理页 `stop_workers` 之后不再起新的活，排队送到的结果不再弹窗、不再登记产物；
- 文件补传在两份之间看停止标志；
- 真主窗口 + 真退出流程跑在子进程里，关窗时整理页还在转换，退出码必须是 0。
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QObject, QThread
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


class _Sleeper(QThread):
    def __init__(self, seconds: float, parent=None) -> None:
        super().__init__(parent)
        self._seconds = seconds

    def run(self) -> None:  # noqa: D102
        time.sleep(self._seconds)


def test_stop_child_threads_waits_until_children_have_stopped(app):
    from activity.main_window import child_threads_running, stop_child_threads

    root = QObject()
    t = _Sleeper(0.3, root)
    t.start()
    assert child_threads_running(root)
    assert stop_child_threads(root) == 1
    assert not t.isRunning() and not child_threads_running(root)


def test_stop_child_threads_also_quits_a_thread_running_its_own_event_loop(app):
    from activity.main_window import stop_child_threads

    root = QObject()
    t = QThread(root)                 # 缺省 run() = exec()：不叫 quit() 永远不会停
    t.start()
    t0 = time.monotonic()
    stop_child_threads(root)
    assert not t.isRunning() and time.monotonic() - t0 < 5


def test_format_page_stop_workers_waits_and_then_starts_nothing(app, monkeypatch):
    from activity import format_activity
    from activity.format_activity import FormatActivity, _ExportWorker

    page = FormatActivity()
    page._exec_dialogs = False                                       # noqa: SLF001

    def slow(src, conn=None, progress=None, should_stop=None, **kw):
        t0 = time.monotonic()
        while time.monotonic() - t0 < 0.4 and not (should_stop and should_stop()):
            time.sleep(0.02)
        return "", "停了"

    page._export_worker = _ExportWorker(slow, "x", page)             # noqa: SLF001
    page._export_worker.start()                                      # noqa: SLF001
    assert page.workers_running()
    page.stop_workers()
    assert not page.workers_running() and page._closing             # noqa: SLF001

    started = []
    monkeypatch.setattr(format_activity, "_ExportWorker",
                        lambda *a, **k: started.append(a) or (_ for _ in ()).throw(AssertionError("不该再起")))
    page._export_worker = None                                       # noqa: SLF001
    page._run_export(slow, "文字")                                   # noqa: SLF001
    assert not started, "正在退出：不再起新的后台活"

    asked = []
    monkeypatch.setattr(page, "_hint", type("H", (), {"setText": lambda self, s: asked.append(s)})())
    page._on_doc_planned(object(), "", "合同")                       # noqa: SLF001
    page._on_export_done("", "转好了", "txt")                        # noqa: SLF001
    assert not asked, "排队送到的结果在退出时一律不处理（不弹窗、不登记产物、不改提示条）"


def test_blob_sweep_stops_between_files(monkeypatch):
    from bll.store import blobs, oss

    monkeypatch.setattr(oss, "load_client", lambda: object())
    done = []

    def fake_upload(conn, fid, client=None):
        done.append(fid)
        return True, ""

    monkeypatch.setattr(blobs, "upload_file", fake_upload)
    # 这四行都当成本体在这台电脑上（2026-11-23 起补传只传这台电脑拿得出内容的，见 blobs._here_to_send）
    monkeypatch.setattr(blobs, "_here_to_send", lambda _row: True)

    class _Rows:
        def fetchall(self):
            return [{"id": i} for i in (1, 2, 3, 4)]

    class _Conn:
        def execute(self, *a, **k):
            return _Rows()

    ok, bad, _said = blobs.upload_pending(_Conn(), should_stop=lambda: len(done) >= 2)
    assert done == [1, 2] and ok == 2 and bad == 0, "传到一半的那一份传完，下一份之前停"


_EXIT_SCRIPT = textwrap.dedent(r"""
    import sys, time
    sys.path.insert(0, sys.argv[1])
    import os
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    import main as app_main
    app_main._isolate_db_for_selftest()          # 真库、真数据盘一概不碰（同自检）
    import bll.company as company
    company.FETCH_ENABLED = False
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from activity.main_window import MainWindow
    from activity.format_activity import _ExportWorker
    app = QApplication(sys.argv[:1])
    window = MainWindow()
    window.show()

    def start_job():
        page = window._pages["format"]
        def slow(src, conn=None, progress=None, should_stop=None, **kw):
            time.sleep(1.5)                       # 不看停止标志：像一次读图 / 渲染
            return "", "done"
        page._export_worker = _ExportWorker(slow, "x", page)
        page._export_worker.start()
        QTimer.singleShot(200, window.close)

    QTimer.singleShot(200, start_job)
    rc = app_main._run_event_loop(app)
    sys.exit(rc)
""")


def test_quitting_while_the_format_page_converts_exits_cleanly(tmp_path):
    """真主窗口、真 closeEvent、真 `_run_event_loop`：改之前这里退出码是 0xC0000409。"""
    script = tmp_path / "quit_probe.py"
    script.write_text(_EXIT_SCRIPT, encoding="utf-8")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONIOENCODING="utf-8")
    proc = subprocess.run([sys.executable, str(script), str(ROOT)], cwd=str(ROOT), env=env,
                          capture_output=True, timeout=120)
    assert proc.returncode == 0, (proc.returncode, proc.stderr.decode("utf-8", "replace")[-2000:])
