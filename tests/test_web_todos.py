# -*- coding: utf-8 -*-
"""网页版待办（2026-10-26 网页版第 1 期）：照电脑版待办页与 todo_feed。

手写待办按人存、分组与说法照电脑版；会后待办由后台任务从（假的）明言大脑服务器取、用这个人自己的会话令牌、按节流不重复取；
勾会后待办走 set_card；连不上明言大脑说原因、不拦手写待办。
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

from fastapi.testclient import TestClient  # noqa: E402

from tests.test_web_context import _real_todo_path  # noqa: E402
from web.server import testing  # noqa: E402

HTTPS = "https://testserver"


def _logged_in(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, resp.json()["csrf"]


def _wait_job(app, job_id, owner, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app.state.brain.jobs.get(job_id, owner)
        if job is not None and job.state in ("done", "error", "stopped"):
            return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


@pytest.fixture
def per_person_todos(monkeypatch):
    _real_todo_path(monkeypatch)


def test_manual_todos_group_and_say_things_like_the_desktop(per_person_todos):
    app, _fake = testing.make_app()
    client, csrf = _logged_in(app)
    h = {"X-CSRF-Token": csrf}
    with client:
        first = client.post("/api/todos", json={"title": "回电话给冠鲁"}, headers=h).json()
        assert first["result"] == "记下了。"
        later = client.post("/api/todos", json={"title": "对账", "remind_at": "2099-01-02 09:00"}, headers=h).json()
        assert later["result"] == "记下了，2099-01-02 09:00 提醒。"
        got = client.get("/api/todos").json()
        assert [g["name"] for g in got["groups"]] == ["到点了", "以后", "会后", "做完的"]
        by_title = {i["title"]: i for i in got["items"]}
        assert by_title["回电话给冠鲁"]["group"] == "due" and by_title["回电话给冠鲁"]["kind_zh"] == "手写"
        assert by_title["对账"]["group"] == "later"
        assert by_title["回电话给冠鲁"]["key"] in got["home"] and by_title["对账"]["key"] not in got["home"]
        key = by_title["对账"]["key"]
        edited = client.put(f"/api/todos/{key}", json={"remind_at": ""}, headers=h).json()
        assert edited["result"] == "改好了，不提醒。"
        done = client.put(f"/api/todos/{key}", json={"done": True}, headers=h).json()
        assert {i["key"]: i["group"] for i in done["items"]}[key] == "done"
        cleared = client.post("/api/todos/clear_done", headers=h).json()
        assert cleared["result"] == "清掉了 1 条做完的。"
        gone_key = by_title["回电话给冠鲁"]["key"]
        removed = client.delete(f"/api/todos/{gone_key}", headers=h).json()
        assert removed["result"] == "删掉了「回电话给冠鲁」。"
        assert client.post("/api/todos/clear_done", headers=h).json()["result"] == "没有做完的手写待办。"


def test_bad_input_says_why(per_person_todos):
    app, _fake = testing.make_app()
    client, csrf = _logged_in(app)
    h = {"X-CSRF-Token": csrf}
    with client:
        empty = client.post("/api/todos", json={"title": "  "}, headers=h)
        bad = client.post("/api/todos", json={"title": "x", "remind_at": "明天"}, headers=h)
        missing = client.delete("/api/todos/manual:nope", headers=h)
    assert empty.status_code == 400 and empty.json()["detail"] == "待办内容不能是空的。"
    assert bad.status_code == 400 and "年-月-日 时:分" in bad.json()["detail"]
    assert missing.status_code == 404


def test_handwritten_todos_are_per_person(per_person_todos):
    app, fake = testing.make_app()
    fake.users["czls"] = testing.FakeUser("pw2")
    a, ca = _logged_in(app, "czzs", "pw")
    b, _cb = _logged_in(app, "czls", "pw2")
    with a, b:
        a.post("/api/todos", json={"title": "张三的"}, headers={"X-CSRF-Token": ca})
        assert [i["title"] for i in a.get("/api/todos").json()["items"]] == ["张三的"]
        assert b.get("/api/todos").json()["items"] == []


def test_reminders_due_notified_and_snooze(per_person_todos):
    app, _fake = testing.make_app()
    client, csrf = _logged_in(app)
    h = {"X-CSRF-Token": csrf}
    with client:
        client.post("/api/todos", json={"title": "早该提醒", "remind_at": "2020-01-01 09:00"}, headers=h)
        due = client.get("/api/todos/due").json()["items"]
        assert [d["title"] for d in due] == ["早该提醒"]
        key = due[0]["key"]
        assert client.post("/api/todos/notified", json={"keys": [key]}, headers=h).json()["count"] == 1
        assert client.get("/api/todos/due").json()["items"] == []
        snoozed = client.post("/api/todos/snooze", json={"keys": [key]}, headers=h).json()
        assert snoozed["count"] == 1 and snoozed["remind_at"] > "2020-01-01 09:00"


def test_meeting_todos_come_from_brain_with_my_token_and_are_throttled(per_person_todos):
    brain = testing.FakeBrain(customers=[{"id": 1, "name": "冠鲁"}],
                              todos={1: [{"id": 11, "meeting_id": 5, "title": "寄样品",
                                          "payload": {"due_text": "周五前"}, "resolved": False}]})
    app, fake = testing.make_app(brain=brain)
    client, csrf = _logged_in(app)
    owner = f"{testing.COMPANY}|czzs"
    with client:
        first = client.get("/api/todos").json()
        assert first["meeting_job"] and first["note"].startswith("正在取会后待办")
        _wait_job(app, first["meeting_job"], owner)
        got = client.get("/api/todos").json()
        meeting = [i for i in got["items"] if i["kind"] == "meeting"]
        assert [(m["title"], m["group"], m["kind_zh"]) for m in meeting] == [("寄样品", "meeting", "会后")]
        assert meeting[0]["detail"] == "冠鲁　时间要求：周五前"
        assert meeting[0]["target"] == {"page": "meetings", "params": {"meeting_id": 5}}
        assert got["note"].startswith("会后待办：看了全部 1 个客户")
        tokens = {t for _m, _p, t in brain.calls}
        assert tokens == set(fake.sessions), "用的是这个人自己的会话令牌"
        calls = len(brain.calls)
        assert client.get("/api/todos").json()["meeting_job"] == "", "刚取过，节流里不再取"
        assert len(brain.calls) == calls
        ticked = client.put(f"/api/todos/{meeting[0]['key']}", json={"done": True},
                            headers={"X-CSRF-Token": csrf}).json()
        assert [i["group"] for i in ticked["items"] if i["kind"] == "meeting"] == ["done"]
        assert brain.todos[1][0]["resolved"] is True


def test_meeting_tick_failure_says_why(per_person_todos):
    brain = testing.FakeBrain(customers=[{"id": 1, "name": "冠鲁"}],
                              todos={1: [{"id": 11, "meeting_id": 5, "title": "寄样品", "resolved": False}]})
    app, _fake = testing.make_app(brain=brain)
    client, csrf = _logged_in(app)
    with client:
        job = client.get("/api/todos").json()["meeting_job"]
        _wait_job(app, job, f"{testing.COMPANY}|czzs")
        brain.fail_cards = True
        got = client.put("/api/todos/meeting:5:11", json={"done": True}, headers={"X-CSRF-Token": csrf}).json()
    assert got["result"].startswith("待办没改成：")
    assert [i["done"] for i in got["items"] if i["kind"] == "meeting"] == [False]


def test_without_brain_the_note_says_why_and_handwritten_still_work(per_person_todos):
    app, _fake = testing.make_app()          # 测试断网：明言大脑连不上
    client, csrf = _logged_in(app)
    with client:
        client.post("/api/todos", json={"title": "照样能记"}, headers={"X-CSRF-Token": csrf})
        got = client.get("/api/todos").json()
    assert got["meeting_job"] == "" and got["note"].startswith("会后待办没取：")
    assert [i["title"] for i in got["items"]] == ["照样能记"]


def test_stage_badges_follow_the_desktop_rules():
    """卡住的那一步压过正在做的；正在做的要带角标才挂；交付与接单都挂在「资源」上（同电脑版 set_states）。"""
    from bll.workflow.stages import StageState
    from web.server.routers.badges import stage_badges

    got = stage_badges([
        StageState(key="intake", title="接单", state="active", badge="3 单"),
        StageState(key="deliver", title="交付", state="blocked", badge=""),
        StageState(key="check", title="核对", state="active", badge=""),
        StageState(key="quote", title="报价", state="active", badge="2 单"),
    ])
    assert got["orders"] == {"text": "卡住了", "tone": "blocked"}
    assert got["pricing"] == {"text": "2 单", "tone": "normal"}
    assert "check" not in got and "format" not in got


def test_badges_carry_my_due_count(per_person_todos):
    app, _fake = testing.make_app()
    client, csrf = _logged_in(app)
    h = {"X-CSRF-Token": csrf}
    with client:
        assert "todos" not in client.get("/api/badges").json()["items"]
        client.post("/api/todos", json={"title": "现在就该做"}, headers=h)
        client.post("/api/todos", json={"title": "以后再说", "remind_at": "2099-01-01 09:00"}, headers=h)
        got = client.get("/api/badges").json()["items"]
    assert got["todos"] == {"text": "1", "tone": "due"}
