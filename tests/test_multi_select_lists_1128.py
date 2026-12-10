"""文件列表能多选（2026-11-28 用户：「整理功能的从云库/本单里选功能需要能多选文件，以及所有文件列表都需要可以多选」）。

锁住的是整理页「从云库/本单里选」那扇窗：能多选（Ctrl / Shift 点），挑中的几份**按列表上的先后**交给 `_fetch_rows`
一份份取回；一份都没选中时「用选中的」灰着；键的名字与窗题取自 `bll/widgets/format_text`（网页版那扇同一份）。
框里那几行文件的多选在 `tests/test_check_drop_box_rows_offscreen.py`（「多选」那一节），资源页、交付页、外协、报价那几张表
本来就能多选（`ui/widgets/table_menu` 装右键菜单时设 ExtendedSelection）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QAbstractItemView, QApplication, QDialog, QDialogButtonBox, QListWidget  # noqa: E402

_app = QApplication.instance() or QApplication([])

_ROWS = [
    {"id": 3, "name": "丙.pdf", "kind_zh": "合同", "where": "云端"},
    {"id": 2, "name": "乙.xlsx", "kind_zh": "料单", "where": "本机缓存"},
    {"id": 1, "name": "甲.dwg", "kind_zh": "图纸", "where": "云端"},
]


def _stub(fetched: list, said: list):
    stub = SimpleNamespace(
        order_context=lambda: {"order_id": 7, "order_no": "JX260801001", "customer": "甲", "project": "乙"},
        _hint=SimpleNamespace(setText=said.append),
        dialog_parent=lambda: None,
        _order_files=lambda which: (list(_ROWS), ""),
        _fetch_rows=lambda rows, which: fetched.append(([r["id"] for r in rows], which)),
    )
    return stub


def test_the_format_picker_takes_several_files_in_list_order(monkeypatch) -> None:
    from activity import format_activity
    from bll.widgets import format_text as ft

    seen: dict = {}

    class _Peek(QDialog):
        def exec(self):          # noqa: A003 - 照 Qt 的名字
            lst = self.findChild(QListWidget)
            ok = self.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok)
            seen["mode"] = lst.selectionMode()
            seen["ok"] = ok.text()
            seen["title"] = self.windowTitle()
            lst.clearSelection()
            seen["ok_when_empty"] = ok.isEnabled()
            # 先选第三份、再 Ctrl 选第一份：交出去的按列表上的先后，不按点的先后
            lst.item(2).setSelected(True)
            lst.item(0).setSelected(True)
            seen["ok_when_picked"] = ok.isEnabled()
            return QDialog.DialogCode.Accepted

    monkeypatch.setattr(format_activity, "QDialog", _Peek)
    fetched: list = []
    said: list = []
    format_activity.FormatActivity._choose_order_file(_stub(fetched, said), "any")   # noqa: SLF001
    assert seen["mode"] == QAbstractItemView.SelectionMode.ExtendedSelection
    assert seen["ok"] == ft.ORDER_FILES_OK == "用选中的" and seen["title"] == ft.ORDER_FILES_TITLE
    assert seen["ok_when_empty"] is False, "一份都没选中时「用选中的」灰着"
    assert seen["ok_when_picked"] is True
    assert fetched == [([3, 1], "any")], fetched
    assert said == [], said


def test_cancelling_the_format_picker_takes_nothing(monkeypatch) -> None:
    from activity import format_activity

    class _Cancel(QDialog):
        def exec(self):          # noqa: A003
            self.findChild(QListWidget).item(1).setSelected(True)
            return QDialog.DialogCode.Rejected

    monkeypatch.setattr(format_activity, "QDialog", _Cancel)
    fetched: list = []
    format_activity.FormatActivity._choose_order_file(_stub(fetched, []), "any")     # noqa: SLF001
    assert fetched == []


def test_library_files_handed_over_go_through_the_same_fetch(monkeypatch) -> None:
    """资源页交过来的几份与窗里挑的几份走同一条 `_fetch_rows`（原先两处各写一份循环）。"""
    from activity import format_activity

    got: list = []
    stub = SimpleNamespace(_hint=SimpleNamespace(setText=lambda _t: None),
                           _fetch_rows=lambda rows, which: got.append((rows, which)) or "正在取回")
    said = format_activity.FormatActivity.take_library_files(stub, [{"id": 5, "name": "甲"}, {"name": "没编号"}])
    assert said == "正在取回" and got == [([{"id": 5, "name": "甲"}], "any")]
