"""首页「待办事项」那一条（ui/widgets/todo_bar.py + activity/home_activity.py 那几段，2026-09-27 S5 #5，离屏）。

锁：
1. 行按种类摆标签（卡住 / 会后 / 手写）、角标写未完成的数、0 时藏；最多八行，多的收成「还有 N 条」；
2. 勾选框只给能勾的（会后 / 手写），删除键只给手写的；
3. 加号 → 输入框 → 回车发 `added`、Esc 取消；删除发 `removed`；
4. 收起 / 展开那枚图标键：点了发 `toggled` 并记进 ui.yaml `home.todos.collapsed`；程序自己 `set_collapsed`
   不发、不写；
5. 点一行 / 回车发 `activated`，空格勾；
6. 页面：条摆在提示那行与「订单文件夹」表头之间；单独建只写「没有待办」、零 IO；条里没有滚动区；
   带 `target` 的去那一页、壳层回的话写在下面；没去处的当勾；勾 / 记 / 删交给数据那边、按种类挑方法；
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

from PySide6.QtCore import QObject, Qt, Signal  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QScrollArea  # noqa: E402

from activity.home_activity import HomeActivity  # noqa: E402
from bll.todos.model import TodoItem  # noqa: E402
from ui.widgets import todo_bar as tb  # noqa: E402
from ui.widgets.todo_bar import TodoBar  # noqa: E402
from tests import probes_shell as ps  # noqa: E402

_app = QApplication.instance() or QApplication([])

_PAGES = ("chat", "home", "orders", "format", "check", "kb", "settings")


class FakeFeed(QObject):
    """数据那一份的替身：接口与 `activity/todo_feed.py` 约定的一模一样，做了什么记在 `calls` 里。"""

    changed = Signal()
    busy_changed = Signal(bool)

    def __init__(self, items=(), note: str = "") -> None:
        super().__init__()
        self._items = list(items)
        self._note = note
        self.calls: list = []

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


def _stage(i: int = 1, **kw) -> TodoItem:
    kw.setdefault("target", ("check", {"order_id": i}))
    return TodoItem("stage", f"stage:{i}", f"JX-{i:03d} 卡在核对", "有 2 处错误没处理", **kw)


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
    bar.set_items([_stage(), _manual(), _meeting(done=True)], "")
    rows = bar.rows()
    # 单子那种只有真卡住的才叫「卡住」（复核实跑：进行中带角标的也挂着黄色「卡住」，侧栏上它明明是进行中）
    assert [ps.tag_text(r) for r in rows] == ["进行中", "手写", "会后"]
    blocked = TodoItem(kind="stage", key="stage:check", title="核对：2 个错误", blocked=True)
    bar.set_items([blocked, _stage()], "")
    assert [ps.tag_text(r) for r in bar.rows()] == ["卡住", "进行中"]
    tags = [r.findChild(QLabel, "homeTodoTag") for r in bar.rows()]
    assert [t.property("blocked") for t in tags] == ["true", "false"]
    bar.set_items([_stage(), _manual(), _meeting(done=True)], "")
    rows = bar.rows()
    assert [r.title_text() for r in rows] == ["JX-001 卡在核对", "给米兰之窗回电话 1", "发报价单 1"]
    assert bar._badge.text() == "2" and not bar._badge.isHidden()      # noqa: SLF001 - 做完的不算
    assert bar.open_count() == 2
    assert bar._empty.isHidden(), "有条目就不写「没有待办」"              # noqa: SLF001
    # 说明在悬停里（一行放不下时人还看得到全文）
    assert rows[0].toolTip() == "有 2 处错误没处理"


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


def test_rows_cap_at_eight_and_the_rest_is_one_line(bar) -> None:
    bar.set_items([_manual(i) for i in range(1, 11)], "")
    assert len(bar.rows()) == tb.MAX_ROWS == 8
    assert not bar._more.isHidden() and bar._more.text() == "还有 2 条"   # noqa: SLF001
    assert bar.open_count() == 10, "角标数的是全部，不只是摆出来的八条"
    bar.set_items([_manual(1)], "")
    assert bar._more.isHidden() and len(bar.rows()) == 1               # noqa: SLF001


def test_only_toggleable_kinds_get_a_check_box_and_only_manual_gets_a_trash(bar) -> None:
    bar.set_items([_stage(), _manual(), _meeting()], "")
    stage, manual, meeting = bar.rows()
    assert ps.check_box(stage) is None and stage.remove_button() is None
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
    bar.set_items([_manual(), _meeting(done=True), _stage()], "")
    manual, meeting, stage = bar.rows()
    ps.check_box(manual).click()
    assert got == [("manual:1", True)]
    QTest.keyClick(meeting, Qt.Key.Key_Space)
    assert got[-1] == ("meeting:1:1", False), "空格 = 勾 / 取消勾"
    QTest.keyClick(stage, Qt.Key.Key_Space)
    assert len(got) == 2, "卡住那种没有勾选框，空格什么都不发"


def test_click_and_enter_activate_the_row(bar) -> None:
    hit = []
    bar.activated.connect(hit.append)
    bar.set_items([_stage(), _manual()], "")
    stage, manual = bar.rows()
    QTest.mouseClick(stage, Qt.MouseButton.LeftButton)
    assert [h.key for h in hit] == ["stage:1"]
    QTest.keyClick(manual, Qt.Key.Key_Return)
    assert [h.key for h in hit] == ["stage:1", "manual:1"]
    assert hit[0] is bar.items()[0], "发的是那一条本身"


def test_the_toggle_is_an_icon_key_that_emits_only_when_clicked(bar) -> None:
    toggled = []
    bar.toggled.connect(toggled.append)
    btn = ps.toggle_button(bar)
    assert btn.text() == "" and btn.icon_name() == "chevron-up"
    assert btn.toolTip() == "收起待办" and btn.accessibleName() == "收起待办"
    btn.click()
    assert toggled == [True] and ps.is_collapsed(bar) and bar._body.isHidden()  # noqa: SLF001
    assert btn.icon_name() == "chevron-down" and btn.toolTip() == "展开待办"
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


def test_the_bar_has_no_scroll_area_and_item_of_finds_by_key(bar) -> None:
    bar.set_items([_manual(i) for i in range(1, 11)], "")
    assert not bar.findChildren(QScrollArea)
    assert bar.item_of("manual:10").title == "给米兰之窗回电话 10", "摆不下的那几条也找得到"
    assert bar.item_of("manual:99") is None


def test_the_bar_text_is_plain(bar) -> None:
    from tests.test_plain_text_ui import _offenders, _visible_texts

    bar.set_items([_stage(), _manual(), _meeting(done=True)], "会后待办没拉到：还没登录公司账号")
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
    head = col.itemAt(i_bar + 1).layout()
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
    assert not home.findChildren(QScrollArea), "首页仍然只有网格滚"


def test_binding_lists_what_the_feed_has_and_follows_its_signals(home) -> None:
    feed = _bound(home, [_stage(), _manual()])
    bar = home.todo_bar()
    assert [ps.tag_text(r) for r in bar.rows()] == ["进行中", "手写"]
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
    assert [r.title_text() for r in home.todo_bar().rows()] == ["给米兰之窗回电话 2"], "老那份说什么都不听了"


def test_a_targeted_item_navigates_and_home_does_not_echo_the_ai_sentence(home) -> None:
    """点一条带去处的待办：去那一页。壳层回的那一句是目标页给 AI 的话（apply_params），
    2026-09-28 铁律 12 起不再写到首页那一行上——人已经站在那一页上了。"""
    calls = []
    home.navigate_handler = lambda page, params: calls.append((page, params)) or "已打开核对页，停在 JX-001。"
    _bound(home, [_stage(1)])
    home.todo_bar().rows()[0].activated.emit(home.todo_bar().items()[0])
    assert calls == [("check", {"order_id": 1})]
    assert home._note.isHidden() and "JX-001" not in home._note.text()  # noqa: SLF001


def test_an_item_without_a_target_toggles_and_a_stage_item_does_nothing(home) -> None:
    feed = _bound(home, [_manual(1), _meeting(2, done=True), _stage(3, target=None)])
    bar = home.todo_bar()
    bar.activated.emit(bar.item_of("manual:1"))
    assert feed.calls[-1] == ("set_manual_done", "manual:1", True)
    bar.activated.emit(bar.item_of("meeting:2:1"))
    assert feed.calls[-1] == ("set_meeting_done", "meeting:2:1", False), "按种类挑方法"
    n = len(feed.calls)
    bar.activated.emit(bar.item_of("stage:3"))
    assert len(feed.calls) == n, "卡住那种点了什么都不做"
    assert ps.check_box(bar.rows()[0]).isChecked(), "勾完照数据那边重摆，框上是记住的那一态"


def test_check_add_and_remove_go_to_the_feed(home) -> None:
    feed = _bound(home, [_manual(1), _meeting(1)])
    bar = home.todo_bar()
    ps.check_box(bar.rows()[1]).click()
    assert feed.calls[-1] == ("set_meeting_done", "meeting:1:1", True)
    ps.add_button(bar).click()
    ps.add_editor(bar).setText("问冠鲁定金到了没")
    QTest.keyClick(ps.add_editor(bar), Qt.Key.Key_Return)
    assert ("add_manual", "问冠鲁定金到了没") in feed.calls
    assert bar.rows()[0].title_text() == "问冠鲁定金到了没", "记完立刻摆出来"
    bar.rows()[0].remove_button().click()
    assert feed.calls[-1] == ("remove_manual", "manual:3")
    assert [r.title_text() for r in bar.rows()] == ["给米兰之窗回电话 1", "发报价单 1"]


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
    assert written == [{"home": {"todos": {"collapsed": True}}}]
    ps.toggle_button(home.todo_bar()).click()
    assert written[-1] == {"home": {"todos": {"collapsed": False}}}


def test_the_saved_collapsed_state_is_applied_at_build(monkeypatch) -> None:
    import activity.home_activity as ha

    monkeypatch.setattr(ha, "home_setting", lambda key: {"collapsed": True} if key == "todos" else None)
    page = HomeActivity()
    assert ps.is_collapsed(page.todo_bar())
    monkeypatch.setattr(ha, "home_setting", lambda key: {"collapsed": "yes"} if key == "todos" else None)
    assert not ps.is_collapsed(HomeActivity().todo_bar()), "只有真写着 true 才收起"


def test_the_code_default_and_the_template_agree_on_todos() -> None:
    from activity.home_actions import HOME_DEFAULT
    from bll.config import load_ui_template

    assert HOME_DEFAULT["todos"] == {"collapsed": False}
    assert load_ui_template().get("home", {}).get("todos") == HOME_DEFAULT["todos"]


def test_the_page_text_stays_plain_with_todos_bound(home) -> None:
    from tests.test_plain_text_ui import _offenders, _visible_texts

    _bound(home, [_stage(), _manual(), _meeting()], "会后待办没拉到：还没登录公司账号")
    ps.add_button(home.todo_bar()).click()
    assert not _offenders(_visible_texts(home))
