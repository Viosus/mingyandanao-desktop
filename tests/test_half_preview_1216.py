"""双击任何文件默认半屏预览（2026-12-16 用户：「双击任何文件以后默认半屏预览」）。

锁住几条：
- 各处预览进同一扇**不模态**的右半屏窗（`ui/widgets/half_preview.py`），再预览别的在同一扇里换着看；
- 露面时整扇窗落在发起那扇窗所在屏幕工作区的右半边；
- 换文件先停上一份的渲染线程，关窗 / `close_all` 之后渲染线程停了、窗收了；
- 窗不模态，点亮了几处等找字跑完再交回去（`on_highlight`），不说「没找到」的假话；
- 资源页 Excel 照旧双击进 Excel 编辑页（用户同日拍板这一支不改）；PDF / Word 进半屏窗、不留模态窗；
- 每个文件框双击都能预览；对话里做好的文件卡片双击也进这扇窗；壳层关窗时收掉它。
全部离屏（`exec_=False` 只建不露面；要看位置的那几条在离屏平台上真 `show()`，不碰真桌面）。
"""

from __future__ import annotations

import os
import time
from pathlib import Path

# 这一份要是全进程第一个建 QApplication 的，不写这句就落在真桌面上（windows 平台），要 show 的那几条会真弹到用户桌面上
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QWidget  # noqa: E402

_app = QApplication.instance() or QApplication([])

ROOT = Path(__file__).resolve().parents[1]


def _pdf(path: Path) -> Path:
    from tests.test_orders_workbench_offscreen import _minimal_pdf

    _minimal_pdf(path)
    return path


def _png(path: Path) -> Path:
    QImage(64, 48, QImage.Format.Format_RGB32).save(str(path))
    return path


def _pdf_ok() -> bool:
    from ui.widgets.pdf_viewer import available

    return bool(available()[0])


def _spin(pred, seconds: float = 5.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        _app.processEvents()
        if pred():
            return True
        time.sleep(0.01)
    return bool(pred())


@pytest.fixture(autouse=True)
def _no_preview_left():
    from ui.widgets import half_preview

    half_preview.close_all()
    yield
    half_preview.close_all()


def _running_workers() -> list:
    from ui.widgets import doc_viewer

    return [w for w in list(doc_viewer._WORKERS) if doc_viewer._alive(w) and w.isRunning()]   # noqa: SLF001


# ---------------------------------------------------------------- 同一扇窗、换着看

def test_pdf_then_image_then_table_then_text_reuse_one_window(tmp_path) -> None:
    if not _pdf_ok():
        pytest.skip("这台机器缺 PDF 渲染库")
    from activity import file_preview
    from ui.widgets import half_preview

    host = QWidget()
    ok, said, _note = file_preview.show_pdf(host, _pdf(tmp_path / "合同.pdf"), name="冠鲁合同.pdf", exec_=False)
    first = half_preview.current()
    assert ok and said == "已预览 冠鲁合同.pdf"
    assert first is not None and first.isHidden() and first.kind() == "pdf" and first.page_count() == 1
    assert first.windowTitle() == "预览：冠鲁合同.pdf"
    assert not isinstance(first, QDialog), "半屏预览窗不是模态对话框"

    ok, said = file_preview.show_image(host, _png(tmp_path / "照片.png"), exec_=False)
    assert ok and said == "已预览 照片.png"
    assert half_preview.current() is first and first.kind() == "image"
    assert first.viewer._worker is None and not _running_workers()            # noqa: SLF001  上一份的渲染线程停了

    from openpyxl import Workbook

    wb = Workbook()
    wb.active["A1"] = "玻璃编号"
    wb.active["B2"] = 12
    xlsx = tmp_path / "料单.xlsx"
    wb.save(xlsx)
    assert file_preview.show_preview(host, str(xlsx), name="客户料单.xlsx", exec_=False) == "已预览 客户料单.xlsx"
    assert half_preview.current() is first and first.kind() == "table"
    assert first.tables and first.tables[0].item(0, 0).text() == "玻璃编号"
    assert first.tables[0].editTriggers() == first.tables[0].EditTrigger.NoEditTriggers

    from docx import Document

    d = Document()
    d.add_paragraph("加工要求：精磨四边")
    docx = tmp_path / "说明.docx"
    d.save(str(docx))
    assert file_preview.show_preview(host, str(docx), exec_=False) == "已预览 说明.docx"
    assert half_preview.current() is first and first.kind() == "text"
    assert "精磨四边" in first.text.toPlainText() and first.tables == [] and first.tabs is None


def test_cad_and_unknown_files_do_not_open_the_window(monkeypatch, tmp_path) -> None:
    from activity import file_preview
    from ui.widgets import half_preview

    monkeypatch.setattr("bll.files_open.open_in_cad", lambda p: (True, "已交给 CAD"))
    monkeypatch.setattr("bll.files_open.open_file", lambda p: (True, "已用电脑上的程序打开"))
    dxf = tmp_path / "图.dxf"
    dxf.write_text("0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n", encoding="utf-8")
    assert file_preview.show_preview(None, str(dxf), exec_=False) == "已交给 CAD"
    zip_ = tmp_path / "资料.zip"
    zip_.write_bytes(b"PK\x05\x06" + b"\x00" * 18)
    assert file_preview.show_preview(None, str(zip_), exec_=False) == "已用电脑上的程序打开"
    assert half_preview.current() is None


# ---------------------------------------------------------------- 摆在右半边、关了线程停

def test_shown_window_sits_on_the_right_half_of_the_screen(tmp_path) -> None:
    from activity import file_preview
    from ui.widgets import half_preview

    host = QWidget()
    host.resize(900, 700)
    ok, _said = file_preview.show_image(host, _png(tmp_path / "照片.png"), exec_=True)
    win = half_preview.current()
    assert ok and win is not None and not win.isHidden()
    avail = win.screen().availableGeometry()
    half_x = avail.x() + avail.width() // 2
    frame = win.frameGeometry()
    assert abs(frame.left() - half_x) <= 1 and abs(frame.right() - avail.right()) <= 1, (frame, avail)
    assert abs(frame.top() - avail.top()) <= 1 and abs(frame.bottom() - avail.bottom()) <= 1, (frame, avail)
    assert half_preview.right_half(avail).width() == avail.width() - avail.width() // 2

    # 人挪过之后再换一份：不挪它
    win.move(win.x() - 50, win.y())
    moved = win.geometry()
    file_preview.show_image(host, _png(tmp_path / "第二张.png"), exec_=True)
    assert half_preview.current() is win and win.geometry() == moved


def test_closing_stops_the_render_thread_and_drops_the_window(tmp_path) -> None:
    if not _pdf_ok():
        pytest.skip("这台机器缺 PDF 渲染库")
    from activity import file_preview
    from ui.widgets import half_preview

    host = QWidget()
    ok, _said, _note = file_preview.show_pdf(host, _pdf(tmp_path / "合同.pdf"), exec_=True)
    win = half_preview.current()
    assert ok and win is not None and not win.isHidden()
    worker = win.viewer._worker                                              # noqa: SLF001
    assert worker is not None and worker.isRunning()
    win.close()
    assert not worker.isRunning(), "关窗之后渲染线程还在跑"
    assert half_preview.current() is None

    file_preview.show_pdf(host, _pdf(tmp_path / "又一份.pdf"), exec_=True)
    worker = half_preview.current().viewer._worker                           # noqa: SLF001
    half_preview.close_all()
    assert half_preview.current() is None and not worker.isRunning()


def test_the_owner_window_changing_starts_a_fresh_window(tmp_path) -> None:
    from activity import file_preview
    from ui.widgets import half_preview

    a, b = QWidget(), QWidget()
    file_preview.show_image(a, _png(tmp_path / "甲.png"), exec_=False)
    first = half_preview.current()
    file_preview.show_image(b, _png(tmp_path / "乙.png"), exec_=False)
    second = half_preview.current()
    assert second is not first and second.parentWidget() is b
    assert first._closing                                                     # noqa: SLF001  旧的那扇收了


# ---------------------------------------------------------------- 点亮：窗不模态，跑完再交回去

def test_highlight_note_comes_back_after_the_find_finishes(tmp_path) -> None:
    if not _pdf_ok():
        pytest.skip("这台机器缺 PDF 渲染库")
    from activity import file_preview

    got: list = []
    ok, said, note = file_preview.show_pdf(None, _pdf(tmp_path / "合同.pdf"), page=1, highlight="找不到的字ZZZ",
                                           exec_=True, later=got.append)
    assert ok and said == "已预览 合同.pdf"
    assert "没在这份 PDF 里找到" not in note, "找字还没跑完就说找不到"
    assert _spin(lambda: bool(got)), "找字跑完没把那半句交回来"
    assert "没在这份 PDF 里找到「找不到的字ZZZ」" in got[0]

    # 不露面（离屏）：当场等它跑完，那半句就在第三格
    ok, _said, note = file_preview.show_pdf(None, _pdf(tmp_path / "二.pdf"), page=1, highlight="BL-503",
                                            exec_=False)
    assert ok and "只停到了页" in note


# ---------------------------------------------------------------- 各处入口

def test_resources_page_excel_still_goes_to_the_editor_and_pdf_opens_half(monkeypatch, tmp_path) -> None:
    from tests.test_orders_workbench_offscreen import _page
    from ui.widgets import half_preview

    page, _ = _page(monkeypatch, tmp_path)
    hops: list = []
    page.navigate.connect(lambda key, params: hops.append((key, params)))
    from openpyxl import Workbook

    xlsx = tmp_path / "料单.xlsx"
    Workbook().save(str(xlsx))
    said = page._preview_file({"src_path": str(xlsx), "archive_path": "", "preview_kind": "excel", "id": 4})  # noqa: SLF001
    assert "Excel 编辑页" in said and hops and hops[-1][0] == "excel"
    assert half_preview.current() is None, "Excel 不进预览窗（用户 2026-12-16 拍板照旧进编辑页）"

    if _pdf_ok():
        page._exec_dialogs = True                                             # noqa: SLF001  离屏平台上真 show
        pdf = _pdf(tmp_path / "缓存哈希名.pdf")
        said = page._show_fetched({"id": 7, "file_name": "冠鲁合同.pdf"}, "pdf", str(pdf), "")   # noqa: SLF001
        win = half_preview.current()
        assert said == "已预览 冠鲁合同.pdf", said
        assert win is not None and not win.isHidden() and win.windowTitle() == "预览：冠鲁合同.pdf"
        assert [d for d in page.findChildren(QDialog) if d.isVisible()] == []


def test_resources_page_excel_without_the_editor_previews_cells(monkeypatch, tmp_path) -> None:
    from tests.test_orders_workbench_offscreen import _page
    from ui.widgets import half_preview

    page, _ = _page(monkeypatch, tmp_path)
    monkeypatch.setattr(page._feat, "ok", lambda key: key != "orders.excel")   # noqa: SLF001
    from openpyxl import Workbook

    wb = Workbook()
    wb.active["A1"] = "编号"
    xlsx = tmp_path / "料单.xlsx"
    wb.save(xlsx)
    said = page._preview_file({"src_path": str(xlsx), "archive_path": "", "preview_kind": "excel", "id": 4,  # noqa: SLF001
                               "file_name": "客户料单.xlsx"})
    win = half_preview.current()
    assert "已预览 客户料单.xlsx" in said and win is not None and win.kind() == "table"


def test_deliver_double_click_previews_a_text_file_half(monkeypatch, tmp_path) -> None:
    """交付页导出记录双击：取回来是看得出的文字 / 表，进半屏窗，不交系统程序（原先一律系统程序）。"""
    from activity.deliver_activity import DeliverActivity
    from bll.store import blobs
    from PySide6.QtWidgets import QTableWidgetItem
    from tests.test_file_fetch_offscreen import _use_temp_db
    from ui.widgets import half_preview

    _use_temp_db(monkeypatch, tmp_path)
    got = tmp_path / "取回的.csv"
    got.write_text("编号,宽,高\nC1,1000,800\n", encoding="utf-8")
    monkeypatch.setattr(blobs, "materialize", lambda conn, row, **kw: (str(got), ""))
    opened: list = []
    monkeypatch.setattr("bll.files_open.open_file", lambda p: (opened.append(str(p)), (True, "已打开"))[1])
    page = DeliverActivity()
    page._exec_dialogs = False                                                 # noqa: SLF001
    page._rows = [{"id": 42, "file_name": "分单.csv", "src_path": "D:/别的机器/分单.csv"}]   # noqa: SLF001
    page._table.setRowCount(1)                                                 # noqa: SLF001
    item = QTableWidgetItem("x")
    page._table.setItem(0, 0, item)                                            # noqa: SLF001
    page._open_row(item)                                                       # noqa: SLF001
    assert _spin(lambda: half_preview.current() is not None)
    win = half_preview.current()
    assert opened == [] and win.kind() in ("table", "text") and win.windowTitle() == "预览：分单.csv"


def test_every_file_box_previews_on_double_click() -> None:
    """2026-12-16 起每个文件框都给了 `preview_handler`（核对、AI审单、报价、整理的空白表、眼睛新建文件夹）。"""
    for rel, needle in (("activity/check_activity.py", "box.preview_handler = box_handler(self)"),
                        ("activity/audit_activity.py", "self._box.preview_handler = box_handler(self)"),
                        ("activity/quote_workbench.py", "self._box.preview_handler = box_handler(self._host)"),
                        ("activity/format_activity.py", "self._tpl_box.preview_handler = self._preview_file"),
                        ("activity/format_activity.py", "self._src_box.preview_handler = self._preview_file"),
                        ("activity/eye_new_folder.py", "self._box.preview_handler = box_handler(self)")):
        assert needle in (ROOT / rel).read_text(encoding="utf-8"), f"{rel} 的文件框双击不预览"


def test_check_box_double_click_previews(monkeypatch, tmp_path) -> None:
    from activity.check_activity import CheckActivity
    from ui.widgets import half_preview

    page = CheckActivity()
    page._exec_dialogs = False                                                # noqa: SLF001
    box = page._boxes[0]                                                      # noqa: SLF001
    said: list = []
    box.notice.connect(said.append)
    png = _png(tmp_path / "照片.png")
    box._on_row_opened(str(png))                                              # noqa: SLF001
    assert said == ["已预览 照片.png"] and half_preview.current() is not None


def test_chat_file_card_double_click_previews(tmp_path) -> None:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from ui.widgets import half_preview
    from ui.widgets.file_drop import FileResultCard

    card = FileResultCard("合同照片.png", "", path=str(_png(tmp_path / "x.png")))
    card.exec_preview = False
    QTest.mouseDClick(card, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(5, 5))
    win = half_preview.current()
    assert win is not None and win.kind() == "image" and win.windowTitle() == "预览：合同照片.png"
    assert card.preview() == "已预览 合同照片.png"

    gone = FileResultCard("没了.pdf", "", path=str(tmp_path / "没了.pdf"))
    assert "已经不在了" in gone.preview()


def test_shell_close_collects_the_preview_window() -> None:
    src = (ROOT / "activity" / "main_window.py").read_text(encoding="utf-8")
    body = src[src.index("def closeEvent("):]
    assert "half_preview.close_all()" in body
    assert body.index("half_preview.close_all()") < body.index("stop_child_threads(self)")


def test_the_window_never_writes_files() -> None:
    """同 `doc_viewer`：看的时候亮着、画着，文件一个字节不动——这一份里没有写文件的路。"""
    src = (ROOT / "ui" / "widgets" / "half_preview.py").read_text(encoding="utf-8")
    for bad in ("write_bytes", "write_text", ".save(", "open(", "shutil", "add_annot"):
        assert bad not in src, bad
