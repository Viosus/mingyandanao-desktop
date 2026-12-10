# -*- coding: utf-8 -*-
"""图框块的 tag 写成「图号:」、比例 tag 写成样例值「1:1」也要认成图框（2026-11-28）。

用户：「261128高铁沿线的dwg文件……我没法在明言大脑里面用它做出图纸清单」。那份图 10 张 A4 图框
（匿名块 `A$C6C4406D0`，图签 tag 是「图号:」「图名」「工程名」，另带一条 tag 叫「1:1」、值空着），
原先 `sheets.is_frame` 逐字比 tag，「图号:」不等于「图号」，一张都没认成图框：清单切出 0 张小图，
444 条文字全堆在「没归到小图的文字」里。这几条照那份图的样子用合成 DXF 钉住：
① tag 去掉末尾冒号、空白再比（`geom.tag_key`）；② 「工程名」进「项目」那一格；
③ 没有「玻璃配置为…」那一句时，剖面上一层层的引出标注照图上从上到下接成「玻璃配置（图上原文）」；
④ 一片玻璃编号都没有时，清单第一张是「每张小图」，不是一张只有表头的玻璃清单。

`docs/` 下那份真图不进 git，这里不依赖它。
"""
from __future__ import annotations

import sys
from pathlib import Path

import ezdxf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bll.dwg import sheets  # noqa: E402
from bll.dwg.geom import tag_key  # noqa: E402
from bll.formats.drawing_sheets import digest_lines, export_sheet_index_xlsx  # noqa: E402

openpyxl = pytest.importorskip("openpyxl")

#: 照真图：G8 那几张 1.52SGP + 16mm 空气层，G9 那几张 1.52PVB + 12mm 空气层
_G8 = ["10mm厚超白钢化玻璃(外片）", "1.52SGP透明胶片", "10mm厚超白钢化玻璃(中间片）", "16mm空气层",
       "10mm厚超白钢化玻璃(中间片）", "1.52SGP透明胶片", "10mm厚超白钢化玻璃(内片）"]
_G9 = [s.replace("SGP", "PVB").replace("16mm", "12mm") for s in _G8]


def _drawing(path: Path, *, layers: bool = True) -> Path:
    doc = ezdxf.new(setup=True)
    blk = doc.blocks.new(name="A$C6C4406D0")            # 匿名块名：块名判据帮不上，只能靠属性
    blk.add_lwpolyline([(0, 0), (420, 0), (420, 297), (0, 297), (0, 0)])
    for tag in ("图号:", "图名", "工程名"):
        blk.add_attdef(tag=tag, insert=(1, 1), height=2.0)
    msp = doc.modelspace()
    for i, (no, stack) in enumerate((("G8-01", _G8), ("G9-01", _G9))):
        x0 = i * 900.0
        ins = msp.add_blockref("A$C6C4406D0", (x0, 0), dxfattribs={"xscale": 2.0, "yscale": 2.0})
        ins.add_auto_attribs({"图号:": no, "图名": "玻璃加工图", "工程名": "某某幕墙有限公司"})
        # 真图上图框还挂着几条块定义里没有的属性：比例那格的 tag 被写成了样例值「1:1」、值空着
        for tag in ("1:1", "XX"):
            ins.add_attrib(tag, "", insert=(x0 + 700, 20))
        msp.add_text("宽度（W）", dxfattribs={"height": 5}).set_placement((x0 + 200, 100))
        msp.add_text("室外面", dxfattribs={"height": 8}).set_placement((x0 + 250, 350))
        if layers:
            # A-A 剖面的引出标注：竖着一摞，从上到下是外片 → 内片（插入点左右错开，照真图）
            for k, s in enumerate(stack):
                msp.add_text(s, dxfattribs={"height": 4}).set_placement(
                    (x0 + 700 + (k % 3) * 8, 520 - k * 20))
    doc.saveas(path)
    return path


def _rows(ws) -> list[dict]:
    head = [c.value for c in ws[1]]
    return [dict(zip(head, r)) for r in ws.iter_rows(min_row=2, values_only=True)]


def test_tag_key_去空白与末尾冒号():
    assert tag_key("图号:") == "图号"
    assert tag_key("图号：") == "图号"
    assert tag_key(" 比 例 ") == "比例"
    assert tag_key("1:1") == "1:1"            # 中间的冒号不动（比例类 tag 照旧认得出）
    assert tag_key("") == ""


def test_图号带冒号的匿名图框块认成图框_字段照填(tmp_path):
    idx = sheets.read_sheet_index(_drawing(tmp_path / "高铁.dxf"))
    assert [s.fields.get("图号") for s in idx.sheets] == ["G8-01", "G9-01"], idx.note
    for s in idx.sheets:
        assert s.kind == "frame"
        assert s.fields.get("图名") == "玻璃加工图"
        assert s.fields.get("项目") == "某某幕墙有限公司"
        assert "比例" not in s.fields              # 样例值 tag 只当「这是图框」的凭据，不当比例填进去
        assert any(t.text == "室外面" for t in s.texts)
    assert not idx.unassigned


def test_清单切出小图_剖面标注接成配置_第一张是每张小图(tmp_path):
    path, said = export_sheet_index_xlsx(_drawing(tmp_path / "高铁.dxf"), out_path=tmp_path / "清单.xlsx")
    assert path, said
    assert "切出 2 张小图" in said
    wb = openpyxl.load_workbook(path)
    assert wb.worksheets[0].title == "每张小图"
    assert _rows(wb["玻璃清单"]) == []           # 加工图上没有玻璃编号，就是空，不编
    rows = {r["图号"]: r for r in _rows(wb["每张小图"])}
    assert rows["G8-01"]["玻璃配置（图上原文）"] == " + ".join(_G8)
    assert rows["G9-01"]["玻璃配置（图上原文）"] == " + ".join(_G9)
    assert rows["G8-01"]["项目"] == "某某幕墙有限公司"
    # 图签那几格已经单独成列，不再挤进「图上其它文字」
    assert "G8-01" not in str(rows["G8-01"]["图上其它文字"] or "")
    assert "某某幕墙有限公司" not in str(rows["G8-01"]["图上其它文字"] or "")
    assert _rows(wb["没归到小图的文字"]) == []


def test_给模型看的摘要里每张小图也带剖面配置(tmp_path):
    from bll.dwg.service import open_drawing_full

    read = open_drawing_full(_drawing(tmp_path / "高铁.dxf"))
    text = "\n".join(digest_lines(read))
    assert "【每张小图】" in text
    assert " + ".join(_G9) in text


def test_只有一条玻璃标注不当一套配置(tmp_path):
    p = _drawing(tmp_path / "高铁.dxf", layers=False)
    doc = ezdxf.readfile(p)
    doc.modelspace().add_text("10mm厚超白钢化玻璃", dxfattribs={"height": 4}).set_placement((700, 500))
    doc.saveas(p)
    path, said = export_sheet_index_xlsx(p, out_path=tmp_path / "清单.xlsx")
    assert path, said
    rows = {r["图号"]: r for r in _rows(openpyxl.load_workbook(path)["每张小图"])}
    assert not rows["G8-01"]["玻璃配置（图上原文）"]


def test_带玻璃编号的图第一张照旧是玻璃清单(tmp_path):
    """有玻璃的时候顺序一点没变（2026-11-23 用户点名第一页是玻璃清单那七列）。"""
    doc = ezdxf.new(setup=True)
    blk = doc.blocks.new(name="PIECE")
    blk.add_lwpolyline([(0, 0), (1736, 0), (1736, 4653.8), (0, 4653.8)], close=True)
    for tag in ("BH", "BZ"):
        blk.add_attdef(tag, insert=(100, 100), height=100)
    ins = doc.modelspace().add_blockref("PIECE", (0, 0))
    ins.add_auto_attribs({"BH": "BL-105", "BZ": "6+12A+6"})
    p = tmp_path / "编号图.dxf"
    doc.saveas(p)
    path, said = export_sheet_index_xlsx(p, out_path=tmp_path / "清单.xlsx")
    assert path, said
    assert openpyxl.load_workbook(path).worksheets[0].title == "玻璃清单"
