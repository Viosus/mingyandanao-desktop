# -*- coding: utf-8 -*-
"""网页版「AI审单」页「审几个文件」那一半能答了（2026-12-12 用户：「审单查出几份文件说法不一样时，人要能在审单里挑对的那一个」，
`web/server/routers/audit.py` 的 answer / answers / choose / carry，判法在 `bll/inbox/actions.write_loose` 与 `loose_answers`）。

钉住：冲突那一行下拉里交回几份资料各写的那几种 + 「其他…」；挑了就记、这一行定了、交回同 `GET` 那一份 + 那一句；
「其他…」什么都不写；要写具体的回 `dialog`（同资源页那一份，`view.pick_dialog`）；浏览器交来的审单键对不上不写；
「不算缺」这一类不收；框里拿掉了几份时上一组的答案跟过去（carry）；放进云文件夹时那一单还没有的项带进去。
零联网、零真模型（conftest 的会话级兜底）。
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


@pytest.fixture
def app():
    a, fake = testing.make_app()
    a.fake = fake
    return a


def _loose_set() -> list:
    """四份散件：两张任务单业务员张三 / 李四、合同粗磨四边、料单表尾精磨四边。"""
    from bll.store import db
    from tests.inbox_builders import add_contract, add_file, add_material, add_task_sheet

    conn = db.connect()
    try:
        a = add_file(conn, None, "任务单1.pdf", doc_kind="task_sheet")
        b = add_file(conn, None, "任务单2.pdf", doc_kind="task_sheet")
        add_task_sheet(conn, None, a, salesman="张三", task_no="JX260814051.1")
        add_task_sheet(conn, None, b, salesman="李四", task_no="JX260814051.2")
        c = add_file(conn, None, "合同.xls", doc_kind="contract")
        add_contract(conn, None, c, requirements="1、粗磨四边")
        m = add_file(conn, None, "料单.xls", doc_kind="material_list")
        add_material(conn, None, m, [("6钢+12A+6钢", 1200, 2400)], notes=["精磨四边"])
        return [a, b, c, m]
    finally:
        conn.close()


def _item(look, key):
    return next(it for g in look["inbox"]["groups"] for it in g.get("items") or () if it["key"] == key)


def _look(client, ids):
    got = client.get("/api/audit/loose", params={"ids": ",".join(map(str, ids))})
    assert got.status_code == 200, got.text
    return got.json()


def _cells(key):
    from bll.inbox import loose_answers
    from bll.store import db

    conn = db.connect()
    try:
        return loose_answers.load(conn, key)
    finally:
        conn.close()


def test_conflict_row_offers_each_files_value_and_a_pick_settles_it(app):
    client, h = _logged_in(app)
    with client:
        ids = _loose_set()
        look = _look(client, ids)
        sales = _item(look, "salesman")
        assert sales["status"] == "conflict" and sales["choice"]["other"] == "__other__"
        assert [e["value"] for e in sales["choice"]["options"]] == ["张三", "李四", "__other__"]
        assert [s["value"] for s in sales["said"]] == ["张三", "李四"]
        got = client.post("/api/audit/loose/choose", headers=h,
                          json={"ids": ids, "audit_key": look["audit_key"], "key": "salesman", "option": "张三"}).json()
        assert got["ok"] is True and got["result"] == "已记下「业务员姓名」：张三"
        assert _item(got, "salesman")["status"] == "manual" and got["audit_key"] == look["audit_key"]
        assert _cells(look["audit_key"])["salesman"]["seen"]
        again = _look(client, ids)
        assert _item(again, "salesman")["status"] == "manual", "谁再打开这几份都是同一份答案"


def test_other_writes_nothing_and_answer_fill_confirm_clear(app):
    client, h = _logged_in(app)
    with client:
        ids = _loose_set()
        key = _look(client, ids)["audit_key"]
        got = client.post("/api/audit/loose/choose", headers=h,
                          json={"ids": ids, "audit_key": key, "key": "salesman", "option": "__other__"}).json()
        assert "result" not in got and _cells(key) == {}
        r = client.post("/api/audit/loose/answer", headers=h,
                        json={"ids": ids, "audit_key": key, "key": "salesman", "action": "fill", "value": "王五"})
        assert r.status_code == 200 and r.json()["ok"] and _cells(key)["salesman"]["value"] == "王五"
        r = client.post("/api/audit/loose/answer", headers=h,
                        json={"ids": ids, "audit_key": key, "key": "salesman", "action": "clear"})
        assert r.json()["ok"] and "salesman" not in _cells(key)
        bad = client.post("/api/audit/loose/answer", headers=h,
                          json={"ids": ids, "audit_key": key, "key": "salesman", "action": "waive", "value": "x"})
        assert bad.status_code == 400, "「不算缺」是这一单的事，散件不收"
        empty = client.post("/api/audit/loose/answer", headers=h,
                            json={"ids": ids, "audit_key": key, "key": "salesman", "action": "fill", "value": " "})
        assert empty.status_code == 400


def test_a_stale_audit_key_writes_nothing(app):
    client, h = _logged_in(app)
    with client:
        ids = _loose_set()
        key = _look(client, ids)["audit_key"]
        got = client.post("/api/audit/loose/answer", headers=h,
                          json={"ids": ids[:3], "audit_key": key, "key": "salesman", "action": "fill",
                                "value": "张三"}).json()
        assert got["ok"] is False and got["audit_key"] != key and _cells(key) == {}


def test_answers_follow_the_box_and_go_into_the_folder(app):
    from bll.inbox import answers
    from bll.store import db

    client, h = _logged_in(app)
    with client:
        ids = _loose_set()
        key = _look(client, ids)["audit_key"]
        client.post("/api/audit/loose/answer", headers=h,
                    json={"ids": ids, "audit_key": key, "key": "salesman", "action": "fill", "value": "张三"})
        carried = client.post("/api/audit/loose/carry", headers=h, json={"ids": ids[:3], "from_key": key}).json()
        assert carried["carried"] == 1 and carried["audit_key"] != key
        assert _item(_look(client, ids[:3]), "salesman")["status"] == "manual"
        r = client.post("/api/audit/loose/put", headers=h, json={"ids": ids[:3], "new_order": {"customer": "山东冠鲁玻璃"}})
        done = _wait_job(app, r.json()["job_id"]).result
        assert done["ok"] and "带上人工填写 1 项" in done["said"]
        conn = db.connect()
        try:
            assert answers.load(conn, int(done["order"]["order_id"]))["salesman"]["value"] == "张三"
        finally:
            conn.close()
