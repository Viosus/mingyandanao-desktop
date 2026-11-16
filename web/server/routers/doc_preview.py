"""资源页文件夹「文件」页签下面那张合同预览（2026-11-05 网页版跟上电脑版 2026-11-04 那一笔）。

用户原话（电脑版那一笔）：「点进云文件夹的时候第一时间会看到所有的文件，在所有文件的下面会出现一张根据已有信息做的合同，合同上空着的
格子标红，用户可以自行往合同里面填字。虽然默认的是用合同格式预览，用户也需要能用其他的格式预览。」

**拼法、标红、人填的字、几种版式、没看价权限拿掉价钱，全是电脑版那一份 `bll/inbox/doc_preview.py`**（零 Qt、零模型）；
这里只把它交出来的 `Preview` 摆成浏览器认得的样子（格子、样式、合并、列宽行高按电脑版 `page_text.column_px / row_px` 换成像素）。
人填的字存公司库 `form_drafts(doc-preview)` 一单一行，电脑版与网页版共用、几种版式共用。

- `POST resources/folder/{oid}/preview`  {layout}：拼一张（任务；同电脑版 `_preview_build`）；
- `POST resources/folder/{oid}/preview/edit`  {layout, target, text}：先存那一格（`save_edit`：先读、只合这一格、马上写），再拼一张；
- `POST resources/folder/{oid}/preview/save`  {layout}：「存进本单」（`save_into_order`：落导出目录、登记 converted、上云）。

几条口径：
- **拼出来的那一份每人一份**：`doc_preview.preview_dir` 绑了上下文时落 `…/web/<人>/<单>/`（看不看得到价拼出来的不一样）；
  「存进本单」存的就是这个人最后拼的那一份（同电脑版存眼前这一份），没有看价权限的人没有这一颗键、接口 403；
- **只认这个人眼前那一张里真有的格子**：改一格时拿交上来的那一格去对他最后拼的那一张（服务端记着），对不上不存——浏览器交上来的
  不能把字写进一张没有那一格的单据（没有看价权限的人那一张里单价格本来就不能填）；
- 收件箱有着落的项用这一家厂那一份收件箱里这一单的结论（`web/server/inbox.InboxHub`）；还没核对过就当场零模型算一遍、记进去
  （同「AI收件箱」页签进门那一下）；
- 字只有名字、数据、结果（铁律 12），不说 AI 怎么干的活（2026-10-15）；服务器上的路径不上屏。
"""

from __future__ import annotations

import threading

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from web.server.db import open_conn
from web.server.deps import WRITABLE, WebUser, current_user
from web.server.features import require_feature

def _not_outsourcer(user: WebUser = Depends(current_user)) -> None:
    """外协人员（只看发给自己的文件，2026-11-02）一律 403：这张预览把这一单没发给他的合同、料单、报价上的东西
    （需方、单价、加工要求）拼在一起，比他看得见的那几份文件多（同 `/files/{n}/content` 那道看文件的闸门）。"""
    from bll.auth import limits

    if limits.is_outsourcer(user.ctx.identity):
        raise HTTPException(status_code=403, detail=limits.READ_ONLY_SAID + "。")


# 岗位用不了「合同预览」（`orders.preview`，2026-11-04）的人：三条接口 403、照实说一句；浏览器上那一块也不摆
router = APIRouter(dependencies=[Depends(require_feature("orders.preview")), Depends(_not_outsourcer)])

#: 这个人最后拼的那一张：{(这个人, 订单, 版式): 那一张里能填的格子 [(kind, key, ref, role)]}——改一格时拿它对（一人最多记几张）
_LAST: dict = {}
_LAST_LOCK = threading.Lock()
_LAST_PER_USER = 12

#: 「存进本单」那一趟底栏上的动词（同电脑版 `run_task(label="正在存进本单")`；拼那一趟只在预览那一块自己转圈）
SAVE_VERB = "正在存进本单"


class BuildBody(BaseModel):
    layout: str = ""


class EditBody(BaseModel):
    layout: str = ""
    target: dict = Field(default_factory=dict)
    text: str = ""


def _target_key(target: dict) -> tuple:
    return tuple(str((target or {}).get(k) or "") for k in ("kind", "key", "ref", "role"))


def _remember(user_key: str, oid: int, pv) -> None:
    cells = {_target_key(c.target()) for s in pv.sheets for c in s.cells.values() if c.editable}
    with _LAST_LOCK:
        _LAST.pop((user_key, int(oid), pv.layout), None)
        _LAST[(user_key, int(oid), pv.layout)] = cells
        mine = [k for k in _LAST if k[0] == user_key]
        for k in mine[:-_LAST_PER_USER]:
            _LAST.pop(k, None)


def _editable(user_key: str, oid: int, layout: str, target: dict) -> bool:
    with _LAST_LOCK:
        cells = _LAST.get((user_key, int(oid), layout))
    return cells is not None and _target_key(target) in cells


def _sheet_json(sheet) -> dict:
    """一张表交给浏览器：有字或能填的格子、样式、合并、列宽行高（像素，同 Excel 页 `excel_work` 那一份换法）。"""
    from bll.excel import page_text as pt

    cells = []
    for (r, c), cell in sorted(sheet.cells.items()):
        if not cell.text and not cell.editable:
            continue
        item = {"r": int(r), "c": int(c), "t": cell.text}
        if cell.editable:
            item.update({"kind": cell.kind, "key": cell.key, "ref": cell.ref, "role": cell.role, "edit": cell.edit,
                         "blank": bool(cell.blank), "multiline": bool(cell.multiline),
                         "choices": [str(x) for x in cell.choices]})
        cells.append(item)
    return {
        "title": sheet.title, "n_rows": int(sheet.n_rows), "n_cols": int(sheet.n_cols), "cells": cells,
        "styles": [[int(r), int(c), st] for (r, c), st in sorted(sheet.styles.items())],
        "merges": [[int(x) for x in m] for m in sheet.merges],
        "col_widths": [[int(c), pt.column_px(w)] for c, w in sorted(sheet.widths.items())],
        "row_heights": [[int(r), pt.row_px(h)] for r, h in sorted(sheet.heights.items())],
    }


def payload(pv, result: str = "") -> dict:
    """一张预览交给浏览器（版式下拉、「存进本单」那颗键的名字跟着交，浏览器不抄字）。"""
    from bll.inbox import doc_preview as dp

    out = {
        "ok": bool(pv.ok), "said": str(pv.said or ""), "order_id": pv.order_id, "layout": pv.layout,
        "layouts": [[k, t] for k, t in dp.layout_titles()], "priced": bool(pv.priced),
        "save_label": dp.SAVE_LABEL, "blanks": int(pv.blanks) if pv.ok else 0,
        "note": dp.blanks_said(pv.blanks) if pv.ok else "",
        "sheets": [_sheet_json(s) for s in pv.sheets] if pv.ok else [],
        "result": result,
    }
    return out


def _check_order(oid: int) -> dict:
    """这一单要在这个人看得见的范围里（同资源页 `_visible_order`：只看已确认 / 有范围的账号看不见的单 404）。"""
    from web.server.routers.resources import _visible_order

    with open_conn() as conn:
        return _visible_order(conn, int(oid))


def _inbox_result(request: Request, oid: int, conn):
    """这一单的收件结论：这一家厂那一份收件箱里记着的；还没有就当场零模型算一遍、记进去（同「AI收件箱」页签进门那一下）。"""
    hub = getattr(request.app.state.brain, "inbox", None)
    if hub is None:
        return None
    res = hub.result(oid)
    if res is None:
        from bll.inbox import actions

        res, _change = actions.evaluate_now(oid, conn)
        if res is not None:
            hub.put_result(oid, res)
    return res


def _build_job(request: Request, user: WebUser, oid: int, layout: str, edit: dict | None = None) -> dict:
    from bll.inbox import doc_preview as dp

    layout = dp.norm_layout(layout)
    state = request.app.state.brain

    def work(job):
        from bll.auth.service import can_see_price
        from bll.store import db

        try:
            priced = bool(can_see_price())
        except Exception:  # noqa: BLE001 - 判不出看价权限按没有（同看价闸门）
            priced = False
        said = ""
        conn = db.connect()
        try:
            if edit is not None:
                said = dp.save_edit(conn, oid, edit["target"], edit["text"]) or ""
            res = _inbox_result(request, oid, conn)
            pv = dp.build(conn, oid, layout, inbox=res, priced=priced)
        finally:
            conn.close()
        if pv.ok:
            _remember(user.key, oid, pv)
        return payload(pv, said)

    return {"job_id": state.jobs.submit(user.key, "doc_preview", work).id}


@router.post("/resources/folder/{oid}/preview")
def build_preview(oid: int, body: BuildBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """拼一张（进文件夹、换版式、文件或收件结论变了时浏览器来要；后台任务，零模型）。"""
    _check_order(oid)
    return _build_job(request, user, int(oid), body.layout)


@router.post("/resources/folder/{oid}/preview/edit", dependencies=WRITABLE)
def edit_preview(oid: int, body: EditBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """人在一格里填了字：先存这一格，再拼一张。交上来的那一格要在这个人最后拼的那一张里真能填，对不上不存、照拼一张。"""
    from bll.inbox import doc_preview as dp

    _check_order(oid)
    layout = dp.norm_layout(body.layout)
    edit = None
    if _editable(user.key, int(oid), layout, body.target):
        edit = {"target": {k: str(body.target.get(k) or "") for k in ("kind", "key", "ref", "role")},
                "text": str(body.text if body.text is not None else "")}
    return _build_job(request, user, int(oid), layout, edit)


@router.post("/resources/folder/{oid}/preview/save", dependencies=WRITABLE)
def save_preview(oid: int, body: BuildBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「存进本单」：把这个人最后拼的那一张（这一种版式）存成这一单的一份文件（落导出目录、登记 converted、上云）。
    没有看价权限的人没有这颗键（同电脑版 `set_save_visible(priced)`）：403。"""
    from bll.auth.service import can_see_price
    from bll.inbox import doc_preview as dp

    row = _check_order(oid)
    try:
        priced = bool(can_see_price())
    except Exception:  # noqa: BLE001 - 判不出看价权限按没有
        priced = False
    if not priced:
        raise HTTPException(status_code=403, detail=dp.NOTHING_TO_SAVE)
    layout = dp.norm_layout(body.layout)
    path = dp.preview_dir(int(oid)) / f"{layout}.xlsx"
    with _LAST_LOCK:
        built = (user.key, int(oid), layout) in _LAST
    if not built or not path.is_file():
        return {"said": dp.NOTHING_TO_SAVE, "ok": False}
    titles = dict(dp.layout_titles())
    no = str(row.get("order_no") or "").strip() or f"单{int(oid)}"
    name = f"{no}_{titles.get(layout, layout)}"
    state = request.app.state.brain

    def work(job):
        from bll.store import db

        def progress(sent, total):
            job.progress(done=int(sent or 0), total=int(total or 0), label=path.name, verb=SAVE_VERB)

        conn = db.connect()
        try:
            ok, said = dp.save_into_order(conn, int(oid), path, name=name, progress=progress, layout=layout)
        finally:
            conn.close()
        if ok:
            from web.server.routers.badges import invalidate_stages

            invalidate_stages()
        return {"said": said, "ok": bool(ok)}

    return {"job_id": state.jobs.submit(user.key, "doc_preview_save", work, heavy=True).id, "said": dp.SAVE_STARTED}
