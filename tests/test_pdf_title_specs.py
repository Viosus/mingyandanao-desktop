# -*- coding: utf-8 -*-
"""矢量图纸 PDF 上「编号写成一行标题」的那种（2026-10-28 比对组组3 西安miumiu）：每页左上角写
「FX-39:2447*3334*15mm=1件」，编号不在轮廓里；尺寸标注是文字层里的数；第 3 页标题下面紧接一行没有编号的
「926*3332*15mm=2件」（同一个编号 FX-40 下的另一种尺寸，就是客户说不做的「开缺口的两块」，员工合同删了这两块）。
原先这份一片都没认出来（编号不像编号、不在轮廓里）。现在标题拆成编号、两边尺寸、块数，按长宽比找图上那一圈：
宽高照图上的横竖摆、形状照那一圈判。真样本在客户的数据盘上、不进仓库，这里用 reportlab 现画一份同样画法的。

同一个编号下几片（FX-40 两种尺寸）：填表那一步按这一行的高宽挑最近的那一片（原先只取第一片，926 那一行对到 439 上）；
「有一片异形就每片都标形状」只看这一单对上了的那几片（图上别的示例片是异形不算）。
"""
from __future__ import annotations

from pathlib import Path

from bll.dwg import features, pdf_figures as pf
from bll.formats.ai_form import FormResult, _apply_drawing_features
from bll.formats.content import Content

K = 1.0 / 7.05          # 1 mm 画成多少 pt（真图约 7.05 mm / pt）


def _page(c, title: str, pieces: list, extra: str = "") -> None:
    """一页：左上角标题（拆成几个对象，像真图那样）、每片一个矩形（`notch` 的那片右下角开一个缺口）。"""
    c.setFont("STSong-Light", 12)
    c.drawString(117, 745, title)
    if extra:
        # 第二行拆成三个对象：「926*333」「2」「*15mm=2件」——拼的时候要按横坐标接
        parts = [extra[:7], extra[7:8], extra[8:]]
        x = 117.0
        for s in parts:
            c.drawString(x, 719, s)
            x += c.stringWidth(s, "STSong-Light", 12) + 1.5
    for x, w_mm, h_mm, notch in pieces:
        w, h = w_mm * K, h_mm * K
        y = 110.0
        if not notch:
            c.rect(x, y, w, h, stroke=1, fill=0)
            continue
        n = 0.25 * w
        p = c.beginPath()
        p.moveTo(x, y)
        p.lineTo(x + w - n, y)
        p.lineTo(x + w - n, y + n)
        p.lineTo(x + w, y + n)
        p.lineTo(x + w, y + h)
        p.lineTo(x, y + h)
        p.close()
        c.drawPath(p, stroke=1, fill=0)
        # 侧视图（15 mm 厚的一条）：太窄，不当一片
        c.rect(x, y + h + 60, w, 15 * K, stroke=1, fill=0)
    c.showPage()


def _drawing(path: Path) -> None:
    from reportlab.lib.pagesizes import A3, landscape
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen import canvas

    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    c = canvas.Canvas(str(path), pagesize=landscape(A3))
    c.setLineWidth(0.3)
    _page(c, "FX-39:2447*3334*15mm=1件", [(333, 2447, 3334, False)])
    _page(c, "FX-40:439*3334*15mm=2件", [(251, 439, 3334, False), (683, 926, 3332, True)],
          extra="926*3332*15mm=2件")
    c.save()


def test_title_specs_give_number_size_orientation_and_shape(tmp_path):
    path = tmp_path / "图纸.pdf"
    _drawing(path)
    fx = pf.read_pdf_figures(path)
    got = [(f.glass_no, f.qty, f.width, f.height, f.shape) for f in fx.figures]
    assert got == [("FX-39", 1, 2447.0, 3334.0, "矩形"), ("FX-40", 2, 439.0, 3334.0, "矩形"),
                   ("FX-40", 2, 926.0, 3332.0, "异形")]
    assert fx.dims_unread == 0
    assert "异形 1 片" in fx.note


def test_text_fragments_on_one_line_are_joined_left_to_right(tmp_path):
    path = tmp_path / "图纸.pdf"
    _drawing(path)
    pages, _total, _why = pf._read_pages(path, 20, 60000)  # noqa: SLF001
    lines = [s for s, _b in pf._text_lines(pages[1].texts)]  # noqa: SLF001
    assert "FX-40:439*3334*15mm=2件" in lines and "926*3332*15mm=2件" in lines


def test_a_spec_line_without_a_number_needs_a_numbered_title_right_above():
    import re

    label_re = re.compile(str(features.load_params()["label_pattern"]))
    t = pf._Text  # noqa: SLF001
    alone = [t("926*3332*15mm=2件", (117.0, 717.0, 260.0, 731.0), 0.0)]
    assert pf._specs(alone, label_re) == []  # noqa: SLF001
    bad_no = [t("合计:2447*3334*15mm=1件", (117.0, 743.0, 300.0, 757.0), 0.0)]
    assert pf._specs(bad_no, label_re) == []  # noqa: SLF001


def _content(figs):
    return Content(text="", features=features.FeatureIndex(figures=figs, counted=False))


def test_two_pieces_under_one_number_are_matched_by_size():
    figs = [features.Figure(glass_no="FX-40", qty=2, width=439.0, height=3334.0, shape="矩形"),
            features.Figure(glass_no="FX-40", qty=2, width=926.0, height=3332.0, shape="异形")]
    obj = {"items": [{"glass_no": "FX-40", "qty": 2, "height_mm": 3332, "width_mm": 926},
                     {"glass_no": "FX-40", "qty": 2, "height_mm": 3334, "width_mm": 439}]}
    _apply_drawing_features(FormResult(), obj, _content(figs))
    assert [r["glass_no"] for r in obj["items"]] == ["FX-40；异形", "FX-40；矩形"]


def test_shape_marks_only_count_the_pieces_of_this_order():
    """图上画着别的单的示例片（异形），这一单对上的全是矩形：一片都不标（组8 那张副框粘接图）。"""
    figs = [features.Figure(glass_no="T-BL-01", qty=1, width=1314.0, height=2614.0, shape="异形"),
            features.Figure(glass_no="T-BL-13", qty=2, width=1663.0, height=5719.0, shape="矩形")]
    obj = {"items": [{"glass_no": "T-BL-13", "qty": 2, "height_mm": 5719, "width_mm": 1663}]}
    _apply_drawing_features(FormResult(), obj, _content(figs))
    assert obj["items"][0]["glass_no"] == "T-BL-13"


def test_the_notched_piece_lists_its_widths_and_heights_and_the_rectangles_do_not(tmp_path):
    """宽1、宽2…、高1、高2…（2026-11-24）：开缺口的那块（926×3332，这份合成图的缺口是宽的四分之一见方）上沿整条 926、
    下沿短一截，左边整条 3332、右边短一截；按比例量、取整到毫米。矩形那几片不分。"""
    import pytest

    path = tmp_path / "图纸.pdf"
    _drawing(path)
    fx = pf.read_pdf_figures(path)
    odd = [f for f in fx.figures if f.shape == "异形"]
    assert len(odd) == 1
    w, h = features.side_lists(odd[0])
    assert w[0] == 926 and w[1] == pytest.approx(926 * 0.75, abs=1.0)
    assert h[0] == 3332 and h[1] == pytest.approx(3332 - 926 * 0.25, abs=1.0)
    assert all(f.box_widths == [] and f.box_heights == [] for f in fx.figures if f.shape == "矩形")
    with features.listing_sides():
        lines = fx.digest_lines()
    assert any(line.startswith("FX-40 |") and "926 / " in line for line in lines)
