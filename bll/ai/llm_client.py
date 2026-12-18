"""大模型客户端：OpenAI 兼容 /chat/completions，支持流式（SSE）与工具调用（tools）。

⚠ 云端调用说明：本文件包含对 DeepSeek / 阿里 dashscope API 的联网调用。
订单内容（含客户名、单价等商业信息）允许直接发送给上述两家国内大模型 API——
2026-08-26 经用户明确拍板授权（留档于 config/llm.example.yaml 头部 ⚠ 块），
仅发送当轮对话所需最小数据；API key 只在本机 config/llm.yaml，不入库不进 git。
llm mock=true 时返回固定演示样例（不打网）：pytest 全程用 mock。

设计移植自 D:\\AnnotationApp\\server\\deepseek_client.py（2026-07 生产验证）：
报错人话层（异常类名/上游响应体只进日志）、双路由（文本 DeepSeek / 视觉 qwen-vl）、
图片 data URI 压缩、落库快照去 base64、JSON 花括号平衡扫描。
本文件新增：SSE 流式增量回调、OpenAI tools 工具调用（含流式下的 tool_calls 增量拼装）。

2026-10-04（卡顿与瘦身 W15，实测 F6-1 / F7-7）：**停止要在一秒上下停得下来**。原先 `should_stop`
只在流式时「每收一行」查一次——模型看图首字要 35 秒、`request.timeout_s` 是 120 秒，这段时间里
按「停止」或关窗都要干等，关窗时等不完就是 0xC0000409 闪退。现在调用时另起一个守望线程
（照 `bll/brain/client._StopWatch` 的做法），每 0.2 秒问一次「停不停」，要停就关掉这次请求的
httpx 客户端：卡在等首字 / 等下一段 / 非流式整次等回话上的那一下当场断开，按「用户中断」交回
（`finish_reason="stopped"`，已收到的内容原样带回，半截的 tool_calls 不交）。
`timeout_s` 照旧是「两段回传之间最长多久没有回音」，截断判据（`truncated`）不动。
"""

from __future__ import annotations

import base64
import contextlib
import io
import json
import re
import sys
import threading
import time
from dataclasses import dataclass, field

import httpx

from bll.config import load_llm_config


class LlmError(Exception):
    """模型调用失败（网络/HTTP/配置缺失），message 为中文可展示文案。

    `retryable`：这一次没成是不是一时的。连不上、超时、限流、服务端故障，以及 key / 额度 / 欠费 / 配置这类整台机器或
    整个账号的事是（换个时候、换台机器、管理员改了配置、充了值就可能好了）；413 / 415 / 422、400 里内容审核没过的
    那一种（`_http_retryable`）与图片本身坏了这类「这份东西本身过不去」的不是（重来多半一样）。收件箱读文件按它分「记不记成没读成」（2026-10-04 发 0.13.0
    前的放行审：原先一律当一时的，一份模型每次都拒收的文件会每一轮、每台机器都整份重传一遍）。"""

    def __init__(self, message: str = "", *, retryable: bool = True, status: int = 0, upstream: str = "") -> None:
        super().__init__(message)
        self.retryable = bool(retryable)
        #: 模型服务回的 HTTP 状态码；不是 HTTP 回的错（连不上、超时、配置缺失）是 0。
        #: `chat` 按它判要不要自动再试一次（5xx，见 `_server_retry`）
        self.status = int(status or 0)
        #: 模型服务回的原文（截短）；只给程序认（`_param_fix`），不给人看
        self.upstream = str(upstream or "")[:500]


#: 模型服务回这几种状态码 = 这份请求本身过不去（太大、格式不认），重来多半一样
_NOT_RETRYABLE_STATUS = frozenset({413, 415, 422})
#: 400 只有回这几种错误码才算「这份东西本身过不去」（内容审核没过）。**别的 400 都算一时的**：
#: 百炼账户欠费回的就是 400（错误码 Arrearage），参数 / 模型名配错也常是 400——那是整个账号或整台机器的事，
#: 只按状态码分的话，欠费那段时间收件箱读过的每一份都被记成「永远读不成」，充完值也不会自己重读
#: （2026-10-04 发 0.13.0 前，对放行审改法的复核查出）。比较前去掉大小写与 _ - . 空格。
_NOT_RETRYABLE_CODES = frozenset({"datainspectionfailed"})

#: `chat(extra=…)` 浅合并进请求顶层时**不许覆盖**的几个键（2026-10-12 联网查）：
#: 这几个由 chat 自己按参数写，`extra` 只放平台专有字段（`enable_search` / `search_options` 这类）。
_PAYLOAD_FIXED = frozenset({"model", "messages", "tools", "stream", "stream_options",
                            "response_format", "temperature"})


def _error_code(body: str) -> str:
    """模型服务报错正文里的错误码：OpenAI 兼容格式 `{"error": {"code": …}}`、百炼原生格式 `{"code": …}`。
    小写、去掉 _ - . 与空格；读不出就是空串。"""
    try:
        obj = json.loads(body or "")
    except (TypeError, ValueError):
        return ""
    if not isinstance(obj, dict):
        return ""
    err = obj.get("error")
    code = (err.get("code") or err.get("type") or "") if isinstance(err, dict) else ""
    code = code or obj.get("code") or ""
    return "".join(ch for ch in str(code) if ch not in " _.-").lower()


def _http_retryable(status: int, body: str = "") -> bool:
    """非 200 的这一次是不是一时的（见 `LlmError.retryable`）。只有「这份东西本身过不去」才不是：
    413 / 415 / 422，与 400 里内容审核没过的那一种（`_NOT_RETRYABLE_CODES`）。key、额度、欠费、限流、
    服务端故障、模型名配错都算一时的——管理员改了、充了值就好，不该把文件记成永远读不成。"""
    if int(status) in _NOT_RETRYABLE_STATUS:
        return False
    if int(status) == 400 and _error_code(body) in _NOT_RETRYABLE_CODES:
        return False
    return True


# ---------- 报错人话层：给用户看的话里不出现异常类名、上游 JSON、堆栈 ----------

def _conn_error_text(exc: Exception, use_vision: bool, *, timeout_s: float = 0.0,
                     waited_s: float = 0.0) -> str:
    name = exc.__class__.__name__.lower()
    if "timeout" in name:
        # 把「等了多久、超的是哪条线」说出来（2026-09-16 用户报「几分钟最后说超时」，
        # 原先这句一个数都没有，人分不清是网断了还是活太大）。timeout_s 是配置里那条
        # 「最长多久没有回音」；waited_s 是这次从发出请求到放弃一共等了多久——流式时
        # 后者可以比前者大得多（回传中途断了才算超时）。
        how_long = ""
        if timeout_s > 0:
            how_long = f"（模型 {timeout_s:.0f} 秒没有回音"
            if waited_s > timeout_s + 1:
                how_long += f"，这次一共等了 {waited_s:.0f} 秒"
            how_long += "）"
        # 2026-09-28 铁律 12：这几句只说结果与原因，不接「请稍后重试 / 检查网络 / 少放几张图片」
        # （铁律 6 的例子也从「连不上模型服务，请检查网络后重试」改成了「连不上模型服务」）
        if use_vision:
            return f"模型看图超时了{how_long}，行数多的料单本来就要一两分钟"
        return f"模型响应超时了{how_long}"
    if "connect" in name or "network" in name or "proxy" in name:
        return "连不上模型服务"
    return "调用模型时网络出错"


#: 模型服务说「这个模型没开通」「没有这个模型」时给人看的话（2026-10-24：百炼上 `kimi/` 那一族产品没开通时
#: 回 400「The product is not activated」，原先只说「未能处理本次请求（400）」，人看不出是哪一种）。
#: `bll/formats/twice.mark_unavailable` 认这两句，把那个模型名记成本次运行里不可用、不再每次白撞一下。
MODEL_NOT_ACTIVATED = "模型服务上还没开通这个模型"
MODEL_NOT_FOUND = "模型服务上没有这个模型"
_NOT_ACTIVATED_MARKS = ("not activated",)
#: 「没有这个模型」：回话里提到 model，又说 not exist / not found / unsupported / invalid（百炼与 OpenAI 兼容格式的几种写法）
_NOT_FOUND_MARKS = ("not exist", "not found", "unsupported model", "invalid model", "no such model")


def _model_gone_text(status: int, body: str, model: str) -> str:
    """400 / 404 里「模型本身用不了」那两种，回给人看的话；别的回空串。"""
    if int(status) not in (400, 404):
        return ""
    low = str(body or "").lower()
    which = ""
    if any(m in low for m in _NOT_ACTIVATED_MARKS):
        which = MODEL_NOT_ACTIVATED
    elif "model" in low and any(m in low for m in _NOT_FOUND_MARKS):
        which = MODEL_NOT_FOUND
    if not which:
        return ""
    return f"{which}（{model}，{status}）" if model else f"{which}（{status}）"


#: 账号在控制台开着「只用免费额度」、这个模型的免费额度又用完了（百炼回 403 `AllocationQuota.FreeTierOnly`，
#: 2026-10-25 用 jxqc 的 key 探 deepseek-v4-pro 撞到）——不是 key 坏了，原先一律说成「API key 可能失效」
_FREE_TIER_MARKS = ("freetieronly", "free quota exhausted")


def _http_error_text(status: int, body: str = "", model: str = "") -> str:
    low = str(body or "").lower()
    if status in (401, 403):
        if any(m in low for m in _FREE_TIER_MARKS):
            return (f"模型服务上这个模型的免费额度用完了，账号开着「只用免费额度」" + (f"（{model}）" if model else ""))
        return "模型服务拒绝访问（API key 可能失效）"
    if status == 429:
        return "模型服务当前繁忙（调用太频繁）"
    if status in (402, 413):
        return "模型服务暂不受理本次请求（额度或内容过大）"
    if 500 <= status < 600:
        return "模型服务暂时故障"
    gone = _model_gone_text(status, body, model)
    if gone:
        return gone
    return f"模型服务未能处理本次请求（{status}）"


#: 百炼在流中途把 JSON 生成中止时那句话里的字样（2026-10-25 整理页「原始表 → 最终表」真跑抓到的原文：
#: 「<400> InternalError.Algo.InvalidParameter: Model output became abnormal while generating a JSON response for
#: response_format. The generation was aborted because the partial output may be incomplete or invalid JSON.」——
#: 模型在一行行一模一样的内容里打转，服务端的 JSON 看门把它停掉）
_JSON_ABORT_MARKS = ("output became abnormal while generating a json", "generation was aborted")
#: 那种中止给人看的话（铁律 6）。同一份提示词再发一遍多半一样（温度 0），所以 `retryable=False`
JSON_ABORTED = "模型答到一半开始一行行重复、输出不成 JSON，模型服务把这一次中止了"


def _stream_error(err: dict, model: str, use_vision: bool, waited_s: float) -> LlmError:
    """流里夹着的 `error` 帖（`data: {"error": {"message": "<400> …", "code": …}}`）→ 中文 `LlmError`。

    状态码取 message 开头的「<NNN>」，没有当 5xx（`chat` 的自动再试照 5xx 走）；JSON 生成被中止的那一种单独一句、
    不算一时的；别的照 HTTP 那套说法（`_http_error_text` / `_http_retryable`）。"""
    message = str(err.get("message") or "")
    m = re.match(r"\s*<(\d{3})>", message)
    status = int(m.group(1)) if m else 500
    body = json.dumps({"error": err}, ensure_ascii=False)
    print(f"[llm] model={model} vision={use_vision} 流式 耗时={waited_s:.1f}s 结果=流中途报错:{message[:300]}",
          file=sys.stderr, flush=True)
    if any(k in message.lower() for k in _JSON_ABORT_MARKS):
        return LlmError(JSON_ABORTED, retryable=False, status=status, upstream=body)
    return LlmError(_http_error_text(status, body, model), retryable=_http_retryable(status, body),
                    status=status, upstream=body)


# ---------- 配置路由 ----------

def _pick_backend(cfg: dict, use_vision: bool) -> tuple[str, str, str, float]:
    """(base_url, model, api_key, timeout_s)。视觉走 vision 段（看图慢，独立超时）。"""
    section = cfg.get("vision" if use_vision else "text") or {}
    req = cfg.get("request") or {}
    timeout_s = float(req.get("timeout_s", 120))
    if use_vision:
        timeout_s = max(timeout_s, 90.0)
    return (
        str(section.get("base_url") or "").rstrip("/"),
        str(section.get("model") or ""),
        str(section.get("api_key") or ""),
        timeout_s,
    )


#: 模型服务回 5xx 时自动再试几次、每次隔几秒（2026-10-16 用户报整理页「模型服务暂时故障」：百炼回 500
#: InternalError.Algo「Please try again later」，人手再点一次就过了）。llm.yaml 由服务器整份下发，下发的那份
#: 没写这两格时用这里的数；夹在 `_SERVER_RETRY_LIMITS` 里（再试一次可能又等一整个 timeout_s，次数不许配大）。
SERVER_RETRY_DEFAULTS = {"server_error_retries": 1, "server_error_wait_s": 3.0}
_SERVER_RETRY_LIMITS = {"server_error_retries": (0, 3), "server_error_wait_s": (0.0, 30.0)}


def _server_retry(cfg: dict) -> tuple[int, float]:
    """(5xx 时自动再试几次, 每次先等几秒)。写坏的（不是数、NaN、负数）当没写，越界的夹回去。"""
    req = cfg.get("request") or {}
    got: dict = {}
    for key, default in SERVER_RETRY_DEFAULTS.items():
        lo, hi = _SERVER_RETRY_LIMITS[key]
        raw = req.get(key, default) if isinstance(req, dict) else default
        try:
            value = float(raw)
        except (TypeError, ValueError):
            value = float(default)
        if isinstance(raw, bool) or value != value:     # True / NaN 都不是数
            value = float(default)
        got[key] = min(max(value, lo), hi)
    return int(got["server_error_retries"]), got["server_error_wait_s"]


def _pause_unless_stopped(seconds: float, should_stop) -> bool:
    """等 `seconds` 秒；这期间要停就当场交回 True（停止键在等着再试时照样一秒内有用）。"""
    end = time.monotonic() + max(0.0, seconds)
    while True:
        if should_stop is not None and _asked_to_stop(should_stop):
            return True
        left = end - time.monotonic()
        if left <= 0:
            return False
        time.sleep(min(_STOP_POLL_S, left))


def llm_ready(cfg: dict | None = None, *, use_vision: bool = False) -> bool:
    """后端是否可用（mock 视为可用，便于全流程联调）。"""
    cfg = cfg if cfg is not None else load_llm_config()
    if cfg.get("mock"):
        return True
    _, model, key, _ = _pick_backend(cfg, use_vision)
    return bool(model) and bool(key) and not key.startswith("TODO")


# ---------- 结果结构 ----------

@dataclass
class ToolCall:
    """一次工具调用请求（模型发起）。arguments 为原始 JSON 字符串，解析由调用方做。"""

    call_id: str
    name: str
    arguments: str


@dataclass
class ChatResult:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    finish_reason: str = ""
    #: 平台回的用量原样（prompt_tokens / completion_tokens / prompt_tokens_details.cached_tokens…）。
    #: 2026-10-06 固定开销瘦身：此前全仓不收这一格，「一次调用花了多少 token」量不出来。
    #: mock、被停下、平台没给时是空 dict——**空的意思是「不知道」，不是 0**。
    usage: dict = field(default_factory=dict)

    @property
    def stopped(self) -> bool:
        """用户按了「停止」。"""
        return self.finish_reason == "stopped"

    @property
    def truncated(self) -> bool:
        """**输出被平台的长度上限截断了**（2026-09-23 补，判据收在这一处）。

        四个消费方原先一律只判 `== "stopped"`，从没有人判过 `"length"`。
        被截断时回来的是半截 JSON，`extract_json_object` 返 None，调用方于是打
        「模型这次没有按格式回答，请再试一次」——**那句话是假的，而且重试不可能好转**
        （同一份原件、同一个上限，下一次照样在同一处断）。人看到那句话，读到的意思
        正是「模型又忘了规矩」。判据只此一处，别在四个消费方各写一遍。
        """
        return self.finish_reason == "length"

    @property
    def truncated_note(self) -> str:
        """被截断时说给人听的那句话（铁律 6）。没被截断返回空串。"""
        if not self.truncated:
            return ""
        return ("这一次的输出被模型平台按长度截断了，交回来的内容是半截的，"
                "多半是这份原件太长、或者逐片明细太多。")


# ---------- mock ----------

_MOCK_PREFIX = "【演示样例·mock 模式】"


def _mock_result(messages: list[dict], stream_cb) -> ChatResult:
    """mock 固定样例：复读最后一条用户消息的前 40 字，标注演示身份，绝不出数。"""
    last_user = next(
        (m for m in reversed(messages) if m.get("role") == "user"), {"content": ""}
    )
    content = last_user.get("content")
    if isinstance(content, list):
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    text = f"{_MOCK_PREFIX}已收到：{str(content)[:40]}。mock 模式不联网、不出真实数据。"
    if stream_cb is not None:
        for i in range(0, len(text), 8):
            stream_cb(text[i:i + 8])
    return ChatResult(content=text, finish_reason="stop")


# ---------- 停止守望（2026-10-04 W15） ----------

#: 守望线程多久问一次「停不停」。0.2 秒 = 按停止之后最多再等这么久（同 bll/brain/client）
_STOP_POLL_S = 0.2


def _asked_to_stop(should_stop) -> bool:
    """问一次「停不停」。问不出（回调自己抛了）按不停算，照常往下走。"""
    try:
        return bool(should_stop())
    except Exception as exc:  # noqa: BLE001 - 回调坏了不能把这次调用拖死
        print(f"[llm] 问「停不停」出错：{type(exc).__name__}", file=sys.stderr, flush=True)
        return False


def _stop_requested(watch, should_stop) -> bool:
    """这次调用是不是被叫停的：守望线程已动过手，或此刻问下来就是要停。"""
    if watch is not None and watch.fired:
        return True
    return should_stop is not None and _asked_to_stop(should_stop)


class _StopWatch:
    """模型调用在等的时候另起的守望线程：每 `_STOP_POLL_S` 秒问一次「停不停」，要停就调一次 `on_stop`
    （关掉这次请求的 httpx 客户端，卡在等首字 / 等回话上的那个 socket 当场报错，调用就此停下）。

    照搬 `bll/brain/client._StopWatch`：`stop()` 之后**绝不会再调 `on_stop`**（锁住判断与调用）；
    守望线程是 daemon，最多晚 `_STOP_POLL_S` 秒自己退出。
    """

    def __init__(self, stopped, on_stop) -> None:
        self._stopped = stopped
        self._on_stop = on_stop
        self._done = threading.Event()
        self._lock = threading.Lock()
        self.fired = False
        self._thread = threading.Thread(target=self._run, name="llm-stopwatch", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._done.wait(_STOP_POLL_S):
            try:
                want = bool(self._stopped())
            except Exception as exc:  # noqa: BLE001 - 问不出就不守了，照流式那一层逐行的判断走
                print(f"[llm] 守望线程问「停不停」出错：{type(exc).__name__}", file=sys.stderr, flush=True)
                return
            if not want:
                continue
            with self._lock:
                if self._done.is_set():
                    return
                self.fired = True
                try:
                    self._on_stop()
                except Exception as exc:  # noqa: BLE001 - 关不掉就等超时，不能让守望线程抛
                    print(f"[llm] 停止时关连接没成：{type(exc).__name__}", file=sys.stderr, flush=True)
            return

    def stop(self) -> None:
        with self._lock:
            self._done.set()


class _Sender:
    """把「发请求、等到回话头」放到一条 daemon 线程上做，调用线程每 `_STOP_POLL_S` 秒问一次停不停。

    2026-10-04 复核补：`_StopWatch` 关客户端只断得开**已经连上**的那一下（等首字、等下一段）。
    还在连的时候（DNS、TCP 握手、TLS 握手卡住——慢网、防火墙吞了握手包），httpcore 手里还没有
    连接对象，`client.close()` 什么都关不到，原先要干等到 `timeout_s`（120 秒）才停，关窗也就等这么久。
    这里调用线程不陪它等：要停就当场按「用户中断」交回，那条线程连上 / 超时之后自己收尾
    （拿到的回话没人要就关掉）。
    """

    def __init__(self, client: httpx.Client, request: httpx.Request, stream: bool) -> None:
        self._client = client
        self._request = request
        self._stream = stream
        self._lock = threading.Lock()
        self._done = threading.Event()
        self._abandoned = False
        self.resp = None
        self.exc = None
        threading.Thread(target=self._run, name="llm-send", daemon=True).start()

    def _run(self) -> None:
        resp = None
        exc = None
        try:
            resp = self._client.send(self._request, stream=self._stream)
        except Exception as e:  # noqa: BLE001 - 交给调用线程按原样处理
            exc = e
        with self._lock:
            drop = self._abandoned
            if not drop:
                self.resp, self.exc = resp, exc
            self._done.set()
        if drop and resp is not None:
            try:
                resp.close()
            except Exception:  # noqa: BLE001 - 没人要的回话，关不掉也无妨
                pass

    def wait(self, stopped) -> "httpx.Response | None":
        """等回话头。要停了返回 None（这一次就算停下了）；出错原样抛给调用线程。"""
        while not self._done.wait(_STOP_POLL_S):
            if stopped():
                with self._lock:
                    if not self._done.is_set():
                        self._abandoned = True
                        return None
                break
        if self.exc is not None:
            raise self.exc
        return self.resp


def _send(client: httpx.Client, request: httpx.Request, *, stream: bool,
          watch, should_stop) -> "httpx.Response | None":
    """发请求。不带 should_stop 时就在本线程发（老行为）；带了就交给 `_Sender`，要停返回 None。"""
    if should_stop is None:
        return client.send(request, stream=stream)
    return _Sender(client, request, stream).wait(lambda: _stop_requested(watch, should_stop))


# ---------- 用量回调（2026-11-15）----------
#
# 由来：用户问「百炼的欠费都是在哪里花的 token？」，查下来**转格式这一路的 token 数从没记过**——平台每次都回了
# `usage`（`ChatResult.usage`），只有明言AI 的对话记进了 `对话用量记录.log`，一次转合同调了十来次模型（填表两遍、
# 看图两遍、写法整理、合议、复查……）各花了多少只能按字数估。用户「可以做」之后，沙箱真跑（`tools/measure_doc_fill.py`
# 的 `--sandbox`、`tools/run_compare_groups.py`）接上这个回调、逐次记进沙箱里的回执。
#
# 口径：**缺省一个都没有**——生产里没人接，`chat` / `embed` 的行为与请求一个字节不变；接上的回调每真发一次请求
# （含 5xx 自动再试、改了参数重发的那一次）叫一遍，拿到的是一份事件 dict 的副本：
#   kind（chat / embed / parsex）、model、vision、usage（平台回的原样，**空 = 不知道，不是 0**）、seconds、
#   finish（stop / length / stopped / tool_calls…，没成是 error）、status（没成时的 HTTP 状态码，连不上是 0）、
#   code（没成时平台的错误码，`_error_code` 那种写法，如 arrearage）。
# mock 不叫（没打网）。回调里抛什么都吞掉、只打一行——记账绝不能把一次调用弄失败；回调可能在任何线程上被叫，
# 要线程安全由回调自己管。

_USAGE_LISTENERS: list = []
_USAGE_LOCK = threading.Lock()


def add_usage_listener(fn) -> None:
    """接上一个用量回调（同一个接两次只算一次）。"""
    with _USAGE_LOCK:
        if fn not in _USAGE_LISTENERS:
            _USAGE_LISTENERS.append(fn)


def remove_usage_listener(fn) -> None:
    """摘掉一个用量回调（没接过也不报错）。"""
    with _USAGE_LOCK:
        if fn in _USAGE_LISTENERS:
            _USAGE_LISTENERS.remove(fn)


def _tell_usage(*, kind: str, model: str, vision: bool, seconds: float, usage: dict | None = None,
                finish: str = "", error: "LlmError | None" = None) -> None:
    with _USAGE_LOCK:
        listeners = list(_USAGE_LISTENERS)
    if not listeners:
        return
    event = {"kind": kind, "model": str(model or ""), "vision": bool(vision), "seconds": round(float(seconds), 2),
             "usage": dict(usage or {}), "finish": "error" if error is not None else str(finish or ""),
             "status": int(getattr(error, "status", 0) or 0) if error is not None else 0,
             "code": _error_code(getattr(error, "upstream", "")) if error is not None else ""}
    for fn in listeners:
        try:
            fn(dict(event))
        except Exception as exc:  # noqa: BLE001 - 记账绝不能把一次调用弄失败
            print(f"[llm] 用量回调出错（不影响本次）: {exc!r}", file=sys.stderr, flush=True)


def report_usage(*, kind: str, model: str, seconds: float, usage: dict | None = None, finish: str = "") -> None:
    """不走 `chat` / `embed`、但同样花这个账户的钱的调用自己报一次（ParseX 文档解析，`bll/formats/parsex.py`）。
    `usage` 里放它自己的计量（ParseX 是 `pages`）；没成 `finish="error"`。"""
    _tell_usage(kind=kind, model=model, vision=False, seconds=seconds, usage=usage, finish=finish)


# ---------- 主调用 ----------

def chat(
    messages: list[dict],
    *,
    cfg: dict | None = None,
    tools: list[dict] | None = None,
    use_vision: bool = False,
    json_mode: bool = False,
    temperature: float = 0.2,
    stream_cb=None,
    should_stop=None,
    model: str = "",
    thinking: bool | None = None,
    extra: dict | None = None,
) -> ChatResult:
    """调模型。stream_cb 非空则走 SSE 流式（每个文本增量回调一次）；
    模型请求工具时 ChatResult.tool_calls 非空（流式下增量已拼装完整）。
    mock 模式不打网返回演示样例。

    should_stop：可选的中断查询函数（UI 停止按钮 / 关窗）。流式时每收一个分片检查一次，
    另有守望线程每 0.2 秒查一次（等首字、非流式整次等回话时也断得开，2026-10-04 W15）；
    返回 True 就断开连接并把已收到的内容原样返回（`finish_reason="stopped"`）——不抛异常，
    调用方按正常结果处理。

    model：**只覆盖模型名**，base_url / api_key / 超时仍取配置里对应那段
    （2026-09-11 对话分流用，见 bll/ai/router.py）。空串 = 用配置里的模型。
    换服务商必须改 llm.yaml——数据口径只授权了 DeepSeek 与阿里百炼两家，
    这个参数够不着那一层。

    extra：平台专有字段，**浅合并进请求顶层**（百炼的 OpenAI 兼容协议把 `enable_search` /
    `search_options` 这类放在顶层，`enable_thinking` 就是先例；2026-10-12 联网查用）。
    `_PAYLOAD_FIXED` 里那几个键（model / messages / tools / stream…）由 chat 自己按参数写，
    extra 里同名的一律不采。缺省 None = 请求体一个字节不变。
    """
    cfg = cfg if cfg is not None else load_llm_config()
    if cfg.get("mock"):
        return _mock_result(messages, stream_cb)
    base_url, default_model, api_key, timeout_s = _pick_backend(cfg, use_vision)
    model = str(model or "").strip() or default_model
    if model != default_model:
        from bll import model_limits as _limits

        # 「换模型名」那几格写着退役的名字（装机那天冻进安装目录的老配置里的 qwen3.8-flash 这类）：用这一段自己的模型。
        # 唯一不动的：看图调用、名字正是 llm.yaml 文本段配着的那个——照原样排版看图认不出时换文本段那个模型再认一次
        # （`pdf_excel_scan.strong_model`），那个名字是服务器下发的
        text_model = str((cfg.get("text") or {}).get("model") or "").strip()
        if not (use_vision and model == text_model) and _limits.retired(model):
            model = default_model
    if not base_url or not model:
        raise LlmError("模型服务未配置（config/llm.yaml 的 text/vision 段）")
    if not api_key or api_key.startswith("TODO"):
        which = "视觉模型（vision.api_key）" if use_vision else "文本模型（text.api_key）"
        raise LlmError(f"{which} API key 未配置")

    payload: dict = {"model": model, "messages": messages, "temperature": temperature}
    if tools:
        payload["tools"] = tools
    if json_mode:
        from bll import model_limits as _limits

        # qwen4 那一族带 json_object、关着思考链时常交回顶层数组（2026-11-17 实测），只靠提示词要 JSON；
        # 哪几族不发写在 model_limits.yaml 的 protocol 段（`json_object_ok`）
        if _limits.json_object_ok(model):
            payload["response_format"] = {"type": "json_object"}
    if thinking is not None:
        # 百炼的思考链开关。**缺省不传**（None）——对话页、料单识别那几条行为逐字不变。
        # 2026-09-16 实测：同一份一页合同、同一段提示词，开着思考链 216.9 秒
        #（reasoning_tokens 7766），`enable_thinking: false` 之后 9.5 秒，
        # 三行明细逐格相同。抽取这类「照抄原文」的活不需要它想。
        payload["enable_thinking"] = bool(thinking)
    for key, value in (extra or {}).items():
        if key in _PAYLOAD_FIXED:
            continue            # 这几个由上面按参数写，不让 extra 顶掉
        payload[key] = value

    # 模型服务一次能收多少（2026-10-22 调查，`bll/model_limits.py`）：超了不发、说原因——原先是服务器回一句英文 400；
    # 输入大的、带整份 PDF 的首字本来就要等很久，两段回传之间最长等多久跟着放宽（原先照 120 秒等，活没出错也算「没有回音」）
    from bll import model_limits

    limits = model_limits.load()
    # **max_tokens 显式发、发到服务的上限**（2026-10-25）：不发时平台按各模型自己的缺省截——deepseek-v4.1-flash 缺省 8192，
    # 79 行订货明细的 JSON 就被切成半截（qwen 不发也写得完 2 万 token，所以此前没撞到）。131072 四个模型都收（qwen3.8-max /
    # flash、deepseek-v4.1-flash、kimi-k3 实测）；哪天来个上限更小的模型，400 原文里带着数就由 `_param_fix` 学下来。
    # 调用方在 `extra` 里明说的照它的
    if "max_tokens" not in payload and "max_completion_tokens" not in payload:
        payload["max_tokens"] = int(limits["service"]["max_output_tokens"])
    est = model_limits.estimate(payload, limits["budget"])
    too_big = model_limits.problem(payload, limits["budget"], est, limits["service"])
    if too_big:
        print(f"[llm] model={model} vision={use_vision} 没发：{too_big}（估算 {est.tokens} token、"
              f"请求体 {est.body_bytes} 字节、{len(est.uris)} 个 data URI）", file=sys.stderr, flush=True)
        raise LlmError(too_big, retryable=False)
    timeout_s = model_limits.read_timeout(est, timeout_s, limits["budget"])

    if should_stop is not None and _asked_to_stop(should_stop):
        # 还没发就已经要停了：一个字节都不发（与流式「收第一行就停」结果相同，只是不白打一次网）
        print(f"[llm] model={model} vision={use_vision} 发出之前已要求停止，没发请求",
              file=sys.stderr, flush=True)
        return ChatResult(finish_reason="stopped")

    # 某个模型不认的参数（2026-10-24 百炼上的 kimi/kimi-k3.1-pro-highspeed：带 `enable_thinking: false` 一律 400，回的那句
    # 「invalid temperature: only 0.6 is allowed for this model」还把人往温度上引）：本次运行里学过的先照学的改，没学过的
    # 撞一次 400 就改一次参数重发，成了记住（`_param_fix`）
    _apply_param_memo(payload)

    # 模型服务回 5xx（百炼的 InternalError.Algo 这类，它自己写着「稍后再试」）：隔几秒自动再试，次数见 `_server_retry`。
    # 5xx 是在状态行上回的，这时一个字都还没交给 stream_cb，再试一次不会把半截内容交两遍。
    retries, wait_s = _server_retry(cfg)
    attempt = 0
    fixed_params = False
    while True:
        t_call = time.monotonic()
        try:
            result = _call_once(base_url, api_key, payload, timeout_s, use_vision, stream_cb, should_stop)
        except LlmError as e:
            _tell_usage(kind="chat", model=payload["model"], vision=use_vision,
                        seconds=time.monotonic() - t_call, error=e)
            if e.status == 400 and not fixed_params and _param_fix(payload, e.upstream):
                # 400 也是在状态行上回的，一个字都没交给 stream_cb，改了参数再发不会交两遍
                fixed_params = True
                print(f"[llm] model={model} vision={use_vision} 模型不认的参数已改，再发一次", file=sys.stderr, flush=True)
                continue
            if attempt >= retries or not 500 <= e.status < 600:
                raise
            attempt += 1
            print(f"[llm] model={model} vision={use_vision} 上游 {e.status}，"
                  f"{wait_s:.1f} 秒后自动再试（第 {attempt} 次）", file=sys.stderr, flush=True)
            if _pause_unless_stopped(wait_s, should_stop):
                print(f"[llm] model={model} vision={use_vision} 等着再试时已要求停止，没再发请求",
                      file=sys.stderr, flush=True)
                return ChatResult(finish_reason="stopped")
        else:
            _tell_usage(kind="chat", model=payload["model"], vision=use_vision,
                        seconds=time.monotonic() - t_call, usage=result.usage, finish=result.finish_reason)
            if json_mode and "response_format" not in payload:
                _close_json_tail(result, model)
            return result


def _close_json_tail(result: "ChatResult", model: str) -> None:
    """要 JSON、没发 json_object 的那一次（qwen4 那一族，见 `model_limits.json_object_ok`），交回的 JSON 只差末尾几个收尾括号时补齐
    （就地改 `result.content`，打一行日志）。

    2026-11-17 销售仓真跑：qwen4-max 不带 json_object 时，纪要那一路（约 5600 字）6 遍里 1 遍末尾少了最后一个「}」，前面一个字不缺。
    只在这几样都成立时补：**不是被截断的**（`finish_reason` 不是 length——截断的那份照旧由调用方说「被截断」，补齐会把半截当成整份）、
    不是按了停止的、原文本来解析不了、字符串都合上了、括号对得上、最后一个字是一个值的结尾（不是逗号冒号），补完是一个对象。"""
    if result.stopped or result.truncated or result.finish_reason == "length":
        return
    text = str(result.content or "")
    if not text.strip() or extract_json_object(text) is not None:
        return
    fixed = _closed_json(text)
    if fixed is None:
        return
    print(f"[llm] model={model} 交回的 JSON 末尾少了收尾括号，已补齐", file=sys.stderr, flush=True)
    result.content = fixed


def _closed_json(text: str) -> str | None:
    """`_close_json_tail` 的那一下：照字符串外的 `{` `[` 栈补齐收尾括号，补完能解析成对象才交回。"""
    cleaned = text.replace("```json", "").replace("```", "").strip()
    start = cleaned.find("{")
    if start < 0:
        return None
    body = cleaned[start:]
    stack: list[str] = []
    in_str = escape = False
    for ch in body:
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]":
            if not stack or stack.pop() != ch:
                return None
    if in_str or not stack:
        return None
    last = body.rstrip()[-1:]
    if not last or last in ",:{[":
        return None
    fixed = body.rstrip() + "".join(reversed(stack))
    try:
        obj = json.loads(fixed, strict=False)
    except ValueError:
        return None
    return fixed if isinstance(obj, dict) else None


#: 本次运行里学到的「这个模型不认哪个参数」：模型名 → 要改的（`drop_thinking`：去掉 enable_thinking；`temperature`：钉成这个数）。
#: 只记内存——平台哪天认了，重开程序就恢复原样
_PARAM_MEMO: dict[str, dict] = {}
_ONLY_ALLOWED_RE = re.compile(r"invalid (\w+): only ([0-9.]+) is allowed", re.I)
#: 「max_tokens 上限是多少」两种写法：区间 `[1, 32768]`，或 max_tokens 后面跟着的那个数
_MAX_TOKENS_RE = re.compile(r"max_tokens[^0-9\[]{0,80}?\[\s*\d+\s*,\s*(\d+)\s*\]|max_tokens[^0-9]{0,80}?(\d{3,})", re.I)


def _apply_param_memo(payload: dict) -> None:
    memo = _PARAM_MEMO.get(str(payload.get("model") or ""))
    if not memo:
        return
    if memo.get("drop_thinking"):
        payload.pop("enable_thinking", None)
    if "temperature" in memo and "temperature" in payload:
        payload["temperature"] = memo["temperature"]
    if "max_tokens" in memo and "max_tokens" in payload:
        payload["max_tokens"] = min(int(payload["max_tokens"]), int(memo["max_tokens"]))


def _param_fix(payload: dict, upstream: str) -> bool:
    """按模型服务回的 400 原文改一次参数，回改没改。只认两种：
    ① 「invalid temperature: only X is allowed」——带着 `enable_thinking: false` 时先去掉它（2026-10-24 实测 kimi-k3.1：
       去掉就通、温度 0.0 照收，那句温度是误导；真只认一个温度的模型下一轮再撞上才钉温度）；② 原文点名 enable_thinking / thinking 不支持。
    改成了就记进 `_PARAM_MEMO`，这次运行里同一个模型直接照改。"""
    model = str(payload.get("model") or "")
    low = str(upstream or "").lower()
    memo = _PARAM_MEMO.setdefault(model, {})
    got = _ONLY_ALLOWED_RE.search(low)
    if "enable_thinking" in payload and not memo.get("drop_thinking") and (
            got is not None or "thinking" in low):
        payload.pop("enable_thinking", None)
        memo["drop_thinking"] = True
        return True
    if got is not None and got.group(1) == "temperature" and "temperature" in payload:
        try:
            value = float(got.group(2))
        except ValueError:
            return False
        if payload.get("temperature") != value:
            payload["temperature"] = value
            memo["temperature"] = value
            return True
    cap = _MAX_TOKENS_RE.search(low)
    if cap is not None and "max_tokens" in payload:
        try:
            value = int(cap.group(1) or cap.group(2))
        except (TypeError, ValueError):
            value = 0
        if 0 < value < int(payload["max_tokens"]):
            payload["max_tokens"] = value
            memo["max_tokens"] = value
            return True
    if not memo:
        _PARAM_MEMO.pop(model, None)
    return False


def reset_param_memo() -> None:
    """清掉本次运行里学到的参数改法（测试用）。"""
    _PARAM_MEMO.clear()


def _call_once(base_url: str, api_key: str, payload: dict, timeout_s: float, use_vision: bool,
               stream_cb, should_stop) -> ChatResult:
    """发一次请求（流式或非流式），连接层的错换成中文 `LlmError`。"""
    model = payload["model"]
    t0 = time.monotonic()
    try:
        if stream_cb is None:
            if should_stop is None:
                # 不带 should_stop 时按老的六个参数调（`tests/test_ai_routing.py` 换掉它时就是这个形状）
                return _post_once(base_url, api_key, payload, timeout_s, use_vision, t0)
            return _post_once(base_url, api_key, payload, timeout_s, use_vision, t0,
                              should_stop=should_stop)
        return _post_stream(base_url, api_key, payload, timeout_s, use_vision, t0,
                            stream_cb, should_stop)
    except httpx.HTTPError as e:
        waited = time.monotonic() - t0
        print(f"[llm] model={model} vision={use_vision} 耗时={waited:.1f}s"
              f" 结果=连接失败:{e.__class__.__name__}", file=sys.stderr, flush=True)
        raise LlmError(_conn_error_text(e, use_vision, timeout_s=timeout_s,
                                        waited_s=waited)) from e


def _post_once(base_url: str, api_key: str, payload: dict, timeout_s: float,
               use_vision: bool, t0: float, should_stop=None) -> ChatResult:
    client = httpx.Client(timeout=timeout_s)
    watch = _StopWatch(should_stop, client.close) if should_stop is not None else None
    try:
        request = client.build_request(
            "POST",
            base_url + "/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json=payload,
        )
        resp = _send(client, request, stream=False, watch=watch, should_stop=should_stop)
        if resp is None:
            print(f"[llm] model={payload['model']} vision={use_vision}"
                  f" 耗时={time.monotonic() - t0:.1f}s 完成=用户中断（还在连 / 等回话时停下）",
                  file=sys.stderr, flush=True)
            return ChatResult(finish_reason="stopped")
    except Exception:
        if _stop_requested(watch, should_stop):
            print(f"[llm] model={payload['model']} vision={use_vision}"
                  f" 耗时={time.monotonic() - t0:.1f}s 完成=用户中断（等回话时断开）",
                  file=sys.stderr, flush=True)
            return ChatResult(finish_reason="stopped")
        raise
    finally:
        if watch is not None:
            watch.stop()
        client.close()
    if _stop_requested(watch, should_stop):
        # 回话刚好在按停止的那一刻到了：照「已停下来」交回，不把这一次的结果当成正常完成
        return ChatResult(finish_reason="stopped")
    print(f"[llm] model={payload['model']} vision={use_vision}"
          f" 耗时={time.monotonic() - t0:.1f}s 状态={resp.status_code}",
          file=sys.stderr, flush=True)
    if resp.status_code != 200:
        print(f"[llm] 上游非 200 响应体: {resp.text[:500]}", file=sys.stderr, flush=True)
        raise LlmError(_http_error_text(resp.status_code, resp.text, str(payload.get("model") or "")),
                       retryable=_http_retryable(resp.status_code, resp.text), status=resp.status_code,
                       upstream=resp.text)
    try:
        msg = resp.json()["choices"][0]
        content = msg["message"].get("content") or ""
        raw_calls = msg["message"].get("tool_calls") or []
        calls = [
            ToolCall(
                call_id=str(c.get("id") or f"call_{i}"),
                name=str((c.get("function") or {}).get("name") or ""),
                arguments=str((c.get("function") or {}).get("arguments") or "{}"),
            )
            for i, c in enumerate(raw_calls)
        ]
        usage = resp.json().get("usage")
        return ChatResult(content=content, tool_calls=calls,
                          finish_reason=str(msg.get("finish_reason") or ""),
                          usage=dict(usage) if isinstance(usage, dict) else {})
    except (KeyError, IndexError, ValueError) as e:
        print(f"[llm] 响应结构异常: {resp.text[:500]}", file=sys.stderr, flush=True)
        raise LlmError("模型没有返回内容") from e


def _post_stream(base_url: str, api_key: str, payload: dict, timeout_s: float,
                 use_vision: bool, t0: float, stream_cb, should_stop=None) -> ChatResult:
    """SSE 流式：data: 行逐条解析；文本增量回调；tool_calls 按 index 增量拼装。

    should_stop 返回 True 时跳出循环（with 块退出即断连），已收内容照常返回。
    卡在等首字 / 等下一段上时由守望线程关掉客户端断开（2026-10-04 W15），同样按「用户中断」交回。
    """
    payload = dict(payload)
    payload["stream"] = True
    # 流式缺省不报用量；要它在最后一个分片（choices 为空的那一个）里带回来（2026-10-06）
    payload["stream_options"] = {"include_usage": True}
    content_parts: list[str] = []
    client = httpx.Client(timeout=timeout_s)
    watch = _StopWatch(should_stop, client.close) if should_stop is not None else None
    try:
        return _read_stream(client, base_url, api_key, payload, use_vision, t0,
                            stream_cb, should_stop, content_parts, watch=watch)
    except LlmError:
        raise
    except Exception:
        if _stop_requested(watch, should_stop):
            print(f"[llm] model={payload['model']} vision={use_vision} 流式"
                  f" 耗时={time.monotonic() - t0:.1f}s 完成=用户中断（等回传时断开）",
                  file=sys.stderr, flush=True)
            # 中断时不返回半截的 tool_calls：参数可能没拼完，执行了会出错
            return ChatResult(content="".join(content_parts), finish_reason="stopped")
        raise
    finally:
        if watch is not None:
            watch.stop()
        client.close()


def _read_stream(client: httpx.Client, base_url: str, api_key: str, payload: dict,
                 use_vision: bool, t0: float, stream_cb, should_stop,
                 content_parts: list[str], watch=None) -> ChatResult:
    """`_post_stream` 的读流那一段。`content_parts` 由调用方给：被守望线程断开时已收的内容还在它手上。"""
    finish_reason = ""
    usage: dict = {}
    # index → {"id":…, "name":…, "arguments": 累积串}
    pending: dict[int, dict] = {}
    stopped = False
    request = client.build_request(
        "POST",
        base_url + "/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        json=payload,
    )
    resp = _send(client, request, stream=True, watch=watch, should_stop=should_stop)
    if resp is None:
        # 还在连 / 等回话头时就停下了（2026-10-04 复核补：TLS 握手卡住也停得下）
        print(f"[llm] model={payload['model']} vision={use_vision} 流式"
              f" 耗时={time.monotonic() - t0:.1f}s 完成=用户中断（还在连时停下）",
              file=sys.stderr, flush=True)
        return ChatResult(finish_reason="stopped")
    with contextlib.closing(resp):
        if resp.status_code != 200:
            body = resp.read().decode("utf-8", errors="replace")
            print(f"[llm] 流式上游非 200: {body[:500]}", file=sys.stderr, flush=True)
            raise LlmError(_http_error_text(resp.status_code, body, str(payload.get("model") or "")),
                           retryable=_http_retryable(resp.status_code, body), status=resp.status_code,
                           upstream=body)
        for line in resp.iter_lines():
            if should_stop is not None and _asked_to_stop(should_stop):
                stopped = True
                break      # 退出 with 即断连；已收内容原样返回
            if not line or not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                chunk = json.loads(data)
            except ValueError:
                continue  # 心跳/坏行跳过，不因单行崩流
            if isinstance(chunk, dict) and isinstance(chunk.get("error"), dict) and not chunk.get("choices"):
                # 流里夹着的 `error` 帖（2026-10-25）：百炼中途中止生成时发的就是它（`data: {"error": {...}}`，之后流就断了）。
                # 原先被下面「没有 choices 就跳过」那一句吞掉：流到此结束、记成「完成=stop」、用量那一帖也没有，
                # 半截正文交回去被调用方说成「模型输出不是 JSON」——中止的真因一个字都没上过屏
                raise _stream_error(chunk["error"], payload["model"], use_vision, time.monotonic() - t0)
            if isinstance(chunk.get("usage"), dict):
                usage = dict(chunk["usage"])
            choices = chunk.get("choices") or []
            if not choices:
                continue
            choice = choices[0]
            delta = choice.get("delta") or {}
            piece = delta.get("content")
            if piece:
                content_parts.append(piece)
                stream_cb(piece)
            for tc in delta.get("tool_calls") or []:
                idx = int(tc.get("index") or 0)
                slot = pending.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                if tc.get("id"):
                    slot["id"] = str(tc["id"])
                fn = tc.get("function") or {}
                if fn.get("name"):
                    slot["name"] += str(fn["name"])
                if fn.get("arguments"):
                    slot["arguments"] += str(fn["arguments"])
            if choice.get("finish_reason"):
                finish_reason = str(choice["finish_reason"])
    print(f"[llm] model={payload['model']} vision={use_vision} 流式"
          f" 耗时={time.monotonic() - t0:.1f}s"
          f" 完成={'用户中断' if stopped else (finish_reason or 'stop')}",
          file=sys.stderr, flush=True)
    if stopped:
        # 中断时不返回半截的 tool_calls：参数可能没拼完，执行了会出错
        return ChatResult(content="".join(content_parts), finish_reason="stopped")
    calls = [
        ToolCall(call_id=slot["id"] or f"call_{idx}", name=slot["name"],
                 arguments=slot["arguments"] or "{}")
        for idx, slot in sorted(pending.items())
    ]
    return ChatResult(content="".join(content_parts), tool_calls=calls,
                      finish_reason=finish_reason or "stop", usage=usage)


# ---------- 图片辅助（喂模型用压缩版；原图归档不动） ----------
# 按路径读图的 `image_data_uri` 2026-10-04 卡顿与瘦身第五波删了：全仓零调用，调用方手上都已是字节

# ---------- 向量（OpenAI 兼容 /embeddings，2026-10-10 参考资料语义检索） ----------

#: 百炼 text-embedding-v4 一次最多收 10 条（每条 8192 token）；超过的在这里分批
EMBED_BATCH = 10


def _mock_embedding(text: str, dims: int) -> list[float]:
    """mock 模式的假向量：按字面二元组散列成 dims 维、单位化。同一段字永远同一个向量，字面相近的向量相近；
    **不代表语义**，只让离线流程走得通（pytest 全程 mock）。"""
    import hashlib
    import unicodedata

    folded = unicodedata.normalize("NFKC", str(text or "")).casefold()
    chars = [ch for ch in folded if not ch.isspace()]
    vec = [0.0] * max(1, int(dims))
    grams = [chars[i] + chars[i + 1] for i in range(len(chars) - 1)] or ["".join(chars)]
    for g in grams:
        if not g:
            continue
        h = hashlib.sha1(g.encode("utf-8")).hexdigest()
        vec[int(h[:8], 16) % len(vec)] += 1.0 if int(h[8], 16) % 2 == 0 else -1.0
    norm = sum(v * v for v in vec) ** 0.5
    if norm <= 0:
        vec[0] = 1.0
        return vec
    return [v / norm for v in vec]


def embed(texts: list[str], *, cfg: dict | None = None, model: str = "", dimensions: int = 0,
          timeout_s: float = 20.0) -> list[list[float]]:
    """几段字 → 几个向量（顺序对应）。走 llm.yaml **text 段**的 base_url 与 key（数据口径只授权了那两家；
    DeepSeek 没有这个接口，配成它会被拒、抛 `LlmError`）。`model` 必给（knowledge.yaml 的 embedding.model），
    `dimensions` 0 = 不传、用模型缺省。一次最多 `EMBED_BATCH` 条，多的分批。mock 模式回假向量（`_mock_embedding`）。"""
    cfg = cfg if cfg is not None else load_llm_config()
    texts = [str(t or "") for t in texts]
    if not texts:
        return []
    dims = int(dimensions or 0)
    if cfg.get("mock"):
        return [_mock_embedding(t, dims or 1024) for t in texts]
    base_url, _default_model, api_key, _timeout = _pick_backend(cfg, False)
    model = str(model or "").strip()
    if not base_url or not model:
        raise LlmError("向量模型未配置（llm.yaml 的 text 段 base_url 或 knowledge.yaml 的 embedding.model）")
    if not api_key or api_key.startswith("TODO"):
        raise LlmError("文本模型（text.api_key）API key 未配置")
    out: list[list[float]] = []
    for i in range(0, len(texts), EMBED_BATCH):
        out.extend(_embed_batch(base_url, api_key, model, dims, texts[i:i + EMBED_BATCH], float(timeout_s)))
    return out


def _embed_batch(base_url: str, api_key: str, model: str, dims: int, texts: list[str],
                 timeout_s: float) -> list[list[float]]:
    payload: dict = {"model": model, "input": texts, "encoding_format": "float"}
    if dims > 0:
        payload["dimensions"] = dims
    t0 = time.monotonic()
    try:
        with httpx.Client(timeout=timeout_s) as client:
            resp = client.post(base_url + "/embeddings", headers={"Authorization": f"Bearer {api_key}"},
                               json=payload)
    except httpx.HTTPError as e:
        print(f"[llm] embed model={model} n={len(texts)} 耗时={time.monotonic() - t0:.1f}s"
              f" 结果=连接失败:{e.__class__.__name__}", file=sys.stderr, flush=True)
        err = LlmError(_conn_error_text(e, False, timeout_s=timeout_s, waited_s=time.monotonic() - t0))
        _tell_usage(kind="embed", model=model, vision=False, seconds=time.monotonic() - t0, error=err)
        raise err from e
    print(f"[llm] embed model={model} n={len(texts)} 耗时={time.monotonic() - t0:.1f}s"
          f" 状态={resp.status_code}", file=sys.stderr, flush=True)
    if resp.status_code != 200:
        print(f"[llm] 上游非 200 响应体: {resp.text[:500]}", file=sys.stderr, flush=True)
        err = LlmError(_http_error_text(resp.status_code), retryable=_http_retryable(resp.status_code, resp.text),
                       status=resp.status_code, upstream=resp.text)
        _tell_usage(kind="embed", model=model, vision=False, seconds=time.monotonic() - t0, error=err)
        raise err
    try:
        usage = resp.json().get("usage")
        _tell_usage(kind="embed", model=model, vision=False, seconds=time.monotonic() - t0,
                    usage=usage if isinstance(usage, dict) else {}, finish="stop")
    except (AttributeError, ValueError):
        pass
    try:
        rows = resp.json()["data"]
        rows = sorted(rows, key=lambda r: int(r.get("index", 0)))
        vecs = [[float(x) for x in r["embedding"]] for r in rows]
    except (KeyError, TypeError, ValueError) as e:
        print(f"[llm] embed 响应结构异常: {resp.text[:500]}", file=sys.stderr, flush=True)
        raise LlmError("模型没有返回向量") from e
    if len(vecs) != len(texts):
        raise LlmError(f"模型回的向量数对不上（要 {len(texts)} 个回了 {len(vecs)} 个）")
    return vecs


def bytes_image_data_uri(data: bytes, max_edge: int = 1280, quality: int = 85) -> str:
    try:
        from PIL import Image
    except ImportError as e:
        raise LlmError("未安装 pillow，无法处理图片") from e
    try:
        with Image.open(io.BytesIO(data)) as im:
            # 先 thumbnail 再 convert：保住 JPEG DCT 缩放快路径（AnnotationApp 实测坑）
            im.thumbnail((max_edge, max_edge))
            im = im.convert("RGB")
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=quality)
    except OSError as e:
        raise LlmError("图片数据无法解析（格式损坏或非图片）", retryable=False) from e
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def attach_images(messages: list[dict], data_uris: list[str]) -> list[dict]:
    """把图片段挂到最后一条 user 消息上（OpenAI 兼容多模态 content）。无图原样返回。"""
    if not data_uris:
        return messages
    out = [dict(m) for m in messages]
    for i in range(len(out) - 1, -1, -1):
        if out[i].get("role") == "user":
            text = out[i]["content"]
            parts: list[dict] = [{"type": "text", "text": text}] if isinstance(text, str) else list(text)
            parts.extend({"type": "image_url", "image_url": {"url": u}} for u in data_uris)
            out[i] = {"role": "user", "content": parts}
            break
    return out


def attach_pdf(messages: list[dict], filename: str, data: bytes) -> list[dict]:
    """把**整份 PDF** 挂到最后一条 user 消息上（2026-09-16 实测查实的用法）。

    走的是 OpenAI 兼容的 file 段，平台在服务器端自己解析（usage 里会多出 image_tokens，
    约 2147 一页），**扫描件它自己会 OCR**——实测同一份扫描合同，直发读对了合同号，
    而我们「渲染成图 + 视觉模型」那条把年份抄错了一年。

    **只能走 text 段**：vision 段实测拒收 PDF（HTTP 400 "The image format is illegal
    and cannot be opened"），所以调用方别传 use_vision=True。
    """
    if not data:
        return messages
    uri = "data:application/pdf;base64," + base64.b64encode(data).decode("ascii")
    out = [dict(m) for m in messages]
    for i in range(len(out) - 1, -1, -1):
        if out[i].get("role") == "user":
            text = out[i]["content"]
            parts: list[dict] = [{"type": "text", "text": text}] if isinstance(text, str) else list(text)
            # file 段要放在文字**前面**：平台按顺序读，文件在后会被当成附注
            parts.insert(0, {"type": "file",
                             "file": {"filename": filename or "文件.pdf", "file_data": uri}})
            out[i] = {"role": "user", "content": parts}
            break
    return out


def snapshot_messages(messages: list[dict]) -> list[dict]:
    """落库快照：base64 图片段换占位文本（防库膨胀；原图在 files 表可追溯）。"""
    out: list[dict] = []
    for m in messages:
        content = m.get("content")
        if isinstance(content, list):
            parts = []
            n_img = 0
            for p in content:
                if isinstance(p, dict) and p.get("type") == "image_url":
                    n_img += 1
                    parts.append({"type": "text", "text": f"<图片{n_img}：base64 已略，原图见文件档案>"})
                elif isinstance(p, dict) and p.get("type") == "file":
                    # 整份 PDF 的 base64 同样不能落库（一份合同就是几 MB）
                    name = ((p.get("file") or {}).get("filename")) or "文件"
                    parts.append({"type": "text",
                                  "text": f"<整份 PDF「{name}」：base64 已略，原件见文件档案>"})
                else:
                    parts.append(p)
            out.append({"role": m.get("role"), "content": parts})
        else:
            out.append(m)
    return out


# ---------- JSON 输出解析防线 ----------

def scan_json_objects(text: str) -> list[dict]:
    """按花括号深度扫出文本里每个平衡的 {...}（忽略字符串内括号）。

    多段输出时贪婪正则会把多个对象拼成非法 JSON（AnnotationApp 实战 bug），
    平衡扫描逐个取出，由调用方挑最像目标的那个。
    """
    out: list[dict] = []
    depth = 0
    start = -1
    in_str = False
    escape = False
    for i, ch in enumerate(text):
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth > 0:
            depth -= 1
            if depth == 0 and start >= 0:
                try:
                    obj = json.loads(text[start:i + 1], strict=False)
                    if isinstance(obj, dict):
                        out.append(obj)
                except ValueError:
                    pass
                start = -1
    return out


def _lone_object(got) -> dict | None:
    """顶层是数组时：里面恰好一个对象就是它，否则 None。"""
    if isinstance(got, list) and len(got) == 1 and isinstance(got[0], dict):
        return got[0]
    return None


def extract_json_object(text: str) -> dict | None:
    """模型输出 → 单个 JSON 对象（剥代码围栏 → 直接解析 → 平衡扫描兜底）。失败返回 None。

    **顶层交回数组时不拿里面第一项顶上**（2026-11-17）：qwen4-max 关着思考链常交回 `[{…},{…}]`——那是把该装在对象里的一串
    直接交出来了，拿第一项当整份结果，键对不上的那一路就静默变空、谁都不报错。数组里恰好一个对象才用它，别的交回 None，
    调用方照「没按格式回答」那条路说（交成一串也认的几处自己另读，如 `pdf_excel_scan._json_list`）。

    **字符串里的控制字符照收**（`strict=False`，2026-11-17）：不发 json_object 之后，qwen4-max 把原文里的制表符、换行
    原样抄进 quote（料单是按 `\\t` 接格子的），严格解析当场拒收、一整份 75 行的料单成了「没按格式回答」。
    放宽的只有这一条，别的 JSON 语法照旧。
    """
    cleaned = text.replace("```json", "").replace("```", "").strip()
    try:
        obj = json.loads(cleaned, strict=False)
    except ValueError:
        obj = None
    else:
        if isinstance(obj, dict):
            return obj
        if isinstance(obj, list):
            return _lone_object(obj)
    # 前面带了一句话、后面才是数组的（「结果如下：[{…},{…}]」）：数组开头比第一个对象早，照数组那样认
    bracket, brace = cleaned.find("["), cleaned.find("{")
    if bracket >= 0 and (brace < 0 or bracket < brace):
        try:
            got, _end = json.JSONDecoder(strict=False).raw_decode(cleaned[bracket:])
        except ValueError:
            got = None
        if isinstance(got, list) and any(isinstance(x, dict) for x in got):
            return _lone_object(got)
    candidates = scan_json_objects(cleaned)
    return candidates[0] if candidates else None


# 进程一起来就记账（2026-12-18 省模型钱要拿真账对）：每次真发请求记一行到 <data_root>/logs/模型用量记录.log
from bll.ai import model_usage_log as _model_usage_log  # noqa: E402

add_usage_listener(_model_usage_log.on_usage)
