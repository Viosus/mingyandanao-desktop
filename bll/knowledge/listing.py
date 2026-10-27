"""知识库「AI 规矩」「公司知识」两个页签的列表怎么列（2026-10-26 网页版第 1 期从 `activity/knowledge_pages_panel.py` 挪来）。

为什么挪：网页版的知识库要列**同一张表**——哪几条归哪个页签、按「用在哪」怎么筛、文件里的条目与库里的条目怎么合、
每一格摆什么、空着时那一句——而网页版服务端在 Linux 上没有 Qt，import 不了那个面板。两边各写一份迟早对不上
（同 `bll/widgets/folder_text.py` 那一笔），所以收进这里，电脑版的面板转调，判据一个字没改。

纯 Python、零 Qt；读文件与读库由调用方做（`sources.load_shipped`、`store.list_pages`），这里只筛、合、排字。
"""

from __future__ import annotations

NO_PAGES = "没有公司知识页。"
NO_RULES = "没有 AI 规则。"
NO_INDUSTRY = "没有行业通识的资料。"


#: 三个筛子的「全部」那一项与归属那两项（名字）
ALL_STATUS = "全部状态"
ALL_FEATURES = "全部功能"
OWNER_CHOICES = (("全部归属", ""), ("公司共享", "shared"), ("我自己", "mine"))


def status_choices() -> list[tuple[str, str]]:
    """状态筛子的几项 (键, 中文)，不含「全部状态」。"""
    from bll.knowledge.model import STATUS_ZH

    return list(STATUS_ZH.items())


def feature_choices(rules: bool) -> list[tuple[str, str]]:
    """「用在哪」筛子的几项 (键, 中文)，不含「全部功能」：「都适用」不单列；「收件核对」只在「AI 规矩」页签
    （收件规则只能是规矩）；「报价」只在「公司知识」页签（规则不许标报价，2026-10-22）。"""
    from bll.knowledge.model import FEATURE_ZH, INBOX_FEATURE, QUOTE_FEATURE

    return [(k, zh) for k, zh in FEATURE_ZH.items()
            if k != "any" and (rules or k != INBOX_FEATURE) and not (rules and k == QUOTE_FEATURE)]


def columns(rules: bool, *, industry: bool = False) -> list[str]:
    """表头：「提议人」= 谁交的 / 谁最后改的（2026-09-30）；「冲突」只在「AI 规矩」页签。
    「行业通识」（2026-10-26）只按问题检索，适用 / 版式 / 阶段 / 客户 / 类型 / 级别对它都没有意义，不摆。"""
    if industry and not rules:
        return ["编号", "状态", "来源", "提议人", "标题"]
    return (["编号", "适用", "版式", "阶段"] + ([] if rules else ["客户", "类型"])
            + ["级别", "状态"] + (["冲突"] if rules else []) + ["来源", "提议人", "标题"])


def belongs(page, rules: bool, *, industry: bool = False) -> bool:
    """这一条属于哪个页签：规矩归「AI 规矩」；行业通识（国标这类，`model.is_industry`）归「行业通识」；
    另外的归「公司知识」（2026-10-26 用户：「要和公司内容分开管理」）。"""
    from bll.knowledge.model import is_industry, is_rule

    if rules:
        return is_rule(page)
    return not is_rule(page) and is_industry(page) == bool(industry)


def feature_hit(page, feature: str) -> bool:
    """按「用在哪」筛（2026-10-04）：「全部功能」都列；「收件核对」**只列收件规则**（严格相等：被老版编辑器强转成「都适用」的
    也认正文首行）；选别的功能时**不列收件规则**，其余照旧「等于所选或都适用」。"""
    from bll.knowledge.model import INBOX_FEATURE, is_inbox_page

    if not feature:
        return True
    if feature == INBOX_FEATURE:
        return is_inbox_page(page)
    return not is_inbox_page(page) and page.feature in (feature, "any")


def keyword_hit(page, keyword: str) -> bool:
    return not keyword or keyword in (page.title + page.body + page.customer + "、".join(page.match_terms))


def filter_file_rows(pages, *, rules: bool, status: str = "", feature: str = "", keyword: str = "",
                     industry: bool = False) -> list:
    """文件里的条目（随程序发的 / 本机文件）按页签、状态、用在哪、关键词筛。程序规则由调用方先拿掉。"""
    return [p for p in pages
            if belongs(p, rules, industry=industry) and (not status or p.status == status)
            and feature_hit(p, feature) and keyword_hit(p, keyword)]


def merge(file_rows, db_rows) -> list:
    """库里已确认 / 已关掉的条目按 (owner, slug) 盖掉同名的文件里的——显示上也一样（装配时就是这样合的）。
    **待确认的不盖**（2026-10-04）：它还没生效，文件里那一条一直在生效；藏掉它，审核的人就看不到这一条会顶掉谁。"""
    keys = {(p.owner, p.slug) for p in db_rows if p.status in ("confirmed", "hidden")}
    return [p for p in file_rows if (p.owner, p.slug) not in keys] + list(db_rows)


def owner_rows(rows, owner: str, want: str) -> list:
    """「归属」那个筛子（只在规则那边有）：公司共享 = 归属空着；我自己 = 归属是现在登录的这个人；空 = 都列。"""
    if not want:
        return list(rows)
    return [p for p in rows if (not p.owner if want == "shared" else bool(owner) and p.owner == owner)]


def inbox_sentence(page, plex=None) -> str:
    """收件那一类的行最后一格摆大白话（2026-10-18，`bll/inbox/plain.explain`），读不出照旧摆标题。"""
    try:
        from bll.inbox import plain

        return plain.explain(page, plex=plex) or page.title
    except Exception:  # noqa: BLE001 - 解释不出只是这一格退回标题
        return page.title


def row_values(page, rules: bool, *, conflict: str = "", sentence: str | None = None,
               industry: bool = False) -> list[str]:
    """一行的格子（与 `columns(rules, industry=…)` 一一对应）。收件规则：「级别」空着，最后一格是 `sentence`（调用方给大白话）；
    `conflict` 是「冲突」那一格（只在规则那边，体检的结果由调用方给）。"""
    from bll.knowledge.model import (FEATURE_ZH, SOURCE_ZH, STAGE_ZH, STATUS_ZH, is_inbox_rule, kind_zh,
                                     layout_zh, priority_zh)

    if industry and not rules:
        return [str(v) for v in (page.db_id if page.db_id is not None else "",
                                 STATUS_ZH.get(page.status, page.status), SOURCE_ZH.get(page.source, page.source),
                                 page.updated_by if page.db_id is not None else "", page.title)]
    inbox = is_inbox_rule(page)
    values = [page.db_id if page.db_id is not None else "",
              FEATURE_ZH.get(page.feature, page.feature), layout_zh(page.layout),
              STAGE_ZH.get(page.stage, page.stage)]
    if not rules:
        values += [page.customer, kind_zh(page)]
    values += ["" if inbox else (priority_zh(page) or str(page.priority)), STATUS_ZH.get(page.status, page.status)]
    if rules:
        values.append(conflict)
    values += [SOURCE_ZH.get(page.source, page.source),
               page.updated_by if page.db_id is not None else "",
               (sentence if sentence is not None else page.title) if inbox else page.title]
    return [str(v) for v in values]


def empty_fact(keyword: str, status_zh: str, *, rules: bool = False, industry: bool = False) -> str:
    """列表空着时那一句事实：没带筛选才说「没有…」，带了就照筛选条件说。"""
    unit = "条" if rules else "页"
    if keyword and status_zh:
        return f"没有匹配「{keyword}」、{status_zh}的{unit}。"
    if keyword:
        return f"没有匹配「{keyword}」的{unit}。"
    if status_zh:
        return f"没有{status_zh}的{unit}。"
    return NO_RULES if rules else (NO_INDUSTRY if industry else NO_PAGES)
