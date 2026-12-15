# -*- coding: utf-8 -*-
"""读图回归网第二步（2026-11-28）：「像不像玻璃编号」收成一份（`bll/dwg/glass_no.py`）、按上下文分档，
两张清单（玻璃清单 / 孔与门夹）并成一份。真图纸在图纸组里（`tests/test_drawing_corpus.py`，没有图纸组的电脑整份跳过），
这里合成几份同样画法的小图，别的电脑上也钉得住：

- 电动门那种：LINE 与门夹圆弧拼成的矩形里写「py-1」「2块」——玻璃清单那一路拼不成闭合环、py-1 光秃秃又不算编号，
  孔与门夹那一路拼得出来，并进玻璃清单；
- 卢旺达那种：动态块里只画着直角梯形、编号写在「编号」属性里（GL01b-02-13）；
- 天津百泰那种：「宽x高(编号)」写在一条字里；
- 济钢那种：表格「编号」右边那一格是一句技术要求；
- 北立面那种：加工图号（JG-BL-001）不当玻璃，落在一片玻璃轮廓里记成它的加工图号；
- 铭晶那种：「感应门固定玻璃：4块」；
- 装机那天铺出来的 dwg.yaml 里还是老的 title_pattern：当没写过。
"""
from __future__ import annotations

import ezdxf
import pytest

from bll.dwg import features, glass_no, pieces
from tests.every_row import every_row


def _dim(msp, base, p1, p2, *, angle=0):
    d = msp.add_linear_dim(base=base, p1=p1, p2=p2, angle=angle)
    d.render()
    d.dimension.dxf.actual_measurement = float(abs(p2[1] - p1[1]) if angle == 90 else abs(p2[0] - p1[0]))


def _door(msp, x, y, w, h, label, qty):
    """一片矩形玻璃，左下角开一个门夹（R80 圆弧接在轮廓上）：只靠 LINE 拼不成闭合环。"""
    r = 80.0
    msp.add_line((x + r, y), (x + w, y))
    msp.add_line((x + w, y), (x + w, y + h))
    msp.add_line((x + w, y + h), (x, y + h))
    msp.add_line((x, y + h), (x, y + r))
    msp.add_arc((x, y), r, 0, 90)
    msp.add_mtext(label).set_location((x + w / 2, y + h / 2))
    msp.add_text(qty, dxfattribs={"height": 60}).set_placement((x + w / 2, y + h / 2 - 150))
    _dim(msp, (x, y - 300), (x, y), (x + w, y))
    _dim(msp, (x - 300, y), (x, y), (x, y + h), angle=90)


def _glass_rows(path):
    from bll.formats import drawing_sheets as ds

    ones = ds._read_all([path])  # noqa: SLF001
    return {r["glass_no"]: r for r in ds._glass_rows(ones)}  # noqa: SLF001


def test_numbers_the_feature_reader_found_join_the_glass_list(tmp_path):
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    _door(msp, 0, 0, 1330, 3800, "py-1", "2块")
    _door(msp, 2000, 0, 1230, 3430, "py-7A", "1块")
    path = tmp_path / "电动门.dxf"
    doc.saveas(path)
    rows = _glass_rows(path)
    assert set(rows) == {"py-1", "py-7A"}
    assert (rows["py-1"]["width"], rows["py-1"]["height"], rows["py-1"]["qty"]) == (1330, 3800, 2)
    assert (rows["py-7A"]["width"], rows["py-7A"]["height"], rows["py-7A"]["qty"]) == (1230, 3430, 1)
    assert rows["py-1"]["method"] == "沿线拼出的轮廓 + 编号文字"


def test_a_dashed_number_written_alone_is_not_glass():
    """光秃秃一条「CC-J01」「py-1」不当编号（节点号、型材代号多半就长这样）；严格那一档的照旧认。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    for i, t in enumerate(("py-1", "CC-J01", "BL-101")):
        msp.add_text(t, dxfattribs={"height": 100}).set_placement((i * 2000.0, 0))
    px = pieces.read_pieces(doc)
    assert [p.glass_no for p in px.pieces + px.labels_only] == ["BL-101"]


def test_a_trapezoid_block_gives_its_bounding_box(tmp_path):
    doc = ezdxf.new(setup=True)
    blk = doc.blocks.new("TRAP")
    blk.add_lwpolyline([(2973, 556), (2973, -2041.3), (0, -2041.3), (0, 0)], close=True)
    blk.add_attdef("编号", (0, 0))
    doc.modelspace().add_blockref("TRAP", (0, 0)).add_auto_attribs({"编号": "GL01b-02-13"})
    px = pieces.read_pieces(doc)
    p = px.pieces[0]
    assert (p.glass_no, p.width, p.height, p.qty) == ("GL01b-02-13", 2973.0, 2597.3, 1)
    assert p.size_from == "块内轮廓的外接矩形（异形）" and p.shape == "直角梯形"
    assert any("外接矩形" in f for f in p.flags)


def test_width_x_height_with_the_number_in_one_text():
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    msp.add_text("8404x1134.09(NL-16)", dxfattribs={"height": 150}).set_placement((0, 0))
    msp.add_text("9489x685(NL-01)", dxfattribs={"height": 150}).set_placement((0, 3000))
    msp.add_text("9489x685(NL-01)", dxfattribs={"height": 150}).set_placement((0, 9000))
    msp.add_text("8404x1134(合计)", dxfattribs={"height": 150}).set_placement((0, 12000))
    px = pieces.read_pieces(doc)
    got = {p.glass_no: p for p in px.pieces}
    assert set(got) == {"NL-16", "NL-01"} and not px.labels_only
    assert (got["NL-16"].width, got["NL-16"].height, got["NL-16"].qty) == (8404.0, 1134.09, 1)
    assert got["NL-01"].qty == 2 and any("写了 2 处" in f for f in got["NL-01"].flags)
    assert got["NL-16"].method == "sized"


def test_a_sentence_right_of_a_number_label_is_not_a_number():
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    msp.add_text("编号", dxfattribs={"height": 100}).set_placement((0, 0))
    msp.add_text("3、长、宽方向加工误差为±1mm", dxfattribs={"height": 100}).set_placement((600, 0))
    msp.add_text("门窗编号", dxfattribs={"height": 100}).set_placement((0, -3000))
    msp.add_text("C1", dxfattribs={"height": 100}).set_placement((600, -3000))
    px = pieces.read_pieces(doc)
    assert [p.glass_no for p in px.pieces] == ["C1"]


def test_a_drawing_number_inside_a_pane_is_its_drawing_number_not_another_pane():
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (1500, 0), (1500, 2400), (0, 2400)], close=True)
    msp.add_text("BL-101", dxfattribs={"height": 100}).set_placement((700, 1200))
    msp.add_text("JG-BL-001", dxfattribs={"height": 100}).set_placement((700, 900))
    msp.add_text("JG-BL-002", dxfattribs={"height": 100}).set_placement((700, -800))   # 写在图形下面的
    px = pieces.read_pieces(doc)
    assert [p.glass_no for p in px.pieces + px.labels_only] == ["BL-101"]
    p = px.pieces[0]
    assert p.drawing_no == "JG-BL-001" and not any("共 2 个编号" in f for f in p.flags)


def test_name_colon_count_names_a_pane():
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    for x, name in ((0, "感应门固定玻璃：4块"), (3000, "门窗数量：1樘")):
        msp.add_lwpolyline([(x, 0), (x + 1500, 0), (x + 1500, 5659), (x, 5659)], close=True)
        msp.add_mtext(name).set_location((x + 750, 2800))
    fx = features.read_features(doc)
    named = {f.glass_no: f.qty for f in fx.figures if f.glass_no}
    assert named == {"感应门固定玻璃": 4}


def test_a_frozen_old_title_pattern_in_dwg_yaml_counts_as_unset(monkeypatch):
    from bll import config as cfg_mod

    old = features._LEGACY["title_pattern"][0]  # noqa: SLF001
    monkeypatch.setattr(cfg_mod, "load_dwg_config", lambda: {"features": {"title_pattern": old}})
    assert features.load_params()["title_pattern"] == features._DEFAULTS["title_pattern"]  # noqa: SLF001
    mine = r"^(?P<no>\S+)\s*~\s*(?P<qty>\d+)$"
    monkeypatch.setattr(cfg_mod, "load_dwg_config", lambda: {"features": {"title_pattern": mine}})
    assert features.load_params()["title_pattern"] == mine, "人改过的照用"


def test_glass_no_defaults_equal_the_template():
    from pathlib import Path

    import yaml

    tpl = yaml.safe_load((Path(__file__).resolve().parents[1] / "config" / "dwg.example.yaml").read_text(encoding="utf-8"))
    assert {k: tpl["pieces"][k] for k in glass_no.DEFAULTS} == glass_no.DEFAULTS
    assert "label_pattern" not in tpl["features"]
    assert tpl["features"]["title_pattern"] == features._DEFAULTS["title_pattern"]  # noqa: SLF001
    assert tpl["features"]["title_stop_words"] == features._DEFAULTS["title_stop_words"]  # noqa: SLF001


@every_row("text,strong,outline,form", [
    ("BL-101", True, True, True), ("py-1", False, True, True), ("GL01b-02-13", False, True, True),
    ("C1", False, False, True), ("CC-J01", False, False, False), ("JG-BL-001", False, False, False),
])
def test_the_three_tiers(text, strong, outline, form):
    r = glass_no.Rules()
    assert (r.strong(text), r.in_outline(text), r.in_form(text)) == (strong, outline, form)
