"""录进 ERP 2026-12-07 第 2 条：一份合同分几单录。用户拍板「一个文件夹记几个 JX 号，第一个当订单号，其余挂在这个文件夹上，
按任何一个号都搜得到」。假 ERP（`tests/erp_fake.py`），零联网。"""

from __future__ import annotations

import copy
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from tests import erp_drafts  # noqa: E402
from bll import erp_entry  # noqa: E402
from bll.erp_api import order_push  # noqa: E402
from bll.erp_api.session import ErpError, ErpSession  # noqa: E402
from bll.store import db, order_ops  # noqa: E402
from bll.widgets import card_text, folder_text  # noqa: E402
from tests.erp_fake import FakeErp, URL  # noqa: E402

PROF = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&",
                "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01",
                                   "PackType": "不需包装", "MinMJ": 0.5},
                "delivery_fh": {"乙方送货": "送货", "甲方自提": "自提"}}}

ITEMS = [
    {"glass_no": "南主-7", "product_config": "12mm超白双银LOW-E钢化+12Ar(结)+12mm超白钢化",
     "width_mm": "2120", "height_mm": "2570", "qty": "1", "unit_price": "470", "sheet": "加工单1"},
    {"glass_no": "南主-8", "product_config": "６ｍｍ白玻", "width_mm": "300", "height_mm": "400", "qty": 2,
     "unit_price": "15", "sheet": "加工单2"},
    {"glass_no": "南主-9", "product_config": "６ｍｍ白玻", "width_mm": "500", "height_mm": "600", "qty": 1,
     "unit_price": "15", "sheet": "加工单2"},
]
DRAFT = {
    "customer": "嘉林建设集团有限公司", "customer_no": "", "project_name": "尊御府", "salesman": "翟某",
    "order_date": "2026-11-18", "delivery_date": "2026-11-25", "delivery_mode": "乙方送货",
    "requirements": ["磨边：精磨四边；"], "items": ITEMS,
}


def _session(fake: FakeErp) -> ErpSession:
    return ErpSession(URL, "2026017", "pw", transport=fake.transport())


def _draft(**more) -> dict:
    """每条用例一份新的（`make_plan` 照存着的那几行改「第几单」，不许改到别的用例）。"""
    return copy.deepcopy(dict(DRAFT, **more))


def _plan(fake: FakeErp, draft: dict | None = None):
    with _session(fake) as s:
        return order_push.make_plan(s, draft or _draft(), prof=PROF)


# ---------------------------------------------------------------- 纯函数

def test_split_by_sheet_by_product_and_back_into_one():
    plan = _plan(FakeErp())
    assert order_push.parts(plan) == [1]
    assert order_push.split_lines(plan, "sheet") == "分成 2 单。"
    assert [ln["part"] for ln in plan.lines] == [1, 2, 2]
    assert [r["part"] for r in plan.draft["items"]] == [1, 2, 2]         # 记回待录入单，没录完再开窗接着用
    assert order_push.split_lines(plan, "product") == "分成 2 单。"       # 白玻那两行是同一个产品
    assert [ln["part"] for ln in plan.lines] == [1, 2, 2]
    assert order_push.split_lines(plan, "one") == "合成一单。"
    assert order_push.parts(plan) == [1]


def test_a_part_cell_takes_only_whole_numbers_up_to_the_line_count():
    plan = _plan(FakeErp())
    assert order_push.set_part(plan, 2, "3") == ""
    assert order_push.parts(plan) == [1, 3]
    assert "整数" in order_push.set_part(plan, 0, "4") and "整数" in order_push.set_part(plan, 0, "一")
    assert plan.lines[0]["part"] == 1


def test_a_hand_fee_in_a_part_without_lines_blocks_the_push():
    draft = _draft(contract_extras=[{"name": "木箱", "qty": "1", "unit": "个", "unit_price": "300",
                                     "amount": "300"}])
    plan = _plan(FakeErp(), draft)
    fee = plan.fees[0]
    order_push.choose_fee(plan, 0, next(t for t, _l in fee.options if t.startswith("fee:")))
    assert order_push.set_fee_part(plan, 0, "2") == ""
    assert any("那一单没有明细" in p for p in plan.problems())
    order_push.set_part(plan, 1, "2")
    assert not any("那一单没有明细" in p for p in plan.problems())
    assert plan.draft["contract_extras"][0]["part"] == 2


def test_a_sub_plan_reindexes_lines_fees_and_contract_links():
    plan = _plan(FakeErp())
    order_push.split_lines(plan, "sheet")
    sub = order_push.sub_plan(plan, 2)
    assert [ln["glass_no"] for ln in sub.lines] == ["南主-8", "南主-9"]
    assert [r["glass_no"] for r in sub.draft["items"]] == ["南主-8", "南主-9"]
    assert plan.lines[0]["glass_no"] == "南主-7" and len(plan.lines) == 3       # 原来那一份不动


def test_old_single_state_counts_as_the_first_part_and_one_part_keeps_the_old_shape():
    shared, per = order_push._split_state({"djno": "JX261118001", "djid": 7, "step": "lines",  # noqa: SLF001
                                           "contract": "S261118001", "contract_new": True})
    assert shared == {"contract": "S261118001", "contract_new": True}
    assert per == {"1": {"djno": "JX261118001", "djid": 7, "step": "lines"}}
    assert order_push.resume_numbers({"djno": "JX1", "parts": {"2": {"djno": "JX2"}, "1": {"djno": "JX1"}}}) \
        == ["JX1", "JX2"]
    assert order_push.half_entered({"parts": {"1": {"djno": "JX1", "step": "verified"},
                                              "2": {"djno": "JX2", "step": "header"}}}) == ["JX1"]
    fake = FakeErp()
    states = []
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(), prof=PROF)
        order_push.execute_split(s, plan, on_state=states.append)
    assert "parts" not in states[-1] and states[-1]["djno"] and states[-1]["step"] == "verified"


def test_parts_are_carried_only_while_every_line_is_the_same():
    saved = _draft(requirements_source=["磨边：精磨四边；"],
                   items=[dict(r, part=p) for r, p in zip(ITEMS, (1, 2, 2))])
    got = order_push.carry_requirements(_draft(), saved)
    assert [r.get("part") for r in got["items"]] == [1, 2, 2]
    changed = _draft(items=[dict(ITEMS[0], qty="5"), *copy.deepcopy(ITEMS[1:])])
    assert all("part" not in r for r in order_push.carry_requirements(changed, saved)["items"])


# ---------------------------------------------------------------- 录进 ERP

def _push(conn, oid, fake: FakeErp, parts=(1, 2, 2)):
    erp_entry.save(conn, oid, erp_drafts.draft_from_form(_draft(), layout_key="contract"))
    with _session(fake) as s:
        plan = order_push.make_plan(s, erp_entry.load(conn, oid), prof=PROF)
        for i, p in enumerate(parts):
            order_push.set_part(plan, i, str(p))
        erp_entry.save(conn, oid, plan.draft)
        return order_push.push_for_order(conn, oid, s, plan)


def test_two_parts_become_two_erp_orders_and_both_numbers_find_the_folder():
    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer="嘉林建设集团有限公司", project_name="尊御府")
    fake = FakeErp()
    result, said = _push(conn, oid, fake)
    first, second = [p["djno"] for p in result["parts"]]
    assert first != second and len(fake.headers_posted) == 2
    assert [r["Item"] for r in fake.lines[first]] == ["南主-7"]
    assert [r["Item"] for r in fake.lines[second]] == ["南主-8", "南主-9"]
    assert order_ops.order_no_of(conn, oid) == first
    assert order_ops.extra_order_nos(conn, oid) == [second]
    assert int(order_ops.find_order(conn, second)["id"]) == oid
    assert said.startswith(f"已录进 ERP，分成 2 单：{first}（1 行）、{second}（2 行）")
    assert f"{second} 也记在这一单上" in said
    entry = erp_entry.load(conn, oid)
    assert [p["djno"] for p in entry["erp"]["parts"]] == [first, second]
    assert entry["erp"]["lines"] == 3 and entry["erp_state"]["parts"]["2"]["djno"] == second

    from bll.store.order_filter import resolve_filters

    assert resolve_filters(conn, order_no=second).order_ids == (oid,)
    from bll.search import quick

    assert any(h.params.get("order_no") == first for h in quick._orders(conn, second, 5))  # noqa: SLF001
    from bll.store.customer_overview import LedgerFilter, _orders

    row = next(r for r in _orders(conn, LedgerFilter()) if int(r["id"]) == oid)  # noqa: SLF001
    assert card_text.order_values(row)[0] == f"{first}、{second}"
    assert folder_text.folder_meta(row).split(" · ")[1] == f"{first}、{second}"


def test_a_stop_after_the_first_part_resumes_without_a_third_order():
    fake = FakeErp()
    states, flags = [], {"stop": False}

    def say(text):
        if text.startswith("正在录第 2 单"):
            flags["stop"] = True

    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(), prof=PROF)
        order_push.split_lines(plan, "sheet")
        with pytest.raises(ErpError) as err:
            order_push.execute_split(s, plan, on_state=states.append, progress=say, should_stop=lambda: flags["stop"])
        assert err.value.code == "stopped"
        assert set(states[-1]["parts"]) == {"1"} and states[-1]["djno"] == states[-1]["parts"]["1"]["djno"]
        flags["stop"] = False
        again = order_push.execute_split(s, plan, state=states[-1], on_state=states.append)
    assert again[0]["djno"] == states[0]["djno"]                       # 第一单接着用原来那个号
    assert fake.paths().count("/CodeFormat/MaxCode") == 2 and len(fake.headers_posted) == 2


def test_merging_back_says_which_earlier_numbers_were_left_in_erp():
    fake = FakeErp()
    states = []
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(), prof=PROF)
        order_push.split_lines(plan, "sheet")
        two = order_push.execute_split(s, plan, on_state=states.append)
        order_push.split_lines(plan, "one")
        one = order_push.execute_split(s, plan, state=states[-1])
    assert len(one) == 1 and one[0]["djno"] == two[0]["djno"]
    assert one[0]["parts_left"] == [two[1]["djno"]]


def test_approval_runs_part_by_part_and_pending_parts_are_remembered():
    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer="嘉林建设集团有限公司", project_name="尊御府")
    erp_entry.save(conn, oid, erp_drafts.draft_from_form(_draft(), layout_key="contract"))
    erp_entry.mark_done(conn, oid, "JX261118001", {"djno": "JX261118001", "parts": [
        {"part": 1, "djno": "JX261118001", "routes": {}}, {"part": 2, "djno": "JX261118002", "routes": {}}]})
    assert erp_entry.approval_pending(erp_entry.load(conn, oid)) == {}          # 还没审过：不算没审完
    erp_entry.note_approval(conn, oid, {"done": True, "placed": "T"}, djno="JX261118001")
    pending = erp_entry.approval_pending(erp_entry.load(conn, oid))
    assert pending["pending"] == ["JX261118002"] and pending["djno"] == "JX261118002"
    erp_entry.note_approval(conn, oid, {"done": True, "placed": "T"}, djno="JX261118002")
    entry = erp_entry.load(conn, oid)
    assert erp_entry.approval_pending(entry) == {} and entry["erp"]["approved"] is True
    erp_entry.note_tasks(conn, oid, [{"djno": "JX261118001.1"}])
    erp_entry.note_tasks(conn, oid, [{"djno": "JX261118002.1"}, {"djno": "JX261118001.1", "item": "新"}])
    tasks = erp_entry.load(conn, oid)["erp"]["tasks"]
    assert [t["djno"] for t in tasks] == ["JX261118001.1", "JX261118002.1"] and tasks[0]["item"] == "新"


def test_a_second_number_held_by_another_folder_is_said_not_taken():
    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer="嘉林建设集团有限公司", project_name="尊御府")
    other, _ = order_ops.create_order(conn, customer="别家", project_name="别的项目")
    order_ops.add_order_no(conn, other, "JX261118009")
    assert order_ops.order_no_of(conn, other) == "JX261118009"           # 没号的那一单：多记的号就是订单号
    assert order_ops.add_order_no(conn, oid, "JX261118009") == ""
    order_ops.set_order_no(conn, oid, "JX261118010")
    assert order_ops.add_order_no(conn, oid, "JX261118011") == "JX261118011"
    assert order_ops.extra_order_nos(conn, oid) == ["JX261118011"]


# ---------------------------------------------------------------- 录单窗

def test_the_window_has_a_part_column_and_split_buttons():
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from bll.widgets import erp_text as et
    from ui.widgets.erp_push_dialog import ErpPushDialog

    fake = FakeErp()
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(), prof=PROF)
        dlg = ErpPushDialog(plan, session=s, conn_factory=None)
        try:
            assert dlg._lines.horizontalHeaderItem(et.LINE_PART_COL).text() == "第几单"  # noqa: SLF001
            assert dlg._lines.item(1, et.LINE_PART_COL).text() == "1"  # noqa: SLF001
            assert dlg._split_btns["one"].isHidden() and not dlg._split_btns["sheet"].isHidden()  # noqa: SLF001
            assert dlg.split("sheet") == "分成 2 单。"
            assert dlg._lines.item(1, et.LINE_PART_COL).text() == "2"  # noqa: SLF001
            assert not dlg._split_btns["one"].isHidden()  # noqa: SLF001
            dlg._lines.item(0, et.LINE_PART_COL).setText("2")  # noqa: SLF001
            QCoreApplication.processEvents()
            assert dlg.plan().lines[0]["part"] == 2
            dlg._lines.item(0, et.LINE_PART_COL).setText("9")  # noqa: SLF001
            QCoreApplication.processEvents()
            assert "整数" in dlg._status.text() and dlg.plan().lines[0]["part"] == 2  # noqa: SLF001
        finally:
            dlg.deleteLater()
