"""对话页长会话的渲染开销与一轮一条连接（2026-10-04 卡顿排查 W14：F9-1 / F10-9 / F10-3 / F10-13 / F6-9 / F9-11）。

锁的是这几件：
- FlowLabel 记住上一次的高度，但给的数与 QLabel 自己算的一个像素不差（字号变了也一样）；
- 流式期间正文不给选中、收笔恢复可选中（复制回答照旧）；
- 分片刷新的间隔随回答长度从 50 毫秒放宽到 150 毫秒封顶；
- 一轮对话（不调工具、调工具）只连一次库；工具出错留下的半截不会被后面存回答那一下提交；
  连接断了（2006 / 2013）重连，连不上时那句中文原因照旧交给模型；
- 进对话页一条连接读完会话列表与最新会话的记录，记录读不出来单独说；删对话前只数条数；
- 跑完的 worker、右键菜单都会释放，服务上不再攥着最后一个 worker。
零联网：模型走 mock 或打桩。
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

_app = QApplication.instance() or QApplication([])

from bll.ai import chat_service as cs  # noqa: E402
from bll.ai.chat_service import ChatService  # noqa: E402
from bll.ai.llm_client import ChatResult, ToolCall  # noqa: E402
from bll.ai.tools import TOOLS, ToolSpec  # noqa: E402
from bll.store import db as db_mod  # noqa: E402
from bll.store.dbapi import DbUnavailable  # noqa: E402
from tests.every_row import every_row

_TEXT = ("料单BL-503与BL-504在「1-玻璃单」和「4-南立面玻璃」各一行，尺寸数量单价逐字相同，"
         "多出8片/85.94㎡/31798.41元。合同的370元/㎡那一档写的正是含重复的189.30㎡。")


def _flush_deletes() -> None:
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    _app.processEvents()


def _deleted(obj) -> bool:
    try:
        obj.objectName()
    except RuntimeError:
        return True
    return False


def _counting_connect(monkeypatch) -> list:
    """把 db.connect 换成数次数的；返回记账的列表（每连一次 append 一个）。"""
    real = db_mod.connect
    calls: list = []

    def counted(*a, **k):
        calls.append(1)
        return real(*a, **k)

    monkeypatch.setattr(db_mod, "connect", counted)
    return calls


def _service(tmp_path) -> ChatService:
    path = str(tmp_path / "t.db")
    db_mod.connect(path).close()
    return ChatService(db_path=path, cfg={"mock": True})


def _scripted(results):
    seq = list(results)
    return lambda messages, **kwargs: seq.pop(0) if seq else ChatResult(content="说完了")


# ---------------------------------------------------------------- FlowLabel 高度记一笔

def _twin(text: str):
    from ui.widgets.flow_label import FlowLabel

    flow = FlowLabel(text)
    plain = QLabel(text)
    plain.setWordWrap(True)
    plain.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
    plain.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return flow, plain


@every_row("selectable", [True, False])
def test_flow_label_heights_equal_qlabels_before_and_after_a_font_change(selectable) -> None:
    flow, plain = _twin(_TEXT * 4)
    if not selectable:
        flow.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        plain.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
    widths = (120, 333, 560, 760, 333, 333)
    for w in widths:
        assert flow.heightForWidth(w) == plain.heightForWidth(w)
        assert flow.heightForWidth(w) == plain.heightForWidth(w)     # 第二遍走记下来的那份
    font = QFont(flow.font())
    font.setPointSizeF(font.pointSizeF() * 1.6)                     # 字号缩放（设置页那一档）
    before = flow.heightForWidth(333)
    flow.setFont(font)
    plain.setFont(font)
    for w in widths:
        assert flow.heightForWidth(w) == plain.heightForWidth(w)
    assert flow.heightForWidth(333) > before, "字号变大了还给旧高度：记下来的那份没作废"


def test_flow_label_keeps_several_widths_and_each_is_pixel_exact() -> None:
    """一次布局里同一个标签会被问好几个不同的宽度（2026-10-04 D12 复核：只记上一次的话几乎每问都落空，
    长对话点一次「更早的对话」卡 1.3～3.5 秒）。按宽度记几份，每一份都得与 QLabel 自己算的一像素不差；
    记满了丢最早那份，文字一换整份重来。"""
    from ui.widgets import flow_label

    flow, plain = _twin(_TEXT * 3)
    widths = (640, 610, 642, 1151, 532, 610, 640, 1151)
    for w in widths:
        assert flow.heightForWidth(w) == plain.heightForWidth(w), w
    assert set(flow._hfw_memo) == set(widths)                                  # noqa: SLF001
    for w in widths:                                                             # 第二轮全走记下来的那几份
        assert flow.heightForWidth(w) == plain.heightForWidth(w), w
    many = list(range(200, 200 + 20 * (flow_label._HFW_KEEP + 3), 20))
    for w in many:
        assert flow.heightForWidth(w) == plain.heightForWidth(w), w
    assert len(flow._hfw_memo) == flow_label._HFW_KEEP                          # noqa: SLF001
    assert many[0] not in flow._hfw_memo and many[-1] in flow._hfw_memo        # noqa: SLF001
    flow.setText(_TEXT)
    plain.setText(_TEXT)
    assert flow.heightForWidth(640) == plain.heightForWidth(640)
    assert set(flow._hfw_memo) == {640}, "文字换了还留着旧文字的高度"            # noqa: SLF001


def test_flow_label_memo_follows_text_and_stylesheet_changes() -> None:
    flow, plain = _twin("短")
    assert flow.heightForWidth(300) == plain.heightForWidth(300)
    for text in (_TEXT, _TEXT * 3, "短"):
        flow.setText(text)
        plain.setText(text)
        assert flow.heightForWidth(300) == plain.heightForWidth(300)
    sheet = "QLabel { padding: 30px; }"
    flow.setStyleSheet(sheet)
    plain.setStyleSheet(sheet)
    flow.ensurePolished()
    plain.ensurePolished()
    assert flow.heightForWidth(300) == plain.heightForWidth(300)


# ---------------------------------------------------------------- 流式期间不给选中

def test_a_streaming_block_is_not_selectable_then_selectable_again() -> None:
    from ui.widgets.chat_bubbles import MessageBlock

    block = MessageBlock("assistant")
    body = block._body                                                    # noqa: SLF001
    assert body.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse
    block.set_streaming(True)
    assert body.textInteractionFlags() == Qt.TextInteractionFlag.NoTextInteraction
    block.append_text(_TEXT)
    block.set_streaming(False)
    assert body.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse
    assert block.text() == _TEXT
    block.set_streaming(False)                                            # 再收一次不该把它关回去
    assert body.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse


def test_stop_makes_the_half_answer_selectable() -> None:
    from activity.chat_activity import ChatActivity

    page = ChatActivity()

    class _W:
        def requestInterruption(self) -> None:
            pass

    page._worker = _W()                                                   # noqa: SLF001
    block = page._ensure_block()                                          # noqa: SLF001
    block.append_text("说到一半")
    page._stop()                                                          # noqa: SLF001
    assert block._body.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse  # noqa: SLF001
    page._worker = None                                                   # noqa: SLF001


def test_flush_interval_grows_with_the_answer_and_caps() -> None:
    from activity import chat_activity as ca

    page = ca.ChatActivity()
    assert page._flush_interval() == ca._FLUSH_MIN_MS                    # noqa: SLF001 - 还没有回答
    block = page._ensure_block()                                          # noqa: SLF001
    block.set_text("字" * 500)
    assert page._flush_interval() == ca._FLUSH_MIN_MS                    # noqa: SLF001
    block.set_text("字" * 3750)
    mid = page._flush_interval()                                          # noqa: SLF001
    assert ca._FLUSH_MIN_MS < mid < ca._FLUSH_MAX_MS
    block.set_text("字" * 6000)
    assert page._flush_interval() == ca._FLUSH_MAX_MS                    # noqa: SLF001
    block.set_text("字" * 60000)
    assert page._flush_interval() == ca._FLUSH_MAX_MS                    # noqa: SLF001 - 封顶
    page._chunk_buffer.append("一段")                                     # noqa: SLF001
    page._flush_chunks()                                                  # noqa: SLF001
    assert block.text().endswith("一段")


# ---------------------------------------------------------------- 一轮一条连接

def test_a_turn_without_tools_opens_one_connection(tmp_path, monkeypatch) -> None:
    svc = _service(tmp_path)
    sid = svc.create_session("测试")
    calls = _counting_connect(monkeypatch)
    events: list = []
    assert svc.run_turn(sid, "你好", lambda k, p: events.append((k, p))) is None
    assert [k for k, _ in events][-1] == "done"
    assert len(calls) == 1, f"一轮没调工具连了 {len(calls)} 次库"
    roles = [t["role"] for t in svc.load_history(sid)]
    assert roles == ["user", "assistant"]


def test_a_turn_with_tool_calls_still_opens_one_connection(tmp_path, monkeypatch) -> None:
    seen: list = []
    spec = ToolSpec("w14_read_probe", "读一下", {"type": "object", "properties": {}},
                    lambda conn, args: seen.append(conn) or "读到了", True)
    monkeypatch.setitem(TOOLS, "w14_read_probe", spec)
    monkeypatch.setattr(cs, "chat", _scripted([
        ChatResult(tool_calls=[ToolCall("c1", "w14_read_probe", "{}"),
                               ToolCall("c2", "w14_read_probe", "{}")]),
        ChatResult(tool_calls=[ToolCall("c3", "w14_read_probe", "{}")]),
        ChatResult(content="说完了"),
    ]))
    svc = _service(tmp_path)
    sid = svc.create_session("测试")
    calls = _counting_connect(monkeypatch)
    assert svc.run_turn(sid, "查三次", lambda k, p: None) is None
    assert len(seen) == 3 and len(calls) == 1, f"三次工具连了 {len(calls)} 次库"
    assert svc._turn() is None, "一轮跑完那条连接还挂在线程上"          # noqa: SLF001


def test_a_failed_tool_leaves_nothing_for_the_answer_save_to_commit(tmp_path, monkeypatch) -> None:
    def half_then_boom(conn, args):
        conn.execute("INSERT INTO chat_sessions(title, mode) VALUES('半截', 'normal')")
        raise ValueError("工具中途出错")

    monkeypatch.setitem(TOOLS, "w14_boom", ToolSpec(
        "w14_boom", "写一半出错", {"type": "object", "properties": {}}, half_then_boom, True))
    monkeypatch.setattr(cs, "chat", _scripted([
        ChatResult(tool_calls=[ToolCall("c1", "w14_boom", "{}")]),
        ChatResult(content="说完了"),
    ]))
    svc = _service(tmp_path)
    sid = svc.create_session("测试")
    results: list = []
    svc.run_turn(sid, "干", lambda k, p: results.append(p) if k == "tool_result" else None)
    # 上屏的只说结果与原因；「换个方式或稍后再试」那半句只回给模型（2026-12-06）
    assert results[0]["result"] == "w14_boom没做成：程序出错了。"
    titles = [s["title"] for s in svc.sessions_with_history(with_history=False)["sessions"]]
    assert "半截" not in titles, "工具出错留下的半截被后面存回答那一下提交了"
    assert [t["role"] for t in svc.load_history(sid)] == ["user", "assistant"]


def test_a_suspended_turn_does_not_hold_the_connection(tmp_path, monkeypatch) -> None:
    """等确认卡片时 run_turn 已经返回：这一轮那条连接已经关了；回程自己再借一条。"""
    monkeypatch.setitem(TOOLS, "w14_write", ToolSpec(
        "w14_write", "写", {"type": "object", "properties": {}}, lambda conn, args: "写好了", False))
    monkeypatch.setattr(cs, "chat", _scripted([
        ChatResult(tool_calls=[ToolCall("c1", "w14_write", "{}")]),
        ChatResult(content="说完了"),
    ]))
    svc = _service(tmp_path)
    sid = svc.create_session("测试")
    calls = _counting_connect(monkeypatch)
    state = svc.run_turn(sid, "写一下", lambda k, p: None)
    assert state is not None and state.awaiting_kind == "confirm"
    assert svc._turn() is None and len(calls) == 1                       # noqa: SLF001
    assert svc.resume(state, True, lambda k, p: None) is None
    assert len(calls) == 2


class _LostOnce:
    """包一条真连接：第一次 execute 抛「连接断了」（MySQL 2013），之后照常。"""

    def __init__(self, real, exc) -> None:
        self._real = real
        self._exc = exc

    def execute(self, *a, **k):
        if self._exc is not None:
            exc, self._exc = self._exc, None
            raise exc
        return self._real.execute(*a, **k)

    def __getattr__(self, name):
        return getattr(self._real, name)


def _lost_error():
    from bll.store import dbapi

    if dbapi.pymysql is None:
        pytest.skip("没装 PyMySQL")
    return dbapi.pymysql.err.OperationalError(2013, "Lost connection to MySQL server during query")


def test_a_lost_connection_is_replaced_through_db_connect(tmp_path, monkeypatch) -> None:
    svc = _service(tmp_path)
    sid = svc.create_session("测试")
    opened: list = []
    real_connect = svc._connect                                           # noqa: SLF001

    def opener():
        conn = real_connect()
        opened.append(conn)
        return _LostOnce(conn, _lost_error()) if len(opened) == 1 else conn

    monkeypatch.setattr(svc, "_connect", opener)
    with svc._turn_scope():                                               # noqa: SLF001
        rowid = svc._save_turn(sid, "user", "断线之后重连再存")            # noqa: SLF001
    assert rowid and len(opened) == 2
    assert [t["content"] for t in svc.load_history(sid)] == ["断线之后重连再存"]


def test_when_the_reconnect_fails_the_reason_reaches_the_model(tmp_path, monkeypatch) -> None:
    monkeypatch.setitem(TOOLS, "w14_read2", ToolSpec(
        "w14_read2", "读", {"type": "object", "properties": {}}, lambda conn, args: "读到了", True))
    svc = _service(tmp_path)
    reason = "连不上公司数据库（主机 rm-xxx）。"
    opened: list = []
    real_connect = svc._connect                                           # noqa: SLF001

    def opener():
        if opened:
            raise DbUnavailable(reason)
        conn = real_connect()
        opened.append(conn)
        return conn

    monkeypatch.setattr(svc, "_connect", opener)
    monkeypatch.setattr(cs, "_still_alive", lambda conn: False)          # 等过模型、探活不通
    monkeypatch.setattr(cs, "_PING_AFTER_S", -1.0)
    with svc._turn_scope() as turn:                                       # noqa: SLF001
        turn.get()
        said = svc._exec_tool(ToolCall("c1", "w14_read2", "{}"), None,   # noqa: SLF001
                              cs.TurnState(session_id=1, messages=[]))
    assert reason in said and "不要拿「库里没有」当答案" in said


def test_model_history_is_the_last_thirty_role_and_content(tmp_path) -> None:
    svc = _service(tmp_path)
    sid = svc.create_session("测试")
    for i in range(45):
        svc._save_turn(sid, "user" if i % 2 == 0 else "assistant", f"第{i}条",   # noqa: SLF001
                       [{"name": "x", "result": "很长的工具结果" * 50}])
    conn = db_mod.connect(svc._db_path)                                   # noqa: SLF001
    try:
        got = cs._model_history(conn, sid)                                # noqa: SLF001
    finally:
        conn.close()
    want = [{"role": t["role"], "content": t["content"]} for t in svc.load_history(sid)[-30:]]
    assert got == want
    assert all(set(r) == {"role", "content"} for r in got)
    assert set(svc.load_history(sid)[0]) == {"role", "content", "tool_calls_json"}, "对话页要靠它重摆工具条"
    assert svc.count_turns(sid) == 45


def test_sessions_with_history_reports_a_failed_history_read_separately(tmp_path, monkeypatch) -> None:
    svc = _service(tmp_path)
    a = svc.create_session("甲")
    svc._save_turn(a, "user", "你好", [{"name": "db_stats", "arguments": "{}", "result": "3 单"}])  # noqa: SLF001
    calls = _counting_connect(monkeypatch)
    entry = svc.sessions_with_history()
    assert len(calls) == 1
    assert entry["target"] == a and entry["history"][0]["content"] == "你好"
    assert entry["history"][0]["tool_calls_json"], "工具条要靠它重摆"
    assert entry["history_error"] == ""

    real = cs._history

    def broken(conn, session_id):
        raise DbUnavailable("读到一半断了。")

    monkeypatch.setattr(cs, "_history", broken)
    entry = svc.sessions_with_history(a)
    assert [s["id"] for s in entry["sessions"]] == [a]
    assert entry["history"] == [] and "读到一半断了" in entry["history_error"]
    monkeypatch.setattr(cs, "_history", real)


def test_maintenance_mode_still_marks_an_empty_session_titled(tmp_path, monkeypatch) -> None:
    from activity.chat_activity import ChatActivity

    monkeypatch.setattr("bll.auth.maintenance.is_configured", lambda: True)
    svc = _service(tmp_path)
    sid = svc.create_session("新对话", mode="maintenance")
    page = ChatActivity()
    page._service = svc                                                   # noqa: SLF001
    page._session_titled = False                                          # noqa: SLF001
    page._reload_sessions(select_id=sid)                                  # noqa: SLF001
    assert page._session_id == sid and page._session_titled is True      # noqa: SLF001


def test_first_chat_visit_opens_one_connection_and_rebuilds_tool_strips(tmp_path, monkeypatch) -> None:
    from activity.chat_activity import ChatActivity
    from ui.widgets.chat_bubbles import MessageBlock, NoticeLine, ToolStrip

    svc = _service(tmp_path)
    sid = svc.create_session("甲")
    svc._save_turn(sid, "user", "查一下")                                  # noqa: SLF001
    svc._save_turn(sid, "assistant", "3 单", [{"name": "db_stats", "arguments": "{}",  # noqa: SLF001
                                                "result": "订单 3"}])
    page = ChatActivity()
    page._service = svc                                                   # noqa: SLF001
    calls = _counting_connect(monkeypatch)
    page._reload_sessions()                                               # noqa: SLF001
    assert len(calls) == 1, f"进对话页连了 {len(calls)} 次库"
    widgets = [page._messages.itemAt(i).widget() for i in range(page._messages.count())]  # noqa: SLF001
    assert [type(w) for w in widgets] == [MessageBlock, MessageBlock, ToolStrip]

    def broken(conn, session_id):
        raise DbUnavailable("读到一半断了。")

    monkeypatch.setattr(cs, "_history", broken)
    page._reload_sessions()                                               # noqa: SLF001
    widgets = [page._messages.itemAt(i).widget() for i in range(page._messages.count())]  # noqa: SLF001
    assert len(widgets) == 1 and isinstance(widgets[0], NoticeLine)
    assert "这个对话的记录读不出来：读到一半断了" in widgets[0].text()
    assert page._session_list.count() == 1                                # noqa: SLF001 - 列表照常列出来


def test_the_delete_prompt_counts_without_loading_the_history(tmp_path, monkeypatch) -> None:
    from activity.chat_activity import ChatActivity

    svc = _service(tmp_path)
    sid = svc.create_session("甲")
    for i in range(3):
        svc._save_turn(sid, "user", f"第{i}条")                           # noqa: SLF001
    page = ChatActivity()
    page._service = svc                                                   # noqa: SLF001
    asked: list = []

    class _No:
        def exec(self):
            return 0

    monkeypatch.setattr(page, "_delete_confirm", lambda label, n: asked.append(n) or _No())
    monkeypatch.setattr(svc, "load_history", lambda *a, **k: pytest.fail("删对话前把整段记录拉回来了"))
    from PySide6.QtWidgets import QListWidgetItem

    page._delete_session(sid, QListWidgetItem("甲"))                       # noqa: SLF001
    assert asked == [3]


# ---------------------------------------------------------------- 释放

def _wait_worker(page, timeout_s: float = 15.0) -> None:
    t0 = time.monotonic()
    while page._worker is not None:                                       # noqa: SLF001
        _app.processEvents()
        if time.monotonic() - t0 > timeout_s:
            raise TimeoutError("对话线程超时未结束")
        time.sleep(0.01)
    _app.processEvents()


def test_a_finished_worker_is_freed_and_the_service_lets_go_of_it(tmp_path) -> None:
    from activity.chat_activity import ChatActivity

    svc = _service(tmp_path)
    page = ChatActivity()
    page._service = svc                                                   # noqa: SLF001
    page._session_id = svc.create_session()                               # noqa: SLF001
    page._session_titled = True                                           # noqa: SLF001
    page._input.setPlainText("你好")                                      # noqa: SLF001
    page._send()                                                          # noqa: SLF001
    worker = page._worker                                                 # noqa: SLF001
    _wait_worker(page)
    _flush_deletes()
    assert svc._should_stop is None, "服务还攥着跑完的 worker"             # noqa: SLF001
    assert _deleted(worker), "跑完的 worker 一直挂在页面底下"
    body = page._current_block                                            # noqa: SLF001
    assert body is None or body._body.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse  # noqa: SLF001


def test_resume_worker_lets_go_of_the_state_it_resumed(tmp_path) -> None:
    from bll.ai.stream import ChatResumeWorker

    svc = _service(tmp_path)
    state = cs.TurnState(session_id=1, messages=[])                       # 没在等：resume 直接返回
    worker = ChatResumeWorker(svc, state, True)
    worker.run()
    assert worker._resume_state is None                                   # noqa: SLF001


def test_the_session_menu_is_freed_after_it_closes(tmp_path, monkeypatch) -> None:
    from activity import chat_activity as ca

    made: list = []

    class _Menu(ca.QMenu):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            made.append(self)

        def exec(self, *a, **k):          # noqa: A003 - 不真弹（离屏会卡住），只看用完删没删
            return None

    monkeypatch.setattr(ca, "QMenu", _Menu)
    svc = _service(tmp_path)
    page = ca.ChatActivity()
    page._service = svc                                                   # noqa: SLF001
    sid = svc.create_session("甲")
    page._reload_sessions(select_id=sid)                                  # noqa: SLF001
    rect = page._session_list.visualItemRect(page._session_list.item(0))  # noqa: SLF001
    page._session_menu(rect.center())                                     # noqa: SLF001
    assert len(made) == 1
    _flush_deletes()
    assert _deleted(made[0]), "每点一次右键就留下一个菜单"


def test_tool_payloads_still_rebuild_from_tool_calls_json(tmp_path) -> None:
    """老会话打开时工具条照 tool_calls_json 重摆（load_history 的列一个没少）。"""
    svc = _service(tmp_path)
    sid = svc.create_session("甲")
    svc._save_turn(sid, "assistant", "好", [{"name": "db_stats", "result": "3"}])  # noqa: SLF001
    row = svc.load_history(sid)[0]
    assert json.loads(row["tool_calls_json"])[0]["name"] == "db_stats"


# ---------------------------------------------------------------- 2026-10-04 复核修的三处

class _CommitThenLost:
    """包一条真连接：第一次 commit 真提交了、回执却丢了（MySQL 2013），之后照常。"""

    def __init__(self, real, exc) -> None:
        self._real = real
        self._exc = exc

    def commit(self):
        self._real.commit()
        if self._exc is not None:
            exc, self._exc = self._exc, None
            raise exc

    def __getattr__(self, name):
        return getattr(self._real, name)


def test_a_lost_commit_receipt_does_not_store_the_turn_twice(tmp_path, monkeypatch) -> None:
    svc = _service(tmp_path)
    sid = svc.create_session("测试")
    opened: list = []
    real_connect = svc._connect                                           # noqa: SLF001

    def opener():
        conn = real_connect()
        opened.append(conn)
        return _CommitThenLost(conn, _lost_error()) if len(opened) == 1 else conn

    monkeypatch.setattr(svc, "_connect", opener)
    with pytest.raises(Exception):
        with svc._turn_scope():                                           # noqa: SLF001
            svc._save_turn(sid, "user", "只说了一次")                      # noqa: SLF001
    assert [t["content"] for t in svc.load_history(sid)] == ["只说了一次"]


def test_reloading_sessions_while_answering_reads_no_history(tmp_path, monkeypatch) -> None:
    from activity.chat_activity import ChatActivity

    svc = _service(tmp_path)
    keep = svc.create_session("正在回答的")
    svc._save_turn(keep, "user", "长会话")                                 # noqa: SLF001
    page = ChatActivity()
    page._service = svc                                                   # noqa: SLF001
    page._reload_sessions(select_id=keep)                                 # noqa: SLF001
    other = svc.create_session("要删的")
    page._worker = object()                                               # noqa: SLF001 - 假装正在回答

    def no_history(conn, session_id):
        pytest.fail("正在回答时重列会话，在界面线程上把整段记录读了一遍")

    monkeypatch.setattr(cs, "_history", no_history)
    try:
        page._reload_sessions()                                           # noqa: SLF001 - 删掉另一个会话之后那一下
        assert page._session_list.count() == 2                            # noqa: SLF001
        assert page._session_id == keep                                   # noqa: SLF001
    finally:
        page._worker = None                                               # noqa: SLF001
    assert other


def test_a_new_answer_block_starts_at_the_minimum_flush_interval() -> None:
    from activity import chat_activity as ca

    page = ca.ChatActivity()
    page._ensure_block()                                                  # noqa: SLF001
    page._last_flush_ms = 100.0                                           # noqa: SLF001 - 上一块最后一刷很慢
    assert page._flush_interval() == ca._FLUSH_MAX_MS                    # noqa: SLF001
    page._current_block = None                                            # noqa: SLF001 - 工具条之后另起一块
    assert page._flush_interval() == ca._FLUSH_MIN_MS                    # noqa: SLF001
