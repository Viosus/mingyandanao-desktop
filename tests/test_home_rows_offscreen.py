"""首页的「大图标 / 详细信息」切换与那张「详细信息」表（activity/home_activity.py，2026-09-24 P6）。

计划 P6：「首页和资源页都有『大图标 / 详细信息』切换」。锁这几件事：
1. 两页**同一个**切换：首页上切 = 请资源页切（`FolderFeed.set_view`，记进 ui.yaml `cards.view`）；
   资源页那边切过的，首页一列就照着摆；
2. 首页那张表的内容**就是那份卡片模型逐行摆出来的**：组头跳过，格子 = 卡片复制出来的那八格，
   表头 = 资源页那张订单表的表头；卡片换一批（重列、换排序）表跟着重摆；
3. 点一行 = 请资源页 `pick_now`（当前单只有一个主人）；双击 / 回车 = 去资源页进那个文件夹；
   右键 = 资源页那份订单菜单；当前单那一行选中，**多选时不收回**（同资源页 P6 那条）；
4. 选不成的原因（「这一单不在现在列出来的订单里」）说在首页，不是只进资源页自己的提示条；
5. 自检与 Win7 点击关真的弹一次首页的「排序」菜单。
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

from PySide6.QtCore import QItemSelectionModel, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QTableWidget  # noqa: E402

from activity.home_activity import HomeActivity  # noqa: E402
from tests.test_home_grid_offscreen import FakeFeed, _items, _order  # noqa: E402
from ui.widgets.table_menu import RowMenu  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def home():
    page = HomeActivity()
    page._exec_dialogs = False                                        # noqa: SLF001
    yield page
    page.close()
    page.deleteLater()
    _app.processEvents()


def _bound(home, n: int = 3) -> FakeFeed:
    feed = FakeFeed(_items(n))
    home.bind_folder_feed(feed)
    return feed


def _view_btn(home, mode: str):
    return next(b for m, b in home._view_btn_pairs if m == mode)     # noqa: SLF001


def test_the_toggle_pair_is_the_one_the_resources_page_has(home) -> None:
    tips = [b.toolTip() for _m, b in home._view_btn_pairs]            # noqa: SLF001
    assert tips == ["大图标", "详细信息"]
    assert all(b.isCheckable() for _m, b in home._view_btn_pairs)     # noqa: SLF001
    assert home.view_mode() == "cards" and _view_btn(home, "cards").isChecked()


def test_switching_on_home_switches_the_shared_setting(home) -> None:
    feed = _bound(home)
    _view_btn(home, "rows").click()
    assert ("view", "rows") in feed.calls, "首页上切要请资源页切（两页同一个设定）"
    assert home.view_mode() == "rows" and _view_btn(home, "rows").isChecked()
    assert not _view_btn(home, "cards").isChecked()


def test_what_the_resources_page_chose_is_what_home_shows(home) -> None:
    feed = _bound(home)
    feed.view = "rows"                  # 资源页那边切成了详细信息
    feed.changed.emit()                 # 首页下一次照 feed 摆（进首页时 refresh 也会发这一声）
    assert home.view_mode() == "rows"


def test_the_rows_are_the_cards_laid_out_line_by_line(home) -> None:
    feed = _bound(home, n=3)
    table = home.rows_table()
    cards = [feed.model.item(n) for n in range(feed.model.rowCount())
             if feed.model.item(n).kind == "folder"]
    assert table.rowCount() == len(cards) == 3, "组头不进表"
    headers = [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]
    assert headers == list(feed.row_columns())
    for r, card in enumerate(cards):
        cells = [table.item(r, c).text() for c in range(table.columnCount())]
        assert cells == [str(v) for v in card.copy_values]


def test_a_new_batch_of_cards_refills_the_table(home) -> None:
    feed = _bound(home, n=2)
    from bll.widgets import card_text as ct

    feed.model.set_items(ct.folder_cards(
        [_order(9, "2026-09-01", project_name="新来的一单")]))
    table = home.rows_table()
    assert table.rowCount() == 1 and "新来的一单" in table.item(0, 3).text()


def test_clicking_a_row_asks_the_resources_page_to_pick(home) -> None:
    feed = _bound(home, n=3)
    home._on_view_clicked("rows")                                     # noqa: SLF001
    home.show()
    _app.processEvents()
    table = home.rows_table()
    rect = table.visualItemRect(table.item(1, 0))
    QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    picked = [c for c in feed.calls if isinstance(c, tuple) and c[0] == "pick"]
    assert picked and picked[-1][1] == home._row_items[1].key         # noqa: SLF001


def test_double_click_and_enter_open_the_folder_on_the_resources_page(home) -> None:
    _bound(home, n=2)
    jumps = []
    home.navigate_handler = lambda page, params: jumps.append((page, params)) or ""
    key = home._row_items[0].key                                      # noqa: SLF001
    table = home.rows_table()
    table.cellDoubleClicked.emit(0, 0)
    table.setCurrentCell(0, 0)
    QTest.keyClick(table, Qt.Key.Key_Return)
    assert jumps == [("orders", {"order_id": key, "focus": "folder"})] * 2


def test_the_rows_table_has_the_feed_order_menu_and_multi_select(home) -> None:
    feed = _bound(home)
    table = home.rows_table()
    assert any(isinstance(c, RowMenu) for c in table.children())
    assert feed.menus[-1].parent() is table, "右键菜单是资源页交过来的那一份"
    assert table.selectionMode() == QTableWidget.SelectionMode.ExtendedSelection


def test_the_current_order_row_is_selected_and_a_multi_selection_survives(home) -> None:
    feed = _bound(home, n=3)
    table = home.rows_table()
    k0, k1 = home._row_items[0].key, home._row_items[1].key           # noqa: SLF001
    feed.pick_now(k1)
    assert [i.row() for i in table.selectionModel().selectedRows()] == [1]
    # 人按着 Ctrl 又选了第 0 行，当前单挪到第 0 行：两行都要还在
    sm = table.selectionModel()
    sm.select(table.model().index(0, 0), QItemSelectionModel.SelectionFlag.Select
              | QItemSelectionModel.SelectionFlag.Rows)
    feed.pick_now(k0)
    assert sorted(i.row() for i in sm.selectedRows()) == [0, 1], "挑单一同步就把多选收回成一行"


def test_a_pick_that_did_not_happen_is_said_on_home(home) -> None:
    feed = _bound(home)
    feed.pick_now = lambda key: "这一单不在现在列出来的订单里（可能刚被筛掉或删了），没有选中它。"
    home._pick(12345)                                                 # noqa: SLF001
    assert "没有选中它" in home._note.text() and not home._note.isHidden()  # noqa: SLF001
    feed.pick_now = lambda key: "已选中合同号「JX-001」"
    home._say("")                                                     # noqa: SLF001
    home._pick(1)                                                     # noqa: SLF001
    assert home._note.isHidden(), "平常那句「已选中」不必说（卡片 / 那一行已经亮了）"  # noqa: SLF001


def test_the_grid_keeps_room_for_one_row_of_cards(home) -> None:
    _bound(home)
    grid = home.folder_grid()
    assert grid.minimumHeight() >= grid.card_height()
    assert home.rows_table().minimumHeight() >= grid.card_height()


def test_selftest_and_the_win7_sweep_pop_the_home_sort_menu() -> None:
    import main

    src = Path(main.__file__).read_text(encoding="utf-8")
    assert "首页『排序』" in src and '"_show_sort_menu"' in src


# ---------------------------------------------------------------- 接真的资源页

def test_with_the_real_resources_page_both_pages_share_one_view(monkeypatch, tmp_path) -> None:
    """首页上切成「详细信息」：资源页也切过去、记进 ui.yaml；首页那张表与资源页那张表同样几行同样顺序。"""
    from bll.config import load_ui_config
    from tests.test_resources_page_offscreen import _page, _table_nos

    orders, _ids, _db = _page(monkeypatch, tmp_path)
    home = HomeActivity()
    try:
        home.bind_folder_feed(orders.folder_feed())
        orders.set_view_mode("cards", remember=False)
        home.refresh()
        home._on_view_clicked("rows")                                 # noqa: SLF001
        assert orders.view_mode() == "rows" and home.view_mode() == "rows"
        assert (load_ui_config().get("cards") or {}).get("view") == "rows", "要记进 ui.yaml"
        mine = [home.rows_table().item(r, 0).text() for r in range(home.rows_table().rowCount())]
        assert mine == _table_nos(orders), "首页那张表与资源页那张表同样几行、同样顺序"
    finally:
        home.close()
        home.deleteLater()
        orders.close()
        _app.processEvents()


# ---------------------------------------------------------------- P6 复核补的几条

def _wait(ms: int) -> None:
    import time

    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        _app.processEvents()
        time.sleep(0.01)


def test_in_rows_view_an_empty_table_still_says_it_could_not_list(home) -> None:
    """详细信息开着、库打不开、一张卡片都没列过：表是空的，同一句「列不出」要写在下面。"""
    feed = FakeFeed([], db_why="公司数据库要登录之后才能连")
    feed.view = "rows"
    home.bind_folder_feed(feed)
    home.refresh()
    assert home.view_mode() == "rows" and home.rows_table().rowCount() == 0
    assert "列不出订单" in home._note.text() and not home._note.isHidden()  # noqa: SLF001


def test_the_stale_list_sentence_has_one_full_stop(home) -> None:
    feed = _bound(home, n=2)
    home.refresh()
    feed.set_state(db_why="打不开：请到设置页登录。")
    assert "。。" not in home._note.text() and "上一回列出来的" in home._note.text()  # noqa: SLF001


def test_ctrl_click_on_a_row_changes_the_selection_not_the_current_order(home) -> None:
    feed = _bound(home, n=3)
    home._on_view_clicked("rows")                                     # noqa: SLF001
    home.show()
    _app.processEvents()
    table = home.rows_table()
    before = list(feed.calls)
    try:
        rect = table.visualItemRect(table.item(2, 0))
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.ControlModifier, rect.center())
        assert [c for c in feed.calls[len(before):] if isinstance(c, tuple) and c[0] == "pick"] \
            == [], "按着 Ctrl 点是在增减多选，不是换当前单"
    finally:
        QTest.keyRelease(table, Qt.Key.Key_Control, Qt.KeyboardModifier.NoModifier)


def test_arrow_keys_in_the_table_change_the_current_order_after_a_pause(home) -> None:
    feed = _bound(home, n=3)
    home._on_view_clicked("rows")                                     # noqa: SLF001
    table = home.rows_table()
    table.setCurrentCell(1, 0)          # 方向键走到第 1 行（SelectRows：那一行随之选中）
    assert not [c for c in feed.calls if isinstance(c, tuple) and c[0] == "pick"], "不许每走一格就挑"
    _wait(250)
    picked = [c for c in feed.calls if isinstance(c, tuple) and c[0] == "pick"]
    assert picked and picked[-1][1] == home._row_items[1].key         # noqa: SLF001


def test_clearing_filters_on_home_says_what_the_relist_did(home) -> None:
    feed = _bound(home)
    feed.notice = "有 1 单原先没有合同号，已自动补上临时号（LS260925001）"
    home._on_clear_filters()                                          # noqa: SLF001
    assert "LS260925001" in home._note.text() and not home._note.isHidden()  # noqa: SLF001


def test_a_view_switch_on_the_resources_page_reaches_home(monkeypatch, tmp_path) -> None:
    """资源页开在单独的窗口里时在那边切：首页也要跟着换（资源页自己发 changed）。"""
    from tests.test_resources_page_offscreen import _page

    orders, _ids, _db = _page(monkeypatch, tmp_path)
    page = HomeActivity()
    try:
        page.bind_folder_feed(orders.folder_feed())
        orders.set_view_mode("cards", remember=False)
        page.refresh()
        assert page.view_mode() == "cards"
        orders.set_view_mode("rows", remember=False)
        assert page.view_mode() == "rows"
    finally:
        page.close()
        page.deleteLater()
        orders.close()
        _app.processEvents()


def test_a_menu_result_on_home_is_said_on_home(monkeypatch, tmp_path) -> None:
    """首页表格 / 卡片右键里「按库里这一单出合同…」这类项：结果句要在首页说，不只进资源页的提示条。"""
    from PySide6.QtCore import QPoint

    from tests.test_resources_page_offscreen import _page

    orders, ids, _db = _page(monkeypatch, tmp_path)
    page = HomeActivity()
    try:
        page.bind_folder_feed(orders.folder_feed())
        page.refresh()
        table = page.rows_table()
        r = next(i for i, it in enumerate(page._row_items) if it.key == ids["A"])  # noqa: SLF001
        table.selectRow(r)
        menu = page._rows_menu.build_menu(QPoint(2, 2))                # noqa: SLF001
        act = next(a for a in menu.actions() if a.text() == "按库里这一单出合同…")
        act.trigger()
        assert page._note.text() and not page._note.isHidden(), "点了之后首页上一个字都没有"  # noqa: SLF001
    finally:
        page.close()
        page.deleteLater()
        orders.close()
        _app.processEvents()


def test_a_read_that_fails_half_way_is_reported_as_could_not_list(monkeypatch, tmp_path) -> None:
    """连上了、查询时断了（驱动的英文报错）：首页不写数、说列不出，原文只进日志。"""
    from activity.orders_activity import OrdersActivity
    from tests.test_resources_page_offscreen import _page

    orders, _ids, _db = _page(monkeypatch, tmp_path)
    page = HomeActivity()
    try:
        page.bind_folder_feed(orders.folder_feed())

        def boom(self, conn):
            raise RuntimeError("(2013, 'Lost connection to MySQL server during query')")

        monkeypatch.setattr(OrdersActivity, "_load_folder_layer", boom)
        # 2026-09-25 起进首页「该重列才重列」（switch-lag #13a）：_page() 已经列过一次，得先标「变了」，
        # 这一次进门才会真的去列、才撞得上那个查询时断掉的错
        orders.mark_folders_dirty()
        page.refresh()
        assert page._count_badge.isHidden(), "列不出时写个数就是在说「就这么多」"  # noqa: SLF001
        st = orders.folder_feed().state()
        assert st["db_why"] and "Lost connection" not in st["db_why"]
    finally:
        page.close()
        page.deleteLater()
        orders.close()
        _app.processEvents()


def test_the_cad_fallback_points_to_a_route_that_works_for_drawings(monkeypatch, tmp_path) -> None:
    from bll import files_open

    dwg = tmp_path / "图.dwg"
    dwg.write_bytes(b"AC1032" + b"\0" * 64)
    monkeypatch.setattr(files_open, "open_file", lambda p: (False, "没有关联的程序"))
    ok, said = files_open.open_in_cad(str(dwg), mode="shell")
    assert not ok and "转 DXF" not in said and "转 PDF" in said
