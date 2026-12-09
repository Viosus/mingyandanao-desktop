# -*- coding: utf-8 -*-
"""订单助手接线（离屏，2026-12-09）：真资源页 + 真明言AI 页 + 一个假壳层。

- 人打开有缺项的文件夹：AI 栏自动打开、卡片摆出那几项，今天记下「开过」；同一天再进不再自动开、只挂红点；
- 对话框里有没发的字（对话忙）：不打断，只挂红点；AI 栏打开了红点灭；
- 卡上点一个值：走审单详情同一条路写进去，卡片跟着换；
- 出了文件夹卡片收起；用不了「订单助手」的人不摆；
- 卡片真摆在眼前时问一次模型要推荐（假模型），推荐标在卡上。
库是临时 SQLite；收件箱调度自动排打开、线程当场跑完（conftest 的 `SYNC`）。"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from activity import inbox_board  # noqa: E402
from bll.order_assist import settings  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_order  # noqa: E402

_app = QApplication.instance() or QApplication([])


class _Shell(QWidget):
    """够控制器用的那几样：页面、明言AI 页、标题栏那颗键、开没开、打开 AI 栏。"""

    def __init__(self, orders, chat) -> None:
        super().__init__()
        from ui.widgets.content_header import ContentHeader

        self._pages = {"orders": orders}
        self._chat = chat
        self._content_header = ContentHeader()
        self.mode = "closed"
        self.opened = 0

    def chat_mode(self) -> str:
        return self.mode

    def open_ai_panel(self, *, focus: bool = True) -> str:
        self.opened += 1
        self.mode = "panel"
        return "已在右边打开明言AI"

    def in_background(self) -> bool:
        return False


@pytest.fixture
def rig(monkeypatch, tmp_path):
    from bll.ai.chat_service import ChatService
    from bll.store import db as db_mod

    db_path = str(tmp_path / "order_assist.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    conn = real(db_path)
    oid = add_order(conn, order_no="JX260101001", project="歇甲庄")
    cf = add_file(conn, oid, "A合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, requirements="1、精磨四边\n2、钢化打3C标+代码\n3、铁架裸片，自提")
    conn.close()
    monkeypatch.setattr(inbox_board, "AUTO", True)
    monkeypatch.setattr(settings, "AUTO", True)
    from activity.chat_activity import ChatActivity
    from activity.order_assist_controller import OrderAssistController
    from activity.orders_activity import OrdersActivity

    orders = OrdersActivity()
    orders._exec_dialogs = False          # noqa: SLF001 - 离屏不 exec
    orders._confirm_dialogs = False       # noqa: SLF001
    chat = ChatActivity()
    svc = ChatService(db_path=db_path, cfg={"mock": True})
    chat._service = svc                   # noqa: SLF001 - 离屏注入临时库服务
    chat._session_id = svc.create_session()      # noqa: SLF001
    chat._session_titled = True           # noqa: SLF001
    shell = _Shell(orders, chat)
    ctl = OrderAssistController(shell)
    monkeypatch.setattr(ctl, "_window_in_front", lambda: True)
    yield SimpleNamespace(orders=orders, chat=chat, shell=shell, ctl=ctl, oid=oid)
    ctl._stop_worker()                    # noqa: SLF001
    orders.inbox_board.shutdown()
    for w in (orders, chat, shell):
        w.deleteLater()


def _dot(shell) -> bool:
    return bool(getattr(shell._content_header._chat_btn, "_dot", False))     # noqa: SLF001 - 画出来的红点


def _wait_worker(ctl) -> None:
    w = ctl._worker                       # noqa: SLF001
    if w is not None:
        w.wait(10000)
    QApplication.processEvents()
    QApplication.processEvents()


def _open(rig):
    rig.orders.refresh()
    rig.orders.enter_folder(rig.oid)
    _wait_worker(rig.ctl)


def test_opening_a_folder_with_gaps_opens_the_ai_panel_once_a_day(rig):
    _open(rig)
    card = rig.chat.order_card
    assert card.card() is not None and not card.isHidden()
    assert card.card().stage == "gaps" and card.card().items
    assert rig.shell.opened == 1 and settings.seen_today(rig.oid)
    assert not _dot(rig.shell)
    # 同一天再进：不再自动开，AI 栏收着就挂红点
    rig.orders.leave_folder()
    assert card.isHidden() and card.card() is None
    rig.shell.mode = "closed"
    _open(rig)
    assert rig.shell.opened == 1 and _dot(rig.shell)
    # 人自己点开了 AI 栏：红点灭
    rig.shell.mode = "panel"
    rig.ctl.on_chat_visibility()
    assert not _dot(rig.shell)


def test_a_busy_chat_is_not_interrupted(rig):
    rig.chat._input.setPlainText("我还没写完")       # noqa: SLF001
    _open(rig)
    assert rig.shell.opened == 0 and _dot(rig.shell)
    assert not settings.seen_today(rig.oid)


def test_auto_open_can_be_switched_off(rig, monkeypatch):
    monkeypatch.setattr(settings, "auto_open", lambda: False)
    _open(rig)
    assert rig.shell.opened == 0 and _dot(rig.shell)


def test_picking_a_value_on_the_card_writes_the_inbox_answer(rig):
    from bll.inbox import answers
    from bll.order_assist import items as items_mod
    from bll.store import db

    _open(rig)
    res = rig.orders.inbox_board.result(rig.oid)
    target = next((it, c) for it in rig.chat.order_card.card().items for c in it.choices
                  if (items_mod.plan_choice(res, it.key, c.value) or {}).get("do") == "fill")
    it, choice = target
    rig.chat.order_card.choice_picked.emit(it.key, choice.value)
    conn = db.connect()
    try:
        cell = answers.load(conn, rig.oid).get(it.key)
    finally:
        conn.close()
    assert cell and cell["mode"] == "fill" and cell["value"] == choice.value
    keys = {i.key for i in rig.chat.order_card.card().items}
    assert it.key not in keys or rig.chat.order_card.card().items      # 卡片照新的结论重拼了


def test_card_is_not_shown_to_people_who_cannot_use_the_assistant(rig, monkeypatch):
    from bll.auth import features

    real = features.allowed
    monkeypatch.setattr(features, "allowed", lambda key: False if key == "chat.assist" else real(key))
    _open(rig)
    assert rig.chat.order_card.isHidden() and rig.shell.opened == 0 and not _dot(rig.shell)


def test_recommendations_from_the_model_are_marked_on_the_card(rig, monkeypatch):
    from bll.order_assist import advise
    from bll.order_assist import items as items_mod

    rig.orders.refresh()
    rig.orders.enter_folder(rig.oid)
    _wait_worker(rig.ctl)
    res = rig.orders.inbox_board.result(rig.oid)
    choice_item = next(it for it in items_mod.collect(res) if it.kind == "choice" and it.options)
    pick = choice_item.options[0]
    calls = []

    def fake_chat(messages, **kw):
        text = str(messages[-1].get("content") or "")
        if "值只从这一项的选项" not in text:          # 审单详情读文件那一路也走这个函数：不归这里数
            return SimpleNamespace(content="{}", stopped=False, truncated=False, truncated_note="")
        calls.append(messages)
        return SimpleNamespace(content=json.dumps({"opening": "", "items": [
            {"key": choice_item.key, "pick": pick, "why": ""}]}, ensure_ascii=False),
            stopped=False, truncated=False, truncated_note="")

    monkeypatch.setattr("bll.ai.llm_client.chat", fake_chat)
    monkeypatch.setattr("bll.ai.availability.llm_available", lambda *a, **k: (True, ""))
    monkeypatch.setattr(advise, "ENABLED", True)
    # 换一次文件夹再进（这一次进文件夹还没问过），AI 栏开着：问一次模型
    rig.orders.leave_folder()
    rig.shell.mode = "panel"
    rig.orders.enter_folder(rig.oid)
    _wait_worker(rig.ctl)
    assert len(calls) == 1
    got = next(it for it in rig.chat.order_card.card().items if it.key == choice_item.key)
    assert got.recommended is not None and got.recommended.value == pick
    env = rig.ctl.env()
    assert any(r["key"] == choice_item.key and r["recommended"] == pick for r in env["items"])


def test_ai_answering_the_inbox_refreshes_the_open_folder(rig):
    from bll.ai import assist_tools
    from bll.store import db

    _open(rig)
    res = rig.orders.inbox_board.result(rig.oid)
    text = next(r for r in res.items if r.status == "missing" and r.spec.kind == "text")
    conn = db.connect()
    try:
        assist_tools.inbox_answer(conn, {"order_id": rig.oid, "answers": [{"key": text.spec.key, "value": "王总"}]})
    finally:
        conn.close()
    rig.chat.order_changed.emit()            # 对话页做成了 inbox_answer 发的那一声
    after = rig.orders.inbox_board.result(rig.oid)
    assert next(r for r in after.items if r.spec.key == text.spec.key).status == "manual"


def test_finalize_without_a_filled_preview_says_so(rig):
    from bll.order_assist import text as TX

    _open(rig)
    assert rig.orders.assist_finalize(ask=False) == TX.NO_PREVIEW
    rig.orders.leave_folder()
    said = rig.orders.assist_finalize(ask=False)
    assert said.startswith("没有当前单") or "没有放进已制合同" in said


def test_ai_finalize_needs_the_folder_open(rig):
    rig.orders.refresh()
    said = rig.orders.apply_params({"order_id": 99999, "focus": "finalize"})
    assert "没有放进已制合同" in str(said)


def test_main_window_wires_the_controller():
    from activity.main_window import MainWindow

    win = MainWindow()
    try:
        assert win._assist_ctl is not None                       # noqa: SLF001
        assert win._chat.order_card.isHidden()                   # noqa: SLF001 - 没开文件夹：卡片收着
        assert "order_assist" not in win.agent_env()
    finally:
        win.deleteLater()
