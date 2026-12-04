# -*- coding: utf-8 -*-
"""把一张大图切成小图、并把文字各归各家（`bll/dwg/sheets.py`）的护栏。

这里锁的都是 2026-09-14 在真实图纸上踩出来、**踩错了不会报错只会给错答案**的那几条：
共边图框的边界判定、OCS 反向坐标、就近归属的禁令、叠印说明不许合并、
认不出图框时必须说人话而不是交一张空表。

样本用合成 DXF（`samples/` 不进 git，CI 上没有），几何关系照真实图 1:1 复刻。
"""
from __future__ import annotations

import sys
from pathlib import Path

import ezdxf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bll.dwg import sheets  # noqa: E402


def _frame_block(doc, name="JGTK-A4", w=297.0, h=210.0):
    """一个 A4 图框块：外框 + 图签属性定义。照真实 JGTK-A4 的形状。"""
    blk = doc.blocks.new(name=name)
    blk.add_lwpolyline([(0, 0), (w, 0), (w, h), (0, h), (0, 0)])
    for tag in ("图号", "图名", "比例", "日期", "原材料"):
        blk.add_attdef(tag=tag, insert=(1, 1), height=2.0)
    return blk


def _build(tmp_path: Path, *, cols=3, rows=1, scale=5.0) -> Path:
    """cols×rows 张 A4 图幅，**严格共边**（列距恰好等于框宽），同真实图。"""
    doc = ezdxf.new(setup=True)
    _frame_block(doc)
    msp = doc.modelspace()
    w, h = 297.0 * scale, 210.0 * scale
    for r in range(rows):
        for c in range(cols):
            n = r * cols + c + 1
            ins = msp.add_blockref("JGTK-A4", (c * w, -r * h),
                                   dxfattribs={"xscale": scale, "yscale": scale})
            ins.add_auto_attribs({"图号": f"BLJG-{100 + n}", "图名": "幕墙玻璃加工图",
                                  "比例": "1:5", "日期": "2026-7", "原材料": "玻璃"})
    out = tmp_path / "多图幅.dxf"
    doc.saveas(out)
    return out


def test_切出每一张小图并带上图签字段(tmp_path):
    idx = sheets.read_sheet_index(_build(tmp_path, cols=3))
    assert len(idx.sheets) == 3
    first = idx.sheets[0]
    assert first.fields["图号"] == "BLJG-101"
    assert first.fields["图名"] == "幕墙玻璃加工图"
    assert first.fields["比例"] == "1:5"
    assert first.kind == "frame"


def test_共边的相邻图框不许把同一个点算进两张(tmp_path):
    """真实图上列距恰好等于框宽，而 `x0 + 宽×缩放` 有 3.6e-12 的浮点尾巴——
    59 个图框里有 6 个，自己的插入点会同时落进两个框。这条测试锁住边界判据。"""
    idx = sheets.read_sheet_index(_build(tmp_path, cols=4))
    w = 297.0 * 5.0
    for c in range(4):
        hits = [s for s in idx.sheets if sheets._contains(s.rect, c * w, 1.0)]
        assert len(hits) == 1, f"第 {c} 列的左下角落进了 {len(hits)} 张小图"
    # 共边那条线上的点归右边那张（半开区间），不是两张都算
    seam = [s for s in idx.sheets if sheets._contains(s.rect, w, 1.0)]
    assert len(seam) == 1


def test_图框外的文字单列且写明原因_绝不就近归(tmp_path):
    """真实图上框外 361 条，最近框与次近框的余量中位数只有 289.6——就近会给出
    高置信的错误答案。所以框外的一律单列。"""
    src = _build(tmp_path, cols=2)
    doc = ezdxf.readfile(src)
    msp = doc.modelspace()
    msp.add_text("离群的一条", dxfattribs={"layer": "PUB_TEXT"}).set_placement((-9999, -9999))
    doc.saveas(src)

    idx = sheets.read_sheet_index(src)
    loose = [t for t in idx.unassigned if t.text == "离群的一条"]
    assert len(loose) == 1
    assert loose[0].why_out                      # 必须说清为什么归不上
    assert all("离群的一条" not in t.text for s in idx.sheets for t in s.texts)


def test_OCS_反向的文字要纠正回_WCS(tmp_path):
    """extrusion=(0,0,-1) 的实体存的 x 是反号的。真实图上有 1 条 TEXT + 6 条 ATTRIB
    是这样，不纠正就会从「框内」掉到「框外」。"""
    src = _build(tmp_path, cols=1)
    doc = ezdxf.readfile(src)
    txt = doc.modelspace().add_text("镜像层的字", dxfattribs={"extrusion": (0, 0, -1)})
    txt.set_placement((-700.0, 500.0))           # OCS 里是 -700，WCS 里是 +700，落在框内
    doc.saveas(src)

    idx = sheets.read_sheet_index(src)
    placed = [t for s in idx.sheets for t in s.texts if t.text == "镜像层的字"]
    assert placed, "OCS 反向的文字没被纠正回 WCS，掉到框外去了"
    assert placed[0].x == pytest.approx(700.0)


def test_一张小图压着两套说明时两套都留着并报冲突(tmp_path):
    """真实图上 7 张 A4 的两个说明块插入点完全相同、都可见，内容互相矛盾。
    挑一套 = 替图做了它自己没做的决定（铁律 1/3）。"""
    src = _build(tmp_path, cols=1)
    doc = ezdxf.readfile(src)
    blk = doc.blocks.new(name="加工说明细则")
    for tag in ("1、", "2、"):
        blk.add_attdef(tag=tag, insert=(0, 0), height=2.0)
    msp = doc.modelspace()
    for cfg in ("1、玻璃选用 12超白双中空", "1、玻璃选用 6超白双中空"):
        ins = msp.add_blockref("加工说明细则", (100.0, 100.0))
        ins.add_auto_attribs({"1、": cfg, "2、": "2、加工偏差按行业标准；"})
    doc.saveas(src)

    idx = sheets.read_sheet_index(src)
    sheet = idx.sheets[0]
    assert len(sheet.note_blocks) == 2, "两套说明被合并了"
    assert any("12超白" in t for t in sheet.note_blocks)
    assert any("6超白" in t for t in sheet.note_blocks)
    assert sheet.conflicts and idx.conflicts          # 必须端出来给人看


def test_认不出图框时说人话而不是交一张空表(tmp_path):
    """整图没有块的真实图纸手上有 2 份。静默返回空表 = 让人以为图上就是没有东西。"""
    doc = ezdxf.new(setup=True)
    doc.modelspace().add_text("感应门门扇玻璃：4块").set_placement((0, 0))
    src = tmp_path / "没有块的图.dxf"
    doc.saveas(src)

    idx = sheets.read_sheet_index(src)
    assert idx.sheets == []
    assert not idx.ok
    assert "一个块都没有" in idx.note


def test_图名标签不算图框(tmp_path):
    """真实编号图 Model 里有 13 个只带「图名 + 空比例」的块，那是视图标题。
    当成图框会凭空多出 13 张假小图。"""
    doc = ezdxf.new(setup=True)
    blk = doc.blocks.new(name="*U449")
    blk.add_lwpolyline([(0, 0), (10, 0), (10, 5), (0, 5), (0, 0)])
    for tag in ("图名", "比例"):
        blk.add_attdef(tag=tag, insert=(0, 0), height=1.0)
    ins = doc.modelspace().add_blockref("*U449", (0, 0), dxfattribs={"xscale": 200.0})
    ins.add_auto_attribs({"图名": "2轴~14轴立面图", "比例": ""})
    src = tmp_path / "只有图名标签.dxf"
    doc.saveas(src)

    assert sheets.read_sheet_index(src).sheets == []


def test_比例解析不出就留空_绝不当成_1比1(tmp_path):
    """比例错了玻璃就切错。另一家绘图室写的是全角「1：2」，得认；
    认不出的写法一律留空（未提供），不硬凑一个数。"""
    assert sheets._semantic_fields({"比例": "1：50"})["比例"] == "1:50"
    assert sheets._semantic_fields({"比例": "见图"}).get("比例", "") == ""
    # 未填的模板格里值字面等于 tag，不许当真值
    assert sheets._semantic_fields({"日期": "日期"}).get("日期", "") == ""


def test_连接键是图号加图名的二元组(tmp_path):
    """真实图 59 个图框的图号只去重出 46 个，撞号 13 次（副框图沿用了玻璃编号）。"""
    src = _build(tmp_path, cols=2)
    doc = ezdxf.readfile(src)
    for ins in doc.modelspace().query('INSERT[name=="JGTK-A4"]'):
        for a in ins.attribs:
            if a.dxf.tag == "图号":
                a.dxf.text = "BLJG-201"          # 两张图故意同号
    doc.saveas(src)

    idx = sheets.read_sheet_index(src)
    assert len({s.key for s in idx.sheets}) == 1   # 图名也一样 → 键真撞了
    assert any("重复" in c for c in idx.conflicts)


def test_不出玻璃尺寸_只给标注条数(tmp_path):
    """加工图上的玻璃轮廓是同一个占位矩形，标注量的是占位框。
    `Sheet` 上不许出现任何尺寸数值字段。"""
    idx = sheets.read_sheet_index(_build(tmp_path, cols=1))
    s = idx.sheets[0]
    assert hasattr(s, "dim_count")
    for bad in ("width", "height", "width_mm", "height_mm", "size"):
        assert not hasattr(s, bad), f"Sheet 上不该有 {bad}——加工图的尺寸不可信"


def test_不写库不写文件(tmp_path):
    """`bll/dwg/sheets.py` 是只读模块：一个字节都不许落库或落盘（同 check/from_files 的约定）。"""
    text = Path("bll/dwg/sheets.py").read_text(encoding="utf-8")
    for banned in ("db.connect", "register_file", "archive_file", "upload_file",
                   "open(", ".write_text(", ".saveas("):
        assert banned not in text, f"sheets.py 里不该出现 {banned}"


# ---------------------------------------------------------------- 图签比例的判据（2026-09-15 发版前审出）

def test_scale_field_rejects_times_dates_and_drawing_numbers() -> None:
    """时间 / 年月 / 带前导零的图号后缀**不是比例**，那一格宁可空着。

    `_SCALE_RE` 只要求「两个数中间有冒号或斜杠」，而图签里的时间与年月正是这个形状。
    收紧之前它认 `10:30`、`2026/09`、`01/5`、`2:3`。后果分两处：
    `_is_frame_block` 会把不是图框的块当成一张小图（凭空多出假小图，
    同「图名标签不是图框」防的那件事）；`_frame_fields` 会在清单上印一个错比例。
    """
    from bll.dwg.sheets import _parse_scale

    for bad in ("10:30", "2026/09", "01/5", "2:3", "A3", ""):
        assert _parse_scale(bad) == "", bad


def test_scale_field_keeps_every_real_notation() -> None:
    """四种真实写法一个不许误伤；全角冒号归一成半角（另一家绘图室 43/43 写「1：2」）。"""
    from bll.dwg.sheets import _parse_scale

    assert _parse_scale("1:5") == "1:5"
    assert _parse_scale("1：2") == "1:2"
    assert _parse_scale("1/5") == "1:5"
    assert _parse_scale("2:1") == "2:1"


def test_both_modules_share_one_judgement() -> None:
    """图签这边与 PDF 那边用的是**同一个**判据函数——这条判断只该有一份。

    两处各写一份的下场是修了一处、另一处还错着，正是这次审出来的形状。
    """
    from bll.dwg import pdf_scale, sheets

    assert sheets.is_scale_pair is pdf_scale.is_scale_pair
    for a, b in (("1", "5"), ("2", "1")):
        assert pdf_scale.is_scale_pair(a, b)
    for a, b in (("10", "30"), ("2026", "09"), ("01", "5"), ("2", "3")):
        assert not pdf_scale.is_scale_pair(a, b)


# ---------------------------------------------------------------- 2026-09-21：画出来的图框、图签兜底、视口过滤

def test_画出来的矩形图框按框内图号字样认_并标成要注意(tmp_path):
    """块也没有、视口也没有、图框是散画的矩形：框里写着「图号」才算图框。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    for i, no in enumerate(("BLJG-01", "BLJG-02")):
        x0 = i * 1485.0
        msp.add_lwpolyline([(x0, 0), (x0 + 1485, 0), (x0 + 1485, 1050), (x0, 1050)], close=True)
        msp.add_lwpolyline([(x0 + 20, 20), (x0 + 1465, 20), (x0 + 1465, 1030), (x0 + 20, 1030)],
                           close=True)                                   # 双线图框的内框
        msp.add_text("图号", dxfattribs={"height": 10}).set_placement((x0 + 1000, 50))
        msp.add_text(no, dxfattribs={"height": 10}).set_placement((x0 + 1100, 50))
        msp.add_text("比例：1:5", dxfattribs={"height": 10}).set_placement((x0 + 1000, 30))
        msp.add_text("图名：玻璃加工图", dxfattribs={"height": 10}).set_placement((x0 + 1000, 70))
    src = tmp_path / "散画图框.dxf"
    doc.saveas(src)

    idx = sheets.read_sheet_index(src)
    assert len(idx.sheets) == 2, "双线图框只留最外那一层"
    assert [s.fields.get("图号") for s in idx.sheets] == ["BLJG-01", "BLJG-02"]
    assert idx.sheets[0].fields.get("比例") == "1:5"
    assert idx.sheets[0].fields.get("图名") == "玻璃加工图"
    assert idx.sheets[0].kind == "frame"
    assert idx.caveats and "未在真实图纸上验过" in idx.caveats[0]


def test_一堆同样大的矩形里只有编号不算图框(tmp_path):
    """本仓自己出的编号图就是 150 个同样大的矩形、每个里面写着编号——不许被认成 150 张小图。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    for i in range(6):
        x0 = i * 3000.0
        msp.add_lwpolyline([(x0, 0), (x0 + 1736, 0), (x0 + 1736, 4653.8), (x0, 4653.8)], close=True)
        msp.add_text(f"BL-10{i}", dxfattribs={"height": 138}).set_placement((x0 + 800, 2300))
    src = tmp_path / "编号图.dxf"
    doc.saveas(src)
    idx = sheets.read_sheet_index(src)
    assert idx.sheets == []
    assert not idx.ok


def test_图签里把图名做成了tag名本身时兜得住():
    """济钢那份：tag 叫「玻璃加工图」、值也是「玻璃加工图」。只认「tag == 值、以图结尾、不是已知字段」。"""
    raw = {"图纸编号": "JG-BL-01", "玻璃加工图": "玻璃加工图", "比例": "1：2",
           "项目名称": "济钢3200高炉", "材料": "", "数量": "", "日期": "2026.06"}
    got = sheets._semantic_fields(raw)
    assert got["图号"] == "JG-BL-01" and got["图名"] == "玻璃加工图" and got["比例"] == "1:2"
    # 值等于 tag 的普通格（未填的模板格）不许被当成图名
    assert "图名" not in sheets._semantic_fields({"日期": "日期", "图号": "X-01"})
    assert sheets._semantic_fields({"数量": "12", "图号": "X-01"})["数量"] == "12"


def test_几个一样大的视口不许全被当成伪视口(tmp_path):
    doc = ezdxf.new(setup=True)
    lay = doc.layouts.new("布局")
    lay.add_viewport(center=(5000, 3000), size=(10000, 6000),
                     view_center_point=(5000, 3000), view_height=6000)
    lay.add_viewport(center=(20000, 3000), size=(10000, 6000),
                     view_center_point=(20000, 3000), view_height=6000)
    src = tmp_path / "两个视口.dxf"
    doc.saveas(src)
    idx = sheets.read_sheet_index(src)
    assert len(idx.sheets) == 2
    # 套着全部的那个才是伪视口
    lay.add_viewport(center=(12500, 3000), size=(40000, 20000),
                     view_center_point=(12500, 3000), view_height=20000)
    doc.saveas(src)
    assert len(sheets.read_sheet_index(src).sheets) == 2


def test_图框外圈是老式二维多段线时照样算进框里(tmp_path):
    """2026-12-04：R13 的图 LibreDWG 照原样写 POLYLINE（ODA 改写成 LWPOLYLINE）。原先算图框大小只看 LWPOLYLINE 与 LINE，
    外圈漏掉、框只剩图签那几条 LINE 那么高，说明块全落在框外，59 张小图的配置一条都没有。"""
    doc = ezdxf.new(setup=True)
    blk = doc.blocks.new(name="JGTK-A4")
    blk.add_polyline2d([(0, 0), (297, 0), (297, 210), (0, 210)], close=True)
    blk.add_line((200, 0), (200, 20))                 # 图签那一截
    blk.add_line((200, 20), (297, 20))
    for tag in ("图号", "图名", "比例"):
        blk.add_attdef(tag=tag, insert=(1, 1), height=2.0)
    note = doc.blocks.new(name="加工说明细则")
    note.add_attdef(tag="1、", insert=(0, 0), height=2.0)
    msp = doc.modelspace()
    ins = msp.add_blockref("JGTK-A4", (0, 0))
    ins.add_auto_attribs({"图号": "BLJG-101", "图名": "幕墙玻璃加工图", "比例": "1:5"})
    msp.add_blockref("加工说明细则", (20.0, 150.0)).add_auto_attribs({"1、": "1、玻璃选用 6超白钢化"})
    src = tmp_path / "r13.dxf"
    doc.saveas(src)
    idx = sheets.read_sheet_index(src)
    assert len(idx.sheets) == 1
    assert idx.sheets[0].note_blocks == ["1、玻璃选用 6超白钢化"]
