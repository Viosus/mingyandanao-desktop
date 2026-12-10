# -*- coding: utf-8 -*-
"""取明言大脑要用的会话令牌：**以本机身份为准**（2026-09-25 P8a 拍板）。

令牌从哪来
----------
登录公司账号时，服务器发回一个 48 位十六进制的会话令牌，`bll.auth.service` 把它存进凭证文件的
`session_token`（`login()` 与 `provision.login_and_provision` 两条路都存）。明言大脑手机版服务器
认同一个令牌，请求头 `X-Token` 带上就行。

为什么以本机身份为准，而不是「凭证里有令牌就用」
----------------------------------------------
本机判「有没有身份」有自己的一套闸门（验签、公司对不上、离线太久），顶栏、价格可见性都照它说。
这台开发机当天就是这个状态：本机显示「离线太久了」，服务器那边却还认那个令牌。
如果这里绕过本机闸门直接拿令牌去取数，就会出现「顶栏说未登录、客户页却列着客户」——
两处口径打架，人不知道该信哪个。所以：`current_identity()` 不算有身份时一律当没登录，
原因照搬 `identity.why_not`，哪怕凭证里还留着令牌。

单机模式（`via == "standalone"`）是另一回事：那是有意不用公司账号的全权状态，但客户与会话记录
在公司服务器上，单机模式够不着，说一句固定的话指去设置页。

令牌本身绝不进日志、绝不进界面；`fingerprint()` 只给页面判断「账号是不是换了」。
"""

from __future__ import annotations

import hashlib
import sys
from typing import Tuple

from bll.brain.errors import NO_SESSION_MSG, NO_SESSION_TOKEN_MSG, STANDALONE_MSG

#: 读不出本机登录状态时的那句话（取身份这一步自己出错了——凭证文件坏、配置坏）。
#: 2026-09-28 铁律 12：只说原因，「请到设置页「账号与权限」重新登录一次」那半句下一步删了
READ_FAILED_MSG = "读不出这台机器的登录状态。"


def _log(msg: str) -> None:
    print(f"[brain.session] {msg}", file=sys.stderr, flush=True)


def current_session() -> Tuple[str, str, str]:
    """(令牌, 账号名, 为什么没有)。有令牌时第三项是空串；没令牌时第一项是空串、第三项是中文原因。"""
    try:
        from bll.auth import service

        identity = service.current_identity()
    except Exception as exc:  # noqa: BLE001 - 取身份自己出错：状态不明，不放行
        _log(f"取本机身份出错：{type(exc).__name__}: {exc}")
        return "", "", READ_FAILED_MSG
    if getattr(identity, "via", "") == "standalone":
        return "", "", STANDALONE_MSG
    if not getattr(identity, "authenticated", False):
        why = str(getattr(identity, "why_not", "") or "").strip()
        return "", "", why or NO_SESSION_MSG
    try:
        cred = service.read_credential() or {}
    except Exception as exc:  # noqa: BLE001
        _log(f"读凭证出错：{type(exc).__name__}: {exc}")
        cred = {}
    username = str(getattr(identity, "username", "") or "").strip() \
        or str(cred.get("username") or "").strip()
    token = str(cred.get("session_token") or "").strip()
    if not token:
        return "", username, NO_SESSION_TOKEN_MSG
    return token, username, ""


def signed_out() -> bool:
    """这台电脑上明说登出了（凭证里已经没有令牌：设置页「登出」把凭证文件删了，2026-12-08）。

    与「令牌过期 / 离线太久」分开：那种凭证还在，多半还是同一个人，页面上的数据照旧留着（P8a C1）；
    登出了就是换人，会话记录页把上一个人的录音清掉。读凭证出错按没登出算（不替人清东西）。
    网页版绑了请求上下文时凭证是那个人的，恒不算登出。"""
    try:
        from bll.auth import service

        cred = service.read_credential() or {}
    except Exception as exc:  # noqa: BLE001
        _log(f"读凭证出错：{type(exc).__name__}: {exc}")
        return False
    return not str(cred.get("token") or "").strip()


def fingerprint_of(token: str, username: str) -> str:
    """sha256(令牌 + 账号名) 取前 12 位：账号或会话换了，这个就变。"""
    raw = (str(token or "") + str(username or "")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:12]


def fingerprint() -> str:
    """当前会话的指纹。页面记住「数据是在哪个指纹下取的」，进页时比一下，不一样就清空重取。"""
    token, username, _why = current_session()
    return fingerprint_of(token, username)
