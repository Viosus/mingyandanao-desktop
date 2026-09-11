"""对话分流：这一轮该用强模型还是快模型（2026-09-11 用户拍板）。

用户原话：「长难问题，比如要求核对、要求转格式、要求做调查出文档等使用 qwen3.8-max，
其余简单问题使用 qwen3.8-flash」。

为什么用**确定性规则**而不是让模型先判一次难度（铁律 1「规则 > AI」）
--------------------------------------------------------------------
让模型自评难度要多打一次网、多一次不可复现的判断，判错了也没人看得见。
这里只看四个**看得见、可复述**的信号，任一条命中就升级：

  一、维护模式会话（要改本厂规矩，得看全册）；
  二、这一轮已经调过的工具里有「重活」（跑核对、出文书、查账…）；
  三、这一轮已经跑到第几次模型调用（绕了好几轮工具的，按定义不是简单问题）；
  四、用户这句话里的关键词，以及这句话有多长。

**升级是单向的**：一轮之内只会从快升到强，不会中途降回去——信号二、三都是
随轮次单调增长的，所以一旦升级就不会再掉下来。

口径
----
- 词表与阈值全在 `config/ai_routing.yaml`（铁律 4，每轮现读，改完即生效）；
  `fast_model` 留空或 `enabled: false` = 分流整个关掉，一律用 llm.yaml 的
  `text.model`（老配置、没取到这份配置的机器，行为与分流之前逐字相同）。
- **只换模型名，不换服务商**：base_url 与 api_key 恒由 llm_client 从 llm.yaml 的
  text 段取。数据口径只授权了 DeepSeek 与阿里百炼两家，换模型名不构成新的数据去向。
- `why` 是中文人话，进日志用（`[route] …`），让「这题为什么走了快模型」可复盘。
"""

from __future__ import annotations

from dataclasses import dataclass

FAST = "fast"
HEAVY = "heavy"


@dataclass(frozen=True)
class Route:
    """这一轮的选型结果。"""

    #: 传给 llm_client.chat 的 model 覆盖值。**空串 = 不覆盖**，用 llm.yaml 的 text.model。
    model: str
    #: fast / heavy，只用于日志与测试
    profile: str
    #: 为什么这么选（中文人话）
    why: str


def _heavy_reason(text: str, *, mode: str, rounds: int, tools_used, cfg: dict) -> str:
    """要不要升级到强模型。要就返回中文理由，不要就返回空串。"""
    if mode == "maintenance" and cfg.get("heavy_in_maintenance", True):
        return "维护模式会话"

    heavy_tools = {str(t) for t in (cfg.get("heavy_tools") or [])}
    for name in tools_used:
        if str(name) in heavy_tools:
            return f"这一轮用了 {name}"

    try:
        min_rounds = int(cfg.get("heavy_tool_rounds") or 0)
    except (TypeError, ValueError):
        min_rounds = 0
    if min_rounds > 0 and rounds >= min_rounds:
        return f"已经绕到第 {rounds} 轮工具"

    for word in (cfg.get("heavy_keywords") or []):
        word = str(word).strip()
        if word and word in text:
            return f"问题里有「{word}」"

    try:
        min_chars = int(cfg.get("heavy_min_chars") or 0)
    except (TypeError, ValueError):
        min_chars = 0
    if min_chars > 0 and len(text) >= min_chars:
        return f"这句需求有 {len(text)} 字"
    return ""


def pick_route(user_text: str, *, mode: str = "normal", rounds: int = 0,
               tools_used=(), cfg: dict | None = None) -> Route:
    """选这一轮用的模型。cfg 留空 = 现读 config/ai_routing.yaml（铁律 4）。

    `rounds` 传本轮**第几次**模型调用（首次传 1）；`tools_used` 传本轮已经调过的
    工具名（顺序不限）。两者都是随轮次单调增长的量，保证升级单向。
    """
    cfg = cfg if cfg is not None else _load_cfg()
    fast = str(cfg.get("fast_model") or "").strip()
    heavy = str(cfg.get("heavy_model") or "").strip()
    if not cfg.get("enabled", True) or not fast:
        return Route(heavy, HEAVY, "没有配快模型，按主力模型走")

    why = _heavy_reason(str(user_text or ""), mode=mode, rounds=rounds,
                        tools_used=tools_used, cfg=cfg)
    if why:
        return Route(heavy, HEAVY, why)
    return Route(fast, FAST, "简单问题")


def _load_cfg() -> dict:
    from bll.config import load_ai_routing_config   # 延迟导入，conftest 的 monkeypatch 才拦得住

    return load_ai_routing_config()
