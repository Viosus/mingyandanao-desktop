"""ERP 直连录入的销售合同与审核（2026-11-18，`bll/erp_api/sales_contract.py`、`approve.py`）。

全在假 ERP（`tests/erp_fake.py`）上跑，零联网。形状照 2026-11-18 在真 ERP 上建测试合同（样品 / 一行 6mm白玻）、审核、
建测试订单「匹配销售合同」挂上、按流程审一级再反审、全删掉的那一次（代码地图 31 号）。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll import erp_entry  # noqa: E402
from bll.auth.company_provision import validate_company_yaml  # noqa: E402
from bll.erp_api import approve, order_push, sales_contract  # noqa: E402
from bll.erp_api.session import ErpError, ErpSession  # noqa: E402
from bll.erp_api.settings import order_settings  # noqa: E402
from bll.store import db, order_ops  # noqa: E402
from tests.erp_fake import FakeErp, URL, contract_line  # noqa: E402

CT_NO, CT_NAME = "01909", "天津盛某建筑工程有限公司"          # 假 ERP 里标了合同户（IsHT = T）的那一家
PROF = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&", "contract_prefix": "S",
                "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01",
                                   "MinMJ": 0.5},
                "contract_defaults": {"DJType": "内销", "OursNo": "01"},
                "delivery_fh": {"乙方送货": "送货"}, "approve_item": "按流程审批", "approve_until": "2"}}
DRAFT = {
    "customer": CT_NAME, "project_name": "", "salesman": "", "order_date": "2026-11-18", "delivery_date": "2026-11-25",
    "delivery_mode": "乙方送货", "requirements": ["磨边：精磨四边；"],
    "items": [
        {"glass_no": "A-1", "product_config": "6mm白玻", "width_mm": "1000", "height_mm": "2000", "qty": "2",
         "area_m2": "4", "unit_price": "120", "amount": "480"},
        {"glass_no": "A-2", "product_config": "8mm超白钢化", "width_mm": "500", "height_mm": "600", "qty": "1",
         "area_m2": "0.3", "unit_price": "200", "amount": "60"},
        {"glass_no": "A-3", "product_config": "6mm白玻", "width_mm": "800", "height_mm": "900", "qty": "1",
         "area_m2": "0.72", "unit_price": "120", "amount": "86.4"},
    ],
}


def _session(fake: FakeErp) -> ErpSession:
    return ErpSession(URL, "2026017", "pw", transport=fake.transport())


def _with_contract(fake: FakeErp, djno: str = "S2611010003", prices=(120.0, 200.0), project=("003100", "盛某项目")):
    fake.add_contract(djno, CT_NO, CT_NAME, [contract_line(15001, djno, 186, "6mm白玻", prices[0]),
                                             contract_line(15002, djno, 310, "8mm超白钢化", prices[1])],
                      project=project)


# ---------------------------------------------------------------- 挑合同（纯函数）

def test_lines_go_to_the_contract_line_of_the_same_product_and_price():
    lines = [{"item": {"ItemID": 186}, "price": 120}, {"item": {"ItemID": 186}, "price": 150},
             {"item": {"ItemID": 310}, "price": 9}, {"item": None, "price": 1}]
    clines = [{"LID": 1, "ItemID": 186, "Price": 120.0}, {"LID": 2, "ItemID": 186, "Price": 150.0},
              {"LID": 3, "ItemID": 310, "Price": 200.0}]
    links, missing, ambiguous = sales_contract.assign(lines, clines)
    assert links == {0: 1, 1: 2, 2: 3} and missing == [] and ambiguous == {}
    links, missing, ambiguous = sales_contract.assign([{"item": {"ItemID": 186}, "price": 99}], clines)
    assert links == {} and ambiguous == {0: [1, 2]}                  # 同一种产品两行、单价也认不出：交给人挑
    assert sales_contract.assign([{"item": {"ItemID": 999}, "price": 1}], clines)[1] == [0]


def test_new_contract_lines_group_by_product_and_price_and_sum_what_the_contract_printed():
    lines = [{"item": {"ItemID": 186, "ItemName": "6mm白玻"}, "product": "6mm白玻", "price": 120, "area": 4,
              "amount": 480, "width": 1000, "height": 2000, "qty": 2},
             {"item": {"ItemID": 186, "ItemName": "6mm白玻"}, "product": "6mm白玻", "price": 120, "area": None,
              "amount": None, "width": 800, "height": 900, "qty": 1}]
    rows = sales_contract.new_lines(lines, rebate="0")
    assert len(rows) == 1 and rows[0].area == 4.72 and rows[0].amount == round(4.72 * 120, 2) and rows[0].rows == [0, 1]
    assert rows[0].rebate == "0" and rows[0].commission == ""
    said = "；".join(sales_contract.new_line_problems(rows))
    assert "核定提成点" in said and "返利" not in said                # 人没填就不建（审核要这两格）


# ---------------------------------------------------------------- 挂已有的合同

def test_a_single_contract_covering_the_order_at_the_same_prices_is_picked_and_linked():
    fake = FakeErp()
    _with_contract(fake)
    fake.add_contract("S2610010001", CT_NO, CT_NAME, [contract_line(14001, "S2610010001", 186, "6mm白玻", 99)])
    with _session(fake) as s:
        plan = order_push.make_plan(s, DRAFT, prof=PROF)
        assert plan.contract_required and plan.contract_mode == "existing" and plan.contract.djno == "S2611010003"
        assert plan.project["ProjectCode"] == "003100"               # 项目跟合同走
        assert plan.salesman == "邱某" and plan.salesman_from == "ERP 销售合同"
        assert plan.problems() == []
        result = order_push.execute(s, plan)
    head = fake.headers_posted[0]
    assert head["TransNo"] == "S2611010003" and head["ProjectCode"] == "003100"
    rows = fake.lines[result["djno"]]
    assert {r["TransID"] for r in rows if r["ItemID"] == 186} == {"15001"} and rows[1]["TransID"] == "15002"
    assert all(r["TransNo"] == "S2611010003" for r in rows) and result["contract"] == "S2611010003"
    assert rows[0]["Price"] == 120 and rows[0]["PFPrice"] == 120   # 我们的单价照填；合同价进 PFPrice


def test_several_contracts_cover_the_order_and_the_person_picks_one():
    fake = FakeErp()
    _with_contract(fake, "S2611010003", prices=(110, 200))
    _with_contract(fake, "S2611020004", prices=(100, 190))
    with _session(fake) as s:
        plan = order_push.make_plan(s, DRAFT, prof=PROF)
        assert plan.contract_mode == "new"                           # 价钱都对不上：缺省新建（人可以改挑已有的）
        pick = next(c for c in plan.contract_candidates if c.djno == "S2611020004")
        order_push.choose_contract(plan, pick)
        assert plan.problems() == []
        result = order_push.execute(s, plan)
    assert result["contract"] == "S2611020004" and not result["contract_new"]
    assert fake.contracts.keys() == {"S2611010003", "S2611020004"}  # 没另建


def test_a_product_missing_from_the_picked_contract_blocks_the_push():
    fake = FakeErp()
    fake.add_contract("S2611010003", CT_NO, CT_NAME, [contract_line(15001, "S2611010003", 186, "6mm白玻", 120)])
    with _session(fake) as s:
        plan = order_push.make_plan(s, DRAFT, prof=PROF)
        order_push.choose_contract(plan, plan.contract_candidates[0])
        said = "；".join(plan.problems())
    assert "第 2 行的产品「8mm超白钢化」不在销售合同 S2611010003 里" in said


def test_contract_required_only_for_contract_customers_unless_the_factory_says_so():
    fake = FakeErp()
    draft = dict(DRAFT, customer="嘉林建设集团有限公司", salesman="翟某")
    with _session(fake) as s:
        plan = order_push.make_plan(s, draft, prof=PROF)
        assert not plan.contract_required and plan.contract_mode == "none" and plan.contract_problems() == []
        strict = {"erp": dict(PROF["erp"], contract_required=True)}
        plan = order_push.make_plan(s, draft, prof=strict)
    assert plan.contract_required and plan.contract_mode == "new"


# ---------------------------------------------------------------- 新建合同

def _filled_new_plan(s, prof=PROF):
    plan = order_push.make_plan(s, DRAFT, prof=prof)
    assert plan.contract_mode == "new" and len(plan.new_contract) == 2
    for i in range(len(plan.new_contract)):
        order_push.set_new_contract_line(plan, i, commission="2", rebate="0")
    return plan


def test_a_new_contract_is_created_approved_and_the_order_linked_to_it():
    fake = FakeErp()
    states = []
    with _session(fake) as s:
        plan = _filled_new_plan(s)
        assert plan.problems() == []
        result = order_push.execute(s, plan, on_state=states.append)
    sno = result["contract"]
    assert result["contract_new"] and sno.startswith("S") and fake.contracts[sno]["Placed"] == "T"
    head = fake.contracts[sno]
    assert head["CTNo"] == CT_NO and head["DJType"] == "内销" and head["BizOpName"] == "邱某"
    assert head["BizOpId"] == "2021003" and head["ZAmt"] == round(566.4 + 60, 2)
    lines = {r["ItemID"]: r for r in fake.contract_lines[sno]}
    assert lines[186]["Price"] == 120 and lines[186]["MJ"] == 4.72 and lines[186]["ZAmt"] == 566.4
    assert lines[186]["Commission1"] == "2" and lines[310]["FLPrice"] == "0"
    assert all(r["TransNo"] == sno for r in fake.lines[result["djno"]])
    assert states[0]["contract"] == sno and "djno" not in states[0]  # S 号先记账，再建订单


def test_contract_fields_the_erp_ignores_are_edited_one_by_one():
    fake = FakeErp()
    fake.contract_edit_field_only = True                             # ERP 只认 EditField 那一格
    with _session(fake) as s:
        plan = _filled_new_plan(s)
        result = order_push.execute(s, plan)
    row = fake.contract_lines[result["contract"]][0]
    assert row["Commission1"] == "2" and row["FLPrice"] == "0" and row["MJ"] == 4.72


def test_a_resumed_push_reuses_the_contract_it_created():
    fake = FakeErp()
    fake.wrong_length_on_line = 1                                   # 第一次回读对不上，订单与合同都留着
    state: dict = {}
    with _session(fake) as s:
        plan = _filled_new_plan(s)
        with pytest.raises(ErpError):
            order_push.execute(s, plan, on_state=state.update)
        fake.wrong_length_on_line = None
        # 上一次建好、审过的那一张这一回成了候选里唯一盖得住、价钱也一样的那一张：自动挑它（不另建）
        plan = order_push.make_plan(s, DRAFT, prof=PROF)
        assert plan.contract_mode == "existing" and plan.contract.djno == state["contract"]
        result = order_push.execute(s, plan, state=state)
    assert len(fake.contracts) == 1 and result["contract"] == state["contract"]


def test_a_contract_left_half_built_is_finished_not_duplicated():
    fake = FakeErp()
    state: dict = {}
    with _session(fake) as s:
        plan = _filled_new_plan(s)
        plan.new_contract[1].commission = ""                     # 审核会被 ERP 拦下：合同留在「制单」
        plan.contract_mode = "new"
        with pytest.raises(ErpError):
            from bll.erp_api import sales_contract as sc
            sc.create(s, plan, on_created=lambda sno: state.update(contract=sno))
        assert fake.contracts[state["contract"]]["Placed"] == "F"
        plan = _filled_new_plan(s)
        result = order_push.execute(s, plan, state=state)
    assert len(fake.contracts) == 1 and result["contract"] == state["contract"]
    assert fake.contracts[state["contract"]]["Placed"] == "T" and len(fake.contract_lines[state["contract"]]) == 2


def test_without_a_contract_prefix_nothing_is_created():
    fake = FakeErp()
    prof = {"erp": dict(PROF["erp"], contract_prefix="")}
    with _session(fake) as s:
        plan = _filled_new_plan(s, prof)
        said = "；".join(plan.problems())
        with pytest.raises(ErpError):
            order_push.execute(s, plan)
    assert "contract_prefix" in said and fake.contracts == {} and fake.orders == {}


# ---------------------------------------------------------------- 审核

def _pushed(fake: FakeErp, prof=PROF):
    _with_contract(fake)
    s = _session(fake)
    plan = order_push.make_plan(s, DRAFT, prof=prof)
    result = order_push.execute(s, plan)
    return s, plan, result["djno"]


def test_approval_confirms_sizes_and_process_then_walks_the_flow_up_to_the_chosen_level():
    fake = FakeErp()
    s, plan, djno = _pushed(fake)
    with s:
        got = approve.approve(s, djno, until="2")
    head = fake.orders[djno]
    assert got["done"] and got["placed"] == "2" and head["SizeQR"] == "T" and head["GyQR"] == "T"
    assert [p["shtitle"] for p in fake.bill_passes] == ["按流程审批", "按流程审批"] and got["said"] == "已审到第 2 级。"


def test_approval_stops_where_this_account_may_not_go_further():
    fake = FakeErp()
    fake.max_level = "1"
    s, plan, djno = _pushed(fake)
    with s:
        got = approve.approve(s, djno, until="T")
    assert not got["done"] and got["placed"] == "1" and "下一级这个账号审不了" in got["said"]


def test_warnings_hold_the_approval_until_the_person_accepts_them():
    fake = FakeErp()
    fake.accounts_warning = "客户：盛某 </br> 账款余额不足！</br>总金额：626.4</br>是否继续审核！</br>"
    s, plan, djno = _pushed(fake)
    with s:
        got = approve.approve(s, djno, until="T")
        assert not got["done"] and got["warnings"] == ["客户：盛某；账款余额不足！；总金额：626.4"]
        assert fake.orders[djno]["SizeQR"] == "F" and fake.bill_passes == []   # 一步都没动
        got = approve.approve(s, djno, until="T", accept_warnings=True)
    assert got["done"] and fake.orders[djno]["Placed"] == "T"


def test_push_for_order_approves_and_says_so(tmp_path, monkeypatch):
    fake = FakeErp()
    _with_contract(fake)
    conn = db.connect(tmp_path / "erpf.db")
    try:
        oid, _ = order_ops.create_order(conn, customer=CT_NAME)
        erp_entry.save(conn, oid, dict(DRAFT, status="pending"))
        with _session(fake) as s:
            plan = order_push.make_plan(s, DRAFT, prof=PROF)
            result, said = order_push.push_for_order(conn, oid, s, plan)
        assert result["approval"]["placed"] == "2"
        assert said.startswith(f"已录进 ERP：{result['djno']}，3 行，挂上销售合同 S2611010003。") and "已审到第 2 级" in said
        plan_none = dict(PROF["erp"], approve_until="F")
        with _session(fake) as s:
            got = order_push.approve_only(s, result["djno"], {**order_settings({"erp": plan_none})})
        assert got["done"]                                           # 审到「不审」= 已经满足
    finally:
        conn.close()


def test_an_approval_refused_by_the_erp_is_said_but_the_order_stays():
    fake = FakeErp()
    fake.judge_error = ""
    s, plan, djno = _pushed(fake)
    with s:
        got = order_push.approve_only(s, djno, dict(plan.settings, approve_item="不存在的审核项"))
    assert not got["done"] and got["said"].startswith("没有审核：ERP 里能按的审核项是") and djno in fake.orders


# ---------------------------------------------------------------- 配置

def test_contract_and_approval_settings_fall_back_and_are_checked_when_handed_down():
    got = order_settings({"erp": {"approve_until": "9", "contract_days": -3, "contract_required": "yes",
                                  "contract_defaults": {"DJType": "内销"}}})
    assert got["approve_until"] == "T" and got["contract_days"] == 365 and got["contract_required"] is False
    assert got["contract_defaults"] == {"DJType": "内销"} and got["contract_menu_code"] == "2500"
    import yaml

    def check(erp):
        return validate_company_yaml(yaml.safe_dump({"name": "某厂", "erp": erp}, allow_unicode=True))

    assert "contract_required" in check({"contract_required": "true"})[1]
    assert "contract_scan" in check({"contract_scan": 0})[1]
    data, why = check({"contract_required": True, "contract_days": 30, "approve_item": "按流程审批",
                       "contract_defaults": {"DJType": "内销"}})
    assert data and not why
