# -*- coding: utf-8 -*-
"""订单状态能改（2026-10-12 用户「订单文件夹中的状态一栏现在没法调，需要有个地方调」）。

`orders.status` 原先只在建单时写一次 'draft'、界面上没有入口，唯一写它的 AI `update_order_field` 不核值、不记日志。
这里锁：① `order_ops.set_status` 只收那五个（码或中文名）、批量、本来就是的不写、每单记一笔变更日志
（动作沿用老客户端认得的 `update_order_field`）；② AI 工具改 status 走同一个口子；③ 资源页订单右键「改状态」
子菜单（选中几单改几单、当前状态打勾）与订单概况里的「状态」下拉都能改，改完卡片、表格跟着变。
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

from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.store import changelog, db, order_ops  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "t.db"))
    try:
        yield c
    finally:
        c.close()


def _order(conn, no: str) -> int:
    oid, _ = order_ops.create_order(conn, customer="甲客户", project_name="项目", order_no=no)
    return oid


# ---------------------------------------------------------------- bll

def test_status_code_takes_codes_and_chinese_names() -> None:
    assert order_ops.status_code("quoted") == "quoted"
    assert order_ops.status_code("QUOTED") == "quoted"
    assert order_ops.status_code("已报价") == "quoted"
    assert order_ops.status_code("报价了") == ""
    assert order_ops.status_code("") == ""


def test_set_status_writes_logs_and_says_so(conn) -> None:
    oid = _order(conn, "JX261012001")
    said = order_ops.set_status(conn, [oid], "已报价")
    assert said == "订单号「JX261012001」的状态已改成「已报价」（原为「草稿」）。"
    blank = _order(conn, "")
    assert order_ops.set_status(conn, [blank], "已报价") == (
        "「甲客户 · 项目」这一单（订单号未提供）的状态已改成「已报价」（原为「草稿」）。")
    assert conn.execute("SELECT status FROM orders WHERE id = ?", (oid,)).fetchone()[0] == "quoted"
    rows = changelog.list_changes(conn, order_id=oid)
    hit = [r for r in rows if r["action"] == "update_order_field"]
    assert len(hit) == 1 and hit[0]["field"] == "状态"
    assert "草稿 改成 已报价" in hit[0]["text"]
    # 本来就是的不写、不记
    assert "本来就是「已报价」" in order_ops.set_status(conn, [oid], "quoted")
    assert len([r for r in changelog.list_changes(conn, order_id=oid)
                if r["action"] == "update_order_field"]) == 1


def test_set_status_refuses_an_unknown_status_and_writes_nothing(conn) -> None:
    oid = _order(conn, "JX261012002")
    with pytest.raises(ValueError, match="认不出"):
        order_ops.set_status(conn, [oid], "报废")
    assert conn.execute("SELECT status FROM orders WHERE id = ?", (oid,)).fetchone()[0] == "draft"
    with pytest.raises(ValueError):
        order_ops.set_status(conn, [], "quoted")


def test_set_status_in_bulk_counts_each_kind(conn) -> None:
    a, b, c = (_order(conn, f"JX26101200{i}") for i in (3, 4, 5))
    order_ops.set_status(conn, [c], "delivered")
    said = order_ops.set_status(conn, [a, b, c, 99999], "delivered")
    assert said == "2 单的状态改成了「已交付」，1 单本来就是「已交付」，1 单已经不在库里了。"
    got = {r[0]: r[1] for r in conn.execute("SELECT id, status FROM orders")}
    assert got[a] == got[b] == got[c] == "delivered"


def test_validate_order_field_checks_the_status() -> None:
    assert order_ops.validate_order_field("status", "closed") == ""
    assert order_ops.validate_order_field("status", "已关闭") == ""
    assert "认不出" in order_ops.validate_order_field("status", "whatever")


def test_the_ai_tool_goes_through_the_same_gate(conn) -> None:
    from bll.ai.tools import _update_order_field

    oid = _order(conn, "JX261012006")
    assert "认不出" in _update_order_field(conn, {"order_no": "JX261012006", "field": "status",
                                                  "value": "nonsense"})
    said = _update_order_field(conn, {"order_no": "JX261012006", "field": "status", "value": "confirmed"})
    assert "已改成「已确认」" in said
    assert any(r["field"] == "状态" for r in changelog.list_changes(conn, order_id=oid))


# ---------------------------------------------------------------- 资源页

def _page(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "status.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    c = real(db_path)
    ids = {}
    for key, no in (("A", "JX261001001"), ("B", "JX261001002")):
        ids[key] = c.execute("INSERT INTO orders(order_no, customer, project_name, order_date)"
                             " VALUES(?,?,?,?)", (no, "甲客户", "项目", "2026-10-01")).lastrowid
    c.commit()
    c.close()
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False        # noqa: SLF001
    page._confirm_dialogs = False     # noqa: SLF001
    page.resize(1200, 800)
    page.show()
    page.refresh()
    for _ in range(3):
        QApplication.processEvents()
    return page, ids, db_path


def _status_of(db_path, oid) -> str:
    from bll.store import db as db_mod

    c = db_mod.connect(db_path)
    try:
        return c.execute("SELECT status FROM orders WHERE id = ?", (oid,)).fetchone()[0]
    finally:
        c.close()


def _status_menu(menu):
    return next(a.menu() for a in menu.actions() if a.menu() is not None and a.text().startswith("改状态"))


def test_the_order_menu_has_a_status_submenu_that_changes_the_selected_orders(monkeypatch, tmp_path) -> None:
    from tests import probes_shell as ps

    page, ids, db_path = _page(monkeypatch, tmp_path)
    try:
        page.set_view_mode("cards", remember=False)
        ps.relayout(page._order_grid)                              # noqa: SLF001
        QApplication.processEvents()
        menu = page._order_menu.build_menu(page._order_grid.card_rect(ids["A"]).center())  # noqa: SLF001
        sub = _status_menu(menu)
        names = [a.text() for a in sub.actions()]
        assert names == ["草稿", "已确认", "已报价", "已交付", "已关闭"]
        assert [a.isChecked() for a in sub.actions()] == [True, False, False, False, False]
        next(a for a in sub.actions() if a.text() == "已报价").trigger()
        assert _status_of(db_path, ids["A"]) == "quoted"
        assert _status_of(db_path, ids["B"]) == "draft"
        assert "已报价" in page._hint.text()                       # noqa: SLF001
        # 卡片与表格跟着变（同一份行缓存）
        row = next(r for r in page._order_rows if r["id"] == ids["A"])  # noqa: SLF001
        assert row["status"] == "quoted"
    finally:
        page.close()


def test_the_status_submenu_acts_on_every_selected_order(monkeypatch, tmp_path) -> None:
    page, ids, db_path = _page(monkeypatch, tmp_path)
    try:
        rows = [r for r in page._order_rows]                       # noqa: SLF001
        from PySide6.QtWidgets import QMenu

        menu = QMenu()
        page._orders_menu_extra(menu, rows)                        # noqa: SLF001
        sub = _status_menu(menu)
        assert "（2 单）" in next(a.text() for a in menu.actions() if a.menu() is sub)
        next(a for a in sub.actions() if a.text() == "已关闭").trigger()
        assert _status_of(db_path, ids["A"]) == _status_of(db_path, ids["B"]) == "closed"
    finally:
        page.close()


def test_the_summary_tab_status_box_follows_the_folder_and_writes(monkeypatch, tmp_path) -> None:
    page, ids, db_path = _page(monkeypatch, tmp_path)
    try:
        combo = page._status_combo                                 # noqa: SLF001
        page.enter_folder(ids["B"])
        QApplication.processEvents()
        assert combo.isEnabled() and combo.currentData() == "draft"
        i = combo.findData("delivered")
        combo.setCurrentIndex(i)
        combo.activated.emit(i)
        assert _status_of(db_path, ids["B"]) == "delivered"
        assert _status_of(db_path, ids["A"]) == "draft"
        assert combo.currentData() == "delivered"
        page.leave_folder()
        QApplication.processEvents()
        assert not combo.isEnabled(), "没有当前单就灰着"
    finally:
        page.close()
