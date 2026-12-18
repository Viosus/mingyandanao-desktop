"""每问一次模型记一行用量：`<data_root>/logs/模型用量记录.log`。

由来（2026-12-18 用户定要省模型钱）：省没省、省了多少要拿真账对。此前只有明言AI 的对话记进
`对话用量记录.log`（`bll/ai/usage_log.py`），整理、核对、审单、认表认行这些正式使用时都不记 token，
只有沙箱真跑（`tools/measure_doc_fill.UsageTape`）记。这里把 `llm_client` 的用量回调在进程一起来时就挂上，
电脑版与网页版（各公司一个进程、各自的数据盘根）每一次真发请求都记一行。

一行记：时间、谁问的（调用栈上最近三层 bll 函数，`ai_form._ask<ai_form._ask_both<…`，同
`tools/llm_cassette._who`；不算 `llm_client` 与本文件）、种类（看图 / 文字 / 向量 / 文档解析）、模型、秒、
结束原因、输入 / 输出 / 命中缓存 token（平台没报写「用量：平台没报」，不当 0）。
**不记提示词、回答、文件名、客户名**，只记数与函数名。

口径同 `usage_log`：写不下去只打一行、绝不抛（记账不许把正事弄失败）；jsonl、utf-8-sig、超 4MB 轮转
（轮转与追加共用 `usage_log.append_row`）；几条线程同时问模型，写时加锁；取不到数据盘就不记。
mock 不打网、不叫回调，所以测试里不会记；真请求落到测试隔离出来的数据盘。
纯 bll、零 Qt、不联网、不落库。
"""

from __future__ import annotations

import sys
import threading
from pathlib import Path

LOG_NAME = "模型用量记录.log"
_LOCK = threading.Lock()
_KIND = {"embed": "向量", "parsex": "文档解析"}
#: 「谁问的」不算这些模块
_SKIP = frozenset({"bll.ai.llm_client", "bll.ai.model_usage_log"})


def log_path() -> Path | None:
    """`<data_root>/logs/模型用量记录.log`；数据盘不在就 None（不记）。"""
    try:
        from bll.config import data_root

        root = data_root()
        return root / "logs" / LOG_NAME if root.is_dir() else None
    except Exception:  # noqa: BLE001
        return None


def who_asked() -> str:
    """谁问的：调用栈上最近三层 bll 函数（不算模型客户端自己），`模块.函数<上一层模块.函数`。"""
    names: list[str] = []
    try:
        frame = sys._getframe(1)  # noqa: SLF001
        while frame is not None and len(names) < 3:
            mod = str(frame.f_globals.get("__name__") or "")
            if mod.startswith("bll.") and mod not in _SKIP:
                names.append(f"{mod.split('.')[-1]}.{frame.f_code.co_name}")
            frame = frame.f_back
    except Exception:  # noqa: BLE001
        pass
    return "<".join(names)


def _int(v) -> int | None:
    try:
        return None if v is None else int(v)
    except (TypeError, ValueError):
        return None


def make_row(event: dict, who: str) -> dict:
    """`llm_client` 的一份用量事件 -> 记进日志的那一行（只有数与名字）。"""
    from bll import clock
    from bll.ai.usage_log import cached_tokens

    usage = event.get("usage") or {}
    row = {
        "时间": clock.now_str(),
        "谁问的": who,
        "种类": _KIND.get(event.get("kind")) or ("看图" if event.get("vision") else "文字"),
        "模型": event.get("model") or "",
        "秒": event.get("seconds"),
        "结束": event.get("finish") or "",
    }
    pin, pout = _int(usage.get("prompt_tokens")), _int(usage.get("completion_tokens"))
    if _int(usage.get("pages")) is not None:
        row["页数"] = _int(usage.get("pages"))
    elif pin is not None or pout is not None:
        row["输入token"] = pin or 0
        row["输出token"] = pout or 0
        hit = cached_tokens(usage)
        if hit is not None:
            row["命中缓存token"] = hit
    else:
        row["用量"] = "平台没报"
    if event.get("finish") == "error":
        row["状态码"] = event.get("status") or 0
        if event.get("code"):
            row["错误码"] = event.get("code")
    return row


def on_usage(event: dict) -> None:
    """挂在 `llm_client` 用量回调上（`llm_client` 导入时挂）。**绝不抛**。"""
    try:
        path = log_path()
        if path is None:
            return
        row = make_row(event, who_asked())
        from bll.ai.usage_log import append_row

        with _LOCK:
            path.parent.mkdir(parents=True, exist_ok=True)
            append_row(path, row)
    except Exception as exc:  # noqa: BLE001
        print(f"[model_usage_log] 记不下来（不影响本次）: {exc!r}", file=sys.stderr, flush=True)
