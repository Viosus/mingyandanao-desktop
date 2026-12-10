"""录进 ERP 那一串第一次真用会撞上的几处（2026-12-04 张浩雨真录撞到「不在销售合同里」之后整体排查，用户：
「这个问题应该是一系列问题中的一角，你整体排查一下」）。合同那一处在 `tests/test_erp_contract_names_1204.py`，这里锁另外几处：

- 合同明细接口交回的产品编号是字、产品清单里是数：一行都对不上（`sales_contract.item_id`）；
- 回读核对按 1e-6 比：ERP 存数只留两位小数时，每一次重录都报「对不上」（`order_push.VERIFY_TOL`）；
- 订单表头交了业务员的名字没交编号（`BizOpId`）；
- 审核没成之后哪儿都审不了、逐片要加的工序也丢了（`erp_entry.note_approval` / 再点「录进 ERP」问「接着审核」）；
- 上一次新建、审过的销售合同和这一单对不上了：每一次重录都停在「对不上」（另建一张、旧的不动）；
- 接着录上一次那一张：客户 / 项目两次之间换了还照旧的表头录（停下）；别的几格不一样结果里说；
- 「新建客户」时 ERP 里其实已经有这一家：照它录就没项目、审不了（停下、补进本机清单）；
- 本机清单缓存 24 小时、窗里没法重取：ERP 里今天建的看不见（有对不上的、清单又旧了，开窗时重取一次）；
- 只列最新的 10 张合同（更早的也摆出来、挑了再读明细）；
- 只写了一笔总价的附加计费只能不录（数量 1、单价 = 总价）；
- 停用的客户档案自动对上。
全在假 ERP（`tests/erp_fake.py`）上跑，零联网。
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

from bll import erp_entry  # noqa: E402
from bll.erp_api import catalog, fees, masterdata, match, new_product, order_push, sales_contract  # noqa: E402
from bll.erp_api.session import ErpError, ErpSession  # noqa: E402
from bll.store import db  # noqa: E402
from tests.erp_fake import FakeErp, URL, contract_line  # noqa: E402
from tests.test_erp_push_ui_offscreen import (  # noqa: E402,F401 - fake 是夹具
    DATA, _draft, _final, _flow, _order, fake)

CT_NO, CT_NAME = "01909", "天津盛某建筑工程有限公司"
PROF = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&", "contract_prefix": "S",
                "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01",
                                   "MinMJ": 0.5},
                "contract_defaults": {"DJType": "内销", "OursNo": "01"}, "contract_required": True,
                "customer_defaults": {"FCtry": "中国", "Curcy": "人民币", "MinMJ": 0.5, "FSaved": "T"},
                "delivery_fh": {"乙方送货": "送货"}, "approve_item": "按流程审批", "approve_until": "2"}}
DRAFT = {
    "customer": CT_NAME, "project_name": "", "salesman": "", "order_date": "2026-12-04", "delivery_date": "2026-12-14",
    "delivery_mode": "乙方送货", "requirements": ["磨边：精磨四边；"],
    "items": [{"glass_no": "A-1", "product_config": "6mm白玻", "width_mm": "1000", "height_mm": "2000", "qty": "2",
               "area_m2": "4", "unit_price": "120", "amount": "480"}],
}


def _session(erp: FakeErp) -> ErpSession:
    return ErpSession(URL, "2026017", "pw", transport=erp.transport())


# ---------------------------------------------------------------- 合同明细的产品编号是字

def test_contract_lines_with_text_product_ids_still_match():
    erp = FakeErp()
    erp.add_contract("S2611190002", CT_NO, CT_NAME, [contract_line(16001, "S2611190002", "186", "6mm白玻", 120)],
                     project=("003100", "盛某项目"))
    with _session(erp) as s:
        assert sales_contract.contract_lines(s, "S2611190002")[0]["ItemID"] == 186
        plan = order_push.make_plan(s, DRAFT, prof=PROF)
        assert plan.contract_mode == "existing" and plan.contract.djno == "S2611190002" and plan.problems() == []
    # 纯函数那一层也不认死类型
    links, missing, _amb = sales_contract.assign([{"item": {"ItemID": 186}, "price": 120}],
                                                 [{"LID": 1, "ItemID": "186", "Price": 120}])
    assert links == {0: 1} and missing == []


# ---------------------------------------------------------------- 回读核对、表头的业务员编号

def test_read_back_tolerates_erp_keeping_two_decimals():
    erp = FakeErp()
    with _session(erp) as s:
        plan = order_push.make_plan(s, DRAFT, prof=PROF)
    plan.lines[0].update(width=1654.333, height=1570.8)
    row = {"FLine": 1, "Length": 1654.33, "Width": 1570.8, "Num": 2, "Price": 120, "Item": "A-1",
           "ItemID": str(plan.lines[0]["item"]["ItemID"])}
    plan.contract = None
    assert order_push.verify(plan, [row]) == []
    assert order_push.verify(plan, [dict(row, Length=1655)])            # 真不一样的照报


def test_the_order_header_carries_the_salesman_id_when_erp_has_that_field():
    erp = FakeErp()
    with _session(erp) as s:
        plan = order_push.make_plan(s, DRAFT, prof=PROF)
    assert plan.salesman and plan.salesmen
    want = next(i for n, i in plan.salesmen if n == plan.salesman)
    rec = order_push.header_payload(plan, {}, {"DJNo": "", "CTNo": "", "BizOpId": ""}, {})
    assert rec["BizOpName"] == plan.salesman and rec["BizOpId"] == want
    assert "BizOpId" not in order_push.header_payload(plan, {}, {"DJNo": "", "CTNo": ""}, {})


# ---------------------------------------------------------------- 审核没成：再点「录进 ERP」接着审

def test_an_unfinished_approval_is_offered_again_and_finishes(fake):
    from PySide6.QtWidgets import QApplication, QLabel

    QApplication.instance() or QApplication([])
    fake.accounts_warning = "账款余额不足！</br>是否继续审核！"
    flow, said = _flow()
    oid = _order()
    final = _final(oid)
    flow.start(oid, _draft(dict(DATA, items=[DATA["items"][0]]), salesman=""), final_id=final)
    flow.go(flow.last_dialog.plan())
    assert "没有审核：账款余额不足！" in said[-1]
    flow._approve_args = None                                            # 人在「照样审核」那一问点了取消  # noqa: SLF001
    conn = db.connect()
    try:
        saved = erp_entry.load(conn, oid)
        assert saved["status"] == "done" and saved["erp"]["approved"] is False
        assert erp_entry.approval_pending(saved)["djno"] == saved["order_no"]
    finally:
        conn.close()
    flow.start(oid, _draft(dict(DATA, items=[DATA["items"][0]]), salesman=""), final_id=final)
    body = flow.last_approve.findChild(QLabel, "confirmBody").text()
    assert body == f"ERP 里的 {saved['order_no']} 还没审完，接着审核？"
    flow.approve_go()                                                    # 点了「接着审核」：ERP 照旧提醒，再问一次
    body = flow.last_approve.findChild(QLabel, "confirmBody").text()
    assert body.startswith(f"照样审核 {saved['order_no']}") and "账款余额不足！" in body
    flow.approve_go()                                                    # 点了「照样审核」
    assert said[-1].endswith("已审到第 2 级。")
    conn = db.connect()
    try:
        assert erp_entry.load(conn, oid)["erp"]["approved"] is True
        assert not erp_entry.approval_pending(erp_entry.load(conn, oid))
    finally:
        conn.close()
    flow.start(oid, _draft(dict(DATA, items=[DATA["items"][0]]), salesman=""), final_id=final)
    assert "已经录进 ERP" in said[-1]                                    # 审完了：照旧不再录


# ---------------------------------------------------------------- 上一次新建、审过的合同对不上了

def test_a_reused_contract_that_no_longer_fits_is_left_alone_and_a_new_one_is_made():
    erp = FakeErp()
    with _session(erp) as s:
        plan = order_push.make_plan(s, DRAFT, prof=PROF)
        assert plan.contract_mode == "new"
        for i in range(len(plan.new_contract)):
            order_push.set_new_contract_line(plan, i, commission="2", rebate="0")
        # 上一次建的那一张（审过）是另一个单价
        erp.add_contract("S2612040001", CT_NO, CT_NAME, [contract_line(17001, "S2612040001", 186, "6mm白玻", 99)])
        result = order_push.execute(s, plan, state={"contract": "S2612040001", "contract_new": True})
    assert result["contract"] != "S2612040001" and result["contract_left"] == "S2612040001"
    assert result["contract_new"]
    assert {r["Price"] for r in erp.contract_lines["S2612040001"]} == {99}  # 旧的那一张一格没动


# ---------------------------------------------------------------- 接着录上一次那一张：表头换了

def test_resuming_an_order_built_for_another_customer_stops():
    erp = FakeErp()
    erp.add_order("JX261204001", [], djid=21001, ctno="00031", ctname="样品", placed="F")
    with _session(erp) as s:
        plan = order_push.make_plan(s, dict(DRAFT, customer="嘉林建设集团有限公司"), prof=dict(
            PROF, erp=dict(PROF["erp"], contract_required=False)))
        with pytest.raises(ErpError) as err:
            order_push.execute(s, plan, state={"djno": "JX261204001", "djid": 21001})
    assert "是按客户「样品」建的，这一次是「嘉林建设集团有限公司」" in err.value.said


def test_resuming_names_the_header_cells_that_were_not_resent():
    erp = FakeErp()
    with _session(erp) as s:
        plan = order_push.make_plan(s, dict(DRAFT, customer="样品"), prof=dict(
            PROF, erp=dict(PROF["erp"], contract_required=False)))
    plan.salesman = "邱某"
    head = {"DJNo": "JX1", "CTNo": "00031", "CTName": "样品", "BizOpName": "翟某",
            "JHDate": plan.delivery_date + "T00:00:00", "QltyMem": order_push.qlty_mem(plan)}
    assert order_push.resumed_header_changes(plan, head) == ["业务员"] + (
        ["运输方式"] if plan.fh_type else [])


# ---------------------------------------------------------------- 「新建客户」而 ERP 里已经有这一家

def test_a_new_customer_that_already_exists_in_erp_stops_before_writing(monkeypatch):
    erp = FakeErp()
    erp.customers.append({"CTNo": "01915", "CTName": "沧州李某", "CTFName": "沧州李某", "FCat": "散户",
                          "BPName": "邱某", "IsHT": "F", "Placed": "T"})
    with _session(erp) as s:
        plan = order_push.make_plan(s, dict(DRAFT, customer="张三"), prof=PROF)
        order_push.choose_new_customer(plan, masterdata.NewCustomer(
            name="沧州李某", fcat="散户", province="河北省", city="沧州市", region="京津冀地区", salesman="邱某",
            salesman_id="2021003"))
        for i in range(len(plan.new_contract)):
            order_push.set_new_contract_line(plan, i, commission="2", rebate="0")
        assert plan.problems() == []
        with pytest.raises(ErpError) as err:
            order_push.execute(s, plan)
    assert err.value.said == "ERP 里已经有客户「沧州李某」（01915），这一单没有录。"
    assert not erp.customers_added and not erp.contracts and not erp.headers_posted


# ---------------------------------------------------------------- 本机清单旧了、这一单有对不上的：重取一次

def test_an_old_cache_is_read_again_when_the_order_has_something_unmatched(monkeypatch):
    erp = FakeErp()
    with _session(erp) as s:
        order_push.make_plan(s, DRAFT, prof=PROF)                        # 先把清单缓存下来
        erp.extra_products = [{"FID": 9001, "ItemID": 9001, "ItemNo": "T15", "ItemName": "15mm超白钢化",
                               "KindName": "钢化", "Placed": "T"}]       # 之后才在 ERP 里建的
        draft = dict(DRAFT, items=[dict(DRAFT["items"][0], product_config="15mm超白钢化")])
        plan = order_push.make_plan(s, draft, prof=PROF)
        assert plan.lines[0]["item"] is None                             # 清单刚取的：不重取
        monkeypatch.setattr(catalog, "cache_age", lambda host, name: 3600.0)
        plan = order_push.make_plan(s, draft, prof=PROF)
    assert plan.lines[0]["item"]["ItemID"] == 9001


# ---------------------------------------------------------------- 更早的合同也摆出来

def test_older_contracts_are_listed_and_read_when_picked():
    erp = FakeErp()
    for n, (djno, price) in enumerate((("S2611010001", 99), ("S2612010002", 98))):
        erp.add_contract(djno, CT_NO, CT_NAME, [contract_line(18000 + n, djno, 186, "6mm白玻", price)])
    prof = dict(PROF, erp=dict(PROF["erp"], contract_scan=1))
    with _session(erp) as s:
        plan = order_push.make_plan(s, DRAFT, prof=prof)
        assert [c.djno for c in plan.contract_candidates] == ["S2612010002", "S2611010001"]
        old = plan.contract_candidates[1]
        assert not old.loaded and "种产品" not in sales_contract.describe(old)
        with pytest.raises(ValueError):
            order_push.choose_contract(plan, old)
        old = order_push.load_contract(s, plan, old)
        assert old.loaded and old.covers
        order_push.choose_contract(plan, old)
    assert plan.contract.djno == "S2611010001" and plan.contract_problems() == []


# ---------------------------------------------------------------- 附加计费只写了一笔总价

def test_a_lump_sum_fee_goes_in_as_one_at_that_price():
    lump = fees.FeeLine(name="运费", qty=None, unit="", price=None, amount=500.0)
    assert fees.qty_price(lump) == (1.0, 500.0)
    per = fees.FeeLine(name="副框", qty=156.55, unit="米", price=None, amount=7044.75)
    assert fees.qty_price(per) == (156.55, 45.0)
    odd = fees.FeeLine(name="副框", qty=3, unit="米", price=None, amount=100.0)
    assert fees.qty_price(odd) == (3, None)                              # 除不尽：不替人凑
    lump.target = "fee:运费"
    assert fees.problems([lump]) == []


# ---------------------------------------------------------------- 停用的客户档案

def test_a_disabled_customer_is_offered_but_not_picked():
    rows = [{"CTNo": "1", "CTName": "某某玻璃", "CTFName": "", "Placed": "F"},
            {"CTNo": "2", "CTName": "某某玻璃", "CTFName": "", "Placed": "T"}]
    assert match.match_customer("某某玻璃", "", rows)["item"]["CTNo"] == "2"
    got = match.match_customer("某某玻璃", "", rows[:1])
    assert got["item"] is None and got["candidates"][0]["CTNo"] == "1"


# ---------------------------------------------------------------- 胶深也能新建（2026-12-04 用户：「胶深也需要能新建啊，所有在erp里可以新建的都需要能新建」）

GLASS = "12mm超白钢化+12Ar(结)+12mm超白钢化"          # 假 ERP 里只有胶深 10 的那一个（3002，编号末尾「-10」）
PROF_NP = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&",
                   "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01",
                                      "MinMJ": 0.5}, "approve_until": "F"}}


def _glass_draft(glue="12"):
    return {"customer": "嘉林建设集团有限公司", "salesman": "翟某", "order_date": "2026-12-04", "delivery_date": "2026-12-14",
            "requirements": ["磨边：精磨四边；", f"中空：胶深{glue}mm；"],
            "items": [{"glass_no": "A-1", "product_config": GLASS, "width_mm": "1000", "height_mm": "2000", "qty": "2",
                       "area_m2": "4", "unit_price": "300", "amount": "1200"}]}


def test_the_glue_depth_is_part_of_an_insulated_product_and_a_missing_one_can_be_created():
    erp = FakeErp(composites=True)
    with _session(erp) as s:
        plan = order_push.make_plan(s, _glass_draft("12"), prof=PROF_NP)
        line = plan.lines[0]
        # 同名的只有胶深 10 的：不照用，摆进候选、能新建胶深 12 的
        assert line["item"] is None and [c["ItemID"] for c in line["candidates"]] == [3002]
        assert order_push.may_create_product(plan, 0)
        assert order_push.choose_new_product(plan, 0, session=s)
        assert order_push.is_new_item(plan.lines[0]["item"]) and plan.lines[0]["item"]["ItemNo"].endswith("-12")
        assert plan.problems() == []
        result = order_push.execute(s, plan)
    made = erp.items_added[0]
    assert made["itemname"] == GLASS and made["itemno"].endswith("-12")
    assert result["products_new"] == [GLASS]
    assert {r["ItemID"] for r in erp.lines[result["djno"]]} == {erp.items[-1]["ItemID"]} != {3002}
    # 胶深 10 的照旧是现成的：不新建、直接对上
    with _session(erp) as s:
        ten = order_push.make_plan(s, _glass_draft("10"), prof=PROF_NP)
    assert ten.lines[0]["item"]["ItemID"] == 3002 and not order_push.may_create_product(ten, 0)


def test_a_product_without_an_insulating_layer_ignores_the_glue_depth():
    rows = [{"ItemID": 1, "ItemNo": "T8(SC)", "ItemName": "8mm超白钢化"}]
    assert match.match_product("8mm超白钢化", rows, glue_depth="18")["item"]["ItemID"] == 1
    assert not match.glue_applies("8mm超白钢化", "18") and match.glue_applies(GLASS, "18")
    assert match.glue_of("T12(SC)+12Ar(结)+T12(SC)-14") == "14" and match.glue_of("T8(SC)") == ""


def test_a_remembered_pick_is_kept_per_glue_depth(monkeypatch):
    rows = [{"ItemID": 3002, "ItemNo": "T12(SC)+12Ar(结)+T12(SC)-10", "ItemName": GLASS},
            {"ItemID": 3010, "ItemNo": "T12(SC)+12Ar(结)+T12(SC)-12", "ItemName": GLASS},
            {"ItemID": 3011, "ItemNo": "T12(SC)+12Ar(结)+T12(SC)-12", "ItemName": GLASS}]
    memo: dict = {}
    monkeypatch.setattr(match, "remembered", lambda conn, kind, name, scope="": memo.get(scope, {}))
    memo[""] = {"id": 3002}                                              # 早先没分胶深记的：胶深 10 那一个
    assert match.match_product(GLASS, rows, conn=object(), glue_depth="12")["item"] is None   # 胶深对不上：不用
    assert match.match_product(GLASS, rows, conn=object(), glue_depth="10")["item"]["ItemID"] == 3002
    memo["hj12"] = {"id": 3011}                                          # 按胶深 12 记的
    got = match.match_product(GLASS, rows, conn=object(), glue_depth="12")
    assert got["item"]["ItemID"] == 3011 and got["how"] == "remembered"
    assert match.product_scope(GLASS, "12") == "hj12" and match.product_scope("8mm超白钢化", "12") == ""


def test_a_contract_product_of_another_glue_depth_is_not_taken():
    lines = [{"product": GLASS, "item": None, "price": 300}]
    clines = [{"LID": 1, "ItemID": 3002, "ItemNo": "T12(SC)+12Ar(结)+T12(SC)-10", "ItemName": GLASS, "Price": 300.0}]
    assert sales_contract.evaluate({"DJNo": "S1"}, clines, lines, glue="10").aligned
    assert not sales_contract.evaluate({"DJNo": "S1"}, clines, lines, glue="12").aligned


def test_creating_one_glue_depth_never_touches_the_other_same_name_products():
    erp = FakeErp(composites=True)
    with _session(erp) as s:
        draft = new_product.plan_product(s, GLASS, catalog.products(s, refresh=True), requirements=["中空：胶深12mm；"],
                                         hj_values=new_product.hj_options(s))
        assert draft.form["itemno"].endswith("-12")
        item, created = new_product.create_product(s, draft)
    assert created and item["ItemID"] != 3002
    assert any(r["ItemID"] == 3002 for r in erp.items)                    # 胶深 10 那一个还在
