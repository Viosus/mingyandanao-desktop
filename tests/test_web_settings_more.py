# -*- coding: utf-8 -*-
"""网页版设置：维护权限（管理员给本公司的人分配）与头像（2026-10-26 网页版第 1 期）。

维护权限那两次请求走电脑版同一个 bll/auth/caps_admin（用这一次请求的人的会话令牌、经这个进程连账号服务的那个口）；
头像走 bll/avatar（按公司 + 账号存，摆正、裁方、缩到 256）。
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


def test_admin_lists_and_assigns_caps_like_the_desktop():
    app, fake = testing.make_app()
    fake.users["czadm"] = testing.FakeUser("pw9", membership="admin", name="管理员", caps=None)
    admin, csrf = _client(app, "czadm", "pw9")
    plain, _c = _client(app)
    with admin, plain:
        got = admin.get("/api/caps/members").json()
        assert got["columns"][:3] == ["账号", "姓名", "等级"] and len(got["columns"]) == 3 + len(got["caps"])
        assert got["result"] == f"共 {len(got['members'])} 人。"
        me = next(m for m in got["members"] if m["username"] == "czzs")
        assert me["caps"] == ["kb.edit"] and not me["fixed"]
        none = admin.post("/api/caps", json={"changes": []}, headers={"X-CSRF-Token": csrf}).json()
        assert none["result"] == "没有改动。"
        saved = admin.post("/api/caps", json={"changes": [{"username": "czzs", "caps": ["kb.edit", "kb.review"]}]},
                           headers={"X-CSRF-Token": csrf}).json()
        assert saved["result"] == "已保存 1 人的权限。"
        assert next(m for m in saved["members"] if m["username"] == "czzs")["caps"] == ["kb.edit", "kb.review"]
        denied = plain.get("/api/caps/members").json()
        assert denied["members"] is None and denied["result"] == "该功能仅运营管理账号可用"
        assert plain.get("/api/me").json()["can_admin"] is False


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
