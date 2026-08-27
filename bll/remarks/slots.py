"""备注槽位抽取：确定性正则为主（词表在 config/remark_slots.yaml），LLM 辅助为辅。

口径（铁律 3/4）：
- 正则词表全在 config，现场补词即生效；匹配不到的槽位**缺省不出现**，绝不猜；
- LLM 辅助抽取（extract_slots_llm）只在联网/mock 时用，产物标 `source: llm`，
  与确定性产物分开存，人工确认前不当真值用；
- 同一槽位两路都抽到且不一致时，以确定性正则为准（LLM 结果丢弃并在返回里注明）。
"""

from __future__ import annotations

import re

from bll.config import load_remark_slots


def _compile_table() -> tuple[dict[str, dict[str, re.Pattern]], dict[str, re.Pattern]]:
    """(每工序槽位正则, 通用槽位正则)。坏正则跳过该槽位（不拦全局，配置页会提示）。"""
    cfg = load_remark_slots()
    per_process: dict[str, dict[str, re.Pattern]] = {}
    for process, slots in (cfg.get("slot_patterns") or {}).items():
        table: dict[str, re.Pattern] = {}
        for name, pattern in (slots or {}).items():
            try:
                table[str(name)] = re.compile(str(pattern))
            except re.error:
                continue
        per_process[str(process)] = table
    common: dict[str, re.Pattern] = {}
    for name, pattern in (cfg.get("slot_patterns_common") or {}).items():
        try:
            common[str(name)] = re.compile(str(pattern))
        except re.error:
            continue
    return per_process, common


def extract_slots(process: str, text: str) -> dict[str, str]:
    """确定性槽位抽取：工序专属正则 + 通用正则，取每个槽位的第 1 个捕获组。

    多次命中取首个（备注同槽多值的少数场景交给 LLM 辅助/人工）；缺省不出现。
    """
    per_process, common = _compile_table()
    out: dict[str, str] = {}
    for name, pattern in (per_process.get(process) or {}).items():
        m = pattern.search(text)
        if m is not None:
            out[name] = m.group(1) if m.groups() else m.group(0)
    for name, pattern in common.items():
        m = pattern.search(text)
        if m is not None:
            out[name] = m.group(1) if m.groups() else m.group(0)
    return out


def extract_slots_llm(process: str, text: str, *, cfg: dict | None = None) -> dict:
    """LLM 辅助槽位抽取（JSON mode）。返回 {"slots": {...}, "source": "llm"}。

    模型只许输出文本里出现过的原词/原数；解析失败返回空 slots（不猜）。
    确定性结果优先：与 extract_slots 冲突的键这里会被调用方覆盖。
    """
    from bll.ai.llm_client import chat, extract_json_object

    known = extract_slots(process, text)
    prompt = (
        f"从下面这条钢化玻璃生产备注里抽取参数槽位。工序：{process or '（全局说明）'}\n"
        f"备注原文：{text}\n"
        "只输出一个 JSON 对象 {\"slots\": {槽位名: 值}}。规则：\n"
        "- 值必须是备注原文里出现过的原词或原数，一个字都不要改写；\n"
        "- 读不出的槽位直接省略，绝不编造；\n"
        f"- 这些槽位已由规则抽出，不要重复输出：{list(known) or '（无）'}。"
    )
    result = chat(
        [{"role": "system", "content": "你是玻璃生产备注的参数抽取器，只输出 JSON。"},
         {"role": "user", "content": prompt}],
        cfg=cfg,
        json_mode=True,
        temperature=0.0,
    )
    obj = extract_json_object(result.content) or {}
    slots = obj.get("slots")
    if not isinstance(slots, dict):
        return {"slots": {}, "source": "llm"}
    cleaned = {
        str(k): str(v) for k, v in slots.items()
        if isinstance(v, (str, int, float)) and str(v) and str(v) in text
    }
    # 确定性结果优先：冲突键丢 LLM 的
    for k in list(cleaned):
        if k in known:
            del cleaned[k]
    return {"slots": cleaned, "source": "llm"}
