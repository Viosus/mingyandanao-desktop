"""`bll/formats/pdf_render.py`：pdfium 渲页、找字成矩形、逐页尺寸（2026-10-12 人性化改动第 4 条）。

锁：
- `open_info` 回每页尺寸与页数，读不出 / 不在了如实说，不加载页；
- `render` 回 RGB 字节、宽高与行字节数，尺寸 = 页点 × 比例；
- `/Rotate 90` 的样本上 `find` 回来的矩形落在**显示出来的**页框里（与 `render(scale=1)` 同一套坐标）；
- 每一次 pdfium 调用都在锁里（借 `test_pdfium_guard_audit` 的运行时审计：raw 函数包一层、连 finalizer 一起逮）；
- 这份文件里没有任何写文件的名字（高亮绝不碰 PDF，2026-09-20 用户点名）；
- `preview_settings` 的缺省与模板同值、坏值退回缺省（铁律 4）。
"""

from __future__ import annotations

import gc
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests import pdfium_samples as S  # noqa: E402
from tests.test_pdfium_guard_audit import _check, audit  # noqa: E402,F401 - 复用那一份运行时审计


def _rotated_copy(src: Path, dst: Path, degrees: int) -> Path:
    """把 `src` 每一页的 /Rotate 写成 `degrees` 存到 `dst`（测试样本，不经被测模块）。"""
    import pypdfium2 as pdfium

    from bll import pdfium_guard

    with pdfium_guard.held():
        doc = pdfium.PdfDocument(str(src))
        try:
            for i in range(len(doc)):
                page = doc[i]
                try:
                    page.set_rotation(degrees)
                finally:
                    page.close()
            doc.save(str(dst))
        finally:
            doc.close()
    return dst


def test_open_info_gives_every_page_size_without_loading_pages(tmp_path) -> None:
    from bll.formats import pdf_render

    pdf = S.text_pdf(tmp_path / "三页.pdf", pages=3)
    sizes, why = pdf_render.open_info(pdf)
    assert why == "" and len(sizes) == 3
    w, h = sizes[0]
    assert abs(w - 595.3) < 1 and abs(h - 841.9) < 1          # reportlab 缺省 A4

    sizes, why = pdf_render.open_info(tmp_path / "不在.pdf")
    assert sizes == [] and "文件已经不在了" in why
    bad = tmp_path / "坏.pdf"
    bad.write_bytes(b"%PDF-1.4 nothing here")
    sizes, why = pdf_render.open_info(bad)
    assert sizes == [] and "读不出" in why and "坏.pdf" in why


def test_open_info_swaps_width_and_height_for_a_rotated_page(tmp_path) -> None:
    from bll.formats import pdf_render

    pdf = S.text_pdf(tmp_path / "正.pdf", pages=1)
    rot = _rotated_copy(pdf, tmp_path / "转.pdf", 90)
    (w0, h0), _ = pdf_render.open_info(pdf)[0][0], None
    (w1, h1) = pdf_render.open_info(rot)[0][0]
    assert abs(w1 - h0) < 0.5 and abs(h1 - w0) < 0.5


def test_render_returns_rgb_bytes_of_the_page_at_the_asked_scale(tmp_path) -> None:
    from bll.formats import pdf_render

    pdf = S.text_pdf(tmp_path / "一页.pdf", pages=1)
    renderer = pdf_render.PageRenderer(pdf)
    try:
        data, w, h, stride = renderer.render(0, 0.5)
        assert (w, h) == (298, 421) and stride == w * 3 and len(data) == stride * h
        assert data[:3] == b"\xff\xff\xff", "页角该是白纸"
        assert renderer.render(7, 1.0) is None                 # 超出页数不是错误
        assert renderer.page_count() == 1
    finally:
        renderer.close()


def test_find_returns_rectangles_inside_the_displayed_page_even_when_rotated(tmp_path) -> None:
    """`/Rotate 90` 的页：找回来的矩形要落在**转过之后**的页框里（宽高互换），不是未旋转的用户坐标。"""
    from bll.formats import pdf_render

    pdf = S.text_pdf(tmp_path / "正.pdf", pages=1)
    rot = _rotated_copy(pdf, tmp_path / "转.pdf", 90)
    for sample in (pdf, rot):
        (w, h) = pdf_render.open_info(sample)[0][0]
        renderer = pdf_render.PageRenderer(sample)
        try:
            n, rects = renderer.find(0, "93395.15")
        finally:
            renderer.close()
        assert n == 12 and len(rects) == 12, (sample.name, n, len(rects))
        for x, y, rw, rh in rects:
            assert 0 <= x <= x + rw <= w + 0.5 and 0 <= y <= y + rh <= h + 0.5, (sample.name, (x, y, rw, rh), (w, h))
            # 转过 90 的页上那串字是竖着的：长边 / 短边各自看，别按宽高看
            assert max(rw, rh) > 20 and min(rw, rh) > 4, (sample.name, (rw, rh))
        if sample is rot:
            assert all(rh > rw for _x, _y, rw, rh in rects), "转过 90 的页上字该是竖着的"
    # 正的那份：那串字写在页上半截（reportlab 从 760pt 往下写），转成显示坐标后 y 不该在页底
    renderer = pdf_render.PageRenderer(pdf)
    try:
        _n, rects = renderer.find(0, "93395.15")
    finally:
        renderer.close()
    assert min(r[1] for r in rects) < 200


def test_find_nothing_is_not_an_error(tmp_path) -> None:
    from bll.formats import pdf_render

    pdf = S.text_pdf(tmp_path / "一页.pdf", pages=1)
    renderer = pdf_render.PageRenderer(pdf)
    try:
        assert renderer.find(0, "这串字根本不在里面ZZZ") == (0, [])
        assert renderer.find(0, "   ") == (0, [])
        assert renderer.find(9, "93395.15") == (0, [])
    finally:
        renderer.close()


def test_a_missing_or_broken_file_says_so_in_chinese(tmp_path) -> None:
    from bll.formats import pdf_render

    renderer = pdf_render.PageRenderer(tmp_path / "不在.pdf")
    with pytest.raises(OSError, match="文件已经不在了"):
        renderer.render(0, 1.0)
    renderer.close()
    bad = tmp_path / "坏.pdf"
    bad.write_bytes(b"%PDF-1.4 nothing here")
    renderer = pdf_render.PageRenderer(bad)
    with pytest.raises(OSError, match="读不出"):
        renderer.find(0, "x")
    renderer.close()
    with pytest.raises(OSError, match="已经关掉"):
        renderer.render(0, 1.0)


def test_every_pdfium_call_in_the_renderer_holds_the_lock(audit, tmp_path) -> None:  # noqa: F811
    """运行时审计：开、渲、找、关，连没关的对象的 finalizer 都要在锁里（锁的口径见 bll/pdfium_guard.py）。"""
    from bll.formats import pdf_render

    pdf = S.text_pdf(tmp_path / "三页.pdf", pages=3)
    rot = _rotated_copy(pdf, tmp_path / "转.pdf", 90)
    audit["bad"].clear()                                      # 造样本那一段不算
    sizes, why = pdf_render.open_info(rot)
    assert sizes and not why
    renderer = pdf_render.PageRenderer(rot)
    try:
        assert renderer.render(1, 0.7) is not None
        n, rects = renderer.find(0, "93395.15")
        assert n == 12 and rects
    finally:
        renderer.close()
    gc.collect()
    _check(audit)


def test_preview_settings_default_match_the_template_and_reject_bad_values(monkeypatch) -> None:
    import yaml

    from bll.formats import pdf_render

    template = yaml.safe_load((ROOT / "config" / "formats.example.yaml").read_text(encoding="utf-8"))
    assert template["preview"] == pdf_render.PREVIEW_DEFAULTS, "模板与代码层缺省要同值（铁律 4）"
    assert template["excel"]["max_images"] == 60
    from bll import config as cfg

    monkeypatch.setattr(cfg, "load_formats_config",
                        lambda: {"preview": {"max_render_px": "很多", "render_boost": float("nan"),
                                             "page_cache": -3, "pen_default_px": 99, "pen_max_px": 12}})
    got = pdf_render.preview_settings()
    assert got["max_render_px"] == 3000 and got["render_boost"] == 1.5 and got["page_cache"] == 2
    assert got["pen_default_px"] == 12 and got["pen_max_px"] == 12
    monkeypatch.setattr(cfg, "load_formats_config", lambda: {})
    assert pdf_render.preview_settings() == pdf_render.PREVIEW_DEFAULTS


def test_available_says_how_to_fall_back_when_the_library_is_missing(monkeypatch) -> None:
    import builtins

    from bll.formats import pdf_render

    assert pdf_render.available() == (True, "")
    real_import = builtins.__import__

    def no_pdfium(name, *a, **k):
        if name == "pypdfium2":
            raise ImportError("no module")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_pdfium)
    ok, why = pdf_render.available()
    assert not ok and "改用系统程序打开" in why and "{" not in why


def test_the_renderer_module_has_no_write_path() -> None:
    """高亮 / 旋转 / 画笔都只在看的时候有：这份文件里不许有存盘、改角度、写注释的名字。"""
    text = (ROOT / "bll" / "formats" / "pdf_render.py").read_text(encoding="utf-8")
    for bad in ("save", "set_rotation", "set_annot", "FPDF_SaveAsCopy", "PdfWriter"):
        assert bad not in text, f"渲染器里出现了写文件的迹象：{bad}"
