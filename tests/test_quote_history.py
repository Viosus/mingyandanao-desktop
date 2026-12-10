"""上次报价（`bll/quote/history.py`，2026-10-21）：这家客户、这种玻璃上一次报的价——只摆出来，不套用。"""

from __future__ import annotations

import os
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll.quote import history, service  # noqa: E402
from bll.quote_core import QuoteItem  # noqa: E402
from bll.store import db as db_mod  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = db_mod.connect(str(tmp_path / "h.db"))
    c.execute("INSERT INTO price_books(name, enabled) VALUES('通用', 1)")
    c.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(1, '6厚钢化', 128)")
    c.commit()
    yield c
    c.close()


def _order(conn, no, customer, config="6厚钢化", w=1000, h=2000, qty=2):
    oid = int(conn.execute("INSERT INTO orders(order_no, customer) VALUES(?, ?)", (no, customer)).lastrowid)
    ml = int(conn.execute("INSERT INTO material_lists(order_id) VALUES(?)", (oid,)).lastrowid)
    conn.execute("INSERT INTO material_lines(material_list_id, glass_no, product_config, width_mm, height_mm, qty)"
                 " VALUES(?, 'A1', ?, ?, ?, ?)", (ml, config, w, h, qty))
    conn.commit()
    return oid


def _save_order_quote(conn, oid):
    doc = service.new_from_order(conn, oid)
    service.save(conn, doc, service.compute(conn, doc), role="pro")
    return doc


def test_an_earlier_order_of_the_same_customer_is_found_by_glass_not_by_spelling(conn):
    old = _order(conn, "JX260801001", "山东冠鲁")
    _save_order_quote(conn, old)
    new = _order(conn, "JX260801002", "山东冠鲁", config="6钢", w=500, h=500, qty=1)
    got = history.last_prices(conn, "山东冠鲁", ["6钢"], exclude_order_id=new)
    lp = got["6钢"]
    assert lp.config == "6厚钢化" and lp.unit_price == Decimal("128.00") and lp.qty == 2
    line = lp.line()
    assert line.startswith("上次（") and "128.00 元/㎡" in line and "1000×2000×2" in line and "4.0000 ㎡" in line
    assert "报价单" in lp.where or "订单号 JX260801001" in lp.where


def test_other_customers_other_glass_and_this_order_itself_do_not_count(conn):
    oid = _order(conn, "HT-A", "山东冠鲁")
    _save_order_quote(conn, oid)
    assert history.last_prices(conn, "别家", ["6钢"]) == {}
    assert history.last_prices(conn, "山东冠鲁", ["8钢"]) == {}
    doc = service.new_from_order(conn, oid)
    got = history.last_prices(conn, "山东冠鲁", ["6钢"], exclude_order_id=oid, exclude_doc_id=None)
    assert got == {}, "眼前这一单自己存过的报价（新老两处）不算「上次」"
    assert history.last_prices(conn, "山东冠鲁", ["钢化"]) == {}, "读不出厚度序列的不认"
    assert doc.customer == "山东冠鲁"


def test_a_standalone_quote_version_counts_and_the_newest_wins(conn):
    oid = _order(conn, "HT-A", "示例客户")
    _save_order_quote(conn, oid)
    doc = service.new_from_items([QuoteItem(key="P1", glass_no="X1", config="6钢", width_mm=Decimal(800),
                                            height_mm=Decimal(1000), qty=3)],
                                 source="paste", title="粘贴的一份", customer="示例客户")
    c = service.compute(conn, doc)
    assert service.set_value(doc, c.ledger, "item:P1:unit_price", "150", role="pro") == ""
    service.save(conn, doc, service.compute(conn, doc), role="pro")
    got = history.last_prices(conn, "示例客户", ["6厚钢化"], exclude_order_id=999)
    lp = got["6厚钢化"]
    assert lp.where == "报价单「粘贴的一份」第 1 版" and lp.unit_price == Decimal("150.00") and lp.qty == 3
    mine = history.last_prices(conn, "示例客户", ["6厚钢化"], exclude_doc_id=doc.id, exclude_order_id=999)
    assert "粘贴的一份" not in mine["6厚钢化"].where, "眼前这一份报价单自己的版本不算「上次」"


def test_missing_new_tables_still_reads_the_old_quotes(conn):
    oid = _order(conn, "JX260801001", "山东冠鲁")
    _save_order_quote(conn, oid)
    conn.execute("DROP TABLE quote_versions")
    conn.execute("DROP TABLE quote_docs")
    conn.commit()
    got = history.last_prices(conn, "山东冠鲁", ["6钢"])
    assert got["6钢"].where == "订单号 JX260801001 第 1 版"


def test_the_page_shows_it_for_the_selected_line_and_never_applies_it(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    path = str(tmp_path / "ui.db")
    db_mod.connect(path).close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    monkeypatch.setattr(service, "current_role", lambda: "pro")
    c = real(path)
    c.execute("INSERT INTO price_books(name, enabled) VALUES('通用', 1)")
    c.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(1, '6厚钢化', 128)")
    c.commit()
    old = _order(c, "HT-A", "山东冠鲁")
    doc = service.new_from_order(c, old)
    led = service.compute(c, doc).ledger
    service.set_value(doc, led, f"item:{doc.items[0].key}:unit_price", "140", role="pro")
    service.save(c, doc, service.compute(c, doc), role="pro")
    new = _order(c, "HT-B", "山东冠鲁", config="6钢")
    c.close()

    from activity.pricing_activity import PricingActivity

    page = PricingActivity()
    page.apply_params({"order_id": new, "focus": "quote"})
    wb = page._workbench                                   # noqa: SLF001
    assert wb._last_label.isHidden()                       # noqa: SLF001 - 没选中哪一行就不摆
    wb._item_list.setCurrentRow(0)                         # noqa: SLF001
    text = wb._last_label.text()                           # noqa: SLF001
    assert not wb._last_label.isHidden() and "140.00 元/㎡" in text and "HT-A" in text, text
    assert wb._total.text() == "512.00 元", "上次的单价只是摆出来，本次照旧按价目表算"   # noqa: SLF001
    assert wb.doc.overrides == {}
