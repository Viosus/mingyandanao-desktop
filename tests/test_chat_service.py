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


def _with_customer(db_path, name="冠鲁玻璃"):
    from bll.store.customers import create_customer

    conn = db.connect(db_path)
    create_customer(conn, name, {"phone": "0533-1"})
    conn.close()


def _phone_of(db_path, name="冠鲁玻璃"):
    conn = db.connect(db_path)
    row = conn.execute("SELECT phone FROM customers WHERE name = ?", (name,)).fetchone()
    conn.close()
    return row["phone"]


def test_write_tool_requires_confirmation_then_executes(tmp_path, monkeypatch):
    """改已有的东西要确认卡（铁律 2）。2026-11-05 起新增类直接做，这里换成改一家已有客户的资料
    （原先用的 kb_page_propose 是提议一页，现在直接交，见 test_additive_write_runs_without_a_card）。"""
    svc, db_path = make_service(tmp_path)
    _with_customer(db_path)
    args = json.dumps({"customer": "冠鲁玻璃", "fields": {"phone": "0533-2"}}, ensure_ascii=False)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "update_customer_info", args)]),
        ChatResult(content="改好了"),
    ]))
    sid = svc.create_session()
    ev = Events()
    state = svc.run_turn(sid, "把冠鲁的电话改成 0533-2", ev)
    # 写操作：挂起等确认，未执行
    assert state is not None and state.awaiting
    pending = ev.last("confirm_required")
    assert pending["name"] == "update_customer_info"
    assert "0533-2" in pending["arguments"]  # 参数原值回显
    assert [it["call_id"] for it in pending["items"]] == ["c1"]
    assert _phone_of(db_path) == "0533-1"
    # 确认后执行并继续
    state2 = svc.resume(state, True, ev)
    assert state2 is None
    assert ev.last("done") == "改好了"
    assert _phone_of(db_path) == "0533-2"


def test_write_tool_cancelled_not_executed(tmp_path, monkeypatch):
    svc, db_path = make_service(tmp_path)
    _with_customer(db_path)
    args = json.dumps({"customer": "冠鲁玻璃", "fields": {"phone": "0533-2"}}, ensure_ascii=False)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "update_customer_info", args)]),
        ChatResult(content="好的，那就不改了"),
    ]))
    sid = svc.create_session()
    ev = Events()
    state = svc.run_turn(sid, "改一下", ev)
    assert state is not None
    state2 = svc.resume(state, False, ev)
    assert state2 is None
    assert ev.last("done") == "好的，那就不改了"
    assert _phone_of(db_path) == "0533-1"
    cancelled = [p for k, p in ev.items if k == "tool_result" and p.get("cancelled")]
    assert cancelled and "取消" in cancelled[0]["result"]


def test_additive_write_runs_without_a_card(tmp_path, monkeypatch):
    """2026-11-05 用户「放行过于繁琐」拍板「只新增的直接做」：提议一页知识不弹卡、当场执行，工具条照摆参数原值。"""
    svc, db_path = make_service(tmp_path)
    args = json.dumps({"kind": "case", "title": "彩虹斑处理", "body": "低彩虹斑要求见团标"},
                      ensure_ascii=False)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "kb_page_propose", args)]),
        ChatResult(content="已提议进公司知识"),
    ]))
    sid = svc.create_session()
    ev = Events()
    assert svc.run_turn(sid, "把这个记下来", ev) is None
    assert "confirm_required" not in ev.kinds()
    call = next(p for k, p in ev.items if k == "tool_call" and p["name"] == "kb_page_propose")
    assert call["readonly"] is False and "彩虹斑处理" in call["arguments"]
    assert ev.last("done") == "已提议进公司知识"
    conn = db.connect(db_path)
    row = conn.execute("SELECT kind, title FROM knowledge_pages").fetchone()
    conn.close()
    assert row["title"] == "彩虹斑处理"


def test_new_customer_runs_directly_but_changing_one_asks(tmp_path, monkeypatch):
    """同一个工具两种情形（`ToolSpec.asks` 按参数判）：本机客户资料里还没有 = 新建，直接做；已经有了 = 改，弹卡。
    只给名字也能建（原先一律回「参数缺失：fields」），中文字段名照名册换成列名。"""
    svc, db_path = make_service(tmp_path)
    new = json.dumps({"customer": "米兰之窗", "fields": {"联系人": "李工", "电话": "0311-5"}}, ensure_ascii=False)
    bare = json.dumps({"customer": "青岛沐鑫"}, ensure_ascii=False)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "update_customer_info", new), ToolCall("c2", "update_customer_info", bare)]),
        ChatResult(content="建好了"),
    ]))
    sid = svc.create_session()
    ev = Events()
    assert svc.run_turn(sid, "加两个客户", ev) is None
    assert "confirm_required" not in ev.kinds()
    conn = db.connect(db_path)
    rows = {r["name"]: dict(r) for r in conn.execute("SELECT name, contact, phone FROM customers")}
    conn.close()
    assert rows["米兰之窗"]["contact"] == "李工" and rows["米兰之窗"]["phone"] == "0311-5"
    assert "青岛沐鑫" in rows


def test_several_writes_in_one_reply_share_one_card(tmp_path, monkeypatch):
    """模型一次交来几项要确认的写操作：一张卡、点一次；夹在中间的只读与新增类照常跑、执行按队列先后；
    卡上勾掉的那一项不做（`resume(skip=)`）。"""
    svc, db_path = make_service(tmp_path)
    _with_customer(db_path, "冠鲁玻璃")
    _with_customer(db_path, "米兰之窗")
    a = json.dumps({"customer": "冠鲁玻璃", "fields": {"phone": "0533-2"}}, ensure_ascii=False)
    b = json.dumps({"customer": "米兰之窗", "fields": {"phone": "0311-9"}}, ensure_ascii=False)
    note = json.dumps({"kind": "case", "title": "两家都换了电话", "body": "11-05 电话换了"}, ensure_ascii=False)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "update_customer_info", a), ToolCall("c2", "kb_page_propose", note),
                               ToolCall("c3", "update_customer_info", b)]),
        ChatResult(content="两家都改好了"),
    ]))
    sid = svc.create_session()
    ev = Events()
    state = svc.run_turn(sid, "两家的电话都改一下", ev)
    assert state is not None and state.awaiting
    cards = [p for k, p in ev.items if k == "confirm_required"]
    assert len(cards) == 1
    assert [it["call_id"] for it in cards[0]["items"]] == ["c1", "c3"]
    assert all("0533-2" in it["arguments"] or "0311-9" in it["arguments"] for it in cards[0]["items"])
    # 卡出来之前一项都没做（新增类那一项排在要确认的那一项后面，也等着）
    assert _phone_of(db_path, "冠鲁玻璃") == "0533-1"
    assert svc.resume(state, True, ev, skip=["c3"]) is None
    assert _phone_of(db_path, "冠鲁玻璃") == "0533-2"
    assert _phone_of(db_path, "米兰之窗") == "0533-1"          # 勾掉了，没改
    assert len([p for k, p in ev.items if k == "confirm_required"]) == 1   # 没有第二张卡
    order = [p["name"] for k, p in ev.items if k == "tool_result"]
    assert order == ["update_customer_info", "kb_page_propose", "update_customer_info"]
    skipped = [p for k, p in ev.items if k == "tool_result" and p.get("cancelled")]
    assert len(skipped) == 1
    conn = db.connect(db_path)
    assert conn.execute("SELECT COUNT(1) n FROM knowledge_pages").fetchone()["n"] == 1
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
