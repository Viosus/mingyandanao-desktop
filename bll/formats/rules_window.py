"""「转换规则」小窗上的字与那一行数（2026-10-27 网页版第 5 期，从 `activity/format_rules_window.py` 与
`activity/knowledge_pages_panel.py` 的小窗那一半挪过来）：电脑版小窗与网页版整理页「转换规则」同一份。

- `SCOPE_COLUMNS`：小窗那三列；
- `group_said(line)`：「哪一组」那一格（通用 / 各种单据 / 版式名 / 图纸 / 程序执行；已确认、这一次却不带的照实接一句）；
- `count_line(ctx)`：「下一次会带 N 条规则（M 字）」，照转格式那条路自己取页（文件 + 本机快照）算，程序规则不数；
  字数超过 `knowledge.yaml` 的 `rules.warn_chars` 回 over=True（只是一个数据事实，规则一条不裁）；
- `listing(ctx)`：只看那一张表（文件 + 本机快照，每一行的组、状态、标题、正文、带不带、归属）。

**在小窗里维护**（2026-11-01 网页版跟上电脑版 2026-10-12 / 10-15 / 10-17 那三段，从 `activity/knowledge_pages_panel.py`
给了 `scope` 的那几处挪过来；电脑版面板改调这里，网页版 `web/server/routers/format.py` 的 `format/rules` / `format/rules/save` 同一份）：
- 列哪几条（`gather` → `scope_rows`，生效的那几条照装配合页的那个函数算、不生效的接在后面、按组摆）、连不上公司库时摆本机快照
  （`offline_rows`，只能看）；按「公司共享 / 我自己」那一栏筛（`tab_lines`）、打开时先摆哪一栏（`first_tab`：登录了先摆我自己）；
- 能不能新加（`can_add`）、眼前这一条能不能改（`editable`：程序执行的规则两栏都只能看）；
- 编辑区 → 一页（`page_for_window`：新的一条适用 = 这一条转换、版式缺省是这一条转换的那一种、在哪一栏归谁）、一格没改不存（`unchanged`）；
- 存（`store_window_page`：交给写入口 `maintain.store_page`——我自己的存了就生效，公司共享的交一份改法；有「审核确认」的当场生效、
  没有的待确认；存下的这一条不归这一条转换用就不当场确认，照实说一句）；那几句结果（`EMPTY_SAID` …）。
零 Qt；只在用到时 import 知识层。
"""
from __future__ import annotations

SCOPE_COLUMNS = ("哪一组", "状态", "标题")
#: 最上面那一排两栏（同电脑版那一对 SegmentedTabs，先公司共享后我自己）
OWNER_TABS = (("shared", "公司共享"), ("mine", "我自己"))
#: 小窗一眼至少看得到几条规则、正文至少摆得下几行（2026-10-12 用户「起码要一次能浏览六行规则和六行规则标题」）
SCOPE_ROWS = 6
SCOPE_BODY_LINES = 6

#: 这一栏一条都没有时那一句（事实）
EMPTY_SAID = {"mine": "没有我自己的规则。", "shared": "没有公司共享的规则。"}
#: 眼前这一条在小窗里改不了却硬存（界面上这时根本没有保存键）
CANT_EDIT_SAID = "这一条在这里改不了。"
#: 上一条还在存（存之前要问一次模型定阶段级别，几秒）
BUSY_SAID = "上一条还在存。"
#: 连不上公司库时那一句（摆的是本机快照里的规则，什么都改不了）
OFFLINE_SAID = "摆的是本机 {taken} 的规则副本，这里改不了。"
OFFLINE_NONE_SAID = "这台电脑上还没有公司库里规则的本机副本，只摆了文件里的，这里改不了。"


def unchanged_said(title: str) -> str:
    return f"「{title}」没有改动。"


def not_here_said(unconfirmed: bool) -> str:
    """存下的这一条「适用」「版式」改成了这一条转换碰不到的：存是存了、列表里不摆；审核人那里也不当场确认。"""
    return "这一条不归这一条转换用，列表里不摆它" + ("，也没有当场确认" if unconfirmed else "") + "。"


def group_said(line) -> str:
    """「哪一组」那一格：通用 / 各种单据 / 版式名 / 图纸；客户专用的写上原文提到哪几个词才带。
    已确认、这一次却不带的（被同名的「个人关掉」那一条盖住，2026-10-05 复核）后面照实接一句——
    「状态」那一格写着已确认，不说这一句就像会带。"""
    from bll.knowledge.assemble import RULE_GROUP_ZH
    from bll.knowledge.model import layout_zh

    page = line.page
    if line.group in ("program", "naming"):
        # 程序执行的规则（2026-10-09）：不发给模型，「带不带」说的是这一次程序照不照它做；
        # 起名的那一类（2026-11-14）单列「文件起名」
        said = RULE_GROUP_ZH[line.group]
        if page.status == "confirmed" and not line.executes:
            said += "（被你关掉了，这一次不做）"
        return said
    if line.group == "layout":
        said = layout_zh(page.layout)
    elif line.group == "customer":
        terms = [t for t in (page.customer, *page.match_terms) if str(t).strip()]
        return f"客户专用（原文提到「{'、'.join(terms)}」时才带）"
    else:
        said = RULE_GROUP_ZH.get(line.group, line.group)
    if page.status == "confirmed" and not line.carried:
        said += "（被你关掉了，这一次不带）"
    return said


def _pages(ctx) -> list:
    from bll.knowledge.sources import load_pages

    try:
        pages, _status = load_pages(None, owner=ctx.owner)
    except Exception:  # noqa: BLE001 - 取不到页就按空的数
        pages = []
    return pages


def count_line(ctx) -> tuple[str, bool]:
    """「下一次会带 N 条规则（M 字）」与超没超字数上限。客户专用的（已确认）另数，程序执行的规则另数。"""
    from bll.knowledge.assemble import program_rules_for, render_rules, rules_for
    from bll.knowledge.config import settings
    from bll.knowledge.model import is_hard_rule
    from bll.knowledge.sources import current_owner_name

    pages = _pages(ctx)
    lines = rules_for(ctx, pages)
    carried = [line.page for line in lines if line.carried and not is_hard_rule(line.page)]
    chars = len(render_rules(carried))
    k = sum(1 for line in lines if line.group == "customer" and line.page.status == "confirmed")
    owner = ctx.owner if ctx.owner is not None else current_owner_name()
    program = program_rules_for(pages, ctx, owner)
    said = f"下一次会带 {len(carried)} 条规则（{chars} 字）"
    if k:
        said += f"，客户专用 {k} 条"
    if program:
        said += f"，程序执行 {len(program)} 条"
    try:
        warn = int((settings().get("rules") or {}).get("warn_chars") or 0)
    except (TypeError, ValueError):
        warn = 0
    return said, bool(warn) and chars > warn


def listing(ctx) -> list[dict]:
    """这一条转换键对得上的每一条规则（程序规则不摆）：组、状态、标题、正文、这一次带不带、归属（mine / shared）。"""
    from bll.knowledge.assemble import rules_for
    from bll.knowledge.model import STATUS_ZH, is_hard_rule

    out = []
    for line in rules_for(ctx, _pages(ctx)):
        page = line.page
        if is_hard_rule(page):
            continue
        out.append({"group": group_said(line), "status": STATUS_ZH.get(page.status, page.status),
                    "title": str(page.title or ""), "body": str(page.body or ""), "carried": bool(line.carried),
                    "owner": "mine" if str(getattr(page, "owner", "") or "") else "shared"})
    return out


# ---------------------------------------------------------------- 在小窗里维护（2026-11-01，见文件头）

def first_tab(me: str) -> str:
    """打开时先摆哪一栏：登录了先摆「我自己」（2026-10-12 用户「点开转换规则以后先显示我自己的规则」），没登录摆公司共享
    （个人规则存不了）。"""
    return "mine" if str(me or "") else "shared"


def scope_layout(ctx) -> str:
    """新加一条时「版式」缺省勾哪一种：这一条转换的版式（同族的归一，合同不附明细也是合同；本厂新建的出单格式就是它自己）；
    没有就都适用。"""
    from bll.knowledge.model import LAYOUTS, family, is_format_key

    layout = ctx.layout if ctx is not None else ""
    if is_format_key(layout):
        return layout
    want = family(layout)
    return want if want in LAYOUTS else "any"


def file_rows() -> tuple[list, list]:
    """文件里的规则（随程序发的程序规则不摆：改不了、关不掉，2026-10-12 用户「全部都变成硬规则，不予显示」）与
    读文件时的问题。"""
    from bll.knowledge.listing import belongs
    from bll.knowledge.model import is_hard_rule
    from bll.knowledge.sources import load_shipped

    shipped, problems = load_shipped()
    return [p for p in shipped if not is_hard_rule(p) and belongs(p, True)], list(problems or [])


def offline_rows(owner: str) -> tuple[list, str]:
    """连不上公司库时小窗摆什么：本机快照里的规则（转格式读的就是这一份），只能看。返回 (行, 那一句事实)。"""
    from bll.knowledge import snapshot
    from bll.knowledge.listing import belongs

    pages, taken = snapshot.read()
    rows = [p for p in pages if belongs(p, True) and p.owner in ("", owner)]
    return rows, (OFFLINE_SAID.format(taken=taken) if taken else OFFLINE_NONE_SAID)


def scope_rows(ctx, files: list, db_rows: list, *, status: str = "", keyword: str = "") -> list:
    """小窗列哪几行（`assemble.RuleLine`）。`files` / `db_rows` 是**没按状态、关键词筛过**的全部规则。

    - 生效的那几条**就用装配合页的那个函数算**（`sources.merge`：库里已确认 / 已关掉的按编号盖住文件里同名的，
      个人关掉的连同名的公司那一条也关掉），交给 `assemble.rules_for` 挑——这一次带不带与装配是同一份结果；
      2026-10-05 复核：原先这里仿着 merge 自己写了一份，「个人关掉 + 同名公司已确认」时会把公司那条标成会带；
    - 不生效、但要摆出来看的接在后面、一律不带：库里待确认的、已关掉的、被自己关掉的公司那一条。
      文件里被库行盖住 / 关掉的那一条不另摆（同知识库那一页）；
    - 按组摆（通用 → 各种单据 → 这一种版式 → 图纸 → 客户专用），同一组里照装配的顺序；最后才按状态 / 关键词筛显示。"""
    from dataclasses import replace

    from bll.knowledge.assemble import RULE_GROUPS, rules_for
    from bll.knowledge.sources import merge

    live = sorted((p for p in db_rows if p.status in ("confirmed", "hidden")), key=lambda p: p.db_id or 0)
    effective = merge(list(files), live)
    in_effect = {id(p) for p in effective}
    rest = sorted((p for p in db_rows if id(p) not in in_effect), key=lambda p: p.db_id or 0)
    lines = [line if id(line.page) in in_effect else replace(line, carried=False, hits=(), executes=False)
             for line in rules_for(ctx, effective + rest)]
    rank = {g: i for i, g in enumerate(RULE_GROUPS)}
    lines.sort(key=lambda line: rank.get(line.group, len(rank)))
    if status or keyword:
        lines = [line for line in lines
                 if (not status or line.page.status == status)
                 and (not keyword or keyword in (line.page.title + line.page.body + line.page.customer
                                                 + "、".join(line.page.match_terms)))]
    return lines


def tab_lines(lines: list, owner: str, tab: str) -> list:
    """按「公司共享 / 我自己」那一栏筛（判据同知识库「归属」那个筛子，`listing.owner_rows`）。"""
    from bll.knowledge.listing import owner_rows

    keep = {id(p) for p in owner_rows([line.page for line in lines], owner, tab)}
    return [line for line in lines if id(line.page) in keep]


def gather(conn, ctx, owner: str) -> tuple[list, list, bool]:
    """(这一条转换的全部规则行（还没按栏筛）, 要说的几句, 是不是连不上公司库)。`conn` 是 None = 连不上：摆本机快照、只能看。"""
    files, problems = file_rows()
    said: list[str] = []
    if conn is None:
        db_rows, why = offline_rows(owner)
    else:
        from bll.rules import store

        db_rows, why = store.list_pages(conn, owner=owner, rules=True, limit=5000)
    if why:
        said.append(why)
    if problems:
        said.append("知识文件里有几条没接进去：" + "；".join(problems))
    return scope_rows(ctx, files, db_rows), said, conn is None


def can_add(*, tab: str, me: str, offline: bool) -> bool:
    """「新增一条」亮不亮：连得上公司库；在「我自己」那一栏要登录了（个人规则存不了），公司共享那一栏不要登录
    （单机模式没有登录这回事，2026-10-15）。"""
    return not offline and (bool(me) or tab != "mine")


def editable(row, *, tab: str, me: str, offline: bool) -> bool:
    """小窗里编辑区现在能不能改、能不能存（`row` = 摆着的那一条；None = 新的一条）。连得上公司库，并且
    - 「我自己」那一栏：登录了，摆着的是新的一条或自己的一条；
    - 「公司共享」那一栏：摆着的是新的一条（2026-10-15）或公司共享的一条（2026-10-17：原先已有的只能看）。改公司共享的一条
      是交一份改法，有「审核确认」的存了就生效、没有的存成待确认；确认、驳回、关掉、删除照旧在知识库「AI 规矩」页签做。
    两栏里程序执行的规则都只能看：标题与正文由程序按参数写，改了存的时候也会被程序写回去。"""
    if not can_add(tab=tab, me=me, offline=offline):
        return False
    if row is None:
        return True
    if (getattr(row, "extra", None) or {}).get("enforce") == "program":
        return False
    return row.owner == me if tab == "mine" else not row.owner


def page_for_window(ctx, row, *, edit_id: str = "", title: str, body: str, layout: str = "", tab: str, me: str):
    """小窗编辑区 → 要交给写入口的一页（拼法照 `maintain.page_from_fields`）。小窗里只改标题、正文、版式：
    新的一条适用 = 这一条转换的功能、版式缺省是这一条转换的那一种、在「我自己」那一栏归自己（不用审核、存了就生效）、
    在「公司共享」那一栏归公司；改已有的一条，别的几格照它原来的。"""
    from bll.knowledge import maintain

    if row is None:
        fields = {"title": title, "body": body, "feature": getattr(ctx, "feature", "") or "format",
                  "layout": layout or scope_layout(ctx), "stage": "global", "priority": 2,
                  "owner": me if tab == "mine" else ""}
    else:
        fields = {"title": title, "body": body, "feature": row.feature, "layout": layout or row.layout,
                  "stage": row.stage, "priority": int(row.priority or 2), "owner": row.owner or ""}
    page = maintain.page_from_fields(fields, edit_id=edit_id if row is not None else "", row=row, rules=True)
    if row is None:
        page.owner = me if tab == "mine" else ""
    return page


def unchanged(row, page) -> bool:
    """选中一条、一格没改就点保存：不另存（2026-10-05 复核——原先给随程序发的那一条另存一份冻结的副本，
    审核人那里还当场确认、永久盖住它，以后发版改了它的正文这家厂也拿不到）。"""
    from bll.knowledge.model import norm_layout

    return row is not None and (page.title.strip(), page.body.strip(), norm_layout(page.layout)) == \
        (row.title.strip(), row.body.strip(), norm_layout(row.layout))


def belongs(ctx, page) -> bool:
    """存下的这一条还归不归这一条转换用（「适用」「版式」改走了就不归），判据同装配（`assemble.rules_for`）。"""
    from bll.knowledge.assemble import rules_for

    return bool(rules_for(ctx, [page]))


def store_window_page(conn, ctx, page, edit_id: str, *, who: str, review: bool) -> tuple[bool, str]:
    """真正写库那一段（电脑版面板 `_store_page` 给了 `scope` 的那一半、网页版 `format/rules/save` 同一份）：
    交给写入口 `maintain.store_page`（我自己的存了就生效；公司共享的新加一条 / 交一份改法，替掉别人那份等审的改法要
    「维护 AI 规则」，同 `store.propose` 那道闸）；存成了、这一条还归这一条转换用、看的人有「审核确认」就当场确认
    （`maintain.confirm_now`，收件规则那道闸照拦）；不归的不当场确认、照实说一句；最后刷本机快照（没刷成说一句）。"""
    from bll.knowledge import maintain

    ok, said = maintain.store_page(conn, page, edit_id, rules=True, who=who)
    if not ok:
        return False, said
    here = belongs(ctx, page)
    if here and review and page.status != "confirmed":
        said = maintain.confirm_now(conn, page, said, rules=True, edit_id=edit_id, who=who)
    said = (said + " " + maintain.snapshot_said(conn)).strip()
    if not here:
        said += " " + not_here_said(review and page.status != "confirmed")
    return True, said.strip()


def row_json(line, *, tab: str, me: str, offline: bool) -> dict:
    """网页版小窗那一张表的一行：编号、组、状态、标题、正文、版式、这一次带不带、归属、能不能在这里改。"""
    from bll.knowledge.model import STATUS_ZH, norm_layout

    page = line.page
    return {"id": str(page.id or ""), "group": group_said(line), "status": STATUS_ZH.get(page.status, page.status),
            "title": str(page.title or ""), "body": str(page.body or ""), "layout": norm_layout(page.layout),
            "carried": bool(line.carried), "owner": "mine" if str(getattr(page, "owner", "") or "") else "shared",
            "program": (getattr(page, "extra", None) or {}).get("enforce") == "program",
            "editable": editable(page, tab=tab, me=me, offline=offline)}
