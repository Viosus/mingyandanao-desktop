"""收件箱「从哪来」跳回原件那一句（`bll/inbox/source_locate`，2026-10-21，借鉴黑湖科技「图上哪一处，表里哪一项」）。

锁的是意图：
- 整段原文先找、跨行找不到再拆成几截（长的先）；太短的截不找（点亮了也不是那一处）；
- PDF 停到真有那一句的那一页、交出的那一串**就是预览窗点亮用的那一串**（同一个 pdfium search）；
- 表格停到包含那一截的那张表、那一行（行号 = 表上的行号）；
- 扫描件、图片、csv、别的档只说是什么档，不定位；找不到不停到任何一页（不定到一处不相干的字上）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.inbox import source_locate as sl  # noqa: E402
from tests.every_row import every_row


def _pdf(path: Path, pages: list[list[str]]) -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=A4)
    for lines in pages:
        y = 760
        for line in lines:
            c.setFont("Helvetica", 12)
            c.drawString(72, y, line)
            y -= 20
        c.showPage()
    c.save()
    return path


def test_needles_put_the_whole_quote_first_then_longer_pieces() -> None:
    got = sl.needles("6+12A+6 TEMPERED；EDGE POLISHED\nx")
    assert got[0] == "6+12A+6 TEMPERED；EDGE POLISHED\nx"
    assert got[1:3] == ["6+12A+6 TEMPERED", "EDGE POLISHED"]
    assert "x" not in got                          # 一个字的截不找
    assert len(got) <= sl.MAX_NEEDLES
    assert sl.needles("") == [] and sl.needles("是") == []


def test_a_pdf_quote_lands_on_the_page_that_has_it(tmp_path) -> None:
    p = _pdf(tmp_path / "a.pdf", [["ORDER JX-A"], ["GLASS 6+12A+6 TEMPERED", "EDGE POLISHED"]])
    spot = sl.locate(p, "GLASS 6+12A+6 TEMPERED")
    assert spot.kind == "pdf" and spot.page == 2 and spot.needle == "GLASS 6+12A+6 TEMPERED"
    assert spot.found
    # 整段跨行（文字层在换行处断开）：退到拆出来的那一截，长的先
    spot = sl.locate(p, "GLASS 6+12A+6 TEMPERED\nEDGE POLISHED")
    assert spot.page == 2 and spot.needle == "GLASS 6+12A+6 TEMPERED"


def test_the_needle_is_what_the_preview_window_highlights(tmp_path) -> None:
    """同一个判据：这里找得到的那一串，预览窗用的 `PageRenderer.find` 在那一页也找得到。"""
    from bll.formats.pdf_render import PageRenderer

    p = _pdf(tmp_path / "a.pdf", [["ORDER JX-A"], ["GLASS 6+12A+6 TEMPERED"]])
    spot = sl.locate(p, "6+12A+6 TEMPERED")
    r = PageRenderer(p)
    try:
        hits, rects = r.find(spot.page - 1, spot.needle)
    finally:
        r.close()
    assert hits == 1 and rects


def test_not_found_does_not_land_anywhere(tmp_path) -> None:
    p = _pdf(tmp_path / "a.pdf", [["ORDER JX-A"]])
    spot = sl.locate(p, "NOTHING LIKE THIS")
    assert spot.kind == "pdf" and spot.page is None and spot.needle == "" and not spot.found


def test_a_sheet_quote_lands_on_its_sheet_and_row(tmp_path) -> None:
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.title = "合同"
    wb.active["A1"] = "需方：冠鲁"
    ws = wb.create_sheet("料单")
    ws["A1"] = "编号"
    ws["B5"] = "BL-503 6+12A+6钢化"
    path = tmp_path / "表.xlsx"
    wb.save(path)
    spot = sl.locate(path, "6+12A+6钢化")
    assert spot.kind == "sheet" and spot.sheet == "料单" and spot.row == 5 and spot.found


@every_row("name, data, kind", [
    ("a.csv", "编号,宽,高\nBL-1,1000,2000\n".encode("utf-8"), "csv"),
    ("a.bin", b"\x00\x01\x02 not a known kind", "other"),
])
def test_other_kinds_only_say_what_they_are(tmp_path, name, data, kind) -> None:
    p = tmp_path / name
    p.write_bytes(data)
    spot = sl.locate(p, "BL-1")
    assert spot.kind == kind and not spot.found


def test_an_image_is_not_searched(tmp_path) -> None:
    from PIL import Image

    p = tmp_path / "照片.png"
    Image.new("RGB", (40, 30), (255, 255, 255)).save(p)
    spot = sl.locate(p, "6+12A+6")
    assert spot.kind == "image" and not spot.found


def test_a_missing_file_does_not_raise(tmp_path) -> None:
    spot = sl.locate(tmp_path / "没有.pdf", "x y z")
    assert not spot.found
