"""「手画图转绘」确认窗的判据（2026-12-02）：摆哪几行、改一格怎么落、待核与出图。零 Qt、零模型。"""

from __future__ import annotations

from bll.dwg import redraw_review as rv
from schemas.sketch import Num, SketchSpec
from tests import draw_fixtures as fx

STD = fx.standard()


def _row(rows, path):
    return next(r for r in rows if r.path == path)


def test_a_blank_rect_lists_its_outline_and_cannot_be_drawn_yet():
    spec = rv.blank()
    rows = rv.rows(spec, STD)
    assert [r.label for r in rows if r.kind == "group"] == ["外形", "图上的字"]
    assert _row(rows, "outline.width").value == "" and _row(rows, "shape").chosen == "rect"
    st = rv.status(spec, STD)
    assert not st.can_draw and st.said == "宽未提供。"            # 缺的一个一个说，不拿 0 顶
    assert rv.set_value(spec, "outline.width", "1200") == "" and rv.set_value(spec, "outline.height", "2000") == ""
    st = rv.status(spec, STD)
    assert st.can_draw and st.said == ""
    assert _row(rv.rows(spec, STD), "outline.width").src == "人填的"


def test_a_value_that_is_not_a_number_is_refused_and_empty_means_not_given():
    spec = fx.spec("光板")
    assert rv.set_value(spec, "outline.width", "一米二") == "「一米二」不是一个数。"
    assert rv.set_value(spec, "outline.width", "-5") == "不能是负数。"
    assert spec.outline.width.v == 1200
    assert rv.set_value(spec, "outline.width", "") == "" and spec.outline.width.v is None
    assert rv.status(spec, STD).said == "宽未提供。"


def test_numbers_read_from_the_sketch_wait_for_review_row_by_row_or_group_by_group():
    spec = fx.spec("四角孔")
    for h in spec.holes:
        h.dia = Num(v=36, src="sketch", review=True)
        h.at[0].dist = Num(v=110, src="sketch", review=True)
    spec.outline.width = Num(v=1200, src="sketch", review=True)
    assert rv.pending(spec) == 9
    st = rv.status(spec, STD)
    assert not st.can_draw and st.said == "还有 9 格待核。"
    row = _row(rv.rows(spec, STD), "holes[0].dia")
    assert row.review and row.src == "图上写的"

    rv.confirm(spec, "holes[0].dia")                     # 勾一行
    assert rv.pending(spec) == 8
    rv.confirm(spec, "holes[1]")                         # 勾一组
    assert rv.pending(spec) == 6
    assert rv.set_value(spec, "holes[2].dia", "38") == ""    # 人改过的那一格不再待核
    assert rv.pending(spec) == 5 and spec.holes[2].dia.src == "typed"
    for group in ("outline", "holes[0]", "holes[2]", "holes[3]"):
        rv.confirm(spec, group)
    assert rv.pending(spec) == 0 and rv.status(spec, STD).can_draw


def test_the_reference_of_a_hole_can_be_switched_to_another_edge_or_another_hole():
    spec = fx.spec("对孔定位")
    rows = rv.rows(spec, STD)
    ref = _row(rows, "holes[1].at[1].dist")
    assert ref.kind == "ref" and ref.label == "离孔 1 往上" and ref.value == "900"
    assert ("T", "离上边") in ref.choices and ("hole:h1|up", "离孔 1 往上") in ref.choices
    # 第一个孔没有前面的孔可对
    assert not any(k.startswith("hole:") for k, _zh in _row(rows, "holes[0].at[0].dist").choices)
    assert rv.set_value(spec, ref.label_path, "T") == ""
    assert spec.holes[1].at[1].to == "T" and spec.holes[1].at[1].dir == ""
    assert _row(rv.rows(spec, STD), "holes[1].at[1].dist").label == "离上边"
    assert rv.set_value(spec, ref.label_path, "hole:h1|down") == ""
    assert (spec.holes[1].at[1].to, spec.holes[1].at[1].dir) == ("hole:h1", "down")


def test_adding_and_removing_features_changes_the_table_and_the_drawing():
    spec = fx.spec("光板")
    g = rv.add(spec, "holes", STD)
    assert g == "holes[0]" and not rv.status(spec, STD).can_draw
    for path, text in (("holes[0].dia", "20"), ("holes[0].at[0].dist", "100"), ("holes[0].at[1].dist", "150")):
        assert rv.set_value(spec, path, text) == ""
    st = rv.status(spec, STD)
    assert st.can_draw and st.built.model.panes[0].holes[0].center == (100.0, 150.0)

    g = rv.add(spec, "cutouts", STD)
    rows = rv.rows(spec, STD)
    assert _row(rows, f"{g}.start.dist").label == "离左端" and _row(rows, f"{g}.on").chosen == "B"
    assert rv.set_value(spec, f"{g}.on", "TR") == ""           # 挪到角上：没有「从哪一头量」那一行了
    assert spec.cutouts[0].start is None
    assert not any(r.path == f"{g}.start.dist" for r in rv.rows(spec, STD))
    assert rv.set_value(spec, f"{g}.on", "R") == "" and spec.cutouts[0].start.to == "B"

    g = rv.add(spec, "hardware", STD)
    rows = rv.rows(spec, STD)
    assert _row(rows, f"{g}.preset").chosen == "样例夹" and _row(rows, f"{g}.on").chosen == "TL"
    assert rv.can_add(spec, "frit") and rv.add(spec, "frit") == "frit" and not rv.can_add(spec, "frit")
    assert rv.remove(spec, "holes[0]") and rv.remove(spec, "frit") and rv.remove(spec, "cutouts[0]")
    assert not spec.holes and spec.frit is None and not rv.remove(spec, "outline")
    assert not rv.can_add(spec, "hardware", {}) and not rv.can_add(spec, "points")


def test_switching_the_shape_keeps_the_numbers_and_asks_for_positions_again():
    spec = fx.spec("角上开口")
    assert rv.set_value(spec, "shape", "quad") == ""
    assert spec.kind == "polygon" and [s.v for s in spec.outline.sides] == [900, 1200, 900, 1200]
    assert all(c.on == "" for c in spec.cutouts) and spec.corners[0].at == ""
    rows = rv.rows(spec, STD)
    assert _row(rows, "outline.diag").value == "" and ("E3", "第 3 条边") in _row(rows, "cutouts[0].on").choices
    assert ("V2", "第 2 个顶点") in _row(rows, "corners[0].at").choices
    assert rv.set_value(spec, "shape", "points") == "" and len(spec.outline.points) == 4
    assert rv.add(spec, "points") == "outline.points[4]" and rv.remove(spec, "outline.points[4]")
    assert not rv.remove(spec, "outline.points[9]")


def test_notes_come_from_the_standard_and_unused_numbers_are_listed():
    spec = fx.spec("光板")
    rows = rv.rows(spec, STD)
    front = _row(rows, "front")
    assert [k for k, _zh in front.choices] == ["", "正面朝外", "正面朝里，/（背面有釉）"]
    assert _row(rows, "mark").label == "「记」写在"
    assert rv.set_value(spec, "front", "正面朝外") == "" and spec.front.v == "正面朝外"
    assert rv.set_value(spec, "mark", "BR") == "" and spec.mark == "BR"
    # 标准里没有「标」那个字的，那一行不摆
    assert not any(r.path == "mark" for r in rv.rows(spec, {"notes": {"mark_text": ""}}))

    data = {**fx.SPECS["光板"], "seen": [{"id": "n1", "text": "1200", "used": True}, {"id": "n2", "text": "45"},
                                       {"id": "t1", "text": "正面", "kind": "text"}]}
    rows = rv.rows(SketchSpec.model_validate(data), STD)
    assert [r.label for r in rows if r.kind == "seen"] == ["45"]


def test_every_fixture_lists_rows_whose_paths_resolve():
    for name in fx.SPECS:
        spec = fx.spec(name)
        for r in rv.rows(spec, STD):
            if r.kind in ("num", "text", "ref", "choice") and r.path not in ("shape", "curved"):
                rv.get(spec, r.path)
            if r.kind == "ref":
                assert rv.get(spec, r.label_path) is not None
        assert rv.status(spec, STD).can_draw, name


def test_arc_glass_asks_for_the_bend_and_any_two_numbers_are_enough():
    spec = rv.blank("arc")
    assert spec.kind == "arc_straight" and rv.shape_of(spec) == "arc"
    labels = [r.label for r in rv.rows(spec, STD) if r.group == "outline"]
    assert labels == ["图型", "高", "半径", "弧长", "角度", "弦长", "拱高", "直段一", "直段二", "厚度"]
    assert rv.status(spec, STD).said == "弯的半径、弧长、角度、弦长、拱高至少要给两样。"
    for path, text in (("bend.radius", "500"), ("bend.angle", "90"), ("outline.height", "1500")):
        assert rv.set_value(spec, path, text) == ""
    st = rv.status(spec, STD)
    assert st.can_draw and round(st.built.model.bend.arc_len, 1) == 785.4
    assert rv.set_value(spec, "bend.chord", "900") == ""            # 多给的对不上：说一句，不挡路
    st = rv.status(spec, STD)
    assert st.can_draw and "弦长" in st.said
    assert rv.set_value(spec, "shape", "rect") == "" and spec.bend is None and spec.kind == "rect"


def test_the_layer_sketch_is_added_two_panes_at_a_time_and_can_be_curved():
    spec = fx.spec("光板")
    assert rv.add(spec, "lites") == "lites[0]" and [x.side for x in spec.lites] == ["inner", "outer"]
    assert rv.add(spec, "lites") == "lites[2]" and len(spec.lites) == 3
    rows = rv.rows(spec, STD)
    assert _row(rows, "curved").chosen == "" and _row(rows, "cavity").chosen == ""
    assert rv.set_value(spec, "curved", "1") == "" and spec.bend is not None
    assert rv.set_value(spec, "cavity", "1") == "" and spec.cavity is True
    assert rv.set_value(spec, "lites[0].text", "6白弯钢") == "" and spec.lites[0].text.v == "6白弯钢"
    assert rv.remove(spec, "lites[2]") and len(spec.lites) == 2
    assert rv.status(spec, STD).can_draw


def test_ticking_the_outline_group_also_clears_the_bend_numbers_of_arc_glass():
    """圆弧玻璃的半径、弧长那几行摆在「外形」这一组里（路径是 `bend.*`）：整组勾的时候要一起清，不然只能一行一行勾。"""
    spec = fx.spec("圆弧直弯")
    spec.outline.height = Num(v=1500, src="sketch", review=True)
    spec.bend.radius = Num(v=500, src="sketch", review=True)
    spec.bend.angle = Num(v=90, src="sketch", review=True)
    assert rv.pending(spec) == 3
    rv.confirm(spec, "outline")
    assert rv.pending(spec) == 0 and rv.status(spec, STD).can_draw


def test_arc_glass_names_its_edges_and_corners_like_a_rectangle():
    """圆弧玻璃的立面是展开的矩形，引擎照矩形的边角认：加开口、加圆角给的也得是那一套名字。"""
    spec = fx.spec("圆弧直弯")
    assert rv.add(spec, "cutouts", STD) == "cutouts[0]" and spec.cutouts[0].on == "B"
    assert rv.add(spec, "corners", STD) == "corners[0]" and spec.corners[0].at in ("BL", "BR", "TL", "TR")
    assert dict(_row(rv.rows(spec, STD), "cutouts[0].on").choices)["B"]


def test_an_arc_edge_has_rows_and_can_be_added_moved_and_removed():
    spec = fx.spec("弧边")
    rows = rv.rows(spec, STD)
    assert _row(rows, "outline.arcs[0]").label == "弧边 1" and _row(rows, "outline.arcs[0]").removable
    assert _row(rows, "outline.arcs[0].edge").chosen == "3" and _row(rows, "outline.arcs[0].radius").value == "4000"
    assert _row(rows, "outline.arcs[0].bulge").value == "往外鼓"

    spec.outline.arcs[0].radius = Num(v=4000, src="sketch", review=True)      # 图上读来的半径：看得见、勾得掉
    assert _row(rv.rows(spec, STD), "outline.arcs[0].radius").review
    rv.confirm(spec, "outline.arcs[0]")
    assert rv.pending(spec) == 0

    assert rv.set_value(spec, "outline.arcs[0].edge", "4") == "" and spec.outline.arcs[0].edge == 4     # 存成数
    assert rv.set_value(spec, "outline.arcs[0].bulge", "in") == "" and spec.outline.arcs[0].bulge == "in"

    assert rv.can_add(spec, "arcs", STD)
    assert rv.add(spec, "arcs", STD) == "outline.arcs[1]" and spec.outline.arcs[1].edge == 1    # 落在还不是弧的第一条边上
    assert rv.status(spec, STD).said                         # 新加的那一条半径还没填：画不了，说哪一格
    assert rv.remove(spec, "outline.arcs[1]") and rv.remove(spec, "outline.arcs[0]") and not spec.outline.arcs
    assert rv.status(spec, STD).can_draw

    assert not rv.can_add(fx.spec("光板"), "arcs", STD)       # 矩形没有「弧边」


def test_a_number_the_two_readings_disagree_on_shows_the_other_reading_until_checked():
    spec = fx.spec("光板")
    spec.outline.width = Num(v=1200, src="sketch", review=True, other="1280")
    row = _row(rv.rows(spec, STD), "outline.width")
    assert rv.state_text(row) == "待核（另一遍读作 1280）"
    rv.confirm(spec, "outline.width")
    assert rv.state_text(_row(rv.rows(spec, STD), "outline.width")) == ""
    spec.outline.height = Num(v=2000, src="sketch", review=True)
    assert rv.state_text(_row(rv.rows(spec, STD), "outline.height")) == "待核"
