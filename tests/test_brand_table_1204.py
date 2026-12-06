"""流动价格表的读写（2026-12-04 报价改版，`bll/pricing/brand_table.py`）与它和老客户端并存的口径。

锁的事：
- 加一类 / 加一个品牌（价可空）/ 改价（记历史，以后的日期另加一份）/ 「其他」包含谁 / 单列出来 / 并回其他 / 缺省 / 改名 / 删除 / 上移下移；
- 同一类里品牌名唯一（含「其他」的成员）；只给有「维护价格」的人；
- 每一行都带 `source`；再导成本模型种子不碰这张表（1.27.0 的种子合并见到没 source 的带 charge 行会删，带了就不删）；
- 本厂参数：新四格存在 `params_ext`，1.27.0 那样只换 `params` 的保存抹不掉它们；新客户端存的时候利润系数表原样带过去；
- `flat_rows` 照图上的样子：类别只写在第一行，「其他」展开时成员一行一行、价写「同其他」。
"""

from __future__ import annotations

import datetime as _dt
import json

import pytest

from bll.pricing import brand_table as bt
from bll.pricing import company_params as cp
from bll.pricing import engine
from bll.store import db

TODAY = _dt.date(2026, 12, 4)


@pytest.fixture
def conn(monkeypatch):
    monkeypatch.setattr("bll.auth.service.can_admin", lambda cfg=None: True)
    monkeypatch.setattr(bt, "_today", lambda: TODAY)
    c = db.connect(":memory:")
    yield c
    c.close()


def _cat(conn, name="19超白"):
    rid, said = bt.add_category(conn, "raw_glass", name, glass="超白", thickness_min=19, thickness_max=19)
    assert rid is not None, said
    return next(r["cat"] for r in bt.rows(conn) if r["rule_id"] == rid)


def _brand(conn, cat, brand):
    return next(r for r in bt.rows(conn) if r.get("charge") == "mat_price" and str(r.get("cat")) == cat
                and r.get("brand") == brand and not r.get("valid_from"))


def test_categories_and_brands_with_blank_prices(conn):
    cat = _cat(conn)
    assert bt.add_category(conn, "raw_glass", "19超白", glass="超白", thickness_min=19, thickness_max=19)[1] == \
        "已经有「19超白」这一类了。"
    assert bt.add_category(conn, "raw_glass", "x", glass="超白")[1] == "原片要写厚度下限和上限。"
    assert bt.add_category(conn, "nope", "x")[1] == "没有这一种材料。"
    assert bt.add_brand(conn, cat, "金晶", 1700)[1] == "已在「19超白」里加「金晶」。"
    assert bt.add_brand(conn, cat, "奥华")[0] is not None                     # 价可以先空着
    assert bt.add_brand(conn, cat, "其他", 1600, members=["咸宁", "奥华"])[0] is None, "奥华已经单列着"
    rid, _ = bt.add_brand(conn, cat, "其他", 1600, members=["咸宁"])
    assert bt.add_brand(conn, cat, "咸宁")[1] == "「19超白」里已经有「咸宁」了。"
    assert bt.add_brand(conn, cat, "x", "贵")[1] == "价格要是数。"
    assert all(r.get("source") for r in bt.rows(conn)), "每一行都要带 source（老客户端的种子合并靠它留下）"
    flat = bt.flat_rows(bt.table(conn, TODAY), expanded={rid})
    assert [r["cells"][1:4] for r in flat] == [("19超白", "金晶", "1700"), ("", "奥华", "未提供"),
                                               ("", "其他", "1600"), ("", "　咸宁", "同其他")]


def test_price_edits_keep_history_and_future_dates_add_a_copy(conn):
    cat = _cat(conn)
    rid, _ = bt.add_brand(conn, cat, "金晶", 1700)
    assert bt.edit_price(conn, rid, 1750, note="调价")[1] == "已把「19超白 金晶」从 1700 改成 1750。"
    assert bt.edit_price(conn, rid, 1750) == (False, bt.UNCHANGED)
    assert bt.edit_price(conn, rid, 1800, valid_from="2026-12-20")[1] == "已记下「19超白 金晶」2026-12-20 起 1800。"
    blk = bt.table(conn, TODAY)[0]
    line = blk.brands[0]
    assert line.amount == 1750 and line.later == [("2026-12-20", 1800)]
    assert any("1700 改成 1750" in h for h in line.history)
    assert bt.table(conn, _dt.date(2026, 12, 20))[0].brands[0].amount == 1800
    assert bt.edit_price(conn, rid, 1, valid_from="明天")[0] is False


def test_split_out_merge_back_default_rename_move_and_delete(conn):
    cat = _cat(conn)
    bt.add_brand(conn, cat, "金晶", 1700)
    other, _ = bt.add_brand(conn, cat, "其他", 1600, members=["奥华", "咸宁"])
    assert bt.set_default(conn, cat, "奥华")[1] == "「19超白」缺省用「奥华」。"   # 成员也能当缺省
    new, said = bt.split_out(conn, other, "奥华", 1650)
    assert new is not None and said == "已把「奥华」从「其他」里单列出来。"
    assert bt.B.members(_brand(conn, cat, "其他")) == ["咸宁"] and _brand(conn, cat, "奥华")["amount"] == 1650
    assert bt.merge_back(conn, new)[1] == "已把「奥华」并回「其他」。"
    assert bt.B.members(_brand(conn, cat, "其他")) == ["咸宁", "奥华"]
    assert bt.merge_back(conn, other)[0] is False
    jin = _brand(conn, cat, "金晶")["rule_id"]
    assert bt.rename_brand(conn, jin, "山东金晶")[1] == "已把「金晶」改名「山东金晶」。"
    assert bt.rename_brand(conn, jin, "咸宁")[0] is False, "和「其他」的成员重名"
    assert bt.move(conn, other, -1)[0] is True
    assert [b.brand for b in bt.table(conn, TODAY)[0].brands] == ["其他", "山东金晶"]
    assert bt.set_members(conn, other, ["山东金晶"])[0] is False, "已经单列着的不能再算进「其他」"
    assert bt.delete_brand(conn, jin)[1] == "已删「山东金晶」。"
    assert bt.delete_category(conn, cat)[1] == "已删「19超白」。" and bt.rows(conn) == []


def test_a_notice_that_singles_out_a_member_later_keeps_todays_price_until_that_day(conn):
    """调价单说「奥华 12-15 起下调 30」，而奥华在「其他」里：今天起单列出来、价照「其他」现在的，
    12-15 起才是新价（2026-12-06 价目表维护真模型试跑照出：原先当场按新价单列、日期丢了）。"""
    from bll.pricing.price_updates import Change
    cat = _cat(conn)
    bt.add_brand(conn, cat, "金晶", 1700)
    other, _ = bt.add_brand(conn, cat, "其他", 1650, members=["奥华", "咸宁"])
    later = [Change(glass="超白", thickness_mm=19, supplier="奥华", delta=-30, valid_from="2026-12-15", text="奥华下调 30")]
    planned = bt.plan_notice(bt.rows(conn), later, today=TODAY)
    assert [(p.action, p.old, p.new, p.valid_from) for p in planned] == [("split", 1650, 1620, "2026-12-15")]
    assert planned[0].line() == "19超白 奥华：从「其他」单列出来，1620（2026-12-15 起）"
    assert bt.apply_notice(conn, planned) == (1, "已改流动价格表 1 行。")
    today = {b.brand: b for b in bt.table(conn, TODAY)[0].brands}
    assert today["奥华"].amount == 1650 and today["奥华"].later == [("2026-12-15", 1620)]
    assert bt.table(conn, _dt.date(2026, 12, 15))[0].brands[[b.brand for b in today.values()].index("奥华")].amount == 1620
    # 没写日期（或日期不晚于今天）的照旧当场按新价单列
    now = [Change(glass="超白", thickness_mm=19, supplier="咸宁", amount=1600, text="咸宁 1600")]
    assert bt.apply_notice(conn, bt.plan_notice(bt.rows(conn), now, today=TODAY))[0] == 1
    assert {b.brand: b.amount for b in bt.table(conn, TODAY)[0].brands}["咸宁"] == 1600


def test_only_price_editors_can_write(conn, monkeypatch):
    cat = _cat(conn)
    monkeypatch.setattr("bll.auth.service.can_admin", lambda cfg=None: False)
    monkeypatch.setattr("bll.auth.service.current_identity", lambda cfg=None: None)
    assert bt.add_brand(conn, cat, "金晶", 1700) == (None, bt.NOT_ALLOWED)
    assert bt.add_category(conn, "sealant", "结构胶") == (None, bt.NOT_ALLOWED)


def test_reseeding_the_cost_book_leaves_the_brand_table_alone(conn):
    engine.seed_cost_model_book(conn, {"version": "2026", "cells": [
        {"charge": "insulate", "spacer_mm": 12, "length_max_m": 6, "amount": 40, "unit": "per_m2"}]})
    cat = _cat(conn)
    bt.add_brand(conn, cat, "金晶", 1700)
    before = bt.rows(conn)
    _bid, said = engine.seed_cost_model_book(conn, {"version": "2027", "cells": [
        {"charge": "insulate", "spacer_mm": 12, "length_max_m": 6, "amount": 42, "unit": "per_m2"}]})
    assert "照留" not in said and bt.rows(conn) == before


def test_the_old_seed_merge_keeps_rows_that_carry_a_source(conn):
    """1.27.0 的 `merge_seed` 只留「有历史 / 记着来历 / 带日期」的带 charge 行——流动价格表的每一行都带 source。"""
    from bll.pricing.price_updates import _kept_by_app

    cat = _cat(conn)
    bt.add_brand(conn, cat, "金晶")
    assert all(_kept_by_app(r) for r in bt.rows(conn))


def test_params_ext_survives_an_old_client_save_and_profit_is_carried(conn, monkeypatch):
    monkeypatch.setattr("bll.pricing.books.can_edit_prices", lambda: True)
    assert cp.save(conn, {"cost_model": {"profit": [{"thickness_min": 5, "thickness_max": 19, "factor": 0.7}]}})[0]
    assert cp.save(conn, {"cost_model": {"profit_default": "0.65", "thin_as_mm": "8", "film_splice_over_mm": "2600",
                                         "unnamed_glass": "白玻"}})[0]
    row = conn.execute("SELECT id, condition_json FROM price_rules WHERE name = ?", (cp.ROW_NAME,)).fetchone()
    cond = json.loads(row["condition_json"])
    assert cond["params_ext"]["cost_model"]["profit_default"] == 0.65
    assert len(cond["params"]["cost_model"]["profit"]) == 1, "新客户端存的时候利润系数表原样带过去"
    # 1.27.0 那样只换 params 再存一遍：params_ext 留得住
    cond["params"] = {"cost_model": {"yield_rate_default": 0.82}}
    conn.execute("UPDATE price_rules SET condition_json = ? WHERE id = ?", (json.dumps(cond), row["id"]))
    conn.commit()
    got = cp.stored(conn)["cost_model"]
    assert got["profit_default"] == 0.65 and got["unnamed_glass"] == "白玻" and got["film_splice_over_mm"] == 2600
    assert got["yield_rate_default"] == 0.82


def test_seed_spec_builds_the_users_sheet_with_blank_prices(conn):
    spec = [{"kind": "raw_glass", "name": "19超白", "glass": "超白", "thickness_min": 19, "thickness_max": 19,
             "brands": ["金晶", "奥华", "咸宁"]},
            {"kind": "pvb", "name": "胶片PVB", "brands": ["国产", "进口杜邦", "进口佳士福"]},
            {"kind": "sgp", "name": "胶片SGP", "brands": ["群安普通", "群安高透", "进口", "金福", "其他"]}]
    made, said = bt.seed(conn, spec)
    assert made == 3 and said == "建了 3 类。"
    assert bt.seed(conn, spec)[0] == 0, "已经有同名的类别不重复建"
    prices = [r for r in bt.rows(conn) if r.get("charge") == "mat_price"]
    assert len(prices) == 11 and all(r["amount"] is None for r in prices)
    assert all(not r.get("default") for r in bt.rows(conn) if r.get("charge") == "mat_cat")


def test_the_seed_tool_lists_first_and_writes_only_with_apply(conn, monkeypatch):
    from tools import seed_brand_table as tool

    monkeypatch.setattr("bll.pricing.books.can_edit_prices", lambda: True)
    lines, params = tool.plan(conn)
    assert lines[0] == "新建「8mm-12mm超白」（原片）：金晶、其他" and bt.rows(conn) == [], "列计划不写库"
    assert params == tool.PARAM_DEFAULTS and any("缺省利润系数没填" in x for x in lines)
    said = tool.apply(conn, params, "0.7")
    assert said[0] == "建了 9 类。" and said[1].startswith(cp.SAVED)
    got = cp.stored(conn)["cost_model"]
    assert got["thin_as_mm"] == 8 and got["film_splice_over_mm"] == 2400 and got["profit_default"] == 0.7
    lines, params = tool.plan(conn)
    assert params == {} and all("不动" in x for x in lines), lines
