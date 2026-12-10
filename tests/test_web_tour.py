# -*- coding: utf-8 -*-
"""网页版新手引导（2026-10-27 网页版第 8 期）：文案与电脑版同一份、看过按账号记、老用户不打扰、网页上没有小眼睛那一步。

- 文案、锚、键上的名字都取 `bll/onboarding/tour.py`（config/prompt_tour.md），这里只核「交出去的就是那一份」；
- 第一次问的时候目录里已经有他自己的东西（外观、待办…）→ 标全看过；什么都没有 → 新人、写空的；
- 页面里每一步要的锚，网页做好了的那几页都得有 `data-tour` 记号（锚改名了这里会红）。
"""

from __future__ import annotations

import re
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
CLIENT_SRC = ROOT / "web" / "client" / "src"


def _client(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, resp.json()["csrf"]


def test_the_copy_is_the_desktop_one_without_the_eye():
    from bll.onboarding import tour

    app, _fake = testing.make_app()
    client, _csrf = _client(app)
    with client:
        got = client.get("/api/tour").json()
    copy = tour.load_tour()
    want_app = [(s.anchor, s.text) for s in copy.app if tour.anchor_kind(s.anchor)[0] != "eye"]
    assert [(s["anchor"], s["text"]) for s in got["app"]] == want_app
    assert all(s["anchor"] != "eye" for s in got["app"]), "网页上没有小眼睛"
    assert set(got["pages"]) == set(copy.pages)
    for key, steps in copy.pages.items():
        assert [s["text"] for s in got["pages"][key]] == [s.text for s in steps]
    assert got["buttons"] == {"next": tour.BTN_NEXT, "skip": tour.BTN_SKIP, "done": tour.BTN_DONE}
    first = got["app"][0]
    assert first["shell"][0] == first["anchor"] and first["page"] == [] and first["missing"] == "skip"
    orders = got["pages"]["orders"]
    search = next(s for s in orders if s["anchor"] == "search")
    assert search["page"] == ["search"] and search["shell"] == ["search"], "先找这一页的检索栏，再找侧栏的"
    grid = next(s for s in orders if s["anchor"] == "grid")
    assert grid["missing"] == "center" and grid["shell"] == []


def test_a_new_person_starts_with_nothing_seen_and_marks_as_they_go():
    app, fake = testing.make_app()
    fake.users["czls"] = testing.FakeUser("pw2", name="李四")
    me, csrf = _client(app)
    other, _c = _client(app, "czls", "pw2")
    with me, other:
        assert me.get("/api/tour").json()["seen"] == []
        got = me.post("/api/tour/seen", json={"keys": ["app", "orders", "app"]},
                      headers={"X-CSRF-Token": csrf}).json()
        assert got["seen"] == ["app", "orders"]
        assert me.get("/api/tour").json()["seen"] == ["app", "orders"], "看过记在服务端"
        assert other.get("/api/tour").json()["seen"] == [], "按账号记，别人不受影响"
        reset = me.post("/api/tour/reset", headers={"X-CSRF-Token": csrf}).json()
        assert reset["seen"] == [] and reset["app"], "「重新看一遍」清掉重来"
        assert me.get("/api/tour").json()["seen"] == []


def test_someone_who_used_the_web_before_is_not_toured():
    from bll import context

    app, _fake = testing.make_app()
    client, csrf = _client(app)
    with client:
        # 这一版之前就用过：外观存过一次（prefs.json 落在他自己的目录里）
        assert client.put("/api/prefs", json={"theme": "dark"}, headers={"X-CSRF-Token": csrf}).status_code == 200
        got = client.get("/api/tour").json()
        assert got["seen"] == [got["all"]]
        # 再问一次照旧（记下来了，不每次重判）
        assert client.get("/api/tour").json()["seen"] == [got["all"]]
    assert context.USERS_DIR  # 目录约定没改


def test_marking_needs_the_session_check():
    app, _fake = testing.make_app()
    client, _csrf = _client(app)
    with client:
        assert client.post("/api/tour/seen", json={"keys": ["app"]}).status_code == 403


def _built_pages() -> set[str]:
    text = (CLIENT_SRC / "pages" / "registry.ts").read_text(encoding="utf-8")
    block = text.split("BUILT_PAGES", 1)[1].split("= {", 1)[1].split("\n}", 1)[0]
    return set(re.findall(r"^\s*(\w+):", block, re.M)) | set(re.findall(r",\s*(\w+):", block))


def _anchors_in_client() -> set[str]:
    found: set[str] = set()
    for f in CLIENT_SRC.rglob("*.vue"):
        src = f.read_text(encoding="utf-8")
        found |= set(re.findall(r'\sdata-tour="([^"]+)"', src))
        if "`box${i + 1}`" in src:
            found |= {"box1", "box2"}
    return found


def test_every_page_anchor_on_a_built_page_is_marked_in_the_client():
    from bll.onboarding import tour

    built = _built_pages()
    assert {"home", "orders", "check", "chat", "dict", "customers", "meetings", "settings"} <= built
    marks = _anchors_in_client()
    missing = []
    for key, steps in tour.load_tour().pages.items():
        if key not in built:
            continue  # 整理、报价网页版还没做（第 5、6 期）
        for s in steps:
            kind, _arg = tour.anchor_kind(s.anchor)
            if kind in ("widget", "account", "search") and s.anchor not in marks:
                missing.append(f"{key}:{s.anchor}")
    assert not missing, f"网页上没有打这几个锚：{missing}"
    assert {"account", "search"} <= marks, "侧栏的头像块与搜索框"
