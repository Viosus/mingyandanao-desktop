"""客户的 CAD 图纸 → 一片一片的绘图参数（`bll/dwg/public_cad.py`，2026-12-12）。

图全是现画的（ezdxf 内存里建），尺寸现编，不取自任何真实单据。真案例那一组在 `tests/test_redraw_cad_cases.py`
（只在放着案例与那家标准的电脑上跑）。
"""

from __future__ import annotations

import math
from pathlib import Path

import ezdxf
import pytest

import tests.draw_fixtures as fx
from bll.dwg import draw, public_cad
from bll.dwg.draw import company
from bll.formats import redraw


def _doc():
    doc = ezdxf.new("R2010", setup=True)
    return doc, doc.modelspace()


def _ring(ms, pts):
    for a, b in zip(pts, pts[1:] + pts[:1]):
        ms.add_line(a, b)


def _dim(ms, a, b, *, text="<>", value=None):
    d = ms.add_aligned_dim(p1=a, p2=b, distance=120, text=text)
    d.render()
    # ezdxf 自己 render() 出来的标注不写组码 42（CAD 存盘都带），照真图补上
    d.dimension.dxf.actual_measurement = float(value if value is not None else math.dist(a, b))
    return d


def _vals(nums: list) -> list:
    return [round(n.v, 3) for n in nums]


def _rect_with_dims(ms, x0=0.0, y0=0.0, w=2000.0, h=1000.0):
    pts = [(x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h)]
    _ring(ms, pts)
    _dim(ms, pts[0], pts[1])
    _dim(ms, pts[0], pts[3])
    return pts


# ---------------------------------------------------------------- 认一片

def test_a_dimensioned_rectangle_is_one_quad_piece_and_a_bare_frame_is_not():
    doc, ms = _doc()
    _rect_with_dims(ms)
    ms.add_text("BL-01", dxfattribs={"insert": (800, 500), "height": 60})
    ms.add_text("8+1.52pvb+8", dxfattribs={"insert": (600, -300), "height": 60})
    _ring(ms, [(5000, 0), (9000, 0), (9000, 3000), (5000, 3000)])        # 图框：一条标注都没挂
    got = public_cad.read_doc(doc)
    assert got.said == "" and len(got.pieces) == 1
    piece = got.pieces[0]
    assert piece.name == "BL-01" and piece.config == "8+1.52pvb+8"
    out = piece.spec.outline
    assert out.kind == "quad"
    assert _vals(out.sides) == [2000.0, 1000.0, 2000.0, 1000.0]
    assert out.diag.v == pytest.approx(math.hypot(2000, 1000), abs=1e-3)
    assert {n.src for n in out.sides} == {"cad"}
    assert draw.build(piece.spec, fx.standard()).ok


def test_without_any_dimensioned_ring_it_says_why():
    doc, ms = _doc()
    _ring(ms, [(0, 0), (3000, 0), (3000, 2000), (0, 2000)])
    got = public_cad.read_doc(doc)
    assert got.pieces == [] and got.said


def test_the_lowest_nearly_level_edge_is_turned_flat_and_starts_at_v1():
    """客户图上下边斜着、上边是平的：员工照样把下边摆平（V1 = 下边左头，逆时针）。"""
    doc, ms = _doc()
    rise = 2000 * math.tan(math.radians(3))
    pts = [(0, 0), (2000, rise), (2000, 1200), (0, 1200)]
    _ring(ms, pts)
    _dim(ms, pts[0], pts[1])
    _dim(ms, pts[0], pts[3])
    got = public_cad.read_doc(doc)
    assert len(got.pieces) == 1
    sides = _vals(got.pieces[0].spec.outline.sides)
    assert sides[0] == pytest.approx(math.hypot(2000, rise), abs=1e-3)       # 下边（斜的那条）排第一
    assert sides[2] == pytest.approx(2000.0, abs=1e-3) and sides[3] == pytest.approx(1200.0, abs=1e-3)


def test_a_short_concave_corner_on_a_polygon_is_a_vertex_notch():
    doc, ms = _doc()
    pts = [(0, 0), (2000, 0), (2000, 850), (1850, 850), (1850, 1000), (0, 1000)]
    _ring(ms, pts)
    _dim(ms, pts[0], pts[1])
    _dim(ms, pts[0], pts[5])
    got = public_cad.read_doc(doc)
    assert len(got.pieces) == 1
    spec = got.pieces[0].spec
    assert spec.outline.kind == "points" and len(spec.outline.points) == 6
    assert [(c.on, c.shape) for c in spec.cutouts] == [("V4", "vertex")]
    built = draw.build(spec, fx.standard())
    assert built.ok, built.problems


def test_concentric_circles_are_a_countersunk_hole_and_make_an_ab_pair():
    """同心两圈 = 喇叭孔沉头（小圈孔、大圈大口），片子就是 A / B 合片；剖面上另写的直径 = B 片的孔径。
    孔也认块里画的（客户图上孔常是块）。"""
    doc, ms = _doc()
    _rect_with_dims(ms)
    ms.add_circle((100, 100), 18)
    ms.add_circle((100, 100), 23)
    block = doc.blocks.new("孔")
    block.add_circle((0, 0), 18)
    block.add_circle((0, 0), 23)
    ms.add_blockref("孔", (1900, 100))
    _dim(ms, (2300, 100), (2342, 100), text="%%C42")                       # 剖面上那个 B 片的孔径
    got = public_cad.read_doc(doc)
    assert len(got.pieces) == 1
    spec = got.pieces[0].spec
    assert spec.pair is not None and spec.pair.kind == "ab"
    assert len(spec.holes) == 2
    for hole in spec.holes:
        assert hole.shape == "countersunk"
        assert (hole.dia.v, hole.dia_big.v, hole.dia_b.v) == (36.0, 46.0, 42.0)
    left = spec.holes[0]
    assert [(r.to, round(r.dist.v, 3)) for r in left.at] == [("E1", 100.0), ("E4", 100.0)]
    assert draw.build(spec, fx.standard()).ok


def test_an_arc_edge_is_read_with_its_radius_and_which_way_it_bulges():
    """2026-12-13：带弧的圈也认（中融出图 skill 带的两份异形模板）。凸度 0.5 = 圆心角 4·atan(0.5)、弦 1000 → 半径 625；
    逆时针走的圈上凸度为正 = 往外鼓。带弧的圈不要求挂标注。"""
    import math

    doc, ms = _doc()
    _rect_with_dims(ms)
    ms.add_lwpolyline([(3000, 0, 0.5), (4000, 0, 0), (4000, 800, 0), (3000, 800, 0)], format="xyb", close=True)
    got = public_cad.read_doc(doc)
    assert len(got.pieces) == 2 and not got.notes
    arc_piece = next(p for p in got.pieces if p.spec.outline.arcs)
    (arc,) = arc_piece.spec.outline.arcs
    assert arc.edge == 1 and arc.bulge == "out"
    assert arc.radius.v == pytest.approx(625.0, abs=0.01)
    assert arc.arc_len.v == pytest.approx(625.0 * 4 * math.atan(0.5), abs=0.01)


def test_a_template_like_curved_piece_reads_its_numbers_and_draws_clean():
    """中融异形模板的样子：一条首尾点重合（不标闭合）的多段线，上下两条边是弧，标注全是炸开的块（没有 DIMENSION）。
    读出四条边（弦）、两条对角线、两段弧；照中性标准画出来，自检过、排版检查零问题。"""
    from bll.dwg import draw
    from bll.dwg.draw import layout_check, verify
    from bll.formats import redraw
    from tests import draw_fixtures as fx

    doc, ms = _doc()
    pts = [(1771.06, 658.28, 0.0), (1984.13, 1985.98, 0.0284), (1000.13, 2011.12, 0.0),
           (1005.28, 658.28, -0.0349), (1771.06, 658.28, 0.0)]
    ms.add_lwpolyline(pts, format="xyb")
    got = public_cad.read_doc(doc)
    assert len(got.pieces) == 1, got.said
    o = got.pieces[0].spec.outline
    assert o.kind == "quad" and [round(s.v) for s in o.sides] == [766, 1345, 984, 1353]
    assert sorted(a.bulge for a in o.arcs) == ["in", "out"]
    std = fx.standard()
    built = draw.build(redraw.cad_ready(got.pieces[0].spec, std), std)
    assert built.ok, built.problems
    out = draw.to_doc(built)
    assert verify.check(out, built) == []
    assert layout_check.problems(out) == []


def test_a_broken_file_never_raises(tmp_path):
    bad = tmp_path / "坏.dxf"
    bad.write_bytes(b"not a drawing at all")
    got = public_cad.read_pieces(bad)
    assert got.pieces == [] and got.said


# ---------------------------------------------------------------- 接进「对内绘图」

def _two_piece_file(tmp_path: Path) -> Path:
    doc, ms = _doc()
    _rect_with_dims(ms)
    ms.add_text("BL-01", dxfattribs={"insert": (800, 500), "height": 60})
    _rect_with_dims(ms, x0=3000, w=1500, h=900)
    ms.add_text("BL-02", dxfattribs={"insert": (3600, 400), "height": 60})
    path = tmp_path / "客户图.dxf"
    doc.saveas(path)
    return path


def test_a_cad_file_plans_one_page_per_piece_and_draws_each(tmp_path, monkeypatch):
    from bll import exports

    monkeypatch.setattr(company, "active", lambda **_k: fx.standard())
    monkeypatch.setattr(exports, "export_root", lambda: tmp_path / "out")
    (tmp_path / "out").mkdir()
    src = _two_piece_file(tmp_path)
    plan = redraw.plan_redraw(src, which="in")
    assert plan.ok and len(plan.pages) == 2
    assert [p["title"] for p in plan.pages] == ["BL-01", "BL-02"]
    assert all("spec" in p for p in plan.pages)
    assert plan.std_out is None, "客户 CAD 直接转内部格式，不另出公共格式"
    assert plan.note == redraw.CAD_READ_SAID.format(n=2, names="BL-01、BL-02")
    first = plan.pages[0]["spec"]
    assert first.front.src == "standard" or not fx.standard().get("notes", {}).get("orientation")
    path, said = redraw.render_pieces(plan, [(p["title"], p["spec"]) for p in plan.pages])
    names = sorted(Path(x).name for x in path.split("\n"))
    assert len(names) == 2 and said == "已画成 2 张 DXF。"
    assert names[0].startswith("客户图_BL-01" + redraw.DRAWN_MARK)
    assert names[1].startswith("客户图_BL-02" + redraw.DRAWN_MARK)


def test_a_hand_sketch_with_an_outward_standard_lands_the_public_format_first(tmp_path, monkeypatch):
    """手画图：配了对外标准时先出公共格式、再出内部格式（用户 2026-12-12「先化成一个美观的公共格式CAD，
    然后确认之后再把它转化为内部格式」）。"""
    from bll import exports

    monkeypatch.setattr(exports, "export_root", lambda: tmp_path)
    plan = redraw.RedrawPlan(spec=fx.spec("四角孔"), std=fx.standard(), name="草图.png", which="in",
                             std_out=fx.standard())
    path, _said = redraw.render_redraw(plan, plan.spec)
    names = [Path(x).name for x in path.split("\n")]
    assert len(names) == 2
    assert names[0].startswith("草图" + redraw.OUT_MARK) and names[1].startswith("草图" + redraw.DRAWN_MARK)
    plan.std_out = None
    path, _said = redraw.render_redraw(plan, plan.spec)
    assert "\n" not in path and Path(path).name.startswith("草图" + redraw.DRAWN_MARK)
