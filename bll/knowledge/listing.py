"""知识库「AI 规矩」「公司知识」两个页签的列表怎么列（2026-10-26 网页版第 1 期从 `activity/knowledge_pages_panel.py` 挪来）。

为什么挪：网页版的知识库要列**同一张表**——哪几条归哪个页签、按「用在哪」怎么筛、文件里的条目与库里的条目怎么合、
每一格摆什么、空着时那一句——而网页版服务端在 Linux 上没有 Qt，import 不了那个面板。两边各写一份迟早对不上
（同 `bll/widgets/folder_text.py` 那一笔），所以收进这里，电脑版的面板转调，判据一个字没改。

纯 Python、零 Qt；读文件与读库由调用方做（`sources.load_shipped`、`store.list_pages`），这里只筛、合、排字。

2026-11-08 知识库文件夹与标签（`bll/knowledge/classify.py`）：「公司知识」「行业通识」两个页签在「标题」前插一列「标签」
（公司知识 12 列、行业通识 6 列，「标题」仍是最后一列），这一格的字由调用方从 `Shelf.tags_of` 交进 `row_values(tags=)`；
文件里的条目按关键词筛时标签也算（`keyword_hit(tags=)`）；空着那一句多两种：「「工艺 / 钢化」里没有页。」「没有标签是「中空」的页。」。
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
    from bll import naming
    from bll.knowledge.model import FEATURE_ZH, INBOX_FEATURE, QUOTE_FEATURE

    out = [(k, zh) for k, zh in FEATURE_ZH.items()
           if k != "any" and (rules or k != INBOX_FEATURE) and not (rules and k == QUOTE_FEATURE)]
    if rules:
        # 「文件起名」（2026-11-14 用户「关于各种文件起名的规则可以单开一类」）：只在「AI 规矩」页签，选它只列起名的规则
        out.append((naming.FILTER_KEY, naming.CATEGORY_ZH))
        # 「读图纸」（2026-11-28，`bll/dwg/conventions`）：这家图纸的读法，同起名那一类单列
        from bll.dwg import conventions

        out.append((conventions.FILTER_KEY, conventions.CATEGORY_ZH))
        # 「绘图标准」（2026-12-02，`bll/dwg/draw/company`）：这家画图的标准，一家一条，同样单列
        from bll.dwg.draw import company

        out.append((company.FILTER_KEY, company.CATEGORY_ZH))
        # 「出单格式」（2026-12-03，`bll/formats/company_templates`）：这家公司自己的单据格式，一个格式一条，同样单列
        from bll.formats import company_templates

        out.append((company_templates.FILTER_KEY, company_templates.CATEGORY_ZH))
    return out


#: 「标签」那一列的名字（2026-11-08，只在「公司知识」「行业通识」两个页签）
TAGS_COLUMN = "标签"


def columns(rules: bool, *, industry: bool = False) -> list[str]:
    """表头：「提议人」= 谁交的 / 谁最后改的（2026-09-30）；「冲突」只在「AI 规矩」页签。
    「行业通识」（2026-10-26）只按问题检索，适用 / 版式 / 阶段 / 客户 / 类型 / 级别对它都没有意义，不摆。
    「标签」（2026-11-08）只在两个非规则页签，插在「标题」前面（「标题」仍是最后一列，两边按它撑满）。"""
    if industry and not rules:
        return ["编号", "状态", "来源", "提议人", TAGS_COLUMN, "标题"]
    return (["编号", "适用", "版式", "阶段"] + ([] if rules else ["客户", "类型"])
            + ["级别", "状态"] + (["冲突"] if rules else []) + ["来源", "提议人"]
            + ([] if rules else [TAGS_COLUMN]) + ["标题"])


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
    from bll import naming
    from bll.knowledge.model import INBOX_FEATURE, is_inbox_page

    if not feature:
        return True
    if feature == INBOX_FEATURE:
        return is_inbox_page(page)
    if feature == naming.FILTER_KEY:
        # 「文件起名」（2026-11-14）：只列起名的规则；选别的功能时不列它们（同收件规则，单开一类）
        return naming.is_naming_rule(page)
    from bll.dwg import conventions

    if feature == conventions.FILTER_KEY:
        # 「读图纸」（2026-11-28）：只列这家图纸的读法；选别的功能时不列它们
        return conventions.is_convention_rule(page)
    from bll.dwg.draw import company

    if feature == company.FILTER_KEY:
        # 「绘图标准」（2026-12-02）：只列这家的绘图标准；选别的功能时不列它
        return company.is_standard_rule(page)
    from bll.formats import company_templates

    if feature == company_templates.FILTER_KEY:
        # 「出单格式」（2026-12-03）：只列这家的出单格式；选别的功能时不列它们
        return company_templates.is_template_rule(page)
    return (not is_inbox_page(page) and not naming.is_naming_rule(page) and not conventions.is_convention_rule(page)
            and not company.is_standard_rule(page) and not company_templates.is_template_rule(page)
            and page.feature in (feature, "any"))


def keyword_hit(page, keyword: str, tags=()) -> bool:
    """关键词在标题、正文、客户、命中词里；给了这一页的标签（2026-11-08），标签里含着这几个字也算（不分大小写、开头的「#」不算）。"""
    if not keyword or keyword in (page.title + page.body + page.customer + "、".join(page.match_terms)):
        return True
    if tags:
        from bll.knowledge.classify import fold, norm_tag

        want = fold(norm_tag(keyword))
        return bool(want) and any(want in fold(t) for t in tags)
    return False


def filter_file_rows(pages, *, rules: bool, status: str = "", feature: str = "", keyword: str = "",
                     industry: bool = False, tags_of=None) -> list:
    """文件里的条目（随程序发的 / 本机文件）按页签、状态、用在哪、关键词筛。程序规则由调用方先拿掉。
    `tags_of(页) -> 标签`（2026-11-08，`Shelf.tags_of`）给了，关键词按标签命中的也留下。"""
    return [p for p in pages
            if belongs(p, rules, industry=industry) and (not status or p.status == status)
            and feature_hit(p, feature) and keyword_hit(p, keyword, tags_of(p) if tags_of is not None else ())]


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


def tags_text(tags) -> str:
    """「标签」那一格（数据）：几个标签用顿号接。"""
    return "、".join(str(t) for t in tags or () if str(t).strip())


def row_values(page, rules: bool, *, conflict: str = "", sentence: str | None = None,
               industry: bool = False, tags=()) -> list[str]:
    """一行的格子（与 `columns(rules, industry=…)` 一一对应）。收件规则：「级别」空着，最后一格是 `sentence`（调用方给大白话）；
    `conflict` 是「冲突」那一格（只在规则那边，体检的结果由调用方给）；`tags` 是「标签」那一格（只在两个非规则页签，
    调用方从 `classify.Shelf.tags_of` 取；两张表还没建时空着）。"""
    from bll.knowledge.model import (FEATURE_ZH, SOURCE_ZH, STAGE_ZH, STATUS_ZH, is_inbox_rule, kind_zh,
                                     layout_zh, priority_zh)

    if industry and not rules:
        return [str(v) for v in (page.db_id if page.db_id is not None else "",
                                 STATUS_ZH.get(page.status, page.status), SOURCE_ZH.get(page.source, page.source),
                                 page.updated_by if page.db_id is not None else "", tags_text(tags), page.title)]
    from bll import naming

    inbox = is_inbox_rule(page)
    # 起名的规则「适用」那一格写「文件起名」（2026-11-14，单开一类；存的是转格式）；图纸的读法写「读图纸」（2026-11-28）
    from bll.dwg import conventions

    from bll.dwg.draw import company
    from bll.formats import company_templates

    feature_zh = (naming.CATEGORY_ZH if naming.is_naming_rule(page)
                  else conventions.CATEGORY_ZH if conventions.is_convention_rule(page)
                  else company.CATEGORY_ZH if company.is_standard_rule(page)
                  else company_templates.CATEGORY_ZH if company_templates.is_template_rule(page)
                  else FEATURE_ZH.get(page.feature, page.feature))
    values = [page.db_id if page.db_id is not None else "",
              feature_zh, layout_zh(page.layout),
              STAGE_ZH.get(page.stage, page.stage)]
    if not rules:
        values += [page.customer, kind_zh(page)]
    values += ["" if inbox else (priority_zh(page) or str(page.priority)), STATUS_ZH.get(page.status, page.status)]
    if rules:
        values.append(conflict)
    values += [SOURCE_ZH.get(page.source, page.source),
               page.updated_by if page.db_id is not None else ""]
    if not rules:
        values.append(tags_text(tags))
    values.append((sentence if sentence is not None else page.title) if inbox else page.title)
    return [str(v) for v in values]


def empty_fact(keyword: str, status_zh: str, *, rules: bool = False, industry: bool = False,
               folder: str = "", tag: str = "") -> str:
    """列表空着时那一句事实：没带筛选才说「没有…」，带了就照筛选条件说。
    `folder`（树上选中的那一格，「工艺 / 钢化」「未分类」；「全部」不算筛选）与 `tag`（标签下拉选中的那一个）2026-11-08 加：
    「「工艺 / 钢化」里没有页。」「没有标签是「中空」的页。」「「工艺」里没有匹配「X」、标签是「中空」的页。」。"""
    unit = "条" if rules else "页"
    where = f"「{folder}」里" if folder else ""
    conds = ([f"匹配「{keyword}」"] if keyword else []) + ([status_zh] if status_zh else []) \
        + ([f"标签是「{tag}」"] if tag else [])
    if conds:
        return f"{where}没有{'、'.join(conds)}的{unit}。"
    if where:
        return f"{where}没有{unit}。"
    return NO_RULES if rules else (NO_INDUSTRY if industry else NO_PAGES)
