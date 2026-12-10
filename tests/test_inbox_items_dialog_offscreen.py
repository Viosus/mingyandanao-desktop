"""AI收件箱「检查项」窗（2026-10-14 收件检查项，`ui/widgets/inbox_items_dialog.py` + `activity/inbox_items_flow.py`）。

钉住的：
- 键随选中的行亮灭：随程序发的在用 → 停用；停用 / 停用待确认 → 恢复；本厂加的 → 修改、删除（灰着不说为什么，铁律 12）；
- 停用、恢复、删除、新加都交给回调，做完窗自己重读一遍；做完那一句摆在窗底下；
- 编辑窗：只有单选能填选项；挑了「什么时候问」要至少勾一个选项才能存；存不进去的原因摆出来、「保存」灰着；
  手写进去的第二条条件存的时候照留；
- 接线那一层对真库（conftest 隔离过的临时库）：没有「审核确认」的人交成待确认、有的当场生效；资源页页签上那颗「检查项」发信号。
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
from PySide6.QtWidgets import QApplication, QLabel, QWidget  # noqa: E402

from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.inbox import custom_items, policy  # noqa: E402
from bll.inbox.custom_items import CustomItem, Row  # noqa: E402
from ui.widgets.inbox_items_dialog import InboxItemEditDialog, InboxItemsDialog  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _fresh():
    policy.reset_cache()
    custom_items.reset()
    yield
    policy.reset_cache()
    custom_items.reset()


def _rows():
    paid = CustomItem(label="付款方式", kind="choice", options=("现金", "转账"), page_id=7, status="confirmed")
    return [
        Row(key="customer", label="客户名称", kind="text", required=True, when="", source="随程序发", status="在用"),
        Row(key="sealant", label="封胶", kind="choice", required=True, when="加工是中空", source="随程序发",
            status="停用", ref="rule:6"),
        Row(key="seal_depth", label="胶深", kind="text", required=True, when="", source="随程序发",
            status="停用待确认", ref="rule:8"),
        Row(key="c7", label="付款方式", kind="choice", required=True, when="", source="本厂加的", status="在用",
            ref="rule:7", item=paid, options=paid.options),
    ]


def _dialog(calls: list, **kw):
    rows = _rows()

    def rec(name, ret):
        def fn(*a):
            calls.append((name,) + a)
            return ret
        return fn

    dlg = InboxItemsDialog(None, rows=rows, controls=[("transport", "运输方式", ("客户自提", "我司送货（附位置）"))],
                           save=rec("save", (True, "已记下「检查项：交货地点」（编号 9，待确认）")),
                           stop=rec("stop", "已停用"), withdraw=rec("withdraw", "已删掉 1 条"),
                           reload=lambda: (rows, [("transport", "运输方式", ("客户自提", "我司送货（附位置）"))]),
                           **kw)
    dlg.exec_dialogs = False
    return dlg


def _select(dlg, *rows_idx) -> None:
    table = dlg._table  # noqa: SLF001
    table.clearSelection()
    model = table.selectionModel()
    from PySide6.QtCore import QItemSelectionModel

    for i in rows_idx:
        model.select(table.model().index(i, 0),
                     QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)


def _enabled(dlg) -> dict:
    return {b.text(): b.isEnabled() for b in (dlg._add, dlg._edit, dlg._stop, dlg._restore, dlg._delete)}  # noqa: SLF001


def test_buttons_follow_the_selected_rows():
    dlg = _dialog([])
    try:
        assert _enabled(dlg) == {"新增": True, "修改": False, "停用": False, "恢复": False, "删除": False}
        _select(dlg, 0)
        assert _enabled(dlg)["停用"] and not _enabled(dlg)["恢复"] and not _enabled(dlg)["删除"]
        _select(dlg, 1, 2)
        assert _enabled(dlg)["恢复"] and not _enabled(dlg)["停用"]
        _select(dlg, 3)
        assert _enabled(dlg)["修改"] and _enabled(dlg)["删除"] and not _enabled(dlg)["停用"]
        _select(dlg, 0, 3)                     # 一边随程序发、一边本厂加的：哪颗都不亮（只有新增）
        assert not any(v for k, v in _enabled(dlg).items() if k != "新增")
    finally:
        dlg.deleteLater()


def test_stop_restore_delete_go_to_the_callbacks_and_say_the_result():
    calls: list = []
    dlg = _dialog(calls)
    try:
        _select(dlg, 0)
        dlg._stop.click()  # noqa: SLF001
        _select(dlg, 1, 2)
        dlg._restore.click()  # noqa: SLF001
        _select(dlg, 3)
        dlg._delete.click()  # noqa: SLF001
        assert calls == [("stop", ["customer"]), ("withdraw", ["rule:6", "rule:8"]), ("withdraw", ["rule:7"])]
        assert dlg._said.text() == "已删掉 1 条"  # noqa: SLF001
    finally:
        dlg.deleteLater()


def test_adding_an_item_hands_over_the_draft_with_its_condition():
    calls: list = []
    dlg = _dialog(calls)

    def fill(ed: InboxItemEditDialog) -> bool:
        ed.name.setText("交货地点")
        ed.kind.setCurrentIndex(0)
        assert not ed.options.isEnabled()                       # 只有单选能填选项
        ed.when.setCurrentIndex(1)                              # 运输方式
        assert not ed._save.isEnabled()                         # noqa: SLF001 挑了条件、一个选项都没勾
        ed._opt_boxes[1].setChecked(True)                       # noqa: SLF001 我司送货（附位置）
        assert ed._save.isEnabled()                             # noqa: SLF001
        ed.hint.setText("送货地址那一行")
        return True

    dlg.edit_hook = fill
    try:
        dlg._add.click()  # noqa: SLF001
        assert calls == [("save", {"label": "交货地点", "kind": "text", "options": [], "required": True,
                                   "conds": [("transport", ("我司送货（附位置）",))], "hint": "送货地址那一行",
                                   "reason": ""}, "")]
        assert "待确认" in dlg._said.text()  # noqa: SLF001
    finally:
        dlg.deleteLater()


def test_the_editor_shows_why_it_cannot_save_and_keeps_extra_conditions():
    item = CustomItem(label="付款方式", kind="choice", options=("现金", "转账"),
                      conds=(("transport", ("客户自提",)), ("rebate", ("否",))), page_id=7)
    ed = InboxItemEditDialog(None, controls=[("transport", "运输方式", ("客户自提", "我司送货（附位置）")),
                                             ("rebate", "是否有返利", ("是（提供价格）", "否"))],
                             item=item, own_key="c7", check=lambda d: ["第 2 行「名字」和清单里的「封胶」重名"])
    try:
        assert not ed._save.isEnabled()  # noqa: SLF001
        assert ed._problems.text() == "存不进去：第 2 行「名字」和清单里的「封胶」重名"  # noqa: SLF001
        assert ed._extra_label.text() == "另有条件：是否有返利是否"  # noqa: SLF001
        assert ed.draft()["conds"] == [("transport", ("客户自提",)), ("rebate", ("否",))]
        assert ed.windowTitle() == "改检查项：付款方式"
    finally:
        ed.deleteLater()


def test_the_inbox_tab_has_an_items_key():
    from ui.widgets.inbox_panel import InboxPanel

    panel = InboxPanel()
    got: list = []
    panel.items_requested.connect(lambda: got.append(1))
    try:
        btn = panel._items_btn  # noqa: SLF001
        assert btn.accessibleName() == "检查项" and not btn.isHidden()
        btn.click()
        assert got == [1]
    finally:
        panel.deleteLater()


# ---------------------------------------------------------------- 接线那一层（临时库）

class _Page(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._hint = QLabel(self)


def _as(monkeypatch, username, membership, granted=()):
    ident = Identity(username, membership, "cloud", "jxqc", caps=tuple(granted))
    monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
    monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: username)


def _add_via_window(monkeypatch, name: str) -> bool:
    from activity import inbox_items_flow

    def hook(dlg: InboxItemsDialog) -> None:
        dlg.exec_dialogs = False

        def fill(ed):
            ed.name.setText(name)
            return True

        dlg.edit_hook = fill
        dlg._add.click()  # noqa: SLF001

    monkeypatch.setattr(inbox_items_flow, "window_hook", hook)
    return inbox_items_flow.open_window(_Page())


def test_the_window_saves_through_the_rule_store(monkeypatch):
    from bll.store import db

    _as(monkeypatch, "czxx", "pro")
    assert _add_via_window(monkeypatch, "交货地点")
    conn = db.connect()
    try:
        base, layer = custom_items.read_state(conn)
        assert [it.label for it in layer.pending_items] == ["交货地点"] and not layer.items
    finally:
        conn.close()
    _as(monkeypatch, "czlq", "pro", (caps.KB_REVIEW,))
    assert _add_via_window(monkeypatch, "付款方式")
    conn = db.connect()
    try:
        base, layer = custom_items.read_state(conn)
        assert [it.label for it in layer.items] == ["付款方式"]
    finally:
        conn.close()
