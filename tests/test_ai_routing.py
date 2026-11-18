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

def _armed() -> dict:
    """随包口径的词表与阈值，外加一个快模型名——下面几条测的是判法本身（2026-11-17 起随包口径把分流关了，见下一条）。"""
    return dict(_cfg(), fast_model="快模型")


def test_shipped_config_sends_everything_to_the_text_model() -> None:
    """2026-11-17 换 qwen4：百炼上只有 qwen4-max、没有 flash，简单问题比过 qwen4-max 不比 qwen3.8-flash 差，
    随包口径把快模型留空 = 分流关掉、一律用 llm.yaml 的 text.model（词表与阈值照留，哪天有了快模型填上就开）。"""
    cfg = _cfg()
    assert cfg.get("enabled") is True
    assert cfg.get("fast_model") == ""
    route = pick_route("你好", rounds=1, cfg=cfg)
    assert route.model == "" and route.profile == HEAVY


def test_simple_questions_go_fast() -> None:
    for text in ("JX260801004 是哪个客户的", "现在几张任务单", "你好", "打开订单页"):
        route = pick_route(text, rounds=1, cfg=_armed())
        assert route.profile == FAST, f"「{text}」不该走强模型（{route.why}）"


def test_the_three_named_categories_go_heavy() -> None:
    """用户点名的三类：核对、转格式、调查出文档。"""
    for text in ("帮我核对一下这一单",
                 "把这份料单转成 Excel",
                 "这个客户的历史订单调查一下，出个文档"):
        route = pick_route(text, rounds=1, cfg=_armed())
        assert route.profile == HEAVY, f"「{text}」该走强模型，实际 {route.why}"


def test_money_questions_go_heavy() -> None:
    """财务上给错数比不给数严重（CLAUDE.md），钱的问题一律强模型。"""
    assert pick_route("河北金昌达还欠多少钱，应收多少", rounds=1, cfg=_armed()).profile == HEAVY


def test_long_requests_go_heavy() -> None:
    cfg = _armed()
    short, long_ = "这单什么时候交货", "这单什么时候交货" * 40
    assert pick_route(short, rounds=1, cfg=cfg).profile == FAST
    assert pick_route(long_, rounds=1, cfg=cfg).profile == HEAVY


# ---------------------------------------------------------------- 升级是单向的

def test_escalates_after_enough_tool_rounds() -> None:
    cfg = _armed()
    rounds = int(cfg["heavy_tool_rounds"])
    assert pick_route("这单什么时候交货", rounds=rounds - 1, cfg=cfg).profile == FAST
    assert pick_route("这单什么时候交货", rounds=rounds, cfg=cfg).profile == HEAVY


def test_escalates_once_a_heavy_tool_was_used() -> None:
    cfg = _armed()
    assert pick_route("这单什么时候交货", rounds=1, cfg=cfg).profile == FAST
    assert pick_route("这单什么时候交货", rounds=1, cfg=cfg,
                      tools_used=["get_order", "get_check_report"]).profile == HEAVY


def test_maintenance_sessions_go_heavy() -> None:
    """改本厂规矩要看全册，不给快模型做。"""
    assert pick_route("看看规矩", rounds=1, mode="maintenance", cfg=_armed()).profile == HEAVY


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


# ---------------------------------------------------------------- 口径读不进来时不许静默走快模型（2026-09-13）

def test_all_signals_blind_falls_back_to_heavy_and_says_so() -> None:
    """四个判据一个都没配 = 分流形同虚设，这时候**不能**默默走快模型。

    2026-09-13 审计出来的：四个信号原先各自「缺了就当关掉」——词表取不到是空表、
    阈值取不到是 0 而 `min_rounds > 0` 又把 0 当不启用。于是
    `<data_root>/config/ai_routing.yaml` 只要被写成半份（现场只想改个 fast_model
    就只写了那一行），**所有问题都会走快模型**，包括用户点名要走强模型的核对、
    转格式、出文档，而且不报错、不记日志、界面上毫无异样。
    往贵但对的那边倒，并让调用方说一声（口径同提示词兜底那条旁白）。
    """
    half = {"enabled": True, "fast_model": "qwen3.8-flash"}      # 现场只改了这一行
    route = pick_route("帮我核对一下这一单", rounds=1, cfg=half)
    assert route.profile == HEAVY
    assert route.degraded is True
    assert "没读进来" in route.why


def test_one_armed_signal_is_enough_to_not_be_degraded() -> None:
    """只要还有一个判据在，就按正常分流走，别把「配得少」当成「没配」。"""
    cfg = {"enabled": True, "fast_model": "qwen3.8-flash", "heavy_keywords": ["核对"]}
    assert pick_route("帮我核对一下", rounds=1, cfg=cfg).profile == HEAVY
    simple = pick_route("这单什么时候交货", rounds=1, cfg=cfg)
    assert simple.profile == FAST and simple.degraded is False


def test_blank_entries_do_not_count_as_armed() -> None:
    """词表里全是空串 = 等于没配，别被「键在那儿」骗过去。"""
    cfg = {"enabled": True, "fast_model": "f", "heavy_keywords": ["", "  "],
           "heavy_tools": [], "heavy_tool_rounds": 0, "heavy_min_chars": 0}
    assert pick_route("随便问问", rounds=1, cfg=cfg).degraded is True


def test_shipped_config_is_not_degraded() -> None:
    """随包发布的那份口径必须是武装着的——这条一红就说明模板被改坏了。"""
    assert pick_route("随便问问", rounds=1, cfg=_cfg()).degraded is False


def test_turn_routes_heavy_when_routing_config_is_blind_without_a_notice(tmp_path, monkeypatch) -> None:
    """降级时两轮都走强模型。原先第一轮在对话里说一句「分流口径没读进来……」，2026-10-15 用户「不要出现任何
    关于ai的工作状况的提醒文字」，那句旁白删了（只进 [route] 日志）。"""
    import bll.ai.router as router_mod

    svc = _service(tmp_path)
    monkeypatch.setattr(router_mod, "_load_cfg",
                        lambda: {"enabled": True, "fast_model": "qwen3.8-flash"})
    seen: list = []
    monkeypatch.setattr(cs, "chat", _capture([
        ChatResult(tool_calls=[ToolCall("c1", "db_stats", "{}")]),
        ChatResult(content="好"),
    ], seen))
    events: list = []
    svc.run_turn(svc.create_session(), "这单什么时候交货",
                 lambda k, p: events.append((k, p)))

    notices = [p for k, p in events if k == "notice" and "分流口径" in str(p)]
    assert notices == [], f"不该再在对话里说，实际 {notices}"
    assert seen == ["", ""], "降级时两轮都该走强模型（heavy_model 留空 = llm.yaml 的主力模型）"
