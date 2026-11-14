# -*- coding: utf-8 -*-
"""网页版只有一个网址、按账号进各自的库（2026-11-08 用户：「现在网页版是通过域名分库的，我希望账号分库，不要分网站」）。

进程照旧一家一个（各连各的库），对外只有 `/brain/`：登录在哪一家的进程上都行，按账号该进的那家建会话；是另一家就把
账号服务的会话令牌交给那一家的进程（`/api/internal/adopt`，只认本机直连），由它自己换令牌、验签；nginx 按 cookie
`brain_company` 挑进程（`web/deploy/nginx_brain_web_map.conf`）。判据在 `web/server/peers.py` 与 `routers/account.py`。

另一家的进程在测试里起不来（数据盘根是整个进程一份），交会话那一下用假的 transport 接着；交过来的那一半（adopt）在本家这一个应用上真跑。
"""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from web.server import glassauth, peers, testing  # noqa: E402
from web.server.routers import account  # noqa: E402

HTTPS = "https://testserver"
LOCAL = ("127.0.0.1", 50000)
DEPLOY = ROOT / "web" / "deploy"


def _client(app, **kw) -> TestClient:
    return TestClient(app, base_url=HTTPS, **kw)


def _cookies(resp) -> dict:
    """这次响应设下的 cookie：{名字: 整行}。"""
    out = {}
    for line in resp.headers.get_list("set-cookie"):
        out[line.split("=", 1)[0]] = line
    return out


def _session_rows(app) -> int:
    with sqlite3.connect(str(app.state.brain.sessions.path)) as conn:
        return int(conn.execute("SELECT COUNT(*) FROM web_sessions").fetchone()[0])


class FakePeer:
    """另一家的网页版进程：只接 `/api/internal/adopt`，照真的那样拿会话令牌问账号服务、看是不是它这一家。"""

    def __init__(self, fake, company="mzy", *, down=False, refuse=""):
        self.fake, self.company, self.down, self.refuse = fake, company, down, refuse
        self.calls: list[tuple[str, dict]] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("refused", request=request)
        body = json.loads(request.content or b"{}")
        self.calls.append((str(request.url), body))
        if self.refuse:
            return httpx.Response(401, json={"detail": self.refuse})
        token = body.get("session_token") or ""
        name = self.fake.sessions.get(token)
        if name is None or self.fake.session_company.get(token) != self.company:
            return httpx.Response(401, json={"detail": glassauth.OTHER_COMPANY})
        return httpx.Response(200, json={"sid": "peer-sid", "cookie": f"brain_web_{self.company}", "max_age": 3600,
                                         "me": {"username": name, "company": self.company, "csrf": "peer-csrf"}})

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)


# ================================================================ 本家的号

def test_an_account_of_this_company_logs_in_here_and_gets_the_route_cookie():
    app, fake = testing.make_app()
    with _client(app) as client:
        resp = testing.login(client)
        assert resp.status_code == 200, resp.text
        assert client.get("/api/me").status_code == 200
    got = _cookies(resp)
    assert f"brain_web_{testing.COMPANY}" in got
    route = got[peers.ROUTE_COOKIE]
    assert route.startswith(f"{peers.ROUTE_COOKIE}={testing.COMPANY};")
    assert "httponly" in route.lower() and "secure" in route.lower() and "samesite=lax" in route.lower()
    # 登录不再点名这一家（按账号认）；只登了一次
    assert len(fake.logins) == 1 and "server_id" not in fake.logins[0]


def test_an_old_account_service_without_the_company_list_still_works():
    app, fake = testing.make_app()
    fake.no_companies = True
    with _client(app) as client:
        resp = testing.login(client)
    assert resp.status_code == 200, resp.text


def test_logout_drops_the_route_cookie_too():
    app, _fake = testing.make_app()
    with _client(app) as client:
        me = testing.login(client).json()
        out = client.post("/api/logout", headers={"X-CSRF-Token": me["csrf"]})
    got = _cookies(out)
    assert peers.ROUTE_COOKIE in got and 'max-age=0' in got[peers.ROUTE_COOKIE].lower()


# ================================================================ 另一家的号：交给那一家的进程

def test_an_account_of_another_company_is_handed_to_that_process():
    fake = testing.FakeGlassAuth(users={"mzy1": testing.FakeUser("pw", name="明一", company="mzy")})
    peer = FakePeer(fake)
    app, _ = testing.make_app(fake, peers={"mzy": 8661}, peer_transport=peer.transport())
    with _client(app) as client:
        resp = testing.login(client, "mzy1", "pw")
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"username": "mzy1", "company": "mzy", "csrf": "peer-csrf"}
    url, body = peer.calls[0]
    assert url == f"http://127.0.0.1:8661{peers.ADOPT_PATH}" and body["session_token"] in fake.sessions
    got = _cookies(resp)
    assert got["brain_web_mzy"].startswith("brain_web_mzy=peer-sid;")
    assert got[peers.ROUTE_COOKIE].startswith(f"{peers.ROUTE_COOKIE}=mzy;")
    assert f"brain_web_{testing.COMPANY}" not in got
    assert _session_rows(app) == 0   # 本家一个会话都没建


def test_the_other_process_being_down_says_so_and_logs_out():
    fake = testing.FakeGlassAuth(users={"mzy1": testing.FakeUser("pw", company="mzy")})
    peer = FakePeer(fake, down=True)
    app, _ = testing.make_app(fake, peers={"mzy": 8661}, peer_transport=peer.transport())
    with _client(app) as client:
        resp = testing.login(client, "mzy1", "pw")
    assert resp.status_code == 503 and resp.json()["detail"] == account.PEER_DOWN
    assert not fake.sessions and peers.ROUTE_COOKIE not in _cookies(resp)


def test_the_other_process_refusing_passes_its_reason_and_logs_out():
    fake = testing.FakeGlassAuth(users={"mzy1": testing.FakeUser("pw", company="mzy")})
    peer = FakePeer(fake, refuse="账号已停用")
    app, _ = testing.make_app(fake, peers={"mzy": 8661}, peer_transport=peer.transport())
    with _client(app) as client:
        resp = testing.login(client, "mzy1", "pw")
    assert resp.status_code == 401 and resp.json()["detail"] == "账号已停用"
    assert not fake.sessions


def test_a_request_already_routed_to_that_company_but_landing_here_is_a_missing_map_line():
    """浏览器带着 brain_company=mzy、请求却还落在 jxqc：nginx 那份 map 里没有 mzy。不交会话（交了也进不去，只会来回登录）。"""
    fake = testing.FakeGlassAuth(users={"mzy1": testing.FakeUser("pw", company="mzy")})
    peer = FakePeer(fake)
    app, _ = testing.make_app(fake, peers={"mzy": 8661}, peer_transport=peer.transport())
    with _client(app, cookies={peers.ROUTE_COOKIE: "mzy"}) as client:
        resp = testing.login(client, "mzy1", "pw")
    assert resp.status_code == 401 and resp.json()["detail"] == account.NOT_ROUTED
    assert not peer.calls and not fake.sessions


def test_a_company_without_a_web_process_is_said_plainly():
    fake = testing.FakeGlassAuth(users={"other": testing.FakeUser("pw", company="abc")})
    app, _ = testing.make_app(fake, peers={"mzy": 8661})
    with _client(app) as client:
        resp = testing.login(client, "other", "pw")
    assert resp.status_code == 401 and resp.json()["detail"] == account.NO_WEB
    assert not fake.sessions


# ================================================================ 能进几家的号先挑一家

def test_an_account_with_several_web_companies_chooses_first():
    """明之言内部号（all_companies，2026-11-14 起只剩李瀚文）：能进几家的号先交回 choose 让人挑。"""
    fake = testing.FakeGlassAuth(
        users={"mzylyc": testing.FakeUser("pw", name="内部", company="mzy", all_companies=True)})
    peer = FakePeer(fake)
    app, _ = testing.make_app(fake, peers={"mzy": 8661}, peer_transport=peer.transport())
    with _client(app) as client:
        first = testing.login(client, "mzylyc", "pw")
        assert first.status_code == 200, first.text
        # 默认那家排第一；名字是账号服务名册里的
        assert first.json() == {"choose": [{"company": "mzy", "name": "明之言测试版"},
                                           {"company": "jxqc", "name": "锦绣前程"}]}
        assert not fake.sessions and not _cookies(first)
        here = testing.login(client, "mzylyc", "pw", company="jxqc")
        assert here.status_code == 200 and here.json()["company"] == "jxqc"
        assert fake.logins[-1]["server_id"] == "jxqc"
    with _client(app) as client:
        there = testing.login(client, "mzylyc", "pw", company="mzy")
    assert there.status_code == 200 and there.json()["company"] == "mzy"
    assert fake.logins[-1]["server_id"] == "mzy" and peer.calls


def test_choosing_a_company_without_a_web_process_or_access_is_refused():
    fake = testing.FakeGlassAuth(users={"czzs": testing.FakeUser("pw")})
    app, _ = testing.make_app(fake, peers={"mzy": 8661}, peer_transport=FakePeer(fake).transport())
    with _client(app) as client:
        nope = testing.login(client, "czzs", "pw", company="xyz")
        denied = testing.login(client, "czzs", "pw", company="mzy")
    assert nope.status_code == 401 and nope.json()["detail"] == account.UNKNOWN_COMPANY
    assert denied.status_code == 401 and denied.json()["detail"] == "这个账号没有该公司的访问权限"
    assert len(fake.logins) == 1   # 认不得的那家连账号服务都不问


def test_only_one_of_two_companies_has_the_web_version():
    """默认那家没开网页版、另一家开了：不用挑，点名开了的那家再登一次（内部号才有的情形）。"""
    fake = testing.FakeGlassAuth(users={"x1": testing.FakeUser("pw", company="mzy", all_companies=True)})
    app, _ = testing.make_app(fake)
    with _client(app) as client:
        resp = testing.login(client, "x1", "pw")
    assert resp.status_code == 200 and resp.json()["company"] == "jxqc"
    assert [b.get("server_id") for b in fake.logins] == [None, "jxqc"]
    assert len(fake.sessions) == 1


# ================================================================ 交过来的那一半：只认本机直连、自己验

def _jx_session(fake, username="czzs", company=testing.COMPANY) -> str:
    token = f"tok-{username}-{company}"
    fake.sessions[token] = username
    fake.session_company[token] = company
    return token


def test_adopt_builds_a_session_here_after_checking_with_the_account_service():
    app, fake = testing.make_app()
    token = _jx_session(fake)
    with _client(app, client=LOCAL) as client:
        resp = client.post("/api/internal/adopt", json={"session_token": token})
        assert resp.status_code == 200, resp.text
        got = resp.json()
        assert got["cookie"] == f"brain_web_{testing.COMPANY}" and got["max_age"] > 0
        assert got["me"]["username"] == "czzs" and got["me"]["company"] == testing.COMPANY
        client.cookies.set(got["cookie"], got["sid"])
        assert client.get("/api/me").json()["username"] == "czzs"
    assert fake.profile_calls == 1   # 自己向账号服务换的令牌


def test_adopt_only_answers_direct_local_calls():
    app, fake = testing.make_app()
    token = _jx_session(fake)
    with _client(app) as client:   # TestClient 缺省的来源地址不是回环
        far = client.post("/api/internal/adopt", json={"session_token": token})
    with _client(app, client=LOCAL) as client:
        proxied = client.post("/api/internal/adopt", json={"session_token": token},
                              headers={"X-Forwarded-For": "1.2.3.4"})
        real_ip = client.post("/api/internal/adopt", json={"session_token": token}, headers={"X-Real-IP": "1.2.3.4"})
    for resp in (far, proxied, real_ip):
        assert resp.status_code == 403 and resp.json()["detail"] == account.NOT_LOCAL
    assert fake.profile_calls == 0 and _session_rows(app) == 0


def test_adopt_refuses_a_session_of_another_company_or_a_dead_one():
    app, fake = testing.make_app()
    fake.users["mzy1"] = testing.FakeUser("pw", company="mzy")
    other = _jx_session(fake, "mzy1", "mzy")
    with _client(app, client=LOCAL) as client:
        wrong = client.post("/api/internal/adopt", json={"session_token": other})
        dead = client.post("/api/internal/adopt", json={"session_token": "nope"})
    assert wrong.status_code == 401 and wrong.json()["detail"] == glassauth.OTHER_COMPANY
    assert dead.status_code == 401
    assert _session_rows(app) == 0


# ================================================================ 同机还有哪几家

def test_discover_reads_the_port_files_next_to_this_data_root(tmp_path):
    for sid, text in (("jxqc", "BRAIN_WEB_PORT=8660\n"), ("mzy", "BRAIN_WEB_PORT=8661"), ("Bad.Name", "BRAIN_WEB_PORT=8662"),
                      ("noport", "OTHER=1"), ("lowport", "BRAIN_WEB_PORT=80")):
        (tmp_path / sid / "web").mkdir(parents=True)
        (tmp_path / sid / "web" / "port.env").write_text(text, encoding="utf-8")
    (tmp_path / "empty").mkdir()
    assert peers.discover(tmp_path) == {"jxqc": 8660, "mzy": 8661}
    assert peers.clean(peers.discover(tmp_path), "jxqc") == {"mzy": 8661}
    assert peers.discover(None) == {}       # 没设 SCAN_ROOT（测试、单独起的进程）就只有本家
    assert peers.discover(tmp_path / "missing") == {}


def test_boot_points_discovery_at_the_parent_of_the_data_root(tmp_path, monkeypatch):
    import bll.config as cfg
    from web.server import boot

    root = tmp_path / "data" / "jxqc"
    root.mkdir(parents=True)
    # configure_process 换数据盘根、关掉电脑版专有的后台活（那几个开关测试里本来就关着）；数据盘根放回原样
    monkeypatch.setattr(cfg, "_data_root", cfg._data_root)
    monkeypatch.setattr(peers, "SCAN_ROOT", None)
    boot.configure_process(root)
    assert peers.SCAN_ROOT == root.parent


# ================================================================ 部署那几份对得上

def test_every_process_mounts_at_the_one_address():
    unit = (DEPLOY / "brain-web@.service").read_text(encoding="utf-8")
    assert "--root-path /brain " in unit and "/brain/%i" not in unit


def test_nginx_routes_by_the_same_cookie_the_server_sets():
    snippet = (DEPLOY / "nginx_brain_web.conf").read_text(encoding="utf-8")
    mapping = (DEPLOY / "nginx_brain_web_map.conf").read_text(encoding="utf-8")
    assert f"map $cookie_{peers.ROUTE_COOKIE} $brain_web_port" in mapping
    lines = dict(re.findall(r"^\s+(\w+)\s+(\d+);", mapping, re.M))
    assert lines["default"] == lines["jxqc"] == "8660" and lines["mzy"] == "8661"
    # 只许逐家列：cookie 不许直接拼进端口
    assert "$cookie_" not in snippet
    blocks = re.findall(r"location [^{]*\{(.*?)\n\}", snippet, re.S)
    passing = [b for b in blocks if "proxy_pass" in b]
    assert len(passing) == 2
    for block in passing:
        assert "proxy_pass http://127.0.0.1:$brain_web_port;" in block
        assert "rewrite ^/brain/(.*)$ /$1 break;" in block
        # 只认本机直连的几条靠「没有这个头」认人（手机服务端的 /api/bridge/ 也是）
        assert "proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;" in block
    assert "location ^~ /brain/api/internal/ { return 404; }" in snippet
    # 老网址跳到 /brain/
    assert re.search(r"location ~ \^/brain/\(jxqc\|mzy\)\(/\|\$\) \{ return 301 /brain/; \}", snippet)
    assert "8660" not in snippet and "8661" not in snippet


def test_deploy_scripts_install_the_map_and_check_through_nginx():
    publish = (DEPLOY / "publish_web.sh").read_text(encoding="utf-8")
    first = (DEPLOY / "first_install.sh").read_text(encoding="utf-8")
    assert "/etc/nginx/conf.d/brain_web_map.conf" in publish and "/etc/nginx/conf.d/brain_web_map.conf" in first
    assert "/etc/systemd/system/brain-web@.service" in publish and "daemon-reload" in publish
    assert f"-b {peers.ROUTE_COOKIE}=$sid https://106.15.230.133/brain/api/health" in publish
    assert f"-b {peers.ROUTE_COOKIE}=$sid https://106.15.230.133/brain/api/health" in first
    assert "/brain/$sid/" not in publish + first


# ================================================================ 前端

def test_the_login_page_lets_a_several_company_account_pick_one():
    client = ROOT / "web" / "client" / "src"
    session = (client / "session.ts").read_text(encoding="utf-8")
    page = (client / "pages" / "LoginPage.vue").read_text(encoding="utf-8")
    assert "'choose' in got" in session and "company ? { username, password, company }" in session
    # 登出整页刷新：下一个登录的可能是另一家的人
    assert "window.location.reload()" in session.split("export async function logout", 1)[1].split("export", 1)[0]
    assert "submit(c.company)" in page and "zh.result.companiesFor" in page
