"""对话分流与回答长度的口径锁定（2026-09-11 用户拍板）。

用户原话：「长难问题，比如要求核对、要求转格式、要求做调查出文档等使用 qwen3.8-max，
其余简单问题使用 qwen3.8-flash」「约束 ai 的回答长度，越简洁明了的回答越好」。

这里锁三件事：
1. 用户**点名的那三类**（核对 / 转格式 / 调查出文档）在**随包发布的那份口径文件**上
   必须判成长难——不是测一个我们自己造的配置，那样测了等于没测；
2. 分流只换模型名，**不换服务商与 key**（数据口径只授权了两家）；
3. 没配快模型的老机器行为与分流之前逐字相同（零影响）。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bll.ai.chat_service as cs
from bll.ai.llm_client import ChatResult, ToolCall
from bll.ai.router import FAST, HEAVY, pick_route
from bll.config import load_ai_routing_config
from bll.store import db


def _cfg() -> dict:
    """随包发布的真口径（测试跑的就是现场跑的那份）。"""
    return load_ai_routing_config()


# ---------------------------------------------------------------- 词表口径

def test_shipped_config_is_enabled_with_a_fast_model() -> None:
    cfg = _cfg()
    assert cfg.get("enabled") is True
    assert cfg.get("fast_model"), "缺省口径里必须有快模型，否则分流等于没开"


def test_simple_questions_go_fast() -> None:
    for text in ("JX260801004 是哪个客户的", "现在几张任务单", "你好", "打开订单页"):
        route = pick_route(text, rounds=1, cfg=_cfg())
        assert route.profile == FAST, f"「{text}」不该走强模型（{route.why}）"


def test_the_three_named_categories_go_heavy() -> None:
    """用户点名的三类：核对、转格式、调查出文档。"""
    for text in ("帮我核对一下这一单",
                 "把这份料单转成 Excel",
                 "这个客户的历史订单调查一下，出个文档"):
        route = pick_route(text, rounds=1, cfg=_cfg())
        assert route.profile == HEAVY, f"「{text}」该走强模型，实际 {route.why}"


def test_money_questions_go_heavy() -> None:
    """财务上给错数比不给数严重（CLAUDE.md），钱的问题一律强模型。"""
    assert pick_route("河北金昌达还欠多少钱，应收多少", rounds=1, cfg=_cfg()).profile == HEAVY


def test_long_requests_go_heavy() -> None:
    cfg = _cfg()
    short, long_ = "这单什么时候交货", "这单什么时候交货" * 40
    assert pick_route(short, rounds=1, cfg=cfg).profile == FAST
    assert pick_route(long_, rounds=1, cfg=cfg).profile == HEAVY


# ---------------------------------------------------------------- 升级是单向的

def test_escalates_after_enough_tool_rounds() -> None:
    cfg = _cfg()
    rounds = int(cfg["heavy_tool_rounds"])
    assert pick_route("这单什么时候交货", rounds=rounds - 1, cfg=cfg).profile == FAST
    assert pick_route("这单什么时候交货", rounds=rounds, cfg=cfg).profile == HEAVY


def test_escalates_once_a_heavy_tool_was_used() -> None:
    cfg = _cfg()
    assert pick_route("这单什么时候交货", rounds=1, cfg=cfg).profile == FAST
    assert pick_route("这单什么时候交货", rounds=1, cfg=cfg,
                      tools_used=["get_order", "get_check_report"]).profile == HEAVY


def test_maintenance_sessions_go_heavy() -> None:
    """改本厂规矩要看全册，不给快模型做。"""
    assert pick_route("看看规矩", rounds=1, mode="maintenance", cfg=_cfg()).profile == HEAVY


# ---------------------------------------------------------------- 关掉时零影响

def test_no_fast_model_means_no_override() -> None:
    """老机器（没有这份配置 / 没填快模型）：model 给空串 = 用 llm.yaml 的 text.model。"""
    for cfg in ({}, {"enabled": True, "fast_model": ""}, {"enabled": False, "fast_model": "x"}):
        route = pick_route("随便问问", rounds=1, cfg=cfg)
        assert route.model == "", route.why
        assert route.profile == HEAVY


def test_heavy_model_blank_means_use_llm_yaml() -> None:
    """heavy_model 留空 = 不覆盖，换主力模型只改 llm.yaml 一处。"""
    cfg = dict(_cfg())
    cfg["heavy_model"] = ""
    assert pick_route("帮我核对一下", rounds=1, cfg=cfg).model == ""


# ---------------------------------------------------------------- 只换模型名，不换家

def test_model_override_changes_only_the_model(monkeypatch) -> None:
    from bll.ai import llm_client

    seen: dict = {}

    def fake_post(base_url, api_key, payload, timeout_s, use_vision, t0):
        seen.update(base_url=base_url, api_key=api_key, model=payload["model"])
        return ChatResult(content="ok")

    monkeypatch.setattr(llm_client, "_post_once", fake_post)
    cfg = {"mock": False, "text": {"base_url": "https://dashscope.example/v1",
                                   "model": "主力模型", "api_key": "sk-real"}}
    llm_client.chat([{"role": "user", "content": "x"}], cfg=cfg, model="快模型")
    assert seen == {"base_url": "https://dashscope.example/v1",
                    "api_key": "sk-real", "model": "快模型"}

    llm_client.chat([{"role": "user", "content": "x"}], cfg=cfg)
    assert seen["model"] == "主力模型", "不传 model 时必须用配置里的那个"


# ---------------------------------------------------------------- 接进对话循环

def _service(tmp_path):
    path = str(tmp_path / "routing.db")
    db.connect(path).close()
    return cs.ChatService(db_path=path, cfg={"mock": False})


def _capture(responses, seen: list):
    """记下每轮用的 model，并按脚本吐结果。"""
    queue = list(responses)

    def fake(messages, **kwargs):
        seen.append(kwargs.get("model"))
        return queue.pop(0)

    return fake


def test_simple_turn_uses_the_fast_model(tmp_path, monkeypatch) -> None:
    svc = _service(tmp_path)
    seen: list = []
    monkeypatch.setattr(cs, "chat", _capture([ChatResult(content="好")], seen))
    svc.run_turn(svc.create_session(), "这单什么时候交货", lambda k, p: None)
    assert seen == [_cfg()["fast_model"]]


def test_turn_escalates_mid_flight_after_a_heavy_tool(tmp_path, monkeypatch) -> None:
    """开头看着简单、做着做着成了长难活：第二轮起换强模型。

    这是分流最容易漏的一格——只在开头判一次，一道「有什么问题」就会让快模型去
    转述核对发现（铁律五要求一条不许省），那正是最不该省钱的地方。
    """
    svc = _service(tmp_path)
    seen: list = []
    monkeypatch.setattr(cs, "chat", _capture([
        ChatResult(tool_calls=[ToolCall("c1", "get_check_report", "{}")]),
        ChatResult(content="核对结果如下"),
    ], seen))
    svc.run_turn(svc.create_session(), "看一下情况", lambda k, p: None)
    assert seen[0] == _cfg()["fast_model"], "第一轮该是快模型"
    assert seen[1] == "", "第二轮该升级（heavy_model 留空 = 用 llm.yaml 的主力模型）"


# ---------------------------------------------------------------- 回答长度

def test_prompt_carries_the_brevity_rules() -> None:
    """长度约束写在提示词里，别被顺手删掉（2026-09-11 用户第 3 条）。"""
    text = (ROOT / "config" / "prompt_chat.md").read_text(encoding="utf-8")
    assert "【回答长度 · 越短越好】" in text
    for token in ("3 句以内", "第一句就是结论", "不要主动补充用户没问的事"):
        assert token in text, f"回答长度那一节里少了：{token}"
