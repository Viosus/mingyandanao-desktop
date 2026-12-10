"""单击一个文件夹，后台什么都不做（2026-09-28 用户第 5 条，离屏，两个绑定上都跑）。

用户原话：「在资源里面单击选中任意一个文件夹以后都会卡顿，然后显示『只是选中。。。』……只要不双击点进去，
单击一个文件夹后台不应该有任何的计算和操作……正如你单击 windows 资源管理器里的任意一个文件夹一样。」

查下来那一下做的事（改之前）：单击 → 这一单成为「当前单」→ 连一次库、查七条（在共库上 0.5～1 秒卡在
界面线程上）→ 页眉写「当前单：X」、列表头写那句「只是选中，没有按它筛选……」→ 通知首页跟着变；
开着别的文件夹时还整页重列、回传打开过的文件。键盘停下 120ms、Ctrl+点、按「···」、右键也都走这一条。

这里把库「拆掉」（`db.connect` 一被调用就记一笔并抛），然后在资源页与首页上做人会做的每一种「不点进去」
的动作——单击卡片、单击表格那一行、Ctrl+点、方向键再等 300ms、按「···」、右键（搭菜单）、点空白——
每一种都要：
- **零次连库**；
- 当前单、所在的那一层、检索栏、页眉、列表头那两句、提示条、首页那几句**一个字都不变**；
- 剪贴板不被写；
- 资源页不发 `FolderFeed.changed`（首页因此什么都不重摆）；
- 两页上**不多出任何一个在跑的计时器**（原先那两个 120ms 的挑单计时器，删了就不许再回来）。
双击 / 回车 / 拖文件到卡片上照旧进文件夹——那些在 test_resources_page_offscreen 里钉着。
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

from PySide6.QtCore import QPoint, Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from tests.test_resources_page_offscreen import _page, _settle, _wait  # noqa: E402
from tests import probes_shell as ps  # noqa: E402
from tests.probes_pages import folder_grid, rows_table  # noqa: E402

_app = QApplication.instance() or QApplication([])

_CTRL = Qt.KeyboardModifier.ControlModifier
_NONE = Qt.KeyboardModifier.NoModifier
_LEFT = Qt.MouseButton.LeftButton
_SENTINEL = "剪贴板上原来的东西"


@pytest.fixture(autouse=True)
def _release_stale_input():
    """带修饰键的鼠标事件之后离屏平台的全局修饰键会停在 Ctrl 上（同 test_resources_review_fixes 那条）：
    每条用例之后对一个临时窗口松一次 Ctrl / 左键。"""
    yield
    probe = QWidget()
    probe.resize(10, 10)
    probe.show()
    QTest.keyRelease(probe, Qt.Key.Key_Control, _NONE)
    QTest.mouseRelease(probe, _LEFT)
    probe.close()
    probe.deleteLater()


# ---------------------------------------------------------------- 搭场子

class _Rig:
    """资源页 + 绑在它那份 FolderFeed 上的首页，都露出来；库拆掉之后记下谁还来连。"""

    def __init__(self, monkeypatch, tmp_path) -> None:
        from activity.home_activity import HomeActivity
        from bll.store import db as db_mod

        self.orders, self.ids, _db = _page(monkeypatch, tmp_path, show=True)
        self.orders.set_view_mode("cards", remember=False)
        self.home = HomeActivity()
        self.home._exec_dialogs = False                            # noqa: SLF001
        self.home.bind_folder_feed(self.orders.folder_feed())
        self.home.refresh(force=True)                              # 列一次（这时库还在）
        self.home.resize(1200, 900)
        self.home.show()
        _settle()
        ps.relayout(self.orders._order_grid)                       # noqa: SLF001
        ps.relayout(folder_grid(self.home))
        _settle()

        self.db_calls: list = []

        def gone(*a, **k):
            self.db_calls.append(a)
            raise AssertionError("单击的时候连了库")

        monkeypatch.setattr(db_mod, "connect", gone)
        self.fired: list = []
        self.orders.folder_feed().changed.connect(lambda: self.fired.append(1))
        QApplication.clipboard().setText(_SENTINEL)
        self.timers_before = self._active_timers()
        self.before = self.snapshot()

    def close(self) -> None:
        self.home.close()
        self.orders.close()
        _settle()

    # ---- 看得见的一切 ----

    def snapshot(self) -> dict:
        o, h = self.orders, self.home
        return {
            "current": o.current_order_id(),
            "folder": o.folder_key(),
            "context": o.current_order_context(),
            "stats": o._stats.text(),                              # noqa: SLF001
            "ledger": o._ledger_note.text(),                       # noqa: SLF001
            "orders_note": o._orders_note.text(),                  # noqa: SLF001
            "hint": o._hint.text(),                                # noqa: SLF001
            "summary": o._summary.text(),                          # noqa: SLF001
            "order_no_box": o._f_order_no.text(),                  # noqa: SLF001
            "customer_box": o._f_customer.text(),                  # noqa: SLF001
            "feed": o.folder_feed().state(),
            "home_note": h._note.text(),                           # noqa: SLF001
            "home_current": h._current_note.full_text(),           # noqa: SLF001
            "home_filter": h._filter_note.full_text(),             # noqa: SLF001
            "home_count": h._count_badge.text(),                   # noqa: SLF001
            "clipboard": QApplication.clipboard().text(),
        }

    def _active_timers(self) -> set:
        out = set()
        for page in (self.orders, self.home):
            for t in page.findChildren(QTimer):
                if t.isActive():
                    out.add(id(t))
        return out

    def assert_inert(self, what: str) -> None:
        _wait(300)                     # 原先挑单的那两个计时器是 120ms：等过了也不许来
        assert self.db_calls == [], f"{what}：连了 {len(self.db_calls)} 次库"
        assert self.fired == [], f"{what}：资源页发了 changed（首页跟着重摆）"
        after = self.snapshot()
        changed = {k: (self.before[k], after[k]) for k in after if after[k] != self.before[k]}
        assert not changed, f"{what}：变了 {changed}"
        new_timers = self._active_timers() - self.timers_before
        assert not new_timers, f"{what}：多出 {len(new_timers)} 个在跑的计时器"


@pytest.fixture
def rig(monkeypatch, tmp_path):
    r = _Rig(monkeypatch, tmp_path)
    try:
        yield r
    finally:
        r.close()


def _close_popup_soon() -> None:
    """「···」弹的是真菜单（模态）：稍后把它关掉。单发计时器不挂在页面上，不算页面的计时器。"""
    def close_it() -> None:
        popup = QApplication.activePopupWidget()
        if popup is not None:
            popup.close()

    QTimer.singleShot(60, close_it)


def _press_more(grid, key) -> None:
    more = grid.itemDelegate().more_rect(grid.card_rect(key))
    _close_popup_soon()
    QTest.mousePress(grid.viewport(), _LEFT, _NONE, more.center())
    QTest.mouseRelease(grid.viewport(), _LEFT, _NONE, more.center())
    _settle()


def _blank_point(grid) -> QPoint:
    vp = grid.viewport().rect()
    for y in range(vp.bottom() - 2, 0, -8):
        for x in range(vp.right() - 2, 0, -8):
            pt = QPoint(x, y)
            if ps.item_at(grid, pt) is None:
                return pt
    return QPoint(vp.right() - 2, vp.bottom() - 2)


# ---------------------------------------------------------------- 资源页

def test_the_page_has_no_pick_timers_left() -> None:
    """原先那两个 120ms 的挑单计时器（资源页 `_pick_timer`、首页 `_row_pick_timer`）连同单击的
    信号一起删了：不留一个「以后谁顺手又接上」的口子。"""
    from activity.home_activity import HomeActivity
    from activity.orders_activity import OrdersActivity
    from activity.orders_feed import FolderFeed
    from ui.widgets.card_grid import CardGridView

    for cls, names in ((OrdersActivity, ("pick_order", "_set_picked", "_refresh_panels",
                                         "_on_order_card_clicked", "_on_order_row_clicked",
                                         "_pick_from_selection", "_on_folder_current_changed")),
                       (HomeActivity, ("_pick", "_on_card_clicked", "_on_row_clicked",
                                       "_pick_current_row", "_on_current_row_changed")),
                       (FolderFeed, ("pick_now", "selection", "current_view", "set_view", "current_key")),
                       (CardGridView, ("card_clicked",))):
        for name in names:
            assert not hasattr(cls, name), f"{cls.__name__}.{name}"


def test_single_click_on_a_resources_card_does_nothing_but_select(rig) -> None:
    grid = rig.orders._order_grid                                  # noqa: SLF001
    QTest.mouseClick(grid.viewport(), _LEFT, _NONE, grid.card_rect(rig.ids["B"]).center())
    rig.assert_inert("单击卡片")
    assert [it.key for it in grid.selected_items()] == [rig.ids["B"]], "卡片还是要画成选中"


def test_ctrl_click_and_arrow_keys_on_resources_cards_do_nothing_but_select(rig) -> None:
    grid = rig.orders._order_grid                                  # noqa: SLF001
    QTest.mouseClick(grid.viewport(), _LEFT, _NONE, grid.card_rect(rig.ids["A"]).center())
    QTest.mouseClick(grid.viewport(), _LEFT, _CTRL, grid.card_rect(rig.ids["C"]).center())
    QTest.keyRelease(grid, Qt.Key.Key_Control, _NONE)
    rig.assert_inert("Ctrl+点卡片")
    assert {it.key for it in grid.selected_items()} == {rig.ids["A"], rig.ids["C"]}
    grid.setFocus()
    for key in (Qt.Key.Key_Right, Qt.Key.Key_Left, Qt.Key.Key_Down, Qt.Key.Key_End, Qt.Key.Key_Home):
        QTest.keyClick(grid, key)
    rig.assert_inert("方向键在卡片间走")


def test_the_more_button_and_right_click_on_resources_cards_do_nothing(rig) -> None:
    grid = rig.orders._order_grid                                  # noqa: SLF001
    _press_more(grid, rig.ids["A"])
    rig.assert_inert("按「···」")
    menu = rig.orders._order_menu.build_menu(grid.card_rect(rig.ids["C"]).center())  # noqa: SLF001
    assert menu.anchor_row["id"] == rig.ids["C"], "右键打在鼠标下那一张上"
    menu.deleteLater()
    rig.assert_inert("右键卡片（搭菜单）")
    assert [it.key for it in grid.selected_items()] == [rig.ids["C"]]


def test_a_blank_click_on_the_resources_grid_clears_the_selection_and_nothing_else(rig) -> None:
    grid = rig.orders._order_grid                                  # noqa: SLF001
    QTest.mouseClick(grid.viewport(), _LEFT, _NONE, grid.card_rect(rig.ids["B"]).center())
    QTest.mouseClick(grid.viewport(), _LEFT, _NONE, _blank_point(grid))
    rig.assert_inert("点空白处")
    assert grid.selected_items() == [], "点空白清掉选中（同资源管理器）"


def test_clicks_and_keys_on_the_resources_rows_do_nothing_but_select(rig) -> None:
    rig.orders.set_folder_view("rows", remember=False)
    _settle()
    rig.before = rig.snapshot()
    t = rig.orders._orders_table                                   # noqa: SLF001

    def center(r):
        return t.visualItemRect(t.item(r, 1)).center()

    QTest.mouseClick(t.viewport(), _LEFT, _NONE, center(0))
    QTest.mouseClick(t.viewport(), _LEFT, _CTRL, center(2))
    QTest.keyRelease(t, Qt.Key.Key_Control, _NONE)
    rig.assert_inert("单击 / Ctrl+点表格那一行")
    t.setFocus()
    QTest.keyClick(t, Qt.Key.Key_Down)
    QTest.keyClick(t, Qt.Key.Key_Up)
    rig.assert_inert("方向键在表格里走")
    menu = rig.orders._orders_menu.build_menu(center(1))           # noqa: SLF001
    menu.deleteLater()
    rig.assert_inert("右键那一行（搭菜单）")


def test_enter_still_opens_the_folder_after_all_that(rig, monkeypatch) -> None:
    """零反应只管「没点进去」的那几下：回车照旧进文件夹（库拆着，所以这里只看它确实去连了库、
    也就是真的在进）——双击、拖到卡片上进文件夹的完整闭环在 test_resources_page_offscreen 里。"""
    grid = rig.orders._order_grid                                  # noqa: SLF001
    QTest.mouseClick(grid.viewport(), _LEFT, _NONE, grid.card_rect(rig.ids["A"]).center())
    rig.assert_inert("单击卡片")
    opened: list = []
    monkeypatch.setattr(rig.orders, "enter_folder", lambda oid=None: opened.append(oid) or "")
    grid.setFocus()
    QTest.keyClick(grid, Qt.Key.Key_Return)
    assert opened == [rig.ids["A"]]


# ---------------------------------------------------------------- 首页

def test_clicks_on_home_cards_do_nothing_but_select(rig) -> None:
    grid = folder_grid(rig.home)
    QTest.mouseClick(grid.viewport(), _LEFT, _NONE, grid.card_rect(rig.ids["B"]).center())
    QTest.mouseClick(grid.viewport(), _LEFT, _CTRL, grid.card_rect(rig.ids["A"]).center())
    QTest.keyRelease(grid, Qt.Key.Key_Control, _NONE)
    rig.assert_inert("首页单击 / Ctrl+点卡片")
    assert {it.key for it in grid.selected_items()} == {rig.ids["A"], rig.ids["B"]}
    assert rig.orders._order_grid.selected_items() == [], "首页的选中不波及资源页"   # noqa: SLF001
    grid.setFocus()
    QTest.keyClick(grid, Qt.Key.Key_Right)
    QTest.keyClick(grid, Qt.Key.Key_Left)
    rig.assert_inert("首页方向键")
    _press_more(grid, rig.ids["C"])
    rig.assert_inert("首页按「···」")
    menu = rig.home._grid_menu.build_menu(grid.card_rect(rig.ids["B"]).center())  # noqa: SLF001
    menu.deleteLater()
    rig.assert_inert("首页右键卡片（搭菜单）")
    QTest.mouseClick(grid.viewport(), _LEFT, _NONE, _blank_point(grid))
    rig.assert_inert("首页点空白")
    assert grid.selected_items() == []


def test_clicks_and_keys_on_the_home_rows_do_nothing_but_select(rig) -> None:
    rig.home._apply_view("rows")                                   # noqa: SLF001 - 只换样子，不写配置
    _settle()
    rig.before = rig.snapshot()
    t = rows_table(rig.home)

    def center(r):
        return t.visualItemRect(t.item(r, 1)).center()

    QTest.mouseClick(t.viewport(), _LEFT, _NONE, center(0))
    QTest.mouseClick(t.viewport(), _LEFT, _CTRL, center(1))
    QTest.keyRelease(t, Qt.Key.Key_Control, _NONE)
    t.setFocus()
    QTest.keyClick(t, Qt.Key.Key_Down)
    rig.assert_inert("首页表格单击 / Ctrl+点 / 方向键")
    menu = rig.home._rows_menu.build_menu(center(2))               # noqa: SLF001
    menu.deleteLater()
    rig.assert_inert("首页表格右键（搭菜单）")
