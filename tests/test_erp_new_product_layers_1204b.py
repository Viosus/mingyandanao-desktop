"""录进 ERP 新建产品，2026-12-04 第二回（用户：「新建产品的问题发了新版也没解决」，截图是挑了下拉里的「12mm白玻钢化镀膜」又被说成
「ERP 里没有现成的这一层」）。假 ERP（`tests/erp_fake.py`），零联网。

- 认层名不看「无处理」：ERP 拼层名只去掉第一个「无处理」、拼产品名去掉全部，下拉照产品名摆得出的那一层按层名也要拿得到；
- 照产品名摆出来、读层却读不到的：说实话（只在产品名称里出现过）、挑法拿掉、这个名字不再摆，换一层重拼也不再摆；
- 合同上那一层 ERP 里没有、照 ERP 字典拼得回合同上的写法：当「新建这一层」摆好（大小写不分），拼不回原样的照旧等人挑；
- 认拼法参数：有一行手改过名字的层，不再把整个交集清空。
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.erp_api import catalog, new_layer, new_product, order_push  # noqa: E402
from bll.erp_api.session import ErpSession  # noqa: E402
from tests.erp_fake import COMPOSITES, URL, FakeErp, _gap, _glass  # noqa: E402

PROF = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&",
                "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01",
                                   "PackType": "不需包装", "MinMJ": 0.5, "Needinv": 1},
                "approve_until": "F"}}
WIP = "切割,磨边,钢化,中空,包装"
#: 合同上那一层（ERP 里哪个产品都没有，颜色「单银Low-E」字典里也没有：拼不回原样，等人挑）
CONTRACT = "12mm单银Low-E钢化+12A(结)+8mm超白钢化"
NO_TREATMENT_NAME = "12mm白玻钢化镀膜+12Ar(结)+12mm超白钢化"


def _session(fake: FakeErp) -> ErpSession:
    return ErpSession(URL, "2026017", "pw", transport=fake.transport())


def _add(fake: FakeErp, item_id: int, item_no: str, name: str, rows: list[dict]) -> None:
    fake.items.append({"ItemID": item_id, "ItemNo": item_no, "ItemName": name, "ItemFName": name, "FKind": "0403",
                       "KindName": "双钢中空", "PMJRate": 0.0, "JGDays": 0, "ZKType": "", "Placed": "T", "FMemo": ""})
    fake.item_lines[item_id] = [dict(r, ItemID=item_id, ItemTag=t, FLine=i + 1, FID=item_id * 10 + i)
                                for i, (r, t) in enumerate(zip(rows, ("A", "1", "B")))]


def _fake() -> FakeErp:
    fake = FakeErp(composites=True)
    # 两面膜面都挑了「无处理」的那一层：ERP 存的层名留着一个「无处理」，产品名里一个都没有
    _add(fake, 3101, "T12(C)--+12Ar(结)+T12(SC)-10", NO_TREATMENT_NAME,
         [_glass("T12(C)--", "12mm白玻无处理钢化镀膜", 12, "白玻", WIP), _gap("12Ar(结)", 12, "氩气(Ar)", "10mm"),
          _glass("T12(SC)", "12mm超白钢化", 12, "超白", WIP)])
    # 产品名被人手改过：名字里写「9mm神秘玻璃」，存的层是「9mm超白钢化」
    _add(fake, 3102, "T9(SC)+12A(结)+T8(SC)-10", "9mm神秘玻璃+12A(结)+8mm超白钢化",
         [_glass("T9(SC)", "9mm超白钢化", 9, "超白", WIP), _gap("12A(结)", 12, "空气(A)", "10mm"),
          _glass("T8(SC)", "8mm超白钢化", 8, "超白", WIP)])
    return fake


def _plan(fake, name, **kw):
    with _session(fake) as s:
        products = catalog.products(s, refresh=True)
        return new_product.plan_product(s, name, products, hj_values=new_product.hj_options(s), **kw), products


def _draft(name: str) -> dict:
    return {"customer": "嘉林建设集团有限公司", "customer_no": "", "project_name": "", "salesman": "翟某",
            "order_date": "2026-11-18", "delivery_date": "2026-11-25", "delivery_mode": "",
            "requirements": ["精磨四边。"],
            "items": [{"glass_no": "A-1", "product_config": name, "width_mm": "1000", "height_mm": "2000",
                       "qty": "1", "unit_price": "300"}]}


# ---------------------------------------------------------------- 「无处理」

def test_layer_key_ignores_no_treatment_like_erp_product_names_do():
    assert new_product.layer_key("12mm白玻无处理钢化镀膜") == new_product.layer_key("12mm白玻钢化镀膜")
    assert new_product.layer_name("12mm白玻无处理钢化镀膜") == "12mm白玻钢化镀膜"
    assert new_product.layer_key("12mm 白玻钢化") == new_product.layer_key("12MM白玻钢化")


def test_a_layer_listed_from_product_names_can_be_taken_even_when_its_stored_name_keeps_no_treatment():
    """用户截图那一单的样子：合同上那一层 ERP 里没有，下拉第一个是同厚度的「12mm白玻钢化镀膜」（产品名里的写法），挑了要拿得到。"""
    fake = _fake()
    draft, products = _plan(fake, CONTRACT)
    assert draft.missing == {0: "12mm单银Low-E钢化"}
    options = new_product.layer_options(products, draft.parts, 0)
    assert "12mm白玻钢化镀膜" in options[:3]                   # 同一个厚度的排前面；摆的是产品名里那一截
    assert "12mm白玻无处理钢化镀膜" not in options
    picked, _ = _plan(fake, CONTRACT, picks={0: "12mm白玻钢化镀膜"})
    assert picked.problems == []
    assert picked.layers[0]["CItemName"] == "12mm白玻无处理钢化镀膜" and picked.layers[0]["CItemNo"] == "T12(C)--"
    assert picked.chosen[0] == "12mm白玻钢化镀膜"
    assert picked.form["itemname"] == "12mm白玻钢化镀膜+12A(结)+8mm超白钢化"


# ---------------------------------------------------------------- 读不到的挑法

def test_a_listed_name_whose_layers_are_named_otherwise_is_said_dropped_and_not_listed_again(caplog):
    fake = _fake()
    with caplog.at_level(logging.WARNING, logger="bll.erp_api.new_product"):
        draft, products = _plan(fake, CONTRACT, picks={0: "9mm神秘玻璃"})
    assert draft.problems == ["第 1 层「9mm神秘玻璃」只在 ERP 的产品名称里出现过，读那几个产品存的层都不叫这个名字"]
    assert 0 not in draft.picks and draft.missing == {0: "12mm单银Low-E钢化"}
    assert draft.dead == {0: {new_product.layer_key("9mm神秘玻璃")}}
    assert "9mm神秘玻璃" in new_product.layer_options(products, draft.parts, 0)
    assert "9mm神秘玻璃" not in new_product.layer_options(products, draft.parts, 0, draft.dead[0])
    assert any("9mm神秘玻璃" in r.getMessage() and "9mm超白钢化" in r.getMessage() for r in caplog.records)


def test_a_dead_name_stays_off_the_list_when_another_layer_is_picked():
    fake = _fake()
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(CONTRACT), prof=PROF)
        order_push.plan_new_product(s, plan, 0, {0: "9mm神秘玻璃"})
        choices = order_push.layer_choices(plan, 0)
        assert choices[0]["pick"] == "" and "9mm神秘玻璃" not in choices[0]["options"]
        again = order_push.plan_new_product(s, plan, 0, {0: "12mm白玻钢化镀膜"})
        assert again.problems == [] and again.dead == {0: {new_product.layer_key("9mm神秘玻璃")}}
        assert "9mm神秘玻璃" not in order_push.layer_choices(plan, 0)[0]["options"]


# ---------------------------------------------------------------- 照合同上的写法自己拼

def test_a_missing_layer_the_dictionaries_spell_exactly_is_planned_as_a_new_layer():
    name = "15mm超白钢化+12A(结)+8mm超白钢化"
    draft, _ = _plan(_fake(), name)
    assert draft.problems == [] and draft.missing == {}
    assert draft.created == {0: "15mm超白钢化"} and isinstance(draft.picks[0], dict)
    assert (draft.picks[0]["ply"], draft.picks[0]["color"], draft.picks[0]["temper"]) == ("15mm", "超白", "钢化")
    assert draft.form["itemname"] == name and draft.layers[0]["CItemNo"] == "T15(SC)"
    assert draft.layers[0]["Wip"] == WIP                        # 工序跟样板同一位置那一层


def test_case_and_width_do_not_stop_a_layer_from_being_spelled():
    draft, _ = _plan(_fake(), "15mm超白双银LOW-E钢化+12A(结)+8mm超白钢化")
    assert draft.problems == [] and draft.created == {0: "15mm超白双银Low-e钢化"}


def test_a_layer_the_dictionaries_cannot_spell_exactly_waits_for_a_person():
    """「镀晶」字典里没有：照字典拼出来是「15mm超白钢化」，差两个字就不替人定，照旧空着等人挑。"""
    draft, _ = _plan(_fake(), "15mm超白钢化镀晶+12A(结)+8mm超白钢化")
    assert draft.missing == {0: "15mm超白钢化镀晶"} and draft.created == {} and 0 not in draft.picks


def test_the_push_window_shows_a_product_with_a_newly_spelled_layer_before_using_it():
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from ui.widgets.erp_push_dialog import ErpPushDialog

    name = "15mm超白钢化+12A(结)+8mm超白钢化"
    fake = _fake()
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft(name), prof=PROF)
        push = ErpPushDialog(plan, session=s)
        try:
            push._exec_layer_dialog = False                                        # noqa: SLF001
            assert not push._new_product(0)                                        # noqa: SLF001 - 开窗给人看，没直接用
            dlg = push.last_layer_dialog
            assert dlg is not None and dlg._ok.isEnabled() and dlg._name.text() == name   # noqa: SLF001
            assert not order_push.is_new_item(plan.lines[0]["item"])
            assert push.apply_new_product(0, dlg.picks())
            assert order_push.is_new_item(plan.lines[0]["item"]) and plan.problems() == []
            dlg.deleteLater()
        finally:
            push.deleteLater()


# ---------------------------------------------------------------- 拼法参数

def _rows() -> list[dict]:
    return [r for _p, rows in COMPOSITES for r in rows if r["LayType"] != "虚拟"]


def _dicts() -> new_layer.Dicts:
    with _session(FakeErp(composites=True)) as s:
        return new_layer.load(s, "0403")


def test_one_hand_renamed_layer_no_longer_empties_the_naming_rules():
    dicts = _dicts()
    odd = dict(_rows()[0], CItemName="8mm超白双银Low-e钢化（客户版）")      # 倒得回挑法，名字被人改过
    assert new_layer.rules([odd], dicts) == []                                 # 只有它一行：认不出就不建
    assert new_layer.rules(_rows() + [odd], dicts) == [("0", "0"), ("0", "1")]
    assert new_layer.rules(_rows()[:1] + [odd], dicts) == []                   # 一对一，不到过半：不替人定


def test_the_prefill_ignores_case_but_single_letter_codes_still_match_exactly():
    dicts = _dicts()
    got = new_layer.from_text("玻璃", "15mm超白双银LOW-E钢化", dicts)
    assert (got["ply"], got["color"], got["temper"]) == ("15mm", "超白双银Low-e", "钢化")
    hollow = new_layer.from_text("中空", "12ar暖边(结)", dicts)
    assert (hollow["ply"], hollow["gas"], hollow["spacer"], hollow["seal"]) == ("12mm", "氩气", "暖边", "结")
    assert new_layer.from_text("中空", "12AR(结)", dicts)["gas"] == "氩气"        # 不是只认得开头那个「A」（空气）
    assert new_layer.from_text("中空", "12A(结)", dicts)["gas"] == "空气"
