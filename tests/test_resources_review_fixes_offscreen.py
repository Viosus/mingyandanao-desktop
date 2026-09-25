"""资源页 P6 复核（2026-09-24）逐条上锁：对抗式复核用离屏探针复现出来的十一处，每条一个用例，
去掉修法就红。

1. 检索栏日期写错时进另一单的文件夹：屏幕上还是上一回列表层的那一堆文件，还说「N 份文件」；
2. 面包屑上的「···」按列表的选中来搭：多选了 C、B 再进 B，删除 / 出单打到 C 上；
3. 「详细信息」换排序后多选按行号留着，落到没点过的单上；
4. 多选时右键 B，「这一单」那几项却打在选中的第一张（C）上；
5. Ctrl+点把一张 / 一行从多选里拿掉，多选被收回成它一张，它还成了当前单；
6. 连不上库时进另一单的文件夹，概况与更改记录还是上一单的；
7. Ctrl+K 里没挂单的文件带 focus=files，跳进了人上回点中的那一单的文件夹（bll 那半在 test_quick_search）；
8. 「改单据类型」把插件写进来的英文码原样写进提示与更改记录；
9. 一回都没列出来过就换排序，数目角标摆出「0」；
10. 连不上库时按关键词定位，说「台账里没找到」；
11. 「详细信息」两张表回车打不开东西（文件头写着「双击 / 回车」）。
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

from PySide6.QtCore import QItemSelection, QItemSelectionModel, QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QWidget  # noqa: E402

from tests.test_resources_page_offscreen import _file_ids, _page, _settle, _table_nos, _wait  # noqa: E402

_CTRL = Qt.KeyboardModifier.ControlModifier
_REASON = "网络断了"


@pytest.fixture(autouse=True)
def _release_stale_input():
    """带修饰键的鼠标事件之后离屏平台的全局修饰键会停在 Ctrl 上，后面用例的 selectRow 会变成
    「Ctrl+点」——每条用例之后对一个临时窗口松一次 Ctrl / Shift / 左键（都不带修饰键）。"""
    yield
    probe = QWidget()
    probe.resize(10, 10)
    probe.show()
    QTest.keyRelease(probe, Qt.Key.Key_Control, Qt.KeyboardModifier.NoModifier)
    QTest.keyRelease(probe, Qt.Key.Key_Shift, Qt.KeyboardModifier.NoModifier)
    QTest.mouseRelease(probe, Qt.MouseButton.LeftButton)
    probe.close()
    probe.deleteLater()


def _take_db_down(monkeypatch) -> None:
    from bll.store import db as db_mod

    def boom(*_a, **_k):
        raise OSError(_REASON)

    monkeypatch.setattr(db_mod, "connect", boom)


def _texts(menu) -> list:
    return [a.text() for a in menu.actions() if not a.isSeparator()]


def _action(menu, text):
    return next(a for a in menu.actions() if a.text() == text)


def _card_keys(page) -> set:
    grid = page._order_grid                                        # noqa: SLF001
    model = grid.card_model()
    return {model.item(i.row()).key for i in grid.selectionModel().selectedIndexes()}


def _row_nos(page) -> list:
    t = page._orders_table                                         # noqa: SLF001
    return sorted(t.item(i.row(), 0).text() for i in t.selectionModel().selectedRows())


def _cards_view(page) -> None:
    page.set_view_mode("cards", remember=False)
    _settle()
    page._order_grid.relayout()                                    # noqa: SLF001
    _settle()


def _ctrl_pick_cards(page, first, second) -> None:
    """单击 first、Ctrl+点 second（等 120ms 那次挑单同步走完），再把 Ctrl 松掉。"""
    grid = page._order_grid                                        # noqa: SLF001
    QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=grid.card_rect(first).center())
    QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, _CTRL, grid.card_rect(second).center())
    _wait(250)
    QTest.keyRelease(grid, Qt.Key.Key_Control, Qt.KeyboardModifier.NoModifier)


def _select_table_rows(page, nos) -> None:
    """不经鼠标（不带修饰键）直接让订单表选中这几单。"""
    t = page._orders_table                                         # noqa: SLF001
    model = t.model()
    selection = QItemSelection()
    for no in nos:
        r = _table_nos(page).index(no)
        selection.select(model.index(r, 0), model.index(r, t.columnCount() - 1))
    t.selectionModel().select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect)


# ---------------------------------------------------------------- 1. 日期写错

def test_a_bad_date_still_lists_the_folder_you_open_and_nothing_else(monkeypatch, tmp_path) -> None:
    """文件夹不叠检索栏的条件：日期写错了照样只列这一单；原先整个 return，B 的文件夹里摆着 A 的合同等
    四份，还说「已打开合同号「JX-B」的文件夹，4 份文件」，删除文件 / 归到合同号会打在别的单的文件上。"""
    page, ids, _ = _page(monkeypatch, tmp_path)
    everything = {ids["f_own"], ids["f_sheet"], ids["f_loose"], ids["f_b"]}
    assert _file_ids(page) == everything
    page._f_date_from.setText("2026/09/01")                        # noqa: SLF001 - 写错格式
    page.refresh()
    assert "格式不对" in page._hint.text()                         # noqa: SLF001
    assert _file_ids(page) == everything, "列表层列不了：已列出来的原样留着（列不出不等于没有）"

    said = page.enter_folder(ids["B"])
    assert page.folder_key() == ids["B"]
    assert _file_ids(page) == {ids["f_b"]}
    assert page._files_table.rowCount() == 1                       # noqa: SLF001
    assert "JX-B" in said and "1 份文件" in said
    assert "资源列表没重列" in said, "列表还是上一回的，要说一声"
    assert "JX-B" in page._summary_title.text()                    # noqa: SLF001


def test_a_bad_date_in_the_scope_view_clears_what_is_not_this_layers(monkeypatch, tmp_path) -> None:
    """范围视图照检索栏列，日期写错就列不了：上一层剩下的那几份清掉、说为什么，不报「N 份文件」；
    概况与更改记录换了讲的对象（列表层 → 范围），同样清掉说列不出。"""
    page, ids, _ = _page(monkeypatch, tmp_path)
    page._f_date_from.setText("2026/09/01")                        # noqa: SLF001
    page.refresh()
    said = page.enter_scope_view()
    assert _file_ids(page) == set() and page._files_table.rowCount() == 0   # noqa: SLF001
    assert "列不出文件" in said and "份文件" not in said
    assert "格式不对" in page._files_note.text()                   # noqa: SLF001
    assert page._summary.text().startswith("列不出")               # noqa: SLF001
    assert page._log_note.text().startswith("列不出") and page._log_table.rowCount() == 0  # noqa: SLF001
    assert "还没有" not in page._log_note.text()                   # noqa: SLF001


# ---------------------------------------------------------------- 2. 面包屑上的「···」

def test_the_crumb_menu_only_speaks_of_the_open_folder(monkeypatch, tmp_path) -> None:
    page, ids, _ = _page(monkeypatch, tmp_path, show=True)
    try:
        _cards_view(page)
        _ctrl_pick_cards(page, ids["C"], ids["B"])
        assert _card_keys(page) == {ids["C"], ids["B"]}
        page.enter_folder(ids["B"])
        menu = page._show_crumb_menu()                             # noqa: SLF001
        texts = _texts(menu)
        assert "复制全部信息" in texts and "从列表中删除" in texts, texts
        assert not any("（2" in t for t in texts), "列表里另外选着的那一张不算「这一单」"

        exported = []
        monkeypatch.setattr(page, "_export_doc", lambda k: exported.append(page.current_order_id()) or "")
        _action(menu, "按库里这一单出合同…").trigger()
        assert exported == [ids["B"]]

        deleted = []
        import bll.store.deletes as deletes
        import ui.widgets.confirm_dialog as confirm_dialog

        monkeypatch.setattr(confirm_dialog, "ask", lambda *a, **k: True)
        monkeypatch.setattr(deletes, "delete_order", lambda _conn, oid: deleted.append(oid) or "")
        _action(page._show_crumb_menu(), "从列表中删除").trigger()     # noqa: SLF001
        assert deleted == [ids["B"]], "面包屑上删的只能是开着的这一单"

        _action(page._show_crumb_menu(), "看这一单的文件").trigger()   # noqa: SLF001
        assert page.folder_key() == ids["B"]
        assert _card_keys(page) == {ids["C"], ids["B"]}, "面包屑菜单不去改列表里人选的那几张"
    finally:
        page.close()


# ---------------------------------------------------------------- 3. 换排序后的选中

def test_a_multi_selection_follows_the_orders_not_the_row_numbers(monkeypatch, tmp_path) -> None:
    page, ids, _ = _page(monkeypatch, tmp_path, show=True)
    t = page._orders_table                                         # noqa: SLF001
    try:
        page.set_view_mode("rows", remember=False)
        page.set_sort("order_date", remember=False)
        _settle()
        assert _table_nos(page) == ["JX-C", "JX-A", "JX-B"]

        def center(r):
            return t.visualRect(t.model().index(r, 1)).center()

        QTest.mouseClick(t.viewport(), Qt.MouseButton.LeftButton, pos=center(0))          # JX-C
        QTest.mouseClick(t.viewport(), Qt.MouseButton.LeftButton, _CTRL, center(1))       # + JX-A
        QTest.keyRelease(t, Qt.Key.Key_Control, Qt.KeyboardModifier.NoModifier)
        _settle()
        assert _row_nos(page) == ["JX-A", "JX-C"]
        page.set_sort("contract_no", remember=False)
        _settle()
        assert _table_nos(page) == ["JX-A", "JX-B", "JX-C"]
        assert _row_nos(page) == ["JX-A", "JX-C"], "选中落到了没点过的单上"
        assert [r["contract_no"] for r in page._orders_menu.selected_rows()] == ["JX-A", "JX-C"]  # noqa: SLF001
        assert page.current_order_no() == "JX-A"
        page.refresh()                                             # 刷新（行也可能挪位）同理
        assert _row_nos(page) == ["JX-A", "JX-C"]
    finally:
        page.close()


def test_the_card_multi_selection_survives_a_sort_change(monkeypatch, tmp_path) -> None:
    """卡片那边模型一重置选中就清空：换排序后按 key 找回来（不错位，也不丢）。"""
    page, ids, _ = _page(monkeypatch, tmp_path, show=True)
    try:
        _cards_view(page)
        _ctrl_pick_cards(page, ids["C"], ids["B"])
        page.set_sort("contract_no", remember=False)
        _settle()
        assert _card_keys(page) == {ids["C"], ids["B"]}
        assert page.current_order_id() == ids["B"]
        assert page._order_grid.current_item().key == ids["B"]     # noqa: SLF001
    finally:
        page.close()


# ---------------------------------------------------------------- 4. 右键点在哪一张，「这一单」就是哪一张

def test_single_order_items_act_on_the_card_you_right_clicked(monkeypatch, tmp_path) -> None:
    page, ids, _ = _page(monkeypatch, tmp_path, show=True)
    try:
        _cards_view(page)
        _ctrl_pick_cards(page, ids["C"], ids["B"])
        exported = []
        monkeypatch.setattr(page, "_export_doc", lambda k: exported.append(page.current_order_id()) or "")
        menu = page._order_menu.build_menu(page._order_grid.card_rect(ids["C"]).center())  # noqa: SLF001
        assert "复制全部信息（2 张）" in _texts(menu), "多选还在（批量项照旧打在选中的几张上）"
        _action(menu, "按库里这一单出合同…").trigger()
        assert exported == [ids["C"]], "右键点在 C 上，出的就是 C"
        menu = page._order_menu.build_menu(page._order_grid.card_rect(ids["B"]).center())  # noqa: SLF001
        _action(menu, "看这一单的文件").trigger()
        assert page.folder_key() == ids["B"]
    finally:
        page.close()


def test_single_order_items_act_on_the_row_you_right_clicked(monkeypatch, tmp_path) -> None:
    page, ids, _ = _page(monkeypatch, tmp_path, show=True)
    t = page._orders_table                                         # noqa: SLF001
    try:
        page.set_view_mode("rows", remember=False)
        _settle()
        _select_table_rows(page, ["JX-C", "JX-B"])
        r_b = _table_nos(page).index("JX-B")
        menu = page._orders_menu.build_menu(t.visualItemRect(t.item(r_b, 2)).center())  # noqa: SLF001
        assert "从列表中删除（2 条）" in _texts(menu)
        assert _action(menu, "只看客户「别家」").isEnabled(), "客户取的是点着的那一行（B 是别家）"
        _action(menu, "看这一单的文件").trigger()
        assert page.folder_key() == ids["B"]
    finally:
        page.close()


def test_a_menu_that_points_at_nothing_uses_the_current_card_or_says_why(monkeypatch, tmp_path) -> None:
    """菜单键 / 面包屑那种没指着哪一张的菜单：键盘停着的那张（在选中里）就是「这一单」；
    说不清是哪一张（选了好几张、当前那张不在里面）时这几项灰着并说为什么，不替人挑一张。"""
    page, ids, _ = _page(monkeypatch, tmp_path, show=True)
    try:
        _cards_view(page)
        _ctrl_pick_cards(page, ids["C"], ids["B"])                 # 当前 = B
        menu = page._order_menu.build_menu(QPoint(-10, -10))       # noqa: SLF001
        assert menu.anchor_row["id"] == ids["B"]
        sm = page._order_grid.selectionModel()                     # noqa: SLF001
        page._syncing = True                                       # noqa: SLF001 - 程序改选中，不算人点
        try:
            model = page._folder_model                             # noqa: SLF001
            sm.select(model.index(model.row_of_key(ids["B"]), 0), QItemSelectionModel.SelectionFlag.Deselect)
            sm.select(model.index(model.row_of_key(ids["A"]), 0), QItemSelectionModel.SelectionFlag.Select)
        finally:
            page._syncing = False                                  # noqa: SLF001
        menu = page._order_menu.build_menu(QPoint(-10, -10))       # noqa: SLF001
        assert menu.anchor_row is None
        act = _action(menu, "看这一单的文件")
        assert not act.isEnabled() and "好几单" in act.toolTip()
    finally:
        page.close()


# ---------------------------------------------------------------- 5. Ctrl+点拿掉一张

def test_ctrl_click_takes_a_card_out_of_the_selection(monkeypatch, tmp_path) -> None:
    page, ids, _ = _page(monkeypatch, tmp_path, show=True)
    grid = page._order_grid                                        # noqa: SLF001
    try:
        _cards_view(page)
        QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=grid.card_rect(ids["A"]).center())
        for key in (ids["B"], ids["C"]):
            QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, _CTRL, grid.card_rect(key).center())
            _wait(250)
        assert _card_keys(page) == {ids["A"], ids["B"], ids["C"]}
        assert page.current_order_id() == ids["C"]
        QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, _CTRL, grid.card_rect(ids["B"]).center())
        _wait(300)
        assert _card_keys(page) == {ids["A"], ids["C"]}, "拿掉 B 之后多选被收回成了 B 一张"
        assert page.current_order_id() == ids["C"], "拿掉的那张不该成为当前单"
    finally:
        QTest.keyRelease(grid, Qt.Key.Key_Control, Qt.KeyboardModifier.NoModifier)
        page.close()


def test_ctrl_click_takes_a_row_out_of_the_selection(monkeypatch, tmp_path) -> None:
    page, ids, _ = _page(monkeypatch, tmp_path, show=True)
    t = page._orders_table                                         # noqa: SLF001
    try:
        page.set_view_mode("rows", remember=False)
        _settle()

        def center(r):
            return t.visualRect(t.model().index(r, 1)).center()

        QTest.mouseClick(t.viewport(), Qt.MouseButton.LeftButton, pos=center(0))
        QTest.mouseClick(t.viewport(), Qt.MouseButton.LeftButton, _CTRL, center(1))
        QTest.mouseClick(t.viewport(), Qt.MouseButton.LeftButton, _CTRL, center(2))
        _settle()
        current = page.current_order_id()
        assert sorted(i.row() for i in t.selectionModel().selectedRows()) == [0, 1, 2]
        QTest.mouseClick(t.viewport(), Qt.MouseButton.LeftButton, _CTRL, center(1))
        _settle()
        assert sorted(i.row() for i in t.selectionModel().selectedRows()) == [0, 2]
        assert page.current_order_id() == current
    finally:
        QTest.keyRelease(t, Qt.Key.Key_Control, Qt.KeyboardModifier.NoModifier)
        page.close()


# ---------------------------------------------------------------- 6. 连不上库时换了讲的对象

def test_db_down_does_not_show_the_previous_orders_summary_in_another_folder(monkeypatch, tmp_path) -> None:
    page, ids, _ = _page(monkeypatch, tmp_path)
    page.enter_folder(ids["A"])
    page.leave_folder()
    assert "JX-A" in page._summary_title.text()                    # noqa: SLF001
    _take_db_down(monkeypatch)
    said = page.enter_folder(ids["B"])
    assert page.folder_key() == ids["B"] and "列不出文件" in said
    assert "JX-A" not in page._summary_title.text() and "JX-B" in page._summary_title.text()  # noqa: SLF001
    assert page._summary.text() == f"列不出：打不开数据库——{_REASON}"     # noqa: SLF001
    assert page._log_table.rowCount() == 0                         # noqa: SLF001
    assert page._log_note.text() == f"列不出：打不开数据库——{_REASON}"    # noqa: SLF001

    page.enter_scope_view()
    assert page._summary_title.text() == "当前范围的概况"            # noqa: SLF001
    assert page._summary.text().startswith("列不出")               # noqa: SLF001


def test_db_down_keeps_the_summary_of_the_same_order(monkeypatch, tmp_path) -> None:
    """讲的还是同一单：列不出不等于没有，原样留着。"""
    page, ids, _ = _page(monkeypatch, tmp_path)
    page.enter_folder(ids["A"])
    before = page._summary.text()                                  # noqa: SLF001
    assert "JX-A" in before
    _take_db_down(monkeypatch)
    page.refresh()
    assert page._summary.text() == before                          # noqa: SLF001


def test_picking_another_order_while_the_db_is_down_clears_the_summary(monkeypatch, tmp_path) -> None:
    """列表层单击换当前单（轻刷新 `_refresh_panels`）取不到：别把上一单的概况摆着。"""
    page, ids, _ = _page(monkeypatch, tmp_path)
    page.pick_order(ids["A"])
    assert "JX-A" in page._summary.text()                          # noqa: SLF001
    _take_db_down(monkeypatch)
    page.pick_order(ids["B"])
    assert "JX-A" not in page._summary.text()                      # noqa: SLF001
    assert "JX-B" in page._summary_title.text()                    # noqa: SLF001
    assert _REASON in page._summary.text() and _REASON in page._log_note.text()  # noqa: SLF001


def test_a_read_failing_half_way_on_a_pick_is_said_not_raised(monkeypatch, tmp_path) -> None:
    """连上了、查询时断了：原先 `_refresh_panels` 不接，异常从单击的槽里冒出去（点了没反应）。"""
    page, ids, _ = _page(monkeypatch, tmp_path)
    page.pick_order(ids["A"])

    def boom(self, conn, rows, filters):
        raise RuntimeError("(2013, 'Lost connection to MySQL server during query')")

    monkeypatch.setattr(type(page), "_panel_data", boom)
    page.pick_order(ids["B"])
    assert "Lost connection" not in page._summary.text()           # noqa: SLF001
    assert page._summary.text().startswith("列不出")               # noqa: SLF001


# ---------------------------------------------------------------- 7. Ctrl+K 里没挂单的文件

def test_a_quick_search_hit_on_a_loose_file_shows_that_file(monkeypatch, tmp_path) -> None:
    from bll.search import quick
    from bll.store import db as db_mod

    page, ids, db_path = _page(monkeypatch, tmp_path)
    conn = db_mod.connect(db_path)
    try:
        hits = quick._files(conn, "散着的图", 5)                   # noqa: SLF001
    finally:
        conn.close()
    assert [h.params for h in hits] == [{"focus": "scope"}]
    page.pick_order(ids["A"])                                      # 人上回点中了 A
    page.apply_params(dict(hits[0].params))
    assert page.folder_key() == "scope"
    assert ids["f_loose"] in _file_ids(page)


# ---------------------------------------------------------------- 8. 改单据类型不露英文码

def test_changing_an_unknown_doc_kind_never_shows_the_raw_code(monkeypatch, tmp_path) -> None:
    from bll.store import db as db_mod

    page, ids, db_path = _page(monkeypatch, tmp_path)
    conn = db_mod.connect(db_path)
    conn.execute("UPDATE files SET doc_kind = 'plugin_new_code' WHERE id = ?", (ids["f_own"],))
    conn.commit()
    conn.close()
    page.enter_folder(ids["A"])
    row = next(f for f in page._files if int(f["id"]) == ids["f_own"])   # noqa: SLF001
    said = page._change_doc_kind([row], "contract")                # noqa: SLF001
    assert "plugin_new_code" not in said and "未知类型" in said
    page.show_section("log")
    t = page._log_table                                            # noqa: SLF001
    cells = [t.item(r, c).text() for r in range(t.rowCount()) for c in range(t.columnCount()) if t.item(r, c)]
    assert cells and not any("plugin_new_code" in s for s in cells)
    assert any("未知类型" in s for s in cells)


# ---------------------------------------------------------------- 9. 没列过就不摆数

def test_sorting_before_anything_was_listed_shows_no_count(monkeypatch) -> None:
    _take_db_down(monkeypatch)
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False                                     # noqa: SLF001
    page.refresh()
    assert page._count_badge.isHidden()                            # noqa: SLF001
    assert "已改成" in page.set_sort("contract_no", remember=False)
    assert page.current_sort() == "contract_no"
    assert page._count_badge.isHidden(), "列都没列出来过，摆一个 0 就是在说「没有」"  # noqa: SLF001


def test_sorting_what_was_listed_while_the_db_is_down_keeps_the_count(monkeypatch, tmp_path) -> None:
    page, _ids, _ = _page(monkeypatch, tmp_path)
    _take_db_down(monkeypatch)
    page.refresh()
    page.set_sort("contract_no", remember=False)
    assert _table_nos(page) == ["JX-A", "JX-B", "JX-C"], "列出来过的照样能重排"
    assert not page._count_badge.isHidden() and page._count_badge.text() == "3"  # noqa: SLF001


# ---------------------------------------------------------------- 10. 连不上库时按关键词定位

def test_keyword_locate_with_the_db_down_says_it_could_not_list(monkeypatch) -> None:
    _take_db_down(monkeypatch)
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False                                     # noqa: SLF001
    said = page.on_enter({"focus": "row", "keyword": "JX-A"})
    assert "没找到" not in said
    assert "列不出" in said and _REASON in said


# ---------------------------------------------------------------- 11. 回车

def test_enter_on_the_order_table_opens_that_folder_once(monkeypatch, tmp_path) -> None:
    page, ids, _ = _page(monkeypatch, tmp_path, show=True)
    t = page._orders_table                                         # noqa: SLF001
    try:
        page.set_view_mode("rows", remember=False)
        _settle()
        r = _table_nos(page).index("JX-A")
        t.setCurrentCell(r, 1)
        opened = []
        real = page.enter_folder
        monkeypatch.setattr(page, "enter_folder", lambda oid=None: (opened.append(oid), real(oid))[1])
        QTest.keyClick(t, Qt.Key.Key_Return)
        _settle()
        assert opened == [ids["A"]] and page.folder_key() == ids["A"]
        # 不接 `activated`：它在双击时也会发，接了再加上双击那条就会一次打开两遍
        page.leave_folder()
        opened.clear()
        index = t.model().index(_table_nos(page).index("JX-A"), 1)
        t.activated.emit(index)
        assert opened == []
        t.cellDoubleClicked.emit(index.row(), 1)
        assert opened == [ids["A"]]
    finally:
        page.close()


def test_enter_on_the_file_table_previews_that_file_once(monkeypatch, tmp_path) -> None:
    page, ids, _ = _page(monkeypatch, tmp_path, show=True)
    try:
        page.set_view_mode("rows", remember=False)
        page.enter_folder(ids["A"])
        _settle()
        t = page._files_table                                      # noqa: SLF001
        assert t.rowCount() >= 1
        previewed = []
        monkeypatch.setattr(page, "_preview_file", lambda row: previewed.append(row["id"]) or "")
        t.setCurrentCell(0, 0)
        QTest.keyClick(t, Qt.Key.Key_Enter)
        _settle()
        assert previewed == [page._files[0]["id"]]                 # noqa: SLF001
        t.activated.emit(t.model().index(0, 0))
        assert len(previewed) == 1
    finally:
        page.close()
