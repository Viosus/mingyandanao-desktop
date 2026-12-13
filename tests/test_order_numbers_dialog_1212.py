"""「订单号」那一窗与几个订单号的另几处入口（2026-12-12 用户第 1 条：「『订单号』那一格能写几个号，哪一个都能删，
哪一个当订单号由人挑（第一个）」）。

钉的是：窗里两列「用作 | 号」、第一行写「订单号」后面写「另记」，加 / 删 / 设为订单号三颗键，确定之前核形态与写了两遍；
资源页「填订单号 / 改订单号」给一串号整组换（`order_ops.set_order_numbers`），检索栏锁着的号还在就照留；
检索栏的订单号名册收另记的号；明言AI 的 `order_rename` 收 `new_nos`、卡片之前先核、卡上那一句写清整组；
`get_order` 列「已制合同」每一份录没录进 ERP。离屏、临时库、零联网。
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
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from bll.store import db, folder_actions as fa, order_ops  # noqa: E402
from tests.inbox_builders import add_file  # noqa: E402

_app = QApplication.instance() or QApplication([])


# ---------------------------------------------------------------- 窗


def _dlg(numbers=()):
    from ui.widgets.order_numbers_dialog import OrderNumbersDialog

    return OrderNumbersDialog(list(numbers), title=fa.CHANGE_NO_LABEL)


def _cells(dlg) -> list[tuple[str, str]]:
    t = dlg._table                                                    # noqa: SLF001
    return [(t.item(r, 0).text(), t.item(r, 1).text()) for r in range(t.rowCount())]


def test_the_window_shows_the_order_number_first_and_the_rest_as_extras():
    dlg = _dlg(["JX261212001", "JX261212002", "JX261212003"])
    try:
        assert dlg._table.horizontalHeaderItem(0).text() == fa.ORDER_NOS_COLUMNS[0]          # noqa: SLF001
        assert _cells(dlg) == [(fa.ORDER_NO_PRIMARY, "JX261212001"), (fa.ORDER_NO_EXTRA, "JX261212002"),
                               (fa.ORDER_NO_EXTRA, "JX261212003")]
        from ui.widgets.min_rows import rows_height

        assert dlg._table.minimumHeight() >= rows_height(dlg._table, 3)                      # noqa: SLF001 - 铁律 13
        dlg._table.selectRow(2)                                                              # noqa: SLF001
        dlg.make_primary()
        assert [n for _r, n in _cells(dlg)] == ["JX261212003", "JX261212001", "JX261212002"]
        assert _cells(dlg)[0][0] == fa.ORDER_NO_PRIMARY
        dlg._table.selectRow(0)                                                              # noqa: SLF001
        dlg.drop_selected()
        assert dlg.numbers() == ["JX261212001", "JX261212002"], "删掉订单号那一行：下一行成了订单号"
        assert _cells(dlg)[0][0] == fa.ORDER_NO_PRIMARY
    finally:
        dlg.deleteLater()


def test_the_window_opens_with_one_empty_row_and_checks_before_closing():
    dlg = _dlg([])
    try:
        assert _cells(dlg) == [(fa.ORDER_NO_PRIMARY, "")]
        dlg._table.item(0, 1).setText("jx261212009")                                         # noqa: SLF001
        dlg.add_number()
        dlg._table.item(1, 1).setText("JX261212009")                                         # noqa: SLF001
        assert not dlg.try_accept()
        status = dlg.findChild(QLabel, "orderNosStatus").text()
        assert status == "「JX261212009」写了两遍。"
        dlg._table.item(1, 1).setText("LS1")                                                 # noqa: SLF001
        assert not dlg.try_accept() and dlg.findChild(QLabel, "orderNosStatus").text()
        dlg._table.item(1, 1).setText("")                                                    # noqa: SLF001
        assert dlg.try_accept() and dlg.numbers() == ["jx261212009"]
    finally:
        dlg.deleteLater()


def test_the_window_says_so_when_nothing_is_picked():
    dlg = _dlg(["JX261212001"])
    try:
        dlg._table.clearSelection()                                                          # noqa: SLF001
        dlg._table.setCurrentCell(-1, -1)                                                    # noqa: SLF001
        dlg.drop_selected()
        assert dlg.findChild(QLabel, "orderNosStatus").text() == fa.ORDER_NO_NONE_PICKED
        assert dlg.numbers() == ["JX261212001"]
    finally:
        dlg.deleteLater()


def test_the_window_buttons_are_names_only():
    from PySide6.QtWidgets import QPushButton

    dlg = _dlg(["JX261212001"])
    try:
        names = {b.text() for b in dlg.findChildren(QPushButton)}
        assert {fa.ORDER_NO_ADD, fa.ORDER_NO_DROP, fa.ORDER_NO_MAKE_PRIMARY, fa.ORDER_NO_OK, "取消"} <= names
        assert all(not b.toolTip() for b in dlg.findChildren(QPushButton))
    finally:
        dlg.deleteLater()


# ---------------------------------------------------------------- 资源页：整组换、检索栏、名册


@pytest.fixture
def orders_page(monkeypatch, tmp_path):
    from activity import inbox_board

    db_path = str(tmp_path / "nos.db")
    real = db.connect
    monkeypatch.setattr(db, "connect", lambda p=None: real(db_path))
    monkeypatch.setattr(inbox_board, "AUTO", False)
    from activity.orders_activity import OrdersActivity

    p = OrdersActivity()
    p._exec_dialogs = False          # noqa: SLF001
    p._confirm_dialogs = False       # noqa: SLF001
    p.resize(1200, 820)
    p.show()
    yield p
    p.inbox_board.shutdown()
    p.contract_drafts.shutdown()
    p.deleteLater()
    _app.processEvents()


def _new_order(order_no: str = "") -> int:
    conn = db.connect()
    try:
        oid, _ = order_ops.create_order(conn, customer="嘉林建设集团有限公司", project_name="尊御府", order_no=order_no)
        return int(oid)
    finally:
        conn.close()


def _numbers(oid: int) -> list[str]:
    conn = db.connect()
    try:
        return order_ops.order_numbers(conn, oid)
    finally:
        conn.close()


def test_renaming_with_a_list_replaces_the_whole_set(orders_page):
    page = orders_page
    oid = _new_order("JX261212001")
    page.refresh()
    said = page.rename_order(oid, ["JX261212002", "jx261212001"])
    assert said.startswith("订单号已从「JX261212001」改成「JX261212002」，另记「JX261212001」"), said
    assert _numbers(oid) == ["JX261212002", "JX261212001"]
    assert page._hint.text() == said                                                         # noqa: SLF001
    said = page.rename_order(oid, [])
    assert said.startswith("订单号「JX261212002、JX261212001」已清掉"), said
    assert _numbers(oid) == []


def test_the_search_box_locks_on_an_extra_number_and_keeps_it(orders_page):
    from activity.orders_activity import OrdersActivity

    page = orders_page
    oid = _new_order("JX261212011")
    conn = db.connect()
    try:
        order_ops.set_order_numbers(conn, oid, ["JX261212011", "JX261212012"])
        index = OrdersActivity._index_data(conn)["order_index"]
    finally:
        conn.close()
    assert index.get("JX261212012") == oid, "另记的号也进名册"
    page._f_order_no.setText("JX261212012")                                                 # noqa: SLF001
    page.refresh()
    assert page._search_box_order() == oid                                                  # noqa: SLF001
    page.rename_order(oid, ["JX261212013", "JX261212012"])
    assert page._f_order_no.text() == "JX261212012", "锁着的那个号还在这一单上：照留"           # noqa: SLF001
    page.rename_order(oid, ["JX261212013"])
    assert page._f_order_no.text() == "JX261212013", "锁着的号拿掉了：写新的订单号"            # noqa: SLF001


def test_renaming_offscreen_without_a_value_does_not_open_a_window(orders_page):
    page = orders_page
    oid = _new_order()
    page.refresh()
    assert page.rename_order(oid) == "离屏模式不弹对话框。"


# ---------------------------------------------------------------- 明言AI


def _ai_conn():
    conn = db.connect(":memory:")
    a, _ = order_ops.create_order(conn, customer="冠鲁", project_name="", order_no="JX261212021")
    return conn, int(a)


def test_order_rename_takes_the_whole_set_of_numbers():
    from bll.ai import library_tools, tools

    conn, oid = _ai_conn()
    try:
        args = {"order_id": oid, "new_nos": ["JX261212022", "JX261212021"]}
        assert library_tools.precheck_order_rename(conn, args) == ""
        brief = tools.TOOLS["order_rename"].brief(conn, args, None)
        assert brief.title == "改订单号"
        assert brief.said.endswith("的订单号改成「JX261212022」，另记「JX261212021」。"), brief.said
        said = library_tools.order_rename(conn, args)
        assert said.startswith("订单号已从「JX261212021」改成「JX261212022」"), said
        assert order_ops.order_numbers(conn, oid) == ["JX261212022", "JX261212021"]
        bad = library_tools.precheck_order_rename(conn, {"order_id": oid, "new_nos": ["JX261212022", "jx261212022"]})
        assert bad == "订单号没有改：「JX261212022」写了两遍。"
        cleared = tools.TOOLS["order_rename"].brief(conn, {"order_id": oid, "new_nos": []}, None)
        assert cleared.title == "清掉订单号"
        assert "已清掉" in library_tools.order_rename(conn, {"order_id": oid, "new_nos": []})
        assert order_ops.order_numbers(conn, oid) == []
        assert "参数缺失：new_no" in library_tools.order_rename(conn, {"order_id": oid})
        assert "new_nos" in tools.TOOLS["order_rename"].parameters["properties"]
        assert tools.TOOLS["order_rename"].parameters["required"] == []
    finally:
        conn.close()


def test_order_rename_card_says_what_happens_to_the_extra_numbers():
    """复核（2026-12-12）：这个文件夹另记着号时，`new_no` 清掉订单号会让另记的第一个改作订单号——卡上照执行之后的样子写，
    「现在的订单号」摆全部号；不许只写「清掉」。"""
    from bll.ai import library_tools, tools

    conn, oid = _ai_conn()
    try:
        order_ops.add_order_no(conn, oid, "JX261212022")
        rows = lambda b: {r.name: r.value for r in b.rows}  # noqa: E731
        cleared = tools.TOOLS["order_rename"].brief(conn, {"order_id": oid, "new_no": ""}, None)
        assert cleared.title == "改订单号", cleared
        assert cleared.said.endswith("的订单号，原先另记的「JX261212022」改作订单号。"), cleared.said
        assert rows(cleared)["现在的订单号"] == "JX261212021、JX261212022"
        assert rows(cleared)["改成"] == "「JX261212022」"
        changed = tools.TOOLS["order_rename"].brief(conn, {"order_id": oid, "new_no": "JX261212023"}, None)
        assert rows(changed)["改成"] == "「JX261212023」，另记「JX261212022」"
        said = library_tools.order_rename(conn, {"order_id": oid, "new_no": ""})
        assert "「JX261212022」现在是这一单的订单号" in said, said
        assert order_ops.order_numbers(conn, oid) == ["JX261212022"]
        alone = tools.TOOLS["order_rename"].brief(conn, {"order_id": oid, "new_no": ""}, None)
        assert alone.title == "清掉订单号" and rows(alone)["改成"] == "清掉"
    finally:
        conn.close()


def test_get_order_lists_each_final_contract_and_whether_it_is_in_erp():
    from bll import erp_entry
    from bll.ai import tools

    conn, oid = _ai_conn()
    try:
        a = add_file(conn, oid, "皇派合同.xlsx", doc_kind="contract_final")
        b = add_file(conn, oid, "派雅合同.xlsx", doc_kind="contract_final")
        conn.execute("UPDATE orders SET order_no = '' WHERE id = ?", (oid,))
        conn.commit()
        erp_entry.save(conn, oid, {"items": [{"glass_no": "A"}], "source_file": "皇派合同.xlsx"}, file_id=a)
        erp_entry.mark_done(conn, oid, "JX261212031", {"djno": "JX261212031"}, file_id=a)
        got = tools.TOOLS["get_order"].handler(conn, {"order_id": oid})
    finally:
        conn.close()
    line = next(x for x in got.splitlines() if x.startswith("已制合同："))
    assert f"#{a} 皇派合同.xlsx（录进 ERP：JX261212031）" in line and f"#{b} 派雅合同.xlsx（没录进 ERP）" in line


def test_a_number_still_being_typed_is_taken_when_ok_is_pressed():
    """人还在「号」那一格里打字就点了「确定」：编辑器里的字照样算上（不然打了的号一声不响没了）。"""
    from PySide6.QtWidgets import QLineEdit

    dlg = _dlg(["JX261212041"])
    dlg.show()
    try:
        dlg.add_number()
        _app.processEvents()
        editors = [e for e in dlg._table.findChildren(QLineEdit) if e.isVisible()]          # noqa: SLF001
        assert editors, "加一个号之后那一格当场在编辑"
        editors[-1].setText("JX261212042")
        assert dlg.try_accept()
        assert dlg.numbers() == ["JX261212041", "JX261212042"]
    finally:
        dlg.close()
        dlg.deleteLater()
