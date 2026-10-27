"""浏览器交文件（2026-10-26 网页版第 2 期）：先落进这个人自己的暂存目录、回一个号，真干活的接口再收号。

判据都在 `web/server/staging.py`（原名、暂存目录、什么时候删）；这里只是两个口子：
- `POST api/uploads?name=…[&pasted=1]`：请求体就是那份文件（浏览器那一侧用 XMLHttpRequest 发，好拿到上传进度）；
- `DELETE api/uploads/{token}`：框里拿掉一份还没用的。
大小上限 `uploads.max_mb`（nginx 那边也要放到这么大），没人用的过 `uploads.keep_hours` 小时扫掉。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from web.server import staging
from web.server.deps import WebUser, current_user

router = APIRouter()


def _limits(request: Request) -> tuple[int, float]:
    conf = request.app.state.brain.settings["uploads"]
    return int(conf["max_mb"]) * 1024 * 1024, float(conf["keep_hours"]) * 3600


@router.post("/uploads")
async def upload(request: Request, name: str = Query(""), pasted: bool = Query(False),
                 user: WebUser = Depends(current_user)) -> dict:
    max_bytes, keep_s = _limits(request)
    return await staging.receive(request, user, name=name, pasted=pasted, max_bytes=max_bytes, keep_s=keep_s)


@router.delete("/uploads/{token}")
def drop(token: str, user: WebUser = Depends(current_user)) -> dict:
    staging.drop(user, token)
    return {"ok": True}
