"""在应用里预览一份本机文件（2026-12-07 第 9 条：「整理功能里面需要有文件预览」，`activity/file_preview.py`、
`bll/widgets/preview_kind.py`）。

- 看内容不看后缀分五种：PDF / 图片 / 表格 / 看字 / CAD，别的交给电脑上的程序；
- 表格只读、一张工作表一个页签；看字的读 Word、RTF、文本；
- 一个字都没读出来、格子读不出的交给电脑上的程序并说一句；找不到文件说一句。
真弹窗不 exec（`exec_=False`）；交给电脑上的程序那一步打桩成记录。
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import openpyxl  # noqa: E402
import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from activity import file_preview  # noqa: E402
from bll.widgets import preview_kind as pk  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def opened(monkeypatch):
    got = []
    monkeypatch.setattr("bll.files_open.open_file", lambda path: (got.append(("file", str(path))), (True, "已打开"))[1])
    monkeypatch.setattr("bll.files_open.open_in_cad", lambda path: (got.append(("cad", str(path))), (True, "已交给 CAD"))[1])
    return got


def _xlsx(path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "料单"
    ws.append(["编号", "宽", "高"])
    ws.append(["A-1", 1000, 2000])
    wb.create_sheet("汇总").append(["合计", 2])
    wb.save(path)
    return path


def test_kinds_follow_the_content_not_the_suffix(tmp_path) -> None:
    sheet = _xlsx(tmp_path / "料单.xlsx")
    renamed = tmp_path / "没后缀"
    renamed.write_bytes(sheet.read_bytes())
    text = tmp_path / "说明.txt"
    text.write_text("加工要求：精磨四边。\n", encoding="utf-8")
    dxf = tmp_path / "图.dxf"
    dxf.write_text("0\nSECTION\n2\nHEADER\n0\nENDSEC\n0\nEOF\n", encoding="utf-8")
    assert pk.kind_of(sheet) == pk.SHEET and pk.kind_of(renamed) == pk.SHEET
    assert pk.kind_of(text) == pk.WORD and "精磨四边" in pk.text_of(text)
    assert pk.kind_of(dxf) == pk.CAD
    assert pk.kind_of(tmp_path / "不在.pdf") == pk.OTHER


def test_a_sheet_previews_read_only_with_one_tab_per_worksheet(tmp_path, opened) -> None:
    path = _xlsx(tmp_path / "料单.xlsx")
    sheets = pk.sheets_of(path)
    assert [name for name, _cells in sheets] == ["料单", "汇总"]
    assert sheets[0][1][1][:3] == ["A-1", "1000", "2000"]
    # 2026-12-16 起进右半屏那扇预览窗（`ui/widgets/half_preview.py`），原先那扇模态的表格窗并进去了
    from ui.widgets import half_preview

    said = file_preview.show_preview(None, str(path), name="客户料单.xlsx", exec_=False)
    assert said == "已预览 客户料单.xlsx" and opened == []
    win = half_preview.current()
    assert win.kind() == "table" and win.tabs.count() == 2 and win.tables[0].item(1, 0).text() == "A-1"
    assert [win.tabs.tabText(i) for i in range(win.tabs.count())] == ["料单", "汇总"]
    assert win.tables[0].editTriggers() == win.tables[0].EditTrigger.NoEditTriggers
    half_preview.close_all()


def test_text_previews_and_empty_or_missing_files_say_so(tmp_path, opened) -> None:
    text = tmp_path / "说明.txt"
    text.write_text("精磨四边。\n", encoding="utf-8")
    assert file_preview.show_preview(None, str(text), exec_=False) == "已预览 说明.txt"
    blank = tmp_path / "空白.rtf"
    blank.write_bytes(b"{\\rtf1\\ansi }")                    # 认得出是 RTF，一个字都没有
    assert pk.kind_of(blank) == pk.WORD and pk.text_of(blank) == ""
    said = file_preview.show_preview(None, str(blank), exec_=False)
    assert "没读出文字" in said and opened[-1] == ("file", str(blank))
    assert file_preview.show_preview(None, str(tmp_path / "不在.txt"), exec_=False) == "找不到这份文件，没有预览。"


def test_cad_goes_to_the_cad_program(tmp_path, opened) -> None:
    dxf = tmp_path / "图.dxf"
    dxf.write_text("0\nSECTION\n2\nHEADER\n0\nENDSEC\n0\nEOF\n", encoding="utf-8")
    assert file_preview.show_preview(None, str(dxf), exec_=False) == "已交给 CAD"
    assert opened == [("cad", str(dxf))]
