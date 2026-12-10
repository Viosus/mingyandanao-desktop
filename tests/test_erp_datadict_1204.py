"""录进 ERP 时在 ERP 数据字典里「新建」：中空胶深、包装方式、运输方式、附加费名称（2026-12-04 用户：「所有在erp里可以新建的都需要能新建」，
勾了「胶深档」「包装方式、运输方式」「附加费名称」）。写法照 2026-12-04 只读探到的 ERP 那两个字典窗（`bll/erp_api/datadict.py` 文件头）：
MaxCode → ExistCode → `/DataDict/Add`（新的一条停用着）→ `/DataDict/Edit` 启用；同名停用着的直接启用、不另加。假 ERP，零联网。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll.erp_api import datadict, fees, order_push  # noqa: E402
from bll.erp_api.session import ErpError, ErpSession  # noqa: E402
from bll.widgets import erp_text as _et  # noqa: E402
from tests.erp_fake import URL, FakeErp  # noqa: E402

GLASS = "12mm超白钢化+12Ar(结)+12mm超白钢化"          # 假 ERP 里只有胶深 10 的那一个
PROF = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&",
                "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01",
                                   "MinMJ": 0.5}, "approve_until": "F"}}


def _session(erp: FakeErp) -> ErpSession:
    return ErpSession(URL, "2026017", "pw", transport=erp.transport())


def _draft(product="6mm白玻", requirements=("磨边：精磨四边；",), extras=None) -> dict:
    out = {"customer": "嘉林建设集团有限公司", "salesman": "翟某", "order_date": "2026-12-04", "delivery_date": "2026-12-14",
           "requirements": list(requirements),
           "items": [{"glass_no": "A-1", "product_config": product, "width_mm": "1000", "height_mm": "2000", "qty": "2",
                      "area_m2": "4", "unit_price": "300", "amount": "1200"}]}
    if extras:
        out["contract_extras"] = list(extras)
    return out


def _row(erp: FakeErp, kind: str, name: str) -> dict | None:
    return next((r for r in erp.data_dicts[kind] if r["Name"] == name), None)


# ---------------------------------------------------------------- datadict 本身

def test_names_are_checked_and_glue_is_written_the_erp_way():
    assert datadict.glue_name("18") == datadict.glue_name("18MM") == datadict.glue_name(" 18 mm") == "18mm"
    assert datadict.glue_name("18.50mm") == "18.5mm" and datadict.glue_name("十八") == ""
    assert datadict.name_problem("glue", "厚") == "胶深要写成「数字+mm」（例如 16mm），「厚」不是"
    assert datadict.name_problem("pack", " ") == "包装方式没写名字"
    assert datadict.name_problem("fee", "x" * 41) == "其他费用的名字超过 40 个字"
    assert datadict.name_problem("tran", "空运") == ""
    with pytest.raises(ErpError) as exc:
        datadict.kind("color")
    assert "认不出" in exc.value.said


def test_a_name_already_enabled_is_used_a_stopped_one_is_enabled_and_only_then_a_new_one_is_added():
    erp = FakeErp()
    with _session(erp) as s:
        row, how = datadict.ensure(s, "pack", "标准木箱")
        assert how == "had" and row["Code"] == "002" and not erp.dicts_added and not erp.dicts_edited
        row, how = datadict.ensure(s, "pack", "铁架裸片")                   # 停用着：同 ERP 窗里点「启用」
        assert how == "enabled" and row["Placed"] == "T" and not erp.dicts_added
        assert erp.dicts_edited[-1]["Placed"] == "T" and erp.dicts_edited[-1]["Status"] == "1"
        row, how = datadict.ensure(s, "pack", "木箱+珍珠棉")
        assert how == "created" and row["Placed"] == "T"
        added = erp.dicts_added[-1]
        # 编码照 ERP 给的（MaxCode {code: 2007, parentcode: sdPackType}），整条照模型字段交、先存成停用、再启用
        assert (added["Code"], added["Name"], added["DictType"], added["DictName"]) == ("007", "木箱+珍珠棉", "sdPackType", "包装方式")
        assert added["Placed"] == "F" and added["Sys"] == "F" and "LaborRatio" not in added
        assert datadict.ensure(s, "pack", "木箱 + 珍珠棉")[1] == "had"       # 再来一次（断了再录）：不再加
    assert len(erp.dicts_added) == 1
    assert datadict.said("pack", "木箱+珍珠棉", "created") == "在 ERP 包装方式里加了「木箱+珍珠棉」"
    assert datadict.said("tran", "快递", "enabled") == "启用了 ERP 运输方式里的「快递」"
    assert datadict.said("tran", "快递", "had") == ""


def test_glue_code_is_the_number_and_a_clash_is_refused_before_anything_is_written():
    erp = FakeErp()
    with _session(erp) as s:
        row, how = datadict.ensure(s, "glue", "18")
        assert how == "created" and row["Name"] == "18mm" and row["Code"] == "18"
        added = erp.dicts_added[-1]
        assert added["DictType"] == "ddItemHJPly" and added["LaborRatio"] == 1.0 and added["ElectricRatio"] == 1.0
        # 真 ERP 那一档「7mm」编码是 14：照它拼的产品编号对不上，不用、不加
        with pytest.raises(ErpError) as exc:
            datadict.ensure(s, "glue", "7mm")
        assert exc.value.said == "「7mm」没有加：ERP 胶深里「7mm」的编码是 14，不是 7。"
        with pytest.raises(ErpError) as exc:
            datadict.ensure(s, "glue", "14mm")
        assert "编码 14 已经是「7mm」" in exc.value.said
    assert len(erp.dicts_added) == 1


def test_what_erp_says_when_it_refuses_is_passed_on():
    erp = FakeErp()
    erp.dict_add_error = "您没有新增销售字典的权限"
    with _session(erp) as s:
        with pytest.raises(ErpError) as exc:
            datadict.ensure(s, "tran", "空运")
    assert "您没有新增销售字典的权限" in exc.value.said and _row(erp, "sdTranType", "空运") is None


# ---------------------------------------------------------------- 录单那一趟

def test_a_missing_glue_depth_can_be_created_and_the_product_is_built_on_it():
    erp = FakeErp(composites=True)
    with _session(erp) as s:
        plan = order_push.make_plan(s, _draft(GLASS, ("磨边：精磨四边；", "中空：胶深18mm；")), prof=PROF)
        assert order_push.glue_choice(plan, 0) == ("18mm", False)
        assert not order_push.choose_new_product(plan, 0, session=s)       # 胶深 18 ERP 里没有：拼不成
        assert order_push.choose_new_entry(plan, "glue", "18mm", session=s) == ""
        assert order_push.glue_choice(plan, 0) == ("18mm", True)
        assert order_push.choose_new_product(plan, 0, session=s)
        assert plan.lines[0]["item"]["ItemNo"].endswith("-18") and plan.problems() == []
        assert order_push.dict_needs(plan) == [("glue", "18mm")]
        assert plan.draft["dict_new"] == {"glue": "18mm"}
        result = order_push.execute(s, plan)
    assert erp.dicts_added[0]["Code"] == "18" and _row(erp, "ddItemHJPly", "18mm")["Placed"] == "T"
    assert result["dicts_new"] == ["在 ERP 中空胶深里加了「18mm」"]
    assert erp.items_added[0]["itemno"].endswith("-18")
    # 字典先于产品：调用顺序里 `/DataDict/Add` 在 `/BaseItem/Add` 前面
    paths = [p for _m, p in erp.calls]
    assert paths.index("/DataDict/Add") < paths.index("/BaseItem/Add")


def test_unticking_the_glue_puts_the_problem_back_and_a_clash_is_said_at_once():
    erp = FakeErp(composites=True)
    with _session(erp) as s:
        plan = order_push.make_plan(s, _draft(GLASS, ("中空：胶深18mm；",)), prof=PROF)
        order_push.choose_new_entry(plan, "glue", "18mm", session=s)
        assert order_push.choose_new_product(plan, 0, session=s) and plan.problems() == []
        order_push.clear_new_entry(plan, "glue", session=s)
        assert order_push.glue_choice(plan, 0) == ("18mm", False)
        assert any("新建不了：合同上写的胶深 18mm ERP 胶深里没有这一档" in p for p in plan.problems())
        odd = order_push.make_plan(s, _draft(GLASS, ("中空：胶深7mm；",)), prof=PROF)
        assert order_push.glue_choice(odd, 0) == ("7mm", False)
        assert order_push.choose_new_entry(odd, "glue", "7mm", session=s) == "ERP 胶深里「7mm」的编码是 14，不是 7"
        assert odd.new_entries == {}
    assert not erp.dicts_added


def test_pack_and_transport_can_be_new_or_a_stopped_one_and_an_existing_name_is_just_picked():
    erp = FakeErp()
    with _session(erp) as s:
        plan = order_push.make_plan(s, _draft(), prof=PROF)
        assert order_push.choose_new_entry(plan, "pack", "铁架裸片") == ""
        assert plan.pack_type == "铁架裸片" and plan.new_entries["pack"] == "铁架裸片"
        assert order_push.choose_new_entry(plan, "tran", " 自提 ") == ""          # 下拉里本来就有：直接挑，不记新建
        assert plan.fh_type == "自提" and "tran" not in plan.new_entries
        assert order_push.choose_new_entry(plan, "tran", "空运") == ""
        assert order_push.choose_new_entry(plan, "glue", "厚") == "胶深要写成「数字+mm」（例如 16mm），「厚」不是"
        assert order_push.dict_needs(plan) == [("pack", "铁架裸片"), ("tran", "空运")]
        result = order_push.execute(s, plan)
    head = erp.orders[result["djno"]]
    assert head["PackType"] == "铁架裸片" and head["FHType"] == "空运"
    assert result["dicts_new"] == ["启用了 ERP 包装方式里的「铁架裸片」", "在 ERP 运输方式里加了「空运」"]
    assert [a["Name"] for a in erp.dicts_added] == ["空运"]


def test_a_new_entry_that_is_no_longer_used_is_not_written():
    erp = FakeErp()
    with _session(erp) as s:
        plan = order_push.make_plan(s, _draft(), prof=PROF)
        order_push.choose_new_entry(plan, "tran", "空运")
        order_push.set_header(plan, "fh_type", "送货")                       # 人又挑回了现成的
        assert order_push.dict_needs(plan) == []
        order_push.execute(s, plan)
    assert not erp.dicts_added


def test_the_new_entries_ride_along_on_the_draft_and_come_back_next_time():
    erp = FakeErp()
    with _session(erp) as s:
        plan = order_push.make_plan(s, _draft(), prof=PROF)
        order_push.choose_new_entry(plan, "pack", "木箱+珍珠棉")
        again = order_push.make_plan(s, plan.draft, prof=PROF)
    assert again.new_entries == {"pack": "木箱+珍珠棉"} and again.pack_type == "木箱+珍珠棉"


def test_a_fee_name_erp_does_not_have_can_be_created_and_is_entered_with_it():
    extras = [{"name": "钢化费", "qty": "2", "unit": "个", "unit_price": "50", "amount": "100"},
              {"name": "打孔费共计3个", "qty": "3", "unit": "个", "unit_price": "10", "amount": "30"}]
    erp = FakeErp()
    with _session(erp) as s:
        plan = order_push.make_plan(s, _draft(extras=extras), prof=PROF)
        steel, holes = plan.fees
        assert ("fee+:钢化费", "新建「钢化费」") in steel.options
        assert ("fee+:打孔费", "新建「打孔费」") in holes.options              # 停用着的也算没有：挑了启用它
        assert not any(t.startswith(fees.NEW_FEE) and "运费" in t for t, _l in steel.options)
        order_push.choose_fee(plan, 0, "fee+:钢化费")
        order_push.choose_fee(plan, 1, "fee+:打孔费")
        assert steel.target == "fee:钢化费" and steel.create and steel.pick() == "fee+:钢化费"
        assert steel.label() == "新建「钢化费」" and fees.created_name(steel) == "钢化费"
        assert plan.problems() == []
        result = order_push.execute(s, plan)
        order_push.choose_fee(plan, 0, "fee:运费")                           # 挑回现成的：不再新建
        assert not steel.create and fees.created_name(steel) == ""
    assert [a["Name"] for a in erp.dicts_added] == ["钢化费"]
    assert _row(erp, "sdOtherFee", "打孔费")["Placed"] == "T"
    assert {r["FeeName"] for r in erp.fees[result["djno"]]} == {"钢化费", "打孔费"}
    assert result["dicts_new"] == ["在 ERP 其他费用里加了「钢化费」", "启用了 ERP 其他费用里的「打孔费」"]


def test_a_refused_dictionary_entry_stops_before_the_order_is_started():
    erp = FakeErp()
    erp.dict_add_error = "您没有新增销售字典的权限"
    with _session(erp) as s:
        plan = order_push.make_plan(s, _draft(), prof=PROF)
        order_push.choose_new_entry(plan, "tran", "空运")
        with pytest.raises(ErpError) as exc:
            order_push.execute(s, plan)
    assert "您没有新增销售字典的权限" in exc.value.said
    assert not erp.orders and not erp.items_added


# ---------------------------------------------------------------- 窗

def _app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_the_pack_box_ends_with_new_and_asks_for_the_name(monkeypatch):
    _app()
    import ui.widgets.erp_push_dialog as mod

    erp = FakeErp()
    asked = []
    with _session(erp) as s:
        plan = order_push.make_plan(s, _draft(requirements=("磨边：精磨四边；", "木箱+珍珠棉，自提。")), prof=PROF)
        dlg = mod.ErpPushDialog(plan, session=s)
        try:
            box = dlg._pack                                                        # noqa: SLF001
            last = box.count() - 1
            assert box.itemText(last) == "新建包装方式" and box.itemData(last) == {_et.NEW_DICT_KEY: "pack"}
            monkeypatch.setattr(mod, "ask_name", lambda parent, title, label, text="": asked.append((title, text)) or None)
            box.activated.emit(last)                                               # 取消：什么都不记
            assert plan.new_entries == {} and asked == [("新建包装方式", plan.pack_text)]
            monkeypatch.setattr(mod, "ask_name", lambda parent, title, label, text="": "木箱+珍珠棉")
            box.activated.emit(box.count() - 1)
            assert plan.new_entries == {"pack": "木箱+珍珠棉"} and plan.pack_type == "木箱+珍珠棉"
            assert box.currentText() == "木箱+珍珠棉" + _et.LAYER_NEW_MARK
            assert box.itemText(box.count() - 1) == "新建包装方式"
            monkeypatch.setattr(mod, "ask_name", lambda parent, title, label, text="": "")
            dlg._fh.activated.emit(dlg._fh.count() - 1)                             # noqa: SLF001
            assert dlg._status.text() == "没有新建：运输方式没写名字。"                 # noqa: SLF001
            assert "tran" not in plan.new_entries
        finally:
            dlg.deleteLater()


def test_the_fee_picker_shows_the_new_option_selected(monkeypatch):
    _app()
    from PySide6.QtWidgets import QComboBox

    from ui.widgets.erp_push_dialog import ErpPushDialog

    extras = [{"name": "钢化费", "qty": "2", "unit": "个", "unit_price": "50", "amount": "100"}]
    with _session(FakeErp()) as s:
        plan = order_push.make_plan(s, _draft(extras=extras), prof=PROF)
        order_push.choose_fee(plan, 0, "fee+:钢化费")
        dlg = ErpPushDialog(plan, session=s)
        try:
            box = dlg._fees.cellWidget(0, 4)                                       # noqa: SLF001
            box = box if isinstance(box, QComboBox) else box.findChild(QComboBox)
            assert box.currentText() == "新建「钢化费」"
        finally:
            dlg.deleteLater()


def test_the_new_product_window_offers_the_missing_glue_depth():
    _app()
    from ui.widgets.erp_new_product_dialog import ErpNewProductDialog

    erp = FakeErp(composites=True)
    with _session(erp) as s:
        plan = order_push.make_plan(s, _draft(GLASS, ("中空：胶深18mm；",)), prof=PROF)
        dlg = ErpNewProductDialog(plan, 0, session=s)
        try:
            glue = dlg._glue                                                       # noqa: SLF001
            assert not glue.isHidden() and glue.text() == "新建胶深「18mm」" and not glue.isChecked()
            assert not dlg._ok.isEnabled() and "18mm" in dlg._status.text()       # noqa: SLF001
            glue.setChecked(True)
            assert plan.new_entries == {"glue": "18mm"} and dlg._ok.isEnabled()    # noqa: SLF001
            assert dlg._name.text() == GLASS and dlg._glue.isChecked()             # noqa: SLF001
            glue.setChecked(False)
            assert plan.new_entries == {} and not dlg._ok.isEnabled()              # noqa: SLF001
        finally:
            dlg.deleteLater()
        ten = order_push.make_plan(s, _draft(GLASS, ("中空：胶深12mm；",)), prof=PROF)
        dlg = ErpNewProductDialog(ten, 0, session=s)
        try:
            assert dlg._glue.isHidden()                                             # noqa: SLF001
        finally:
            dlg.deleteLater()
