# -*- coding: utf-8 -*-
"""矢量图纸 PDF 上的每一片玻璃（`bll/dwg/pdf_figures.py`，2026-10-28 比对组组9）。

真实样本（「长沙大板玻璃-1/2.pdf」，CAD 打出来的玻璃大样图）在客户的数据盘上、不进仓库，这里用 reportlab 现画一份同样画法的：
- 一片的轮廓拆成好几个对象（三条直边一个对象、圆弧顶另一个对象 / 四条边各一个对象），靠端点相接才拼得起来；
- 编号（「B-1」）、块数（「1」「块」两个对象）在文字层；
- 尺寸数字是**线条描出来的**（七段数码管那样一笔笔画，一个数字一个路径对象），尺寸线两头斜杠、两条尺寸界线；
  竖着的标注字在尺寸线左边（从下往上读）或右边（从上往下读）；弧长标注的尺寸线是曲线。
认数字那一步打桩（不打真模型）：桩按裁下来那一块的位置认出它是哪一条标注、交回那个数，也能故意交错。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from bll.dwg import features, pdf_figures as pf
from tests.every_row import every_row

# 一个数字：七段（a 上、b 右上、c 右下、d 下、e 左下、f 左上、g 中）
_SEGS = {"0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc", "5": "afgcd", "6": "afgedc",
         "7": "abc", "8": "abcdefg", "9": "abcdfg"}
GW, GH, GAP = 5.0, 10.0, 2.0          # 一个字宽、高、字与字的空隙（pt）
SCALE = 10.0                          # 1 pt = 10 mm


def _seg_lines(seg: str):
    w, h = GW, GH
    return {"a": ((0, h), (w, h)), "b": ((w, h), (w, h / 2)), "c": ((w, h / 2), (w, 0)), "d": ((0, 0), (w, 0)),
            "e": ((0, 0), (0, h / 2)), "f": ((0, h / 2), (0, h)), "g": ((0, h / 2), (w, h / 2))}[seg]


class _Sheet:
    """画图的帮手：记下每条标注数字的中心与值（桩按位置认）。"""

    def __init__(self, path: Path):
        from reportlab.lib.pagesizes import A3, landscape
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        from reportlab.pdfgen import canvas

        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        self.c = canvas.Canvas(str(path), pagesize=landscape(A3))
        self.c.setLineWidth(0.3)
        self.numbers: list[tuple[tuple[float, float], str]] = []

    def number(self, x: float, y: float, text: str, *, how: str = "h") -> None:
        """在 (x, y) 起笔描一个数。how：h 横着从左往右；vl 竖着从下往上（字头朝左）；vr 竖着从上往下（字头朝右）。"""
        def place(u: float, v: float):
            if how == "h":
                return x + u, y + v
            if how == "vl":
                return x - v, y + u
            return x + v, y - u

        for k, ch in enumerate(text):
            ox = k * (GW + GAP)
            p = self.c.beginPath()
            for seg in _SEGS[ch]:
                (u0, v0), (u1, v1) = _seg_lines(seg)
                p.moveTo(*place(ox + u0, v0))
                p.lineTo(*place(ox + u1, v1))
            self.c.drawPath(p, stroke=1, fill=0)
        length = len(text) * GW + (len(text) - 1) * GAP
        c0, c1 = place(0, 0), place(length, GH)
        self.numbers.append((((c0[0] + c1[0]) / 2, (c0[1] + c1[1]) / 2), text))

    def line(self, a, b) -> None:
        self.c.line(a[0], a[1], b[0], b[1])

    def dim(self, a, b, offset: float, text: str, *, side: str = "out") -> None:
        """线性标注：a、b 是要量的两点（横的或竖的），尺寸线偏出去 `offset`，两头斜杠、两条界线，数字描在线旁边。
        side：数字在尺寸线离物体远的那一边（out）还是近的那一边（in）。"""
        horizontal = abs(a[1] - b[1]) < 1e-6
        length = len(text) * GW + (len(text) - 1) * GAP
        if horizontal:
            y = a[1] + offset
            x0, x1 = sorted((a[0], b[0]))
            self.line((x0, y), (x1, y))
            for x in (x0, x1):
                self.line((x, a[1] + (2 if offset > 0 else -2)), (x, y + (3 if offset > 0 else -3)))
                self.line((x - 2, y - 2), (x + 2, y + 2))
            up = (offset > 0) == (side == "out")
            ty = y + 2 if up else y - 2 - GH
            self.number((x0 + x1) / 2 - length / 2, ty, text, how="h")
        else:
            x = a[0] + offset
            y0, y1 = sorted((a[1], b[1]))
            self.line((x, y0), (x, y1))
            for y in (y0, y1):
                self.line((a[0] + (2 if offset > 0 else -2), y), (x + (3 if offset > 0 else -3), y))
                self.line((x - 2, y - 2), (x + 2, y + 2))
            left = (offset < 0) == (side == "out")
            if left:          # 字在尺寸线左边，从下往上读
                self.number(x - 2, (y0 + y1) / 2 - length / 2, text, how="vl")
            else:             # 字在尺寸线右边，从上往下读
                self.number(x + 2, (y0 + y1) / 2 + length / 2, text, how="vr")

    def text(self, x: float, y: float, s: str, *, cjk: bool = False, size: float = 12) -> None:
        self.c.setFont("STSong-Light" if cjk else "Helvetica", size)
        self.c.drawString(x, y, s)

    def save(self) -> None:
        self.c.showPage()
        self.c.save()


def _drawing(path: Path, *, text_dims: bool = False) -> _Sheet:
    """N-1：矩形 143×507（= 1430×5070），四条边各一个对象，2 块；B-1：左边高 689、右边高 681.6、宽 128.3、
    顶上一道圆弧（异形），直边一个对象、圆弧一个对象，1 块，另有一条弧长标注 738 与上面一条局部标注 55。
    N-2：矩形 108×201.8（= 1080×2018），3 块。"""
    sh = _Sheet(path)
    c = sh.c
    # N-1
    x, y, w, h = 100.0, 120.0, 143.0, 507.0
    for a, b in (((x, y), (x + w, y)), ((x + w, y), (x + w, y + h)), ((x + w, y + h), (x, y + h)), ((x, y + h), (x, y))):
        sh.line(a, b)
    sh.text(x + 55, y + 260, "N-1")
    sh.text(x + 60, y + 240, "2")
    sh.text(x + 68, y + 240, "块", cjk=True)
    if text_dims:
        c.setFont("Helvetica", 10)
        c.drawCentredString(x + w / 2, y - 30, "1430")
        c.saveState()
        c.translate(x - 24, y + h / 2)
        c.rotate(90)
        c.drawCentredString(0, 0, "5070")
        c.restoreState()
        sh.line((x, y - 22), (x + w, y - 22))
        sh.line((x - 22, y), (x - 22, y + h))
    else:
        sh.dim((x, y), (x + w, y), -22, "1430")
        sh.dim((x, y), (x, y + h), -22, "5070")
    # B-1：直边（左、下、右）一个对象，圆弧顶另一个对象
    bx, by, bw = 330.0, 120.0, 128.3
    hl, hr = 689.0, 681.6
    p = c.beginPath()
    p.moveTo(bx, by + hl)
    p.lineTo(bx, by)
    p.lineTo(bx + bw, by)
    p.lineTo(bx + bw, by + hr)
    c.drawPath(p, stroke=1, fill=0)
    p = c.beginPath()
    p.moveTo(bx, by + hl)
    p.curveTo(bx + 40, by + hl + 4, bx + 90, by + hl + 2, bx + bw, by + hr)
    c.drawPath(p, stroke=1, fill=0)
    sh.text(bx + 50, by + 340, "B-1")
    sh.text(bx + 55, by + 320, "1")
    sh.text(bx + 63, by + 320, "块", cjk=True)
    if not text_dims:
        sh.dim((bx, by), (bx + bw, by), -22, "1283")
        sh.dim((bx, by), (bx, by + hl), -22, "6890")                  # 左边：字在线左边，从下往上读
        sh.dim((bx + bw, by), (bx + bw, by + hr), 22, "6816", side="in")   # 右边：字在线左边（靠物体那边）
        sh.dim((bx, by + hl), (bx + 55, by + hl), 30, "550")          # 顶上一截局部标注
        # 弧长标注：尺寸线是一道曲线，数字描在它上面
        p = c.beginPath()
        p.moveTo(bx + 55, by + hl + 22)
        p.curveTo(bx + 75, by + hl + 25, bx + 100, by + hl + 23, bx + bw, by + hr + 22)
        c.drawPath(p, stroke=1, fill=0)
        sh.number(bx + 80, by + hl + 26, "738", how="h")
    # N-2
    nx, ny, nw, nh = 560.0, 120.0, 108.0, 201.8
    p = c.beginPath()
    p.rect(nx, ny, nw, nh)
    c.drawPath(p, stroke=1, fill=0)
    sh.text(nx + 40, ny + 110, "N-2")
    sh.text(nx + 45, ny + 90, "3")
    sh.text(nx + 53, ny + 90, "块", cjk=True)
    if text_dims:
        c.setFont("Helvetica", 10)
        c.drawCentredString(nx + nw / 2, ny - 30, "1080")
        c.saveState()
        c.translate(nx + nw + 30, ny + nh / 2)
        c.rotate(-90)
        c.drawCentredString(0, 0, "2018")
        c.restoreState()
        sh.line((nx, ny - 22), (nx + nw, ny - 22))
        sh.line((nx + nw + 22, ny), (nx + nw + 22, ny + nh))
    else:
        sh.dim((nx, ny), (nx + nw, ny), -22, "1080")
        sh.dim((nx + nw, ny), (nx + nw, ny + nh), 22, "2018")         # 右边：字在线右边，从上往下读
    sh.save()
    return sh


class _Reader:
    """认字的桩：按裁下来那一块的位置认出是哪一条标注，交回它的数（`wrong` 里的那几条第一次交错的数）。"""

    def __init__(self, sheet: _Sheet, wrong: dict | None = None, wrong_again: dict | None = None):
        self.sheet = sheet
        self.wrong = dict(wrong or {})
        self.wrong_again = dict(wrong_again or {})
        self.calls = 0
        self.seen: list = []

    def __call__(self, crops, should_stop=None, batch=30):
        self.calls += 1
        out = {}
        for i, (box, turn) in enumerate(crops):
            cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
            (_c, text) = min(self.sheet.numbers, key=lambda n: (n[0][0] - cx) ** 2 + (n[0][1] - cy) ** 2)
            self.seen.append((text, turn))
            if self.calls == 1 and text in self.wrong:
                out[i] = self.wrong[text]
            elif self.calls > 1 and text in self.wrong_again:
                out[i] = self.wrong_again[text]
            else:
                out[i] = text
        return out, ""


@pytest.fixture
def stub_crop(monkeypatch):
    """裁图换成交回 (外框, 转几度)，桩按外框认。"""
    monkeypatch.setattr(pf, "_crop", lambda path, page_no, size, box, g, turn, params: (box, turn))


def _by_no(fx):
    return {f.glass_no: f for f in fx.figures}


def test_outlines_shapes_labels_and_counts_without_the_model(tmp_path):
    p = tmp_path / "大样.pdf"
    _drawing(p)

    def boom(*_a, **_k):
        raise AssertionError("不认数字时不许叫模型")

    fx = pf.read_pdf_figures(p, read_dims=False, reader=boom, strong_reader=boom)
    got = _by_no(fx)
    assert set(got) == {"N-1", "B-1", "N-2"}
    assert (got["N-1"].shape, got["N-1"].qty) == ("矩形", 2)
    assert (got["B-1"].shape, got["B-1"].qty) == ("异形", 1)
    assert (got["N-2"].shape, got["N-2"].qty) == ("矩形", 3)
    assert all(f.width is None and f.height is None for f in fx.figures)   # 尺寸数字是描出来的，没认就没有
    assert fx.counted is False


def test_dims_are_read_checked_against_the_scale_and_hung_on_their_piece(tmp_path, stub_crop):
    p = tmp_path / "大样.pdf"
    sheet = _drawing(p)
    reader = _Reader(sheet)
    fx = pf.read_pdf_figures(p, read_dims=True, reader=reader, strong_reader=reader)
    got = _by_no(fx)
    assert (got["N-1"].height, got["N-1"].width) == (5070, 1430)
    # 高取竖向标注里大的那个（左 6890、右 6816），宽取底边（顶上那截 550 是局部的），弧长 738 不算
    assert (got["B-1"].height, got["B-1"].width) == (6890, 1283)
    assert (got["N-2"].height, got["N-2"].width) == (2018, 1080)
    assert all(not f.flags for f in fx.figures), [f.flags for f in fx.figures]
    asked = {t for t, _turn in reader.seen}
    assert "738" not in asked                       # 弧长标注不问模型
    assert reader.calls == 1                        # 全对得上，不再认第二遍


def test_crops_are_turned_upright_by_which_side_of_the_line_the_number_sits(tmp_path, stub_crop):
    p = tmp_path / "大样.pdf"
    sheet = _drawing(p)
    reader = _Reader(sheet)
    pf.read_pdf_figures(p, read_dims=True, reader=reader, strong_reader=reader)
    turns = dict(reader.seen)
    assert turns["1430"] == 0 and turns["1283"] == 0
    assert turns["5070"] == 90 and turns["6890"] == 90 and turns["6816"] == 90      # 字头朝左：顺时针转 90
    assert turns["2018"] == 270                                                      # 字头朝右：顺时针转 270


def test_a_misread_number_is_read_again_turned_over(tmp_path, stub_crop):
    """B-2 那种倒着认的（6803 认成 6089）：对不上比例，转 180° 换强一档再认，认对了就用。"""
    p = tmp_path / "大样.pdf"
    sheet = _drawing(p)
    reader = _Reader(sheet, wrong={"6890": "6089"})
    fx = pf.read_pdf_figures(p, read_dims=True, reader=reader, strong_reader=reader)
    assert _by_no(fx)["B-1"].height == 6890
    assert reader.calls == 2
    assert not _by_no(fx)["B-1"].flags


def test_two_different_misreads_fall_back_to_the_measured_length_and_say_so(tmp_path, stub_crop):
    p = tmp_path / "大样.pdf"
    sheet = _drawing(p)
    reader = _Reader(sheet, wrong={"6890": "6089"}, wrong_again={"6890": "8890"})
    fx = pf.read_pdf_figures(p, read_dims=True, reader=reader, strong_reader=reader)
    b1 = _by_no(fx)["B-1"]
    assert b1.height == 6890
    assert any("按图上的比例量的" in s for s in b1.flags)


def test_the_same_misread_twice_is_taken_as_an_overridden_dimension(tmp_path, stub_crop):
    """两回认的一样、跟比例对不上：图上那个数是人改过的标注（电动门 py-8A 画 3590、标 3553 那种），按标注。"""
    p = tmp_path / "大样.pdf"
    sheet = _drawing(p)
    reader = _Reader(sheet, wrong={"6890": "6880"}, wrong_again={"6890": "6880"})
    fx = pf.read_pdf_figures(p, read_dims=True, reader=reader, strong_reader=reader)
    b1 = _by_no(fx)["B-1"]
    assert b1.height == 6880
    assert any("按标注" in s for s in b1.flags)


def test_no_agreed_scale_means_no_sizes_at_all(tmp_path, stub_crop):
    p = tmp_path / "大样.pdf"
    sheet = _drawing(p)
    junk = {"1430": "17", "5070": "93", "1283": "4410", "6890": "205", "6816": "71", "1080": "3", "2018": "880",
            "550": "6"}
    reader = _Reader(sheet, wrong=junk, wrong_again=junk)
    fx = pf.read_pdf_figures(p, read_dims=True, reader=reader, strong_reader=reader)
    assert all(f.width is None and f.height is None for f in fx.figures)
    assert any("定不出比例" in s for s in fx.flags)


def test_dimension_numbers_on_the_text_layer_are_used_without_the_model(tmp_path):
    p = tmp_path / "文字标注.pdf"
    _drawing(p, text_dims=True)

    def boom(*_a, **_k):
        raise AssertionError("文字层里本来就是数，不许叫模型")

    fx = pf.read_pdf_figures(p, read_dims=False, reader=boom, strong_reader=boom)
    got = _by_no(fx)
    assert (got["N-1"].height, got["N-1"].width) == (5070, 1430)
    assert (got["N-2"].height, got["N-2"].width) == (2018, 1080)
    # B-1 图上没有标注：按定下来的比例量它最长的竖边、横边，说一句
    assert (got["B-1"].height, got["B-1"].width) == (6890, 1283)
    assert any("按图上的比例量的" in s for s in got["B-1"].flags)


def test_two_text_dims_cannot_settle_a_scale(tmp_path):
    """对得上同一个比例的不到 `min_agree` 条：一个尺寸都不用，说出来。"""
    p = tmp_path / "文字标注.pdf"
    _drawing(p, text_dims=True)
    fx = pf.read_pdf_figures(p, read_dims=False, params={"min_agree": 5})
    assert all(f.height is None for f in fx.figures)
    assert any("定不出比例" in s for s in fx.flags)


def test_the_readings_are_kept_and_not_asked_again(tmp_path, stub_crop):
    p = tmp_path / "大样.pdf"
    sheet = _drawing(p)
    first = _Reader(sheet)
    pf.read_pdf_figures(p, read_dims=True, reader=first, strong_reader=first)
    assert first.calls == 1

    def boom(*_a, **_k):
        raise AssertionError("同一份文件认过的数存着，不许再问")

    fx = pf.read_pdf_figures(p, read_dims=True, reader=boom, strong_reader=boom)
    assert _by_no(fx)["N-1"].height == 5070


def test_the_real_crop_renders_the_number_bigger_and_upright(tmp_path):
    p = tmp_path / "大样.pdf"
    sheet = _drawing(p)
    pages, _total, why = pf._read_pages(p, 1, 60000)
    assert not why
    (cx, cy), text = next(n for n in sheet.numbers if n[1] == "5070")
    length = 4 * GW + 3 * GAP
    box = (cx - GH / 2, cy - length / 2, cx + GH / 2, cy + length / 2)
    img = pf._crop(p, 1, pages[0].size, box, GH, 90, pf.load_params())
    assert img.width > img.height                 # 竖着写的转正之后是横的
    assert img.height >= 44                       # 一个字放到 glyph_px 那么高
    gray = img.convert("L")
    assert gray.getextrema()[0] < 128             # 裁到了字


def test_digest_lines_list_height_width_and_shape_without_hole_columns(tmp_path, stub_crop):
    p = tmp_path / "大样.pdf"
    sheet = _drawing(p)
    reader = _Reader(sheet)
    fx = pf.read_pdf_figures(p, read_dims=True, reader=reader, strong_reader=reader)
    lines = fx.digest_lines()
    assert lines[0].startswith(features.OUTLINE_TITLE)
    # 2026-11-16：有一片认出了具体的形状就多两列（B-1 顶上那道是随手拉的曲线、不是圆弧，照「带曲线边」说、只列直边，不报假半径）
    assert f"玻璃编号 | 数量 | 高 | 宽 | 形状 | {features.SHAPE_COLUMN} | {features.CURVE_COLUMN} | 要注意的" in lines
    assert "B-1 | 1 | 6890 | 1283 | 异形 | 异形（带曲线边）：直边 6890 / 1283 / 6816 | - | -" in lines
    assert "N-1 | 2 | 5070 | 1430 | 矩形 | - | - | -" in lines
    assert not any("孔" in line for line in lines)        # 孔与门夹没数，不摆那几列


def test_the_pdf_reader_fills_the_content_and_its_features(tmp_path, stub_crop, monkeypatch):
    from bll.formats import content as content_mod

    p = tmp_path / "大样.pdf"
    sheet = _drawing(p)
    reader = _Reader(sheet)
    real = pf.read_pdf_figures
    monkeypatch.setattr(pf, "read_pdf_figures",
                        lambda path, **kw: real(path, **{**kw, "reader": reader, "strong_reader": reader}))
    out = content_mod.Content(path=str(p), kind="pdf_vector", text="【第 1 页】\nN-1 B-1 N-2")
    content_mod._read_pdf_figures(p, out, content_mod._cfg(), drawing_dims=True)
    assert out.features is not None and len(out.features.figures) == 3
    assert out.text.startswith(features.OUTLINE_TITLE)
    assert out.text.rstrip().endswith("N-1 B-1 N-2")


@every_row("cells", [False, True], ids=["整条线", "一格一格"])
def test_numbers_in_table_cells_are_not_glass_outlines(tmp_path, cells):
    """画满表格线的料单被判成矢量图纸：「BL-101」写在表格的格子里，四周挨着的格子没写编号——那不是一片玻璃，整个不出。
    表格线整条画过去的拼不成格子（一个编号都没有轮廓，这一页不当大样图）；一格一格画矩形的拼得成，由表格那道闸拦下、说一句。"""
    from reportlab.lib.pagesizes import A3, landscape
    from reportlab.pdfgen import canvas

    p = tmp_path / "料单表格.pdf"
    c = canvas.Canvas(str(p), pagesize=landscape(A3))
    x0, y0, cw, rh = 80.0, 600.0, 90.0, 24.0
    rows = [("BL-101", "2", "1430", "5070"), ("BL-102", "1", "1080", "2018"), ("BL-103", "3", "1580", "2018")]
    if cells:
        for r in range(len(rows)):
            for k in range(4):
                c.rect(x0 + k * cw, y0 - (r + 1) * rh, cw, rh, stroke=1, fill=0)
    else:
        for r in range(len(rows) + 1):
            c.line(x0, y0 - r * rh, x0 + 4 * cw, y0 - r * rh)
        for k in range(5):
            c.line(x0 + k * cw, y0, x0 + k * cw, y0 - len(rows) * rh)
    c.setFont("Helvetica", 10)
    for r, row in enumerate(rows):
        for k, cell in enumerate(row):
            c.drawString(x0 + k * cw + 8, y0 - (r + 1) * rh + 8, cell)
    c.showPage()
    c.save()
    fx = pf.read_pdf_figures(p, read_dims=False)
    assert fx.figures == []
    if cells:
        assert any("表格的格子里" in s for s in fx.flags)


# ---------------------------------------------------------------- 填表那一步

def _fake_content(figs):
    from bll.formats.content import Content

    fx = features.FeatureIndex(figures=figs, counted=False)
    return Content(text="", features=fx)


def test_rows_without_sizes_get_the_drawing_sizes_and_the_shape_marks():
    from bll.formats.ai_form import FormResult, _apply_drawing_features

    figs = [features.Figure(glass_no="B-1", qty=1, width=1283, height=6890, shape="异形"),
            features.Figure(glass_no="N-1", qty=4, width=1430, height=5070, shape="矩形")]
    obj = {"items": [{"glass_no": "B-1", "qty": 1}, {"glass_no": "N-1", "qty": 4, "height_mm": 5070},
                     {"glass_no": "Z-9", "qty": 1}]}
    out = FormResult()
    _apply_drawing_features(out, obj, _fake_content(figs))
    b1, n1, z9 = obj["items"]
    assert (b1["glass_no"], b1["height_mm"], b1["width_mm"]) == ("B-1/异形", 6890, 1283)
    assert (n1["glass_no"], n1["height_mm"], n1["width_mm"]) == ("N-1/矩形", 5070, 1430)
    assert z9 == {"glass_no": "Z-9", "qty": 1}
    assert any("按图纸上的标注填的" in s for s in out.flags)


def test_no_shape_marks_when_nothing_is_odd_shaped():
    """电动门那一单全是矩形带门夹，员工编号里没写「矩形」。"""
    from bll.formats.ai_form import FormResult, _apply_drawing_features

    figs = [features.Figure(glass_no="py-1", qty=1, width=800, height=2000, shape="矩形")]
    obj = {"items": [{"glass_no": "py-1", "qty": 1, "height_mm": 2000, "width_mm": 800}]}
    _apply_drawing_features(FormResult(), obj, _fake_content(figs))
    assert obj["items"][0]["glass_no"] == "py-1"


def test_shape_marks_go_before_fly_edge_and_frame():
    from bll.formats.ai_form import tidy_glass_no

    assert tidy_glass_no("B-1；飞边；异形") == "B-1/异形/飞边"
    assert tidy_glass_no("B-1；粘附框；矩形", frame=True) == "B-1/矩形/粘附框"


def test_dxf_outlines_with_a_big_arc_are_odd_shaped():
    import ezdxf

    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    # 矩形：四条直线
    for a, b in (((0, 0), (1000, 0)), ((1000, 0), (1000, 2000)), ((1000, 2000), (0, 2000)), ((0, 2000), (0, 0))):
        msp.add_line(a, b)
    msp.add_mtext("A-1").set_location((500, 1000))
    # 圆弧顶：左右竖边 + 底边 + R1500 的弧
    msp.add_line((3000, 0), (4000, 0))
    msp.add_line((4000, 0), (4000, 2000))
    msp.add_line((3000, 2000), (3000, 0))
    import math

    r = 1500.0
    cx, cy = 3500.0, 2000.0 - math.sqrt(r * r - 500.0 * 500.0)
    a0 = math.degrees(math.atan2(2000 - cy, 4000 - cx))
    a1 = math.degrees(math.atan2(2000 - cy, 3000 - cx))
    msp.add_arc((cx, cy), r, a0, a1)
    msp.add_mtext("A-2").set_location((3500, 1000))
    fx = features.read_features(doc)
    got = {f.glass_no: f.shape for f in fx.figures}
    assert got == {"A-1": "矩形", "A-2": "异形"}
