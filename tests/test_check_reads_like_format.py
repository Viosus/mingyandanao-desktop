"""核对框读文件借整理页与收件箱那一套读法（2026-11-04 用户：「关于核对功能，有很多读文件和图方面的问题，
可以系统性的借鉴整理功能里面的读取方法」）。逐条钉住 `bll/check/box_content.py` 文件头列的那几处：

1. 表格右边整列空着的那几列裁掉（原先一张 10 列的表报「200 列」）；
2. Word 里的表照样读：认得出编号、宽、高、数量的读成料单行，认不出的当普通表格；AI 核对看得到段落与表；
3. txt / json / RTF / 网页表格改名的假 xls，AI 核对原先一个字都看不到；
4. 文字版 PDF 里夹着的扫描页交给视觉模型抄（打桩），抄出来的接上；
5. 倒着的文字版 PDF 先摆正再解析（零模型），读出来的单据记原件的路径；
6. 图纸上程序读出的玻璃参与跨框逐片比对（这一框没有别的逐片单据时），同一个编号几种尺寸都摆出来；
7. 框的小结不把抄成字的扫描件、文字版 PDF 数成「图纸」，只读出文字的 Word 写「文字稿」。
全程零模型、不碰真数据盘（conftest 隔离）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll.check import ai_review, box_content, from_files  # noqa: E402
from bll.check.cross_box import index_box  # noqa: E402
from bll.check.from_files import Box, BoxFile, read_box  # noqa: E402
from tests.every_row import every_row


@pytest.fixture(autouse=True)
def _fresh_memo():
    from_files.clear_read_memo()
    yield
    from_files.clear_read_memo()


def _docx(path: Path, rows: list[list[str]], para: str = "下单资料：天津华晶") -> Path:
    from docx import Document

    doc = Document()
    doc.add_paragraph(para)
    table = doc.add_table(rows=len(rows), cols=len(rows[0]))
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            table.cell(r, c).text = text
    doc.save(str(path))
    return path


def _pdf(path: Path, pages: list[list[str]]) -> Path:
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path))
    c.setFont("Helvetica", 12)
    for lines in pages:
        for i, line in enumerate(lines):
            c.drawString(72, 760 - i * 18, line)
        c.showPage()
    c.save()
    return path


# ---------------------------------------------------------------- 1. 右边空着的列

def test_a_sheet_formatted_out_to_column_200_reports_its_real_width(tmp_path) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    from bll.check.table_read import read_tables

    # 不是玻璃明细的一张表（是玻璃明细的就读成料单了，说的是片数不是列数；2026-12-15 第三笔起「玻璃编码 | 宽 | 高」
    # 这种表由模型认成料单——整张表数量都空着算原件没写）
    wb = Workbook()
    ws = wb.active
    ws.append(["日期", "客户", "地址", "电话"])
    ws.append(["2026-12-01", "甲公司", "北京", "010-1234"])
    ws.cell(row=1, column=200).font = Font(bold=True)        # 设过格式、没有值：openpyxl 的 max_column 就成了 200
    p = tmp_path / "幕墙.xlsx"
    wb.save(str(p))
    table = read_tables(p)[0]
    assert table.headers == ["日期", "客户", "地址", "电话"]
    box = read_box([str(p)], label="核对框 1")
    assert "4 列 1 行" in box.files[0].note and "200 列" not in box.files[0].note


# ---------------------------------------------------------------- 2. Word 里的表

def test_a_word_piece_table_becomes_material_rows(tmp_path) -> None:
    p = _docx(tmp_path / "下单资料.docx", [["玻璃编号", "宽", "高", "数量"],
                                          ["BL-1", "1000", "2000", "2"],
                                          ["BL-2", "1200", "1800", "1"]])
    box = read_box([str(p)], label="核对框 1")
    got = box.files[0]
    assert got.read and got.doc_kind == "material_list"
    lines = box.material_lists[0].sheets[0].lines
    assert [(ln.glass_no, ln.width_mm, ln.height_mm, ln.qty) for ln in lines] == [
        ("BL-1", 1000, 2000, 2), ("BL-2", 1200, 1800, 1)]
    assert box.material_lists[0].source_file == str(p)
    assert "料单 2 行" in got.note and "表格结构读不出明细" not in got.note
    assert not box.tables, "同一张表只走一条路"
    assert set(index_box(box).pieces) == {"BL-1", "BL-2"}
    # AI 核对看到的就是整理页读出来的那一份：段落 + 表
    view = ai_review.render_boxes([box], {})[0]
    assert "下单资料：天津华晶" in view.text and view.tables and view.tables[0].grid[0][0] == "玻璃编号"


def test_a_word_table_without_piece_columns_is_compared_as_a_plain_table(tmp_path) -> None:
    p = _docx(tmp_path / "下单信息.docx", [["项目", "要求"], ["磨边", "精磨四边"], ["钢化", "打CCC标"]])
    box = read_box([str(p)], label="核对框 1")
    got = box.files[0]
    assert got.doc_kind == "table" and box.tables and box.tables[0].headers == ["项目", "要求"]
    assert "普通表格 1 张" in got.note


# ---------------------------------------------------------------- 3. AI 核对看得到的字

@every_row("name,body", [
    ("记录.txt", "交期 9 月 30 日\n加两片\n"),
    ("数据.json", '{"片数": 194, "交期": "9-30"}'),
])
def test_the_ai_check_sees_text_and_json_files(tmp_path, name, body) -> None:
    p = tmp_path / name
    p.write_text(body, encoding="utf-8")
    box = read_box([str(p)], label="核对框 1")
    view = ai_review.render_boxes([box], {})[0]
    assert body.strip().splitlines()[0][:6] in view.text, view.note


def test_the_ai_check_sees_an_html_table_renamed_to_xls(tmp_path) -> None:
    p = tmp_path / "导出.xls"
    p.write_text("<html><body><table><tr><td>编号</td><td>宽</td></tr>"
                 "<tr><td>A-1</td><td>1000</td></tr></table></body></html>", encoding="utf-8")
    box = read_box([str(p)], label="核对框 1")
    assert box.files[0].fmt == "xls_html"
    view = ai_review.render_boxes([box], {})[0]
    assert view.tables and any("A-1" in str(c) for row in view.tables[0].grid for c in row), view.note


# ---------------------------------------------------------------- 4. 文字版 PDF 里夹着的扫描页

def test_scanned_pages_inside_a_text_pdf_are_transcribed(tmp_path, monkeypatch) -> None:
    p = _pdf(tmp_path / "说明.pdf", [["Delivery note for project ABC", "Line two of the text page",
                                      "Line three", "Line four"], []])
    seen = {}

    def _fake(content):
        seen["images"] = len(content.images)
        return "BL-9 | 1000 | 2000 | 1", ""

    monkeypatch.setattr(from_files, "_transcribe_pages", _fake)
    box = read_box([str(p)], label="核对框 1")
    got = box.files[0]
    assert seen.get("images") == 1, "第 2 页没有文字层，交给视觉模型抄"
    assert "BL-9 | 1000 | 2000 | 1" in box.texts and "BL-9" in got.text
    assert got.by_model and "没有文字层的 1 页" in got.note


def test_scanned_pages_that_could_not_be_read_are_not_memoised(tmp_path, monkeypatch) -> None:
    p = _pdf(tmp_path / "说明.pdf", [["Delivery note for project ABC", "Line two", "Line three"], []])
    calls = []
    monkeypatch.setattr(from_files, "_transcribe_pages", lambda c: (calls.append(1), ("", "连不上模型服务"))[1])
    read_box([str(p)], label="核对框 1")
    box = read_box([str(p)], label="核对框 1")
    assert len(calls) == 2 and box.files[0].retry
    assert "连不上模型服务" in box.files[0].note


# ---------------------------------------------------------------- 5. 倒着的文字版 PDF 先摆正

def test_an_upside_down_text_pdf_is_parsed_from_an_upright_copy(tmp_path, monkeypatch) -> None:
    from bll.formats.pdf_rotate import rotated_pages_copy
    from bll.parsers import pdf_contract

    src = _pdf(tmp_path / "原件.pdf", [["Total 93395.15", "Glass BL-101 1000 x 2000 qty 2",
                                        "Some more text here for orientation", "and another line"]])
    flipped, said = rotated_pages_copy(src, {0: 180}, out_dir=tmp_path / "flip")
    assert not said
    seen = []
    monkeypatch.setattr(pdf_contract, "is_contract_pdf", lambda path: seen.append(Path(str(path))) or False)
    box = read_box([str(flipped)], label="核对框 1")
    assert seen and seen[0] != Path(str(flipped)), "合同 / 任务单解析读的是转正的那一份"
    got = box.files[0]
    assert got.path == str(flipped), "框里记的仍是原件"
    assert "93395.15" in got.text


def test_the_auto_orient_switch_reads_the_original(tmp_path, monkeypatch) -> None:
    from bll.parsers import pdf_contract

    src = _pdf(tmp_path / "原件.pdf", [["Total 93395.15", "Glass BL-101", "more text", "and more"]])
    monkeypatch.setattr(from_files, "visual_params",
                        lambda cfg=None: {"enabled": True, "material_table": True, "min_piece_lines": 3,
                                          "auto_orient": False})
    seen = []
    monkeypatch.setattr(pdf_contract, "is_contract_pdf", lambda path: seen.append(Path(str(path))) or False)
    read_box([str(src)], label="核对框 1")
    assert seen == [src]


# ---------------------------------------------------------------- 6. 图纸上的玻璃参与逐片比对

def _drawing_with(pieces=(), figures=()):
    from types import SimpleNamespace

    from bll.drawings import AnyDrawing

    px = SimpleNamespace(pieces=list(pieces), labels_only=[]) if pieces else None
    fx = SimpleNamespace(figures=list(figures)) if figures else None
    return AnyDrawing(path="D:/图/编号图.dxf", fmt="dxf", readable=True, pieces=px, features=fx)


def _piece(no, w, h, qty, flags=()):
    from types import SimpleNamespace

    return SimpleNamespace(glass_no=no, width=w, height=h, qty=qty, config="", flags=list(flags), is_glass=True)


def test_a_drawing_box_takes_part_in_the_piece_comparison() -> None:
    from types import SimpleNamespace

    from schemas.order import MaterialLine, MaterialList, MaterialSheet

    ml = MaterialList(source_file="D:/料单.xls", sheets=[MaterialSheet(sheet_name="1", lines=[
        MaterialLine(glass_no="BL-1", width_mm=1000, height_mm=2000, qty=2),
        MaterialLine(glass_no="BL-2", width_mm=1200, height_mm=1800, qty=1)])])
    b1 = Box(label="核对框 1", files=[BoxFile(path="D:/料单.xls", doc_kind="material_list", read=True)],
             material_lists=[ml])
    d = _drawing_with(pieces=[_piece("BL-1", 1000, 2000, 2), _piece("BL-2", 1200, 1850, 1),
                              _piece("BL-9", 500, 500, 1, flags=["这一片落在加工图的图框里；宽高以料单为准，这里的数只当参考"])])
    b2 = Box(label="核对框 2", files=[BoxFile(path=d.path, fmt="dxf", doc_kind="drawing", read=True)], drawings=[d])
    idx = index_box(b2)
    assert set(idx.pieces) == {"BL-1", "BL-2"}, "加工图图框里的那一片不拿"
    assert idx.pieces["BL-1"][0].src_kind == "drawing"
    rep = from_files.run_box_check([b1, b2])
    msgs = [f.message for f in rep.findings if f.rule_id == "box-piece-diff"]
    assert any("BL-2" in m and "尺寸对不上" in m for m in msgs), msgs
    # 位置写图纸的文件名，不写整条路径
    from bll.check.present import split_where

    hit = next(f for f in rep.findings if f.rule_id == "box-piece-diff" and "BL-2" in f.message)
    at_file, _at = split_where(hit.at_where or hit.where)
    assert at_file == "编号图.dxf"
    _ = SimpleNamespace


def test_drawing_pieces_are_ignored_when_the_box_already_has_a_piece_list() -> None:
    from schemas.order import MaterialLine, MaterialList, MaterialSheet

    ml = MaterialList(source_file="D:/料单.xls", sheets=[MaterialSheet(sheet_name="1", lines=[
        MaterialLine(glass_no="BL-1", width_mm=1000, height_mm=2000, qty=2)])])
    d = _drawing_with(pieces=[_piece("BL-1", 1000, 2000, 2)])
    box = Box(label="核对框 1", material_lists=[ml], drawings=[d])
    assert index_box(box).qty_of("BL-1") == 2, "同一框里料单与图纸并着放，片数不许翻倍"


def test_one_glass_number_drawn_in_two_sizes_keeps_both() -> None:
    from types import SimpleNamespace

    figs = [SimpleNamespace(glass_no="FX-40", width=926, height=3332, qty=2),
            SimpleNamespace(glass_no="FX-40", width=439, height=3334, qty=2)]
    got = box_content.drawing_pieces(_drawing_with(figures=figs))
    assert [(g["width"], g["height"], g["qty"]) for g in got] == [(926, 3332, 2), (439, 3334, 2)]
    idx = index_box(Box(label="核对框 2", drawings=[_drawing_with(figures=figs)]))
    assert idx.sizes_of("FX-40") == [(439.0, 3334.0), (926.0, 3332.0)] and idx.qty_of("FX-40") == 4


def test_feature_sizes_win_and_piece_counts_fill_in() -> None:
    from types import SimpleNamespace

    d = _drawing_with(pieces=[_piece("B-1", 3183, 2489, 3)],
                      figures=[SimpleNamespace(glass_no="B-1", width=3150, height=2450, qty=None)])
    got = box_content.drawing_pieces(d)
    assert got == [{"no": "B-1", "width": 3150.0, "height": 2450.0, "qty": 3, "config": ""}]


def test_a_real_dxf_hands_its_glass_to_the_comparison(tmp_path) -> None:
    import ezdxf

    doc = ezdxf.new()
    msp = doc.modelspace()
    for i, (no, w, h) in enumerate((("BL-101", 1000, 2000), ("BL-102", 1200, 1800))):
        x = i * 3000
        msp.add_lwpolyline([(x, 0), (x + w, 0), (x + w, h), (x, h)], close=True)
        msp.add_text(no, dxfattribs={"height": 100}).set_placement((x + w / 2, h / 2))
    p = tmp_path / "编号图.dxf"
    doc.saveas(str(p))
    box = read_box([str(p)], label="核对框 2")
    idx = index_box(box)
    assert set(idx.pieces) == {"BL-101", "BL-102"}, box.files[0].note
    assert idx.sizes_of("BL-101") == [(1000.0, 2000.0)]
    assert "图上整理出 2 种玻璃编号" in box.files[0].note


# ---------------------------------------------------------------- 真模型跑出来的那几样（2026-11-05）

#: 组4 那份扫描订货明细，视觉模型真抄出来的样子（截了几行）：表头两行（高度、宽度压在「规格」底下）、
#: 「产品名称：」分组行不带竖线、没写备注的行比表头少一格、数量写成「1（√）」
_REAL_ORDER_TEXT = """锦绣前程玻璃有限责任公司
订货明细
客户名称：沧州星创玻璃制品有限公司|订货时间：2026 年 09月 05日|交货时间：2026 年 09月 21日
序号|编号|规格||数量（片）|面积（m²）|单价（元/m²）|金额（元）|备注
||高度（mm）|宽度W（mm）|||||
产品名称：15mm超白钢化
1|B-XY-01|2489|3183|1（√）|7.9225|130.00|1029.92|精磨异形边粗磨；
2|B-XY-02|2489|2842|1（√）|7.0737|130.00|919.59|钢化标“CCC”+代码
4|B-XY-04|2449|3180|3（√）|23.3635|130.00|3037.25
13|D-XY-02|2684（画了三角）|6588|1（√）|17.6822|170.00|3005.97
小计|||6|56.3|||
产品名称：10mm超白钢化
1|B-XY-12|801|3439|1（√）|2.7546|80.00|220.37
小计|||1|2.7546||220.37
合计|||7|59.0||
注：若货物有质量问题须在收到货物三日内提出，反之不予处理。
合计金额：38551.40|预付定金：15000.00|应付余额：23551.40
"""


def test_a_real_two_row_header_order_transcript_reads_as_one_piece_list() -> None:
    grids = box_content.text_grids(_REAL_ORDER_TEXT)
    ml, tables, said = box_content.split_grids(grids, source="订货明细.pdf")
    assert ml is not None, said
    lines = [ln for s in ml.sheets for ln in s.lines]
    got = [(ln.glass_no, ln.height_mm, ln.width_mm, ln.qty, ln.unit_price, ln.product_config) for ln in lines]
    assert got == [("B-XY-01", 2489, 3183, 1, 130, "15mm超白钢化"),
                   ("B-XY-02", 2489, 2842, 1, 130, "15mm超白钢化"),
                   ("B-XY-04", 2449, 3180, 3, 130, "15mm超白钢化"),
                   ("D-XY-02", 2684, 6588, 1, 170, "15mm超白钢化"),
                   ("B-XY-12", 801, 3439, 1, 80, "10mm超白钢化")]
    assert said == "料单 5 行", "行尾少一格（备注没抄）不算没读全"
    assert not tables


def test_the_drawing_numbers_on_a_drawing_are_not_glass() -> None:
    from types import SimpleNamespace

    from bll.drawings import AnyDrawing

    labels = [_piece("JG-BL-001", None, None, 1), _piece("D-XY-01", None, None, 1)]
    d = AnyDrawing(path="D:/图/北立面.dwg", fmt="dwg", readable=True, drawing_nos=["JG-BL-001"],
                   pieces=SimpleNamespace(pieces=[_piece("B-XY-01", 3183, 2489, 1)], labels_only=labels))
    assert [p["no"] for p in box_content.drawing_pieces(d)] == ["B-XY-01", "D-XY-01"]


def test_a_numbering_drawing_whose_drawing_numbers_are_the_glass_numbers_keeps_them_all() -> None:
    """样例编号图上找出来的「图号」就是玻璃编号本身（73 个 73 个都重）：一律剔会把整张图剔空。"""
    from types import SimpleNamespace

    from bll.drawings import AnyDrawing

    d = AnyDrawing(path="D:/图/编号图.dxf", fmt="dxf", readable=True, drawing_nos=["BL-101", "BL-102"],
                   pieces=SimpleNamespace(pieces=[_piece("BL-101", 1736, 4653, 2), _piece("BL-102", 1614, 3554, 4)],
                                          labels_only=[]))
    assert [p["no"] for p in box_content.drawing_pieces(d)] == ["BL-101", "BL-102"]


#: 组7 那张下料单截图，视觉模型真抄出来的样子：配置写在表头上面一行、表头写「玻璃宽」「玻璃高」
_REAL_CUT_LIST = """梅花酒店首层大玻璃下料单
玻璃配置：15+2.28PVB+15+16Ar+15+2.28PVB+15（全超白）
玻璃编号|玻璃宽|玻璃高|数量|面积|备注
DBL-01|10402|3230|1|33.60|
DBL-03|9262|3230|1|29.92|右侧竖向单边飞边加涂黑（精磨边）
合计||||63.52|
"""


def test_a_cut_list_screenshot_with_the_config_above_the_header() -> None:
    ml, tables, said = box_content.split_grids(box_content.text_grids(_REAL_CUT_LIST), source="下料单.png")
    assert ml is not None and not tables, said
    got = [(ln.glass_no, ln.width_mm, ln.height_mm, ln.qty, ln.product_config) for s in ml.sheets for ln in s.lines]
    cfg = "15+2.28PVB+15+16Ar+15+2.28PVB+15（全超白）"
    assert got == [("DBL-01", 10402, 3230, 1, cfg), ("DBL-03", 9262, 3230, 1, cfg)]


#: 组9 那张没填尺寸的合同截图，真模型抄出来的样子（截了几行）：宽高整列空着，分组行后面跟着「| 加工要求：」
_NO_SIZE_CONTRACT = """编号 | 高度H（mm） | 宽度W（mm） | 数 量/片 | 面积/㎡ | 单价 元/㎡ | 金 额/元 | 提货方式： 代办运输 （ ） 自提 （√）
产品名称：HS8+1.9pvb+HS8高透+16A+TP15 | 加工要求：
B-1 | | | 1 | | 570.00 | | 精磨四边。
N-1 | | | 4 | | 570.00 | | 钢化：打CCC标+代码；
合 计 | | | 5 | | |
"""


def test_a_contract_screenshot_without_sizes_still_lists_its_glass() -> None:
    """宽高整列空着的表核对框照收编号与数量（2026-12-16 第四笔 B1 真跑组9 撞到：换成 column_map 之后一片都没有了）；
    分组行带的「| 加工要求：」切成另一格，不拖在配置后面。"""
    ml, tables, said = box_content.split_grids(box_content.text_grids(_NO_SIZE_CONTRACT), source="合同.png")
    assert ml is not None and not tables, said
    got = [(ln.glass_no, ln.width_mm, ln.height_mm, ln.qty, ln.product_config) for s in ml.sheets for ln in s.lines]
    assert got == [("B-1", None, None, 1, "HS8+1.9pvb+HS8高透+16A+TP15"), ("N-1", None, None, 4, "HS8+1.9pvb+HS8高透+16A+TP15")]
    assert said == "料单 2 行（其中 2 行的宽高数量没读全）"


def test_a_shape_after_the_glass_number_does_not_split_one_piece_in_two() -> None:
    from bll.check.rules import norm_glass_no

    assert norm_glass_no("B-1；异形") == "B-1" and norm_glass_no("DBL-03;飞边") == "DBL-03"
    assert norm_glass_no("BL-503") == "BL-503"


def test_a_transcribed_photo_is_not_reported_as_an_unreadable_drawing(tmp_path, monkeypatch) -> None:
    from PIL import Image

    img = tmp_path / "飞边详图.png"
    Image.new("RGB", (8, 8), "white").save(str(img))
    monkeypatch.setattr(from_files, "_transcribe", lambda path: ("右侧竖向单边飞边加涂黑（精磨边）", "假视觉模型", ""))
    box = read_box([str(img)], label="核对框 2")
    assert box.drawings and box.drawings_as_read() == []
    rep = from_files.run_box_check([box])
    assert not any("读不出文字内容" in f.message for f in rep.findings), [f.message for f in rep.findings]


# ---------------------------------------------------------------- 7. 框的小结

def test_the_box_summary_counts_drawings_and_plain_text_honestly(tmp_path, monkeypatch) -> None:
    from PIL import Image

    img = tmp_path / "照片.png"
    Image.new("RGB", (8, 8), "white").save(str(img))
    monkeypatch.setattr(from_files, "_transcribe", lambda path: ("项目：歇甲城", "假视觉模型", ""))
    word = _docx(tmp_path / "说明.docx", [["一"]], para="只有一段话")
    box = read_box([str(img), str(word)], label="核对框 1")
    said = box.summary_text()
    assert "图纸" not in said, said
    assert "文字稿 2 份" in said and "都没读出" not in said, said
