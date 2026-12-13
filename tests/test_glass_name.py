# -*- coding: utf-8 -*-
"""读产品名称只经统一拆层器（`bll/quote_core/glass_name`，2026-12-08，CLAUDE.md 铁律 14 第 2 条）。

用户：「有些低级的错误，比如不是玻璃的识别成玻璃，产品名称换个顺序就读不懂了。」`tools/parser_probe.py` 量出来同一件事原先有
五六份各写各的判法，换个写法出错 20%～40%。这里钉三件事：

1. **换个写法读出来是同一个结构**：层间「＋ / -」、颜色钢化写在厚度前、开头的「中空玻璃：」、`PVB1.52`、`12ar` / `12mmA` /
   `12mm氩气`、末尾「（全超白）」「…钢化中空玻璃」、`L0W-E`、`HS8` 钢化代号——报价、审单、写产品名称读出来都和标准写法一样；
2. **不是玻璃的认得出**：铝单板、石材、亚克力、副框、门夹……报价不按玻璃算价、审单不问加工钢化、写产品名称不给它补 mm；
3. **拆不出照实说**：几片连着写的、认不出的那一层记进 problems，不整串当一片。

另有一道扫描：别处不许再长出自己拆产品名称的正则（2026-12-08 还剩的那几处登记在 `GRANDFATHERED`，只许变短）。
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from bll.formats import req_assemble
from bll.formats import sheet_facts as sf
from bll.inbox import glass_spec
from bll.quote_core import glass_name as gn
from bll.quote_core.layers import parse_layers, thickness_sequence

ROOT = Path(__file__).resolve().parents[1]


def shape(config: str) -> tuple:
    """读出来的结构：每一层（种类、厚度、颜色、镀膜、钢化程度、胶片、气体）。"""
    name = gn.parse(config)
    return tuple((x.kind, x.thickness, x.color, x.coat, x.temper, x.film, x.gas) for x in name.layers)


# ---------------------------------------------------------------- 1. 换个写法

SAME = [
    # (标准写法, 换了写法的几种)
    ("6+12A+6", ["6＋12A＋6", "6/12A/6", "6-12A-6", "6mm+12A+6mm", "6 + 12A + 6", "中空玻璃：6+12A+6", "中空玻璃 6+12A+6",
                 "6+12mmA+6"]),
    ("12mm超白钢化+12Ar+12mm超白钢化", ["超白12mm钢化+12Ar+超白12mm钢化", "钢化12mm超白+12Ar+钢化12mm超白",
                                     "12mm钢化超白+12ar+12mm钢化超白", "12mm超白钢化+12mm氩气+12mm超白钢化",
                                     "12mm超白钢化+12AR+12mm超白钢化", "12mm超白钢化-12Ar-12mm超白钢化"]),
    ("8mm超白钢化+1.52PVB+8mm超白钢化", ["8mm超白钢化+PVB1.52+8mm超白钢化", "8mm超白钢化+1.52pvb+8mm超白钢化",
                                       "8mm超白钢化-1.52PVB-8mm超白钢化", "(8mm超白钢化+1.52PVB+8mm超白钢化)"]),
    ("19mm超白钢化+15A+19mm超白钢化", ["19钢+15A+19钢（全超白）", "19mm超白+15A+19mm超白钢化中空玻璃",
                                    "19超白+15A+19超白钢化中空玻璃"]),
    ("12mm超白Low-E钢化+12Ar+12mm超白钢化", ["12mm超白L0W-E钢化+12Ar+12mm超白钢化", "12mm超白low-e钢化+12Ar+12mm超白钢化",
                                          "Low-E12mm超白钢化+12Ar+12mm超白钢化"]),
    ("8mm半钢化+1.9PVB+8mm双银Low-E半钢化+16A+15mm钢化", ["HS8+1.9pvb+HS8双银Low-E+16A+TP15"]),
    ("6mm超白钢化+9Ar+6mm超白钢化", ["6mm超白钢化+9mm铝条氩气+6mm超白钢化"]),
    # 2026-12-13 品种字样写在钢化程度前面（总包提料单的窗玻璃）：原先最后一片读成 6mm 中空层
    ("6mmLow-E钢化+12A+6mm钢化", ["6（Low-E）+12A+6中空钢化玻璃", "6Low-E+12A+6中空钢化玻璃",
      "6（Low-E）+12A+6中空钢化玻璃\n(色号：信义双银DG4119LOW)"]),
    ("8mm钢化+1.52PVB+8mm钢化", ["8+1.52PVB+8夹胶钢化玻璃"]),
]


@pytest.mark.parametrize("base,variant", [(b, v) for b, vs in SAME for v in vs])
def test_another_way_of_writing_reads_the_same(base, variant) -> None:
    assert shape(variant) == shape(base), (base, variant)


@pytest.mark.parametrize("base,variant", [(b, v) for b, vs in SAME for v in vs])
def test_every_reader_agrees_on_another_way_of_writing(base, variant) -> None:
    """报价、审单、几玻几腔、加工要求的叫法、厚度指纹：换了写法结论一样。"""
    a, b = parse_layers(base), parse_layers(variant)
    assert (len(a.panes), len(a.films), len(a.spacers)) == (len(b.panes), len(b.films), len(b.spacers))
    assert [p.glass for p in a.panes] == [p.glass for p in b.panes]
    sa, sb = glass_spec.read(base), glass_spec.read(variant)
    assert sa.process == sb.process and [p.temper for p in sa.panes] == [p.temper for p in sb.panes]
    assert req_assemble.kind_label(base) == req_assemble.kind_label(variant)
    assert thickness_sequence(base) == thickness_sequence(variant)


def test_a_film_with_no_kind_written_is_not_guessed() -> None:
    """「1.52胶片」没写是 PVB 还是 SGP：认得是胶片，类别空着；报价照实说算不出。"""
    name = gn.parse("8+1.52胶片+8")
    assert [x.kind for x in name.layers] == ["pane", "film", "pane"] and name.films[0].film == ""
    assert any("没写是 PVB 还是 SGP" in p for p in parse_layers("8+1.52胶片+8").problems)


def test_a_film_with_no_thickness_is_a_film_with_none() -> None:
    """「15+pvb+15」：有胶片、厚度没写——原先整层丢掉，审单说成「夹层：否」。"""
    spec = glass_spec.read("15+pvb+15")
    assert spec.process == "夹层" and spec.films[0].thickness_mm is None
    assert any("没写厚度" in p for p in parse_layers("15+pvb+15").problems)


def test_writing_the_name_reads_the_same_way() -> None:
    """写产品名称那一侧：厚度写在后面的先挪到前面，开头的品种字样不当一片。"""
    out, _ = sf.canonical_config("超白12mm钢化+12A+钢化12mm超白")
    assert out == "12mm超白钢化+12A+12mm超白钢化"
    out, _ = sf.canonical_config("中空玻璃：6超白钢化+12A+6超白钢化")
    assert out == "6mm超白钢化+12A+6mm超白钢化"


@pytest.mark.parametrize("src,dst", [
    ("19mm超白钢化玻璃+15A+19mm超白钢化玻璃", "19mm超白钢化+15A+19mm超白钢化"),
    ("19mm超白钢化+15A充氩+19mm超白钢化", "19mm超白钢化+15Ar+19mm超白钢化"),
    ("19mm超白钢化+15mm氩气+19mm超白钢化", "19mm超白钢化+15Ar+19mm超白钢化"),
])
def test_the_config_gate_takes_the_same_glass_written_another_way(src, dst) -> None:
    """模型把原件改写成本厂写法时那道闸（`sheet_facts._config_safe`）：写法不同、结构一样的收（原先判成改了钢化程度 / 改了字母）。"""
    assert sf._config_safe(src, dst, src) == ""


@pytest.mark.parametrize("src,dst", [
    ("19mm超白钢化+15A+19mm超白钢化", "19mm超白钢化+15Ar+19mm超白钢化"),      # 没写充氩，不许添
    ("19mm超白钢化+15A+19mm超白钢化", "19mm超白半钢化+15A+19mm超白钢化"),     # 钢化程度
    ("19mm超白钢化+15A+19mm超白钢化", "19mm超白钢化+12A+19mm超白钢化"),       # 数字
])
def test_the_config_gate_still_refuses_another_glass(src, dst) -> None:
    assert sf._config_safe(src, dst, src) != ""


# ---------------------------------------------------------------- 2. 不是玻璃

NOT_GLASS = ["3mm铝单板", "4mm铝塑板", "20mm蜂窝铝板", "6063铝合金副框", "1.4mm不锈钢板", "2mm镀锌钢板", "20mm石材",
             "30mm花岗岩", "5mm亚克力", "8mm PC耐力板", "12mm防火板", "18mm木工板", "50mm岩棉板", "12mm玻璃门夹", "副框",
             "木箱", "304不锈钢拉手"]
GLASS = ["6mm超白钢化", "5mm银镜", "19mm单片防火玻璃", "8mm磨砂玻璃", "6+1.52PVB调光膜+6", "6mm超白钢化+12A不锈钢间隔条+6"]


@pytest.mark.parametrize("text", NOT_GLASS)
def test_what_is_not_glass_is_not_read_as_glass(text) -> None:
    assert gn.parse(text).not_glass, text
    assert glass_spec.read(text).not_glass, text
    assert not parse_layers(text).panes and any("不是玻璃" in p for p in parse_layers(text).problems), text
    out, _ = sf.canonical_config(text, glass_color="超白", temper="钢化")
    assert "mm" not in out.replace(text, "") and out.startswith(text.split("mm")[0]), out   # 不给它补 mm、补颜色


@pytest.mark.parametrize("text", GLASS)
def test_glass_stays_glass(text) -> None:
    assert not gn.parse(text).not_glass and gn.parse(text).panes, text


def test_not_glass_rows_are_not_asked_about_processing() -> None:
    from bll.inbox.evidence import config_evidence

    assert config_evidence("3mm铝单板", 1, {"source": "料单", "quote": "3mm铝单板"}) == []


# ---------------------------------------------------------------- 3. 拆不出照实说

@pytest.mark.parametrize("text", ["10*2", "926*3332*15mm=2件", "125R"])
def test_what_cannot_be_split_is_said(text) -> None:
    name = gn.parse(text)
    assert not name.readable and name.problems, text
    assert parse_layers(text).problems, text


def test_an_unknown_layer_between_panes_counts_as_a_cavity_for_the_count_only() -> None:
    """「…+125R+…」（比对组组10）：两片玻璃中间认不出的那一层，在中空玻璃里数腔数时当中空层（11-02 拍过不猜它写的是什么）。"""
    name = gn.parse("12+125R+12+15AR+12")
    assert gn.structure_label(name) == "三玻两腔" and name.cavities == {1}


# ---------------------------------------------------------------- 别处不许再自己拆串

#: 2026-12-08 还在别处、像在读产品名称的正则（有的是写产品名称那一侧的规矩、有的是在原文里找「说没说过」）。
#: **只许变短**：收进 `glass_name` 一处删一行；新加的一律进 `glass_name`，或者在这里写明为什么不是读产品名称。
GRANDFATHERED = {
    ("bll/check/glass_diff.py", "_COLOR_RE"), ("bll/erp_api/new_product.py", "_FILM"),
    ("bll/erp_api/processes.py", "_TEMPER_RE"), ("bll/formats/ai_form.py", "_SPEC_SHEET"),
    ("bll/formats/ai_form.py", "_FILM_KIND_RE"), ("bll/formats/ai_form.py", "_GAP_WIDTH_HEAD_RE"),
    ("bll/formats/ai_form.py", "_GAP_WIDTH_ITEM_RE"), ("bll/formats/ai_form.py", "_LAMINATE_SAID_RE"),
    ("bll/formats/ai_form.py", "_FILM_KIND_COLOR_RE"), ("bll/formats/ai_form.py", "_FILM_SEGMENT_RE"),
    ("bll/formats/ai_form.py", "_ARGON_SAID_RE"), ("bll/formats/drawing_sheets.py", "_LAYER_RE"),
    ("bll/formats/mark_regroup.py", "_KIND_HINT"), ("bll/formats/sheet_facts.py", "_LOWE_WORD_RE"),
    ("bll/formats/sheet_facts.py", "_ALL_SUFFIX_RE"), ("bll/formats/sheet_facts.py", "_FILM_CASE_RE"),
    ("bll/formats/sheet_facts.py", "_KNOWN_ASCII_RE"), ("bll/formats/sheet_facts.py", "_FILM_LAYER_RE"),
    ("bll/formats/sheet_facts.py", "_BOTH_COLOR_RE"), ("bll/formats/sheet_facts.py", "_CATEGORY_TEMPER_RE"),
    ("bll/formats/sheet_facts.py", "_SPACER_LAYER_RE"), ("bll/formats/sheet_facts.py", "_FILM_PLAIN_RE"),
    ("bll/formats/sheet_facts.py", "_CLEAR_FILM_RE"), ("bll/formats/sheet_facts.py", "_SPACER_HEAD_RE"),
    ("bll/formats/sheet_facts.py", "_ALL_COLOR_RE"), ("bll/formats/sheet_facts.py", "_GLASS_HEAD_RE"),
    ("bll/formats/sheet_facts.py", "_GLASS_COLOR_RE"), ("bll/formats/sheet_facts.py", "_SPREAD_COLOR_RE"),
    ("bll/formats/sheet_facts.py", "_COLOR_ONLY_TAIL_RE"), ("bll/formats/sheet_facts.py", "_OTHER_SEP_RE"),
    ("bll/formats/sheet_facts.py", "_FILM_COLOR_SAID_RE"), ("bll/formats/sheet_facts.py", "_TEMPER_TOKEN_RE"),
    ("bll/formats/sheet_facts.py", "_COATING_TOKEN_RE"), ("bll/formats/sheet_facts.py", "_PANE_COLOR_RE"),
    ("bll/formats/sheet_facts.py", "_CATEGORY_TAIL_RE"), ("bll/formats/sheet_facts.py", "_DESC_TAIL_RE"),
    ("bll/formats/wording_pass.py", "_SPACER_AR_RE"), ("bll/inbox/evidence.py", "_COATING_NEAR_RE"),
    ("bll/inbox/evidence.py", "_FILM_TYPE_RE"), ("bll/quote/inputs.py", "_GLASS_RE"),
    ("bll/quote/inputs.py", "_GLASS_WORD_RE"), ("bll/quote_core/layers.py", "_INTERLAYER_RE"),
    ("bll/rules/program.py", "_FILM_LINE_RE"),
}
#: 旗滨的产品代号（`bll/terms/structure.py`，读的是它自己的编码规则，不是产品名称写法）
_NOT_PRODUCT_NAMES = {"bll/terms/structure.py"}
_LOOKS_LIKE_LAYERS = [
    re.compile(r"PVB.*(SGP|EVA)|SGP.*PVB", re.I),                                 # 认胶片
    re.compile(r"\(\?:?Ar\|AR|Ar\|AR\|ar|\?:Ar\|A\)|(Ar\|A)\(\?!\[A-Za-z\]\)"),  # 认中空层
    re.compile(r"\[Ll\]\[Oo0?\]\[Ww\]|low-\?e|L\[O0\]W", re.I),                    # 认 Low-E
    re.compile(r"超白\|白玻"),                                                     # 认颜色
    re.compile(r"半钢\|半弯|半\?钢化|钢化\|弯钢"),                                  # 认钢化程度
]


def _layer_regexes() -> set[tuple[str, str]]:
    found = set()
    for path in sorted((ROOT / "bll").rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if rel == "bll/quote_core/glass_name.py" or rel in _NOT_PRODUCT_NAMES:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)):
                continue
            func = node.value.func
            if getattr(func, "attr", getattr(func, "id", "")) != "compile" or not node.value.args:
                continue
            arg = node.value.args[0]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str) \
                    and any(rx.search(arg.value) for rx in _LOOKS_LIKE_LAYERS):
                found.add((rel, getattr(node.targets[0], "id", "?")))
    return found


def test_no_new_place_reads_product_names_by_itself() -> None:
    new = sorted(_layer_regexes() - GRANDFATHERED)
    assert not new, ("这几处自己写了读产品名称的正则（CLAUDE.md 铁律 14 第 2 条：只经 bll/quote_core/glass_name）："
                     + "、".join(f"{f}:{n}" for f, n in new))


def test_the_grandfathered_list_only_shrinks() -> None:
    gone = sorted(GRANDFATHERED - _layer_regexes())
    assert not gone, "这几处已经不在了，从 GRANDFATHERED 里删掉：" + "、".join(f"{f}:{n}" for f, n in gone)


#: 2026-12-08 收进统一拆层器、原地删掉的那几份旧判法：不许长回来
GONE = {
    "bll.formats.sheet_facts": ["_cavity_like", "_unwrap_groups", "_slash_to_plus", "_LAYER_DASH_RE", "_LOW_STAR_RE",
                                "_LAYER_SLASH_RE", "_seps_top", "_split_top"],
    "bll.inbox.glass_spec": ["_spell_spacers", "_unnamed_film", "_SLASH_LAYER_RE", "_TAIL_TEMPER_RE", "_ARGON_RE",
                             "_temper_of", "_FILM_STEPS"],
    "bll.quote_core.layers": ["_leading_thickness", "THICKNESS_RE", "is_spacer_segment"],
    "bll.quote_core.match": ["_THICKNESS_RE"],
}


@pytest.mark.parametrize("module", sorted(GONE))
def test_the_old_readers_stay_gone(module) -> None:
    import importlib

    mod = importlib.import_module(module)
    back = [n for n in GONE[module] if n in vars(mod)]
    assert not back, f"{module} 里又有了 {back}：读产品名称只经 bll/quote_core/glass_name"
