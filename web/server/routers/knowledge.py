"""知识库（2026-10-26 网页版第 1 期），照电脑版 `activity/dict_activity.py` 与它的几个页签：
归一词典、用户记忆（这一笔）；公司知识与 AI 规矩只列（随后一笔）。

- **归一词典**：全表（`normalize_dict.list_entries`）、新增（没有「维护 AI 规则」存成待确认的提议）、删除（要「维护 AI 规则」）、
  确认（要「审核确认」）、自动整理（`normalize_suggest.tidy`：程序找候选、问一次模型、记成待确认；后台任务）。权限的闸在 bll，
  这里交给前端的 `caps` 只用来把键灰掉（灰着不说为什么，铁律 12）。
- **用户记忆**：只列自己的（`memory.load_mine`，归属 = 这一次请求的人）；改一条（`memory.save_text`）、删（`memory.forget`）。
列名、每一行摆什么、那一句数都在 `bll/widgets/knowledge_text.py`（电脑版同一份）。删除不问（同电脑版这两个页签）。

2026-11-08「公司知识」「行业通识」的文件夹、标签与原件（`bll/knowledge/classify.py` / `originals.py`，电脑版同一份判据）：
- `GET knowledge/pages` 每一行多交 `tags` / `folder_id` / `folder` / `original`（**看得见的原件才交编号**，`originals.describe`；
  不交的就是「未提供」）/ `labelable`（这一页的文件夹与标签他改不改得动，灰着不说为什么）；整份多交 `tree`（全部 / 未分类 / 文件夹，
  文件夹的数含子文件夹，`classify.nodes`）、`tags`（标签与带它的页数）、`folders`（平铺的路径）、`classify`（两张表在不在、
  能不能动文件夹、能不能整理分类）。**点树节点、换标签在浏览器里筛**（行里带着文件夹与标签、树带着上一层是谁，不重新下载整份正文）；
  `node` / `tag` 两个参数只给明言AI 与测试。关键词按标签命中、标题正文里没有的那几页补查（`store.pages_by_ids`，口径同列表）。
  两张表没建（`classify.ok` 为假）：树只有「全部」、「标签」那一列不摆，别的照常、不多说一句。
- 有人打开这两个页签、这个服务进程距上一次补传原件超过 30 分钟（同电脑版 `main_window._SWEEP_INTERVAL_MS`）、库里又有没上云的原件，
  就起一件后台任务补传一轮（`originals.upload_missing`，只挑种子在这台服务器上的；`jobs.submit` 带着打开的这个人的上下文）。
  **不在 `lifespan` 里跑**：那时没绑任何人，`db.connect` 过不了公司库的登录闸，同步上传还会卡住启动。知识导入那几件任务的尾巴上
  也补传一轮（`sweep_originals`，同样记下时间）。
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from web.server.db import bad_request, not_found, open_conn
from web.server.deps import WRITABLE, WebUser, current_user
from web.server.features import require_feature

_LOG = logging.getLogger(__name__)

# 岗位用不了「知识库」这一页的人（2026-11-02，`bll/auth/features`）：整个 router 403、照实说一句；
# 五段各自再过一道 `kb.<段>`（`require_tab`，与看不到公司知识库 / AI 规则那两样限制并存）
router = APIRouter(dependencies=[Depends(require_feature("kb"))])

#: `GET knowledge/pages`（`list_tab`）只认这三页：公司知识、行业通识、AI 规矩（另两段有自己的接口）
LIST_TABS = ("pages", "industry", "skills")


class NormalizeBody(BaseModel):
    dict_type: str = ""
    variant: str = ""
    standard: str = ""
    #: 哪家的写法（2026-12-05 术语库）：空着 = 本厂 / 不分哪家
    scope: str = ""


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
    from bll.terms import library as terms
    from bll.widgets import knowledge_text

    # 本厂的词条（公司库）在前、随程序发的在后（同电脑版 `refresh_dict`）。随程序发的没有编号：给负数当行键，
    # 确认 / 删除只认正数的编号（`_own_ids`）
    own, why = terms.company_rows(conn)
    rows = terms.listing(own)
    return {
        "columns": list(knowledge_text.NORMALIZE_COLUMNS),
        "types": list(knowledge_text.DICT_TYPES),
        "rows": [{"id": int(r["id"]) if r.get("id") else -(i + 1), "values": list(knowledge_text.normalize_values(r)),
                  "pending": str(r.get("status") or "") == "pending"} for i, r in enumerate(rows)],
        "note": (f"本厂的词条没读出来：{why}" if why
                 else knowledge_text.normalize_note(len(own), len(rows) - len(own))),
        "result": result,
        "caps": _caps(),
    }


def _own_ids(ids) -> tuple[list[int], str]:
    """交来的编号里公司库的那几条（正数），与一条都没有时那一句（选中的全是随程序发的 / 一行没选）。"""
    from bll.widgets import knowledge_text

    own = [int(i) for i in ids or [] if int(i) > 0]
    if own:
        return own, ""
    return [], (knowledge_text.NORMALIZE_SHIPPED_PICKED if ids else knowledge_text.NORMALIZE_NOTHING_PICKED)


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
        ok, said = normalize_dict.add(conn, body.dict_type, body.variant, body.standard, scope=body.scope)
        payload = _normalize_payload(conn, said)
    payload["ok"] = bool(ok)
    return payload


@router.post("/knowledge/normalize/confirm", dependencies=[Depends(_normalize_visible), *WRITABLE])
def normalize_confirm(body: IdsBody, user: WebUser = Depends(current_user)) -> dict:
    from bll.store import normalize_dict

    ids, none_said = _own_ids(body.ids)
    with open_conn() as conn:
        said = normalize_dict.confirm(conn, ids) if ids else none_said
        return _normalize_payload(conn, said)


@router.post("/knowledge/normalize/delete", dependencies=[Depends(_normalize_visible), *WRITABLE])
def normalize_delete(body: IdsBody, user: WebUser = Depends(current_user)) -> dict:
    from bll.store import normalize_dict

    ids, none_said = _own_ids(body.ids)
    with open_conn() as conn:
        said = normalize_dict.delete(conn, ids) if ids else none_said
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


@dataclass
class Listed:
    """一个页签列出来的样子（`list_tab`）。"""

    rows: list
    said: list
    #: 公司知识 / 行业通识那两张分类表读出来的样子（`classify.Shelf`）；规则页签、没要的是 None
    shelf: object = None
    #: 页的 id → 挂着的原件（`originals.describe`，只在 `detail` 时读；None = 未提供）
    originals: dict = field(default_factory=dict)
    #: 库里有没有还没上云的知识库原件（只在 `probe` 时看）
    unsent: bool = False
    #: 连不上库时那一句（「打不开数据库：…」）：两张分类表因此没读，人点分类动作时照它说、不说成「表没建」（铁律 6）
    db_said: str = ""


def _sorted_db(pages: list) -> list:
    """库里的页照 `store.list_pages` 的先后：待确认的在前，其次新的在前（补查进来的那几页插回原位）。"""
    return sorted(pages, key=lambda p: (0 if p.status == "pending" else 1, -(p.db_id or 0)))


def _tag_hits(conn, shelf, keyword: str, owner: str, status: str, have: list) -> tuple[list, str]:
    """关键词按标签命中、标题正文里却没有的那几页：列表按关键词查库只查标题正文（`store.list_pages`），标签在另一张表里——
    按编号补查（`store.pages_by_ids`，口径同列表：公司共享的 + 这个人自己的，规则、记忆、样本不交）。"""
    from bll.knowledge import store

    seen = {p.db_id for p in have if p.db_id is not None}
    ids = []
    for ref in sorted(shelf.tag_hit_refs(keyword)):
        if ref.startswith("db:") and ref[3:].isdigit() and int(ref[3:]) not in seen:
            ids.append(int(ref[3:]))
    if not ids:
        return [], ""
    return store.pages_by_ids(conn, ids, owner=owner, status=status)


def _unsent_originals(conn) -> bool:
    """库里有没有还没上云的知识库原件（补传之前先看一眼：没有就不起任务）。读不出当没有。"""
    from bll.store.customer_overview import KB_ORIGINAL_KIND

    try:
        row = conn.execute("SELECT id FROM files WHERE doc_kind = ? AND (oss_key IS NULL OR oss_key = '') LIMIT 1",
                           (KB_ORIGINAL_KIND,)).fetchone()
    except Exception:  # noqa: BLE001 - 看不出就当没有（下一次再看）
        _LOG.warning("看没上云的知识库原件没成", exc_info=True)
        return False
    return row is not None


def list_tab(tab: str, *, status: str = "", keyword: str = "", feature: str = "", owner_filter: str = "",
             detail: bool = False, probe: bool = False) -> Listed:
    """一个页签上列着的那几条（`bll/knowledge/listing.py`，电脑版面板同一份）。程序规则不摆，同电脑版。一条连接读完：
    - 公司知识 / 行业通识给了关键词（或 `detail`）时读两张分类表：文件里的页按标签命中的照留（`tags_of`），库里的页补查；
    - `detail`：再读这几页挂着的原件（列表那一页要）；`probe`：再看一眼库里有没有没上云的原件（补传那一道要）。"""
    from bll.errtext import said as said_of
    from bll.knowledge import listing
    from bll.knowledge.model import is_hard_rule
    from bll.knowledge.sources import current_owner_name, load_shipped
    from bll.store import db

    if tab not in LIST_TABS:
        # 2026-11-08 复核：认不得的页签名（memory、空串、随手写的）原先一路放行——`limits.tab_visible` 与 `features.allowed`
        # 对认不得的名字都当看得见——再被当成「公司知识」整份列出来：看不到公司知识库的账号、岗位用不了「公司知识」的人
        # 换个页签名就拿到全部标题与正文。同 `knowledge_maintain._check_tab`：只认这三页，别的一律 400
        raise bad_request("认不得这一页。")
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
    owner = current_owner_name()
    out = Listed(rows=[], said=[])
    got: list = []
    why = ""
    try:
        conn = db.connect()
    except OSError as exc:
        out.db_said = f"打不开数据库：{said_of(exc)}"
        out.said.append(out.db_said)
        conn = None
    if conn is not None:
        try:
            if not rules and (detail or keyword):
                from bll.knowledge import classify

                out.shelf = classify.load(conn)
            got, why = store.list_pages(conn, owner=owner, status=status, keyword=keyword, rules=rules)
            if keyword and out.shelf is not None and getattr(out.shelf, "ok", False):
                more, why_more = _tag_hits(conn, out.shelf, keyword, owner, status, got)
                got = _sorted_db(got + more)
                why = why or why_more
            if feature:
                got = [p for p in got if listing.feature_hit(p, feature)]
            if not rules:
                got = [p for p in got if listing.belongs(p, False, industry=industry)]
            if detail and not rules and got:
                from bll.knowledge import originals

                # 列着的都是他看得见的页（同电脑版面板）：原件「有一页他看得见的页引用着」不用再查
                out.originals = originals.describe(conn, got, shelf=out.shelf, pages_visible=True)
            if probe and not rules:
                out.unsent = _unsent_originals(conn)
        finally:
            conn.close()
        if why:
            out.said.append(why)
    shelf = out.shelf if out.shelf is not None and getattr(out.shelf, "ok", False) else None
    file_rows = listing.filter_file_rows(shipped, rules=rules, status=status, feature=feature, keyword=keyword,
                                         industry=industry, tags_of=shelf.tags_of if shelf is not None else None)
    rows = listing.merge(file_rows, got)
    if rules:
        rows = listing.owner_rows(rows, owner, owner_filter if owner_filter in ("shared", "mine") else "")
    if problems:
        out.said.append("知识文件里有几条没接进去：" + "；".join(problems))
    out.rows = rows
    return out


def rows_for(tab: str, *, status: str = "", keyword: str = "", feature: str = "", owner_filter: str = "") -> tuple:
    """一个页签上列着的那几条：(那几页, 要说的几句)（`list_tab`，不读原件）。"""
    got = list_tab(tab, status=status, keyword=keyword, feature=feature, owner_filter=owner_filter)
    return got.rows, got.said


# ---------------------------------------------------------------- 知识库原件补传（2026-11-08）

#: 补传知识库原件至少隔多久一次（秒）：同电脑版 `activity/main_window._SWEEP_INTERVAL_MS`（30 分钟，那边也是代码里的常量）
ORIGINAL_SWEEP_S = 30 * 60
#: 那件后台任务叫什么（任务器里按它认）
SWEEP_KIND = "knowledge_original_sweep"
_SWEEP_LOCK = threading.Lock()


def _now() -> float:
    """补传那一道的钟（单调钟；测试换它）。"""
    return time.monotonic()


def _sweep_slot(app_state) -> dict:
    """这个服务进程记着的上一次补传（挂在应用上：一家厂一个进程）。"""
    slot = getattr(app_state, "kb_original_sweep", None)
    if not isinstance(slot, dict):
        slot = {"at": None}
        setattr(app_state, "kb_original_sweep", slot)
    return slot


def _sweep_due(app_state) -> bool:
    """距上一次补传有没有超过 `ORIGINAL_SWEEP_S`（这个进程还没补传过也算）。只看、不记。"""
    with _SWEEP_LOCK:
        at = _sweep_slot(app_state).get("at")
    return at is None or _now() - float(at) >= ORIGINAL_SWEEP_S


def _claim_sweep(app_state) -> bool:
    """到点了就记下「这一次看过了」并回 True；两个请求同时到，只有先到的那一个回 True。"""
    with _SWEEP_LOCK:
        slot = _sweep_slot(app_state)
        at = slot.get("at")
        if at is not None and _now() - float(at) < ORIGINAL_SWEEP_S:
            return False
        slot["at"] = _now()
        return True


def sweep_originals(conn, app_state=None, should_stop=None) -> str:
    """补传一轮还没上云、种子就在这台服务器上的知识库原件（`originals.upload_missing`）。任务里调（任务里就是那个人）；
    给了 `app_state` 就记下这一次的时间（`GET knowledge/pages` 那一道按它算 30 分钟）。永不抛，回那一句（没有要传的是空串）。"""
    if app_state is not None:
        with _SWEEP_LOCK:
            _sweep_slot(app_state)["at"] = _now()
    try:
        from bll.knowledge import originals

        _ok, _bad, said = originals.upload_missing(conn, should_stop=should_stop)
    except Exception:  # noqa: BLE001 - 补传是锦上添花：出错不拦导入的结果
        _LOG.exception("补传知识库原件出错")
        return ""
    return str(said or "")


def _start_sweep(request: Request, user: WebUser, unsent: bool) -> None:
    """`GET knowledge/pages` 到点了：记下这一次看过了；库里有没上云的原件就起一件后台任务补传一轮。
    **交给重活那个池**（同拖进来 / 从文件导入那两件任务）：一轮最多传 `upload_missing` 那么多份、每份最大
    `originals.max_mb`，`put_object` 整份放在内存里——放在轻活池里会长时间占住一个轻活线程，几件并着传还会把
    1.6 GB 的那台服务器的内存一起吃掉；重活池同时只跑两件。"""
    app_state = request.app.state
    if not _claim_sweep(app_state) or not unsent:
        return

    def work(job) -> dict:
        from bll.store import db

        conn = db.connect()
        try:
            return {"result": sweep_originals(conn, None, should_stop=job.should_stop)}
        finally:
            conn.close()

    app_state.brain.jobs.submit(user.key, SWEEP_KIND, work, heavy=True)


# ---------------------------------------------------------------- 文件夹与标签：树、筛、交给浏览器的样子（2026-11-08）

@dataclass
class _ClassifyView:
    rows: list
    tree: list
    tags: list
    folders: list
    ok: bool = False
    can_edit: bool = False
    can_sort: bool = False
    node: str = "all"
    tag: str = ""
    folder: str = ""
    said: str = ""
    #: 两张表不在 / 读不出时那一句（`Shelf.said`）：刷新时不说；人点「新建文件夹」「整理分类」时浏览器照它说（同电脑版 `_missing`）
    missing: str = ""


def _resolve_node(shelf, section: str, node: str) -> tuple[str, str]:
    """`node` 参数 → 树上那一格的键（all / none / 编号）与认不出时那一句。认键，也认路径（「工艺 / 钢化」「未分类」）。"""
    from bll.knowledge import classify

    text = str(node or "").strip()
    if not text or text in (classify.ALL_KEY, classify.ALL_NAME):
        return classify.ALL_KEY, ""
    if text == classify.NONE_KEY:
        return classify.NONE_KEY, ""
    if text.isdigit():
        f = shelf.folders.get(int(text))
        return (str(f.id), "") if f is not None and f.section == section else (classify.ALL_KEY, classify.GONE_SAID)
    found = shelf.resolve_path(section, text)
    if found is None:
        return classify.ALL_KEY, f"没有「{text}」这个文件夹。"
    return classify.node_key(found), ""


def _can_sort(rows: list, section: str) -> bool:
    """「整理分类」那颗键亮不亮：能动文件夹结构的人亮；不能的只在这一页签上有他自己的个人页时亮（只放进已有的文件夹，
    `sorting.allowed`）。判据在 bll，这里只挑交给它哪几页。"""
    from bll.knowledge import classify, sorting
    from bll.knowledge.sources import current_owner_name

    if classify.can_edit(section):
        return True
    me = current_owner_name()
    mine = [p for p in rows if me and (p.owner or "") == me]
    return bool(mine) and bool(sorting.allowed(mine, section)[0])


def _classify_view(shelf, rows: list, section: str, node: str, tag: str, *, unreachable: str = "") -> _ClassifyView:
    """树、标签下拉、平铺的路径，与按 `node` / `tag` 筛过的行（这两个参数只给明言AI 与测试；浏览器自己筛）。
    `unreachable`：连不上库时那一句（`Listed.db_said`）。那时两张表根本没读（`shelf` 是 None），人点分类动作时照它说，
    **不说成「表没建」**——没读过就不知道表在不在（铁律 6）；读过、不在 / 没权限的才照 `Shelf.said` 说。"""
    from bll.knowledge import classify

    ok = bool(shelf is not None and getattr(shelf, "ok", False))
    can_edit = classify.can_edit(section)
    can_sort = _can_sort(rows, section)
    if not ok:
        whole = classify.Node(key=classify.ALL_KEY, name=classify.ALL_NAME, count=len(rows), folder_id=None)
        if shelf is None:
            missing = str(unreachable or "")
        else:
            missing = str(getattr(shelf, "said", "") or "") or classify.MISSING_SAID
        return _ClassifyView(rows=list(rows), tree=[whole], tags=[], folders=[], ok=False, can_edit=can_edit,
                             can_sort=can_sort, missing=missing)
    key, said = _resolve_node(shelf, section, node)
    tag_t = classify.norm_tag(tag)
    folder = "" if key == classify.ALL_KEY else shelf.path_text(classify.node_folder(key))
    return _ClassifyView(rows=classify.pick(shelf, rows, key, tag_t), tree=classify.nodes(shelf, rows, section, tag_t),
                         tags=classify.tag_choices(shelf, rows, key), folders=shelf.choices(section), ok=True,
                         can_edit=can_edit, can_sort=can_sort, node=key, tag=tag_t, folder=folder, said=said)


def _node_json(n) -> dict:
    return {"key": str(n.key), "name": n.name, "count": int(n.count), "depth": int(n.depth),
            "folder_id": n.folder_id, "parent": str(n.parent or ""), "path": n.path}


def original_json(orig) -> dict | None:
    """一页挂着的原件交给浏览器的样子（`Original.to_dict`，预览方式换成网页上的那几种）。**看不见的与没有的一样**：交 None
    （「未提供」），不交编号。"""
    if orig is None or not getattr(orig, "visible", False):
        return None
    from web.server.routers.resources import _preview_of

    out = orig.to_dict()
    out["preview"] = _preview_of({"file_name": orig.name})
    return out


def classify_menu() -> dict:
    """树上、行上、标签下拉右键那几项与几颗键的名字（`maintain.MENU_*`，电脑版右键同一份）。"""
    from bll.knowledge import classify, maintain

    return {"to_folder": maintain.MENU_TO_FOLDER, "add_tag": maintain.MENU_ADD_TAG,
            "remove_tag": maintain.MENU_REMOVE_TAG, "new_folder": maintain.MENU_NEW_FOLDER,
            "new_sub": maintain.MENU_NEW_SUB, "rename": maintain.MENU_RENAME, "delete_folder": maintain.MENU_DEL_FOLDER,
            "tag_drop": maintain.MENU_TAG_DROP, "sort": maintain.MENU_SORT, "none": classify.NONE_NAME,
            "all": classify.ALL_NAME}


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
def pages_list(request: Request, tab: str = "pages", status: str = "", keyword: str = "", feature: str = "",
               owner_filter: str = "", node: str = "", tag: str = "", user: WebUser = Depends(current_user)) -> dict:
    """「公司知识」（tab=pages）、「行业通识」（tab=industry，2026-10-26）与「AI 规矩」（tab=skills）的列表：怎么筛、怎么合、每一格摆什么全在
    `bll/knowledge/listing.py`（电脑版面板同一份）。程序规则（随程序发的那几条）不摆，同电脑版。
    「冲突」那一列（第 7 期）：程序查的收件规则之间的那一种谁打开都有；AI 体检的那一种只读缓存，没体检过的由页面另起一件任务去查
    （`audited` 为假、`audit` 为真时页面去起），查完再列一次就摆上了。
    文件夹、标签与原件（2026-11-08）见文件头；`node`（树上那一格的键或路径）/ `tag` 只给明言AI 与测试，浏览器交的是整份、自己筛。"""
    from bll.knowledge import classify, listing, maintain
    from bll.knowledge.model import STATUS_ZH, is_inbox_rule
    from bll.knowledge.sources import current_owner_name

    rules = tab == "skills"
    industry = tab == "industry"
    keyword, status = keyword.strip(), status.strip()
    due = (not rules) and _sweep_due(request.app.state)
    listed = list_tab(tab, status=status, keyword=keyword, feature=feature, owner_filter=owner_filter,
                      detail=not rules, probe=due)
    rows, said = listed.rows, listed.said
    if due:
        _start_sweep(request, user, listed.unsent)
    view = None if rules else _classify_view(listed.shelf, rows, tab, node, tag, unreachable=listed.db_said)
    shown = view.rows if view is not None else rows
    if view is not None and view.said:
        said.append(view.said)
    st_zh = STATUS_ZH.get(status, status)
    if not shown and not said:
        said.append(listing.empty_fact(keyword, st_zh, rules=rules, industry=industry,
                                       folder=view.folder if view is not None else "",
                                       tag=view.tag if view is not None else ""))
    inp, findings, audited = conflicts_for(current_owner_name()) if rules else (None, [], True)
    cols = listing.columns(rules, industry=industry)
    # 两张分类表没建：「标签」那一列不摆（计划第五节「表不在时」）
    tag_col = cols.index(listing.TAGS_COLUMN) if (view is not None and not view.ok and listing.TAGS_COLUMN in cols) else -1
    if tag_col >= 0:
        cols = cols[:tag_col] + cols[tag_col + 1:]
    shelf = listed.shelf if view is not None and view.ok else None
    labelable: dict = {}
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
    for p in shown:
        cell = ""
        if inp is not None:
            cell = maintain.conflict_cell(maintain.related_hits(p.id, inp.program, findings), inp.pages)
        tags = list(shelf.tags_of(p)) if shelf is not None else []
        values = listing.row_values(p, rules, conflict=cell,
                                    sentence=listing.inbox_sentence(p) if is_inbox_rule(p) else None,
                                    industry=industry, tags=tags)
        if tag_col >= 0:
            values = values[:tag_col] + values[tag_col + 1:]
        row = {"id": str(p.id), "values": values, "conflict": cell,
               "shipped_edit": bool(not rules and maintain.shipped_edit(p, shipped_slugs)),
               **_page_detail(p, rules=rules, industry=industry)}
        if not rules:
            fid = shelf.folder_of(p) if shelf is not None else 0
            # 他改不改得动这一页的文件夹与标签（按 段 + 归属 判一次；判据 `classify.can_label`，自己的个人页不要「维护知识库」）
            key = (classify.section_of(p), p.owner or "")
            if key not in labelable:
                labelable[key] = bool(shelf is not None and classify.can_label([p]))
            row.update({"tags": tags, "folder_id": int(fid), "folder": shelf.path_text(fid) if shelf is not None else "",
                        "original": original_json(listed.originals.get(str(p.id))), "labelable": labelable[key]})
        out_rows.append(row)
    note = maintain.conflict_note(len(inp.program), len(findings)) if inp is not None else ""
    shapes = {}
    if view is not None:
        # 浏览器里点树节点、换标签筛空了时那一句（同 `listing.empty_fact`，留 {folder} / {tag} 两个空位给浏览器填）
        shapes = {"folder": listing.empty_fact(keyword, st_zh, industry=industry, folder="{folder}"),
                  "tag": listing.empty_fact(keyword, st_zh, industry=industry, tag="{tag}"),
                  "both": listing.empty_fact(keyword, st_zh, industry=industry, folder="{folder}", tag="{tag}")}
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
        # 文件夹与标签（2026-11-08，公司知识 / 行业通识；AI 规矩那一页签这几样是空的）
        "tree": [_node_json(n) for n in view.tree] if view is not None else [],
        "tags": [{"tag": t, "count": int(n)} for t, n in view.tags] if view is not None else [],
        "folders": [{"id": int(fid), "path": path} for fid, path in view.folders] if view is not None else [],
        "classify": {"ok": bool(view is not None and view.ok), "can_edit": bool(view is not None and view.can_edit),
                     "can_sort": bool(view is not None and view.can_sort),
                     "said": view.missing if view is not None else ""},
        "node": view.node if view is not None else "",
        "tag": view.tag if view is not None else "",
        "empty_shapes": shapes,
        "classify_menu": classify_menu() if view is not None else {},
    }
