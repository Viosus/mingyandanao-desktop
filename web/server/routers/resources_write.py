"""资源页的写那一半（2026-10-26 网页版第 2 期），照电脑版 `activity/orders_activity.py` 的那几颗键与右键菜单。

真干活的都是 bll（与电脑版同一份），路由只组装：
- 导入资料：浏览器先把文件交进暂存（`web/server/staging.py`，回号），这里收号、换回服务器上的路径，在任务器里跑
  `importer.import_paths`（与电脑版同一个导入循环，归到这一单 / 这个客户名下）；进度交给底栏的环（动词「正在导入」）。
  导完：那一行上了云的删掉暂存那份，没上云的留着（那一行的 `src_path` 指着它，`blobs.materialize` 以后拿它补传）；
- 放入已制合同：`folder_actions.put_final_contracts`（登记档案不解析 + 单据类型记成已制合同）；
- 改单据类型（含「放进已制合同」「移出已制合同」）：`folder_actions.set_doc_kinds`；
- 删除文件 / 订单：不带 `confirm` 先回要问的那一句（`folder_actions.delete_*_question`，电脑版确认框同一句），带了才删；
- 新建一单、填 / 改 / 清订单号、改状态（含「信息收集完全」那颗键）：`order_ops.create_order / set_order_no / set_status`。

**只动他看得见的**：订单与文件都先过一遍「这个人看不看得见」（只看已确认的账号看不见的单与文件当没有），
建单的闸门在 `order_ops.create_order` 里（只看已确认的账号建不了，同电脑版灰着的那几颗键）。
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from web.server import staging
from web.server.db import bad_request, open_conn
from web.server.deps import WRITABLE, WebUser, current_user
from web.server.routers.resources import _file_row, _visible_order
from web.server.features import require_feature

router = APIRouter()

#: 导入那一趟底栏上的动词（同电脑版 `run_import(label="正在导入")`）
IMPORT_VERB = "正在导入"


def _needs(key: str) -> list:
    """岗位用不了这一样（2026-11-02，`bll/auth/features`）：那一条接口 403、照实说一句（浏览器上那颗键也不摆）。"""
    return [Depends(require_feature(key)), *WRITABLE]


def _bad(exc: Exception):
    from bll.errtext import said

    return bad_request(said(exc))


def _ids(values) -> list[int]:
    out: list[int] = []
    for v in values or []:
        try:
            out.append(int(v))
        except (TypeError, ValueError):
            continue
    return out


def _visible_files(conn, ids: list[int]) -> list[dict]:
    return [_file_row(conn, fid) for fid in ids]


def _visible_orders(conn, ids: list[int]) -> list[dict]:
    return [_visible_order(conn, oid) for oid in ids]


def _shown_name(row: dict) -> str:
    from bll.ai.tools import name_of

    return name_of(row) or f"文件{row.get('id')}"


def _settle_staged(conn, paths: list[Path]) -> None:
    """导完了：每一份暂存的文件，库里有一行的 `src_path` 就是它 → 上了云删掉、没上云留着；没有那一行（没导成、
    或同一份内容早登记过、拿回的是原来那一行）→ 这一份用不上，删掉。"""
    import shutil

    for p in paths:
        row = conn.execute("SELECT id FROM files WHERE src_path = ? ORDER BY id DESC LIMIT 1", (str(p),)).fetchone()
        if row is None:
            shutil.rmtree(Path(p).parent, ignore_errors=True)
            continue
        fid = row["id"] if hasattr(row, "keys") else row[0]
        staging.drop_if_on_cloud(conn, p, fid)


def _reporter(job, verb: str):
    def report(done, total, name=""):
        try:
            job.progress(done=int(done), total=int(total), label=str(name or ""), verb=verb)
        except (TypeError, ValueError):
            pass
    return report


# ── 导入资料 ─────────────────────────────────────────────────────────────


class ImportBody(BaseModel):
    tokens: list[str] = Field(default_factory=list)
    order_id: int | None = None
    customer: str = ""


@router.post("/resources/import", dependencies=_needs("orders.import"))
def import_files(body: ImportBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「导入资料」/ 拖进来 / 粘贴：归到这一单（`order_id`，开着的那个文件夹或拖到的那张卡片）或这个客户名下。"""
    paths = staging.take(user, body.tokens)
    customer = str(body.customer or "").strip()
    order_id = None
    if body.order_id is not None:
        with open_conn() as conn:
            row = _visible_order(conn, int(body.order_id))
        order_id = int(body.order_id)
        customer = str(row.get("customer") or "").strip()

    def work(job):
        from bll.sources import importer
        from bll.store import db

        conn = db.connect()
        try:
            results, said, parsed_any = importer.import_paths(
                conn, [str(p) for p in paths], customer=customer, order_id=order_id,
                progress=_reporter(job, IMPORT_VERB))
            _settle_staged(conn, paths)
            landed = sorted({int(r.order_id) for r in results if getattr(r, "order_id", None) is not None})
            return {"result": said, "parsed_any": bool(parsed_any), "order_ids": landed,
                    "file_ids": [int(r.file_id) for r in results if r.file_id is not None]}
        finally:
            conn.close()

    state = request.app.state.brain
    return {"job_id": state.jobs.submit(user.key, "import", work, heavy=True).id}


# ── 已制合同 ─────────────────────────────────────────────────────────────


class FinalBody(BaseModel):
    tokens: list[str] = Field(default_factory=list)
    order_id: int


@router.post("/resources/final_contracts", dependencies=_needs("orders.final"))
def put_final(body: FinalBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「放入已制合同」：登记档案（不解析）+ 上云 + 单据类型记成已制合同，放进这一单专门那一格。"""
    from bll.store import folder_actions

    paths = staging.take(user, body.tokens)
    with open_conn() as conn:
        row = _visible_order(conn, int(body.order_id))
    oid = int(body.order_id)
    customer = str(row.get("customer") or "").strip()

    def work(job):
        from bll.store import db

        conn = db.connect()
        try:
            _done, said, ok = folder_actions.put_final_contracts(
                conn, [str(p) for p in paths], oid, customer, _reporter(job, folder_actions.FINAL_IMPORT_LABEL))
            _settle_staged(conn, paths)
            return {"result": said, "ok": bool(ok), "order_id": oid}
        finally:
            conn.close()

    state = request.app.state.brain
    return {"job_id": state.jobs.submit(user.key, "final_contracts", work, heavy=True).id}


# ── 单据类型 ─────────────────────────────────────────────────────────────


@router.get("/resources/doc_kinds")
def doc_kinds(user: WebUser = Depends(current_user)) -> dict:
    """「改单据类型」那一扇的选项（电脑版同一份：`EDITABLE_DOC_KINDS` 按 `DOC_KIND_ZH` 起名）。"""
    from bll.store import folder_actions
    from bll.store.customer_overview import DOC_KIND_ZH, EDITABLE_DOC_KINDS, FINAL_CONTRACT_KIND

    return {"kinds": [{"key": k, "label": DOC_KIND_ZH.get(k, k)} for k in EDITABLE_DOC_KINDS],
            "final": FINAL_CONTRACT_KIND, "title": folder_actions.DOC_KIND_TITLE,
            # 问句里的份数在浏览器里填（`{n}`）；拼出来与电脑版 `doc_kind_prompt` 逐字相同
            "prompt": folder_actions.doc_kind_prompt(0).replace("0", "{n}", 1)}


class DocKindBody(BaseModel):
    ids: list[int] = Field(default_factory=list)
    kind: str


@router.post("/resources/files/doc_kind", dependencies=WRITABLE)
def set_doc_kind(body: DocKindBody, user: WebUser = Depends(current_user)) -> dict:
    """改选中那几份的单据类型；「放进已制合同」= 改成已制合同，「移出已制合同」= 改回未分类（`unknown`）。"""
    from bll.store import folder_actions
    from bll.store.customer_overview import EDITABLE_DOC_KINDS, FINAL_CONTRACT_KIND

    kind = str(body.kind or "").strip()
    if kind not in set(EDITABLE_DOC_KINDS) | {FINAL_CONTRACT_KIND, "unknown"}:
        raise bad_request("没有这种单据类型，单据类型没改。")
    ids = _ids(body.ids)
    if not ids:
        return {"result": folder_actions.NO_FILES_PICKED}
    with open_conn() as conn:
        _visible_files(conn, ids)
        said = folder_actions.set_doc_kinds(conn, ids, kind)
    return {"result": said}


# ── 归到订单 ─────────────────────────────────────────────────────────────


@router.get("/resources/order_picker")
def order_picker(customer: str = "", user: WebUser = Depends(current_user)) -> dict:
    """「归到哪一单」那一扇的候选（电脑版同一份：`orders_for_selector` + `order_label`，最近的在前；
    只看已确认的账号只列他看得见的）。第一项是「（取消归属）」。"""
    from bll.store import folder_actions
    from bll.store.order_ops import order_label, orders_for_selector

    names = [customer.strip()] if customer.strip() else []
    with open_conn() as conn:
        rows = orders_for_selector(conn, names)
    return {"title": folder_actions.BIND_TITLE, "prompt": folder_actions.BIND_PROMPT,
            "unbind": folder_actions.UNBIND_LABEL,
            "orders": [{"id": int(r["id"]), "label": order_label(r)} for r in rows]}


class BindBody(BaseModel):
    ids: list[int] = Field(default_factory=list)
    #: None = 取消归属
    order_id: int | None = None


@router.post("/resources/files/bind", dependencies=WRITABLE)
def bind_files(body: BindBody, user: WebUser = Depends(current_user)) -> dict:
    """把选中那几份归到某一单（连带解析出来的料单 / 合同 / 任务单一起挂，`order_ops.bind_files`）；`order_id` 空 = 取消归属。"""
    from bll.store.order_ops import bind_files as _bind

    ids = _ids(body.ids)
    with open_conn() as conn:
        _visible_files(conn, ids)
        if body.order_id is not None:
            _visible_order(conn, int(body.order_id))
        try:
            said = _bind(conn, None if body.order_id is None else int(body.order_id), ids)
        except ValueError as exc:
            raise _bad(exc) from exc
    return {"result": said}


# ── 删除 ─────────────────────────────────────────────────────────────────


class DeleteBody(BaseModel):
    ids: list[int] = Field(default_factory=list)
    confirm: bool = False
    #: 订单：`menu` = 右键菜单（问「从列表中删除选中的 N 条订单？」），`button` = 订单概况那颗「删除订单」（问「删除订单号「X」这一单？」）
    via: str = "menu"


@router.post("/resources/files/delete", dependencies=_needs("orders.delete"))
def delete_files(body: DeleteBody, user: WebUser = Depends(current_user)) -> dict:
    """删文件：不带 `confirm` 先回那一句问（电脑版确认框同一句），带了才删（`deletes.delete_files`）。"""
    from bll.store import folder_actions
    from bll.store.deletes import delete_files as _delete

    ids = _ids(body.ids)
    if not ids:
        return {"result": folder_actions.NO_DELETE_PICKED}
    with open_conn() as conn:
        rows = _visible_files(conn, ids)
        if not body.confirm:
            return {"ask": folder_actions.delete_files_question([_shown_name(r) for r in rows], len(ids))}
        said = _delete(conn, ids)
    return {"result": said}


@router.post("/resources/orders/delete", dependencies=_needs("orders.delete"))
def delete_orders(body: DeleteBody, user: WebUser = Depends(current_user)) -> dict:
    """删订单（只删这几单本身，名下单据全保留）：不带 `confirm` 先回那一句问——
    订单概况那颗「删除订单」问「删除订单号「X」这一单？」，右键菜单问「从列表中删除选中的 N 条订单？」（电脑版同两处）。"""
    from bll.store import folder_actions
    from bll.store.order_ops import order_said_of

    ids = _ids(body.ids)
    if not ids:
        return {"result": folder_actions.NO_ORDER_PICKED}
    with open_conn() as conn:
        rows = _visible_orders(conn, ids)
        if not body.confirm:
            if body.via == "button" and len(rows) == 1:
                ask = folder_actions.delete_order_question(str(rows[0].get("order_no") or ""),
                                                           order_said_of(conn, ids[0]))
            else:
                ask = folder_actions.delete_rows_question(len(rows), "订单")
            return {"ask": ask}
        said = folder_actions.delete_orders(conn, ids)
    return {"result": said}


# ── 订单：新建、订单号、状态 ─────────────────────────────────────────────


class CreateBody(BaseModel):
    customer: str = ""
    order_no: str = ""
    project_name: str = ""
    order_date: str = ""
    delivery_date: str = ""


@router.post("/resources/orders", dependencies=_needs("orders.new"))
def create_order(body: CreateBody, user: WebUser = Depends(current_user)) -> dict:
    """「新建订单文件夹」：建一单（订单号可以空着），回它的编号；浏览器接着进这个文件夹。"""
    from bll.store.order_ops import create_order as _create, order_said_of
    from bll.widgets import folder_text

    with open_conn() as conn:
        try:
            oid, no = _create(conn, customer=str(body.customer or "").strip(), project_name=body.project_name,
                              order_date=body.order_date, delivery_date=body.delivery_date, order_no=body.order_no)
        except ValueError as exc:
            raise _bad(exc) from exc
        opened = folder_text.folder_opened(str(no or ""), order_said_of(conn, int(oid)), 0)
    return {"order_id": int(oid), "result": f"已新建一单，{opened}。"}


class OrderNoBody(BaseModel):
    order_no: str = ""


@router.post("/resources/orders/{oid}/order_no", dependencies=_needs("orders.edit"))
def set_order_no(oid: int, body: OrderNoBody, user: WebUser = Depends(current_user)) -> dict:
    """填 / 改 / 清这一单的订单号（空串 = 清掉）；名下资料不动（`order_ops.set_order_no`）。"""
    from bll.store.order_ops import set_order_no as _set

    with open_conn() as conn:
        _visible_order(conn, oid)
        try:
            said = _set(conn, int(oid), str(body.order_no or "").strip())
        except ValueError as exc:
            raise _bad(exc) from exc
    return {"result": said}


class StatusBody(BaseModel):
    ids: list[int] = Field(default_factory=list)
    status: str


@router.post("/resources/orders/status", dependencies=_needs("orders.edit"))
def set_status(body: StatusBody, user: WebUser = Depends(current_user)) -> dict:
    """改一单或几单的状态（右键「改状态」、文件夹那一行的「信息收集完全」）：判据在 `order_ops.set_status`。"""
    from bll.store import folder_actions
    from bll.store.order_ops import set_status as _set

    ids = _ids(body.ids)
    if not ids:
        return {"result": folder_actions.NO_ORDER_PICKED}
    with open_conn() as conn:
        _visible_orders(conn, ids)
        try:
            said = _set(conn, ids, body.status)
        except ValueError as exc:
            raise _bad(exc) from exc
    return {"result": said}
