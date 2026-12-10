"""明言AI 的联网搜索工具 `web_search`（2026-10-12）。

用户原话：「现在的ai会话窗口里面你没法问一些网上可以查到的东西，比如美国的ASTM标准。不要把它做成不能联网的agent」。

搜索由阿里百炼在模型服务那边完成：OpenAI 兼容协议里请求顶层带 `enable_search` + `search_options`
（2026-10 读 help.aliyun.com/zh/model-studio/web-search 核过：`forced_search` 强制搜、`search_strategy`
turbo / max、`freshness` 7 / 30 / 180 / 365 天；这个协议**拿不到结构化来源**，来源只能让模型写在每条后面）。
这台机器不另接搜索 API、不加新 key——用户那句话经百炼脱敏改写后再检索，去向仍是数据口径授权的那两家之一
（CLAUDE.md「数据口径」2026-10-12 那条）。

为什么是一个由模型决定什么时候调的**工具**、而不是每次调用都开 `enable_search`：人要看得出哪句是网上来的
（工具条上有「联网查」）、要能审计（用量日志记一笔）、DeepSeek 直连上也要能如实说不支持。

三道闸（都在 `search()` 里、调模型之前，顺序就是下面的顺序）：
① 模型配置是 mock → 「演示模式不联网，没有查。」，一个字节都不发（conftest 的会话级 mock 旗盖住它，测试零联网）；
② `ai_routing.yaml` 的 `web_search.enabled` 是 false → 「联网搜索关着，没有查。」；
③ text 段的主机不是 dashscope.aliyuncs.com → 「这台机器配的模型服务不支持联网搜索，没有查。」（DeepSeek 直连）。
之后对 text 段**单独发一次非流式调用**（不带工具、不进对话历史，`extra` 带搜索开关），结果前面接一行说明、
截到 `MAX_CHARS`；`LlmError` 的中文原因当工具结果交回去（不抛，模型照铁律二转述）。
用量照 `对话用量记录.log` 的写法记一笔（`profile="web_search"`、第几次调用记 0——它不是对话循环里的某一轮）。

参数在 `config/ai_routing.yaml` 的 `web_search` 段（铁律 4），代码层同缺省 `DEFAULTS`（升级机器的 yaml 没有这一段）；
策略只认 max / turbo（agent 那两种要流式且另计费，不收），缺省与别的值都按 max。计费 max 4 元 / 千次（turbo 3 元）另算，
整个主账号 15 RPS 封顶（超了百炼不报错、只是跳过搜索）。
纯 bll、零 Qt；handler 不碰库（`ToolSpec.needs_db=False`，库连不上照样能查）。

**2026-10-12 真 key 实测**（qwen3.8-max / flash，同一问「ASTM C1048 表面压应力与碎片」）：搜索真跑了（提示词从百来个 token
涨到 3000～4600，百炼把检到的资料塞进去）；turbo 回「没搜到」，max 查到「全钢化 ≥ 69 MPa（10,000 psi）、半钢化 24～52 MPa」
并逐条写出资料标题；EN 12150「50mm 方框 ≥ 40 粒」也对。思考链开着 34～63 秒，关掉 7～14 秒。所以缺省 max + `thinking=False`，
内层提示词照实写「资料可能标成知识库」（原先那句让模型回没搜到）。**平台不给网址**，来源只有资料标题——提示词不再硬要网址。
"""

from __future__ import annotations

import sys
from urllib.parse import urlparse

from bll.ai import llm_client
from bll.ai.llm_client import LlmError
from bll.ai.sanitize import sanitize_reply

#: 代码层缺省（铁律 4：yaml 里同一份；升级机器读不到新增段）
#: 缺省 max（2026-10-12 真 key 实测：turbo 对「ASTM C1048 表面压应力」回「没搜到」，max 查到 ≥ 69 MPa / 10,000 psi；
#: max 4 元 / 千次，turbo 3 元）
DEFAULTS = {"enabled": True, "strategy": "max"}
#: 只许这两种；agent / agent_max 要流式且另计费
STRATEGIES = ("turbo", "max")
#: 百炼认的时效档位（天）：recency_days 落到不小于它的最近一档
FRESHNESS_STEPS = (7, 30, 180, 365)
#: 交回给模型的最多多少字
MAX_CHARS = 4000
#: 只有百炼有联网搜索；判主机，不判路径
SEARCH_HOST = "dashscope.aliyuncs.com"

HEAD = "联网查到的（每条后面括号里是它出自的资料，平台不给网址；内容未经核实）："
#: 2026-10-12 真 key 实测改过：百炼把检到的资料标成「搜索结果」或「知识库」交给模型，原先那句「只根据联网搜索到的内容」
#: 让模型把标成「知识库」的那批当成不算数、回「没搜到」；OpenAI 兼容协议也不给网址，原先硬要网址只会换来「网址：未提供」。
SYSTEM_PROMPT = ("系统会把联网检索到的资料附给你（资料可能被标成「搜索结果」或「知识库」，都是这一次联网检到的）。"
                 "只根据这些资料回答用户的问题，不补充资料之外的内容；每条信息后面用括号写出它出自哪份资料（资料的标题或网站名）；"
                 "不要写「知识库」「你的知识库」这类字样，资料没有标题就写「网上资料」；资料里有网址就写网址，没有就不写；资料之间说法不一致就都列出来并说明不一致；资料里确实没有就说没查到。"
                 "纯文字、不用 Markdown。")

SAID_MOCK = "演示模式不联网，没有查。"
SAID_OFF = "联网搜索关着，没有查。"
SAID_HOST = "这台机器配的模型服务不支持联网搜索，没有查。"
SAID_STOPPED = "联网搜索停下了，没有结果。"
SAID_EMPTY = "联网搜索没有返回内容。"


def _enabled(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() not in ("", "false", "0", "no", "off")
    return bool(value)


def settings() -> dict:
    """`ai_routing.yaml` 的 `web_search` 段，缺的键按 `DEFAULTS`；读不出整段按缺省。"""
    from bll.config import load_ai_routing_config   # 延迟导入，conftest 的 monkeypatch 才拦得住

    out = dict(DEFAULTS)
    try:
        raw = load_ai_routing_config().get("web_search")
    except Exception:  # noqa: BLE001 - 配置坏了按缺省，不拦住对话
        raw = None
    if isinstance(raw, dict):
        if "enabled" in raw:
            out["enabled"] = _enabled(raw.get("enabled"))
        strategy = str(raw.get("strategy") or "").strip().lower()
        out["strategy"] = strategy if strategy in STRATEGIES else DEFAULTS["strategy"]
    return out


def freshness_for(recency_days) -> int | None:
    """「只要最近 N 天」落到百炼认的档位；没给、给坏了、不是正数 = 不限时效（None）。"""
    try:
        days = int(recency_days)
    except (TypeError, ValueError):
        return None
    if days <= 0:
        return None
    for step in FRESHNESS_STEPS:
        if days <= step:
            return step
    return FRESHNESS_STEPS[-1]


def search_options(strategy: str, recency_days=None) -> dict:
    """交给 `llm_client.chat(extra=…)` 的那几个顶层字段。"""
    opts: dict = {"forced_search": True,
                  "search_strategy": strategy if strategy in STRATEGIES else DEFAULTS["strategy"]}
    freshness = freshness_for(recency_days)
    if freshness is not None:
        opts["freshness"] = freshness
    return {"enable_search": True, "search_options": opts}


def host_supports_search(base_url: str) -> bool:
    """text 段的主机是不是百炼（只比主机名，同 `bll/auth/llm_provision._host_allowed` 的比法）。"""
    try:
        parsed = urlparse(str(base_url or ""))
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    return bool(host) and (host == SEARCH_HOST or host.endswith("." + SEARCH_HOST))


def _record(session_id: int, cfg: dict, usage: dict, finish: str) -> None:
    """照 `对话用量记录.log` 的写法记一笔。绝不抛（记账不能拦住对话）。"""
    try:
        from bll.ai import usage_log

        model = str((cfg.get("text") or {}).get("model") or "")
        usage_log.record(session_id=int(session_id or 0), round_no=0, model=model, profile="web_search",
                         usage=dict(usage or {}), system_chars=len(SYSTEM_PROMPT), tools_sent=0, tool_chars=0,
                         groups=[], called=[], finish=str(finish or ""))
    except Exception as exc:  # noqa: BLE001
        print(f"[usage_log] {exc!r}", file=sys.stderr, flush=True)


def search(query: str, recency_days=None, *, should_stop=None, session_id: int = 0,
           cfg: dict | None = None) -> str:
    """联网查一次，交回给模型的文字。三道闸见文件头；`cfg` 留空 = 现读模型配置。"""
    query = str(query or "").strip()
    if not query:
        return "要给出想查什么（query）"
    cfg = cfg if cfg is not None else llm_client.load_llm_config()
    if cfg.get("mock"):
        return SAID_MOCK
    opts = settings()
    if not opts["enabled"]:
        return SAID_OFF
    if not host_supports_search((cfg.get("text") or {}).get("base_url")):
        return SAID_HOST

    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": query}]
    try:
        # thinking=False：同一问 qwen3.8-max 思考链开着 34～63 秒，关掉 7～14 秒、答案不变差（2026-10-12 实测）
        result = llm_client.chat(messages, cfg=cfg, should_stop=should_stop, thinking=False,
                                 extra=search_options(opts["strategy"], recency_days))
    except LlmError as e:
        _record(session_id, cfg, {}, "error")
        return f"联网搜索没查成：{e}"
    _record(session_id, cfg, result.usage, result.finish_reason)
    if result.stopped:
        return SAID_STOPPED
    body = sanitize_reply(result.content or "")
    if not body:
        return SAID_EMPTY
    clipped = len(body) > MAX_CHARS
    out = HEAD + "\n" + (body[:MAX_CHARS] if clipped else body)
    if clipped:
        out += f"\n（超过 {MAX_CHARS} 字，后面截掉了）"
    if result.truncated:
        out += "\n（模型平台按长度截断了，后面没有了）"
    return out


def web_search(conn, args: dict, ctx=None) -> str:  # noqa: ARG001 - 不碰库：needs_db=False，conn 是 None
    """`TOOLS["web_search"]` 的 handler（三参签名，`needs_ctx=True`）。"""
    return search(str(args.get("query") or ""), args.get("recency_days"),
                  should_stop=getattr(ctx, "should_stop", None),
                  session_id=int(getattr(ctx, "session_id", 0) or 0))
