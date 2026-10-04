"""导入按内容判档之后的路由（2026-10-04 卡顿与瘦身 W09）。

- 矢量图纸 PDF（文件名再像任务单也一样）只登记档案、说清为什么，不交给任务单解析器；
- 既没有任务单号、也没有明细的页不存（价目表 PDF 一次存出过 32 张空壳任务单），也不说成「读出了任务单」；
- 带任务单号、没有明细的页照存（多页任务单的备注常常只在最后一页，复核实见）；
- 画满表格线、判档过了「图纸」那道线的真实任务单页照样按任务单入库；
- 备注回填出任何错都不把导入拖黄。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.sources import importer  # noqa: E402
from bll.store import db as db_mod  # noqa: E402
from schemas.order import TaskLine, TaskSheet  # noqa: E402
from tests.test_detect_adapter import make_text_pdf, make_vector_pdf  # noqa: E402


@pytest.fixture
def conn(tmp_path, monkeypatch):
    from bll import config as cfg_mod

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    monkeypatch.setattr(cfg_mod, "load_app_config", lambda: {"data_root": str(tmp_path / "data")})
    monkeypatch.setattr(importer, "_upload_to_cloud", lambda *a, **k: "")
    c = db_mod.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _count(conn, table: str) -> int:
    return int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


def test_vector_drawing_pdf_is_registered_only_and_says_why(conn, tmp_path, monkeypatch):
    import bll.parsers.pdf_task_sheet as pts

    def boom(*_a, **_k):
        raise AssertionError("矢量图纸 PDF 又被交给了任务单解析器")

    monkeypatch.setattr(pts, "parse_task_sheets", boom)
    pdf = make_vector_pdf(tmp_path / "JX260801001 生产任务单.pdf")
    res = importer.import_file(conn, pdf, parse=True)
    assert res.ok and res.file_id and not res.parsed
    assert res.fmt == "pdf_vector"
    assert "矢量图纸" in res.message and "pdf_vector" not in res.message
    assert _count(conn, "task_sheets") == 0
    assert _count(conn, "files") == 1


def test_pages_without_task_number_or_lines_are_not_saved(conn, tmp_path, monkeypatch):
    """价目表那种：解析器每页出一张，一个任务单号都没有、一行明细都没有——一张不存，
    也不许说「按生产任务单读出 32 张」（一页都不是任务单，复核实见）。"""
    import bll.parsers.pdf_task_sheet as pts

    pdf = make_text_pdf(tmp_path / "价目表.pdf")
    monkeypatch.setattr(pts, "parse_task_sheets", lambda _p: [TaskSheet() for _ in range(32)])
    res = importer.import_file(conn, pdf, parse=True)
    assert res.fmt == "pdf_text" and not res.parsed
    assert "没读出生产任务单" in res.message and "32" not in res.message
    assert _count(conn, "task_sheets") == 0
    assert _count(conn, "files") == 1


def test_a_task_sheet_page_with_no_lines_keeps_its_remarks(conn, tmp_path, monkeypatch):
    """多页任务单的「加工要求 / 备注」与送货地址常常只印在最后一页，那一页没有明细
    （ReportServer.pdf 里 JX260814015.1 第 207 页）。带任务单号的页一张都不许丢。"""
    import bll.parsers.pdf_task_sheet as pts

    pdf = make_text_pdf(tmp_path / "任务单.pdf")
    first = TaskSheet(task_no="JX260814015.1", page_no=1,
                      lines=[TaskLine(glass_no="BL-1", width_mm=1000, height_mm=500, qty=1)])
    last = TaskSheet(task_no="JX260814015.1", page_no=2, remark_raw="包装：铁架；送货：天津")
    monkeypatch.setattr(pts, "parse_task_sheets", lambda _p: [first, last])
    res = importer.import_file(conn, pdf, parse=True)
    assert res.parsed and "2 张" in res.message and "另有" not in res.message
    rows = conn.execute("SELECT remark_raw FROM task_sheets ORDER BY id").fetchall()
    assert [r[0] for r in rows] == ["", "包装：铁架；送货：天津"]


def test_only_real_task_sheet_pages_are_saved_and_the_rest_are_counted(conn, tmp_path, monkeypatch):
    import bll.parsers.pdf_task_sheet as pts

    pdf = make_text_pdf(tmp_path / "任务单.pdf")
    full = TaskSheet(task_no="LS-1.1", lines=[TaskLine(glass_no="BL-1", width_mm=1000, height_mm=500,
                                                     qty=1)])
    monkeypatch.setattr(pts, "parse_task_sheets", lambda _p: [full, TaskSheet()])
    res = importer.import_file(conn, pdf, parse=True)
    assert res.parsed
    assert "1 张" in res.message and "另有 1 页没有任务单号也没有明细" in res.message
    assert _count(conn, "task_sheets") == 1


def test_a_dense_real_task_sheet_page_is_imported_as_a_task_sheet(conn, tmp_path):
    """画满表格线的真实任务单页（路径分段 2879，过了「图纸」那道线）照样按任务单入库。"""
    from tests.test_detect_adapter import _dense_task_sheet_page

    page = _dense_task_sheet_page(tmp_path)
    if page is None:
        pytest.skip("samples/ReportServer.pdf 不在（真实客户数据，不进 git）")
    pdf = page.rename(page.with_suffix(".pdf"))
    res = importer.import_file(conn, pdf, parse=True)
    assert res.fmt == "pdf_text" and res.parsed, res.message
    assert "矢量图纸" not in res.message
    assert _count(conn, "task_sheets") == 1
    lines = conn.execute("SELECT COUNT(*) FROM task_lines").fetchone()[0]
    assert lines == 38


def test_a_failing_backfill_never_fails_the_import(conn, tmp_path, monkeypatch):
    import bll.parsers.pdf_task_sheet as pts
    import bll.remarks.backfill as backfill

    pdf = make_text_pdf(tmp_path / "任务单.pdf")
    full = TaskSheet(task_no="LS-3.1", remark_raw="钢化：均质",
                     lines=[TaskLine(glass_no="BL-2", width_mm=900, height_mm=600, qty=2)])
    monkeypatch.setattr(pts, "parse_task_sheets", lambda _p: [full])

    def boom(_conn):
        raise RuntimeError("坏了")

    monkeypatch.setattr(backfill, "backfill_all", boom)
    res = importer.import_file(conn, pdf, parse=True)
    assert res.ok and res.parsed
    assert "没跑成" in res.message
    assert _count(conn, "task_sheets") == 1
