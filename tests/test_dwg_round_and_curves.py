# -*- coding: utf-8 -*-
"""圆、椭圆、梯形、平行四边形、拱形读得出是什么形与关键尺寸；半径 / 直径 / 弧长标注与图上写的「R3340」读成这一片的尺寸
（2026-11-16 用户：「明言大脑没法读出 CAD 文件里面的半径直径弧长等内容，需要对于圆形、椭圆形、梯形、平行四边形等形状进行
读取上的加强」「很多时候其实是具体尺寸标注没识别到，比如 R3340 就是 Radius 3340mm」）。

真图纸在数据盘上、不进仓库；这里照真图纸的画法合成：
- 采光井那份：圆形玻璃是两个同心 CIRCLE + 直径标注、不写编号；图签里的徽标是圆套三角；
- 弯玻璃那份：平面是两条同心 ARC + 两条 15 的短 LINE，标着 R1000、R985 与弧长；
- 客户的弧形玻璃图：多段线画外形 + 圆孔 + 标注、不写编号，片里（或片下面）写「M3弧型=1件」，半径写成一条文字「R1143」；
- 折断着画的长条：标注上把数改写成「4300」；
- 参数化加工图：占位矩形的标注整个换成「宽度（W）」「H1」。
"""
from __future__ import annotations

import math
from types import SimpleNamespace

import ezdxf
import pytest
import yaml

from bll.dwg import features, pieces
from bll.formats import drawing_sheets


# ---------------------------------------------------------------- 造图的帮手

#: ezdxf 自带的标注样式按「图上 1 个单位印成 100」排字（dimlfac = 100）；真图纸是毫米图、印的就是量的，这里照真图纸来
_MM = {"dimlfac": 1.0}

def _lin(msp, base, p1, p2, *, angle=0, text="<>"):
    """线性标注，像 AutoCAD 存盘那样带组码 42（ezdxf 的 render() 不写）。"""
    d = msp.add_linear_dim(base=base, p1=p1, p2=p2, angle=angle, text=text, override=_MM)
    d.render()
    d.dimension.dxf.actual_measurement = float(abs(p2[1] - p1[1]) if angle == 90 else abs(p2[0] - p1[0]))
    return d.dimension


def _aligned(msp, p1, p2, distance=80):
    d = msp.add_aligned_dim(p1=p1, p2=p2, distance=distance, override=_MM)
    d.render()
    d.dimension.dxf.actual_measurement = float(math.dist(p1, p2))
    return d.dimension


def _radius(msp, center, r, angle=45):
    d = msp.add_radius_dim(center=center, radius=r, angle=angle, override=_MM)
    d.render()
    d.dimension.dxf.actual_measurement = float(r)
    return d.dimension


def _dia(msp, center, r, angle=30):
    d = msp.add_diameter_dim(center=center, radius=r, angle=angle, override=_MM)
    d.render()
    d.dimension.dxf.actual_measurement = float(2 * r)
    return d.dimension


def _arcdim(msp, center, r, a0, a1):
    d = msp.add_arc_dim_cra(center=center, radius=r, start_angle=a0, end_angle=a1, distance=100, override=_MM)
    d.render()
    d.dimension.dxf.actual_measurement = float(r * math.radians((a1 - a0) % 360))
    return d.dimension


def _rect_lines(msp, x, y, w, h):
    for a, b in (((x, y), (x + w, y)), ((x + w, y), (x + w, y + h)), ((x + w, y + h), (x, y + h)), ((x, y + h), (x, y))):
        msp.add_line(a, b)


def _loop(msp, *pts):
    for k in range(len(pts)):
        msp.add_line(pts[k], pts[(k + 1) % len(pts)])


def _label(msp, text, at, h=60):
    msp.add_text(text, dxfattribs={"height": h}).set_placement(at)


def _by_no(fx):
    return {f.glass_no: f for f in fx.figures}


def _new():
    doc = ezdxf.new(setup=True)
    return doc, doc.modelspace()


# ---------------------------------------------------------------- 圆、椭圆

def test_a_round_glass_with_a_number_is_a_piece_with_its_diameter():
    doc, msp = _new()
    msp.add_circle((0, 0), 600)
    _label(msp, "BL-201", (-100, 0))
    _label(msp, "2块", (-100, -150))
    msp.add_circle((300, 0), 10)                       # 圆形玻璃上的一个孔
    fx = features.read_features(doc)
    assert [f.glass_no for f in fx.figures] == ["BL-201"]
    f = fx.figures[0]
    assert (f.width, f.height, f.qty) == (1200, 1200, 2) and f.shape == "异形"
    assert f.kind == "圆形" and f.shape_text == "直径 1200、半径 600" and f.shape_cell == "圆形：直径 1200、半径 600"
    assert f.holes == 1 and f.hole_dias == [20.0] and f.counted
    px = pieces.read_pieces(doc)
    p = px.pieces[0]
    assert (p.glass_no, p.width, p.height, p.shape, p.shape_dims) == ("BL-201", 1200, 1200, "圆形", "直径 1200、半径 600")
    assert "异形" in p.size_from and any("异形" in s for s in p.flags), "收件箱、报价按这两处认异形"


def test_an_unnumbered_round_glass_needs_a_dimension_and_its_inner_ring_is_not_a_hole():
    """采光井真图：R1625 与 R1541 两个同心圆（玻璃边与间隔条内口）各标了直径，圆里没有编号。"""
    doc, msp = _new()
    msp.add_circle((5000, 5000), 1625)
    msp.add_circle((5000, 5000), 1541)
    _dia(msp, (5000, 5000), 1625)
    _dia(msp, (5000, 5000), 1541, angle=70)
    msp.add_circle((20000, 5000), 800)                  # 没编号也没标注的圆：不是一片玻璃
    fx = features.read_features(doc)
    assert len(fx.figures) == 1
    f = fx.figures[0]
    assert f.kind == "圆形" and (f.width, f.height) == (3250, 3250) and f.glass_no == ""
    assert f.curve_dims == ["Ø3250", "Ø3082"], "两条直径标注照图上印的字"
    assert f.holes == 0 and f.flags == ["里面还画着同心圆 Ø3082（边线或可视线，没单算）"]
    lines = fx.digest_lines()
    head = [c.strip() for c in lines[1].split("|")]
    row = [c.strip() for c in lines[2].split("|")]
    assert row[head.index(features.SHAPE_COLUMN)] == "圆形：直径 3250、半径 1625"
    assert row[head.index(features.CURVE_COLUMN)] == "Ø3250、Ø3082"
    from bll.dwg.bubbles import worth_marking

    assert worth_marking(f), "没编号的圆形玻璃也进图纸清单那张表"


def test_callout_bubbles_and_logo_circles_are_not_glass_and_not_holes():
    doc, msp = _new()
    # 索引圈：圈里的字几乎占满整个圈
    msp.add_circle((0, 0), 120)
    _label(msp, "JD-01", (-90, -40), h=80)
    # 图签里的徽标：圆套着一个三角（真图上原先读成「一片 231×200 的玻璃、一个 Ø533 的孔」）
    msp.add_circle((3000, 115), 266.7)
    _loop(msp, (2884.5, 200), (3115.5, 200), (3000, 0))
    fx = features.read_features(doc)
    assert not any(f.kind == "圆形" for f in fx.figures)
    tri = [f for f in fx.figures if f.kind == "等边三角形"]
    assert len(tri) == 1 and tri[0].holes == 0 and tri[0].hole_dias == []
    px = pieces.read_pieces(doc)
    assert not px.pieces and [p.glass_no for p in px.labels_only] == ["JD-01"], "索引圈不当轮廓：这条字照旧只是一条编号文字"


def test_a_full_ellipse_with_a_number_reports_both_axes():
    doc, msp = _new()
    msp.add_ellipse((0, 0), major_axis=(600, 0), ratio=400 / 600)
    _label(msp, "BL-301", (-100, 0))
    msp.add_ellipse((5000, 0), major_axis=(0, 900), ratio=0.5)     # 竖着放的
    _label(msp, "BL-302", (4950, 0))
    a = _by_no(features.read_features(doc))
    assert a["BL-301"].kind == "椭圆形" and a["BL-301"].shape_text == "长轴 1200、短轴 800"
    assert (a["BL-301"].width, a["BL-301"].height) == (1200, 800) and a["BL-301"].shape == "异形"
    assert (a["BL-302"].width, a["BL-302"].height) == (900, 1800) and a["BL-302"].shape_text == "长轴 1800、短轴 900"
    b = {p.glass_no: p for p in pieces.read_pieces(doc).pieces}
    assert (b["BL-301"].shape, b["BL-301"].shape_dims, b["BL-301"].width, b["BL-301"].height) == \
        ("椭圆形", "长轴 1200、短轴 800", 1200, 800)


# ---------------------------------------------------------------- 弧边：外接框、半径、弧长

def test_an_arch_top_counts_its_rise_and_reads_radius_and_arc_length():
    doc, msp = _new()
    msp.add_line((0, 0), (1000, 0))
    msp.add_line((1000, 0), (1000, 2000))
    msp.add_line((0, 2000), (0, 0))
    msp.add_arc((500, 2000), 500, 0, 180)
    _label(msp, "BL-401", (400, 1000))
    _radius(msp, (500, 2000), 500, angle=60)
    _arcdim(msp, (500, 2000), 500, 0, 180)
    f = features.read_features(doc).figures[0]
    assert (f.width, f.height) == (1000, 2500), "高要算上拱出去的 500（原先只按端点算，是 2000）"
    assert f.shape == "异形" and f.kind == "半圆拱形"
    assert f.shape_text == "宽 1000、直边高 2000、总高 2500、弧半径 500、拱高 500、弧长 1570.8"
    assert f.curve_dims[0] == "R500" and f.curve_dims[1].startswith("弧长 1570.8"), f.curve_dims
    assert f.clamps == 0


def test_the_plan_of_a_bent_pane_is_a_ring_sector_with_its_radii_and_arc_length():
    """弯玻璃的平面（真图）：R1000 / R985 两条同心弧、两头各一条 15 的短线，标着两个半径与外面那一面的弧长。"""
    doc, msp = _new()
    c = (1826.5, 1465.7)
    msp.add_arc(c, 1000, 225, 315)
    msp.add_arc(c, 985, 225, 315)
    for ang in (225, 315):
        a = math.radians(ang)
        msp.add_line((c[0] + 1000 * math.cos(a), c[1] + 1000 * math.sin(a)), (c[0] + 985 * math.cos(a), c[1] + 985 * math.sin(a)))
    _radius(msp, c, 1000, angle=250)
    _radius(msp, c, 985, angle=280)
    _arcdim(msp, c, 1000, 225, 315)
    fx = features.read_features(doc)
    assert len(fx.figures) == 1, "原先这一圈只按端点算外接框，10 毫米高，被当成符号扔掉了"
    f = fx.figures[0]
    assert f.kind == "扇环形"
    assert f.shape_text.startswith("外半径 1000、内半径 985、厚 15、圆心角 90°、外弧长 1570.8、内弧长 1547.23")
    assert set(f.curve_dims[:2]) == {"R1000", "R985"} and any(s.startswith("弧长 1570.8") for s in f.curve_dims)
    # 弯玻璃的平面照弯玻璃写：弯钢半径 = 外面那一面、宽 = 外面那一面的弧长、高在这一圈上看不出
    # （原先照外接框写 1414.21×303.5，转合同时会被当成这一片的宽高填进去）
    assert f.curved and f.radius == 1000 and f.width == pytest.approx(1570.8, abs=0.01) and f.height is None
    assert any("弯玻璃的平面（厚 15）" in s and "R1000" in s for s in f.flags), f.flags


def test_a_wide_ring_sector_is_a_flat_pane_and_keeps_its_bounding_box():
    """内外半径差 300：不是玻璃的厚，是一片扇环形的平板玻璃（弧形雨棚板），照外接框写宽高、不当弯玻璃。"""
    doc, msp = _new()
    c = (0.0, 0.0)
    msp.add_arc(c, 2000, 45, 135)
    msp.add_arc(c, 1700, 45, 135)
    for ang in (45, 135):
        a = math.radians(ang)
        msp.add_line((2000 * math.cos(a), 2000 * math.sin(a)), (1700 * math.cos(a), 1700 * math.sin(a)))
    _label(msp, "YP-1", (0, 1850))
    fx = features.read_features(doc)
    f = _by_no(fx)["YP-1"]
    assert f.kind == "扇环形" and not f.curved and f.radius is None
    assert f.width == pytest.approx(2828.43, abs=0.01) and f.height == pytest.approx(797.92, abs=0.01)
    assert not any("弯玻璃" in s for s in f.flags)


def test_the_two_program_lists_agree_on_a_quantity_written_as_n_kuai():
    """图上写的「3块」：孔与门夹那张清单（`features`）认，玻璃清单（`pieces`）原先只认本仓编号图的「数量3片」、
    按画了几次数成 1——同一份图两张清单的数量对不上，收件箱取的是玻璃清单那一张（2026-11-16 真模型跑现画的异形图时查出）。"""
    doc, msp = _new()
    msp.add_lwpolyline([(0, 0), (1000, 0), (1000, 2000), (0, 2000)], close=True)
    _label(msp, "YX-06", (380, 1000))
    msp.add_text("3块", dxfattribs={"height": 45}).set_placement((420, 900))
    msp.add_lwpolyline([(1500, 0), (2500, 0), (2500, 2000), (1500, 2000)], close=True)
    _label(msp, "YX-07", (1880, 1000))
    msp.add_text("数量2片", dxfattribs={"height": 45}).set_placement((1900, 900))
    got = {p.glass_no: p.qty for p in pieces.read_pieces(doc).pieces}
    assert got == {"YX-06": 3, "YX-07": 2}, got


def _content(figs):
    from bll.formats.content import Content

    return Content(text="", features=features.FeatureIndex(figures=figs))


def test_the_bend_radius_goes_under_the_glass_number_and_the_arc_length_fills_an_empty_width():
    """转合同：图上读出弯钢半径的那几片，半径写在编号下一行（同 Excel 料单半径列那一条的写法）；
    弯玻璃平面那一片行里没写宽的，宽照外面那一面的弧长填、高不填。"""
    from bll.formats.ai_form import FormResult, _apply_drawing_features

    bent = features.Figure(glass_no="W-1", qty=2, shape="异形", kind="扇环形", ring=(1000.0, 15.0, 1570.8))
    assert features.settle_bent_plan(bent)
    detail = features.Figure(glass_no="玻璃-01", qty=1, width=1570.8, height=3000, shape="矩形", radius=1578.0, curved=True,
                             detail=SimpleNamespace(radius_text="R1578.0"))
    flat = features.Figure(glass_no="P-1", qty=1, width=1200, height=1500, shape="矩形")
    obj = {"items": [{"glass_no": "W-1", "qty": 2, "height_mm": 2400},
                     {"glass_no": "玻璃-01", "qty": 1, "height_mm": 3000, "width_mm": 1570.8},
                     {"glass_no": "P-1", "qty": 1, "height_mm": 1500, "width_mm": 1200}]}
    out = FormResult()
    _apply_drawing_features(out, obj, _content([bent, detail, flat]))
    w1, g1, p1 = obj["items"]
    assert w1["glass_no"] == "W-1；异形\nR1000" and w1["width_mm"] == 1570.8 and w1["height_mm"] == 2400
    assert g1["glass_no"] == "玻璃-01；矩形\nR1578.0"
    assert p1["glass_no"] == "P-1；矩形"
    assert any("弯钢半径照图纸写在编号下面" in s for s in out.flags)
    assert any("外面那一面的弧长" in s and "W-1 1570.8" in s for s in out.flags)


def test_an_edge_radius_under_the_number_of_a_flat_pane_is_not_a_bend_radius():
    """2026-11-17 真跑（锦绣前程的规则）：拱形玻璃旁边写着「R3340」，模型把它写进了编号下面——那一行照规则是弯钢半径。
    图上这一片是平板、那个数正是它轮廓上一条弧边的半径 → 拿掉；弯玻璃、轮廓上没有这条弧边的、对不上数的 → 不动。"""
    from bll.formats.ai_form import _drop_edge_radius

    arch = features.Figure(glass_no="YX-04", qty=1, shape="异形", kind="拱形", arc_marks=[(600.0, -1785.67, 3340.0)])
    round_ = features.Figure(glass_no="YX-01", qty=2, shape="异形", kind="圆形", arc_marks=[(600.0, 600.0, 600.0)])
    bent = features.Figure(glass_no="W-1", qty=2, shape="异形", kind="扇环形", ring=(1000.0, 15.0, 1570.8),
                           arc_marks=[(0.0, 0.0, 1000.0), (0.0, 0.0, 985.0)])
    assert features.settle_bent_plan(bent)
    rect = features.Figure(glass_no="P-1", qty=1, width=1200, height=1500, shape="矩形")
    from_pdf = features.Figure(glass_no="B-1", qty=1, shape="异形", kind="拱形", arc_radii=[3672.0])
    twice_a = features.Figure(glass_no="D-1", qty=1, shape="异形", kind="拱形", arc_marks=[(0.0, 0.0, 2000.0)])
    twice_b = features.Figure(glass_no="D-1", qty=1, width=900, height=900, shape="矩形")
    content = _content([arch, round_, bent, rect, from_pdf, twice_a, twice_b])

    obj = {"items": [{"glass_no": "YX-04；异形\nR3340"},        # 拱形的弧顶
                     {"glass_no": "YX-01；R=600"},              # 圆形玻璃的半径，写在同一行
                     {"glass_no": "B-1\nR 3670mm\n见图三"},     # PDF 上按比例量的约数，差不到 1%
                     {"glass_no": "W-1\nR1000"},                # 弯玻璃的平面：真是弯钢半径
                     {"glass_no": "P-1\nR3340"},                # 立面上的矩形，轮廓上没有这条弧边
                     {"glass_no": "YX-04\nR1500"},              # 对不上这一片哪条弧边
                     {"glass_no": "D-1\nR2000"},                # 同一个编号画了两处，有一处没有这条弧边
                     {"glass_no": "没在图上\nR3340"}]}
    dropped = _drop_edge_radius(obj, content)
    assert [it["glass_no"] for it in obj["items"]] == [
        "YX-04；异形", "YX-01", "B-1\n见图三", "W-1\nR1000", "P-1\nR3340", "YX-04\nR1500", "D-1\nR2000", "没在图上\nR3340"]
    assert dropped == ["YX-04 R3340", "YX-01 R=600", "B-1 R3670mm"]
    assert _drop_edge_radius({"items": [{"glass_no": "YX-04\nR3340"}]}, _content([])) == []      # 没有图纸


def test_fly_edge_after_the_number_needs_the_source_to_mention_it():
    """2026-11-17 真跑：现画的异形图上一个「飞边」都没写，模型给三片异形玻璃的编号各接了「；飞边」。
    原文、每一份的字、原件的表格里都没提过飞边 → 拿掉并说一句；提过（哪怕只在表格的一格里）→ 不动；没有原文可查 → 不动。"""
    from bll.formats.ai_form import FormResult, _drop_unsaid_fly
    from bll.formats.content import Content

    def rows():
        return {"items": [{"glass_no": "YX-01；异形；飞边"}, {"glass_no": "YX-05；异形；飞边\nR1000"},
                          {"glass_no": "YX-06；矩形"}, {"glass_no": "飞边-01"}]}

    obj, out = rows(), FormResult()
    _drop_unsaid_fly(out, obj, Content(text="玻璃编号 | 数量 | 宽 | 高\nYX-01 | 2 | 1200 | 1200\n8mm超白钢化，自提"))
    assert [it["glass_no"] for it in obj["items"]] == ["YX-01；异形", "YX-05；异形\nR1000", "YX-06；矩形", "飞边-01"]
    assert out.flags == ["原件里没有提到飞边，2 行编号后面的「飞边」没有印。"]

    for content in (Content(text="YX-01 玻璃带飞边，飞边涂黑"),                                    # 原文提过
                    Content(text="料单", grids=[("表", [["YX-01", "玻璃带飞边"]])]),               # 只在表格里
                    Content(text="并起来的", parts=[Content(text="图上：飞边见详图")]),            # 只在其中一份里
                    Content(text=""),                                                             # 没有原文可查
                    Content(text="临时信息", raw_pdf=b"%PDF")):                                    # 整份扫描件直发
        obj, out = rows(), FormResult()
        _drop_unsaid_fly(out, obj, content)
        assert obj == rows() and out.flags == []


def test_a_radius_the_model_already_wrote_is_left_alone():
    from bll.formats.ai_form import FormResult, _apply_drawing_features, _radius_said

    bent = features.Figure(glass_no="W-1", qty=1, width=1570.8, shape="矩形", radius=1000.0, curved=True)
    for said in ("W-1\nR1000", "W-1\nR=1000", "W-1 R1000", "W-1\nR985"):
        obj = {"items": [{"glass_no": said, "qty": 1, "height_mm": 2400, "width_mm": 1570.8}]}
        _apply_drawing_features(FormResult(), obj, _content([bent]))
        assert obj["items"][0]["glass_no"] == said, said
    # 编号本身叫「R1」不算写了半径；别的数的「R」写在第一行也不算
    assert not _radius_said("R1", "R1000") and not _radius_said("W-1 R10000", "R1000")
    assert _radius_said("W-1（R1000）", "R1000")


def test_rounded_corners_are_not_door_clamps():
    doc, msp = _new()
    r, w, h = 50.0, 1000.0, 2000.0
    msp.add_line((r, 0), (w - r, 0)); msp.add_arc((w - r, r), r, 270, 360)
    msp.add_line((w, r), (w, h - r)); msp.add_arc((w - r, h - r), r, 0, 90)
    msp.add_line((w - r, h), (r, h)); msp.add_arc((r, h - r), r, 90, 180)
    msp.add_line((0, h - r), (0, r)); msp.add_arc((r, r), r, 180, 270)
    _label(msp, "BL-501", (400, 1000))
    f = features.read_features(doc).figures[0]
    assert f.clamps == 0 and not f.clamp_points, "圆角原先数成了 4 个门夹"
    assert f.shape == "矩形" and f.kind == "圆角矩形" and f.shape_text == "宽 1000、高 2000、圆角半径 50"
    assert f.feature_tag == ""


# ---------------------------------------------------------------- 梯形、平行四边形

def test_trapezoid_and_parallelogram_say_what_they_are_and_a_slanted_dimension_is_not_the_height():
    doc, msp = _new()
    _loop(msp, (0, 0), (1200, 0), (1000, 1500), (200, 1500))
    _label(msp, "BL-601", (500, 700))
    _loop(msp, (3000, 0), (4200, 0), (4500, 900), (3300, 900))
    _label(msp, "BL-602", (3600, 400))
    # 沿着平行四边形的斜边标了一条（对齐标注）：是斜边的长 948.68，不是高
    _aligned(msp, (4200, 0), (4500, 900))
    _lin(msp, (3000, -200), (3000, 0), (4200, 0))
    a = _by_no(features.read_features(doc))
    t, p = a["BL-601"], a["BL-602"]
    assert t.shape == "异形" and t.kind == "等腰梯形"
    assert t.shape_text == "上底 800、下底 1200、高 1500、左腰 1513.27、右腰 1513.27"
    assert p.kind == "平行四边形" and p.shape_text == "底边 1200、斜边 948.68、高 900、夹角 71.6°"
    assert (p.width, p.height) == (1500, 900) and not p.flags, "斜边上的标注不许把高改成 948.68"
    b = {x.glass_no: x for x in pieces.read_pieces(doc).pieces}
    assert b["BL-601"].shape == "等腰梯形" and b["BL-601"].shape_dims.startswith("上底 800、下底 1200、高 1500")
    assert b["BL-602"].shape == "平行四边形" and (b["BL-602"].width, b["BL-602"].height) == (1500, 900)


# ---------------------------------------------------------------- 「R3340」是半径，不是编号

def test_r_text_is_read_as_a_radius_and_never_as_a_glass_number():
    doc, msp = _new()
    msp.add_line((0, 0), (1000, 0))
    msp.add_line((1000, 0), (1000, 2000))
    msp.add_line((0, 2000), (0, 0))
    msp.add_arc((500, 2000 - 3301.9), 3340, 81.39, 98.61)       # 很扁的弧顶，R3340
    _label(msp, "BL-701", (400, 1000))
    _label(msp, "R3340", (450, 2150))                           # 弧顶上方写着半径
    msp.add_mtext("Ø1200").set_location((30000, 0))             # 离谁都远的一条直径文字
    fx = features.read_features(doc)
    f = _by_no(fx)["BL-701"]
    assert "R3340" in f.curve_dims and f.glass_no == "BL-701"
    assert [t for _s, _p, t in fx.loose_dims] == ["Ø1200"]
    lines = fx.digest_lines()
    k = next(i for i, ln in enumerate(lines) if ln.startswith(features.LOOSE_TITLE))
    assert lines[k + 1] == "Ø1200"
    px = pieces.read_pieces(doc)
    seen = [p.glass_no for p in list(px.pieces) + list(px.labels_only)]
    assert seen == ["BL-701"], "「R3340」原先被认成一片只有编号的玻璃"


def test_curve_notes_only_take_whole_texts_that_are_dimensions():
    pats = features.note_patterns(features.load_params())
    assert features.curve_notes("R3340", pats) == ["R3340"]
    assert features.curve_notes("R=3340mm", pats) == ["R=3340mm"]
    assert features.curve_notes("弧长728、半径8885.9", pats) == ["弧长728", "半径8885.9"]
    assert features.curve_notes("Φ1200", pats) == ["Φ1200"] and features.curve_notes("直径：1200", pats) == ["直径：1200"]
    assert features.curve_notes("弦长 1414.2", pats) == ["弦长 1414.2"] and features.curve_notes("拱高300", pats) == ["拱高300"]
    for no in ("BL-101", "C001", "R", "RB-01", "R800A", "弧形玻璃", "R3340 做法见详图"):
        assert features.curve_notes(no, pats) == [], no
    m = features.label_matcher(features.load_params()["label_pattern"])
    assert m.match("C001") and m.match("BL-101") and not m.match("R800") and not m.match("SR1500")


def test_dimensions_with_no_pane_at_all_are_still_listed():
    doc, msp = _new()
    msp.add_arc((0, 0), 3340, 60, 120)                  # 只有一条弧，围不成一圈
    _radius(msp, (0, 0), 3340, angle=90)
    _arcdim(msp, (0, 0), 3340, 60, 120)
    fx = features.read_features(doc)
    assert not fx.figures and [t for _s, _p, t in fx.loose_dims][0] == "R3340"
    read = SimpleNamespace(pieces=pieces.read_pieces(doc), features=fx, details=None, sheets=None)
    lines = drawing_sheets.digest_lines(read)
    assert any(ln.startswith(features.LOOSE_TITLE) for ln in lines) and any("R3340" in ln for ln in lines)


# ---------------------------------------------------------------- 不写编号的图

def _strip(msp, x, y, w, h, holes, r, *, shown="<>"):
    """多段线画的一片 + 圆孔 + 宽高标注（高那一条可以改写成别的数）。"""
    msp.add_lwpolyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], close=True)
    for hx, hy in holes:
        msp.add_circle((x + hx, y + hy), r)
    _lin(msp, (x, y - 80), (x, y), (x + w, y))
    _lin(msp, (x - 100, y), (x, y), (x, y + h), angle=90, text=shown)


def test_an_unnumbered_polyline_with_holes_and_dimensions_is_a_pane_and_the_printed_number_wins():
    """真图：240 宽的长条折断着画（量出来 2408.9），高那条标注改写成「4300」；片上 4 个 Ø18 的孔；整张图一个字都没有。"""
    doc, msp = _new()
    _strip(msp, 0, 0, 240, 2408.9, [(80, 30), (160, 30), (80, 1945), (160, 1945)], 9.0, shown="4300")
    msp.add_lwpolyline([(5000, 0), (6600, 0), (6600, 230), (5000, 230)], close=True)     # 没标注的矩形：不算
    fx = features.read_features(doc)
    assert len(fx.figures) == 1
    f = fx.figures[0]
    assert (f.width, f.height, f.holes, f.hole_dias) == (240, 4300, 4, [18.0]) and f.counted
    assert f.flags == ["高按标注 4300（轮廓量出来 2408.9）"] and f.shape == "矩形" and f.glass_no == ""
    lines = fx.digest_lines()
    assert "- | - | - | 240 | 4300 | 矩形 | 4 | Ø18 | 0 | - | 高按标注 4300（轮廓量出来 2408.9）" in lines
    assert features.SHAPE_COLUMN not in lines[1], "全是矩形、没有半径直径弧长的图，清单的列逐字照旧"


def test_a_bare_dimensioned_rectangle_is_not_listed_but_one_with_words_inside_is():
    doc, msp = _new()
    _strip(msp, 0, 0, 1526, 2469, [], 0)                # 标了尺寸的空矩形：立面分格、表格到处都是
    _strip(msp, 5000, 0, 1414.21, 4220, [], 0)
    msp.add_mtext("15mm超白弯钢化").set_location((5300, 2000))
    fx = features.read_features(doc)
    assert [(f.width, f.height, f.texts) for f in fx.figures] == [(1414.21, 4220, ["15mm超白弯钢化"])]


def test_name_equals_quantity_inside_or_just_below_names_the_pane():
    """客户的弧形玻璃图：片里写「M3弧型=1件」、有的写在片的下面；宽那条标注写成「弧形<>」；半径是一条文字「R1143」。"""
    doc, msp = _new()
    msp.add_lwpolyline([(0, 0), (2782, 0), (2782, 3346), (0, 3346)], close=True)
    _lin(msp, (0, -200), (0, 0), (2782, 0), text="弧形<>")
    _lin(msp, (-150, 0), (0, 0), (0, 3346), angle=90)
    msp.add_mtext("M3弧型=1件").set_location((900, 700))
    msp.add_mtext("8+1.52+8 超清钢化夹胶玻璃").set_location((1000, 2900))
    msp.add_lwpolyline([(6000, 5000), (8810, 5000), (8810, 5703), (6000, 5703)], close=True)
    _lin(msp, (6000, 4850), (6000, 5000), (8810, 5000), text="弧形<>")
    msp.add_mtext("M1弧型=2件").set_location((6700, 4600))       # 写在片的下面 400
    msp.add_mtext("R1143").set_location((6200, 5750))            # 贴着这一片
    msp.add_mtext("合计=3件").set_location((20000, 0))
    a = _by_no(features.read_features(doc))
    m3, m1 = a["M3弧型"], a["M1弧型"]
    assert (m3.qty, m3.width, m3.height) == (1, 2782, 3346) and m3.texts == ["8+1.52+8 超清钢化夹胶玻璃"]
    assert m3.curve_dims == ["弧形2782"], "标注上改写的字照印的读"
    assert m1.qty == 2 and m1.curve_dims == ["弧形2810", "R1143"]
    assert "合计" not in a


def test_parametric_placeholders_whose_dimensions_are_words_are_not_panes():
    """参数化加工图：占位矩形 783×442，标注整个换成「宽度（W）」「H1」，框里写着「玻璃标签」。"""
    doc, msp = _new()
    msp.add_lwpolyline([(0, 0), (783.17, 0), (783.17, 441.8), (0, 441.8)], close=True)
    _lin(msp, (0, -60), (0, 0), (783.17, 0), text="宽度（W）")
    _lin(msp, (-60, 0), (0, 0), (0, 441.8), angle=90, text="H1")
    msp.add_mtext("玻璃标签").set_location((300, 200))
    fx = features.read_features(doc)
    assert not fx.figures and not fx.loose_dims


# ---------------------------------------------------------------- 多段线：凸度

def test_bulged_polylines_are_circles_and_arches_with_the_right_box():
    doc, msp = _new()
    # 两个顶点、凸度都是 1 的闭合多段线 = 一个圆（原先点太少、不算轮廓）
    msp.add_lwpolyline([(0, 0, 1.0), (1000, 0, 1.0)], format="xyb", close=True)
    _label(msp, "BL-801", (400, 0))
    # 矩形 + 顶边凸出去：半圆拱
    msp.add_lwpolyline([(3000, 0, 0), (4000, 0, 0), (4000, 2000, 1.0), (3000, 2000, 0)], format="xyb", close=True)
    _label(msp, "BL-802", (3400, 1000))
    _lin(msp, (3000, -100), (3000, 0), (4000, 0))
    b = {p.glass_no: p for p in pieces.read_pieces(doc).pieces}
    assert (b["BL-801"].width, b["BL-801"].height, b["BL-801"].shape) == (1000, 1000, "圆形")
    assert (b["BL-802"].width, b["BL-802"].height) == (1000, 2500), "拱出去的 500 要算进高"
    assert b["BL-802"].shape == "半圆拱形" and "弧半径 500" in b["BL-802"].shape_dims
    a = _by_no(features.read_features(doc))
    assert a["BL-802"].kind == "半圆拱形" and (a["BL-802"].width, a["BL-802"].height) == (1000, 2500)


# ---------------------------------------------------------------- 清单、收件箱、图纸清单

def _mixed_doc():
    doc, msp = _new()
    _rect_lines(msp, 0, 0, 1000, 2000)
    _label(msp, "BL-901", (400, 1000))
    _loop(msp, (3000, 0), (4200, 0), (4000, 1500), (3200, 1500))
    _label(msp, "BL-902", (3500, 700))
    msp.add_circle((8000, 800), 800)
    _label(msp, "BL-903", (7900, 800))
    return doc


def test_the_digest_gains_two_columns_only_when_there_is_something_to_say_and_the_inbox_still_reads_it():
    doc, msp = _new()
    _rect_lines(msp, 0, 0, 1000, 2000)
    _label(msp, "BL-901", (400, 1000))
    plain = features.read_features(doc).digest_lines()
    assert plain[1] == "玻璃编号 | 图号 | 数量 | 宽 | 高 | 形状 | 孔（个/片） | 孔径 | 门夹（个/片） | 轮廓里的文字 | 要注意的"
    assert plain[2] == "BL-901 | - | - | 1000 | 2000 | 矩形 | 0 | - | 0 | - | -"

    mixed = _mixed_doc()
    fx = features.read_features(mixed)
    lines = fx.digest_lines()
    head = [c.strip() for c in lines[1].split("|")]
    assert head[5:8] == ["形状", features.SHAPE_COLUMN, features.CURVE_COLUMN]
    rows = {ln.split(" | ")[0]: [c.strip() for c in ln.split("|")] for ln in lines[2:5]}
    assert rows["BL-901"][head.index(features.SHAPE_COLUMN)] == "-"
    assert rows["BL-902"][head.index(features.SHAPE_COLUMN)] == "等腰梯形：上底 800、下底 1200、高 1500、左腰 1513.27、右腰 1513.27"
    assert rows["BL-903"][head.index(features.SHAPE_COLUMN)] == "圆形：直径 1600、半径 800"
    assert all(len(r) == len(head) for r in rows.values())

    read = SimpleNamespace(pieces=pieces.read_pieces(mixed), features=fx, details=None, sheets=None)
    text = "\n".join(drawing_sheets.digest_lines(read))
    assert drawing_sheets._SHAPE_COLUMN == features.SHAPE_COLUMN  # noqa: SLF001
    assert "BL-903 | 1 | 1600 | 1600 | 圆形：直径 1600、半径 800 | " in text
    from bll.inbox import ai_read

    items = ai_read.drawing_items(text)
    sizes = {it["no"]: it["value"] for it in items if it.get("key") == "sizes"}
    assert sizes == {"BL-901": "1000×2000", "BL-902": "1200×1500", "BL-903": "1600×1600"}
    assert any(it.get("key") == ai_read.SHAPE_KEY for it in items), "梯形、圆形照旧交成「是否异形：是」"


def test_the_sheet_list_workbook_carries_shape_columns_and_lists_an_unnumbered_round_pane(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    doc = _mixed_doc()
    msp = doc.modelspace()
    msp.add_circle((20000, 5000), 1625)
    _dia(msp, (20000, 5000), 1625)
    src = tmp_path / "圆与梯形.dxf"
    doc.saveas(src)
    path, said = drawing_sheets.export_sheet_index_xlsx(src, out_path=tmp_path / "清单.xlsx")
    assert path and "片轮廓读出了具体形状或半径、直径、弧长" in said
    wb = openpyxl.load_workbook(path)
    ws = wb["玻璃其他信息"]
    head = [c.value for c in ws[1]]
    rows = {r[head.index("玻璃编号")]: r for r in ws.iter_rows(min_row=2, values_only=True)}
    assert rows["BL-903"][head.index("形状")] == "圆形" and rows["BL-903"][head.index("形状尺寸（图上量的）")] == "直径 1600、半径 800"
    assert rows["BL-902"][head.index("形状")] == "等腰梯形" and not rows["BL-901"][head.index("形状")]
    ws2 = wb["孔与门夹"]
    head2 = [c.value for c in ws2[1]]
    got = list(ws2.iter_rows(min_row=2, values_only=True))
    loose = [r for r in got if not r[head2.index("玻璃编号")]]
    assert len(loose) == 1 and loose[0][head2.index(features.SHAPE_COLUMN)] == "圆形：直径 3250、半径 1625"
    assert loose[0][head2.index(features.CURVE_COLUMN)] == "Ø3250"


def test_a_drawing_with_no_text_at_all_still_yields_a_list(tmp_path):
    """整张图一个字都没有（多段线 + 圆孔 + 标注）：原先说「一条文字、一张小图、一片玻璃都没读出来」。"""
    pytest.importorskip("openpyxl")
    doc, msp = _new()
    _strip(msp, 0, 0, 240, 2408.9, [(80, 30), (160, 30)], 9.0, shown="4300")
    src = tmp_path / "没有字.dxf"
    doc.saveas(src)
    path, _said = drawing_sheets.export_sheet_index_xlsx(src, out_path=tmp_path / "清单.xlsx")
    assert path


def test_template_and_code_defaults_agree_on_every_features_key():
    with open("config/dwg.example.yaml", encoding="utf-8") as fh:
        tpl = yaml.safe_load(fh)["features"]
    for key, default in features._DEFAULTS.items():  # noqa: SLF001
        assert key in tpl, key
        got = list(tpl[key]) if isinstance(default, list) else type(default)(tpl[key])
        assert got == default, key
