"""Excel 页里的图片与「保存会丢东西要先问」（2026-10-12 人性化改动第 5 条）。

锁：
- openpyxl 的浮动图 → `read_sheet` 的 `images` 带锚点那一格与缩略；页面把缩略真画进格子里（按像素验）；
- 手造一份带 `xl/cellimages.xml` 的 xlsx（WPS 嵌入格的图）→ `cell_images` 对上格子、`lossy` 列出、页面上那一格
  文字清空且不可编辑、双击开预览；
- `_save` 遇到 `lossy` 先弹 `ConfirmDialog`（`_exec_dialogs=False` 当取消：文件没写、改动还在）；点了确认才写；
- AI 工具 `_excel_set_cells` 遇到 `lossy` 直接拒，文件不动；
- 图形 / WMF / 表单控件也算丢；`sheet_image` 交回原图字节。
"""

from __future__ import annotations

import os
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, Qt  # noqa: E402
from PySide6.QtGui import QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests import probes_shell as ps  # noqa: E402
from tools.win7_dialog_sweep import make_lossy_xlsx, png_1x1  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _page():
    from activity.excel_activity import ExcelActivity

    page = ExcelActivity()
    page._exec_dialogs = False        # noqa: SLF001
    return page


def _settle() -> None:
    for _ in range(3):
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        _app.processEvents()


def _book_with_floating_image(path: Path) -> Path:
    from io import BytesIO

    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XlImage
    from PIL import Image

    buf = BytesIO()
    Image.new("RGB", (40, 30), (220, 20, 20)).save(buf, format="PNG")
    buf.seek(0)
    wb = Workbook()
    ws = wb.active
    ws.title = "料单"
    ws["A1"] = "编号"
    ws["B2"] = "这里有图"
    img = XlImage(buf)
    ws.add_image(img, "B2")
    wb.save(str(path))
    return path


def test_floating_images_come_with_their_anchor_cell_and_a_thumbnail(tmp_path) -> None:
    from bll.excel.session import inspect_book, read_sheet

    f = _book_with_floating_image(tmp_path / "带图.xlsx")
    data, said = read_sheet(f)
    assert data is not None, said
    assert len(data["images"]) == 1 and data["image_count"] == 1
    img = data["images"][0]
    assert (img["row"], img["col"]) == (1, 1) and img["ref"] == "float:0"
    assert img["thumb"][:8] == b"\x89PNG\r\n\x1a\n"
    assert data["cell_images"] == {} and data["lossy"] == []
    info, _ = inspect_book(f)
    assert info["lossy"] == [], "浮动图 openpyxl 存得回去，不算丢"


def test_the_page_paints_the_thumbnail_inside_the_cell(tmp_path) -> None:
    from activity.excel_activity import _IMG_ROLE

    f = _book_with_floating_image(tmp_path / "带图.xlsx")
    page = _page()
    page.resize(700, 400)
    page.show()
    try:
        page.open_path(str(f))
        _app.processEvents()
        table = page._table                                                   # noqa: SLF001
        item = table.item(1, 1)
        assert isinstance(item.data(_IMG_ROLE), QPixmap)
        assert table.rowHeight(1) >= 72
        assert "表里有 1 张图片。" in page._hint.text()                       # noqa: SLF001
        rect = table.visualItemRect(item)
        shot = table.viewport().grab(rect).toImage()
        reds = sum(1 for y in range(shot.height()) for x in range(shot.width())
                   if (lambda c: c.red() > 180 and c.green() < 90 and c.blue() < 90)(shot.pixelColor(x, y)))
        assert reds > 50, "缩略图没画进格子里"
        assert page._image_refs == {(1, 1): "float:0"}                        # noqa: SLF001
    finally:
        page.close()
        page.deleteLater()
        _settle()


def test_wps_cell_images_are_recognised_and_listed_as_lossy(tmp_path) -> None:
    from bll.excel.session import inspect_book, read_cell_images, read_sheet

    f = make_lossy_xlsx(tmp_path / "嵌入.xlsx")
    assert read_cell_images(f) == {"ID_6B0C5D6F": png_1x1()}
    info, _ = inspect_book(f)
    assert info["lossy"] == ["格子里的 1 张图片（WPS 嵌入）"]
    data, said = read_sheet(f)
    assert data is not None, said
    assert data["cell_images"] == {(0, 2): "cell:ID_6B0C5D6F"}
    assert data["image_thumbs"]["cell:ID_6B0C5D6F"][:8] == b"\x89PNG\r\n\x1a\n"
    assert data["rows"][0][2].startswith("=DISPIMG(")                   # 原值照旧交出来，是页面不摆它
    assert data["image_count"] == 1 and data["lossy"] == info["lossy"]


def test_an_embedded_image_cell_shows_no_formula_and_cannot_be_edited(tmp_path) -> None:
    from activity.excel_activity import _IMG_ROLE

    f = make_lossy_xlsx(tmp_path / "嵌入.xlsx")
    page = _page()
    page.open_path(str(f))
    item = page._table.item(0, 2)                                             # noqa: SLF001
    assert item.text() == "" and not (item.flags() & Qt.ItemFlag.ItemIsEditable)
    assert isinstance(item.data(_IMG_ROLE), QPixmap)
    assert page._table.item(0, 1).flags() & Qt.ItemFlag.ItemIsEditable        # noqa: SLF001 - 别的格照常能改
    assert page._lossy == ["格子里的 1 张图片（WPS 嵌入）"]                  # noqa: SLF001


def test_saving_a_lossy_book_asks_first_and_cancel_writes_nothing(tmp_path) -> None:
    from openpyxl import load_workbook

    from ui.widgets.confirm_dialog import ConfirmDialog

    f = make_lossy_xlsx(tmp_path / "嵌入.xlsx")
    before = f.read_bytes()
    page = _page()
    page.open_path(str(f))
    page._table.item(0, 1).setText("1300")                                    # noqa: SLF001
    assert page._dirty                                                        # noqa: SLF001
    page._save()                                                              # noqa: SLF001
    dlg = page._last_confirm                                                  # noqa: SLF001
    assert isinstance(dlg, ConfirmDialog)
    assert ps.body_text(dlg) == "这份表里的格子里的 1 张图片（WPS 嵌入）存不进去，照样保存？"   # 2026-10-15 只留问题
    assert f.read_bytes() == before and page._dirty, "取消了还把文件写了 / 把改动丢了"   # noqa: SLF001
    assert not list(tmp_path.glob("*.bak.xlsx"))

    # 人点了「照样保存」：真写、真备份、数字按数字写
    page._exec_dialogs = True                                                 # noqa: SLF001
    page._run_confirm = lambda dlg: True                                    # noqa: SLF001
    page._save()                                                              # noqa: SLF001
    assert not page._dirty                                                    # noqa: SLF001
    assert load_workbook(str(f))["料单"]["B1"].value == 1300
    assert list(tmp_path.glob("*.bak.xlsx"))


def test_the_ai_tool_refuses_to_edit_a_lossy_book(tmp_path, monkeypatch) -> None:
    from bll.ai import tools
    from bll.store import blobs, db

    f = make_lossy_xlsx(tmp_path / "嵌入.xlsx")
    before = f.read_bytes()
    conn = db.connect(str(tmp_path / "erpf.db"))
    try:
        fid = conn.execute("INSERT INTO files(sha256, src_path, doc_kind) VALUES(?,?,?)",
                           ("x", str(f), "material_list")).lastrowid
        monkeypatch.setattr(blobs, "resync_if_changed", lambda *a, **k: (_ for _ in ()).throw(AssertionError("拒了还回传")))
        said = tools._excel_set_cells(conn, {"file_id": fid, "sheet": "料单",               # noqa: SLF001
                                             "cells": [{"cell": "B1", "value": 1300}]})
    finally:
        conn.close()
    assert said == "这份表里的格子里的 1 张图片（WPS 嵌入）程序存不进去，没有改。"
    assert f.read_bytes() == before


def test_double_clicking_an_image_cell_opens_the_preview(tmp_path) -> None:
    from ui.widgets.doc_viewer import DocPreviewDialog

    f = make_lossy_xlsx(tmp_path / "嵌入.xlsx")
    page = _page()
    page.open_path(str(f))
    page._on_cell_double_clicked(0, 1)                                        # noqa: SLF001 - 没图的格子不开
    assert page._last_preview is None                                         # noqa: SLF001
    page._on_cell_double_clicked(0, 2)                                        # noqa: SLF001
    dlg = page._last_preview                                                  # noqa: SLF001
    assert isinstance(dlg, DocPreviewDialog) and dlg.windowTitle().startswith("预览：嵌入.xlsx")
    assert dlg.viewer.has_image()
    dlg.done(0)
    _settle()


def test_sheet_image_returns_the_original_bytes(tmp_path) -> None:
    from bll.excel.session import sheet_image

    f = make_lossy_xlsx(tmp_path / "嵌入.xlsx")
    data, said = sheet_image(f, "料单", "cell:ID_6B0C5D6F")
    assert data == png_1x1() and said == ""
    data, said = sheet_image(f, "料单", "cell:ID_没有")
    assert data is None and "找不到" in said
    g = _book_with_floating_image(tmp_path / "带图.xlsx")
    data, said = sheet_image(g, "料单", "float:0")
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and said == ""
    assert sheet_image(g, "料单", "float:5")[0] is None
    assert sheet_image(g, "料单", "什么")[0] is None


def test_shapes_wmf_and_form_controls_count_as_lossy(tmp_path) -> None:
    from openpyxl import Workbook

    from bll.excel.session import inspect_book, lossy_parts

    f = tmp_path / "图形.xlsx"
    wb = Workbook()
    wb.active["A1"] = 1
    wb.save(str(f))
    drawing = ('<?xml version="1.0" encoding="UTF-8"?>'
               '<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"'
               ' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
               '<xdr:twoCellAnchor><xdr:sp><xdr:nvSpPr/></xdr:sp></xdr:twoCellAnchor>'
               '<xdr:twoCellAnchor><xdr:cxnSp/></xdr:twoCellAnchor>'
               '<xdr:oneCellAnchor><xdr:pic/></xdr:oneCellAnchor></xdr:wsDr>')
    with zipfile.ZipFile(str(f), "a") as z:
        z.writestr("xl/drawings/drawing1.xml", drawing)
        z.writestr("xl/media/image1.wmf", b"\xd7\xcd\xc6\x9a" + b"\x00" * 16)
        z.writestr("xl/ctrlProps/ctrlProp1.xml", "<formControlPr/>")
    assert lossy_parts(f) == ["2 个图形", "1 张 WMF / EMF 格式的图", "1 个表单控件"]
    info, _ = inspect_book(f)
    assert info["lossy"] == lossy_parts(f)
    plain = tmp_path / "素.xlsx"
    wb.save(str(plain))
    assert lossy_parts(plain) == []
    assert lossy_parts(tmp_path / "不在.xlsx") == []
