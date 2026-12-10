"""Excel 编辑页（2026-10-26 网页版第 2 期），照电脑版 `activity/excel_activity.py`。

活都在 `web/server/excel_work.py`（工作副本、读、存、转、登记），字都在 `bll/excel/page_text.py`（电脑版同一份）；这里只是口子：
- `GET  api/excel/meta`：键的名字、几句结果、浏览器要填空的那几句「样子」（`{n}` / `{rows}` 这类空位）；
- `POST api/excel/open`    {file_id, sheet?, cell? | row? col?}：后台任务——取回本体、开一份工作副本、摆第一张（或点名的）分表；
- `POST api/excel/sheet`   {file_id, sid, sheet}：后台任务——换一张分表；
- `POST api/excel/save`    {file_id, sid, base_sha, sheet, cells:[{row, col, text}], confirm_lossy, force}：后台任务——存人改过的那几格、回传云端；
  别处在打开之后存过回 `conflict`；表里有存不回去的东西而没带 `confirm_lossy` 一格不写；
- `POST api/excel/convert` {file_id, sid}：后台任务——老 .xls 转成 xlsx、登记成库里新的一份、打开它；
- `POST api/excel/import`  {token, sheet?}：浏览器交上来的一份（`api/uploads` 暂存的号）先登记进库再打开（同电脑版拖进来的表）；
- `GET  api/excel/{sid}/thumb|image|download`：格子里的缩略图、原图、这一份副本（下载）。
任务结果一律 `{ok, said, …}`；做不了、说得出原因的（找不到、看不到、没上云、读不出）也是 `ok: false` 的结果，不算出错；
连不上库这类才是任务出错（那一句原因照 `bll/errtext.said`）。
"""

from __future__ import annotations

from typing import Any, Callable, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from web.server import excel_work
from web.server.deps import WRITABLE, WebUser, current_user
from web.server.features import require_feature

# 岗位用不了「Excel 编辑」（`orders.excel`，2026-11-02）的人：整个 router 403、照实说一句
router = APIRouter(dependencies=[Depends(require_feature("orders.excel"))])


class OpenBody(BaseModel):
    file_id: int
    sid: str = ""
    sheet: str = ""
    cell: str = ""
    row: int = 0
    col: int = 0


class SheetBody(BaseModel):
    file_id: int
    sid: str = ""
    sheet: str = ""


class SaveBody(BaseModel):
    file_id: int
    sid: str = ""
    base_sha: str = ""
    sheet: str = ""
    cells: list[dict] = []
    confirm_lossy: bool = False
    force: bool = False


class ConvertBody(BaseModel):
    file_id: int
    sid: str = ""


class ImportBody(BaseModel):
    token: str = ""
    sheet: str = ""


@router.get("/excel/meta")
def meta(user: WebUser = Depends(current_user)) -> dict:
    from bll.excel import page_text as pt

    return {
        "title": pt.PAGE_TITLE,
        "names": {"open": pt.OPEN_NAME, "save": pt.SAVE_NAME, "convert": pt.CONVERT_NAME,
                  "discard_title": pt.DISCARD_TITLE, "discard_ok": pt.DISCARD_OK, "cancel": pt.CANCEL,
                  "lossy_title": pt.LOSSY_TITLE, "lossy_ok": pt.LOSSY_OK,
                  "conflict_title": pt.CONFLICT_TITLE, "conflict_ok": pt.CONFLICT_OK, "reload": pt.RELOAD_NAME,
                  "ask_ai": pt.ASK_AI_NAME},
        # 样子：`{n}` / `{rows}` / `{cols}` / `{name}` / `{sheet}` / `{cell}` 是空位，浏览器填（电脑版走同一个样子）
        "said": {"not_open": pt.NOT_OPEN, "paste_readonly": pt.PASTE_READONLY, "paste_empty": pt.PASTE_EMPTY,
                 "pasted": pt.PASTED_SHAPE, "discard_body": pt.DISCARD_BODY_SHAPE, "save_label": pt.SAVE_LABEL_SHAPE,
                 "conflict_body": pt.CONFLICT_BODY_SHAPE, "conflict": pt.CONFLICT_SAID,
                 "image_unreadable": pt.IMAGE_UNREADABLE, "preview_title": pt.PREVIEW_TITLE_SHAPE,
                 "copy_gone": pt.COPY_GONE,
                 # 资源页拖来 / 复制来的库里的文件（2026-11-05 网页版对齐，同电脑版 on_library_files_dropped）：
                 # 没带编号的不收那一句；几份一起来只开第一份时接在结果后面那半句（{n} = 没开的几份）
                 "no_library_id": pt.NO_LIBRARY_ID, "only_first": pt.only_first(1).replace("1", "{n}", 1)},
        "image_row_min_px": pt.IMAGE_ROW_MIN_PX,
        "accept": ".xlsx,.xls",
    }


def _submit(request: Request, user: WebUser, kind: str, fn: Callable[[Any], dict]) -> dict:
    """在后台任务里开库、干活。Refused（说得出原因的做不了）变成 `ok: false` 的结果。"""
    state = request.app.state.brain

    def work(_job):
        from bll.store import db

        conn = db.connect()
        try:
            return fn(conn)
        except excel_work.Refused as exc:
            return {"ok": False, "said": str(exc)}
        finally:
            conn.close()

    return {"job": state.jobs.submit(user.key, kind, work).id}


def _focus(body: OpenBody) -> Optional[tuple]:
    from bll.excel.session import parse_cell

    cell = (body.cell or "").strip()
    if cell:
        return parse_cell(cell)
    if body.row > 0:
        return (int(body.row), int(body.col or 1))
    return None


@router.post("/excel/open")
def open_book(body: OpenBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    focus = _focus(body)
    return _submit(request, user, "excel_open", lambda conn: excel_work.open_book(
        conn, user, int(body.file_id), sid=body.sid, sheet=body.sheet, focus=focus))


@router.post("/excel/sheet")
def read_sheet(body: SheetBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    return _submit(request, user, "excel_sheet", lambda conn: excel_work.read_other_sheet(
        conn, user, int(body.file_id), body.sid, body.sheet))


@router.post("/excel/save", dependencies=WRITABLE)
def save(body: SaveBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    return _submit(request, user, "excel_save", lambda conn: excel_work.save(
        conn, user, int(body.file_id), sid=body.sid, base_sha=body.base_sha, sheet=body.sheet, cells=body.cells,
        confirm_lossy=body.confirm_lossy, force=body.force))


@router.post("/excel/convert", dependencies=WRITABLE)
def convert(body: ConvertBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    return _submit(request, user, "excel_convert", lambda conn: excel_work.convert(
        conn, user, int(body.file_id), body.sid))


@router.post("/excel/import", dependencies=WRITABLE)
def import_staged(body: ImportBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    from web.server import staging

    path = staging.take(user, [body.token])[0]          # 号不对 / 那一份不在了：400，那一句原因照 staging 说
    return _submit(request, user, "excel_import", lambda conn: excel_work.import_staged(
        conn, user, path, sheet=body.sheet))


def _work(user: WebUser, sid: str) -> excel_work.Work:
    from bll.excel import page_text as pt

    work = excel_work.WORKS.get(user.key, sid)
    if work is None:
        raise HTTPException(status_code=404, detail=pt.COPY_GONE)
    return work


_PRIVATE = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=600"}


@router.get("/excel/{sid}/thumb")
def thumb(sid: str, sheet: str = Query(""), ref: str = Query(""), user: WebUser = Depends(current_user)):
    from bll.excel import page_text as pt

    data = _work(user, sid).thumbs.get((sheet, ref))
    if not data:
        raise HTTPException(status_code=404, detail=pt.IMAGE_UNREADABLE)
    return Response(content=data, media_type="image/png", headers=_PRIVATE)


@router.get("/excel/{sid}/image")
def image(sid: str, sheet: str = Query(""), ref: str = Query(""), user: WebUser = Depends(current_user)):
    """原图（电脑版双击有图的那一格开预览窗）。浏览器摆不出来的（WMF / EMF、坏图）照电脑版说「这张图读不出来。」"""
    from bll.excel import page_text as pt
    from bll.excel.session import sheet_image

    work = _work(user, sid)
    with work.lock:
        data, said = sheet_image(str(work.path), sheet, ref)
    kind = excel_work.image_type(data or b"")
    if not data or not kind:
        raise HTTPException(status_code=422, detail=said or pt.IMAGE_UNREADABLE)
    return Response(content=data, media_type=kind, headers={**_PRIVATE, "Cache-Control": "private, no-store"})


@router.get("/excel/{sid}/download")
def download(sid: str, user: WebUser = Depends(current_user)):
    """这一份副本（存过的样子）交给浏览器下载——电脑版「用电脑程序打开」在网页上能做的就是这个。"""
    work = _work(user, sid)
    name = work.name
    ascii_name = name.encode("ascii", "replace").decode("ascii").replace('"', "_")
    headers = {"Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}",
               "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"}
    return FileResponse(str(work.path), media_type="application/octet-stream", headers=headers)
