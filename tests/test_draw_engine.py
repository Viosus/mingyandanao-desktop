"""手画图转绘的绘制引擎：标准、几何、解参数、自动标注、写 DXF、画完自检（2026-12-02）。

零模型、零联网、不碰库；标准用自造的中性夹具（`tests/draw_fixtures.py`）。
"""

from __future__ import annotations

import io
import math
from collections import Counter

import ezdxf
import pytest

from bll.dwg import draw
from bll.dwg.draw import emit, geometry as g, hardware, standard, verify
from bll.dwg.draw.resolve import resolve
from bll.dwg.draw.standard import Std
from tests import draw_fixtures as fx
from tests.every_row import every_row

STD = fx.standard()


def _doc(name: str):
    built = draw.build(fx.spec(name), STD)
    assert built.ok, built.problems
    return draw.to_doc(built), built


def _reread(doc):
    stream = io.StringIO()
    doc.write(stream)
    return ezdxf.read(io.StringIO(stream.getvalue()))


# ---------------------------------------------------------------- 标准

def test_baseline_is_legal_and_carries_nothing_of_any_one_factory():
    assert standard.problems(standard.BASELINE) == []
    notes = standard.BASELINE["notes"]
    assert notes["orientation"] == [] and notes["frit"] == []
    assert notes["label_a"] == notes["label_b"] == notes["mark_text"] == notes["mark_corner"] == ""
    assert standard.BASELINE["hardware"] == {}
    # 玻璃本身的线比标记线粗（用户点名要的线宽区分）
    lines = standard.BASELINE["lines"]
    assert lines["glass"]["lw"] > lines["dim"]["lw"] and lines["waterjet"]["lw"] > lines["hatch"]["lw"]


def test_every_field_in_the_catalog_exists_in_the_baseline_and_is_checked():
    for f in standard.FIELDS:
        assert standard.get(standard.BASELINE, f.path) is not None, f.path
    # 每一格放一个坏值都被点名
    bad_of = {"num": "x", "int": "x", "color": 999, "lw": 41, "bool": "yes", "choice": "??", "text": "a\nb",
              "lines": "不是列表", "hardware": []}
    for f in standard.FIELDS:
        broken = standard.put(STD, f.path, bad_of[f.kind])
        assert standard.problems(broken), f.path


def test_merge_fills_missing_keys_and_keeps_unknown_ones():
    m = standard.merged({"dim": {"tick": 10.0}, "将来的键": {"a": 1}})
    assert m["dim"]["tick"] == 10.0 and m["dim"]["ext_offset"] == standard.BASELINE["dim"]["ext_offset"]
    assert m["将来的键"] == {"a": 1}
    assert standard.BASELINE["dim"]["tick"] != 10.0          # 没有就地改基线


def test_dump_and_load_round_trip_and_fingerprint_follows_content():
    text = standard.dumps(STD)
    back, bad = standard.loads(text)
    assert bad == [] and back == standard.merged(STD)
    assert standard.fingerprint(back) == standard.fingerprint(STD)
    assert standard.fingerprint(standard.put(STD, "dim.tick", 25.0)) != standard.fingerprint(STD)
    assert standard.loads("")[0] is None and standard.loads("不是标准")[0] is None
    yaml_text = "name: 另一份\ndim:\n  tick: 12\n"
    got, bad = standard.loads(yaml_text)
    assert bad == [] and got["dim"]["tick"] == 12 and got["name"] == "另一份"


def test_lacks_names_what_a_drawing_needs_from_the_standard():
    assert standard.lacks(STD, ["hardware:样例夹", "notes.waterjet"]) == []
    out = standard.lacks(standard.BASELINE, ["hardware:样例夹", "notes.frit"])
    assert len(out) == 2 and "样例夹" in out[0]


# ---------------------------------------------------------------- 几何与五金

def test_arc_through_bulges_to_the_asked_side():
    seg = g.arc_through((0, 0), (100, 0), 80, bulge_left=True)
    assert seg.mid()[1] > 0 and not seg.ccw
    seg = g.arc_through((0, 0), (100, 0), 80, bulge_left=False)
    assert seg.mid()[1] < 0 and seg.ccw
    assert g.arc_through((0, 0), (100, 0), 40, bulge_left=True) is None       # 弦比直径还长


def test_door_clamp_path_matches_its_numbers():
    p = STD["hardware"]["样例夹"]["params"]
    path, along, depth = hardware.corner_path("door_clamp", {k: float(v) for k, v in p.items()})
    assert depth == 30 and along == pytest.approx(50 + math.sqrt(70 ** 2 - 40 ** 2))
    assert path[0].a == (0.0, 30.0) and path[-1].b == pytest.approx((along, 0.0))
    assert path[-1].is_arc and path[-1].r == pytest.approx(70.0)


def test_butterfly_path_is_closed_symmetric_and_as_deep_as_asked():
    p = {k: float(v) for k, v in STD["hardware"]["样例蝶"]["params"].items()}
    path = hardware.butterfly_path(p)
    assert path[0].a == (0.0, 0.0) and path[-1].b == pytest.approx((p["opening"], 0.0))
    for a, b in zip(path, path[1:]):
        assert g.same(a.b, b.a, 1e-6)
    box = g.bbox(path)
    assert box[3] == pytest.approx(p["depth"] + p["lobe_r"])                  # 最深处 = 圆心离边 + 圆头半径
    assert box[0] + box[2] == pytest.approx(p["opening"])                     # 左右对称
    assert hardware.params_problem(hardware.FAMILIES["butterfly"], {**p, "pitch": 5}) != ""


def test_preset_problems_are_plain_sentences():
    assert hardware.presets_problem(STD["hardware"]) == ""
    assert "没填" in hardware.presets_problem({"坏的": {"family": "slot", "params": {"w": 100}}})
    assert hardware.presets_problem({"坏的": {"family": "不认识"}}) != ""


# ---------------------------------------------------------------- 解参数

def test_missing_numbers_are_reported_not_invented():
    spec = fx.spec("光板")
    spec.outline.width.v = None
    model = resolve(spec, Std(STD))
    assert not model.ok and model.problems == ["宽未提供"] and model.panes == []
    assert draw.write(spec, STD, "不会写出来.dxf") == ("", "宽未提供。")


def test_hole_positions_follow_the_refs_people_wrote():
    model = resolve(fx.spec("对孔定位"), Std(STD))
    assert model.ok
    h1, h2 = model.panes[0].holes
    assert h1.center == pytest.approx((1200 - 90, 500)) and h2.center == pytest.approx((1200 - 90, 1400))
    assert [round(r.value) for r in h2.refs] == [90, 900]
    # 第二条基准量的是从另一个孔心到这个孔心
    assert h2.refs[1].a == pytest.approx(h1.center) and h2.refs[1].b == pytest.approx(h2.center)


def test_parallel_refs_and_holes_outside_the_glass_are_problems():
    spec = fx.spec("光板")
    spec.holes = fx.SketchSpec.model_validate(fx.rect(holes=[{"dia": fx.N(20), "at": [fx.R("L", 100), fx.R("R", 100)]}])).holes
    assert any("平行" in p for p in resolve(spec, Std(STD)).problems)
    spec.holes = fx.SketchSpec.model_validate(fx.rect(holes=[{"dia": fx.N(20), "at": [fx.R("L", 5), fx.R("B", 100)]}])).holes
    assert any("玻璃外面" in p for p in resolve(spec, Std(STD)).problems)


def test_overlapping_openings_and_unknown_presets_are_problems():
    spec = fx.SketchSpec.model_validate(fx.rect(1000, 1000, cutouts=[
        {"on": "B", "start": fx.R("L", 100), "w": fx.N(300), "d": fx.N(50)},
        {"on": "B", "start": fx.R("L", 300), "w": fx.N(300), "d": fx.N(50)}]))
    assert any("压着" in p for p in resolve(spec, Std(STD)).problems)
    spec = fx.SketchSpec.model_validate(fx.rect(hardware=[{"preset": "没有这个", "on": "TL"}]))
    assert any("没有这个" in p for p in resolve(spec, Std(STD)).problems)


def test_edge_opening_measured_from_either_end_lands_in_the_same_place():
    a = fx.SketchSpec.model_validate(fx.rect(1500, 1000, cutouts=[
        {"on": "B", "start": fx.R("L", 500), "w": fx.N(200), "d": fx.N(120)}]))
    b = fx.SketchSpec.model_validate(fx.rect(1500, 1000, cutouts=[
        {"on": "B", "start": fx.R("R", 800), "w": fx.N(200), "d": fx.N(120)}]))
    ma, mb = resolve(a, Std(STD)).panes[0].mods[0], resolve(b, Std(STD)).panes[0].mods[0]
    assert ma.a == pytest.approx(mb.a) and ma.b == pytest.approx(mb.b) and ma.a == pytest.approx((500, 0))


def test_quad_is_solved_from_sides_and_one_diagonal_and_checks_the_other():
    spec = fx.spec("四边形")
    model = resolve(spec, Std(STD))
    v = model.panes[0].verts
    lens = [g.dist(v[i], v[(i + 1) % 4]) for i in range(4)]
    assert lens == pytest.approx([830, 1060, 850, 1260])
    assert g.dist(v[0], v[2]) == pytest.approx(1350)
    spec.outline.diag2.v = 9999.0                       # 多给的那条对不上：说一句，不挡路
    model = resolve(spec, Std(STD))
    assert model.ok and any("另一条对角线" in n for n in model.notes)


def test_waterjet_style_draws_the_chord_solid_and_the_opening_dashed():
    pane = resolve(fx.spec("水切线画法"), Std(STD)).panes[0]
    assert len(pane.hidden) == 1 and len(pane.solid) == 6 and len(pane.ring) == 6
    assert all(not s.is_arc for s in pane.solid) and any(s.is_arc for s in pane.ring)
    assert g.closed(pane.ring) and g.closed(pane.solid)


def test_two_panes_filter_features_and_swap_the_hole_size_for_b():
    model = resolve(fx.spec("两片"), Std(STD))
    a, b = model.panes
    assert [round(h.dia) for h in a.holes] == [12] and sorted(round(h.dia) for h in b.holes) == [12, 16]


# ---------------------------------------------------------------- 标注

def _dims(name: str):
    """这一张图主视图上排出来的标注（走引擎自己的排版那条路，不另传开关）。"""
    _document, built = _doc(name)
    return built.sheet.views[0].annot.dims


def test_plain_rect_gets_exactly_the_two_overall_dims():
    dims = _dims("光板")
    assert sorted((d.kind, d.angle, d.value) for d in dims) == [("lin", 0.0, 1200.0), ("lin", 90.0, 2000.0)]
    assert all(d.overall and d.h == STD["dim"]["h_overall"] for d in dims)


def test_four_corner_holes_are_chained_to_both_edges_and_one_diameter_is_called_out():
    dims = _dims("四角孔")
    lin = Counter((d.angle, round(d.value, 1)) for d in dims if d.kind == "lin")
    assert lin[(0.0, 110.0)] == 2 and lin[(0.0, 980.0)] == 1         # 两排孔横向位置一样：只排一条
    assert lin[(90.0, 120.0)] == 2 and lin[(90.0, 1760.0)] == 1
    assert [d.value for d in dims if d.kind == "diameter"] == [36.0]


def test_chain_along_an_edge_adds_up_to_that_edge():
    dims = _dims("边上方口")
    chain = sorted(d.value for d in dims if d.kind == "lin" and d.angle == 0.0 and not d.overall)
    assert chain == [200.0, 500.0, 800.0] and sum(chain) == 1500.0
    assert any(d.kind == "lin" and d.value == 120.0 for d in dims)   # 深
    assert any(d.kind == "radius" and d.value == 20.0 for d in dims)


def test_same_spec_plans_the_same_dims_twice():
    assert _dims("门夹地锁") == _dims("门夹地锁")


def test_shown_number_is_always_a_whole_number():
    # 2026-12-10 中融拍板「不用精确到小数点后，全部还是用整数」：四舍五入
    assert [emit.shown_number(v) for v in (1360, 299.5, 299.74, 91.75, 0.5)] == ["1360", "300", "300", "92", "1"]


def test_crowded_chain_flips_alternate_texts_instead_of_stacking_them():
    dims = _dims("蝴蝶夹")
    left = [d for d in dims if d.kind == "lin" and d.angle == 90.0 and not d.overall]
    assert any(d.flip for d in left) and not all(d.flip for d in left)


def test_quad_gets_edge_dims_two_offset_diagonals_and_the_overall_size():
    """2026-12-12 照中融人工拆的图改：对角线的尺寸线偏出去（不压在对角线上），外接框的总宽总高也标
    （左边那条略斜：边长 1260、总高 1259.96，两样都标，同人工图 NC306 的 1785 / 1785）。"""
    dims = _dims("四边形")
    assert not any(d.on_line for d in dims)
    diagonals = [d for d in dims if d.kind == "aligned" and d.text_at != 0.5]
    assert sorted(round(d.value) for d in diagonals) == [1350, 1503]
    for d in diagonals:                       # 尺寸线离对角线一截、偏在右边（+x）那一侧
        ux, uy = d.b[0] - d.a[0], d.b[1] - d.a[1]
        size = (ux * ux + uy * uy) ** 0.5
        apart = ((d.base[0] - d.a[0]) * uy - (d.base[1] - d.a[1]) * ux) / size
        assert abs(apart) > 100.0
        side_x = (d.base[0] - d.a[0]) - ux * (((d.base[0] - d.a[0]) * ux + (d.base[1] - d.a[1]) * uy) / size ** 2)
        assert side_x > 0.0
    overall = sorted((d.angle, round(d.value)) for d in dims if d.overall)
    assert overall == [(0.0, 836), (90.0, 1260)]
    edges = sorted(round(d.value) for d in dims if not d.overall and d not in diagonals)
    assert edges == [830, 850, 1060, 1260]


def test_countersunk_pair_opens_the_cone_on_a_only_and_spaces_each_row_of_holes():
    """2026-12-12 照中融模板「开喇叭孔沉头（大小孔）」：A 片画大口那一圈、只写大口；B 片是直孔、写 B 片的孔径；
    离同一条边一样远的两个孔另标孔距，标在片内。"""
    doc, built = _doc("沉头两片")
    by_key = {v.pane.key: v for v in built.sheet.views}
    assert {h.shape for h in by_key["A"].pane.holes} == {"countersunk"}
    assert {(h.shape, h.dia) for h in by_key["B"].pane.holes} == {("round", 34.0)}
    radii = sorted(round(c.dxf.radius, 3) for c in _reread(doc).modelspace().query("CIRCLE"))
    assert radii == [17.0] * 4 + [19.0] * 4
    for key, big in (("A", 38.0), ("B", 34.0)):
        view = by_key[key]
        leaders = [d for d in view.annot.dims if d.kind == "diameter"]
        assert [(d.value, d.text) for d in leaders] == [(big, "")]
        x0, y0, x1, y1 = view.pane.box
        spans = [d for d in view.annot.dims if d.kind == "lin" and not d.overall and d.angle == 0.0
                 and abs(d.a[1] - d.b[1]) < 1.0 and d.a[1] not in (y0, y1)]
        assert len(spans) == 2                      # 上下两排各一段
        for d in spans:
            assert y0 < d.base[1] < y1 and x0 < min(d.a[0], d.b[0]) and max(d.a[0], d.b[0]) < x1
            assert d.h < STD["dim"]["h_detail"]     # 孔位尺寸比边长小一档


# ---------------------------------------------------------------- 写 DXF、自检

@every_row("name", sorted(fx.SPECS))
def test_every_fixture_draws_and_passes_its_own_check(name):
    doc, built = _doc(name)
    assert verify.check(doc, built) == []


def test_document_is_millimetres_with_the_standards_layers_and_lineweights():
    doc, _built = _doc("四角孔")
    back = _reread(doc)
    assert back.header["$INSUNITS"] == 4 and back.header["$LWDISPLAY"] == 1
    assert back.layers.get("G-GLASS").dxf.lineweight == 50 and back.layers.get("G-DIM").dxf.lineweight == 18
    kinds = Counter((e.dxftype(), e.dxf.layer) for e in back.modelspace())
    assert kinds[("LINE", "G-GLASS")] == 4 and kinds[("CIRCLE", "G-GLASS")] == 4
    # 顶层的 LINE / ARC / CIRCLE 只在玻璃那一层
    assert all(layer == "G-GLASS" for (kind, layer) in kinds if kind in ("LINE", "ARC", "CIRCLE"))


def test_dimensions_are_real_entities_with_group_42_and_the_standards_style():
    doc, built = _doc("四角孔")
    back = _reread(doc)
    dims = [e for e in back.modelspace() if e.dxftype() == "DIMENSION"]
    assert dims and all(e.dxf.get("actual_measurement") is not None for e in dims)
    style = back.dimstyles.get(dims[0].dxf.dimstyle)
    assert style.dxf.dimasz == 24.0 and style.dxf.dimexo == 20.0 and style.dxf.dimexe == 25.0
    assert style.dxf.dimgap == 15.0 and style.dxf.dimclrt == 2 and style.dxf.dimlwd == 18
    assert style.dxf.dimblk.lstrip("_") == "OBLIQUE"
    # 样式里不写取整那一格（写了 0.0 ezdxf 就直接取整，半毫米显示不出来）；看的是内存里画的那一份
    assert not doc.dimstyles.get(dims[0].dxf.dimstyle).dxf.hasattr("dimrnd")
    # 直径引线：块里是照标准自己画的线和一条字
    dia = next(e for e in dims if (e.dxf.dimtype & 15) == 3)
    words = [x.dxf.text for x in back.blocks[dia.dxf.geometry] if x.dxftype() == "TEXT"]
    assert words == ["D36"] and dia.dxf.actual_measurement == 36.0


def test_half_millimetres_are_rounded_to_a_whole_number_on_the_sheet():
    # 2026-12-10 中融拍板「全部还是用整数」：120.5 四舍五入成 121
    doc, _built = _doc("彩釉带")
    back = _reread(doc)
    shown = Counter()
    for e in back.modelspace():
        if e.dxftype() == "DIMENSION":
            for x in back.blocks[e.dxf.geometry]:
                if x.dxftype() == "MTEXT":
                    shown[x.text] += 1
    assert shown["121"] == 2 and shown["959"] == 1 and "120.5" not in shown and "120" not in shown


def test_waterjet_opening_is_a_dashed_polyline_not_loose_lines():
    doc, _built = _doc("水切线画法")
    back = _reread(doc)
    dashed = [e for e in back.modelspace() if e.dxftype() == "LWPOLYLINE" and e.dxf.layer == "G-CUT"]
    assert len(dashed) == 1 and dashed[0].dxf.linetype == emit.HIDDEN_LTYPE and dashed[0].dxf.flags & 128
    assert any(e.dxftype() == "TEXT" and e.dxf.text == "水刀线" for e in back.modelspace())


def test_check_catches_a_missing_hole_and_a_changed_measurement():
    doc, built = _doc("四角孔")
    msp = doc.modelspace()
    msp.delete_entity(next(e for e in msp if e.dxftype() == "CIRCLE"))
    assert any("孔对不上" in s for s in verify.check(doc, built))
    doc, built = _doc("四角孔")
    next(e for e in doc.modelspace() if e.dxftype() == "DIMENSION").dxf.actual_measurement = 1.0
    assert any("标注对不上" in s for s in verify.check(doc, built))
    doc, built = _doc("四角孔")
    doc.modelspace().add_line((0, 0), (10, 10), dxfattribs={"layer": "G-DIM"})
    assert any("散线" in s for s in verify.check(doc, built))


def test_write_saves_a_file_and_says_nothing_extra(tmp_path):
    path, said = draw.write(fx.spec("门夹地锁"), STD, tmp_path / "中文目录" / "门.dxf")
    assert path and said == ""
    back = ezdxf.readfile(path)
    arcs = [e for e in back.modelspace() if e.dxftype() == "ARC"]
    assert sorted(round(a.dxf.radius) for a in arcs) == [8, 70, 70]       # 两个门夹的过渡弧 + 地锁的内角


def test_two_panes_sit_side_by_side_with_labels_and_the_mark_only_on_b():
    doc, built = _doc("两片")
    assert len(built.sheet.views) == 2
    a, b = built.sheet.views
    assert b.off[0] > a.off[0] + a.pane.width and a.off[1] == b.off[1]
    texts = [e.dxf.text for e in _reread(doc).modelspace() if e.dxftype() == "TEXT"]
    assert "甲片有釉" in texts and "乙片" in texts and texts.count("记") == 1


def test_same_spec_and_standard_draw_the_same_document_twice():
    def dump(name):
        doc, _b = _doc(name)
        skip = ("handle", "owner", "geometry", "dimstyle")       # 句柄与自动起的块名每次不同，不算图的内容
        return sorted(str(sorted((k, str(v)) for k, v in e.dxfattribs().items() if k not in skip))
                      for e in doc.modelspace())
    assert dump("角上开口") == dump("角上开口")


# ---------------------------------------------------------------- 弯钢与圆弧

def test_any_two_bend_numbers_give_the_other_three():
    from bll.dwg.draw import bent
    from schemas.sketch import Bend, Num

    def solve(**kw):
        return bent.solve(Bend(**{k: Num(v=v) for k, v in kw.items()}))

    want = (500.0, 785.4, 90.0, 707.1, 146.4)
    for given in ({"radius": 500, "angle": 90}, {"radius": 500, "arc_len": 785.398}, {"arc_len": 785.398, "angle": 90},
                  {"radius": 500, "chord": 707.107}, {"chord": 707.107, "rise": 146.447},
                  {"radius": 500, "rise": 146.447}, {"arc_len": 785.398, "chord": 707.107},
                  {"arc_len": 785.398, "rise": 146.447}, {"chord": 707.107, "angle": 90}):
        got = solve(**given)
        assert (round(got.radius, 1), round(got.arc_len, 1), round(got.angle, 1), round(got.chord, 1),
                round(got.rise, 1)) == want, given
    with pytest.raises(bent.Unsolved, match="至少要给两样"):
        solve(radius=500)
    with pytest.raises(bent.Unsolved, match="弦长比直径还长"):
        solve(radius=100, chord=300)
    # 多给的一样对不上：记一句，不抛
    assert any("弦长" in n for n in solve(radius=500, angle=90, chord=900).notes)
    assert solve(radius=500, angle=90, straight_a=80, straight_b=60).unfolded == pytest.approx(925.4, abs=0.05)


def test_arc_glass_is_drawn_unfolded_with_a_true_section_under_it():
    doc, built = _doc("圆弧直弯")
    pane = built.model.panes[0]
    assert pane.width == pytest.approx(80 + 785.398 + 80, abs=0.01) and pane.height == 1500
    top = [d for d in built.sheet.views[0].annot.dims if d.kind == "lin" and d.angle == 0.0]
    assert [(round(d.value, 1), d.text) for d in top] == [(80.0, ""), (785.4, "弧785"), (80.0, "")]
    assert not any(d.overall and d.angle == 0.0 for d in built.sheet.views[0].annot.dims), "总宽是程序加出来的，不标"
    extra = Counter(d.kind for d in built.sheet.extra_dims)
    assert extra == Counter({"lin": 1, "aligned": 3, "arc": 1, "radius": 1, "angular": 1})
    back = _reread(doc)
    names = [e.dxf.name for e in back.modelspace() if e.dxftype() == "INSERT"]
    assert len(names) == 1 and names[0].startswith("BZ-剖面-")
    # 剖面装在块里：顶层的玻璃线还是只有立面那四条
    assert Counter(e.dxftype() for e in back.modelspace() if e.dxf.layer == "G-GLASS") == Counter({"LINE": 4})
    angle = next(e for e in back.modelspace() if e.dxftype() == "DIMENSION" and (e.dxf.dimtype & 15) in (2, 5))
    assert angle.dxf.actual_measurement == pytest.approx(math.pi / 2)          # 角度的 42 是弧度
    texts = [e.dxf.text for e in back.modelspace() if e.dxftype() == "TEXT"]
    assert "剖面" in texts and "两边成直角" in texts and texts.count("1") == 2


def test_the_layer_sketch_is_a_block_with_the_sides_and_specs_beside_it():
    doc, built = _doc("弯钢分面")
    back = _reread(doc)
    inserts = [e for e in back.modelspace() if e.dxftype() == "INSERT"]
    assert len(inserts) == 1 and inserts[0].dxf.name.startswith("BZ-分面-")
    block = back.blocks[inserts[0].dxf.name]
    assert sum(1 for e in block if e.dxftype() == "LWPOLYLINE" and e.has_arc) == 4, "两片各两条弧"
    assert sum(1 for e in block if e.dxftype() == "LWPOLYLINE" and e.closed) == 2, "两头各一个间隔条"
    texts = [e.dxf.text for e in back.modelspace() if e.dxftype() == "TEXT"]
    assert texts == ["里", "6白弯钢", "外", "6镀膜弯钢"]
    assert not built.sheet.extra_dims, "示意图不按比例，一个尺寸都不标"
    flat, _b = _doc("平片分面")
    block = next(b for b in _reread(flat).blocks if b.name.startswith("BZ-分面-"))
    assert not any(e.dxftype() == "LWPOLYLINE" and (e.has_arc or e.closed) for e in block), "平的、贴着的：没有弧也没有间隔条"


# ---------------------------------------------------------------- 五金的放大图

def test_door_clamps_get_one_enlarged_bubble_with_true_numbers():
    doc, built = _doc("门夹地锁")
    back = _reread(doc)
    inserts = [e for e in back.modelspace() if e.dxftype() == "INSERT"]
    assert [e.dxf.name[:6] for e in inserts] == ["BZ-放大-"], "两个门夹同一个预设：只画一个圈"
    block = back.blocks[inserts[0].dxf.name]
    kinds = Counter(e.dxftype() for e in block)
    assert kinds["CIRCLE"] == 2 and kinds["ARC"] == 1, "圈里：外圈 + 门夹的孔、一段过渡弧"
    # 圈里的标注：图上按放大后的长度画，显示的是真值
    scaled = [d for d in built.sheet.extra_dims if d.scale > 1]
    assert sorted(round(d.value, 1) for d in scaled if d.kind == "lin") == [30.0, 30.0, 50.0, 107.4, 120.0]
    assert {(d.kind, round(d.value)) for d in scaled if d.kind != "lin"} == {("radius", 70), ("diameter", 18)}
    k = scaled[0].scale
    assert k >= 2 and all(d.scale == k for d in scaled)
    shown = Counter()
    for e in back.modelspace():
        if e.dxftype() == "DIMENSION":
            for x in back.blocks[e.dxf.geometry]:
                if x.dxftype() in ("MTEXT", "TEXT"):
                    shown[x.text if x.dxftype() == "MTEXT" else x.dxf.text] += 1
    assert shown["107"] == 1 and shown["R70"] == 1 and shown["D18"] == 1 and shown["50"] == 1
    # 主视图上不再标门夹自己的数；引线两条指到两个门夹；圈下面写着标准里的那个词
    assert not any(round(d.value) in (70, 18) for d in built.sheet.views[0].annot.dims)
    texts = [e.dxf.text for e in back.modelspace() if e.dxftype() == "TEXT"]
    assert texts.count("大样") == 1


def test_butterfly_clamps_get_a_bubble_and_plain_holes_do_not():
    doc, built = _doc("蝴蝶夹")
    scaled = [d for d in built.sheet.extra_dims if d.scale > 1]
    assert sorted(round(d.value) for d in scaled if d.kind == "lin") == [35, 54, 60]
    assert sorted(round(d.value) for d in scaled if d.kind == "radius") == [3, 7]
    assert verify.check(doc, built) == []
    _doc2, plain = _doc("四角孔")
    assert not plain.sheet.extra_dims
