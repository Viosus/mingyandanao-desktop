"""备注块拆行与工序前缀归一（解析器与核对引擎共用的确定性核心）。

口径（来自 ReportServer.pdf 380 页实测，2026-08-26）：
- 备注块 = 若干"工序前缀行"（``钢化：…``）+ 无前缀的"全局说明行"（膜系说明、质量提醒等）；
- PDF 渲染按约 38 全角字符硬换行，续行不带前缀 → 不以「已知前缀＋冒号」开头的行拼上一条；
- 前缀同义写法需归一（夹胶=夹层、镀膜=膜系、成品标签=标签、注意=注），词表在
  config/remark_slots.yaml 的 process_aliases，现场补词即时生效；
- ``打孔、挖缺见图纸`` 这类"前缀＋顿号"写法也算新条目（process=打孔，正文保留全句）。
"""

from __future__ import annotations

import re

from bll.config import load_remark_slots
from schemas.order import RemarkEntry

# 中英文冒号都认（源文件两者混用）
_COLONS = "：:"


def _alias_table() -> dict[str, str]:
    cfg = load_remark_slots()
    aliases = cfg.get("process_aliases") or {}
    return {str(k): str(v) for k, v in aliases.items()}


def _match_prefix(line: str, aliases: dict[str, str]) -> tuple[str, str, str] | None:
    """行首匹配工序前缀。返回 (归一名, 原始前缀, 正文)；不匹配返回 None。

    最长前缀优先（``镀膜膜系：`` 要赢过 ``镀膜：``）。
    """
    stripped = line.strip()
    for raw in sorted(aliases, key=len, reverse=True):
        if not stripped.startswith(raw):
            continue
        rest = stripped[len(raw):]
        if not rest:
            continue
        sep, body = rest[0], rest[1:]
        if sep in _COLONS:
            return aliases[raw], raw, body.strip()
        if sep == "、":
            # "打孔、挖缺见图纸"：工序名归打孔，正文保留全句（挖缺信息不能丢）
            return aliases[raw], raw, stripped
    return None


def split_remark_block(text: str) -> list[RemarkEntry]:
    """把备注块原文拆成条目列表（前缀行 + 续行拼接；无前缀开头的行为全局行）。"""
    aliases = _alias_table()
    entries: list[RemarkEntry] = []
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            continue
        matched = _match_prefix(line, aliases)
        if matched is not None:
            process, process_raw, body = matched
            entries.append(RemarkEntry(process=process, process_raw=process_raw, text=body))
        elif entries:
            prev = entries[-1]
            prev.text = f"{prev.text}{line.strip()}"
        else:
            entries.append(RemarkEntry(process="", process_raw="", text=line.strip()))
    return entries


def merge_wrapped_lines(lines: list[str]) -> str:
    """把 PDF 逐行文本按续行规则合并成备注块原文（每条一行）。

    与 :func:`split_remark_block` 同一套前缀判定：带前缀的行开新行，其余拼上一行。
    """
    aliases = _alias_table()
    merged: list[str] = []
    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        if _match_prefix(line, aliases) is not None or not merged:
            merged.append(line)
        else:
            merged[-1] = merged[-1] + line
    return "\n".join(merged)


_FLOW_SPLIT_RE = re.compile(r"[,，、;；]")


def parse_process_flow(flow_text: str) -> list[str]:
    """工艺流程串 → 工序列表（分隔符逗号为主，兼容顿号/分号）。"""
    return [p.strip() for p in _FLOW_SPLIT_RE.split(flow_text or "") if p.strip()]
