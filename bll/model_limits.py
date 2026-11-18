# -*- coding: utf-8 -*-
"""模型服务一次能收多少，以及本程序给自己定的预算（2026-10-22）。

用户 2026-10-22：「我现在比较担心 qwen3.8-max 对于 prompt 接收的物理限制，虽然前面做了很多相关的优化，但是还是不能放心。
你做一个调查把结果写进配置文件里，这样以后的会话就不会越过界限。」

数在 `config/model_limits.example.yaml`（铁律 4；那份文件头写着每个数是官方文档写的还是哪天实测的），代码层 `SERVICE` /
`BUDGET` 逐项同值——装机那天铺到数据盘的那份以后覆盖安装不更新，新加的格子靠这里兜底（`load()` 按格并：代码缺省 ← 随包模板 ←
数据盘那份）。budget 只许往小改，写得比 service 大的按 service 算（`_capped`）。

**守在四处**（新加一条往模型发大东西的路，先看这四处够不够）：
1. `llm_client.chat` 发出去之前 `check(payload)`：估算的输入 token、请求体里除去 data URI 的字节、每个 data URI 的字节、data URI 个数；
   超了**不发**、`LlmError(retryable=False)` 说原因（原先是服务器回一句英文 400，人只看到「模型服务出错」）。同一处按估算的输入
   大小把「两段回传之间最长等多久」放宽（`read_timeout`）：输入大的首字本来就要等很久，带整份 PDF 的更久（实测 257 页 149 秒），
   照 `request.timeout_s` 的 120 秒等，活没出错也被当成「模型没有回音」（实测有文字层的 PDF 每页约 0.6 秒，380 页 229 秒）。
2. `formats.content`：整份直发的 PDF 原件超过 `pdf_direct_max_bytes()` 不直发，照扫描页逐页渲染成图那条路走。
3. `formats.ai_convert.extract_text`：看图抄字一次超过 `max_data_uris()` 张图就分几次问，抄出来的按页接起来。
4. `ai.chat_service`：一轮里调了很多次工具、攒下的工具结果把估算推过预算时，更早的换成一句「这一段工具结果太长，已收起。」，
   最近 `chat_keep_tool_results` 条尽量留着、最后一条永远留着（`fit_messages`，只动交给模型的那一份，不动存档）。

估算故意往大里估（`chars_per_token` 取实测里最小的那个比例往下压一点），所以「估出来没超」就一定没超；代价是快到上限时会早一点让开。
"""

from __future__ import annotations

import json
import re

#: 平台的物理上限（2026-10-22 官方文档 + 实测，出处逐项写在 config/model_limits.example.yaml 文件头）。
SERVICE = {
    "max_input_tokens": 991808,
    "max_input_tokens_thinking": 983616,
    "max_output_tokens": 131072,
    "body_bytes": 16777216,
    "data_uri_bytes": 20971520,
    "data_uris": 250,
    "pdf_pages": 256,
}

#: 本程序给自己定的预算（同上那份模板的 budget 段）。
BUDGET = {
    "max_input_tokens": 930000,
    "chars_per_token": 1.1,
    "image_tokens": 2600,
    "pdf_page_tokens": 2300,
    "body_bytes": 16000000,
    "data_uri_bytes": 20000000,
    "data_uris": 240,
    "tokens_per_second": 12000,
    "pdf_first_byte_s": 330,
    "pdf_seconds_per_page": 0.8,
    "chat_keep_tool_results": 4,
}

#: 请求协议上各家模型不一样的地方（同上那份模板的 protocol 段）。
#: `json_object_off`：模型名以这几段开头的（不分大小写），要 JSON 时**不发** `response_format: json_object`，只靠提示词要 JSON。
#: 2026-11-17 实测 qwen4-max 关着思考链、带 json_object 时常交回顶层数组、键名自改（销售复盘 10 次 7 次不是对象，
#: 实时分析 3 次全是数组）；不带 json_object 照样关思考链 10 次全对。qwen3.8 那几个带着它一直好好的，照发。
PROTOCOL = {
    "json_object_off": ["qwen4"],
    # 退役的模型名（2026-11-17 换 qwen4-max：用户「把全端的 3.8 全面换成 4.0」，flash 那几处比过质量都过关）。
    # 配置里「换模型名」的那几格（ai_routing 的 fast_model、formats 的 model.text、inbox 的 ai.model…）写着它们时，
    # 当没写、用 llm.yaml 那一段自己的模型——装机那天抄进安装目录的老配置之后升级不覆盖，不这么认，老电脑永远停在 3.8。
    # llm.yaml 那一段本身写着它们的照用（那一份由服务器下发，服务器说了算）。
    "retired_models": ["qwen3.8-flash", "qwen3.8-max"],
}

#: budget 里哪几格不许超过 service 的哪一格。
_CAPPED_BY = {
    "max_input_tokens": "max_input_tokens_thinking",
    "body_bytes": "body_bytes",
    "data_uri_bytes": "data_uri_bytes",
    "data_uris": "data_uris",
}

#: 对话里收起的工具结果换成这一句（只给模型看，`test_no_hints_ui` 不扫）。
COLLAPSED_TOOL_RESULT = "（这一段工具结果太长，已收起。）"

_DATA_URI_RE = re.compile(r"^data:[\w.+-]+/[\w.+-]+;base64,")
_PDF_PAGE_RE = re.compile(rb"/Type\s*/Page(?![a-zA-Z])")


def _num(raw, fallback, *, low: float = 0.0):
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return fallback
    if val != val or val <= low or val == float("inf"):        # NaN、负数、无穷一律退回缺省
        return fallback
    return int(val) if isinstance(fallback, int) else val


def load() -> dict:
    """{"service": {...}, "budget": {...}}：代码缺省 ← 随包模板 ← 数据盘那份，逐格并；budget 夹在 service 以下。"""
    from bll import config

    layers = [config.load_template_yaml("model_limits"), config.load_model_limits_config()]
    service, budget = dict(SERVICE), dict(BUDGET)
    for layer in layers:
        if not isinstance(layer, dict):
            continue
        for part, target, defaults in (("service", service, SERVICE), ("budget", budget, BUDGET)):
            got = layer.get(part)
            if not isinstance(got, dict):
                continue
            for key, fallback in defaults.items():
                if key in got:
                    target[key] = _num(got.get(key), target[key])
    for key, cap in _CAPPED_BY.items():
        budget[key] = min(budget[key], service[cap])
    return {"service": service, "budget": budget}


def protocol() -> dict:
    """{"json_object_off": [模型名前缀…]}：代码缺省 ← 随包模板 ← 数据盘那份，后面的整格盖前面的（只认字符串清单）。"""
    from bll import config

    out = {key: list(value) for key, value in PROTOCOL.items()}
    for layer in (config.load_template_yaml("model_limits"), config.load_model_limits_config()):
        got = layer.get("protocol") if isinstance(layer, dict) else None
        if not isinstance(got, dict):
            continue
        for key in PROTOCOL:
            value = got.get(key)
            if isinstance(value, list) and all(isinstance(v, str) for v in value):
                out[key] = [v.strip() for v in value if v.strip()]
    return out


def json_object_ok(model: str, proto: dict | None = None) -> bool:
    """这个模型要 JSON 时能不能发 `response_format: json_object`（不能的只靠提示词要，见 PROTOCOL 的说明）。"""
    name = str(model or "").strip().casefold()
    offs = (proto or protocol()).get("json_object_off") or []
    return not any(name.startswith(str(p).casefold()) for p in offs)


def retired(model: str, proto: dict | None = None) -> bool:
    """这个模型名是不是退役了（见 PROTOCOL 的说明；比的是整个名字，不分大小写）。"""
    name = str(model or "").strip().casefold()
    return bool(name) and name in {str(m).strip().casefold() for m in (proto or protocol()).get("retired_models") or []}


def budget() -> dict:
    return load()["budget"]


def service() -> dict:
    return load()["service"]


def pdf_pages_cap() -> int:
    """整份直发的 PDF 最多几页（平台文档写的 256；`formats.yaml` 的 `pdf.max_direct_pages` 写得再大也不超过它）。"""
    return int(service()["pdf_pages"])


def pdf_direct_max_bytes(b: dict | None = None) -> int:
    """整份直发的 PDF 原件最多多大：单个 data URI 的预算按 base64 换回原件（四分之三），减掉 data URI 开头那一截。"""
    b = b or budget()
    return max(0, (int(b["data_uri_bytes"]) - 64) * 3 // 4)


def max_data_uris(b: dict | None = None) -> int:
    return int((b or budget())["data_uris"])


# ---------------------------------------------------------------- 估算

def _pdf_pages_of(uri: str) -> int:
    """整份 PDF 的 data URI 有几页（数 `/Type /Page`；页对象压在对象流里数不出来的按 1 页算——页数另有 `pdf_pages` 那道闸）。"""
    import base64
    try:
        raw = base64.b64decode(uri.split(",", 1)[1], validate=False)
    except (ValueError, IndexError):
        return 1
    return max(1, len(_PDF_PAGE_RE.findall(raw)))


class Estimate:
    """一次请求有多大：估算的输入 token、除去 data URI 的请求体字节、每个 data URI 的字节、整份 PDF 的页数。"""

    def __init__(self) -> None:
        self.chars = 0
        self.images = 0
        self.pdf_pages = 0
        self.uris: list[int] = []
        self.body_bytes = 0
        self.tokens = 0


def estimate(payload: dict, b: dict | None = None) -> Estimate:
    b = b or budget()
    est = Estimate()

    def strip(node):
        """深拷贝一份、data URI 换成空串（量请求体用），顺手数字数、图、整份 PDF。"""
        if isinstance(node, dict):
            out = {}
            for k, v in node.items():
                if isinstance(v, str) and _DATA_URI_RE.match(v):
                    est.uris.append(len(v))
                    if v.startswith("data:application/pdf"):
                        est.pdf_pages += _pdf_pages_of(v)
                    else:
                        est.images += 1
                    out[k] = ""
                else:
                    out[k] = strip(v)
            return out
        if isinstance(node, list):
            return [strip(v) for v in node]
        if isinstance(node, str):
            est.chars += len(node)
        return node

    bare = strip(payload)
    # 与 httpx 的 json= 同一种写法（0.28：不转义中文、紧凑分隔符）
    est.body_bytes = len(json.dumps(bare, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    est.tokens = int(est.chars / float(b["chars_per_token"])
                     + est.images * int(b["image_tokens"])
                     + est.pdf_pages * int(b["pdf_page_tokens"]))
    return est


def _mb(n: int) -> str:
    return f"{n / 1e6:.1f} MB"


def problem(payload: dict, b: dict | None = None, est: Estimate | None = None, s: dict | None = None) -> str:
    """这一次请求超没超预算：超了交回一句人话（只说原因），没超交回空串。"""
    b = b or budget()
    s = s or service()
    est = est or estimate(payload, b)
    asked = payload.get("max_tokens") or payload.get("max_completion_tokens")
    if asked and _num(asked, 0) > int(s["max_output_tokens"]):
        return f"要模型最多写 {int(_num(asked, 0))} 个 token，超过模型一次能写的 {int(s['max_output_tokens'])} 个。"
    if len(est.uris) > int(b["data_uris"]):
        return f"一次要交给模型 {len(est.uris)} 张图，超过模型服务一次能收的 {int(b['data_uris'])} 张。"
    big = max(est.uris, default=0)
    if big > int(b["data_uri_bytes"]):
        return (f"有一份文件太大（编码之后 {_mb(big)}），超过模型服务一次能收的 {_mb(int(b['data_uri_bytes']))}。")
    if est.body_bytes > int(b["body_bytes"]):
        return f"这一次要交给模型的文字太多（{_mb(est.body_bytes)}），超过模型服务一次能收的 {_mb(int(b['body_bytes']))}。"
    if est.tokens > int(b["max_input_tokens"]):
        return (f"这一次要交给模型的内容太长（约 {est.tokens // 10000} 万 token），"
                f"超过模型一次能收的 {int(b['max_input_tokens']) // 10000} 万。")
    return ""


def read_timeout(est: Estimate, timeout_s: float, b: dict | None = None) -> float:
    """两段回传之间最长等多久：输入越大首字越慢，带整份 PDF 的更慢。不比配置的 `timeout_s` 短。"""
    b = b or budget()
    wait = float(timeout_s)
    if est.tokens:
        wait = max(wait, est.tokens / float(b["tokens_per_second"]) * 1.5 + 30.0)
    if est.pdf_pages:
        wait = max(wait, float(b["pdf_first_byte_s"]), est.pdf_pages * float(b["pdf_seconds_per_page"]) + 60.0)
    return wait


# ---------------------------------------------------------------- 对话：攒下的工具结果太长时收起早的

def fit_messages(messages: list[dict], tools: list | None = None, b: dict | None = None) -> int:
    """估算（连工具表）超过预算时，从最早的那条工具结果起换成 `COLLAPSED_TOOL_RESULT`，收到估算回到预算以内为止：
    先收最近 `chat_keep_tool_results` 条以外的，还超再从那几条里早的收起，**最后一条永远不收**（一条就超的由 `chat` 那道闸说原因）。
    **就地改** `messages`（这一轮之后的几次调用照收起的这一份走，不来回变）。交回收起了几条。"""
    b = b or budget()
    limit = int(b["max_input_tokens"])
    payload = {"messages": messages, "tools": tools or []}
    est = estimate(payload, b)
    if est.tokens <= limit:
        return 0
    tool_ix = [i for i, m in enumerate(messages)
               if m.get("role") == "tool" and m.get("content") != COLLAPSED_TOOL_RESULT]
    keep = max(1, int(b["chat_keep_tool_results"]))
    # 先收最近 keep 条以外的；还超就连那几条也从早的收起——**最后一条永远不收**（模型这一步正要看它）
    candidates = tool_ix[:-keep] + tool_ix[-keep:-1]
    per_char = 1.0 / float(b["chars_per_token"])
    tokens = est.tokens
    done = 0
    for i in candidates:
        if tokens <= limit:
            break
        old = messages[i].get("content")
        size = len(old) if isinstance(old, str) else len(json.dumps(old, ensure_ascii=False))
        messages[i] = dict(messages[i], content=COLLAPSED_TOOL_RESULT)
        tokens -= int((size - len(COLLAPSED_TOOL_RESULT)) * per_char)
        done += 1
    return done


__all__ = ["BUDGET", "COLLAPSED_TOOL_RESULT", "Estimate", "SERVICE", "budget", "estimate", "fit_messages", "load",
           "max_data_uris", "pdf_direct_max_bytes", "pdf_pages_cap", "problem", "read_timeout", "service"]
