"""图纸上画的横排表交模型认表认行（2026-12-18 读法第四笔 B7）：几何只摆格子，宽、高、数量在哪一列、写的是米还是毫米都由
认表那一问说（`column_map.read_grids`），程序照它取数、米乘 1000；不问模型（`column_map.without_model()`）时读不出，不退回按词认。
模型由 `tests/probes_column_map.py` 的粗词替身答（conftest 会话级换上）。"""

from __future__ import annotations

import ezdxf
import pytest

from bll.dwg import pieces
from bll.formats import column_map


def _table(heads, rows):
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    for i, t in enumerate(heads):
        msp.add_text(t, dxfattribs={"height": 40}).set_placement((i * 500, 0))
    for r, row in enumerate(rows, 1):
        for i, t in enumerate(row):
            msp.add_text(t, dxfattribs={"height": 40}).set_placement((i * 500, -110 * r))
    return doc


def _sizes(doc):
    return {p.glass_no: (p.width, p.height, p.qty) for p in pieces.read_pieces(doc).pieces}


def test_a_table_in_millimeters_and_a_table_in_meters_both_read_millimeters():
    mm = _table(["编号", "宽度", "高度(mm)", "数量"], [["TB-01", "2340", "3338", "2"]])
    meters = _table(["编号", "宽度/M", "高度/M", "数量"], [["TM-01", "2.340", "3.338", "1.000"]])
    assert _sizes(mm) == {"TB-01": (2340, 3338, 2)}
    assert _sizes(meters) == {"TM-01": (2340, 3338, 1)}


def test_the_unit_is_what_the_model_said_not_what_the_header_words_look_like(monkeypatch):
    """模型没说「米」（毫米或没写单位），表头里带不带 /M 都不换算。"""
    real = column_map.ask_model

    def no_unit(prompt):
        got = real(prompt)
        for t in got.get("tables", []):
            t["columns"].pop("size_unit", None)
        return got

    monkeypatch.setattr(column_map, "ask_model", no_unit)
    doc = _table(["编号", "宽度/M", "高度/M", "数量"], [["TN-01", "2340", "3338", "1"]])
    assert _sizes(doc) == {"TN-01": (2340, 3338, 1)}


def test_without_the_model_a_drawn_table_is_not_read_by_header_words():
    doc = _table(["编号", "宽度/米", "高度/米", "数量"], [["TW-01", "2.340", "3.338", "1"]])
    with column_map.without_model():
        assert _sizes(doc) == {}


@pytest.mark.parametrize("raw, want", [("米", "米"), ("毫米", None), ("", None), (None, None)], ids=["m", "mm", "empty", "none"])
def test_size_unit_is_kept_only_when_it_says_meters(raw, want):
    got = column_map._clean_cols({"glass_no": "编号", "width_mm": "宽", "size_unit": raw})  # noqa: SLF001
    assert got.get("size_unit") == want
