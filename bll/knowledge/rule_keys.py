"""一条规则的「阶段」与「级别」由 AI 判，不让人填（2026-10-08 用户：「转换规则里不要让用户自己填写阶段和级别，
ai自行判断」）。

谁调：知识库「AI 规矩」页签与格式页「转换规则」小窗（同一个编辑器 `activity/knowledge_pages_panel.py`）存一条规则之前，
在后台线程里问一次模型；对话里起草规则的本来就是 AI（`skill_propose` 自己带 stage / severity），不经过这里。

口径（别改松）：
- **模型只回两个词**，程序按词表收（铁律 1）：阶段只认 `model.STAGES`、级别只认「必守 / 应当 / 提示」；回的不在词表里、
  不是 JSON、模型没配 / 连不上 → 一律退回「人原先那一份」（改的是已有的一条）或「全阶段 · 应当」（新的一条），
  并把为什么说出来，不猜、不拦存。
- **只有「适用」是对话的规则才谈得上阶段**：转格式、核对、识图、都适用的规则阶段恒为全阶段——装配按阶段等值挑
  （`assemble._stage_ok`），转格式那几条路的现场是全阶段，模型给一条转格式规则判个「报价」，它就再也不会被带上，
  而且一句话都不说。这一道在代码层（`decide`），不靠提示词。
- 拿不准时偏向「全阶段」「应当」：规则少带一次比多带一次糟（09-30「ai 规则没读全」就是这个病）。
- 级别「必守」会在原文之后再点一次名（`assemble.must_titles`），所以只给「违反了单据就印错 / 印出不该印的」那种。
- 收件规则不过这里（它的阶段、级别固定成缺省，`policy`）。
"""

from __future__ import annotations

from dataclasses import dataclass

from bll.knowledge.model import FEATURE_ZH, LAYOUT_ZH, STAGE_ZH, STAGES

#: 级别：模型回的词 → 数
LEVELS = {"必守": 3, "应当": 2, "提示": 1}
DEFAULT_STAGE = "global"
DEFAULT_PRIORITY = 2

_PROMPT = """你在给一家玻璃深加工厂的 AI 规则定两个标签。只输出一个 JSON 对象，不要别的字：
{{"stage": "…", "level": "…"}}

stage（这条规则只在哪个业务阶段的对话里有用）只能从这几个里挑一个：{stages}。
- 绝大多数规则写的是怎么填单据、怎么说话，跟阶段无关，填 global。
- 只有规则明确只讲某一个阶段（比如只讲报价怎么算、只讲交付怎么发货）才填那个阶段。拿不准就填 global。

level（AI 守得多严）只能从这几个里挑一个：必守、应当、提示。
- 绝大多数规则都是 应当：日期怎么写、加工要求怎么排、哪几样不印、需方怎么认、用什么叫法、先查什么再答，都填 应当。
- 必守：只给极少数「一违反就会把钱、运输责任、合同号这类关键事实弄错或编出来」的。
  例：原文没写提货方式就不许填；原件上没有合同号就不许编一个。
- 提示：只是建议、说明背景，不守也不会出错。
拿不准就填 应当。

这条规则：
标题：{title}
用在：{feature}；版式：{layout}
正文：
{body}"""


@dataclass
class Judged:
    stage: str
    priority: int
    #: 模型真判过（False = 退回了缺省 / 原值）
    by_model: bool = False
    #: 没让模型判、或判的结果没采信时，为什么（中文，一句）
    note: str = ""


def model_ready(cfg: dict | None = None) -> tuple[bool, str]:
    """模型配齐了没有（不打网）：mock 模式、没配地址 / 模型 / 密钥都算没配齐。返回 (配齐了没, 没配齐的原因)。"""
    from bll.ai import llm_client       # noqa: PLC0415 - 调用时取（conftest 钉 load_llm_config）

    if cfg is None:
        try:
            cfg = llm_client.load_llm_config() or {}
        except Exception:  # noqa: BLE001 - 读不出就当没配
            return False, "读不出模型配置"
    if cfg.get("mock"):
        return False, "模型是演示模式"
    text = cfg.get("text") or {}
    if not str(text.get("base_url") or "").strip() or not str(text.get("model") or "").strip():
        return False, "模型服务没配"
    key = str(text.get("api_key") or "").strip()
    if not key or key.upper().startswith("TODO"):
        return False, "模型密钥没配"
    return True, ""


def stage_matters(feature: str) -> bool:
    """这条规则谈不谈得上阶段：只有用在对话里的才谈得上（见文件头第二条）。"""
    return str(feature or "") == "chat"


def decide(raw: dict | None, *, feature: str, fallback: tuple[str, int]) -> Judged:
    """把模型回的 `{"stage", "level"}` 按词表收成 (阶段, 级别)。收不下的那一样退回 `fallback` 并说为什么。"""
    stage0, priority0 = fallback
    notes: list[str] = []
    raw = raw if isinstance(raw, dict) else {}
    stage = str(raw.get("stage") or "").strip()
    if stage in STAGE_ZH.values():                   # 模型回了中文名
        stage = next(k for k, v in STAGE_ZH.items() if v == stage)
    if not stage_matters(feature):
        stage = DEFAULT_STAGE           # 不是对话的规则谈不上阶段：模型回什么都不算「没判出来」
    elif stage not in STAGES:
        notes.append("阶段没判出来")
        stage = stage0
    level = str(raw.get("level") or "").strip()
    if level in LEVELS:
        priority = LEVELS[level]
    else:
        notes.append("级别没判出来")
        priority = priority0
    by_model = not notes
    return Judged(stage=stage, priority=priority, by_model=by_model, note="、".join(notes))


def judge(title: str, body: str, *, feature: str, layout: str,
          fallback: tuple[str, int] = (DEFAULT_STAGE, DEFAULT_PRIORITY),
          cfg: dict | None = None, should_stop=None) -> Judged:
    """问一次模型。**会打网**，只在后台线程里调。任何一步没成都退回 `fallback`（见文件头）。"""
    stage0, priority0 = fallback
    if not stage_matters(feature):
        stage0 = DEFAULT_STAGE
    ok, why = model_ready(cfg)
    if not ok:
        return Judged(stage=stage0, priority=priority0, note=why)
    from bll.ai import llm_client

    prompt = _PROMPT.format(
        stages="、".join(f"{k}（{STAGE_ZH.get(k, k)}）" for k in STAGES),
        title=str(title or "").strip(), body=str(body or "").strip()[:4000],
        feature=FEATURE_ZH.get(feature, feature), layout=LAYOUT_ZH.get(layout, layout))
    try:
        result = llm_client.chat([{"role": "user", "content": prompt}], cfg=cfg,
                                 temperature=0.0, thinking=False, should_stop=should_stop)
    except Exception as exc:  # noqa: BLE001 - 模型那头的错只退回缺省，不拦存
        return Judged(stage=stage0, priority=priority0, note=f"没问成模型（{_short(exc)}）")
    obj = llm_client.extract_json_object(str(getattr(result, "content", "") or ""))
    if not isinstance(obj, dict):
        return Judged(stage=stage0, priority=priority0, note="模型回的不是那两个标签")
    return decide(obj, feature=feature, fallback=(stage0, priority0))


def _short(exc: Exception) -> str:
    text = str(exc or "").strip().splitlines()
    return (text[0] if text else "出错了")[:60]


def said(j: Judged) -> str:
    """存完之后接在提示条上的那一句（数据：AI 判的是什么；没判成就说原因）。"""
    from bll.knowledge.model import RULE_PRIORITY_ZH

    shown = f"阶段「{STAGE_ZH.get(j.stage, j.stage)}」、级别「{RULE_PRIORITY_ZH.get(j.priority, j.priority)}」"
    if j.by_model:
        return f"AI 定的是{shown}。"
    return f"阶段和级别没让 AI 定（{j.note}），用的是{shown}。"


