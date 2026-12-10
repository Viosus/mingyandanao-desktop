"""报价单的存取与业务流程（`bll/quote/store.py`、`service.py`，2026-10-21 独立报价功能 P1）。"""

from __future__ import annotations

import json
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.quote import service, store  # noqa: E402
from bll.quote_core import QuoteItem  # noqa: E402
from bll.store import db as db_mod  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = db_mod.connect(str(tmp_path / "t.db"))
    c.execute("INSERT INTO price_books(name, enabled) VALUES('通用', 1)")
    c.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(1, '6钢', 100)")
    c.commit()
    yield c
    c.close()


def _items():
    return [QuoteItem(key="P1", glass_no="A1", config="6钢", width_mm=Decimal(1000), height_mm=Decimal(1000), qty=2),
            QuoteItem(key="P2", glass_no="A2", config="6钢", width_mm=Decimal(500), height_mm=Decimal(1000), qty=1)]


def test_create_compute_save_and_reload(conn):
    doc = service.new_from_items(_items(), source="paste", title="示例", customer="示例客户", owner="张三")
    c = service.compute(conn, doc)
    assert c.ledger.total == Decimal("250.00")
    ver, said = service.save(conn, doc, c, role="pro")
    assert ver == 1 and said == "已存为第 1 版。" and doc.id is not None
    back = store.get_doc(conn, doc.id)
    assert [i.key for i in back.items] == ["P1", "P2"] and back.items[0].width_mm == Decimal("1000")
    rows = store.list_docs(conn)
    assert rows[0]["version"] == 1 and rows[0]["total_amount"] == 250.0 and rows[0]["items"] == 2
    led, params, head = store.load_version(conn, store.list_versions(conn, doc.id)[0]["id"])
    assert led.total == Decimal("250.00") and params["rounding"] == "exact" and head["version"] == 1


def test_override_survives_reload_and_change_log_has_no_prices(conn):
    doc = service.new_from_items(_items(), source="paste", title="示例", customer="客户")
    c = service.compute(conn, doc)
    service.save(conn, doc, c, role="pro")
    assert service.set_value(doc, c.ledger, "item:P1:unit_price", "120", role="pro") == ""
    c = service.compute(conn, doc)
    assert c.ledger.nodes["item:P1"].display() == Decimal("240.00")
    service.save(conn, doc, c, role="pro")
    back = store.get_doc(conn, doc.id)
    assert back.overrides == {"item:P1:unit_price": "120"}
    log = [dict(r) for r in conn.execute("SELECT action, field, old_value, new_value FROM change_log"
                                         " WHERE action LIKE 'quote%' ORDER BY id")]
    assert [r["action"] for r in log] == ["quote_create", "quote_version_save", "quote_version_save",
                                          "quote_param_change"]
    blob = json.dumps(log, ensure_ascii=False)
    assert "120" not in blob and "100" not in blob                # 更改记录谁都看得到，不记价钱


def test_edit_rights(conn):
    doc = service.new_from_items(_items(), source="paste")
    c = service.compute(conn, doc)
    assert "不是数" in service.set_value(doc, c.ledger, "item:P1:unit_price", "一百", role="pro")
    assert "负数" in service.set_value(doc, c.ledger, "item:P1:unit_price", "-1", role="pro")
    assert "整数" in service.set_value(doc, c.ledger, "item:P1:qty", "1.5", role="pro")
    assert "没有这一格" in service.set_value(doc, c.ledger, "nope", "1", role="admin")


def test_below_floor_needs_admin_to_save(conn):
    doc = service.new_from_items(_items(), source="paste", title="示例")
    c = service.compute(conn, doc)
    service.set_value(doc, c.ledger, "item:P1:unit_price", "90", role="pro")
    c = service.compute(conn, doc)
    ver, said = service.save(conn, doc, c, role="pro")
    assert ver is None and "A1 单价低于底价" in said
    ver, _said = service.save(conn, doc, c, role="admin")
    assert ver == 1


def test_to_order_needs_all_confirmed_and_writes_a_priced_material_list(conn):
    doc = service.new_from_items(_items(), source="paste", title="示例项目", customer="示例客户")
    assert service.confirmed_count(doc) == (2, 2), "每一格都是原件的条目一建就勾上（2026-10-22）"
    c = service.compute(conn, doc)
    service.save(conn, doc, c, role="pro")
    doc.confirmed = []                              # 人把勾去掉了：转订单与存都拦
    oid, said = service.to_order(conn, doc, c, role="pro")
    assert oid is None and "还有 2 条没确认" in said
    assert service.save(conn, doc, c, role="pro") == (None, "还有 2 条没确认，没存。")
    service.confirm_item(doc, "item:P1")
    service.confirm_item(doc, "P2")
    assert service.confirmed_count(doc) == (2, 2)
    oid, said = service.to_order(conn, doc, c, role="pro")
    assert oid is not None and "2 行料单" in said and doc.status == "ordered"
    # 2026-10-23：不再出临时号，新建的这一单订单号空着，结果里照实说「未提供」
    assert "订单号 未提供" in said and "合同号" not in said, said
    assert conn.execute("SELECT order_no FROM orders WHERE id = ?", (oid,)).fetchone()[0] == ""
    lines = [dict(r) for r in conn.execute("SELECT glass_no, unit_price, amount FROM material_lines ORDER BY seq")]
    assert lines == [{"glass_no": "A1", "unit_price": 100.0, "amount": 200.0},
                     {"glass_no": "A2", "unit_price": 100.0, "amount": 50.0}]


def test_order_quote_also_writes_the_legacy_tables(conn):
    oid = int(conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX260801001', '客户')").lastrowid)
    ml = int(conn.execute("INSERT INTO material_lists(order_id) VALUES(?)", (oid,)).lastrowid)
    conn.execute("INSERT INTO material_lines(material_list_id, glass_no, product_config, width_mm, height_mm, qty)"
                 " VALUES(?, 'B1', '6钢', 1000, 1000, 3)", (ml,))
    conn.commit()
    doc = service.new_from_order(conn, oid)
    c = service.compute(conn, doc)
    ver, _ = service.save(conn, doc, c, role="pro")
    assert ver == 1
    row = conn.execute("SELECT total_amount, needs_input_count FROM quotes WHERE order_id = ?", (oid,)).fetchone()
    assert row[0] == 300.0 and row[1] == 0


def test_missing_tables_are_said_and_order_quotes_still_save(conn):
    conn.execute("DROP TABLE quote_versions")
    conn.execute("DROP TABLE quote_docs")
    conn.commit()
    doc = service.new_from_items(_items(), source="paste")
    c = service.compute(conn, doc)
    ver, said = service.save(conn, doc, c, role="pro")
    assert ver is None and "erpf_quote_docs" in said
    oid = int(conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX260801002', '客户')").lastrowid)
    ml = int(conn.execute("INSERT INTO material_lists(order_id) VALUES(?)", (oid,)).lastrowid)
    conn.execute("INSERT INTO material_lines(material_list_id, glass_no, product_config, width_mm, height_mm, qty)"
                 " VALUES(?, 'B1', '6钢', 1000, 1000, 1)", (ml,))
    conn.commit()
    doc = service.new_from_order(conn, oid)
    ver, said = service.save(conn, doc, service.compute(conn, doc), role="pro")
    assert ver == 1 and "只存进了这一单的报价记录" in said


def test_whole_items_and_discount(conn):
    doc = service.new_from_items(_items(), source="paste")
    assert service.set_whole_item(doc, "铁架", "400") == ""
    assert service.set_discount(doc, "50") == ""
    c = service.compute(conn, doc)
    assert c.ledger.total == Decimal("600.00")
    assert service.set_whole_item(doc, "铁架", "") == "" and doc.whole_items == []
