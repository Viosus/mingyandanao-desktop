"""「客户」「会话记录」两页（2026-10-26 网页版第 1 期），照电脑版 `activity/customers_activity.py` 与
`activity/meetings_activity.py`。数据在明言大脑服务器上（手机端与电脑版同一份），网页版服务端只转手，不存一份。

判据与字一律在 bll：客户页的保存 / 冲突 / 不确定存上没有在 `bll/brain/customer_flow.py`，会话记录页的闸与结果句在
`bll/brain/meeting_flow.py`，卡片、详情、本场信息、上次这家、历史记录、团队共享摆成什么样在 `bll/brain/meeting_view.py`
（电脑版那几页与控件转引的是同一份）。这里只做三件事：按这一次请求的人建 `BrainClient`（`web/server/brain.py`）、
把结果交给浏览器、把几样「这台服务器上正在发生的事」记在进程内存里——

- **上传录音**：浏览器把文件整份交上来（落 `<data_root>/web/uploads/<人>/`），预检与嗅格式同电脑版（`upload.precheck_reason`），
  过了才起一件后台任务走 `upload.import_recording`（建场 → 传 → 提交）；停止 = 中断请求，那场空记录照电脑版收拾；
  做完（成没成都算）删掉临时文件。同一个人同一时间只传一段（电脑版也是）。浏览器交文件之前先拿大小与开头 16 字节问一次
  （`upload.precheck_head`），超限、认不出格式的不必先传一遍；
- **重新生成复盘**：后台任务；超时 / 断连说「不确定」、那一场按住 `meeting_flow.rerun_hold_s()` 秒（`RerunHolds`，按
  (公司|账号, 记录) 记），按住的那几分钟里再点只说一句、不发；读回来状态变了就放开；
- **生成复盘**：后台任务（录音超时已停的场先问一句，导入的场不问——判据 `meeting_flow.finish_needs_confirm`）。

播放录音走服务端转手：先照 `meeting_view.play_block_reason` 判（只有已复盘 / 复盘失败的场放得了，录音超时已停的场一放就把
手机上没传完的尾巴弄丢，见电脑版 C2），再 `download_audio` 落进按人分的缓存（`cache.audio_dir(公司|账号)`），以文件交给浏览器
（Starlette 的 FileResponse 认 Range，`<audio>` 拖进度条照常）。补充资料只下载、绝不在浏览器里直接开：后缀白名单与校验照
`download_attachment`，回的一律是附件。

团队共享只给运营管理账号（`via == "cloud" and can("admin")`）；别人一个请求都不发、照实说为什么（同电脑版）。

营业执照与开票申请（契约 v0.31，同电脑版客户页）：传执照时浏览器把文件整份交上来（请求体就是文件，落
`<data_root>/web/uploads/<人>/`，传完就删），读 / 删 / 下执照与开票申请预检都是转手；出开票申请时浏览器交的是
明细表里人填的字，认成请求体用电脑版同一份 `bll.brain.invoice_form.build_body`（认不出说是哪一格），
金额由明言大脑服务器算、写进表里，这里一个数都不算。
双端同步（写本厂公司库的客户表）第 2 期再做，这里没有它的接口。
"""

from __future__ import annotations

import mimetypes
import re
import secrets
import threading
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel

from web.server.deps import WebUser, current_user
from web.server import features as fx
from web.server.features import require_feature


def _page_gate(request: Request, user: WebUser = Depends(current_user)) -> None:
    """岗位用不了「客户」「会话记录」哪一页（2026-11-02，`bll/auth/features`）：那一页的接口一律 403、照实说一句。
    按路径分：`/customers…` 归客户页（挑客户那两条两页都用得上，两页有一页能用就放行），`/meetings…` 与 `/archive…` 归会话记录。"""
    path = request.url.path
    ident = user.ctx.identity
    if "/meetings" in path or "/archive" in path:
        fx.check("meetings", ident)
    elif path.endswith("/customers/pick") or path.endswith("/customers/lookup"):
        if not (fx.allowed("customers", ident) or fx.allowed("meetings", ident)):
            fx.check("customers", ident)
    else:
        fx.check("customers", ident)


router = APIRouter(dependencies=[Depends(_page_gate)])

#: 一个人最多同时开着的上传（电脑版：同一时间只传一段）
_UPLOADS: dict[str, "UploadState"] = {}
_UPLOADS_LOCK = threading.Lock()
#: 正在重新生成复盘的那几场：(人, 记录) → 任务号
_RERUNS: dict[tuple, str] = {}
_RERUNS_LOCK = threading.Lock()


@dataclass
class UploadState:
    job_id: str = ""
    mid: Optional[int] = None
    stopping: bool = False
    path: str = ""


_HOLDS: Any = None
_HOLDS_LOCK = threading.Lock()


def _holds():
    """「不确定成没成」按住的那几场（进程里一份，按 公司|账号 分）。"""
    global _HOLDS
    with _HOLDS_LOCK:
        if _HOLDS is None:
            from bll.brain.meeting_flow import RerunHolds

            _HOLDS = RerunHolds()
        return _HOLDS


def _settings():
    from bll.brain.settings import load_settings

    return load_settings()


def _plain(text: Any) -> str:
    from bll.brain.present import plain

    return plain(text)


def _fail(exc: Any, prefix: str = "") -> HTTPException:
    """BrainError → HTTP：要登录的 401（会话在明言大脑那边不认了），找不到 404，其余 502；话 = 开头 + 原因。"""
    kind = getattr(exc, "kind", "")
    status = 401 if getattr(exc, "needs_login", False) else (404 if kind == "not_found" else 502)
    message = str(getattr(exc, "message", "") or "").strip()
    return HTTPException(status_code=status, detail=f"{prefix}{message}")


@contextmanager
def _brain(request: Request, prefix: str = ""):
    """按这一次请求的人建一个客户端；建不成、请求没成都变成 HTTP 错（开头接 `prefix`）。"""
    from bll.brain.errors import BrainError
    from web.server import brain

    try:
        client = brain.client(request.app.state.brain)
    except BrainError as exc:
        raise _fail(exc, prefix) from exc
    try:
        yield client
    except BrainError as exc:
        raise _fail(exc, prefix) from exc
    finally:
        client.close()


def _admin() -> bool:
    """登录的是不是管理员（以本次请求的令牌为准，同电脑版 `_detect_admin`）。判不出来当不是。"""
    try:
        from bll.auth.service import current_identity

        ident = current_identity()
        return getattr(ident, "via", "") == "cloud" and bool(ident.can("admin"))
    except Exception:  # noqa: BLE001 - 少摆一个入口，不多摆一个会 403 的
        return False


# ════════════════════════════════════════════════════════════════════ 客户


class DraftBody(BaseModel):
    draft: dict = {}
    original: Optional[dict] = None
    fresh: Optional[dict] = None
    sent: Optional[dict] = None
    link_meeting_id: Optional[int] = None


class CheckCreatedBody(BaseModel):
    name: str = ""
    since: str = ""
    link_meeting_id: Optional[int] = None


class NameBody(BaseModel):
    name: str = ""


def _str(v: Any) -> str:
    return v if isinstance(v, str) else ("" if v is None else str(v))


def _draft_from(data: Optional[dict]):
    """浏览器交来的草稿 → `CustomerDraft`（只认这几格、一律当文字；枚举空串当没选）。"""
    from bll.brain.drafts import ContactDraft, CustomerDraft

    d = dict(data or {})
    out = CustomerDraft()
    for key in ("name", "short_name", "staff_size_text", "industry", "source_channel", "tax_no", "bank_name",
                "bank_account", "address", "credit_note", "invoice_title", "invoice_address", "invoice_phone"):
        setattr(out, key, _str(d.get(key)))
    for key in ("company_type", "enterprise_nature"):
        val = d.get(key)
        setattr(out, key, val if isinstance(val, str) and val.strip() else None)
    for c in d.get("contacts") or []:
        if not isinstance(c, dict):
            continue
        cid = c.get("id")
        role = c.get("decision_role")
        out.contacts.append(ContactDraft(
            id=cid if isinstance(cid, int) and not isinstance(cid, bool) else None,
            name=_str(c.get("name")), role=_str(c.get("role")), phone=_str(c.get("phone")),
            wechat=_str(c.get("wechat")), note=_str(c.get("note")),
            decision_role=role if isinstance(role, str) and role.strip() else None,
            is_primary=bool(c.get("is_primary"))))
    return out


def _customer(raw: Optional[dict]):
    from bll.brain.models import Customer

    return Customer.from_api(dict(raw or {}))


def _customer_payload(c: Any) -> dict:
    from bll.brain import customer_flow as cf
    from bll.brain.drafts import CustomerDraft
    from bll.brain.present import last_contact_label

    return {"id": c.id, "raw": c.raw, "title": _plain(c.name) or cf.UNNAMED,
            "draft": asdict(CustomerDraft.from_customer(c)),
            "last_contact": _plain(last_contact_label(c.last_contact_at))}


def _customer_card(c: Any, admin: bool, index: int) -> dict:
    from bll.brain import customer_flow as cf

    name, lines, footer = cf.card_parts(c, admin)
    title = name or cf.UNNAMED
    return {"kind": "customer", "key": c.id if isinstance(c.id, int) else f"noid:{index}", "title": title,
            "title_missing": not name, "badge": "", "lines": list(lines), "footer": footer,
            "tooltip": "\n".join([title, *lines, footer]), "copy": "\n".join([title, *lines, footer])}


@router.get("/customers/meta")
def customers_meta(user: WebUser = Depends(current_user)) -> dict:
    """编辑区要的名字与选项（名字与电脑版同一份 `customer_flow`；选项读 brain.yaml）。"""
    from bll.brain import customer_flow as cf
    from bll.brain import invoice_form as IF
    from bll.brain.meeting_view import HISTORY_LOADING, RECAP_LOADING

    s = _settings()
    return {
        "labels": dict(cf.LABELS), "contact_labels": dict(cf.CONTACT_LABELS),
        "groups": {"basic": cf.GROUP_BASIC, "billing": cf.GROUP_BILLING, "contacts": cf.GROUP_CONTACTS,
                   "history": cf.GROUP_HISTORY},
        "names": {"primary": cf.PRIMARY_TEXT, "delete_contact": cf.DELETE_CONTACT_TEXT,
                  "add_contact": cf.ADD_CONTACT_TEXT, "no_contacts": cf.NO_CONTACTS_TEXT, "new": cf.NEW_TEXT,
                  "new_title": cf.NEW_TITLE, "save": cf.SAVE_TEXT, "delete": cf.DELETE_TEXT, "back": cf.BACK_TEXT,
                  "find_orders": cf.FIND_ORDERS_TEXT, "unsure_action": cf.UNSURE_ACTION,
                  "reread_action": cf.REREAD_ACTION, "conflict_ok": cf.OVERWRITE_OK,
                  "conflict_reload": cf.OVERWRITE_RELOAD, "conflict_title": cf.CONFLICT_TITLE,
                  "conflict_body": cf.CONFLICT_BODY, "conflict_decide": cf.CONFLICT_DECIDE_ACTION,
                  "delete_title": cf.DELETE_TITLE, "discard_title": cf.DISCARD_TITLE,
                  "offer": cf.OFFER_ACTION, "delete_menu": cf.DELETE_MENU_TEXT, "delete_ok": cf.DELETE_OK,
                  "delete_cancel": cf.DELETE_CANCEL, "discard_ok": cf.DISCARD_OK,
                  "discard_cancel": cf.DISCARD_CANCEL},
        "said": {"list_loading": cf.LIST_LOADING, "detail_loading": cf.DETAIL_LOADING, "saving": cf.SAVING,
                 "deleting": cf.DELETING, "rereading": cf.REREADING, "history_loading": HISTORY_LOADING,
                 "recap_loading": RECAP_LOADING, "more_busy": cf.MORE_BUSY,
                 "found_save": cf.FOUND_SAVE_TEXT, "undecided_save": cf.UNDECIDED_SAVE_TEXT,
                 "unsure_lead": cf.UNSURE_SAVE_LEAD, "conflict_deferred": cf.CONFLICT_DEFERRED,
                 "reloaded": cf.RELOADED_TEXT, "landed_then_edited": cf.LANDED_THEN_EDITED,
                 "busy_open": cf.BUSY_OPEN, "no_id_open": cf.NO_ID_OPEN,
                 # 样子：`{name}` / `{lead}` 是空位，浏览器填（同一句由 customer_flow 的函数给电脑版）
                 "delete_body": cf.DELETE_BODY, "discard_body": cf.DISCARD_BODY, "checking": cf.CHECKING,
                 "more_busy_text": cf.MORE_BUSY, "more": cf.more_text(None)},
        # 营业执照与开票申请（契约 v0.31）：名字与列同电脑版 `invoice_form`
        "billing": {"license_group": IF.LICENSE_GROUP, "license_none": IF.LICENSE_NONE,
                    "license_upload": IF.LICENSE_UPLOAD, "license_replace": IF.LICENSE_REPLACE,
                    "license_open": IF.LICENSE_OPEN, "license_read": IF.LICENSE_READ,
                    "license_delete": IF.LICENSE_DELETE, "invoice_button": IF.INVOICE_BUTTON,
                    "invoice_title": IF.INVOICE_TITLE, "invoice_make": IF.INVOICE_MAKE,
                    "add_row": IF.INVOICE_ADD_ROW, "drop_row": IF.INVOICE_DROP_ROW,
                    "read_title": IF.READ_TITLE, "read_apply": IF.READ_APPLY, "empty_cell": IF.EMPTY_CELL,
                    "read_labels": dict(IF.READ_LABELS), "buyer_rows": [list(x) for x in IF.BUYER_ROWS],
                    "item_columns": [list(x) for x in IF.ITEM_COLUMNS], "field_project": IF.FIELD_PROJECT,
                    "field_remark": IF.FIELD_REMARK, "field_fee": IF.FIELD_FEE,
                    "accept": ".jpg,.jpeg,.png,.pdf"},
        "choices": {"company_types": list(s.company_types), "enterprise_natures": list(s.enterprise_natures),
                    "contact_roles": list(s.contact_roles)},
        "debounce_ms": int(s.search_debounce_ms), "page_size": int(s.customer_page_size),
    }


@router.get("/customers")
def list_customers(request: Request, q: str = "", offset: int = 0, limit: int = 0,
                   user: WebUser = Depends(current_user)) -> dict:
    """一页客户卡片（照电脑版 `_load`）。`offset` 不是 0 = 加载更多（没取回来那句开头不一样）。"""
    from bll.brain import customer_flow as cf

    s = _settings()
    lim = int(limit) if limit > 0 else int(s.customer_page_size)
    text = q.strip()
    admin = _admin()
    with _brain(request, cf.MORE_FAILED if offset > 0 else cf.LIST_FAILED) as c:
        page = c.list_customers(q=text, limit=lim, offset=max(0, int(offset)))
    items = list(page.items)
    total = page.total if isinstance(page.total, int) and not isinstance(page.total, bool) else None
    return {"cards": [_customer_card(x, admin, i + max(0, int(offset))) for i, x in enumerate(items)],
            "total": total, "admin": admin, "page_full": len(items) >= lim, "query": text,
            "more_text": cf.more_text(total), "count_tip": cf.count_tip(total, text) if total is not None else "",
            "empty": cf.empty_list_text(text, admin) if not items and offset <= 0 else ""}


@router.get("/customers/pick")
def pick_customers(request: Request, q: str = "", user: WebUser = Depends(current_user)) -> dict:
    """挑客户的小窗（关联客户用）：一行「客户名　简称 · 类型　主联系人」（`meeting_view.pick_row_text`）。"""
    from bll.brain import meeting_view as mv

    text = q.strip()
    with _brain(request, mv.PICK_FAILED) as c:
        page = c.list_customers(q=text, limit=int(_settings().customer_page_size), offset=0)
    rows = [{"id": x.id, "name": _plain(x.name), "text": mv.pick_row_text(x)}
            for x in page.items if isinstance(x.id, int)]
    empty = "" if rows else (mv.pick_no_match(_plain(text)) if text else mv.PICK_NO_CUSTOMERS)
    return {"rows": rows, "empty": empty}


@router.get("/customers/lookup")
def lookup_phone(request: Request, phone: str = "", own: Optional[int] = None,
                 user: WebUser = Depends(current_user)) -> dict:
    """电话改过、离开那一格：这个号码是不是已挂在别家名下（只提醒、不拦保存；不足 6 位不查）。"""
    from bll.brain import customer_flow as cf
    from bll.brain.client import PHONE_MIN_DIGITS, normalize_phone
    from bll.brain.errors import BrainError
    from web.server import brain

    norm = normalize_phone(phone)
    if len(norm) < PHONE_MIN_DIGITS:
        return {"note": ""}
    try:
        client = brain.client(request.app.state.brain)
        try:
            hits = client.lookup_by_phone(norm)
        finally:
            client.close()
    except BrainError as exc:
        return {"note": f"{cf.PHONE_CHECK_FAILED}{exc.message}"}
    return {"note": cf.phone_notes(hits, own)}


@router.get("/customers/{cid}")
def get_customer(cid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.brain import customer_flow as cf

    with _brain(request, cf.DETAIL_FAILED) as c:
        return _customer_payload(c.get_customer(cid))


@router.get("/customers/{cid}/history")
def customer_history(cid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.brain import meeting_view as mv

    with _brain(request, mv.HISTORY_FAILED) as c:
        page = c.list_meetings(customer_id=cid, limit=int(_settings().timeline_limit))
    return mv.history(list(page.items), page.total)


@router.get("/customers/{cid}/recap")
def customer_recap(cid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.brain import meeting_view as mv

    with _brain(request, mv.RECAP_FAILED) as c:
        return mv.recap(c.customer_recap(cid))


# ---------------------------------------------------------------- 营业执照与开票申请（契约 v0.31）

#: 营业执照文件最多收多大（明言大脑服务器那边缺省 10 MiB，那边超了照样 413 说原因；这里只挡住别往磁盘写个没完）
_LICENSE_MAX_BYTES = 32 * 1024 * 1024
LICENSE_TOO_LARGE = "营业执照文件太大了。"
LICENSE_FAILED = "营业执照没传上："
LICENSE_FETCH_FAILED = "营业执照没取回来："
LICENSE_READ_FAILED = "没读出来："
LICENSE_DELETE_FAILED = "营业执照没删掉："
INVOICE_FAILED = "开票申请没出成："


class LicenseReadBody(BaseModel):
    current: dict = {}


class InvoiceBody(BaseModel):
    rows: list = []
    project: str = ""
    remark: str = ""
    fee: str = ""


@router.post("/customers/{cid}/license", dependencies=[Depends(require_feature("customers.edit"))])
async def upload_license(cid: int, request: Request, name: str = Query(""),
                         user: WebUser = Depends(current_user)) -> dict:
    """传 / 换营业执照：请求体就是文件；落一份临时文件交给 `upload_license`，传完就删。"""
    from starlette.concurrency import run_in_threadpool

    suffix = Path(_SAFE_STEM.sub("_", name or "")).suffix[:8] or ".bin"
    folder = _upload_dir(user)
    stem = _SAFE_STEM.sub("_", Path(name or "").stem)[:40] or "license"
    path = folder / f"{int(time.time())}_{secrets.token_hex(6)}" / f"{stem}{suffix}"
    try:
        await run_in_threadpool(path.parent.mkdir, parents=True, exist_ok=True)
        total = 0
        with open(path, "wb") as fh:
            async for chunk in request.stream():
                total += len(chunk)
                if total > _LICENSE_MAX_BYTES:
                    raise HTTPException(status_code=413, detail=f"{LICENSE_FAILED}{LICENSE_TOO_LARGE}")
                fh.write(chunk)

        def send() -> dict:
            with _brain(request, LICENSE_FAILED) as c:
                return _customer_payload(c.upload_license(cid, path, file_name=Path(name or "").name))

        return await run_in_threadpool(send)
    finally:
        for target in (path, path.parent):
            try:
                target.unlink() if target.is_file() else target.rmdir()
            except OSError:
                pass


@router.get("/customers/{cid}/license")
def license_file(cid: int, request: Request, user: WebUser = Depends(current_user)):
    """下营业执照：照电脑版落进按人分的缓存，一律当附件交给浏览器（同补充资料）。"""
    with _brain(request, LICENSE_FETCH_FAILED) as c:
        meta = c.get_customer(cid).license or {}
        file_name = str(meta.get("file_name") or "")
        path = c.download_license(cid, username=user.key, file_name=file_name)
    p = Path(str(path))
    name = _plain(file_name) or p.name
    if not name.lower().endswith(p.suffix.lower()):
        name += p.suffix
    return _file_response(p, name=name, inline=False, media="application/octet-stream")


@router.post("/customers/{cid}/license/delete", dependencies=[Depends(require_feature("customers.edit"))])
def delete_license(cid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    with _brain(request, LICENSE_DELETE_FAILED) as c:
        return _customer_payload(c.delete_license(cid))


@router.post("/customers/{cid}/license/read")
def read_license(cid: int, body: LicenseReadBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """从执照读：读出来的那几格 + 缺省勾哪几格（判据同电脑版 `invoice_form.default_checked`）+ 服务器的提醒。"""
    from bll.brain import invoice_form as IF

    with _brain(request, LICENSE_READ_FAILED) as c:
        got = c.read_license(cid)
    current = {k: _str(v) for k, v in dict(body.current or {}).items()}
    return {"values": IF.read_values(got), "checked": sorted(IF.default_checked(got, current)),
            "warnings": [_plain(w) for w in got.get("warnings") or []]}


@router.get("/customers/{cid}/invoice_request")
def invoice_request_draft(cid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """开票申请预检（转手），另给税率那一格的缺省字。"""
    from bll.brain import invoice_form as IF

    with _brain(request, INVOICE_FAILED) as c:
        d = c.invoice_request_draft(cid)
    return {**d, "tax_rate_text": IF.percent_text(d.get("tax_rate_default"))}


@router.post("/customers/{cid}/invoice_request")
def invoice_request_xlsx(cid: int, body: InvoiceBody, request: Request, user: WebUser = Depends(current_user)):
    """出开票申请：人填的字认成请求体（认不出 400 说是哪一格）→ 明言大脑服务器出 Excel → 当附件交给浏览器。"""
    from bll.brain import invoice_form as IF

    rows = [r for r in body.rows if isinstance(r, dict)]
    req, err = IF.build_body(rows, project=body.project, remark=body.remark, fee=body.fee)
    if req is None:
        raise HTTPException(status_code=400, detail=err)
    with _brain(request, INVOICE_FAILED) as c:
        data, name = c.invoice_request_xlsx(cid, req)
    ascii_name = name.encode("ascii", "replace").decode("ascii").replace('"', "_")
    return Response(content=data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename=\"{ascii_name}\"; "
                                                    f"filename*=UTF-8''{quote(name)}",
                             "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})


def _write_failed(exc: Any, *, creating: bool, sent_name: str = "", since: str = "") -> dict:
    """写请求没成：超时 / 断连说「不确定存上没有」（新建不给重试、给「刷新列表」；改已有的给「重新读一遍」），
    要登录的只说原因，其余「没存上：原因」。"""
    from bll.brain import customer_flow as cf

    if cf.is_unsure(exc):
        cause = cf.unsure_cause(exc)
        if creating:
            return {"outcome": "unsure", "text": cf.create_unsure_text(cause), "name": sent_name, "since": since}
        return {"outcome": "unsure", "text": cf.update_unsure_text(cause)}
    return {"outcome": "failed", "text": f"{cf.SAVE_FAILED}{exc.message}",
            "needs_login": bool(getattr(exc, "needs_login", False))}


@router.post("/customers", dependencies=[Depends(require_feature("customers.new"))])
def create_customer(body: DraftBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """新建（照电脑版 `_send_create`）：带着 `link_meeting_id` 时建好再把那场关联过去。"""
    from bll import clock
    from bll.brain import customer_flow as cf
    from bll.brain.errors import BrainError
    from web.server import brain

    draft = _draft_from(body.draft)
    problem = draft.validate()
    if problem:
        return {"outcome": "invalid", "text": problem}
    payload = draft.to_create_payload()
    sent_name = str(payload.get("name") or "")
    since = clock.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        client = brain.client(request.app.state.brain)
    except BrainError as exc:
        return _write_failed(exc, creating=True, sent_name=sent_name, since=since)
    try:
        _kind, created, link_err = cf.create_job(client, payload, body.link_meeting_id)
    except BrainError as exc:
        return _write_failed(exc, creating=True, sent_name=sent_name, since=since)
    finally:
        client.close()
    name = _plain(created.name) or _plain(draft.name.strip()) or cf.UNNAMED
    text, linked = cf.created_message(name, body.link_meeting_id, created.id, link_err)
    return {"outcome": "created", "text": text, "linked": linked, "link_meeting_id": body.link_meeting_id,
            "customer": _customer_payload(created) if isinstance(created.id, int) else None}


@router.post("/customers/check_created", dependencies=[Depends(require_feature("customers.new"))])
def check_created(body: CheckCreatedBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「刷新列表」：按名字把列表查完，说清刚才那次存上没有（`customer_flow.created_verdict`）。"""
    from bll.brain import customer_flow as cf
    from bll.brain.present import parse_ts

    s = _settings()
    with _brain(request, cf.CHECK_FAILED) as c:
        items, complete, me = cf.find_created(c, body.name, int(s.customer_page_size))
    verdict = cf.created_verdict(body.name, parse_ts(body.since), items, complete, me or user.ctx.username,
                                 slack_s=cf.created_slack_s(s), link_meeting_id=body.link_meeting_id)
    return {"state": verdict.state, "note": verdict.note, "act": verdict.act, "tone": verdict.tone,
            "checking": cf.checking_text(body.name)}


@router.put("/customers/{cid}", dependencies=[Depends(require_feature("customers.edit"))])
def update_customer(cid: int, body: DraftBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """保存一家已有的（照电脑版 `save` → `_send_update`）：只发改了的；带联系人或开户行账号时先重读。"""
    from bll.brain import customer_flow as cf
    from bll.brain.errors import BrainError
    from web.server import brain

    draft = _draft_from(body.draft)
    problem = draft.validate()
    if problem:
        return {"outcome": "invalid", "text": problem}
    original = _customer(body.original)
    patch = draft.diff_patch(original)
    if not patch:
        return {"outcome": "nothing", "text": cf.NOTHING_TO_SAVE}
    reread = "contacts" in patch or "bank_info" in patch
    try:
        client = brain.client(request.app.state.brain)
    except BrainError as exc:
        return _write_failed(exc, creating=False)
    try:
        kind, fresh, _send = cf.update_job(client, cid, patch, draft=draft, original=original, reread=reread)
    except BrainError as exc:
        return _write_failed(exc, creating=False)
    finally:
        client.close()
    return _update_result(kind, fresh, draft)


def _update_result(kind: str, fresh: Any, draft: Any) -> dict:
    from bll.brain import customer_flow as cf

    name = _plain(getattr(fresh, "name", "")) or _plain(draft.name.strip()) or cf.UNNAMED
    if kind == "conflict":
        return {"outcome": "conflict", "text": f"{cf.CONFLICT_TITLE}。", "fresh": _customer_payload(fresh)}
    if kind == "already":
        return {"outcome": "already", "text": cf.already_saved_text(name), "customer": _customer_payload(fresh)}
    return {"outcome": "saved", "text": cf.saved_text(name), "customer": _customer_payload(fresh)}


@router.post("/customers/{cid}/overwrite", dependencies=[Depends(require_feature("customers.edit"))])
def overwrite_customer(cid: int, body: DraftBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """冲突时点了「仍然保存」：拿重读回来的那一份重新对齐（`customer_flow.overwrite_patch`），不照发旧的那份。"""
    from bll.brain import customer_flow as cf
    from bll.brain.errors import BrainError
    from web.server import brain

    draft = _draft_from(body.draft)
    original, fresh = _customer(body.original), _customer(body.fresh)
    again = cf.overwrite_patch(draft, original, fresh)
    if not again:
        return {"outcome": "already_same", "text": cf.ALREADY_SAME, "customer": _customer_payload(fresh)}
    try:
        client = brain.client(request.app.state.brain)
    except BrainError as exc:
        return _write_failed(exc, creating=False)
    try:
        kind, saved, _send = cf.update_job(client, cid, again)
    except BrainError as exc:
        return _write_failed(exc, creating=False)
    finally:
        client.close()
    return _update_result(kind, saved, draft)


@router.post("/customers/{cid}/recheck", dependencies=[Depends(require_feature("customers.edit"))])
def recheck_customer(cid: int, body: DraftBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「重新读一遍」：取服务器上现在那一份，说清上一趟存上没有（`customer_flow.recheck_verdict`）。"""
    from bll.brain import customer_flow as cf

    with _brain(request, cf.REREAD_FAILED) as c:
        fresh = c.get_customer(cid)
    cur = _draft_from(body.draft)
    original = _customer(body.original)
    sent = _draft_from(body.sent) if body.sent is not None else None
    kind, extra = cf.recheck_verdict(cur, sent, original, fresh)
    name = _plain(fresh.name) or cf.UNNAMED
    out: dict = {"kind": kind, "fresh": _customer_payload(fresh)}
    if kind == "already":
        out["text"] = cf.already_saved_text(name)
    elif kind == "rebased":
        out["text"] = cf.LANDED_THEN_EDITED
        out["draft"] = asdict(extra)
    elif kind == "conflict":
        out["text"] = f"{cf.CONFLICT_TITLE}。"
    else:
        out["text"] = cf.UPDATE_NOT_SAVED if kind == "not_saved" else cf.UPDATE_NOT_SAVED_CHANGED
    return out


@router.post("/customers/{cid}/delete", dependencies=[Depends(require_feature("customers.edit"))])
def delete_customer(cid: int, body: NameBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.brain import customer_flow as cf

    name = _plain(body.name) or f"客户 #{cid}"
    with _brain(request, cf.DELETE_FAILED) as c:
        c.delete_customer(cid)
    return {"text": cf.deleted_text(name)}


# ════════════════════════════════════════════════════════════════════ 会话记录


def _upload_of(user: WebUser) -> Optional[UploadState]:
    with _UPLOADS_LOCK:
        return _UPLOADS.get(user.key)


def _uploading_ids(user: WebUser) -> tuple[set, set]:
    up = _upload_of(user)
    if up is None or up.mid is None:
        return set(), set()
    return ({up.mid}, {up.mid} if up.stopping else set())


def _rerun_state(user: WebUser, mid: Optional[int]) -> str:
    if mid is None:
        return ""
    if _holds().held(user.key, mid):
        return "held"
    with _RERUNS_LOCK:
        return "busy" if (user.key, mid) in _RERUNS else ""


@router.get("/meetings/meta")
def meetings_meta(user: WebUser = Depends(current_user)) -> dict:
    """会话记录页要的名字、选项与几句固定的话（全从 bll 那几份取）。"""
    from bll.brain import meeting_flow as mf
    from bll.brain import meeting_view as mv
    from bll.brain.present import STATUS_FILTERS, kind_label

    s = _settings()
    return {
        "filters": [{"value": v, "label": lab} for v, lab in STATUS_FILTERS],
        "purposes": list(s.visit_purposes),
        "kinds": [{"value": k, "label": kind_label(k)} for k in s.conversation_kinds],
        "poll": {"interval_s": float(s.poll_interval_s), "max_minutes": float(s.poll_max_minutes)},
        "page_size": int(s.meeting_page_size),
        "upload_max_bytes": int(s.upload_max_bytes),
        "admin": _admin(),
        "upload_kinds": [{"value": v, "label": lab} for v, lab in mf.UPLOAD_KIND_OPTIONS],
        "names": {
            "scope_mine": mf.SCOPE_MINE, "scope_team": mf.SCOPE_TEAM, "back": mf.BACK_TEXT,
            "back_team": mf.BACK_TO_TEAM, "upload": mf.UPLOAD_LABEL, "stop": mf.UPLOAD_STOP_ACTION,
            "upload_kind_title": mf.UPLOAD_KIND_TITLE, "upload_kind_prompt": mf.UPLOAD_KIND_PROMPT,
            "upload_pick": mf.UPLOAD_PICK_TITLE,
            "menu_view": mf.MENU_VIEW, "menu_link": mf.MENU_LINK, "menu_copy": mf.MENU_COPY,
            "menu_delete": mf.MENU_DELETE, "play": mv.PLAY_LABEL, "copy": mv.COPY_LABEL, "finish": mv.FINISH_LABEL,
            "client_minutes": mv.CLIENT_MINUTES_LABEL, "ppt": mv.PPT_LABEL,
            "delete": mv.DELETE_LABEL, "info": mv.INFO_LABEL, "rerun": mv.RERUN_LABEL,
            "minutes_link": mv.MINUTES_LINK, "transcript_link": mv.TRANSCRIPT_LINK, "more": mv.MORE_LABEL,
            "link_customer": mv.LINK_CUSTOMER, "build_customer": mv.BUILD_CUSTOMER,
            "back_parent": mv.BACK_TO_PARENT, "child_call": mv.CHILD_CALL_LINK, "open_attachment": mv.OPEN_ATTACHMENT,
            "info_title": mv.INFO_TITLE, "copy_summary": mv.COPY_SUMMARY_LABEL, "kind_clear": mf.KIND_CLEAR_LABEL,
            "purpose_prompt": mf.PURPOSE_PROMPT, "kind_prompt": mf.KIND_PROMPT, "contact_prompt": mf.CONTACT_PROMPT,
            "purpose_title": mf.PATCH_WHAT["purpose"], "kind_title": mf.PATCH_WHAT["kind"],
            "contact_title": mf.PATCH_WHAT["contact"], "customer_title": mv.LINK_CUSTOMER,
            "clear_customer": mf.CLEAR_CUSTOMER_TEXT, "clear_contact": mf.CLEAR_CONTACT_TEXT,
            "clear_purpose": mf.CLEAR_PURPOSE_TEXT,
        },
        "confirms": {
            "delete": [mf.DELETE_CONFIRM_TITLE, mf.DELETE_CONFIRM_BODY, mf.DELETE_CONFIRM_OK],
            "finish": [mf.FINISH_CONFIRM_TITLE, mf.FINISH_CONFIRM_BODY, mf.FINISH_CONFIRM_OK],
            "rerun": [mf.RERUN_CONFIRM_TITLE, mf.RERUN_CONFIRM_BODY, mf.RERUN_CONFIRM_OK],
        },
        "said": {
            "list_loading": mf.LIST_LOADING, "team_loading": mf.TEAM_LOADING, "no_match": mf.NO_MATCH_TEXT,
            "team_no_match": mf.TEAM_NO_MATCH, "upload_busy": mf.UPLOAD_BUSY, "upload_stopping": mf.UPLOAD_STOPPING,
            "upload_receiving": mf.UPLOAD_RECEIVING, "upload_no_kind": mf.UPLOAD_NO_KIND,
            "upload_one": mf.UPLOAD_ONE_AT_A_TIME, "rerun_busy": mf.RERUN_BUSY, "finish_busy": mf.FINISH_BUSY,
            "audio_busy": mf.AUDIO_BUSY, "attachment_busy": mf.ATTACHMENT_BUSY, "minutes_busy": mf.MINUTES_BUSY,
            "client_minutes_busy": "正在取对客纪要……", "ppt_busy": mv.PPT_BUSY,
            "deleting": mf.DELETING, "transcript_loading": mv.TRANSCRIPT_LOADING,
            "attachments_loading": mv.ATTACHMENTS_LOADING, "attachments_empty": mv.ATTACHMENTS_EMPTY,
            "team_copied": mf.TEAM_COPIED, "team_copy_empty": mf.TEAM_COPY_EMPTY,
            "contacts_busy": mf.CONTACTS_BUSY, "no_contacts": mf.NO_CONTACTS_TEXT,
            "no_customer_contact": mf.NO_CUSTOMER_FOR_CONTACT,
            "more_busy": mf.MORE_BUSY, "pick_loading": mv.PICK_LOADING, "sharing": mf.SHARING,
            "unsharing": mf.UNSHARING, "team_not_admin": mf.TEAM_NOT_ADMIN,
            # 样子：`{mid}` / `{name}` 是空位，浏览器填（电脑版走同一份常量 / meeting_flow 的函数）
            "detail_loading": mf.DETAIL_LOADING, "team_detail_loading": mf.TEAM_DETAIL_LOADING,
            "upload_kind_note": mf.UPLOAD_KIND_NOTE,
        },
        # 本场信息里改一样、正在存的那一句（键 = 改的是哪一样，同 `meeting_flow.patch_busy`）
        "patch_busy": {field: mf.patch_busy(field) for field in mf.PATCH_WHAT},
    }


@router.get("/meetings")
def list_meetings(request: Request, customer_id: Optional[int] = None, customer_name: str = "",
                  limit: int = 0, user: WebUser = Depends(current_user)) -> dict:
    """「我的」记录：从头取 `limit` 场（加载更多 = 多要一页，从头整段重取；超过服务器一次给的就分段，
    `meeting_flow.list_in_segments`）。每张卡片的字在 `meeting_view.card`；关键词与状态筛、按父子归组在浏览器上做
    （归组口径照 `present.group_children`，孤儿那一行的字服务端两份都给）。"""
    from bll.brain import meeting_flow as mf
    from bll.brain import meeting_view as mv
    from bll.brain.client import MEETINGS_LIMIT_MAX

    s = _settings()
    want = int(limit) if limit > 0 else int(s.meeting_page_size)
    with _brain(request, mf.LIST_FAILED) as c:
        page = mf.list_in_segments(c, customer_id, want, max(1, int(MEETINGS_LIMIT_MAX)))
    items = list(page.items)
    _holds().release_if_changed(user.key, items)
    up, stop = _uploading_ids(user)
    total = page.total if isinstance(page.total, int) and not isinstance(page.total, bool) else None
    has_more = (total > len(items)) if total is not None else len(items) >= want
    empty = ""
    if not items:
        empty = mf.filter_empty(customer_id, customer_name) if customer_id is not None else mf.NO_MEETINGS_TEXT
    return {
        "cards": [mv.card(m, uploading=m.id in up, stopping=m.id in stop) for m in items],
        "total": total, "loaded": len(items), "has_more": has_more, "empty": empty,
        "filter_note": mf.filter_note(customer_id, customer_name) if customer_id is not None else "",
        "more_text": mf.more_text(total) if has_more else "",
        "transcribing": any(getattr(m, "status", "") == "transcribing" for m in items),
        "upload": _upload_json(user),
    }


def _upload_json(user: WebUser) -> Optional[dict]:
    from bll.brain import meeting_flow as mf

    up = _upload_of(user)
    if up is None:
        return None
    return {"job_id": up.job_id, "mid": up.mid, "stopping": up.stopping,
            "line": mf.UPLOAD_STOPPING if up.stopping else mf.UPLOAD_BUSY}


@router.get("/meetings/{mid}")
def get_meeting(mid: int, request: Request, tab: str = "", user: WebUser = Depends(current_user)) -> dict:
    from bll.brain import meeting_flow as mf
    from bll.brain import meeting_view as mv
    from bll.brain.errors import BrainError
    from web.server import brain

    try:
        client = brain.client(request.app.state.brain)
    except BrainError as exc:
        raise _fail(exc, mf.DETAIL_FAILED) from exc
    try:
        m = client.get_meeting(mid)
    except BrainError as exc:
        if exc.kind == "not_found":
            raise HTTPException(status_code=404, detail=mf.DETAIL_GONE_TEXT) from exc
        raise _fail(exc, mf.DETAIL_FAILED) from exc
    finally:
        client.close()
    _holds().release_if_changed(user.key, [m])
    up, stop = _uploading_ids(user)
    out = mv.detail(m, rerun_state=_rerun_state(user, mid), uploading=mid in up, stopping=mid in stop)
    out["tab"] = mv.normalize_tab(tab, m) if tab else ""
    if out["tab"] not in [t["key"] for t in out["tabs"]]:
        out["tab"] = out["tabs"][0]["key"] if out["tabs"] else ""
    return out


@router.get("/meetings/{mid}/transcript")
def meeting_transcript(mid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.brain import meeting_view as mv

    with _brain(request, mv.TRANSCRIPT_FAILED) as c:
        m = c.get_meeting(mid)
        segments = c.get_transcript(mid)
    from bll.brain.present import TRANSCRIPT_EMPTY

    lines = mv.transcript(segments, m)
    return {"lines": lines, "empty": "" if lines else TRANSCRIPT_EMPTY}


@router.get("/meetings/{mid}/attachments")
def meeting_attachments(mid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.brain import meeting_view as mv

    with _brain(request, mv.ATTACHMENTS_FAILED) as c:
        items = c.list_attachments("meeting", mid)
    rows = [mv.attachment_row(a) for a in items]
    return {"rows": rows, "empty": "" if rows else mv.ATTACHMENTS_EMPTY}


def _file_response(path: Path, *, name: str, inline: bool, media: str = "") -> FileResponse:
    kind = media or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    ascii_name = name.encode("ascii", "replace").decode("ascii").replace('"', "_")
    disposition = "inline" if inline else "attachment"
    return FileResponse(str(path), media_type=kind, headers={
        "Content-Disposition": f"{disposition}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}",
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})


@router.get("/meetings/{mid}/audio")
def meeting_audio(mid: int, request: Request, user: WebUser = Depends(current_user)):
    """播放录音：先照 `play_block_reason` 判（录音超时已停的场一放就丢尾巴，C2），再落进按人分的缓存交给浏览器。"""
    from bll.brain import meeting_flow as mf
    from bll.brain import meeting_view as mv

    up, _stop = _uploading_ids(user)
    if mid in up:
        from bll.brain.upload_state import UPLOADING_LINE

        raise HTTPException(status_code=409, detail=UPLOADING_LINE + "。")
    with _brain(request, mf.AUDIO_FAILED) as c:
        m = c.get_meeting(mid)
        why = mv.play_block_reason(m)
        if why:
            raise HTTPException(status_code=409, detail=why + "。")
        path = c.download_audio(mid, username=user.key, audio_sha256=getattr(m, "audio_sha256", None) or None)
    p = Path(str(path))
    return _file_response(p, name=f"记录{mid}{p.suffix}", inline=True)


@router.get("/meetings/{mid}/attachments/{aid}/file")
def meeting_attachment_file(mid: int, aid: int, request: Request, user: WebUser = Depends(current_user)):
    """补充资料：后缀只认白名单、回来一张网页一律拒收、缓存命中要核对（`download_attachment`）；一律当附件下载。"""
    from bll.brain import meeting_flow as mf

    with _brain(request, mf.ATTACHMENT_FAILED) as c:
        items = c.list_attachments("meeting", mid)
        att = next((a for a in items if getattr(a, "id", None) == aid), None)
        if att is None:
            raise HTTPException(status_code=404, detail=f"{mf.ATTACHMENT_FAILED}这份资料已经不在了。")
        path = c.download_attachment(aid, username=user.key, attachment=att)
    p = Path(str(path))
    name = _plain(getattr(att, "filename", "")) or p.name
    if not name.lower().endswith(p.suffix.lower()):
        name += p.suffix
    return _file_response(p, name=name, inline=False, media="application/octet-stream")


@router.get("/meetings/{mid}/minutes")
def meeting_minutes(mid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """复制纪要：取纪要原文、过 `plain()` 变纯文字（好贴进微信）；只有已复盘的场有纪要。"""
    from bll.brain import meeting_flow as mf

    with _brain(request, mf.MINUTES_FAILED) as c:
        m = c.get_meeting(mid)
        if getattr(m, "status", "") != "analyzed":
            return {"text": "", "said": mf.MINUTES_NOT_READY_TEXT, "ok": False}
        text = _plain(c.minutes_text(mid))
    if not text:
        return {"text": "", "said": mf.MINUTES_EMPTY_TEXT, "ok": False}
    return {"text": text, "said": mf.MINUTES_COPIED_TEXT, "ok": True}


@router.get("/meetings/{mid}/client_minutes")
def meeting_client_minutes(mid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """复制对客纪要（手机 v0.30）：服务端确定性拼、只带客户能确认的；还没生成过的老场，服务端那句 409 原话照实说。"""
    from bll.brain import meeting_flow as mf
    from bll.brain import meeting_view as mv

    with _brain(request, "对客纪要没取回来：") as c:
        m = c.get_meeting(mid)
        if getattr(m, "status", "") != "analyzed":
            return {"text": "", "said": mf.MINUTES_NOT_READY_TEXT, "ok": False}
        text = _plain(c.client_minutes_text(mid))
    if not text:
        return {"text": "", "said": "服务器返回的对客纪要是空的。", "ok": False}
    return {"text": text, "said": mv.CLIENT_MINUTES_COPIED_TEXT, "ok": True}


@router.get("/meetings/{mid}/ppt")
def meeting_ppt(mid: int, request: Request, user: WebUser = Depends(current_user)):
    """汇报 PPT（手机 v0.30）：没生成过先让服务端生成（一次模型调用、十几秒），下到按人分的缓存，当附件交给浏览器。"""
    from bll.brain import meeting_flow as mf

    with _brain(request, "汇报 PPT 没准备好：") as c:
        m = c.get_meeting(mid)
        if getattr(m, "status", "") != "analyzed":
            raise HTTPException(status_code=409, detail=mf.MINUTES_NOT_READY_TEXT)
        path = c.download_ppt(mid, username=user.key)
    p = Path(str(path))
    return _file_response(p, name=f"汇报_记录{mid}.pptx", inline=False,
                          media="application/vnd.openxmlformats-officedocument.presentationml.presentation")


class CardBody(BaseModel):
    resolved: bool = False


@router.put("/meetings/{mid}/cards/{card_id}")
def set_card(mid: int, card_id: int, body: CardBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.brain import meeting_flow as mf

    with _brain(request, mf.TODO_FAILED) as c:
        card = c.set_card(mid, card_id, resolved=body.resolved)
    return {"id": card_id, "done": bool(getattr(card, "resolved", body.resolved))}


def _refuse_uploading(user: WebUser, mid: int) -> None:
    up, stop = _uploading_ids(user)
    if mid in up:
        from bll.brain.upload_state import STOPPING_LINE, UPLOADING_LINE

        raise HTTPException(status_code=409, detail=(STOPPING_LINE if mid in stop else UPLOADING_LINE) + "。")


class InfoBody(BaseModel):
    field: str
    value: Any = None
    shown: Optional[str] = None


@router.post("/meetings/{mid}/info")
def patch_info(mid: int, body: InfoBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """本场信息里改一样（客户 / 联系人 / 目的 / 性质）；value 是 None = 清掉。结果句照 `meeting_flow.patch_said`。"""
    from bll.brain import meeting_flow as mf
    from bll.brain import meeting_view as mv
    from bll.brain.present import kind_label

    if body.field not in mf.PATCH_WHAT:
        raise HTTPException(status_code=400, detail="认不出要改哪一样。")
    _refuse_uploading(user, mid)
    value = body.value
    if body.field in ("customer", "contact") and value is not None:
        if not isinstance(value, int) or isinstance(value, bool):
            raise HTTPException(status_code=400, detail="认不出要改成哪一个。")
    if body.field in ("purpose", "kind") and value is not None and not isinstance(value, str):
        raise HTTPException(status_code=400, detail="认不出要改成哪一个。")
    if value is None:
        shown = None
    elif body.field == "kind":
        shown = kind_label(value)
    elif body.field == "purpose":
        shown = _plain(value) or "清单外的值"
    elif body.field == "customer":
        shown = _plain(body.shown) or f"客户 #{value}"
    else:
        shown = _plain(body.shown) or f"联系人 #{value}"
    key = {"customer": "customer_id", "contact": "contact_id", "purpose": "visit_purpose",
           "kind": "conversation_kind"}[body.field]
    with _brain(request, mf.patch_failed(body.field)) as c:
        m = c.patch_meeting(mid, **{key: value})
    up, stop = _uploading_ids(user)
    return {"text": mf.patch_said(body.field, shown),
            "detail": mv.detail(m, rerun_state=_rerun_state(user, mid), uploading=mid in up, stopping=mid in stop)}


@router.get("/meetings/{mid}/contacts")
def meeting_contacts(mid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """挑联系人那扇窗：这一场关联的那家客户的联系人（`meeting_flow.contact_options`）。"""
    from bll.brain import meeting_flow as mf

    with _brain(request, mf.CONTACTS_FAILED) as c:
        m = c.get_meeting(mid)
        cid = getattr(m, "customer_id", None)
        if not isinstance(cid, int) or isinstance(cid, bool):
            return {"options": [], "said": mf.NO_CUSTOMER_FOR_CONTACT}
        customer = c.get_customer(cid)
    options, labels = mf.contact_options(customer)
    name = _plain(customer.name)
    return {"options": [{"value": v, "label": lab, "shown": labels.get(v, lab)} for v, lab in options],
            "current": getattr(m, "contact_id", None), "note": f"客户：{name}" if name else "",
            "said": "" if options else mf.NO_CONTACTS_TEXT}


@router.post("/meetings/{mid}/share")
def toggle_share(mid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """共享给运营 / 撤回共享（只存手机的、服务器没说存放在哪的改不了）。"""
    from bll.brain import meeting_flow as mf
    from bll.brain import meeting_view as mv
    from bll.brain.present import UNSHARED_DONE

    _refuse_uploading(user, mid)
    with _brain(request, mf.SHARE_FAILED) as c:
        m = c.get_meeting(mid)
        state = getattr(m, "share_state", None)
        why = mv.share_block_reason(state)
        if why:
            return {"text": why + "。", "tone": "warn", "detail": None}
        want = (state or "").strip() != "shared"
        m = c.set_share(mid, want)
    return {"text": mf.SHARED_TEXT if want else UNSHARED_DONE, "tone": "info",
            "detail": mv.detail(m, rerun_state=_rerun_state(user, mid))}


@router.post("/meetings/{mid}/delete", dependencies=[Depends(require_feature("meetings.delete"))])
def delete_meeting(mid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.brain import meeting_flow as mf

    _refuse_uploading(user, mid)
    with _brain(request, mf.DELETE_FAILED) as c:
        c.delete_meeting(mid)
    _holds().release(user.key, mid)
    return {"text": mf.DELETED_TEXT}


@router.get("/meetings/{mid}/finish_check")
def finish_check(mid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「生成复盘」之前：能不能（`finish_block_reason`）、要不要问一句（`finish_needs_confirm`）。"""
    from bll.brain import meeting_flow as mf

    _refuse_uploading(user, mid)
    with _brain(request, mf.FINISH_FAILED) as c:
        m = c.get_meeting(mid)
    why = mf.finish_block_reason(m)
    return {"ok": not why, "text": why, "confirm": (not why) and mf.finish_needs_confirm(m)}


@router.post("/meetings/{mid}/finish")
def finish(mid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """提交生成复盘（后台任务）。闸再判一次（发请求之前），服务器不拦「录音超时已停」。"""
    from bll.brain import meeting_flow as mf
    from bll.brain.errors import BrainError
    from web.server import brain

    _refuse_uploading(user, mid)
    state = request.app.state.brain
    try:
        client = brain.client(state)
    except BrainError as exc:
        raise _fail(exc, mf.FINISH_FAILED) from exc

    def work(job):
        try:
            m = client.get_meeting(mid)
            why = mf.finish_block_reason(m)
            if why:
                return {"ok": False, "text": why, "tone": "warn"}
            client.finish_meeting(mid)
        except BrainError as exc:
            return {"ok": False, "text": f"{mf.FINISH_FAILED}{exc.message}", "tone": "warn"}
        finally:
            client.close()
        return {"ok": True, "text": mf.FINISH_DONE, "tone": "info"}

    return {"job_id": state.jobs.submit(user.key, "meeting_finish", work).id}


@router.get("/meetings/{mid}/rerun_check", dependencies=[Depends(require_feature("meetings.rerun"))])
def rerun_check(mid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「重新生成复盘」之前那几道闸（照电脑版 `rerun`）：上传中 → 笔记 / 只存手机 / 状态不对 → 按住的那几分钟里 →
    正在跑 → 复盘失败的场先看有没有转写（一段都没有就不发）。过了才问那一句。"""
    from bll.brain import meeting_flow as mf

    _refuse_uploading(user, mid)
    with _brain(request, mf.RERUN_CHECK_FAILED) as c:
        m = c.get_meeting(mid)
        why = mf.rerun_block_reason(m)
        if why:
            return {"ok": False, "text": why}
        _holds().release_if_changed(user.key, [m])
        state = _rerun_state(user, mid)
        if state == "held":
            return {"ok": False, "text": mf.RERUN_MAYBE_RUNNING}
        if state == "busy":
            return {"ok": False, "text": mf.RERUN_BUSY}
        if getattr(m, "status", "") == "failed" and not list(c.get_transcript(mid) or []):
            return {"ok": False, "text": mf.RERUN_NO_TRANSCRIPT}
    return {"ok": True, "text": ""}


@router.post("/meetings/{mid}/rerun", dependencies=[Depends(require_feature("meetings.rerun"))])
def rerun(mid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """重新生成复盘（后台任务）。发出去那一刻记下时刻与状态：回来「不确定」时按住从这一刻算、拿这一刻的状态比。
    超时 / 断连（请求可能已经到了服务器）/ 网关 504：说「不确定」、按住，不说失败、不给重试。"""
    from bll.brain import meeting_flow as mf
    from bll.brain.errors import BrainError
    from web.server import brain

    _refuse_uploading(user, mid)
    state = request.app.state.brain
    if _rerun_state(user, mid) == "held":
        return {"job_id": "", "text": mf.RERUN_MAYBE_RUNNING}
    try:
        client = brain.client(state)
    except BrainError as exc:
        raise _fail(exc, mf.RERUN_FAILED_PREFIX) from exc
    key = (user.key, mid)
    with _RERUNS_LOCK:
        if key in _RERUNS:
            client.close()
            return {"job_id": "", "text": mf.RERUN_BUSY}
        _RERUNS[key] = "starting"

    def work(job):
        started = time.monotonic()
        try:
            # 闸再判一次（问那一句的时候人可能隔了一会儿）；读不回来不当成「不能」，照发——状态记成空串，
            # 回来「不确定」时只等到点才放开（同电脑版：发的时候不知道状态的只等到点）
            try:
                m0 = client.get_meeting(mid)
            except BrainError:
                m0 = None
            if m0 is not None:
                why = mf.rerun_block_reason(m0)
                if why:
                    return {"ok": False, "text": why, "tone": "warn"}
            status0 = str(getattr(m0, "status", "") or "")
            try:
                result = client.rerun_debrief(mid)
            except BrainError as exc:
                if mf.rerun_maybe_ran(exc):
                    _holds().hold(user.key, mid, started, status0)
                    return {"ok": False, "text": mf.RERUN_UNSURE, "tone": "warn", "unsure": True}
                return {"ok": False, "text": f"{mf.RERUN_FAILED_PREFIX}{exc.message}", "tone": "warn"}
            text, tone = mf.rerun_result(result)
            return {"ok": tone == "info", "text": text, "tone": tone}
        finally:
            client.close()
            with _RERUNS_LOCK:
                _RERUNS.pop(key, None)

    job = state.jobs.submit(user.key, "meeting_rerun", work)
    with _RERUNS_LOCK:
        if key in _RERUNS:
            _RERUNS[key] = job.id
    return {"job_id": job.id, "text": ""}


# ── 上传录音 ──────────────────────────────────────────────────────────────


class PrecheckBody(BaseModel):
    size: int = 0
    head: str = ""


@router.post("/meetings/upload/precheck", dependencies=[Depends(require_feature("meetings.upload"))])
def upload_precheck(body: PrecheckBody, user: WebUser = Depends(current_user)) -> dict:
    """浏览器交文件之前先问一次：大小与开头 16 字节（base64）。过了回空串。同一个人已有一段在传也在这里说。"""
    import base64

    from bll.brain import meeting_flow as mf
    from bll.brain.upload import precheck_head

    if _upload_of(user) is not None:
        return {"ok": False, "text": mf.UPLOAD_ONE_AT_A_TIME}
    try:
        head = base64.b64decode(body.head or "", validate=True)
    except ValueError:
        head = b""
    why = precheck_head(int(body.size), head, max_bytes=int(_settings().upload_max_bytes))
    return {"ok": not why, "text": mf.UPLOAD_CANT_PREFIX + why if why else ""}


_SAFE_STEM = re.compile(r"[^0-9A-Za-z._-]+")


def _upload_dir(user: WebUser) -> Path:
    from bll.brain.cache import safe_name
    from bll.config import data_path

    return Path(data_path("web", "uploads", safe_name(user.key, fallback="_unknown", limit=64)))


@router.post("/meetings/upload", dependencies=[Depends(require_feature("meetings.upload"))])
async def upload(request: Request, kind: str = Query(...), name: str = Query(""),
                 user: WebUser = Depends(current_user)) -> dict:
    """收下浏览器交来的整份录音（请求体就是文件），预检过了起一件后台任务往明言大脑传。"""
    from starlette.concurrency import run_in_threadpool

    from bll.brain import meeting_flow as mf

    if kind not in dict(mf.UPLOAD_KIND_OPTIONS):
        raise HTTPException(status_code=400, detail=mf.UPLOAD_NO_KIND)
    max_bytes = int(_settings().upload_max_bytes)
    with _UPLOADS_LOCK:
        if user.key in _UPLOADS:
            raise HTTPException(status_code=409, detail=mf.UPLOAD_ONE_AT_A_TIME)
        _UPLOADS[user.key] = UploadState()
    suffix = Path(_SAFE_STEM.sub("_", name or "")).suffix[:12] or ".bin"
    folder = _upload_dir(user)
    path = folder / f"{int(time.time())}_{secrets.token_hex(6)}{suffix}"
    try:
        await run_in_threadpool(folder.mkdir, parents=True, exist_ok=True)
        total = 0
        with open(path, "wb") as fh:
            async for chunk in request.stream():
                total += len(chunk)
                if total > max_bytes:
                    break
                fh.write(chunk)
        if total > max_bytes:
            from bll.brain.upload import too_large_msg

            raise HTTPException(status_code=400, detail=mf.UPLOAD_CANT_PREFIX + too_large_msg(total, max_bytes))
        from bll.brain.upload import precheck_reason

        why = precheck_reason(str(path), max_bytes=max_bytes)
        if why:
            raise HTTPException(status_code=400, detail=mf.UPLOAD_CANT_PREFIX + why)
    except BaseException:
        _drop_upload(user, path)
        raise
    return _start_upload(request, user, path, kind)


def _drop_upload(user: WebUser, path: Path) -> None:
    with _UPLOADS_LOCK:
        _UPLOADS.pop(user.key, None)
    try:
        path.unlink()
    except OSError:
        pass


def _start_upload(request: Request, user: WebUser, path: Path, kind: str) -> dict:
    from bll.brain import meeting_flow as mf
    from bll.brain import upload as recording_upload
    from bll.brain.errors import BrainError
    from web.server import brain

    state = request.app.state.brain
    try:
        client = brain.client(state)
    except BrainError as exc:
        _drop_upload(user, path)
        raise _fail(exc, mf.UPLOAD_FAILED_PREFIX) from exc
    slot = _upload_of(user)

    def work(job):
        if slot is not None:
            slot.job_id = job.id

        def created(mid: int) -> None:
            if slot is not None:
                slot.mid = int(mid)
            job.emit("notice", {"kind": "created", "mid": int(mid)})

        def said(result: dict) -> dict:
            # 结果先当一条事件发出去：按了「停止」的那一趟任务记成「已停下」、返回值不留，那场记录怎么收拾的
            # 只在这一条里（任务器 jobs.py 不动）
            job.emit("notice", dict(result, kind="result"))
            return result

        def progress(text: str) -> None:
            job.progress(text=text)

        try:
            mid = recording_upload.import_recording(
                client, str(path), segment_kind=kind, cancel=job.should_stop, progress=progress,
                on_created=created, max_bytes=int(_settings().upload_max_bytes))
            return said({"ok": True, "mid": mid, "text": mf.UPLOAD_DONE, "tone": "info"})
        except BrainError as err:
            mid = getattr(err, "meeting_id", None)
            if getattr(err, "kind", "") == "cancelled":
                text = mf.UPLOAD_STOPPED_PREFIX + str(getattr(err, "cleanup_note", "") or "")
            else:
                text = mf.upload_failed_lead(err) + str(getattr(err, "message", "") or "").strip()
            return said({"ok": False, "mid": mid, "text": text, "tone": "warn",
                         "cleanup": getattr(err, "cleanup", "none")})
        finally:
            client.close()
            _drop_upload(user, path)

    job = state.jobs.submit(user.key, "meeting_upload", work)
    if slot is not None:
        slot.job_id = job.id
        slot.path = str(path)
    return {"job_id": job.id, "text": mf.UPLOAD_STARTED}


@router.post("/meetings/upload/stop", dependencies=[Depends(require_feature("meetings.upload"))])
def upload_stop(request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「停止」：叫停这个人正在传的那一段（中断请求、那场空记录照电脑版收拾）。"""
    from bll.brain import meeting_flow as mf

    slot = _upload_of(user)
    if slot is None or not slot.job_id:
        return {"text": ""}
    slot.stopping = True
    request.app.state.brain.jobs.stop(slot.job_id, user.key)
    return {"text": mf.UPLOAD_STOPPING}


# ── 团队共享（只有运营管理账号） ─────────────────────────────────────────────


def _team_gate() -> None:
    from bll.brain import meeting_flow as mf

    if not _admin():
        raise HTTPException(status_code=403, detail=mf.TEAM_NOT_ADMIN)


@router.get("/archive")
def list_archive(request: Request, limit: int = 0, user: WebUser = Depends(current_user)) -> dict:
    from bll.brain import meeting_flow as mf
    from bll.brain import meeting_view as mv
    from bll.brain.settings import ARCHIVE_LIMIT_MAX

    _team_gate()
    s = _settings()
    want = int(limit) if limit > 0 else min(int(s.meeting_page_size), int(ARCHIVE_LIMIT_MAX))
    with _brain(request, mf.TEAM_FAILED) as c:
        page = mf.archive_in_segments(c, None, want, max(1, int(ARCHIVE_LIMIT_MAX)))
    items = list(page.items)
    total = page.total if isinstance(page.total, int) and not isinstance(page.total, bool) else None
    has_more = (total > len(items)) if total is not None else len(items) >= want
    return {"cards": [mv.archive_card(x) for x in items], "total": total, "loaded": len(items),
            "has_more": has_more, "empty": "" if items else mf.TEAM_EMPTY,
            "more_text": mf.more_text(total) if has_more else ""}


@router.get("/archive/{mid}")
def get_archive(mid: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.brain import meeting_flow as mf
    from bll.brain import meeting_view as mv

    _team_gate()
    with _brain(request, mf.TEAM_DETAIL_FAILED) as c:
        return mv.archive_detail(c.get_archive(mid))
