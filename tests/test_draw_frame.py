"""公共格式（对外绘图）：图框与标题栏按国标图幅挑比例、实心箭头、纸上字高恒定；对内那一份一笔不变（2026-12-13）。

用户：「公共格式（对外）设想的是拿一个市面上最受欢迎的模板去做。」标准用 `bll/dwg/draw/public_format.py`
出的那一份（不带任何一家的说法与五金预设），对内用自造的中性夹具。
"""

from __future__ import annotations

import pytest

from bll.dwg import draw
from bll.dwg.draw import frame, standard, verify
from schemas.sketch import SketchSpec
from tests import draw_fixtures as fx
from bll.dwg.draw import public_format as public


def _public() -> dict:
    return public.public_standard()


def _built(spec: dict, std: dict):
    built = draw.build(SketchSpec.model_validate(spec), std)
    assert built.ok, built.problems
    return built


def _frame_insert(doc):
    got = [e for e in doc.modelspace().query("INSERT") if e.dxf.name.startswith(frame.BLOCK_PREFIX)]
    return got


def _attribs(ins) -> dict:
    return {a.dxf.tag: a.dxf.text for a in ins.attribs}


def test_the_public_standard_is_valid_and_names_no_company():
    std = _public()
    assert standard.problems(std) == []
    assert std["frame"]["on"] is True and std["dim"]["arrow"] == "closed"
    assert std["frame"]["company"] == "" and std["hardware"] == {}
    assert all(not std["notes"].get(k) for k in ("orientation", "label_a", "label_b", "mark_text", "frit"))


def test_a_framed_drawing_passes_the_self_check_and_fills_the_title_block():
    std = _public()
    built = _built(fx.SPECS["四角孔"], std)
    doc = draw.to_doc(built, {"title": "门店草图", "number": "NC-7", "date": "2026-12-13"})
    assert verify.check(doc, built) == []
    ins = _frame_insert(doc)
    assert len(ins) == 1
    scale = ins[0].dxf.xscale
    assert scale in frame.SCALES and ins[0].dxf.yscale == scale
    assert ins[0].dxf.layer == std["lines"]["frame"]["layer"]
    vals = _attribs(ins[0])
    assert vals["比例"] == f"1:{int(scale)}" and vals["图名"] == "门店草图" and vals["图号"] == "NC-7"
    assert vals["日期"] == "2026-12-13" and vals["单位"] == "mm"
    # 字高按出图比例放大：纸上是 3.5 / 2.5
    heights = {round(s.dxf.dimtxt / scale, 3) for s in doc.dimstyles if s.dxf.name.startswith("BZ-")}
    assert heights <= {3.5, 2.5, 1.8} and 3.5 in heights


def test_the_drawing_fits_above_the_title_block():
    std = _public()
    built = _built(fx.SPECS["四角孔"], std)
    doc = draw.to_doc(built)
    ins = _frame_insert(doc)[0]
    s = ins.dxf.xscale
    blk = doc.blocks[ins.dxf.name]
    paper = max((e for e in blk if e.dxftype() == "LWPOLYLINE"), key=lambda e: max(p[0] for p in e.get_points()))
    w = max(p[0] for p in paper.get_points())
    h = max(p[1] for p in paper.get_points())
    x0, y0, x1, y1 = frame.drawing_area(w, h, True)
    ix, iy = ins.dxf.insert.x, ins.dxf.insert.y
    from ezdxf import bbox

    rest = [e for e in doc.modelspace() if e is not ins]
    box = bbox.extents(rest, fast=True)
    tol = 1e-6
    assert box.extmin.x >= ix + x0 * s - tol and box.extmax.x <= ix + x1 * s + tol
    assert box.extmin.y >= iy + y0 * s - tol and box.extmax.y <= iy + y1 * s + tol


def test_a_bigger_glass_gets_a_smaller_scale():
    std = _public()
    small = draw.to_doc(_built(fx.rect(600, 800), std))
    big = draw.to_doc(_built(fx.rect(2400, 4200), std))
    assert _frame_insert(small)[0].dxf.xscale < _frame_insert(big)[0].dxf.xscale


def test_closed_arrows_for_the_public_format_and_ticks_for_the_internal_one():
    pub = draw.to_doc(_built(fx.SPECS["四角孔"], _public()))
    styles = [s for s in pub.dimstyles if s.dxf.name.startswith("BZ-")]
    assert styles and all(s.dxf.get("dimblk", "") == "" and float(s.dxf.get("dimtsz", 0)) == 0 for s in styles)
    inner = draw.to_doc(_built(fx.SPECS["四角孔"], fx.standard()))
    styles = [s for s in inner.dimstyles if s.dxf.name.startswith("BZ-")]
    assert styles and all(s.dxf.get("dimblk") == "OBLIQUE" for s in styles)
    assert _frame_insert(inner) == []


def test_a_leader_on_a_small_hole_gets_one_arrow_from_outside():
    pub = draw.to_doc(_built(fx.SPECS["对孔定位"], _public()))
    solids = []
    for d in pub.modelspace().query("DIMENSION"):
        if d.dimtype == 3:                      # 直径
            solids += [e for e in pub.blocks[d.dxf.geometry] if e.dxftype() == "SOLID"]
    assert solids and len(solids) == len([d for d in pub.modelspace().query("DIMENSION") if d.dimtype == 3])


def test_an_old_standard_without_the_new_keys_draws_exactly_as_before():
    old = fx.standard()
    for key in ("frame",):
        old.pop(key, None)
    old.get("dim", {}).pop("arrow", None)
    old.get("lines", {}).pop("frame", None)
    m = standard.merged(old)
    assert m["frame"]["on"] is False and m["dim"]["arrow"] == "oblique"
    a = draw.to_doc(_built(fx.SPECS["四角孔"], old))
    b = draw.to_doc(_built(fx.SPECS["四角孔"], fx.standard()))
    assert _frame_insert(a) == [] == _frame_insert(b)
    assert sorted(e.dxftype() for e in a.modelspace()) == sorted(e.dxftype() for e in b.modelspace())


def test_scaled_only_touches_the_lengths():
    std = _public()
    k = 20.0
    s = standard.scaled(std, k)
    for path in standard.LENGTHS:
        assert standard.get(s, path) == pytest.approx(standard.get(std, path) * k)
    for path in ("dim.countersink_angle", "hatch.frit_angle", "layout.pair_gap", "frame.ref_scale"):
        assert standard.get(s, path) == standard.get(std, path)


def test_the_title_block_text_shrinks_to_fit_its_cell():
    long = "某某某某某某某某某某某某某某某某某某某某"
    assert frame.fitted_height("1:20", 28.0, 3.5) == 3.5
    assert frame.TEXT_MIN <= frame.fitted_height(long, 85.0, 5.0) < 5.0


def test_carrying_a_company_standard_takes_its_wording_and_hardware_not_its_style():
    theirs = fx.standard()
    std = public.public_standard(theirs, "某某玻璃有限公司")
    assert std["frame"]["company"] == "某某玻璃有限公司"
    assert std["hardware"] == standard.merged(theirs)["hardware"]
    assert std["notes"]["label_a"] == standard.merged(theirs)["notes"]["label_a"]
    assert std["dim"]["arrow"] == "closed" and std["lines"]["glass"]["lw"] == public.THICK


def test_new_starts_from_baseline_inside_and_from_the_public_format_outside(monkeypatch):
    from bll.dwg.draw import company, standard_form

    monkeypatch.setattr(company, "active", lambda **_k: None)
    assert standard_form.new_standard() == standard.merged({})
    assert standard_form.new_standard("in") == standard.merged({})
    assert standard_form.new_standard("out") == public.public_standard(None, standard_form.new_standard("out")["frame"]["company"])
    assert standard.problems(standard_form.new_standard("out")) == []
