"""ERP 直连录入第 5 期（2026-11-18）：合同上的附加计费录进 ERP——按个收的打孔、开夹走明细加工费，别的走手填附加费。

全在假 ERP（`tests/erp_fake.py`）上跑，零联网。两条路在真 ERP 测试单 JX261118008 上各录过、删掉（`bll/erp_api/fees.py` 文件头）。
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
from bll.erp_api import fees, order_push  # noqa: E402
from bll.erp_api.session import ErpError, ErpSession  # noqa: E402
from bll.erp_api.settings import order_settings  # noqa: E402
from bll.store import db, order_ops  # noqa: E402
from tests.erp_fake import FakeErp, URL  # noqa: E402

PROF = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&",
                "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01",
                                   "MinMJ": 0.5},
                "approve_until": "F",
                "line_fees": {"打孔": {"code": "M01", "mark": "孔"}, "开夹": {"code": "M12", "mark": "夹"}},
                "fee_names": {"副框": "粘附框"}}}
EXTRAS = [{"name": "成品打孔", "qty": "36", "unit": "个", "unit_price": "5", "amount": "180"},
          {"name": "成品开夹", "qty": "8", "unit": "个", "unit_price": "10", "amount": "80"},
          {"name": "粘附框", "qty": "153.238", "unit": "米", "unit_price": "45", "amount": "6895.71"},
          {"name": "木箱", "qty": "1", "unit": "个", "unit_price": "300", "amount": "300"}]
DRAFT = {
    "customer": "沧州耀达玻璃制品有限公司", "project_name": "", "salesman": "邱某", "order_date": "2026-11-18",
    "delivery_date": "2026-11-25", "requirements": ["磨边：精磨四边；"],
    "items": [{"glass_no": "py-7A/3孔2夹/图4", "product_config": "6mm白玻", "width_mm": "1000", "height_mm": "2000",
               "qty": "4", "area_m2": "8", "unit_price": "120", "amount": "960"},
              {"glass_no": "py-8/6孔/图5", "product_config": "6mm白玻", "width_mm": "800", "height_mm": "900",
               "qty": "4", "area_m2": "2.88", "unit_price": "120", "amount": "345.6"}],
    "contract_extras": EXTRAS,
}
OPTIONS = {"line": [("M01", "打孔"), ("M12", "开夹")], "manual": ["运费", "粘附框", "木箱费用", "切边费"]}


def _session(fake: FakeErp) -> ErpSession:
    return ErpSession(URL, "2026017", "pw", transport=fake.transport())


def _lines():
    return [{"glass_no": "py-7A/3孔2夹/图4", "qty": 4}, {"glass_no": "py-8/6孔/图5", "qty": 4}]


def test_counts_written_in_the_numbers_go_to_line_fees_and_the_rest_to_named_fees():
    got = fees.plan_fees(EXTRAS + [{"name": "神秘费", "qty": "2", "unit_price": "3"}], _lines(),
                         order_settings(PROF), OPTIONS)
    by = {f.name: f for f in got}
    assert by["成品打孔"].target == "line:M01" and by["成品打孔"].counts == {0: 3.0, 1: 6.0}   # 3×4 + 6×4 = 36
    assert by["成品开夹"].target == "line:M12" and by["成品开夹"].counts == {0: 2.0}           # 2×4 = 8
    assert by["粘附框"].target == "fee:粘附框" and by["木箱"].target == "fee:木箱费用"
    assert by["神秘费"].target == "" and ("-", "不录进 ERP") in by["神秘费"].options
    assert fees.problems(got) == ["附加计费「神秘费」还没挑录成 ERP 的哪一项"]
    assert ("line:M01", "打孔（明细）") in by["成品打孔"].options and ("fee:运费", "运费") in by["成品打孔"].options


def test_line_counts_that_do_not_add_up_are_not_spread_by_the_program():
    extra = [{"name": "成品打孔", "qty": "40", "unit": "个", "unit_price": "5"}]
    got = fees.plan_fees(extra, _lines(), order_settings(PROF), OPTIONS)[0]
    assert got.target == "" and got.counts == {} and "36" in got.why_not_line and "40" in got.why_not_line
    none = fees.plan_fees(extra, [{"glass_no": "A-1", "qty": 2}], order_settings(PROF), OPTIONS)[0]
    assert none.target == "" and "孔" in none.why_not_line
    assert fees.plan_fees([{"name": "副框", "qty": "3", "unit_price": "45"}], _lines(), order_settings(PROF),
                          OPTIONS)[0].target == "fee:粘附框"                         # 本厂资料 fee_names 先认


def test_fees_are_entered_verified_and_the_skipped_ones_are_said(tmp_path):
    fake = FakeErp()
    conn = db.connect(tmp_path / "erpf.db")
    try:
        oid, _ = order_ops.create_order(conn, customer=DRAFT["customer"])
        erp_entry.save(conn, oid, dict(DRAFT, status="pending"))
        with _session(fake) as s:
            plan = order_push.make_plan(s, DRAFT, prof=PROF)
            assert plan.problems() == []
            order_push.choose_fee(plan, 3, fees.SKIP)                           # 木箱：人挑了「不录进 ERP」
            result, said = order_push.push_for_order(conn, oid, s, plan)
        rows = fake.fees[result["djno"]]
        line_rows = {r["FeeNo"]: r for r in rows if r["IsFT"] == 1}
        assert line_rows["M01"]["Num"] == 36 and line_rows["M01"]["Price"] == 5
        assert line_rows["M12"]["Num"] == 8 and line_rows["M12"]["Price"] == 10
        manual = [r for r in rows if r["IsFT"] == 0]
        assert [(r["FeeName"], r["Num"], r["Price"]) for r in manual] == [("粘附框", 153.238, 45.0)]
        lines = fake.lines[result["djno"]]
        assert [ln["M01"] for ln in lines] == [12.0, 24.0] and [ln["M12"] for ln in lines] == [8.0, 0.0]
        assert "附加计费没录进 ERP：木箱。" in said
    finally:
        conn.close()


def test_a_resumed_push_does_not_enter_the_fees_twice(tmp_path):
    fake = FakeErp()
    conn = db.connect(tmp_path / "erpf.db")
    try:
        oid, _ = order_ops.create_order(conn, customer=DRAFT["customer"])
        erp_entry.save(conn, oid, dict(DRAFT, status="pending"))
        fake.wrong_length_on_line = 1                                            # 回读对不上：录到一半停下
        with _session(fake) as s:
            with pytest.raises(ErpError):
                order_push.push_for_order(conn, oid, s, order_push.make_plan(s, DRAFT, prof=PROF))
        fake.wrong_length_on_line = None
        with _session(fake) as s:
            result, _said = order_push.push_for_order(conn, oid, s, order_push.make_plan(s, DRAFT, prof=PROF))
        manual = [r for r in fake.fees[result["djno"]] if r["IsFT"] == 0]
        assert sorted(r["FeeName"] for r in manual) == ["木箱费用", "粘附框"]
    finally:
        conn.close()


def test_a_fee_name_the_erp_refuses_stops_the_push():
    fake = FakeErp()
    with _session(fake) as s:
        plan = order_push.make_plan(s, dict(DRAFT, contract_extras=[EXTRAS[3]]), prof=PROF)
        plan.fees[0].options.append(("fee:不存在的费", "不存在的费"))
        order_push.choose_fee(plan, 0, "fee:不存在的费")
        with pytest.raises(ErpError):
            order_push.execute(s, plan)


def test_line_fees_settings_are_read_and_checked_when_handed_down():
    from bll.auth.company_provision import validate_company_yaml

    got = order_settings({"erp": {"line_fees": {"打孔": {"code": "M01", "mark": "孔"}, "坏的": "M02"}}})
    assert got["line_fees"] == {"打孔": {"code": "M01", "mark": "孔", "wip": "", "after": ""}}
    ok, why = validate_company_yaml('name: "某厂"\nerp:\n  line_fees:\n    打孔: {code: "M01", mark: "孔"}\n')
    assert ok is not None and why == ""
    bad, why = validate_company_yaml('name: "某厂"\nerp:\n  line_fees:\n    打孔: "M01"\n')
    assert bad is None and "line_fees" in why


ROUTE_PROF = {"erp": dict(PROF["erp"], approve_until="2",
                          line_fees={"打孔": {"code": "M01", "mark": "孔", "wip": "打孔", "after": "磨边"},
                                     "开夹": {"code": "M12", "mark": "夹"}})}


def test_lines_with_holes_get_drilling_into_their_process_before_process_confirmation(tmp_path):
    fake = FakeErp()
    conn = db.connect(tmp_path / "erpf.db")
    try:
        oid, _ = order_ops.create_order(conn, customer=DRAFT["customer"])
        erp_entry.save(conn, oid, dict(DRAFT, status="pending"))
        with _session(fake) as s:
            result, said = order_push.push_for_order(conn, oid, s, order_push.make_plan(s, DRAFT, prof=ROUTE_PROF))
        assert result["approval"]["placed"] == "2" and "已审到第 2 级" in said
        djno = result["djno"]
        ids = [ln["ID"] for ln in fake.lines[djno]]
        assert result["routes"] == {str(ids[0]): [["打孔", "磨边"]], str(ids[1]): [["打孔", "磨边"]]}
        for line_id in ids:
            for tag in ("A", "B"):
                assert fake.wips[(djno, line_id, tag)] == "切割,磨边,打孔,钢化,中空,包装"
        paths = fake.paths()
        assert paths.index("/SellOrder/SizeQR") < paths.index("/SellOrder/SopWipsEdit") < paths.index("/SellOrder/SopWipPass")
        assert erp_entry.load(conn, oid)["erp_state"]["routes"] == result["routes"]
    finally:
        conn.close()


def test_a_process_order_the_erp_refuses_stops_before_process_confirmation(tmp_path):
    fake = FakeErp()
    fake.bad_wip_sort = "打孔"
    conn = db.connect(tmp_path / "erpf.db")
    try:
        oid, _ = order_ops.create_order(conn, customer=DRAFT["customer"])
        erp_entry.save(conn, oid, dict(DRAFT, status="pending"))
        with _session(fake) as s:
            result, said = order_push.push_for_order(conn, oid, s, order_push.make_plan(s, DRAFT, prof=ROUTE_PROF))
        assert not result["approval"]["done"] and "顺序不对" in said and "没有工艺确认" in said
        assert fake.orders[result["djno"]].get("GyQR") != "T" and erp_entry.load(conn, oid)["status"] == "done"
        fake.base_wip = "切割,钢化,中空,包装"                       # 产品的工序里没有「磨边」：排不进去，不替人排
        fake.bad_wip_sort = ""
        fake.wips.clear()
        with _session(fake) as s:
            got = order_push.approve_only(s, result["djno"], order_settings(ROUTE_PROF), routes=result["routes"])
        assert not got["done"] and "没有「磨边」" in got["said"] and not fake.wip_edits
    finally:
        conn.close()


def test_the_window_lists_the_fees_and_lets_the_person_pick():
    from PySide6.QtWidgets import QApplication, QComboBox

    QApplication.instance() or QApplication([])
    from ui.widgets.erp_push_dialog import ErpPushDialog

    fake = FakeErp()
    with _session(fake) as s:
        plan = order_push.make_plan(s, DRAFT, prof=PROF)
        dlg = ErpPushDialog(plan, session=s, conn_factory=None)
        try:
            assert dlg._fees.isVisibleTo(dlg) and dlg._fees.rowCount() == 4
            box = dlg._fees.cellWidget(0, 4).findChild(QComboBox) or dlg._fees.cellWidget(0, 4)
            assert box.currentText() == "打孔（明细）"
            box.setCurrentIndex(box.findData(fees.SKIP))
            dlg._on_fee(0, box.currentData())
            assert plan.fees[0].target == fees.SKIP
        finally:
            dlg.deleteLater()
        none = order_push.make_plan(s, dict(DRAFT, contract_extras=[]), prof=PROF)
        dlg = ErpPushDialog(none, session=s, conn_factory=None)
        try:
            assert not dlg._fees.isVisibleTo(dlg)
        finally:
            dlg.deleteLater()
