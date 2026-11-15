"""报价引擎接上 `bll/quote_core` 之后（2026-10-21 独立报价功能 P0）。

- 一单名下几份不同的料单都报（原先只挑一份，几栋楼的单子只报了一份）；带价版 + 提料分单是同一批玻璃，
  只算一份（判据同核对的 `dedupe_material_views`）；
- 成本模型的内部层（元/吨、取材率、利润系数）不存进 trace_json、非管理员不摊开；
- 明言AI 的 `price_books` 对非管理员不列成本模型那本；
- 最新一版报价还有算不出的行时，报价阶段不算完成。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.pricing import engine  # noqa: E402
from bll.pricing.cost_model import COST_BOOK_NAME  # noqa: E402
from bll.store import db as db_mod  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = db_mod.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _order(conn) -> int:
    cur = conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX260801001', '示例客户')")
    conn.commit()
    return int(cur.lastrowid)


def _list(conn, oid, *, has_price=0) -> int:
    cur = conn.execute("INSERT INTO material_lists(order_id, project_name, has_price) VALUES(?, '示例', ?)",
                       (oid, has_price))
    conn.commit()
    return int(cur.lastrowid)


def _line(conn, mlid, glass_no, config="6厚钢化", w=1000.0, h=2000.0, qty=2, remark=""):
    conn.execute(
        "INSERT INTO material_lines(material_list_id, glass_no, product_config, width_mm, height_mm, qty, remark)"
        " VALUES(?,?,?,?,?,?,?)", (mlid, glass_no, config, w, h, qty, remark))
    conn.commit()


def _book(conn, name="通用") -> int:
    cur = conn.execute("INSERT INTO price_books(name, enabled) VALUES(?, 1)", (name,))
    conn.commit()
    return int(cur.lastrowid)


def _item(conn, book, config="6厚钢化", price=100.0):
    conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(?,?,?)",
                 (book, config, price))
    conn.commit()


def test_two_different_material_lists_are_both_quoted(conn):
    oid = _order(conn)
    a, b = _list(conn, oid), _list(conn, oid)
    _line(conn, a, "1#-01")
    _line(conn, b, "2#-01", w=500.0)
    _item(conn, _book(conn))
    quote = engine.quote_for_order(conn, oid)
    assert sorted(ln.glass_no for ln in quote.lines) == ["1#-01", "2#-01"]
    assert quote.material_list_ids == [a, b] and quote.dropped_views == 0
    assert quote.total_amount == pytest.approx(400.0 + 200.0)


def test_priced_and_split_views_of_the_same_batch_count_once(conn):
    oid = _order(conn)
    split = _list(conn, oid, has_price=0)
    priced = _list(conn, oid, has_price=1)
    for ml in (split, priced):
        _line(conn, ml, "1-1")
        _line(conn, ml, "1-2", w=800.0)
    _item(conn, _book(conn))
    quote = engine.quote_for_order(conn, oid)
    assert len(quote.lines) == 2 and quote.dropped_views == 1
    assert quote.material_list_ids == [priced]              # 带价版优先留


def _cost_setup(conn):
    book = conn.execute("INSERT INTO price_books(name, enabled, valid_from) VALUES(?, 1, '2026')",
                        (COST_BOOK_NAME,)).lastrowid
    conn.execute("INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json, enabled, seq)"
                 " VALUES(?, '原片 8mm白玻', 'per_ton', 1900, ?, 1, 1)",
                 (book, json.dumps({"charge": "raw_glass", "glass": "白玻", "thickness_mm": 8})))
    conn.commit()


def test_cost_model_internals_are_not_saved_and_not_shown_to_non_admin(conn):
    oid = _order(conn)
    ml = _list(conn, oid)
    _line(conn, ml, "C1", config="8白玻钢化", w=900.0, h=2100.0, qty=10)
    _cost_setup(conn)
    quote = engine.quote_for_order(conn, oid)
    ln = quote.lines[0]
    assert not ln.needs_input and ln.base_unit_price is not None
    assert "元/吨" in ln.explain(internal=True)
    assert "元/吨" not in ln.explain(internal=False) and "利润系数" not in ln.explain(internal=False)
    assert "成本模型" in ln.explain(internal=False)
    engine.save_quote_versioned(conn, quote)
    raw = conn.execute("SELECT trace_json FROM quote_lines").fetchone()[0]
    assert "元/吨" not in raw and "利润系数" not in raw and "取材率" not in raw


def test_ai_price_books_hides_the_cost_book_from_non_admin(conn, monkeypatch):
    from bll.ai import biz_tools

    _cost_setup(conn)
    _book(conn, "通用")
    monkeypatch.setattr(biz_tools, "_price_allowed", lambda: "")
    monkeypatch.setattr(biz_tools, "_admin_ok", lambda: False)
    listed = json.loads(biz_tools.price_books(conn, {}))
    assert [b["名称"] for b in listed["价目表"]] == ["通用"]
    cost_id = conn.execute("SELECT id FROM price_books WHERE name = ?", (COST_BOOK_NAME,)).fetchone()[0]
    assert "只有管理员看得到" in biz_tools.price_books(conn, {"book_id": cost_id})
    monkeypatch.setattr(biz_tools, "_admin_ok", lambda: True)
    listed = json.loads(biz_tools.price_books(conn, {}))
    assert COST_BOOK_NAME in [b["名称"] for b in listed["价目表"]]


def test_quote_stage_is_not_done_while_the_latest_version_has_gaps(conn):
    from bll.workflow import stages

    oid = _order(conn)
    ml = _list(conn, oid)
    _line(conn, ml, "1-1")
    _line(conn, ml, "1-2", config="没有这种配置")
    _item(conn, _book(conn))
    engine.save_quote_versioned(conn, engine.quote_for_order(conn, oid))
    st = stages._stage_quote(conn, oid)                    # noqa: SLF001
    assert st.state == "active" and "1 行算不出价" in st.detail
    conn.execute("DELETE FROM material_lines WHERE glass_no = '1-2'")
    conn.commit()
    engine.save_quote_versioned(conn, engine.quote_for_order(conn, oid))
    assert stages._stage_quote(conn, oid).state == "done"  # noqa: SLF001


def test_quote_carries_its_ledger(conn):
    oid = _order(conn)
    ml = _list(conn, oid)
    _line(conn, ml, "1-1")
    _item(conn, _book(conn))
    quote = engine.quote_for_order(conn, oid)
    assert quote.ledger is not None and quote.ledger.items == ["item:L1"]
    assert quote.lines[0].ledger_key == "item:L1"
    assert quote.ledger.nodes["item:L1:unit_price"].source.ref.startswith("price_items#")
