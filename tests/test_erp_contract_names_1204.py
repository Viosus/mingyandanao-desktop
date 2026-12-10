"""录进 ERP：挑了销售合同，明细却全报「不在销售合同里」（2026-12-04 张浩雨第一次真录撞到）。

原话：「没有录：第 1 行的产品「12mm超白双银LOW-E钢化+15Ar黑铝(结)+12mm超白钢化」不在销售合同 S2611190002 里；第 2 行……；第 3 行……」。
订单明细挂合同行原先只按 ERP 产品编号认（`sales_contract.assign`），而 ERP 里同一个名字常有几个产品（按胶深各建一个、停用了又建一个），
合同里用的是其中一个，我们这边对上的（同名几个时人挑的、记住的、换成带工序的、要新建的）是另一个，一行都挂不上，窗里也没有办法改。
现在：编号没对上的，合同里恰好一种产品名字（归一后）对得上就换成合同里那个（`by_name` / `take_aligned`）；对得上两种的不猜；
还不在合同里的那几行，窗里能从合同里挑一行；同一个产品的几行说一句。全在假 ERP（`tests/erp_fake.py`）上跑。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.erp_api import order_push, processes, sales_contract  # noqa: E402
from bll.erp_api.session import ErpSession  # noqa: E402
from tests.erp_fake import GLAZED_PRODUCT, FakeErp, URL, contract_line  # noqa: E402

CT_NO, CT_NAME = "01909", "天津盛某建筑工程有限公司"          # 假 ERP 里的合同户
NAME = "12mm超白双银LOW-E钢化+12Ar(结)+12mm超白钢化"          # 合同上的写法（大写 LOW-E）
TWIN = {"FID": 2020, "ItemID": 2003, "ItemNo": "T12(SY)+12Ar(结)+T12(SC)-14",
        "ItemName": "12mm超白双银Low-e钢化+12Ar(结)+12mm超白钢化", "KindName": "镀膜中空", "Placed": "T"}
PROF = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&", "contract_prefix": "S",
                "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01",
                                   "MinMJ": 0.5},
                "contract_defaults": {"DJType": "内销", "OursNo": "01"},
                "delivery_fh": {"乙方送货": "送货"}, "approve_item": "按流程审批", "approve_until": "2"}}


def _draft(name=NAME, price="900", requirements=("磨边：精磨四边；",)):
    rows = [{"glass_no": f"A-{i}", "product_config": name, "width_mm": "1000", "height_mm": "2000", "qty": "1",
             "area_m2": "2", "unit_price": price, "amount": "1800"} for i in (1, 2, 3)]
    return {"customer": CT_NAME, "project_name": "", "salesman": "", "order_date": "2026-12-04",
            "delivery_date": "2026-12-14", "delivery_mode": "乙方送货", "requirements": list(requirements), "items": rows}


def _session(fake: FakeErp) -> ErpSession:
    return ErpSession(URL, "2026017", "pw", transport=fake.transport())


def _contract(fake: FakeErp, items=((2003, "12mm超白双银Low-e钢化+12Ar(结)+12mm超白钢化", 900.0),), djno="S2611190002"):
    fake.add_contract(djno, CT_NO, CT_NAME, [contract_line(16000 + n, djno, item_id, name, price)
                                             for n, (item_id, name, price) in enumerate(items)],
                      project=("003100", "盛某项目"))


# ---------------------------------------------------------------- 纯函数

def test_rows_are_said_once_per_product_and_as_ranges():
    assert order_push.row_text([0]) == "第 1 行"
    assert order_push.row_text([0, 1]) == "第 1、2 行"
    assert order_push.row_text([2, 0, 1]) == "第 1～3 行"
    assert order_push.row_text([0, 1, 2, 4, 6, 7]) == "第 1～3、5、7、8 行"
    lines = [{"product": "A"}, {"product": "B"}, {"product": "a"}]
    assert order_push.group_rows(lines, [0, 1, 2]) == [("第 1、3 行", "A"), ("第 2 行", "B")]


def test_a_contract_product_with_the_same_name_lines_up_and_two_such_products_do_not():
    lines = [{"product": NAME, "item": {"ItemID": 2001, "ItemName": "12mm超白双银Low-e钢化+12Ar(结)+12mm超白钢化"},
              "price": 900}]
    one = [{"LID": 1, "ItemID": 2003, "ItemName": TWIN["ItemName"], "Price": 900.0}]
    choice = sales_contract.evaluate({"DJNo": "S1"}, one, lines)
    assert choice.covers and choice.links == {0: 1} and choice.aligned[0]["ItemID"] == 2003
    two = one + [{"LID": 2, "ItemID": 2004, "ItemName": TWIN["ItemName"], "Price": 900.0}]
    choice = sales_contract.evaluate({"DJNo": "S1"}, two, lines)
    assert choice.missing == [0] and not choice.aligned                 # 合同里两种同名的：不猜
    # 合同行回填的名字带着工艺：先认产品清单里的名字
    noisy = [{"LID": 1, "ItemID": 2003, "ItemName": TWIN["ItemName"] + "【切割-磨边-钢化-中空】", "Price": 900.0}]
    assert sales_contract.evaluate({"DJNo": "S1"}, noisy, lines).missing == [0]
    assert sales_contract.evaluate({"DJNo": "S1"}, noisy, lines, names={2003: TWIN["ItemName"]}).covers
    # 这一行人在窗里刚挑的：不替人换
    assert sales_contract.evaluate({"DJNo": "S1"}, one, lines, keep={0}).missing == [0]


# ---------------------------------------------------------------- 在计划里

def test_same_name_products_in_erp_follow_the_contract_and_the_order_is_entered():
    fake = FakeErp()
    fake.extra_products = [TWIN]                                         # ERP 里同一个名字两个产品
    _contract(fake)
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(), prof=PROF)
        # 同名两个：按名字认不出是哪一个；合同里用的是 2003、价钱也一样，自动挑上这张合同，明细跟着它
        assert plan.contract_mode == "existing" and plan.contract.djno == "S2611190002"
        assert all(ln["item"]["ItemID"] == 2003 and ln["how"] == "contract" for ln in plan.lines)
        assert plan.problems() == []
        result = order_push.execute(s, plan)
    rows = fake.lines[result["djno"]]
    assert {r["ItemID"] for r in rows} == {2003} and {r["TransNo"] for r in rows} == {"S2611190002"}


def test_a_remembered_or_variant_or_new_product_gives_way_to_the_picked_contract():
    fake = FakeErp()
    fake.extra_products = [TWIN, GLAZED_PRODUCT]
    _contract(fake, ((2003, TWIN["ItemName"], 800.0),))                 # 价钱和合同上的不一样：不自动挑
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(), prof=PROF)
    assert plan.contract_mode != "existing"
    plain = next(p for p in plan.catalog if p["ItemID"] == 2001)
    plan.lines[0].update(item=dict(plain), candidates=[], how="remembered")                       # 上一次人挑过、记住的
    plan.lines[1].update(item=dict(GLAZED_PRODUCT), candidates=[], how="process",                 # 换成了带彩釉的
                         plain=(dict(plain), [], "exact"), variant=GLAZED_PRODUCT["ItemName"])
    plan.lines[2].update(item={"ItemID": order_push.NEW_ITEM_PREFIX + "x", "ItemName": TWIN["ItemName"], "new": True},
                         candidates=[], how="new")                                                 # 要新建的
    changed = order_push.choose_contract(plan, plan.contract_candidates[0])
    assert changed and all(ln["item"]["ItemID"] == 2003 and ln["how"] == "contract" for ln in plan.lines)
    assert "variant" not in plan.lines[1] and plan.contract.covers
    # 之后定工序、重挑带工序的产品：跟着合同换上的那几行不再换回去
    processes.apply_variants(plan)
    assert all(ln["item"]["ItemID"] == 2003 for ln in plan.lines)


def test_a_product_picked_in_the_window_is_kept_and_the_message_names_the_rows_once():
    fake = FakeErp()
    fake.extra_products = [TWIN]
    _contract(fake)
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(), prof=PROF)
    plain = next(p for p in plan.catalog if p["ItemID"] == 2001)
    order_push.choose_product(plan, 0, plain)                            # 人在窗里刚挑了另一个同名的
    assert all(ln["item"]["ItemID"] == 2001 for ln in plan.lines)       # 不替人换回去
    said = plan.contract_problems()
    assert said == [f"第 1～3 行的产品「{NAME}」不在销售合同 S2611190002 里（这张合同里是：{TWIN['ItemName']}）"]
    # 从合同里挑一行：这一行连同同名的几行换成合同那一行的产品，挂得上了
    lid = plan.contract.lines[0]["LID"]
    assert order_push.choose_contract_line(plan, 0, lid)
    assert all(ln["item"]["ItemID"] == 2003 for ln in plan.lines) and plan.contract_problems() == []


def test_a_contract_with_a_really_different_product_still_refuses_and_says_what_it_has():
    fake = FakeErp()
    _contract(fake, ((310, "8mm超白钢化", 200.0), (186, "6mm白玻", 120.0)))
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(), prof=PROF)
        order_push.choose_contract(plan, plan.contract_candidates[0])
    assert plan.contract_problems() == [
        f"第 1～3 行的产品「{NAME}」不在销售合同 S2611190002 里（这张合同里是：8mm超白钢化、6mm白玻）"]
    assert all(ln["item"]["ItemID"] == 2001 for ln in plan.lines)       # 名字对不上的不动


def test_the_window_offers_the_contract_lines_on_a_row_that_is_not_in_it(monkeypatch):
    from PySide6.QtWidgets import QApplication, QComboBox

    QApplication.instance() or QApplication([])
    from ui.widgets.erp_push_dialog import ErpPushDialog

    fake = FakeErp()
    fake.extra_products = [TWIN]
    _contract(fake)
    s = _session(fake)
    plan = order_push.make_plan(s, _draft(), prof=PROF)
    plain = next(p for p in plan.catalog if p["ItemID"] == 2001)
    order_push.choose_product(plan, 0, plain)
    monkeypatch.setattr(order_push, "refresh_steps", lambda *a, **k: None)
    dlg = ErpPushDialog(plan, session=s)
    try:
        boxes = [b for b in dlg.findChildren(QComboBox, "erpPushContractLinePick")]
        assert len(boxes) == 3 and boxes[0].currentText() == "未对上"
        assert boxes[0].count() == 2 and TWIN["ItemName"] in boxes[0].itemText(1)
        boxes[0].activated.emit(1)                                       # 挑合同那一行
        assert all(ln["item"]["ItemID"] == 2003 for ln in plan.lines) and plan.contract_problems() == []
        from bll.widgets import erp_text

        assert all(dlg._lines.cellWidget(r, erp_text.LINE_CONTRACT_COL) is None for r in range(3))   # noqa: SLF001
        assert all(TWIN["ItemName"] in dlg._lines.item(r, erp_text.LINE_CONTRACT_COL).text() for r in range(3))
    finally:
        dlg.deleteLater()
        s.close()
