# -*- coding: utf-8 -*-
"""换令牌、取私有配置时报上这一版的版本号（2026-12-15，`bll/auth/service.session_headers`）。

由来：用户 2026-12-15 给明之言设了电脑版最低版本（「最低版本设成30，每次更新一版就往后一版」，账号服务那边
`D:\\GlassApp\\server\\client_floor.py`）。账号服务换令牌、下发私有配置时也查版本：不报版本号它只认登录那一刻记下的，
登录之后自动升级上来的电脑版会被当成老版本拦下。

锁：带着会话去账号服务的三条路（换令牌 `/api/auth/profile`、「刷新配置」、登录后取配置）每一次都带
`X-Token` 与 `X-Client-Version`（= `bll.version.VERSION`）。零联网：注入 httpx.MockTransport。
"""

from __future__ import annotations

import httpx
import pytest

from bll.auth import service
from bll.auth.provision import login_and_provision, refresh_provision
from bll.auth.tokens import sign_gls1
from bll.version import VERSION
from tests.test_auth_review_fixes import (  # noqa: F401 - home 是夹具
    _SECRET,
    _auth_yaml,
    _future,
    _stub_other_validators,
    _write_cred,
    home,
)


@pytest.fixture
def signed_in(home, monkeypatch):  # noqa: F811
    """`home` 那份账号配置再打开鉴权（不打开是单机模式，换令牌那条路根本不敲服务器）。"""
    conf = dict(service.load_auth_config(), enabled=True)
    monkeypatch.setattr(service, "load_auth_config", lambda: dict(conf))
    return home


def _recording_server():
    """记下每一次请求的路径与那两个头；配置与令牌照真的样子回。"""
    seen: list[tuple[str, str | None, str | None]] = []
    gls1 = sign_gls1(_SECRET, "张三", "basic", "jxqc", _future())
    bodies = {"/erpf-private/auth.yaml": _auth_yaml(),
              "/erpf-private/db.yaml": "engine: mysql\n",
              "/erpf-private/oss.yaml": "enabled: true\n",
              "/erpf-private/llm.yaml": "text: {}\n"}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        seen.append((path, request.headers.get("X-Token"), request.headers.get("X-Client-Version")))
        if path == "/api/auth/login":
            return httpx.Response(200, json={"token": "s" * 40, "profile": {"server_token": gls1}})
        if path == "/api/auth/profile":
            return httpx.Response(200, json={"profile": {"server_token": gls1}})
        if path in bodies:
            return httpx.Response(200, text=bodies[path])
        return httpx.Response(404)

    return httpx.MockTransport(handler), seen


def test_session_headers_carry_the_version():
    assert service.session_headers("t" * 40) == {"X-Token": "t" * 40, "X-Client-Version": VERSION}


def test_token_refresh_reports_the_version(signed_in):
    _write_cred(signed_in, token=sign_gls1(_SECRET, "张三", "basic", "jxqc", _future()))
    transport, seen = _recording_server()
    assert service.refresh_token(transport=transport) == (True, "")
    assert seen == [("/api/auth/profile", "s" * 40, VERSION)]


def test_refresh_provision_reports_the_version_on_every_request(signed_in, monkeypatch):
    _stub_other_validators(monkeypatch)
    _write_cred(signed_in, token=sign_gls1(_SECRET, "张三", "basic", "jxqc", _future()))
    transport, seen = _recording_server()
    ok, _lines = refresh_provision(transport=transport)
    assert ok
    paths = [p for p, _t, _v in seen]
    assert "/erpf-private/auth.yaml" in paths and "/api/auth/profile" in paths
    assert all(t == "s" * 40 and v == VERSION for _p, t, v in seen), seen


def test_login_fetches_report_the_version(signed_in, monkeypatch):
    _stub_other_validators(monkeypatch)
    transport, seen = _recording_server()
    ok, _lines, sid = login_and_provision("zhang3", "pw", transport=transport)
    assert ok and sid == "jxqc"
    fetches = [(t, v) for p, t, v in seen if p.startswith("/erpf-private/")]
    assert fetches and all(t == "s" * 40 and v == VERSION for t, v in fetches), seen
