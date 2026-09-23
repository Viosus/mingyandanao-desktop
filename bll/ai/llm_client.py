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
"""

from __future__ import annotations

import base64
import io
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from bll.config import load_llm_config


class LlmError(Exception):
    """模型调用失败（网络/HTTP/配置缺失），message 为中文可展示文案。"""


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
        if use_vision:
            return (f"模型看图超时了{how_long}。行数多的料单本来就要一两分钟，"
                    "请稍后重试，或少放几张图片")
        return f"模型响应超时了{how_long}，请稍后重试"
    if "connect" in name or "network" in name or "proxy" in name:
        return "连不上模型服务，请检查网络后重试"
    return "调用模型时网络出错，请稍后重试"


def _http_error_text(status: int) -> str:
    if status in (401, 403):
        return "模型服务拒绝访问（API key 可能失效），请检查 config/llm.yaml"
    if status == 429:
        return "模型服务当前繁忙（调用太频繁），请稍等片刻再试"
    if status in (402, 413):
        return "模型服务暂不受理本次请求（额度或内容过大），请检查账户额度"
    if 500 <= status < 600:
        return "模型服务暂时故障，请稍后重试"
    return f"模型服务未能处理本次请求（{status}），请稍后重试"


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
        return ("这一次的输出被模型平台按长度截断了，交回来的内容是半截的——"
                "多半是这份原件太长、或者逐片明细太多。"
                "把文件拆成两份分别转，或者只放要出单据的那一份再试。")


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
) -> ChatResult:
    """调模型。stream_cb 非空则走 SSE 流式（每个文本增量回调一次）；
    模型请求工具时 ChatResult.tool_calls 非空（流式下增量已拼装完整）。
    mock 模式不打网返回演示样例。

    should_stop：可选的中断查询函数（UI 停止按钮）。流式时每收一个分片检查一次，
    返回 True 就断开连接并把已收到的内容原样返回——不抛异常，调用方按正常结果处理。

    model：**只覆盖模型名**，base_url / api_key / 超时仍取配置里对应那段
    （2026-09-11 对话分流用，见 bll/ai/router.py）。空串 = 用配置里的模型。
    换服务商必须改 llm.yaml——数据口径只授权了 DeepSeek 与阿里百炼两家，
    这个参数够不着那一层。
    """
    cfg = cfg if cfg is not None else load_llm_config()
    if cfg.get("mock"):
        return _mock_result(messages, stream_cb)
    base_url, default_model, api_key, timeout_s = _pick_backend(cfg, use_vision)
    model = str(model or "").strip() or default_model
    if not base_url or not model:
        raise LlmError("模型服务未配置——到设置页「大模型」登录公司账号自动连接，"
                       "或手工编辑 config/llm.yaml 的 text/vision 段")
    if not api_key or api_key.startswith("TODO"):
        which = "视觉模型（vision.api_key）" if use_vision else "文本模型（text.api_key）"
        raise LlmError(f"{which} API key 未配置——到设置页「大模型」"
                       "登录公司账号自动连接，或手工编辑 config/llm.yaml")

    payload: dict = {"model": model, "messages": messages, "temperature": temperature}
    if tools:
        payload["tools"] = tools
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    if thinking is not None:
        # 百炼的思考链开关。**缺省不传**（None）——对话页、料单识别那几条行为逐字不变。
        # 2026-09-16 实测：同一份一页合同、同一段提示词，开着思考链 216.9 秒
        #（reasoning_tokens 7766），`enable_thinking: false` 之后 9.5 秒，
        # 三行明细逐格相同。抽取这类「照抄原文」的活不需要它想。
        payload["enable_thinking"] = bool(thinking)

    t0 = time.monotonic()
    try:
        if stream_cb is None:
            return _post_once(base_url, api_key, payload, timeout_s, use_vision, t0)
        return _post_stream(base_url, api_key, payload, timeout_s, use_vision, t0,
                            stream_cb, should_stop)
    except httpx.HTTPError as e:
        waited = time.monotonic() - t0
        print(f"[llm] model={model} vision={use_vision} 耗时={waited:.1f}s"
              f" 结果=连接失败:{e.__class__.__name__}", file=sys.stderr, flush=True)
        raise LlmError(_conn_error_text(e, use_vision, timeout_s=timeout_s,
                                        waited_s=waited)) from e


def _post_once(base_url: str, api_key: str, payload: dict, timeout_s: float,
               use_vision: bool, t0: float) -> ChatResult:
    resp = httpx.post(
        base_url + "/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        json=payload,
        timeout=timeout_s,
    )
    print(f"[llm] model={payload['model']} vision={use_vision}"
          f" 耗时={time.monotonic() - t0:.1f}s 状态={resp.status_code}",
          file=sys.stderr, flush=True)
    if resp.status_code != 200:
        print(f"[llm] 上游非 200 响应体: {resp.text[:500]}", file=sys.stderr, flush=True)
        raise LlmError(_http_error_text(resp.status_code))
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
        return ChatResult(content=content, tool_calls=calls,
                          finish_reason=str(msg.get("finish_reason") or ""))
    except (KeyError, IndexError, ValueError) as e:
        print(f"[llm] 响应结构异常: {resp.text[:500]}", file=sys.stderr, flush=True)
        raise LlmError("模型没有返回内容，请重试一次") from e


def _post_stream(base_url: str, api_key: str, payload: dict, timeout_s: float,
                 use_vision: bool, t0: float, stream_cb, should_stop=None) -> ChatResult:
    """SSE 流式：data: 行逐条解析；文本增量回调；tool_calls 按 index 增量拼装。

    should_stop 返回 True 时跳出循环（with 块退出即断连），已收内容照常返回。
    """
    payload = dict(payload)
    payload["stream"] = True
    content_parts: list[str] = []
    finish_reason = ""
    # index → {"id":…, "name":…, "arguments": 累积串}
    pending: dict[int, dict] = {}
    stopped = False
    with httpx.stream(
        "POST",
        base_url + "/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        json=payload,
        timeout=timeout_s,
    ) as resp:
        if resp.status_code != 200:
            body = resp.read().decode("utf-8", errors="replace")
            print(f"[llm] 流式上游非 200: {body[:500]}", file=sys.stderr, flush=True)
            raise LlmError(_http_error_text(resp.status_code))
        for line in resp.iter_lines():
            if should_stop is not None and should_stop():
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
                      finish_reason=finish_reason or "stop")


# ---------- 图片辅助（喂模型用压缩版；原图归档不动） ----------

def image_data_uri(path: str, max_edge: int = 1280, quality: int = 85) -> str:
    try:
        data = Path(path).read_bytes()
    except OSError as e:
        raise LlmError(f"图片文件无法读取：{path}") from e
    return bytes_image_data_uri(data, max_edge=max_edge, quality=quality)


def bytes_image_data_uri(data: bytes, max_edge: int = 1280, quality: int = 85) -> str:
    try:
        from PIL import Image
    except ImportError as e:
        raise LlmError("未安装 pillow，无法处理图片（pip install pillow）") from e
    try:
        with Image.open(io.BytesIO(data)) as im:
            # 先 thumbnail 再 convert：保住 JPEG DCT 缩放快路径（AnnotationApp 实测坑）
            im.thumbnail((max_edge, max_edge))
            im = im.convert("RGB")
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=quality)
    except OSError as e:
        raise LlmError("图片数据无法解析（格式损坏或非图片）") from e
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
                    obj = json.loads(text[start:i + 1])
                    if isinstance(obj, dict):
                        out.append(obj)
                except ValueError:
                    pass
                start = -1
    return out


def extract_json_object(text: str) -> dict | None:
    """模型输出 → 单个 JSON 对象（剥代码围栏 → 直接解析 → 平衡扫描兜底）。失败返回 None。"""
    cleaned = text.replace("```json", "").replace("```", "").strip()
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            return obj
    except ValueError:
        pass
    candidates = scan_json_objects(cleaned)
    return candidates[0] if candidates else None
