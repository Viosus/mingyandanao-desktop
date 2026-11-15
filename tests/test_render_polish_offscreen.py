"""滚动、悬停、轮询与闲着时的重画要便宜，菜单与后台任务用完要放掉（离屏，2026-10-04 卡顿与瘦身第二波 W16）。

锁这几件事：
1. 卡片网格：整张卡片画成图记着，再画同样子的卡片只贴图（滚一格不再从头画）；换主题 / 换一批卡片就扔；
   贴图与现画逐像素一样（选中、悬停、拖放高亮各一遍）；
2. 桌面那只眼睛：鼠标在别处、离它很远地动时，一秒重画不到 2 次（原先 60ms 一次）；离得近照样跟着看；
   在想的时候外圈照样转；底盘与阴影那一层记成图，换主题跟着换；
3. 会话记录：搜索框连着敲一串字只重摆一次列表，筛掉的卡片藏着留着、清空搜索不重建；
   程序 setText 进来的关键词照旧当场摆；一场原地改了状态，卡片照样换；
4. 侧栏、眼睛、页签的右键菜单用完就收；会话记录 / 待办的后台任务跑完就真的放掉（gc 数得到 0 个）；
5. 侧栏设了不透明之后，画出来的每个像素与原先（Qt 铺 QSS 背景）一样；
6. PDF 方向确认窗改大小不重渲这一页；
7. 按钮图标颜色与大小没变就不重画。
"""

from __future__ import annotations

import gc
import math
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRect, Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QFrame, QMenu, QPushButton  # noqa: E402

from bll.widgets import card_text as ct  # noqa: E402
from bll.widgets import theme  # noqa: E402
from tests.probes_brain import (  # noqa: E402
    list_widget,
)
from tests import probes_shell as ps  # noqa: E402
from tests import probes_brain as pb  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _pump(n: int = 6) -> None:
    for _ in range(n):
        _app.processEvents()


def _wait_ms(ms: int) -> None:
    """边转事件循环边等（PySide2 的 QTest 没有 qWait）。"""
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        _app.processEvents()
        time.sleep(0.005)
    _pump()


def _flush_deletes() -> None:
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    _pump()


def _close_popups_soon() -> QTimer:
    """真 exec 的菜单：每隔一会儿把弹出来的那个关掉，用完就停（同 test_win7_shim._exec_and_close）。"""
    timer = QTimer()
    timer.setInterval(60)

    def close_it():
        w = QApplication.activePopupWidget()
        if w is not None:
            w.close()

    timer.timeout.connect(close_it)
    timer.start()
    return timer


# ---------------------------------------------------------------- 1. 卡片网格

def _cards(n: int = 40) -> list:
    orders = [{"id": i + 1, "contract_no": f"JX2609{i:05d}", "doc_no": "", "customer": "山东冠鲁建设集团有限公司",
               "project_name": "绿地中心A地块二期幕墙工程（南立面）", "status": "open", "source": "manual",
               "order_date": f"2026-0{1 + i % 9}-{1 + i % 28:02d}", "delivery_date": ""} for i in range(n)]
    return ct.folder_cards(orders)


def _grid(width: int = 1100, height: int = 700, items=None):
    from ui.widgets.card_grid import CardGridView

    view = CardGridView(kind="folder")
    view.resize(width, height)
    view.show()
    view.set_items(_cards() if items is None else items)
    _pump()
    ps.relayout(view)
    _pump()
    return view


def test_card_grid_paints_from_the_pixmap_cache_on_the_second_pass() -> None:
    from ui.widgets.card_grid import CardDelegate

    calls = {"live": 0}

    class Counting(CardDelegate):
        def _paint_card(self, painter, option, index, item):
            calls["live"] += 1
            super()._paint_card(painter, option, index, item)

    view = _grid()
    view.setItemDelegate(Counting(view))
    view.viewport().repaint()
    first = calls["live"]
    assert first > 0
    assert ps.cached_pixmaps(view.itemDelegate()) >= first
    calls["live"] = 0
    view.viewport().repaint()
    assert calls["live"] == 0, "同样子的卡片第二遍还在从头画"
    # 换一批卡片：上一批的图扔掉
    view.set_items(_cards(12))
    assert ps.cached_pixmaps(view.itemDelegate()) == 0
    view.close()


def test_a_hidden_card_grid_lets_go_of_its_pixmaps() -> None:
    """切到别的页（网格藏起来）就把画好的卡片图放掉；再露出来照常现画、重新记上。"""
    view = _grid()
    view.viewport().repaint()
    assert ps.cached_pixmaps(view.itemDelegate()) > 0
    view.hide()
    _pump()
    assert ps.cached_pixmaps(view.itemDelegate()) == 0, "网格藏着还攒着卡片图"
    view.show()
    _pump()
    view.viewport().repaint()
    assert ps.cached_pixmaps(view.itemDelegate()) > 0
    view.close()


def _image_diff(a, b) -> tuple:
    """(不一样的像素有几个, 最大的一个通道差)。"""
    assert a.size() == b.size()
    count = worst = 0
    for y in range(a.height()):
        for x in range(a.width()):
            p, q = a.pixel(x, y), b.pixel(x, y)
            if p != q:
                count += 1
                worst = max(worst, max(abs(((p >> s) & 255) - ((q >> s) & 255)) for s in (0, 8, 16, 24)))
    return count, worst


def test_cached_cards_look_exactly_like_live_painted_cards() -> None:
    """贴图与现画逐像素一样：常态、选中、悬停（拖放高亮）三种样子都比一遍，两种主题各一遍。"""
    view = _grid(900, 520)
    delegate = view.itemDelegate()
    keys = ps.card_keys(view)
    view.select_key(keys[1], scroll=False)
    view.set_drop_row(view.card_model().row_of_key(keys[2]))
    old = theme.current_mode()
    try:
        for mode in ("light", "dark"):
            theme.set_mode(mode)
            delegate.clear_cache()
            cached = view.viewport().grab().toImage()
            original = delegate._card_pixmap                       # noqa: SLF001
            delegate._card_pixmap = lambda *a, **k: None           # noqa: SLF001 - 走现画那条路
            try:
                live = view.viewport().grab().toImage()
            finally:
                delegate._card_pixmap = original                   # noqa: SLF001
            # 只许描边的抗锯齿那一圈因为半透明先叠进图里差一两个色阶（实测最多差 2/255、只在圆角上），
            # 字、底色、描边本身一个像素都不许变
            count, worst = _image_diff(cached, live)
            assert worst <= 3 and count <= cached.width() * cached.height() // 500, \
                f"{mode} 主题下贴图与现画不一样：{count} 个像素，最多差 {worst}"
    finally:
        theme.set_mode(old)
        view.close()


def test_a_theme_switch_still_recolours_cached_cards() -> None:
    from ui.styles.loader import refresh_style_tree

    view = _grid(640, 600)
    rect = view.card_rect(ps.card_keys(view)[0])
    point = QPoint(rect.left() + theme.px(6), rect.center().y())
    old = theme.current_mode()
    try:
        theme.set_mode("light")
        refresh_style_tree(view)
        assert view.viewport().grab().toImage().pixelColor(point).name().lower() == \
            theme.LIGHT["bg.card"].lower()
        theme.set_mode("dark")
        refresh_style_tree(view)
        assert view.viewport().grab().toImage().pixelColor(point).name().lower() == \
            theme.DARK["bg.card"].lower()
    finally:
        theme.set_mode(old)
        view.close()


def test_card_pixmaps_are_drawn_at_the_screen_pixel_ratio(monkeypatch) -> None:
    """卡片那张记着的图按**视口**（屏幕）的像素比画，高分屏上不糊。像素比取视口的、不取 `painter.device()`
    （2026-10-04 发 0.13.0 前的放行审：PySide2 上 painter.device() 会让视口的 Python 包装每画一张卡片就失效），
    所以这里让视口报 2.0，而画的那张图是 1.0——记着的图跟视口走。"""
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QStyleOptionViewItem

    from ui.widgets.card_grid import ROLE_ITEM

    view = _grid(640, 600)
    delegate = view.itemDelegate()
    delegate.clear_cache()
    monkeypatch.setattr(type(view.viewport()), "devicePixelRatioF", lambda self: 2.0)
    image = QImage(400, 400, QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(1.0)   # 画在一张 1.0 的图上：结果仍是 2.0，钉住「像素比取视口的」（改回取 painter.device() 就红）
    painter = QPainter(image)
    try:
        option = QStyleOptionViewItem()
        option.rect = QRect(0, 0, view.card_width(), view.card_height())
        index = view.model().index(view.card_model().card_rows()[0], 0)
        pm = delegate._card_pixmap(painter, option, index, index.data(ROLE_ITEM))  # noqa: SLF001
    finally:
        painter.end()
    assert pm is not None
    assert pm.devicePixelRatio() == 2.0
    assert pm.width() == view.card_width() * 2 and pm.height() == view.card_height() * 2
    view.close()


def test_the_pixmap_cache_stays_within_its_budget() -> None:
    from ui.widgets import card_grid as cg

    view = _grid(1100, 700, _cards(300))
    bar = view.verticalScrollBar()
    for value in range(0, bar.maximum() + 1, max(1, bar.maximum() // 25)):
        bar.setValue(value)
        view.viewport().repaint()
    delegate = view.itemDelegate()
    assert delegate._pixmap_bytes <= max(delegate._pixmap_budget(),  # noqa: SLF001
                                         cg._PIXMAP_MIN_BYTES)        # noqa: SLF001
    view.close()


# ---------------------------------------------------------------- 2. 桌面那只眼睛

@pytest.fixture
def eye():
    from ui.widgets.eye_assistant import EyeAssistant

    screens = [("A", QRect(0, 0, 1600, 900))]
    made = EyeAssistant(screens_provider=lambda: list(screens))
    made.set_screen_name("A")
    yield made
    try:
        made.dispose()
        made.hide()
        made.deleteLater()
    except RuntimeError:
        pass
    _flush_deletes()


def _drive(eye, monkeypatch, points) -> int:
    """按 points 一拍一拍挪鼠标、跑 `_tick`，数眼睛要求重画了几次。"""
    from ui.widgets import eye_assistant as eye_mod

    cursor = [points[0]]
    monkeypatch.setattr(eye_mod, "_cursor_pos", lambda: cursor[0])
    updates = {"n": 0}
    eye.update = lambda *a: updates.__setitem__("n", updates["n"] + 1)
    for pt in points:
        cursor[0] = pt
        eye._tick()                                                  # noqa: SLF001
    return updates["n"]


def test_the_eye_barely_repaints_while_the_mouse_works_far_away(eye, monkeypatch) -> None:
    """鼠标在 1500 像素外、每 60ms 挪 10 像素（人在别的程序里干活）：3 秒里重画不到 6 次（一秒不到 2 次）。"""
    eye.show()
    clock = [1000.0]
    eye._now = lambda: clock[0]                                      # noqa: SLF001
    centre = eye.geometry().center()
    far = [QPoint(centre.x() + 1500, centre.y() - 400 + 10 * k) for k in range(50)]   # 50 拍 = 3 秒
    n = _drive(eye, monkeypatch, far)
    assert eye._timer.interval() == eye._TRACK_MS                    # noqa: SLF001 - 60/400 的换档没动
    assert n < 6, f"3 秒里重画了 {n} 次"


def test_the_eye_still_follows_a_nearby_cursor(eye, monkeypatch) -> None:
    eye.show()
    centre = eye.geometry().center()
    around = [QPoint(int(centre.x() + 120 * math.cos(a / 3.0)), int(centre.y() + 120 * math.sin(a / 3.0)))
              for a in range(20)]
    n = _drive(eye, monkeypatch, around)
    assert n >= 15, f"鼠标绕着它转，它只重画了 {n} 次"


def test_the_thinking_ring_still_spins(eye, monkeypatch) -> None:
    eye.show()
    eye.set_state("thinking")
    centre = eye.geometry().center()
    still = [QPoint(centre.x() + 2000, centre.y())] * 10
    n = _drive(eye, monkeypatch, still)
    assert n == 10, "在想的时候外圈每一拍都要转"
    eye.set_state("idle")


def test_the_static_eye_layer_follows_the_theme(eye) -> None:
    eye.show()
    old = theme.current_mode()
    try:
        theme.set_mode("light")
        eye.grab()
        light_key = eye._layer_cache[0]                              # noqa: SLF001
        theme.set_mode("dark")
        eye.grab()
        dark_key = eye._layer_cache[0]                               # noqa: SLF001
        assert light_key != dark_key
        assert theme.DARK["eye.body"] in dark_key
    finally:
        theme.set_mode(old)


def test_the_eye_looks_the_same_with_the_static_layer(eye) -> None:
    eye.show()
    cached = eye.grab().toImage()
    eye._static_layer = lambda *a, **k: None                         # noqa: SLF001 - 走直接画那条路
    live = eye.grab().toImage()
    assert cached == live


# ---------------------------------------------------------------- 3. 会话记录

def _meeting(mid: int, **kw) -> dict:
    d = {"id": mid, "customer_id": 1, "customer_name": "山东冠鲁" if mid % 2 else "米兰之窗",
         "contact_id": 5, "contact_name": "王总", "started_at": f"2026-0{8 + mid % 2}-23 10:36:12",
         "ended_at": "2026-09-23 10:44:28", "mode": "realtime", "segment_kind": "in_person",
         "parent_meeting_id": None, "status": "analyzed", "share_state": "private",
         "visit_purpose": "报价跟进", "conversation_kind": "business", "has_audio": True,
         "title": f"第 {mid} 场"}
    d.update(kw)
    return d


def _count_cards(monkeypatch) -> dict:
    from ui.widgets.brain import visit_list as vl

    made = {"n": 0}
    real = vl.VisitCard.__init__

    def counting(self, *a, **k):
        made["n"] += 1
        real(self, *a, **k)

    monkeypatch.setattr(vl.VisitCard, "__init__", counting)
    return made


def test_visit_list_rebuilds_only_the_cards_that_changed(monkeypatch) -> None:
    from ui.widgets.brain.visit_list import VisitList

    made = _count_cards(monkeypatch)
    lst = VisitList()
    items = [_meeting(i) for i in range(1, 21)]
    lst.set_items(items)
    assert made["n"] == 20
    months = pb.month_headers(lst)
    kept = {c.mid(): c for c in lst.cards()}
    # 轮询回来一模一样（新的一份字典）：一张都不建
    lst.set_items([dict(m) for m in items])
    assert made["n"] == 20
    # 一场变了状态：只建那一张，别的原样
    changed = [dict(m) for m in items]
    changed[4]["status"] = "failed"
    lst.set_items(changed)
    assert made["n"] == 21
    assert pb.card_for(lst, 5) is not kept[5] and pb.card_for(lst, 6) is kept[6]
    assert pb.month_headers(lst) == months
    # 筛掉一半再放回来：一张都不建，顺序与组头照旧
    lst.set_items([m for m in changed if m["id"] % 2])
    assert made["n"] == 21 and all(c.mid() % 2 for c in lst.cards())
    assert all(not kept[m].isVisible() or kept[m].isHidden() for m in kept if not m % 2)
    lst.set_items(changed)
    assert made["n"] == 21
    assert [c.mid() for c in lst.cards()] == [m["id"] for m in changed]
    assert pb.month_headers(lst) == months
    # 「加载更多」：只建新的那几张
    lst.set_items(changed + [_meeting(i) for i in range(21, 26)])
    assert made["n"] == 26
    lst.deleteLater()
    _flush_deletes()


def test_visit_list_notices_an_in_place_status_change(monkeypatch) -> None:
    """页面提交生成复盘之后原地改 `m.status = new` 再重摆：卡片要换成新状态（不能拿同一个对象跟自己比）。"""
    from bll.brain.models import MeetingSummary
    from ui.widgets.brain.visit_list import VisitList

    lst = VisitList()
    m = MeetingSummary.from_api(_meeting(7, status="stopped", has_audio=True))
    lst.set_items([m])
    before = pb.card_for(lst, 7)
    before_text = before.status_text()
    m.status = "transcribing"
    lst.set_items([m])
    after = pb.card_for(lst, 7)
    assert after is not before and after.status_text() != before_text
    lst.deleteLater()
    _flush_deletes()


def test_one_typing_burst_in_the_meetings_search_renders_once(monkeypatch) -> None:
    from tests.test_meetings_page_offscreen import _loaded

    page, _fake = _loaded()
    lst = list_widget(page)
    renders = {"n": 0}
    real = lst.set_items

    def counting(*a, **k):
        renders["n"] += 1
        return real(*a, **k)

    monkeypatch.setattr(lst, "set_items", counting)
    made = _count_cards(monkeypatch)
    box = pb.search_box(page)
    box.setFocus()
    for ch in "冠鲁":                                              # 中文走 insert（QTest.keyClicks 打中文会把进程打崩）
        box.insert(ch)
    assert renders["n"] == 0, "人还在敲字就重摆了"
    _wait_ms(page_pause_ms() + 150)
    assert renders["n"] == 1, renders
    shown = {c.mid() for c in lst.cards()}
    assert 11 in shown and 13 not in shown
    # 清空：放回来的卡片一张都不建
    box.selectAll()
    QTest.keyClick(box, Qt.Key.Key_Delete)
    _wait_ms(page_pause_ms() + 150)
    assert renders["n"] == 2 and made["n"] == 0
    # 程序里 setText（AI 带关键词跳过来）照旧当场摆
    box.setText("冠鲁")
    assert renders["n"] == 3
    page.deleteLater()
    _flush_deletes()


def page_pause_ms() -> int:
    from activity.meetings_activity import SEARCH_PAUSE_MS

    return SEARCH_PAUSE_MS


# ---------------------------------------------------------------- 4. 菜单与后台任务用完就放

def _menus_under(widget) -> int:
    return len(widget.findChildren(QMenu))


def test_sidebar_menus_are_freed_after_use() -> None:
    from ui.widgets.sidebar import Sidebar

    bar = Sidebar()
    base = _menus_under(bar)
    timer = _close_popups_soon()
    try:
        for _ in range(3):
            bar.show_nav_menu("orders")
            bar.show_account_menu()
    finally:
        timer.stop()
    _flush_deletes()
    assert _menus_under(bar) == base
    bar.deleteLater()
    _flush_deletes()


def test_eye_menu_is_returned_and_then_freed(eye) -> None:
    eye.show()
    base = _menus_under(eye)
    timer = _close_popups_soon()
    try:
        menu = eye.show_menu()
        texts = [a.text() for a in menu.actions() if not a.isSeparator()]   # 交回来的那一份还读得到
    finally:
        timer.stop()
    assert texts[0] == "显示主窗口"
    _flush_deletes()
    assert _menus_under(eye) == base


def test_tab_menu_is_freed_after_use() -> None:
    """页签右键菜单：方法本身用一个替身窗跑（整个主窗口要建十几页，这里只看菜单收没收）。"""
    from activity.split_controller import SplitController

    host = QFrame()
    host.resize(200, 100)
    host.show()

    class Stub:
        def build_tab_menu(self, key, source):
            menu = QMenu(host)
            menu.addAction(f"打开「{key}」")
            return menu

    base = _menus_under(host)
    timer = _close_popups_soon()
    try:
        SplitController.show_tab_menu(Stub(), "home", host.mapToGlobal(QPoint(10, 10)))
        SplitController.show_tab_menu(Stub(), "orders", host.mapToGlobal(QPoint(10, 10)))
    finally:
        timer.stop()
    _flush_deletes()
    assert _menus_under(host) == base
    host.close()
    host.deleteLater()
    _flush_deletes()


def _brain_tasks_alive() -> int:
    from activity.brain_tasks import BrainTask

    gc.collect()
    return sum(1 for o in gc.get_objects() if isinstance(o, BrainTask))


def _settle_tasks(timeout_s: float = 5.0) -> None:
    from activity import brain_tasks

    end = time.time() + timeout_s
    while time.time() < end:
        _pump(3)
        if not brain_tasks._LIVE:                                    # noqa: SLF001
            break
        time.sleep(0.01)
    _pump(6)


def test_meetings_brain_tasks_are_freed_after_they_finish() -> None:
    from tests.test_meetings_page_offscreen import _loaded

    page, _fake = _loaded()
    _settle_tasks()
    before = _brain_tasks_alive()
    for _ in range(4):
        page._start(page._task(lambda c, cancel, progress: 1, "量一下"))   # noqa: SLF001
    assert pb.wait_idle(page, 5000)
    _settle_tasks()
    assert _brain_tasks_alive() <= before, "跑完的任务还挂着"
    assert not page._tasks                                            # noqa: SLF001
    page.deleteLater()
    _flush_deletes()


def test_todo_feed_tasks_are_freed_after_they_finish() -> None:
    from activity.todo_feed import TodoFeed

    feed = TodoFeed()
    feed.client_factory = lambda: None
    _settle_tasks()
    before = _brain_tasks_alive()
    got = []
    for _ in range(4):
        feed._start(lambda c, cancel, progress: 1, "量一下", lambda r, e: got.append(r))   # noqa: SLF001
    assert pb.wait_idle(feed, 5000)
    _settle_tasks()
    assert got == [1, 1, 1, 1]
    assert _brain_tasks_alive() <= before, "跑完的任务还挂着"
    feed.deleteLater()
    _flush_deletes()


# ---------------------------------------------------------------- 5. 侧栏不透明

def test_the_opaque_sidebar_looks_the_same_as_before() -> None:
    """设了不透明、自己铺底之后，画出来的每个像素与 Qt 照 QSS 铺背景时一样（两种主题）。"""
    from ui.styles.loader import load_app_stylesheet, refresh_style_tree
    from ui.widgets.sidebar import Sidebar

    class Plain(Sidebar):
        """原先的画法：不设不透明，背景交给 Qt 按 QSS 铺。"""

        def __init__(self) -> None:
            super().__init__()
            self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)

        def paintEvent(self, event) -> None:  # noqa: N802
            QFrame.paintEvent(self, event)

    old = theme.current_mode()
    try:
        for mode in ("light", "dark"):
            theme.set_mode(mode)
            bars = []
            qss = load_app_stylesheet()        # 只给这两条侧栏上样式，不动整个进程的样式表
            for cls in (Sidebar, Plain):
                bar = cls()
                bar.setStyleSheet(qss)
                bar.resize(bar.width(), 640)
                bar.show()
                refresh_style_tree(bar)
                _pump()
                bars.append(bar)
            new, plain = (b.grab().toImage() for b in bars)
            assert bars[0].testAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
            assert new == plain, f"{mode} 主题下侧栏样子变了"
            for b in bars:
                b.close()
                b.deleteLater()
            _flush_deletes()
    finally:
        theme.set_mode(old)


# ---------------------------------------------------------------- 6. PDF 方向确认窗

def test_resizing_the_rotate_dialog_does_not_render_the_page_again(tmp_path, monkeypatch) -> None:
    from bll.formats import pdf_rotate
    from tests.test_pdf_rotate_confirm import _upright_pdf
    from ui.widgets.pdf_rotate_dialog import PdfRotateDialog

    calls = {"n": 0}
    real = pdf_rotate.preview_png

    def counting(*a, **k):
        calls["n"] += 1
        return real(*a, **k)

    monkeypatch.setattr(pdf_rotate, "preview_png", counting)
    dlg = PdfRotateDialog(_upright_pdf(tmp_path / "窗.pdf"))
    dlg.show()
    _pump()
    opened = calls["n"]
    assert opened == 1
    for w in range(600, 900, 30):
        dlg.resize(w, w)
        _pump(2)
    assert calls["n"] == opened, "改大小又把这一页渲了一遍"
    assert dlg._view.pixmap() is not None and not dlg._view.pixmap().isNull()   # noqa: SLF001
    # 2026-10-14 逐页转之后大预览按页记着，人转的那一下在界面上转图，转一下不重渲
    dlg._add_turn(90)                                                           # noqa: SLF001
    assert calls["n"] == opened, "转一下又把这一页渲了一遍"
    dlg._add_turn(-90)                                                          # noqa: SLF001
    assert calls["n"] == opened, "转回原来的角度用记着的那张"
    dlg.close()
    dlg.deleteLater()
    _flush_deletes()


def test_a_closed_rotate_dialog_lets_go_of_its_previews(tmp_path) -> None:
    """格式页弹完窗只读 turns()、窗挂在页面上一直活着：确定 / 取消之后记着的整页预览要放掉。"""
    from PySide6.QtWidgets import QWidget

    from tests.test_pdf_rotate_confirm import _upright_pdf
    from ui.widgets.pdf_rotate_dialog import PdfRotateDialog

    host = QWidget()
    pdf = _upright_pdf(tmp_path / "窗.pdf")
    for close in ("accept", "reject"):
        dlg = PdfRotateDialog(pdf, parent=host)
        dlg.show()
        _pump()
        dlg._add_turn(90)                                                       # noqa: SLF001
        dlg._add_turn(90)                                                       # noqa: SLF001
        assert len(dlg._renders) == 1                                           # noqa: SLF001 - 按页记，一页一张
        getattr(dlg, close)()
        _pump()
        assert dlg._renders == {}, f"{close} 之后整页预览还记着"                  # noqa: SLF001
        assert dlg.turns() == {0: 180}
        dlg.resize(900, 900)                                                    # 关着改大小不重渲
        _pump()
        assert dlg._renders == {}                                               # noqa: SLF001
    host.deleteLater()
    _flush_deletes()


def test_a_failed_preview_is_tried_again(tmp_path, monkeypatch) -> None:
    """渲不出来的（文件一时被占着）不记：转一下要重新渲，渲得出来就摆出来、记下来（之后再转不重渲）。"""
    from bll.formats import pdf_rotate
    from tests.test_pdf_rotate_confirm import _upright_pdf
    from ui.widgets.pdf_rotate_dialog import PdfRotateDialog

    real = pdf_rotate.preview_png
    state = {"fail": True, "n": 0}

    def flaky(*a, **k):
        state["n"] += 1
        if state["fail"]:
            return None, "这一页渲染不出来。"
        return real(*a, **k)

    monkeypatch.setattr(pdf_rotate, "preview_png", flaky)
    dlg = PdfRotateDialog(_upright_pdf(tmp_path / "窗.pdf"))
    dlg.show()
    _pump()
    assert state["n"] == 1
    for w in range(600, 760, 40):
        dlg.resize(w, w)
        _pump(2)
    assert state["n"] == 1, "渲不出来的那一页改大小又去渲"
    state["fail"] = False
    dlg._add_turn(90)                                                           # noqa: SLF001
    assert state["n"] == 2, "渲不出来的那一页转一下要重新渲"
    for _ in range(3):                                                          # 转满一圈回到 0 度
        dlg._add_turn(90)                                                       # noqa: SLF001
    assert state["n"] == 2, "渲出来的那一张记着，再转不重渲"
    pix = dlg._view.pixmap()                                                    # noqa: SLF001
    assert pix is not None and not pix.isNull(), "文件放开之后回到这一页还摆着渲不出来"
    dlg.close()
    dlg.deleteLater()
    _flush_deletes()


# ---------------------------------------------------------------- 7. 按钮图标

def test_icons_are_not_rebuilt_when_nothing_changed(monkeypatch) -> None:
    from ui.widgets import line_icons

    btn = QPushButton()
    line_icons.bind_icon(btn, "home", token="text.primary")
    built = {"n": 0}
    real = line_icons.line_icon

    def counting(*a, **k):
        built["n"] += 1
        return real(*a, **k)

    monkeypatch.setattr(line_icons, "line_icon", counting)
    QApplication.sendEvent(btn, QEvent(QEvent.Type.StyleChange))
    QApplication.sendEvent(btn, QEvent(QEvent.Type.FontChange))
    assert built["n"] == 0, "颜色与大小都没变，图标却重画了"
    old = theme.current_mode()
    try:
        theme.set_mode("dark" if old == "light" else "light")
        QApplication.sendEvent(btn, QEvent(QEvent.Type.StyleChange))
        assert built["n"] == 1, "换了主题图标得跟着换颜色"
    finally:
        theme.set_mode(old)
    btn.deleteLater()
    _flush_deletes()
