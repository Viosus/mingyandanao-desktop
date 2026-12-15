"""联动调价台账与公式引擎、价格确认书草案、台账存在公司库（2026-12-10 订单处理 Agent P1；2026-12-12 台账挪进公司库）。

锁的事（真值来自盖章的价格确认书 1~7 与种子台账，已人工核对）：
- 7 版台账解析（编号、确认日期、B 元/重箱与元/吨互查、生效日期、examples 与公式重算比对）；
- (3)(4)(5)(6) 各版公式结果与真值一致：320.59 / 316.35 / 317.41 / 328（10L+14A+8弯弧卡槽）；
- 5% 边界：恰好 ±5% 不调、5.1% 调；
- price_for 按日期跨版取价、(1)(2)(7) 单独定价条目、缺输入回缺省说明；
- 草案 xlsx 生成后重读关键格与备注句（表格里全数字、不留公式）；备注里的 A、阈值、联动的价都取台账；
- 台账存在公司库 form_drafts（`price-adjust:<编号>`、order_id 空着）：存、读、列、有没有、加一版、
  坏行照列不抛、写之前先校、条件写防丢版；
- `tools/check_wl_price.py` 从台账 YAML 读。

夹具 tests/fixtures/price_adjust_ledger.yaml（数同种子，合同名与抬头是占位）；**不读 config/pricing*.yaml**——
台账 2026-12-12 起不在随包配置里。明言AI 那几个工具（price_lookup / wl_price_draft）的用例归它们自己的测试文件。
"""

from __future__ import annotations

import copy
import json
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402
import yaml  # noqa: E402

from bll.pricing import price_adjust as pa  # noqa: E402
from bll.pricing.price_adjust import (  # noqa: E402
    adjust_unit_price,
    canon,
    parse_adjust_config,
    price_for,
)
from bll.pricing.wl_draft import build_draft_xlsx, new_price_rows, note_sentence  # noqa: E402
from bll.quote_core.num import q  # noqa: E402
from tests.every_row import every_row

FIXTURE = ROOT / "tests" / "fixtures" / "price_adjust_ledger.yaml"
SEED = ROOT / "docs" / "案例1-五局-正奇未来城" / "中融知识库种子" / "调价台账.yaml"
_FIXTURE_CFG = yaml.safe_load(FIXTURE.read_text(encoding="utf-8"))
_INDEX = "“卓创咨询网”发布的江门信义浮法普通白玻 5-8mm 出厂价"


def _cfg() -> dict:
    """夹具那一份（`{"wl_adjust": {...}}`），每次给一份新的，用例改了不串。"""
    return copy.deepcopy(_FIXTURE_CFG)


def _bare() -> dict:
    return _cfg()["wl_adjust"]


@pytest.fixture()
def ledger():
    return parse_adjust_config(_cfg())


@pytest.fixture()
def conn(tmp_path):
    from bll.store import db

    c = db.connect(str(tmp_path / "ledger.db"))
    yield c
    c.close()


def _version8(**over) -> dict:
    """第 8 版：B 74 元/重箱（1480 元/吨），涨跌 -7.5%，按公式调；核对价照公式算好的两行。"""
    v = {"confirm_date": "2026-05-06", "effective_date": "2026-05-01", "b_per_crate": 74,
         "formula": {"a_price_per_ton": 1600, "threshold_pct": 5, "kg_per_m2_per_ton": 2.5, "cut_rate": 0.85},
         "note": "下调（价格书 8）。",
         "examples": {"10L+14A+8弯弧卡槽": 321.65, "8+1.52PVB+8": 175.35}}
    v.update(over)
    return v


# ---------------------------------------------------------------- 台账解析


def test_parse_ledger_7_versions(ledger):
    assert [v.no for v in ledger.versions] == [1, 2, 3, 4, 5, 6, 7]
    assert len(ledger.base_specs) == 11
    assert ledger.base_of("10L+14A+8弯弧卡槽").price == Decimal(328)
    # 生效区间按（生效日期, 编号）排好：(6)(7) 同日，7 在后
    assert (ledger.version_of(7).effective, ledger.version_of(7).no) >= \
           (ledger.version_of(6).effective, ledger.version_of(6).no)
    # B 元/重箱 ×20 = 元/吨（台账两栏一致）
    for no, b in ((3, 73), (4, 69), (5, 70), (6, 76), (7, 76)):
        v = ledger.version_of(no)
        assert v.b_per_crate == Decimal(b)
        assert v.b_per_ton == Decimal(b) * 20
    # 单独定价条目不参与公式
    assert ledger.version_of(3).formula is not None
    assert ledger.version_of(1).formula is None and ledger.version_of(1).items
    assert ledger.index_name == _INDEX


def test_parse_accepts_the_bare_ledger_dict(ledger):
    """公司库里存的是台账那一份本身；两种写法解析出来一模一样。"""
    assert parse_adjust_config(_bare()) == ledger


def test_parse_rejects_missing_section():
    for bad in ({"rounding": {}}, {"wl_adjust": {}}, {"wl_adjust": None}, None, [], "台账"):
        with pytest.raises(ValueError, match="调价台账"):
            parse_adjust_config(bad)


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


@every_row("break_it", [
    lambda w: w["versions"].append("第八版"),
    lambda w: w["versions"][0].__setitem__("items", ["6L+12A+6弯弧"]),
    lambda w: w["versions"][2].__setitem__("formula", "照旧"),
    lambda w: w["versions"][2].__setitem__("examples", [320.59]),
    lambda w: w["base_prices"].__setitem__("10L+12A+8", [170, 18]),
    lambda w: w.__setitem__("draft_head", "甲方"),
    lambda w: w["versions"][0].__setitem__("no", 0),
    lambda w: w["versions"][0].__setitem__("no", "1.5"),
    lambda w: w.__setitem__("base_a_per_ton", 0),
    lambda w: w.__setitem__("cut_rate", -1),
    lambda w: w.__setitem__("threshold_pct", -5),
    lambda w: w["versions"][2]["formula"].__setitem__("a_price_per_ton", 0),
    lambda w: (w["versions"][2].__setitem__("b_per_crate", 0), w["versions"][2].__setitem__("b_per_ton", 0)),
])
def test_parse_says_malformed_parts_in_chinese(break_it):
    """数从明言AI 交来的参数也走解析：写法不对一律是中文的 ValueError，不漏出 AttributeError / TypeError。"""
    w = _bare()
    break_it(w)
    with pytest.raises(ValueError) as err:
        parse_adjust_config(w)
    said = str(err.value)
    assert said and any("一" <= ch <= "鿿" for ch in said)
    assert "Error" not in said and "None" not in said


def test_the_fixture_has_the_seeds_numbers():
    """夹具与种子：除了合同名与草案抬头（夹具是占位），一格不差；种子自己也解析得过（examples 照公式重算对上）。"""
    if not SEED.is_file():
        pytest.skip("种子不在（docs/案例1-五局-正奇未来城/）")
    seed = yaml.safe_load(SEED.read_text(encoding="utf-8"))
    parsed = parse_adjust_config(seed)
    assert len(parsed.versions) == 7 and len(parsed.base_specs) == 11
    assert price_for(parsed, "2025-10-28", "10L+14A+8弯弧卡槽").price == Decimal("320.59")
    a, b = dict(seed["wl_adjust"]), _bare()
    for key in ("contract", "draft_head"):
        a.pop(key)
        b.pop(key)
    assert a == b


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
    ans = price_for(ledger, "2026-03-11", "8mmBJTD156双银LOW-E+12A+8mm白玻双钢化")
    assert ans.price == Decimal(160) and ans.version == "第7版"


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


def test_price_for_missing_spec_example_comes_from_the_ledger(ledger):
    """规格缺了那一句举的例子是这份台账自己的第一个规格（原先写死一家合同里的规格）。"""
    ans = price_for(ledger, "2025-10-28", "")
    assert ans.basis == "参数缺失：spec（规格，照台账写法，如 10L+14A+8弯弧卡槽）。"
    w = _bare()
    w["base_prices"] = {"6+12A+6": {"price": 100, "thickness_mm": 12}}
    for v in w["versions"]:
        v.pop("examples", None)
    other = parse_adjust_config(w)
    assert price_for(other, "2025-10-28", "").basis == "参数缺失：spec（规格，照台账写法，如 6+12A+6）。"


# ---------------------------------------------------------------- 草案 xlsx


def test_draft_xlsx_triggered(tmp_path, ledger):
    out = tmp_path / "草案.xlsx"
    summary = build_draft_xlsx(ledger, "2025-10-28", Decimal(73), out)
    from openpyxl import load_workbook
    ws = load_workbook(out, data_only=True).active
    assert ws["A1"].value == "价格确认书（草案）"
    assert ws["A2"].value == "甲方：某某装饰幕墙有限公司"
    assert ws["E2"].value == "合同编号：示例合同0001"
    assert ws["A3"].value == "乙方：某某玻璃有限公司"
    assert ws["E3"].value == "甲方负责代表：甲方代表" and ws["E4"].value == "乙方负责代表：乙方代表"
    assert ws["A4"].value == "项目：某某项目幕墙工程"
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


def test_draft_note_takes_base_a_threshold_and_index_from_the_ledger():
    """备注里的基准 A、阈值、联动的价都取台账，不写死一家合同的数（2026-12-12）。"""
    w = _bare()
    w.pop("index_name")
    w["base_a_per_ton"] = 1700
    w["threshold_pct"] = 10
    for v in w["versions"]:
        v.pop("examples", None)
        if v.get("formula"):
            v["formula"] = True                      # 照台账顶层的缺省
    other = parse_adjust_config(w)
    said = note_sentence(other, "2026-03-11", Decimal(76), Decimal(1520), False)
    assert said.startswith("备注：原合同单价以原片出厂价85元/重箱（1700元/吨）核算为基准A，")
    assert "根据2026年3月11日原片出厂价76元/重箱（1520元/吨）为基准B调整" in said
    assert "由于本次调价原片浮动未超过10%，故价格调回原合同价格" in said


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


def test_draft_to_exports_does_not_overwrite_an_earlier_draft(ledger):
    """同一天按不同的 B 出两份：缺省名撞上就接「_2」，前一份还在（开在 Excel 里时原先存不进去）。"""
    from bll.pricing.wl_draft import draft_xlsx_to_exports

    first = draft_xlsx_to_exports(ledger, "2025-10-28", Decimal(73))
    second = draft_xlsx_to_exports(ledger, "2025-10-28", Decimal(74))
    assert first != second and first.is_file() and second.is_file()
    assert second.stem.startswith(first.stem)


def test_canon_normalization():
    assert canon("10Low-E+14A+8弯弧卡槽") == canon("10L+14A+8弯弧卡槽")
    assert canon(" 8+1.52PVB+8 ") == canon("8+1.52PVB+8")
    assert canon("10L+14A+8弯弧卡槽") != canon("10L+14A+8卡槽")


# ---------------------------------------------------------------- 存在公司库（form_drafts）


def _stored(conn, key="wl"):
    return conn.execute("SELECT form_key, order_id, title, values_json FROM form_drafts WHERE form_key = ?",
                        (pa.LEDGER_HEAD + key,)).fetchall()


def test_no_ledger_yet(conn):
    assert pa.has_ledger(conn) is False
    assert pa.list_ledgers(conn) == []
    got, said = pa.load_ledger(conn)
    assert got is None and said == pa.NO_LEDGER_SAID
    got, said = pa.load_ledger(conn, "wl")
    assert got is None and "没有「wl」这份调价台账" in said
    with pytest.raises(ValueError, match="还没有调价台账"):
        pa.add_version(conn, "", _version8())


def test_save_and_load_roundtrip(conn, ledger):
    pa.save_ledger(conn, "wl", _cfg())
    rows = _stored(conn)
    assert len(rows) == 1
    assert rows[0]["order_id"] is None and rows[0]["title"] == "某某项目 玻璃采购合同（联动调价）"
    stored = json.loads(rows[0]["values_json"])
    assert "wl_adjust" not in stored and stored == _bare()            # 存的是台账那一份本身
    assert pa.has_ledger(conn) is True
    for key in ("", "wl", " WL "):                                     # 空着 = 唯一那一份；编号不分大小写
        got, said = pa.load_ledger(conn, key)
        assert said == "" and got == ledger
    assert pa.list_ledgers(conn) == [("wl", ledger, "")]
    got, _said = pa.load_ledger(conn)
    for d in ("2025-06-01", "2025-10-28", "2025-11-18", "2025-12-11", "2026-03-11"):
        assert price_for(got, d, "10L+14A+8弯弧卡槽") == price_for(ledger, d, "10L+14A+8弯弧卡槽")


def test_save_accepts_the_bare_dict_and_overwrites(conn):
    pa.save_ledger(conn, "wl", _bare(), title="一份合同")
    w = _bare()
    w["contract"] = "改过名的合同"
    pa.save_ledger(conn, "wl", w)
    rows = _stored(conn)
    assert len(rows) == 1 and rows[0]["title"] == "改过名的合同"
    got, _said = pa.load_ledger(conn, "wl")
    assert got.contract == "改过名的合同"


def test_save_turns_yaml_dates_into_text(conn):
    """YAML 里没加引号的日期读出来是 date：存成 YYYY-MM-DD，读回来同一天。"""
    from datetime import date

    w = _bare()
    w["versions"][2]["confirm_date"] = date(2025, 10, 31)
    w["versions"][2]["effective_date"] = date(2025, 10, 28)
    pa.save_ledger(conn, "wl", w)
    stored = json.loads(_stored(conn)[0]["values_json"])
    assert stored["versions"][2]["effective_date"] == "2025-10-28"
    got, _said = pa.load_ledger(conn, "wl")
    assert got.version_of(3).effective == date(2025, 10, 28)


@pytest.mark.parametrize("key", ["", "  ", "台账", "a b", "x" * 65, "-wl", "w%l"])
def test_save_rejects_a_bad_key(conn, key):
    with pytest.raises(ValueError, match="编号"):
        pa.save_ledger(conn, key, _cfg())
    assert pa.has_ledger(conn) is False


def test_save_rejects_a_bad_ledger_and_writes_nothing(conn):
    cfg = _cfg()
    cfg["wl_adjust"]["versions"][2]["examples"]["10L+14A+8弯弧卡槽"] = 999
    with pytest.raises(ValueError, match="核对价对不上"):
        pa.save_ledger(conn, "wl", cfg)
    with pytest.raises(ValueError, match="调价台账"):
        pa.save_ledger(conn, "wl", {"rounding": {}})
    with pytest.raises(ValueError, match="存不进去"):
        bad = _bare()
        bad["note"] = object()
        pa.save_ledger(conn, "wl", bad)
    assert pa.has_ledger(conn) is False


def test_several_ledgers_need_a_key(conn, ledger):
    pa.save_ledger(conn, "wl", _cfg())
    w = _bare()
    w["contract"] = "另一份合同"
    pa.save_ledger(conn, "b2", w)
    got, said = pa.load_ledger(conn)
    assert got is None and "有 2 份调价台账" in said and "wl：" in said and "b2：另一份合同" in said
    assert pa.load_ledger(conn, "wl") == (ledger, "")
    got, said = pa.load_ledger(conn, "zz")
    assert got is None and "没有「zz」" in said and "b2" in said
    assert [k for k, _l, _p in pa.list_ledgers(conn)] == ["wl", "b2"]
    with pytest.raises(ValueError, match="没说是哪一份"):
        pa.add_version(conn, "", _version8())


def test_a_broken_row_is_listed_not_raised(conn, ledger):
    """读不出的那一行照列（台账 None、原因写着），别的几份照常读。"""
    pa.save_ledger(conn, "wl", _cfg())
    conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json) VALUES(?,?,?,?)",
                 (pa.LEDGER_HEAD + "bad", None, "坏的", "{不是 JSON"))
    broken = _bare()
    broken["versions"][2]["examples"]["10L+14A+8弯弧卡槽"] = 999
    conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json) VALUES(?,?,?,?)",
                 (pa.LEDGER_HEAD + "off", None, "对不上的", json.dumps(broken, ensure_ascii=False)))
    conn.commit()
    listed = pa.list_ledgers(conn)
    assert [(k, l is not None) for k, l, _p in listed] == [("wl", True), ("bad", False), ("off", False)]
    assert "存的内容读不出" in listed[1][2] and "核对价对不上" in listed[2][2]
    assert pa.load_ledger(conn, "wl") == (ledger, "")
    got, said = pa.load_ledger(conn, "off")
    assert got is None and "核对价对不上" in said
    assert pa.has_ledger(conn) is True


def test_rows_of_orders_with_the_same_head_are_not_ledgers(conn):
    """只认 order_id 空着的行；别的东西的行、挂在单上的行都不是台账。"""
    conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json) VALUES(?,?,?,?)",
                 ("price-adjusted", None, "", "{}"))
    conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json) VALUES(?,?,?,?)",
                 (pa.LEDGER_HEAD + "wl", 7, "", "{}"))
    conn.commit()
    assert pa.has_ledger(conn) is False and pa.list_ledgers(conn) == []


def test_add_version_appends_checks_and_prices_follow(conn):
    pa.save_ledger(conn, "wl", _cfg())
    said = pa.add_version(conn, "wl", _version8(no=8))
    assert said == ("已给调价台账「某某项目 玻璃采购合同（联动调价）」加上第8版（生效 2026-05-01）："
                    "B 74 元/重箱（1480 元/吨），涨跌 -7.5%，按公式调价；核对价 2 个都对上了。")
    got, _said = pa.load_ledger(conn)
    assert [v.no for v in got.versions] == [1, 2, 3, 4, 5, 6, 7, 8]
    assert price_for(got, "2026-04-30", "10L+14A+8弯弧卡槽").price == Decimal(328)      # 第 6 版那段时间不变
    ans = price_for(got, "2026-05-01", "10L+14A+8弯弧卡槽")
    assert ans.price == Decimal("321.65") and ans.version == "第8版"
    assert price_for(got, "2026-05-01", "大小片加工费").price == Decimal(10)            # 单独定价条目不受公式影响
    stored = json.loads(_stored(conn)[0]["values_json"])
    assert stored["versions"][-1]["b_per_crate"] == 74 and "no" in stored["versions"][-1]
    assert _stored(conn)[0]["title"] == "某某项目 玻璃采购合同（联动调价）"               # 加一版不改名


def test_add_version_numbers_itself_and_leaves_the_callers_dict_alone(conn):
    pa.save_ledger(conn, "wl", _cfg())
    v = _version8()
    v.pop("examples")
    said = pa.add_version(conn, "", v)                         # 编号空着 = 唯一那一份
    assert "第8版" in said and "核对价" not in said
    assert "no" not in v
    items = {"confirm_date": "2026-06-01", "effective_date": "2026-06-01", "no": "",
             "items": {"10mm超白钢化": {"price": 95, "thickness_mm": 10}}}
    said = pa.add_version(conn, "WL", items)
    assert said == "已给调价台账「某某项目 玻璃采购合同（联动调价）」加上第9版（生效 2026-06-01）：单独定价 1 条。"
    got, _said = pa.load_ledger(conn)
    assert price_for(got, "2026-06-02", "10mm超白钢化").price == Decimal(95)


def test_add_version_that_does_not_trigger_says_so(conn):
    pa.save_ledger(conn, "wl", _cfg())
    v = _version8(b_per_crate=77)                              # 1540：-3.75%，没超 5%
    v["examples"] = {"10L+14A+8弯弧卡槽": 328}
    said = pa.add_version(conn, "wl", v)
    assert "涨跌 -3.75%，没超 5%，单价调回原合同价；核对价 1 个都对上了" in said


@pytest.mark.parametrize("version, why", [
    (_version8(no=7), "重复"),
    (_version8(effective_date="2026/05/01"), "生效日期"),
    (_version8(confirm_date=""), "确认日期"),
    (_version8(examples={"10L+14A+8弯弧卡槽": 330}), "核对价对不上"),
    (_version8(examples={"没这个规格": 1}), "不在原合同单价表里"),
    (_version8(b_per_crate=74, b_per_ton=1500), "对不上"),
    (_version8(b_per_crate=0), "大于 0"),
    ({"confirm_date": "2026-05-06", "effective_date": "2026-05-01", "note": "空的一版"}, "既没有联动公式"),
    ({"confirm_date": "2026-05-06", "effective_date": "2026-05-01", "formula": True}, "没有原片价 B"),
    (_version8(effective_date="2026-03-10"), "比台账里最新的一版（2026-03-11）早"),
    (_version8(items=["10mm"]), "items"),
    ({}, "空的"),
    ("第八版", "空的"),
])
def test_add_version_refuses_and_writes_nothing(conn, version, why):
    pa.save_ledger(conn, "wl", _cfg())
    before = _stored(conn)[0]["values_json"]
    with pytest.raises(ValueError, match=why):
        pa.add_version(conn, "wl", version)
    assert _stored(conn)[0]["values_json"] == before


def test_add_version_to_a_missing_or_broken_ledger(conn):
    with pytest.raises(ValueError, match="没有「wl」"):
        pa.add_version(conn, "wl", _version8())
    with pytest.raises(ValueError, match="编号"):
        pa.add_version(conn, "台账", _version8())
    conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json) VALUES(?,?,?,?)",
                 (pa.LEDGER_HEAD + "wl", None, "", "{不是 JSON"))
    conn.commit()
    with pytest.raises(ValueError, match="存的内容读不出"):
        pa.add_version(conn, "wl", _version8())


def test_a_write_that_lost_the_race_is_refused(conn):
    """读了再写：库里已经不是读到的那一份（别处刚加了一版）就不写，不把别人那一版冲掉。"""
    pa.save_ledger(conn, "wl", _cfg())
    payload = _stored(conn)[0]["values_json"]
    with pytest.raises(ValueError, match="刚被别处改过"):
        pa._write(conn, "wl", payload, "", old=payload + " ")
    with pytest.raises(ValueError, match="刚被别处改过"):
        pa._write(conn, "gone", payload, "", old=payload)
    assert _stored(conn, "gone") == []


def test_draft_from_the_stored_ledger_is_the_same(tmp_path, conn, ledger):
    """草案只认台账对象：公司库里读回来的与 YAML 解析的，出来的每一格都一样。"""
    from openpyxl import load_workbook

    pa.save_ledger(conn, "wl", _cfg())
    got, _said = pa.load_ledger(conn)
    a, b = tmp_path / "a.xlsx", tmp_path / "b.xlsx"
    build_draft_xlsx(ledger, "2025-11-18", Decimal(69), a)
    build_draft_xlsx(got, "2025-11-18", Decimal(69), b)
    wa, wb = load_workbook(a).active, load_workbook(b).active
    cells = lambda ws: [(c.coordinate, c.value) for row in ws.iter_rows() for c in row]  # noqa: E731
    assert cells(wa) == cells(wb)
    assert sorted(map(str, wa.merged_cells.ranges)) == sorted(map(str, wb.merged_cells.ranges))


# ---------------------------------------------------------------- tools/check_wl_price.py


def test_cli_reads_the_ledger_yaml(tmp_path, capsys):
    from tools.check_wl_price import main

    out = tmp_path / "草案.xlsx"
    code = main(["--ledger", str(FIXTURE), "--b-per-crate", "73", "--order-date", "2025-10-28", "--out", str(out)])
    printed = capsys.readouterr().out
    assert code == 0 and out.is_file()
    assert "某某项目 玻璃采购合同（联动调价）" in printed and "触发调价: 是" in printed
    assert "10L+14A+8弯弧卡槽 | 328.00 | 320.59 | 18.00 | -140.00 | -7.4118 | 320.59" in printed
    code = main(["--ledger", str(tmp_path / "没有这份.yaml"), "--b-per-crate", "73",
                 "--order-date", "2025-10-28", "--out", str(out)])
    assert code == 2 and "台账文件不在" in capsys.readouterr().out


def test_cli_defaults_to_the_seed(tmp_path, capsys):
    from tools.check_wl_price import DEFAULT_LEDGER, main

    if not DEFAULT_LEDGER.is_file():
        pytest.skip("种子不在（docs/案例1-五局-正奇未来城/）")
    assert DEFAULT_LEDGER == SEED
    out = tmp_path / "草案6.xlsx"
    code = main(["--b-per-crate", "76", "--order-date", "2026-03-11", "--out", str(out)])
    assert code == 0 and "触发调价: 否" in capsys.readouterr().out
