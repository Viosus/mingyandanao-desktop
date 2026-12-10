"""报价算法 `bll/quote_core`（2026-10-21 独立报价功能 P0）。

要锁的几件事：
- 每一个金额是一个节点，公式与代入的式子由程序生成；逐行相加对得上合计，差的分记成尾差；
- 两种舍入口径（exact 照员工 Excel、area_first 老算法）都算得对；
- 本单改动只改那一格、改过的标原值，单价低于底价记一条；
- 算不出就是算不出：值是 None、写缺什么，合计不给，绝不当 0；
- 三种看法裁剪：客户版没有公式与来源，销售版看不到成本模型的元/吨与利润系数；
- 序列化往返不丢东西，两版比较只列变了的格子。
"""

from __future__ import annotations

import json
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.quote_core import (  # noqa: E402
    Ledger,
    QuoteItem,
    QuoteParams,
    Tables,
    build_ledger,
    diff_ledgers,
    view_of,
)
from bll.quote_core.views import can_edit, clamp_view, visible  # noqa: E402
from bll.quote_core.num import text  # noqa: E402
from tests import quote_mat  # noqa: E402


def leak_free(ledger, view: str) -> bool:
    """自查：这一种看法交出去的东西里，有没有看不见的成本节点的值（2026-11-15 从 quote_core.views 挪来，只有这里在用）。"""
    shown = repr(view_of(ledger, view))
    for node in ledger.nodes.values():
        if visible(node, view) or node.value is None:
            continue
        if node.kind == "param" and node.source is not None and node.source.kind in ("cost_cell", "coefficient"):
            token = text(node.value)
            if len(token) >= 3 and token in shown:
                return False
    return True


def _items(**gl2):
    second = dict(key="2", glass_no="GL-02", config="8白玻钢化", width_mm=Decimal(900), height_mm=Decimal(2100), qty=10)
    second.update(gl2)
    return [
        QuoteItem(key="1", glass_no="GL-01", config="6超白钢+12A+6LowE钢", width_mm=Decimal(1200),
                  height_mm=Decimal(1800), qty=20, holes=2),
        QuoteItem(**second),
    ]


def _tables(**over):
    t = dict(
        book={"id": 1, "name": "通用"},
        items=[{"id": 12, "product_config": "6超白钢+12A+6LowE钢", "unit_price": 285.0}],
        rules=[{"id": 31, "name": "精磨四边", "kind": "per_meter", "amount": 3, "condition_json": "{}"},
               {"id": 32, "name": "打孔", "kind": "per_hole", "amount": 5,
                "condition_json": json.dumps({"config_pattern": "LowE"})}],
        cost_cells=[{"charge": "raw_glass", "glass": "白玻", "thickness_mm": 8, "amount": 1900, "rule_id": 901}],
        cost_params={"enabled": True, "density_t_per_m3": 2.5, "breakage_rate": 0.97, "yield_rate_default": 0.85,
                     "profit": [{"thickness_min": 5, "thickness_max": 19, "length_max_mm": 6000, "factor": 0.5}]},
    )
    t.update(over)
    # 2026-12-04：原片价摆成流动价格表的一类一个品牌、利润系数表换成缺省系数（tests/quote_mat.py）
    t["cost_cells"] = quote_mat.convert(t["cost_cells"])
    t["cost_params"] = quote_mat.params(t["cost_params"])
    return Tables(**t)


def _params(**over):
    p = dict(whole_items=[{"key": "rack", "name": "铁架", "amount": 400}])
    p.update(over)
    return QuoteParams(**p)


# ---------------------------------------------------------------- 算对

def test_the_example_adds_up_to_the_cent():
    led, _ = build_ledger(_items(), _tables(), _params())
    assert led.total == Decimal("15194.20")
    gl1, gl2 = (led.nodes[k] for k in led.items)
    assert gl1.display() == Decimal("12872.00") and gl2.display() == Decimal("1922.20")
    assert led.nodes["item:1:base"].shown == "43.2000 ㎡ × 285.00 元/㎡ = 12,312.00 元"
    assert led.nodes["item:1:rule:32"].shown == "2 个 × 20 片 × 5 元/个 = 200.00 元"
    assert led.nodes["item:2:unit_price"].display() == Decimal("92.18")      # 成本模型兜底
    assert led.nodes["item:1"].formula == "基价 + 附加费"


def test_exact_policy_keeps_area_unrounded_and_books_the_cents_as_residual():
    # 3334 × 439 × 2 × 370：没取整 2.927252 ㎡ → 1083.08（员工 Excel 的算法，比对组那一单人工合同写的就是它）；
    # area_first 先把面积留两位成 2.93 再乘是 1084.10
    item = QuoteItem(key="x", glass_no="A", config="6钢", width_mm=Decimal(3334), height_mm=Decimal(439), qty=2)
    tables = Tables(book={"id": 1, "name": "通"}, items=[{"id": 1, "product_config": "6钢", "unit_price": 370}])
    exact, _ = build_ledger([item], tables, QuoteParams())
    first, _ = build_ledger([item], tables, QuoteParams(rounding="area_first"))
    assert exact.nodes["item:x"].display() == Decimal("1083.08")
    assert exact.nodes["item:x:area"].value == Decimal("2.927252")
    assert first.nodes["item:x:area"].value == Decimal("2.93")
    assert first.nodes["item:x"].display() == Decimal("1084.10")
    assert exact.policy == "exact" and first.policy == "area_first"


def test_residual_is_recorded_when_displayed_rows_do_not_add_up():
    # 两行各 x.xx5 的金额：显示各自五入，合计按没取整的加，差一分
    a = QuoteItem(key="a", config="6钢", width_mm=Decimal(1000), height_mm=Decimal(1005), qty=1)
    b = QuoteItem(key="b", config="6钢", width_mm=Decimal(1000), height_mm=Decimal(1005), qty=1)
    tables = Tables(book={"id": 1, "name": "通"}, items=[{"id": 1, "product_config": "6钢", "unit_price": 1}])
    led, _ = build_ledger([a, b], tables, QuoteParams())
    # 每行 1.005 → 显示 1.01；合计 2.01（不是 2.02）
    assert led.nodes["item:a"].display() == Decimal("1.01")
    assert led.total == Decimal("2.01")
    assert led.nodes["total"].residual == Decimal("-0.01")


def test_start_price_and_discount():
    led, _ = build_ledger(_items(), _tables(), _params(start_price=Decimal(20000), discount=Decimal(100)))
    assert led.nodes["pre_total"].display() == Decimal("15094.20")
    assert led.total == Decimal("20000.00")
    assert led.nodes["total"].formula == "max(起步价前总价, 整单起步价)"


def test_min_area_per_piece_and_area_step():
    small = QuoteItem(key="s", config="6钢", width_mm=Decimal(300), height_mm=Decimal(400), qty=3)
    tables = Tables(book={"id": 1, "name": "通"}, items=[{"id": 1, "product_config": "6钢", "unit_price": 100}])
    led, _ = build_ledger([small], tables, QuoteParams(min_area_m2=Decimal("0.5")))
    assert led.nodes["item:s:area"].display() == Decimal("1.5000")       # 0.12 不足 0.5，按 0.5 × 3
    stepped, _ = build_ledger([QuoteItem(key="t", config="6钢", width_mm=Decimal(1000), height_mm=Decimal(1100),
                                         qty=1)], tables, QuoteParams(area_step_m2=Decimal("0.5")))
    assert stepped.nodes["item:t:area"].display() == Decimal("1.5000")   # 1.1 按 0.5 进位


def test_notch_and_clamp_rules_count_from_the_drawing():
    item = QuoteItem(key="d", config="10钢", width_mm=Decimal(1000), height_mm=Decimal(2000), qty=4,
                     notches=1, clamps=2)
    tables = Tables(book={"id": 1, "name": "通"}, items=[{"id": 1, "product_config": "10钢", "unit_price": 100}],
                    rules=[{"id": 1, "name": "缺口", "kind": "per_notch", "amount": 15, "condition_json": "{}"},
                           {"id": 2, "name": "门夹", "kind": "per_clamp", "amount": 10, "condition_json": "{}"}])
    led, _ = build_ledger([item], tables, QuoteParams())
    assert led.nodes["item:d:rule:1"].display() == Decimal("60.00")
    assert led.nodes["item:d:rule:2"].display() == Decimal("80.00")
    assert led.total == Decimal("940.00")


# ---------------------------------------------------------------- 算不出

def test_missing_never_becomes_zero():
    led, _ = build_ledger(_items(qty=None), _tables(), _params())
    gl2 = led.nodes["item:2"]
    assert gl2.value is None and gl2.missing == "料单这一行没写数量"
    assert led.total is None and "1 行算不出" in led.nodes["total"].missing
    v = view_of(led, "customer")
    gl2_view = next(n for n in _walk(v["tree"]) if n["key"] == "item:2")
    assert gl2_view["value"] is None and gl2_view["text"] == "" and gl2_view["missing"] == "料单这一行没写数量"
    assert v["total"] is None and v["total_text"] == ""


def test_unmatched_without_cost_model_says_both_reasons():
    led, _ = build_ledger([QuoteItem(key="z", config="12厚双银Low-E中空", width_mm=Decimal(1000),
                                     height_mm=Decimal(1000), qty=1)],
                          _tables(cost_cells=None), QuoteParams())
    n = led.nodes["item:z"]
    assert n.value is None and "价目表里没有「12厚双银Low-E中空」" in n.missing


def test_no_price_book_at_all():
    led, _ = build_ledger(_items(), Tables(book=None), QuoteParams())
    assert all(led.nodes[k].missing == "还没有可用的价目表，也没导入成本模型价表" for k in led.items)
    assert led.total is None


def test_ambiguous_fingerprint_refuses():
    items = [{"id": 1, "product_config": "8超白钢化+1.9PVB+8超白钢化【飞边】", "unit_price": 600},
             {"id": 2, "product_config": "8超白钢化+1.9PVB+8超白钢化【无飞边】", "unit_price": 610}]
    led, _ = build_ledger([QuoteItem(key="f", config="8超白+1.9PVB+8超白钢化夹层", width_mm=Decimal(1000),
                                     height_mm=Decimal(1000), qty=1)],
                          Tables(book={"id": 1, "name": "通"}, items=items), QuoteParams())
    n = led.nodes["item:f"]
    assert n.value is None and "2 条都跟这个配置对得上" in n.missing


# ---------------------------------------------------------------- 本单改动

def test_override_marks_original_and_floor():
    led, _ = build_ledger(_items(), _tables(), _params(max_discount_percent=Decimal(5)),
                          overrides={"item:1:unit_price": "255"})
    unit = led.nodes["item:1:unit_price"]
    assert unit.value == Decimal("255") and unit.default == Decimal("285.0")
    assert unit.layer == "quote" and "overridden" in unit.flags
    assert unit.floor == Decimal("270.75") and "below_floor" in unit.flags
    assert any("低于底价 270.75" in w for w in led.warnings)


def test_override_a_cost_model_unit_price_keeps_its_layers():
    led, _ = build_ledger(_items(), _tables(), _params(), overrides={"item:2:unit_price": "100"})
    unit = led.nodes["item:2:unit_price"]
    assert unit.value == Decimal("100") and unit.default == Decimal("92.18")
    assert unit.shown.startswith("本单改为 100.00 元/㎡")
    assert "item:2:unit_price:pane1" in unit.args                  # 内部核算照样看得到算出来的那几层


def test_override_an_input_changes_status_to_manual():
    led, _ = build_ledger(_items(), _tables(), _params(), overrides={"item:1:holes": 4})
    holes = led.nodes["item:1:holes"]
    assert holes.status == "人填" and led.nodes["item:1:rule:32"].display() == Decimal("400.00")


def test_rule_amount_override_applies_to_every_row():
    led, _ = build_ledger(_items(), _tables(), _params(), overrides={"rule:31:amount": 4})
    assert led.nodes["item:1:rule:31"].display() == Decimal("480.00")
    assert led.nodes["item:2:rule:31"].display() == Decimal("240.00")


# ---------------------------------------------------------------- 看法

def _walk(tree):
    yield tree
    for c in tree.get("children") or []:
        yield from _walk(c)


def test_customer_view_has_no_formula_or_source():
    led, _ = build_ledger(_items(), _tables(), _params())
    v = view_of(led, "customer")
    for n in _walk(v["tree"]):
        assert "formula" not in n and "source" not in n and "floor" not in n
    assert "warnings" not in v


def test_sales_view_hides_the_cost_model_internals():
    led, _ = build_ledger(_items(), _tables(), _params())
    v = view_of(led, "sales", role="basic")
    text = json.dumps(v, ensure_ascii=False)
    for word in ("元/吨", "利润系数", "取材率", "1,900", "1900", "price_rules#901"):
        assert word not in text, word
    unit = next(n for n in _walk(v["tree"]) if n["key"] == "item:2:unit_price")
    assert unit["children"] == [] and unit["source"] == "成本模型" and unit["text"] == "92.18"
    assert leak_free(led, "sales") and leak_free(led, "customer")


def test_internal_view_shows_everything():
    led, _ = build_ledger(_items(), _tables(), _params())
    text = json.dumps(view_of(led, "internal"), ensure_ascii=False)
    assert "利润系数" in text and "元/吨" in text and "price_rules#901" in text


def test_roles_and_edit_rights():
    assert clamp_view("internal", "pro") == "sales" and clamp_view("internal", "admin") == "internal"
    assert clamp_view("sales", "") == "customer"
    led, _ = build_ledger(_items(), _tables(), _params())
    assert can_edit(led.nodes["item:1:unit_price"], "basic")
    assert not can_edit(led.nodes["rule:31:amount"], "pro") and can_edit(led.nodes["rule:31:amount"], "admin")


# ---------------------------------------------------------------- 存与比

def test_roundtrip_through_json():
    led, _ = build_ledger(_items(), _tables(), _params(), overrides={"item:1:unit_price": "300"})
    back = Ledger.from_dict(json.loads(json.dumps(led.to_dict(), ensure_ascii=False)))
    assert back.total == led.total and back.items == led.items and back.policy == led.policy
    assert back.nodes["item:1:unit_price"].default == Decimal("285.0")
    assert view_of(back, "sales") == view_of(led, "sales")


def test_diff_lists_only_what_changed():
    old, _ = build_ledger(_items(), _tables(), _params())
    new, _ = build_ledger(_items(), _tables(), _params(), overrides={"item:1:unit_price": "300"})
    rows = diff_ledgers(old, new)
    names = [r["name"] for r in rows]
    assert names[0] == "总报价" and "GL-01 小计" in names and "GL-01 单价" in names
    assert not any("GL-02" in n for n in names)
    unit = next(r for r in rows if r["name"] == "GL-01 单价")
    assert unit["delta_text"] == "+15.00"
