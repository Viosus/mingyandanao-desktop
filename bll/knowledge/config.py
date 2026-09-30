"""`config/knowledge.yaml` 的读取，与**代码层同样一份缺省**。

厂里机器上的 yaml 是装机那天铺出来的、之后覆盖安装原样保留，而 `bll/config` 是「命中第一份就
整份返回、不与模板合并」——新版新增的段在升级上来的机器上一行都读不到（CLAUDE.md 记过多次的坑）。
所以每一格都在这里有缺省，读到什么就逐项覆盖什么。
"""

from __future__ import annotations

import copy

DEFAULTS: dict = {
    # 每个功能一次最多接多少字的知识页（只管随包页 + 库里的页；既有的规矩 / skill 不裁）
    "budget_chars": {"chat": 3000, "format": 3000, "check": 1500, "scan": 800},
    # 级别 >= 这个数的页预算装不下也带（3 = 必带）
    "never_omit_priority": 3,
    # 在原文 / 用户那句话的前多少字里找「命中词」
    "probe_chars": 20000,
    # 对话开轮时，本机快照比这个旧就顺手刷一次
    "refresh_minutes": 10,
    # 快照比这个旧就在提示里说一句
    "stale_hours": 24,
    # 第二期（检索）的上限，先占位
    "search": {"top_k": 5, "excerpt_chars": 160, "title_weight": 3.0,
               "python_scan_max_rows": 5000},
    "import": {"max_chunk_chars": 1500},
    # 第三期（向量）：缺省关。已获授权（2026-09-26），按触发条件上
    "embedding": {"enabled": False, "model": "text-embedding-v4", "enable_over_pages": 500},
    # 新规则和已有规则有没有冲突，让 AI 按意思查（2026-09-30，`bll/knowledge/conflicts.py`）。
    # model 留空 = llm.yaml 的 text 段（强模型）；thinking 缺省关（实测快一个数量级）
    "conflicts": {"model": "", "thinking": False},
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (over or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        elif value is not None:
            out[key] = value
    return out


def settings(cfg: dict | None = None) -> dict:
    """现在生效的一份。`cfg` 留空 = 现读 `config/knowledge.yaml`（铁律 4）；读不到就全是缺省。"""
    if cfg is None:
        try:
            from bll.config import load_knowledge_config

            cfg = load_knowledge_config()
        except Exception:  # noqa: BLE001 - 配置坏了不该让装配崩
            cfg = {}
    return _merge(DEFAULTS, cfg if isinstance(cfg, dict) else {})


def budget_for(feature: str, cfg: dict | None = None) -> int:
    got = settings(cfg).get("budget_chars") or {}
    try:
        return max(0, int(got.get(feature, DEFAULTS["budget_chars"].get(feature, 2000))))
    except (TypeError, ValueError):
        return int(DEFAULTS["budget_chars"].get(feature, 2000))
