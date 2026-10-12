"""主窗口与单独窗口接上自绘窗框（离屏，2026-09-28 第三轮第 2 条「真无边框」）。

用户原话：「虽然有了无边浏览器的设计，但是“明言大脑电脑版V0.9”这几个字还是显示了，说明还没做到
无边框。以及右上角的最小化，全屏化和关闭都用的是windows给的ui，而不是自己设计的。」

窗框本身（命中判定、三颗键怎么画、Win32 那一层）在 `tests/test_window_chrome_offscreen.py` 与
`tests/test_window_chrome_native.py`；这里锁的是**接到壳层上**之后的意图：
1. 主窗口无边框，任务栏上的名字照旧（`APP_TITLE`，窗里不画）；
2. 内容列第一行是自绘标题栏：左边是「返回 / 页签 / 开窗 / 明言AI」那一条（原先在工作区卡片顶上，
   卡片里那一行没了），后面一段拖窗的空白，三颗窗口键贴着窗口最右边；
3. 三颗键：读屏名是名字本身、没有字、没有悬停说明；点最大化窗口真最大化、键换成「还原」的样子；
   点最小化真最小化；
4. 关闭键 = ×：有草稿时问一次（同一扇 `_ask_to_exit`）、取消了窗口留着；什么都不挂着时不问、直接关；
   代码里的 `close()` 照旧不问；
5. 拖窗的地方：标题栏的空白、页签之间的缝、那一条的边距是标题栏（HTCAPTION）；页签、按钮、正文、
   侧栏标志是客户区；最大化时没有缩放边；
6. 明言AI 占满工作区时这一条照样看得见：开关按着、开窗键灰着、没有哪一签是当前的；
7. 侧栏顶上标志那一块走客户区拖窗（按住挪够起拖距离交给窗框、双击最大化 / 还原）；
8. 1px 窗边开着时浮着的侧栏按 central 的内容矩形摆；没有自带原生窗口的子控件；
9. 单独窗口（PageWindow）同一套窗框：页名写在标题栏左边，三颗键照样，关掉把页面还回主窗口，
   `take_page` 只摘页面，交还之后那扇窗交给 Qt 收掉（`dispose`）；
10. `__init__` 半路出错的那扇半截主窗口，closeEvent 照样不抛。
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
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ui.widgets import window_chrome  # noqa: E402
_app = QApplication.instance() or QApplication([])


@pytest.fixture
def win():
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    # 侧栏别被上一条用例留下的光标位置悬停展开：展开了它盖住标题栏左边一截（细栏的左边距就在那儿），
    # 那一点就成了侧栏上的客户区——跟着前面跑了哪几条用例时红时绿（同 test_split_view_offscreen 的 fixture）
    w._sidebar.set_timing(10_000_000, 0, 0)                            # noqa: SLF001
    w._sidebar.set_collapsed(True)                                       # noqa: SLF001
    _app.processEvents()
    yield w
    w.close()


def _settle() -> None:
    for _ in range(3):
        _app.processEvents()


def _at(win, widget, pos=None) -> QPoint:
    """`widget` 上一点（缺省正中）在主窗口里的坐标。"""
    return widget.mapTo(win, widget.rect().center() if pos is None else pos)


def _zone(win, point) -> int:
    """只问「这一点是标题栏还是客户区」（不算缩放边）。"""
    from ui.widgets import window_chrome as wc

    return wc.hit_code(win, point, border=0, corner=0, maximized=True)


# ---------------------------------------------------------------- 1. 无边框，任务栏名字照旧

def test_the_main_window_is_frameless_and_keeps_its_taskbar_title(win) -> None:
    from bll.version import APP_TITLE
    from ui.widgets.window_chrome import FramelessChrome

    assert win.windowFlags() & Qt.WindowType.FramelessWindowHint, "主窗口还带着系统标题栏"
    assert win.windowTitle() == APP_TITLE, "任务栏、Alt+Tab 上的名字要留着"
    assert isinstance(win.chrome(), FramelessChrome)
    assert win.title_bar().caption is win.chrome().caption()


# ---------------------------------------------------------------- 2. 标题栏那一行

def test_the_title_bar_is_the_first_row_and_holds_the_header_then_a_drag_gap_then_the_buttons(win) -> None:
    from activity.main_window import _TITLE_DRAG_MIN
    from bll.widgets.theme import T

    from PySide6.QtWidgets import QWidget

    bar = win.title_bar()
    column = win.findChild(QWidget, "contentColumn")
    assert column is not None and column.layout().itemAt(0).widget() is bar, "标题栏该是内容列的第一行"
    assert bar.mapTo(win, QPoint(0, 0)).y() == 0, "标题栏贴着窗口顶上"
    assert bar.height() == T.px(window_chrome.BAR_HEIGHT)

    header = win._content_header                                     # noqa: SLF001
    assert bar.isAncestorOf(header), "返回 / 页签 / 开窗 / 明言AI 那一条该在标题栏里"
    assert not win._work_cell.isAncestorOf(header), "卡片里那一行该没了"     # noqa: SLF001
    # 卡片最上面直接是页面：2026-09-28 起中间隔着一层 [主格 | 副格]（分屏，没分屏时副格藏着），主格就是页面栈
    panes = win._work_cell.layout().itemAt(0).widget()               # noqa: SLF001
    assert panes is win._panes and panes.widget(0) is win._stack, "卡片最上面直接是页面"  # noqa: SLF001
    assert win._side_pane.isHidden()                                  # noqa: SLF001
    assert header.height() == T.px(window_chrome.BAR_HEIGHT)
    assert win._work_cell.mapTo(win, QPoint(0, 0)).y() >= bar.height(), "卡片压在标题栏上了"  # noqa: SLF001

    cap = bar.caption
    right = cap.mapTo(win, QPoint(cap.width(), 0)).x()
    assert right == win.width(), "三颗窗口键要贴着窗口最右边（最大化时右上角那一个像素就是关闭）"
    header_right = header.mapTo(win, QPoint(header.width(), 0)).x()
    assert cap.mapTo(win, QPoint(0, 0)).x() - header_right >= T.px(_TITLE_DRAG_MIN), "拖窗的空白没留出来"


def test_the_header_grows_with_its_tabs_and_the_drag_gap_follows(win) -> None:
    header = win._content_header                                     # noqa: SLF001
    before = header.width()
    for key in ("orders", "check", "kb"):
        win._go(key)                                                  # noqa: SLF001
    _settle()
    assert header.width() > before, "加了签，这一条没跟着长（外面的布局没重问 sizeHint）"
    strip = header.tab_strip()
    assert strip.content_width() <= strip.width(), "放得下的时候不该滚"


# ---------------------------------------------------------------- 3. 三颗键

def test_the_caption_buttons_are_named_painted_and_silent(win) -> None:
    cap = win.title_bar().caption
    names = [b.accessibleName() for b in cap.buttons()]
    assert names == ["最小化", "最大化", "关闭"]
    for btn in cap.buttons():
        assert btn.text() == "" and btn.toolTip() == "", "窗口键上不写字、不冒悬停说明"
        assert btn.focusPolicy() == Qt.FocusPolicy.NoFocus
        assert win.title_bar().isAncestorOf(btn)


def test_maximize_and_minimize_route_through_the_chrome_and_the_glyph_follows(win) -> None:
    cap = win.title_bar().caption
    QTest.mouseClick(cap.max_button, Qt.MouseButton.LeftButton)
    _settle()
    assert win.isMaximized() and cap.is_maximized()
    assert cap.max_button.accessibleName() == "还原"
    QTest.mouseClick(cap.max_button, Qt.MouseButton.LeftButton)
    _settle()
    assert not win.isMaximized() and not cap.is_maximized()
    assert cap.max_button.accessibleName() == "最大化"
    # 别处最大化（双击标题栏、贴靠、Win+上）图形照样跟着换
    win.showMaximized()
    _settle()
    assert cap.is_maximized()
    win.showNormal()
    _settle()
    assert not cap.is_maximized()
    QTest.mouseClick(cap.min_button, Qt.MouseButton.LeftButton)
    _settle()
    assert win.isMinimized()
    win.showNormal()


# ---------------------------------------------------------------- 4. 关闭键 = ×

def _stub_exit(win, monkeypatch, *, answer: bool, draft: str = ""):
    asked = []

    def fake_ask(unsaved=None):
        asked.append(list(unsaved or []))
        return answer

    monkeypatch.setattr(win, "_ask_to_exit", fake_ask)
    monkeypatch.setattr(win, "_unsaved_reasons", lambda: [draft] if draft else [])
    return asked


def test_the_close_button_asks_like_the_window_x_when_a_draft_is_pending(win, monkeypatch) -> None:
    asked = _stub_exit(win, monkeypatch, answer=False, draft="客户页有一份没保存的草稿")
    win.title_bar().caption.close_button.click()
    _settle()
    assert asked == [["客户页有一份没保存的草稿"]], "有草稿时点关闭键要问一次（同 ×）"
    assert not win.isHidden(), "人点了取消，窗口不许关"
    assert not win._eye_ctl._disposed, "取消之后不许往下收尾"       # noqa: SLF001
    assert not win.chrome().closing_from_titlebar(), "那一下的标记要收回去"


def test_the_close_button_closes_without_asking_when_nothing_is_pending(win, monkeypatch) -> None:
    asked = _stub_exit(win, monkeypatch, answer=True)
    win.title_bar().caption.close_button.click()
    _settle()
    assert asked == [], "什么都不挂着时 × 不问（不是菜单「退出」那种每次都问）"
    assert win.isHidden(), "点了关闭键窗口该关掉"


def test_the_dialog_sweep_case_really_pops_the_exit_question_through_the_close_button() -> None:
    """`tools/win7_dialog_sweep.py` 那一条「壳层 标题栏关闭（有草稿）」：确认框真 exec 到、
    被取消之后窗口留着、草稿那一句拿掉；窗根本没弹时要报错（不许空跑报绿）。"""
    from PySide6.QtCore import QTimer

    from activity.main_window import MainWindow
    from tools import win7_dialog_sweep as sweep

    win = MainWindow()
    seen = []

    def close_modals() -> None:
        for _ in range(4):
            w = QApplication.activeModalWidget()
            if w is None:
                return
            seen.append(w.windowTitle())
            w.reject()

    timers = []
    try:
        label, run = sweep.caption_close_case(win)
        assert "标题栏关闭" in label
        for ms in (80, 260, 600):
            t = QTimer()
            t.setSingleShot(True)
            t.timeout.connect(close_modals)
            t.start(ms)
            timers.append(t)
        run()
        assert seen, "确认框没有真弹出来"
        assert win.isHidden(), "原先没显示的主窗口，跑完要藏回去"
        assert "_unsaved_reasons" not in win.__dict__, "顶上去的草稿那一句要拿掉"
        assert not win._eye_ctl._disposed, "取消之后窗口不许往下收尾"     # noqa: SLF001
        # 窗根本没弹（这里拿「不问」顶上）：要报错
        win._ask_to_exit = lambda unsaved=None: False                 # noqa: SLF001
        import pytest

        with pytest.raises(RuntimeError, match="没弹出来"):
            run()
    finally:
        for t in timers:
            t.stop()
        win.__dict__.pop("_ask_to_exit", None)
        win.close()


def test_a_close_from_code_still_never_asks(win, monkeypatch) -> None:
    asked = _stub_exit(win, monkeypatch, answer=False, draft="客户页有一份没保存的草稿")
    win.close()
    _settle()
    assert asked == [], "代码里调的 close() 不许弹模态（用例、会话收尾挨个关窗）"


# ---------------------------------------------------------------- 5. 哪儿能拖窗

def test_the_drag_zones_in_the_title_bar(win) -> None:
    from ui.widgets import window_chrome as wc

    for key in ("orders", "check"):
        win._go(key)                                                  # noqa: SLF001
    _settle()
    bar = win.title_bar()
    cap = bar.caption
    header = win._content_header                                     # noqa: SLF001
    strip = header.tab_strip()
    # 标题栏中间那段空白、那一条的边距、页签与页签之间的缝：按住拖窗
    empty = QPoint(cap.mapTo(win, QPoint(0, 0)).x() - 10, bar.height() // 2)
    assert _zone(win, empty) == wc.HTCAPTION
    assert _zone(win, header.mapTo(win, QPoint(2, header.height() // 2))) == wc.HTCAPTION
    first = strip.tab_button(strip.keys()[0])
    gap = first.mapTo(win, QPoint(first.width() + 1, first.height() // 2))
    assert strip.childAt(strip.mapFrom(win, gap)) is None, "前提：这一点落在页签排自己的空白上"
    assert _zone(win, gap) == wc.HTCAPTION, "页签之间的空白要能拖"
    # 能点的东西：页签、两颗图标键、三颗窗口键、正文、侧栏标志（「返回」2026-10-12 起是正文里的圆钮）
    for key in strip.keys():
        assert _zone(win, _at(win, strip.tab_button(key))) == wc.HTCLIENT, key
    for btn in (header._window_btn, header._chat_btn):                     # noqa: SLF001
        assert _zone(win, _at(win, btn)) == wc.HTCLIENT
    for btn in cap.buttons():
        assert _zone(win, _at(win, btn)) == wc.HTCLIENT
    assert _zone(win, _at(win, win._stack)) == wc.HTCLIENT           # noqa: SLF001
    assert _zone(win, _at(win, win._sidebar._logo)) == wc.HTCLIENT, \
        "侧栏标志不算标题栏（侧栏靠 underMouse 判展开，算成非客户区它会在光标底下收起）"  # noqa: SLF001
    # 贴靠布局开着（Win11）时最大化键回 HTMAXBUTTON
    assert wc.hit_code(win, _at(win, cap.max_button), border=0, corner=0, maximized=True,
                       max_button=cap.max_button, snap_layouts=True) == wc.HTMAXBUTTON


def test_resize_edges_only_while_not_maximized(win) -> None:
    from ui.widgets import window_chrome as wc

    w, h = win.width(), win.height()
    edges = {QPoint(1, h // 2): wc.HTLEFT, QPoint(w - 2, h // 2): wc.HTRIGHT,
             QPoint(w // 2, 1): wc.HTTOP, QPoint(w // 2, h - 2): wc.HTBOTTOM,
             QPoint(1, 1): wc.HTTOPLEFT, QPoint(w - 2, h - 2): wc.HTBOTTOMRIGHT}
    for point, code in edges.items():
        assert wc.hit_code(win, point, border=8, corner=16, maximized=False) == code, point
        assert wc.hit_code(win, point, border=8, corner=16, maximized=True) != code, \
            f"最大化时不该有缩放边：{point}"


# ---------------------------------------------------------------- 6. 明言AI 占满工作区时

def test_the_header_stays_visible_and_honest_on_the_ai_page(win) -> None:
    header = win._content_header                                     # noqa: SLF001
    win._go("orders")                                                 # noqa: SLF001
    win._go("chat")                                                   # noqa: SLF001
    _settle()
    assert win.is_chat_page()
    assert not header.isHidden() and not win.title_bar().isHidden(), "这一条在标题栏里，明言AI 占满时照样在"
    assert header._chat_btn.isChecked(), "明言AI 开着，开关要按着"          # noqa: SLF001
    assert not header._window_btn.isEnabled(), "眼前是明言AI，开窗键对它没有意义"  # noqa: SLF001
    assert header.tab_strip().current() == "", "明言AI 不进页签排，占满时没有哪一签是当前的"
    assert win._back_fab.isEnabled(), "明言AI 占满时返回圆钮回得去底下那一页"  # noqa: SLF001
    header._chat_btn.click()                                          # noqa: SLF001
    _settle()
    assert not win.is_chat_page() and win.current_page_key() == "orders", "按下开关 = 收起、回到底下那一页"
    assert header.tab_strip().current() == "orders"


# ---------------------------------------------------------------- 7. 侧栏标志那一块

def test_the_sidebar_logo_drags_the_window_and_double_click_toggles_maximize(win, monkeypatch) -> None:
    moves = []
    monkeypatch.setattr(win.chrome(), "start_move", lambda: moves.append(1) or False)
    logo = win._sidebar._logo                                         # noqa: SLF001
    QTest.mouseDClick(logo, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                      logo.rect().center())
    _settle()
    assert win.isMaximized(), "双击侧栏标志要最大化"
    QTest.mouseDClick(logo, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                      logo.rect().center())
    _settle()
    assert not win.isMaximized(), "再双击一次还原"
    # 按住、挪够起拖距离：交给窗框的挪窗
    start = logo.rect().center()
    QTest.mousePress(logo, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    far = start + QPoint(QApplication.startDragDistance() + 4, 0)
    # 移动事件直接送：Qt5 的 QTest.mouseMove 对控件是挪光标，离屏平台上不会变成一条移动事件
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent

    move = QMouseEvent(QEvent.Type.MouseMove, QPointF(far), QPointF(logo.mapToGlobal(far)),
                       Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(logo, move)
    QTest.mouseRelease(logo, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, far)
    _settle()
    assert moves == [1], "按住标志挪够了该开始拖窗"
    assert not win._drag_surface.armed()                               # noqa: SLF001


def test_only_the_top_of_the_sidebar_drags_the_window(win, monkeypatch) -> None:
    moves = []
    monkeypatch.setattr(win.chrome(), "start_move", lambda: moves.append(1) or False)
    sidebar = win._sidebar                                            # noqa: SLF001
    search = sidebar._search                                          # noqa: SLF001
    above = QPoint(2, max(1, search.geometry().top() - 2))
    below = QPoint(2, search.geometry().bottom() + 40)
    assert win._above_sidebar_search(sidebar, above)                  # noqa: SLF001
    assert not win._above_sidebar_search(sidebar, below), "搜索框以下是导航，不是拖窗的地方"  # noqa: SLF001
    surface = win._drag_surface                                       # noqa: SLF001
    QTest.mousePress(sidebar, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, below)
    assert not surface.armed()
    QTest.mouseRelease(sidebar, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, below)
    assert moves == []


# ---------------------------------------------------------------- 8. 窗边与原生子窗口

def test_the_floating_sidebar_sits_inside_the_one_pixel_border(win) -> None:
    central = win.centralWidget()
    central.setContentsMargins(1, 1, 1, 1)             # 窗框在 Win10 / Win7 不最大化时就是这么留的
    try:
        win._place_sidebar()                                          # noqa: SLF001
        geo = win._sidebar.geometry()                                 # noqa: SLF001
        assert (geo.x(), geo.y(), geo.height()) == (1, 1, central.height() - 2), "侧栏把窗边盖掉了"
    finally:
        central.setContentsMargins(0, 0, 0, 0)
        win._place_sidebar()                                          # noqa: SLF001
    geo = win._sidebar.geometry()                                     # noqa: SLF001
    assert (geo.x(), geo.y(), geo.height()) == (0, 0, central.height())


def test_no_descendant_has_its_own_native_window(win) -> None:
    """有自己 HWND 的子控件会先收到 WM_NCHITTEST，窗边在那一块上就拖不动了。"""
    from tests.chrome_probe import native_descendants

    for key in ("orders", "check", "format"):
        win._go(key)                                                  # noqa: SLF001
    _settle()
    assert native_descendants(win) == []


def test_native_event_without_the_chrome_is_harmless(win) -> None:
    """建窗过程中就会有原生消息进来，那时 `_chrome` 还没有：先问一句在不在，不许抛。
    离屏平台上窗框不接管（假句柄），有它也一律回 (False, 0)。"""
    from PySide6.QtWidgets import QWidget

    from ui.widgets.page_window import PageWindow

    pw = PageWindow("x", QWidget(), "明言大脑电脑版 · 甲", lambda _key: None)
    try:
        for window in (win, pw):
            assert window.nativeEvent(b"windows_generic_MSG", 0) == (False, 0)
            chrome = window._chrome                                    # noqa: SLF001
            del window._chrome                                         # noqa: SLF001
            try:
                assert window.nativeEvent(b"windows_generic_MSG", 0) == (False, 0)
            finally:
                window._chrome = chrome                                # noqa: SLF001
        assert pw.label() == "甲", "没给页名时取任务栏名字「 · 」后面那一截"
        assert pw.tab_strip().tab_button("x").title() == "甲"
    finally:
        pw.close()


# ---------------------------------------------------------------- 9. 单独窗口

def test_a_page_window_gets_the_same_chrome_and_hands_the_page_back(win) -> None:
    from bll.version import APP_NAME
    from ui.widgets import window_chrome as wc

    page = win._pages["orders"]                                        # noqa: SLF001
    win.open_in_window("orders")
    _settle()
    pw = win._windows["orders"]                                        # noqa: SLF001
    try:
        assert pw.windowFlags() & Qt.WindowType.FramelessWindowHint
        assert pw.windowTitle() == f"{APP_NAME} · 资源", "任务栏上认得出是哪一页"
        bar = pw.title_bar()
        strip = pw.tab_strip()
        assert pw.layout().itemAt(0).widget() is bar and bar.isAncestorOf(strip)
        # 标题栏左边是这一页的那一枚页签（2026-09-28 第 1 条第 2 步：拖得回主窗口）：签上写页名
        assert strip.keys() == ["orders"] and strip.current() == "orders"
        chip = strip.tab_button("orders")
        assert chip.title() == "资源" and chip.accessibleName() == "资源", "标题栏左边写页名"
        assert [b.accessibleName() for b in bar.caption.buttons()] == ["最小化", "最大化", "关闭"]
        assert all(b.toolTip() == "" and b.text() == "" for b in bar.caption.buttons())
        assert pw.isAncestorOf(page)
        # 那枚签是按钮（客户区，按住拖的是签）；签后面的空白能拖整扇窗；页面本身是客户区
        assert wc.hit_code(pw, _at(pw, chip), border=0, corner=0, maximized=True) == wc.HTCLIENT
        right_of_chip = chip.mapTo(pw, QPoint(chip.width() + 30, chip.height() // 2))
        assert wc.hit_code(pw, right_of_chip, border=0, corner=0, maximized=True) == wc.HTCAPTION
        assert wc.hit_code(pw, _at(pw, page), border=0, corner=0, maximized=True) == wc.HTCLIENT
        QTest.mouseClick(bar.caption.max_button, Qt.MouseButton.LeftButton)
        _settle()
        assert pw.isMaximized() and bar.caption.is_maximized()
        from tests.chrome_probe import native_descendants

        assert native_descendants(pw) == []
    finally:
        if "orders" in win._windows:                                   # noqa: SLF001
            win._windows["orders"].title_bar().caption.close_button.click()   # noqa: SLF001
            _settle()
    assert "orders" not in win.windowed_pages(), "点标题栏的关闭键，页面没还回主窗口"
    assert win._stack.indexOf(page) >= 0, "页面没回到页面栈里"         # noqa: SLF001
    # 交还之后那扇窗交给 Qt 收掉（`PageWindow.dispose`，2026-09-28 复核：不收就留给垃圾回收）
    from PySide6.QtCore import QEvent

    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    try:
        pw.isHidden()
        disposed = False
    except RuntimeError:
        disposed = True
    assert disposed, "交还页面之后那扇窗该被收掉"


def test_take_page_only_takes_the_page_and_dispose_waits_for_it() -> None:
    """`take_page` 只摘页面、标题栏留着；页面还没交还时 `dispose` 什么都不做（页面是主窗口借出来的，
    跟着这扇窗删掉就没了）。"""
    from PySide6.QtWidgets import QWidget

    from ui.widgets.page_window import PageWindow

    page = QWidget()
    pw = PageWindow("x", page, "明言大脑电脑版 · 甲", lambda _key: None)
    try:
        pw.dispose()
        assert pw.layout().count() == 2 and pw.isAncestorOf(page), "没交还之前不收"
        assert pw.take_page() is page and page.parent() is None
        assert pw.layout().itemAt(0).widget() is pw.title_bar(), "take_page 只摘页面，标题栏留着"
        assert pw.layout().count() == 1
    finally:
        pw.close()
        page.deleteLater()


def test_close_event_survives_a_half_built_main_window() -> None:
    """`__init__` 半路出错（某一页建不起来）时，那扇半截的主窗口照样会被关（会话收尾挨个关顶层窗）：
    closeEvent 不许再抛——原先一读 `_pages` 就 AttributeError，一条错误变成两条、还传进下一个用例
    （2026-09-28 复核）。"""
    from PySide6.QtGui import QCloseEvent
    from PySide6.QtWidgets import QMainWindow

    from activity.main_window import MainWindow

    half = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(half)
    try:
        assert not hasattr(half, "_pages") and not hasattr(half, "_chat")
        assert half._unsaved_reasons() == []                             # noqa: SLF001
        event = QCloseEvent()
        half.closeEvent(event)
        assert event.isAccepted()
    finally:
        half.deleteLater()
        _settle()
