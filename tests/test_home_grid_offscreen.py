"""首页的「订单文件夹」那一块（activity/home_activity.py，2026-09-24 改版第六步，离屏）。

用户原话：文件夹要摆成「大的圆角卡片，一行最多五六个（右半边开着明言AI 时两三个）」，
首页在「你还可以」下面摆的就是资源页那个数据库。锁这几件事：
1. 首页的网格**用资源页那一份的模型**（`FolderFeed`），选中是首页自己的；单击一张卡片只改选中的
   样子（2026-09-28 用户「单击一个文件夹后台不应该有任何的计算和操作」：不请资源页挑单、不连库）；
   双击 / 回车去资源页进文件夹；
2. **建起来、绑上都不列**（建窗口不碰库），列是进首页那一刻；
3. 表头：角标只在真数过时写数；「当前单：X」；筛选那一句加「清除」（调 `clear_filters`）；
   筛选键去资源页的筛选栏；排序菜单是可勾选的几项（不用 QActionGroup，Win7 版没有）；
4. **列不出不等于没有**：打不开库时写「列不出订单：打不开数据库——原因」、角标不写数；
   还没列过什么都不说；真列出来是空的写中性的指路；
5. 上面那截不动、只有网格滚：网格外面没有滚动区（不然「只画看得见的那几张」失效）；
6. 首页最宽 1120 时一行四张（`home.folder_max_columns`，比资源页的六张大一号，2026-09-25），
   AI 栏半屏打开时两三张；
7. 单独建（没有资源页那份）也建得起来，网格正中指去资源页。

资源页那份 `FolderFeed` 这里用一个同接口的小替身（真 `CardListModel`）；末尾两条接真的
`OrdersActivity().folder_feed()`，那边还没落地时跳过。
"""

from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Qt, Signal  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QAbstractScrollArea, QApplication, QScrollArea  # noqa: E402

from activity import home_activity as ha  # noqa: E402
from activity.home_activity import HomeActivity  # noqa: E402
from bll.widgets import card_text as ct  # noqa: E402
from ui.widgets.card_grid import CardGridView, CardListModel  # noqa: E402
from ui.widgets.table_menu import RowMenu, install_card_menu  # noqa: E402
from tests import probes_shell as ps  # noqa: E402
from tests.probes_pages import folder_grid  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])

TODAY = datetime(2026, 9, 24)
_PAGES = ("chat", "home", "orders", "format", "check", "kb", "settings")


def _order(i: int, date: str, **kw) -> dict:
    row = {"id": i, "order_no": f"JX-{i:03d}", "customer": "米兰之窗",
           "project_name": f"甲项目{i}号楼", "status": "draft", "source": "erpf",
           "order_date": date, "created_at": "2026-09-01 08:00:00"}
    row.update(kw)
    return row


def _items(n: int = 3) -> list:
    return ct.folder_cards([_order(i + 1, f"2026-09-{20 - i:02d}") for i in range(n)], today=TODAY)


class FakeFeed(QObject):
    """资源页 `FolderFeed` 的替身：接口照 spec 5.9，模型是真的。2026-09-28 起没有 `selection` /
    `pick_now` / `current_view` / `set_view` / `current_key`（单击不挑单、首页的视图是它自己的一格）。"""

    changed = Signal()

    def __init__(self, items=(), **state) -> None:
        super().__init__()
        self.model = CardListModel(self, items)
        self._state = {"count": len([i for i in items if i.is_card]), "filter_note": "",
                       "db_why": "", "current_label": ""}
        self._state.update(state)
        self.calls: list = []
        self.menus: list = []
        self.notice = ""
        self._sort = "order_date"
        self.refresh_error = None

    def set_state(self, **kw) -> None:
        self._state.update(kw)
        self.changed.emit()

    # ---- spec 5.9 ----
    def refresh(self, force: bool = False) -> bool:
        # 2026-09-25 起真的 FolderFeed.refresh 带 force（进门不带 = 该重列才重列；「刷新」键带 True）
        self.calls.append("refresh")
        if self.refresh_error is not None:
            raise self.refresh_error
        self.changed.emit()
        return True

    def state(self) -> dict:
        return dict(self._state)

    def take_notice(self) -> str:
        said, self.notice = self.notice, ""
        return said

    def sort_choices(self) -> list:
        return [("order_date", "下单日期"), ("updated", "最近改动"), ("order_no", "订单号")]

    def current_sort(self) -> str:
        return self._sort

    def set_sort(self, key: str) -> None:
        self.calls.append(("sort", key))
        self._sort = key
        self.changed.emit()

    def clear_filters(self) -> None:
        self.calls.append("clear")
        self._state["filter_note"] = ""
        self.changed.emit()

    def install_menu(self, view, *, on_result):
        menu = install_card_menu(view, kind="order", on_result=on_result)
        self.menus.append(menu)
        return menu

    # ---- 首页那张「详细信息」表（2026-09-24 P6 补的几样） ----

    def row_columns(self) -> tuple:
        return ("订单号", "客户名称", "项目名称", "状态", "来源", "下单日期", "交货日期")

    def install_table_menu(self, table, *, row_getter, on_result=None):
        from ui.widgets.table_menu import install_row_menu

        menu = install_row_menu(table, kind="order", row_getter=row_getter, on_result=on_result)
        self.menus.append(menu)
        return menu


def _settle(grid=None) -> None:
    for _ in range(6):
        _app.processEvents()
    if grid is not None:
        ps.relayout(grid)
        for _ in range(6):
            _app.processEvents()


@pytest.fixture
def home():
    page = HomeActivity()
    page._exec_dialogs = False                                        # noqa: SLF001
    page._prompt._exec_dialogs = False                                # noqa: SLF001
    page.available_pages = _PAGES
    page.rebuild_actions()
    yield page
    page.close()
    page.deleteLater()
    _app.processEvents()


def _bound(home, n: int = 3, **state) -> FakeFeed:
    feed = FakeFeed(_items(n), **state)
    home.bind_folder_feed(feed)
    return feed


def _shown(home, width: int = 1200, height: int = 900):
    home.resize(width, height)
    home.show()
    _settle(folder_grid(home))
    return folder_grid(home)


# ---------------------------------------------------------------- 单独建

def test_built_alone_says_it_is_not_bound(home) -> None:
    """单独建（没接上资源页那一份）：网格正中只说事实，不指路（2026-09-28 铁律 12）。"""
    grid = folder_grid(home)
    assert isinstance(grid, CardGridView)
    assert ps.empty_text(grid) == ha.UNBOUND_TEXT and "资源页" not in ha.UNBOUND_TEXT
    assert grid.showing_empty_text()
    home.refresh()                                                    # 没接上：什么都不做、不抛
    home._refresh_btn.click()                                         # noqa: SLF001
    assert home._note.text() == ha.UNBOUND_TEXT                       # noqa: SLF001
    # 页面上每一张网格都有菜单（没接上时是一份空菜单，「···」按下去不会什么都不出）
    assert sum(isinstance(c, RowMenu) for c in grid.children()) == 1
    acts = home.build_sort_menu().actions()
    assert len(acts) == 1 and not acts[0].isEnabled() and "资源页" not in acts[0].text()


def test_only_the_grid_scrolls(home) -> None:
    """网格外面不套滚动区：套了网格就被撑成全部卡片那么高，「只画看得见的那几张」就没了。

    2026-12-12（用户第 7 条「待办显示的地方太小，有时滚不动」）起首页多一个滚动区：待办清单自己那一块
    （`homeTodoScroll`），它不包着网格，高度只有一屏 `visible_rows` 条那么高。别的滚动区一个都不许有。"""
    from activity.home_actions import home_todos_int

    scrolls = home.findChildren(QScrollArea)
    assert [w.objectName() for w in scrolls] == ["homeTodoScroll"], "首页只多待办清单那一个滚动区"
    todo_scroll = scrolls[0]
    grid = folder_grid(home)
    assert not todo_scroll.isAncestorOf(grid), "待办清单那一块不包着网格"
    w = grid.parentWidget()
    while w is not None and w is not home:
        assert not isinstance(w, QAbstractScrollArea), f"网格外面套着 {type(w).__name__}"
        w = w.parentWidget()
    assert w is home
    from bll.todos.model import TodoItem

    bar = home.todo_bar()
    bar.set_items([TodoItem("manual", f"manual:{i}", f"待办 {i}") for i in range(1, 31)], "")
    rows = bar.rows()
    row_h = max(r.sizeHint().height() for r in rows)
    assert todo_scroll.maximumHeight() <= row_h * (home_todos_int("visible_rows") + 1), "清单只一屏那么高"


def test_files_dragged_over_the_grid_are_the_page_s_to_take(home) -> None:
    """拖到网格上的文件挂进会话框（首页的规矩，不导入）：网格自己不收，交给页面。"""
    for grid in (folder_grid(home), (_bound(home), folder_grid(home))[1]):
        assert home.acceptDrops()
        assert not grid.acceptDrops() and not grid.viewport().acceptDrops()


def test_the_header_row_is_the_one_the_spec_named(home) -> None:
    from PySide6.QtWidgets import QLabel

    assert "订单文件夹" in [lb.text() for lb in home.findChildren(QLabel)]
    assert home._refresh_btn.toolTip() and home._sort_btn.toolTip()   # noqa: SLF001
    # 图标键的悬停与读屏名就是名字本身（2026-09-28 铁律 12：不接「：一句说明」）
    assert home._filter_btn.toolTip() == home._filter_btn.accessibleName() == "筛选"  # noqa: SLF001
    assert home._clear_btn.toolTip() == home._clear_btn.accessibleName() == "清除"    # noqa: SLF001
    assert home._count_badge.isHidden(), "没列过就不写数"                  # noqa: SLF001
    assert home._current_note.isHidden() and home._filter_note.isHidden()  # noqa: SLF001
    assert home._clear_btn.isHidden()                                  # noqa: SLF001


# ---------------------------------------------------------------- 绑上：同一个模型、同一个选中、不列

def test_binding_shares_the_model_not_the_selection_and_lists_nothing(home, monkeypatch) -> None:
    from bll.store import db

    def boom(*a, **k):
        raise AssertionError("绑上资源页那一份时连库了")

    monkeypatch.setattr(db, "connect", boom)
    feed = _bound(home)
    grid = folder_grid(home)
    assert grid.model() is feed.model
    assert grid.selectionModel() is not None and grid.selectionModel().model() is feed.model
    assert not hasattr(feed, "selection"), "选中是首页自己的（2026-09-28 起选中只是样子）"
    assert home.folder_feed() is feed
    assert feed.calls == [], "绑上就列了——建窗口不许碰库"
    assert ps.empty_text(grid) == "", "还没列过：什么都不说"
    assert home._count_badge.isHidden()                               # noqa: SLF001
    assert feed.menus and feed.menus[0].parent() is grid
    assert sum(isinstance(c, RowMenu) for c in grid.children()) == 1, "只一份菜单（不然右键弹两个）"


def test_entering_home_lists_the_folders_through_the_feed(home) -> None:
    feed = _bound(home)
    said = home.on_enter({"prefill": "看一下"})
    assert feed.calls == ["refresh"], "进首页列一次，只一次"
    assert home._count_badge.text() == "3" and not home._count_badge.isHidden()  # noqa: SLF001
    assert "订单文件夹 3 个" in said and "话已经填在输入框里" in said
    assert ps.card_keys(folder_grid(home)) == [1, 2, 3]


def test_state_drives_the_badge_the_current_note_and_the_filter_note(home) -> None:
    feed = _bound(home)
    home.refresh()
    feed.set_state(count=5, current_label="JX-001 · 甲项目1号楼",
                   filter_note="按 客户「米兰之窗」筛选")
    assert home._count_badge.text() == "5"                            # noqa: SLF001
    assert home._current_note.full_text() == "当前单：JX-001 · 甲项目1号楼"  # noqa: SLF001
    assert not home._current_note.isHidden()                          # noqa: SLF001
    assert home._filter_note.full_text() == "按 客户「米兰之窗」筛选"        # noqa: SLF001
    assert not home._filter_note.isHidden() and not home._clear_btn.isHidden()  # noqa: SLF001
    assert home._filter_note.toolTip() == "按 客户「米兰之窗」筛选", "收成省略号时全文在悬停里"  # noqa: SLF001

    home._clear_btn.click()                                           # noqa: SLF001
    assert "clear" in feed.calls, "「清除」清的是资源页那份筛选"
    assert home._filter_note.isHidden() and home._clear_btn.isHidden()  # noqa: SLF001


def test_a_long_note_never_widens_the_page(home) -> None:
    """AI 栏半屏时工作区只有 600：客户名再长，表头也不能把首页撑宽。"""
    feed = _bound(home)
    home.refresh()
    before = home.minimumSizeHint().width()
    feed.set_state(current_label="很长的客户名" * 40, filter_note="按 项目「" + "很长" * 60 + "」筛选")
    assert home.minimumSizeHint().width() <= max(before, 600)
    grid = _shown(home, 600, 800)
    assert home._sort_btn.geometry().right() <= home._column.width()   # noqa: SLF001
    assert home._current_note.text().endswith("…")                     # noqa: SLF001
    assert grid.width() <= 600


# ---------------------------------------------------------------- 列不出不等于没有

def test_under_the_db_gate_the_grid_says_it_could_not_list(home) -> None:
    feed = FakeFeed([], count=0, db_why="还没登录公司账号")
    home.bind_folder_feed(feed)
    home.refresh()
    grid = folder_grid(home)
    assert ps.empty_text(grid) == "列不出订单：打不开数据库——还没登录公司账号"
    assert grid.showing_empty_text()
    assert "没有" not in ps.empty_text(grid)
    assert home._count_badge.isHidden(), "列不出时写个 0 就是在说「没有」"   # noqa: SLF001
    assert "列不出订单" in home.apply_params({})


def test_the_gate_with_stale_cards_says_so_and_takes_it_back(home) -> None:
    feed = _bound(home)
    home.refresh()
    feed.set_state(db_why="连不上公司云库")
    assert "这一次列不出订单" in home._note.text()                       # noqa: SLF001
    assert "上一回" in home._note.text() and not home._note.isHidden()  # noqa: SLF001
    feed.set_state(db_why="")
    assert home._note.isHidden(), "库好了要把那句收回"                     # noqa: SLF001

    home._say("导出合同那张卡片说的话")                                   # noqa: SLF001
    feed.set_state(db_why="")
    assert home._note.text() == "导出合同那张卡片说的话", "只收回自己说的那句"  # noqa: SLF001


def test_a_genuinely_empty_library_shows_the_neutral_text(home) -> None:
    feed = FakeFeed([], count=0)
    home.bind_folder_feed(feed)
    home.refresh()
    grid = folder_grid(home)
    assert ps.empty_text(grid) == ha.NONE_TEXT
    assert not ps.empty_text(grid).startswith("列不出")
    assert home._count_badge.text() == "0"                            # noqa: SLF001
    feed.set_state(filter_note="按 客户「甲」筛选")
    # 筛空了说是筛的（事实），不接「点上面的「清除」」（铁律 12）
    assert "按 客户「甲」筛选" in ps.empty_text(grid) and "清除" not in ps.empty_text(grid)


def test_a_feed_that_raises_is_told_in_words(home) -> None:
    feed = _bound(home)
    feed.refresh_error = RuntimeError("OperationalError: boom")
    home.refresh()
    said = home._note.text()                                          # noqa: SLF001
    assert said.startswith("列不出订单") and "再试" not in said      # 只说原因，不接下一步（铁律 12）
    assert "日志" not in said          # 装出来的程序没有日志文件（0.9.0 放行审）
    assert "boom" not in said and "Error" not in said, "异常原文只进日志（铁律 6）"
    assert ps.empty_text(folder_grid(home)) == said


def test_the_refresh_notice_is_said_only_after_home_listed(home) -> None:
    feed = _bound(home)
    feed.notice = "检索栏里起始日期不是 YYYY-MM-DD 格式。"
    feed.changed.emit()                                               # 资源页自己列的：那句归资源页
    assert feed.notice and home._note.isHidden()                       # noqa: SLF001
    home._refresh_btn.click()                                         # noqa: SLF001
    assert home._note.text() == "检索栏里起始日期不是 YYYY-MM-DD 格式。"   # noqa: SLF001
    assert feed.notice == ""


# ---------------------------------------------------------------- 点、双击、回车

def test_clicking_a_card_only_selects_it(home) -> None:
    """单击 = 只把那张卡片画成选中：不请资源页挑单（feed 上一个调用都不多）、首页那句「当前单」不变
    （2026-09-28 用户：单击一个文件夹后台不应该有任何的计算和操作，同资源管理器）。"""
    feed = _bound(home)
    home.refresh()
    grid = _shown(home)
    rect = grid.card_rect(2)
    assert rect.isValid()
    calls, note = list(feed.calls), home._current_note.full_text()  # noqa: SLF001
    QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     rect.center())
    assert feed.calls == calls
    assert [i.key for i in grid.selected_items()] == [2]
    assert home._current_note.full_text() == note                     # noqa: SLF001


def test_home_and_the_resources_grid_keep_their_own_selection(home) -> None:
    """同一个模型、两份选中：首页点亮一张，资源页那边的高亮不跟着跳（反过来也一样）。"""
    feed = _bound(home)
    home.refresh()
    other = CardGridView(kind="folder")                               # 资源页那张网格的替身
    other.setModel(feed.model)
    folder_grid(home).select_key(3, scroll=False)
    assert other.selected_items() == []
    other.select_key(1, scroll=False)
    assert [i.key for i in folder_grid(home).selected_items()] == [3]
    other.deleteLater()


def test_double_click_and_enter_open_the_folder_on_the_resources_page(home) -> None:
    calls = []
    home.navigate_handler = lambda page, params: calls.append((page, params)) or "已打开"
    feed = _bound(home)
    home.refresh()
    grid = _shown(home)
    QTest.mouseDClick(grid.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                      grid.card_rect(1).center())
    assert calls[-1] == ("orders", {"order_id": 1, "focus": "folder"})
    grid.select_key(3)
    QTest.keyClick(grid, Qt.Key.Key_Return)
    assert calls[-1] == ("orders", {"order_id": 3, "focus": "folder"})
    n = len(calls)
    home._on_card_open(ct.header_card("2026-09", TODAY))               # noqa: SLF001 - 组头不是文件夹
    assert len(calls) == n
    assert feed.calls == ["refresh"], "双击 / 回车只跳页，首页不另请资源页做别的"


def test_the_filter_button_goes_to_the_resources_filter(home) -> None:
    calls = []
    home.navigate_handler = lambda page, params: calls.append((page, params)) or ""
    home._filter_btn.click()                                          # noqa: SLF001
    assert calls == [("orders", {"focus": "filter"})]


# ---------------------------------------------------------------- 排序、菜单

def test_the_sort_menu_is_the_feed_choices_with_the_current_one_checked(home) -> None:
    feed = _bound(home)
    menu = home._show_sort_menu()                                     # noqa: SLF001 - 离屏只建不弹
    acts = menu.actions()
    assert [a.text() for a in acts] == ["下单日期", "最近改动", "订单号"]
    assert all(a.isCheckable() for a in acts)
    assert [a.isChecked() for a in acts] == [True, False, False]
    acts[1].trigger()
    assert ("sort", "updated") in feed.calls
    assert home._sort_btn.toolTip() == "排序"                            # noqa: SLF001 - 只写名字，现在的排法在菜单里打着勾
    assert [a.isChecked() for a in home.build_sort_menu().actions()] == [False, True, False]


def test_the_sort_menu_really_pops_up_and_closes(home) -> None:
    """真 exec 一次（Win7 那次事故栽在「菜单从没被真正 exec 过」）：两个绑定上都跑。"""
    from PySide6.QtCore import QTimer

    _bound(home)
    _shown(home)
    home._exec_dialogs = True                                         # noqa: SLF001
    seen = []

    def close_it() -> None:
        popup = QApplication.activePopupWidget()
        seen.append(None if popup is None else [a.text() for a in popup.actions()])
        if popup is not None:
            popup.close()

    QTimer.singleShot(50, close_it)
    home._show_sort_menu()                                            # noqa: SLF001
    assert seen == [["下单日期", "最近改动", "订单号"]]


def test_home_uses_nothing_win7_lacks() -> None:
    import re

    src = Path(ha.__file__).read_text(encoding="utf-8")
    assert not re.search(r"\bQActionGroup\s*\(|import[^\n]*QActionGroup", src), \
        "Win7 版（PySide2 垫片）没有 QActionGroup"
    assert ".position()" not in src and "fromString" not in src
    assert "open_folder(" not in src


def test_the_card_menu_comes_from_the_feed_and_relays_ask_ai(home) -> None:
    feed = _bound(home)
    home.refresh()
    grid = _shown(home)
    menu = feed.menus[-1]
    asked = []
    home.ask_ai.connect(asked.append)
    menu.ask_ai.emit("关于 JX-001，帮我看看")
    assert asked == ["关于 JX-001，帮我看看"], "菜单上的「问 AI」要接到首页的 ask_ai（壳层再填进对话框）"
    menu.copy_text("JX-001", "订单号")
    assert home._note.text().startswith("已复制订单号")                   # noqa: SLF001
    grid.select_key(1)
    built = menu.build_menu(grid.card_rect(1).center())
    assert [a.text() for a in built.actions() if a.text()]


def test_rebinding_swaps_in_a_fresh_grid_with_one_menu(home) -> None:
    first = _bound(home)
    second = FakeFeed(_items(2), count=2)
    home.bind_folder_feed(second)
    grid = folder_grid(home)
    assert grid.model() is second.model and grid.selectionModel().model() is second.model
    assert sum(isinstance(c, RowMenu) for c in grid.children()) == 1
    assert len(home.findChildren(CardGridView)) == 1 or all(
        g.isHidden() for g in home.findChildren(CardGridView) if g is not grid)
    home.refresh()
    first.set_state(count=99, current_label="旧的那一份")
    assert home._count_badge.text() == "2", "换了一份之后旧的那份不再说话"   # noqa: SLF001
    assert second.calls == ["refresh"] and first.calls == []


# ---------------------------------------------------------------- 一行几张

def test_four_per_row_at_the_column_max_width(home) -> None:
    """首页的文件夹卡比资源页大一号：同一个 1120 宽的列，资源页摆六张，首页只摆四张。"""
    from bll.widgets.theme import T

    _bound(home, n=14)
    home.refresh()
    grid = _shown(home, 1600, 900)
    assert home._column.width() <= T.px(1120)                         # noqa: SLF001
    assert grid.columns() == 4
    assert grid.overrides() == {"max_columns": 4}
    assert grid.config()["max_columns"] == 4, "网格自己的配置里也是四张，不只是算出来的"


@every_row("value, want", [(3, 3), ("六", 4), (99, 6)])
def test_folder_columns_come_from_the_home_section(monkeypatch, value, want) -> None:
    """一行几张由 `home.folder_max_columns` 说了算；写坏了退回 4；写大了封顶仍是「放得下几张」。"""
    import bll.config as bc
    from activity.home_activity import HomeActivity

    real = bc.load_ui_config

    def patched():
        cfg = dict(real() or {})
        cfg["home"] = dict(cfg.get("home") or {}, folder_max_columns=value)
        return cfg

    monkeypatch.setattr(bc, "load_ui_config", patched)
    home = HomeActivity()
    try:
        _bound(home, n=14)
        home.refresh()
        grid = _shown(home, 1600, 900)
        assert grid.columns() == want, (value, grid.columns())
    finally:
        home.close()


@pytest.mark.parametrize("width", [600, 640, 700])
def test_two_or_three_per_row_at_half_screen(home, width) -> None:
    _bound(home, n=14)
    home.refresh()
    grid = _shown(home, width, 900)
    assert 2 <= grid.columns() <= 3, (width, grid.columns())


def test_with_the_ai_panel_open_the_home_grid_shows_two_or_three(monkeypatch) -> None:
    from activity.main_window import MainWindow
    from bll.widgets.theme import T

    w = MainWindow()
    try:
        w.resize(T.px(1440), T.px(900))
        w.show()
        _settle()
        grid = folder_grid(w._pages["home"])                         # noqa: SLF001
        _settle(grid)
        assert grid.columns() == 4, "全宽时一行四张（首页的卡比资源页大一号）"
        w.open_ai_panel(focus=False)
        _settle(grid)
        assert 2 <= grid.columns() <= 3, grid.columns()
    finally:
        w.close()


# ---------------------------------------------------------------- 文字

def test_home_grid_text_is_plain(home) -> None:
    from tests.test_plain_text_ui import _offenders, _visible_texts

    feed = _bound(home)
    home.refresh()
    feed.set_state(current_label="JX-001 · 甲项目", filter_note="按 客户「米兰之窗」筛选")
    pairs = _visible_texts(home)
    pairs += [("空态", t) for t in (ha.UNBOUND_TEXT, ha.NONE_TEXT, ha.GATE_TEXT)]
    pairs += [("排序", a.text()) for a in home.build_sort_menu().actions()]
    assert not _offenders(pairs)


# ---------------------------------------------------------------- 接真的资源页

def _real_feed_or_skip():
    # 原先这里在 FolderFeed 落地之前 skip；早就落地了（activity/orders_feed.py、OrdersActivity.folder_feed），
    # 那一句 skip 再也不会触发，2026-10-14 拿掉：真缺了就该红，不该悄悄跳过
    from activity.orders_activity import OrdersActivity

    return OrdersActivity


def test_the_window_binds_the_real_feed_without_listing(monkeypatch) -> None:
    OrdersActivity = _real_feed_or_skip()
    from activity.main_window import MainWindow

    calls = []
    monkeypatch.setattr(OrdersActivity, "refresh", lambda self, *a, **k: calls.append("refresh"))
    if hasattr(OrdersActivity, "refresh_folders"):
        monkeypatch.setattr(OrdersActivity, "refresh_folders",
                            lambda self, *a, **k: calls.append("refresh_folders"))
    w = MainWindow()
    try:
        home = w._pages["home"]                                       # noqa: SLF001
        feed = home.folder_feed()
        assert feed is not None, "壳层没把资源页那一份交给首页"
        assert folder_grid(home).model() is feed.model
        orders = w._pages["orders"]                                   # noqa: SLF001
        assert folder_grid(home).selectionModel() is not orders._order_grid.selectionModel()  # noqa: SLF001
        assert calls == [], "建窗口时列了订单（资源页 refresh 会补 LS 号）"
    finally:
        w.close()


def test_with_the_real_resources_feed_a_home_click_does_nothing_and_a_double_click_opens() -> None:
    """接真的资源页：首页单击一张卡片，资源页的当前单、选中一个都不动（2026-09-28）；
    双击去资源页进那个文件夹，它才成为当前单，首页那句「当前单」跟着说出来。"""
    OrdersActivity = _real_feed_or_skip()
    from bll.store import db

    conn = db.connect()
    try:
        for no, customer, project in (("JX-A-001", "米兰之窗", "甲项目"),
                                      ("JX-B-002", "山东冠鲁玻璃", "乙项目")):
            conn.execute("INSERT INTO orders(order_no, customer, project_name, order_date) "
                         "VALUES(?,?,?,?)", (no, customer, project, "2026-09-20"))
        conn.commit()
        ids = {str(r["order_no"]): int(r["id"])
               for r in conn.execute("SELECT id, order_no FROM orders")}
    finally:
        conn.close()

    orders = OrdersActivity()
    orders._exec_dialogs = False                                      # noqa: SLF001
    home = HomeActivity()
    home._exec_dialogs = False                                        # noqa: SLF001
    try:
        feed = orders.folder_feed()
        home.bind_folder_feed(feed)
        home.refresh()
        grid = _shown(home)
        assert set(ids.values()) <= set(ps.card_keys(grid))
        titles = {i.title for i in grid.card_model().items() if i.is_card}
        assert {"甲项目", "乙项目"} <= titles, "标题是项目名（不拿订单号顶替）"
        oid = ids["JX-B-002"]
        QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, grid.card_rect(oid).center())
        _settle()
        assert orders.current_order_id() is None, "首页单击不定资源页的当前单"
        assert orders._order_grid.selected_items() == []              # noqa: SLF001
        assert home._current_note.isHidden()                           # noqa: SLF001
        home.navigate_handler = lambda page, params: orders.apply_params(params)
        QTest.mouseDClick(grid.viewport(), Qt.MouseButton.LeftButton,
                          Qt.KeyboardModifier.NoModifier, grid.card_rect(oid).center())
        _settle()
        assert orders.folder_key() == oid and orders.current_order_id() == oid
        assert "JX-B-002" in home._current_note.full_text()           # noqa: SLF001
    finally:
        home.close()
        orders.close()
