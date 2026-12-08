"""录进 ERP 2026-12-07 第 1、3、4 条：读全 ERP 客户信息（联系人、电话自动带，补进本机客户资料）、项目地区照 ERP 的地区表、
客户图号与合同号写进 ERP。假 ERP（`tests/erp_fake.py`），零联网。"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll.erp_api import customer_sync, order_push, regions  # noqa: E402
from bll.erp_api.session import ErpSession  # noqa: E402
from bll.store import db  # noqa: E402
from tests.erp_fake import FakeErp, URL  # noqa: E402

LAM_HOLLOW = "8mm超白钢化+1.52PVB(透明)+8mm超白钢化)+16A(结)+12mm超白钢化"
PROF = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&",
                "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01",
                                   "PackType": "不需包装", "MinMJ": 0.5, "Needinv": 1},
                "pack_types": {"裸片": "不需包装"},
                "delivery_fh": {"自提": "自提", "送货": "送货"}, "approve_until": "F"}}


def _draft(**more) -> dict:
    base = {"customer": "嘉林建设集团有限公司", "customer_no": "", "project_name": "", "salesman": "翟某",
            "order_date": "2026-11-18", "delivery_date": "2026-11-25", "delivery_mode": "",
            "requirements": ["精磨四边。", "裸片，自提。"],
            "items": [{"glass_no": "A-1", "product_config": LAM_HOLLOW, "width_mm": "1000", "height_mm": "2000",
                       "qty": "1", "unit_price": "300"}]}
    base.update(more)
    return base


def _session(fake: FakeErp) -> ErpSession:
    return ErpSession(URL, "2026017", "pw", transport=fake.transport())


def _fake() -> FakeErp:
    fake = FakeErp(composites=True)
    jialin = next(c for c in fake.customers if c["CTNo"] == "01169")
    jialin.update({"Linkman": "张经理", "FTel": "0535-1234567", "Fax": "13900000000", "TaxRegNo": "9137XXXX",
                   "Bank": "某银行烟台支行", "BankAccNo": "6222000011112222", "Addr": "烟台市某路 1 号"})
    return fake


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _fresh_regions():
    regions._MEM.clear()
    yield
    regions._MEM.clear()


# ---------------------------------------------------------------- 第 1 条：联系人、电话照 ERP 档案带

def test_contacts_come_from_the_erp_record_when_the_contract_has_none():
    fake = _fake()
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(), prof=PROF)
    assert (plan.link_man, plan.link_tel) == ("张经理", "0535-1234567-13900000000")      # ERP 订单窗口：FTel-Fax
    assert order_push.contact_options(plan)[0] == ("张经理", "0535-1234567-13900000000")


def test_the_contract_and_the_inbox_still_win_and_a_project_contact_comes_first():
    fake = _fake()
    fake.projects["01169"][0].update({"LinkMan": "项目王工", "LinkTel": "13811112222"})
    with _session(fake) as s:
        own = order_push.make_plan(s, _draft(customer_rep="合同李某", customer_tel="186"), prof=PROF)
        assert (own.link_man, own.link_tel) == ("合同李某", "186")
        plan = order_push.make_plan(s, _draft(project_name="尊御府"), prof=PROF)
    assert plan.project["ProjectName"] == "尊御府"
    assert (plan.link_man, plan.link_tel) == ("项目王工", "13811112222")
    assert [n for n, _t in order_push.contact_options(plan)] == ["项目王工", "张经理"]
    order_push.choose_contact(plan, "张经理", "0535-1234567")
    assert (plan.link_man, plan.link_tel) == ("张经理", "0535-1234567")
    assert plan.draft["header_manual"]["link_tel"] == "0535-1234567"


def test_placeholder_phones_are_not_taken():
    assert order_push._phone("0", "-", "13900000000") == "13900000000"
    assert order_push._phone("无", "1") == ""


# ---------------------------------------------------------------- 第 1 条：补进本机客户资料

def test_a_record_maps_to_the_customer_columns_like_the_plugin_and_the_workbook_import():
    got = customer_sync.map_record({"CTNo": "01169", "CTName": " 嘉林建设集团有限公司 ", "CTFName": "嘉林", "Linkman": "张经理",
                                    "FTel": "1", "Fax": "139", "FSort": "华东地区", "IsHT": "F", "Addr": "",
                                    "DetailedAddr": "烟台某路"})
    assert got["name"] == "嘉林建设集团有限公司" and got["customer_no"] == "01169"
    assert got["fields"]["phone"] == "" and got["fields"]["mobile"] == "139" and got["fields"]["address"] == "烟台某路"
    assert got["fields"]["region"] == "华东地区" and got["profile"]["是否合同客户"] == "否"
    assert customer_sync.map_record({"CTNo": "1"}) is None


def test_sync_creates_fills_blanks_and_never_overwrites(conn):
    conn.execute("INSERT INTO customers(name, contact, phone, profile_json, updated_at) VALUES(?, ?, ?, ?, ?)",
                 ("嘉林建设集团有限公司", "人改过的联系人", "", json.dumps({"brain_id": 7}), "2026-01-01 00:00:00"))
    conn.execute("INSERT INTO customers(name, customer_no, updated_at) VALUES(?, ?, ?)", ("样品", "99999", "2026-01-01 00:00:00"))
    conn.commit()
    got = customer_sync.sync(conn, [
        {"CTNo": "01169", "CTName": "嘉林建设集团有限公司", "CTFName": "嘉林", "Linkman": "张经理", "FTel": "0535-1"},
        {"CTNo": "00031", "CTName": "样品"},                                     # 同名档案记着别的 ERP 编号：不动
        {"CTNo": "00300", "CTName": "沧州耀达玻璃制品有限公司", "Linkman": "邱某"},
    ])
    assert (got["created"], got["linked"], got["other_no"], got["total"]) == (1, 1, 1, 3)
    row = dict(conn.execute("SELECT * FROM customers WHERE name = ?", ("嘉林建设集团有限公司",)).fetchone())
    assert row["contact"] == "人改过的联系人" and row["phone"] == "0535-1" and row["customer_no"] == "01169"
    assert "嘉林" in json.loads(row["aliases_json"]) or row["short_name"] == "嘉林"
    profile = json.loads(row["profile_json"])
    assert profile["brain_id"] == 7 and profile["联系人"] == "张经理"          # 双端同步记的照留
    sample = dict(conn.execute("SELECT * FROM customers WHERE name = ?", ("样品",)).fetchone())
    assert sample["customer_no"] == "99999"
    new = dict(conn.execute("SELECT * FROM customers WHERE name = ?", ("沧州耀达玻璃制品有限公司",)).fetchone())
    assert new["source"] == "lkd_xlsx" and new["contact"] == "邱某" and new["customer_no"] == "00300"
    assert "共 3 家" in got["said"] and "没动" in got["said"]


def test_only_profile_changes_do_not_touch_updated_at(conn):
    customer_sync.sync(conn, [{"CTNo": "01169", "CTName": "嘉林建设集团有限公司", "Linkman": "张经理"}])
    conn.execute("UPDATE customers SET updated_at = ? WHERE name = ?", ("2026-01-01 00:00:00", "嘉林建设集团有限公司"))
    conn.commit()
    customer_sync.sync(conn, [{"CTNo": "01169", "CTName": "嘉林建设集团有限公司", "Linkman": "张经理", "FMemo": "新备注"}])
    row = dict(conn.execute("SELECT * FROM customers WHERE name = ?", ("嘉林建设集团有限公司",)).fetchone())
    assert row["note"] == "新备注" and row["updated_at"] != "2026-01-01 00:00:00"
    conn.execute("UPDATE customers SET updated_at = ? WHERE name = ?", ("2026-01-01 00:00:00", "嘉林建设集团有限公司"))
    conn.commit()
    customer_sync.sync(conn, [{"CTNo": "01169", "CTName": "嘉林建设集团有限公司", "EMail": "", "Website": "x.com"}])
    row = dict(conn.execute("SELECT * FROM customers WHERE name = ?", ("嘉林建设集团有限公司",)).fetchone())
    assert row["updated_at"] == "2026-01-01 00:00:00" and json.loads(row["profile_json"])["网站"] == "x.com"


def test_the_chosen_erp_customer_is_kept_in_the_local_customer_book(conn):
    fake = _fake()
    with _session(fake) as s:
        order_push.make_plan(s, _draft(), conn=conn, prof=PROF)
    row = dict(conn.execute("SELECT * FROM customers WHERE customer_no = ?", ("01169",)).fetchone())
    assert row["contact"] == "张经理" and row["bank_account"] == "6222000011112222" and row["tax_no"] == "9137XXXX"


# ---------------------------------------------------------------- 第 3 条：项目地区

def test_project_area_defaults_to_the_customer_province_and_city_and_goes_into_the_header():
    fake = _fake()
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(), prof=PROF)
        assert plan.project_area == "山东省烟台市"
        order_push.set_header(plan, "project_area", "河北省沧州市青县")
        result = order_push.execute(s, plan)
    assert fake.headers_posted[-1]["ProjectArea"] == "河北省沧州市青县" and result["djno"]


def test_the_region_tree_reads_one_level_at_a_time():
    fake = FakeErp()
    with _session(fake) as s:
        assert "河北省" in regions.provinces(s)
        assert regions.children(s, "河北省") == ["沧州市", "石家庄市"]
        assert regions.split("河北省沧州市青县", s) == ("河北省", "沧州市", "青县")
        assert regions.split("河北省某县", s) == ("河北省", "", "")
        assert regions.split("", s) == ("", "", "")
        before = len(fake.paths())
        regions.children(s, "河北省")
        assert len(fake.paths()) == before                     # 同一个进程只读一次
    assert regions.compose("河北省", "沧州市", "青县") == "河北省沧州市青县"


# ---------------------------------------------------------------- 第 4 条：图号、合同号

def test_customer_drawing_numbers_go_into_the_line_work_content_and_are_read_back():
    fake = _fake()
    draft = _draft(items=[{"glass_no": "A-1", "product_config": LAM_HOLLOW, "width_mm": "1000", "height_mm": "2000",
                           "qty": "1", "unit_price": "300", "drawing_no": "BLJG-101"},
                          {"glass_no": "A-2/异形/图4", "product_config": LAM_HOLLOW, "width_mm": "800", "height_mm": "900",
                           "qty": "2", "unit_price": "300"}])
    with _session(fake) as s:
        plan = order_push.make_plan(s, draft, prof=PROF)
        assert [order_push.line_drawing(ln) for ln in plan.lines] == ["BLJG-101", "4"]
        result = order_push.execute(s, plan)
    lines = fake.lines[result["djno"]]
    assert [ln.get("WorkCnt") for ln in lines] == ["图号：BLJG-101", "图号：4"]
    assert order_push.verify(plan, lines) == []
    lines[0]["WorkCnt"] = ""
    assert "第 1 行图号「BLJG-101」没写进 ERP 的加工要求" in order_push.verify(plan, lines)


def test_the_customer_contract_number_goes_into_the_order_number_box():
    fake = _fake()
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(customer_contract_no="TJKBJN-2026-A1066", customer_order_no="QB-1"), prof=PROF)
        assert plan.cno == "TJKBJN-2026-A1066"
        order_push.execute(s, plan)
    assert fake.headers_posted[-1]["CNo"] == "TJKBJN-2026-A1066"


# ---------------------------------------------------------------- 窗

def test_the_window_lists_erp_contacts_and_picks_a_region(monkeypatch):
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from ui.widgets.erp_push_dialog import ErpPushDialog

    fake = _fake()
    fake.projects["01169"][1].update({"LinkMan": "富饶刘工", "LinkTel": "13700001111"})
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(), prof=PROF)
        dlg = ErpPushDialog(plan, session=s, conn_factory=None)
        try:
            box = dlg._link_man
            assert box.lineEdit().text() == "张经理" and box.count() == 2
            assert box.itemText(1) == "富饶刘工　13700001111"
            dlg._on_contact(1)
            assert (plan.link_man, plan.link_tel) == ("富饶刘工", "13700001111")
            assert dlg._link_tel.text() == "13700001111" and box.lineEdit().text() == "富饶刘工"
            assert dlg._area.text() == "山东省烟台市"

            def accept(region):
                region._boxes[0].setCurrentIndex(region._boxes[0].findData("河北省"))
                region._picked(0)
                region._boxes[1].setCurrentIndex(region._boxes[1].findData("沧州市"))
                region._picked(1)
                region._boxes[2].setCurrentIndex(region._boxes[2].findData("青县"))
                return True

            monkeypatch.setattr(dlg, "exec_region", accept)
            assert dlg.pick_area()
            assert plan.project_area == "河北省沧州市青县" and dlg._area.text() == "河北省沧州市青县"
            dlg._cno.setText("HT-9")
            dlg._cno.editingFinished.emit()
            assert plan.cno == "HT-9"
        finally:
            dlg.deleteLater()


def test_the_settings_page_syncs_every_erp_customer_into_the_local_book(monkeypatch):
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    import bll.erp_web
    from activity.settings_activity import SettingsActivity
    from bll.erp_api import session as erp_session

    fake = _fake()
    monkeypatch.setattr(bll.erp_web, "configured_url", lambda *a, **k: URL)
    real = erp_session.ErpSession
    monkeypatch.setattr(erp_session, "ErpSession",
                        lambda url, user, pw, **k: real(url, user, pw, transport=fake.transport()))
    page = SettingsActivity()
    try:
        page._erp_user.setText("2026017")                                   # noqa: SLF001
        page._erp_pass.setText("pw")                                        # noqa: SLF001
        page._do_erp_save()                                                 # noqa: SLF001
        said = page._do_erp_customer_sync()                                 # noqa: SLF001
        assert said.startswith("ERP 客户资料：共 4 家，新建档 4 家"), said
        conn = db.connect()
        try:
            row = dict(conn.execute("SELECT * FROM customers WHERE customer_no = ?", ("01169",)).fetchone())
        finally:
            conn.close()
        assert row["contact"] == "张经理" and row["phone"] == "0535-1234567"
        assert page._do_erp_customer_sync().startswith("ERP 客户资料：共 4 家，新建档 0 家")   # noqa: SLF001 - 再点不重复建
    finally:
        page._do_erp_forget()                                               # noqa: SLF001
        page.close()
        page.deleteLater()
