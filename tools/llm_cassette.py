"""模型回答的录与放：真跑时把每一次问模型拿到的回答录下来（一盘 = 一遍转换），以后**不花钱、不联网**把同样的回答放给程序，
看程序拿着同样的回答转出来的单据还对不对。只给量法与测试用（`tools/run_compare_groups.py` 录、`tools/compare_replay.py` 放），
生产代码一处不引用它。

由来（2026-11-24）：用户「当下改了的错误，当下没出错，过一阵子又出错……能否系统性排除问题」。这类错两头来：模型同一份原件
每次答得不一样（真跑多遍才量得出），和程序后来的改动把以前兜住的情形放了过去（组3：11-03 加的「照原件补行」只按编号补，
把客户说不做的两块补了回来）。后一头用回放治：模型每一种答法（连答错的那几种）录成一盘，进全套测试，以后改程序当场就知道
哪一组变了，不用花钱重跑。

录的是什么
----------
接在 `bll.ai.llm_client._call_once` 上（`chat()` 每真发一次请求走它一次；5xx 自动再试的那几次不录——那是线路的事不是模型的回答）：
每一次记 `谁问的`（调用栈上最近三层 bll 函数，`ai_form._ask<ai_form._ask_both<…`）、`模型`、`看图`、问的那一份的指纹
（消息全文，图片与整份 PDF 换成它们的 sha256）、图片指纹、问的原文（图片不存）、回答、`finish_reason`；模型那边拒了（400 / 403…）
记下那句原因，放的时候照样抛。文档解析服务（`bll.formats.parsex._transcribe`）同样录：按文件字节的指纹认。

放的时候怎么认是哪一次
----------------------
程序改过之后问法会变（多一条规则、换个说法），所以不只按原文认，四档往下找、每一条录音只用一次：
1. 问的那一份一字不差；
2. 同一个地方问的、同一个模型、同一批图（看图抄字：提示词改了，图没变）；
3. 同一个地方问的、同一个模型，按先后；
4. 同一个地方问的（模型名换了，比如第二遍换了模型），按先后。
都找不到 = 程序多问了一次模型（或问的地方改了名）：`misses` 里记一条、这一次按「模型没回来」抛 `LlmError`——
回放对不上要重录一盘（真跑一遍），不拿不相干的回答顶。

一盘里有真实单据的字，只落 `build/` 与 `docs/比对组/回放/`（两处都不进 git）。
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sys
import threading

#: 一盘的格式版本
VERSION = 1
_SKIP_MODULES = ("bll.ai.llm_client",)


def _sha(text) -> str:
    data = text if isinstance(text, (bytes, bytearray)) else str(text).encode("utf-8", "replace")
    return hashlib.sha256(data).hexdigest()[:20]


def _canon(messages) -> tuple[list, list[str]]:
    """消息 → (能比的样子, 图片 / 文件的指纹)：图片与整份 PDF 的 base64 换成指纹，别的原样。"""
    out, media = [], []
    for m in messages or []:
        content = m.get("content") if isinstance(m, dict) else m
        if isinstance(content, list):
            parts = []
            for p in content:
                if isinstance(p, dict) and p.get("type") == "image_url":
                    digest = "img:" + _sha(((p.get("image_url") or {}).get("url")) or "")
                    media.append(digest)
                    parts.append(digest)
                elif isinstance(p, dict) and p.get("type") == "file":
                    f = p.get("file") or {}
                    digest = "file:" + _sha(f.get("file_data") or "")
                    media.append(digest)
                    parts.append(digest)
                elif isinstance(p, dict) and p.get("type") == "text":
                    parts.append(str(p.get("text") or ""))
                else:
                    parts.append(json.dumps(p, ensure_ascii=False, sort_keys=True, default=str))
            out.append([m.get("role"), parts])
        else:
            out.append([m.get("role") if isinstance(m, dict) else "", content])
    return out, media


def _asked(payload: dict) -> dict:
    """这一次问的是什么：指纹、图片指纹、原文（图片不存）。"""
    canon, media = _canon(payload.get("messages"))
    text = "\n".join(x if isinstance(x, str) else "\n".join(str(p) for p in x)
                     for _role, x in canon if x is not None)
    return {"exact": _sha(json.dumps([payload.get("model"), canon], ensure_ascii=False, sort_keys=True, default=str)),
            "media": media, "prompt": text}


def _who() -> tuple[str, str]:
    """谁问的：调用栈上最近三层 bll 函数（不算模型客户端自己）→ (三层连起来, 最近那一层)。"""
    names: list[str] = []
    frame = sys._getframe(2)  # noqa: SLF001
    while frame is not None and len(names) < 3:
        mod = str(frame.f_globals.get("__name__") or "")
        if mod.startswith("bll.") and mod not in _SKIP_MODULES:
            names.append(f"{mod.split('.')[-1]}.{frame.f_code.co_name}")
        frame = frame.f_back
    return "<".join(names), (names[0] if names else "")


class Recorder:
    """录：`install()` 之后每一次问模型都记一条；`dump()` 交出这一盘。几条线程并着问，所以加锁。"""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.parses: list[dict] = []
        self._lock = threading.Lock()

    def install(self, patch=setattr) -> None:
        import bll.ai.llm_client as client
        import bll.formats.parsex as parsex

        real_call, real_parse = client._call_once, parsex._transcribe  # noqa: SLF001
        recorder = self

        def call_once(base_url, api_key, payload, timeout_s, use_vision, stream_cb, should_stop):
            chain, nearest = _who()
            row = {"谁问的": chain, "最近": nearest, "模型": str(payload.get("model") or ""), "看图": bool(use_vision),
                   **_asked(payload)}
            try:
                result = real_call(base_url, api_key, payload, timeout_s, use_vision, stream_cb, should_stop)
            except client.LlmError as exc:
                if not 500 <= int(getattr(exc, "status", 0) or 0) < 600:      # 5xx 会自动再试，不是模型的回答
                    row["错"] = {"话": str(exc), "状态码": int(getattr(exc, "status", 0) or 0),
                                 "再试有用": bool(getattr(exc, "retryable", True))}
                    with recorder._lock:
                        recorder.calls.append(row)
                raise
            row["回答"] = str(result.content or "")
            row["finish"] = str(result.finish_reason or "")
            with recorder._lock:
                recorder.calls.append(row)
            return result

        def transcribe(name, data, **kw):
            got = real_parse(name, data, **kw)
            with recorder._lock:
                recorder.parses.append({"文件": str(name), "指纹": _sha(bytes(data or b"")),
                                        "结果": dataclasses.asdict(got)})
            return got

        patch(client, "_call_once", call_once)
        patch(parsex, "_transcribe", transcribe)

    def dump(self) -> dict:
        with self._lock:
            return {"版本": VERSION, "问模型": [dict(c) for c in self.calls], "文档解析": [dict(p) for p in self.parses]}


class Player:
    """放：`install()` 之后程序每一次问模型，从这一盘里找那一次的回答交回去；一个字节都不发。"""

    def __init__(self, tape: dict) -> None:
        self.calls = [dict(c) for c in (tape or {}).get("问模型") or []]
        self.parses = [dict(p) for p in (tape or {}).get("文档解析") or []]
        self._used = [False] * len(self.calls)
        self._lock = threading.Lock()
        #: 盘里找不到的那几次（程序多问了，或问的地方改了名）
        self.misses: list[str] = []
        #: 每一次是按哪一档认上的（1 一字不差 … 4 只认地方）
        self.tiers: list[int] = []

    def _take(self, who: tuple[str, str], model: str, vision: bool, asked: dict) -> dict | None:
        chain, nearest = who
        tests = (
            lambda c: c.get("exact") == asked["exact"],
            lambda c: (c.get("谁问的") == chain and c.get("模型") == model and bool(asked["media"])
                       and c.get("media") == asked["media"]),
            lambda c: c.get("最近") == nearest and c.get("模型") == model and bool(c.get("看图")) == vision,
            lambda c: c.get("最近") == nearest and bool(c.get("看图")) == vision,
        )
        with self._lock:
            for tier, test in enumerate(tests, 1):
                for i, c in enumerate(self.calls):
                    if not self._used[i] and test(c):
                        self._used[i] = True
                        self.tiers.append(tier)
                        return c
            self.misses.append(f"{chain or '（不知道谁问的）'}｜{model}｜{'看图' if vision else '文字'}")
        return None

    def unused(self) -> list[str]:
        """盘里没用上的那几条（程序少问了）。"""
        with self._lock:
            return [f"{c.get('谁问的')}｜{c.get('模型')}" for i, c in enumerate(self.calls) if not self._used[i]]

    def install(self, patch=setattr) -> None:
        import bll.ai.llm_client as client
        import bll.formats.parsex as parsex

        player = self

        def call_once(base_url, api_key, payload, timeout_s, use_vision, stream_cb, should_stop):
            got = player._take(_who(), str(payload.get("model") or ""), bool(use_vision), _asked(payload))
            if got is None:
                raise client.LlmError("回放里没有这一次问模型的回答。", retryable=False)
            if got.get("错"):
                err = got["错"]
                raise client.LlmError(str(err.get("话") or ""), retryable=bool(err.get("再试有用", True)),
                                      status=int(err.get("状态码") or 0))
            text = str(got.get("回答") or "")
            if stream_cb is not None and text:
                stream_cb(text)
            return client.ChatResult(content=text, finish_reason=str(got.get("finish") or "stop"))

        def transcribe(name, data, **_kw):
            digest = _sha(bytes(data or b""))
            for p in player.parses:
                if p.get("指纹") == digest:
                    return parsex.ParseText(**{k: (tuple(v) if k == "picture_pages" else v)
                                               for k, v in (p.get("结果") or {}).items()})
            with player._lock:
                player.misses.append(f"文档解析｜{name}")
            return parsex.ParseText(note="回放里没有这一份的解析结果。")

        patch(client, "_call_once", call_once)
        patch(parsex, "_transcribe", transcribe)
