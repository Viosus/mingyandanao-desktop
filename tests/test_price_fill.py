# -*- coding: utf-8 -*-
"""原件给了价格就由程序算价（2026-10-12，程序规则；用户：「如果给到了价格信息，则自动计算价格」）。

同日拍板：面积按实际面积；原件写了合计、和逐行加出来的对不上时两个都不印、说清差多少。

锁住的：
- 算法只在 `bll/formats/price_fill.py`：面积 = 宽 × 高 × 数量 ÷ 1,000,000 留 4 位，金额 = **没取整的**面积 × 单价
  留 2 位，四舍五入是「五入」不是银行家舍入。2026-10-16 起照员工的 Excel（比对组三单 + ALA 一单都是这么算的）：
  6451 × 1782 × 2 × 700 = 16093.95；之前乘的是印出来的 22.9914（= 16093.98，照 09-18 青岛沐鑫那一份人工合同），改了；
- 只补原件没写的那几格，原件写着的面积、金额一个不动；只有单价、没有尺寸的行算不出照旧空着；附加计费按数量 × 单价；
- 填合同 / 订单那条路（`ai_form`）：算了哪几格在提示条上说出来；原件的合计和逐行加出来的对不上 → 两个都不印；
  对账单不走这里（它在表里按本厂的最低计费面积写公式）；
- 合同原件的钱加得平、合计取原件那条路：逐行算出来的加上附加计费正好等于合同合计才印，差一分就撤掉、照价档摆；
- 订货明细那条路（`ai_convert.to_table` 按版式列角色）同一份算法，放在数字回查之后（算出来的数不算「原文找不到」）。
模型全是假的。
"""

from __future__ import annotations

import pytest

from bll.formats import ai_form, price_fill
from bll.formats.content import Content
from tests.every_row import every_row


# ---------------------------------------------------------------- 算法

def test_area_and_amount_follow_the_hand_made_contract() -> None:
    assert price_fill.piece_area(6451, 1782, 2) == 22.9914
    assert price_fill.times(22.9914, 700) == 16093.98, "times 本身就是两个数相乘"
    assert price_fill.piece_area("6,451", "1782", "2") == 22.9914, "读数照 numfmt 那一份"


def test_rounding_is_half_up_like_excel() -> None:
    assert price_fill.times(1, "0.125") == 0.13, "银行家舍入会给 0.12"
    assert price_fill.times(1, 2.345) == 2.35, "浮点 2.345 直接 round 会给 2.34"
    assert price_fill.piece_area(1000, 1000, 0.00005) == 0.0001


@every_row("args", [(None, 1782, 2), (6451, "", 2), (6451, 1782, 0), (6451, -1, 2), ("宽", 1, 1)])
def test_area_needs_all_three_positive_numbers(args) -> None:
    assert price_fill.piece_area(*args) is None


def test_fill_items_only_fills_the_blanks() -> None:
    items = [
        {"height_mm": 6451, "width_mm": 1782, "qty": 2, "area_m2": None, "unit_price": 700, "amount": None},
        {"height_mm": 1000, "width_mm": 1000, "qty": 1, "area_m2": 1.2, "unit_price": 100, "amount": None},
        {"height_mm": 1000, "width_mm": 1000, "qty": 1, "area_m2": 1.0, "unit_price": 100, "amount": 99.0},
        {"height_mm": None, "width_mm": None, "qty": 3, "area_m2": None, "unit_price": 100, "amount": None},
        {"height_mm": 1000, "width_mm": 500, "qty": 2, "area_m2": None, "unit_price": None, "amount": None},
    ]
    extras = [{"name": "切边", "qty": 4, "unit_price": 30, "amount": None},
              {"name": "粘附框", "qty": 3.5, "unit_price": 12, "amount": 40.0}]
    got = price_fill.fill_items(items, extras)
    assert [it["area_m2"] for it in items] == [22.9914, 1.2, 1.0, None, 1.0]
    assert [it["amount"] for it in items] == [16093.95, 120.0, 99.0, None, None], "乘没取整的 22.991364"
    assert [ex["amount"] for ex in extras] == [120.0, 40.0], "原件写着的金额一个不动（哪怕和数量×单价对不上）"
    assert got.area_rows == [0, 4] and got.amount_rows == [0, 1] and got.extra_rows == [0]
    assert got.said() == ["2 行面积按宽 × 高 × 数量算的、2 行金额按面积 × 单价算的、"
                          "1 行附加计费的金额按数量 × 单价算的（原件没写，程序算的）"]
    assert price_fill.Priced().said() == []


def test_fill_table_goes_by_column_roles() -> None:
    roles = ["seq", "glass_no", "height", "width", "qty", "area", "unit_price", "amount", "remark"]
    rows = [["1", "C001", "6451", "1782", "2", "", "700", "", ""],
            ["2", "C002", "1000", "1000", "1", "1.2", "100", "", ""],
            ["3", "C003", "1000", "1000", "1", "", "100", "88", ""],
            ["4", "C004", "", "", "", "", "100", "", ""]]
    got = price_fill.fill_table(rows, roles)
    assert [r[5] for r in rows] == ["22.9914", "1.2", "1", ""]
    assert [r[7] for r in rows] == ["16093.95", "120", "88", ""]
    assert got.area_rows == [0, 2] and got.amount_rows == [0, 1]
    no_money = [["1", "C001", "6451", "1782", "2", "", ""]]
    assert price_fill.fill_table(no_money, ["seq", "glass_no", "height", "width", "qty", "area", "remark"]).said() == []
    assert no_money[0][5] == "", "版式里没有单价、金额两列就一格都不碰"


# ---------------------------------------------------------------- 填合同 / 订单那条路

_SOURCE = "下单资料\n产品名称：15超白钢+18Ar暖边(结)+15超白钢\nC001  6451  1782  2片  单价700元/㎡\n"


def _fill(monkeypatch, reply: dict, layout: str = "contract", text: str = _SOURCE):
    monkeypatch.setattr(ai_form, "_ask", lambda prompt, **_kw: (dict(reply), ""))
    return ai_form.fill_doc_form(Content(path="下单资料.txt", kind="text", fmt="text", text=text, ok=True), layout)


_ITEM = {"product_config": "15超白钢+18Ar暖边(结)+15超白钢", "glass_no": "C001",
         "height_mm": 6451, "width_mm": 1782, "qty": 2, "area_m2": None, "unit_price": 700, "amount": None}


def test_a_contract_gets_area_amount_and_total_when_a_price_is_given(monkeypatch) -> None:
    form = _fill(monkeypatch, {"customer": None, "items": [dict(_ITEM)], "texts": []})
    item = form.data["items"][0]
    assert (item["area_m2"], item["amount"]) == (22.9914, 16093.95)
    assert form.data["total_amount"] == 16093.95 and form.data["total_area"] == 22.9914
    assert "1 行面积按宽 × 高 × 数量算的、1 行金额按面积 × 单价算的（原件没写，程序算的）" in form.flags


def test_a_total_that_disagrees_with_the_rows_prints_neither(monkeypatch) -> None:
    form = _fill(monkeypatch, {"items": [dict(_ITEM)], "total_amount": 16000, "texts": []},
                 text=_SOURCE + "合计金额：16000 元\n")
    assert form.data["items"][0]["amount"] == 16093.95, "逐行照算"
    assert form.data["total_amount"] is None
    said = [f for f in form.flags if f.startswith("合计金额对不上")]
    assert said == ["合计金额对不上：原文写的是 16000，逐行加出来是 16093.95——两个都没采用"], form.flags
    i, j = form.flags.index(said[0]), form.flags.index(
        "1 行面积按宽 × 高 × 数量算的、1 行金额按面积 × 单价算的（原件没写，程序算的）")
    assert j < i, "先说算了哪几格，再说合计对不上"


def test_a_total_not_found_in_the_original_is_not_called_the_originals(monkeypatch) -> None:
    """模型交回的合计在原文里逐字找不到（它自己加的，或者原件只写了大写金额）：照旧两个都不采用（给错数比不给数糟），
    但不说成「原文写的是」。"""
    form = _fill(monkeypatch, {"items": [dict(_ITEM)], "total_amount": 15000, "texts": []})
    assert form.data["total_amount"] is None
    # 2026-10-15：不说「模型读出来的」（不讲 AI 怎么干的活），说「读出来的」
    assert ("合计金额对不上：读出来的是 15000（原文里没找到这个数），逐行加出来是 16093.95——两个都没采用"
            in form.flags), form.flags


def test_an_amount_written_in_the_original_is_kept(monkeypatch) -> None:
    item = dict(_ITEM, area_m2=22.99, amount=16093.0)
    form = _fill(monkeypatch, {"items": [item], "texts": []},
                 text=_SOURCE + "面积 22.99  金额 16093.0\n")
    got = form.data["items"][0]
    assert (got["area_m2"], got["amount"]) == (22.99, 16093.0)
    assert not any("程序算的" in f for f in form.flags)


def test_a_row_with_only_a_price_stays_blank(monkeypatch) -> None:
    item = dict(_ITEM, height_mm=None, width_mm=None)
    form = _fill(monkeypatch, {"items": [item], "texts": []}, text="C001 2片 单价700元/㎡\n")
    got = form.data["items"][0]
    assert got["area_m2"] is None and got["amount"] is None
    assert form.data["total_amount"] is None and not any("程序算的" in f for f in form.flags)


def test_the_statement_keeps_its_own_formula(monkeypatch) -> None:
    """对账单在表里按本厂的最低计费面积写面积与金额的公式，程序不替它补一份按实际面积的数。"""
    form = _fill(monkeypatch, {"items": [dict(_ITEM)], "texts": []}, layout="statement")
    got = form.data["items"][0]
    assert got["area_m2"] is None and got["amount"] is None
    assert not any("程序算的" in f for f in form.flags)


# ---------------------------------------------------------------- 合同原件的钱加得平那条路

def _facts(total: float):
    from bll.formats.sheet_facts import SheetFacts

    return SheetFacts(rows=[{"glass_no": "BL-1"}], configs=["A"], row_files=["料单.xlsx"],
                      tiers=[{"config": "A", "size_tier": "6米以内具体尺寸见料单", "area_m2": 2.0,
                              "unit_price": 370, "amount": 740.0}],
                      extras=[{"name": "切边共计4个", "qty": 4, "unit": "个", "unit_price": 30, "amount": 120.0}],
                      money={"total_amount": total, "deposit": 100.0, "total_area": 2.0}, contract_file="合同.xls")


def _built(total: float):
    out = ai_form.FormResult()
    facts = _facts(total)
    obj = {"items": [{"product_config": "A", "glass_no": "BL-1", "height_mm": 2000, "width_mm": 1000, "qty": 1,
                      "area_m2": 2.0, "unit_price": 370, "amount": None}],
           "extras": [dict(e) for e in facts.extras]}
    ai_form._build(out, obj, "contract", facts=facts)                     # noqa: SLF001
    return out


def test_signed_contract_rows_are_printed_only_when_they_add_up() -> None:
    ok = _built(860.0)
    assert ok.data["items"][0]["amount"] == 740.0 and "contract_items" not in ok.data
    assert ok.data["total_amount"] == 860.0
    assert "1 行金额按面积 × 单价算的（原件没写，程序算的）" in ok.flags

    off = _built(860.01)
    assert off.data["items"][0]["amount"] is None, "差一分也不印逐行金额"
    assert off.data["contract_items"] and off.data["total_amount"] == 860.01
    assert ("逐行按面积 × 单价算出来加上附加计费是 860，合同原件的合计是 860.01，差 0.01"
            "——逐行金额没印，合同那一张照原件的价档摆") in off.flags
    assert not any("程序算的" in f for f in off.flags), "撤掉的不说算过"


# ---------------------------------------------------------------- 订货明细那条路

def test_the_detail_table_gets_its_amounts(monkeypatch) -> None:
    from bll.formats import ai_convert
    from bll.formats.excel_layouts import load_layout

    layout = load_layout("detail")
    assert layout.ok and "unit_price" in layout.roles and "amount" in layout.roles
    row = []
    for role in layout.roles:
        row.append({"seq": "1", "glass_no": "C001", "height": "6451", "width": "1782", "qty": "2",
                    "unit_price": "700"}.get(role, ""))
    monkeypatch.setattr(ai_convert, "_ask_text",
                        lambda *_a, **_k: ({"headers": list(layout.columns), "rows": [row]}, ""))
    t = ai_convert.to_table(Content(path="下单资料.txt", kind="text", fmt="text", text=_SOURCE, ok=True),
                            layout=layout)
    assert t.ok
    got = dict(zip(layout.roles, t.rows[0]))
    assert (got["area"], got["amount"]) == ("22.9914", "16093.95")
    assert "1 行面积按宽 × 高 × 数量算的、1 行金额按面积 × 单价算的（原件没写，程序算的）" in t.flags
    assert not any("找不到" in f for f in t.flags), "算出来的数不拿去回查原文"
