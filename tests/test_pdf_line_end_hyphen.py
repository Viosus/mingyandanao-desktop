"""PDF 上行尾断字的「-」：读 PDF 的每一条路都照 pdfium 自己的断字标记换回「-」，只此一处（2026-12-14）。

用户问「读 PDF 能不能避开连字符的干扰」查出来的：pdfium 遇到一行末尾紧贴在字母 / 数字后面的「-」、下一行接着写，
抽整页文字时自己把两行接上，只把那个「-」记成 U+FFFE（逐字取码是 0x02，`FPDFText_IsHyphen` 为真）。
本行业里这样折行的全是编号与图号（samples/ReportServer.pdf 380 页里 87 处）。原先只有读图号与 AI 核对两处各自换回「-」，
整理 / 明言AI / AI审单 / 核对框交给模型的是记号本身，国标导入照原样存库，照原样排版要裁图问模型；
pdfplumber 划的表里同样的折行接成了「SQZS- LWDBL-05」（中间多一个空格）。
现在：整页文字走 `content.page_text`、逐字取码走 `content.char_code`、表里一格走 `content._cell_text`。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from bll.formats import content

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "samples" / "ReportServer.pdf"


def _pdf(tmp_path, lines: list[str]) -> Path:
    """reportlab 造一页：一行一段，行距 14pt（pdfium 认行尾断字要两行挨着）。"""
    canvas_mod = pytest.importorskip("reportlab.pdfgen.canvas")
    path = tmp_path / "hyphen.pdf"
    c = canvas_mod.Canvas(str(path))
    y = 800
    for line in lines:
        c.drawString(72, y, line)
        y -= 14
    c.save()
    return path


def test_page_text_turns_the_line_end_marker_back_into_a_hyphen(tmp_path):
    path = _pdf(tmp_path, ["HNMK-", "HDMLC20260723001", "width 1200 -", "height 800", "A-1 B-2"])
    pages, total, why = content._pdf_text_pages(path, 5)                   # noqa: SLF001
    text = pages[0][1]
    assert total == 1 and not why
    assert "HNMK-HDMLC20260723001" in text, text
    assert "\ufffe" not in text
    assert "width 1200 -" in text and "height 800" in text, "前面隔着空格的「-」不是断字，两行不接"


def test_char_code_gives_the_hyphen_for_the_marked_char(tmp_path):
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    path = _pdf(tmp_path, ["BLJG-", "201"])
    doc = pdfium.PdfDocument(str(path))
    try:
        tp = doc[0].get_textpage()
        try:
            codes = [content.char_code(raw, tp.raw, i) for i in range(tp.count_chars())
                     if raw.FPDFText_IsGenerated(tp.raw, i) != 1]
        finally:
            tp.close()
    finally:
        doc.close()
    assert "".join(chr(c) for c in codes) == "BLJG-201"


@pytest.mark.parametrize(("cell", "want"), [
    ("GL01b-01-07/SQZS-\nLWDBL-05", "GL01b-01-07/SQZS-LWDBL-05"),
    ("图号：BLJG-GLV-\n02-a", "图号：BLJG-GLV-02-a"),
    ("1200 -\n800", "1200 - 800"),                 # 「-」前面隔着空格：不是断字
    ("钢化\n磨边", "钢化 磨边"),                    # 别的折行照旧换成空格
    ("1、钢化\n2、磨边", "1、钢化 2、磨边"),
    (None, ""),
])
def test_cell_text_joins_a_code_wrapped_after_a_hyphen(cell, want):
    assert content._cell_text(cell) == want                               # noqa: SLF001


@pytest.mark.skipif(not REPORT.is_file(), reason="samples/ 里没有 ReportServer.pdf（真实客户单据不进 git）")
def test_the_production_order_pdf_reads_its_wrapped_glass_numbers_whole():
    """真单据第 205 页：楼层编号「GL01b-01-07/SQZS-」折到下一行「LWDBL-05」。原先正文里是 U+FFFE、表里是「SQZS- LWDBL-05」。"""
    pages, _total, why = content._pdf_text_pages(REPORT, 205)              # noqa: SLF001
    assert not why
    text = dict(pages)[205]
    assert "GL01b-01-07/SQZS-LWDBL-05" in text and "\ufffe" not in text
    tables, _tilted = content._pdf_tables(REPORT, content._cfg(), [205])  # noqa: SLF001
    cells = [c for grid in tables.get(205, []) for row in grid for c in row]
    assert "GL01b-01-07/SQZS-LWDBL-05" in cells, [c for c in cells if "SQZS" in c]
    assert not any(re.search(r"[0-9A-Za-z]- [0-9A-Za-z]", c) for c in cells if "SQZS" in c)


#: 直接取 pdfium 文字的地方只许是这两个帮手；`auto_orient` 逐字取码只为数字的朝向（断字的「-」当空白也一样），不算读字
_ALLOWED = {
    "get_text_range(": {"bll/formats/content.py"},
    "FPDFText_GetUnicode(": {"bll/formats/content.py", "bll/formats/auto_orient.py"},
}


def test_every_pdfium_text_read_goes_through_the_one_place():
    hits: dict[str, set[str]] = {k: set() for k in _ALLOWED}
    for path in (ROOT / "bll").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(ROOT).as_posix()
        for needle in _ALLOWED:
            if needle in text:
                hits[needle].add(rel)
    for needle, allowed in _ALLOWED.items():
        assert hits[needle] <= allowed, (f"{needle} 只许在 {sorted(allowed)}，别处走 content.page_text / char_code："
                                         f"{sorted(hits[needle] - allowed)}")
    src = (ROOT / "bll/formats/content.py").read_text(encoding="utf-8")
    assert src.count("get_text_range(") == 1 and src.count("FPDFText_GetUnicode(") == 1
