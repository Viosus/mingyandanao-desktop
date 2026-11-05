# -*- coding: utf-8 -*-
"""网页版登录把浏览器的地址转交给账号服务（2026-11-04 安全评估 A4）。

账号服务按来源地址锁登录（`D:\\GlassApp\\server\\login_guard.py`），而网页版服务是从本机调它的——不转交的话，
所有人的登录都算在 127.0.0.1 一个计数里，错满一次阈值全员被锁。服务只听 127.0.0.1、前面是 nginx：
取 `X-Forwarded-For` 的**最后一段**（nginx 的 `$proxy_add_x_forwarded_for` 加在末尾；前面几段浏览器自己能写）。
账号服务回 429（锁着）时，那一句照转给浏览器。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

import httpx  # noqa: E402

from web.server import glassauth  # noqa: E402
from web.server.routers.account import _client_ip  # noqa: E402


def _req(host, **headers):
    return type("R", (), {"client": type("C", (), {"host": host})(), "headers": headers})()


def test_behind_nginx_the_last_forwarded_hop_is_the_browser():
    assert _client_ip(_req("127.0.0.1", **{"x-forwarded-for": "6.6.6.6, 1.1.1.1"})) == "1.1.1.1"


def test_a_direct_peer_is_taken_as_is():
    assert _client_ip(_req("8.8.8.8", **{"x-forwarded-for": "1.1.1.1"})) == "8.8.8.8"


def test_login_forwards_the_address_and_passes_a_lock_message_through():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["ip"] = request.headers.get("x-real-ip")
        return httpx.Response(429, json={"detail": "登录失败次数太多，这个账号暂时锁住了（还要约 15 分钟）。"})

    glass = glassauth.GlassAuth({"base_url": "http://127.0.0.1:8630", "cloud_secret": "s", "server_id": "jxqc"},
                                "jxqc", transport=httpx.MockTransport(handler))
    with pytest.raises(glassauth.AuthFailed) as err:
        glass.login("czzs", "pw", "1.1.1.1")
    assert seen["ip"] == "1.1.1.1"
    assert "锁住" in str(err.value)
