"""用一句话加工 Excel（2026-12-16，`bll/docedit/excel_ops.py`）：另存一份、原件不动、一步不成整份不出、
插删行列时公式与合并格跟着挪、数由程序算。"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from bll.docedit import calc, excel_ops


def _book(tmp_path: Path, name: str = "料单") -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "明细"
    ws.append(["编号", "配置", "宽", "高", "数量", "单价", "金额"])
    ws.append(["BL-1", "6+12A+6", 1200, 1500, 2, 100, "=E2*F2"])
    ws.append(["BL-2", "8钢化", 800, 900, 0, 120, "=E3*F3"])
    ws.append(["BL-3", "6+12A+6", 1000, "", 3, 100, "=E4*F4"])
    ws.append(["合计", "", "", "", "=SUM(E2:E4)", "", "=SUM(G2:G4)"])
    ws.merge_cells("A6:C6")
    ws["A6"] = "备注：按图加工"
    other = wb.create_sheet("汇总")
    other["A1"] = "=明细!G5"
    other["B1"] = "=SUM(明细!E2:E4)"
    p = tmp_path / f"{name}.xlsx"
    wb.save(p)
    return p


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _run(src, ops, tmp_path, **kw):
    out = tmp_path / "out" / "加工.xlsx"
    got = excel_ops.process(src, ops, out, **kw)
    return got, out


def test_the_original_is_untouched_and_a_new_file_comes_out(tmp_path):
    src = _book(tmp_path)
    before = _sha(src)
    got, out = _run(src, [{"op": "set", "cells": [{"cell": "B2", "value": "5+9A+5"}]}], tmp_path)
    assert got.ok, got.said
    assert _sha(src) == before
    assert load_workbook(out)["明细"]["B2"].value == "5+9A+5"
    assert "改了 1 格" in got.said


def test_a_file_without_a_suffix_still_opens(tmp_path):
    """云端缓存按对象键命名，没有后缀：按内容认档，不按后缀。"""
    src = _book(tmp_path)
    bare = tmp_path / "841eccaf"
    bare.write_bytes(src.read_bytes())
    got, out = _run(bare, [{"op": "set", "cells": [{"cell": "A2", "value": "BL-9"}]}], tmp_path)
    assert got.ok, got.said
    assert load_workbook(out)["明细"]["A2"].value == "BL-9"


def test_one_bad_step_means_no_file_at_all(tmp_path):
    src = _book(tmp_path)
    got, out = _run(src, [{"op": "set", "cells": [{"cell": "B2", "value": "x"}]},
                          {"op": "delete_rows", "rows": "40"}], tmp_path)
    assert not got.ok
    assert got.said.startswith("第 2 步（删行）") and "没出文件" in got.said
    assert not out.exists()


def test_an_unknown_step_is_named(tmp_path):
    got, _out = _run(_book(tmp_path), [{"op": "explode"}], tmp_path)
    assert not got.ok and "explode" in got.said


def test_insert_rows_moves_formulas_merges_and_other_sheets(tmp_path):
    got, out = _run(_book(tmp_path), [{"op": "insert_rows", "at": 3, "count": 2,
                                        "values": [["BL-1A", "5+9A+5"]]}], tmp_path)
    assert got.ok, got.said
    wb = load_workbook(out)
    ws = wb["明细"]
    assert ws["A3"].value == "BL-1A" and ws["A5"].value == "BL-2"
    assert ws["G5"].value == "=E5*F5"
    assert ws["E7"].value == "=SUM(E2:E6)"                      # 合计行下移、范围撑开
    assert "A8:C8" in {r.coord for r in ws.merged_cells.ranges}
    assert wb["汇总"]["A1"].value == "=明细!G7"
    assert wb["汇总"]["B1"].value == "=SUM(明细!E2:E6)"


def test_delete_rows_shrinks_ranges_and_breaks_direct_references(tmp_path):
    got, out = _run(_book(tmp_path), [{"op": "delete_rows", "rows": "3"}], tmp_path)
    assert got.ok, got.said
    wb = load_workbook(out)
    ws = wb["明细"]
    assert ws["A3"].value == "BL-3" and ws["G3"].value == "=E3*F3"
    assert ws["E4"].value == "=SUM(E2:E3)"
    assert "A5:C5" in {r.coord for r in ws.merged_cells.ranges}
    assert "删了 1 行" in got.said


def test_delete_rows_where_uses_the_program_not_the_model(tmp_path):
    got, out = _run(_book(tmp_path), [{"op": "delete_rows_where", "column": "E", "rule": "eq", "value": "0",
                                        "rows": "2-4"}], tmp_path)
    assert got.ok, got.said
    ws = load_workbook(out)["明细"]
    assert [ws[f"A{r}"].value for r in (2, 3)] == ["BL-1", "BL-3"]
    assert "原来的第 3 行" in got.said


def test_calc_by_column_computes_and_leaves_blanks_alone(tmp_path):
    """D 列 BL-3 那一行是空的：那一格不写、说清楚，不拿 0 顶（铁律 3）。"""
    got, out = _run(_book(tmp_path), [{"op": "calc", "column": "H", "rows": "2-4", "expr": "C*D/1000000",
                                        "digits": 3}], tmp_path)
    assert got.ok, got.said
    ws = load_workbook(out)["明细"]
    assert ws["H2"].value == 1.8 and ws["H3"].value == 0.72
    assert ws["H4"].value is None
    assert "1 行算不出" in got.said and "D4 是空的" in got.said


def test_calc_reads_cached_formula_results_and_new_formulas_have_none(tmp_path):
    src = _book(tmp_path)
    got, _out = _run(src, [{"op": "calc", "column": "H", "rows": "2", "expr": "G*1.1"}], tmp_path)
    # openpyxl 存的公式没有缓存结果：如实说算不出
    assert got.ok and "算不出" in got.said


def test_calc_one_cell_and_as_formula(tmp_path):
    got, out = _run(_book(tmp_path), [{"op": "calc", "cell": "C7", "expr": "SUM(C2:C4)"},
                                      {"op": "calc", "column": "I", "rows": "2-3", "expr": "E*F", "as_formula": True}],
                    tmp_path)
    assert got.ok, got.said
    ws = load_workbook(out)["明细"]
    assert ws["C7"].value == 3000
    assert ws["I2"].value == "=E2*F2" and ws["I3"].value == "=E3*F3"


def test_sort_moves_whole_rows_and_translates_formulas(tmp_path):
    got, out = _run(_book(tmp_path), [{"op": "sort", "rows": "2-4", "by": [{"column": "C", "desc": True}]}], tmp_path)
    assert got.ok, got.said
    ws = load_workbook(out)["明细"]
    assert [ws[f"A{r}"].value for r in (2, 3, 4)] == ["BL-1", "BL-3", "BL-2"]
    assert ws["G3"].value == "=E3*F3" and ws["G4"].value == "=E4*F4"


def test_sort_refuses_across_merged_cells(tmp_path):
    got, _out = _run(_book(tmp_path), [{"op": "sort", "rows": "2-6", "by": "C"}], tmp_path)
    assert not got.ok and "合并格" in got.said


def test_replace_style_merge_and_sheets(tmp_path):
    got, out = _run(_book(tmp_path), [
        {"op": "replace", "sheet": "明细", "find": "6+12A+6", "replace": "6+12A+6（超白）"},
        {"op": "style", "range": "A1:G1", "bold": True, "fill_color": "#FFFF00", "align": "center", "border": "thin"},
        {"op": "col_width", "cols": "B", "width": 20},
        {"op": "rename_sheet", "name": "明细", "new_name": "明细表"},
        {"op": "add_sheet", "name": "备份", "copy_of": "明细表"},
        {"op": "freeze", "sheet": "明细表", "cell": "A2"},
    ], tmp_path)
    assert got.ok, got.said
    wb = load_workbook(out)
    ws = wb["明细表"]
    assert ws["B2"].value == "6+12A+6（超白）" and ws["B4"].value == "6+12A+6（超白）"
    assert ws["A1"].font.bold and ws["A1"].fill.start_color.rgb == "FFFFFF00"
    assert ws.column_dimensions["B"].width == 20 and ws.freeze_panes == "A2"
    assert wb["汇总"]["A1"].value == "=明细表!G5"
    assert "备份" in wb.sheetnames
    assert "2 格里的「6+12A+6」" in got.said


def test_writing_into_the_middle_of_a_merged_cell_is_refused(tmp_path):
    got, _out = _run(_book(tmp_path), [{"op": "set", "cells": [{"cell": "B6", "value": "x"}]}], tmp_path)
    assert not got.ok and "B6 在合并格里" in got.said


def test_old_xls_and_csv_come_out_as_xlsx(tmp_path):
    csv = tmp_path / "导出.csv"
    csv.write_text("编号,数量\nBL-1,2\nBL-2,3\n", encoding="utf-8-sig")
    got, out = _run(csv, [{"op": "calc", "cell": "B4", "expr": "SUM(B2:B3)"}], tmp_path)
    assert got.ok, got.said
    assert load_workbook(out).active["B4"].value == 5
    assert any("xlsx" in n for n in got.notes)


def test_a_word_file_is_not_a_table(tmp_path):
    from docx import Document

    p = tmp_path / "说明.docx"
    d = Document()
    d.add_paragraph("hello")
    d.save(p)
    got, _out = _run(p, [{"op": "set", "cells": [{"cell": "A1", "value": "1"}]}], tmp_path)
    assert not got.ok and "Word" in got.said


@pytest.mark.parametrize("text,row,want", [
    ("D*1.1", 2, "=D2*1.1"),
    ("ROUND(E*F, 2)", 5, "=ROUND(E5*F5,2)"),
    ("SUM(C2:C4)", 0, "=SUM(C2:C4)"),
], ids=["mul", "round", "sum"])
def test_expressions_turn_into_excel_formulas(text, row, want):
    assert calc.Expr(text, row_mode=bool(row)).formula(row) == want


def test_expression_arithmetic_is_decimal_and_rounds_half_away_from_zero():
    cells = {(2, 4): "1,300", (2, 5): 0.1, (2, 6): 0.2}
    get = lambda r, c: cells.get((r, c))                     # noqa: E731
    e = calc.Expr("ROUND(D*1.1, 0)", row_mode=True)
    assert e.eval(get, 2) == 1430
    assert calc.Expr("E+F", row_mode=True).eval(get, 2) == calc.Decimal("0.3")
    assert calc.Expr("ROUND(2.5, 0)", row_mode=False).eval(get) == 3
    assert calc.Expr("10%*D2", row_mode=False).eval(get) == 130
    with pytest.raises(calc.CalcError):
        calc.Expr("D", row_mode=False)
    with pytest.raises(calc.CalcError):
        calc.Expr("FOO(1)", row_mode=False)
    with pytest.raises(calc.CalcError):
        calc.Expr("D/0", row_mode=True).eval(get, 2)
