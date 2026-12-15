# -*- coding: utf-8 -*-
"""一圈轮廓是什么形状、关键尺寸多少（`bll/dwg/shapes.py`，2026-11-16 用户：「没法读出 CAD 文件里面的半径直径弧长等内容，
需要对于圆形、椭圆形、梯形、平行四边形等形状进行读取上的加强」）。纯几何，不碰图纸文件。"""
from __future__ import annotations

import math

import pytest

from bll.dwg import shapes
from bll.dwg.shapes import arc, chain, describe, line
from tests.every_row import every_row


def arc_from_angles(center, radius, start_deg, end_deg):
    """DXF 的 ARC 那种写法：从 start_deg 逆时针到 end_deg。"""
    span = (float(end_deg) - float(start_deg)) % 360.0 or 360.0
    c, r = (float(center[0]), float(center[1])), abs(float(radius))
    s, e = math.radians(float(start_deg)), math.radians(float(start_deg) + span)
    return arc(c, r, (c[0] + r * math.cos(s), c[1] + r * math.sin(s)), (c[0] + r * math.cos(e), c[1] + r * math.sin(e)),
               True, math.radians(span))


def arc_from_bulge(a, b, bulge):
    """多段线的一段：凸度 = tan(圆心角 / 4)，正的是逆时针。"""
    chord = math.dist(a, b)
    sweep = 4.0 * math.atan(abs(bulge))
    radius = chord / (2.0 * math.sin(sweep / 2.0))
    ccw = bulge > 0
    h = (chord / 2.0) / math.tan(sweep / 2.0)
    nx, ny = -(b[1] - a[1]) / chord, (b[0] - a[0]) / chord
    side = h if ccw else -h
    center = ((a[0] + b[0]) / 2.0 + nx * side, (a[1] + b[1]) / 2.0 + ny * side)
    return arc(center, radius, a, b, ccw, sweep)


def _poly(*pts):
    return [line(pts[k], pts[(k + 1) % len(pts)]) for k in range(len(pts))]


def _m(shape) -> dict:
    out: dict = {}
    for name, v in shape.measures:
        out.setdefault(name, []).append(round(v, 2))
    return out


def test_axis_rectangle_and_tilted_rectangle_are_told_apart():
    r = describe(_poly((0, 0), (1200, 0), (1200, 2000), (0, 2000)))
    assert r.kind == "矩形" and _m(r) == {"宽": [1200.0], "高": [2000.0]}
    c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
    pts = [(0, 0), (1000 * c, 1000 * s), (1000 * c - 500 * s, 1000 * s + 500 * c), (-500 * s, 500 * c)]
    t = describe(_poly(*pts))
    assert t.kind == "斜放的矩形" and _m(t)["长边"] == [1000.0] and _m(t)["短边"] == [500.0] and _m(t)["倾角"] == [30.0]


def test_parallelogram_gives_base_slant_height_and_angle():
    p = describe(_poly((0, 0), (1200, 0), (1500, 900), (300, 900)))
    assert p.kind == "平行四边形"
    assert _m(p) == {"底边": [1200.0], "斜边": [948.68], "高": [900.0], "夹角": [71.57]}
    assert p.text == "底边 1200、斜边 948.68、高 900、夹角 71.6°"
    rhombus = describe(_poly((0, 0), (500, 0), (800, 400), (300, 400)))
    assert rhombus.kind == "菱形" and _m(rhombus)["边长"] == [500.0] and _m(rhombus)["高"] == [400.0]
    # 竖着的那一对平行边更长、没有横边：底边取长的那一对
    tall = describe(_poly((0, 0), (300, 200), (300, 2200), (0, 2000)))
    assert tall.kind == "平行四边形" and _m(tall)["底边"] == [2000.0] and _m(tall)["高"] == [300.0]


def test_trapezoids_name_their_bases_height_and_legs():
    iso = describe(_poly((0, 0), (1200, 0), (1000, 1500), (200, 1500)))
    assert iso.kind == "等腰梯形"
    assert _m(iso) == {"上底": [800.0], "下底": [1200.0], "高": [1500.0], "左腰": [1513.27], "右腰": [1513.27]}
    right = describe(_poly((0, 0), (1200, 0), (800, 1500), (0, 1500)))
    assert right.kind == "直角梯形" and _m(right) == {"上底": [800.0], "下底": [1200.0], "高": [1500.0], "斜边": [1552.42]}
    plain = describe(_poly((0, 0), (1200, 0), (1100, 1500), (400, 1500)))
    assert plain.kind == "梯形" and _m(plain)["左腰"] == [1552.42] and _m(plain)["右腰"] == [1503.33]
    # 楼梯下面那种：两条竖边一长一短、底边横着、顶边斜着
    stair = describe(_poly((0, 0), (900, 0), (900, 1800), (0, 1200)))
    assert stair.kind == "直角梯形" and _m(stair) == {"左边高": [1200.0], "右边高": [1800.0], "宽": [900.0], "斜边": [1081.67]}
    # 一条边画成两段（中间多一个顶点）不改变它是什么形
    split = describe([line((0, 0), (600, 0)), line((600, 0), (1200, 0)), line((1200, 0), (1000, 1500)),
                      line((1000, 1500), (200, 1500)), line((200, 1500), (0, 0))])
    assert split.kind == "等腰梯形"


def test_triangles_and_other_polygons():
    assert describe(_poly((0, 0), (3000, 0), (0, 4000))).kind == "直角三角形"
    assert _m(describe(_poly((0, 0), (3000, 0), (0, 4000)))) == {"直角边": [4000.0, 3000.0], "斜边": [5000.0]}
    iso = describe(_poly((0, 0), (1000, 0), (500, 1200)))
    assert iso.kind == "等腰三角形" and _m(iso) == {"底": [1000.0], "腰": [1300.0], "高": [1200.0]}
    any3 = describe(_poly((0, 0), (1000, 0), (300, 700)))
    assert any3.kind == "三角形" and _m(any3)["底"] == [1000.0] and _m(any3)["高"] == [700.0]
    cut = describe(_poly((0, 0), (1000, 0), (1000, 1700), (700, 2000), (0, 2000)))
    assert cut.kind == "切角矩形" and _m(cut) == {"宽": [1000.0], "高": [2000.0], "切角横向": [300.0], "切角竖向": [300.0]}
    ell = describe(_poly((0, 0), (1000, 0), (1000, 800), (400, 800), (400, 2000), (0, 2000)))
    assert ell.kind == "L形" and _m(ell) == {"宽": [1000.0], "高": [2000.0], "缺角宽": [600.0], "缺角高": [1200.0]}
    odd = describe(_poly((0, 0), (1000, 0), (1300, 500), (1000, 1000), (0, 1000), (-300, 500)))
    assert odd.kind == "六边形" and odd.listed and "直边 1000 / 583.1" in odd.text
    quad = describe(_poly((0, 0), (1000, 0), (1200, 900), (-100, 700)))
    assert quad.kind == "四边形" and quad.listed


def test_circle_from_arcs_and_from_a_bulged_polyline():
    two = [arc_from_angles((0, 0), 600, 0, 180), arc_from_angles((0, 0), 600, 180, 360)]
    c = describe(chain(two))
    assert c.kind == "圆形" and _m(c) == {"直径": [1200.0], "半径": [600.0]} and c.text == "直径 1200、半径 600"
    # 两个顶点、凸度都是 1 的闭合多段线也是一个圆
    poly = [arc_from_bulge((0, 0), (1000, 0), 1.0), arc_from_bulge((1000, 0), (0, 0), 1.0)]
    assert describe(poly).kind == "圆形" and _m(describe(poly))["直径"] == [1000.0]
    assert describe(shapes.circle_edges((5, 5), 1625)).kind == "圆形"
    assert shapes.describe_ellipse(600, 400).kind == "椭圆形" and shapes.describe_ellipse(600, 400).text == "长轴 1200、短轴 800"
    assert shapes.describe_ellipse(500, 500).kind == "圆形"


def test_arch_and_half_round_arch_report_radius_rise_and_arc_length():
    # 1000 宽、直边 2000、半圆顶 R500：总高 2500（只按端点算会少一截拱高）
    arch = [line((0, 0), (1000, 0)), line((1000, 0), (1000, 2000)), arc_from_angles((500, 2000), 500, 0, 180),
            line((0, 2000), (0, 0))]
    es = chain(arch)
    assert shapes.bbox(es) == pytest.approx((0, 0, 1000, 2500))
    a = describe(es)
    assert a.kind == "半圆拱形"
    assert _m(a) == {"宽": [1000.0], "直边高": [2000.0], "总高": [2500.0], "弧半径": [500.0], "拱高": [500.0],
                     "弧长": [1570.8]}
    # 弧顶比半圆扁：R1000、弦 1000
    rise = 1000 - math.sqrt(1000 ** 2 - 500 ** 2)
    flat = chain([line((0, 0), (1000, 0)), line((1000, 0), (1000, 2000)), arc_from_bulge((1000, 2000), (0, 2000), math.tan(math.asin(0.5) / 2)),
                  line((0, 2000), (0, 0))])
    f = describe(flat)
    assert f.kind == "拱形" and _m(f)["弧半径"] == [1000.0] and _m(f)["拱高"] == [round(rise, 2)]
    assert _m(f)["总高"] == [round(2000 + rise, 2)] and _m(f)["弧长"] == [1047.2]


def test_half_circle_segment_sector_racetrack_and_ring_sector():
    half = describe(chain([line((0, 0), (1200, 0)), arc_from_angles((600, 0), 600, 0, 180)]))
    assert half.kind == "半圆形" and _m(half) == {"直径": [1200.0], "半径": [600.0]}
    seg = describe(chain([line((0, 0), (1000, 0)), arc_from_bulge((1000, 0), (0, 0), 0.3)]))
    assert seg.kind == "弓形" and _m(seg)["弦长"] == [1000.0] and _m(seg)["拱高"] == [150.0]
    sector = describe(chain([line((0, 0), (800, 0)), arc_from_angles((0, 0), 800, 0, 60),
                             line((800 * math.cos(math.radians(60)), 800 * math.sin(math.radians(60))), (0, 0))]))
    assert sector.kind == "扇形" and _m(sector) == {"半径": [800.0], "圆心角": [60.0], "弧长": [837.76]}
    track = describe(chain([line((0, 0), (1000, 0)), arc_from_angles((1000, 200), 200, 270, 90),
                            line((1000, 400), (0, 400)), arc_from_angles((0, 200), 200, 90, 270)]))
    assert track.kind == "跑道形" and _m(track)["总长"] == [1400.0] and _m(track)["宽"] == [400.0]
    # 弯玻璃的平面：同心的内外两条弧 + 两头各一条 15 的短边（真图：R1000 / R985、90°、弧长 1570.8）
    c = (1826.5, 1465.7)
    outer, inner = arc_from_angles(c, 1000, 225, 315), arc_from_angles(c, 985, 225, 315)
    ring = describe(chain([outer, line(outer.b, inner.b), inner, line(inner.a, outer.a)]))
    assert ring.kind == "扇环形"
    assert _m(ring) == {"外半径": [1000.0], "内半径": [985.0], "厚": [15.0], "圆心角": [90.0], "外弧长": [1570.8],
                        "内弧长": [1547.23], "外弦长": [1414.21]}


def test_rounded_rectangle_and_what_is_a_fillet():
    r = 50.0
    es = chain([line((r, 0), (1000 - r, 0)), arc_from_angles((1000 - r, r), r, 270, 360),
                line((1000, r), (1000, 2000 - r)), arc_from_angles((1000 - r, 2000 - r), r, 0, 90),
                line((1000 - r, 2000), (r, 2000)), arc_from_angles((r, 2000 - r), r, 90, 180),
                line((0, 2000 - r), (0, r)), arc_from_angles((r, r), r, 180, 270)])
    s = describe(es)
    assert s.kind == "圆角矩形" and _m(s) == {"宽": [1000.0], "高": [2000.0], "圆角半径": [50.0]}
    assert all(shapes.is_fillet(es, e) for e in es if e.kind == "arc")
    # 门夹缺口：圆心就在玻璃的角点上、往里凹，不是圆角
    notch = chain([line((80, 0), (1000, 0)), line((1000, 0), (1000, 2000)), line((1000, 2000), (0, 2000)),
                   line((0, 2000), (0, 80)), arc((0, 0), 80, (0, 80), (80, 0), False)])
    arcs = [e for e in notch if e.kind == "arc"]
    assert len(arcs) == 1 and not shapes.is_fillet(notch, arcs[0])
    one = describe(chain([line((0, 0), (1000 - 300, 0)), arc_from_angles((700, 300), 300, 270, 360),
                          line((1000, 300), (1000, 2000)), line((1000, 2000), (0, 2000)), line((0, 2000), (0, 0))]))
    assert one.kind == "圆角矩形（1 个圆角）" and _m(one)["圆角半径"] == [300.0]


def test_unknown_arc_shapes_list_every_side_and_arc_and_curves_say_so():
    # 透镜形：两条弧
    lens = describe(chain([arc_from_bulge((0, 0), (1000, 0), 0.4), arc_from_bulge((1000, 0), (0, 0), 0.4)]))
    assert lens.kind == "异形（带弧边）" and lens.listed and len(lens.arcs) == 2
    assert lens.text.startswith("弧边 R") and "弧长" in lens.text and "拱高 200" in lens.text
    # 往里凹的弧照实说
    inward = describe(chain([line((0, 0), (1000, 0)), line((1000, 0), (1000, 1000)),
                             arc_from_bulge((1000, 1000), (0, 1000), -0.3), line((0, 1000), (0, 0))]))
    assert inward.kind == "异形（带弧边）" and "内凹弧 R" in inward.text
    wavy = describe([line((0, 0), (1000, 0)), line((1000, 0), (1000, 1000)),
                     shapes.curve([(1000, 1000), (700, 1200), (300, 900), (0, 1000)]), line((0, 1000), (0, 0))])
    assert wavy.kind == "异形（带曲线边）"
    assert describe([]).kind == "" and describe([line((0, 0), (1, 1))]).kind == ""


def test_chain_orders_and_flips_edges_and_refuses_open_ones():
    es = [line((0, 0), (1000, 0)), line((0, 1000), (0, 0)), line((1000, 1000), (1000, 0)), line((0, 1000), (1000, 1000))]
    ring = chain(es)
    assert ring is not None and all(shapes._dist(ring[k].b, ring[(k + 1) % 4].a) < 1e-9 for k in range(4))
    assert describe(ring).kind == "矩形"
    assert chain(es[:3]) is None


def test_ellipse_points_and_bbox_handle_a_tilted_ellipse():
    box = shapes.ellipse_bbox((0, 0), (600, 0), 0.5)
    assert box == pytest.approx((-600, -300, 600, 300))
    tilted = shapes.ellipse_bbox((0, 0), (0, 600), 0.5)
    assert tilted == pytest.approx((-300, -600, 300, 600))
    pts = shapes.ellipse_points((0, 0), (600, 0), 0.5)
    assert max(p[0] for p in pts) == pytest.approx(600) and max(p[1] for p in pts) == pytest.approx(300, abs=1)


def _bezier(p0, p1, p2, p3, n=8):
    out = [p0]
    for i in range(1, n + 1):
        t = i / n
        u = 1 - t
        out.append(tuple(u ** 3 * a + 3 * u * u * t * b + 3 * u * t * t * c + t ** 3 * d for a, b, c, d in zip(p0, p1, p2, p3)))
    return out


def test_a_bezier_quarter_circle_is_fitted_back_to_its_arc_and_an_ellipse_quarter_is_not():
    """矢量图纸 PDF 上的弧边是贝塞尔曲线（2026-11-16）：圆弧要认得回半径，椭圆弧、样条不能硬当圆弧。"""
    k = 0.5522847498                      # 四分之一圆的贝塞尔控制点系数
    r = 1000.0
    quarter = _bezier((r, 0), (r, k * r), (k * r, r), (0, r))
    e = shapes.fit_arc(quarter, tol=0.5)
    assert e is not None and e.kind == "arc" and e.ccw
    assert e.radius == pytest.approx(r, rel=1e-3) and e.center == pytest.approx((0, 0), abs=1.0)
    assert math.degrees(e.sweep) == pytest.approx(90, abs=0.1) and e.length == pytest.approx(math.pi * r / 2, rel=1e-3)
    # 反着走是顺时针
    assert shapes.fit_arc(list(reversed(quarter)), tol=0.5).ccw is False
    # 椭圆的四分之一（长半轴 1000、短半轴 500）：三点定的圆别的点落不上
    ell = _bezier((1000, 0), (1000, k * 500), (k * 1000, 500), (0, 500))
    assert shapes.fit_arc(ell, tol=0.5) is None
    # 画成曲线的直线、拱高不到容差的浅弧：当直线
    flat = shapes.fit_arc(_bezier((0, 0), (300, 0.1), (700, 0.1), (1000, 0)), tol=0.5)
    assert flat is not None and flat.kind == "line" and flat.length == pytest.approx(1000)
    assert shapes.fit_arc([(0, 0)]) is None


def test_four_fitted_quarters_make_a_circle_and_rounding_drops_the_false_decimals():
    k = 0.5522847498
    r = 500.3
    quads = [((r, 0), (r, k * r), (k * r, r), (0, r)), ((0, r), (-k * r, r), (-r, k * r), (-r, 0)),
             ((-r, 0), (-r, -k * r), (-k * r, -r), (0, -r)), ((0, -r), (k * r, -r), (r, -k * r), (r, 0))]
    edges = [shapes.fit_arc(_bezier(*q), tol=0.5) for q in quads]
    sh = describe(edges, 1.0)
    assert sh.kind == "圆形"
    assert shapes.rounded(sh).text == "直径 1001、半径 500"
    # 角度不取整；弧边、直边都取整
    arch = describe(chain([line((0, 0), (1200.4, 0)), line((1200.4, 0), (1200.4, 1500.2)),
                           arc_from_bulge((1200.4, 1500.2), (0, 1500.2), 0.3), line((0, 1500.2), (0, 0))]))
    text = shapes.rounded(arch).text
    assert text.startswith("宽 1200、直边高 1500、") and "." not in text


# ---------------------------------------------------------------- 宽1 宽2… 高1 高2…（2026-11-24）

@every_row("pts, widths, heights", [
    # 矩形：上下两条一样长、左右两条一样长——照旧一个宽一个高
    ([(0, 0), (1200, 0), (1200, 2000), (0, 2000)], [], []),
    # 比对组3 FX-40：右下角 115×5 的缺口（上沿整条 926、下沿 811；左边整条 3332、右边 3327）
    ([(0, 0), (811, 0), (811, 5), (926, 5), (926, 3332), (0, 3332)], [926.0, 811.0], [3332.0, 3327.0]),
    # 切角矩形：右上角切掉 300×300
    ([(0, 0), (1000, 0), (1000, 1700), (700, 2000), (0, 2000)], [700.0, 1000.0], [2000.0, 1700.0]),
    # 直角梯形：上底 800、下底 1200；竖边只有左边一条
    ([(0, 0), (1200, 0), (800, 1500), (0, 1500)], [800.0, 1200.0], []),
    # 等腰梯形：两条腰是斜的，不算高
    ([(0, 0), (1200, 0), (1000, 1500), (200, 1500)], [800.0, 1200.0], []),
    # 直角三角形：只有一条底、一条竖边
    ([(0, 0), (1000, 0), (0, 1500)], [], []),
    # 平行四边形：上下两条 1200 一样长，外接框 1500 宽接在后面（最大的那个恒是外接框）
    ([(0, 0), (1200, 0), (1500, 900), (300, 900)], [1200.0, 1500.0], []),
])
def test_sides_touching_the_box_become_widths_and_heights(pts, widths, heights):
    es = _poly(*pts)
    ws, hs = shapes.box_sides(es, 0.5)
    x0, y0, x1, y1 = shapes.bbox(shapes.normalize(es, 0.5))
    assert shapes.side_values(ws, x1 - x0, x1 - x0) == widths
    assert shapes.side_values(hs, y1 - y0, y1 - y0) == heights


def test_arches_round_corners_inner_fillets_and_circles():
    # 拱形：两条直边 1500、总高 1700——高1 1500、高2 1700（最大的那个就是原先那一个高）
    rise, half = 200.0, 500.0
    r = (half ** 2 + rise ** 2) / (2 * rise)
    bulge = math.tan(2 * math.asin(half / r) / 4)
    arch = chain([line((0, 0), (1000, 0)), line((1000, 0), (1000, 1500)),
                  arc_from_bulge((1000, 1500), (0, 1500), bulge), line((0, 1500), (0, 0))])
    ws, hs = shapes.box_sides(arch, 0.5)
    assert shapes.side_values(ws, 1000, 1000) == [] and shapes.side_values(hs, 1700, 1700) == [1500.0, 1700.0]
    # 圆角矩形：上沿那一截伸到两条直线的交点，是整个宽——不分
    rr = 50.0
    rounded = chain([line((rr, 0), (1000 - rr, 0)), arc_from_angles((1000 - rr, rr), rr, 270, 360),
                     line((1000, rr), (1000, 2000 - rr)), arc_from_angles((1000 - rr, 2000 - rr), rr, 0, 90),
                     line((1000 - rr, 2000), (rr, 2000)), arc_from_angles((rr, 2000 - rr), rr, 90, 180),
                     line((0, 2000 - rr), (0, rr)), arc_from_angles((rr, rr), rr, 180, 270)])
    ws, hs = shapes.box_sides(rounded, 0.5)
    assert shapes.side_values(ws, 1000, 1000) == [] and shapes.side_values(hs, 2000, 2000) == []
    # 缺口的里角带一个凹进去的圆角：不贴外框，不算
    inner = chain([line((0, 0), (800, 0)), line((800, 0), (800, 250)),
                   shapes.arc((850, 250), 50, (800, 250), (850, 300), False, math.pi / 2),
                   line((850, 300), (1000, 300)), line((1000, 300), (1000, 2000)), line((1000, 2000), (0, 2000)),
                   line((0, 2000), (0, 0))])
    ws, hs = shapes.box_sides(inner, 0.5)
    assert shapes.side_values(ws, 1000, 1000) == [1000.0, 800.0]
    assert shapes.side_values(hs, 2000, 2000) == [2000.0, 1700.0]
    # 圆：一条贴外框的直边都没有
    assert shapes.box_sides(shapes.circle_edges((5, 5), 1625), 0.5) == ([], [])


def test_side_values_take_the_printed_mark_and_never_exceed_the_box():
    # 量出来 810.6、图上标注印 811：用标注；整条沿的那一条取这一片现在的宽（本来就照标注认的那个数）
    assert shapes.side_values([925.7, 810.6], 926, 925.7, marks=[926, 811]) == [926.0, 811.0]
    # 对不上标注的照量的、留两位
    assert shapes.side_values([925.7, 700.123], 926, 925.7, marks=[926]) == [926.0, 700.12]
    # 一样长的并成一个，只剩一个就不分
    assert shapes.side_values([926.0, 925.8], 926, 926.0) == []
    # 宽还没定（没读出来）不分
    assert shapes.side_values([926.0, 811.0], None, 926.0) == []
