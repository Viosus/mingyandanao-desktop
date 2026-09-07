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
    f = tmp_path / "a.xlsx"
    f.write_bytes(b"x")
    out, said = convert_xls_to_xlsx(f, tmp_path)
    assert out is None and "不是老格式" in said
    out, said = convert_xls_to_xlsx(tmp_path / "没有.xls", tmp_path)
    assert out is None and "找不到" in said
