"""中融五局联动调价台账与公式引擎、价格确认书草案（2026-12-10，订单处理 Agent P1）。

锁的事（真值来自《五局-未来城价格确认书.xlsx》价格书 1~7 与种子台账，已人工核对）：
- 7 版台账解析（编号、确认日期、B 元/重箱与元/吨互查、生效日期、examples 与公式重算比对）；
- (3)(4)(5)(6) 各版公式结果与真值一致：320.59 / 316.35 / 317.41 / 328（10L+14A+8弯弧卡槽）；
- 5% 边界：恰好 ±5% 不调、5.1% 调；
- price_for 按日期跨版取价、(1)(2)(7) 单独定价条目、缺输入回缺省说明；
- 草案 xlsx 生成后重读关键格与备注句（表格里全数字、不留公式）。

夹具内联（不另存仓库样本文件）；另读随包 config/pricing.example.yaml 守护那份真配置。
"""

from __future__ import annotations

import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402
import yaml  # noqa: E402

from bll.pricing.price_adjust import (  # noqa: E402
    PriceAnswer,
    adjust_unit_price,
    canon,
    parse_adjust_config,
    price_for,
)
from bll.quote_core.num import q  # noqa: E402
from tools.check_wl_price import build_draft_xlsx, new_price_rows  # noqa: E402

# ---------------------------------------------------------------- 内联夹具（同 config/pricing.example.yaml 的 wl_adjust 段）

_BASE = {
    "10L+14A+8弯弧卡槽": (328, 18, "10Low-E+14A+8钢化玻璃(弯弧，R＞3500mm，上下边镶嵌通长卡槽）",
                          "10Low-E+14A+8(弯弧，R＞3500mm，上下边镶嵌通长卡槽）",
                          "普白双银，结构胶密封，正常边胶深12mm，卡槽边胶深20mm"),
    "10L+14A+8卡槽": (173, 18, "10Low-E+14A+8钢化玻璃(上下边镶嵌通长卡槽）",
                      "10Low-E+14A+8(上下边镶嵌通长卡槽）", "普白双银，结构胶密封，正常边胶深12mm，卡槽边胶深20mm"),
    "10L+12A+8": (170, 18, "10Low-E+12A+8钢化LOW-E玻璃", "10Low-E+12A+8", "普白双银，结构胶密封，胶深20mm"),
    "10L+12A+8弯弧": (325, 18, "10Low-E+12A+8钢化LOW-E玻璃(弯弧，R＞6800mm）", "10Low-E+12A+8(弯弧，R＞6800mm）",
                      "普白双银，结构胶密封，胶深20mm"),
    "8L+16A+8卡槽": (148, 16, "8Low-E+16A+8钢化玻璃(上下边镶嵌通长卡槽）", "8Low-E+16A+8(上下边镶嵌通长卡槽）",
                     "普白双银，结构胶密封，正常边胶深12mm，卡槽边胶深20mm"),
    "8L+16A+8弯弧卡槽": (285, 16, "8Low-E+16A+8钢化玻璃(弯弧，R＞3500mm，上下边镶嵌通长卡槽）",
                        "8Low-E+16A+8(弯弧，R＞3500mm，上下边镶嵌通长卡槽）", "普白双银，结构胶密封，正常边胶深12mm，卡槽边胶深20mm"),
    "8L+12A+8": (141, 16, "8Low-E+12A+8钢化LOW-E玻璃", "8Low-E+12A+8", "普白双银，结构胶密封，胶深14mm"),
    "6L+16A+6卡槽": (120, 12, "6Low-E+16A+6钢化玻璃(上下边镶嵌通长卡槽）", "6Low-E+16A+6(上下边镶嵌通长卡槽）",
                     "普白双银，结构胶密封，正常边胶深12mm，卡槽边胶深16mm"),
    "6L+16A+6弯弧卡槽": (224, 12, "6Low-E+16A+6钢化玻璃(弯弧，R＞3500mm，上下边镶嵌通长卡槽）",
                        "6Low-E+16A+6(弯弧，R＞3500mm，上下边镶嵌通长卡槽）", "普白双银，结构胶密封，正常边胶深12mm，卡槽边胶深16mm"),
    "6L+12A+6": (111, 12, "6Low-E+12A+6钢化玻璃", "6Low-E+12A+6", "普白双银，结构胶密封，胶深10mm"),
    "8+1.52PVB+8": (181, 16, "8+1.52PVB+8mm夹胶钢化玻璃", "8+1.52PVB+8mm", "普白+国产胶片"),
}

_F = {"a_price_per_ton": 1600, "threshold_pct": 5, "kg_per_m2_per_ton": 2.5, "cut_rate": 0.85}

_EX3 = {"10L+14A+8弯弧卡槽": 320.59, "10L+14A+8卡槽": 165.59, "10L+12A+8": 162.59,
        "10L+12A+8弯弧": 317.59, "8L+16A+8卡槽": 141.41, "8L+16A+8弯弧卡槽": 278.41,
        "8L+12A+8": 134.41, "6L+16A+6卡槽": 115.06, "6L+16A+6弯弧卡槽": 219.06,
        "6L+12A+6": 106.06, "8+1.52PVB+8": 174.41}
_EX4 = {"10L+14A+8弯弧卡槽": 316.35, "10L+14A+8卡槽": 161.35, "10L+12A+8": 158.35,
        "10L+12A+8弯弧": 313.35, "8L+16A+8卡槽": 137.65, "8L+16A+8弯弧卡槽": 274.65,
        "8L+12A+8": 130.65, "6L+16A+6卡槽": 112.24, "6L+16A+6弯弧卡槽": 216.24,
        "6L+12A+6": 103.24, "8+1.52PVB+8": 170.65}
_EX5 = {"10L+14A+8弯弧卡槽": 317.41, "10L+14A+8卡槽": 162.41, "10L+12A+8": 159.41,
        "10L+12A+8弯弧": 314.41, "8L+16A+8卡槽": 138.59, "8L+16A+8弯弧卡槽": 275.59,
        "8L+12A+8": 131.59, "6L+16A+6卡槽": 112.94, "6L+16A+6弯弧卡槽": 216.94,
        "6L+12A+6": 103.94, "8+1.52PVB+8": 171.59}
_EX6 = {key: price for key, (price, *_rest) in _BASE.items()}


def _cfg() -> dict:
    base_prices = {}
    for key, (price, thick, name, spec, note) in _BASE.items():
        base_prices[key] = {"price": price, "thickness_mm": thick, "name": name, "spec": spec, "note": note}
    return {"wl_adjust": {
        "contract": "五局-未来城 玻璃采购合同（合同 5.5 条联动调价）",
        "base_a_per_ton": 1600, "threshold_pct": 5, "kg_per_m2_per_ton": 2.5, "cut_rate": 0.85,
        "draft_head": {"party_a": "中建五局装饰幕墙有限公司", "party_b": "佛山市中融昊特玻璃有限公司",
                       "contract_no": "中建五局0506202500106006",
                       "project": "正奇未来城项目塔楼门窗、幕墙、栏杆工程",
                       "rep_a": "赵嘉良13605263855", "rep_b": "郭玉杰18211396678"},
        "base_prices": base_prices,
        "versions": [
            {"no": 1, "confirm_date": "2025-06-23", "effective_date": "2025-06-23", "note": "新增规格单独定价。",
             "items": {"6L+12A+6弯弧": {"price": 219, "thickness_mm": 12, "note": "结构胶密封，胶深10mm"},
                       "8L+12A+8弯弧": {"price": 280, "thickness_mm": 16, "note": "结构胶密封，胶深14mm"},
                       "5L+12A+5": {"price": 96, "thickness_mm": 10, "note": "膜系：XETS0160单银"}}},
            {"no": 2, "confirm_date": "2025-07-18", "effective_date": "2025-07-18", "note": "5Low-E+12A+5 定 96 元。",
             "items": {"5L+12A+5": {"price": 96, "thickness_mm": 10, "note": "膜系：XETS0160单银"}}},
            {"no": 3, "confirm_date": "2025-10-31", "b_per_crate": 73, "b_per_ton": 1460,
             "effective_date": "2025-10-28", "note": "全线下调。", "formula": dict(_F), "examples": dict(_EX3)},
            {"no": 4, "confirm_date": "2025-11-20", "b_per_crate": 69, "b_per_ton": 1380,
             "effective_date": "2025-11-18", "note": "继续下调。", "formula": dict(_F), "examples": dict(_EX4)},
            {"no": 5, "confirm_date": "2025-12-15", "b_per_crate": 70, "b_per_ton": 1400,
             "effective_date": "2025-12-11", "note": "小幅回升。", "formula": dict(_F), "examples": dict(_EX5)},
            {"no": 6, "confirm_date": "2026-03-12", "b_per_crate": 76, "b_per_ton": 1520,
             "effective_date": "2026-03-11", "note": "浮动未超 5%，调回原合同价。", "formula": dict(_F),
             "examples": dict(_EX6)},
            {"no": 7, "confirm_date": "2026-03-12", "b_per_crate": 76, "b_per_ton": 1520,
             "effective_date": "2026-03-11", "note": "特殊膜系与大小片加工费单独定价。",
             "items": {"8mmBJTD156双银LOW-E+12A+8mm白玻双钢化": {"price": 160, "note": "玻璃切裁70%"},
                       "大小片加工费": {"price": 10, "note": "元/㎡，按面积另计"}}},
        ]}}


@pytest.fixture()
def ledger():
    return parse_adjust_config(_cfg())


# ---------------------------------------------------------------- 台账解析


def test_parse_ledger_7_versions(ledger):
    assert [v.no for v in ledger.versions] == [1, 2, 3, 4, 5, 6, 7]
    assert len(ledger.base_specs) == 11
    assert ledger.base_of("10L+14A+8弯弧卡槽").price == Decimal(328)
    # 生效区间按（生效日期, 编号）排好：(6)(7) 同日，7 在后
    assert (ledger.version_of(7).effective, ledger.version_of(7).no) >= \
           (ledger.version_of(6).effective, ledger.version_of(6).no)
    # B 元/重箱 ×20 = 元/吨（配置两栏一致）
    for no, b in ((3, 73), (4, 69), (5, 70), (6, 76), (7, 76)):
        v = ledger.version_of(no)
        assert v.b_per_crate == Decimal(b)
        assert v.b_per_ton == Decimal(b) * 20
    # 单独定价条目不参与公式
    assert ledger.version_of(3).formula is not None
    assert ledger.version_of(1).formula is None and ledger.version_of(1).items


def test_parse_rejects_missing_section():
    with pytest.raises(ValueError, match="wl_adjust"):
        parse_adjust_config({"rounding": {}})


def test_parse_rejects_b_crate_ton_mismatch():
    cfg = _cfg()
    cfg["wl_adjust"]["versions"][2]["b_per_ton"] = 1500
    with pytest.raises(ValueError, match="对不上"):
        parse_adjust_config(cfg)


def test_parse_rejects_examples_mismatch():
    cfg = _cfg()
    cfg["wl_adjust"]["versions"][2]["examples"]["10L+14A+8弯弧卡槽"] = 999
    with pytest.raises(ValueError, match="核对价对不上"):
        parse_adjust_config(cfg)


def test_shipped_example_config_parses():
    """守护随包 config/pricing.example.yaml：7 版解析 + 全 examples 与公式重算一致。"""
    path = ROOT / "config" / "pricing.example.yaml"
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    parsed = parse_adjust_config(cfg)
    assert len(parsed.versions) == 7
    assert len(parsed.base_specs) == 11
    ans = price_for(parsed, "2025-10-28", "10L+14A+8弯弧卡槽")
    assert ans.price == Decimal("320.59")


# ---------------------------------------------------------------- 公式与 5% 边界


def test_adjust_truth_versions_3456():
    for b, expected in ((1460, "320.59"), (1380, "316.35"), (1400, "317.41")):
        new, delta, hit = adjust_unit_price(328, 18, b, 1600, 5)
        assert hit is True
        assert new == Decimal(expected)
    # 价格书 3 的调差 -7.4118（公式 -140*2.5/0.85/1000*18）
    new, delta, hit = adjust_unit_price(328, 18, 1460, 1600, 5)
    assert delta == Decimal("-7.4118")
    # (6)：|(1520-1600)/1600| = 5%，未超 → 不调（None 表示沿用）
    new, delta, hit = adjust_unit_price(328, 18, 1520, 1600, 5)
    assert hit is False and new is None and delta == 0


def test_threshold_boundary_exactly_5_pct_not_adjusted():
    for b in (1520, 1600 - 1600 * 0.05):
        new, _delta, hit = adjust_unit_price(328, 18, Decimal(b), 1600, 5)
        assert hit is False and new is None


def test_threshold_boundary_51_pct_adjusted():
    new, _delta, hit = adjust_unit_price(328, 18, Decimal("1518.4"), 1600, 5)   # -5.1%
    assert hit is True and new == Decimal("323.68")
    new, _delta, hit = adjust_unit_price(328, 18, Decimal("1681.6"), 1600, 5)   # +5.1%
    assert hit is True and new == Decimal("332.32")


def test_adjust_missing_input_raises():
    with pytest.raises(ValueError, match="参数缺失"):
        adjust_unit_price(None, 18, 1460, 1600, 5)
    with pytest.raises(ValueError, match="参数缺失"):
        adjust_unit_price(328, None, 1460, 1600, 5)


# ---------------------------------------------------------------- price_for 跨版取价


def test_price_for_by_date(ledger):
    cases = {"2025-06-01": ("328.00", "原合同价"), "2025-10-28": ("320.59", "第3版"),
             "2025-11-18": ("316.35", "第4版"), "2025-12-11": ("317.41", "第5版"),
             "2026-03-11": ("328.00", "第6版"), "2026-12-01": ("328.00", "第6版")}
    for d, (price, version) in cases.items():
        ans = price_for(ledger, d, "10L+14A+8弯弧卡槽")
        assert ans.price == Decimal(price), d
        assert ans.version == version, d
        assert "台账" in ans.basis and "元/㎡" in ans.basis


def test_price_for_special_items(ledger):
    ans = price_for(ledger, "2025-06-23", "6L+12A+6弯弧")
    assert ans.price == Decimal(219) and ans.version == "第1版"
    ans = price_for(ledger, "2026-01-01", "6L+12A+6弯弧")     # 公式版不作用于单独定价条目
    assert ans.price == Decimal(219) and ans.version == "第1版"
    ans = price_for(ledger, "2025-06-30", "5L+12A+5")
    assert ans.price == Decimal(96) and ans.version == "第1版"
    ans = price_for(ledger, "2025-07-18", "5L+12A+5")
    assert ans.price == Decimal(96) and ans.version == "第2版"
    ans = price_for(ledger, "2026-03-11", "大小片加工费")
    assert ans.price == Decimal(10) and ans.version == "第7版"


def test_price_for_canon_matches_lowe_spelling(ledger):
    ans = price_for(ledger, "2025-10-28", "10Low-E+14A+8弯弧卡槽")
    assert ans.price == Decimal("320.59")


def test_price_for_missing_inputs(ledger):
    ans = price_for(ledger, "2025/10/28", "10L+14A+8弯弧卡槽")
    assert ans.price is None and "订单日期" in ans.basis
    ans = price_for(ledger, "2025-10-28", "不存在的规格")
    assert ans.price is None and "没有这个规格" in ans.basis
    ans = price_for(ledger, "2026-01-01", "大小片加工费")      # 还没生效
    assert ans.price is None and "没有这个规格" in ans.basis
    ans = price_for(ledger, "2025-10-28", "")                 # 参数缺失
    assert ans.price is None and "参数缺失" in ans.basis


# ---------------------------------------------------------------- 草案 xlsx


def test_draft_xlsx_triggered(tmp_path, ledger):
    out = tmp_path / "草案.xlsx"
    summary = build_draft_xlsx(ledger, "2025-10-28", Decimal(73), out)
    from openpyxl import load_workbook
    ws = load_workbook(out, data_only=True).active
    assert ws["A1"].value == "价格确认书（草案）"
    assert ws["A2"].value == "甲方：中建五局装饰幕墙有限公司"
    assert ws["E2"].value == "合同编号：中建五局0506202500106006"
    assert ws["A3"].value == "乙方：佛山市中融昊特玻璃有限公司"
    assert ws["A5"].value == "物资名称" and ws["H5"].value == "调整单价\n（元/㎡）"
    assert ws["D7"].value == 328 and ws["E7"].value == -140 and ws["F7"].value == 18
    assert ws["G7"].value == -7.4118 and ws["H7"].value == 320.59
    assert ws["I7"].value == "普白双银，结构胶密封，正常边胶深12mm，卡槽边胶深20mm"
    assert ws["H17"].value == 174.41          # 8+1.52PVB+8：厚度按盖章件 16 算
    note = ws.cell(row=19, column=1).value
    assert "原合同单价以“卓创咨询网”发布的江门信义浮法普通白玻 5-8mm 出厂价80元/重箱（1600元/吨）核算为基准A" in note
    assert "73元/重箱（1460元/吨）为基准B调整" in note
    assert "以上调整单价自2025年10月28日起下单的订单开始执行" in note
    # 表格内全数字、不留公式
    for r in range(7, 18):
        for col in "DEFGH":
            v = ws[f"{col}{r}"].value
            assert isinstance(v, (int, float)), (r, col)
    assert summary["rows"][0]["new"] == 320.59


def test_draft_xlsx_not_triggered(tmp_path, ledger):
    out = tmp_path / "草案6.xlsx"
    build_draft_xlsx(ledger, "2026-03-11", Decimal(76), out)
    from openpyxl import load_workbook
    ws = load_workbook(out, data_only=True).active
    assert ws["E7"].value == -80 and ws["G7"].value == 0 and ws["H7"].value == 328
    note = ws.cell(row=19, column=1).value
    assert "由于本次调价原片浮动未超过5%，故价格调回原合同价格" in note


def test_new_price_rows_trigger_flag(ledger):
    triggered, pct, b_per_ton, rows = new_price_rows(ledger, Decimal(73), "2025-10-28")
    assert triggered is True
    assert q(pct * 100, 2) == Decimal("-8.75")
    assert b_per_ton == Decimal(1460)
    assert rows[0]["current"] == Decimal("320.59") and rows[0]["new"] == Decimal("320.59")
    triggered, _pct, _ton, rows = new_price_rows(ledger, Decimal(76), "2026-03-11")
    assert triggered is False
    assert rows[0]["current"] == Decimal("328.00") and rows[0]["new"] == Decimal("328.00")
    assert rows[0]["delta"] == 0


# ---------------------------------------------------------------- price_lookup 工具 handler


def test_price_lookup_handler(monkeypatch):
    from bll.ai import biz_tools, role_gate

    monkeypatch.setattr(role_gate, "deny", lambda key, tail="": "")
    monkeypatch.setattr(biz_tools, "_price_allowed", lambda: "")
    import bll.config as _cfg_mod

    monkeypatch.setattr(_cfg_mod, "load_pricing_config", lambda: _cfg())
    out = biz_tools.price_lookup(None, {"order_date": "2025-10-28", "spec": "10L+14A+8弯弧卡槽"})
    assert '"适用单价（元/㎡）": "320.59"' in out
    assert '"版次": "第3版"' in out
    out = biz_tools.price_lookup(None, {"order_date": "2026-03-11", "spec": "10L+14A+8弯弧卡槽"})
    assert '"适用单价（元/㎡）": "328"' in out and '"版次": "第6版"' in out
    out = biz_tools.price_lookup(None, {"order_date": "2025-10-28", "spec": "没这规格"})
    assert "没有这个规格" in out


def test_canon_normalization():
    assert canon("10Low-E+14A+8弯弧卡槽") == canon("10L+14A+8弯弧卡槽")
    assert canon(" 8+1.52PVB+8 ") == canon("8+1.52PVB+8")
    assert canon("10L+14A+8弯弧卡槽") != canon("10L+14A+8卡槽")
