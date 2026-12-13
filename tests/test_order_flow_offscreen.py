# -*- coding: utf-8 -*-
"""订单助手的「一次问一题」接线（离屏，2026-12-12 用户第 2、3 条）：真资源页 + 真明言AI 页 + 一个假壳层，**真鼠标点**。

- 进有事要办的文件夹：AI 栏自动打开，对话换到这一单的「订单助手」对话（眼前那个空对话直接改成它），卡上摆眼前这一题；
- 有冲突的那一题：几份资料各写的每一种说法一颗键（带出处），点了写进审单详情（同那一格的下拉）、对话里多一行
  「订单助手：磨边：精磨四边」（不问模型）；
- 「其他」自己写：写了字「确定」才亮，写进去；「跳过」/「跳过的 N 题」拿回来；
- 换到别的对话：卡上只摆一颗「订单助手」，点了回到这一单的那个对话；
- 正在回答时点：这一题不记、底下那一行说为什么；
- 文件夹开着、今天开过了，又冒出一个新冲突：AI 栏照样自动再开一次，那一题排到最前面。
库是临时 SQLite；收件箱调度当场跑完（conftest 的 `SYNC`）；零联网、零模型。"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton, QWidget  # noqa: E402

from activity import inbox_board  # noqa: E402
from bll.order_assist import flow, settings  # noqa: E402
from bll.order_assist import text as TX  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_material, add_order  # noqa: E402

_app = QApplication.instance() or QApplication([])

pytestmark = pytest.mark.usefixtures("no_slot_errors")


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


def _make_rig(monkeypatch, tmp_path, *, conflict: bool = True):
    from bll.ai.chat_service import ChatService
    from bll.store import db as db_mod

    db_path = str(tmp_path / "order_flow.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(p or db_path))
    conn = real(db_path)
    oid = add_order(conn, order_no="JX260101001", project="歇甲庄")
    cf = add_file(conn, oid, "A合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, requirements="1、粗磨四边\n2、钢化打3C标+代码\n3、铁架裸片，自提")
    if conflict:
        mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
        add_material(conn, oid, mf, [("6钢+12A+6钢", 1200, 2400)], notes=["精磨四边"])
    conn.close()
    monkeypatch.setattr(inbox_board, "AUTO", True)
    monkeypatch.setattr(settings, "AUTO", True)
    monkeypatch.setattr(settings, "_seen_path", lambda: tmp_path / "seen.json")
    from activity.chat_activity import ChatActivity
    from activity.order_assist_controller import OrderAssistController
    from activity.orders_activity import OrdersActivity

    orders = OrdersActivity()
    orders._exec_dialogs = False          # noqa: SLF001 - 离屏不 exec
    orders._confirm_dialogs = False       # noqa: SLF001
    chat = ChatActivity()
    chat._exec_dialogs = False            # noqa: SLF001
    svc = ChatService(db_path=db_path, cfg={"mock": True})
    chat._service = svc                   # noqa: SLF001 - 离屏注入临时库服务
    chat._session_id = svc.create_session()      # noqa: SLF001
    chat._session_titled = True           # noqa: SLF001
    shell = _Shell(orders, chat)
    ctl = OrderAssistController(shell)
    monkeypatch.setattr(ctl, "_window_in_front", lambda: True)
    chat.resize(520, 900)
    chat.show()
    QTest.qWaitForWindowExposed(chat)
    return SimpleNamespace(orders=orders, chat=chat, shell=shell, ctl=ctl, oid=oid, db_path=db_path, svc=svc)


@pytest.fixture
def rig(monkeypatch, tmp_path):
    r = _make_rig(monkeypatch, tmp_path)
    yield r
    _teardown(r)


def _teardown(r) -> None:
    r.ctl._stop_worker()                  # noqa: SLF001
    r.orders.inbox_board.shutdown()
    r.chat.hide()
    for w in (r.orders, r.chat, r.shell):
        w.deleteLater()
    QApplication.processEvents()


def _wait_worker(ctl) -> None:
    w = ctl._worker                       # noqa: SLF001
    if w is not None:
        w.wait(10000)
    QApplication.processEvents()
    QApplication.processEvents()


def _open(r) -> None:
    r.orders.refresh()
    r.orders.enter_folder(r.oid)
    _wait_worker(r.ctl)


def _qcard(r):
    qc = r.chat.order_card.question_card()
    assert qc is not None, "卡上该摆着眼前这一题"
    return qc


def _click(btn) -> None:
    """真鼠标点：先像人一样把卡里那一块滚到它露出来（卡里面会滚），再点它的正中间。"""
    from PySide6.QtWidgets import QScrollArea

    QApplication.processEvents()            # 刚重摆的键要等这一轮事件才露出来（Qt 排队的 show）
    assert btn.isVisible() and btn.isEnabled()
    p = btn.parentWidget()
    while p is not None and not isinstance(p, QScrollArea):
        p = p.parentWidget()
    if p is not None:
        p.ensureWidgetVisible(btn)
        QApplication.processEvents()
    QTest.mouseClick(btn, Qt.MouseButton.LeftButton)
    QApplication.processEvents()


def _shown(parent, name: str):
    """`parent` 里眼下摆着的那颗叫 `name` 的键（重摆时旧的那几颗已经藏起来、排着队等删，`findChild` 会先找到它们）。"""
    return next((b for b in parent.findChildren(QPushButton, name) if b.isVisible()), None)


def _option_button(qc, text: str) -> QPushButton:
    return next(b for b in qc.findChildren(QPushButton, "assistChoice") if b.text().replace("\n", "").startswith(text))


def _skip_to(r, item_key: str) -> None:
    """真点「跳过」，直到眼前这一题问的是 `item_key`。"""
    for _i in range(40):
        q = _qcard(r).question()
        if q.item_key == item_key:
            return
        _click(_qcard(r).findChild(QPushButton, "questionSkip"))
    raise AssertionError(f"一直跳不到「{item_key}」那一题")


def _history(r) -> list:
    return r.svc.load_history(r.chat._session_id)           # noqa: SLF001


def _answer(r, key):
    from bll.inbox import answers
    from bll.store import db

    conn = db.connect()
    try:
        return answers.load(conn, r.oid).get(key) or {}
    finally:
        conn.close()


# ======================================================================= 进文件夹就进订单助手

def test_opening_the_folder_enters_the_order_flow_and_asks_one_question(rig):
    sid_before = rig.chat._session_id      # noqa: SLF001
    _open(rig)
    assert rig.shell.opened == 1
    assert rig.chat.flow_order() == rig.oid and rig.chat._mode == "order_flow"     # noqa: SLF001
    assert rig.chat._session_id == sid_before, "眼前那个空对话直接改成这一单的订单助手对话，不多留一个空对话"   # noqa: SLF001
    qc = _qcard(rig)
    q = qc.question()
    v = rig.chat.order_card.view()
    assert v.in_flow and v.question is q and v.left >= 1
    assert _shown(rig.chat.order_card, "assistEnter") is None
    env = rig.ctl.env()
    assert env["flow"]["title"] == q.title
    # 程序定的先后：第一题在最前面那一步
    steps = [s for s, _n in flow.STEPS]
    assert all(steps.index(q.step) <= steps.index(x.step) for x in rig.ctl._questions)     # noqa: SLF001


def test_clicking_a_conflict_statement_writes_it_and_records_the_line(rig):
    _open(rig)
    _skip_to(rig, "edge")
    qc = _qcard(rig)
    q = qc.question()
    assert q.title == TX.Q_CONFLICT.format(label=q.item_label)
    fine = next(o for o in q.options if o.value == "精磨四边")
    rough = next(o for o in q.options if o.value == "粗磨四边")
    assert fine.note and rough.note and fine.note != rough.note, "每一种说法都带出处"
    assert q.other
    _click(_option_button(qc, "精磨四边"))
    cell = _answer(rig, "edge")
    assert cell.get("value") == "精磨四边" and cell.get("seen"), "照审单详情那一格的下拉写（记着看过哪几种说法）"
    res = rig.orders.inbox_board.result(rig.oid)
    assert next(r for r in res.items if r.spec.key == "edge").status == "manual"
    last = _history(rig)[-1]
    assert last["role"] == "user" and flow.split_lines(last["content"])[-1] == f"{flow.LINE_HEAD}磨边：精磨四边"
    from ui.widgets.question_card import FlowAnswerLine

    lines = rig.chat.findChildren(FlowAnswerLine, "flowAnswer")
    assert any(w.text() == f"{flow.LINE_HEAD}磨边：精磨四边" for w in lines)
    assert all(x.item_key != "edge" for x in rig.ctl._questions), "答过的那一题不再问"     # noqa: SLF001
    # 跳过的那几题拿回来
    back = _shown(rig.chat.order_card, "assistSkipped")
    assert back is not None and back.text() == TX.SKIPPED.format(n=rig.chat.order_card.view().skipped)
    _click(back)
    assert rig.chat.order_card.view().skipped == 0
    assert rig.chat.flow_state().get("skipped") == {}
    # 重开这个对话：那一行摆成「订单助手：…」一行，不是气泡
    rig.chat._open_session(rig.chat._session_id)            # noqa: SLF001
    assert any(w.text() == f"{flow.LINE_HEAD}磨边：精磨四边" for w in rig.chat.findChildren(FlowAnswerLine, "flowAnswer"))


def test_other_needs_text_and_writes_it(rig):
    _open(rig)
    q = next(x for x in rig.ctl._questions if x.item_kind == "text" and x.other)      # noqa: SLF001
    _skip_to(rig, q.item_key)
    qc = _qcard(rig)
    _click(qc.findChild(QPushButton, "questionOther"))
    assert not qc._other_box.isHidden()          # noqa: SLF001
    ok = qc.findChild(QPushButton, "questionOtherOk")
    assert not ok.isEnabled()
    from PySide6.QtWidgets import QPlainTextEdit

    edit = qc.findChild(QPlainTextEdit, "questionOtherEdit")
    edit.setFocus()
    QTest.keyClicks(edit, "ABC-123")
    assert ok.isEnabled()
    _click(ok)
    assert _answer(rig, q.item_key).get("value") == "ABC-123"
    assert flow.split_lines(_history(rig)[-1]["content"])[-1] == f"{flow.LINE_HEAD}{q.item_label}：ABC-123"


def test_another_conversation_shows_the_way_back(rig):
    _open(rig)
    flow_sid = rig.chat._session_id        # noqa: SLF001
    rig.chat._new_session()                # noqa: SLF001 - 人点了「新建对话」
    QApplication.processEvents()           # 新加进布局的键要等下一轮事件才露出来（Qt 排队的 show）
    assert rig.chat._session_id != flow_sid and rig.chat.flow_order() is None     # noqa: SLF001
    assert rig.chat.order_card.question_card() is None
    enter = _shown(rig.chat.order_card, "assistEnter")
    assert enter is not None and enter.text() == TX.ENTER
    _click(enter)
    assert rig.chat._session_id == flow_sid and rig.chat.flow_order() == rig.oid     # noqa: SLF001
    assert rig.chat.order_card.question_card() is not None


def test_a_click_while_replying_is_not_recorded(rig):
    _open(rig)
    _skip_to(rig, "edge")
    qc = _qcard(rig)
    rig.chat._worker = object()            # noqa: SLF001 - 假装正在回答
    try:
        _click(_option_button(qc, "精磨四边"))
    finally:
        rig.chat._worker = None            # noqa: SLF001
    assert not _answer(rig, "edge")
    assert "这一题没记下" in rig.chat._hint.text()          # noqa: SLF001


def test_a_busy_chat_is_not_switched(rig):
    rig.chat._input.setPlainText("我还没写完")       # noqa: SLF001
    _open(rig)
    QApplication.processEvents()
    assert rig.chat._mode == "normal" and rig.chat.flow_order() is None    # noqa: SLF001
    assert _shown(rig.chat.order_card, "assistEnter") is not None


def test_a_new_conflict_pops_the_assistant_up_again_and_goes_first(monkeypatch, tmp_path):
    r = _make_rig(monkeypatch, tmp_path, conflict=False)
    try:
        _open(r)
        assert r.shell.opened == 1 and settings.seen_today(r.oid)
        assert all(q.item_key != "edge" or q.step != flow.STEP_DECIDE for q in r.ctl._questions)   # noqa: SLF001
        r.shell.mode = "closed"            # 人把 AI 栏收了
        r.ctl.on_chat_visibility()
        from bll.store import db

        conn = db.connect()
        try:
            mf = add_file(conn, r.oid, "料单.xls", doc_kind="material_list")
            add_material(conn, r.oid, mf, [("6钢+12A+6钢", 1200, 2400)], project="歇甲庄", notes=["精磨四边"])
        finally:
            conn.close()
        r.orders.on_order_changed_outside()        # 打开着的那一单当场重算（新文件读进来了）
        _wait_worker(r.ctl)
        assert r.shell.opened == 2, "今天开过了，冒出一个新冲突照样自动再开一次"
        q = _qcard(r).question()
        assert q.item_key == "edge" and q.step == flow.STEP_DECIDE, "新冒出来的冲突排到最前面"
        assert {o.value for o in q.options} >= {"精磨四边", "粗磨四边"}
        r.shell.mode = "closed"
        r.orders.on_order_changed_outside()
        _wait_worker(r.ctl)
        assert r.shell.opened == 2, "同一个冲突不再弹第二次"
    finally:
        _teardown(r)


def test_the_customer_question_copies_the_followup_or_spreads_the_items(rig):
    _open(rig)
    q = _qcard(rig).question()
    assert [o.do for o in q.options] == [flow.DO_COPY, flow.DO_EACH], "第一题：要向客户要的那几项合成一题"
    _click(_option_button(_qcard(rig), TX.COPY_ASK))
    assert QApplication.clipboard().text(), "追问清单复制上了"
    assert q.qid in rig.chat.flow_state().get("done", {})
    assert all(x.qid != q.qid for x in rig.ctl._questions), "复制过就不再问这一题"        # noqa: SLF001
    line = flow.split_lines(_history(rig)[-1]["content"])[-1]
    assert line.startswith(f"{flow.LINE_HEAD}{TX.COPY_ASK}（")
    # 「一项一项填」：要向客户要的那几项各成一题（换一个对话从头来：把记下的状态清掉）
    rig.chat.save_flow_state({"done": {}, "skipped": {}, "each": False})
    rig.ctl.refresh()
    _click(_option_button(_qcard(rig), TX.EACH))
    assert rig.chat.flow_state().get("each") is True
    first = _qcard(rig).question()
    assert first.item_key and first.step == flow.STEP_GAPS
