"""按住页签拖：左右分屏、调顺序、拖出单独的窗口、从单独的窗口拖回来（离屏，2026-09-28 第三轮第 1 条）。

用户原话：「虽然有了标签页，但是没法拖拽标签页进行左右分页或者客户端多开。」
拖的手势在 `ui/widgets/tab_strip.py`（`tests/test_tab_drag_offscreen.py` 锁），这里锁**壳层那一半**
（`activity/split_controller.py` + `MainWindow` 的转调）：
1. 结构：外层分栏仍是两格 [工作区 | AI 栏]；工作区里是 [主格 = 页面栈 | 副格]，没分屏时副格藏着；
2. 落在哪儿算什么（`SplitController.zone`，用例经 `ps.tab_drop_zone` 问）：工作区横着分三段（左 35% / 中 30% / 右 35%，2026-09-28 第三波）——
   窗口太窄 / 只有一签 / 明言AI 开着时左右两段落不下，**中间那一段总落得下（开到单独的窗口）**，
   页签条（含签后面那段拖窗的空白）总落得下、标题栏上的键落不下，主窗口外是拖出去；
3. 真拖（鼠标从 `windowHandle()` 送——`QTest.mouseMove(widget)` 在 PySide2 上什么都不送）：
   拖到右段 / 左段分屏、拖回页签条取消分屏、页签条上调顺序、拖到中间那一段或窗外开到单独的窗口
   （摆在松手那一点；中间那一段的落点是居中一扇小窗的轮廓，与半边分得开）、
   从单独窗口标题栏那一枚签拖回页签条 / 半边、拖到别处那扇窗就停在那儿；落不下时禁止光标、不摆落点；
   单独窗口那一枚签拖着时那扇窗实时跟着光标走（原点是按下的那一点）、判落点把它自己排除在外、
   停在收得回去的地方淡下去、Esc 回原处、最大化着的不挪；交还页面之后那扇窗交给 Qt 收掉；
4. 进门 / 离开那张表（split_controller 文件头）一格一格对；
5. 活动格：点签、焦点落进哪格；侧栏高亮、开窗、Ctrl+W、返回跟活动格；侧栏 / Ctrl+K / AI 跳页落主格；
   返回的历史跳过副格那一页；
6. 关签：关副格那一签 = 取消分屏；分屏时关主格那一签 = 副格升上来；
7. 分屏时开到单独的窗口：另一页留在主格、谁都不再进一次门；
8. 打开 AI 栏放不下两格：取消分屏、留下活动那一格、五五分照旧、不自动恢复；
9. 分屏开着时主窗口下限抬到放得下两格，取消后放回去；下限就是 `can_put` 放行的那个宽（各档字号下分屏都不把
   窗口撑宽、缩到下限两格仍各 600），宽窗口上开着 AI 栏还分屏时把 AI 栏算进去，1px 窗边也算进去；
10. 眼睛：副格那一页也算「摆在人眼前」（不借、主窗口回来就还）；
11. 页签右键菜单五项、灰着不说为什么、真 exec 过、进了自检名单；
12. 拖出来的窗摆在哪儿（纯算术，拿手写的屏幕测多屏、负坐标）。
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
from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit  # noqa: E402
from tests import probes_shell as ps  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])

_LEFT = Qt.MouseButton.LeftButton
_NOMOD = Qt.KeyboardModifier.NoModifier


@pytest.fixture
def win():
    from activity.main_window import MainWindow
    from ui.styles.loader import apply_app_styles

    # 照真程序那样先给整个应用上样式（conftest 收尾撤掉）：真程序恒有全局样式，而它给 `workCell`
    # 画了 1px 边——不上样式，量窗口下限的那几条单跑是绿的、真程序里两格却各只有 599（2026-09-28 晚查出）
    apply_app_styles(QApplication.instance(), sync_config=False)
    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    # 侧栏别被上一条用例留下的光标位置悬停展开：展开了它盖住标题栏左边一截（第一签就在那儿），
    # 落在它上面本来就该什么都不做——那样测的就不是这条用例要测的东西了
    w._sidebar.set_timing(10_000_000, 0, 0)                          # noqa: SLF001
    w._sidebar.set_collapsed(True)                                     # noqa: SLF001
    _settle()
    yield w
    try:
        if w.isMinimized():
            w.showNormal()
        for holder in list(w._windows.values()):                         # noqa: SLF001
            holder.close()
        w.close()
    except RuntimeError:
        pass
    _settle()


def _settle(n: int = 3) -> None:
    for _ in range(n):
        _app.processEvents()


def _strip(win):
    return win._content_header.tab_strip()                             # noqa: SLF001


def _open(win, *keys) -> None:
    """按顺序切到这几页（每一页都得一签；最后那页是主格当前）。"""
    for key in keys:
        win._go(key)                                                   # noqa: SLF001
    _settle()


def _record(win, *keys) -> list:
    """把这几页的 on_enter / on_leave 换成只记账的（不去取数）。"""
    calls: list = []
    for key in keys:
        page = win._pages[key]                                         # noqa: SLF001
        page.on_enter = (lambda k: lambda params=None: calls.append((k, "enter", params)) or "")(key)
        page.on_leave = (lambda k: lambda: calls.append((k, "leave")))(key)
    return calls


def _half_point(win, side: str) -> QPoint:
    """工作区（两格那一块）左半 / 右半正中的全局点。"""
    panes = win._panes                                                 # noqa: SLF001
    x = panes.width() // 4 if side == "left" else panes.width() * 3 // 4
    return panes.mapToGlobal(QPoint(x, panes.height() // 2))


def _strip_point(strip, index: int) -> QPoint:
    """页签条第 `index` 个缝上的全局点（`insert_index_at` 会答 `index`）。"""
    keys = strip.keys()
    if index >= len(keys):
        btn = strip.tab_button(keys[-1])
        return btn.mapToGlobal(QPoint(btn.width() - 2, btn.height() // 2))
    btn = strip.tab_button(keys[index])
    return btn.mapToGlobal(QPoint(3, btn.height() // 2))


def _outside_point(win) -> QPoint:
    return win.mapToGlobal(QPoint(win.width() + 300, 300))


def _drag(owner, strip, key: str, target: QPoint, *, release: bool = True) -> None:
    """在 `owner`（主窗口或单独窗口）那一排上按住 `key` 那一签，拖到全局点 `target`（松手或不松手）。

    单独窗口那一枚签拖着时那扇窗跟着光标走：每一下都按 `owner` **此刻**的位置换算局部坐标
    （真鼠标也是这样——光标一直停在按下的那一点上，局部坐标几乎不变）。"""
    handle = owner.windowHandle()
    btn = strip.tab_button(key)
    start = btn.mapTo(owner, QPoint(max(2, btn.width() // 4), btn.height() // 2))
    QTest.mousePress(handle, _LEFT, _NOMOD, start)
    _settle(1)
    QTest.mouseMove(handle, start + QPoint(0, QApplication.startDragDistance() + 30))
    _settle(1)
    assert ps.dragging_key(strip) == key, "没拖起来"
    QTest.mouseMove(handle, owner.mapFromGlobal(target))
    _settle(1)
    if release:
        _release(owner, target)


def _release(owner, target: QPoint) -> None:
    """在全局点 `target` 上松手（按 `owner` 此刻的位置换算）。"""
    QTest.mouseRelease(owner.windowHandle(), _LEFT, _NOMOD, owner.mapFromGlobal(target))
    _settle()


def _middle_point(win) -> QPoint:
    """工作区（两格那一块）正中那一段的全局点。"""
    panes = win._panes                                                 # noqa: SLF001
    return panes.mapToGlobal(QPoint(panes.width() // 2, panes.height() // 2))


def _cursor_shape():
    cur = QApplication.overrideCursor()
    return None if cur is None else cur.shape()


def _base_min(win) -> int:
    from bll.widgets.theme import T

    return T.sider_width + T.px(600 + 320 + 16)


def _split_min(win) -> int:
    """分屏开着时的主窗口下限：正好是 `can_put` 放行的那个宽——图标轨 + 两格（`need()`）+ 两格外面那层框的边
    + 正文右边那条缝；AI 栏同时开着再加它的下限（320）与它那道分隔条。不比没分屏的下限小。
    框的边在这里**自己量**（`workCell` 的内容边距，全局样式给它画了 1px 边），不借 `cell_frame()`——
    借了就是拿被测的那一格去验它自己（2026-09-28 晚：不算这一格，缩到下限两格各 599）。"""
    from bll.widgets.theme import T

    m = win._work_cell.contentsMargins()                              # noqa: SLF001
    want = T.sider_width + win._split_ctl.need() + m.left() + m.right() + T.px(8)   # noqa: SLF001
    if win.is_chat_open() and win.is_workspace_open():
        hm = win._chat_holder.contentsMargins()                        # noqa: SLF001 - AI 栏那层框同样自己量
        want += 320 + hm.left() + hm.right() + T.px(8)
    return max(_base_min(win), want)


# ---------------------------------------------------------------- 1. 结构

def test_the_work_cell_holds_a_pane_pair_and_the_outer_split_stays_two_cells(win) -> None:
    assert win._split.count() == 2                                     # noqa: SLF001
    assert win._split.widget(0) is win._work_cell                      # noqa: SLF001
    assert win._split.widget(1) is win._chat_holder                    # noqa: SLF001
    panes = win._panes                                                 # noqa: SLF001
    assert win._work_cell.isAncestorOf(panes)                          # noqa: SLF001
    assert panes.count() == 2 and panes.widget(0) is win._stack        # noqa: SLF001
    assert win._side_pane.isHidden() and not win.is_split()            # noqa: SLF001
    assert win.visible_page_keys() == ["home"] and win.active_page_key() == "home"
    assert win.minimumWidth() == _base_min(win)


# ---------------------------------------------------------------- 2. 落在哪儿算什么

@pytest.mark.parametrize("width, allowed", [(1280, False), (1366, True), (1440, True), (2560, True)])
def test_a_half_takes_a_tab_only_when_two_panes_fit(win, width, allowed) -> None:
    _open(win, "home", "orders")
    win.resize(width, 900)
    _settle()
    zone = ps.tab_drop_zone(win, "home", _half_point(win, "right"))
    assert zone.kind == "right"
    ctl = win._split_ctl                                               # noqa: SLF001
    assert zone.allowed is allowed, (win._panes.width(), ctl.need())   # noqa: SLF001
    assert zone.allowed == (win._panes.width() >= ctl.need())          # noqa: SLF001


def test_one_tab_the_ai_panel_or_the_chat_page_leave_no_half_to_drop_on(win) -> None:
    # 只有一签：拖首页到半边，另一半没有页可摆
    zone = ps.tab_drop_zone(win, "home", _half_point(win, "left"))
    assert zone.kind == "left" and not zone.allowed
    _open(win, "orders")
    assert ps.tab_drop_zone(win, "orders", _half_point(win, "left")).allowed
    # AI 栏开着（五五分，工作区放不下两格）
    win.open_ai_panel(focus=False)
    _settle()
    assert not ps.tab_drop_zone(win, "home", _half_point(win, "left")).allowed
    win.hide_ai_panel()
    # 明言AI 占满工作区：工作区藏着，左右两段落不下（禁止光标）
    win.show_chat_page(focus=False)
    _settle()
    zone = ps.tab_drop_zone(win, "home", _half_point(win, "left"))
    assert not zone.allowed and not win._split_ctl.can_put("home", "left")   # noqa: SLF001
    win.show_workspace()
    # 明言AI 本身不进页签，拖不了
    assert ps.tab_drop_zone(win, "chat", _half_point(win, "left")).kind == "none"


def test_the_strip_always_takes_a_drop_and_outside_is_a_tear_off(win) -> None:
    _open(win, "orders", "format")
    strip = _strip(win)
    zone = ps.tab_drop_zone(win, "format", _strip_point(strip, 0))
    assert zone.kind == "strip" and zone.allowed and zone.index == 0
    zone = ps.tab_drop_zone(win, "format", _outside_point(win))
    assert zone.kind == "outside" and zone.allowed
    # 侧栏上、标题栏的键上松手：什么都不做
    side = win._sidebar                                                # noqa: SLF001
    assert ps.tab_drop_zone(win, "format", side.mapToGlobal(QPoint(10, 300))).kind == "none"
    close = win._title_bar.caption.close_button                        # noqa: SLF001
    assert ps.tab_drop_zone(win, "format", close.mapToGlobal(close.rect().center())).kind == "none"
    for btn in win._content_header.button_widgets():                  # noqa: SLF001 - 返回 / 开窗 / 明言AI
        assert ps.tab_drop_zone(win, "format", btn.mapToGlobal(btn.rect().center())).kind == "none"
    # 页签后面那段拖窗的空白：算落在页签条上、插到最后
    zone = ps.tab_drop_zone(win, "format", _band_point(win))
    assert zone.kind == "strip" and zone.allowed and zone.index == len(strip.keys()), zone


def _band_point(win) -> QPoint:
    """标题栏里页签那一截后面、拖窗那段空白上的全局点（离三颗窗口键远着）。"""
    hdr = win._content_header                                          # noqa: SLF001
    return hdr.mapToGlobal(QPoint(hdr.width() + 12, hdr.height() // 2))


# ---------------------------------------------------------------- 3. 真拖

def test_dragging_a_hidden_tab_to_the_right_half_splits_and_enters_it(win) -> None:
    _open(win, "orders", "home")                                       # 主格首页，资源藏在栈里
    calls = _record(win, "home", "orders")
    strip = _strip(win)
    _drag(win, strip, "orders", _half_point(win, "right"), release=False)
    ind = win._split_ctl.indicator                                     # noqa: SLF001
    assert ps.is_showing(ind), "拖到右半，落点该露出来"
    assert ind.geometry().left() > win._panes.width() // 3             # noqa: SLF001
    assert _cursor_shape() == Qt.CursorShape.ClosedHandCursor
    from ui.widgets.tab_drag import TabDragGhost

    assert ps.is_showing(TabDragGhost.instance())
    local = win.mapFromGlobal(_half_point(win, "right"))
    QTest.mouseRelease(win.windowHandle(), _LEFT, _NOMOD, local)
    _settle()

    assert win.is_split() and win.split_page_key() == "orders" and win.split_side() == "right"
    assert win.visible_page_keys() == ["home", "orders"]
    assert win.active_page_key() == "orders", "放下去的那一格是活动格"
    assert win.current_page_key() == "home", "主格仍是页面栈的当前页"
    assert calls == [("orders", "enter", None)], calls              # 栈里藏着 → 副格：进门
    assert not ps.is_showing(ind) and not ps.is_showing(TabDragGhost.instance())
    assert _cursor_shape() is None, "拖完光标要还回去"
    assert win._side_pane.isAncestorOf(win._pages["orders"])           # noqa: SLF001
    assert win.minimumWidth() == _split_min(win)
    # 页签：两签都铺底，底边那道强调色给活动那一签，副格那一签多一枚分屏小标
    assert strip.visible_keys() == ["home", "orders"] and strip.current() == "orders"
    assert strip.tab_button("orders").state() == "split"
    assert win._sidebar.current() == "orders", "侧栏高亮跟活动那一格"   # noqa: SLF001


def test_dragging_the_page_in_front_to_the_left_half_brings_the_last_page_back(win) -> None:
    _open(win, "home", "format", "orders")                             # 历史里最近的是整理
    calls = _record(win, "home", "format", "orders")
    _drag(win, _strip(win), "orders", _half_point(win, "left"))
    assert win.split_page_key() == "orders" and win.split_side() == "left"
    assert win.current_page_key() == "format", "另一半摆历史里最近那一页"
    assert win.visible_page_keys() == ["orders", "format"]
    # 主格当前 → 副格：不调；栈里藏着 → 主格当前：进门
    assert calls == [("format", "enter", None)], calls


def test_a_drop_the_window_cannot_hold_shows_a_forbidden_cursor_and_no_indicator(win) -> None:
    _open(win, "home", "orders")
    win.resize(1280, 900)
    _settle()
    _drag(win, _strip(win), "orders", _half_point(win, "right"), release=False)
    assert _cursor_shape() == Qt.CursorShape.ForbiddenCursor
    assert not ps.is_showing(win._split_ctl.indicator)                   # noqa: SLF001
    local = win.mapFromGlobal(_half_point(win, "right"))
    QTest.mouseRelease(win.windowHandle(), _LEFT, _NOMOD, local)
    _settle()
    assert not win.is_split() and win.current_page_key() == "orders"
    assert _cursor_shape() is None
    assert win.minimumWidth() == _base_min(win)


def test_dropping_on_the_strip_reorders_the_tabs(win) -> None:
    _open(win, "home", "orders", "format")
    calls = _record(win, "home", "orders", "format")
    strip = _strip(win)
    _drag(win, strip, "format", _strip_point(strip, 0), release=False)
    assert ps.insert_marker_index(strip) == 0, "页签条上该竖一道插入线"
    local = win.mapFromGlobal(_strip_point(strip, 0))
    QTest.mouseRelease(win.windowHandle(), _LEFT, _NOMOD, local)
    _settle()
    assert ps.open_tabs(win) == ["format", "home", "orders"]
    assert strip.keys() == ["format", "home", "orders"]
    assert win.current_page_key() == "format" and calls == []
    assert ps.insert_marker_index(strip) == -1


def test_dropping_on_the_empty_band_after_the_tabs_moves_the_tab_to_the_end(win) -> None:
    """页签排只有签那么宽：签后面那段空白也收（2026-09-28 复核——原先那一带是禁止光标）。"""
    _open(win, "home", "orders", "format")
    strip = _strip(win)
    _drag(win, strip, "home", _band_point(win), release=False)
    assert ps.insert_marker_index(strip) == 3, "空白上也竖插入线（插到最后）"
    assert _cursor_shape() == Qt.CursorShape.ClosedHandCursor
    QTest.mouseRelease(win.windowHandle(), _LEFT, _NOMOD, win.mapFromGlobal(_band_point(win)))
    _settle()
    assert ps.open_tabs(win) == ["orders", "format", "home"]
    assert ps.insert_marker_index(strip) == -1 and _cursor_shape() is None


def test_the_split_tab_dropped_on_the_strip_unsplits_and_comes_forward(win) -> None:
    _open(win, "orders", "home")
    win.split_with("orders", "right")
    calls = _record(win, "home", "orders")
    strip = _strip(win)
    _drag(win, strip, "orders", _strip_point(strip, 0))
    assert not win.is_split()
    assert win.current_page_key() == "orders", "副格那一页放回页签条：升到主格当前"
    assert ps.open_tabs(win)[0] == "orders"
    assert calls == [("home", "leave")], calls                        # 副格 → 主格当前：不调
    assert win.minimumWidth() == _base_min(win)


def test_dragging_outside_opens_the_page_in_its_own_window_where_it_was_released(win) -> None:
    from activity.split_controller import tear_off_position
    from ui.widgets import eye_geometry

    _open(win, "home", "orders")
    calls = _record(win, "home", "orders")
    target = _outside_point(win)
    _drag(win, _strip(win), "orders", target, release=False)
    from ui.widgets.tab_drag import TabDragGhost

    assert ps.thumbnail_shown(TabDragGhost.instance()), "拖出窗外，影子上该带一张页面缩略图"
    local = win.mapFromGlobal(target)
    QTest.mouseRelease(win.windowHandle(), _LEFT, _NOMOD, local)
    _settle()
    assert win.windowed_pages() == ["orders"]
    holder = win._windows["orders"]                                    # noqa: SLF001
    assert holder.pos() == tear_off_position(target, holder.size(), eye_geometry.live_screens())
    assert win.current_page_key() == "home"
    # 主格当前 → 单独窗口：不调；首页（落脚页）进门
    assert ("orders", "enter", None) not in calls and ("orders", "leave") not in calls
    assert win._pages["orders"].window() is holder                     # noqa: SLF001


def test_two_pages_torn_off_are_the_same_singletons_in_two_windows(win) -> None:
    """「客户端多开」= 同一个进程里拖出单独的窗口：页面仍是单例、状态共享，不起第二个进程。"""
    _open(win, "home", "orders", "format")
    orders, fmt = win._pages["orders"], win._pages["format"]           # noqa: SLF001
    ps.drop_tab(win, "orders", _outside_point(win))
    ps.drop_tab(win, "format", _outside_point(win) + QPoint(40, 40))
    _settle()
    assert win.windowed_pages() == ["format", "orders"]
    assert win._windows["orders"].page is orders and win._windows["format"].page is fmt   # noqa: SLF001
    assert win._stack.indexOf(orders) < 0 and win._stack.indexOf(fmt) < 0   # noqa: SLF001


# ---------------------------------------------------------------- 3b. 从单独窗口那一枚签拖回来

def _torn(win, key: str):
    win.open_in_window(key)
    _settle()
    holder = win._windows[key]                                         # noqa: SLF001
    # 挪开：别压在主窗口的页签条与工作区上（离屏时新窗缺省摆在左上角）
    holder.move(win.frameGeometry().right() + 200, 50)
    _settle()
    return holder


def test_the_window_tab_dragged_onto_the_main_strip_docks_back_in_front(win) -> None:
    _open(win, "home", "orders")
    holder = _torn(win, "format")
    calls = _record(win, "home", "orders", "format")
    strip = holder.tab_strip()
    assert strip.keys() == ["format"]
    target = _strip_point(_strip(win), 0)
    _drag(holder, strip, "format", target)
    assert win.windowed_pages() == []
    assert win.current_page_key() == "format", "拖回页签条：回主格当前"
    assert ps.open_tabs(win)[0] == "format", "插在松手的那个缝上"
    assert calls == [("orders", "leave")], calls                      # 单独窗口 → 主格当前：不调
    assert win._stack.indexOf(win._pages["format"]) >= 0               # noqa: SLF001


def test_the_window_tab_dropped_on_the_empty_title_band_docks_back_at_the_end(win) -> None:
    """用户要的那条回路：单独窗口那枚签拖回主窗口标题栏——松在签后面那段空白上也收回来，签排到最后。"""
    _open(win, "format", "home", "orders")
    holder = _torn(win, "format")
    assert ps.open_tabs(win) == ["home", "format", "orders"]
    _drag(holder, holder.tab_strip(), "format", _band_point(win))
    assert win.windowed_pages() == []
    assert win.current_page_key() == "format"
    assert ps.open_tabs(win) == ["home", "orders", "format"]
    assert win._stack.indexOf(win._pages["format"]) >= 0               # noqa: SLF001


def test_the_window_tab_dragged_onto_a_half_docks_into_that_pane(win) -> None:
    _open(win, "orders", "home")
    holder = _torn(win, "format")
    calls = _record(win, "home", "orders", "format")
    _drag(holder, holder.tab_strip(), "format", _half_point(win, "left"))
    assert win.windowed_pages() == [] and win.split_page_key() == "format"
    assert win.split_side() == "left" and win.visible_page_keys() == ["format", "home"]
    assert calls == [], calls                                          # 单独窗口 → 副格：不调


def test_the_window_tab_dragged_elsewhere_moves_that_window(win, monkeypatch) -> None:
    from activity import split_controller

    # 离屏平台只有一块 800x600 的屏，这扇窗本来就摆在屏外（挪完会被钳回那块屏）：给一块够大的屏
    monkeypatch.setattr(split_controller.eye_geometry, "live_screens",
                        lambda: [("big", QRect(-100, -100, 6000, 3000))])
    _open(win, "home", "orders")
    holder = _torn(win, "format")
    before = holder.pos()
    btn = holder.tab_strip().tab_button("format")
    start = btn.mapToGlobal(QPoint(max(2, btn.width() // 4), btn.height() // 2))
    target = start + QPoint(150, 120)
    _drag(holder, holder.tab_strip(), "format", target)
    assert win.windowed_pages() == ["format"], "拖到别处不收回，窗就停在松手的地方"
    moved = holder.pos() - before
    # 挪了多远 = 从**按下的那一点**到松手那一点（2026-09-28 第三波：不再落后一个起拖距离）
    assert moved == QPoint(150, 120), moved


def test_the_window_tab_close_mark_hands_the_page_back(win) -> None:
    holder = _torn(win, "format")
    holder.tab_strip().close_requested.emit("format")
    _settle()
    assert win.windowed_pages() == []
    assert win._stack.indexOf(win._pages["format"]) >= 0               # noqa: SLF001


def _gone(widget) -> bool:
    """这扇窗的 C++ 那一半已经收掉了（deleteLater 办完了）。"""
    try:
        widget.isHidden()
    except RuntimeError:
        return True
    return False


def test_a_window_that_handed_its_page_back_is_disposed_not_left_to_the_gc(win) -> None:
    """交还页面之后那扇窗交给 Qt 收掉（摘掉窗框的过滤器再 deleteLater），两条路都是：关窗、拖回主窗口
    （2026-09-28 复核：原先关窗那条只交还不收，PageWindow 与窗框互相攥着留给垃圾回收，回收那一刻窗框的
    过滤器读到一个清空了的对象）。"""
    from PySide6.QtCore import QEvent

    holder = _torn(win, "format")
    holder.close()
    _settle()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert _gone(holder) and win.windowed_pages() == []
    assert win._stack.indexOf(win._pages["format"]) >= 0               # noqa: SLF001
    holder = _torn(win, "format")
    _drag(holder, holder.tab_strip(), "format", _strip_point(_strip(win), 0))
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert _gone(holder) and win.windowed_pages() == []
    assert win._pages["format"].window() is win                        # noqa: SLF001


# ---------------------------------------------------------------- 3c. 工作区三段：左 35% / 中 30% / 右 35%

def test_band_of_cuts_the_work_area_35_30_35() -> None:
    from activity.split_controller import SIDE_BAND, band_of

    assert SIDE_BAND == 0.35
    rect = QRect(100, 0, 1000, 500)
    assert band_of(rect, 100) == "left" and band_of(rect, 449) == "left"
    assert band_of(rect, 450) == "middle" and band_of(rect, 600) == "middle" and band_of(rect, 749) == "middle"
    assert band_of(rect, 750) == "right" and band_of(rect, 1099) == "right"
    assert band_of(QRect(), 5) == ""


def test_the_middle_of_the_work_area_tears_off_even_where_no_split_fits(win) -> None:
    """主窗口最大化、只有一块屏时「拖到窗口外」够不着：工作区中间那一段就是开到单独窗口的路
    （2026-09-28 第三波）。放不下分屏（只有一签 / 窗口太窄 / AI 栏开着 / 明言AI 占满）时左右两段落不下，
    中间照旧落得下。"""
    assert ps.tab_drop_zone(win, "home", _middle_point(win)) == ("window", -1, True), "只有一签也拖得出去"
    _open(win, "home", "orders")
    assert ps.tab_drop_zone(win, "orders", _middle_point(win)) == ("window", -1, True)
    win.resize(1280, 900)
    _settle()
    assert not ps.tab_drop_zone(win, "orders", _half_point(win, "left")).allowed
    assert ps.tab_drop_zone(win, "orders", _middle_point(win)) == ("window", -1, True)
    win.resize(1440, 900)
    _settle()
    win.open_ai_panel(focus=False)
    _settle()
    assert not ps.tab_drop_zone(win, "orders", _half_point(win, "right")).allowed
    assert ps.tab_drop_zone(win, "orders", _middle_point(win)) == ("window", -1, True)
    # AI 栏本身不是工作区
    chat = win._chat_holder                                            # noqa: SLF001
    assert ps.tab_drop_zone(win, "orders", chat.mapToGlobal(chat.rect().center())).kind == "none"
    win.hide_ai_panel()
    _settle()
    # 明言AI 占满工作区：明言AI 那一块就是工作区，照样分三段
    win.show_chat_page(focus=False)
    _settle()
    left = chat.mapToGlobal(QPoint(chat.width() // 10, chat.height() // 2))
    zone = ps.tab_drop_zone(win, "orders", left)
    assert zone.kind == "left" and not zone.allowed
    assert ps.tab_drop_zone(win, "orders", chat.mapToGlobal(chat.rect().center())) == ("window", -1, True)
    win.show_workspace()


def test_dragging_a_tab_to_the_middle_shows_a_window_outline_and_opens_it_where_released(win) -> None:
    from activity.split_controller import tear_off_position
    from ui.widgets import eye_geometry
    from ui.widgets.tab_drag import STYLE_HALF, STYLE_WINDOW, TabDragGhost

    _open(win, "home", "orders")
    calls = _record(win, "home", "orders")
    target = _middle_point(win)
    assert win.frameGeometry().contains(target), "一直在主窗口里面，没拖出窗外"
    _drag(win, _strip(win), "orders", target, release=False)
    ind = win._split_ctl.indicator                                     # noqa: SLF001
    assert ps.is_showing(ind) and ps.indicator_style(ind) == STYLE_WINDOW, "中间那一段：窗口轮廓"
    panes = win._panes                                                 # noqa: SLF001
    body = QRect(panes.mapTo(ind.parentWidget(), QPoint(0, 0)), panes.size())
    geo = ind.geometry()
    assert abs(geo.center().x() - body.center().x()) <= 1 and abs(geo.center().y() - body.center().y()) <= 1
    assert geo.width() <= body.width() * 0.3 and geo.height() < body.height(), "居中一扇小窗，不是半边"
    assert _cursor_shape() == Qt.CursorShape.ClosedHandCursor
    assert ps.thumbnail_shown(TabDragGhost.instance()), "拖到中间也是开窗，影子上带页面缩略图"
    # 挪到左段：换成半边的样子（两种一眼分得开）
    QTest.mouseMove(win.windowHandle(), win.mapFromGlobal(_half_point(win, "left")))
    _settle(1)
    assert ps.indicator_style(ind) == STYLE_HALF and ind.geometry().width() > geo.width()
    QTest.mouseMove(win.windowHandle(), win.mapFromGlobal(target))
    _settle(1)
    assert ps.indicator_style(ind) == STYLE_WINDOW
    _release(win, target)
    assert win.windowed_pages() == ["orders"]
    holder = win._windows["orders"]                                    # noqa: SLF001
    assert holder.pos() == tear_off_position(target, holder.size(), eye_geometry.live_screens())
    assert win.current_page_key() == "home" and not win.is_split()
    assert not ps.is_showing(ind) and _cursor_shape() is None
    assert ("orders", "enter", None) not in calls and ("orders", "leave") not in calls


def test_where_no_split_fits_the_sides_refuse_and_the_middle_still_tears_off(win) -> None:
    from ui.widgets.tab_drag import STYLE_WINDOW

    _open(win, "home", "orders")
    win.resize(1280, 900)
    _settle()
    _drag(win, _strip(win), "orders", _half_point(win, "left"), release=False)
    ind = win._split_ctl.indicator                                     # noqa: SLF001
    assert _cursor_shape() == Qt.CursorShape.ForbiddenCursor and not ps.is_showing(ind)
    target = _middle_point(win)
    QTest.mouseMove(win.windowHandle(), win.mapFromGlobal(target))
    _settle(1)
    assert _cursor_shape() == Qt.CursorShape.ClosedHandCursor
    assert ps.is_showing(ind) and ps.indicator_style(ind) == STYLE_WINDOW
    _release(win, target)
    assert win.windowed_pages() == ["orders"] and not win.is_split()


def test_where_no_split_fits_a_torn_off_window_over_a_side_just_moves_there(win, monkeypatch) -> None:
    """放不下分屏时，单独窗口那一枚签拖到左右两段上：同拖到别处——那扇窗跟着走、松手就停在那儿，
    光标照常是抓着的手、不淡、不摆落点（2026-09-28 复核：原先光标成了禁止，而窗照样跟过去停下，
    光标说的与窗做的对不上）。从主窗口那排拖，左右两段照旧落不下。"""
    _big_screen(monkeypatch)
    _open(win, "home", "orders")
    win.resize(1280, 900)
    _settle()
    holder = _torn(win, "format")
    target = _half_point(win, "left")
    ctl = win._split_ctl                                               # noqa: SLF001
    assert ctl.zone("format", target, "window") == ("outside", -1, True)
    assert not ps.tab_drop_zone(win, "orders", target).allowed, "主窗口那排：放不下照旧落不下"
    before = holder.pos()
    _drag(holder, holder.tab_strip(), "format", target, release=False)
    assert holder.pos() != before, "那扇窗跟着光标走过去了"
    assert _cursor_shape() == Qt.CursorShape.ClosedHandCursor, "窗已经跟过去：光标不换禁止"
    assert not ps.is_showing(ctl.indicator) and holder.windowOpacity() == 1.0
    moved_to = holder.pos()
    _release(holder, target)
    assert win.windowed_pages() == ["format"] and not win.is_split()
    assert holder.pos() == moved_to, "松手就停在那儿"
    assert _cursor_shape() is None


def test_a_page_already_in_a_window_dragged_to_the_middle_moves_that_window(win) -> None:
    from activity.split_controller import tear_off_position
    from ui.widgets import eye_geometry

    _open(win, "home", "orders")
    holder = _torn(win, "format")
    target = _middle_point(win)
    assert ps.drop_tab(win, "format", target) == "window"
    assert win.windowed_pages() == ["format"]
    assert holder.pos() == tear_off_position(target, holder.size(), eye_geometry.live_screens())


# ---------------------------------------------------------------- 3d. 单独窗口那一枚签：窗口实时跟着走

def _big_screen(monkeypatch) -> None:
    """离屏平台只有一块 800x600 的屏：给一块够大的，免得「钳上边」把位置钳走。"""
    from activity import split_controller

    monkeypatch.setattr(split_controller.eye_geometry, "live_screens",
                        lambda: [("big", QRect(-100, -100, 6000, 3000))])


def test_the_window_tab_moves_its_window_live_from_the_press_point(win, monkeypatch) -> None:
    from ui.widgets.tab_drag import TabDragGhost

    _big_screen(monkeypatch)
    _open(win, "home", "orders")
    holder = _torn(win, "format")
    before = holder.pos()
    strip = holder.tab_strip()
    btn = strip.tab_button("format")
    press_local = btn.mapTo(holder, QPoint(max(2, btn.width() // 4), btn.height() // 2))
    press = holder.mapToGlobal(press_local)
    handle = holder.windowHandle()
    QTest.mousePress(handle, _LEFT, _NOMOD, press_local)
    _settle(1)
    step = QPoint(0, QApplication.startDragDistance() + 30)
    QTest.mouseMove(handle, press_local + step)
    _settle(1)
    assert ps.dragging_key(strip) == "format" and strip.drag_press_global() == press
    assert holder.pos() == before + step, "拖起来那一下就跟上：原点是按下的那一点，不落后一个起拖距离"
    assert not ps.is_showing(TabDragGhost.instance()), "这一路不摆影子：窗口自己就是影子"
    far = press + QPoint(220, 90)
    QTest.mouseMove(handle, holder.mapFromGlobal(far))
    _settle(1)
    assert holder.pos() == before + QPoint(220, 90), "松手之前就已经在跟着走"
    assert holder.windowOpacity() == 1.0
    _release(holder, far)
    assert win.windowed_pages() == ["format"] and holder.pos() == before + QPoint(220, 90)
    assert _cursor_shape() is None


def test_over_a_side_the_window_fades_and_docks_although_it_covers_that_point(win, monkeypatch) -> None:
    """那扇窗跟着光标走、就在光标底下：判落点时把它自己的几何排除在外，停在左右两段 / 页签条上照样摆落点、
    松手收回；停在收得回去的地方时它淡下去（不淡正好盖住落点），挪开就还原。"""
    from activity.split_controller import DOCK_OPACITY
    from ui.widgets.tab_drag import STYLE_HALF

    _big_screen(monkeypatch)
    _open(win, "orders", "home")
    holder = _torn(win, "format")
    target = _half_point(win, "left")
    _drag(holder, holder.tab_strip(), "format", target, release=False)
    assert holder.frameGeometry().contains(target), "那扇窗就在光标底下"
    ind = win._split_ctl.indicator                                     # noqa: SLF001
    assert ps.is_showing(ind) and ps.indicator_style(ind) == STYLE_HALF
    assert abs(holder.windowOpacity() - DOCK_OPACITY) < 0.02
    assert _cursor_shape() == Qt.CursorShape.ClosedHandCursor
    # 中间那一段：收不回去（松手窗就停在那儿），不淡、不摆轮廓（窗口自己就在那儿）
    mid = _middle_point(win)
    QTest.mouseMove(holder.windowHandle(), holder.mapFromGlobal(mid))
    _settle(1)
    assert not ps.is_showing(ind) and holder.windowOpacity() == 1.0
    assert _cursor_shape() == Qt.CursorShape.ClosedHandCursor
    # 页签条上：竖插入线、淡下去
    strip_pt = _strip_point(_strip(win), 0)
    QTest.mouseMove(holder.windowHandle(), holder.mapFromGlobal(strip_pt))
    _settle(1)
    assert ps.insert_marker_index(_strip(win)) == 0
    assert abs(holder.windowOpacity() - DOCK_OPACITY) < 0.02
    QTest.mouseMove(holder.windowHandle(), holder.mapFromGlobal(target))
    _settle(1)
    _release(holder, target)
    assert win.windowed_pages() == [] and win.split_page_key() == "format" and win.split_side() == "left"
    assert not ps.is_showing(ind) and _cursor_shape() is None


def test_escape_puts_the_dragged_window_back_where_it_was(win, monkeypatch) -> None:
    _big_screen(monkeypatch)
    _open(win, "home", "orders")
    holder = _torn(win, "format")
    before = holder.pos()
    _drag(holder, holder.tab_strip(), "format", _half_point(win, "left"), release=False)
    assert holder.pos() != before
    QTest.keyClick(holder.tab_strip().tab_button("format"), Qt.Key.Key_Escape)
    _settle()
    assert holder.pos() == before and holder.windowOpacity() == 1.0
    assert not ps.is_showing(win._split_ctl.indicator)                  # noqa: SLF001
    # 左键还按着：之后的松手吞掉，不收回、不算点了一下
    _release(holder, _half_point(win, "left"))
    assert win.windowed_pages() == ["format"] and not win.is_split()


def test_a_maximized_window_stays_put_while_dragged_but_still_docks(win) -> None:
    _open(win, "home", "orders")
    holder = _torn(win, "format")
    holder.showMaximized()
    _settle()
    assert holder.isMaximized()
    before = holder.pos()
    target = _strip_point(_strip(win), 0)
    _drag(holder, holder.tab_strip(), "format", target, release=False)
    assert holder.pos() == before, "最大化着的窗挪不得"
    _release(holder, target)
    assert win.windowed_pages() == [] and win.current_page_key() == "format"


# ---------------------------------------------------------------- 4. 进门 / 离开那张表

def test_the_enter_leave_table(win) -> None:
    _open(win, "home", "orders", "format", "check")                   # 主格 check
    calls = _record(win, "home", "orders", "format", "check")

    win.split_with("orders", "right")                                  # 栈里藏着 → 副格
    assert calls == [("orders", "enter", None)]
    calls.clear()
    win.split_with("check", "right")                                   # 主格当前 ↔ 副格（对调）
    assert win.current_page_key() == "orders" and win.split_page_key() == "check"
    assert calls == []
    win.split_with("format", "right")                                  # 副格那页 → 栈里藏着，藏着的 → 副格
    assert calls == [("check", "leave"), ("format", "enter", None)], calls
    calls.clear()
    win.unsplit("split")                                               # 副格 → 主格当前；主格 → 藏着
    assert win.current_page_key() == "format"
    assert calls == [("orders", "leave")], calls
    calls.clear()
    win.split_with("home", "left")
    calls.clear()
    win.unsplit("primary")                                             # 副格 → 栈里藏着
    assert calls == [("home", "leave")], calls


# ---------------------------------------------------------------- 5. 活动格与跳页

def test_clicking_a_pane_tab_only_moves_the_active_pane(win) -> None:
    _open(win, "orders", "home")
    win.split_with("orders", "right")
    calls = _record(win, "home", "orders")
    strip = _strip(win)
    QTest.mouseClick(strip.tab_button("home"), _LEFT)
    _settle()
    assert win.active_page_key() == "home" and strip.current() == "home"
    QTest.mouseClick(strip.tab_button("orders"), _LEFT)
    _settle()
    assert win.active_page_key() == "orders" and strip.current() == "orders"
    assert calls == [], "点两格里的签只换活动格，不再进一次门"
    assert win.current_page_key() == "home"


def test_focus_landing_in_a_pane_makes_it_active(win) -> None:
    _open(win, "orders", "home")
    win.split_with("orders", "right")
    win.activateWindow()
    _settle()
    ctl = win._split_ctl                                               # noqa: SLF001
    ctl.activate("primary")
    home_edit = win._pages["home"].findChild(QLineEdit)                # noqa: SLF001
    orders_edit = win._pages["orders"].findChild(QLineEdit)            # noqa: SLF001
    assert orders_edit is not None and home_edit is not None
    # 焦点真落进去的时候信号会来；离屏平台不一定给焦点，那就直接喂同一个信号的参数
    orders_edit.setFocus()
    _settle()
    if win.active_page_key() != "orders":
        ctl._on_focus_changed(None, orders_edit)                       # noqa: SLF001
    assert win.active_page_key() == "orders"
    ctl._on_focus_changed(orders_edit, home_edit)                      # noqa: SLF001
    assert win.active_page_key() == "home"


def test_sidebar_and_ai_navigation_land_in_the_main_pane(win) -> None:
    _open(win, "orders", "home")
    win.split_with("orders", "right")
    assert win.active_page_key() == "orders"
    win._on_nav("kb")                                                  # noqa: SLF001
    _settle()
    assert win.current_page_key() == "dict" and win.split_page_key() == "orders"
    assert win.active_page_key() == "dict", "侧栏跳页落主格、主格成活动格"
    win._go_keep_chat("format")                                        # noqa: SLF001
    _settle()
    assert win.current_page_key() == "format"


def test_going_to_the_split_page_focuses_its_pane_and_enters_only_with_params(win) -> None:
    _open(win, "orders", "home")
    win.split_with("orders", "right")
    win._split_ctl.activate("primary")                                 # noqa: SLF001
    calls = _record(win, "orders")
    win._go("orders")                                                  # noqa: SLF001
    assert win.active_page_key() == "orders" and win.split_page_key() == "orders"
    assert calls == []
    win._go("orders", {"focus": "x"})                                  # noqa: SLF001
    assert calls == [("orders", "enter", {"focus": "x"})]


def test_back_skips_the_split_page_and_is_a_no_op_while_the_split_pane_is_active(win) -> None:
    _open(win, "home", "orders", "format")
    win.split_with("orders", "right")                                  # 历史 [home, orders]
    assert win.active_page_key() == "orders"
    before = list(win._history)                                        # noqa: SLF001
    win._on_back()                                                     # noqa: SLF001
    assert win.current_page_key() == "format" and win._history == before, "副格活着：历史不动"  # noqa: SLF001
    assert not win._back_fab.isEnabled()                               # noqa: SLF001
    win._split_ctl.activate("primary")                                 # noqa: SLF001
    assert win._back_fab.isEnabled()                                   # noqa: SLF001
    win._on_back()                                                     # noqa: SLF001
    assert win.current_page_key() == "home", "返回跳过副格那一页"
    assert win.split_page_key() == "orders"


def test_ctrl_w_closes_the_active_tab(win) -> None:
    _open(win, "orders", "home")
    win.split_with("orders", "right")
    calls = _record(win, "home", "orders")
    win._close_current_tab()                                           # noqa: SLF001
    assert "orders" not in ps.open_tabs(win) and not win.is_split()
    assert win.current_page_key() == "home"
    assert calls == [("orders", "leave")], calls


def test_ctrl_tab_moves_between_the_two_panes_without_reentering(win) -> None:
    _open(win, "home", "orders")
    win.split_with("orders", "right")
    calls = _record(win, "home", "orders")
    win._cycle_tab_forward()                                           # noqa: SLF001
    assert win.active_page_key() == "home" and calls == []
    win._cycle_tab_forward()                                           # noqa: SLF001
    assert win.active_page_key() == "orders" and calls == []


# ---------------------------------------------------------------- 6. 关签

def test_closing_the_split_tab_unsplits(win) -> None:
    _open(win, "orders", "home")
    win.split_with("orders", "right")
    calls = _record(win, "home", "orders")
    win.close_tab("orders")
    assert not win.is_split() and win.current_page_key() == "home"
    assert "orders" not in ps.open_tabs(win)
    assert calls == [("orders", "leave")], calls
    assert win.minimumWidth() == _base_min(win)


def test_closing_the_main_tab_while_split_brings_the_split_page_forward(win) -> None:
    _open(win, "format", "orders", "home")
    win.split_with("orders", "right")
    calls = _record(win, "home", "orders", "format")
    win.close_tab("home")
    assert not win.is_split()
    assert win.current_page_key() == "orders", "副格那一页升上来，不去落邻居"
    assert calls == [("home", "leave")], calls
    assert "home" not in [k for k, _p in win._history]                 # noqa: SLF001


# ---------------------------------------------------------------- 7. 分屏时开到单独的窗口

def test_opening_the_split_page_in_a_window_keeps_the_main_page(win) -> None:
    _open(win, "orders", "home")
    win.split_with("orders", "right")
    calls = _record(win, "home", "orders")
    win.open_in_window("orders")
    _settle()
    assert win.windowed_pages() == ["orders"] and not win.is_split()
    assert win.current_page_key() == "home"
    assert calls == [], "两页一直露着：谁都不再进一次门"
    assert win.minimumWidth() == _base_min(win)


def test_opening_the_main_page_in_a_window_while_split_promotes_the_other(win) -> None:
    _open(win, "orders", "home")
    win.split_with("orders", "right")
    calls = _record(win, "home", "orders")
    win.open_in_window("home")
    _settle()
    assert win.windowed_pages() == ["home"] and not win.is_split()
    assert win.current_page_key() == "orders"
    assert calls == []


def test_the_header_window_button_opens_the_active_pane(win) -> None:
    _open(win, "orders", "home")
    win.split_with("orders", "right")
    win._open_current_in_window()                                      # noqa: SLF001
    _settle()
    assert win.windowed_pages() == ["orders"]


# ---------------------------------------------------------------- 8. AI 栏与窗口下限

def test_opening_the_ai_panel_unsplits_keeping_the_active_page(win) -> None:
    _open(win, "home", "orders")
    win.split_with("home", "left")                                     # 活动格 = 首页（副格）
    calls = _record(win, "home", "orders")
    assert win.minimumWidth() == _split_min(win)
    win.open_ai_panel(focus=False)
    _settle()
    assert not win.is_split()
    assert win.current_page_key() == "home", "留下人此刻在用的那一格"
    assert calls == [("orders", "leave")], calls
    assert win._split.count() == 2                                     # noqa: SLF001
    assert abs(ps.work_width(win) - win.chat_width()) <= 8, (ps.work_width(win), win.chat_width())
    assert win.minimumWidth() == _base_min(win)
    win.hide_ai_panel()
    _settle()
    assert not win.is_split(), "不自动恢复"


def test_the_chat_page_leaves_the_split_alone(win) -> None:
    _open(win, "orders", "home")
    win.split_with("orders", "right")
    win.show_chat_page(focus=False)
    _settle()
    assert win.is_split() and win.visible_page_keys() == []
    win.show_workspace()
    _settle()
    assert win.visible_page_keys() == ["home", "orders"]


def _panes_hold(win) -> bool:
    """两格各不小于 600、也不互相压住。只看 `width()` 不够：总宽不够时 Qt 让两格各守着自己的 600、
    叠在一起摆（`sizes()` 那边才是被挤掉的数，复核实测 [440, 440] 而两格的 width() 仍是 600）。"""
    panes = win._panes                                                 # noqa: SLF001
    left, right = panes.widget(0), panes.widget(1)
    return (min(panes.sizes()) >= 600 and left.width() >= 600 and right.width() >= 600
            and left.geometry().right() < right.geometry().left())


def test_on_a_wide_window_the_ai_panel_keeps_the_split_and_the_minimum_counts_it(win) -> None:
    """宽窗口上开 AI 栏分屏留着（两格仍放得下）：下限要把 AI 栏算进去，缩到下限两格仍各 600、AI 栏仍 320
    （2026-09-28 复核：原先下限只算两格，缩到下限两格被挤成 440 / 440）。"""
    _open(win, "home", "orders")
    win.resize(2600, 900)
    _settle()
    assert win.split_with("home", "left")
    win.open_ai_panel(focus=False)
    _settle()
    assert win.is_split() and win.is_chat_open(), "两格还放得下，不取消"
    assert win.minimumWidth() == _split_min(win) and win.minimumWidth() <= win.width()
    win.resize(win.minimumWidth(), 900)
    _settle()
    assert win.is_split() and _panes_hold(win), win._panes.sizes()                    # noqa: SLF001
    assert win.chat_width() >= 320
    win.hide_ai_panel()
    _settle()
    assert win.is_split() and win.minimumWidth() == _split_min(win), "收起 AI 栏，下限退回只算两格"


def test_the_split_minimum_counts_the_1px_window_border(win) -> None:
    """Win10 / Win7 不最大化时窗框给 central 加 1px 窗边（离屏不画，这里手动加上）：分屏时的下限把它算进去，
    缩到下限两格仍各 600。"""
    _open(win, "home", "orders")
    assert win.split_with("home", "left")
    before = win.minimumWidth()
    central = win.centralWidget()
    central.setContentsMargins(1, 1, 1, 1)
    try:
        win._sync_min_width()                                          # noqa: SLF001 - 窗框换窗边后外壳会调它
        assert win.minimumWidth() == before + 2
        win.resize(win.minimumWidth(), 900)
        _settle()
        assert _panes_hold(win), win._panes.sizes()                    # noqa: SLF001
    finally:
        central.setContentsMargins(0, 0, 0, 0)


@every_row("scale", [0.9, 1.0, 1.15, 1.3, 1.6])
def test_at_every_font_scale_splitting_never_widens_the_window(scale) -> None:
    """字号「小 / 大 / 特大」下：`can_put` 刚好放行的那个最窄的宽，分屏之后窗口一个像素都不变宽；
    缩到分屏时的下限，两格仍各 600（2026-09-28 复核：下限原先按字号放大、`can_put` 不放大，
    1.15 时 1366 宽的窗口一分屏被撑到 1491；0.9 时缩到下限两格只剩 544）。"""
    from activity.main_window import MainWindow
    from bll.widgets import theme

    from ui.styles.loader import apply_app_styles

    theme.set_font_scale(scale)                                        # conftest 跑完会还原
    apply_app_styles(QApplication.instance(), sync_config=False)       # 照真程序上全局样式（见 `win` 夹具）
    w = MainWindow()
    try:
        w.resize(1440, 900)
        w.show()
        w._sidebar.set_timing(10_000_000, 0, 0)                          # noqa: SLF001
        w._sidebar.set_collapsed(True)                                     # noqa: SLF001
        _open(w, "home", "orders")
        ctl = w._split_ctl                                                 # noqa: SLF001
        overhead = w.width() - w._panes.width()                            # noqa: SLF001
        narrowest = max(w.minimumWidth(), overhead + ctl.need())
        w.resize(narrowest, 900)
        _settle()
        assert w.width() == narrowest and ctl.can_put("home", "left"), (scale, w._panes.width(), ctl.need())   # noqa: SLF001
        if narrowest - 1 >= w.minimumWidth():
            w.resize(narrowest - 1, 900)
            _settle()
            assert not ctl.can_put("home", "left"), scale
            w.resize(narrowest, 900)
            _settle()
        assert w.split_with("home", "left")
        _settle()
        assert w.width() == narrowest, (scale, narrowest, w.width(), w.minimumWidth())
        assert w.minimumWidth() <= w.width()
        w.resize(w.minimumWidth(), 900)
        _settle()
        assert w.is_split() and _panes_hold(w), (scale, w._panes.sizes())                # noqa: SLF001
    finally:
        w.close()
        _settle()


# ---------------------------------------------------------------- 9. 眼睛

def test_the_eye_does_not_borrow_the_split_page(win) -> None:
    _open(win, "check", "home")
    win.split_with("check", "right")
    win._eye_ctl.on_bubble_picked("check")                             # noqa: SLF001
    assert win._dock.current_key() == "", "副格那一页正摆在人眼前，不借"   # noqa: SLF001
    win._eye_ctl.on_bubble_picked("format")                            # noqa: SLF001
    assert win._dock.current_key() == "format"                         # noqa: SLF001
    win._dock.close_dock()                                             # noqa: SLF001


def test_restoring_the_window_hands_the_split_page_back(win) -> None:
    _open(win, "check", "home")
    win.split_with("check", "right")
    win.showMinimized()
    _settle()
    win._eye_ctl.on_bubble_picked("check")                             # noqa: SLF001
    assert win._dock.current_key() == "check"                          # noqa: SLF001
    win.showNormal()
    _settle()
    assert win._dock.current_key() == "", "主窗口回来了，副格那一页该还回去"   # noqa: SLF001


# ---------------------------------------------------------------- 10. 页签右键菜单

def test_the_tab_menu_has_five_named_items_and_greys_what_cannot_be_done(win) -> None:
    from activity.split_controller import (
        MENU_CLOSE,
        MENU_LEFT,
        MENU_RIGHT,
        MENU_UNSPLIT,
        MENU_WINDOW,
    )

    ctl = win._split_ctl                                               # noqa: SLF001
    names = [n for n, _ok, _fn in ctl.tab_menu_items("home")]
    assert names == [MENU_LEFT, MENU_RIGHT, MENU_UNSPLIT, MENU_WINDOW, MENU_CLOSE]
    assert names == ["在左边分屏", "在右边分屏", "取消分屏", "开到单独的窗口", "关掉这个页签"]
    ok = {n: o for n, o, _fn in ctl.tab_menu_items("home")}
    assert not ok[MENU_LEFT] and not ok[MENU_RIGHT], "只有一签：分屏那两项灰着"
    assert not ok[MENU_UNSPLIT] and ok[MENU_WINDOW]
    menu = ctl.build_tab_menu("home")
    assert [a.text() for a in menu.actions()] == names
    assert all(a.toolTip() in ("", a.text()) for a in menu.actions()), "灰着不说为什么"


def test_the_tab_menu_actions_do_what_they_say(win) -> None:
    _open(win, "orders", "home")
    ctl = win._split_ctl                                               # noqa: SLF001
    items = {n: fn for n, _ok, fn in ctl.tab_menu_items("orders")}
    items["在左边分屏"]()
    assert win.split_page_key() == "orders" and win.split_side() == "left"
    items = {n: (ok, fn) for n, ok, fn in ctl.tab_menu_items("orders")}
    assert items["取消分屏"][0] and not items["在左边分屏"][0]
    items["取消分屏"][1]()
    assert not win.is_split() and win.current_page_key() == "orders", "从副格那一签取消：留它在眼前"
    items = {n: fn for n, _ok, fn in ctl.tab_menu_items("home")}
    items["开到单独的窗口"]()
    _settle()
    assert win.windowed_pages() == ["home"]
    items = {n: (ok, fn) for n, ok, fn in ctl.tab_menu_items("home")}
    assert not items["开到单独的窗口"][0], "已经开在单独窗口里的，这一项灰着"
    items["在右边分屏"][1]()                                             # 单独窗口 → 右半（收回来）
    assert win.windowed_pages() == [] and win.split_page_key() == "home"
    {n: fn for n, _ok, fn in ctl.tab_menu_items("home")}["关掉这个页签"]()
    assert "home" not in ps.open_tabs(win) and not win.is_split()


def test_the_tab_menu_really_pops_up_and_is_in_the_selftest_list(win) -> None:
    import main

    def close_popup() -> None:
        w = QApplication.activePopupWidget()
        if w is not None:
            w.close()

    for ms in (60, 200, 500):
        QTimer.singleShot(ms, close_popup)
    win.show_tab_menu()                                                # 缺省从「首页」那一签弹
    labels = [label for label, _fn in main.selftest_menu_targets(win)]
    assert "页签右键" in labels


def test_right_clicking_a_tab_opens_the_menu(win, monkeypatch) -> None:
    ctl = win._split_ctl                                               # noqa: SLF001
    seen = []
    monkeypatch.setattr(ctl, "show_tab_menu",
                        lambda key, pos=None, source="main": seen.append((key, source)))
    # 信号已经接在 lambda 上（lambda 里按名字找 self.show_tab_menu），换掉方法就接得到
    _strip(win).context_requested.emit("home", QPoint(10, 10))
    holder = _torn(win, "format")
    holder.tab_strip().context_requested.emit("format", QPoint(10, 10))
    assert seen == [("home", "main"), ("format", "window")]


def test_closing_from_the_window_tab_menu_closes_that_window(win) -> None:
    """单独窗口那一枚签的「关掉这个页签」= 关掉那扇窗（页面回主窗口）；主窗口页签条上那一签关掉只去掉签。"""
    holder = _torn(win, "format")
    ctl = win._split_ctl                                               # noqa: SLF001
    dict((n, fn) for n, _ok, fn in ctl.tab_menu_items("format", "window"))["关掉这个页签"]()
    _settle()
    assert win.windowed_pages() == [] and "format" in ps.open_tabs(win)
    assert _gone(holder) or holder.isHidden()
    holder = _torn(win, "format")
    dict((n, fn) for n, _ok, fn in ctl.tab_menu_items("format"))["关掉这个页签"]()
    assert win.windowed_pages() == ["format"] and "format" not in ps.open_tabs(win)


# ---------------------------------------------------------------- 11. 拖出来的窗摆哪儿

def test_tear_off_position_follows_the_cursor_and_stays_on_that_screen() -> None:
    from activity.split_controller import fit_into, tear_off_position

    screens = [("A", QRect(0, 0, 1920, 1040)), ("B", QRect(-1280, 0, 1280, 1000))]
    size = QSize(900, 600)
    assert tear_off_position(QPoint(400, 300), size, screens, grab=(60, 18)) == QPoint(340, 282)
    # 右下角放不下：钳回这块屏
    assert tear_off_position(QPoint(1900, 1000), size, screens, grab=(60, 18)) == QPoint(1020, 440)
    # 左边那块副屏（负坐标）：钳在它自己的可用区里，不被拽回主屏
    assert tear_off_position(QPoint(-50, 5), size, screens, grab=(60, 18)) == QPoint(-900, 0)
    # 没有屏幕信息就不钳
    assert tear_off_position(QPoint(5, 5), size, [], grab=(60, 18)) == QPoint(-55, -13)
    assert fit_into(QSize(3000, 2000), QPoint(10, 10), screens, grab=(60, 18)) == QSize(1920, 1040)
    assert fit_into(QSize(800, 500), QPoint(-1000, 10), screens, grab=(60, 18)) == QSize(800, 500)
    # 主窗口最大化、拖到工作区正中松手（2026-09-28 第三波）：照主窗口的大小开出来几乎占满整块屏、只能钉在
    # 左上角，离松手那一点老远——收到「光标落在签上时右边、下边放得下」那么大，签就在松手那一点上
    at = QPoint(960, 520)
    size = fit_into(QSize(1800, 960), at, screens, grab=(60, 18))
    assert size == QSize(1020, 538)
    assert tear_off_position(at, size, screens, grab=(60, 18)) == QPoint(900, 502)
    # 贴着屏边松手：不收到那块屏的一半以下（宁可往回挪一点，也不开出一扇窄条）
    assert fit_into(QSize(1800, 960), QPoint(1900, 1030), screens, grab=(60, 18)) == QSize(960, 520)
    assert fit_into(QSize(800, 500), QPoint(-10, 10), screens, grab=(60, 18)) == QSize(640, 500)


def test_the_split_controller_writes_no_text_to_the_screen() -> None:
    """落不下只用禁止光标与不摆落点表示，不写任何字（铁律 12）：拖的那几条路上一句 notice / set_status 都没有。"""
    src = (ROOT / "activity" / "split_controller.py").read_text(encoding="utf-8")
    body = src[src.index("class SplitController"):]
    for banned in ("notice(", "set_status(", "setToolTip(", "setText(", "QMessageBox"):
        assert banned not in body, banned
