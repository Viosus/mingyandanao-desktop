"""「转换规则」小窗上的字与那一行数（2026-10-27 网页版第 5 期，从 `activity/format_rules_window.py` 与
`activity/knowledge_pages_panel.py` 的小窗那一半挪过来）：电脑版小窗与网页版整理页「转换规则」同一份。

- `SCOPE_COLUMNS`：小窗那三列；
- `group_said(line)`：「哪一组」那一格（通用 / 各种单据 / 版式名 / 图纸 / 程序执行；已确认、这一次却不带的照实接一句）；
- `count_line(ctx)`：「下一次会带 N 条规则（M 字）」，照转格式那条路自己取页（文件 + 本机快照）算，程序规则不数；
  字数超过 `knowledge.yaml` 的 `rules.warn_chars` 回 over=True（只是一个数据事实，规则一条不裁）；
- `listing(ctx)`：网页版小窗那一张表（每一行的组、状态、标题、正文、带不带、归属）。
零 Qt；只在用到时 import 知识层。
"""
from __future__ import annotations

SCOPE_COLUMNS = ("哪一组", "状态", "标题")
OWNER_TABS = (("mine", "我自己"), ("shared", "公司共享"))


def group_said(line) -> str:
    """「哪一组」那一格：通用 / 各种单据 / 版式名 / 图纸；客户专用的写上原文提到哪几个词才带。
    已确认、这一次却不带的（被同名的「个人关掉」那一条盖住，2026-10-05 复核）后面照实接一句——
    「状态」那一格写着已确认，不说这一句就像会带。"""
    from bll.knowledge.assemble import RULE_GROUP_ZH
    from bll.knowledge.model import layout_zh

    page = line.page
    if line.group == "program":
        # 程序执行的规则（2026-10-09）：不发给模型，「带不带」说的是这一次程序照不照它做
        said = RULE_GROUP_ZH["program"]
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
