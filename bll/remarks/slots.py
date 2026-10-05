"""备注槽位抽取：确定性正则（词表在 config/remark_slots.yaml），不叫模型。

口径（铁律 3/4）：
- 正则词表全在 config，现场补词即生效；匹配不到的槽位**缺省不出现**，绝不猜；
- 调用方：话术库播种（`bll/remarks/seed.py`）、槽位回填（`bll/remarks/backfill.py`）、
  收件箱零模型取证（`bll/inbox/evidence.py`）。

2026-10-04 卡顿与瘦身第五波：原先另有一条 LLM 辅助抽取 `extract_slots_llm`（JSON 模式、产物标
`source: llm`、与正则冲突时丢模型那一份），v0.1.0 写下之后**从来没有一处调用过它**，连用例都没有，删了。
真要接回来，先过一遍模型产物的落地闸门（铁律 1/2），别照着旧写法直接调。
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

    多次命中取首个（备注同槽多值的少数场景交给人工）；缺省不出现。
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

