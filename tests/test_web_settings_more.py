# -*- coding: utf-8 -*-
"""网页版设置：头像（2026-10-26 网页版第 1 期）。

头像走 bll/avatar（按公司 + 账号存，摆正、裁方、缩到 256）。维护权限那一块 2026-11-02 挪进了侧栏「权限管理」
（同电脑版 2026-11-01），测试在 tests/test_web_access_page.py。
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from web.server import testing  # noqa: E402

HTTPS = "https://testserver"


def _client(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, resp.json()["csrf"]


def test_avatar_is_per_person_and_can_be_cleared():
    from PIL import Image

    app, fake = testing.make_app()
    fake.users["czls"] = testing.FakeUser("pw2", name="李四")
    buf = io.BytesIO()
    Image.new("RGB", (640, 320), (200, 30, 30)).save(buf, format="PNG")
    me, csrf = _client(app)
    other, _c = _client(app, "czls", "pw2")
    with me, other:
        assert me.get("/api/avatar").status_code == 404 and me.get("/api/me").json()["avatar"] is False
        bad = me.put("/api/avatar", content=b"not an image", headers={"X-CSRF-Token": csrf})
        assert bad.status_code == 400 and bad.json()["detail"] == "没换成头像：这不是能读的图片。"
        ok = me.put("/api/avatar", content=buf.getvalue(), headers={"X-CSRF-Token": csrf}).json()
        assert ok["result"] == "头像换好了。"
        got = me.get("/api/avatar")
        assert got.status_code == 200 and got.headers["content-type"] == "image/png"
        assert Image.open(io.BytesIO(got.content)).size == (256, 256)
        assert me.get("/api/me").json()["avatar"] is True
        assert other.get("/api/avatar").status_code == 404, "按账号存，别人看不到我的"
        cleared = me.delete("/api/avatar", headers={"X-CSRF-Token": csrf}).json()
        assert cleared["result"] == "已恢复默认头像。" and me.get("/api/avatar").status_code == 404
