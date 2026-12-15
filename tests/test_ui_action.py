"""AI 操作界面的通道（纯 bll，零 Qt、零联网）。

最要紧的一条在 `test_ui_write_still_needs_confirmation`：**surface="ui" 且非只读
的工具，必须照样先弹确认卡片**。没有这道闸，AI 只要把写操作包装成「界面动作」
就能绕过铁律 2，数字就能被静默落地。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.ai import chat_service as cs  # noqa: E402
from bll.ai.chat_service import ChatService  # noqa: E402
from bll.ai.llm_client import ChatResult, ToolCall  # noqa: E402
from bll.ai.tools import TOOLS, ToolSpec  # noqa: E402
from bll.store import db as db_mod  # noqa: E402
from tests.every_row import every_row


class Events:
    def __init__(self) -> None:
        self.log: list[tuple[str, object]] = []

    def __call__(self, kind, payload) -> None:
        self.log.append((kind, payload))

    def kinds(self) -> list[str]:
        return [k for k, _ in self.log]

    def last(self, kind):
        for k, p in reversed(self.log):
            if k == kind:
                return p
        return None


def make_service(tmp_path):
    path = str(tmp_path / "t.db")
    db_mod.connect(path).close()
    return ChatService(db_path=path, cfg={"mock": True}), path


def scripted_chat(results):
    seq = list(results)

    def _chat(messages, **kwargs):
        return seq.pop(0) if seq else ChatResult(content="说完了")

    return _chat


def _call(name: str, args: dict, call_id: str = "c1") -> ToolCall:
    return ToolCall(call_id=call_id, name=name, arguments=json.dumps(args))


# ---------------------------------------------------------------- 只读界面动作

def test_readonly_ui_action_suspends_without_confirm_card(tmp_path, monkeypatch):
    """纯导航不弹确认卡，直接抛 ui_action 挂起等 UI 执行。"""
    svc, _ = make_service(tmp_path)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[_call("open_page", {"page": "check"})]),
    ]))
    sid = svc.create_session("测试")
    ev = Events()
    state = svc.run_turn(sid, "带我去核对页", ev)

    assert state is not None and state.awaiting
    assert state.awaiting_kind == "ui_action"
    assert "confirm_required" not in ev.kinds()      # 纯导航不该打断用户
    payload = ev.last("ui_action")
    assert payload["action"] == "open_page"
    assert payload["arguments"] == {"page": "check"}


def test_ui_action_result_is_fed_back_to_model(tmp_path, monkeypatch):
    """UI 执行完的中文结果要当工具结果回灌——模型据此才知道自己干成了什么。"""
    svc, _ = make_service(tmp_path)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[_call("show_check_errors", {"severity": "error"})]),
        ChatResult(content="已经带你过去了，这 8 条都在核对页列着。"),
    ]))
    sid = svc.create_session("测试")
    ev = Events()
    state = svc.run_turn(sid, "错在哪", ev)
    assert state is not None

    done = svc.resume(state, True, ev, result="已打开核对页并定位到 8 条错误")
    assert done is None
    assert ev.last("done") == "已经带你过去了，这 8 条都在核对页列着。"

    # 那句中文确实进了消息序列（模型看得见）
    tool_msgs = [m for m in state.messages if m.get("role") == "tool"]
    assert tool_msgs[-1]["content"] == "已打开核对页并定位到 8 条错误"

    # 也留了痕
    history = svc.load_history(sid)
    trace = json.loads(history[-1]["tool_calls_json"])
    assert trace[0]["name"] == "show_check_errors"
    assert "8 条错误" in trace[0]["result"]


def test_ui_action_without_result_says_so(tmp_path, monkeypatch):
    """UI 没回结果时如实说，不编一句「已完成」（铁律 3）。"""
    svc, _ = make_service(tmp_path)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[_call("open_page", {"page": "pricing"})]),
        ChatResult(content="好的"),
    ]))
    sid = svc.create_session("测试")
    ev = Events()
    state = svc.run_turn(sid, "去报价页", ev)
    svc.resume(state, True, ev, result=None)

    tool_msgs = [m for m in state.messages if m.get("role") == "tool"]
    assert "没拿到结果" in tool_msgs[-1]["content"]


# ---------------------------------------------------------------- 闸门

def test_ui_write_still_needs_confirmation(tmp_path, monkeypatch):
    """**这条是闸门**：会改数据的界面动作，必须照样先弹确认卡片。

    没有它，AI 把写操作包装成「界面动作」就能绕过铁律 2。
    """
    spec = ToolSpec(
        "ui_write_probe", "假装是个会改数据的界面动作", {"type": "object", "properties": {}},
        lambda conn, args: "不该被调用", False, surface="ui", ui_action="probe")
    monkeypatch.setitem(TOOLS, "ui_write_probe", spec)

    svc, _ = make_service(tmp_path)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[_call("ui_write_probe", {})]),
        ChatResult(content="做完了"),
    ]))
    sid = svc.create_session("测试")
    ev = Events()
    state = svc.run_turn(sid, "干那件事", ev)

    # 第一步：弹确认卡，**不是** ui_action
    assert state is not None and state.awaiting_kind == "confirm"
    assert "confirm_required" in ev.kinds()
    assert "ui_action" not in ev.kinds()

    # 第二步：确认之后才抛 ui_action，并继续挂起等 UI 执行
    state2 = svc.resume(state, True, ev)
    assert state2 is not None and state2.awaiting_kind == "ui_action"
    assert ev.last("ui_action")["action"] == "probe"

    # 第三步：UI 回结果，本轮才走完
    assert svc.resume(state2, True, ev, result="已执行") is None
    assert ev.last("done") == "做完了"


def test_ui_write_cancelled_never_reaches_ui(tmp_path, monkeypatch):
    """确认卡点了取消 → 界面动作根本不该发出去。"""
    spec = ToolSpec(
        "ui_write_probe", "假装是个会改数据的界面动作", {"type": "object", "properties": {}},
        lambda conn, args: "不该被调用", False, surface="ui", ui_action="probe")
    monkeypatch.setitem(TOOLS, "ui_write_probe", spec)

    svc, _ = make_service(tmp_path)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[_call("ui_write_probe", {})]),
        ChatResult(content="那就算了"),
    ]))
    sid = svc.create_session("测试")
    ev = Events()
    state = svc.run_turn(sid, "干那件事", ev)

    assert svc.resume(state, False, ev) is None
    assert "ui_action" not in ev.kinds()
    tool_msgs = [m for m in state.messages if m.get("role") == "tool"]
    assert "取消" in tool_msgs[-1]["content"]


def test_ui_handlers_are_never_executed(tmp_path, monkeypatch):
    """surface="ui" 的 handler 永远不该被后台调用（工作线程禁碰控件）。"""
    called: list[str] = []

    def _boom(conn, args):
        called.append("handler")
        return "不该执行"

    spec = ToolSpec("ui_nav_probe", "纯导航", {"type": "object", "properties": {}},
                    _boom, True, surface="ui", ui_action="probe")
    monkeypatch.setitem(TOOLS, "ui_nav_probe", spec)

    svc, _ = make_service(tmp_path)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[_call("ui_nav_probe", {})]),
        ChatResult(content="好"),
    ]))
    sid = svc.create_session("测试")
    ev = Events()
    state = svc.run_turn(sid, "去那儿", ev)
    svc.resume(state, True, ev, result="已打开")
    assert called == []


# ---------------------------------------------------------------- 兼容性

def test_legacy_resume_signature_unchanged(tmp_path, monkeypatch):
    """`svc.resume(state, True, ev)` 这种既有位置调用必须一字不改地继续可用。"""
    svc, _ = make_service(tmp_path)
    # 2026-11-05 起提议知识页（只新增）直接做，这里换成要确认的删待办
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[_call("todo_delete", {"ids": ["t1"]})]),
        ChatResult(content="记好了"),
    ]))
    sid = svc.create_session("测试")
    ev = Events()
    state = svc.run_turn(sid, "删掉那条待办", ev)
    assert state is not None and state.awaiting_kind == "confirm"
    assert svc.resume(state, True, ev) is None       # 三个位置参数，老写法
    assert ev.last("done") == "记好了"


def test_ui_tools_declared_consistently():
    """所有 surface="ui" 的工具都必须给 ui_action 名，且 data 类不许给。"""
    for spec in TOOLS.values():
        if spec.surface == "ui":
            assert spec.ui_action, f"{spec.name} 是界面动作却没写 ui_action"
        else:
            assert not spec.ui_action, f"{spec.name} 不是界面动作却写了 ui_action"


@every_row("name", ["open_page", "show_check_errors", "open_order", "focus_dict"])
def test_ui_tools_registered(name):
    assert name in TOOLS
    assert TOOLS[name].surface == "ui"
    assert TOOLS[name].readonly is True      # 目前四条全是纯导航


# ---------------------------------------------------------------- 动作翻译表

def test_resolve_maps_actions():
    from activity.ui_actions import resolve

    assert resolve("open_page", {"page": "check"}) == ("check", {}, "")
    page, params, err = resolve("show_check_errors", {"severity": "error"})
    assert (page, err) == ("check", "")
    assert params["severity"] == "error"

    page, params, err = resolve("focus_dict", {"tab": "normalize", "keyword": "夹胶"})
    assert page == "dict" and params == {"focus": "normalize", "keyword": "夹胶"}

    # 2026-09-24 并页：关于成了设置页左边的一组，open_page about 落到那里
    assert resolve("open_page", {"page": "about"}) == ("settings", {"focus": "about"}, "")


def test_resolve_rejects_unknown_and_says_why():
    """不认识的页面/动作要如实说，不静默跳到别处装作成功（铁律 3）。"""
    from activity.ui_actions import resolve

    page, _, err = resolve("open_page", {"page": "生产排程"})
    assert page == "" and "没有叫" in err and "orders" in err

    page, _, err = resolve("teleport", {})
    assert page == "" and "不支持" in err

    page, _, err = resolve("open_order", {})
    assert page == "" and "没给" in err

    page, _, err = resolve("focus_dict", {"tab": "别的"})
    # 2026-08-30 起词典页有三个页签（话术库/归一词典/AI 规矩）；2026-09-26 加第四个「公司知识」（pages）
    # 2026-10-08 话术库撤了：剩四个（remarks 老名字照收，落到 AI 规矩）；2026-10-26 加「行业通识」（industry），
    # 五个；2026-12-11 加「原件」（originals），六个
    assert page == "" and "六个页签" in err and "skills" in err and "pages" in err and "industry" in err
    page, params, err = resolve("focus_dict", {"tab": "industry"})
    assert (page, params, err) == ("dict", {"focus": "industry"}, "")
    page, params, err = resolve("focus_dict", {"tab": "remarks"})
    assert (page, params, err) == ("dict", {"focus": "remarks"}, "")


def test_no_action_can_mark_a_stage_done():
    """AI 不能自主推进阶段——动作表里不许出现这类动作（拍板留档）。"""
    from activity import ui_actions

    src = Path(ui_actions.__file__).read_text(encoding="utf-8")
    for banned in ("stage_done", "mark_stage", "complete_stage", "advance_stage"):
        assert banned not in src
