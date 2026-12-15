"""整理页「程序能直接读的 Excel 料单」接管逐片之前先自检（2026-12-03 比对组组12）；客户的表头交给模型认（2026-12-15）。

病根（12-03）：程序从 Excel 里读出**任意一行**就整个接管逐片、叫模型逐片留空，读得全不全不查。组12（单行表头「宽度(L)/mm」）
读出 3 行、宽高全空照样接管；图纸组卢旺达那份（表头「宽 / 高 / 片数 / 玻璃编号」）54 行宽高数量全空照样接管。用户拍板两层：
接管前先自检（宽 / 高 / 数量缺了、面积或片数对不上合计就不接管）；读歪了的交给模型对列，程序照它读、再过同一道自检。
12-15 用户：「这些东西模型一定是读的明白语义的，就不用管词语对应了」——客户的表头一律交给模型认（不再先按词表读），
同一种表头记下来只问一次（`bll/formats/column_map`；导入那条路在 `tests/test_column_map.py`）。数据全是现造的。
"""

from __future__ import annotations

import sys
from pathlib import Path

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bll.formats import column_map, sheet_facts  # noqa: E402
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
    assert column_map.material_problem(_ml(_line(), _line(q=10, area=66.92), total_qty=11, total_area=73.61)) == ""


def test_missing_width_height_or_qty_fails():
    assert "宽或高" in column_map.material_problem(_ml(_line(w=None)))
    assert "宽或高" in column_map.material_problem(_ml(_line(h=1)))          # 宽 1 毫米：把数量读成了宽
    assert "数量" in column_map.material_problem(_ml(_line(q=2), _line(q=None)))
    # 每一行数量都空着：原件没写（组2 那份合同只写面积），不算读错
    assert column_map.material_problem(_ml(_line(q=None), _line(q=None))) == ""


def test_totals_area_first_then_pieces():
    # 面积对得上、片数合计写错了（哈尔滨华腾员工合同：表尾 28 片、逐行 34 片、面积逐分对得上）：读得一行不差，不拦
    assert column_map.material_problem(_ml(_line(q=2, area=13.38), _line(q=3, area=20.07),
                                           total_qty=4, total_area=33.45)) == ""
    # 少读了一行：面积对不上
    assert "面积" in column_map.material_problem(_ml(_line(), total_area=13.38))
    # 没有面积合计时看片数
    one = _line(area=None)
    assert "片" in column_map.material_problem(_ml(one, total_qty=2))


# ---------------------------------------------------------------- 客户的表头交给模型认

def _rwanda_like(tmp_path: Path) -> Path:
    """表头只写「宽」「高」「片数」，玻璃编号在后面；表尾「批准：」落在编号那一列。"""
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


def test_without_the_model_a_customer_table_is_not_taken_over(tmp_path):
    """问不了模型、又没记过这种表头：不退回词表，逐片照旧由模型整份读。"""
    p = _rwanda_like(tmp_path)

    def unready(_prompt):
        raise column_map.AskFailed("模型是演示模式")

    assert not sheet_facts.collect(_Content(p), ask=unready).has_rows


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


def _youbo(tmp_path: Path, name: str, rows) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["材料编号", "规格型号", "宽（W）", "高（H）", "数量"])
    for row in rows:
        ws.append(list(row))
    p = tmp_path / name
    wb.save(p)
    return p


_YOUBO = {"tables": [{"sheet": "Sheet", "header_row": 1,
                      "columns": {"glass_no": "材料编号", "product_config": "规格型号", "width_mm": "宽（W）",
                                  "height_mm": "高（H）", "qty": "数量"}}]}


def test_a_header_the_word_table_never_knew_is_read_and_remembered(tmp_path):
    """组8 友玻那种表头（「材料编号 | 规格型号 | 宽（W）| 高（H）」）：原先程序一行都读不出、只能交给模型整份读；
    现在问一次模型认列，程序照它读；同一种表头的下一份不再问。"""
    asked: list = []

    def ask(prompt):
        asked.append(prompt)
        return _YOUBO

    first = sheet_facts.collect(_Content(_youbo(tmp_path, "友玻.xlsx", [("N-1", "12+12Ar+12", 1784, 5719, 1)])), ask=ask)
    assert [(r["glass_no"], r["width_mm"], r["height_mm"], r["qty"]) for r in first.rows] == [("N-1", 1784, 5719, 1)]
    again = sheet_facts.collect(_Content(_youbo(tmp_path, "友玻2.xlsx", [("N-2", "12+12Ar+12", 1600, 5000, 2),
                                                                         ("N-3", "12+12Ar+12", 1500, 5000, 1)])),
                                ask=ask)
    assert len(asked) == 1                                   # 记下了，第二份没再问
    assert [(r["glass_no"], r["qty"]) for r in again.rows] == [("N-2", 2), ("N-3", 1)]


def test_rows_the_model_did_not_place_keep_the_program_from_taking_over(tmp_path, monkeypatch):
    """认行那一问漏了几行（宽写成「1555+1955」的梯形玻璃）：程序读的逐片少了这几片，不接管，照旧由模型整份读。
    2026-12-16 比对组真跑组4 第二遍：10 片梯形模型没列，程序接管了剩下 19 行、说「一行不删、一行不改」，少了 10 片
    （原先只拦模型说了是「宽高没写全的玻璃」的那几片，`column_map.dropped_pieces`）。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["玻璃编码", "成品宽度(mm)", "成品高度(mm)", "数量（片）"])
    ws.append(["B-XY-01", 2984, 2489, 1])
    ws.append(["B-XY-03", "1555+1955", 2489, 1])
    ws.append(["合计", None, None, 2])
    p = tmp_path / "玻璃幕墙.xlsx"
    wb.save(p)
    table = {"tables": [{"sheet": "Sheet", "header_row": 1,
                         "columns": {"glass_no": "玻璃编码", "width_mm": "成品宽度(mm)", "height_mm": "成品高度(mm)",
                                     "qty": "数量（片）"}}]}

    def model(rows):
        return lambda prompt: {"items": rows} if "不是一片玻璃" in prompt else table

    monkeypatch.setattr(column_map, "ask_model", model([{"sheet": "Sheet", "row": 4, "kind": "total", "qty": "D"}]))
    assert not sheet_facts.collect(_Content(p)).has_rows
    placed = [{"sheet": "Sheet", "row": 3, "kind": "unsized"}, {"sheet": "Sheet", "row": 4, "kind": "total", "qty": "D"}]
    monkeypatch.setattr(column_map, "ask_model", model(placed))
    assert not sheet_facts.collect(_Content(tmp_path / "玻璃幕墙.xlsx")).has_rows      # 说了是没写全的：原先就不接管
