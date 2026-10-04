"""有文字层的 PDF 读图号：pdfium、不拖垮整单（bll/drawings._open_pdf_text，2026-10-04 卡顿排查）。

原先逐页 pdfplumber 不释放缓存：380 页的任务单 35 秒 / +0.9 GB，59 页的矢量图纸 PDF 46 秒 / +2.05 GB，
而它是拖进核对框就自动跑的。换成 pdfium 之后锁住四件事：
- 读出来的图号与原先一样（真文件对比在 samples 里，这里用造的 PDF 锁形状）；
- 某一页坏了（页树指向不存在的对象）只当这一份读不出，说人话，**不往外抛**——按库里那一单核对的
  `from_db.load_drawings` 外面没有 try，一抛整单核对就没了；
- pdfium 把行尾断字的连字符记成 U+FFFE，换回「-」；
- 只读了前几页时如实说「共 N 页，只读了前 M 页」，没读出字时也说。
"""

from __future__ import annotations

import pytest

from bll import drawings


def _pdf_with_text(tmp_path, lines_per_page: list[list[str]]):
    """用 reportlab 造一份有文字层的 PDF（仓库本来就依赖它）。"""
    canvas_mod = pytest.importorskip("reportlab.pdfgen.canvas")
    path = tmp_path / "t.pdf"
    c = canvas_mod.Canvas(str(path))
    for lines in lines_per_page:
        y = 800
        for line in lines:
            c.drawString(72, y, line)
            y -= 20
        c.showPage()
    c.save()
    return path


def test_text_and_drawing_numbers_come_out(tmp_path):
    path = _pdf_with_text(tmp_path, [["BL-101 GLASS", "JG-01"], ["BL-102"]])
    out = drawings.open_any_drawing(path, fmt="pdf_text")
    assert out.readable and out.page_count == 2
    assert any("BL-101" in t for t in out.texts)
    assert "读出" in out.note and "2 页" in out.note


def test_page_cap_says_how_many_pages_were_read(tmp_path, monkeypatch):
    path = _pdf_with_text(tmp_path, [["A1"], ["A2"], ["A3"]])
    monkeypatch.setattr(drawings, "_drawing_text_max_pages", lambda: 2)
    out = drawings.open_any_drawing(path, fmt="pdf_text")
    assert "共 3 页，只读了前 2 页" in out.note


def test_empty_capped_pdf_says_the_rest_was_not_read(tmp_path, monkeypatch):
    path = _pdf_with_text(tmp_path, [[], [], ["ONLY ON PAGE 3"]])
    monkeypatch.setattr(drawings, "_drawing_text_max_pages", lambda: 2)
    out = drawings.open_any_drawing(path, fmt="pdf_text")
    assert not out.readable
    assert "没读出内容" in out.note and "只读了前 2 页" in out.note, "别把没读的那几页说成没有字"


def test_line_end_hyphen_marker_becomes_a_hyphen(tmp_path, monkeypatch):
    from bll.formats import content

    monkeypatch.setattr(content, "_pdf_text_pages",
                        lambda p, cap: ([(1, "GL01b-01-07/SQZS￾LWDBL-05\r\nBL-2")], 1, ""))
    out = drawings.open_any_drawing(_pdf_with_text(tmp_path, [["x"]]), fmt="pdf_text")
    assert "GL01b-01-07/SQZS-LWDBL-05" in out.texts and not any("￾" in t for t in out.texts)


def test_a_broken_page_is_reported_not_raised(tmp_path, monkeypatch):
    from bll.formats import content

    def boom(p, cap):
        raise RuntimeError("Failed to load page.")           # pdfium 对坏页树就是这样抛的

    monkeypatch.setattr(content, "_pdf_text_pages", boom)
    out = drawings.open_any_drawing(_pdf_with_text(tmp_path, [["x"]]), fmt="pdf_text")
    assert not out.readable and out.note == "这份 PDF 读到一半出错了，可能已损坏。"


def test_unopenable_pdf_says_human_words(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.7\n this is not a pdf body")
    out = drawings.open_any_drawing(bad, fmt="pdf_text")
    assert not out.readable and "PDF" in out.note and "Error" not in out.note
