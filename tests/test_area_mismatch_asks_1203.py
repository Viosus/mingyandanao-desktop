# -*- coding: utf-8 -*-
"""原件写的面积 / 金额和算出来的对不上就问人（2026-12-03 用户：「面积和宽高对不上就问人是必须的，应该说，
所有对不上的不确定的都要问人」）。

起因（订单组1 真跑，1.25.0 发版前的评测）：看图把原件上的 7.85 抄成了 7.65，`price_fill` 照「原件写着的面积一个不动」
乘了单价，合计印成 4054.5，员工写的是 4160.94；而原件写着 2957 × 2655 × 1 = 7.8508。

锁住的：
- 判据只在 `price_fill.area_agrees` / `amount_agrees`：只是取整、一片先取整再乘片数、按一片多少起算这类写法不一样的
  算对得上，不问；真是两个数的才问；
- 填合同 / 订单那条路（`ai_form._area_asks`）：那一行面积、金额空着，合计跟着空着；缺漏确认窗里问「〈编号〉 面积」，
  下拉里摆原件写的与算出来的两个数，**一个都不替人挑**；人挑了由 `rebuild` 整个重算，挑原件写的那个照原件乘、
  挑算出来的照没取整的面积乘；人留空就空着；
- 原件写的金额和面积 × 单价对不上同样问（金额抄错一位，合计跟着错）；
- 订货明细那条路（`any_export._table_area_asks` / `_table_area_answers`）同一个判据；报价单那条把面积那几问留着。
模型全是假的。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from bll.formats import ai_form, price_fill
from bll.formats.content import Content
from tests.every_row import every_row

# ---------------------------------------------------------------- 判据


@every_row("shown,dims", [
    (7.85, (2655, 2957, 1)),            # 原件两位小数，没取整是 7.850835
    (7.8508, (2655, 2957, 1)),
    (76, (1234, 1234, 50)),             # 一片写 1.52、再乘 50 片
    (76.15, (1234, 1234, 50)),          # 一片写 1.523
    (1.0, (300, 400, 2)),               # 一片不足 0.5、按 0.5 起算
    (7.86, (2655, 2957, 1)),            # 差在核对规则的容差里（0.01 + 1 × 0.001）
])
def test_writing_differences_are_not_a_mismatch(shown, dims) -> None:
    assert price_fill.area_agrees(shown, *dims) is True


def test_two_different_numbers_are_a_mismatch() -> None:
    assert price_fill.area_agrees(7.65, 2655, 2957, 1) is False, "订单组1：7.85 抄成 7.65"
    assert price_fill.area_agrees(0.35, 300, 400, 1) is False, "0.35 不是一位小数的起算面积"
    assert price_fill.area_agrees(None, 2655, 2957, 1) is None, "没写面积没得比"
    assert price_fill.area_agrees(7.65, None, 2957, 1) is None, "宽高数量缺一样没得比"


def test_the_factory_minimum_billing_area_is_not_a_mismatch() -> None:
    assert price_fill.area_agrees(0.5, 300, 400, 1, min_area=0.5) is True
    assert price_fill.area_agrees(0.5, 300, 400, 1) is True, "不用本厂的，也认一位小数的起算面积"


def test_amount_agrees_with_any_of_the_usual_ways_of_rounding() -> None:
    assert price_fill.amount_agrees(4160.94, 7.85, 530, 2655, 2957, 1) is True, "乘没取整的面积（员工的 Excel）"
    assert price_fill.amount_agrees(4160.5, 7.85, 530, 2655, 2957, 1) is True, "乘印出来的面积"
    assert price_fill.amount_agrees(4180.94, 7.85, 530, 2655, 2957, 1) is False, "抄错一位"
    assert price_fill.amount_agrees(None, 7.85, 530, 2655, 2957, 1) is None
    assert price_fill.amount_agrees(4160.94, 7.85, None, 2655, 2957, 1) is None


# ---------------------------------------------------------------- 填合同 / 订单那条路

_SOURCE = ("项目名称：民生和院D2\n序号 | 楼层编号 | 宽(弧长)*高 | 数量 | 结算面积\n"
           "产品名称：8low-e+8夹胶+12Ar+12钢化夹胶中空\n1 | 一层客厅南 | 2957*2655 | 1 | 7.65\n"
           "530不含税 不含运费\n")
_ROW = {"product_config": "8low-e+8夹胶+12Ar+12钢化夹胶中空", "glass_no": "一层客厅南",
        "height_mm": 2655, "width_mm": 2957, "qty": 1, "area_m2": 7.65, "unit_price": 530, "amount": None}


def _fill(monkeypatch, row: dict, text: str = _SOURCE, layout: str = "order"):
    monkeypatch.setattr(ai_form, "_ask", lambda prompt, **_kw: ({"items": [dict(row)], "texts": []}, ""))
    return ai_form.fill_doc_form(Content(path="底单.txt", kind="text", fmt="text", text=text, ok=True), layout)


def test_a_misread_area_is_left_blank_and_asked(monkeypatch) -> None:
    form = _fill(monkeypatch, _ROW)
    item = form.data["items"][0]
    assert item["area_m2"] is None and item["amount"] is None, "不替人挑：面积、金额都空着"
    assert form.data["total_amount"] is None, "合计跟着空着，不印 4054.5"
    key = ai_form.AREA_ASK + "0"
    asks = {k: (label, choices) for k, label, choices in form.extra_asks}
    assert asks[key] == ("一层客厅南 面积", ["7.65（原件写的）", "7.8508（宽×高×数量）"])
    assert "面积和宽×高×数量对不上，空着：一层客厅南（原件写 7.65，宽×高×数量是 7.8508）。" in form.flags
    assert not any(f.startswith("有行没读出") for f in form.flags), "空着是因为要问人，不是没读出"


def test_the_answer_rebuilds_area_amount_and_total(monkeypatch) -> None:
    form = _fill(monkeypatch, _ROW)
    key = ai_form.AREA_ASK + "0"
    values, data = ai_form.rebuild(form, {key: "7.8508（宽×高×数量）"})
    assert data["items"][0]["amount"] == 4160.94, "挑算出来的：乘没取整的面积（同员工那份）"
    assert data["total_amount"] == 4160.94
    _values, data = ai_form.rebuild(form, {key: "7.65（原件写的）"})
    assert (data["items"][0]["area_m2"], data["items"][0]["amount"]) == (7.65, 4054.5), "挑原件写的照原件乘"
    assert ai_form.rebuild(form, {key: ""}) is None, "人留空：照原来那一份（空着）出"


def test_a_misread_amount_is_asked_too(monkeypatch) -> None:
    row = dict(_ROW, area_m2=7.85, amount=4180.94)
    form = _fill(monkeypatch, row, text=_SOURCE.replace("7.65", "7.85 | 4180.94"))
    item = form.data["items"][0]
    assert item["area_m2"] == 7.85 and item["amount"] is None
    asks = {k: (label, choices) for k, label, choices in form.extra_asks}
    assert asks[ai_form.AMOUNT_ASK + "0"] == ("一层客厅南 金额", ["4180.94（原件写的）", "4160.94（面积×单价）"])
    _values, data = ai_form.rebuild(form, {ai_form.AMOUNT_ASK + "0": "4,160.94"})
    assert data["items"][0]["amount"] == 4160.94 and data["total_amount"] == 4160.94, "人写的带千分位逗号照读"


def test_rows_that_agree_are_not_asked(monkeypatch) -> None:
    form = _fill(monkeypatch, dict(_ROW, area_m2=7.85), text=_SOURCE.replace("7.65", "7.85"))
    assert not [k for k, _l, _c in form.extra_asks if k.startswith((ai_form.AREA_ASK, ai_form.AMOUNT_ASK))]
    assert form.data["items"][0]["amount"] == 4160.94


def test_the_dialog_gets_both_numbers_and_the_render_uses_the_answer(tmp_path: Path, monkeypatch) -> None:
    from openpyxl import load_workbook

    from bll.formats.any_export import plan_doc_with_layout, render_plan

    src = tmp_path / "底单.txt"
    src.write_text(_SOURCE, encoding="utf-8")
    monkeypatch.setattr(ai_form, "_ask", lambda prompt, **_kw: ({"items": [dict(_ROW)], "texts": []}, ""))
    plan = plan_doc_with_layout([str(src)], layout_key="order", bubbles=False)
    key = ai_form.AREA_ASK + "0"
    assert key in [k for k, _label, _v in plan.asks]
    assert plan.choices[key] == ["7.65（原件写的）", "7.8508（宽×高×数量）"]
    out, _said = render_plan(plan, out_path=tmp_path / "订单.xlsx", filled={key: "7.8508（宽×高×数量）"})
    body = [c.value for r in load_workbook(out).active.iter_rows() for c in r if c.value is not None]
    assert 4160.94 in body and 4054.5 not in body


# ---------------------------------------------------------------- 订货明细那条路

def test_the_detail_table_asks_and_writes_back(monkeypatch) -> None:
    from bll.formats import any_export
    from bll.formats.ai_convert import AiTable
    from bll.formats.excel_layouts import load_layout

    layout = load_layout("detail")
    roles = list(layout.roles)
    row = [{"glass_no": "一层客厅南", "height": "2655", "width": "2957", "qty": "1", "area": "7.65",
            "unit_price": "530", "amount": "4054.5"}.get(r, "") for r in roles]
    table = AiTable(ok=True, headers=list(layout.columns), rows=[row])
    plan = any_export.DocPlan(kind="table", layout_key="detail", table=table)
    any_export._table_area_asks(plan, table, layout)                 # noqa: SLF001
    area_col, amount_col = roles.index("area"), roles.index("amount")
    key = f"twice:0:{area_col}"
    assert plan.choices[key] == ["7.65（原件写的）", "7.8508（宽×高×数量）"]
    assert table.rows[0][area_col] == "" and table.rows[0][amount_col] == "", "不替人挑"
    keys = {f"twice:{i}:{m['area']}": i for i, m in plan.area_rows.items()}
    any_export._table_area_answers(table, plan.area_rows, keys, {key: "7.8508（宽×高×数量）"})   # noqa: SLF001
    assert (table.rows[0][area_col], table.rows[0][amount_col]) == ("7.8508", "4160.94")
    table.rows[0][area_col] = table.rows[0][amount_col] = ""
    any_export._table_area_answers(table, plan.area_rows, keys, {key: "7.65（原件写的）"})   # noqa: SLF001
    assert table.rows[0][amount_col] == "4054.5", "挑原件写的那个，原件写的金额照留"
