"""格式识别与 docx 读取器测试（docx 用 python-docx 现场生成夹具，不依赖样例）。"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.parsers.docx_io import docx_full_text, read_docx
from bll.parsers.registry import detect_format, dwg_version

SAMPLES = ROOT / "samples"


def test_detect_format_on_samples() -> None:
    cases = {
        SAMPLES / "26.8.13山东冠鲁歇甲城料单带单价.xls": "xls",
        SAMPLES / "ReportServer.pdf": "pdf_text",
        SAMPLES / "26.8.17山东冠鲁回传合同.pdf": "pdf_scan",
        SAMPLES / "T6-01 玻璃提料单-0804" / "T6-01 玻璃提料单-0804" / "01-玻璃加工图_t3.dwg": "dwg",
    }
    for path, expected in cases.items():
        if not path.is_file():
            pytest.skip("本机无样例文件")
        assert detect_format(path) == expected, str(path)


def test_dwg_version_on_samples() -> None:
    d1 = SAMPLES / "T6-01 玻璃提料单-0804" / "T6-01 玻璃提料单-0804" / "01-玻璃加工图_t3.dwg"
    d2 = SAMPLES / "T6-01 玻璃提料单-0804" / "T6-01 玻璃提料单-0804" / "02-玻璃编号图.dwg"
    if not (d1.is_file() and d2.is_file()):
        pytest.skip("本机无样例 DWG")
    assert dwg_version(d1) == "AC1032"  # AutoCAD 2018 族
    assert dwg_version(d2) == "AC1024"  # AutoCAD 2010


def test_read_docx_roundtrip(tmp_path) -> None:
    from docx import Document

    doc = Document()
    doc.add_paragraph("加工要求：精磨四边")
    doc.add_paragraph("")
    table = doc.add_table(rows=2, cols=3)
    table.rows[0].cells[0].text = "玻璃编号"
    table.rows[0].cells[1].text = "宽"
    table.rows[0].cells[2].text = "高"
    table.rows[1].cells[0].text = "BL-101"
    table.rows[1].cells[1].text = "1736"
    table.rows[1].cells[2].text = "4653.8"
    path = tmp_path / "订单.docx"
    doc.save(str(path))

    data = read_docx(path)
    assert data["paragraphs"] == ["加工要求：精磨四边"]
    assert data["tables"][0][0] == ["玻璃编号", "宽", "高"]
    assert data["tables"][0][1] == ["BL-101", "1736", "4653.8"]
    assert detect_format(path) == "docx"

    text = docx_full_text(path)
    assert "加工要求：精磨四边" in text
    assert "BL-101 | 1736 | 4653.8" in text
