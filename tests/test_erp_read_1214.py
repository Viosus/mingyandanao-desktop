"""明言AI 读 ERP 里的单子、照 ERP 的单汇总返利与出一张返利审批表（2026-12-14）。

用户 2026-12-14：「很多erp里面的信息不知道能不能读到，今天锦绣前程张迪尝试用明言AI读取erp中某公司11月的所有订单然后出返利审批表，
没有成功。」同日拍板：一家客户一个月的订单出返利审批表 = 所有单并成一张表（项目名称写几个项目，用「、」连）。
读法 `bll/erp_api/orders_read.py`、返利 `bll/erp_rebate.py`、工具 `bll/ai/erp_tools.py`。零联网：只用假 ERP（`tests/erp_fake.py`）。
"""

from __future__ import annotations

import json
from decimal import Decimal
from types import SimpleNamespace

import pytest

from bll import erp_rebate
from bll import rebate_form as rf
from bll.ai import company_data, erp_tools
from bll.ai.tool_names import tool_name_zh
from bll.ai.tools import TOOL_GROUPS, TOOLS
from bll.erp_api import catalog
from bll.erp_api import orders_read as rd
from bll.erp_api.session import ErpError, ErpSession
from tests.erp_fake import URL, FakeErp

KUNSHAN = {"CTNo": "02001", "CTName": "昆山某某玻璃有限公司", "CTFName": "昆山某某", "Placed": "T"}
KUNSHAN_2 = {"CTNo": "02002", "CTName": "昆山某某玻璃有限公司二厂", "CTFName": "某某二厂", "Placed": "T"}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(catalog, "_load_cache", lambda *a, **k: None)          # 客户档案每次现取（别吃别的用例的缓存）
    monkeypatch.setattr(company_data, "_CACHE", {})
    monkeypatch.setattr(rf, "_min_area", lambda: None)


@pytest.fixture
def seeing(monkeypatch):
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: True)


@pytest.fixture
def blind(monkeypatch):
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: False)


def _fake() -> FakeErp:
    fake = FakeErp()
    fake.customers += [dict(KUNSHAN), dict(KUNSHAN_2)]
    return fake


def _session(fake: FakeErp) -> ErpSession:
    return ErpSession(URL, "2026017", "pw", transport=fake.transport())


def _line(name, w, h, n, *, price=500.0, fl=0.0, tno="", tid="", pf=0.0, item=""):
    return {"ItemName": name, "Length": w, "Width": h, "Num": n, "Price": price, "FLPrice": fl, "TransNo": tno,
            "TransID": tid, "PFPrice": pf, "Item": item}


def _month(fake: FakeErp) -> None:
    """昆山某某 11 月两单（各一个项目）、12 月一单；二厂（名字里含「昆山某某玻璃有限公司」）11 月一单。"""
    fake.add_contract("S2611010001", "02001", KUNSHAN["CTName"], [
        {"LID": 501, "DJNo": "S2611010001", "ItemID": 186, "ItemName": "8mm超白钢化", "Price": 500.0, "FLPrice": 100.0},
        {"LID": 502, "DJNo": "S2611010001", "ItemID": 187, "ItemName": "12mm超白钢化", "Price": 600.0, "FLPrice": 100.0},
    ])
    fake.add_order("JX261103001", [_line("8mm超白钢化", 1000, 2000, 1, fl=100.0, tno="S2611010001", tid="501"),
                                   _line("12mm超白钢化", 500, 1000, 1, price=600.0, fl=80.0, tno="S2611010001", tid="502")],
                   ctno="02001", ctname=KUNSHAN["CTName"], project="项目甲", day="2026-11-03", JHDate="2026-11-20")
    fake.add_order("JX261128001", [_line("8mm超白钢化", 1000, 1000, 2, fl=100.0, tno="S2611010001", tid="501",
                                         pf=480.0),
                                   _line("6mm白玻", 1000, 1000, 1, price=300.0, fl=50.0)],
                   ctno="02001", ctname=KUNSHAN["CTName"], project="项目乙", day="2026-11-28", JHDate="2026-12-05")
    fake.add_order("JX261202001", [_line("8mm超白钢化", 1000, 1000, 1, fl=100.0, tno="S2611010001", tid="501")],
                   ctno="02001", ctname=KUNSHAN["CTName"], project="项目甲", day="2026-12-02", JHDate="2026-12-10")
    fake.add_order("JX261110001", [_line("8mm超白钢化", 1000, 1000, 1, fl=30.0)],
                   ctno="02002", ctname=KUNSHAN_2["CTName"], project="二厂项目", day="2026-11-10")


# ================================================================ 读订单清单

def test_one_customer_one_month_is_read_by_customer_number_and_date():
    fake = _fake()
    _month(fake)
    with _session(fake) as s:
        got = rd.list_orders(s, customer="昆山某某", since="2026-11-01", until="2026-11-30")
    assert got.customer["CTNo"] == "02001" and got.dropped == 0
    assert [o["order_no"] for o in got.orders] == ["JX261128001", "JX261103001"]          # 新的在前
    assert got.orders[0]["project"] == "项目乙" and got.orders[0]["state"] == "已审核"
    sent = [r for r in fake.calls if r[1] == "/SellOrder/List"]
    assert sent, "按客户编号与日期筛过一次清单"


def test_what_the_server_sends_back_is_checked_again_row_by_row():
    """服务端筛得不准（按名字包含、或干脆没筛）：别家（名字里含这家）与范围外的单在本地丢掉、记个数。"""
    fake = _fake()
    _month(fake)
    fake.loose_filter = True
    with _session(fake) as s:
        got = rd.list_orders(s, customer="昆山某某玻璃有限公司", since="2026-11-01", until="2026-11-30")
    assert [o["order_no"] for o in got.orders] == ["JX261128001", "JX261103001"]
    assert got.dropped == 2                                                                 # 二厂那一单、12 月那一单


def test_delivery_date_filters_by_the_delivery_date():
    fake = _fake()
    _month(fake)
    with _session(fake) as s:
        got = rd.list_orders(s, customer="02001", since="2026-12-01", until="2026-12-31", date_type="交期")
    assert got.date_type == "交货日期"
    assert [o["order_no"] for o in got.orders] == ["JX261202001", "JX261128001"]


def test_a_customer_that_is_not_one_archive_is_asked_not_picked():
    fake = _fake()
    fake.customers += [{"CTNo": "02003", "CTName": "苏州某某", "CTFName": "某某二厂", "Placed": "T"}]
    _month(fake)
    with _session(fake) as s:
        many = rd.list_orders(s, customer="某某二厂", since="2026-11-01", until="2026-11-30")
        none = rd.list_orders(s, customer="完全对不上的名字", since="2026-11-01", until="2026-11-30")
    assert many.orders == [] and many.customer is None and "认不定" in many.said
    assert {c["CTNo"] for c in many.candidates} == {"02002", "02003"}
    assert none.orders == [] and none.candidates == [] and "没有「完全对不上的名字」" in none.said
    assert not [p for p in fake.paths() if p == "/SellOrder/List"], "客户认不定时一张单都不读"


def test_without_a_range_or_order_numbers_nothing_is_read():
    fake = _fake()
    with _session(fake) as s:
        got = rd.list_orders(s, customer="昆山某某")
        wrong = rd.list_orders(s, since="2026-11-30", until="2026-11-01")
        huge = rd.list_orders(s, since="2025-01-01", until="2026-11-30")
    assert got.said == rd.NEED_RANGE and got.orders == []
    assert "早于" in wrong.said and "超过" in huge.said
    assert "/SellOrder/List" not in fake.paths()


def test_order_numbers_are_read_one_by_one_and_missing_ones_are_named():
    fake = _fake()
    _month(fake)
    with _session(fake) as s:
        got = rd.list_orders(s, order_nos=["JX261103001", "JX269999999"])
    assert [o["order_no"] for o in got.orders] == ["JX261103001"] and "ERP 里没有 JX269999999" in got.said


def test_lines_read_width_and_height_the_erp_way_round():
    fake = _fake()
    _month(fake)
    with _session(fake) as s:
        lines = rd.order_lines(s, "JX261103001")
    assert lines[0]["width_mm"] == 1000 and lines[0]["height_mm"] == 2000 and lines[0]["contract_no"] == "S2611010001"
    assert rd.placed_zh("2") == "审核中" and rd.placed_zh("Z") == "状态认不出" and rd.placed_zh("") == "未提供"


# ================================================================ 返利

def test_rebate_follows_the_contract_and_leaves_disagreeing_rows_blank():
    fake = _fake()
    _month(fake)
    with _session(fake) as s:
        got = erp_rebate.collect(s, customer="昆山某某", since="2026-11-01", until="2026-11-30")
    first, second = got.orders[1], got.orders[0]                                    # JX261103001、JX261128001
    assert first.order_no == "JX261103001"
    # 8mm：订单行与合同行都是 100 → 100；12mm：订单行 80、合同行 100 → 空着、点名
    assert [r.rebate_price for r in first.rows] == ["100", ""]
    assert [(n.order_no, n.product, n.on_order, n.on_contract) for n in got.conflicts] == [
        ("JX261103001", "12mm超白钢化", "80", "100")]
    assert first.total is None and "返利单价空着" in first.why_not_counted()
    # 没挂合同的 6mm 白玻：订单行上写着 50 才算
    assert [r.rebate_price for r in second.rows] == ["100", "50"]
    assert second.total == Decimal("2") * 100 + Decimal("1") * 50
    assert got.total == Decimal("250") and got.counted == 1 and got.area == Decimal("3")
    # 订单单价 500 与销售合同单价 480 不一样：照订单单价、点名
    assert [(n.order_no, n.on_order, n.on_contract) for n in got.price_differs] == [("JX261128001", "500", "480")]
    assert second.rows[0].contract_price == "500"


def test_an_unlinked_row_with_zero_is_not_a_zero_rebate():
    fake = _fake()
    fake.add_order("JX261105001", [_line("6mm白玻", 1000, 1000, 1, fl=0.0)], ctno="02001",
                   ctname=KUNSHAN["CTName"], day="2026-11-05")
    with _session(fake) as s:
        got = erp_rebate.collect(s, customer="昆山某某", since="2026-11-01", until="2026-11-30")
    assert got.orders[0].rows[0].rebate_price == "" and got.orders[0].total is None
    assert got.no_rebate[0].why.startswith("没挂销售合同")
    assert got.total == Decimal(0) and got.counted == 0


def test_the_merged_form_is_one_sheet_with_every_project(seeing, tmp_path):
    from openpyxl import load_workbook

    fake = _fake()
    _month(fake)
    with _session(fake) as s:
        got = erp_rebate.collect(s, customer="昆山某某", since="2026-11-01", until="2026-11-30")
    form = erp_rebate.merged_form(got)
    assert form.customer == KUNSHAN["CTName"] and form.project == "项目甲、项目乙"
    assert [r.product for r in form.rows] == ["8mm超白钢化", "8mm超白钢化", "12mm超白钢化", "6mm白玻"]
    path = erp_rebate.export(got)
    assert path.name.endswith("昆山某某玻璃有限公司2026年11月返利审批表.xlsx")
    ws = load_workbook(path).active
    assert ws["B2"].value == KUNSHAN["CTName"] and ws["B3"].value == "项目甲、项目乙"
    assert "A5:A6" in {str(r) for r in ws.merged_cells.ranges}                        # 同一种产品并成一格
    assert ws["E5"].value.startswith("=ROUND(") and ws["H5"].value == '=IF(G5="","",E5*G5)'
    assert ws["A9"].value == "合计" and ws["H9"].value.startswith("=IF(COUNTBLANK(")     # 有一格空着：合计照公式空着


# ================================================================ 工具

def _tool_session(monkeypatch, fake):
    monkeypatch.setattr(erp_tools, "_open_session", lambda: _session(fake))


def _ctx():
    return SimpleNamespace(outputs=[], should_stop=None)


def test_the_group_and_its_four_tools():
    names = TOOL_GROUPS["erp"][2]
    assert names == ("erp_orders", "erp_order_lines", "erp_rebate", "erp_rebate_file")
    for name in names:
        spec = TOOLS[name]
        assert spec.needs_data == "erp" and spec.needs_db is False and tool_name_zh(name) != name
        assert "path" not in (spec.parameters.get("properties") or {})
    assert [n for n in names if not TOOLS[n].readonly] == ["erp_rebate_file"]
    assert TOOLS["erp_rebate_file"].asks is False and TOOLS["erp_rebate_file"].brief is not None
    brief = TOOLS["erp_rebate_file"].brief(None, {"customer": "昆山某某", "since": "2026-11-01", "until": "2026-11-30"}, None)
    assert brief.said == "照 ERP 里客户「昆山某某」的单出一张返利审批表（单据日期 2026-11-01 到 2026-11-30）。"


def test_tools_only_show_on_the_desktop_with_an_erp_address(monkeypatch):
    from bll import context

    monkeypatch.setattr("bll.erp_web.configured_url", lambda prof=None: URL)
    company_data.refresh(None)
    assert company_data.offered("erp")
    monkeypatch.setattr(company_data, "_CACHE", {})
    monkeypatch.setattr(context, "current", lambda: object())                       # 网页版：绑着请求上下文
    company_data.refresh(None)
    assert not company_data.offered("erp") and company_data.why_not("erp").startswith("这里读不了 ERP")


def test_orders_tool_hides_money_without_price_permission(monkeypatch, blind):
    fake = _fake()
    _month(fake)
    _tool_session(monkeypatch, fake)
    got = json.loads(erp_tools.erp_orders(None, {"customer": "昆山某某", "since": "2026-11-01", "until": "2026-11-30"},
                                          _ctx()))
    assert got["订单数"] == 2 and "金额" not in got["订单"][0] and got["看价"]
    lines = json.loads(erp_tools.erp_order_lines(None, {"order_nos": ["JX261103001"]}, _ctx()))
    row = lines["订单"][0]["明细"][0]
    assert "单价" not in row and "返利平方单价" not in row and row["宽"] == "1000" and row["高"] == "2000"


def test_orders_tool_with_price_permission(monkeypatch, seeing):
    fake = _fake()
    _month(fake)
    _tool_session(monkeypatch, fake)
    got = json.loads(erp_tools.erp_orders(None, {"customer": "昆山某某", "since": "2026-11-01", "until": "2026-11-30"},
                                          _ctx()))
    assert "金额" in got["订单"][0] and got["客户"] == "昆山某某玻璃有限公司（ERP 编号 02001）"
    lines = json.loads(erp_tools.erp_order_lines(None, {"order_nos": ["JX261103001"]}, _ctx()))
    assert lines["订单"][0]["明细"][1]["返利平方单价"] == "80"


def test_rebate_tools_are_stopped_before_reading_the_erp_without_price_permission(monkeypatch, blind):
    def boom():
        raise AssertionError("没有看价权限不许开 ERP 会话")

    monkeypatch.setattr(erp_tools, "_open_session", boom)
    args = {"customer": "昆山某某", "since": "2026-11-01", "until": "2026-11-30"}
    assert erp_tools.erp_rebate(None, args, _ctx()) == rf.NO_PRICE_SAID
    ctx = _ctx()
    assert erp_tools.erp_rebate_file(None, args, ctx) == rf.NO_PRICE_SAID and ctx.outputs == []


def test_no_range_is_said_without_opening_the_erp(monkeypatch, seeing):
    monkeypatch.setattr(erp_tools, "_open_session", lambda: (_ for _ in ()).throw(AssertionError("不该开")))
    assert erp_tools.erp_orders(None, {"customer": "昆山某某"}, _ctx()) == rd.NEED_RANGE
    assert erp_tools.erp_rebate(None, {"customer": "昆山某某"}, _ctx()) == rd.NEED_RANGE


def test_rebate_tool_names_disagreeing_rows_and_the_file_lands_in_the_chat(monkeypatch, seeing):
    fake = _fake()
    _month(fake)
    _tool_session(monkeypatch, fake)
    args = {"customer": "昆山某某", "since": "2026-11-01", "until": "2026-11-30"}
    got = json.loads(erp_tools.erp_rebate(None, args, _ctx()))
    assert got["返利总计（算得出的几单相加）"] == "250.00" and got["算进合计的单数"] == 1
    odd = got["返利单价对不上的行（订单行与销售合同写的不一样，表上空着）"]
    assert odd == [{"订单号": "JX261103001", "第几行": "2", "产品": "12mm超白钢化", "订单行上写的": "80",
                    "销售合同上写的": "100", "销售合同": "S2611010001"}]
    ctx = _ctx()
    said = erp_tools.erp_rebate_file(None, args, ctx)
    assert said.startswith("昆山某某玻璃有限公司共 2 单，返利总计 250.00 元（另 1 单算不出，没算进去）") and "放进了对话" in said
    assert len(ctx.outputs) == 1 and ctx.outputs[0]["file_id"] is None and ctx.outputs[0]["name"].endswith(".xlsx")


def test_no_saved_erp_account_is_said(monkeypatch, seeing):
    def no_account():
        raise ErpError("这台电脑上还没有填 ERP 账号。", code="config")

    monkeypatch.setattr(erp_tools, "_open_session", no_account)
    args = {"customer": "昆山某某", "since": "2026-11-01"}
    assert erp_tools.erp_orders(None, args, _ctx()) == "这台电脑上还没有填 ERP 账号。没有读 ERP。"
    assert erp_tools.erp_rebate_file(None, args, _ctx()) == "这台电脑上还没有填 ERP 账号。没有读 ERP。"
