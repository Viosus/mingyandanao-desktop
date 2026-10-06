"""`prompt_knowledge_*.md` 的解析与重建；导出 / 导入的文件格式也是它。

一份文件 = 文件头（第一个 `##` 之前，写给改文件的人看，**不发给模型**）+ 若干页。
一页长这样（标签行紧跟标题行，顺序随意，都可省；省了按缺省）::

    ## qingdao-jinxiu 青岛锦绣前程：需方怎么认
    - 适用：转格式
    - 版式：合同
    - 类型：客户档案
    - 客户：青岛锦绣前程节能玻璃有限公司
    - 命中词：青岛锦绣、锦绣前程节能
    - 级别：应带
    正文……（到下一个 `##` 为止）

标签接中文也接英文键（`适用：format` 与 `适用：转格式` 一样），词表只此一份在 `model.py`。
认不出的标签当正文；键不合法的页整页跳过并点名（`problems`），不让一页坏键把整份文件作废。

**收件规则只认公司库里的**（2026-10-04，`model.is_inbox_page`）：随程序发的、本机数据盘上的文件里写着
「适用：收件核对」的页（或正文首行是「收件规则」的规矩）一律不接，并点名原因——文件里的页缺省就是已确认，
接了就等于不经审核；而收件规则只在公司库里才被程序拿来判缺（`bll/inbox/policy.load`），摆在列表上像在生效
其实没有，更糟。导入别人给的那一份（`parse_export`，来源是公司库）照收，交给 `store` 写入口那道闸核。

导出给别人的文件后缀 `.erpfkb.md`：开头一行 HTML 注释写来历（同 `rules_store.export_text`），
正文就是上面这种格式——别人当 md 打开也读得懂。

**旧的转换规则文件只认出来、一条都不收**（2026-10-05，`is_old_rules_file` / `OLD_RULES_SAID`）：旧规则的迁移与
导入预检那条链（D14）删了之后，旧规则窗导出的 `.erpfrules.md`、数据盘上那份 `prompt_doc_format.md` 与它的留底
要是从「所有文件」里硬挑进来，会被这里当成知识文件读——每个 `## common` 这类节成一页「制度文档」：「AI 规矩」
页签一条都不收、还说「到『公司知识』页签导入」（那边同样不该收，这句是假话），「公司知识」页签把它们收成待确认的页。
所以「从文件导入」先问这一句，认出来两个页签都只说一句事实、一条都不存。判据只认看得见的形状，不认内容像不像规矩。
已知认不出的一种（2026-10-05 复核记下，有意不放宽）：改了名、去掉了来历行、**又**手加过一节自己起名的旧规则文件
——删掉的迁移那份判据是「有一节是旧节名就算」，这里要「每一节都是旧节名、一行标签都没有」。放宽成「有一节就算」
会把手写的、恰好有一节叫 `## contract` 的知识文件也拒掉；漏掉的这种在「公司知识」页签收成几页待确认的制度文档，
审核的人删掉即可。GBK 存的旧文件照样认得：名字与节名都是 ASCII，按 UTF-8 读坏的只是正文。
"""

from __future__ import annotations

import re

from bll.knowledge.model import (
    FEATURE_ZH,
    KIND_ZH,
    LAYOUT_ZH,
    PRIORITY_WORD,
    PRIORITY_ZH,
    STAGE_ZH,
    STATUS_ZH,
    Page,
    is_inbox_page,
    join_terms,
    normalize,
    priority_zh,
    split_terms,
    validate_keys,
)

EXPORT_SUFFIX = ".erpfkb.md"
_EXPORT_HEAD_RE = re.compile(r"^<!--\s*erpf-knowledge\s*[:：]\s*(.*?)\s*-->\s*$")

#: 一节的开头：`## <slug> <标题>`。判据只此一处（2026-10-05：原先说「同 rules_doc / ai_form 的口径」，
#: 那两处随旧的转换规则与它的迁移都删了）
_SECTION_RE = re.compile(r"^##\s+(\S+)\s*(.*)$")
#: 标签行：`- 适用：format`。中文冒号与英文冒号都认
_META_RE = re.compile(r"^-\s*(适用|版式|阶段|单据|客户|命中词|级别|类型|状态|来源)\s*[：:]\s*(.*)$")

_LABEL_FIELD = {"适用": "feature", "版式": "layout", "阶段": "stage", "单据": "doc_kind",
                "客户": "customer", "命中词": "match_terms", "级别": "priority",
                "类型": "kind", "状态": "status", "来源": "source_ref"}
_FIELD_LABEL = {v: k for k, v in _LABEL_FIELD.items()}

#: 旧的转换规则文件（2026-10-05，文件头末段）：认出来时「从文件导入」两个页签说的那一句（事实，不接下一步，铁律 12）
OLD_RULES_SAID = "这份是旧的转换规则文件，这里不收，一条都没存。"
#: 旧规则窗导出的文件名后缀、它开头那一行来历（`<!-- erpf-rules {…} -->`）
_OLD_RULES_SUFFIX = ".erpfrules.md"
_OLD_RULES_HEAD_RE = re.compile(r"^<!--\s*erpf-rules\b")
#: 数据盘上那份旧文件的名字（留底是 `prompt_doc_format.md.<日期>-….bak`，所以按开头认）
_OLD_RULES_NAME = "prompt_doc_format.md"
#: 旧文件里那几节的名字：common + 各版式。改了名的那份原样按它认——每一节都是这几个名字、而且一行标签都没有
#: （本程序导出的知识文件每页都带「- 适用：」；知识页的 slug 也不会恰好全是这几个词）
_OLD_RULES_SECTIONS = frozenset({"common", "contract", "order", "statement", "detail", "drawing"})


def is_old_rules_file(name: str, text: str) -> bool:
    """这份是不是旧的转换规则（2026-10-05，文件头末段）。认得三种：名字以 `.erpfrules.md` 结尾或开头一行是
    `<!-- erpf-rules`（旧规则窗导出的）、名字以 `prompt_doc_format.md` 开头（数据盘上那份与它的留底）、
    改了名的那份原样（每一节都是 `## common` / `## contract` 这类旧节名、整份一行标签都没有）。
    带「erpf-knowledge」来历行的是知识文件，不算。永不抛。"""
    try:
        low = str(name or "").strip().lower()
        if low.endswith(_OLD_RULES_SUFFIX) or low.startswith(_OLD_RULES_NAME):
            return True
        lines = str(text or "").lstrip("﻿").replace("\r\n", "\n").split("\n")
        first = next((ln.strip() for ln in lines if ln.strip()), "")
        if _OLD_RULES_HEAD_RE.match(first):
            return True
        if _EXPORT_HEAD_RE.match(first):
            return False
        slugs = [got.group(1).lower() for got in map(_SECTION_RE.match, lines) if got]
        return bool(slugs) and all(s in _OLD_RULES_SECTIONS for s in slugs) \
            and not any(_META_RE.match(ln.strip()) for ln in lines)
    except Exception:  # noqa: BLE001 - 认不出就当不是
        return False

#: 中文值 → 键（英文键原样也认）
_FEATURE_WORDS = {**{zh: k for k, zh in FEATURE_ZH.items()}, "全部": "any", "所有": "any"}
_LAYOUT_WORDS = {**{zh: k for k, zh in LAYOUT_ZH.items()}, "合同": "contract", "明细": "detail",
                 "全部": "any"}
_STAGE_WORDS = {zh: k for k, zh in STAGE_ZH.items()}
_KIND_WORDS = {zh: k for k, zh in KIND_ZH.items()}
_STATUS_WORDS = {zh: k for k, zh in STATUS_ZH.items()}


def _word(value: str, words: dict) -> str:
    value = str(value or "").strip()
    return words.get(value, value)


def _apply_meta(page: Page, label: str, value: str) -> None:
    field = _LABEL_FIELD[label]
    value = str(value or "").strip()
    if field == "feature":
        page.feature = _word(value, _FEATURE_WORDS)
    elif field == "layout":
        page.layout = _word(value, _LAYOUT_WORDS)
    elif field == "stage":
        page.stage = _word(value, _STAGE_WORDS)
    elif field == "kind":
        page.kind = _word(value, _KIND_WORDS)
    elif field == "status":
        page.status = _word(value, _STATUS_WORDS)
    elif field == "match_terms":
        page.match_terms = split_terms(value)
    elif field == "priority":
        page.priority = PRIORITY_WORD.get(value, value)
    else:
        setattr(page, field, value)


def parse(text: str, *, source: str = "shipped", file_label: str = "",
          owner: str = "") -> tuple[list[Page], list[str]]:
    """整份 md → 页。返回 (合法的页, 要说给人听的问题)。永不抛。"""
    pages: list[Page] = []
    problems: list[str] = []
    lines = (text or "").replace("\r\n", "\n").split("\n")
    at = 0
    while at < len(lines) and not _SECTION_RE.match(lines[at]):
        at += 1                                   # 文件头，不发给模型
    while at < len(lines):
        got = _SECTION_RE.match(lines[at])
        slug, title = got.group(1), got.group(2).strip()
        at += 1
        page = Page(slug=slug, title=title or slug, body="", source=source, owner=owner)
        body: list[str] = []
        in_meta = True
        while at < len(lines) and not _SECTION_RE.match(lines[at]):
            line = lines[at]
            at += 1
            meta = _META_RE.match(line) if in_meta else None
            if meta:
                _apply_meta(page, meta.group(1), meta.group(2))
                continue
            if in_meta and not line.strip():
                continue                          # 标签与正文之间的空行
            in_meta = False
            body.append(line)
        page.body = "\n".join(body).strip()
        normalize(page)
        if not page.id:
            page.id = f"{source}:{file_label}/{page.slug}" if file_label else f"{source}:{page.slug}"
        bad = validate_keys(page)
        where = f"{file_label} " if file_label else ""
        if bad:
            problems.append(f"{where}## {slug}：" + "；".join(bad) + "——这一页没接进去")
            continue
        if source != "db" and is_inbox_page(page):
            # 文件头「收件规则只认公司库里的」
            problems.append(f"{where}## {slug}：收件核对的规则只认公司库里的，这一页没接进去")
            continue
        pages.append(page)
    return pages, problems


def _meta_lines(page: Page) -> list[str]:
    out = [f"- 适用：{FEATURE_ZH.get(page.feature, page.feature)}"]
    if page.layout and page.layout != "any":
        out.append(f"- 版式：{LAYOUT_ZH.get(page.layout, page.layout)}")
    if page.stage and page.stage != "global":
        out.append(f"- 阶段：{STAGE_ZH.get(page.stage, page.stage)}")
    if page.doc_kind:
        out.append(f"- 单据：{page.doc_kind}")
    if page.customer:
        out.append(f"- 客户：{page.customer}")
    if page.match_terms:
        out.append(f"- 命中词：{join_terms(page.match_terms)}")
    out.append(f"- 级别：{priority_zh(page) or PRIORITY_ZH.get(2)}")
    out.append(f"- 类型：{KIND_ZH.get(page.kind, page.kind)}")
    if page.status and page.status != "confirmed":
        out.append(f"- 状态：{STATUS_ZH.get(page.status, page.status)}")
    if page.source_ref:
        out.append(f"- 来源：{page.source_ref}")
    return out


def build(pages: list[Page], *, head: str = "") -> str:
    """页 → 一份 md（规范形态；标签一律写中文）。"""
    out: list[str] = []
    if head.strip():
        out.append(head.rstrip("\n"))
        out.append("")
    for page in pages:
        out.append(f"## {page.slug} {page.title}".rstrip())
        out.extend(_meta_lines(page))
        out.append(page.body.rstrip("\n"))
        out.append("")
    return "".join(line + "\n" for line in out)


def export_text(pages: list[Page], *, who: str = "") -> str:
    """导出给别人的那一份：开头一行注释写来历，正文是规范形态。"""
    from bll import clock

    origin = f"<!-- erpf-knowledge: 由 {who or '未登录'} 于 {clock.now_str()} 导出，共 {len(pages)} 页 -->"
    return origin + "\n\n" + build(pages)


def parse_export(text: str) -> tuple[list[Page], list[str], str]:
    """导入别人给的那一份。返回 (页, 问题, 来历那一行)。带 BOM 也认（记事本另存的）。"""
    text = (text or "").lstrip("﻿")
    origin = ""
    lines = text.replace("\r\n", "\n").split("\n")
    if lines and _EXPORT_HEAD_RE.match(lines[0].strip()):
        origin = _EXPORT_HEAD_RE.match(lines[0].strip()).group(1)
        text = "\n".join(lines[1:])
    pages, problems = parse(text, source="db", file_label="")
    return pages, problems, origin
