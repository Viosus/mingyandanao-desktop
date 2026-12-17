"""用一句话加工 Word（2026-12-16，`bll/docedit/word_ops.py`）：另存一份、原件不动、编号照加工之前那份、
跨 run 的字也换得上、一步不成整份不出。"""

from __future__ import annotations

import hashlib
from pathlib import Path

from docx import Document
from docx.shared import Pt

from bll.docedit import word_ops


def _doc(tmp_path: Path) -> Path:
    d = Document()
    d.add_paragraph("加工承揽合同", style="Heading 1")
    p = d.add_paragraph()
    a = p.add_run("甲方：冠鲁")
    a.bold = True
    p.add_run("玻璃有限公司")
    d.add_paragraph("交货日期：2026-12-20")
    t = d.add_table(rows=3, cols=3)
    for i, row in enumerate([["编号", "配置", "数量"], ["BL-1", "6+12A+6", "2"], ["BL-2", "8钢化", "3"]]):
        for j, v in enumerate(row):
            t.cell(i, j).text = v
    d.add_paragraph("乙方签字：")
    d.sections[0].header.paragraphs[0].text = "冠鲁玻璃有限公司 内部"
    path = tmp_path / "合同.docx"
    d.save(path)
    return path


def _run(src, ops, tmp_path):
    out = tmp_path / "out" / "加工.docx"
    return word_ops.process(src, ops, out), out


def test_structure_lists_paragraphs_and_tables_in_order(tmp_path):
    got, why = word_ops.read_structure(_doc(tmp_path))
    assert got is not None, why
    items = got["段落与表格"]
    assert items[0] == {"段": 1, "字": "加工承揽合同", "样式": "Heading 1"}
    assert items[1]["字"] == "甲方：冠鲁玻璃有限公司"
    assert items[3]["表"] == 1 and items[3]["格子"][1] == ["BL-1", "6+12A+6", "2"]
    assert items[4]["段"] == 4
    assert got["一共"] == "4 段、1 张表"
    assert got["页眉页脚"][0]["字"] == "冠鲁玻璃有限公司 内部"


def test_replace_across_runs_keeps_the_first_runs_format_and_reaches_tables_and_headers(tmp_path):
    src = _doc(tmp_path)
    before = hashlib.sha256(src.read_bytes()).hexdigest()
    got, out = _run(src, [{"op": "replace", "find": "冠鲁玻璃", "replace": "青岛沐鑫玻璃"},
                          {"op": "replace", "find": "6+12A+6", "replace": "6+12A+6超白"}], tmp_path)
    assert got.ok, got.said
    assert hashlib.sha256(src.read_bytes()).hexdigest() == before
    d = Document(out)
    p = d.paragraphs[1]
    assert p.text == "甲方：青岛沐鑫玻璃有限公司"
    assert p.runs[0].bold and p.runs[0].text == "甲方：青岛沐鑫玻璃"
    assert d.tables[0].cell(1, 1).text == "6+12A+6超白"
    assert d.sections[0].header.paragraphs[0].text.startswith("青岛沐鑫玻璃")
    assert "2 处「冠鲁玻璃」" in got.said


def test_numbers_refer_to_the_file_before_this_call(tmp_path):
    """先在第 1 段后面插两段、再改第 3 段：改的是原来那第 3 段（交货日期），不是新插进来的。"""
    got, out = _run(_doc(tmp_path), [
        {"op": "insert_paragraph", "after": 1, "text": ["合同编号：JX261216001", "签订地点：青岛"]},
        {"op": "set_paragraph", "index": 3, "text": "交货日期：2027-01-05"},
        {"op": "delete_paragraphs", "indexes": "2"},
    ], tmp_path)
    assert got.ok, got.said
    texts = [p.text for p in Document(out).paragraphs]
    assert texts == ["加工承揽合同", "合同编号：JX261216001", "签订地点：青岛", "交货日期：2027-01-05", "乙方签字："]


def test_a_deleted_paragraph_cannot_be_touched_again(tmp_path):
    got, out = _run(_doc(tmp_path), [{"op": "delete_paragraphs", "indexes": [3]},
                                     {"op": "set_paragraph", "index": 3, "text": "x"}], tmp_path)
    assert not got.ok and got.said.startswith("第 2 步（改一段）") and "已经删了" in got.said
    assert not out.exists()


def test_table_cells_rows_and_format(tmp_path):
    got, out = _run(_doc(tmp_path), [
        {"op": "set_cell", "table": 1, "row": 3, "col": 3, "text": "5"},
        {"op": "add_row", "table": 1, "after": 3, "values": [["BL-3", "10钢化", "1"], ["BL-4", "12钢化", "4"]]},
        {"op": "delete_rows", "table": 1, "rows": "2"},
        {"op": "format", "indexes": "1-2", "bold": True, "font_size": 14, "align": "center", "font_name": "宋体"},
    ], tmp_path)
    assert got.ok, got.said
    d = Document(out)
    rows = [[c.text for c in r.cells] for r in d.tables[0].rows]
    assert rows == [["编号", "配置", "数量"], ["BL-2", "8钢化", "5"], ["BL-3", "10钢化", "1"], ["BL-4", "12钢化", "4"]]
    p = d.paragraphs[1]
    assert all(r.font.bold and r.font.size == Pt(14) for r in p.runs)
    assert p.alignment is not None


def test_a_table_cannot_lose_every_row(tmp_path):
    got, _out = _run(_doc(tmp_path), [{"op": "delete_rows", "table": 1, "rows": "1-3"}], tmp_path)
    assert not got.ok and "全删了" in got.said


def test_out_of_range_numbers_are_named(tmp_path):
    got, _out = _run(_doc(tmp_path), [{"op": "set_paragraph", "index": 9, "text": "x"}], tmp_path)
    assert not got.ok and "没有第 9 段" in got.said and "一共 4 段" in got.said


def test_a_sheet_is_not_a_word_file(tmp_path):
    from openpyxl import Workbook

    p = tmp_path / "表.xlsx"
    Workbook().save(p)
    got, _out = _run(p, [{"op": "replace", "find": "a", "replace": "b"}], tmp_path)
    assert not got.ok and "表格" in got.said
