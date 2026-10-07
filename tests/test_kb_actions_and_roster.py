"""常用功能（知识库里 kind='action' 的条目）的写入口与出口 + 页面名册不许分叉。

本文件原名 `test_index_panel.py`，锁的是第 6 条「给"常用功能和索引"做一个侧边栏，只不过展开的时候
夹在 ai 会话界面和功能界面中间」与第 8 条「现在没有常用功能的设计和储存，可以专门做一个界面
管理常用功能」。2026-09-24 明言大脑电脑版改版（照抄得到大脑，用户拍板）**索引栏退休**，
`ui/widgets/index_panel.py` 整个删掉。原先锁它的那几条去向：

- 三栏收放互不干扰、宽度记忆、拖分隔条不许唤出索引、展开先 show 再 setSizes：
  现在分栏只剩两格 [工作区 | AI 栏]，「收起 = hide()、不留孤零零的分隔条」那条口径在
  `tests/test_shell_layout_offscreen.py`（test_the_splitter_is_two_cells_work_then_chat 等）；
- 索引树从库里长出来（按客户组织、带合同与任务单张数）、点了带关键字跳、搜索框实时过滤：
  现在是 Ctrl+K 快速跳转，查询层在 `tests/test_quick_search.py`
  （test_orders_and_customers_come_from_the_database、test_an_order_without_a_project_name_says_so）；
- 「常用功能」那几颗键（绑了页面的跳过去、没绑的交给 AI）：查出来的那一条长什么样在
  `tests/test_quick_search.py`（test_kb_and_actions、test_empty_query_shows_only_the_common_actions）；
  **选中之后壳层真的跳、真的交给 AI** 这一段在本文件；
- 树节点纯文字（`test_plain_text_ui` 扫不到树节点）：快速跳转那张列表同样扫不到，在本文件补。

本文件仍锁四件事：
1. `kb_entries.action_json` 有写入方：知识库页能给常用功能绑页面，note 恒不绑，AI 的 kb_add 能绑、
   认不得的页面要拒绝；
2. 常用功能在快速跳转里被选中：绑了页面的带着参数跳过去，没绑的把正文填进明言AI 输入框
   （不是一个点了没反应的死按钮）；
3. 快速跳转列表上的字守纯文字铁律；
4. 页面名册不许分叉：bll 侧 `_ACTION_PAGES`、UI 侧 `KNOWN_PAGES` / `PAGE_TITLES`、侧栏 `nav_map`、
   主窗口 `_pages`。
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
from tests import probes_shell as ps  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def win():
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _app.processEvents()
    yield w
    w.close()


# ---------------------------------------------------------------- 第 8 条管理端（写入方）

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


# ---------------------------------------------------------------- 常用功能的出口（Ctrl+K）

def _seed_actions() -> None:
    """往**这一条用例的临时库**里写两条常用功能（conftest 已把缺省库重定向到临时目录）。"""
    conn = db.connect()
    try:
        conn.execute(
            "INSERT INTO kb_entries(kind, title, body, action_json) VALUES(?,?,?,?)",
            ("action", "看冠鲁的台账", "打开资源页筛冠鲁",
             json.dumps({"page": "orders", "params": {"keyword": "冠鲁"}},
                        ensure_ascii=False)))
        conn.execute("INSERT INTO kb_entries(kind, title, body) VALUES(?,?,?)",
                     ("action", "月底对账", "把本月的任务单和料单对一遍"))
        conn.commit()
    finally:
        conn.close()


def _pick_in_switcher(monkeypatch, title: str) -> None:
    """让 Ctrl+K 那扇窗「弹出来、人选中标题为 `title` 的那一条、回车」。

    只替掉 `exec()`（模态会把离屏测试卡死）与查询线程：列表照真的画、选中照真的走
    `_accept_current`，壳层拿到 `choice()` 之后怎么跳是这一条真正要看的。
    """
    import ui.widgets.quick_switcher as qs_mod
    from bll.search.quick import search_local

    real = qs_mod.QuickSwitcher
    role = qs_mod._ROLE_HIT                                        # noqa: SLF001

    class _Picked(real):
        def __init__(self, parent=None, *, pages=(), run_search=True):
            super().__init__(parent, pages=pages, run_search=False)

        def exec(self):
            conn = db.connect()
            try:
                hits, problems = search_local(conn, "")
            finally:
                conn.close()
            ps.set_results(self, hits, problems)
            lst = self._list                                       # noqa: SLF001
            rows = [i for i in range(lst.count())
                    if lst.item(i).data(role) is not None
                    and lst.item(i).data(role).title == title]
            assert rows, f"快速跳转里没有「{title}」这一条"
            lst.setCurrentRow(rows[0])
            self._accept_current()                                 # noqa: SLF001
            return self.result()

    monkeypatch.setattr(qs_mod, "QuickSwitcher", _Picked)


def test_bound_action_navigates_with_its_params(win, monkeypatch) -> None:
    """绑了页面的常用功能：在快速跳转里选中，就带着参数跳到那一页（原索引栏「常用功能」那颗键）。"""
    _seed_actions()
    seen: list = []
    # 资源页的 on_enter 会刷新（里面有补 LS 号的写库）；这里只看参数有没有原样带到
    monkeypatch.setattr(win._pages["orders"], "on_enter",          # noqa: SLF001
                        lambda params=None: seen.append(params) or "")
    _pick_in_switcher(monkeypatch, "看冠鲁的台账")

    win._exec_dialogs = True                                       # noqa: SLF001
    said = win.open_switcher()
    assert said, "跳过去了却一句话都不说"
    assert win.current_page_key() == "orders"
    assert seen == [{"keyword": "冠鲁"}], "绑定里的参数没带到那一页"


def test_unbound_action_goes_to_ai_not_dead(win, monkeypatch) -> None:
    """没绑页面的条目选中之后把正文交给明言AI——不是一个点了没反应的死按钮。

    只填进输入框、**不替人按发送**（人在环：发不发、改不改由他定）。
    """
    _seed_actions()
    _pick_in_switcher(monkeypatch, "月底对账")

    win._exec_dialogs = True                                       # noqa: SLF001
    said = win.open_switcher()
    assert "月底对账" in said
    assert win.is_chat_open(), "交给 AI 了，明言AI 却没打开"
    assert win._chat._input.toPlainText() == "把本月的任务单和料单对一遍"  # noqa: SLF001


def test_switcher_list_is_plain_text(tmp_path) -> None:
    """快速跳转列表纯文字（铁律 5）。

    接替「索引树节点纯文字」：`test_plain_text_ui` 扫不到 QTreeWidgetItem，同样扫不到 QListWidgetItem，
    这里补。判据取 `test_plain_text_ui` 那一份，不另写。
    """
    from activity.main_window import _SWITCHER_PAGES
    from bll.search.quick import search_local
    from tests.test_plain_text_ui import _MARKDOWN_MARKERS, _pictograph_in
    from ui.widgets.quick_switcher import QuickSwitcher

    conn = db.connect(str(tmp_path / "erpf.db"))
    try:
        conn.execute("INSERT INTO orders(contract_no, customer) VALUES('HT-1','山东冠鲁')")
        for i, cust in enumerate(("山东冠鲁", "山东冠鲁", "北京孙建峰")):
            conn.execute("INSERT INTO task_sheets(task_no, customer) VALUES(?,?)",
                         (f"JX{i}", cust))
        conn.execute(
            "INSERT INTO kb_entries(kind, title, body, action_json) VALUES(?,?,?,?)",
            ("action", "看冠鲁的台账", "", json.dumps({"page": "orders",
                                                     "params": {"keyword": "冠鲁"}})))
        conn.execute("INSERT INTO kb_entries(kind, title, body) VALUES(?,?,?)",
                     ("action", "月底对账", "把本月的任务单和料单对一遍"))
        conn.commit()
        found, problems = search_local(conn, "冠鲁")
        common, _ = search_local(conn, "")
    finally:
        conn.close()

    dlg = QuickSwitcher(pages=_SWITCHER_PAGES, run_search=False)
    ps.set_results(dlg, found + common, problems)
    texts = dlg.all_texts()
    assert any("山东冠鲁" in t for t in texts), texts
    assert any("月底对账" in t for t in texts), texts
    for text in texts:
        assert not _pictograph_in(text), f"列表条目带图形记号: {text!r}"
        for marker in _MARKDOWN_MARKERS:
            assert marker not in text, f"列表条目里有 Markdown 记号 {marker!r}: {text!r}"
    dlg.deleteLater()


# ---------------------------------------------------------------- 名册

def test_action_page_rosters_stay_in_sync() -> None:
    """bll 侧的 _ACTION_PAGES 与 UI 侧的 KNOWN_PAGES 不许分叉（bll 不许 import ui）。

    2026-09-24 改版起多两份要对齐：`PAGE_TITLES`（回灌给模型的中文页名，`ui_actions` 写着
    「每加一个要在同一次提交里同步」），以及侧栏 `nav_map`——AI 能打开的每一页，
    侧栏都得认得它归哪一项（在侧栏上、收进别处、或是过路页），否则开了一页侧栏一项都不亮。
    """
    from activity.nav_map import FOLDED_OWNER, SIDEBAR_KEYS, TRANSIENT
    from activity.ui_actions import KNOWN_PAGES, PAGE_TITLES
    from bll.ai.tools import _ACTION_PAGES

    assert set(_ACTION_PAGES) == set(KNOWN_PAGES) - {"chat"}
    assert set(PAGE_TITLES) == set(KNOWN_PAGES), "PAGE_TITLES 与 KNOWN_PAGES 分叉了"
    covered = set(SIDEBAR_KEYS) | set(FOLDED_OWNER) | set(TRANSIENT)
    missing = sorted(set(KNOWN_PAGES) - covered)
    assert not missing, f"侧栏 nav_map 不认得这几页：{missing}"


def test_every_known_page_exists_in_the_window(win) -> None:
    """AI 能打开的每一页，主窗口里都真有——否则 open_page 只会回「没有叫 xxx 的页面」。"""
    from activity.ui_actions import KNOWN_PAGES

    missing = sorted(set(KNOWN_PAGES) - set(win._pages))           # noqa: SLF001
    assert not missing, f"KNOWN_PAGES 里有、窗口里没有：{missing}"
