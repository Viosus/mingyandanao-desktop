"""出单格式的标记窗（2026-12-03，单据格式自助管理一期第 3 步）：离屏、零联网。

模型那一步打桩（`template_mark.model_picks`），线程照真跑；试填一份、保存出来的字节照通用填写器填一遍核对。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from openpyxl import Workbook, load_workbook  # noqa: E402
from PySide6.QtCore import QCoreApplication  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QDialog  # noqa: E402

from bll import exports_template as et  # noqa: E402
from bll.formats import template_mark as tm  # noqa: E402
from bll.widgets import doc_template_text as tx  # noqa: E402
from tests.test_template_mark import _blank  # noqa: E402
from ui.widgets import template_mark_dialog as md  # noqa: E402

_app = QApplication.instance() or QApplication([])

@pytest.fixture(autouse=True)
def _slot_errors_fail(no_slot_errors):
    yield
    QCoreApplication.processEvents()
    assert not no_slot_errors, no_slot_errors


def _dialog(wb=None, *, ask_model=False, **kw):
    wb = wb or _blank()
    mp = tm.propose(wb)
    kw.setdefault("key", "tpl-0000abcd")
    kw.setdefault("name", "别家订单")
    kw.setdefault("base", "order")
    return md.TemplateMarkDialog(wb, mp, ask_model=ask_model, **kw), wb, mp


def _wait(dlg, seconds: float = 5.0) -> None:
    import time

    end = time.monotonic() + seconds
    while dlg._worker is not None and time.monotonic() < end:  # noqa: SLF001
        QCoreApplication.processEvents()
        time.sleep(0.01)
    QCoreApplication.processEvents()


def _grid_text(dlg, ref: str) -> str:
    r, c = tm.parse_ref(ref)
    item = dlg._grid.item(r - 1, c - 1)  # noqa: SLF001
    return item.text() if item is not None else ""


def test_the_dialog_shows_what_the_program_recognised():
    dlg, _wb, mp = _dialog()
    assert _grid_text(dlg, "I2") == "〔交货日期〕"
    assert _grid_text(dlg, "C6") == "〔高〕"
    assert "〔" in _grid_text(dlg, "E10")                              # 合计那一格
    slots = dlg._slots  # noqa: SLF001
    assert slots.rowCount() == len(mp.slots) + len(mp.unresolved)
    labels = [slots.item(i, 1).text() for i in range(slots.rowCount())]
    assert "地  址" in labels
    cols = dlg._cols  # noqa: SLF001
    assert cols.rowCount() >= 8
    assert dlg._base.isEnabled()                                      # 新建格式能改照哪种填  # noqa: SLF001
    dlg.deleteLater()


def test_a_builtin_format_cannot_change_its_base():
    dlg, _wb, _mp = _dialog(key="order", builtin=True)
    assert not dlg._base.isEnabled()  # noqa: SLF001
    dlg.deleteLater()


def test_the_model_runs_in_the_background_and_its_picks_land_in_the_table(monkeypatch):
    calls = {}

    def fake(picture_text, asked, **_kw):
        calls["asked"] = list(asked)
        return {where: "customer_address" for where, _label in asked}, ""

    monkeypatch.setattr(tm, "model_picks", fake)
    dlg, _wb, mp = _dialog(ask_model=True)
    _wait(dlg)
    assert calls["asked"] and mp.unresolved == []
    slot = next(s for s in mp.slots if s.label_cell == "A15")
    assert slot.key == "customer_address"
    dlg.deleteLater()


def test_the_model_failing_says_why_and_leaves_the_labels(monkeypatch):
    monkeypatch.setattr(tm, "model_picks", lambda *_a, **_k: ({}, "连不上模型服务"))
    dlg, _wb, mp = _dialog(ask_model=True)
    _wait(dlg)
    assert dlg._said.text() == "连不上模型服务"  # noqa: SLF001
    assert [s.label for s in mp.unresolved] == ["地  址"]
    dlg.deleteLater()


def test_changing_a_field_in_the_side_table_moves_it_out_of_the_unresolved_list():
    dlg, _wb, mp = _dialog()
    slots = dlg._slots  # noqa: SLF001
    row = next(i for i in range(slots.rowCount()) if slots.item(i, 1).text() == "地  址")
    box: QComboBox = slots.cellWidget(row, 2)
    box.setCurrentIndex(box.findData("customer_address"))
    assert mp.unresolved == [] and any(s.key == "customer_address" for s in mp.slots)
    dlg.deleteLater()


def test_assigning_a_picked_cell_and_setting_the_table():
    wb = Workbook()
    ws = wb.active
    ws["A1"], ws["B1"] = "工程", None
    ws["A3"], ws["B3"], ws["C3"], ws["D3"] = "编号", "宽", "高", "块数"
    ws["A4"], ws["B4"], ws["C4"], ws["D4"] = "X1", 100, 200, 1
    ws["A5"], ws["B5"], ws["C5"], ws["D5"] = "X2", 300, 400, 2
    dlg, _wb, mp = _dialog(wb)
    dlg._grid.setCurrentCell(0, 1)  # noqa: SLF001                    B1
    dlg._pick_field.setCurrentIndex(dlg._pick_field.findData("project_name"))  # noqa: SLF001
    dlg._on_assign()  # noqa: SLF001
    assert any(s.cell == "B1" and s.key == "project_name" for s in mp.slots)
    mp.tables = []
    dlg._grid.setCurrentCell(3, 0)  # noqa: SLF001                    A4：表体第一行
    dlg._on_set_table()  # noqa: SLF001
    t = mp.table
    assert t is not None and t.header_row == 3 and t.first_row == 4 and t.last_row == 5
    assert set(t.columns.values()) >= {"glass_no", "width", "height", "qty"}
    dlg.deleteLater()


def test_setting_the_table_on_a_row_without_a_header_says_so():
    wb = Workbook()
    wb.active["A1"], wb.active["A2"] = "随便写的字", "也不是表"
    dlg, _wb, mp = _dialog(wb)
    dlg._grid.setCurrentCell(1, 0)  # noqa: SLF001
    dlg._on_set_table()  # noqa: SLF001
    assert dlg._said.text() == tx.NO_TABLE_HERE and mp.table is None  # noqa: SLF001
    dlg.deleteLater()


def test_try_fill_does_not_disturb_the_mapping_and_save_gives_a_fillable_template(monkeypatch, tmp_path):
    shown = []
    monkeypatch.setattr(md.TryDialog, "exec", lambda self: shown.append(self) or 0)
    dlg, wb, mp = _dialog()
    for s in list(mp.unresolved):
        tm.set_key(mp, s, "")
    before = [(s.cell, s.key) for s in mp.slots]
    dlg._on_try()  # noqa: SLF001
    assert shown, dlg._said.text()  # noqa: SLF001
    tried = shown[0]._wb.active  # noqa: SLF001
    assert tried["A5"].value == "产品名称：6mm钢化+12A+6mm钢化"
    # 试填两次、再保存：对照表一格没被挪（apply 拿的是副本）
    dlg._on_try()  # noqa: SLF001
    assert [(s.cell, s.key) for s in mp.slots] == before
    assert mp.table.last_row == 9
    dlg._on_save()  # noqa: SLF001
    assert dlg.result() == QDialog.DialogCode.Accepted
    path = tmp_path / "saved.xlsx"
    path.write_bytes(dlg.marked_bytes())
    out, _missing, _note = et.render(path, base=dlg.base(), data=tm.sample_data(), values={},
                                     out_path=tmp_path / "out.xlsx")
    vals = [c.value for row in load_workbook(str(out)).active.iter_rows() for c in row]
    assert not any(isinstance(v, str) and "{{" in v for v in vals)
    assert wb.active["E2"].value == "订货日期：2026 年 月 日"          # 原件那一份工作簿一个字没改
    dlg.deleteLater()


def test_saving_without_a_name_or_with_problems_stays_open():
    dlg, _wb, mp = _dialog(name="")
    dlg._on_save()  # noqa: SLF001
    assert dlg._said.text() == tx.NEED_NAME and dlg.result() != QDialog.DialogCode.Accepted  # noqa: SLF001
    dlg._name.setText("别家订单")  # noqa: SLF001
    mp.tables = []
    dlg._on_save()  # noqa: SLF001
    assert tm.NO_TABLE in dlg._said.text()  # noqa: SLF001
    dlg.deleteLater()


def test_closing_while_the_model_runs_waits_for_the_thread(monkeypatch):
    import threading

    gate = threading.Event()

    def slow(*_a, should_stop=None, **_k):
        while not gate.is_set() and not (should_stop and should_stop()):
            gate.wait(0.01)
        return {}, ""

    monkeypatch.setattr(tm, "model_picks", slow)
    dlg, _wb, _mp = _dialog(ask_model=True)
    assert dlg._worker is not None  # noqa: SLF001
    dlg.reject()
    assert dlg._worker is None  # noqa: SLF001
    gate.set()
    dlg.deleteLater()
    QCoreApplication.processEvents()

