"""用户要求了的写操作不弹确认卡、直接做；删除照旧弹卡（2026-12-14 用户）。

用户原话：「明言ai需要能自动调用所有存在在明言大脑的功能，比如整理和报价，只要用户要求它调用，不需要确认直接调用就行。」
拍板「除了删除都直接做」。做法（`bll/ai/chat_service._user_asked`、`bll/ai/tools.USER_SAID`）：
① 写工具（删除类 `tools.DELETERS` 除外）多带一格 `user_said`：用户这一句里要求做这件事的原话；
② 程序核这几个字（去空白、NFKC）逐字在用户这一句里，核上了直接执行，工具条照摆那一句；核不上、没填、少于两个字照旧弹卡；
③ 那一格交给 handler、确认卡、工具条之前拿掉（存档照消息序列重建，是模型交来的原样，留着它）；
④ 删除类工具的参数表里没有这一格，模型硬塞也照旧弹卡；
⑤ 几项合一张卡时，用户要求了的那几项不上卡。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bll.ai.chat_service as cs  # noqa: E402
from bll.ai import tools  # noqa: E402
from bll.ai.llm_client import ChatResult, ToolCall  # noqa: E402
from tests.test_chat_service import Events, _phone_of, _with_customer, make_service, scripted_chat  # noqa: E402


def _update(phone: str, said: str | None = None) -> str:
    args = {"customer": "冠鲁玻璃", "fields": {"phone": phone}}
    if said is not None:
        args["user_said"] = said
    return json.dumps(args, ensure_ascii=False)


def test_a_change_the_user_asked_for_runs_without_a_card(tmp_path, monkeypatch):
    svc, db_path = make_service(tmp_path)
    _with_customer(db_path)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "update_customer_info", _update("0533-2", "电话改成 0533-2"))]),
        ChatResult(content="改好了"),
    ]))
    sid = svc.create_session()
    ev = Events()
    assert svc.run_turn(sid, "把冠鲁的电话改成0533-2", ev) is None
    assert "confirm_required" not in ev.kinds()
    assert _phone_of(db_path) == "0533-2"
    call = next(p for k, p in ev.items if k == "tool_call" and p["name"] == "update_customer_info")
    assert call["readonly"] is False and call.get("brief"), "工具条上没摆那一句"
    assert "user_said" not in call["arguments"], "那一格上了工具条"
    # 存档照消息序列重建、是模型交来的原样（原始参数一字不差，铁律 2）：那一格留着，看得出为什么没弹卡
    trace = json.loads(svc.load_history(sid)[-1]["tool_calls_json"])
    assert trace[0]["name"] == "update_customer_info" and not trace[0].get("cancelled")


def test_words_the_user_did_not_say_still_get_a_card(tmp_path, monkeypatch):
    svc, db_path = make_service(tmp_path)
    _with_customer(db_path)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "update_customer_info", _update("0533-2", "顺手把电话也改了"))]),
        ChatResult(content="改好了"),
    ]))
    sid = svc.create_session()
    ev = Events()
    state = svc.run_turn(sid, "看看冠鲁的资料", ev)
    assert state is not None and state.awaiting and ev.last("confirm_required")["name"] == "update_customer_info"
    assert "user_said" not in ev.last("confirm_required")["arguments"]
    assert _phone_of(db_path) == "0533-1"


def test_no_quote_or_a_one_letter_quote_still_gets_a_card(tmp_path, monkeypatch):
    for said in (None, "", "改"):
        svc, db_path = make_service(tmp_path / f"q{len(said or '')}{said is None}")
        _with_customer(db_path)
        monkeypatch.setattr(cs, "chat", scripted_chat([
            ChatResult(tool_calls=[ToolCall("c1", "update_customer_info", _update("0533-2", said))]),
            ChatResult(content="改好了"),
        ]))
        sid = svc.create_session()
        ev = Events()
        assert svc.run_turn(sid, "改一下冠鲁的电话", ev) is not None, said
        assert _phone_of(db_path) == "0533-1"


def test_deleting_always_asks_even_when_the_user_said_so(tmp_path, monkeypatch):
    svc, db_path = make_service(tmp_path)
    args = json.dumps({"todo_id": 1, "user_said": "删掉这条待办"}, ensure_ascii=False)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "todo_delete", args)]),
        ChatResult(content="删了"),
    ]))
    sid = svc.create_session()
    ev = Events()
    state = svc.run_turn(sid, "删掉这条待办", ev)
    assert state is not None and state.awaiting
    assert ev.last("confirm_required")["name"] == "todo_delete"


def test_the_schema_offers_the_field_to_writers_but_not_to_deleters_or_readers():
    schemas = {s["function"]["name"]: s["function"]["parameters"] for s in tools.tool_schemas()}
    for name, spec in tools.TOOLS.items():
        if name not in schemas:
            continue
        has = "user_said" in (schemas[name].get("properties") or {})
        want = (not spec.readonly) and name not in tools.DELETERS
        assert has == want, name
        assert "user_said" not in (schemas[name].get("required") or []), name
    # 原表不许被改（同一份 ToolSpec 别处还在用）
    assert "user_said" not in (tools.TOOLS["update_customer_info"].parameters.get("properties") or {})


def test_an_asked_item_stays_off_a_merged_card(tmp_path, monkeypatch):
    """一次交来两项：一项用户要求了（直接做），一项没要求（上卡）——卡上只有后一项。"""
    svc, db_path = make_service(tmp_path)
    _with_customer(db_path)
    _with_customer(db_path, "米兰之窗")
    other = json.dumps({"customer": "米兰之窗", "fields": {"phone": "0311-9"}}, ensure_ascii=False)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "update_customer_info", other),
                               ToolCall("c2", "update_customer_info", _update("0533-2", "冠鲁的电话改成0533-2"))]),
        ChatResult(content="好了"),
    ]))
    sid = svc.create_session()
    ev = Events()
    state = svc.run_turn(sid, "冠鲁的电话改成 0533-2", ev)
    assert state is not None
    assert [it["call_id"] for it in ev.last("confirm_required")["items"]] == ["c1"]
    assert svc.resume(state, True, ev) is None
    assert _phone_of(db_path) == "0533-2" and _phone_of(db_path, "米兰之窗") == "0311-9"


def test_the_hard_rule_says_deletes_still_need_the_card():
    assert "删除必须经用户在确认卡片上点了才执行" in cs._HARD_RULES                   # noqa: SLF001
    assert "user_said" in cs._HARD_RULES                                             # noqa: SLF001
