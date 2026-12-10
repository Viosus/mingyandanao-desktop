"""返利明细页签那张返利审批表（2026-12-07 用户第 6 条）：几格怎么算、带出什么、存与扔、看价闸门、下载那一份的版式。

数照厂里填好的那两份（`docs/返利审批表/`，不进 git）：3356 × 782 × 1 片 → 结算面积 2.6244，返利单价 155 → 返利总计 406.782
（不取整、显示两位）。
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from bll import rebate_form as rf


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(str(tmp_path / "rebate.db"))
    yield c
    c.close()


def _order(conn, *, customer="某某玻璃有限公司", project="某某项目") -> int:
    oid = int(conn.execute("INSERT INTO orders(order_no, customer, project_name) VALUES(?,?,?)",
                           ("JX260001001", customer, project)).lastrowid)
    conn.commit()
    return oid


# ---------------------------------------------------------------- 几格怎么算

def test_area_and_total_follow_the_factorys_filled_forms() -> None:
    row = rf.Row("8mm超白彩釉钢化", "3356", "782", "1", "675", "155")
    assert rf.area(row) == Decimal("2.6244")
    assert rf.rebate_total(row) == Decimal("406.782")              # 不取整
    assert rf.fmt(rf.rebate_total(row), 2) == "406.78" and rf.fmt(rf.area(row), 4) == "2.6244"
    big = rf.Row("x", "4077", "2465", "1", "675", "155")
    assert rf.area(big) == Decimal("10.0498") and rf.fmt(rf.rebate_total(big), 2) == "1,557.72"


def test_small_pieces_bill_the_minimum_area_and_missing_values_stay_blank() -> None:
    small = rf.Row("x", "300", "400", "2", "500", "100")
    assert rf.area(small, 0.5) == Decimal("1.0000") and rf.area(small) == Decimal("0.2400")
    no_height = rf.Row("x", "", "400", "2", "500", "100")
    assert rf.area(no_height) is None and rf.rebate_total(no_height) is None
    no_rebate = rf.Row("x", "300", "400", "2", "500", "")
    assert rf.area(no_rebate) is not None and rf.rebate_total(no_rebate) is None
    rebate = rf.Rebate(order_id=1, rows=[small, no_rebate], min_area=0.5)
    qty, area, total = rf.totals(rebate)
    assert qty == Decimal("4") and area == Decimal("2.0000") and total is None     # 有一行缺返利单价：返利总计合计空着


def test_rows_with_the_same_product_next_to_each_other_share_one_cell() -> None:
    rows = [rf.Row("A"), rf.Row("A"), rf.Row("B"), rf.Row(""), rf.Row(""), rf.Row("A")]
    assert rf.groups(rows) == [(0, 2), (2, 1), (3, 1), (4, 1), (5, 1)]


# ---------------------------------------------------------------- 带出、存、扔

def _final_contract(monkeypatch, tmp_path, pieces, head=None):
    from bll.rules import contract_diff
    from bll.store import blobs, customer_overview

    path = tmp_path / "已制合同.xlsx"
    path.write_bytes(b"x")
    monkeypatch.setattr(customer_overview, "final_contract_rows",
                        lambda conn, oid: [{"id": 77, "file_name": "已制合同.xlsx"}])
    monkeypatch.setattr(blobs, "materialize", lambda conn, row, **_kw: (str(path), ""))
    doc = contract_diff.ContractDoc(path=str(path), name="已制合同.xlsx", ok=True, head=head or {},
                                    pieces=[contract_diff.Piece(product=p[0], glass_no="", height=p[1], width=p[2],
                                                                qty=p[3], area=None, unit_price=p[4], amount=None)
                                            for p in pieces])
    monkeypatch.setattr(contract_diff, "read_contract", lambda p, name="": doc)


def test_build_carries_the_final_contract_and_saved_edits_win_until_rebuilt(conn, monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(rf, "price_ok", lambda: True)
    oid = _order(conn)
    _final_contract(monkeypatch, tmp_path, [("12mm超白钢化", 5844.0, 300.0, 1.0, 1600.0)],
                    head={"customer": "天津某某建筑工程有限公司", "project_name": "某某示范区"})
    got = rf.build(conn, oid)
    assert got.source == rf.FROM_FINAL.format(name="已制合同.xlsx") and not got.edited
    assert (got.customer, got.project) == ("天津某某建筑工程有限公司", "某某示范区")
    assert [(r.product, r.height, r.width, r.qty, r.contract_price, r.rebate_price) for r in got.rows] == [
        ("12mm超白钢化", "5844", "300", "1", "1600", "")]               # 返利单价不编：空着
    got.rows[0].rebate_price = "100"
    got.rows.append(rf.Row("加的一行", "1000", "1000", "1", "", ""))
    assert rf.save(conn, oid, got) == rf.SAVED
    again = rf.build(conn, oid)
    assert again.edited and again.source == rf.FROM_EDITED
    assert [r.rebate_price for r in again.rows] == ["100", ""] and len(again.rows) == 2
    assert rf.forget(conn, oid) == rf.REBUILT
    fresh = rf.build(conn, oid)
    assert not fresh.edited and len(fresh.rows) == 1 and fresh.rows[0].rebate_price == ""


def test_build_falls_back_to_the_orders_own_lines_and_says_when_there_is_nothing(conn, monkeypatch) -> None:
    from bll import exports_order
    from bll.store import customer_overview

    monkeypatch.setattr(rf, "price_ok", lambda: True)
    monkeypatch.setattr(customer_overview, "final_contract_rows", lambda conn, oid: [])
    oid = _order(conn)
    monkeypatch.setattr(exports_order, "collect_order_sheet", lambda c, o: (
        {"items": [{"product_config": "6mm白玻钢化", "height_mm": 1200.0, "width_mm": 800.0, "qty": 3,
                    "unit_price": 200}]}, []))
    got = rf.build(conn, oid)
    assert got.source == rf.FROM_ORDER and (got.customer, got.project) == ("某某玻璃有限公司", "某某项目")
    assert [(r.product, r.height, r.width, r.qty, r.contract_price) for r in got.rows] == [
        ("6mm白玻钢化", "1200", "800", "3", "200")]
    monkeypatch.setattr(exports_order, "collect_order_sheet", lambda c, o: ({"items": []}, []))
    empty = rf.build(conn, oid)
    assert empty.rows == [] and empty.said == rf.NOTHING and empty.customer == "某某玻璃有限公司"


def test_rebate_prices_typed_in_the_erp_window_are_carried_by_product_and_price() -> None:
    rows = [rf.Row("A", contract_price="675"), rf.Row("A", contract_price="700"), rf.Row("B", contract_price="1")]
    rf._fill_rebates(rows, [{"product": "A", "price": 675.0, "rebate": "155"},   # noqa: SLF001
                            {"product": "A", "price": 700.0, "rebate": "160"},
                            {"product": "B", "price": None, "rebate": "9"}])
    assert [r.rebate_price for r in rows] == ["155", "160", "9"]
    two = [rf.Row("C", contract_price="")]
    rf._fill_rebates(two, [{"product": "C", "price": 1.0, "rebate": "5"},        # noqa: SLF001
                           {"product": "C", "price": 2.0, "rebate": "6"}])
    assert two[0].rebate_price == ""                                              # 对上几个不一样的：不猜


def test_without_price_permission_nothing_is_read_or_written(conn, monkeypatch) -> None:
    monkeypatch.setattr(rf, "price_ok", lambda: False)
    oid = _order(conn)
    got = rf.build(conn, oid)
    assert got.rows == [] and got.said == rf.NO_PRICE_SAID and got.customer == ""
    assert rf.save(conn, oid, rf.Rebate(order_id=oid, rows=[rf.Row("A", "1", "1", "1", "1", "1")])) == rf.NO_PRICE_SAID
    assert conn.execute("SELECT COUNT(*) FROM form_drafts WHERE form_key = ?", (rf.FORM_KEY,)).fetchone()[0] == 0


def test_printable_html_escapes_text_and_merges_the_product_cells() -> None:
    rb = rf.Rebate(order_id=1, customer="<某某>", project="项目", min_area=None,
                   rows=[rf.Row("A", "3356", "782", "1", "675", "155"), rf.Row("A", "3356", "782", "1", "675", "155")])
    html = rf.printable_html(rb)
    assert "&lt;某某&gt;" in html and "rowspan=2" in html and "406.78" in html and "813.56" in html
    for label in rf.APPROVALS:
        assert label in html


# ---------------------------------------------------------------- 下载那一份

def test_the_downloaded_workbook_writes_formulas_and_their_values(monkeypatch, tmp_path) -> None:
    from openpyxl import load_workbook

    from bll.exports_contract import price_free
    from bll.exports_rebate_xls import render_rebate

    rows = [rf.Row("8mm超白彩釉钢化", "3356", "782", "1", "675", "155"),
            rf.Row("8mm超白彩釉钢化", "4077", "1006", "1", "675", "155"),
            rf.Row("6mm超白钢化", "300", "400", "2", "500", "")]
    rb = rf.Rebate(order_id=1, customer="某某玻璃有限公司", project="某某项目", rows=rows, min_area=0.5)
    with price_free():
        out, said = render_rebate(rb, out_path=tmp_path / "返利.xlsx")
    assert "2 种产品 / 3 行" in said
    ws = load_workbook(out).active
    assert ws["B2"].value == "某某玻璃有限公司" and ws["B3"].value == "某某项目"
    assert ws["E5"].value == "=ROUND(MAX(ROUND(B5*C5/1000000,4),0.5)*D5,4)" and ws["H5"].value == '=IF(G5="","",E5*G5)'
    assert "A5:A6" in {str(r) for r in ws.merged_cells.ranges}                     # 同一种产品并成一格
    assert ws["A8"].value == "合计" and ws["D8"].value == 4 and ws["E8"].value == "=SUM(E5:E7)"
    assert ws["A9"].value == rf.APPROVALS[0] and "B9:H9" in {str(r) for r in ws.merged_cells.ranges}
    cached = load_workbook(out, data_only=True).active
    assert [cached[f"E{r}"].value for r in (5, 6, 7, 8)] == [2.6244, 4.1015, 1.0, 7.7259]
    assert cached["H5"].value == pytest.approx(406.782) and cached["H7"].value is None
    assert cached["H8"].value is None                                              # 有一行缺返利单价：合计不写数


def test_the_download_needs_price_permission(monkeypatch, tmp_path) -> None:
    from bll.auth import service
    from bll.exports_rebate_xls import render_rebate

    monkeypatch.setattr(service, "can_see_price", lambda *a, **k: False)
    with pytest.raises(PermissionError):
        render_rebate(rf.Rebate(order_id=1, rows=[rf.Row("A", "1", "1", "1", "1", "1")]), out_path=tmp_path / "x.xlsx")


def test_the_template_carries_only_placeholders_and_no_sample_numbers() -> None:
    from openpyxl import load_workbook

    ws = load_workbook(Path(__file__).resolve().parents[1] / "templates" / "返利审批表.xlsx").active
    values = [ws.cell(r, c).value for r in range(1, ws.max_row + 1) for c in range(1, ws.max_column + 1)]
    assert "{{customer}}" in values and "{{project}}" in values
    assert not [v for v in values if isinstance(v, (int, float))], "预印的 0 留着就成了「这一单不返利」"
    assert ws.print_title_rows and ws.page_setup.orientation == "portrait"


def test_erp_rebates_are_recorded_under_the_contract_product_names() -> None:
    from types import SimpleNamespace

    from bll.erp_api import order_push

    plan = SimpleNamespace(
        lines=[{"product": "8mm超白钢化+12A+8mm超白钢化"}, {"product": "8mm超白钢化+12A+8mm超白钢化"},
               {"product": "6mm白玻"}],
        new_contract=[SimpleNamespace(product="8mm超白钢化+12A(结)+8mm超白钢化", price=675.0, rebate="155", rows=[0, 1]),
                      SimpleNamespace(product="6mm白玻", price=100.0, rebate="", rows=[2])])
    assert order_push.rebates_of(plan) == [{"product": "8mm超白钢化+12A+8mm超白钢化", "price": 675.0, "rebate": "155"}]
