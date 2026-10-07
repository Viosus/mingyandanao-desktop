"""第二轮 S5 提交前对抗式复核（2026-09-27）逮到的那些，逐条锁定。

待办栏那一半：登出 / 换账号之后上一个人的会后待办还挂在首页上（feed 没有会话指纹）；壳层每次进设置页都
`force=True`（一进设置页打一轮 1 + 30 次请求）；换账号那一刻正有一趟在取，旧账号的结果落下来还把节流锁 15 分钟；
客户名没过 `plain`（铁律 5）；连勾两下都失败停在第一下的假值上；`todos.json` 带 BOM 被判成坏文件；
同一秒内第二份 .bak 盖掉第一份；服务器不理会 limit 时 `max_customers` 不是上限；没给总数时按「这页没取满」
判最后一页会漏；取失败之后每次阶段刷新都去撞一下服务器。
"""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])

from activity import brain_tasks  # noqa: E402
from bll.brain import settings as brain_settings  # noqa: E402
from bll.brain.errors import BrainError  # noqa: E402
from bll.brain.models import Customer, CustomerPage  # noqa: E402
from tests.test_todo_feed import FakeClient, _card, _feed, _fetch  # noqa: E402
from tests import probes_shell as ps  # noqa: E402


@pytest.fixture(autouse=True)
def _settle(monkeypatch):
    monkeypatch.setattr(brain_settings, "load_settings", lambda: brain_settings.settings_from({}))
    yield
    brain_tasks.wait_all(3000)
    _app.processEvents()


def _client(customers=None, recaps=None, **kw) -> FakeClient:
    customers = customers if customers is not None else [(1, "山东冠鲁"), (2, "米兰之窗")]
    recaps = recaps if recaps is not None else {1: [_card(11, 100, "回电")], 2: [_card(21, 200, "发报价")]}
    return FakeClient(customers, recaps, **kw)


def _lists(client) -> int:
    return sum(1 for c in client.calls if c[0] == "list")


# ================================================================ 换账号

def test_switching_accounts_drops_the_previous_persons_meeting_todos(monkeypatch) -> None:
    client = _client()
    feed = _feed(client)
    fp = {"v": "A"}
    monkeypatch.setattr(feed, "_fingerprint", lambda: fp["v"])
    assert _fetch(feed) is True
    assert {t.key for t in feed.items()} == {"meeting:100:11", "meeting:200:21"}

    fp["v"] = "B"
    client.customers = [(3, "金昌达")]
    client.recaps = {3: [_card(31, 300, "寄样品")]}
    assert feed.on_identity_changed() is True
    assert feed.wait_idle(5000)
    assert [t.key for t in feed.items()] == ["meeting:300:31"], "上一个账号的会后待办还在"
    assert _lists(client) == 2


def test_logging_out_clears_the_meeting_todos_even_though_nothing_can_be_fetched(monkeypatch) -> None:
    client = _client()
    feed = _feed(client)
    fp = {"v": "A"}
    monkeypatch.setattr(feed, "_fingerprint", lambda: fp["v"])
    _fetch(feed)
    assert len(feed.items()) == 2
    fp["v"] = ""                                                   # 登出：指纹变成空
    monkeypatch.setattr(feed, "_session_reason", lambda: "还没登录公司账号")
    assert feed.on_identity_changed() is False
    assert feed.items() == []
    assert "还没登录" in feed.note()


def test_rejudging_an_unchanged_account_does_not_bypass_the_throttle(monkeypatch) -> None:
    client = _client()
    feed = _feed(client)
    monkeypatch.setattr(feed, "_fingerprint", lambda: "A")
    _fetch(feed)
    assert _lists(client) == 1
    for _ in range(3):
        assert feed.on_identity_changed() is False               # 进设置页三次：一次网都不打
    assert _lists(client) == 1


def test_an_account_switch_during_a_fetch_voids_it_and_fetches_again_for_the_new_account(monkeypatch) -> None:
    gate = threading.Event()

    class _Slow(FakeClient):
        def list_customers(self, q="", limit=None, offset=0):
            gate.wait(5)
            return super().list_customers(q, limit, offset)

    client = _Slow([(1, "山东冠鲁")], {1: [_card(11, 100, "旧账号的")]})
    feed = _feed(client)
    fp = {"v": "A"}
    monkeypatch.setattr(feed, "_fingerprint", lambda: fp["v"])
    assert feed.refresh_meetings() is True
    fp["v"] = "B"
    client.customers = [(2, "米兰之窗")]
    client.recaps = {2: [_card(21, 200, "新账号的")]}
    assert feed.on_identity_changed() is False                    # 在取：记下跑完再取
    gate.set()
    assert feed.wait_idle(8000)
    assert [t.key for t in feed.items()] == ["meeting:200:21"], "旧账号那趟的结果落下来了"
    assert _lists(client) == 2
    assert not feed.is_busy()


# ================================================================ 文字、勾选、退避

def test_customer_names_from_the_server_are_made_plain() -> None:
    client = _client(customers=[(1, "**冠鲁** ✅ 玻璃")], recaps={1: [_card(11, 100, "回电")]})
    feed = _feed(client)
    _fetch(feed)
    detail = feed.items()[0].detail
    assert "*" not in detail and "✅" not in detail and "冠鲁" in detail, detail


def test_two_failed_toggles_leave_the_item_at_the_server_confirmed_value() -> None:
    client = _client(set_card_error=BrainError("timeout", "明言大脑服务器太久没有回应，请稍后重试。"))
    feed = _feed(client)
    _fetch(feed)
    key = "meeting:100:11"
    assert feed.set_meeting_done(key, True) is True
    assert feed.set_meeting_done(key, False) is True
    assert feed.wait_idle(5000)
    item = next(t for t in feed.items() if t.key == key)
    assert item.done is False, "服务器什么都没存，本地却停在第一下勾出来的假值上"
    assert "待办没改成" in feed.note()
    assert key not in feed._pending_before and key not in feed._toggle_seq   # noqa: SLF001


def test_a_failed_fetch_is_not_retried_on_every_stage_refresh() -> None:
    client = _client()
    feed = _feed(client)

    def broken(cid, meetings=None):
        raise BrainError("timeout", "明言大脑服务器太久没有回应，请稍后重试。")

    client.customer_recap = broken
    assert _fetch(feed) is True
    assert "没取到" in feed.note()
    assert _fetch(feed) is False, "刚失败过：一分钟内不再自动撞"
    assert _fetch(feed, force=True) is True, "force 照旧现在就取"
    feed._last_fail = time.monotonic() - 61                        # noqa: SLF001
    assert _fetch(feed) is True


# ================================================================ 服务器翻页

def test_max_customers_is_a_hard_cap_even_when_the_server_ignores_limit(monkeypatch) -> None:
    class _Greedy(FakeClient):
        def list_customers(self, q="", limit=None, offset=0):
            self.calls.append(("list", limit, offset))
            rows = [Customer.from_api({"id": i, "name": n}) for i, n in self.customers]
            return CustomerPage(items=rows[offset:], total=len(rows))       # 不理会 limit

    client = _Greedy([(1, "甲"), (2, "乙"), (3, "丙")], {1: [], 2: [], 3: []})
    monkeypatch.setattr(brain_settings, "load_settings",
                        lambda: brain_settings.settings_from({"todos": {"max_customers": 2}}))
    feed = _feed(client)
    _fetch(feed)
    assert sum(1 for c in client.calls if c[0] == "recap") == 2
    assert "看了 2 个客户（服务器一共 3 个）" in feed.note()


def test_paging_without_a_total_keeps_going_until_an_empty_page() -> None:
    class _Capped(FakeClient):
        def list_customers(self, q="", limit=None, offset=0):
            self.calls.append(("list", limit, offset))
            rows = [Customer.from_api({"id": i, "name": n}) for i, n in self.customers]
            return CustomerPage(items=rows[offset:offset + 2], total=None)   # 每页封顶 2、没有总数

    client = _Capped([(1, "甲"), (2, "乙"), (3, "丙"), (4, "丁")], {i: [] for i in range(1, 5)})
    feed = _feed(client)
    _fetch(feed)
    assert sum(1 for c in client.calls if c[0] == "recap") == 4, "没给总数时按「这页没取满」判最后一页会漏后面两家"
    assert "看了全部 4 个客户" in feed.note()


# ================================================================ 本机文件

def test_a_bom_prefixed_todos_file_is_read_not_quarantined(tmp_path, monkeypatch) -> None:
    from bll.todos import local_store

    p = tmp_path / "todos.json"
    monkeypatch.setattr(local_store, "path", lambda: p)
    body = ('{"version": 1, "items": [{"key": "manual:1", "title": "打电话", '
            '"done": false, "created_at": "2026-09-27 10:00:00"}]}')
    p.write_bytes("﻿".encode("utf-8") + body.encode("utf-8"))
    items = local_store.load()
    assert [t.title for t in items] == ["打电话"]
    assert local_store.last_note() == ""
    assert not list(tmp_path.glob("*.bak"))


def test_three_corrupt_files_within_one_second_keep_three_backups(tmp_path, monkeypatch) -> None:
    from bll.todos import local_store

    p = tmp_path / "todos.json"
    monkeypatch.setattr(local_store, "path", lambda: p)
    for text in ("坏1", "坏2", "坏3"):
        p.write_text(text, encoding="utf-8")
        assert local_store.load() == []
        assert "另存为" in local_store.last_note()
    baks = sorted(tmp_path.glob("todos.json*.bak"))
    assert len(baks) == 3, [b.name for b in baks]
    assert {b.read_text(encoding="utf-8") for b in baks} == {"坏1", "坏2", "坏3"}


def test_writes_leave_no_temp_file_and_survive_reload(tmp_path, monkeypatch) -> None:
    from bll.todos import local_store

    p = tmp_path / "todos.json"
    monkeypatch.setattr(local_store, "path", lambda: p)
    item = local_store.add("打电话给冠鲁")
    assert not list(tmp_path.glob("*.tmp"))
    assert [t.key for t in local_store.load()] == [item.key]


# ================================================================ 待办栏：重建与焦点（复核实跑逮到）

def _bar_items():
    from bll.todos.model import TodoItem

    return [TodoItem(kind="manual", key="manual:1", title="打电话", created_at="2026-09-27 10:00:00"),
            TodoItem(kind="manual", key="manual:2", title="寄样品", created_at="2026-09-27 09:00:00")]


def test_identical_items_do_not_rebuild_the_rows_only_the_note() -> None:
    """取会后待办时每个进度回调都发 changed：条目没变就不重建行（行闪、焦点被甩、按到一半的勾落空）。"""
    from ui.widgets.todo_bar import TodoBar

    bar = TodoBar()
    bar.set_items(_bar_items(), "")
    before = bar.rows()
    bar.set_items(_bar_items(), "正在取会后待办（3/30 个客户）")
    assert bar.rows() == before, "条目一样却把行重建了"
    assert bar.note_text() == "正在取会后待办（3/30 个客户）"
    items = _bar_items()
    items[0].done = True
    bar.set_items(items, "")
    assert bar.rows() != before, "勾了一条要重画"


def test_focus_stays_on_the_same_row_across_a_rebuild_and_returns_to_the_header_when_it_is_gone() -> None:
    from ui.widgets.todo_bar import TodoBar

    bar = TodoBar()
    bar.show()
    bar.set_items(_bar_items(), "")
    _app.processEvents()
    bar.rows()[1].setFocus()
    _app.processEvents()
    items = _bar_items()
    items[1].done = True
    bar.set_items(items, "")
    _app.processEvents()
    focused = QApplication.focusWidget()
    assert focused is bar.rows()[1], f"焦点甩到了 {focused!r}"
    bar.set_items(_bar_items()[:1], "")               # 那一行没了
    _app.processEvents()
    assert QApplication.focusWidget() is ps.toggle_button(bar), "行没了焦点该回到栏的头行，不许落到页面别处"
    bar.close()


def test_tab_order_runs_from_the_header_into_the_rows() -> None:
    from ui.widgets.todo_bar import TodoBar

    bar = TodoBar()
    bar.set_items(_bar_items(), "")
    rows = bar.rows()
    assert ps.toggle_button(bar).nextInFocusChain() is rows[0]
    chain = rows[0].nextInFocusChain()
    # 手写行里的垃圾桶能 Tab 到，排在这一行后面、下一行前面
    assert chain is rows[0].remove_button() or chain is rows[1]


# ================================================================ 客户同步：线程里那段的错误话术、不自动同步

def test_sync_job_says_the_local_db_cannot_be_opened_in_chinese(monkeypatch) -> None:
    """复核抓到的 NameError：SQLite 连不上抛的是 sqlite3.OperationalError，那条分支引用了一个没定义的常量。"""
    import sqlite3

    from activity import customers_activity as ca
    from bll.store import db as db_mod

    def boom(*a, **k):
        raise sqlite3.OperationalError("unable to open database file")

    monkeypatch.setattr(db_mod, "connect", boom)
    # 两段（读两边 / 照清单写）开库都走同一个 `_open_local_db`，都说同一句人话
    with pytest.raises(BrainError) as ei:
        ca.sync_read_job(object(), lambda: False, lambda text: None)
    assert ei.value.message == ca.SYNC_DB_OPEN_FAILED
    assert "OperationalError" not in ei.value.message
    with pytest.raises(BrainError) as ei:
        ca.sync_apply_job(object(), None)(object(), lambda: False, lambda text: None)
    assert ei.value.message == ca.SYNC_DB_OPEN_FAILED


def test_sync_job_write_failure_says_earlier_batches_are_kept(monkeypatch, tmp_path) -> None:
    import sqlite3

    from activity import customers_activity as ca
    from bll.brain import sync_customers
    from bll.store import db as db_mod

    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(str(tmp_path / "j.db")))

    def locked(conn, client, plan, choices, **kw):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(sync_customers, "apply_plan", locked)
    with pytest.raises(BrainError) as ei:
        ca.sync_apply_job(object(), None)(object(), lambda: False, lambda text: None)
    assert ei.value.message == ca.SYNC_DB_FAILED
    # 结果 + 原因（出错之前那几批已经在本机）；2026-09-28 铁律 12 起不接「稍后再试 / 联系管理员」
    assert "已经写进本机" in ei.value.message and "稍后再试" not in ei.value.message


def test_entering_the_customers_page_never_syncs_by_itself(monkeypatch) -> None:
    from activity.customers_activity import CustomersActivity

    page = CustomersActivity()
    page._exec_dialogs = False                                     # noqa: SLF001
    calls: list = []
    monkeypatch.setattr(page, "sync_both", lambda: calls.append(1) or "")
    page.on_enter(None)
    page.on_enter({"focus": "new"})
    page.on_leave()
    assert calls == [], "同步只能人点了才跑（登录后自动同步是开放项）"
    page.deleteLater()
    _app.processEvents()


def test_building_the_home_page_collapsed_writes_nothing(monkeypatch) -> None:
    from activity import home_activity
    from bll import config as cfg

    writes: list = []
    monkeypatch.setattr(cfg, "update_ui_config", lambda **kw: writes.append(kw))
    monkeypatch.setattr(home_activity, "_todos_collapsed", lambda: True)
    page = home_activity.HomeActivity()
    assert ps.is_collapsed(page.todo_bar()) is True
    assert writes == [], "按配置摆那一下不许写配置"
    page.deleteLater()
    _app.processEvents()
