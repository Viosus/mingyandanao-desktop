"""内容区顶上那排浏览器式页签（离屏，2026-09-27）。

用户：「现在没有浏览器式的标签页系统，加一个」，拍板**一页一签**——页面仍是单例（`MainWindow._pages`
每种一份控件），开过的页各得一签，点一下切过去、能关；页面状态天然保得住；明言AI 不进这排。

锁的事（`ui/widgets/tab_strip.py` + `activity/main_window.py` 的 `_open_tabs` / `close_tab` / `_sync_tabs`）：
1. 开过的页按先后登记成签、再切回去不重复；启动只有首页那一签；`_go("chat")` 不加签；
2. 点签（`QTest.mouseClick` 真点按钮）= `_go`：切栈、压历史；
3. 关当前那一签落到右邻、没有右邻落左邻；关最后一签（不是首页的）重开首页；关掉的页从历史里剔掉，
   返回不落到它上面；**首页是最后一签时不关**、说清为什么（关了下一拍又重开，一句假话加一趟白跑）；
4. 切走再切回来页面状态还在（一页一签、页面单例）；
5. 开在单独窗口里的页签只换样子（state="window"），点它抬那扇窗；关它的签，窗不动；
   从没切到过的页直接开进窗里（侧栏右键）也得有一签；
6. Ctrl+W / Ctrl+Tab / Ctrl+Shift+Tab（往回那条登记的是 "Ctrl+Shift+Tab"，不是 Backtab——后者从真键盘上
   永远敲不出来）；轮签跳过开在窗里的、其余全在窗里就说一声；焦点在页内 QTabWidget 里时把键让给它；
7. 铁律 5：签上不写字（accessibleName / tooltip 是纯文字），关闭标是画的、绝不是「×」字符；
   悬停只说名字（2026-09-28 铁律 12）：关闭标上说「关闭」、别处说标题（QHelpEvent 按位置分）——
   原先「关掉「X」页签（中键也可以）」「切到「X」」是用法说明，删了；开在单独窗口里那一签也只是标题
   （那件事由签上画出来的小标说）；
8. 窗口最窄时签开满（2026-09-28 起这一条在自绘标题栏里，八签已经放得下，开到十三签），这排仍在
   两颗图标键之间（滚，不把窗口顶宽），后面拖窗的空白与三颗窗口键一格不让，当前那一签整个露着；
   被裁掉的那一侧贴一块画出来的折线箭头（铺标题栏的外壳灰），点它滚一签，都放得下时一块都没有。
9. 按住页签拖（2026-09-28）的手势、影子与落点在 `tests/test_tab_drag_offscreen.py`；这里只管
   「加了拖之后点签、关闭标、中键关照旧」（上面那几条原样跑）。

窗口 show 出来（点按钮、量宽度都要真几何），窗口宽 1440（同 `test_shell_layout_offscreen.py`）。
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
from PySide6.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PySide6.QtGui import QHelpEvent, QKeySequence  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QAbstractButton, QApplication, QToolTip  # noqa: E402
from tests import probes_shell as ps  # noqa: E402

from ui.widgets import window_chrome  # noqa: E402
_app = QApplication.instance() or QApplication([])

#: 同 tests/test_plain_text_ui.py 那份射程：emoji、箭头、带圈数字、制表符、几何图形、杂项符号
_PICTOGRAPHS = ((0x1F000, 0x1FAFF), (0x2190, 0x21FF), (0x2460, 0x24FF),
                (0x2500, 0x257F), (0x25A0, 0x25FF), (0x2600, 0x27BF))


@pytest.fixture
def win():
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _app.processEvents()
    yield w
    w.close()


def _strip(win):
    return win._content_header.tab_strip()  # noqa: SLF001


def _click(btn, button=Qt.MouseButton.LeftButton, pos=None) -> None:
    """真点一颗签：缺省点在左边四分之一处（避开右边的关闭标）。"""
    _app.processEvents()
    if pos is None:
        pos = QPoint(max(2, btn.width() // 4), btn.height() // 2)
    QTest.mouseClick(btn, button, Qt.KeyboardModifier.NoModifier, pos)
    _app.processEvents()


def _click_tab(win, key: str) -> None:
    btn = _strip(win).tab_button(key)
    assert btn is not None, f"没有 {key!r} 那一签"
    _click(btn)


def _history_keys(win) -> list:
    return [k for k, _ in win._history]  # noqa: SLF001


def _standalone(width: int = 600):
    from ui.widgets.tab_strip import TabStrip

    strip = TabStrip()
    strip.resize(width, strip.height())
    strip.show()
    _app.processEvents()
    return strip


# ---------------------------------------------------------------- 登记

def test_the_session_starts_with_only_the_start_page_tab(win) -> None:
    assert win._start_page == "home"  # noqa: SLF001
    assert ps.open_tabs(win) == ["home"]
    assert _strip(win).keys() == ["home"]
    assert _strip(win).current() == "home"


def test_opening_pages_registers_tabs_in_order_without_duplicates(win) -> None:
    for key in ("orders", "check", "orders", "dict"):
        win._go(key)  # noqa: SLF001
    assert ps.open_tabs(win) == ["home", "orders", "check", "dict"]
    strip = _strip(win)
    assert strip.keys() == ps.open_tabs(win)
    assert strip.current() == "dict"
    orders = strip.tab_button("orders")
    # 标题是 ui_actions.PAGE_TITLES 那份（回灌给模型的也是它）；悬停就是标题本身（铁律 12，不说「切到」）
    assert orders.accessibleName() == "资源"
    assert orders.toolTip() == "资源"
    assert strip.tab_button("dict").is_current() and not orders.is_current()


def test_go_chat_adds_no_tab(win) -> None:
    win._go("chat")  # noqa: SLF001
    assert win.is_chat_page()
    assert ps.open_tabs(win) == ["home"]
    assert _strip(win).keys() == ["home"]
    win._go("orders")  # noqa: SLF001
    assert ps.open_tabs(win) == ["home", "orders"]


# ---------------------------------------------------------------- 点签

def test_clicking_a_tab_switches_the_stack_and_records_history_like_go(win) -> None:
    win._go("orders")  # noqa: SLF001
    win._go("check")  # noqa: SLF001
    _click_tab(win, "home")
    assert win.current_page_key() == "home"
    assert _strip(win).current() == "home"
    # 同 _go：离开的那一页压进历史，返回键亮着、按一下回到它
    assert win._history[-1] == ("check", None)  # noqa: SLF001
    assert win._back_fab.isEnabled()  # noqa: SLF001
    assert win.go_back() is True
    assert win.current_page_key() == "check"


def test_page_state_survives_a_tab_round_trip(win) -> None:
    # 原先拿常用功能（kb 页）的检索框验，2026-10-08 那一页删了，换成知识库归一词典那一格
    win._go("dict")  # noqa: SLF001
    kb = win._pages["dict"]  # noqa: SLF001
    kb._d_variant.setText("钢化中空")  # noqa: SLF001
    win._go("orders")  # noqa: SLF001
    _click_tab(win, "dict")
    assert win.current_page_key() == "dict"
    assert win._pages["dict"] is kb, "一页一签：切回来的是同一份控件，不是新建的"  # noqa: SLF001
    assert kb._d_variant.text() == "钢化中空"  # noqa: SLF001


# ---------------------------------------------------------------- 关签

def test_closing_the_current_tab_goes_to_the_right_neighbour_else_left(win) -> None:
    for key in ("orders", "check", "dict", "orders"):
        win._go(key)  # noqa: SLF001
    said = win.close_tab("orders")
    assert "资源" in said
    assert win.current_page_key() == "check", "关当前那一签先落右邻"
    assert ps.open_tabs(win) == ["home", "check", "dict"]
    assert _strip(win).keys() == ["home", "check", "dict"]
    assert _strip(win).current() == "check"
    win.close_tab("check")
    assert win.current_page_key() == "dict"
    win.close_tab("dict")
    assert win.current_page_key() == "home", "没有右邻就落左邻"
    assert ps.open_tabs(win) == ["home"]


def test_closing_a_tab_that_is_not_in_front_keeps_the_page_in_front(win) -> None:
    win._go("orders")  # noqa: SLF001
    win._go("check")  # noqa: SLF001
    said = win.close_tab("home")
    assert "首页" in said
    assert win.current_page_key() == "check"
    assert ps.open_tabs(win) == ["orders", "check"]
    assert win.close_tab("home") == "没有这个页签"


def test_clicking_the_close_mark_closes_that_tab_and_the_footer_says_so(win) -> None:
    win._go("orders")  # noqa: SLF001
    win._go("check")  # noqa: SLF001
    btn = _strip(win).tab_button("orders")
    _click(btn, pos=btn.close_rect().center())
    assert ps.open_tabs(win) == ["home", "check"]
    assert win.current_page_key() == "check", "点关闭标不会先把那一签「点亮」"
    assert "资源" in win._footer._alarm_text.text()  # noqa: SLF001


def test_the_last_home_tab_is_not_closed_and_the_reason_is_said(win) -> None:
    """首页是最后一签：关了下一拍就得重开，「已关掉」是假话——所以不关、说清为什么、什么都不动。
    其余的签全开在单独窗口里时同理（主窗口里没有别的可落）。Ctrl+W 走的是同一句。"""
    assert ps.open_tabs(win) == ["home"]
    said = win.close_tab("home")
    assert said == "首页是最后一个页签，不关"
    assert ps.open_tabs(win) == ["home"] and win.current_page_key() == "home"
    assert _strip(win).keys() == ["home"] and _strip(win).current() == "home"
    assert _history_keys(win) == [], "没有那趟「关了又重开」留下的历史"
    win._tab_close_shortcut.activated.emit()  # noqa: SLF001
    assert "首页是最后一个页签" in win._footer._alarm_text.text()  # noqa: SLF001
    # 其余签全在窗里：首页照样留着
    win._go("orders")  # noqa: SLF001
    win.open_in_window("orders")
    assert win.current_page_key() == "home" and ps.open_tabs(win) == ["home", "orders"]
    said = win.close_tab("home")
    assert "首页留着不关" in said and "单独的窗口" in said
    assert ps.open_tabs(win) == ["home", "orders"] and win.current_page_key() == "home"
    win._windows["orders"].close()  # noqa: SLF001
    _app.processEvents()


def test_closing_the_last_tab_reopens_home(win) -> None:
    win._go("orders")  # noqa: SLF001
    win.close_tab("home")
    assert ps.open_tabs(win) == ["orders"]
    win.close_tab("orders")
    assert ps.open_tabs(win) == ["home"]
    assert win.current_page_key() == "home"
    assert _strip(win).keys() == ["home"] and _strip(win).current() == "home"
    assert "orders" not in _history_keys(win)


def test_a_closed_tab_is_dropped_from_history_so_back_never_lands_on_it(win) -> None:
    for key in ("orders", "check", "dict"):
        win._go(key)  # noqa: SLF001
    assert _history_keys(win) == ["home", "orders", "check"]
    win.close_tab("orders")
    assert "orders" not in _history_keys(win)
    assert win.go_back() is True and win.current_page_key() == "check"
    assert win.go_back() is True and win.current_page_key() == "home"
    assert win.go_back() is False


# ---------------------------------------------------------------- 开在单独窗口里的签

def test_a_windowed_page_keeps_its_tab_in_window_state_and_clicking_it_raises_the_window(win) -> None:
    win._go("orders")  # noqa: SLF001
    win.open_in_window("orders")
    assert win.current_page_key() == "home", "主窗口落回首页"
    assert "orders" in ps.open_tabs(win), "名单不动，签只换样子"
    strip = _strip(win)
    btn = strip.tab_button("orders")
    assert btn.state() == "window"
    assert btn.toolTip() == "资源", "开在单独窗口里由签上的小标说，悬停只是标题（铁律 12）"
    raised = []
    win._raise_window = raised.append  # noqa: SLF001 - 盖掉那个 staticmethod，记下抬了哪扇窗
    _click_tab(win, "orders")
    assert raised == [win._windows["orders"]]  # noqa: SLF001
    assert win.current_page_key() == "home", "栈没动"
    assert strip.current() == "home"
    # 关掉那扇窗：页面回栈，签还在、小标收掉
    win._windows["orders"].close()  # noqa: SLF001
    _app.processEvents()
    assert "orders" not in win.windowed_pages()
    assert strip.tab_button("orders") is btn, "同一颗按钮，不重建"
    assert btn.state() == "" and btn.toolTip() == "资源"
    assert ps.open_tabs(win) == ["home", "orders"]


def test_closing_the_tab_of_a_windowed_page_leaves_the_window_alone(win) -> None:
    win._go("orders")  # noqa: SLF001
    win.open_in_window("orders")
    said = win.close_tab("orders")
    assert "那扇窗没动" in said
    assert "orders" in win.windowed_pages()
    assert "orders" not in ps.open_tabs(win)
    assert "orders" not in _strip(win).keys()
    win._windows["orders"].close()  # noqa: SLF001
    _app.processEvents()
    assert ps.open_tabs(win) == ["home"], "放回栈里也不自动补签"
    win._go("orders")  # noqa: SLF001
    assert ps.open_tabs(win) == ["home", "orders"], "再切到它才又有签"


# ---------------------------------------------------------------- 快捷键

def test_ctrl_w_closes_the_current_tab_and_says_so_when_there_is_nothing_to_close(win) -> None:
    assert win._tab_close_shortcut.key() == QKeySequence("Ctrl+W")  # noqa: SLF001
    win._go("orders")  # noqa: SLF001
    win._tab_close_shortcut.activated.emit()  # noqa: SLF001
    assert ps.open_tabs(win) == ["home"]
    assert win.current_page_key() == "home"
    assert "资源" in win._footer._alarm_text.text()  # noqa: SLF001
    win._go("chat")  # noqa: SLF001
    win._tab_close_shortcut.activated.emit()  # noqa: SLF001
    assert "没有可关的页签" in win._footer._alarm_text.text()  # noqa: SLF001
    assert ps.open_tabs(win) == ["home"]


def test_ctrl_tab_cycles_through_the_tabs_and_wraps(win) -> None:
    assert win._tab_next_shortcut.key() == QKeySequence("Ctrl+Tab")  # noqa: SLF001
    # 往回那条登记的必须是 "Ctrl+Shift+Tab"：真键盘上的 Shift+Tab 到 Qt 手里虽然是 Backtab，
    # Windows 的按键表给快捷键匹配的候选却是 Tab + 修饰键，登记成 Backtab 的快捷键永远敲不出来
    assert win._tab_prev_shortcut.key() == QKeySequence("Ctrl+Shift+Tab")  # noqa: SLF001
    assert win._tab_prev_shortcut.key() != QKeySequence("Ctrl+Shift+Backtab")  # noqa: SLF001
    win._tab_next_shortcut.activated.emit()  # noqa: SLF001
    assert "只开着一个页签" in win._footer._alarm_text.text()  # noqa: SLF001
    for key in ("orders", "check", "home"):
        win._go(key)  # noqa: SLF001
    nxt = win._tab_next_shortcut.activated  # noqa: SLF001
    prv = win._tab_prev_shortcut.activated  # noqa: SLF001
    nxt.emit()
    assert win.current_page_key() == "orders"
    nxt.emit()
    assert win.current_page_key() == "check"
    nxt.emit()
    assert win.current_page_key() == "home", "到头绕回去"
    prv.emit()
    assert win.current_page_key() == "check"
    assert _strip(win).current() == "check"


def test_ctrl_tab_skips_tabs_open_in_a_window_and_says_so_when_none_is_left(win) -> None:
    """键盘轮签是在主窗口里换页：开在单独窗口里的签跳过（同关签落邻居那条），主窗口纹丝不动的
    「切换」人只会当成键没反应。用鼠标点那一签照旧抬窗（上面那条用例锁着）。"""
    win._go("orders")  # noqa: SLF001
    win._go("check")  # noqa: SLF001
    win.open_in_window("orders")
    win._go("home")  # noqa: SLF001
    assert ps.open_tabs(win) == ["home", "orders", "check"]
    raised = []
    win._raise_window = raised.append  # noqa: SLF001
    nxt = win._tab_next_shortcut.activated  # noqa: SLF001
    prv = win._tab_prev_shortcut.activated  # noqa: SLF001
    nxt.emit()
    assert win.current_page_key() == "check", "从首页往后：跳过开在窗里的资源，落到核对"
    nxt.emit()
    assert win.current_page_key() == "home", "到头绕回首页"
    prv.emit()
    assert win.current_page_key() == "check"
    prv.emit()
    assert win.current_page_key() == "home", "往回也跳过资源"
    assert raised == [], "键盘轮签一次都不该去抬那扇窗"
    # 其余签全在窗里：说一声、停在原地
    win.close_tab("check")
    assert ps.open_tabs(win) == ["home", "orders"] and win.current_page_key() == "home"
    nxt.emit()
    assert win.current_page_key() == "home"
    assert "其余页签都开在单独的窗口里" in win._footer._alarm_text.text()  # noqa: SLF001
    win._windows["orders"].close()  # noqa: SLF001
    _app.processEvents()


def test_ctrl_tab_is_handed_to_the_inner_tab_widget_that_has_focus(win) -> None:
    """资源页进了「当前范围」之后那排 QTabWidget（文件 / 概况 / 更改记录）本来就认 Ctrl+Tab；
    焦点在它里面时壳层那颗快捷键把键让给它，不轮外面这排——原先壳层在 ShortcutOverride 那一步
    先吞掉按键，页内那排从此切不动。（2026-09-28 整理页随「读图纠错」删掉只剩一页、没有页内页签了，
    这条改拿资源页那排来测。）"""
    win._go("check")  # noqa: SLF001
    win._go("orders")  # noqa: SLF001
    orders = win._pages["orders"]  # noqa: SLF001
    orders.enter_scope_view()
    _app.processEvents()
    inner = orders._folder_tabs  # noqa: SLF001
    assert inner.count() > 1
    inner.setCurrentIndex(0)
    win.activateWindow()
    inner.setFocus()
    _app.processEvents()
    focus = QApplication.focusWidget()
    assert focus is not None and (focus is inner or inner.isAncestorOf(focus))
    win._tab_next_shortcut.activated.emit()  # noqa: SLF001
    assert win.current_page_key() == "orders", "外面这排没动"
    assert inner.currentIndex() == 1, "键交给了页内那排"
    win._tab_prev_shortcut.activated.emit()  # noqa: SLF001
    assert inner.currentIndex() == 0 and win.current_page_key() == "orders"
    # 焦点离开那排之后照旧轮外面的签：资源是最后一签，往后绕回首页
    assert ps.open_tabs(win) == ["home", "check", "orders"]
    orders.setFocus()
    inner.clearFocus()
    _app.processEvents()
    win._tab_next_shortcut.activated.emit()  # noqa: SLF001
    assert win.current_page_key() == "home"


# ---------------------------------------------------------------- 从没切到过的页直接开进窗里

def test_opening_a_never_visited_page_in_a_window_gives_it_a_tab(win) -> None:
    """侧栏右键「开到单独的窗口」开的是一页从没切到过的页：那扇窗在顶栏上得有影子，
    关窗放回栈里之后人也得有地方点到它。"""
    assert "dict" not in ps.open_tabs(win)
    said = win.open_in_window("dict")
    assert "单独的窗口" in said
    assert ps.open_tabs(win) == ["home", "dict"]
    btn = _strip(win).tab_button("dict")
    assert btn is not None and btn.state() == "window"
    assert btn.toolTip() == btn.title(), "悬停只是标题（铁律 12）"
    assert win.current_page_key() == "home", "主窗口没动"
    win._windows["dict"].close()  # noqa: SLF001
    _app.processEvents()
    assert ps.open_tabs(win) == ["home", "dict"] and btn.state() == ""
    _click_tab(win, "dict")
    assert win.current_page_key() == "dict"


# ---------------------------------------------------------------- 悬停：关闭标说「关闭」，别处说标题

def _help_at(btn, pos: QPoint) -> str:
    """把 QHelpEvent（Qt 悬停够久之后发的那种）送到按钮上，回它端出来的那句。"""
    QApplication.sendEvent(btn, QHelpEvent(QEvent.Type.ToolTip, pos, btn.mapToGlobal(pos)))
    _app.processEvents()
    return QToolTip.text()


def test_hovering_the_close_mark_says_close_and_elsewhere_says_switch() -> None:
    """关闭标上说它的名字「关闭」、签的别处说标题（铁律 12：名字，不接「中键也可以」「切到」）。
    第三格给了不同于标题的东西时当**数据**挂上（`tipKind="data"`）——壳层从不这么给，留给单独用它的地方。"""
    from ui.widgets.tab_strip import CLOSE_NAME, close_tip

    strip = _standalone()
    try:
        strip.set_tabs([("a", "资源", ""), ("b", "核对", "核对 · 3 份文件")])
        a = strip.tab_button("a")
        assert _help_at(a, a.close_rect().center()) == close_tip("资源") == CLOSE_NAME == "关闭"
        assert _help_at(a, QPoint(3, a.height() // 2)) == "资源"
        assert a.property("tipKind") in (None, "")
        b = strip.tab_button("b")
        assert _help_at(b, QPoint(3, b.height() // 2)) == "核对 · 3 份文件"
        assert b.property("tipKind") == "data"
        assert _help_at(b, b.close_rect().center()) == "关闭"
        assert a.tooltip_at(a.close_rect().center()) == close_tip("资源")
    finally:
        QToolTip.hideText()
        strip.close()


# ---------------------------------------------------------------- 铁律 5 与反馈

def test_tab_text_is_plain_and_the_close_mark_is_painted_not_typed(win) -> None:
    from ui.widgets import tab_strip

    win._go("orders")  # noqa: SLF001
    win._go("format")  # noqa: SLF001
    # 开在单独窗口里那一签也要过这一遍扫
    win.open_in_window("orders")
    try:
        strip = _strip(win)
        assert strip.tab_button("orders").state() == "window"
        for key in ps.open_tabs(win):
            btn = strip.tab_button(key)
            assert btn.objectName() == "pageTab"
            assert btn.text() == "", "签上不写字（标题是画的）"
            assert btn.accessibleName() and btn.toolTip(), "读屏名与悬停说得出是哪一页"
            assert btn.toolTip() == btn.accessibleName() == btn.title(), "悬停只是名字（铁律 12）"
            close_said = btn.tooltip_at(btn.close_rect().center())
            assert close_said == "关闭"
            for s in (btn.text(), btn.accessibleName(), btn.toolTip(), close_said):
                assert "×" not in s
                bad = [c for c in s if any(lo <= ord(c) <= hi for lo, hi in _PICTOGRAPHS)]
                assert not bad, f"{key}: {bad}"
        for side in ("left", "right"):
            zone = ps.edge_zone(strip, side)
            assert zone.toolTip() and zone.accessibleName() == zone.toolTip()
            assert zone.toolTip() == tab_strip.EDGE_TIPS[side] and len(zone.toolTip()) <= 6, \
                "边缘指路标的悬停只是名字（铁律 12，不接「点一下往左看」）"
            for s in (zone.toolTip(), tab_strip.EDGE_TIPS[side]):
                bad = [c for c in s if any(lo <= ord(c) <= hi for lo, hi in _PICTOGRAPHS)]
                assert not bad, f"{side}: {bad}"
    finally:
        win._windows["orders"].close()  # noqa: SLF001
        _app.processEvents()
    src = Path(tab_strip.__file__).read_text(encoding="utf-8")
    assert "paint_icon(" in src and '"close"' in src, "关闭标是 line_icons 画的"
    assert '"chevron-" + self._direction' in src, "边缘那两枚箭头也是 line_icons 画的"
    assert ".setText(" not in src, "按钮上从不写字"


def test_every_tab_is_wired_for_the_press_feedback(win) -> None:
    from ui.widgets import press_feedback as pf

    win._go("orders")  # noqa: SLF001
    win._go("check")  # noqa: SLF001
    for key in ps.open_tabs(win):
        btn = _strip(win).tab_button(key)
        assert not pf.excluded(btn)
        assert pf.is_wired(btn), f"{key} 那一签没接上按下的波纹"


# ---------------------------------------------------------------- 放不下就滚

#: 在最窄的窗口上开满这么多签，标题栏里一定放不下（2026-09-28 页签排搬进标题栏之后，它能用的宽是
#: 整条标题栏减掉三颗窗口键与拖窗的空白——比原先的工作区卡片宽，八签已经放得下了）
# kb 2026-10-08 起落到 dict 页（常用功能删了），不再是单独一签
_MANY_TABS = ("orders", "format", "check", "pricing", "deliver", "excel", "dict", "settings",
              "about", "customers", "meetings")


def test_the_strip_stays_in_the_title_bar_left_of_the_caption_buttons_when_it_overflows(win) -> None:
    """2026-09-28 起这一条在自绘标题栏里（`[返回][页签…][开窗][明言AI] ··拖窗的空白·· [最小化][最大化][关闭]`）：
    窗口最窄、签开满时它先缩、页签排自己滚，拖窗的空白与三颗窗口键一格不让。"""
    from activity.main_window import _TITLE_DRAG_MIN
    from bll.widgets.theme import T
    from ui.widgets import tab_strip as ts

    win.resize(win.minimumWidth(), 800)
    win.open_ai_panel(focus=False)
    _app.processEvents()
    for key in _MANY_TABS:
        win._go(key)  # noqa: SLF001
    _app.processEvents()
    assert len(ps.open_tabs(win)) == len(_MANY_TABS) + 1
    header = win._content_header  # noqa: SLF001
    bar = win._title_bar  # noqa: SLF001
    strip = _strip(win)
    assert bar.isAncestorOf(header) and header.height() == T.px(window_chrome.BAR_HEIGHT), "这一条该在标题栏里"
    assert not win._work_cell.isAncestorOf(header), "卡片里那一行该没了"  # noqa: SLF001
    assert strip.content_width() > strip.width() > 0, "签开满了放不下才谈得上滚"
    # 这排从这一截的左边起（2026-10-12 起前面没有返回键了），右边两颗图标键没被挤出去
    assert strip.geometry().left() >= 0
    assert strip.geometry().right() <= header._window_btn.geometry().left()  # noqa: SLF001
    # 这一截后面还留着拖窗的空白，再往右才是三颗窗口键（贴着窗口最右边）
    header_right = header.mapTo(win, QPoint(header.width(), 0)).x()
    caption_left = bar.caption.mapTo(win, QPoint(0, 0)).x()
    assert caption_left - header_right >= T.px(_TITLE_DRAG_MIN), (header_right, caption_left)
    assert caption_left + bar.caption.width() == win.width()
    # 当前那一签整个露着（滚过去了）
    cur = strip.tab_button(_MANY_TABS[-1])
    assert strip.offset() > 0
    assert cur.geometry().left() >= 0 and cur.geometry().right() <= strip.width()
    # 这排的下限只有一签宽，工作区 600 的下限不是它顶出来的；每一签宽在 56～140 之间
    assert strip.minimumSizeHint().width() <= T.px(ts.TAB_MIN_W)
    for key in ps.open_tabs(win):
        w = strip.tab_button(key).width()
        assert T.px(ts.TAB_MIN_W) <= w <= T.px(ts.TAB_MAX_W), f"{key}: {w}"


def test_the_strip_scrolls_to_keep_the_current_tab_visible() -> None:
    from bll.widgets.theme import T

    # 2026-10-26 页签放大（最宽 220）：这排要放得下一整签加两头的指路标
    strip = _standalone(width=T.px(280))
    try:
        strip.set_tabs([(f"k{i}", f"很长的页面标题第{i}张", "") for i in range(8)])
        assert strip.content_width() > strip.width()
        strip.set_current("k7")
        last = strip.tab_button("k7")
        assert strip.offset() > 0
        assert 0 <= last.geometry().left() and last.geometry().right() <= strip.width()
        strip.set_current("k0")
        assert strip.offset() == 0
        assert strip.tab_button("k0").geometry().left() == 0
    finally:
        strip.close()


def test_a_chevron_zone_marks_the_clipped_side_and_clicking_it_scrolls_one_tab() -> None:
    """八签摆进 600px：被裁掉的那一侧贴一块画出来的折线箭头（不是字符），点它往那边滚一签；
    滚轮照旧能滚；都放得下时一块都没有。当前那一签不会有半截压在箭头底下。"""
    from bll.widgets.theme import T
    from ui.widgets import tab_strip as ts

    strip = _standalone(width=T.px(600))
    try:
        strip.set_tabs([(f"k{i}", f"很长的页面标题第{i}张", "") for i in range(8)])
        assert strip.content_width() > strip.width() and strip.offset() == 0
        assert ps.edge_shown(strip, "right") and not ps.edge_shown(strip, "left"), "只裁了右边"
        right = ps.edge_zone(strip, "right")
        assert right.geometry().right() == strip.width() - 1 and right.width() == T.px(ts.EDGE_ZONE_W)
        assert right.height() == strip.height()
        assert right.toolTip() == ts.EDGE_TIPS["right"] and right.accessibleName() == right.toolTip()
        _click(right, pos=QPoint(right.width() // 2, right.height() // 2))
        first_w = strip.tab_button("k0").width() + T.px(ts.SPACING)
        assert strip.offset() == first_w, "点右边那块 = 往右滚一签（贴着右边被遮住的那一签那么宽）"
        assert ps.edge_shown(strip, "left") and ps.edge_shown(strip, "right"), "两边都有被遮住的"
        left = ps.edge_zone(strip, "left")
        assert left.geometry().left() == 0
        _click(left, pos=QPoint(left.width() // 2, left.height() // 2))
        assert strip.offset() == 0 and not ps.edge_shown(strip, "left")
        # 滚到最后一签：右边露全了，右块收掉
        strip.set_current("k7")
        assert ps.edge_shown(strip, "left") and not ps.edge_shown(strip, "right")
        # 当前签在中间时两块都在，而它不被任何一块压着
        strip.set_current("k3")
        cur = strip.tab_button("k3").geometry()
        assert ps.edge_shown(strip, "left") and ps.edge_shown(strip, "right")
        assert cur.left() >= ps.edge_zone(strip, "left").geometry().right()
        assert cur.right() <= ps.edge_zone(strip, "right").geometry().left()
        # 都放得下：一块都没有（滚过的那段也收回来）
        strip.set_tabs([("a", "甲", ""), ("b", "乙", "")])
        assert strip.content_width() <= strip.width() and strip.offset() == 0
        assert not ps.edge_shown(strip, "left") and not ps.edge_shown(strip, "right")
        # 指路标不是一颗键（没有 pressed，不进波纹那一套），上面没有字，箭头是画的
        assert not isinstance(right, QAbstractButton)
    finally:
        strip.close()


def test_the_chevron_zone_shows_up_in_the_real_header_when_the_tabs_overflow(win) -> None:
    """同上，但在真主窗口的标题栏上：窗口最窄时签开满，右边那块指路标压在被裁的签上面；
    它铺的是标题栏的外壳灰（不是一块白补丁），标题栏认它是可点的（`chromeDrag="off"`）。"""
    from ui.widgets import window_chrome as wc

    win.resize(win.minimumWidth(), 800)
    win.open_ai_panel(focus=False)
    _app.processEvents()
    for key in _MANY_TABS:
        win._go(key)  # noqa: SLF001
    _app.processEvents()
    strip = _strip(win)
    assert strip.content_width() > strip.width() > 0
    assert strip.backdrop_token() == "bg.chrome" and strip.hover_token() == "bg.navHover"
    # 当前是最后一签：左边有被遮的、右边露全了
    assert ps.edge_shown(strip, "left") and not ps.edge_shown(strip, "right")
    win._go("home")  # noqa: SLF001
    _app.processEvents()
    assert not ps.edge_shown(strip, "left") and ps.edge_shown(strip, "right")
    zone = ps.edge_zone(strip, "right")
    assert zone.isVisible() and zone.geometry().right() == strip.width() - 1
    # 标题栏里：按在指路标上是「点」不是「拖窗」
    center = zone.mapTo(win, QPoint(zone.width() // 2, zone.height() // 2))
    assert wc.hit_code(win, center, border=0, corner=0, maximized=True) == wc.HTCLIENT
    before = strip.offset()
    _click(zone, pos=QPoint(zone.width() // 2, zone.height() // 2))
    assert strip.offset() > before


# ---------------------------------------------------------------- 控件本身（不建主窗口）

def test_a_click_activates_and_the_close_mark_or_a_middle_click_closes() -> None:
    strip = _standalone()
    try:
        strip.set_tabs([("a", "甲", ""), ("b", "乙", "")])
        got, closed = [], []
        strip.activated.connect(got.append)
        strip.close_requested.connect(closed.append)
        a = strip.tab_button("a")
        _click(a)
        assert got == ["a"] and closed == []
        _click(a, pos=a.close_rect().center())
        assert closed == ["a"] and got == ["a"], "关闭标那一下不发 activated"
        b = strip.tab_button("b")
        _click(b, button=Qt.MouseButton.MiddleButton)
        assert closed == ["a", "b"] and got == ["a"], "中键松在签上 = 关掉它（浏览器的习惯）"
    finally:
        strip.close()


def test_set_tabs_keeps_existing_buttons_and_drops_the_rest() -> None:
    from ui.widgets import press_feedback as pf

    strip = _standalone()
    try:
        strip.set_tabs([("a", "甲", ""), ("b", "乙", "说明")])
        a = strip.tab_button("a")
        assert a.toolTip() == "甲" and strip.tab_button("b").toolTip() == "说明"
        assert pf.is_wired(a) and pf.is_wired(strip.tab_button("b"))
        strip.set_current("b")
        assert strip.current() == "b" and strip.tab_button("b").is_current()
        strip.set_tabs([("a", "甲甲", ""), ("c", "丙", "")])
        assert strip.keys() == ["a", "c"]
        assert strip.tab_button("a") is a and a.title() == "甲甲"
        assert strip.tab_button("b") is None
        assert strip.current() == "", "当前那一签被拿掉了就没有当前"
        strip.set_tab_state("a", "window")
        assert a.state() == "window"
        strip.set_tab_state("a", "")
        assert a.state() == ""
        assert pf.is_wired(strip.tab_button("c")), "新建的签也接上波纹"
    finally:
        strip.close()
