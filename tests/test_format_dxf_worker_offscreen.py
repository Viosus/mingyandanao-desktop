"""整理页转 DXF 那几条挪进后台线程 + 版式下拉晚摆（2026-10-04 卡顿排查 W08：F7-6 / F8-2 / F9-11）。

锁的口径：
- 矢量原样转（不定比例 / 按图上的比例）、描图底、自动描线、编号图五条出口都在**工作线程**上跑，
  产物照旧进右栏、按 `export` 记、转成了就通知阶段；连不上库只有一种说法（「这份产物没登记进档案：…」）；
- 转 DXF 那几条停不下来：不摆「停止」；交给出口的是原件，不是转正的副本（2026-10-21 起转着的时候确认键不灰：
  再点一次就排进队，见 `test_format_queue_offscreen.py`）；
- 「按图上的比例」第二下不再找一遍比例（用第一下找到的那个数，认这份文件的改动时间与大小），
  文件换了 / 改了才重新找；一次双击确认不了一个人还没看见的比例（铁律 2，不走模态）；
- 整理页建出来时不读 6 份版式模板（子进程里 `MainWindow()` 之后 openpyxl 不在 sys.modules），
  第一次露出来 / 眼睛小窗来借时才摆；版式表头的缓存按模板改动时间认，改了模板下一次就重读。
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])
_MADE: list = []


@pytest.fixture(autouse=True)
def _release_widgets():
    yield
    from PySide6.QtCore import QCoreApplication, QEvent, QThread

    for w in _MADE:
        try:
            for t in w.findChildren(QThread):
                t.wait(30000)
            w.deleteLater()
        except RuntimeError:
            pass
    _MADE.clear()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture()
def threaded(monkeypatch):
    """这一文件要验的正是「在线程上跑」：关掉 conftest 打开的当场跑测试缝。"""
    from activity import upload_tasks

    monkeypatch.setattr(upload_tasks, "SYNC", False)


def _page():
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    page._exec_dialogs = False                                       # noqa: SLF001
    _MADE.append(page)
    return page


def _png(path: Path) -> Path:
    from PIL import Image

    Image.new("RGB", (16, 16), "white").save(path, format="PNG")
    return path


def _wait(page, timeout: float = 20.0) -> None:
    t0 = time.monotonic()
    while page._workers() and time.monotonic() - t0 < timeout:    # noqa: SLF001
        _app.processEvents()
        time.sleep(0.01)
    for _ in range(5):
        _app.processEvents()


class _Recorder:
    """假出口：记下在哪个线程上被调、拿到了什么，写一份真文件出来。"""

    def __init__(self, out: Path, said: str) -> None:
        self.out, self.said, self.calls = out, said, []

    def __call__(self, src, conn=None, **kw):
        self.calls.append({"thread": threading.get_ident(), "src": src, "conn": conn, **kw})
        self.out.write_bytes(b"0")
        return str(self.out), self.said


def _fake_exits(monkeypatch, tmp_path):
    import bll.formats.any_export as ax
    import bll.formats.exporters as ex

    rec = {
        "pdf": _Recorder(tmp_path / "a.dxf", "已转成 DXF"),
        "underlay": _Recorder(tmp_path / "b.dxf", "描图底已生成"),
        "sketch": _Recorder(tmp_path / "c.dxf", "自动描线已生成"),
        "numbering": _Recorder(tmp_path / "d.dxf", "已导出编号图 DXF"),
    }
    monkeypatch.setattr(ex, "export_pdf_dxf", rec["pdf"])
    monkeypatch.setattr(ex, "export_underlay_dxf", rec["underlay"])
    monkeypatch.setattr(ex, "export_sketch_dxf", rec["sketch"])
    monkeypatch.setattr(ex, "export_scan_dxf", rec["numbering"])
    pngs = []

    def image_for_cad(src):
        pngs.append(threading.get_ident())
        return str(src), ""

    monkeypatch.setattr(ax, "image_for_cad", image_for_cad)
    return rec, pngs


@pytest.mark.parametrize("exit_name,method,label", [
    ("pdf", "_export_pdf_dxf", "DXF（PDF 图纸）"),
    ("underlay", "_export_underlay", "DXF（描图底）"),
    ("sketch", "_export_sketch", "DXF（自动描线）"),
    ("numbering", "_export_dxf", "DXF（编号图）"),
])
def test_each_dxf_exit_runs_off_the_gui_thread(threaded, monkeypatch, tmp_path, exit_name, method, label):
    rec, pngs = _fake_exits(monkeypatch, tmp_path)
    page = _page()
    staged = []
    monkeypatch.setattr(page, "notify_stage_changed", lambda: staged.append(1))
    src = _png(tmp_path / "src.png")
    page._source_path = str(src)                                     # noqa: SLF001
    page._rotated[str(src)] = str(tmp_path / "转正副本.pdf")          # noqa: SLF001
    if exit_name == "numbering":
        from bll.parsers.scan_table import ScanRow, ScanTable

        page._table_data = ScanTable(source_path=str(src), rows=[ScanRow(index=0, selected=True)])  # noqa: SLF001

    getattr(page, method)()
    assert page._export_worker is not None, "要在后台线程上转，不在界面线程上当场转"  # noqa: SLF001
    # 2026-10-21 转换队列：转着的时候确认键不再灰掉（再点一次就排进队），这里看的是「它是队里在转的那一条」
    assert page._running_job is not None and page._running_job.worker is page._export_worker  # noqa: SLF001
    assert page._stop_btn.isHidden(), "转 DXF 停不下来，不摆「停止」"   # noqa: SLF001
    _wait(page)

    call = rec[exit_name].calls
    assert len(call) == 1, page._hint.text()                         # noqa: SLF001
    assert call[0]["thread"] != threading.get_ident()
    assert "progress" not in call[0] and "should_stop" not in call[0], "转接把这两个收下不往下传"
    if exit_name == "numbering":
        assert call[0]["src"] is not page._table_data, "交给线程的是料单表的副本"  # noqa: SLF001
    else:
        assert call[0]["src"] == str(src), "交给出口的是原件，不是转正的副本"
    if exit_name in ("underlay", "sketch"):
        assert pngs and pngs[0] != threading.get_ident(), "落 PNG 那一步也在线程里"
    row = page._product_rows[-1]                                     # noqa: SLF001
    assert row["doc_kind"] == "export" and row["src_path"] == str(rec[exit_name].out)
    assert page._products.item(page._products.rowCount() - 1, 1).text() == label  # noqa: SLF001
    assert page._hint.text().startswith(rec[exit_name].said)         # noqa: SLF001
    assert staged == [1]
    assert page._export_worker is None                               # noqa: SLF001


def test_no_db_says_it_one_way(threaded, monkeypatch, tmp_path):
    from bll.store import db

    rec, _pngs = _fake_exits(monkeypatch, tmp_path)

    def no_db(*a, **k):
        raise OSError("连不上公司云库")

    monkeypatch.setattr(db, "connect", no_db)
    page = _page()
    page._source_path = str(_png(tmp_path / "src.png"))              # noqa: SLF001
    page._export_underlay()                                          # noqa: SLF001
    _wait(page)
    assert rec["underlay"].calls[0]["conn"] is None
    assert page._hint.text() == "描图底已生成（这份产物没登记进档案：连不上公司云库）"  # noqa: SLF001


def _fake_scale(monkeypatch, *, delay: float = 0.0):
    from bll.dwg import pdf_scale

    calls = []

    def recover_scale(src, **kw):
        calls.append(threading.get_ident())
        if delay:
            time.sleep(delay)
        return SimpleNamespace(found=True, mm_per_pt=1.763889, note_text="1:5", say="比例 1:5",
                               source="note")

    monkeypatch.setattr(pdf_scale, "recover_scale", recover_scale)
    return calls


def test_the_confirming_scaled_click_does_not_look_for_the_scale_again(threaded, monkeypatch, tmp_path):
    rec, _pngs = _fake_exits(monkeypatch, tmp_path)
    calls = _fake_scale(monkeypatch)
    page = _scaled_page_ready(monkeypatch, tmp_path)
    pdf = Path(page._source_path)                                    # noqa: SLF001

    page._export_pdf_dxf_scaled()                                    # noqa: SLF001
    # 找比例那一下另占一个位子（2026-10-21 转换队列：前一条还在转时照样能找），不占转换的那一个
    assert page._scale_worker is not None and page._export_worker is None   # noqa: SLF001
    _wait(page)
    assert len(calls) == 1 and calls[0] != threading.get_ident(), "第一下在线程里找比例"
    assert page._hint.text() == "比例 1:5"                            # noqa: SLF001
    assert page._confirm_btn.text() == "按 1:5 转换"                  # noqa: SLF001
    assert not rec["pdf"].calls, "第一下只回显，不出图"

    page._export_pdf_dxf_scaled()                                    # noqa: SLF001
    _wait(page)
    assert len(calls) == 1, "第二下用第一下找到的那个数，不再找一遍"
    assert len(rec["pdf"].calls) == 1 and rec["pdf"].calls[0]["mm_per_pt"] == 1.763889
    assert page._product_rows[-1]["doc_kind"] == "export"           # noqa: SLF001

    # 文件被改过（大小变了）：回显作废，重新找、重新回显，不按旧的数出图
    page._export_pdf_dxf_scaled()                                    # noqa: SLF001
    _wait(page)
    assert len(calls) == 2 and page._confirm_btn.text() == "按 1:5 转换"   # noqa: SLF001
    pdf.write_bytes(b"%PDF-1.4 fake, but edited")
    page._export_pdf_dxf_scaled()                                    # noqa: SLF001
    _wait(page)
    assert len(calls) == 3, "文件改过了要重新找"
    assert len(rec["pdf"].calls) == 1, "改过的文件上的比例还没回显过，不许出图"


def _scaled_page_ready(monkeypatch, tmp_path):
    """一页摆好「转 DXF / 按图上的比例」、能真用鼠标点确认键的整理页。"""
    from activity import format_activity
    import bll.formats.exporters as ex

    pdf = tmp_path / "图.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    page = _page()
    sniffed = SimpleNamespace(kind="pdf_vector", is_image_like=False, is_pdf=True, zh="矢量图纸 PDF",
                              why="", path=str(pdf))
    monkeypatch.setattr(page, "_sniff_of", lambda src: sniffed if src else None)
    monkeypatch.setattr(ex, "can_convert_pdf", lambda src, **k: (True, ""))
    page._source_path = str(pdf)                                     # noqa: SLF001
    page._source_paths = [str(pdf)]                                  # noqa: SLF001
    page.resize(900, 600)
    page.show()
    page._fmt_combo.setCurrentIndex(page._fmt_combo.findData("dxf"))  # noqa: SLF001
    i = page._layout_combo.findData("pdf_scaled")                   # noqa: SLF001
    assert i >= 0
    page._layout_combo.setCurrentIndex(i)                            # noqa: SLF001
    assert page._confirm_btn.isEnabled(), page._hint.text()          # noqa: SLF001
    assert format_activity._ConfirmMouseClock                        # noqa: SLF001
    return page


def test_a_double_click_cannot_confirm_a_scale_nobody_saw(threaded, monkeypatch, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    rec, _pngs = _fake_exits(monkeypatch, tmp_path)
    calls = _fake_scale(monkeypatch, delay=0.3)
    page = _scaled_page_ready(monkeypatch, tmp_path)
    btn = page._confirm_btn                                          # noqa: SLF001

    # 真双击到按钮上是两次「按下 + 松开」（Qt 把第二下的双击事件当按下处理）；
    # QTest.mouseDClick 在 Qt6 只发一个双击事件、按钮不出 clicked，所以照实发两次点击。
    def double_click():
        QTest.mouseClick(btn, Qt.MouseButton.LeftButton)
        QTest.mouseClick(btn, Qt.MouseButton.LeftButton)

    # 双击：第一下起了找比例的线程（确认键当场灰掉），第二下落在灰着的键上
    double_click()
    _wait(page)
    assert len(calls) == 1
    assert btn.text() == "按 1:5 转换" and not rec["pdf"].calls, "双击只找了一次比例，没出图"

    # 比例刚摆上按钮就来一次双击：一个双击间隔之内鼠标点进来的不算确认
    double_click()
    _wait(page)
    assert not rec["pdf"].calls, "比例刚出现时的双击确认不了它"
    assert btn.text() == "按 1:5 转换" and page._pending_scale is not None  # noqa: SLF001

    # 过了双击间隔再点一下：这才是看见了比例之后的确认
    time.sleep(QApplication.doubleClickInterval() / 1000.0 + 0.1)
    QTest.mouseClick(btn, Qt.MouseButton.LeftButton)
    _wait(page)
    assert len(rec["pdf"].calls) == 1 and rec["pdf"].calls[0]["mm_per_pt"] == 1.763889
    assert len(calls) == 1, "确认那一下没有再找一遍比例"
    assert btn.text() == "确认转换"


def test_quit_waits_for_a_running_dxf_job_and_its_result_is_dropped(threaded, monkeypatch, tmp_path):
    import bll.formats.exporters as ex

    out = tmp_path / "late.dxf"

    def slow(src, conn=None, **kw):
        time.sleep(0.4)
        out.write_bytes(b"0")
        return str(out), "已转成 DXF"

    monkeypatch.setattr(ex, "export_pdf_dxf", slow)
    page = _page()
    pdf = tmp_path / "图.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    page._source_path = str(pdf)                                     # noqa: SLF001
    page._export_pdf_dxf()                                           # noqa: SLF001
    assert page.workers_running()
    page.stop_workers()
    assert not page.workers_running(), "退出前等它转完，线程不许被析构"
    for _ in range(5):
        _app.processEvents()
    assert page._products.rowCount() == 0, "正在退出：排队送到的结果不再登记产物"  # noqa: SLF001
    page._export_worker = None                                       # noqa: SLF001
    assert page._run_dxf(slow, "DXF") is False, "stop_workers 之后不再起新的活"  # noqa: SLF001


# ---------------------------------------------------------------- 版式下拉晚摆（F8-2）

def test_building_the_page_reads_no_layout_template(monkeypatch):
    import bll.formats.excel_layouts as el

    read = []
    real = el.available
    monkeypatch.setattr(el, "available", lambda: read.append(1) or real())
    page = _page()
    assert not read, "建页时不读版式模板"
    assert not page._confirm_btn.isEnabled(), "框里什么都没有：确认键灰着"   # noqa: SLF001
    page.resize(900, 600)
    page.show()
    _app.processEvents()
    assert read, "第一次露出来时摆"
    assert page._layout_combo.findData("contract") >= 0               # noqa: SLF001


def test_eye_dock_borrow_and_refresh_fill_the_choices(monkeypatch):
    page = _page()
    assert page._layout_combo.count() == 0                            # noqa: SLF001
    page.compact_parts()
    assert page._layout_combo.findData("contract") >= 0, "眼睛小窗借之前先摆好"  # noqa: SLF001
    other = _page()
    other.on_enter(None)
    assert other._layout_combo.findData("order") >= 0                 # noqa: SLF001


def test_a_wanted_layout_survives_the_late_fill(monkeypatch):
    page = _page()
    page._option_wanted = "contract"                                  # noqa: SLF001
    page.refresh()
    assert page._layout_combo.currentData() == "contract", "人选过的那一条接着选上"  # noqa: SLF001


def test_layout_cache_is_keyed_by_the_template_file(monkeypatch, tmp_path):
    import shutil

    import bll.exports_contract as ec
    import bll.formats.excel_layouts as el

    real = ec.find_template("订单.xlsx")
    assert real is not None
    copy = tmp_path / "订单.xlsx"
    shutil.copy2(real, copy)
    monkeypatch.setattr(ec, "find_template", lambda name: copy if name == "订单.xlsx" else None)
    monkeypatch.setattr(el, "_LAYOUT_CACHE", {})
    opened = []
    import openpyxl

    real_load = openpyxl.load_workbook
    monkeypatch.setattr(openpyxl, "load_workbook", lambda *a, **k: opened.append(1) or real_load(*a, **k))

    first = el.load_layout("order")
    assert first.ok and len(opened) == 1
    first.columns.append("被调用方改坏的一列")
    second = el.load_layout("order")
    assert len(opened) == 1, "模板没改过：不再打开"
    assert "被调用方改坏的一列" not in second.columns, "交出去的是副本"
    os.utime(copy, ns=(time.time_ns(), time.time_ns() + 5_000_000_000))
    el.load_layout("order")
    assert len(opened) == 2, "模板改了（改动时间变了）：下一次就重读，不用重启"


_LAUNCH_SCRIPT = textwrap.dedent(r"""
    import sys
    sys.path.insert(0, sys.argv[1])
    import os
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    import main as app_main
    app_main._isolate_db_for_selftest()          # 真库、真数据盘一概不碰（同自检）
    import bll.company as company
    company.FETCH_ENABLED = False
    try:
        import bll.inbox.config as inbox_cfg
        inbox_cfg.PLANT_FETCH_ENABLED = False
    except Exception:
        pass
    from PySide6.QtWidgets import QApplication
    from activity.main_window import MainWindow
    app = QApplication(sys.argv[:1])
    window = MainWindow()
    print("OPENPYXL_AFTER_MAINWINDOW=" + str("openpyxl" in sys.modules), flush=True)
    page = window._pages["format"]
    page._ensure_choices()
    print("LAYOUTS_AFTER_FILL=" + str(page._layout_combo.findData("contract") >= 0), flush=True)
    os._exit(0)
""")


def test_main_window_does_not_load_openpyxl(tmp_path):
    """真主窗口、子进程（干净的 sys.modules）：建窗口不再顺手把 openpyxl / numpy / PIL / lxml 拖进来。"""
    script = tmp_path / "launch_probe.py"
    script.write_text(_LAUNCH_SCRIPT, encoding="utf-8")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONIOENCODING="utf-8")
    proc = subprocess.run([sys.executable, str(script), str(ROOT)], cwd=str(ROOT), env=env,
                          capture_output=True, timeout=180)
    out = proc.stdout.decode("utf-8", "replace")
    assert "OPENPYXL_AFTER_MAINWINDOW=False" in out, (out, proc.stderr.decode("utf-8", "replace")[-2000:])
    assert "LAYOUTS_AFTER_FILL=True" in out, out
