# -*- coding: utf-8 -*-
"""自动更新带登录令牌（2026-11-08 安全评估：下载页改成登录才能下）。

只发给账号服务那台主机、没登录就不带；安装包那边回 401 / 403 说人话。
"""
from __future__ import annotations

import hashlib

import httpx
import pytest

from bll.auth import service as auth_service
from bll.update import client

ORIGIN = "http://106.15.230.133"


@pytest.fixture
def seen(monkeypatch):
    monkeypatch.setattr(client, "_origin", lambda cfg=None: (ORIGIN, ""))
    monkeypatch.setattr(auth_service, "read_credential", lambda cfg=None: {"session_token": "tok-123"})
    got = []
    return got


def _transport(seen, status=200, body=b'{"a": 1}'):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), request.headers.get("x-token")))
        return httpx.Response(status, content=body, headers={"content-length": str(len(body))})
    return httpx.MockTransport(handler)


def test_requests_to_our_own_host_carry_the_session_token(seen):
    doc, why = client.fetch_manifest(f"{ORIGIN}/erpf/ERPF-latest.json?t=1", transport=_transport(seen))
    assert doc == {"a": 1} and why == ""
    assert seen[-1][1] == "tok-123"


@pytest.mark.parametrize("url", [
    "http://106.15.230.133.evil.test/erpf/ERPF-latest.json",
    "http://106.15.230.133:8080/erpf/ERPF-latest.json",
    "https://elsewhere.test/erpf/ERPF-latest.json",
])
def test_other_hosts_never_get_the_token(seen, url):
    client.fetch_manifest(url, transport=_transport(seen))
    assert seen[-1][1] is None


def test_no_login_means_no_token(seen, monkeypatch):
    monkeypatch.setattr(auth_service, "read_credential", lambda cfg=None: {})
    client.fetch_manifest(f"{ORIGIN}/erpf/ERPF-latest.json", transport=_transport(seen))
    assert seen[-1][1] is None


def test_a_broken_credential_reader_means_no_token(seen, monkeypatch):
    def boom(cfg=None):
        raise OSError("disk")
    monkeypatch.setattr(auth_service, "read_credential", boom)
    client.fetch_manifest(f"{ORIGIN}/erpf/ERPF-latest.json", transport=_transport(seen))
    assert seen[-1][1] is None


def test_the_installer_download_carries_the_token_and_checks_the_hash(seen, tmp_path):
    body = b"x" * 1000
    dest, why = client.download(f"{ORIGIN}/erpf/ERPF-Setup-9.9.9.exe", tmp_path / "s.exe", size=len(body),
                                sha256=hashlib.sha256(body).hexdigest(), transport=_transport(seen, body=body))
    assert why == "" and dest.read_bytes() == body
    assert seen[-1][1] == "tok-123"


@pytest.mark.parametrize("status,said", [(401, client.SAID_NOT_LOGGED_IN), (403, client.SAID_FORBIDDEN),
                                         (404, client.SAID_NO_MANIFEST)])
def test_refusals_are_said_in_words(seen, tmp_path, status, said):
    _, why = client.download(f"{ORIGIN}/erpf/ERPF-Setup-9.9.9.exe", tmp_path / "s.exe", size=3, sha256="0" * 64,
                             transport=_transport(seen, status=status, body=b"no"))
    assert why == said
    _, why = client.fetch_manifest(f"{ORIGIN}/erpf/ERPF-latest.json", transport=_transport(seen, status=status))
    assert why == said


def test_the_user_agent_reports_the_version(seen):
    from bll.version import VERSION

    got = []

    def handler(request: httpx.Request) -> httpx.Response:
        got.append(request.headers.get("user-agent"))
        return httpx.Response(200, content=b"{}")
    client.fetch_manifest(f"{ORIGIN}/erpf/ERPF-latest.json", transport=httpx.MockTransport(handler))
    assert got == [f"ERPF/{VERSION}"]
