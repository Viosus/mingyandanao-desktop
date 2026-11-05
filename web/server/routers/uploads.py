"""浏览器交文件（2026-10-26 网页版第 2 期）：先落进这个人自己的暂存目录、回一个号，真干活的接口再收号。

判据都在 `web/server/staging.py`（原名、暂存目录、什么时候删）；这里只是两个口子：
- `POST api/uploads?name=…[&pasted=1]`：请求体就是那份文件（浏览器那一侧用 XMLHttpRequest 发，好拿到上传进度）；
- `DELETE api/uploads/{token}`：框里拿掉一份还没用的。
大小上限 `uploads.max_mb`（nginx 那边也要放到这么大），没人用的过 `uploads.keep_hours` 小时扫掉。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from web.server import staging
from web.server.db import bad_request
from web.server.deps import WebUser, current_user

router = APIRouter()

#: 拖进来的一个文件夹里最多收几份（同核对页、整理页那两条：框里能放几份的五倍）
FOLDER_MAX = 60 * 5


class FolderEntry(BaseModel):
    token: str
    rel: str = ""


class FolderBody(BaseModel):
    folder: str = ""
    entries: list[FolderEntry] = Field(default_factory=list)


def _limits(request: Request) -> tuple[int, float]:
    conf = request.app.state.brain.settings["uploads"]
    return int(conf["max_mb"]) * 1024 * 1024, float(conf["keep_hours"]) * 3600


@router.post("/uploads")
async def upload(request: Request, name: str = Query(""), pasted: bool = Query(False),
                 user: WebUser = Depends(current_user)) -> dict:
    max_bytes, keep_s = _limits(request)
    return await staging.receive(request, user, name=name, pasted=pasted, max_bytes=max_bytes, keep_s=keep_s)


@router.post("/uploads/folder")
def folder(body: FolderBody, user: WebUser = Depends(current_user)) -> dict:
    """拖进文件框的一个文件夹（报价页「要报价的文件」等，2026-11-05）：哪几份算单据照电脑版那一套口径挑
    （`staging.keep_folder`，核对页、整理页那两条走同一份），不收的当场从暂存里删掉。"""
    if len(body.entries) > FOLDER_MAX:
        raise bad_request("一次放进来的文件太多了，没有收。")
    return staging.keep_folder(user, body.folder, body.entries)


@router.delete("/uploads/{token}")
def drop(token: str, user: WebUser = Depends(current_user)) -> dict:
    staging.drop(user, token)
    return {"ok": True}
