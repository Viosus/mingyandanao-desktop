"""知识库「AI 规矩」「公司知识」「行业通识」三个页签上人点的那几下（2026-10-27 网页版第 7 期从
`activity/knowledge_pages_panel.py` 挪过来，电脑版那个面板与网页版 `web/server/routers/knowledge_maintain.py` 同一份）。

存、确认、驳回、关掉、删除、放进 / 放回行业通识、历史版本与回滚、二选一、「不算缺冲突」、合并稿、从文件导入——写库的那一下
在 `bll/rules/store`（AI 规矩）与 `bll/knowledge/store`（公司知识、行业通识），权限的闸也在那两处（`bll/auth/caps.py`），
这里是「交给写入口之前怎么拼那一页、写完那一句怎么说」的那一半：两边说同一句话、拼同一页。
**改这几下的字或判据改这一份**，两边一起变。界面上的字只许是名字、数据、结果（铁律 12），不说 AI 怎么干的活（2026-10-15）。

调用方开库、交连接进来（电脑版 `DictActivity._open_db`，网页版 `web/server/db.open_conn`），用完自己关。
冲突那一列与那个框（规则体检 `bll/rules/audit` + 程序查的收件规则之间重复 / 说法相反）的拼字也在这里（`Hit` …）。

2026-11-08 知识库文件夹、标签与原件（`classify.py` / `originals.py`）：
- `save_labelled`：编辑小窗存一页，两边共用——内容与分类都没变说「没有改动」；只改了文件夹 / 标签只存分类（`classify.set_label`），
  **不退回待确认**（顺手修掉「原样再存一遍也退回待确认」）；内容变了照旧 `store_page` 再存分类；随程序发的页另存出一行库里的改法时，
  把当时显示的文件夹与标签写给新那一行。
- 「从文件导入」的 PDF / Word 登记原件、放进选中的文件夹，导入之前先走补原件的四条认法（`originals.match_existing`）——
  这就是界面里批量补原件的办法；`.erpfkb.md` 没有原件，分类照文件头那一行（`pagefile.parse_labels`），只给这一次真存进去的页设。
- 树上与行上那几项菜单、两句问句的名字只在这里（两边右键同一份）。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import NamedTuple

from bll import errtext

#: 文件里的条目按来源怎么称呼（与表里「来源」那一列同一份叫法：随程序发 / 本机文件）
FILE_SOURCE_SAID = {"shipped": "随程序发的", "local": "本机文件里的"}


def file_pages_said(pages, *, unit: str = "页") -> str:
    """几条**文件里的条目**按来源数一数：「随程序发的 2 页、本机文件里的 1 页」。

    文件里的条目有两种（2026-09-28 起分两档）：随程序发的（安装目录里）与本机文件（数据盘 config 下，
    只在这一台机器上）。两种都**在应用里删不了、只能关掉**，所以「删不了 / 本来就在生效」这类结果
    要对两种都成立，并照实说是哪一种（表里「来源」那一列写什么，这里就说什么）。
    认 `Page`，也认右键菜单交来的行 dict（带 "source"）。
    """
    from bll.knowledge.model import SOURCE_ZH

    counts: dict[str, int] = {}
    for p in pages:
        src = p.get("source") if isinstance(p, dict) else getattr(p, "source", "")
        src = str(src or "")
        counts[src] = counts.get(src, 0) + 1
    order = [s for s in FILE_SOURCE_SAID if s in counts] + [s for s in counts if s not in FILE_SOURCE_SAID]
    parts = []
    for src in order:
        head = FILE_SOURCE_SAID.get(src) or (f"{SOURCE_ZH.get(src, src)}的" if src else "文件里的")
        parts.append(f"{head} {counts[src]} {unit}")
    return "、".join(parts)


def owner_name() -> str:
    from bll.knowledge.sources import current_owner_name

    return current_owner_name()


def who_label() -> str:
    """记在「谁交的 / 谁改的」那一格里的名字（「姓名（账号）」，单机 = 本机）。"""
    from bll.knowledge.sources import current_proposer_label

    return current_proposer_label()


def store_of(rules: bool):
    """「AI 规矩」读写规则中心（`bll/rules/store`），「公司知识」「行业通识」照旧读写 `knowledge_pages`。同名函数，用法一样。"""
    if rules:
        from bll.rules import store
    else:
        from bll.knowledge import store
    return store


def key_of(page, rules: bool):
    """交给写入口的编号：规则认每一行自己的编号（`rule:N` / `ver:N`），公司知识认数字编号。文件里的条目是 None。"""
    if page.db_id is None:
        return None
    return page.id if rules else page.db_id


def unit_of(rules: bool) -> str:
    return "条" if rules else "页"


def unit_word(rules: bool) -> str:
    return "规则" if rules else "页"


def noun_of(rules: bool, industry: bool = False) -> str:
    return "AI 规则" if rules else ("行业通识" if industry else "公司知识")


def snapshot_said(conn) -> str:
    """改完顺手刷本机快照；刷成了不说话，没刷成说一句。"""
    from bll.knowledge.sources import refresh_snapshot

    ok, said = refresh_snapshot(conn, owner_name())
    return "" if ok else said


def can(cap_name: str) -> bool:
    """这个人有没有这一项维护权限（判据在 `bll/auth/caps.py`）；判不出来就当没有（往紧的方向错）。"""
    try:
        from bll.auth import caps

        return caps.has(getattr(caps, cap_name))
    except Exception:  # noqa: BLE001
        return False


def caps_for(rules: bool) -> dict:
    """几颗键亮不亮（灰着不写原因，铁律 12）：review = 审核确认、edit = 维护 AI 规则 / 维护知识库。"""
    return {"review": can("KB_REVIEW"), "edit": can("RULES_EDIT" if rules else "KB_EDIT")}


# ---------------------------------------------------------------- 编辑区 → 一页

def editor_choices(rules: bool, *, inbox_on: bool = False, keep_inbox: bool = False) -> dict:
    """编辑区那几格的选项（名字都是 `bll/knowledge/model` 的那一份）：适用 / 版式（勾选的几种）/ 阶段 / 类型 / 级别 / 归属。
    「AI 规矩」那边「适用」里摆不摆「收件核对」：开关打开，或者正改着的就是收件规则（`keep_inbox`）。"""
    from bll.knowledge.model import (FEATURE_ZH, INBOX_FEATURE, KIND_ZH, KNOWLEDGE_KINDS, LAYOUT_ZH, PICK_LAYOUTS,
                                     PRIORITY_ZH, QUOTE_FEATURE, QUOTE_STAGE, RULE_PRIORITY_ZH, STAGE_ZH)

    features = [(k, v) for k, v in FEATURE_ZH.items() if k != INBOX_FEATURE and not (rules and k == QUOTE_FEATURE)]
    if rules and (inbox_on or keep_inbox):
        features.append((INBOX_FEATURE, FEATURE_ZH[INBOX_FEATURE]))
    owner = owner_name()
    owners = [("", "公司共享")] + ([(owner, f"我自己（{owner}）")] if owner else [])
    return {
        "features": [{"key": k, "label": v} for k, v in features],
        "layouts": [{"key": k, "label": LAYOUT_ZH[k]} for k in PICK_LAYOUTS],
        "stages": [{"key": k, "label": v} for k, v in STAGE_ZH.items()],
        "kinds": [{"key": k, "label": KIND_ZH[k]} for k in KNOWLEDGE_KINDS],
        "priorities": [{"key": int(n), "label": zh} for n, zh in (RULE_PRIORITY_ZH if rules else PRIORITY_ZH).items()],
        "owners": [{"key": k, "label": v} for k, v in owners],
        "inbox_feature": INBOX_FEATURE,
        "quote_feature": QUOTE_FEATURE,
        #: 「适用」选了报价那一档，阶段钉成它、灰着（同电脑版 `_on_feature_changed`，存的时候 `model.normalize` 也钉）
        "quote_stage": QUOTE_STAGE,
    }


def inbox_lexicon():
    """收件清单（`policy.lexicon`）：几处共用，调用方一次刷新读一次。"""
    from bll.inbox import policy

    return policy.lexicon()


def page_from_fields(fields: dict, *, edit_id: str = "", row=None, rules: bool, industry: bool = False, lex=None):
    """编辑区那几格 → 一页（同电脑版 `page_from_editor`）。**带上原行的单据、来历、标题路径**（2026-10-04）：原先这三格
    一律清空——参考资料页改一次，「参考资料」那个记号就没了；迁移来的规则改一次标题，来历就没了。
    「适用」是收件核对时，版式 / 阶段 / 客户 / 归属 / 级别固定成缺省，命中词就是程序补的那个记号。

    `fields`：title / body / feature / layout / stage / kind / priority / owner / customer / terms；`row` = 编辑区摆进来的那一行
    （编辑区摆着的那一条被眼前的筛选筛掉了也照它带 slug 与来历，2026-10-04 复核）。"""
    from bll.knowledge.model import INBOX_FEATURE, INBOX_SENTINEL, RULE_KIND, Page, slugify, split_terms

    title = str(fields.get("title") or "").strip()
    slug = ""
    edit_id = str(edit_id or "")
    if edit_id.startswith(("shipped:", "local:")):
        slug = edit_id.split("/", 1)[-1]       # 同 slug 才盖得住文件里的那一条
    elif edit_id.startswith(("db:", "rule:", "ver:")):
        slug = row.slug if row is not None else ""
    feature = str(fields.get("feature") or "any")
    inbox = rules and feature == INBOX_FEATURE
    try:
        priority = int(fields.get("priority") or 2)
    except (TypeError, ValueError):
        priority = 2
    page = Page(slug=slug or slugify(title), title=title, body=str(fields.get("body") or ""),
                feature=feature,
                layout=str(fields.get("layout") or "any"),
                stage=str(fields.get("stage") or "global"),
                kind=RULE_KIND if rules else str(fields.get("kind") or "doc"),
                priority=priority,
                owner=str(fields.get("owner") or ""),
                customer="" if rules else str(fields.get("customer") or "").strip(),
                match_terms=() if rules else split_terms(str(fields.get("terms") or "")),
                status="pending", source="db",
                doc_kind=row.doc_kind if row is not None else "",
                source_ref=row.source_ref if row is not None else "",
                heading_path=row.heading_path if row is not None else "")
    if industry:
        # 行业通识（2026-10-26）：参考资料、单据写行业通识、公司共享（编辑区里那几格不摆）
        from bll.knowledge.model import tag_industry

        tag_industry(page)
    if rules and row is not None and (row.extra or {}).get("enforce") == "program":
        # 程序执行的规则（2026-10-09）：存的时候带上怎么执行与参数——不带就成了一条发给模型的规则，
        # 正文是程序写的那一句「这一条由程序执行，不发给 AI」，模型照它什么都做不了
        page.extra = {k: row.extra[k] for k in ("enforce", "type_code", "params") if k in row.extra}
    if inbox:
        page.layout, page.stage, page.customer, page.owner, page.priority = "any", "global", "", "", 2
        page.match_terms = (INBOX_SENTINEL,)
        if not title or not slug:
            # 手写的收件规则：标题空着就照句式拼（「收件：封胶不算缺（加工是中空）」），新的一条 slug 用 inbox-<项键>
            # （同收件箱小窗交上来的那种，`policy.make_page`）。正文读不出就照人写的存，store 那一道会点名
            from bll.inbox import custom_items, policy

            if custom_items.is_item_body(page.body):
                # 手写的收件检查项（2026-10-14）：标题照句式拼（「检查项：付款方式」「停用检查项：封胶」）
                try:
                    obj, _bad = custom_items.parse_body(page.body, custom_items.lexicon())
                except Exception:  # noqa: BLE001
                    obj = None
                if obj is not None:
                    page.title = title or custom_items.title_for(obj)
                    page.slug = slug or custom_items.slug_for(obj)
                return page
            try:
                lex = lex if lex is not None else inbox_lexicon()
                rule, _bad = policy.parse_body(page.body, lex=lex)
            except Exception:  # noqa: BLE001
                rule, lex = None, None
            if rule is not None:
                page.title = title or policy.title_for(rule, lex=lex)
                page.slug = slug or f"inbox-{rule.item}"
    return page


def page_from_row(row, title: str, body: str):
    """列表上那一行 + 改过的标题与正文 → 要交给写入口的一页（同 `page_from_fields` 的口径，只是不从编辑区读）：
    slug、适用、版式、阶段、级别、归属、来历照那一行；程序执行的规则带上怎么执行与参数；收件规则锁那几格。"""
    from bll.knowledge.model import INBOX_SENTINEL, RULE_KIND, Page, is_inbox_rule

    slug = row.slug
    if str(row.id).startswith(("shipped:", "local:")):
        slug = str(row.id).split("/", 1)[-1]       # 同 slug 才盖得住文件里的那一条
    page = Page(slug=slug, title=str(title or "").strip(), body=str(body or ""),
                feature=row.feature, layout=row.layout, stage=row.stage, kind=RULE_KIND,
                priority=int(row.priority or 2), owner=row.owner or "", status="pending", source="db",
                doc_kind=row.doc_kind, source_ref=row.source_ref, heading_path=row.heading_path)
    extra = row.extra or {}
    if extra.get("enforce") == "program":
        page.extra = {k: extra[k] for k in ("enforce", "type_code", "params") if k in extra}
    if is_inbox_rule(row):
        page.layout, page.stage, page.owner, page.priority = "any", "global", "", 2
        page.match_terms = (INBOX_SENTINEL,)
    return page


def judge_plan(page, row, *, rules: bool) -> tuple[tuple[str, int], bool]:
    """((退回用的阶段, 级别), 要不要问 AI)。只有规则问；收件规则不问（它的阶段级别固定）；
    改已有的一条只在标题、正文、适用、版式变了时问——没变照原值。`row` = 改的那一条（新的一条是 None）。"""
    from bll.knowledge.model import is_inbox_rule

    fallback = (str(page.stage or "global"), int(page.priority or 2))
    if not rules or is_inbox_rule(page):
        return fallback, False
    if row is None:
        return ("global", 2), True
    changed = (row.title.strip(), row.body.strip(), row.feature, row.layout) != \
        (page.title.strip(), page.body.strip(), page.feature, page.layout)
    return fallback, changed


def judge_keys(page, fallback, *, should_stop=None) -> None:
    """存一条规则之前让 AI 定阶段与级别（`bll/knowledge/rule_keys.judge`，会打网；模型没配、没问成按词表收、退回原值），
    写进这一页。2026-10-15 起定成了什么、没定成为什么都不说出来（表里那两列就是数据）。"""
    from bll.knowledge import rule_keys

    try:
        got = rule_keys.judge(page.title, page.body, feature=page.feature, layout=page.layout, fallback=fallback,
                              should_stop=should_stop)
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
        import sys

        print(f"[rule-keys] 判阶段级别出错: {exc!r}", file=sys.stderr, flush=True)
        got = rule_keys.Judged(stage=fallback[0], priority=fallback[1], note="没问成模型")
    page.stage, page.priority = got.stage, int(got.priority)


def store_page(conn, page, edit_id: str, *, rules: bool, who: str) -> tuple[bool, str]:
    """真正写库那一段（同电脑版 `_store_page` 的写库那一半）：`edit_id` 是 rule:N / ver:N（规则中心：交一份这一条的改法，
    确认之前生效的那一版不动；自己的个人规则改了直接生效）、db:N（公司知识）、shipped: / local:（改文件里的那一条：同一个位置上
    已经有一行库里的就不另存，`store.add_file_edit`）、空（新的一条）。"""
    store = store_of(rules)
    edit_id = str(edit_id or "")
    if edit_id.startswith(("rule:", "ver:")) and rules:
        return store.update_page(conn, edit_id, page, updated_by=who)
    if edit_id.startswith("db:"):
        return store.update_page(conn, int(edit_id[3:]), page, updated_by=who)
    if edit_id.startswith(("shipped:", "local:")):
        return store.add_file_edit(conn, page, updated_by=who)
    return store.add_page(conn, page, updated_by=who)


def same_content(row, page) -> bool:
    """编辑区拼出来的这一页和列表上那一行**内容**一样不一样：标题、正文、适用、版式、阶段、类型、级别、归属、单据、客户、命中词。
    一样 = 只改了文件夹 / 标签（或什么都没改），那就不该再存一遍内容、更不该退回待确认（2026-11-08）。"""
    if row is None or page is None:
        return False
    from bll.knowledge.model import norm_layout

    def key(p):
        try:
            priority = int(getattr(p, "priority", 2) or 2)
        except (TypeError, ValueError):
            priority = 2
        return (str(p.title or "").strip(), str(p.body or "").strip(), str(p.feature or "any"),
                norm_layout(p.layout), str(p.stage or "global"), str(p.kind or "doc"), priority, str(p.owner or ""),
                str(p.doc_kind or "").strip(), str(p.customer or "").strip(),
                tuple(str(t) for t in (p.match_terms or ())))

    return key(row) == key(page)


class Saved(NamedTuple):
    """`save_labelled` 的结果。`content` = 页本身存了（调用方接着「存完当场确认」、刷本机快照）；
    `labels` = 文件夹 / 标签存了。只存了分类时不走「存完当场确认」、不刷快照（装配与快照里没有分类）。"""

    ok: bool
    said: str
    content: bool = False
    labels: bool = False


def _labels_changed(shelf, row, folder_id, tags, known=()) -> bool:
    """编辑区的文件夹 / 标签和这一行现在的不一样（None = 那一格没交，算没改）。`known` = 照哪一份写法比
    （`classify.vocabulary`，与 `set_label` 存的时候同一份；2026-11-08 复核起不再拿每一页的标签当词表）。"""
    from bll.knowledge import classify

    if folder_id is None and tags is None:
        return False
    if row is None or shelf is None or not getattr(shelf, "ok", False):
        return bool(folder_id) or bool(tags)
    if folder_id is not None and int(folder_id or 0) != shelf.folder_of(row):
        return True
    if tags is not None:
        new = classify.norm_tags(tags, known=known)
        return list(new) != list(shelf.tags_of(row))
    return False


def save_labelled(conn, page, edit_id: str = "", *, row=None, folder_id=None, tags=None, rules: bool = False,
                  who: str, shelf=None) -> Saved:
    """编辑小窗「保存这一条」（两边共用，2026-11-08）：`folder_id` / `tags` 是那两格（None = 那一格没摆、不动；
    两张表没建时界面不摆它们）。内容与分类都没变说「没有改动」；只改了分类只存分类、**不退回待确认**；内容变了照旧
    交给 `store_page`，再存分类——新的一页、随程序发的页另存出的那一行，用 `classify.label_new` 把文件夹与标签一起写好
    （当时显示的是什么就写什么）。标签照人填的口径：太长、太多拒收，那时内容也不存。AI 规矩那边只存内容。"""
    from bll.knowledge import classify

    edit_id = str(edit_id or "")
    if rules:
        ok, said = store_page(conn, page, edit_id, rules=True, who=who)
        return Saved(ok, said, ok, False)
    if tags is not None:
        problem = classify.tag_problem(classify.norm_tags(tags))
        if problem:
            return Saved(False, problem.rstrip("。") + "，没有存。")
    if row is not None and (folder_id is not None or tags is not None) and shelf is None:
        shelf = classify.load(conn)
    # 标签照哪一份写法比、存（他看得见的那几页上的，`classify.vocabulary`）；没读 shelf 的（新的一页）交给 `label_new` 现取
    known = classify.vocabulary(conn, shelf) if tags is not None and shelf is not None else None
    changed = _labels_changed(shelf, row, folder_id, tags, known or ())
    if row is not None and edit_id and same_content(row, page):
        if not changed:
            return Saved(True, "没有改动。")
        ok, said = classify.set_label(conn, row, folder_id=folder_id, tags=tags, updated_by=who)
        return Saved(ok, said, False, ok)
    ok, said = store_page(conn, page, edit_id, rules=False, who=who)
    if not ok:
        return Saved(False, said)
    note = ""
    labelled = False
    if edit_id.startswith("db:"):
        if changed:
            import copy

            target = copy.copy(page)
            target.db_id, target.id = int(edit_id[3:]), edit_id
            labelled, told = classify.set_label(conn, target, folder_id=folder_id, tags=tags, updated_by=who)
            note = "" if labelled else told
    elif getattr(page, "db_id", None) is not None:
        # 新的一页 / 文件里那一条另存出的一行库里的改法：写给新那一行（文件里那一条当时的分类照搬过去）
        fid, tg = folder_id, tags
        if (fid is None or tg is None) and row is not None and edit_id.startswith(("shipped:", "local:")):
            if shelf is None:
                shelf = classify.load(conn)
            if getattr(shelf, "ok", False):
                fid = shelf.folder_of(row) if fid is None else fid
                tg = shelf.tags_of(row) if tg is None else tg
        note = classify.label_new(conn, [page], folder_id=fid or 0, tags=tg or (), updated_by=who, known=known)
        labelled = bool(fid or tg)
    return Saved(True, " ".join(s for s in (said, note) if s), True, labelled)


def confirm_now(conn, page, said: str, *, rules: bool, edit_id: str = "", who: str) -> str:
    """存成了的这一条当场确认（格式页小窗、冲突对照窗、网页版有「审核确认」的人存一条，同 2026-10-05 / 10-12 拍板）：
    存还是那一条路（一律待确认），存成了交给 `store.confirm_now`——收件规则那道闸照拦，拦下来就留在待确认、把那一句接上。
    已经生效的（自己的个人规则）不用再确认。"""
    if page.status == "confirmed":
        return said
    store = store_of(rules)
    if rules:
        # 规则中心：存成了的那一版的编号（`ver:N`；自己的个人规则直接生效时是 `rule:N`，那就不用再确认）
        target = page.id if str(page.id or "").startswith("ver:") else None
    else:
        target = page.db_id
        if target is None and str(edit_id or "").startswith("db:"):
            target = int(str(edit_id)[3:])
    if target is None:
        return said
    done, told = store.confirm_now(conn, target, updated_by=who)
    if done:
        # 替下了别人交的那一份等审的改法：当场确认之后照样说出来（`rules_store.REPLACED_HEAD`）
        head = getattr(store, "REPLACED_HEAD", "")
        at = said.find(head) if head else -1
        replaced = said[at:] if at >= 0 else ""             # 那半句总在 `propose` 那一句的最后
        # 2026-12-02 收短：「已存好…。已确认 1 条。」一次存报两个结果，并成一句
        told = re.sub(r"^已确认\s*1\s*[条页]。\s*", "", str(told or "").strip())
        return " ".join(s for s in (f"已存好并确认「{page.title}」（编号 {page.db_id if rules else target}）。{told}",
                                    replaced) if s)
    return f"{said} {told}".strip()


# ---------------------------------------------------------------- 列表上的动作

def confirm_pages(conn, pages, *, rules: bool, who: str, held=()) -> str:
    """确认选中的：库里那几条交给 `store.set_status(confirmed)`，`held`（多选时冲突列里有字的那几条，调用方挑好）不确认、
    照实说；文件里的条目本来就在生效。返回那一句（不刷新、不开关窗，那是调用方的事）。"""
    store = store_of(rules)
    held = list(held or ())
    in_db = [p for p in pages if p.db_id is not None and p not in held]
    in_files = [p for p in pages if p.db_id is None]      # 随程序发的 + 本机文件
    ids = [key_of(p, rules) for p in in_db]
    said = []
    if ids:
        said.append(store.set_status(conn, ids, "confirmed", updated_by=who))
        said.append(snapshot_said(conn))
    if held:
        said.append(f"{len(held)} 条有冲突没确认：" + "、".join(f"「{p.title}」" for p in held) + "。")
    if in_files:
        said.append(f"{file_pages_said(in_files, unit=unit_of(rules))}本来就在生效。")
    return " ".join(s for s in said if s)


def reject_question(pages) -> str:
    """驳回之前问的那一句（只问待确认的有几条；没有待确认的不问）。"""
    n = sum(1 for p in pages if p.db_id is not None and p.status == "pending")
    return f"驳回选中的 {n} 条提议？" if n else ""


def reject_pages(conn, pages, *, rules: bool, who: str) -> str:
    """驳回选中的待确认提议（2026-10-04 用户拍板：有「审核确认」就能驳回，只限待确认的）。驳回 = 删掉这条提议
    （正文记进更改记录）。调用方先问过一句（`reject_question`）。"""
    store = store_of(rules)
    ids = [key_of(p, rules) for p in pages if p.db_id is not None]
    in_files = [p for p in pages if p.db_id is None]
    if not ids:
        return f"{file_pages_said(in_files, unit=unit_of(rules))}不是提议。"
    said = store.reject_pending(conn, ids, updated_by=who)
    note = snapshot_said(conn)
    if in_files:
        said += f" 另外{file_pages_said(in_files, unit=unit_of(rules))}不是提议。"
    return (said + " " + note).strip()


def hide_pages(conn, pages, *, rules: bool, who: str, with_shipped: bool = False) -> str:
    """关掉选中的。库里那几条的说法由 store 定（`set_status` 的关掉那道闸）。公司知识：已确认的随包改法缺省
    「退回随程序发的」，`with_shipped=True` 才连随包那一页一起关。AI 规矩没有 `with_shipped`（2026-10-12：程序规则关不掉）。
    文件里的条目（随程序发的 / 本机文件）：另存一行同 slug 的「已关掉」公司条目盖住它（原件不改）。"""
    from bll.knowledge.model import Page

    store = store_of(rules)
    said = []
    ids = [key_of(p, rules) for p in pages if p.db_id is not None]
    if ids:
        more = {} if rules else {"with_shipped": with_shipped}
        said.append(store.set_status(conn, ids, "hidden", updated_by=who, **more))
    for p in pages:
        if p.db_id is not None:
            continue
        src_said = FILE_SOURCE_SAID.get(p.source, "文件里的")
        mask = Page(slug=p.slug, title=p.title, body=p.body, feature=p.feature,
                    layout=p.layout, stage=p.stage, kind=p.kind, priority=p.priority,
                    customer=p.customer, match_terms=p.match_terms, owner="",
                    status="hidden", source="db", source_ref=f"关掉{src_said} {p.id}")
        ok, s = store.add_page(conn, mask, updated_by=who)
        said.append(f"已关掉「{p.title}」。" if ok else s)
    said.append(snapshot_said(conn))
    return " ".join(s for s in said if s)


def delete_question(n: int, *, rules: bool, industry: bool = False) -> str:
    """删除之前问的那一句：「删除选中的 2 条 AI 规则？」「删除选中的 1 页公司知识？」。"""
    noun = noun_of(rules, industry)
    noun = f" {noun}" if rules else noun
    return f"删除选中的 {n} {unit_of(rules)}{noun}？"


def delete_rows(conn, rows: list, *, rules: bool, who: str) -> str:
    """删除（右键交来的行 dict，或选中的那几条摆成 {"id": 编号}）：规则认每一行自己的编号（`rule:N` 整条删 / `ver:N` 撤回等审的
    改法），公司知识认数字编号；文件里的条目删不了，照实说。"""
    store = store_of(rules)
    ids = [r["id"] if rules else int(r["id"]) for r in rows if r.get("id") is not None]
    if not ids:
        return f"{file_pages_said(rows, unit=unit_of(rules)) or '文件里的条目'}删不了。"
    said = store.delete_pages(conn, ids, updated_by=who)
    note = snapshot_said(conn)
    in_files = [r for r in rows if r.get("id") is None]
    if in_files:
        said += f" 另外{file_pages_said(in_files, unit=unit_of(rules))}删不了。"
    return (said + " " + note).strip()


def section_ids(pages) -> list:
    """「放进行业通识 / 放回公司知识」能挪的那几页：库里的、公司共享的参考资料（别的类型挪过去就成了只按问题检索）。"""
    from bll.knowledge.model import REFERENCE

    return [p.db_id for p in pages if p.db_id is not None and p.kind == REFERENCE and not p.owner]


#: 右键菜单里「关掉」的两种做法与挪段那一项的名字（2026-11-05 从 `activity/knowledge_pages_panel.py` 挪来：
#: 电脑版右键与网页版右键同一份名字）
MENU_BACK_TO_SHIPPED = "退回随程序发的"
MENU_HIDE_WITH_SHIPPED = "连随程序发的一起关"
MENU_TO_INDUSTRY = "放进行业通识"
MENU_TO_COMPANY = "放回公司知识"


def section_menu_name(industry: bool) -> str:
    """右键挪段那一项：公司知识页签「放进行业通识」，行业通识页签「放回公司知识」。"""
    return MENU_TO_COMPANY if industry else MENU_TO_INDUSTRY


def shipped_edit(row, shipped_slugs) -> bool:
    """右键交来的这一行是不是随程序发的某一页的改法、关它会牵动随包那一页（判据同 store 的关掉那道闸）：库里的一行、
    待确认或已确认、落在随包那个 slug 上（`shipped_slugs` = `versions.shipped_titles(rules_only=False)`）。
    认 `Page`，也认电脑版右键菜单交来的行 dict（带 "id" / "slug" / "status"）。2026-11-05 从电脑版面板 `_shipped_edit` 挪来，
    网页版每一行的 `shipped_edit` 同一份。"""
    if isinstance(row, dict):
        slug, status, in_db = str(row.get("slug") or ""), row.get("status"), row.get("id") is not None
    else:
        slug = str(getattr(row, "slug", "") or "")
        status, in_db = getattr(row, "status", ""), getattr(row, "db_id", None) is not None
    if not in_db or status not in ("pending", "confirmed"):
        return False
    return slug in (shipped_slugs or {})


def shipped_menu(rows, shipped_slugs) -> list:
    """右键里「关掉」那两种做法摆哪几项（公司知识 / 行业通识页签；AI 规矩不摆，程序规则关不掉）：
    [(with_shipped, 名字)]——选中的里面有已确认的随包改法才摆「退回随程序发的」，有随包改法就摆「连随程序发的一起关」。"""
    mine = [r for r in rows if shipped_edit(r, shipped_slugs)]
    if not mine:
        return []
    out = []
    confirmed = any((r.get("status") if isinstance(r, dict) else getattr(r, "status", "")) == "confirmed" for r in mine)
    if confirmed:
        out.append((False, MENU_BACK_TO_SHIPPED))
    out.append((True, MENU_HIDE_WITH_SHIPPED))
    return out


def move_section(conn, ids: list, *, to_industry: bool, who: str) -> str:
    """把这几页挪到另一拨（`store.set_industry`）。"""
    from bll.knowledge import store

    said = [store.set_industry(conn, list(ids), to_industry, updated_by=who), snapshot_said(conn)]
    return " ".join(x for x in said if x)


#: 「公司知识」页签右键：把参考资料设成内控标准 / 不再当内控标准（2026-11-08，收件箱拿内控标准比客户加工要求）
MENU_TO_INTERNAL = "设为内控标准"
MENU_FROM_INTERNAL = "不再当内控标准"


def internal_menu(pages) -> list:
    """「公司知识」页签右键摆哪几项：[(设不设, 名字, 编号)]。只给库里的、公司共享的参考资料（`section_ids` 那一拨，
    行业通识另在它自己的页签）：选中的里有还不是内控标准的摆「设为」，有已经是的摆「不再当」。"""
    from bll.knowledge.model import is_industry, is_internal_standard

    pick = [p for p in pages if p.db_id in set(section_ids(pages)) and not is_industry(p)]
    out = []
    off = [p.db_id for p in pick if not is_internal_standard(p)]
    on = [p.db_id for p in pick if is_internal_standard(p)]
    if off:
        out.append((True, MENU_TO_INTERNAL, off))
    if on:
        out.append((False, MENU_FROM_INTERNAL, on))
    return out


def mark_internal(conn, ids: list, *, internal: bool, who: str) -> str:
    """设成 / 不再当内控标准（`store.set_internal`），顺手刷本机快照（收件箱那一轮读的就是它）。"""
    from bll.knowledge import store

    said = [store.set_internal(conn, list(ids), internal, updated_by=who), snapshot_said(conn)]
    return " ".join(x for x in said if x)


# ---------------------------------------------------------------- 历史版本（规则中心）

def history_rule(p, follow: dict | None = None):
    """这一行的历史挂在哪一条规则上：库里的那一行就是它自己；随程序发的那一行，公司库里同一个位置上的改法退回过
    （列表上不摆它自己的行）就是那一条——它的历史还在，能回滚回来。没有回 None。`follow` = `store.follow_slots`。"""
    if p is None:
        return None
    if p.db_id is not None:
        return int(p.db_id)
    return (follow or {}).get((p.owner or "", p.slug))


def history_items(conn, rid: int, *, review: bool) -> tuple[list, str]:
    """这一条的每一版：([(版本号, 「第 N 版（现在生效）：标题」, 能不能回滚到它)], 读不出 / 没有时那一句)。
    生效过、又不是现在生效的那一版能回滚（要「审核确认」）。"""
    from bll.rules import store as rules_store
    from bll.rules.model import DECISION_ZH

    try:
        versions = rules_store.versions_of(conn, rid)
        rule = rules_store.get_rule(conn, rid)
    except Exception as exc:  # noqa: BLE001
        return [], rules_store._trouble(exc, "读不出历史版本")  # noqa: SLF001
    if not versions:
        return [], "这一条还没有历史版本。"
    items = []
    for v in versions:
        live = rule is not None and rule.live_version_id == v.id
        state = "现在生效" if live else DECISION_ZH.get(v.decision, v.decision)
        ok = review and not live and v.decision in ("confirmed", "superseded")
        items.append((v.id, f"第 {v.no} 版（{state}）：{v.title}", ok))
    return items, ""


def rollback(conn, rid: int, version_id: int, *, who: str) -> tuple[bool, str]:
    """回滚到这一条的某一版（`rules.store.rollback`，要「审核确认」）。"""
    from bll.rules import store as rules_store

    ok, said = rules_store.rollback(conn, f"rule:{rid}", int(version_id), updated_by=who)
    if ok:
        said = (said + " " + snapshot_said(conn)).strip()
    return ok, said


def workbench_text(p, rows, *, rules: bool) -> str:
    """选中一条等审的改法时摆的数据（2026-10-09 规则中心）：它和生效那一版的逐行对比。
    写规则的人的原话（`source_text`）**不摆**（2026-10-26 用户：「完全不需要显示原话」）。库里照存、只留档。"""
    extra = getattr(p, "extra", None) or {}
    if not rules or extra.get("entry") != "pending":
        return ""
    lines: list[str] = []
    if extra.get("live_version_id"):
        live = next((r for r in rows if r.id == f"rule:{p.db_id}"), None)
        if live is not None:
            import difflib

            diff = [d for d in difflib.ndiff(live.body.splitlines(), p.body.splitlines()) if d[:2] in ("- ", "+ ")]
            if live.title != p.title:
                diff = [f"- 标题 {live.title}", f"+ 标题 {p.title}"] + diff
            if diff:
                shown = [("删：" if d.startswith("- ") else "加：") + d[2:] for d in diff[:12]]
                if len(diff) > 12:
                    shown.append(f"另有 {len(diff) - 12} 处")
                lines.append("和生效那一版比：")
                lines.extend(shown)
            else:
                lines.append("和生效那一版比：正文一样，改的是用在哪或级别。")
    return "\n".join(lines)


def editing_line(p) -> str:
    """编辑区上面那一行：「正在改：标题（来源，状态，提议人 X）　来历：…」（数据）。"""
    from bll.knowledge.model import SOURCE_ZH, STATUS_ZH

    facts = [SOURCE_ZH.get(p.source, p.source), STATUS_ZH.get(p.status, p.status)]
    if p.db_id is not None and p.updated_by:
        facts.append(f"提议人 {p.updated_by}")
    text = f"正在改：{p.title}（{'，'.join(facts)}）"
    if p.source_ref:
        text += f"　来历：{p.source_ref}"
    return text


def inbox_readout(page, lex=None) -> str:
    """「程序读到的：项 封胶｜不算缺｜所有客户｜加工是中空」；读不出就「程序读不出：第 3 行…」；
    读得出但存不进去的另起一行「存不进去：…」（同 store 写入口那一道 `policy.check_page`，不管开关）。"""
    from bll.inbox import custom_items, policy

    if custom_items.is_item_body(page.body):
        # 收件检查项（2026-10-14）：「程序读到的：新加 付款方式｜单选｜…」/「程序读不出：…」
        try:
            own = custom_items.item_key(page.db_id) if getattr(page, "db_id", None) is not None else ""
            obj, bad = custom_items.parse_body(page.body, custom_items.lexicon(), own_key=own)
        except Exception:  # noqa: BLE001 - 解析出错只是这一行不摆
            import logging

            logging.getLogger(__name__).exception("收件检查项那一行没读成")
            return ""
        if obj is None:
            return "程序读不出：" + "；".join(str(b).rstrip("。") for b in bad)
        # 2026-10-18 起摆大白话（`bll/inbox/plain.explain`），六行句式照旧在编辑区里
        from bll.inbox import plain

        return "程序读到的：" + (plain.explain(obj) or custom_items.readout(obj))
    try:
        from bll.inbox import plain

        lex = lex if lex is not None else inbox_lexicon()
        rule, bad = policy.parse_body(page.body, lex=lex)
        if rule is None:
            return "程序读不出：" + "；".join(str(b).rstrip("。") for b in bad)
        lines = ["程序读到的：" + (plain.explain(rule, plex=lex) or policy.readout(rule, lex=lex))]
        more = [p for p in policy.check_page(page, lex=lex) if p not in bad]
    except Exception:  # noqa: BLE001 - 解析出错只是这一行不摆
        import logging

        logging.getLogger(__name__).exception("收件规则那一行没读成")
        return ""
    if more:
        lines.append("存不进去：" + "；".join(str(p).rstrip("。") for p in more))
    return "\n".join(lines)


def readout(page, *, rules: bool, lex=None) -> str:
    """正文下面那一行：程序执行的规则写「程序执行：参数」；收件规则写程序读到的那一句；别的空着。"""
    if not rules:
        return ""
    from bll.knowledge.model import is_inbox_rule

    extra = page.extra or {}
    if extra.get("enforce") == "program":
        # 程序执行的规则（2026-10-09）：参数写成一行（数据）。标题与正文由程序按参数写，编辑区里改不了
        from bll.rules import program

        return "程序执行：" + program.summary(str(extra.get("type_code") or ""), extra.get("params") or {})
    return inbox_readout(page, lex) if is_inbox_rule(page) else ""


def is_program(page, *, rules: bool) -> bool:
    """程序执行的规则：标题与正文由程序按参数写，编辑区里改不了。"""
    return bool(rules and (page.extra or {}).get("enforce") == "program")


# ---------------------------------------------------------------- 冲突（只在「AI 规矩」页签）
#
# 2026-09-30 用户：「检测到新规则本身和已有规则冲突再提出二选一，这个检测完全要用语义去理解，不要靠标签和模块」。
# 判断全交给模型（规则体检 `bll/rules/audit.py`），这里只管：这一批要看哪几条、结果怎么摆在冲突那一列与那个框里。

class Hit:
    """冲突列与下面那个框认的一处冲突：另一边是谁、什么种类、为什么、谁查出来的（ai / program）、体检那一条发现。"""

    __slots__ = ("other", "kind", "why", "by", "finding")

    def __init__(self, other, kind, why, by, finding) -> None:
        self.other, self.kind, self.why, self.by, self.finding = other, kind, why, by, finding


def guard_page(guard):
    """一条程序护栏摆成冲突那一边的样子（只给冲突列与下面那个框认「另一边是谁」，不进列表、不进装配）。"""
    from bll.knowledge.model import RULE_KIND, Page

    text = guard.text if len(guard.text) <= 20 else guard.text[:20] + "…"
    page = Page(slug=guard.code, title=f"程序护栏：{text}", body=guard.text, kind=RULE_KIND, source="guard",
                status="confirmed")
    page.id = guard.code
    return page


class ConflictInput:
    """这一次体检要看的：已生效的、待确认的、收件规则、程序护栏、判过「不算冲突」的那几对、程序查出的收件规则之间的冲突，
    外加一张「编号 → 那一页」（二选一与「不算冲突」要用）。`gather` 取。"""

    def __init__(self, live, pending, inbox, guards, dismissed, program) -> None:
        self.live, self.pending, self.inbox = list(live), list(pending), list(inbox)
        self.guards, self.dismissed, self.program = list(guards), set(dismissed), list(program)
        self.pages = {p.id: p for p in self.live + self.pending + self.inbox + [guard_page(g) for g in self.guards]}


def gather(conn, owner: str) -> ConflictInput:
    """读这一次体检要看的（`audit.gather` + 收件规则 + 护栏 + 判过「不算冲突」的），顺手现算程序查的那一种
    （收件规则之间重复 / 说法相反，零模型、谁打开都算，`policy.review_conflicts`）。出错抛给调用方。"""
    from bll.knowledge.model import is_inbox_rule
    from bll.rules import audit
    from bll.rules import store as rules_store

    live, pending, _why = audit.gather(conn, owner)
    rows, _rwhy = rules_store.list_entries(conn, owner=owner, limit=5000)
    inbox = [p for p in rows if is_inbox_rule(p)]
    guards = audit.guardrails()
    dismissed, _dwhy = rules_store.dismissed_keys(conn)
    try:
        from bll.inbox import policy

        program = policy.review_conflicts([p for p in inbox if p.status == "pending"],
                                          [p for p in inbox if p.status == "confirmed"])
    except Exception:  # noqa: BLE001 - 程序查不出来就当没有
        program = []
    return ConflictInput(live, pending, inbox, guards, dismissed, program)


def open_findings(report, pages: dict, guards, dismissed) -> list:
    """体检结果里还没判过「不算冲突」的那几条。"""
    if report is None or not getattr(report, "ok", False):
        return []
    from bll.rules import audit

    return audit.open_findings(report, list(pages.values()), guards, dismissed)


def related_hits(page_id: str, program, findings) -> list:
    """跟这一条有关的冲突：程序查出来的在前（收件规则之间），AI 体检的跟在后面；同一对只摆一条（程序的优先）。"""
    out = [Hit(c.old_id if c.new_id == page_id else c.new_id, c.kind, c.why, "program", None)
           for c in program if page_id in (c.new_id, c.old_id)]
    seen = {h.other for h in out}
    for f in findings:
        if page_id in (f.a, f.b):
            other = f.b if f.a == page_id else f.a
            if other not in seen:
                seen.add(other)
                out.append(Hit(other, f.kind, f.why, "ai", f))
    return out


def tag(page) -> str:
    """按钮与冲突列上区分同名两条用的：库里的写编号，文件里的写来源。"""
    from bll.knowledge.model import SOURCE_ZH

    if page.db_id is not None:
        return f"#{page.db_id}"
    return f"（{SOURCE_ZH.get(page.source, page.source)}）"


def conflict_cell(related: list, pages: dict) -> str:
    """「冲突」那一格：「矛盾：「另一条」#3 等 2 处」。2026-10-15：不标「（程序查出）」「AI 看出来的」；2026-12-02 不标对方的状态。"""
    if not related:
        return ""
    h = related[0]
    other = pages.get(h.other)
    name = other.title if other is not None else "另一条"
    num = f"#{other.db_id}" if other is not None and other.db_id is not None else ""
    more = f" 等 {len(related)} 处" if len(related) > 1 else ""
    return f"{h.kind}：「{name}」{num}{more}"


def conflict_note(n_program: int, n_ai: int) -> str:
    """冲突那一行（数据）：「N 处收件规则重复或说法相反。」+「N 处说法打架。」；没有就空。"""
    head = f"{n_program} 处收件规则重复或说法相反。" if n_program else ""
    tail = f"{n_ai} 处说法打架。" if n_ai else ""
    return " ".join(s for s in (head, tail) if s)


def short_title(p) -> str:
    return p.title if len(p.title) <= 14 else p.title[:14] + "…"


def pair_view(page, other, hit, n_related: int, draft=None) -> dict:
    """选中一条有冲突的规则时那个框摆什么：那一段字（冲突本身 + 合并稿）、两颗「留…」键的名字、哪几颗键摆出来。
    与护栏相反的那一种不给二选一；「重复」的一对（AI 查的）多一个「写合并稿」；写好了、过了程序那一关才给「用合并稿」。
    `draft` = (a, b, Merged)，只对眼前那一对。"""
    if hit.by == "program":
        text = hit.why
    else:
        text = f"「{page.title}」和「{other.title}」{hit.kind}——{hit.why}"
    if n_related > 1:
        text += f"（这一条还和另外 {n_related - 1} 条有冲突）"
    if draft is not None and {draft[0].id, draft[1].id} != {page.id, other.id}:
        draft = None
    draft_text = ""
    if draft is not None:
        merged = draft[2]
        draft_text = f"合并稿：【{merged.title}】\n{merged.body}" if merged.ok else str(merged.note or "")
        text += "\n" + draft_text
    guard = str(other.id).startswith("guard:")
    return {
        "text": text,
        # 编辑小窗与网页版编辑抽屉只摆这一段（2026-11-19 用户：「点开一条ai规矩的时候会有大量无效文字在“保存这一条”
        # 按键下面，挤掉了规则的文本框。这些灰色提示文字其实可以完全不显示」）：冲突为什么打架不摆（列表「冲突」那一列、
        # 「对照着改」窗里有），合并稿是点「用合并稿」之前要看过的内容，写好了才摆
        "draft_text": draft_text,
        # 带编号（2026-10-04）：两台电脑交上来的两个版本标题常常一字不差，光写标题两颗键分不清
        "keep_a": f"留「{short_title(page)}」{tag(page)}",
        "keep_b": f"留「{short_title(other)}」{tag(other)}",
        "can_keep": not guard,
        "can_dismiss": hit.by == "ai",
        "can_merge": hit.by == "ai" and hit.kind == "重复" and draft is None,
        "can_use_merge": draft is not None and bool(draft[2].ok),
        "draft": draft,
    }


#: 冲突对照窗（2026-10-12）那几句：窗题、这一对在新的体检结果里不见了、这一条已经不在列表里了
CONFLICT_TITLE = "规则冲突对照"
NO_LONGER_TEXT = "这一对没有再查出冲突。"
GONE_TEXT = "这一条已经不在列表里了。"


def identity(page) -> tuple:
    """冲突对照窗认一条规则：库里的按规则编号（改过之后编号从 ver:N 变成 rule:N，规则编号不变），文件里的按归属 + slug，
    护栏按护栏编号。"""
    if page is None:
        return ()
    if str(page.id or "").startswith("guard:"):
        return ("guard", page.id)
    if page.db_id is not None:
        return ("db", int(page.db_id))
    return ("slug", page.owner or "", page.slug)


def find_span(text: str, quote: str) -> tuple[int, int]:
    """`quote` 在 `text` 里的位置（中间的空白可多可少，同 `audit.verified_quote` 那个口径）；找不到 (-1, -1)。"""
    import re

    chars = [c for c in str(quote or "") if not c.isspace()]
    if not chars:
        return -1, -1
    pattern = r"\s*".join(re.escape(c) for c in chars)
    m = re.search(pattern, str(text or ""))
    return (m.start(), m.end()) if m else (-1, -1)


def pane_editable(page) -> bool:
    """对照窗那一栏能不能改：护栏、程序执行的规则（正文由程序按参数写）不在这里改。"""
    if page is None or str(page.id or "").startswith("guard:"):
        return False
    return (page.extra or {}).get("enforce") != "program"


def pane_meta(page) -> str:
    """对照窗那一栏标题下面那一行数据：用在哪、单据、状态、来源、编号（护栏写「程序护栏」）。"""
    if page is None:
        return ""
    if str(page.id or "").startswith("guard:"):
        return "程序护栏"
    from bll.knowledge.model import FEATURE_ZH, LAYOUT_ZH, SOURCE_ZH, STATUS_ZH

    bits = [f"用在：{FEATURE_ZH.get(page.feature, page.feature)}"]
    if page.layout not in ("", "any"):
        bits.append(f"单据：{LAYOUT_ZH.get(page.layout, page.layout)}")
    bits.append(STATUS_ZH.get(page.status, page.status))
    bits.append(SOURCE_ZH.get(page.source, page.source))
    if page.db_id is not None:
        bits.append(f"编号 {page.db_id}")
    return "　".join(b for b in bits if b)


def hit_why(hit) -> str:
    """对照窗顶上那一行：冲突种类与理由（程序查的只写理由；2026-10-15 两种署名都摘了）。"""
    return hit.why if hit.by == "program" else f"{hit.kind}——{hit.why}"


def hit_quotes(hit, left_id: str) -> tuple[str, str]:
    """打架的那一句在左右两栏各是哪一截（体检里模型逐字摘的、程序核过的 `Finding.a_text / b_text`）；程序查的没有。"""
    f = hit.finding
    if f is None:
        return "", ""
    return (f.a_text, f.b_text) if f.a == left_id else (f.b_text, f.a_text)


def fp_of(ref: str, pages: dict, guards) -> str:
    """一边的指纹：规则按标题 + 正文，护栏按编号 + 原文（同 `audit.open_findings` 认的那两种）。"""
    from bll.rules import audit

    if str(ref).startswith("guard:"):
        guard = next((g for g in guards if g.code == ref), None)
        return audit.guard_fp(guard) if guard is not None else ""
    page = pages.get(ref)
    return audit.page_fp(page) if page is not None else ""


def resolve(conn, keep, drop, *, rules: bool, others: list, who: str) -> tuple[bool, str]:
    """二选一：留下点的那一条，另一条驳回（待确认的提议）或关掉（已经生效的）。留下的那条在这一批结果里还和别的有冲突时，
    只处理另一条、不确认它（`others` 是那几条另一边的页），并说清为什么——原先照样确认，那几处冲突随即从页签上消失。"""
    confirm_keep = not others
    ok, said = store_of(rules).resolve_conflict(conn, keep, drop, updated_by=who, confirm_keep=confirm_keep)
    if ok:
        said = (said + " " + snapshot_said(conn)).strip()
    if not confirm_keep and keep.db_id is not None and keep.status == "pending":
        names = "、".join(f"「{o.title}」" for o in others if o is not None) or "别的规则"
        said += f" 「{keep.title}」还和{names}有冲突，没确认。"
    return ok, said.strip()


def dismiss(conn, finding, a_fp: str, b_fp: str, *, who: str) -> tuple[bool, str, str]:
    """「不算冲突」：记进公司库（要「审核确认」），按两边各自那一版的指纹认——任一边改过，这一对会重新冒出来。
    回 (成没成, 那一句, 记下的那一对的键)。"""
    from bll.rules import store as rules_store

    ok, said = rules_store.dismiss_pair(conn, finding.a, a_fp, finding.b, b_fp, finding.kind, finding.why,
                                        updated_by=who)
    key = rules_store.pair_key(finding.a, a_fp, finding.b, b_fp, finding.kind) if ok else ""
    return ok, said, key


def draft_merge(a, b, *, should_stop=None):
    """「写合并稿」：让 AI 把「重复」的那一对合成一条（`bll/rules/merge.draft`，会打网；程序核过数字与引号里的字才算写好）。"""
    from bll.rules import merge

    try:
        return merge.draft(a, b, should_stop=should_stop)
    except Exception as exc:  # noqa: BLE001
        import sys

        print(f"[rule-merge] 写合并稿出错: {exc!r}", file=sys.stderr, flush=True)
        return merge.Merged(note="合并稿没写成。")


def merge_keep(a, b) -> tuple:
    """合并稿换到哪一条上：生效的那一条优先，其次随程序发的（交它的改法），最后才是等审的。"""
    def rank(p) -> int:
        if str(p.id).startswith("rule:"):
            return 0
        if getattr(p, "source", "") in ("shipped", "local"):
            return 1
        return 2

    return (a, b) if rank(a) <= rank(b) else (b, a)


def use_merge(conn, a, b, merged, *, who: str) -> tuple[bool, str]:
    """「用合并稿」：合并稿作为留下那一条的新一版直接生效（审核的人读过、点了才换），另一条退场。"""
    from bll.rules import store as rules_store

    keep, drop = merge_keep(a, b)
    ok, said = rules_store.merge_pair(conn, keep, drop, merged.title, merged.body, updated_by=who)
    if ok:
        said = (said + " " + snapshot_said(conn)).strip()
    return ok, said


# ---------------------------------------------------------------- 从文件导入

#: 拖文件进「公司知识」「行业通识」之前问的那一扇的确认键（用户 2026-10-13：「只要弹窗出一个确认导入就行」）
IMPORT_OK = "确认导入"
#: 上一批拖进来的文件还在整理时那一句（先说，不先问「确认导入」再拒）
IMPORT_BUSY = "上一批文件还在整理。"


def import_question(names, where: str = "公司知识", folder: str = "") -> tuple[str, str]:
    """导入之前问的那一扇：(窗题, 正文)。正文只有问题与文件名（铁律 12），文件名最多摆 8 个。
    `folder`（2026-11-08）：树上选中的那个文件夹的路径——「把这 2 份文件导入公司知识「工艺 / 钢化」？」；
    「全部」「未分类」不算选了文件夹（导进来落「未分类」）。"""
    from bll.knowledge.classify import RESERVED_NAMES

    names = [str(n) for n in names or ()]
    shown = names[:8] + ([f"还有 {len(names) - 8} 份"] if len(names) > 8 else [])
    folder = str(folder or "").strip()
    spot = f"{where}「{folder}」" if folder and folder not in RESERVED_NAMES else where
    return f"导入{where}", f"把这 {len(names)} 份文件导入{spot}？\n" + "\n".join(shown)


# ---------------------------------------------------------------- 文件夹与标签：菜单与问句的名字（2026-11-08，两边右键同一份）

MENU_TO_FOLDER = "放进文件夹"
MENU_ADD_TAG = "加标签…"
MENU_REMOVE_TAG = "去掉标签"
MENU_NEW_FOLDER = "新建文件夹"
MENU_NEW_SUB = "新建子文件夹"
MENU_RENAME = "改名"
MENU_DEL_FOLDER = "删除文件夹"
MENU_TAG_DROP = "从所有页去掉"
MENU_SORT = "整理分类"


def folder_delete_question(name: str) -> str:
    """删文件夹之前问的那一句（只有问题与对象名，铁律 12）：「删除文件夹「工艺」？」。"""
    return f"删除文件夹「{name}」？"


def tag_drop_question(tag: str) -> str:
    """从所有页去掉一个标签之前问的那一句：「从所有页去掉标签「中空」？」。"""
    return f"从所有页去掉标签「{tag}」？"


def import_started(n: int) -> str:
    """拖进来的几份交给后台整理之后那一句。"""
    return f"正在整理 {n} 份文件……"


def import_progress(index: int, total: int, name: str) -> str:
    """整理到第几份那一句（中性进度，不提 AI，2026-10-15）。"""
    shown = f"「{name}」" if name else "文件"
    return f"正在整理{shown}（第 {index} / {total} 份）……" if total > 1 else f"正在整理{shown}……"


def import_done(outs) -> str:
    """一批整理完那一句（`doc_digest.Outcome.said` 接起来）。"""
    return " ".join(str(getattr(o, "said", "") or "") for o in outs or ()).strip() or "没有导入。"


def import_precheck(path) -> str:
    """开库之前先看一眼这份文件（同电脑版：读不出、是旧的转换规则文件，都不必开库）：有话要说回那一句，没有回空串。"""
    from bll import archive
    from bll.knowledge.pagefile import OLD_RULES_SAID, is_old_rules_file

    if archive.kind_of(path):
        return ""                        # 压缩包（2026-11-18）：`import_file` 拆开导，里面每一份再各过这一道
    try:
        raw = Path(path).read_bytes()
    except OSError as exc:
        return f"读不出这份文件：{errtext.said(exc)}"
    if raw[:4] in (b"%PDF", b"PK\x03\x04", b"\xd0\xcf\x11\xe0"):
        return ""
    if is_old_rules_file(Path(path).name, raw.decode("utf-8-sig", errors="replace")):
        return OLD_RULES_SAID
    return ""


def import_file(conn, path, *, rules: bool, industry: bool = False, owner: str = "", who: str,
                folder_id: int | None = None) -> str:
    """读一份 .erpfkb.md 放进公司库（待确认）。返回说给人听的一句。

    导进哪个页签就只收哪一类：在「AI 规矩」里导的，文件里的知识页不收（反过来一样），并说一句。
    公司知识 / 行业通识页签还收 PDF / Word：整份读成一页「参考资料」（按条款切好，只按问题检索，`doc_import`）。
    旧的转换规则文件在两个页签都只认出来、说一句、一条都不存（`pagefile.is_old_rules_file`）。
    `folder_id`（2026-11-08）：树上选中的文件夹——PDF / Word 那一页放进去；`.erpfkb.md` 里文件头没写分类的页也放进去
    （文件头写了的照文件头，`_apply_labels`）。"""
    from bll import archive as _archive
    from bll.knowledge import listing
    from bll.knowledge.pagefile import OLD_RULES_SAID, is_old_rules_file, parse_export, parse_labels

    if _archive.kind_of(path):
        # 压缩包（2026-11-18）：拆开，里面每一份照常导（解不开、套得太深的在那一句里说）
        exp = _archive.expand_paths([path])
        if not exp.unpacked:
            return exp.said or "压缩包解不开，没有导入。"
        saids = [exp.said]
        for member in exp.files:
            if member in exp.failed or _archive.kind_of(member):
                continue
            saids.append(import_precheck(member) or import_file(
                conn, member, rules=rules, industry=industry, owner=owner, who=who, folder_id=folder_id))
        return " ".join(s for s in saids if s)
    store = store_of(rules)
    try:
        raw = Path(path).read_bytes()
    except OSError as exc:
        return f"读不出这份文件：{errtext.said(exc)}"
    if not rules and raw[:4] in (b"%PDF", b"PK\x03\x04", b"\xd0\xcf\x11\xe0"):
        return import_document(conn, path, industry=industry, owner=owner, who=who, folder_id=folder_id)
    from bll.knowledge.doc_import import PICTURE_SAID, is_picture

    if is_picture(path):
        # 原先图片当知识文件读、只说「存进 0 页」（2026-12-02 查出）
        return f"「{Path(path).name}」：{PICTURE_SAID}"
    text = raw.decode("utf-8-sig", errors="replace")
    if is_old_rules_file(Path(path).name, text):
        return OLD_RULES_SAID
    pages, problems, _origin, blocks = parse_export(text, with_blocks=True)   # 来历不上屏（2026-12-02 收短）
    block_of = {id(p): b for p, b in zip(pages, blocks)}
    labels = {} if rules else parse_labels(text)
    owner = "" if industry else str(owner or "")
    moved = 0
    refused_n, refused_why = 0, ""
    if industry:
        # 导进「行业通识」页签的参考资料一律算行业通识（2026-10-26）；别的类型不收
        from bll.knowledge.model import REFERENCE, tag_industry

        for page in pages:
            if page.kind == REFERENCE:
                tag_industry(page)
        mine = [p for p in pages if listing.belongs(p, rules, industry=industry)]
    elif not rules:
        # 导进「公司知识」的：标题开头像标准编号的参考资料顺手放进行业通识，照收、说一句（同「从文件导入」认出国标封面）
        from bll.knowledge.model import auto_industry, is_industry, is_rule

        if not owner:
            for page in pages:
                auto_industry(page)
        mine = [p for p in pages if not is_rule(p)]
        moved = sum(1 for p in mine if is_industry(p))
        if moved:
            # 岗位用不了「行业通识」的人：那几页标准不导（2026-11-08 终审，同拖进来、「从文件导入」认出是标准的那一道）
            from bll.knowledge.doc_digest import industry_refusal

            refused_why = industry_refusal()
            if refused_why:
                mine = [p for p in mine if not is_industry(p)]
                refused_n, moved = moved, 0
    else:
        mine = [p for p in pages if listing.belongs(p, rules, industry=industry)]
    other = len(pages) - len(mine) - refused_n
    _kept, _skipped, said = store.import_pages(conn, mine, owner=owner, status="pending", updated_by=who)
    if not rules:
        # 只给这一次真存进去的页设分类（`db_id` 有值；同名被跳过的页带着假 id，`classify.ref_of` 也不认它）
        saved = [p for p in mine if getattr(p, "db_id", None) is not None]
        note = _apply_labels(conn, saved, labels, block_of, folder_id=folder_id, who=who)
        if note:
            said += " " + note
    if moved:
        said += f" 其中 {moved} 页是标准，放进了行业通识。"
    if refused_n:
        said += f" 另有 {refused_n} 页是标准，没导：{refused_why}。"
    if other:
        said += f" 另有 {other} 条不是{noun_of(rules, industry)}，没收。"
    if problems:
        said += " 有几条没进来：" + "；".join(problems)
    return said


def _may_attach(conn, row) -> bool:
    """`.erpfkb.md` 文件头里记着的那份原件（按 sha 找到的知识库原件那一行），导入的人能不能把它挂到新存的页上（2026-11-08 终审）：
    他本来就看得见（`hidden_file_ids`），或者那一行没有任何一页知识页引用（孤儿：页删了、原件行留着，同样内容再导入认回来）。
    **被别人的页引用着、他又看不见的不挂**：文件头是谁都能手写的，原先只要知道一个 sha（别人导出的文件头里、原件格悬停的对象键里
    都有），导一份手写的文件就能把别人个人页上的原件挂到自己的页上、从此读得到；导成公司共享的页，有「公司知识」的人人都读得到。
    判不出一律不挂（往紧的方向错：少挂一份原件，页照导）。"""
    from bll.knowledge.store import TABLE
    from bll.store.customer_overview import hidden_file_ids

    try:
        rid = int(row["id"])
        if not hidden_file_ids(conn, [rid], rows=[row]):
            return True
        used = conn.execute(f"SELECT id FROM {TABLE} WHERE file_id = ? LIMIT 1", (rid,)).fetchone()
    except Exception as exc:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).warning("判不出这份原件能不能挂：%s: %s", type(exc).__name__, exc)
        return False
    return used is None


def _apply_labels(conn, saved, labels: dict, block_of: dict, *, folder_id=None, who: str) -> str:
    """`.erpfkb.md` 导进来、真存进库的那几页设分类（计划第八节）：文件头那一行按块号配；文件夹照路径找，
    有「维护知识库」的缺的那几层补建、没有的只放进已有的；标签照导入的口径截；原件指纹同一家公司里有这一份原件就挂上、
    记进分类行（没有就不记）。文件头没写这一页的放进 `folder_id`（选中的文件夹）。表没建就什么都不做（不说话）。
    回截掉标签那一句（别的情形空串）。"""
    from bll.auth import caps
    from bll.knowledge import classify
    from bll.knowledge import store as kstore
    from bll.store import stores

    if not saved or (not labels and not folder_id):
        return ""
    shelf = classify.load(conn)
    if not shelf.ok:
        return ""
    try:
        can_create = caps.has(caps.KB_EDIT)
    except Exception:  # noqa: BLE001 - 判不出就当没有（只放进已有的）
        can_create = False
    # 标签照哪一份写法：这一批共用一份（他看得见的那几页上的，`classify.vocabulary`）
    known = classify.vocabulary(conn, shelf) if any((lab or {}).get("tags") for lab in labels.values()) else []
    notes: list[str] = []
    for page in saved:
        lab = labels.get(block_of.get(id(page)))
        if lab and lab.get("slug") and lab["slug"] != page.slug:
            # 块号上的那一页不是写这一条时那一页（收到的人手删、手挪过 `##` 块）：整条不用（终审，`pagefile` 文件头）
            lab = None
        sec = classify.section_of(page)
        fid = 0
        if lab and lab.get("folder"):
            got = shelf.resolve_path(sec, lab["folder"])
            if got is None and can_create:
                got, _said = classify.ensure_path(conn, sec, lab["folder"], create=True, updated_by=who, shelf=shelf)
            fid = int(got or 0)
        elif folder_id:
            fid = int(folder_id)
        sha, name = "", ""
        # 原件只认带着 slug 的那一条（对上了是这一页）；没写 slug 的老文件照配文件夹与标签、不挂原件
        orig = ((lab or {}).get("orig") or {}) if (lab or {}).get("slug") else {}
        if orig.get("sha256"):
            try:
                row = stores.find_kb_original(conn, orig["sha256"])
            except Exception:  # noqa: BLE001 - 读不出就当没有这份原件
                row = None
            if row is not None and _may_attach(conn, row):
                n, _said = kstore.set_file(conn, [page.db_id], int(row["id"]), gate=False)
                if n:
                    sha, name = str(row["sha256"]), str(orig.get("name") or "")
        tags = list((lab or {}).get("tags") or ())
        note = classify.label_new(conn, [page], folder_id=fid, tags=tags, orig_sha256=sha, orig_name=name,
                                  updated_by=who, known=known)
        known = list(known) + tags            # 同一批里前面那几页的写法也算（后面的照前面的写）
        if note and note not in notes:
            notes.append(note)
    return " ".join(notes)


def _known_said(conn, match, path, *, sha: str, who: str, heal: bool = True) -> str:
    """「从文件导入」认上了已有的页（`originals.match_existing`）：缺原件的补上（③ 要「维护知识库」），一页都不另存。"""
    from bll.knowledge import originals

    page = match.page
    name = Path(path).name
    head = f"「{name}」：已有「{page.title}」（编号 {page.db_id}）"
    if not heal:
        return head + "。"
    healed, note, _fid = originals.heal(conn, match, path, name=name, sha=sha, updated_by=who)
    return head + ("，补上了原件。" if healed else "。") + note


def import_document(conn, path, *, industry: bool = False, owner: str = "", who: str,
                    folder_id: int | None = None, heal: bool = True) -> str:
    """一份 PDF / Word 资料 → 一页「参考资料」，放进公司库（待确认，同「从文件导入」的口径）。

    2026-11-08：导之前先看这一份导没导过（`originals.match_existing` 的四条认法；①②③ 读之前、④ 读完全文之后），
    认上了只补原件、一页都不另存——这就是界面里批量补原件的办法（文件框能多选）；没认上照原来那样存，存成了再登记原件、
    挂上（只改 file_id）、放进 `folder_id`（认出是标准、进了行业通识的那一页和公司知识的文件夹不在一棵树上，落「未分类」）。"""
    from bll.knowledge import classify, originals, store
    from bll.knowledge.doc_import import from_file
    from bll.knowledge.model import is_industry, is_internal_standard, tag_industry

    p = Path(path)
    try:
        sha = originals.content_sha(p)
    except OSError as exc:
        return f"读不出这份文件：{errtext.said(exc)}"
    match, why = originals.match_existing(conn, owner="" if industry else str(owner or ""), sha=sha, name=p.name,
                                          steps=(originals.FINGERPRINT, originals.ORIGINAL, originals.FILENAME))
    if why:
        return why
    if match is not None:
        return _known_said(conn, match, p, sha=sha, who=who, heal=heal)
    got = from_file(path)
    if not got.ok or got.page is None:
        return got.note
    if industry:
        tag_industry(got.page)                # 导进「行业通识」页签的一律算行业通识（2026-10-26）
    is_std = is_industry(got.page)            # 公司知识页签里认出国标封面的，`doc_import` 已经打上了标签
    if is_std:
        # 要进「行业通识」而这个人的岗位用不了那一段：不导、说一句（2026-11-08 终审，同 `doc_digest.import_item`）
        from bll.knowledge.doc_digest import STANDARD_REFUSED_SAID, industry_refusal

        refused = industry_refusal()
        if refused:
            return STANDARD_REFUSED_SAID.format(name=p.name, why=refused)
    is_internal = is_internal_standard(got.page)   # 标题像内控标准的（2026-11-08，`model.looks_like_internal`）：公司共享
    owner_eff = "" if (is_std or is_internal) else str(owner or "")
    # ④ 认这一页**真会用的** slug（认出封面的国标按标准号起，不是照标题起的：2026-11-08 复核，照标题现算的那一个
    # 永远对不上老国标页，`import_pages` 随即按同名跳过、原件一份都挂不上）
    same, why = originals.match_existing(conn, owner=owner_eff, sha=sha, name=p.name, title=got.page.title,
                                         body=got.page.body, steps=(originals.SAME_TEXT,), slugs=(got.page.slug,))
    if why:
        return why
    if same is not None:
        return _known_said(conn, same, p, sha=sha, who=who, heal=heal)
    _kept, _skipped, said = store.import_pages(conn, [got.page], owner=owner_eff, status="pending", updated_by=who)
    said = got.note + said
    if got.warnings:
        # 读成了、但有一截没进来的事实（PowerPoint 只有图的几页，2026-12-02；按意思并段算不了向量）
        said += " " + "；".join(got.warnings) + "。"
    if got.page.db_id is not None:
        # 先存页、后登记原件：这一次真存进去了才登记，页没存进去不留孤儿行
        fid, note = originals.register(conn, p, name=p.name, sha=sha)
        attached = False
        if fid is not None:
            n, _said = store.set_file(conn, [got.page.db_id], fid, gate=False)
            attached = n > 0
        classify.label_new(conn, [got.page], folder_id=folder_id or 0, orig_sha256=sha if attached else "",
                           orig_name=p.name if attached else "", updated_by=who)
        if note:
            said += " " + note
    if is_std and not industry:
        said += " 这一份是标准，放进了行业通识。"
    elif is_internal:
        said += " 这一份是内控标准。"
    return said


__all__ = [
    "FILE_SOURCE_SAID", "ConflictInput", "Hit", "caps_for", "confirm_now", "confirm_pages", "conflict_cell",
    "conflict_note", "delete_question", "delete_rows", "dismiss", "draft_merge", "editing_line", "editor_choices",
    "file_pages_said", "fp_of", "gather", "guard_page", "hide_pages", "history_items", "history_rule", "import_document",
    "import_file", "inbox_readout", "is_program", "judge_keys", "judge_plan", "key_of", "merge_keep", "move_section",
    "open_findings", "owner_name", "page_from_fields", "page_from_row", "pair_view", "readout", "reject_pages",
    "reject_question", "related_hits", "resolve", "rollback", "section_ids", "snapshot_said", "store_of", "store_page",
    "tag", "use_merge", "who_label", "workbench_text",
    "MENU_BACK_TO_SHIPPED", "MENU_HIDE_WITH_SHIPPED", "MENU_TO_COMPANY", "MENU_TO_INDUSTRY", "section_menu_name",
    "shipped_edit", "shipped_menu", "MENU_TO_INTERNAL", "MENU_FROM_INTERNAL", "internal_menu", "mark_internal",
    # 2026-11-08 知识库文件夹、标签与原件
    "Saved", "same_content", "save_labelled", "import_question", "folder_delete_question", "tag_drop_question",
    "MENU_TO_FOLDER", "MENU_ADD_TAG", "MENU_REMOVE_TAG", "MENU_NEW_FOLDER", "MENU_NEW_SUB", "MENU_RENAME",
    "MENU_DEL_FOLDER", "MENU_TAG_DROP", "MENU_SORT",
]
