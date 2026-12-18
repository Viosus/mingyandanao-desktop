"""明言AI 每调一次模型留一条用量：花了多少 token、带了几个工具、开了哪几组、调了哪几个工具。

由来（2026-10-06 用户：「现在比较重要的是做一个固定开销的瘦身」「真实调用频率现在完全没数据」）。
查固定开销时发现**一次对话调用花多少 token 在此之前是量不出来的**：`llm_client` 不收平台回的
`usage`，全仓没有一处记过。改了提示词、改了工具表，省没省、省了多少，只能按字数估。
同时工具按需分组（`bll/ai/tools.TOOL_GROUPS`）要知道哪几组最常被打开、哪几个工具最常被调，
才好决定谁该常驻——软件投入使用之后，这份日志就是那份调用频率。

口径同 `bll/formats/convert_log.py`（那份是转格式的回执）：
① **写不下去就算了**，绝不抛——记日志这一步不能成为第二个故障点；
② **不记用户原话、不记模型回答、不记工具参数与结果**，只记长度、名字与数；
③ 落在数据盘 `<data_root>/对话用量记录.log`，取不到 data_root 就不记；
④ jsonl，utf-8-sig 追加，超过上限换一份。

纯 bll、零 Qt、不联网、不落库。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

LOG_NAME = "对话用量记录.log"
MAX_BYTES = 4_000_000


def log_path() -> Path | None:
    """日志写到哪儿。取不到数据盘就返回 None（不记，也不报错）。"""
    try:
        from bll.config import data_root

        root = data_root()
        return root / LOG_NAME if root.is_dir() else None
    except Exception:  # noqa: BLE001 - 配置坏了就不记
        return None


def _rotate(path: Path) -> None:
    try:
        if path.is_file() and path.stat().st_size > MAX_BYTES:
            old = path.with_name(path.stem + ".上一份" + path.suffix)
            old.unlink(missing_ok=True)
            path.rename(old)
    except OSError:
        pass


def cached_tokens(usage: dict) -> int | None:
    """平台说命中了多少缓存的 token。没报就是 None（不知道），不当成 0。"""
    details = (usage or {}).get("prompt_tokens_details")
    if isinstance(details, dict) and details.get("cached_tokens") is not None:
        try:
            return int(details["cached_tokens"])
        except (TypeError, ValueError):
            return None
    return None


def record(*, session_id: int, round_no: int, model: str, profile: str,
           usage: dict, system_chars: int, tools_sent: int, tool_chars: int,
           groups: list[str], called: list[str], finish: str = "") -> Path | None:
    """记一条。返回写到哪儿；没记成返回 None（**绝不抛**）。

    `system_chars`：这一次所有 system 消息加起来多少字（铁律提示词 + 硬规矩 + 知识 + 检索 + 文件清单）；
    `tools_sent` / `tool_chars`：这一次随请求发出去几个工具、序列化后多少字；
    `groups`：这一次开着的工具组；`called`：模型这一次要调的工具名（没调就是空）。"""
    try:
        path = log_path()
        if path is None:
            return None
        from bll import clock

        row = {
            "时间": clock.now_str(),
            "对话": int(session_id),
            "第几次调用": int(round_no),
            "模型": model,
            "档": profile,
            "系统提示字数": int(system_chars),
            "工具个数": int(tools_sent),
            "工具说明字数": int(tool_chars),
            "开着的工具组": list(groups),
            "调用的工具": list(called),
        }
        if usage:
            for key, zh in (("prompt_tokens", "输入token"), ("completion_tokens", "输出token"),
                            ("total_tokens", "合计token")):
                if usage.get(key) is not None:
                    row[zh] = usage.get(key)
            hit = cached_tokens(usage)
            if hit is not None:
                row["命中缓存token"] = hit
        else:
            row["用量"] = "平台没报"
        if finish:
            row["结束"] = finish
        append_row(path, row)
        return path
    except Exception as exc:  # noqa: BLE001
        print(f"[usage_log] 记不下来（不影响本次）: {exc!r}", file=sys.stderr, flush=True)
        return None


def append_row(path: Path, row: dict) -> None:
    """往一份 jsonl 日志追加一行（utf-8-sig；超上限先轮转成「.上一份」）。会抛 OSError，调用方自己兜。
    对话用量与 `model_usage_log`（每次问模型一行）共用这一处。"""
    _rotate(path)
    with open(path, "a", encoding="utf-8-sig", newline="\n") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
