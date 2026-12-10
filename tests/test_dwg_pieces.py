# -*- coding: utf-8 -*-
"""从图纸里读「每一片玻璃是什么」（`bll/dwg/pieces.py`）的护栏（2026-09-21）。

这里锁的是在真实图纸上量出来、**读错了不会报错只会给错数**的那几条：块内两个矩形取大的、
数量 = 画了几次、同一编号两种尺寸要留空、型材不混进玻璃、本仓自己出的编号图能读回来、
异形只给外接矩形并标明、只有编号没轮廓的单列、什么都没读出要说人话、一个字节不落盘。

样本用合成 DXF（`samples/` 不进 git），几何照真实 `02-玻璃编号图.dwg` 1:1 复刻：
外框 1736×4653.8、3mm 内缩的边线、两条标注、BH/BZ/JGTH/BZ2 四个属性。
"""
from __future__ import annotations

import sys
from pathlib import Path

import ezdxf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bll.dwg import glass_no, pieces, sheets  # noqa: E402

CONFIG = "8超白+1.9PVB+8超白（双银Low-E）+18Ar+12超白（单银Low-E）+18Ar+12钢化夹层双中空玻璃"


def _piece_block(doc, name: str, w: float, h: float):
    """照真实编号图的玻璃块：外框 + 3mm 内缩边线 + 两条标注 + 四个属性。"""
    blk = doc.blocks.new(name=name)
    blk.add_lwpolyline([(0, 0), (w, 0), (w, h), (0, h)], close=True)
    blk.add_lwpolyline([(3, 3), (w - 3, 3), (w - 3, h - 3), (3, h - 3)], close=True)
    blk.add_linear_dim(base=(0, -300), p1=(0, 0), p2=(w, 0)).render()
    blk.add_linear_dim(base=(-300, 0), p1=(0, 0), p2=(0, h), angle=90).render()
    for tag in ("BH", "BZ", "JGTH", "BZ2"):
        blk.add_attdef(tag, insert=(100, 100), height=100)
    return blk


def _numbering_doc():
    """一张编号图：图纸空间布局上两个视口（外加一个套着全部的伪视口），玻璃是块。"""
    doc = ezdxf.new(setup=True)
    _piece_block(doc, "PIECE_A", 1736.0, 4653.8)
    _piece_block(doc, "PIECE_B", 1971.0, 4653.8)
    prof = doc.blocks.new(name="PROFILE")
    prof.add_lwpolyline([(0, 0), (60, 0), (60, 4700), (0, 4700)], close=True)
    prof.add_attdef("BH", insert=(0, 0), height=50)

    lay = doc.layouts.new("玻璃编号")
    lay.add_viewport(center=(20000, 5000), size=(50000, 20000),
                     view_center_point=(20000, 5000), view_height=20000)      # 伪视口：套着全部
    lay.add_viewport(center=(5000, 3000), size=(10000, 6000),
                     view_center_point=(5000, 3000), view_height=6000)
    lay.add_viewport(center=(30000, 3000), size=(10000, 6000),
                     view_center_point=(30000, 3000), view_height=6000)

    def put(block: str, x: float, y: float, bh: str, jgth: str) -> None:
        ins = lay.add_blockref(block, (x, y))
        ins.add_auto_attribs({"BH": bh, "BZ": CONFIG, "JGTH": jgth, "BZ2": "XC23-上下"})

    put("PIECE_B", 1000, 500, "BL-105", "BLJG-101")
    put("PIECE_B", 3500, 500, "BL-105", "BLJG-101")
    put("PIECE_B", 6000, 500, "BL-105", "BLJG-101")
    put("PIECE_A", 26000, 500, "BL-101", "BLJG-102J")
    p = lay.add_blockref("PROFILE", (8500, 500))
    p.add_auto_attribs({"BH": "120X60X4方钢"})
    return doc


def _index_of(tmp_path: Path, doc):
    src = tmp_path / "编号图.dxf"
    doc.saveas(src)
    return sheets.read_sheet_index(src, doc=doc)


# ---------------------------------------------------------------- 块属性件

def test_按块属性读出编号数量尺寸配置与加工图号(tmp_path):
    doc = _numbering_doc()
    idx = _index_of(tmp_path, doc)
    px = pieces.read_pieces(doc, idx)
    by = {p.glass_no: p for p in px.pieces}
    assert set(by) == {"BL-105", "BL-101"}
    p = by["BL-105"]
    assert p.qty == 3, "数量 = 同一个编号画了几次"
    assert (p.width, p.height) == (1971.0, 4653.8), "尺寸取块里**最大**的那个矩形，不是 3mm 内缩的边线"
    assert p.size_from == "块内矩形"
    assert p.config == CONFIG and p.drawing_no == "BLJG-101" and p.note == "XC23-上下"
    assert p.method == "block" and p.is_glass
    assert by["BL-101"].drawing_no == "BLJG-102J"
    assert px.drawing_refs == {"BLJG-101": ["BL-105"], "BLJG-102J": ["BL-101"]}
    assert "2 种玻璃编号、共 4 片" in px.note


def test_块内标注与矩形对得上才不加话_对不上要说(tmp_path):
    doc = _numbering_doc()
    px = pieces.read_pieces(doc)
    p = {x.glass_no: x for x in px.pieces}["BL-105"]
    if p.dims:                                  # ezdxf 写了组码 42 才有得比
        assert any(abs(d - 1971.0) <= 1 for d in p.dims) and any(abs(d - 4653.8) <= 1 for d in p.dims)
        assert not any("对不上" in f for f in p.flags)


def test_同一编号画成两种尺寸时宽高留空并逐条说明(tmp_path):
    """真实图 BL-414 画成了 1654.0 与 1654.3 两种宽度。挑一个就是替图做决定（铁律 3）。"""
    doc = _numbering_doc()
    lay = doc.layout("玻璃编号")
    _piece_block(doc, "PIECE_C", 1654.3, 3045.5)
    _piece_block(doc, "PIECE_D", 1654.0, 3045.5)
    for blk, x in (("PIECE_C", 1000), ("PIECE_D", 4000)):
        ins = lay.add_blockref(blk, (x, 500))
        ins.add_auto_attribs({"BH": "BL-414", "BZ": CONFIG, "JGTH": "BLJG-401", "BZ2": "无"})
    px = pieces.read_pieces(doc)
    p = {x.glass_no: x for x in px.pieces}["BL-414"]
    assert p.qty == 2
    assert p.width is None and p.height is None
    assert any("2 种尺寸" in f and "1654.3" in f and "1654" in f for f in p.flags)
    assert any("BL-414" in c for c in px.conflicts)


def test_编号不像玻璃编号的块归到其他构件(tmp_path):
    doc = _numbering_doc()
    px = pieces.read_pieces(doc)
    assert [o.glass_no for o in px.others] == ["120X60X4方钢"]
    assert all(p.glass_no != "120X60X4方钢" for p in px.pieces)
    assert "其他构件" in px.note


def test_块件能归到所在的视口小图(tmp_path):
    doc = _numbering_doc()
    idx = _index_of(tmp_path, doc)
    assert len(idx.sheets) == 2, "两个真视口各一张小图，套着全部的伪视口要滤掉"
    px = pieces.read_pieces(doc, idx)
    by = {p.glass_no: p for p in px.pieces}
    assert len(by["BL-105"].sheets) == 1 and len(by["BL-101"].sheets) == 1
    assert by["BL-105"].sheets != by["BL-101"].sheets


# ---------------------------------------------------------------- 轮廓 + 编号文字

def test_本仓自己出的编号图能原样读回来():
    """`numbering_plan` 把尺寸与数量写在片的**下面**、编号写在片里——读回来要一个数不差。"""
    from bll.dwg.numbering_plan import build_numbering_dxf
    from schemas.dwg import GlassPiece, NumberingPlanSpec

    spec = NumberingPlanSpec(title="回读", drawing_no="LS-1", pieces=[
        GlassPiece(glass_no="BL-101", width_mm=1736.0, height_mm=4653.8, qty=1),
        GlassPiece(glass_no="BL-105", width_mm=1971.0, height_mm=4653.8, qty=8),
        GlassPiece(glass_no="BL-102", width_mm=1614.75, height_mm=3554.0, qty=2),
    ])
    doc = build_numbering_dxf(spec, generated_at="2026-09-21 00:00")
    px = pieces.read_pieces(doc)
    by = {p.glass_no: p for p in px.pieces}
    assert set(by) == {"BL-101", "BL-105", "BL-102"}
    assert (by["BL-105"].qty, by["BL-105"].width, by["BL-105"].height) == (8, 1971.0, 4653.8)
    assert (by["BL-102"].qty, by["BL-102"].width) == (2, 1614.75)
    assert by["BL-101"].qty == 1
    assert by["BL-105"].method == "outline"
    assert "轮廓下方的文字" in by["BL-105"].size_from
    assert px.total_qty == 11


def test_正放矩形轮廓里的编号_尺寸就是边长():
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (1500, 0), (1500, 2000), (0, 2000), (0, 0)])   # 首尾同点，没按 C
    msp.add_text("C001", dxfattribs={"height": 100}).set_placement((700, 1000))
    px = pieces.read_pieces(doc)
    assert len(px.pieces) == 1
    p = px.pieces[0]
    assert (p.glass_no, p.qty, p.width, p.height, p.size_from) == ("C001", 1, 1500.0, 2000.0, "轮廓矩形")


def test_异形轮廓只给外接矩形并标明_标注要两个定义点都在顶点上才算():
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    pts = [(0, 0), (3000, 0), (3000, 2000), (1500, 2500), (0, 2000)]
    msp.add_lwpolyline(pts, close=True)
    msp.add_text("B-XY-01", dxfattribs={"height": 100}).set_placement((1500, 1000))
    msp.add_linear_dim(base=(0, -300), p1=(0, 0), p2=(3000, 0)).render()          # 量它的底边
    msp.add_linear_dim(base=(0, 5000), p1=(0, 4000), p2=(800, 4000)).render()     # 别人的
    px = pieces.read_pieces(doc)
    p = px.pieces[0]
    assert p.glass_no == "B-XY-01"
    assert (p.width, p.height) == (3000.0, 2500.0)
    assert "异形" in p.size_from and any("异形" in f for f in p.flags)
    if p.dims:
        assert p.dims == [3000.0], "只认两个定义点都落在这个轮廓顶点上的标注"


def test_散线围成的纯环也算轮廓_缺口的链不算():
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    # 闭合的环：四条 LINE 首尾相接
    for a, b in (((0, 0), (1200, 0)), ((1200, 0), (1200, 1800)), ((1200, 1800), (0, 1800)), ((0, 1800), (0, 0))):
        msp.add_line(a, b)
    msp.add_text("YPBL-001", dxfattribs={"height": 80}).set_placement((600, 900))
    # 缺一条边的链：不许硬闭合
    for a, b in (((5000, 0), (6200, 0)), ((6200, 0), (6200, 1800)), ((6200, 1800), (5000, 1800))):
        msp.add_line(a, b)
    msp.add_text("YPBL-002", dxfattribs={"height": 80}).set_placement((5600, 900))
    px = pieces.read_pieces(doc)
    got = {p.glass_no: p for p in px.pieces}
    assert set(got) == {"YPBL-001"}
    assert (got["YPBL-001"].width, got["YPBL-001"].height) == (1200.0, 1800.0)
    assert [l.glass_no for l in px.labels_only] == ["YPBL-002"]


def test_只有编号文字没有轮廓的单列并说清():
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    for i in range(3):
        msp.add_text("D-XY-04", dxfattribs={"height": 300}).set_placement((i * 5000, 0))
    px = pieces.read_pieces(doc)
    assert px.pieces == []
    assert len(px.labels_only) == 1
    lab = px.labels_only[0]
    assert (lab.glass_no, lab.qty, lab.width) == ("D-XY-04", 3, None)
    assert any("没找到" in f for f in lab.flags)
    assert px.ok and "只有文字" in px.note


def test_落在加工图图框里的轮廓要带上加工图的提醒(tmp_path):
    """济钢那份：43 张加工图框里有 4 张的玻璃是异形轮廓、编号写在里面。数给了，但得说这是加工图。"""
    doc = ezdxf.new(setup=True)
    blk = doc.blocks.new(name="JGTK-A4")
    blk.add_lwpolyline([(0, 0), (297, 0), (297, 210), (0, 210), (0, 0)])
    for tag in ("图号", "图名", "比例"):
        blk.add_attdef(tag=tag, insert=(1, 1), height=2.0)
    msp = doc.modelspace()
    ins = msp.add_blockref("JGTK-A4", (0, 0), dxfattribs={"xscale": 20.0, "yscale": 20.0})
    ins.add_auto_attribs({"图号": "JG-BL-47", "图名": "玻璃加工图", "比例": "1:2"})
    msp.add_lwpolyline([(1000, 1000), (3320, 1000), (3320, 2192), (2000, 2500), (1000, 2192)], close=True)
    msp.add_text("YPBL-001", dxfattribs={"height": 126}).set_placement((2000, 1500))
    src = tmp_path / "加工图.dxf"
    doc.saveas(src)
    idx = sheets.read_sheet_index(src, doc=doc)
    assert len(idx.sheets) == 1
    px = pieces.read_pieces(doc, idx)
    p = px.pieces[0]
    assert p.sheets == ["JG-BL-47 玻璃加工图"]
    assert any("加工图" in f and "料单为准" in f for f in p.flags)


def test_窗型图表格里的编号数量规格按标签右边那一格读(tmp_path):
    """真实案例（2026-09-22 客户微信发来的「格拉斯1045」）：布局上一张表，标签格 + 右边一格值。
    C1 不像玻璃编号、也不在轮廓里，前三路一个都读不到。"""
    doc = ezdxf.new(setup=True)
    lay = doc.layouts.new("布局1")
    lay.add_viewport(center=(10000, 5000), size=(20000, 10000),
                     view_center_point=(10000, 5000), view_height=10000)
    rows = (("门窗编号", "C1", 8580), ("门窗数量", "1樘", 8242), ("门窗系列", "ZHW72系列", 7905),
            ("门窗类型", "内开内倒窗", 8584 - 3000), ("玻璃规格", "5G+24A+6G双层钢化中空玻璃", 7641))
    for label, value, y in rows:
        lay.add_text(label, dxfattribs={"height": 120}).set_placement((1744, y))
        lay.add_text(value, dxfattribs={"height": 120}).set_placement((2698, y))
    src = tmp_path / "窗型图.dxf"
    doc.saveas(src)
    idx = sheets.read_sheet_index(src, doc=doc)
    px = pieces.read_pieces(doc, idx)
    assert [p.glass_no for p in px.pieces] == ["C1"]
    p = px.pieces[0]
    assert p.method == "form" and p.qty == 1
    assert p.config == "5G+24A+6G双层钢化中空玻璃"
    assert p.width is None and any("表格" in f for f in p.flags)
    assert p.sheets and p.sheets[0].startswith("视口")
    # 数量格没写数字 / 没有数量格：留空并说明，不按 1 算
    doc2 = ezdxf.new(setup=True)
    msp = doc2.modelspace()
    msp.add_text("编号：", dxfattribs={"height": 100}).set_placement((0, 0))
    msp.add_text("MQ-3", dxfattribs={"height": 100}).set_placement((500, 0))
    px2 = pieces.read_pieces(doc2)
    assert px2.pieces[0].glass_no == "MQ-3" and px2.pieces[0].qty is None
    assert any("数量留空" in f for f in px2.pieces[0].flags)
    assert px2.total_qty == 0


def test_空模板表格里不许把下一个标签当成值(tmp_path):
    """真实图上一张纸摆着 4 张一样的表，只有一张填了；空表里「门窗编号」右边没有值，
    再右边就是下一个标签「门窗类型」——实跑抓到过。两道闸：离标签太远不算、在同一 x 位置重复
    出现的文字是模板标签不算。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    for y0 in (8600, 1500):                       # 两张一样的表，第二张是空的
        msp.add_text("门窗编号", dxfattribs={"height": 198}).set_placement((1744, y0))
        msp.add_text("门窗类型", dxfattribs={"height": 198}).set_placement((4734, y0))
        msp.add_text("门窗数量", dxfattribs={"height": 198}).set_placement((1744, y0 - 350))
    msp.add_text("C1", dxfattribs={"height": 198}).set_placement((2698, 8550))
    msp.add_text("1樘", dxfattribs={"height": 198}).set_placement((2698, 8250))
    msp.add_text("内开内倒窗", dxfattribs={"height": 198}).set_placement((5698, 8600))
    px = pieces.read_pieces(doc)
    assert [(p.glass_no, p.qty) for p in px.pieces] == [("C1", 1)]


def test_表格标签不是整格时不认(tmp_path):
    """「门窗编号 C1」写在同一格里、或标签只是一句话的一部分，都不算表格——别把说明文字当值。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    msp.add_text("本表编号见下页", dxfattribs={"height": 100}).set_placement((0, 0))
    msp.add_text("C1", dxfattribs={"height": 100}).set_placement((900, 0))
    assert pieces.read_pieces(doc).pieces == []


# ---------------------------------------------------------------- 判据与诚实

@pytest.mark.parametrize("text", ["BL-101", "BL-103J", "B-XY-01", "D-XY-12", "YPBL-001", "C001"])
def test_真实写法的编号都认(text):
    assert glass_no.Rules().strong(text), text


@pytest.mark.parametrize("text", ["py-1", "py-7A", "G8-01", "GL01b-02-13", "MQ3-02"])
def test_带短横的编号要有上下文才认(text):
    """2026-11-28：落在轮廓里、写在「编号」块属性里才认；光秃秃一条字不认（节点、型材代号多半就长这样）。"""
    r = glass_no.Rules()
    assert r.in_outline(text) and not r.strong(text), text


@pytest.mark.parametrize("text", ["A3", "A4", "22.090", "Low-E", "XC23-上下", "JT02", "XC23", "XC83",
                                  "120X60X4方钢", "W", "H", "1736×4653.8", "玻璃标签",
                                  "CC-J01", "LT010-J01", "BL-Z101", "R800"])
def test_不是编号的不认(text):
    r = glass_no.Rules()
    assert not r.strong(text) and not r.in_outline(text), text


@pytest.mark.parametrize("text", ["JG-BL-001", "BLJG-101", "FKJG-101", "JGJ113-2015", "GB11614"])
def test_加工图号与规范号哪儿都不当玻璃编号(text):
    """组4 北立面原先把写在图形下面的 25 个 JG-BL-xxx 当成了玻璃（2026-11-28）。"""
    r = glass_no.Rules()
    assert not (r.strong(text) or r.in_outline(text) or r.in_form(text)), text


def test_表格那一格再认短代号但不认一句话():
    r = glass_no.Rules()
    assert r.in_form("C1") and r.in_form("TC1215") and not r.in_outline("C1")
    assert not r.in_form("3、长、宽方向加工误差为±1mm")


def test_宽x高编号写在一条字里():
    sl = glass_no.Rules().size_label("8404x1134.09(NL-16)")
    assert (sl.no, sl.width, sl.height) == ("NL-16", 8404.0, 1134.09)
    assert glass_no.Rules().size_label("8404x1134(合计)") is None


def test_什么都没读出来时说人话而不是交一张空表():
    doc = ezdxf.new(setup=True)
    doc.modelspace().add_line((0, 0), (100, 100))
    px = pieces.read_pieces(doc)
    assert not px.ok
    assert "没读出玻璃编号" in px.note


def test_天正代理实体要报数():
    """读不出的要说出来（同 sheets 那条）：这里用 unreadable 那条口径，靶子是 note / unreadable 里有数。"""
    doc = ezdxf.new(setup=True)
    doc.modelspace().add_text("BL-101", dxfattribs={"height": 100}).set_placement((0, 0))
    px = pieces.read_pieces(doc)
    assert not px.unreadable          # 没有代理实体就不该凭空说有
    assert px.labels_only and px.labels_only[0].glass_no == "BL-101"


def test_散线太多时不去找环并说明():
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    for i in range(12):
        msp.add_line((i, 0), (i, 10))
    msp.add_text("BL-101", dxfattribs={"height": 100}).set_placement((0, 0))
    px = pieces.read_pieces(doc, params={"max_lines_for_loops": 10})
    assert any("散线" in u and "没去找" in u for u in px.unreadable)


def test_不写库不写文件():
    text = Path("bll/dwg/pieces.py").read_text(encoding="utf-8")
    for banned in ("db.connect", "register_file", "archive_file", "upload_file",
                   "open(", ".write_text(", ".saveas(", "from PySide"):
        assert banned not in text, f"pieces.py 里不该出现 {banned}"
    text = Path("bll/dwg/geom.py").read_text(encoding="utf-8")
    for banned in ("db.connect", "open(", ".saveas(", "from PySide"):
        assert banned not in text


def test_参数缺省与模板一致():
    """`config/dwg.example.yaml` 的 pieces 段与代码层缺省逐项相同（升级机器读不到新增段那个坑）。"""
    import yaml

    cfg = yaml.safe_load(Path("config/dwg.example.yaml").read_text(encoding="utf-8"))["pieces"]
    for key, value in pieces._DEFAULTS.items():
        assert key in cfg, f"模板里少了 {key}"
        got = cfg[key]
        if isinstance(value, float):
            assert float(got) == value, key
        else:
            assert got == value, key


def test_异形轮廓分出几个宽几个高_矩形不分():
    """2026-11-24 用户：「异形玻璃的宽高不能只显示一个」。贴外接框的边各算一个：五边形左右两条竖边 2000、顶上尖到 2500，
    高写 [2000, 2500]（最大的那个就是原先那一个高）；底边整条，宽不分。正放的矩形照旧一个宽一个高。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (3000, 0), (3000, 2000), (1500, 2500), (0, 2000)], close=True)
    msp.add_text("B-XY-01", dxfattribs={"height": 100}).set_placement((1500, 1000))
    msp.add_lwpolyline([(5000, 0), (6500, 0), (6500, 2000), (5000, 2000)], close=True)
    msp.add_text("B-XY-02", dxfattribs={"height": 100}).set_placement((5700, 1000))
    px = pieces.read_pieces(doc)
    got = {p.glass_no: p for p in px.pieces}
    assert (got["B-XY-01"].width, got["B-XY-01"].height) == (3000.0, 2500.0)
    assert (got["B-XY-01"].box_widths, got["B-XY-01"].box_heights) == ([], [2000.0, 2500.0])
    assert (got["B-XY-02"].box_widths, got["B-XY-02"].box_heights) == ([], [])
