# -*- coding: utf-8 -*-
"""网页版的订单文件夹「不公开」（2026-12-08，`bll/store/order_private.py`）。

钉的是：新建那一扇摆「不公开」、勾上建出来只有自己看得见；文件夹交回能不能改、改成什么；建的人能改成不公开、
同事（管理员也算）列不出、进不去、改不了；主人改回公开之后同事又看得见；新建文件夹那几格（整理页 / 首页 / 审单）多一格勾选框。
"""

from __future__ import annotations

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


def _client(app, username):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, "pw")
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


@pytest.fixture
def app():
    fake = testing.FakeGlassAuth(users={"czzs": testing.FakeUser("pw", name="张三"),
                                        "czls": testing.FakeUser("pw", name="李四"),
                                        "boss": testing.FakeUser("pw", membership="admin", name="老板")})
    built, _fake = testing.make_app(fake)
    return built


def _listed(client):
    got = client.get("/api/resources/orders")
    assert got.status_code == 200, got.text
    return {int(c["key"]) for c in got.json().get("cards", []) if c.get("kind") == "folder" and c.get("key") is not None}


def test_a_private_folder_is_only_for_its_creator(app):
    zs, hz = _client(app, "czzs")
    assert zs.get("/api/resources/choices").json()["can_private"] is True
    made = zs.post("/api/resources/orders", json={"customer": "甲客户", "project_name": "私单", "private": True},
                   headers=hz)
    assert made.status_code == 200, made.text
    oid = made.json()["order_id"]
    public = zs.post("/api/resources/orders", json={"customer": "甲客户", "project_name": "公单"}, headers=hz).json()
    folder = zs.get(f"/api/resources/folder/{oid}").json()
    assert folder["privacy"] == {"private": True, "can_toggle": True}
    assert "不公开" in folder["meta"]
    assert oid in _listed(zs)

    for who in ("czls", "boss"):
        other, ho = _client(app, who)
        assert oid not in _listed(other) and public["order_id"] in _listed(other)
        assert other.get(f"/api/resources/folder/{oid}").status_code == 404
        assert other.post(f"/api/resources/orders/{oid}/private", json={"private": False}, headers=ho).status_code == 404
        # 别人建的公开文件夹：能看见，改不了
        got = other.get(f"/api/resources/folder/{public['order_id']}").json()
        assert got["privacy"] == {"private": False, "can_toggle": False}
        bad = other.post(f"/api/resources/orders/{public['order_id']}/private", json={"private": True}, headers=ho)
        assert bad.status_code == 400 and "只有建的人能改" in bad.json()["detail"]

    back = zs.post(f"/api/resources/orders/{oid}/private", json={"private": False}, headers=hz)
    assert back.status_code == 200 and back.json()["result"] == "已改成公开。"
    other, _ho = _client(app, "czls")
    assert oid in _listed(other)


def test_the_new_folder_form_carries_a_private_checkbox(app):
    zs, _hz = _client(app, "czzs")
    got = zs.get("/api/chat/files/folders", params={"mode": "new"})
    assert got.status_code == 200, got.text
    fields = got.json()["new"]["fields"]
    box = next(f for f in fields if f["key"] == "private")
    assert box["check"] is True and box["label"] == "不公开"
