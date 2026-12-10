# -*- coding: utf-8 -*-
"""网页版的「知识库引导」（2026-11-22，`web/server/routers/chat.py` 的 `/chat/kb-guide`、`/api/shell` 的 `kb_guide`；
电脑版 `ChatActivity.start_kb_guide` 与知识库页头「引导录入」，判据在 `bll/ai/work_modes.py`）。

钉的是：
- `/api/shell` 交知识库页头那颗键的名字（「引导录入」，电脑版同一份）；看不到公司知识库的人是空串、不摆；
- `/api/chat/meta` 的常用工具栏名册里有「知识库引导」；看不到公司知识库的人没有；
- `POST /api/chat/kb-guide` 开出来的是「知识库引导」模式的新对话，交回替人发的头一句（电脑版同一句）；用不了的人 403、照实说；
- 模式切换的名册里有「知识库引导」。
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
    fake = testing.FakeGlassAuth(users={"czzs": testing.FakeUser("pw", name="张三"),
                                        "czkb": testing.FakeUser("pw", name="看不到知识库", limits=("kb.hidden",))})
    app, _fake = testing.make_app(fake)
    return app


def _logged_in(app, username="czzs"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, "pw")
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def test_the_shell_names_the_guide_button_only_for_those_who_can_use_it():
    from activity.nav_map import KNOWLEDGE_GUIDE_NAME

    app = _app()
    client, _h = _logged_in(app)
    hidden, _h2 = _logged_in(app, "czkb")
    with client, hidden:
        assert client.get("/api/shell").json()["kb_guide"] == KNOWLEDGE_GUIDE_NAME == "引导录入"
        assert hidden.get("/api/shell").json()["kb_guide"] == ""


def test_the_tools_roster_and_the_mode_list_carry_the_guide():
    app = _app()
    client, _h = _logged_in(app)
    hidden, _h2 = _logged_in(app, "czkb")
    with client, hidden:
        assert "kb_guide" in [t["key"] for t in client.get("/api/chat/meta").json()["tools"]]
        assert "kb_guide" not in [t["key"] for t in hidden.get("/api/chat/meta").json()["tools"]]
        modes = client.get("/api/chat/modes").json()["modes"]
        guide = next(m for m in modes if m["key"] == "kb_guide")
        assert guide["name"] == "知识库引导" and guide["builtin"]
        assert "kb_guide" not in [m["key"] for m in hidden.get("/api/chat/modes").json()["modes"]]


def test_starting_the_guide_opens_a_guide_conversation_and_hands_back_the_opening():
    from bll.ai import work_modes

    app = _app()
    client, headers = _logged_in(app)
    with client:
        r = client.post("/api/chat/kb-guide", headers=headers)
        assert r.status_code == 200, r.text
        got = r.json()
        assert got["mode"] == "kb_guide" and got["text"] == work_modes.KB_GUIDE_OPENING
        assert got["title"] == work_modes.kb_guide_session_title()
        opened = client.get(f"/api/chat/sessions/{got['id']}").json()
        assert opened["mode"] == "kb_guide"
        rows = client.get("/api/chat/sessions").json()["sessions"]
        assert next(s for s in rows if s["id"] == got["id"])["title"] == got["title"]


def test_someone_who_cannot_see_the_library_is_told_so():
    from bll.auth import limits

    app = _app()
    hidden, headers = _logged_in(app, "czkb")
    with hidden:
        r = hidden.post("/api/chat/kb-guide", headers=headers)
        assert r.status_code == 403 and r.json()["detail"] == limits.VIEW_HIDDEN_SAID[limits.KB_HIDDEN] + "。"
