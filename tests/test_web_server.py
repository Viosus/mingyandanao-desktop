# -*- coding: utf-8 -*-
"""网页版服务端第 0 期（2026-10-26）：启动检查、登录与会话、CSRF、请求上下文、换令牌、外观偏好、外壳数据、后台任务。

账号服务是假的（`web/server/testing.FakeGlassAuth`），但令牌用同一把密钥真签、服务端真验；数据盘根、库、模型都是 conftest 的沙箱。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

import yaml  # noqa: E402
from fastapi import Depends  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from bll import context  # noqa: E402
from web.server import glassauth, settings as web_settings, testing  # noqa: E402
from web.server.deps import WebUser, current_user  # noqa: E402
from web.server.sessions import hash_sid  # noqa: E402

HTTPS = "https://testserver"


def _client(app) -> TestClient:
    return TestClient(app, base_url=HTTPS)


def _logged_in(app, username="czzs", password="pw"):
    client = _client(app)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, resp.json()


# ================================================================ 参数与启动

def test_code_defaults_equal_the_template():
    raw = yaml.safe_load(web_settings.TEMPLATE.read_text(encoding="utf-8"))
    assert raw == web_settings.DEFAULTS


def test_font_scales_match_the_desktop_settings_page():
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from activity.settings_activity import _FONT_SCALES   # noqa: PLC0415

    assert tuple(web_settings.FONT_SCALES) == tuple(_FONT_SCALES)


def test_settings_clamp_bad_values():
    got = web_settings.normalize({"jobs": {"heavy_workers": 999, "light_workers": "x"},
                                  "session": {"idle_hours": float("nan")}})
    assert got["jobs"]["heavy_workers"] == 8
    assert got["jobs"]["light_workers"] == web_settings.DEFAULTS["jobs"]["light_workers"]
    assert got["session"]["idle_hours"] == web_settings.DEFAULTS["session"]["idle_hours"]


def test_refuses_to_start_without_an_enabled_auth_yaml():
    from bll.config import data_root
    from web.server.app import create_app

    data_root().mkdir(parents=True, exist_ok=True)
    testing.write_auth_yaml(enabled=False)
    with pytest.raises(RuntimeError, match="单机"):
        create_app(serve_frontend=False)


def test_refuses_to_start_for_another_company():
    with pytest.raises(RuntimeError, match="mzy"):
        testing.make_app(company="mzy")


def test_refuses_to_start_when_the_data_root_is_missing(monkeypatch, tmp_path):
    import bll.config as cfg_mod
    from web.server.app import create_app

    monkeypatch.setattr(cfg_mod, "_data_root", lambda: tmp_path / "没有")
    with pytest.raises(RuntimeError, match="不存在"):
        create_app(serve_frontend=False)
    assert not (tmp_path / "没有").exists()


def test_health_needs_no_login():
    app, _fake = testing.make_app()
    with _client(app) as client:
        got = client.get("/api/health").json()
    assert got["ok"] and got["company"] == testing.COMPANY


# ================================================================ 登录

def test_login_needs_the_web_header():
    app, _fake = testing.make_app()
    with _client(app) as client:
        resp = client.post("/api/login", json={"username": "czzs", "password": "pw"})
    assert resp.status_code == 400


def test_login_sets_a_strict_cookie_and_reports_who():
    app, fake = testing.make_app()
    with _client(app) as client:
        resp = testing.login(client)
        assert resp.status_code == 200, resp.text
        me = resp.json()
        cookie = resp.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=lax" in cookie
    assert me["username"] == "czzs" and me["name"] == "张三"
    assert me["can_see_price"] is True and me["can_admin"] is False
    assert me["caps"] == ["kb.edit"] and me["csrf"]
    body = fake.logins[-1]
    assert body["client"] == "web" and body["client_version"]


def test_wrong_password_and_disabled_account_say_why():
    app, fake = testing.make_app()
    fake.users["tingyong"] = testing.FakeUser("pw", disabled=True)
    with _client(app) as client:
        bad = testing.login(client, "czzs", "nope")
        off = testing.login(client, "tingyong", "pw")
    assert bad.status_code == 401 and "错误" in bad.json()["detail"]
    assert off.status_code == 401 and off.json()["detail"] == "账号已停用"


def test_an_account_of_a_company_without_the_web_version_cannot_log_in():
    """2026-11-08 起只有一个网址：登录先不点名公司，按账号认。这个号只进得了 mzy，而同机没有 mzy 的网页版进程。"""
    fake = testing.FakeGlassAuth(users={"mzy1": testing.FakeUser("pw", company="mzy")})
    app, _ = testing.make_app(fake)
    with _client(app) as client:
        resp = testing.login(client, "mzy1", "pw")
    assert resp.status_code == 401 and resp.json()["detail"] == "你的账号所属的公司还没开通网页版。"
    assert "server_id" not in fake.logins[-1]
    assert not fake.sessions   # 账号服务那边开出来的会话没用上，登出了


def test_an_account_whose_default_is_another_company_can_still_log_in_here():
    """明之言内部那几个号：默认是 mzy、也准进 jxqc。同机只有 jxqc 的网页版时就进 jxqc：点名 jxqc 再登一次。"""
    fake = testing.FakeGlassAuth(users={"mzylyc": testing.FakeUser("pw", company="mzy", also=("jxqc",))})
    app, _ = testing.make_app(fake)
    with _client(app) as client:
        resp = testing.login(client, "mzylyc", "pw")
        assert resp.status_code == 200, resp.text
        # 换令牌（「刷新配置」）也照这次会话选定的那家，不退回默认那家
        again = client.post("/api/account/refresh", headers={"X-CSRF-Token": resp.json()["csrf"]})
        assert again.status_code == 200, again.text
    assert fake.logins[-1]["server_id"] == testing.COMPANY


def test_a_token_for_the_wrong_company_is_still_refused():
    """账号服务没照点名的那家签（老版本、配错了）时，网页版自己那道闸照拦。"""
    fake = testing.FakeGlassAuth(users={"mzy1": testing.FakeUser("pw", company="mzy", also=("jxqc",))})
    fake.token_for = lambda username, company="": testing.FakeGlassAuth.token_for(fake, username, "mzy")
    app, _ = testing.make_app(fake)
    with _client(app) as client:
        resp = testing.login(client, "mzy1", "pw")
    assert resp.status_code == 401 and resp.json()["detail"] == glassauth.OTHER_COMPANY


def test_account_service_down_says_so():
    app, fake = testing.make_app()
    fake.down = True
    with _client(app) as client:
        resp = testing.login(client)
    assert resp.status_code == 401 and resp.json()["detail"] == glassauth.UNREACHABLE


def test_login_rate_limit():
    app, _fake = testing.make_app(settings={"auth": {"login_max_attempts": 3, "login_window_s": 60}})
    with _client(app) as client:
        codes = [testing.login(client, "czzs", "nope").status_code for _ in range(4)]
    assert codes[:3] == [401, 401, 401] and codes[3] == 429


# ================================================================ 会话、CSRF、上下文

def test_requests_without_a_session_are_rejected():
    app, _fake = testing.make_app()
    with _client(app) as client:
        assert client.get("/api/me").status_code == 401
        assert client.get("/api/shell").status_code == 401


def test_writes_need_the_csrf_token():
    app, _fake = testing.make_app()
    client, me = _logged_in(app)
    with client:
        assert client.put("/api/prefs", json={"theme": "dark"}).status_code == 403
        ok = client.put("/api/prefs", json={"theme": "dark"}, headers={"X-CSRF-Token": me["csrf"]})
        assert ok.status_code == 200 and ok.json()["theme"] == "dark"


def test_logout_ends_the_session():
    app, fake = testing.make_app()
    client, me = _logged_in(app)
    with client:
        assert client.post("/api/logout", headers={"X-CSRF-Token": me["csrf"]}).status_code == 200
        assert client.get("/api/me").status_code == 401
    assert not fake.sessions, "账号服务那边的会话也登出了"


def test_the_request_context_is_this_user_in_sync_endpoints_and_nobody_otherwise():
    app, fake = testing.make_app()
    fake.users["czls"] = testing.FakeUser("pw2", membership="basic", name="李四")

    @app.get("/api/_whoami")
    def _whoami(user: WebUser = Depends(current_user)) -> dict:
        from bll.auth.service import can_see_price, current_identity
        from bll.store.changelog import actor_name

        return {"ctx": context.current().username, "ident": current_identity().username,
                "actor": actor_name(), "price": can_see_price()}

    @app.get("/api/_anon")
    def _anon() -> dict:
        ctx = context.current()
        return {"ctx": ctx.username if ctx else None}

    a, _ = _logged_in(app, "czzs", "pw")
    b, _ = _logged_in(app, "czls", "pw2")
    with a, b:
        got_a = a.get("/api/_whoami").json()
        got_b = b.get("/api/_whoami").json()
        anon = _client(app).get("/api/_anon").json()
    assert got_a == {"ctx": "czzs", "ident": "czzs", "actor": "czzs@网页", "price": True}
    assert got_b == {"ctx": "czls", "ident": "czls", "actor": "czls@网页", "price": False}
    assert anon == {"ctx": None}
    assert context.current() is None


def test_token_is_refreshed_after_the_interval_and_revocation_takes_effect():
    app, fake = testing.make_app()
    client, _me = _logged_in(app)
    store = app.state.brain.sessions
    sid = client.cookies.get(app.state.brain.cookie_name)
    with client:
        before = fake.profile_calls
        assert client.get("/api/me").status_code == 200
        assert fake.profile_calls == before, "刚登录不必换"
        store.mark_refreshed(hash_sid(sid), time.time() - 10 * 3600)
        fake.users["czzs"].caps = ("kb.edit", "kb.review")
        me = client.get("/api/me").json()
        assert fake.profile_calls == before + 1
        assert "kb.review" in me["caps"], "管理员改了权限，换一次令牌就生效"
        store.mark_refreshed(hash_sid(sid), time.time() - 10 * 3600)
        fake.users["czzs"].disabled = True
        resp = client.get("/api/me")
    assert resp.status_code == 401 and resp.json()["detail"] == glassauth.EXPIRED


def test_account_service_down_during_refresh_keeps_a_valid_token():
    app, fake = testing.make_app()
    client, _me = _logged_in(app)
    sid = client.cookies.get(app.state.brain.cookie_name)
    app.state.brain.sessions.mark_refreshed(hash_sid(sid), time.time() - 10 * 3600)
    fake.down = True
    with client:
        assert client.get("/api/me").status_code == 200


# ================================================================ 外观偏好

def test_prefs_are_per_person_and_validated():
    app, fake = testing.make_app()
    fake.users["czls"] = testing.FakeUser("pw2")
    a, me_a = _logged_in(app, "czzs", "pw")
    b, _me_b = _logged_in(app, "czls", "pw2")
    with a, b:
        got = a.put("/api/prefs", json={"theme": "dark", "font_scale": 1.3},
                    headers={"X-CSRF-Token": me_a["csrf"]}).json()
        assert (got["theme"], got["font_scale"]) == ("dark", 1.3)
        assert [x["value"] for x in got["font_scales"]] == [v for _l, v in web_settings.FONT_SCALES]
        assert b.get("/api/prefs").json()["theme"] == "light", "张三改的不影响李四"
        bad = a.put("/api/prefs", json={"font_scale": 2.0}, headers={"X-CSRF-Token": me_a["csrf"]})
        assert bad.status_code == 400


# ================================================================ 外壳数据

def test_shell_carries_the_desktop_roster():
    from activity.nav_map import NAV_SECTIONS
    from activity.ui_actions import PAGE_TITLES

    app, _fake = testing.make_app()
    client, _me = _logged_in(app)
    with client:
        got = client.get("/api/shell").json()
    assert [s["title"] for s in got["nav"]] == [t for t, _ in NAV_SECTIONS]
    assert [i["key"] for s in got["nav"] for i in s["items"]] == [k for _t, items in NAV_SECTIONS for k, _l, _i in items]
    assert got["pages"] == PAGE_TITLES
    assert got["links"] == [], "本厂资料没写 ERP 地址就没有这一项"


def test_footer_and_search_and_about():
    app, _fake = testing.make_app()
    client, _me = _logged_in(app)
    with client:
        footer = client.get("/api/footer").json()
        found = client.get("/api/search", params={"q": "报价"}).json()
        empty = client.get("/api/search", params={"q": ""}).json()
        about = client.get("/api/about").json()
    assert footer["stats"].startswith("订单 ") and footer["alarm"] == ""
    assert any(h["page"] == "pricing" for h in found["hits"])
    # 空词列全部页面、不查库（2026-11-05 对齐电脑版 Ctrl+K，tests/test_web_parity_chat_shell.py 细钉）
    assert empty["hits"] and {h["group"] for h in empty["hits"]} == {"页面"}
    assert [s["key"] for s in about["sections"]] == ["app", "db", "cad"]
    assert about["sections"][1]["rows"][0] == ["数据库", "本机库"]


# ================================================================ 后台任务

def _user_key(app, me) -> str:
    return f"{app.state.brain.company}|{me['username']}"


def test_jobs_carry_the_context_stream_and_belong_to_their_owner():
    app, fake = testing.make_app()
    fake.users["czls"] = testing.FakeUser("pw2")
    a, me_a = _logged_in(app, "czzs", "pw")
    b, _me_b = _logged_in(app, "czls", "pw2")

    def work(job):
        job.progress(done=1, total=2)
        return {"who": context.current().username if context.current() else None}

    runner = app.state.brain.jobs
    with a, b:
        ctx = context.RequestContext(identity=glassauth.identity_from(
            fake.token_for("czzs"), app.state.brain.auth_cfg, testing.COMPANY))
        with context.bind(ctx):
            job = runner.submit(_user_key(app, me_a), "test", work)
        with a.stream("GET", f"/api/jobs/{job.id}/events") as resp:
            text = "".join(resp.iter_text())
        assert "event: progress" in text and "event: done" in text
        assert '"who": "czzs"' in text, "任务线程里是提交它的那个人"
        assert a.get(f"/api/jobs/{job.id}").json()["state"] == "done"
        assert b.get(f"/api/jobs/{job.id}").status_code == 404, "别人看不见"


def test_jobs_can_be_stopped_and_resume_from_last_event_id():
    import threading

    app, _fake = testing.make_app()
    a, me = _logged_in(app)
    gate = threading.Event()

    def slow(job):
        job.progress(step=1)
        gate.wait(5)
        while not job.should_stop():
            time.sleep(0.01)
        return "不该到这里"

    runner = app.state.brain.jobs
    with a:
        job = runner.submit(_user_key(app, me), "slow", slow)
        deadline = time.time() + 5
        while job.state != "running" and time.time() < deadline:
            time.sleep(0.01)
        resp = a.post(f"/api/jobs/{job.id}/stop", headers={"X-CSRF-Token": me["csrf"]})
        assert resp.status_code == 200
        gate.set()
        with a.stream("GET", f"/api/jobs/{job.id}/events", headers={"Last-Event-ID": "1"}) as r:
            text = "".join(r.iter_text())
        assert "event: queued" not in text, "按 Last-Event-ID 接着推，不重发"
        assert "event: stopped" in text
        assert job.state == "stopped"


def test_a_failing_job_says_it_in_plain_words():
    app, _fake = testing.make_app()
    a, me = _logged_in(app)

    def boom(job):
        raise PermissionError(13, "Permission denied", "x.xlsx")

    with a:
        job = app.state.brain.jobs.submit(_user_key(app, me), "boom", boom)
        with a.stream("GET", f"/api/jobs/{job.id}/events") as r:
            text = "".join(r.iter_text())
    assert "event: error" in text and "没有权限" in text
    assert "Permission denied" not in text
