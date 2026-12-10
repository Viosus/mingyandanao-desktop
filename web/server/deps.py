"""网页版每个请求「这一次是谁」（2026-10-26 网页版第 0 期）。

`current_user` 是所有要登录的接口的依赖：
1. 按会话 cookie 取会话（`web/server/sessions.py`），没有或过期 → 401「没有登录」；
2. 每次都用本厂 `cloud_secret` 重验一遍会话里的 gls1（同电脑版 `current_identity` 每次现算）；超过 `refresh_minutes`
   或令牌过期了就向账号服务换一张（管理员改了权限、停了账号，最迟这么久生效）。账号服务说会话不认了 → 删会话、401；
   只是连不上 → 照旧用手上那张（还没过期的话），5 分钟后再试；
3. 改数据的请求（POST / PUT / PATCH / DELETE）要带 `X-CSRF-Token`，与会话里那一份对得上；
4. 把 `bll.context.RequestContext` 绑到这一次请求上（`set_for_task`）——bll 里身份、更改记录、按人存的文件自然按这个人。

为什么是 async 依赖：它在这一次请求自己的 asyncio 任务里跑，设的 ContextVar 只属于这个任务；同步接口由 Starlette
放进线程池跑时会把这一份 context 带过去（anyio 的 `to_thread.run_sync` 复制 context）。会话表的读写是同步的 sqlite，
挪进线程池（`run_in_threadpool`），不卡事件循环。`tests/test_web_server.py` 钉着「同步接口里看得到这个人、
没登录的请求看不到上一个人」。
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from bll import context
from web.server import glassauth

NOT_LOGGED_IN = "没有登录。"
CSRF_BAD = "这次请求没有带上会话校验。"
UNSAFE = frozenset({"POST", "PUT", "PATCH", "DELETE"})
#: 换令牌没连上账号服务时，过多久再试（秒）
REFRESH_RETRY_S = 300


@dataclass(frozen=True)
class WebUser:
    ctx: context.RequestContext
    csrf: str
    sid_hash: str

    @property
    def key(self) -> str:
        """任务归属用：公司|账号。"""
        return f"{self.ctx.server_id}|{self.ctx.username}"


def _unauthorized(detail: str = NOT_LOGGED_IN) -> HTTPException:
    return HTTPException(status_code=401, detail=detail)


def resolve(state, sid: str) -> WebUser:
    """同步那一半（在线程池里跑）：取会话、验令牌、该换就换。拒绝时抛 HTTPException(401)。"""
    store = state.sessions
    row = store.get(sid)
    if row is None:
        raise _unauthorized()
    if row.server_id != state.company:
        store.delete(row.sid_hash)
        raise _unauthorized()
    ident = glassauth.identity_from(row.gls1, state.auth_cfg, state.company)
    now = time.time()
    if ident is None or now - row.refreshed_at > state.refresh_s:
        try:
            grant = state.glass.refresh(row.session_token)
        except glassauth.AuthFailed as exc:
            if exc.expired:
                store.delete(row.sid_hash)
                raise _unauthorized(glassauth.EXPIRED) from exc
            store.mark_refreshed(row.sid_hash, now - state.refresh_s + REFRESH_RETRY_S)
            if ident is None:
                raise _unauthorized(glassauth.EXPIRED) from exc
        else:
            if grant.identity.username != row.username:
                store.delete(row.sid_hash)
                raise _unauthorized()
            store.update_token(row.sid_hash, gls1=grant.gls1,
                               display_name=grant.display_name or row.display_name,
                               password_initial=grant.password_initial)
            ident = grant.identity
            row.gls1 = grant.gls1
            row.display_name = grant.display_name or row.display_name
            row.password_initial = grant.password_initial
    ctx = context.RequestContext(identity=ident, session_token=row.session_token, gls1=row.gls1,
                                 display_name=row.display_name, actor=f"{ident.username}@网页",
                                 password_initial=bool(row.password_initial))
    try:
        context.make_user_dir(ctx)
    except OSError:
        pass   # 数据盘根不在是装机错，启动时就拦了；这里建不出目录只影响按人存的那几样，各自会说
    return WebUser(ctx=ctx, csrf=row.csrf, sid_hash=row.sid_hash)


async def current_user(request: Request) -> WebUser:
    state = request.app.state.brain
    sid = request.cookies.get(state.cookie_name) or ""
    user = await run_in_threadpool(resolve, state, sid)
    if request.method in UNSAFE:
        sent = request.headers.get("x-csrf-token") or ""
        if not sent or not secrets.compare_digest(sent, user.csrf):
            raise HTTPException(status_code=403, detail=CSRF_BAD)
    context.set_for_task(user.ctx)
    return user


def require_writable(user: WebUser = Depends(current_user)) -> None:
    """改公司库的接口挂它（2026-11-04 安全评估 B2）：外协人员只能看，一律 403。

    bll 里新建订单、导入、删除那几处本来就调 `limits.ensure_can_write`，可存 Excel、改单据类型、归单、补答、
    存表单这些没调——管理员给外协岗位多勾一个子功能，外协就能在网页上把云端那份改掉。判据只在 `limits.read_only`。
    """
    from bll.auth import limits

    if limits.read_only(user.ctx.identity):
        raise HTTPException(status_code=403, detail=limits.READ_ONLY_SAID + "。")


WRITABLE = [Depends(require_writable)]


async def no_user(request: Request) -> None:
    """不要登录的接口（登录、健康检查）也显式清一遍上下文：这一次请求一定不是任何人。"""
    context.set_for_task(None)
