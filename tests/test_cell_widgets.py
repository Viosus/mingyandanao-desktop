# -*- coding: utf-8 -*-
"""表格格子里的控件不许压行（2026-11-04，`ui/widgets/cell_widgets.py`）。

由来：用户「权限管理界面的岗位一栏的所有下拉栏都重叠了，每一行的行距拉开一点。系统性的改善此问题。」
离屏量过：行高缺省 30px、下拉 42px，`setCellWidget` 放进去的每一个下拉都压在下一行上；全仓同病三处
（权限管理人员表、客户双端同步窗两张表）。

锁：
- `activity/` 与 `ui/` 里往表格格子里放控件只许走 `put_cell_widget`（`setCellWidget` / `setIndexWidget` 只在 cell_widgets.py）；
- 放了控件的表：每个控件整个落在自己那一格里、上下各留 `cell_gap()`、彼此不相交，每一行一样高（没控件的那几行也一样）；
  列不比控件窄；控件全拿掉退回原来的行高；
- 换字号（应用样式表重刷）之后自己重算，不用调用方再调；
- 表格自己有代理的不换；
- 真页面：权限管理人员表「岗位」那一列、客户双端同步窗「可能是同一家」「两边不一样」两张表。
"""

from __future__ import annotations

import ast
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QComboBox,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
)

from bll.widgets import theme  # noqa: E402
from ui.styles.loader import apply_app_styles, mark_table, reload_app_styles  # noqa: E402
from ui.widgets import cell_widgets  # noqa: E402
from ui.widgets.cell_widgets import cell_gap, fit_rows, put_cell_widget  # noqa: E402

_app = QApplication.instance() or QApplication([])
ROOT = Path(__file__).resolve().parents[1]
_BANNED = {"setCellWidget", "setIndexWidget"}
_ALLOWED = {ROOT / "ui" / "widgets" / "cell_widgets.py"}


@pytest.fixture
def styled():
    """应用级样式表（下拉的 42px 高就是它定的；conftest 每条用例后还原）。"""
    apply_app_styles(_app, sync_config=False)
    yield


def _settle(times: int = 4) -> None:
    for _ in range(times):
        _app.processEvents()


def _combo(items=("营运", "销售", "外协人员")) -> QComboBox:
    box = QComboBox()
    for text in items:
        box.addItem(text)
    return box


def _table(rows: int, cols: int = 3, *, marked: bool = True) -> QTableWidget:
    t = QTableWidget(rows, cols)
    t.verticalHeader().setVisible(False)
    if marked:
        mark_table(t)
    for r in range(rows):
        for c in range(cols):
            t.setItem(r, c, QTableWidgetItem(f"字{r}{c}"))
    t.resize(900, 600)
    return t


def assert_cells_clear(table: QTableWidget, cols) -> None:
    """每一个格子控件整个落在自己那一格里、上下留空、彼此不相交；行一样高。"""
    gap = cell_gap()
    seen = []
    for r in range(table.rowCount()):
        for c in cols:
            w = table.cellWidget(r, c)
            if w is None:
                continue
            cell = table.visualRect(table.model().index(r, c))
            g = w.geometry()
            assert g.top() - cell.top() >= gap - 1, (r, c, g, cell)
            assert cell.bottom() - g.bottom() >= gap - 1, (r, c, g, cell)
            assert g.height() == cell_widgets.natural_height(w), "控件按自己的高度摆，不被拉高也不被压扁"
            assert g.width() >= w.sizeHint().width(), (r, c, g.width(), w.sizeHint().width())
            for other in seen:
                assert not g.intersects(other), (r, c, g, other)
            seen.append(g)
    heights = {table.rowHeight(r) for r in range(table.rowCount())}
    assert len(heights) <= 1, f"每一行一样高：{sorted(heights)}"


# ------------------------------------------------------------------ 只此一处


def test_only_the_helper_puts_widgets_into_table_cells() -> None:
    bad = []
    for top in ("activity", "ui"):
        for path in (ROOT / top).rglob("*.py"):
            if path in _ALLOWED:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
            for node in ast.walk(tree):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr in _BANNED):
                    bad.append(f"{path.relative_to(ROOT)}:{node.lineno} {node.func.attr}")
    assert not bad, "往表格格子里放控件走 ui/widgets/cell_widgets.put_cell_widget：" + "；".join(bad)


# ------------------------------------------------------------------ 助手本身


@pytest.mark.parametrize("marked", [True, False])
def test_combos_never_overlap_and_get_room_above_and_below(styled, marked) -> None:
    t = _table(6, marked=marked)
    before = t.verticalHeader().defaultSectionSize()
    for r in range(1, 6):                       # 第 0 行没有下拉（同人员表里管理员那一行）
        put_cell_widget(t, r, 1, _combo())
    fit_rows(t)
    t.show()
    _settle()
    box = t.cellWidget(1, 1)
    assert box.height() > before, "这一条测的就是下拉比缺省行高高的情形"
    assert t.rowHeight(0) >= box.height() + 2 * cell_gap()
    assert_cells_clear(t, [1])
    t.deleteLater()


def test_taking_all_widgets_out_goes_back_to_the_old_row_height(styled) -> None:
    t = _table(3)
    base = t.verticalHeader().defaultSectionSize()
    for r in range(3):
        put_cell_widget(t, r, 2, _combo())
    fit_rows(t)
    assert t.rowHeight(0) > base
    for r in range(3):
        t.removeCellWidget(r, 2)
    fit_rows(t)
    assert [t.rowHeight(r) for r in range(3)] == [base] * 3
    t.deleteLater()


def test_a_wrapped_long_text_row_keeps_its_own_height(styled) -> None:
    t = _table(2)
    t.setWordWrap(True)
    t.setColumnWidth(0, 80)
    t.item(1, 0).setText("很长的一段字" * 12)
    for r in range(2):
        put_cell_widget(t, r, 2, _combo())
    fit_rows(t)
    assert t.rowHeight(1) > t.rowHeight(0), "折行的长字照它自己要的高度来，不被压成下拉那么高"
    t.deleteLater()


def test_refits_by_itself_after_the_font_size_changes(styled) -> None:
    t = _table(4)
    for r in range(4):
        put_cell_widget(t, r, 1, _combo())
    fit_rows(t)
    t.show()
    _settle()
    small = t.rowHeight(0)
    theme.set_font_scale(1.3)
    reload_app_styles(_app)
    _settle(8)
    assert t.rowHeight(0) > small, "字大了下拉跟着高，行也要跟着高（调用方不用再调 fit_rows）"
    assert_cells_clear(t, [1])
    t.deleteLater()


def test_a_table_with_its_own_delegate_keeps_it(styled) -> None:
    t = _table(2)

    class _Own(QStyledItemDelegate):
        pass

    own = _Own(t)
    t.setItemDelegate(own)
    put_cell_widget(t, 0, 1, _combo())
    assert t.itemDelegate() is own
    t.deleteLater()


# ------------------------------------------------------------------ 真页面


@pytest.fixture
def as_admin(monkeypatch):
    from bll.auth import caps, limits
    from bll.auth.service import Identity

    ident = Identity("boss", "admin", "cloud", "jxqc", caps=())
    monkeypatch.setattr("bll.auth.service.current_identity", lambda cfg=None: ident)
    monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
    monkeypatch.setattr(limits, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)


def test_access_people_role_dropdowns_have_room(styled, as_admin) -> None:
    from bll.auth import caps
    from bll.auth.access_admin import Member, Role
    from activity.access_activity import ROLE_COL, AccessActivity

    page = AccessActivity()
    page.resize(1400, 800)
    page._roles = [Role(1, "营运", ("*",)), Role(2, "销售", ("*",)),                 # noqa: SLF001
                   Role(3, "外协人员", ("orders.*",), outsourcer=True)]
    page._roles_ok = True                                                           # noqa: SLF001
    page._members = [Member("boss", "老板", "管理", True, caps.CAPS, (), None)] + [  # noqa: SLF001
        Member(f"u{i}", f"人{i}", "普通", False, (), (), None, role=(1 + i % 3, "营运")) for i in range(8)]
    page._loaded = list(page._members)                                              # noqa: SLF001
    page._fill_people()                                                             # noqa: SLF001
    page.show()
    _settle()
    t = page._people_table                                                          # noqa: SLF001
    assert t.cellWidget(0, ROLE_COL) is None and t.cellWidget(1, ROLE_COL) is not None
    assert_cells_clear(t, [ROLE_COL])
    tall = t.rowHeight(0)
    # 岗位名单读不出来：下拉都拿掉，行高退回
    page._roles_ok = False                                                          # noqa: SLF001
    page._fill_people()                                                             # noqa: SLF001
    _settle()
    assert all(t.cellWidget(r, ROLE_COL) is None for r in range(t.rowCount()))
    assert len({t.rowHeight(r) for r in range(t.rowCount())}) == 1
    assert t.rowHeight(0) < tall, "没有下拉了，行高退回原来的"
    page.deleteLater()


def test_customer_sync_dropdowns_have_room(styled) -> None:
    from bll.brain.models import Customer
    from bll.brain.sync_customers import Snapshot
    from ui.widgets.brain import customer_sync_dialog as m

    def local(lid, name, **cols):
        row = {"id": lid, "name": name, "source": "", "profile_json": "{}", "updated_at": "2026-09-01 08:00:00"}
        row.update(cols)
        return row

    snap = Snapshot(server=[Customer.from_api(c) for c in (
        {"id": 1, "name": "冠鲁百川", "address": "山东潍坊", "contacts": []},
        {"id": 2, "name": "百川幕墙", "contacts": []},
        {"id": 3, "name": "金昌达", "address": "沧州", "contacts": []})],
        local=[local(5, "山东冠鲁百川幕墙有限公司"), local(6, "金昌达", address="河北沧州")],
        runner="admin01", admin=True)
    dlg = m.CustomerSyncDialog(None, snap)
    dlg.resize(1200, 700)
    dlg.show()
    _settle()
    cand = dlg.table(m.TAB_CANDIDATES)
    assert cand.rowCount() == 2
    assert_cells_clear(cand, [3])
    conflicts = dlg.table(m.TAB_CONFLICTS)
    assert conflicts.rowCount() >= 1
    tabs = dlg._tabs                                                                # noqa: SLF001
    for i in range(tabs.count()):
        if tabs.widget(i) is conflicts or tabs.widget(i).isAncestorOf(conflicts):
            tabs.setCurrentIndex(i)
    _settle()
    assert_cells_clear(conflicts, [7])
    dlg.deleteLater()
