"""录进 ERP 2026-12-02 那一笔：审单详情接进 ERP（业务员、联系人电话、包装、提货方式、送货地址）、表头照 ERP 窗口能改、
加工要求按 ERP 工序排好写全、新建产品逐层挑。假 ERP（`tests/erp_fake.py`），零联网。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll.erp_api import catalog, from_contract, new_product, order_push, steps  # noqa: E402
from bll.erp_api.session import ErpSession  # noqa: E402
from bll.inbox import answers, order_values  # noqa: E402
from bll.widgets import erp_text as _et  # noqa: E402
from bll.store import db, order_ops  # noqa: E402
from tests.erp_fake import FakeErp, URL  # noqa: E402

ORDER = {"切割": 10, "磨边": 28, "切边": 70, "打孔": 80, "彩釉": 100, "钢化": 160, "均质": 170, "外协镀膜": 175,
         "夹层合片": 201, "夹层下架": 202, "中空": 300, "粘副框": 350, "包装": 400}
LAM = ["切割", "磨边", "钢化", "夹层合片", "夹层下架", "中空", "包装"]
HOLLOW = ["切割", "磨边", "钢化", "中空", "包装"]
LAM_HOLLOW = "8mm超白钢化+1.52PVB(透明)+8mm超白钢化)+16A(结)+12mm超白钢化"     # 假 ERP 的 3003（各层带工艺流程）
PROF = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&",
                "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01",
                                   "PackType": "不需包装", "MinMJ": 0.5, "Needinv": 1},
                "pack_types": {"裸片": "不需包装", "木箱包装": "标准木箱"},
                "delivery_fh": {"乙方送货": "送货", "甲方自提": "自提", "送货": "送货", "自提": "自提"},
                "approve_until": "F"}}


def _draft(**more) -> dict:
    base = {"customer": "嘉林建设集团有限公司", "customer_no": "", "project_name": "", "salesman": "",
            "order_date": "2026-11-18", "delivery_date": "2026-11-25", "delivery_mode": "",
            "requirements": ["精磨四边。", "夹层：PVB透明胶片；", "中空：暖边条；", "成品质量符合国标。", "裸片，自提。"],
            "items": [{"glass_no": "A-1", "product_config": LAM_HOLLOW, "width_mm": "1000", "height_mm": "2000",
                       "qty": "1", "unit_price": "300"}]}
    base.update(more)
    return base


def _session(fake: FakeErp) -> ErpSession:
    return ErpSession(URL, "2026017", "pw", transport=fake.transport())


# ---------------------------------------------------------------- 加工要求按 ERP 工序排（纯函数）

def test_requirements_are_arranged_one_erp_step_per_line_with_the_contract_sentence_after_it():
    """用户：「加工要求需要按顺序包含所有的工艺步骤，包括打孔、夹层合片、夹层下架等等在合同上不会写的步骤」；
    拍板写法：每道工序一行、合同上那句接在后面，膜系这类排最前、固定话术排最后。"""
    lines = ["项目名称：某某", "膜系：南玻SUOWE-1", "精磨四边。", "钢化：打CCC标+代码；", "夹层：PVB透明胶片；",
             "中空：暖边条，黑色结构胶，充氩气；", "成品质量符合国标。", "此单价含税。", "裸片，自提。", "发货前付清余款"]
    got = steps.arrange(lines, {0: LAM}, {0: LAM_HOLLOW}, ORDER)
    assert got == ["项目名称：某某", "膜系：南玻SUOWE-1", "切割", "磨边：精磨四边", "钢化：打CCC标+代码",
                   "夹层合片：PVB透明胶片", "夹层下架", "中空：暖边条，黑色结构胶，充氩气", "包装：裸片，自提",
                   "成品质量符合国标。", "此单价含税。", "发货前付清余款"]
    assert steps.arrange(got, {0: LAM}, {0: LAM_HOLLOW}, ORDER) == got          # 幂等


def test_a_step_only_some_kinds_of_glass_take_names_those_kinds():
    route = steps.with_extras(LAM, [["打孔", "磨边"]], ORDER)
    products = {0: LAM_HOLLOW, 1: "8mm超白钢化+12Ar(结)+8mm超白钢化"}
    got = steps.arrange(["精磨四边"], {0: route, 1: HOLLOW}, products, ORDER)
    assert "打孔（夹层中空玻璃）" in got and "夹层合片（夹层中空玻璃）" in got and "中空" in got
    assert got.index("磨边：精磨四边") < got.index("打孔（夹层中空玻璃）") < got.index("钢化")


def test_edited_requirements_only_get_the_missing_step_names_inserted():
    got = steps.insert_missing(["精磨四边", "钢化：打标"], {0: HOLLOW}, {0: "x"}, ORDER)
    assert got == ["切割", "精磨四边", "钢化：打标", "中空", "包装"]


def test_step_name_lines_are_not_read_back_as_requirements():
    """补上的「均质」「包装」只写了工序名：不拿去认工序与包装，不然补的那一行会反过来让程序以为要加这道工序。"""
    names = steps.known_steps(ORDER)
    assert steps.content_lines(["均质", "夹层合片（夹层中空玻璃）", "均质：10mm做均质处理"], names) == ["均质：10mm做均质处理"]
    assert order_push.pack_parts(["包装：裸片，自提"]) == ("裸片", "自提")


def test_make_plan_arranges_the_box_and_the_erp_header_gets_every_step():
    fake = FakeErp(composites=True)
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(salesman="翟某"), prof=PROF)
        assert plan.step_routes == {0: LAM}
        assert plan.draft["requirements"] == ["切割", "磨边：精磨四边", "钢化", "夹层合片：PVB透明胶片", "夹层下架",
                                              "中空：暖边条", "包装：裸片，自提", "成品质量符合国标。"]
        assert plan.draft["requirements_source"] == _draft()["requirements"] and not plan.req_manual
        assert (plan.pack_type, plan.fh_type) == ("不需包装", "自提") and plan.problems() == []
        order_push.execute(s, plan)
    assert fake.headers_posted[0]["QltyMem"].split("&")[:5] == ["切割", "磨边：精磨四边", "钢化", "夹层合片：PVB透明胶片",
                                                               "夹层下架"]


def test_a_box_edited_by_hand_keeps_its_words_when_the_steps_change():
    fake = FakeErp(composites=True)
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(salesman="翟某"), prof=PROF)
        assert order_push.set_requirements(plan, "精磨四边\n注意：轻拿轻放")
        assert plan.req_manual
        order_push.refresh_steps(s, plan)
        got = plan.draft["requirements"]
        assert "精磨四边" in got and "注意：轻拿轻放" in got and "夹层下架" in got and "磨边：精磨四边" not in got
        assert order_push.requirements_default(plan)[0] == "切割"                  # 「还原」回到程序排好的那一份


# ---------------------------------------------------------------- 审单详情接进 ERP

@pytest.fixture
def conn():
    c = db.connect(":memory:")
    yield c
    c.close()


def test_the_salesman_written_in_the_audit_details_reaches_erp(conn):
    """用户：「已经在审单详情里写过的业务员姓名根本没有自动写上」。合同上没有业务员那一格（加工承揽合同本来就没有）：
    用审单详情里人填的，录单窗那一格写出处「审单详情」。"""
    oid, _ = order_ops.create_order(conn, customer="嘉林建设集团有限公司", project_name="尊御府")
    answers.fill(conn, oid, "salesman", "邱某")
    answers.fill(conn, oid, "contact_phone", "王总 13800138000")
    assert order_values.value_of(order_values.order_values(conn, oid, ["salesman"]), "salesman") == "邱某"
    draft = from_contract.enrich(conn, oid, _draft())
    assert draft["salesman"] == "邱某" and draft["customer_rep"] == "王总" and draft["customer_tel"] == "13800138000"
    assert set(draft["from_inbox"]) >= {"salesman", "customer_rep", "customer_tel"}
    fake = FakeErp(composites=True)
    with _session(fake) as s:
        plan = order_push.make_plan(s, draft, prof=PROF)
        assert (plan.salesman, plan.salesman_from) == ("邱某", "审单详情")
        assert (plan.link_man, plan.link_tel) == ("王总", "13800138000")
        order_push.execute(s, plan)
    head = fake.headers_posted[0]
    assert head["BizOpName"] == "邱某" and head["LinkMan"] == "王总" and head["Linktel"] == "13800138000"


def test_what_the_contract_says_is_not_overwritten_by_the_audit_details(conn):
    oid, _ = order_ops.create_order(conn, customer="嘉林建设集团有限公司", project_name="尊御府")
    answers.fill(conn, oid, "delivery_date", "2026-12-30")
    answers.fill(conn, oid, "salesman", "邱某")
    draft = from_contract.enrich(conn, oid, _draft(salesman="翟某"))
    assert draft["delivery_date"] == "2026-11-25" and draft["salesman"] == "翟某"
    assert "salesman" not in (draft.get("from_inbox") or [])


def test_packaging_transport_and_address_come_from_the_audit_details_when_the_contract_has_no_such_line(conn):
    oid, _ = order_ops.create_order(conn, customer="嘉林建设集团有限公司")
    answers.fill(conn, oid, "transport", "我司送货（附位置）")
    answers.fill(conn, oid, "delivery_address", "济南市历下区某路 8 号")
    answers.fill(conn, oid, "packaging", "标准木箱")
    draft = from_contract.enrich(conn, oid, _draft(salesman="翟某", requirements=["精磨四边。"]))
    fake = FakeErp(composites=True)
    with _session(fake) as s:
        plan = order_push.make_plan(s, draft, prof=PROF)
    assert (plan.fh_type, plan.dly_addr, plan.pack_type) == ("送货", "济南市历下区某路 8 号", "标准木箱")


def test_a_salesman_erp_does_not_know_stops_the_push():
    fake = FakeErp(composites=True)
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(salesman="张总"), prof=PROF)
    assert "业务员「张总」在 ERP 业务员里没有" in plan.problems()
    assert ("邱某", "2021003") in plan.salesmen


def test_header_cells_changed_in_the_window_stay_and_come_back_next_time():
    """录单窗表头能改（照 ERP 窗口）：人改过的不再被合同 / 审单详情推出来的盖掉；没录完再开窗接着用。"""
    fake = FakeErp(composites=True)
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(salesman="张总"), prof=PROF)
        order_push.set_header(plan, "salesman", "邱某")
        order_push.set_header(plan, "fh_type", "送货")
        order_push.set_header(plan, "delivery_date", "2026/12/01")
        order_push.set_requirements(plan, "精磨四边\n裸片，自提。")                 # 重推不盖人改的
        assert (plan.salesman, plan.fh_type, plan.delivery_date) == ("邱某", "送货", "2026-12-01")
        assert plan.problems() == []
        saved = dict(plan.draft)
    again = order_push.carry_requirements(_draft(salesman="张总"), saved)
    assert again["header_manual"]["salesman"] == "邱某"
    with _session(fake) as s:
        plan = order_push.make_plan(s, again, prof=PROF)
    assert plan.salesman == "邱某" and plan.fh_type == "送货"


# ---------------------------------------------------------------- 新建产品：逐层挑

def _products(fake):
    with _session(fake) as s:
        return catalog.products(s, refresh=True)


def test_a_missing_layer_is_offered_from_layers_erp_already_has_in_the_same_place():
    fake = FakeErp(composites=True)
    products = _products(fake)
    name = "15mm茶色钢化+12A(结)+8mm超白钢化"         # 「茶色」字典里没有：照字典拼不回原样，等人挑
    with _session(fake) as s:
        draft = new_product.plan_product(s, name, products)
    assert draft.missing == {0: "15mm茶色钢化"} and draft.chosen.get(2) == "8mm超白钢化"
    options = new_product.layer_options(products, draft.parts, 0)
    assert "12mm超白钢化" in options and "12A(结)" not in options              # 只摆同一种位置（中空里的玻璃）
    with _session(fake) as s:
        picked = new_product.plan_product(s, name, products, picks={0: "12mm超白钢化"})
    assert picked.problems == [] and picked.form["itemname"] == "12mm超白钢化+12A(结)+8mm超白钢化"


def test_a_name_that_differs_from_the_contract_is_no_longer_refused_and_an_existing_one_is_used():
    """原先「拼出来的名字…和要建的…对不上」整份作废（用户报的正是这一句）；现在照挑的各层拼，拼出来 ERP 里已经有了就用那一个。"""
    fake = FakeErp(composites=True)
    contract_name = "8mm超白双银LowE钢化+12A(结)+8mm超白钢化"
    draft = dict(_draft(salesman="翟某"), items=[dict(_draft()["items"][0], product_config=contract_name)])
    with _session(fake) as s:
        plan = order_push.make_plan(s, draft, prof=PROF)
        assert plan.lines[0]["item"] is None and order_push.may_create_product(plan, 0)
        choices = order_push.layer_choices(plan, 0)
        assert choices[0]["pick"] == "" and "8mm超白双银Low-e钢化" in choices[0]["options"]
        assert order_push.choose_new_product(plan, 0, session=s, picks={0: "8mm超白双银Low-e钢化"})
    assert plan.lines[0]["item"]["ItemID"] == 3001 and not order_push.is_new_item(plan.lines[0]["item"])


def test_the_new_product_window_lets_a_layer_be_picked(qapp=None):
    from PySide6.QtWidgets import QApplication, QComboBox

    QApplication.instance() or QApplication([])
    from ui.widgets.erp_new_product_dialog import ErpNewProductDialog
    from ui.widgets.erp_push_dialog import ErpPushDialog

    fake = FakeErp(composites=True)
    name = "15mm超白钢化+12A(结)+8mm超白钢化"
    draft = dict(_draft(salesman="翟某"), items=[dict(_draft()["items"][0], product_config=name)])
    with _session(fake) as s:
        plan = order_push.make_plan(s, draft, prof=PROF)
        push = ErpPushDialog(plan, session=s)
        try:
            push._exec_layer_dialog = False                                        # noqa: SLF001
            assert not push._new_product(0)                                        # noqa: SLF001 - 窗开着给人看
            dlg = push.last_layer_dialog
            # 2026-12-04 第二回：第 1 层 ERP 里没有，照字典拼得回合同上的写法，已经当「新建这一层」摆好、能点；人照样能换一层
            assert isinstance(dlg, ErpNewProductDialog) and dlg._ok.isEnabled()    # noqa: SLF001
            assert dlg._name.text() == name                                        # noqa: SLF001
            box = dlg._layers.cellWidget(0, 2)                                     # noqa: SLF001
            box = box if isinstance(box, QComboBox) else box.findChild(QComboBox)
            assert box.currentText() == "15mm超白钢化" + _et.LAYER_NEW_MARK
            dlg.pick_layer(0, "12mm超白钢化")
            assert dlg._ok.isEnabled() and dlg._name.text() == "12mm超白钢化+12A(结)+8mm超白钢化"   # noqa: SLF001
            assert push.apply_new_product(0, dlg.picks())
            assert order_push.is_new_item(plan.lines[0]["item"]) and plan.problems() == []
            dlg.deleteLater()
        finally:
            push.deleteLater()


def test_the_push_window_header_follows_the_erp_order_window_and_can_be_changed():
    from PySide6.QtWidgets import QApplication, QComboBox, QLineEdit

    QApplication.instance() or QApplication([])
    from bll.widgets import erp_text
    from ui.widgets.erp_push_dialog import ErpPushDialog

    fake = FakeErp(composites=True)
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(salesman="张总"), prof=PROF)
        dlg = ErpPushDialog(plan, session=s)
        try:
            salesman = dlg.findChild(QComboBox, "erpPushSalesman")
            assert salesman.currentText() == "张总"                               # ERP 名单里没有的也摆上
            i = salesman.findData("邱某")
            salesman.setCurrentIndex(i)
            salesman.activated.emit(i)
            assert plan.salesman == "邱某" and plan.manual["salesman"] == "邱某"
            pack = dlg.findChild(QComboBox, "erpPushPack")
            assert [pack.itemText(n) for n in range(pack.count())][:2] == ["不需包装", "标准木箱"]   # ERP 字典那一份
            addr = dlg.findChild(QLineEdit, "erpPushDlyAddr")
            addr.setText("济南")
            addr.editingFinished.emit()
            assert plan.dly_addr == "济南"
            assert erp_text.LINE_COLUMNS[erp_text.LINE_PRODUCT_COL] == "产品名称"
            assert dlg._needinv.text() == "是" and dlg._so_type.text() == "普通订单"   # noqa: SLF001
        finally:
            dlg.deleteLater()
