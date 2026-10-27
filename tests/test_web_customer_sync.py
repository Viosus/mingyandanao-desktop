# -*- coding: utf-8 -*-
"""网页版客户页的「双端同步」（2026-10-26 网页版第 2 期），照电脑版客户页那一段与清单窗。

假的明言大脑服务器（`web.server.testing.FakeBrain`）+ 沙箱库，零联网。钉住的几条：
- 先读、再看、点了才写：读的那一段一个字不写；清单窗上的字、页签的条数、最上面与最下面那两行与电脑版同一份（`sync_view`）；
- 只在电脑端的建到手机端只有管理员能做（`/api/me` 的 membership），不是管理员时那一页是空的；
- 认一对就按同一份快照重算，「可能是同一家」那一页只增不减；勾选与选择照现在的说会写多少；
- 读完没有要人看的不弹清单、照缺省写一趟，说「两边已经一样了。」；关掉清单一个都不写；
- 写的那一句记着（切走了回来还在），摆过了清掉；读的时候按「停止」说一个都没写；
- 换了账号（读清单与写的时候服务器说的不是同一个人）整份作废、一个字不写；另一次登录看不到这一次的清单；
- 连不上明言大脑不起任务，把原因当结果说。
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from bll.brain import sync_view as sv  # noqa: E402
from bll.brain.sync_customers import ACCOUNT_CHANGED, CANCELLED_BEFORE_WRITE  # noqa: E402
from web.server import testing  # noqa: E402
from web.server.routers import customer_sync  # noqa: E402

HTTPS = "https://testserver"
OWNER = "jxqc|czzs"
ADMIN = {"username": "czzs", "membership": "admin"}
SALES = {"username": "czzs", "membership": "pro"}
GUANLU = {"id": 1, "name": "山东冠鲁", "owner_username": "czzs", "updated_at": "2026-10-01 10:00:00",
          "contacts": [{"id": 11, "name": "王总", "phone": "13800000000", "is_primary": True}]}


@pytest.fixture(autouse=True)
def _fresh_states():
    customer_sync.reset_for_tests()
    yield
    customer_sync.reset_for_tests()


def _app(brain=None):
    fake = testing.FakeGlassAuth(users={"czzs": testing.FakeUser("pw", name="张三")})
    app, _ = testing.make_app(fake, brain=brain)
    return app


def _logged_in(app):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, "czzs", "pw")
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"], "X-Requested-With": "brain-web"}


def _wait_job(app, job_id, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app.state.brain.jobs.get(job_id, OWNER)
        if job is not None and job.state in ("done", "error", "stopped"):
            return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


def _seed_local(*names: str) -> dict:
    from bll.store import db
    from bll.store.customers import create_customer

    conn = db.connect()
    ids = {}
    try:
        for name in names:
            ids[name], _ = create_customer(conn, name)
    finally:
        conn.close()
    return ids


def _local_rows() -> dict:
    from bll.store import db

    conn = db.connect()
    try:
        return {r["name"]: dict(r) for r in conn.execute("SELECT * FROM customers")}
    finally:
        conn.close()


def _read(app, client, h) -> dict:
    started = client.post("/api/customer_sync/read", headers=h).json()
    assert started["started"] is True and started["text"] == f"{sv.SYNC_READING}……", started
    job = _wait_job(app, started["job"])
    assert job.state == "done", job.error
    return client.get("/api/customer_sync/state").json()


def test_meta_is_the_desktop_wording():
    app = _app(testing.FakeBrain())
    client, _h = _logged_in(app)
    with client:
        got = client.get("/api/customer_sync/meta").json()
    assert got["label"] == "双端同步" and got["title"] == "双端同步" and got["sync"] == "同步"
    assert [t["name"] for t in got["tabs"]] == ["可能是同一家", "只在手机端", "只在电脑端", "补格子", "两边不一样"]
    assert got["heads"]["conflicts"][-1] == "用哪边" and got["heads"]["changes"][0] == "写"
    assert [d["text"] for d in got["decisions"]] == ["未定", "是同一家", "不是"]
    assert [p["text"] for p in got["picks"]] == ["不动", "用电脑端的", "用手机端的"]
    assert got["said"]["ready"] == sv.SYNC_READY and got["review_action"] == "看清单" and got["stop"] == "停止"


def test_read_writes_nothing_then_the_review_writes_what_was_ticked():
    _seed_local("米兰之窗")
    brain = testing.FakeBrain(customers=[dict(GUANLU)], me=dict(ADMIN))
    app = _app(brain)
    client, h = _logged_in(app)
    with client:
        state = _read(app, client, h)
        assert state["phase"] == "review" and state["waiting"] is True and state["notice"] is None
        assert set(_local_rows()) == {"米兰之窗"}, "读的那一段一个字不写"
        assert not [c for c in brain.calls if c[0] in ("POST", "PATCH", "DELETE")]
        view = client.post("/api/customer_sync/review", json={}, headers=h).json()
        assert view["head"] == "读到：手机端 1 家，电脑端 1 家。"
        assert [(t["title"], t["count"]) for t in view["tabs"]] == [
            ("可能是同一家（0）", 0), ("只在手机端（1）", 1), ("只在电脑端（1）", 1), ("补格子（0）", 0),
            ("两边不一样（0）", 0)]
        assert view["server_only"][0]["cells"] == ["山东冠鲁", "czzs", "联系人 王总　联系人电话 13800000000"]
        local_key = view["local_only"][0]["key"]
        assert view["local_only"][0]["cells"][0] == "米兰之窗" and view["local_only"][0]["on"] is True
        assert view["totals"] == "要写：电脑端新建 1 家、补改 0 格；手机端新建 1 家、补改 0 格。"
        off = {"ticks": {local_key: False}}
        assert client.post("/api/customer_sync/totals", json=off, headers=h).json()["totals"] == \
            "要写：电脑端新建 1 家、补改 0 格；手机端新建 0 家、补改 0 格。"
        closed = client.post("/api/customer_sync/close", json=dict(off, sync=True), headers=h).json()
        assert closed["started"] is True and closed["text"] == f"{sv.SYNCING}……"
        job = _wait_job(app, closed["job"])
        assert job.state == "done"
        state = client.get("/api/customer_sync/state").json()
        assert state["phase"] == "" and state["waiting"] is False
        assert state["notice"] == {"text": "电脑端新建 1 家、补改了 0 家的格子；手机端新建 0 家、补改了 0 家的格子。"
                                           "电脑端 1 家没勾，没建到手机端。", "tone": "info"}
        rows = _local_rows()
        assert set(rows) == {"米兰之窗", "山东冠鲁"} and rows["山东冠鲁"]["contact"] == "王总"
        assert rows["山东冠鲁"]["source"] == "brain"
        assert not [c for c in brain.calls if c[0] == "POST" and c[1].endswith("/customers")], "没勾的不建到手机端"
        client.post("/api/customer_sync/ack", headers=h)
        assert client.get("/api/customer_sync/state").json()["notice"] is None, "摆过了就清掉"


def test_only_an_admin_builds_local_only_customers_on_the_phone():
    _seed_local("米兰之窗")
    app = _app(testing.FakeBrain(customers=[dict(GUANLU)], me=dict(SALES)))
    client, h = _logged_in(app)
    with client:
        _read(app, client, h)
        view = client.post("/api/customer_sync/review", json={}, headers=h).json()
    assert view["head"] == "读到：手机端 1 家（这个账号名下的），电脑端 1 家。"
    assert view["local_only"] == [] and view["tabs"][2]["count"] == 0
    assert view["totals"] == "要写：电脑端新建 1 家、补改 0 格；手机端新建 0 家、补改 0 格。"


def test_deciding_a_pair_recomputes_and_the_candidates_page_only_grows():
    ids = _seed_local("示例市示例幕墙工程有限公司")
    server = {"id": 7, "name": "示例幕墙", "owner_username": "czzs", "address": "示例市", "contacts": []}
    app = _app(testing.FakeBrain(customers=[server], me=dict(ADMIN)))
    client, h = _logged_in(app)
    lid = ids["示例市示例幕墙工程有限公司"]
    with client:
        _read(app, client, h)
        view = client.post("/api/customer_sync/review", json={}, headers=h).json()
        assert [(c["lid"], c["sid"], c["decision"], c["enabled"]) for c in view["candidates"]] == [(lid, 7, "", True)]
        assert view["totals"].endswith("还没认定的 1 对两边都不动。")
        same = client.post("/api/customer_sync/decide", json={"lid": lid, "sid": 7, "value": "same"}, headers=h).json()
        assert [(c["decision"], c["enabled"]) for c in same["candidates"]] == [("same", True)], "认过的留在原处、改得回来"
        assert same["tabs"][0]["count"] == 1 and same["server_only"] == [] and same["local_only"] == []
        assert [c["cells"][3] for c in same["changes"]] == ["地址", "业务员"], "认成同一家：那一对的格子出现在补格子里"
        assert "还没认定" not in same["totals"]
        undone = client.post("/api/customer_sync/decide", json={"lid": lid, "sid": 7, "value": ""}, headers=h).json()
        assert undone["candidates"][0]["decision"] == "" and undone["server_only"] == [], "没定的两边都不动"
        assert undone["totals"].endswith("还没认定的 1 对两边都不动。")
        bad = client.post("/api/customer_sync/decide", json={"lid": 999, "sid": 7, "value": "same"}, headers=h)
        assert bad.status_code == 400


def test_nothing_to_review_writes_quietly_and_says_both_sides_match():
    app = _app(testing.FakeBrain(customers=[], me=dict(ADMIN)))
    client, h = _logged_in(app)
    with client:
        state = _read(app, client, h)
    assert state["phase"] == "" and state["waiting"] is False
    assert state["notice"] == {"text": sv.SYNC_NOTHING, "tone": "info"}


def test_closing_the_review_writes_nothing_and_later_calls_say_it_is_gone():
    _seed_local("米兰之窗")
    brain = testing.FakeBrain(customers=[dict(GUANLU)], me=dict(ADMIN))
    app = _app(brain)
    client, h = _logged_in(app)
    with client:
        _read(app, client, h)
        closed = client.post("/api/customer_sync/close", json={"sync": False}, headers=h).json()
        assert closed == {"started": False, "text": sv.SYNC_DROPPED, "tone": "info"}
        assert client.get("/api/customer_sync/state").json()["phase"] == ""
        gone = client.post("/api/customer_sync/review", json={}, headers=h)
        assert gone.status_code == 409 and gone.json()["detail"] == sv.SYNC_DROPPED
        assert client.post("/api/customer_sync/totals", json={}, headers=h).status_code == 409
    assert set(_local_rows()) == {"米兰之窗"}
    assert not [c for c in brain.calls if c[0] in ("POST", "PATCH", "DELETE")]


def test_an_account_switch_between_reading_and_writing_writes_nothing():
    _seed_local("米兰之窗")
    brain = testing.FakeBrain(customers=[dict(GUANLU)], me=dict(ADMIN))
    app = _app(brain)
    client, h = _logged_in(app)
    with client:
        _read(app, client, h)
        brain.me = {"username": "someone_else", "membership": "admin"}
        closed = client.post("/api/customer_sync/close", json={"sync": True}, headers=h).json()
        _wait_job(app, closed["job"])
        notice = client.get("/api/customer_sync/state").json()["notice"]
    assert notice == {"text": f"{sv.SYNC_FAILED}{ACCOUNT_CHANGED}", "tone": "warn"}
    assert set(_local_rows()) == {"米兰之窗"}


class _SlowBrain(testing.FakeBrain):
    """客户列表那一页等放行才回（测「读到一半按停止」「正在读时再点」）。"""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.gate = threading.Event()
        self.arrived = threading.Event()

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/api/customers") and request.method == "GET":
            self.arrived.set()
            self.gate.wait(5)
        return super().handle(request)


def test_stop_while_reading_writes_nothing_and_a_second_click_only_says_it_is_running():
    brain = _SlowBrain(customers=[dict(GUANLU)], me=dict(ADMIN))
    app = _app(brain)
    client, h = _logged_in(app)
    with client:
        started = client.post("/api/customer_sync/read", headers=h).json()
        assert brain.arrived.wait(5)
        again = client.post("/api/customer_sync/read", headers=h).json()
        assert again["started"] is False and again["text"] == sv.SYNC_RUNNING
        state = client.get("/api/customer_sync/state").json()
        assert state["phase"] == "reading" and state["job"] == started["job"]
        assert client.post(f"/api/jobs/{started['job']}/stop", headers=h).status_code == 200
        brain.gate.set()
        job = _wait_job(app, started["job"])
        assert job.state == "stopped"
        state = client.get("/api/customer_sync/state").json()
    assert state["phase"] == "" and state["notice"] == {"text": CANCELLED_BEFORE_WRITE, "tone": "info"}
    assert set(_local_rows()) == set()


def test_without_the_brain_server_it_says_why_and_starts_nothing():
    app = _app(None)                      # 测试断着网：连不上明言大脑
    client, h = _logged_in(app)
    with client:
        got = client.post("/api/customer_sync/read", headers=h).json()
        assert got["started"] is False and got["tone"] == "warn" and got["text"].startswith(sv.SYNC_FAILED)
        assert client.get("/api/customer_sync/state").json()["phase"] == ""
        assert client.post("/api/customer_sync/read", headers={"X-Requested-With": "brain-web"}).status_code == 403


def test_another_login_does_not_see_this_logins_review():
    _seed_local("米兰之窗")
    app = _app(testing.FakeBrain(customers=[dict(GUANLU)], me=dict(ADMIN)))
    first, h1 = _logged_in(app)
    second, _h2 = _logged_in(app)
    with first, second:
        _read(app, first, h1)
        assert first.get("/api/customer_sync/state").json()["waiting"] is True
        other = second.get("/api/customer_sync/state").json()
    assert other == {"phase": "", "job": "", "waiting": False, "notice": None}
