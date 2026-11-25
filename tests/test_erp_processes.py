"""录进 ERP：合同加工要求里的工序（彩釉、均质、外协镀膜…）对上每一行每一片的工艺流程（2026-11-18，`bll/erp_api/processes.py`）；
审到生效之后读回 ERP 生成的生产任务单号（JX….1、JX….2）；单号被 ERP 重新发给了别的单时不碰它。

全在假 ERP（`tests/erp_fake.py`）上跑，零联网。真 ERP 上怎么记的见 `processes.py` 文件头（300 张已工艺确认的订单逐片比过）。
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
from bll.erp_api import approve, order_push, processes  # noqa: E402
from bll.erp_api.session import ErpError, ErpSession  # noqa: E402
from bll.erp_api.settings import order_settings  # noqa: E402
from bll.store import db, order_ops  # noqa: E402
from tests.erp_fake import GLAZED_PRODUCT, URL, FakeErp  # noqa: E402

SPECS = {"彩釉": {"wip": "彩釉", "words": ["彩釉", "烤漆"], "panes": "faces", "name": "彩釉", "at": "before_temper"},
         "均质": {"wip": "均质", "words": ["均质"], "panes": "tempered", "name": "均质", "at": "after_temper"},
         "外协镀膜": {"wip": "外协镀膜", "words": ["先钢化后镀膜", "外协镀膜"], "panes": "coated"}}
PROF = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&",
                "order_defaults": {"SoType": "002", "SoTypeName": "内部试制", "SoType2": "内销", "OursNo": "01",
                                   "PackType": "不需包装", "MinMJ": 0.5},
                "approve_until": "F", "processes": SPECS}}
PRODUCT = "12mm超白双银LOW-E钢化+12Ar(结)+12mm超白钢化"
DRAFT = {
    "customer": "嘉林建设集团有限公司", "customer_no": "", "project_name": "尊御府", "salesman": "翟某",
    "order_date": "2026-11-18", "delivery_date": "2026-11-25",
    "requirements": ["磨边：精磨四边；", "彩釉：白色满版，彩釉面在室外看第四面；", "中空：折弯铝条，黑色结构胶，充氩气；"],
    "items": [{"glass_no": "南主-7", "product_config": PRODUCT, "width_mm": "2120", "height_mm": "2570", "qty": "1",
               "unit_price": "470"},
              {"glass_no": "南主-8", "product_config": PRODUCT, "width_mm": "1000", "height_mm": "1200", "qty": "2",
               "unit_price": "470"}],
}


def _session(fake: FakeErp) -> ErpSession:
    return ErpSession(URL, "2026017", "pw", transport=fake.transport())


def _settings(**more):
    return order_settings({"erp": dict(PROF["erp"], **more)})


# ---------------------------------------------------------------- 认工序（纯函数）

def test_a_face_number_names_the_pane():
    needs = processes.plan_needs(["彩釉：白色满版，彩釉面在室外看第四面；"], [PRODUCT], _settings())
    assert [(n.key, n.wip, n.target) for n in needs] == [("彩釉", "彩釉", "1")]
    assert needs[0].pane_list() == [1] and needs[0].quote.startswith("彩釉")


def test_without_a_face_on_a_two_pane_unit_the_person_picks():
    needs = processes.plan_needs(["彩釉：新颜色+新图案"], [PRODUCT], _settings())
    assert len(needs) == 1 and needs[0].target == ""
    assert [k for k, _ in needs[0].options] == ["0", "1", processes.ALL, processes.SKIP]
    assert processes.problems(needs) == [f"加工要求里的「彩釉」（{PRODUCT}）还没挑做在哪几片"]
    assert processes.choose(needs[0], processes.ALL) and needs[0].pane_list() is None and not processes.problems(needs)
    single = processes.plan_needs(["彩釉：白色"], ["8mm超白钢化"], _settings())
    assert single[0].target == "0"                                  # 只有一片：就是它


def test_saying_it_is_not_done_is_not_a_need():
    for text in ("不做彩釉", "不要彩釉；", "彩釉：无", "无需均质处理", "不用做均质", "不需要做均质处理", "钢化：不打钢化标"):
        assert processes.plan_needs([text], [PRODUCT], _settings()) == [], text


def test_heat_soak_goes_to_the_tempered_panes_of_the_thickness_said():
    products = ["10mm超白钢化+12Ar(结)+10mm超白钢化", "8mm超白钢化+12Ar(结)+8mm超白"]
    needs = processes.plan_needs(["均质：10mm全钢化做均质处理"], products, _settings())
    assert [(n.product, n.target) for n in needs] == [(products[0], processes.ALL)]
    needs = processes.plan_needs(["均质：钢化玻璃做均质"], ["8mm超白钢化+12Ar(结)+8mm超白"], _settings())
    assert [(n.target, n.pane_list()) for n in needs] == [("0", [0])]


def test_a_structure_label_scopes_the_line_to_that_unit():
    products = ["8mm超白钢化+12Ar(结)+8mm超白钢化+12Ar(结)+8mm超白钢化", "6mm超白钢化+12A(结)+6mm超白钢化"]
    needs = processes.plan_needs(["均质：三玻两腔的玻璃均质处理"], products, _settings())
    assert [n.product for n in needs] == [products[0]] and needs[0].target == processes.ALL


def test_outsourced_coating_goes_to_the_coated_pane():
    needs = processes.plan_needs(["镀膜：先钢化后镀膜"], [PRODUCT], _settings())
    assert [(n.wip, n.target, n.after) for n in needs] == [("外协镀膜", "0", "")]


def test_nothing_configured_means_nothing_is_read():
    assert processes.plan_needs(DRAFT["requirements"], [PRODUCT], order_settings({"erp": {}})) == []


def test_the_erp_spelling_inserts_the_word_around_the_temper():
    need = processes.ProcessNeed(key="彩釉", wip="彩釉", after="", product=PRODUCT, target="1")
    assert processes.variant_name(PRODUCT, [need], _settings()) == "12mm超白双银LOW-E钢化+12Ar(结)+12mm超白彩釉钢化"
    soak = processes.ProcessNeed(key="均质", wip="均质", after="", product=PRODUCT, target=processes.ALL)
    assert processes.variant_name(PRODUCT, [need, soak], _settings()) == \
        "12mm超白双银LOW-E钢化均质+12Ar(结)+12mm超白彩釉钢化均质"
    coat = processes.ProcessNeed(key="外协镀膜", wip="外协镀膜", after="", product=PRODUCT, target="0")
    assert processes.variant_name(PRODUCT, [coat], _settings()) == ""        # 没配 name：不另挑产品


def test_a_process_goes_where_the_erp_dictionary_orders_it():
    order = {"切割": 10, "磨边": 28, "打孔": 80, "彩釉": 100, "钢化": 160, "均质": 170, "外协镀膜": 175, "中空": 300,
             "包装": 400}
    base = ["切割", "磨边", "钢化", "中空", "包装"]
    assert processes.insert_wip(base, "彩釉", "", order) == ["切割", "磨边", "彩釉", "钢化", "中空", "包装"]
    assert processes.insert_wip(base, "均质", "", order) == ["切割", "磨边", "钢化", "均质", "中空", "包装"]
    assert processes.insert_wip(["切割", "磨边", "钢化", "均质", "中空"], "外协镀膜", "", order) == \
        ["切割", "磨边", "钢化", "均质", "外协镀膜", "中空"]
    assert processes.insert_wip(base, "钢化", "", order) == base
    assert processes.insert_wip(base, "外协钢化单片", "", order) is None      # 字典里没有先后：要在本厂资料写 after
    assert processes.insert_wip(base, "打孔", "磨边", order) == ["切割", "磨边", "打孔", "钢化", "中空", "包装"]


def test_settings_are_read_and_checked_when_handed_down():
    from bll.auth.company_provision import validate_company_yaml

    got = order_settings({"erp": {"processes": {"彩釉": {"wip": "彩釉", "words": ["彩釉"], "panes": "faces", "at": "x"},
                                                "坏的": {"wip": "均质", "words": "均质", "panes": "tempered"},
                                                "乱的": {"wip": "均质", "words": ["均质"], "panes": "几片"}}}})
    assert got["processes"] == {"彩釉": {"wip": "彩釉", "words": ["彩釉"], "panes": "faces", "name": "", "at": "",
                                         "after": ""}}
    ok, why = validate_company_yaml('name: "某厂"\nerp:\n  processes:\n    彩釉: {wip: "彩釉", words: ["彩釉"], panes: "faces"}\n')
    assert ok is not None and why == ""
    bad, why = validate_company_yaml('name: "某厂"\nerp:\n  processes:\n    彩釉: {wip: "彩釉", words: "彩釉", panes: "faces"}\n')
    assert bad is None and "processes" in why


# ---------------------------------------------------------------- 挑产品

def test_an_erp_product_that_already_carries_the_process_is_picked():
    fake = FakeErp()
    fake.extra_products = [GLAZED_PRODUCT]
    with _session(fake) as s:
        plan = order_push.make_plan(s, DRAFT, prof=PROF)
    assert [ln["item"]["ItemID"] for ln in plan.lines] == [2002, 2002]
    assert {ln["how"] for ln in plan.lines} == {"process"} and not plan.problems()
    order_push.choose_process(plan, 0, processes.SKIP)                 # 不录这道工序：回到照合同名字对上的那个
    assert [ln["item"]["ItemID"] for ln in plan.lines] == [2001, 2001]
    order_push.choose_process(plan, 0, "1")
    assert [ln["item"]["ItemID"] for ln in plan.lines] == [2002, 2002]


def test_a_product_the_person_picked_is_not_swapped():
    fake = FakeErp()
    fake.extra_products = [GLAZED_PRODUCT]
    with _session(fake) as s:
        plan = order_push.make_plan(s, dict(DRAFT, requirements=["彩釉：白色"]), prof=PROF)
        assert plan.lines[0]["item"]["ItemID"] == 2001 and plan.processes[0].target == ""
        order_push.choose_product(plan, 0, plan.lines[0]["item"])
        order_push.choose_process(plan, 0, "1")
    assert [ln["item"]["ItemID"] for ln in plan.lines] == [2001, 2001]


# ---------------------------------------------------------------- 录、审、任务单

def test_the_pane_gets_the_process_at_process_confirmation_and_the_task_numbers_come_back(tmp_path):
    fake = FakeErp()
    conn = db.connect(tmp_path / "erpf.db")
    try:
        oid, _ = order_ops.create_order(conn, customer=DRAFT["customer"])
        erp_entry.save(conn, oid, dict(DRAFT, status="pending"))
        prof = {"erp": dict(PROF["erp"], approve_until="T")}
        with _session(fake) as s:
            plan = order_push.make_plan(s, erp_entry.load(conn, oid), prof=prof)
            assert [ln["item"]["ItemID"] for ln in plan.lines] == [2001, 2001]   # ERP 里没有带彩釉的：照合同名字
            result, said = order_push.push_for_order(conn, oid, s, plan)
        djno = result["djno"]
        ids = [ln["ID"] for ln in fake.lines[djno]]
        assert result["routes"] == {str(i): [["彩釉", "", [1]]] for i in ids}
        for line_id in ids:
            assert fake.wips[(djno, line_id, "A")] == "切割,磨边,钢化,中空,包装"
            assert fake.wips[(djno, line_id, "B")] == "切割,磨边,彩釉,钢化,中空,包装"
        assert result["approval"]["placed"] == "T"
        assert [t["djno"] for t in result["approval"]["tasks"]] == [f"{djno}.1"]
        assert f"ERP 生成了生产任务单 {djno}.1" in said
        assert order_ops.find_order(conn, djno)["id"] == oid                  # JX 号写回了这一单（不带 .n）
        assert [t["djno"] for t in erp_entry.load(conn, oid)["erp"]["tasks"]] == [f"{djno}.1"]
    finally:
        conn.close()


def test_a_pane_the_erp_product_does_not_have_stops_before_process_confirmation():
    fake = FakeErp()
    with _session(fake) as s:
        plan = order_push.make_plan(s, dict(DRAFT, requirements=["彩釉：彩釉面在室外看第六面"],
                                            items=[dict(DRAFT["items"][0], product_config="8mm超白钢化")]), prof=PROF)
        assert plan.processes[0].target == ""                               # 一片玻璃没有第六面：由人挑
        order_push.choose_process(plan, 0, "0")
        result = order_push.execute(s, plan)
        fake.orders[result["djno"]]["SizeQR"] = "T"
        got = order_push.approve_only(s, result["djno"], plan.settings, until="T",
                                      routes={k: [["彩釉", "", [3]]] for k in result["routes"]})
    assert not got["done"] and "只有 1 片玻璃" in got["said"] and not fake.wip_edits


def test_a_skipped_process_is_said_and_not_entered(tmp_path):
    fake = FakeErp()
    conn = db.connect(tmp_path / "erpf.db")
    try:
        oid, _ = order_ops.create_order(conn, customer=DRAFT["customer"])
        erp_entry.save(conn, oid, dict(DRAFT, status="pending"))
        with _session(fake) as s:
            plan = order_push.make_plan(s, erp_entry.load(conn, oid), prof=PROF)
            order_push.choose_process(plan, 0, processes.SKIP)
            result, said = order_push.push_for_order(conn, oid, s, plan)
        assert result["routes"] == {} and f"工序没录进 ERP：彩釉（{PRODUCT}）" in said
    finally:
        conn.close()


def test_tasks_are_read_by_the_order_number_and_kept_in_order():
    fake = FakeErp()
    with _session(fake) as s:
        result = order_push.execute(s, order_push.make_plan(s, dict(DRAFT, requirements=[]), prof=PROF))
        djno = result["djno"]
        assert approve.tasks_of(s, djno) == []                              # 还没生效：没有任务单
        fake.orders[djno]["Placed"] = "T"
        line = fake.lines[djno][1]
        fake.wips[(djno, line["ID"], "A")] = "切割,磨边,打孔,钢化,中空,包装"     # 一行多了打孔：ERP 分成两张
        got = approve.tasks_of(s, djno)
    assert [t["djno"] for t in got] == [f"{djno}.1", f"{djno}.2"]


# ---------------------------------------------------------------- 单号被重新发出去

def test_an_order_number_the_erp_gave_to_someone_else_is_left_alone():
    fake = FakeErp()
    with _session(fake) as s:
        plan = order_push.make_plan(s, dict(DRAFT, requirements=[]), prof=PROF)
        first = order_push.execute(s, plan)
        theirs = fake.orders[first["djno"]]
        theirs.update(DJID=99999, CTNo="00031", CTName="样品")              # 我们那张被删了，号给了别人的一张草稿
        their_lines = list(fake.lines[first["djno"]])
        again = order_push.execute(s, plan, state={"djno": first["djno"], "djid": first["djid"], "step": "lines"})
    assert again["djno"] != first["djno"] and again["reissued"] == first["djno"]
    assert fake.orders[first["djno"]]["CTName"] == "样品" and fake.lines[first["djno"]] == their_lines


def test_a_contract_number_given_to_another_customer_is_not_reused():
    from tests.erp_fake import FakeErp as _Fake

    fake = _Fake()
    fake.add_contract("S2611180099", "00031", "样品", [])
    with _session(fake) as s:
        prof = {"erp": dict(PROF["erp"], contract_required=True, contract_prefix="S",
                            contract_defaults={"DJType": "内销"})}
        plan = order_push.make_plan(s, dict(DRAFT, requirements=[]), prof=prof)
        if plan.contract_mode != "new":
            order_push.choose_contract(plan, None)
        for row in plan.new_contract:
            order_push.set_new_contract_line(plan, plan.new_contract.index(row), commission="1", rebate="0")
        try:
            got = order_push.execute(s, plan, state={"contract": "S2611180099"})
        except ErpError as exc:
            pytest.fail(exc.said)
    assert got["contract"] != "S2611180099" and got["contract_new"]


# ---------------------------------------------------------------- 录单窗

def test_the_window_lists_the_processes_and_a_pick_swaps_the_product():
    from PySide6.QtWidgets import QApplication, QComboBox

    QApplication.instance() or QApplication([])
    from ui.widgets.erp_push_dialog import ErpPushDialog

    fake = FakeErp()
    fake.extra_products = [GLAZED_PRODUCT]
    with _session(fake) as s:
        plan = order_push.make_plan(s, dict(DRAFT, requirements=["彩釉：白色满版"]), prof=PROF)
        dlg = ErpPushDialog(plan, session=s, conn_factory=None)
        try:
            assert dlg._procs.isVisibleTo(dlg) and dlg._procs.rowCount() == 1
            assert dlg._procs.item(0, 0).text() == "彩釉" and dlg._procs.item(0, 2).text() == "彩釉：白色满版"
            box = dlg._procs.cellWidget(0, 3).findChild(QComboBox) or dlg._procs.cellWidget(0, 3)
            assert box.currentIndex() == -1 and not dlg.try_accept()
            dlg._on_process(0, "1")
            assert plan.processes[0].target == "1"
            pick = dlg._lines.cellWidget(0, 2)
            pick = pick if isinstance(pick, QComboBox) else pick.findChild(QComboBox)
            assert pick.currentText() == GLAZED_PRODUCT["ItemName"]
        finally:
            dlg.deleteLater()
        none = order_push.make_plan(s, dict(DRAFT, requirements=[]), prof=PROF)
        dlg = ErpPushDialog(none, session=s, conn_factory=None)
        try:
            assert not dlg._procs.isVisibleTo(dlg)
        finally:
            dlg.deleteLater()


# ---------------------------------------------------------------- 账款按项目分的客户要挂项目

def test_a_customer_whose_accounts_go_by_project_needs_a_project_before_entering():
    fake = FakeErp()
    for c in fake.customers:
        c["IsCountAR"] = "T"                    # 锦绣前程 1889 家客户全是 T：不挂项目的单审不了
    with _session(fake) as s:
        plan = order_push.make_plan(s, dict(DRAFT, project_name="", requirements=[]), prof=PROF)
        assert plan.project is None
        assert "客户「嘉林建设集团有限公司」在 ERP 里账款按项目分，这一单还没挑项目" in plan.problems()
        with pytest.raises(ErpError):
            order_push.execute(s, plan)
        order_push.choose_project(plan, plan.project_candidates[0])
        assert not plan.problems()
        named = order_push.make_plan(s, dict(DRAFT, requirements=[]), prof=PROF)       # 合同上写了项目、对上了
        assert named.project["ProjectName"] == "尊御府" and not named.problems()


def test_editing_the_requirements_replans_the_processes_and_keeps_a_pick_whose_sentence_did_not_change():
    """人在窗里改了加工要求（2026-11-23）：工序照新的几行重认；哪一句没动、人挑过做在哪几片的照留。"""
    draft = dict(DRAFT, requirements=["磨边：精磨四边；", "彩釉：新颜色+新图案"])
    with _session(FakeErp()) as s:
        plan = order_push.make_plan(s, draft, prof=PROF)
        assert [n.target for n in plan.processes] == [""] and plan.problems()
        order_push.choose_process(plan, 0, "1")
        assert order_push.set_requirements(plan, ["磨边：精磨四边；", "彩釉：新颜色+新图案", "均质：全钢化做均质处理"])
        got = {n.key: n.target for n in plan.processes}
        assert got == {"彩釉": "1", "均质": processes.ALL}                 # 彩釉那一句没动：人挑的照留；多了均质
        order_push.set_requirements(plan, ["磨边：精磨四边；", "彩釉：白色满版，彩釉面在室外看第二面；"])
        assert [(n.key, n.target) for n in plan.processes] == [("彩釉", "0")]            # 那一句改了：照新的一句认
        order_push.set_requirements(plan, ["磨边：精磨四边；"])
        assert plan.processes == [] and plan.problems() == []
