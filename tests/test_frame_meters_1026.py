# -*- coding: utf-8 -*-
"""副框 / 附框 / 粘附框按米收、原件没写多少米：米数由程序按周长算（2026-10-26 用户：「现在算副框的规则还不完善，
虽然有了副框的明细，但是依旧算不出来有多少米」）。

起因：10-27 转出的「山东友玻 · 大辛山水」合同附加计费只有一行「副框 | 45元/米」，米数、金额、合计全空着——
程序算附加计费只会数量 × 单价，副框的米数从没人算。用户拍板：看不出哪几片带副框时**按全部玻璃算**。

算法照哈尔滨华腾那一单（订单 549）员工的合同对过：编号写「粘附框；BL-xx」的 8 种片 Σ 2×(高+宽)×片数 = 330.936 米，
员工写 330.928 米；另外两种没标的产品员工没算。

**2026-10-27 起粘哪几条边要原文写明才算**（比对组组8：图纸上副框只粘一条宽边，按周长算多出 9 倍；用户拍板「写明了才算，
没写问人」，`tests/test_compare_group8.py`）。这里按周长算的几条都给了 `edges="perimeter"`（= 原文写了「四周」）。
"""
from __future__ import annotations

import pytest

from bll.formats import ai_form, price_fill
from bll.formats.ai_form import FormResult
from tests.every_row import every_row

#: 哈尔滨华腾那一单员工合同的逐片（编号 / 高 / 宽 / 片数）
HARBIN = [("粘附框；BL-02", 2388, 2246, 8), ("粘附框；BL-01", 5902, 2246, 8), ("粘附框；BL-05", 2388, 2602, 2),
          ("粘附框;BL-04", 2388, 1923, 2), ("粘附框;BL-03", 5902, 1923, 2), ("粘附框;BL-06", 1094, 2602, 2),
          ("粘附框;BL-08", 2388, 1247, 2), ("粘附框;BL-07", 5902, 1247, 2), ("", 5564, 1634, 2), ("", 2894, 704, 4)]


def _items(rows):
    return [{"glass_no": n, "height_mm": h, "width_mm": w, "qty": q} for n, h, w, q in rows]


def _frame_row(**kw):
    return {"name": "副框", "qty": None, "unit": "米", "unit_price": 45, "amount": None, **kw}


def test_frame_meters_is_the_perimeter_sum() -> None:
    assert price_fill.frame_meters(_items([("a", 1000, 500, 2)])) == (6.0, 0)
    assert price_fill.frame_meters(_items([("a", 1000, None, 2), ("b", 1000, 500, 1)])) == (None, 1)
    assert price_fill.frame_meters([]) == (None, 0)


def test_only_the_marked_pieces_count_when_some_are_marked() -> None:
    items = _items(HARBIN)
    extras = [_frame_row(name="粘附框", unit="延米", unit_price=30)]
    out = FormResult()
    ai_form._ensure_frame_extras(out, items, extras, "", edges="perimeter")      # noqa: SLF001
    assert extras[0]["qty"] == 330.936, "员工那份写 330.928 米"
    assert any("标了副框的 8 种玻璃" in f for f in out.flags)
    price_fill.fill_items(items, extras)
    assert extras[0]["amount"] == 9928.08


def test_all_pieces_count_when_none_is_marked() -> None:
    items = _items([("N-BL-06", 5719, 1784, 1), ("B-BL-20", 5719, 1897, 7)])
    extras = [_frame_row()]
    out = FormResult()
    ai_form._ensure_frame_extras(out, items, extras, "", edges="perimeter")      # noqa: SLF001
    assert extras[0]["qty"] == round((2 * (5719 + 1784) * 1 + 2 * (5719 + 1897) * 7) / 1000, 3)
    assert any("全部 2 种玻璃" in f for f in out.flags), "用户拍板：没标就按全部玻璃算"


def test_a_frame_price_in_the_source_adds_the_row_the_model_missed() -> None:
    items = _items([("a", 1000, 500, 2)])
    extras: list = []
    ai_form._ensure_frame_extras(FormResult(), items, extras, "单价490元/㎡，副框45元/米，含税含运",   # noqa: SLF001
                                 edges="perimeter")
    assert extras == [{"name": "副框", "qty": 6.0, "unit": "米", "unit_price": 45.0, "amount": None}]
    extras = []
    out = FormResult()
    ai_form._ensure_frame_extras(out, items, extras, "单价490元/㎡，副框45元/米")     # noqa: SLF001
    assert extras[0]["qty"] is None and out.frame_ask is not None, "没写粘哪几条边：补这一行、米数问人"
    extras = []
    ai_form._ensure_frame_extras(FormResult(), items, extras, "单价490元/㎡")                          # noqa: SLF001
    assert extras == [], "原文没按米报副框的价：不补"


@every_row("row", [
    _frame_row(qty=156.55),                    # 原文写了多少米：照原文
    _frame_row(amount=2348.25),                # 原文写了金额：不重算
    _frame_row(unit="个"),                     # 按个收的不算周长
])
def test_what_the_source_already_says_is_left_alone(row) -> None:
    before = dict(row)
    ai_form._ensure_frame_extras(FormResult(), _items([("a", 1000, 500, 2)]), [row], "")   # noqa: SLF001
    assert row == before


def test_a_piece_without_size_leaves_the_meters_empty_and_says_so() -> None:
    extras = [_frame_row()]
    out = FormResult()
    ai_form._ensure_frame_extras(out, _items([("a", 1000, None, 2), ("b", 1000, 500, 1)]), extras, "",   # noqa: SLF001
                                 edges="perimeter")
    assert extras[0]["qty"] is None
    assert any("米数没算" in f and "1 种缺高、宽或片数" in f for f in out.flags)


def test_build_fills_meters_amount_and_total() -> None:
    obj = {"customer": "某某玻璃", "requirements": "",
           "items": [{"product_config": "6mm钢化", "glass_no": "BL-1", "height_mm": 1000, "width_mm": 500,
                      "qty": 2, "unit_price": 100}],
           "extras": [{"name": "副框", "unit": "米", "unit_price": 45}]}
    out = FormResult()
    ai_form._build(out, obj, "contract", [], needs_pickup=False, frame_edges="perimeter")   # noqa: SLF001
    extra = out.data["contract_extras"][0]
    assert extra["qty"] == 6.0 and extra["amount"] == 270.0
    assert out.data["total_amount"] == 370.0, "玻璃 100 + 副框 270"


def test_the_frame_column_of_an_excel_list_marks_the_pieces() -> None:
    from pathlib import Path

    from bll.formats.sheet_facts import _frame_marked, _row_of

    assert _frame_marked("FKJG-101") and not _frame_marked("-") and not _frame_marked("")
    src = Path(__file__).resolve().parents[1] / "samples" / "26.8.13山东冠鲁歇甲城料单带单价.xls"
    if not src.is_file():
        pytest.skip("真实样例不在（samples 不进 git）")
    from tests.probes_column_map import read as read_customer      # 客户料单经 column_map（2026-12-15）

    rows = [_row_of(line) for s in read_customer(src).sheets for line in s.lines]
    marked = [r for r in rows if r["_frame"]]
    assert marked and len(marked) < len(rows), "「副框加工图编号」写「-」的那几片不算"
