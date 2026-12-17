"""明言AI 能联网查（2026-10-12 用户：「现在的ai会话窗口里面你没法问一些网上可以查到的东西，比如美国的ASTM标准。
不要把它做成不能联网的agent」）。

锁的是：
- `llm_client.chat(extra=…)` 浅合并进请求顶层：`enable_search` / `search_options.forced_search` 在顶层，
  `model` / `messages` / `tools` / `stream` 不被 extra 顶掉；
- `web_tools.search` 的三道闸：mock 配置 → 「没有查」且零 HTTP；`ai_routing.yaml` 关着 → 拒；text 段不是百炼 → 拒；
- 策略只认 max / turbo（缺省 max）、内层调用关思考链，`recency_days` 落到 7 / 30 / 180 / 365；
- `LlmError` 的中文原因当工具结果交回去（不抛）；结果带头一行、截到上限；
- `needs_db=False` 的工具在库连不上（DbUnavailable）时照样跑，`needs_db=True` 的照旧回「要读数据库」；
- `web_search` 常驻、只读、有中文名「联网查」、在 `heavy_tools` 里；
- 提示词第十一条含 `web_search` 与「来自网上」，第一条铁律原文仍在头部；`retrieve.AUTO_HEAD` 提到 web_search；
- 用量照 `对话用量记录.log` 记一笔（档「web_search」），不记问的那句话。

全程零联网：`_post_once` 打桩，mock 那条路连 httpx.Client 都不许构造。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bll.ai.chat_service as cs
from bll import config as cfg_mod
from bll.ai import llm_client, tools, usage_log, web_tools
from bll.ai.llm_client import ChatResult, LlmError, ToolCall
from bll.ai.tools import ToolContext, ToolSpec
from bll.store import db
from bll.store.dbapi import DbUnavailable

BAILIAN = {"mock": False, "text": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                                    "model": "qwen3.8-max", "api_key": "sk-x"}}
DEEPSEEK = {"mock": False, "text": {"base_url": "https://api.deepseek.com/v1",
                                     "model": "deepseek-chat", "api_key": "sk-y"}}
ANSWER = "ASTM C1048 是美国的热处理平板玻璃标准。来源：ASTM 官网 https://www.astm.org/c1048 。"


def _routing(monkeypatch, enabled=True, strategy="max") -> None:
    monkeypatch.setattr(cfg_mod, "load_ai_routing_config",
                        lambda: {"web_search": {"enabled": enabled, "strategy": strategy}})


def _capture(monkeypatch, content=ANSWER, usage=None, finish="stop"):
    """假 `_post_once`：记下请求体，吐一条固定回答。"""
    seen: dict = {"calls": 0}

    def fake_post(base_url, api_key, payload, timeout_s, use_vision, t0, should_stop=None):
        seen["calls"] += 1
        seen["base_url"] = base_url
        seen["payload"] = json.loads(json.dumps(payload, ensure_ascii=False))
        seen["should_stop"] = should_stop
        return ChatResult(content=content, finish_reason=finish, usage=dict(usage or {}))

    monkeypatch.setattr(llm_client, "_post_once", fake_post)
    return seen


def _no_http(monkeypatch) -> None:
    def boom(*a, **k):
        raise AssertionError("这条路不许碰网络")

    monkeypatch.setattr(llm_client.httpx, "Client", boom)
    monkeypatch.setattr(llm_client, "_post_once", boom)
    monkeypatch.setattr(llm_client, "_post_stream", boom)


# ---------------------------------------------------------------- extra 合并进请求顶层

def test_search_flags_ride_on_the_top_level_of_the_payload(monkeypatch) -> None:
    _routing(monkeypatch)
    seen = _capture(monkeypatch)
    out = web_tools.search("ASTM C1048 是什么", cfg=BAILIAN)
    payload = seen["payload"]
    assert payload["enable_search"] is True
    assert payload["search_options"] == {"forced_search": True, "search_strategy": "max"}
    assert payload.get("enable_thinking") is False
    assert "freshness" not in payload["search_options"], "没给 recency_days 就不限时效"
    assert payload["model"] == "qwen3.8-max" and "tools" not in payload and "stream" not in payload
    assert payload["messages"][0]["role"] == "system" and "出自哪份资料" in payload["messages"][0]["content"]
    assert payload["messages"][-1] == {"role": "user", "content": "ASTM C1048 是什么"}
    assert seen["base_url"].startswith("https://dashscope.aliyuncs.com")
    assert out.startswith(web_tools.HEAD) and "https://www.astm.org/c1048" in out


def test_extra_never_overrides_what_chat_writes_itself(monkeypatch) -> None:
    seen = _capture(monkeypatch)
    messages = [{"role": "user", "content": "x"}]
    llm_client.chat(messages, cfg=BAILIAN, tools=[{"type": "function", "function": {"name": "a"}}],
                    extra={"model": "别的", "messages": [], "tools": [], "stream": True,
                           "stream_options": {"include_usage": False}, "response_format": {"type": "x"},
                           "temperature": 1.5, "enable_search": True})
    payload = seen["payload"]
    assert payload["model"] == "qwen3.8-max"
    assert payload["messages"] == messages
    assert payload["tools"] == [{"type": "function", "function": {"name": "a"}}]
    assert "stream" not in payload and "stream_options" not in payload and "response_format" not in payload
    assert payload["temperature"] == 0.2
    assert payload["enable_search"] is True


def test_no_extra_leaves_the_payload_exactly_as_before(monkeypatch) -> None:
    seen = _capture(monkeypatch)
    llm_client.chat([{"role": "user", "content": "x"}], cfg=BAILIAN)
    # max_tokens 是 2026-10-24（3629795）起每次都显式发到服务上限的，不算 extra 带进来的字段
    assert set(seen["payload"]) == {"model", "messages", "temperature", "max_tokens"}


# ---------------------------------------------------------------- 策略与时效

def test_strategy_max_and_freshness_mapping(monkeypatch) -> None:
    _routing(monkeypatch, strategy="max")
    seen = _capture(monkeypatch)
    web_tools.search("最近的玻璃行情", recency_days=10, cfg=BAILIAN)
    assert seen["payload"]["search_options"] == {"forced_search": True, "search_strategy": "max",
                                                 "freshness": 30}


def test_unknown_strategy_falls_back_to_max(monkeypatch) -> None:
    _routing(monkeypatch, strategy="agent")
    assert web_tools.settings()["strategy"] == "max"
    seen = _capture(monkeypatch)
    web_tools.search("x", cfg=BAILIAN)
    assert seen["payload"]["search_options"]["search_strategy"] == "max"


@pytest.mark.parametrize("days,expected", [
    (1, 7), (7, 7), (8, 30), (30, 30), (31, 180), (180, 180), (181, 365), (1000, 365),
    (0, None), (-3, None), (None, None), ("x", None), ("20", 30),
])
def test_recency_days_land_on_the_platform_steps(days, expected) -> None:
    assert web_tools.freshness_for(days) == expected


def test_settings_have_code_defaults_when_the_yaml_section_is_missing(monkeypatch) -> None:
    monkeypatch.setattr(cfg_mod, "load_ai_routing_config", lambda: {"enabled": True})
    assert web_tools.settings() == {"enabled": True, "strategy": "max"} == web_tools.DEFAULTS
    monkeypatch.setattr(cfg_mod, "load_ai_routing_config", lambda: {"web_search": "坏的"})
    assert web_tools.settings() == web_tools.DEFAULTS
    monkeypatch.setattr(cfg_mod, "load_ai_routing_config", lambda: {"web_search": {"enabled": "false"}})
    assert web_tools.settings()["enabled"] is False


def test_example_yaml_declares_the_section_and_lists_it_as_heavy() -> None:
    import yaml

    data = yaml.safe_load((ROOT / "config" / "ai_routing.example.yaml").read_text(encoding="utf-8"))
    assert data["web_search"] == web_tools.DEFAULTS, "模板与代码缺省要同一份（铁律 4）"
    assert "web_search" in data["heavy_tools"]


# ---------------------------------------------------------------- 三道闸

def test_mock_config_says_so_and_touches_no_network(monkeypatch) -> None:
    _routing(monkeypatch)
    _no_http(monkeypatch)
    assert web_tools.search("ASTM", cfg={"mock": True}) == web_tools.SAID_MOCK
    # 不传 cfg 走 conftest 钉死的 mock 配置：handler 那条路同样一个字节不发
    out = tools.TOOLS["web_search"].handler(None, {"query": "ASTM"},
                                            ToolContext(session_id=1, mode="normal", source_ref="s"))
    assert out == web_tools.SAID_MOCK


def test_non_bailian_backend_refuses_without_calling(monkeypatch) -> None:
    _routing(monkeypatch)
    _no_http(monkeypatch)
    assert web_tools.search("ASTM", cfg=DEEPSEEK) == web_tools.SAID_HOST
    assert web_tools.host_supports_search("https://dashscope.aliyuncs.com/compatible-mode/v1")
    assert web_tools.host_supports_search("https://x.dashscope.aliyuncs.com/v1")
    assert not web_tools.host_supports_search("https://dashscope.aliyuncs.com.evil.com/v1")
    assert not web_tools.host_supports_search("https://api.deepseek.com/v1")
    assert not web_tools.host_supports_search("")


def test_switched_off_in_yaml_refuses_without_calling(monkeypatch) -> None:
    _routing(monkeypatch, enabled=False)
    _no_http(monkeypatch)
    assert web_tools.search("ASTM", cfg=BAILIAN) == web_tools.SAID_OFF


def test_empty_query_is_rejected_before_anything() -> None:
    assert "query" in web_tools.search("   ", cfg=BAILIAN)


# ---------------------------------------------------------------- 结果与出错

def test_llm_error_comes_back_as_a_chinese_reason_not_an_exception(monkeypatch) -> None:
    _routing(monkeypatch)

    def fail(*a, **k):
        raise LlmError("连不上模型服务（网络不通或服务不可用）")

    monkeypatch.setattr(llm_client, "_post_once", fail)
    out = web_tools.search("ASTM", cfg=BAILIAN)
    assert out.startswith("联网搜索没查成：") and "连不上模型服务" in out


def test_result_is_headed_sanitized_and_clipped(monkeypatch) -> None:
    _routing(monkeypatch)
    long = "**要点** " + "甲" * (web_tools.MAX_CHARS + 50)
    _capture(monkeypatch, content=long)
    out = web_tools.search("x", cfg=BAILIAN)
    assert out.startswith(web_tools.HEAD + "\n")
    assert "**" not in out, "交回去的也过一遍净化，别把 Markdown 记号带进工具条"
    body = out.split("\n", 1)[1]
    assert body.startswith("要点") and f"超过 {web_tools.MAX_CHARS} 字" in body
    assert len(body) < web_tools.MAX_CHARS + 60


def test_stopped_and_empty_replies_are_said_plainly(monkeypatch) -> None:
    _routing(monkeypatch)
    _capture(monkeypatch, content="", finish="stopped")
    assert web_tools.search("x", cfg=BAILIAN) == web_tools.SAID_STOPPED
    _capture(monkeypatch, content="   ")
    assert web_tools.search("x", cfg=BAILIAN) == web_tools.SAID_EMPTY


def test_handler_passes_should_stop_and_logs_usage_without_the_question(tmp_path, monkeypatch) -> None:
    _routing(monkeypatch)
    seen = _capture(monkeypatch, usage={"prompt_tokens": 321, "completion_tokens": 45})
    monkeypatch.setattr(llm_client, "load_llm_config", lambda: BAILIAN)
    log = tmp_path / "用量.log"
    monkeypatch.setattr(usage_log, "log_path", lambda: log)
    stop = lambda: False  # noqa: E731
    ctx = ToolContext(session_id=7, mode="normal", source_ref="session:7/turn:1", should_stop=stop)
    out = tools.TOOLS["web_search"].handler(None, {"query": "机密问题 ASTM C1048", "recency_days": 3}, ctx)
    assert out.startswith(web_tools.HEAD)
    assert seen["should_stop"] is stop
    assert seen["payload"]["search_options"]["freshness"] == 7
    rows = [json.loads(x) for x in log.read_text(encoding="utf-8-sig").splitlines()]
    assert rows[-1]["档"] == "web_search" and rows[-1]["对话"] == 7
    assert rows[-1]["输入token"] == 321 and rows[-1]["模型"] == "qwen3.8-max"
    assert "机密问题" not in log.read_text(encoding="utf-8-sig"), "用量日志不记问的那句话"


# ---------------------------------------------------------------- needs_db=False：库连不上照样跑

def _service(tmp_path):
    db_path = str(tmp_path / "web.db")
    db.connect(db_path).close()
    return cs.ChatService(db_path=db_path)


def test_a_tool_that_needs_no_db_runs_while_the_db_is_unreachable(tmp_path, monkeypatch) -> None:
    svc = _service(tmp_path)

    def down():
        raise DbUnavailable("数据根目录 X 不存在——连不上公司数据库")

    monkeypatch.setattr(svc, "_connect", down)
    monkeypatch.setitem(tools.TOOLS, "nodb_probe", ToolSpec(
        "nodb_probe", "探针", {"type": "object", "properties": {}},
        lambda conn, args, ctx: f"ok conn={conn!r} session={ctx.session_id}", True,
        needs_ctx=True, needs_db=False))
    monkeypatch.setitem(tools.TOOLS, "db_probe", ToolSpec(
        "db_probe", "探针", {"type": "object", "properties": {}}, lambda conn, args: "不该走到", True))
    assert svc._exec_tool(ToolCall("c1", "nodb_probe", "{}"), None) == "ok conn=None session=0"
    said = svc._exec_tool(ToolCall("c2", "db_probe", "{}"), None)
    assert said.startswith("现在读不了数据库：数据根目录 X 不存在") and "db_probe" in said, "要库的工具照旧说连不上"
    # 真的那一个：库连不上时联网查走到了自己的闸门（mock 配置 → 没有查），而不是「要读数据库」
    out = svc._exec_tool(ToolCall("c3", "web_search", json.dumps({"query": "ASTM"})), None)
    assert out == web_tools.SAID_MOCK


#: 不碰库的工具（2026-10-14 起多了待办与明言大脑客户 / 会话记录那几个：待办存在本机文件、那两页的数据在明言大脑服务器上；
#: 2026-12-12 起多了「看屏幕上的页面」：读的是壳层这一轮交来的那一份）
_NO_DB = {"web_search", "screen_read", "todo_list", "todo_add", "todo_update", "todo_delete",
          "brain_customers", "brain_customer", "brain_meetings", "brain_meeting",
          "brain_customer_delete", "brain_meeting_delete",
          "brain_customer_create", "brain_customer_update",
          # 2026-12-14 读 ERP（`bll/ai/erp_tools.py`）：读的是 ERP，不开库连接
          "erp_orders", "erp_order_lines", "erp_rebate", "erp_rebate_file",
          # 2026-12-17 ERP 中转库（`bll/ai/relay_tools.py`）：连的是中转库，不开公司库连接
          "relay_tables", "relay_query", "relay_export",
          # 2026-12-15 摆选项（`bll/ai/agent_tools.ask_choices`）：只往对话里交几个选项
          "ask_choices"}


def test_tool_spec_default_still_needs_the_db() -> None:
    assert ToolSpec.needs_db is True
    assert all(spec.needs_db for name, spec in tools.TOOLS.items() if name not in _NO_DB)
    assert not any(tools.TOOLS[name].needs_db for name in _NO_DB)


# ---------------------------------------------------------------- 登记：常驻、只读、有名字

def test_web_search_is_resident_readonly_and_has_a_chinese_name() -> None:
    from ui.widgets.chat_bubbles import ToolStrip

    spec = tools.TOOLS["web_search"]
    assert spec.readonly and spec.needs_ctx and spec.needs_db is False and spec.surface == "data"
    assert spec.parameters["required"] == ["query"]
    assert set(spec.parameters["properties"]) == {"query", "recency_days"}
    assert "ASTM" in spec.description and "来源" in spec.description and "search_reference" in spec.description
    assert "web_search" in tools.CORE_TOOLS and tools.group_of("web_search") == ""
    assert "web_search" in [t["function"]["name"] for t in tools.tool_schemas("normal", [])]
    assert "联网查" in tools.TOOLS["open_tools"].description
    assert ToolStrip._NAME_ZH["web_search"] == "联网查"                      # noqa: SLF001
    # 15（2026-10-06）− kb_search（10-08 删）+ app_guide（10-11）+ web_search（10-12）+ search_files（10-14）
    # + screen_read（12-12）+ assistant_offer（12-14）+ ask_choices（12-15）= 20；文档里「常驻 N 个」照这个数
    assert len(tools.CORE_TOOLS) == 20


# ---------------------------------------------------------------- 提示词

def test_prompt_rule_eleven_sends_missing_standards_to_the_web_and_rule_one_is_untouched() -> None:
    text = (ROOT / "config" / "prompt_chat.md").read_text(encoding="utf-8")
    head = text.split("【输出格式", 1)[0]
    assert head.index("一、**凡是涉及库里数据的问题，必须先调工具，拿到返回再回答。**") < head.index("\n二、")
    eleven = head.split("\n十一、", 1)[1]
    assert "web_search" in eleven and "来自网上" in eleven and "search_reference" in eleven
    assert "ASTM" in eleven and "不许凭记忆" in eleven and "两边都查不到" in eleven
    assert "就说没有收录" not in eleven, "旧的那句「资料库里没有就说没有收录」要换掉"
    assert "联网查" in text.split("【工具分组】", 1)[1].split("## 工具组：", 1)[0]


def test_auto_head_points_missing_standards_to_web_search() -> None:
    from bll.knowledge import retrieve

    assert "web_search" in retrieve.AUTO_HEAD and "web_search" in retrieve.AUTO_HEAD_SEMANTIC
    assert retrieve.AUTO_HEAD.startswith("〔") and retrieve.AUTO_HEAD.endswith("〕")
