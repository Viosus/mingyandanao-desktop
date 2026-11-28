# -*- coding: utf-8 -*-
"""读图回归网第三步（2026-11-28）：按结构、按值认。真图纸在图纸组里（`tests/test_drawing_corpus.py`，没有图纸组的电脑整份跳过），
这里合成同样画法的小图，别的电脑上也钉得住：

- 画出来的图框，图签写「图 号：」、值在右边一格（井字峪）；「图号」右边最近的一格是另一个格子的名字「设 计」（外协奥特）；
  图框块的 tag 带前缀「ZN图框-图号」（外协奥特 ZNA2）；
- 「名字=1件」写在一片的正下方、离得比 dim_reach 远（PRADA）；哪一片都没挂上的照样单列；
- 图上画的横排表格：「编号 | 宽度/M | 高度/M | 数量」（外协海智和，那份是 ACAD_TABLE，这里用散的字摆同样一张）；
- 弯玻璃的立面（画的是弦长）配它的平面（扇环）：宽照外弧长（哈尔滨 BL-07）；立面已经画成展开宽、名字挂在平面上（PRADA 弧型玻璃）；
- 同一个编号两处画出两种尺寸、孔与门夹那一路只拼出其中一种（哈尔滨附框图 BL-01）；
- 没编号、没外形标注的板：里面一句配置 + 一排孔（北创鱼缸）；孔位的连续标注不当外形高。
"""
from __future__ import annotations

import math

import ezdxf

from bll.dwg import features, glass_no, pieces, sheets


def _dim(msp, base, p1, p2, *, angle=0, value=None):
    d = msp.add_linear_dim(base=base, p1=p1, p2=p2, angle=angle)
    d.render()
    m = abs(p2[1] - p1[1]) if angle == 90 else abs(p2[0] - p1[0])
    d.dimension.dxf.actual_measurement = float(value if value is not None else m)


def _rect(msp, x, y, w, h):
    msp.add_lwpolyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], close=True)


def _glass_rows(doc, tmp_path, name="图.dxf"):
    from bll.formats import drawing_sheets as ds

    path = tmp_path / name
    doc.saveas(path)
    return {r["glass_no"]: r for r in ds._glass_rows(ds._read_all([path]))}  # noqa: SLF001


# ---------------------------------------------------------------- 图签

def test_a_title_block_label_with_a_trailing_colon_takes_the_value_to_its_right():
    got = sheets._fields_from_texts([("图 号：", 0, 0, 40), ("BL-Z101", 200, 0, 40)])  # noqa: SLF001
    assert got.get("图号") == "BL-Z101"


def test_another_cells_caption_is_not_the_value():
    texts = [("图号", 0, 0, 40), ("设 计", 200, 0, 40), ("比例", 0, -100, 40)]
    assert "图号" not in sheets._fields_from_texts(texts, sheets._DEFAULTS["title_block_captions"])  # noqa: SLF001


def test_a_frame_block_whose_tags_carry_a_prefix():
    doc = ezdxf.new(setup=True)
    blk = doc.blocks.new("ZNA2")
    blk.add_lwpolyline([(0, 0), (420, 0), (420, 297), (0, 297)], close=True)
    blk.add_attdef("ZN图框-图号", (300, 10))
    blk.add_attdef("ZN图框-比例", (300, 20))
    ref = doc.modelspace().add_blockref("ZNA2", (0, 0))
    ref.add_auto_attribs({"ZN图框-图号": "WS3-101", "ZN图框-比例": "1:2"})
    assert sheets.is_frame(ref, sheets.load_params())
    idx = sheets.read_sheet_index("", doc=doc)
    assert [s.fields.get("图号") for s in idx.sheets] == ["WS3-101"]


# ---------------------------------------------------------------- 「名字=N件」写在片外面

def test_a_name_written_under_a_pane_names_it_and_a_lonely_name_is_still_listed(tmp_path):
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    _rect(msp, 0, 1000, 1006, 4077)
    _dim(msp, (0, 600), (0, 1000), (1006, 1000))                  # 标了尺寸的光矩形：没名字就不交出去
    msp.add_mtext("A2=1件", dxfattribs={"char_height": 150}).set_location((100, 320))   # 底边下面 680
    msp.add_mtext("大门左侧玻=1件", dxfattribs={"char_height": 150}).set_location((9000, 0))   # 哪一片都不挨着
    msp.add_mtext("6mm钢化玻璃：20块", dxfattribs={"char_height": 150}).set_location((9000, 3000))  # 说明里的一句
    rows = _glass_rows(doc, tmp_path)
    assert (rows["A2"]["width"], rows["A2"]["height"], rows["A2"]["qty"]) == (1006, 4077, 1)
    assert rows["大门左侧玻"]["width"] in (None, "") and rows["大门左侧玻"]["qty"] == 1
    assert "6mm钢化玻璃" not in rows


# ---------------------------------------------------------------- 横排表格

def test_a_drawn_table_with_meters_in_its_header(tmp_path):
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    for x, t in ((0, "编号"), (500, "宽度/M"), (1000, "高度/M"), (1500, "数量"), (2000, "备注")):
        msp.add_text(t, dxfattribs={"height": 40}).set_placement((x, 0))
    for x, t in ((0, "MQ3-02"), (500, "2.340"), (1000, "3.338"), (1500, "1.000"), (2000, "黑色铝条")):
        msp.add_text(t, dxfattribs={"height": 40}).set_placement((x, -110))
    for x, t in ((0, "合计"), (1500, "1")):
        msp.add_text(t, dxfattribs={"height": 40}).set_placement((x, -220))
    rows = _glass_rows(doc, tmp_path)
    assert set(rows) == {"MQ3-02"}
    r = rows["MQ3-02"]
    assert (r["width"], r["height"], r["qty"], r["note"]) == (2340, 3338, 1, "黑色铝条")
    assert r["method"] == "图上画的横排表格（表头 + 数据行）"


def test_a_table_without_width_or_height_is_not_a_glass_table():
    """详图框角那张「序号 | 编号 | 数量 | 备注」、材料表：没有宽高，不算。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    for x, t in ((0, "序号"), (300, "编号"), (900, "数量")):
        msp.add_text(t, dxfattribs={"height": 40}).set_placement((x, 0))
    for x, t in ((0, "1"), (300, "XC23"), (900, "4")):
        msp.add_text(t, dxfattribs={"height": 40}).set_placement((x, -100))
    assert pieces.read_pieces(doc).pieces == []


# ---------------------------------------------------------------- 弯玻璃

def _ring_plan(msp, cx, cy, r_out, thick, a0, a1):
    """平面：同心两条弧 + 两头两条线围成的扇环。"""
    r_in = r_out - thick
    msp.add_arc((cx, cy), r_out, a0, a1)
    msp.add_arc((cx, cy), r_in, a0, a1)
    for a in (a0, a1):
        t = math.radians(a)
        msp.add_line((cx + r_in * math.cos(t), cy + r_in * math.sin(t)), (cx + r_out * math.cos(t), cy + r_out * math.sin(t)))


def test_a_curved_elevation_takes_the_arc_length_of_its_plan(tmp_path):
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    r, span = 800.0, 89.34
    chord = 2 * r * math.sin(math.radians(span) / 2)
    _rect(msp, 0, 0, chord, 5902)
    msp.add_text("BL-07", dxfattribs={"height": 100}).set_placement((chord / 2, 3000))
    _ring_plan(msp, chord / 2, 6500, r, 60, 90 - span / 2, 90 + span / 2)
    rows = _glass_rows(doc, tmp_path)
    arc = r * math.radians(span)
    assert abs(rows["BL-07"]["width"] - round(arc, 2)) < 0.02 and rows["BL-07"]["height"] == 5902
    assert "弧长" in rows["BL-07"]["flags"]


def test_an_elevation_already_drawn_unrolled_takes_the_name_from_its_plan(tmp_path):
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    r = 1154.0
    arc = r * math.pi / 2
    _rect(msp, 0, 2000, arc, 4077)
    _dim(msp, (0, 1700), (0, 2000), (arc, 2000))
    # 平面：四分之一圆（不是干净的扇环：弧 + 两条半径）
    msp.add_line((0, 0), (r, 0))
    msp.add_arc((0, 0), r, 0, 90)
    msp.add_line((0, r), (0, 0))
    msp.add_mtext("弧型玻璃=1件", dxfattribs={"char_height": 100}).set_location((300, 400))
    rows = _glass_rows(doc, tmp_path)
    assert abs(rows["弧型玻璃"]["width"] - round(arc, 2)) < 0.02 and rows["弧型玻璃"]["height"] == 4077


# ---------------------------------------------------------------- 几种尺寸、没编号的板

def test_two_sizes_are_settled_by_the_reader_that_saw_only_one(tmp_path):
    """一处只画清了里线（四边各缩 27），另一处外圈完整：玻璃清单那一路两种尺寸、孔与门夹那一路两处都拼出外圈。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    w, h = 2246.1, 5902.0
    # 第一处：外圈四条 LINE（两路都拼得出）
    pts = [(0, 0), (w, 0), (w, h), (0, h)]
    for a, b in zip(pts, pts[1:] + pts[:1]):
        msp.add_line(a, b)
    msp.add_text("BL-01", dxfattribs={"height": 100}).set_placement((1100, 3000))
    # 第二处：外圈左下角是一小段圆弧（玻璃清单那一路只拼 LINE、拼不上；孔与门夹那一路拼得上），里面一道四边各缩 27 的多段线
    x0 = 5000.0
    msp.add_line((x0 + 50, 0), (x0 + w, 0))
    msp.add_line((x0 + w, 0), (x0 + w, h))
    msp.add_line((x0 + w, h), (x0, h))
    msp.add_line((x0, h), (x0, 50))
    msp.add_arc((x0 + 50, 50), 50, 180, 270)
    _rect(msp, x0 + 27, 27, w - 54, h - 54)
    msp.add_text("BL-01", dxfattribs={"height": 100}).set_placement((x0 + 1100, 3000))
    px = pieces.read_pieces(doc)
    assert px.pieces[0].width is None and len(px.pieces[0].size_options) == 2      # 玻璃清单那一路自己说不清
    rows = _glass_rows(doc, tmp_path)
    r = rows["BL-01"]
    assert (r["width"], r["height"]) == (2246.1, 5902) and "沿线拼出" in r["flags"]


def test_an_unnumbered_board_with_a_config_and_holes(tmp_path):
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    _rect(msp, 0, 0, 4409, 1316)
    msp.add_text("19mm白玻", dxfattribs={"height": 100}).set_placement((1000, 600))
    ys = (85, 145, 200, 400, 510, 658, 806, 916, 1116, 1231)
    for y in ys:
        msp.add_circle((4324, y), 40)
    for y in ys:                                                  # 孔位的连续标注：从底边量到每个孔
        _dim(msp, (4600, 0), (4409, 0), (4324, y), angle=90, value=y)
    fx = features.read_features(doc)
    boards = [f for f in fx.figures if not f.glass_no]
    assert len(boards) == 1
    b = boards[0]
    assert (b.width, b.height, b.holes) == (4409.0, 1316.0, 10)


def test_a_config_sentence_alone_does_not_make_a_board():
    """光一句配置不算（画出来的图框里也写着「玻璃配置为…」）。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    _rect(msp, 0, 0, 4200, 2970)
    msp.add_text("玻璃配置为6+12A+6钢化中空", dxfattribs={"height": 100}).set_placement((300, 300))
    assert [f for f in features.read_features(doc).figures if not f.glass_no] == []


def test_glass_no_rules_are_shared_by_the_feature_reader():
    m = features.label_matcher()
    r = glass_no.Rules()
    for s in ("py-1", "BL-101", "CC-J01", "JG-BL-001", "R800"):
        assert m.match(s) == r.in_outline(s), s
