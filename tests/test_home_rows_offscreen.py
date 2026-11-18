"""首页的「大图标 / 详细信息」切换与那张「详细信息」表（activity/home_activity.py，2026-09-24 P6）。

计划 P6：「首页和资源页都有『大图标 / 详细信息』切换」。锁这几件事：
1. **首页自己的**切换（2026-09-28 用户「主页的订单文件夹逻辑应该是默认以框的形式排列而非条的形式」）：
   记进 ui.yaml `home.folder_view`，缺省卡片；资源页那边切成什么样都不波及首页（原先两页共用
   `cards.view`，在资源页的文件夹里看一次「详细信息」，首页就成了一行一条）；
2. 首页那张表的内容**就是那份卡片模型逐行摆出来的**：组头跳过，格子 = 卡片复制出来的那八格，
   表头 = 资源页那张订单表的表头；卡片换一批（重列、换排序）表跟着重摆；
3. 点一行 = 只选中它（2026-09-28：不请资源页挑单、不连库、不起计时器）；双击 / 回车 = 去资源页进
   那个文件夹；右键 = 资源页那份订单菜单；卡片换了一批时选中按「哪几单」找回来（多选不丢）；
4. 右键菜单里那几项的结果句说在首页，不是只进资源页自己的提示条；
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
from tests.probes_pages import folder_grid, rows_table  # noqa: E402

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


def test_switching_on_home_switches_only_home_and_remembers_it(home) -> None:
    from bll.config import load_ui_config

    feed = _bound(home)
    _view_btn(home, "rows").click()
    assert home.view_mode() == "rows" and _view_btn(home, "rows").isChecked()
    assert not _view_btn(home, "cards").isChecked()
    assert feed.calls == [], "首页上切不去惊动资源页"
    cfg = load_ui_config()
    assert cfg["home"]["folder_view"] == "rows"
    assert (cfg.get("cards") or {}).get("folder_view", "cards") == "cards", "资源页那一格不动"
    feed.changed.emit()                 # 资源页那边随便变什么，首页的视图照旧
    assert home.view_mode() == "rows"
    # 下次打开还是一行一条（首页自己的一格）
    again = HomeActivity()
    try:
        assert again.view_mode() == "rows" and _view_btn(again, "rows").isChecked()
    finally:
        again.close()


def test_home_defaults_to_cards_even_when_the_old_shared_key_says_rows(home) -> None:
    """升级上来的机器：ui.yaml 里没有 `home.folder_view`，只有老的 `cards.view: rows`（原先在资源页的
    文件夹里看一次「详细信息」就被写进去）——首页照缺省摆卡片（用户「默认以框的形式排列」）。"""
    from activity.home_actions import HOME_DEFAULT, home_choice
    from bll.config import save_ui_config

    save_ui_config({"cards": {"view": "rows"}, "home": {"todos": {"collapsed": False}}})
    assert HOME_DEFAULT["folder_view"] == "cards" and home_choice("folder_view") == "cards"
    page = HomeActivity()
    try:
        assert page.view_mode() == "cards" and _view_btn(page, "cards").isChecked()
    finally:
        page.close()
    save_ui_config({"home": {"folder_view": "乱写"}})
    assert home_choice("folder_view") == "cards", "写坏了按卡片"


def test_the_rows_are_the_cards_laid_out_line_by_line(home) -> None:
    feed = _bound(home, n=3)
    table = rows_table(home)
    cards = [feed.model.item(n) for n in range(feed.model.rowCount())
             if feed.model.item(n).kind == "folder"]
    assert table.rowCount() == len(cards) == 3, "组头不进表"
    headers = [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]
    assert headers == list(feed.row_columns())
    for r, card in enumerate(cards):
        cells = [table.item(r, c).text() for c in range(table.columnCount())]
        assert cells == [str(v) for v in card.copy_values]


def test_the_order_no_column_is_at_least_as_wide_as_its_longest_text(home) -> None:
    """2026-10-12 第 8 条：这张表原先从没量过列宽（`defaultSectionSize=100`），合同号 / 单据号 / 客户名称在 100px 处
    被截。现在是 `DetailsTable`：填完就量，关键列按表头名认、宽 ≥ 最长那一格的字宽 + 内边距。
    （2026-10-23 只用订单号：关键列是订单号 / 客户名称。）"""
    from PySide6.QtGui import QFontMetrics

    from ui.widgets.details_table import DetailsTable, _pad

    _bound(home, n=3)
    table = rows_table(home)
    assert isinstance(table, DetailsTable)
    headers = [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]
    assert table.key_column_indexes() == {headers.index(h) for h in ("订单号", "客户名称")}
    fm = QFontMetrics(table.font())
    for name in ("订单号", "客户名称"):
        c = headers.index(name)
        longest = max(fm.horizontalAdvance(table.item(r, c).text()) for r in range(table.rowCount()))
        assert table.columnWidth(c) >= longest + _pad(), (name, table.columnWidth(c), longest)
        assert table.visualItemRect(table.item(0, c)).width() >= longest + _pad()


def test_a_new_batch_of_cards_refills_the_table(home) -> None:
    feed = _bound(home, n=2)
    from bll.widgets import card_text as ct

    feed.model.set_items(ct.folder_cards(
        [_order(9, "2026-09-01", project_name="新来的一单")]))
    table = rows_table(home)
    assert table.rowCount() == 1 and "新来的一单" in table.item(0, 2).text()


def test_clicking_a_row_only_selects_it(home) -> None:
    """点一行只是选中它：不请资源页做任何事、首页不写一个字（2026-09-28）。"""
    feed = _bound(home, n=3)
    home._on_view_clicked("rows")                                     # noqa: SLF001
    home.show()
    _app.processEvents()
    table = rows_table(home)
    note = home._note.text()                                          # noqa: SLF001
    rect = table.visualItemRect(table.item(1, 0))
    QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    assert feed.calls == []
    assert [i.row() for i in table.selectionModel().selectedRows()] == [1]
    assert home._note.text() == note                                  # noqa: SLF001


def test_double_click_and_enter_open_the_folder_on_the_resources_page(home) -> None:
    _bound(home, n=2)
    jumps = []
    home.navigate_handler = lambda page, params: jumps.append((page, params)) or ""
    key = home._row_items[0].key                                      # noqa: SLF001
    table = rows_table(home)
    table.cellDoubleClicked.emit(0, 0)
    table.setCurrentCell(0, 0)
    QTest.keyClick(table, Qt.Key.Key_Return)
    assert jumps == [("orders", {"order_id": key, "focus": "folder"})] * 2


def test_the_rows_table_has_the_feed_order_menu_and_multi_select(home) -> None:
    feed = _bound(home)
    table = rows_table(home)
    assert any(isinstance(c, RowMenu) for c in table.children())
    assert feed.menus[-1].parent() is table, "右键菜单是资源页交过来的那一份"
    assert table.selectionMode() == QTableWidget.SelectionMode.ExtendedSelection


def test_a_multi_selection_follows_the_orders_when_the_cards_are_relisted(home) -> None:
    """卡片换了一批（资源页重列、换排序）表跟着重摆：人选着的那几单按「哪几单」找回来，
    不按行号留着（行挪了位就落到没点过的单上），也不因为重摆而丢。"""
    from bll.widgets import card_text as ct

    feed = _bound(home, n=3)
    table = rows_table(home)
    k0, k1 = home._row_items[0].key, home._row_items[1].key           # noqa: SLF001
    sm = table.selectionModel()
    for r in (0, 1):
        sm.select(table.model().index(r, 0), QItemSelectionModel.SelectionFlag.Select
                  | QItemSelectionModel.SelectionFlag.Rows)
    # 换一批：原来那两单挪了位，前面多了一单
    feed.model.set_items(ct.folder_cards(
        [_order(9, "2026-09-30", project_name="新来的一单"), _order(k1, "2026-09-19"),
         _order(k0, "2026-09-20")]))
    keys = sorted(home._row_items[i.row()].key for i in sm.selectedRows())   # noqa: SLF001
    assert keys == sorted([k0, k1]), keys


def test_the_grid_keeps_a_strip_but_no_longer_a_whole_row(home) -> None:
    """2026-11-17 起网格只保一截卡片高（`_GRID_MIN_PX`）：原先保整整一排，首页的下限把主窗口顶到 783px，
    1366×768 的屏幕放不下（`tests/test_fold_and_fit_offscreen.py` 钉着主窗口的下限）。两种视图下限一样。"""
    from activity import home_activity
    from bll.widgets.theme import T

    _bound(home)
    grid = folder_grid(home)
    want = T.px(home_activity._GRID_MIN_PX)          # noqa: SLF001
    assert 0 < grid.minimumHeight() == want < grid.card_height()
    assert rows_table(home).minimumHeight() == want


def test_selftest_and_the_win7_sweep_pop_the_home_sort_menu() -> None:
    import main

    src = Path(main.__file__).read_text(encoding="utf-8")
    assert "首页『排序』" in src and '"_show_sort_menu"' in src


# ---------------------------------------------------------------- 接真的资源页

def test_with_the_real_resources_page_each_page_keeps_its_own_view(monkeypatch, tmp_path) -> None:
    """首页上切成「详细信息」：只切首页、只记 `home.folder_view`，资源页照旧是卡片；
    首页那张表与资源页那张表同样几行同样顺序（内容是同一份模型）。"""
    from bll.config import load_ui_config
    from tests.test_resources_page_offscreen import _page, _table_nos

    orders, _ids, _db = _page(monkeypatch, tmp_path)
    home = HomeActivity()
    try:
        home.bind_folder_feed(orders.folder_feed())
        orders.set_view_mode("cards", remember=False)
        home.refresh()
        home._on_view_clicked("rows")                                 # noqa: SLF001
        assert home.view_mode() == "rows" and orders.view_mode() == "cards"
        cfg = load_ui_config()
        assert cfg["home"]["folder_view"] == "rows", "要记进 ui.yaml 的 home 段"
        assert (cfg.get("cards") or {}).get("folder_view", "cards") == "cards"
        mine = [rows_table(home).item(r, 0).text() for r in range(rows_table(home).rowCount())]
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
    home.bind_folder_feed(feed)
    home._on_view_clicked("rows")                                     # noqa: SLF001 - 首页自己切的
    home.refresh()
    assert home.view_mode() == "rows" and rows_table(home).rowCount() == 0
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
    table = rows_table(home)
    before = list(feed.calls)
    try:
        rect = table.visualItemRect(table.item(2, 0))
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.ControlModifier, rect.center())
        assert [c for c in feed.calls[len(before):] if isinstance(c, tuple) and c[0] == "pick"] \
            == [], "按着 Ctrl 点是在增减多选，不是换当前单"
    finally:
        QTest.keyRelease(table, Qt.Key.Key_Control, Qt.KeyboardModifier.NoModifier)


def test_arrow_keys_in_the_table_only_move_the_highlight(home) -> None:
    """方向键在表里走：只挪高亮，停多久都不挑单（原先停下 120ms 就请资源页换当前单、连一次库）。"""
    from PySide6.QtCore import QTimer

    feed = _bound(home, n=3)
    home._on_view_clicked("rows")                                     # noqa: SLF001
    table = rows_table(home)
    table.setCurrentCell(1, 0)          # 方向键走到第 1 行（SelectRows：那一行随之选中）
    _wait(250)
    assert feed.calls == []
    assert not [t for t in home.findChildren(QTimer) if t.isActive()], "首页不许为方向键起计时器"


def test_clearing_filters_on_home_says_what_the_relist_did(home) -> None:
    feed = _bound(home)
    # 2026-10-23 起重列不再补临时号，攒着的是别的结果（开着的文件夹被筛掉了……）
    feed.notice = "这一单已不在当前范围里（被筛掉或删了），回到了资源列表"
    home._on_clear_filters()                                          # noqa: SLF001
    assert "回到了资源列表" in home._note.text() and not home._note.isHidden()  # noqa: SLF001


def test_a_view_switch_on_the_resources_page_does_not_reach_home(monkeypatch, tmp_path) -> None:
    """资源页那边切成「详细信息」（列表那一对、文件夹里那一对都算）：首页照旧是卡片，
    也不为此收到一声 changed（2026-09-28：原先两页同一个开关，首页被带成一行一条）。"""
    from tests.test_resources_page_offscreen import _page

    orders, _ids, _db = _page(monkeypatch, tmp_path)
    page = HomeActivity()
    try:
        page.bind_folder_feed(orders.folder_feed())
        orders.set_view_mode("cards", remember=False)
        page.refresh()
        assert page.view_mode() == "cards"
        fired: list = []
        orders.folder_feed().changed.connect(lambda: fired.append(1))
        orders.set_view_mode("rows")
        assert page.view_mode() == "cards" and fired == []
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
        table = rows_table(page)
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

        def boom(self, conn, src, folder_key):
            raise RuntimeError("(2013, 'Lost connection to MySQL server during query')")

        # 2026-10-04 W13：首页那一趟在后台读，读的是 `_folder_layer_data`（整页刷新的 `_load_folder_layer` 也走它）
        monkeypatch.setattr(OrdersActivity, "_folder_layer_data", boom)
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


def test_the_cad_fallback_says_why_and_points_nowhere(monkeypatch, tmp_path) -> None:
    """CAD 打不开时只说原因（2026-09-28 铁律 12）：原先接的「到整理页转 PDF / 转图片」是下一步，删；
    更早那句「转 DXF」指的是一条对图纸走不通的路，也不许回来。"""
    from bll import files_open

    dwg = tmp_path / "图.dwg"
    dwg.write_bytes(b"AC1032" + b"\0" * 64)
    monkeypatch.setattr(files_open, "open_file", lambda p: (False, "没有关联的程序"))
    ok, said = files_open.open_in_cad(str(dwg), mode="shell")
    assert not ok and "没找到能打开" in said, said
    assert "转 DXF" not in said and "转 PDF" not in said and "整理页" not in said, said
