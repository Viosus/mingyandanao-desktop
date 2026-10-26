"""账号与外观（2026-10-26 网页版第 0 期）：登录、登出、我是谁、换令牌、外观偏好。

对应电脑版设置页「账号与权限」「外观」两组与侧栏头像块（手册十二）。给人看的话只说结果与原因（铁律 12）。
- 登录要带 `X-Requested-With: brain-web`：别的网站上的表单发不出这个头，挡掉跨站伪造的登录；
- 登录成功：账号服务回的 gls1 验过签、公司对得上，建会话、发 HttpOnly cookie（路径 = 这个进程挂的前缀，两家厂不串）；
- 外观偏好按人存（`<data_root>/web/users/<人>/prefs.json`），主题两种、字号四档同电脑版设置页。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from bll import context
from web.server import glassauth
from web.server.deps import WebUser, current_user, no_user
from web.server.ratelimit import TOO_MANY
from web.server.settings import FONT_SCALES, THEMES

router = APIRouter()

LOGIN_HEADER = ("x-requested-with", "brain-web")
LOGIN_HEADER_MISSING = "这次登录请求不是从网页版发出的。"
PREFS_DEFAULT = {"theme": "light", "font_scale": 1.0}


class LoginBody(BaseModel):
    username: str = ""
    password: str = ""


class PrefsBody(BaseModel):
    theme: str | None = None
    font_scale: float | None = None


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
    held = limits.held(ident)
    if held:
        rows.append(["限制", "、".join(limits.LIMIT_LABELS.get(k, k) for k in held)])
    rows.append(["所属公司", ident.server_id])
    return rows


def me_payload(user: WebUser) -> dict:
    """「我是谁」：身份、看价、管理员、能力、限制。在绑了上下文的线程里调（看价等判据走 bll）。"""
    from bll.auth import caps, limits, service
    from bll.auth.tokens import membership_label

    ident = user.ctx.identity
    return {
        "rows": account_rows(ident),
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


@router.post("/login", dependencies=[Depends(no_user)])
async def login(body: LoginBody, request: Request, response: Response) -> dict:
    state = request.app.state.brain
    if request.headers.get(LOGIN_HEADER[0], "").lower() != LOGIN_HEADER[1]:
        raise HTTPException(status_code=400, detail=LOGIN_HEADER_MISSING)
    addr = request.client.host if request.client else ""
    if not state.limiter.allow(addr, body.username):
        raise HTTPException(status_code=429, detail=TOO_MANY)
    try:
        grant = await run_in_threadpool(state.glass.login, body.username, body.password)
    except glassauth.AuthFailed as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    state.limiter.clear(addr, body.username)
    sid, row = await run_in_threadpool(
        lambda: state.sessions.create(username=grant.identity.username, server_id=state.company,
                                      gls1=grant.gls1, session_token=grant.session_token,
                                      display_name=grant.display_name))
    response.set_cookie(state.cookie_name, sid, httponly=True, samesite="lax", secure=state.secure_cookie,
                        path=_cookie_path(request), max_age=state.max_age_s)
    ctx = context.RequestContext(identity=grant.identity, session_token=grant.session_token, gls1=grant.gls1,
                                 display_name=grant.display_name, actor=f"{grant.identity.username}@网页")
    user = WebUser(ctx=ctx, csrf=row.csrf, sid_hash=row.sid_hash)
    context.set_for_task(ctx)

    def _payload() -> dict:
        try:
            context.make_user_dir(ctx)
        except OSError:
            pass
        return me_payload(user)

    return await run_in_threadpool(_payload)


@router.post("/logout")
async def logout(request: Request, response: Response, user: WebUser = Depends(current_user)) -> dict:
    state = request.app.state.brain
    await run_in_threadpool(state.glass.logout, user.ctx.session_token)
    await run_in_threadpool(state.sessions.delete, user.sid_hash)
    response.delete_cookie(state.cookie_name, path=_cookie_path(request))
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
                                display_name=grant.display_name or user.ctx.display_name)
    ctx = context.RequestContext(identity=grant.identity, session_token=user.ctx.session_token, gls1=grant.gls1,
                                 display_name=grant.display_name or user.ctx.display_name,
                                 actor=user.ctx.actor)
    fresh = WebUser(ctx=ctx, csrf=user.csrf, sid_hash=user.sid_hash)
    with context.bind(ctx):
        return me_payload(fresh)


# ---------------------------------------------------------------- 外观偏好

def _prefs_path() -> Path:
    return context.user_dir("prefs.json")


def _read_prefs() -> dict:
    out = dict(PREFS_DEFAULT)
    try:
        raw = json.loads(_prefs_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    if isinstance(raw, dict):
        if raw.get("theme") in {v for _l, v in THEMES}:
            out["theme"] = raw["theme"]
        if raw.get("font_scale") in {v for _l, v in FONT_SCALES}:
            out["font_scale"] = raw["font_scale"]
    return out


def _prefs_payload(prefs: dict) -> dict:
    return {**prefs, "themes": [{"label": l, "value": v} for l, v in THEMES],
            "font_scales": [{"label": l, "value": v} for l, v in FONT_SCALES]}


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
    path = _prefs_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(prefs, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)
    return _prefs_payload(prefs)


# ---------------------------------------------------------------- 维护权限（管理员分配，电脑版设置页同一块）

class CapsChange(BaseModel):
    username: str = ""
    caps: list[str] = []


class CapsBody(BaseModel):
    changes: list[CapsChange] = []


def _glass_args(request: Request) -> dict:
    """caps_admin 用这个进程连账号服务的那个口（本机 8630）；测试里是假账号服务。"""
    glass = request.app.state.brain.glass
    return {"transport": getattr(glass, "_transport", None), "base_url": glass.base_url}


def _caps_payload(members, result: str) -> dict:
    from bll.auth import caps_admin
    from bll.auth.caps import CAPS

    return {
        "columns": list(caps_admin.member_columns()),
        "caps": list(CAPS),
        "members": None if members is None else [
            {"username": m["username"], "name": m["name"], "membership_label": m["membership_label"],
             "caps": list(m["caps"]), "fixed": bool(m["fixed"])} for m in members],
        "result": result,
    }


@router.get("/caps/members")
def caps_members(request: Request, user: WebUser = Depends(current_user)) -> dict:
    """本公司的人与他们的权限（只给管理员用；账号服务那一头只认 admin，不是管理员它会照实说）。"""
    from bll.auth import caps_admin

    members, why = caps_admin.list_members(**_glass_args(request))
    return _caps_payload(members, why if members is None else caps_admin.members_note(len(members)))


@router.post("/caps")
def caps_save(body: CapsBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """只发改过的那几个人（前端算出来的），一个没成不拦其余的人；发完再取一遍名单（同电脑版）。"""
    from bll.auth import caps_admin

    args = _glass_args(request)
    said = caps_admin.assign_many([(c.username, tuple(c.caps)) for c in body.changes], **args)
    members, why = caps_admin.list_members(**args)
    return _caps_payload(members, said or why)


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

    data = await request.body()
    if not data:
        raise HTTPException(status_code=400, detail="没换成头像：这张图是空的。")
    if len(data) > AVATAR_MAX_BYTES:
        raise HTTPException(status_code=400, detail="没换成头像：这张图太大了。")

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
