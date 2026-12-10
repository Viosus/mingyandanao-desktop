"""报价引擎（纯 bll，零 Qt）。

最要紧的一条：**算不出就不猜价**。缺参数的那一行金额恒为 None、标 needs_input，
且**整单合计也不给**——半截的合计会被当成真数拿去签合同。

其次是可追溯：每一分钱都要能摊成中文人话，指回价目表某行或料单某字段。
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.pricing.engine import (  # noqa: E402
    quote_for_order,
    save_quote_versioned,
)
from bll.store import db as db_mod  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = db_mod.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _order(conn, customer: str = "山东冠鲁") -> int:
    cur = conn.execute(
        "INSERT INTO orders(order_no, customer) VALUES('JX260801001', ?)", (customer,))
    oid = int(cur.lastrowid)
    conn.execute("INSERT INTO material_lists(order_id, project_name) VALUES(?, '歇甲庄')",
                 (oid,))
    conn.commit()
    return oid


def _line(conn, order_id, **kw) -> int:
    row = conn.execute("SELECT id FROM material_lists WHERE order_id = ?",
                       (order_id,)).fetchone()
    fields = {
        "glass_no": "1-1", "product_config": "6厚钢化", "width_mm": 1000.0,
        "height_mm": 2000.0, "qty": 2, "remark": "",
    }
    fields.update(kw)
    cur = conn.execute(
        "INSERT INTO material_lines(material_list_id, glass_no, product_config,"
        " width_mm, height_mm, qty, remark) VALUES(?,?,?,?,?,?,?)",
        (int(row["id"]), fields["glass_no"], fields["product_config"],
         fields["width_mm"], fields["height_mm"], fields["qty"], fields["remark"]))
    conn.commit()
    return int(cur.lastrowid)


def _book(conn, *, customer_id=None, name="标准价目表") -> int:
    cur = conn.execute(
        "INSERT INTO price_books(name, customer_id, enabled) VALUES(?,?,1)",
        (name, customer_id))
    conn.commit()
    return int(cur.lastrowid)


def _item(conn, book_id, **kw) -> int:
    fields = {"product_config": "6厚钢化", "config_pattern": "", "thickness_mm": None,
              "area_min_m2": None, "area_max_m2": None, "unit_price": 100.0,
              "min_charge_m2": None}
    fields.update(kw)
    cur = conn.execute(
        "INSERT INTO price_items(price_book_id, product_config, config_pattern,"
        " thickness_mm, area_min_m2, area_max_m2, unit_price, min_charge_m2)"
        " VALUES(?,?,?,?,?,?,?,?)",
        (book_id, fields["product_config"], fields["config_pattern"],
         fields["thickness_mm"], fields["area_min_m2"], fields["area_max_m2"],
         fields["unit_price"], fields["min_charge_m2"]))
    conn.commit()
    return int(cur.lastrowid)


def _rule(conn, book_id, *, name, kind, amount, condition=None, seq=0) -> int:
    cur = conn.execute(
        "INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json,"
        " enabled, seq) VALUES(?,?,?,?,?,1,?)",
        (book_id, name, kind, amount,
         json.dumps(condition or {}, ensure_ascii=False), seq))
    conn.commit()
    return int(cur.lastrowid)


# ---------------------------------------------------------------- 不猜价

def test_no_price_book_says_so_not_zero(conn):
    """**没有价目表就是算不出**，不是报 0 元。"""
    oid = _order(conn)
    _line(conn, oid)
    quote = quote_for_order(conn, oid)

    assert len(quote.lines) == 1
    assert quote.lines[0].needs_input is True
    assert quote.lines[0].amount is None
    assert "还没有可用的价目表" in quote.lines[0].reason
    assert quote.total_amount is None       # 合计也不给


def test_unmatched_config_never_guesses(conn):
    """价目表里没这个配置 → 如实说没有，不退而求其次找个差不多的。"""
    oid = _order(conn)
    _line(conn, oid, product_config="12厚双银Low-E中空")
    book = _book(conn)
    _item(conn, book, product_config="6厚钢化", unit_price=100.0)

    quote = quote_for_order(conn, oid)
    ln = quote.lines[0]
    assert ln.needs_input and ln.amount is None
    assert "12厚双银Low-E中空" in ln.reason and "没有" in ln.reason


def test_missing_qty_or_size_is_reported(conn):
    oid = _order(conn)
    _line(conn, oid, qty=None)
    _line(conn, oid, glass_no="1-2", width_mm=None, height_mm=None)
    book = _book(conn)
    _item(conn, book, unit_price=100.0)

    quote = quote_for_order(conn, oid)
    assert all(ln.needs_input for ln in quote.lines)
    assert "没写数量" in quote.lines[0].reason
    assert "算不出计费面积" in quote.lines[1].reason


def test_unreadable_hole_count_blocks_the_line(conn):
    """按孔计价但备注里读不出孔数 → **整行算不出**，不是当作没这条加价。

    孔数猜错报价就错，客户拿合同来对账时说不清。
    """
    oid = _order(conn)
    _line(conn, oid, remark="打孔：按图施工")     # 有打孔，但没写几个
    book = _book(conn)
    _item(conn, book, unit_price=100.0)
    _rule(conn, book, name="打孔费", kind="per_hole", amount=5.0,
          condition={"remark_contains": ["打孔"]})

    quote = quote_for_order(conn, oid)
    ln = quote.lines[0]
    assert ln.needs_input and ln.amount is None
    assert "读不出孔数" in ln.reason


def test_total_is_withheld_when_any_line_cannot_be_priced(conn):
    """**有一行算不出，整单合计就不给**——半截合计会被当成真数去签合同。"""
    oid = _order(conn)
    _line(conn, oid, glass_no="1-1")
    _line(conn, oid, glass_no="1-2", product_config="没有的配置")
    book = _book(conn)
    _item(conn, book, product_config="6厚钢化", unit_price=100.0)

    quote = quote_for_order(conn, oid)
    assert len(quote.priced_lines) == 1     # 一行算出来了
    assert len(quote.needs_input_lines) == 1
    assert quote.total_amount is None       # 但合计不给
    said = quote.summary_text()
    assert "1 行算不出价" in said and "合计暂不给出" in said


# ---------------------------------------------------------------- 算得对

def test_basic_price(conn):
    oid = _order(conn)
    _line(conn, oid, width_mm=1000, height_mm=2000, qty=2)   # 2㎡/片 × 2 片
    book = _book(conn)
    _item(conn, book, product_config="6厚钢化", unit_price=128.0)

    quote = quote_for_order(conn, oid)
    ln = quote.lines[0]
    assert ln.needs_input is False
    assert ln.charge_area_m2 == 4.0
    assert ln.base_amount == pytest.approx(512.0)
    assert ln.amount == pytest.approx(512.0)
    assert quote.total_amount == pytest.approx(512.0)
    assert quote.total_area_m2 == 4.0


def test_min_charge_area(conn):
    """不足最小计费面积按最小算（真实业务里普遍存在），且留痕说清楚。"""
    oid = _order(conn)
    _line(conn, oid, width_mm=300, height_mm=400, qty=1)      # 0.12 ㎡
    book = _book(conn)
    _item(conn, book, unit_price=100.0, min_charge_m2=0.5)

    ln = quote_for_order(conn, oid).lines[0]
    assert ln.charge_area_m2 == 0.5
    assert ln.amount == pytest.approx(50.0)
    labels = [s.label for s in ln.trace]
    assert "最小计费面积" in labels
    assert "0.12" in ln.explain() and "0.5" in ln.explain()


def test_thickness_and_area_tier_matching(conn):
    """按厚度与面积档挑价：小片一个价、大片另一个价。"""
    oid = _order(conn)
    _line(conn, oid, glass_no="小", product_config="6厚钢化",
          width_mm=500, height_mm=1000, qty=1)      # 0.5 ㎡
    _line(conn, oid, glass_no="大", product_config="6厚钢化",
          width_mm=2000, height_mm=2000, qty=1)     # 4 ㎡
    book = _book(conn)
    _item(conn, book, thickness_mm=6, area_min_m2=0, area_max_m2=1, unit_price=150.0)
    _item(conn, book, thickness_mm=6, area_min_m2=1, area_max_m2=99, unit_price=100.0)

    quote = quote_for_order(conn, oid)
    by_no = {ln.glass_no: ln for ln in quote.lines}
    assert by_no["小"].base_unit_price == 150.0
    assert by_no["大"].base_unit_price == 100.0


def test_config_pattern_matching(conn):
    """配置用正则匹配（配置文法变体多，精确匹配挂不住）。"""
    oid = _order(conn)
    _line(conn, oid, product_config="6+12A+6中空钢化")
    book = _book(conn)
    _item(conn, book, product_config="", config_pattern="中空", unit_price=200.0)

    ln = quote_for_order(conn, oid).lines[0]
    assert ln.needs_input is False
    assert ln.base_unit_price == 200.0


def test_broken_regex_does_not_break_the_quote(conn):
    """价目表里的正则写坏了，不该让整单报不出来——那条匹配不上就是了。"""
    oid = _order(conn)
    _line(conn, oid, product_config="6厚钢化")
    book = _book(conn)
    _item(conn, book, product_config="", config_pattern="([", unit_price=999.0)
    _item(conn, book, product_config="6厚钢化", unit_price=100.0)

    ln = quote_for_order(conn, oid).lines[0]
    assert ln.base_unit_price == 100.0


# ---------------------------------------------------------------- 加价规则

def test_per_hole_rule(conn):
    oid = _order(conn)
    _line(conn, oid, qty=3, remark="打孔：4个，按图定位")
    book = _book(conn)
    _item(conn, book, unit_price=100.0)
    _rule(conn, book, name="打孔费", kind="per_hole", amount=5.0,
          condition={"remark_contains": ["打孔"]})

    ln = quote_for_order(conn, oid).lines[0]
    assert ln.needs_input is False
    assert ln.extra_amount == pytest.approx(60.0)      # 5 × 4 孔 × 3 片
    assert "4 孔" in ln.explain() and "3 片" in ln.explain()


def test_per_meter_rule(conn):
    oid = _order(conn)
    _line(conn, oid, width_mm=1000, height_mm=2000, qty=1, remark="粘副框：四边")
    book = _book(conn)
    _item(conn, book, unit_price=100.0)
    _rule(conn, book, name="粘副框", kind="per_meter", amount=10.0,
          condition={"remark_contains": ["粘副框"]})

    ln = quote_for_order(conn, oid).lines[0]
    assert ln.extra_amount == pytest.approx(60.0)      # 周长 6 米 × 10
    assert "6 米" in ln.explain()          # 尾零已去掉，报价单是给客户看的


def test_percent_rule_for_shaped_glass(conn):
    """异形加价按基价百分比。"""
    oid = _order(conn)
    _line(conn, oid, width_mm=1000, height_mm=2000, qty=1, remark="异形，按图切")
    book = _book(conn)
    _item(conn, book, unit_price=100.0)
    _rule(conn, book, name="异形加价", kind="percent_of_base", amount=15.0,
          condition={"remark_contains": ["异形"]})

    ln = quote_for_order(conn, oid).lines[0]
    assert ln.base_amount == pytest.approx(200.0)
    assert ln.extra_amount == pytest.approx(30.0)
    assert ln.amount == pytest.approx(230.0)
    assert "15%" in ln.explain()          # 不是「15.0%」


def test_rule_condition_filters_lines(conn):
    """条件不满足的行不加价。"""
    oid = _order(conn)
    _line(conn, oid, glass_no="有孔", remark="打孔：2个")
    _line(conn, oid, glass_no="没孔", remark="磨边：精磨")
    book = _book(conn)
    _item(conn, book, unit_price=100.0)
    _rule(conn, book, name="打孔费", kind="per_hole", amount=5.0,
          condition={"remark_contains": ["打孔"]})

    by_no = {ln.glass_no: ln for ln in quote_for_order(conn, oid).lines}
    assert by_no["有孔"].extra_amount == pytest.approx(20.0)
    assert by_no["没孔"].extra_amount == pytest.approx(0.0)


def test_order_level_fixed_rule_charged_once(conn):
    """整单一口价（加急费）只加一次，不逐行加。"""
    oid = _order(conn)
    _line(conn, oid, glass_no="1-1")
    _line(conn, oid, glass_no="1-2")
    book = _book(conn)
    _item(conn, book, unit_price=100.0)
    _rule(conn, book, name="加急费", kind="fixed", amount=500.0)

    quote = quote_for_order(conn, oid)
    assert all(ln.extra_amount == pytest.approx(0.0) for ln in quote.lines)
    assert len(quote.order_extras) == 1
    assert quote.order_extras[0].value == 500.0
    assert quote.total_amount == pytest.approx(400.0 + 400.0 + 500.0)


# ---------------------------------------------------------------- 可追溯

def test_every_step_points_back_to_its_source(conn):
    """每一步都要指回价目表某行或料单某字段，否则「可追溯」是空话。"""
    oid = _order(conn)
    line_id = _line(conn, oid, remark="打孔：2个")
    book = _book(conn)
    item_id = _item(conn, book, unit_price=100.0)
    rule_id = _rule(conn, book, name="打孔费", kind="per_hole", amount=5.0,
                    condition={"remark_contains": ["打孔"]})

    ln = quote_for_order(conn, oid).lines[0]
    sources = " ".join(s.source for s in ln.trace)
    assert f"price_items#{item_id}" in sources
    assert f"price_rules#{rule_id}" in sources
    assert f"material_lines#{line_id}" in sources

    text = ln.explain()
    assert "计费面积" in text and "基价" in text and "打孔费" in text and "小计" in text
    # 中文人话，不漏 Python 记号
    assert "None" not in text and "{" not in text


def test_customer_book_wins_over_general(conn):
    """客户专属价优先于通用价。"""
    from bll.sources.store import upsert_customer

    oid = _order(conn, customer="山东冠鲁")
    _line(conn, oid)
    cid = upsert_customer(conn, "山东冠鲁")

    general = _book(conn, name="通用")
    _item(conn, general, unit_price=100.0)
    special = _book(conn, customer_id=cid, name="冠鲁专属")
    _item(conn, special, unit_price=88.0)

    ln = quote_for_order(conn, oid).lines[0]
    assert ln.base_unit_price == 88.0


# ---------------------------------------------------------------- 落库

def test_saved_lines_keep_amount_and_trace(conn):
    oid = _order(conn)
    _line(conn, oid, remark="打孔：2个")
    book = _book(conn)
    _item(conn, book, unit_price=100.0)
    _rule(conn, book, name="打孔费", kind="per_hole", amount=5.0,
          condition={"remark_contains": ["打孔"]})

    quote = quote_for_order(conn, oid)
    qid, _version = save_quote_versioned(conn, quote, note="首版")
    rows = conn.execute("SELECT amount, trace_json FROM quote_lines WHERE quote_id = ? ORDER BY id",
                        (qid,)).fetchall()

    assert len(rows) == 1
    assert rows[0]["amount"] == pytest.approx(quote.lines[0].amount)
    # 留痕原样存回（成本模型的内部层不存）
    assert json.loads(rows[0]["trace_json"]) == [s.to_dict() for s in quote.lines[0].trace if not s.internal]


def test_versions_never_overwrite_history(conn):
    """改过价要能查出改前是什么。"""
    oid = _order(conn)
    _line(conn, oid)
    book = _book(conn)
    item = _item(conn, book, unit_price=100.0)

    first = save_quote_versioned(conn, quote_for_order(conn, oid))[0]
    conn.execute("UPDATE price_items SET unit_price = 200 WHERE id = ?", (item,))
    conn.commit()
    second = save_quote_versioned(conn, quote_for_order(conn, oid))[0]

    assert first != second
    rows = conn.execute(
        "SELECT version, total_amount FROM quotes ORDER BY version").fetchall()
    assert [r["version"] for r in rows] == [1, 2]
    # 默认 2㎡/片 × 2 片 = 4㎡；改价前 100 元/㎡、改价后 200 元/㎡
    assert rows[0]["total_amount"] == pytest.approx(400.0)      # 旧版原样保住
    assert rows[1]["total_amount"] == pytest.approx(800.0)


def test_saved_quote_records_how_many_cannot_be_priced(conn):
    oid = _order(conn)
    _line(conn, oid, product_config="没有的配置")
    book = _book(conn)
    _item(conn, book, product_config="6厚钢化", unit_price=100.0)

    qid = save_quote_versioned(conn, quote_for_order(conn, oid))[0]
    row = conn.execute("SELECT needs_input_count, total_amount FROM quotes"
                       " WHERE id = ?", (qid,)).fetchone()
    assert row["needs_input_count"] == 1
    assert row["total_amount"] is None     # 算不全就不存合计
