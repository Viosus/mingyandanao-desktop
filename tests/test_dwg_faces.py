# -*- coding: utf-8 -*-
"""DWG / DXF 上的异形玻璃（2026-10-28 用户「排查dwg格式里面的异形玻璃读取」，比对组组4《北立面异形玻璃尺寸》）。

那张真图在客户的数据盘上、不进仓库，这里合成同样画法的 DXF，逐条钉住当天在真图上查出、改掉的几处：
- 整面幕墙的外框是一个闭合环，原先先到先得、B-XY-01～11 的编号全归了外框（B-XY-01 量成 9372×12620）——
  现在编号归**最里面那一圈**，套着带编号的玻璃的大圈不算一片；
- 同一片画成里外两道线（外圈是玻璃、里圈往里缩 22～24 mm）：员工订货明细写外圈（B-XY-03 写 1955，里圈 1907）；
  `features` 与 `pieces` 两条都取外圈；
- 分格画的（共用边、斜线一头搭在另一条线中间）拼不成闭合环，D-XY-01～12 一片都没读出尺寸——现在从编号出发沿着线走出那一圈
  （`dwg_faces`）；虚线（轴线）不算边；
- 半径极大的圆弧原先按弦高展开成几千个点（37MB 的友玻西客站读一张图 8 分多钟）——现在按角度、一条最多 48 段。
"""
from __future__ import annotations

import ezdxf

from bll.dwg import dwg_faces, features, pieces


def _rect(msp, x, y, w, h, **attrs):
    msp.add_line((x, y), (x + w, y), dxfattribs=attrs)
    msp.add_line((x + w, y), (x + w, y + h), dxfattribs=attrs)
    msp.add_line((x + w, y + h), (x, y + h), dxfattribs=attrs)
    msp.add_line((x, y + h), (x, y), dxfattribs=attrs)


def _label(msp, s, x, y, h=100):
    msp.add_text(s, dxfattribs={"height": h}).set_placement((x, y))


def _by_no(fx):
    return {f.glass_no: f for f in fx.figures if f.glass_no}


# ---------------------------------------------------------------- 闭合环：最里面那一圈、双线取外圈、外框不算

def _facade_doc():
    """一面幕墙：外框 6000×5000 里排着两片玻璃，每片画里外两道线（里圈四边各缩 24），编号写在里圈里。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    _rect(msp, 0, 0, 6000, 5000)                       # 整面的外框
    for x, no in ((200, "B-XY-01"), (3100, "B-XY-02")):
        _rect(msp, x, 200, 2700, 2400)                 # 外圈 = 玻璃
        _rect(msp, x + 24, 222, 2652, 2356)            # 里圈（胶缝线）
        _label(msp, no, x + 1000, 1300)
    return doc


def test_labels_go_to_the_innermost_outline_and_the_double_line_keeps_the_outer_one():
    fx = features.read_features(_facade_doc())
    got = _by_no(fx)
    assert set(got) == {"B-XY-01", "B-XY-02"}
    for f in got.values():
        assert (f.width, f.height) == (2700.0, 2400.0)          # 外圈，不是里圈 2652×2356
    assert not any(f.width == 6000.0 for f in fx.figures)       # 外框不算一片
    assert fx.skipped_open == 0


def test_an_open_inner_line_of_a_double_outline_is_not_counted_as_unclosed():
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    _rect(msp, 0, 0, 2000, 1500)
    # 里圈断开一处（真图 B-XY-01 的里圈就是 5 段、拼不上）
    msp.add_line((20, 20), (1980, 20))
    msp.add_line((1980, 20), (1980, 1480))
    msp.add_line((1980, 1480), (20, 1480))
    msp.add_line((20, 1480), (20, 800))
    _label(msp, "BL-001", 900, 700)
    fx = features.read_features(doc)
    assert [(f.glass_no, f.width, f.height) for f in fx.figures] == [("BL-001", 2000.0, 1500.0)]
    assert fx.skipped_open == 0


def test_a_glass_with_an_unlabelled_cutout_keeps_its_label_and_does_not_list_the_cutout():
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    _rect(msp, 0, 0, 2000, 2000)
    _rect(msp, 800, 800, 300, 300)                     # 挖缺（没编号）
    _label(msp, "BL-002", 200, 200)
    fx = features.read_features(doc)
    assert [f.glass_no for f in fx.figures] == ["BL-002"]
    assert any("闭合的圈" in s for s in fx.figures[0].flags)


def test_pieces_takes_the_outer_line_too():
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (1955, 0), (1955, 2489), (0, 2489)], close=True)
    msp.add_lwpolyline([(24, 22), (1931, 22), (1931, 2467), (24, 2467)], close=True)
    _label(msp, "B-XY-03", 800, 1200)
    idx = pieces.read_pieces(doc)
    got = {p.glass_no: p for p in idx.pieces}
    assert (got["B-XY-03"].width, got["B-XY-03"].height) == (1955.0, 2489.0)


# ---------------------------------------------------------------- 分格画的：沿着线走出那一圈

def _grid_doc():
    """分格：顶上一条横线、左边一条竖线贯穿，一条斜线一头搭在竖线中间（丁字口、竖线在那儿没有顶点），
    斜线右边一条竖的虚线（轴线）；编号 D-XY-01 在斜线左上的三角里，D-XY-02 在斜线右边那一块里。"""
    doc = ezdxf.new(setup=True)
    doc.linetypes.add("DASHED2", pattern=[10.0, 6.0, -4.0])
    msp = doc.modelspace()
    msp.add_line((0, 3000), (8000, 3000))              # 顶
    msp.add_line((0, 0), (8000, 0))                    # 底
    msp.add_line((0, 3000), (0, 0))                    # 左
    msp.add_line((8000, 3000), (8000, 0))              # 右
    msp.add_line((3000, 3000), (0, 1000))              # 斜线：下端搭在左边那条竖线的中间
    msp.add_line((5000, 3000), (5000, 0), dxfattribs={"linetype": "DASHED2"})   # 轴线（虚线）
    _label(msp, "D-XY-01", 500, 2500)
    _label(msp, "D-XY-02", 4000, 1500)
    return doc


def test_a_pane_drawn_on_a_shared_grid_is_traced_from_its_label():
    fx = features.read_features(_grid_doc())
    got = _by_no(fx)
    assert (got["D-XY-01"].width, got["D-XY-01"].height) == (3000.0, 2000.0)
    assert got["D-XY-01"].shape == "异形"
    # 虚线不算边：D-XY-02 是从斜线到右边的一整块（8000 宽，不是被轴线切开的 3000）
    assert (got["D-XY-02"].width, got["D-XY-02"].height) == (8000.0, 3000.0)
    assert got["D-XY-02"].shape == "异形"


def test_a_plain_rectangle_on_a_grid_is_a_rectangle():
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    msp.add_line((0, 2000), (6000, 2000))
    msp.add_line((0, 0), (6000, 0))
    for x in (0, 2000, 4000, 6000):
        msp.add_line((x, 2000), (x, 0))
    _label(msp, "C-01", 500, 1000)
    _label(msp, "C-02", 2500, 1000)
    got = _by_no(features.read_features(doc))
    assert {k: (f.width, f.height, f.shape) for k, f in got.items()} == {
        "C-01": (2000.0, 2000.0, "矩形"), "C-02": (2000.0, 2000.0, "矩形")}


def test_a_cell_of_a_drawn_table_is_not_a_pane():
    """CAD 里画的料单表：编号写在格子里、格子只比字高高一点——不当一片玻璃。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    for y in (0, 250, 500):
        msp.add_line((0, y), (3000, y))
    for x in (0, 1000, 2000, 3000):
        msp.add_line((x, 0), (x, 500))
    _label(msp, "BL-101", 100, 300)
    msp.add_text("1200", dxfattribs={"height": 100}).set_placement((1100, 300))
    msp.add_text("800", dxfattribs={"height": 100}).set_placement((2100, 300))
    assert not features.read_features(doc).figures


def test_a_label_in_the_middle_of_a_drawing_frame_is_not_a_pane():
    """图框里画着一整张小图（满是线）：编号落在图框里，不当一片 5000×4000 的玻璃。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    msp.add_line((0, 0), (5000, 0))
    msp.add_line((5000, 0), (5000, 4000))
    msp.add_line((5000, 4000), (0, 4000))
    msp.add_line((0, 4000), (0, 2000))
    msp.add_line((0, 2000), (0, 0))
    for k in range(12):                                  # 小图上的线（一头落在框里）
        msp.add_line((300 + k * 300, 500), (300 + k * 300, 3500))
    _label(msp, "JG-BL-001", 150, 200)
    assert not [f for f in features.read_features(doc).figures if f.glass_no == "JG-BL-001"]


def test_huge_arcs_are_split_by_angle_not_by_sagitta():
    doc = ezdxf.new(setup=True)
    arc = doc.modelspace().add_arc((0, 0), 2_000_000.0, 0, 3)
    pts = dwg_faces.arc_points(arc)
    assert 2 <= len(pts) <= dwg_faces.ARC_MAX_PIECES + 1
    full = doc.modelspace().add_arc((0, 0), 500.0, 0, 360)
    assert len(dwg_faces.arc_points(full)) == dwg_faces.ARC_MAX_PIECES + 1


def test_the_new_params_are_in_the_template_with_the_code_defaults():
    from pathlib import Path

    import yaml

    p = features.load_params()
    assert p["double_outline_mm"] == 60.0 and p["face_small_curve_frac"] == 0.08
    tpl = yaml.safe_load((Path(__file__).resolve().parents[1] / "config" / "dwg.example.yaml").read_text(encoding="utf-8"))
    assert float(tpl["features"]["double_outline_mm"]) == features._DEFAULTS["double_outline_mm"]  # noqa: SLF001
    assert float(tpl["features"]["face_small_curve_frac"]) == features._DEFAULTS["face_small_curve_frac"]  # noqa: SLF001


def test_traced_panes_say_their_holes_were_not_counted():
    """沿线走出来的那几片没数孔与门夹：清单那几列摆「-」，不是「0」（报价那边孔数、门夹数空着）。"""
    fx = features.read_features(_grid_doc())
    traced = [f for f in fx.figures if f.glass_no.startswith("D-XY")]
    assert traced and not any(f.counted for f in traced)
    lines = fx.digest_lines()
    head = [c.strip() for c in next(line for line in lines if line.startswith("玻璃编号")).split("|")]
    row = next(line for line in lines if line.startswith("D-XY-01"))
    cells = [c.strip() for c in row.split("|")]
    # 按列名取（2026-11-16：认出了具体形状的图多出两列，孔与门夹那两格往后挪了）
    assert cells[head.index("孔（个/片）")] == "-" and cells[head.index("门夹（个/片）")] == "-"
    # 这一片是三条线围出来的三角形：除了「异形」，还说得出是什么形、每条边多长
    assert cells[head.index("形状")] == "异形"
    assert cells[head.index(features.SHAPE_COLUMN)].startswith("直角三角形：直角边 ")
