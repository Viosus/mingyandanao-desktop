"""同一客户几单的返利汇总（2026-12-13 用户：「用户要求能在明言AI里面汇总几个订单的返利，逻辑在于同一客户多订单。」）。

`bll/rebate_summary.py` 把几单「返利明细」页签上那几张返利审批表（`bll/rebate_form.py`）合起来；明言AI 的 `rebate_summary`
（只读）与 `rebate_summary_file`（出一份 xlsx 放进对话、不登记进库）。临时 SQLite，零联网。
"""

from __future__ import annotations

import json
from decimal import Decimal
from types import SimpleNamespace

import pytest

from bll import rebate_form as rf
from bll import rebate_summary as rs


@pytest.fixture
def conn(tmp_path, monkeypatch):
    from bll.store import db

    monkeypatch.setattr(rf, "price_ok", lambda: True)
    monkeypatch.setattr(rf, "_min_area", lambda: None)
    c = db.connect(str(tmp_path / "rebate.db"))
    yield c
    c.close()


def _order(conn, no, customer, *, day="2026-12-01", rows=(), project="某项目") -> int:
    oid = int(conn.execute("INSERT INTO orders(order_no, customer, project_name, order_date) VALUES(?,?,?,?)",
                           (no, customer, project, day)).lastrowid)
    conn.commit()
    if rows:
        rf.save(conn, oid, rf.Rebate(order_id=oid, customer=customer, project=project,
                                     rows=[rf.Row(*r) for r in rows]))
    return oid


A = ("8mm超白钢化", "1000", "2000", "1", "500", "100")        # 2 ㎡ × 100 = 200
B = ("8mm超白钢化", "1000", "1000", "2", "500", "100")        # 2 ㎡ × 100 = 200
C = ("12mm超白钢化", "500", "1000", "1", "600", "50")         # 0.5 ㎡ × 50 = 25
NO_REBATE = ("6mm白玻", "1000", "1000", "1", "300", "")


def test_one_customers_orders_add_up_and_merge_by_product(conn):
    _order(conn, "JX261201001", "某某玻璃有限公司", day="2026-12-01", rows=[A, C])
    _order(conn, "JX261202001", "某某玻璃有限公司", day="2026-12-02", rows=[B])
    _order(conn, "JX261203001", "另一家有限公司", rows=[A])           # 别家的不算
    got = rs.summarize(conn, customer="某某玻璃有限公司")
    assert [o.order_no for o in got.orders] == ["JX261202001", "JX261201001"]       # 最近的在前
    assert got.total == Decimal("425") and got.counted == 2
    assert got.area == Decimal("4.5")
    merged = {(p["product"], p["rebate_price"]): p for p in got.products}
    assert merged[("8mm超白钢化", "100")]["total"] == Decimal("400")
    assert merged[("8mm超白钢化", "100")]["orders"] == ["JX261202001", "JX261201001"]
    assert merged[("12mm超白钢化", "50")]["total"] == Decimal("25")


def test_an_order_missing_a_rebate_price_is_named_and_not_added(conn):
    _order(conn, "JX261201001", "某某玻璃有限公司", rows=[A])
    _order(conn, "JX261202001", "某某玻璃有限公司", day="2026-12-02", rows=[B, NO_REBATE])
    got = rs.summarize(conn, customer="某某玻璃有限公司")
    assert got.total == Decimal("200") and got.counted == 1
    skipped = got.skipped
    assert [o.order_no for o in skipped] == ["JX261202001"]
    assert skipped[0].why_not_counted() == "1 行没填返利单价"
    data = rs.to_json(got)
    assert data["返利总计（算得出的几单相加）"] == "200.00"
    assert data["每一单"][0]["没算进合计"] == "1 行没填返利单价" and data["每一单"][0]["返利总计"] == "未提供"
    assert "另 1 单算不出" in rs.said_of(got)


def test_an_alias_finds_the_customer_and_an_unknown_name_lists_near_ones(conn):
    _order(conn, "JX261201001", "某某玻璃有限公司", rows=[A])
    conn.execute("INSERT INTO customers(name, short_name, aliases_json) VALUES(?,?,?)",
                 ("某某玻璃有限公司", "某某", json.dumps(["某某玻璃"], ensure_ascii=False)))
    conn.commit()
    assert rs.summarize(conn, customer="某某玻璃").total == Decimal("200")
    miss = rs.summarize(conn, customer="玻璃")
    assert not miss.orders and "没有找到客户「玻璃」的订单" in miss.said
    assert miss.near == ["某某玻璃有限公司"]


def test_named_orders_dates_and_nothing_given(conn):
    a = _order(conn, "JX261201001", "某某玻璃有限公司", day="2026-11-01", rows=[A])
    _order(conn, "JX261202001", "某某玻璃有限公司", day="2026-12-02", rows=[B])
    got = rs.summarize(conn, order_nos=["JX261202001"], order_ids=[a])
    assert sorted(o.order_no for o in got.orders) == ["JX261201001", "JX261202001"]
    since = rs.summarize(conn, customer="某某玻璃有限公司", since="2026-12-01")
    assert [o.order_no for o in since.orders] == ["JX261202001"]
    none = rs.summarize(conn)
    assert not none.orders and none.said == rs.NO_CUSTOMER_OR_ORDERS
    missing = rs.summarize(conn, order_ids=[a, 9999])
    assert [o.order_no for o in missing.orders] == ["JX261201001"] and "没有编号 9999 那一单" in missing.said


def test_without_price_permission_nothing_is_read(conn, monkeypatch):
    _order(conn, "JX261201001", "某某玻璃有限公司", rows=[A])
    monkeypatch.setattr(rf, "price_ok", lambda: False)
    got = rs.summarize(conn, customer="某某玻璃有限公司")
    assert not got.orders and got.said == rf.NO_PRICE_SAID


def test_the_ai_tools_return_the_summary_and_a_file_not_registered(conn, tmp_path, monkeypatch):
    from bll.ai import tools

    _order(conn, "JX261201001", "某某玻璃有限公司", rows=[A, C])
    from bll import exports

    monkeypatch.setattr(exports, "export_root", lambda: tmp_path)
    data = json.loads(tools.TOOLS["rebate_summary"].handler(conn, {"customer": "某某玻璃有限公司"},
                                                            SimpleNamespace(outputs=[], should_stop=None)))
    assert data["返利总计（算得出的几单相加）"] == "225.00" and data["汇总了几单"] == 1
    ctx = SimpleNamespace(outputs=[], should_stop=None)
    said = tools.TOOLS["rebate_summary_file"].handler(conn, {"customer": "某某玻璃有限公司"}, ctx)
    assert "返利总计 225.00 元" in said and "放进了对话" in said
    out = ctx.outputs[0]
    assert out["file_id"] is None and out["path"].endswith(".xlsx")
    from openpyxl import load_workbook

    wb = load_workbook(out["path"])
    assert wb.sheetnames == ["汇总", "按产品", "明细"]
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 0     # 带价：不登记进库
    nothing = tools.TOOLS["rebate_summary_file"].handler(conn, {}, SimpleNamespace(outputs=[], should_stop=None))
    assert nothing == rs.NO_CUSTOMER_OR_ORDERS + "没有出汇总表。"


def test_the_file_tool_says_what_it_will_do_without_money():
    from bll.ai.rebate_tools import brief_rebate_summary_file

    brief = brief_rebate_summary_file(None, {"customer": "某某玻璃有限公司", "since": "2026-12-01"})
    assert brief.said == "出客户「某某玻璃有限公司」的返利汇总表（下单日期 2026-12-01 到 现在）。"
