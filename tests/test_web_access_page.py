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
    assert [s["label"] for s in got["segments"]] == ["人员", "岗位", "文件夹", "车间"]
    boss = _member(got, "czadm")
    assert boss["fixed"] and boss["scope_text"] == "全部"
    # 管理员：三个「看 / 只看」开关里只有「只看收集完全」不勾，维护权限（`caps.CAPS`，几项由 bll 说了算）恒全有
    assert boss["switches"] == {k: (k != "confirmed") for k in got["switch_keys"]}
    assert {"kb", "rules", "confirmed", "kb.edit", "rules.edit", "kb.review"} <= set(got["switch_keys"])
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


# ---------------------------------------------------------------- 岗位（2026-11-02，`bll/auth/features` + `access_admin` 岗位那一段）

def test_roles_are_listed_created_changed_assigned_and_deleted():
    from bll.auth import access_admin, features

    app, fake = _app()
    admin, csrf = _client(app, "czadm", "pw9")
    h = {"X-CSRF-Token": csrf}
    with admin:
        got = admin.get("/api/access").json()
        assert got["role_columns"] == list(access_admin.ROLE_COLUMNS) == ["岗位", "能用的功能", "人数"]
        assert [r["name"] for r in got["roles"]] == ["营运", "销售", "外协人员", "生产线"], "账号服务种的缺省四个"
        outsourcer = next(r for r in got["roles"] if r["name"] == "外协人员")
        assert outsourcer["text"] == "资源" and not outsourcer["all"] and "orders.export" in outsourcer["granted"]
        assert next(r for r in got["roles"] if r["name"] == "营运")["text"] == access_admin.ROLE_ALL
        assert [c["label"] for c in got["role_choices"]] == [access_admin.ROLE_NONE, "营运", "销售", "外协人员", "生产线"]
        assert [p["key"] for p in got["catalog"]] == [p.key for p in features.PAGES]
        assert got["always"] == sorted(features.ALWAYS) and got["role_note"] == "共 4 个岗位。"
        assert got["member_columns"][3] == "岗位"
        assert _member(got, "czadm")["role_text"] == access_admin.SCOPE_ALL and _member(got, "czls")["role_text"] == access_admin.ROLE_NONE
        assert _member(got, "czls")["role"] is None
        assert got["texts"]["role_new"] == access_admin.ROLE_NEW and got["texts"]["role_delete"] == access_admin.ROLE_DELETE

        # 新建：勾了资源整页 + 首页的「订单文件夹」→ 存成 home / home.folders / orders.*（照目录先后收，`features.compact`）
        keys = ["orders", *features.PAGE_BY_KEY["orders"].sub_keys, "home", "home.folders"]
        made = admin.post("/api/access/roles", json={"name": "制图", "keys": keys}, headers=h).json()
        assert made["role_note"] == "已新建岗位「制图」。"
        new = next(r for r in made["roles"] if r["name"] == "制图")
        assert new["features"] == ["home", "home.folders", "orders.*"] and not new["builtin"]
        assert new["text"] == "首页（1 项）、资源" and new["count"] == 0
        sent = fake.role_calls[-1]
        assert sent[0] == "POST" and sent[1]["name"] == "制图" and sent[1]["features"] == ["home", "home.folders", "orders.*"]
        # 名字空着不建（那一句是 bll 的）
        assert admin.post("/api/access/roles", json={"name": "  ", "keys": keys}, headers=h).json()["role_note"] == access_admin.ROLE_NAME_EMPTY
        # 账号服务拒绝（重名）照它那一句说
        assert admin.post("/api/access/roles", json={"name": "营运", "keys": keys}, headers=h).json()["role_note"] == "已经有一个叫「营运」的岗位"

        # 改：只发改了的那几格（只改名就只发名）；一格没改说「没有改动」
        changed = admin.put(f"/api/access/roles/{new['id']}", json={"name": "制图员", "keys": keys}, headers=h).json()
        assert changed["role_note"] == "已保存岗位「制图员」。"
        sent = fake.role_calls[-1]
        assert sent[:2] == ("PUT", new["id"]) and sent[2]["name"] == "制图员" and "features" not in sent[2]
        again = admin.put(f"/api/access/roles/{new['id']}", json={"name": "制图员", "keys": keys}, headers=h).json()
        assert again["role_note"] == access_admin.NO_CHANGE
        fewer = admin.put(f"/api/access/roles/{new['id']}", json={"name": "制图员", "keys": ["orders", "orders.import"]}, headers=h).json()
        sent = fake.role_calls[-1]
        assert sent[:2] == ("PUT", new["id"]) and sent[2]["features"] == ["orders", "orders.import"] and "name" not in sent[2]
        assert next(r for r in fewer["roles"] if r["id"] == new["id"])["text"] == "资源（1 项）"
        assert admin.put("/api/access/roles/999", json={"name": "x", "keys": []}, headers=h).json()["role_note"] == access_admin.ROLE_NONE_SELECTED

        # 给李四这个岗位：人员那一段「保存」只发改过的那一格（`role`）
        state = fewer
        before = [{"username": m["username"], "switches": m["switches"], "scope": m["scope"], "role": m["role"]} for m in state["members"]]
        after = [dict(b) for b in before]
        next(a for a in after if a["username"] == "czls")["role"] = new["id"]
        saved = admin.post("/api/access/save", json={"before": before, "after": after}, headers=h).json()
        assert saved["people_note"] == "已保存 1 人的权限。"
        assert fake.users["czls"].role == new["id"] and fake.assigns[-1] == {"username": "czls", "role": new["id"]}
        assert _member(saved, "czls")["role"] == new["id"] and _member(saved, "czls")["role_text"] == "制图员"
        assert next(r for r in saved["roles"] if r["id"] == new["id"])["count"] == 1
        assert "czadm" not in {a["username"] for a in fake.assigns}, "管理员那几行不发"

        # 上面还有人：删不了，账号服务那一句照说；清掉李四的岗位再删就成了
        refused = admin.delete(f"/api/access/roles/{new['id']}", headers=h).json()
        assert refused["role_note"] == "「制图员」上还有 1 个人，没有删" and any(r["id"] == new["id"] for r in refused["roles"])
        before2 = [{"username": m["username"], "switches": m["switches"], "scope": m["scope"], "role": m["role"]} for m in refused["members"]]
        after2 = [dict(b, role=None if b["username"] == "czls" else b["role"]) for b in before2]
        cleared = admin.post("/api/access/save", json={"before": before2, "after": after2}, headers=h).json()
        assert fake.users["czls"].role is None and _member(cleared, "czls")["role_text"] == access_admin.ROLE_NONE
        gone = admin.delete(f"/api/access/roles/{new['id']}", headers=h).json()
        assert gone["role_note"] == "已删除岗位「制图员」。" and not any(r["id"] == new["id"] for r in gone["roles"])
        assert admin.delete("/api/access/roles/999", headers=h).json()["role_note"] == access_admin.ROLE_NONE_SELECTED


def test_roles_need_the_factory_admin_and_the_session_check():
    app, _fake = _app()
    plain, csrf = _client(app)
    with plain:
        r = plain.post("/api/access/roles", json={"name": "x", "keys": []}, headers={"X-CSRF-Token": csrf})
        assert r.status_code == 403 and r.json()["detail"] == "这个账号不是本厂管理员。"
        assert plain.delete("/api/access/roles/1", headers={"X-CSRF-Token": csrf}).status_code == 403
        assert plain.put("/api/access/roles/1", json={"name": "x", "keys": []}).status_code == 403, "没带会话校验"


def test_a_person_given_a_role_gets_it_in_the_token_after_refresh():
    """改了岗位的人下次换令牌才生效（同能力 / 限制）：「刷新配置」之后 /api/shell 就按岗位摆。"""
    app, fake = _app()
    admin, csrf = _client(app, "czadm", "pw9")
    ls, ls_csrf = _client(app, "czls", "pw2")
    with admin, ls:
        assert ls.get("/api/shell").json()["role"] == ""
        got = admin.get("/api/access").json()
        outsourcer = next(r for r in got["roles"] if r["name"] == "外协人员")
        before = [{"username": m["username"], "switches": m["switches"], "scope": m["scope"], "role": m["role"]} for m in got["members"]]
        after = [dict(b, role=outsourcer["id"] if b["username"] == "czls" else b["role"]) for b in before]
        admin.post("/api/access/save", json={"before": before, "after": after}, headers={"X-CSRF-Token": csrf})
        assert ls.get("/api/shell").json()["role"] == "", "换令牌之前照旧"
        assert ls.post("/api/account/refresh", headers={"X-CSRF-Token": ls_csrf}).status_code == 200
        shell = ls.get("/api/shell").json()
        assert shell["role"] == "外协人员" and shell["first_page"] == "orders"
        assert [i["key"] for s in shell["nav"] for i in s["items"]] == ["orders"]
        assert ls.get("/api/format/meta").status_code == 403


# ---------------------------------------------------------------- 新建账号（2026-11-02，`outsource_admin.register_account`）

def test_register_is_for_the_factory_admin_only():
    app, fake = _app()
    plain, csrf = _client(app)
    with plain:
        r = plain.post("/api/access/register", json={"username": "czxm", "name": "小明"}, headers={"X-CSRF-Token": csrf})
        assert r.status_code == 403 and r.json()["detail"] == "这个账号不是本厂管理员。"
        assert plain.post("/api/access/register", json={"username": "czxm", "name": "小明"}).status_code == 403, "没带会话校验"
    assert fake.registers == [] and "czxm" not in fake.users


def test_register_creates_the_account_and_returns_the_fresh_state():
    from bll.auth import outsource_admin

    app, fake = _app()
    admin, csrf = _client(app, "czadm", "pw9")
    h = {"X-CSRF-Token": csrf}
    with admin:
        got = admin.get("/api/access").json()
        reg = got["register"]
        assert reg["title"] == outsource_admin.REGISTER_TITLE and reg["ok"] == outsource_admin.REGISTER_OK
        assert reg["fields"] == dict(outsource_admin.REGISTER_FIELDS)
        assert [m["label"] for m in reg["memberships"]] == ["普通", "高级"]
        outsourcer = next(r for r in got["roles"] if r["name"] == "外协人员")
        made = admin.post("/api/access/register", json={"username": "czxm", "name": "小明", "membership": "pro",
                                                         "role_id": outsourcer["id"], "password": ""}, headers=h).json()
        assert made["ok"] is True and made["password"]
        assert made["said"] == outsource_admin.REGISTERED_SAID.format(username="czxm", password=made["password"])
        assert fake.registers[-1] == {"username": "czxm", "name": "小明", "membership": "pro", "role_id": outsourcer["id"]}
        state = made["state"]
        assert state["people_note"] == made["said"], "人员那一段的结果行就是那一句"
        new = _member(state, "czxm")
        assert new["name"] == "小明" and new["membership_label"] == "高级" and new["role_text"] == "外协人员"
        assert next(r for r in state["roles"] if r["id"] == outsourcer["id"])["count"] == 1
        # 自己给的密码照用；不分岗位的不带 role_id
        again = admin.post("/api/access/register", json={"username": "czxh", "name": "小红", "password": "abcdef1"},
                           headers=h).json()
        assert again["ok"] and again["password"] == "abcdef1" and again["said"].endswith("初始密码 abcdef1。")
        assert fake.registers[-1] == {"username": "czxh", "name": "小红", "membership": "basic", "password": "abcdef1"}
    # 建出来的账号拿那个密码登得进
    newbie, _c = _client(app, "czxm", made["password"])
    newbie.close()


def test_register_refusal_comes_back_with_the_reason_and_no_state():
    app, fake = _app()
    admin, csrf = _client(app, "czadm", "pw9")
    with admin:
        got = admin.post("/api/access/register", json={"username": "czzs", "name": "张三"},
                         headers={"X-CSRF-Token": csrf}).json()
    assert got == {"ok": False, "said": "账号 czzs 已经有人用了", "password": "", "state": None}
    assert fake.users["czzs"].password == "pw", "重了的账号一个字都不动"


# ---------------------------------------------------------------- 车间（2026-12-09，同电脑版第四段）

def test_the_shop_segment_lists_accounts_and_saves_only_what_changed():
    from bll.shop import store
    from bll.store import db

    app, _fake = _app()
    conn = db.connect()
    try:
        store.save_steps(conn, ["切割", "钢化"])
        store.crew_set(conn, "temper", name="钢化工", steps=["钢化"], by="czadm")
        conn.commit()
    finally:
        conn.close()
    admin, csrf = _client(app, "czadm", "pw9")
    plain, csrf2 = _client(app)
    with admin, plain:
        got = admin.get("/api/access").json()
        assert got["shop_columns"] == ["账号", "姓名", "岗位", "排单", "停用"]
        rows = {r["username"]: r for r in got["shop"]["rows"]}
        assert {"temper", "czadm", "czzs"} <= set(rows)
        assert rows["temper"]["listed"] and rows["temper"]["steps"] == ["钢化"]
        assert rows["czadm"]["admin"] and not rows["czzs"]["listed"]
        assert got["shop"]["steps"] == ["切割", "钢化"] and got["shop_note"].endswith("个排单的人。")
        r = admin.post("/api/access/shop", headers={"X-CSRF-Token": csrf},
                       json={"changes": [{"username": "czzs", "name": "张三", "role": "planner", "steps": ["切割"]}]})
        assert r.status_code == 200, r.text
        assert r.json()["shop_note"] == "张三：排单，切割。"
        assert plain.post("/api/access/shop", headers={"X-CSRF-Token": csrf2},
                          json={"changes": [{"username": "czzs", "steps": []}]}).status_code == 403
    conn = db.connect()
    try:
        crew = {m.username: m for m in store.crew(conn)}
    finally:
        conn.close()
    assert set(crew) == {"temper", "czzs"} and crew["czzs"].role == store.ROLE_PLANNER and crew["czzs"].steps == ["切割"]
