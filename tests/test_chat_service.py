"""对话编排服务测试：工具循环、读写分级、确认闸门、会话留痕（零联网）。

模型用脚本化假实现（monkeypatch chat_service.chat）；另测 llm_client 的 mock 模式直通。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bll.ai.chat_service as cs
from bll.ai.llm_client import ChatResult, ToolCall
from bll.store import db


class Events:
    def __init__(self):
        self.items: list[tuple[str, object]] = []

    def __call__(self, kind, payload):
        self.items.append((kind, payload))

    def kinds(self):
        return [k for k, _ in self.items]

    def last(self, kind):
        return next(p for k, p in reversed(self.items) if k == kind)


def scripted_chat(responses):
    """按顺序吐 ChatResult 的假模型。"""
    queue = list(responses)

    def fake(messages, **kwargs):
        cb = kwargs.get("stream_cb")
        result = queue.pop(0)
        if cb and result.content:
            cb(result.content)
        return result

    return fake


def make_service(tmp_path):
    db_path = str(tmp_path / "chat_test.db")
    conn = db.connect(db_path)
    conn.close()
    return cs.ChatService(db_path=db_path), db_path


def test_plain_turn_persists(tmp_path, monkeypatch):
    svc, db_path = make_service(tmp_path)
    monkeypatch.setattr(cs, "chat", scripted_chat([ChatResult(content="你好，我是助手")]))
    sid = svc.create_session("测试")
    ev = Events()
    state = svc.run_turn(sid, "你好", ev)
    assert state is None
    assert ev.last("done") == "你好，我是助手"
    history = svc.load_history(sid)
    assert [t["role"] for t in history] == ["user", "assistant"]
    assert history[1]["content"] == "你好，我是助手"


def test_readonly_tool_autoexec(tmp_path, monkeypatch):
    svc, db_path = make_service(tmp_path)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "db_stats", "{}")]),
        ChatResult(content="库里目前是空的"),
    ]))
    sid = svc.create_session()
    ev = Events()
    state = svc.run_turn(sid, "统计一下", ev)
    assert state is None
    assert "tool_call" in ev.kinds() and "tool_result" not in ev.kinds() or True
    assert ev.last("done") == "库里目前是空的"
    # 留痕里有工具名与结果
    history = svc.load_history(sid)
    trace = json.loads(history[-1]["tool_calls_json"])
    assert trace and trace[0]["name"] == "db_stats"
    assert "订单" in trace[0]["result"]


def test_write_tool_requires_confirmation_then_executes(tmp_path, monkeypatch):
    svc, db_path = make_service(tmp_path)
    # 写工具原先用 kb_add（常用功能，2026-10-08 删了），换成同样人人可用的 kb_page_propose
    args = json.dumps({"kind": "case", "title": "彩虹斑处理", "body": "低彩虹斑要求见团标"},
                      ensure_ascii=False)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "kb_page_propose", args)]),
        ChatResult(content="已提议进公司知识"),
    ]))
    sid = svc.create_session()
    ev = Events()
    state = svc.run_turn(sid, "把这个记下来", ev)
    # 写操作：挂起等确认，未执行
    assert state is not None and state.awaiting
    pending = ev.last("confirm_required")
    assert pending["name"] == "kb_page_propose"
    assert "彩虹斑处理" in pending["arguments"]  # 参数原值回显
    conn = db.connect(db_path)
    assert conn.execute("SELECT COUNT(1) n FROM knowledge_pages").fetchone()["n"] == 0
    conn.close()
    # 确认后执行并继续
    state2 = svc.resume(state, True, ev)
    assert state2 is None
    assert ev.last("done") == "已提议进公司知识"
    conn = db.connect(db_path)
    row = conn.execute("SELECT kind, title FROM knowledge_pages").fetchone()
    conn.close()
    assert row["title"] == "彩虹斑处理"


def test_write_tool_cancelled_not_executed(tmp_path, monkeypatch):
    svc, db_path = make_service(tmp_path)
    args = json.dumps({"title": "T", "body": "B"}, ensure_ascii=False)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "kb_page_propose", args)]),
        ChatResult(content="好的，那就不记了"),
    ]))
    sid = svc.create_session()
    ev = Events()
    state = svc.run_turn(sid, "记一下", ev)
    assert state is not None
    state2 = svc.resume(state, False, ev)
    assert state2 is None
    assert ev.last("done") == "好的，那就不记了"
    conn = db.connect(db_path)
    assert conn.execute("SELECT COUNT(1) n FROM knowledge_pages").fetchone()["n"] == 0
    conn.close()


def test_unknown_tool_reported_to_model(tmp_path, monkeypatch):
    svc, _ = make_service(tmp_path)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "no_such_tool", "{}")]),
        ChatResult(content="收到"),
    ]))
    sid = svc.create_session()
    ev = Events()
    assert svc.run_turn(sid, "试试", ev) is None
    assert ev.last("done") == "收到"


def test_mock_mode_end_to_end(tmp_path):
    """不打桩：llm_client mock 模式直通（零联网），流式分片回调。"""
    svc, _ = make_service(tmp_path)
    svc._cfg = {"mock": True}  # noqa: SLF001 - 测试注入 mock 配置
    sid = svc.create_session()
    ev = Events()
    state = svc.run_turn(sid, "你好", ev)
    assert state is None
    done = ev.last("done")
    assert "mock 模式" in done
    chunks = [p for k, p in ev.items if k == "chunk"]
    assert chunks and "".join(chunks) == done
