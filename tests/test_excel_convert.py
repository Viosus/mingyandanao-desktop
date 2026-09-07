"""老 .xls 转可编辑 .xlsx 副本（bll/excel/session.convert_xls_to_xlsx，2026-09-04 用户第 7 条）。"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.excel.session import convert_xls_to_xlsx, inspect_book  # noqa: E402

_TEMPLATE = ROOT / "docs" / "合同模板02.28.xls"


def test_convert_keeps_values_merges_and_widths(tmp_path):
    if not _TEMPLATE.is_file():
        pytest.skip("docs 里没有 .xls 样例")
    out, said = convert_xls_to_xlsx(_TEMPLATE, tmp_path)
    assert out is not None and out.is_file() and out.suffix == ".xlsx"
    assert "原件没有动" in said and _TEMPLATE.is_file()

    from openpyxl import load_workbook

    ws = load_workbook(out).active
    assert "加工承揽合同" in str(ws["A2"].value)
    assert any(str(m) == "A1:H1" for m in ws.merged_cells.ranges)
    assert ws.column_dimensions["H"].width and ws.column_dimensions["H"].width > 20

    info, _ = inspect_book(out)
    assert info is not None and info["editable"] is True


def test_convert_rejects_non_xls(tmp_path):
    # 真正的 .xlsx（非 html）不需要转换
    from openpyxl import Workbook

    real = tmp_path / "a.xlsx"
    Workbook().save(str(real))
    out, said = convert_xls_to_xlsx(real, tmp_path)
    assert out is None and "不需要转换" in said
    out, said = convert_xls_to_xlsx(tmp_path / "没有.xls", tmp_path)
    assert out is None and "找不到" in said


# ---------------------------------------------------------------- 网页伪装的假 xls（2026-09-07）
#
# 用户「要有 xls 转 xlsx / 无法识别 xls」——根因是很多 ERP「导出 Excel」是 HTML 表格改名 .xls，
# detect_format 判成 xls_html，老 convert 直接拒收。现在应当解表另存为真 xlsx。

_HTML_XLS = ('<html><head><meta http-equiv="Content-Type" content="text/html; charset={cs}">'
             '</head><body><table border=1>'
             '<tr><td>玻璃编号</td><td>数量</td><td colspan=2>规格</td></tr>'
             '<tr><td>007</td><td>5</td><td>1200</td><td>800</td></tr>'
             '</table></body></html>')


def test_convert_html_fake_xls_utf8(tmp_path):
    f = tmp_path / "ERP导出.xls"
    f.write_text(_HTML_XLS.format(cs="utf-8"), encoding="utf-8")
    out, said = convert_xls_to_xlsx(f, tmp_path)
    assert out is not None and out.is_file() and out.suffix == ".xlsx"
    assert "网页表格" in said and "原件没有动" in said

    from openpyxl import load_workbook

    ws = load_workbook(out).active
    assert [ws.cell(1, c).value for c in range(1, 5)] == ["玻璃编号", "数量", "规格", None]
    # colspan=2 的「规格」占两格；前导零编号保留为文本、数量转数值
    assert ws.cell(2, 1).value == "007" and ws.cell(2, 2).value == 5
    assert ws.cell(2, 3).value == 1200 and ws.cell(2, 4).value == 800
    # 转出来的是真 xlsx，能被编辑通道打开
    info, _ = inspect_book(out)
    assert info is not None and info["editable"] is True


def test_convert_html_fake_xls_gb18030(tmp_path):
    """ERP 导出常是 gb2312/gbk 编码,不能乱码（铁律 7）。"""
    f = tmp_path / "ERP导出_gbk.xls"
    f.write_bytes(_HTML_XLS.format(cs="gb2312").encode("gb18030"))
    out, said = convert_xls_to_xlsx(f, tmp_path)
    assert out is not None

    from openpyxl import load_workbook

    ws = load_workbook(out).active
    assert ws.cell(1, 1).value == "玻璃编号"      # 中文没乱码


def test_convert_html_without_table_says_so(tmp_path):
    f = tmp_path / "空.xls"
    f.write_text("<html><body><p>没有表格</p></body></html>", encoding="utf-8")
    out, said = convert_xls_to_xlsx(f, tmp_path)
    assert out is None and "没找到表格" in said
