"""数字的读与写收成一份之后（`bll/numfmt`，2026-10-04 卡顿与瘦身第五波 W21）锁住的几件事。

1. **两个真 bug**：
   - 识别表里写着「6，451」（全角逗号）的一行，存成料单时宽高静默丢成空（`to_order._num` 只去半角逗号，
     而自检那边读得出 6451）；
   - 表格格子转文字带着浮点噪声（`table_read._text` 是 `str(浮点)`）：冠鲁那份合同的合计面积印成
     「1283.8600000000001」，格式页零 token 的「提取文字」与 AI 核对看的都是这一份。
2. **`%g` 的残余一个都不许留**：它只留 6 位有效数字（622384.45 → 622384、122 万 → 1.23457e+06），
   仓库里为它记过六次。最后一条用例拿 AST 扫 activity/ bll/ ui/ 里所有 `g` 型格式说明，
   放行名单里每一条都写明理由。本流自己文件的那几项处数卡死（改好了要同一笔删掉，名单只许变短）；
   别家文件里的（已交接、或有意留着的）只当上限——那边改好了不必来动这份测试（2026-10-04 复核）。
3. **收成一份不等于统一成一个精度**：报价 4 位、核对报告 3 位、Word 合同 2 位，缺值各说各的
   （「未提供」还是空着），都是记过的口径，一个字没动。
4. **读数只折全角 / 半角形式，不做整套 NFKC**（2026-10-04 复核）：「12²」「⑫」「①」不是数。
"""

from __future__ import annotations

import ast
import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.numfmt import cell_text, clean_text, fmt_num, parse_num  # noqa: E402


# ---------------------------------------------------------------- numfmt 本身

@pytest.mark.parametrize("text, want", [
    ("6451", 6451.0), ("6,451", 6451.0), ("6，451", 6451.0), ("1,234.5", 1234.5), ("1，234.5", 1234.5),
    ("６４５１", 6451.0), ("１２３４．５", 1234.5), (" 5 ", 5.0), ("-3.5", -3.5), ("1e3", 1000.0),
    (3, 3.0), (2.5, 2.5),
])
def test_parse_num_reads_both_commas_and_fullwidth(text, want) -> None:
    assert parse_num(text) == want


@pytest.mark.parametrize("text", [
    None, "", "  ", "abc", "一千", "nan", "NaN", "inf", "-inf", "Infinity", "1_000", True, False,
    float("nan"), float("inf"), 10 ** 400, "1e400",
])
def test_parse_num_says_none_rather_than_guessing(text) -> None:
    assert parse_num(text) is None


@pytest.mark.parametrize("text", ["12²", "⑫", "①", "⒈5", "½", "12㎡", "Ⅻ"])
def test_superscripts_and_circled_numbers_are_not_numbers(text) -> None:
    """只折全角 / 半角形式，不做整套 NFKC（2026-10-04 复核）：NFKC 会把「12²」读成 122、「⑫」读成 12、
    「①」读成 1、「⒈5」读成 1.5——第一版就是这么读的，老的十几份读法一份都不认。"""
    assert parse_num(text) is None
    assert clean_text(text) == text                       # 这些字一个都不动


def test_fullwidth_minus_point_and_space_are_folded() -> None:
    assert parse_num("－5") == -5.0 and parse_num("6451．5") == 6451.5
    assert parse_num("　6451　") == 6451.0 and clean_text("　６４５１　") == "6451"
    assert parse_num("２²") is None and clean_text("２²") == "2²"   # 全角的 2 折了，上标照旧不算数


def test_callers_do_not_read_superscripts_as_numbers() -> None:
    """复核实测的三处：存成料单、模型回的表单值、Word 合同——原先都把这些读成了数。"""
    from bll import exports_contract
    from bll.formats import ai_form
    from bll.formats.to_order import _num as save_num

    assert save_num("12²") is None and ai_form._num("⑫") is None                    # noqa: SLF001
    assert exports_contract._fmt("①") == "①"                                         # noqa: SLF001


def test_clean_text_is_the_same_normalisation_parse_num_uses() -> None:
    assert clean_text(" ６，４５１ ") == "6451"
    assert clean_text(None) == ""
    for raw in ("6，451", "1,234.5", "１２３４．５"):
        assert parse_num(raw) == float(clean_text(raw))


@pytest.mark.parametrize("value, dec, want", [
    (622384.45, 3, "622384.45"), (622384.0, 3, "622384"), (1234567.89, 3, "1234567.89"),
    (98765432.1, 3, "98765432.1"), (99999.99, 4, "99999.99"), (22.9914, 4, "22.9914"),
    (22.9914, 3, "22.991"), (22.9914, 2, "22.99"), (19000.0, 3, "19000"), (2, 3, "2"),
    (-0.0001, 3, "0"), (-0.0, 3, "0"), (1e20, 2, "100000000000000000000"),
    ("22.99140", 4, "22.9914"), ("6，451", 3, "6451"), ("另议", 4, "另议"), (True, 3, "1"),
])
def test_fmt_num_keeps_every_digit_up_to_the_cap(value, dec, want) -> None:
    got = fmt_num(value, dec)
    assert got == want
    assert "e+" not in got and "e-" not in got


def test_fmt_num_missing_and_non_finite_are_empty() -> None:
    assert fmt_num(None, 3) == "" and fmt_num(float("nan"), 3) == "" and fmt_num(float("inf")) == ""


@pytest.mark.parametrize("value, want", [
    (1283.8600000000001, "1283.86"), (4653.799999999999, "4653.8"), (0.30000000000000004, "0.3"),
    (8.0789968, "8.0789968"), (105.79572399999999, "105.795724"), (1626.0, "1626"), (1e-07, "0.0000001"),
    (1.5e20, "150000000000000000000"), (-0.0, "0"), (12, "12"), (True, "True"), (None, ""),
    ("  编号 BL-503 ", "编号 BL-503"), (float("nan"), ""),
])
def test_cell_text_has_no_float_noise_and_no_exponent(value, want) -> None:
    assert cell_text(value) == want


def test_cell_text_keeps_dates_as_they_were() -> None:
    from datetime import datetime

    when = datetime(2026, 9, 16, 8, 30)
    assert cell_text(when) == str(when)


# ---------------------------------------------------------------- 真 bug 一：全角逗号的尺寸存成料单时丢掉

def _scan_table(**cells):
    from bll.parsers.scan_table import ScanCell, ScanRow, ScanTable

    row = ScanRow(index=0, selected=True)
    for key, value in cells.items():
        row.cells[key] = ScanCell(key=key, raw=str(value))
    return ScanTable(source_path="识别件.jpg", rows=[row])


def test_fullwidth_comma_sizes_survive_saving_as_material_list() -> None:
    """自检那边读得出 6451，存成料单这边原先读成 None：核对框读扫描件那条路把每一行都勾上，
    这一行存进去宽高是空的，面积公式再也没人核。"""
    from bll.formats.to_order import scan_to_material_list

    table = _scan_table(glass_no="C001", width_mm="6，451", height_mm="1，782", qty="2",
                        total_area_m2="22.9914")
    ml, skipped = scan_to_material_list(table)
    line = ml.sheets[0].lines[0]
    assert skipped == 0
    assert (line.width_mm, line.height_mm, line.qty) == (6451.0, 1782.0, 2)
    assert line.total_area_m2 == 22.9914


# ---------------------------------------------------------------- 真 bug 二：格子里的浮点噪声

def _noisy_xlsx(path: Path) -> Path:
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "合同"
    ws.append(["编号", "高度", "宽度", "面积"])
    ws.append(["BL-1", 3130, 1415, 1283.8600000000001])
    ws.append(["BL-2", 4653.799999999999, 1087, 0.30000000000000004])
    ws.append(["BL-3", 1000, 1.5e-05, 8.0789968])
    wb.save(path)
    return path


def test_table_read_grids_have_no_float_noise(tmp_path) -> None:
    from bll.check.table_read import read_grids, read_tables

    path = _noisy_xlsx(tmp_path / "合同.xlsx")
    (_name, grid, _r, _c), = read_grids(path)
    flat = [c for row in grid for c in row]
    assert "1283.86" in flat and "4653.8" in flat and "0.3" in flat and "8.0789968" in flat
    assert "0.000015" in flat, "科学计数法的格子 AI 核对认不成数"
    for noisy in ("1283.8600000000001", "4653.799999999999", "0.30000000000000004", "1.5e-05"):
        assert noisy not in flat, noisy
    table, = read_tables(path)
    assert table.rows[0].get("面积") == "1283.86"


def test_format_page_plain_text_of_a_sheet_has_no_float_noise(tmp_path) -> None:
    """格式页零 token 的「提取文字」走的就是这一份格子（content._read_sheet → read_grids）。"""
    from bll.formats.content import read_content

    got = read_content(_noisy_xlsx(tmp_path / "合同.xlsx"))
    assert got.ok
    assert "1283.86" in got.text and "1283.8600000000001" not in got.text
    assert "4653.799999999999" not in got.text and "e-05" not in got.text


class _Cell:
    def __init__(self, ctype, value) -> None:
        self.ctype, self.value = ctype, value


class _Sheet:
    """xlrd 工作表的最小替身：只有 nrows / ncols / cell(r, c)。"""

    def __init__(self, cells) -> None:
        self._cells = cells
        self.nrows = len(cells)
        self.ncols = max(len(r) for r in cells)

    def cell(self, r, c):
        return self._cells[r][c]


def test_xls_number_cells_read_as_text_have_no_float_noise() -> None:
    import xlrd

    from bll.parsers import piece_table, xls_material

    sheet = _Sheet([[_Cell(xlrd.XL_CELL_NUMBER, 4653.799999999999), _Cell(xlrd.XL_CELL_NUMBER, 101.0),
                     _Cell(xlrd.XL_CELL_TEXT, "  BL-503 "), _Cell(xlrd.XL_CELL_EMPTY, "")]])
    for read in (xls_material._cell_text, piece_table._text):                # noqa: SLF001
        assert [read(sheet, 0, c) for c in range(4)] == ["4653.8", "101", "BL-503", ""], read


def test_sheet_scan_keeps_the_digits_excel_shows(tmp_path) -> None:
    """Excel 那条路原先截到 6 位小数（8.0789968 → 8.078997），存成料单、导出去的都是截过的数。"""
    openpyxl = pytest.importorskip("openpyxl")
    from bll.parsers.sheet_scan import read_sheet_table

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["锦绣前程玻璃有限责任公司订单"])
    ws.append(["序号", "编号", "规    格", "", "数量（块）", "平方米", "单价\n（元/㎡）", "金额（元）", "备注"])
    ws.append(["", "", "高度（mm）", "宽度（mm）", "", "", "", "", ""])
    ws.append(["产品名称:19mm超白钢化", "", "", "", "", "", "", "", ""])
    ws.append(["", "A1", 3130, 1609.33, 1, 5.0372029, 350, 1763.021015, ""])
    ws.append(["", "A2", 2809.33, 2875.8, 1, 8.0789968, 350, 2827.64888, ""])
    path = tmp_path / "订单.xlsx"
    wb.save(path)
    table = read_sheet_table(path)
    areas = [r.get("total_area_m2") for r in table.detail_rows]
    assert areas == ["5.0372029", "8.0789968"], areas


# ---------------------------------------------------------------- %g 的残余

def test_statement_min_area_goes_into_the_formula_unrounded() -> None:
    from bll import exports_statement_xls as st

    assert st._area_text(0.5) == "0.5"                                       # noqa: SLF001
    assert st._area_text(0.5555555) == "0.5555555", "最低计费面积进公式时被 %g 截成 6 位"   # noqa: SLF001
    assert st._num("1,234.50") == 1234.5 and st._num("nan") is None         # noqa: SLF001


def test_elevation_sizes_keep_their_decimals() -> None:
    from bll.dwg import elevation

    assert elevation._fmt(12345.67) == "12345.67"                           # noqa: SLF001
    assert elevation._fmt(1599.9999999998) == "1600"                        # noqa: SLF001 - CAD 的浮点噪声照样挡掉
    assert elevation._fmt(4653.8) == "4653.8" and elevation._fmt(None) == ""   # noqa: SLF001


def test_drawing_piece_sizes_that_differ_in_the_second_decimal_stay_two_numbers() -> None:
    """图纸读玻璃（`dwg/pieces`）：同一个编号画成两种尺寸时，那句话里要摆出两个不同的数。
    %g 只留 6 位有效数字，12345.67 与 12345.68 都印成 12345.7——「画成了 2 种尺寸：12345.7×3045.5 /
    12345.7×3045.5」，一句话里两个一模一样的数（2026-10-04 第五波合并那一笔换成 fmt_num(x, 3)）。"""
    ezdxf = pytest.importorskip("ezdxf")
    from bll.dwg import pieces

    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    for name, w, x in (("PIECE_C", 12345.67, 0.0), ("PIECE_D", 12345.68, 20000.0)):
        blk = doc.blocks.new(name=name)
        blk.add_lwpolyline([(0, 0), (w, 0), (w, 3045.5), (0, 3045.5)], close=True)
        blk.add_attdef("BH", insert=(100, 100), height=100)
        msp.add_blockref(name, (x, 0)).add_auto_attribs({"BH": "BL-414"})
    got = {p.glass_no: p for p in pieces.read_pieces(doc).pieces}["BL-414"]
    said = " ".join(got.flags)
    assert "12345.67×3045.5 / 12345.68×3045.5" in said, said
    assert got.width is None and got.height is None


def test_box_size_mismatch_quotes_both_sizes_in_full() -> None:
    """按框核对「两边尺寸对不上」那句（`check/cross_box._sizes_text`）：原值回显，不替人四舍五入。"""
    from bll.check.cross_box import _sizes_text

    assert _sizes_text([(12345.67, 1000.0), (4653.799999999999, 1736.0)]) == \
        "12345.67×1000、4653.8×1736"                                          # noqa: SLF001


def test_drawing_size_limit_is_said_without_an_exponent(tmp_path) -> None:
    """自动读取上限（`dwg/service._refuse_if_too_big`）配得很小时那句话：%g 印成「1e-05 MB」（铁律 6）。"""
    from bll.dwg.service import DrawingTooLarge, _refuse_if_too_big

    dxf = tmp_path / "图.dxf"
    dxf.write_bytes(b"0" * 2048)
    with pytest.raises(DrawingTooLarge) as err:
        _refuse_if_too_big(dxf, 0.00001, "这份图纸")                          # noqa: SLF001
    said = str(err.value)
    assert "上限 0.00001 MB" in said and "e-" not in said, said


def test_extra_charge_notes_keep_their_digits(tmp_path) -> None:
    """附加计费那一句括号里的数照原样写全：%g 只留 6 位有效数字，1234.567 米说成 1234.57 米、
    1234567 个说成 1.23457e+06 个、1234.5678 元/个说成 1234.57 元/个。断言落在括号里——名字
    「粘附框共计1234.567米」本身就带着原文，只查子串「1234.567米」老代码上也过（2026-10-04 复核指出）。"""
    openpyxl = pytest.importorskip("openpyxl")
    from bll.parsers.xls_material import parse_material_list

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["锦绣前程玻璃有限责任公司订单"])
    ws.append(["序号", "编号", "规    格", "", "数量（块）", "平方米", "单价\n（元/㎡）", "金额（元）", "备注"])
    ws.append(["", "", "高度（mm）", "宽度（mm）", "", "", "", "", ""])
    ws.append(["产品名称:19mm超白钢化", "", "", "", "", "", "", "", ""])
    ws.append(["", "A1", 3130, 1415, 2, 8.8579, 165, 1461.5535, ""])
    ws.append(["粘附框共计1234.567米", "", "", "", "", "", "15.125元/米", 18672.83, ""])
    ws.append(["切边共计1234567个", "", "", "", "", "", "1234.5678元/个", 1524157875.0, ""])
    path = tmp_path / "订单.xlsx"
    wb.save(path)
    ml = parse_material_list(str(path))
    notes = [n for s in ml.sheets for n in s.notes if n.startswith("附加计费")]
    said = " ".join(notes)
    assert "（1234.567米，15.125元/米）" in said, notes
    assert "（1234567个，1234.5678元/个）" in said, notes
    assert "e+" not in said, notes


def test_selfcheck_quotes_the_written_total_in_full() -> None:
    from bll.parsers.scan_selfcheck import selfcheck
    from bll.parsers.scan_table import ScanCell, ScanRow, ScanTable

    detail = ScanRow(index=0)
    for k, v in (("glass_no", "A"), ("width_mm", "1000"), ("height_mm", "1000"), ("qty", "1"),
                 ("total_area_m2", "1")):
        detail.cells[k] = ScanCell(key=k, raw=v)
    total = ScanRow(index=1, is_total=True)
    total.cells["total_area_m2"] = ScanCell(key="total_area_m2", raw="1197.919")
    total.cells["qty"] = ScanCell(key="qty", raw="1234567")
    table = selfcheck(ScanTable(rows=[detail, total]))
    said = " ".join(table.issues)
    assert "图上合计写的是 1197.919 ㎡" in said, said
    assert "图上合计写的是 1234567 片" in said and "e+" not in said, said


# ---------------------------------------------------------------- 各处的精度与缺值说法：一个字没动

def test_each_caller_keeps_its_recorded_precision_and_missing_text() -> None:
    from bll import exports_contract
    from bll.check import rules
    from bll.formats import ai_form, form_check, sheet_facts
    from bll.pricing import cost_model, engine

    # 报价 4 位（2026-08-28）、核对报告 3 位（2026-09-15）、Word 合同 2 位
    assert engine._num(22.9914) == "22.9914" and engine._num(None) == "未提供"          # noqa: SLF001
    assert engine._num(622384.45) == "622384.45" and engine._num(289503.85) == "289503.85"   # noqa: SLF001
    assert cost_model._fmt(0.8333333) == "0.8333"                                     # noqa: SLF001
    assert rules._fmt(22.9914) == "22.991" and rules._fmt(None) == "未提供"              # noqa: SLF001
    assert ai_form._fmt(22.9914) == "22.991" and ai_form._fmt(None) == ""              # noqa: SLF001
    assert form_check._fmt(22.9914) == "22.991" and form_check._fmt("另议") == "另议"   # noqa: SLF001
    assert sheet_facts._fmt(622384.45) == "622384.45"                                 # noqa: SLF001
    assert exports_contract._fmt(22.9914) == "22.99" and exports_contract._fmt(None) == ""   # noqa: SLF001
    assert exports_contract._fmt(1600.04, 1) == "1600"                                 # noqa: SLF001

    # 边角输入（2026-10-04 复核要求逐个钉住）：读不成数的空字串照原样印空（报价、成本模型的老口径），
    # nan 不印成「nan」，None 不印成英文「None」
    nan = float("nan")
    assert engine._num("") == "" and cost_model._fmt("") == ""                        # noqa: SLF001
    assert engine._num("另议") == "另议" and cost_model._fmt("另议") == "另议"            # noqa: SLF001
    assert rules._fmt(nan) == "未提供" and exports_contract._fmt(nan) == ""             # noqa: SLF001
    assert sheet_facts._fmt(None) == "" and sheet_facts._fmt(nan) == ""               # noqa: SLF001
    assert ai_form._fmt(nan) == ""                                                    # noqa: SLF001

    # 表单预填（`forms._num`，与报价同样 4 位）：第五波合并那一笔转调 numfmt。三个调用点只交数，
    # 结果逐字不变；nan 原先在 int(f) 那一步抛 ValueError
    from bll import forms

    assert forms._num(622384.45) == "622384.45" and forms._num(19000.0) == "19000"     # noqa: SLF001
    assert forms._num(22.99144) == "22.9914" and forms._num(3) == "3"                 # noqa: SLF001
    assert forms._num(nan) == ""                                                      # noqa: SLF001


def test_model_answers_like_nan_are_not_numbers() -> None:
    """读的那一份：去千分位逗号（全角半角）照旧；模型回的 "nan" / "inf" 原先读成 NaN / inf 往下传。"""
    from bll.formats import ai_form, form_check

    assert ai_form._num("1，234.5") == 1234.5 and ai_form._num("nan") is None          # noqa: SLF001
    assert form_check._num("1,234.5") == 1234.5 and form_check._num("inf") is None      # noqa: SLF001


def test_pricing_page_cells_only_format_real_numbers() -> None:
    """价目表那张表里也摆配置名、编号这些字：读成数会把「001」摆成「1」，所以只把真正的数交出去。
    2026-10-22 价目表从报价页搬进设置页「价目表」那一组（`activity/price_books_panel.py`）。"""
    pytest.importorskip("PySide6")
    from activity import price_books_panel

    fmt = price_books_panel._fmt                                                       # noqa: SLF001
    assert fmt("001") == "001" and fmt("") == "未提供" and fmt(None) == "未提供"
    assert fmt(22.9914) == "22.9914" and fmt(622384.45) == "622384.45" and fmt(19000.0) == "19000"
    assert fmt(float("nan")) == "未提供"


def test_missing_values_are_never_printed_as_english() -> None:
    """成本模型的留痕原先 `float(None)` 落进 except、原样印出「None」（取材率只配了上限时那一步）；
    报价那一份对 nan 原先直接抛异常。"""
    from bll.pricing import cost_model, engine

    assert cost_model._fmt(None) == "未提供"                                            # noqa: SLF001
    assert engine._num(float("nan")) == "未提供"                                        # noqa: SLF001


# ---------------------------------------------------------------- %g 护栏

#: 放行名单（本流自己的文件）：(文件, 格式说明) → (处数, 理由)。**处数是上限也是下限**：多一处是新写的
#: %g，少一处说明这边改好了，这一项要同一笔改小或删掉（名单只许变短，同 test_no_hints_ui 的 BLL_MESSAGE_MODULES）。
G_ALLOWED = {
    ("bll/numfmt.py", ".15g"): (
        1, "cell_text 的本意就是 Excel 那 15 位有效数字；出来带 e 的当场换成定点写法，不出科学计数法"),
}

#: 别家文件里的 %g：**只当上限，不查「改好了没删」**。这几个文件不归第五波 A 流改——有的已交接给别的流 /
#: 会话，有的是有意留着的；那边去掉 %g 时不会、也不该来动这份测试，按处数卡死下限的话，交接一落地这条
#: 用例就在别人的合并上红（2026-10-04 复核指出）。改好了想顺手删掉这一项也行，不删不红。
#: 交接里的 dwg/pieces（14 处）、check/cross_box（2 处）、dwg/service（1 处）第五波合并那一笔换成了
#: numfmt.fmt_num，三项同一笔删了；剩下的一项是有意留的、一项归收件箱。
G_ELSEWHERE = {
    ("bll/dwg/pdf_vector.py", ".6g"): (
        1, "比例换算系数（1 点 = 多少 mm）本来就只要 6 位有效数字（2026-10-03 复核认过）；它不是金额也不是尺寸"),
    ("bll/inbox/glass_spec.py", "g"): (
        1, "收件箱归 erpf-24，这一波不动：fmt_mm 只写厚度 / 宽度这种毫米数，6 位以内 %g 是准的"),
}

_PCT_G = re.compile(r"%[#0\- +]*(?:\*|\d+)?(?:\.(?:\*|\d+))?[gG]")
_BRACE_G = re.compile(r"\{[^{}]*:([^{}]*[gG])\}")


def _spec_text(spec) -> str:
    return "".join(str(v.value) if isinstance(v, ast.Constant) else "{}" for v in spec.values)


def g_specs(source: str) -> list:
    """一段源码里所有 `g` 型格式说明：f-string、`%` 格式化、`"…".format(…)`、`format(x, "g")`。

    走 AST：注释与 docstring 里写着的 `f"{v:g}"`（「别退回 %g」那几句留档）不算。"""
    out = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FormattedValue) and node.format_spec is not None:
            spec = _spec_text(node.format_spec)
            if spec[-1:] in ("g", "G"):
                out.append(spec)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) \
                and isinstance(node.left, ast.Constant) and isinstance(node.left.value, str):
            out.extend(m.group(0) for m in _PCT_G.finditer(node.left.value))
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "format" \
                    and isinstance(func.value, ast.Constant) and isinstance(func.value.value, str):
                out.extend(m.group(1) for m in _BRACE_G.finditer(func.value.value))
            if isinstance(func, ast.Name) and func.id == "format" and len(node.args) >= 2 \
                    and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str) \
                    and node.args[1].value[-1:] in ("g", "G"):
                out.append(node.args[1].value)
    return out


def test_the_scanner_catches_every_way_to_write_g() -> None:
    src = ('a = f"{v:g}"\nb = f"{v:.3g}"\nc = "%g" % v\nd = "{:g}".format(v)\ne = format(v, "g")\n'
           'f = f"{v:>8G}"\n"""docstring 里写着 f"{v:g}" 不算"""\n# 注释里 {v:g} 也不算\n')
    assert sorted(g_specs(src)) == sorted(["g", ".3g", "%g", "g", "g", ">8G"])


def _app_files():
    for d in ("activity", "bll", "ui"):
        yield from sorted((ROOT / d).rglob("*.py"))


def test_no_new_g_format_in_app_code() -> None:
    found: dict = {}
    for path in _app_files():
        rel = path.relative_to(ROOT).as_posix()
        for spec in g_specs(path.read_text(encoding="utf-8")):
            found[(rel, spec)] = found.get((rel, spec), 0) + 1
    ceiling = {**G_ELSEWHERE, **G_ALLOWED}
    extra = {k: n for k, n in found.items() if n > ceiling.get(k, (0, ""))[0]}
    assert not extra, ("这些地方新写了 %g 型格式（只留 6 位有效数字：622384.45 → 622384、122 万 → 1.23457e+06）；"
                       f"用 bll/numfmt.fmt_num(值, 小数位)：{extra}")
    stale = {k: (found.get(k, 0), n) for k, (n, _why) in G_ALLOWED.items() if found.get(k, 0) < n}
    assert not stale, f"这几项改好了（现有处数, 名单上的处数），把放行名单同一笔改小或删掉：{stale}"


def test_a_fix_in_someone_elses_file_does_not_turn_the_guard_red(monkeypatch) -> None:
    """别家文件里少了一处 %g（交接落地了），护栏照样绿；本流自己的文件少了一处，照样要求改名单。"""
    real = g_specs

    def fewer(source: str) -> list:
        got = real(source)
        if "def fmt_mm" in source and got:                 # bll/inbox/glass_spec.py 那边改好了
            got = got[1:]
        return got

    monkeypatch.setattr(sys.modules[__name__], "g_specs", fewer)
    test_no_new_g_format_in_app_code()
    assert not set(G_ALLOWED) & set(G_ELSEWHERE)

    def own_fixed(source: str) -> list:
        got = real(source)
        return [s for s in got if s != ".15g"] if "_EXACT_INT = " in source else got   # bll/numfmt.py

    monkeypatch.setattr(sys.modules[__name__], "g_specs", own_fixed)
    with pytest.raises(AssertionError, match="放行名单同一笔改小或删掉"):
        test_no_new_g_format_in_app_code()


def test_every_allowed_g_format_says_why() -> None:
    for key, (count, why) in {**G_ALLOWED, **G_ELSEWHERE}.items():
        assert count >= 1 and len(why) >= 10, key
