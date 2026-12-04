"""车间草稿本：浏览器会话门，`/api/shop/*`（2026-12-02）。

网页版自己的车间页用的那几条（这一期还没有页面，接口先在）。和手机桥（`routers/shop_bridge.py`，`/api/bridge/shop/*`）
是同一份处理函数 `web/server/shop_api.py`、同一份回应形状，只是门不一样。

门：会话 cookie 认人（`deps.current_user`，改数据的请求查 `X-CSRF-Token`）；整个 router 挂岗位那道门
（`require_feature("shop")`，用不了 403「这个岗位用不了「车间」。」）；提交标注另挂 `deps.WRITABLE`（外协人员 403——
外协本来就进不了车间，`bll/shop/access.viewer` 也会拦，这是第二道）。

| 方法与路径 | 回应 |
|---|---|
| `GET /api/shop/me` | 他在车间里是谁（`service.me`；顺手自登记进车间名单）；表没建时 `{"enabled": false, "ready": false, "why"}` |
| `GET /api/shop/sheets?segment=` | `{"items": [...], "total": n}` |
| `GET /api/shop/sheets/{sid}` | `{"sheet", "manifest", "layers", "writable", "head"}` |
| `GET /api/shop/sheets/{sid}/page/{sha}` | 页图 PNG（长缓存、ETag = sha） |
| `GET /api/shop/sheets/{sid}/marks?after=&rev=&state=` | `{"head", "marks", "next", "more"}` |
| `POST /api/shop/sheets/{sid}/marks` `{"ops": [...], "device": "…"}` | `{"results": [...], "head": {...}}` |
| `GET /api/shop/find?q=` | `{"ok", "said", "sheet_id", "task_no", "row_key", "page"}` |

错误码与「取增量不连库」见 `shop_api.py` 文件头。排单的那几样只在电脑版，这里不开。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse

from bll.shop.access import FEATURE_PAGE
from web.server import shop_api
from web.server.deps import WRITABLE, WebUser, current_user
from web.server.features import require_feature

router = APIRouter(dependencies=[Depends(require_feature(FEATURE_PAGE))])


@router.get("/shop/me")
def shop_me(user: WebUser = Depends(current_user)) -> dict:
    return shop_api.me(user)


@router.get("/shop/sheets")
def shop_sheets(segment: str = "", user: WebUser = Depends(current_user)) -> dict:
    return shop_api.list_sheets(user, segment)


@router.get("/shop/sheets/{sid}")
def shop_sheet(sid: int, user: WebUser = Depends(current_user)) -> dict:
    return shop_api.open_sheet(user, sid)


@router.get("/shop/sheets/{sid}/page/{sha}")
def shop_page(sid: int, sha: str, user: WebUser = Depends(current_user)) -> FileResponse:
    return shop_api.page(user, sid, sha)


@router.get("/shop/sheets/{sid}/marks")
def shop_follow(sid: int, after: int = 0, rev: int | None = None, state: str = "",
                user: WebUser = Depends(current_user)) -> dict:
    return shop_api.follow(user, sid, after=after, rev=rev, state=state)


@router.post("/shop/sheets/{sid}/marks", dependencies=WRITABLE)
def shop_append(sid: int, user: WebUser = Depends(current_user),
                body: dict = Depends(shop_api.marks_body)) -> dict:
    # 先认人、后读请求体（依赖照参数的先后解）：没过门的请求一个字节都不读
    return shop_api.append(user, sid, body)


@router.get("/shop/find")
def shop_find(q: str = "", user: WebUser = Depends(current_user)) -> dict:
    return shop_api.find(user, q)
