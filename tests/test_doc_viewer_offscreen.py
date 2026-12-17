"""预览窗（`ui/widgets/doc_viewer.py`）：撑满、旋转、缩放、画笔、按需渲染（2026-10-12 人性化改动第 4 条）。

锁：
- **fit-on-show**：4000×3000 的图在 1200×800 的窗里打开，显示出来之后 `zoom()` 与 min(1200/4000, 800/3000) 差 ≤10%
  （老图片查看器在控件 98×28 时就 fit、之后不重算，开出来 0.008×——这条就是治它的）；改大小粘着重算；人一缩放就解除；
- 旋转 90 之后场景框长宽互换、仍然 fit；
- 画一笔多一个 `QGraphicsPathItem`，线宽（场景单位）= 像素宽 / 视图比例，Ctrl+Z 撤一笔、「清除」清光；
- 图片与 PDF 旋转 + 画笔 + 关闭之后 sha256 不变（文件一个字节不动）；
- PDF：`page_count`、`wait_for_pages` 等到第一页、找字点亮（reportlab 造一页写 BL-503 → `hits == 1` 且一个矩形）、
  LRU 有界、关窗之后渲染线程退了（2026-12-16 起 PDF 走右半屏那扇预览窗 `HalfPreview`，那扇最大化的 `PdfPreviewDialog` 删了）；
- 工具条上的字全是名字；`ui/ activity/` 下零 `QtPdf` import；手机照片按 EXIF 摆正；
- `ImageViewer` 的老契约不变；看图那三句（不在了 / 读不出 / 已预览）在半屏窗上照旧。
"""

from __future__ import annotations

import hashlib
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication, QGraphicsPathItem, QGraphicsRectItem  # noqa: E402

from tests import pdfium_samples as S  # noqa: E402
from tests import probes_viewer as pv  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _pixmap(w: int, h: int, color: str = "#d0d8e8") -> QPixmap:
    pix = QPixmap(w, h)
    pix.fill(QColor(color))
    return pix


def _settle() -> None:
    for _ in range(3):
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        _app.processEvents()


def _plain_dialog(title: str = "预览：图"):
    """不最大化、给定大小的预览窗（离屏上最大化会按 800×600 的假屏幕摆，量不了 1200×800 那一问）。"""
    from ui.widgets.doc_viewer import DocPreviewDialog

    dlg = DocPreviewDialog(None, title=title)
    dlg.setWindowState(Qt.WindowState.WindowNoState)
    return dlg


def _pdf_window(pdf, *, page=None, highlight: str = "", rects=()):
    """装着一份 PDF 的半屏预览窗（2026-12-16 起各处 PDF 预览都进它）。`ok` / `why_not` 记在窗上好照老用例问。"""
    from ui.widgets import half_preview

    half_preview.close_all()
    win = half_preview.preview_window(None)
    ok, said = win.show_pdf(pdf, page=page, highlight=highlight, rects=rects)
    win.ok, win.why_not = ok, ("" if ok else said)
    return win


def _one_hit_pdf(path: Path, text: str = "BL-503") -> Path:
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path))
    c.drawString(72, 720, text)
    c.drawString(72, 700, "1654 x 2200")
    c.showPage()
    c.save()
    return path


# ================================================================ fit

def test_fit_on_show_fills_a_1200_by_800_dialog_with_a_4000_by_3000_image() -> None:
    dlg = _plain_dialog()
    dlg.show_pixmap(_pixmap(4000, 3000))
    dlg.resize(1200, 800)
    dlg.show()
    _app.processEvents()
    try:
        view = dlg.viewer.view()
        zoom = pv.zoom(view)
        expected = min(1200 / 4000, 800 / 3000)
        assert abs(zoom - expected) / expected <= 0.10, (zoom, expected)
        vp = view.maximumViewportSize()
        assert abs(zoom - min((vp.width() - 2) / 4000, (vp.height() - 2) / 3000)) < 1e-6
        assert zoom > 0.2, "这就是老查看器 0.008× 的那个病"
        assert pv.fit_mode(view) == "page"
    finally:
        dlg.close()
        _settle()


def test_resize_refits_while_fit_sticks_and_a_manual_zoom_releases_it() -> None:
    from ui.widgets.doc_viewer import DocViewer

    viewer = DocViewer()
    viewer.set_pixmap(_pixmap(4000, 3000))
    viewer.resize(1200, 800)
    viewer.show()
    _app.processEvents()
    try:
        view = viewer.view()
        z1 = pv.zoom(view)
        viewer.resize(600, 800)
        _app.processEvents()
        z2 = pv.zoom(view)
        assert z2 < z1 and abs(z2 - min((view.maximumViewportSize().width() - 2) / 4000,
                                        (view.maximumViewportSize().height() - 2) / 3000)) < 1e-6
        view.zoom_by(2.0)
        assert pv.fit_mode(view) is None and abs(pv.zoom(view) - z2 * 2) < 1e-6
        viewer.resize(1200, 800)
        _app.processEvents()
        assert abs(pv.zoom(view) - z2 * 2) < 1e-6, "人缩放过之后改大小不许再替他重算"
        view.fit()
        assert pv.fit_mode(view) == "page" and abs(pv.zoom(view) - z1) < 1e-6
    finally:
        viewer.close()
        _settle()


def test_rotating_swaps_the_scene_bounds_and_still_fits() -> None:
    from ui.widgets.doc_viewer import DocViewer

    viewer = DocViewer()
    viewer.set_pixmap(_pixmap(4000, 3000))
    viewer.resize(1200, 800)
    viewer.show()
    _app.processEvents()
    try:
        view = viewer.view()
        view.rotate_by(90)
        rect = view.sceneRect()
        assert abs(rect.width() - 3000) < 1 and abs(rect.height() - 4000) < 1
        vp = view.maximumViewportSize()
        assert abs(pv.zoom(view) - min((vp.width() - 2) / 3000, (vp.height() - 2) / 4000)) < 1e-6
        assert view.turn() == 90
        view.rotate_by(-90)
        assert view.turn() == 0 and abs(view.sceneRect().width() - 4000) < 1
    finally:
        viewer.close()
        _settle()


# ================================================================ 画笔

def _stroke(view, start: QPoint, end: QPoint) -> None:
    assert view.begin_stroke_at(start)
    view.extend_stroke_at(end)
    view.end_stroke()


def test_pen_strokes_are_path_items_whose_width_follows_the_view_scale() -> None:
    from ui.widgets.doc_viewer import DocViewer

    viewer = DocViewer()
    viewer.set_pixmap(_pixmap(800, 600))
    viewer.resize(400, 300)
    viewer.show()
    _app.processEvents()
    try:
        view = viewer.view()
        pv.pen_button(viewer).setChecked(True)
        assert pv.pen_mode(view) and not pv.pen_tools_hidden(viewer)
        pv.width_box(viewer).setValue(5)
        center = view.viewport().rect().center()
        _stroke(view, center, center + QPoint(30, 20))
        paths = [i for i in view.scene().items() if isinstance(i, QGraphicsPathItem)]
        assert len(paths) == 1 and pv.mark_count(view) == 1
        assert abs(paths[0].pen().widthF() - 5 / pv.zoom(view)) < 1e-6
        assert not paths[0].pen().isCosmetic()
        view.zoom_by(2.0)
        _stroke(view, center, center + QPoint(10, 10))
        paths = [i for i in view.scene().items() if isinstance(i, QGraphicsPathItem)]
        widths = sorted(p.pen().widthF() for p in paths)
        assert abs(widths[0] * 2 - widths[1]) < 1e-6, "放大一倍之后新画的那一笔场景线宽该减半"
        assert view.undo_mark() and pv.mark_count(view) == 1
        pv.color_chips(viewer)[4].setChecked(True)
        assert pv.pen_color(view).name().lower() == "#2f6fe0"
        assert view.clear_marks() == 1
        assert [i for i in view.scene().items() if isinstance(i, QGraphicsPathItem)] == []
        assert not view.undo_mark()
        pv.pen_button(viewer).setChecked(False)
        assert not pv.pen_mode(view) and pv.pen_tools_hidden(viewer)
    finally:
        viewer.close()
        _settle()


def test_a_stroke_off_the_page_does_not_start() -> None:
    from ui.widgets.doc_viewer import DocViewer

    viewer = DocViewer()
    viewer.set_pixmap(_pixmap(100, 100))
    viewer.resize(600, 600)
    viewer.show()
    _app.processEvents()
    try:
        view = viewer.view()
        view.reset_actual()
        pv.pen_button(viewer).setChecked(True)
        assert not view.begin_stroke_at(QPoint(2, 2)) or pv.mark_count(view) == 0
    finally:
        viewer.close()
        _settle()


# ================================================================ 文件一个字节不动

def test_image_and_pdf_stay_byte_identical_after_rotate_pen_and_close(tmp_path) -> None:
    from ui.widgets.doc_viewer import DocPreviewDialog

    png = tmp_path / "照片.png"
    QImage(300, 200, QImage.Format.Format_RGB32).save(str(png))
    pdf = S.text_pdf(tmp_path / "合同.pdf", pages=2)
    before = _sha(png), _sha(pdf)

    dlg = DocPreviewDialog(None, title="预览：照片.png")
    dlg.show_image(str(png))
    dlg.resize(600, 400)
    dlg.show()
    _app.processEvents()
    view = dlg.viewer.view()
    view.rotate_by(90)
    pv.pen_button(dlg.viewer).setChecked(True)
    _stroke(view, view.viewport().rect().center(), view.viewport().rect().center() + QPoint(5, 5))
    dlg.done(0)

    pdlg = _pdf_window(pdf, page=1, highlight="93395.15")
    assert pdlg.ok, pdlg.why_not
    assert pv.wait_for_pages(pdlg, 5000)
    pdlg.wait_for_highlight(5000)
    pview = pdlg.viewer.view()
    pview.rotate_by(90)
    pv.pen_button(pdlg.viewer).setChecked(True)
    pdlg.resize(600, 400)
    pdlg.show()
    _app.processEvents()
    _stroke(pview, pview.viewport().rect().center(), pview.viewport().rect().center() + QPoint(5, 5))
    pdlg.close()
    _settle()
    assert (_sha(png), _sha(pdf)) == before


# ================================================================ PDF

def test_pdf_pages_render_in_the_background_and_the_highlight_is_counted(tmp_path) -> None:
    pdf = S.text_pdf(tmp_path / "三页.pdf", pages=3)
    dlg = _pdf_window(pdf, page=2, highlight="93395.15")
    try:
        assert dlg.ok and dlg.page_count() == 3
        assert dlg.windowTitle() == "预览：三页.pdf"
        assert pv.wait_for_pages(dlg, 5000), "第一页没渲出来"
        assert dlg.wait_for_highlight(5000) == 12                        # 那一页上写了 12 行
        assert dlg.current_page() == 2
        marks = [i for i in dlg.viewer.view().scene().items()
                 if isinstance(i, QGraphicsRectItem) and i.parentItem() is not None]
        assert len(marks) == 12
        # 2026-10-15 界面上不留提醒：「没有改这份 PDF」那半句删了（文件不动由 sha256 那条用例守）
        assert "点亮" in dlg.highlight_note() and "没有改这份 PDF" not in dlg.highlight_note()
        assert pv.page_label_text(dlg.viewer) == "第 2 / 3 页"
    finally:
        dlg.close()
        _settle()


def test_one_occurrence_gives_one_hit_and_one_rectangle(tmp_path) -> None:
    pdf = _one_hit_pdf(tmp_path / "一处.pdf")
    dlg = _pdf_window(pdf, page=1, highlight="BL-503")
    try:
        assert dlg.wait_for_highlight(5000) == 1 and dlg.hits == 1
        page = dlg.viewer.view().pages()[0]
        assert len(page.highlights) == 1
        rect = page.highlights[0].rect()
        assert 60 < rect.x() < 90 and 100 < rect.y() < 140, rect     # 72pt 处写的字，页顶往下约 120pt
    finally:
        dlg.close()
        _settle()


def test_given_rectangles_are_lit_on_the_image_and_on_the_pdf_page(tmp_path) -> None:
    """核对页图纸逐处比对那一条（2026-12-14）：双击时带着位置，图片按像素、PDF 按点直接点亮，不用找字。"""
    from ui.widgets.doc_viewer import DocPreviewDialog

    png = tmp_path / "图.png"
    QImage(400, 300, QImage.Format.Format_RGB32).save(str(png))
    dlg = DocPreviewDialog(None, title="预览：图")
    try:
        ok, _said = dlg.show_image(png, rects=[(100.0, 50.0, 40.0, 20.0)])
        assert ok
        page = dlg.viewer.view().pages()[0]
        assert len(page.highlights) == 1
        r = page.highlights[0].rect()
        assert (r.x(), r.y(), r.width(), r.height()) == (100.0, 50.0, 40.0, 20.0)
    finally:
        dlg.done(0)
        _settle()
    pdf = S.text_pdf(tmp_path / "三页.pdf", pages=3)
    dlg = _pdf_window(pdf, page=2, rects=[(72.0, 100.0, 50.0, 12.0)])
    try:
        assert dlg.ok and dlg.current_page() == 2
        pages = dlg.viewer.view().pages()
        assert [len(p.highlights) for p in pages] == [0, 1, 0]
        assert dlg.highlight_note() == ""            # 没有要找的字：不说找没找到
    finally:
        dlg.close()
        _settle()


def test_not_found_is_said_only_after_the_search_finished(tmp_path) -> None:
    pdf = _one_hit_pdf(tmp_path / "一处.pdf")
    dlg = _pdf_window(pdf, page=1, highlight="这串字不在ZZZ")
    try:
        dlg.wait_for_highlight(5000)
        assert dlg.hits == 0 and dlg.viewer.highlight_done()
        assert "没在这份 PDF 里找到" in dlg.highlight_note() and "只停到了页" in dlg.highlight_note()
    finally:
        dlg.close()
        _settle()


def test_render_cache_stays_bounded(tmp_path, monkeypatch) -> None:
    from bll.formats import pdf_render

    small = dict(pdf_render.PREVIEW_DEFAULTS, page_cache=3)
    monkeypatch.setattr(pdf_render, "preview_settings", lambda: small)
    pdf = S.text_pdf(tmp_path / "十二页.pdf", pages=12)
    dlg = _plain_dialog()
    dlg.resize(500, 400)
    dlg.show()
    ok, why = dlg.show_pdf(pdf)
    assert ok, why
    try:
        view = dlg.viewer.view()
        for page in (1, 5, 9, 12):
            dlg.viewer.step_page(0)
            view.go_to_page(page)
            idx = page - 1
            assert pv.wait_until(dlg.viewer, lambda i=idx: i in view.rendered_indexes(), 5000), f"第 {page} 页没渲出来"
        rendered = view.rendered_indexes()
        assert len(rendered) < 12, "翻过的页全留在内存里，LRU 没起作用"
        assert len(rendered) <= 3 + len(view.visible_indexes()), rendered
    finally:
        dlg.done(0)
        _settle()


def test_the_render_thread_is_gone_after_done(tmp_path) -> None:
    pdf = S.text_pdf(tmp_path / "一页.pdf", pages=1)
    dlg = _pdf_window(pdf)
    assert pv.wait_for_pages(dlg, 5000)
    worker = pv.worker(dlg.viewer)
    assert worker is not None and worker.isRunning()
    dlg.close()
    assert worker.isFinished()
    assert pv.worker(dlg.viewer) is None
    _settle()


def test_a_dialog_dropped_without_done_lets_its_thread_quit_on_its_own(tmp_path) -> None:
    """被人直接 deleteLater 掉的窗（没走 done / close）：线程在一拍之内发现主人没了就退出，不留一条跑着的 QThread。"""
    pdf = S.text_pdf(tmp_path / "一页.pdf", pages=1)
    dlg = _pdf_window(pdf)
    assert pv.wait_for_pages(dlg, 5000)
    worker = pv.worker(dlg.viewer)
    dlg.deleteLater()
    del dlg
    _settle()
    deadline = time.monotonic() + 3
    while worker.isRunning() and time.monotonic() < deadline:
        _app.processEvents()
        time.sleep(0.02)
    assert not worker.isRunning()


def test_an_unreadable_pdf_says_why_and_offers_nothing_else(tmp_path) -> None:
    bad = tmp_path / "坏.pdf"
    bad.write_bytes(b"%PDF-1.4 nothing")
    dlg = _pdf_window(bad, page=1, highlight="x")
    try:
        assert not dlg.ok and "读不出" in dlg.why_not and dlg.page_count() == 0
        assert dlg.highlight_note() == "" and dlg.wait_for_highlight(10) == 0
        assert pv.hint_text(dlg.viewer) == dlg.why_not
    finally:
        dlg.close()


# ================================================================ 文字与导入

_NAMES = {"上一页", "下一页", "向左转 90 度", "向右转 90 度", "放大", "缩小", "适应窗口", "原始大小", "画笔",
          "清除", "全屏查看", "用系统程序打开", "关闭", "红", "橙", "黄", "绿", "蓝", "黑", "粗细"}


def test_toolbar_words_are_names_only() -> None:
    from PySide6.QtWidgets import QAbstractButton, QSpinBox

    from ui.widgets.doc_viewer import DocPreviewDialog, DocViewer

    for widget in (DocPreviewDialog(None, title="预览：x"), DocViewer(fullscreen=True)):
        for btn in widget.findChildren(QAbstractButton):
            assert btn.text() == "", btn.text()
            assert btn.accessibleName() in _NAMES, btn.accessibleName()
            assert btn.toolTip() == btn.accessibleName()
        for spin in widget.findChildren(QSpinBox):
            assert spin.toolTip() == spin.accessibleName() == "粗细"
        widget.close()
    _settle()


def test_no_qtpdf_import_is_left_and_no_self_capturing_lambda_is_connected() -> None:
    hits = []
    for base in ("ui", "activity"):
        for p in (ROOT / base).rglob("*.py"):
            text = p.read_text(encoding="utf-8")
            if re.search(r"^\s*(from|import)\s+PySide6\.QtPdf", text, re.M):
                hits.append(p.relative_to(ROOT).as_posix())
    assert hits == [], f"QtPdf 2026-10-12 起退役：{hits}"
    for rel in ("ui/widgets/doc_viewer.py", "ui/widgets/pdf_viewer.py", "ui/widgets/image_viewer.py",
                "ui/widgets/half_preview.py"):
        src = (ROOT / rel).read_text(encoding="utf-8")
        code = "\n".join(line for line in src.splitlines() if not line.strip().startswith("#"))
        assert "connect(lambda" not in code, rel
        assert not re.search(r"^[A-Z_]+_(TIP|HINT|NOTE)\b", src, re.M), rel


def test_phone_photos_are_turned_upright_by_exif(tmp_path) -> None:
    from PIL import Image

    from ui.widgets.doc_viewer import DocViewer

    jpg = tmp_path / "手机照片.jpg"
    img = Image.new("RGB", (120, 60), "white")
    exif = Image.Exif()
    exif[274] = 6                                         # Orientation = 6：要顺时针转 90 才正
    img.save(str(jpg), "JPEG", exif=exif.tobytes())
    viewer = DocViewer()
    ok, said = viewer.set_image_path(str(jpg))
    assert ok and said == "已预览 手机照片.jpg"
    rect = viewer.view().sceneRect()
    assert (round(rect.width()), round(rect.height())) == (60, 120), "EXIF 方向没应用"
    viewer.close()


# ================================================================ 兼容层

def test_image_viewer_keeps_its_old_api() -> None:
    from ui.widgets.image_viewer import ImageViewer

    v = ImageViewer()
    v.resize(400, 300)
    v.set_pixmap(_pixmap(800, 600))
    assert v.has_image()
    view = v.view()
    view.zoom_by(2.0)
    view.reset_actual()
    assert pv.zoom(view) == 1.0
    v.clear()
    assert not v.has_image()
    v.set_pixmap(QPixmap())
    assert not v.has_image()
    v.show_fullscreen()                                   # 空图不弹
    v.close()


def test_image_preview_says_the_same_three_sentences(tmp_path) -> None:
    """看图那三句照旧（2026-12-16 起在右半屏那扇预览窗上说，原先的 `show_image_dialog` 删了）。"""
    from activity import file_preview
    from ui.widgets import half_preview

    ok, said = file_preview.show_image(None, tmp_path / "没有.png", exec_=False)
    assert not ok and said.startswith("文件已经不在了：")
    bad = tmp_path / "坏.png"
    bad.write_bytes(b"not an image")
    ok, said = file_preview.show_image(None, bad, exec_=False)
    assert not ok and "读不出 坏.png 的图像内容" in said
    png = tmp_path / "好.png"
    QImage(32, 24, QImage.Format.Format_RGB32).save(str(png))
    ok, said = file_preview.show_image(None, png, exec_=False)
    assert ok and said == "已预览 好.png"
    half_preview.close_all()
    _settle()


def test_review_dialog_photo_viewer_has_rotate_zoom_and_pen_and_opens_maximized() -> None:
    from PySide6.QtWidgets import QAbstractButton

    from activity.format_activity import FormatActivity
    from ui.widgets.image_viewer import ImageViewer

    page = FormatActivity()
    try:
        dlg = page._ensure_review_dialog()
        assert isinstance(page._photo, ImageViewer)
        names = {b.accessibleName() for b in page._photo.findChildren(QAbstractButton)}
        assert {"向左转 90 度", "放大", "画笔", "全屏查看"} <= names
        assert "上一页" not in names and "用系统程序打开" not in names
        assert bool(dlg.windowState() & Qt.WindowState.WindowMaximized)
    finally:
        page.close()
        page.deleteLater()
        _settle()


@every_row("kind", ["image", "pdf"])
def test_dialogs_open_maximized_by_default(tmp_path, kind) -> None:
    from ui.widgets.doc_viewer import DocPreviewDialog

    dlg = DocPreviewDialog(None, title="预览：x")
    assert bool(dlg.windowState() & Qt.WindowState.WindowMaximized)
    assert dlg.width() >= 480 and dlg.height() >= 360
    dlg.done(0)
