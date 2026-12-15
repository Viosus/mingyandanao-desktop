# -*- coding: utf-8 -*-
"""网页版的「创建助手」与选项卡（2026-12-15，`web/server/routers/chat.py` 的 `/chat/agent-build`、`web/server/chat.py`
的 `choices` 事件；电脑版 `ChatActivity.start_agent_build` 与 `ui/widgets/choice_card.py`，判据在 `bll/ai/work_modes.py`）。

用户原话：「现在的明言大脑里没法由用户自己创造一个符合自己工作流的agent……现在系统性构建一套"agent创建"的0学习成本的模式。」

钉的是：
- 常用工具栏名册里有「创建助手」；岗位用不了「模式切换」的人没有，`can_create` 是假（菜单里不摆）；
- `POST /api/chat/agent-build` 开出来的是「创建助手」模式的新对话，交回替人发的头一句（电脑版同一句）；用不了的人 403、照实说；
- 模式名册带「什么时候用」，改的时候能存、不给照留；
- 对话服务交来的选项发成 `choices` 事件（不当成文件卡）。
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
    roles = {**testing.default_roles(), 9: {"name": "不用模式", "features": ["home", "orders", "chat"],
                                            "builtin": False}}
    fake = testing.FakeGlassAuth(users={"czzs": testing.FakeUser("pw", name="张三"),
                                        "czno": testing.FakeUser("pw", name="用不了模式", role=9)}, roles=roles)
    app, _fake = testing.make_app(fake)
    return app


def _logged_in(app, username="czzs"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, "pw")
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def test_the_tools_roster_and_the_menu_flag_follow_who_can_build():
    app = _app()
    client, _h = _logged_in(app)
    other, _h2 = _logged_in(app, "czno")
    with client, other:
        meta = client.get("/api/chat/meta").json()
        chip = next(t for t in meta["tools"] if t["key"] == "agent_build")
        assert chip["label"] == "创建助手" and meta["when_max"] == 60
        assert client.get("/api/chat/modes").json()["can_create"] is True
        assert "agent_build" not in [t["key"] for t in other.get("/api/chat/meta").json()["tools"]]


def test_starting_opens_a_build_conversation_and_hands_back_the_opening():
    from bll.ai import work_modes

    app = _app()
    client, headers = _logged_in(app)
    with client:
        r = client.post("/api/chat/agent-build", headers=headers)
        assert r.status_code == 200, r.text
        got = r.json()
        assert got["mode"] == work_modes.AGENT_BUILD and got["text"] == work_modes.AGENT_BUILD_OPENING
        assert got["title"] == work_modes.kb_guide_session_title()
        assert client.get(f"/api/chat/sessions/{got['id']}").json()["mode"] == work_modes.AGENT_BUILD
        # 「创建助手」不摆进模式列表（由「创建助手」那一项开）
        assert work_modes.AGENT_BUILD not in [m["key"] for m in client.get("/api/chat/modes").json()["modes"]]


def test_someone_without_modes_is_told_so():
    from bll.auth import features

    app = _app()
    other, headers = _logged_in(app, "czno")
    with other:
        r = other.post("/api/chat/agent-build", headers=headers)
        assert r.status_code == 403 and r.json()["detail"] == features.hidden_said("chat.modes") + "。"


def test_the_when_line_is_saved_and_kept():
    app = _app()
    client, headers = _logged_in(app)
    with client:
        r = client.post("/api/chat/modes", headers=headers,
                        json={"name": "对账助手", "instructions": "照对账单核", "groups": ["orders"], "when": "说到对账时"})
        assert r.status_code == 200 and r.json()["ok"], r.text
        mode = next(m for m in r.json()["modes"] if m["name"] == "对账助手")
        assert mode["when"] == "说到对账时"
        r = client.post("/api/chat/modes", headers=headers,
                        json={"db_id": mode["db_id"], "name": "对账助手", "instructions": "照对账单核，再列差额",
                              "groups": ["orders"]})
        kept = next(m for m in r.json()["modes"] if m["name"] == "对账助手")
        assert kept["when"] == "说到对账时" and kept["instructions"].endswith("再列差额")


def test_choices_become_their_own_event_not_a_file_card():
    from web.server import chat as web_chat

    class Job:
        def __init__(self):
            self.sent: list = []

        def emit(self, kind, data):
            self.sent.append((kind, data))

    job = Job()
    relay = web_chat.Relay(job, web_chat.UserChat.__new__(web_chat.UserChat), 1)
    relay("file_ready", {"choices": {"question": "多久一次？", "options": ["每天", " ", "每周"]}})
    assert job.sent == [("chat", {"k": "choices", "question": "多久一次？", "options": ["每天", "每周"]})]
