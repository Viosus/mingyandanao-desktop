"""照中融给 Claude 用的出图 skill（`docs/glass-cad-production-drawing/`，不进 git）补的几样（2026-12-13）。

用户：「我在docs里面放了一个中融方针对图纸工作的已经制作好的skills……看看对图纸工作有什么帮助」→「你先把能做的做了吧」，
随后又放进两份异形模板（「异形开缺_原图.dwg」「异形不开缺_原图.dwg」，带弧边）。

1. **同一排孔的高差 30 以内并成一条链**（`dim.hole_row_tol`）：375 与 380 两个孔原先拆成两排各标「边→孔→边」，
   出两个 1368、孔距 1250 没标——skill 里写着这是真出过的错。
2. **排版检查**（`layout_check`）：字叠字、字压孔、线穿字。内置示例在三份标准下（中性、公共格式；那家的在就加上）一处都不许有。
3. **斜边的字写在和这一侧横平竖直的标注同一侧**：差不多竖着的右边的长度与外面那道总高原先叠在一起（NC302 两个 1785）。
4. **「标」躲开孔与片里的尺寸线**。
5. **客户 CAD 里带弧的边**：读出半径、往外鼓还是往里凹；弧长标在片外、R 不引在弧正中。
6. **和客户原图对一遍**（`verify.agrees`）：人没改过参数的那一片，画出来的角点与孔心要落在客户图上那一点 0.05 毫米以内。
"""

from __future__ import annotations

import glob
from collections import Counter
from pathlib import Path

import pytest

from bll.dwg import draw, public_cad
from bll.dwg.draw import examples, layout_check, public_format, standard, verify
from bll.formats import redraw
from schemas.sketch import SketchSpec
from tests import draw_fixtures as fx

ROOT = Path(__file__).resolve().parent.parent
ZR_STANDARD = ROOT / "docs" / "绘图标准-中融玻璃" / "标准.json"
CASES = ROOT / "docs" / "中融画图"
SKILL_SAMPLES = ROOT / "docs" / "glass-cad-production-drawing" / "docs" / "samples"


def _standards() -> dict:
    out = {"中性": fx.standard(), "公共": public_format.public_standard()}
    if ZR_STANDARD.is_file():
        std, bad = standard.loads(ZR_STANDARD.read_text(encoding="utf-8"))
        if std is not None and not bad:
            out["中融"] = std
    return out


def _shown(e) -> str:
    text = str(e.dxf.get("text", "") or "")
    if text and text != "<>":
        return text
    try:
        lfac = float(e.override().get("dimlfac", 1.0) or 1.0)
    except Exception:  # noqa: BLE001
        lfac = 1.0
    return str(int(float(e.dxf.get("actual_measurement", 0) or 0) * lfac + 0.5))


def _numbers(doc) -> Counter:
    return Counter(_shown(e) for e in doc.modelspace() if e.dxftype() in ("DIMENSION", "ARC_DIMENSION"))


def _frame_layer(built) -> list:
    return [standard.Std(built.std).line("frame")["layer"]]


# ---------------------------------------------------------------- 1. 同一排孔

def _two_holes(dy: float = 5.0, dx_gap: float = 1250.0) -> SketchSpec:
    w = 118 + dx_gap + 118
    return SketchSpec.model_validate(fx.rect(w, 1000, holes=[
        {"id": "h1", "dia": fx.N(38), "at": [fx.R("L", 118), fx.R("B", 375)]},
        {"id": "h2", "dia": fx.N(38), "at": [fx.R("R", 118), fx.R("B", 375 + dy)]}]))


def test_holes_a_few_millimetres_apart_in_height_are_one_row():
    built = draw.build(_two_holes(), fx.standard())
    assert built.ok, built.problems
    doc = draw.to_doc(built)
    got = _numbers(doc)
    assert got["1250"] == 1, "孔距标出来了"
    assert got["1368"] == 0, "不再拆成两排各标「边→孔→边」"
    assert verify.check(doc, built) == []


def test_the_row_tolerance_is_a_standard_field_and_zero_keeps_rows_apart():
    std = standard.put(fx.standard(), "dim.hole_row_tol", 0)
    built = draw.build(_two_holes(), std)
    assert _numbers(draw.to_doc(built))["1250"] == 0, "写 0 = 高差一点点也算两排（原来的样子）"
    assert any(f.path == "dim.hole_row_tol" for f in standard.FIELDS)


def test_two_holes_stacked_close_together_are_not_forced_into_one_row():
    """左右也挨得近（差不到 30）的两个孔是一列：并进一排会排出一段零长的尺寸。"""
    spec = SketchSpec.model_validate(fx.rect(1200, 1600, holes=[
        {"id": "h1", "dia": fx.N(20), "at": [fx.R("L", 300), fx.R("B", 300)]},
        {"id": "h2", "dia": fx.N(20), "at": [fx.R("L", 320), fx.R("B", 320)]}]))
    built = draw.build(spec, fx.standard())
    doc = draw.to_doc(built)
    assert verify.check(doc, built) == []
    assert "0" not in _numbers(doc)


# ---------------------------------------------------------------- 2～4. 排版

@pytest.mark.parametrize("sname", sorted(_standards()))
@pytest.mark.parametrize("name", examples.names())
def test_every_example_draws_without_layout_problems(sname, name):
    std = _standards()[sname]
    spec = examples.spec(name, std)
    if spec is None:
        pytest.skip("这份标准没有这一种")
    built = draw.build(spec, std)
    assert built.ok, built.problems
    doc = draw.to_doc(built, {"title": "示例", "number": "A1", "date": "2026-12-13"})
    assert layout_check.problems(doc, skip_layers=_frame_layer(built)) == []


def _doc_with(*adds):
    import ezdxf

    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    for add in adds:
        add(msp)
    return doc


def test_the_check_finds_overlaps_holes_and_lines_and_spares_short_dimensions():
    over = _doc_with(lambda m: m.add_text("1250", dxfattribs={"height": 100, "insert": (0, 0)}),
                     lambda m: m.add_text("1368", dxfattribs={"height": 100, "insert": (60, 20)}))
    assert layout_check.problems(over) == ["「1250」和「1368」叠在一起"]
    hole = _doc_with(lambda m: m.add_text("标", dxfattribs={"height": 100, "insert": (0, 0)}),
                     lambda m: m.add_circle((50, 50), 20))
    assert layout_check.problems(hole) == ["「标」压在孔上"]
    line = _doc_with(lambda m: m.add_text("水切线", dxfattribs={"height": 100, "insert": (0, 0)}),
                     lambda m: m.add_line((-50, 50), (500, 50)))
    assert layout_check.problems(line) == ["有线穿过「水切线」"]
    assert layout_check.problems(line, kinds=("overlap", "hole")) == [], "出图那一句不说线穿字"
    apart = _doc_with(lambda m: m.add_text("1250", dxfattribs={"height": 100, "insert": (0, 0)}),
                      lambda m: m.add_text("1368", dxfattribs={"height": 100, "insert": (0, 400)}))
    assert layout_check.problems(apart) == []


def test_a_nearly_upright_right_edge_and_the_overall_height_do_not_collide():
    """右边差不多竖着（往里歪 2 毫米）、总高也标在右边：边长的字原先翻到线外、正撞上总高的字。"""
    std = standard.put(fx.standard(), "dim.overall_h", "right")
    spec = SketchSpec.model_validate({"kind": "polygon", "outline": {
        "kind": "quad", "sides": [fx.N(900), fx.N(1100.002), fx.N(880.0), fx.N(1300.0)], "diag": fx.N(1420)}})
    built = draw.build(spec, std)
    assert built.ok, built.problems
    doc = draw.to_doc(built)
    assert layout_check.problems(doc, kinds=("overlap",)) == []


def test_the_mark_keeps_off_a_hole_in_its_corner():
    std = standard.put(standard.put(fx.standard(), "notes.mark_text", "标"), "notes.mark_corner", "BL")
    spec = SketchSpec.model_validate(fx.rect(1000, 1600, mark="BL", holes=[
        {"id": "h1", "dia": fx.N(30), "at": [fx.R("L", 100), fx.R("B", 130)]}]))
    built = draw.build(spec, std)
    doc = draw.to_doc(built)
    assert not [p for p in layout_check.problems(doc) if "标" in p]


def test_the_result_sentence_tells_overlaps_without_refusing_the_drawing(tmp_path, monkeypatch):
    monkeypatch.setattr(draw, "_crowded", lambda doc, built: ["「1」和「2」叠在一起"])
    path, said = draw.write(examples.spec(examples.HOLES, fx.standard()), fx.standard(), tmp_path / "a.dxf")
    assert path and said.endswith("图上「1」和「2」叠在一起。")


# ---------------------------------------------------------------- 5. 弧边（skill 带的两份异形模板）

_TEMPLATE_NUMBERS = {
    # 异形不开缺：模板上（不算朝向说明）的每一个数
    "不开缺": Counter(["1345", "1353", "1357", "1557", "1650", "766", "984", "985", "R5494", "R8661"]),
    # 异形开缺：外形那几个（缺口画在片里的虚线，这一版不读）
    "开缺": Counter(["1095", "1200", "1200", "1222", "1225", "1227", "1639", "1695", "R6114", "R7629"]),
}


#: 还没排开、记在这儿的（只许变短：排开了就删掉那一行，不然测试照样红）
#: 公共格式的不开缺：对角线 1650 往右偏的那道尺寸线伸到底边下面，穿过弧长 766 的字（对角线摆法的事，不是弧的事）
_TEMPLATE_KNOWN = {("公共", "不开缺"): ["有线穿过「766」"]}


def _template_files() -> list:
    return sorted(glob.glob(str(SKILL_SAMPLES / "*.dwg")))


@pytest.mark.skipif(not _template_files(), reason="那份 skill 的两份异形模板不在这台电脑上")
def test_the_two_curved_templates_draw_their_own_numbers_cleanly():
    found = {}
    for f in _template_files():
        got = public_cad.read_pieces(Path(f))
        if not got.pieces and "通道" in (got.said or ""):
            pytest.skip(got.said)
        assert got.pieces, got.said
        for piece in got.pieces:
            for sname, std in _standards().items():
                built = draw.build(redraw.cad_ready(piece.spec, std), std)
                assert built.ok, built.problems
                doc = draw.to_doc(built)
                assert verify.check(doc, built) == []
                assert verify.agrees(doc, built, piece.marks) == []
                which = "不开缺" if len(got.pieces) == 1 else "开缺"
                assert layout_check.problems(doc, skip_layers=_frame_layer(built)) == \
                    _TEMPLATE_KNOWN.get((sname, which), []), (sname, which)
                if sname == "中融":
                    found.setdefault(len(got.pieces), _numbers(doc))
    # 两片的那份是开缺（A / B 两片），一片的是不开缺
    if 1 in found:
        assert found[1] == _TEMPLATE_NUMBERS["不开缺"]
    if 2 in found:
        assert found[2] == _TEMPLATE_NUMBERS["开缺"]


def test_arc_lengths_sit_outside_the_glass_for_both_bulge_directions():
    import ezdxf

    doc = ezdxf.new(setup=True)
    ms = doc.modelspace()
    ms.add_lwpolyline([(1771.06, 658.28, 0.0), (1984.13, 1985.98, 0.0284), (1000.13, 2011.12, 0.0),
                       (1005.28, 658.28, -0.0349), (1771.06, 658.28, 0.0)], format="xyb")
    piece = public_cad.read_doc(doc).pieces[0]
    built = draw.build(redraw.cad_ready(piece.spec, fx.standard()), fx.standard())
    out = draw.to_doc(built)
    view = built.sheet.views[0]
    x0, y0, x1, y1 = view.pane.box
    for e in out.modelspace().query("ARC_DIMENSION"):
        mid_y = e.dxf.defpoint[1] - view.off[1]
        assert not (y0 + 1.0 < mid_y < y1 - 1.0), "弧长那道尺寸弧不在片里"


# ---------------------------------------------------------------- 6. 和客户原图对一遍

def _rect_piece():
    import ezdxf

    doc = ezdxf.new(setup=True)
    ms = doc.modelspace()
    ms.add_lwpolyline([(0, 0), (1500, 0), (1500, 900), (0, 900)], close=True)
    ms.add_circle((120, 130), 15)
    ms.add_circle((1380, 770), 15)
    for p1, p2, base in (((0, 0), (1500, 0), (750, -200)), ((1500, 0), (1500, 900), (1700, 450))):
        d = ms.add_linear_dim(base=base, p1=p1, p2=p2, angle=0 if p1[1] == p2[1] else 90)
        d.render()
    got = public_cad.read_doc(doc)
    assert len(got.pieces) == 1, got.said
    return got.pieces[0]


def test_an_untouched_piece_agrees_with_the_client_drawing_and_a_shifted_one_does_not():
    piece = _rect_piece()
    assert len(piece.marks) == 6, "四个角加两个孔心"
    built = draw.build(redraw.cad_ready(piece.spec, fx.standard()), fx.standard())
    doc = draw.to_doc(built)
    assert verify.agrees(doc, built, piece.marks) == []
    moved = [(x + 0.3, y) for x, y in piece.marks]
    assert len(verify.agrees(doc, built, moved)) == 6


def test_only_untouched_pieces_are_checked_against_the_client_drawing():
    piece = _rect_piece()
    spec = redraw.cad_ready(piece.spec, fx.standard())
    plan = redraw.RedrawPlan(spec=spec, std=fx.standard(), image=b"", name="客户图.dwg", which="in", title="对内绘图",
                             pages=[{"title": "BL-01", "png": b"", "spec": spec, "marks": list(piece.marks)}])
    assert redraw._untouched_marks(plan, "BL-01", spec) == list(piece.marks)          # noqa: SLF001
    edited = spec.model_copy(deep=True)
    edited.outline.sides[0].v = 1490.0
    assert redraw._untouched_marks(plan, "BL-01", edited) is None                    # noqa: SLF001


@pytest.mark.skipif(not (CASES.is_dir() and ZR_STANDARD.is_file()), reason="中融的案例或标准不在这台电脑上")
def test_the_zhongrong_cases_agree_with_the_client_drawings():
    for src in ("索马里/采光顶夹胶玻璃加工图202611(1).dwg", "中山项目/中山采光顶项目.dwg"):
        got = public_cad.read_pieces(CASES / src)
        if not got.pieces and "通道" in (got.said or ""):
            pytest.skip(got.said)
        for piece in got.pieces:
            for sname, std in _standards().items():
                built = draw.build(redraw.cad_ready(piece.spec, std), std)
                doc = draw.to_doc(built)
                assert verify.agrees(doc, built, piece.marks) == [], (piece.name, sname)
                # 字叠字、字压孔一处都不许有（对角线穿过片里的孔距是中融员工图上本来的画法，不在这里管）
                assert layout_check.problems(doc, skip_layers=_frame_layer(built), kinds=("overlap", "hole")) == [], \
                    (piece.name, sname)


#: 引擎测试用的那批图在各份标准下还没排开的字叠字（只许变短：排开了删掉那一行，不然测试照样红）。
#: φ12 / 1300：孔径的引线排在总尺寸之前，挑方向时还看不见总高；1278 / 1271：两排孔距（中山真案例照同样的画法没有这一处）；
#: 785 / 90°：圆弧玻璃剖面上的角度与弧长
_FIXTURE_KNOWN = {("中融", "两片"): ["「φ12」和「1300」叠在一起"],
                  ("中融", "沉头两片"): ["「1278」和「1271」叠在一起"],
                  ("公共", "圆弧直弯"): ["「785」和「90°」叠在一起"]}


@pytest.mark.parametrize("sname", sorted(_standards()))
def test_every_engine_fixture_has_no_overlaps_or_text_on_holes(sname):
    import inspect
    import re

    std = _standards()[sname]
    names = re.findall(r'^    "([^"]+)":', inspect.getsource(fx), re.M)
    assert len(names) >= 20
    for name in names:
        built = draw.build(fx.spec(name), std)
        if not built.ok:
            continue                       # 这份标准里没有那几个五金预设
        doc = draw.to_doc(built)
        got = layout_check.problems(doc, skip_layers=_frame_layer(built), kinds=("overlap", "hole"))
        assert got == _FIXTURE_KNOWN.get((sname, name), []), (sname, name)
