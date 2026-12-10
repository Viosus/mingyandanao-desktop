# -*- coding: utf-8 -*-
"""同一种玻璃，原文两处对钢化程度的说法不一样：先照图纸印、确认窗里问（2026-11-24 用户拍板「不一样就问」）。

比对组组9：图纸每一片写「HS8+1.9pvb+HS8高透（Low-E双银）+16A+TP15mm厚中空夹层超白玻璃」（HS 半钢化、TP 钢化），
聊天里报价写「8+1.9pvb+8双银高透+16A+15全超白钢化夹胶中空5米内570元一平方」（每一片钢化）。员工照聊天写了钢化，
程序照图纸写半钢化——哪一个对只有开单的人知道，所以不替人选：产品名称先照图纸印，确认窗里摆两种写法。
客户名是编的。
"""
from __future__ import annotations

from bll.formats import ai_form, temper_said
from bll.formats.ai_form import FormResult

DRAWN = "HS8+1.9pvb+HS8高透（Low-E双银）+16A+TP15mm厚中空夹层超白玻璃"
CHAT = ("8+1.9pvb+8双银高透+16A+15全超白钢化夹胶中空5米内570\n元一平方出厂 10+1.9pvb+10双银高透+16A+15全超白5-7米\n"
        "770元一平方。\n浩雨，做个合同，膜玻用安彩双银80，交期20天，30%定金，款清发货")
SOURCE = ("【第 2 份 / 共 3 份：大板玻璃-1.pdf】\n"
          "【程序从图纸上读出的每一片玻璃（程序按轮廓与尺寸标注读的，未经核对）】\n"
          "玻璃编号 | 数量 | 高 | 宽 | 形状 | 要注意的\nB-1 | 1 | 6890 | 1283 | 异形 | -\nB-4 | 1 | 2771 | 1350 | 矩形 | -\n\n"
          f"【第 1 页】\nB-1 B-4 {DRAWN} 玻璃配置1块 1块\n\n"
          f"【以下是图片 / 扫描页上的字】\n名称：某某建筑装饰工程有限公司\n{CHAT}\n")

AS_DRAWN = "8mm超白半钢化+1.9PVB+8mm超白高透（Low-E双银）半钢化+16A+15mm超白钢化"
AS_CHAT = "8mm超白钢化+1.9PVB+8mm超白高透（Low-E双银）钢化+16A+15mm超白钢化"
SIG = (8.0, 1.9, 8.0, 16.0, 15.0)


# ---------------------------------------------------------------- 原文里哪几处说到这一种玻璃

def test_both_places_are_found_and_the_drawing_is_told_apart() -> None:
    said = temper_said.statements(SOURCE, SIG)
    assert [(s.tempers, s.drawn) for s in said] == [(("半钢化", "半钢化", "钢化"), True), (("钢化", "钢化", "钢化"), False)]
    # 聊天那一处后面跟着的尺寸档与价钱不算在写法里
    assert said[1].text == "8+1.9pvb+8双银高透+16A+15全超白钢化夹胶中空"


def test_another_glass_and_a_place_that_states_no_temper_are_not_statements() -> None:
    # 10 厘的那一档是另一种玻璃；它也没写钢化程度
    assert temper_said.statements(SOURCE, (10.0, 1.9, 10.0, 16.0, 15.0)) == []
    assert temper_said.statements("6+12A+6 两片\n6钢+12A+6钢 三片", (6.0, 12.0, 6.0))[0].tempers == ("钢化", "钢化")
    assert len(temper_said.statements("6+12A+6 两片", (6.0, 12.0, 6.0))) == 0, "没写钢化程度的那一处不算说了"


def test_a_run_with_more_layers_is_about_another_glass() -> None:
    # 单片的「6mm半钢化」对不上「6钢+12A+6钢」里的头一片；「8夹胶-12Ar」这种用「-」接着下一层的也不算
    assert temper_said.statements("6钢+12A+6钢", (6.0,)) == []
    assert temper_said.statements("8钢化夹胶-12Ar-12钢化", (8.0,)) == []
    assert [s.text for s in temper_said.statements("15超白钢化4米以内130元一平方", (15.0,))] == ["15超白钢化"]
    # 前面带着别的字的那一串认不准是不是在说这一种，不算
    assert temper_said.statements("玻璃配置6钢+12A+6钢", (6.0, 12.0, 6.0)) == []


# ---------------------------------------------------------------- 换钢化程度：别的字一个不动

def test_only_the_temper_words_change() -> None:
    printed = "8mm超白半钢化+1.9PVB(透明)+8mm超白高透（Low-E双银）半钢化+16A(结)+15mm超白钢化"
    assert temper_said.retempered(printed, ("钢化", "钢化", "钢化")) == \
        "8mm超白钢化+1.9PVB(透明)+8mm超白高透（Low-E双银）钢化+16A(结)+15mm超白钢化"
    assert temper_said.retempered(printed, ("", "", "半钢化")) == \
        "8mm超白半钢化+1.9PVB(透明)+8mm超白高透（Low-E双银）半钢化+16A(结)+15mm超白半钢化"
    assert temper_said.retempered("6mm弯钢化+12A+6mm弯钢化", ("半钢化", "")) == "6mm弯半钢化+12A+6mm弯钢化"
    assert temper_said.retempered(printed, ("钢化", "钢化")) is None, "片数对不上不换"
    assert temper_said.retempered("6mm+12A+6mm", ("钢化", "钢化")) is None, "没写钢化程度的那一片程序不替它添"


# ---------------------------------------------------------------- 打不打架

def test_the_drawing_and_the_chat_disagree_and_the_drawing_prints_first() -> None:
    hit = temper_said.conflict_of(AS_DRAWN, SOURCE)
    assert hit is not None and hit.by_drawing
    assert hit.choices == (AS_DRAWN, AS_CHAT)
    assert [s.text for s in hit.said] == ["8+1.9pvb+8双银高透+16A+15全超白钢化夹胶中空"]


def test_a_name_taken_from_the_chat_is_switched_back_to_what_the_drawing_says() -> None:
    """模型照聊天填的那一遍：缺省照图纸印（「先照图纸印」），聊天那一种摆在下拉里。"""
    from_chat = "8mm超白钢化+1.9PVB+8mm超白双银高透钢化+16A+15mm超白钢化"
    hit = temper_said.conflict_of(from_chat, SOURCE)
    assert hit is not None and hit.by_drawing
    assert hit.choices == ("8mm超白半钢化+1.9PVB+8mm超白双银高透半钢化+16A+15mm超白钢化", from_chat)


def test_two_places_that_are_not_drawings_keep_what_was_printed() -> None:
    source = "【第 1 份 / 共 2 份：料单.xlsx】\n6半钢+12A+6半钢 | 1200 | 800\n【第 2 份 / 共 2 份：临时信息】\n6钢+12A+6钢 按这个做"
    hit = temper_said.conflict_of("6mm半钢化+12A+6mm半钢化", source)
    assert hit is not None and not hit.by_drawing
    assert hit.choices == ("6mm半钢化+12A+6mm半钢化", "6mm钢化+12A+6mm钢化")


def test_no_conflict_when_the_places_agree_or_one_did_not_say() -> None:
    assert temper_said.conflict_of(AS_DRAWN, SOURCE.replace("钢化夹胶中空", "夹胶中空")) is None
    assert temper_said.conflict_of("6mm钢化+12A+6mm钢化", "6钢+12A+6钢\n6+12A+6 共三片") is None
    assert temper_said.conflict_of("6mm+12A+6mm", "6钢+12A+6钢") is None, "印出来的没写钢化程度：不是两种说法"
    assert temper_said.conflict_of(AS_DRAWN, "") is None


def test_two_products_that_differ_only_in_temper_are_two_products() -> None:
    """这一单里同一串数的产品有两种（一种钢化、一种半钢化）：那是两种货，不问。"""
    source = "6钢+12A+6钢 | 1200 | 800 | 2\n6半钢+12A+6半钢 | 900 | 700 | 1"
    a, b = "6mm钢化+12A+6mm钢化", "6mm半钢化+12A+6mm半钢化"
    assert temper_said.conflict_of(a, source, siblings=[b]) is None
    assert temper_said.conflict_of(b, source, siblings=[a]) is None
    assert temper_said.conflict_of(a, source) is not None, "只有一种在明细里时才是两种说法"


# ---------------------------------------------------------------- 填表那一步：印哪一种、问什么、答了之后

def _built(config: str = DRAWN, source: str = SOURCE, **more):
    obj = {"customer": "某某建筑装饰工程有限公司", "requirements": "精磨四边。",
           "items": [{"product_config": config, "glass_no": "B-1/异形", "height_mm": 6890, "width_mm": 1283, "qty": 1,
                      "unit_price": None},
                     {"product_config": config, "glass_no": "B-4/矩形", "height_mm": 2771, "width_mm": 1350, "qty": 1,
                      "unit_price": 570}]}
    kwargs = dict(layout_key="contract_flat", blank_keys=[], needs_pickup=False, source_text=source, **more)
    out = FormResult()
    out.prebuild = {"obj": dict(obj), "kwargs": kwargs}
    ai_form._build(out, obj, **kwargs)                                                     # noqa: SLF001
    return out


def test_the_form_prints_the_drawing_and_asks_with_both_spellings() -> None:
    out = _built()
    assert [it["product_config"] for it in out.data["items"]] == [AS_DRAWN, AS_DRAWN]
    assert out.config_asks == [(ai_form.CONFIG_ASK + "0", "产品名称（B-1）", [AS_DRAWN, AS_CHAT])]
    assert any("两处说法不一样" in f and "先照图纸印的" in f for f in out.flags)


def test_the_confirm_window_offers_both_spellings() -> None:
    from bll.formats import any_export
    from bll.formats.excel_layouts import load_layout

    out = _built()
    plan = any_export.DocPlan(layout_key="contract_flat", title="加工承揽合同（不附明细）")
    plan.form, plan.ok = out, True
    asks = any_export._plan_asks(out, load_layout("contract_flat"))                        # noqa: SLF001
    assert (ai_form.CONFIG_ASK + "0", "产品名称（B-1）", "") in asks, "编辑框空着开：程序不替人选"


def test_the_spelling_a_person_picks_is_printed_and_not_switched_back() -> None:
    out = _built()
    _values, data = ai_form.rebuild(out, {ai_form.CONFIG_ASK + "0": AS_CHAT})
    assert [it["product_config"] for it in data["items"]] == [AS_CHAT, AS_CHAT]
    # 留空 = 照印出来的那一份
    assert ai_form.rebuild(out, {ai_form.CONFIG_ASK + "0": ""}) is None


def test_a_name_filled_from_the_chat_prints_the_drawing_by_default() -> None:
    out = _built("8+1.9pvb+8双银高透+16A+15全超白钢化夹胶中空")
    want = "8mm超白半钢化+1.9PVB+8mm超白双银高透半钢化+16A+15mm超白钢化"
    assert [it["product_config"] for it in out.data["items"]] == [want, want]
    assert out.config_asks[0][2] == [want, "8mm超白钢化+1.9PVB+8mm超白双银高透钢化+16A+15mm超白钢化"]


def test_a_plain_order_asks_nothing() -> None:
    out = _built("6钢+12A+6钢", "6钢+12A+6钢 | 1200 | 800 | 2\n精磨四边")
    assert out.config_asks == []
    assert not any("两处说法不一样" in f for f in out.flags)
    # 整份 PDF 直发：没有原文可比
    assert _built(DRAWN, "").config_asks == []


def test_one_outsourcing_order_split_out_of_several_is_not_asked() -> None:
    """比对组组2：两份委外单一起放、分开出两份合同，一份是「15mm超白(平钢)/3.04PVB/15mm超白(平钢)」、另一份是
    「15mm超白(半钢)/3.04PVB/15mm超白(半钢)」——同一串数、钢化程度不一样，是两份单子各自的玻璃，不是同一片的两种说法。
    分开出的那一份（`scoped`）看不出原文里另一处说的是不是它，不问、也不换。"""
    source = ("【第 1 份 / 共 2 份：委外单甲.xls】\n15mm超白(平钢)/3.04PVB/15mm超白(平钢) | 1200 | 800\n"
              "【第 2 份 / 共 2 份：委外单乙.xls】\n15mm超白(半钢)/3.04PVB/15mm超白(半钢) | 900 | 700\n")
    mine = "15mm超白钢化+3.04PVB+15mm超白钢化"          # 写法整理那一步已经把「(平钢)」写成了钢化
    out = _built(mine, source, scoped=True)
    assert out.config_asks == [] and not any("两处说法不一样" in f for f in out.flags)
    assert out.data["items"][0]["product_config"] == mine
    # 不是分开出的（只转了甲那一份的玻璃、原文里却另有半钢的说法）照问
    asked = _built(mine, source).config_asks
    assert asked and asked[0][2] == [mine, "15mm超白半钢化+3.04PVB+15mm超白半钢化"]
