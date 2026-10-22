# -*- coding: utf-8 -*-
"""编号对照图（`bll/dwg/bubbles.py`，2026-10-21 用户「可以全做」）的护栏。

起因：黑湖质检 Agent 的「质检气泡图」——图纸上给每一项打编号气泡，清单的行号与气泡一一对应。我们这边孔、门夹、
每片玻璃、立面玻璃块都是程序数出来的，结果只写在 Excel 里，人要核数只能自己翻图。现在出清单时另出一份图纸 PDF，
在程序认出的每一处画编号圈，编号与清单「图上编号」那一列一模一样。

锁的是：
- 圈真的画在那个实体上：孔的编号圈落在 PDF 上画出来的那个孔的圆心（±1pt，拿 pdfium 读回 PDF 里的路径与文字比，
  不拿我们自己的换算公式去验自己）；模型空间的孔经图纸空间视口画出来，也落在视口里那个孔上；
- 编号规则只有一份（`bubbles.label`），清单那一列与 PDF 上的字是同一份；
- PDF 书签就是清单（「1. BL-101（…）」「孔 2（BL-101 上）」），点书签定位到那个圈（FitR 框住它）；
- 三条出口：图纸清单（玻璃清单 / 孔与门夹两张表第一列）、玻璃尺寸统计（明细最后一列 = 序号、待确认「待1」、
  一个立面一页）、图纸来的合同 / 订单（落单据时挪到单据旁边）；整理页「转出来的文件」跟着摆一行；
- 一个都没认出来就不出、画不出来只出 Excel 并在结果句后面说原因、画成了清单才写「图上编号」那一列。
合成 DXF 用 ezdxf 现造；碰 pypdfium2 的每一句都在 `pdfium_guard.held()` 里。
"""
from __future__ import annotations

import ctypes
import math
import sys
from pathlib import Path

import ezdxf
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("reportlab")
pdfium = pytest.importorskip("pypdfium2")

from bll import pdfium_guard  # noqa: E402
from bll.dwg import bubbles, features  # noqa: E402

openpyxl = pytest.importorskip("openpyxl")

#: 合成那片玻璃：1000×2000 的矩形（四条 LINE），三个 Ø50 的孔，左下角一个门夹（一条 R80 圆弧接在轮廓上）
W, H = 1000.0, 2000.0
HOLES = ((800.0, 1700.0), (800.0, 1000.0), (200.0, 300.0))
HOLE_R = 25.0


def _plate(msp, x0: float = 0.0, y0: float = 0.0, *, label: str = "BL-101", clamp: bool = True,
           holes=HOLES) -> None:
    r = 80.0
    cut = r if clamp else 0.0
    msp.add_line((x0 + cut, y0), (x0 + W, y0))
    msp.add_line((x0 + W, y0), (x0 + W, y0 + H))
    msp.add_line((x0 + W, y0 + H), (x0, y0 + H))
    msp.add_line((x0, y0 + H), (x0, y0 + cut))
    if clamp:
        msp.add_arc((x0, y0), r, 0, 90)
    for hx, hy in holes:
        msp.add_circle((x0 + hx, y0 + hy), HOLE_R)
    msp.add_text(label, dxfattribs={"height": 60}).set_placement((x0 + 400, y0 + 1400))


def _plate_dxf(path: Path, **kw) -> Path:
    doc = ezdxf.new(setup=True)
    _plate(doc.modelspace(), **kw)
    doc.saveas(path)
    return path


# ---------------------------------------------------------------- 读回 PDF

def _read_pdf(path: Path) -> dict:
    """PDF 里每一页的字（每个字的框）与黑色描边路径的外接框；书签（标题、页、视图）。全程在锁里。"""
    import pypdfium2.raw as raw

    out = {"pages": [], "toc": []}
    with pdfium_guard.held():
        doc = pdfium.PdfDocument(str(path))
        try:
            for bm in doc.get_toc():
                dest = bm.get_dest()
                mode, view = dest.get_view() if dest is not None else (0, [])
                out["toc"].append((bm.level, bm.get_title(), dest.get_index() if dest is not None else -1,
                                   mode, list(view)))
            for i in range(len(doc)):
                page = doc[i]
                try:
                    tp = page.get_textpage()
                    chars = []
                    for k in range(tp.count_chars()):
                        ch = tp.get_text_range(k, 1)
                        if ch.strip():
                            chars.append((ch, tp.get_charbox(k, loose=False)))
                    tp.close()
                    paths = []
                    for obj in page.get_objects():
                        if obj.type != raw.FPDF_PAGEOBJ_PATH:
                            continue
                        r, g, b, a = (ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint())
                        raw.FPDFPageObj_GetStrokeColor(obj.raw, r, g, b, a)
                        paths.append(((r.value, g.value, b.value), obj.get_bounds()))
                    out["pages"].append({"chars": chars, "paths": paths, "size": page.get_size()})
                finally:
                    page.close()
        finally:
            doc.close()
    return out


def _labels_near(chars, x: float, y: float, reach: float = 7.0) -> tuple[str, tuple[float, float]]:
    """(x, y) 附近那几个字连起来是什么、它们合起来的框中心在哪。"""
    got = [(ch, box) for ch, box in chars
           if abs((box[0] + box[2]) / 2 - x) <= reach + 4 and abs((box[1] + box[3]) / 2 - y) <= reach]
    got.sort(key=lambda cb: cb[1][0])
    if not got:
        return "", (math.nan, math.nan)
    l = min(b[0] for _c, b in got)
    r = max(b[2] for _c, b in got)
    bt = min(b[1] for _c, b in got)
    t = max(b[3] for _c, b in got)
    return "".join(c for c, _b in got), ((l + r) / 2, (bt + t) / 2)


def _black_circles(page: dict, diameter: float) -> list[tuple[float, float]]:
    """黑色描边、外接框近似正方形、大小约等于 `diameter` 的路径（画出来的孔）的中心。"""
    out = []
    for (r, g, b), (left, bottom, right, top) in page["paths"]:
        if max(r, g, b) > 60:
            continue
        w, h = right - left, top - bottom
        if abs(w - diameter) <= 0.15 * diameter and abs(h - diameter) <= 0.15 * diameter:
            out.append(((left + right) / 2, (bottom + top) / 2))
    return out


# ---------------------------------------------------------------- 编号规则

def test_the_numbering_rule_is_one_function_and_bookmarks_read_like_the_list() -> None:
    assert [bubbles.label(k, n) for k, n in (("glass", 3), ("hole", 7), ("clamp", 2), ("pending", 1))] \
        == ["3", "孔7", "夹2", "待1"]
    m = bubbles.Mark("hole", 7, "Model", 0, 0, "BL-02 上")
    assert m.label == "孔7" and m.bookmark == "孔 7（BL-02 上）"
    g = bubbles.Mark("glass", 3, "Model", 0, 0, "BL-414")
    assert g.label == "3" and g.bookmark == "3. BL-414"


def test_template_bubbles_section_equals_the_code_defaults() -> None:
    import yaml

    tpl = yaml.safe_load((ROOT / "config" / "dwg.example.yaml").read_text(encoding="utf-8"))
    assert tpl["bubbles"] == bubbles._DEFAULTS              # noqa: SLF001
    assert bubbles.load_params() == bubbles._DEFAULTS       # noqa: SLF001


# ---------------------------------------------------------------- 圈落在实体上

def test_hole_bubbles_land_on_the_holes_drawn_in_the_pdf(tmp_path) -> None:
    """三个孔：PDF 上画出来的三个黑圆（孔）的中心，正好压着「孔1」「孔2」「孔3」（±1pt）；编号按从上往下、从左往右。"""
    src = _plate_dxf(tmp_path / "一片.dxf")
    fx = features.read_features(ezdxf.readfile(src))
    assert len(fx.figures) == 1 and fx.figures[0].holes == 3 and fx.figures[0].clamps == 1
    plan = bubbles.for_figures([(0, fx.figures)])
    got = bubbles.render([src], plan, tmp_path / "对照.pdf")
    assert got.ok and got.pages == 1, got.note
    pdf = _read_pdf(tmp_path / "对照.pdf")
    page = pdf["pages"][0]
    # 整张一页：1000×2000 竖放在 A4 上，k = (841.89 - 36) / 2000
    k = (841.89 - 36.0) / 2000.0
    circles = _black_circles(page, 2 * HOLE_R * k)
    assert len(circles) == 3, circles
    # 编号与孔的对应：从上往下、从左往右 → 孔1 (800,1700)、孔2 (800,1000)、孔3 (200,300)
    by_y = sorted(circles, key=lambda c: -c[1])
    for n, (cx, cy) in enumerate(by_y, start=1):
        text, (tx, ty) = _labels_near(page["chars"], cx, cy)
        assert text == f"孔{n}", (n, text)
        assert abs(tx - cx) <= 1.0 and abs(ty - cy) <= 1.0, (n, (tx, ty), (cx, cy))
    # 门夹那个圈压在左下角（轮廓上那条圆弧的圆心）
    fit_dx = (595.28 - W * k) / 2.0
    corner = (fit_dx + 0.0 * k, 18.0 + 0.0 * k)
    text, (tx, ty) = _labels_near(page["chars"], *corner)
    assert text == "夹1" and abs(tx - corner[0]) <= 1.0 and abs(ty - corner[1]) <= 1.0


def test_the_glass_bubble_sits_above_the_middle_with_a_leader_so_the_drawn_label_stays_visible(tmp_path) -> None:
    src = _plate_dxf(tmp_path / "一片.dxf")
    fx = features.read_features(ezdxf.readfile(src))
    plan = bubbles.for_figures([(0, fx.figures)])
    bubbles.render([src], plan, tmp_path / "对照.pdf")
    page = _read_pdf(tmp_path / "对照.pdf")["pages"][0]
    k = (841.89 - 36.0) / 2000.0
    mid = ((595.28 - W * k) / 2.0 + W / 2 * k, 18.0 + H / 2 * k)
    cx, cy = bubbles.bubble_center("glass", mid[0], mid[1], bubbles._R)   # noqa: SLF001
    assert cy > mid[1] + bubbles._R, "圈抬到正中间的上面"                  # noqa: SLF001
    text, (tx, ty) = _labels_near(page["chars"], cx, cy)
    assert text == "1" and abs(tx - cx) <= 1.0 and abs(ty - cy) <= 1.0


def test_model_space_holes_seen_through_a_paper_viewport_are_marked_on_the_viewport_page(tmp_path) -> None:
    """孔在模型空间、图纸按图纸空间的视口分页：圈经视口换算画在视口那一页上，仍压着那个孔。"""
    doc = ezdxf.new(setup=True)
    _plate(doc.modelspace())
    lay = doc.layouts.new("出图")
    # 视口：纸面上 (100,100) 起 200×400，看模型里 (500,1000) 为中心、高 2400 的一块 → 比例 1/6
    lay.add_viewport(center=(200, 300), size=(200, 400), view_center_point=(500, 1000), view_height=2400)
    lay.add_lwpolyline([(90, 90), (310, 90), (310, 510), (90, 510)], close=True)   # 图纸上画个外框
    src = tmp_path / "视口.dxf"
    doc.saveas(src)
    fx = features.read_features(ezdxf.readfile(src))
    plan = bubbles.for_figures([(0, fx.figures)])
    got = bubbles.render([src], plan, tmp_path / "视口对照.pdf")
    assert got.ok, got.note
    pdf = _read_pdf(tmp_path / "视口对照.pdf")
    # 只有视口那一页：圈都经视口落进去了，没有哪一处要退到「整张图（模型空间）」那一页去补
    assert len(pdf["pages"]) == 1, [t for _lv, t, *_r in pdf["toc"]]
    assert any(lv == 1 and t.startswith("1. 视口") for lv, t, *_r in pdf["toc"])
    page = pdf["pages"][0]
    assert "孔1" in "".join(c for c, _b in page["chars"])
    circles = [c for c in _black_circles_any(page) if c]
    assert len(circles) >= 3, "视口里画出了模型空间的三个孔"
    by_y = sorted(circles, key=lambda c: -c[1])[:3]
    for n, (cx, cy) in enumerate(by_y, start=1):
        text, (tx, ty) = _labels_near(page["chars"], cx, cy)
        assert text == f"孔{n}" and abs(tx - cx) <= 1.0 and abs(ty - cy) <= 1.0, (n, text, (tx, ty), (cx, cy))


def _black_circles_any(page: dict) -> list[tuple[float, float]]:
    """视口那一页的缩放由内容定，孔的直径事先不知道：找成组出现、一样大的黑色小正方形外接框。"""
    sizes: dict[float, list] = {}
    for (r, g, b), (left, bottom, right, top) in page["paths"]:
        w, h = right - left, top - bottom
        if max(r, g, b) > 60 or not (1.0 < w < 30.0) or abs(w - h) > 0.1 * w:
            continue
        sizes.setdefault(round(w, 1), []).append(((left + right) / 2, (bottom + top) / 2))
    best = max(sizes.values(), key=len, default=[])
    # ezdxf 1.1.4（Win7 那一套）画视口里的圆时同一个圆会出成几段路径：中心挨得很近的算一个
    out: list[tuple[float, float]] = []
    for x, y in best:
        if not any(math.hypot(x - a, y - b) < 1.5 for a, b in out):
            out.append((x, y))
    return out


# ---------------------------------------------------------------- 书签就是清单

def test_bookmarks_follow_the_list_and_zoom_onto_each_bubble(tmp_path) -> None:
    src = _plate_dxf(tmp_path / "一片.dxf")
    fx = features.read_features(ezdxf.readfile(src))
    plan = bubbles.for_figures([(0, fx.figures)])
    bubbles.render([src], plan, tmp_path / "对照.pdf")
    pdf = _read_pdf(tmp_path / "对照.pdf")
    titles = [(lv, t) for lv, t, _i, _m, _v in pdf["toc"]]
    assert titles[:9] == [(0, "玻璃（1 处）"), (1, "1. BL-101（3孔1夹）"),
                          (0, "孔（3 个）"), (1, "孔 1（BL-101 上）"), (1, "孔 2（BL-101 上）"), (1, "孔 3（BL-101 上）"),
                          (0, "门夹（1 个）"), (1, "夹 1（BL-101 上）"), (0, "页（1 页）")]
    page = pdf["pages"][0]
    for lv, title, index, mode, view in pdf["toc"]:
        if not title.startswith("孔 "):
            continue
        assert index == 0 and mode == 5 and len(view) == 4, "FitR：框住那个圈"   # PDFDEST_VIEW_FITR
        left, bottom, right, top = view
        n = title.split("（")[0].replace("孔 ", "")
        hits = [((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) for c, b in page["chars"] if c == n]
        assert any(left < x < right and bottom < y < top for x, y in hits), title


# ---------------------------------------------------------------- 三条出口

def _rows(ws) -> list[dict]:
    head = [c.value for c in ws[1]]
    return [dict(zip(head, r)) for r in ws.iter_rows(min_row=2, values_only=True)]


def test_sheet_list_writes_the_number_columns_and_a_companion_pdf_with_the_same_numbers(tmp_path) -> None:
    from bll.formats.drawing_sheets import export_sheet_index_xlsx

    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    _plate(msp, 0, 0, label="BL-101")
    _plate(msp, 1500, 0, label="BL-102", clamp=False, holes=((500.0, 1000.0),))
    src = tmp_path / "两片.dxf"
    doc.saveas(src)
    out = tmp_path / "清单.xlsx"
    path, said = export_sheet_index_xlsx(src, out_path=out)
    assert path == str(out), said
    companion = tmp_path / "清单_编号对照.pdf"
    assert companion.is_file() and "编号对照图：清单_编号对照.pdf。" in said
    assert bubbles.companion_of(path) == str(companion)
    wb = openpyxl.load_workbook(path)
    feats = _rows(wb["孔与门夹"])
    assert [c.value for c in wb["孔与门夹"][1]][0] == "图上编号"
    by_no = {r["玻璃编号"]: r for r in feats}
    assert by_no["BL-101"]["孔的图上编号"] == "孔1、孔2、孔3" and by_no["BL-101"]["门夹的图上编号"] == "夹1"
    assert by_no["BL-102"]["孔的图上编号"] == "孔4"
    glass = _rows(wb["玻璃清单"])
    numbers = {r["图上编号"] for r in glass} | {r["图上编号"] for r in feats}
    assert numbers == {"1", "2"}, "玻璃清单与孔与门夹按编号对上的是同一个号"
    # PDF 上的字正是这几列里的号
    text = "".join(c for p in _read_pdf(companion)["pages"] for c, _b in p["chars"])
    for label in ("孔1", "孔2", "孔3", "孔4", "夹1"):
        assert label in text
    assert text.count("1") >= 1 and "2" in text


def test_nothing_recognised_means_no_pdf_and_no_number_column(tmp_path) -> None:
    from bll.formats.drawing_sheets import export_sheet_index_xlsx
    from tests.test_drawing_sheets_export import _processing_drawing

    src = _processing_drawing(tmp_path / "加工图.dxf")
    out = tmp_path / "清单.xlsx"
    stale = tmp_path / "清单_编号对照.pdf"
    stale.write_bytes(b"%PDF old")                       # 同名清单上一次留下的对照图：说的是上一份清单
    path, said = export_sheet_index_xlsx(src, out_path=out)
    assert path, said
    assert not stale.exists() and "编号对照图" not in said
    wb = openpyxl.load_workbook(path)
    assert "图上编号" not in [c.value for c in wb["玻璃清单"][1]]


def test_when_the_pdf_cannot_be_drawn_only_the_excel_comes_out_and_the_reason_follows(tmp_path, monkeypatch) -> None:
    from bll.formats.drawing_sheets import export_sheet_index_xlsx

    src = _plate_dxf(tmp_path / "一片.dxf")
    monkeypatch.setattr(bubbles, "load_params", lambda overrides=None: {"enabled": True, "max_marks": 2})
    path, said = export_sheet_index_xlsx(src, out_path=tmp_path / "清单.xlsx")
    assert path and not (tmp_path / "清单_编号对照.pdf").exists()
    assert "编号对照图没出：图上要标 5 处，超过上限 2" in said
    wb = openpyxl.load_workbook(path)
    assert "图上编号" not in [c.value for c in wb["孔与门夹"][1]]
    assert "孔的图上编号" not in [c.value for c in wb["孔与门夹"][1]]
    # 关掉也一样只出 Excel，而且一个字都不说
    monkeypatch.setattr(bubbles, "load_params", lambda overrides=None: {"enabled": False, "max_marks": 3000})
    path2, said2 = export_sheet_index_xlsx(src, out_path=tmp_path / "清单2.xlsx")
    assert path2 and "编号对照图" not in said2 and not (tmp_path / "清单2_编号对照.pdf").exists()


def test_takeoff_numbers_each_row_and_pending_one_page_per_elevation(tmp_path, monkeypatch) -> None:
    from bll.formats import glass_takeoff as G
    from tests.test_glass_takeoff import _drawing

    monkeypatch.setattr(G, "review_with_ai", lambda read, **kw: G.AiReview(note="打桩"))
    out = tmp_path / "统计.xlsx"
    path, said = G.export_takeoff_xlsx(_drawing(tmp_path), out_path=out)
    companion = tmp_path / "统计_编号对照.pdf"
    assert path == str(out) and companion.is_file() and said.endswith("编号对照图：统计_编号对照.pdf。")
    wb = openpyxl.load_workbook(path)
    ws = wb["玻璃明细"]
    head = [c.value for c in ws[1]]
    assert head[-1] == "图上编号" and head[:2] == ["序号", "图号"], "图上编号在最后一列，前面的列（公式按列号引用）不挪"
    body = [r for r in ws.iter_rows(min_row=2, values_only=True) if isinstance(r[0], int)]
    assert body and all(r[-1] == str(r[0]) for r in body), "图上编号 = 那一行的序号"
    pend = _rows(wb["未计入_待确认"])
    assert [r["图上编号"] for r in pend] == ["待1"]
    pdf = _read_pdf(companion)
    text = "".join(c for p in pdf["pages"] for c, _b in p["chars"])
    assert "待1" in text and all(str(r[0]) in text for r in body)
    # 一个立面一页（书签「页」那一组的页名就是立面名）
    toc = [(lv, t) for lv, t, _i, _m, _v in pdf["toc"]]
    assert len(pdf["pages"]) == 2 and (1, "2. 测试立面图") in toc and (1, "1. 立面1") in toc
    # 同一行的几块玻璃都画了圈：栏板那一行几块就是几条「1. …（第 k / n 处）」书签
    qty1 = body[0][7]
    assert qty1 > 1 and sum(1 for _lv, t in toc if t.startswith("1. ") and "处）" in t) == qty1


def _fake_render(data, values, out_path=None, allow_empty=False):
    """落单据那一步的假渲染件（只为看编号对照图有没有挪到单据旁边）。"""
    Path(out_path).write_bytes(b"PK fake xlsx")
    return Path(out_path), [], "好了。"


def test_a_contract_from_a_drawing_with_holes_gets_the_companion_next_to_it(tmp_path, monkeypatch) -> None:
    from bll.formats import any_export
    from bll.formats.content import Content

    src = _plate_dxf(tmp_path / "图纸.dxf")
    fx = features.read_features(ezdxf.readfile(src))
    content = Content(path=str(src), kind="drawing", fmt="drawing", text="x", ok=True)
    content.features = fx
    plan = any_export.DocPlan(layout_key="contract", title="加工承揽合同", ok=True)
    any_export._plan_bubbles(plan, content)                          # noqa: SLF001 - 填表那一半（线程里）
    assert plan.bubbles_pdf and Path(plan.bubbles_pdf).is_file() and not plan.bubbles_note
    monkeypatch.setitem(any_export._SHEET_RENDERERS, "contract",    # noqa: SLF001
                        ("tests.test_drawing_bubbles", "_fake_render"))
    out = tmp_path / "合同.xlsx"
    path, said = any_export.render_plan(plan, out_path=out)
    assert path == str(out)
    assert (tmp_path / "合同_编号对照.pdf").is_file() and said.endswith("编号对照图：合同_编号对照.pdf。")
    assert plan.bubbles_pdf == ""
    text = "".join(c for p in _read_pdf(tmp_path / "合同_编号对照.pdf")["pages"] for c, _b in p["chars"])
    assert "孔3" in text and "夹1" in text
    # 没数出孔也没数出门夹：不画
    bare = _plate_dxf(tmp_path / "没孔.dxf", clamp=False, holes=())
    c2 = Content(path=str(bare), kind="drawing", fmt="drawing", text="x", ok=True)
    c2.features = features.read_features(ezdxf.readfile(bare))
    plan2 = any_export.DocPlan(layout_key="contract", title="t", ok=True)
    any_export._plan_bubbles(plan2, c2)                              # noqa: SLF001
    assert plan2.bubbles_pdf == "" and plan2.bubbles_note == ""


def test_the_format_page_lists_the_companion_right_after_the_product(monkeypatch, tmp_path) -> None:
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from tests.test_format_drawing_to_contract_offscreen import _page

    product = tmp_path / "图纸清单_x.xlsx"
    product.write_bytes(b"PK")
    (tmp_path / "图纸清单_x_编号对照.pdf").write_bytes(b"%PDF-1.4")
    page = _page(monkeypatch, tmp_path)
    try:
        page._add_product(str(product), "Excel（图纸清单：玻璃 / 小图 / 图号对照）", doc_kind="drawing_sheets")  # noqa: SLF001
        assert page._products.rowCount() == 2                                    # noqa: SLF001
        assert page._products.item(1, 1).text() == "PDF（编号对照图）"           # noqa: SLF001
        assert page._products.item(1, 2).text() == "图纸清单_x_编号对照.pdf"     # noqa: SLF001
        assert page._product_rows[1]["doc_kind"] == "converted"                  # noqa: SLF001
        # 别的产物旁边没有对照图：只摆它自己
        other = tmp_path / "别的.pdf"
        other.write_bytes(b"%PDF")
        page._add_product(str(other), "PDF")                                     # noqa: SLF001
        assert page._products.rowCount() == 3                                    # noqa: SLF001
    finally:
        page.close()
