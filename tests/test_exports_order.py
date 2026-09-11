"""导出订单的取数（bll/exports_order.py）。2026-09-05：Excel 版式已删，文书由 exports_contract 按大合同出；
本文件锁取数口径：缺什么就报什么、料单没价回落到最新一版报价、price_status 判有没有价。"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll import exports_order  # noqa: E402
from bll.store import db, order_ops  # noqa: E402


def _seed(conn, *, priced=True):
    conn.execute("INSERT INTO task_sheets(task_no, customer, salesman)"
                 " VALUES('JX260811001.1','三河市兴耀飞科技有限公司','王五')")
    oid, no = order_ops.create_order(conn, customer="三河市兴耀飞科技有限公司", project_name="厂房",
                                     order_date="2026-08-11", delivery_date="2026-08-20",
                                     contract_no="JX260811001")
    conn.execute("UPDATE task_sheets SET order_id = ? WHERE task_no = 'JX260811001.1'", (oid,))
    fid = conn.execute("INSERT INTO files(sha256, src_path) VALUES('x','a.xls')").lastrowid
    ml = conn.execute("INSERT INTO material_lists(order_id, file_id, has_price) VALUES(?,?,?)",
                      (oid, fid, 1 if priced else 0)).lastrowid
    for seq, (no_, h, w, qty, area, price) in enumerate((
            ("倒四角", 820, 460, 2, 0.7544, 100.0),
            ("倒四角", 820, 2965, 2, 4.8626, 100.0)), start=1):
        conn.execute(
            "INSERT INTO material_lines(material_list_id, seq, glass_no, product_config, width_mm,"
            " height_mm, qty, total_area_m2, unit_price, amount) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (ml, seq, no_, "12mm白玻钢化", w, h, qty, area,
             price if priced else None, round(area * price, 2) if priced else None))
    conn.execute("INSERT INTO contracts(order_id, contract_no, deposit, requirements_text)"
                 " VALUES(?, 'JX260811001', 300.0, '精磨四边\n钢化，不打任何钢化标\n此单价含税')", (oid,))
    conn.commit()
    return oid


def _save_quote(conn, oid, *, needs_input=False):
    from bll.pricing.engine import Quote, QuoteLine, save_quote

    ids = [r[0] for r in conn.execute("SELECT id FROM material_lines ORDER BY id")]
    q = Quote(order_id=oid, price_book_id=None, lines=[
        QuoteLine(glass_no="倒四角", charge_area_m2=0.7544, base_unit_price=100.0, base_amount=75.44,
                  extra_amount=0.0, amount=75.44, material_line_id=ids[0]),
        QuoteLine(glass_no="倒四角", charge_area_m2=4.8626, base_unit_price=100.0, base_amount=486.26,
                  extra_amount=48.63, amount=534.89, material_line_id=ids[1],
                  needs_input=needs_input, reason="缺参数" if needs_input else ""),
    ])
    if needs_input:
        q.lines[1].amount = None
    return save_quote(conn, q)


def test_collect_reads_material_prices_and_requirements(monkeypatch):
    monkeypatch.setattr(exports_order, "load_company_config",
                        lambda: {"name": "锦绣前程玻璃有限责任公司", "default_agent": "刘植莹"})
    conn = db.connect(":memory:")
    oid = _seed(conn)
    data, missing = exports_order.collect_order_sheet(conn, oid)
    assert missing == []
    assert data["customer"] == "三河市兴耀飞科技有限公司" and data["contract_no"] == "JX260811001"
    assert [i["amount"] for i in data["items"]] == [75.44, 486.26]
    assert data["total_amount"] == 561.7 and data["total_area"] == 5.617 and data["total_qty"] == 4
    assert data["deposit"] == 300 and data["balance"] == 261.7
    assert data["products"] == ["12mm白玻钢化"] and "精磨四边" in data["requirements"]
    assert data["manager"] == "王五" and data["preparer"] == "刘植莹"
    assert data["priced_from_quote"] == 0
    assert exports_order.requirements_text(conn, oid).startswith("精磨四边")
    conn.close()


def test_collect_reports_missing_and_never_fills_zero():
    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer="甲", contract_no="N1", order_date="2026-09-04")
    data, missing = exports_order.collect_order_sheet(conn, oid)
    joined = "、".join(missing)
    assert "明细行" in joined and "加工要求" in joined and "交货日期" in joined
    assert data["total_amount"] is None and data["items"] == []
    conn.close()


def test_collect_flags_bad_dates_missing_qty_and_line_remarks():
    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer="甲", contract_no="N1", order_date="2026-09-04")
    conn.execute("UPDATE orders SET delivery_date = '9月20日' WHERE id = ?", (oid,))   # 脏日期
    for k in (1, 2):
        fid = conn.execute("INSERT INTO files(sha256, src_path) VALUES(?, ?)", (f"s{k}", f"a{k}.xls")).lastrowid
        ml = conn.execute("INSERT INTO material_lists(order_id, file_id) VALUES(?,?)", (oid, fid)).lastrowid
        conn.execute("INSERT INTO material_lines(material_list_id, seq, glass_no, width_mm, height_mm,"
                     " qty, total_area_m2, unit_price, amount, remark) VALUES(?,1,?,100.5,200,?,1.0,10,10,?)",
                     (ml, f"G{k}", None if k == 1 else 2, "待复尺" if k == 1 else ""))
    conn.commit()
    data, missing = exports_order.collect_order_sheet(conn, oid)
    joined = "；".join(missing)
    assert "交货日期不是 YYYY-MM-DD" in joined and "9月20日" in joined
    assert "1 行的数量" in joined and "2 份料单" in joined
    assert data["total_qty"] is None                       # 缺数量 → 合计数量空着
    assert data["items"][0]["width_mm"] == 100.5
    assert "G1：待复尺" in data["requirements"]
    conn.close()


def test_unpriced_lines_fall_back_to_latest_quote():
    """料单不带价 → 取最新一版报价里算得出的行；算不出的仍是缺项（2026-09-05 第 2 条）。"""
    conn = db.connect(":memory:")
    oid = _seed(conn, priced=False)
    st = exports_order.price_status(conn, oid)
    assert st == {"lines": 2, "unpriced": 2, "quote_covers": 0, "missing": 2, "has_quote": False,
                  "contract_rows": 0, "contract_unpriced": 0}
    data, missing = exports_order.collect_order_sheet(conn, oid)
    assert "2 行的金额" in "；".join(missing) and data["total_amount"] is None

    _save_quote(conn, oid, needs_input=True)
    st = exports_order.price_status(conn, oid)
    assert st["quote_covers"] == 1 and st["missing"] == 1 and st["has_quote"]

    _save_quote(conn, oid)
    st = exports_order.price_status(conn, oid)
    assert st["missing"] == 0 and st["quote_covers"] == 2
    data, missing = exports_order.collect_order_sheet(conn, oid)
    assert missing == [] and data["priced_from_quote"] == 2
    assert data["items"][0]["unit_price"] == 100 and data["items"][0]["amount"] == 75.44
    # 第二行含加价：有效单价 = 金额 / 计费面积
    assert data["items"][1]["amount"] == 534.89 and data["items"][1]["unit_price"] == 110
    assert data["total_amount"] == 610.33
    conn.close()


def test_quote_never_overrides_material_prices():
    conn = db.connect(":memory:")
    oid = _seed(conn, priced=True)
    _save_quote(conn, oid)
    data, _ = exports_order.collect_order_sheet(conn, oid)
    assert data["items"][1]["amount"] == 486.26 and data["priced_from_quote"] == 0
    conn.close()


def test_unknown_order():
    conn = db.connect(":memory:")
    with pytest.raises(ValueError, match="没有 id"):
        exports_order.collect_order_sheet(conn, 999)
    conn.close()


def test_zh_date_keeps_dirty_values():
    assert exports_order.zh_date("2026-08-11") == "2026 年 08 月 11 日"
    assert exports_order.zh_date("") == "    年    月    日"
    assert exports_order.zh_date("", blank="") == ""
    assert exports_order.zh_date("9月20日") == "9月20日"


# ---------------------------------------------------------------- 合同价档回落（2026-09-06）
#
# 用户：「导出订单的明细在 docs 里的合同模板和大合同模板里面有。」实测 samples 那份签回的
# 加工承揽合同：表体是「产品名称 + X 米以内具体尺寸见料单 + 面积/单价/金额」，高度/宽度/数量
# 三列全空——与大合同产品表同一粒度。所以没有料单时，产品表应当取合同价档。

def _seed_contract_only(conn):
    """只有合同、没有料单。合计**故意不等于**价档行之和（真合同里含附加计费行）。"""
    import json

    oid, _ = order_ops.create_order(conn, customer="山东冠鲁百川幕墙有限公司",
                                    contract_no="20260814051-1", order_date="2026-08-14",
                                    delivery_date="2026-09-04")
    price_rows = [
        {"product_config": "10mm超白双银Low-E钢化", "size_tier": "6米以内具体尺寸见料单",
         "area_m2": 189.3, "unit_price": 370.0, "amount": 70041.0},
        {"product_config": "8mm超白双银Low-E钢化", "size_tier": "3米以内具体尺寸见料单",
         "area_m2": 43.7, "unit_price": 275.0, "amount": 12017.5},
    ]
    extra_rows = [{"name": "粘附框共计156.55米", "qty": 156.55, "unit": "米",
                   "unit_price": 15.0, "amount": 2348.25}]
    conn.execute(
        "INSERT INTO contracts(order_id, contract_no, price_rows_json, extra_rows_json,"
        " total_area_m2, total_amount, deposit, requirements_text)"
        " VALUES(?,?,?,?,?,?,?,?)",
        (oid, "20260814051-1", json.dumps(price_rows, ensure_ascii=False),
         json.dumps(extra_rows, ensure_ascii=False), 233.0, 84406.75, 19000.0, "精磨四边"))
    conn.commit()
    return oid


def test_contract_price_rows_are_the_detail_when_there_is_no_material_list():
    conn = db.connect(":memory:")
    oid = _seed_contract_only(conn)
    data, missing = exports_order.collect_order_sheet(conn, oid)

    assert data["items"] == [], "没有料单就不该凭空造逐片明细"
    assert [r["config"] for r in data["contract_items"]] == ["10mm超白双银Low-E钢化", "8mm超白双银Low-E钢化"]
    assert data["contract_items"][0]["size_tier"] == "6米以内具体尺寸见料单"
    assert [r["name"] for r in data["contract_extras"]] == ["粘附框共计156.55米"]
    # 合计取合同上签过字的原值：价档行之和是 82058.5，合同上写的是 84406.75（含附加行）
    assert data["total_amount"] == 84406.75 and data["total_area"] == 233.0
    assert data["deposit"] == 19000 and data["balance"] == 65406.75
    assert data["products"] == ["10mm超白双银Low-E钢化", "8mm超白双银Low-E钢化"]
    joined = "、".join(missing)
    assert "产品表取自合同里的价档" in joined and "逐片尺寸以料单为准" in joined
    assert "明细行" not in joined, "有合同价档就不该再报「没有明细行」"
    conn.close()


def test_material_lines_win_over_contract_price_rows():
    """有料单就用料单——它更细、能逐片核对；合同价档只是没有料单时的退路。"""
    import json

    conn = db.connect(":memory:")
    oid = _seed(conn)
    conn.execute("UPDATE contracts SET price_rows_json = ? WHERE order_id = ?",
                 (json.dumps([{"product_config": "不该被用到", "amount": 999.0}]), oid))
    conn.commit()
    data, _ = exports_order.collect_order_sheet(conn, oid)
    assert data["contract_items"] == [] and len(data["items"]) == 2
    assert data["total_amount"] == 561.7, "合计仍按料单算，没被合同价档顶掉"
    conn.close()


def test_price_status_reports_contract_rows_so_the_page_can_let_it_through():
    conn = db.connect(":memory:")
    oid = _seed_contract_only(conn)
    status = exports_order.price_status(conn, oid)
    assert status["lines"] == 0 and status["contract_rows"] == 2 and status["contract_unpriced"] == 0
    # 有料单时不去看合同价档
    assert exports_order.price_status(conn, _seed(conn))["contract_rows"] == 0
    conn.close()


def test_no_material_list_and_no_contract_still_says_so():
    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer="甲", contract_no="N9", order_date="2026-09-06")
    _data, missing = exports_order.collect_order_sheet(conn, oid)
    assert "明细行（这个合同号名下既没有料单明细，也没有合同价档）" in missing
    conn.close()
