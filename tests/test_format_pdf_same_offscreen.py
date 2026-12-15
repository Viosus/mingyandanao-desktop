"""整理页「转 Excel · 照原样排版」（2026-10-13 用户：「把pdf转成一模一样的excel，格式字体等等都一样」）。

只在框里放的是 PDF、目标是转 Excel 时摆出来；确认转换交给 `bll/formats/pdf_excel`（不带规则；扫描页由视觉模型认字）；
一次只转一份。出口本身的版面、字体、数字在 `tests/test_pdf_excel.py` 里测。
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])


def _page(monkeypatch, kinds: dict, *, table: bool = False):
    from activity.format_activity import FormatActivity
    from bll.formats.sniff import Sniff

    page = FormatActivity()
    page._exec_dialogs = False                                           # noqa: SLF001
    paths = list(kinds)
    page._source_paths = paths                                           # noqa: SLF001
    page._source_path = paths[-1] if paths else ""                       # noqa: SLF001
    page._table_data = SimpleNamespace(rows=[1]) if table else None      # noqa: SLF001

    def fake(path):
        return Sniff(path=str(path), kind=kinds.get(str(path), "unknown")) if path else None

    monkeypatch.setattr(page, "_sniff_of", fake)
    monkeypatch.setattr(page, "_sniff_one", fake)
    return page


@every_row("kind", ["pdf_text", "pdf_vector", "pdf_scan", "pdf_scan_marked"])
def test_the_option_sits_right_after_unspecified_for_any_pdf(monkeypatch, kind) -> None:
    page = _page(monkeypatch, {"合同.pdf": kind})
    try:
        opts = page._options_for("xlsx")                                 # noqa: SLF001
        assert opts[0][0] == "" and opts[1] == ("pdf_same", "照原样排版", True)
    finally:
        page.deleteLater()


@every_row("kinds, target", [
    ({"表.xls": "sheet"}, "xlsx"),
    ({"图.dwg": "drawing"}, "xlsx"),
    ({"照片.png": "image"}, "xlsx"),
    ({"合同.pdf": "pdf_text"}, "pdf"),
    ({"合同.pdf": "pdf_text"}, "docx"),
])
def test_the_option_is_not_offered_where_it_cannot_work(monkeypatch, kinds, target) -> None:
    page = _page(monkeypatch, kinds)
    try:
        assert "pdf_same" not in [o[0] for o in page._options_for(target)]  # noqa: SLF001
    finally:
        page.deleteLater()


def test_confirming_runs_the_same_layout_export_without_a_model(monkeypatch) -> None:
    from activity import format_activity as fa

    page = _page(monkeypatch, {"合同.pdf": "pdf_text"}, table=True)      # 手上有料单表也不拿它去摆
    seen: list = []
    monkeypatch.setattr(page, "_run_export", lambda fn, label, **k: seen.append((fn, label, k)))
    monkeypatch.setattr(page, "_confirm_pdf_rotation", lambda _t: True)
    try:
        page.choose_target("xlsx", "pdf_same")
        assert page._current_option() == "pdf_same"                      # noqa: SLF001
        assert page._convert_blocked("xlsx") == ""                       # noqa: SLF001
        page._on_confirm()                                               # noqa: SLF001
        assert len(seen) == 1 and seen[0][0] is fa._pdf_same and seen[0][1] == "Excel（照原样排版）"  # noqa: SLF001
        assert "notes" not in seen[0][2], "不收临时信息（没用上时结果那句会说一声）"
        _title, ctx, said = page._rules_scope()                          # noqa: SLF001
        assert ctx is None and said == fa._PDF_SAME_SAID                  # noqa: SLF001
    finally:
        page.deleteLater()


def test_two_files_in_the_box_are_refused_with_the_reason(monkeypatch) -> None:
    page = _page(monkeypatch, {"甲.pdf": "pdf_text", "乙.pdf": "pdf_text"})
    try:
        page.choose_target("xlsx", "pdf_same")
        assert page._convert_blocked("xlsx") == "框里放着 2 份文件，这一条一次只转一份。"  # noqa: SLF001
    finally:
        page.deleteLater()


def test_the_bll_entry_point_is_the_one_the_page_calls(tmp_path) -> None:
    """页面那个转接只是把参数原样交给 `pdf_excel.export_pdf_same_xlsx`（不是 PDF 时它自己说原因）。"""
    from activity.format_activity import _pdf_same

    src = tmp_path / "不是.pdf"
    src.write_text("hello", encoding="utf-8")
    path, said = _pdf_same(str(src), conn=None, progress=None, should_stop=None)
    assert path == "" and "只转 PDF" in said
