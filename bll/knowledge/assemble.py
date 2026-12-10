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
   `forms` = 填厂里那几种单据（合同 / 订单 / 对账单）时都带（整理成文、自定义表、图纸单独整理不带；
   订货明细 2026-10-05 起也不带，词表 `model.DOC_LAYOUTS`）。
4. 阶段：页写了阶段的，只在对话处于这个阶段时带（维护模式看全册）。
5. 单据种类：页写了的，要在这一次认出的单据种类里。
6. 客户：页写了客户或命中词的，**只在这一次的原文 / 用户那句话里真出现了它们时才带**
   （子串，NFKC + casefold 归一，判据与 Ctrl+K 检索共用 `bll/search/quick._fold`）。
知识页的排序：客户命中 > 版式对上 > 单据对上 > 阶段对上 > 功能对上 的具体度，再按级别，再按来源与 id。
知识页的预算：级别不低于 `never_omit_priority` 的先拿、不裁、**不占预算**；其余按序贪心，**整页取舍**，
装不下的跳过、后面的继续试。裁掉的页进 `omitted` 并生成一句给人看的话——
**调用方必须把它说出去**（提示条 / flags / 回执），静默少接一段是本仓反复记的假成功。

原先还有两个不经过这里的注入点（转换规则 md、skill_entries），2026-09-30 都并进来了。

「这一次会带哪几条规则」对外只此一处（2026-10-05，格式页「转换规则」小窗）
----------------------------------------------------------------------------
用户：「最好在整理页面里面切换到了某一个功能以后打开规则就是一个小窗口，只显示此功能相关的规则，比如切到了
转excel里面的合同功能，那么窗口里就显示common和contract类的规则，可以直接做维护」。小窗要列的正是 `assemble`
会挑的那几条，所以挑规则的判据拆成两层、两边共用：`_keys_ok`（键对不对得上：收件 / 参考资料 / 归属 / 功能 /
版式 / 阶段 / 单据，**不看状态、不看客户命中**）+ 状态是已确认 + `_customer_hit`。`assemble` 自己挑规则走
`_rule_lines`，对外的 `rules_for` 也走它——**别在小窗那边另写一份判据**，两份判据迟早一份改了一份没改。
`rules_for` 把键对得上的规则**不论状态**都列出来（待确认、已关掉的也在，`carried` 只对这一次真会带的为真），
按 `assemble` 摆规则的顺序，每条记上归哪一组（`rule_group`：通用 / 各种单据 / 这一种版式 / 图纸 / 客户专用）。
客户专用的那几条只在原文提到那家客户或命中词时才带，没给原文时 `carried` 恒为假、照列不误。
拆完之后 `assemble` 装出来的东西逐字节不变（2026-10-05 拿十二种现场、两种预算比过）。
同日用户另拍板**订货明细不带「各种单据」那几条**（讲的是需方 / 项目名称 / 加工要求 / 提货方式，明细表上没有这几格）：
改在 `model.DOC_LAYOUTS` 那一份词表上（`_layout_ok` 读它），装配与小窗一起变（标了「各种单据」的知识页同样不进明细）。
新旧两份 assemble（旧的词表钉回含 detail）在 1728 种现场 × 40 组随机页 × 2 种预算上比过：订货明细以外逐字段相同；
订货明细那几种现场恰好等于「旧的在去掉版式 = 各种单据的页之后」算出来的。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from bll.knowledge.config import budget_for, settings
from bll.knowledge.model import (DOC_LAYOUTS, Page, family, is_doc_format, is_hard_rule, is_inbox_page,
                                  is_memory, is_rule, layout_set)

#: 知识段的抬头：说清这是什么、序号与上面的规则无关
HEAD = "〔公司知识 · 本厂资料，由人工确认；与上面各节的序号无关〕"
#: 规则段的抬头
#: 条目写成「规则N【标题】」而不是「N.」：同一份提示词里程序的护栏是「1. 2. 3.」连号的，
#: 前言还按「第 5 条」点名其中一条——规则也用「N.」就又回到 2026-09-23 那次「同一份提示词里
#: 两个 7.」的毛病，「第 5 条」指不到唯一的一条
#: 后半句是**规则之间说法不一时谁说了算**（2026-10-07，建议单第 9 条「冲突时按优先级裁决」）：
#: 原先只说了程序护栏压过规则库（`ai_form._RULES_PREAMBLE`）、临时信息压过原件，规则库自己的几条之间
#: 没说——模型照哪条做都算守规矩。裁决只用两样看得见的东西：级别（必守），再按具体程度
#: （与 `_rule_rank` 同一个顺序，越具体的摆得越后）。确认之前 AI 查冲突、版本闸门照旧拦着，这一句是兜底。
RULES_HEAD = ("〔规则 · 必须遵守；「规则N」的编号只在这一段里有效，"
              "规则之间互相指的时候按【】里的标题认。"
              "两条规则说法不一时：标了（必守）的为准；都没标或都标了，越具体的为准"
              "——点名客户的 > 只管图纸的 > 只管某一种单据或某个阶段的 > 通用的〕")
#: 这一次带了程序规则（随程序发的那几条，`model.is_hard_rule`，2026-10-12）时换这一份抬头：它们标「（通用写法）」，
#: 本厂的规则和它说法不一样时以本厂的为准（用户拍板「厂里的规则为准」），标了必守的除外。没带程序规则时（对话、核对）
#: 照旧用上面那一份，提示词逐字节不变。
HARD_MARK = "（通用写法）"
RULES_HEAD_HARD = ("〔规则 · 必须遵守；「规则N」的编号只在这一段里有效，"
                   "规则之间互相指的时候按【】里的标题认。"
                   f"标了{HARD_MARK}的是程序给每一家厂的通用写法，其余的是本厂自己的规则。"
                   "两条规则说法不一时：标了（必守）的为准；其次本厂的规则压过标了"
                   f"{HARD_MARK}的；再其次越具体的为准"
                   "——点名客户的 > 只管图纸的 > 只管某一种单据或某个阶段的 > 通用的〕")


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
    #: 程序执行的规则（2026-10-09 规则中心，`bll/rules/program.py`）：键对得上、已确认的那几条，
    #: [(规则编号, 类型, 参数)]。**不进提示词**，由调用方（转格式）交给 `program.apply`
    program_rules: list = field(default_factory=list)
    #: 术语对照（2026-12-05，`bll/terms/library.note_for`）：原文里出现了、模型自己猜不准的代号与它的意思。
    #: 接在 `knowledge_text` 后面一起发；没有命中是空串、提示词逐字节不变。不占知识页的预算（`chars` 不算它）
    terms_text: str = ""


def _fold(text) -> str:
    from bll.search.quick import _fold as fold   # noqa: PLC2701 - 与 Ctrl+K 同一份判据

    return fold(text)


def _layout_ok(page: Page, ctx: Context) -> bool:
    """版式对不对得上。一条规则可以勾几种（2026-10-21，`model.layout_set`）：这一次的版式在勾的那几种里就带；
    勾了「图纸」的，原文来自 CAD 时哪一种单据都带。「各种单据」（forms）= 合同 / 订单 / 对账单，订货明细不在里面
    （2026-10-05 用户拍板，词表在 `model.DOC_LAYOUTS`）。"""
    picked = layout_set(page.layout)
    if picked is None:
        return True
    if ctx.feature != "format":
        return False
    # 本厂新建的出单格式（2026-12-03）：挂在它自己身上的规则、照它那一族（base）的规则都带
    if ctx.layout in picked or family(ctx.layout) in picked:
        return True
    return bool(ctx.drawing and "drawing" in picked)


def _is_forms(page: Page) -> bool:
    """这一条的版式正好是「各种单据」那三种（老值 forms，或者勾的正是合同、订单、对账单）。"""
    return layout_set(page.layout) == frozenset(DOC_LAYOUTS)


def _is_drawing_only(page: Page) -> bool:
    return layout_set(page.layout) == frozenset({"drawing"})


def _has_layout(page: Page) -> bool:
    """写了具体版式（不是都适用、也不正好是各种单据那三种）。"""
    picked = layout_set(page.layout)
    return picked is not None and picked != frozenset(DOC_LAYOUTS)


def _stage_ok(page: Page, ctx: Context) -> bool:
    if page.stage in ("", "global"):
        return True
    if ctx.mode == "maintenance":
        return True
    return page.stage == ctx.stage


def _customer_hit(page: Page, ctx: Context, probe: str,
                  folded_customers: set[str]) -> tuple[bool, list[str]]:
    """页写了客户 / 命中词时，这一次有没有命中。返回 (命中了没, 命中的词)。

    **规则不看这两格**（2026-10-08 用户拍板「客户这一栏，直接在规则里全局弃用」）：存的时候已经清掉了
    （`model.normalize`），这里再兜一道——库里、快照里留着老数据的规则照通用的带，不再只在提到某个客户时才带。"""
    if is_doc_format(page):
        # 单据格式（2026-11-29，`bll/knowledge/doc_formats.py`）：这一页自己写着怎么认这种单据（几组词都要在原文里），
        # 原文认上了才带——不看客户、命中词那两格（`normalize` 已经清掉了）。读法写错的页不带
        from bll.knowledge import doc_formats

        fmt, bad = doc_formats.parse(page.body, title=page.title)
        ok = not bad and bool(probe) and fmt.matches(doc_formats.fold(probe))
        return ok, ([page.title] if ok else [])
    if is_rule(page) or (not page.customer and not page.match_terms):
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


def customer_hit(page: Page, *, customers=(), probe: str = "", cfg: dict | None = None) -> bool:
    """写了客户 / 命中词的页，这一次对不对得上（没写的恒对得上）。判据同装配（`_customer_hit`），
    原文按 `probe_chars` 截、客户名与原文都归一（与 `_probe_of` 同一份算法）。给装配以外按客户挑页的地方用
    （报价页「相关知识」，`bll/quote/knowledge.py`，2026-10-22）。"""
    ctx = Context(feature="any", customers=tuple(str(c) for c in customers if str(c or "").strip()),
                  text_probe=str(probe or ""))
    _owner, folded_probe, folded = _probe_of(ctx, settings(cfg))
    return _customer_hit(page, ctx, folded_probe, folded)[0]


def _specificity(page: Page, customer_hit: bool) -> int:
    score = 0
    if customer_hit and (page.customer or page.match_terms):
        score += 4
    if _has_layout(page):
        score += 2
    if page.doc_kind:
        score += 2
    if page.stage not in ("", "global"):
        score += 1
    if page.feature != "any":
        score += 1
    return score


def _rule_rank(page: Page) -> int:
    """规则的摆放顺序：通用 → 按版式 / 阶段 / 单据 → 图纸。同一档里照文件 / 库里的顺序。
    （「点名客户」那一档 2026-10-08 随规则弃用客户一起没了。）"""
    if _is_drawing_only(page):
        return 2
    if _has_layout(page) or page.stage not in ("", "global") or page.doc_kind:
        return 1
    return 0


#: 规则归哪一组（`rule_group`）。顺序就是格式页「转换规则」小窗里摆的顺序（2026-10-05）。
#: `scoped` = 写了阶段或单据种类的（对话、核对那几条路才有），转格式碰不到这一组。
#: 「文件起名」（`naming`，2026-11-14 用户「关于各种文件起名的规则可以单开一类」）：程序执行的规则里起名的那一类
#: （`bll/naming.py`），单列一组排在最后
RULE_GROUPS = ("any", "forms", "layout", "scoped", "drawing", "customer", "program", "naming")
#: 2026-10-15：「程序执行」原先写「程序执行（不发给模型）」，括号里那半句是说明，删了（铁律 12 延伸）
RULE_GROUP_ZH = {"any": "通用", "forms": "各种单据", "layout": "这一种版式", "scoped": "按阶段或单据",
                 "drawing": "图纸", "customer": "客户专用", "program": "程序执行", "naming": "文件起名"}


def rule_group(page) -> str:
    """一条规则归哪一组。与 `_rule_rank` 同一套判据：客户专用 > 图纸 > 写了具体版式 / 阶段 / 单据 > 通用；
    排在最前那一档（`_rule_rank` 为 0）再按「版式」分成都适用（any）与各种单据（forms）两组。
    「客户专用」那一组 2026-10-08 起规则不再进（规则弃用客户），名字留在 `RULE_GROUPS` 里只为老调用方认得。"""
    if _is_drawing_only(page):
        return "drawing"
    if _has_layout(page):
        return "layout"
    if page.stage not in ("", "global") or page.doc_kind:
        return "scoped"
    return "forms" if _is_forms(page) else "any"


@dataclass(frozen=True)
class RuleLine:
    """`rules_for` 交出的一行：一条键对得上的规则、它归哪一组、这一次带不带、客户专用的这一次命中了哪几个词。
    `index` 是它在交进来的那份页里排第几（同一档里照它排，`assemble` 也照它排）。"""

    page: Page
    group: str
    carried: bool
    hits: tuple = ()
    index: int = 0
    #: 程序执行的规则（组 `program`，2026-10-09）：这一次程序照不照它做。它们恒不进提示词（`carried` 恒假）
    executes: bool = False


def _render_page(page: Page) -> str:
    where = f"（客户：{page.customer}）" if page.customer else ""
    return f"〔{page.id}〕{page.title}{where}\n{page.body.strip()}"


def _render_rule(n: int, page: Page) -> str:
    if int(page.priority or 0) >= 3:
        mark = "（必守）"
    elif is_hard_rule(page):
        mark = HARD_MARK
    else:
        mark = ""
    return f"规则{n}【{page.title}】{mark}\n{page.body.strip()}"


def render_rules(pages: list[Page]) -> str:
    """规则段：抬头 + 连号的条目。给不经过 `assemble` 的地方（维护模式列全册）也用这一份写法。"""
    if not pages:
        return ""
    head = RULES_HEAD_HARD if any(is_hard_rule(p) for p in pages) else RULES_HEAD
    return head + "\n" + "\n\n".join(_render_rule(i + 1, p) for i, p in enumerate(pages))


def _visible(page: Page, ctx: Context, owner: str, probe: str,
             folded_customers: set[str]) -> tuple[bool, list[str]]:
    """这一页这一次该不该带（两类共用一份判据）。返回 (带不带, 命中的词)。"""
    if page.status != "confirmed":
        return False, []
    if not _keys_ok(page, ctx, owner):
        return False, []
    return _customer_hit(page, ctx, probe, folded_customers)


def _keys_ok(page: Page, ctx: Context, owner: str) -> bool:
    """这一页的键和这一次的现场对不对得上（两类共用；**不看状态、不看客户命中**——那两样由调用方接着判）。"""
    if is_inbox_page(page):
        # 收件规则（文件头第 0 条）：不论 feature 写的是什么都不带——维护模式看全册也不带
        return False
    if is_memory(page):
        # 「我的记忆」不走规则与公司知识的挑法（2026-10-06）：它按人取、单独成段（`bll/knowledge/memory.py`），
        # 混进来就会被当成必守的规则一条不裁、或者跟公司知识抢预算、并且以「公司知识」的名义发出去
        return False
    if is_doc_format(page):
        # 单据格式（2026-11-29）：带不带只看原文对不对得上它自己的认法（`_customer_hit`），哪个功能、哪种版式、哪个阶段都一样；
        # 「单据」那一格是给老客户端跳过用的记号，这里不看。只认公司共享的
        return not page.owner
    if page.kind == "reference":
        # 参考资料（国标、作业指导书全文）只按问题检索（`retrieve.py`），整页带一份就是几万字
        return False
    if page.kind == "sample":
        # 规则样本（2026-10-16，`bll/rules/samples.py`）：几个文件编号的 JSON，草稿试转回归用，不是给模型看的字
        return False
    if page.owner and ctx.owner is not None and page.owner != owner:
        return False
    if page.feature not in ("any", ctx.feature):
        return False
    if not _layout_ok(page, ctx):
        return False
    if not _stage_ok(page, ctx):
        return False
    if page.doc_kind and page.doc_kind not in ctx.doc_kinds:
        return False
    return True


def is_program(page) -> bool:
    """程序执行的规则（规则中心那一版的 `enforce` 是 program）：不进提示词。"""
    return is_rule(page) and str((getattr(page, "extra", None) or {}).get("enforce") or "") == "program"


def _rule_lines(pages: list[Page], ctx: Context, owner: str, probe: str,
                folded_customers: set[str]) -> list[RuleLine]:
    """键对得上的规则（**不论状态**），按 `assemble` 摆规则的顺序：通用 → 版式 / 阶段 / 单据 → 图纸 → 客户，
    同一档照交进来的顺序。`carried` = 这一次真会带：已确认、客户专用的还要命中——与 `_visible` 同一份判据。
    程序执行的规则不在这里（它们不进提示词，`program_rules_for`）。"""
    from bll.knowledge.model import has_step_in

    lines: list[RuleLine] = []
    for index, page in enumerate(pages):
        if not is_rule(page) or is_program(page) or not _keys_ok(page, ctx, owner):
            continue
        if not has_step_in(page, ctx.layout):
            continue        # 管合同的配置 / 加工要求规则，在订货明细上没有那一步（2026-11-05，`model.has_step_in`）
        hit, words = _customer_hit(page, ctx, probe, folded_customers)
        carried = page.status == "confirmed" and hit
        lines.append(RuleLine(page=page, group=rule_group(page), carried=carried,
                              hits=tuple(words) if carried else (), index=index))
    lines.sort(key=lambda line: (_rule_rank(line.page), line.index))
    return lines


def program_pages_for(pages: list[Page], ctx: Context, owner: str) -> list[Page]:
    """这一次该由程序执行的规则那几页：已确认、键对得上（同 `_keys_ok`），照交进来的先后。
    起名（`bll/naming.py`，2026-11-14）要看页上的归属与版式定先后，所以交页；别的调用方用 `program_rules_for`。"""
    return [page for page in pages or []
            if is_program(page) and page.status == "confirmed" and _keys_ok(page, ctx, owner)]


def program_rules_for(pages: list[Page], ctx: Context, owner: str) -> list[tuple[str, str, dict]]:
    """这一次该由程序执行的规则：已确认、键对得上（同 `_keys_ok`）的程序规则 → [(编号, 类型, 参数)]。"""
    out = []
    for page in program_pages_for(pages, ctx, owner):
        extra = page.extra or {}
        params = extra.get("params") if isinstance(extra.get("params"), dict) else {}
        out.append((page.id, str(extra.get("type_code") or ""), dict(params)))
    return out


def _probe_chars(conf: dict) -> int:
    """在原文的前多少字里找（命中词、术语对照同一个数）。"""
    try:
        return int(conf.get("probe_chars") or 20000)
    except (TypeError, ValueError):
        return 20000


def _probe_of(ctx: Context, conf: dict) -> tuple[str, str, set[str]]:
    """(归属, 归一过的原文, 归一过的客户名)：`assemble` 与 `rules_for` 同一份算法。"""
    probe_chars = _probe_chars(conf)
    owner = ctx.owner if ctx.owner is not None else ""
    probe = _fold((ctx.text_probe or "")[:probe_chars])
    folded_customers = {_fold(c) for c in ctx.customers if str(c).strip()}
    return owner, probe, folded_customers


def rules_for(ctx: Context, pages: list[Page] | None = None, *, conn=None,
              cfg: dict | None = None) -> list[RuleLine]:
    """这一次调用会带哪几条规则（2026-10-05，格式页「转换规则」小窗用；判据与 `assemble` 是同一份）。

    - `pages` 给了就在这几页里挑（小窗交的是文件里的 + 公司库里不论状态的那几行，照装配合页的顺序摆好）；
      不给就取 `assemble` 会取的那一份（`sources.load_pages`：文件 + 公司库 / 本机快照）。
    - 交出键对得上的**每一条**规则，不论状态（待确认、已关掉的也在）；`carried` 只对这一次真会带的为真，
      所以 `[l.page for l in rules_for(ctx, pages) if l.carried]` 恒等于 `assemble(ctx, pages=pages).rule_pages`。
    - 顺序就是 `assemble` 摆规则的顺序；`group` 是 `RULE_GROUPS` 里的一个。
    - 客户专用的那几条（写了客户或命中词）只在 `ctx.text_probe` / `ctx.customers` 里提到它们时才带；
      没给原文时 `carried` 恒为假，照列不误（小窗写「原文提到「…」时才带」）。
    永不抛：取不到页就回空表。"""
    conf = settings(cfg)
    if pages is None:
        try:
            from bll.knowledge.sources import load_pages

            pages, _status = load_pages(conn, owner=ctx.owner, cfg=cfg)
        except Exception:  # noqa: BLE001 - 知识层出任何错都不该拦住调用方
            return []
    owner, probe, folded_customers = _probe_of(ctx, conf)
    lines = _rule_lines(list(pages), ctx, owner, probe, folded_customers)
    # 程序执行的规则（2026-10-09）：键对得上的也列出来（组 `program`，排在最后），不进提示词；
    # `executes` 判据同 `program_rules_for`（已确认、键对得上）
    # 起名的规则（2026-11-14，`bll/naming.py`）是程序执行的规则里单列的一类：组 `naming`
    from bll.naming import is_naming_rule

    lines += [RuleLine(page=page, group="naming" if is_naming_rule(page) else "program", carried=False, index=i,
                       executes=page.status == "confirmed")
              for i, page in enumerate(pages) if is_program(page) and _keys_ok(page, ctx, owner)]
    return lines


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

    if pages is None:
        try:
            from bll.knowledge.sources import load_pages

            pages, out.sources_status = load_pages(conn, owner=ctx.owner, cfg=cfg)
        except Exception as exc:  # noqa: BLE001 - 知识层出任何错都不该拦住主业务
            out.note = f"本厂规则与公司知识这一次没接上（{exc.__class__.__name__}），只按程序里的规矩走。"
            return out
    owner, probe, folded_customers = _probe_of(ctx, conf)

    # 规则走 `_rule_lines`（与对外的 `rules_for` 同一份判据，2026-10-05）；知识页照旧走 `_visible`。
    # 仍按页的顺序走一遍：命中词记账（`probe_hits`）的先后与原先一样
    pages = list(pages)
    rule_lines = _rule_lines(pages, ctx, owner, probe, folded_customers)
    carried = {line.index: line for line in rule_lines if line.carried}
    picked: list[tuple[tuple, Page, list[str]]] = []
    for index, page in enumerate(pages):
        if is_rule(page):
            line = carried.get(index)
            if line is not None and line.hits:
                out.probe_hits[page.id] = list(dict.fromkeys(line.hits))
            continue
        hit, words = _visible(page, ctx, owner, probe, folded_customers)
        if not hit:
            continue
        if words:
            out.probe_hits[page.id] = list(dict.fromkeys(words))
        # 同样具体、同样级别时，通用的随包页排前；本机文件与公司库同档（都是这一家自己的内容）
        source_rank = 0 if page.source == "shipped" else 1
        key = (-_specificity(page, hit), -int(page.priority or 0), source_rank, page.id)
        picked.append((key, page, words))

    out.program_rules = program_rules_for(pages, ctx, owner)
    # 规则：一条不裁，照文件 / 库里的顺序（`sources.merge` 保住了随包顺序、覆盖的就在原位）
    out.rule_pages = [line.page for line in rule_lines if line.carried]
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
    # 术语对照：原文（或用户那句话）里出现的代号才带，认是哪家的写法也看这一段原文；只读本机，不连库
    if ctx.text_probe:
        from bll.terms.library import note_for

        out.terms_text = note_for(ctx.text_probe[:_probe_chars(conf)])
        if out.terms_text:
            out.knowledge_text = "\n\n".join(t for t in (out.knowledge_text, out.terms_text) if t)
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
