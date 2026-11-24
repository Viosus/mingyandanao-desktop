# -*- coding: utf-8 -*-
"""整理页转单据：同一份原件几遍转出来不一样的那几格，由程序定（2026-11-24）。

用户：「整理功能里面有很多当下改了的错误，当下没出错，过一阵子又出错的情况。就比如对比组3，当时的识别是正常的，现在又不正常。
能否系统性排除问题。」把 11 月以来存档的 28 遍真跑逐格对着员工那份判了一遍，不稳的不是「后来坏了」，是这几格一直交给模型、
每一遍看运气。这里钉的是从此由程序定的五样（各自的病例写在各条用例里；整单的回放在 `tests/test_compare_replay.py`，
那一份要有比对组的单据才跑，这里的不要）：

1. 按个收的附加计费，个数只认原文写着的（`ai_form._vet_count_extras`）；
2. 镀膜是几银，只认原配置那一串自己写着的（`sheet_facts._drop_unsaid_silver`）；
3. 项目名称照文件名抄来的尾巴去掉、整个只是一个类别词的清掉（`form_check._check_project`）；
4. 一行比这种玻璃最高一档还长、填的却是那几档里的价：清掉问人（`ai_form._fill_tier_prices`）；
5. 截图抄出来的表同一行写着飞边的，编号接「；飞边」（`ai_form._mark_rows_from_grids`）。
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
    assert trim("西安miumiu客供玻璃尺寸_20260919") == trim("西安miumiu客供玻璃尺寸") == "西安miumiu客供玻璃"
    assert trim("丰台一区一层及汉威大厦二层西玻璃下单汇总") == "丰台一区一层及汉威大厦二层西玻璃"
    assert trim("大辛山水 2026.10.27") == "大辛山水"
    for kept in ("梅花酒店首层大玻璃", "武清区示范区", "哈弗旧忠路4S店", "世博园2026", "订单", "锦州项目"):
        assert trim(kept) == kept
    obj = {"project_name": "西安miumiu客供玻璃尺寸_20260919"}
    rep = form_check.verify(obj, "聊天：做个合同", cfg={})
    assert obj["project_name"] == "西安miumiu客供玻璃" and any("文件名带的" in f for f in rep.flags)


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


def test_a_price_from_a_tier_the_piece_is_too_long_for_is_cleared_and_asked() -> None:
    """比对组组9：聊天「8+…5米内570 … 10+…5-7米770」。8 厘的片超过 5 米的（B-1 长 6890）该是多少是开单的人定的（员工写 770），
    程序不替人挑；可 16 遍里 1 遍模型填成「5 米内」的 570、照旧印了出来——这个价肯定不是它的。"""
    obj = {"items": [_g9("B-1", 6890, "570"), _g9("B-2", 6803, "770"), _g9("B-4", 2771, "570"), _g9("B-5", 3438, None)]}
    out = ai_form.FormResult()
    ai_form._fill_tier_prices(out, obj, types.SimpleNamespace(text=G9_QUOTE))  # noqa: SLF001
    prices = {r["glass_no"]: r["unit_price"] for r in obj["items"]}
    assert prices["B-1"] is None and obj["items"][0]["amount"] is None, "落错档的清掉"
    assert prices["B-2"] == "770", "模型填的别种玻璃那一档的价照旧不动（那是开单的人定的）"
    assert prices["B-4"] == "570" and float(prices["B-5"]) == 570.0
    assert [label for _k, label, _c in out.price_asks] == [f"单价（{G9_CONFIG}）"]
    assert any("单价空着" in f for f in out.flags)


def test_nothing_is_asked_when_every_long_piece_carries_another_price() -> None:
    obj = {"items": [_g9("B-1", 6890, "770"), _g9("B-4", 2771, "570")]}
    out = ai_form.FormResult()
    ai_form._fill_tier_prices(out, obj, types.SimpleNamespace(text=G9_QUOTE))  # noqa: SLF001
    assert [r["unit_price"] for r in obj["items"]] == ["770", "570"] and not out.price_asks


# ---------------------------------------------------------------- 5. 截图里的表认飞边

def test_the_fly_edge_mark_is_taken_from_a_transcribed_table_row() -> None:
    """比对组组7 的下料单是截图，抄成字是「DBL-03|9262|3230|1|29.92|右侧竖向单边飞边加涂黑（精磨边）|…」。原先只有程序读出来的表
    （Excel）才认，截图的全靠模型接「；飞边」，12 遍里 2 遍没接。"""
    text = ("编号|宽|高|数量|面积|备注\nDBL-01|10402|3230|1|33.60|\nDBL-03|9262|3230|1|29.92|右侧竖向单边飞边加涂黑（精磨边）|80.56\n"
            "DBL-04|4050|3230|1|13.08|左侧竖向单边飞边加涂黑\nDBL-05|4050|3230|1|13.08|无飞边\n右侧竖向单边飞边加涂黑（精磨边）")
    obj = {"items": [{"glass_no": n} for n in ("DBL-01", "DBL-03", "DBL-04；飞边", "DBL-05", "DBL-06\nR1500")]}
    ai_form._mark_rows_from_grids(obj, types.SimpleNamespace(text=text, grids=[]))  # noqa: SLF001
    assert [r["glass_no"] for r in obj["items"]] == ["DBL-01", "DBL-03；飞边", "DBL-04；飞边", "DBL-05", "DBL-06\nR1500"]


def test_the_frame_mark_is_not_taken_from_transcribed_text() -> None:
    """副框那一样只从程序读出来的表里认：图纸清单的图名也常带「副框」两个字。"""
    text = "玻璃编号 | 数量 | 图号\nT-BL-01 | 1 | 副框粘接加工图三"
    obj = {"items": [{"glass_no": "T-BL-01"}]}
    ai_form._mark_rows_from_grids(obj, types.SimpleNamespace(text=text, grids=[]))  # noqa: SLF001
    assert obj["items"] == [{"glass_no": "T-BL-01"}]
    ai_form._mark_rows_from_grids(obj, types.SimpleNamespace(text="", grids=[("料单", [["T-BL-01", "副框粘接加工图三"]])]))  # noqa: SLF001
    assert obj["items"][0].get("_frame") is True
