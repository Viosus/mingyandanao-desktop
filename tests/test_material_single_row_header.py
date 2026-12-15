"""客户料单只有一行表头、宽高写在表头那一行（2026-12-03 比对组组12「玻璃明细」）。

原先 `xls_material._find_header` 只在表头**下一行**找「宽度 / 高度」（冠鲁那种两行表头），明细从表头下面第二行起：
单行表头的表宽高一列都认不出、第一行明细被当成次行跳过。整理页把这份表当「程序能直接读的料单」，逐片宽高全空、少一行，
模型那一遍根本不问逐片，填不回来——看上去像模型读不出宽高，其实是程序读表那一步。
数据是现造的（真单据在 docs/比对组，不进 git）。
2026-12-15 起客户料单经 `bll/formats/column_map`（模型认表头、程序照列读；这里由 `tests/probes_column_map` 替模型作答），
原先那张词表删了，这几条照旧锁读出来的东西。
"""

from __future__ import annotations

import sys
from pathlib import Path

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.probes_column_map import read as read_customer  # noqa: E402 - 客户料单经 column_map

_CONFIG = "TP12（单银LOW-E)+12A+TP12+12A+TP12mm钢化中空玻璃"


def _book(tmp_path: Path, *, total_label: str = "合计") -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"] = "品牌：某某单银　　结构胶，银铝条"
    ws.merge_cells("A1:J1")
    ws.append(["序号", "玻璃编号", "规格型号", "宽度(L)/mm", "高度(H)/mm", "数量/块",
               "单块面积/㎡", "面积合计/㎡", "颜色", "加工图"])
    rows = [
        (1, "南-01A", 1220, 5485, 1, 6.69, 6.69),
        (2, "南-01", 1220, 5485, 10, 6.69, 66.92),
        (3, "北-03", 1185, 3970, 4, 4.70, 18.82),
    ]
    for seq, no, w, h, q, pa, ta in rows:
        r = ws.max_row + 1
        ws.append([seq, no, _CONFIG, w, h, q, pa, ta, "已封样为准", "玻璃加工图二", 550])
        ws.cell(r, 12).value = f"=K{r}*H{r}"         # 没有缓存值的公式格，同真单据
    r = ws.max_row + 1
    ws.cell(r, 1).value = total_label
    ws.cell(r, 6).value = 15
    ws.cell(r, 8).value = 92.43
    p = tmp_path / "玻璃明细.xlsx"
    wb.save(p)
    return p


def test_single_row_header_reads_width_height_and_every_row(tmp_path):
    ml = read_customer(_book(tmp_path))
    lines = [ln for s in ml.sheets for ln in s.lines]
    assert [ln.glass_no for ln in lines] == ["南-01A", "南-01", "北-03"]       # 第一行不再被当成次行跳过
    assert [(ln.width_mm, ln.height_mm, ln.qty) for ln in lines] == [
        (1220, 5485, 1), (1220, 5485, 10), (1185, 3970, 4)]
    assert [ln.piece_area_m2 for ln in lines] == [6.69, 6.69, 4.70]            # 「单块面积」
    assert [ln.total_area_m2 for ln in lines] == [6.69, 66.92, 18.82]          # 「面积合计」
    assert all(ln.product_config == _CONFIG for ln in lines)                   # 「规格型号」
    assert all(ln.drawing_no == "玻璃加工图二" for ln in lines)                # 「加工图」
    sheet = ml.sheets[0]
    assert (sheet.total_qty, sheet.total_area_m2) == (15, 92.43)               # 表尾「合计」
    # 宽高面积都读到了，公式格（单价×面积那一列）不再被说成「宽/高/面积因此缺失」，合计也对得上
    assert ml.warnings == []


def test_total_row_still_read_when_it_says_zongji(tmp_path):
    ml = read_customer(_book(tmp_path, total_label="总计"))
    assert (ml.sheets[0].total_qty, ml.sheets[0].total_area_m2) == (15, 92.43)


# ---------------------------------------------------------------- 没有表头的单价列：照公式认（2026-12-03 组12 第二笔）

def test_a_headerless_price_column_is_read_through_the_amount_formula(tmp_path):
    """K 列没有表头、L 列每一行 `=K*面积合计`：K 就是单价（xlsx 里看公式原文，公式没有算好的值也认）。"""
    ml = read_customer(_book(tmp_path))
    lines = [ln for s in ml.sheets for ln in s.lines]
    assert [ln.unit_price for ln in lines] == [550, 550, 550]
    assert all(ln.amount is None for ln in lines)          # 公式没有算好的值：金额不替它算，交给程序算价
    assert ml.has_price


def test_a_headerless_column_without_such_a_formula_is_not_guessed(tmp_path):
    wb = openpyxl.load_workbook(_book(tmp_path))
    ws = wb.active
    for r in range(3, 6):
        ws.cell(r, 12).value = f"=K{r}+H{r}"                # 不是「×面积」：不认
    p = tmp_path / "别的公式.xlsx"
    wb.save(p)
    lines = [ln for s in read_customer(p).sheets for ln in s.lines]
    assert all(ln.unit_price is None for ln in lines)


def test_written_amounts_that_multiply_out_also_name_the_price(tmp_path):
    """公式有算好的值（这里直接写数）：两行以上每一行「这一列 × 面积合计」都等于另一列写着的数。"""
    wb = openpyxl.load_workbook(_book(tmp_path))
    ws = wb.active
    for r in range(3, 6):
        ws.cell(r, 12).value = round(ws.cell(r, 11).value * ws.cell(r, 8).value, 2)
    p = tmp_path / "算好的值.xlsx"
    wb.save(p)
    lines = [ln for s in read_customer(p).sheets for ln in s.lines]
    assert [ln.unit_price for ln in lines] == [550, 550, 550]
    assert [ln.amount for ln in lines] == [3679.5, 36806.0, 10351.0]   # 原件写着的金额


def test_written_amounts_that_do_not_multiply_out_name_nothing(tmp_path):
    wb = openpyxl.load_workbook(_book(tmp_path))
    ws = wb.active
    for r in range(3, 6):
        ws.cell(r, 12).value = 1234.5
    p = tmp_path / "对不上.xlsx"
    wb.save(p)
    lines = [ln for s in read_customer(p).sheets for ln in s.lines]
    assert all(ln.unit_price is None for ln in lines)
