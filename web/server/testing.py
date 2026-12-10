"""网页版服务端的测试夹具（2026-10-26 网页版第 0 期）。只给 `tests/test_web_*.py` 用，生产不 import。

- 前提是 pytest 的 conftest 已经把数据盘根、库、模型配置都换成了沙箱（会话级 + 每个用例一层）；这里只往沙箱的
  `config/` 写一份启用账号的 `auth.yaml`，再建应用。
- 账号服务用 `FakeGlassAuth`（`httpx.MockTransport`）：照真账号服务的几个接口回话（2026-11-26 起多改密码、重置密码、改等级，
  登录 / profile 顶层的 `password_initial`），令牌用 `bll/auth/tokens.sign_gls1`
  按同一把密钥签——服务端验签那一步走的是真代码。记下每一次登录请求体，测试拿来核对 `client` / `client_version`。
"""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import httpx

SECRET = "web-test-secret"
COMPANY = "jxqc"
BASE_URL = "http://127.0.0.1:8630"
#: 统一的初始密码（照账号服务 `server/passwords.INITIAL_PASSWORD`，2026-11-26）
INITIAL_PASSWORD = "123456"


@dataclass
class FakeUser:
    password: str
    membership: str = "pro"
    caps: tuple | None = ("kb.edit",)
    limits: tuple = ()
    people: tuple | None = None  # 文件夹可见范围（令牌 `p`，2026-11-01）：None = 全部
    name: str = ""
    company: str = COMPANY
    disabled: bool = False
    #: 明之言内部号，能进名册里全部公司（2026-11-14 拍板：除李瀚文外一律没有）。
    #: 其余账号只准进自己的那一家（`company`）；账号服务的多对多授权表不再放行。
    all_companies: bool = False
    role: int | None = None  # 岗位 id（2026-11-02；`FakeGlassAuth.roles` 里的键）：None = 没岗位 = 不限
    outsourcer: bool = False  # 外协人员（2026-11-02 外协管理）：`GET /api/auth/access/outsourcers` 列的就是这几个


def default_roles() -> dict:
    """账号服务种的缺省四个岗位（`server/roles.DEFAULT_ROLES`）：营运、销售、生产线全部，外协人员只有资源页。"""
    return {
        1: {"name": "营运", "features": ["*"], "builtin": True},
        2: {"name": "销售", "features": ["*"], "builtin": True},
        3: {"name": "外协人员", "features": ["orders.*"], "builtin": True},
        4: {"name": "生产线", "features": ["*"], "builtin": True},
    }


@dataclass
class FakeGlassAuth:
    users: dict = field(default_factory=dict)
    sessions: dict = field(default_factory=dict)
    logins: list = field(default_factory=list)
    session_company: dict = field(default_factory=dict)  # 会话令牌 → 这次登录选定的那家
    profile_calls: int = 0
    assigns: list = field(default_factory=list)  # 权限管理 POST /api/auth/access 的每一次请求体
    refuse: set = field(default_factory=set)     # 这几个账号保存时账号服务回 400（一个人没存成不拦其余的人）
    down: bool = False
    expires_in: timedelta = timedelta(days=30)
    #: 岗位表（2026-11-02，照账号服务 `server/roles.py`）：id → {name, features, builtin}；`role_calls` 记每一次建 / 改 / 删的请求
    roles: dict = field(default_factory=default_roles)
    role_calls: list = field(default_factory=list)
    #: 新建账号（2026-11-02）：`POST /api/auth/access/register` 的每一次请求体
    registers: list = field(default_factory=list)
    #: 改密码 / 重置密码（2026-11-26）：`POST /api/auth/password`、`/api/auth/access/reset-password` 的每一次（账号、动作）
    password_calls: list = field(default_factory=list)
    #: 名册里几家公司的名字（`GET /api/auth/companies` 交的 name，2026-11-08 只有一个网址）
    company_names: dict = field(default_factory=lambda: {"jxqc": "锦绣前程", "mzy": "明之言测试版"})
    #: 老账号服务没有 `/api/auth/companies`（回 404）
    no_companies: bool = False

    def token_for(self, username: str, company: str = "") -> str:
        from bll.auth.tokens import sign_gls1

        u = self.users[username]
        expires = (datetime.now() + self.expires_in).isoformat(timespec="seconds")
        role = self.roles.get(u.role) if u.role is not None else None
        return sign_gls1(SECRET, username, u.membership, company or u.company, expires, caps=u.caps, limits=u.limits,
                         people=None if u.people is None else list(u.people),
                         # 有岗位才写 `r` / `f`（同账号服务：没岗位的人令牌逐字节不变）
                         role=role["name"] if role else None, features=list(role["features"]) if role else None)

    def _role_view(self, rid: int) -> dict:
        r = self.roles[rid]
        return {"id": rid, "name": r["name"], "features": list(r["features"]), "builtin": bool(r.get("builtin")),
                "outsourcer": bool(r.get("outsourcer")),
                "members": [u for u, v in self.users.items() if v.role == rid and v.company == COMPANY]}

    def _member_role(self, u: "FakeUser") -> dict | None:
        if u.role is None or u.role not in self.roles:
            return None
        return {"id": u.role, "name": self.roles[u.role]["name"]}

    def _roles(self, request: httpx.Request, path: str) -> httpx.Response:
        """照账号服务 `server/roles.py`（2026-11-02）：列 / 建 / 改 / 删岗位，只认 admin。"""
        name = self.sessions.get(request.headers.get("x-token") or "")
        if name is None:
            return httpx.Response(401, json={"detail": "登录已失效"})
        if self.users[name].membership != "admin":
            return httpx.Response(403, json={"detail": "该功能仅运营管理账号可用"})
        method = request.method.upper()
        if path == "/api/auth/access/roles":
            if method == "GET":
                return httpx.Response(200, json={"roles": [self._role_view(rid) for rid in self.roles]})
            body = json.loads(request.content or b"{}")
            self.role_calls.append(("POST", body))
            want = str(body.get("name") or "").strip()
            if not want:
                return httpx.Response(400, json={"detail": "岗位名是空的"})
            if any(r["name"] == want for r in self.roles.values()):
                return httpx.Response(400, json={"detail": f"已经有一个叫「{want}」的岗位"})
            rid = max(self.roles or {0: 0}) + 1
            self.roles[rid] = {"name": want, "features": list(body.get("features") or []), "builtin": False,
                               "outsourcer": bool(body.get("outsourcer"))}
            return httpx.Response(200, json={"role": self._role_view(rid)})
        try:
            rid = int(path.rsplit("/", 1)[1])
        except ValueError:
            return httpx.Response(404, json={"detail": "not found"})
        if rid not in self.roles:
            return httpx.Response(404, json={"detail": "这家公司里没有这个岗位"})
        if method == "PUT":
            body = json.loads(request.content or b"{}")
            self.role_calls.append(("PUT", rid, body))
            if "name" in body:
                want = str(body.get("name") or "").strip()
                if not want:
                    return httpx.Response(400, json={"detail": "岗位名是空的"})
                if any(r["name"] == want and k != rid for k, r in self.roles.items()):
                    return httpx.Response(400, json={"detail": f"已经有一个叫「{want}」的岗位"})
                self.roles[rid]["name"] = want
            if "features" in body:
                self.roles[rid]["features"] = list(body.get("features") or [])
            if "outsourcer" in body:
                self.roles[rid]["outsourcer"] = bool(body.get("outsourcer"))
            return httpx.Response(200, json={"role": self._role_view(rid)})
        if method == "DELETE":
            self.role_calls.append(("DELETE", rid))
            on_it = [u for u, v in self.users.items() if v.role == rid]
            if on_it:
                return httpx.Response(400, json={"detail": f"「{self.roles[rid]['name']}」上还有 {len(on_it)} 个人，没有删"})
            del self.roles[rid]
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(405, json={"detail": "不支持"})

    def _register(self, request: httpx.Request) -> httpx.Response:
        """照账号服务 `server/access.py` 的 register（2026-11-02）：只认 admin；只建 basic / pro；账号重了、岗位不是这家的 400；
        建进这次会话连着的那家；密码不给就生成一个，只在这一次响应里回。"""
        tok = request.headers.get("x-token") or ""
        name = self.sessions.get(tok)
        if name is None:
            return httpx.Response(401, json={"detail": "登录已失效"})
        if self.users[name].membership != "admin":
            return httpx.Response(403, json={"detail": "该功能仅运营管理账号可用"})
        body = json.loads(request.content or b"{}")
        self.registers.append(body)
        username = str(body.get("username") or "").strip()
        real = str(body.get("name") or "").strip()
        membership = str(body.get("membership") or "basic")
        role_id = body.get("role_id")
        if not username:
            return httpx.Response(400, json={"detail": "账号只能是字母、数字、下划线、点与短横，最长 64 个"})
        if not real:
            return httpx.Response(400, json={"detail": "姓名要填，最长 32 个字，不能带引号、括号、@ 这类记号"})
        if membership not in ("basic", "pro"):
            return httpx.Response(400, json={"detail": "等级只能是 basic（普通）或 pro（高级）"})
        if role_id is not None and int(role_id) not in self.roles:
            return httpx.Response(400, json={"detail": "这家公司里没有这个岗位"})
        if username in self.users:
            return httpx.Response(400, json={"detail": f"账号 {username} 已经有人用了"})
        password = str(body.get("password") or "") or INITIAL_PASSWORD   # 2026-11-26 起没填 = 统一的初始密码
        company = self.session_company.get(tok) or self.users[name].company
        self.users[username] = FakeUser(password, membership=membership, caps=(), name=real, company=company,
                                        role=None if role_id is None else int(role_id))
        member = {"username": username, "name": real, "membership": membership,
                  "role": self._member_role(self.users[username])}
        return httpx.Response(200, json={"server_id": company, "member": member, "password": password})

    def _change_password(self, request: httpx.Request) -> httpx.Response:
        """照账号服务 `server/passwords.change_own`（2026-11-26）：原密码不对 400；新密码至少 6 位、不能和原来一样、不能是初始密码；
        改成了这个账号别处的会话全部下线（这一个留着）。"""
        tok = request.headers.get("x-token") or ""
        name = self.sessions.get(tok)
        if name is None:
            return httpx.Response(401, json={"detail": "登录已过期，请重新登录"})
        body = json.loads(request.content or b"{}")
        old, new = str(body.get("old_password") or ""), str(body.get("new_password") or "")
        self.password_calls.append((name, "change"))
        u = self.users[name]
        if not old or not new:
            return httpx.Response(400, json={"detail": "原密码和新密码都要填。"})
        if old != u.password:
            return httpx.Response(400, json={"detail": "原密码不对。"})
        if len(new) < 6:
            return httpx.Response(400, json={"detail": "新密码至少 6 位。"})
        if new == old:
            return httpx.Response(400, json={"detail": "新密码和原密码一样。"})
        if new == INITIAL_PASSWORD:
            return httpx.Response(400, json={"detail": "新密码不能是初始密码。"})
        u.password = new
        for other in [t for t, n in self.sessions.items() if n == name and t != tok]:
            self.sessions.pop(other, None)
        return httpx.Response(200, json={"ok": True})

    def _reset_password(self, request: httpx.Request) -> httpx.Response:
        """照账号服务 `server/access.reset_password`（2026-11-26）：只认 admin；只管本公司；管理员账号不给重置；
        重置成初始密码、那个人所有会话下线。"""
        name = self.sessions.get(request.headers.get("x-token") or "")
        if name is None:
            return httpx.Response(401, json={"detail": "登录已失效"})
        if self.users[name].membership != "admin":
            return httpx.Response(403, json={"detail": "只有管理员能分配权限"})
        body = json.loads(request.content or b"{}")
        who = str(body.get("username") or "")
        target = self.users.get(who)
        if target is None or target.company != COMPANY:
            return httpx.Response(404, json={"detail": "这家公司里没有这个账号"})
        if target.membership == "admin":
            return httpx.Response(400, json={"detail": "管理员的密码不能在这里重置。"})
        self.password_calls.append((who, "reset"))
        target.password = INITIAL_PASSWORD
        for t in [t for t, n in self.sessions.items() if n == who]:
            self.sessions.pop(t, None)
        return httpx.Response(200, json={"server_id": COMPANY, "username": who, "password": INITIAL_PASSWORD})

    def _profile(self, username: str, company: str = "") -> dict:
        u = self.users[username]
        return {"username": username, "membership": u.membership, "name": u.name,
                "server_token": self.token_for(username, company)}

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
            # 照账号服务 resolve_server_id（2026-11-14 拍板）：不传 = 默认那家；传了必须是本公司
            # （或明之言内部号），否则 403——多对多授权表只作台账、不再放行
            want = str(body.get("server_id") or "").strip()
            if want and not (u.all_companies or want == u.company):
                return httpx.Response(403, json={"detail": "这个账号没有该公司的访问权限"})
            token = secrets.token_urlsafe(16)
            self.sessions[token] = body["username"]
            self.session_company[token] = want or u.company
            out = {"token": token, "profile": self._profile(body["username"], want)}
            if u.password == INITIAL_PASSWORD:
                out["password_initial"] = True        # 照账号服务：只在是的时候才写
            return httpx.Response(200, json=out)
        if path == "/api/auth/profile":
            self.profile_calls += 1
            tok = request.headers.get("x-token") or ""
            name = self.sessions.get(tok)
            if name is None or self.users[name].disabled:
                return httpx.Response(401, json={"detail": "登录已失效"})
            out = {"profile": self._profile(name, self.session_company.get(tok, ""))}
            if self.users[name].password == INITIAL_PASSWORD:
                out["password_initial"] = True
            return httpx.Response(200, json=out)
        if path == "/api/auth/password":
            return self._change_password(request)
        if path == "/api/auth/access/reset-password":
            return self._reset_password(request)
        if path == "/api/auth/logout":
            self.sessions.pop(request.headers.get("x-token") or "", None)
            return httpx.Response(200, json={"ok": True})
        if path == "/api/auth/companies":
            # 照账号服务 `server/accounts.companies`：这个号能进的几家（按字母序）+ 这次会话连着哪家 + 默认那家
            if self.no_companies:
                return httpx.Response(404, json={"detail": "Not Found"})
            tok = request.headers.get("x-token") or ""
            name = self.sessions.get(tok)
            if name is None:
                return httpx.Response(401, json={"detail": "登录已过期，请重新登录"})
            u = self.users[name]
            # 2026-11-14 拍板：只准进本公司（`company`）；明之言内部号进名册里全部公司（fake 的名册 = company_names）
            allowed = sorted(self.company_names) if u.all_companies else [u.company]
            return httpx.Response(200, json={
                "companies": [{"server_id": c, "name": self.company_names.get(c, c), "base_url": ""} for c in allowed],
                "current": self.session_company.get(tok) or u.company, "default": u.company,
                "all_companies": u.all_companies})
        if path.startswith("/api/auth/access/roles"):
            return self._roles(request, path)
        if path == "/api/auth/access/register":
            return self._register(request)
        if path == "/api/auth/access/outsourcers":
            # 外协管理（2026-11-02）：照账号服务 `server/outsource.py`——admin 或有「外发给外协」的人列本公司的外协人员
            name = self.sessions.get(request.headers.get("x-token") or "")
            if name is None:
                return httpx.Response(401, json={"detail": "登录已失效"})
            me = self.users[name]
            if me.membership != "admin" and "files.share_out" not in (me.caps or ()):
                return httpx.Response(403, json={"detail": "没有「外发给外协」权限"})
            return httpx.Response(200, json={"outsourcers": [
                {"username": u, "name": v.name} for u, v in self.users.items() if v.company == COMPANY and v.outsourcer]})
        if path in ("/api/auth/access/members", "/api/auth/access"):
            # 照账号服务 server/access.py（2026-11-01 权限管理）：只认 admin；给了哪一格才改哪一格；scope null = 全部
            name = self.sessions.get(request.headers.get("x-token") or "")
            if name is None:
                return httpx.Response(401, json={"detail": "登录已失效"})
            if self.users[name].membership != "admin":
                return httpx.Response(403, json={"detail": "该功能仅运营管理账号可用"})
            if path.endswith("/members"):
                # 岗位（2026-11-02）：每个人多 `role`（{id, name} | null）与 `features`（岗位那一串；没岗位 null），顶层多 `roles`
                labels = {"basic": "普通", "pro": "高级", "admin": "管理"}
                return httpx.Response(200, json={"members": [
                    {"username": u, "name": v.name, "membership": v.membership,
                     "membership_label": labels.get(v.membership, v.membership), "caps": list(v.caps or ()),
                     "limits": list(v.limits), "scope": self.scope_of(u), "fixed": v.membership == "admin",
                     "role": self._member_role(v),
                     "features": list(self.roles[v.role]["features"]) if self._member_role(v) else None}
                    for u, v in self.users.items() if v.company == COMPANY],
                    "roles": [self._role_view(rid) for rid in self.roles]})
            body = json.loads(request.content or b"{}")
            self.assigns.append(body)
            target = self.users.get(body.get("username"))
            if target is None or target.company != COMPANY:
                return httpx.Response(404, json={"detail": "这家公司里没有这个账号"})
            if target.membership == "admin":
                return httpx.Response(400, json={"detail": "管理员本来就有全部权限、看全部文件夹，不用设"})
            if body.get("username") in self.refuse:
                return httpx.Response(400, json={"detail": "不认得的人：n:谁"})
            if "role" in body and body.get("role") is not None and int(body["role"]) not in self.roles:
                return httpx.Response(400, json={"detail": "这家公司里没有这个岗位"})
            if "membership" in body and body.get("membership") not in ("basic", "pro"):
                return httpx.Response(400, json={"detail": "管理员账号由明之言发，这里只能在普通、高级之间改。"})
            if "membership" in body:
                target.membership = str(body["membership"])
            if "caps" in body:
                target.caps = tuple(body.get("caps") or ())
            if "limits" in body:
                target.limits = tuple(body.get("limits") or ())
            if "scope" in body:
                scope = body.get("scope")
                me = f"u:{body['username']}" + (f"={target.name}" if target.name else "")
                target.people = None if scope is None else (me,) + tuple(k for k in scope if k != f"u:{body['username']}")
            if "role" in body:
                target.role = None if body.get("role") is None else int(body["role"])
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404, json={"detail": "not found"})

    def scope_of(self, username: str) -> list | None:
        """一个人存着的文件夹范围（不含自己）：None = 全部。令牌 `p` 那一份里第一条是自己。"""
        from bll.store.folder_people import split_entry

        people = self.users[username].people
        if people is None:
            return None
        return [split_entry(e)[0] for e in people[1:] if split_entry(e)[0]]

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)


@dataclass
class FakeBrain:
    """假的明言大脑服务器（销售端）。按 X-Token 认人，记下每一次请求（方法、路径、令牌）。

    第 0 / 1 期待办那一份：客户列表、客户回看里的未完成待办、勾待办。第 1 期客户与会话记录两页又加了：
    - 客户：按 q 筛名字、取一家、新建（`create_timeout` = 存下了却超时，`create_fail` = 回 500）、改（联系人整份替换、
      `bank_info` 整格替换、改动时间往后走）、删、按电话查（`lookup`）；
    - 会话记录：列表（按 customer_id 筛、limit / offset、`total`）、一场全量、转写、纪要、改关联 / 目的 / 性质、共享、删、
      生成复盘、勾待办、建场 + 传录音（multipart，`upload_fail` = 回 500）、重新生成复盘（`rerun` = ok / failed / timeout /
      connect）、录音下载（`audio`）、补充资料列表与下载（`attachments` / `files`）。
      （团队共享 `archive` 2026-11-20 随电脑版、网页版那一边删了：每个人只看得到自己录的。）
    第 2 期双端同步：`GET /api/me`（`me`，空着 = 404，同老服务器）。
    2026-11-05 三端互通：`GET /api/todos`（`todos` 里记录上的 + `personal` 里个人的，每条带 `personal`）、
    `POST /api/todos`（加一条个人待办，`personal_api=False` = 老服务器回 405）、`PATCH …/cards/{cid}` 只改给了的那几格
    （`title` 只在 `personal_api` 时认、只认手加的）、`DELETE …/cards/{cid}`。
    """

    customers: list = field(default_factory=list)          # [{"id":1,"name":"冠鲁"}]
    todos: dict = field(default_factory=dict)              # {cid: [{"id":11,"meeting_id":5,"title":"..","resolved":False}]}
    calls: list = field(default_factory=list)
    down: bool = False
    fail_cards: bool = False
    meetings: dict = field(default_factory=dict)           # {mid: {...全量...}}
    segments: dict = field(default_factory=dict)           # {mid: [{"seq":0,"text":"..."}]}
    minutes: dict = field(default_factory=dict)            # {mid: "纪要原文"}
    client_minutes: dict = field(default_factory=dict)     # {mid: "对客纪要原文"}（手机 v0.30；没有 = 409）
    ppt_plans: dict = field(default_factory=dict)          # {mid: plan}（手机 v0.30；POST /ppt 生成一份）
    attachments: dict = field(default_factory=dict)        # {mid: [{"id":7,"filename":"a.pdf","kind":"pdf"}]}
    files: dict = field(default_factory=dict)              # {aid: (bytes, content_type)}
    lookup: list = field(default_factory=list)            # [{"customer_id":2,"customer_name":"..","contact_name":".."}]
    audio: bytes = b"ID3" + b"\0" * 2000
    rerun: str = "ok"
    create_timeout: bool = False
    create_fail: bool = False
    update_timeout: bool = False
    upload_fail: bool = False
    #: 收到录音那一刻调一下（测试拿它在传的途中按「停止」）
    on_audio: Any = None
    clock: list = field(default_factory=lambda: [0])
    #: `GET /api/me` 回的那一份（第 2 期双端同步问「跑同步的是谁、是不是管理员」）；空着 = 404（老服务器，当不是管理员）
    me: dict = field(default_factory=dict)
    #: 个人待办（2026-11-05）：[{"id":901,"meeting_id":900,"title":"..","rule_id":"manual","resolved":False}]
    personal: list = field(default_factory=list)
    #: 服务器认不认个人待办（False = 0.25.0 及以前：`POST /api/todos` 405、改卡不认 `title`）
    personal_api: bool = True
    #: 营业执照与开票申请（契约 v0.31）：传上来的执照、从执照读回什么、出开票申请收到的请求体
    license_uploads: list = field(default_factory=list)
    license_read: dict = field(default_factory=lambda: {
        "fields": {"invoice_title": "山东冠鲁门窗有限公司", "tax_no": "91350100M000100Y44", "invoice_address": "济南市某路"},
        "tax_no_check": "bad", "source": "image", "warnings": ["统一社会信用代码的校验位对不上"]})
    invoice_bodies: list = field(default_factory=list)

    def _now(self) -> str:
        from bll.clock import now

        self.clock[0] += 1
        return (now() + timedelta(seconds=self.clock[0])).strftime("%Y-%m-%d %H:%M:%S")

    def _customer(self, cid: int):
        return next((c for c in self.customers if c.get("id") == cid), None)

    @staticmethod
    def _summary(m: dict) -> dict:
        return {k: v for k, v in m.items() if k not in ("minutes", "debrief", "cards", "facts", "summary")}

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request.method, request.url.path, request.headers.get("x-token") or ""))
        if self.down:
            raise httpx.ConnectError("down", request=request)
        raw = request.url.path.rstrip("/")
        path = raw[raw.find("/api/"):] if "/api/" in raw else raw
        method = request.method
        parts = path.split("/")[2:]                       # ["customers", "3", "recap"]
        body = {}
        if method in ("POST", "PATCH", "PUT") and "multipart" not in (request.headers.get("content-type") or ""):
            body = json.loads(request.read() or b"{}")
        q = request.url.params
        if parts == ["me"]:
            if not self.me:
                return httpx.Response(404, json={"detail": "not found"})
            return httpx.Response(200, json=dict(self.me))
        if parts == ["todos"]:
            return self._todos(method, body, q)
        if parts[:1] == ["customers"]:
            return self._customers(request, method, parts[1:], body, q)
        if parts[:1] == ["meetings"]:
            return self._meetings(request, method, parts[1:], body, q)
        if parts[:1] == ["attachments"]:
            if len(parts) == 1:
                mid = int(q.get("owner_id", 0))
                return httpx.Response(200, json={"items": list(self.attachments.get(mid, []))})
            aid = int(parts[1])
            data, ctype = self.files.get(aid, (b"", "application/octet-stream"))
            return httpx.Response(200, content=data, headers={"content-type": ctype})
        return httpx.Response(404, json={"detail": "not found"})

    # ---- 客户
    def _customers(self, request, method, rest, body, q):
        if not rest and method == "GET":
            limit = int(q.get("limit", 50))
            offset = int(q.get("offset", 0))
            name = q.get("q", "")
            pool = [c for c in self.customers if name in str(c.get("name") or "")] if name else self.customers
            return httpx.Response(200, json={"items": pool[offset:offset + limit], "total": len(pool)})
        if not rest and method == "POST":
            if self.create_fail:
                return httpx.Response(500, json={"detail": "服务器出错了"})
            cid = max([c.get("id", 0) for c in self.customers] + [0]) + 1
            contacts = [dict(c, id=cid * 100 + i) for i, c in enumerate(body.get("contacts") or [])]
            row = dict(body, id=cid, contacts=contacts, owner_username="czzs", created_at=self._now(),
                       updated_at=self._now())
            self.customers.append(row)
            if self.create_timeout:
                raise httpx.ReadTimeout("read timed out", request=request)
            return httpx.Response(200, json=row)
        if rest == ["lookup"]:
            return httpx.Response(200, json={"items": list(self.lookup)})
        cid = int(rest[0])
        row = self._customer(cid)
        if len(rest) == 2 and rest[1] == "recap":
            cards = [dict(c) for c in self.todos.get(cid, []) if not c.get("resolved")]
            return httpx.Response(200, json={"meetings_scanned": 1, "todos_open": cards, "recent_topics": []})
        if row is None:
            return httpx.Response(404, json={"detail": "客户不存在"})
        if len(rest) >= 2 and rest[1] in ("license", "invoice_request", "invoice_request.xlsx"):
            return self._billing(request, method, cid, row, rest[1:], body)
        if method == "GET":
            return httpx.Response(200, json=row)
        if method == "PATCH":
            for key, val in body.items():
                if key == "contacts":
                    row["contacts"] = [dict(c, id=c.get("id") or cid * 100 + 50 + i) for i, c in enumerate(val)]
                else:
                    row[key] = val
            row["updated_at"] = self._now()
            if self.update_timeout:
                raise httpx.ReadTimeout("read timed out", request=request)
            return httpx.Response(200, json=row)
        if method == "DELETE":
            self.customers.remove(row)
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(405, json={"detail": "不支持"})

    # ---- 营业执照与开票申请（手机版服务器契约 v0.31）
    def _billing(self, request, method, cid, row, rest, body):
        if rest == ["license"] and method == "PUT":
            content = request.read()
            name = "执照.jpg" if "执照" in content.decode("utf-8", "replace") else "license.bin"
            self.license_uploads.append((cid, content))
            row["license"] = {"file_name": name, "content_type": "image/jpeg", "size_bytes": len(content),
                              "uploaded_at": self._now(), "uploaded_by": "czzs"}
            row["updated_at"] = self._now()
            return httpx.Response(200, json=row)
        if rest == ["license"] and method == "GET":
            if not row.get("license"):
                return httpx.Response(404, json={"detail": "这家还没有传营业执照"})
            return httpx.Response(200, content=b"\xff\xd8\xffJPEG", headers={"content-type": "image/jpeg"})
        if rest == ["license"] and method == "DELETE":
            row["license"] = None
            return httpx.Response(200, json=row)
        if rest == ["license", "read"]:
            return httpx.Response(200, json=dict(self.license_read))
        if rest == ["invoice_request"]:
            return httpx.Response(200, json={"customer_id": cid, "customer_name": row.get("name"),
                                             "buyer": {"title": row.get("invoice_title") or row.get("name")},
                                             "missing": [], "warnings": [], "applicant": "张三", "date": "2026.11.18",
                                             "tax_rate_default": 0.13, "units": ["平方米"], "max_items": 20})
        if rest == ["invoice_request.xlsx"]:
            self.invoice_bodies.append(body)
            from urllib.parse import quote

            return httpx.Response(200, content=b"PK\x03\x04", headers={
                "content-type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "content-disposition": "attachment; filename=\"invoice_request.xlsx\"; "
                                       f"filename*=UTF-8''{quote('261118山东冠鲁开票申请.xlsx')}"})
        return httpx.Response(405, json={"detail": "不支持"})

    # ---- 待办（2026-11-05 三端互通）
    BOOK_ID = 900

    def _todo_view(self, card: dict, cid, personal: bool) -> dict:
        c = self._customer(cid) if cid is not None else None
        return dict(card, kind="todo", personal=personal, customer_id=cid,
                    customer_name=(c or {}).get("name"), meeting_started_at=card.get("meeting_started_at"))

    def _todos(self, method, body, q):
        if method == "POST":
            if not self.personal_api:
                return httpx.Response(405, json={"detail": "Method Not Allowed"})
            title = " ".join(str(body.get("title") or "").split())
            if not title:
                return httpx.Response(400, json={"detail": "待办内容不能为空"})
            if len(title) > 60:
                return httpx.Response(400, json={"detail": "待办内容最多 60 个字"})
            cards = [c["id"] for c in self.personal] + [c["id"] for v in self.todos.values() for c in v]
            card = {"id": max(cards + [900]) + 1, "meeting_id": self.BOOK_ID, "title": title, "rule_id": "manual",
                    "resolved": False, "remind_at": body.get("remind_at"), "ts": self._now()}
            self.personal.append(card)
            return httpx.Response(200, json=self._todo_view(card, None, True))
        rows = [self._todo_view(c, cid, False) for cid, cards in self.todos.items() for c in cards]
        rows += [self._todo_view(c, None, True) for c in self.personal]
        want = q.get("resolved")
        if want is not None:
            flag = want in ("true", "1")
            rows = [r for r in rows if bool(r.get("resolved")) == flag]
        limit = int(q.get("limit", 50))
        offset = int(q.get("offset", 0))
        return httpx.Response(200, json={"items": rows[offset:offset + limit], "total": len(rows)})

    def _card_pools(self, m):
        return [(m or {}).get("cards") or []] + list(self.todos.values()) + [self.personal]

    # ---- 会话记录
    def _meetings(self, request, method, rest, body, q):
        if not rest and method == "GET":
            limit = int(q.get("limit", 30))
            offset = int(q.get("offset", 0))
            cid = q.get("customer_id")
            pool = [m for m in self.meetings.values() if cid is None or str(m.get("customer_id")) == cid]
            pool.sort(key=lambda m: str(m.get("started_at") or ""), reverse=True)
            return httpx.Response(200, json={"items": [self._summary(m) for m in pool[offset:offset + limit]],
                                             "total": len(pool)})
        if not rest and method == "POST":
            mid = max(list(self.meetings) + [100]) + 1
            self.meetings[mid] = {"id": mid, "mode": body.get("mode"), "segment_kind": body.get("segment_kind"),
                                  "status": "recording", "share_state": "private", "has_audio": False,
                                  "started_at": self._now()}
            return httpx.Response(200, json=self.meetings[mid])
        mid = int(rest[0])
        m = self.meetings.get(mid)
        tail = rest[1:]
        if len(tail) == 2 and tail[0] == "cards" and method in ("PATCH", "DELETE"):
            card_id = int(tail[1])
            if self.fail_cards:
                return httpx.Response(500, json={"detail": "服务器出错了"})
            for cards in self._card_pools(m):
                for card in cards:
                    if card["id"] != card_id:
                        continue
                    if method == "DELETE":
                        if card.get("rule_id") != "manual":
                            return httpx.Response(400, json={"detail": "AI 提的待办不能删，可以勾掉"})
                        cards.remove(card)
                        return httpx.Response(200, json={"ok": True})
                    if "title" in body and self.personal_api:
                        if card.get("rule_id") != "manual":
                            return httpx.Response(400, json={"detail": "AI 提的待办不能改内容，可以勾掉"})
                        card["title"] = " ".join(str(body["title"]).split())
                    if "resolved" in body:
                        card["resolved"] = bool(body.get("resolved"))
                    if "remind_at" in body:
                        card["remind_at"] = body.get("remind_at")
                    return httpx.Response(200, json=card)
            return httpx.Response(404, json={"detail": "没有这条"})
        if m is None:
            return httpx.Response(404, json={"detail": "记录不存在"})
        if not tail:
            if method == "GET":
                return httpx.Response(200, json=m)
            if method == "PATCH":
                m.update(body)
                return httpx.Response(200, json=m)
            if method == "DELETE":
                del self.meetings[mid]
                return httpx.Response(200, json={"ok": True})
        if tail == ["transcript"]:
            return httpx.Response(200, json={"segments": list(self.segments.get(mid, []))})
        if tail == ["minutes.md"]:
            return httpx.Response(200, text=self.minutes.get(mid, ""), headers={"content-type": "text/markdown"})
        if tail == ["client_minutes.md"]:
            if mid not in self.client_minutes:
                return httpx.Response(409, json={"detail": "这条记录还没有对客纪要，先点『重新整理』"})
            return httpx.Response(200, text=self.client_minutes[mid], headers={"content-type": "text/markdown"})
        if tail == ["ppt"] and method == "GET":
            return httpx.Response(200, json={"plan": self.ppt_plans.get(mid), "generated_at": None})
        if tail == ["ppt"] and method == "POST":
            self.ppt_plans[mid] = {"slides": [{"kind": "cover", "title": "汇报", "bullets": []}], "warnings": []}
            return httpx.Response(200, json={"plan": self.ppt_plans[mid], "generated_at": "2026-11-16 12:00:00"})
        if tail == ["minutes.pptx"]:
            if mid not in self.ppt_plans:
                return httpx.Response(409, json={"detail": "还没生成 PPT，先点『生成』"})
            return httpx.Response(200, content=b"PK\x03\x04fake-pptx", headers={
                "content-type": "application/vnd.openxmlformats-officedocument.presentationml.presentation"})
        if tail == ["finish"]:
            m["status"] = "transcribing"
            return httpx.Response(200, json={"status": "transcribing"})
        if tail == ["audio"] and method == "GET":
            return httpx.Response(200, content=self.audio, headers={"content-type": "audio/mpeg"})
        if tail == ["audio"]:
            request.read()
            if self.on_audio is not None:
                self.on_audio(mid)
            if self.upload_fail:
                return httpx.Response(500, json={"detail": "录音存盘失败"})
            m["has_audio"] = True
            return httpx.Response(200, json={"ok": True, "received_chunks": 1, "share_state": "private"})
        if tail == ["debrief"]:
            if self.rerun == "timeout":
                raise httpx.ReadTimeout("read timed out", request=request)
            if self.rerun == "connect":
                raise httpx.ConnectError("down", request=request)
            m["status"] = "failed" if self.rerun == "failed" else "analyzed"
            if self.rerun == "failed":
                m["fail_reason"] = "模型没回话"
            return httpx.Response(200, json=m)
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
             brain: FakeBrain | None = None, peers: dict | None = None, peer_transport=None):
    """建一个绑着沙箱的应用。回 (app, fake)。给了 `brain` 就连这个假的明言大脑（不给 = 测试断网那一份，连不上）。
    `peers` / `peer_transport`：同机另几家的网页版进程（2026-11-08 只有一个网址）；不给 = 只有这一家。"""
    from bll.config import data_root
    from web.server.app import create_app

    data_root().mkdir(parents=True, exist_ok=True)
    write_auth_yaml()
    fake = fake or FakeGlassAuth(users={"czzs": FakeUser("pw", name="张三")})
    # 收件箱后台核对缺省关（同电脑版 conftest 关 `inbox_board.AUTO`）：几十条既有的网页用例不平白多起一条线程
    conf = {"session": {"secure_cookie": True}, "inbox": {"auto": False}}
    for section, values in (settings or {}).items():
        conf.setdefault(section, {}).update(values)
    app = create_app(company=company, glassauth_transport=fake.transport(), settings=conf, serve_frontend=False,
                     brain_transport=brain.transport() if brain is not None else None,
                     peers=peers or {}, peer_transport=peer_transport)
    return app, fake


def login(client, username: str = "czzs", password: str = "pw", company: str = ""):
    """登录一次：回响应；成功后 client 的 cookie 里有会话，`csrf` 在响应 JSON 里。`company`：挑过的那一家（能进几家的号）。"""
    body = {"username": username, "password": password}
    if company:
        body["company"] = company
    return client.post("/api/login", json=body, headers={"X-Requested-With": "brain-web"})
