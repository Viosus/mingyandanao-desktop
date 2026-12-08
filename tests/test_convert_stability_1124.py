# -*- coding: utf-8 -*-
"""整理页转单据：同一份原件几遍转出来不一样的那几格，由程序定（2026-11-24）。

用户：「整理功能里面有很多当下改了的错误，当下没出错，过一阵子又出错的情况。就比如对比组3，当时的识别是正常的，现在又不正常。
能否系统性排除问题。」把 11 月以来存档的 28 遍真跑逐格对着员工那份判了一遍，不稳的不是「后来坏了」，是这几格一直交给模型、
每一遍看运气。这里钉的是从此由程序定的五样（各自的病例写在各条用例里；整单的回放在 `tests/test_compare_replay.py`，
那一份要有比对组的单据才跑，这里的不要）：

1. 按个收的附加计费，个数只认原文写着的（`ai_form._vet_count_extras`）；
2. 镀膜是几银，只认原配置那一串自己写着的（`sheet_facts._drop_unsaid_silver`）；
3. 项目名称照文件名抄来的尾巴去掉、整个只是一个类别词的清掉（`form_check._check_project`）；
4. 一行比这种玻璃最高一档还长（报价里没有它这一档）：单价空着问人，模型填的哪一档都不采用（`ai_form._fill_tier_prices`）；
5. 截图抄出来的表同一行写着飞边的，编号接「/飞边」（`ai_form._mark_rows_from_grids`；2026-12-07 起记号一律用「/」）。
（表头一格里写着「宽*高」的由程序摆正那一样在 `tests/test_size_orient.py`。）
"""

from __future__ import annotations

import types

from bll.formats import ai_form, form_check, sheet_facts


# ---------------------------------------------------------------- 1. 木箱几个

def _box(**kw) -> dict:
    return {"name": "木箱", "qty": None, "unit": "个", "unit_price": "900", "amount": None, **kw}


def test_a_per_piece_fee_without_a_stated_count_is_asked_not_guessed() -> None:
    """比对组组2：委外单只写「附加费：木箱900元/个」。20 份产物里 16 份模型替人填了（金额直接写 900，或写成「木箱共计1个」），
    合计、定金跟着印了出来。"""
    text = "要素备注：我司验货合格后装箱\n附加费：木箱900元/个，与已下单玻璃一起送货"
    guessed_amount = [_box(amount="900")]
    ai_form._vet_count_extras({}, guessed_amount, text)  # noqa: SLF001
    assert guessed_amount == [_box()], "数量空着、金额填了：那是按 1 个算的，清掉"
    guessed_count = [_box(name="木箱共计1个", qty="1", amount="900")]
    ai_form._vet_count_extras({}, guessed_count, text)  # noqa: SLF001
    assert guessed_count == [_box()], "原文没写几个：数量、金额清掉，名字写回「木箱」"
    out = ai_form.FormResult()
    ai_form._extra_qty_asks(out, guessed_count)  # noqa: SLF001
    assert [(k, label) for k, label, _c in out.extra_asks] == [(f"{ai_form.EXTRA_ASK}0", "木箱数量（个）")]


def test_a_count_the_source_states_is_kept() -> None:
    for text in ("木箱2个，900元/个", "2个木箱，每个900元", "木箱共计2个 900元/个", "木箱×2 900元/个"):
        rows = [_box(qty="2", amount="1800")]
        ai_form._vet_count_extras({}, rows, text)  # noqa: SLF001
        assert rows == [_box(qty="2", amount="1800")], text
    assert not ai_form._count_said("木箱", 1, "木箱900元/个")  # noqa: SLF001
    assert not ai_form._count_said("木箱", 9, "木箱900元/个"), "价钱里的数字不是个数"  # noqa: SLF001


def test_a_unit_price_handed_back_as_an_amount_is_moved_to_its_cell() -> None:
    rows = [{"name": "木箱", "qty": None, "unit": "", "unit_price": None, "amount": "900"}]
    ai_form._vet_count_extras({}, rows, "附加费：木箱900元/个")  # noqa: SLF001
    assert rows == [_box()]


def test_lump_sums_frames_and_counts_from_the_drawing_are_left_alone() -> None:
    text = "运费1000元，副框45元/米，孔5元一个"
    freight = {"name": "运费", "qty": None, "unit": "", "unit_price": None, "amount": "1000"}
    frame = {"name": "副框", "qty": "38.17", "unit": "米", "unit_price": "45", "amount": None}
    holes = {"name": "成品打孔", "qty": 36, "unit": "个", "unit_price": 5, "amount": None}
    rows = [dict(freight), dict(frame), dict(holes)]
    ai_form._vet_count_extras({ai_form._DRAWING_COUNTS: [36, 8]}, rows, text)  # noqa: SLF001
    assert rows == [freight, frame, holes]
    # 没有图纸数出来的孔数时，「36 个」原文里没写就不认
    rows = [dict(holes)]
    ai_form._vet_count_extras({}, rows, text)  # noqa: SLF001
    assert rows[0]["qty"] is None


# ---------------------------------------------------------------- 2. 几银

def test_the_silver_count_enters_the_product_name_only_from_the_config_itself() -> None:
    """订单组1：配置是「8low*e+8夹胶-12Ar-12钢化夹胶中空」，另一句聊天说「用信义单银80」。10 遍里 2 遍模型把「单银」带进了
    产品名称，员工那份是「Low-e」；组9 的配置自己写着「双银」，员工也写「双银Low-E」。"""
    got, dropped = sheet_facts._drop_unsaid_silver("8mm单银Low-E钢化+2.28PVB+8mm钢化", "8low-e+8夹胶+12Ar+12钢化夹胶中空")  # noqa: SLF001
    assert (got, dropped) == ("8mmLow-E钢化+2.28PVB+8mm钢化", ["单银"])
    said = "HS8+1.9pvb+HS8高透（Low-E双银）+16A+TP15mm"
    assert sheet_facts._drop_unsaid_silver("8mm超白双银Low-E半钢化", said) == ("8mm超白双银Low-E半钢化", [])  # noqa: SLF001
    assert sheet_facts._drop_unsaid_silver("8mm无银Low-e钢化", "8超级节能膜钢") == ("8mm无银Low-e钢化", []), "无银是拍板过的写法"  # noqa: SLF001


def test_a_rewritten_config_loses_the_silver_count_the_source_config_never_had() -> None:
    src = "8low-e+8夹胶+12Ar+12钢化夹胶中空"
    rows = [{"product_config": src}]
    answer = [{"原文": src, "写成": "8mm单银Low-E钢化+2.28PVB+8mm钢化+12Ar+12mm钢化"}]
    _n, said = sheet_facts.apply_config_names(rows, answer, context=src + "\n用信义单银80，夹胶用2.28胶片")
    assert "单银" not in rows[0]["product_config"] and "Low-E" in rows[0]["product_config"]
    assert any("原配置里没写的「单银」去掉了" in s for s in said)


# ---------------------------------------------------------------- 3. 项目名称

def test_a_project_name_copied_from_a_file_name_loses_its_tail() -> None:
    """比对组组3 的文件叫「西安miumiu客供玻璃尺寸_20260919.pdf」，26 遍里项目名称出过四种写法。"""
    tails = form_check.DEFAULTS["project_tail_words"]
    trim = lambda s: form_check.trim_project_name(s, tails)  # noqa: E731
    assert trim("西安miumiu客供玻璃尺寸_20260919") == trim("西安miumiu客供玻璃尺寸") == trim("西安miumiu客供玻璃") == "西安miumiu"
    assert trim("某某项目客供") == "某某项目", "「客供」「客供玻璃」说的是玻璃由客户提供，不是工程名（同日拍板，照员工那份）"
    assert trim("丰台一区一层及汉威大厦二层西玻璃下单汇总") == "丰台一区一层及汉威大厦二层西玻璃"
    assert trim("大辛山水 2026.10.27") == "大辛山水"
    for kept in ("梅花酒店首层大玻璃", "武清区示范区", "哈弗旧忠路4S店", "世博园2026", "订单", "锦州项目"):
        assert trim(kept) == kept
    obj = {"project_name": "西安miumiu客供玻璃尺寸_20260919"}
    rep = form_check.verify(obj, "聊天：做个合同", cfg={})
    assert obj["project_name"] == "西安miumiu" and any("文件名带的" in f for f in rep.flags)


def test_a_project_name_that_is_only_a_category_word_is_cleared() -> None:
    """比对组组4 有一份文件叫「玻璃幕墙.xlsx」，15 遍里 1 遍被填成了项目名称；员工那份没有项目名称。"""
    obj = {"project_name": "玻璃幕墙"}
    rep = form_check.verify(obj, "玻璃幕墙 尺寸表", cfg={})
    assert obj["project_name"] is None and any("不是项目名" in f for f in rep.flags)
    obj = {"project_name": "青岛某某中心玻璃幕墙"}
    form_check.verify(obj, "青岛某某中心玻璃幕墙", cfg={})
    assert obj["project_name"] == "青岛某某中心玻璃幕墙", "带着工程名的不动"
    obj = {"project_name": "玻璃幕墙"}
    form_check.verify(obj, "玻璃幕墙", cfg={"verify": {"not_project_names": []}})
    assert obj["project_name"] == "玻璃幕墙", "词表听配置的"


# ---------------------------------------------------------------- 4. 落错档的价

G9_QUOTE = ("8+1.9pvb+8双银高透+16A+15全超白钢化夹胶中空5米内570\n元一平方出厂 10+1.9pvb+10双银高透+16A+15全超白5-7米\n"
            "770元一平方。")
G9_CONFIG = "8+1.9pvb+8双银高透+16A+15全超白钢化夹胶中空"


def _g9(no, long_edge, price) -> dict:
    return {"product_config": G9_CONFIG, "glass_no": no, "height_mm": str(long_edge), "width_mm": "1283", "qty": "1",
            "unit_price": price, "amount": "1"}


def test_a_piece_longer_than_every_tier_of_its_glass_is_asked_whatever_the_model_filled() -> None:
    """比对组组9：聊天「8+…5米内570 … 10+…5-7米770」，这一单全是 8 厘。报价里没有「8 厘、超过 5 米」这一档：
    2026-11-24 用户拍板「空着问人」——模型填 570（落错档，16 遍里出过 1 遍）、填 770（别种玻璃那一档，员工就是这么定的）都不采用，
    单价空着、确认窗里问一句。5 米以内的照旧由程序落 570。"""
    obj = {"items": [_g9("B-1", 6890, "570"), _g9("B-2", 6803, "770"), _g9("B-3", 6129, None), _g9("B-4", 2771, "570"),
                     _g9("B-5", 3438, None)]}
    out = ai_form.FormResult()
    ai_form._fill_tier_prices(out, obj, types.SimpleNamespace(text=G9_QUOTE))  # noqa: SLF001
    prices = {r["glass_no"]: r["unit_price"] for r in obj["items"]}
    assert prices["B-1"] is None and prices["B-2"] is None and prices["B-3"] is None
    assert obj["items"][0]["amount"] is None and obj["items"][1]["amount"] is None
    assert prices["B-4"] == "570" and float(prices["B-5"]) == 570.0
    assert [label for _k, label, _c in out.price_asks] == [f"单价（{G9_CONFIG}）"]
    assert any("单价空着" in f for f in out.flags)


def test_a_price_written_row_by_row_elsewhere_is_not_touched() -> None:
    """填的不是报价里哪一档的价（原文别处逐行写着的）照旧不动——那不是落档的事。"""
    obj = {"items": [_g9("B-1", 6890, "812"), _g9("B-4", 2771, "570")]}
    out = ai_form.FormResult()
    ai_form._fill_tier_prices(out, obj, types.SimpleNamespace(text=G9_QUOTE))  # noqa: SLF001
    assert [r["unit_price"] for r in obj["items"]] == ["812", "570"] and not out.price_asks


# ---------------------------------------------------------------- 5. 截图里的表认飞边

def test_the_fly_edge_mark_is_taken_from_a_transcribed_table_row() -> None:
    """比对组组7 的下料单是截图，抄成字是「DBL-03|9262|3230|1|29.92|右侧竖向单边飞边加涂黑（精磨边）|…」。原先只有程序读出来的表
    （Excel）才认，截图的全靠模型接「飞边」，12 遍里 2 遍没接。"""
    text = ("编号|宽|高|数量|面积|备注\nDBL-01|10402|3230|1|33.60|\nDBL-03|9262|3230|1|29.92|右侧竖向单边飞边加涂黑（精磨边）|80.56\n"
            "DBL-04|4050|3230|1|13.08|左侧竖向单边飞边加涂黑\nDBL-05|4050|3230|1|13.08|无飞边\n右侧竖向单边飞边加涂黑（精磨边）")
    obj = {"items": [{"glass_no": n} for n in ("DBL-01", "DBL-03", "DBL-04/飞边", "DBL-05", "DBL-06\nR1500")]}
    ai_form._mark_rows_from_grids(obj, types.SimpleNamespace(text=text, grids=[]))  # noqa: SLF001
    assert [r["glass_no"] for r in obj["items"]] == ["DBL-01", "DBL-03/飞边", "DBL-04/飞边", "DBL-05", "DBL-06\nR1500"]


def test_the_frame_mark_is_not_taken_from_transcribed_text() -> None:
    """副框那一样只从程序读出来的表里认：图纸清单的图名也常带「副框」两个字。"""
    text = "玻璃编号 | 数量 | 图号\nT-BL-01 | 1 | 副框粘接加工图三"
    obj = {"items": [{"glass_no": "T-BL-01"}]}
    ai_form._mark_rows_from_grids(obj, types.SimpleNamespace(text=text, grids=[]))  # noqa: SLF001
    assert obj["items"] == [{"glass_no": "T-BL-01"}]
    ai_form._mark_rows_from_grids(obj, types.SimpleNamespace(text="", grids=[("料单", [["T-BL-01", "副框粘接加工图三"]])]))  # noqa: SLF001
    assert obj["items"][0].get("_frame") is True


# ---------------------------------------------------------------- 6. 需方只是个简称，原文里从没单独当过一方的名字

G8_SOURCE = ("【第 1 份 / 共 6 份：1026友玻.xlsx】\n材料编号|规格型号\nN-BL-06|12+12Ar+12\n"
             "【以下是图片 / 扫描页上的字】\n锦绣前程某某\n对，超白片是室内片\n友玻的同事，你给也对一下图纸，看看\n"
             "【图纸信息（图纸已先按图纸规矩单独整理，来自 1 份图纸：261027友玻-大辛山水-玻璃及副框粘接加工图1.dwg）】\n"
             "- 未见图签内容：文件名中的「友玻」「大辛山水」不作为图签依据。\n【图纸信息到此为止】\n"
             "【第 6 份 / 共 6 份：临时信息】\n单价490元/平方米，含税含运费送济南")


def test_a_short_customer_that_never_stands_alone_in_the_source_is_cleared() -> None:
    """比对组组8：文件叫「1026友玻.xlsx」，聊天里还有一句「友玻的同事，你给也对一下图纸」，14 遍里 1 遍模型把「友玻」填成了需方
    （员工写的全称原件里没有）。2026-11-24 用户拍板：清掉，确认窗里问。"""
    obj = {"customer": "友玻", "project_name": "大辛山水"}
    rep = form_check.verify(obj, G8_SOURCE, cfg={})
    assert obj["customer"] is None and any("只是个简称" in f for f in rep.flags)
    assert obj["project_name"] == "大辛山水", "项目名称不归这一条"


def test_a_short_name_written_on_its_own_is_kept() -> None:
    """单独写着的不归这一条：聊天里报价后面跟着的人名就是需方（订单组1「…530不含税 不含运费。胡荣广」）。"""
    chat = "【第 1 份 / 共 2 份：底单1.png】\n用信义单银80，530不含税\n不含运费。胡荣广\n【第 2 份 / 共 2 份：胡荣广下单.png】\n一层客厅南"
    obj = {"customer": "胡荣广"}
    form_check.verify(obj, chat, cfg={})
    assert obj["customer"] == "胡荣广"
    said = form_check.named_only_in_passing
    words = form_check.DEFAULTS["entity_words"]
    assert not said("友玻", "需方：友玻\n1026友玻.xlsx", words), "标着需方写的那一处是单独写着的"
    assert not said("保定代丽", "350元一平方出厂。保定代丽 13800000000,7天。", words, 6)
    assert said("友玻", "给友玻做的那批\n1026友玻.xlsx", words)
    assert not said("友玻", "开票资料 名称：山东友玻节能玻璃有限公司\n1026友玻.xlsx", words), "原件里有带单位字样的全称：不是只有个简称"
    assert not said("友玻", "一个字都没提", words), "原文里没出现过的不归这一条"
    assert not said("山东友玻节能玻璃有限公司", "【第 1 份 / 共 1 份：山东友玻节能玻璃有限公司下单.xlsx】\n", words), "带着单位字样的全称不是简称"
    obj = {"customer": "友玻"}
    form_check.verify(obj, G8_SOURCE, cfg={"verify": {"short_customer_max_chars": 0}})
    assert obj["customer"] == "友玻", "0 = 不查"
