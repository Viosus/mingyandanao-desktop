"""录进 ERP 2026-12-07 第 7 条：ERP「工艺流程」打勾搬进录单窗——每种产品一行、ERP 工序字典全部工序一列，
加工要求照勾的补齐，审核时在 ERP 里加上新勾的、去掉勾掉的（用户拍板「ERP 不让去就停下说原因」）。假 ERP（`tests/erp_fake.py`），零联网。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.erp_api import approve, order_push, steps  # noqa: E402
from bll.erp_api.session import ErpSession  # noqa: E402
from bll.erp_api.settings import order_settings  # noqa: E402
from tests.erp_fake import BASE_WIP, FakeErp, URL  # noqa: E402

ORDER = {"切割": 10, "磨边": 28, "切边": 70, "打孔": 80, "彩釉": 100, "钢化": 160, "均质": 170, "外协镀膜": 175,
         "夹层合片": 201, "夹层下架": 202, "中空": 300, "粘副框": 350, "包装": 400}
LAM = ["切割", "磨边", "钢化", "夹层合片", "夹层下架", "中空", "包装"]
LAM_HOLLOW = "8mm超白钢化+1.52PVB(透明)+8mm超白钢化)+16A(结)+12mm超白钢化"     # 假 ERP 的 3003（各层带工艺流程）
PROF = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&",
                "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01",
                                   "PackType": "不需包装", "MinMJ": 0.5, "Needinv": 1},
                "pack_types": {"裸片": "不需包装", "木箱包装": "标准木箱"},
                "delivery_fh": {"乙方送货": "送货", "甲方自提": "自提", "送货": "送货", "自提": "自提"},
                "approve_until": "2"}}


def _draft(**more) -> dict:
    base = {"customer": "嘉林建设集团有限公司", "customer_no": "", "project_name": "", "salesman": "翟某",
            "order_date": "2026-11-18", "delivery_date": "2026-11-25", "delivery_mode": "",
            "requirements": ["精磨四边。", "钢化：打CCC标+代码；", "夹层：PVB透明胶片；", "中空：暖边条；", "裸片，自提。"],
            "items": [{"glass_no": "A-1", "product_config": LAM_HOLLOW, "width_mm": "1000", "height_mm": "2000",
                       "qty": "1", "unit_price": "300"}]}
    base.update(more)
    return base


def _session(fake: FakeErp) -> ErpSession:
    return ErpSession(URL, "2026017", "pw", transport=fake.transport())


# ---------------------------------------------------------------- 纯函数

def test_a_route_follows_the_ticks_in_erp_dictionary_order():
    got = steps.picked_route(LAM, {"off": ["夹层下架"], "on": ["打孔"]}, ORDER)
    assert got == ["切割", "磨边", "打孔", "钢化", "夹层合片", "中空", "包装"]
    assert steps.picked_route(LAM, {"on": ["防火"]}, ORDER) == LAM          # 字典里没有先后的排不进去，不加
    assert steps.picked_route(LAM, None, ORDER) == LAM


def test_structure_steps_and_unordered_steps_cannot_be_newly_ticked():
    assert "产品结构" in steps.lock_reason("中空", ORDER)
    assert "产品结构" in steps.lock_reason("夹层合片", ORDER) and "产品结构" in steps.lock_reason("外协中空", ORDER)
    assert "没有先后" in steps.lock_reason("防火", ORDER)
    assert steps.lock_reason("打孔", ORDER) == "" and steps.lock_reason("均质", ORDER) == ""


def test_unticking_drops_only_lines_that_are_just_the_step_name():
    lines = ["切割", "磨边：精磨四边", "夹层下架（夹层中空玻璃）", "钢化：打CCC标+代码"]
    assert steps.drop_bare(lines, {"夹层下架", "磨边", "钢化"}) == ["切割", "磨边：精磨四边", "钢化：打CCC标+代码"]


# ---------------------------------------------------------------- 录单窗那张表

def test_the_flow_table_lists_every_erp_step_and_follows_the_ticks():
    fake = FakeErp(composites=True)
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(), prof=PROF)
    names, rows = order_push.flow_table(plan)
    assert names == [n for n, _f in BASE_WIP]                   # 照 ERP 工序字典，先后是 0 的几道也在
    assert len(rows) == 1 and rows[0].base == LAM and rows[0].rows == [0]
    row = rows[0]
    assert order_push.step_cell(plan, row, "中空") == (True, "")         # 产品自带的能勾掉
    assert order_push.step_cell(plan, row, "打孔") == (False, "")
    assert order_push.step_cell(plan, row, "防火")[1]                  # 不能新勾上：灰着
    assert order_push.set_step(plan, row.key, "夹层下架", False) == ""
    assert "夹层下架" not in plan.draft["requirements"] and "夹层下架" not in plan.step_routes[0]
    assert order_push.set_step(plan, row.key, "打孔", True) == ""
    req = plan.draft["requirements"]
    assert req.index("磨边：精磨四边") < req.index("打孔") < req.index("钢化：打CCC标+代码")
    assert order_push.set_step(plan, row.key, "防火", True).startswith("「防火」在 ERP 工序字典里没有先后")
    assert order_push.set_step(plan, row.key, "夹层下架", True) == ""
    assert plan.draft["step_picks"] == {row.key: {"on": ["打孔"], "off": []}}
    assert order_push.set_step(plan, row.key, "打孔", False) == ""
    assert "step_picks" not in plan.draft                       # 都勾回原样：不留一份空的


def test_a_contract_sentence_about_an_unticked_step_is_kept_word_for_word():
    """用户拍板「勾掉的只在那一行光是工序名时拿掉」：合同上写了话的那一行一个字不动。"""
    fake = FakeErp(composites=True)
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(), prof=PROF)
    key = order_push.flow_table(plan)[1][0].key
    assert "钢化：打CCC标+代码" in plan.draft["requirements"]
    order_push.set_step(plan, key, "钢化", False)
    assert "钢化：打CCC标+代码；" in plan.draft["requirements"] and "钢化" not in plan.step_routes[0]


def test_ticks_on_a_hand_edited_box_insert_or_drop_only_step_names():
    fake = FakeErp(composites=True)
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(), prof=PROF)
        order_push.set_requirements(plan, "切割\n精磨四边\n夹层下架\n注意：轻拿轻放")
    assert plan.req_manual
    key = order_push.flow_table(plan)[1][0].key
    order_push.set_step(plan, key, "夹层下架", False)
    order_push.set_step(plan, key, "打孔", True)
    got = plan.draft["requirements"]
    assert "夹层下架" not in got and "打孔" in got and "注意：轻拿轻放" in got and "精磨四边" in got


def test_ticks_survive_reopening_the_same_contract():
    draft = _draft()
    saved = {"requirements_source": list(draft["requirements"]), "requirements": list(draft["requirements"]),
             "step_picks": {"k": {"on": ["打孔"], "off": ["夹层下架"]}}}
    got = order_push.carry_requirements(draft, saved)
    assert got["step_picks"] == {"k": {"on": ["打孔"], "off": ["夹层下架"]}}
    other = _draft(requirements=["粗磨"])
    assert "step_picks" not in order_push.carry_requirements(other, saved)        # 合同换过：不带


# ---------------------------------------------------------------- 审核时在 ERP 里改

def test_approval_adds_the_ticked_and_drops_the_unticked_in_erp():
    fake = FakeErp(composites=True)
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(), prof=PROF)
        key = order_push.flow_table(plan)[1][0].key
        order_push.set_step(plan, key, "磨边", False)
        order_push.set_step(plan, key, "打孔", True)
        result = order_push.execute(s, plan)
        djno = result["djno"]
        line_id = str(fake.lines[djno][0]["ID"])
        assert result["routes"][approve.DROP_KEY] == {line_id: ["磨边"]}
        assert ["打孔", "", None] in result["routes"][line_id]
        got = order_push.approve_only(s, djno, order_settings(PROF), routes=result["routes"])
    assert got["done"], got
    tags = [k[2] for k in fake.wips if k[0] == djno]
    assert tags and all(fake.wips[(djno, int(line_id), t)] == "切割,打孔,钢化,中空,包装" for t in tags)
    paths = fake.paths()
    assert paths.index("/SellOrder/SizeQR") < paths.index("/SellOrder/SopWipsEdit") < paths.index("/SellOrder/SopWipPass")


def test_erp_refusing_to_drop_a_step_stops_before_process_confirmation():
    fake = FakeErp(composites=True)
    fake.wip_drop_error = "产品自带的工序不允许删除"
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(), prof=PROF)
        order_push.set_step(plan, order_push.flow_table(plan)[1][0].key, "磨边", False)
        result = order_push.execute(s, plan)
        got = order_push.approve_only(s, result["djno"], order_settings(PROF), routes=result["routes"])
    assert not got["done"]
    assert "ERP 不让去掉「磨边」" in got["said"] and "产品自带的工序不允许删除" in got["said"] and "没有工艺确认" in got["said"]
    assert fake.orders[result["djno"]].get("GyQR") != "T" and not fake.wip_edits


def test_split_routes_reads_old_and_new_shapes():
    adds, drops = approve.split_routes({"7": [["打孔", "磨边"]], approve.DROP_KEY: {"7": ["切边", ""]}})
    assert adds == {"7": [["打孔", "磨边"]]} and drops == {"7": ["切边"]}
    assert approve.split_routes(None) == ({}, {})
    assert order_push.merge_routes({"1": [["打孔", ""]], approve.DROP_KEY: {"1": ["磨边"]}},
                                   {approve.DROP_KEY: {"1": ["磨边", "切边"]}}) == \
        {"1": [["打孔", ""]], approve.DROP_KEY: {"1": ["磨边", "切边"]}}


# ---------------------------------------------------------------- 窗

def test_the_window_shows_the_flow_table_and_a_tick_rewrites_the_box():
    from PySide6.QtCore import QCoreApplication, Qt
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from ui.widgets.erp_push_dialog import ErpPushDialog

    fake = FakeErp(composites=True)
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(), prof=PROF)
        dlg = ErpPushDialog(plan, session=s, conn_factory=None)
        try:
            names = [n for n, _f in BASE_WIP]
            assert dlg._flow.isVisibleTo(dlg) and dlg._flow.rowCount() == 1
            assert dlg._flow.columnCount() == 1 + len(names)
            col = 1 + names.index("夹层下架")
            cell = dlg._flow.item(0, col)
            assert cell.checkState() == Qt.CheckState.Checked
            assert not (dlg._flow.item(0, 1 + names.index("防火")).flags() & Qt.ItemFlag.ItemIsEnabled)
            cell.setCheckState(Qt.CheckState.Unchecked)
            QCoreApplication.processEvents()
            assert "夹层下架" not in dlg._req.toPlainText().splitlines()
            assert dlg._flow.item(0, col).checkState() == Qt.CheckState.Unchecked
            assert plan.draft["step_picks"]
        finally:
            dlg.deleteLater()
