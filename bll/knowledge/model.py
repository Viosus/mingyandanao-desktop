"""知识页的数据类与键的词表。

一页 = 一段给模型看的公司内容 + 几个**看得见的键**（适用哪个功能、哪种版式、哪个阶段、
哪种单据、哪家客户）。装配时只按这些键做等值匹配（`assemble.py`），没有打分、没有模型
——挑了哪几页人能复现，这是铁律 1 在这一层的形状。

键的词表只此一份；`pagefile.py`（md 里的中文标签）、`store.py`（库里的列）、界面上的下拉
都从这里取。加一个值只改这里。

2026-10-05：`DOC_LAYOUTS`（「各种单据」管得着哪几种）去掉了订货明细（用户拍板：那几条讲的需方 / 项目名称 /
加工要求 / 提货方式明细表上没有）。装配、格式页「转换规则」小窗、版本组都读这一份，改这里三处一起变。

**「版式」可以勾几种（2026-10-21 用户：「把合同制作的话术标准和这两个功能共享，把规则适用的范围改成可勾选制，
而非武断的适用于全部或者适用于其一」）**。`page.layout` 从此是一串：`any`（都适用）、`forms`（合同 / 订单 / 对账单，
老值照认）、一种（`contract`），或者几种用逗号接起来（`contract,order,detail`，次序按 `PICK_LAYOUTS`）。
「都适用」单独算，**五种全勾不是都适用**（都适用还管对话、核对、整理成文；2026-10-21 复核改）。
判据只此几个函数：`layout_set`（这一条管得着哪几种，None = 都适用）、`norm_layout`（归一成上面那几种写法）、
`legacy_layout`（老版本认得的那一个值）、`layout_zh`（给人看的叫法）。**别再拿 `page.layout == "某一种"` 判**——
勾了几种的规则那样比一种都对不上。
**老版本（1.2.1 及以前）只认一个值**：规则存进公司库时 `layout` 那一列写 `legacy_layout`（勾的那几种里老版本认得的
最大一份——都勾了写 any、合同订单对账单都在写 forms、否则写排在最前的那一种），整串另存在那一版的 `params_json`
的 `layouts` 里（`bll/rules/store.py`）。老版本照那一列挑，带得比新版少、绝不会多带，升级就齐了。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from bll.workflow.stages import STAGE_ORDER, STAGE_TITLES

#: 适用的功能。`any` = 每个功能都带。
#: `inbox` = 收件核对（2026-10-04）：**这一档永远不进提示词**——收件规则是程序照着判「AI收件箱里这一项
#: 算不算缺」的结构化句式（`bll/inbox/policy.py`），不是给模型看的话；`assemble` 按功能等值挑，
#: feature=inbox 的页本来就挑不进 chat / format / check / scan。被老版编辑器强转成「都适用」的那种
#: 由 `is_inbox_rule` 认正文首行。
#: `quote` = 报价（2026-10-22 用户：「当报价功能出现的时候，公司知识需要有配套的改进，有些文档会标记成适用于报价功能，
#: 然后被调用」）：**只给公司知识页用**（`validate_keys` 不许规则标它）。报价页「相关知识」摆出来、明言AI 的报价工具
#: 把它交给模型（`bll/quote/knowledge.py`）；**它不进算钱那一步**，报价照旧全由程序算。
FEATURES = ("any", "chat", "format", "check", "scan", "inbox", "quote")
FEATURE_ZH = {"any": "都适用", "chat": "对话", "format": "转格式", "check": "核对", "scan": "识图",
              "inbox": "收件核对", "quote": "报价"}

#: 报价那一档（见上）。**标了报价的页阶段一律钉成报价**（`normalize`）：1.3.0 及以前的编辑器不认「报价」这一档，
#: 打开这一页会悄悄把「适用」退回都适用（下拉退回第一项）、存了再被人确认就哪儿都带；阶段那一格老编辑器认得、原样留着，
#: 所以被强转之后最多是「都适用 + 报价阶段」——只在对话里、全库正好卡在报价阶段时才带，转格式、核对、识图、收件都带不上
#: （`assemble._stage_ok`：那几处的阶段是全阶段）。报价那边照样认这种页（`bll/quote/knowledge.pick`）
QUOTE_FEATURE = "quote"
QUOTE_STAGE = "quote"

#: 收件规则（2026-10-04 用户拍板「收件箱的检查规则写进规则库」）的三样身份记号，判据只此一处：
#: - `INBOX_FEATURE`：「适用」那一格的值；
#: - `INBOX_MARK`：正文第一个非空行的开头（老版编辑器会把「适用」改成「都适用」，正文它不动）；
#: - `INBOX_SENTINEL`：命中词里补的记号。老版装配按命中词在原文里找，这个记号不会出现在任何原文里，
#:   所以就算被强转成「都适用」又被人确认，老版也一次都不把它带进提示词（研究阶段实跑过）。
INBOX_FEATURE = "inbox"
INBOX_MARK = "收件规则"
INBOX_SENTINEL = "〔收件规则·不进提示词〕"

#: 版式（只对转格式有意义）。`any` = 每种版式都带。
#: `forms` = **填厂里那几种单据时都带**（合同 / 订单 / 对账单），整理成文、自定义表、
#: 图纸单独整理那几条路不带（2026-09-30 转换规则并进规则库：原先 `common` 那一节只在填单据时接，
#: 规则里讲的是 customer / requirements 这些单据上的格子，整理成文那份 JSON 里根本没有它们）。
#: **订货明细不带「各种单据」**（2026-10-05 用户拍板：那几条讲的是需方 / 项目名称 / 加工要求 / 提货方式，
#: 明细表上没有这几格）：明细只带「都适用」、明细自己的、原文来自 CAD 时图纸那一族、对得上的客户专用。
LAYOUTS = ("any", "forms", "contract", "order", "statement", "detail", "drawing")
LAYOUT_ZH = {"any": "都适用", "forms": "各种单据", "contract": "加工承揽合同", "order": "订单",
             "statement": "对账单", "detail": "订货明细", "drawing": "图纸"}
#: 同族版式（转格式那边的版式 key → 这里的词）。只此一份。
LAYOUT_ALIAS = {"statement_plain": "statement", "contract_flat": "contract",
                # 大合同（2026-11-01，Word 的《工程玻璃定作加工合同》）是合同的另一种版式：规则、复查、写法整理、跑两遍都照合同的口径
                "big_contract": "contract"}


#: 本厂新建的出单格式（2026-12-03，`bll/formats/company_templates.py`）：键 `tpl-<8 位>`。规则的「版式」可以写它
#: （只给这一份格式的规则），转格式时它照自己的「照哪种单据填」（base）那一族带规则。
FORMAT_KEY_RE = re.compile(r"tpl-[0-9a-f]{8}\Z")


def is_format_key(key) -> bool:
    return bool(FORMAT_KEY_RE.match(str(key or "")))


def family(layout_key) -> str:
    """转格式那边的一个版式键归哪一族（规则那边的词）：同族版式照 `LAYOUT_ALIAS`；本厂新建的出单格式照它的 base
    （不照哪一种 = 空串）。**判「这一次是不是合同 / 订单 / 对账单那一族」一律问它**，别再写 `layout_key in (…)`。
    base 现从本机规则快照读（只读、不连库）。"""
    key = str(layout_key or "")
    if is_format_key(key):
        try:
            from bll.formats import company_templates

            return company_templates.base_of(key)
        except Exception:  # noqa: BLE001 - 读不到就当不照哪一种（少带规则，不错带）
            return ""
    return LAYOUT_ALIAS.get(key, key)


def layout_listed(layout_key, layouts) -> bool:
    """这一种版式在不在一张版式名单里（`formats.yaml` 的 review / twice / wording 那几段）：名单里写着它自己、
    或者写着它归的那一种都算（2026-11-01）——升级上来的机器上那几段是装机那天抄出来的，没有新加的版式名字
    （大合同归加工承揽合同；本厂新建的出单格式归它的 base）。"""
    key = str(layout_key or "")
    names = {str(x) for x in layouts or []}
    fam = family(key)
    return key in names or bool(fam and fam in names)
#: `forms` 管得着的版式（归一之后的词）。判据只此一处：装配（`assemble._layout_ok`）、格式页「转换规则」小窗
#: （`assemble.rules_for`）、版本组（`versions.scopes_meet`）都读它。2026-10-05 起不含 `detail`（见上）
DOC_LAYOUTS = ("contract", "order", "statement")
#: 编辑器里能勾的几种（2026-10-21，见文件头），也是几种接成一串时的次序。
#: **五种全勾不等于都适用**（2026-10-21 复核改）：都适用（any）还管对话、核对、整理成文、「其他」版式；五种全勾只管这五种单据
PICK_LAYOUTS = ("contract", "order", "statement", "detail", "drawing")
#: 认中文叫法（知识文件里写「版式：合同、订单」、对话里模型交「订货明细」都认）
_LAYOUT_WORDS = {**{zh: k for k, zh in LAYOUT_ZH.items()}, "合同": "contract", "明细": "detail",
                 "全部": "any", "所有": "any", "加工承揽合同（附明细表）": "contract",
                 "加工承揽合同（不附，全写在第一页）": "contract"}
_LAYOUT_SPLIT = re.compile(r"[、,，;；/／+＋\s]+")
#: 自己带着分隔符的叫法：拆之前先整个换成键（不然「（不附，全写在第一页）」被逗号切开，认不出）
_LAYOUT_PHRASES = tuple(sorted(((zh, k) for zh, k in _LAYOUT_WORDS.items() if _LAYOUT_SPLIT.search(zh)),
                               key=lambda kv: -len(kv[0])))


def _layout_items(value) -> list[str]:
    """一串版式（字符串或几个词）拆成词表里的键，同族归一、认中文叫法；认不得的原样留着（交给 `validate_keys` 说）。"""
    if value is None:
        return []
    if isinstance(value, (list, tuple, set, frozenset)):
        pieces = [str(v) for v in value]
    else:
        text = str(value)
        for zh, key in _LAYOUT_PHRASES:
            text = text.replace(zh, f",{key},")
        pieces = _LAYOUT_SPLIT.split(text)
    out: list[str] = []
    for piece in pieces:
        piece = piece.strip()
        if not piece:
            continue
        key = _LAYOUT_WORDS.get(piece, piece)
        key = LAYOUT_ALIAS.get(key, key)
        if key not in out:
            out.append(key)
    return out


def layout_set(value) -> frozenset | None:
    """这一条管得着哪几种版式。None = 都适用（`any`、空）；`forms` 展开成合同 / 订单 / 对账单。
    `value` 可以是 `page.layout` 那一串，也可以直接给一页（取它的 `layout`）。"""
    if hasattr(value, "layout") and not isinstance(value, str):
        value = getattr(value, "layout", "")
    items = _layout_items(value)
    if not items or "any" in items:
        return None
    got: set[str] = set()
    for key in items:
        if key == "forms":
            got.update(DOC_LAYOUTS)
        else:
            got.add(key)
    return frozenset(got)


def norm_layout(value) -> str:
    """归一成存的那种写法：`any` / `forms` / 一种 / 几种用逗号接（按 `PICK_LAYOUTS` 的次序，认不得的接在后面）。
    五种全勾照样是五种接成一串，不是 `any`（见 `PICK_LAYOUTS`）。"""
    items = _layout_items(value)
    if not items or "any" in items:
        return "any"
    if items == ["forms"]:
        return "forms"
    got = layout_set(items)
    if got is None:
        return "any"
    if got == frozenset(DOC_LAYOUTS):
        return "forms"
    order = [k for k in PICK_LAYOUTS if k in got] + sorted(k for k in got if k not in PICK_LAYOUTS)
    return ",".join(order)


def is_multi_layout(value) -> bool:
    """这一串老版本认不全（几种接在一起，又不正好是 forms）。"""
    return "," in norm_layout(value)


def legacy_layout(value) -> str:
    """老版本（只认一个值）该看到的那一个：都适用 → any；合同 / 订单 / 对账单都在 → forms（五种全勾也是它）；否则排在最前的那一种。
    **只会比勾的少、不会多**——老版本照它带得少一些，升级就齐了（见文件头）。"""
    norm = norm_layout(value)
    if "," not in norm:
        return norm
    got = layout_set(norm) or frozenset()
    if got >= frozenset(DOC_LAYOUTS):
        return "forms"
    return norm.split(",", 1)[0]


def is_config_rule(page) -> bool:
    """标题带「配置」的规则归产品名称那一步（`wording_pass.split_rules`；2026-10-19 起转合同时填表那一次不带它）。"""
    return "配置" in str(getattr(page, "title", "") or "")


def is_requirements_rule(page) -> bool:
    """标题带「加工要求」的规则归整理加工要求那一步（「合同上的加工要求在最右边一整栏」说的是表的样子，不算）。"""
    title = str(getattr(page, "title", "") or "")
    return "加工要求" in title and "最右边" not in title


def has_step_in(page, layout: str) -> bool:
    """这一条规则在这一种版式上有没有交给它的那一步（2026-11-05）。管合同的规则也管订货明细（用户「把所有适用于合同的
    规则都适用于大合同、订单、订货明细」），可订货明细那张表**没有加工要求那一段、也不改写产品名称**：合同那边归配置那一步、
    加工要求那一步的规则到了订货明细没地方去，交给整理表格的那一次反倒会被照着用——真跑订货明细组1，模型把整单的加工要求
    填进了每一行的「要求」（80 格）、把同一箱的第二行箱号空掉。只对**管着合同**的那几条这么判：订货明细自己的、图纸那一族、
    都适用的，照旧该带就带。"""
    if str(layout or "") != "detail":
        return True
    got = layout_set(page)
    if got is None or "contract" not in got:
        return True
    return not (is_config_rule(page) or is_requirements_rule(page))


def pick_layouts() -> list[tuple[str, str]]:
    """编辑器里能勾的版式 [(键, 名字)]：`PICK_LAYOUTS` 那五种，外加这家公司新建、没停用的出单格式（2026-12-03）。"""
    out = [(k, LAYOUT_ZH.get(k, k)) for k in PICK_LAYOUTS]
    try:
        from bll.formats import company_templates

        out += [(rec.key, rec.title) for rec in company_templates.new_formats()]
    except Exception:  # noqa: BLE001 - 读不到就只摆那五种
        pass
    return out


def _one_zh(key: str) -> str:
    if key in LAYOUT_ZH:
        return LAYOUT_ZH[key]
    if is_format_key(key):
        try:
            from bll.formats import company_templates

            return company_templates.display_name(key)
        except Exception:  # noqa: BLE001
            return key
    return key


def layout_zh(value) -> str:
    """给人看的叫法：都适用 / 各种单据 / 加工承揽合同、订单、订货明细；本厂新建的出单格式写它的名字。"""
    norm = norm_layout(value)
    if "," not in norm:
        return _one_zh(norm)
    return "、".join(_one_zh(k) for k in norm.split(","))

#: 阶段。`global` = 每个阶段都带（与 skill_entries 同一词）。
STAGES = ("global", *STAGE_ORDER)
STAGE_ZH = {"global": "全阶段", **STAGE_TITLES}

#: 页的类型：规矩 / 客户档案 / 案例 / 制度文档。
#: **「规矩」就是 AI 规则**（2026-09-30 用户：「我本意是想把 ai 规则做进 RAG 里面，这样就可以避免
#: ai 规则没读全的问题」「个人转换规则……不应该独立于 ai 规则存在」）：与另外三类同一张表、同一套
#: 按键挑选，区别有三——① 改它要「维护 AI 规则」权限（另外三类是「维护知识库」）；② 挑中的规则
#: **一条不裁**（另外三类按功能预算裁）；③ 在提示词里单独成段、标明「必须遵守」。
#: 「参考资料」（2026-09-30 用户「首先要录入所有国标文档和深加工工艺」）：国标、作业指导书这类**整份全文**，
#: 几万字一份——**永不按标签整页带进提示词**，只按问题检索、带出处取几段（`retrieve.py`）。
#: 改它与另外三类一样要「维护知识库」权限。
#: 「我的记忆」（2026-10-06 用户：「跨会话的个人长期记忆库很重要，主要作用于 ai 会话和用户在整理功能里面的意见管理」）：
#: 一个人自己的习惯与常用值，**只按人取、不进公司知识与规则的挑法、不进参考资料检索**（`bll/knowledge/memory.py`）。
#: 放在这张表里是因为它已在公司库上建好并授权、`owner` 本来就分人、本机快照让整理离线也能用——零 DDL。
#: 「规则样本」（2026-10-16「规则学习」第 ⑤ 件，`bll/rules/samples.py`）：一单的原件 + 员工开的单据，草稿规则试转时
#: 拿来回归。正文是一段 JSON（几个文件编号与版式），**不是给模型看的字**——同「我的记忆」，不进规则与公司知识的挑法、
#: 不进参考资料检索、不进知识库那两个页签（`assemble._keys_ok`、`retrieve.searchable`、`store.list_pages`）。
#: 「单据格式」（2026-11-29 用户：「从南玻信义等大公司来的单子很多都有自己的表达方式，从编号到长宽的表达到其他都会不一样。
#: 现在设想在知识库中单开一个类，专门存储大公司相关的格式，帮助整理和审单等功能做识别和核对」）：一页 = 一家公司的一种单据
#: 怎么认、哪一格是编号 / 尺寸 / 数量（**程序照着读表**，`bll/knowledge/doc_formats.py`、`bll/parsers/format_sheet.py`），
#: 外加一段给模型看的说明（代号对照这些）。原文对上了它的认法才带进提示词（`assemble`），不按标签整页带。只能是公司共享的。
#: 「单据」那一格恒填 `FORMAT_DOC_KIND`：1.24.0 及以前的客户端不认这个类型，靠那一格跳过整页带（同参考资料的办法）。
KINDS = ("rule", "profile", "case", "doc", "reference", "memory", "sample", "format")
KIND_ZH = {"rule": "规矩", "profile": "客户档案", "case": "案例", "doc": "制度文档",
           "reference": "参考资料", "memory": "用户记忆", "sample": "规则样本", "format": "单据格式"}
RULE_KIND = "rule"
MEMORY_KIND = "memory"
SAMPLE_KIND = "sample"
FORMAT_KIND = "format"
FORMAT_DOC_KIND = "单据格式"
#: 公司知识那几类（知识库「公司知识」页签列这些，「AI 规矩」页签列规矩）
KNOWLEDGE_KINDS = ("profile", "case", "doc", "reference", "format")


def is_rule(page) -> bool:
    return str(getattr(page, "kind", "") or "") == RULE_KIND


def is_hard_rule(page) -> bool:
    """程序规则（2026-10-12 用户：「如果有默认的部分，全部都变成硬规则，不予显示」）：随程序发的那几条 AI 规则
    （`config/prompt_knowledge_rules.md`，来源 shipped）。照旧按标签挑、一条不裁地发给模型，但**不摆在任何列表里、
    改不了、关不掉**；本厂的规则和它说法不一样时以本厂的为准（标了必守的除外，`assemble.RULES_HEAD_HARD`）。
    本厂在公司库里对它交过的改法（同 slug）照旧代替它（用户同日拍板「照旧代替默认那条」，`sources.merge`）。
    本机数据盘上的规则文件（来源 local）是这一家自己的，不算。"""
    return is_rule(page) and str(getattr(page, "source", "") or "") == "shipped"


def is_memory(page) -> bool:
    return str(getattr(page, "kind", "") or "") == MEMORY_KIND


def is_sample(page) -> bool:
    return str(getattr(page, "kind", "") or "") == SAMPLE_KIND


def is_doc_format(page) -> bool:
    """这一页是不是「单据格式」（一家公司的一种单据怎么读，2026-11-29）。判据只此一处。"""
    return str(getattr(page, "kind", "") or "") == FORMAT_KIND


#: 参考资料页「单据」那一格的两个值（2026-09-30 起恒填前一个，`doc_import` 原先自己定义，挪到这里）。
#: 老客户端判「单据」是「这一次认出的单据种类里有它才带」，从来没有哪种单据叫这两个名字，于是老机器上都自然跳过整页带。
REFERENCE_DOC_KIND = "参考资料"
#: 「行业通识」（2026-10-26 用户：「要给国标的文档打标签，要和公司内容分开管理，这属于行业通识」）：国标这类全行业都认的
#: 资料。它**仍是参考资料**（只按问题检索、永不按标签整页带），标签打在「单据」那一格。不另起一个类型：1.8.0 及以前的
#: 客户端照旧把它当参考资料用（对话检索、收件箱对国标都不变），所以给库里已有的国标打标签不用等各机升级；新版本按这一格
#: 把它摆进「行业通识」页签、收件箱「客户标准对国标」只拿这一类比（`bll/inbox/standards.reference_pages`）。
#: 各厂自己导原文（用户拍板「各厂库里单独一类」，GB/T 有版权，不随包、不由我们下发）。
INDUSTRY_DOC_KIND = "行业通识"
REFERENCE = "reference"
#: 标题开头像一份标准的编号（国标、行业标准、团体标准、地方标准、常见的国外标准）。**企业标准 Q/ 不算**——那是哪一家自己的。
#: 文件名里写不了「/」，「GB-T 15763.2」「GBT15763.2」「GB_T 11944」这几种写法也认
_STANDARD_CODE_RE = re.compile(
    r"^\s*(?:(?:GB|JC|JGJ|JG|DB\d{0,6})(?:\s*[/_\-]?\s*[TZ])?|CECS|T\s*[/_\-]\s*[A-Z]{2,}"
    r"|ASTM\s*[A-Z]?|ISO|IEC|EN|ANSI|BS|DIN|JIS|AS\s*[/_\-]\s*NZS)\s*\d", re.I)


def is_industry(page) -> bool:
    """这一页是不是行业通识（参考资料 + 「单据」写着行业通识）。判据只此一处。"""
    return (str(getattr(page, "kind", "") or "") == REFERENCE
            and str(getattr(page, "doc_kind", "") or "").strip() == INDUSTRY_DOC_KIND)


def looks_like_standard(title) -> bool:
    """标题开头像不像一份标准的编号（「GB/T 11944-2025 中空玻璃」「JC/T 2071」「ASTM C1048」）。"""
    import unicodedata

    return bool(_STANDARD_CODE_RE.match(unicodedata.normalize("NFKC", str(title or ""))))


def tag_industry(page: Page) -> Page:
    """把一页摆成行业通识：参考资料、单据写行业通识、公司共享；适用 / 版式 / 阶段 / 客户 / 命中词 / 级别对它没有意义，
    归成缺省（对老客户端也一样：都适用 + 全阶段，靠「单据」那一格跳过整页带）。**就地改并返回**。"""
    page.kind = REFERENCE
    page.doc_kind = INDUSTRY_DOC_KIND
    page.owner = ""
    page.feature, page.layout, page.stage = "any", "any", "global"
    page.customer, page.match_terms, page.priority = "", (), 2
    return page


def untag_industry(page: Page) -> Page:
    """放回公司知识：照旧是参考资料，「单据」写回参考资料。**就地改并返回**。"""
    page.doc_kind = REFERENCE_DOC_KIND
    return page


def auto_industry(page: Page) -> Page:
    """导入时顺手认一份标准：参考资料、标题开头像标准编号的，打上行业通识；标题像厂里自己的内控标准的，打上内控标准
    （`looks_like_internal`，2026-11-08）。别的不动。**就地改并返回**。"""
    if str(page.kind or "") == REFERENCE and not str(page.owner or ""):
        if looks_like_standard(page.title):
            tag_industry(page)
        elif looks_like_internal(page.title):
            tag_internal(page)
    return page


#: 「内控标准」（2026-11-08 用户：「（青县）内控质量标准是公司的内控标准，内勤在下单的时候需要AI检测客户加工要求，
#: 标注出与内控标准不同处」）：厂里自己的质量检验标准。它是**公司知识**（不是行业通识，留在「公司知识」页签），
#: 仍是参考资料（只按问题检索、永不按标签整页带），标签同行业通识那样打在「单据」那一格——1.13.0 及以前的客户端照旧把它
#: 当一份参考资料用（对话检索照常，装配靠「单据」那一格跳过整页带）。收件箱「客户加工要求对内控标准」只拿这一类比
#: （`bll/inbox/internal_std.reference_pages`）。只能是公司共享的。
INTERNAL_DOC_KIND = "内控标准"
#: 标题像不像一份内控标准：带「内控」又带「标准 / 规范」（「（青县）内控质量标准」「内控检验规范」）。只在导入时顺手认，
#: 认错了在「公司知识」页签右键「不再当内控标准」
_INTERNAL_TITLE_WORDS = ("标准", "规范")


def is_internal_standard(page) -> bool:
    """这一页是不是内控标准（参考资料 + 「单据」写着内控标准）。判据只此一处。"""
    return (str(getattr(page, "kind", "") or "") == REFERENCE
            and str(getattr(page, "doc_kind", "") or "").strip() == INTERNAL_DOC_KIND)


def looks_like_internal(title) -> bool:
    import unicodedata

    text = unicodedata.normalize("NFKC", str(title or ""))
    return "内控" in text and any(w in text for w in _INTERNAL_TITLE_WORDS)


def tag_internal(page: Page) -> Page:
    """把一页摆成内控标准：参考资料、单据写内控标准、公司共享，适用 / 版式 / 阶段 / 客户 / 命中词 / 级别归成缺省
    （同 `tag_industry`）。**就地改并返回**。"""
    tag_industry(page)
    page.doc_kind = INTERNAL_DOC_KIND
    return page


def untag_internal(page: Page) -> Page:
    """不再当内控标准：照旧是参考资料，「单据」写回参考资料。**就地改并返回**。"""
    page.doc_kind = REFERENCE_DOC_KIND
    return page


def kind_zh(page) -> str:
    """「类型」那一格给人看的叫法：行业通识、内控标准单说，别的照 `KIND_ZH`。"""
    if is_industry(page):
        return INDUSTRY_DOC_KIND
    if is_internal_standard(page):
        return INTERNAL_DOC_KIND
    kind = str(getattr(page, "kind", "") or "")
    return KIND_ZH.get(kind, kind)


def first_line(text) -> str:
    """正文第一个非空行（去首尾空白）。"""
    for line in str(text or "").splitlines():
        if line.strip():
            return line.strip()
    return ""


def is_inbox_rule(page) -> bool:
    """这一页是不是收件规则：类型是规矩，并且「适用」是收件核对、或正文首行是「收件规则」、
    或命中词里带着那个记号（三样任一，见 `INBOX_*` 上面那段）。**只做字串判断**，不 import `bll.inbox`
    ——装配、冲突、界面都要调它，不能让知识层反过来依赖收件箱。"""
    if not is_rule(page):
        return False
    if str(getattr(page, "feature", "") or "") == INBOX_FEATURE:
        return True
    if first_line(getattr(page, "body", "")).startswith(INBOX_MARK):
        return True
    return INBOX_SENTINEL in tuple(getattr(page, "match_terms", ()) or ())


def is_inbox_page(page) -> bool:
    """只给收件核对用的页：收件规则（`is_inbox_rule`），或「适用」写着收件核对的任何一页（2026-10-04）。

    这一种**永远不进提示词**（`assemble._visible`）、知识文件里写了也不接（`pagefile.parse`，只认公司库里的）、
    AI 查冲突那一批里没有它（`conflicts.ai_batch`）——几处判据只此一处。
    与 `bll.inbox.policy.looks_inbox` 的分别：那一道是**写入口**的闸，任何一样记号都算、不看类型（带着记号的页
    只能是一条句式对的收件规则）；这里认的是**已经在库里 / 文件里的这一页**是不是收件那一类——类型不是规矩、
    只是正文开头恰好写着「收件规则」几个字的知识页不算，它是知识，照常能用（静默丢掉一页公司知识比多带一页糟）。"""
    return is_inbox_rule(page) or str(getattr(page, "feature", "") or "") == INBOX_FEATURE


def is_quote_page(page) -> bool:
    """标了用在报价上的公司知识页（2026-10-22）：「适用」是报价的，或「都适用 + 报价阶段」的——后一种是老版编辑器
    强转过的样子（见 `QUOTE_STAGE` 上面那段），也可能是人本来就这么标的，两种都算。规则、记忆、样本不算。
    判据只此一处：报价页「相关知识」、明言AI 报价工具都调它（`bll/quote/knowledge.pick`）。"""
    if str(getattr(page, "kind", "") or "") not in KNOWLEDGE_KINDS:
        return False
    feature = str(getattr(page, "feature", "") or "")
    if feature == QUOTE_FEATURE:
        return True
    return feature == "any" and str(getattr(page, "stage", "") or "") == QUOTE_STAGE

#: 状态三态（同话术库 / skill 的口径）：pending 不进提示词；hidden 只用来关掉一页随包的内容
#: ——随包文件在应用里删不了，这是「删除就是删除」唯一的例外。
STATUSES = ("pending", "confirmed", "hidden")
STATUS_ZH = {"pending": "待确认", "confirmed": "已确认", "hidden": "已关掉"}

#: 级别：3 = 必带（预算装不下也不裁）、2 = 应带、1 = 提示。词与 skill 的 must / should / hint 对上。
PRIORITIES = (3, 2, 1)
PRIORITY_ZH = {3: "必带", 2: "应带", 1: "提示"}
#: 规则（AI 规则）的级别换一套叫法：规则一条不裁，没有「带不带」，只有「守得多严」。
#: 3 = 必守（原文之后再复述一遍标题）、2 = 应当、1 = 提示。词与旧 skill 的 must / should / hint 对上。
RULE_PRIORITY_ZH = {3: "必守", 2: "应当", 1: "提示"}
PRIORITY_WORD = {"must": 3, "should": 2, "hint": 1, "必带": 3, "应带": 2, "提示": 1,
                 "必守": 3, "应当": 2, "铁律": 3}


def priority_zh(page) -> str:
    """这一条的级别怎么叫：规则用「必守 / 应当 / 提示」，知识页用「必带 / 应带 / 提示」。"""
    table = RULE_PRIORITY_ZH if is_rule(page) else PRIORITY_ZH
    try:
        return table.get(int(getattr(page, "priority", 2) or 2), "")
    except (TypeError, ValueError):
        return ""

#: 来源：随程序发的 md / 本机数据盘上的 md / 公司库。
#: 「本机文件」单列一档（2026-09-28 用户：「这个软件不只是给锦绣前程用的，注意写死的内容的边界」）：
#: `<data_root>/config/` 下的知识文件只在这一台机器上，别的公司、别的机器都没有。标成「随程序发」
#: 等于把只属于一家的东西说成人人都有，也会让人以为它随安装包走、丢不了。
SOURCES = ("shipped", "local", "db")
SOURCE_ZH = {"shipped": "随程序发", "local": "本机文件", "db": "公司库"}

_TERM_SPLIT = re.compile(r"[、,，;；\n]+")


def split_terms(text) -> tuple[str, ...]:
    """「青岛锦绣、青岛锦绣前程」→ ("青岛锦绣", "青岛锦绣前程")。去空、去重、保序。"""
    out: list[str] = []
    for piece in _TERM_SPLIT.split(str(text or "")):
        piece = piece.strip()
        if piece and piece not in out:
            out.append(piece)
    return tuple(out)


def join_terms(terms) -> str:
    return "、".join(t for t in (terms or ()) if str(t).strip())


def slugify(title: str) -> str:
    """标题 → slug：留汉字与字母数字，空白与标点换成 `-`。同 owner 下唯一由 store 保证。"""
    got = re.sub(r"[^\w一-鿿]+", "-", str(title or "").strip()).strip("-").lower()
    return got[:120] or "page"


@dataclass
class Page:
    """一页。`id` 是给记账用的稳定标识：`db:12` / `shipped:<文件>/<slug>` / `local:<文件>/<slug>`。"""

    slug: str
    title: str
    body: str
    id: str = ""
    feature: str = "any"
    layout: str = "any"
    stage: str = "global"
    doc_kind: str = ""
    #: 客户与命中词只对公司知识有用（客户档案按客户名挑）；**规则 2026-10-08 起一律空着**（`normalize`）
    customer: str = ""
    match_terms: tuple[str, ...] = ()
    #: 缺省是「制度文档」不是「规矩」：规矩就是 AI 规则、权限与挑法都不一样，要明写才算（2026-09-30）
    kind: str = "doc"
    priority: int = 2
    owner: str = ""                 # '' = 公司共享；登录名 = 个人
    status: str = "confirmed"
    source: str = "db"
    source_ref: str = ""
    heading_path: str = ""
    file_id: int | None = None
    updated_at: str = ""
    updated_by: str = ""
    db_id: int | None = None
    extra: dict = field(default_factory=dict)

    @property
    def chars(self) -> int:
        return len(self.title) + len(self.body)

    @property
    def label(self) -> str:
        return self.title or self.slug or "（无题）"


def validate_keys(page: Page) -> list[str]:
    """键合不合法。返回要说给人听的几句；空列表 = 合法。"""
    bad: list[str] = []
    # 2026-10-15：这两句后面原先接一句「为什么」（「人和模型都靠它认」「约束不了任何人」），删了（铁律 12 延伸）
    if not str(page.title or "").strip():
        bad.append("标题是空的")
    if not str(page.body or "").strip():
        bad.append("正文是空的")
    if page.feature not in FEATURES:
        bad.append(f"「适用」只能是 {'/'.join(FEATURES)}，收到的是「{page.feature}」")
    odd = [k for k in _layout_items(page.layout) if k not in LAYOUTS and not is_format_key(k)]
    if odd:
        bad.append(f"「版式」只能是 {'/'.join(LAYOUTS)}（几种用逗号接），收到的是「{page.layout}」")
    if page.stage not in STAGES:
        bad.append(f"「阶段」只能是 {'/'.join(STAGES)}，收到的是「{page.stage}」")
    if page.kind not in KINDS:
        bad.append(f"「类型」只能是 {'/'.join(KINDS)}，收到的是「{page.kind}」")
    if page.status not in STATUSES:
        bad.append(f"「状态」只能是 {'/'.join(STATUSES)}，收到的是「{page.status}」")
    if int(page.priority or 0) not in PRIORITIES:
        bad.append(f"「级别」只能是 3（必带）/ 2（应带）/ 1（提示），收到的是「{page.priority}」")
    if page.kind == MEMORY_KIND and not str(page.owner or "").strip():
        # owner 空 = 公司共享：一个人的记忆一旦存成公司共享，就跟着发给全公司每一个人的模型
        bad.append("「用户记忆」只能是某一个人的（没登录时记不了）")
    if is_industry(page) and str(page.owner or "").strip():
        bad.append(f"「{INDUSTRY_DOC_KIND}」只能是公司共享的")
    if is_internal_standard(page) and str(page.owner or "").strip():
        bad.append(f"「{INTERNAL_DOC_KIND}」只能是公司共享的")
    if page.feature == QUOTE_FEATURE and page.kind not in KNOWLEDGE_KINDS:
        # 规则标了报价，老版规则页签会把阶段改成全阶段、「适用」退回都适用，那就哪儿都带了（见 `QUOTE_STAGE` 上面那段）
        bad.append("「适用」是报价的只能是公司知识（"
                   + "、".join(KIND_ZH[k] for k in KNOWLEDGE_KINDS) + "）")
    if is_doc_format(page):
        # 单据格式（2026-11-29）：程序照着读表的那几行写错了就存不进去——存了不生效而一个字不说，比存不进去糟
        if str(page.owner or "").strip():
            bad.append(f"「{FORMAT_DOC_KIND}」只能是公司共享的")
        if str(page.body or "").strip():
            from bll.knowledge import doc_formats

            bad.extend(doc_formats.problems(page.body))
    return bad


def normalize(page: Page) -> Page:
    """把人填的东西归成词表里的值（同族版式、级别的英文词、去首尾空白）。**就地改并返回**。"""
    page.slug = str(page.slug or "").strip() or slugify(page.title)
    page.title = str(page.title or "").strip()
    page.body = str(page.body or "").strip()
    page.feature = (str(page.feature or "any").strip() or "any")
    if not [k for k in _layout_items(page.layout) if k not in LAYOUTS and not is_format_key(k)]:
        page.layout = norm_layout(page.layout)      # 认不得的不归一：留给 `validate_keys` 原样说出来
    page.stage = (str(page.stage or "global").strip() or "global")
    if page.feature == QUOTE_FEATURE:
        # 报价那一档：阶段钉成报价、版式定在都适用（版式只在转格式里看）。为什么钉阶段见 `QUOTE_STAGE` 上面那段
        page.stage = QUOTE_STAGE
        page.layout = "any"
    page.doc_kind = str(page.doc_kind or "").strip()
    page.customer = str(page.customer or "").strip()
    page.kind = (str(page.kind or "doc").strip() or "doc")
    page.status = (str(page.status or "confirmed").strip() or "confirmed")
    if isinstance(page.priority, str):
        word = page.priority.strip()
        page.priority = PRIORITY_WORD.get(word, int(word) if word.isdigit() else 2)
    page.priority = int(page.priority or 2)
    page.match_terms = tuple(page.match_terms or ())
    if page.kind == RULE_KIND:
        # 规则不再按客户挑（2026-10-08 用户：「客户和命中词这两栏也砍掉不要让用户填写，特别是客户这一栏，直接在规则里
        # 全局弃用」）：存什么都清掉，只留收件规则那个程序补的记号（老版装配靠它不把收件规则带进提示词）。
        # 写库（`store`）、读知识文件（`pagefile`）都过这里；装配那边另有一道（`assemble._customer_hit`）兜着老数据
        page.customer = ""
        page.match_terms = tuple(t for t in page.match_terms if t == INBOX_SENTINEL)
    if is_industry(page):
        # 行业通识（2026-10-26）：只按问题检索，适用 / 版式 / 阶段 / 客户 / 命中词 / 级别对它没有意义，归成缺省。
        # 归属不在这里改（个人页悄悄变成公司共享是越权），由 `validate_keys` 说出来
        owner = page.owner
        tag_industry(page)
        page.owner = owner
    if is_doc_format(page):
        # 单据格式（2026-11-29）：带不带只看原文对不对得上它自己写的认法（`assemble`），适用 / 版式 / 阶段 / 客户 / 命中词
        # 对它没有意义，归成缺省；「单据」那一格恒填这个词（老客户端靠它跳过整页带）。归属同上，不在这里改
        page.doc_kind = FORMAT_DOC_KIND
        page.feature, page.layout, page.stage = "any", "any", "global"
        page.customer, page.match_terms = "", ()
    return page
