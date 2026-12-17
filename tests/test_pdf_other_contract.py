"""别家的合同 PDF 交模型认，自家格式照版式读（用户 2026-12-17「自家格式照版式读，别家的交模型」）。

厂里自己那种加工承揽合同 PDF（员工从 Excel 打印的）照旧 `pdf_contract` 按版式读（照原样摆格子时编号那格的字低半行、加工要求
一行一格，按版式读才对）；认不出这种版式、首页又不是「生产任务单 + JX 号」的文字版 PDF，导入、重解析照原样摆格子交 `column_map`
认（`pdf_contract.read_other`），原先一律当生产任务单。测试里认表、认行由 `tests/probes_column_map.py` 替模型答。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("reportlab")


def _pdf(path: Path, lines: list[list[tuple[str, int]]]) -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    from bll.formats.pdf_cn import register_cjk_font

    font, _ = register_cjk_font()
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont(font, 9)
    y = 800
    for cells in lines:
        x = 40
        for text, width in cells:
            c.drawString(x, y, str(text))
            x += width
        y -= 16
    c.save()
    return path


def _other_contract(tmp_path: Path) -> Path:
    head = [("编号", 50), ("产品名称", 110), ("宽(mm)", 60), ("高(mm)", 60), ("数量(块)", 60), ("单价", 50), ("金额", 0)]
    return _pdf(tmp_path / "别家合同.pdf", [
        [("玻璃定作合同", 0)],
        [("供方：某某玻璃加工厂", 0)],
        [("需方：华北幕墙工程有限公司", 0)],
        head,
        [("C-1", 50), ("6mm超白钢化", 110), (1200, 60), (800, 60), (2, 60), (150, 50), (288, 0)],
        [("C-2", 50), ("8mm超白钢化", 110), (1500, 60), (1000, 60), (3, 60), (180, 50), (810, 0)],
        [("合计", 340), (5, 110), (1098, 0)],
    ])


def test_another_template_pdf_is_read_by_the_model_not_as_a_task_sheet(tmp_path) -> None:
    from bll.parsers import pdf_contract

    p = _other_contract(tmp_path)
    assert not pdf_contract.is_contract_pdf(p), "不是厂里那种加工承揽合同的版式"
    assert not pdf_contract.is_task_sheet_pdf(p)
    contract, ml = pdf_contract.read_other(p, all_fees=True)
    assert contract is not None and contract.customer == "华北幕墙工程有限公司"
    assert contract.source_file == str(p)
    assert ml is not None and [(ln.glass_no, ln.width_mm, ln.height_mm, ln.qty) for s in ml.sheets for ln in s.lines] == [
        ("C-1", 1200, 800, 2), ("C-2", 1500, 1000, 3)]


def test_reparse_takes_it_as_a_contract_only_when_it_may_ask_the_model(tmp_path) -> None:
    from bll.sources import reparse

    p = _other_contract(tmp_path)
    kind, parsed, fmt = reparse.classify(p, by_model=True)
    assert fmt == "pdf_text" and kind == "contract" and parsed.customer == "华北幕墙工程有限公司"
    assert reparse.classify(p)[0] == "task_sheet", "批量重解析不问模型：照旧"


def test_a_task_sheet_pdf_is_told_apart_by_its_title_without_the_model(tmp_path, monkeypatch) -> None:
    from bll.parsers import pdf_contract

    p = _pdf(tmp_path / "任务单.pdf", [[("锦绣前程玻璃有限责任公司 生产任务单", 0)], [("任务单号：JX261216001.1", 0)]])
    assert pdf_contract.is_task_sheet_pdf(p)

    def no_laying_out(*_a, **_k):
        raise AssertionError("任务单不照原样摆格子、不问模型")

    monkeypatch.setattr(pdf_contract, "read_other", no_laying_out)
    from bll.sources import reparse

    assert reparse.classify(p, by_model=True)[0] == "task_sheet"
