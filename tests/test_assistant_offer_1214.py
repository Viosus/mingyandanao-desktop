"""从明言AI 直接进订单助手；说到工作流程时相关的助手跳出来问要不要启用（2026-12-14 用户第 1、3 条）。

用户原话：「1. 没有在ai会话界面直接进入订单助手的途径。」「3. 当提起任何工作相关的流程的时候，相关的助手已经可以跳出来和用户确认
要不要启用助手了。」

锁这几件：
① `assistant_offer`（常驻、只读、只在电脑版）：订单助手要认得出是哪一单（看不见的当没有），别的助手要这个人用得了，维护模式不提；
   核上了往 `ctx.outputs` 交 `{"offer": …}`，回给模型的那一句说摆了、用户点了才换；
② 对话页把那一项摆成「启用 X：对象？」小卡，「启用」订单助手 = 换到那一单的订单助手对话 + 左边开那一单的文件夹，别的 = 换模式；
   「不用」收起；眼前已经是它就不摆；
③ 「模式切换」里多一项「订单助手…」（用得了订单助手才摆），挑一单就进去。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from bll.ai import assistant_tools, tools, work_modes  # noqa: E402
from bll.store import db as db_mod  # noqa: E402

_app = QApplication.instance() or QApplication([])


class _Ctx:
    def __init__(self, mode: str = "normal"):
        self.outputs: list = []
        self.mode = mode


def _conn(tmp_path):
    conn = db_mod.connect(str(tmp_path / "offer.db"))
    conn.execute("INSERT INTO orders (order_no, customer, project_name) VALUES (?, ?, ?)",
                 ("JX260901001", "山东冠鲁", "一期"))
    conn.commit()
    return conn


# ---------------------------------------------------------------- ① 工具

def test_the_tool_is_core_readonly_and_desktop_only():
    spec = tools.TOOLS["assistant_offer"]
    assert "assistant_offer" in tools.CORE_TOOLS and tools.group_of("assistant_offer") == ""
    assert spec.readonly and spec.needs_ctx and spec.needs_data == "desktop"
    from bll.ai.tool_names import tool_name_zh

    assert tool_name_zh("assistant_offer") == "提议启用助手"


def test_an_order_offer_names_the_order(tmp_path, monkeypatch):
    monkeypatch.setattr(work_modes, "order_flow_allowed", lambda: True)
    conn = _conn(tmp_path)
    ctx = _Ctx()
    said = assistant_tools.assistant_offer(conn, {"assistant": "order_flow", "order_no": "JX260901001"}, ctx)
    conn.close()
    assert "已在对话里摆出" in said and "用户点「启用」才换" in said
    assert ctx.outputs == [{"offer": {"kind": "order_flow", "name": "订单助手", "order_id": 1,
                                      "title": "山东冠鲁 · 一期 · JX260901001"}}]


def test_no_card_for_an_unknown_order_or_assistant_or_maintenance(tmp_path, monkeypatch):
    monkeypatch.setattr(work_modes, "order_flow_allowed", lambda: True)
    conn = _conn(tmp_path)
    for args in ({"assistant": "order_flow", "order_no": "JX999"}, {"assistant": "order_flow"},
                 {"assistant": "maintenance"}, {"assistant": "normal"}, {"assistant": "不存在的"}, {}):
        ctx = _Ctx()
        said = assistant_tools.assistant_offer(conn, args, ctx)
        assert "没有摆卡" in said and ctx.outputs == [], args
    conn.close()


def test_no_order_card_for_someone_who_cannot_use_the_order_assistant(tmp_path, monkeypatch):
    monkeypatch.setattr(work_modes, "order_flow_allowed", lambda: False)
    conn = _conn(tmp_path)
    ctx = _Ctx()
    assert "用不了订单助手" in assistant_tools.assistant_offer(conn, {"assistant": "order", "order_id": 1}, ctx)
    conn.close()
    assert ctx.outputs == []


def test_a_mode_offer_and_no_second_card_when_already_there(tmp_path, monkeypatch):
    plant = next(m for m in work_modes.builtins() if m.key == "plant")
    monkeypatch.setattr(work_modes, "available", lambda conn, owner=None: ([plant], ""))
    conn = _conn(tmp_path)
    ctx = _Ctx()
    assistant_tools.assistant_offer(conn, {"assistant": "plant"}, ctx)
    assert ctx.outputs == [{"offer": {"kind": "plant", "name": plant.name, "order_id": None, "title": ""}}]
    again = _Ctx(mode="plant")
    assert "已经是" in assistant_tools.assistant_offer(conn, {"assistant": "plant"}, again) and again.outputs == []
    conn.close()


# ---------------------------------------------------------------- ② 对话页那张卡

def _page():
    from activity.chat_activity import ChatActivity

    page = ChatActivity()
    page._exec_dialogs = False                                   # noqa: SLF001
    page._session_id = 3                                         # noqa: SLF001
    return page


def _offer_cards(page) -> list:
    from ui.widgets.assistant_offer import AssistantOfferCard

    shown = [page._messages.itemAt(i).widget() for i in range(page._messages.count())]   # noqa: SLF001
    return [w for w in shown if isinstance(w, AssistantOfferCard)]


def test_accepting_an_order_offer_enters_its_flow_and_opens_its_folder(monkeypatch):
    page = _page()
    entered: list = []
    went: list = []
    monkeypatch.setattr(page, "enter_order_flow", lambda oid, title="", auto=False: entered.append((oid, auto)) or "")
    monkeypatch.setattr(page, "request_navigate", lambda key, params: went.append((key, params)) or "")
    page._on_file_ready({"offer": {"kind": "order_flow", "name": "订单助手", "order_id": 5,      # noqa: SLF001
                                   "title": "山东冠鲁 · 一期 · JX260901001"}})
    cards = _offer_cards(page)
    assert len(cards) == 1
    assert cards[0]._question.text() == "启用订单助手：山东冠鲁 · 一期 · JX260901001？"         # noqa: SLF001
    cards[0].findChild(QPushButton, "assistantOfferYes").click()
    assert entered == [(5, False)] and went == [("orders", {"order_id": 5})]
    assert cards[0]._said.text() == "已启用订单助手。"                                      # noqa: SLF001
    assert cards[0].findChild(QPushButton, "assistantOfferYes").isHidden()
    page.deleteLater()


def test_a_refused_switch_keeps_the_buttons_and_says_why(monkeypatch):
    page = _page()
    monkeypatch.setattr(page, "enter_order_flow", lambda oid, title="", auto=False: "上一个问题还在回答，没打开订单助手。")
    page._on_file_ready({"offer": {"kind": "order_flow", "name": "订单助手", "order_id": 5, "title": "甲"}})  # noqa: SLF001
    card = _offer_cards(page)[0]
    card.findChild(QPushButton, "assistantOfferYes").click()
    assert "没打开订单助手" in card._said.text()                                            # noqa: SLF001
    assert not card.findChild(QPushButton, "assistantOfferYes").isHidden()
    page.deleteLater()


def test_accepting_a_mode_offer_switches_this_conversation(monkeypatch):
    page = _page()
    monkeypatch.setattr(page, "_switch_mode", lambda key: setattr(page, "_mode", key))
    page._on_file_ready({"offer": {"kind": "plant", "name": "填设备参数", "order_id": None, "title": ""}})  # noqa: SLF001
    card = _offer_cards(page)[0]
    assert card._question.text() == "启用填设备参数？"                                     # noqa: SLF001
    card.findChild(QPushButton, "assistantOfferYes").click()
    assert page._mode == "plant" and card._said.text() == "已启用填设备参数。"               # noqa: SLF001
    page.deleteLater()


def test_declining_hides_the_card_and_no_card_for_the_mode_already_on(monkeypatch):
    page = _page()
    page._on_file_ready({"offer": {"kind": "plant", "name": "填设备参数", "order_id": None, "title": ""}})  # noqa: SLF001
    card = _offer_cards(page)[0]
    card.findChild(QPushButton, "assistantOfferNo").click()
    assert card.isHidden()
    page._mode = "plant"                                                                    # noqa: SLF001
    page._on_file_ready({"offer": {"kind": "plant", "name": "填设备参数", "order_id": None, "title": ""}})  # noqa: SLF001
    assert len(_offer_cards(page)) == 1, "眼前已经是它还摆了一张"
    page.deleteLater()


def test_the_card_text_is_plain():
    from ui.widgets.assistant_offer import ACCEPT, DECLINE, question

    assert (ACCEPT, DECLINE) == ("启用", "不用")
    assert question({"name": "订单助手", "title": "甲 · 乙 · 未提供"}) == "启用订单助手：甲 · 乙 · 未提供？"


# ---------------------------------------------------------------- ③ 「模式切换」里的「订单助手…」

def _menu_texts(page) -> list:
    from PySide6.QtCore import QTimer

    shown: list = []

    def grab() -> None:
        popup = QApplication.activePopupWidget()
        shown.append(None if popup is None else [a.text() for a in popup.actions() if not a.isSeparator()])
        if popup is not None:
            popup.close()

    QTimer.singleShot(0, grab)
    page.show_mode_menu()
    _app.processEvents()
    assert shown and shown[0] is not None, "「模式切换」没弹出菜单"
    return shown[0]


def test_the_mode_menu_offers_the_order_assistant_only_to_those_who_can_use_it(monkeypatch):
    page = _page()
    monkeypatch.setattr(work_modes, "order_flow_allowed", lambda: True)
    assert "订单助手…" in _menu_texts(page)
    monkeypatch.setattr(work_modes, "order_flow_allowed", lambda: False)
    assert "订单助手…" not in _menu_texts(page)
    page.deleteLater()


def test_picking_an_order_opens_its_assistant(monkeypatch):
    from activity import upload_tasks
    from bll.store import order_ops

    monkeypatch.setattr(upload_tasks, "SYNC", True)
    monkeypatch.setattr(order_ops, "orders_for_selector", lambda conn, keep: [{"id": 8, "order_no": "JX1"}])
    page = _page()
    asked: list = []
    monkeypatch.setattr(page, "_ask_order", lambda orders, **kw: asked.append(orders) or 8)
    opened: list = []
    monkeypatch.setattr(page, "open_order_assist", lambda oid, title="": opened.append(oid) or "")
    page.pick_order_for_assist()
    assert asked == [[{"id": 8, "order_no": "JX1"}]] and opened == [8]
    page.deleteLater()
