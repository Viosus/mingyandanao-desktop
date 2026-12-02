# -*- coding: utf-8 -*-
"""订单状态能改（2026-10-12 用户「订单文件夹中的状态一栏现在没法调，需要有个地方调」；2026-10-24 状态按阶段重做：
信息收集中 / 信息补充中 / 信息收集完全 / 信息N次补充完成，旧的五个删了替换掉）。

这里锁：① `order_ops.set_status` 只收能手改的两种（码或中文名）、批量、本来就是的不写、每单记一笔变更日志
（动作沿用老客户端认得的 `update_order_field`）；② AI 工具改 status 走同一个口子；③ 资源页订单右键「改状态」
子菜单只摆那两种（选中几单改几单、当前状态打勾）；④ 文件夹那一行的「信息收集完全」键跟着这一单亮 / 灰、点了就标；
⑤ 收件箱自动改了状态，行缓存、卡片、概要那一行、概况、那颗键跟着换。状态机本身在 `tests/test_order_status_flow.py`。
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
    assert order_ops.status_code("complete") == "complete"
    assert order_ops.status_code("COMPLETE") == "complete"
    assert order_ops.status_code("信息收集完全") == "complete"
    assert order_ops.status_code("信息收集中") == "collecting"
    assert order_ops.status_code("收集完了") == ""
    assert order_ops.status_code("") == ""


def test_set_status_writes_logs_and_says_so(conn) -> None:
    oid = _order(conn, "JX261012001")
    said = order_ops.set_status(conn, [oid], "信息收集完全")
    assert said == "订单号「JX261012001」的状态已改成「信息收集完全」（原为「信息收集中」）。"
    blank = _order(conn, "")
    assert order_ops.set_status(conn, [blank], "信息收集完全") == (
        "「甲客户 · 项目」这一单（订单号未提供）的状态已改成「信息收集完全」（原为「信息收集中」）。")
    assert conn.execute("SELECT status FROM orders WHERE id = ?", (oid,)).fetchone()[0] == "complete"
    rows = changelog.list_changes(conn, order_id=oid)
    hit = [r for r in rows if r["action"] == "update_order_field"]
    assert len(hit) == 1 and hit[0]["field"] == "状态"
    assert "信息收集中 改成 信息收集完全" in hit[0]["text"]
    # 本来就是的不写、不记
    assert "本来就是「信息收集完全」" in order_ops.set_status(conn, [oid], "complete")
    assert len([r for r in changelog.list_changes(conn, order_id=oid)
                if r["action"] == "update_order_field"]) == 1


def test_set_status_refuses_an_unknown_status_and_writes_nothing(conn) -> None:
    oid = _order(conn, "JX261012002")
    with pytest.raises(ValueError, match="认不出"):
        order_ops.set_status(conn, [oid], "报废")
    with pytest.raises(ValueError, match="不能手改"):
        order_ops.set_status(conn, [oid], "信息补充中")
    assert conn.execute("SELECT status FROM orders WHERE id = ?", (oid,)).fetchone()[0] == "collecting"
    with pytest.raises(ValueError):
        order_ops.set_status(conn, [], "complete")


def test_set_status_in_bulk_counts_each_kind(conn) -> None:
    a, b, c = (_order(conn, f"JX26101200{i}") for i in (3, 4, 5))
    order_ops.set_status(conn, [c], "complete")
    said = order_ops.set_status(conn, [a, b, c, 99999], "complete")
    assert said == "2 单的状态改成了「信息收集完全」，1 单本来就是「信息收集完全」，1 单已经不在库里了。"
    got = {r[0]: r[1] for r in conn.execute("SELECT id, status FROM orders")}
    assert got[a] == got[b] == got[c] == "complete"


def test_validate_order_field_checks_the_status() -> None:
    assert order_ops.validate_order_field("status", "complete") == ""
    assert order_ops.validate_order_field("status", "信息收集中") == ""
    assert "认不出" in order_ops.validate_order_field("status", "whatever")
    assert "不能手改" in order_ops.validate_order_field("status", "信息补充中")


def test_the_ai_tool_goes_through_the_same_gate(conn) -> None:
    from bll.ai.tools import _update_order_field

    oid = _order(conn, "JX261012006")
    assert "认不出" in _update_order_field(conn, {"order_no": "JX261012006", "field": "status",
                                                  "value": "nonsense"})
    assert "不能手改" in _update_order_field(conn, {"order_no": "JX261012006", "field": "status",
                                                    "value": "topping_up"})
    said = _update_order_field(conn, {"order_no": "JX261012006", "field": "status", "value": "complete"})
    assert "已改成「信息收集完全」" in said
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


#: 取过子菜单的那几个动作留在这里。PySide2（Win7 那套）上从一个临时的 QAction 包装对象取出来的子菜单，
#: 那个包装对象一被回收它就跟着「已删除」——菜单本身好好的（真点右键没有这回事），只是测试里拿不住。
_KEPT: list = []


def _status_action(menu):
    act = next(a for a in menu.actions() if a.menu() is not None and a.text().startswith("改状态"))
    _KEPT.append(act)
    return act


def _status_menu(menu):
    return _status_action(menu).menu()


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
        assert names == ["信息收集中", "信息收集完全"], "只摆能手改的两种"
        assert [a.isChecked() for a in sub.actions()] == [True, False]
        next(a for a in sub.actions() if a.text() == "信息收集完全").trigger()
        assert _status_of(db_path, ids["A"]) == "complete"
        assert _status_of(db_path, ids["B"]) == "collecting"
        assert "信息收集完全" in page._hint.text()                   # noqa: SLF001
        # 卡片与表格跟着变（同一份行缓存）
        row = next(r for r in page._order_rows if r["id"] == ids["A"])  # noqa: SLF001
        assert row["status"] == "complete"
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
        assert "（2 单）" in _status_action(menu).text()
        next(a for a in sub.actions() if a.text() == "信息收集完全").trigger()
        assert _status_of(db_path, ids["A"]) == _status_of(db_path, ids["B"]) == "complete"
    finally:
        page.close()


def test_the_folder_row_button_marks_the_order_complete(monkeypatch, tmp_path) -> None:
    page, ids, db_path = _page(monkeypatch, tmp_path)
    try:
        btn = page._complete_btn                                   # noqa: SLF001
        assert btn.text() == "信息收集完全" and not btn.isEnabled(), "没有当前单灰着"
        page.enter_folder(ids["B"])
        QApplication.processEvents()
        assert btn.isEnabled()
        assert "信息收集中" in page._folder_meta.text()              # noqa: SLF001
        assert "状态：信息收集中" in page._summary.text()             # noqa: SLF001
        btn.click()
        QApplication.processEvents()
        assert _status_of(db_path, ids["B"]) == "complete"
        assert _status_of(db_path, ids["A"]) == "collecting"
        assert not btn.isEnabled(), "已是信息收集完全：灰着（不说为什么）"
        assert "信息收集完全" in page._folder_meta.text()            # noqa: SLF001
        assert "状态：信息收集完全" in page._summary.text()           # noqa: SLF001
        assert "已改成「信息收集完全」" in page._hint.text()          # noqa: SLF001
        # 收件箱自动标成「信息1次补充完成」：行、卡片、概要、概况、键都跟着换，不连库
        page._inbox.put_status(ids["B"], "supplemented:1")         # noqa: SLF001
        QApplication.processEvents()
        row = next(r for r in page._order_rows if r["id"] == ids["B"])   # noqa: SLF001
        assert row["status"] == "supplemented:1"
        assert "信息1次补充完成" in page._folder_meta.text()         # noqa: SLF001
        assert "状态：信息1次补充完成" in page._summary.text()        # noqa: SLF001
        assert btn.isEnabled(), "补充过了：要人再标一次"
        r = next(i for i, o in enumerate(page._order_rows) if o["id"] == ids["B"])   # noqa: SLF001
        assert page._orders_table.item(r, 3).text() == "信息1次补充完成"              # noqa: SLF001
        page.leave_folder()
        QApplication.processEvents()
        assert not btn.isEnabled(), "没有当前单就灰着"
    finally:
        page.close()
