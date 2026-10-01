"""知识页的数据类与键的词表。

一页 = 一段给模型看的公司内容 + 几个**看得见的键**（适用哪个功能、哪种版式、哪个阶段、
哪种单据、哪家客户）。装配时只按这些键做等值匹配（`assemble.py`），没有打分、没有模型
——挑了哪几页人能复现，这是铁律 1 在这一层的形状。

键的词表只此一份；`pagefile.py`（md 里的中文标签）、`store.py`（库里的列）、界面上的下拉
都从这里取。加一个值只改这里。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from bll.workflow.stages import STAGE_ORDER, STAGE_TITLES

#: 适用的功能。`any` = 每个功能都带。
FEATURES = ("any", "chat", "format", "check", "scan")
FEATURE_ZH = {"any": "都适用", "chat": "对话", "format": "转格式", "check": "核对", "scan": "识图"}

#: 版式（只对转格式有意义）。`any` = 每种版式都带。
#: `forms` = **填厂里那几种单据时都带**（合同 / 订单 / 对账单 / 明细），整理成文、自定义表、
#: 图纸单独整理那几条路不带（2026-09-30 转换规则并进规则库：原先 `common` 那一节只在填单据时接，
#: 规则里讲的是 customer / requirements 这些单据上的格子，整理成文那份 JSON 里根本没有它们）。
LAYOUTS = ("any", "forms", "contract", "order", "statement", "detail", "drawing")
LAYOUT_ZH = {"any": "都适用", "forms": "各种单据", "contract": "加工承揽合同", "order": "订单",
             "statement": "对账单", "detail": "订货明细", "drawing": "图纸"}
#: 同族版式（转格式那边的版式 key → 这里的词）。只此一份。
LAYOUT_ALIAS = {"statement_plain": "statement", "contract_flat": "contract"}
#: `forms` 管得着的版式（归一之后的词）
DOC_LAYOUTS = ("contract", "order", "statement", "detail")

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
KINDS = ("rule", "profile", "case", "doc", "reference")
KIND_ZH = {"rule": "规矩", "profile": "客户档案", "case": "案例", "doc": "制度文档",
           "reference": "参考资料"}
RULE_KIND = "rule"
#: 公司知识那几类（知识库「公司知识」页签列这些，「AI 规矩」页签列规矩）
KNOWLEDGE_KINDS = ("profile", "case", "doc", "reference")


def is_rule(page) -> bool:
    return str(getattr(page, "kind", "") or "") == RULE_KIND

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
    if not str(page.title or "").strip():
        bad.append("标题是空的——一页得有个标题，人和模型都靠它认")
    if not str(page.body or "").strip():
        bad.append("正文是空的——没有内容的页约束不了任何人")
    if page.feature not in FEATURES:
        bad.append(f"「适用」只能是 {'/'.join(FEATURES)}，收到的是「{page.feature}」")
    layout = LAYOUT_ALIAS.get(page.layout, page.layout)
    if layout not in LAYOUTS:
        bad.append(f"「版式」只能是 {'/'.join(LAYOUTS)}，收到的是「{page.layout}」")
    if page.stage not in STAGES:
        bad.append(f"「阶段」只能是 {'/'.join(STAGES)}，收到的是「{page.stage}」")
    if page.kind not in KINDS:
        bad.append(f"「类型」只能是 {'/'.join(KINDS)}，收到的是「{page.kind}」")
    if page.status not in STATUSES:
        bad.append(f"「状态」只能是 {'/'.join(STATUSES)}，收到的是「{page.status}」")
    if int(page.priority or 0) not in PRIORITIES:
        bad.append(f"「级别」只能是 3（必带）/ 2（应带）/ 1（提示），收到的是「{page.priority}」")
    return bad


def normalize(page: Page) -> Page:
    """把人填的东西归成词表里的值（同族版式、级别的英文词、去首尾空白）。**就地改并返回**。"""
    page.slug = str(page.slug or "").strip() or slugify(page.title)
    page.title = str(page.title or "").strip()
    page.body = str(page.body or "").strip()
    page.feature = (str(page.feature or "any").strip() or "any")
    layout = (str(page.layout or "any").strip() or "any")
    page.layout = LAYOUT_ALIAS.get(layout, layout)
    page.stage = (str(page.stage or "global").strip() or "global")
    page.doc_kind = str(page.doc_kind or "").strip()
    page.customer = str(page.customer or "").strip()
    page.kind = (str(page.kind or "doc").strip() or "doc")
    page.status = (str(page.status or "confirmed").strip() or "confirmed")
    if isinstance(page.priority, str):
        word = page.priority.strip()
        page.priority = PRIORITY_WORD.get(word, int(word) if word.isdigit() else 2)
    page.priority = int(page.priority or 2)
    page.match_terms = tuple(page.match_terms or ())
    return page
