"""录进 ERP 新建产品时「新建这一层」（2026-12-04 用户：「胶深也需要能新建啊，所有在erp里可以新建的都需要能新建」，勾了「半成品（某一层）」）：
照 ERP 产品定义窗那几格从字典里挑一层、照 ERP 的拼法拼编号名字、照 ERP 窗里的改法改工序，跟新产品一起建。假 ERP（`tests/erp_fake.py`），零联网。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.erp_api import catalog, new_layer, new_product, order_push  # noqa: E402
from bll.erp_api.session import ErpSession  # noqa: E402
from bll.widgets import erp_text as _et  # noqa: E402
from tests.erp_fake import COMPOSITES, URL, FakeErp  # noqa: E402

NAME = "15mm超白钢化+12A(结)+8mm超白钢化"
PROF = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&",
                "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01",
                                   "PackType": "不需包装", "MinMJ": 0.5, "Needinv": 1},
                "approve_until": "F"}}
GLASS15 = {"kind": "玻璃", "ply": "15mm", "color": "超白", "temper": "钢化", "sur1": [], "sur2": [], "other": ""}
HOLLOW_WARM = {"kind": "中空", "ply": "12mm", "gas": "氩气", "spacer": "暖边", "seal": "结"}


def _session(fake: FakeErp) -> ErpSession:
    return ErpSession(URL, "2026017", "pw", transport=fake.transport())


def _dicts(fake=None) -> new_layer.Dicts:
    with _session(fake or FakeErp(composites=True)) as s:
        return new_layer.load(s, "0403")


def _rows() -> list[dict]:
    return [r for _p, rows in COMPOSITES for r in rows if r["LayType"] != "虚拟"]


def _draft(name: str) -> dict:
    return {"customer": "嘉林建设集团有限公司", "customer_no": "", "project_name": "", "salesman": "翟某",
            "order_date": "2026-11-18", "delivery_date": "2026-11-25", "delivery_mode": "",
            "requirements": ["精磨四边。"],
            "items": [{"glass_no": "A-1", "product_config": name, "width_mm": "1000", "height_mm": "2000",
                       "qty": "1", "unit_price": "300"}]}


# ---------------------------------------------------------------- 拼法

def test_existing_layers_tell_which_naming_rule_this_erp_uses():
    dicts = _dicts()
    assert dicts.failed == [] and dicts.kind_no == "0403"
    assert new_layer.rules(_rows(), dicts) == [("0", "0"), ("0", "1")]
    for row in _rows():                                         # 现成的每一层都倒得回挑法、照它重拼一模一样
        spec = new_layer.decode(row, dicts)
        assert spec is not None, row["CItemName"]
        assert new_layer.names(spec["kind"], spec, dicts, "0", "0") == (row["CItemNo"], row["CItemName"])


def test_a_new_glass_film_and_hollow_layer_get_erp_names():
    dicts = _dicts()
    combos = new_layer.rules(_rows(), dicts)
    assert new_layer.resolve("玻璃", GLASS15, dicts, combos) == ("T15(SC)", "15mm超白钢化")
    three = dict(GLASS15, color="超白三银Low-e")                 # 显示「超白三银Low-e(SS)[新]」，「[…]」那一截不进编号
    assert new_layer.resolve("玻璃", three, dicts, combos) == ("T15(SS)", "15mm超白三银Low-e钢化")
    film = {"kind": "夹层", "ply": "2.28mm", "color": "灰", "type": "SGP"}
    assert new_layer.resolve("夹层", film, dicts, combos) == ("2.28SGP(H)", "2.28SGP(灰)")
    plain = {"kind": "中空", "ply": "16mm", "gas": "氩气", "spacer": "", "seal": "丁"}
    assert new_layer.resolve("中空", plain, dicts, combos) == ("16Ar(丁)", "16Ar(丁)")


def test_a_hollow_layer_with_a_spacer_needs_evidence_of_which_comes_first():
    """样板的间隔条没有括号，倒不出气体与间隔条谁在前（bsItemZKJGW）：拼出来两样就不建；产品清单里的名字够两条才拿来当旁证。"""
    dicts = _dicts()
    combos = new_layer.rules(_rows(), dicts)
    refused = new_layer.resolve("中空", HOLLOW_WARM, dicts, combos)
    assert isinstance(refused, str) and "分不出" in refused
    one = [("中空", "16A暖边(结)")]
    assert isinstance(new_layer.resolve("中空", HOLLOW_WARM, dicts, combos, one), str)      # 一条可能是碰巧
    two = one + [("中空", "9Ar暖边(丁)"), ("玻璃", "8mm超白钢化")]
    assert new_layer.resolve("中空", HOLLOW_WARM, dicts, combos, two) == ("12Ar暖边(结)", "12Ar暖边(结)")
    flipped = [("中空", "16暖边A(结)"), ("中空", "9暖边Ar(丁)")]
    assert new_layer.resolve("中空", HOLLOW_WARM, dicts, combos, flipped) == ("12暖边Ar(结)", "12暖边Ar(结)")


def test_nothing_is_built_from_a_value_erp_dictionaries_do_not_have():
    fake = FakeErp(composites=True)
    dicts = _dicts(fake)
    assert new_layer.problems(dicts, "玻璃", dict(GLASS15, ply="13mm")) == ["厚度「13mm」ERP 字典里没有"]
    assert new_layer.problems(dicts, "玻璃", dict(GLASS15, color="")) == ["颜色没挑"]
    assert new_layer.problems(dicts, "玻璃", dict(GLASS15, temper="")) == []          # 强化能空着（无处理）
    del fake.layer_dicts["ddItemHGas"]
    broken = _dicts(fake)
    assert broken.failed == ["ddItemHGas"]
    assert new_layer.problems(broken, "中空", HOLLOW_WARM) == ["ERP 字典「ddItemHGas」读不出来"]
    assert new_layer.problems(broken, "玻璃", GLASS15) == []                          # 别的种类照样能建


def test_changing_tempering_or_a_surface_changes_the_processes_like_the_erp_window():
    dicts = _dicts()
    base = _rows()[2]                                          # 8mm超白钢化，切割,磨边,钢化,中空,包装
    base_spec = new_layer.decode(base, dicts)
    half = dict(base_spec, temper="半钢化")
    # ERP 那一段先加「钢化」再去掉旧的「钢化」，钢化 改 半钢化 就没了钢化工序；照它的意思：带「钢」就要有「钢化」
    assert new_layer.adjust_wip(base, base_spec, half, dicts) == "切割,磨边,钢化,中空,包装"
    none = dict(base_spec, temper="无处理")
    assert new_layer.adjust_wip(base, base_spec, none, dicts) == "切割,磨边,中空,包装"
    glazed = dict(base_spec, sur2=["彩釉"])                      # 彩釉是工序：照工序字典的先后插在磨边与钢化中间
    assert new_layer.adjust_wip(base, base_spec, glazed, dicts) == "切割,磨边,彩釉,钢化,中空,包装"
    frosted = dict(base_spec, sur1=["磨砂"])                     # 磨砂不是工序：工序不动
    assert new_layer.adjust_wip(base, base_spec, frosted, dicts) == "切割,磨边,钢化,中空,包装"
    built = new_layer.build(base, dict(glazed, ply="15mm"), dicts, new_layer.rules(_rows(), dicts))
    assert built["CItemNo"] == "T15(SC)-CY" and built["CItemName"] == "15mm超白彩釉钢化"
    assert built["Sur2"] == "彩釉" and built["SurV2"] == "-CY" and built["Ply1"] == "15mm" and built["Ply"] == 15.0


def test_the_prefill_only_takes_what_the_contract_layer_literally_says():
    dicts = _dicts()
    base = new_layer.decode(_rows()[0], dicts)                 # 8mm超白双银Low-e钢化
    got = new_layer.from_text("玻璃", "15mm超白钢化", dicts, base)
    assert (got["ply"], got["color"], got["temper"]) == ("15mm", "超白", "钢化")
    assert new_layer.from_text("玻璃", "10mm超白半钢化", dicts, base)["temper"] == "半钢化"
    odd = new_layer.from_text("玻璃", "13mm茶色", dicts, base)    # 认不出的照样板那一层
    assert (odd["ply"], odd["color"]) == ("8mm", "超白双银Low-e")
    hollow = new_layer.from_text("中空", "12Ar暖边(结)", dicts, {"kind": "中空", "ply": "16mm", "gas": "空气", "seal": "丁"})
    assert (hollow["ply"], hollow["gas"], hollow["spacer"], hollow["seal"]) == ("12mm", "氩气", "暖边", "结")
    film = new_layer.from_text("夹层", "2.28SGP(灰)", dicts, {"kind": "夹层"})
    assert (film["ply"], film["type"], film["color"]) == ("2.28mm", "SGP", "灰")


# ---------------------------------------------------------------- 跟新产品一起建

def test_a_new_layer_is_planned_created_with_the_product_and_read_back():
    fake = FakeErp(composites=True)
    with _session(fake) as s:
        products = catalog.products(s, refresh=True)
        draft = new_product.plan_product(s, NAME, products, hj_values=new_product.hj_options(s),
                                         picks={0: {"kind": "玻璃", "ply": "15mm", "color": "超白", "temper": "钢化"}})
        assert draft.problems == [] and draft.created == {0: "15mm超白钢化"}
        assert draft.form["itemname"] == NAME and draft.form["itemno"] == "T15(SC)+12A(结)+T8(SC)-10"
        assert draft.layers[0]["Wip"] == "切割,磨边,钢化,中空,包装"     # 工序跟样板同一位置那一层
        item, made = new_product.create_product(s, draft)
        assert made
        rows = new_product.leaf_rows(new_product._lines_of(s, item["ItemID"]))   # noqa: SLF001
    assert [r["CItemNo"] for r in rows] == ["T15(SC)", "12A(结)", "T8(SC)"]


def test_a_new_layer_erp_already_has_in_the_same_place_is_taken_from_erp():
    fake = FakeErp(composites=True)
    with _session(fake) as s:
        products = catalog.products(s, refresh=True)
        spec = {"kind": "玻璃", "ply": "12mm", "color": "超白", "temper": "钢化"}
        draft = new_product.plan_product(s, "12mm超白钢化+12A(结)+8mm超白钢化", products, picks={0: spec})
    assert draft.problems == [] and draft.created == {} and draft.chosen[0] == "12mm超白钢化"


def test_a_layer_that_cannot_be_built_says_why():
    fake = FakeErp(composites=True)
    with _session(fake) as s:
        products = catalog.products(s, refresh=True)
        draft = new_product.plan_product(s, NAME, products, picks={0: dict(GLASS15, ply="13mm")})
    assert draft.missing == {0: "15mm超白钢化"}
    assert draft.problems == ["第 1 层新建不了：厚度「13mm」ERP 字典里没有"]


def test_the_new_layer_form_carries_dictionaries_prefill_and_evidence():
    fake = FakeErp(composites=True)
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(NAME), prof=PROF)
        form = order_push.new_layer_form(s, plan, 0, 0)
        assert form["kind"] == "玻璃" and form["combos"] == [("0", "0"), ("0", "1")]
        assert (form["prefill"]["ply"], form["prefill"]["color"], form["prefill"]["temper"]) == ("15mm", "超白", "钢化")
        assert ("中空", "12A(结)") in form["names"]
        hollow = order_push.new_layer_form(s, plan, 0, 1)
        assert hollow["kind"] == "中空" and hollow["prefill"]["gas"] == "空气"
        fake.layer_dicts.pop("ddItemHGas")
        draft = order_push.plan_new_product(s, plan, 0)
        draft.dicts = None
        assert order_push.new_layer_form(s, plan, 0, 1) == "ERP 字典「ddItemHGas」读不出来"


def test_picking_another_layer_keeps_the_dictionaries_already_read():
    fake = FakeErp(composites=True)
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(NAME), prof=PROF)
        order_push.new_layer_form(s, plan, 0, 0)
        before = order_push.plan_new_product(s, plan, 0).dicts
        order_push.plan_new_product(s, plan, 0, {0: GLASS15})
        after = order_push.plan_new_product(s, plan, 0)
    assert after.created == {0: "15mm超白钢化"} and after.dicts is before


# ---------------------------------------------------------------- 窗

def _app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _layer_box(dlg, row: int):
    from PySide6.QtWidgets import QComboBox

    w = dlg._layers.cellWidget(row, 2)                                             # noqa: SLF001
    return w if isinstance(w, QComboBox) else w.findChild(QComboBox)


def test_the_new_layer_window_builds_a_layer_and_the_product_window_takes_it():
    _app()
    from ui.widgets.erp_new_layer_dialog import ErpNewLayerDialog
    from ui.widgets.erp_push_dialog import ErpPushDialog

    fake = FakeErp(composites=True)
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(NAME), prof=PROF)
        push = ErpPushDialog(plan, session=s)
        try:
            push._exec_layer_dialog = False                                        # noqa: SLF001
            assert not push._new_product(0)                                        # noqa: SLF001
            dlg = push.last_layer_dialog
            assert dlg._exec_new_layer is False                                    # noqa: SLF001
            box = _layer_box(dlg, 0)
            assert box.itemText(box.count() - 1) == _et.NEW_LAYER
            dlg.pick_layer(0, {_et.NEW_LAYER_KEY: True})
            nl = dlg.last_new_layer_dialog
            assert isinstance(nl, ErpNewLayerDialog)
            assert nl._name.text() == "15mm超白钢化" and nl._no.text() == "T15(SC)" and nl._ok.isEnabled()   # noqa: SLF001
            ply = nl._boxes["ply"]                                                  # noqa: SLF001
            ply.setCurrentIndex(ply.findData("10mm"))
            assert nl._name.text() == "10mm超白钢化"                                 # noqa: SLF001
            ply.setCurrentIndex(ply.findData("15mm"))
            dlg.pick_layer(0, nl.spec())
            assert dlg._ok.isEnabled() and dlg._name.text() == NAME                # noqa: SLF001
            box = _layer_box(dlg, 0)
            assert box.currentText() == "15mm超白钢化" + _et.LAYER_NEW_MARK
            assert push.apply_new_product(0, dlg.picks())
            assert order_push.is_new_item(plan.lines[0]["item"]) and plan.problems() == []
            nl.deleteLater()
            dlg.deleteLater()
        finally:
            push.deleteLater()


def test_the_win7_sweep_case_really_execs_the_new_layer_window():
    """Win7 弹窗关那一条（`tools/win7_dialog_sweep.erp_new_layer_case`）在这里也真 exec 一次：开出来名字拼得出，计时器点确定。"""
    _app()
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from tools import win7_dialog_sweep as sweep
    from ui.widgets.erp_new_layer_dialog import ErpNewLayerDialog

    seen: list = []

    def close() -> None:
        dlg = QApplication.activeModalWidget()
        assert isinstance(dlg, ErpNewLayerDialog)
        seen.append((dlg._name.text(), dlg._no.text()))                             # noqa: SLF001
        dlg._ok.click()                                                              # noqa: SLF001

    label, run = sweep.erp_new_layer_case(type("Fmt", (), {"dialog_parent": lambda self: None})())
    assert "新建这一层" in label
    QTimer.singleShot(0, close)
    run()
    assert seen == [("15mm超白钢化", "T15(SC)")]


def test_the_new_layer_window_will_not_confirm_a_layer_it_cannot_name():
    _app()
    from ui.widgets.erp_new_layer_dialog import ErpNewLayerDialog

    dicts = _dicts()
    form = {"kind": "中空", "dicts": dicts, "prefill": dict(HOLLOW_WARM), "combos": new_layer.rules(_rows(), dicts),
            "names": []}
    nl = ErpNewLayerDialog(form, part="12Ar暖边(结)")
    try:
        assert not nl._ok.isEnabled() and nl._name.text() == _et.NOT_GIVEN          # noqa: SLF001
        assert nl._status.text().startswith("这一层没法新建：")                       # noqa: SLF001
        nl._boxes["spacer"].setCurrentIndex(0)                                       # noqa: SLF001 - 「无」间隔条
        assert nl._ok.isEnabled() and nl._name.text() == "12Ar(结)"                 # noqa: SLF001
        assert nl.spec()["spacer"] == ""
    finally:
        nl.deleteLater()
