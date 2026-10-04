"""唯一装配函数：按调用现场看得见的键挑出相关的 AI 规则与知识页，知识页按预算裁，逐条记账。

**全部确定性**（铁律 1）：过滤是等值匹配，排序是固定的元组序，预算是贪心整页取舍；
同一份输入两次得到同一份 `included`。没有打分、没有模型、没有随机。

两类东西，同一套挑法（2026-09-30 用户：「我本意是想把 ai 规则做进 RAG 里面，这样就可以避免
ai 规则没读全的问题」；拍板「按标签挑，对上的一条不少」）：
- **规则**（`kind = rule`，= AI 规则）：键对得上的**一条不裁**——规则漏一条就等于没守，
  所以不进预算、不按意思找；按文件 / 库里的顺序摆（通用的在前、版式的其次、图纸的再次、
  点名客户的最后），在提示词里单独成段、标明必须遵守。级别 3（必守）的标题另记一份，
  调用方在原文之后再复述一遍（`must_titles`）。
- **知识页**（客户档案 / 案例 / 制度文档）：挑中之后按功能预算裁，规则照旧。

挑法（两类相同）
----------------
0. **收件规则一律不带**（2026-10-04，`model.is_inbox_page`）：它是程序照着判 AI收件箱里「这一项算不算缺」的
   结构化句式，不是给模型看的话。不论「适用」写的是什么——被老版编辑器强转成「都适用」的那种按正文首行 /
   命中词里的记号也认得出——对话、转格式、核对、识图、维护模式都不带。
1. 状态 `confirmed`；归属是公司共享或这个人自己的。
2. 功能：页的 `feature` 是 `any` 或等于这一次的功能。
3. 版式：页写了版式的，只在转格式且版式对得上时带（图纸那一族在原文来自 CAD 时也带）；
   `forms` = 填厂里那几种单据时都带（整理成文、自定义表、图纸单独整理不带）。
4. 阶段：页写了阶段的，只在对话处于这个阶段时带（维护模式看全册）。
5. 单据种类：页写了的，要在这一次认出的单据种类里。
6. 客户：页写了客户或命中词的，**只在这一次的原文 / 用户那句话里真出现了它们时才带**
   （子串，NFKC + casefold 归一，判据与 Ctrl+K 检索共用 `bll/search/quick._fold`）。
知识页的排序：客户命中 > 版式对上 > 单据对上 > 阶段对上 > 功能对上 的具体度，再按级别，再按来源与 id。
知识页的预算：级别不低于 `never_omit_priority` 的先拿、不裁、**不占预算**；其余按序贪心，**整页取舍**，
装不下的跳过、后面的继续试。裁掉的页进 `omitted` 并生成一句给人看的话——
**调用方必须把它说出去**（提示条 / flags / 回执），静默少接一段是本仓反复记的假成功。

原先还有两个不经过这里的注入点（转换规则 md、skill_entries），2026-09-30 都并进来了。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from bll.knowledge.config import budget_for, settings
from bll.knowledge.model import DOC_LAYOUTS, LAYOUT_ALIAS, Page, is_inbox_page, is_rule

#: 知识段的抬头：说清这是什么、序号与上面的规则无关
HEAD = "〔公司知识 · 本厂资料，由人工确认；与上面各节的序号无关〕"
#: 规则段的抬头
#: 条目写成「规则N【标题】」而不是「N.」：同一份提示词里程序的护栏是「1. 2. 3.」连号的，
#: 前言还按「第 5 条」点名其中一条——规则也用「N.」就又回到 2026-09-23 那次「同一份提示词里
#: 两个 7.」的毛病，「第 5 条」指不到唯一的一条
RULES_HEAD = ("〔规则 · 必须遵守；「规则N」的编号只在这一段里有效，"
              "规则之间互相指的时候按【】里的标题认〕")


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
    """装配结果。

    `text` = 规则段 + 知识段，给「整段接进提示词」的调用方；要分开摆的（转格式填单据那条，
    规则前面要加一段「谁说了算」）用 `rules_text` / `knowledge_text`。
    `included` / `omitted` / `chars` / `budget` 只管知识页（预算只管它们）；规则记在 `rules`。
    `note` 说给人听。
    """

    text: str = ""
    rules_text: str = ""
    knowledge_text: str = ""
    included: list[str] = field(default_factory=list)
    omitted: list[str] = field(default_factory=list)
    rules: list[str] = field(default_factory=list)
    must_titles: list[str] = field(default_factory=list)
    chars: int = 0
    rules_chars: int = 0
    budget: int = 0
    note: str = ""
    probe_hits: dict[str, list[str]] = field(default_factory=dict)
    sources_status: dict[str, str] = field(default_factory=dict)
    pages: list[Page] = field(default_factory=list)
    rule_pages: list[Page] = field(default_factory=list)


def _fold(text) -> str:
    from bll.search.quick import _fold as fold   # noqa: PLC2701 - 与 Ctrl+K 同一份判据

    return fold(text)


def _layout_ok(page: Page, ctx: Context) -> bool:
    if page.layout in ("", "any"):
        return True
    if ctx.feature != "format":
        return False
    want = LAYOUT_ALIAS.get(ctx.layout, ctx.layout)
    if page.layout == "forms":
        return want in DOC_LAYOUTS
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
    if page.layout not in ("", "any", "forms"):
        score += 2
    if page.doc_kind:
        score += 2
    if page.stage not in ("", "global"):
        score += 1
    if page.feature != "any":
        score += 1
    return score


def _rule_rank(page: Page) -> int:
    """规则的摆放顺序：通用 → 按版式 / 阶段 / 单据 → 图纸 → 点名客户。同一档里照文件 / 库里的顺序。"""
    if page.customer or page.match_terms:
        return 3
    if page.layout == "drawing":
        return 2
    if page.layout not in ("", "any", "forms") or page.stage not in ("", "global") or page.doc_kind:
        return 1
    return 0


def _render_page(page: Page) -> str:
    where = f"（客户：{page.customer}）" if page.customer else ""
    return f"〔{page.id}〕{page.title}{where}\n{page.body.strip()}"


def _render_rule(n: int, page: Page) -> str:
    must = "（必守）" if int(page.priority or 0) >= 3 else ""
    where = f"（客户：{page.customer}）" if page.customer else ""
    return f"规则{n}【{page.title}】{must}{where}\n{page.body.strip()}"


def render_rules(pages: list[Page]) -> str:
    """规则段：抬头 + 连号的条目。给不经过 `assemble` 的地方（维护模式列全册）也用这一份写法。"""
    if not pages:
        return ""
    return RULES_HEAD + "\n" + "\n\n".join(_render_rule(i + 1, p) for i, p in enumerate(pages))


def _visible(page: Page, ctx: Context, owner: str, probe: str,
             folded_customers: set[str]) -> tuple[bool, list[str]]:
    """这一页这一次该不该带（两类共用一份判据）。返回 (带不带, 命中的词)。"""
    if page.status != "confirmed":
        return False, []
    if is_inbox_page(page):
        # 收件规则（文件头第 0 条）：不论 feature 写的是什么都不带——维护模式看全册也不带
        return False, []
    if page.kind == "reference":
        # 参考资料（国标、作业指导书全文）只按问题检索（`retrieve.py`），整页带一份就是几万字
        return False, []
    if page.owner and ctx.owner is not None and page.owner != owner:
        return False, []
    if page.feature not in ("any", ctx.feature):
        return False, []
    if not _layout_ok(page, ctx):
        return False, []
    if not _stage_ok(page, ctx):
        return False, []
    if page.doc_kind and page.doc_kind not in ctx.doc_kinds:
        return False, []
    return _customer_hit(page, ctx, probe, folded_customers)


def assemble(ctx: Context, *, conn=None, cfg: dict | None = None,
             pages: list[Page] | None = None) -> Assembled:
    """挑出这一次该带的规则与知识页。永不抛：取不到页就返回空段并在 `note` 里说清。"""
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
            out.note = f"本厂规则与公司知识这一次没接上（{exc.__class__.__name__}），只按程序里的规矩走。"
            return out
    owner = ctx.owner if ctx.owner is not None else ""
    probe = _fold((ctx.text_probe or "")[:probe_chars])
    folded_customers = {_fold(c) for c in ctx.customers if str(c).strip()}

    rules: list[tuple[int, int, Page]] = []
    picked: list[tuple[tuple, Page, list[str]]] = []
    for index, page in enumerate(pages):
        hit, words = _visible(page, ctx, owner, probe, folded_customers)
        if not hit:
            continue
        if words:
            out.probe_hits[page.id] = list(dict.fromkeys(words))
        if is_rule(page):
            rules.append((_rule_rank(page), index, page))
            continue
        # 同样具体、同样级别时，通用的随包页排前；本机文件与公司库同档（都是这一家自己的内容）
        source_rank = 0 if page.source == "shipped" else 1
        key = (-_specificity(page, hit), -int(page.priority or 0), source_rank, page.id)
        picked.append((key, page, words))

    # 规则：一条不裁，照文件 / 库里的顺序（`sources.merge` 保住了随包顺序、覆盖的就在原位）
    rules.sort(key=lambda t: (t[0], t[1]))
    out.rule_pages = [p for _r, _i, p in rules]
    out.rules = [p.id for p in out.rule_pages]
    out.must_titles = [p.title for p in out.rule_pages if int(p.priority or 0) >= 3]
    out.rules_text = render_rules(out.rule_pages)
    out.rules_chars = len(out.rules_text)

    picked.sort(key=lambda t: t[0])
    chosen: list[Page] = []
    used = 0
    for _key, page, _words in picked:
        size = len(_render_page(page))
        must = int(page.priority or 0) >= never_omit
        # 「必带」不裁也**不占预算**：预算管的是可裁的那些页——必带的挤占预算，
        # 就会把本来装得下的应带页悄悄挤掉，而「必带」的本意是加上、不是替换
        if must or used + size <= out.budget:
            chosen.append(page)
            if not must:
                used += size
        else:
            out.omitted.append(page.id)
            out.probe_hits.pop(page.id, None)
    # 记账用的 id 按渲染顺序；渲染顺序 = 排好的顺序（chosen 已按 key 排）
    out.pages = chosen
    out.included = [p.id for p in chosen]
    if chosen:
        out.knowledge_text = HEAD + "\n" + "\n\n".join(_render_page(p) for p in chosen)
    out.chars = len(out.knowledge_text)
    out.text = "\n\n".join(t for t in (out.rules_text, out.knowledge_text) if t)

    notes: list[str] = []
    if out.omitted:
        titles = [p.title for _k, p, _w in picked if p.id in set(out.omitted)]
        shown = "、".join(titles[:5]) + ("…" if len(titles) > 5 else "")
        notes.append(f"为省篇幅略去 {len(out.omitted)} 页公司知识：{shown}")
    for key in ("db", "shipped"):
        if out.sources_status.get(key):
            notes.append(out.sources_status[key])
    out.note = " ".join(notes)
    return out
