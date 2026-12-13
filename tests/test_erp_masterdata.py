"""ERP 直连录入第 4 期（2026-11-18）：窗里候选都不对时，人点了「新建」才在 ERP 里建资料——先做项目。

全在假 ERP（`tests/erp_fake.py`）上跑，零联网。真 ERP 上 2026-11-18 19:53 建过一个测试项目再删掉（`bll/erp_api/masterdata.py` 文件头）。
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
from bll.erp_api import masterdata, order_push  # noqa: E402
from bll.erp_api.session import ErpError, ErpSession  # noqa: E402
from bll.store import db, order_ops  # noqa: E402
from tests.erp_fake import FakeErp, URL, contract_line  # noqa: E402

CT_NO, CT_NAME = "01909", "天津盛某建筑工程有限公司"
PROF = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&", "contract_prefix": "S",
                "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01",
                                   "MinMJ": 0.5},
                "contract_defaults": {"DJType": "内销", "OursNo": "01"}, "approve_until": "F"}}
DRAFT = {
    "customer": CT_NAME, "project_name": "滨海新区某楼", "salesman": "翟某", "order_date": "2026-11-18",
    "delivery_date": "2026-11-25", "requirements": ["磨边：精磨四边；"],
    "items": [{"glass_no": "A-1", "product_config": "6mm白玻", "width_mm": "1000", "height_mm": "2000", "qty": "2",
               "area_m2": "4", "unit_price": "120", "amount": "480"}],
}


def _session(fake: FakeErp) -> ErpSession:
    return ErpSession(URL, "2026017", "pw", transport=fake.transport())


def _new_plan(s):
    plan = order_push.make_plan(s, DRAFT, prof=PROF)
    assert plan.project is None                                  # 这个客户名下没有这个名字的项目
    order_push.choose_new_project(plan, DRAFT["project_name"])
    for i in range(len(plan.new_contract)):
        order_push.set_new_contract_line(plan, i, commission="2", rebate="0")
    return plan


def test_a_project_is_created_once_and_found_by_name_afterwards():
    fake = FakeErp()
    customer = {"CTNo": CT_NO, "CTName": CT_NAME}
    with _session(fake) as s:
        project, created = masterdata.create_project(s, " 滨海新区某楼 ", customer, salesman_id="2021007")
        again, created_again = masterdata.create_project(s, "滨海新区某楼", customer)
    assert created and not created_again and again == project
    assert project["ProjectName"] == "滨海新区某楼" and project["ProjectCode"] == "004301"
    assert len(fake.projects_added) == 1
    body = fake.projects_added[0]
    assert body["ProjectCode"] == body["ProjectName"] == "滨海新区某楼"         # 编号交给 ERP 出
    assert body["CTNo"] == CT_NO and body["CTName"] == CT_NAME and body["BPID"] == "2021007" and body["Placed"] == "T"


def test_a_project_without_a_name_or_customer_is_not_created():
    fake = FakeErp()
    with _session(fake) as s:
        with pytest.raises(ErpError) as no_name:
            masterdata.create_project(s, "  ", {"CTNo": CT_NO})
        with pytest.raises(ErpError) as no_customer:
            masterdata.create_project(s, "某楼", {})
    assert no_name.value.code == no_customer.value.code == "plan" and not fake.projects_added


def test_the_new_project_is_created_before_the_contract_and_the_order_and_both_carry_it():
    fake = FakeErp()
    states = []
    with _session(fake) as s:
        plan = _new_plan(s)
        assert plan.problems() == []
        result = order_push.execute(s, plan, on_state=states.append)
    code = fake.projects[CT_NO][-1]["ProjectCode"]
    assert result["project_new"] == "滨海新区某楼" and plan.project["ProjectCode"] == code
    assert fake.orders[result["djno"]]["ProjectCode"] == code
    assert fake.contracts[result["contract"]]["ProjectCode"] == code
    paths = fake.paths()
    assert paths.index("/Project/Add") < paths.index("/SaleSoCtrl/Edit") < paths.index("/SellOrder/Edit")
    assert states[0].get("project_new") == "滨海新区某楼" and "contract" not in states[0]


def test_a_resumed_push_uses_the_project_it_created_and_says_so(tmp_path):
    fake = FakeErp()
    conn = db.connect(tmp_path / "erpf.db")
    try:
        oid, _ = order_ops.create_order(conn, customer=CT_NAME)
        erp_entry.save(conn, oid, dict(DRAFT, status="pending"))
        with _session(fake) as s:
            plan = _new_plan(s)
            fake.wrong_length_on_line = 1                        # 回读对不上：录到一半停下
            with pytest.raises(ErpError):
                order_push.push_for_order(conn, oid, s, plan)
        assert len(fake.projects_added) == 1
        fake.wrong_length_on_line = None
        with _session(fake) as s:
            plan = order_push.make_plan(s, DRAFT, prof=PROF)    # 人又开窗：名字对上了上一次建的那个项目
            assert plan.project["ProjectName"] == "滨海新区某楼"
            for i in range(len(plan.new_contract)):
                order_push.set_new_contract_line(plan, i, commission="2", rebate="0")
            result, said = order_push.push_for_order(conn, oid, s, plan)
            assert masterdata.create_project(s, "滨海新区某楼", {"CTNo": CT_NO})[1] is False
        assert len(fake.projects_added) == 1                     # 同名的已经有了：用它，不另建
        assert said.startswith(f"已录进 ERP：{result['djno']}，1 行，新建了项目「滨海新区某楼」")
    finally:
        conn.close()


def test_picking_an_existing_contract_with_a_project_drops_the_new_project():
    fake = FakeErp()
    fake.add_contract("S2611010003", CT_NO, CT_NAME, [contract_line(15001, "S2611010003", 186, "6mm白玻", 120)],
                      project=("003100", "盛某项目"))
    with _session(fake) as s:
        plan = order_push.make_plan(s, DRAFT, prof=PROF)
        order_push.choose_new_project(plan, "滨海新区某楼")
        order_push.choose_contract(plan, plan.contract_candidates[0])
        assert plan.new_project == "" and plan.project["ProjectCode"] == "003100"
        order_push.execute(s, plan)
    assert not fake.projects_added


def test_the_window_always_offers_a_new_project_and_prefills_a_name_the_customer_does_not_have():
    """2026-12-13 用户「在录入erp界面的项目里面无法新建项目」：「新建项目」挑了客户就永远在（原先只给客户名下没有的名字摆）；
    合同上写的名字客户名下没有才预填它。"""
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from bll.widgets import erp_text
    from ui.widgets.erp_push_dialog import ErpPushDialog

    fake = FakeErp()
    with _session(fake) as s:
        plan = order_push.make_plan(s, DRAFT, prof=PROF)
        dlg = ErpPushDialog(plan, session=s, conn_factory=None)
        try:
            names = [dlg._project.itemText(i) for i in range(dlg._project.count())]
            assert erp_text.new_project("滨海新区某楼") in names and names[-1] == erp_text.NO_PROJECT
            assert dlg._project.currentText() == erp_text.NO_PROJECT        # 缺省不新建：人点了才建
            dlg._project.setCurrentIndex(names.index(erp_text.new_project("滨海新区某楼")))
            dlg._on_project(dlg._project.currentIndex())
            assert plan.new_project == "滨海新区某楼" and plan.project is None
            dlg._fill()
            assert dlg._project.currentText() == erp_text.new_project("滨海新区某楼")
        finally:
            dlg.deleteLater()
        known = order_push.make_plan(s, dict(DRAFT, project_name="盛某项目"), prof=PROF)
        dlg = ErpPushDialog(known, session=s, conn_factory=None)
        try:
            names = [dlg._project.itemText(i) for i in range(dlg._project.count())]
            assert erp_text.NEW_PROJECT in names and dlg._project.currentText() == "盛某项目"
            assert not any(n.startswith(f"{erp_text.NEW_PROJECT}「") for n in names)   # 名字客户名下已有：不预填
        finally:
            dlg.deleteLater()
