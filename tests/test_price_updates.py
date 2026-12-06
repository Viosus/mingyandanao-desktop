"""成本模型价表的改价（2026-12-02 用户：「原片的价格和玻璃辅材的价格是浮动的，需要有办法去实时更新」）。

锁的事：
- 算的时候：同一格好几份时取今天已经生效的最新一份，还没到日子的不用，没写日期的一直有效；today 不给一格不筛；
  选了原片厂家只用那家的原片价（那家没有就算不出），上浮梯度那家没记的用没写厂家的；
- 设置页改一格：就地改、历史记一笔（谁、哪天、从多少改成多少）；只给管理员；一样的不改；
- 再导种子：改过的格子金额照留、按调价单加的带日期格子照留、种子里删掉的没改过的格子去掉；
- 调价单：文字「8mm超白 1750元/吨」「8-12mm白玻上调50元」、Excel 两行表头都认；通篇的厂家与「X月X日起」认得出；
- 一批改动：没写日期就地改，日期在以后另加一格到日子生效，新厂家另加一格，涨跌按现价算；做不了的说为什么。
"""

from __future__ import annotations

import datetime as _dt
import json
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.pricing import engine, price_updates as pu  # noqa: E402
from bll.quote_core.build import build_ledger  # noqa: E402
from bll.quote_core.model import QuoteItem, QuoteParams, Tables  # noqa: E402
from bll.quote_core.prices import for_supplier, in_force, suppliers  # noqa: E402
from bll.store import db  # noqa: E402
from tests import quote_mat  # noqa: E402

TODAY = _dt.date(2026, 12, 2)
PARAMS = {"enabled": True, "density_t_per_m3": 2.5, "breakage_rate": 0.97, "yield_rate_default": 0.85,
          "yield_rate_min": 0.8, "yield_rate_max": 0.9, "coating_markup_divisor": 0.7, "max_width_mm": 3300,
          "max_length_mm": 13000, "profit": [{"thickness_min": 5, "thickness_max": 19, "length_max_mm": 6000,
                                              "factor": 0.7}]}
SEED = {"version": "2026", "cells": [
    {"charge": "raw_glass", "glass": "超白", "thickness_mm": 12, "amount": 1700, "unit": "per_ton"},
    {"charge": "raw_glass", "glass": "白玻", "thickness_mm": 8, "amount": 1300, "unit": "per_ton"},
    {"charge": "raw_glass", "glass": "白玻", "thickness_mm": 10, "amount": 1300, "unit": "per_ton"},
    {"charge": "raw_glass", "glass": "白玻", "thickness_mm": 12, "amount": 1300, "unit": "per_ton"},
    {"charge": "pvb", "length_max_m": 8, "amount": 20, "unit": "per_layer_m2"},
]}


def _unit(cells, *, supplier="", brands=None, today=TODAY, config="12超白钢化"):
    """老写法的原片格子换成流动价格表（2026-12-04）后算；`supplier` 走老单「原片厂家」那条入口。"""
    for i, c in enumerate(cells, 1):
        c.setdefault("rule_id", i)
    item = QuoteItem(key="1", config=config, width_mm=Decimal(1000), height_mm=Decimal(2000), qty=1)
    led, _ = build_ledger([item], Tables(cost_cells=quote_mat.convert(cells), cost_params=quote_mat.params(PARAMS)),
                          QuoteParams(raw_supplier=supplier, brands=brands or {}), today=today)
    return led.nodes["item:1:unit_price"]


def _pane(amount):
    return round(amount * 0.03 / 0.85 / 0.97 / 0.7, 2)


# ---------------------------------------------------------------- 算的时候挑哪一格

def test_in_force_takes_the_newest_already_effective_copy() -> None:
    base = {"charge": "raw_glass", "glass": "超白", "thickness_mm": 12}
    cells = [dict(base, amount=1700), dict(base, amount=1750, valid_from="2026-11-01"),
             dict(base, amount=1800, valid_from="2026-12-10")]
    got = in_force(cells, TODAY)
    assert [c["amount"] for c in got] == [1750]
    assert [c["amount"] for c in in_force(cells, _dt.date(2026, 12, 10))] == [1800]
    assert [c["amount"] for c in in_force(cells, _dt.date(2026, 10, 1))] == [1700]   # 没写日期的一直有效
    assert in_force(cells, None) is cells                                             # 不给今天一格不筛
    plain = [dict(base, amount=1700), {"charge": "pvb", "amount": 20}]
    assert in_force(plain, TODAY) == plain


def test_quote_uses_the_chosen_supplier_and_the_dated_price() -> None:
    cells = [{"charge": "raw_glass", "glass": "超白", "thickness_mm": 12, "amount": 1700},
             {"charge": "raw_glass", "glass": "超白", "thickness_mm": 12, "supplier": "信义", "amount": 1650,
              "valid_from": "2026-11-01"}]
    assert float(_unit([dict(c) for c in cells]).value) == pytest.approx(_pane(1700), abs=0.01)
    # 2026-12-04：选品牌走流动价格表（这一单选的 > 缺省）；老单的「原片厂家」只在表里有这一家时当选的
    assert float(_unit([dict(c) for c in cells], brands={"g1": "信义"}).value) == pytest.approx(_pane(1650), abs=0.01)
    assert float(_unit([dict(c) for c in cells], supplier="信义").value) == pytest.approx(_pane(1650), abs=0.01)
    # 生效日期照旧：还没到日子的那一份不用
    early = _unit([dict(c) for c in cells], brands={"g1": "信义"}, today=_dt.date(2026, 10, 1))
    assert early.value is None and "信义" in early.missing
    other = _unit([dict(c) for c in cells], brands={"g1": "金晶"})
    assert other.value is None and "金晶" in other.missing
    assert suppliers(cells) == ["信义"]


def test_float_falls_back_to_the_unlabelled_gradient() -> None:
    cells = [{"charge": "raw_float", "length_max_m": 4, "amount": 0},
             {"charge": "raw_float", "supplier": "信义", "length_max_m": 4, "amount": 3}]
    assert [c["amount"] for c in for_supplier(cells, "raw_float", "金晶", fallback=True)] == [0]
    assert [c["amount"] for c in for_supplier(cells, "raw_float", "信义", fallback=True)] == [3]
    assert for_supplier(cells, "raw_glass", "信义") == []


# ---------------------------------------------------------------- 设置页改一格 / 再导种子

@pytest.fixture()
def conn():
    c = db.connect(":memory:")
    engine.seed_cost_model_book(c, SEED)
    yield c
    c.close()


def _cell(conn, **match):
    cells = pu.book_cells(conn, pu.cost_book_id(conn))
    hits = [c for c in cells if all(c.get(k) == v for k, v in match.items())]
    assert len(hits) == 1, hits
    return hits[0]


def test_edit_amount_keeps_history(conn) -> None:
    cell = _cell(conn, charge="raw_glass", glass="超白", thickness_mm=12)
    ok, said = pu.edit_amount(conn, cell["rule_id"], 1750, note="南玻调价")
    assert ok and said == "已把「12mm超白原片」从 1700 改成 1750。"
    after = _cell(conn, charge="raw_glass", glass="超白", thickness_mm=12)
    assert after["amount"] == 1750 and after["source"] == "edit"
    (h,) = after["history"]
    assert h["from"] == 1700 and h["to"] == 1750 and h["note"] == "南玻调价" and h["at"]
    assert "1700 改成 1750（南玻调价）" in pu.history_lines(after)[0]
    assert pu.edit_amount(conn, cell["rule_id"], 1750) == (False, "金额和原来一样，没有改。")
    assert pu.edit_amount(conn, cell["rule_id"], 0)[1] == "原片价要大于 0。"
    assert pu.edit_amount(conn, 99999, 10)[0] is False


def test_only_a_price_editor_edits(conn, monkeypatch) -> None:
    """2026-12-03 起「维护价格」（管理员 + 授权的人）才改得了，判据只在 `books.can_edit_prices`。"""
    monkeypatch.setattr("bll.pricing.books.can_edit_prices", lambda: False)
    cell = _cell(conn, charge="pvb")
    assert pu.edit_amount(conn, cell["rule_id"], 22) == (False, pu.NOT_ADMIN)
    assert pu.apply(conn, [pu.Planned(change=pu.Change(), action="update", rule_id=cell["rule_id"], new=22)]) \
        == (0, pu.NOT_ADMIN)


def test_reseeding_keeps_what_was_changed_in_the_app(conn) -> None:
    cell = _cell(conn, charge="raw_glass", glass="超白", thickness_mm=12)
    pu.edit_amount(conn, cell["rule_id"], 1750)
    cells = pu.book_cells(conn, pu.cost_book_id(conn))
    pu.apply(conn, pu.plan(cells, [pu.Change(glass="白玻", thickness_mm=8, supplier="信义", amount=1250)], today=TODAY))
    seed2 = {"version": "2027", "cells": [
        {"charge": "raw_glass", "glass": "超白", "thickness_mm": 12, "amount": 1900, "unit": "per_ton"},
        {"charge": "raw_glass", "glass": "白玻", "thickness_mm": 8, "amount": 1350, "unit": "per_ton"},
        {"charge": "pvb", "length_max_m": 8, "amount": 20, "unit": "per_layer_m2"},
        {"charge": "vacuum", "amount": 50, "unit": "per_m2"},
    ]}
    _bid, said = engine.seed_cost_model_book(conn, seed2)
    assert said == ("已刷新价目表「成本模型（自动算价）」（2027）：新加 1 格，改了 1 格，去掉了 2 格，"
                    "设置里改过或按调价单加的 2 格照留。")
    assert _cell(conn, charge="raw_glass", glass="超白", thickness_mm=12)["amount"] == 1750     # 改过的照留
    assert _cell(conn, charge="raw_glass", glass="白玻", thickness_mm=8, supplier="信义")["amount"] == 1250
    cells = pu.book_cells(conn, pu.cost_book_id(conn))
    plain8 = [c for c in cells if c.get("glass") == "白玻" and c.get("thickness_mm") == 8 and not c.get("supplier")]
    assert [c["amount"] for c in plain8] == [1350]
    assert not [c for c in cells if c.get("thickness_mm") in (10,) and c.get("glass") == "白玻"]   # 种子里删了
    _bid, said = engine.seed_cost_model_book(conn, seed2)
    assert said.startswith("已刷新") and "照留" in said


# ---------------------------------------------------------------- 一批改动

def test_plan_update_dated_new_and_delta(conn) -> None:
    cells = pu.book_cells(conn, pu.cost_book_id(conn))
    changes = [
        pu.Change(glass="超白", thickness_mm=12, amount=1720, text="12mm超白 1720"),
        pu.Change(glass="白玻", thickness_mm=8, delta=50, valid_from="2026-12-10", text="8mm白玻上调50"),
        pu.Change(glass="白玻", thickness_mm=12, supplier="金晶", amount=1280),
        pu.Change(glass="白玻", thickness_mm=19, delta=30),
        pu.Change(glass="白玻", thickness_mm=10, amount=1300),
        pu.Change(glass="白玻", thickness_mm=10, amount=1310, valid_from="明天"),
    ]
    planned = pu.plan(cells, changes, today=TODAY)
    lines = [p.line() for p in planned]
    assert lines[0] == "12mm超白原片：1700 改成 1720"
    assert lines[1] == "8mm白玻原片：1300 改成 1350（2026-12-10 起）" and planned[1].action == "dated"
    assert lines[2] == "12mm白玻原片（金晶）：新加 1280"
    assert planned[3].action == "" and "涨跌多少算不出新价" in lines[3]
    assert lines[4] == "10mm白玻原片：和现在的价一样"
    assert "认不出" in lines[5]
    n, said = pu.apply(conn, planned, note="调价单")
    assert n == 3 and said == "已改 3 格价表。"
    after = pu.book_cells(conn, pu.cost_book_id(conn))
    eight = [c for c in after if c.get("glass") == "白玻" and c.get("thickness_mm") == 8]
    assert sorted((c["amount"], pu.date_of(c)) for c in eight) == [(1300, ""), (1350, "2026-12-10")]
    assert [c["amount"] for c in in_force(eight, TODAY)] == [1300]
    assert [c["amount"] for c in in_force(eight, _dt.date(2026, 12, 10))] == [1350]
    jin = [c for c in after if c.get("supplier") == "金晶"]
    assert jin and jin[0]["source"] == "import" and jin[0]["history"][0]["to"] == 1280


def test_plan_by_rule_id(conn) -> None:
    cells = pu.book_cells(conn, pu.cost_book_id(conn))
    pvb = _cell(conn, charge="pvb")
    (p,) = pu.plan(cells, [pu.Change(rule_id=pvb["rule_id"], amount=22)], today=TODAY)
    assert p.action == "update" and p.old == 20 and p.new == 22
    (q,) = pu.plan(cells, [pu.Change(rule_id=424242, amount=22)], today=TODAY)
    assert q.action == "" and "没有编号 424242" in q.why
    (r,) = pu.plan(cells, [pu.Change(charge="pvb", amount=22)], today=TODAY)
    assert r.action == "" and "只按编号" in r.why


# ---------------------------------------------------------------- 调价单

def test_parse_text_absolute_ranges_and_deltas() -> None:
    text = ("河北南玻调价通知\n自2026年12月10日起执行：\n8mm超白 1750元/吨\n超白12厘：1780\n"
            "10-12mm白玻上调50元/吨\n15mm 下调 30 元\n联系人电话 13800000000\n")
    got = pu.notice_from_text(text, today=TODAY, known_thick=[8, 10, 12, 15, 19])
    pairs = [(c.glass, c.thickness_mm, c.amount, c.delta) for c in got.changes]
    assert ("超白", 8.0, 1750.0, None) in pairs
    assert ("超白", 12.0, 1780.0, None) in pairs
    assert ("白玻", 10.0, None, 50.0) in pairs and ("白玻", 12.0, None, 50.0) in pairs
    assert got.unread == ["15mm 下调 30 元"]                 # 没写白玻还是超白
    assert got.supplier == "河北南玻" and got.valid_from == "2026-12-10"
    assert pu.notice_date("12月5日起执行", TODAY) == "2026-12-05"
    assert pu.notice_date("12月5日发货", TODAY) == ""
    assert pu.notice_supplier("信义、金晶两家") == ""


def test_parse_grids_two_row_header() -> None:
    grids = [("Sheet1", [["厚度（mm）", "价格", ""], ["", "白玻", "超白"], ["8", "1300", "1700"],
                         ["12mm", "1350", "+50"], ["合计", "", ""]])]
    got = pu.parse_grids(grids)
    pairs = [(c.glass, c.thickness_mm, c.amount, c.delta) for c in got.changes]
    assert pairs == [("白玻", 8.0, 1300.0, None), ("超白", 8.0, 1700.0, None), ("白玻", 12.0, 1350.0, None),
                     ("超白", 12.0, None, 50.0)]


def test_read_notice_from_an_excel_file(tmp_path) -> None:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(["信义玻璃 2026年12月10日起调价"])
    ws.append(["厚度", "白玻", "超白"])
    ws.append([10, 1320, 2150])
    p = tmp_path / "调价单.xlsx"
    wb.save(str(p))
    got, why = pu.read_notice(p, today=TODAY)
    assert why == ""
    assert [(c.glass, c.thickness_mm, c.amount) for c in got.changes] == [("白玻", 10.0, 1320.0), ("超白", 10.0, 2150.0)]
    assert got.supplier == "信义" and got.valid_from == "2026-12-10"
    changes = pu.with_defaults(got.changes, supplier=got.supplier, valid_from=got.valid_from)
    assert {c.supplier for c in changes} == {"信义"} and {c.valid_from for c in changes} == {"2026-12-10"}


def test_cell_name_carries_the_date() -> None:
    assert "2026-12-10起" in engine._cost_cell_name({"charge": "raw_glass", "glass": "超白", "thickness_mm": 12,
                                                      "valid_from": "2026-12-10"})
    assert json.dumps(pu.Change().__dict__)   # 能整份交给界面 / 网页


# ---------------------------------------------------------------- 明言AI：看成本价表、按调价通知改

def test_ai_lists_and_updates_the_brand_table(conn, monkeypatch) -> None:
    """2026-12-04：原片价在流动价格表里——明言AI 用 brand_prices 看、cost_price_update 改到那张表上；加工费仍是 cost_cells。"""
    from bll.ai import biz_tools
    from bll.pricing import brand_table as bt
    from tests import quote_mat

    monkeypatch.setattr(biz_tools, "_admin_ok", lambda: True)
    monkeypatch.setattr(biz_tools, "_today", lambda: TODAY)
    monkeypatch.setattr(bt, "_today", lambda: TODAY)
    monkeypatch.setattr("bll.auth.service.can_admin", lambda cfg=None: True)
    quote_mat.insert_into_db(conn, [dict(c) for c in SEED["cells"] if c["charge"] == "raw_glass"])
    got = json.loads(biz_tools.brand_prices(conn, {}))
    assert [b["类别"] for b in got["流动价格表"]] == ["12超白", "8白玻", "10白玻", "12白玻"]
    assert json.loads(biz_tools.cost_cells(conn, {"charge": "raw_glass"}))["共"] == 0, "原片不在加工费里"
    args = {"changes": [{"glass": "超白", "thickness_mm": 12, "amount": 1760, "text": "12mm超白 1760"},
                        {"glass": "普白", "thickness_mm": 8, "supplier": "信义", "amount": 1240,
                         "valid_from": "2026-12-20"}],
            "note": "测试通知"}
    told = biz_tools.brief_cost_price_update(conn, args)       # 确认卡上那一句与逐处几行（同 handler 的 `_cost_plan`）
    assert told.said == "按「测试通知」改 2 处价：流动价格表 2 行。" and told.unit == "处"
    assert told.lines == ("12超白 某厂：1700 改成 1760", "8白玻 信义：新加 1240（2026-12-20 起）")
    said = biz_tools.cost_price_update(conn, args)
    assert said.startswith("已改流动价格表 2 行。")
    rows = bt.rows(conn)
    ultra = next(r for r in rows if r.get("charge") == "mat_price" and r.get("brand") == "某厂"
                 and r["amount"] == 1760)
    assert ultra["history"][-1]["note"] == "测试通知"
    xinyi = sorted((r.get("valid_from") or "", r["amount"]) for r in rows if r.get("brand") == "信义")
    assert xinyi == [("", None), ("2026-12-20", 1240)], "以后才生效的新一家：今天先没价，到那天起 1240"
    assert "不是数" in biz_tools.cost_price_update(conn, {"changes": [{"glass": "超白", "thickness_mm": "厚"}]})


def test_ai_cost_tools_need_price_edit(conn, monkeypatch) -> None:
    from bll.ai import biz_tools, tools

    monkeypatch.setattr(biz_tools, "_admin_ok", lambda: False)
    assert biz_tools.cost_cells(conn, {}) == pu.NOT_ADMIN
    assert biz_tools.cost_price_update(conn, {"changes": [{"rule_id": 1, "amount": 5}]}) == pu.NOT_ADMIN + "没有改。"
    specs = tools.TOOLS
    assert specs["cost_cells"].requires_cap == specs["cost_price_update"].requires_cap == "price.edit"
    assert specs["price_rows_delete"].requires_cap == "price.edit"
    assert not (specs["cost_cells"].requires_admin or specs["cost_price_update"].requires_admin)
    assert not specs["cost_price_update"].readonly
    assert tools.group_of("cost_price_update") == "pricing"
