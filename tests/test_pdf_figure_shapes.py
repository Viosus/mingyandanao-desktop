# -*- coding: utf-8 -*-
"""矢量图纸 PDF 上每一片具体是什么形、弧边的半径弧长（`bll/dwg/pdf_figures.py`，2026-11-16）。

原先 PDF 那条路只判「矩形 / 异形」。PDF 里的弧边是贝塞尔曲线：落在一段圆弧上的认回半径（`shapes.fit_arc`），
定了比例的尺寸按比例量、取整到毫米；文字层里写成字的「R1000」读成那一片的半径、不再当编号；
认得出数、又和那一片某条弧边量出来的长对得上的弧长标注才收。
样本用 reportlab 现画（1 pt = 10 mm，尺寸数字写在文字层里，不用模型）。
"""
from __future__ import annotations

import math
from pathlib import Path

import pytest

from bll.dwg import features, pdf_figures as pf

SCALE = 10.0


def _canvas(path: Path):
    from reportlab.lib.pagesizes import A3, landscape
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=landscape(A3))
    c.setLineWidth(0.3)
    c.setFont("Helvetica", 10)
    return c


def _hdim(c, x0: float, x1: float, y: float, text: str) -> None:
    """横向标注：一条尺寸线，数写在文字层里、贴在线下面。"""
    c.line(x0, y, x1, y)
    c.drawCentredString((x0 + x1) / 2.0, y - 9, text)


def _vdim(c, x: float, y0: float, y1: float, text: str) -> None:
    """竖向标注：一条尺寸线，数竖着写在线左边（从下往上读）。"""
    c.line(x, y0, x, y1)
    c.saveState()
    c.translate(x - 3, (y0 + y1) / 2.0)
    c.rotate(90)
    c.drawCentredString(0, 0, text)
    c.restoreState()


def _rect(c, x: float, y: float, w: float, h: float, label: str, *, dims: bool = True) -> None:
    for a, b in (((x, y), (x + w, y)), ((x + w, y), (x + w, y + h)), ((x + w, y + h), (x, y + h)), ((x, y + h), (x, y))):
        c.line(a[0], a[1], b[0], b[1])
    c.drawString(x + w / 2.0 - 8, y + h / 2.0, label)
    if dims:
        _hdim(c, x, x + w, y - 20, str(int(round(w * SCALE))))
        _vdim(c, x - 20, y, y + h, str(int(round(h * SCALE))))


def _arch(c, x: float, y: float, *, label: str = "A-1", note: str = "", arc_len: str = "") -> None:
    """拱形：宽 120、两条直边高 150、顶上一道半径 100 的圆弧（弦 120、拱高 20、弧长 128.7）。直边一个对象、圆弧另一个对象。"""
    w, h, r = 120.0, 150.0, 100.0
    p = c.beginPath()
    p.moveTo(x, y + h)
    p.lineTo(x, y)
    p.lineTo(x + w, y)
    p.lineTo(x + w, y + h)
    c.drawPath(p, stroke=1, fill=0)
    cx, cy = x + w / 2.0, y + h - 80.0
    start = math.degrees(math.atan2(80.0, 60.0))
    p = c.beginPath()
    p.arc(cx - r, cy - r, cx + r, cy + r, startAng=start, extent=180.0 - 2.0 * start)
    c.drawPath(p, stroke=1, fill=0)
    c.drawString(x + w / 2.0 - 8, y + 70, label)
    _hdim(c, x, x + w, y - 20, "1200")
    _vdim(c, x - 20, y, y + h, "1500")
    if note:
        c.drawString(x + w / 2.0 - 12, y + h - 12, note)
    if arc_len:
        # 弧长标注：尺寸线是和弧顶同心的一道弧（半径 112），数写在它上面
        p = c.beginPath()
        p.arc(cx - 112, cy - 112, cx + 112, cy + 112, startAng=start, extent=180.0 - 2.0 * start)
        c.drawPath(p, stroke=1, fill=0)
        c.drawCentredString(cx, cy + 112 + 3, arc_len)


def _by_no(fx):
    return {f.glass_no: f for f in fx.figures}


def _boom(*_a, **_k):
    raise AssertionError("尺寸都在文字层里，不许叫模型")


def _read(path: Path):
    return pf.read_pdf_figures(path, read_dims=True, reader=_boom, strong_reader=_boom)


def test_an_arch_on_a_pdf_reports_its_radius_rise_and_arc_length(tmp_path):
    p = tmp_path / "拱形.pdf"
    c = _canvas(p)
    _arch(c, 100, 200)
    _rect(c, 320, 200, 100, 180, "N-1")
    c.save()
    fx = _read(p)
    a = _by_no(fx)["A-1"]
    assert (a.shape, a.kind) == ("异形", "拱形")
    assert a.shape_text == "宽 1200、直边高 1500、总高 1700、弧半径 1000、拱高 200、弧长 1287"
    assert (a.width, a.height) == (1200, 1500)          # 宽高照旧取标注；总高在「具体形状与尺寸」里
    n = _by_no(fx)["N-1"]
    assert (n.shape, n.kind, n.shape_text) == ("矩形", "矩形", "") and not n.shape_cell
    assert "拱形 1 片" in fx.note


def test_circle_and_ellipse_panes_on_a_pdf(tmp_path):
    p = tmp_path / "圆与椭圆.pdf"
    c = _canvas(p)
    _rect(c, 80, 200, 100, 180, "N-1")
    _rect(c, 240, 200, 120, 150, "N-2")
    c.circle(480, 300, 50, stroke=1, fill=0)
    c.drawString(472, 297, "C-1")
    c.ellipse(600, 250, 760, 350, stroke=1, fill=0)
    c.drawString(672, 297, "E-1")
    c.save()
    got = _by_no(_read(p))
    assert (got["C-1"].shape, got["C-1"].kind, got["C-1"].shape_text) == ("异形", "圆形", "直径 1000、半径 500")
    assert (got["C-1"].width, got["C-1"].height) == (1000, 1000)
    assert (got["E-1"].kind, got["E-1"].shape_text) == ("椭圆形", "长轴 1600、短轴 1000")


def test_without_a_scale_the_pdf_still_says_what_shape_but_gives_no_numbers(tmp_path):
    p = tmp_path / "没标尺寸.pdf"
    c = _canvas(p)
    c.circle(300, 300, 50, stroke=1, fill=0)
    c.drawString(292, 297, "C-1")
    _rect(c, 450, 200, 100, 180, "N-1", dims=False)
    c.save()
    got = _by_no(pf.read_pdf_figures(p, read_dims=False))
    assert got["C-1"].kind == "圆形" and got["C-1"].shape_text == "" and got["C-1"].width is None
    assert got["N-1"].kind == "矩形"


def test_r_text_on_a_pdf_is_a_radius_not_a_glass_number(tmp_path):
    p = tmp_path / "写成字的半径.pdf"
    c = _canvas(p)
    _arch(c, 100, 200, note="R1000")
    _rect(c, 320, 200, 100, 180, "N-1")
    c.drawString(700, 700, "R2500")                 # 离哪一片都远
    c.save()
    fx = _read(p)
    assert set(_by_no(fx)) == {"A-1", "N-1"}, "「R1000」「R2500」长得像编号，原先各被认成一片只有编号的玻璃"
    assert _by_no(fx)["A-1"].curve_dims == ["R1000"]
    assert [t for _space, _pos, t in fx.loose_dims] == ["R2500"]
    lines = fx.digest_lines()
    assert features.CURVE_COLUMN in lines[1] and any(s.startswith(features.LOOSE_TITLE) for s in lines)
    assert "R2500" in lines[-1]


def test_an_arc_length_mark_is_kept_only_when_it_agrees_with_the_measured_arc(tmp_path):
    for said, want in (("1287", ["弧长 1287"]), ("1387", [])):
        p = tmp_path / f"弧长{said}.pdf"
        c = _canvas(p)
        _arch(c, 100, 200, arc_len=said)
        _rect(c, 320, 200, 100, 180, "N-1")
        c.save()
        a = _by_no(_read(p))["A-1"]
        assert a.curve_dims == want, (said, a.curve_dims)
        assert (a.width, a.height) == (1200, 1500)      # 弧长标注不当宽


def test_the_pdf_digest_keeps_its_old_columns_when_there_is_nothing_to_add(tmp_path):
    p = tmp_path / "全是矩形.pdf"
    c = _canvas(p)
    _rect(c, 80, 200, 100, 180, "N-1")
    _rect(c, 240, 200, 120, 150, "N-2")
    c.save()
    lines = _read(p).digest_lines()
    assert lines[1] == "玻璃编号 | 数量 | 高 | 宽 | 形状 | 要注意的"
    assert features.SHAPE_COLUMN not in lines[0] and "约数" not in lines[0]
