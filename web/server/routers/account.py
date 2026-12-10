"""账号与外观（2026-10-26 网页版第 0 期）：登录、登出、我是谁、换令牌、外观偏好。

对应电脑版设置页「账号与权限」「外观」两组与侧栏头像块（手册十二）。给人看的话只说结果与原因（铁律 12）。
- 登录要带 `X-Requested-With: brain-web`：别的网站上的表单发不出这个头，挡掉跨站伪造的登录；
- 登录成功：账号服务回的 gls1 验过签、公司对得上，建会话、发 HttpOnly cookie（路径 = 挂的前缀 `/brain`，cookie 名带公司，两家厂不串）；
- 只有一个网址、按账号进各自的库（2026-11-08，`web/server/peers.py`）：登录先不点名公司，账号该进的是本家就在这里建会话，
  是另一家就把账号服务的会话令牌交给那一家的进程（`/api/internal/adopt`，只认本机直连）、由它验签建会话；
  能进几家网页版的号先交回 `choose` 让人挑一家；之后的请求 nginx 按 cookie `brain_company` 送到那一家；
- 外观偏好按人存（`<data_root>/web/users/<人>/prefs.json`），主题两种、字号四档、字体（2026-11-05）同电脑版设置页。
- 改密码与初始密码（2026-11-26，`bll/auth/password.py`，电脑版设置页同一份字）：账号服务登录 / profile 响应顶层
  `password_initial: true`（只在是的时候才有）记在会话行上；「账号与权限」那几行多一行「密码」，`/api/me` 交
  `password_initial` 与那一句（浏览器登录那一下在底栏说一次）；`POST /api/account/password` 改自己的密码，
  改成了清掉会话行上那一位（`bll` 里那一句清凭证对网页版是空操作）。
"""

from __future__ import annotations

import os
from dataclasses import replace

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from bll import context
from web.server import glassauth, peers
from web.server.db import bad_request
from web.server import prefs as prefs_file
from web.server.deps import WebUser, current_user, no_user
from web.server.ratelimit import TOO_MANY
from web.server.settings import FONT_SCALES, THEMES

router = APIRouter()

LOGIN_HEADER = ("x-requested-with", "brain-web")
LOGIN_HEADER_MISSING = "这次登录请求不是从网页版发出的。"
PREFS_DEFAULT = {"theme": "light", "font_scale": 1.0, "font_family": ""}
#: 外观：字体（2026-11-05 对齐电脑版设置页「字体」那一格，`activity/settings_activity` 里那份下拉；
#: `tests/test_web_parity_chat_shell.py` 钉着两份相同）。空串 = 跟随系统；选的是看网页那台电脑上装着的字体
FONT_FAMILIES = (("跟随系统", ""), ("Microsoft YaHei", "Microsoft YaHei"), ("微软雅黑", "微软雅黑"),
                 ("PingFang SC", "PingFang SC"), ("SimHei", "SimHei"), ("Noto Sans CJK SC", "Noto Sans CJK SC"))


class LoginBody(BaseModel):
    username: str = ""
    password: str = ""
    #: 能进几家网页版的号挑过的那一家（`choose` 里的公司标识）；空 = 还没挑，按账号认
    company: str = ""


class AdoptBody(BaseModel):
    session_token: str = ""


class PasswordBody(BaseModel):
    old_password: str = ""
    new_password: str = ""
    again: str = ""


#: 只有一个网址之后（2026-11-08）登录那一下的几种没成
NO_WEB = "你的账号所属的公司还没开通网页版。"
UNKNOWN_COMPANY = "没有这家公司的网页版。"
PEER_DOWN = "连不上这家公司的网页版。"
#: 浏览器已经带着去那一家的 cookie、请求却还落在本家：nginx 那份 map 里没有那一家（`web/deploy/nginx_brain_web_map.conf`）
NOT_ROUTED = "网页版还没接上这家公司。"
NOT_LOCAL = "这一条只给本机的网页版进程用。"


class PrefsBody(BaseModel):
    theme: str | None = None
    font_scale: float | None = None
    font_family: str | None = None


def _cookie_path(request: Request) -> str:
    return (request.scope.get("root_path") or "").rstrip("/") or "/"


def account_rows(ident) -> list[list[str]]:
    """设置页「账号与权限」那几行，措辞照电脑版 `settings_activity._account_rows`（网页版没有单机模式、不摆账号服务地址）。"""
    from bll.auth import caps, limits, service
    from bll.auth.tokens import membership_label

    name = service.shown_name(ident) or ident.username
    rows = [["运行模式", "已登录（云端账号）"],
            ["当前身份", f"{name}（{membership_label(ident.membership)}）"]]
    if ident.username and name != ident.username:
        rows.append(["登录账号", ident.username])
    rows.append(["单价与金额", "可查看" if service.can_see_price() else "不可查看（需专业及以上权限）"])
    rows.append(["维护权限", "、".join(caps.CAP_LABELS[c] for c in caps.granted(ident)) or "只能提议"])
    # 现在的密码是统一的初始密码（2026-11-26，同电脑版 `_account_rows`）：只在是的时候摆
    from bll.auth import password

    if service.password_initial():
        rows.append([password.INITIAL_ROW, password.INITIAL_SAID])
    held = limits.held(ident)
    if held:
        rows.append(["限制", "、".join(limits.LIMIT_LABELS.get(k, k) for k in held)])
    rows.append(["所属公司", ident.server_id])
    return rows


def password_texts() -> dict:
    """「修改密码」那一扇上的字与那一句（2026-11-26，电脑版 ui/widgets/change_password_dialog.py 同一份 `bll/auth/password` 常量）。"""
    from bll.auth import password

    return {"title": password.TITLE, "submit": password.SUBMIT, "busy": password.CHANGING,
            "fields": [{"key": k, "label": zh} for k, zh in password.FIELDS], "initial_said": password.INITIAL_SAID}


def me_payload(user: WebUser) -> dict:
    """「我是谁」：身份、看价、管理员、能力、限制。在绑了上下文的线程里调（看价等判据走 bll）。"""
    from bll.auth import caps, limits, service
    from bll.auth.tokens import membership_label

    ident = user.ctx.identity
    return {
        "rows": account_rows(ident),
        # 现在的密码是统一的初始密码（2026-11-26）：浏览器登录那一下照它在底栏说一次；「修改密码」那一扇的字
        "password_initial": service.password_initial(),
        "password": password_texts(),
        "username": ident.username,
        "name": service.shown_name(ident) or ident.username,
        "membership": ident.membership,
        "membership_label": membership_label(ident.membership),
        "company": ident.server_id,
        "caps": [c for c in caps.CAPS if caps.has(c, ident)],
        "cap_labels": {c: caps.CAP_LABELS.get(c, c) for c in caps.CAPS},
        "limits": list(ident.limits),
        "limit_labels": [limits.LIMIT_LABELS.get(x, x) for x in ident.limits],
        "can_see_price": service.can_see_price(),
        "can_admin": service.can_admin(),
        "avatar": _has_avatar(),
        "csrf": user.csrf,
    }


def _has_avatar() -> bool:
    from bll import avatar

    try:
        return avatar.has(avatar.current_key())
    except Exception:  # noqa: BLE001 - 读不出就当没换过
        return False


def _client_ip(request: Request) -> str:
    """浏览器的地址。服务只听 127.0.0.1、前面是 nginx：直连的是本机时取 `X-Forwarded-For` 的**最后一段**
    （nginx 的 `$proxy_add_x_forwarded_for` 加在末尾；前面几段浏览器自己能写）。2026-11-04 安全评估：
    原先一律取 `request.client.host`，经 nginx 进来的全是 127.0.0.1；账号服务按地址锁登录之后，这个地址还要转交给它。"""
    import ipaddress

    host = request.client.host if request.client else ""
    try:
        local = ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = False
    if not local:
        return host
    forwarded = str(request.headers.get("x-forwarded-for") or "").split(",")[-1].strip()
    return forwarded or host


def _open_session(state, grant) -> tuple[str, WebUser]:
    """在本家建会话（同步，在线程池里跑），交回 (浏览器拿的随机串, 这个人)。"""
    sid, row = state.sessions.create(username=grant.identity.username, server_id=state.company,
                                     gls1=grant.gls1, session_token=grant.session_token,
                                     display_name=grant.display_name, password_initial=grant.password_initial)
    ctx = context.RequestContext(identity=grant.identity, session_token=grant.session_token, gls1=grant.gls1,
                                 display_name=grant.display_name, actor=f"{grant.identity.username}@网页",
                                 password_initial=grant.password_initial)
    return sid, WebUser(ctx=ctx, csrf=row.csrf, sid_hash=row.sid_hash)


def _payload_for(user: WebUser) -> dict:
    """「我是谁」那一份（同步）：在这个人的上下文里算（看价等判据走 bll），顺手建好他的目录。"""
    with context.bind(user.ctx):
        try:
            context.make_user_dir(user.ctx)
        except OSError:
            pass
        return me_payload(user)


def _set_cookies(request: Request, response: Response, state, *, name: str, sid: str, max_age: int,
                 company: str) -> None:
    """会话 cookie（名字带公司）+ 去哪一家的 cookie（nginx 按它挑进程），路径都是挂的前缀。"""
    path = _cookie_path(request)
    for key, value in ((name, sid), (peers.ROUTE_COOKIE, company)):
        response.set_cookie(key, value, httponly=True, samesite="lax", secure=state.secure_cookie,
                            path=path, max_age=max_age)


def _route(state, body: LoginBody, addr: str, routed: str):
    """登录要落到哪一家（同步，在线程池里跑）。交回三种之一：
    `("choose", [(公司, 名字)…])` 能进几家网页版、要人挑；`("here", Grant)` 就是本家；`("peer", 公司, 端口, 会话令牌)`。
    没成抛 `AuthFailed`；这一趟在账号服务那边开出来的会话，没用上的都登出。"""
    glass = state.glass
    known = {state.company: 0, **state.peers}
    want = str(body.company or "").strip()
    if want and want not in known:
        raise glassauth.AuthFailed(UNKNOWN_COMPANY)
    raw = glass.login_raw(body.username, body.password, addr, server_id=want or None)
    try:
        if want:
            target = want
        else:
            listed = glass.companies(raw.session_token)
            if listed is None:        # 老账号服务、没问成：只认令牌里那一家
                listed = [(raw.company, raw.company)] if raw.company else []
            webs = [(sid, name) for sid, name in listed if sid in known]
            webs.sort(key=lambda item: item[0] != raw.company)   # 默认那家排第一
            if len(webs) > 1:
                glass.logout(raw.session_token)
                return ("choose", webs)
            if not webs:
                raise glassauth.AuthFailed(NO_WEB if raw.gls1 or listed else glassauth.NOT_OPENED)
            target = webs[0][0]
            if raw.company != target:   # 默认那家没开网页版、另一家开了：点名那一家再登一次
                glass.logout(raw.session_token)
                raw = glass.login_raw(body.username, body.password, addr, server_id=target)
        if not raw.gls1:
            raise glassauth.AuthFailed(glassauth.NOT_OPENED)
        if raw.company != target:       # 账号服务没照点名的那家签（老版本、配错了）
            raise glassauth.AuthFailed(glassauth.OTHER_COMPANY)
        if target == state.company:
            return ("here", glass.grant_from(raw))
        if routed == target:
            raise glassauth.AuthFailed(NOT_ROUTED)
        return ("peer", target, known[target], raw.session_token)
    except glassauth.AuthFailed:
        glass.logout(raw.session_token)
        raise


@router.post("/login", dependencies=[Depends(no_user)])
async def login(body: LoginBody, request: Request, response: Response) -> dict:
    state = request.app.state.brain
    if request.headers.get(LOGIN_HEADER[0], "").lower() != LOGIN_HEADER[1]:
        raise HTTPException(status_code=400, detail=LOGIN_HEADER_MISSING)
    addr = _client_ip(request)
    if not state.limiter.allow(addr, body.username):
        raise HTTPException(status_code=429, detail=TOO_MANY)
    routed = str(request.cookies.get(peers.ROUTE_COOKIE) or "")
    try:
        found = await run_in_threadpool(_route, state, body, addr, routed)
    except glassauth.AuthFailed as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    state.limiter.clear(addr, body.username)
    if found[0] == "choose":
        return {"choose": [{"company": sid, "name": name} for sid, name in found[1]]}
    if found[0] == "peer":
        _kind, target, port, token = found
        try:
            got = await run_in_threadpool(peers.adopt_at, port, token, timeout_s=state.glass.timeout_s,
                                          transport=state.peer_transport)
        except glassauth.AuthFailed as exc:
            await run_in_threadpool(state.glass.logout, token)
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        except peers.PeerDown as exc:
            await run_in_threadpool(state.glass.logout, token)
            raise HTTPException(status_code=503, detail=PEER_DOWN) from exc
        _set_cookies(request, response, state, name=got["cookie"], sid=got["sid"], max_age=got["max_age"],
                     company=target)
        return got["me"]
    sid, user = await run_in_threadpool(_open_session, state, found[1])
    _set_cookies(request, response, state, name=state.cookie_name, sid=sid, max_age=state.max_age_s,
                 company=state.company)
    context.set_for_task(user.ctx)
    return await run_in_threadpool(_payload_for, user)


@router.post("/internal/adopt", dependencies=[Depends(no_user)])
async def adopt(body: AdoptBody, request: Request) -> dict:
    """另一家的进程替这个人登录完、把账号服务的会话令牌交过来：本家自己向账号服务换令牌、用本家密钥验签、
    公司对得上才建会话（`peers.py` 文件头）。只认本机直连；nginx 那边 `/brain/api/internal/` 整段 404。"""
    state = request.app.state.brain
    if not peers.direct_local(request):
        raise HTTPException(status_code=403, detail=NOT_LOCAL)
    try:
        grant = await run_in_threadpool(state.glass.refresh, body.session_token)
    except glassauth.AuthFailed as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    sid, user = await run_in_threadpool(_open_session, state, grant)
    me = await run_in_threadpool(_payload_for, user)
    return {"sid": sid, "cookie": state.cookie_name, "max_age": state.max_age_s, "me": me}


@router.post("/logout")
async def logout(request: Request, response: Response, user: WebUser = Depends(current_user)) -> dict:
    state = request.app.state.brain
    await run_in_threadpool(state.glass.logout, user.ctx.session_token)
    await run_in_threadpool(state.sessions.delete, user.sid_hash)
    response.delete_cookie(state.cookie_name, path=_cookie_path(request))
    response.delete_cookie(peers.ROUTE_COOKIE, path=_cookie_path(request))
    return {"ok": True}


@router.get("/me")
def me(user: WebUser = Depends(current_user)) -> dict:
    return me_payload(user)


@router.post("/account/refresh")
def refresh(request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「刷新配置」：马上向账号服务换一张令牌（管理员刚改了权限时用）。"""
    state = request.app.state.brain
    try:
        grant = state.glass.refresh(user.ctx.session_token)
    except glassauth.AuthFailed as exc:
        if exc.expired:
            state.sessions.delete(user.sid_hash)
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    state.sessions.update_token(user.sid_hash, gls1=grant.gls1,
                                display_name=grant.display_name or user.ctx.display_name,
                                password_initial=grant.password_initial)
    ctx = context.RequestContext(identity=grant.identity, session_token=user.ctx.session_token, gls1=grant.gls1,
                                 display_name=grant.display_name or user.ctx.display_name,
                                 actor=user.ctx.actor, password_initial=grant.password_initial)
    fresh = WebUser(ctx=ctx, csrf=user.csrf, sid_hash=user.sid_hash)
    with context.bind(ctx):
        return me_payload(fresh)


@router.post("/account/password")
def change_password(body: PasswordBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「修改密码」（2026-11-26）：改自己的公司账号密码（`bll/auth/password.change_password`，判据在账号服务）。
    成了：清掉会话行上「现在是初始密码」那一位、交回那一句与新的「我是谁」（「密码」那一行跟着没了）；
    没成 400 照那一句说（原密码不对、两次不一样、新密码不合要求、锁着……）。新密码一个字都不回、不记。"""
    from bll.auth import password

    state = request.app.state.brain
    glass = state.glass
    ok, said = password.change_password(body.old_password, body.new_password, body.again,
                                        transport=getattr(glass, "_transport", None), base_url=glass.base_url,
                                        timeout_s=glass.timeout_s)
    if not ok:
        raise bad_request(said)
    state.sessions.set_password_initial(user.sid_hash, False)
    ctx = replace(user.ctx, password_initial=False)
    fresh = WebUser(ctx=ctx, csrf=user.csrf, sid_hash=user.sid_hash)
    with context.bind(ctx):
        return {"said": said, "me": me_payload(fresh)}


# ---------------------------------------------------------------- 外观偏好

def _read_prefs() -> dict:
    """外观那两格（收拾过：认不得的退回缺省）。文件里别的格子（首页「你还可以」那两张单子）不在这里交。"""
    out = dict(PREFS_DEFAULT)
    raw = prefs_file.read()
    if raw.get("theme") in {v for _l, v in THEMES}:
        out["theme"] = raw["theme"]
    if raw.get("font_scale") in {v for _l, v in FONT_SCALES}:
        out["font_scale"] = raw["font_scale"]
    if raw.get("font_family") in {v for _l, v in FONT_FAMILIES}:
        out["font_family"] = raw["font_family"]
    return out


def _prefs_payload(prefs: dict) -> dict:
    return {**prefs, "themes": [{"label": l, "value": v} for l, v in THEMES],
            "font_scales": [{"label": l, "value": v} for l, v in FONT_SCALES],
            "font_families": [{"label": l, "value": v} for l, v in FONT_FAMILIES]}


@router.get("/prefs")
def get_prefs(user: WebUser = Depends(current_user)) -> dict:
    return _prefs_payload(_read_prefs())


@router.put("/prefs")
def put_prefs(body: PrefsBody, user: WebUser = Depends(current_user)) -> dict:
    prefs = _read_prefs()
    if body.theme is not None:
        if body.theme not in {v for _l, v in THEMES}:
            raise HTTPException(status_code=400, detail=f"没有「{body.theme}」这种主题。")
        prefs["theme"] = body.theme
    if body.font_scale is not None:
        if body.font_scale not in {v for _l, v in FONT_SCALES}:
            raise HTTPException(status_code=400, detail=f"没有「{body.font_scale}」这一档字号。")
        prefs["font_scale"] = body.font_scale
    if body.font_family is not None:
        if body.font_family not in {v for _l, v in FONT_FAMILIES}:
            raise HTTPException(status_code=400, detail=f"没有「{body.font_family}」这种字体。")
        prefs["font_family"] = body.font_family
    # 只改外观那三格：同一份文件里还记着首页「你还可以」那两张单子（`web/server/prefs.py`），整份重写就冲掉了
    prefs_file.update({"theme": prefs["theme"], "font_scale": prefs["font_scale"], "font_family": prefs["font_family"]})
    return _prefs_payload(prefs)


# ---------------------------------------------------------------- 头像（按公司 + 账号存在服务器的数据盘上，同电脑版 bll/avatar）

AVATAR_MAX_BYTES = 30 * 1024 * 1024


@router.get("/avatar")
def avatar_get(user: WebUser = Depends(current_user)):
    from fastapi.responses import FileResponse

    from bll import avatar

    key = avatar.current_key()
    path = avatar.path_of(key) if key else None
    if path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="没有换过头像。")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, no-store"})


@router.put("/avatar")
async def avatar_put(request: Request, user: WebUser = Depends(current_user)) -> dict:
    """换头像：浏览器交来一张图（请求体就是图本身），照电脑版摆正、裁方、缩到 256 存。"""
    import tempfile

    from bll import avatar

    # 先看声明的大小、再边读边数（2026-11-04 安全评估 B9）：原先整个请求体读进内存才判大小，
    # 1.6 GB 的机器上几个人同时传大图就能把服务拖死
    too_big = HTTPException(status_code=400, detail="没换成头像：这张图太大了。")
    declared = str(request.headers.get("content-length") or "")
    if declared.isdigit() and int(declared) > AVATAR_MAX_BYTES:
        raise too_big
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > AVATAR_MAX_BYTES:
            raise too_big
        chunks.append(chunk)
    data = b"".join(chunks)
    if not data:
        raise HTTPException(status_code=400, detail="没换成头像：这张图是空的。")

    def work() -> tuple[bool, str]:
        fd, tmp = tempfile.mkstemp(prefix="brain-web-avatar-")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            return avatar.save(tmp, avatar.current_key())
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass

    ok, said = await run_in_threadpool(work)
    if not ok:
        raise HTTPException(status_code=400, detail=said)
    return {"ok": True, "result": said}


@router.delete("/avatar")
def avatar_clear(user: WebUser = Depends(current_user)) -> dict:
    from bll import avatar

    ok, said = avatar.clear(avatar.current_key())
    if not ok:
        raise HTTPException(status_code=400, detail=said)
    return {"ok": True, "result": said}
