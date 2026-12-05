"""全自动算价（bll/pricing/cost_model.py + engine 接入，2026-09-08 用户「做全自动算价」）。

锁三件事：① 配置能拆成层且不猜（写了 Low-E 没写单双银、彩釉、半钢一律算不出）；② 公式与
《产品报价说明》一致、每步留痕；③ 价表格子存在云库 price_rules 的「成本模型」价目表里、由
seed 写入、被引擎当兜底用而**不**被当成逐行加价、也不会盖住普通价目表。
数字全部从显式传入的 params / seed 来，不依赖本机 config 文件。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from collections import namedtuple  # noqa: E402

from bll.pricing import cost_model as cm  # noqa: E402
from bll.pricing import engine  # noqa: E402
from bll.quote_core.cost import build_unit_price, find_cell  # noqa: E402
from bll.quote_core.tree import Builder  # noqa: E402
from bll.store import db, order_ops  # noqa: E402
from tests import quote_mat  # noqa: E402

# 与 config/pricing.example.yaml 的 cost_model 段同值（测试自带一份，不读文件）
PARAMS = {
    "enabled": True, "density_t_per_m3": 2.5, "breakage_rate": 0.97,
    "yield_rate_default": 0.85, "yield_rate_min": 0.80, "yield_rate_max": 0.90,
    "coating_markup_divisor": 0.7, "max_width_mm": 3300, "max_length_mm": 13000,
    "profit": [
        {"thickness_min": 5, "thickness_max": 19, "length_max_mm": 6000, "factor": 0.70},
        {"thickness_min": 12, "thickness_max": 12, "length_min_mm": 6000, "length_max_mm": 10000, "factor": 0.60},
    ],
}
# 2026-12-04：利润系数表换成缺省系数、薄玻璃那道阀门关掉（老用例里 6mm 照 6mm 的价算），见 tests/quote_mat.py
PARAMS = quote_mat.params(PARAMS)

SEED = {"version": "TEST", "cells": [
    {"charge": "raw_glass", "glass": "白玻", "thickness_mm": 8, "amount": 1300, "unit": "per_ton"},
    {"charge": "raw_glass", "glass": "超白", "thickness_mm": 6, "amount": 1700, "unit": "per_ton"},
    {"charge": "raw_glass", "glass": "白玻", "thickness_mm": 6, "amount": 1250, "unit": "per_ton"},
    {"charge": "raw_glass", "glass": "白玻", "thickness_mm": 12, "amount": 1300, "unit": "per_ton"},
    {"charge": "coating", "coat": "双银", "thickness_min": 8, "thickness_max": 12, "length_max_mm": 3660, "amount": 30, "unit": "per_m2"},
    {"charge": "pvb", "length_max_m": 8, "amount": 20, "unit": "per_layer_m2"},
    {"charge": "pvb", "length_min_m": 8, "amount": 25, "unit": "per_layer_m2"},
    {"charge": "insulate", "spacer_mm": 12, "length_max_m": 6, "amount": 40, "unit": "per_m2"},
    {"charge": "insulate", "spacer_mm": 12, "length_min_m": 6, "length_max_m": 9, "amount": 50, "unit": "per_m2"},
    {"charge": "homogenize", "length_max_m": 4, "amount": 2, "unit": "per_mm_m2"},
    {"charge": "fire", "thickness_mm": 12, "length_max_m": 4, "amount": 40, "unit": "per_m2"},
    {"charge": "bend", "direction": "正弯", "glass": "白玻", "length_max_m": 6, "amount": 8, "unit": "per_mm_m2"},
    {"charge": "bend", "direction": "正弯", "glass": "镀膜", "length_max_m": 6, "amount": 10, "unit": "per_mm_m2"},
    {"charge": "raw_glass", "glass": "白玻", "thickness_mm": 19, "amount": "TODO(plant)", "unit": "per_ton"},
]}


def _cells_from_seed(seed=SEED, *, convert: bool = True) -> list[dict]:
    """把种子直接变成 find_cell 要的格子（不经库）；占位符格子跳过。"""
    out = []
    for i, c in enumerate(seed["cells"], 1):
        try:
            amt = float(c["amount"])
        except (TypeError, ValueError):
            continue
        cell = dict(c)
        cell["amount"] = amt
        cell["rule_id"] = i
        out.append(cell)
    # 2026-12-04：原片 / PVB 摆成流动价格表（价格行编号照旧）
    return quote_mat.convert(out) if convert else out


def _seeded(conn, seed=SEED):
    """种子写进库，原片 / PVB 那几类另摆成流动价格表（2026-12-04 起算价只认它）。"""
    got = engine.seed_cost_model_book(conn, seed)
    quote_mat.insert_into_db(conn, [c for c in seed["cells"] if isinstance(c.get("amount"), (int, float))])
    return got


# ---------------------------------------------------------------- 层解析

def test_parse_layers_reads_material_list_phrasing():
    L = cm.parse_layers("8超白+1.9PVB+8超白（双银Low-E）+18Ar+12超白（单银Low-E）+18Ar+12钢化夹层双中空玻璃")
    assert [(p.thickness_mm, p.glass, p.coat) for p in L.panes] == [
        (8, "超白", ""), (8, "超白", "双银"), (12, "超白", "单银"), (12, "白玻", "")]
    assert [(f.thickness_mm, f.kind) for f in L.films] == [(1.9, "PVB")]
    assert [s.mm for s in L.spacers] == [18, 18]
    assert L.problems == []


def test_parse_layers_refuses_to_guess():
    """写了 Low-E 没写单双银、彩釉、半钢、读不出厚度——都进 problems，不猜（铁律 3）。"""
    assert any("没写单银还是双银" in p for p in cm.parse_layers("12mm超白Low-E钢化").problems)
    assert any("彩釉" in p for p in cm.parse_layers("6超白 彩釉").problems)
    assert any("半钢" in p for p in cm.parse_layers("8白玻半钢").problems)
    assert cm.parse_layers("").problems
    assert any("读不出任何一片玻璃" in p for p in cm.parse_layers("普通玻璃").problems)


def test_tail_words_apply_to_every_pane():
    L = cm.parse_layers("19mm超白钢化+1.52SGP（透明）+19mm超白钢化 均质")
    assert all(p.homogenized for p in L.panes)
    assert L.films[0].kind == "SGP" and L.films[0].origin == "国产"
    assert cm.parse_layers("19超白+1.52进口SGP+19超白").films[0].origin == "进口"


# ---------------------------------------------------------------- 档位匹配

def test_find_cell_bands_are_open_low_closed_high():
    cells = _cells_from_seed(convert=False)
    assert find_cell(cells, "insulate", spacer_mm=12, length_m=6.0)["amount"] == 40     # L≤6
    assert find_cell(cells, "insulate", spacer_mm=12, length_m=6.001)["amount"] == 50   # 6<L
    assert find_cell(cells, "insulate", spacer_mm=12, length_m=9.5) is None            # 超档不猜
    assert find_cell(cells, "insulate", spacer_mm=15, length_m=2) is None              # 没这条
    assert find_cell(cells, "pvb", length_m=8.0)["amount"] == 20
    assert find_cell(cells, "pvb", length_m=8.01)["amount"] == 25
    # 厚度档 [min,max] 闭区间
    assert find_cell(cells, "coating", coat="双银", thickness_mm=12, length_mm=3000)["amount"] == 30
    assert find_cell(cells, "coating", coat="双银", thickness_mm=15, length_mm=3000) is None


# ---------------------------------------------------------------- 公式

_Step = namedtuple("_Step", "label detail source value")


def _unit_price(row, cells, params, *, yield_rate=None):
    """料单一行 → (元/㎡, 留痕, 缺项原因)：照报价那条路在 builder 里搭「单价」那一支（`quote_core.cost`）。"""
    b = Builder({"coef:yield": yield_rate} if yield_rate is not None else None)
    out = build_unit_price(b, "unit", row, cells, params)
    steps = [_Step(label, detail, source, None if v is None else float(v)) for label, detail, source, v in out.steps]
    if not out.key:
        return None, steps, out.why
    return float(b.nodes["unit"].value), steps, ""


def _row(config, w=1000, h=2000):
    return {"product_config": config, "width_mm": w, "height_mm": h, "qty": 1}


def test_single_pane_matches_price_sheet_formula():
    """8mm 白玻：1300 元/吨 × 0.02 吨/㎡ = 26 ÷ 0.85 ÷ 0.97 ÷ 0.7 = 45.05 元/㎡（PDF 第 4 页公式）。"""
    unit, steps, why = _unit_price(_row("8白玻钢化"), _cells_from_seed(), PARAMS)
    assert why == "" and unit == pytest.approx(26 / 0.85 / 0.97 / 0.7, abs=0.01)
    assert unit == 45.05
    labels = [s.label for s in steps]
    assert "第 1 片 8mm白玻 单片价" in labels and "成本模型合价" in labels
    assert any(s.source.startswith("price_rules#") for s in steps)      # 可追溯到价表格子


def test_laminated_insulated_and_extras_add_up():
    cells = _cells_from_seed()
    # 8白玻 + 1.52PVB + 8白玻：两片 45.05 + PVB 4 层 × 20 = 170.10（2026-12-02 起 PVB 按 0.38mm 一层收，原先一层 20）
    unit, _, why = _unit_price(_row("8白玻+1.52PVB+8白玻"), cells, PARAMS)
    assert why == "" and unit == pytest.approx(45.05 * 2 + 4 * 20, abs=0.02)
    # 6超白 + 12A + 6白玻：44.18 + 32.49 + 中空 40
    unit, _, why = _unit_price(_row("6超白+12A+6白玻"), cells, PARAMS)
    expect = (1700 * 0.015 + 1250 * 0.015) / 0.85 / 0.97 / 0.7 + 40
    assert why == "" and unit == pytest.approx(expect, abs=0.02)
    # 均质 元/mm/㎡ × 厚度、防火、弯钢 元/mm/㎡ × 厚度、镀膜 ÷0.7
    unit, steps, why = _unit_price(_row("12白玻钢化均质防火正弯（双银Low-E）", 1000, 3000), cells, PARAMS)
    assert why == ""
    pane = 1300 * 0.03 / 0.85 / 0.97 / 0.7
    # 有镀膜的片弯钢按「镀膜」档（PDF 第 5 页单列一栏），不是白玻档：10 元/mm/㎡ × 12mm
    assert unit == pytest.approx(pane + 2 * 12 + 40 + 10 * 12 + 30 / 0.7, abs=0.02)
    assert {s.label for s in steps} >= {"第 1 片 12mm白玻 均质", "第 1 片 12mm白玻 防火",
                                        "第 1 片 12mm白玻 正弯", "第 1 片 12mm白玻 双银镀膜"}
    # 弯钢的玻璃类型：有镀膜按「镀膜」档找，种子里没有 → 算不出
    unit, _, why = _unit_price(_row("8白玻反弯"), cells, PARAMS)
    assert unit is None and "反弯" in why and "bend" in why


def test_missing_rate_or_oversize_never_guesses():
    cells = _cells_from_seed()
    unit, _, why = _unit_price(_row("10白玻"), cells, PARAMS)
    assert unit is None and "10mm 白玻原片" in why
    # 「宽度超过 3300」看的是短边：3400×2000 短边才 2000 不超；3400×3500 短边 3400 才另议
    unit, _, why = _unit_price(_row("8白玻", 3400, 2000), cells, PARAMS)
    assert unit == 45.05 and why == ""
    unit, _, why = _unit_price(_row("8白玻", 3400, 3500), cells, PARAMS)
    assert unit is None and "超过 3300" in why
    # 2026-12-04 起利润系数不按长边分档：本厂没填缺省、报价框里也没填才算不出
    unit, _, why = _unit_price(_row("8白玻", 1000, 7000), cells, dict(PARAMS, profit_default=None))
    assert unit is None and "没填利润系数" in why
    unit, _, why = _unit_price(_row("8白玻", None, 2000), cells, PARAMS)
    assert unit is None and "没有宽高" in why
    unit, _, why = _unit_price(_row("8白玻"), [], PARAMS)
    assert unit is None and "还没导入" in why
    unit, _, why = _unit_price(_row("8白玻"), cells, dict(PARAMS, enabled=False))
    assert unit is None and "未启用" in why


def test_yield_rate_is_clamped_and_traced():
    cells = _cells_from_seed()
    lo, steps, _ = _unit_price(_row("8白玻"), cells, PARAMS, yield_rate=0.5)   # 低于 80% 按 80%
    assert lo == pytest.approx(26 / 0.80 / 0.97 / 0.7, abs=0.01)
    assert any(s.label == "取材率" and "按 0.8 计" in s.detail for s in steps)
    hi, _, _ = _unit_price(_row("8白玻"), cells, PARAMS, yield_rate=0.95)
    assert hi == pytest.approx(26 / 0.90 / 0.97 / 0.7, abs=0.01)


# ---------------------------------------------------------------- 入库与引擎接入

def test_seed_writes_cost_cells_into_price_rules_and_skips_placeholders():
    conn = db.connect(":memory:")
    book_id, said = engine.seed_cost_model_book(conn, SEED)
    assert book_id is not None and "写入 13 格" in said and "1 格金额是占位符" in said
    book = conn.execute("SELECT name, customer_id, valid_from FROM price_books WHERE id = ?",
                        (book_id,)).fetchone()
    assert book["name"] == cm.COST_BOOK_NAME and book["customer_id"] is None and book["valid_from"] == "TEST"
    rules = conn.execute("SELECT kind, amount, condition_json FROM price_rules WHERE price_book_id = ?"
                         " ORDER BY seq", (book_id,)).fetchall()
    assert len(rules) == 13
    first = json.loads(rules[0]["condition_json"])
    assert first["charge"] == "raw_glass" and first["glass"] == "白玻" and rules[0]["amount"] == 1300
    assert rules[0]["kind"] == "per_ton"
    # 读回来的格子与种子一致，且带 rule_id 可追溯
    cells = cm.load_cost_cells(conn)
    assert len(cells) == 13 and all(c.get("rule_id") for c in cells)
    # 重复导入 = 整表刷新，不翻倍
    engine.seed_cost_model_book(conn, SEED)
    assert conn.execute("SELECT COUNT(*) FROM price_rules WHERE price_book_id = ?",
                        (book_id,)).fetchone()[0] == 13
    assert conn.execute("SELECT COUNT(*) FROM price_books WHERE name = ?",
                        (cm.COST_BOOK_NAME,)).fetchone()[0] == 1
    conn.close()


def test_seed_refuses_placeholder_file():
    conn = db.connect(":memory:")
    assert engine.seed_cost_model_book(conn, {"version": "TODO(plant)", "cells": SEED["cells"]})[0] is None
    assert engine.seed_cost_model_book(conn, {"version": "x", "cells": []})[0] is None
    conn.close()


def _order_with_line(conn, config, w=1000, h=2000):
    oid, _ = order_ops.create_order(conn, customer="甲", order_no="JX260908001", order_date="2026-09-08")
    fid = conn.execute("INSERT INTO files(sha256, src_path) VALUES('s','a.xls')").lastrowid
    ml = conn.execute("INSERT INTO material_lists(order_id, file_id, has_price) VALUES(?,?,0)",
                      (oid, fid)).lastrowid
    conn.execute("INSERT INTO material_lines(material_list_id, seq, glass_no, product_config, width_mm,"
                 " height_mm, qty) VALUES(?,1,'G1',?,?,?,2)", (ml, config, w, h))
    conn.commit()
    return oid


def test_engine_falls_back_to_cost_model_only_when_price_book_misses(monkeypatch):
    monkeypatch.setattr("bll.config.load_pricing_config", lambda: {"cost_model": PARAMS})
    conn = db.connect(":memory:")
    _seeded(conn)
    oid = _order_with_line(conn, "8白玻钢化")

    # 没有普通价目表 → 全部行走成本模型
    quote = engine.quote_for_order(conn, oid)
    ln = quote.lines[0]
    assert not ln.needs_input and ln.base_unit_price == 45.05
    assert ln.charge_area_m2 == 4.0 and ln.amount == pytest.approx(45.05 * 4, abs=0.01)
    assert any("成本模型" in s.source for s in ln.trace)

    # 建一张普通价目表并写明确的价 → 明确的价优先，成本模型不插手
    bid = conn.execute("INSERT INTO price_books(name, enabled) VALUES('通用', 1)").lastrowid
    conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(?, '8白玻钢化', 99)", (bid,))
    conn.commit()
    quote = engine.quote_for_order(conn, oid)
    assert quote.lines[0].base_unit_price == 99
    # 普通表对不上的另一行才回落
    conn.execute("INSERT INTO material_lines(material_list_id, seq, glass_no, product_config, width_mm,"
                 " height_mm, qty) SELECT material_list_id, 2, 'G2', '6超白+12A+6白玻', 1000, 2000, 1"
                 " FROM material_lines LIMIT 1")
    conn.commit()
    quote = engine.quote_for_order(conn, oid)
    by_no = {l.glass_no: l for l in quote.lines}
    assert by_no["G1"].base_unit_price == 99
    assert not by_no["G2"].needs_input and by_no["G2"].base_unit_price > 100
    conn.close()


def test_cost_cells_are_not_applied_as_line_extras_and_book_is_not_picked(monkeypatch):
    """价表格子不能被当成逐行加价（否则 1300 元/吨会加到每行）；成本模型表也不能盖住通用价目表。"""
    monkeypatch.setattr("bll.config.load_pricing_config", lambda: {"cost_model": PARAMS})
    conn = db.connect(":memory:")
    _seeded(conn)
    cost_book = conn.execute("SELECT id FROM price_books WHERE name = ?", (cm.COST_BOOK_NAME,)).fetchone()[0]
    assert engine._rules(conn, cost_book) == []                       # noqa: SLF001
    assert engine.pick_price_book(conn) is None                        # 只有成本模型表 → 不算通用表
    bid = conn.execute("INSERT INTO price_books(name, enabled) VALUES('真通用', 1)").lastrowid
    conn.commit()
    assert engine.pick_price_book(conn) is None                        # 一行都没有的空表不挑（2026-10-27）
    conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(?, '6厚钢化', 128)", (bid,))
    conn.commit()
    assert engine.pick_price_book(conn)["id"] == bid                   # 通用表在就挑它，虽然它更早建
    conn.close()


def test_a_new_empty_price_book_does_not_push_out_the_one_with_prices():
    """在价目表那一组点「新建空表」：这本空表不许顶掉原来那本有价的（原先挑最新那一本，每一条都没价了也不说）。"""
    conn = db.connect(":memory:")
    old = conn.execute("INSERT INTO price_books(name, enabled) VALUES('标准价目表', 1)").lastrowid
    conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(?, '6厚钢化', 128)", (old,))
    empty = conn.execute("INSERT INTO price_books(name, enabled) VALUES('新价目表', 1)").lastrowid
    conn.commit()
    assert engine.pick_price_book(conn)["id"] == old
    conn.execute("INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json, enabled, seq)"
                 " VALUES(?, '异形加价', 'percent_of_base', 15, '{}', 1, 0)", (empty,))
    conn.commit()
    assert engine.pick_price_book(conn)["id"] == empty                 # 有了一条规则就不是空表了，照旧挑最新的
    conn.close()


def test_auto_priced_line_refuses_cleanly_when_cost_model_also_fails(monkeypatch):
    monkeypatch.setattr("bll.config.load_pricing_config", lambda: {"cost_model": PARAMS})
    conn = db.connect(":memory:")
    _seeded(conn)
    oid = _order_with_line(conn, "12mm超白Low-E钢化")     # 没写单双银
    ln = engine.quote_for_order(conn, oid).lines[0]
    assert ln.needs_input and ln.amount is None
    assert "成本模型也算不出" in ln.reason and "没写单银还是双银" in ln.reason
    conn.close()


@pytest.mark.skipif(not (ROOT / "config" / "cost_model.yaml").is_file(),
                    reason="本机没有真价表 config/cost_model.yaml（敏感，不进 git）")
def test_real_2026_seed_prices_the_shandong_material_list_phrasing():
    """真价表 + 真料单写法能算出价（数字只看能不能算出，不锁具体值——价表按年换）。"""
    from bll.config import load_cost_model_config

    conn = db.connect(":memory:")
    book_id, said = engine.seed_cost_model_book(conn, load_cost_model_config())
    assert book_id is not None and "占位符" not in said
    cells = quote_mat.convert(cm.load_cost_cells(conn))
    row = _row("8超白+1.9PVB+8超白（双银Low-E）+18Ar+12超白（单银Low-E）+18Ar+12钢化夹层双中空玻璃", 1500, 2500)
    unit, steps, why = _unit_price(row, cells, PARAMS)
    assert why == "" and unit and unit > 0
    assert sum(1 for s in steps if "单片价" in s.label) == 4      # 四片玻璃各一步
    assert sum(1 for s in steps if s.label.startswith("中空") and "：" in s.label) == 2   # 两道中空各一步
    assert sum(1 for s in steps if s.label.endswith("充氩气")) == 2      # 18Ar：两道都另加充氩（2026-12-02）
    assert any(s.label.startswith("胶片") for s in steps)
    conn.close()
