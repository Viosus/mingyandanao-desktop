# -*- coding: utf-8 -*-
"""网页版待办（2026-10-26 网页版第 1 期；2026-11-05 三端互通）：照电脑版待办页与 todo_feed。

手写待办按人存、分组与说法照电脑版；服务器上的待办（记录上的与个人待办）由后台任务从（假的）明言大脑服务器取、
用这个人自己的会话令牌、按节流不重复取；登录着加的落服务器、网页版这边存着的下一次取时搬上去、老服务器照旧存网页版；
AI 提的只能勾、改提醒；连不上明言大脑说原因、不拦手写待办。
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
        assert client.post("/api/todos/clear_done", headers=h).json()["result"] == "没有能清掉的做完的待办。"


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
        assert first["meeting_job"] and first["note"].startswith("正在跟明言大脑服务器对待办")
        _wait_job(app, first["meeting_job"], owner)
        got = client.get("/api/todos").json()
        meeting = [i for i in got["items"] if i["kind"] == "meeting"]
        assert [(m["title"], m["group"], m["kind_zh"]) for m in meeting] == [("寄样品", "meeting", "会后")]
        assert meeting[0]["detail"] == "冠鲁　时间要求：周五前"
        assert meeting[0]["target"] == {"page": "meetings", "params": {"meeting_id": 5}}
        assert meeting[0]["can_toggle"] and not meeting[0]["can_edit"] and meeting[0]["can_remind"]
        assert got["note"] == ""
        paths = [p[p.find("/api/"):] for _m, p, _t in brain.calls]
        assert paths == ["/api/todos", "/api/todos"], "一次取未完成的、一次取做完的，不再逐家翻客户"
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
    assert got["meeting_job"] == "" and got["note"].startswith("服务器上的待办没取：")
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


# ---------- 2026-11-05 三端互通 ----------

OWNER = f"{testing.COMPANY}|czzs"


def _synced(app, client, *, force=False):
    resp = client.post("/api/todos/refresh", headers={"X-CSRF-Token": client.headers.get("X-CSRF-Token", "")}) \
        if force else client.get("/api/todos")
    job = resp.json()["meeting_job"]
    if job:
        _wait_job(app, job, OWNER)
    return client.get("/api/todos").json()


def test_adding_while_online_lands_on_the_server_as_a_personal_todo(per_person_todos):
    brain = testing.FakeBrain()
    app, _fake = testing.make_app(brain=brain)
    client, csrf = _logged_in(app)
    h = {"X-CSRF-Token": csrf}
    with client:
        _synced(app, client)
        got = client.post("/api/todos", json={"title": "回电话给冠鲁", "remind_at": "2099-01-02 09:00"},
                          headers=h).json()
        assert got["result"] == "记下了，2099-01-02 09:00 提醒。"
        assert [c["title"] for c in brain.personal] == ["回电话给冠鲁"]
        assert brain.personal[0]["remind_at"] == "2099-01-02 09:00"
        mine = [i for i in got["items"] if i["title"] == "回电话给冠鲁"]
        assert mine[0]["kind"] == "manual" and mine[0]["key"].startswith("meeting:")
        assert mine[0]["can_edit"] and mine[0]["group"] == "later"
        key = mine[0]["key"]
        edited = client.put(f"/api/todos/{key}", json={"title": "回电话给冠鲁王总", "remind_at": ""}, headers=h).json()
        assert edited["result"] == "改好了，不提醒。"
        assert brain.personal[0]["title"] == "回电话给冠鲁王总" and brain.personal[0]["remind_at"] is None
        client.put(f"/api/todos/{key}", json={"done": True}, headers=h)
        assert brain.personal[0]["resolved"] is True
        cleared = client.post("/api/todos/clear_done", headers=h).json()
        assert cleared["result"] == "清掉了 1 条做完的。" and brain.personal == []


def test_offline_adds_stay_in_the_web_version_and_move_up_later(per_person_todos):
    brain = testing.FakeBrain()
    app, _fake = testing.make_app(brain=brain)
    client, csrf = _logged_in(app)
    h = {"X-CSRF-Token": csrf}
    with client:
        brain.down = True
        got = client.post("/api/todos", json={"title": "断网时记的"}, headers=h).json()
        assert got["result"].startswith("这条先存在网页版里，连上明言大脑服务器之后自动传上去：")
        done = client.post("/api/todos", json={"title": "做完了的"}, headers=h).json()
        local_key = next(i["key"] for i in done["items"] if i["title"] == "做完了的")
        assert local_key.startswith("manual:")
        client.put(f"/api/todos/{local_key}", json={"done": True}, headers=h)
        assert brain.personal == []
        brain.down = False
        job = client.post("/api/todos/refresh", headers=h).json()["meeting_job"]
        if job:                                   # 跑得快的话列表接口回来时已经做完了
            _wait_job(app, job, OWNER)
        got = client.get("/api/todos").json()
    assert sorted((c["title"], c["resolved"]) for c in brain.personal) == [("做完了的", True), ("断网时记的", False)]
    assert "原来存在网页版里的 2 条待办已经传到明言大脑服务器上" in got["note"]
    assert sorted((i["title"], i["key"].split(":")[0]) for i in got["items"]) == [
        ("做完了的", "meeting"), ("断网时记的", "meeting")], "搬上去了的网页版这边不再存一份"


def test_an_old_server_keeps_todos_in_the_web_version(per_person_todos):
    brain = testing.FakeBrain(personal_api=False)
    app, _fake = testing.make_app(brain=brain)
    client, csrf = _logged_in(app)
    with client:
        _synced(app, client)
        got = client.post("/api/todos", json={"title": "老服务器上记的"}, headers={"X-CSRF-Token": csrf}).json()
        assert got["result"] == "这条先存在网页版里：明言大脑服务器还不能存个人待办。"
        assert brain.personal == []
        assert [(i["title"], i["kind"]) for i in got["items"]] == [("老服务器上记的", "manual")]
        again = client.post("/api/todos", json={"title": "第二条"}, headers={"X-CSRF-Token": csrf}).json()
        assert again["result"] == "记下了。", "知道了服务器不认，半小时内不再试"


def test_ai_todos_only_tick_and_remind(per_person_todos):
    brain = testing.FakeBrain(customers=[{"id": 1, "name": "冠鲁"}],
                              todos={1: [{"id": 11, "meeting_id": 5, "title": "寄样品", "rule_id": "dp-1",
                                          "resolved": False}]})
    app, _fake = testing.make_app(brain=brain)
    client, csrf = _logged_in(app)
    h = {"X-CSRF-Token": csrf}
    with client:
        _synced(app, client)
        gone = client.delete("/api/todos/meeting:5:11", headers=h)
        assert gone.status_code == 400 and gone.json()["detail"] == "AI 提的待办不能删，可以勾掉。"
        got = client.put("/api/todos/meeting:5:11", json={"title": "改它", "remind_at": "2099-01-03 10:00"},
                         headers=h).json()
        assert got["result"] == "改好了，2099-01-03 10:00 提醒。"
    card = brain.todos[1][0]
    assert card["title"] == "寄样品" and card["remind_at"] == "2099-01-03 10:00"


def test_reminders_set_on_the_phone_pop_on_the_web(per_person_todos):
    from datetime import timedelta

    from bll import clock

    # 过了点不到半小时的才弹（`model.REMOTE_STALE_MINUTES`：手机上早响过的老提醒不在网页上补弹）
    just_now = (clock.now() - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M")
    brain = testing.FakeBrain(personal=[{"id": 901, "meeting_id": 900, "title": "手机上记的", "rule_id": "manual",
                                         "resolved": False, "remind_at": just_now},
                                        {"id": 902, "meeting_id": 900, "title": "上个月的", "rule_id": "manual",
                                         "resolved": False, "remind_at": "2020-01-01 09:00"}])
    app, _fake = testing.make_app(brain=brain)
    client, csrf = _logged_in(app)
    h = {"X-CSRF-Token": csrf}
    with client:
        _synced(app, client)
        due = client.get("/api/todos/due").json()
        assert [d["title"] for d in due["items"]] == ["手机上记的"]
        assert due["next"] > due["now"][:16], "没有下一个提醒也几分钟后再问一次（对手机上的）"
        assert client.post("/api/todos/notified", json={"keys": ["meeting:900:901"]}, headers=h).json()["count"] == 1
        assert client.get("/api/todos/due").json()["items"] == []
        snoozed = client.post("/api/todos/snooze", json={"keys": ["meeting:900:901"]}, headers=h).json()
        assert snoozed["count"] == 1
    assert brain.personal[0]["remind_at"] == snoozed["remind_at"], "稍后再提醒改的是服务器上的提醒时间"
