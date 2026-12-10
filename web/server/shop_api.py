"""车间草稿本在网页版服务端的那几条接口：处理函数只此一份（2026-12-02）。

车间草稿本：排单的人在电脑版上把生产任务单下发到车间，工人在平板上看任务单页图、打勾、手写，按工序分图层
（`bll/shop/`）。平板上的 App → 手机服务端 → 本机桥 → 这个进程。两套门共用这里：
- `routers/shop.py`：浏览器会话门，`/api/shop/*`（网页版自己的车间页用）；
- `routers/shop_bridge.py`：本机的手机服务端，`/api/bridge/shop/*`（只认本机直连 + 这个人的 gls1）。
门只管认人、过岗位那一道；这里只做三件事：认出他在车间里是谁（`shop_hub.viewer`）、调 bll、把结果变成 HTTP。

**这一层零判据**：谁看得见、谁能写哪一层、一条标注合不合格、流程卡在哪一行，全在 `bll/shop/`
（`access.py` / `service.py` / `marks.py` / `find.py`）。排单的那几样（下发、撤回、调先后、车间名单、指定图纸）只在电脑版，这里不开。

怎么变成 HTTP
----
- 车间用不了（外协、岗位没有这一页…，`Viewer.ok` 为假）→ 403，带 bll 给的那一句；
- 没有这张单、或它没分到他 → 404，一律 `text.NO_SHEET`（不说有没有这张单）；
- 车间那四张表用不了（没建、没授权、库断了，`store.ShopUnavailable`）→ 503，带那一句；
  只有 `me` 例外：表没建时照 `service.me` 交回 `{"enabled": false, "ready": false, "why": …}`（200）；
- 提交标注：请求体不是 `{"ops": [...]}` → 400，比 `MARKS_BODY_MAX` 大 → 413；别的恒 200、逐条给结果；
- 页图：不在他看得见的这一版清单里 → 404，云上取不回来 → 502 带那一句。发出去带一年的缓存头与 ETag（页图按内容的 sha 取，永不变）。

取增量不能每次连库（`shop_hub.py` 文件头）：`follow` 先照版本板判——他看得见（`access.can_follow`）、板上这张单的序号不比他手上的大、
状态与版本也和他手上的一样，就不连库直接答「没变化」；别的情形才开连接走 `service.follow`。
答全了的那一次 `service.follow` 把 `next` 抬到这张单现在的序号：序号会留空档，不抬的话他手上的游标永远追不上，回回都连库。

连库只走本模块的 `open_conn`（测试拿它数连了几次）。零 Qt。
"""

from __future__ import annotations

import functools
import json
import os
import time
from contextlib import ExitStack

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse

from bll.shop import access, find as shop_find, manifest as mf, marks, pages, service, store, text
from web.server import shop_hub
from web.server.db import bad_request, forbidden, not_found, open_conn
from web.server.deps import WebUser

#: 一次提交的请求体最多多大（字节）。量级照 `shop.yaml` 的缺省：一次 `marks.max_batch`（100）条 × 一条 `marks.max_bytes`（32 KiB）
#: ≈ 3.1 MiB，外加 JSON 的壳；再大的不读完就拒（413）。一次几条、一条多大的细判据在 `bll/shop/marks.py`
MARKS_BODY_MAX = 4 * 1024 * 1024
BAD_BODY = "交来的标注格式不对。"
BODY_TOO_BIG = "一次交来的标注太大了。"
#: 页图按内容的 sha 取、永不变：浏览器与 App 留一年、不再问
PAGE_CACHE = "private, max-age=31536000, immutable"


def _guarded(fn):
    """车间那四张表用不了（没建、没授权、库断了）→ 503，带 bll 给的那一句。"""

    @functools.wraps(fn)
    def run(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except store.ShopUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    return run


def _usable(v):
    """车间用不了（外协、岗位没有这一页、没登录）→ 403，带那一句。"""
    if not v.ok:
        raise forbidden(v.why or text.NO_FEATURE)
    return v


def _who(conn, user: WebUser, *, fresh: bool = False):
    return _usable(shop_hub.viewer(conn, user.ctx, fresh=fresh))


@_guarded
def me(user: WebUser) -> dict:
    """他在车间里是谁（顺手自登记进车间名单）、轮询多久一次、笔有哪几档。恒现算，记着的那一份跟着换。"""
    with open_conn() as conn:
        out = service.me(conn, user.ctx.identity, hello=True)
        if out.get("ready") and out.get("enabled"):
            shop_hub.viewer(conn, user.ctx, fresh=True)
    if out.get("ready") and not out.get("enabled"):
        raise forbidden(str(out.get("why") or text.NO_FEATURE))
    return out


@_guarded
def list_sheets(user: WebUser, segment: str = "") -> dict:
    """他看得见的任务单，照先后。"""
    with open_conn() as conn:
        items = service.list_sheets(conn, _who(conn, user), segment=str(segment or ""))
    return {"items": items, "total": len(items)}


@_guarded
def open_sheet(user: WebUser, sheet_id: int) -> dict:
    """打开一张：这一版的清单、有哪几层、他能写哪几层、现在的状态。"""
    with open_conn() as conn:
        out = service.open_sheet(conn, _who(conn, user), sheet_id)
    if out is None:
        raise not_found(text.NO_SHEET)
    return out


def _used(path) -> None:
    """记一下这张页图刚用过：缓存照最久没用的清，挂成不记访问时间的盘上也作数，刚要发出去的这一张也不会被这一趟清掉。"""
    try:
        os.utime(path, (time.time(), os.stat(path).st_mtime))
    except OSError:
        pass


@_guarded
def page(user: WebUser, sheet_id: int, sha: str) -> FileResponse:
    """这张单的一张页图（PNG）。只给他看得见的这一版清单里的；本机没有就从云上取回来。"""
    sha = str(sha or "")
    if not pages.valid_sha(sha):
        raise not_found(pages.NOT_HERE)
    with open_conn() as conn:
        v = _who(conn, user)
        path, said = service.page_path(conn, v, sheet_id, sha)
        # 没拿到：是清单里没有（404），还是清单里有、云上取不回来（502）——bll 两种说的是同一句，这里照清单分一下
        listed = path is None and said != text.NO_SHEET and sha in mf.shas(store.manifest_of(conn, sheet_id),
                                                                           planner=v.planner)
    if path is None:
        raise HTTPException(status_code=502 if listed else 404, detail=said or pages.NOT_HERE)
    _used(path)
    shop_hub.prune_pages()
    return FileResponse(str(path), media_type="image/png",
                        headers={"Cache-Control": PAGE_CACHE, "ETag": f'"{sha}"', "X-Content-Type-Options": "nosniff"})


def _unchanged(row, after: int, rev, state: str) -> bool:
    """板上这张单和他手上的比，有没有新东西：序号不比他的大；他带了版本 / 状态的，也要一样。"""
    if row.mark_seq > after:
        return False
    if rev is not None and int(rev) != row.cur_rev:
        return False
    return not state or str(state) == row.state


@_guarded
def follow(user: WebUser, sheet_id: int, *, after: int = 0, rev=None, state: str = "") -> dict:
    """开着一张单时隔几秒问一次：它现在的状态，外加序号大于 `after` 的标注。没变化时不连库（见文件头）。"""
    after = max(int(after or 0), 0)
    with ExitStack() as stack:
        conn = None
        v = shop_hub.known_viewer(user.ctx)
        fresh, row = shop_hub.peek(sheet_id)
        if v is None or not fresh:
            with shop_hub.LOADING:                         # 排队：十个请求同时碰上旧板，只有头一个连库重读
                v = shop_hub.known_viewer(user.ctx)
                fresh, row = shop_hub.peek(sheet_id)
                if v is None or not fresh:
                    conn = stack.enter_context(open_conn())
                    v = shop_hub.viewer(conn, user.ctx)
                    row = shop_hub.row_of(conn, sheet_id)
        _usable(v)
        if row is not None and access.can_follow(v, row) and _unchanged(row, after, rev, state):
            return {"head": marks.head_of(row), "marks": [], "next": after, "more": False}
        if conn is None:
            conn = stack.enter_context(open_conn())
        out = service.follow(conn, v, sheet_id, after)
        if out is None:
            raise not_found(text.NO_SHEET)
        shop_hub.note_head(out["head"])                    # 刚从库里读到的：板别比交给他的这一份还旧
        return out                                         # 答全了的那一次，`service.follow` 已经把 next 抬到这张单现在的序号


async def marks_body(request: Request) -> dict:
    """提交标注的请求体：`{"ops": [...], "device": "…"}`。太大不读完就拒（413）；不是这个形状 400。"""
    declared = str(request.headers.get("content-length") or "")
    if declared.isdigit() and int(declared) > MARKS_BODY_MAX:
        raise HTTPException(status_code=413, detail=BODY_TOO_BIG)
    chunks: list = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MARKS_BODY_MAX:
            raise HTTPException(status_code=413, detail=BODY_TOO_BIG)
        chunks.append(chunk)
    try:
        body = json.loads(b"".join(chunks) or b"null")
    except ValueError as exc:
        raise bad_request(BAD_BODY) from exc
    if not isinstance(body, dict) or not isinstance(body.get("ops"), list):
        raise bad_request(BAD_BODY)
    return body


@_guarded
def append(user: WebUser, sheet_id: int, body: dict) -> dict:
    """把一批勾与笔迹记进这张单：逐条给结果（ok / dup / noop / rejected + 原因）。他是谁恒现算（这一条是写）。"""
    with open_conn() as conn:
        got = marks.append(conn, _who(conn, user, fresh=True), sheet_id, body["ops"],
                           device=str(body.get("device") or ""))
    if not got.found:
        raise not_found(text.NO_SHEET)
    shop_hub.note_head(got.head)
    return {"results": got.results, "head": got.head}


@_guarded
def find(user: WebUser, query: str) -> dict:
    """按订单号、任务单号、流程卡号找任务单与那一行（只在他看得见的里面找）。找没找到看 `ok`。"""
    with open_conn() as conn:
        return shop_find.find(conn, _who(conn, user), str(query or "")).to_dict()
