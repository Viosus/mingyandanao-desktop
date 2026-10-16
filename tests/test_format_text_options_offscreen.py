# -*- coding: utf-8 -*-
"""「提取文字」也能过模型、也能选输出文本的格式（2026-09-22 用户「提取文字这个功能也要过模型，
因为需要整理成表格，而信息的对应是需要自动切割和语义理解的。提取文字功能也要有框可以选输出文本的格式」）。

四条：原样纯文字（不经过模型，老行为）、qwen 整理成分段文字 / Excel 表格 / Word。
图纸缺省走整理那条（图上的文字是散着的标注），别的文件缺省仍是原样。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import ezdxf
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.probes_pages import wait_workers  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")


def _numbering_dxf(path: Path) -> Path:
    doc = ezdxf.new(setup=True)
    blk = doc.blocks.new(name="PIECE")
    blk.add_lwpolyline([(0, 0), (1736, 0), (1736, 4653.8), (0, 4653.8)], close=True)
    for tag in ("BH", "BZ", "JGTH", "BZ2"):
        blk.add_attdef(tag, insert=(100, 100), height=100)
    msp = doc.modelspace()
    for x, bh in ((500, "BL-105"), (2500, "BL-105"), (4500, "BL-101")):
        ins = msp.add_blockref("PIECE", (x, 500))
        ins.add_auto_attribs({"BH": bh, "BZ": "8超白+18Ar+12钢化双中空", "JGTH": "BLJG-101", "BZ2": "无"})
    msp.add_text("1、玻璃选用 8超白+18Ar+12钢化双中空,色号按封样", dxfattribs={"height": 60}).set_placement((0, -500))
    doc.saveas(path)
    return path


def _page(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication

    from bll.sources import importer
    from bll.store import db as db_mod

    db_path = str(tmp_path / "fmt.db")
    db_mod.connect(db_path).close()
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real_connect(db_path))
    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    out = tmp_path / "exports"
    out.mkdir(exist_ok=True)
    monkeypatch.setattr("bll.exports.export_root", lambda: out)
    _app = QApplication.instance() or QApplication([])
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    page.refresh()
    page.show()
    return page


def _pick(combo, value) -> bool:
    for i in range(combo.count()):
        if combo.itemData(i) == value:
            combo.setCurrentIndex(i)
            return True
    return False


def test_a_drawing_defaults_to_the_organized_text_and_offers_all_four(monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path)
    try:
        page.open_path(str(_numbering_dxf(tmp_path / "编号图.dxf")))
        wait_workers(page)
        assert _pick(page._fmt_combo, "text")                                       # noqa: SLF001
        assert page._layout_combo.isVisible() and page._option_label.text() == "输出文本的格式"  # noqa: SLF001
        keys = [page._layout_combo.itemData(i) for i in range(page._layout_combo.count())]  # noqa: SLF001
        assert keys == ["ai_txt", "ai_xlsx", "ai_docx", ""]
        assert page._current_option() == "ai_txt", "图纸缺省走整理那条"              # noqa: SLF001
        # 名字就够分得清（「原样」对「（qwen）」），不再在名字后面接「不经过模型」的说明（铁律 12）
        assert page._layout_combo.itemText(3) == "原样纯文字 txt"                    # noqa: SLF001
        assert all("qwen" in page._layout_combo.itemText(i) for i in range(3))      # noqa: SLF001
    finally:
        page.close()


def test_a_text_file_defaults_to_raw_text(monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path)
    try:
        txt = tmp_path / "说明.txt"
        txt.write_text("一行字", encoding="utf-8")
        page.open_path(str(txt))
        wait_workers(page)
        assert _pick(page._fmt_combo, "text")                                       # noqa: SLF001
        keys = [page._layout_combo.itemData(i) for i in range(page._layout_combo.count())]  # noqa: SLF001
        assert keys == ["", "ai_txt", "ai_xlsx", "ai_docx"]
        assert page._current_option() == ""                                         # noqa: SLF001
    finally:
        page.close()


def test_each_choice_goes_to_its_own_exit(monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path)
    try:
        page.open_path(str(_numbering_dxf(tmp_path / "编号图.dxf")))
        wait_workers(page)
        assert _pick(page._fmt_combo, "text")                                       # noqa: SLF001
        calls: list = []
        monkeypatch.setattr(page, "_export_text", lambda: calls.append(("raw",)))
        monkeypatch.setattr(page, "_run_export",
                            lambda fn, label, **kw: calls.append((fn.__name__, kw.get("fmt"), kw.get("multi"))))
        for key, want in (("ai_txt", ("export_content_as", "txt", True)),
                          ("ai_xlsx", ("export_content_as", "xlsx", True)),
                          ("ai_docx", ("export_content_as", "docx", True)),
                          ("", ("raw",))):
            calls.clear()
            assert _pick(page._layout_combo, key)                                   # noqa: SLF001
            page._on_confirm()                                                      # noqa: SLF001
            assert calls == [want], key
    finally:
        page.close()


def test_organized_document_can_be_written_as_plain_text(tmp_path) -> None:
    from bll.formats.ai_convert import AiDoc
    from bll.formats.any_export import export_doc

    doc = AiDoc(doc_type="玻璃加工图", fields=[("项目名称", "格拉斯1045"), ("图号", "JG-01")],
                tables=[("玻璃清单", ["玻璃编号", "数量", "宽", "高"], [["C1", "1", "1500", "2000"]])],
                texts=[("技术要求", "玻璃四周 1x45° 倒角；均质全钢化。")],
                note="按图整理", method="qwen 整理文字", ok=True, needs_review=True)
    path, said = export_doc(doc, fmt="txt", source_name="图.dwg", out_path=tmp_path / "整理.txt")
    assert path.endswith(".txt") and "1 张表" in said
    text = Path(path).read_text(encoding="utf-8-sig")
    assert "项目名称：格拉斯1045" in text
    assert "玻璃编号 | 数量 | 宽 | 高" in text and "C1 | 1 | 1500 | 2000" in text
    assert "【技术要求】" in text and "倒角" in text
    # 2026-10-15：「说明」那一段不再写「要人核对之后才能采信：数字回查只查了…」（不讲模型怎么干的活）
    assert "【说明】" in text and "来源：图.dwg" in text
    assert "要人核对" not in text and "数字回查" not in text
    # 别的没见过的格式仍然拒绝
    assert export_doc(doc, fmt="rtf", source_name="图.dwg")[0] == ""


def test_the_model_is_told_the_drawing_skeleton(tmp_path, monkeypatch) -> None:
    from bll.formats import ai_convert
    from bll.formats.content import read_content

    seen: dict = {}

    def fake_ask(prompt, **kwargs):
        seen["prompt"] = prompt
        # 回一个字段就够：`to_document` 对「一个字段一张表一段文字都没有」的回答如实判成没整理出
        return {"doc_type": "图纸", "fields": [{"name": "项目名称", "value": "T6-01"}],
                "tables": [], "texts": []}, ""

    monkeypatch.setattr(ai_convert, "_ask_text", fake_ask)
    doc = ai_convert.to_document(read_content(_numbering_dxf(tmp_path / "编号图.dxf")))
    assert doc.ok, doc.note
    assert "来自 CAD 图纸" in seen["prompt"] and "一片一行" in seen["prompt"]
    # 不是图纸的原文不许带这一段
    seen.clear()
    txt = tmp_path / "说明.txt"
    txt.write_text("需方：某某公司\n合同号：JX-1", encoding="utf-8")
    ai_convert.to_document(read_content(txt))
    assert "来自 CAD 图纸" not in seen["prompt"]
