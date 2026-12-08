"""ERP 直连录入第 4 期（2026-11-18）：客户对不上、人点了「新建客户」，录的时候在 ERP 里建客户 → 第一个项目 → 启用。

全在假 ERP（`tests/erp_fake.py`）上跑，零联网。假 ERP 照真 ERP 的两条规矩：新客户先存成未启用；名下没有项目不许启用
（真 ERP 2026-11-18 20:09 跑过整条，见 `bll/erp_api/masterdata.py` 文件头）。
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
from bll.erp_api import catalog, masterdata, order_push  # noqa: E402
from bll.erp_api.session import ErpError, ErpSession  # noqa: E402
from bll.erp_api.settings import order_settings  # noqa: E402
from bll.store import db, order_ops  # noqa: E402
from tests.erp_fake import FakeErp, URL  # noqa: E402

PROF = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&", "contract_prefix": "S",
                "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01",
                                   "MinMJ": 0.5},
                "contract_defaults": {"DJType": "内销", "OursNo": "01"}, "approve_until": "F",
                "contract_required": True,
                "customer_defaults": {"FCtry": "中国", "Curcy": "人民币", "MinMJ": 0.5, "FSaved": "T"}}}
DRAFT = {
    "customer": "沧州李某", "project_name": "", "salesman": "", "order_date": "2026-11-18",
    "delivery_date": "2026-11-25", "requirements": ["磨边：精磨四边；"],
    "items": [{"glass_no": "A-1", "product_config": "6mm白玻", "width_mm": "1000", "height_mm": "2000", "qty": "2",
               "area_m2": "4", "unit_price": "120", "amount": "480"}],
}


def _session(fake: FakeErp) -> ErpSession:
    return ErpSession(URL, "2026017", "pw", transport=fake.transport())


def _new_customer(**more) -> masterdata.NewCustomer:
    base = {"name": "沧州李某", "fcat": "散户", "province": "河北省", "city": "沧州市", "region": "京津冀地区",
            "salesman": "邱某", "salesman_id": "2021003", "linkman": "李某", "tel": "13800000000"}
    base.update(more)
    return masterdata.NewCustomer(**base)


def _new_plan(s, conn=None):
    plan = order_push.make_plan(s, DRAFT, prof=PROF, conn=conn)
    order_push.choose_new_customer(plan, _new_customer())
    for i in range(len(plan.new_contract)):
        order_push.set_new_contract_line(plan, i, commission="2", rebate="0")
    return plan


def test_place_and_region_are_guessed_from_the_erp_own_customer_records():
    fake = FakeErp()
    with _session(fake) as s:
        known = catalog.customers(s, refresh=True)
    assert masterdata.guess_place("沧州李某", known) == ("河北省", "沧州市")
    assert masterdata.guess_place("天津王某装饰", known) == ("天津市", "天津市")
    assert masterdata.guess_place("山东某玻璃", known) == ("山东省", "")
    assert masterdata.guess_place("某某公司", known) == ("", "")
    assert masterdata.region_of("河北省", known) == "京津冀地区" and masterdata.region_of("湖北省", known) == ""


def test_options_come_from_the_erp_dictionaries():
    fake = FakeErp()
    with _session(fake) as s:
        got = masterdata.customer_options(s)
    assert got["fcats"] == ["幕墙公司", "玻璃公司", "散户"] and "京津冀地区" in got["regions"]
    assert got["provinces"][:3] == ["北京市", "天津市", "河北省"] and ("邱某", "2021003") in got["salesmen"]


def test_a_new_customer_is_created_then_given_its_first_project_then_enabled():
    fake = FakeErp()
    created_no = []
    with _session(fake) as s:
        customer, project, created = masterdata.set_up_customer(
            s, _new_customer(), order_settings(PROF), on_created=created_no.append)
    assert created and customer["CTNo"] == "01916" == created_no[0] and customer["CTName"] == "沧州李某"
    body = fake.customers_added[0]
    assert body["CTNo"] == body["PrimaryNo"] == "01916" and body["PrimaryName"] == "沧州李某"
    assert body["FCat"] == "散户" and body["FProvince"] == "河北省" and body["FSort"] == "京津冀地区"
    assert body["BPName"] == "邱某" and body["BPID"] == "2021003" and body["Linkman"] == "李某"
    assert body["FCtry"] == "中国" and body["Curcy"] == "人民币" and body["IsHT"] == "F"
    assert project["ProjectName"] == "沧州李某"                                # 没有项目名：第一个项目用客户名
    paths = fake.paths()
    assert paths.index("/Customer/Add") < paths.index("/Project/Add") < paths.index("/Customer/Edit")
    assert next(c for c in fake.customers if c["CTNo"] == "01916")["Placed"] == "T"


def test_an_existing_customer_with_the_same_name_is_used_and_left_alone():
    fake = FakeErp()
    with _session(fake) as s:
        customer, project, created = masterdata.set_up_customer(
            s, _new_customer(name="沧州耀达玻璃制品有限公司"), order_settings(PROF))
    assert not created and project is None and customer["CTNo"] == "00300"
    assert "/Customer/Add" not in fake.paths() and "/Customer/Edit" not in fake.paths()


def test_a_new_customer_needs_its_key_fields_and_the_factory_defaults():
    assert _new_customer(fcat="", region="").problems() == ["新建客户没填统计分类、物流区域"]
    fake = FakeErp()
    no_defaults = {"erp": {k: v for k, v in PROF["erp"].items() if k != "customer_defaults"}}
    with _session(fake) as s:
        with pytest.raises(ErpError) as err:
            masterdata.create_customer(s, _new_customer(), order_settings(no_defaults))
        plan = order_push.make_plan(s, DRAFT, prof=no_defaults)
        order_push.choose_new_customer(plan, _new_customer())
    assert "customer_defaults" in err.value.said and not fake.customers_added
    assert any("customer_defaults" in p for p in plan.problems())


def test_the_order_for_a_new_customer_creates_customer_project_contract_and_order_in_that_order(tmp_path):
    fake = FakeErp()
    conn = db.connect(tmp_path / "erpf.db")
    try:
        oid, _ = order_ops.create_order(conn, customer="沧州李某")
        erp_entry.save(conn, oid, dict(DRAFT, status="pending"))
        with _session(fake) as s:
            plan = _new_plan(s)
            assert plan.customer is None and plan.salesman == "邱某" and plan.salesman_from == "新建客户"
            assert plan.contract_mode == "new" and plan.problems() == []
            result, said = order_push.push_for_order(conn, oid, s, plan)
        assert result["customer_new"] == "01916"
        head = fake.orders[result["djno"]]
        assert head["CTNo"] == "01916" and head["ProjectName"] == "沧州李某" and head["BizOpName"] == "邱某"
        assert fake.contracts[result["contract"]]["CTNo"] == "01916"
        paths = fake.paths()
        assert paths.index("/Customer/Add") < paths.index("/SaleSoCtrl/Edit") < paths.index("/SellOrder/Edit")
        assert said.startswith(f"已录进 ERP：{result['djno']}，1 行，新建了客户「沧州李某」")
        with _session(fake) as s:                                 # 下一次同名直接对上（记下了），不再问新建
            again = order_push.make_plan(s, DRAFT, prof=PROF, conn=conn)
        assert again.customer["CTNo"] == "01916"
    finally:
        conn.close()


def test_a_push_broken_after_the_customer_was_created_goes_on_with_that_customer(tmp_path):
    fake = FakeErp()
    conn = db.connect(tmp_path / "erpf.db")
    try:
        oid, _ = order_ops.create_order(conn, customer="沧州李某")
        erp_entry.save(conn, oid, dict(DRAFT, status="pending"))
        fake.fail_project_add_once = True                      # 客户建好了、建第一个项目时 ERP 回失败
        with _session(fake) as s:
            with pytest.raises(ErpError):
                order_push.push_for_order(conn, oid, s, _new_plan(s))
        assert erp_entry.load(conn, oid)["erp_state"]["customer_new"] == "01916"
        assert next(c for c in fake.customers if c["CTNo"] == "01916")["Placed"] == "F"
        with _session(fake) as s:
            plan = order_push.make_plan(s, DRAFT, prof=PROF)    # 人又开窗：又点了「新建客户」
            order_push.choose_new_customer(plan, _new_customer())
            for i in range(len(plan.new_contract)):
                order_push.set_new_contract_line(plan, i, commission="2", rebate="0")
            result, _said = order_push.push_for_order(conn, oid, s, plan)
        assert len(fake.customers_added) == 1 and result["customer_new"] == "01916"
        assert next(c for c in fake.customers if c["CTNo"] == "01916")["Placed"] == "T"
    finally:
        conn.close()


def test_editing_the_new_customer_keeps_what_was_typed_into_the_new_contract():
    fake = FakeErp()
    with _session(fake) as s:
        plan = _new_plan(s)
    order_push.choose_new_customer(plan, _new_customer(city="黄骅市"))
    assert plan.new_contract[0].commission == "2" and plan.new_customer.city == "黄骅市"
    order_push.choose_new_customer(plan, _new_customer(contract=True))      # 合同户：本来就要挂合同，不重来
    assert plan.new_contract[0].commission == "2"


def test_the_window_offers_a_new_customer_and_fills_its_fields_from_erp_records():
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from bll.widgets import erp_text
    from ui.widgets.erp_push_dialog import ErpPushDialog

    fake = FakeErp()
    with _session(fake) as s:
        plan = order_push.make_plan(s, dict(DRAFT, salesman="邱某", customer_rep="李某", customer_tel="138"),
                                    prof=PROF)
        dlg = ErpPushDialog(plan, session=s, conn_factory=None)
        try:
            names = [dlg._customer.itemText(i) for i in range(dlg._customer.count())]
            assert erp_text.new_customer("沧州李某") in names and not dlg._new_cust.isVisibleTo(dlg)
            dlg._on_customer(names.index(erp_text.new_customer("沧州李某")))
            assert dlg._new_cust.isVisibleTo(dlg) and plan.new_customer is not None
            nc = dlg._nc
            # 省、市、区县只许从 ERP 的地区表里挑（2026-12-07 第 3 条）：市照省摆、区县照市摆，区县人挑
            assert nc["province"].currentText() == "河北省" and nc["city"].currentText() == "沧州市"
            assert [nc["district"].itemText(i) for i in range(nc["district"].count())] == ["新华区", "青县", "沧县"]
            assert nc["district"].currentIndex() == -1
            assert nc["region"].currentText() == "京津冀地区" and nc["salesman"].currentText() == "邱某"
            assert nc["linkman"].text() == "李某" and nc["tel"].text() == "138"
            assert nc["fcat"].currentIndex() == -1                          # 统计分类人挑，不猜
            assert dlg._project.currentText() == erp_text.new_project("沧州李某") and not dlg._project.isEnabled()
            assert "新建客户没填统计分类" in "；".join(plan.problems())
            nc["fcat"].setCurrentIndex(nc["fcat"].findData("散户"))
            dlg._on_new_customer_field()
            assert plan.new_customer.fcat == "散户"
            nc["district"].setCurrentIndex(nc["district"].findData("青县"))
            dlg._on_new_customer_field()
            assert plan.new_customer.district == "青县" and plan.project_area == "河北省沧州市青县"
            nc["province"].setCurrentIndex(nc["province"].findData("山东省"))
            dlg._on_new_customer_field()
            assert plan.new_customer.region == "华东地区" and nc["region"].currentText() == "华东地区"
            assert (plan.new_customer.city, plan.new_customer.district) == ("", "")     # 省换了：市、区县重挑
            assert dlg._customer.currentText() == erp_text.new_customer("沧州李某")
        finally:
            dlg.deleteLater()


# ---------------------------------------------------------------- 2026-11-24：新建客户永远在、能搜 ERP 全部客户

def _customer_names(dlg) -> list[str]:
    return [dlg._customer.itemText(i) for i in range(dlg._customer.count())]


def test_new_customer_is_always_the_last_choice_even_without_a_name():
    """用户 2026-11-24：「需要能在erp里新建客户而不是只能对应已有客户」。需方空着、或 ERP 里已有同名的，下拉最后照样有「新建客户」，
    名称在那一块里填；没对上时那一格空着（占位「搜索」）。"""
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from bll.widgets import erp_text
    from ui.widgets.erp_push_dialog import ErpPushDialog

    fake = FakeErp()
    with _session(fake) as s:
        blank = order_push.make_plan(s, dict(DRAFT, customer=""), prof=PROF)
        same = order_push.make_plan(s, dict(DRAFT, customer="沧州耀达玻璃制品有限公司"), prof=PROF)
        for plan in (blank, same):
            dlg = ErpPushDialog(plan, session=s, conn_factory=None)
            try:
                names = _customer_names(dlg)
                assert names[-1] == erp_text.FIELD_NEW_CUSTOMER
                if plan is blank:
                    assert dlg._customer.currentIndex() == -1 and dlg._customer.lineEdit().placeholderText() == "搜索"
                    dlg._on_customer(len(names) - 1)
                    assert plan.new_customer is not None and plan.new_customer.name == ""
                    assert "新建客户没填名称" in "；".join(plan.problems())
                else:
                    assert dlg._customer.currentText() == "沧州耀达玻璃制品有限公司"
            finally:
                dlg.deleteLater()


def test_any_erp_customer_can_be_searched_and_picked():
    """客户那一格能打字搜 ERP 全部客户（不止相近的那几家），选中一家同在下拉里挑；打了几个字没挑就走开，摆回原来那一项。"""
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from ui.widgets.erp_push_dialog import ErpPushDialog

    fake = FakeErp()
    with _session(fake) as s:
        plan = order_push.make_plan(s, DRAFT, prof=PROF)
        dlg = ErpPushDialog(plan, session=s, conn_factory=None)
        try:
            assert plan.customer is None and "天津盛某建筑工程有限公司" not in _customer_names(dlg)
            assert dlg._customer.isEditable() and dlg._customer.completer() is not None
            dlg._customer.completer().activated[str].emit("天津盛某建筑工程有限公司")
            assert plan.customer["CTNo"] == "01909"
            assert dlg._customer.currentText() == "天津盛某建筑工程有限公司"
            dlg._customer.lineEdit().setText("天津")
            dlg._sync_customer_text()
            assert dlg._customer.lineEdit().text() == "天津盛某建筑工程有限公司"
        finally:
            dlg.deleteLater()
