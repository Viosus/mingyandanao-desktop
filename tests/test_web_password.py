# -*- coding: utf-8 -*-
"""网页版：改密码、初始密码那一句、权限管理页的等级下拉与重置密码（2026-11-26，`bll/auth/password.py`、`bll/auth/access_admin.py`）。

用户：「每个公司的管理员可以用权限分发新账号，并且重置密码为一个固定格式。但是注意，管理员没法分发管理员账号，
管理员没法观测到用户自己改的密码，用户也需要有办法改写密码。」拍板：统一 123456、不强制改但告诉人、等级能在普通 / 高级之间改。

锁：
- 用初始密码登录：`/api/me` 的 `password_initial` 为真、「账号与权限」多一行「密码」（同电脑版那一句）；用自己的密码登录没有那一行；
  换令牌（`/api/account/refresh`）时跟着账号服务换；
- `POST /api/account/password`：成了清掉会话上那一位（「密码」那一行没了）、交回那一句、账号服务那边别处的会话下线；没成 400 照那一句说、
  密码一个字不改；两次不一样当场拦、不去问账号服务；
- `POST /api/access/reset-password`：先交回那一问（问题 + 对象名），带 confirm 才重置；管理员那几行不发请求；不是管理员 403；
- 等级：`POST /api/access/save` 的 `membership` 只发改过的、只在普通 / 高级之间改；管理员那几行是名字不是下拉。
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
from tests.every_row import every_row

HTTPS = "https://testserver"


def _client(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, resp.json()["csrf"], resp.json()


def _app():
    app, fake = testing.make_app()
    fake.users["czadm"] = testing.FakeUser("pw9", membership="admin", name="管理员", caps=None)
    fake.users["czadm2"] = testing.FakeUser("pw8", membership="admin", name="副管理员", caps=None)
    fake.users["czls"] = testing.FakeUser(testing.INITIAL_PASSWORD, membership="basic", name="李四", caps=())
    return app, fake


def _rows(me) -> dict:
    return {label: value for label, value in me["rows"]}


# ---------------------------------------------------------------- 初始密码那一句

def test_logging_in_with_the_initial_password_says_so():
    from bll.auth import password

    app, _fake = _app()
    ls, _csrf, me = _client(app, "czls", testing.INITIAL_PASSWORD)
    zs, _c2, me2 = _client(app)
    with ls, zs:
        assert me["password_initial"] is True
        assert _rows(me)[password.INITIAL_ROW] == password.INITIAL_SAID
        assert me["password"]["initial_said"] == password.INITIAL_SAID
        assert [f["label"] for f in me["password"]["fields"]] == [zh for _k, zh in password.FIELDS]
        again = ls.get("/api/me").json()
        assert again["password_initial"] is True and password.INITIAL_ROW in _rows(again)
        assert me2["password_initial"] is False and password.INITIAL_ROW not in _rows(me2)


def test_refreshing_follows_the_account_service():
    from bll.auth import password

    app, fake = _app()
    zs, csrf, _me = _client(app)
    with zs:
        fake.users["czzs"].password = testing.INITIAL_PASSWORD        # 管理员在别处重置过（会话没下线的假设）
        got = zs.post("/api/account/refresh", headers={"X-CSRF-Token": csrf}).json()
        assert got["password_initial"] is True and password.INITIAL_ROW in _rows(got)
        fake.users["czzs"].password = "MyOwn99"
        got = zs.post("/api/account/refresh", headers={"X-CSRF-Token": csrf}).json()
        assert got["password_initial"] is False


# ---------------------------------------------------------------- 改密码

def _change(client, csrf, old, new, again=None):
    return client.post("/api/account/password", headers={"X-CSRF-Token": csrf},
                       json={"old_password": old, "new_password": new, "again": new if again is None else again})


def test_changing_the_password_clears_the_flag_and_logs_out_elsewhere():
    from bll.auth import password

    app, fake = _app()
    other, _c0, _m0 = _client(app, "czls", testing.INITIAL_PASSWORD)
    ls, csrf, _me = _client(app, "czls", testing.INITIAL_PASSWORD)
    with ls, other:
        r = _change(ls, csrf, testing.INITIAL_PASSWORD, "abc12345")
        assert r.status_code == 200, r.text
        assert r.json()["said"] == password.CHANGED and "abc12345" not in r.text
        assert r.json()["me"]["password_initial"] is False
        assert password.INITIAL_ROW not in _rows(ls.get("/api/me").json())
        assert fake.users["czls"].password == "abc12345"
        assert fake.password_calls == [("czls", "change")]
        assert list(fake.sessions.values()).count("czls") == 1      # 账号服务那边只留着这一个会话


@every_row("old, new, again, said", [
    ("wrong!", "abc12345", None, "原密码不对。"),
    ("pw", "12345", None, "新密码至少 6 位。"),
    ("pw", testing.INITIAL_PASSWORD, None, "新密码不能是初始密码。"),
])
def test_refused_changes_say_why_and_change_nothing(old, new, again, said):
    app, fake = _app()
    zs, csrf, _me = _client(app)
    with zs:
        r = _change(zs, csrf, old, new, again)
        assert r.status_code == 400 and r.json()["detail"] == said
        assert fake.users["czzs"].password == "pw"


def test_mismatched_new_passwords_never_reach_the_account_service():
    from bll.auth import password

    app, fake = _app()
    zs, csrf, _me = _client(app)
    with zs:
        r = _change(zs, csrf, "pw", "abc12345", "abc12346")
        assert r.status_code == 400 and r.json()["detail"] == password.MISMATCH
        assert fake.password_calls == []


def test_changing_needs_the_csrf_token():
    app, _fake = _app()
    zs, _csrf, _me = _client(app)
    with zs:
        r = zs.post("/api/account/password", json={"old_password": "pw", "new_password": "abcdefg", "again": "abcdefg"})
        assert r.status_code == 403


# ---------------------------------------------------------------- 重置密码

def _reset(client, csrf, username, confirm=False):
    body = {"username": username, "confirm": True} if confirm else {"username": username}
    return client.post("/api/access/reset-password", headers={"X-CSRF-Token": csrf}, json=body)


def test_reset_asks_first_then_resets_to_the_initial_password():
    from bll.auth import access_admin

    app, fake = _app()
    admin, csrf, _me = _client(app, "czadm", "pw9")
    with admin:
        ask = _reset(admin, csrf, "czzs").json()
        assert ask["ask"] == access_admin.RESET_ASK.format(name="张三（czzs）")
        assert ask["confirm"] == access_admin.RESET_BTN
        assert fake.password_calls == [] and fake.users["czzs"].password == "pw"
        done = _reset(admin, csrf, "czzs", confirm=True).json()
        assert done["ok"] is True and done["said"] == "已把张三（czzs）的密码重置成 123456。"
        assert fake.users["czzs"].password == testing.INITIAL_PASSWORD
        texts = admin.get("/api/access").json()["texts"]
        assert texts["reset"] == access_admin.RESET_BTN


def test_admins_are_not_reset_and_non_admins_cannot_reset():
    from bll.auth import access_admin

    app, fake = _app()
    admin, csrf, _me = _client(app, "czadm", "pw9")
    plain, csrf2, _m2 = _client(app)
    with admin, plain:
        r = _reset(admin, csrf, "czadm2", confirm=True)
        assert r.status_code == 400 and r.json()["detail"] == access_admin.RESET_ADMIN
        r = _reset(admin, csrf, "nobody", confirm=True)
        assert r.status_code == 400 and r.json()["detail"] == access_admin.NO_PERSON_SELECTED
        assert _reset(plain, csrf2, "czls", confirm=True).status_code == 403
        assert fake.password_calls == []


# ---------------------------------------------------------------- 等级

def _pack(members, **change):
    out = []
    for m in members:
        if m["fixed"]:
            continue
        e = {"username": m["username"], "switches": m["switches"], "scope": m["scope"], "role": m["role"],
             "membership": m["membership"]}
        e.update(change.get(m["username"], {}))
        out.append(e)
    return out


def test_membership_is_editable_between_basic_and_pro_only():
    app, fake = _app()
    admin, csrf, _me = _client(app, "czadm", "pw9")
    with admin:
        got = admin.get("/api/access").json()
        assert got["memberships"] == [{"key": "basic", "label": "普通"}, {"key": "pro", "label": "高级"}]
        by = {m["username"]: m for m in got["members"]}
        assert by["czadm"]["editable_membership"] is False and by["czadm"]["membership_label"] == "管理"
        assert by["czls"]["editable_membership"] is True and by["czls"]["membership"] == "basic"
        saved = admin.post("/api/access/save", headers={"X-CSRF-Token": csrf},
                           json={"before": _pack(got["members"]),
                                 "after": _pack(got["members"], czls={"membership": "pro"})}).json()
        assert saved["people_note"] == "已保存 1 人的权限。"
        assert fake.users["czls"].membership == "pro"
        assert fake.assigns[-1] == {"username": "czls", "membership": "pro"}
        assert {m["username"]: m for m in saved["members"]}["czls"]["membership_label"] == "高级"
        # 改成管理员：bll 那一道就不发，账号服务也拒
        n = len(fake.assigns)
        admin.post("/api/access/save", headers={"X-CSRF-Token": csrf},
                   json={"before": _pack(saved["members"]),
                         "after": _pack(saved["members"], czls={"membership": "admin"})})
        assert len(fake.assigns) == n and fake.users["czls"].membership == "pro"


def test_old_pages_without_the_membership_field_change_nothing():
    app, fake = _app()
    admin, csrf, _me = _client(app, "czadm", "pw9")
    with admin:
        got = admin.get("/api/access").json()
        old = [{k: v for k, v in e.items() if k != "membership"} for e in _pack(got["members"])]
        saved = admin.post("/api/access/save", headers={"X-CSRF-Token": csrf},
                           json={"before": old, "after": old}).json()
        assert saved["people_note"] == "没有改动。" and fake.assigns == []
