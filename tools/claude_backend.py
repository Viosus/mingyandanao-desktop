# -*- coding: utf-8 -*-
"""黄金集的「和最强模型对照」：沙箱真跑时把问模型那一处换成 Claude（2026-12-14 用户拍板：「和最强模型对照是必要的」，选 Claude）。

为什么：用户要分清「读取不全、理解不全」到底是 qwen / kimi 不够强，还是工作流的问题。同一套题、同一条整理路，换成最强的模型再跑一遍：
最强的也做不出 = 原件或流程的问题；最强的做得出、qwen 做不出 = 模型的问题。

只在开发机的沙箱真跑里用（`run_compare_groups.py --claude`），**产品代码一行不碰、不随安装包**。装上之后整理那条路一字不改：
每一次 `llm_client._call_once`（OpenAI 兼容格式：文字段、图片 data URI、整份 PDF 的 file 段）就地翻成 Anthropic Messages API 发出去
（官方 Python SDK，不走 OpenAI 兼容接口），回答照旧变成 `ChatResult`——录回放、记用量、判分、归因都不用改。

**只许发黄金集里人核过的仿制单据**（2026-12-14 用户定的仿制程度：公司名、项目名、人名、电话、地址、账号税号换成假的，单价金额换成
别的数，尺寸、数量、玻璃配置、工艺照原样留）：`run_compare_groups.py` 在父进程与子进程各拦一道——组清单不在 `docs/黄金集/`、
那一组没写 `"仿制核过": true`、或本厂资料与规则快照不是黄金集里仿制过并核过的那一套（`"本厂资料核过": true`），就不发。
提示词里除了单据还有本厂资料与规则（真的那套里有客户名、员工名、电话、一份客户报价），所以那一套也要仿制（`tools/golden_make.py`）。
比对组、samples、图纸组的真单据与真规则只许发百炼与 DeepSeek（数据去向那条规矩），这里不放开。

- 模型 `claude-fable-5-2`（用户要「最强模型」）：思考链恒开、不传 thinking（传 disabled 是 400），深浅只用 `output_config.effort`，
  起步 high；不传 temperature（这一代传了是 400）；长输入一律流式，取整份回答。
- 拒答：服务端按拒答类别换一个模型接着答（`fallbacks: "default"`）；真换了的在用量里记 `fallback`，报告里看得出不是它自己答的。
  整条都拒答时 `finish_reason` 记 `refusal`，那一步交回的不是 JSON，归因归「模型」。
- 凭据：`<真数据盘>/config/llm.claude.yaml` 的 `api_key`（不进 git、不经聊天）；没有这份就用 SDK 自己找的
  （`ant auth login` 登过的，或环境变量 `ANTHROPIC_API_KEY`）。沙箱会把数据盘换掉，所以凭据要在搭沙箱**之前**读（`make_client`）。
- 图片：只发 jpeg / png / gif / webp；别的格式、过大（`IMAGE_MAX_BYTES`）或边太长（`IMAGE_MAX_EDGE`）的在这里缩小转 JPEG、
  日志记一句（这一步只在 Claude 这边做，和 qwen 那边看到的图有这点不同）。
- 不接工具调用（整理那条路用不到）；遇上就停下说清，不悄悄丢掉。
"""
from __future__ import annotations

import base64
import io
import sys
import time
from pathlib import Path

#: 用户要「最强模型」：Anthropic 现在最强的那一个
MODEL = "claude-fable-5-2"
#: 思考深浅：这一代从 high 起步（再往上只在量出有用时才加）
EFFORT = "high"
MAX_TOKENS = 64000
#: 拒答时服务端按类别换模型接着答
FALLBACK_BETA = "server-side-fallback-2026-07-01"
#: 真数据盘 config 里放 Claude 凭据的那一份
CRED_FILE = "llm.claude.yaml"
#: 一次请求最长等多久（秒）：最强那一档难的单子一问能想好几分钟
TIMEOUT_S = 1800
IMAGE_TYPES = frozenset({"image/jpeg", "image/png", "image/gif", "image/webp"})
#: 单张图超过它就缩（保守取的数，不是 Anthropic 文档里的上限）
IMAGE_MAX_BYTES = 4 * 1024 * 1024
IMAGE_MAX_EDGE = 7680


def make_client():
    """读凭据、建好 SDK 客户端（在搭沙箱之前调）。凭据文件有 key 用它，没有就让 SDK 自己找。"""
    import anthropic
    import yaml

    from bll.config import data_root

    cred = data_root() / "config" / CRED_FILE
    key = ""
    if cred.is_file():
        data = yaml.safe_load(cred.read_text(encoding="utf-8-sig")) or {}
        key = str((data or {}).get("api_key") or "").strip()
    if key and not key.startswith("TODO"):
        return anthropic.Anthropic(api_key=key, timeout=TIMEOUT_S)
    return anthropic.Anthropic(timeout=TIMEOUT_S)


def _split_uri(uri: str) -> tuple[str, bytes]:
    head, _sep, data = str(uri or "").partition(",")
    kind = head[5:].split(";")[0].strip().lower() if head.startswith("data:") else ""
    return kind, base64.b64decode(data)


def _shrink(raw: bytes) -> tuple[str, bytes]:
    """转成 Claude 收的样子：RGB、长边不过 `IMAGE_MAX_EDGE`、JPEG 体积不过 `IMAGE_MAX_BYTES`。"""
    from PIL import Image

    img = Image.open(io.BytesIO(raw))
    img = img.convert("RGB")
    if max(img.size) > IMAGE_MAX_EDGE:
        img.thumbnail((IMAGE_MAX_EDGE, IMAGE_MAX_EDGE))
    for quality in (92, 85, 75, 65, 55):
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality)
        if buf.tell() <= IMAGE_MAX_BYTES:
            break
        if quality == 55:
            img.thumbnail((img.size[0] * 3 // 4, img.size[1] * 3 // 4))
    return "image/jpeg", buf.getvalue()


def _image_block(uri: str) -> dict:
    kind, raw = _split_uri(uri)
    big = len(raw) > IMAGE_MAX_BYTES
    if not big and kind in IMAGE_TYPES:
        from PIL import Image

        big = max(Image.open(io.BytesIO(raw)).size) > IMAGE_MAX_EDGE
    if big or kind not in IMAGE_TYPES:
        before = len(raw)
        kind, raw = _shrink(raw)
        print(f"[claude] 图片转成 JPEG：原 {before} 字节，缩成 {len(raw)} 字节", file=sys.stderr, flush=True)
    return {"type": "image", "source": {"type": "base64", "media_type": kind,
                                         "data": base64.standard_b64encode(raw).decode("ascii")}}


def _blocks(content, error) -> list[dict]:
    """OpenAI 兼容的一条消息内容 → Anthropic 的内容块（文字 / 图 / 整份 PDF，先后照旧）。"""
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []
    out: list[dict] = []
    for part in content or []:
        kind = str((part or {}).get("type") or "")
        if kind == "text":
            if str(part.get("text") or ""):
                out.append({"type": "text", "text": str(part["text"])})
        elif kind == "image_url":
            out.append(_image_block(str((part.get("image_url") or {}).get("url") or "")))
        elif kind == "file":
            media, raw = _split_uri(str((part.get("file") or {}).get("file_data") or ""))
            if media != "application/pdf":
                raise error(f"Claude 对照不认这种文件：{media or '不知道是什么'}", retryable=False)
            out.append({"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                        "data": base64.standard_b64encode(raw).decode("ascii")}})
        else:
            raise error(f"Claude 对照不认这种内容段：{kind or '空'}", retryable=False)
    return out


def to_request(payload: dict, error) -> dict:
    """整理那条路发给百炼的一份请求 → 发给 Claude 的参数。模型名、温度、json_object、百炼的思考链开关一律不带。"""
    if payload.get("tools"):
        raise error("Claude 对照不接工具调用", retryable=False)
    system: list[str] = []
    messages: list[dict] = []
    for m in payload.get("messages") or []:
        role = str(m.get("role") or "")
        if role == "system":
            content = m.get("content")
            system.append(content if isinstance(content, str)
                          else "\n".join(str(p.get("text") or "") for p in content or [] if p.get("type") == "text"))
        elif role in ("user", "assistant"):
            blocks = _blocks(m.get("content"), error)
            if blocks:
                messages.append({"role": role, "content": blocks})
        else:
            raise error(f"Claude 对照不认这种消息：{role or '空'}", retryable=False)
    req = {"model": MODEL, "max_tokens": MAX_TOKENS, "messages": messages, "output_config": {"effort": EFFORT},
           "betas": [FALLBACK_BETA], "fallbacks": "default"}
    if any(s.strip() for s in system):
        req["system"] = "\n\n".join(s for s in system if s.strip())
    return req


def to_result(msg, result_cls):
    """Claude 的整份回答 → `ChatResult`：文字连起来，用量照百炼那几个键记（回执与估钱照旧认）。
    中途拒答、服务端换了模型接着答时，内容里先是被拒那一段、一个 `fallback` 块、再是接手那个模型的整段：
    只取最后一个 `fallback` 块之后的（两段连起来就不是一份 JSON 了）。"""
    pieces: list[str] = []
    for b in msg.content or []:
        kind = getattr(b, "type", "")
        if kind == "fallback":
            pieces = []
        elif kind == "text":
            pieces.append(str(getattr(b, "text", "") or ""))
    text = "".join(pieces)
    stop = str(getattr(msg, "stop_reason", "") or "")
    finish = {"end_turn": "stop", "stop_sequence": "stop", "max_tokens": "length"}.get(stop, stop)
    u = getattr(msg, "usage", None)
    cached = int(getattr(u, "cache_read_input_tokens", 0) or 0)
    written = int(getattr(u, "cache_creation_input_tokens", 0) or 0)
    usage = {"prompt_tokens": int(getattr(u, "input_tokens", 0) or 0) + cached + written,
             "completion_tokens": int(getattr(u, "output_tokens", 0) or 0),
             "prompt_tokens_details": {"cached_tokens": cached}, "model": str(getattr(msg, "model", "") or MODEL)}
    served = [it for it in getattr(u, "iterations", None) or [] if getattr(it, "type", "") == "fallback_message"]
    if served:
        usage["fallback"] = str(getattr(served[-1], "model", "") or "换过，没报是哪个")
    if stop == "refusal":
        details = getattr(msg, "stop_details", None)
        usage["refusal"] = str(getattr(details, "category", "") or "")
    return result_cls(content=text, finish_reason=finish, usage=usage)


def install(client, patch=setattr) -> None:
    """装上：之后每一次问模型都发给 Claude（录回放的 `llm_cassette.Recorder` 要在这之后装，才录得到 Claude 的回答）。"""
    import anthropic

    import bll.ai.llm_client as llm

    def call_once(base_url, api_key, payload, timeout_s, use_vision, stream_cb, should_stop):
        req = to_request(payload, llm.LlmError)
        t0 = time.monotonic()
        try:
            with client.beta.messages.stream(**req) as stream:
                for piece in stream.text_stream:
                    if should_stop is not None and should_stop():
                        return llm.ChatResult(finish_reason="stopped")
                    if stream_cb is not None and piece:
                        stream_cb(piece)
                msg = stream.get_final_message()
        except anthropic.APIStatusError as e:
            raise llm.LlmError(f"Claude 回了 {e.status_code}", status=e.status_code, upstream=str(e.message),
                               retryable=e.status_code >= 500 or e.status_code == 429) from e
        except anthropic.APIConnectionError as e:
            raise llm.LlmError("连不上 Claude 服务") from e
        result = to_result(msg, llm.ChatResult)
        print(f"[claude] model={result.usage.get('model')} 看图={use_vision} 耗时={time.monotonic() - t0:.1f}s"
              f" 完成={result.finish_reason}" + (f" 换了模型={result.usage['fallback']}" if "fallback" in result.usage else "")
              + (f" 拒答={result.usage['refusal']}" if "refusal" in result.usage else ""), file=sys.stderr, flush=True)
        return result

    patch(llm, "_call_once", call_once)


def golden_only(groups_file: Path, golden_dir: Path, specs: dict[str, dict]) -> str:
    """Claude 对照放不放行：组清单要在黄金集里、每一组都写着 `"仿制核过": true`，本厂资料与规则快照也得是黄金集里
    仿制过、核过的那一套（真的那套里有客户名、员工名、电话、报价，会跟着提示词发出去）。放行回空串，不放行回原因。"""
    golden = Path(golden_dir).resolve()
    try:
        inside = golden in Path(groups_file).resolve().parents    # Win7 那套 3.8 没有 is_relative_to
    except (OSError, ValueError):
        inside = False
    if not inside:
        return f"Claude 对照只许跑黄金集（{golden_dir}），这份组清单不在里面：{groups_file}"
    unchecked = [k for k, s in specs.items() if s.get("仿制核过") is not True]
    if unchecked:
        return "这几组的仿制还没人核过（清单里写 \"仿制核过\": true 才发）：" + "、".join(unchecked)
    real = [k for k, s in specs.items() if not s.get("_本厂资料") or golden not in Path(s["_本厂资料"]).resolve().parents]
    if real:
        return "这几组没用黄金集仿制过的本厂资料与规则快照（清单顶上写「本厂资料」）：" + "、".join(real)
    if not all(s.get("_本厂资料核过") is True for s in specs.values()):
        return "黄金集的本厂资料与规则快照还没人核过（清单顶上写 \"本厂资料核过\": true 才发）"
    return ""
