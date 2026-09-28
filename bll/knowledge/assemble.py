"""唯一装配函数：按调用现场看得见的键挑出相关的知识页，按预算裁，逐页记账。

**全部确定性**（铁律 1）：过滤是等值匹配，排序是固定的元组序，预算是贪心整页取舍；
同一份输入两次得到同一份 `included`。没有打分、没有模型、没有随机。

挑法
----
1. 状态 `confirmed`；归属是公司共享或这个人自己的。
2. 功能：页的 `feature` 是 `any` 或等于这一次的功能。
3. 版式：页写了版式的，只在转格式且版式对得上时带（图纸那一族在原文来自 CAD 时也带）。
4. 阶段：页写了阶段的，只在对话处于这个阶段时带（维护模式看全册，同 skill 的口径）。
5. 单据种类：页写了的，要在这一次认出的单据种类里。
6. 客户：页写了客户或命中词的，**只在这一次的原文 / 用户那句话里真出现了它们时才带**
   （子串，NFKC + casefold 归一，判据与 Ctrl+K 检索共用 `bll/search/quick._fold`）。
排序：客户命中 > 版式对上 > 单据对上 > 阶段对上 > 功能对上 的具体度，再按级别，再按来源与 id。
预算：级别不低于 `never_omit_priority` 的先拿、不裁、**不占预算**；其余按序贪心，**整页取舍**，
装不下的跳过、后面的继续试。裁掉的页进 `omitted` 并生成一句给人看的话——
**调用方必须把它说出去**（提示条 / flags / 回执），静默少接一段是本仓反复记的假成功。

既有的两个注入点（转换规矩 md / skill_entries）不经过这里，逐字不变、不裁
（第三个 read_hints 2026-09-28 随读图纠错删掉）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from bll.knowledge.config import budget_for, settings
from bll.knowledge.model import LAYOUT_ALIAS, Page

#: 知识段的抬头：说清这是什么、序号与上面的规矩节无关
HEAD = "〔公司知识 · 本厂资料，由人工确认；与上面各节的序号无关〕"


@dataclass(frozen=True)
class Context:
    """这一次调用的现场。只放看得见的键。"""

    feature: str                          # chat / format / check / scan
    layout: str = ""                      # 转格式的版式 key（同族在这里解）
    stage: str = "global"                 # 对话的当前阶段
    mode: str = "normal"                  # maintenance = 全阶段
    doc_kinds: tuple[str, ...] = ()       # 核对框里认出的单据种类
    customers: tuple[str, ...] = ()       # 调用方已知的标准客户名
    text_probe: str = ""                  # 原文 / 用户这句话：页的命中词在里面找
    drawing: bool = False                 # 原文来自 CAD 图纸
    owner: str | None = None              # None = 现取登录名


@dataclass
class Assembled:
    """装配结果。`text` 接进提示词；`included` / `omitted` 记账；`note` 说给人听。"""

    text: str = ""
    included: list[str] = field(default_factory=list)
    omitted: list[str] = field(default_factory=list)
    chars: int = 0
    budget: int = 0
    note: str = ""
    probe_hits: dict[str, list[str]] = field(default_factory=dict)
    sources_status: dict[str, str] = field(default_factory=dict)
    pages: list[Page] = field(default_factory=list)


def _fold(text) -> str:
    from bll.search.quick import _fold as fold   # noqa: PLC2701 - 与 Ctrl+K 同一份判据

    return fold(text)


def _layout_ok(page: Page, ctx: Context) -> bool:
    if page.layout in ("", "any"):
        return True
    if ctx.feature != "format":
        return False
    want = LAYOUT_ALIAS.get(ctx.layout, ctx.layout)
    if page.layout == want:
        return True
    return bool(ctx.drawing and page.layout == "drawing")


def _stage_ok(page: Page, ctx: Context) -> bool:
    if page.stage in ("", "global"):
        return True
    if ctx.mode == "maintenance":
        return True
    return page.stage == ctx.stage


def _customer_hit(page: Page, ctx: Context, probe: str,
                  folded_customers: set[str]) -> tuple[bool, list[str]]:
    """页写了客户 / 命中词时，这一次有没有命中。返回 (命中了没, 命中的词)。"""
    if not page.customer and not page.match_terms:
        return True, []
    hits: list[str] = []
    if page.customer:
        fc = _fold(page.customer)
        if fc in folded_customers or (probe and fc in probe):
            hits.append(page.customer)
    for term in page.match_terms:
        ft = _fold(term)
        if ft and probe and ft in probe:
            hits.append(term)
        elif ft in folded_customers:
            hits.append(term)
    return bool(hits), hits


def _specificity(page: Page, customer_hit: bool) -> int:
    score = 0
    if customer_hit and (page.customer or page.match_terms):
        score += 4
    if page.layout not in ("", "any"):
        score += 2
    if page.doc_kind:
        score += 2
    if page.stage not in ("", "global"):
        score += 1
    if page.feature != "any":
        score += 1
    return score


def _render_page(page: Page) -> str:
    where = f"（客户：{page.customer}）" if page.customer else ""
    return f"〔{page.id}〕{page.title}{where}\n{page.body.strip()}"


def assemble(ctx: Context, *, conn=None, cfg: dict | None = None,
             pages: list[Page] | None = None) -> Assembled:
    """挑出这一次该带的页。永不抛：取不到页就返回空段并在 `note` 里说清。"""
    out = Assembled()
    conf = settings(cfg)
    out.budget = budget_for(ctx.feature, cfg)
    try:
        never_omit = int(conf.get("never_omit_priority") or 3)
    except (TypeError, ValueError):
        never_omit = 3
    try:
        probe_chars = int(conf.get("probe_chars") or 20000)
    except (TypeError, ValueError):
        probe_chars = 20000

    if pages is None:
        try:
            from bll.knowledge.sources import load_pages

            pages, out.sources_status = load_pages(conn, owner=ctx.owner, cfg=cfg)
        except Exception as exc:  # noqa: BLE001 - 知识层出任何错都不该拦住主业务
            out.note = f"公司知识这一次没接上（{exc.__class__.__name__}），只按既有规矩走。"
            return out
    owner = ctx.owner if ctx.owner is not None else ""
    probe = _fold((ctx.text_probe or "")[:probe_chars])
    folded_customers = {_fold(c) for c in ctx.customers if str(c).strip()}

    picked: list[tuple[tuple, Page, list[str]]] = []
    for page in pages:
        if page.status != "confirmed":
            continue
        if page.owner and ctx.owner is not None and page.owner != owner:
            continue
        if page.feature not in ("any", ctx.feature):
            continue
        if not _layout_ok(page, ctx):
            continue
        if not _stage_ok(page, ctx):
            continue
        if page.doc_kind and page.doc_kind not in ctx.doc_kinds:
            continue
        hit, words = _customer_hit(page, ctx, probe, folded_customers)
        if not hit:
            continue
        # 同样具体、同样级别时，通用的随包页排前；本机文件与公司库同档（都是这一家自己的内容）
        source_rank = 0 if page.source == "shipped" else 1
        key = (-_specificity(page, hit), -int(page.priority or 0), source_rank, page.id)
        picked.append((key, page, words))
    picked.sort(key=lambda t: t[0])

    chosen: list[Page] = []
    used = 0
    for key, page, words in picked:
        size = len(_render_page(page))
        must = int(page.priority or 0) >= never_omit
        # 「必带」不裁也**不占预算**：预算管的是可裁的那些页——必带的挤占预算，
        # 就会把本来装得下的应带页悄悄挤掉，而「必带」的本意是加上、不是替换
        if must or used + size <= out.budget:
            chosen.append(page)
            if not must:
                used += size
            if words:
                out.probe_hits[page.id] = list(dict.fromkeys(words))
        else:
            out.omitted.append(page.id)
    # 记账用的 id 按渲染顺序；渲染顺序 = 排好的顺序（chosen 已按 key 排）
    out.pages = chosen
    out.included = [p.id for p in chosen]
    if chosen:
        out.text = HEAD + "\n" + "\n\n".join(_render_page(p) for p in chosen)
    out.chars = len(out.text)

    notes: list[str] = []
    if out.omitted:
        titles = [p.title for _k, p, _w in picked if p.id in set(out.omitted)]
        shown = "、".join(titles[:5]) + ("…" if len(titles) > 5 else "")
        notes.append(f"为省篇幅略去 {len(out.omitted)} 页公司知识：{shown}"
                     f"（上限在 config/knowledge.yaml 的 budget_chars.{ctx.feature}）")
    for key in ("db", "shipped"):
        if out.sources_status.get(key):
            notes.append(out.sources_status[key])
    out.note = " ".join(notes)
    return out
