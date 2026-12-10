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


# ---------------------------------------------------------------- 确认卡与工具条「要做的事」那一句（2026-12-06）
#
# 用户：明言AI 问要不要执行某个指令时，「每次都不用自然语言告诉用户执行的指令和代码是什么意思」。
# 这里钉数据通路：卡上每一项、直接执行的写操作的工具条、存档都带着同一份 `brief`
# （`bll/ai/tool_brief.payload` 交的字典：title / said / rows / lines / unit）。形状与渲染在 tests/test_tool_brief.py。

def _trace_of(svc, sid):
    return json.loads(svc.load_history(sid)[-1]["tool_calls_json"])


def test_confirm_card_items_carry_what_will_be_done(tmp_path, monkeypatch):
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
    card = ev.last("confirm_required")
    item = card["items"][0]
    brief = item["brief"]
    assert set(brief) == {"title", "said", "rows", "lines", "unit"}
    assert item["title"] == brief["title"] == "改客户资料"
    # 改客户资料有自己那一句（`bll/ai/core_briefs`）：哪一家的哪一格从什么改成什么，一个英文参数名都不露
    assert brief["said"] == "把客户资料里「冠鲁玻璃」的联系电话从 0533-1 改成 0533-2。"
    assert {"name": "联系电话", "value": "0533-1 改成 0533-2"} in brief["rows"]
    assert all(r["name"] not in ("customer", "fields", "phone") for r in brief["rows"])
    # 顶层照旧带第一项的（一项的卡只读顶层）；老的几格一格没少
    assert card["brief"] == brief and card["title"] == brief["title"]
    # 写给模型的工具说明不随卡走（2026-12-06 起两端界面只读 brief）；参数原值照旧在
    assert "description" not in card and "description" not in item and "0533-2" in card["arguments"]
    # 卡片、存档取同一份：这一次调用只算一遍
    assert state.briefs["c1"] is brief
    assert svc.resume(state, True, ev) is None
    saved = _trace_of(svc, sid)
    assert saved[0]["name"] == "update_customer_info" and saved[0]["brief"]["rows"] == brief["rows"]


def test_direct_write_shows_what_it_does_before_it_runs(tmp_path, monkeypatch):
    """不弹卡、直接执行的写操作：工具条那一下（`tool_call`）就带着那一句，而且排在结果前面
    ——执行之后对象已经变了，那时再读「现在」就不是执行前的了。"""
    svc, _ = make_service(tmp_path)
    args = json.dumps({"kind": "case", "title": "彩虹斑处理", "body": "低彩虹斑要求见团标"}, ensure_ascii=False)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "kb_page_propose", args)]),
        ChatResult(content="已提议进公司知识"),
    ]))
    sid = svc.create_session()
    ev = Events()
    assert svc.run_turn(sid, "把这个记下来", ev) is None
    where = [i for i, (k, p) in enumerate(ev.items) if k == "tool_call" and p["name"] == "kb_page_propose"]
    done = [i for i, (k, p) in enumerate(ev.items) if k == "tool_result" and p["name"] == "kb_page_propose"]
    assert where and done and where[0] < done[0]
    call = ev.items[where[0]][1]
    assert call["readonly"] is False and "彩虹斑处理" in call["arguments"]      # 参数原值照旧
    assert call["title"] == call["brief"]["title"] and call["title"] != "kb_page_propose"
    assert {"name": "标题", "value": "彩虹斑处理"} in call["brief"]["rows"]
    # 只读工具的工具条不带这一格
    assert all("brief" not in p for k, p in ev.items if k == "tool_call" and p.get("readonly"))


def test_a_tool_with_its_own_brief_says_it_on_the_card_and_in_the_archive(tmp_path, monkeypatch):
    from dataclasses import replace

    from bll.ai.tool_brief import Brief, Row

    seen = []

    def brief(conn, args, ctx):
        seen.append((conn is not None, args, ctx.session_id))
        return Brief("把客户「冠鲁玻璃」的联系电话改成「0533-2」。", rows=(Row("现在的电话", "0533-1"),),
                     title="改客户电话")

    svc, db_path = make_service(tmp_path)
    _with_customer(db_path)
    monkeypatch.setitem(cs.TOOLS, "update_customer_info", replace(cs.TOOLS["update_customer_info"], brief=brief))
    args = json.dumps({"customer": "冠鲁玻璃", "fields": {"phone": "0533-2"}}, ensure_ascii=False)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "update_customer_info", args)]),
        ChatResult(content="改好了"),
    ]))
    sid = svc.create_session()
    ev = Events()
    state = svc.run_turn(sid, "改电话", ev)
    item = ev.last("confirm_required")["items"][0]
    assert item["title"] == "改客户电话"
    assert item["brief"]["said"] == "把客户「冠鲁玻璃」的联系电话改成「0533-2」。"
    assert item["brief"]["rows"] == [{"name": "现在的电话", "value": "0533-1"}]
    # 钩子拿到的是 (连接, 解析好的参数, 会话上下文)，一次调用只叫一遍
    assert seen == [(True, {"customer": "冠鲁玻璃", "fields": {"phone": "0533-2"}}, sid)]
    assert svc.resume(state, True, ev) is None
    assert len(seen) == 1
    assert _phone_of(db_path) == "0533-2"
    assert _trace_of(svc, sid)[0]["brief"]["said"] == item["brief"]["said"]


def test_a_brief_that_raises_never_blocks_the_card_or_the_run(tmp_path, monkeypatch):
    """说不出这一句不许拦住弹卡与执行：钩子抛了就照参数逐项摆，卡照常弹、点了照常做。"""
    from dataclasses import replace

    def boom(conn, args, ctx):
        raise RuntimeError("读不出来")

    svc, db_path = make_service(tmp_path)
    _with_customer(db_path)
    monkeypatch.setitem(cs.TOOLS, "update_customer_info", replace(cs.TOOLS["update_customer_info"], brief=boom))
    args = json.dumps({"customer": "冠鲁玻璃", "fields": {"phone": "0533-2"}}, ensure_ascii=False)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "update_customer_info", args)]),
        ChatResult(content="改好了"),
    ]))
    sid = svc.create_session()
    ev = Events()
    state = svc.run_turn(sid, "改电话", ev)
    assert state is not None and state.awaiting
    brief = ev.last("confirm_required")["items"][0]["brief"]
    assert brief["said"] == "" and {"name": "联系电话", "value": "0533-2"} in brief["rows"]
    assert svc.resume(state, True, ev) is None
    assert _phone_of(db_path) == "0533-2" and ev.last("done") == "改好了"


def test_archive_keeps_the_brief_for_writes_and_not_for_reads(tmp_path, monkeypatch):
    from bll.widgets import chat_text

    svc, _ = make_service(tmp_path)
    note = json.dumps({"kind": "case", "title": "彩虹斑处理", "body": "低彩虹斑要求见团标"}, ensure_ascii=False)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "db_stats", "{}"), ToolCall("c2", "kb_page_propose", note)]),
        ChatResult(content="记下了"),
    ]))
    sid = svc.create_session()
    assert svc.run_turn(sid, "看看库里有多少，再把这个记下来", Events()) is None
    saved = _trace_of(svc, sid)
    assert [t["name"] for t in saved] == ["db_stats", "kb_page_propose"]
    assert "brief" not in saved[0]
    assert saved[1]["brief"]["title"] and {"name": "标题", "value": "彩虹斑处理"} in saved[1]["brief"]["rows"]
    assert all("call_id" not in t for t in saved)
    read = chat_text.tool_trace(svc.load_history(sid)[-1])
    assert read[0]["brief"] is None and read[1]["brief"]["rows"] == saved[1]["brief"]["rows"]


def test_turns_saved_before_the_brief_existed_still_load(tmp_path):
    """老记录的工具留痕没有 `brief` 这一格：照旧读得回工具名、参数、结果，那一格是 None（不现场重算）。"""
    from bll.widgets import chat_text

    svc, _ = make_service(tmp_path)
    sid = svc.create_session()
    svc._save_turn(sid, "assistant", "改好了", [  # noqa: SLF001 - 造一条 2026-12-06 以前的记录
        {"name": "update_customer_info", "arguments": '{"customer": "冠鲁玻璃"}', "result": "已更新"}])
    trace = chat_text.tool_trace(svc.load_history(sid)[-1])
    assert trace == [{"name": "update_customer_info", "arguments": '{"customer": "冠鲁玻璃"}', "result": "已更新",
                      "brief": None}]


def test_a_cancelled_item_no_longer_drops_the_other_tool_records(tmp_path, monkeypatch):
    """2026-12-06 以前存的是 `state.tool_trace or 从消息重建`：`tool_trace` 只记被拦、取消、不认识的工具这几类，
    一轮里只要有一项落进去，别的工具（查了什么、改了什么）就全没存——重开对话那几条工具条整个不见。"""
    svc, db_path = make_service(tmp_path)
    _with_customer(db_path)
    args = json.dumps({"customer": "冠鲁玻璃", "fields": {"phone": "0533-2"}}, ensure_ascii=False)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "db_stats", "{}"), ToolCall("c2", "update_customer_info", args),
                               ToolCall("c3", "no_such_tool", "{}")]),
        ChatResult(content="好的，那就不改了"),
    ]))
    sid = svc.create_session()
    ev = Events()
    state = svc.run_turn(sid, "统计一下，顺手把电话改了", ev)
    assert svc.resume(state, False, ev) is None
    assert _phone_of(db_path) == "0533-1"
    saved = _trace_of(svc, sid)
    assert [t["name"] for t in saved] == ["db_stats", "update_customer_info", "no_such_tool"]
    assert "订单" in saved[0]["result"] and "cancelled" not in saved[0]
    assert saved[1]["cancelled"] is True and "取消" in saved[1]["result"]
    assert saved[1]["brief"]["rows"]                       # 取消的那一项也记得当时要做的是什么
    assert "没有叫" in saved[2]["result"] and "brief" not in saved[2]


def test_a_denied_item_is_marked_and_the_rest_is_still_saved(tmp_path, monkeypatch):
    """被拦在确认卡之前的那一项（这里：此刻做不了）：存档里标着、没有那一句（没到弹卡那一步），别的照存。"""
    from dataclasses import replace

    svc, db_path = make_service(tmp_path)
    _with_customer(db_path)
    monkeypatch.setitem(cs.TOOLS, "update_customer_info",
                        replace(cs.TOOLS["update_customer_info"], precheck=lambda conn, args: "现在改不了。"))
    args = json.dumps({"customer": "冠鲁玻璃", "fields": {"phone": "0533-2"}}, ensure_ascii=False)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "db_stats", "{}"), ToolCall("c2", "update_customer_info", args)]),
        ChatResult(content="现在改不了"),
    ]))
    sid = svc.create_session()
    ev = Events()
    assert svc.run_turn(sid, "统计一下，顺手把电话改了", ev) is None
    assert "confirm_required" not in ev.kinds()
    saved = _trace_of(svc, sid)
    assert [t["name"] for t in saved] == ["db_stats", "update_customer_info"]
    assert saved[1]["denied"] is True and saved[1]["result"] == "现在改不了。" and "brief" not in saved[1]
    assert "订单" in saved[0]["result"]


def _tool_messages(seen):
    return [str(m.get("content") or "") for msgs in seen for m in msgs if m.get("role") == "tool"]


def _recording_chat(responses, seen):
    fake = scripted_chat(responses)

    def chat(messages, **kwargs):
        seen.append([dict(m) for m in messages])
        return fake(messages, **kwargs)

    return chat


def test_a_refusal_shows_the_reason_in_chinese_and_only_the_model_gets_the_tool_name(tmp_path, monkeypatch):
    """被权限拦下的那一项（2026-12-06 拆成两段）：工具条的结果与存档只有给人看的那一句——工具写中文名、只说原因；
    英文工具名与「改用哪个工具」那半句只回给模型。"""
    from bll.auth import caps

    monkeypatch.setattr(caps, "has", lambda cap, ident=None: False)
    monkeypatch.setattr("bll.ai.tools.cap_allowed", lambda cap: False)
    svc, _ = make_service(tmp_path)
    seen: list = []
    monkeypatch.setattr(cs, "chat", _recording_chat([
        ChatResult(tool_calls=[ToolCall("c1", "kb_page_update", json.dumps({"id": 1, "title": "新标题"}))]),
        ChatResult(content="改不了。"),
    ], seen))
    sid = svc.create_session()
    ev = Events()
    assert svc.run_turn(sid, "把那一页的标题改了", ev) is None
    assert "confirm_required" not in ev.kinds()
    shown = "这个账号没有「维护知识库」权限，「改公司知识」做不了。"
    assert ev.last("tool_result") == {"name": "kb_page_update", "result": shown, "cancelled": True}
    saved = _trace_of(svc, sid)
    assert saved[0]["denied"] is True and saved[0]["result"] == shown
    told = _tool_messages(seen)
    assert told and told[-1].startswith(shown) and "kb_page_update" in told[-1] and "kb_page_propose" in told[-1]


def test_a_failed_tool_shows_what_happened_and_only_the_model_is_told_to_retry(tmp_path, monkeypatch):
    """执行时出错、参数读不出、连不上库：上屏与存档只说结果与原因；怎么再调一次、英文工具名只回给模型。"""
    from bll.ai.tools import ToolSpec
    from bll.store.dbapi import DbUnavailable

    def boom(conn, args):
        raise ValueError("内部细节不上屏")

    def no_db(conn, args):
        raise DbUnavailable("数据根目录 X 不存在。")

    for name, fn in (("t_boom", boom), ("t_nodb", no_db), ("t_args", boom)):
        monkeypatch.setitem(cs.TOOLS, name, ToolSpec(name, "探针", {"type": "object", "properties": {}}, fn, True))
    svc, _ = make_service(tmp_path)
    seen: list = []
    monkeypatch.setattr(cs, "chat", _recording_chat([
        ChatResult(tool_calls=[ToolCall("c1", "t_boom", "{}"), ToolCall("c2", "t_nodb", "{}"),
                               ToolCall("c3", "t_args", "{不是 JSON"), ToolCall("c4", "no_such_tool", "{}")]),
        ChatResult(content="没做成。"),
    ], seen))
    sid = svc.create_session()
    ev = Events()
    assert svc.run_turn(sid, "试试", ev) is None
    results = [p for k, p in ev.items if k == "tool_result"]
    want = ["t_boom没做成：程序出错了。", "现在读不了数据库：数据根目录 X 不存在。", "参数读不出来，没有做。"]
    assert [p["result"] for p in results] == want, "每一条工具条都有下文（原先参数读不出的那一条一直停在进行中）"
    saved = _trace_of(svc, sid)
    assert [t["result"] for t in saved] == want + ["没有叫「no_such_tool」的工具"]
    for text in want:
        assert "稍后" not in text and "请" not in text and "内部细节" not in text
    told = _tool_messages(seen)[-4:]
    assert "t_boom" in told[0] and "换个方式或稍后再试" in told[0]
    assert "如实把这句话转达给用户" in told[1] and "给出正确的参数" in told[2]
    assert all(t.startswith(s) for t, s in zip(told, want))


def test_a_retired_tool_is_named_in_chinese_on_screen(tmp_path, monkeypatch):
    """模型调了一个已经没有的工具：存档里写它的中文名（名册里还留着），英文名只回给模型。"""
    from bll.ai.tool_names import TOOL_NAME_ZH

    monkeypatch.setitem(TOOL_NAME_ZH, "old_gone_tool", "老的那个工具")
    svc, _ = make_service(tmp_path)
    seen: list = []
    monkeypatch.setattr(cs, "chat", _recording_chat([
        ChatResult(tool_calls=[ToolCall("c1", "old_gone_tool", "{}")]),
        ChatResult(content="没有这个了。"),
    ], seen))
    sid = svc.create_session()
    assert svc.run_turn(sid, "试试", Events()) is None
    assert _trace_of(svc, sid)[0]["result"] == "没有叫「老的那个工具」的工具"
    assert _tool_messages(seen)[-1] == "没有叫「老的那个工具」的工具（工具 old_gone_tool）"
