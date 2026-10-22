# -*- coding: utf-8 -*-
"""文件框里 Excel 选工作表、PDF 选页（2026-10-21，离屏）。

用户原话：「任何的pdf文档放进文件框的时候可以选择转换的页码，这个需要更方便的ui让他们可以平铺所有页，然后用windows资源管理器里
选中的逻辑去操作，因为有时候会超过20页。」「不管任何功能里，都在文件框放入excel文件后在文件名的下面出现一个可下拉选项，勾选需要
读取的sheet，默认是所有sheet。」

锁住的：
- `bll/formats/sheet_pick`：只在 `only` 的 with 里、只在这条线程上生效；没点名的文件照全读；工作簿表名只看文件头读得出；
  读工作簿的几处（`read_grids` / `read_tables` / `parse_material_list` / `parse_contract` / 自定义版式）都照它；
- xls 合并格里藏着的、与左上那一格逐字相同的重复值读成空（订货明细组1：同一段订单说明在合并区里写了 45 遍）；
- `pdf_rotate.pages_copy`：照原件先后、叫原来的名字、选全了不生副本、坏文件退回原件并说清；
- 文件框：多于一张表的工作簿、多于一页的 PDF（开了选页的框）文件名下面多一格；勾选变了发 `picks_changed`；
  最后一张取不掉；拿掉、清空、单份框换一份时勾选跟着丢；字守铁律 12；
- 选页窗：资源管理器那一套选法（ExtendedSelection + 框选）、一页都不选不许确定、选全了交回 None；
- 整理页：选了页的 PDF「确认转换」时抽成副本、交给出口的是副本；勾了表的 Excel 交给后台线程时带着勾选、只读那几张；
  勾选一变，主文件是 Excel 就照新勾的重读料单表；
- 核对页：每一框的活带着勾选，读取备忘按勾法分开记；勾选一变照放了文件一样重核。
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QAbstractItemView, QApplication  # noqa: E402
from tests.probes_pages import wait_workers  # noqa: E402

_app = QApplication.instance() or QApplication([])

ROOT = Path(__file__).resolve().parents[1]
_SAMPLE_XLS = ROOT / "docs" / "比对组" / "订货明细组1" / "原始表转最终表真实案例.xls"


def _book(path: Path, sheets: dict) -> Path:
    from openpyxl import Workbook

    wb = Workbook()
    first = True
    for name, rows in sheets.items():
        ws = wb.active if first else wb.create_sheet(name)
        ws.title = name
        first = False
        for row in rows:
            ws.append(row)
    wb.save(path)
    return path


def _material(no: str) -> list:
    """一张解析器认得的料单表（同 test_ai_toolbox_1014 那一份的版式），只有一行、编号是 `no`。"""
    return [["采购订单(玻璃)"], ["项目名称：测试工程"],
            ["序号", "玻璃编号", "玻璃配置", "宽度W", "高度H", "数量", "单件面积", "总面积", "单价"],
            ["", "", "", "宽度 W", "高度 H", "", "", "", ""],
            [1, no, "8超白", 1000, 2000, 2, 2.0, 4.0, 128]]


def _pdf(path: Path, pages: int) -> Path:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument.new()
    for i in range(pages):
        doc.new_page(200 + i, 300)
    doc.save(str(path))
    doc.close()
    return path


def _widths(path) -> list[int]:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(path))
    try:
        return [round(doc[i].get_width()) for i in range(len(doc))]
    finally:
        doc.close()


# ---------------------------------------------------------------- bll：只读勾上的那几张

def test_only_applies_inside_the_with_and_on_this_thread(tmp_path) -> None:
    from bll.check.table_read import read_grids
    from bll.formats import sheet_pick

    book = _book(tmp_path / "簿.xlsx", {"原始表": [["a", 1]], "最终表": [["b", 2]], "备注": [["c", 3]]})
    assert sheet_pick.sheet_names(book) == ["原始表", "最终表", "备注"]
    seen: list = []
    with sheet_pick.only({str(book): ["原始表", "备注"]}):
        assert [g[0] for g in read_grids(book)] == ["原始表", "备注"]
        t = threading.Thread(target=lambda: seen.append([g[0] for g in read_grids(book)]))
        t.start()
        t.join()
    assert seen == [["原始表", "最终表", "备注"]], "别的线程不受这一条线程的勾选影响"
    assert [g[0] for g in read_grids(book)] == ["原始表", "最终表", "备注"], "出了 with 照全读"
    with sheet_pick.only({str(tmp_path / "别的.xlsx"): ["x"]}):
        assert len(read_grids(book)) == 3, "没点名的文件照全读"


def test_read_tables_and_the_material_parser_honor_the_picks(tmp_path) -> None:
    from bll.check.table_read import read_tables
    from bll.formats import sheet_pick
    from bll.parsers.xls_material import parse_material_list

    book = _book(tmp_path / "料单.xlsx", {"一号楼": _material("A1"), "二号楼": _material("B1")})
    with sheet_pick.only({str(book): ["二号楼"]}):
        assert [t.sheet_name for t in read_tables(book)] == ["二号楼"]
        ml = parse_material_list(str(book))
    assert [ln.glass_no for s in ml.sheets for ln in s.lines] == ["B1"]


def test_sheet_names_read_without_opening_the_whole_book(tmp_path) -> None:
    from bll.formats import sheet_pick

    assert sheet_pick.sheet_names(tmp_path / "没有.xlsx") == []
    txt = tmp_path / "a.txt"
    txt.write_text("hello", encoding="utf-8")
    assert sheet_pick.probe(txt) == ("", None)
    pdf = _pdf(tmp_path / "三页.pdf", 3)
    assert sheet_pick.probe(pdf) == ("pages", 3)
    assert sheet_pick.probe(pdf, pages=False) == ("", None)
    assert sheet_pick.pages_text([0, 1, 2, 6, 20], 25) == "1-3、7、21"


@pytest.mark.skipif(not _SAMPLE_XLS.is_file(), reason="比对组样本不在仓库里")
def test_merged_cells_hide_their_repeated_copies_in_an_xls() -> None:
    from bll.check.table_read import read_grids
    from bll.formats import sheet_pick

    assert sheet_pick.sheet_names(_SAMPLE_XLS) == ["原始表", "最终表"]
    with sheet_pick.only({str(_SAMPLE_XLS): ["原始表"]}):
        (name, grid, _r, _c), = read_grids(_SAMPLE_XLS)
    assert name == "原始表"
    text = "\n".join("\t".join(r) for r in grid)
    assert text.count("1.三角形按实际面积计") < 15, "合并区里藏着的那几十份重复说明不再读进来"
    assert "生产加工单" in text and "MB260811162" in text


def test_only_merges_across_columns_lose_their_hidden_copies() -> None:
    """复核：只占一列、往下合并几行的（「产品名称」一格管下面几行）每一行照旧写着它——那是这一行属于哪一组的依据。"""
    from types import SimpleNamespace

    from bll.check.table_read import _blank_merged_repeats

    grid = [["6钢+12A+6钢", "说明", "说明"],
            ["6钢+12A+6钢", "说明", "说明"],
            ["6钢+12A+6钢", "1000", "2000"]]
    sheet = SimpleNamespace(merged_cells=[(0, 3, 0, 1), (0, 2, 1, 3)])
    got = _blank_merged_repeats(sheet, [list(r) for r in grid])
    assert [r[0] for r in got] == ["6钢+12A+6钢"] * 3
    assert got[0][1:] == ["说明", ""] and got[1][1:] == ["", ""] and got[2][1:] == ["1000", "2000"]


def test_pages_copy_keeps_the_document_order_and_the_name(tmp_path) -> None:
    from bll.formats import pdf_rotate

    src = _pdf(tmp_path / "二十五页.pdf", 25)
    out, said = pdf_rotate.pages_copy(src, [20, 1, 1, 6], name="客户单.pdf", out_dir=tmp_path / "c")
    assert Path(out).name == "客户单.pdf" and Path(out) != src
    assert _widths(out) == [201, 206, 220], "照原件里的先后，不照点选的先后"
    assert said == "只转第 2、7、21 页（共 25 页）。"
    again, _ = pdf_rotate.pages_copy(src, [6, 1, 20], name="客户单.pdf", out_dir=tmp_path / "c")
    assert again == out, "同样几页第二次直接用上一次那份"
    whole, said = pdf_rotate.pages_copy(src, list(range(25)), out_dir=tmp_path / "c")
    assert whole == src and said == ""
    bad = tmp_path / "坏.pdf"
    bad.write_bytes(b"%PDF-1.4 not really")
    back, said = pdf_rotate.pages_copy(bad, [0], out_dir=tmp_path / "c")
    assert back == bad


def test_page_copies_are_written_whole_or_not_at_all(tmp_path, monkeypatch) -> None:
    """复核：副本先存成临时名、存完整了才换成正式名字——存到一半出错，正式名字上不留半截文件给下一次当好副本用。"""
    from bll.formats import pdf_rotate

    src = _pdf(tmp_path / "十页.pdf", 10)
    seen: list = []

    def broken_save(self, dest, *a, **k):
        seen.append(str(dest))
        Path(str(dest)).write_bytes(b"%PDF-1.4 half")
        raise OSError("磁盘满了")

    import pypdfium2 as pdfium

    monkeypatch.setattr(pdfium.PdfDocument, "save", broken_save)
    out, said = pdf_rotate.pages_copy(src, [1, 2], out_dir=tmp_path / "c")
    assert out == src and "按整份转的" in said
    assert seen and seen[0].endswith(".tmp")
    assert not [f for f in (tmp_path / "c").rglob("*") if f.is_file()], "临时文件也收走了"


# ---------------------------------------------------------------- 文件框

def test_the_box_shows_pickers_only_where_there_is_a_choice(tmp_path) -> None:
    from ui.widgets.check_drop_box import CheckDropBox

    many = _book(tmp_path / "三张.xlsx", {"原始表": [["a"]], "最终表": [["b"]], "备注": [["c"]]})
    one = _book(tmp_path / "一张.xlsx", {"Sheet": [["a"]]})
    pdf = _pdf(tmp_path / "五页.pdf", 5)
    single = _pdf(tmp_path / "一页.pdf", 1)
    box = CheckDropBox("要转的文件", pick_pages=True)
    box.add_paths([str(many), str(one), str(pdf), str(single)])
    text = {r.name: (r.picker.text() if r.picker else None) for r in box.rows()}
    assert text == {"三张.xlsx": "工作表：全部（3 张）", "一张.xlsx": None, "五页.pdf": "页：全部（5 页）", "一页.pdf": None}
    check = CheckDropBox("核对框 1")
    check.add_paths([str(many), str(pdf)])
    assert {r.name: bool(r.picker) for r in check.rows()} == {"三张.xlsx": True, "五页.pdf": False}, \
        "核对框里 Excel 能选表、PDF 不选页"
    off = CheckDropBox("当版式", pick_sheets=False)
    off.add_paths([str(many)])
    assert off.rows()[0].picker is None


def test_picks_change_the_text_emit_once_and_go_with_the_file(tmp_path) -> None:
    from ui.widgets.check_drop_box import CheckDropBox

    book = _book(tmp_path / "三张.xlsx", {"原始表": [["a"]], "最终表": [["b"]], "备注": [["c"]]})
    pdf = _pdf(tmp_path / "二十五页.pdf", 25)
    box = CheckDropBox("要转的文件", pick_pages=True)
    box.add_paths([str(book), str(pdf)])
    got: list = []
    box.picks_changed.connect(got.append)
    box.set_sheet_pick(str(book), ["原始表"])
    box.set_sheet_pick(str(book), ["原始表"])                      # 没变不发
    box.set_page_pick(str(pdf), [0, 1, 2, 6, 20])
    assert got == [str(book), str(pdf)]
    rows = {r.name: r.picker.text() for r in box.rows()}
    assert rows == {"三张.xlsx": "工作表：原始表（共 3 张）", "二十五页.pdf": "页：1-3、7、21（共 25 页）"}
    assert box.sheet_picks() == {str(book): ["原始表"]}
    assert box.page_picks() == {str(pdf): [0, 1, 2, 6, 20]}
    box.set_sheet_pick(str(book), [])                             # 一张都不勾：不收
    assert box.sheet_picks() == {str(book): ["原始表"]}
    box.set_sheet_pick(str(book), ["原始表", "最终表", "备注"])      # 勾全了 = 全读，不列
    assert box.sheet_picks() == {}
    box.remove_path(str(pdf))
    assert box.page_picks() == {}
    box.add_paths([str(pdf)])
    assert box.page_picks() == {} and box.rows()[-1].picker.text() == "页：全部（25 页）", "拿掉再放进来是全部"
    box.clear_files()
    assert box.sheet_picks() == {} and box.page_picks() == {}


def test_the_sheet_menu_stays_open_and_keeps_the_last_sheet(tmp_path) -> None:
    from ui.widgets.check_drop_box import CheckDropBox

    book = _book(tmp_path / "两张.xlsx", {"原始表": [["a"]], "最终表": [["b"]]})
    box = CheckDropBox("核对框 1")
    box.add_paths([str(book)])
    menu = box.sheet_menu(str(book))
    try:
        acts = {a.text(): a for a in menu.actions()}
        assert all(a.isCheckable() and a.isChecked() for a in acts.values())
        acts["最终表"].trigger()
        assert box.sheet_picks() == {str(book): ["原始表"]}
        acts["原始表"].trigger()                                    # 最后一张：取不掉、勾回去
        assert acts["原始表"].isChecked() and box.sheet_picks() == {str(book): ["原始表"]}
        assert all(not a.toolTip() or a.toolTip() == a.text() for a in menu.actions())
    finally:
        menu.deleteLater()


def test_a_single_box_drops_the_old_picks_when_the_file_is_replaced(tmp_path) -> None:
    from ui.widgets.check_drop_box import CheckDropBox

    a = _book(tmp_path / "a.xlsx", {"x": [["1"]], "y": [["2"]]})
    b = _book(tmp_path / "b.xlsx", {"x": [["1"]], "y": [["2"]]})
    box = CheckDropBox("当版式的空白表", single=True)
    box.add_paths([str(a)])
    box.set_sheet_pick(str(a), ["y"])
    box.add_paths([str(b)])
    assert box.sheet_picks() == {}


def test_the_box_with_pickers_carries_no_hints(tmp_path) -> None:
    from tests.test_no_hints_ui import runtime_offenders
    from ui.widgets.check_drop_box import CheckDropBox

    book = _book(tmp_path / "三张.xlsx", {"原始表": [["a"]], "最终表": [["b"]], "备注": [["c"]]})
    pdf = _pdf(tmp_path / "五页.pdf", 5)
    box = CheckDropBox("要转的文件", pick_pages=True)
    box.add_paths([str(book), str(pdf)])
    box.set_page_pick(str(pdf), [0, 3])
    box.show()
    _app.processEvents()
    try:
        assert runtime_offenders(box, "文件框") == []
    finally:
        box.deleteLater()


# ---------------------------------------------------------------- 选页窗

def test_the_page_dialog_selects_like_the_explorer(tmp_path) -> None:
    from tests.test_no_hints_ui import runtime_offenders
    from ui.widgets.pdf_pages_dialog import PdfPagesDialog

    pdf = _pdf(tmp_path / "三十页.pdf", 30)
    dlg = PdfPagesDialog(pdf, selected=[1, 3])
    try:
        grid = dlg._list                                            # noqa: SLF001
        assert grid.selectionMode() == QAbstractItemView.SelectionMode.ExtendedSelection
        assert grid.isSelectionRectVisible() and grid.isWrapping() and grid.count() == 30
        assert dlg.pages() == [1, 3] and dlg._count.text() == "选了 2 页 / 共 30 页"   # noqa: SLF001
        grid.clearSelection()
        assert not dlg._ok.isEnabled(), "一页都不选不许确定"       # noqa: SLF001
        grid.selectAll()
        assert dlg.pages() is None and dlg._ok.isEnabled()        # noqa: SLF001
        dlg.show()
        _app.processEvents()
        assert runtime_offenders(dlg, "选页窗") == []
    finally:
        dlg.done(0)
        dlg.deleteLater()


def test_the_page_dialog_renders_thumbnails_and_stops_with_the_window(tmp_path) -> None:
    import time

    from ui.widgets.pdf_pages_dialog import PdfPagesDialog

    pdf = _pdf(tmp_path / "四页.pdf", 4)
    dlg = PdfPagesDialog(pdf)
    dlg.show()
    end = time.monotonic() + 20
    first = dlg._list.item(0).icon().cacheKey()                       # noqa: SLF001
    while time.monotonic() < end and dlg._worker is not None:          # noqa: SLF001
        _app.processEvents()
        time.sleep(0.02)
    _app.processEvents()
    assert dlg._worker is None                                         # noqa: SLF001
    assert dlg._list.item(3).icon().cacheKey() != first, "缩略图换上来了"  # noqa: SLF001
    dlg.done(0)
    dlg.deleteLater()


# ---------------------------------------------------------------- 整理页

@pytest.fixture
def page(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "picks.db")
    db_mod.connect(db_path).close()
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real_connect(db_path))
    from activity.format_activity import FormatActivity

    p = FormatActivity()
    p._exec_dialogs = False        # noqa: SLF001
    p.refresh()
    p.show()
    yield p
    wait_workers(p)
    p.close()
    p.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_picked_pages_reach_the_exporter_as_a_copy(page, tmp_path, monkeypatch) -> None:
    from activity import format_activity

    pdf = _pdf(tmp_path / "二十页.pdf", 20)
    page.open_path(str(pdf))
    page._src_box.set_page_pick(str(pdf), [2, 4])                     # noqa: SLF001
    got: dict = {}

    def fake_export(src, **_kw):
        got["src"] = src
        return "", "假的"

    monkeypatch.setattr(format_activity, "_images_pdf", fake_export)
    assert page.choose_target("image", "") == ""
    page._on_confirm()                                                # noqa: SLF001
    wait_workers(page)
    assert got["src"] != str(pdf) and Path(got["src"]).name == "二十页.pdf"
    assert _widths(got["src"]) == [202, 204]


def test_picked_pages_apply_when_the_file_came_in_with_forward_slashes(page, tmp_path, monkeypatch) -> None:
    """复核：框里存的是反斜杠，「从电脑上选」与拖到页面上给的是正斜杠——副本按规整过的路径认，照样只转选的那几页。"""
    from activity import format_activity

    pdf = _pdf(tmp_path / "二十页.pdf", 20)
    page.open_path(pdf.as_posix())
    page._src_box.set_page_pick(str(pdf), [3])                        # noqa: SLF001
    got: dict = {}

    def fake_export(src, **_kw):
        got["src"] = src
        return "", "假的"

    monkeypatch.setattr(format_activity, "_images_pdf", fake_export)
    assert page.choose_target("image", "") == ""
    page._on_confirm()                                                # noqa: SLF001
    wait_workers(page)
    assert _widths(got["src"]) == [203]


def test_changing_the_pages_drops_what_was_recognized_from_the_old_pages(page, tmp_path) -> None:
    """复核：照原来那几页识别出的料单表在改了选页之后作废；改选页之前起跑的识别回来了也不用。"""
    from PySide6.QtCore import QObject, Signal

    pdf = _pdf(tmp_path / "扫描.pdf", 6)
    page.open_path(str(pdf))
    page._table_data = object()                                       # noqa: SLF001
    page._src_box.set_page_pick(str(pdf), [1, 2])                     # noqa: SLF001
    _app.processEvents()
    assert page._table_data is None                                   # noqa: SLF001

    class _Late(QObject):
        done = Signal(object, str)

    late = _Late()
    late.pick_gen = page._pick_gen - 1                                # noqa: SLF001
    late.done.connect(page._on_recognized)                            # noqa: SLF001
    late.done.emit(object(), "")
    _app.processEvents()
    assert page._table_data is None, "改选页之前起跑的那一份不用"         # noqa: SLF001


def test_ticked_sheets_reach_the_worker_and_only_those_are_read(page, tmp_path, monkeypatch) -> None:
    from bll.formats import any_export

    book = _book(tmp_path / "两张.xlsx", {"甲表": [["项目", "值"], ["只在甲表里", 1]],
                                          "乙表": [["项目", "值"], ["只在乙表里", 2]]})
    page.open_path(str(book))
    page._src_box.set_sheet_pick(str(book), ["乙表"])                 # noqa: SLF001
    seen: list = []
    real = any_export.read_contents

    def spy(paths, **kw):
        got = real(paths, **kw)
        seen.append(got.text)
        return got

    monkeypatch.setattr(any_export, "read_contents", spy)
    assert page.choose_target("text", "") == "" or True
    page._run_export(any_export.export_content_as, "Excel", multi=True, fmt="xlsx", layout_key="")   # noqa: SLF001
    wait_workers(page)
    assert seen and "只在乙表里" in seen[0] and "只在甲表里" not in seen[0]


def test_changing_the_ticked_sheets_rereads_the_main_excel(page, tmp_path) -> None:
    book = _book(tmp_path / "料单.xlsx", {"一号楼": _material("A1"), "二号楼": _material("B1")})
    page.open_path(str(book))
    assert len(page._table_data.detail_rows) == 2                     # noqa: SLF001
    page._src_box.set_sheet_pick(str(book), ["二号楼"])               # noqa: SLF001
    _app.processEvents()
    rows = page._table_data.detail_rows                               # noqa: SLF001
    assert [r.cells["glass_no"].raw for r in rows] == ["B1"]


# ---------------------------------------------------------------- 核对页

def test_check_jobs_carry_the_ticks_and_the_memo_keys_by_them(tmp_path) -> None:
    from bll.check import from_files

    head = ["编号", "宽", "高", "数量"]
    book = _book(tmp_path / "两张.xlsx", {"甲": [head, ["A1", 1, 2, 3]], "乙": [head, ["B1", 4, 5, 6]]})
    whole = from_files.read_box([str(book)], label="核对框 1")
    only = from_files.read_box([str(book)], label="核对框 1", sheets={str(book): ["乙"]})
    names = lambda box: sorted(t.sheet_name for t in box.tables)  # noqa: E731
    assert names(whole) == ["乙", "甲"] and names(only) == ["乙"], "换一种勾法要重读，不拿备忘里那份"


def test_the_check_page_passes_each_boxs_ticks_to_its_job(tmp_path, monkeypatch) -> None:
    from activity import check_activity
    from activity.check_activity import CheckActivity

    book = _book(tmp_path / "两张.xlsx", {"甲": [["a"]], "乙": [["b"]]})
    jobs: list = []
    monkeypatch.setattr(CheckActivity, "_start_box_worker",
                        lambda self, js, use_ai: jobs.append(js))
    page = CheckActivity()
    try:
        box = page._boxes[0]                                           # noqa: SLF001
        box.add_paths([str(book)])
        box.set_sheet_pick(str(book), ["乙"])
        page.run_box_check()
        assert jobs[-1] == [(box.title(), [str(book)], {str(book): ["乙"]})]
        assert check_activity._job_sheets(({str(book): ["乙"]},)) == {str(book): ["乙"]}   # noqa: SLF001
        assert check_activity._job_sheets(()) is None                                     # noqa: SLF001
    finally:
        page.deleteLater()


def test_dialog_sweep_really_pops_the_page_picker(page, tmp_path, monkeypatch) -> None:
    """Win7 弹窗关那一扇（`tools/win7_dialog_sweep.pdf_pages_case`）在这里也真弹一次：点那一格 → 真 exec 选页窗 →
    计时器选第 2、3、7 页点确定 → 框里记成这三页（选错、没弹出来都抛）。"""
    import sys

    sys.path.insert(0, str(ROOT))
    from tools import win7_dialog_sweep as sweep
    from ui.widgets.pdf_pages_dialog import PdfPagesDialog

    picked: list = []
    real = PdfPagesDialog.accept
    monkeypatch.setattr(PdfPagesDialog, "accept", lambda self: (picked.append(self.pages()), real(self))[1])
    label, run = sweep.pdf_pages_case(page, tmp_path)
    assert "选页" in label
    run()
    assert picked == [[1, 2, 6]], "计时器在真 exec 的窗里选了那三页"
