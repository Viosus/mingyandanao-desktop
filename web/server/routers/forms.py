"""表单页（2026-10-26 网页版第 2 期），照电脑版 `activity/form_activity.py` + `activity/form_flow.py` + `ui/widgets/chat_form.FormCard`：
打开（按库里的数据预填、哪几项带不出来如实说）→ 存草稿 / 载入上次 → 按「生成」先自检必填 → 确认窗原样回显终值（铁律 2）→
确认才出单据（后台任务）。

判据与那几句话都在 bll（电脑版同一份）：
- 字段定义与预填：`bll/forms.load_form_spec`（config/forms.yaml，取不到的留空并说为什么，铁律 3）；
- 分组标题、每一格用什么编辑器（哪一格挂月历：`bll/widgets/date_kind.looks_like_date`）、「这一项带不出来」、
  草稿那一行、必填自检、确认窗那几行：`bll/forms.py`；
- 「从文件读出来的信息」面板：`bll/readout.order_readout` + 那几行字；
- 出单据与出错说法：`bll/forms_render.generate`（合同两种版式、订单 Excel、别的 docx；没登录说「打不开数据库」）。
没点名哪一单时按库里最新录入的那一单预填并说出来（同电脑版）；点名的那一单这个账号看不见就照实说不在范围里。
值一律按表单上的先后收、只读的那一格照程序填的（`bll/forms.values_from`，人改不了订单号那一格）。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from web.server.db import bad_request, not_found, open_conn
from web.server.deps import WRITABLE, WebUser, current_user
from web.server.features import require_feature

_LOG = logging.getLogger(__name__)

# 表单页 = 「导出订单 / 合同」那一条路（`orders.export`，2026-11-02）：岗位用不了的人整个 router 403、照实说一句
router = APIRouter(dependencies=[Depends(require_feature("orders.export"))])


class FormBody(BaseModel):
    order_id: int | None = None
    values: dict = {}


def _check_order(conn, order_id: int | None) -> None:
    if order_id is None:
        return
    from bll.exports_flow import visible_order

    row, why = visible_order(conn, order_id)
    if row is None:
        raise not_found(why)


def _spec(conn, form_key: str, order_id: int | None):
    from bll.forms import load_form_spec, no_form_said

    _check_order(conn, order_id)
    spec = load_form_spec(form_key, conn=conn, order_id=order_id)
    if spec is None:
        raise not_found(no_form_said(form_key))
    return spec


def _readout(conn, order_id: int | None) -> list[dict]:
    from bll import readout

    if order_id is None:
        return []
    try:
        return readout.order_readout(conn, order_id)
    except Exception:  # noqa: BLE001 - 核对面板取不到不该拦住表单本身（同电脑版）
        _LOG.exception("取「从文件读出来的信息」失败")
        return []


def _readout_json(entries: list[dict]) -> dict:
    from bll.readout import NOT_READ, readout_caption, readout_row, readout_title

    return {
        "caption": readout_caption(entries),
        "entries": [{"title": readout_title(e), "parsed": bool(e.get("parsed")), "reason": str(e.get("reason") or ""),
                     "rows": [{"text": readout_row(label, value), "blank": value == NOT_READ}
                              for label, value in e.get("rows") or []]}
                    for e in entries],
    }


def _field_json(fld) -> dict:
    from bll.forms import editor_kind, missing_line

    return {"key": fld.key, "label": fld.label, "editor": editor_kind(fld),
            # 必填 / 建议填只剩字的样子（加粗），不写「（必填）」（2026-09-28 铁律 12）
            "emphasis": bool(fld.required or fld.advise), "required": bool(fld.required),
            "options": list(fld.options), "value": str(fld.value or ""), "missing": missing_line(fld)}


@router.get("/forms/{form_key}")
def open_form(form_key: str, order_id: int | None = None, user: WebUser = Depends(current_user)) -> dict:
    from bll.forms import draft_said, group_caption, load_draft, newest_order_id, open_said
    from bll.forms_render import CANCELLED_SAID, DECLINED_SAID

    with open_conn() as conn:
        picked_newest = False
        if order_id is None:
            # 没点名哪一单就按最新录入的那一单预填——这是替人选的，要说出来（同电脑版）
            order_id = newest_order_id(conn)
            picked_newest = order_id is not None
        spec = _spec(conn, form_key, order_id)
        draft, when = load_draft(conn, form_key, order_id=order_id)
        entries = _readout(conn, order_id)
    groups = []
    for g in spec.groups:
        groups.append({"caption": group_caption(g.name), "fields": [_field_json(f) for f in g.fields]})
    return {
        "form_key": form_key,
        "order_id": order_id,
        "title": spec.title,
        "opened": open_said(spec, picked_newest=picked_newest),
        "draft": {"line": draft_said(when), "values": draft if when else {}},
        "readout": _readout_json(entries) if order_id is not None else None,
        "groups": groups,
        "cancelled": CANCELLED_SAID,
        "declined": DECLINED_SAID,
    }


@router.post("/forms/{form_key}/draft", dependencies=WRITABLE)
def save_draft(form_key: str, body: FormBody, user: WebUser = Depends(current_user)) -> dict:
    """「保存草稿」：同一 (表单, 单) 覆盖（`bll/forms.save_draft`）。存不下来说「草稿存不下来：原因」。"""
    from bll import errtext
    from bll.forms import DRAFT_JUST_NOW, draft_failed, draft_said, save_draft as save, values_from
    from bll.store import db

    try:
        conn = db.connect()
    except OSError as exc:
        raise HTTPException(status_code=503, detail=draft_failed(errtext.said(exc))) from exc
    try:
        spec = _spec(conn, form_key, body.order_id)
        save(conn, form_key, values_from(spec, body.values), order_id=body.order_id)
    finally:
        conn.close()
    return {"draft_line": draft_said(DRAFT_JUST_NOW)}


@router.post("/forms/{form_key}/confirm", dependencies=WRITABLE)
def confirm(form_key: str, body: FormBody, user: WebUser = Depends(current_user)) -> dict:
    """按「生成」：先自检必填（缺了逐项说、不生成）；过了交确认窗那一问与原样回显的那几行（铁律 2）。"""
    from bll.forms import confirm_lines, confirm_title, required_problem, values_from

    with open_conn() as conn:
        spec = _spec(conn, form_key, body.order_id)
    values = values_from(spec, body.values)
    problem = required_problem(spec, values)
    if problem:
        return {"problem": problem}
    return {"problem": "", "title": confirm_title(spec), "lines": confirm_lines(spec, values)}


@router.post("/forms/{form_key}/generate", dependencies=WRITABLE)
def generate(form_key: str, body: FormBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """确认之后出单据（后台任务）。结果 {ok, said, files}：出成了 `said` 是「已生成：」+ 文件名 + 说明，
    没出成是那一句原因（同电脑版）。必填照旧再自检一遍（不经确认窗直接调也拦得住）。"""
    from bll.forms import required_problem, values_from

    with open_conn() as conn:
        spec = _spec(conn, form_key, body.order_id)
    values = values_from(spec, body.values)
    problem = required_problem(spec, values)
    if problem:
        raise bad_request(problem)

    def work(job):
        from bll.forms_render import generate as make, generated_said
        from bll.store import db
        from web.server.routers.exports import product_json

        outcome = make(spec, values)
        if not outcome.ok:
            return {"ok": False, "said": outcome.said, "files": []}
        files = []
        try:
            conn = db.connect()
        except OSError:
            conn = None
        try:
            for path in outcome.paths:
                if conn is not None:
                    files.append(product_json(conn, path))
                else:
                    from pathlib import Path

                    name = Path(str(path)).name
                    files.append({"id": None, "name": name, "on_cloud": False, "preview": "download"})
        finally:
            if conn is not None:
                conn.close()
        from web.server.routers.badges import invalidate_stages

        invalidate_stages()
        return {"ok": True, "said": generated_said([f["name"] for f in files], outcome.note), "files": files}

    job = request.app.state.brain.jobs.submit(user.key, f"form_{form_key}", work, heavy=True)
    return {"job_id": job.id}
