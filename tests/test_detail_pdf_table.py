# -*- coding: utf-8 -*-
"""员工尺寸表打成的 PDF 进核对框与整理页（2026-11-09 武清第二轮，pdf2 组）。零联网、零模型。

用户：「把图纸放进核对框1，excel放进核对框2」核对不上；文件夹里还有一份员工那张表打印成的 PDF（比 xlsx 新），
第 1 页 44 行有表头、第 2 页 26 行没有表头。这一组钉住：

- 读内容（`content.read_content`）：判档说是矢量图纸、其实是一张打印出来的逐片明细表的，照文字版读——划表、
  不挂「图上散着的标注」那一句（判据只认 `registry._pdf_page_one_is_a_piece_list`，任务单 / 合同抬头的照旧）；
- 划表看裁剪框（`content._page_tables`）：一格装不下、只给冒出格子的字套了一格裁剪框的那几个字归那一格——
  原先配置开头的「1」掉了（「12弯钢化」读成「2弯钢化」），结尾的「)」跑进编号那一格（「)示范区1F-立面玻璃6」）；
  别的表照旧由 pdfplumber 自己划，一个字都不变；
- 同一张表的下一页没有表头（`box_content.split_grids`）：接着用上一页的表头读；
- 带「编号 | 宽 | 高 | 数量」明细表的矢量编号图照旧是图纸、照旧按轮廓读出玻璃（认表加了第 5 条：第 1 页的矢量内容
  几乎都是这张表）；判档 `classify_pdf` 一点不变。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests import detail_drawings as dd  # noqa: E402
from tests.test_pdfium_guard_audit import _check as _check_audit, audit  # noqa: E402,F401  （pdfium 每一句都在锁里）
from tests.every_row import every_row

WQ = ROOT / "docs" / "比对组" / "天津武清区示范区"
WQ_PDF = WQ / "武清区示范区第一批东立面，下沉庭院.pdf"
WQ_DWG = WQ / "第一批东立面，下沉庭院加工图.dwg"

#: 员工那张表的列（同真文件）
HEAD = ("配置", "编号", "弯钢半径", "宽（弧长）", "高", "数量", "面积", "位置")
WIDTHS = (200.0, 100.0, 60.0, 64.0, 50.0, 40.0, 56.0, 60.0)
ROW_H = 14.0
LONG = "12弯钢化Low-e+12Ar+12弯钢化+12Ar+12弯钢化（双中空全超白玻璃)"
SHORT = "12钢化+12Ar+12钢化"


def _font() -> str:
    from bll.formats.pdf_cn import register_cjk_font

    name, _said = register_cjk_font()
    if not name:
        pytest.skip("这台机器上没有能画中文的字体")
    return name


def _table_pdf(path: Path, pages: list[list[tuple]], *, clip: bool = True, header: bool = True,
               x0: float = 60.0) -> Path:
    """一张从 Excel 打出来的逐片明细表：每一格画一个框，表头只在第 1 页。配置那一格装不下的字照 Excel 的样子画：
    整串居中写、只套一个就是那一格的裁剪框（纸上看不见冒出去的那几个字，内容流里照样有）；`clip=False` 不套。"""
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfgen import canvas

    font = _font()
    w, h = landscape(A4)
    c = canvas.Canvas(str(path), pagesize=(w, h))

    def row(y: float, cells) -> None:
        x = x0
        for width, text in zip(WIDTHS, cells):
            c.rect(x, y - 4, width, ROW_H)
            text = "" if text is None else str(text)
            if text:
                c.setFont(font, 9)
                if clip and pdfmetrics.stringWidth(text, font, 9) > width - 2:
                    c.saveState()
                    box = c.beginPath()
                    box.rect(x, y - 4, width, ROW_H)
                    c.clipPath(box, stroke=0, fill=0)
                    c.drawCentredString(x + width / 2, y, text)
                    c.restoreState()
                else:
                    c.drawCentredString(x + width / 2, y, text)
            x += width

    for pno, rows in enumerate(pages):
        y = h - 40
        if pno == 0 and header:
            row(y, HEAD)
            y -= ROW_H
        for r in rows:
            row(y, r)
            y -= ROW_H
        c.showPage()
    c.save()
    return path


def _piece_rows(n: int, start: int = 1, *, long_at: int | None = None) -> list[tuple]:
    out = []
    for i in range(start, start + n):
        cfg = LONG if i == long_at else (SHORT if i == start else "")
        out.append((cfg, f"玻璃-{i:02d}", "R1200" if i == long_at else "", str(2900 + i), "4665", "1",
                    f"{(2900 + i) * 4665 / 1e6:.4f}", ""))
    return out


def _plumber_grids(path: Path) -> list[list[list[str]]]:
    """pdfplumber 自己划出来的表（同 `_pdf_tables` 收尾那一步：换行换成空格、去掉首尾空白、整行空的丢掉）。"""
    import pdfplumber

    out = []
    with pdfplumber.open(str(path)) as pdf:
        for page in pdf.pages:
            for raw in page.extract_tables() or []:
                grid = [[("" if c is None else str(c).replace("\n", " ").strip()) for c in r] for r in raw]
                grid = [r for r in grid if any(c for c in r)]
                if len(grid) >= 2 and len(grid[0]) >= 2:
                    out.append(grid)
    return out


def _our_grids(path: Path) -> list[list[list[str]]]:
    from bll.formats import content

    tables, tilted = content._pdf_tables(path, content._cfg(), [1, 2, 3])      # noqa: SLF001
    assert not tilted
    return [g for i in sorted(tables) for g in tables[i]]


# ================================================================ 划表看裁剪框


def test_text_clipped_to_its_cell_stays_whole_in_that_cell(tmp_path) -> None:
    """配置那一格装不下的字：pdfplumber 原样划会丢掉开头冒出表外的字、把结尾冒出去的字塞进编号那一格；
    照裁剪框归格之后整串都在配置那一格，编号那一格干干净净。"""
    pdf = _table_pdf(tmp_path / "表.pdf", [_piece_rows(6, long_at=4)])
    raw_row = next(r for g in _plumber_grids(pdf) for r in g if "玻璃-04" in "".join(r))
    assert raw_row[0] != LONG and raw_row[1] != "玻璃-04", raw_row      # 老写法：配置缺了头、编号多了一截
    ours = _our_grids(pdf)
    row = next(r for g in ours for r in g if "玻璃-04" in "".join(r))
    assert row[0] == LONG, row
    assert row[1] == "玻璃-04", row
    assert row[2] == "R1200"
    # 别的行一个字都不变
    raw = _plumber_grids(pdf)
    assert [r for r in raw[0] if "玻璃-04" not in "".join(r)] == [r for r in ours[0] if "玻璃-04" not in "".join(r)]


def test_a_table_where_nothing_crosses_a_cell_line_is_drawn_exactly_like_pdfplumber(tmp_path, monkeypatch) -> None:
    """没有字压着格子线的表照旧交给 pdfplumber 自己划（逐字相同），也不去问 pdfium 的裁剪框。"""
    from bll.formats import content

    pdf = _table_pdf(tmp_path / "表.pdf", [_piece_rows(8)])

    def boom(*_a, **_k):
        raise AssertionError("没有字压着格子线，不该去问裁剪框")

    monkeypatch.setattr(content._CellClips, "of_page", boom)      # noqa: SLF001
    assert _our_grids(pdf) == _plumber_grids(pdf)


def test_overflow_that_is_not_clipped_to_a_cell_is_left_to_pdfplumber(tmp_path) -> None:
    """冒出格子却没套一格裁剪框的字（纸上真的看得见它跨了格）：不是「裁进一格」，照 pdfplumber 原样分格。"""
    pdf = _table_pdf(tmp_path / "表.pdf", [_piece_rows(6, long_at=4)], clip=False)
    assert _our_grids(pdf) == _plumber_grids(pdf)


def test_clips_line_up_when_the_mediabox_is_not_at_the_origin(tmp_path) -> None:
    """MediaBox 不在原点的页（pdfplumber 的坐标与 pdfium 的页面坐标差一个常数）：照样把冒出去的字归回那一格。"""
    import pypdfium2 as pdfium

    from bll import pdfium_guard

    src = _table_pdf(tmp_path / "表.pdf", [_piece_rows(6, long_at=4)])
    shifted = tmp_path / "挪过原点.pdf"
    with pdfium_guard.held():
        doc = pdfium.PdfDocument(str(src))
        page = doc[0]
        left, bottom, right, top = page.get_mediabox()
        page.set_mediabox(left - 40, bottom - 25, right - 40, top - 25)
        page.set_cropbox(left - 40, bottom - 25, right - 40, top - 25)
        page.close()
        doc.save(str(shifted))
        doc.close()
    raw_row = next(r for g in _plumber_grids(shifted) for r in g if "玻璃-04" in "".join(r))
    assert raw_row[0] != LONG
    row = next(r for g in _our_grids(shifted) for r in g if "玻璃-04" in "".join(r))
    assert row[:2] == [LONG, "玻璃-04"], row


def test_the_clip_lookup_holds_the_pdfium_lock(audit, tmp_path) -> None:
    """问裁剪框那一段每一句 pdfium 都在锁里（`bll/pdfium_guard`）。"""
    pdf = _table_pdf(tmp_path / "表.pdf", [_piece_rows(6, long_at=4)])
    row = next(r for g in _our_grids(pdf) for r in g if "玻璃-04" in "".join(r))
    assert row[0] == LONG
    _check_audit(audit)


# ================================================================ 同一张表的下一页


def _grid(rows, *, head: bool = True) -> list[list[str]]:
    return ([list(HEAD)] if head else []) + [["" if c is None else str(c) for c in r] for r in rows]


def test_the_next_page_without_a_header_is_read_with_the_header_above() -> None:
    from bll.check import box_content

    p1 = _grid(_piece_rows(5, long_at=4))
    p2 = _grid([("", "", "", "", "", "", "", "下沉庭院")] + _piece_rows(3, start=6)
               + [("合计", "", "", "", "", "8", "", "")], head=False)
    ml, tables, said = box_content.split_grids([("第1页表1", p1), ("第2页表1", p2)], source="表.pdf")
    assert ml is not None and not tables, said
    lines = [ln for s in ml.sheets for ln in s.lines]
    assert [ln.glass_no for ln in lines] == [f"玻璃-{i:02d}" for i in range(1, 9)]
    assert said == "料单 8 行"
    by_no = {ln.glass_no: ln for ln in lines}
    assert (by_no["玻璃-07"].width_mm, by_no["玻璃-07"].height_mm, by_no["玻璃-07"].qty) == (2907, 4665, 1)
    assert by_no["玻璃-04"].radius_mm == 1200          # 「弯钢半径」那一列照读（R1200）
    assert by_no["玻璃-05"].radius_mm is None


def test_a_headerless_table_is_not_glued_on_when_it_does_not_follow_a_piece_table() -> None:
    """中间隔了别的表、读出来一行宽高都没有的，都不接着读（照旧当普通表格或不认）。列数不一样、宽高那几格照上一张的列
    读得出数的照接（2026-12-16 第四笔 B1：哪一行是不是这张表的玻璃由认行那一问判，列数不是判据——抄字把行尾空格丢了、
    明细行多一格「BT11A」都是同一张表）。"""
    from bll.check import box_content

    p1 = _grid(_piece_rows(3))
    cont = _grid(_piece_rows(2, start=4), head=False)
    other = [["名称", "说明"], ["交货", "自提"], ["付款", "现结"]]
    # 隔了一张别的表
    ml, _tables, _said = box_content.split_grids([("a", p1), ("b", other), ("c", cont)], source="x.pdf")
    assert [ln.glass_no for s in ml.sheets for ln in s.lines] == ["玻璃-01", "玻璃-02", "玻璃-03"]
    # 列数不一样、宽高照上一张的列读得出数：接着读
    narrow = [r[:6] for r in cont]
    ml, _tables, _said = box_content.split_grids([("a", p1), ("c", narrow)], source="x.pdf")
    assert [ln.glass_no for s in ml.sheets for ln in s.lines] == [f"玻璃-0{i}" for i in range(1, 6)]
    # 一样宽、却一行宽高都没有（落款、签字那种表）
    sign = [["", "签字", "", "", "", "", "", ""], ["", "日期 1", "", "", "", "", "", ""]]
    ml, _tables, _said = box_content.split_grids([("a", p1), ("d", sign)], source="x.pdf")
    assert [ln.glass_no for s in ml.sheets for ln in s.lines] == ["玻璃-01", "玻璃-02", "玻璃-03"]


def test_a_group_line_on_the_previous_page_carries_over() -> None:
    """抄出来的表：「产品名称：…」写在上一页最后，这一页接着是那一组的明细（没有表头）。"""
    from bll.check import box_content

    p1 = [["编号", "高度", "宽度", "数量"], ["产品名称：15mm超白钢化"], ["B-1", "2489", "3183", "1"],
          ["产品名称：10mm超白钢化"]]
    p2 = [["B-2", "801", "3439", "1"], ["B-3", "802", "3440", "2"]]
    ml, tables, said = box_content.split_grids([("抄出的表1", p1), ("抄出的表2", p2)], source="订货明细.pdf")
    assert ml is not None and not tables, said
    got = [(ln.glass_no, ln.product_config) for s in ml.sheets for ln in s.lines]
    assert got == [("B-1", "15mm超白钢化"), ("B-2", "10mm超白钢化"), ("B-3", "10mm超白钢化")]


# ================================================================ 打印出来的明细表 vs 带明细表的图纸


def test_a_printed_piece_list_reads_as_text_with_its_tables(tmp_path) -> None:
    from bll.dwg.pdf_classify import classify_pdf
    from bll.formats import content
    from bll.parsers.registry import _pdf_page_one_is_a_piece_list, legacy_kind  # noqa: PLC2701
    from bll.formats.sniff import sniff

    rows = _piece_rows(38, long_at=7)
    pdf = _table_pdf(tmp_path / "尺寸表.pdf", [rows[:34], rows[34:] + [("合计", "", "", "", "", "38", "", "")]])
    assert classify_pdf(pdf).kind == "pdf_vector"            # 判档那道线没动（格式页照旧能转 CAD）
    assert legacy_kind(sniff(pdf), pdf) == "pdf_text"
    assert _pdf_page_one_is_a_piece_list(pdf) is True
    c = content.read_content(pdf, automatic=True)
    assert c.kind == "pdf_text" and c.ok
    assert c.note.startswith("文字版 PDF"), c.note
    assert not any("散着的标注" in f for f in c.flags), c.flags
    assert len(c.grids) == 2 and c.features is None
    row = next(r for _n, g in c.grids for r in g if "玻璃-07" in "".join(r))
    assert row[:3] == [LONG, "玻璃-07", "R1200"]


def _numbering_drawing(path: Path, *, schedule_rows: int = 12, style: str = "hatch") -> Path:
    """一张矢量编号图：12 片带编号的轮廓（下面写宽、右边写高）、几百段线，右上角一张「编号 | 宽 | 高 | 数量」带合计的
    明细表——明细表的行占了第 1 页一半以上的字行（2026-11-09 复核 sheetsUi 新问题第 3 条的那张图）。
    `style`：「hatch」满页斜线（复核那张），「dims」每一片画尺寸线、尺寸界线和箭头（全是横平竖直的线，更像真图纸）。"""
    from reportlab.lib.pagesizes import A3, landscape
    from reportlab.pdfgen import canvas

    font = _font()
    w, h = landscape(A3)
    c = canvas.Canvas(str(path), pagesize=(w, h))
    if style == "hatch":
        for i in range(800):
            x, y = 40 + (i % 80) * 6, 40 + (i // 80) * 8
            c.line(x, y, x + 5, y + 6)
    k = 0
    for r in range(3):
        for col in range(4):
            x, y = 60 + col * 150, 560 - r * 190
            c.rect(x, y, 100, 150)
            if style == "dims":
                for x1, y1, x2, y2 in ((x, y - 4, x, y - 20), (x + 100, y - 4, x + 100, y - 20),
                                       (x, y - 16, x + 100, y - 16), (x + 104, y, x + 120, y),
                                       (x + 104, y + 150, x + 120, y + 150), (x + 116, y, x + 116, y + 150)):
                    c.line(x1, y1, x2, y2)
                for tip, wing1, wing2 in (((x, y - 16), (x + 4, y - 14.5), (x + 4, y - 17.5)),
                                          ((x + 100, y - 16), (x + 96, y - 14.5), (x + 96, y - 17.5)),
                                          ((x + 116, y), (x + 117.5, y + 4), (x + 114.5, y + 4)),
                                          ((x + 116, y + 150), (x + 117.5, y + 146), (x + 114.5, y + 146))):
                    arrow = c.beginPath()
                    arrow.moveTo(*tip)
                    arrow.lineTo(*wing1)
                    arrow.lineTo(*wing2)
                    arrow.close()
                    c.drawPath(arrow, stroke=1, fill=1)
            c.setFont(font, 9)
            c.drawCentredString(x + 50, y + 75, f"BL-{k + 1}")
            c.setFont(font, 7)
            c.drawCentredString(x + 50, y - 10, str(1000 + k * 10))
            c.drawString(x + 104, y + 75, "2400")
            k += 1
    x0, y0 = 760, 760
    cells = ([("编号", "宽", "高", "数量")] + [(f"BL-{i + 1}", str(1000 + i * 10), "2400", "1") for i in range(schedule_rows)]
             + [("合计", "", "", str(schedule_rows))])
    for r, cells_row in enumerate(cells):
        x = x0
        for cw, t in zip((60, 50, 50, 40), cells_row):
            c.rect(x, y0 - r * 14 - 3, cw, 14)
            c.setFont(font, 8)
            c.drawCentredString(x + cw / 2, y0 - r * 14, t)
            x += cw
    c.setFont(font, 12)
    c.drawString(60, 800, "玻璃编号图")
    c.save()
    return path


@every_row("style", ["hatch", "dims"])
def test_a_numbering_drawing_with_a_schedule_stays_a_drawing_and_keeps_its_outlines(tmp_path, style) -> None:
    """矢量内容大半在表外（轮廓、标注线）：照旧是图纸、照旧按轮廓读出 12 片（第一轮那一版把它认成表，0 片）。"""
    from bll.dwg.pdf_classify import classify_pdf
    from bll.formats import content
    from bll.formats.sniff import sniff
    from bll.parsers.registry import (  # noqa: PLC2701
        _pdf_page_one_is_a_document,
        _pdf_page_one_is_a_piece_list,
        detect_format,
        legacy_kind,
    )

    pdf = _numbering_drawing(tmp_path / "编号图.pdf", style=style)
    assert classify_pdf(pdf).kind == "pdf_vector"            # 两种画法都过了「图纸」那道线，才轮得到认表那一道
    assert legacy_kind(sniff(pdf), pdf) == "pdf_vector"
    assert detect_format(pdf) == "pdf_vector"
    assert _pdf_page_one_is_a_document(pdf) is False
    assert _pdf_page_one_is_a_piece_list(pdf) is False
    c = content.read_content(pdf, automatic=True)
    assert c.kind == "pdf_vector" and not c.grids
    assert len(getattr(c.features, "figures", None) or []) == 12


def test_the_piece_list_check_with_paths_holds_the_pdfium_lock(audit, tmp_path) -> None:
    from bll.parsers import registry

    rows = _piece_rows(38)
    pdf = _table_pdf(tmp_path / "尺寸表.pdf", [rows + [("合计", "", "", "", "", "38", "", "")]])
    assert registry._pdf_page_one_is_a_piece_list(pdf) is True       # noqa: SLF001
    assert registry._pdf_page_one_is_a_piece_list(_numbering_drawing(tmp_path / "图.pdf")) is False  # noqa: SLF001
    _check_audit(audit)


# ================================================================ 核对框：合成的详图 × 合成的打印表


def _detail_drawing(tmp_path: Path) -> str:
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "玻璃-01", 2901, 4665, thick=60.0)
    dd.detail(msp, 6000, 0, "玻璃-02", 2902, 4665, thick=60.0)
    dd.detail(msp, 12000, 0, "玻璃-03", 2903, 4665, thick=60.0)
    dd.detail(msp, 18000, 0, "玻璃-04", 2904, 4665, thick=60.0)
    return dd.save(doc, tmp_path / "加工图.dxf")


def test_drawing_in_box_1_against_a_printed_table_in_box_2_reports_only_the_real_gap(tmp_path) -> None:
    """图纸 4 片，打印出来的表（两页，第 2 页没有表头，第 1 页配置那一格的字冒出去被裁了）只列了 3 片：
    只报少的那一片和合计，别的一条都不多报。"""
    from bll.check import orchestrate

    dxf = _detail_drawing(tmp_path)
    rows = _piece_rows(4, long_at=2)
    rows[1] = rows[1][:2] + ("",) + rows[1][3:]                    # 平的玻璃不写半径
    pdf = _table_pdf(tmp_path / "尺寸表.pdf", [rows[:2], [rows[3], ("合计", "", "", "", "", "3", "", "")]])
    run = orchestrate.run_boxes([("核对框 1", [dxf]), ("核对框 2", [str(pdf)])], use_ai=False)
    assert not run.error, run.error
    loud = [(f.rule_id, f.message) for f in run.report.findings if f.severity in ("error", "warning")]
    assert len(loud) == 2, loud
    assert any(r == "box-piece-diff" and "玻璃-03" in m for r, m in loud), loud
    assert any(r == "box-total-diff" and "4 片" in m and "3 片" in m for r, m in loud), loud
    f2 = run.boxes[1].files[0]
    assert f2.doc_kind == "material_list", f2.note
    assert sum(len(s.lines) for ml in run.boxes[1].material_lists for s in ml.sheets) == 3


# ================================================================ 真文件（docs/比对组，不进 git）

real = pytest.mark.skipif(not WQ_PDF.is_file(), reason="真样例（docs/比对组/天津武清区示范区）不在这台机器上")


def _have_cad() -> bool:
    try:
        from bll.dwg.channels import find_oda_converter

        return bool(find_oda_converter())
    except Exception:  # noqa: BLE001
        return False


@real
def test_the_real_printed_size_table_reads_as_70_pieces() -> None:
    from bll.check import box_content
    from bll.dwg.pdf_classify import classify_pdf
    from bll.formats import content

    assert classify_pdf(WQ_PDF).kind == "pdf_vector"                 # 1625 段：格式页转 CAD 的判档照旧
    c = content.read_content(WQ_PDF, automatic=True)
    assert c.kind == "pdf_text" and len(c.grids) == 2, (c.kind, c.note)
    assert not any("散着的标注" in f for f in c.flags), c.flags
    cells = [r for _n, g in c.grids for r in g]
    assert "12弯钢化Low-e+12Ar+12弯钢化+12Ar+12弯钢化（双中空全超白玻璃)" in [r[0] for r in cells]
    nos = [r[1] for r in cells if r[1]]
    assert "示范区1F-立面玻璃6" in nos and "玻璃-17" in nos
    assert not any(n.startswith(")") or ")" in n for n in nos), nos
    assert not any(r[0].startswith("2弯") for r in cells)
    ml, tables, said = box_content.split_grids(box_content.usable_grids(c.grids), source=str(WQ_PDF))
    lines = [ln for s in ml.sheets for ln in s.lines]
    assert len(lines) == 70 and len({ln.glass_no for ln in lines}) == 70, said
    assert not tables
    assert {"玻璃-03", "玻璃-25"}.isdisjoint({ln.glass_no for ln in lines})
    assert sum(1 for ln in lines if ln.radius_mm) == 23
    assert all(ln.width_mm and ln.height_mm and ln.qty == 1 for ln in lines)


@pytest.mark.skipif(not (WQ_PDF.is_file() and WQ_DWG.is_file() and _have_cad()),
                    reason="真样例或 CAD 转换器不在这台机器上")
def test_the_real_drawing_against_the_real_printed_table() -> None:
    """框 1 放第一批东立面那份加工图、框 2 放员工那份 PDF：只报玻璃-03、玻璃-25 两片和合计 72 对 70。"""
    from bll.check import orchestrate

    run = orchestrate.run_boxes([("核对框 1", [str(WQ_DWG)]), ("核对框 2", [str(WQ_PDF)])], use_ai=False)
    assert not run.error, run.error
    loud = [(f.rule_id, f.message) for f in run.report.findings if f.severity in ("error", "warning")]
    assert sorted(r for r, _m in loud) == ["box-piece-diff", "box-piece-diff", "box-total-diff"], loud
    msgs = " ".join(m for _r, m in loud)
    assert "玻璃-03" in msgs and "玻璃-25" in msgs and "72 片" in msgs and "70 片" in msgs, loud
    assert run.boxes[1].files[0].doc_kind == "material_list"
