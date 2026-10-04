"""读图纸 / PDF 有上限那一轮（W07）复核修掉的几处（2026-10-04）。

- 长的文字版 PDF（说明书、报价单）先被任务单解析器整份逐页读完、再被页数上限拒掉——上限等于没设；
  而且每份都挂一句「按生产任务单读出 N 张……」，把它说成了任务单；
- 核对框里的 DWG 转换停不下来，关窗要干等转换器转完；
- 等同一张图的产物锁时按「停止」不管用；停在「审核并修复」那一趟时半截 DXF 留在缓存里；
- 收件箱那条自动的路（`content.read_content`）读图纸没有上限；
- DWG 转成了而 DXF 打不开，被说成「转成 DXF 那一步没成」；
- 从读取备忘里取出来的大图纸也收一次垃圾。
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

from bll import drawings  # noqa: E402
from bll.check import from_files  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh_memo():
    from_files.clear_read_memo()
    yield
    from_files.clear_read_memo()


def _limits(monkeypatch, **section) -> None:
    import bll.config as cfg_mod

    monkeypatch.setattr(cfg_mod, "load_check_rules", lambda: {"auto_read": dict(section)})


def _text_pdf(tmp_path: Path, pages: int, name: str = "说明书.pdf") -> Path:
    canvas_mod = pytest.importorskip("reportlab.pdfgen.canvas")
    path = tmp_path / name
    c = canvas_mod.Canvas(str(path))
    for n in range(pages):
        c.drawString(72, 800, f"manual page {n + 1} some text here")
        c.showPage()
    c.save()
    return path


def _dxf(tmp_path: Path, name: str = "图.dxf") -> Path:
    ezdxf = pytest.importorskip("ezdxf")
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    for i in range(20):
        msp.add_line((0, i * 10), (100, i * 10))
    msp.add_text("图号：BLJG-201", dxfattribs={"height": 5}).set_placement((0, -20))
    path = tmp_path / name
    doc.saveas(str(path))
    return path


_COMPLETE = "  0\nSECTION\n  0\nENDSEC\n  0\nEOF\n"


# ---------------------------------------------------------------- 长文字 PDF 不先整份按任务单解析

def test_a_long_non_task_sheet_pdf_is_not_fully_parsed_before_the_page_cap(tmp_path, monkeypatch):
    import bll.parsers.pdf_task_sheet as ts

    path = _text_pdf(tmp_path, pages=5)
    _limits(monkeypatch, max_pdf_pages=3)
    monkeypatch.setattr("bll.parsers.pdf_contract.is_contract_pdf", lambda p: False)
    pages = []
    real_page = ts.parse_task_sheet_page

    def _spy_page(page, no):
        pages.append(no)
        return real_page(page, no)

    def _no_full(_p):
        raise AssertionError("超过上限、第 1 页又不像任务单，不该整份按任务单解析")

    monkeypatch.setattr(ts, "parse_task_sheet_page", _spy_page)
    monkeypatch.setattr(ts, "parse_task_sheets", _no_full)
    box = from_files.read_box([path], label="核对框 1")
    bf = box.files[0]
    assert pages == [1], "只试读第 1 页"
    assert box.task_sheets == [] and not bf.read
    assert bf.note == "这份 PDF 有 5 页，超过自动读取的上限 3 页，这一次没有读。"


def test_a_long_pdf_whose_first_page_is_a_task_sheet_is_still_read_whole(tmp_path, monkeypatch):
    """真任务单不受页数上限（用户拍板）：第 1 页认得出就整份读。"""
    from schemas.order import TaskLine, TaskSheet

    path = _text_pdf(tmp_path, pages=5)
    _limits(monkeypatch, max_pdf_pages=3)
    monkeypatch.setattr("bll.parsers.pdf_contract.is_contract_pdf", lambda p: False)
    monkeypatch.setattr(from_files, "_first_page_looks_like_task_sheet", lambda p: True)
    sheet = TaskSheet(task_no="JX260101001.1",
                      lines=[TaskLine(glass_no="A-1", width_mm=1000, height_mm=2000, qty=1)])
    monkeypatch.setattr("bll.parsers.pdf_task_sheet.parse_task_sheets", lambda p: [sheet] * 5)
    box = from_files.read_box([path], label="核对框 1")
    assert len(box.task_sheets) == 5 and box.files[0].doc_kind == "task_sheet"


def test_first_page_probe_recognises_a_task_number(tmp_path, monkeypatch):
    from schemas.order import TaskSheet

    path = _text_pdf(tmp_path, pages=2)
    monkeypatch.setattr("bll.parsers.pdf_task_sheet.parse_task_sheet_page",
                        lambda page, no: TaskSheet(task_no="JX260101001.1"))
    assert from_files._first_page_looks_like_task_sheet(path) is True
    monkeypatch.setattr("bll.parsers.pdf_task_sheet.parse_task_sheet_page",
                        lambda page, no: TaskSheet())
    assert from_files._first_page_looks_like_task_sheet(path) is False


def test_the_not_a_task_sheet_lead_is_only_for_pages_that_look_like_one(tmp_path, monkeypatch):
    """parse_task_sheets 对任何 PDF 都每页交一张：没认出单号的，不许说成「按生产任务单读出」。"""
    from schemas.order import TaskSheet

    path = _text_pdf(tmp_path, pages=2)
    monkeypatch.setattr("bll.parsers.pdf_contract.is_contract_pdf", lambda p: False)
    monkeypatch.setattr("bll.parsers.pdf_task_sheet.parse_task_sheets",
                        lambda p: [TaskSheet(), TaskSheet()])
    box = from_files.read_box([path], label="核对框 1")
    assert "按生产任务单" not in box.files[0].note
    assert "任务单" not in box.summary_text()


# ---------------------------------------------------------------- 核对框里的 DWG 能停

def test_read_box_hands_its_stop_to_the_dwg_reader_and_skips_the_rest(tmp_path, monkeypatch):
    dwg = tmp_path / "图.dwg"
    dwg.write_bytes(b"AC1032" + b"\x00" * 200)
    other = _dxf(tmp_path, "另一张.dxf")
    pressed = {"v": False}
    seen = {}

    def _fake_open(path, **kw):
        seen.update(kw)
        pressed["v"] = True             # 转换途中人按了停止
        return drawings.AnyDrawing(path=str(path), fmt=kw.get("fmt", ""), note="已停下，这一次没有读。")

    monkeypatch.setattr(drawings, "open_any_drawing", _fake_open)
    box = from_files.read_box([dwg, other], label="核对框 1", should_stop=lambda: pressed["v"])
    assert callable(seen.get("should_stop")) and seen["should_stop"]() is True
    assert [f.note for f in box.files][1] == "已停下，这一次没有读。"
    assert box.drawings and len(box.drawings) == 1, "按下之后没读的那份不再读"


def test_read_box_on_a_qthread_stops_when_the_thread_is_asked_to(tmp_path, monkeypatch):
    """核对页的工作线程不用改：read_box 自己问当前 QThread 有没有被请停（关窗时 stop_child_threads 就是这么请的）。"""
    from PySide6.QtCore import QThread

    dwg = tmp_path / "图.dwg"
    dwg.write_bytes(b"AC1032" + b"\x00" * 200)
    out = {}

    def _fake_open(path, **kw):
        stop = kw.get("should_stop")
        t0 = time.monotonic()
        while stop is not None and not stop() and time.monotonic() - t0 < 5:
            time.sleep(0.02)
        out["stopped"] = bool(stop and stop())
        return drawings.AnyDrawing(path=str(path), fmt="dwg", note="已停下，这一次没有读。")

    monkeypatch.setattr(drawings, "open_any_drawing", _fake_open)

    class _Worker(QThread):
        def run(self):
            from_files.read_box([dwg], label="核对框 1")

    w = _Worker()
    w.start()
    time.sleep(0.2)
    w.requestInterruption()
    assert w.wait(5000)
    assert out.get("stopped") is True


def test_read_box_off_qt_threads_has_no_stop(tmp_path, monkeypatch):
    got = {}

    def _fake_open(path, **kw):
        got.update(kw)
        return drawings.AnyDrawing(path=str(path), fmt="dwg")

    dwg = tmp_path / "图.dwg"
    dwg.write_bytes(b"AC1032" + b"\x00" * 200)
    monkeypatch.setattr(drawings, "open_any_drawing", _fake_open)
    monkeypatch.delitem(sys.modules, "PySide6.QtCore", raising=False)
    from_files.read_box([dwg], label="核对框 1")
    assert "should_stop" not in got


def test_open_any_drawing_passes_stop_to_the_dwg_conversion(tmp_path, monkeypatch):
    import bll.dwg.service as svc
    from bll.dwg.channels import DwgStopped

    dwg = tmp_path / "图.dwg"
    dwg.write_bytes(b"AC1032" + b"\x00" * 200)
    got = {}

    def _conv(src, **kw):
        got.update(kw)
        raise DwgStopped()

    monkeypatch.setattr(svc, "convert_dwg_to_dxf", _conv)
    stop = lambda: True  # noqa: E731
    doc = drawings.open_any_drawing(dwg, fmt="dwg", automatic=True, should_stop=stop)
    assert got.get("should_stop") is stop
    assert not doc.readable and doc.note == "已停下，这一次没有读。"


# ---------------------------------------------------------------- 产物锁与审核修复

class _SlowChannel:
    name = "fake"
    label = "假的转换器"

    def __init__(self, delay: float) -> None:
        self.delay = delay

    def available(self):
        return True, ""

    def require(self):
        return None

    def dwg_to_dxf(self, src, out, **_kw):
        time.sleep(self.delay)
        tmp = Path(out).with_name(Path(out).name + ".w")
        tmp.write_text(_COMPLETE, encoding="utf-8")
        os.replace(str(tmp), str(out))
        return out


def test_a_job_waiting_for_the_lock_stops_when_asked(tmp_path, monkeypatch):
    import bll.dwg.service as svc
    from bll.dwg.channels import DwgStopped

    src = tmp_path / "图.dwg"
    src.write_bytes(b"AC1032" + b"\x01" * 100)
    monkeypatch.setattr(svc, "get_channel", lambda cfg=None: _SlowChannel(2.0))
    monkeypatch.setattr(svc, "_cache_root", lambda: tmp_path / "cache")
    a = threading.Thread(target=lambda: svc.convert_dwg_to_dxf(src))
    a.start()
    time.sleep(0.3)
    t0 = time.monotonic()
    with pytest.raises(DwgStopped):
        svc.convert_dwg_to_dxf(src, should_stop=lambda: True)
    assert time.monotonic() - t0 < 1.0, "等锁时按停止要当场停，不许干等那边转完"
    a.join(10)


def test_stopping_during_the_audit_retry_leaves_no_half_dxf(tmp_path, monkeypatch):
    import bll.dwg.service as svc
    from bll.dwg.channels import DwgStopped

    src = tmp_path / "图.dwg"
    src.write_bytes(b"AC1032" + b"\x02" * 100)

    class _HalfThenStop:
        name = "oda"
        label = "假的"

        def require(self):
            return None

        def dwg_to_dxf(self, s, out, **kw):
            if kw.get("audit"):
                raise DwgStopped()
            Path(out).write_text("  0\nSECTION\n", encoding="utf-8")   # 半截：没有 EOF

    monkeypatch.setattr(svc, "get_channel", lambda cfg=None: _HalfThenStop())
    monkeypatch.setattr(svc, "_cache_root", lambda: tmp_path / "cache")
    monkeypatch.setattr(svc, "_is_oda", lambda ch: True)
    monkeypatch.setattr(svc, "_audit_retry_enabled", lambda: True)
    with pytest.raises(DwgStopped):
        svc.convert_dwg_to_dxf(src, should_stop=lambda: False)
    leftovers = list((tmp_path / "cache" / "dxf").glob("*.dxf"))
    assert leftovers == [], "停下来缓存里什么都不留"


# ---------------------------------------------------------------- 收件箱那条自动的路有上限

def test_read_content_automatic_refuses_a_big_dxf_without_parsing(tmp_path, monkeypatch):
    import ezdxf

    from bll.formats.content import read_content

    path = _dxf(tmp_path)
    _limits(monkeypatch, max_dxf_mb=0.001)
    calls = []
    real = ezdxf.readfile

    def _spy(*a, **k):
        calls.append(a)
        return real(*a, **k)

    monkeypatch.setattr(ezdxf, "readfile", _spy)
    got = read_content(path, automatic=True)
    assert calls == [], "超过上限就不该开始解析"
    assert not got.ok
    assert got.note.endswith("超过自动读取的上限 0.001 MB，这一次没有读。")
    assert got.note.startswith("这份 DXF 图纸有")
    # 人自己点的转换（不带 automatic）不受限
    full = read_content(path)
    assert full.ok and "BLJG-201" in full.text


def test_read_contents_passes_automatic_through(tmp_path, monkeypatch):
    from bll.formats.content import read_contents

    a = _dxf(tmp_path, "甲.dxf")
    b = _dxf(tmp_path, "乙.dxf")
    _limits(monkeypatch, max_dxf_mb=0.001)
    got = read_contents([a, b], automatic=True)
    assert not got.ok and "超过自动读取的上限" in got.note + "".join(got.flags)


def test_a_converted_dwg_whose_dxf_will_not_open_is_not_called_a_failed_conversion(tmp_path, monkeypatch):
    import bll.dwg.service as svc
    from bll.formats.content import read_content

    dwg = tmp_path / "图.dwg"
    dwg.write_bytes(b"AC1032" + b"\x00" * 200)
    bad = tmp_path / "坏.dxf"
    bad.write_text("这不是 DXF", encoding="utf-8")
    calls = []
    monkeypatch.setattr(svc, "resolve_dxf_path", lambda p, **k: (bad, ""))
    monkeypatch.setattr(svc, "convert_dwg_to_dxf", lambda *a, **k: calls.append(1))
    monkeypatch.setattr(svc, "channel_status", lambda: {"ok": True})
    got = read_content(dwg)
    assert not got.ok
    assert got.note == "这份图纸打不开（文件可能损坏，或者是这个版本还读不了）。"
    assert "转成 DXF 那一步没成" not in got.note
    assert not any("需先转 DXF" in f for f in got.flags)
    assert calls == []


# ---------------------------------------------------------------- 只为真解析过的图纸收垃圾

def test_gc_runs_only_for_drawings_parsed_in_this_call(tmp_path, monkeypatch):
    import gc

    path = _dxf(tmp_path)
    monkeypatch.setattr(from_files, "_GC_AFTER_DXF_MB", 1e-6)
    calls = []
    monkeypatch.setattr(gc, "collect", lambda *a, **k: calls.append(1) or 0)
    from_files.read_box([path], label="核对框 1")
    assert calls == [1]
    from_files.read_box([path], label="核对框 1")          # 从备忘取的：这一趟没解析
    assert calls == [1]


# ---------------------------------------------------------------- 读取备忘认配置

def test_changing_the_auto_read_cap_rereads_an_unchanged_file(tmp_path, monkeypatch):
    path = _dxf(tmp_path)
    _limits(monkeypatch, max_dxf_mb=0.001)
    first = from_files.read_box([path], label="核对框 1")
    assert not first.files[0].read
    _limits(monkeypatch, max_dxf_mb=80)                    # 改了上限：文件没动也要按新配置重读
    second = from_files.read_box([path], label="核对框 1")
    assert second.files[0].read and "BLJG-201" in second.drawings[0].drawing_nos
