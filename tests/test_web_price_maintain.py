# -*- coding: utf-8 -*-
"""网页版的「价目表维护」（2026-12-06，`web/server/routers/chat.py` 的 `/chat/price-maintain`、`/api/shell` 的 `price_maintain`、
`web/server/chat.py` 一轮做完交回的 `prices`；电脑版 `ChatActivity.start_price_maintain` 与报价页页头「AI 维护」，
判据在 `bll/ai/work_modes.price_maintain_allowed`）。

钉的是：
- `/api/shell` 交报价页「价目表」那一段页头那颗键的名字（「AI 维护」，电脑版同一份）；没有「维护价格」的人、
  岗位用不了明言AI 的人是空串、不摆（价钱那一边判不出按没有）；
- `/api/chat/meta` 的常用工具栏名册里有「价目表维护」，模式切换的名册里也有；没有「维护价格」的人两处都没有；
- `POST /api/chat/price-maintain` 开出来的是「价目表维护」模式的新对话、对话名是当天日期、**不交替人发的话**；
  用不了的人 403、照实说原因；
- 明言AI 改过价目表的那一轮，交回浏览器的结果里带 `prices`（报价页盯着它重读那几张表）；取消的、只读的不带。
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
    app, fake = testing.make_app()
    fake.users["czpro"] = testing.FakeUser("pw", name="王销售", membership="pro")
    fake.users["czadm"] = testing.FakeUser("pw", name="管理员", membership="admin", caps=None)
    fake.users["czprice"] = testing.FakeUser("pw", name="管价钱的", membership="pro", caps=("price.edit",))
    # 岗位只有报价那一页（没有明言AI）：有「维护价格」也开不出对话
    fake.roles[9] = {"name": "价格员", "features": ["pricing.*"], "builtin": False}
    fake.users["cznochat"] = testing.FakeUser("pw", name="没有明言AI的", membership="pro", caps=("price.edit",), role=9)
    return app


def _logged_in(app, username="czprice"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, "pw")
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def test_the_shell_names_the_key_only_for_those_who_can_maintain_prices():
    from activity.nav_map import AI_MAINTAIN_NAME

    app = _app()
    admin, _h = _logged_in(app, "czadm")
    editor, _h1 = _logged_in(app, "czprice")
    sales, _h2 = _logged_in(app, "czpro")
    nochat, _h3 = _logged_in(app, "cznochat")
    with admin, editor, sales, nochat:
        assert admin.get("/api/shell").json()["price_maintain"] == AI_MAINTAIN_NAME == "AI 维护"
        assert editor.get("/api/shell").json()["price_maintain"] == AI_MAINTAIN_NAME
        assert sales.get("/api/shell").json()["price_maintain"] == "", "没有「维护价格」：不摆"
        shell = nochat.get("/api/shell").json()
        assert "chat" in shell["hidden"] and "pricing.prices" not in shell["hidden"]
        assert shell["price_maintain"] == "", "岗位用不了明言AI：点了也开不出对话，不摆"


def test_the_tools_roster_and_the_mode_list_carry_it():
    app = _app()
    editor, _h = _logged_in(app)
    sales, _h2 = _logged_in(app, "czpro")
    with editor, sales:
        tools = {t["key"]: t for t in editor.get("/api/chat/meta").json()["tools"]}
        assert tools["price_maintain"]["label"] == "价目表维护"
        assert "price_maintain" not in [t["key"] for t in sales.get("/api/chat/meta").json()["tools"]]
        mode = next(m for m in editor.get("/api/chat/modes").json()["modes"] if m["key"] == "price_maintain")
        assert mode["name"] == "价目表维护" and mode["builtin"]
        assert "price_maintain" not in [m["key"] for m in sales.get("/api/chat/modes").json()["modes"]]


def test_starting_opens_a_price_conversation_and_sends_nothing():
    from bll.ai import work_modes

    app = _app()
    client, headers = _logged_in(app)
    with client:
        r = client.post("/api/chat/price-maintain", headers=headers)
        assert r.status_code == 200, r.text
        got = r.json()
        assert got["mode"] == "price_maintain" and "text" not in got, "不替人发话"
        assert got["title"] == work_modes.kb_guide_session_title(), "对话名是当天日期"
        sessions = client.get("/api/chat/sessions").json()["sessions"]
        mine = next(s for s in sessions if s["id"] == got["id"])
        assert mine["mode"] == "price_maintain" and mine["title"] == got["title"]


def test_someone_without_the_price_right_is_refused_with_the_reason():
    from bll.auth import caps

    app = _app()
    client, headers = _logged_in(app, "czpro")
    with client:
        before = len(client.get("/api/chat/sessions").json()["sessions"])
        r = client.post("/api/chat/price-maintain", headers=headers)
        assert r.status_code == 403
        assert caps.denied_said(caps.PRICE_EDIT) in r.text
        assert len(client.get("/api/chat/sessions").json()["sessions"]) == before, "一个对话都没开"


def test_a_turn_that_changed_prices_says_so_to_the_browser():
    from bll.ai.price_tools import PRICE_WRITE_TOOLS
    from web.server import chat as hub_mod

    app = _app()
    client, _h = _logged_in(app)
    uc = app.state.brain.chats.get("jxqc|czprice")

    class _Job:
        def emit(self, kind, data):
            pass

    with client:
        quiet = hub_mod.Relay(_Job(), uc, 1)
        quiet("tool_result", {"name": "price_books", "result": "列了几本"})
        quiet("tool_result", {"name": PRICE_WRITE_TOOLS[0], "result": "没有改", "cancelled": True})
        assert hub_mod.settle(uc, quiet, None)["prices"] is False, "只读的、取消的那一趟什么都没改"
        for name in PRICE_WRITE_TOOLS:
            relay = hub_mod.Relay(_Job(), uc, 1)
            relay("tool_result", {"name": name, "result": "已改"})
            got = hub_mod.settle(uc, relay, None)
            assert got["state"] == "done" and got["prices"] is True, name
