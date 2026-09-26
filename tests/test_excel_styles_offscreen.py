"""应用内 Excel 页要像桌面 Excel（2026-09-07 用户反馈 2）+ 能用电脑程序打开（反馈 1）。

锁：read_sheet 提取底色 / 字色 / 粗体 / 对齐 / 合并格 / 列宽 / 行高；页面按此画（底色、粗体、跨列、列宽）；
拿不到的格式（主题色）不编；Excel 页有「用电脑程序打开」按钮且走 files_open.open_file。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _make_book(path: Path) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "料单"
    ws["A1"] = "标题"
    ws["A1"].fill = PatternFill(fill_type="solid", fgColor="FFFF0000")
    ws["A1"].font = Font(bold=True, color="FFFFFFFF", size=14)
    ws.merge_cells("A1:B1")
    ws["A2"] = "编号"
    ws["B2"] = 2.88
    ws["B2"].alignment = Alignment(horizontal="right")
    ws["C3"] = "斜体"
    ws["C3"].font = Font(italic=True)
    ws.column_dimensions["A"].width = 30
    ws.row_dimensions[1].height = 30
    wb.save(str(path))


def test_read_sheet_extracts_styles(tmp_path):
    from bll.excel.session import read_sheet

    f = tmp_path / "样式.xlsx"
    _make_book(f)
    data, said = read_sheet(f)
    assert data is not None, said
    st = data["styles"]
    assert st[(0, 0)]["bg"] == "#FF0000" and st[(0, 0)]["bold"] and st[(0, 0)]["fg"] == "#FFFFFF"
    assert st[(0, 0)]["size"] == 14
    assert st[(1, 1)]["align"] == "right"
    assert st[(2, 2)]["italic"]
    assert (0, 0, 1, 2) in data["merges"]
    assert data["col_widths"][0] == 30.0
    assert data["row_heights"][0] == 30.0
    # 没有格式的格子不出现在 styles 里，不编
    assert (1, 0) not in st


def test_excel_page_paints_styles_and_has_external_open(tmp_path, monkeypatch):
    from activity.excel_activity import ExcelActivity

    f = tmp_path / "样式.xlsx"
    _make_book(f)
    page = ExcelActivity()
    page.open_path(str(f))
    t = page._table  # noqa: SLF001
    a1 = t.item(0, 0)
    assert a1.background().color().name().lower() == "#ff0000"
    assert a1.font().bold() and a1.font().pointSize() == 14
    assert t.columnSpan(0, 0) == 2                       # A1:B1 合并
    assert t.columnWidth(0) > t.columnWidth(2)           # A 列 30 字符宽
    assert t.rowHeight(0) > t.rowHeight(1)
    assert not t.alternatingRowColors()                  # 有格式时不叠隔行底色
    b2 = t.item(1, 1)
    assert int(b2.textAlignment()) & 0x2                 # AlignRight

    texts = [b.text() for b in page.findChildren(QPushButton)]
    assert "用电脑程序打开" in texts
    opened: list[str] = []
    monkeypatch.setattr("bll.files_open.open_file", lambda p: (opened.append(str(p)) or (True, f"已用电脑上的程序打开 {Path(p).name}")))
    said = page.open_external()
    assert "已用电脑上的程序打开" in said and opened == [str(f)]


def test_plain_sheet_keeps_alternating_rows(tmp_path):
    from openpyxl import Workbook

    from activity.excel_activity import ExcelActivity

    f = tmp_path / "素.xlsx"
    wb = Workbook()
    wb.active["A1"] = 1
    wb.save(str(f))
    page = ExcelActivity()
    page.open_path(str(f))
    assert page._table.alternatingRowColors()  # noqa: SLF001
    assert "还没打开" not in page.open_external.__doc__


def test_open_file_falls_back_to_shell_execute(tmp_path, monkeypatch):
    """os.startfile 报错时退回 ShellExecute（反馈 1：个别机器 .xls 关联报错）。"""
    import bll.files_open as fo

    f = tmp_path / "x.xls"
    f.write_bytes(b"x")

    def boom(_p):
        raise OSError("no association")

    monkeypatch.setattr(fo.os, "startfile", boom, raising=False)
    monkeypatch.setattr(fo, "_shell_execute", lambda p: (True, ""))
    ok, said = fo.open_file(f)
    assert ok and "已用电脑上的程序打开" in said
    monkeypatch.setattr(fo, "_shell_execute", lambda p: (False, "没有程序与这个扩展名关联"))
    ok, said = fo.open_file(f)
    # 2026-09-15 起不再指人去「打开所在订单文件夹」（那颗按钮删了），改指「预览」这条正路
    assert not ok and "没有程序与这个扩展名关联" in said and "预览" in said
    assert "打开所在订单文件夹" not in said


def _long_book(path: Path, n: int) -> None:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    for i in range(1, n + 1):
        ws.cell(row=i, column=1, value=f"行{i}")
    wb.save(str(path))


def test_jump_past_preview_names_the_real_external_button(tmp_path):
    """跳不过去那句话叫人点的，必须是这一页上真有的那颗按钮（P9 审计，2026-09-25）。

    修前写的是「用电脑上的 Excel 打开」，而页面上那颗按钮叫「用电脑程序打开」——
    人照着那句话在页面上找，找不到那颗键。
    """
    import re

    from activity.excel_activity import ExcelActivity

    f = tmp_path / "长表.xlsx"
    _long_book(f, 510)              # 超过内置表格的显示上限（read_sheet 缺省 500 行）
    page = ExcelActivity()
    page.open_path(str(f), focus=(505, 1))
    said = page._hint.text()  # noqa: SLF001
    assert "跳不过去" in said
    assert "请点「用电脑程序打开」" in said
    assert "用电脑上的 Excel 打开" not in said
    buttons = {b.text() for b in page.findChildren(QPushButton)}
    named = re.findall(r"点「([^」]+)」", said)
    assert named and all(n in buttons for n in named), (named, sorted(buttons))


def test_every_button_the_excel_page_points_at_exists():
    """整页扫一遍：Excel 页的话里「点「X」」点名的按钮，要么是这一页上真有的，
    要么是资源页「文件」页签里真有的（「同步到云端」）。点名一颗不存在的键 = 死路。

    2026-09-26 起资源页那几颗是图标键（`IconButton(..., label="同步到云端")`），字在读屏名里，
    话里说「点「同步到云端」图标」——点名的字要么是带字的键、要么是某枚图标键的 label。"""
    import re

    from activity.excel_activity import ExcelActivity

    src = (ROOT / "activity" / "excel_activity.py").read_text(encoding="utf-8")
    orders_src = (ROOT / "activity" / "orders_activity.py").read_text(encoding="utf-8")
    page = ExcelActivity()
    buttons = {b.text() or b.accessibleName() for b in page.findChildren(QPushButton)}
    # {…} 是运行时拼进去的按钮名，由上一条用例在真页面上核
    named = set(re.findall(r"点「([^」{}]+)」", src))
    assert named
    dead = [n for n in sorted(named)
            if n not in buttons and f'QPushButton("{n}")' not in orders_src
            and f'label="{n}"' not in orders_src]
    assert not dead, dead
