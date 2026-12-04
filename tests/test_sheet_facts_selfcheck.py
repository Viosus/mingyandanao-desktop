"""整理页「程序能直接读的 Excel 料单」接管逐片之前先自检；自己读歪了的交给模型对列（2026-12-03 比对组组12）。

病根：程序从 Excel 里读出**任意一行**就整个接管逐片、叫模型逐片留空，读得全不全不查。组12（单行表头「宽度(L)/mm」）读出 3 行、
宽高全空照样接管；图纸组卢旺达那份（表头「宽 / 高 / 片数 / 玻璃编号」）54 行宽高数量全空照样接管。用户拍板两层：
接管前先自检（宽 / 高 / 数量缺了、面积或片数对不上合计就不接管）；自己读歪了的交给模型对列，程序照它读、再过同一道自检。
一行都没读出来的表不问模型（它们本来就由模型整份读）。数据全是现造的。
"""

from __future__ import annotations

import sys
from pathlib import Path

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bll.formats import sheet_facts  # noqa: E402
from schemas.order import MaterialLine, MaterialList, MaterialSheet  # noqa: E402


class _Content:
    """`sheet_facts.collect` 只看 `parts` 里每一份的 path 与 fmt。"""

    def __init__(self, path: Path):
        self.path, self.fmt, self.parts = str(path), "sheet", []


def _ml(*lines, total_qty=None, total_area=None) -> MaterialList:
    return MaterialList(sheets=[MaterialSheet(sheet_name="S", lines=list(lines), total_qty=total_qty,
                                              total_area_m2=total_area)])


def _line(w=1220, h=5485, q=1, area=6.69, no="A-1") -> MaterialLine:
    return MaterialLine(glass_no=no, width_mm=w, height_mm=h, qty=q, total_area_m2=area)


# ---------------------------------------------------------------- 自检本身

def test_a_complete_reading_passes():
    assert sheet_facts.material_problem(_ml(_line(), _line(q=10, area=66.92), total_qty=11, total_area=73.61)) == ""


def test_missing_width_height_or_qty_fails():
    assert "宽或高" in sheet_facts.material_problem(_ml(_line(w=None)))
    assert "宽或高" in sheet_facts.material_problem(_ml(_line(h=1)))          # 宽 1 毫米：把数量读成了宽
    assert "数量" in sheet_facts.material_problem(_ml(_line(q=None)))


def test_totals_area_first_then_pieces():
    # 面积对得上、片数合计写错了（哈尔滨华腾员工合同：表尾 28 片、逐行 34 片、面积逐分对得上）：读得一行不差，不拦
    assert sheet_facts.material_problem(_ml(_line(q=2, area=13.38), _line(q=3, area=20.07),
                                            total_qty=4, total_area=33.45)) == ""
    # 少读了一行：面积对不上
    assert "面积" in sheet_facts.material_problem(_ml(_line(), total_area=13.38))
    # 没有面积合计时看片数
    one = _line(area=None)
    assert "片" in sheet_facts.material_problem(_ml(one, total_qty=2))


# ---------------------------------------------------------------- 读歪了的表

def _rwanda_like(tmp_path: Path) -> Path:
    """表头只写「宽」「高」「片数」，玻璃编号在后面：程序的两种读法都读歪（宽高全空）。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(["某某玻璃有限公司"])
    ws.append(["外协订单明细表"])
    ws.append(["序号", "种类", "宽", "高", "片数", "面积", "单价", "总计", "图号", "形状", "玻璃编号"])
    rows = [(1, 3153, 2473, 1, 7.797369), (2, 2613, 2473, 4, 25.847796), (3, 2930, 2473, 1, 7.24589)]
    for seq, w, h, q, a in rows:
        ws.append([seq, "8+20A+8", w, h, q, a, 295, round(a * 295, 6), "GL02b-01", "矩形", f"GL02b-01-{seq:02d}/S"])
    ws.append(["合计：", "", "", "", 6, 40.890055, "", ""])
    ws.append(["制表:某某", "", "", "", "审核：", "", "", "", "", "", "批准："])
    p = tmp_path / "外协订单明细.xlsx"
    wb.save(p)
    return p


_GOOD = {"tables": [{"sheet": "Sheet1", "header_row": 3,
                     "columns": {"glass_no": "玻璃编号", "width_mm": "宽", "height_mm": "高", "qty": "片数",
                                 "product_config": "种类", "total_area_m2": "面积", "unit_price": "单价"}}]}


def _program_reads_it_wrong(path: Path) -> bool:
    from bll.parsers.xls_material import parse_material_list

    ml = parse_material_list(str(path))
    return any(s.lines for s in ml.sheets) and bool(sheet_facts.material_problem(ml))


def test_a_misread_table_is_not_taken_over_without_the_model(tmp_path):
    p = _rwanda_like(tmp_path)
    assert _program_reads_it_wrong(p)                      # 前提：程序确实读歪了（读出了行，宽高空着）
    facts = sheet_facts.collect(_Content(p))
    assert not facts.has_rows                              # 原先照样接管、逐片全空


def test_the_model_maps_columns_and_the_program_reads_the_numbers(tmp_path):
    p = _rwanda_like(tmp_path)
    asked: list[str] = []
    facts = sheet_facts.collect(_Content(p), ask=lambda prompt: (asked.append(prompt), _GOOD)[1])
    assert len(asked) == 1 and "玻璃编号" in asked[0] and "外协订单明细.xlsx" in asked[0]
    assert [(r["glass_no"], r["width_mm"], r["height_mm"], r["qty"], r["unit_price"]) for r in facts.rows] == [
        ("GL02b-01-01/S", 3153, 2473, 1, 295), ("GL02b-01-02/S", 2613, 2473, 4, 295),
        ("GL02b-01-03/S", 2930, 2473, 1, 295)]          # 表尾「批准：」落在编号那一列的那一行不算一片
    assert all(r["product_config"] == "8+20A+8" for r in facts.rows)


def test_a_mapping_naming_columns_not_in_the_header_is_refused(tmp_path):
    p = _rwanda_like(tmp_path)
    bad = {"tables": [{"sheet": "Sheet1", "header_row": 3,
                       "columns": {"glass_no": "编号", "width_mm": "宽度", "height_mm": "高度", "qty": "片数"}}]}
    assert not sheet_facts.collect(_Content(p), ask=lambda _p: bad).has_rows


def test_a_mapping_that_still_misses_numbers_is_refused(tmp_path):
    p = _rwanda_like(tmp_path)
    wrong = {"tables": [{"sheet": "Sheet1", "header_row": 3,      # 把「形状」当成数量：一格数都没有
                         "columns": {"glass_no": "玻璃编号", "width_mm": "宽", "height_mm": "高", "qty": "形状"}}]}
    assert not sheet_facts.collect(_Content(p), ask=lambda _p: wrong).has_rows


def test_the_model_failing_falls_back_quietly(tmp_path):
    p = _rwanda_like(tmp_path)

    def boom(_prompt):
        raise RuntimeError("连不上")

    assert not sheet_facts.collect(_Content(p), ask=boom).has_rows
    assert not sheet_facts.collect(_Content(p), ask=lambda _p: {}).has_rows


def test_a_table_read_completely_never_asks_the_model(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["序号", "玻璃编号", "玻璃配置", "数量", "单件面积", "总面积"])
    ws.append(["", "", "", "", "", ""])
    ws.cell(2, 7).value = "宽度W"
    ws.cell(2, 8).value = "高度H"
    ws.append([1, "BL-1", "6+12A+6", 2, 1.5, 3.0, 1000, 1500])
    p = tmp_path / "料单.xlsx"
    wb.save(p)
    asked: list = []
    facts = sheet_facts.collect(_Content(p), ask=lambda prompt: asked.append(prompt) or {})
    assert facts.has_rows and asked == []


def test_a_table_the_program_reads_nothing_from_does_not_ask(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["材料编号", "规格型号", "宽（W）", "高（H）", "数量"])
    ws.append(["N-1", "12+12Ar+12", 1784, 5719, 1])
    p = tmp_path / "友玻.xlsx"
    wb.save(p)
    asked: list = []
    facts = sheet_facts.collect(_Content(p), ask=lambda prompt: asked.append(prompt) or _GOOD)
    assert not facts.has_rows and asked == []              # 照旧由模型整份读，不多问一次
