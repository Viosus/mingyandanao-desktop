# -*- coding: utf-8 -*-
"""网页版的「知识库维护」（2026-11-24，`web/server/routers/chat.py` 的 `/chat/kb-maintain`、`/api/shell` 的 `kb_maintain`；
电脑版 `ChatActivity.start_kb_maintain` 与知识库页头「AI 维护」，判据在 `bll/ai/work_modes.py`）。

钉的是：
- `/api/shell` 交知识库页头那颗键的名字（「AI 维护」，电脑版同一份）；公司知识与 AI 规则都看不到的人是空串、不摆；
  只看不到公司知识库的照样摆（还能维护 AI 规则）；
- `/api/chat/meta` 的常用工具栏名册里有「知识库维护」，模式切换的名册里也有；
- `POST /api/chat/kb-maintain` 开出来的是「知识库维护」模式的新对话、**不交替人发的话**；用不了的人 403、照实说。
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


def _app():
    fake = testing.FakeGlassAuth(users={
        "czzs": testing.FakeUser("pw", name="张三"),
        "czkb": testing.FakeUser("pw", name="看不到知识库", limits=("kb.hidden",)),
        "czno": testing.FakeUser("pw", name="两样都看不到", limits=("kb.hidden", "rules.hidden"))})
    app, _fake = testing.make_app(fake)
    return app


def _logged_in(app, username="czzs"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, "pw")
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def test_the_shell_names_the_button_for_those_who_can_maintain_something():
    from activity.nav_map import KNOWLEDGE_MAINTAIN_NAME

    app = _app()
    client, _h = _logged_in(app)
    kb_hidden, _h2 = _logged_in(app, "czkb")
    nothing, _h3 = _logged_in(app, "czno")
    with client, kb_hidden, nothing:
        assert client.get("/api/shell").json()["kb_maintain"] == KNOWLEDGE_MAINTAIN_NAME == "AI 维护"
        assert kb_hidden.get("/api/shell").json()["kb_maintain"] == KNOWLEDGE_MAINTAIN_NAME, "还能维护 AI 规则"
        assert nothing.get("/api/shell").json()["kb_maintain"] == ""


def test_the_tools_roster_and_the_mode_list_carry_it():
    app = _app()
    client, _h = _logged_in(app)
    nothing, _h2 = _logged_in(app, "czno")
    with client, nothing:
        assert "kb_maintain" in [t["key"] for t in client.get("/api/chat/meta").json()["tools"]]
        assert "kb_maintain" not in [t["key"] for t in nothing.get("/api/chat/meta").json()["tools"]]
        mode = next(m for m in client.get("/api/chat/modes").json()["modes"] if m["key"] == "kb_maintain")
        assert mode["name"] == "知识库维护" and mode["builtin"]


def test_starting_opens_a_maintenance_conversation_and_sends_nothing():
    app = _app()
    client, headers = _logged_in(app)
    with client:
        r = client.post("/api/chat/kb-maintain", headers=headers)
        assert r.status_code == 200, r.text
        got = r.json()
        assert got["mode"] == "kb_maintain" and "text" not in got, "不替人发话"
        sessions = client.get("/api/chat/sessions").json()["sessions"]
        assert any(s["id"] == got["id"] for s in sessions)


def test_someone_who_sees_neither_is_refused_with_the_reason():
    from bll.auth import limits

    app = _app()
    client, headers = _logged_in(app, "czno")
    with client:
        r = client.post("/api/chat/kb-maintain", headers=headers)
    assert r.status_code == 403
    assert limits.VIEW_HIDDEN_SAID[limits.KB_HIDDEN] in r.text
