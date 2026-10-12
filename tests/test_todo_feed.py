# -*- coding: utf-8 -*-
"""首页待办栏的数据源（activity/todo_feed.py）与它下面的两个纯函数（2026-09-27 S5 #5）。

假 client、全程不联网：会后待办按 `max_customers` 截并说清看了几家、两源合成的顺序、
节流、没会话 / 断网时同步说原因不起线程、勾会后待办成功与失败放回、手写待办加勾删、
每次变动都发 `changed`。

2026-10-12：「单子卡在哪一步」那一源拿掉了（做完了还反复提醒，`from_stage_states` 连同 stage_todos.py 删了）；
手写待办加了提醒时间——首页只摆到点了、没做完的（`home_items`），到点没弹过的交给提醒（`due_unnotified`），
「稍后再提醒」挪时间、改了提醒时间清掉「弹过」。"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from activity import brain_tasks  # noqa: E402
from activity.todo_feed import TodoFeed  # noqa: E402
from bll.brain import settings as brain_settings  # noqa: E402
from bll.brain.errors import NO_SESSION_MSG, BrainError  # noqa: E402
from bll.brain.models import Card, Customer, CustomerPage, Recap  # noqa: E402
from bll.todos import local_store  # noqa: E402
from bll.todos.meeting_todos import collect_open_todos  # noqa: E402
from bll.todos.model import KIND_MANUAL, KIND_MEETING, TodoItem, open_count  # noqa: E402

_app = QApplication.instance() or QApplication([])

pytestmark = pytest.mark.usefixtures("no_slot_errors")


@pytest.fixture(autouse=True)
def _settle_threads():
    yield
    brain_tasks.wait_all(3000)
    _app.processEvents()


@pytest.fixture(autouse=True)
def _todo_settings(monkeypatch):
    """缺省 30 家 / 15 分钟；用例要改的自己再 patch（feed 是在 `refresh_meetings` 那一刻现读的）。"""
    monkeypatch.setattr(brain_settings, "load_settings", lambda: brain_settings.settings_from({}))


def _set_settings(monkeypatch, **todos) -> None:
    monkeypatch.setattr(brain_settings, "load_settings",
                        lambda: brain_settings.settings_from({"todos": todos}))


# ════════════════════════════════════════════════════════════════ 假服务器

class FakeClient:
    """`list_customers` / `customer_recap` / `set_card` 三个方法，记下每一次调用。"""

    def __init__(self, customers, recaps, *, total=None, set_card_error=None):
        self.customers = customers          # [(id, name)]
        self.recaps = recaps                # id -> [card dict]
        self.total = total
        self.set_card_error = set_card_error
        self.calls = []
        self.closed = 0

    def list_customers(self, q="", limit=None, offset=0):
        self.calls.append(("list", limit, offset))
        rows = [Customer.from_api({"id": i, "name": n}) for i, n in self.customers]
        page = rows[offset:offset + int(limit)] if limit else rows[offset:]
        total = self.total if self.total is not None else len(rows)
        return CustomerPage(items=page, total=total)

    def customer_recap(self, cid, meetings=None):
        self.calls.append(("recap", cid))
        cards = [Card.from_api(c) for c in self.recaps.get(cid, [])]
        return Recap(todos_open=cards)

    def set_card(self, mid, card_id, *, resolved=None, acknowledged=None):
        self.calls.append(("set_card", mid, card_id, resolved))
        if self.set_card_error is not None:
            raise self.set_card_error
        return Card.from_api({"id": card_id, "meeting_id": mid, "kind": "todo", "resolved": resolved})

    def close(self):
        self.closed += 1


def _card(card_id, mid, title, started="2026-09-20 10:00:00", **extra):
    d = {"id": card_id, "meeting_id": mid, "kind": "todo", "title": title, "resolved": False,
         "meeting_started_at": started}
    d.update(extra)
    return d


def _server():
    return FakeClient(
        customers=[(1, "山东冠鲁"), (2, "米兰之窗"), (3, "金昌达")],
        recaps={1: [_card(11, 100, "**回电**确认交期 ✅", "2026-09-21 09:00:00",
                          payload={"due_text": "月底前"})],
                2: [_card(21, 200, "发两套报价", "2026-09-19 15:00:00"),
                    _card(22, 200, "没有时间的那条", None)],
                3: []})


def _feed(client) -> TodoFeed:
    feed = TodoFeed()
    feed.client_factory = lambda: client
    return feed


def _fetch(feed: TodoFeed, force=False) -> bool:
    started = feed.refresh_meetings(force=force)
    assert feed.wait_idle(5000)
    return started


# ════════════════════════════════════════════════════════════════ 纯函数

def test_collect_open_todos_reads_every_customer_and_says_so() -> None:
    client = _server()
    seen = []
    items, note = collect_open_todos(client, max_customers=30, progress=lambda d, t: seen.append((d, t)))
    assert note == "会后待办：看了全部 3 个客户"
    assert seen == [(1, 3), (2, 3), (3, 3)]
    assert [t.key for t in items] == ["meeting:100:11", "meeting:200:21", "meeting:200:22"]
    first = items[0]
    assert first.kind == KIND_MEETING and first.title == "回电确认交期"       # 剥掉 Markdown 与 emoji
    assert first.detail == "山东冠鲁　时间要求：月底前" and first.when == "2026-09-21 09:00:00"
    assert first.target == ("meetings", {"meeting_id": 100}) and first.done is False
    assert items[2].when == "" and items[2].detail == "米兰之窗"
    assert client.calls[0] == ("list", 30, 0)


def test_collect_caps_at_max_customers_and_names_the_total() -> None:
    client = _server()
    items, note = collect_open_todos(client, max_customers=2)
    assert note == "会后待办：看了 2 个客户（服务器一共 3 个）"
    assert [c for c in client.calls if c[0] == "recap"] == [("recap", 1), ("recap", 2)]
    assert len(items) == 3
    client = FakeClient(customers=[(1, "甲"), (2, "乙")], recaps={}, total=None)
    client.total = None

    def no_total(q="", limit=None, offset=0):
        page = FakeClient.list_customers(client, q, limit, offset)
        return CustomerPage(items=page.items, total=None)

    client.list_customers = no_total
    _items, note = collect_open_todos(client, max_customers=2)
    assert note == "会后待办：看了前 2 个客户（服务器没说一共几个）"     # 不拿看过的家数冒充总数
    _items, note = collect_open_todos(client, max_customers=5)
    assert note == "会后待办：看了全部 2 个客户"
    _items, note = collect_open_todos(FakeClient(customers=[], recaps={}), max_customers=5)
    assert note == "会后待办：服务器上一个客户都没有"


def test_collect_pages_through_the_list_and_skips_cards_without_ids(capsys) -> None:
    client = FakeClient(customers=[(i, f"客户{i}") for i in range(1, 6)],
                        recaps={5: [_card(51, 500, "有键"), {"kind": "todo", "title": "没键"}]})

    def small_pages(q="", limit=None, offset=0):
        page = FakeClient.list_customers(client, q, min(int(limit), 2), offset)
        return CustomerPage(items=page.items, total=5)

    client.list_customers = small_pages
    items, note = collect_open_todos(client, max_customers=30)
    assert note == "会后待办：看了全部 5 个客户"
    assert [c for c in client.calls if c[0] == "list"] == [("list", 2, 0), ("list", 2, 2), ("list", 2, 4)]
    assert [t.key for t in items] == ["meeting:500:51"]
    assert "跳过" in capsys.readouterr().err


def test_collect_stops_when_cancelled_and_lets_brain_errors_through() -> None:
    client = _server()
    with pytest.raises(BrainError) as ei:
        collect_open_todos(client, max_customers=30, cancel=lambda: True)
    assert ei.value.kind == "cancelled" and not any(c[0] == "recap" for c in client.calls)

    def broken(cid, meetings=None):
        raise BrainError("timeout", "太久没回应")

    client.customer_recap = broken
    with pytest.raises(BrainError) as ei:
        collect_open_todos(client, max_customers=30)
    assert ei.value.kind == "timeout"


# ════════════════════════════════════════════════════════════════ feed

def test_a_fresh_feed_is_empty_and_quiet() -> None:
    feed = TodoFeed()
    assert feed.items() == [] and feed.note() == "" and not feed.is_busy()
    assert open_count(feed.items()) == 0


def test_fetch_fills_meetings_emits_signals_and_caps_by_settings(monkeypatch) -> None:
    _set_settings(monkeypatch, max_customers=2, refresh_minutes=15)
    client = _server()
    feed = _feed(client)
    changed, busy = [], []
    feed.changed.connect(lambda: changed.append(feed.note()))
    feed.busy_changed.connect(busy.append)
    assert _fetch(feed) is True
    assert busy == [True, False]
    assert feed.note() == "会后待办：看了 2 个客户（服务器一共 3 个）"
    assert [t.key for t in feed.items()] == ["meeting:200:21", "meeting:100:11", "meeting:200:22"]  # 按时间，没时间的最后
    assert any(n.startswith("正在取会后待办") for n in changed)          # 取的过程也说了
    assert changed[-1] == feed.note()
    assert client.closed == 1


def test_aggregate_order_across_the_two_sources() -> None:
    feed = _feed(_server())
    old = feed.add_manual("旧的手写")
    old.created_at = "2026-09-01 08:00:00"
    new = feed.add_manual("新的手写")
    _fetch(feed)
    keys = [t.key for t in feed.items()]
    assert keys == [new.key, old.key, "meeting:200:21", "meeting:100:11", "meeting:200:22"]
    assert open_count(feed.items()) == 5
    assert not hasattr(feed, "set_stage_states"), "「单子卡在哪一步」那一源 2026-10-12 拿掉了"


def test_refresh_is_throttled_until_refresh_minutes_pass_or_forced(monkeypatch) -> None:
    _set_settings(monkeypatch, max_customers=30, refresh_minutes=15)
    client = _server()
    feed = _feed(client)
    assert _fetch(feed) is True
    lists = lambda: sum(1 for c in client.calls if c[0] == "list")    # noqa: E731
    assert lists() == 1
    assert _fetch(feed) is False and lists() == 1                     # 刚取过：不再打网
    assert _fetch(feed, force=True) is True and lists() == 2          # 强制：一定取
    feed._last_ok = time.monotonic() - 16 * 60                        # noqa: SLF001 - 过了 15 分钟
    assert _fetch(feed) is True and lists() == 3


def test_fetch_failure_keeps_the_last_list_and_says_why() -> None:
    client = _server()
    feed = _feed(client)
    _fetch(feed)
    assert len(feed.items()) == 3

    def broken(cid, meetings=None):
        raise BrainError("timeout", "明言大脑服务器太久没有回应，请稍后重试。")

    client.customer_recap = broken
    assert _fetch(feed, force=True) is True
    assert len(feed.items()) == 3                                     # 列不出不等于没有
    assert feed.note() == "会后待办没取到：明言大脑服务器太久没有回应，请稍后重试。"
    assert not feed.is_busy()


def test_no_session_or_blocked_network_is_decided_before_any_thread() -> None:
    """默认工厂 + conftest 的断网：同步说原因、不起任务、不发 busy。"""
    feed = TodoFeed()
    busy = []
    feed.busy_changed.connect(busy.append)
    live_before = len(brain_tasks.live_tasks())
    assert feed.refresh_meetings(force=True) is False
    assert feed.note() == "会后待办没取：测试不联网"
    assert busy == [] and len(brain_tasks.live_tasks()) == live_before

    from bll.brain.client import BrainClient

    def no_session(**kw):
        raise BrainError("no_session", NO_SESSION_MSG)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(BrainClient, "from_login", classmethod(lambda cls, **kw: no_session()))
        assert feed.refresh_meetings(force=True) is False
    assert feed.note() == f"会后待办没取：{NO_SESSION_MSG}"


def test_set_meeting_done_writes_to_the_server_and_keeps_the_result() -> None:
    client = _server()
    feed = _feed(client)
    _fetch(feed)
    changed = []
    feed.changed.connect(lambda: changed.append(True))
    assert feed.set_meeting_done("meeting:100:11", True) is True
    item = next(t for t in feed.items() if t.key == "meeting:100:11")
    assert item.done is True                                          # 先改本地
    assert feed.wait_idle(5000)
    assert ("set_card", 100, 11, True) in client.calls
    assert item.done is True and len(changed) >= 2
    assert feed.set_meeting_done("meeting:9:9", True) is False        # 清单里没有
    assert feed.set_meeting_done("manual:abc", True) is False         # 不是会后待办


def test_set_meeting_done_failure_reverts_and_says_why() -> None:
    client = _server()
    client.set_card_error = BrainError("server", "明言大脑服务器出错了（状态码 500）")
    feed = _feed(client)
    _fetch(feed)
    assert feed.set_meeting_done("meeting:200:21", True) is True
    item = next(t for t in feed.items() if t.key == "meeting:200:21")
    assert item.done is True
    assert feed.wait_idle(5000)
    assert item.done is False                                         # 放回去了
    assert feed.note() == "待办没改成：明言大脑服务器出错了（状态码 500）"


def test_manual_add_done_remove_persist_and_emit_changed() -> None:
    feed = TodoFeed()
    changed = []
    feed.changed.connect(lambda: changed.append(True))
    item = feed.add_manual("给冠鲁回电")
    assert item.kind == KIND_MANUAL and [t.key for t in feed.items()] == [item.key]
    assert feed.set_manual_done(item.key, True) is True
    assert feed.items()[0].done is True and open_count(feed.items()) == 0
    assert feed.set_manual_done("manual:没有", True) is False
    assert local_store.load()[0].done is True                         # 真落盘了
    assert feed.remove_manual(item.key) is True and feed.items() == []
    assert feed.remove_manual(item.key) is False
    assert local_store.load() == []
    assert len(changed) == 3 and feed.note() == ""
    with pytest.raises(ValueError):
        feed.add_manual("   ")


def test_manual_items_survive_a_new_feed_and_a_disk_failure_is_said_not_thrown(monkeypatch) -> None:
    feed = TodoFeed()
    a = feed.add_manual("留下来的")
    again = TodoFeed()
    assert [t.key for t in again.items()] == [a.key]

    monkeypatch.setattr(os, "replace", lambda s, d: (_ for _ in ()).throw(PermissionError("denied")))
    b = again.add_manual("存不进去的")
    assert [t.key for t in again.items()] == [a.key, b.key]           # 人刚敲的字不消失
    assert "没存进" in again.note() and "重启后会丢" in again.note()
    assert "PermissionError" not in again.note()
    assert again.set_manual_done(b.key, True) is True                 # 文件里没它：整份写回也失败，照样说
    assert "没存进" in again.note()


def test_corrupt_store_note_reaches_the_feed() -> None:
    local_store.path().write_text("{坏的", encoding="utf-8")
    feed = TodoFeed()
    assert feed.items() == []
    assert "读不出来" in feed.note() and ".bak" in feed.note()
    assert feed.add_manual("新的") and "读不出来" not in feed.note()   # 之后顺利的操作把说明清掉


def test_building_the_feed_needs_no_network_or_disk(monkeypatch) -> None:
    monkeypatch.setattr(local_store, "load", lambda: (_ for _ in ()).throw(AssertionError("不许读盘")))
    TodoFeed()


# ════════════════════════════════════════════════════════════════ 提醒时间（2026-10-12）

def _at(text: str):
    from datetime import datetime

    return datetime.strptime(text, "%Y-%m-%d %H:%M")


def test_home_items_are_only_the_due_and_open_ones() -> None:
    feed = TodoFeed()
    now = _at("2026-10-12 10:00")
    plain = feed.add_manual("没定时间的")
    past = feed.add_manual("早该做了", "2026-10-12 09:00")
    later = feed.add_manual("下午再说", "2026-10-12 15:00")
    done = feed.add_manual("做完了")
    feed.set_manual_done(done.key, True)
    shown = [t.key for t in feed.home_items(now)]
    assert set(shown) == {plain.key, past.key}
    assert later.key not in shown and done.key not in shown
    assert {t.key for t in feed.home_items(_at("2026-10-12 15:00"))} == {plain.key, past.key, later.key}
    assert {t.key for t in feed.items()} >= {plain.key, past.key, later.key, done.key}, "待办页全列"


def test_due_unnotified_then_mark_notified_and_next_remind() -> None:
    feed = TodoFeed()
    now = _at("2026-10-12 10:00")
    past = feed.add_manual("早该做了", "2026-10-12 09:00")
    later = feed.add_manual("下午再说", "2026-10-12 15:00")
    feed.add_manual("没定时间的")              # 不带提醒时间的不弹
    assert [t.key for t in feed.due_unnotified(now)] == [past.key]
    assert feed.next_remind(now) == _at("2026-10-12 15:00")
    feed.mark_notified([past.key])
    assert feed.due_unnotified(now) == []
    # 重读文件：「弹过」落盘了，下次启动不再弹
    again = TodoFeed()
    assert again.due_unnotified(now) == [] and again.next_remind(now) == _at("2026-10-12 15:00")
    assert [t.key for t in again.due_unnotified(_at("2026-10-12 15:00"))] == [later.key]


def test_snooze_moves_the_time_and_editing_the_time_rearms_the_reminder() -> None:
    feed = TodoFeed()
    now = _at("2026-10-12 10:00")
    item = feed.add_manual("回电话", "2026-10-12 09:30")
    feed.mark_notified([item.key])
    assert feed.snooze([item.key], 10, now=now) == 1
    got = next(t for t in feed.items() if t.key == item.key)
    assert got.remind_at == "2026-10-12 10:10" and not got.notified
    assert feed.home_items(now) == [], "挪到以后了，首页先不摆"
    feed.mark_notified([item.key])
    feed.update_manual(item.key, remind_at="2026-10-13 08:00")
    got = next(t for t in feed.items() if t.key == item.key)
    assert got.remind_at == "2026-10-13 08:00" and not got.notified, "改了提醒时间，到新的那一刻再弹"
    feed.update_manual(item.key, title="回冠鲁电话", remind_at="")
    got = next(t for t in TodoFeed().items() if t.key == item.key)
    assert (got.title, got.remind_at) == ("回冠鲁电话", "")
    with pytest.raises(ValueError):
        feed.update_manual(item.key, remind_at="明天上午")
    with pytest.raises(ValueError):
        feed.add_manual("坏时间", "2026-13-40 25:00")


def test_clear_done_removes_only_finished_manual_todos() -> None:
    feed = TodoFeed()
    a = feed.add_manual("做完的")
    b = feed.add_manual("没做完")
    feed.set_manual_done(a.key, True)
    assert feed.clear_done() == 1
    assert [t.key for t in TodoFeed().items()] == [b.key]
    assert feed.clear_done() == 0


def test_a_non_utf8_store_is_quarantined_and_said_through_the_feed() -> None:
    """0.9.0 放行审：GBK 另存的 todos.json 原先一路抛出去，feed 又先记了「读过」，之后手写待办静默成空。"""
    local_store.path().write_bytes("{\"items\": [{\"key\": \"manual:a\", \"title\": \"旧的\"}]}".encode("gbk"))
    feed = TodoFeed()
    assert feed.items() == []
    assert "不是 UTF-8" in feed.note() and ".bak" in feed.note()
    assert feed.add_manual("之后照常能加") and "不是 UTF-8" not in feed.note()


def test_a_failed_first_load_is_retried_not_remembered_as_empty(monkeypatch) -> None:
    """读失败不许先记成「读过」：先置位的话，失败一次之后就再也不重读。"""
    kept = local_store.add("文件里本来就有的")
    real_load = local_store.load
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("第一次读就出事")
        return real_load()

    monkeypatch.setattr(local_store, "load", flaky)
    feed = TodoFeed()
    with pytest.raises(RuntimeError):
        feed.items()
    assert [t.key for t in feed.items()] == [kept.key]                # 第二次重读，东西还在
