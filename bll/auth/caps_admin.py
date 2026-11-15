"""管理员那几页向账号服务发请求时共用的两样：拿留着的会话令牌（`_session`）、把失败说成人话（`_failed`）（2026-09-29 起）。

权限管理（`bll/auth/access_admin.py`）与外协管理（`bll/auth/outsource_admin.py`）都走这两个。
用的是登录时留着的会话令牌（同 `service.refresh_token`），口令不再输一遍；地址过代码级白名单才发。
**判不判权限不在这里**（服务器说了算；客户端这边置不置灰看 `bll/auth/caps.py`）。
"""

from __future__ import annotations


def _session(base_url: str | None = None) -> tuple[str, str, str]:
    """(账号服务地址, 会话令牌, 拿不到时那一句)。`base_url` 给了就用它（网页版服务端走本机那个口），照样过白名单。"""
    from bll.auth import service
    from bll.auth.auth_provision import base_url_allowed

    cfg = service.load_auth_config()
    base = str(base_url or cfg.get("base_url") or "").strip().rstrip("/")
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
