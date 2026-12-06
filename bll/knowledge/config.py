"""`config/knowledge.yaml` 的读取，与**代码层同样一份缺省**。

厂里机器上的 yaml 是装机那天铺出来的、之后覆盖安装原样保留，而 `bll/config` 是「命中第一份就
整份返回、不与模板合并」——新版新增的段在升级上来的机器上一行都读不到（CLAUDE.md 记过多次的坑）。
所以每一格都在这里有缺省，读到什么就逐项覆盖什么。
"""

from __future__ import annotations

import copy

DEFAULTS: dict = {
    # 每个功能一次最多接多少字的知识页（只管随包页 + 库里的页；既有的规矩 / skill 不裁）
    # quote = 报价（2026-10-22）：报价页「相关知识」不裁（全摆），这一档只管明言AI 报价工具交给模型的那一段
    "budget_chars": {"chat": 3000, "format": 3000, "check": 1500, "scan": 800, "quote": 2000},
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
               # 一段最多约多少 token（2026-10-10 用户「预想 1000 token 左右」；原先按字数 1500 偏大）。
               # 估法在 `chunking.approx_tokens`：汉字一字一个、英文数字四个字符一个，故意估多
               "chunk_tokens": 1000,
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
    # 导入资料怎么切（`doc_import` → `chunking`）：auto = 有标题按标题、没有按段落；
    # semantic = 没有标题可切的文档按意思把相邻段落并成一段（要开着 embedding；门槛没在真文档上校过，所以缺省不是它）
    "import": {"strategy": "auto", "semantic_threshold": 0.6},
    # 第三期（向量，2026-10-10 接上，`vectors.py`）：百炼 text-embedding-v4，走 llm.yaml text 段同一把 key。
    # 已获授权（2026-09-26「与订单数据同等对待」）。min_similarity：字面覆盖率不够时，余弦相似度到这个数也算找到；
    # auto_min_similarity 是对话每轮自动带进去的门槛，比工具查的严——宁可不带，别把不相干的条文塞给模型。
    # 两个数 2026-10-11 拿真模型校过（7 段合成条款 × 12 句）：相关问题对相关条款最低 0.645、平均 0.81；
    # 同一份标准里的邻条 0.55～0.73；「把这份料单核对一下」这类日常话最高 0.47、平均 0.25
    "embedding": {"enabled": True, "model": "text-embedding-v4", "dimensions": 1024, "timeout_s": 20,
                  "min_similarity": 0.5, "auto_min_similarity": 0.6},
    # 规则之间有没有冲突，让 AI 按意思查（2026-09-30 起；2026-10-09 起是规则体检 `bll/rules/audit.py`，段名沿用）。
    # model 留空 = llm.yaml 的 text 段（强模型）；thinking 缺省关（实测快一个数量级）
    "conflicts": {"model": "", "thinking": False},
    # 规则量（2026-10-09 规则中心第 ④ 件）：一条转换带的规则段超过这么多字，格式页「转换规则」小窗里那个数标成警示色。
    # 只是一个数据事实，**不裁规则**（规则一条不裁的口径不动）。2026-10-09 实测：转合同 15 条 4256 字、加图纸 20 条 5465 字
    "rules": {"warn_chars": 8000},
    # 术语对照（2026-12-05，`bll/terms/library.note_for`）：原文里出现的代号摆给模型，一次最多摆几条
    "terms": {"max_told": 30},
    # 规则学习（2026-10-16，`bll/rules/contract_diff` / `trial` / `leak_check`）：员工开的合同和明言大脑转出的对照、
    # 草稿规则试转与样本回归、草稿里带没带样本原话。area_tol / money_tol：面积、钱差多少以内不算不一样（四舍五入）；
    # list_cap：对照结果每一类最多摆几条；original_match：员工那一行在原件里「像几成」才算找到；
    # leak_min_chars / leak_cap：草稿里一段至少几个汉字才查、最多点几段；regress_samples：缺省拿几份样本回归（每份要转两次）；
    # parallel：几份样本并着转
    "rule_learn": {"area_tol": 0.001, "money_tol": 0.1, "list_cap": 30, "original_match": 0.5,
                   "leak_min_chars": 2, "leak_cap": 12, "regress_samples": 2, "parallel": 3,
                   # regress_all：试规则时拿样本库里全部的回归（最多 regress_max 份，2026-10-16 用户拍板）
                   "regress_all": True, "regress_max": 20,
                   # daily：每天后台拿「已制合同」改规则（2026-10-19，`bll/rules/contract_learn.py`；那边 DEFAULTS 同值、
                   # 越界夹回去）。min_hours 两次之间至少隔多久、retry_hours 没跑成隔多久再试、check_every_min 多久看一眼、
                   # max_orders 一次最多几单、max_originals 一单最多拿几份原件去转、max_proposals 一单最多交几条规则、
                   # lookback_days 只看最近多少天放进去的、model 起草用哪个模型（空 = 对话分流的强模型）
                   "daily": {"enabled": True, "min_hours": 20, "retry_hours": 6, "check_every_min": 60,
                             "max_orders": 3, "max_originals": 6, "max_proposals": 3, "lookback_days": 90,
                             "model": ""}},
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (over or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        elif value is not None:
            out[key] = value
    return out


def _raw(cfg: dict | None) -> dict:
    """文件里写着的那一份（没合并缺省）。`cfg` 留空 = 现读 `config/knowledge.yaml`；读不到就空。"""
    if cfg is None:
        try:
            from bll.config import load_knowledge_config

            cfg = load_knowledge_config()
        except Exception:  # noqa: BLE001 - 配置坏了不该让装配崩
            cfg = {}
    return cfg if isinstance(cfg, dict) else {}


def settings(cfg: dict | None = None) -> dict:
    """现在生效的一份。`cfg` 留空 = 现读 `config/knowledge.yaml`（铁律 4）；读不到就全是缺省。"""
    return _merge(DEFAULTS, _raw(cfg))


def is_legacy_embedding_section(section) -> bool:
    """老模板那一段：`enabled: false` + `enable_over_pages`、没有 `dimensions`。

    0.10～0.15 装机铺出来的 knowledge.yaml 里 embedding 段写的是「第三期按触发条件再开」的占位
    （`enabled: false`、`enable_over_pages: 500`），不是人关的——装机那天整份模板抄下来、之后覆盖安装原样保留。
    2026-10-10 接上向量之后照字面读，升级上来的每一台都永远不开，而且一个字不说。所以这个形状当没设过
    （同 `bll.config.is_legacy_eye_offset` 的口径）；人真要关，删掉 `enable_over_pages` 或补上 `dimensions` 再写
    `enabled: false` 就是人关的。"""
    return (isinstance(section, dict) and "enable_over_pages" in section
            and "dimensions" not in section)


def embedding_settings(cfg: dict | None = None) -> dict:
    """`embedding` 那一段（合并缺省之后）。老模板的占位形状按缺省算（见 `is_legacy_embedding_section`）。"""
    raw = _raw(cfg)
    if is_legacy_embedding_section(raw.get("embedding")):
        return copy.deepcopy(DEFAULTS["embedding"])
    return dict(settings(raw).get("embedding") or {})


def budget_for(feature: str, cfg: dict | None = None) -> int:
    got = settings(cfg).get("budget_chars") or {}
    try:
        return max(0, int(got.get(feature, DEFAULTS["budget_chars"].get(feature, 2000))))
    except (TypeError, ValueError):
        return int(DEFAULTS["budget_chars"].get(feature, 2000))
