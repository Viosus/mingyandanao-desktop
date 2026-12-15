# -*- coding: utf-8 -*-
"""大厂的生产加工单直入 ERP（2026-12-07 用户第 5 条：「旗滨的单子要能直入 ERP」；拍板「单子上写了价照单子；没写的照这家客户的
约定价；还填不出的在录单窗里人填」）。

钉的是：
- 「单据格式」读法能写「标签右边第N格」（旗滨发单的那家公司写在「订单编号」后面第二格，没有标签）与「加工要求：订单说明」；
  合并格打开时一片格子写着同一个值，数「第几格」只算一格；
- 已制合同里放大厂的生产加工单工作簿：合同读法读不出逐片就照单据格式读成待录入单（需方、项目、交货日期、逐片带图号、
  单价取自汇总、订单说明拆成加工要求）；单价不再在读的那一步拦（`content_problems`），录单窗那一条拦着、人填了才放行；
- 同一单「已制合同」里的委托加工合同：按加工单核单价（对不上清空、两边都摆）、补合同号、「调弧费 200元/个」记成数量空着的附加计费；
  甲方不是同一家不碰；
- 单价还空着的照这家客户的约定价补（价目表照报价那一套挑），和合同对不上的那几行不补；
- 录单窗：单价空着 / 对不上 / 照约定价补的那几格能填，同一张加工单同一种玻璃一起换、不跨加工单；附加计费没写几个的那一格能填；
- 真样本（`docs/大公司/旗滨/`，不进 git，没有就跳过）：93 行，十六张加工单与合同逐张对上。
全在假 ERP 与临时库上，零联网、零模型。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll.erp_api import client_contract, from_contract, order_push  # noqa: E402
from bll.erp_api.session import ErpSession  # noqa: E402
from bll.knowledge import doc_formats  # noqa: E402
from bll.store import db  # noqa: E402
from tests.erp_fake import URL, FakeErp  # noqa: E402
from tests.every_row import every_row

QIBIN = ROOT / "docs" / "大公司" / "旗滨"
PROF = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&",
                "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01",
                                   "MinMJ": 0.5},
                "approve_until": "F"}}


def _qibin_book(tmp_path: Path, *, merged: bool = True) -> Path:
    """两张加工单 + 汇总，样子照着旗滨那份（字是编的）：发单的公司写在「订单编号」后面第二格、没有标签。"""
    from openpyxl import Workbook

    wb = Workbook()
    orders = {"M1": ("6mm白玻", "1.磨边：精磨四边\n2.标签贴室外右下角",
                     [("X1", "A-1", "1000*2000", 2, 4.0, "T-1"), ("X1", "A-2", "800*900", 1, 0.72, "T-2")]),
              "M2": ("6mm白玻", "1.磨边：精磨四边\n3.木箱包装",
                     [("X2", "B-1", "1000*2000", 1, 2.0, "T-3")])}
    first = True
    for name, (config, notes, rows) in orders.items():
        ws = wb.active if first else wb.create_sheet()
        first = False
        ws.title = name
        ws.append(["生产加工单"])
        ws.append(["订单编号：", "", name, "", "", "", "", "沧州耀达玻璃制品有限公司", "", "MES单据号：", "J-1"])
        if merged:
            ws.merge_cells("C2:G2")
            ws.merge_cells("H2:I2")
        ws.append(["项目名称：", "", "旗滨某某项目", "", "", "", "", "销售订单：", "", "XS-01"])
        ws.append(["制单日期：", "", "2026-11-24", "", "", "", "", "交货日期：", "", "2027-01-02 00:00:00"])
        ws.append(["产品名称：", "", config])
        ws.append(["订单说明：", "", notes])
        ws.append(["箱号", "标签", "产品规格", "片数", "面积", "图号", "说明"])
        for box, no, size, qty, area, drawing in rows:
            ws.append([box, no, size, qty, area, drawing, ""])
    ws = wb.create_sheet("汇总")
    ws.append(["单号", "产品名称", "箱号", "标签", "宽度", "高度", "片数", "面积", "图号", "单价", "总价"])
    ws.append(["M1", "6mm白玻", "X1", "A-1", 1000, 2000, 2, 4.0, "T-1", 120, 480])
    ws.append(["M1", "6mm白玻", "X1", "A-2", 800, 900, 1, 0.72, "T-2", 120, 86.4])
    ws.append(["M2", "6mm白玻", "X2", "B-1", 1000, 2000, 1, 2.0, "T-3", 150, 300])
    path = tmp_path / "旗滨生产加工单.xlsx"
    wb.save(path)
    return path


# ---------------------------------------------------------------- 读法「标签右边第N格」

def test_a_reading_can_take_the_nth_value_right_of_a_label() -> None:
    body = ("读法：\n- 认这种单据：某某玻璃；生产加工单\n- 编号：标签\n- 宽×高：产品规格\n"
            "- 需方：订单编号右边第2格\n- 客户单号：订单编号\n- 加工要求：订单说明\n")
    fmt, bad = doc_formats.parse(body, title="样子")
    assert bad == []
    assert fmt.of("customer") == ("订单编号",) and fmt.nth_of("customer", "订单编号") == 2
    assert fmt.nth_of("order_ref", "订单编号") == 1, "同一个标签给另一条用，照旧是第 1 格"
    assert fmt.of("requirements") == ("订单说明",)
    assert doc_formats.parse(body.replace("右边第2格", "右边第二格"))[0].nth_of("customer", "订单编号") == 2
    _f, bad = doc_formats.parse(body.replace("宽×高：产品规格", "宽×高：产品规格右边第2格"))
    assert any("不能写「右边第几格」" in b for b in bad), "表里的一列不能这么写"
    _f, bad = doc_formats.parse(body.replace("右边第2格", "右边第12格"))
    assert any("最多数到第" in b for b in bad)


@every_row("merged", [True, False])
def test_the_qibin_page_reads_the_unlabelled_customer_and_the_order_notes(tmp_path, merged) -> None:
    from bll.parsers import format_sheet

    fmt = next(f for f in doc_formats.load() if f.title.startswith("旗滨"))
    got = format_sheet.read_file(_qibin_book(tmp_path, merged=merged), formats=[fmt])
    assert got.first("customer") == "沧州耀达玻璃制品有限公司", "合并格一片格子写着同一个值只算一格"
    assert got.first("order_ref") == "XS-01"
    assert "精磨四边" in got.first("requirements")
    assert [ln.unit_price for ln in got.lines] == [120, 120, 150], "单价取自汇总"


# ---------------------------------------------------------------- 读成待录入单

def test_a_big_company_workbook_becomes_a_draft_for_erp(tmp_path) -> None:
    draft, said = from_contract.draft_from_file(_qibin_book(tmp_path), "旗滨生产加工单.xlsx")
    assert said == "" and draft is not None
    assert draft["read_by"] == from_contract.FORMAT_READ and draft["format_title"].startswith("旗滨")
    assert (draft["customer"], draft["project_name"], draft["delivery_date"], draft["customer_order_no"]) == \
        ("沧州耀达玻璃制品有限公司", "旗滨某某项目", "2027-01-02", "XS-01")
    assert [(i["glass_no"], i["width_mm"], i["height_mm"], i["qty"], i["unit_price"], i["drawing_no"], i["sheet"])
            for i in draft["items"]] == [("A-1", "1000", "2000", "2", "120", "T-1", "M1"),
                                         ("A-2", "800", "900", "1", "120", "T-2", "M1"),
                                         ("B-1", "1000", "2000", "1", "150", "T-3", "M2")]
    assert draft["requirements"] == ["1.磨边：精磨四边", "2.标签贴室外右下角", "3.木箱包装"], "订单说明拆成一行一条、去重"


def test_unit_price_is_no_longer_required_to_read_a_contract() -> None:
    from types import SimpleNamespace

    doc = SimpleNamespace(head={"customer": "某某"}, pieces=[SimpleNamespace(product="6mm白玻", width=1, height=2,
                                                                           qty=1, unit_price=None)])
    assert from_contract.content_problems(doc) == [], "单价交给约定价与录单窗"
    doc.pieces[0].width = None
    assert from_contract.content_problems(doc) == ["第 1 行没写宽"]


# ---------------------------------------------------------------- 委托加工合同核单价

GRID = [["序号", "货品名称、型号", "货品名称、型号", "长*宽mm", "数量\n(平米)", "产品单价\n(元/平米)", "总价(元)", "备注"],
        ["1", "6mm白玻", "6mm白玻", "详见加工单", "4.72", "120", "566.4", ""],
        ["2", "6mm白玻", "6mm白玻", "详见加工单", "2.0", "160", "320", ""],
        ["", "调弧费", "调弧费", "", "", "200元/个", "", ""],
        ["合计", "合计", "合计", "合计", "——", "", "886.4", ""],
        ["6mm白玻", "6mm白玻", "6mm白玻", "6mm白玻", "", "50", "", "去料膜玻"]]
TEXT = "某某玻璃委托加工合同\n合同编号：WT-2026-01\n甲方:  沧州耀达玻璃制品有限公司\n乙方:  本厂"


def test_the_client_contract_checks_prices_and_adds_the_per_piece_fee(tmp_path) -> None:
    cc = client_contract.parse(TEXT, [("表格1", GRID)])
    assert (cc.party_a, cc.contract_no, len(cc.rows)) == ("沧州耀达玻璃制品有限公司", "WT-2026-01", 2)
    assert [(f.name, f.unit, f.price) for f in cc.fees] == [("调弧费", "个", 200.0)], "合计之后的几行不录"
    draft, _ = from_contract.draft_from_file(_qibin_book(tmp_path), "旗滨生产加工单.xlsx")
    assert client_contract.same_party(cc, draft["customer"])
    assert not client_contract.same_party(cc, "别的公司")
    out, tally = client_contract.apply(draft, cc)
    assert tally == {"checked": 2, "filled": 0, "differ": 1, "unmatched": 0}
    m1, m2 = out["items"][:2], out["items"][2]
    assert [i["unit_price"] for i in m1] == ["120", "120"], "第一张加工单与合同对得上，照旧"
    assert m2["unit_price"] == "" and m2["price_note"] == "单子上写 150，合同上写 160", "对不上的清空、两边都摆"
    assert out["customer_contract_no"] == "WT-2026-01"
    assert out["contract_extras"] == [{"name": "调弧费", "qty": "", "unit": "个", "unit_price": "200", "amount": ""}]
    assert draft["items"][2]["unit_price"] == "150", "传进来的那一份不改"


def test_a_blank_price_is_filled_from_the_client_contract() -> None:
    cc = client_contract.parse(TEXT, [("表格1", GRID)])
    draft = {"customer": "", "items": [{"product_config": "6mm白玻", "area_m2": "2", "unit_price": "", "sheet": "M2"}]}
    out, tally = client_contract.apply(draft, cc)
    assert out["customer"] == "沧州耀达玻璃制品有限公司", "需方空着由合同的甲方补"
    assert (out["items"][0]["unit_price"], out["items"][0]["price_from"]) == ("160", "合同")
    assert tally["filled"] == 1


# ---------------------------------------------------------------- 约定价

def test_agreed_prices_fill_only_the_blank_rows(tmp_path) -> None:
    conn = db.connect(tmp_path / "erpf.db")
    try:
        cid = conn.execute("INSERT INTO customers(name) VALUES(?)", ("沧州耀达玻璃制品有限公司",)).lastrowid
        book = conn.execute("INSERT INTO price_books(name, customer_id, enabled) VALUES(?,?,1)",
                            ("耀达约定价", cid)).lastrowid
        conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(?,?,?)",
                     (book, "6mm白玻", 135))
        conn.commit()
        draft = {"customer": "沧州耀达玻璃制品有限公司", "items": [
            {"product_config": "6mm白玻", "width_mm": "1000", "height_mm": "2000", "qty": "1", "unit_price": ""},
            {"product_config": "6mm白玻", "width_mm": "1000", "height_mm": "2000", "qty": "1", "unit_price": "",
             "price_note": "单子上写 150，合同上写 160"},
            {"product_config": "6mm白玻", "width_mm": "1000", "height_mm": "2000", "qty": "1", "unit_price": "150"}]}
        out = from_contract.agreed_prices(conn, draft)
        assert (out["items"][0]["unit_price"], out["items"][0]["price_from"]) == ("135", "约定价")
        assert out["items"][1]["unit_price"] == "", "单子和合同对不上的那一行问人，不照约定价补"
        assert out["items"][2]["unit_price"] == "150", "单子上写着的不动"
        assert draft["items"][0]["unit_price"] == "", "传进来的那一份不改"
    finally:
        conn.close()


# ---------------------------------------------------------------- 录单计划与录单窗

DRAFT = {
    "customer": "沧州耀达玻璃制品有限公司", "project_name": "", "salesman": "邱某", "order_date": "2026-11-24",
    "delivery_date": "2027-01-02", "requirements": ["磨边：精磨四边；"], "read_by": "format",
    "items": [{"glass_no": "A-1", "product_config": "6mm白玻", "width_mm": "1000", "height_mm": "2000", "qty": "2",
               "unit_price": "", "sheet": "M1", "drawing_no": "T-1"},
              {"glass_no": "A-2", "product_config": "6mm白玻", "width_mm": "800", "height_mm": "900", "qty": "1",
               "unit_price": "", "sheet": "M1", "drawing_no": "T-2"},
              {"glass_no": "B-1", "product_config": "6mm白玻", "width_mm": "1000", "height_mm": "2000", "qty": "1",
               "unit_price": "", "sheet": "M2", "price_note": "单子上写 150，合同上写 160"},
              {"glass_no": "C-1", "product_config": "6mm白玻", "width_mm": "600", "height_mm": "700", "qty": "1",
               "unit_price": "100", "sheet": "M3"}],
    "contract_extras": [{"name": "调弧费", "qty": "", "unit": "个", "unit_price": "200", "amount": ""}],
}


def _plan(fake: FakeErp, draft=None):
    session = ErpSession(URL, "2026017", "pw", transport=fake.transport())
    return session, order_push.make_plan(session, dict(draft or DRAFT), prof=PROF)


def test_the_plan_asks_for_missing_prices_and_takes_them_by_hand() -> None:
    session, plan = _plan(FakeErp())
    try:
        said = plan.problems()
        assert "第 1、2 行没写单价" in said and "第 3 行的单价单子和合同对不上，要人填" in said
        assert plan.lines[0]["drawing_no"] == "T-1" and plan.lines[0]["group"] == "M1"
        assert [order_push.price_editable(ln) for ln in plan.lines] == [True, True, True, False]
        assert order_push.set_price(plan, 3, "99") == "这一行的单价是单子上写的，不在这儿改"
        assert order_push.set_price(plan, 0, "零") == "单价要是大于 0 的数"
        assert order_push.set_price(plan, 0, "130") == ""
        assert [ln["price"] for ln in plan.lines] == [130.0, 130.0, None, 100.0], "同一张加工单同一种玻璃一起换，不跨加工单"
        assert [i["unit_price"] for i in plan.draft["items"][:2]] == ["130", "130"] and \
            plan.draft["items"][0]["price_from"] == "人填", "改过的写回待录入单"
        assert order_push.set_price(plan, 2, "160") == ""
        assert plan.lines[2]["price"] == 160.0 and "price_note" not in plan.draft["items"][2]
        assert not any("没写单价" in p or "要人填" in p for p in plan.problems())
        fee = plan.fees[0]
        assert order_push.fee_qty_editable(fee)
        assert any("调弧费" in p for p in plan.problems())
        assert order_push.set_fee_qty(plan, 0, "4") == ""
        assert (fee.qty, plan.draft["contract_extras"][0]["qty"]) == (4.0, "4")
    finally:
        session.close()


def test_the_dialog_lets_people_fill_the_price_and_the_fee_count() -> None:
    from PySide6.QtCore import QCoreApplication, Qt
    from PySide6.QtWidgets import QApplication

    from bll.widgets import erp_text as et
    from ui.widgets.erp_push_dialog import ErpPushDialog

    QApplication.instance() or QApplication([])
    session, plan = _plan(FakeErp())
    try:
        dlg = ErpPushDialog(plan, session=session)
        cell = dlg._lines.item(0, et.LINE_PRICE_COL)                     # noqa: SLF001
        assert cell.flags() & Qt.ItemFlag.ItemIsEditable
        assert not (dlg._lines.item(3, et.LINE_PRICE_COL).flags() & Qt.ItemFlag.ItemIsEditable), \
            "单子上写着的单价不给改"                                          # noqa: SLF001
        assert dlg._lines.item(0, et.LINE_DRAWING_COL).text() == "T-1"   # noqa: SLF001
        cell.setText("125")
        QCoreApplication.processEvents()
        assert plan.lines[0]["price"] == 125.0 and plan.lines[1]["price"] == 125.0
        assert dlg._lines.item(1, et.LINE_PRICE_COL).text() == "125"     # noqa: SLF001
        qty = dlg._fees.item(0, et.FEE_QTY_COL)                         # noqa: SLF001
        assert qty.flags() & Qt.ItemFlag.ItemIsEditable
        qty.setText("3")
        QCoreApplication.processEvents()
        assert plan.fees[0].qty == 3.0
        dlg.deleteLater()
    finally:
        session.close()


# ---------------------------------------------------------------- 真样本

def test_the_real_qibin_order_reads_in_full_and_matches_its_contract() -> None:
    books = sorted(QIBIN.glob("*.xls")) if QIBIN.is_dir() else []
    contracts = sorted(QIBIN.glob("*.docx")) if QIBIN.is_dir() else []
    if not books or not contracts:
        pytest.skip("旗滨那一单的原件不在这台机器上")
    draft, said = from_contract.draft_from_file(books[0], books[0].name)
    assert said == "" and len(draft["items"]) == 93
    assert draft["customer"] == "天津旗滨节能玻璃有限公司" and draft["project_name"] == "烟台洲际酒店"
    assert all(i["unit_price"] and i["drawing_no"] for i in draft["items"])
    cc = client_contract.read(contracts[0])
    assert cc is not None and cc.contract_no == "TJKBJN-2026-A1066" and len(cc.rows) == 16
    out, tally = client_contract.apply(draft, cc)
    assert tally == {"checked": 16, "filled": 0, "differ": 0, "unmatched": 0}
    assert [e["name"] for e in out["contract_extras"]] == ["调弧费"]
