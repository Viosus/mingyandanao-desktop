"""生成《报价单》的两份模板：`templates/报价单.docx` 与 `templates/报价单.xlsx`（2026-11-28）。

原版是 `docs/报价文件/报价单.doc`（空白的一份）与 `信义报价单.doc`（厂里填好的一份），真实单据、不进 git。
原版是 WPS 存的老版 Word，页眉里浮着本厂 logo、正文末尾压着一枚「业务专用章」——**两样都不随包带**：
logo 换成 `company_logo` 那张打着记号的空白占位图（出单据时按本厂资料换上，没配就拿掉）；业务章一律不印
（程序不替哪一家盖章）。所以这里照原版的样子**重画**一份，不搬原文件：

    页眉：logo + 本厂全称（加粗、底下一道横线）          页脚：地址 / 电话（本厂资料）
    报价单（大字加粗居中）
    TO：<客户>
    首先感谢贵公司的支持与信任，现将贵公司所询玻璃报价如下：
    产品名称 | 尺寸 | 面积（㎡） | 单价（元/㎡） | 备注        ← 表头（照信义那份：带面积那一列）
    <一种产品一行>                                       ← 模板里只有一行样子，出单据时照它一行一行复制
    注：<价格说明、包装提货、附加计费>如对以上报价有任何疑义请与我公司联系。
    有效期为<天>天！
    联系电话：<电话>　<联系人>
    顺祝 / 商祺！
    <本厂全称>
    <日期>

本厂那几格是 `{{company_*}}`（`bll/company.py` 填），别的是 `{{customer}}` 这类（`bll/formats/quote_sheet.HEAD_KEYS`），
表体那一行是 `{{row.name}}` / `{{row.size}}` / `{{row.area}}` / `{{row.unit_price}}` / `{{row.remark}}`。
**一个字都不写某一家厂的内容**（`tests/test_packaging.py::test_shipped_templates_name_no_particular_factory`）。

用法：`.venv\\Scripts\\python.exe tools\\make_quote_templates.py`（两份都重出；产物进 git）。
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FONT = "宋体"
HEADERS = ("产品名称", "尺寸", "面积（㎡）", "单价（元/㎡）", "备注")
ROW_KEYS = ("name", "size", "area", "unit_price", "remark")
TERMS_LINE = "注：{{terms}}如对以上报价有任何疑义请与我公司联系。"
INTRO = "首先感谢贵公司的支持与信任，现将贵公司所询玻璃报价如下："


# ---------------------------------------------------------------- Word

def _font(run, size: float, *, bold: bool = False) -> None:
    from docx.oxml.ns import qn
    from docx.shared import Pt

    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.name = FONT
    rpr = run._element.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        from docx.oxml import OxmlElement

        fonts = OxmlElement("w:rFonts")
        rpr.insert(0, fonts)
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        fonts.set(qn(attr), FONT)


def _para(doc_or_cell, text: str, size: float, *, bold: bool = False, align=None, indent_chars: float = 0,
          space_after: float = 4):
    from docx.shared import Pt

    p = doc_or_cell.add_paragraph()
    if align is not None:
        p.alignment = align
    fmt = p.paragraph_format
    fmt.space_after = Pt(space_after)
    fmt.space_before = Pt(0)
    if indent_chars:
        fmt.first_line_indent = Pt(size * indent_chars)
    if text:
        _font(p.add_run(text), size, bold=bold)
    return p


def _bottom_border(paragraph) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    ppr = paragraph._p.get_or_add_pPr()
    bdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for k, v in (("w:val", "single"), ("w:sz", "6"), ("w:space", "1"), ("w:color", "auto")):
        bottom.set(qn(k), v)
    bdr.append(bottom)
    ppr.append(bdr)


def _cell_text(cell, text: str, size: float, *, bold: bool = False, align=None) -> None:
    from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
    from docx.shared import Pt

    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
    p = cell.paragraphs[0]
    if align is not None:
        p.alignment = align
    p.paragraph_format.space_after = Pt(0)
    _font(p.add_run(text), size, bold=bold)


def make_docx(out: Path) -> Path:
    from docx import Document
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    from bll import company_logo

    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = FONT
    normal.font.size = Pt(14)
    normal.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), FONT)

    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(2)
    sec.top_margin, sec.bottom_margin = Cm(2.6), Cm(2)
    sec.header_distance, sec.footer_distance = Cm(0.8), Cm(0.8)

    head = sec.header.paragraphs[0]
    head.alignment = WD_ALIGN_PARAGRAPH.CENTER
    head.add_run().add_picture(io.BytesIO(company_logo.PLACEHOLDER_PNG), width=Cm(2.4), height=Cm(1.05))
    _font(head.add_run("　{{company_name}}"), 16, bold=True)
    _bottom_border(head)
    foot = sec.footer.paragraphs[0]
    _font(foot.add_run("地址：{{company_address}}　　　　电话：{{company_phone}}"), 9)

    _para(doc, "报价单", 22, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=8)
    _para(doc, "TO：{{customer}}", 14, space_after=10)
    _para(doc, INTRO, 14, indent_chars=2, space_after=6)

    table = doc.add_table(rows=2, cols=len(HEADERS))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    widths = (Cm(6.4), Cm(3.0), Cm(2.0), Cm(2.4), Cm(3.2))
    for c, text in enumerate(HEADERS):
        _cell_text(table.rows[0].cells[c], text, 12, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER)
        key = ROW_KEYS[c]
        align = WD_ALIGN_PARAGRAPH.LEFT if key in ("name", "remark") else WD_ALIGN_PARAGRAPH.CENTER
        _cell_text(table.rows[1].cells[c], "{{row.%s}}" % key, 11, align=align)
        for row in table.rows:
            row.cells[c].width = widths[c]
    table.rows[0].height = Cm(1.0)
    table.rows[1].height = Cm(0.9)

    _para(doc, "", 6, space_after=0)
    _para(doc, TERMS_LINE, 14, indent_chars=2)
    _para(doc, "有效期为{{valid_days}}天！", 14, indent_chars=2)
    _para(doc, "联系电话：{{salesman_tel}}　{{salesman}}", 14, indent_chars=2)
    _para(doc, "顺祝", 14, indent_chars=6)
    _para(doc, "商祺！", 14, indent_chars=4, space_after=12)
    _para(doc, "{{company_name}}", 14, align=WD_ALIGN_PARAGRAPH.RIGHT)
    _para(doc, "{{quote_date}}", 14, align=WD_ALIGN_PARAGRAPH.RIGHT)

    company_logo.neutralize_template(doc)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out


# ---------------------------------------------------------------- Excel

def make_xlsx(out: Path) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, Side

    wb = Workbook()
    ws = wb.active
    ws.title = "报价单"
    thin = Side(style="thin", color="FF000000")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    line = Border(bottom=thin)
    widths = {"A": 44, "B": 18, "C": 12, "D": 14, "E": 22}
    for col, w in widths.items():
        ws.column_dimensions[col].width = w

    def merged(row: int, text: str, *, size: float = 12, bold: bool = False, align: str = "left",
               height: float = 22, border=None, wrap: bool = False) -> None:
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=5)
        cell = ws.cell(row=row, column=1, value=text)
        cell.font = Font(name=FONT, size=size, bold=bold)
        cell.alignment = Alignment(horizontal=align, vertical="center", wrap_text=wrap)
        if border is not None:
            for c in range(1, 6):
                ws.cell(row=row, column=c).border = border
        ws.row_dimensions[row].height = height

    merged(1, "{{company_name}}", size=16, bold=True, align="center", height=28, border=line)
    merged(2, "报价单", size=20, bold=True, align="center", height=34)
    merged(3, "TO：{{customer}}", height=24)
    merged(4, INTRO, height=24)
    for c, text in enumerate(HEADERS, 1):
        cell = ws.cell(row=5, column=c, value=text)
        cell.font = Font(name=FONT, size=12, bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = box
    ws.row_dimensions[5].height = 26
    for c, key in enumerate(ROW_KEYS, 1):
        cell = ws.cell(row=6, column=c, value="{{row.%s}}" % key)
        cell.font = Font(name=FONT, size=11)
        cell.alignment = Alignment(horizontal="left" if key in ("name", "remark") else "center",
                                   vertical="center", wrap_text=True)
        cell.border = box
    ws.row_dimensions[6].height = 30
    merged(7, TERMS_LINE, height=36, wrap=True)
    merged(8, "有效期为{{valid_days}}天！")
    merged(9, "联系电话：{{salesman_tel}}　{{salesman}}")
    merged(10, "　　　　顺祝")
    merged(11, "商祺！")
    merged(12, "{{company_name}}", align="right")
    merged(13, "{{quote_date}}", align="right")
    merged(14, "地址：{{company_address}}　　　　电话：{{company_phone}}", size=9, height=18)

    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.orientation = "portrait"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = ws.page_margins.right = 0.5
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out))
    return out


def main() -> int:
    for path in (make_docx(ROOT / "templates" / "报价单.docx"), make_xlsx(ROOT / "templates" / "报价单.xlsx")):
        print(f"已生成：{path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
