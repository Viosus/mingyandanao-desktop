"""明言AI 固定开销瘦身（2026-10-06）：工具按需分组、用法随组下发、用量记账、随这句话变的提示挪到后面。

用户拍板：「对话工具按需分组是要做的」「现在比较重要的是做一个固定开销的瘦身」「先全交给模型自己打开」。
当天真 qwen 实测一句「你好」的输入 10916 token，四分之三是 49 个工具的说明。

锁的是：
- 每个工具恰好在一处（常驻或某一组），常驻表与组表不许漏、不许重；
- 一轮开头只发常驻的；模型调 open_tools 打开一组，下一次调用就带上那一组、结果里有那一组的用法；
- 模型直接调了没打开的组里的工具：替它打开，这一次照常走（写操作照样弹确认卡片）；
- 用过的组在同一个对话里接着开几轮（`tool_groups.carry_turns`），并把用法重新交一遍；
- 维护模式开轮就开着「知识库与规则」；
- 提示词末尾「## 工具组：」几节不进常驻的那一段；
- 规则与知识页摆在用户这句话前面，不拼进第一条 system（前缀缓存）；
- 平台回的 usage 收进 ChatResult、记进 `<data_root>/对话用量记录.log`。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bll.ai.chat_service as cs
from bll.ai import llm_client, tools, usage_log
from bll.ai.llm_client import ChatResult, ToolCall
from bll.store import db


def _names(schemas) -> list[str]:
    return [t["function"]["name"] for t in schemas]


class Recorder:
    """假模型：按顺序吐结果，并记下每次调用收到的 messages 与工具名单。"""

    def __init__(self, responses):
        self.queue = list(responses)
        self.calls: list[dict] = []

    def __call__(self, messages, **kwargs):
        self.calls.append({"messages": [dict(m) for m in messages],
                           "tools": _names(kwargs.get("tools") or [])})
        return self.queue.pop(0)


def _service(tmp_path):
    db_path = str(tmp_path / "groups.db")
    db.connect(db_path).close()
    return cs.ChatService(db_path=db_path)


def _events():
    items = []
    return items, (lambda kind, payload: items.append((kind, payload)))


# ---------------------------------------------------------------- 分组表本身

def test_every_tool_is_in_exactly_one_place() -> None:
    placed = list(tools.CORE_TOOLS) + [n for _zh, _what, ns in tools.TOOL_GROUPS.values() for n in ns]
    assert sorted(placed) == sorted(set(placed)), "有工具同时在两处"
    assert set(placed) == set(tools.TOOLS), (
        f"漏了：{set(tools.TOOLS) - set(placed)}；多了：{set(placed) - set(tools.TOOLS)}")


def test_schemas_without_groups_still_mean_everything_and_with_groups_only_core_plus_those() -> None:
    everything = _names(tools.tool_schemas("normal"))
    core = _names(tools.tool_schemas("normal", []))
    assert set(core) <= set(tools.CORE_TOOLS) and "open_tools" in core and "read_file" in core
    assert "convert_file" not in core and "convert_file" in everything
    with_files = _names(tools.tool_schemas("normal", ["files"]))
    assert with_files[:len(core)] == core, "常驻的要排在前面、顺序不变（前缀缓存）"
    assert "convert_file" in with_files and "run_check" not in with_files


def test_open_tools_description_lists_every_group() -> None:
    desc = tools.TOOLS["open_tools"].description
    for key, (zh, _what, _ns) in tools.TOOL_GROUPS.items():
        assert key in desc and zh in desc


def test_prompt_guides_are_split_off_and_cover_the_groups() -> None:
    text = (ROOT / "config" / "prompt_chat.md").read_text(encoding="utf-8")
    head, guides = cs.split_tool_guides(text)
    assert "## 工具组：" not in head
    assert set(guides) <= set(tools.TOOL_GROUPS), f"提示词里有不存在的组：{set(guides) - set(tools.TOOL_GROUPS)}"
    for key in ("check", "files", "knowledge"):
        assert guides.get(key), f"「{key}」组没写用法"
    assert "一、**凡是涉及库里数据的问题，必须先调工具，拿到返回再回答。**" in head, "铁律一必须常驻"
    assert "open_tools" in head
    # 老机器上的覆盖文件没有那几节：整份当常驻段
    old_head, old_guides = cs.split_tool_guides("你是助手。\n铁律一。\n")
    assert old_guides == {} and "铁律一" in old_head


def test_system_prompt_keeps_out_the_guides(tmp_path) -> None:
    conn = db.connect(str(tmp_path / "p.db"))
    prompt, _fb, _asm = cs.build_system_prompt_ex(conn, "check", "normal")
    conn.close()
    assert "## 工具组：" not in prompt and "excel_set_cells" not in prompt


# ---------------------------------------------------------------- 一轮里怎么开

def test_first_call_sends_only_core_and_open_tools_brings_the_group(tmp_path, monkeypatch) -> None:
    svc = _service(tmp_path)
    fake = Recorder([
        ChatResult(tool_calls=[ToolCall("c1", "open_tools", json.dumps({"groups": ["files"]}))]),
        ChatResult(content="好的"),
    ])
    monkeypatch.setattr(cs, "chat", fake)
    sid = svc.create_session()
    events, ev = _events()
    assert svc.run_turn(sid, "把那份合同转成 Excel", ev) is None
    first, second = fake.calls
    assert "convert_file" not in first["tools"] and "open_tools" in first["tools"]
    assert "convert_file" in second["tools"]
    tool_msg = next(m for m in second["messages"] if m.get("role") == "tool")
    assert "文件转换与表格" in tool_msg["content"] and "convert_file" in tool_msg["content"]
    assert "转格式用 `convert_file`" in tool_msg["content"], "打开时要把那一组的用法交出去"
    assert ("tool_call", {"name": "open_tools", "arguments": json.dumps({"groups": ["files"]}),
                          "readonly": True}) in events


def test_unknown_group_is_said_not_guessed(tmp_path, monkeypatch) -> None:
    svc = _service(tmp_path)
    fake = Recorder([
        ChatResult(tool_calls=[ToolCall("c1", "open_tools", json.dumps({"groups": ["财务"]}))]),
        ChatResult(content="好"),
    ])
    monkeypatch.setattr(cs, "chat", fake)
    svc.run_turn(svc.create_session(), "查账", _events()[1])
    tool_msg = next(m for m in fake.calls[1]["messages"] if m.get("role") == "tool")
    assert "没有这几组：财务" in tool_msg["content"] and "customers" in tool_msg["content"]


def test_calling_a_hidden_tool_opens_its_group_and_still_goes_through_the_card(tmp_path, monkeypatch) -> None:
    svc = _service(tmp_path)
    # 2026-11-05 起 run_check（只新增一次核对记录）直接做，这里换成要确认的删待办
    fake = Recorder([ChatResult(tool_calls=[ToolCall("c1", "todo_delete", json.dumps({"ids": ["t1"]}))])])
    monkeypatch.setattr(cs, "chat", fake)
    sid = svc.create_session()
    events, ev = _events()
    state = svc.run_turn(sid, "把那条待办删了", ev)
    assert state is not None and state.awaiting_kind == "confirm", "写操作照样弹确认卡片"
    assert "todos" in state.open_groups
    assert any(k == "confirm_required" and p["name"] == "todo_delete" for k, p in events)


def test_open_only_rounds_do_not_push_the_router_to_heavy(tmp_path, monkeypatch) -> None:
    svc = _service(tmp_path)
    seen = []
    real = cs.pick_route

    def spy(text, **kw):
        seen.append(kw["rounds"])
        return real(text, **kw)

    monkeypatch.setattr(cs, "pick_route", spy)
    monkeypatch.setattr(cs, "chat", Recorder([
        ChatResult(tool_calls=[ToolCall("c1", "open_tools", json.dumps({"groups": ["remarks"]}))]),
        ChatResult(content="好"),
    ]))
    svc.run_turn(svc.create_session(), "你好", _events()[1])
    assert seen == [1, 1]


# ---------------------------------------------------------------- 跨轮

def test_used_groups_carry_over_for_a_few_turns_with_their_guide(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(cs, "_carry_turns", lambda: 2)
    svc = _service(tmp_path)
    sid = svc.create_session()
    fake = Recorder([
        ChatResult(tool_calls=[ToolCall("c1", "open_tools", json.dumps({"groups": ["check"]}))]),
        ChatResult(content="一"),
        ChatResult(content="二"), ChatResult(content="三"), ChatResult(content="四"),
    ])
    monkeypatch.setattr(cs, "chat", fake)
    for text in ("核对一下", "那第二条呢", "还有呢", "好的"):
        svc.run_turn(sid, text, _events()[1])
    turn2, turn3, turn4 = fake.calls[2], fake.calls[3], fake.calls[4]
    assert "check_files" in turn2["tools"] and "check_files" in turn3["tools"]
    assert "check_files" not in turn4["tools"], "隔了 carry_turns 轮没用就收起来"
    note = [m["content"] for m in turn2["messages"] if m.get("role") == "system"
            and "已经打开的工具组" in m.get("content", "")]
    assert note and "run_check" in note[0], "接着开着的组，用法要重新交一遍"
    assert turn2["messages"][-1] == {"role": "user", "content": "那第二条呢"}


def test_carry_is_per_session(tmp_path, monkeypatch) -> None:
    svc = _service(tmp_path)
    a, b = svc.create_session(), svc.create_session()
    fake = Recorder([
        ChatResult(tool_calls=[ToolCall("c1", "open_tools", json.dumps({"groups": ["files"]}))]),
        ChatResult(content="一"), ChatResult(content="二"),
    ])
    monkeypatch.setattr(cs, "chat", fake)
    svc.run_turn(a, "转一下", _events()[1])
    svc.run_turn(b, "你好", _events()[1])
    assert "convert_file" not in fake.calls[2]["tools"]


def test_maintenance_sessions_start_with_the_knowledge_group(tmp_path, monkeypatch) -> None:
    from bll.auth import maintenance

    monkeypatch.setattr(maintenance, "is_configured", lambda: True)
    svc = _service(tmp_path)
    sid = svc.create_session(mode="maintenance")
    fake = Recorder([ChatResult(content="好")])
    monkeypatch.setattr(cs, "chat", fake)
    svc.run_turn(sid, "看看规则", _events()[1])
    assert "skill_list" in fake.calls[0]["tools"] and "skill_confirm" in fake.calls[0]["tools"]


def test_carry_turns_has_a_code_default_when_the_yaml_section_is_missing(monkeypatch) -> None:
    from bll import config as cfg_mod

    monkeypatch.setattr(cfg_mod, "load_ai_routing_config", lambda: {"enabled": True})
    assert cs._carry_turns() == cs.CARRY_TURNS_DEFAULT == 30
    monkeypatch.setattr(cfg_mod, "load_ai_routing_config", lambda: {"tool_groups": {"carry_turns": "x"}})
    assert cs._carry_turns() == 30


# ---------------------------------------------------------------- 提示的位置

def test_knowledge_goes_right_before_the_user_line_not_into_the_first_system(tmp_path, monkeypatch) -> None:
    from bll.knowledge.assemble import Assembled

    asm = Assembled()
    asm.text = "【公司知识】冠鲁的红章写的是山东冠鲁百川"
    monkeypatch.setattr(cs, "build_system_prompt_ex",
                        lambda conn, stage, mode, **kw: ("基础提示", False, asm if kw.get("split_knowledge") else None))
    svc = _service(tmp_path)
    fake = Recorder([ChatResult(content="好")])
    monkeypatch.setattr(cs, "chat", fake)
    svc.run_turn(svc.create_session(), "冠鲁那单", _events()[1])
    msgs = fake.calls[0]["messages"]
    assert msgs[0] == {"role": "system", "content": "基础提示"}
    assert msgs[-2] == {"role": "system", "content": asm.text}
    assert msgs[-1]["role"] == "user"


def test_every_turn_tells_the_model_what_day_it_is_beijing_time(tmp_path, monkeypatch) -> None:
    """2026-10-14 真 qwen：「提醒我明天上午 9 点…」它不知道今天几号，绕了 8 轮查库推日子。
    北京时间摆在用户这句话前面（不进第一条——那一条要整段命中缓存），不存历史。"""
    from datetime import datetime, timedelta, timezone

    from bll import clock

    fixed = datetime(2026, 10, 14, 22, 46, tzinfo=timezone(timedelta(hours=8)))
    monkeypatch.setattr(clock, "now", lambda: fixed)
    svc = _service(tmp_path)
    fake = Recorder([ChatResult(content="好"), ChatResult(content="好")])
    monkeypatch.setattr(cs, "chat", fake)
    sid = svc.create_session()
    svc.run_turn(sid, "提醒我明天上午 9 点回电话", _events()[1])
    msgs = fake.calls[0]["messages"]
    notes = [m["content"] for m in msgs[1:-1] if m["role"] == "system" and "北京时间" in m["content"]]
    assert notes == ["现在是北京时间 2026-10-14 星期三 22:46。"
                     "用户说的「今天」「明天」「下周一」「月底」都按这个算，不用去库里推日子。"]
    assert "2026-10-14" not in msgs[0]["content"]
    svc.run_turn(sid, "再记一条", _events()[1])
    second = fake.calls[1]["messages"]
    assert sum("北京时间 2026-10-14" in m["content"] for m in second if m["role"] == "system") == 1


# ---------------------------------------------------------------- 用量

def test_stream_usage_is_collected(monkeypatch) -> None:
    sent = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sent.update(json.loads(request.content))
        body = (
            'data: {"choices":[{"delta":{"content":"好"},"finish_reason":null}]}\n\n'
            'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
            'data: {"choices":[],"usage":{"prompt_tokens":120,"completion_tokens":3,'
            '"prompt_tokens_details":{"cached_tokens":100}}}\n\n'
            "data: [DONE]\n\n")
        return httpx.Response(200, content=body.encode("utf-8"))

    real_client = httpx.Client
    monkeypatch.setattr(llm_client.httpx, "Client",
                        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    cfg = {"text": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                    "model": "qwen3.8-flash", "api_key": "k"}}
    got = llm_client.chat([{"role": "user", "content": "hi"}], cfg=cfg, stream_cb=lambda s: None)
    assert got.content == "好" and got.usage["prompt_tokens"] == 120
    assert usage_log.cached_tokens(got.usage) == 100
    assert sent["stream_options"] == {"include_usage": True}


def test_usage_is_logged_per_model_call_without_any_content(tmp_path, monkeypatch) -> None:
    svc = _service(tmp_path)
    monkeypatch.setattr(cs, "chat", Recorder([
        ChatResult(tool_calls=[ToolCall("c1", "db_stats", "{}")], usage={"prompt_tokens": 900}),
        ChatResult(content="库里一单没有，机密内容", usage={}),
    ]))
    svc.run_turn(svc.create_session(), "统计一下机密内容", _events()[1])
    path = usage_log.log_path()
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8-sig").splitlines()]
    assert [r["第几次调用"] for r in rows] == [1, 2]
    assert rows[0]["输入token"] == 900 and rows[0]["调用的工具"] == ["db_stats"]
    assert rows[1]["用量"] == "平台没报", "没报就说没报，不当成 0"
    assert "机密内容" not in path.read_text(encoding="utf-8-sig"), "不许记用户原话与回答"


def test_usage_log_never_raises(monkeypatch) -> None:
    monkeypatch.setattr(usage_log, "log_path", lambda: Path("Z:/不存在/的/目录/x.log"))
    assert usage_log.record(session_id=1, round_no=1, model="m", profile="fast", usage={},
                            system_chars=1, tools_sent=1, tool_chars=1, groups=[], called=[]) is None
