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
from web.server.deps import WebUser, current_user

router = APIRouter()


class NormalizeBody(BaseModel):
    dict_type: str = ""
    variant: str = ""
    standard: str = ""


class IdsBody(BaseModel):
    ids: list[int] = []


class TextBody(BaseModel):
    text: str = ""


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


@router.get("/knowledge/normalize")
def normalize_list(user: WebUser = Depends(current_user)) -> dict:
    with open_conn() as conn:
        return _normalize_payload(conn)


@router.post("/knowledge/normalize")
def normalize_add(body: NormalizeBody, user: WebUser = Depends(current_user)) -> dict:
    from bll.store import normalize_dict

    if not body.variant.strip() or not body.standard.strip():
        raise bad_request("变体与标准名都要填。")
    with open_conn() as conn:
        ok, said = normalize_dict.add(conn, body.dict_type, body.variant, body.standard)
        payload = _normalize_payload(conn, said)
    payload["ok"] = bool(ok)
    return payload


@router.post("/knowledge/normalize/confirm")
def normalize_confirm(body: IdsBody, user: WebUser = Depends(current_user)) -> dict:
    from bll.store import normalize_dict

    with open_conn() as conn:
        said = normalize_dict.confirm(conn, list(body.ids))
        return _normalize_payload(conn, said)


@router.post("/knowledge/normalize/delete")
def normalize_delete(body: IdsBody, user: WebUser = Depends(current_user)) -> dict:
    from bll.store import normalize_dict

    with open_conn() as conn:
        said = normalize_dict.delete(conn, list(body.ids))
        return _normalize_payload(conn, said)


@router.post("/knowledge/normalize/tidy")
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
        "rows": [{"id": int(p.db_id), "values": list(knowledge_text.memory_values(p)),
                  "text": knowledge_text.memory_editable(p)} for p in pages if p.db_id is not None],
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


@router.get("/knowledge/memory")
def memory_list(user: WebUser = Depends(current_user)) -> dict:
    with open_conn() as conn:
        return _memory_payload(conn)


@router.put("/knowledge/memory/{page_id}")
def memory_save(page_id: int, body: TextBody, user: WebUser = Depends(current_user)) -> dict:
    from bll.knowledge import memory

    with open_conn() as conn:
        page = _my_page(conn, page_id)
        said = memory.save_text(conn, page, body.text)
        return _memory_payload(conn, said)


@router.post("/knowledge/memory/delete")
def memory_delete(body: IdsBody, user: WebUser = Depends(current_user)) -> dict:
    from bll.knowledge import memory

    with open_conn() as conn:
        said = memory.forget(conn, list(body.ids))      # 只删得了自己的（memory.forget 按归属认）
        return _memory_payload(conn, said)


# ---------------------------------------------------------------- 公司知识 / AI 规矩（第 1 期只列、只看）

def _page_detail(p) -> dict:
    """选中一行时摆的那几样（只看）：标题、正文与几个键的中文。"""
    from bll.knowledge.model import FEATURE_ZH, SOURCE_ZH, STAGE_ZH, STATUS_ZH, kind_zh, layout_zh, priority_zh

    return {
        "title": p.title, "body": p.body,
        "facts": [["适用", FEATURE_ZH.get(p.feature, p.feature)], ["版式", layout_zh(p.layout)],
                  ["阶段", STAGE_ZH.get(p.stage, p.stage)], ["类型", kind_zh(p)],
                  ["级别", priority_zh(p) or str(p.priority)], ["状态", STATUS_ZH.get(p.status, p.status)],
                  ["客户", p.customer], ["命中词", "、".join(p.match_terms)], ["来源", SOURCE_ZH.get(p.source, p.source)],
                  ["提议人", p.updated_by if p.db_id is not None else ""]],
    }


@router.get("/knowledge/pages")
def pages_list(tab: str = "pages", status: str = "", keyword: str = "", feature: str = "", owner_filter: str = "",
               user: WebUser = Depends(current_user)) -> dict:
    """「公司知识」（tab=pages）、「行业通识」（tab=industry，2026-10-26）与「AI 规矩」（tab=skills）的列表：怎么筛、怎么合、每一格摆什么全在
    `bll/knowledge/listing.py`（电脑版面板同一份）。程序规则（随程序发的那几条）不摆，同电脑版。
    「冲突」那一列要 AI 体检（规则中心那一期），网页版这一期不摆这一列——空着的「冲突」会被读成「查过、没有」。"""
    from bll.errtext import said as said_of
    from bll.knowledge import listing
    from bll.knowledge.model import STATUS_ZH, is_hard_rule, is_inbox_rule
    from bll.knowledge.sources import current_owner_name, load_shipped
    from bll.store import db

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
    if not rows and not said:
        said.append(listing.empty_fact(keyword, STATUS_ZH.get(status, status), rules=rules, industry=industry))
    cols = listing.columns(rules, industry=industry)
    drop = cols.index("冲突") if "冲突" in cols else None
    out_rows = []
    for p in rows:
        values = listing.row_values(p, rules, sentence=listing.inbox_sentence(p) if is_inbox_rule(p) else None,
                                    industry=industry)
        if drop is not None:
            values = values[:drop] + values[drop + 1:]
        out_rows.append({"id": str(p.id), "values": values, **_page_detail(p)})
    return {
        "columns": [c for i, c in enumerate(cols) if i != drop],
        "rows": out_rows,
        "note": " ".join(s for s in said if s),
        "statuses": [{"key": k, "label": zh} for k, zh in listing.status_choices()],
        # 行业通识只按问题检索，「用在哪」对它没有意义：不给这一项，网页那个筛子就不摆（同电脑版）
        "features": [] if industry else [{"key": k, "label": zh} for k, zh in listing.feature_choices(rules)],
        "owners": [{"key": k, "label": zh} for zh, k in listing.OWNER_CHOICES] if rules else [],
        "all_status": listing.ALL_STATUS,
        "all_features": listing.ALL_FEATURES,
    }
