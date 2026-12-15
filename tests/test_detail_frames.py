"""加工图插件那种「一片一张详图」的读法（`bll/dwg/detail_frames.py`，2026-11-09 天津武清区示范区）。

真样例在 docs/比对组/天津武清区示范区（不进 git）：四份 DWG 166 片对员工那份 Excel，宽、高、弯钢半径、数量、异形逐片一致
（只差员工有意留空的 S 弧尺寸与员工自己前后不一致的一两处）。这里用合成图把每一条判据钉住。

2026-11-09 复核那一轮（reader-1～14、takeoff-1 / takeoff-7 的详图那一半、critic-2）每一条一个用例，放在文件后半，
测的都是改之前那一版读错的情形（数照图上印的、编号表的闸门、配半径、孔与门夹跟过来、LibreDWG 的 \\U+ 汉字……）。
同一天第二轮复核（第一轮之后还没修好的、修出来的副作用）的用例在文件最后，放回第一轮那一版都是红的。
"""
from __future__ import annotations

import math

import pytest

from bll.dwg.detail_frames import read_details
from bll.dwg.features import DETAIL_TITLE, FeatureIndex, Figure, merge_details
from tests import detail_drawings as dd
from tests.every_row import every_row


def _only(idx):
    assert len(idx.pieces) == 1, idx.notes
    return idx.pieces[0]


def test_a_flat_piece_reads_number_qty_and_sizes_from_its_frame():
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "1F玻璃-1A", 2154, 2711.86, qty="2")
    p = _only(read_details(doc))
    assert (p.glass_no, p.qty) == ("1F玻璃-1A", 2)
    assert p.width == pytest.approx(2154) and p.height == pytest.approx(2711.86)
    assert not p.curved and p.radius is None
    assert p.shape == "矩形"
    assert any(abs(t - 18) < 0.01 for t in p.thickness)


def test_each_frame_keeps_its_own_dimensions():
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "A-1", 1200, 1000)
    dd.detail(msp, 6000, 0, "A-2", 2500, 1800)
    got = {p.glass_no: (p.width, p.height) for p in read_details(doc).pieces}
    assert got == {"A-1": (1200, 1000), "A-2": (2500, 1800)}


def test_number_written_with_mtext_font_codes_is_read_as_plain_text():
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, r"{\fSimSun|b0|i0|c134|p2;示范区}1F-{\fSimSun|b0|i0|c134|p2;栏杆玻璃}19", 1120, 1000)
    assert _only(read_details(doc)).glass_no == "示范区1F-栏杆玻璃19"


def test_curved_glass_takes_the_outer_arc_length_and_its_own_radius():
    # 1F玻璃-4A：外面 R3750 弧长 859.8、里面 R3732 弧长 855.7；员工表写 R3750 / 859.8
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "1F玻璃-4A", 859.8, 2578.7, curve=(3750.0, 859.8, 18.0))
    p = _only(read_details(doc))
    assert p.curved
    assert p.width == pytest.approx(859.8, abs=0.05)
    assert p.radius == pytest.approx(3750.0)
    assert p.height == pytest.approx(2578.7)
    assert any(abs(t - 18) < 0.5 for t in p.thickness)       # 内外两面的半径差


def test_a_radius_that_does_not_belong_to_the_plan_arc_is_not_the_bending_radius():
    # 2P 栏杆-20：框里还有正面斜顶边那条 R7800，按「最大的半径」取就错
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "栏杆-20", 1456, 1505.5, curve=(4596.65, 1456.0, 18.0),
              extra_radius=((-500.0, 9000.0), (300.0, 1400.0 + 1505.5), 7800.0))
    p = _only(read_details(doc))
    assert p.radius == pytest.approx(4596.65)
    assert p.width == pytest.approx(1456.0, abs=0.05)


def test_an_arc_on_the_front_view_outline_is_an_edge_not_a_bend():
    # 1103 栏杆玻璃1：异形片正面顶边是一条弧（R7583），不是弯钢
    doc, msp = dd.new_doc()
    fx0, fy0 = 300.0, 1400.0
    dd.detail(msp, 0, 0, "栏杆玻璃1", 1641.7, 1140, outline=[(0, 0), (1641.7, 0), (1641.7, 1140), (480, 1140)])
    # 那条弧边：两端落在正面视图的高度范围里
    dd.arc_dim(msp, (fx0 + 0, fy0 + 400), (fx0 + 480, fy0 + 1140), "弧长1157.9")
    p = _only(read_details(doc))
    assert not p.curved and p.radius is None
    assert p.width == pytest.approx(1641.7)
    assert p.shape == "异形"


def test_several_arcs_with_different_radii_are_an_s_arc_without_one_radius():
    # 2P 栏杆-05：「弧长728、半径8885.9」+「弧长728、半径5619.1」首尾相接
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "栏杆-05", 1453.36, 1315)
    a, m, b = (300.0, 800.0), (1027.0, 790.0), (1753.4, 800.0)
    dd.arc_dim(msp, a, m, "弧长728、半径8885.9")
    dd.arc_dim(msp, m, b, "弧长728、半径5619.1")
    p = _only(read_details(doc))
    assert p.curved and p.multi_arc
    assert p.s_arc and not p.arc_incomplete
    assert p.width is None and p.radius is None and p.radius_text == ""
    assert p.height == pytest.approx(1315)
    assert [round(x) for x, _r in p.arcs] == [728, 728]
    assert any("2 段弧" in f for f in p.flags)


def test_an_arc_shorter_than_the_chord_means_the_arc_was_not_fully_dimensioned():
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "栏杆-46", 1435.6, 1315)
    dd.arc_dim(msp, (300.0, 800.0), (1378.0, 800.0), "弧长1078.8、半径5748.2")
    p = _only(read_details(doc))
    assert p.curved and p.width is None and p.radius is None
    # 也是 S 弧：出表那边看 `s_arc`，别去比 flags 的字（2026-11-09 复核 takeoff-7）
    assert p.arc_incomplete and p.s_arc and not p.multi_arc
    assert any("没标全" in f for f in p.flags)


def test_unequal_vertical_edges_without_a_found_outline_mean_shaped():
    # 1103 栏杆玻璃11：平行四边形，左边 1141.19、右边 1142.91（正面那一圈的外接框比竖边高，按高度找不到那一圈）
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "栏杆玻璃11", 1140, 1142.91, outline=[(0, -437), (1140, 0), (1140, 1142.91), (0, 704)],
              v_dims=[1141.19, 1142.91])
    p = _only(read_details(doc))
    assert p.shape == "异形"
    assert p.height == pytest.approx(1142.91)
    assert sorted(round(v, 2) for v in p.heights) == [1141.19, 1142.91]
    # 宽1、宽2…、高1、高2…（2026-11-24）：几条整高竖边从左到右；`heights` 从大到小给核对用，两样各管各的
    assert [round(v, 2) for v in p.box_heights] == [1141.19, 1142.91] and p.box_widths == []


def test_text_override_that_is_not_a_number_is_not_a_size():
    # 参数化模板图那种「宽度（W）」：不当尺寸（2026-09-14「加工图上不读尺寸」那条的理由）
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "T-1", 1000, 800, h_dims=[], v_dims=[])
    dd.lin_dim(msp, (300.0, 2200.0), (1300.0, 2200.0), vertical=False, value=783.17, text="宽度（W）")
    dd.lin_dim(msp, (300.0, 1400.0), (300.0, 2200.0), vertical=True, value=441.8, text="高度（H）")
    p = _only(read_details(doc))
    assert p.width is None and p.height is None
    assert any("写的是字" in f for f in p.flags)


def test_a_table_with_several_value_rows_is_a_list_not_a_detail():
    doc, msp = dd.new_doc()
    box = dd.detail(msp, 0, 0, "L-1", 1000, 800)
    # 同一列再摆一行同样字高的编号：这是一张清单
    dd.mtext(msp, box[2] - 820 + 300, 60 + 4.8 * 26, "L-2")
    idx = read_details(doc)
    assert idx.pieces == []
    assert any("不止一行" in n for n in idx.notes)


def test_two_tables_in_one_frame_are_not_guessed():
    doc, msp = dd.new_doc()
    box = dd.detail(msp, 0, 0, "D-1", 1000, 800)
    dd.table(msp, box[0] + 100, box[1] + 60, "D-2")
    idx = read_details(doc)
    assert idx.pieces == []
    assert any("不止一张编号表" in n for n in idx.notes)


def test_a_table_outside_any_frame_is_said():
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "F-1", 1000, 800, frame=False)
    idx = read_details(doc)
    assert idx.pieces == []
    assert any("不在任何一个外框里" in n for n in idx.notes)


def test_a_drawing_without_number_tables_is_left_alone():
    doc, msp = dd.new_doc()
    msp.add_lwpolyline([(0, 0), (2000, 0), (2000, 1000), (0, 1000)], close=True)
    dd.mtext(msp, 500, 500, "BL-101")
    assert read_details(doc).pieces == []


def test_switching_it_off_reads_nothing():
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "A-1", 1200, 1000)
    assert read_details(doc, params={"enabled": False}).pieces == []


def test_merge_replaces_the_unnumbered_outlines_inside_detail_frames():
    doc, msp = dd.new_doc()
    box = dd.detail(msp, 0, 0, "A-1", 1200, 1000)
    details = read_details(doc)
    index = FeatureIndex(figures=[
        Figure(width=1200, height=1000, bbox=(300, 1400, 1500, 2400)),          # 框里那一圈（正面视图）
        Figure(glass_no="X-9", width=500, height=500, bbox=(90000, 0, 90500, 500)),   # 框外的一片照留
    ])
    out = merge_details(index, details)
    nos = sorted(f.glass_no for f in out.figures)
    assert nos == ["A-1", "X-9"]
    a1 = next(f for f in out.figures if f.glass_no == "A-1")
    # 框里那一圈就是正面视图：它上面数过的孔与门夹（这里是 0 个）跟过来、算数过（2026-11-09 复核 reader-3）
    assert a1.detail is not None and a1.counted is True and a1.bbox != (0, 0, 0, 0)
    assert box[0] <= a1.bbox[0]
    lines = out.digest_lines()
    assert any(line.startswith(DETAIL_TITLE) and "照图上印的数" in line for line in lines)
    assert "玻璃编号 | 数量 | 宽 | 高 | 弯钢半径 | 形状 | 孔（个/片） | 门夹（个/片） | 玻璃厚 | 要注意的" in lines


def test_merge_without_details_changes_nothing():
    index = FeatureIndex(figures=[Figure(glass_no="py-1", width=100, height=200)])
    assert merge_details(index, None) is index
    assert [f.glass_no for f in index.figures] == ["py-1"]


def test_inbox_reads_the_detail_block_like_any_program_list():
    from bll.inbox.ai_read import drawing_items

    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "A-1", 1200, 1000)
    dd.detail(msp, 6000, 0, "A-2", 860, 2578.7, curve=(3750.0, 860.0, 18.0))
    out = merge_details(FeatureIndex(), read_details(doc))
    items = [i for i in drawing_items("\n".join(out.digest_lines())) if i.get("key") == "sizes"]
    assert {i["no"]: i["value"] for i in items} == {"A-1": "1200×1000", "A-2": "860×2578.7"}


def test_the_template_section_matches_the_code_defaults():
    from pathlib import Path

    import yaml

    from bll.dwg import detail_frames

    tpl = yaml.safe_load((Path(__file__).resolve().parents[1] / "config" / "dwg.example.yaml").read_text(encoding="utf-8"))
    assert tpl["detail_frames"] == detail_frames.DEFAULTS


# ================================================================ 2026-11-09 复核
# 平面弧的几何：圆心 (cx, cy)、半径 r，角度 phi 从圆心正下方量（0 是弧的中点，弧在圆心下面）。

def _on_arc(cx: float, cy: float, r: float, phi: float) -> tuple[float, float]:
    return (cx + r * math.sin(phi), cy - r * math.cos(phi))


def _plan_arc(msp, cx: float, cy: float, r: float, phi0: float, phi1: float, text: str | None = None):
    """平面上一段弯弧的弧长标注（插件那种角度标注 + 「弧长…」），两端在 phi0 / phi1。"""
    a, b = _on_arc(cx, cy, r, phi0), _on_arc(cx, cy, r, phi1)
    dd.arc_dim(msp, a, b, text or f"弧长{round(r * (phi1 - phi0), 1)}")
    return a, b


def _bend(w: float, r: float) -> tuple[float, float, float]:
    """详图里平面弧的圆心与张角：弧画在正面视图下面（两端 y = 800），正面视图宽 w 就是外面那段弧长。"""
    theta = w / r
    return 300.0 + w / 2.0, 800.0 + r * math.cos(theta / 2.0), theta


def _u(s: str) -> str:
    """LibreDWG 转 AutoCAD 2004 格式（AC1018）那样把汉字写成 \\U+XXXX。"""
    return "".join(f"\\U+{ord(c):04X}" if ord(c) > 127 else c for c in s)


# ---------------------------------------------------------------- takeoff-1：数照图上印出来的字（约定 B）

def test_sizes_are_what_the_drawing_prints_not_the_raw_measurement():
    # 2P / 4P / 第五份的标注样式 dimdec=0：图上印「1200」「1000」，组码 42 是 1200.3121 / 1000.46（员工表抄的是印的）
    doc, msp = dd.new_doc(dimdec=0)
    dd.detail(msp, 0, 0, "A-1", 1200.3121, 1000.46)
    p = _only(read_details(doc))
    assert (p.width, p.height) == (1200, 1000)
    assert p.thickness == [18]


def test_one_decimal_style_prints_one_decimal_and_the_radius_keeps_its_printed_text():
    # 1F / 1103：dimdec=1、dimzin=1，印「2578.7」「R3750.0」
    doc, msp = dd.new_doc(dimdec=1, dimzin=1)
    dd.detail(msp, 0, 0, "1F玻璃-4A", 859.8, 2578.66, curve=(3750.0, 859.8, 18.0))
    p = _only(read_details(doc))
    assert p.height == 2578.7
    assert (p.radius, p.radius_text) == (3750.0, "R3750.0")
    assert p.width == pytest.approx(859.8)


def test_a_zero_decimal_radius_is_printed_without_decimals():
    # 4P：印「R400」，组码 42 是 400.4281
    doc, msp = dd.new_doc(dimdec=0)
    dd.detail(msp, 0, 0, "R-1", 600.3, 1000.46, curve=(400.4281, 600.3, 18.0))
    p = _only(read_details(doc))
    assert p.radius == 400
    assert p.radius_text == "R400"
    assert p.width == pytest.approx(600.3)             # 弧长照标注上写着的「弧长600.3」


def test_the_text_printed_in_the_dimension_block_wins():
    # AutoCAD 存盘时标注几何块（*D…）里那条 MTEXT 就是图上印的字「2968」，组码 42 是 2968.4
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "B-1", 1200, 2968.4, v_dims=[])
    dd.lin_dim(msp, (300.0, 1400.0), (300.0, 1400.0 + 2968.4), vertical=True, shown="2968")
    assert _only(read_details(doc)).height == 2968


def test_a_stale_dimension_block_is_not_believed():
    # 别家程序改过几何、没重画标注：块里还印着「2000」，组码 42 是 2711.86——照组码 42 按样式排
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "B-2", 1200, 2711.86, v_dims=[])
    dd.lin_dim(msp, (300.0, 1400.0), (300.0, 1400.0 + 2711.86), vertical=True, shown="2000")
    assert _only(read_details(doc)).height == pytest.approx(2711.86)


def test_an_entity_override_beats_the_dimension_style():
    # 第五份：1103 那一批的线性标注实体上覆盖了 dimdec=1（样式是 0）
    doc, msp = dd.new_doc(dimdec=0)
    dd.detail(msp, 0, 0, "C-1", 1200, 1000.46, v_dims=[])
    d = dd.lin_dim(msp, (300.0, 1400.0), (300.0, 1400.0 + 1000.46), vertical=True)
    ov = d.override()
    ov["dimdec"] = 1
    ov.commit()
    assert _only(read_details(doc)).height == 1000.5


def test_format_measure_follows_dimdec_dimzin_dimrnd_and_dimlfac():
    from bll.dwg.detail_frames import format_measure

    assert format_measure(1205.4, 0) == "1205"
    assert format_measure(1234.5, 0) == "1235"            # 四舍五入，不是银行家舍入
    assert format_measure(2578.66, 1) == "2578.7"
    assert format_measure(2578.7, 2) == "2578.70"
    assert format_measure(200.0, 2, zin=8) == "200"        # dimzin 带 8：去尾零
    assert format_measure(200.04, 2, zin=8) == "200.04"
    assert format_measure(0.5, 2, zin=4) == ".50"          # 带 4：去前导零
    assert format_measure(300.3121, 0, rnd=5) == "300"
    assert format_measure(100, 1, lfac=2.0) == "200.0"


# ---------------------------------------------------------------- takeoff-7：S 弧只是两种

def test_a_single_plan_arc_without_a_radius_is_curved_glass_not_an_s_arc():
    # 只有一段弧、没配上半径：照普通弯玻璃——宽写那段弧长、半径空着、说一句（原先宽也空着，被当成了 S 弧那样）
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "S-1", 859.8, 2578.7)
    cx, cy, theta = _bend(859.8, 3750.0)
    _plan_arc(msp, cx, cy, 3750.0, -theta / 2, theta / 2)
    p = _only(read_details(doc))
    assert p.curved and p.width == pytest.approx(859.8) and p.radius is None
    assert not p.s_arc and p.radius_text == ""
    assert any("没找到对得上的半径标注" in f for f in p.flags)


def test_plan_arcs_that_are_not_concentric_leave_the_width_blank_and_are_not_an_s_arc():
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "NC-1", 859.8, 2578.7)
    cx, cy, theta = _bend(859.8, 3750.0)
    _plan_arc(msp, cx, cy, 3750.0, -theta / 2, theta / 2)
    dd.radius_dim(msp, (cx, cy), _on_arc(cx, cy, 3750.0, 0.0), 3750.0)
    cy2 = cy - 300.0                                       # 另一段弧：圆心挪开了 300
    _plan_arc(msp, cx, cy2, 3000.0, -0.1, 0.1)
    dd.radius_dim(msp, (cx, cy2), _on_arc(cx, cy2, 3000.0, 0.0), 3000.0)
    p = _only(read_details(doc))
    assert p.curved and p.width is None and not p.s_arc
    assert any("不同心" in f for f in p.flags)


# ---------------------------------------------------------------- reader-5 / reader-6 / reader-7：配半径

def test_each_plan_arc_takes_the_radius_that_fits_it_best():
    # R12000 的 18 厚玻璃：内外两条半径都落在 24 mm 的容差里；原先按先后取第一条，外面那段弧配上了 R11982
    doc, msp = dd.new_doc()
    r_out, t = 12000.0, 18.0
    dd.detail(msp, 0, 0, "R-12", 1500, 2000)
    cx, cy, theta = _bend(1500.0, r_out)
    for r in (r_out, r_out - t):
        _plan_arc(msp, cx, cy, r, -theta / 2, theta / 2)
    for r in (r_out - t, r_out):                           # 里面那条半径标注先画
        dd.radius_dim(msp, (cx, cy), _on_arc(cx, cy, r, 0.0), r)
    p = _only(read_details(doc))
    assert p.radius == 12000.0
    assert p.radius_text == "R12000"
    assert p.width == pytest.approx(1500.0)
    assert p.thickness == [18.0]


def test_a_plan_with_radius_dims_but_no_arc_length_is_still_curved():
    # 平面上一段弧都没标（弧长写成了普通字），半径标注却在正面高度范围外：原先当成平玻璃、半径静默丢掉
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "RO-1", 859.8, 2578.7)
    cx, cy, _theta = _bend(859.8, 3750.0)
    dd.mtext(msp, cx, 700.0, "弧长859.8")
    for r in (3750.0, 3732.0):
        dd.radius_dim(msp, (cx, cy), _on_arc(cx, cy, r, 0.0), r)
    p = _only(read_details(doc))
    assert p.curved and p.width is None
    assert (p.radius, p.radius_text) == (3750.0, "R3750")
    assert p.thickness == [18.0]
    assert any("没找到弧长" in f for f in p.flags)


def test_one_plan_arc_dimensioned_in_two_halves_is_one_bend():
    # 同一段弧分两半标（同圆心同半径、首尾相接）：并成一段，原先当成 2 段弧的 S 弧
    doc, msp = dd.new_doc()
    r_out, t = 3750.0, 18.0
    dd.detail(msp, 0, 0, "H-2", 859.8, 2578.7)
    cx, cy, theta = _bend(859.8, r_out)
    _plan_arc(msp, cx, cy, r_out, -theta / 2, 0.0, "弧长429.9")
    _plan_arc(msp, cx, cy, r_out, 0.0, theta / 2, "弧长429.9")
    _plan_arc(msp, cx, cy, r_out - t, -theta / 2, theta / 2)
    dd.radius_dim(msp, (cx, cy), _on_arc(cx, cy, r_out, 0.0), r_out)
    dd.radius_dim(msp, (cx, cy), _on_arc(cx, cy, r_out - t, 0.0), r_out - t)
    p = _only(read_details(doc))
    assert not p.multi_arc and not p.s_arc
    assert p.width == pytest.approx(859.8) and p.radius == 3750.0


def test_a_diameter_dimension_gives_the_radius_of_its_center():
    # 直径标注：两个定义点是圆上相对的两点，圆心是中点、半径取一半（原先拿一个定义点当圆心，配不上弧）
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "DI-1", 859.8, 2578.7)
    cx, cy, theta = _bend(859.8, 3750.0)
    _plan_arc(msp, cx, cy, 3750.0, -theta / 2, theta / 2)
    dd.diameter_dim(msp, (cx, cy), 3750.0)
    p = _only(read_details(doc))
    assert p.radius == 3750.0 and p.width == pytest.approx(859.8)
    assert p.radius_text == "R3750"


# ---------------------------------------------------------------- reader-2 / reader-8 / reader-9：宽、高、厚

def test_hole_position_dims_are_not_taken_for_the_width_or_height():
    # 整宽整高改写成了字（参数化模板图）、框里只剩孔位标注：原先宽 820、高 250
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "W-1", 1200, 1000, h_dims=[], v_dims=[])
    fx, fy = 300.0, 1400.0
    dd.lin_dim(msp, (fx, fy + 1000), (fx + 1200, fy + 1000), vertical=False, text="宽度（W）")
    dd.lin_dim(msp, (fx, fy), (fx, fy + 1000), vertical=True, text="高度（H）")
    dd.lin_dim(msp, (fx, fy + 500), (fx + 300, fy + 500), vertical=False)
    dd.lin_dim(msp, (fx, fy + 400), (fx + 820, fy + 400), vertical=False)
    dd.lin_dim(msp, (fx + 300, fy), (fx + 300, fy + 250), vertical=True)
    p = _only(read_details(doc))
    assert p.width is None and p.height is None
    assert any("横向标注最大是 820" in f and "对不上" in f for f in p.flags)
    assert any("竖向标注最大是 250" in f and "对不上" in f for f in p.flags)


def test_a_chain_of_segment_dims_is_not_the_width():
    # 只有 400 + 400 + 400 的链式分段、没标整宽：原先宽 400
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "CH-1", 1200, 1000, h_dims=[])
    for i in range(3):
        dd.lin_dim(msp, (300.0 + 400 * i, 2400.0), (300.0 + 400 * (i + 1), 2400.0), vertical=False)
    p = _only(read_details(doc))
    assert p.width is None and p.height == 1000
    assert any("横向标注最大是 400" in f for f in p.flags)


def test_a_narrow_strip_of_glass_keeps_its_width_and_it_is_not_a_thickness():
    # 宽 100 的电梯玻璃条：原先宽空着、100 当成了玻璃厚
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "N-100", 100, 2000)
    p = _only(read_details(doc))
    assert (p.width, p.height, p.shape) == (100.0, 2000.0, "矩形")
    assert p.thickness == [18.0]


def test_a_dimension_rewritten_as_a_formula_takes_the_result():
    # 「3×400=1200」取等号后面那个（原先取了 3）；「2-1200」一句里两个数分不清，算写的是字
    for txt, width in (("3×400=1200", 1200.0), ("2-1200", None)):
        doc, msp = dd.new_doc()
        dd.detail(msp, 0, 0, "OV-1", 1200, 1000, h_dims=[])
        dd.lin_dim(msp, (300.0, 2400.0), (1500.0, 2400.0), vertical=False, text=txt)
        p = _only(read_details(doc))
        assert p.width == width, txt
    assert any("写的是字" in f for f in p.flags)


def test_the_thickness_comes_from_the_section_only_and_reads_like_the_drawing():
    # 原先框里所有 3～120 的小标注都算厚度、不取整：清单里印「18.0000002237793」「91.0078935277998」
    doc, msp = dd.new_doc(dimdec=0)
    dd.detail(msp, 0, 0, "T-9", 1200, 1000, thick=0)
    t = 18.0000002237793
    sx, bottom, top = 300.0 + 1200 + 200, 1400.0, 2400.0
    msp.add_lwpolyline([(sx, bottom), (sx + t, bottom), (sx + t, top), (sx, top)], close=True)
    dd.lin_dim(msp, (sx, top), (sx + t, top), vertical=False)
    dd.lin_dim(msp, (300.0, 1900.0), (300.0 + 91.0078935277998, 1900.0), vertical=False)   # 孔位
    p = _only(read_details(doc))
    assert p.thickness == [18.0]
    assert p.width == 1200.0


# ---------------------------------------------------------------- reader-4 / reader-12 / reader-14：编号小表

def test_a_title_block_whose_next_row_is_a_label_is_not_a_glass():
    # 图签「编号 | XM-2026-01 | 数量 | 1」下一行是「日期 | 2026.11 | 比例 | 1:100」：原先把「日期」读成了玻璃编号
    doc, msp = dd.new_doc()
    msp.add_lwpolyline([(0, 0), (4000, 0), (4000, 3000), (0, 3000)], close=True)
    h, y0 = 26.0, 200.0
    for x, s in ((3000, "编号"), (3180, "XM-2026-01"), (3400, "数量"), (3520, "1")):
        dd.mtext(msp, x, y0 + 2.4 * h, s)
    for x, s in ((3000, "日期"), (3180, "2026.11"), (3400, "比例"), (3520, "1:100")):
        dd.mtext(msp, x, y0, s)
    idx = read_details(doc)
    assert idx.pieces == []
    assert any("认不出是哪一片" in n and "日期" in n for n in idx.notes)


def test_value_cells_that_are_dates_ratios_or_labels_are_not_glass_numbers():
    from bll.dwg.detail_frames import _value_ok

    words = {"日期", "比例", "编号"}
    for s in ("日期", "编号", "2026.11", "2026-11-09", "1:100", "编号：", "备注"):
        assert not _value_ok(s, words), s
    for s in ("XM-2026-01", "玻璃-01", "示范区1F-栏杆玻璃32", "12"):
        assert _value_ok(s, words), s


def test_a_quantity_that_is_not_a_number_keeps_the_piece_with_a_blank_quantity():
    # 2026-11-09 第二轮复核口径 3：值那一格像编号、只是数量那一格空着或写「1套」「若干」读不出时，这一片照读、数量记空、
    # 说一句（第一轮整片不读，核对时成了「核对框 2 有、核对框 1 没有」）；值那一格不像编号的才整张不认
    for qty, said in (("若干", "「若干」"), ("1套", "「1套」"), ("", "空着")):
        doc, msp = dd.new_doc()
        dd.detail(msp, 0, 0, "Q-1", 1200, 1000, qty=qty)
        p = _only(read_details(doc))
        assert (p.glass_no, p.qty, p.width, p.height) == ("Q-1", None, 1200, 1000), qty
        assert any("数量" in f and said in f for f in p.flags), p.flags
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "A", 1200, 1000, qty="2")           # 值那一格没有数字：不像编号
    idx = read_details(doc)
    assert idx.pieces == [] and any("认不出是哪一片" in n for n in idx.notes)


def test_quantity_units_and_the_front_view_minimum_come_from_the_config():
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "Q-2", 1200, 1000, qty="2套")
    assert _only(read_details(doc)).qty is None              # 「套」不在缺省的单位里：照读、数量记空
    assert _only(read_details(doc, params={"qty_units": ["套"]})).qty == 2
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "N-100", 100, 2000, thick=0)        # 没画剖面：只有一个细长环，分不出是正面还是剖面
    p = _only(read_details(doc, params={"front_min_width": 150}))
    assert p.shape == "" and p.width is None                # 宽 100 的那一圈不当正面视图了


def test_a_table_drawn_twice_on_top_of_itself_counts_once():
    # 复制粘贴留下的重复对象：原先说「一个外框里落着不止一张编号表」、这一片没读
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "DUP-1", 1200, 1000)
    for e in list(msp.query("MTEXT")):
        msp.add_entity(e.copy())
    p = _only(read_details(doc))
    assert (p.glass_no, p.width, p.height) == ("DUP-1", 1200, 1000)


# ---------------------------------------------------------------- reader-10：快

def test_dimensions_are_read_once_not_once_per_frame(monkeypatch):
    # 原先每一框都把整层标注拆一遍（400 框 9.7 秒）：读改写字的次数 = 框数 × 标注数
    from bll.dwg import detail_frames

    doc, msp = dd.new_doc()
    for i in range(12):
        dd.detail(msp, i * 4000, 0, f"P-{i}", 1200, 1000)
    n_dims = len(msp.query("DIMENSION"))
    calls: list[int] = []
    real = detail_frames._dim_text

    def counted(e):
        calls.append(1)
        return real(e)

    monkeypatch.setattr(detail_frames, "_dim_text", counted)
    assert len(read_details(doc).pieces) == 12
    assert len(calls) <= n_dims


# ---------------------------------------------------------------- reader-11：镜像的外框、读不成的原因

def test_a_mirrored_frame_is_still_the_frame_of_its_table():
    # 镜像过的外框（extrusion=(0,0,-1)，多段线的点存的 x 是反号的）：原先说「不在任何一个外框里」
    doc, msp = dd.new_doc()
    x0, y0, x1, y1 = dd.detail(msp, 0, 0, "M-1", 1200, 1000, frame=False)
    msp.add_lwpolyline([(-x0, y0), (-x1, y0), (-x1, y1), (-x0, y1)], close=True, dxfattribs={"extrusion": (0, 0, -1)})
    p = _only(read_details(doc))
    assert (p.glass_no, p.width, p.height) == ("M-1", 1200, 1000)


def test_the_reasons_are_kept_when_no_piece_was_read():
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "F-1", 1000, 800, frame=False)
    details = read_details(doc)
    out = merge_details(FeatureIndex(), details)
    assert out.details is details
    assert any(line.startswith("要注意：") and "不在任何一个外框里" in line for line in out.digest_lines())


def test_the_drawing_summary_says_why_no_detail_was_read():
    from bll.drawings import AnyDrawing, _pieces_said
    from bll.dwg.detail_frames import DetailIndex

    notes = ["有 1 张编号表不在任何一个外框里，没认是哪一片的标注。"]
    d = AnyDrawing(path="x.dxf", fmt="dxf", features=FeatureIndex(figures=[Figure()]), details=DetailIndex(notes=notes))
    assert _pieces_said(d) == "，图上按轮廓读出 1 片玻璃；没按加工详图读：有 1 张编号表不在任何一个外框里，没认是哪一片的标注"
    # 图上别处已经读出了带编号的玻璃：不添这句
    d2 = AnyDrawing(path="x.dxf", fmt="dxf", features=FeatureIndex(figures=[Figure(glass_no="B-1")]),
                    details=DetailIndex(notes=notes))
    assert "没按加工详图读" not in _pieces_said(d2)


# ---------------------------------------------------------------- reader-13：图上读出来的几样都说、框里的剖面不算没闭合

def test_the_drawing_summary_counts_numbered_pieces_and_details_together():
    from types import SimpleNamespace

    from bll.drawings import AnyDrawing, _pieces_said

    fx = FeatureIndex(figures=[Figure(glass_no="A-1", qty=2, detail=object()), Figure(glass_no="X-9"), Figure()])
    d = AnyDrawing(path="x.dxf", fmt="dxf", pieces=SimpleNamespace(pieces=[1, 2], total_qty=3), features=fx)
    assert _pieces_said(d) == ("，图上整理出 2 种玻璃编号共 3 片；按编号表读出 1 片加工详图共 2 块、"
                               "框外按轮廓读出 1 片带编号的玻璃")
    d2 = AnyDrawing(path="x.dxf", fmt="dxf", features=FeatureIndex(figures=[Figure(glass_no="A-1", qty=2, detail=object())]))
    assert _pieces_said(d2) == "，图上按编号表读出 1 片加工详图共 2 块"


def test_open_outlines_inside_detail_frames_are_not_counted_as_unclosed_glass():
    from bll.dwg.features import _open_flag

    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "A-1", 1200, 1000)
    details = read_details(doc)
    index = FeatureIndex(skipped_open=2, flags=[_open_flag(2)],
                         open_boxes=[("Model", (1700.0, 1400.0, 1718.0, 2400.0)),     # 框里的剖面
                                     ("Model", (90000.0, 0.0, 91000.0, 1000.0))])     # 框外的照算
    out = merge_details(index, details)
    assert out.skipped_open == 1
    assert _open_flag(1) in out.flags and _open_flag(2) not in out.flags


# ---------------------------------------------------------------- reader-1 / reader-3：并进轮廓那一份

def test_a_frame_with_other_numbered_glass_inside_is_not_a_one_piece_detail():
    # 图幅外框套着几片带编号的玻璃、角上的小表是材料表：原先把框里读对的玻璃全删了，换成一片拿整面总宽当宽的假的
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "XM-01", 1200, 1000)
    details = read_details(doc)
    index = FeatureIndex(figures=[
        Figure(glass_no="BL-1", width=500, height=500, bbox=(400, 1500, 900, 2000)),
        Figure(glass_no="BL-2", width=500, height=500, bbox=(950, 1500, 1450, 2000)),
    ])
    out = merge_details(index, details)
    assert sorted(f.glass_no for f in out.figures) == ["BL-1", "BL-2"]
    assert all(f.detail is None for f in out.figures)
    assert details.pieces == []                              # 出表那一路直接读它
    assert any("另有带编号的玻璃" in n and "BL-1" in n and "XM-01" in n for n in details.notes)


def test_the_same_number_inside_its_own_frame_is_not_another_glass():
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "A-1", 1200, 1000)
    index = FeatureIndex(figures=[Figure(glass_no="a-1", width=1200, height=1000, bbox=(300, 1400, 1500, 2400))])
    out = merge_details(index, read_details(doc))
    assert [(f.glass_no, f.detail is not None) for f in out.figures] == [("A-1", True)]


def test_holes_and_clamps_counted_on_the_front_view_stay_with_the_piece():
    # 原先连轮廓一起删掉：点支式栏杆、门玻璃上的孔与门夹从清单和合同的附加计费里静默消失
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "A-1", 1200, 1000, qty="2")
    front = Figure(width=1200, height=1000, bbox=(300, 1400, 1500, 2400), holes=4, hole_dias=[20.0] * 4, clamps=1,
                   shape="矩形", hole_points=[(400.0, 1500.0)] * 4, clamp_points=[(300.0, 1400.0)])
    out = merge_details(FeatureIndex(figures=[front]), read_details(doc))
    [a1] = out.figures
    assert (a1.glass_no, a1.holes, a1.clamps, a1.counted, a1.shape) == ("A-1", 4, 1, True, "矩形")
    assert a1.hole_dias == [20.0] * 4 and a1.clamp_points == [(300.0, 1400.0)]
    lines = out.digest_lines()
    row = next(line for line in lines if line.startswith("A-1 |"))
    assert row.split(" | ")[6:8] == ["4", "1"]
    assert "合计：孔 8 个、门夹 2 个（每片的数乘数量）" in lines
    assert "孔 8 个、门夹 2 个" in out.note


def test_holes_and_door_clamps_are_counted_end_to_end():
    from bll.dwg.features import read_features

    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "LG-1", 1500, 1100, qty="3")
    for x, y in ((150, 150), (1350, 150), (150, 950), (1350, 950)):
        msp.add_circle((300 + x, 1400 + y), 11)
    out = merge_details(read_features(doc), read_details(doc))
    lg = next(f for f in out.figures if f.glass_no == "LG-1")
    assert lg.counted and lg.holes == 4
    assert out.totals()[0] == 12
    # 门玻璃：左下角一个门夹缺口（R60 的小弧不算异形）
    doc, msp = dd.new_doc()
    w, h = 1000.0, 2000.0
    dd.detail(msp, 0, 0, "MJ-1", w, h, outline=[(60, 0), (w, 0), (w, h), (0, h), (0, 60)])
    for e in list(msp.query("LINE")):
        s, t = e.dxf.start, e.dxf.end
        if (math.isclose(s.x, 300.0) and math.isclose(s.y, 1460.0)
                and math.isclose(t.x, 360.0) and math.isclose(t.y, 1400.0)):
            msp.delete_entity(e)
    msp.add_arc((300.0, 1400.0), 60, 0, 90)
    msp.add_circle((390.0, 1490.0), 12)
    out = merge_details(read_features(doc), read_details(doc))
    mj = next(f for f in out.figures if f.glass_no == "MJ-1")
    assert (mj.counted, mj.clamps, mj.shape) == (True, 1, "矩形")


# ---------------------------------------------------------------- critic-2：LibreDWG 写的 \U+XXXX 汉字

def test_cad_unicode_escapes_are_decoded():
    from bll.dwg.dxf_reader import decode_cad_escapes, plain_mtext_text, strip_text_codes

    assert decode_cad_escapes(r"\U+793A\U+8303\U+533A") == "示范区"
    assert decode_cad_escapes(r"\M+5B0C4") == "澳"                      # MIF：代码页 5（GB2312）、字节 B0C4
    assert decode_cad_escapes("\\\\U+793A") == "\\\\U+793A"            # 转义的反斜杠后面不是转义码
    assert decode_cad_escapes(r"\M+9ABCD") == r"\M+9ABCD"              # 认不得的代码页原样留着
    assert decode_cad_escapes(r"\U+ZZZZ") == r"\U+ZZZZ"
    assert strip_text_codes(_u("孔") + "%%c20") == "孔Ø20"
    assert plain_mtext_text("{\\fSimSun|b0;" + _u("示范区") + "}1F") == "示范区1F"


def test_libredwg_escapes_in_tables_and_arc_dimensions_are_read():
    # 武清 1103 与第一批东立面用 LibreDWG 转（网页版、Win7 走它）：「铝板编号」成了一串 \U+，原先一片都认不出
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "示范区1F-栏杆玻璃19", 859.8, 2578.7, curve=(3750.0, 859.8, 18.0))
    for e in msp.query("MTEXT"):
        e.text = _u(e.text)
    for d in msp.query("DIMENSION"):
        if "弧长" in str(d.dxf.get("text", "") or ""):
            d.dxf.text = _u(d.dxf.text)
    p = _only(read_details(doc))
    assert p.glass_no == "示范区1F-栏杆玻璃19"
    assert p.curved and p.width == pytest.approx(859.8) and p.radius == 3750.0


def test_the_text_reader_decodes_unicode_escapes_too(tmp_path):
    from bll.dwg.dxf_reader import read_dxf

    doc, msp = dd.new_doc()
    dd.mtext(msp, 0, 0, _u("示范区") + "1F")
    msp.add_text(_u("玻璃"), dxfattribs={"height": 10})
    path = dd.save(doc, tmp_path / "x.dxf")
    texts = [t.text for t in read_dxf(path).texts]
    assert "示范区1F" in texts and "玻璃" in texts


# ================================================================ 2026-11-09 第二轮复核
# 第一轮之后还没修好的几条、修出来的副作用（每一条一个用例；放回第一轮那一版都是红的）。

def _drop_lines_at_x(msp, x: float) -> None:
    """删掉两端都在 x 上的竖线（把正面视图的左边线拿掉，正面那一圈就闭合不上了）。"""
    for e in list(msp.query("LINE")):
        s, t = e.dxf.start, e.dxf.end
        if abs(s.x - x) < 1e-6 and abs(t.x - x) < 1e-6:
            msp.delete_entity(e)


# ---------------------------------------------------------------- reader-1：图幅外框里画着几片不带编号的玻璃

def test_a_sheet_border_with_several_unnumbered_glass_outlines_is_not_a_detail():
    # 42 米宽的图幅里画着三片玻璃（不带编号，每片两个孔），角上一行「编号 | 名称 | 规格 | 数量」是材料表：
    # 第一轮把整张图幅认成一片 C1、三圈轮廓连孔一起删了，孔合计 6 → 4
    from bll.dwg.features import read_features

    doc, msp = dd.new_doc()
    msp.add_lwpolyline([(0, 0), (42000, 0), (42000, 29700), (0, 29700)], close=True)
    for i, (w, h) in enumerate([(1500, 2400), (1500, 2400), (1800, 2400)]):
        x0, y0 = 3000 + i * 4000, 8000
        pts = [(x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h)]
        for a, b in zip(pts, pts[1:] + pts[:1]):
            msp.add_line(a, b)
        msp.add_circle((x0 + 100, y0 + 100), 11)
        msp.add_circle((x0 + w - 100, y0 + 100), 11)
        dd.lin_dim(msp, (x0, y0 + h), (x0 + w, y0 + h), vertical=False)
        dd.lin_dim(msp, (x0, y0), (x0, y0 + h), vertical=True)
    dd.lin_dim(msp, (3000, 11000), (14800, 11000), vertical=False)       # 整排的总宽
    for j, (head, val) in enumerate(zip(("编号", "名称", "规格", "数量"), ("C1", "铝合金窗", "6mm", "2"))):
        dd.mtext(msp, 30000 + j * 1000, 6000, head, 250.0)
        dd.mtext(msp, 30000 + j * 1000, 6000 - 2.4 * 250.0, val, 250.0)
    details = read_details(doc)
    assert details.pieces == []
    assert any("C1" in n and "两片以上" in n for n in details.notes), details.notes
    out = merge_details(read_features(doc), details)
    assert [(f.glass_no, f.width, f.holes) for f in out.figures] == [("", 1500.0, 2), ("", 1500.0, 2), ("", 1800.0, 2)]
    assert out.totals()[0] == 6


def test_one_more_outline_or_a_double_line_in_the_frame_does_not_make_it_a_sheet():
    # 门槛是「正面那一圈以外另有两片以上」：另画着一圈（背面视图）、正面画成里外两道线，照常按详图读
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "A-1", 1200, 1000)
    msp.add_lwpolyline([(320, 1420), (1480, 1420), (1480, 2380), (320, 2380)], close=True)   # 正面的里圈
    msp.add_lwpolyline([(1800, 1400), (2600, 1400), (2600, 2000), (1800, 2000)], close=True)  # 另一圈
    p = _only(read_details(doc))
    assert (p.glass_no, p.width, p.height, p.shape) == ("A-1", 1200, 1000, "矩形")


# ---------------------------------------------------------------- 编号表：日期只认年份在前、数量读不出照读

def test_floor_style_glass_numbers_are_not_taken_for_dates():
    # 「楼层-序号」的纯数字编号：第一轮的日期正则（两到四位数 + 分隔 + 一两位数）把它们当成日期，整片不读
    from bll.dwg.detail_frames import _value_ok

    for no in ("12-01", "1103-05", "301-2", "15.02"):
        doc, msp = dd.new_doc()
        dd.detail(msp, 0, 0, no, 1200, 1000)
        assert _only(read_details(doc)).glass_no == no
    for s in ("2026.11", "2026-11-09", "2026/11/9", "2026年11月", "2026年11月9日", "1999.12"):
        assert not _value_ok(s, {"日期"}), s
    for s in ("12-01", "1103-05", "301-2", "15.02", "20-11"):
        assert _value_ok(s, {"日期"}), s


# ---------------------------------------------------------------- 正面视图里的节点代号不是另一片玻璃

def test_a_node_code_written_in_the_front_view_is_not_another_glass():
    # 正面视图里写着节点代号 JD-01 / DY-1：轮廓那边把它当成这一圈的编号，第一轮整片丢掉、换成一片假的 JD-01
    from bll.dwg.features import read_features

    for no, code in (("示范区1F-立面玻璃1", "JD-01"), ("BL-101", "DY-1")):
        doc, msp = dd.new_doc()
        dd.detail(msp, 0, 0, no, 1200, 1000)
        dd.mtext(msp, 900, 1900, code, 60)
        out = merge_details(read_features(doc), read_details(doc))
        assert [(f.glass_no, f.width, f.height, f.detail is not None) for f in out.figures] == [(no, 1200, 1000, True)]
        assert not out.details.notes


def test_other_numbered_glass_beside_the_front_view_still_blocks_the_frame():
    # 正面那一圈以外另有带编号的玻璃（图幅套着 C001～C003）：照旧不按详图读、三片照留
    from bll.dwg.features import read_features

    doc, msp = dd.new_doc()
    msp.add_lwpolyline([(0, 0), (20000, 0), (20000, 12000), (0, 12000)], close=True)
    for i, (no, w) in enumerate((("C001", 1500), ("C002", 1500), ("C003", 1800))):
        x0, y0 = 1000 + i * 4000, 3000
        pts = [(x0, y0), (x0 + w, y0), (x0 + w, y0 + 2400), (x0, y0 + 2400)]
        for a, b in zip(pts, pts[1:] + pts[:1]):
            msp.add_line(a, b)
        dd.mtext(msp, x0 + w / 2, y0 + 1200, no, 100)
        dd.lin_dim(msp, (x0, y0), (x0, y0 + 2400), vertical=True)
    dd.table(msp, 15000, 500, "XM-01")
    details = read_details(doc)
    out = merge_details(read_features(doc), details)
    assert details.pieces == []
    assert sorted(f.glass_no for f in out.figures) == ["C001", "C002", "C003"]


# ---------------------------------------------------------------- 正面视图闭合不上时的替身

def test_a_closed_border_around_the_number_table_is_not_taken_for_the_front_view():
    # 正面视图画得不闭合（异形片常这样）、编号小表外面画了一圈闭合边框 800×114：第一轮拿它当正面那一圈去核，
    # 高 1140 对 114.4、宽 1641.7 对 800，宽高都被空掉
    doc, msp = dd.new_doc()
    x0, y0, x1, _y1 = dd.detail(msp, 0, 0, "示范区1F-栏杆玻璃1", 1641.7, 1140)
    _drop_lines_at_x(msp, 300.0)
    msp.add_lwpolyline([(x1 - 820, y0 + 34), (x1 - 20, y0 + 34), (x1 - 20, y0 + 148.4), (x1 - 820, y0 + 148.4)],
                       close=True)
    p = _only(read_details(doc))
    assert (p.width, p.height) == (1641.7, 1140), p.flags


def test_a_closed_border_around_the_number_table_is_not_the_front_of_a_bar():
    # 800×80 的横条：编号小表外面那一圈边框正好 800 宽、114 高，第一轮按「宽等于整宽、高不小于 100」把它认成了正面那一圈，
    # 高空着、形状和编号对照图的圈都落在小表上
    doc, msp = dd.new_doc()
    x0, y0, x1, _y1 = dd.detail(msp, 0, 0, "H-800", 800, 80)
    msp.add_lwpolyline([(x1 - 820, y0 + 34), (x1 - 20, y0 + 34), (x1 - 20, y0 + 148.4), (x1 - 820, y0 + 148.4)],
                       close=True)
    p = _only(read_details(doc))
    assert (p.width, p.height, p.shape) == (800, 80, "矩形"), p.flags
    assert p.bbox == (300.0, 1400.0, 1100.0, 1480.0)
    assert p.thickness == [18.0]


def test_a_small_closed_outline_is_not_used_to_check_the_sizes():
    # 正面视图闭合不上、框里只有一圈 200×200 的节点框：它的长边不到最大那条标注的一半，不是这片玻璃，不拿它核
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "示范区1F-栏杆玻璃2", 1641.7, 1140)
    _drop_lines_at_x(msp, 300.0)
    msp.add_lwpolyline([(400, 300), (600, 300), (600, 500), (400, 500)], close=True)
    p = _only(read_details(doc))
    assert (p.width, p.height) == (1641.7, 1140), p.flags


# ---------------------------------------------------------------- 只有半径的弯玻璃：平玻璃拱形顶边的半径不算

def _arched(msp, w: float, h: float, rise: float):
    """正面视图顶边换成一段拱（圆弧）：回 (圆心, 半径)。"""
    r = (w * w / 4 + rise * rise) / (2 * rise)
    fx, fy = 300.0, 1400.0
    for e in list(msp.query("LINE")):
        s, t = e.dxf.start, e.dxf.end
        if abs(s.y - (fy + h)) < 1e-6 and abs(t.y - (fy + h)) < 1e-6:
            msp.delete_entity(e)
    cx, cy = fx + w / 2, fy + h + rise - r
    a0 = math.degrees(math.atan2(fy + h - cy, fx + w - cx))
    a1 = math.degrees(math.atan2(fy + h - cy, fx - cx))
    msp.add_arc((cx, cy), r, a0, a1)
    return (cx, cy), r


def test_a_flat_glass_with_an_arched_top_is_not_taken_for_bent_glass():
    # 竖向只标起拱处的高、半径标注点在弧顶（比竖向标注的上沿还高）：第一轮推成弯玻璃，宽空着、拱的半径当成弯钢半径
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "ARCH-1", 1200, 1000)
    (cx, cy), r = _arched(msp, 1200.0, 1000.0, 150.0)
    dd.radius_dim(msp, (cx, cy), (cx, cy + r), r)
    p = _only(read_details(doc))
    assert not p.curved and p.radius is None and p.radius_text == ""
    assert (p.width, p.height, p.shape) == (1200, 1000, "异形")


def test_a_radius_belongs_to_the_front_view_when_it_lies_on_it_or_matches_one_of_its_arcs():
    from bll.dwg.detail_frames import _Comp, _Rad, _ring_owns_radius, load_params

    p = load_params()
    cx, cy, r = 900.0, 1275.0, 1275.0
    a0 = math.degrees(math.atan2(2400.0 - cy, 1500.0 - cx))
    a1 = math.degrees(math.atan2(2400.0 - cy, 300.0 - cx))
    ring = _Comp((300.0, 1400.0, 1500.0, 2400.0),
                 [("A", (1500.0, 2400.0), (300.0, 2400.0), r, (cx, cy), (a0, a1)),
                  ("L", (300.0, 2400.0), (300.0, 1400.0), 0.0), ("L", (300.0, 1400.0), (1500.0, 1400.0), 0.0),
                  ("L", (1500.0, 1400.0), (1500.0, 2400.0), 0.0)], True, False)
    assert _ring_owns_radius(ring, _Rad(r, "R1275", r, (cx, cy), (cx, cy + r)), p)            # 标注点在弧的中段
    assert _ring_owns_radius(ring, _Rad(r, "R1275", r, (cx, cy), (cx + r, cy)), p)            # 圆上、弧外：圆心半径对得上
    assert not _ring_owns_radius(ring, _Rad(3750.0, "R3750", 3750.0, (cx, 5000.0), (cx, 1250.0)), p)
    assert not _ring_owns_radius(None, _Rad(r, "R1275", r, (cx, cy), (cx, cy + r)), p)


# ---------------------------------------------------------------- S 弧只看外面那一面最长那一串

def test_an_inner_face_dimensioned_in_two_unradiused_halves_is_not_an_s_arc():
    # 外面那一面一段弧、带 R3750；里面那一面分两半标、两半都没标半径：第一轮按「任何一串不止一段」判成 S 弧，
    # 宽和半径都空着，说明还写成「平面上是 1 段弧…没有一个弯钢半径」
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "IN-1", 859.8, 2578.7)
    cx, cy, theta = _bend(859.8, 3750.0)
    r_in = 3750.0 - 18.0
    _plan_arc(msp, cx, cy, 3750.0, -theta / 2, theta / 2)
    dd.radius_dim(msp, (cx, cy), _on_arc(cx, cy, 3750.0, 0.0), 3750.0)
    _plan_arc(msp, cx, cy, r_in, -theta / 2, 0.0)
    _plan_arc(msp, cx, cy, r_in, 0.0, theta / 2)
    p = _only(read_details(doc))
    assert not p.s_arc and not p.multi_arc
    assert p.width == pytest.approx(859.8) and (p.radius, p.radius_text) == (3750.0, "R3750")
    # 外面那一面分两半、两半都没标半径（并不成一段）：照旧是 S 弧，段数照外面那一串说
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "IN-5", 859.8, 2578.7)
    _plan_arc(msp, cx, cy, 3750.0, -theta / 2, 0.0)
    _plan_arc(msp, cx, cy, 3750.0, 0.0, theta / 2)
    _plan_arc(msp, cx, cy, r_in, -theta / 2, theta / 2)
    dd.radius_dim(msp, (cx, cy), _on_arc(cx, cy, r_in, 0.0), r_in)
    p = _only(read_details(doc))
    assert p.s_arc and any("2 段弧" in f for f in p.flags)


# ---------------------------------------------------------------- 口径 4：ARC_DIMENSION 没配上半径标注时按它的圆心量

def test_an_arc_dimension_without_a_radius_dim_takes_the_radius_from_its_center():
    # 第一轮只取 ARC_DIMENSION 的弧长、半径空着；现在按它自带的圆心量出半径（按这条标注的显示精度：dimdec=0 → 3750），
    # 图上没印半径——radius_text 空着，说一句
    doc, msp = dd.new_doc(dimdec=0)
    r_out, t = 3750.4, 18.0
    dd.detail(msp, 0, 0, "AD-1", 860, 2578.7)
    cx, cy, theta = _bend(860.0, r_out)
    for r in (r_out, r_out - t):
        dd.arc_dimension(msp, (cx, cy), _on_arc(cx, cy, r, -theta / 2), _on_arc(cx, cy, r, theta / 2), r * theta)
    p = _only(read_details(doc))
    assert p.curved and not p.s_arc
    assert p.width == 860 and p.radius == 3750 and p.radius_text == "" and p.radius_from_center
    assert p.thickness == [18]
    assert any("圆心量出来的" in f and "没印" in f for f in p.flags), p.flags
    # 配上了半径标注：照印的写（「R3750」），不说「按圆心量的」
    doc, msp = dd.new_doc(dimdec=0)
    dd.detail(msp, 0, 0, "AD-2", 860, 2578.7)
    for r in (r_out, r_out - t):
        dd.arc_dimension(msp, (cx, cy), _on_arc(cx, cy, r, -theta / 2), _on_arc(cx, cy, r, theta / 2), r * theta)
        dd.radius_dim(msp, (cx, cy), _on_arc(cx, cy, r, 0.0), r)
    p = _only(read_details(doc))
    assert (p.radius, p.radius_text, p.radius_from_center) == (3750, "R3750", False)
    assert not any("圆心" in f for f in p.flags)
    # S 弧的两段都是 ARC_DIMENSION、都没配上半径标注：说明里那几个半径标明是按圆心量的（图上没印）
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "AD-3", 500, 2578.7)
    c1, c2, m = (1000.0, 3800.0), (1000.0, -1200.0), (1000.0, 800.0)
    a1 = (c1[0] - 3000.0 * math.sin(0.1), c1[1] - 3000.0 * math.cos(0.1))
    b2 = (c2[0] + 2000.0 * math.sin(0.1), c2[1] + 2000.0 * math.cos(0.1))
    dd.arc_dimension(msp, c1, a1, m, 300.0)
    dd.arc_dimension(msp, c2, m, b2, 200.0)
    p = _only(read_details(doc))
    assert p.s_arc and p.radius is None and p.radius_text == ""
    assert any("2 段弧" in f and "R3000（按圆心量的）" in f and "R2000（按圆心量的）" in f for f in p.flags), p.flags


# ---------------------------------------------------------------- reader-8 剩下的：比 front_min_width 还窄的窄条

def test_strips_narrower_than_the_front_minimum_find_their_front_by_the_cross_dimension():
    # 宽 80 / 60 的电梯玻璃条、高 80 的横条：正面那一圈和剖面那一圈都是细长环；第一轮把这一片自己的正面那一圈当成剖面，
    # 宽 / 高空着、80 / 60 记成了玻璃厚（会对上 60 厚的中空配置）
    for no, w, h in (("N-80", 80, 2000), ("N-60", 60, 2000), ("H-80", 2000, 80)):
        doc, msp = dd.new_doc()
        dd.detail(msp, 0, 0, no, w, h)
        p = _only(read_details(doc))
        assert (p.width, p.height, p.shape) == (w, h, "矩形"), (no, p.flags)
        assert p.thickness == [18.0], (no, p.thickness)


# ---------------------------------------------------------------- 核对框那一句原因别说两遍

def test_the_drawing_summary_does_not_say_it_was_not_read_twice():
    from bll.drawings import AnyDrawing, _pieces_said
    from bll.dwg.detail_frames import DetailIndex

    notes = ["有 1 张编号表下面不止一行（是清单，不是一片一张的详图），没按详图读。",
             "有 1 个外框（编号表写着 C1）里另画着两片以上玻璃大小的闭合轮廓，不是一片一张的详图，没按详图读。"]
    d = AnyDrawing(path="x.dxf", fmt="dxf", features=FeatureIndex(figures=[Figure()]), details=DetailIndex(notes=notes))
    assert _pieces_said(d) == ("，图上按轮廓读出 1 片玻璃；没按加工详图读：有 1 张编号表下面不止一行（是清单，不是一片一张的详图）；"
                               "有 1 个外框（编号表写着 C1）里另画着两片以上玻璃大小的闭合轮廓，不是一片一张的详图")


def test_every_reason_ends_the_same_way_so_the_summary_can_drop_it():
    # 读图那一层写的几句原因都以「，没按详图读。」收尾（不在外框里的那句除外：它说的是认不出是哪一片）
    doc, msp = dd.new_doc()
    box = dd.detail(msp, 0, 0, "D-1", 1000, 800)
    dd.table(msp, box[0] + 100, box[1] + 60, "D-2")               # 一个框里两张表
    dd.detail(msp, 6000, 0, "L-1", 1000, 800)
    dd.mtext(msp, 6000 + 2600 - 820 + 300, 60 + 4.8 * 26, "L-2")  # 清单
    dd.detail(msp, 12000, 0, "A", 1000, 800)                        # 值不像编号
    idx = read_details(doc)
    assert len(idx.notes) == 3, idx.notes
    assert all(n.endswith("，没按详图读。") for n in idx.notes), idx.notes


# ---------------------------------------------------------------- 随包模板不点名客户

def test_the_shipped_template_names_no_particular_customer_or_project():
    from pathlib import Path

    text = (Path(__file__).resolve().parents[1] / "config" / "dwg.example.yaml").read_text(encoding="utf-8")
    assert "武清" not in text and "示范区" not in text


# ---------------------------------------------------------------- critic-2 剩下的：另外四处读 MTEXT 也解 \U+

def test_the_other_drawing_readers_decode_unicode_escapes_in_mtext(tmp_path):
    # LibreDWG 转的图里 MTEXT 的汉字是 \U+XXXX：立面统计、粘框、玻璃清单、小图切分四处原先直接调 e.plain_text()，
    # 读出来是一串 \U+（第一轮只改了 dxf_reader / features / detail_frames）
    from bll.dwg import elevation, frame_strips, pieces, sheets

    doc, msp = dd.new_doc()
    dd.mtext(msp, 0, 0, _u("玻璃配置：") + "6+12A+6")
    want = "玻璃配置：6+12A+6"
    assert any(t.text == want for t in elevation.flatten(doc).texts)
    assert any(s == want for s, _x, _y, _h in frame_strips._texts(msp))
    assert want in pieces.read_pieces(doc).config_texts
    # 小图切分：散画的图框里「图号」两个字是 MTEXT、写成了 \U+
    doc, msp = dd.new_doc()
    for i, no in enumerate(("BLJG-01", "BLJG-02")):
        x0 = i * 1485.0
        msp.add_lwpolyline([(x0, 0), (x0 + 1485, 0), (x0 + 1485, 1050), (x0, 1050)], close=True)
        m = msp.add_mtext(_u("图号"), dxfattribs={"char_height": 10, "attachment_point": 7})
        m.dxf.insert = (x0 + 1000, 50)
        msp.add_text(no, dxfattribs={"height": 10}).set_placement((x0 + 1100, 50))
    src = dd.save(doc, tmp_path / "frames.dxf")
    idx = sheets.read_sheet_index(src)
    assert [s.fields.get("图号") for s in idx.sheets] == ["BLJG-01", "BLJG-02"]
    assert any(t.text == "图号" for t in idx.sheets[0].texts)


# ---------------------------------------------------------------- 第三轮复核：光秃秃的「编号」表头（图签、材料表）收严

def _glass(msp, x0, y0, w, h, label=None, *, holes=0, label_at=None, lh=120.0):
    pts = [(x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h)]
    for a, b in zip(pts, pts[1:] + pts[:1]):
        msp.add_line(a, b)
    for k in range(holes):
        msp.add_circle((x0 + 100 + k * 200, y0 + 100), 11)
    dd.lin_dim(msp, (x0, y0 + h), (x0 + w, y0 + h), vertical=False)
    dd.lin_dim(msp, (x0, y0), (x0, y0 + h), vertical=True)
    if label:
        lx, ly = label_at or (x0 + w / 2, y0 + h / 2)
        dd.mtext(msp, lx, ly, label, lh)


def _title_row(msp, x, y, heads, vals, th=250.0):
    for j, (hd, val) in enumerate(zip(heads, vals)):
        dd.mtext(msp, x + j * 1000, y, hd, th)
        if val:
            dd.mtext(msp, x + j * 1000, y - 2.4 * th, val, th)


def _merged(doc):
    from bll.dwg.features import merge_details, read_features

    return merge_details(read_features(doc), read_details(doc))


@every_row("heads, vals, label", [
    (("编号", "名称", "数量"), ("XM-2026-01", "某工程", "1"), "图签"),
    (("编号", "名称", "规格", "数量"), ("C1", "铝合金窗", "6mm", "2"), "材料表"),
])
def test_a_bare_number_header_does_not_rename_the_glass_in_a_sheet(heads, vals, label):
    """图幅里一片自己带编号的玻璃（BL-101），角上一张单行的「编号 | … | 数量」（图签 / 材料表）：第二轮把这片改名成表上的号，
    核对时冒出「BL-101 没有 / XM-2026-01 多出」两条假差异。表头只是光秃秃的「编号」时正面那一圈不豁免，照第一轮整框不读。"""
    doc, msp = dd.new_doc()
    msp.add_lwpolyline([(0, 0), (42000, 0), (42000, 29700), (0, 29700)], close=True)
    _glass(msp, 8000, 8000, 1500, 2400, "BL-101", holes=2)
    _title_row(msp, 30000, 3000, heads, vals)
    fx = _merged(doc)
    nos = [f.glass_no for f in fx.figures]
    assert "BL-101" in nos and vals[0] not in nos, (label, nos)


def test_a_bare_number_header_with_one_more_glass_loop_is_a_sheet_not_a_detail():
    """图幅里一片 BL-101、一片不带编号的玻璃，角上图签：第二轮并成一片 XM-2026-01，不带编号那片连孔一起静默丢掉（孔 4 → 2）。"""
    doc, msp = dd.new_doc()
    msp.add_lwpolyline([(0, 0), (42000, 0), (42000, 29700), (0, 29700)], close=True)
    _glass(msp, 8000, 8000, 1500, 2400, "BL-101", holes=2)
    _glass(msp, 12000, 8000, 1500, 2400, None, holes=2)
    _title_row(msp, 30000, 3000, ("编号", "名称", "数量"), ("XM-2026-01", "某工程", "1"))
    fx = _merged(doc)
    assert "XM-2026-01" not in [f.glass_no for f in fx.figures]
    assert sum(f.holes or 0 for f in fx.figures) == 4, [(f.glass_no, f.holes) for f in fx.figures]


def test_the_plugin_header_keeps_the_node_code_exemption():
    """插件那种「铝板编号」表头照第二轮：正面视图里写着别的字（节点代号、大样号）照样按小表上的编号读。"""
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "BL-3", 1200, 1000)
    dd.mtext(msp, 300 + 600, 1400 + 500, "JD-01", 60)
    fx = _merged(doc)
    assert "BL-3" in [f.glass_no for f in fx.figures]
