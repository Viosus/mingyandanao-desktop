# -*- coding: utf-8 -*-
"""图纸清单 xlsx（`bll/formats/drawing_sheets.py`，2026-09-21 重写）的护栏。

锁的是「合适的格式」那半句：玻璃清单一片一行、每张小图带图上的玻璃编号与配置原文、
加工图 + 编号图一起放才有的图号对照、没切出小图也要出、什么都没读出才不出。
"""
from __future__ import annotations

import sys
from pathlib import Path

import ezdxf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bll.formats.drawing_sheets import digest_lines, export_sheet_index_xlsx  # noqa: E402

openpyxl = pytest.importorskip("openpyxl")

CONFIG = "8超白+1.9PVB+8超白（双银Low-E）+18Ar+12钢化夹层双中空玻璃"


def _processing_drawing(path: Path) -> Path:
    """加工图：两个 A4 图框块（BLJG-101 / BLJG-102J），每张里一条「玻璃选用…」的说明。"""
    doc = ezdxf.new(setup=True)
    blk = doc.blocks.new(name="JGTK-A4")
    blk.add_lwpolyline([(0, 0), (297, 0), (297, 210), (0, 210), (0, 0)])
    for tag in ("图号", "图名", "比例", "日期"):
        blk.add_attdef(tag=tag, insert=(1, 1), height=2.0)
    msp = doc.modelspace()
    for i, no in enumerate(("BLJG-101", "BLJG-102J")):
        ins = msp.add_blockref("JGTK-A4", (i * 1485.0, 0), dxfattribs={"xscale": 5.0, "yscale": 5.0})
        ins.add_auto_attribs({"图号": no, "图名": "幕墙玻璃加工图", "比例": "1:5", "日期": "2026-7"})
        msp.add_text(f"1、玻璃选用 {CONFIG},色号按封样样板；2、加工偏差按行业标准",
                     dxfattribs={"height": 10}).set_placement((i * 1485.0 + 100, 100))
    doc.saveas(path)
    return path


def _numbering_drawing(path: Path) -> Path:
    """编号图：图纸空间一个视口，三片玻璃是块，指向 BLJG-101 / BLJG-102J / BLJG-999（后者没有加工图）。"""
    doc = ezdxf.new(setup=True)
    blk = doc.blocks.new(name="PIECE")
    blk.add_lwpolyline([(0, 0), (1736, 0), (1736, 4653.8), (0, 4653.8)], close=True)
    for tag in ("BH", "BZ", "JGTH", "BZ2"):
        blk.add_attdef(tag, insert=(100, 100), height=100)
    lay = doc.layouts.new("玻璃编号")
    lay.add_viewport(center=(20000, 5000), size=(50000, 20000),
                     view_center_point=(20000, 5000), view_height=20000)   # 伪视口
    lay.add_viewport(center=(5000, 3000), size=(10000, 6000),
                     view_center_point=(5000, 3000), view_height=6000)
    for x, bh, jg in ((500, "BL-105", "BLJG-101"), (2500, "BL-105", "BLJG-101"),
                      (4500, "BL-101", "BLJG-102J"), (6500, "BL-999", "BLJG-999")):
        ins = lay.add_blockref("PIECE", (x, 500))
        ins.add_auto_attribs({"BH": bh, "BZ": CONFIG, "JGTH": jg, "BZ2": "XC23-上下"})
    doc.saveas(path)
    return path


def _rows(ws) -> list[dict]:
    head = [c.value for c in ws[1]]
    return [dict(zip(head, r)) for r in ws.iter_rows(min_row=2, values_only=True)]


def test_加工图与编号图一起出一份清单_玻璃小图对照都在(tmp_path):
    a = _processing_drawing(tmp_path / "01-加工图.dxf")
    b = _numbering_drawing(tmp_path / "02-编号图.dxf")
    path, said = export_sheet_index_xlsx([a, b], out_path=tmp_path / "清单.xlsx")
    assert path, said
    wb = openpyxl.load_workbook(path)
    for name in ("玻璃清单", "玻璃其他信息", "每张小图", "图号对照", "没归到小图的文字", "这份清单读了什么"):
        assert name in wb.sheetnames, wb.sheetnames
    assert wb.sheetnames[:2] == ["玻璃清单", "玻璃其他信息"]

    glass = {r["玻璃编号"]: r for r in _rows(wb["玻璃清单"])}
    assert set(glass) == {"BL-105", "BL-101", "BL-999"}
    assert glass["BL-105"]["数量（片）"] == 2
    assert glass["BL-105"]["宽（mm）"] == 1736 and glass["BL-105"]["高（mm）"] == 4653.8
    assert glass["BL-105"]["玻璃配置"] == CONFIG
    more = {r["玻璃编号"]: r for r in _rows(wb["玻璃其他信息"])}
    assert [r["玻璃编号"] for r in _rows(wb["玻璃其他信息"])] == [r["玻璃编号"] for r in _rows(wb["玻璃清单"])]
    assert more["BL-105"]["加工图号"] == "BLJG-101"
    assert more["BL-105"]["尺寸怎么来的"] == "块内矩形"
    assert more["BL-105"]["来源文件"] == "02-编号图.dxf"
    assert more["BL-105"]["在哪几张小图上"]          # 归到了视口那张小图

    sheets = _rows(wb["每张小图"])
    frames = [r for r in sheets if r["图号"] == "BLJG-101"]
    assert frames and frames[0]["图名"] == "幕墙玻璃加工图"
    assert CONFIG in (frames[0]["玻璃配置（图上原文）"] or ""), "图上「玻璃选用…」那一句要照原文截出来"
    vp = [r for r in sheets if r["来源文件"] == "02-编号图.dxf"]
    assert vp and "BL-105" in vp[0]["图上的玻璃编号"] and "BL-101" in vp[0]["图上的玻璃编号"]
    assert sheets[0]["序号（= 按图框分页出 PDF 时的页码）"] == 1

    xref = {r["加工图号"]: r for r in _rows(wb["图号对照"])}
    assert xref["BLJG-101"]["指向它的玻璃编号（编号图上）"] == "BL-105"
    assert xref["BLJG-101"]["片数合计"] == 2
    assert "01-加工图.dxf" in xref["BLJG-101"]["这张加工图在哪"]
    assert xref["BLJG-999"]["这张加工图在哪"] in (None, "")
    assert "没有这个图号" in xref["BLJG-999"]["说明"]
    assert "2 个加工图号找到了对应的小图" in said and "1 个没找到" in said


def test_没切出小图的编号图照样出清单并如实说(tmp_path):
    from bll.dwg.numbering_plan import build_numbering_dxf
    from schemas.dwg import GlassPiece, NumberingPlanSpec

    spec = NumberingPlanSpec(title="t", drawing_no="LS-1", pieces=[
        GlassPiece(glass_no="BL-101", width_mm=1736.0, height_mm=4653.8, qty=1),
        GlassPiece(glass_no="BL-105", width_mm=1971.0, height_mm=4653.8, qty=8),
    ])
    src = tmp_path / "自己出的编号图.dxf"
    build_numbering_dxf(spec, generated_at="2026-09-21 00:00").saveas(src)
    path, said = export_sheet_index_xlsx(src, out_path=tmp_path / "清单.xlsx")
    assert path, said
    wb = openpyxl.load_workbook(path)
    glass = {r["玻璃编号"]: r for r in _rows(wb["玻璃清单"])}
    assert glass["BL-105"]["数量（片）"] == 8 and glass["BL-105"]["宽（mm）"] == 1971
    assert _rows(wb["每张小图"]) == []
    assert "没切出小图" in said
    # 2026-10-15：后面那段解释（「图上没有图框块 / 视口…，玻璃清单是从整张图读的」）不再接在结果后面
    assert "从整张图读的" not in said and "未经核对" not in said
    # 没切出小图的那份，图上全部文字都列在「没归到小图的文字」里，不许是一张空表
    loose = _rows(wb["没归到小图的文字"])
    assert any(r["文字"] == "BL-105" for r in loose)
    assert all("没切出小图" in (r["为什么归不上"] or "") for r in loose)


def test_只有加工图没有编号图时不出图号对照并说明(tmp_path):
    a = _processing_drawing(tmp_path / "01-加工图.dxf")
    path, said = export_sheet_index_xlsx(a, out_path=tmp_path / "清单.xlsx")
    assert path, said
    wb = openpyxl.load_workbook(path)
    assert "图号对照" not in wb.sheetnames
    assert "图号对照那张表没出" in said
    assert _rows(wb["玻璃清单"]) == []         # 加工图上没有玻璃编号，就是空，不编
    assert "玻璃其他信息" not in wb.sheetnames   # 玻璃清单一行都没有，这一张不出


def test_第一页只有那七列_其余挪到玻璃其他信息(tmp_path):
    """2026-11-23 用户：「图纸清单里面的第一页上只需要玻璃编号、图上编号、宽、高、标注、数量、玻璃配置」。
    原先第一页上的其余各列一格不丢，挪到第二张「玻璃其他信息」。"""
    b = _numbering_drawing(tmp_path / "02-编号图.dxf")
    path, said = export_sheet_index_xlsx(b, out_path=tmp_path / "清单.xlsx")
    assert path, said
    wb = openpyxl.load_workbook(path)
    first = wb.worksheets[0]
    assert first.title == "玻璃清单"
    head = [c.value for c in first[1]]
    with_bubble = ["玻璃编号", "图上编号", "宽（mm）", "高（mm）", "图上的标注值", "数量（片）", "玻璃配置"]
    assert head in (with_bubble, [h for h in with_bubble if h != "图上编号"]), head
    more = [c.value for c in wb["玻璃其他信息"][1]]
    for col in ("形状", "形状尺寸（图上量的）", "加工图号", "备注", "在哪几张小图上", "尺寸怎么来的",
                "怎么读出来的", "来源文件", "要注意的"):
        assert col in more and col not in head, col
    assert more[0] == "玻璃编号" and (("图上编号" in head) == (more[1] == "图上编号"))


def test_什么都没读出来才不出文件(tmp_path):
    doc = ezdxf.new(setup=True)
    doc.modelspace().add_line((0, 0), (100, 100))
    src = tmp_path / "纯线条.dxf"
    doc.saveas(src)
    path, said = export_sheet_index_xlsx(src, out_path=tmp_path / "清单.xlsx")
    assert path == ""
    assert "一条文字、一张小图、一片玻璃都没读出来" in said
    assert not (tmp_path / "清单.xlsx").exists()


def test_找不到的文件与读不了的文件都点名(tmp_path):
    path, said = export_sheet_index_xlsx([tmp_path / "没有.dwg"], out_path=tmp_path / "x.xlsx")
    assert path == "" and "找不到文件" in said and "没有.dwg" in said


def test_登记进档案用的是_drawing_sheets_不是_export(tmp_path):
    from bll.store import db

    src = _numbering_drawing(tmp_path / "02-编号图.dxf")
    conn = db.connect(str(tmp_path / "t.db"))
    try:
        path, _said = export_sheet_index_xlsx(src, conn=conn, out_path=tmp_path / "清单.xlsx")
        assert path
        row = conn.execute("SELECT doc_kind FROM files WHERE src_path = ?", (path,)).fetchone()
        assert row is not None and row[0] == "drawing_sheets"
    finally:
        conn.close()


def test_digest_给模型看的摘要第一行就说是模块读出的(tmp_path):
    from bll.dwg.service import open_drawing_full

    src = _numbering_drawing(tmp_path / "02-编号图.dxf")
    lines = digest_lines(open_drawing_full(src))
    assert lines[0].startswith("【模块从图上读出的玻璃清单")
    assert any(line.startswith("BL-105 | 2 | 1736 | 4653.8") for line in lines)
    assert any(line.startswith("BLJG-101：BL-105") for line in lines)
    assert any(line.startswith("【每张小图】") for line in lines)


def test_提取文字对图纸也带上玻璃清单(tmp_path):
    from bll.formats.content import read_content

    src = _numbering_drawing(tmp_path / "02-编号图.dxf")
    c = read_content(src)
    assert c.ok
    assert "BL-105" in c.text and "【模块从图上读出的玻璃清单" in c.text
    assert "整理出 2 种玻璃编号共 4 片" in c.note or "整理出 3 种玻璃编号共 4 片" in c.note
    assert any("程序从块属性与轮廓里读出来的" in f for f in c.flags)
    # 2026-10-15：「未经核对，转述时要说明来自图纸」「整理出来的行列要人核对」那两半句删了（不留提醒）
    assert not any("未经核对" in f or "要人核对" in f for f in c.flags), c.flags


def test_没按详图读的原因也进摘要提取文字与清单(tmp_path):
    """加工图上认出了编号表、一片都没按详图读（这里是一张不在任何外框里的编号小表），图上一圈轮廓都没有：
    那句原因照样进给模型看的摘要、「提取文字」的正文与图纸清单「这份清单读了什么」（2026-11-09 第二轮复核：
    摘要原先只在读出了轮廓时才摆，「提取文字」里看不到为什么没读）。"""
    from bll.dwg.service import open_drawing_full
    from bll.formats.content import read_content
    from tests import detail_drawings as dd

    doc, msp = dd.new_doc()
    dd.table(msp, 0, 0, "立面玻璃1")                     # 只有一张编号小表：没有外框、没有正面视图
    src = dd.save(doc, tmp_path / "孤表.dxf")
    read = open_drawing_full(src)
    notes = list(read.details.notes)
    assert notes and not read.details.pieces and not read.features.figures
    lines = digest_lines(read)
    assert ["要注意：" + n for n in notes] == [ln for ln in lines if ln.startswith("要注意：")], lines
    c = read_content(src)
    assert c.ok and all(n in c.text for n in notes), c.text[:300]
    out, said = export_sheet_index_xlsx(src, out_path=tmp_path / "孤表.xlsx")
    assert out, said
    ws = openpyxl.load_workbook(out)["这份清单读了什么"]
    about = [(r[0], r[1]) for r in ws.iter_rows(min_row=2, values_only=True)]
    assert all(("加工详图 · 要注意的", n) in about for n in notes), about


def test_数孔数夹那一步读坏了编号表的原因照样进摘要():
    """`read.features` 是 None（数孔数夹那一步读坏了，`service.open_drawing_full` 记日志后放过）、编号表那一层有话要说、
    一片都没按详图读：那几句原因照样进摘要，写法同 `FeatureIndex._detail_lines`（2026-11-09 第二轮复核）。"""
    from types import SimpleNamespace

    det = SimpleNamespace(pieces=[], notes=["有 1 张「编号 | 数量」表不在任何外框里（立面玻璃1），没按详图读。"])
    read = SimpleNamespace(pieces=None, features=None, details=det, sheets=None)
    assert digest_lines(read) == ["要注意：" + det.notes[0]]
    # 读出了详图那几片时这一支不摆（那几片由 `features` 那一段摆，这里不重复）
    read = SimpleNamespace(pieces=None, features=None, details=SimpleNamespace(pieces=[object()], notes=det.notes), sheets=None)
    assert digest_lines(read) == []


def _odd_drawing(path: Path, *, odd: bool = True) -> Path:
    """两片玻璃（轮廓 + 编号）：FX-40 右下角开了个 115×5 的缺口（`odd=False` 时画成正放的矩形），FX-41 是矩形。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    pts = ([(0, 0), (811, 0), (811, 5), (926, 5), (926, 3332), (0, 3332)] if odd
           else [(0, 0), (926, 0), (926, 3332), (0, 3332)])
    msp.add_lwpolyline(pts, close=True)
    msp.add_text("FX-40", dxfattribs={"height": 100}).set_placement((400, 1600))
    msp.add_lwpolyline([(2000, 0), (3200, 0), (3200, 2000), (2000, 2000)], close=True)
    msp.add_text("FX-41", dxfattribs={"height": 100}).set_placement((2500, 1000))
    doc.saveas(path)
    return path


def test_异形玻璃的宽高分成宽1宽2_高1高2几列_矩形只填第一格(tmp_path):
    """2026-11-24 用户：「异形玻璃的宽高不能只显示一个，而是宽1宽2...高1高2...这样分好几列」（拍板摆在图纸清单、
    玻璃尺寸表、审单详情；贴外框的边）。这一份里有一片要两个宽才分列；说明页多一行说宽1、高1 怎么来的。"""
    path, said = export_sheet_index_xlsx(_odd_drawing(tmp_path / "图.dxf"), out_path=tmp_path / "清单.xlsx")
    assert path, said
    wb = openpyxl.load_workbook(path)
    head = [c.value for c in wb["玻璃清单"][1]]
    assert [h for h in head if h.startswith(("宽", "高"))] == ["宽1（mm）", "宽2（mm）", "高1（mm）", "高2（mm）"]
    glass = {r["玻璃编号"]: r for r in _rows(wb["玻璃清单"])}
    assert [glass["FX-40"][k] for k in ("宽1（mm）", "宽2（mm）", "高1（mm）", "高2（mm）")] == [926, 811, 3332, 3327]
    assert [glass["FX-41"][k] for k in ("宽1（mm）", "宽2（mm）", "高1（mm）", "高2（mm）")] == [1200, None, 2000, None]
    about = {r["项目"] if "项目" in r else list(r.values())[0] for r in _rows(wb["这份清单读了什么"])}
    assert "宽1、宽2…、高1、高2…" in about
    if "孔与门夹" in wb.sheetnames:
        fhead = [c.value for c in wb["孔与门夹"][1]]
        assert "宽1（mm）" in fhead and "宽（mm）" not in fhead


def test_全是矩形的清单还是一个宽一个高(tmp_path):
    path, said = export_sheet_index_xlsx(_odd_drawing(tmp_path / "图.dxf", odd=False), out_path=tmp_path / "清单.xlsx")
    assert path, said
    wb = openpyxl.load_workbook(path)
    head = [c.value for c in wb["玻璃清单"][1]]
    assert "宽（mm）" in head and "高（mm）" in head and not any(h.startswith(("宽1", "高1")) for h in head)
    about = {list(r.values())[0] for r in _rows(wb["这份清单读了什么"])}
    assert "宽1、宽2…、高1、高2…" not in about
