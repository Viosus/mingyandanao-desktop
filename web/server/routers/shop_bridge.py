"""车间草稿本：本机的手机服务端调的那几条，`/api/bridge/shop/*`（2026-12-02）。

工人在平板上的手机 App 里看任务单页图、打勾、手写；App → 手机服务端（销售仓）→ 这里。手机服务端不连公司库里车间那四张表、
不渲染任何东西，读写与判据全交给这个进程（跑的是本仓 HEAD 的 `bll/shop/`），它只转发 JSON 与页图。

**门：只给本机的手机服务端，绝不对外**——同 `routers/mobile_bridge.py`（`bridge_user`）：只认本机直连（回环地址、请求里没有反代加的头）、
认人靠 `X-Brain-Gls1`（这个人的 gls1，用本厂密钥验、公司对得上），姓名在 `X-Brain-Name`；没有会话 cookie、没有 CSRF；
`web.yaml` 的 `bridge.enabled` 关着一律 404；外协人员 403。另挂岗位那道门：用不了「车间」（`shop`）403。
nginx 对外封住 `/brain/api/bridge/`，进程这边只认直连是第二道。

和浏览器会话门（`routers/shop.py`，`/api/shop/*`）是同一份处理函数 `web/server/shop_api.py`、同一份回应形状：

| 方法与路径 | 回应 |
|---|---|
| `GET /api/bridge/shop/me` | 他在车间里是谁（顺手自登记进车间名单）；表没建时 `{"enabled": false, "ready": false, "why"}` |
| `GET /api/bridge/shop/sheets?segment=` | `{"items": [...], "total": n}` |
| `GET /api/bridge/shop/sheets/{sid}` | `{"sheet", "manifest", "layers", "writable", "head"}` |
| `GET /api/bridge/shop/sheets/{sid}/page/{sha}` | 页图 PNG（长缓存、ETag = sha） |
| `GET /api/bridge/shop/sheets/{sid}/marks?after=&rev=&state=` | `{"head", "marks", "next", "more"}` |
| `POST /api/bridge/shop/sheets/{sid}/marks` `{"ops": [...], "device": "…"}` | `{"results": [...], "head": {...}}` |
| `GET /api/bridge/shop/find?q=` | `{"ok", "said", "sheet_id", "task_no", "row_key", "page"}` |

这一版网页版有没有车间，手机服务端看 `GET /api/bridge/hello` 的 `features` 里有没有 `shop`（`mobile_bridge.BRIDGE_FEATURES`）。
错误码与「取增量不连库」见 `shop_api.py` 文件头。排单的那几样只在电脑版，这里不开。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse

from bll.shop.access import FEATURE_PAGE
from web.server import shop_api
from web.server.deps import WebUser
from web.server.routers.mobile_bridge import bridge_user


def _shop_user(user: WebUser = Depends(bridge_user)) -> WebUser:
    """岗位用不了「车间」的人：一律 403（同浏览器那一套门）。"""
    from web.server.features import check

    check(FEATURE_PAGE, user.ctx.identity)
    return user


router = APIRouter()


@router.get("/bridge/shop/me")
def bridge_shop_me(user: WebUser = Depends(_shop_user)) -> dict:
    return shop_api.me(user)


@router.get("/bridge/shop/sheets")
def bridge_shop_sheets(segment: str = "", user: WebUser = Depends(_shop_user)) -> dict:
    return shop_api.list_sheets(user, segment)


@router.get("/bridge/shop/sheets/{sid}")
def bridge_shop_sheet(sid: int, user: WebUser = Depends(_shop_user)) -> dict:
    return shop_api.open_sheet(user, sid)


@router.get("/bridge/shop/sheets/{sid}/page/{sha}")
def bridge_shop_page(sid: int, sha: str, user: WebUser = Depends(_shop_user)) -> FileResponse:
    return shop_api.page(user, sid, sha)


@router.get("/bridge/shop/sheets/{sid}/marks")
def bridge_shop_follow(sid: int, after: int = 0, rev: int | None = None, state: str = "",
                       user: WebUser = Depends(_shop_user)) -> dict:
    return shop_api.follow(user, sid, after=after, rev=rev, state=state)


@router.post("/bridge/shop/sheets/{sid}/marks")
def bridge_shop_append(sid: int, user: WebUser = Depends(_shop_user),
                       body: dict = Depends(shop_api.marks_body)) -> dict:
    # 先认人、后读请求体（依赖照参数的先后解）：没过门的请求一个字节都不读
    return shop_api.append(user, sid, body)


@router.get("/bridge/shop/find")
def bridge_shop_find(q: str = "", user: WebUser = Depends(_shop_user)) -> dict:
    return shop_api.find(user, q)
