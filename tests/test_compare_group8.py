# -*- coding: utf-8 -*-
"""比对组组8（2026-10-27）：山东友玻「大辛山水」——料单 xlsx + 客户图纸汇总 dwg + 两张聊天截图 → 加工承揽合同。

人工那份与转出来的逐格对过，程序那一半的病与用户拍板（「写明了才算，没写问人」「程序按膜面倒」「接在后面「；粘附框」」；2026-12-07 起记号一律用「/」）：
- 产品名称：「12L0W-E」（字母 O 敲成了 0）被正则退一位拆成「1mm2L0W-E」；后面另起一截「三玻两腔中空钢化超白玻璃」的钢化、
  超白没写进每一片；最后一片后面的「(暖边)」说的是中空层；员工照聊天（膜面在室外看第 2、4 面，超白片是室内片）把整串倒过来写；
- 中空那一行：「暖边」「暖边铝条」写「暖边条」，配置里有 Ar 的写「充氩气」；图纸上「附框与玻璃间…注双组分硅酮结构胶」
  是粘附框用的、没说颜色，程序原先当原件写了结构胶、不补「黑色结构胶」；
- 写法整理摘句漏了聊天里「和第4面从外边查」「这副框到时候我给你快递过去」与料单表尾的膜系说明；
- 副框：图三、图七上副框只粘顶上一条宽边，10-26 那版一律按周长算（327.976 米，人工 36.313 米）；
- 编号：带副框的那几片接「粘附框」，排在「飞边」后面（2026-12-07 起分隔一律用「/」）。
"""
from __future__ import annotations

import pytest

from bll.formats import ai_form, frame_text, price_fill, sheet_facts
from bll.formats.ai_form import FormResult

SRC = "12+12Ar+12L0W-E+12Ar+12L0W-E(暖边)\n三玻两腔中空钢化超白玻璃"
HUMAN = "12mm超白L0W-E钢化+12Ar暖边(结)+12mm超白L0W-E钢化+12Ar暖边(结)+12mm超白钢化"
#: 图纸技术要求那一句（结构胶是粘附框用的）
FRAME_GLUE = "5、附框与玻璃间内侧贴8*10双面贴，外侧注8*16双组分硅酮结构胶。"
#: 料单逐片（编号 / 高 / 宽 / 片数），人工合同同
ROWS = [("N-BL-06", 5719, 1784, 1), ("N-BL-08", 5719, 1829, 1), ("N-BL-09", 5719, 1864, 2), ("N-BL-10", 5719, 1819, 1),
        ("B-BL-17", 5719, 1179, 1), ("B-BL-18", 5719, 1156, 1), ("B-BL-19；飞边", 5719, 1857, 2),
        ("B-BL-20", 5719, 1897, 7), ("B-BL-21；飞边", 5719, 1566, 1), ("B-BL-22；飞边", 5719, 1579, 1),
        ("T-BL-12", 5719, 1598, 1), ("T-BL-13", 5719, 1663, 2), ("T-BL-14", 5719, 1613, 1)]


def _items(rows=ROWS, config=SRC, price=490):
    return [{"product_config": config, "glass_no": n, "height_mm": h, "width_mm": w, "qty": q, "unit_price": price}
            for n, h, w, q in rows]


# ---------------------------------------------------------------- 产品名称

def test_low_e_typed_with_a_zero_is_not_split_into_1mm2() -> None:
    got, _ = sheet_facts.canonical_config("12+12Ar+12L0W-E", "")
    assert "1mm2" not in got
    assert got == "12mm+12Ar+12mmL0W-E"


def test_the_description_tail_goes_into_every_pane_and_warm_edge_into_every_cavity() -> None:
    got, _ = sheet_facts.canonical_config(SRC, FRAME_GLUE, temper="钢化", film_color="透明", glass_color="超白")
    assert got == "12mm超白钢化+12Ar暖边+12mm超白L0W-E钢化+12Ar暖边+12mm超白L0W-E钢化"
    got, _ = sheet_facts.source_marks(got, FRAME_GLUE)
    assert got == "12mm超白钢化+12Ar暖边(结)+12mm超白L0W-E钢化+12Ar暖边(结)+12mm超白L0W-E钢化"


@pytest.mark.parametrize("config", [
    "15mm超白钢化玻璃",            # 只有一片：不归这里
    "6+12A+6 中空均质玻璃",         # 截里有别的字（均质）：整截不动
])
def test_other_tails_are_left_to_the_rules(config) -> None:
    before = sheet_facts.canonical_config(config, "")[0]
    assert "玻璃" in before


def test_a_tail_glued_to_the_last_pane_keeps_the_old_reading() -> None:
    """「6+12A+6钢化中空玻璃」归 `_CATEGORY_TAIL_RE` 那一份（2026-10-24），结果不变。"""
    assert sheet_facts.canonical_config("6+12A+6钢化中空玻璃", "", glass_color="超白")[0] == "6mm超白钢化+12A+6mm超白钢化"


def test_faces_from_outside_reads_the_coating_line() -> None:
    assert sheet_facts.faces_from_outside("膜系安彩单银80，膜面在室外看第二面和第四面；\n精磨四边。") == [2, 4]
    assert sheet_facts.faces_from_outside("膜系Low-E，膜面在室外看第2面；") == [2]
    assert sheet_facts.faces_from_outside("膜面每个单片的外视第2面；") == [], "多层 Low-E 的缺省写法说的是每一片自己的面"
    assert sheet_facts.faces_from_outside("精磨四边。") == []


@pytest.mark.parametrize("config, faces, want, flipped", [
    ("12mm超白钢化+12Ar暖边(结)+12mm超白L0W-E钢化+12Ar暖边(结)+12mm超白L0W-E钢化", [2, 4], HUMAN, True),
    (HUMAN, [2, 4], HUMAN, False),                                       # 已经对上：不动
    ("6+12A+6Low-E", [2], "6Low-E+12A+6", True),
    ("6+12A+6Low-E", [3], "6+12A+6Low-E", False),                        # 第 3 面在里面那一片上：对得上
    ("6+12A+6Low-E+12A+6", [2], "6+12A+6Low-E+12A+6", False),            # 倒过来也对不上：照原样
    ("6+12A+6", [2], "6+12A+6", False),                                  # 一片镀膜都没有
])
def test_orient_by_faces_only_flips_when_the_flip_matches(config, faces, want, flipped) -> None:
    assert sheet_facts.orient_by_faces(config, faces) == (want, flipped)


def test_build_writes_the_product_name_like_the_staff_did() -> None:
    obj = {"customer": "山东友玻节能玻璃有限公司", "items": [dict(i) for i in _items()],
           "requirements": "膜系SUOWE-1，膜面在室外看第二面和第四面；\n精磨四边。\n中空：暖边，飞边见图纸；"}
    out = FormResult()
    ai_form._build(out, obj, "contract_flat", [], needs_pickup=False, source_text=f"{SRC}\n{FRAME_GLUE}")  # noqa: SLF001
    assert {it["product_config"] for it in out.data["items"]} == {HUMAN}
    assert any("从室外往室内排" in f for f in out.flags)


# ---------------------------------------------------------------- 中空那一行

@pytest.mark.parametrize("line, want", [
    ("中空：暖边，飞边见图纸；", "中空：暖边条，充氩气；飞边见图纸；"),
    ("中空：暖边铝条，黑色结构胶，充氩气；飞边见图纸；", "中空：暖边条，黑色结构胶，充氩气；飞边见图纸；"),
    ("中空：黑色暖边，黑色结构胶；", "中空：黑色暖边条，黑色结构胶，充氩气；"),
    ("中空：暖边条，黑色结构胶，充氩气；", "中空：暖边条，黑色结构胶，充氩气；"),
])
def test_insulating_line_warm_edge_and_argon(line, want) -> None:
    got = ai_form._tidy_insulating(line, [{"product_config": HUMAN}])        # noqa: SLF001
    assert got == want


def test_no_argon_added_when_the_cavity_is_plain_air() -> None:
    line = "中空：折弯铝条，黑色结构胶；"
    assert ai_form._tidy_insulating(line, [{"product_config": "6mm钢化+12A+6mm钢化"}]) == line   # noqa: SLF001


R31 = ("rule:31", "when_missing", {"name": "结构胶", "detect": ["结构胶", "硅酮", "密封胶"], "value": "黑色结构胶",
                                   "mode": "fill", "when": "insulated"})


def test_sealant_mentioned_without_colour_still_gets_the_factory_default() -> None:
    from bll.rules import program

    got = program.apply([R31], "中空：暖边条，充氩气；", FRAME_GLUE, [{"product_config": HUMAN}], "contract_flat")
    assert "中空：暖边条，黑色结构胶，充氩气；" in got.requirements.splitlines()


@pytest.mark.parametrize("src", ["中空用灰色结构胶", "结构胶灰色", "透明硅酮结构胶"])
def test_sealant_with_a_colour_in_the_source_is_not_overwritten(src) -> None:
    from bll.rules import program

    got = program.apply([R31], "中空：暖边条，充氩气；", src, [{"product_config": HUMAN}], "contract_flat")
    assert "黑色结构胶" not in got.requirements


def test_sealant_already_in_the_line_is_left_alone() -> None:
    from bll.rules import program

    req = "中空：暖边条，黑色结构胶，充氩气；"
    assert program.apply([R31], req, FRAME_GLUE, [{"product_config": HUMAN}], "contract_flat").requirements == req


# ---------------------------------------------------------------- 写法整理摘句

def test_excerpt_keeps_the_chat_lines_about_faces_and_the_frame() -> None:
    from bll.formats import wording_pass as w

    drawing = "\n".join(f"副框粘接加工图{n}" for n in "一二三四五六七八九十") + "\n" + "\n".join(
        f"{t}+12Ar+{t}L0W-E+12Ar+{t}L0W-E（暖边）三玻两腔中空钢化超白玻璃 第{t}张" for t in range(40))
    chat = ("附框是您那边提供吗\n是的，这副框到时候我给你快递过去啊。\n超白是室内片是吗\n"
            "如果特殊图纸没有特殊要求的，肯定是第2面\n和第4面从外边查\n对，超白片是室内片")
    note = "双层超白LOWE，用南玻SUOWE-1,高透80"
    got = w._excerpt(f"{note}\n{drawing}\n{chat}", w._REQ_WORDS, w.settings(), w._REQ_EXTRA_RE)  # noqa: SLF001
    for line in ("和第4面从外边查", "是的，这副框到时候我给你快递过去啊。", "对，超白片是室内片", note):
        assert line in got.splitlines(), line


# ---------------------------------------------------------------- 编号

@pytest.mark.parametrize("no, frame, want", [
    ("B-BL-19；飞边", True, "B-BL-19/飞边/粘附框"),       # 2026-12-07 起分隔一律用「/」，老的「；」照认
    ("N-BL-06", True, "N-BL-06/粘附框"),
    ("粘附框；BL-02", False, "BL-02/粘附框"),          # 华腾那单写在前面的：挪到后面（用户拍板「接在后面」）
    ("粘附框;BL-04;飞边", False, "BL-04/飞边/粘附框"),
    ("B-1\nR1500", True, "B-1/粘附框\nR1500"),          # 半径那一行留在最后
    ("N-BL-06", False, "N-BL-06"),
])
def test_glass_no_marks_follow_rule_26(no, frame, want) -> None:
    assert ai_form.tidy_glass_no(no, frame=frame) == want


def test_rows_in_the_sheet_mark_frame_and_flying_edge() -> None:
    from bll.formats.content import Content

    head = ["序号", "材料编号", "规格型号", "宽（W）", "高（H）", "数量", "面积", "加工图", "技术要求", "备注"]
    rows = [head,
            ["6", "N-BL-06", SRC, "1784", "5719", "1", "10.2", "副框粘接加工图三", "同封样", ""],
            ["55", "B-BL-19", SRC, "1857", "5719", "2", "21.2", "副框粘接加工图七", "同封样",
             "玻璃带飞边，玻璃加工时也需要参照-副框粘接加工图七"],
            ["99", "X-1", SRC, "1000", "1000", "1", "1", "无副框", "", ""]]
    content = Content(text="", fmt="sheet")
    content.grids = [("1026友玻.xlsx·Sheet1", rows)]
    obj = {"items": [{"glass_no": "N-BL-06"}, {"glass_no": "B-BL-19"}, {"glass_no": "X-1"}, {"glass_no": "Y-9"}]}
    ai_form._mark_rows_from_grids(obj, content)                                 # noqa: SLF001
    got = [(it["glass_no"], bool(it.get("_frame"))) for it in obj["items"]]
    assert got == [("N-BL-06", True), ("B-BL-19/飞边", True), ("X-1", False), ("Y-9", False)]
    assert [ai_form.tidy_glass_no(it["glass_no"], frame=bool(it.get("_frame"))) for it in obj["items"]][:2] == \
        ["N-BL-06/粘附框", "B-BL-19/飞边/粘附框"]


# ---------------------------------------------------------------- 副框米数

def _edges(content) -> str:
    """原文说副框粘在哪几条边（同 `frame_text.hints_of` 那一格 `edges`）。"""
    return frame_text.edges_in(frame_text.plain_lines(content))


def _frame_row(**kw):
    return {"name": "副框", "qty": None, "unit": "米", "unit_price": 45, "amount": None, **kw}


def test_frame_meters_by_edges() -> None:
    items = [{"height_mm": 1000, "width_mm": 500, "qty": 2}]
    assert price_fill.frame_meters(items) == (6.0, 0)
    assert price_fill.frame_meters(items, "w1") == (1.0, 0)
    assert price_fill.frame_meters(items, "w2") == (2.0, 0)
    assert price_fill.frame_meters(items, "h2") == (4.0, 0)


def test_meters_are_asked_when_the_source_does_not_say_which_edges() -> None:
    items = [dict(i) for i in _items()]
    extras = [_frame_row()]
    out = FormResult()
    ai_form._ensure_frame_extras(out, items, extras, "副框45元/米")             # noqa: SLF001
    assert extras[0]["qty"] is None, "不替人挑粘法"
    key, label, choices = out.frame_ask
    assert key == ai_form.FRAME_ASK and label == "副框米数"
    assert choices == ["38.17（一条宽）", "76.34（两条宽）", "327.976（周长）"]


def test_edge_words_in_the_drawing_do_not_count() -> None:
    """图纸汇总里图十一到十三写着「双宽粘副框」，这一单用到的图三、图七一个字没写——不能拿它当这一单的粘法。"""
    from bll.formats.content import Content

    drawing = Content(text="副框粘接加工图十一\n双宽粘副框\n1314*2614", fmt="drawing")
    sheet = Content(text="N-BL-06 副框粘接加工图三", fmt="xlsx")
    merged = Content(text=f"{sheet.text}\n{drawing.text}\n单价490，副框45元/米", fmt="multi")
    merged.parts = [sheet, drawing]
    assert _edges(merged) == ""
    merged.text += "\n副框只粘上面一条宽边，单宽"
    assert _edges(merged) == "w1"
    merged.text += "\n副框四周都粘"
    assert _edges(merged) == "mixed"


def test_edge_words_in_the_drawing_brief_do_not_count_either() -> None:
    """真跑撞到的：图纸先单独过一层时，「双宽粘副框」从整理出的「图纸信息」那一段漏进来，副框按两条宽算了。"""
    from bll.formats.content import Content
    from bll.formats.drawing_brief import BRIEF_TITLE

    drawing = Content(text="副框粘接加工图十一\n双宽粘副框", fmt="drawing", path="图纸汇总.dwg")
    sheet = Content(text="N-BL-06 副框粘接加工图三", fmt="xlsx", path="料单.xlsx")
    text = ("【第 1 份 / 共 3 份：料单.xlsx】\nN-BL-06 副框粘接加工图三\n\n"
            "【图纸上由程序整理的清单（确定性读出）】\nT-BL-01 | 1 | 1314 | 2614 | 双宽粘副框\n\n"
            f"{BRIEF_TITLE} 1 份图纸：图纸汇总.dwg）】\n- T-BL-01 双宽粘副框，副框由客户提供\n【图纸信息到此为止】\n\n"
            "【第 3 份 / 共 3 份：临时信息】\n副框45元/米")
    merged = Content(text=text, fmt="multi")
    merged.parts = [sheet, drawing]
    assert _edges(merged) == ""
    merged.text += "\n副框只粘一条宽"
    assert _edges(merged) == "w1", "临时信息那一段在图纸信息后面，照样算"


def test_the_answer_from_the_dialog_is_used_and_totals_follow() -> None:
    obj = {"customer": "山东友玻节能玻璃有限公司", "requirements": "",
           "items": [dict(i) for i in _items()], "extras": [{"name": "副框", "unit": "米", "unit_price": 45}]}
    kwargs = dict(layout_key="contract_flat", blank_keys=[], needs_pickup=False, source_text="副框45元/米")
    out = FormResult()
    out.prebuild = {"obj": dict(obj), "kwargs": kwargs}
    ai_form._build(out, obj, **kwargs)                                            # noqa: SLF001
    assert out.data["contract_extras"][0]["qty"] is None and out.frame_ask is not None
    values, data = ai_form.rebuild(out, {ai_form.FRAME_ASK: "38.17（一条宽）"})
    extra = data["contract_extras"][0]
    assert extra["qty"] == 38.17 and extra["amount"] == round(38.17 * 45, 2)
    assert data["total_amount"] is not None


def test_plan_asks_carry_the_frame_question_and_its_choices() -> None:
    from bll.formats import any_export

    from bll.formats.excel_layouts import load_layout

    form = FormResult()
    form.frame_ask = (ai_form.FRAME_ASK, "副框米数", ["38.17（一条宽）"])
    asks = any_export._plan_asks(form, load_layout("contract_flat"))           # noqa: SLF001
    assert (ai_form.FRAME_ASK, "副框米数", "") in asks
