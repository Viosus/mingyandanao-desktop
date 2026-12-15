# -*- coding: utf-8 -*-
"""助手自己跑（2026-12-15）：壳层那一半（`activity/agent_autorun.py` + 对话页）。

用户 2026-12-15 要能自己建贴合工作流的助手，「建好的助手怎么开始干活」选了「还要能自己跑」。

钉住的口径：
- `AUTO` 关着（测试、自检）定时器不起；
- 看一眼起一条线程（以窗口为父，关窗时等它停），上一条没完不起第二条；`stop()` 之后不再起；
- 跑完一次：记一条手写待办（停在卡上的、没跑成的带提醒时间，跑完了的不带）、底栏一句、对话页列表最上面添一行
  （**不重开眼前的对话**）；之后按 `sweep` 回的秒数对准下一次；
- 正在自己跑的那个对话，对话页不往里发话（字留在框里）；
- 打开一个停在卡上的对话：照原样摆出那张卡，点确认从挂起处接着跑。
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

from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

_app = QApplication.instance() or QApplication([])

import bll.ai.chat_service as cs  # noqa: E402
from activity import agent_autorun  # noqa: E402
from bll.agent import autorun  # noqa: E402
from bll.ai import work_modes  # noqa: E402
from bll.ai.llm_client import ChatResult, ToolCall  # noqa: E402
from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from tests.test_chat_service import _with_customer, scripted_chat  # noqa: E402


@pytest.fixture
def me(monkeypatch):
    ident = Identity("zhy", "basic", "cloud", "jxqc")
    monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
    monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: "zhy")
    return ident


@pytest.fixture
def chat(tmp_path, me):
    from activity.chat_activity import ChatActivity
    from bll.store import db

    path = str(tmp_path / "autorun_ui.db")
    db.connect(path).close()
    p = ChatActivity()
    p._exec_dialogs = False                                       # noqa: SLF001
    p._service = cs.ChatService(db_path=path, cfg={"mock": True})   # noqa: SLF001
    p._reload_sessions()                                          # noqa: SLF001
    p.db_path = path
    yield p
    p.close()
    p.deleteLater()


# ---------------------------------------------------------------- 调度

class _Feed:
    def __init__(self):
        self.added: list = []

    def add_manual(self, title, remind_at=""):
        self.added.append((title, remind_at))


class _Footer:
    def __init__(self):
        self.said: list = []

    def notice(self, text, ms=0):
        self.said.append(text)


class _Chat:
    def __init__(self):
        self.rows: list = []

    def add_autorun_session(self, sid, title, mode):
        self.rows.append((sid, title, mode))


@pytest.fixture
def window():
    w = QWidget()
    w._todo_feed, w._footer, w._chat = _Feed(), _Footer(), _Chat()  # noqa: SLF001
    yield w
    from activity.main_window import stop_child_threads

    stop_child_threads(w)
    w.deleteLater()


def _wait(sched) -> None:
    worker = sched._worker                                        # noqa: SLF001
    assert worker is not None, "没起线程"
    worker.wait(10_000)
    for _ in range(5):
        _app.processEvents()


def test_nothing_starts_while_auto_is_off(window) -> None:
    assert agent_autorun.AUTO is False
    sched = agent_autorun.AutorunScheduler(window)
    sched.start()
    assert not sched._timer.isActive()                            # noqa: SLF001
    assert sched.tick() is False


def test_a_run_is_noted_as_a_todo_a_footer_line_and_a_new_row(window, monkeypatch, no_slot_errors) -> None:
    monkeypatch.setattr(agent_autorun, "AUTO", True)
    monkeypatch.setattr(autorun, "allowed", lambda: True)
    done = autorun.RunResult(session_id=7, name="对账助手", title="12月15日 08:00 自动", mode_key="custom:3", files_out=1)
    parked = autorun.RunResult(session_id=8, name="对账助手", title="12月15日 09:00 自动", mode_key="custom:3", waiting=2)

    def fake_sweep(make_service, *, should_stop=None, on_result=None, now=None):
        assert make_service() is not None
        for r in (done, parked):
            on_result(r)
        return [done, parked], 42.0

    monkeypatch.setattr(autorun, "sweep", fake_sweep)
    sched = agent_autorun.AutorunScheduler(window)
    assert sched.tick() is True
    assert sched.tick() is False, "上一条没完又起了一条"
    worker = sched._worker                                        # noqa: SLF001
    assert worker.parent() is window, "线程不以窗口为父，关窗时等不到它"
    _wait(sched)
    feed = window._todo_feed.added                                # noqa: SLF001
    assert feed[0] == ("对账助手（12月15日 08:00 自动）跑完了：出了 1 份文件。", "")
    assert feed[1][0] == "对账助手（12月15日 09:00 自动）停在 2 项改动上，等你确认。" and feed[1][1], "等确认的没带提醒"
    assert window._footer.said == [f[0] for f in feed]            # noqa: SLF001
    assert window._chat.rows == [(7, "12月15日 08:00 自动", "custom:3"), (8, "12月15日 09:00 自动", "custom:3")]   # noqa: SLF001
    assert sched._worker is None                                  # noqa: SLF001
    assert sched._timer.isActive() and 41_000 <= sched._timer.remainingTime() <= 42_000   # noqa: SLF001
    assert not no_slot_errors


def test_after_stop_nothing_more_starts(window, monkeypatch) -> None:
    monkeypatch.setattr(agent_autorun, "AUTO", True)
    monkeypatch.setattr(autorun, "allowed", lambda: True)
    sched = agent_autorun.AutorunScheduler(window)
    sched.start()
    assert sched._timer.isActive()                                # noqa: SLF001
    sched.stop()
    assert not sched._timer.isActive() and sched.tick() is False  # noqa: SLF001


def test_not_allowed_only_waits(window, monkeypatch) -> None:
    monkeypatch.setattr(agent_autorun, "AUTO", True)
    monkeypatch.setattr(autorun, "allowed", lambda: False)
    sched = agent_autorun.AutorunScheduler(window)
    assert sched.tick() is False and sched._worker is None        # noqa: SLF001
    assert sched._timer.isActive()                                # noqa: SLF001


# ---------------------------------------------------------------- 对话页

def test_a_new_row_goes_on_top_without_reopening_the_conversation(chat) -> None:
    current = chat._session_id                                    # noqa: SLF001
    chat.add_autorun_session(991, "12月15日 08:00 自动", "custom:3")
    chat.add_autorun_session(991, "12月15日 08:00 自动", "custom:3")
    lst = chat._session_list                                      # noqa: SLF001
    ids = [lst.item(i).data(0x0100) for i in range(lst.count())]
    assert ids[0] == 991 and ids.count(991) == 1
    assert chat._session_id == current                            # noqa: SLF001


def test_no_sending_into_a_conversation_that_is_running_on_its_own(chat, monkeypatch) -> None:
    sent: list = []
    chat._dispatch = lambda text: sent.append(text)               # noqa: SLF001
    monkeypatch.setattr(autorun, "_RUNNING", {int(chat._session_id)})   # noqa: SLF001
    chat._input.setPlainText("这个对话我也来说一句")              # noqa: SLF001
    chat._send()                                                  # noqa: SLF001
    assert sent == [] and chat._hint.text() == "这个对话助手还在自己跑。"   # noqa: SLF001
    assert chat._input.toPlainText() == "这个对话我也来说一句"    # noqa: SLF001


def test_opening_a_parked_conversation_shows_the_card_and_confirm_resumes(chat, monkeypatch) -> None:
    from bll.store import db

    path = chat.db_path
    _with_customer(path)
    conn = db.connect(path)
    try:
        ok, said, mode = work_modes.save(conn, name="对账助手", instructions="核对账单", groups=("orders",))
        assert ok, said
        ok, said, trig = autorun.set_trigger(conn, mode_key=mode.key, name=mode.name, kind="daily", at="08:00")
        assert ok, said
    finally:
        conn.close()
    args = json.dumps({"customer": "冠鲁玻璃", "fields": {"phone": "0533-2"}}, ensure_ascii=False)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "update_customer_info", args)]),
        ChatResult(content="改好了"),
    ]))
    res = autorun.run_once(cs.ChatService(db_path=path), trig, slot="2026-12-15 08:00")
    assert res.waiting == 1
    resumed: list = []
    chat._enqueue_resume = lambda state, approved, result, skip: resumed.append((state, approved))   # noqa: SLF001
    chat._reload_sessions(select_id=res.session_id)               # noqa: SLF001
    card = chat._last_confirm_card                                # noqa: SLF001
    assert card is not None and chat._suspended is not None       # noqa: SLF001
    from PySide6.QtWidgets import QLabel

    shown = " ".join(w.text() for w in card.findChildren(QLabel))
    assert "冠鲁玻璃" in shown and "0533-2" in shown, shown
    card.decided.emit(True)
    assert len(resumed) == 1 and resumed[0][1] is True
    assert resumed[0][0].parked_raw and resumed[0][0].session_id == res.session_id
