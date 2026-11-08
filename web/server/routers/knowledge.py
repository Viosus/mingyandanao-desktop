"""知识库（2026-10-26 网页版第 1 期），照电脑版 `activity/dict_activity.py` 与它的几个页签：
归一词典、用户记忆（这一笔）；公司知识与 AI 规矩只列（随后一笔）。

- **归一词典**：全表（`normalize_dict.list_entries`）、新增（没有「维护 AI 规则」存成待确认的提议）、删除（要「维护 AI 规则」）、
  确认（要「审核确认」）、自动整理（`normalize_suggest.tidy`：程序找候选、问一次模型、记成待确认；后台任务）。权限的闸在 bll，
  这里交给前端的 `caps` 只用来把键灰掉（灰着不说为什么，铁律 12）。
- **用户记忆**：只列自己的（`memory.load_mine`，归属 = 这一次请求的人）；改一条（`memory.save_text`）、删（`memory.forget`）。
列名、每一行摆什么、那一句数都在 `bll/widgets/knowledge_text.py`（电脑版同一份）。删除不问（同电脑版这两个页签）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from web.server.db import bad_request, not_found, open_conn
from web.server.deps import WRITABLE, WebUser, current_user
from web.server.features import require_feature

# 岗位用不了「知识库」这一页的人（2026-11-02，`bll/auth/features`）：整个 router 403、照实说一句；
# 五段各自再过一道 `kb.<段>`（`require_tab`，与看不到公司知识库 / AI 规则那两样限制并存）
router = APIRouter(dependencies=[Depends(require_feature("kb"))])


class NormalizeBody(BaseModel):
    dict_type: str = ""
    variant: str = ""
    standard: str = ""


class IdsBody(BaseModel):
    ids: list[int] = []


class TextBody(BaseModel):
    text: str = ""


class MemoryDeleteBody(BaseModel):
    ids: list[int] = []
    #: 右键「从列表中删除」（2026-11-05，同电脑版 install_row_menu 的 on_delete）：不带 `confirm` 先回那一问；
    #: 「删除选中」那颗键不问（同电脑版这个页签）
    menu: bool = False
    confirm: bool = False


def _caps() -> dict:
    from bll.auth import caps

    return {"review": caps.has(caps.KB_REVIEW), "rules_edit": caps.has(caps.RULES_EDIT), "kb_edit": caps.has(caps.KB_EDIT)}


def _normalize_payload(conn, result: str = "") -> dict:
    from bll.store.normalize_dict import list_entries
    from bll.widgets import knowledge_text

    rows = list_entries(conn)
    return {
        "columns": list(knowledge_text.NORMALIZE_COLUMNS),
        "types": list(knowledge_text.DICT_TYPES),
        "rows": [{"id": int(r["id"]), "values": list(knowledge_text.normalize_values(r)),
                  "pending": str(r.get("status") or "") == "pending"} for r in rows],
        "note": knowledge_text.normalize_note(len(rows)),
        "result": result,
        "caps": _caps(),
    }


def require_tab(tab: str) -> None:
    """看不到公司知识库 / AI 规则的人（2026-11-01 权限管理，`bll/auth/limits.tab_visible`）：那一段的接口一律 403、照实说一句。
    岗位用不了那一段（`kb.<段>`，2026-11-02，`bll/auth/features`）同样 403——两样都要过（`features.py` 文件头那条口径）。"""
    from fastapi import HTTPException

    from bll.auth import limits
    from web.server import features as fx

    if not limits.tab_visible(tab):
        raise HTTPException(status_code=403, detail=limits.tab_hidden_said(tab) + "。")
    fx.check(f"kb.{tab}")


def _normalize_visible(user: WebUser = Depends(current_user)) -> None:
    """要先认出是谁（`current_user` 把这一次请求的人绑上）再判；FastAPI 一次请求里 `current_user` 只跑一遍。"""
    require_tab("normalize")


@router.get("/knowledge/normalize", dependencies=[Depends(_normalize_visible)])
def normalize_list(user: WebUser = Depends(current_user)) -> dict:
    with open_conn() as conn:
        return _normalize_payload(conn)


@router.post("/knowledge/normalize", dependencies=[Depends(_normalize_visible), *WRITABLE])
def normalize_add(body: NormalizeBody, user: WebUser = Depends(current_user)) -> dict:
    from bll.store import normalize_dict

    if not body.variant.strip() or not body.standard.strip():
        raise bad_request("变体与标准名都要填。")
    with open_conn() as conn:
        ok, said = normalize_dict.add(conn, body.dict_type, body.variant, body.standard)
        payload = _normalize_payload(conn, said)
    payload["ok"] = bool(ok)
    return payload


@router.post("/knowledge/normalize/confirm", dependencies=[Depends(_normalize_visible), *WRITABLE])
def normalize_confirm(body: IdsBody, user: WebUser = Depends(current_user)) -> dict:
    from bll.store import normalize_dict

    with open_conn() as conn:
        said = normalize_dict.confirm(conn, list(body.ids))
        return _normalize_payload(conn, said)


@router.post("/knowledge/normalize/delete", dependencies=[Depends(_normalize_visible), *WRITABLE])
def normalize_delete(body: IdsBody, user: WebUser = Depends(current_user)) -> dict:
    from bll.store import normalize_dict

    with open_conn() as conn:
        said = normalize_dict.delete(conn, list(body.ids))
        return _normalize_payload(conn, said)


@router.post("/knowledge/normalize/tidy", dependencies=[Depends(_normalize_visible), *WRITABLE])
def normalize_tidy(request: Request, user: WebUser = Depends(current_user)) -> dict:
    """自动整理：后台任务（一次模型调用 + 读写词典）。同一个人同时只跑一趟。"""
    state = request.app.state.brain
    for job in state.jobs.list(user.key):
        if job.kind == "normalize_tidy" and job.state not in ("done", "error", "stopped"):
            return {"job": job.id, "result": "上一次自动整理还在跑。"}

    def work(_job):
        from bll.store import db
        from bll.store.normalize_suggest import tidy

        conn = db.connect()
        try:
            return {"result": str(tidy(conn) or "")}
        finally:
            conn.close()

    return {"job": state.jobs.submit(user.key, "normalize_tidy", work).id, "result": ""}


# ---------------------------------------------------------------- 用户记忆

def _memory_payload(conn, result: str = "") -> dict:
    from bll.knowledge import memory
    from bll.widgets import knowledge_text

    pages, why = memory.load_mine(conn)
    pages = sorted(pages, key=lambda p: -int(p.db_id or 0))
    return {
        "columns": list(knowledge_text.MEMORY_COLUMNS),
        # `title`：右键「问 AI」那一句认它（同电脑版这一页的行 dict，`chat_text.default_question`）
        "rows": [{"id": int(p.db_id), "values": list(knowledge_text.memory_values(p)),
                  "text": knowledge_text.memory_editable(p), "title": p.title} for p in pages if p.db_id is not None],
        "note": why if (why and not pages) else knowledge_text.memory_note(len(pages)),
        "result": result,
    }


def _my_page(conn, page_id: int):
    from bll.knowledge import memory

    pages, _why = memory.load_mine(conn)
    page = next((p for p in pages if p.db_id is not None and int(p.db_id) == int(page_id)), None)
    if page is None:
        raise not_found("这一条记忆没有了。")
    return page


@router.get("/knowledge/memory", dependencies=[Depends(require_feature("kb.memory"))])
def memory_list(user: WebUser = Depends(current_user)) -> dict:
    with open_conn() as conn:
        return _memory_payload(conn)


@router.put("/knowledge/memory/{page_id}", dependencies=[Depends(require_feature("kb.memory")), *WRITABLE])
def memory_save(page_id: int, body: TextBody, user: WebUser = Depends(current_user)) -> dict:
    from bll.knowledge import memory

    with open_conn() as conn:
        page = _my_page(conn, page_id)
        said = memory.save_text(conn, page, body.text)
        return _memory_payload(conn, said)


@router.post("/knowledge/memory/delete", dependencies=[Depends(require_feature("kb.memory")), *WRITABLE])
def memory_delete(body: MemoryDeleteBody, user: WebUser = Depends(current_user)) -> dict:
    from bll.knowledge import memory
    from bll.store.folder_actions import delete_rows_question

    if body.menu and not body.confirm and body.ids:
        # 右键「从列表中删除」先问那一句（同电脑版 table_menu._delete，label「记忆」）
        return {"ask": delete_rows_question(len(body.ids), "记忆")}
    with open_conn() as conn:
        said = memory.forget(conn, list(body.ids))      # 只删得了自己的（memory.forget 按归属认）
        return _memory_payload(conn, said)


# ---------------------------------------------------------------- 公司知识 / AI 规矩（第 1 期只列、只看）

def _page_detail(p, *, rules: bool = False, industry: bool = False) -> dict:
    """选中一行时摆的那几样：标题、正文与几个键的中文；第 7 期起多交编辑区要的原值（`fields`）与这一条能不能改、
    「正在改」那一行、正文下面程序读到的那一句（`bll/knowledge/maintain`，电脑版编辑区同一份）。"""
    from bll.knowledge import maintain
    from bll.knowledge.model import (FEATURE_ZH, INBOX_SENTINEL, SOURCE_ZH, STAGE_ZH, STATUS_ZH, is_inbox_rule,
                                     is_internal_standard, kind_zh, layout_zh, priority_zh)

    return {
        "title": p.title, "body": p.body,
        "facts": [["适用", FEATURE_ZH.get(p.feature, p.feature)], ["版式", layout_zh(p.layout)],
                  ["阶段", STAGE_ZH.get(p.stage, p.stage)], ["类型", kind_zh(p)],
                  ["级别", priority_zh(p) or str(p.priority)], ["状态", STATUS_ZH.get(p.status, p.status)],
                  ["客户", p.customer], ["命中词", "、".join(p.match_terms)], ["来源", SOURCE_ZH.get(p.source, p.source)],
                  ["提议人", p.updated_by if p.db_id is not None else ""]],
        "fields": {"title": p.title, "body": p.body, "feature": p.feature, "layout": p.layout, "stage": p.stage,
                   "kind": p.kind, "priority": int(p.priority or 2), "owner": p.owner or "", "customer": p.customer,
                   "terms": "、".join(t for t in p.match_terms if t != INBOX_SENTINEL)},
        "status": p.status, "source": p.source, "in_db": p.db_id is not None, "db_id": p.db_id,
        "program": maintain.is_program(p, rules=rules), "inbox": bool(rules and is_inbox_rule(p)),
        "editing": maintain.editing_line(p),
        "readout": maintain.readout(p, rules=rules) if rules else "",
        "reference": bool(not rules and p.kind == "reference" and not p.owner and p.db_id is not None),
        "industry": bool(industry),
        # 是不是内控标准（2026-11-08，`model.is_internal_standard`）：右键「设为内控标准 / 不再当内控标准」摆哪一项
        "internal": bool(not rules and not industry and is_internal_standard(p)),
    }


def rows_for(tab: str, *, status: str = "", keyword: str = "", feature: str = "", owner_filter: str = "") -> tuple:
    """一个页签上列着的那几条（`bll/knowledge/listing.py`，电脑版面板同一份）：(那几页, 要说的几句)。程序规则不摆，同电脑版。"""
    from bll.errtext import said as said_of
    from bll.knowledge import listing
    from bll.knowledge.model import is_hard_rule
    from bll.knowledge.sources import current_owner_name, load_shipped
    from bll.store import db

    require_tab(tab)
    rules = tab == "skills"
    industry = tab == "industry"
    keyword, status, feature = keyword.strip(), status.strip(), feature.strip()
    if rules:
        from bll.rules import store
    else:
        from bll.knowledge import store
    shipped, problems = load_shipped()
    shipped = [p for p in shipped if not is_hard_rule(p)]
    rows = listing.filter_file_rows(shipped, rules=rules, status=status, feature=feature, keyword=keyword,
                                    industry=industry)
    owner = current_owner_name()
    said: list[str] = []
    try:
        conn = db.connect()
    except OSError as exc:
        said.append(f"打不开数据库：{said_of(exc)}")
    else:
        try:
            got, why = store.list_pages(conn, owner=owner, status=status, keyword=keyword, rules=rules)
        finally:
            conn.close()
        if feature:
            got = [p for p in got if listing.feature_hit(p, feature)]
        if not rules:
            got = [p for p in got if listing.belongs(p, False, industry=industry)]
        rows = listing.merge(rows, got)
        if why:
            said.append(why)
    if rules:
        rows = listing.owner_rows(rows, owner, owner_filter if owner_filter in ("shared", "mine") else "")
    if problems:
        said.append("知识文件里有几条没接进去：" + "；".join(problems))
    return rows, said


def conflicts_for(owner: str):
    """「AI 规矩」那一列「冲突」（第 7 期）：读这一次体检要看的、只读体检缓存（不调模型；没体检过的由页面另起一件
    `knowledge/audit` 任务去查），交回 (ConflictInput, 还没判过「不算冲突」的发现, 体检过没有)。读不出回 (None, [], False)。"""
    from bll.knowledge import maintain
    from bll.rules import audit
    from bll.store import db

    try:
        conn = db.connect()
    except OSError:
        return None, [], False
    try:
        inp = maintain.gather(conn, owner)
    except Exception:  # noqa: BLE001 - 体检出错不该让列表刷不出来
        import logging

        logging.getLogger(__name__).exception("取体检要看的规则出错")
        return None, [], False
    finally:
        conn.close()
    if not maintain.can("KB_REVIEW"):
        return inp, [], True            # 体检一次要花一次强模型，没有「审核确认」的人看了也处理不了：只摆程序查的那一种
    report = audit.cached(inp.live, inp.pending, guards=inp.guards)
    return inp, maintain.open_findings(report, inp.pages, inp.guards, inp.dismissed), bool(report.ok)


@router.get("/knowledge/pages")
def pages_list(tab: str = "pages", status: str = "", keyword: str = "", feature: str = "", owner_filter: str = "",
               user: WebUser = Depends(current_user)) -> dict:
    """「公司知识」（tab=pages）、「行业通识」（tab=industry，2026-10-26）与「AI 规矩」（tab=skills）的列表：怎么筛、怎么合、每一格摆什么全在
    `bll/knowledge/listing.py`（电脑版面板同一份）。程序规则（随程序发的那几条）不摆，同电脑版。
    「冲突」那一列（第 7 期）：程序查的收件规则之间的那一种谁打开都有；AI 体检的那一种只读缓存，没体检过的由页面另起一件任务去查
    （`audited` 为假、`audit` 为真时页面去起），查完再列一次就摆上了。"""
    from bll.knowledge import listing, maintain
    from bll.knowledge.model import STATUS_ZH, is_inbox_rule
    from bll.knowledge.sources import current_owner_name

    rules = tab == "skills"
    industry = tab == "industry"
    keyword, status = keyword.strip(), status.strip()
    rows, said = rows_for(tab, status=status, keyword=keyword, feature=feature, owner_filter=owner_filter)
    if not rows and not said:
        said.append(listing.empty_fact(keyword, STATUS_ZH.get(status, status), rules=rules, industry=industry))
    inp, findings, audited = conflicts_for(current_owner_name()) if rules else (None, [], True)
    cols = listing.columns(rules, industry=industry)
    # 右键「退回随程序发的 / 连随程序发的一起关」看哪几行是随包那一页的改法（2026-11-05，同电脑版 `_menu_extra`；
    # AI 规矩不摆：程序规则关不掉）。读不出就当没有（右键少两项，别的照常）
    shipped_slugs: dict = {}
    if not rules:
        try:
            from bll.knowledge import versions

            shipped_slugs = versions.shipped_titles(rules_only=False)
        except Exception:  # noqa: BLE001 - 同电脑版：读不出就当没有
            shipped_slugs = {}
    out_rows = []
    for p in rows:
        cell = ""
        if inp is not None:
            cell = maintain.conflict_cell(maintain.related_hits(p.id, inp.program, findings), inp.pages)
        values = listing.row_values(p, rules, conflict=cell,
                                    sentence=listing.inbox_sentence(p) if is_inbox_rule(p) else None,
                                    industry=industry)
        out_rows.append({"id": str(p.id), "values": values, "conflict": cell,
                         "shipped_edit": bool(not rules and maintain.shipped_edit(p, shipped_slugs)),
                         **_page_detail(p, rules=rules, industry=industry)})
    note = maintain.conflict_note(len(inp.program), len(findings)) if inp is not None else ""
    return {
        "columns": cols,
        "rows": out_rows,
        "conflict_note": note,
        # 有待确认的规则、看的人有「审核确认」、这一批还没体检过：页面起一件体检任务（`knowledge/audit`）
        "audit": bool(rules and inp is not None and not audited and maintain.can("KB_REVIEW") and inp.pending),
        "audited": bool(audited),
        "caps": maintain.caps_for(rules),
        "note": " ".join(s for s in said if s),
        "statuses": [{"key": k, "label": zh} for k, zh in listing.status_choices()],
        # 行业通识只按问题检索，「用在哪」对它没有意义：不给这一项，网页那个筛子就不摆（同电脑版）
        "features": [] if industry else [{"key": k, "label": zh} for k, zh in listing.feature_choices(rules)],
        "owners": [{"key": k, "label": zh} for zh, k in listing.OWNER_CHOICES] if rules else [],
        "all_status": listing.ALL_STATUS,
        "all_features": listing.ALL_FEATURES,
        # 右键菜单里这一页签特有的那几项的名字（2026-11-05，`maintain.MENU_*`，电脑版右键同一份）
        "menu": {"back_to_shipped": maintain.MENU_BACK_TO_SHIPPED, "hide_with_shipped": maintain.MENU_HIDE_WITH_SHIPPED,
                 "section": "" if rules else maintain.section_menu_name(industry),
                 # 「设为内控标准 / 不再当内控标准」只在公司知识页签（2026-11-08）
                 "internal_on": "" if (rules or industry) else maintain.MENU_TO_INTERNAL,
                 "internal_off": "" if (rules or industry) else maintain.MENU_FROM_INTERNAL},
    }
