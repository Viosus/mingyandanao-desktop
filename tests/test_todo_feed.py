# -*- coding: utf-8 -*-
"""待办的数据源（activity/todo_feed.py）与它下面的纯函数（2026-09-27 S5 #5；2026-11-05 三端互通）。

假 client、全程不联网。2026-11-05 起待办存在明言大脑服务器上（`bll/todos/server_todos`）：一次 `GET /api/todos`
取本人全部待办（记录上的「会后」与个人待办）、登录着加的落服务器、本机文件里的下一次取时搬上去、老服务器（405）照旧存本机；
AI 提的只能勾、改提醒；服务器上的提醒也弹（过了点半小时以上的不补弹）；节流、没会话 / 断网时同步说原因不起线程、
勾选成功与失败放回、每次变动都发 `changed`。

2026-10-12：「单子卡在哪一步」那一源拿掉了；手写待办加了提醒时间——首页只摆到点了、没做完的（`home_items`），
到点没弹过的交给提醒（`due_unnotified`），「稍后再提醒」挪时间、改了提醒时间清掉「弹过」。"""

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
from bll.brain.models import Card  # noqa: E402
from bll.todos import local_store, notified, server_todos  # noqa: E402
from bll.todos.model import KIND_MANUAL, KIND_MEETING, open_count  # noqa: E402
from tests import probes_brain as pb  # noqa: E402

_app = QApplication.instance() or QApplication([])

pytestmark = pytest.mark.usefixtures("no_slot_errors")


@pytest.fixture(autouse=True)
def _settle_threads():
    yield
    brain_tasks.wait_all(3000)
    _app.processEvents()


@pytest.fixture(autouse=True)
def _todo_settings(monkeypatch):
    """缺省 2 分钟 / 做完的 50 条；用例要改的自己再 patch（feed 是在 `refresh_meetings` 那一刻现读的）。"""
    monkeypatch.setattr(brain_settings, "load_settings", lambda: brain_settings.settings_from({}))


def _set_settings(monkeypatch, **todos) -> None:
    monkeypatch.setattr(brain_settings, "load_settings",
                        lambda: brain_settings.settings_from({"todos": todos}))


# ════════════════════════════════════════════════════════════════ 假服务器

BOOK = 900


class FakeClient:
    """2026-11-05 那一组接口：`list_todos` / `add_todo` / `set_card` / `delete_card`，记下每一次调用。

    `personal_api=False` = 0.25.0 及以前的老服务器（`POST /api/todos` 405、改卡不认 `title`）。"""

    def __init__(self, cards=None, *, personal_api=True, set_card_error=None, list_error=None,
                 add_error=None, page_cap=None, total=True):
        #: `add_todo` 先等它（`threading.Event`）：用例借它把加的那一条卡在路上，看还没回来时改、勾、删
        self.gate = None
        self.cards = [dict(c) for c in (cards or [])]
        self.personal_api = personal_api
        self.set_card_error = set_card_error
        self.list_error = list_error
        self.add_error = add_error
        self.page_cap = page_cap
        self.total = total
        self.calls = []
        self.closed = 0

    def list_todos(self, *, resolved=None, limit=200, offset=0):
        self.calls.append(("list", resolved, limit, offset))
        if self.list_error is not None:
            raise self.list_error
        rows = [c for c in self.cards if resolved is None or bool(c.get("resolved")) == resolved]
        n = min(limit, self.page_cap) if self.page_cap else limit
        page = rows[offset:offset + n]
        return [Card.from_api(c) for c in page], (len(rows) if self.total else None)

    def add_todo(self, title, remind_at=None):
        self.calls.append(("add", title, remind_at))
        if self.gate is not None:
            self.gate.wait(5)
        if self.add_error is not None:
            raise self.add_error
        if not self.personal_api:
            raise BrainError("server", "明言大脑服务器出错了（状态码 405）", status=405)
        cid = max([c["id"] for c in self.cards] + [900]) + 1
        card = {"id": cid, "meeting_id": BOOK, "kind": "todo", "title": " ".join(title.split()), "rule_id": "manual",
                "resolved": False, "remind_at": remind_at, "personal": True, "ts": "2026-11-05 10:00:00"}
        self.cards.append(card)
        return Card.from_api(card)

    def _find(self, mid, card_id):
        for c in self.cards:
            if c["id"] == card_id and c["meeting_id"] == mid:
                return c
        raise BrainError("not_found", "没有这条", status=404)

    def set_card(self, mid, card_id, **kw):
        self.calls.append(("set_card", mid, card_id, dict(kw)))
        if self.set_card_error is not None:
            raise self.set_card_error
        c = self._find(mid, card_id)
        if "title" in kw and self.personal_api:
            if c.get("rule_id") != "manual":
                raise BrainError("invalid", "AI 提的待办不能改内容，可以勾掉", status=400)
            c["title"] = kw["title"]
        if kw.get("resolved") is not None:
            c["resolved"] = bool(kw["resolved"])
        if "remind_at" in kw:
            c["remind_at"] = kw["remind_at"]
        # PATCH 回的卡不带 personal / 客户（同真服务器 `_card_dict`）
        out = {k: v for k, v in c.items() if k not in ("personal", "customer_id", "customer_name",
                                                       "meeting_started_at")}
        return Card.from_api(out)

    def delete_card(self, mid, card_id):
        self.calls.append(("delete_card", mid, card_id))
        c = self._find(mid, card_id)
        self.cards.remove(c)
        return {"ok": True}

    def close(self):
        self.closed += 1


def _card(card_id, mid, title, started="2026-09-20 10:00:00", **extra):
    d = {"id": card_id, "meeting_id": mid, "kind": "todo", "title": title, "resolved": False,
         "meeting_started_at": started, "rule_id": "dp-1", "personal": False}
    d.update(extra)
    return d


def _mine(card_id, title, **extra):
    d = {"id": card_id, "meeting_id": BOOK, "kind": "todo", "title": title, "resolved": False,
         "rule_id": "manual", "personal": True, "ts": "2026-11-01 08:00:00"}
    d.update(extra)
    return d


def _server(**kw):
    return FakeClient([
        _card(11, 100, "**回电**确认交期 ✅", "2026-09-21 09:00:00", payload={"due_text": "月底前"},
              customer_id=1, customer_name="山东冠鲁"),
        _card(21, 200, "发两套报价", "2026-09-19 15:00:00", customer_id=2, customer_name="米兰之窗"),
        _card(22, 200, "没有时间的那条", None, customer_id=2, customer_name="米兰之窗"),
    ], **kw)


def _feed(client) -> TodoFeed:
    feed = TodoFeed()
    feed.client_factory = lambda: client
    return feed


def _fetch(feed: TodoFeed, force=False) -> bool:
    started = feed.refresh_meetings(force=force)
    assert pb.wait_idle(feed, 5000)
    return started


def _by_key(feed, key):
    return next(t for t in feed.items() if t.key == key)


# ════════════════════════════════════════════════════════════════ 纯函数（server_todos）

def test_cards_become_items_with_the_right_shape() -> None:
    items = server_todos.fetch(_server(), done_limit=0)
    assert [t.key for t in items] == ["meeting:100:11", "meeting:200:21", "meeting:200:22"]
    first = items[0]
    assert first.kind == KIND_MEETING and first.title == "回电确认交期"       # 剥掉 Markdown 与 emoji
    assert first.detail == "山东冠鲁　时间要求：月底前" and first.when == "2026-09-21 09:00:00"
    assert first.target == ("meetings", {"meeting_id": 100}) and first.done is False
    assert first.remote and not first.can_edit() and first.can_remind() and first.can_toggle()
    mine = server_todos.card_to_item(Card.from_api(_mine(901, "周五前回电话", remind_at="2026-11-06 09:00")))
    assert mine.kind == KIND_MANUAL and mine.target is None and mine.detail == ""
    assert mine.can_edit() and mine.remind_at == "2026-11-06 09:00" and mine.created_at == "2026-11-01 08:00:00"
    nobody = server_todos.card_to_item(Card.from_api(_card(31, 300, "备忘", None)))
    assert nobody.detail == "未关联客户"


def test_fetch_pages_through_open_todos_and_takes_the_recent_done_ones() -> None:
    cards = [_card(i, 100, f"第{i}条") for i in range(1, 8)] + [_card(50, 100, "做完的", resolved=True)]
    client = FakeClient(cards, page_cap=3, total=False)
    got = server_todos.fetch(client, done_limit=5)
    assert [t.title for t in got if not t.done] == [f"第{i}条" for i in range(1, 8)], "没给总数也翻到底"
    assert [t.title for t in got if t.done] == ["做完的"]
    assert ("list", True, 5, 0) in client.calls
    quiet = FakeClient(cards)
    server_todos.fetch(quiet, done_limit=0)
    assert all(c[1] is False for c in quiet.calls), "done_limit=0：做完的一条都不取"


def test_fetch_stops_when_cancelled_and_lets_brain_errors_through() -> None:
    with pytest.raises(BrainError) as exc:
        server_todos.fetch(_server(), cancel=lambda: True)
    assert exc.value.kind == "cancelled"
    broken = _server(list_error=BrainError("timeout", "明言大脑服务器太久没有回应，请稍后重试。"))
    with pytest.raises(BrainError):
        server_todos.fetch(broken)


# ════════════════════════════════════════════════════════════════ 数据源：取

def test_a_fresh_feed_is_empty_and_quiet() -> None:
    feed = TodoFeed()
    assert feed.items() == [] and feed.note() == "" and not feed.is_busy()
    assert open_count(feed.items()) == 0


def test_fetch_fills_the_list_emits_signals_and_closes_the_client() -> None:
    client = _server()
    feed = _feed(client)
    changed, busy = [], []
    feed.changed.connect(lambda: changed.append(feed.note()))
    feed.busy_changed.connect(busy.append)
    assert _fetch(feed) is True
    assert busy == [True, False]
    assert feed.note() == ""
    assert [t.key for t in feed.items()] == ["meeting:200:21", "meeting:100:11", "meeting:200:22"]  # 按时间，没时间的最后
    assert any(n.startswith("正在跟明言大脑服务器对待办") for n in changed)
    assert changed[-1] == feed.note()
    assert client.closed == 1
    assert [c[0] for c in client.calls] == ["list", "list"], "一次取未完成的、一次取做完的，不再逐家翻客户"


def test_aggregate_order_across_local_personal_and_record_todos() -> None:
    client = _server()
    client.cards.append(_mine(901, "服务器上的个人待办", ts="2026-10-01 08:00:00"))
    feed = _feed(client)
    _fetch(feed)
    local = local_store.add("本机还没传上去的")
    feed.reload_manual()
    assert pb.wait_idle(feed, 5000)
    keys = [t.key for t in feed.items()]
    assert keys[:2] == ["meeting:900:902", "meeting:900:901"], "个人待办新的在前（本机那条搬上去成了 902）"
    assert all(not k.startswith("manual:") for k in keys), "本机那条已经搬上去了"
    assert local.key not in keys
    assert keys[-3:] == ["meeting:200:21", "meeting:100:11", "meeting:200:22"], "会后那一组排在最后"
    assert not hasattr(feed, "set_stage_states"), "「单子卡在哪一步」那一源 2026-10-12 拿掉了"


def test_refresh_is_throttled_until_sync_minutes_pass_or_forced(monkeypatch) -> None:
    _set_settings(monkeypatch, sync_minutes=2)
    client = _server()
    feed = _feed(client)
    assert _fetch(feed) is True
    lists = lambda: sum(1 for c in client.calls if c[0] == "list")    # noqa: E731
    assert lists() == 2
    assert _fetch(feed) is False and lists() == 2                     # 刚取过：不再打网
    assert _fetch(feed, force=True) is True and lists() == 4          # 强制：一定取
    feed._last_ok = time.monotonic() - 3 * 60                         # noqa: SLF001 - 过了 2 分钟
    assert _fetch(feed) is True and lists() == 6


def test_fetch_failure_keeps_the_last_list_and_says_why() -> None:
    client = _server()
    feed = _feed(client)
    _fetch(feed)
    assert len(feed.items()) == 3
    client.list_error = BrainError("timeout", "明言大脑服务器太久没有回应，请稍后重试。")
    assert _fetch(feed, force=True) is True
    assert len(feed.items()) == 3                                     # 列不出不等于没有
    assert feed.note() == "服务器上的待办没取到：明言大脑服务器太久没有回应，请稍后重试。"
    assert not feed.is_busy()


def test_no_session_or_blocked_network_is_decided_before_any_thread() -> None:
    """默认工厂 + conftest 的断网：同步说原因、不起任务、不发 busy。"""
    feed = TodoFeed()
    busy = []
    feed.busy_changed.connect(busy.append)
    live_before = len(brain_tasks.live_tasks())
    assert feed.refresh_meetings(force=True) is False
    assert feed.note() == "服务器上的待办没取：测试不联网"
    assert busy == [] and len(brain_tasks.live_tasks()) == live_before

    from bll.brain.client import BrainClient

    def no_session(**kw):
        raise BrainError("no_session", NO_SESSION_MSG)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(BrainClient, "from_login", classmethod(lambda cls, **kw: no_session()))
        assert feed.refresh_meetings(force=True) is False
    assert feed.note() == f"服务器上的待办没取：{NO_SESSION_MSG}"


# ════════════════════════════════════════════════════════════════ 数据源：勾、改、删

def test_set_meeting_done_writes_to_the_server_and_keeps_the_result() -> None:
    client = _server()
    feed = _feed(client)
    _fetch(feed)
    changed = []
    feed.changed.connect(lambda: changed.append(True))
    assert feed.set_meeting_done("meeting:100:11", True) is True
    assert _by_key(feed, "meeting:100:11").done is True                # 先改本地
    assert pb.wait_idle(feed, 5000)
    assert ("set_card", 100, 11, {"resolved": True}) in client.calls
    assert _by_key(feed, "meeting:100:11").done is True and len(changed) >= 2
    assert feed.set_meeting_done("meeting:9:9", True) is False        # 清单里没有
    assert feed.set_meeting_done("manual:abc", True) is False         # 不是服务器上的


def test_set_meeting_done_failure_reverts_and_says_why() -> None:
    client = _server()
    client.set_card_error = BrainError("server", "明言大脑服务器出错了（状态码 500）")
    feed = _feed(client)
    _fetch(feed)
    assert feed.set_meeting_done("meeting:200:21", True) is True
    assert _by_key(feed, "meeting:200:21").done is True
    assert pb.wait_idle(feed, 5000)
    assert _by_key(feed, "meeting:200:21").done is False              # 放回去了
    assert feed.note() == "待办没改成：明言大脑服务器出错了（状态码 500）"


def test_adding_while_online_lands_on_the_server_not_in_the_local_file() -> None:
    client = _server()
    feed = _feed(client)
    _fetch(feed)
    placeholder = feed.add_manual("周五前回电话", "2099-01-02 09:00")
    assert placeholder.kind == KIND_MANUAL and placeholder in feed.items()
    assert pb.wait_idle(feed, 5000)
    assert ("add", "周五前回电话", "2099-01-02 09:00") in client.calls
    mine = [t for t in feed.items() if t.title == "周五前回电话"]
    assert len(mine) == 1 and mine[0].key.startswith("meeting:900:") and mine[0].can_edit()
    assert local_store.load() == [], "加到服务器上了，本机文件不存"


def _drain(feed, rounds: int = 4) -> None:
    """加的那一条回来之后还要补写几下（改内容、勾、删）：一轮一轮等到都回来。"""
    for _ in range(rounds):
        assert pb.wait_idle(feed, 5000)
        brain_tasks.wait_all(3000)
        _app.processEvents()


def test_a_pending_todo_can_be_edited_ticked_and_renamed() -> None:
    """2026-12-12 用户第 7 条「写了新的也不能修改」：加了还没回来的那一条照样能改、能勾（原先占位 editable=False、
    改它返回 False 而页面照样说「改好了」）；回来了照记下的补写服务器，新键记下来，拿老键也认得。"""
    import threading

    client = _server()
    client.gate = threading.Event()
    feed = _feed(client)
    _fetch(feed)
    moved = []
    feed.key_moved.connect(lambda a, b: moved.append((a, b)))
    ph = feed.add_manual("周五前回电话")
    assert ph.key.startswith("pending:") and ph.can_edit(), "占位那一条能改"
    assert feed.update_manual(ph.key, title="周五前回电话给冠鲁", remind_at="2099-01-02 09:00") is True
    assert feed.set_manual_done(ph.key, True) is True
    shown = _by_key(feed, ph.key)
    assert shown.title == "周五前回电话给冠鲁" and shown.done and shown.remind_at == "2099-01-02 09:00"
    client.gate.set()
    _drain(feed)
    new = feed.current_key(ph.key)
    assert new.startswith("meeting:900:") and moved == [(ph.key, new)]
    card = next(c for c in client.cards if c.get("personal"))
    assert card["title"] == "周五前回电话给冠鲁" and card["remind_at"] == "2099-01-02 09:00"
    assert card["resolved"] is True, "回来了照记下的补勾"
    assert _by_key(feed, new).title == "周五前回电话给冠鲁" and _by_key(feed, new).can_edit()
    assert feed.update_manual(ph.key, remind_at="") is True, "拿老键来改也认得"
    _drain(feed)
    assert card["remind_at"] is None


def test_a_pending_todo_removed_before_it_lands_is_deleted_after() -> None:
    import threading

    client = _server()
    client.gate = threading.Event()
    feed = _feed(client)
    _fetch(feed)
    ph = feed.add_manual("写错了的")
    assert feed.remove_manual(ph.key) is True
    assert all(t.key != ph.key for t in feed.items()), "先从清单上拿掉"
    client.gate.set()
    _drain(feed)
    assert any(c[0] == "delete_card" for c in client.calls), "回来了再删服务器上的"
    assert not any(c.get("personal") for c in client.cards)
    assert all(t.title != "写错了的" for t in feed.items())


def test_a_pending_todo_that_falls_back_locally_keeps_its_edits() -> None:
    import threading

    client = _server(add_error=BrainError("offline", "连不上明言大脑服务器", maybe_sent=False))
    client.gate = threading.Event()
    feed = _feed(client)
    _fetch(feed)
    ph = feed.add_manual("断网时记的")
    feed.update_manual(ph.key, title="断网时记的（改过）")
    feed.set_manual_done(ph.key, True)
    client.gate.set()
    _drain(feed)
    saved = local_store.load()
    assert [(t.title, t.done) for t in saved] == [("断网时记的（改过）", True)]
    assert feed.current_key(ph.key) == saved[0].key


def test_edits_on_a_maybe_sent_add_are_said_lost() -> None:
    import threading

    from activity.todo_feed import PENDING_EDITS_LOST

    client = _server(add_error=BrainError("timeout", "明言大脑服务器太久没有回应，请稍后重试。"))
    client.gate = threading.Event()
    feed = _feed(client)
    _fetch(feed)
    ph = feed.add_manual("超时的那条")
    feed.update_manual(ph.key, title="超时的那条（改过）")
    client.gate.set()
    _drain(feed)
    assert feed.note().startswith("不确定这条待办加上没有：") and PENDING_EDITS_LOST in feed.note()


def test_a_patch_without_rule_id_keeps_the_todo_editable() -> None:
    """`_keep_shape` 照原来那一条的 editable：PATCH 回的卡没带 rule_id 时，原先改一下就成了「AI 提的」、再也改不了。"""

    class _Bare:
        def set_card(self, mid, card_id, **kw):
            return Card.from_api({"id": card_id, "meeting_id": mid, "kind": "todo", "title": kw.get("title") or "x",
                                  "resolved": False})

    mine = server_todos.card_to_item(Card.from_api(_mine(901, "周五前回电话")))
    assert mine.can_edit()
    out = server_todos.update(_Bare(), mine, title="周五前回电话给冠鲁")
    assert out.can_edit() and out.title == "周五前回电话给冠鲁"
    added = server_todos.add(FakeClient(), "新的一条")
    assert added.editable is True


def test_an_old_server_keeps_the_todo_on_this_computer_and_stops_trying() -> None:
    client = _server(personal_api=False)
    feed = _feed(client)
    _fetch(feed)
    feed.add_manual("老服务器上记的")
    assert pb.wait_idle(feed, 5000)
    assert [t.title for t in local_store.load()] == ["老服务器上记的"]
    assert feed.note() == "这条先记在这台电脑上：明言大脑服务器还不能存个人待办。"
    adds = sum(1 for c in client.calls if c[0] == "add")
    feed.add_manual("第二条")
    assert pb.wait_idle(feed, 5000)
    assert sum(1 for c in client.calls if c[0] == "add") == adds, "知道了服务器不认，半小时内不再试"
    assert [t.title for t in local_store.load()] == ["老服务器上记的", "第二条"]


def test_an_add_that_may_have_reached_the_server_is_not_also_kept_locally() -> None:
    client = _server(add_error=BrainError("timeout", "明言大脑服务器太久没有回应，请稍后重试。"))
    feed = _feed(client)
    _fetch(feed)
    feed.add_manual("超时的那条")
    assert pb.wait_idle(feed, 5000)
    assert local_store.load() == [], "可能已经到了服务器：落本机就是两条"
    assert feed.note().startswith("不确定这条待办加上没有：")
    assert sum(1 for c in client.calls if c[0] == "list") >= 4, "以服务器为准再取一次"


def test_an_add_that_never_left_goes_to_the_local_file_and_moves_up_next_time() -> None:
    client = _server(add_error=BrainError("offline", "连不上明言大脑服务器", maybe_sent=False))
    feed = _feed(client)
    _fetch(feed)
    feed.add_manual("断网时记的", "2099-01-02 09:00")
    assert pb.wait_idle(feed, 5000)
    assert [t.title for t in local_store.load()] == ["断网时记的"]
    assert feed.note().startswith("这条先记在这台电脑上，连上明言大脑服务器之后自动传上去：")
    client.add_error = None
    assert _fetch(feed, force=True) is True
    assert local_store.load() == [], "搬上去了，本机文件里删掉"
    assert [(c["title"], c["remind_at"]) for c in client.cards if c.get("personal")] == [("断网时记的", "2099-01-02 09:00")]
    assert "原来存在这里的 1 条待办已经传到明言大脑服务器上" in feed.note()
    assert [t.title for t in feed.items() if t.kind == KIND_MANUAL] == ["断网时记的"]


def test_pushing_local_todos_keeps_done_and_reminded_state() -> None:
    a = local_store.add("做完了的")
    local_store.set_done(a.key, True)
    b = local_store.add("提醒过的", "2026-11-05 08:00")
    local_store.mark_notified({b.key})
    client = _server()
    feed = _feed(client)
    _fetch(feed)
    pushed = {c["title"]: c for c in client.cards if c.get("personal")}
    assert pushed["做完了的"]["resolved"] is True
    assert pushed["提醒过的"]["remind_at"] == "2026-11-05 08:00"
    key = f"meeting:900:{pushed['提醒过的']['id']}"
    assert notified.load().get(key) == "2026-11-05 08:00", "在本机弹过的，搬上去之后不再弹一遍"
    assert local_store.load() == []


def test_an_old_server_leaves_local_todos_untouched_when_syncing() -> None:
    local_store.add("先存本机")
    client = _server(personal_api=False)
    feed = _feed(client)
    _fetch(feed)
    assert [t.title for t in local_store.load()] == ["先存本机"]
    assert [t.title for t in feed.items() if t.kind == KIND_MANUAL] == ["先存本机"]
    assert feed.note() == ""


def test_editing_a_server_todo_and_ai_todos_only_take_a_reminder() -> None:
    client = _server()
    client.cards.append(_mine(901, "回电话"))
    feed = _feed(client)
    _fetch(feed)
    assert feed.update_manual("meeting:900:901", title="回冠鲁电话", remind_at="2099-01-02 09:00") is True
    assert _by_key(feed, "meeting:900:901").title == "回冠鲁电话"        # 先改本地
    assert pb.wait_idle(feed, 5000)
    mine = next(c for c in client.cards if c["id"] == 901)
    assert (mine["title"], mine["remind_at"]) == ("回冠鲁电话", "2099-01-02 09:00")
    assert feed.update_manual("meeting:100:11", title="改它") is False, "AI 提的不改内容"
    assert feed.update_manual("meeting:100:11", remind_at="2099-01-03 10:00") is True
    assert pb.wait_idle(feed, 5000)
    ai = next(c for c in client.cards if c["id"] == 11)
    assert ai["remind_at"] == "2099-01-03 10:00" and ai["title"].startswith("**回电**")
    assert _by_key(feed, "meeting:100:11").detail == "山东冠鲁　时间要求：月底前", "PATCH 回的卡不带客户：照原来的"


def test_an_old_server_ignoring_title_is_said_and_refetched() -> None:
    client = _server(personal_api=False)
    client.cards.append(_mine(901, "回电话"))
    feed = _feed(client)
    _fetch(feed)
    feed.update_manual("meeting:900:901", title="改了没改上")
    assert pb.wait_idle(feed, 5000)
    assert _by_key(feed, "meeting:900:901").title == "回电话"
    assert feed.note() == f"待办没改成：{server_todos.TITLE_NOT_SAVED}"


def test_removing_a_server_todo_and_ai_todos_cannot_be_removed() -> None:
    client = _server()
    client.cards.append(_mine(901, "删掉的"))
    feed = _feed(client)
    _fetch(feed)
    assert feed.remove_manual("meeting:100:11") is False
    assert feed.remove_manual("meeting:900:901") is True
    assert all(t.key != "meeting:900:901" for t in feed.items())
    assert pb.wait_idle(feed, 5000)
    assert all(c["id"] != 901 for c in client.cards)


def test_clear_done_removes_finished_server_todos_it_may_remove() -> None:
    client = _server()
    client.cards.append(_mine(901, "做完的个人待办", resolved=True))
    client.cards[0]["resolved"] = True                                   # AI 提的做完了：服务器不让删
    feed = _feed(client)
    _fetch(feed)
    assert feed.clear_done() == 1
    assert pb.wait_idle(feed, 5000)
    assert [c["id"] for c in client.cards if c.get("resolved")] == [11]


def test_reminders_set_on_the_phone_pop_here_but_not_stale_ones() -> None:
    from datetime import datetime, timedelta

    now = datetime(2026, 11, 5, 10, 0)
    client = _server()
    client.cards.append(_mine(901, "手机上设的", remind_at="2026-11-05 09:50"))
    client.cards.append(_mine(902, "上个月的", remind_at="2026-10-01 09:00"))
    client.cards[0]["remind_at"] = "2026-11-05 09:55"                  # 会后那条也能设提醒
    feed = _feed(client)
    _fetch(feed)
    assert {t.key for t in feed.due_unnotified(now)} == {"meeting:900:901", "meeting:100:11"}
    feed.mark_notified(["meeting:900:901"])
    assert notified.load() == {"meeting:900:901": "2026-11-05 09:50"}
    assert {t.key for t in feed.due_unnotified(now)} == {"meeting:100:11"}
    again = _feed(client)
    _fetch(again)
    assert {t.key for t in again.due_unnotified(now)} == {"meeting:100:11"}, "弹过的记在这台电脑上，重开也不再弹"
    assert again.next_remind(now - timedelta(hours=1)) == datetime(2026, 11, 5, 9, 55), "弹过的不再算「下一个」"


def test_snoozing_a_server_todo_moves_its_reminder_on_the_server() -> None:
    from datetime import datetime

    client = _server()
    client.cards.append(_mine(901, "回电话", remind_at="2026-11-05 09:50"))
    feed = _feed(client)
    _fetch(feed)
    assert feed.snooze(["meeting:900:901"], 10, now=datetime(2026, 11, 5, 10, 0)) == 1
    assert pb.wait_idle(feed, 5000)
    assert next(c for c in client.cards if c["id"] == 901)["remind_at"] == "2026-11-05 10:10"


# ════════════════════════════════════════════════════════════════ 本机文件（没登录 / 单机）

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
