"""改密码与初始密码（2026-11-26）：本人在设置页「修改密码…」改自己的密码；登录时告诉人「现在的密码是初始的」。

由来
----
用户 2026-11-26：「每个公司的管理员可以用权限分发新账号，并且重置密码为一个固定格式。但是注意，管理员没法分发管理员账号，
管理员没法观测到用户自己改的密码，用户也需要有办法改写密码。」拍板：固定格式 = **统一 123456**；**不强制改**，
「但是告诉用户现在的密码是所有账号初始时一致的」。

口径
----
- 判据都在明之言的账号服务（`D:\\GlassApp\\server\\passwords.py`）：改密码 `POST /api/auth/password`（会话令牌、原密码不对照登录计失败与锁、
  新密码至少 6 位、不能和原来一样、不能是初始密码；改成了这个账号别处的会话全部下线、这一个留着）。这里只先挡两样
  不用问服务器就知道的（没填全、两次不一样），别的照服务器那一句说。
- 「现在的密码是初始的」：账号服务在登录 / profile 响应顶层交 `password_initial: true`（只在是的时候才有），
  电脑版记进凭证（`service.save_session` / `refresh_token`，网页版在会话行上），设置页「账号与权限」照 `service.password_initial`
  多摆一行、登录那一下的结果里多一句 `INITIAL_SAID`。**只告诉、不拦**（用户拍板不强制）。
- 管理员重置成初始密码在「权限管理」那一页（`bll/auth/access_admin.reset_password`）；本人改的密码哪一处都看不到——
  账号服务库里只有加盐哈希，这里也不留（凭证里没有口令，交出去的请求体用完就扔）。
- 会话令牌与地址白名单同 `caps_admin._session`。字只有名字、数据与结果（铁律 12），网页版这一组同用这一份。
"""

from __future__ import annotations

import httpx

from bll.auth import caps_admin

_PATH = "/api/auth/password"

#: 设置页「账号与权限」那一行与登录结果里那一句（会出事的事实：大家都知道这个密码）
INITIAL_ROW = "密码"
INITIAL_SAID = "现在的密码是所有账号初始时一样的那一个。"
#: 「修改密码」那一扇：窗题 / 键名、三格的名字、那颗确认键
TITLE = "修改密码"
FIELDS = (("old", "原密码"), ("new", "新密码"), ("again", "再输一次新密码"))
SUBMIT = "改密码"
#: 进度与结果（一句话说完就停）
CHANGING = "正在改密码…"
CHANGED = "密码改好了。这个账号在别处登着的都已经下线。"
NOT_FILLED = "原密码和新密码都要填。"
MISMATCH = "两次输的新密码不一样。"
NOT_SUPPORTED = "账号服务还没有改密码这一项。"


def check(old: str, new: str, again: str) -> str:
    """不用问服务器就知道的那两样：回一句原因，过得了回空串。"""
    if not str(old or "") or not str(new or ""):
        return NOT_FILLED
    if str(new) != str(again or ""):
        return MISMATCH
    return ""


def change_password(old: str, new: str, again: str | None = None, *, transport: httpx.BaseTransport | None = None,
                    timeout_s: float = 8.0, base_url: str | None = None) -> tuple[bool, str]:
    """本人改密码。返回 (改成了没有, 那一句)。`again` 给了就先比两次一样不一样。成了把凭证里的初始那一位清掉。"""
    why = check(old, new, new if again is None else again)
    if why:
        return False, why
    base, session, why = caps_admin._session(base_url)
    if why:
        return False, why
    try:
        with httpx.Client(trust_env=False, timeout=timeout_s, transport=transport) as client:
            resp = client.post(base + _PATH, headers={"X-Token": session},
                               json={"old_password": str(old), "new_password": str(new)})
    except httpx.HTTPError:
        return False, "连不上账号服务。"
    if resp.status_code == 404 or resp.status_code == 405:
        return False, NOT_SUPPORTED
    if resp.status_code != 200:
        return False, caps_admin._failed(resp)
    try:
        from bll.auth import service

        service.clear_password_initial()
    except Exception:  # noqa: BLE001 - 清不掉只是设置页那一行晚一点消失，不影响密码已经改了
        pass
    return True, CHANGED
