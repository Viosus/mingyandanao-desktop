# -*- coding: utf-8 -*-
"""网页版侧栏「权限管理」那一页（2026-11-02，`web/server/routers/access.py`；电脑版 activity/access_activity 同一份 bll）。

- 只给用公司账号登录的本厂管理员：侧栏那一项只对他们摆；别人进来接口一律 403 照实说一句；
- 人员一人一行：那六格勾选框照 `access_admin.switches_of`，管理员恒全有；「能看到的文件夹」那一格照 `scope_text` 写；
- 保存只发这个人在页上真改过的那几格，套在账号服务此刻那一份上——别的管理员同时改过的格子不被这边读进来的旧值冲掉；
  一个人没存成不拦其余的人；
- 文件夹那一段：自动认的与指定的两格；「指定相关的人」整份换掉指定的人、记更改记录；库里没有的单不写。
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


def _client(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, resp.json()["csrf"]


def _app():
    app, fake = testing.make_app()
    fake.users["czadm"] = testing.FakeUser("pw9", membership="admin", name="管理员", caps=None)
    fake.users["czls"] = testing.FakeUser("pw2", name="李四", caps=(), people=("u:czls=李四", "u:czzs"))
    fake.users["czzs"].name = "张三"
    return app, fake


def _seed_folders():
    from bll.store import db

    conn = db.connect()
    try:
        mine = conn.execute("INSERT INTO orders(order_no, customer, project_name) VALUES('JX1','甲','一号楼')").lastrowid
        lost = conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX2','乙')").lastrowid
        conn.execute("INSERT INTO change_log(actor, action, entity_kind, order_id) VALUES(?,?,?,?)",
                     ("czzs@网页", "create_order", "order", mine))
        conn.execute("INSERT INTO change_log(actor, action, entity_kind, order_id) VALUES(?,?,?,?)",
                     ("王五-erp-extension", "import_file", "file", mine))
        conn.commit()
        return int(mine), int(lost)
    finally:
        conn.close()


def _member(state, username):
    return next(m for m in state["members"] if m["username"] == username)


def test_only_the_factory_admin_gets_the_page():
    app, _fake = _app()
    admin, _c1 = _client(app, "czadm", "pw9")
    plain, _c2 = _client(app)
    with admin, plain:
        assert [i["key"] for i in admin.get("/api/shell").json()["admin"]] == ["access"]
        assert plain.get("/api/shell").json()["admin"] == []
        r = plain.get("/api/access")
        assert r.status_code == 403 and r.json()["detail"] == "这个账号不是本厂管理员。"
        csrf = _c2
        assert plain.post("/api/access/save", json={}, headers={"X-CSRF-Token": csrf}).status_code == 403
        assert plain.post("/api/access/assign", json={"ids": [1]}, headers={"X-CSRF-Token": csrf}).status_code == 403
        # 设置页那块「维护权限」挪进了这一页（同电脑版 2026-11-01）
        assert plain.get("/api/caps/members").status_code == 404


def test_people_rows_switches_and_scope_text():
    from bll.auth import access_admin

    app, _fake = _app()
    mine, lost = _seed_folders()
    admin, _c = _client(app, "czadm", "pw9")
    with admin:
        got = admin.get("/api/access").json()
    assert got["member_columns"] == list(access_admin.member_columns())
    assert got["switch_keys"] == [k for k, _zh in access_admin.switch_columns()]
    assert [s["label"] for s in got["segments"]] == ["人员", "文件夹"]
    boss = _member(got, "czadm")
    assert boss["fixed"] and boss["scope_text"] == "全部"
    assert boss["switches"] == {"kb": True, "rules": True, "confirmed": False, "kb.edit": True, "rules.edit": True,
                                "kb.review": True}
    zs = _member(got, "czzs")
    assert zs["scope"] is None and zs["scope_text"] == "全部" and zs["switches"]["kb.edit"] is True
    ls = _member(got, "czls")
    assert ls["scope"] == ["u:czzs"] and ls["scope_text"] == "自己 + 张三"
    assert ls["switches"]["kb.edit"] is False and ls["switches"]["kb"] is True
    labels = [p["label"] for p in got["people"]]
    assert "王五" in labels, "更改记录里出现过、没有账号的人也能挑"
    assert got["people_note"] == access_admin.members_note(len(got["members"]), len(got["people"]))
    rows = {r["id"]: r for r in got["folders"]}
    assert rows[mine]["order_no"] == "JX1" and rows[mine]["auto_text"] == "张三、王五" and not rows[mine]["unknown"]
    assert rows[lost]["auto_text"] == "" and rows[lost]["unknown"]
    assert got["folder_note"] == "共 2 个文件夹，其中 1 个认不出和谁相关。"
    assert got["texts"]["scope_some"] == access_admin.SCOPE_SOME


def test_save_sends_only_what_this_page_changed():
    app, fake = _app()
    admin, csrf = _client(app, "czadm", "pw9")
    with admin:
        got = admin.get("/api/access").json()
        before = [{"username": m["username"], "switches": m["switches"], "scope": m["scope"]} for m in got["members"]]
        after = [dict(b, switches=dict(b["switches"])) for b in before]
        ls = next(a for a in after if a["username"] == "czls")
        ls["switches"]["rules"] = False                  # 看不到 AI 规则
        ls["switches"]["kb.review"] = True
        zs = next(a for a in after if a["username"] == "czzs")
        zs["scope"] = []                                 # 只看自己的
        # 别的管理员同时给李四勾了「只看收集完全」：这边读进来的是旧的，不许冲掉
        fake.users["czls"].limits = ("orders.confirmed_only",)
        saved = admin.post("/api/access/save", json={"before": before, "after": after},
                           headers={"X-CSRF-Token": csrf}).json()
        assert saved["people_note"] == "已保存 2 人的权限。"
        assert set(fake.users["czls"].limits) == {"orders.confirmed_only", "rules.hidden"}
        assert set(fake.users["czls"].caps) == {"kb.review"}
        assert fake.users["czzs"].people == ("u:czzs=张三",)
        assert _member(saved, "czzs")["scope_text"] == "只看自己的"
        sent = {a["username"]: a for a in fake.assigns}
        assert set(sent) == {"czls", "czzs"} and "scope" not in sent["czls"] and set(sent["czzs"]) == {"username", "scope"}
        again = admin.post("/api/access/save", json={"before": before, "after": before},
                           headers={"X-CSRF-Token": csrf}).json()
        assert again["people_note"] == "没有改动。"


def test_one_failure_does_not_block_the_rest_and_admins_are_left_alone():
    app, fake = _app()
    fake.refuse.add("czzs")
    admin, csrf = _client(app, "czadm", "pw9")
    with admin:
        got = admin.get("/api/access").json()
        before = [{"username": m["username"], "switches": m["switches"], "scope": m["scope"]} for m in got["members"]]
        after = [dict(b, switches=dict(b["switches"], kb=False)) for b in before]
        saved = admin.post("/api/access/save", json={"before": before, "after": after},
                           headers={"X-CSRF-Token": csrf}).json()
    assert saved["people_note"] == "已保存 1 人的权限。\nczzs：不认得的人：n:谁"
    assert "kb.hidden" in fake.users["czls"].limits
    assert "czadm" not in {a["username"] for a in fake.assigns}, "管理员那几行不发"


def test_assign_people_to_folders_and_record_it():
    from bll.store import db

    app, _fake = _app()
    mine, lost = _seed_folders()
    admin, csrf = _client(app, "czadm", "pw9")
    with admin:
        got = admin.post("/api/access/assign", json={"ids": [lost, 99999], "people": ["u:czls", "bad'key"]},
                         headers={"X-CSRF-Token": csrf}).json()
        assert got["folder_note"] == "已改 1 个文件夹的相关的人。"
        row = next(r for r in got["folders"] if r["id"] == lost)
        assert row["manual"] == ["u:czls"] and row["manual_text"] == "李四" and not row["unknown"]
        conn = db.connect()
        try:
            logged = conn.execute("SELECT field, new_value FROM change_log WHERE order_id = ? AND action = 'update_order_field'",
                                  (lost,)).fetchall()
            assert [(r["field"], r["new_value"]) for r in logged] == [("相关的人", "李四")]
            assert conn.execute("SELECT COUNT(*) FROM form_drafts WHERE order_id = 99999").fetchone()[0] == 0
        finally:
            conn.close()
        cleared = admin.post("/api/access/assign", json={"ids": [lost], "people": []},
                             headers={"X-CSRF-Token": csrf}).json()
        assert next(r for r in cleared["folders"] if r["id"] == lost)["unknown"]
        r = admin.post("/api/access/assign", json={"ids": []}, headers={"X-CSRF-Token": csrf})
        assert r.status_code == 400 and r.json()["detail"] == "没有改动。"


def test_people_half_still_shows_when_the_db_is_away(monkeypatch):
    from bll.store import db
    from bll.store.dbapi import DbUnavailable

    app, _fake = _app()
    admin, _c = _client(app, "czadm", "pw9")
    with admin:
        def _down(*_a, **_k):
            raise DbUnavailable("连不上公司数据库")

        monkeypatch.setattr(db, "connect", _down)
        got = admin.get("/api/access").json()
    assert got["folders"] is None and got["folder_note"] == "连不上公司数据库"
    assert {m["username"] for m in got["members"]} >= {"czadm", "czzs", "czls"}


def test_ask_ai_on_the_two_tables_uses_the_desktop_labels():
    app, _fake = _app()
    mine, _lost = _seed_folders()
    admin, csrf = _client(app, "czadm", "pw9")
    with admin:
        got = admin.post("/api/chat/ask-text", json={"kind": "accounts", "rows": [{"name": "李四"}]},
                         headers={"X-CSRF-Token": csrf}).json()
        assert got["text"] == "关于账号李四，帮我看看有没有问题？"
        got = admin.post("/api/chat/ask-text", json={"kind": "folders", "ids": [mine]},
                         headers={"X-CSRF-Token": csrf}).json()
        assert got["text"] == "关于订单号JX1，帮我看看有没有问题？"
