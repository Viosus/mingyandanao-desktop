"""核对页双击一条 DXF 图纸的发现：交给电脑上的 CAD 打开（2026-09-28）。

在此之前这一下跳到整理页的「读图纠错」页签，把那张图画出来、把视野挪到图号上。
用户当天「把读图纠错的整个功能删掉，现在完全不需要这个功能了」——那一页整个删了，
DXF 于是与 DWG 走同一条路：`bll.files_open.open_in_cad`（COM → 文件关联 → 如实说没找到程序）。

锁的事：
- 调的是 `open_in_cad`，传的是计划里那条路径；
- **不再跳整理页**（那边已经没有接这一下的东西了）；
- 核对页上的话一个字都不许再承诺「把视野挪到图号」；
- 打不开时把 `open_in_cad` 的原因接在后面，不静默。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def page(monkeypatch):
    from activity.check_activity import CheckActivity

    p = CheckActivity()
    p._exec_dialogs = False                                         # noqa: SLF001
    went: list = []
    monkeypatch.setattr(p, "go", lambda key, params=None: went.append((key, params)))
    p.went = went
    yield p
    # 当场删干净：光 processEvents 不处理 DeferredDelete，留给 Python 的循环 GC 半路去收，
    # 析构表格时会调到一个 __dict__ 已被清空的 RowMenu（2026-09-28 复核实测红过）
    from PySide6.QtCore import QCoreApplication, QEvent

    p.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _fake_cad(monkeypatch, ok: bool, note: str) -> list:
    calls: list = []

    def fake(path, **_k):
        calls.append(str(path))
        return ok, note

    monkeypatch.setattr("bll.files_open.open_in_cad", fake)
    return calls


def test_dxf_finding_is_handed_to_cad_not_to_the_format_page(page, monkeypatch, tmp_path) -> None:
    from bll.check.locate import plan_for

    dxf = tmp_path / "加工图.dxf"
    dxf.write_bytes(b"0\nEOF\n")
    calls = _fake_cad(monkeypatch, True, "已用系统关联的 CAD 打开 加工图.dxf")
    plan = plan_for({"source_file": str(dxf), "where": "图号 BLJG-201"}, None)
    extra = page._open_plan(plan)                                   # noqa: SLF001

    assert calls == [str(dxf)]
    assert page.went == [], "不许再跳整理页"
    said = plan.said + extra
    assert "视野" not in said and "BLJG-201" in said
    assert extra == ""


def test_dxf_that_cad_cannot_open_says_why(page, monkeypatch, tmp_path) -> None:
    from bll.check.locate import LocatePlan

    dxf = tmp_path / "图.dxf"
    dxf.write_bytes(b"0\nEOF\n")
    calls = _fake_cad(monkeypatch, False, "没找到能打开这张图的程序。")
    extra = page._open_plan(LocatePlan(kind="dxf", path=str(dxf), drawing_no="BLJG-201",  # noqa: SLF001
                                       ok=True, depth="file"))
    assert calls == [str(dxf)]
    assert page.went == []
    assert "没找到能打开这张图的程序" in extra


def test_selecting_a_dxf_row_promises_nothing(page) -> None:
    """只锁「不再承诺挪视野」这一件。2026-09-28 铁律 12 起选中一行根本不往提示条上写字
    （`_locate_hint` 那一整套「双击这一行，我把……打开」删了），所以更谈不上承诺。"""
    page._show_findings([{"severity": "warning", "rule_id": "drawing-ref",   # noqa: SLF001
                          "message": "图号对不上", "where_text": "",
                          "source_file": "D:/x/加工图.dxf"}])
    page._hint.setText("")                                          # noqa: SLF001
    at = next(r for r in range(page._table.rowCount())             # noqa: SLF001
              if page._finding_at(r) == 0)                          # noqa: SLF001
    page._table.selectRow(at)                                       # noqa: SLF001
    assert page._hint.text() == "", page._hint.text()               # noqa: SLF001
    assert not hasattr(page, "_locate_hint")
