"""AI 操作界面之后，对话必须接着往下走（用户反馈第 17 条的回归测试）。

**这一份测试刻意不打桩 `_resume_with`。** 2026-08-29 复盘：老的
`test_navigation_offscreen` 把 `_resume_with` 换成了 `said.append`，
而 bug 恰恰就在那个方法里——桩正好盖住了唯一坏掉的那段代码，于是 611 项测试
全绿，用户一用就发现「页面跳过去了，AI 再也不说话」。

所以这里走**真 QThread + 脚本化的假模型**，把整条链路跑完：
    用户发问 → 模型请求 open_page → 主线程跳页 → 中文结果回灌 → 模型说完第二句
断言的是**用户看得见的东西**：页面跳了、助手气泡里有第二句、库里留了 assistant 轮。

覆盖的四个时序坑（都是实际踩过的）：
1. `ui_action` 比 QThread 的 `finished` 先到 → 回灌拿不到 TurnState（主 bug）；
2. 一轮正常结束后挂起上下文不清 → 第二次跳转拿上一轮的旧 state；
3. 回灌时当场换 worker → 旧 worker 的 finished 把新 worker 清掉；
4. 确认卡片是同一条链路上的第二个受害者（用户手快点确认时踩到）。
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.ai.llm_client import ChatResult, ToolCall  # noqa: E402
from bll.store import db  # noqa: E402

_app = QApplication.instance() or QApplication([])

#: 一轮对话跑完的等待上限。假模型不打网，正常几十毫秒就结束。
_TIMEOUT_S = 15.0


def _pump(predicate, timeout: float = _TIMEOUT_S) -> bool:
    """转事件循环直到条件成立。返回是否等到（超时返回 False，由调用方断言）。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            # 再转一圈，让同批排队的信号（done/finished）都投递完
            _app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
            if predicate():
                return True
        _app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
    return False


def _settled(chat) -> bool:
    """这一轮彻底走完：没有在跑的 worker，也没有排队等起的回灌。"""
    return chat._worker is None and chat._resume_request is None  # noqa: SLF001


class _ScriptedModel:
    """按剧本逐轮返回的假模型。替换 `bll.ai.chat_service.chat`。

    每次被调用弹出一条剧本；剧本用完了就报错——**不静默复读**，
    否则工具循环会在 `_MAX_TOOL_ROUNDS` 上兜圈，测试失败原因看不出来。
    """

    def __init__(self, script: list[ChatResult]) -> None:
        self.script = list(script)
        self.calls: list[list[dict]] = []

    def __call__(self, messages, **kwargs):
        self.calls.append(list(messages))
        if not self.script:
            raise AssertionError(f"假模型的剧本用完了，第 {len(self.calls)} 次调用没有台词")
        result = self.script.pop(0)
        cb = kwargs.get("stream_cb")
        if cb is not None and result.content:
            cb(result.content)
        return result


def _tool_round(name: str, arguments: str) -> ChatResult:
    return ChatResult(tool_calls=[ToolCall(call_id=f"call_{name}", name=name,
                                           arguments=arguments)],
                      finish_reason="tool_calls")


@pytest.fixture
def chat_window(tmp_path, monkeypatch):
    """建一个接了临时库的完整窗口（壳层在，跳页才是真的跳）。"""
    from activity.main_window import MainWindow
    from bll.ai import chat_service as cs
    from bll.ai.chat_service import ChatService

    db_path = str(tmp_path / "erpf.db")
    db.connect(db_path).close()          # 建表

    win = MainWindow()
    chat = win._chat                     # noqa: SLF001
    chat._service = ChatService(db_path=db_path, cfg={"mock": False})  # noqa: SLF001
    chat._session_id = chat._service.create_session("时序回归")        # noqa: SLF001
    chat._session_titled = True                                        # noqa: SLF001
    return win, chat, cs, db_path


def _assistant_turns(db_path: str) -> list[str]:
    conn = db.connect(db_path)
    try:
        return [r["content"] for r in conn.execute(
            "SELECT content FROM chat_turns WHERE role = 'assistant' ORDER BY id")]
    finally:
        conn.close()


def _bubble_texts(chat) -> list[str]:
    from ui.widgets.chat_bubbles import MessageBlock

    layout = chat._messages                       # noqa: SLF001
    out = []
    for i in range(layout.count()):
        w = layout.itemAt(i).widget()
        if isinstance(w, MessageBlock):
            out.append(w.text())
    return out


# ---------------------------------------------------------------- 主 bug

def test_ui_action_then_model_keeps_talking(chat_window, monkeypatch) -> None:
    """第 17 条的验收单：跳完页，模型的第二句必须真的到界面上、也真的入库。"""
    win, chat, cs, db_path = chat_window
    model = _ScriptedModel([
        _tool_round("open_page", '{"page": "check"}'),
        ChatResult(content="已经把你带到核对页了，接下来可以看问题列表。"),
    ])
    monkeypatch.setattr(cs, "chat", model)

    chat._input.setPlainText("带我去核对页")      # noqa: SLF001
    chat._send()                                  # noqa: SLF001

    assert _pump(lambda: _settled(chat)), "一轮没跑完（很可能又卡在回灌那一步）"

    # 1) 页面真的跳了
    assert win._stack.currentWidget() is win._pages["check"]     # noqa: SLF001
    # 2) 模型真的被回灌并说了第二句（这一条正是老 bug 挂掉的地方）
    assert len(model.calls) == 2, f"模型只被调了 {len(model.calls)} 次，回灌没发生"
    fed = [m for m in model.calls[1] if m.get("role") == "tool"]
    assert fed and "核对" in str(fed[-1]["content"]), "回灌给模型的不是那句中文结果"
    # 3) 界面上看得见
    assert any("核对页" in t for t in _bubble_texts(chat)), "助手气泡里没有第二句"
    # 4) 库里留了 assistant 轮
    saved = _assistant_turns(db_path)
    assert saved and "核对页" in saved[-1]
    # 5) 收尾干净
    assert chat._suspended is None                # noqa: SLF001
    assert chat._resume_request is None           # noqa: SLF001


def test_two_jumps_in_a_row_each_use_their_own_state(chat_window, monkeypatch) -> None:
    """连跳两次：第二次必须用**自己这一轮**的上下文，不能拿上一轮的旧 state。"""
    win, chat, cs, db_path = chat_window
    model = _ScriptedModel([
        _tool_round("open_page", '{"page": "check"}'),
        ChatResult(content="第一次：已到核对页。"),
        _tool_round("open_page", '{"page": "pricing"}'),
        ChatResult(content="第二次：已到报价页。"),
    ])
    monkeypatch.setattr(cs, "chat", model)

    chat._input.setPlainText("去核对页")           # noqa: SLF001
    chat._send()                                   # noqa: SLF001
    assert _pump(lambda: _settled(chat)), "第一轮没跑完"
    assert win._stack.currentWidget() is win._pages["check"]     # noqa: SLF001

    chat._input.setPlainText("再去报价页")         # noqa: SLF001
    chat._send()                                   # noqa: SLF001
    assert _pump(lambda: _settled(chat)), "第二轮没跑完"

    assert win._stack.currentWidget() is win._pages["pricing"]   # noqa: SLF001
    assert len(model.calls) == 4, f"两轮共该调 4 次模型，实际 {len(model.calls)}"
    saved = _assistant_turns(db_path)
    assert len(saved) == 2 and "报价页" in saved[-1]
    texts = _bubble_texts(chat)
    assert any("第一次" in t for t in texts) and any("第二次" in t for t in texts)


def test_unknown_page_is_reported_and_turn_still_completes(chat_window,
                                                           monkeypatch) -> None:
    """动作干不了时也要把话说完——如实回灌，不是静默卡死（铁律 3）。"""
    win, chat, cs, db_path = chat_window
    before = win._stack.currentWidget()            # noqa: SLF001
    model = _ScriptedModel([
        _tool_round("open_page", '{"page": "生产排程"}'),
        ChatResult(content="没有这个页面，我换个说法：你要看的是核对页吗？"),
    ])
    monkeypatch.setattr(cs, "chat", model)

    chat._input.setPlainText("打开生产排程")       # noqa: SLF001
    chat._send()                                   # noqa: SLF001
    assert _pump(lambda: _settled(chat)), "一轮没跑完"

    assert win._stack.currentWidget() is before    # noqa: SLF001 - 一动没动
    fed = [m for m in model.calls[1] if m.get("role") == "tool"]
    assert fed and "没有叫" in str(fed[-1]["content"])
    assert _assistant_turns(db_path)


# ---------------------------------------------------------------- 确认卡片

def test_confirm_card_clicked_while_worker_still_running(chat_window,
                                                         monkeypatch) -> None:
    """同一条链路的第二个受害者：用户在 worker 收尾前就点了确认。

    确认卡是在 worker **还在跑**的时候加进消息流的，手快的用户能在
    `finished` 到达之前点下去——老代码这时 `_pending_state` 还是空的，
    点了等于没点。
    """
    win, chat, cs, db_path = chat_window
    _with_customer(db_path)
    # 2026-11-05 起提议知识页（只新增）直接做、不弹卡，这里换成改一家已有客户的电话（照旧要确认）
    model = _ScriptedModel([
        _tool_round("update_customer_info", '{"customer": "冠鲁玻璃", "fields": {"phone": "0533-2"}}'),
        ChatResult(content="已经把冠鲁的电话改好了。"),
    ])
    monkeypatch.setattr(cs, "chat", model)

    chat._input.setPlainText("把冠鲁的电话改成 0533-2")   # noqa: SLF001
    chat._send()                                   # noqa: SLF001

    # 等确认卡出现——**此刻 worker 多半还在跑**，立刻点确认
    assert _pump(lambda: chat._last_confirm_card is not None), "确认卡没出现"  # noqa: SLF001
    chat._last_confirm_card.decided.emit(True)     # noqa: SLF001

    assert _pump(lambda: _settled(chat)), "点了确认之后这一轮没跑完"
    assert len(model.calls) == 2, "确认之后模型没有被回灌"
    saved = _assistant_turns(db_path)
    assert saved and "电话" in saved[-1]
    assert _phone_of(db_path) == "0533-2"
    assert chat._suspended is None                 # noqa: SLF001


def test_confirm_cancelled_still_lets_model_finish(chat_window, monkeypatch) -> None:
    """点「取消」也要把话说完，并且**确实没执行**。"""
    win, chat, cs, db_path = chat_window
    _with_customer(db_path)
    model = _ScriptedModel([
        _tool_round("update_customer_info", '{"customer": "冠鲁玻璃", "fields": {"phone": "0533-9"}}'),
        ChatResult(content="好的，没有改。"),
    ])
    monkeypatch.setattr(cs, "chat", model)

    chat._input.setPlainText("改一下冠鲁的电话")         # noqa: SLF001
    chat._send()                                   # noqa: SLF001
    assert _pump(lambda: chat._last_confirm_card is not None)   # noqa: SLF001
    chat._last_confirm_card.decided.emit(False)                 # noqa: SLF001
    assert _pump(lambda: _settled(chat)), "取消之后这一轮没跑完"

    fed = [m for m in model.calls[1] if m.get("role") == "tool"]
    assert fed and "取消" in str(fed[-1]["content"])
    assert _phone_of(db_path) == "0533-1", "点了取消却还是写进库了"


def _with_customer(db_path, name="冠鲁玻璃"):
    from bll.store.customers import create_customer

    conn = db.connect(db_path)
    try:
        create_customer(conn, name, {"phone": "0533-1"})
    finally:
        conn.close()


def _phone_of(db_path, name="冠鲁玻璃"):
    conn = db.connect(db_path)
    try:
        return conn.execute("SELECT phone FROM customers WHERE name = ?", (name,)).fetchone()["phone"]
    finally:
        conn.close()


# ---------------------------------------------------------------- 静态护栏

def test_pending_state_field_is_gone() -> None:
    """老的 `_pending_state` 必须彻底消失——它只有一个赋值点，就是 bug 本身。

    留着它等于给下一个人一个「看起来能用」的陷阱。
    """
    src = (ROOT / "activity" / "chat_activity.py").read_text(encoding="utf-8")
    assert "_pending_state" not in src


def test_show_check_errors_focus_matches_the_page() -> None:
    """`show_check_errors` 产出的 focus 必须是核对页认得的那个词。"""
    from activity.ui_actions import resolve

    page, params, problem = resolve("show_check_errors", {})
    assert not problem and page == "check"
    assert params["focus"] == "errors"
