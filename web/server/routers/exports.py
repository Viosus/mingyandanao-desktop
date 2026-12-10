"""交付页、导出台账、「按库里这一单出订单 / 合同」的前置、导出产物的下载（2026-10-26 网页版第 2 期）。

照电脑版 `activity/deliver_activity.py` 与资源页 `_export_doc` / `export_ledger`；判据与那几句话都在
`bll/exports_flow.py`（电脑版同一份），这里只组装：
- `GET  /api/deliver`：导出历史（只看已确认的账号只列已确认的单上的）、带价那条能不能导、「生成合同文书」按哪一单预填；
- `POST /api/deliver/export`：三条全库导出（提料分单 / 带价料单 / 生产任务单），后台任务；带价那条先判看价权限
  （`can_see_price`，判不出按没有权限，fail closed）；
- `POST /api/exports/ledger`：按检索栏的条件当场查任务单导台账（后台任务）；客户 = 检索栏精确命中的标准名，否则当前单的客户；
- `GET  /api/exports/precheck`：出订单 / 合同之前那几步（开表单 / 转报价 / 不出）。网页版第 6 期之前没有报价页：
  转报价那一种交 `stay_said`（同一个原因，结尾说「没有导出」，不说「已转到报价页」）；
- `GET  /api/exports/files/{fid}/content`：取一份导出产物。上了云的交给资源页那个接口（`/api/files/{fid}/content`，
  同一份缓存与核哈希）；**没上成云、而本体就在这个进程的导出目录里**的（网页版自己导出的，上云失败只进日志、不抛），
  直接从磁盘交——那是读，不是补传（补传是写，资源页那个接口为此拒收没上云的行）。

产物落 `<data_root>/exports/`（服务器的数据盘），登记进 `files`（`register_export`，交付阶段数的就是它）并上云，
同电脑版；做完作废侧栏阶段角标。
"""

from __future__ import annotations

import logging
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from web.server.db import bad_request, forbidden, not_found, open_conn
from web.server.deps import WRITABLE, WebUser, current_user
from web.server.features import require_feature

_LOG = logging.getLogger(__name__)

router = APIRouter()

#: 岗位用不了（2026-11-02，`bll/auth/features`）：交付页与导出台账归 `orders.deliver`，「按库里这一单出订单 / 合同」的前置归
#: `orders.export`（表单页那个 router 同一个键）；用不了的那一条接口 403、照实说一句。导出产物的下载不拦（读）
DELIVER = [Depends(require_feature("orders.deliver"))]
EXPORT = [Depends(require_feature("orders.export"))]

#: 交付页那三条出口
DELIVER_KINDS = ("plain", "priced", "sheets")
NO_SUCH_EXPORT = "没有这一种导出。"
PRICE_REFUSED = "这个账号看不了单价，带价料单没有导出。"
#: 出单据只认这两种表单（订单 / 合同，2026-09-14 两个键）
DOC_FORMS = ("order", "contract")
NO_SUCH_DOC = "没有这一种单据。"
#: 导出产物的单据类型（从磁盘直接交只认这几种：本系统自己写出来的东西）
PRODUCT_KINDS = ("export", "ledger", "converted", "drawing_sheets")


class DeliverBody(BaseModel):
    what: str = ""


class LedgerBody(BaseModel):
    customer: str = ""
    order_no: str = ""
    project_name: str = ""
    salesman: str = ""
    quality_grade: str = ""
    date_from: str = ""
    date_to: str = ""
    #: 资源页开着的那个文件夹（当前单）；不在文件夹里就不给
    order_id: int | None = None


def can_price() -> bool:
    """这个人能不能看单价（`can_see_price`，判不出按没有权限：fail closed，原因进日志）。"""
    try:
        from bll.auth.service import can_see_price

        return bool(can_see_price())
    except Exception:  # noqa: BLE001 - 鉴权模块出问题时按保守处理
        _LOG.exception("看价权限判定失败，按无权限处理")
        return False


def preview_of(name: str) -> str:
    """网页上怎么看这一份（同资源页：pdf / image / text / download）。"""
    from web.server.routers.resources import _preview_of

    return _preview_of({"file_name": name})


def product_json(conn, path) -> dict:
    """一份刚导出的产物交给前端的样子：编号（登记没成是 null）、文件名、上没上云、怎么看。"""
    from bll.exports_flow import exported_file

    fid, on_cloud = exported_file(conn, path)
    name = Path(str(path)).name
    return {"id": fid, "name": name, "on_cloud": on_cloud, "preview": preview_of(name)}


def _stages_changed() -> None:
    from web.server.routers.badges import invalidate_stages

    invalidate_stages()


# ---------------------------------------------------------------- 交付页

@router.get("/deliver", dependencies=DELIVER)
def deliver(order_id: int | None = None, user: WebUser = Depends(current_user)) -> dict:
    from bll.exports_flow import (HISTORY_COLUMNS, NO_EXPORTS, contract_target_said, export_history, history_cloud,
                                  history_values, visible_order)

    with open_conn() as conn:
        rows = export_history(conn)
        target, target_no = None, ""
        if order_id is not None:
            row, _why = visible_order(conn, order_id)
            if row is not None:
                target, target_no = int(row["id"]), str(row.get("order_no") or "")
    out_rows = []
    for r in rows:
        values = [str(v) for v in history_values(r)]
        out_rows.append({"id": int(r["id"]), "values": values, "cloud": history_cloud(r), "name": values[2],
                         "preview": preview_of(values[2])})
    return {
        "columns": list(HISTORY_COLUMNS),
        "rows": out_rows,
        "note": "" if out_rows else NO_EXPORTS,
        "can_price": can_price(),
        "contract": {"order_id": target, "said": contract_target_said(target, target_no)},
    }


@router.post("/deliver/export", dependencies=[*DELIVER, *WRITABLE])
def deliver_export(body: DeliverBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """三条全库导出（不按单分，`bll/exports.py` 取数不带 material_list_id）。后台任务；结果 {ok, said, file}。"""
    what = str(body.what or "")
    if what not in DELIVER_KINDS:
        raise bad_request(NO_SUCH_EXPORT)
    if what == "priced" and not can_price():
        raise forbidden(PRICE_REFUSED)

    def work(job):
        from bll import errtext
        from bll.exports_flow import cloud_suffix, export_db_failure, export_failure, material_said, sheets_said
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            return {"ok": False, "said": export_db_failure(errtext.said(exc)), "file": None}
        try:
            try:
                if what == "sheets":
                    from bll.exports import export_task_sheets

                    path = export_task_sheets(conn)      # 内部已 register_export
                else:
                    from bll.exports import export_material_list

                    path = export_material_list(conn, with_price=(what == "priced"))
            except (ValueError, OSError) as exc:
                return {"ok": False, "said": export_failure(exc), "file": None}
            item = product_json(conn, path)
        finally:
            conn.close()
        _stages_changed()
        said = sheets_said(item["name"]) if what == "sheets" else material_said(what == "priced", item["name"])
        return {"ok": True, "said": said + cloud_suffix(item["on_cloud"]), "file": item}

    job = request.app.state.brain.jobs.submit(user.key, f"deliver_{what}", work, heavy=True)
    return {"job_id": job.id}


# ---------------------------------------------------------------- 台账

@router.post("/exports/ledger", dependencies=[*DELIVER, *WRITABLE])
def ledger(body: LedgerBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """资源页「更多」里的「导出台账」：照检索栏的条件当场查任务单（后台任务）。结果 {ok, said, file}。"""
    raw = {"customer": body.customer, "order_no": body.order_no, "project_name": body.project_name,
           "salesman": body.salesman, "quality_grade": body.quality_grade, "date_from": body.date_from,
           "date_to": body.date_to}
    oid = body.order_id

    def work(job):
        from bll import errtext
        from bll.exports_flow import ledger_customer, ledger_db_failure, ledger_said, run_ledger, visible_order
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            return {"ok": False, "said": ledger_db_failure(errtext.said(exc)), "file": None}
        try:
            order_customer = ""
            if oid is not None:
                row, _why = visible_order(conn, oid)
                order_customer = str((row or {}).get("customer") or "")
            customer = ledger_customer(conn, raw["customer"], order_customer)
            path, why = run_ledger(conn, raw, customer=customer)
            if path is None:
                return {"ok": False, "said": why or "台账没有导出。", "file": None}
            item = product_json(conn, path)
        finally:
            conn.close()
        return {"ok": True, "said": ledger_said(customer, item["name"]), "file": item}

    job = request.app.state.brain.jobs.submit(user.key, "ledger", work, heavy=True)
    return {"job_id": job.id}


# ---------------------------------------------------------------- 出订单 / 合同的前置

@router.get("/exports/precheck", dependencies=EXPORT)
def precheck(order_id: int, form_key: str = "contract", user: WebUser = Depends(current_user)) -> dict:
    """「按库里这一单出订单 / 合同」：这一下落到哪（`bll/exports_flow.precheck`，电脑版同一份）。
    `kind` = form（`page`/`params` 是表单页）/ quote（有片没价；网页版没有报价页，摆 `stay_said`）/ none。"""
    from bll.exports_flow import precheck as plan_of
    from bll.exports_flow import visible_order

    if form_key not in DOC_FORMS:
        raise bad_request(NO_SUCH_DOC)
    with open_conn() as conn:
        row, why = visible_order(conn, order_id)
        if row is None:
            raise not_found(why)
        plan = plan_of(conn, int(order_id), form_key)
    return {"kind": plan.kind, "said": plan.said, "stay_said": plan.stay_said, "page": plan.page,
            "params": dict(plan.params)}


# ---------------------------------------------------------------- 取导出产物

def _send(path: Path, name: str, inline: bool):
    """照资源页那个接口的口径交一份磁盘上的文件：PDF 与图片在 `inline=1` 时直接看，其余一律下载；`nosniff`。"""
    import mimetypes

    from web.server.routers.resources import INLINE_TYPES, TEXT_TYPES

    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    show_inline = bool(inline) and (ext in INLINE_TYPES or ext in TEXT_TYPES)
    if show_inline and ext in INLINE_TYPES:
        media = INLINE_TYPES[ext]
    elif show_inline:
        media = "text/plain; charset=utf-8"
    else:
        media = mimetypes.guess_type(name)[0] or "application/octet-stream"
    ascii_name = name.encode("ascii", "replace").decode("ascii").replace('"', "_")
    headers = {
        "Content-Disposition": (f"{'inline' if show_inline else 'attachment'}; filename=\"{ascii_name}\";"
                                f" filename*=UTF-8''{quote(name)}"),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    }
    return FileResponse(str(path), media_type=media, headers=headers)


def _local_product(row: dict) -> Path | None:
    """没上云的导出产物：本体在不在这个进程的导出目录里（只认导出目录里、本系统自己写出来的那几种）。"""
    from bll.exports import export_root

    if str(row.get("doc_kind") or "") not in PRODUCT_KINDS:
        return None
    raw = str(row.get("src_path") or "").strip()
    if not raw:
        return None
    try:
        path = Path(raw).resolve()
        root = export_root().resolve()
    except OSError:
        return None
    if not path.is_relative_to(root) or not path.is_file():
        return None
    return path


@router.get("/exports/files/{fid}/content")
def product_content(fid: int, inline: bool = Query(False), user: WebUser = Depends(current_user)):
    from bll.ai.tools import name_of
    from web.server.routers.resources import NOT_UPLOADED, _file_row, file_content

    with open_conn() as conn:
        row = _file_row(conn, fid)
    if str(row.get("oss_key") or "").strip():
        return file_content(fid, inline=inline, user=user)
    path = _local_product(row)
    if path is None:
        raise not_found(NOT_UPLOADED)
    return _send(path, name_of(row) or path.name, inline)
