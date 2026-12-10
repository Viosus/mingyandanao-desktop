"""「客户资料」那扇窗与「导入客户资料表」（2026-10-26 网页版第 2 期），照电脑版资源页的
`customer_profile_dialog` / `save_customer_profile` / `_import_customer_list` 与对话框 `ui/widgets/customer_dialog.py`。

这是本厂公司库里的 `customers` 表（合同落款、报价、AI 用的那一份），**不是**侧栏「客户」页（那是明言大脑服务器上的客户档案，
手机端与电脑版同一份，见 `brain_pages.py`）。两份之间的「双端同步」在 `customer_sync.py`，挂在这个 router 底下（app.py 只登记这一个）。

判据与字一律在 bll：窗上的名字、只读那几行摆什么、「改了哪几格」「存之前查什么」「存」在 `bll/widgets/customer_profile_text.py`，
字段名册与校验在 `bll/store/customers.py`——电脑版对话框与资源页调的是同一份。这里只做电脑版界面上做的那几件：

- `GET open?name=`：打开哪一家。名字先认标准名、再认简称 / 别名（`customers.get_customer`）；认出来 = 改那一家（名字只读、
  名字下面摆来源事实），认不出 = 新建（名字照填进来的、能改）；名字空着不开窗，回那一句（`NO_CURRENT`）。
- `POST save`：名字空着、哪一格过不了校验都不存（窗不关、说那一句）；改已有的那一家只写打开之后改过的格子——比的是浏览器交回来的
  「打开时的样子」（`original`），不是存之前现读的（不然别处这期间改过、而这扇窗里没动的格子会被盖回去）。存不记更改记录、
  这扇窗也不删客户（电脑版都没有）。
- `POST import_xlsx`：浏览器交上来的文件（上传暂存的号，`web/server/staging.py`）照电脑版那条路导进来——`importer.import_paths`
  按内容认出客户资料表就逐条建档 / 只补空格，认不出的照导入资料那条路处理（电脑版「导入客户资料表」选文件的窗也收「所有文件」）；
  `customer` / `order_id` 是资源页此刻的当前客户与当前单（同电脑版 `ctx`）。后台任务，底栏那枚环照 `progress` 走；上了云的暂存那一份删掉，
  没上云的留着（那一行的 `src_path` 指着它）。
- `GET` 列表：按关键词列（名称 / 简称 / 编号 / 联系人 / 别名包含），给挑客户用；与 AI 的 `get_customer_info` 同一个函数。
"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from web.server.deps import WRITABLE, WebUser, current_user
from web.server.features import require_feature
from web.server.routers import customer_sync

router = APIRouter()
router.include_router(customer_sync.router)

#: 列表一次最多给多少
LIST_MAX = 500


@contextmanager
def _open() -> Iterator[Any]:
    """开库；连不上说「打不开数据库：原因」（同电脑版那两处）。"""
    from bll.errtext import said
    from bll.store import db
    from bll.widgets import customer_profile_text as cpt

    try:
        conn = db.connect()
    except OSError as exc:
        raise HTTPException(status_code=503, detail=f"{cpt.DB_FAILED}{said(exc)}") from exc
    try:
        yield conn
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001 - 关不掉不影响已经交出去的结果
            pass


def _profile(row: Optional[Dict[str, Any]], name: str) -> dict:
    """窗要摆的那一家：改已有的（名字只读、带来源事实）/ 新建（名字照填进来的）。"""
    from bll.widgets import customer_profile_text as cpt

    readonly = [{"key": k, "label": label, "value": value} for k, label, value in cpt.readonly_cells(row)] if row else []
    return {
        "id": int(row["id"]) if row else None,
        "is_new": row is None,
        "title": cpt.TITLE_EDIT if row else cpt.TITLE_NEW,
        "name": str(row.get("name") or "") if row else name,
        "readonly": readonly,
        "values": cpt.editor_values(row),
    }


def _row_json(row: Dict[str, Any]) -> dict:
    from bll.store.customers import EDITABLE_FIELDS

    out = {"id": int(row["id"]), "name": str(row.get("name") or "")}
    for key, _label in EDITABLE_FIELDS:
        out[key] = str(row.get(key) or "")
    out["customer_no"] = str(row.get("customer_no") or "")
    return out


@router.get("/customer_profiles/meta")
def meta(user: WebUser = Depends(current_user)) -> dict:
    """窗上的名字与几句结果（出自 `customer_profile_text`，同电脑版那扇窗与资源页）。"""
    from bll.store.customers import EDITABLE_FIELDS
    from bll.widgets import customer_profile_text as cpt

    return {
        "title_edit": cpt.TITLE_EDIT, "title_new": cpt.TITLE_NEW, "name_label": cpt.NAME_LABEL,
        "save": cpt.SAVE_TEXT, "cancel": cpt.CANCEL_TEXT, "missing": cpt.MISSING,
        "menu": cpt.MENU_TEXT, "button": cpt.BUTTON_TEXT,
        "fields": [{"key": k, "label": label, "multiline": k == "note"} for k, label in EDITABLE_FIELDS],
        "said": {"no_current": cpt.NO_CURRENT, "row_no_customer": cpt.ROW_NO_CUSTOMER, "unchanged": cpt.UNCHANGED,
                 "no_file_picked": cpt.NO_FILE_PICKED},
        "import": {"menu": cpt.IMPORT_MENU, "title": cpt.IMPORT_PICK_TITLE, "filter_name": cpt.IMPORT_FILTER_NAME,
                   "suffix": cpt.IMPORT_SUFFIX, "verb": cpt.IMPORTING},
    }


@router.get("/customer_profiles")
def list_profiles(q: str = "", limit: int = 200, user: WebUser = Depends(current_user)) -> dict:
    from bll.store.customers import list_customers

    lim = max(1, min(int(limit or 200), LIST_MAX))
    with _open() as conn:
        rows = list_customers(conn, q, limit=lim)
    return {"rows": [_row_json(dict(r)) for r in rows]}


@router.get("/customer_profiles/open")
def open_profile(name: str = "", user: WebUser = Depends(current_user)) -> dict:
    """打开这个名字的客户资料（认出来改那一家，认不出新建）。名字空着不开，回那一句。"""
    from bll.store.customers import get_customer
    from bll.widgets import customer_profile_text as cpt

    text = (name or "").strip()
    if not text:
        return {"opened": False, "text": cpt.NO_CURRENT}
    with _open() as conn:
        row = get_customer(conn, text)
    return {"opened": True, "profile": _profile(row, text)}


@router.get("/customer_profiles/{cid}")
def get_profile(cid: int, user: WebUser = Depends(current_user)) -> dict:
    from bll.store.customers import get_customer

    with _open() as conn:
        row = get_customer(conn, customer_id=int(cid))
    if row is None:
        raise HTTPException(status_code=404, detail=f"没有 id 为 {int(cid)} 的客户。")
    return {"opened": True, "profile": _profile(row, str(row.get("name") or ""))}


class SaveBody(BaseModel):
    name: str = ""
    values: Dict[str, Any] = {}
    customer_id: Optional[int] = None
    #: 打开时每一格的样子（改已有的那一家时只写和它不一样的格子）
    original: Optional[Dict[str, Any]] = None


@router.post("/customer_profiles/save", dependencies=WRITABLE)
def save_profile(body: SaveBody, user: WebUser = Depends(current_user)) -> dict:
    """存（新建或修改）。过不了就不存、回那一句（窗不关）；存了回那一句结果（电脑版写进资源页提示条的那一句）。"""
    from bll.widgets import customer_profile_text as cpt

    name = cpt.dialog_name(body.name)
    values = cpt.clean_values(body.values)
    problem = cpt.problem(name, values)
    if problem:
        return {"outcome": "invalid", "text": problem}
    if body.customer_id is None:
        fields = values
    else:
        fields = cpt.changed_values({k: v for k, v in (body.original or {}).items() if isinstance(k, str)}, values)
    with _open() as conn:
        said = cpt.save_profile(conn, name, fields, customer_id=body.customer_id)
    return {"outcome": "saved", "text": said}


# ════════════════════════════════════════════════════════════════════ 导入客户资料表


class ImportBody(BaseModel):
    tokens: List[str] = []
    customer: str = ""
    order_id: Optional[int] = None


def _visible(conn, oid: int) -> bool:
    """这一单这个人看得见没有（只看已确认的账号看不见的单一律当不在，同资源页）。"""
    from bll.store import customer_overview
    from bll.store.order_filter import LedgerFilter

    return bool(customer_overview.list_orders(conn, LedgerFilter(order_ids=(int(oid),))))


def _tidy_staged(conn, paths: List[Path]) -> None:
    """进了库的暂存那一份：上了云的删掉、没上云的打「用过」的记号（它是唯一的那一份）；没进库的留给过时扫掉。"""
    from web.server import staging

    for path in paths:
        row = conn.execute("SELECT id FROM files WHERE src_path = ? ORDER BY id DESC LIMIT 1", (str(path),)).fetchone()
        if row is None:
            continue
        fid = row["id"] if hasattr(row, "keys") else row[0]
        staging.drop_if_on_cloud(conn, path, fid)


@router.post("/customer_profiles/import_xlsx", dependencies=[Depends(require_feature("orders.import")), *WRITABLE])
def import_xlsx(body: ImportBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「导入客户资料表」：后台任务里照电脑版那条路导进来（`importer.import_paths`），回任务号。
    任务的结果是 {"text": 汇总那一句, "parsed_any": 有没有真解析出东西}；进度事件 {"done", "total", "name", "verb"}。"""
    from web.server import staging

    paths = staging.take(user, body.tokens)
    oid = int(body.order_id) if body.order_id is not None else None
    if oid is not None:
        with _open() as conn:
            if not _visible(conn, oid):
                raise HTTPException(status_code=404, detail="这一单已不在当前范围里（被筛掉或删了）。")
    customer = (body.customer or "").strip()
    state = request.app.state.brain

    def run(job) -> dict:
        from bll.sources import importer
        from bll.store import db
        from bll.widgets import customer_profile_text as cpt
        from web.server.routers.badges import invalidate_stages

        def report(done: int, total: int, name: str) -> None:
            job.progress(done=int(done), total=int(total), name=str(name or ""), verb=cpt.IMPORTING)

        conn = db.connect()
        try:
            _results, said, parsed_any = importer.import_paths(conn, [str(p) for p in paths], customer=customer,
                                                                order_id=oid, progress=report)
            _tidy_staged(conn, paths)
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
        invalidate_stages()
        return {"text": said, "parsed_any": bool(parsed_any)}

    job = state.jobs.submit(user.key, "import_customer_list", run, heavy=True)
    return {"job": job.id}
