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
    # 第二期（词法检索，`retrieve.py`，2026-09-30 接上）。门槛与同义词是拿 4 份 2025 版国标实测校的
    "search": {"top_k": 5, "excerpt_chars": 160, "title_weight": 3.0,
               "python_scan_max_rows": 5000,
               "chunk_chars": 1500,        # 一段最多多少字（条款太长就再切）
               "render_chars": 1200,       # 交给模型时一段最多摆多少字
               "min_coverage": 0.2,        # 查资料工具：问题里的信息不到两成在这一段里，就不算找到
               "follow_refs": 2,           # 顺着「符合 X.Y 的规定」再取几段
               "auto": True,               # 对话每一轮按用户那句话自动查一次
               "auto_top_k": 3,
               # 自动带进去的门槛。实测：问国标的 10 句里 9 句最高覆盖率 0.29～1.00；
               # 「把这单转成合同」「这单定金多少」这类 10 句日常话最高 0.17。宁可不带，别塞不相干的条文
               "auto_min_coverage": 0.28,
               # 同义词（问句里出现左边的词，就把右边的也拿去找）：问的人与标准用的不是一个词
               "synonyms": {"氩气": "惰性气体", "充氩": "惰性气体", "氪气": "惰性气体",
                            "low-e": "低辐射", "lowe": "低辐射", "胶片": "中间层",
                            "夹胶": "夹层", "打胶": "密封胶", "结构胶": "密封胶",
                            "暖边": "间隔条", "铝条": "间隔条", "防火等级": "耐火性能 耐火极限",
                            "耐火等级": "耐火极限"}},
    "import": {"max_chunk_chars": 1500},
    # 第三期（向量）：缺省关。已获授权（2026-09-26），按触发条件上
    "embedding": {"enabled": False, "model": "text-embedding-v4", "enable_over_pages": 500},
    # 规则之间有没有冲突，让 AI 按意思查（2026-09-30 起；2026-10-09 起是规则体检 `bll/rules/audit.py`，段名沿用）。
    # model 留空 = llm.yaml 的 text 段（强模型）；thinking 缺省关（实测快一个数量级）
    "conflicts": {"model": "", "thinking": False},
    # 规则量（2026-10-09 规则中心第 ④ 件）：一条转换带的规则段超过这么多字，格式页「转换规则」小窗里那个数标成警示色。
    # 只是一个数据事实，**不裁规则**（规则一条不裁的口径不动）。2026-10-09 实测：转合同 15 条 4256 字、加图纸 20 条 5465 字
    "rules": {"warn_chars": 8000},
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
