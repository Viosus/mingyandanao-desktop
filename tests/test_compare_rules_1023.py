"""2026-10-23 把全部 AI 规则给千问过一遍之后，用户拍板的几处程序修补（「给我选项」那一轮）。

真跑十组比对组各两遍，查出来规则管不住、要程序拦的几样：

1. 图上量的外形：原文说了尺寸看图纸、而且差得少才照图纸（用户「差得少才照图纸」「原件说了看图纸才照图纸」）。
   组4 星创编号文字落进整面幕墙的框里，量出来 9372×12620，原先照它改了尺寸——差得多就不认这一个轮廓；
   B-XY-15 只差 44 毫米，员工照的是料单（原文一个字没提看图纸），所以没说就一律照料单
   （`dwg.yaml` features 段两格容差与 `size_from_drawing_words`）。
2. 改过的单子不回填旧定金：底单是改之前开出去的那份，合计那一行上印着的定金，合计与这一单对不上就不拿。
3. 提货：空着的「送货地址：」与「不含运费」不算说了送货；勾的哪一边原文就得说了那一边（落地前核对与写法整理同一份）；
   写法整理原先先去掉空白再认空标签，那次修补从没生效过（订单组1 两遍照旧写「送货」）。
4. 送货地点里带「够一车」「送货」的不是地点（派雅「交货地点 够一车送货」印成「送至够一车送货」）；
   模型那一行没写提货、也没有地点时，按第一遍交回的提货方式补「送货」「自提」。
5. 产品名称里膜系紧跟在钢化程度后面的挪到前面（烟台国晶「…半钢化双银Low-E」）；项目名称「天津工地」不是项目名。
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest


# ---------------------------------------------------------------- 1. 差得少才照图纸

def _fig(no, width, height, holes=0, clamps=0, qty=None, tag="", drawing=""):
    return SimpleNamespace(glass_no=no, width=width, height=height, holes=holes, clamps=clamps, qty=qty,
                           feature_tag=tag, drawing_no=drawing)


def _content(figs, text=""):
    return SimpleNamespace(parts=None, features=SimpleNamespace(figures=figs), text=text)


def _xy_obj():
    return {"items": [
        {"glass_no": "B-XY-15", "height_mm": 6879, "width_mm": 1009, "qty": 1, "area_m2": 6.94, "unit_price": 200,
         "amount": None},
        {"glass_no": "B-XY-01", "height_mm": 3000, "width_mm": 1200, "qty": 1, "area_m2": 3.6, "unit_price": 200,
         "amount": None},
    ], "extras": [], "total_area": 10.54, "total_amount": None}


def _xy_figs():
    return [_fig("B-XY-15", 965, 6835),                         # 差 44，在 3% / 100 以内
            _fig("B-XY-01", 9372, 12620, holes=4, tag="4孔")]   # 整面幕墙的框：差得多


def test_a_drawing_outline_far_from_the_row_is_not_taken():
    from bll.formats import ai_form

    obj = _xy_obj()
    out = ai_form.FormResult()
    ai_form._apply_drawing_features(out, obj, _content(_xy_figs(), text="尺寸以图纸为准"))   # noqa: SLF001
    first, second = obj["items"]
    assert (first["height_mm"], first["width_mm"]) == (6835, 965), "原文说了看图纸、差得少：照图纸"
    assert (second["height_mm"], second["width_mm"], second["area_m2"]) == (3000, 1200, 3.6)
    assert second["glass_no"] == "B-XY-01", "差得多的那个轮廓数出来的孔不接在编号后面"
    assert obj["extras"] == [], "它的孔也不算进附加计费"
    said = "；".join(out.flags)
    assert "B-XY-01 图纸 12620×9372、料单 3000×1200" in said and "照料单" in said


def test_without_the_source_saying_so_the_list_size_stays():
    """组4 星创：原文一个字没提看图纸，员工 B-XY-15 照的是料单 1009×6879（合计 30481.96 就是这么来的）。"""
    from bll.formats import ai_form

    obj = _xy_obj()
    obj["items"][0]["glass_no"] = "B-XY-15"
    figs = [_fig("B-XY-15", 965, 6835, holes=2, tag="2孔")]
    out = ai_form.FormResult()
    ai_form._apply_drawing_features(out, obj, _content(figs, text="厚度以订货明细为准"))   # noqa: SLF001
    first = obj["items"][0]
    assert (first["height_mm"], first["width_mm"], first["area_m2"]) == (6879, 1009, 6.94)
    assert first["glass_no"] == "B-XY-15/2孔", "差得少的轮廓照旧认，孔照图纸数"
    assert obj["total_area"] == 10.54, "尺寸没改，合计照旧采信"
    said = "；".join(out.flags)
    assert "这几片图纸上量的与料单不一样，原文没说尺寸看图纸，照料单：B-XY-15" in said


def test_the_size_tolerance_and_the_words_come_from_dwg_yaml(monkeypatch):
    from bll.dwg import features

    p = features.load_params()
    assert p["size_tolerance_mm"] == 100.0 and p["size_tolerance_ratio"] == 0.03
    assert "看cad图纸尺寸" in p["size_from_drawing_words"] and "以图纸为准" in p["size_from_drawing_words"]
    monkeypatch.setattr(features, "load_params", lambda: {"size_tolerance_mm": 10, "size_tolerance_ratio": 0,
                                                          "size_from_drawing_words": ["照大样"]})
    from bll.formats import ai_form

    def run(text):
        obj = {"items": [{"glass_no": "py-4", "height_mm": 4265, "width_mm": 1300, "qty": 1, "area_m2": None,
                          "unit_price": None, "amount": None}], "extras": []}
        ai_form._apply_drawing_features(ai_form.FormResult(), obj, _content([_fig("py-4", 1300, 4268)], text=text))  # noqa: SLF001
        return obj["items"][0]["height_mm"]

    assert run("尺寸 照 大样") == 4268, "词表里的话（去掉空白）说了，差 3 毫米在 10 以内：照图纸"
    assert run("以图纸为准") == 4265, "词表换掉之后原先那几句不算"
    obj = {"items": [{"glass_no": "py-4", "height_mm": 4265, "width_mm": 1300, "qty": 1, "area_m2": None,
                      "unit_price": None, "amount": None}], "extras": []}
    ai_form._apply_drawing_features(ai_form.FormResult(), obj, _content([_fig("py-4", 1300, 4245)], text="照大样"))  # noqa: SLF001
    assert obj["items"][0]["height_mm"] == 4265, "容差收到 10 毫米时差 20 的不照图纸"


# ---------------------------------------------------------------- 2. 改过的单子不回填旧定金

_OLD_SHEET = "精磨底边，异形边粗磨；\n合计金额：38551.40 | 预付定金：15000.00 | 应付余额：23551.40\n成品质量符合国标"


def _rows(total):
    return [{"area_m2": 1.0, "unit_price": total, "amount": None}]


def test_a_deposit_on_an_old_sheets_total_line_is_not_taken_when_the_total_differs():
    from bll.formats import ai_form

    got, said = ai_form._deposit_in_source(_OLD_SHEET, _rows(30481.96))      # noqa: SLF001
    assert got is None and said == ""
    got, _ = ai_form._deposit_in_source(_OLD_SHEET, _rows(38551.40))         # noqa: SLF001
    assert got == 15000.0, "合计对得上的就是这一单的定金，照旧拿"
    got, _ = ai_form._deposit_in_source(_OLD_SHEET, [{"area_m2": None, "unit_price": None}])   # noqa: SLF001
    assert got is None, "这一单的合计算不出来，那一行上的定金也不拿"


def test_a_deposit_said_outside_a_total_line_is_still_taken():
    from bll.formats import ai_form

    got, said = ai_form._deposit_in_source("定金4万，工期20天", _rows(1.0))  # noqa: SLF001
    assert got == 40000.0 and "定金" in said


def test_build_does_not_backfill_the_old_deposit():
    from bll.formats import ai_form

    out = ai_form.FormResult()
    obj = {"items": [{"product_config": "10mm钢化", "glass_no": "1", "height_mm": 1000, "width_mm": 1000, "qty": 1,
                      "unit_price": 200}], "deposit": None}
    ai_form._build(out, obj, "contract", [], source_text=_OLD_SHEET)          # noqa: SLF001
    assert not out.data.get("deposit") and "预付定金按它填" not in "；".join(out.flags)


# ---------------------------------------------------------------- 3. 提货那道闸

@pytest.mark.parametrize("source, mode, kept", [
    ("送货地址：\n530不含税 / 不含运费。胡荣广", "乙方送货", False),     # 只有空标签与不含运费
    ("送货地址：天津西青", "乙方送货", True),
    ("含税含运，木箱", "代办运输", True),
    ("送到工地，530元", "甲方自提", False),                              # 说反了
    ("15超白钢化370元一平方含税出厂价", "代办运输", False),
    ("15超白钢化370元一平方含税出厂价", "自提", True),
    ("木箱包装，工厂装柜", "自提", True),
    ("19mm超白钢化，精磨边", "代办运输", False),
])
def test_the_delivery_gate_wants_the_source_to_say_that_side(source, mode, kept):
    from bll.formats import form_check

    obj = {"delivery_mode": mode}
    rep = form_check.VerifyReport()
    form_check._check_delivery(obj, source, rep)                               # noqa: SLF001
    assert (obj["delivery_mode"] == mode) is kept, rep.flags


def test_a_tick_on_the_wrong_side_says_it_does_not_match():
    from bll.formats import form_check

    rep = form_check.VerifyReport()
    form_check._check_delivery({"delivery_mode": "甲方自提"}, "送到工地", rep)  # noqa: SLF001
    assert rep.flags == ["提货方式「甲方自提」与原文说的对不上，不采信——合同上两个框都空着"]


def test_ships_said_reads_the_lines_as_they_are():
    from bll.formats.form_check import pickup_said, ships_said

    assert not ships_said("送货地址：\n电话：13800000000")
    assert not ships_said("送货地址： | 联系人：")
    assert not ships_said("单价不含运输")
    assert ships_said("送货地址：天津")
    assert pickup_said("350元一平方出厂") and not pickup_said("出厂日期 10.20")


def test_the_shipped_delivery_rule_says_the_empty_label_is_not_shipping():
    from pathlib import Path

    text = (Path(__file__).resolve().parents[1] / "config" / "prompt_knowledge_rules.md").read_text(encoding="utf-8")
    section = text.split("## fmt-delivery-mode", 1)[1].split("\n## ", 1)[0]
    assert "送货地址：" in section and "不含运费" in section and "不算说了送货" in section


# ---------------------------------------------------------------- 3/4. 写法整理那一行

def test_pack_line_reads_the_empty_address_label_on_the_raw_source():
    from bll.formats import wording_pass

    src = "送货地址：\n报价：530不含税 / 不含运费。双面贴保护膜"
    new, _ = wording_pass.pack_line(["双面贴膜，送货。"], src)
    assert new == "双面贴膜。", "空着的「送货地址：」与「不含运费」不是送货"


def test_a_not_a_place_delivery_spot_is_not_printed():
    from bll.formats import wording_pass

    src = "交货地点 够一车送货\n珍珠棉木箱包装"
    new, _ = wording_pass.pack_line(["珍珠棉+木箱，送货。"], src, place="够一车送货")
    assert new == "珍珠棉+木箱包装，送货。"
    new, _ = wording_pass.pack_line(["珍珠棉+木箱，送至够一车送货。"], src)
    assert "够一车" not in new
    assert wording_pass.not_a_place("够一车送货") and not wording_pass.not_a_place("佛山市")


@pytest.mark.parametrize("source, mode, want", [
    ("含税含运费，木箱包装", "代办运输", "木箱包装，送货。"),
    ("含税含运费，木箱包装", "", "木箱包装。"),                  # 没勾就不补
    ("出厂价，木箱", "甲方自提", "木箱包装，自提。"),
    ("工厂装柜，木箱", "甲方自提", "木箱包装，工厂装柜。"),
    ("木箱，530不含运费", "乙方送货", "木箱包装。"),             # 原文没说那一边：不补
])
def test_pack_line_fills_the_delivery_from_the_first_pass_mode(source, mode, want):
    from bll.formats import wording_pass

    new, _ = wording_pass.pack_line(["木箱。"], source, mode=mode)
    assert new == want


def test_the_vet_lines_call_site_passes_the_mode():
    import inspect

    from bll.formats import wording_pass

    text = inspect.getsource(wording_pass)
    assert 'mode=str(obj.get("delivery_mode") or "")' in text


# ---------------------------------------------------------------- 5. 产品名称字序、工地不是项目名

@pytest.mark.parametrize("config, want", [
    ("8mm超白半钢化双银Low-E+12Ar+8mm超白半钢化无银Low-e", "8mm超白双银Low-E半钢化+12Ar+8mm超白无银Low-e半钢化"),
    ("8mm超白弯半钢化无银Low-e", "8mm超白无银Low-e弯半钢化"),
    ("8mm超白双银Low-E钢化+12Ar+8mm超白钢化", "8mm超白双银Low-E钢化+12Ar+8mm超白钢化"),
    # 膜系号不写进产品名称（2026-11-14 用户拍板写死，`sheet_facts._strip_name_extras`）
    ("8钢化(超白双银XDTN0080Low-E)+12Ar+8超白钢化", "8mm钢化(超白双银Low-E)+12Ar+8mm超白钢化"),
])
def test_a_coating_after_the_temper_moves_before_it(config, want):
    from bll.formats.sheet_facts import canonical_config

    assert canonical_config(config)[0] == want


def test_an_accepted_rewrite_gets_the_coating_order_too():
    from bll.formats import sheet_facts

    src = "8钢化(超白双银XDTN0080Low-E)+12Ar+8超白无银( 超级节能膜)钢化中空玻璃"
    rows = [{"product_config": src}]
    ctx = "LOW-E为信义XDTN0080,超级节能膜为信义无银玻璃"
    sheet_facts.apply_config_names(rows, [{"原文": src, "写成": "8mm超白钢化双银Low-E+12Ar+8mm超白钢化无银Low-e"}],
                                   context=ctx, defaults={})
    assert rows[0]["product_config"] == "8mm超白双银Low-E钢化+12Ar+8mm超白无银Low-e钢化"


@pytest.mark.parametrize("source", ["19超白钢化\n精磨边\n天津工地\n", ""])
def test_a_worksite_is_not_a_project_name(source):
    from bll.formats import form_check

    obj = {"project_name": "天津工地"}
    rep = form_check.verify(obj, source, layout_key="contract")
    assert obj["project_name"] is None
    assert "项目名称「天津工地」说的是送到哪儿，不是项目名，这一格空着了" in rep.flags
    keep = {"project_name": "西安miumiu"}
    form_check.verify(keep, source, layout_key="contract")
    assert keep["project_name"] == "西安miumiu"


def test_not_project_suffixes_is_read_from_formats_yaml():
    from bll.formats import form_check

    assert form_check.load_params({"verify": {"not_project_suffixes": ["工地", "现场"]}})["not_project_suffixes"] \
        == ["工地", "现场"]
    assert form_check.load_params({})["not_project_suffixes"] == ["工地"]
