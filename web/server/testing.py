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
        if path in ("/api/auth/caps/members", "/api/auth/caps"):
            name = self.sessions.get(request.headers.get("x-token") or "")
            if name is None:
                return httpx.Response(401, json={"detail": "登录已失效"})
            if self.users[name].membership != "admin":
                return httpx.Response(403, json={"detail": "该功能仅运营管理账号可用"})
            if path.endswith("/members"):
                return httpx.Response(200, json={"members": [
                    {"username": u, "name": v.name, "membership_label": v.membership, "caps": list(v.caps or ()),
                     "fixed": v.membership == "admin"} for u, v in self.users.items() if v.company == COMPANY]})
            body = json.loads(request.content or b"{}")
            target = self.users.get(body.get("username"))
            if target is None:
                return httpx.Response(404, json={"detail": "没有这个账号"})
            target.caps = tuple(body.get("caps") or ())
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404, json={"detail": "not found"})

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)


@dataclass
class FakeBrain:
    """假的明言大脑服务器（销售端）：客户列表、客户回看里的未完成待办、勾待办。按 X-Token 认人，记下每一次请求。"""

    customers: list = field(default_factory=list)          # [{"id":1,"name":"冠鲁"}]
    todos: dict = field(default_factory=dict)              # {cid: [{"id":11,"meeting_id":5,"title":"..","resolved":False}]}
    calls: list = field(default_factory=list)
    down: bool = False
    fail_cards: bool = False

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request.method, request.url.path, request.headers.get("x-token") or ""))
        if self.down:
            raise httpx.ConnectError("down", request=request)
        path = request.url.path.rstrip("/")
        if path.endswith("/api/customers") and request.method == "GET":
            limit = int(request.url.params.get("limit", 50))
            offset = int(request.url.params.get("offset", 0))
            return httpx.Response(200, json={"items": self.customers[offset:offset + limit],
                                             "total": len(self.customers)})
        if "/api/customers/" in path and path.endswith("/recap"):
            cid = int(path.split("/api/customers/", 1)[1].split("/", 1)[0])
            cards = [dict(c) for c in self.todos.get(cid, []) if not c.get("resolved")]
            return httpx.Response(200, json={"meetings_scanned": 1, "todos_open": cards, "recent_topics": []})
        if "/api/meetings/" in path and "/cards/" in path and request.method == "PATCH":
            if self.fail_cards:
                return httpx.Response(500, json={"detail": "服务器出错了"})
            card_id = int(path.rsplit("/", 1)[1])
            body = json.loads(request.content or b"{}")
            for cards in self.todos.values():
                for card in cards:
                    if card["id"] == card_id:
                        card["resolved"] = bool(body.get("resolved"))
                        return httpx.Response(200, json=card)
            return httpx.Response(404, json={"detail": "没有这条"})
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


def make_app(fake: FakeGlassAuth | None = None, *, settings: dict | None = None, company: str | None = None,
             brain: FakeBrain | None = None):
    """建一个绑着沙箱的应用。回 (app, fake)。给了 `brain` 就连这个假的明言大脑（不给 = 测试断网那一份，连不上）。"""
    from bll.config import data_root
    from web.server.app import create_app

    data_root().mkdir(parents=True, exist_ok=True)
    write_auth_yaml()
    fake = fake or FakeGlassAuth(users={"czzs": FakeUser("pw", name="张三")})
    conf = {"session": {"secure_cookie": True}}
    for section, values in (settings or {}).items():
        conf.setdefault(section, {}).update(values)
    app = create_app(company=company, glassauth_transport=fake.transport(), settings=conf, serve_frontend=False,
                     brain_transport=brain.transport() if brain is not None else None)
    return app, fake


def login(client, username: str = "czzs", password: str = "pw"):
    """登录一次：回响应；成功后 client 的 cookie 里有会话，`csrf` 在响应 JSON 里。"""
    return client.post("/api/login", json={"username": username, "password": password},
                       headers={"X-Requested-With": "brain-web"})
