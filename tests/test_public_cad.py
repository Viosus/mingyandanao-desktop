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


# ---------------------------------------------------------------- 没读进来的线（2026-12-13）
# 用户：「没读进来的线用户要知道是哪一条，而且如果一张cad里有复数的图，是需要拆分成多个单张图的。」


def _hidden(doc):
    if "HIDDEN" not in doc.linetypes:
        doc.linetypes.add("HIDDEN", pattern=[12.7, 6.35, -6.35])
    return {"linetype": "HIDDEN"}


def _exploded_dim(doc, ms, a, b, *, name, gap=30.0, h=130.0, off=300.0):
    """中融模板那样炸成块的一条尺寸：两条界线（离顶点 `gap` 起头）、一条尺寸线、一个数。"""
    ux, uy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(ux, uy)
    nx, ny = -uy / length, ux / length
    block = doc.blocks.new(name)
    for p in (a, b):
        block.add_line((p[0] + nx * gap, p[1] + ny * gap), (p[0] + nx * off, p[1] + ny * off))
    block.add_line((a[0] + nx * (off - 50), a[1] + ny * (off - 50)), (b[0] + nx * (off - 50), b[1] + ny * (off - 50)))
    block.add_text(str(round(length)), dxfattribs={"height": h,
                                                   "insert": ((a[0] + b[0]) / 2 + nx * off, (a[1] + b[1]) / 2 + ny * off)})
    ms.add_blockref(name, (0, 0))


def test_lines_left_inside_a_piece_are_listed_with_numbers_and_must_be_ticked():
    """片里画着、没读进外形与孔的线一样一样列出来：大小片的小片（一圈闭合的线）、虚线画的缺口、太大不像孔的圆；
    孔的十字中心线、当了孔的圆不算。确认窗里一样一行，恒待核，勾过才出图。"""
    from bll.dwg import redraw_review as rv

    doc, ms = _doc()
    _rect_with_dims(ms)
    _ring(ms, [(60, 60), (1940, 60), (1940, 940), (60, 940)])                      # 大小片：套在里面的小片
    dash = _hidden(doc)
    for a, b in (((1700, 1000), (1700, 880)), ((1700, 880), (1800, 880)), ((1800, 880), (1800, 1000))):
        ms.add_line(a, b, dxfattribs=dash)                                         # 虚线画的缺口
    ms.add_circle((300, 300), 20)                                                  # 一个孔
    ms.add_line((270, 300), (330, 300))                                            # 孔的十字中心线
    ms.add_line((300, 270), (300, 330))
    ms.add_circle((1000, 500), 400)                                                # 太大，不是孔
    got = public_cad.read_doc(doc)
    assert len(got.pieces) == 1
    piece = got.pieces[0]
    assert len(piece.spec.holes) == 1
    whats = [x.what for x in piece.left]
    assert len(whats) == 3, whats
    assert any(w.startswith("一串虚线（3 段") for w in whats)
    assert any(w.startswith("一圈闭合的线（1880×880）") for w in whats)
    assert any(w.startswith("一个圆（直径 800") for w in whats)
    assert [x.no for x in piece.left] == [1, 2, 3]
    assert all(x.paths for x in piece.left)
    spec = piece.spec
    assert [(u.no, u.text, u.review) for u in spec.unread] == [(x.no, x.what, True) for x in piece.left]
    std = fx.standard()
    assert draw.build(spec, std).ok, "引擎不看没读进来的那几样"
    st = rv.status(spec, std)
    assert not st.can_draw and st.said == "没读进来的还有 3 样待核。"
    rows = [r for r in rv.rows(spec, std) if r.group == "unread" or r.path == "unread"]
    assert rows[0].label == rv.UNREAD_GROUP and rows[0].kind == "group"
    assert [r.label for r in rows[1:]] == [f"{x.no}　{x.what}" for x in piece.left]
    assert all(r.review for r in rows[1:])
    rv.confirm(spec, "unread[0]")
    assert rv.status(spec, std).said == "没读进来的还有 2 样待核。"
    rv.confirm(spec, "unread")
    assert rv.status(spec, std).can_draw


def test_a_frame_drawn_with_lines_around_several_pieces_does_not_swallow_them():
    """图框是一圈线、把几片都围在里面：原先框里每一片的尺寸都算成图框的，图框当成了一片、真正的几片全没了。
    现在只算量在自己外形线上的标注：图框一条都没有，几片照样各拆成一片。"""
    doc, ms = _doc()
    _rect_with_dims(ms)
    _rect_with_dims(ms, x0=3000, w=1500, h=900)
    _ring(ms, [(-500, -800), (5200, -800), (5200, 1800), (-500, 1800)])
    got = public_cad.read_doc(doc)
    assert [[round(v) for v in p.box] for p in got.pieces] == [[0, 0, 2000, 1000], [3000, 0, 4500, 900]]
    assert all(not p.left for p in got.pieces)


def test_a_rounded_frame_around_pieces_is_not_a_piece():
    doc, ms = _doc()
    _rect_with_dims(ms)
    ms.add_lwpolyline([(-500, -800, 0), (2500, -800, 0.2), (2500, 1800, 0), (-500, 1800, 0.2)], format="xyb",
                      close=True)
    got = public_cad.read_doc(doc)
    assert [[round(v) for v in p.box] for p in got.pieces] == [[0, 0, 2000, 1000]]


def test_a_piece_whose_dimensions_were_exploded_into_blocks_is_still_one_piece():
    """中融的图把尺寸炸成了块（界线离顶点 30 起头、没有一条 DIMENSION）：直边的片照样认；片里那种块是标注，不算没读进来。
    片里一个画着一圈线、不带数的块照算没读进来。"""
    doc, ms = _doc()
    pts = [(0, 0), (2000, 0), (2000, 1000), (0, 1000)]
    _ring(ms, pts)
    _exploded_dim(doc, ms, pts[1], pts[0], name="D1")
    _exploded_dim(doc, ms, pts[0], pts[3], name="D2")
    _exploded_dim(doc, ms, (800, 400), (1100, 400), name="D3", gap=0, off=60)      # 片里的一条尺寸
    block = doc.blocks.new("开口")
    for a, b in (((0, 0), (200, 0)), ((200, 0), (200, 100)), ((200, 100), (0, 100)), ((0, 100), (0, 0))):
        block.add_line(a, b)
    ms.add_blockref("开口", (1500, 600))
    got = public_cad.read_doc(doc)
    assert len(got.pieces) == 1, got.said
    assert [x.what for x in got.pieces[0].left] == ["一个块「开口」"]


def test_the_original_picture_marks_what_was_left_in_red():
    """左边那张原图上描红：同一片，带着没读进来的那几样渲出来的图比不带的多出一片红。"""
    from io import BytesIO

    from PIL import Image

    doc, ms = _doc()
    _rect_with_dims(ms)
    _ring(ms, [(60, 60), (1940, 60), (1940, 940), (60, 940)])
    got = public_cad.read_doc(doc)
    piece = got.pieces[0]
    plain, marked = (public_cad.piece_pngs(doc, [piece.box], lefts=lefts)[0] for lefts in (None, [piece.left]))
    assert plain and marked

    def red(png: bytes) -> int:
        data = Image.open(BytesIO(png)).convert("RGB").tobytes()
        return sum(1 for r, g, b in zip(data[0::3], data[1::3], data[2::3]) if r > 180 and g < 90 and b < 90)

    assert red(marked) > red(plain) + 200


def test_the_plan_says_which_pieces_have_lines_left_and_ticking_them_is_not_editing(tmp_path, monkeypatch):
    """两片的图只有第二片里有没读进来的线：那一句点名第二片；只有它那一页带着待核的那几样。
    勾掉没读进来的那几样不算改了参数——出图照样拿客户图对一遍（`verify.agrees`）。"""
    import copy

    from bll.dwg import redraw_review as rv

    monkeypatch.setattr(company, "active", lambda **_k: fx.standard())
    doc, ms = _doc()
    _rect_with_dims(ms)
    ms.add_text("BL-01", dxfattribs={"insert": (800, 500), "height": 60})
    _rect_with_dims(ms, x0=3000, w=1500, h=900)
    ms.add_text("BL-02", dxfattribs={"insert": (3600, 400), "height": 60})
    _ring(ms, [(3050, 50), (4450, 50), (4450, 850), (3050, 850)])
    src = tmp_path / "客户图.dxf"
    doc.saveas(src)
    plan = redraw.plan_redraw(src, which="in")
    assert [p["title"] for p in plan.pages] == ["BL-01", "BL-02"]
    assert plan.note == (redraw.CAD_READ_SAID.format(n=2, names="BL-01、BL-02")
                         + redraw.CAD_LEFT_SAID.format(names="BL-02"))
    assert not plan.pages[0]["spec"].unread and len(plan.pages[1]["spec"].unread) == 1
    ticked = copy.deepcopy(plan.pages[1]["spec"])
    rv.confirm(ticked, "unread")
    assert redraw._untouched_marks(plan, "BL-02", ticked) == list(plan.pages[1]["marks"])   # noqa: SLF001


def test_a_figure_whose_glass_never_closes_into_a_ring_is_named_not_silently_dropped():
    """一张图上几张小图：一张的玻璃画成丁字口（线没接成一圈），读不出来。原先那张小图的框当成了一片；
    现在框不算一片，那一处点名说出来（「复数的图要拆分成多个单张图」，拆不出来的要说）。"""
    doc, ms = _doc()
    _rect_with_dims(ms)
    ms.add_text("BL-01", dxfattribs={"insert": (800, 500), "height": 60})
    _ring(ms, [(3000, -300), (6000, -300), (6000, 1500), (3000, 1500)])            # 第二张小图的框
    for a, b in (((3200, 0), (5800, 0)), ((3200, 0), (3200, 1200)), ((5800, 0), (5800, 1200)),
                 ((3100, 1200), (5900, 1200))):                                   # 上边伸出去：没接成一圈
        ms.add_line(a, b)
    _dim(ms, (3200, 0), (5800, 0))
    _dim(ms, (3200, 0), (3200, 1200))
    ms.add_text("BL-02", dxfattribs={"insert": (4300, 600), "height": 60})
    got = public_cad.read_doc(doc)
    assert [p.name for p in got.pieces] == ["BL-01"]
    assert got.skipped == ["BL-02"]
    assert redraw.skipped_said(got.skipped) == "BL-02 那里画着尺寸，没认出一片玻璃。"
    assert redraw.skipped_said(["", "BL-02", ""]) == "BL-02 那里画着尺寸，没认出一片玻璃。另有 2 处画着尺寸，没认出一片玻璃。"


def test_identical_things_drawn_many_times_are_one_row_and_a_drawing_full_of_lines_is_one_row():
    """同样的一圈画了好多处并成一行「共 N 处」；一片里散着几十样（那多半是平面图、立面图）并成一行。"""
    doc, ms = _doc()
    _rect_with_dims(ms, w=4000, h=3000)
    for k in range(5):
        x = 300 + k * 700
        _ring(ms, [(x, 1000), (x + 400, 1000), (x + 400, 1600), (x, 1600)])
    got = public_cad.read_doc(doc)
    assert [x.what for x in got.pieces[0].left] == ["一圈闭合的线（400×600），共 5 处"]
    assert len(got.pieces[0].left[0].paths) == 20

    doc, ms = _doc()
    _rect_with_dims(ms, w=4000, h=3000)
    for k in range(40):
        x, y = 200 + (k % 8) * 450, 300 + (k // 8) * 500
        ms.add_line((x, y), (x + 100 + k, y + 100))
    got = public_cad.read_doc(doc)
    (row,) = got.pieces[0].left
    assert row.what.startswith("一大片线（40 样")


def test_section_views_beside_a_piece_are_not_pieces_of_their_own():
    """一个框里画正面加上下、左右两个剖面（武清那种加工图）：剖面窄边是玻璃厚度、长边和正面一样长，不是一片；
    原先一片玻璃出三张图。"""
    doc, ms = _doc()
    _rect_with_dims(ms, w=1381.3, h=3592)
    top = [(0, 3800), (1381.3, 3800), (1381.3, 3860), (0, 3860)]
    side = [(1600, 0), (1660, 0), (1660, 3592), (1600, 3592)]
    for pts in (top, side):
        _ring(ms, pts)
        _dim(ms, pts[0], pts[1])
        _dim(ms, pts[0], pts[3])
    got = public_cad.read_doc(doc)
    assert [[round(v) for v in p.box] for p in got.pieces] == [[0, 0, 1381, 3592]]


def test_a_revision_cloud_and_a_huge_plan_frame_are_not_pieces():
    """审图圈出来的云线（一圈全是弧、弧又多）、比 25 米还长的大框都不是一片。"""
    doc, ms = _doc()
    _rect_with_dims(ms)
    pts = []
    for k in range(16):
        a = 2 * math.pi * k / 16
        pts.append((6000 + 1500 * math.cos(a), 500 + 1000 * math.sin(a), 0.4))
    ms.add_lwpolyline(pts, format="xyb", close=True)
    _rect_with_dims(ms, x0=-40000, w=30000, h=8000)
    got = public_cad.read_doc(doc)
    assert [[round(v) for v in p.box] for p in got.pieces] == [[0, 0, 2000, 1000]]


def test_the_small_piece_inside_is_said_once_not_also_as_a_figure_left_unread():
    """大小片里那一片小的标了自己的尺寸：只在「没读进来的线」里说一次，不再当成「画着尺寸、没认出一片玻璃」。"""
    doc, ms = _doc()
    _rect_with_dims(ms)
    inner = [(60, 60), (1940, 60), (1940, 940), (60, 940)]
    _ring(ms, inner)
    _dim(ms, inner[0], inner[1])
    _dim(ms, inner[0], inner[3])
    got = public_cad.read_doc(doc)
    assert len(got.pieces) == 1 and got.skipped == []
    assert [x.what for x in got.pieces[0].left] == ["一圈闭合的线（1880×880）"]
