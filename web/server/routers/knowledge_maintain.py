"""知识库「AI 规矩」「公司知识」「行业通识」三个页签的维护（2026-10-27 网页版第 7 期），照电脑版 `activity/knowledge_pages_panel.py`
+ `activity/rule_conflict_window.py` + `activity/dict_activity.py` 拖文件进来那一段。

列表在 `web/server/routers/knowledge.py`（第 1 期，`rows_for`）；这里是人点的那几下：
- 新增 / 改一条（编辑小窗）：拼那一页 `maintain.page_from_fields`，规则让 AI 定阶段与级别（`maintain.judge_keys`，会打网，
  所以存这一下是后台任务），交给写入口 `maintain.store_page`；冲突对照窗里存的、有「审核确认」的当场生效（同电脑版拍板）；
- 确认 / 驳回 / 关掉（公司知识多一个「连随程序发的一起关」）/ 删除（先回问句，带 `confirm` 才做）/ 放进或放回行业通识；
- 历史版本与回滚、二选一、「不算冲突」、写合并稿（后台任务）与用合并稿、AI 体检（后台任务，结果进体检缓存，列表下一次就摆上）；
- 从文件导入（`.erpfkb.md`，公司知识 / 行业通识还收 PDF / Word）、拖文件进来（`doc_digest.import_all`，后台任务）、导出给别人。
写库与权限的闸全在 `bll/rules/store` / `bll/knowledge/store`（`bll/auth/caps.py`），说那一句全在 `bll/knowledge/maintain.py`，
两边一道闸、一句话。灰着的键不说为什么（铁律 12），不说 AI 怎么干的活（2026-10-15）。

2026-11-08 文件夹、标签与原件（`bll/knowledge/classify.py` / `originals.py`）：
- 编辑小窗多交文件夹的选项、标签的词表（只算他看得见的那几页上的，`classify.vocabulary`）、这一页现在在哪个文件夹、带哪些标签、
  挂着的原件（看得见才交编号）；存走 `maintain.save_labelled`（两边共用：内容与分类都没变说「没有改动」，只改了分类不退回待确认）；
- 拖进来 / 从文件导入带上树上选中的那个文件夹（`folder_id`；全部 / 未分类 = 不指定，落「未分类」）；「从文件导入」改成后台任务
  （同拖进来；PDF / Word 要读全文、登记原件）；两种导入任务的尾巴上补传一轮原件（`knowledge.sweep_originals`）。
文件夹的建 / 改名 / 删、放进文件夹、加 / 去标签、补上原件、整理分类在 `web/server/routers/knowledge_classify.py`。
"""

from __future__ import annotations

import threading

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from web.server.db import bad_request, forbidden, not_found, open_conn
from web.server.deps import WRITABLE, WebUser, current_user
from web.server.features import require_feature

# 岗位用不了「知识库」这一页的人（2026-11-02）：整个 router 403；每一段再过 `require_tab`（含 `kb.<段>`）
router = APIRouter(dependencies=[Depends(require_feature("kb"))])

#: 写好的合并稿：{(这个人, 一边, 另一边): Merged}——「用合并稿」只认眼前这一对写好的那一份
_MERGES: dict = {}
_MERGES_LOCK = threading.Lock()
#: 正在体检的那几批（这一家厂一份，同电脑版 `_checking`：这一批还在查时多选确认一条都不确认）
_AUDITS: dict = {}
_AUDITS_LOCK = threading.Lock()


class SaveBody(BaseModel):
    tab: str = "pages"
    edit_id: str = ""
    fields: dict = {}
    #: 冲突对照窗里存的：有「审核确认」的当场生效（用户 2026-10-12 拍板「有审核权限就存即生效」）
    confirm_now: bool = False
    #: 文件夹（2026-11-08，公司知识 / 行业通识）：编号，0 = 未分类；None = 那一格没摆、不动（两张表没建、AI 规矩）
    folder_id: int | None = None
    #: 标签：几个标签；None = 那一格没摆、不动
    tags: list[str] | None = None


class IdsBody(BaseModel):
    tab: str = "pages"
    ids: list = []
    confirm: bool = False
    with_shipped: bool = False
    #: 删除：右键「从列表中删除」（2026-11-05，同电脑版 install_row_menu 的 on_delete）——问「从列表中删除选中的 N 条规则 /
    #: 知识页？」、文件里的条目也先问再照实说删不了；不给 = 「删除选中」那颗键（问「删除选中的 N 页公司知识？」）
    menu: bool = False
    #: 「设为内控标准」（True）/「不再当内控标准」（False），只给 `knowledge/internal`（2026-11-08）
    internal: bool = True


class PairBody(BaseModel):
    a: str
    b: str
    keep_first: bool = True


class RollbackBody(BaseModel):
    id: str
    version: int


class ImportBody(BaseModel):
    tab: str = "pages"
    tokens: list = []
    owner: str = ""
    #: 树上选中的那个文件夹（2026-11-08）：None / 0 = 不指定，落「未分类」
    folder_id: int | None = None


class DropBody(BaseModel):
    tab: str = "pages"
    tokens: list = []
    files: list = []
    #: 同 `ImportBody.folder_id`：拖到页面上 = 树上选中的那一格，拖到树上某一格 = 那一格
    folder_id: int | None = None


class ReadoutBody(BaseModel):
    tab: str = "skills"
    edit_id: str = ""
    fields: dict = {}


def _rules(tab: str) -> bool:
    return tab == "skills"


def _industry(tab: str) -> bool:
    return tab == "industry"


def _check_tab(tab: str) -> None:
    if tab not in ("skills", "pages", "industry"):
        raise bad_request("认不得这一页。")
    from web.server.routers.knowledge import require_tab

    require_tab(tab)          # 看不到公司知识库 / AI 规则的人（2026-11-01 权限管理）


def _pages_by_id(tab: str) -> dict:
    """这一页签上（不筛）的每一条：编号 → 那一页。"""
    from web.server.routers.knowledge import rows_for

    rows, _said = rows_for(tab)
    return {str(p.id): p for p in rows}


def _picked(tab: str, ids) -> list:
    """浏览器交来的那几条（按编号认，认不出的丢掉）。"""
    by_id = _pages_by_id(tab)
    return [by_id[str(i)] for i in ids or [] if str(i) in by_id]


def _who() -> str:
    from bll.knowledge import maintain

    return maintain.who_label()


#: 知识导入的那两种后台任务（拖进来、从文件导入）：一个人同时只跑一件（同一份文件并着导两次会多出一份）
IMPORT_KINDS = ("knowledge_drop", "knowledge_import")


def _import_busy(state, user) -> bool:
    return any(j.kind in IMPORT_KINDS and j.state not in ("done", "error", "stopped") for j in state.jobs.list(user.key))


def _folder_arg(folder_id) -> int | None:
    """浏览器交来的文件夹：正整数才算选了一个，别的（None、0、负数）都是「不指定」（落未分类）。"""
    try:
        fid = int(folder_id) if folder_id is not None and not isinstance(folder_id, bool) else 0
    except (TypeError, ValueError):
        fid = 0
    return fid if fid > 0 else None


def _folder_path(tab: str, folder_id) -> str:
    """这一页签（= 这一棵树）上那个文件夹的路径（「工艺 / 钢化」）；不在、在另一棵树上、表没建、读不出都是空串。"""
    fid = _folder_arg(folder_id)
    if fid is None or tab not in ("pages", "industry"):
        return ""
    from bll.knowledge import classify

    try:
        with open_conn() as conn:
            shelf = classify.load(conn)
    except Exception:  # noqa: BLE001 - 问句里少一个文件夹名不该拦住导入
        return ""
    f = shelf.folders.get(fid) if shelf.ok else None
    return shelf.path_text(fid) if f is not None and f.section == tab else ""


def _classify_editor(tab: str, page) -> dict:
    """编辑小窗那三格（2026-11-08，公司知识 / 行业通识）：文件夹的选项（平铺的路径）、标签的词表（他看得见的那几页上的，
    `classify.vocabulary`）、这一页现在在哪、带哪些标签、改不改得动（`classify.can_label`；新的一页人人可）、挂着的原件
    （`originals.describe`：看得见才交编号；那一格的字与悬停照 `originals.cell` / `cloud_text`）、能不能补上 / 换一份。
    两张表没建：`classify_ok` 为假，浏览器不摆文件夹 / 标签两格（原件照常）。读不出不拦编辑小窗。"""
    out = {"classify_ok": False, "folders": [], "vocabulary": [], "folder_id": 0, "tags": [], "can_label": False,
           "original": None, "original_cell": "", "original_tip": "", "can_attach": False}
    if tab not in ("pages", "industry"):
        return out
    from bll.knowledge import classify, originals
    from web.server.routers.knowledge import original_json

    try:
        with open_conn() as conn:
            shelf = classify.load(conn)
            if shelf.ok:
                out["classify_ok"] = True
                out["folders"] = [{"key": int(fid), "label": path} for fid, path in shelf.choices(tab)]
                out["vocabulary"] = classify.vocabulary(conn, shelf, section=tab)
            if page is not None and page.db_id is not None:
                orig = originals.describe(conn, [page], shelf=shelf).get(str(page.id))
                out["original"] = original_json(orig)
                out["original_cell"] = originals.cell(orig)
                out["original_tip"] = originals.cloud_text(orig)
                out["can_attach"] = classify.can_label([page])
    except Exception:  # noqa: BLE001 - 分类与原件读不出：那几格不摆，编辑小窗照开
        import logging

        logging.getLogger(__name__).exception("编辑小窗的文件夹 / 标签 / 原件没读成")
        return out
    if page is None:
        out["can_label"] = True                   # 新的一页：分类跟着存一次写好（`classify.label_new`，人人可）
    elif shelf.ok:
        out["folder_id"] = int(shelf.folder_of(page))
        out["tags"] = list(shelf.tags_of(page))
        out["can_label"] = classify.can_label([page])
    return out


@router.get("/knowledge/editor")
def editor(tab: str = "skills", edit_id: str = "", user: WebUser = Depends(current_user)) -> dict:
    """编辑小窗那几格的选项（`maintain.editor_choices`）、能不能存、收件规则的六行骨架、开关；给了编号再交它的历史有没有、
    等审改法与生效那一版的对比、冲突那个框（二选一 / 不算冲突 / 合并稿）摆什么。"""
    from bll.inbox import actions, policy
    from bll.knowledge import maintain
    from bll.knowledge.model import is_inbox_rule

    _check_tab(tab)
    rules = _rules(tab)
    page = _pages_by_id(tab).get(edit_id) if edit_id else None
    out = {"choices": maintain.editor_choices(rules, inbox_on=actions.rules_on(),
                                              keep_inbox=bool(page is not None and rules and is_inbox_rule(page))),
           "caps": maintain.caps_for(rules), "skeleton": policy.skeleton() if rules else "",
           "owner": maintain.owner_name(), "history": False, "workbench": "", "pair": None,
           "customers": _customer_names(tab),
           # 文件夹、标签与原件（2026-11-08）：只在公司知识 / 行业通识
           **_classify_editor(tab, page)}
    if page is not None and rules:
        from web.server.routers.knowledge import conflicts_for, rows_for

        rows, _said = rows_for(tab)
        out["workbench"] = maintain.workbench_text(page, rows, rules=True)
        follow = {}
        try:
            from bll.rules import store as rules_store

            with open_conn() as conn:
                follow, _w = rules_store.follow_slots(conn, maintain.owner_name())
        except Exception:  # noqa: BLE001 - 读不出就当没有历史（少一颗键，别的照常）
            follow = {}
        out["history"] = maintain.history_rule(page, follow) is not None
        out["pair"] = _pair_json(page, *conflicts_for(maintain.owner_name())[:2], user=user)
    return out


def _customer_names(tab: str) -> list:
    """「客户」那一格打几个字下面列出来的名册（数据，2026-11-05，同电脑版 `_load_customer_names`：
    `customer_overview.customer_choices`，按包含、不分大小写比在浏览器上做）。只给公司知识那一页（规则与行业通识没有这一格）；
    读不出就是空的——下拉少几个名字不该挡住编辑小窗。"""
    if tab != "pages":
        return []
    try:
        from bll.store import customer_overview

        with open_conn() as conn:
            return list(customer_overview.customer_choices(conn))
    except Exception:  # noqa: BLE001 - 名册只是帮人少打几个字
        import logging

        logging.getLogger(__name__).exception("客户名册没读成")
        return []


def _pair_json(page, inp, findings, *, user) -> dict | None:
    """冲突那个框（`maintain.pair_view`）+ 对照窗要的两栏（打架的那一句、那一栏能不能改、那一行数据）。"""
    from bll.knowledge import maintain

    if inp is None:
        return None
    related = maintain.related_hits(page.id, inp.program, findings)
    if not related:
        return None
    others = []
    for h in related:
        other = inp.pages.get(h.other)
        if other is None:
            continue
        quote_left, quote_right = maintain.hit_quotes(h, page.id)
        others.append({"id": str(other.id), "title": other.title, "body": other.body, "why": maintain.hit_why(h),
                       "kind": h.kind, "by": h.by, "editable": maintain.pane_editable(other),
                       "meta": maintain.pane_meta(other), "quote_left": quote_left, "quote_right": quote_right,
                       "guard": str(other.id).startswith("guard:")})
    if not others:
        return None
    h = related[0]
    other = inp.pages.get(h.other)
    with _MERGES_LOCK:
        merged = _MERGES.get((user.key, str(page.id), str(other.id))) or _MERGES.get((user.key, str(other.id), str(page.id)))
    draft = (page, other, merged) if merged is not None else None
    view = maintain.pair_view(page, other, h, len(related), draft)
    view.pop("draft", None)
    return {**view, "a": str(page.id), "b": str(other.id), "left_editable": maintain.pane_editable(page),
            "left_meta": maintain.pane_meta(page), "others": others, "title": maintain.CONFLICT_TITLE,
            "merge": {"title": merged.title, "body": merged.body} if merged is not None and merged.ok else None}


@router.post("/knowledge/readout")
def readout(body: ReadoutBody, user: WebUser = Depends(current_user)) -> dict:
    """编辑小窗里正文下面那一行（收件规则：程序读到的那一句；程序执行的规则：参数），随人敲的字现读。"""
    from bll.knowledge import maintain

    _check_tab(body.tab)
    rules = _rules(body.tab)
    row = _pages_by_id(body.tab).get(body.edit_id) if body.edit_id else None
    page = maintain.page_from_fields(body.fields, edit_id=body.edit_id, row=row, rules=rules,
                                     industry=_industry(body.tab))
    return {"readout": maintain.readout(page, rules=rules), "title": page.title}


@router.post("/knowledge/save", dependencies=WRITABLE)
def save(body: SaveBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """存一条（后台任务：规则存之前让 AI 定阶段与级别，几秒）。做完交回 {result, ok, id}——`id` 是存下的那一条的新编号。
    公司知识 / 行业通识连同文件夹与标签一起存（`maintain.save_labelled`，两边共用：内容与分类都没变说「没有改动」、只改了分类
    只存分类、不退回待确认；只存了分类时不当场确认、不刷本机快照——装配与快照里没有分类）。"""
    from bll.knowledge import maintain

    _check_tab(body.tab)
    rules, industry = _rules(body.tab), _industry(body.tab)
    row = _pages_by_id(body.tab).get(body.edit_id) if body.edit_id else None
    if body.edit_id and row is None:
        raise not_found("这一条已经不在列表里了。")
    if row is not None and maintain.is_program(row, rules=rules):
        raise bad_request("这一条由程序执行，在这里改不了。")
    page = maintain.page_from_fields(body.fields, edit_id=body.edit_id, row=row, rules=rules, industry=industry)
    if not page.title.strip():
        raise bad_request("标题空着。")
    if row is not None and body.confirm_now and (page.title, page.body.strip()) == (row.title, row.body.strip()):
        return {"job": "", "result": f"「{row.title}」没有改动，没有存。", "ok": False}
    fallback, ask = maintain.judge_plan(page, row, rules=rules)
    who = _who()
    review = maintain.can("KB_REVIEW")
    state = request.app.state.brain
    folder_id = None if rules or body.folder_id is None else max(0, int(body.folder_id))
    tags = None if rules or body.tags is None else [str(t) for t in body.tags]

    def work(job) -> dict:
        from bll.store import db

        if ask:
            maintain.judge_keys(page, fallback, should_stop=job.should_stop)
        conn = db.connect()
        try:
            saved = maintain.save_labelled(conn, page, body.edit_id, row=row, folder_id=folder_id, tags=tags,
                                           rules=rules, who=who)
            said = saved.said
            if saved.ok and saved.content:
                if body.confirm_now and review:
                    said = maintain.confirm_now(conn, page, said, rules=rules, edit_id=body.edit_id, who=who)
                said = (said + " " + maintain.snapshot_said(conn)).strip()
        finally:
            conn.close()
        return {"result": said, "ok": bool(saved.ok), "id": str(page.id or (row.id if row is not None else ""))}

    return {"job": state.jobs.submit(user.key, "knowledge_save", work, heavy=bool(ask)).id}


def _with_conn(fn):
    with open_conn() as conn:
        return fn(conn)


@router.post("/knowledge/confirm", dependencies=WRITABLE)
def confirm(body: IdsBody, user: WebUser = Depends(current_user)) -> dict:
    """确认选中的（2026-10-04 拍板）：多选时冲突那一列有字的不确认、这一批还在体检时一条都不确认；只选一条照确认。"""
    from bll.knowledge import maintain
    from bll.knowledge.sources import current_owner_name
    from web.server.routers.knowledge import conflicts_for

    _check_tab(body.tab)
    rules = _rules(body.tab)
    pages = _picked(body.tab, body.ids)
    if not pages:
        return {"result": f"没有选中{maintain.unit_word(rules)}。", "ok": False}
    in_db = [p for p in pages if p.db_id is not None]
    held: list = []
    if rules and len(in_db) > 1:
        inp, findings, audited = conflicts_for(current_owner_name())
        with _AUDITS_LOCK:
            checking = any(_AUDITS.values())
        if checking and not audited:
            return {"result": "这一批还在查冲突，这一次没确认。", "ok": False}
        if inp is not None:
            held = [p for p in in_db if p.status != "confirmed"
                    and maintain.related_hits(p.id, inp.program, findings)]
    if [p for p in in_db if p not in held]:
        said = _with_conn(lambda conn: maintain.confirm_pages(conn, pages, rules=rules, who=_who(), held=held))
    else:
        said = maintain.confirm_pages(None, pages, rules=rules, who=_who(), held=held)
    return {"result": said, "ok": True}


@router.post("/knowledge/reject", dependencies=WRITABLE)
def reject(body: IdsBody, user: WebUser = Depends(current_user)) -> dict:
    """驳回选中的待确认提议（要「审核确认」）。不带 `confirm` 先回问句（同电脑版先问一句）。"""
    from bll.knowledge import maintain

    _check_tab(body.tab)
    rules = _rules(body.tab)
    pages = _picked(body.tab, body.ids)
    if not pages:
        return {"result": f"没有选中{maintain.unit_word(rules)}。", "ok": False}
    if not any(p.db_id is not None for p in pages):
        return {"result": maintain.reject_pages(None, pages, rules=rules, who=_who()), "ok": False}
    ask = maintain.reject_question(pages)
    if ask and not body.confirm:
        return {"ask": ask, "title": "确认驳回", "ok_text": "驳回"}
    said = _with_conn(lambda conn: maintain.reject_pages(conn, pages, rules=rules, who=_who()))
    return {"result": said, "ok": True}


@router.post("/knowledge/hide", dependencies=WRITABLE)
def hide(body: IdsBody, user: WebUser = Depends(current_user)) -> dict:
    """关掉选中的（库里那几条照 store 的关掉那道闸；文件里的另存一行「已关掉」盖住它）。"""
    from bll.knowledge import maintain

    _check_tab(body.tab)
    rules = _rules(body.tab)
    pages = _picked(body.tab, body.ids)
    if not pages:
        return {"result": f"没有选中{maintain.unit_word(rules)}。", "ok": False}
    said = _with_conn(lambda conn: maintain.hide_pages(conn, pages, rules=rules, who=_who(),
                                                       with_shipped=bool(body.with_shipped and not rules)))
    return {"result": said, "ok": True}


@router.post("/knowledge/delete", dependencies=WRITABLE)
def delete(body: IdsBody, user: WebUser = Depends(current_user)) -> dict:
    """删除选中的（要「维护 AI 规则」/「维护知识库」）。不带 `confirm` 先回问句；文件里的条目删不了，照实说。"""
    from bll.knowledge import maintain

    _check_tab(body.tab)
    rules = _rules(body.tab)
    pages = _picked(body.tab, body.ids)
    if not pages:
        # 同确认 / 驳回 / 关掉那三条（2026-11-26 查点了没反应的键：原先回空串，页上一个字都没有）
        return {"result": f"没有选中{maintain.unit_word(rules)}。", "ok": False}
    ids = [maintain.key_of(p, rules) for p in pages if p.db_id is not None]
    in_files = [p for p in pages if p.db_id is None]
    if body.menu:
        # 右键那一条路（电脑版 table_menu._delete → 面板 menu_delete）：先问，问过再交给 `maintain.delete_rows`
        # （行 dict 带 "id" 与 "source"：库里的删、文件里的照实说删不了）
        from bll.store.folder_actions import delete_rows_question

        if not body.confirm:
            return {"ask": delete_rows_question(len(pages), "规则" if rules else "知识页"),
                    "title": "确认删除", "ok_text": "删除"}
        rows = [{"id": maintain.key_of(p, rules), "source": p.source} for p in pages]
        if not ids:
            return {"result": maintain.delete_rows(None, rows, rules=rules, who=_who()), "ok": False}
        said = _with_conn(lambda conn: maintain.delete_rows(conn, rows, rules=rules, who=_who()))
        return {"result": said, "ok": True}
    if not ids:
        return {"result": f"{maintain.file_pages_said(in_files, unit=maintain.unit_of(rules))}删不了。", "ok": False}
    if not body.confirm:
        return {"ask": maintain.delete_question(len(ids), rules=rules, industry=_industry(body.tab)),
                "title": "确认删除", "ok_text": "删除"}
    said = _with_conn(lambda conn: maintain.delete_rows(conn, [{"id": i} for i in ids], rules=rules, who=_who()))
    if in_files:
        said += f" 另外{maintain.file_pages_said(in_files, unit=maintain.unit_of(rules))}删不了。"
    return {"result": said, "ok": True}


@router.post("/knowledge/section", dependencies=WRITABLE)
def section(body: IdsBody, user: WebUser = Depends(current_user)) -> dict:
    """「放进行业通识」（公司知识页签）/「放回公司知识」（行业通识页签）：库里的、公司共享的参考资料（`store.set_industry`）。"""
    from bll.knowledge import maintain

    if body.tab not in ("pages", "industry"):
        raise bad_request("认不得这一页。")
    ids = maintain.section_ids(_picked(body.tab, body.ids))
    if not ids:
        raise bad_request("选中的不是能挪的参考资料。")
    said = _with_conn(lambda conn: maintain.move_section(conn, ids, to_industry=body.tab == "pages", who=_who()))
    return {"result": said, "ok": True}


@router.post("/knowledge/internal", dependencies=WRITABLE)
def internal(body: IdsBody, user: WebUser = Depends(current_user)) -> dict:
    """「设为内控标准 / 不再当内控标准」（公司知识页签，2026-11-08）：库里的、公司共享的参考资料（`store.set_internal`，
    收件箱拿内控标准比客户加工要求）。"""
    from bll.knowledge import maintain

    if body.tab != "pages":
        raise bad_request("认不得这一页。")
    ids = maintain.section_ids(_picked(body.tab, body.ids))
    if not ids:
        raise bad_request("选中的不是能设成内控标准的参考资料。")
    said = _with_conn(lambda conn: maintain.mark_internal(conn, ids, internal=bool(body.internal), who=_who()))
    return {"result": said, "ok": True}


# ---------------------------------------------------------------- 历史版本

def _history_rid(page_id: str):
    from bll.knowledge import maintain
    from bll.rules import store as rules_store

    page = _pages_by_id("skills").get(page_id)
    if page is None:
        raise not_found("这一条已经不在列表里了。")
    with open_conn() as conn:
        follow, _w = rules_store.follow_slots(conn, maintain.owner_name())
    rid = maintain.history_rule(page, follow)
    if rid is None:
        raise not_found("这一条还没有历史版本。")
    return rid


@router.get("/knowledge/history")
def history(id: str, user: WebUser = Depends(current_user)) -> dict:  # noqa: A002 - 地址里就叫 id
    """这一条的每一版：生效过、又不是现在生效的那一版能回滚（要「审核确认」）。"""
    from bll.knowledge import maintain

    rid = _history_rid(id)
    items, said = _with_conn(lambda conn: maintain.history_items(conn, rid, review=maintain.can("KB_REVIEW")))
    return {"items": [{"id": int(v), "label": label, "can": bool(ok)} for v, label, ok in items], "result": said}


@router.post("/knowledge/rollback", dependencies=WRITABLE)
def rollback(body: RollbackBody, user: WebUser = Depends(current_user)) -> dict:
    from bll.knowledge import maintain

    rid = _history_rid(body.id)
    ok, said = _with_conn(lambda conn: maintain.rollback(conn, rid, int(body.version), who=_who()))
    return {"result": said, "ok": bool(ok)}


# ---------------------------------------------------------------- 冲突：体检、二选一、不算冲突、合并稿

@router.post("/knowledge/audit", dependencies=WRITABLE)
def audit(request: Request, user: WebUser = Depends(current_user)) -> dict:
    """规则体检（后台任务，一次强模型调用；按内容缓存，列表下一次就摆上）。只给有「审核确认」的人（同电脑版）。"""
    from bll.knowledge import maintain

    if not maintain.can("KB_REVIEW"):
        raise bad_request("没有审核确认的权限。")
    owner = maintain.owner_name()
    state = request.app.state.brain
    with _AUDITS_LOCK:
        for job_id, running in list(_AUDITS.items()):
            if running:
                return {"job": job_id}

    def work(job) -> dict:
        from bll.rules import audit as rule_audit
        from bll.store import db

        conn = db.connect()
        try:
            inp = maintain.gather(conn, owner)
        finally:
            conn.close()
        try:
            report = rule_audit.run(inp.live, inp.pending, guards=inp.guards, should_stop=job.should_stop)
        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面不说 AI 怎么干的活（2026-10-15）
            import sys

            print(f"[rule-audit] 体检出错: {exc!r}", file=sys.stderr, flush=True)
            return {"ok": False}
        finally:
            with _AUDITS_LOCK:
                _AUDITS[job.id] = False
        return {"ok": bool(report.ok)}

    job = state.jobs.submit(user.key, "rule_audit", work, heavy=True)
    with _AUDITS_LOCK:
        _AUDITS.clear()
        _AUDITS[job.id] = True
    return {"job": job.id}


def _pair(body: PairBody):
    """浏览器交来的那一对：重读这一次体检要看的、找回那一处冲突（`Hit`）。"""
    from bll.knowledge import maintain
    from web.server.routers.knowledge import conflicts_for

    inp, findings, _audited = conflicts_for(maintain.owner_name())
    if inp is None:
        raise not_found("这一对已经不在了。")
    a = inp.pages.get(body.a) or _pages_by_id("skills").get(body.a)
    hit = next((h for h in maintain.related_hits(body.a, inp.program, findings) if h.other == body.b), None)
    b = inp.pages.get(body.b)
    if a is None or b is None or hit is None:
        raise not_found(maintain.NO_LONGER_TEXT)
    return inp, findings, a, b, hit


@router.post("/knowledge/resolve", dependencies=WRITABLE)
def resolve(body: PairBody, user: WebUser = Depends(current_user)) -> dict:
    """二选一（要「审核确认」）：留下点的那一条，另一条驳回（待确认的提议）或关掉（已经生效的）。与护栏相反的那一种不给。"""
    from bll.knowledge import maintain

    inp, findings, a, b, _hit = _pair(body)
    if str(b.id).startswith("guard:"):
        raise bad_request("程序护栏不能二选一。")
    keep, drop = (a, b) if body.keep_first else (b, a)
    others = [inp.pages.get(x.other) for x in maintain.related_hits(keep.id, inp.program, findings)
              if x.other != drop.id]
    ok, said = _with_conn(lambda conn: maintain.resolve(conn, keep, drop, rules=True, others=others, who=_who()))
    return {"result": said, "ok": bool(ok)}


@router.post("/knowledge/dismiss", dependencies=WRITABLE)
def dismiss(body: PairBody, user: WebUser = Depends(current_user)) -> dict:
    """「不算冲突」（要「审核确认」）：按两边各自那一版的指纹认，任一边改过这一对会重新冒出来。只给体检查的那一种。"""
    from bll.knowledge import maintain

    inp, _findings, _a, _b, hit = _pair(body)
    if hit.finding is None:
        raise bad_request("程序查出来的这一种不能判不算冲突。")
    f = hit.finding
    a_fp, b_fp = maintain.fp_of(f.a, inp.pages, inp.guards), maintain.fp_of(f.b, inp.pages, inp.guards)
    ok, said, _key = _with_conn(lambda conn: maintain.dismiss(conn, f, a_fp, b_fp, who=_who()))
    return {"result": said, "ok": bool(ok)}


@router.post("/knowledge/merge", dependencies=WRITABLE)
def merge(body: PairBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「写合并稿」：让 AI 把「重复」的那一对合成一条（后台任务；程序核过数字与引号里的字才算写好）。写好了的留着，
    「用合并稿」只认眼前这一对写好的那一份。"""
    from bll.knowledge import maintain

    _inp, _findings, a, b, hit = _pair(body)
    if hit.finding is None or hit.kind != "重复":
        raise bad_request("只有重复的那一对能写合并稿。")
    state = request.app.state.brain
    key = (user.key, str(a.id), str(b.id))

    def work(job) -> dict:
        got = maintain.draft_merge(a, b, should_stop=job.should_stop)
        if got.ok:
            with _MERGES_LOCK:
                _MERGES[key] = got
        return {"result": "合并稿写好了。" if got.ok else got.note, "ok": bool(got.ok),
                "title": got.title if got.ok else "", "body": got.body if got.ok else ""}

    return {"job": state.jobs.submit(user.key, "rule_merge", work, heavy=True).id}


@router.post("/knowledge/use-merge", dependencies=WRITABLE)
def use_merge(body: PairBody, user: WebUser = Depends(current_user)) -> dict:
    """「用合并稿」（要「审核确认」）：合并稿作为留下那一条的新一版直接生效，另一条退场。"""
    from bll.knowledge import maintain

    _inp, _findings, a, b, _hit = _pair(body)
    with _MERGES_LOCK:
        got = _MERGES.pop((user.key, str(a.id), str(b.id)), None) or _MERGES.pop((user.key, str(b.id), str(a.id)), None)
    if got is None or not got.ok:
        raise not_found("合并稿没有了。")
    ok, said = _with_conn(lambda conn: maintain.use_merge(conn, a, b, got, who=_who()))
    return {"result": said, "ok": bool(ok)}


# ---------------------------------------------------------------- 导入 / 导出 / 拖文件进来

@router.post("/knowledge/import", dependencies=WRITABLE)
def import_file(body: ImportBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「从文件导入」：浏览器先把文件交进暂存拿号，这里收号（`maintain.import_file`：导进哪个页签就只收哪一类，公司知识 /
    行业通识还收 PDF / Word，读成一页参考资料、登记原件、放进 `folder_id`）。2026-11-08 起是后台任务（同拖进来：PDF / Word
    要读全文、上传原件，几十秒）：几份一起交照先后一份一份导、那几句接起来；尾巴上补传一轮原件。
    归属只认「公司共享」与这个人自己（浏览器交来别人的登录名不算：那样能把页塞进别人的个人知识）。"""
    from bll.knowledge import maintain
    from web.server import staging

    _check_tab(body.tab)
    paths = staging.take(user, body.tokens)
    state = request.app.state.brain
    if _import_busy(state, user):
        return {"job": "", "result": maintain.IMPORT_BUSY}
    rules, industry, who = _rules(body.tab), _industry(body.tab), _who()
    owner = body.owner if body.owner in ("", maintain.owner_name()) else ""
    folder_id = None if rules else _folder_arg(body.folder_id)
    app_state = request.app.state

    def work(job) -> dict:
        from bll.store import db
        from web.server.routers.knowledge import sweep_originals

        said: list = []
        conn = db.connect()
        try:
            for i, path in enumerate(paths, start=1):
                if job.should_stop():
                    break               # 停下来的任务任务器记成「已停下」，这里不另说
                job.progress(said=maintain.import_progress(i, len(paths), path.name), done=i, total=len(paths))
                first = maintain.import_precheck(path)
                if first:
                    said.append(first)
                    continue
                said.append(maintain.import_file(conn, path, rules=rules, industry=industry, owner=owner, who=who,
                                                 folder_id=folder_id))
            if not rules:
                sweep_originals(conn, app_state, should_stop=job.should_stop)
        finally:
            conn.close()
        return {"result": " ".join(s for s in said if s), "ok": True}

    job = state.jobs.submit(user.key, "knowledge_import", work, heavy=True)
    return {"job": job.id, "result": maintain.import_started(len(paths))}


@router.post("/knowledge/drop/ask", dependencies=WRITABLE)
def drop_ask(body: DropBody, user: WebUser = Depends(current_user)) -> dict:
    """拖进 / 粘进「公司知识」「行业通识」之前问的那一扇（`maintain.import_question`）：窗题、正文、确认键。"""
    from bll.knowledge import maintain

    if body.tab not in ("pages", "industry"):
        raise bad_request("这一页不收文件。")
    _check_tab(body.tab)      # 看不到这一段的人连问都不问（2026-11-08 安全评估：原先只看页签名）
    names = [str(f.get("name") or "") for f in body.files or [] if isinstance(f, dict)]
    names += [str(t.get("name") or "") for t in body.tokens or [] if isinstance(t, dict)]
    # 选了文件夹（树上选中的那一格、或拖到的那一格）：问句里带着它——「把这 2 份文件导入公司知识「工艺 / 钢化」？」
    title, text = maintain.import_question(names or ["文件"], maintain.noun_of(False, _industry(body.tab)),
                                           folder=_folder_path(body.tab, body.folder_id))
    return {"title": title, "body": text, "ok_text": maintain.IMPORT_OK}


@router.post("/knowledge/drop", dependencies=WRITABLE)
def drop(body: DropBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """拖进 / 粘进来的文件（人点过「确认导入」）：后台逐份读全文、让 AI 写一页要点、全文另存一页参考资料
    （`doc_digest.import_all`）。本机文件先进暂存拿号（`tokens` = [{token, name}]），资源页拖过来的库里的文件给编号
    （`files` = [{id, name}]）。"""
    from bll.knowledge import maintain
    from bll.knowledge.doc_digest import Item
    from web.server import staging

    if body.tab not in ("pages", "industry"):
        raise bad_request("这一页不收文件。")
    _check_tab(body.tab)      # 2026-11-08 安全评估：原先只看页签名，看不到这一段的人也导得进来
    items = []
    for f in body.files or []:
        if isinstance(f, dict) and f.get("id") is not None:
            try:
                items.append(Item(name=str(f.get("name") or ""), file_id=int(f["id"])))
            except (TypeError, ValueError):
                continue
    lib_ids = [it.file_id for it in items if it.file_id is not None]
    if lib_ids:
        # 资源页拖来的库里的文件按编号收：先过「这个人看不看得见」那道闸（同 resources 的 /files/{n}/content），
        # 看不见的一份都不取件、不登记——原先按编号就能把看不到的订单文件夹里的文件读进知识库。
        # 按第一份看不见的那一份说原因（知识库原件另有它的说法，`hidden_file_said(conn, fid)`，2026-11-08）
        from bll.store.customer_overview import hidden_file_ids, hidden_file_said

        with open_conn() as conn:
            hidden = hidden_file_ids(conn, lib_ids)
            first_hidden = next((int(i) for i in lib_ids if int(i) in hidden), None)
            why_hidden = hidden_file_said(conn, first_hidden) if hidden else ""
        if hidden:
            raise forbidden(why_hidden + "，没有导入。")
    tokens =[t for t in body.tokens or [] if isinstance(t, dict) and t.get("token")]
    if tokens:
        paths = staging.take(user, [t["token"] for t in tokens])
        items += [Item(name=str(t.get("name") or p.name), path=str(p)) for t, p in zip(tokens, paths)]
    if not items:
        raise bad_request("没有文件。")
    state = request.app.state.brain
    if _import_busy(state, user):
        return {"job": "", "result": maintain.IMPORT_BUSY}
    who, viewer, industry = _who(), maintain.owner_name(), _industry(body.tab)
    folder_id = _folder_arg(body.folder_id)
    app_state = request.app.state

    def work(job) -> dict:
        from bll.knowledge import doc_digest
        from bll.store import db
        from web.server.routers.knowledge import sweep_originals

        conn = db.connect()
        try:
            outs = doc_digest.import_all(
                conn, items, updated_by=who, viewer=viewer, should_stop=job.should_stop,
                progress=lambda i, n, name: job.progress(said=maintain.import_progress(i, n, name), done=i, total=n),
                industry=True if industry else None, folder_id=folder_id)
            sweep_originals(conn, app_state, should_stop=job.should_stop)
        finally:
            conn.close()
        first = next((o.page_ids[0] for o in outs or () if getattr(o, "saved", 0) and o.page_ids), None)
        return {"result": maintain.import_done(outs), "first": first}

    job = state.jobs.submit(user.key, "knowledge_drop", work, heavy=True)
    return {"job": job.id, "result": maintain.import_started(len(items))}


@router.post("/knowledge/export")
def export(body: IdsBody, user: WebUser = Depends(current_user)) -> dict:
    """「导出给别人」：选中的（没选就整张表）写成一份 .erpfkb.md 的内容交回去，浏览器存成文件。"""
    from bll.knowledge import maintain
    from bll.knowledge.pagefile import EXPORT_SUFFIX, export_text
    from web.server.routers.knowledge import rows_for

    _check_tab(body.tab)
    rules = _rules(body.tab)
    pages = _picked(body.tab, body.ids) if body.ids else rows_for(body.tab)[0]
    if not pages:
        return {"result": f"表里没有可导出的{maintain.unit_word(rules)}。", "ok": False}
    name = "AI规则" if rules else ("行业通识" if _industry(body.tab) else "公司知识")
    shelf = None
    if not rules:
        # 公司知识 / 行业通识：文件头第二行带上这几页的文件夹、标签与原件指纹（2026-11-08，`pagefile.labels_line`，
        # 同电脑版 `PagesPanel.export_pages`）。两张表读不出就不带（照没有分类导出，不说话）
        from bll.knowledge import classify

        try:
            with open_conn() as conn:
                got = classify.load(conn)
            shelf = got if got.ok else None
        except Exception:  # noqa: BLE001 - 库没开成：照没有分类导出（导出本来不连库也做得成）
            shelf = None
    return {"text": export_text(pages, who=maintain.owner_name() or "本机", shelf=shelf),
            "name": f"{name}{EXPORT_SUFFIX}",
            "result": f"已导出 {len(pages)} {maintain.unit_of(rules)}。", "ok": True}
