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
from tests.every_row import every_row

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
    from tests.probes_column_map import read as parse_material_list

    ml = parse_material_list(str(_summary_sheet(tmp_path / "汇总.xlsx")))
    lines = [ln for s in ml.sheets for ln in s.lines]
    assert [ln.glass_no for ln in lines] == ["一层东侧", "一层东侧", "一层西侧", "二层西侧"]
    assert [ln.product_config for ln in lines] == ["19超白+15AR+19超白钢化中空"] * 3 + ["12+12AR+12超白钢化中空玻璃"]
    assert [(ln.height_mm, ln.width_mm, ln.qty) for ln in lines][0] == (4565, 1576, 1)
    assert [ln.unit_price for ln in lines] == [430, 430, 430, 290], "单价取合同价那一列，不取实际价"


def test_without_merged_cells_an_empty_config_is_not_guessed(tmp_path) -> None:
    from tests.probes_column_map import read as parse_material_list

    ml = parse_material_list(str(_summary_sheet(tmp_path / "汇总.xlsx", merged=False)))
    lines = [ln for s in ml.sheets for ln in s.lines]
    assert [ln.product_config for ln in lines][:3] == ["19超白+15AR+19超白钢化中空", "", ""], \
        "没合并的空格子不当作上一行的配置（那是猜）"


def test_the_actual_price_column_is_used_only_without_a_contract_price(tmp_path) -> None:
    from tests.probes_column_map import read as parse_material_list

    header = ["玻璃配置", "宽（mm）", "高（mm）", "数量（块）", "使用部位", "实际价"]
    rows = [["6+12A+6", 1000, 2000, 1, "一层", 199]]
    ml = parse_material_list(str(_summary_sheet(tmp_path / "汇总.xlsx", header=header, rows=rows, merged=False)))
    assert [ln.unit_price for s in ml.sheets for ln in s.lines] == [199]


def test_a_real_number_column_still_wins_over_the_position(tmp_path) -> None:
    from tests.probes_column_map import read as parse_material_list

    header = ["编号", "玻璃配置", "宽（mm）", "高（mm）", "数量（块）", "使用部位"]
    rows = [["BL-01", "6+12A+6", 1000, 2000, 1, "一层"]]
    ml = parse_material_list(str(_summary_sheet(tmp_path / "汇总.xlsx", header=header, rows=rows, merged=False)))
    assert [ln.glass_no for s in ml.sheets for ln in s.lines] == ["BL-01"]


def test_a_sheet_whose_config_column_is_named_otherwise(tmp_path) -> None:
    """组8 的料单（「材料编号 | 规格型号 | 宽（W）| 高（H）」）：原先词表认不出「规格型号」是玻璃配置，读出来一行产品名称都没有，
    只好整份交给模型（2026-11-01 组10 那条「只认带玻璃配置列的表」）。第三笔起哪一列是配置由模型认，照读、配置照抄；
    那条闸是给词表读法的，跟着词表一起删了。"""
    from tests.probes_column_map import read as parse_material_list

    header = ["序号", "材料编号", "规格型号", "宽（W）", "高（H）", "数量", "面积"]
    rows = [[1, "N-BL-06", "12+12Ar+12", 1784, 5719, 1, 10.2]]
    ml = parse_material_list(str(_summary_sheet(tmp_path / "料单.xlsx", header=header, rows=rows, merged=False)))
    assert [(ln.glass_no, ln.product_config) for s in ml.sheets for ln in s.lines] == [("N-BL-06", "12+12Ar+12")]
    header = ["玻璃配置", "宽度", "高度", "数量（块）", "使用部位"]
    rows = [["6+12A+6", 1000, 2000, 1, "一层"]]
    ml = parse_material_list(str(_summary_sheet(tmp_path / "汇总2.xlsx", header=header, rows=rows, merged=False)))
    assert [ln.glass_no for s in ml.sheets for ln in s.lines] == ["一层"]
    header = ["使用部位", "宽度", "高度", "数量"]
    ml = parse_material_list(str(_summary_sheet(tmp_path / "汇总3.xlsx", header=header,
                                                rows=[["一层", 1000, 2000, 1]], merged=False)))
    assert [(ln.glass_no, ln.product_config) for s in ml.sheets for ln in s.lines] == [("一层", "")]   # 原件没写，不猜


def test_our_own_glass_takeoff_sheet_is_still_left_to_the_model(tmp_path, monkeypatch) -> None:
    """程序自己出的「玻璃尺寸统计」表头是「部位」（写的是栏板玻璃、门扇玻璃这种类别，不当编号，提示词规矩 3），
    宽高写「缺数据」的那一片缺省读法不收：照实说少收了几片，整理页不拿程序读的这一份接管（不然悄悄少一片）。"""
    from bll.formats import column_map, sheet_facts
    from bll.formats.glass_takeoff import _DETAIL_COLS  # noqa: PLC2701
    from tests.probes_column_map import answer
    from tests.test_sheet_facts_selfcheck import _Content

    assert "部位" in _DETAIL_COLS
    rows = [[1, "LM-01", "西立面", "栏板玻璃", "8+1.52PVB+8", 740, 2020, 2],
            [2, "LM-01", "西立面", "门扇玻璃", "8+1.52PVB+8", "缺数据", 2020, 1]]
    path = _summary_sheet(tmp_path / "统计.xlsx", header=list(_DETAIL_COLS)[:8], rows=rows, merged=False)
    table = {"tables": [{"sheet": "汇总", "header_row": 1, "columns": {   # 模型照提示词认的样子：「部位」不当编号
        "seq": "序号", "drawing_no": "图号", "product_config": "玻璃配置", "width_mm": "宽 W(mm)", "height_mm": "高 H(mm)",
        "qty": "数量(块)"}}]}
    unsized = {"items": [{"sheet": "汇总", "row": 3, "kind": "unsized"}]}

    def model(prompt: str) -> dict:
        return unsized if "不是一片玻璃" in prompt else table

    got = column_map.read_material(path, ask=model, ask_rows=model)
    assert got.ok
    assert [(ln.glass_no, ln.drawing_no, ln.width_mm) for s in got.ml.sheets for ln in s.lines] == [("", "LM-01", 740.0)]
    assert "表里有 1 片玻璃宽高没写成数，没收进来。" in got.ml.warnings
    wide = column_map.read_material(path, ask=model, ask_rows=model, with_unsized=True)
    assert [ln.width_mm for s in wide.ml.sheets for ln in s.lines] == [740.0, None]
    monkeypatch.setattr(column_map, "ask_model", model)
    assert not sheet_facts.collect(_Content(path)).has_rows
    assert not sheet_facts.collect(_Content(path), ask=answer).has_rows       # 替身认不出没有编号列的表：也不接管


@every_row("head, want", [
    ("高（mm）", "height_mm"), ("高(mm)", "height_mm"), ("高H", "height_mm"), ("高", "height_mm"),
    ("宽（mm）", "width_mm"), ("宽W(mm)", "width_mm"), ("宽度W（mm）", "width_mm"),
    ("宽边", None), ("高差", None), ("高温", None),
])
def test_single_character_height_and_width_headers(head, want) -> None:
    from bll.parsers.registry import _header_cell  # noqa: PLC2701 - 判档留着的那份表头词（原在 piece_table，2026-12-18 挪来）

    cols: dict = {}
    _header_cell(head, cols, 3)
    assert ({v: k for k, v in cols.items()}.get(3) if want else cols.get("height_mm", cols.get("width_mm"))) == want


# ---------------------------------------------------------------- 产品名称

def test_glue_depth_means_structural_sealant() -> None:
    assert sheet_facts.structural_said(GLUE)
    assert sheet_facts.structural_said("结构胶深8mm")
    assert not sheet_facts.structural_said("不用结构胶，胶深12mm")
    assert not sheet_facts.structural_said("胶片厚度1.52")
    got, added = sheet_facts.source_marks("19mm超白钢化+15Ar+19mm超白钢化", GLUE)
    assert got == "19mm超白钢化+15Ar(结)+19mm超白钢化" and added == ["(结)"]


@every_row("src, want", [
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


def test_the_sealant_mark_only_goes_on_a_layer_the_program_reads_as_a_spacer() -> None:
    """2026-12-18 全量真跑：模型在认不出的「125R」后面也写了 (结)，原件写了胶深，闸原先整串放行。
    「125R」是什么程序不猜（11-01 拍板），(结) 只许添在统一拆层器认得出的中空层上；只去掉那一截，别的照收。"""
    dst = "12mm超白钢化均质+15Ar(结)+8mm超白钢化均质+125R(结)+12mm超白钢化均质"
    assert sheet_facts._config_safe(SOAK, dst, GLUE) != ""                                # noqa: SLF001
    assert sheet_facts._config_safe(SOAK, dst, "结构胶打 18mm") != "", "原件写了结构胶也一样"  # noqa: SLF001
    rows = [{"product_config": SOAK, "glass_no": "汉威大厦二层西区北侧"}]
    n, _ = sheet_facts.apply_config_names(rows, [{"原文": SOAK, "写成": dst}], cfg={}, context=f"{SOAK}\n{GLUE}")
    assert n == 1
    assert rows[0]["product_config"] == "12mm超白钢化均质+15Ar(结)+8mm超白钢化均质+125R+12mm超白钢化均质"
    # 括号里自己带「/」「+」的照样整段去核（按括号找、再看它在哪一层，不先按「+」切开）
    got, dropped = sheet_facts._drop_unsupported_parens(                                  # noqa: SLF001
        "12mm超白钢化(LOW-E/双银)+12A(结)+12mm超白钢化", "12超白钢化+12A+12超白钢化", GLUE)
    assert got == "12mm超白钢化+12A(结)+12mm超白钢化" and dropped == ["LOW-E/双银"]


# ---------------------------------------------------------------- 均质那一行

GROUP10 = ["19mm超白钢化+15Ar(结)+19mm超白钢化", "12mm超白钢化+15Ar(结)+12mm超白钢化",
           "12mm超白钢化均质+15Ar(结)+8mm超白钢化均质+12Ar(结)+12mm超白钢化均质", "12mm超白钢化+12Ar(结)+12mm超白钢化"]


@every_row("configs, want", [
    (GROUP10, "三玻两腔的玻璃均质处理"),
    (["8mm白玻弯半钢化+3.04PVB(透明)+8mm白玻弯半钢化+16A黑铝(结)+10mm白玻弯钢化均质"], "10mm全钢化做均质处理"),
    (["10mm超白钢化均质+1.52SGP(透明)+10mm超白钢化均质"], "10mm全钢化做均质处理"),
    (GROUP10[:2], ""),                                      # 一种都没做
    ([GROUP10[0], "8mm超白半钢化均质+12A+8mm超白钢化"], ""),  # 半钢化均质：程序不写
    # 两片玻璃中间认不出的那一层（「125R」），整块玻璃没有胶片、另有一层中空层：当中空层数，照样是三玻两腔
    # （2026-11-02 用户「125R要修」；员工合同写「三玻两腔的玻璃均质处理」）
    ([GROUP10[0], SOAK], "三玻两腔的玻璃均质处理"),
    (GROUP10[:2] + ["12mm超白钢化均质+15Ar(结)+8mm超白钢化均质+125R+12mm超白钢化均质"] + GROUP10[3:],
     "三玻两腔的玻璃均质处理"),
    # 整块玻璃写着胶片：认不出的那一层可能是胶片，数不清几玻几腔，程序不写
    ([GROUP10[0], "12mm超白钢化均质+1.52PVB+8mm超白钢化均质+125R+12mm超白钢化均质"], ""),
    # 一层中空层都认不出：不知道是不是中空玻璃，程序不写
    ([GROUP10[0], "12mm超白钢化均质+125R+12mm超白钢化均质"], ""),
    # 认不出的是一片玻璃（「6C…」）：照旧不写
    ([GROUP10[0], "6C超白钢化均质+12A+6mm超白钢化均质"], ""),
    (["6mm超白钢化均质+12A+6mm超白钢化均质", "8mm超白钢化均质+12A+8mm超白钢化均质"], "6mm、8mm全钢化做均质处理"),
])
def test_heat_soak_text(configs, want) -> None:
    assert sheet_facts.heat_soak_text(configs) == want


@every_row("config, want", [
    ("12mm超白钢化均质+15Ar(结)+8mm超白钢化均质+125R+12mm超白钢化均质", "三玻两腔"),
    ("12mm超白钢化均质+15Ar(结)+8mm超白钢化均质+12Ar(结)+12mm超白钢化均质", "三玻两腔"),
    ("12mm超白钢化+10*2+12mm超白钢化+12A+6mm钢化", ""),        # 「10*2」几片连着写：不当中空层
    ("8mm钢化+125R+8mm钢化+12A+8mm钢化夹胶", ""),             # 写着夹胶：那一层可能是胶片
    ("6mm钢化+0.76+6mm钢化+125R+6mm钢化", ""),                # 「0.76」只写了胶片厚度、像一片玻璃：不数
])
def test_structure_label_counts_an_unreadable_middle_layer_of_an_insulated_unit(config, want) -> None:
    assert sheet_facts.structure_label(config) == want
    if want:
        assert sheet_facts.unreadable_layers(config) in ([], ["125R"]), "那一层照样记成认不出（缺漏确认窗照旧问）"


def _items(configs=GROUP10):
    return [{"product_config": c, "glass_no": f"部位{i}", "height_mm": 3200, "width_mm": 2000, "qty": 1, "unit_price": 300}
            for i, c in enumerate(configs)]


@every_row("req, want", [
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


@every_row("req, want", [
    # 2026-11-02 真跑第三遍：模型写了两行「中空：」，后一行说的前一行都有了——后一行拿掉
    ("精磨四边。\n中空：折弯铝条，黑色结构胶，胶深18mm，充氩气；\n中空：充氩气，胶深18mm；\n此单价含税含运费。",
     "精磨四边。\n中空：折弯铝条，黑色结构胶，胶深18mm，充氩气；\n此单价含税含运费。"),
    ("中空：暖边条，黑色结构胶，充氩气；飞边见图纸；\n中空：暖边，飞边见图纸；",
     "中空：暖边条，黑色结构胶，充氩气；飞边见图纸；"),
    # 后一行有前一行没有的：两行可能说的是两种玻璃，不动
    ("中空：折弯铝条，黑色结构胶，充氩气；\n中空：暖边条，灰色结构胶；",
     "中空：折弯铝条，黑色结构胶，充氩气；\n中空：暖边条，灰色结构胶；"),
])
def test_a_repeated_insulating_line_is_dropped_only_when_nothing_new(req, want) -> None:
    assert ai_form._tidy_insulating(req, _items(GROUP10[:1])) == want                     # noqa: SLF001


def test_heat_soak_line_with_the_unreadable_cavity_of_group10() -> None:
    """2026-11-02 真跑「优化转换规则」组10 那一份试转：产品名称照原样留着「125R」（缺漏确认窗问），模型写的那一行
    「12mm超白钢化、8mm超白钢化均质处理」换成员工合同那一句。"""
    configs = GROUP10[:2] + ["12mm超白钢化均质+15Ar(结)+8mm超白钢化均质+125R+12mm超白钢化均质"] + GROUP10[3:]
    req = "精磨四边。\n钢化：打CCC标+代码；\n均质：12mm超白钢化、8mm超白钢化均质处理；\n中空：折弯铝条；"
    assert ai_form._heat_soak_line(req, _items(configs)) == (                              # noqa: SLF001
        "精磨四边。\n钢化：打CCC标+代码；\n均质：三玻两腔的玻璃均质处理；\n中空：折弯铝条；")


# ---------------------------------------------------------------- 粘附框谁提供：原件没说就不写

@every_row("line, src, want", [
    ("中空：折弯铝条，黑色结构胶，胶深18mm，充氩气，粘附框由客户提供；", "副框编号 长度 数量\n" + GLUE,
     "中空：折弯铝条，黑色结构胶，胶深18mm，充氩气；"),
    # 原文带着「暖边」：原件一个暖边字都没有时暖边条本身也会被拿掉（2026-11-14 武清），这几条测的是粘附框
    ("中空：暖边条，黑色结构胶，充氩气；飞边见图纸；粘附框，附框由客户提供；", "12Ar(暖边) 含税含运费",
     "中空：暖边条，黑色结构胶，充氩气；飞边见图纸；"),
    ("中空：暖边条，黑色结构胶，充氩气，粘附框由客户提供；", "12Ar(暖边) 这副框到时候我给你快递过去",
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


@every_row("config, want", [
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


# ---------------------------------------------------------------- 中空那一行的宽度、重复的中空行、没有夹胶的「夹层：」（2026-11-02 真跑）

@every_row("req, want", [
    ("精磨四边。\n中空：15Ar铝条，胶深18mm，充氩气；", "精磨四边。\n中空：铝条，胶深18mm，充氩气；"),
    ("中空：16Ar，黑色结构胶；", "中空：黑色结构胶；"),
    ("中空：12A暖边条，黑色结构胶；飞边见图纸；", "中空：暖边条，黑色结构胶；飞边见图纸；"),
    ("钢化：打CCC标+代码；\n均质：12mm全钢化做均质处理；", "钢化：打CCC标+代码；\n均质：12mm全钢化做均质处理；"),  # 别的行不动
])
def test_gap_widths_are_taken_off_the_insulating_line(req, want) -> None:
    assert ai_form._strip_gap_widths(req) == want                                         # noqa: SLF001


def test_two_insulating_lines_per_product_become_the_staff_line() -> None:
    """真跑第 1 遍：「中空：15Ar铝条，胶深18mm，充氩气；」「中空：12Ar铝条，胶深18mm，充氩气；」两行，本厂的铝条写法没补上。"""
    obj = {"customer": "某某建材有限公司",
           "requirements": "精磨四边。\n中空：15Ar铝条，胶深18mm，充氩气；\n中空：12Ar铝条，胶深18mm，充氩气；",
           "items": [{"product_config": c, "glass_no": f"部位{i}", "height_mm": 3200, "width_mm": 2000, "qty": 1,
                      "unit_price": 300} for i, c in enumerate(GROUP10)]}
    out = FormResult()
    ai_form._build(out, obj, layout_key="contract_flat", blank_keys=[], needs_pickup=False,  # noqa: SLF001
                   source_text=GLUE, program_rules=[R30, R31])
    lines = out.data["requirements"].splitlines()
    assert [ln for ln in lines if ln.startswith("中空")] == ["中空：折弯铝条，黑色结构胶，胶深18mm，充氩气；"]


@every_row("configs, source, kept", [
    (GROUP10, GLUE, False),                                                   # 四种中空玻璃、没有夹胶：拿掉
    (GROUP10 + ["8mm超白钢化+1.52PVB(透明)+8mm超白钢化"], GLUE, True),        # 有一种夹胶：留着
    (GROUP10, GLUE + "，中间夹PVB", True),                                     # 原文提到胶片：留着
    (GROUP10 + [""], GLUE, True),                                             # 有一行没读出产品名称：说不准，不动
])
def test_a_laminate_line_needs_a_laminated_product(configs, source, kept) -> None:
    req = "精磨四边。\n夹层：PVB透明胶片；\n中空：折弯铝条；"
    items = [{"product_config": c} for c in configs]
    got = ai_form._drop_laminate_line(req, items, source)                                  # noqa: SLF001
    assert ("夹层：PVB透明胶片；" in got.splitlines()) is kept
    assert "中空：折弯铝条；" in got.splitlines()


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
    # 认不出的那一层夹在两片玻璃中间、整块是中空玻璃：均质那一行照数得清的片数腔数写（2026-11-02 用户「125R要修」）
    assert "均质：三玻两腔的玻璃均质处理；" in out.data["requirements"].splitlines()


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


# ---------------------------------------------------------------- 副框清单：原件没写价钱不列、根数不当米数（2026-11-02）
# 用户「副框问题要修」：「优化转换规则」真跑组10，料单 Sheet2 只列了副框编号 / 长度 / 数量、一个价钱都没有，模型照它写了五行
# 「副框共计8米」（数量当成了米数），没有单价也没有金额，合计、定金、余款跟着全空；员工合同一行副框都不写

SHEET2 = "副框编号 长度 数量\n1 5990 8\n2 5885 6\n3 1720 8\n4 1670 2\n5 1045 4"


def _frame_rows(price=None, unit="米"):
    return [{"name": "副框", "qty": q, "unit": unit, "unit_price": price, "amount": None} for q in (8, 6, 8, 2, 4)]


def _contract(extras, source, *, deposit=None):
    obj = {"customer": "某某建材有限公司", "requirements": "精磨四边。",
           "items": [{"product_config": "19超白+15AR+19超白钢化中空", "glass_no": "一层东侧", "height_mm": 4565,
                      "width_mm": 1576, "qty": 1, "unit_price": 430}],
           "extras": extras}
    if deposit is not None:
        obj["deposit"] = deposit
    out = FormResult()
    ai_form._build(out, obj, layout_key="contract_flat", blank_keys=[], needs_pickup=False,     # noqa: SLF001
                   source_text=source)
    return out


def test_a_frame_list_without_any_price_is_not_charged() -> None:
    out = _contract(_frame_rows(), f"{GLUE}\n{SHEET2}")
    assert out.data["contract_extras"] == [], "原件没写副框的价钱：附加计费里不列"
    assert out.data["total_amount"] is not None, "合计照逐片加出来（原先五行没价的副框把合计弄空了）"
    assert any("原文没写价钱，没列" in f for f in out.flags)


def test_a_quoted_frame_price_is_kept_but_piece_counts_are_not_meters() -> None:
    out = _contract(_frame_rows(), f"{GLUE}\n副框45元/米\n{SHEET2}")
    rows = out.data["contract_extras"]
    assert len(rows) == 1, "按副框编号拆开写的五行是同一笔按米收的钱：并成一行"
    assert rows[0]["unit_price"] == 45 and rows[0]["qty"] is None, "8、6 是副框的根数，不是米数"
    assert out.frame_ask is not None, "米数交给缺漏确认窗问（原文没写粘哪几条边）"


def test_meters_written_in_the_source_are_kept() -> None:
    rows = [{"name": "粘附框", "qty": 156.55, "unit": "米", "unit_price": 45, "amount": None}]
    out = _contract(rows, f"{GLUE}\n粘附框共计156.55米，45元/米")
    assert out.data["contract_extras"][0]["qty"] == 156.55
    assert out.data["contract_extras"][0]["amount"] == 7044.75


def test_a_frame_price_not_in_the_source_is_not_used() -> None:
    out = _contract(_frame_rows(price=45), f"{GLUE}\n{SHEET2}")
    assert out.data["contract_extras"] == [], "单价原文里找不到：不采用，一个价钱都没有就不列"


def test_frame_rows_written_per_piece_without_a_price_go_too() -> None:
    """同日第二遍真跑：模型把单位写成「个」（「副框共计8个」），只认「米」的那一版又绕过去了，合计照样空着。"""
    rows = [{"name": f"副框共计{q}个", "qty": q, "unit": "个", "unit_price": None, "amount": None} for q in (8, 6, 8, 2, 4)]
    out = _contract(rows, f"{GLUE}\n{SHEET2}")
    assert out.data["contract_extras"] == []
    assert out.data["total_amount"] is not None
    assert any("附加计费「副框」原文没写价钱，没列。" == f for f in out.flags), out.flags
    priced = [{"name": "副框", "qty": 28, "unit": "个", "unit_price": 10, "amount": None}]
    out = _contract(priced, f"{GLUE}\n副框10元一个\n{SHEET2}")
    assert out.data["contract_extras"][0]["amount"] == 280, "按个收、原文写了价钱的照算"


def test_without_source_text_only_the_priceless_rows_go() -> None:
    rows = [{"name": "粘附框", "qty": 156.55, "unit": "米", "unit_price": 45, "amount": None},
            {"name": "副框", "qty": 8, "unit": "米", "unit_price": None, "amount": None}]
    out = _contract(rows, "")
    assert [r["name"] for r in out.data["contract_extras"]] == ["粘附框"], "整份扫描件直发、没有原文可查：照模型交的"
    assert out.data["contract_extras"][0]["qty"] == 156.55


@every_row("text, value, want", [
    ("粘附框共计156.55米", 156.55, True), ("156.55 m", 156.55, True), ("30延米", 30, True),
    ("长度5990毫米", 5990, False), ("12平方米", 12, False), ("156.55mm", 156.55, False), ("156.55m²", 156.55, False),
    ("1 5990 8", 8, False),
])
def test_meters_said(text, value, want) -> None:
    assert ai_form._meters_said(value, text) is want                                        # noqa: SLF001
