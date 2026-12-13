# -*- coding: utf-8 -*-
"""网页版「AI审单」页（2026-11-08，`web/server/routers/audit.py` + `InboxHub` 散件那一路）。

钉住：上传几份 → 登记成散件（不建单）→ 散件的审单详情（2026-12-12 起能答：只有填写、确认、撤回，另见
`tests/test_web_audit_loose_answers.py`）；后台那一份收件箱散件与订单轮流、结论不进订单那几样；
放进云文件夹（已有 / 新建，全在别处不建空单）；岗位与只读账号的门；别人的散件（有限制的人）收不进来；资源页那一条带各组几单。
零联网、零真模型（conftest 的会话级兜底）。
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from web.server import testing  # noqa: E402

HTTPS = "https://testserver"


def _logged_in(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def _wait_job(app, job_id, owner="jxqc|czzs", timeout=20.0):
    deadline = time.time() + timeout
    jobs = app.state.brain.jobs
    while time.time() < deadline:
        job = jobs.get(job_id, owner)
        if job is not None and job.state in ("done", "error", "stopped"):
            return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


def _upload(client, h, name, data):
    got = client.post("/api/uploads", params={"name": name}, content=data, headers=h)
    assert got.status_code == 200, got.text
    return got.json()["token"]


def _count(table):
    from bll.store import db

    conn = db.connect()
    try:
        return int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
    finally:
        conn.close()


def _register(app, client, h, *files):
    tokens = [_upload(client, h, name, data) for name, data in files]
    got = client.post("/api/audit/loose", json={"tokens": tokens}, headers=h)
    assert got.status_code == 200, got.text
    job = _wait_job(app, got.json()["job_id"])
    assert job.state == "done", job.error if hasattr(job, "error") else job
    return job.result


@pytest.fixture
def app():
    a, fake = testing.make_app()
    a.fake = fake
    return a


def test_uploaded_files_become_loose_files_and_the_tab_answers_only_fill_confirm_clear(app):
    client, h = _logged_in(app)
    with client:
        orders = _count("orders")
        got = _register(app, client, h, ("下单资料.txt", "业务员：张三\n无返利".encode("utf-8")))
        ids = got["file_ids"]
        assert len(ids) == 1 and got["audit_key"] and _count("orders") == orders, "不建单"
        look = client.get("/api/audit/loose", params={"ids": ",".join(map(str, ids))}).json()
        # 2026-12-12 起散件那一页能答（`bll/inbox/loose_answers`）：右键只有填写、确认、撤回、打开出处文件
        assert look["audit_key"] == got["audit_key"] and look["inbox"]["read_only"] is False
        assert look["inbox"]["loose"] is True and look["files"][0]["state"] in ("read", "unread", "skipped")
        assert look["corner"] and look["state"]["audit_key"] == got["audit_key"]
        for g in look["inbox"]["groups"]:
            for it in g.get("items") or ():
                assert set(m["key"] for m in it["menu"]) <= {"fill", "confirm", "clear", "open"}, it["name"]
                assert it["excusable"] is False and "temper_pick" not in it
        st = client.get("/api/audit/loose/state", params={"key": got["audit_key"]}).json()
        assert st["audit_key"] == got["audit_key"] and st["queued"] is False   # auto 关着：不起线程


def test_put_into_an_existing_folder_and_a_new_one(app):
    from bll.store import db

    client, h = _logged_in(app)
    with client:
        conn = db.connect()
        oid = int(conn.execute("INSERT INTO orders(order_no, customer, project_name, order_date, status)"
                               " VALUES('JX261108001','山东冠鲁玻璃','冠鲁','2026-11-08','collecting')").lastrowid)
        conn.commit()
        conn.close()
        ids = _register(app, client, h, ("料单.txt", "业务员：张三".encode("utf-8")))["file_ids"]
        orders = _count("orders")
        r = client.post("/api/audit/loose/put", json={"ids": ids, "order_id": oid}, headers=h)
        done = _wait_job(app, r.json()["job_id"]).result
        assert done["ok"] and done["attached"] == 1 and not done["created"] and _count("orders") == orders
        more = _register(app, client, h, ("合同.txt", "联系人：李四".encode("utf-8")))["file_ids"]
        r = client.post("/api/audit/loose/put", json={"ids": more, "new_order": {"customer": "山东冠鲁玻璃"}}, headers=h)
        done = _wait_job(app, r.json()["job_id"]).result
        assert done["ok"] and done["created"] and _count("orders") == orders + 1


def test_files_that_all_live_elsewhere_never_create_an_empty_order(app):
    from bll.store import db

    client, h = _logged_in(app)
    with client:
        conn = db.connect()
        oid = int(conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX261108002','甲')").lastrowid)
        fid = int(conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind) VALUES(?,?,?,?,?)",
                               (oid, "b" * 64, "C:/资料/合同.xls", "xls", "contract")).lastrowid)
        conn.commit()
        conn.close()
        orders = _count("orders")
        r = client.post("/api/audit/loose/put", json={"ids": [fid], "new_order": {"customer": "甲"}}, headers=h)
        done = _wait_job(app, r.json()["job_id"]).result
        assert not done["ok"] and _count("orders") == orders


def test_gates_role_without_the_page_and_read_only_accounts(app):
    app.fake.users["wx"] = testing.FakeUser("pw", limits=("files.shared_only",))
    client, h = _logged_in(app, "wx")
    with client:
        assert client.get("/api/audit/loose", params={"ids": "1"}).status_code == 403
        assert client.post("/api/audit/loose", json={"tokens": ["x"]}, headers=h).status_code == 403


def test_restricted_people_cannot_pull_in_someone_elses_loose_file(app):
    from bll.store import db

    app.fake.users["czwds"] = testing.FakeUser("pw", limits=("orders.confirmed_only",))
    conn = db.connect()
    other = int(conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind) VALUES(NULL,?,?,?,?)",
                             ("c" * 64, "C:/别人/报价.txt", "unknown", "unknown")).lastrowid)
    conn.execute("INSERT INTO change_log(actor, action, entity_kind, entity_id, order_id, field, old_value, new_value, note)"
                 " VALUES('someone@PC', 'import_file', 'file', ?, NULL, '', '', '报价.txt', '归到「未分类」')", (other,))
    conn.commit()
    conn.close()
    client, _h = _logged_in(app, "czwds")
    with client:
        look = client.get("/api/audit/loose", params={"ids": str(other)}).json()
        assert look["files"] == [] and look["inbox"] is None and look["dropped"] == {"hidden": [other]}


def test_resource_listing_carries_group_counts(app):
    client, _h = _logged_in(app)
    with client:
        got = client.get("/api/resources/orders").json()
        assert [g["key"] for g in got["inbox_counts"]] == ["ask", "fill", "minor", "pending", "ok", "done"]
        assert all(set(g) == {"key", "label", "level", "count"} for g in got["inbox_counts"])


def test_hub_alternates_loose_chunks_with_orders_and_keeps_loose_results_out_of_order_state(monkeypatch):
    """同一条线程：散件一批、订单一轮轮流；散件结论只在 `_loose`，不进 `_states` / `_results`。"""
    from bll.ai import availability, llm_client
    from bll.ai.llm_client import ChatResult
    from bll.store import db
    from web.server.inbox import InboxHub

    monkeypatch.setattr(llm_client, "chat", lambda messages, **kw: ChatResult(
        content=json.dumps({"items": []}), finish_reason="stop"))
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    conn = db.connect()
    oid = int(conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX261108003','甲')").lastrowid)
    fid = int(conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind) VALUES(NULL,?,?,?,?)",
                           ("d" * 64, "C:/资料/散件.txt", "unknown", "unknown")).lastrowid)
    conn.commit()
    conn.close()
    hub = InboxHub(company="jxqc", auto=True, sync=True)
    ran: list = []
    real_start = hub._start_loose_locked                                     # noqa: SLF001

    def spy_loose():
        ran.append("loose")
        real_start()

    monkeypatch.setattr(hub, "_start_loose_locked", spy_loose)
    from bll.inbox import loose

    conn = db.connect()
    key = loose.load(conn, [fid]).audit_key
    conn.close()
    state = hub.read_loose("jxqc|czzs", "czzs", [fid], key)
    assert ran == ["loose"] and state["queued"] is False
    assert (hub._loose.get(("jxqc|czzs", key)) or {}).get("result") is not None          # noqa: SLF001
    assert oid not in hub._states and 0 not in hub._states and 0 not in hub._results    # noqa: SLF001
    assert (hub._loose.get(("jxqc|other", key)) or {}).get("result") is None, "按人分开"  # noqa: SLF001


def test_hub_order_recheck_does_not_cut_a_loose_pass_and_yielded_or_replaced_groups_are_requeued_right():
    """复审（2026-11-08）：订单那一单重算不叫散件那一轮让路；散件那一轮让了路就原样排回队首；同一个人换了一组，旧的那一组不再接着排。"""
    from web.server.inbox import InboxHub

    hub = InboxHub(company="jxqc", auto=True, sync=True)

    class _Loose:
        def __init__(self, key):
            self._key, self._stop, self.yielded, self.left, self.progressed = key, False, False, 0, 0
            self.job = {"ids": [1], "username": "czzs", "reread": True}
            self.yield_asked = False

        def request_yield(self):
            self.yield_asked = True

        def request_stop(self):
            self._stop = True

    key = ("jxqc|czzs", "k1")
    work = _Loose(key)
    hub._pass, hub._loose_running = work, key                      # noqa: SLF001 - 当它正在跑
    hub._ensure_loaded = lambda: None                              # noqa: SLF001 - 不连库
    hub._enqueue = lambda *a, **k: None                            # noqa: SLF001 - 不真去排订单，只看让不让路
    hub.recheck(5)
    assert not work.yield_asked, "散件那一轮不让路"
    work.yielded = True
    hub._pass = None                                               # noqa: SLF001 - 防止 _finished 又起一轮
    with hub._lock:                                                # noqa: SLF001
        hub._pass = work                                           # noqa: SLF001
    hub._start_next = lambda: None                                 # noqa: SLF001 - 只看收尾怎么排
    hub._loose_finished(work)                                      # noqa: SLF001
    assert list(hub._loose_jobs) == [key] and hub._loose_jobs[key]["reread"] is True   # noqa: SLF001
    # 同一个人换了一组：旧的那一组跑完不再排
    hub._loose_jobs.clear()                                        # noqa: SLF001
    old = _Loose(("jxqc|czzs", "old"))
    old.left, old.progressed = 3, 2
    hub._pass, hub._loose_running = old, old._key                  # noqa: SLF001
    hub._loose_superseded.add(old._key)                            # noqa: SLF001
    hub._loose_finished(old)                                       # noqa: SLF001
    assert old._key not in hub._loose_jobs                         # noqa: SLF001
