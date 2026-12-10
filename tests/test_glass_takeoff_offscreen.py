# -*- coding: utf-8 -*-
"""整理页：图纸转 Excel 多一条「玻璃尺寸统计（立面图）」（2026-09-29）。

缺省那一条仍是图纸清单（不经过模型），新的这条走 `_TakeoffWorker` → `glass_takeoff.export_takeoff_xlsx`，
和图纸清单共用一个线程槽，停止键与转圈照旧由 `_workers` / `_sync_busy` 管。零联网：qwen 打桩。
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from tests.test_format_drawing_to_contract_offscreen import _page, _pick  # noqa: E402
from tests.test_glass_takeoff import _drawing  # noqa: E402
from tests.probes_pages import wait_workers  # noqa: E402


def test_an_elevation_drawing_offers_the_glass_takeoff_under_excel(monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path)
    try:
        page.open_path(str(_drawing(tmp_path)))
        wait_workers(page)
        assert _pick(page._fmt_combo, "xlsx")                                   # noqa: SLF001
        keys = [page._layout_combo.itemData(i) for i in range(page._layout_combo.count())]  # noqa: SLF001
        assert keys[0] == "", "缺省那一条仍是图纸清单"
        assert "glass_takeoff" in keys
        assert page._layout_combo.itemText(keys.index("glass_takeoff")) == "玻璃尺寸统计（立面图）"  # noqa: SLF001
    finally:
        page.close()


def test_confirm_runs_the_takeoff_in_a_thread_and_lists_the_product(monkeypatch, tmp_path) -> None:
    from PySide6.QtWidgets import QApplication

    from bll.formats import glass_takeoff as G

    monkeypatch.setattr(G, "review_with_ai", lambda read, **kw: G.AiReview(note="打桩。"))
    page = _page(monkeypatch, tmp_path)
    try:
        page.open_path(str(_drawing(tmp_path)))
        wait_workers(page)
        assert _pick(page._fmt_combo, "xlsx")                                   # noqa: SLF001
        called: list = []
        monkeypatch.setattr(page, "_export_sheet_index", lambda: called.append("list"))
        assert _pick(page._layout_combo, "glass_takeoff")                       # noqa: SLF001
        page._on_confirm()                                                      # noqa: SLF001
        assert not called, "选了玻璃尺寸统计就不走图纸清单"
        assert page._sheet_worker is not None, "跑在线程里"                     # noqa: SLF001
        assert page._stop_btn.isVisibleTo(page), "跑着的时候停止键露出来"       # noqa: SLF001
        deadline = time.time() + 120
        while page._sheet_worker is not None and time.time() < deadline:        # noqa: SLF001
            QApplication.processEvents()
            time.sleep(0.05)
        QApplication.processEvents()
        assert page._sheet_worker is None                                       # noqa: SLF001
        said = page._hint.text()                                                # noqa: SLF001
        assert said.startswith("共 ") and "㎡" in said, said
        # 表 + 旁边那份编号对照图（2026-10-21，bll/dwg/bubbles）
        assert page._products.rowCount() == 2                                   # noqa: SLF001
        assert page._products.item(0, 1).text() == "Excel（玻璃尺寸统计）"      # noqa: SLF001
        assert page._products.item(1, 1).text() == "PDF（编号对照图）"          # noqa: SLF001
        path = page._product_rows[0]["src_path"]                                # noqa: SLF001
        assert Path(path).is_file() and Path(path).name.startswith("玻璃尺寸统计_")
        assert page._product_rows[0]["doc_kind"] == "converted"                 # noqa: SLF001
        pdf = page._product_rows[1]["src_path"]                                 # noqa: SLF001
        assert Path(pdf).is_file() and Path(pdf).name == Path(path).stem + "_编号对照.pdf"
        assert page._product_rows[1]["doc_kind"] == "converted"                 # noqa: SLF001
    finally:
        page.close()
