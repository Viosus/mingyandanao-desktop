# -*- coding: utf-8 -*-
"""比对组组10（2026-11-01）：客户的玻璃下单汇总（xlsx）+ 开票资料截图 → 加工承揽合同。

人工那份与转出来的逐格对过，程序那一半的病：
- 下单汇总的表头是「玻璃配置 | 宽（mm）| 高（mm）| 数量（块）| 使用部位 | 面积 | 合同价 | 实际价」，程序认不出（要「编号」
  与「高度」「宽度」），逐片交给模型读，编号一格都没写——员工合同的编号写的是「使用部位」；配置那一格是几行合并成的一格；
- 底单只写了「胶深18mm（不包含铝隔条）」，员工合同四种中空玻璃的中空层都写「(结)」，程序只认「结构胶」三个字；
- 「12超白钢化均质#2+15AR+8超白钢化均质+125R+12超白钢化均质」：膜面记号「#2」（这一片没镀膜）与认不出的「125R」
  让程序照原件印了整串，员工合同写「12mm超白钢化均质+15Ar（结）+8mm超白钢化均质+12Ar（结）+12mm超白钢化均质」；
  「125R」是什么程序不猜，缺漏确认窗里问一句；
- 「12+12AR+12超白钢化中空玻璃」：末尾那一截的「超白」说的是整块玻璃（员工三片都写超白）；
- 均质那一行一遍没写、一遍写成「12mm全钢化做均质处理」（8mm 那片漏了），员工写「均质：三玻两腔的玻璃均质处理；」。
"""
from __future__ import annotations

import pytest

from bll.formats import ai_form, sheet_facts
from bll.formats.ai_form import FormResult

GLUE = "含税含运费到北京、胶深18mm（不包含铝隔条）"
SOAK = "12超白钢化均质#2+15AR+8超白钢化均质+125R+12超白钢化均质"


def _summary_sheet(path, *, header=None, rows=None, merged=True):
    """照组10 那份下单汇总的样子造一张表（客户名、工程名都是编的）。"""
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(header or ["玻璃配置", "宽（mm）", "高（mm）", "数量（块）", "使用部位", "面积", "合同价", "实际价",
                         "合同金额 ", "实际金额"])
    for row in rows or [
        ["19超白+15AR+19超白钢化中空", 1576, 4565, 1, "一层东侧", 7.19444, 430, 400],
        [None, 2557, 4565, 1, "一层东侧", 11.672705, 430, 400],
        [None, 1784, 4565, 2, "一层西侧", 16.28792, 430, 400],
        ["12+12AR+12超白钢化中空玻璃", 3980, 3200, 1, "二层西侧", 12.736, 290, 235],
    ]:
        ws.append(row)
    if merged:
        ws.merge_cells("A2:A4")
    ws.append([])
    ws.append([GLUE])
    wb.save(path)
    return path


# ---------------------------------------------------------------- 程序直接读下单汇总

def test_the_order_summary_is_read_by_the_program(tmp_path) -> None:
    from bll.parsers.xls_material import parse_material_list

    ml = parse_material_list(str(_summary_sheet(tmp_path / "汇总.xlsx")))
    lines = [ln for s in ml.sheets for ln in s.lines]
    assert [ln.glass_no for ln in lines] == ["一层东侧", "一层东侧", "一层西侧", "二层西侧"]
    assert [ln.product_config for ln in lines] == ["19超白+15AR+19超白钢化中空"] * 3 + ["12+12AR+12超白钢化中空玻璃"]
    assert [(ln.height_mm, ln.width_mm, ln.qty) for ln in lines][0] == (4565, 1576, 1)
    assert [ln.unit_price for ln in lines] == [430, 430, 430, 290], "单价取合同价那一列，不取实际价"


def test_without_merged_cells_an_empty_config_is_not_guessed(tmp_path) -> None:
    from bll.parsers.xls_material import parse_material_list

    ml = parse_material_list(str(_summary_sheet(tmp_path / "汇总.xlsx", merged=False)))
    lines = [ln for s in ml.sheets for ln in s.lines]
    assert [ln.product_config for ln in lines][:3] == ["19超白+15AR+19超白钢化中空", "", ""], \
        "没合并的空格子不当作上一行的配置（那是猜）"


def test_the_actual_price_column_is_used_only_without_a_contract_price(tmp_path) -> None:
    from bll.parsers.xls_material import parse_material_list

    header = ["玻璃配置", "宽（mm）", "高（mm）", "数量（块）", "使用部位", "实际价"]
    rows = [["6+12A+6", 1000, 2000, 1, "一层", 199]]
    ml = parse_material_list(str(_summary_sheet(tmp_path / "汇总.xlsx", header=header, rows=rows, merged=False)))
    assert [ln.unit_price for s in ml.sheets for ln in s.lines] == [199]


def test_a_real_number_column_still_wins_over_the_position(tmp_path) -> None:
    from bll.parsers.xls_material import parse_material_list

    header = ["编号", "玻璃配置", "宽（mm）", "高（mm）", "数量（块）", "使用部位"]
    rows = [["BL-01", "6+12A+6", 1000, 2000, 1, "一层"]]
    ml = parse_material_list(str(_summary_sheet(tmp_path / "汇总.xlsx", header=header, rows=rows, merged=False)))
    assert [ln.glass_no for s in ml.sheets for ln in s.lines] == ["BL-01"]


def test_a_sheet_without_a_config_column_is_still_left_to_the_model(tmp_path) -> None:
    """组8 的料单（「材料编号 | 规格型号 | 宽（W）| 高（H）」）：新认的单字宽高读得出尺寸，但没有「玻璃配置」那一列，
    读出来的逐片一行都没有产品名称——照旧不由程序读。"""
    from bll.parsers.xls_material import parse_material_list

    header = ["序号", "材料编号", "规格型号", "宽（W）", "高（H）", "数量", "面积"]
    rows = [[1, "N-BL-06", "12+12Ar+12", 1784, 5719, 1, 10.2]]
    ml = parse_material_list(str(_summary_sheet(tmp_path / "料单.xlsx", header=header, rows=rows, merged=False)))
    assert not any(s.lines for s in ml.sheets)
    header = ["玻璃配置", "宽度", "高度", "数量（块）", "使用部位"]
    rows = [["6+12A+6", 1000, 2000, 1, "一层"]]
    ml = parse_material_list(str(_summary_sheet(tmp_path / "汇总2.xlsx", header=header, rows=rows, merged=False)))
    assert [ln.glass_no for s in ml.sheets for ln in s.lines] == ["一层"]
    header = ["使用部位", "宽度", "高度", "数量"]
    ml = parse_material_list(str(_summary_sheet(tmp_path / "汇总3.xlsx", header=header,
                                                rows=[["一层", 1000, 2000, 1]], merged=False)))
    assert not any(s.lines for s in ml.sheets), "「使用部位」当编号也只认带配置列的表"


def test_our_own_glass_takeoff_sheet_is_still_left_to_the_model(tmp_path) -> None:
    """程序自己出的「玻璃尺寸统计」表头是「部位」，宽高写「缺数据」的行程序读表会悄悄丢掉：光秃秃的「部位」不当编号认。"""
    from bll.formats.glass_takeoff import _DETAIL_COLS  # noqa: PLC2701
    from bll.parsers.xls_material import parse_material_list

    assert "部位" in _DETAIL_COLS
    rows = [[1, "LM-01", "西立面", "栏板玻璃", "8+1.52PVB+8", 740, 2020, 2],
            [2, "LM-01", "西立面", "门扇玻璃", "8+1.52PVB+8", "缺数据", 2020, 1]]
    path = _summary_sheet(tmp_path / "统计.xlsx", header=list(_DETAIL_COLS)[:8], rows=rows, merged=False)
    assert not any(s.lines for s in parse_material_list(str(path)).sheets)


@pytest.mark.parametrize("head, want", [
    ("高（mm）", "height_mm"), ("高(mm)", "height_mm"), ("高H", "height_mm"), ("高", "height_mm"),
    ("宽（mm）", "width_mm"), ("宽W(mm)", "width_mm"), ("宽度W（mm）", "width_mm"),
    ("宽边", None), ("高差", None), ("高温", None),
])
def test_single_character_height_and_width_headers(head, want) -> None:
    from bll.parsers.piece_table import _map_header_cell  # noqa: PLC2701

    cols: dict = {}
    _map_header_cell(head, cols, 3)
    assert ({v: k for k, v in cols.items()}.get(3) if want else cols.get("height_mm", cols.get("width_mm"))) == want


# ---------------------------------------------------------------- 产品名称

def test_glue_depth_means_structural_sealant() -> None:
    assert sheet_facts.structural_said(GLUE)
    assert sheet_facts.structural_said("结构胶深8mm")
    assert not sheet_facts.structural_said("不用结构胶，胶深12mm")
    assert not sheet_facts.structural_said("胶片厚度1.52")
    got, added = sheet_facts.source_marks("19mm超白钢化+15Ar+19mm超白钢化", GLUE)
    assert got == "19mm超白钢化+15Ar(结)+19mm超白钢化" and added == ["(结)"]


@pytest.mark.parametrize("src, want", [
    ("19超白+15AR+19超白钢化中空", "19mm超白钢化+15Ar(结)+19mm超白钢化"),
    ("12+12AR+12超白钢化中空玻璃", "12mm超白钢化+12Ar(结)+12mm超白钢化"),
    ("12超白钢化均质#2+15AR+8超白钢化均质+12AR+12超白钢化均质",
     "12mm超白钢化均质+15Ar(结)+8mm超白钢化均质+12Ar(结)+12mm超白钢化均质"),
])
def test_product_names_like_the_staff_wrote(src, want) -> None:
    got, _ = sheet_facts.canonical_config(src, GLUE, temper="钢化", film_color="透明", glass_color="超白")
    assert sheet_facts.source_marks(got, GLUE)[0] == want


def test_a_colour_only_on_one_pane_before_the_tail_stays_on_that_pane() -> None:
    got, _ = sheet_facts.canonical_config("6超白+12A+6钢化中空")
    assert got == "6mm超白钢化+12A+6mm钢化", "别的玻璃写了颜色时，末尾那一截的颜色不替别的片定"


def test_an_unreadable_layer_is_reported_and_nothing_is_guessed() -> None:
    assert sheet_facts.unreadable_layers(SOAK) == ["125R"]
    got, _ = sheet_facts.canonical_config(SOAK, GLUE, temper="钢化", glass_color="超白")
    # 认不出的只是两片玻璃中间那一层：每一片照常补 mm，那一层原样留着（2026-11-01 用户「为什么12后面的mm依然加不上？」）
    assert got == "12mm超白钢化均质+15Ar+8mm超白钢化均质+125R+12mm超白钢化均质"
    assert sheet_facts.unreadable_layers(got) == ["125R"], "补过 mm 的那一份照样认得出要问"
    assert sheet_facts.unreadable_layers("12mm超白钢化+15Ar(结)+12mm超白钢化") == []


def test_an_unreadable_pane_still_leaves_the_whole_name_alone() -> None:
    for src in ("6C双银Low-E钢+12A+6钢化", "5G+12A+6", "10*2+12A+10"):
        got, _ = sheet_facts.canonical_config(src, GLUE, temper="钢化", glass_color="超白")
        assert got == src, "认不出的是一片玻璃：只改一半比不改还难看，整串不动"


def test_the_gate_lets_the_model_drop_the_face_mark_and_add_the_sealant_mark() -> None:
    src = "12超白钢化均质#2+15AR+8超白钢化均质+12AR+12超白钢化均质"
    dst = "12mm超白钢化均质+15Ar(结)+8mm超白钢化均质+12Ar(结)+12mm超白钢化均质"
    assert sheet_facts._config_safe(src, dst, GLUE) == ""                                 # noqa: SLF001
    assert sheet_facts._config_safe(src, dst, "含税含运费") != "", "原件一个字没提结构胶或胶深：(结) 不收"  # noqa: SLF001


# ---------------------------------------------------------------- 均质那一行

GROUP10 = ["19mm超白钢化+15Ar(结)+19mm超白钢化", "12mm超白钢化+15Ar(结)+12mm超白钢化",
           "12mm超白钢化均质+15Ar(结)+8mm超白钢化均质+12Ar(结)+12mm超白钢化均质", "12mm超白钢化+12Ar(结)+12mm超白钢化"]


@pytest.mark.parametrize("configs, want", [
    (GROUP10, "三玻两腔的玻璃均质处理"),
    (["8mm白玻弯半钢化+3.04PVB(透明)+8mm白玻弯半钢化+16A黑铝(结)+10mm白玻弯钢化均质"], "10mm全钢化做均质处理"),
    (["10mm超白钢化均质+1.52SGP(透明)+10mm超白钢化均质"], "10mm全钢化做均质处理"),
    (GROUP10[:2], ""),                                      # 一种都没做
    ([GROUP10[0], "8mm超白半钢化均质+12A+8mm超白钢化"], ""),  # 半钢化均质：程序不写
    ([GROUP10[0], SOAK], ""),                               # 有一种认不出：程序不写
    (["6mm超白钢化均质+12A+6mm超白钢化均质", "8mm超白钢化均质+12A+8mm超白钢化均质"], "6mm、8mm全钢化做均质处理"),
])
def test_heat_soak_text(configs, want) -> None:
    assert sheet_facts.heat_soak_text(configs) == want


def _items(configs=GROUP10):
    return [{"product_config": c, "glass_no": f"部位{i}", "height_mm": 3200, "width_mm": 2000, "qty": 1, "unit_price": 300}
            for i, c in enumerate(configs)]


@pytest.mark.parametrize("req, want", [
    ("精磨四边。\n钢化：打CCC标+代码；\n中空：折弯铝条，黑色结构胶，胶深18mm，充氩气；",
     "精磨四边。\n钢化：打CCC标+代码；\n均质：三玻两腔的玻璃均质处理；\n中空：折弯铝条，黑色结构胶，胶深18mm，充氩气；"),
    ("精磨四边。\n均质：12mm全钢化做均质处理；\n中空：折弯铝条；",
     "精磨四边。\n均质：三玻两腔的玻璃均质处理；\n中空：折弯铝条；"),
    ("精磨四边。\n均质：均质处理；\n均质：出均质曲线图；\n中空：折弯铝条；",
     "精磨四边。\n均质：三玻两腔的玻璃均质处理；\n中空：折弯铝条；"),
])
def test_heat_soak_line_is_written_from_the_product_names(req, want) -> None:
    assert ai_form._heat_soak_line(req, _items()) == want                                  # noqa: SLF001


def test_heat_soak_line_is_left_alone_when_the_program_cannot_tell() -> None:
    req = "精磨四边。\n均质：半钢化的那片做均质；"
    items = _items([GROUP10[0], "8mm超白半钢化均质+12A+8mm超白钢化"])
    assert ai_form._heat_soak_line(req, items) == req                                      # noqa: SLF001
    assert ai_form._heat_soak_line("精磨四边。", _items(GROUP10[:2])) == "精磨四边。"          # noqa: SLF001


# ---------------------------------------------------------------- 粘附框谁提供：原件没说就不写

@pytest.mark.parametrize("line, src, want", [
    ("中空：折弯铝条，黑色结构胶，胶深18mm，充氩气，粘附框由客户提供；", "副框编号 长度 数量\n" + GLUE,
     "中空：折弯铝条，黑色结构胶，胶深18mm，充氩气；"),
    ("中空：暖边条，黑色结构胶，充氩气；飞边见图纸；粘附框，附框由客户提供；", "含税含运费",
     "中空：暖边条，黑色结构胶，充氩气；飞边见图纸；"),
    ("中空：暖边条，黑色结构胶，充氩气，粘附框由客户提供；", "这副框到时候我给你快递过去",
     "中空：暖边条，黑色结构胶，充氩气，粘附框由客户提供；"),         # 组8：客户说了副框他寄过来
    ("中空：折弯铝条，粘附框由客户提供；", "附框由我司提供", "中空：折弯铝条，粘附框由客户提供；"),
])
def test_frame_supplied_by_the_customer_needs_the_source_to_say_so(line, src, want) -> None:
    from bll.formats.wording_pass import _vet_line  # noqa: PLC2701

    assert _vet_line(line, src, set())[0] == want


# ---------------------------------------------------------------- 只写「16A」的也是中空（组9 回归时查出）

R30 = ("rule:30", "when_missing", {"name": "铝条", "detect": ["铝条", "暖边", "间隔条", "铝框"], "value": "折弯铝条",
                                   "mode": "fill", "when": "insulated"})
R31 = ("rule:31", "when_missing", {"name": "结构胶", "detect": ["结构胶", "硅酮", "密封胶"], "value": "黑色结构胶",
                                   "mode": "fill", "when": "insulated"})


@pytest.mark.parametrize("config, want", [
    ("8mm超白钢化+1.9PVB(透明)+8mm超白双银Low-E钢化+16A+15mm超白钢化", True),
    ("6mm钢化+12Ar+6mm钢化", True),
    ("6mm钢化+16A黑铝(结)+6mm钢化", True),
    ("8mm超白钢化+1.52PVB(透明)+8mm超白钢化", False),
    ("15mm超白钢化", False),
])
def test_a_plain_air_cavity_counts_as_insulated(config, want) -> None:
    assert ai_form._is_insulated([{"product_config": config}]) is want                     # noqa: SLF001


def test_factory_defaults_for_an_air_cavity_without_the_word_insulated() -> None:
    from bll.rules import program

    items = [{"product_config": "8mm超白钢化+1.9PVB(透明)+8mm超白双银Low-E钢化+16A+15mm超白钢化"}]
    got = program.apply([R30, R31], "精磨四边。\n夹层：PVB透明胶片；", "", items, "contract_flat")
    assert "中空：折弯铝条，黑色结构胶；" in got.requirements.splitlines()


# ---------------------------------------------------------------- 认不出的那一种：缺漏确认窗里问

def _built():
    obj = {"customer": "某某建材有限公司", "requirements": "精磨四边。\n中空：折弯铝条，胶深18mm，充氩气；",
           "items": [{"product_config": "19超白+15AR+19超白钢化中空", "glass_no": "一层东侧", "height_mm": 4565,
                      "width_mm": 1576, "qty": 1, "unit_price": 430},
                     {"product_config": SOAK, "glass_no": "二层北侧", "height_mm": 3200, "width_mm": 4990, "qty": 2,
                      "unit_price": 560}]}
    kwargs = dict(layout_key="contract_flat", blank_keys=[], needs_pickup=False, source_text=f"{SOAK}\n{GLUE}")
    out = FormResult()
    out.prebuild = {"obj": dict(obj), "kwargs": kwargs}
    ai_form._build(out, obj, **kwargs)                                                     # noqa: SLF001
    return out


def test_an_unreadable_product_name_is_asked_not_guessed() -> None:
    out = _built()
    printed = out.data["items"][1]["product_config"]
    assert printed == "12mm超白钢化均质+15Ar(结)+8mm超白钢化均质+125R+12mm超白钢化均质", "认不出的那一层程序不替人改，别的照补"
    assert out.config_asks == [(ai_form.CONFIG_ASK + "0", "产品名称（二层北侧）", [printed])]
    assert out.data["items"][0]["product_config"] == "19mm超白钢化+15Ar(结)+19mm超白钢化"
    assert "均质：" not in out.data["requirements"], "有一种认不出：均质那一行程序不写"


def test_the_answer_replaces_that_kind_and_the_program_finishes_the_name() -> None:
    out = _built()
    values, data = ai_form.rebuild(out, {ai_form.CONFIG_ASK + "0": "12超白钢化均质+15AR+8超白钢化均质+12AR+12超白钢化均质"})
    assert data["items"][1]["product_config"] == "12mm超白钢化均质+15Ar(结)+8mm超白钢化均质+12Ar(结)+12mm超白钢化均质"
    assert data["items"][0]["product_config"] == "19mm超白钢化+15Ar(结)+19mm超白钢化", "别的那一种不动"
    assert "均质：三玻两腔的玻璃均质处理；" in data["requirements"].splitlines()


def test_leaving_it_empty_prints_what_the_program_printed() -> None:
    out = _built()
    assert ai_form.rebuild(out, {ai_form.CONFIG_ASK + "0": ""}) is None


def test_plan_asks_carry_the_product_name_question_with_an_empty_box() -> None:
    from bll.formats import any_export
    from bll.formats.excel_layouts import load_layout

    out = _built()
    asks = any_export._plan_asks(out, load_layout("contract_flat"))                       # noqa: SLF001
    assert (ai_form.CONFIG_ASK + "0", "产品名称（二层北侧）", "") in asks


def test_render_plan_rebuilds_with_the_answer(tmp_path) -> None:
    import openpyxl

    from bll.formats import any_export

    out = _built()
    plan = any_export.DocPlan(layout_key="contract_flat", title="加工承揽合同（不附明细）")
    plan.form, plan.ok = out, True
    path, _said = any_export.render_plan(
        plan, out_path=tmp_path / "c.xlsx",
        filled={ai_form.CONFIG_ASK + "0": "12超白钢化均质+15AR+8超白钢化均质+12AR+12超白钢化均质"})
    cells = [str(c.value) for row in openpyxl.load_workbook(path).active.iter_rows() for c in row if c.value]
    assert any("12mm超白钢化均质+15Ar(结)+8mm超白钢化均质+12Ar(结)+12mm超白钢化均质" in c for c in cells)
    assert not any("125R" in c for c in cells)
