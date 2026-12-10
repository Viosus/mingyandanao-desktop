# -*- coding: utf-8 -*-
"""比对组组7（2026-10-23）：四张图（下料单截图 + 飞边详图 + 客户开票资料 + 手写单）→ 加工承揽合同，以员工开的那份为准。

真跑（qwen3.8-max 填表、qwen3.8-flash 看图，沙箱，十几遍）照出来的几处与改法：

- **产品名称每次都补不上 mm**：补 mm 原先全靠模型改写，而模型顺手多写了原件没有的「钢化」，整条改写被
  `_config_safe` 拒了、**照原文印**，mm 跟着一起丢（9 遍 9 遍）。现在程序写得准的那几样由程序写
  （`sheet_facts.canonical_config`）：补 mm、「（全超白）」写进每一片、本厂「AI 规矩」里「产品名称没写时」那两条
  程序规则配的钢化程度与胶片颜色（`program.config_defaults`，用户拍板：没写钢化程度的本厂缺省写钢化、胶片没写颜色的
  写透明；放规则库不放本厂资料——「换了一个厂规则换了但这个没法换了」）；模型的改写拿去和它比，过不了闸印的也是它；
- 飞边「涂黑」被写成「彩釉：低温边部彩釉见图纸；」：原件没写彩釉 / 烤漆 / 烤黑油的彩釉那一行程序拿掉；
- 「双面贴膜结构胶」整串写进中空那一行：贴膜是包装（别的包装都没提时代替「裸片」；2026-10-26 起跟别的包装一起写），结构胶留在中空；
- 中空那一行只写了名字的「铝条」、照抄的「16Ar」：程序按本厂缺省换成「折弯铝条」、写「充氩气」；原件没写铝条时
  补进「中空：」那一行，不另起「铝条：折弯铝条；」（员工写「中空：折弯铝条，黑色结构胶，充氩气；」）；
- 合同的面积、金额、合计、应结算货款写成 Excel 公式（员工的合同就是 `=MAX(B8*C8/1000000,0.5)*D8`），不足 0.5 ㎡
  按 0.5 ㎡ 计（程序算的数同一个口径），公式格存着算好的值（`bll/xlsx_cache`，手机预览不算公式）。
"""
from __future__ import annotations

import copy

import pytest

SRC = "15+2.28PVB+15+16Ar+15+2.28PVB+15（全超白）"
STAFF = "15mm超白钢化+2.28PVB(透明)+15mm超白钢化+16Ar(结)+15mm超白钢化+2.28PVB(透明)+15mm超白钢化"
HAND = "10402×3230=1\n1450元/m²\n含税含运费\n双面贴膜结构胶，\n四边精磨。"


# ---------------------------------------------------------------- 产品名称：程序写得准的那几样

def test_canonical_config_writes_what_the_staff_wrote():
    from bll.formats.sheet_facts import canonical_config, source_marks

    got, notes = canonical_config(SRC, HAND, temper="钢化", film_color="透明")
    got, _ = source_marks(got, HAND)
    assert got == STAFF
    assert any("钢化" in n for n in notes) and any("透明" in n for n in notes)


@pytest.mark.parametrize("src, ctx, temper, film, want", [
    # 没配本厂缺省：只补 mm、「全超白」写进每一片——mm 每次都在
    (SRC, "", "", "", "15mm超白+2.28PVB+15mm超白+16Ar+15mm超白+2.28PVB+15mm超白"),
    ("19厘超白", "", "钢化", "", "19mm超白"),                                          # 单片不是夹胶 / 中空：不补钢化
    ("15超白钢+18Ar暖边(结)+15超白钢", "", "钢化", "透明", "15mm超白钢化+18Ar暖边(结)+15mm超白钢化"),
    ("6+12A+6", "精磨四边不钢化", "钢化", "", "6mm+12A+6mm"),                          # 原件说了不钢化
    ("6C双银Low-E钢+12A+6", "", "钢化", "", "6C双银Low-E钢+12A+6"),                   # 有一片程序认不出：整串不动
    ("6Low-E+12A+6", "", "钢化", "", "6mmLow-E钢化+12A+6mm钢化"),
    ("6LOW-E钢+12A+6", "", "钢化", "", "6mmLOW-E钢化+12A+6mm"),                       # 有一片写了钢化程度：不补
    # 订单组1 那种连写：层与层之间的「-」写成「+」、玻璃那几项补 mm（2026-10-24 用户：产品名称一律「+」连成单数个项，
    # 单数项都要加 mm）；两片夹胶中间缺的那层胶片程序不补（厚度、种类不猜），交给模型的改写
    # 末尾「钢化夹胶中空」的钢化写进每一片、品种字样不另成一项（同一天）
    ("6low-e+6夹胶-12Ar-6钢化夹胶中空", "", "钢化", "透明", "6mmlow-e钢化+6mm夹胶钢化+12Ar+6mm钢化"),
    ("5G+24A+6G", "", "钢化", "", "5G+24A+6G"),                                        # 各家自己的记法：不动
    ("8超白+1.52PVB+8", "灰色PVB", "钢化", "透明", "8mm超白钢化+1.52PVB+8mm钢化"),       # 原件说了胶片颜色：不补透明
    ("10超白均质+12A+10超白", "", "钢化", "", "10mm超白钢化均质+12A+10mm超白钢化"),       # 钢化写在均质前面
    # 层与层之间的「/」写「+」（2026-11-14 用户拍板写死，`layer_text`）
    ("15mm超白(半钢)/3.04PVB/15mm超白(半钢)", "", "钢化", "透明", "15mm超白(半钢)+3.04PVB(透明)+15mm超白(半钢)"),
])
def test_canonical_config_cases(src, ctx, temper, film, want):
    from bll.formats.sheet_facts import canonical_config

    assert canonical_config(src, ctx, temper=temper, film_color=film)[0] == want
    again = canonical_config(want, ctx, temper=temper, film_color=film)[0]
    assert again == want, "写两遍和写一遍一样"


def test_a_rejected_rewrite_still_gets_the_mm():
    """真跑 9 遍 9 遍的那个病：模型多写了原件没有的钢化 → 整条不采用 → 原先照原文印，mm 丢了。"""
    from bll.formats.sheet_facts import apply_config_names

    model = "15mm超白钢化+2.28PVB+15mm超白钢化+16Ar(结)+15mm超白钢化+2.28PVB+15mm超白钢化"
    rows = [{"product_config": SRC}]
    n, said = apply_config_names(rows, [{"原文": SRC, "写成": model}], context=HAND,
                                 defaults={"temper": "", "film_color": ""})
    assert n == 0 and "改了钢化程度" in said[0]
    assert rows[0]["product_config"] == "15mm超白+2.28PVB+15mm超白+16Ar(结)+15mm超白+2.28PVB+15mm超白"
    # 本厂资料配了缺省钢化：模型那一份和程序写好的那一份对得上，收下；胶片颜色由程序补
    rows = [{"product_config": SRC}]
    n, said = apply_config_names(rows, [{"原文": SRC, "写成": model}], context=HAND,
                                 defaults={"temper": "钢化", "film_color": "透明"})
    assert n == 1 and rows[0]["product_config"] == STAFF
    assert any("按本厂缺省" in s for s in said)


@pytest.mark.parametrize("model", [
    "15mm超白+2.28PVB+15mm超白+16Ar(结)+15mm超白+2.28PVB+15mm超白",                       # 缺省交给程序补
    "15mm超白钢化+2.28PVB(透明)+15mm超白钢化+16Ar(结)+15mm超白钢化+2.28PVB(透明)+15mm超白钢化",  # 模型自己写了缺省
])
def test_the_factory_defaults_are_added_whether_or_not_the_model_wrote_them(model):
    """缺省是程序规则管的：规则 8 不再叫模型写，模型写不写都一样印，也不冒「改了钢化程度」这种假话。"""
    from bll.formats.sheet_facts import apply_config_names

    rows = [{"product_config": SRC}]
    n, said = apply_config_names(rows, [{"原文": SRC, "写成": model}], context=HAND,
                                 defaults={"temper": "钢化", "film_color": "透明"})
    assert n == 1 and rows[0]["product_config"] == STAFF
    assert not any("没采用" in s or "去掉了" in s for s in said), said


def test_parens_are_checked_against_the_original_not_the_program_defaults():
    """程序写好的那一份里的「钢化」是程序补的，模型往括号里添「钢化」照旧不收（那一截去掉）。"""
    from bll.formats.sheet_facts import apply_config_names

    rows = [{"product_config": "6超白钢"}]
    apply_config_names(rows, [{"原文": "6超白钢", "写成": "6mm超白钢化（钢化）"}], defaults={})
    assert rows[0]["product_config"] == "6mm超白钢化"


#: 锦绣前程那两条「产品名称没写时」程序规则（公司库里的 (编号, 类型, 参数)）
JX_CONFIG_RULES = [("rule:901", "config_default", {"part": "钢化程度", "value": "钢化"}),
                   ("rule:902", "config_default", {"part": "胶片颜色", "value": "透明"})]
#: 第三条（2026-10-25 用户：「当产品名称里面没有提到普白和超白的时候，行业默认是超白，“超白”写在mm后面」）
JX_GLASS_COLOR_RULE = [("rule:903", "config_default", {"part": "玻璃颜色", "value": "超白"})]


def test_the_build_step_writes_mm_even_when_the_wording_step_never_ran():
    from bll.formats import ai_form

    out = ai_form.FormResult()
    obj = {"items": [{"product_config": SRC, "glass_no": "DBL-01", "height_mm": "3230", "width_mm": "10402",
                      "qty": "1", "unit_price": "1450"}], "requirements": ""}
    ai_form._build(out, obj, "contract_flat", source_text=HAND, program_rules=JX_CONFIG_RULES)
    assert out.data["items"][0]["product_config"] == STAFF
    # 没有这两条程序规则的厂：mm 照补，钢化与胶片颜色照原件不补（一家厂的规矩不随程序发给别家）
    out = ai_form.FormResult()
    obj = {"items": [{"product_config": SRC, "glass_no": "DBL-01", "height_mm": "3230", "width_mm": "10402",
                      "qty": "1", "unit_price": "1450"}], "requirements": ""}
    ai_form._build(out, obj, "contract_flat", source_text=HAND)
    assert out.data["items"][0]["product_config"] ==         "15mm超白+2.28PVB+15mm超白+16Ar(结)+15mm超白+2.28PVB+15mm超白"


def test_config_defaults_come_from_the_factory_rules_not_the_program():
    """两样缺省是「AI 规矩」里的程序规则（每家厂自己看得见、改得了、关得掉），不是本厂资料、也不是代码缺省。"""
    from bll.rules import program

    # 「words」：「产品名称的本厂写法」那几条（2026-11-14，`program_more.config_words`），这几条规则里没有就是空列表
    none = {"temper": "", "film_color": "", "glass_color": "", "words": []}
    assert program.config_defaults([]) == none
    assert program.config_defaults(JX_CONFIG_RULES) == {"temper": "钢化", "film_color": "透明", "glass_color": "",
                                                         "words": []}
    assert program.config_defaults(JX_CONFIG_RULES + JX_GLASS_COLOR_RULE) == {
        "temper": "钢化", "film_color": "透明", "glass_color": "超白", "words": []}
    odd = [("rule:1", "config_default", {"part": "钢化程度", "value": "淬火"}),
           ("rule:2", "config_default", {"part": "胶片颜色", "value": "very clear"}),
           ("rule:3", "config_default", {"part": "原片", "value": "信义"}),
           ("rule:5", "config_default", {"part": "玻璃颜色", "value": "灰玻"}),
           ("rule:4", "when_missing", {"part": "钢化程度", "value": "钢化"})]
    assert program.config_defaults(odd) == none


@pytest.mark.parametrize("params, ok", [
    ({"part": "钢化程度", "value": "钢化"}, True),
    ({"part": "钢化程度", "value": "半钢化"}, True),
    ({"part": "胶片颜色", "value": "透明"}, True),
    ({"part": "钢化程度", "value": "淬火"}, False),
    ({"part": "胶片颜色", "value": "clear"}, False),
    ({"part": "胶片颜色", "value": "透明的那种"}, False),
    ({"part": "原片", "value": "信义"}, False),
    ({"part": "钢化程度"}, False),
    ({"part": "玻璃颜色", "value": "超白"}, True),
    ({"part": "玻璃颜色", "value": "白玻"}, True),
    ({"part": "玻璃颜色", "value": "灰玻"}, False),
    ({"part": "玻璃颜色"}, False),
])
def test_config_default_params_are_checked(params, ok):
    from bll.rules import program

    assert (not program.validate("config_default", params)) is ok


def test_config_default_rules_read_like_rules_and_leave_the_requirements_alone():
    from bll.rules import program

    title, body = program.render("config_default", {"part": "钢化程度", "value": "钢化"})
    assert "钢化" in title and "产品名称" in title and "钢化" in body
    title, body = program.render("config_default", {"part": "胶片颜色", "value": "透明"})
    assert "透明" in title and "(透明)" in body
    assert "原件没写时写「钢化」" in program.summary("config_default", {"part": "钢化程度", "value": "钢化"})
    # 加工要求那一栏它一个字不碰：`apply` 只执行 when_missing（1.5.0 的老程序也是一见别的类型就跳过）
    req = "磨边：精磨四边；"
    applied = program.apply(JX_CONFIG_RULES, req, HAND, [{"product_config": SRC}], "contract")
    assert applied.requirements == req and not applied.flags and not applied.asks


# ---------------------------------------------------------------- 玻璃颜色：没写普白 / 超白时默认超白（2026-10-25）
# 用户：「当产品名称里面没有提到普白和超白的时候，行业默认是超白，“超白”写在mm后面，这条规则优先级很高，不算瞎编而是查缺补漏」。
# 落成「产品名称没写时」的第三样 part（锦绣前程公司库里一条程序规则），由 `canonical_config` 写在每一片的「mm」后面。

SRC_PLAIN = "8Low-E+1.52PVB+8"
STAFF_PLAIN = "8mm超白Low-E钢化+1.52PVB(透明)+8mm超白钢化"


@pytest.mark.parametrize("src, ctx, want", [
    (SRC_PLAIN, "", STAFF_PLAIN),                                                  # 一片都没写颜色：每片 mm 后面写超白
    ("6+12A+6", "", "6mm超白钢化+12A+6mm超白钢化"),
    ("19厘", "", "19mm超白"),                                                      # 单片：颜色照补，钢化不补（不是夹胶 / 中空）
    ("10超白+12A+10", "", "10mm超白钢化+12A+10mm钢化"),                            # 有一片写了：一片都不补（另一片交给规则 8）
    ("6灰玻+12A+6", "", "6mm灰玻钢化+12A+6mm钢化"),                                # 写了别的颜色也算写了
    ("6+12A+6", "原片：普白", "6mm钢化+12A+6mm钢化"),                               # 原件说明说了普白：不补
    ("15+2.28PVB+15（全白玻）", "", "15mm白玻钢化+2.28PVB(透明)+15mm白玻钢化"),     # 末尾一次说了几片的颜色
    (SRC, HAND, STAFF.replace("+16Ar(结)", "+16Ar")),                              # 原件写了全超白：照它，不是缺省
])
def test_the_default_glass_colour_goes_right_after_mm(src, ctx, want):
    from bll.formats.sheet_facts import canonical_config

    got, notes = canonical_config(src, ctx, temper="钢化", film_color="透明", glass_color="超白")
    assert got == want
    assert canonical_config(want, ctx, temper="钢化", film_color="透明", glass_color="超白")[0] == want
    assert any("玻璃颜色原件没写" in n for n in notes) is ("超白" in want and "超白" not in src and "全" not in src)


def test_two_panes_said_at_the_end_count_as_written():
    """「15+瓷白+15双白玻夹胶」末尾的「双白玻」说的是两片的颜色：一片超白都不许补。"""
    from bll.formats.sheet_facts import canonical_config

    got, notes = canonical_config("15+瓷白+15双白玻夹胶", "", glass_color="超白")
    assert "超白" not in got and not notes


def test_without_the_rule_nothing_is_added():
    """别的厂没配这一条：mm 照补，颜色一个字不补（一家厂的缺省不随程序发给别家）。"""
    from bll.formats.sheet_facts import canonical_config

    assert canonical_config(SRC_PLAIN, "", temper="钢化", film_color="透明")[0] == "8mmLow-E钢化+1.52PVB(透明)+8mm钢化"


@pytest.mark.parametrize("model", [
    "8mmLow-E钢化+1.52PVB(透明)+8mm钢化",                   # 模型没写颜色：程序补
    STAFF_PLAIN,                                            # 模型照规则写了超白：和程序写好的那一份对得上，收下
    "8mm白玻Low-E钢化+1.52PVB(透明)+8mm白玻钢化",           # 模型写错成白玻：不采用，印程序写好的那一份
])
def test_the_default_glass_colour_is_printed_whatever_the_model_wrote(model):
    from bll.formats.sheet_facts import apply_config_names

    rows = [{"product_config": SRC_PLAIN}]
    apply_config_names(rows, [{"原文": SRC_PLAIN, "写成": model}], context="",
                       defaults={"temper": "钢化", "film_color": "透明", "glass_color": "超白"})
    assert rows[0]["product_config"] == STAFF_PLAIN
    # 没配这一条的厂：模型写的超白照旧是「原文里没有的颜色」，印出来没有它
    rows = [{"product_config": SRC_PLAIN}]
    apply_config_names(rows, [{"原文": SRC_PLAIN, "写成": model}], context="",
                       defaults={"temper": "钢化", "film_color": "透明"})
    assert "超白" not in rows[0]["product_config"]


def test_the_build_step_adds_the_default_glass_colour_from_the_factory_rule():
    from bll.formats import ai_form

    item = {"product_config": SRC_PLAIN, "glass_no": "A1", "height_mm": "2000", "width_mm": "1000", "qty": "2",
            "unit_price": "300"}
    out = ai_form.FormResult()
    ai_form._build(out, {"items": [dict(item)], "requirements": ""}, "contract_flat", source_text="",
                   program_rules=JX_CONFIG_RULES + JX_GLASS_COLOR_RULE)
    assert out.data["items"][0]["product_config"] == STAFF_PLAIN
    assert any("玻璃颜色原件没写" in f for f in out.flags)
    out = ai_form.FormResult()
    ai_form._build(out, {"items": [dict(item)], "requirements": ""}, "contract_flat", source_text="",
                   program_rules=JX_CONFIG_RULES)
    assert out.data["items"][0]["product_config"] == "8mmLow-E钢化+1.52PVB(透明)+8mm钢化"


def test_the_glass_colour_rule_reads_like_a_rule():
    from bll.rules import program

    title, body = program.render("config_default", {"part": "玻璃颜色", "value": "超白"})
    assert "超白" in title and "产品名称" in title and "mm" in body and "普白" in body
    assert "原件没写时写「超白」" in program.summary("config_default", {"part": "玻璃颜色", "value": "超白"})


def test_the_rule_assistant_can_draft_a_config_default_rule():
    from bll.rules import assistant

    page, bad = assistant.draft_page({"title": "x", "enforce": "program", "type": "config_default",
                                      "params": {"part": "胶片颜色", "value": "透明"},
                                      "feature": "format", "layout": "forms"})
    assert not bad and "透明" in page.title
    assert "config_default" in assistant.catalog()["type"]


# ---------------------------------------------------------------- 加工要求

def test_film_wrap_is_packaging():
    from bll.formats import wording_pass as w

    assert w.packaging_of("含税含运费\n双面贴膜结构胶，") == "双面贴膜"
    assert w.packaging_of("珍珠棉全密封箱，双面整版贴客供保护膜") == "双面贴膜+珍珠棉+木箱包装", \
        "2026-10-26 用户：所有贴膜的信息归到包装（原先有别的包装时贴膜不写）"
    assert w.packaging_of("不贴膜，裸片") == "裸片"
    assert w.packaging_of("没提包装") == "裸片"


@pytest.mark.parametrize("line, want", [
    ("中空：充氩气，双面贴膜结构胶；", "中空：充氩气，结构胶；"),
    ("中空：折弯铝条，黑色结构胶，16Ar；飞边见图纸，飞边涂黑；", "中空：折弯铝条，黑色结构胶，充氩气；飞边见图纸，飞边涂黑；"),
    ("中空：12A，黑色结构胶；", "中空：黑色结构胶；"),
    # 真跑三遍里一遍：模型自己写了「充氩气」又照抄了「16Ar」，换完只留一个
    ("中空：16Ar，黑色结构胶，充氩气；飞边见图纸，飞边涂黑；", "中空：充氩气，黑色结构胶；飞边见图纸，飞边涂黑；"),
])
def test_the_insulating_line_keeps_only_what_belongs_to_it(line, want):
    from bll.formats import wording_pass as w

    assert w._vet_line(line, "x", set())[0] == want


def test_painting_the_flying_edge_black_is_not_glazing():
    from bll.formats import wording_pass as w

    text, why = w._vet_line("彩釉：低温边部彩釉见图纸；", "右侧竖向单边飞边加涂黑（精磨边）", set())
    assert text == "" and "涂黑" in why
    assert w._vet_line("彩釉：低温边部彩釉见图纸；", "边部烤黑油", set())[0] == "彩釉：低温边部彩釉见图纸；"


R30 = ("rule:30", "when_missing", {"name": "铝条", "detect": ["铝条", "暖边", "间隔条", "铝框"], "value": "折弯铝条",
                                   "mode": "fill", "when": "insulated"})
R31 = ("rule:31", "when_missing", {"name": "结构胶", "detect": ["结构胶", "硅酮", "密封胶"], "value": "黑色结构胶",
                                   "mode": "fill", "when": "insulated"})
ITEMS = [{"product_config": STAFF}]


@pytest.mark.parametrize("req, src, want", [
    ("精磨四边。\n中空：充氩气，结构胶；", HAND, "中空：折弯铝条，黑色结构胶，充氩气；"),
    ("精磨四边。\n中空：铝条，黑色结构胶，充氩气；", HAND, "中空：折弯铝条，黑色结构胶，充氩气；"),
    ("中空：充氩气，黑色结构胶；飞边见图纸，飞边涂黑；", "结构胶", "中空：折弯铝条，黑色结构胶，充氩气；飞边见图纸，飞边涂黑；"),
    ("精磨四边。", "", "中空：折弯铝条，黑色结构胶；"),
])
def test_insulating_defaults_go_into_the_insulating_line(req, src, want):
    from bll.rules import program

    got = program.apply([R30, R31], req, src, ITEMS, "contract_flat").requirements
    assert want in got.splitlines() and "铝条：折弯铝条；" not in got


# ---------------------------------------------------------------- 面积按最低计费面积、写成公式

def test_small_pieces_are_billed_at_the_minimum_area_for_contracts():
    from bll.formats import price_fill

    rows = [{"height_mm": 300, "width_mm": 1000, "qty": 2, "area_m2": None, "unit_price": 100, "amount": None},
            {"height_mm": 300, "width_mm": 1000, "qty": 1, "area_m2": 0.3, "unit_price": 100, "amount": 30},
            {"height_mm": 300, "width_mm": 1000, "qty": 1, "area_m2": 0.3, "unit_price": 100, "amount": 45}]
    got = price_fill.fill_items(rows, [], min_area=0.5)
    assert (rows[0]["area_m2"], rows[0]["amount"]) == (1.0, 100.0)
    assert (rows[1]["area_m2"], rows[1]["amount"]) == (0.5, 50.0), "原件印的是实际面积：按计费面积重算"
    assert (rows[2]["area_m2"], rows[2]["amount"]) == (0.3, 45), "原件按别的口径写了金额：两格都不动"
    assert any("不足 0.5 ㎡" in s for s in got.said())
    plain = [{"height_mm": 300, "width_mm": 1000, "qty": 2, "area_m2": None, "unit_price": 100, "amount": None}]
    price_fill.fill_items(plain, [])
    assert plain[0]["area_m2"] == 0.6, "订单（不给最低计费面积）照旧按实际面积"


@pytest.fixture
def jx_min_area(monkeypatch):
    from bll import company

    prof = {"name": "锦绣前程玻璃有限责任公司", "statement": {"min_area_m2": 0.5}}
    monkeypatch.setattr(company, "load_company_config", lambda: copy.deepcopy(prof))


def _contract(tmp_path, items, *, deposit=10000.0):
    from bll import exports_contract_xls as cx

    total = round(sum(it["_amount_exact"] for it in items), 2)
    data = {"customer": "某某", "items": items, "total_qty": sum(it["qty"] for it in items),
            "total_area": round(sum(it["_area_exact"] for it in items), 4), "total_amount": total,
            "deposit": deposit}
    path, _missing, _note = cx.render_contract_flat_sheet(data, {"requirements": "精磨四边。"},
                                                          out_path=tmp_path / "合同.xlsx")
    return path, total


def test_the_contract_writes_the_staff_formulas_and_keeps_the_values(jx_min_area, tmp_path):
    from openpyxl import load_workbook

    from bll.formats import price_fill

    items = [{"product_config": STAFF, "glass_no": "DBL-01", "height_mm": 3230, "width_mm": 10402, "qty": 1,
              "area_m2": None, "unit_price": 1450, "amount": None},
             {"product_config": STAFF, "glass_no": "DBL-03；飞边", "height_mm": 300, "width_mm": 1000, "qty": 2,
              "area_m2": None, "unit_price": 1400, "amount": None}]
    price_fill.fill_items(items, [], min_area=0.5)
    path, total = _contract(tmp_path, items)
    ws = load_workbook(path).active
    found = {c.coordinate: c.value for row in ws.iter_rows() for c in row if isinstance(c.value, str)
             and c.value.startswith("=")}
    assert any(v.startswith("=MAX(B") and v.endswith(",0.5)*D" + k[1:]) for k, v in found.items())
    assert any(v.startswith("=SUM(G") for v in found.values()) and any(v.startswith("=SUM(E") for v in found.values())
    balance = [k for k, v in found.items() if v.startswith("=G") and "-C" in v]
    assert balance, found
    values = load_workbook(path, data_only=True).active
    assert round(values[balance[0]].value, 2) == round(total - 10000.0, 2), "公式格存着算好的值（手机预览照样有数）"
    for ref in found:
        assert isinstance(values[ref].value, float)


def test_a_printed_area_on_another_basis_stays_a_number(jx_min_area, tmp_path):
    from openpyxl import load_workbook

    items = [{"product_config": "A", "glass_no": "1", "height_mm": 300, "width_mm": 1000, "qty": 1,
              "area_m2": 0.3, "unit_price": 100, "amount": 45.0, "_area_exact": 0.3, "_amount_exact": 45.0}]
    path, _total = _contract(tmp_path, items, deposit=None)
    ws = load_workbook(path).active
    assert not any(isinstance(c.value, str) and c.value.startswith("=") for row in ws.iter_rows() for c in row), \
        "原件按别的口径写的面积与金额：不拿公式改掉原件的数，合计也不写 SUM"


def test_cached_values_go_only_into_formula_cells(tmp_path):
    from openpyxl import Workbook, load_workbook

    from bll.xlsx_cache import fill_cached_values

    wb = Workbook()
    ws = wb.active
    ws.title = "表"
    ws["A1"], ws["B1"], ws["C1"] = 2, "=A1*3", "字"
    path = tmp_path / "x.xlsx"
    wb.save(path)
    assert fill_cached_values(path, {"表": {"B1": 6.0, "C1": 1.0, "Z9": 1.0}, "没有这张表": {"A1": 1}}) == 1
    got = load_workbook(path, data_only=True)["表"]
    assert (got["A1"].value, got["B1"].value, got["C1"].value) == (2, 6.0, "字")
    assert load_workbook(path)["表"]["B1"].value == "=A1*3"
