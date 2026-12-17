"""产品名称一律「+」连成单数个项，单数项（玻璃）都要加 mm（2026-10-24，`bll/formats/sheet_facts.py`）。

用户：「应该说所有产品名的格式都是...+...+...，一定是单数个项的相加，所有单数项都要加mm，比如第一项第三项第五项」。
起因是比对组订单组1：聊天截图上的产品名称「8low*e+8夹胶-12Ar-12钢化夹胶中空」，员工合同写
「8mm超白Low-e钢化+2.28PVB+8mm超白钢化+12Ar暖边+12mm超白钢化」；原先程序认不出「-」连着写的那一串、整串照原样印，
模型补了胶片层的改写又被那道闸当成「改了数字」拒掉。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from tests.every_row import every_row

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SRC = "8low*e+8夹胶-12Ar-12钢化夹胶中空"
CTX = ("产品名称：8low*e+8夹胶-12Ar-12钢化夹胶中空\n"
       "加工要求和|暖边条 Lowe台玻80 充氩气 双面膜 夹胶用2.28胶片 夹胶室外（被涂黑）\n用信义单银80，不用台玻的。")


@every_row("src, want", [
    (SRC, "8low-e+8夹胶+12Ar+12钢化夹胶中空"),
    ("6-12A-6", "6+12A+6"),
    ("6钢化 - 12A - 6钢化", "6钢化+12A+6钢化"),
    ("6C双银Low-E钢-12A-6C钢", "6C双银Low-E钢+12A+6C钢"),
    ("8超白Low-E-12A-8", "8超白Low-E+12A+8"),
    # 不是层与层之间的「-」：膜系号、括号里的、「Low-E」本身
    ("QDE11-58", "QDE11-58"),
    ("8超白XETN-0080钢化+12A+8", "8超白XETN-0080钢化+12A+8"),
    ("钢化(双银QDE11-58Low-E)", "钢化(双银QDE11-58Low-E)"),
    ("6(钢化-12A)+6", "6(钢化-12A)+6"),
    ("6Low-E+12A+6", "6Low-E+12A+6"),
    ("2957*2655", "2957*2655"),
])
def test_layers_are_joined_with_plus(src, want):
    from bll.formats.sheet_facts import layer_text

    assert layer_text(src) == want


@every_row("src, want", [
    # 末尾「钢化夹胶中空」：钢化写进每一片、品种字样不另成一项（员工三片都写钢化）；两片夹胶中间缺的胶片程序不补
    (SRC, "8mmlow-e钢化+8mm夹胶钢化+12Ar+12mm钢化"),
    ("6+12A+6钢化中空", "6mm钢化+12A+6mm钢化"),
    ("8low-e+8夹胶-12Ar-12钢化夹中空", "8mmlow-e钢化+8mm夹胶钢化+12Ar+12mm钢化"),   # 抄字少了「胶」：「夹中空」同「夹胶中空」
    ("8+1.52PVB+8半钢化夹胶", "8mm半钢化+1.52PVB+8mm半钢化"),
    ("10超白均质+12A+10超白钢化中空", "10mm超白钢化均质+12A+10mm超白钢化"),
    # 最后一片后面的「双白玻」= 两片都是白玻，写进每一片（2026-11-05 比对组组11 起程序写；原先整截不动、交给模型）；
    # 只写了颜色的「瓷白」那一层胶片怎么写是本厂的写法，程序不动
    ("15+瓷白+15双白玻夹胶", "15mm白玻+瓷白+15mm白玻"),
    ("6-12A-6", "6mm+12A+6mm"),
    ("15+2.28PVB+15+16Ar+15+2.28PVB+15", "15mm+2.28PVB+15mm+16Ar+15mm+2.28PVB+15mm"),
])
def test_every_glass_item_gets_mm(src, want):
    """第 1、3、5…项是玻璃、补 mm；第 2、4…项是胶片或中空层、不补。两片夹胶中间缺的那层胶片程序不补。"""
    from bll.formats.sheet_facts import canonical_config

    got = canonical_config(src, "")[0]
    assert got == want
    items = got.split("+")
    if len(items) % 2:
        assert all("mm" in x for x in items[0::2]) and not any("mm" in x for x in items[1::2])


@every_row("dst, why", [
    # 员工那种写法（不带原件里没有的「超白」）：补了原件写了厚度的那层胶片，钢化照末尾「钢化夹胶中空」写进每一片，
    # 暖边取自原件说明「暖边条」
    ("8mm单银Low-E钢化+2.28PVB(透明)+8mm钢化+12Ar暖边+12mm钢化", ""),
    ("8mmLow-e钢化+2.28PVB+8mm钢化+12Ar暖边+12mm钢化", ""),
    # 真跑里模型交回过的：把末尾「12钢化夹胶中空」当成又一组夹胶，多了一片 12
    ("8mm单银Low-E钢化+2.28PVB(透明)+8mm钢化+12Ar+12mm钢化+2.28PVB(透明)+12mm钢化", "改了数字"),
    ("8mmLow-e钢化+1.52PVB+8mm钢化+12Ar暖边+12mm钢化", "改了数字"),          # 胶片厚度原件写的是 2.28
    ("8mmLow-e半钢化+2.28PVB+8mm钢化+12Ar暖边+12mm钢化", "改了钢化程度"),
    ("8mmLow-e+2.28PVB+8mm+12Ar暖边+12mm", "改了钢化程度"),                  # 「钢化」整个丢了
    ("8mm超白Low-e钢化+2.28PVB+8mm超白钢化+12Ar暖边+12mm超白钢化", "添了原文里没有的玻璃颜色"),
])
def test_the_gate_takes_the_film_layer_the_original_states(dst, why):
    from bll.formats.sheet_facts import _config_safe, canonical_config

    base = canonical_config(SRC, CTX)[0]
    assert _config_safe(base, dst, CTX, original=SRC) == why


def test_a_film_layer_without_a_stated_thickness_is_not_taken():
    from bll.formats.sheet_facts import _config_safe, canonical_config

    ctx = CTX.replace("夹胶用2.28胶片", "夹胶")
    base = canonical_config(SRC, ctx)[0]
    assert _config_safe(base, "8mmLow-e钢化+2.28PVB+8mm钢化+12Ar+12mm钢化", ctx, original=SRC) == "改了数字"
    # 原件没写暖边，不许添
    assert _config_safe(base, "8mmLow-e钢化+2.28PVB+8mm钢化+12Ar暖边+12mm钢化", CTX.replace("暖边条", ""),
                        original=SRC) == "改了弯、均质、间隔条这类工艺"


def test_a_tempered_category_at_the_end_covers_every_pane():
    """「6+12A+6钢化中空」：钢化说的是每一片。"""
    from bll.formats.sheet_facts import _config_safe

    assert _config_safe("6mm+12A+6mm钢化中空", "6mm钢化+12A+6mm钢化", "") == ""
    assert _config_safe("6mm+12A+6mm钢化中空", "6mm半钢化+12A+6mm钢化", "") == "改了钢化程度"


def test_the_rewrite_lands_on_the_row():
    from bll.formats.sheet_facts import apply_config_names

    want = "8mmLow-E钢化+2.28PVB+8mm钢化+12Ar暖边+12mm钢化"
    for dst in ("8mmLow-E钢化+2.28PVB+8mm钢化+12Ar暖边+12mm钢化",
                # 真跑里千问交回的：钢化只写在最后一片、暖边没写——钢化按末尾品种字样写进每一片，暖边按原件说明补
                "8mmLow-E+2.28PVB+8mm+12Ar+12mm钢化"):
        rows = [{"product_config": SRC}]
        n, said = apply_config_names(rows, [{"原文": SRC, "写成": dst}], context=CTX, defaults={})
        assert n == 1 and rows[0]["product_config"] == want, said
    rows = [{"product_config": SRC}]
    n, said = apply_config_names(rows, [{"原文": SRC, "写成": want}], context=CTX,
                                 defaults={"temper": "钢化", "film_color": "透明"})
    assert rows[0]["product_config"] == "8mmLow-E钢化+2.28PVB(透明)+8mm钢化+12Ar暖边+12mm钢化", said
    rows = [{"product_config": SRC}]
    bad = "8mm单银Low-E钢化+2.28PVB(透明)+8mm钢化+12Ar+12mm钢化+2.28PVB(透明)+12mm钢化"
    n, said = apply_config_names(rows, [{"原文": SRC, "写成": bad}], context=CTX, defaults={})
    assert n == 0 and rows[0]["product_config"] == "8mmlow-e钢化+8mm夹胶钢化+12Ar暖边+12mm钢化"


@every_row("config, ctx, want", [
    ("12Ar", "暖边条", "12Ar暖边"),
    ("12Ar(结)+6", "暖边条 结构胶", "12Ar暖边(结)+6"),
    ("16A黑铝(结)", "暖边", "16A黑铝(结)"),                       # 写了铝条的不加
    ("12Ar", "不用暖边", "12Ar"),
    ("12Ar", "", "12Ar"),
])
def test_warm_edge_said_in_the_original_goes_into_the_spacer(config, ctx, want):
    from bll.formats.sheet_facts import source_marks

    assert source_marks(config, ctx)[0] == want


def test_two_copies_differing_only_in_separators_are_the_same_glass():
    """同一张图两次抄成「8low*e+8夹胶-12Ar-12…」「8low-e-8夹胶-12Ar+12…」：跑两遍比的时候不算两种玻璃。"""
    from bll.formats.twice import DEFAULTS, config_skeleton

    words = DEFAULTS["config_words"]
    assert config_skeleton(SRC, words) == config_skeleton("8low-e-8夹胶-12Ar+12钢化夹胶中空", words)
    assert config_skeleton(SRC, words) != config_skeleton("8low-e+8夹胶-12Ar-15钢化夹胶中空", words)


def test_an_unsupported_structural_mark_is_dropped_not_the_whole_rewrite():
    """真跑里千问补对了 mm、胶片层、钢化，又在中空层添了原件没提结构胶的「(结)」：只去掉「(结)」，别的照收。
    原文里有个「结」字（「结算面积」）不算说了结构胶。"""
    from bll.formats.sheet_facts import apply_config_names

    ctx = CTX + "\n序号|楼层编号|数量|结算面积"
    for dst in ("8mmLow-E钢化+2.28PVB+8mm钢化+12Ar(结)+12mm钢化", "8mmLow-E+2.28PVB+8mm+12Ar(结)+12mm钢化"):
        rows = [{"product_config": SRC}]
        n, said = apply_config_names(rows, [{"原文": SRC, "写成": dst}], context=ctx, defaults={})
        assert n == 1 and rows[0]["product_config"] == "8mmLow-E钢化+2.28PVB+8mm钢化+12Ar暖边+12mm钢化", said
    rows = [{"product_config": SRC}]
    apply_config_names(rows, [{"原文": SRC, "写成": "8mmLow-E钢化+2.28PVB+8mm钢化+12Ar(结)+12mm钢化"}],
                       context=ctx + "\n结构胶深8mm", defaults={})
    assert rows[0]["product_config"] == "8mmLow-E钢化+2.28PVB+8mm钢化+12Ar暖边(结)+12mm钢化"


def test_an_invented_glass_colour_is_dropped_not_the_whole_rewrite():
    """真跑里 kimi 那一轮：模型给原件没写颜色的两片写了「白玻」——只去掉那个颜色，别的照收。"""
    from bll.formats.sheet_facts import apply_config_names

    rows = [{"product_config": SRC}]
    n, said = apply_config_names(rows, [{"原文": SRC, "写成": "8mmLow-E+2.28PVB+8mm白玻钢化+12Ar+12mm白玻钢化"}],
                                 context=CTX, defaults={})
    assert n == 1 and rows[0]["product_config"] == "8mmLow-E钢化+2.28PVB+8mm钢化+12Ar暖边+12mm钢化", said
    # 原件写了的颜色照留（同一组夹层另一片照它写，规则 8）
    rows = [{"product_config": "8超白+1.52PVB+8"}]
    apply_config_names(rows, [{"原文": "8超白+1.52PVB+8", "写成": "8mm超白+1.52PVB+8mm超白"}], context="", defaults={})
    assert rows[0]["product_config"] == "8mm超白+1.52PVB+8mm超白"


def test_an_unsaid_spacer_word_is_dropped_not_the_whole_rewrite():
    """2026-12-17 比对组组5：模型照「黑色铝条写黑铝」把原件这一种配置没写的「黑铝」写进中空层（黑色铝条只在备注、说明里），
    闸原先把整个名字退回原件写法，有依据的「弯」和本厂写法跟着丢了。现在只去掉「黑铝」那几个字，别的照收（用户「两处都改」②）。"""
    from bll.formats.sheet_facts import CURVED_MARK, apply_config_names

    src = "12钢化(超白双银XDTN0080Low-E)+12Ar+12超白钢化中空玻璃"
    ctx = "中空：黑色结构胶，胶深8mm，充氩气；"
    rows = [{"product_config": src}]
    n, said = apply_config_names(rows, [{"原文": src, "写成": "12mm超白双银Low-E钢化+12Ar黑铝(结)+12mm超白钢化"}],
                                 context=ctx, defaults={})
    got = rows[0]["product_config"]
    assert n == 1 and "铝" not in got and got.startswith("12mm超白双银Low-E钢化+12Ar"), (got, said)
    assert any("黑铝" in s and "去掉" in s for s in said), said
    # 弯的那一种：「弯」有依据，照留
    rows = [{"product_config": src, "curved": True}]
    apply_config_names(rows, [{"原文": src + CURVED_MARK, "写成": "12mm超白双银Low-E弯钢化+12Ar黑铝(结)+12mm超白弯钢化"}],
                       context=ctx, defaults={})
    assert "弯" in rows[0]["product_config"] and "铝" not in rows[0]["product_config"], rows[0]["product_config"]
    # 原件这一种自己写了铝条的，照收
    src2 = "8+12A黑色铝条+8"
    rows = [{"product_config": src2}]
    apply_config_names(rows, [{"原文": src2, "写成": "8mm+12A黑铝+8mm"}], context="", defaults={})
    assert "黑铝" in rows[0]["product_config"], rows[0]["product_config"]
