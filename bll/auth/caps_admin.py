"""设置页「维护权限」背后的两次请求：管理员列出本公司的人、给人分配知识库维护权限（2026-09-29）。

账号服务那一头是 `D:\\GlassApp\\server\\caps.py`（`GET /api/auth/caps/members`、`POST /api/auth/caps`）：
只认 admin、只管这次登录连着的那家公司、明之言内部号不列不改、admin 恒全有。这里只管发请求、把结果说成人话，
**判不判权限不在这里**（服务器说了算；客户端这边置不置灰看 `bll/auth/caps.py`）。

用的是登录时留着的会话令牌（同 `service.refresh_token`），口令不再输一遍；地址过代码级白名单才发。
改完之后，被改的人**下次换令牌**（重启程序或点「刷新配置」）才生效——令牌是离线验签的。
"""

from __future__ import annotations

import httpx

from bll.auth.caps import CAPS

_MEMBERS_PATH = "/api/auth/caps/members"
_ASSIGN_PATH = "/api/auth/caps"


def _session() -> tuple[str, str, str]:
    """(账号服务地址, 会话令牌, 拿不到时那一句)。"""
    from bll.auth import service
    from bll.auth.auth_provision import base_url_allowed

    cfg = service.load_auth_config()
    base = str(cfg.get("base_url") or "").strip().rstrip("/")
    if not base or base.startswith("TODO") or not base_url_allowed(base):
        return "", "", "本机配置的账号服务地址不能用。"
    session = str(service.read_credential(cfg).get("session_token") or "")
    if not session:
        return "", "", "这台机器没有留着登录会话。"
    return base, session, ""


def _detail(resp) -> str:
    try:
        got = resp.json().get("detail")
    except (ValueError, AttributeError):
        got = None
    return str(got) if isinstance(got, str) and got.strip() else ""


def _failed(resp) -> str:
    if resp.status_code == 401:
        return "公司账号的登录已经过期了。"
    return _detail(resp) or f"账号服务返回 {resp.status_code}。"


def list_members(*, transport: httpx.BaseTransport | None = None,
                 timeout_s: float = 8.0) -> tuple[list[dict] | None, str]:
    """本公司的人与他们的权限：[{username, name, membership_label, caps, fixed}]。失败返回 (None, 那一句)。"""
    base, session, why = _session()
    if why:
        return None, why
    try:
        with httpx.Client(trust_env=False, timeout=timeout_s, transport=transport) as client:
            resp = client.get(base + _MEMBERS_PATH, headers={"X-Token": session})
    except httpx.HTTPError:
        return None, "连不上账号服务。"
    if resp.status_code != 200:
        return None, _failed(resp)
    try:
        members = resp.json().get("members") or []
    except ValueError:
        return None, "账号服务回的不是能读的内容。"
    out = []
    for m in members:
        if not isinstance(m, dict):
            continue
        out.append({
            "username": str(m.get("username") or ""),
            "name": str(m.get("name") or ""),
            "membership_label": str(m.get("membership_label") or m.get("membership") or ""),
            "caps": tuple(c for c in (m.get("caps") or []) if c in CAPS),
            "fixed": bool(m.get("fixed")),
        })
    return out, ""


def assign(username: str, caps, *, transport: httpx.BaseTransport | None = None,
           timeout_s: float = 8.0) -> tuple[bool, str]:
    """把一个人的权限整份换成 `caps`（给空 = 收回）。返回 (成了没有, 一句话)。"""
    base, session, why = _session()
    if why:
        return False, why
    wanted = [c for c in CAPS if c in set(caps or ())]
    try:
        with httpx.Client(trust_env=False, timeout=timeout_s, transport=transport) as client:
            resp = client.post(base + _ASSIGN_PATH, headers={"X-Token": session},
                               json={"username": username, "caps": wanted})
    except httpx.HTTPError:
        return False, "连不上账号服务。"
    if resp.status_code != 200:
        return False, f"{username}：{_failed(resp)}"
    return True, ""
