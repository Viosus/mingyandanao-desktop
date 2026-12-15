"""首页「待办事项」那一条（ui/widgets/todo_bar.py + activity/home_activity.py 那几段，2026-09-27 S5 #5，离屏）。

锁：
1. 行按种类摆标签（卡住 / 会后 / 手写）、角标写未完成的数、0 时藏；清单在自己里面滚（一屏 `visible_rows` 条那么高），
   最多摆 `max_rows` 条，多的收成一颗「还有 N 条」、点了去「待办」页（2026-12-12 用户第 7 条）；
2. 勾选框只给能勾的（会后 / 手写），删除键只给手写的；
3. 加号 → 输入框 → 回车发 `added`、Esc 取消；删除发 `removed`；
4. 收起 / 展开那枚图标键：点了发 `toggled` 并记进 ui.yaml `home.todos.collapsed`；程序自己 `set_collapsed`
   不发、不写；
5. 点一行 / 回车发 `activated`，空格勾；右键一行弹「修改… / 完成 / 清掉提醒时间 / 去会话记录 / 删除」；
6. 页面：条摆在提示那行与「订单文件夹」表头之间；单独建只写「没有待办」、零 IO；首页只有这一个滚动区（不包着网格）；
   带 `target` 的去那一页、壳层回的话写在下面；**没去处、能改的开「改待办」小窗，点一下不再等于勾掉它**（2026-12-12）；
   勾 / 记 / 删 / 改交给数据那边、按种类挑方法，改没成照实说「这条待办没改成。」；
7. 文字纯文字（图形记号、Markdown 记号一个都没有）。

数据那一份（`activity/todo_feed.py`）是另一组同时在写的，这里用一个同接口的小替身 `FakeFeed`。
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

from PySide6.QtCore import QObject, QPoint, Qt, Signal  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QScrollArea  # noqa: E402

from activity.home_activity import HomeActivity  # noqa: E402
from bll.todos.model import TodoItem  # noqa: E402
from ui.widgets import todo_bar as tb  # noqa: E402
from ui.widgets.todo_bar import TodoBar  # noqa: E402
from tests import probes_shell as ps  # noqa: E402
from tests import probes_brain as pb  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])

_PAGES = ("chat", "home", "orders", "format", "check", "kb", "settings")


class FakeFeed(QObject):
    """数据那一份的替身：接口与 `activity/todo_feed.py` 约定的一模一样，做了什么记在 `calls` 里。"""

    changed = Signal()
    busy_changed = Signal(bool)
    key_moved = Signal(str, str)

    def __init__(self, items=(), note: str = "") -> None:
        super().__init__()
        self._items = list(items)
        self._note = note
        self.calls: list = []
        #: `update_manual` 回什么（False = 数据那边没改成）
        self.update_ok = True

    def items(self):
        return list(self._items)

    def note(self) -> str:
        return self._note

    def add_manual(self, title: str) -> TodoItem:
        item = TodoItem("manual", f"manual:{len(self._items) + 1}", title, created_at="2026-09-27 10:00:00")
        self._items.insert(0, item)
        self.calls.append(("add_manual", title))
        self.changed.emit()
        return item

    def set_manual_done(self, key: str, done: bool) -> None:
        self.calls.append(("set_manual_done", key, done))
        self._mark(key, done)

    def remove_manual(self, key: str) -> None:
        self.calls.append(("remove_manual", key))
        self._items = [t for t in self._items if t.key != key]
        self.changed.emit()

    def update_manual(self, key: str, *, title=None, remind_at=None) -> bool:
        self.calls.append(("update_manual", key, title, remind_at))
        if not self.update_ok:
            return False
        for t in self._items:
            if t.key == key:
                if title is not None:
                    t.title = title
                if remind_at is not None:
                    t.remind_at = remind_at
        self.changed.emit()
        return True

    def set_meeting_done(self, key: str, done: bool) -> None:
        self.calls.append(("set_meeting_done", key, done))
        self._mark(key, done)

    def refresh_meetings(self, force: bool = False) -> None:
        self.calls.append(("refresh_meetings", force))

    def _mark(self, key: str, done: bool) -> None:
        for t in self._items:
            if t.key == key:
                t.done = done
        self.changed.emit()

    def set_items(self, items, note: str = "") -> None:
        self._items = list(items)
        self._note = note
        self.changed.emit()


def _visit(i: int = 1, **kw) -> TodoItem:
    """一条带去处的会后待办（2026-10-12「单子卡在哪一步」那一种拿掉了，带去处的只剩会后的：点它去会话记录那一场）。"""
    kw.setdefault("target", ("meetings", {"meeting_id": i}))
    return TodoItem("meeting", f"meeting:9{i}:2", f"回访 JX-{i:03d}", "有 2 处要跟进", **kw)


def _manual(i: int = 1, **kw) -> TodoItem:
    return TodoItem("manual", f"manual:{i}", f"给米兰之窗回电话 {i}", created_at=f"2026-09-27 10:0{i}:00", **kw)


def _meeting(i: int = 1, **kw) -> TodoItem:
    return TodoItem("meeting", f"meeting:{i}:1", f"发报价单 {i}", "9 月 28 日前", when=f"2026-09-2{i}", **kw)


def _shown(bar: TodoBar) -> TodoBar:
    bar.resize(640, 400)
    bar.show()
    for _ in range(4):
        _app.processEvents()
    return bar


@pytest.fixture
def bar():
    return _shown(TodoBar())


@pytest.fixture
def home():
    page = HomeActivity()
    page._exec_dialogs = False                         # noqa: SLF001
    page._prompt._exec_dialogs = False                 # noqa: SLF001
    page.available_pages = _PAGES
    page.rebuild_actions()
    return page


def _bound(home, items=(), note: str = "") -> FakeFeed:
    feed = FakeFeed(items, note)
    home.bind_todo_feed(feed)
    return feed


# ---------------------------------------------------------------- 条本身

def test_rows_show_kind_tags_and_the_badge_counts_open_items(bar) -> None:
    bar.set_items([_visit(), _manual(), _meeting(done=True)], "")
    rows = bar.rows()
    # 2026-10-12 起只有两种：会后 / 手写（「卡住 / 进行中」那一种拿掉了）
    assert [ps.tag_text(r) for r in rows] == ["会后", "手写", "会后"]
    tags = [r.findChild(QLabel, "homeTodoTag") for r in bar.rows()]
    assert all(t.property("blocked") is None for t in tags)
    assert [pb.title_text(r) for r in rows] == ["回访 JX-001", "给米兰之窗回电话 1", "发报价单 1"]
    assert bar._badge.text() == "2" and not bar._badge.isHidden()      # noqa: SLF001 - 做完的不算
    assert bar.open_count() == 2
    assert bar._empty.isHidden(), "有条目就不写「没有待办」"              # noqa: SLF001
    # 说明在悬停里（一行放不下时人还看得到全文）
    assert rows[0].toolTip() == "有 2 处要跟进"


def test_the_badge_hides_at_zero_and_the_empty_line_is_one_short_sentence(bar) -> None:
    assert bar._badge.isHidden()                                       # noqa: SLF001
    assert not bar._empty.isHidden() and bar._empty.text() == "没有待办"  # noqa: SLF001
    bar.set_items([_manual(done=True)], "")
    assert bar._badge.isHidden(), "全做完了角标不写 0"                     # noqa: SLF001
    assert bar._empty.isHidden()                                       # noqa: SLF001


def test_a_note_replaces_the_empty_line_because_unfetched_is_not_none(bar) -> None:
    bar.set_items([], "会后待办没拉到：还没登录公司账号")
    assert bar._empty.isHidden(), "拉不到不等于没有"                      # noqa: SLF001
    assert not bar._note.isHidden() and bar.note_text() == "会后待办没拉到：还没登录公司账号"  # noqa: SLF001
    bar.set_items([], "")
    assert bar._note.isHidden() and not bar._empty.isHidden()          # noqa: SLF001


def test_rows_go_up_to_max_and_the_rest_is_one_clickable_line(bar) -> None:
    """2026-12-12：最多摆 `max_rows` 条（缺省 100），再多才收成「还有 N 条」，点它发 `more_requested`（首页去「待办」页）。"""
    assert (tb.VISIBLE_ROWS, tb.MAX_ROWS) == (8, 100)
    bar.set_items([_manual(i) for i in range(1, 11)], "")
    assert len(bar.rows()) == 10 and bar._more.isHidden(), "十条都摆出来，在清单里面滚"   # noqa: SLF001
    asked = []
    bar.more_requested.connect(lambda: asked.append(True))
    bar.set_limits(8, 8)
    assert len(bar.rows()) == 8
    more = bar._more                                                   # noqa: SLF001
    assert not more.isHidden() and more.text() == "还有 2 条"
    assert bar.open_count() == 10, "角标数的是全部，不只是摆出来的那几条"
    more.click()
    assert asked == [True]
    bar.set_items([_manual(1)], "")
    assert more.isHidden() and len(bar.rows()) == 1
    bar.set_limits(1, 1)
    assert (bar._visible_rows, bar._max_rows) == (3, 3), "一屏至少露出三条（铁律 13）"   # noqa: SLF001


def test_both_kinds_get_a_check_box_and_only_manual_gets_a_trash(bar) -> None:
    bar.set_items([_manual(), _meeting()], "")
    manual, meeting = bar.rows()
    assert isinstance(ps.check_box(manual), QCheckBox) and manual.remove_button() is not None
    assert isinstance(ps.check_box(meeting), QCheckBox) and meeting.remove_button() is None
    assert manual.remove_button().toolTip() == "删掉这条待办"
    assert all(r.focusPolicy() == Qt.FocusPolicy.StrongFocus for r in bar.rows()), "每一行能 Tab 到"


def test_plus_reveals_the_editor_and_enter_adds(bar) -> None:
    added = []
    bar.added.connect(added.append)
    editor = ps.add_editor(bar)
    # 占位只写字段名本身（2026-09-28 铁律 12：不教「回车记下」）
    assert editor.isHidden() and editor.placeholderText() == "待办"
    ps.add_button(bar).click()
    assert not editor.isHidden()
    editor.setText("  给冠鲁发对账单  ")
    QTest.keyClick(editor, Qt.Key.Key_Return)
    assert added == ["给冠鲁发对账单"], "记的是去掉首尾空白的那句"
    assert editor.isHidden() and editor.text() == "", "记完框收起来、清空"


def test_enter_on_an_empty_editor_adds_nothing_and_escape_cancels(bar) -> None:
    added = []
    bar.added.connect(added.append)
    ps.add_button(bar).click()
    QTest.keyClick(ps.add_editor(bar), Qt.Key.Key_Return)
    assert added == [] and ps.add_editor(bar).isHidden()
    ps.add_button(bar).click()
    ps.add_editor(bar).setText("写到一半")
    QTest.keyClick(ps.add_editor(bar), Qt.Key.Key_Escape)
    assert added == [] and ps.add_editor(bar).isHidden() and ps.add_editor(bar).text() == ""


def test_adding_works_while_collapsed(bar) -> None:
    """输入框在表头下面、清单上面：收起着也记得了。"""
    added = []
    bar.added.connect(added.append)
    bar.set_collapsed(True)
    ps.add_button(bar).click()
    assert not ps.add_editor(bar).isHidden() and bar._body.isHidden()  # noqa: SLF001
    ps.add_editor(bar).setText("收起着记一条")
    QTest.keyClick(ps.add_editor(bar), Qt.Key.Key_Return)
    assert added == ["收起着记一条"]


def test_trash_emits_removed_with_the_key(bar) -> None:
    removed = []
    bar.removed.connect(removed.append)
    bar.set_items([_manual(3)], "")
    bar.rows()[0].remove_button().click()
    assert removed == ["manual:3"]


def test_the_check_box_and_the_space_key_emit_done_changed(bar) -> None:
    got = []
    bar.done_changed.connect(lambda k, d: got.append((k, d)))
    bar.set_items([_manual(), _meeting(done=True)], "")
    manual, meeting = bar.rows()
    ps.check_box(manual).click()
    assert got == [("manual:1", True)]
    QTest.keyClick(meeting, Qt.Key.Key_Space)
    assert got[-1] == ("meeting:1:1", False), "空格 = 勾 / 取消勾"


def test_click_and_enter_activate_the_row(bar) -> None:
    hit = []
    bar.activated.connect(hit.append)
    bar.set_items([_visit(), _manual()], "")
    visit, manual = bar.rows()
    QTest.mouseClick(visit, Qt.MouseButton.LeftButton)
    assert [h.key for h in hit] == ["meeting:91:2"]
    QTest.keyClick(manual, Qt.Key.Key_Return)
    assert [h.key for h in hit] == ["meeting:91:2", "manual:1"]
    assert hit[0] is bar.items()[0], "发的是那一条本身"


def test_the_toggle_is_an_icon_key_that_emits_only_when_clicked(bar) -> None:
    toggled = []
    bar.toggled.connect(toggled.append)
    btn = ps.toggle_button(bar)
    assert btn.text() == "" and ps.icon_name(btn) == "chevron-up"
    assert btn.toolTip() == "收起待办" and btn.accessibleName() == "收起待办"
    btn.click()
    assert toggled == [True] and ps.is_collapsed(bar) and bar._body.isHidden()  # noqa: SLF001
    assert ps.icon_name(btn) == "chevron-down" and btn.toolTip() == "展开待办"
    assert not bar._title.isHidden() and not ps.add_button(bar).isHidden(), "收起了表头还在"  # noqa: SLF001
    btn.click()
    assert toggled == [True, False] and not ps.is_collapsed(bar)
    # 程序自己摆的那一下不发（开机按配置摆不该写盘）
    bar.set_collapsed(True)
    assert toggled == [True, False] and ps.is_collapsed(bar)


def test_busy_spins_the_header_and_stops_cleanly(bar) -> None:
    assert not bar.is_busy()
    bar.set_busy(True)
    assert bar.is_busy() and bar._spinner._timer.isActive()           # noqa: SLF001
    bar.set_busy(False)
    assert not bar.is_busy() and not bar._spinner._timer.isActive()   # noqa: SLF001


def test_the_list_scrolls_inside_the_bar_and_item_of_finds_by_key(bar) -> None:
    """2026-12-12 用户第 7 条「待办显示的地方太小，有时滚不动」：清单装在条自己的滚动区里，一屏 `visible_rows` 条那么高，
    多的在里面滚；重摆时滚到哪儿照留。"""
    bar.resize(640, 900)
    bar.set_items([_manual(i) for i in range(1, 31)], "")
    for _ in range(4):
        _app.processEvents()
    scrolls = bar.findChildren(QScrollArea)
    assert [w.objectName() for w in scrolls] == ["homeTodoScroll"]
    scroll = scrolls[0]
    rows = bar.rows()
    row_h = rows[0].sizeHint().height()
    assert len(rows) == 30
    assert scroll.height() < row_h * 10, "一屏只露出八条那么高（再露一截下一条）"
    vbar = scroll.verticalScrollBar()
    assert vbar.maximum() > 0, "多的在条里面滚得动"
    vbar.setValue(vbar.maximum() // 2)
    kept = vbar.value()
    bar.set_items([_manual(i) for i in range(1, 32)], "")            # 多了一条：行重建
    for _ in range(4):
        _app.processEvents()
    assert vbar.value() == kept, "重摆时滚到哪儿照留"
    assert bar.item_of("manual:31").title == "给米兰之窗回电话 31"
    assert bar.item_of("manual:99") is None
    bar.set_items([], "")
    assert scroll.isHidden(), "一条都没有：清单那一块藏起来"


def _in_view(bar: TodoBar, row) -> bool:
    vp = bar._scroll.viewport()                                        # noqa: SLF001
    top = row.mapTo(vp, row.rect().topLeft()).y()
    return top >= 0 and top + row.height() <= vp.height()


def test_a_rebuild_keeps_the_scroll_and_the_focused_row_in_view(bar) -> None:
    """复核实跑（2026-12-12）：焦点在清单深处一行时重摆，原先 `ensureWidgetVisible` 拿新行还没排版的缺省位置算，
    把清单整个拽回顶上、焦点那一行滚出眼外。现在滚到哪儿照留，焦点那一行原先在眼里就还在眼里；
    原先就滚出去了的不拽回去。"""
    bar.resize(640, 900)
    items = [_manual(i) for i in range(1, 21)]
    bar.set_items(items, "")
    for _ in range(4):
        _app.processEvents()
    vbar = bar._scroll.verticalScrollBar()                             # noqa: SLF001
    vbar.setValue(vbar.maximum())
    _app.processEvents()
    kept = vbar.value()
    deep = bar.rows()[17]                                              # 第 18 条：滚到底时在眼里
    assert _in_view(bar, deep)
    deep.setFocus(Qt.FocusReason.OtherFocusReason)
    _app.processEvents()
    edited = [TodoItem("manual", t.key, t.title + "（改过）", created_at=t.created_at)
              if t.key == deep.item.key else t for t in items]
    bar.set_items(edited, "")                                          # 改了焦点那一行：行重建
    for _ in range(4):
        _app.processEvents()
    focus = QApplication.focusWidget()
    assert getattr(focus, "item", None) is not None and focus.item.key == "manual:18"
    assert vbar.value() == kept, "滚到哪儿照留，没被拽回顶上"
    assert _in_view(bar, focus), "焦点那一行还在眼里"
    vbar.setValue(vbar.maximum() // 2)
    _app.processEvents()
    kept = vbar.value()
    shown = [r for r in bar.rows() if _in_view(bar, r)]
    shown[-1].setFocus(Qt.FocusReason.OtherFocusReason)
    key = shown[-1].item.key
    _app.processEvents()
    bar.set_items([t for t in edited if t.key != "manual:20"], "")   # 摘掉下面的另一条
    for _ in range(4):
        _app.processEvents()
    focus = QApplication.focusWidget()
    assert focus.item.key == key and vbar.value() == kept and _in_view(bar, focus)
    vbar.setValue(vbar.maximum())
    _app.processEvents()
    bar.rows()[0].setFocus(Qt.FocusReason.OtherFocusReason)          # 焦点在顶上那一条、早已滚出眼外
    _app.processEvents()
    kept = vbar.value()
    bar.set_items([t for t in edited if t.key not in ("manual:20", "manual:19")], "")
    for _ in range(4):
        _app.processEvents()
    assert vbar.value() == min(kept, vbar.maximum()) and vbar.value() > 0, "原先不在眼里的焦点行不把清单拽回去"


def test_the_bar_text_is_plain(bar) -> None:
    from tests.test_plain_text_ui import _offenders, _visible_texts

    bar.set_items([_visit(), _manual(), _meeting(done=True)], "会后待办没拉到：还没登录公司账号")
    ps.add_button(bar).click()
    pairs = _visible_texts(bar)
    for row in bar.rows():
        pairs.append(("读屏名", row.accessibleName()))
    assert not _offenders(pairs)
    src = (ROOT / "ui" / "widgets" / "todo_bar.py").read_text(encoding="utf-8")
    from tests.test_plain_text_ui import _pictograph_in

    assert not _pictograph_in(src), "模块里一个图形字符都不许有：加号 / 折角 / 垃圾桶是画的"


# ---------------------------------------------------------------- 页面

def test_the_bar_sits_between_the_note_and_the_folder_header(home) -> None:
    col = home._col                                                    # noqa: SLF001
    bar = home.todo_bar()
    assert isinstance(bar, TodoBar) and bar.objectName() == "homeTodoBar"
    i_note, i_bar = col.indexOf(home._note), col.indexOf(bar)         # noqa: SLF001
    assert i_note >= 0 and i_bar == i_note + 1
    # 2026-11-02 起表头那一行与网格装在一个壳里（`_folders_box`，岗位用不了「订单文件夹」时整块不摆）：
    # 紧接着的是那个壳，壳的第一行就是表头
    item = col.itemAt(i_bar + 1)
    box = item.widget()
    assert box is not None and box is home._folders_box               # noqa: SLF001
    head = box.layout().itemAt(0).layout()
    cap = next(lb for lb in home.findChildren(QLabel) if lb.text() == "订单文件夹")
    assert head is not None and head.indexOf(cap) >= 0, "紧接着就是「订单文件夹」那行表头"


def test_an_unbound_page_shows_no_todos_and_touches_nothing(home, monkeypatch) -> None:
    from bll.store import db

    def boom(*a, **k):
        raise AssertionError("单独建的首页为了待办连库了")

    monkeypatch.setattr(db, "connect", boom)
    bar = home.todo_bar()
    assert home.todo_feed() is None
    assert not bar._empty.isHidden() and bar._empty.text() == "没有待办"  # noqa: SLF001
    assert bar.rows() == [] and bar._badge.isHidden()                 # noqa: SLF001
    home.refresh()                                                    # 没接上：什么都不拉
    assert [w.objectName() for w in home.findChildren(QScrollArea)] == ["homeTodoScroll"], \
        "首页除了待办清单自己那一块，不再有别的滚动区"


def test_binding_lists_what_the_feed_has_and_follows_its_signals(home) -> None:
    feed = _bound(home, [_visit(), _manual()])
    bar = home.todo_bar()
    assert [ps.tag_text(r) for r in bar.rows()] == ["会后", "手写"]
    assert feed.calls == [], "绑上只接线，不拉会后待办"
    feed.set_items([_meeting()], "")
    assert [ps.tag_text(r) for r in bar.rows()] == ["会后"], "它发 changed 首页照着重摆"
    feed.busy_changed.emit(True)
    assert bar.is_busy()
    feed.busy_changed.emit(False)
    assert not bar.is_busy()
    home.refresh()
    assert ("refresh_meetings", False) in feed.calls, "进首页那一下拉一次，拉不拉由它按过期判"


def test_rebinding_drops_the_old_feed(home) -> None:
    old = _bound(home, [_manual(1)])
    new = _bound(home, [_manual(2)])
    assert home.todo_feed() is new
    old.set_items([_manual(3)], "")
    assert [pb.title_text(r) for r in home.todo_bar().rows()] == ["给米兰之窗回电话 2"], "老那份说什么都不听了"


def test_a_targeted_item_navigates_and_home_does_not_echo_the_ai_sentence(home) -> None:
    """点一条带去处的待办：去那一页。壳层回的那一句是目标页给 AI 的话（apply_params），
    2026-09-28 铁律 12 起不再写到首页那一行上——人已经站在那一页上了。"""
    calls = []
    home.navigate_handler = lambda page, params: calls.append((page, params)) or "已打开会话记录，停在 JX-001。"
    _bound(home, [_visit(1)])
    home.todo_bar().rows()[0].activated.emit(home.todo_bar().items()[0])
    assert calls == [("meetings", {"meeting_id": 1})]
    assert home._note.isHidden() and "JX-001" not in home._note.text()  # noqa: SLF001


def test_clicking_an_item_without_a_target_opens_the_edit_dialog(home) -> None:
    """2026-12-12 用户第 7 条「写了新的也不能修改」：点手写的那一条开「改待办」，**不再当勾了一下**
    （原先点一下就勾掉，首页只摆没做完的，那一条当场不见了）。AI 提的只改提醒：内容那一格只读。"""
    ai = TodoItem("manual", "meeting:7:3", "回访冠鲁", editable=False, remote=True)
    feed = _bound(home, [_manual(1), ai])
    bar = home.todo_bar()
    bar.activated.emit(bar.item_of("manual:1"))
    dlg = home._last_todo_dialog                                       # noqa: SLF001
    assert dlg is not None and dlg.windowTitle() == "改待办"
    assert not dlg.title.isReadOnly() and dlg.title.text() == "给米兰之窗回电话 1"
    assert not any(c[0] in ("set_manual_done", "set_meeting_done") for c in feed.calls), "点一下不勾"
    bar.activated.emit(bar.item_of("meeting:7:3"))
    assert home._last_todo_dialog.title.isReadOnly(), "AI 提的：只改提醒"  # noqa: SLF001
    said = home.apply_todo_edit("manual:1", "给米兰之窗回电话（改过）", "2026-12-13 09:00")
    assert said == "改好了，2026-12-13 09:00 提醒。"
    assert feed.calls[-1] == ("update_manual", "manual:1", "给米兰之窗回电话（改过）", "2026-12-13 09:00")
    said = home.apply_todo_edit("meeting:7:3", "想改内容", "")
    assert feed.calls[-1] == ("update_manual", "meeting:7:3", None, ""), "AI 提的不交内容"
    feed.update_ok = False
    assert home.apply_todo_edit("manual:1", "再改", "") == "这条待办没改成。", "没改成不说「改好了」"
    assert home._note.text() == "这条待办没改成。"                       # noqa: SLF001


def test_a_row_menu_names_its_items_and_reaches_the_feed(home) -> None:
    """一行右键：名字同「待办」页那一份，多一项「完成」；几项交给数据那边。"""
    feed = _bound(home, [_manual(1, remind_at="2026-12-01 09:00"), _visit(2)])
    bar = home.todo_bar()
    manual, visit = bar.item_of("manual:1"), bar.item_of("meeting:92:2")
    menu = bar.build_row_menu(manual)
    acts = [a for a in menu.actions() if not a.isSeparator()]
    assert [a.text() for a in acts] == ["修改…", "完成", "清掉提醒时间", "去会话记录", "删除"]
    assert [a.isEnabled() for a in acts] == [True, True, True, False, True]
    acts[1].trigger()
    assert feed.calls[-1] == ("set_manual_done", "manual:1", True)
    acts[2].trigger()
    assert feed.calls[-1] == ("update_manual", "manual:1", None, ""), "清掉提醒时间：内容不动"
    bar.build_row_menu(bar.item_of("manual:1")).actions()[-1].trigger()
    assert feed.calls[-1] == ("remove_manual", "manual:1")
    menu = bar.build_row_menu(visit)
    acts = [a for a in menu.actions() if not a.isSeparator()]
    assert [a.isEnabled() for a in acts] == [False, True, False, True, False], "会后的：只能勾、去会话记录"
    empty = [a for a in bar.build_row_menu(None).actions() if not a.isSeparator()]
    assert not any(a.isEnabled() for a in empty), "没给条目时几项全灰（自检从这里弹）"
    rows = []
    bar.menu_requested.connect(lambda item, pos: rows.append(item.key))
    bar.rows()[0].menu_requested.emit(bar.rows()[0].item, QPoint(1, 1))
    assert rows == [bar.rows()[0].item.key]


def test_the_row_menu_is_in_the_selftest_menu_gate() -> None:
    import inspect

    import main

    assert "show_todo_menu" in inspect.getsource(main.selftest_menu_targets)


def test_more_goes_to_the_todos_page_and_a_moved_key_keeps_focus(home) -> None:
    calls = []
    home.navigate_handler = lambda page, params: calls.append((page, params)) or ""
    feed = _bound(home, [_manual(i) for i in range(1, 4)])
    bar = home.todo_bar()
    bar.set_limits(3, 3)
    feed.set_items([_manual(i) for i in range(1, 6)], "")
    bar._more.click()                                                  # noqa: SLF001
    assert calls and calls[-1][0] == "todos"
    feed.key_moved.emit("manual:1", "manual:9")
    assert bar._aliases.get("manual:1") == "manual:9"                  # noqa: SLF001


def test_ticking_with_a_key_that_moved_while_the_menu_was_open(home) -> None:
    """复核（2026-12-12）：右键一条刚记下的（键 `pending:`），菜单开着时加的那一下回来换了真键；再点「完成」，
    菜单里攥着的是老键——原先首页按老键查不到种类就一声不响地返回。现在先转成真键再交出去；没成照实说。"""
    feed = _bound(home, [_manual(9)])
    feed.current_key = lambda key: {"pending:1": "manual:9"}.get(key, key)
    home._set_todo_done("pending:1", True)                             # noqa: SLF001
    assert feed.calls[-1] == ("set_manual_done", "manual:9", True)
    feed.set_manual_done = lambda key, done: False                     # 数据那边没记上
    home._set_todo_done("pending:2", True)                             # noqa: SLF001
    assert home._note.text() == "这条待办的勾没记住。"                     # noqa: SLF001


def test_check_add_and_remove_go_to_the_feed(home) -> None:
    feed = _bound(home, [_manual(1), _meeting(1)])
    bar = home.todo_bar()
    ps.check_box(bar.rows()[1]).click()
    assert feed.calls[-1] == ("set_meeting_done", "meeting:1:1", True)
    ps.add_button(bar).click()
    ps.add_editor(bar).setText("问冠鲁定金到了没")
    QTest.keyClick(ps.add_editor(bar), Qt.Key.Key_Return)
    assert ("add_manual", "问冠鲁定金到了没") in feed.calls
    assert pb.title_text(bar.rows()[0]) == "问冠鲁定金到了没", "记完立刻摆出来"
    bar.rows()[0].remove_button().click()
    assert feed.calls[-1] == ("remove_manual", "manual:3")
    assert [pb.title_text(r) for r in bar.rows()] == ["给米兰之窗回电话 1", "发报价单 1"]


def test_a_feed_that_cannot_list_says_so_instead_of_no_todos(home) -> None:
    feed = _bound(home, [_manual(1)])

    def boom():
        raise RuntimeError("库没开")

    feed.items = boom
    feed.changed.emit()
    bar = home.todo_bar()
    assert bar.rows() == [] and bar._empty.isHidden()                 # noqa: SLF001
    assert "列不出来" in bar.note_text()


def test_collapsing_persists_under_home_todos(home, monkeypatch) -> None:
    import bll.config as cfg

    written = []
    monkeypatch.setattr(cfg, "update_ui_config", lambda **patch: written.append(patch) or {})
    ps.toggle_button(home.todo_bar()).click()
    assert len(written) == 1 and written[0]["home"]["todos"]["collapsed"] is True
    ps.toggle_button(home.todo_bar()).click()
    assert written[-1]["home"]["todos"]["collapsed"] is False


def test_the_saved_collapsed_state_is_applied_at_build(monkeypatch) -> None:
    import activity.home_activity as ha

    monkeypatch.setattr(ha, "home_setting", lambda key: {"collapsed": True} if key == "todos" else None)
    page = HomeActivity()
    assert ps.is_collapsed(page.todo_bar())
    monkeypatch.setattr(ha, "home_setting", lambda key: {"collapsed": "yes"} if key == "todos" else None)
    assert not ps.is_collapsed(HomeActivity().todo_bar()), "只有真写着 true 才收起"


def test_the_code_default_and_the_template_agree_on_todos() -> None:
    from activity.home_actions import HOME_DEFAULT
    from tests.probes_shell import load_ui_template

    assert HOME_DEFAULT["todos"] == {"collapsed": False, "visible_rows": 8, "max_rows": 100}
    assert load_ui_template().get("home", {}).get("todos") == HOME_DEFAULT["todos"]
    assert (tb.VISIBLE_ROWS, tb.MAX_ROWS) == (HOME_DEFAULT["todos"]["visible_rows"], HOME_DEFAULT["todos"]["max_rows"])


@every_row(("raw", "want"), [
    ({"collapsed": False}, (8, 100)),                                   # 老机器那份只有 collapsed
    ({"visible_rows": 12, "max_rows": 40}, (12, 40)),
    ({"visible_rows": "很多", "max_rows": True}, (8, 100)),
    ({"visible_rows": 1, "max_rows": 100000}, (3, 500)),
])
def test_the_todo_limits_are_read_per_key(monkeypatch, raw, want) -> None:
    import activity.home_actions as ha

    monkeypatch.setattr(ha, "home_setting", lambda key: raw if key == "todos" else ha.HOME_DEFAULT[key])
    assert (ha.home_todos_int("visible_rows"), ha.home_todos_int("max_rows")) == want


def test_the_page_text_stays_plain_with_todos_bound(home) -> None:
    from tests.test_plain_text_ui import _offenders, _visible_texts

    _bound(home, [_visit(), _manual(), _meeting()], "会后待办没拉到：还没登录公司账号")
    ps.add_button(home.todo_bar()).click()
    assert not _offenders(_visible_texts(home))
