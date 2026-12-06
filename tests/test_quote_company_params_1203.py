"""报价的价钱工厂自己改：系数按公司存进公司库、加新的一格、「维护价格」权限、价表上没有的档往上靠、带料 SGP（2026-12-03）。

用户 2026-12-03：「三处不行的地方都需要行，工厂不能自己改不了各种价格。」拍板：缺的档缺省往上靠一档、带料 SGP 照另议、
谁能改是「管理员 + 授权的人」。同一笔的程序修补也锁在这里：编号那一列里的「2孔3夹」「R10767.44」、明言AI 照规格试算、
价目表挂着已经不在的客户不写「通用」。
"""

from __future__ import annotations

import json
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.auth.service import Identity  # noqa: E402
from bll.pricing import books, company_params as cp, engine, price_updates as pu  # noqa: E402
from bll.quote_core.build import build_ledger  # noqa: E402
from bll.quote_core.model import QuoteItem, QuoteParams, Tables  # noqa: E402
from bll.store import db  # noqa: E402
from tests import quote_mat  # noqa: E402

SEED = {"version": "2026", "cells": [
    {"charge": "raw_glass", "glass": "超白", "thickness_mm": 6, "amount": 1700, "unit": "per_ton"},
    {"charge": "insulate", "spacer_mm": 15, "length_max_m": 6, "amount": 45, "unit": "per_m2"},
    {"charge": "insulate", "spacer_mm": 18, "length_max_m": 6, "amount": 50, "unit": "per_m2"},
]}


@pytest.fixture()
def conn():
    c = db.connect(":memory:")
    engine.seed_cost_model_book(c, SEED)
    # 2026-12-04：原片价在流动价格表里；6mm 照薄玻璃那道阀门按 8mm 算，所以这一格是 8mm
    quote_mat.insert_into_db(c, [{"charge": "raw_glass", "glass": "超白", "thickness_mm": 8, "amount": 1700}])
    yield c
    c.close()


def _editor(monkeypatch, yes: bool = True):
    monkeypatch.setattr("bll.pricing.books.can_edit_prices", lambda: yes)


def _unit(conn, config="6超白钢化+16A+6超白钢化"):
    tables = engine.load_tables(conn)
    item = QuoteItem(key="1", config=config, width_mm=Decimal(1000), height_mm=Decimal(2000), qty=1)
    led, _ = build_ledger([item], tables, engine.load_quote_params(conn=conn))
    return led.nodes["item:1:unit_price"]


# ---------------------------------------------------------------- 系数按公司

def test_company_params_override_this_computer_and_record_who_changed_what(conn, monkeypatch):
    _editor(monkeypatch)
    before = _unit(conn)
    assert before.value is not None                       # 测试照锦绣前程那一套系数（conftest），16A 往上靠 18A
    assert "按 18A" in before.note
    eff = cp.effective(conn)
    assert eff["cost_model"]["_where"] == "pricing.yaml cost_model" and not cp.stored(conn)
    vals = cp.form_values(conn)
    vals["cost_model"]["profit_default"] = "0.5"
    vals["cost_model"]["tier_round"] = "none"
    ok, said = cp.save(conn, vals)
    assert ok and "缺省利润系数" in said and "价表缺档时" in said
    assert cp.effective(conn)["cost_model"]["_where"] == "公司库 成本模型系数"
    after = _unit(conn)
    assert after.value is None and "16A" in (after.missing or "")       # 这家改成不靠档：算不出
    after = _unit(conn, config="6超白钢化+15A+6超白钢化")
    assert after.value is not None                                     # 缺省利润系数换成 0.5，单价跟着变
    assert cp.save(conn, vals) == (False, cp.UNCHANGED)
    hist = cp.history_lines(conn)
    assert len(hist) == 1 and "缺省利润系数" in hist[0]
    # 那一行不是价表格子：读格子、刷种子都不碰它
    assert all(c.get("charge") for c in pu.book_cells(conn, pu.cost_book_id(conn)))
    _bid, said = engine.seed_cost_model_book(conn, SEED)
    assert "照留" not in said
    assert cp.stored(conn)["cost_model"]["tier_round"] == "none"


def test_saving_params_needs_price_edit_and_is_checked_first(conn, monkeypatch):
    _editor(monkeypatch, False)
    assert cp.save(conn, {"cost_model": {"yield_rate_default": "0.8"}}) == (False, books.NO_PRICE_EDIT)
    _editor(monkeypatch)
    ok, said = cp.save(conn, {"cost_model": {"yield_rate_default": "八成"}})
    assert not ok and "取材率" in said and "数" in said
    ok, said = cp.save(conn, {"cost_model": {"yield_rate_min": "0.9", "yield_rate_max": "0.8"}})
    assert not ok and "下限" in said
    ok, said = cp.save(conn, {"cost_model": {"profit": [{"factor": "1.5"}]}})
    assert not ok and "利润系数第 1 行" in said
    ok, said = cp.save(conn, {"quote": {"max_discount_percent": "120"}})
    assert not ok and "让价上限" in said
    assert not cp.stored(conn)


def test_quote_settings_are_editable_and_win_over_the_server_profile(conn, monkeypatch):
    _editor(monkeypatch)
    monkeypatch.setattr("bll.company.quote_settings", lambda prof=None: {"min_area_m2": 0.3})
    assert engine.load_quote_params(conn=conn).min_area_m2 == Decimal("0.3")
    assert cp.save(conn, {"quote": {"min_area_m2": "0.5", "start_price": "300"}})[0]
    got = engine.load_quote_params(conn=conn)
    assert got.min_area_m2 == Decimal("0.5") and got.start_price == Decimal("300")


def test_a_new_company_without_any_cost_book_can_save_params(monkeypatch):
    _editor(monkeypatch)
    c = db.connect(":memory:")
    try:
        assert pu.cost_book_id(c) is None
        assert cp.save(c, {"cost_model": {"yield_rate_default": "0.82"}})[0]
        assert pu.cost_book_id(c) is not None and cp.stored(c)["cost_model"]["yield_rate_default"] == 0.82
    finally:
        c.close()


def test_the_shipped_template_carries_no_factory_numbers():
    import yaml

    tpl = yaml.safe_load((ROOT / "config" / "pricing.example.yaml").read_text(encoding="utf-8"))
    cm = tpl["cost_model"]
    assert "profit" not in cm and cm["tier_round"] == "up"
    for key in ("breakage_rate", "yield_rate_default", "yield_rate_min", "yield_rate_max", "coating_markup_divisor",
                "max_width_mm", "max_length_mm", "profit_default"):
        assert cm[key] is None, key
    # 2026-12-04 三道阀门与「没写颜色按」是行业通用的缺省（用户原话里的数），不是哪一家的
    assert (cm["thin_as_mm"], cm["thick_manual_above_mm"], cm["film_splice_over_mm"], cm["unnamed_glass"]) == (
        8, 19, 2400, "超白")


def test_missing_breakage_rate_is_said_not_assumed():
    cells = [{"charge": "raw_glass", "glass": "超白", "thickness_mm": 6, "amount": 1700, "rule_id": 1}]
    params = {"enabled": True, "yield_rate_default": 0.85,
              "profit": [{"thickness_min": 5, "thickness_max": 19, "length_max_mm": 6000, "factor": 0.7}]}
    item = QuoteItem(key="1", config="6超白钢化", width_mm=Decimal(1000), height_mm=Decimal(1000), qty=1)
    led, _ = build_ledger([item], Tables(cost_cells=cells, cost_params=params), QuoteParams())
    assert led.nodes["item:1"].value is None and "破损率" in led.nodes["item:1"].missing


# ---------------------------------------------------------------- 加一格

def test_adding_a_cell_fills_a_missing_tier(conn, monkeypatch):
    _editor(monkeypatch)
    rid, said = pu.add_cell(conn, "insulate", {"spacer_mm": "16", "length_max_m": "6"}, "48")
    assert rid is not None and "中空 16A" in said and "48" in said
    unit = _unit(conn)
    assert unit.value is not None and "按 18A" not in (unit.note or "")   # 有了 16A 就照 16A
    cell = next(c for c in pu.book_cells(conn, pu.cost_book_id(conn)) if c["rule_id"] == rid)
    assert cell["source"] == pu.SOURCE_EDIT and cell["history"][-1]["note"] == "新加"
    rid2, said = pu.add_cell(conn, "insulate", {"spacer_mm": 16, "length_max_m": 6}, 49)
    assert rid2 is None and f"编号 {rid}" in said                           # 一样的一格不加两遍
    assert pu.add_cell(conn, "insulate", {"spacer_mm": "宽"}, 48)[1] == "「间隔条mm」要是数。"
    assert pu.add_cell(conn, "insulate", {"length_min_m": 9, "length_max_m": 6}, 48)[0] is None
    assert pu.add_cell(conn, "no_such", {}, 1) == (None, "没有这一类价表格子。")
    _editor(monkeypatch, False)
    assert pu.add_cell(conn, "insulate", {"spacer_mm": 17}, 48) == (None, pu.NOT_ADMIN)


def test_supplied_sgp_is_another_cell_class_and_otherwise_unpriced(conn, monkeypatch):
    _editor(monkeypatch)
    pu.add_cell(conn, "supplied_temper", {"glass": "超白", "thickness_mm": 8}, 60)     # 6mm 按 8mm 算
    item = QuoteItem(key="1", config="6超白钢化+1.52SGP+6超白钢化", width_mm=Decimal(1000), height_mm=Decimal(2000),
                     qty=1, remark="带料")
    led, _ = build_ledger([item], engine.load_tables(conn), engine.load_quote_params(conn=conn))
    assert led.nodes["item:1"].value is None and "带料 SGP" in led.nodes["item:1"].missing
    pu.add_cell(conn, "supplied_sgp", {"origin": "国产", "film_mm": 1.52, "length_max_m": 6, "width_max_m": 2.44}, 200)
    led, _ = build_ledger([item], engine.load_tables(conn), engine.load_quote_params(conn=conn))
    assert led.nodes["item:1"].value is not None


def test_cell_labels_use_chinese_names(conn):
    labels = [pu.label_of(c) for c in pu.book_cells(conn, pu.cost_book_id(conn))]
    assert any(x.startswith("中空 ") for x in labels) and not any(x.startswith("insulate") for x in labels)


# ---------------------------------------------------------------- 维护价格

def _who(*granted, membership="pro"):
    return Identity("czxx", membership, "cloud", "jxqc", caps=tuple(granted))


def test_price_edit_goes_to_admins_and_granted_people_who_see_prices(monkeypatch):
    from bll.auth import caps, service

    monkeypatch.setattr(service, "can_admin", lambda cfg=None: False)
    for who, want in ((_who(caps.PRICE_EDIT), True), (_who(), False), (_who(caps.PRICE_EDIT, membership="basic"), False)):
        monkeypatch.setattr(service, "current_identity", lambda cfg=None, w=who: w)
        assert books.can_edit_prices() is want
    monkeypatch.setattr(service, "can_admin", lambda cfg=None: True)
    monkeypatch.setattr(service, "current_identity", lambda cfg=None: _who())
    assert books.can_edit_prices() is True
    assert caps.CAP_LABELS[caps.PRICE_EDIT] == "维护价格" and caps.PRICE_EDIT in caps.CAPS


def test_the_ai_price_tools_follow_price_edit(monkeypatch):
    from bll.ai import tools
    from bll.ai.chat_service import TurnState, _denial

    for name in ("cost_cells", "cost_price_update", "price_rows_delete"):
        assert tools.TOOLS[name].requires_cap == "price.edit" and not tools.TOOLS[name].requires_admin
    _editor(monkeypatch, False)
    names = {s["function"]["name"] for s in tools.tool_schemas("normal")}
    assert "cost_cells" not in names
    said, advice = _denial(tools.TOOLS["cost_price_update"], TurnState(session_id=1, messages=[]))
    assert said == "这个账号没有「维护价格」权限，「改价」做不了，价钱没有动。"
    assert "skill_propose" not in said + advice and "cost_price_update" in advice
    _editor(monkeypatch, True)
    assert _denial(tools.TOOLS["cost_cells"], TurnState(session_id=1, messages=[])) == ("", "")


# ---------------------------------------------------------------- 程序修补

def test_holes_clamps_and_radius_written_in_the_glass_number_are_read():
    rows = [dict(id=1, seq=1, glass_no="2孔3夹", product_config="19mm超白钢化", width_mm=1087, height_mm=3080, qty=2),
            dict(id=2, seq=2, glass_no="R10767.44", product_config="19mm超白弯钢化", width_mm=1609, height_mm=3130, qty=1),
            dict(id=3, seq=3, glass_no="BL-503", product_config="12超白+16Ar+12钢化", width_mm=1, height_mm=1, qty=1)]
    a, b, c = engine.items_from_lines(rows)
    assert (a.holes, a.clamps, a.status["clamp_kind"]) == (2, 3, "程序推")
    assert b.bend_radius == Decimal("10767.44")
    assert (c.holes, c.clamps, c.bend_radius) == (None, None, None)


def test_quote_from_order_keeps_what_the_glass_number_said():
    from bll.quote import service

    c = db.connect(":memory:")
    try:
        oid = int(c.execute("INSERT INTO orders(customer, project_name, status) VALUES('甲', '项目', 'collecting')").lastrowid)
        mid = int(c.execute("INSERT INTO material_lists(order_id, has_price) VALUES(?, 0)", (oid,)).lastrowid)
        c.execute("INSERT INTO material_lines(material_list_id, seq, glass_no, product_config, width_mm, height_mm, qty)"
                  " VALUES(?, 1, '2孔3夹', '19mm超白钢化', 1087, 3080, 2)", (mid,))
        c.commit()
        doc = service.new_from_order(c, oid)
        it = doc.items[0]
        assert it.clamps == 3 and it.status["clamp_kind"] == "程序推" and it.status["width"] == "原件"
    finally:
        c.close()


def test_the_ai_prices_a_spec_typed_in_chat(conn, monkeypatch):
    from bll.ai import biz_tools

    monkeypatch.setattr(biz_tools, "_price_allowed", lambda: "")
    got = json.loads(biz_tools.quote_from_text(conn, {"text": "6超白钢化+16A+6超白钢化 1000×2000 1片"}))
    row = got["明细"][0]
    assert got["条数"] == 1 and row["小计元"] != "未提供" and "按 18A" in row.get("说明", "")
    assert got["存没存"].startswith("没有存")
    assert biz_tools.quote_from_text(conn, {"text": ""}) == "没给规格，没有算。"
    monkeypatch.setattr(biz_tools, "_price_allowed", lambda: "看不到价")
    assert biz_tools.quote_from_text(conn, {"text": "x"}) == "看不到价"


def test_a_book_whose_customer_is_gone_is_not_called_general():
    c = db.connect(":memory:")
    try:
        c.execute("INSERT INTO price_books(name, customer_id, enabled) VALUES('甲·合同', 999, 1)")
        c.execute("INSERT INTO price_books(name, enabled) VALUES('价目表 1', 1)")
        c.commit()
        labels = [r["label"] for r in books.list_books(c, admin=False)]
        assert labels == ["甲·合同（客户档案里没有了）", "价目表 1（通用）"]
    finally:
        c.close()


def test_the_params_row_is_never_a_markup_rule_nor_listed(conn, monkeypatch):
    """「成本模型系数」那一行没有 charge，但它也不是加价规则：报价不拿它当规则、规则表上不摆它。"""
    _editor(monkeypatch)
    ok, said = cp.save(conn, {"cost_model": {"yield_rate_default": 0.82}})
    assert ok, said
    book = cp._cost_book(conn)                               # noqa: SLF001
    assert any(cp.is_params_row(dict(r)) for r in conn.execute("SELECT * FROM price_rules"))
    assert all(not cp.is_params_row(r) for r in engine._rules(conn, book))   # noqa: SLF001
    import datetime as _dt

    from bll.pricing import agreed

    # 「加工费」那张表（`books.cost_rows`）与约定价页（`agreed.snapshot`）都不摆它（`books.list_rules` 2026-12-06 随老面板删了）
    assert all(r["name"] != cp.ROW_NAME for r in books.cost_rows(conn, book, today=_dt.date(2026, 12, 6)))
    assert all(r["name"] != cp.ROW_NAME for rows in agreed.snapshot(conn).rules.values() for r in rows)
