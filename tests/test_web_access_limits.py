# -*- coding: utf-8 -*-
"""网页版也认权限管理设的那几样（2026-11-01，`bll/auth/limits.py`、`bll/store/folder_people.py`）：

- 看不到公司知识库 / AI 规则的人：侧栏知识库那几段不摆、那几个接口 403 照实说一句；看得见的人照常；
- 有文件夹范围的人：资源页只列和他相关的文件夹（过滤与电脑版同一份 bll，网页版不另写）。
零联网：假账号服务（`web.server.testing`）。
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


def _client(app, username, password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, resp.json()["csrf"]


def test_hidden_knowledge_segments_and_endpoints():
    app, fake = testing.make_app()
    fake.users["czkb"] = testing.FakeUser("pw", name="看不到知识库", limits=("kb.hidden",))
    fake.users["czrl"] = testing.FakeUser("pw", name="看不到规则", limits=("rules.hidden",))
    kb_off, _c1 = _client(app, "czkb")
    rules_off, _c2 = _client(app, "czrl")
    free, _c3 = _client(app, "czzs")
    with kb_off, rules_off, free:
        segs = [s["key"] for s in kb_off.get("/api/shell").json()["knowledge_segments"]]
        assert segs == ["normalize", "skills", "memory"]
        segs = [s["key"] for s in rules_off.get("/api/shell").json()["knowledge_segments"]]
        assert segs == ["pages", "industry", "memory"]
        assert len(free.get("/api/shell").json()["knowledge_segments"]) == 5

        r = kb_off.get("/api/knowledge/pages", params={"tab": "pages"})
        assert r.status_code == 403 and r.json()["detail"] == "这个账号看不到公司知识库。"
        assert kb_off.get("/api/knowledge/pages", params={"tab": "industry"}).status_code == 403
        assert kb_off.get("/api/knowledge/normalize").status_code == 200
        r = rules_off.get("/api/knowledge/normalize")
        assert r.status_code == 403 and r.json()["detail"] == "这个账号看不到 AI 规则。"
        assert rules_off.get("/api/knowledge/pages", params={"tab": "skills"}).status_code == 403
        assert rules_off.get("/api/knowledge/editor", params={"tab": "skills"}).status_code == 403
        assert free.get("/api/knowledge/normalize").status_code == 200


def test_scoped_user_sees_only_related_folders():
    from bll.store import db

    app, fake = testing.make_app()
    fake.users["czsc"] = testing.FakeUser("pw", name="销售乙", people=("u:czsc=销售乙",))
    conn = db.connect()
    try:
        mine = conn.execute("INSERT INTO orders(order_no, customer) VALUES('JXMINE','甲')").lastrowid
        other = conn.execute("INSERT INTO orders(order_no, customer) VALUES('JXOTHER','乙')").lastrowid
        conn.execute("INSERT INTO change_log(actor, action, entity_kind, order_id) VALUES(?,?,?,?)",
                     ("销售乙（czsc）-erp-extension", "import_file", "file", mine))
        conn.execute("INSERT INTO change_log(actor, action, entity_kind, order_id) VALUES(?,?,?,?)",
                     ("czzs@网页", "create_order", "order", other))
        conn.commit()
    finally:
        conn.close()
    scoped, _c = _client(app, "czsc")
    free, _c2 = _client(app, "czzs")
    with scoped, free:
        got = scoped.get("/api/resources/orders").json()
        assert {r["order_no"] for r in got["rows"]} == {"JXMINE"}, got
        got = free.get("/api/resources/orders").json()
        assert {"JXMINE", "JXOTHER"} <= {r["order_no"] for r in got["rows"]}


def test_hidden_rules_cannot_write_inbox_rules_on_the_web():
    app, fake = testing.make_app()
    fake.users["czrl"] = testing.FakeUser("pw", name="看不到规则", limits=("rules.hidden",))
    client, csrf = _client(app, "czrl")
    with client:
        r = client.get("/api/inbox-items")
        assert r.status_code == 403 and r.json()["detail"] == "这个账号看不到 AI 规则。"
        r = client.post("/api/inbox/1/say", json={"text": "封胶没收到不算缺"}, headers={"X-CSRF-Token": csrf})
        assert r.status_code == 403
    from bll.inbox import actions

    assert actions.RULES_HIDDEN_SAID == "这个账号看不到 AI 规则。"

