"""扫描件辅助识别测试：护栏必须生效——恒待复核、有原件不识别、失败不抛。

背景见 bll/parsers/pdf_scan.py 文件头的实测结论（qwen-vl 识别不可靠）。
本套测试锁死的是「护栏」而非「识别准确率」——准确率靠不住，所以护栏不能松。
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.parsers.pdf_scan import (
    SCAN_WARNING,
    ScanExtraction,
    ScanField,
    extract_contract_scan,
    extract_jpeg_from_pdf,
    prefer_source,
)

SCAN_PDF = ROOT / "samples" / "26.8.17山东冠鲁回传合同.pdf"


def test_warning_text_is_explicit() -> None:
    """警示语必须明确说会出错、必须人工核对——不许弱化成「仅供参考」。"""
    assert "出错" in SCAN_WARNING
    assert "人工核对" in SCAN_WARNING or "核对" in SCAN_WARNING
    assert "编造" in SCAN_WARNING     # 实测真的会编造，必须讲明


def test_prefer_electronic_source_when_available() -> None:
    """有电子原件就用原件——回传合同的原件就是那份合同 XLS。"""
    assert prefer_source("回传合同.pdf", ["回传合同.pdf", "合同底稿.xls"]) == "electronic"
    assert prefer_source("回传合同.pdf", ["回传合同.pdf", "料单.xlsx"]) == "electronic"
    assert prefer_source("回传合同.pdf", ["回传合同.pdf", "说明.docx"]) == "electronic"
    # 只有扫描件时才走识别
    assert prefer_source("拍照单.jpg", ["拍照单.jpg"]) == "scan"
    assert prefer_source("拍照单.jpg", None) == "scan"
    assert prefer_source("拍照单.jpg", ["另一张.png"]) == "scan"


def test_every_field_needs_review() -> None:
    """所有识别字段恒为待复核状态。"""
    f = ScanField(key="contract_no", label="合同号", value="20260814051-1")
    assert f.needs_review is True


def test_extraction_carries_warning_by_default() -> None:
    ext = ScanExtraction(source_file="x.pdf")
    assert ext.warning == SCAN_WARNING


def test_review_rows_mark_missing_values() -> None:
    ext = ScanExtraction(fields=[
        ScanField("contract_no", "合同号", "20260814051-1"),
        ScanField("supplier", "供方", ""),
    ])
    rows = dict(ext.as_review_rows())
    assert rows["合同号"] == "20260814051-1"
    assert rows["供方"] == "未识别出"    # 空值如实标注，不留空白让人误以为没这项


def test_extract_falls_back_gracefully_on_llm_error(monkeypatch) -> None:
    """模型报错时返回空结果而不是抛异常（辅助功能不该挡主流程）。"""
    import bll.ai.llm_client as client

    def boom(*a, **kw):
        raise client.LlmError("连不上模型服务，请检查网络后重试")

    monkeypatch.setattr(client, "bytes_image_data_uri", lambda *a, **kw: "data:image/jpeg;base64,AA")
    monkeypatch.setattr(client, "chat", boom)
    ext = extract_contract_scan(b"fake", source_file="x.pdf")
    assert ext.fields == []
    assert "连不上模型服务" in ext.raw_text
    assert ext.warning == SCAN_WARNING


def test_extract_falls_back_on_broken_image() -> None:
    """图片本身损坏时同样优雅降级，给中文说明而不是抛栈。"""
    ext = extract_contract_scan(b"\xff\xd8\xff\xe0notarealjpeg", source_file="x.pdf")
    assert ext.fields == []
    assert "无法解析" in ext.raw_text
    assert "Traceback" not in ext.raw_text


def test_extract_marks_all_fields_review(monkeypatch) -> None:
    """即使模型返回了完整字段，也全部标待复核。"""
    import bll.ai.llm_client as client

    class R:
        content = ('{"contract_no":"20260814051-1","supplier":"锦绣前程玻璃有限责任公司",'
                   '"customer":null,"order_date":null,"delivery_date":null,'
                   '"total_area_m2":1283.86,"total_amount":622384.45}')

    monkeypatch.setattr(client, "chat", lambda *a, **kw: R())
    monkeypatch.setattr(client, "bytes_image_data_uri", lambda *a, **kw: "data:image/jpeg;base64,AA")
    ext = extract_contract_scan(b"fake", source_file="x.pdf")
    assert len(ext.fields) == 7
    assert all(f.needs_review for f in ext.fields)
    by_key = {f.key: f.value for f in ext.fields}
    assert by_key["contract_no"] == "20260814051-1"
    assert by_key["customer"] == ""     # null → 空串（不编造）


@pytest.mark.skipif(not SCAN_PDF.is_file(), reason="本机无样例扫描件")
def test_extract_jpeg_from_real_scan() -> None:
    """真实扫描件里能抠出 JPEG（该 PDF 无文字层，整页就是一张图）。"""
    blob = extract_jpeg_from_pdf(SCAN_PDF)
    assert blob is not None
    assert blob[:3] == b"\xff\xd8\xff"      # JPEG 魔数
    assert blob[-2:] == b"\xff\xd9"
    assert len(blob) > 100_000              # 实测约 569 KB


def test_extract_jpeg_missing_file_returns_none(tmp_path) -> None:
    assert extract_jpeg_from_pdf(tmp_path / "不存在.pdf") is None
    plain = tmp_path / "无图.pdf"
    plain.write_bytes(b"%PDF-1.4 no images here")
    assert extract_jpeg_from_pdf(plain) is None
