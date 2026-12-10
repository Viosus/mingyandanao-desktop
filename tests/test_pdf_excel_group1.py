"""照原样排版：拿原格式转换组1（信义玻璃外协订单，4 页扫描件：两张订单表 + 两张加工图）对着厂里自己的 Excel 校出来的
那几处（2026-11-02 用户：「根据 docs/比对组/原格式转换组1 里的文件，改进原格式转换功能」「主要是输出的一些格式，
和字体细节要借鉴正确输出」「划掉就直接用 excel 里面的划掉就行了」）。真文件是客户单据、不进 git，这里全用现造的。

- 大字标题的竖笔、签名的长笔画不当格子线（`anchored`），图纸上只接一头的引出线照留；
- 一两个数字按墨迹高估字号（「1」不再估成 5 号把一行表格切成三行），按高估的中文除掉这一页洇开的比例，西文不除；
- 整份几页的字号一起并档；头尾的全角标点不按一个字宽估；
- 中文旁边的半角标点换全角；模型标 ~ 的字写成删除线、不判粗体；只有 # 号的当图；贴着页边的小脏点擦掉；
- 叠着的几块图并成一张（logo）；
- 排版：同一格里空得不开的两截接成一段、页码写成 Excel 的页脚、格子外的字借现成的列边界（写成缩进）、
  扫描页往里缩的字写成缩进、不另劈一列；整数用常规格式。PDF 文字层那一路不借边界、不接段。
"""

from __future__ import annotations

import numpy as np
import pytest

from bll.formats import pdf_excel as pe
from bll.formats import pdf_excel_scan as S


# ---------------------------------------------------------------- 线

def test_title_strokes_and_signature_strokes_are_not_grid_lines() -> None:
    w, h = 2341, 1657
    segs = [
        (True, 89.0, 68, 2289, 6.0), (True, 147.0, 69, 2289, 6.0),         # 标题那一行的上下两条线
        (True, 1287.5, 68, 2288, 7.0), (True, 1328.5, 68, 2288, 7.0),      # 落款那一行
        (False, 69.5, 86, 1332, 5.0), (False, 2285.0, 83, 1329, 6.0),      # 外框（够长）
        (False, 1145.5, 1284, 1331, 5.0),                                  # 落款行里一条真竖线：两头都穿过横线
        (False, 922.5, 95, 142, 1.0), (False, 1258.0, 93, 143, 4.0),       # 18 号粗体标题的竖笔：停在横线跟前
        (False, 311.0, 1292, 1343, 2.0),                                   # 签名：上头没到线、下头伸出去一大截
        (False, 1321.0, 1246, 1351, 4.0),                                  # 签名：两头都悬在半空
    ]
    kept = {round(s[1], 1) for s in S.anchored(segs, w, h) if not s[0]}
    assert kept == {69.5, 2285.0, 1145.5}, kept


def test_a_leader_line_touching_the_drawing_at_one_end_stays() -> None:
    w, h = 2341, 1657
    segs = [(False, 1000.0, 300, 900, 3.0),                                 # 图上的一条竖线（够长）
            (True, 400.0, 1000, 1180, 2.0)]                                 # 引出线：左头接着它、右头接字
    assert len(S.anchored(segs, w, h)) == 2


def test_a_broken_line_is_judged_as_one() -> None:
    w, h = 2341, 1657
    segs = [(True, 100.0, 100, 1000, 4.0), (True, 300.0, 100, 1000, 4.0),
            (False, 500.0, 98, 180, 4.0), (False, 500.5, 210, 302, 4.0)]    # 断成两截、各只接一头
    assert len([s for s in S.anchored(segs, w, h) if not s[0]]) == 2


# ---------------------------------------------------------------- 字号

def test_a_single_digit_is_sized_by_its_height_not_its_ink_width() -> None:
    # 序号「1」：墨迹宽 2.5pt、高 7.2pt。按宽估是 5 号，按高估 10 号
    assert S.font_size("1", 2.5, 7.2) >= 9.0
    assert S.font_size("17", 7.2, 6.5) >= 8.5


def test_trailing_full_width_punctuation_counts_less_than_a_whole_width() -> None:
    assert S.ink_ems("合计：") == pytest.approx(2.4)
    assert S.ink_ems("（天津）") == pytest.approx(2.8)
    assert S.font_size("合计：", 20.6, 8.6) >= 8.5          # 原先按三个字宽估成 7 号


def test_the_height_bias_is_measured_on_chinese_lines_only() -> None:
    lines = [("12超白单银XETG0060-T#2+12A+12超白彩釉#4双钢化中空", 210.0, 8.3)] * 4 + \
            [("贴标方式：在统一位置贴带有编号与规格的标签。", 203.0, 8.6)] * 3 + \
            [("BL-4#-C5-01", 47.5, 7.6)] * 5
    bias = S.height_bias(lines)
    assert set(bias) == {"cjk"} and 1.0 < bias["cjk"] < 1.2
    assert S.font_size("宽W", 13.3, 8.6, bias) < S.font_size("宽W", 13.3, 8.6)
    assert S.font_size("2227", 17.0, 6.1, bias) == S.font_size("2227", 17.0, 6.1)   # 纯数字不除
    assert S.height_bias(lines[:2]) == {}                    # 长行不够几行不算数


def test_sizes_are_snapped_to_the_most_common_one_nearby() -> None:
    raw = [8.5, 9.0, 9.0, 9.0, 9.5, 10.0, 8.0, 19.0, 15.5]
    caps = [1e9] * len(raw)
    out = S.snap_sizes(raw, caps)
    assert out[:7] == [9.0] * 7 and out[7:] == [19.0, 15.5]
    # 往大里并不超过按宽算的上限
    assert S.snap_sizes([8.0, 9.0, 9.0, 9.0], [8.4, 1e9, 1e9, 1e9])[0] == 8.4
    # 量得不准的那几行放宽
    assert S.snap_sizes([10.5, 9.0, 9.0, 9.0], [1e9] * 4, [1.5, 1.0, 1.0, 1.0])[0] == 9.0
    assert S.snap_sizes([10.5, 9.0, 9.0, 9.0], [1e9] * 4)[0] == 10.5
    assert S.snap_sizes([12.0, 9.0], [1e9, 1e9]) == [12.0, 9.0]   # 出现不到三次的不拿来当准


def test_sizes_are_snapped_across_the_pages_of_one_document() -> None:
    def page(sizes):
        g = pe.PageGrab(width=842, height=595)
        for k, sz in enumerate(sizes):
            g.lines.append(S.line_chars("天津信义", (10, 10 + 20 * k, 46, 18 + 20 * k), sz, False, ""))
        return g

    a, b = page([9.0, 9.0, 9.0, 8.5]), page([8.5, 9.0])
    S.snap_doc_sizes([a, b])
    assert {c.size for g in (a, b) for line in g.lines for c in line} == {9.0}


# ---------------------------------------------------------------- 认出来的字

@pytest.mark.parametrize("text, want", [
    ("贴标方式: 在统一位置贴带有编号与规格的标签。", "贴标方式：在统一位置贴带有编号与规格的标签。"),
    ("装箱要求: 木箱包装。附箱卡, 注明内装玻璃编号及规格。", "装箱要求：木箱包装。附箱卡，注明内装玻璃编号及规格。"),
    ("发货地址: 信义玻璃(天津)有限公司", "发货地址：信义玻璃（天津）有限公司"),
    ("客户下单日期:2026-10-01", "客户下单日期:2026-10-01"),         # 冒号后面跟数字：厂里就这么写
    ("中空：(1)贴编号规格标于室外面;", "中空：(1)贴编号规格标于室外面；"),
    ("粗磨,小于500上机倒棱", "粗磨，小于500上机倒棱"),
    ("矩形数量 ：", "矩形数量："),
    ("矩形面积： m²", "矩形面积：m²"),
    ("JG-BL-C5-01", "JG-BL-C5-01"),
    ("A: 1, B: 2", "A: 1, B: 2"),                                   # 没有中文一个不动
])
def test_half_width_punctuation_next_to_chinese_becomes_full_width(text, want) -> None:
    assert S.cjk_punct(text) == want


def test_struck_text_marks_and_graphic_marks() -> None:
    assert S._struck("~飘边涂黑") == ("飘边涂黑", True)                           # noqa: SLF001
    assert S._struck("～飘边涂黑") == ("飘边涂黑", True)                          # noqa: SLF001
    assert S._struck("飘边涂黑") == ("飘边涂黑", False)                           # noqa: SLF001
    assert S._unstrike("^~GLASS\nHEIGHT") == ("^GLASS\nHEIGHT", True)            # noqa: SLF001
    assert S._unstrike("~|备注") == ("|备注", True)                              # noqa: SLF001
    assert S._unstrike("2~5") == ("2~5", False)                                  # noqa: SLF001
    assert S._graphic("##") and S._graphic("#") and S._graphic("＃")              # noqa: SLF001
    assert not S._graphic("#4双钢化") and not S._graphic("")                     # noqa: SLF001


def test_the_prompt_asks_for_a_tilde_on_crossed_out_text() -> None:
    assert "~" in S._SHEET_PROMPT and "划掉" in S._SHEET_PROMPT                   # noqa: SLF001
    numbers = [ln.strip()[:2] for ln in (S._SHEET_PROMPT + S._WORD_RULES).splitlines()   # noqa: SLF001
               if ln.strip()[:1].isdigit()]
    assert numbers == ["1.", "2.", "3.", "4.", "5.", "6.", "7."]


def test_struck_text_is_written_with_strikethrough_and_not_bold(tmp_path) -> None:
    g = pe.PageGrab(width=842, height=595)
    g.rules = [pe._Rule(True, 100, 50, 300, 0.75, ""), pe._Rule(True, 130, 50, 300, 0.75, ""),   # noqa: SLF001
               pe._Rule(False, 50, 100, 130, 0.75, ""), pe._Rule(False, 300, 100, 130, 0.75, "")]  # noqa: SLF001
    g.lines.append(S.line_chars("飘边涂黑", (150, 110, 190, 119), 9.0, False, "", strike=True))
    wb, _stats = pe.build_workbook([g], pe.load_params())
    cell = next(c for row in wb.worksheets[0].iter_rows() for c in row if c.value == "飘边涂黑")
    assert cell.font.strike and not cell.font.b


# ---------------------------------------------------------------- 图、脏点

def test_overlapping_pictures_are_merged_into_one() -> None:
    boxes = [(26, 32, 84, 46), (99, 53, 54, 25), (117, 41, 157, 37), (271, 32, 13, 13), (500, 500, 10, 10)]
    out = S.merge_overlaps(boxes)
    assert sorted(out) == [(26, 32, 258, 46), (500, 500, 10, 10)]    # logo 连 ® 并成一张，离得远的不并


def test_small_specks_touching_the_page_edge_are_wiped() -> None:
    mask = np.zeros((200, 300), np.uint8)
    mask[100:103, 0:3] = 255                            # 左边沿一个小黑点
    mask[50:70, 100:120] = 255                          # 页中间的一个字
    mask[0:120, 290:300] = 255                          # 贴着边、又大的（页边的阴影）不擦
    out = S.edge_specks_off(mask, 20.0)
    assert out[101, 1] == 0 and out[60, 110] == 255 and out[60, 295] == 255


# ---------------------------------------------------------------- 排版

def _boxed(text: str, x0: float, x1: float, top: float = 110, size: float = 9.0):
    return S.line_chars(text, (x0, top, x1, top + size * 0.9), size, False, "")


def _frame(grab, left=24.8, right=822.0, top=100.0, bottom=130.0):
    grab.rules += [pe._Rule(True, top, left, right, 0.75, ""), pe._Rule(True, bottom, left, right, 0.75, ""),  # noqa: SLF001
                   pe._Rule(False, left, top, bottom, 0.75, ""), pe._Rule(False, right, top, bottom, 0.75, "")]  # noqa: SLF001


def _texts(plan) -> list:
    return ["".join(c.ch for c in cell.seg.chars) for cell in plan.cells]


def test_two_runs_close_together_in_one_cell_become_one() -> None:
    g = pe.PageGrab(width=842, height=595)
    _frame(g)
    g.lines.append(_boxed("备", 29.2, 36.0))
    g.lines.append(_boxed("注：切割、磨边：粗磨", 56.2, 146.0))
    g.lines.append(_boxed("审核", 600.0, 618.0))                       # 隔着半张纸：不接
    plan = pe.layout(g, pe.load_params())
    texts = _texts(plan)
    assert "备　　注：切割、磨边：粗磨" in texts and "审核" in texts


def test_a_chinese_label_and_a_latin_value_are_joined_with_ascii_spaces() -> None:
    g = pe.PageGrab(width=842, height=595)
    _frame(g, right=412.0)
    g.lines.append(_boxed("订单名称：", 167.8, 208.8))
    g.lines.append(_boxed("TY-朝阳金茂", 220.0, 271.4))
    plan = pe.layout(g, pe.load_params())
    assert _texts(plan) == ["订单名称：  TY-朝阳金茂"]
    assert plan.cells[0].h == "center"


def test_runs_from_a_text_layer_pdf_are_not_joined() -> None:
    g = pe.PageGrab(width=842, height=595)
    _frame(g)
    g.chars += [pe._Char("备", 29, 36, 110, 119, 9, "宋体", False, False, ""),       # noqa: SLF001
                pe._Char("注", 56, 63, 110, 119, 9, "宋体", False, False, "")]       # noqa: SLF001
    plan = pe.layout(g, pe.load_params())
    assert sorted(_texts(plan)) == ["备", "注"]


def test_the_page_number_becomes_the_excel_footer(tmp_path) -> None:
    g = pe.PageGrab(width=842, height=595)
    _frame(g)
    g.lines.append(_boxed("合计：", 200, 228))
    g.lines.append(S.line_chars("第1页，共1页", (385.6, 562.7, 460.1, 572.4), 11.5, False, ""))
    plan = pe.layout(g, pe.load_params())
    assert _texts(plan) == ["合计："]
    assert plan.footer[:2] == ("center", "第&P页，共&N页")
    path = tmp_path / "x.xlsx"
    pe._write_sheet(pe.build_workbook([], pe.load_params())[0], "第1页", plan)    # noqa: SLF001 - 不抛
    wb, _stats = pe.build_workbook([g], pe.load_params())
    ws = wb.worksheets[0]
    assert ws.oddFooter.center.text == "第&P页，共&N页"
    assert ws.page_margins.footer == pytest.approx((595 - 572.4) / 72, abs=0.01)
    assert ws.page_margins.bottom >= ws.page_margins.footer
    wb.save(path)


@pytest.mark.parametrize("text, want", [
    ("第 2 页，共 5 页", "第 &P 页，共 &N 页"),
    ("第3页", "第&P页"),
    ("共5页 第2页", "共&N页 第&P页"),
    ("Page 2 of 5", "Page &P of &N"),
])
def test_page_number_wordings(text, want) -> None:
    g = pe.PageGrab(width=842, height=595)
    _frame(g)
    g.lines.append(S.line_chars(text, (385.0, 562.0, 460.0, 572.0), 11.0, False, ""))
    assert pe.layout(g, pe.load_params()).footer[1] == want


def test_a_number_inside_the_table_is_not_taken_for_a_page_number() -> None:
    g = pe.PageGrab(width=842, height=595)
    _frame(g, top=100, bottom=590)
    g.lines.append(S.line_chars("第3页", (385.0, 562.0, 420.0, 572.0), 11.0, False, ""))
    plan = pe.layout(g, pe.load_params())
    assert plan.footer is None and _texts(plan) == ["第3页"]


def test_free_text_borrows_an_existing_column_line_instead_of_cutting_one() -> None:
    g = pe.PageGrab(width=842, height=595)
    # 一张 3 列的表；表外上方一段手写编号，起点在中间那一列里
    for x in (24.8, 659.0, 721.6, 822.0):
        g.rules.append(pe._Rule(False, x, 100, 300, 0.75, ""))                     # noqa: SLF001
    for y in (100, 300):
        g.rules.append(pe._Rule(True, y, 24.8, 822.0, 0.75, ""))                   # noqa: SLF001
    g.lines.append(S.line_chars("007-15", (686.9, 13.3, 726.8, 27.7), 13.5, False, ""))
    plan = pe.layout(g, pe.load_params())
    assert len(plan.xs) == 4, plan.xs                                              # 没多劈出一条列边界
    cell = next(c for c in plan.cells if "".join(ch.ch for ch in c.seg.chars) == "007-15")
    assert cell.indent == pytest.approx(686.9 - 659.0)
    wb, _stats = pe.build_workbook([g], pe.load_params())
    ws = wb.worksheets[0]
    got = next(c for row in ws.iter_rows() for c in row if c.value and "007-15" in str(c.value))
    assert got.value == "007-15"                          # 值里不垫空格
    assert got.alignment.indent == 2                     # 缩进 28pt ≈ 两级（一级 = 宋体 12 的三个空格 = 18pt）
    assert pe.indent_level(0) == 0 and pe.indent_level(7) == 0 and pe.indent_level(18) == 1


def test_free_text_does_not_borrow_a_line_when_something_sits_in_between() -> None:
    g = pe.PageGrab(width=842, height=595)
    for x in (24.8, 600.0, 822.0):
        g.rules.append(pe._Rule(False, x, 100, 300, 0.75, ""))                     # noqa: SLF001
    for y in (100, 300):
        g.rules.append(pe._Rule(True, y, 24.8, 822.0, 0.75, ""))                   # noqa: SLF001
    g.lines.append(S.line_chars("A", (610.0, 13.0, 616.0, 25.0), 12.0, False, ""))
    g.lines.append(S.line_chars("B", (680.0, 13.0, 686.0, 25.0), 12.0, False, ""))
    plan = pe.layout(g, pe.load_params())
    b = next(c for c in plan.cells if c.seg.chars[0].ch == "B")
    assert b.indent == 0.0


def test_an_indented_scanned_cell_is_padded_with_spaces_not_split() -> None:
    g = pe.PageGrab(width=842, height=595)
    _frame(g, left=669.4, right=732.1, top=107.6, bottom=128.2)
    g.lines.append(_boxed("注意", 677.9, 711.0, top=114.1, size=8.5))
    plan = pe.layout(g, pe.load_params())
    assert len(plan.xs) == 2, plan.xs


def test_whole_numbers_are_written_in_general_format() -> None:
    assert pe.as_number("2227") == (2227, "General")
    assert pe.as_number("5.63") == (5.63, "0.00")


# ---------------------------------------------------------------- 第二轮（2026-11-03 用户：「还没解决的你想办法解决」）

@pytest.mark.parametrize("size, want", [
    (8.6, 9.0), (9.4, 9.0), (18.9, 18.0), (15.3, 15.0), (10.4, 10.5), (13.5, 14.0), (12.7, 12.0), (31.0, 31.0),
])
def test_measured_sizes_go_to_the_nearest_common_size(size, want) -> None:
    assert S.standard_size(size) == want


def test_a_cluster_takes_the_common_size_of_its_unrounded_middle() -> None:
    # 原件 9 号的正文量出来 8.6～9.5，取整之后出现最多的是 8.5：照没取整的中位数挑常用字号
    exact = [8.6, 8.6, 8.6, 8.6, 9.2, 9.4, 9.0, 18.9]
    raw = [round(v * 2) / 2 for v in exact]
    out = S.snap_sizes(raw, [1e9] * len(raw), None, exact)
    assert out[:7] == [9.0] * 7 and out[7] == 18.0


def test_short_row_borders_are_found_when_they_line_up_with_a_column() -> None:
    # 上面一张表（竖线 300、700、850，到 200 为止），隔开一截，下面一个 40 像素高的落款行
    ink = np.zeros((400, 1000), np.uint8)
    for y in (50, 200, 250, 290):
        ink[y - 1:y + 2, 50:950] = 255
    for x in (300, 700, 850):
        ink[50:201, x - 1:x + 2] = 255
    ink[250:291, 699:702] = 255                  # 落款行里跟上面那一列对齐的竖线：要找出来
    ink[252:289, 499:502] = 255                  # 一笔竖的，跟哪一列都对不上（签名）：不要
    ink[230:310, 849:852] = 255                  # 从格子外面一直划下来的一笔：穿出去了，不要
    segs = [(True, 50.0, 50, 950, 3.0), (True, 200.0, 50, 950, 3.0), (True, 250.0, 50, 950, 3.0),
            (True, 290.0, 50, 950, 3.0), (False, 300.0, 50, 201, 3.0), (False, 700.0, 50, 201, 3.0),
            (False, 850.0, 50, 201, 3.0)]
    got = S.short_verticals(ink, segs, 1600)
    assert [round(s[1]) for s in got] == [700], got
    assert got[0][2] == 250.0 and got[0][3] == 290.0


def test_doubtful_reads_are_picked_for_review() -> None:
    import numpy as np

    label = np.ones((1000, 2000), np.int32)
    label[100:200, 100:1900] = 2                 # 一个格子（表格里）
    boxes = [(0, 0, 2000, 1000), (100, 100, 1900, 200)]
    placed = [("钢化", (120, 120, 160, 145), 0, False), ("2227", (300, 120, 340, 145), 0, False),
              ("回厂", (400, 120, 440, 145), 0, False),
              ("飘边涂黑", (500, 120, 600, 145), 0, True),        # 划掉的
              ("007-15", (1500, 20, 1610, 60), 0, False),          # 表格外面、比正文高出一截
              ("合计", (700, 120, 740, 145), 0, False)]
    picks = S.review_targets(placed, label, boxes, 2000, 1000)
    assert picks == [3, 4]


def test_handwriting_inside_a_cell_is_offered_for_review_but_not_beside_a_centred_title() -> None:
    import numpy as np

    h, w = 1000, 2000
    label = np.ones((h, w), np.int32)
    label[100:150, 100:1900] = 2                 # 落款那一行
    label[300:360, 100:1900] = 3                 # 标题那一行
    boxes = [(0, 0, w, h), (100, 100, 1900, 150), (100, 300, 1900, 360)]
    rest = np.zeros((h, w), np.uint8)
    for k in range(6):                           # 一个手写的名字：几笔细线，上下各划出格子一点
        rest[95:160, 300 + 12 * k:302 + 12 * k] = 255
    for k in range(6):                           # 标题行右上角手写的编号
        rest[305:350, 1700 + 12 * k:1702 + 12 * k] = 255
    placed = [("信义玻璃（天津）有限公司", (800, 305, 1200, 355), 0, False)]
    got = S.pic_targets(rest, label, boxes, 30.0, None, placed)
    assert len(got) == 1 and got[0][0] < 400


def test_the_review_answer_replaces_demotes_and_promotes() -> None:
    placed = [("750426", (100, 100, 220, 140), 0, True), ("8-15", (300, 100, 360, 125), 0, False),
              ("飘边涂黑", (400, 100, 480, 125), 0, True)]
    pics = [(600, 100, 660, 130), (700, 100, 712, 112)]
    got = {0: "#", 1: "007-15", 2: "~飘边涂黑", 3: "王娜", 4: "®"}
    out, demoted, promoted = S.apply_review(placed, [0, 1, 2], pics, got)
    texts = [(t, s) for t, _b, _d, s in out]
    assert ("750426", True) not in texts and demoted == [(100, 100, 220, 140)]
    assert ("007-15", False) in texts and ("飘边涂黑", True) in texts
    assert ("王娜", False) in texts and promoted == [(600, 100, 660, 130)]       # 「®」一个符号不改成字


def test_handwriting_turned_text_takes_the_size_of_its_row() -> None:
    placed = [("制表", (10, 100, 50, 125), 0, False), ("王娜", (100, 95, 190, 160), 0, False),
              ("钢化", (10, 300, 50, 325), 0, False)]
    sizes = S.handwriting_sizes(placed, [9.4, 16.0, 9.0], [(100, 95, 190, 160)], 25.0)
    assert sizes == [9.4, 9.4, 9.0]


def test_sheet_names_must_come_from_the_page() -> None:
    page = "信义玻璃（天津）有限公司\n外协订单明细表（4#东）工地\n订单编号：XYTJ-WX-20261012003"
    assert S.name_ok("4#东工地", page)
    assert not S.name_ok("4号楼东工地", page)            # 「号」「楼」页上没有：编的
    assert not S.name_ok("", page) and not S.name_ok("外" * 25, page)


def test_sheet_names_are_asked_once_and_checked(monkeypatch) -> None:
    from bll.ai import llm_client

    def grab(texts, rules=True):
        g = pe.PageGrab(width=842, height=595)
        if rules:
            g.rules = [pe._Rule(True, 30, 20, 820, 0.75, ""), pe._Rule(True, 500, 20, 820, 0.75, "")]   # noqa: SLF001
        for k, (t, top) in enumerate(texts):
            g.lines.append(S.line_chars(t, (100, top, 300, top + 12), 12.0, False, ""))
        return g

    a = grab([("外协订单明细表（4#东）工地", 40), ("007-15", 10)])
    b = grab([("外协订单明细表（4#西）工地", 40)])
    c = grab([("玻璃加工图", 40)])
    seen = []

    class _R:
        stopped = truncated = False
        content = '{"names": {"1": "4#东工地", "2": "4#西工地", "3": "钢化玻璃图"}}'

    def fake_chat(messages, **kw):
        seen.append(messages[0]["content"])
        return _R()

    monkeypatch.setattr(S, "vision_unready", lambda: "")
    monkeypatch.setattr(llm_client, "chat", fake_chat)
    assert S.name_sheets([a, b, c]) == ["4#东工地", "4#西工地", ""]          # 第 3 页的名字有页上没有的字
    assert len(seen) == 1 and "007-15" not in seen[0]                          # 表格外框外面的手写编号不给


def test_sheet_titles_are_cleaned_and_unique() -> None:
    assert pe._sheet_title("4#东工地", 1, []) == "4#东工地"                    # noqa: SLF001
    assert pe._sheet_title("A/B:C", 2, []) == "ABC"                              # noqa: SLF001
    assert pe._sheet_title("", 3, []) == "第3页"                                  # noqa: SLF001
    assert pe._sheet_title("4#东工地", 4, ["4#东工地"]) == "第4页"               # noqa: SLF001


def test_a_second_block_in_a_cell_borrows_a_column_line_with_an_indent() -> None:
    g = pe.PageGrab(width=842, height=595)
    for x in (24.8, 592.0, 669.0, 822.0):
        g.rules.append(pe._Rule(False, x, 100, 300, 0.75, ""))                   # noqa: SLF001
    for y in (30, 60, 100, 300):
        g.rules.append(pe._Rule(True, y, 24.8, 822.0, 0.75, ""))                 # noqa: SLF001
    g.lines.append(S.line_chars("制表：", (28.0, 40.0, 50.0, 50.0), 9.0, False, ""))
    g.lines.append(S.line_chars("王娜", (630.0, 40.0, 648.0, 50.0), 9.0, False, ""))
    plan = pe.layout(g, pe.load_params())
    assert len(plan.xs) == 4, plan.xs                                            # 没多劈出一条列边界
    cell = next(c for c in plan.cells if "".join(ch.ch for ch in c.seg.chars) == "王娜")
    assert cell.indent == pytest.approx(630.0 - 592.0)


def test_review_and_sheet_names_run_inside_the_real_page_pipeline(tmp_path, monkeypatch) -> None:
    from tests.test_pdf_excel_scan import _convert, _fake_reader, _page, _pdf

    monkeypatch.setattr(S, "vision_unready", lambda: "")
    monkeypatch.setattr(S, "vision_model_name", lambda: "qwen-vl-test")
    monkeypatch.setattr(S, "ask_turn", lambda rgb, should_stop=None: (0, ""))
    img, items = _page(signature=False)
    monkeypatch.setattr(S, "read_lines", _fake_reader(items, overrides={"A-1": "~A-1", "B-7": "~B-7"}))
    asked = []

    def fake_review(rgb, boxes, line_h, should_stop=None, model=""):
        asked.append(len(boxes))
        return {0: "#", 1: "~B-7"}, ""                  # 第一块复核说不是字、第二块照旧是划掉的「B-7」

    monkeypatch.setattr(S, "review_blocks", fake_review)
    monkeypatch.setattr(S, "name_sheets", lambda grabs, should_stop=None: ["订货单"] * len(grabs))
    wb, _said = _convert(_pdf(tmp_path / "扫描.pdf", img))
    assert asked == [3]                                 # 两块划掉的 + 表格外面比正文高的标题
    assert wb.sheetnames == ["订货单"]
    ws = wb["订货单"]
    values = {str(c.value) for row in ws.iter_rows() for c in row if c.value is not None}
    assert "A-1" not in values and "B-7" in values
    assert "ORDER SHEET" in values                      # 复核没回的那一块照第一遍的
    b7 = next(c for row in ws.iter_rows() for c in row if c.value == "B-7")
    assert b7.font.strike
    assert len(ws._images) >= 1                         # noqa: SLF001 - 「A-1」那块墨迹改回贴图
