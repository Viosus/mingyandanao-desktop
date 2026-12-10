# -*- coding: utf-8 -*-
"""电脑版两页上的加工详图（2026-11-09 天津武清区示范区）：核对框 1 一次放几份图纸、框 2 放尺寸表，逐片对上；
那一排框按放进去的文件长高（原先写死 196px，四份只露出一行半）、报告留着下限；
整理页「转 Excel」第二个框里有「玻璃尺寸表（加工图）」，点确认在线程里出表、摆进「转出来的文件」。零联网、零模型。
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

from tests import detail_drawings as dd  # noqa: E402
from tests.test_check_boxes_offscreen import _CTX, _page as _check_page  # noqa: E402
from tests.test_detail_check_and_takeoff import _drawing, _good_rows, _sheet  # noqa: E402
from tests.test_format_drawing_to_contract_offscreen import _page as _format_page, _pick  # noqa: E402


def _wait(cond, seconds: float = 60.0) -> None:
    from PySide6.QtWidgets import QApplication

    deadline = time.time() + seconds
    while not cond() and time.time() < deadline:
        QApplication.processEvents()
        time.sleep(0.05)
    QApplication.processEvents()


def _report(page) -> str:
    t = page._table                                                               # noqa: SLF001
    return "\n".join(t.item(r, 0).text() for r in range(t.rowCount()) if t.item(r, 0))


def test_box_1_takes_several_drawings_at_once_and_checks_them_piece_by_piece(monkeypatch, tmp_path) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    d1 = _drawing(a, with_s_arc=False)
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "1F玻璃-1A", 2154, 2711.86)
    d2 = dd.save(doc, b / "1F.dxf")
    rows = _good_rows() + [("8钢化+1.52Pvb+8钢化（夹层镀膜玻璃）", "1F玻璃-1A", None, 2154, 2711.9, 1, None)]
    page = _check_page(monkeypatch, tmp_path, ctx=_CTX)
    try:
        n, _said = page._boxes[0].add_paths([d1, d2])                           # noqa: SLF001
        assert n == 2 and len(page._boxes[0].paths()) == 2                       # noqa: SLF001
        page._boxes[1].add_paths([_sheet(tmp_path, rows)])                       # noqa: SLF001
        page.run_box_check()
        _wait(lambda: not page.is_box_check_running())
        text = _report(page)
        assert "没发现问题" in text, text
        assert "逐片尺寸数量 4 个" in text, text
    finally:
        page.close()


def test_the_box_row_grows_with_the_files_but_leaves_the_report_its_room(monkeypatch, tmp_path) -> None:
    """框区原先写死 196px，框 1 放四份加工图只露出一行半，人以为只放进去一份（2026-11-09 武清）。
    现在按框里的文件长高：页面够高时每一份都摆出来；页面矮时报告照样留着下限（结论那一句看得见）；清空回原样。"""
    from PySide6.QtWidgets import QApplication

    from activity import check_activity as ca
    from bll.widgets import theme as T

    page = _check_page(monkeypatch, tmp_path, ctx=_CTX)
    try:
        page.set_auto_box_check(False)                                          # 只看框，不跑核对
        page.resize(1400, 1000)
        page.show()
        QApplication.processEvents()
        area, box, table = page._box_area, page._boxes[0], page._table          # noqa: SLF001
        base = T.px(ca._BOX_AREA_MIN_PX)                                        # noqa: SLF001
        assert area.height() == base
        files = []
        for i in range(10):
            p = tmp_path / f"单据{i}.txt"
            p.write_text("编号 宽 高\n", encoding="utf-8")
            files.append(str(p))
        box.add_paths(files)
        _wait(lambda: area.height() > base, 5)
        for _ in range(5):
            QApplication.processEvents()
        assert area.height() > base
        assert not box._list.verticalScrollBar().isVisible(), "页面够高时十份都该摆出来、不用滚"   # noqa: SLF001
        assert area.height() <= page.height() * ca._BOX_AREA_MAX_FRAC + 1        # noqa: SLF001
        assert table.height() >= T.px(ca._REPORT_KEEP_PX) - 2                  # noqa: SLF001

        page.resize(1400, 640)                                                  # 矮屏幕：报告留着下限
        for _ in range(10):
            QApplication.processEvents()
        assert table.height() >= T.px(ca._REPORT_KEEP_PX) - 2 or area.height() == base   # noqa: SLF001

        box.clear_files()
        _wait(lambda: area.height() == base, 5)
        assert area.height() == base
    finally:
        page.close()


def test_format_page_offers_and_runs_the_detail_table(monkeypatch, tmp_path) -> None:
    from bll.formats.planner import DETAIL_TAKEOFF, DETAIL_TAKEOFF_NAME
    from tests.probes_pages import wait_workers

    page = _format_page(monkeypatch, tmp_path)
    try:
        page.open_path(_drawing(tmp_path))
        wait_workers(page)
        assert _pick(page._fmt_combo, "xlsx")                                   # noqa: SLF001
        keys = [page._layout_combo.itemData(i) for i in range(page._layout_combo.count())]  # noqa: SLF001
        assert DETAIL_TAKEOFF in keys
        assert page._layout_combo.itemText(keys.index(DETAIL_TAKEOFF)) == DETAIL_TAKEOFF_NAME  # noqa: SLF001
        assert _pick(page._layout_combo, DETAIL_TAKEOFF)                        # noqa: SLF001
        page._on_confirm()                                                      # noqa: SLF001
        _wait(lambda: page._products.rowCount() > 0 or "没" in page._hint.text())   # noqa: SLF001
        wait_workers(page)
        assert page._products.rowCount() == 1, page._hint.text()               # noqa: SLF001
        assert page._products.item(0, 1).text() == "Excel（玻璃尺寸表）"        # noqa: SLF001
        path = page._product_rows[0]["src_path"]                                # noqa: SLF001
        assert Path(path).is_file() and Path(path).name.startswith("玻璃尺寸表_")
        assert page._hint.text().startswith("共 4 种编号"), page._hint.text()  # noqa: SLF001
    finally:
        page.close()
