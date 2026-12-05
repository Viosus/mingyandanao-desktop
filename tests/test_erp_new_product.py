"""ERP 直连录入：窗里候选都不对时，人点了「新建产品」才照 ERP 现成的产品在 ERP 里建（2026-11-18）。

全在假 ERP（`tests/erp_fake.py`，`composites=True`）上跑，零联网。真 ERP 上 2026-11-18 建过一个测试产品、回读、删掉
（`bll/erp_api/new_product.py` 文件头）；那一次真 ERP 把层里交成 1.0 的 UseNum 整份拒掉、产品那一行却存下了——假 ERP 照着学。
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

from bll.erp_api import catalog, new_product, order_push  # noqa: E402
from bll.erp_api.session import ErpError, ErpSession  # noqa: E402
from tests.erp_fake import FakeErp, URL  # noqa: E402

TARGET = "12mm超白钢化+12A(结)+8mm超白钢化"
CT_NO, CT_NAME = "01169", "嘉林建设集团有限公司"
PROF = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&",
                "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01",
                                   "MinMJ": 0.5}, "approve_until": "F"}}
DRAFT = {
    "customer": CT_NAME, "salesman": "翟某", "order_date": "2026-11-18", "delivery_date": "2026-11-25",
    "requirements": ["磨边：精磨四边；"],
    "items": [{"glass_no": "A-1", "product_config": TARGET, "width_mm": "1000", "height_mm": "2000", "qty": "2",
               "area_m2": "4", "unit_price": "300", "amount": "1200"},
              {"glass_no": "A-2", "product_config": "6mm白玻", "width_mm": "500", "height_mm": "600", "qty": "1",
               "area_m2": "0.3", "unit_price": "120", "amount": "60"}],
}


def _session(fake: FakeErp) -> ErpSession:
    return ErpSession(URL, "2026017", "pw", transport=fake.transport())


def _plan(fake, name=TARGET, requirements=None):
    with _session(fake) as s:
        products = catalog.products(s, refresh=True)
        return new_product.plan_product(s, name, products, requirements=requirements,
                                        hj_values=new_product.hj_options(s))


def test_split_layers_and_kinds():
    assert new_product.split_layers("12mm超白钢化+12A(结)+8mm超白钢化") == ["12mm超白钢化", "12A(结)", "8mm超白钢化"]
    assert new_product.split_layers("(6mm超白钢化+1.52PVB(透明)+6mm超白钢化)+12Ar(结)+8mm超白钢化") == [
        "6mm超白钢化", "1.52PVB(透明)", "6mm超白钢化", "12Ar(结)", "8mm超白钢化"]
    assert new_product.split_layers("8mm超白钢化+1.52PVB(透明)+8mm超白钢化)+16A(结)+12mm超白钢化")[2] == "8mm超白钢化"
    kinds = ("玻璃", "夹层", "玻璃", "中空", "玻璃")
    assert new_product.units(kinds) == [[0, 1, 2], [3], [4]]
    assert new_product.units(("玻璃", "夹层", "玻璃")) == [[0], [1], [2]]           # 只夹层不中空：平的
    assert new_product.units(("夹层", "玻璃", "中空", "玻璃")) is None
    assert new_product.glue_depth(["中空：胶深 12mm；"]) == "12" and new_product.glue_depth("精磨四边") == ""
    assert new_product.structure(["8mm白玻", "1.52PVB(透明)", "8mm白玻"]) == ("玻璃", "夹层", "玻璃")
    assert new_product.structure(["12mm超白钢化", "16Ar暖边(结)", "12mm超白钢化"]) == ("玻璃", "中空", "玻璃")


def test_the_new_product_takes_every_layer_from_an_existing_product_of_the_same_structure():
    draft = _plan(FakeErp(composites=True))
    assert draft.problems == []
    assert draft.template == "8mm超白双银Low-e钢化+12A(结)+8mm超白钢化" and draft.kind == "双钢中空"
    layers = draft.layers
    assert [r["CItemName"] for r in layers] == ["12mm超白钢化", "12A(结)", "8mm超白钢化"]
    assert [r["ItemTag"] for r in layers] == ["A", "1", "B"] and [r["FLine"] for r in layers] == [1, 2, 3]
    assert layers[0]["CItemNo"] == "T12(SC)" and layers[0]["Wip"] == "切割,磨边,钢化,中空,包装"   # 从 3002 那一层拿的
    assert layers[1]["ItemHGas"] == "空气(A)" and layers[1]["ItemHJPly"] == "10mm"
    form = draft.form
    assert form["itemname"] == form["itemfname"] == TARGET
    assert form["itemno"] == "T12(SC)+12A(结)+T8(SC)-10"
    assert form["CompileItemName"] == "12超白钢化+12A(结)+8超白钢化-10"
    assert (form["kscx"], form["pnum"], form["ply"], form["tply"]) == ("12+8", 2, "20", "32")
    assert form["fkind"] == "0403" and form["ZKType"] == ""
    assert "照「8mm超白双银Low-e钢化+12A(结)+8mm超白钢化」建" in draft.summary()


def test_glue_depth_written_on_the_contract_is_used_when_erp_has_that_option():
    draft = _plan(FakeErp(composites=True), requirements=["中空：胶深12mm；"])
    assert draft.problems == [] and draft.layers[1]["ItemHJPly"] == "12mm"
    assert draft.form["itemno"].endswith("-12") and draft.form["CompileItemName"].endswith("-12")
    odd = _plan(FakeErp(composites=True), requirements="胶深7mm")      # 字典里 7mm 那一档编号接 14，对不上
    assert odd.problems and "7mm" in odd.problems[0] and not odd.layers


def test_what_cannot_be_built_from_existing_layers_is_said_not_guessed():
    """「茶色」假 ERP 的颜色字典里没有：哪个产品里都没有、也照字典拼不回合同上的写法（2026-12-04 第二回起拼得回的不再算「没有」）。"""
    fake = FakeErp(composites=True)
    nested = _plan(fake, "6mm茶色钢化+1.52PVB(透明)+6mm茶色钢化+12Ar(结)+8mm超白钢化")
    no_peer = _plan(fake, "8mm白玻+1.52PVB(透明)+8mm白玻")
    no_layer = _plan(fake, "15mm茶色钢化+12A(结)+8mm超白钢化")
    assert nested.problems[0] == "第 1 层「6mm茶色钢化」ERP 里没有现成的这一层（哪个产品里都没有在同一种位置上的）"
    assert "没有结构是「玻璃+夹层+玻璃」" in no_peer.problems[0]
    assert no_layer.problems == ["第 1 层「15mm茶色钢化」ERP 里没有现成的这一层（哪个产品里都没有在同一种位置上的）"]
    assert not (nested.layers or no_peer.layers or no_layer.layers)


def test_creating_sends_integers_where_erp_wants_them_and_reads_the_layers_back():
    fake = FakeErp(composites=True)
    draft = _plan(fake)
    with _session(fake) as s:
        item, created = new_product.create_product(s, draft, memo="测试")
        again, created_again = new_product.create_product(s, draft, memo="测试")
    assert created and not created_again and again["ItemID"] == item["ItemID"]
    assert len(fake.items_added) == 1
    sent = fake.items_added[0]
    assert sent["itemname"] == TARGET and sent["fmemo"] == "测试" and sent["fkind"] == "0403"
    stored = fake.item_lines[item["ItemID"]]
    assert [r["UseNum"] for r in stored] == [1, 1, 1] and all(isinstance(r["UseNum"], int) for r in stored)
    assert [r["PieceNum"] for r in stored] == [1, 0, 1]
    assert next(r for r in fake.items if r["ItemID"] == item["ItemID"])["Placed"] == "T"
    with _session(fake) as s:
        names = [p["ItemName"] for p in catalog.products(s)]
    assert TARGET in names                                       # 补进了本机缓存


def test_a_half_made_product_is_deleted_and_said_so():
    fake = FakeErp(composites=True)
    draft = _plan(fake)
    fake.fail_item_lines_once = True
    with _session(fake) as s:
        with pytest.raises(ErpError) as err:
            new_product.create_product(s, draft)
    assert "建到一半的那一个已经删掉" in err.value.said
    assert not any(r["ItemName"] == TARGET for r in fake.items)


def test_a_disabled_product_of_the_same_name_is_not_duplicated():
    fake = FakeErp(composites=True)
    draft = _plan(fake)
    with _session(fake) as s:
        item, _ = new_product.create_product(s, draft)
    next(r for r in fake.items if r["ItemID"] == item["ItemID"])["Placed"] = "F"
    with _session(fake) as s:
        with pytest.raises(ErpError) as err:
            new_product.create_product(s, draft)
    assert err.value.code == "plan" and "没有启用" in err.value.said and len(fake.items_added) == 1


def test_wrong_process_order_stops_before_anything_is_built():
    fake = FakeErp(composites=True)
    draft = _plan(fake)
    fake.bad_wip_sort = "中空"
    with _session(fake) as s:
        with pytest.raises(ErpError) as err:
            new_product.create_product(s, draft)
    assert "先后不对" in err.value.said and not fake.items_added


def test_the_order_creates_the_product_first_and_enters_lines_with_its_erp_id():
    fake = FakeErp(composites=True)
    with _session(fake) as s:
        plan = order_push.make_plan(s, DRAFT, prof=PROF)
        assert plan.lines[0]["item"] is None
        assert any("在 ERP 里没对上" in p for p in plan.problems())
        assert order_push.can_create_product(plan, 0) is not None
        assert order_push.choose_new_product(plan, 0)
        assert order_push.is_new_item(plan.lines[0]["item"]) and plan.problems() == []
        result = order_push.execute(s, plan)
    assert result["products_new"] == [TARGET]
    real = next(r for r in fake.items if r["ItemName"] == TARGET)
    lines = fake.lines[result["djno"]]
    assert lines[0]["ItemID"] == real["ItemID"] and plan.lines[0]["item"]["ItemID"] == real["ItemID"]
    assert fake.paths().index("/BaseItem/Add") < fake.paths().index("/SellOrder/Edit")


def test_unbuildable_products_say_why_in_the_plan():
    fake = FakeErp(composites=True)
    draft = dict(DRAFT, items=[dict(DRAFT["items"][0], product_config="15mm茶色钢化+12A(结)+8mm超白钢化")])
    with _session(fake) as s:
        plan = order_push.make_plan(s, draft, prof=PROF)
    assert order_push.can_create_product(plan, 0) is None and not order_push.choose_new_product(plan, 0)
    assert any("没法照现成的产品新建：第 1 层「15mm茶色钢化」" in p for p in plan.problems())


def test_push_for_order_says_the_product_was_created(tmp_path, monkeypatch):
    from bll import erp_entry

    fake = FakeErp(composites=True)
    monkeypatch.setattr(erp_entry, "load", lambda conn, oid: {})
    monkeypatch.setattr(erp_entry, "set_erp_state", lambda conn, oid, st: None)
    monkeypatch.setattr(erp_entry, "mark_done", lambda conn, oid, djno, erp: "")
    with _session(fake) as s:
        plan = order_push.make_plan(s, DRAFT, prof=PROF)
        order_push.choose_new_product(plan, 0)
        _result, said = order_push.push_for_order(None, 1, s, plan, approve=False)
    assert f"新建了产品「{TARGET}」" in said


def test_the_window_offers_a_new_product_and_shows_what_will_be_built():
    from PySide6.QtWidgets import QApplication, QComboBox

    QApplication.instance() or QApplication([])
    from bll.widgets import erp_text
    from ui.widgets.erp_push_dialog import ErpPushDialog

    fake = FakeErp(composites=True)
    with _session(fake) as s:
        plan = order_push.make_plan(s, DRAFT, prof=PROF)
        dlg = ErpPushDialog(plan, session=s, conn_factory=None)
        try:
            box = _product_box(dlg, 0)
            texts = [box.itemText(i) for i in range(box.count())]
            # 中空产品照合同胶深（这里没写，照样板的 10）拼：下拉里带着胶深（2026-12-04：同名按胶深各建一个，光写名字分不出）
            label = erp_text.new_product(TARGET, "T12(SC)+12A(结)+T8(SC)-10")
            assert label == f"新建产品「{TARGET}（胶深 10）」" and label in texts
            dlg._on_product(0, box.itemData(texts.index(label)), box)
            box = _product_box(dlg, 0)
            assert box.currentText() == label
            assert "编号「T12(SC)+12A(结)+T8(SC)-10」" in box.toolTip()
            assert order_push.is_new_item(plan.lines[0]["item"]) and plan.problems() == []
        finally:
            dlg.deleteLater()


def _product_box(dlg, row: int):
    from PySide6.QtWidgets import QComboBox

    holder = dlg._lines.cellWidget(row, 2)
    return holder if isinstance(holder, QComboBox) else holder.findChild(QComboBox)


# ---------------------------------------------------------------- 2026-11-24：产品也要能新建（找层放宽到同一种位置、对上了的行也能换）

WIDE = "8mm超白钢化+12A(结)+10mm超白钢化"


def test_a_layer_is_taken_from_any_product_where_it_sits_in_the_same_kind_of_place():
    """用户 2026-11-24：「产品也要能新建」。「10mm超白钢化」只在一个夹层中空产品里有（最后那一片、不挨着胶片、产品里有中空），
    结构不一样也拿得到、工序带「中空」；「8mm超白钢化」从样板自己的另一片拿（原先只认结构一模一样、同一位置的，两层都拿不到）。"""
    draft = _plan(FakeErp(composites=True), WIDE)
    assert draft.problems == [], draft.problems
    assert [r["CItemName"] for r in draft.layers] == ["8mm超白钢化", "12A(结)", "10mm超白钢化"]
    assert draft.layers[0]["CItemNo"] == "T8(SC)" and draft.layers[2]["CItemNo"] == "T10(SC)"
    assert draft.layers[2]["Wip"] == "切割,磨边,钢化,中空,包装"


def test_the_place_of_a_layer_decides_whether_it_can_be_borrowed():
    """位置 = (种类, 产品里有没有中空, 这片玻璃是不是挨着胶片)：ERP 那一层的工序跟着它走。"""
    pos = new_product.layer_position
    hollow = ("玻璃", "中空", "玻璃")
    laminated_hollow = ("玻璃", "夹层", "玻璃", "中空", "玻璃")
    assert pos(hollow, 0) == pos(laminated_hollow, 4) == ("玻璃", True, False)
    assert pos(laminated_hollow, 0) == ("玻璃", True, True) != pos(hollow, 0)
    assert pos(("玻璃",), 0) == ("玻璃", False, False) != pos(hollow, 2)          # 单片的那一层不拿去做中空
    assert pos(("玻璃", "夹层", "玻璃"), 2) == ("玻璃", False, True) != pos(laminated_hollow, 2)
    assert pos(hollow, 1) == ("中空", True, False)


def test_a_matched_row_can_still_be_switched_and_its_draft_is_planned_only_when_picked():
    """对上了的那一行也是下拉（原先是死字、换不了）；ERP 里没有同名产品时有「新建产品」，开窗时不算草稿、点了才算。"""
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from bll.erp_api import match
    from bll.widgets import erp_text
    from ui.widgets.erp_push_dialog import ErpPushDialog

    fake = FakeErp(composites=True)
    with _session(fake) as s:
        products = catalog.products(s, refresh=True)
        near = next(p for p in products if p["ItemName"] == "12mm超白钢化+12Ar(结)+12mm超白钢化")
        draft = dict(DRAFT, items=[dict(DRAFT["items"][0], product_config=WIDE)])
        plan = order_push.make_plan(s, draft, prof=PROF)
        order_push.choose_product(plan, 0, near)                      # 当它是对上了的（记住的那一种）
        plan.product_drafts.clear()
        dlg = ErpPushDialog(plan, session=s, conn_factory=None)
        try:
            box = _product_box(dlg, 0)
            texts = [box.itemText(i) for i in range(box.count())]
            assert box.currentText() == erp_text.product_text(near)
            assert texts[-1] == erp_text.new_product(WIDE)
            assert match.norm(WIDE) not in plan.product_drafts          # 开窗时没算
            dlg._on_product(0, box.itemData(len(texts) - 1), box)
            assert order_push.is_new_item(plan.lines[0]["item"]) and match.norm(WIDE) in plan.product_drafts
            assert _product_box(dlg, 0).currentText().startswith(erp_text.new_product(WIDE)[:-1])   # 后面带着胶深
        finally:
            dlg.deleteLater()


def test_a_new_product_that_cannot_be_built_says_which_layer_and_reverts():
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from ui.widgets.erp_push_dialog import ErpPushDialog

    name = "15mm茶色钢化+12A(结)+8mm超白钢化"
    fake = FakeErp(composites=True)
    with _session(fake) as s:
        plan = order_push.make_plan(s, dict(DRAFT, items=[dict(DRAFT["items"][0], product_config=name)]), prof=PROF)
        dlg = ErpPushDialog(plan, session=s, conn_factory=None)
        try:
            box = _product_box(dlg, 0)
            dlg._on_product(0, box.itemData(box.count() - 1), box)
            assert plan.lines[0]["item"] is None and box.currentIndex() == -1
            # 2026-12-02 起：先开「新建产品」那一窗逐层挑（离屏不 exec，窗留在 last_layer_dialog），拼不成的原因写在那一窗底下
            layers = dlg.last_layer_dialog
            assert layers is not None and not layers._ok.isEnabled()                  # noqa: SLF001
            assert layers._status.text() == f"「{name}」没法新建：第 1 层「15mm茶色钢化」ERP 里没有现成的这一层（哪个产品里都没有在同一种位置上的）。"   # noqa: SLF001
            layers.deleteLater()
        finally:
            dlg.deleteLater()


def test_products_can_be_searched_across_all_of_erp():
    """「ERP 产品」那一格能打字搜 ERP 全部产品（不止候选那几条），选中一个同在下拉里挑。"""
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from ui.widgets.erp_push_dialog import ErpPushDialog

    fake = FakeErp(composites=True)
    with _session(fake) as s:
        plan = order_push.make_plan(s, DRAFT, prof=PROF)
        dlg = ErpPushDialog(plan, session=s, conn_factory=None)
        try:
            box = _product_box(dlg, 1)
            assert box.isEditable() and box.completer() is not None
            box.completer().activated[str].emit("8mm超白钢化")
            assert plan.lines[1]["item"]["ItemName"] == "8mm超白钢化"
        finally:
            dlg.deleteLater()


NESTED = "8mm超白钢化+1.52PVB(透明)+8mm超白双银Low-e钢化+16A(结)+12mm超白钢化"


def test_a_laminated_insulated_product_is_built_with_a_virtual_layer_like_erp_stores_it():
    fake = FakeErp(composites=True)
    draft = _plan(fake, NESTED)
    assert draft.problems == []
    tags = [(r["ItemTag"], r["LvlID"], r["LayType"]) for r in draft.layers]
    assert tags == [("A", 1, "虚拟"), ("AA", 2, "玻璃"), ("A1", 2, "夹层"), ("AB", 2, "玻璃"), ("1", 1, "中空"),
                    ("B", 1, "玻璃")]
    virtual = draft.layers[0]
    assert virtual["CItemNo"] == "T8(SC)+1.52PVB(C)+T8(SY)" and virtual["PieceNum"] == 2 and virtual["Ply"] == 17.52
    assert draft.layers[3]["CItemNo"] == "T8(SY)" and draft.layers[5]["CItemNo"] == "T12(SC)"   # 一层从 3004、一层从 3002 拿
    assert draft.layers[3]["EndTag"] == "T" and draft.layers[1]["EndTag"] == ""
    form = draft.form
    assert form["itemname"] == NESTED                                     # 名字平着写，对得上合同
    assert form["itemno"] == "(T8(SC)+1.52PVB(C)+T8(SY))+16A(结)+T12(SC)-9"
    assert form["CompileItemName"] == "(8超白钢化+1.52PVB(透明)+8超白双银Low-e钢化)+16A(结)+12超白钢化-9"
    assert (form["kscx"], form["pnum"], form["ply"], form["tply"]) == ("8+8+12", 3, "28", "45.52")
    assert form["fkind"] == "0404"
    with _session(fake) as s:
        item, created = new_product.create_product(s, draft)
    stored = fake.item_lines[item["ItemID"]]
    assert created and [r["ItemTag"] for r in stored] == ["A", "AA", "A1", "AB", "1", "B"]
    assert all(r["PreID"] == 0 for r in stored)                          # 上下级由 ERP 按层号认


def test_erp_names_with_stray_group_brackets_match_the_contract_name():
    from bll.erp_api import match

    erp = {"ItemID": 3003, "ItemNo": "(T8(SC)+1.52PVB(C)+T8(SC))+16A(结)+T12(SC)-9",
           "ItemName": "8mm超白钢化+1.52PVB(透明)+8mm超白钢化)+16A(结)+12mm超白钢化"}
    hit = match.match_product("8mm超白钢化+1.52PVB（透明）+8mm超白钢化+16A（结）+12mm超白钢化", [erp])
    assert hit["item"] is erp and hit["how"] == "exact"
    assert match.product_key("(6+1.52PVB(透明)+6)+12A(结)+8") == match.product_key("6+1.52PVB(透明)+6+12A(结)+8")


def test_same_name_products_are_picked_by_the_glue_depth_on_the_contract():
    from bll.erp_api import match

    two = [{"ItemID": 1603, "ItemNo": "T12(SY)+12Ar(结)+T12(SC)-8", "ItemName": TARGET},
           {"ItemID": 2896, "ItemNo": "T12(SY)+12Ar(结)+T12(SC)-10", "ItemName": TARGET}]
    assert match.match_product(TARGET, two)["item"] is None
    picked = match.match_product(TARGET, two, glue_depth="10")
    assert picked["item"]["ItemID"] == 2896 and picked["how"] == "glue"
    assert match.match_product(TARGET, two, glue_depth="12")["item"] is None


def test_a_name_that_already_exists_in_erp_is_picked_not_created():
    fake = FakeErp(composites=True)
    fake.items.append(dict(fake.items[1], ItemID=3010, ItemNo="T12(SC)+12Ar(结)+T12(SC)-12"))   # 同名两个
    draft = dict(DRAFT, items=[dict(DRAFT["items"][0], product_config="12mm超白钢化+12Ar(结)+12mm超白钢化")])
    with _session(fake) as s:
        plan = order_push.make_plan(s, draft, prof=PROF)
        assert plan.lines[0]["item"] is None and len(plan.lines[0]["candidates"]) == 2
        assert order_push.can_create_product(plan, 0) is None
        glued = order_push.make_plan(s, dict(draft, requirements=["中空：胶深12mm；"]), prof=PROF)
    assert glued.lines[0]["item"]["ItemID"] == 3010


def test_a_glue_depth_typed_into_the_requirements_repicks_products_and_rebuilds_new_product_drafts():
    """人在窗里往加工要求里补了胶深（2026-11-23）：同名按胶深各建一个的产品重挑；照旧胶深拼的「新建」草稿作废、重拼。"""
    from bll.erp_api import match

    fake = FakeErp(composites=True)
    fake.items.append(dict(fake.items[1], ItemID=3010, ItemNo="T12(SC)+12Ar(结)+T12(SC)-12"))   # 同名两个
    same = "12mm超白钢化+12Ar(结)+12mm超白钢化"
    draft = dict(DRAFT, items=[dict(DRAFT["items"][0], product_config=same), DRAFT["items"][0]])
    with _session(fake) as s:
        plan = order_push.make_plan(s, draft, prof=PROF)
        assert plan.lines[0]["item"] is None and order_push.choose_new_product(plan, 1)   # 第二行要新建（照胶深 10 拼的）
        assert plan.product_drafts[match.norm(TARGET)].layers[1]["ItemHJPly"] == "10mm"
        assert order_push.set_requirements(plan, ["磨边：精磨四边；", "中空：胶深12mm；"], session=s)
        assert plan.glue == "12" and plan.lines[0]["item"]["ItemID"] == 3010 and plan.lines[0]["how"] == "glue"
        assert plan.lines[1]["item"] is None                    # 照旧胶深拼的那一份作废：要人再点一次「新建」
        fresh = order_push.can_create_product(plan, 1)
        assert fresh is not None and fresh.layers[1]["ItemHJPly"] == "12mm"
        order_push.set_requirements(plan, ["磨边：精磨四边；"], session=s)
        assert plan.lines[0]["item"] is None and len(plan.lines[0]["candidates"]) == 2
