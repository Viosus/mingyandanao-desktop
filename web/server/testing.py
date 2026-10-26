"""网页版服务端的测试夹具（2026-10-26 网页版第 0 期）。只给 `tests/test_web_*.py` 用，生产不 import。

- 前提是 pytest 的 conftest 已经把数据盘根、库、模型配置都换成了沙箱（会话级 + 每个用例一层）；这里只往沙箱的
  `config/` 写一份启用账号的 `auth.yaml`，再建应用。
- 账号服务用 `FakeGlassAuth`（`httpx.MockTransport`）：照真账号服务的三个接口回话，令牌用 `bll/auth/tokens.sign_gls1`
  按同一把密钥签——服务端验签那一步走的是真代码。记下每一次登录请求体，测试拿来核对 `client` / `client_version`。
"""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import httpx

SECRET = "web-test-secret"
COMPANY = "jxqc"
BASE_URL = "http://127.0.0.1:8630"


@dataclass
class FakeUser:
    password: str
    membership: str = "pro"
    caps: tuple | None = ("kb.edit",)
    limits: tuple = ()
    name: str = ""
    company: str = COMPANY
    disabled: bool = False


@dataclass
class FakeGlassAuth:
    users: dict = field(default_factory=dict)
    sessions: dict = field(default_factory=dict)
    logins: list = field(default_factory=list)
    profile_calls: int = 0
    down: bool = False
    expires_in: timedelta = timedelta(days=30)

    def token_for(self, username: str) -> str:
        from bll.auth.tokens import sign_gls1

        u = self.users[username]
        expires = (datetime.now() + self.expires_in).isoformat(timespec="seconds")
        return sign_gls1(SECRET, username, u.membership, u.company, expires, caps=u.caps, limits=u.limits)

    def _profile(self, username: str) -> dict:
        u = self.users[username]
        return {"username": username, "membership": u.membership, "name": u.name,
                "server_token": self.token_for(username)}

    def handle(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("down", request=request)
        path = request.url.path
        if path == "/api/auth/login":
            body = json.loads(request.content or b"{}")
            self.logins.append(body)
            u = self.users.get(body.get("username"))
            if u is None or u.password != body.get("password"):
                return httpx.Response(401, json={"detail": "账号或密码错误"})
            if u.disabled:
                return httpx.Response(403, json={"detail": "账号已停用"})
            token = secrets.token_urlsafe(16)
            self.sessions[token] = body["username"]
            return httpx.Response(200, json={"token": token, "profile": self._profile(body["username"])})
        if path == "/api/auth/profile":
            self.profile_calls += 1
            name = self.sessions.get(request.headers.get("x-token") or "")
            if name is None or self.users[name].disabled:
                return httpx.Response(401, json={"detail": "登录已失效"})
            return httpx.Response(200, json={"profile": self._profile(name)})
        if path == "/api/auth/logout":
            self.sessions.pop(request.headers.get("x-token") or "", None)
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404, json={"detail": "not found"})

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)


def write_auth_yaml(*, company: str = COMPANY, enabled: bool = True, secret: str = SECRET) -> None:
    """往沙箱的数据盘配置目录写一份本厂 auth.yaml（服务器上这一份是链到私有配置的）。"""
    from bll.config import user_config_dir

    path = user_config_dir() / "auth.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"enabled: {'true' if enabled else 'false'}\n"
        f"base_url: {BASE_URL}\n"
        f"cloud_secret: {secret}\n"
        f"server_id: {company}\n", encoding="utf-8")


def make_app(fake: FakeGlassAuth | None = None, *, settings: dict | None = None, company: str | None = None):
    """建一个绑着沙箱的应用。回 (app, fake)。"""
    from bll.config import data_root
    from web.server.app import create_app

    data_root().mkdir(parents=True, exist_ok=True)
    write_auth_yaml()
    fake = fake or FakeGlassAuth(users={"czzs": FakeUser("pw", name="张三")})
    conf = {"session": {"secure_cookie": True}}
    for section, values in (settings or {}).items():
        conf.setdefault(section, {}).update(values)
    app = create_app(company=company, glassauth_transport=fake.transport(), settings=conf, serve_frontend=False)
    return app, fake


def login(client, username: str = "czzs", password: str = "pw"):
    """登录一次：回响应；成功后 client 的 cookie 里有会话，`csrf` 在响应 JSON 里。"""
    return client.post("/api/login", json={"username": username, "password": password},
                       headers={"X-Requested-With": "brain-web"})
