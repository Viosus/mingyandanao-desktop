"""网页版服务端去账号服务（glassauth）登录、换令牌、登出（2026-10-26 网页版第 0 期）。

判据与电脑版 `bll/auth/service.login` / `refresh_token` **逐条相同**，只是结果不落凭证文件、交回给调用方存进会话表：
- 发口令之前查地址白名单（`bll/auth/auth_provision.base_url_allowed`；服务器上用本机回环地址同样放行）；
- 拿到的 gls1（`profile.server_token`）用本厂 `auth.yaml` 的 `cloud_secret` 验签（`bll/auth/tokens.verify_gls1`），
  验不过不收；令牌里的公司（`s`）必须是这个进程服务的那家；
- 被拒时账号服务给了中文原因就照说（「账号已停用」不是密码错），没给才说「账号或密码不对」。
登录请求体里 `client` 是 `web`、`client_version` 是这一版的版本号（2026-11-01 加）：
- 账号服务 2026-10-20 的限制补丁只拦 `client == "desktop"` 的老版本，网页版不受它管（网页版恒是最新的那一份代码，
  认得令牌里的 `l`）；它的会话表只认几种 client 标识、不认的存成空串（不拒）。
- 进哪家（2026-11-08 起只有一个网址，`web/server/peers.py`）：`login_raw` 先**不点名**登录（账号服务签账号的「默认那家」），
  用 `companies` 看这个号能进哪几家；人挑了一家就带 `server_id` 再登一次，没这家的权限时账号服务回 403 与它的原因，照说。
  `login_raw` 交回的令牌**没验签**（别家的令牌本进程验不了），只拿来挑进程；建会话之前由那一家自己验（`grant_from` / `refresh`）。

`transport` 可注入（测试用 `httpx.MockTransport`）。`trust_env=False`、不跟随跳转（同 `bll/brain/client.py`）。
给人看的话只说结果与原因（铁律 12），异常原文只进日志。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx

from bll.auth.service import Identity
from bll.auth.tokens import verify_gls1
from bll.version import VERSION

_LOG = logging.getLogger(__name__)

LOGIN_PATH = "/api/auth/login"
PROFILE_PATH = "/api/auth/profile"
LOGOUT_PATH = "/api/auth/logout"
COMPANIES_PATH = "/api/auth/companies"
CLIENT = "web"

UNREACHABLE = "连不上账号服务。"
BAD_PASSWORD = "账号或密码不对。"
NOT_OPENED = "账号未开通本系统的使用权限。"
BAD_TOKEN = "账号服务下发的凭证验证不通过。"
OTHER_COMPANY = "你的账号不属于这家公司。"
EXPIRED = "登录已经过期了。"


class AuthFailed(Exception):
    """登录 / 换令牌没成；`str(exc)` 是给人看的中文。`expired` = 会话在账号服务那边已经不认了。"""

    def __init__(self, message: str, *, expired: bool = False) -> None:
        super().__init__(message)
        self.expired = expired


@dataclass(frozen=True)
class Grant:
    """一次登录或换令牌拿回来的东西。"""

    identity: Identity
    gls1: str
    session_token: str
    display_name: str
    #: 现在的密码是不是统一的初始密码（2026-11-26，账号服务登录 / profile 响应顶层那一格，只在是的时候才有）
    password_initial: bool = False


@dataclass(frozen=True)
class RawLogin:
    """账号服务交回来、**还没验签**的登录结果（`login_raw`）：只拿 `company` 挑进程，鉴权一律等那一家自己验。"""

    gls1: str
    session_token: str
    display_name: str
    #: 令牌里自述的公司（`s`）；没有令牌（账号没开通本系统）是空串
    company: str
    #: 现在的密码是不是统一的初始密码（2026-11-26，同 `Grant.password_initial`）
    password_initial: bool = False


def peek_company(gls1: str) -> str:
    """不验签地读出令牌里的公司（同 `bll/auth/tokens.peek_gls1_expires` 的读法）。只用来挑进程，**禁用于鉴权**。"""
    import base64
    import json

    try:
        prefix, b64, _sig = str(gls1 or "").split(".")
        if prefix != "gls1":
            return ""
        payload = json.loads(base64.urlsafe_b64decode(b64 + "=" * (-len(b64) % 4)))
        return str(payload.get("s", "")).strip() if isinstance(payload, dict) else ""
    except (ValueError, TypeError):
        return ""


def identity_from(gls1: str, auth_cfg: dict, company: str) -> Identity | None:
    """验签 + 公司对得上 → Identity（via 恒为 cloud）；否则 None。每个请求都用它重验一次（同电脑版每次现算）。"""
    claims = verify_gls1(str(auth_cfg.get("cloud_secret") or ""), gls1 or "")
    if claims is None:
        return None
    if str(claims.get("server_id") or "").strip() != company:
        return None
    # 岗位（2026-11-02）：令牌里的 `r`（岗位名）与 `f`（这个岗位能用的功能键）；没岗位是空串 / None = 不限（`bll/auth/features`）
    return Identity(username=claims["username"], membership=claims["membership"] or "basic", via="cloud",
                    server_id=company, caps=claims.get("caps"), limits=claims.get("limits") or (),
                    scope=claims.get("people"), role=str(claims.get("role") or ""), features=claims.get("features"))


def _detail(resp) -> str:
    try:
        data = resp.json()
    except Exception:  # noqa: BLE001 - 不是 JSON 就当没给原因
        return ""
    detail = data.get("detail") if isinstance(data, dict) else ""
    return str(detail).strip() if isinstance(detail, str) else ""


class GlassAuth:
    """一家厂一个；地址与密钥取自本厂 auth.yaml（服务端参数可以把地址换成本机回环）。"""

    def __init__(self, auth_cfg: dict, company: str, *, base_url: str = "", timeout_s: float = 8.0,
                 transport: httpx.BaseTransport | None = None) -> None:
        from bll.auth.auth_provision import base_url_allowed

        self._cfg = dict(auth_cfg)
        self.company = company
        base = (base_url or str(auth_cfg.get("base_url") or "")).strip().rstrip("/")
        if not base or base.startswith("TODO"):
            raise RuntimeError("账号服务地址没配（auth.yaml 的 base_url）")
        if not base_url_allowed(base):
            raise RuntimeError("账号服务地址不在授权名单里，不会把账号口令发过去")
        self.base_url = base
        self._timeout = timeout_s
        self._transport = transport

    @property
    def timeout_s(self) -> float:
        return float(self._timeout)

    def _client(self) -> httpx.Client:
        return httpx.Client(trust_env=False, follow_redirects=False, timeout=self._timeout,
                            transport=self._transport)

    def _grant(self, profile: dict, session_token: str, top_token: str = "", password_initial: bool = False) -> Grant:
        gls1 = str(profile.get("server_token") or "")
        if not gls1 and top_token.startswith("gls1."):
            gls1 = top_token
        if not gls1:
            raise AuthFailed(NOT_OPENED)
        claims = verify_gls1(str(self._cfg.get("cloud_secret") or ""), gls1)
        if claims is None:
            _LOG.warning("账号服务下发的 gls1 验签不通过（cloud_secret 不匹配或令牌已过期）")
            raise AuthFailed(BAD_TOKEN)
        if str(claims.get("server_id") or "").strip() != self.company:
            raise AuthFailed(OTHER_COMPANY)
        ident = identity_from(gls1, self._cfg, self.company)
        assert ident is not None
        return Grant(identity=ident, gls1=gls1, session_token=session_token,
                     display_name=str(profile.get("name") or "").strip(), password_initial=bool(password_initial))

    def _post_login(self, username: str, password: str, client_ip: str,
                    server_id: str | None) -> tuple[dict, str, bool]:
        """向账号服务登录一次，交回 (profile, 顶层 token, 现在的密码是不是初始密码)。`server_id` 为 None 就不点名（账号的「默认那家」）。
        第三格（2026-11-26）：账号服务只在是的时候才在顶层写 `password_initial: true`，没有 = 不是。"""
        username = str(username or "").strip()
        if not username or not password:
            raise AuthFailed("账号和密码没填全。")
        body = {"username": username, "password": password, "client": CLIENT, "client_version": VERSION}
        if server_id:
            body["server_id"] = server_id
        headers = {"X-Real-IP": client_ip} if client_ip else None
        try:
            with self._client() as client:
                resp = client.post(self.base_url + LOGIN_PATH, json=body, headers=headers)
        except httpx.HTTPError as exc:
            _LOG.warning("登录请求失败：%r", exc)
            raise AuthFailed(UNREACHABLE) from exc
        if resp.status_code in (400, 401, 403, 429):     # 429 = 账号服务锁着（失败次数太多），那一句照转
            raise AuthFailed(_detail(resp) or BAD_PASSWORD)
        if resp.status_code != 200:
            _LOG.warning("账号服务异常响应：HTTP %s", resp.status_code)
            raise AuthFailed(f"账号服务返回异常（状态码 {resp.status_code}）。")
        try:
            data = resp.json()
        except ValueError as exc:
            raise AuthFailed("账号服务返回异常。") from exc
        if not isinstance(data, dict):
            raise AuthFailed("账号服务返回异常。")
        profile = data.get("profile") if isinstance(data.get("profile"), dict) else {}
        return profile, str(data.get("token") or ""), data.get("password_initial") is True

    def login(self, username: str, password: str, client_ip: str = "") -> Grant:
        """点名这一家登录并验签（只进本家）。`client_ip`：浏览器的地址（2026-11-04 安全评估）。账号服务按来源地址锁登录，
        而这个服务是从本机调它的——不转交的话，所有人的登录都算在 127.0.0.1 一个计数里。"""
        profile, top, initial = self._post_login(username, password, client_ip, self.company)
        return self._grant(profile, session_token=top, top_token=top, password_initial=initial)

    def login_raw(self, username: str, password: str, client_ip: str = "",
                  server_id: str | None = None) -> RawLogin:
        """登录、**不验签**：交回令牌、会话令牌、姓名与令牌里自述的公司（2026-11-08 只有一个网址之后，挑进程用）。
        `server_id` 给了就点名那一家（人挑过了），不给是账号的「默认那家」。"""
        profile, top, initial = self._post_login(username, password, client_ip, server_id)
        gls1 = str(profile.get("server_token") or "")
        if not gls1 and top.startswith("gls1."):
            gls1 = top
        return RawLogin(gls1=gls1, session_token=top, display_name=str(profile.get("name") or "").strip(),
                        company=peek_company(gls1), password_initial=initial)

    def grant_from(self, raw: RawLogin) -> Grant:
        """`login_raw` 交回的那一份要在本家建会话：用本家密钥验签、公司对得上（同 `login`）。"""
        return self._grant({"server_token": raw.gls1, "name": raw.display_name}, session_token=raw.session_token,
                           password_initial=raw.password_initial)

    def companies(self, session_token: str) -> list[tuple[str, str]] | None:
        """这个号能进哪几家：[(公司, 名字)]，按账号服务给的先后。没问成（老账号服务、连不上）回 None。"""
        try:
            with self._client() as client:
                resp = client.get(self.base_url + COMPANIES_PATH, headers={"X-Token": session_token})
        except httpx.HTTPError as exc:
            _LOG.info("问账号能进哪几家时连不上账号服务：%r", exc)
            return None
        if resp.status_code != 200:
            return None
        try:
            data = resp.json()
        except ValueError:
            return None
        rows = data.get("companies") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            return None
        out: list[tuple[str, str]] = []
        for row in rows:
            if isinstance(row, dict) and str(row.get("server_id") or "").strip():
                sid = str(row["server_id"]).strip()
                out.append((sid, str(row.get("name") or "").strip() or sid))
        return out

    def refresh(self, session_token: str) -> Grant:
        """用会话令牌换一张按**现在**的授权签的 gls1（管理员改了权限，换一次就生效）。"""
        if not session_token:
            raise AuthFailed(EXPIRED, expired=True)
        try:
            with self._client() as client:
                resp = client.get(self.base_url + PROFILE_PATH, headers={"X-Token": session_token})
        except httpx.HTTPError as exc:
            _LOG.info("换令牌时连不上账号服务：%r", exc)
            raise AuthFailed(UNREACHABLE) from exc
        if resp.status_code in (401, 403):
            raise AuthFailed(EXPIRED, expired=True)
        if resp.status_code != 200:
            raise AuthFailed(f"换令牌失败（账号服务返回 {resp.status_code}）。")
        try:
            data = resp.json()
        except ValueError as exc:
            raise AuthFailed("账号服务返回异常。") from exc
        profile = data.get("profile") if isinstance(data, dict) and isinstance(data.get("profile"), dict) else {}
        initial = isinstance(data, dict) and data.get("password_initial") is True
        return self._grant(profile, session_token=session_token, password_initial=initial)

    def logout(self, session_token: str) -> None:
        """尽力通知账号服务登出；没成只记日志（本地会话删掉才是登出这件事的本体）。"""
        if not session_token:
            return
        try:
            with self._client() as client:
                client.post(self.base_url + LOGOUT_PATH, headers={"X-Token": session_token})
        except httpx.HTTPError as exc:
            _LOG.info("远端登出没成功（不影响网页登出）：%r", exc)
