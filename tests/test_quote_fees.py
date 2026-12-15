"""报价补算（2026-12-02，照锦绣前程 2025 试行《产品报价说明》）：成本模型的漏项与逐片加工费。

用户 2026-12-02 拍板：价格版本保持 2025 试行；PVB 按 0.38mm 一层；补中空附加与半弯钢、冷加工与加工中心、其他费用；
原片只做长度上浮；暖边各种宽度照 12A 那个价；三玻两腔照旧两道各算、明细里写明。
用的全是编的格子（真价表 config/cost_model.yaml 不进 git）。
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from bll.quote_core import cost, fees, layers
from bll.quote_core.build import build_ledger
from bll.quote_core.model import QuoteItem, QuoteParams, Tables
from tests import quote_mat
from tests.every_row import every_row

PARAMS = {
    "enabled": True, "density_t_per_m3": 2.5, "breakage_rate": 0.97,
    "yield_rate_default": 0.85, "yield_rate_min": 0.80, "yield_rate_max": 0.90,
    "coating_markup_divisor": 0.7, "max_width_mm": 3300, "max_length_mm": 13000,
    "profit": [{"thickness_min": 4, "thickness_max": 19, "length_max_mm": 13000, "factor": 0.70}],
}

BASE = [
    {"charge": "raw_glass", "glass": "超白", "thickness_mm": 8, "amount": 1700},
    {"charge": "raw_glass", "glass": "超白", "thickness_mm": 12, "amount": 1700},
    {"charge": "raw_glass", "glass": "白玻", "thickness_mm": 10, "amount": 1300},
    {"charge": "pvb", "length_max_m": 8, "amount": 20},
    {"charge": "pvb", "length_min_m": 8, "amount": 25},
    {"charge": "insulate", "spacer_mm": 12, "length_max_m": 6, "amount": 40},
    {"charge": "insulate", "spacer_mm": 16, "length_max_m": 6, "amount": 47},
    {"charge": "bend", "direction": "正弯", "glass": "超白", "length_max_m": 6, "amount": 8},
    {"charge": "coating", "coat": "双银", "thickness_min": 8, "thickness_max": 12, "length_max_mm": 3660, "amount": 30},
]
EXTRA = [
    {"charge": "insulate_gas", "gas": "Ar", "amount": 10},
    {"charge": "insulate_warm", "origin": "国产", "amount": 5},
    {"charge": "insulate_warm", "origin": "进口", "amount": 20},
    {"charge": "insulate_bent", "length_max_m": 6, "amount": 20},
    {"charge": "insulate_bent", "length_min_m": 6, "length_max_m": 9, "amount": 30},
    {"charge": "sealant_import", "amount": 50},
    {"charge": "vacuum", "amount": 50},
    {"charge": "raw_float", "length_max_m": 4, "amount": 0},
    {"charge": "raw_float", "thickness_min": 4, "length_min_m": 4, "length_max_m": 5, "amount": 5},
    {"charge": "raw_float", "thickness_min": 5, "length_min_m": 5, "length_max_m": 6, "amount": 10},
    {"charge": "coating_far", "supplier": "河南安彩", "coat": "双银", "thickness_mm": 8, "length_min_mm": 7000,
     "length_max_mm": 8000, "amount": 80},
    {"charge": "supplied_temper", "glass": "超白", "thickness_mm": 15, "amount": 40},
    {"charge": "supplied_laminate", "amount": 25},
    {"charge": "hole", "where": "单片", "dia_max_mm": 20, "amount": 5},
    {"charge": "hole", "where": "单片", "dia_min_mm": 20, "dia_max_mm": 49.999, "amount": 10},
    {"charge": "hole", "where": "单片", "dia_min_mm": 49.999, "dia_max_mm": 100, "amount": 30},
    {"charge": "hole", "where": "中空", "dia_max_mm": 20, "amount": 20},
    {"charge": "hole_polished", "where": "单片", "dia_max_mm": 20, "amount": 30},
    {"charge": "clamp", "kind": "常规", "amount": 10},
    {"charge": "clamp", "kind": "双孔", "amount": 20},
    {"charge": "clamp", "kind": "合页", "amount": 20},
    {"charge": "corner", "polished": 0, "r_max_mm": 10, "amount": 20},
    {"charge": "corner", "polished": 1, "r_min_mm": 10, "r_max_mm": 49.999, "amount": 40},
    {"charge": "bevel_edge", "length_max_m": 6, "amount": 50},
    {"charge": "angle_edge", "length_max_m": 6, "amount": 100},
    {"charge": "fly_black", "removed": 1, "amount": 2},
    {"charge": "fly_black", "removed": 0, "amount": 1},
    {"charge": "frame", "length_max_m": 6, "amount": 30},
    {"charge": "frame", "length_min_m": 6, "length_max_m": 9, "amount": 50},
    {"charge": "film", "sides": 1, "length_max_m": 6, "amount": 10},
    {"charge": "film", "sides": 2, "length_max_m": 6, "amount": 20},
    {"charge": "shape_allowance", "shape": "圆形", "long_add_mm": 60, "short_add_mm": 60, "amount": 60},
    {"charge": "shape_allowance", "shape": "三角形", "long_add_mm": 50, "short_add_mm": 50, "amount": 50},
    {"charge": "shape_allowance", "shape": "平行四边形", "long_add_mm": 50, "short_add_mm": 0, "amount": 50},
    {"charge": "bend_arc", "amount": 500},
]


def _cells(*groups) -> list[dict]:
    """老写法的格子编号后换成流动价格表的行（2026-12-04：原片 / PVB / 暖边 / 进口结构胶取自流动价格表）。"""
    out = []
    for g in groups:
        for c in g:
            cell = dict(c)
            cell["rule_id"] = len(out) + 1
            out.append(cell)
    return quote_mat.convert(out)


PARAMS = quote_mat.params(PARAMS)


def _ledger(items, cells=None, rules=None):
    cells = _cells(BASE, EXTRA) if cells is None else cells
    return build_ledger(items, Tables(cost_cells=cells, cost_params=PARAMS, rules=rules or []), QuoteParams())[0]


def _item(key="1", config="12超白钢化", w=1000, h=2000, qty=1, **kw) -> QuoteItem:
    return QuoteItem(key=key, config=config, width_mm=None if w is None else Decimal(w),
                     height_mm=None if h is None else Decimal(h), qty=qty, **kw)


def _f(v):
    return None if v is None else float(v)


def _unit(ledger, key="1"):
    return ledger.nodes[f"item:{key}:unit_price"]


PANE12 = 1700 * 0.03 / 0.85 / 0.97 / 0.7
PANE8 = 1700 * 0.02 / 0.85 / 0.97 / 0.7


# ---------------------------------------------------------------- 层解析

def test_layers_read_argon_warm_edge_and_the_whole_unit_words() -> None:
    L = layers.parse_layers("8超白+12Ar暖边条+8超白")
    assert L.spacers[0].gas == "Ar" and L.spacers[0].warm == "国产"
    L = layers.parse_layers("8超白+12A黑色铝条+8超白")
    assert L.spacers[0].gas == "" and L.spacers[0].warm == ""
    L = layers.parse_layers("8超白+12A+8超白+12A+8超白（进口暖边、充氩气）")
    assert [s.warm for s in L.spacers] == ["进口", "进口"] and all(s.gas == "Ar" for s in L.spacers)
    L = layers.parse_layers("6+12Ar暖边+6+12A铝条+6")          # 逐道写的不推给另一道
    assert [(s.gas, s.warm) for s in L.spacers] == [("Ar", "国产"), ("", "")]
    L = layers.parse_layers("8超白+1.52PVB+8超白（进口结构胶、抽真空）")
    assert L.sealant_import and L.vacuum and not L.supplied
    assert layers.parse_layers("带料15超白钢化").supplied


def test_half_bent_tempered_is_not_priced_as_full_tempered() -> None:
    """信义报价单第 4 行「8mm超白浮法半弯钢」原先当成全钢化弯钢静默算了价。"""
    L = layers.parse_layers("8mm超白浮法半弯钢+2.28PVB+8mm超白浮法双银LOW-E半弯钢")
    assert any("半钢化" in p for p in L.problems)
    led = _ledger([_item(config="8mm超白浮法半弯钢")])
    assert _unit(led).value is None and "半钢化" in _unit(led).missing


# ---------------------------------------------------------------- PVB 按 0.38mm 一层

@every_row("film,layers_n", [("0.76", 2), ("1.14", 3), ("1.52", 4), ("1.9", 5), ("2.28", 6), ("3.04", 8)])
def test_pvb_is_charged_per_038mm_layer(film, layers_n) -> None:
    led = _ledger([_item(config=f"8超白+{film}PVB+8超白")])
    assert _f(_unit(led).value) == pytest.approx(round(PANE8 * 2 + 20 * layers_n, 2), abs=0.02)
    assert led.nodes["item:1:unit_price:film1:layers"].value == layers_n


def test_pvb_thickness_that_is_not_a_multiple_of_038_is_not_guessed() -> None:
    led = _ledger([_item(config="8超白+1.0PVB+8超白")])
    assert _unit(led).value is None and "0.38" in _unit(led).missing


# ---------------------------------------------------------------- 中空附加

def test_insulating_add_ons_argon_warm_edge_bent_and_imported_sealant() -> None:
    led = _ledger([_item(config="12超白弯钢+12Ar暖边条+12超白弯钢（进口结构胶）", w=2000, h=3000)])
    bend = 8 * 12
    assert _f(_unit(led).value) == pytest.approx(round(2 * (PANE12 + bend) + 40 + 10 + 5 + 20 + 50, 2), abs=0.02)
    for suffix in ("gas", "spacer", "bent", "sealant"):
        assert f"item:1:unit_price:ins1:{suffix}" in led.nodes


def test_warm_edge_is_charged_on_any_spacer_width() -> None:
    led = _ledger([_item(config="12超白+16A暖边+12超白")])
    assert _f(_unit(led).value) == pytest.approx(round(2 * PANE12 + 47 + 5, 2), abs=0.02)


def test_bent_insulating_beyond_nine_metres_is_negotiable_not_guessed() -> None:
    cells = _cells(BASE, EXTRA, [{"charge": "bend", "direction": "正弯", "glass": "超白", "length_min_m": 9,
                                  "length_max_m": 13, "amount": 20},
                                 {"charge": "insulate", "spacer_mm": 12, "length_min_m": 9, "length_max_m": 13,
                                  "amount": 80},
                                 {"charge": "raw_float", "length_min_m": 9, "length_max_m": 13, "amount": 60}])
    led = _ledger([_item(config="12超白弯钢+12A+12超白弯钢", w=2000, h=9500)], cells=cells)
    assert _unit(led).value is None and "弯钢中空上浮" in _unit(led).missing


def test_add_ons_missing_from_an_old_price_table_are_said_not_blocking() -> None:
    """老价表（还没导这几类）不拦整行：照算，单价节点的说明里点名没算哪几项。"""
    led = _ledger([_item(config="12超白+12Ar暖边+12超白")], cells=_cells(BASE))
    unit = _unit(led)
    assert _f(unit.value) == pytest.approx(round(2 * PANE12 + 40, 2), abs=0.02)
    assert "充氩气" in unit.note and "暖边" in unit.note


def test_triple_glazing_still_priced_with_a_note() -> None:
    led = _ledger([_item(config="12超白+12A+12超白+12A+12超白")])
    assert _f(_unit(led).value) == pytest.approx(round(3 * PANE12 + 80, 2), abs=0.02)
    assert "三玻两腔另议" in _unit(led).note


def test_vacuum_only_on_laminated_glass() -> None:
    led = _ledger([_item(config="8超白+1.52PVB+8超白（抽真空）")])
    assert _f(_unit(led).value) == pytest.approx(round(PANE8 * 2 + 80 + 50, 2), abs=0.02)
    led = _ledger([_item(config="12超白钢化", remark="抽真空")])
    assert "item:1:unit_price:vacuum" not in led.nodes


def test_remark_words_reach_the_cost_model() -> None:
    led = _ledger([_item(config="12超白+12A+12超白", remark="充氩气，暖边")])
    assert "item:1:unit_price:ins1:gas" in led.nodes and "item:1:unit_price:ins1:spacer" in led.nodes


# ---------------------------------------------------------------- 原片长度上浮、远厂镀膜、来料加工

def test_raw_glass_floats_with_length_and_stops_where_the_table_stops() -> None:
    short = _ledger([_item(config="12超白钢化", w=1000, h=3500)])
    assert _f(_unit(short).value) == pytest.approx(round(PANE12, 2), abs=0.02)
    long_ = _ledger([_item(config="12超白钢化", w=1000, h=4500)])
    assert _f(_unit(long_).value) == pytest.approx(round(PANE12 * 1.05, 2), abs=0.02)
    assert "item:1:unit_price:pane1:rawf" in long_.nodes
    beyond = _ledger([_item(config="12超白钢化", w=1000, h=6500)])
    assert _unit(beyond).value is None and "原片上浮表" in _unit(beyond).missing
    # 没导上浮表的老价表：照旧一格一价
    old = _ledger([_item(config="12超白钢化", w=1000, h=6500)], cells=_cells(BASE))
    assert _f(_unit(old).value) == pytest.approx(round(PANE12, 2), abs=0.02)


def test_raw_glass_beyond_ten_metres_adds_per_ton_on_top_of_the_ten_metre_float() -> None:
    """10 米以上：《报价.xlsx》「河北南玻在 10 米的基础上每增加 1 米上浮 300 元」——原片 × (1 + 60%) + 300n 元/吨。"""
    cells = _cells(BASE, [
        {"charge": "raw_float", "length_max_m": 4, "amount": 0},
        {"charge": "raw_float", "thickness_min": 10, "length_min_m": 9, "length_max_m": 10, "amount": 60},
        {"charge": "raw_float", "thickness_min": 10, "length_min_m": 10, "length_max_m": 11, "amount": 60, "add_ton": 300},
        {"charge": "raw_float", "thickness_min": 10, "length_min_m": 11, "length_max_m": 12, "amount": 60, "add_ton": 600},
    ])
    ten = _ledger([_item(config="12超白钢化", w=1000, h=9800)], cells=cells)
    assert _f(ten.nodes["item:1:unit_price:pane1:rawf"].value) == pytest.approx(1700 * 1.6)
    eleven = _ledger([_item(config="12超白钢化", w=1000, h=10500)], cells=cells)
    node = eleven.nodes["item:1:unit_price:pane1:rawf"]
    assert _f(node.value) == pytest.approx(1700 * 1.6 + 300)
    assert "加价" in node.formula
    twelve = _ledger([_item(config="12超白钢化", w=1000, h=11500)], cells=cells)
    assert _f(twelve.nodes["item:1:unit_price:pane1:rawf"].value) == pytest.approx(1700 * 1.6 + 600)
    # 表上没有的长度（12 米以上）、没有那一档的厚度（8mm 超 9 米）照旧算不出
    assert _unit(_ledger([_item(config="12超白钢化", w=1000, h=12500)], cells=cells)).value is None
    assert _unit(_ledger([_item(config="8超白钢化", w=1000, h=9500)], cells=cells)).value is None


def test_coating_falls_back_to_the_far_line_when_the_near_one_has_no_band() -> None:
    cells = _cells(BASE, EXTRA, [{"charge": "raw_float", "length_min_m": 6, "length_max_m": 8, "amount": 20}])
    led = _ledger([_item(config="8超白（双银Low-E）", w=1500, h=7500)], cells=cells)
    assert _f(_unit(led).value) == pytest.approx(round(PANE8 * 1.2 + 80 / 0.7, 2), abs=0.02)
    assert "河南安彩" in led.nodes[[k for k in led.nodes if k.startswith("cell:") and "安彩" in led.nodes[k].name][0]].name


def test_supplied_glass_is_charged_processing_only() -> None:
    led = _ledger([_item(config="带料15超白钢化")])
    assert _f(_unit(led).value) == pytest.approx(40, abs=0.001)
    led = _ledger([_item(config="带料12超白钢化")])
    assert _unit(led).value is None and "带料钢化" in _unit(led).missing
    led = _ledger([_item(config="带料8超白+1.52PVB+8超白")])                 # 只夹胶：每 0.38 层 25
    assert _f(_unit(led).value) == pytest.approx(100, abs=0.001)


# ---------------------------------------------------------------- 逐片加工费

def test_holes_by_diameter_single_and_insulating() -> None:
    led = _ledger([_item(qty=3, holes=2, hole_dias=[Decimal(18), Decimal(30)])])
    assert led.nodes["item:1:fee:hole"].value == (5 + 10) * 3
    led = _ledger([_item(config="12超白+12A+12超白", qty=2, holes=3, hole_dias=[Decimal(12)])])
    assert led.nodes["item:1:fee:hole"].value == 20 * 3 * 2
    led = _ledger([_item(qty=1, holes=1, hole_dias=[Decimal(15)], hole_polished=True)])
    assert led.nodes["item:1:fee:hole"].value == 30


def test_holes_without_diameter_or_oversize_are_not_guessed() -> None:
    led = _ledger([_item(holes=2)])
    assert led.nodes["item:1:fee:hole"].value is None and "孔径" in led.nodes["item:1:fee:hole"].missing
    assert led.nodes["item:1"].value is None and led.total is None
    led = _ledger([_item(holes=1, hole_dias=[Decimal(120)])])
    assert "另议" in led.nodes["item:1:fee:hole"].missing
    led = _ledger([_item(holes=3, hole_dias=[Decimal(12), Decimal(30)])])
    assert "分不清" in led.nodes["item:1:fee:hole"].missing


def test_clamps_by_kind_default_is_plain() -> None:
    led = _ledger([_item(qty=2, clamps=2)])
    node = led.nodes["item:1:fee:clamp"]
    assert node.value == 10 * 2 * 2 and "常规" in node.note
    led = _ledger([_item(qty=1, clamps=2, clamp_kind="合页")])
    assert led.nodes["item:1:fee:clamp"].value == 40


def test_corners_edges_fly_frame_and_film() -> None:
    led = _ledger([_item(qty=2, corners=4, corner_r=Decimal(30), corner_polished=True,
                         edge_kind="八字边", edge_m=Decimal("0.6"),
                         fly_cm=Decimal(3), fly_m=Decimal("4.5"), fly_removed="除膜",
                         frame_m=Decimal("6"), film_sides=2)])
    n = led.nodes
    assert n["item:1:fee:corner"].value == 4 * 40 * 2
    assert n["item:1:fee:edge"].value == 1 * 50 * 2                 # 不足 1 延米按 1 延米
    assert n["item:1:fee:fly"].value == 3 * Decimal("4.5") * 2 * 2
    assert n["item:1:fee:frame"].value == 6 * 30 * 2
    assert n["item:1:fee:film"].value == pytest.approx(float(Decimal("4") * 20), abs=0.001)   # 计费面积 2 ㎡ × 2 片


def test_a_process_said_without_its_numbers_blocks_that_line() -> None:
    for kw, word in ((dict(processes=["八字边"]), "延米"), (dict(processes=["飞边涂黑"]), "除膜"),
                     (dict(processes=["覆膜"]), "单面"), (dict(processes=["粘副框"]), "延米"),
                     (dict(processes=["倒圆角"], corners=4), "半径")):
        led = _ledger([_item(**kw)])
        missing = [nd.missing for k, nd in led.nodes.items() if k.startswith("item:1:fee:") and nd.value is None]
        assert any(word in m for m in missing), (kw, missing)
        assert led.total is None


def test_fees_charged_even_when_the_glass_price_comes_from_a_book() -> None:
    items = [{"id": 7, "product_config": "12超白钢化", "unit_price": 300}]
    led = build_ledger([_item(qty=1, clamps=1)], Tables(items=items, cost_cells=_cells(BASE, EXTRA),
                                                        cost_params=PARAMS), QuoteParams())[0]
    assert led.nodes["item:1:unit_price"].value == 300 and led.nodes["item:1:fee:clamp"].value == 10


def test_a_price_table_without_fees_says_so_in_the_warnings() -> None:
    led = _ledger([_item(clamps=2)], cells=_cells(BASE))
    assert "item:1:fee:clamp" not in led.nodes
    assert any("开夹" in w and "没算" in w for w in led.warnings)


def test_overlapping_old_rule_and_new_fee_are_flagged() -> None:
    rules = [{"id": 31, "name": "打孔", "kind": "per_hole", "amount": 5, "condition_json": "{}"}]
    led = _ledger([_item(holes=1, hole_dias=[Decimal(10)])], rules=rules)
    assert any("各收一遍" in w for w in led.warnings)


# ---------------------------------------------------------------- 计费尺寸加量、调弧费、只给总面积

def test_shape_allowance_enlarges_the_charged_size() -> None:
    led = _ledger([_item(w=1000, h=1000, shape="圆形")])
    assert led.nodes["item:1:piece_area"].value == Decimal("1.1236")
    led = _ledger([_item(w=800, h=1200, shape="平行四边形")])
    assert led.nodes["item:1:piece_area"].value == Decimal("1250") * Decimal("800") / 1000000
    led = _ledger([_item(w=800, h=1200, shape="梯形")])                    # 没有「异形」那一格：不加量
    assert led.nodes["item:1:piece_area"].value == Decimal("0.96")
    assert fees.shape_word("梯形") == "异形" and fees.shape_word("斜放的矩形") == ""


def test_bend_arc_fee_per_distinct_radius() -> None:
    items = [_item("1", config="12超白弯钢", bend_radius=Decimal(1500)),
             _item("2", config="12超白弯钢", bend_radius=Decimal(1500)),
             _item("3", config="12超白弯钢", bend_radius=Decimal(3000)),
             _item("4", config="12超白钢化")]
    led = _ledger(items)
    assert led.nodes["whole:bend_arc"].value == 1000 and "whole:bend_arc" in led.whole
    led = _ledger([_item("1", config="12超白弯钢")])
    assert led.nodes["whole:bend_arc"].value is None and "半径" in led.nodes["whole:bend_arc"].missing
    assert led.total is None


def test_total_area_only_rows_use_the_given_area() -> None:
    led = _ledger([_item(qty=None, total_area_m2=Decimal(55))])
    assert led.nodes["item:1:area"].value == 55
    assert _f(led.nodes["item:1"].value) == pytest.approx(round(PANE12, 2) * 55, abs=0.01)


def test_item_round_trips_with_the_new_fields() -> None:
    it = _item(holes=2, hole_dias=[Decimal(18)], clamp_kind="双孔", corners=4, corner_r=Decimal(30),
               edge_kind="八字边", edge_m=Decimal("1.2"), fly_removed="除膜", frame_m=Decimal(6), film_sides=1,
               shape="圆形", bend_radius=Decimal(1500), total_area_m2=Decimal(3), processes=["打孔"])
    assert QuoteItem.from_dict(it.to_dict()) == it


def test_has_charge_and_pvb_layers_helpers() -> None:
    assert cost.pvb_layers("1.52") == 4 and cost.pvb_layers("0.5") is None
    assert cost.has_charge([{"charge": "hole"}], "hole") and not cost.has_charge(None, "hole")
