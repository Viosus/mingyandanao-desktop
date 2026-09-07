"""常用功能与索引栏（第 6 条）+ 常用功能的管理与储存（第 8 条）。

第 6 条原话：「给"常用功能和索引"做一个侧边栏，只不过展开的时候夹在 ai 会话界面
和功能界面中间」。第 8 条：「现在没有常用功能的设计和储存，可以专门做一个界面
管理常用功能」。

锁四件事：
1. 三栏 splitter 的收放组合互不干扰（对话×索引 = 4 种状态都要站得住）；
2. 索引树从库里长出来、点了真的跳（77 个客户的现实下按客户组织）；
3. `kb_entries.action_json` 终于有写入方：kb 页能绑页面，索引栏点了带参数跳；
4. `_ACTION_PAGES`（bll 侧）与 `KNOWN_PAGES`（UI 侧）两份名册不许分叉。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.store import db  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def win():
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _app.processEvents()
    return w


# ---------------------------------------------------------------- 三栏收放

def test_index_panel_sits_in_the_middle(win) -> None:
    """索引栏在对话与工作区**中间**（第 6 条原话），默认收起。"""
    assert win._split.count() == 3                    # noqa: SLF001
    assert win._split.widget(1) is win._index         # noqa: SLF001
    assert not win.is_index_open(), "索引栏该默认收起"
    assert win.is_chat_open(), "对话栏该默认展开"


def test_toggle_index_from_the_stage_bar(win) -> None:
    bar = win._stage_bar                              # noqa: SLF001
    assert bar._index_btn.text() == "索引"             # noqa: SLF001
    bar.index_toggled.emit()
    _app.processEvents()
    assert win.is_index_open()
    assert bar._index_btn.text() == "收起索引"         # noqa: SLF001
    bar.index_toggled.emit()
    _app.processEvents()
    assert not win.is_index_open()
    assert bar._index_btn.text() == "索引"             # noqa: SLF001


def test_four_column_combinations_do_not_squash_each_other(win) -> None:
    """对话×索引的四种组合都要站得住；**工作区开着时**不许被挤没。

    v0.4.1 起启动是对话独占（工作区宽 0 合法），所以先开一页再验组合。
    """
    win._go("check")                                  # noqa: SLF001
    _app.processEvents()
    combos = [(True, True), (False, True), (True, False), (False, False)]
    for chat_open, index_open in combos:
        if win.is_chat_open() != chat_open:
            win.toggle_chat()
        if win.is_index_open() != index_open:
            win.toggle_index()
        _app.processEvents()
        sizes = win._split.sizes()                    # noqa: SLF001
        assert win.is_chat_open() == chat_open, f"组合 {chat_open, index_open} 下对话状态错"
        assert win.is_index_open() == index_open, f"组合 {chat_open, index_open} 下索引状态错"
        assert sizes[2] > 400, f"组合 {chat_open, index_open} 把工作区挤没了:{sizes}"


def test_widths_are_remembered_across_toggles(win) -> None:
    win.toggle_index()
    win._split.setSizes([400, 300, 738])              # noqa: SLF001
    _app.processEvents()
    win.toggle_index()      # 收
    win.toggle_index()      # 再开
    _app.processEvents()
    assert abs(win._split.sizes()[1] - 300) <= 4, "索引栏宽度没记住"  # noqa: SLF001


def test_index_refreshes_on_open(win, monkeypatch) -> None:
    """展开那一刻要刷新——常驻栏不刷新就永远是建窗时的旧数据。"""
    calls = []
    monkeypatch.setattr(win._index, "refresh", lambda: calls.append(1))  # noqa: SLF001
    win.toggle_index()
    assert calls, "展开索引栏没有触发刷新"


# ---------------------------------------------------------------- 索引树

@pytest.fixture
def panel(tmp_path, monkeypatch):
    import bll.store.db as db_mod
    from ui.widgets.index_panel import IndexPanel

    db_path = str(tmp_path / "erpf.db")
    conn = db.connect(db_path)
    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('HT-1','山东冠鲁')")
    for i, cust in enumerate(("山东冠鲁", "山东冠鲁", "北京孙建峰")):
        conn.execute(
            "INSERT INTO task_sheets(task_no, customer) VALUES(?,?)",
            (f"JX{i}", cust))
    conn.commit()
    conn.close()
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real_connect(db_path))
    p = IndexPanel()
    p.refresh()
    return p


def test_tree_grows_from_the_database(panel) -> None:
    tree = panel._tree                                # noqa: SLF001
    names = [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]
    assert "山东冠鲁" in names and "北京孙建峰" in names
    node = next(tree.topLevelItem(i) for i in range(tree.topLevelItemCount())
                if tree.topLevelItem(i).text(0) == "山东冠鲁")
    children = [node.child(j).text(0) for j in range(node.childCount())]
    assert any("合同 HT-1" in c for c in children)
    assert any("任务单 2 张" in c for c in children)


def test_tree_click_navigates_with_keyword(panel) -> None:
    hits = []
    panel.navigate.connect(lambda page, params: hits.append((page, params)))
    tree = panel._tree                                # noqa: SLF001
    node = next(tree.topLevelItem(i) for i in range(tree.topLevelItemCount())
                if tree.topLevelItem(i).text(0) == "北京孙建峰")
    panel._on_tree_click(node, 0)                     # noqa: SLF001
    assert hits == [("orders", {"keyword": "北京孙建峰"})]


def test_tree_items_are_plain_text(panel) -> None:
    """树节点纯文字（铁律 5）——test_plain_text_ui 扫不到 QTreeWidgetItem，这里补。"""
    import re

    tree = panel._tree                                # noqa: SLF001
    banned = re.compile(r"[←-⇿☀-➿-"
                        r"\U0001F000-\U0001FAFF]")

    def walk(item):
        assert not banned.search(item.text(0)), f"树节点带图形记号:{item.text(0)}"
        for j in range(item.childCount()):
            walk(item.child(j))

    for i in range(tree.topLevelItemCount()):
        walk(tree.topLevelItem(i))


# ---------------------------------------------------------------- 常用功能

def test_bound_action_navigates(tmp_path, monkeypatch) -> None:
    """绑了页面的常用功能：索引栏点一下 → navigate(page, params)。"""
    import bll.store.db as db_mod
    from ui.widgets.index_panel import IndexPanel

    db_path = str(tmp_path / "erpf.db")
    conn = db.connect(db_path)
    conn.execute(
        "INSERT INTO kb_entries(kind, title, body, action_json) VALUES(?,?,?,?)",
        ("action", "看冠鲁的台账", "打开订单页筛冠鲁",
         json.dumps({"page": "orders", "params": {"keyword": "冠鲁"}},
                    ensure_ascii=False)))
    conn.commit()
    conn.close()
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real_connect(db_path))

    panel = IndexPanel()
    panel.refresh()
    hits = []
    panel.navigate.connect(lambda page, params: hits.append((page, params)))
    box = panel._actions_box                          # noqa: SLF001
    btn = next(box.itemAt(i).widget() for i in range(box.count())
               if box.itemAt(i).widget() is not None
               and box.itemAt(i).widget().text() == "看冠鲁的台账")
    btn.click()
    assert hits == [("orders", {"keyword": "冠鲁"})]


def test_unbound_action_goes_to_ai_not_dead(tmp_path, monkeypatch) -> None:
    """没绑页面的条目点了把正文交给 AI——不是一个点了没反应的死按钮。"""
    import bll.store.db as db_mod
    from ui.widgets.index_panel import IndexPanel

    db_path = str(tmp_path / "erpf.db")
    conn = db.connect(db_path)
    conn.execute("INSERT INTO kb_entries(kind, title, body) VALUES(?,?,?)",
                 ("action", "月底对账", "把本月的任务单和料单对一遍"))
    conn.commit()
    conn.close()
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real_connect(db_path))

    panel = IndexPanel()
    panel.refresh()
    asked = []
    panel.ask.connect(asked.append)
    box = panel._actions_box                          # noqa: SLF001
    btn = next(box.itemAt(i).widget() for i in range(box.count())
               if box.itemAt(i).widget() is not None
               and box.itemAt(i).widget().text() == "月底对账")
    btn.click()
    assert asked == ["把本月的任务单和料单对一遍"]


# ---------------------------------------------------------------- 第 8 条管理端

def test_kb_page_can_bind_a_page(tmp_path, monkeypatch) -> None:
    """kb 页保存常用功能时写 action_json——这一列建了两个版本从没有写入方。"""
    import bll.store.db as db_mod
    from activity.kb_activity import KbActivity

    db_path = str(tmp_path / "erpf.db")
    db.connect(db_path).close()
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real_connect(db_path))

    page = KbActivity()
    page._kind.setCurrentIndex(page._kind.findData("action"))     # noqa: SLF001
    page._title.setText("看核对错误")                              # noqa: SLF001
    page._body.setPlainText("打开核对页只看错误")                   # noqa: SLF001
    page._action_page.setCurrentIndex(                             # noqa: SLF001
        page._action_page.findData("check"))                       # noqa: SLF001
    page._save()                                                   # noqa: SLF001

    conn = db.connect(db_path)
    try:
        raw = conn.execute("SELECT action_json FROM kb_entries").fetchone()[0]
    finally:
        conn.close()
    assert json.loads(raw)["page"] == "check"


def test_note_kind_never_gets_a_binding(tmp_path, monkeypatch) -> None:
    """罕见情况（note）恒不绑页面——绑定行也藏起来免得误会。"""
    import bll.store.db as db_mod
    from activity.kb_activity import KbActivity

    db_path = str(tmp_path / "erpf.db")
    db.connect(db_path).close()
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real_connect(db_path))

    page = KbActivity()
    page._kind.setCurrentIndex(page._kind.findData("note"))        # noqa: SLF001
    assert not page._action_page.isVisibleTo(page)                 # noqa: SLF001
    page._title.setText("客户带料")                                 # noqa: SLF001
    page._body.setPlainText("切割工序写法不同")                     # noqa: SLF001
    # 即便下拉里残留着选择，note 也不写绑定
    page._action_page.setCurrentIndex(1)                           # noqa: SLF001
    page._save()                                                   # noqa: SLF001
    conn = db.connect(db_path)
    try:
        raw = conn.execute("SELECT action_json FROM kb_entries").fetchone()[0]
    finally:
        conn.close()
    assert raw == ""


def test_kb_add_tool_accepts_page_binding(tmp_path) -> None:
    from bll.ai.tools import TOOLS

    conn = db.connect(str(tmp_path / "erpf.db"))
    try:
        said = TOOLS["kb_add"].handler(conn, {
            "kind": "action", "title": "看报价", "body": "打开报价页",
            "page": "pricing"})
        assert "已绑定到「pricing」页" in said
        raw = conn.execute("SELECT action_json FROM kb_entries").fetchone()[0]
        assert json.loads(raw)["page"] == "pricing"

        said = TOOLS["kb_add"].handler(conn, {
            "kind": "action", "title": "x", "body": "y", "page": "生产排程"})
        assert "没有叫" in said, "不认识的页面要拒绝，不能落一个跳不动的绑定"
    finally:
        conn.close()


def test_action_page_rosters_stay_in_sync() -> None:
    """bll 侧的 _ACTION_PAGES 与 UI 侧的 KNOWN_PAGES 不许分叉（bll 不许 import ui）。"""
    from activity.ui_actions import KNOWN_PAGES
    from bll.ai.tools import _ACTION_PAGES

    assert set(_ACTION_PAGES) == set(KNOWN_PAGES) - {"chat"}


# ---------------------------------------------------------------- v0.4 第 1、2 条

def test_dragging_splitter_never_summons_the_index(win) -> None:
    """v0.4 第 1 条：索引收起时拖会话栏的分隔条，索引不许被唤出。

    根因（2026-08-30 复现）：索引只收成宽 0 时，它两侧的两根 handle 重叠在
    会话栏右缘，拖哪根都在调索引。修法是收起 = hide()，多余的 handle 随之消失。
    """
    assert not win.is_index_open()
    assert win._index.isHidden(), "收起态该是 hide()，不是宽 0"     # noqa: SLF001
    win._split.moveSplitter(300, 1)                                # noqa: SLF001
    _app.processEvents()
    assert not win.is_index_open(), "拖分隔条把索引唤出来了"
    assert win._split.sizes()[1] == 0                              # noqa: SLF001


def test_index_shows_before_setsizes_on_expand(win) -> None:
    """展开必须先 show() 再 setSizes——隐藏的子控件 setSizes 白写。"""
    win.toggle_index()
    _app.processEvents()
    assert win._index.isVisible() and win._split.sizes()[1] > 0    # noqa: SLF001
    win.toggle_index()
    _app.processEvents()
    assert win._index.isHidden()                                   # noqa: SLF001


def test_search_filters_the_tree(panel) -> None:
    """v0.4 第 2 条：搜索栏实时过滤；子节点命中带出父节点；清空恢复。"""
    tree = panel._tree                                             # noqa: SLF001

    def visible_top():
        return [tree.topLevelItem(i).text(0)
                for i in range(tree.topLevelItemCount())
                if not tree.topLevelItem(i).isHidden()]

    panel._search.setText("冠鲁")                                   # noqa: SLF001
    assert visible_top() == ["山东冠鲁"]

    # 子节点命中（合同号）也要带出父节点并展开
    panel._search.setText("HT-1")                                  # noqa: SLF001
    assert visible_top() == ["山东冠鲁"]
    node = next(tree.topLevelItem(i) for i in range(tree.topLevelItemCount())
                if tree.topLevelItem(i).text(0) == "山东冠鲁")
    assert node.isExpanded()

    panel._search.setText("查无此人")                               # noqa: SLF001
    assert visible_top() == []

    panel._search.setText("")                                      # noqa: SLF001
    assert set(visible_top()) == {"山东冠鲁", "北京孙建峰"}
    assert not node.isExpanded(), "清空后该恢复折叠"
