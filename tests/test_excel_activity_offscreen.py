"""Excel 编辑页对「网页伪装的假 xls」的处理（activity/excel_activity，2026-09-07）。

用户「xls 转 xlsx / 无法识别 xls」:ERP 导出的 HTML 表格改名 .xls,inspect_book 打不开,
但页面应当认出来、给出「转成可编辑副本」按钮,点了转成真 xlsx 再打开。
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])

_HTML_XLS = ('<html><head><meta http-equiv="Content-Type" content="text/html; charset=utf-8">'
             '</head><body><table><tr><td>玻璃编号</td><td>数量</td></tr>'
             '<tr><td>甲-01</td><td>5</td></tr></table></body></html>')


def _page():
    from activity.excel_activity import ExcelActivity

    page = ExcelActivity()
    page._exec_dialogs = False        # noqa: SLF001
    return page


def test_opening_html_fake_xls_offers_conversion(tmp_path):
    page = _page()
    f = tmp_path / "ERP导出.xls"
    f.write_text(_HTML_XLS, encoding="utf-8")
    page.open_path(str(f))
    # 离屏无可见祖先,用 isHidden() 判显隐（isVisible() 恒 False）
    assert not page._convert_btn.isHidden()                 # noqa: SLF001 - 给出转换按钮
    assert page._path == str(f)                             # noqa: SLF001 - 记住路径,按钮才转得了
    assert "网页表格" in page._hint.text()                   # noqa: SLF001


def test_converting_html_fake_xls_opens_a_real_xlsx(tmp_path, monkeypatch):
    from bll import exports as exports_mod

    monkeypatch.setattr(exports_mod, "export_root", lambda: tmp_path)
    page = _page()
    f = tmp_path / "ERP导出.xls"
    f.write_text(_HTML_XLS, encoding="utf-8")
    page.open_path(str(f))
    said = page._convert_to_xlsx()                          # noqa: SLF001
    assert "网页表格" in said
    assert page._path.endswith(".xlsx") and page._editable  # noqa: SLF001 - 现在改的是真 xlsx 副本
    assert page._table.item(0, 0).text() == "玻璃编号"       # noqa: SLF001 - 内容进了表格


def test_real_xlsx_opens_normally_without_convert_button(tmp_path):
    from openpyxl import Workbook

    page = _page()
    f = tmp_path / "正常.xlsx"
    wb = Workbook(); wb.active["A1"] = "编号"; wb.save(str(f))
    page.open_path(str(f))
    assert page._convert_btn.isHidden()                     # noqa: SLF001 - 真 xlsx 不需要转换按钮
    assert page._editable                                   # noqa: SLF001
