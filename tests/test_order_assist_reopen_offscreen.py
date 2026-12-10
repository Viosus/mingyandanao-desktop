# -*- coding: utf-8 -*-
"""订单助手：人一不小心把助手界面关了，再打开时之前的东西还在不在（离屏，2026-12-09，真主窗口）。

用户 2026-12-09：「看一下如果用户一不小心关掉了助手界面，再打开之前的历史还在不在」。三种「关」各走一遍：
1. **收起右边 AI 栏**（标题栏「明言AI」键、面板头的收起键）再打开：同一个对话、刚才说的话、卡片、推荐都在，不再问模型；
   收起时这一单还有事要办，明言AI 键挂红点（找得回来）；
2. **出了文件夹再进**：卡片照此刻的审单详情重拼、推荐从缓存来（不再问模型）、人在卡上点过的值在审单详情里；
   今天自动开过，不再自动开、只挂红点；
3. **关掉程序再开**（同一天）：推荐、卡上点过的值都在（存在库里），不再自动开；刚才那段对话在「对话历史」里。
库是临时 SQLite；模型两路都是假的（推荐那一次数调用次数，对话那一轮照剧本回一句）。"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QEventLoop  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from activity import inbox_board  # noqa: E402
from bll.ai.llm_client import ChatResult  # noqa: E402
from bll.order_assist import settings  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_order  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _pump(pred, timeout: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
        if pred():
            _app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
            return True
    return False


def _bubbles(chat) -> list[tuple[str, str]]:
    from ui.widgets.chat_bubbles import MessageBlock

    out = []
    lay = chat._messages                           # noqa: SLF001
    for i in range(lay.count()):
        w = lay.itemAt(i).widget()
        if isinstance(w, MessageBlock):
            out.append((getattr(w, "role", ""), w.text()))
    return out


def _dot(win) -> bool:
    return bool(getattr(win._content_header._chat_btn, "_dot", False))     # noqa: SLF001


@pytest.fixture
def world(monkeypatch, tmp_path):
    """临时库里一单有缺项的；两路假模型；返回起一扇主窗口的函数。"""
    from bll.ai import chat_service as cs
    from bll.order_assist import advise
    from bll.order_assist import items as items_mod
    from bll.store import db as db_mod

    db_path = str(tmp_path / "reopen.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(p or db_path))
    conn = real(db_path)
    oid = add_order(conn, order_no="JX260101001", project="歇甲庄")
    cf = add_file(conn, oid, "A合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, requirements="1、精磨四边\n2、钢化打3C标+代码\n3、铁架裸片，自提")
    conn.close()
    monkeypatch.setattr(inbox_board, "AUTO", True)
    monkeypatch.setattr(settings, "AUTO", True)
    monkeypatch.setattr(advise, "ENABLED", True)
    monkeypatch.setattr("bll.ai.availability.llm_available", lambda *a, **k: (True, ""))

    picks: dict = {}
    advice_calls: list = []
    live: dict = {}                                # 眼前那扇窗的资源页：假模型照这一单的第一个单选项推荐它的第一个选项

    def fake_llm(messages, **kw):
        text = str(messages[-1].get("content") or "")
        if "值只从这一项的选项" not in text:          # 审单详情读文件那一路：交回空的
            return SimpleNamespace(content="{}", stopped=False, truncated=False, truncated_note="")
        advice_calls.append(text)
        if not picks and live.get("orders") is not None:
            it = choice_item(live["orders"], oid)
            picks[it.key] = it.options[0]
        rows = [{"key": k, "pick": v, "why": ""} for k, v in picks.items()]
        return SimpleNamespace(content=json.dumps({"opening": "", "items": rows}, ensure_ascii=False),
                               stopped=False, truncated=False, truncated_note="")

    monkeypatch.setattr("bll.ai.llm_client.chat", fake_llm)
    replies: list = []

    def fake_chat(messages, **kw):
        cb = kw.get("stream_cb")
        text = replies.pop(0) if replies else "好的。"
        if cb is not None:
            cb(text)
        return ChatResult(content=text)

    monkeypatch.setattr(cs, "chat", fake_chat)

    def make_window():
        from activity.main_window import MainWindow
        from bll.ai.chat_service import ChatService

        win = MainWindow()
        chat = win._chat                           # noqa: SLF001
        chat._service = ChatService(db_path=db_path, cfg={"mock": False})     # noqa: SLF001
        monkeypatch.setattr(win._assist_ctl, "_window_in_front", lambda: True)   # noqa: SLF001 - 离屏窗口不是活动窗
        live["orders"] = win._pages["orders"]      # noqa: SLF001
        return win

    def choice_item(orders, oid_):
        res = orders.inbox_board.result(oid_)
        return next(it for it in items_mod.collect(res) if it.kind == "choice" and it.options)

    made: list = []

    def window():
        w = make_window()
        made.append(w)
        return w

    yield SimpleNamespace(oid=oid, db_path=db_path, window=window, picks=picks, advice_calls=advice_calls,
                          replies=replies, choice_item=choice_item)
    for w in made:
        try:
            w._assist_ctl._stop_worker()           # noqa: SLF001
            w._pages["orders"].inbox_board.shutdown()     # noqa: SLF001
        except RuntimeError:
            pass
        w.deleteLater()
    _app.processEvents()


def _enter(win, oid) -> None:
    orders = win._pages["orders"]                  # noqa: SLF001
    win._go("orders")                              # noqa: SLF001
    orders.refresh()
    orders.enter_folder(oid)
    ctl = win._assist_ctl                          # noqa: SLF001
    _pump(lambda: ctl._worker is None)             # noqa: SLF001
    _app.processEvents()


def _first_open(world):
    """第一次进文件夹：AI 栏自动打开、问一次模型、推荐摆上卡。"""
    win = world.window()
    assert not settings.seen_today(world.oid)
    _enter(win, world.oid)
    assert settings.seen_today(world.oid)
    item = world.choice_item(win._pages["orders"], world.oid)      # noqa: SLF001
    assert world.picks.get(item.key) == item.options[0]
    return win, item, True


def _recommended(win, key):
    card = win._chat.order_card.card()             # noqa: SLF001
    got = next((it for it in card.items if it.key == key), None)
    return got.recommended.value if got is not None and got.recommended is not None else None


def test_closing_the_ai_panel_and_reopening_keeps_everything(world):
    win, item, _ = _first_open(world)
    chat = win._chat                               # noqa: SLF001
    assert win.chat_mode() == "panel"
    assert _recommended(win, item.key) == item.options[0]
    asked = len(world.advice_calls)
    assert asked >= 1
    # 人在对话里说了一句，明言AI 回了一句
    world.replies.append("好的，交货日期记下了。")
    assert chat.submit("交货日期是 12 月 20 日") == ""
    assert _pump(lambda: chat._worker is None)     # noqa: SLF001
    session = chat._session_id                     # noqa: SLF001
    before = _bubbles(chat)
    assert any("12 月 20 日" in t for _r, t in before) and any("记下了" in t for _r, t in before)
    # 卡片收起来（折叠）也算「关」的一种：记住
    chat.order_card.set_folded(True)
    # 一不小心把 AI 栏收了
    win.hide_ai_panel()
    assert win.chat_mode() == "closed"
    assert _dot(win), "这一单还有事要办：收起之后明言AI 键挂红点，找得回来"
    # 再打开
    win.toggle_chat()
    _app.processEvents()
    assert win.chat_mode() == "panel" and not _dot(win)
    assert chat._session_id == session             # noqa: SLF001 - 还是同一个对话
    assert _bubbles(chat) == before                # 刚才说的话都在
    assert not chat.order_card.isHidden() and chat.order_card.folded()
    assert _recommended(win, item.key) == item.options[0]
    assert len(world.advice_calls) == asked, "重新打开不再问模型"


def test_leaving_the_folder_and_coming_back_keeps_picks_and_recommendations(world):
    from bll.inbox import answers
    from bll.store import db

    win, item, _ = _first_open(world)
    orders = win._pages["orders"]                  # noqa: SLF001
    asked = len(world.advice_calls)
    # 卡上点了一个别的项的值（走审单详情那一条）
    res = orders.inbox_board.result(world.oid)
    from bll.order_assist import items as items_mod

    other = next((it, c) for it in win._chat.order_card.card().items for c in it.choices      # noqa: SLF001
                 if it.key != item.key and (items_mod.plan_choice(res, it.key, c.value) or {}).get("do") == "fill")
    win._chat.order_card.choice_picked.emit(other[0].key, other[1].value)                   # noqa: SLF001
    # 出了文件夹：卡片收起，对话不动
    orders.leave_folder()
    assert win._chat.order_card.isHidden()         # noqa: SLF001
    win.hide_ai_panel()
    opened_before = settings.seen_today(world.oid)
    assert opened_before
    _enter(win, world.oid)
    assert win.chat_mode() == "closed" and _dot(win), "今天自动开过：只挂红点"
    win.toggle_chat()
    _app.processEvents()
    assert _recommended(win, item.key) == item.options[0]
    assert len(world.advice_calls) == asked, "推荐从缓存来，不再问模型"
    conn = db.connect()
    try:
        cell = answers.load(conn, world.oid).get(other[0].key)
    finally:
        conn.close()
    assert cell and cell["value"] == other[1].value
    assert other[0].key not in {it.key for it in win._chat.order_card.card().items}          # noqa: SLF001


def test_restarting_the_program_keeps_recommendations_and_the_conversation(world):
    win, item, _ = _first_open(world)
    chat = win._chat                               # noqa: SLF001
    world.replies.append("好的。")
    assert chat.submit("这一单先这样") == ""
    assert _pump(lambda: chat._worker is None)     # noqa: SLF001
    session = chat._session_id                     # noqa: SLF001
    asked = len(world.advice_calls)
    win._assist_ctl._stop_worker()                 # noqa: SLF001
    win._pages["orders"].inbox_board.shutdown()    # noqa: SLF001
    win.close()
    win.deleteLater()
    _app.processEvents()
    # 同一天重开程序
    win2 = world.window()
    _enter(win2, world.oid)
    assert win2.chat_mode() == "closed" and _dot(win2), "同一天：不再自动开、只挂红点"
    win2.toggle_chat()
    _pump(lambda: win2._assist_ctl._worker is None)       # noqa: SLF001 - 推荐从库里的缓存读回来（后台一条查询）
    assert _recommended(win2, item.key) == item.options[0]
    assert len(world.advice_calls) == asked, "推荐存在库里：重开程序也不再问模型"
    ids = [s["id"] for s in win2._chat._service.sessions_with_history(with_history=False)["sessions"]]   # noqa: SLF001
    assert session in ids, "刚才那段对话在「对话历史」里"
    # 真程序里对话页第一次露出来时（showEvent → `_init_service`）读对话列表、打开最新的那个；离屏窗口不 show，这里照那一步走
    chat2 = win2._chat                             # noqa: SLF001
    chat2._reload_sessions()                       # noqa: SLF001
    assert chat2._session_id == session            # noqa: SLF001 - 打开的就是刚才那段
    assert any("这一单先这样" in t for _r, t in _bubbles(chat2))
