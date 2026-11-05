"""网页版核对页的核对要求（2026-11-04）：`check/run` 收「核对要求」打的字（`focus`）与每份文件「核对项」勾的（`pick`），
判据就是电脑版那一份（`bll/check/focus` 经 `orchestrate.run_boxes`）；结果里带每份文件可以挑的东西（`catalogs`）。

只用暂存的文件（浏览器交上来的那种），不经云端取件。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from web.server import testing  # noqa: E402

HTTPS = "https://testserver"

A_CSV = "玻璃编号,宽,高,数量\nBL-1,1000,2000,2\nBL-2,1500,2000,1\nBL-3,1200,2000,1\n"
B_CSV = "玻璃编号,宽,高,数量\nBL-1,1000,2000,2\nBL-2,1510,2000,1\nBL-3,1200,2000,4\n"


def _logged_in(app):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, "czzs", "pw")
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def _wait_job(app, job_id, timeout=20.0):
    deadline = time.time() + timeout
    jobs = app.state.brain.jobs
    while time.time() < deadline:
        job = jobs.get(job_id, "jxqc|czzs")
        if job is not None and job.state in ("done", "error", "stopped"):
            return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


def _upload(client, h, name, data):
    got = client.post("/api/uploads", params={"name": name}, content=data, headers=h)
    assert got.status_code == 200, got.text
    return got.json()["token"]


@pytest.fixture
def ready():
    app, _fake = testing.make_app()
    client, h = _logged_in(app)
    with client:                      # 一整条用例开着同一次 lifespan（关掉之后任务池就停了）
        a = _upload(client, h, "甲.csv", ("﻿" + A_CSV).encode("utf-8"))
        b = _upload(client, h, "乙.csv", ("﻿" + B_CSV).encode("utf-8"))
        yield app, client, h, f"staged-{a}", f"staged-{b}"


def _run(app, client, h, body):
    got = client.post("/api/check/run", json=body, headers=h).json()
    job = _wait_job(app, got["job_id"])
    assert job.state == "done", job.error
    assert job.result["ok"], job.result
    return job.result


def _texts(out):
    return [ln["text"] for ln in out["view"]["lines"]]


def test_meta_carries_the_focus_names():
    from bll.check import focus as fm

    app, _fake = testing.make_app()
    client, _h = _logged_in(app)
    with client:
        got = client.get("/api/check/meta").json()["focus"]
    assert got["name"] == fm.FOCUS_NAME and got["items_title"] == fm.ITEMS_TITLE
    assert got["picks_all"] == fm.PICKS_ALL
    assert got["aspects"] == dict(fm.ASPECTS)


def test_without_a_focus_the_problems_come_first_and_each_file_has_a_catalog(ready):
    app, client, h, a, b = ready
    out = _run(app, client, h, {"boxes": [{"sources": [{"src": a}]}, {"sources": [{"src": b}]}]})
    texts = _texts(out)
    assert "发现 2 处问题：" in texts, texts
    cat = out["catalogs"][b]
    assert cat["kind"] == "table" and cat["total"] == 3
    assert [r["key"] for r in cat["rows"]] == ["BL-1", "BL-2", "BL-3"]
    assert "宽" in cat["columns"] and "数量" in cat["columns"]


def test_a_typed_focus_narrows_the_report(ready):
    app, client, h, a, b = ready
    out = _run(app, client, h, {"boxes": [{"sources": [{"src": a}]}, {"sources": [{"src": b}]}], "focus": "BL-2"})
    texts = _texts(out)
    assert "这一次只核编号 BL-2。" in texts, texts
    assert "另有 1 处问题不在这次要求里，没摆出来。" in texts
    joined = "\n".join(texts)
    assert "发现 1 处问题：" in joined and "BL-3" not in joined.split("发现 1 处问题：", 1)[1]


def test_a_pick_on_one_file_narrows_the_report(ready):
    app, client, h, a, b = ready
    out = _run(app, client, h, {"boxes": [
        {"sources": [{"src": a}]},
        {"sources": [{"src": b, "pick": {"items": ["BL-3"], "aspects": [], "columns": []}}]},
    ]})
    joined = "\n".join(_texts(out))
    assert "这一次只核编号 BL-3。" in joined, joined
    assert "发现 1 处问题：" in joined and "BL-2" not in joined.split("发现 1 处问题：", 1)[1]


def test_a_focus_longer_than_the_limit_is_refused(ready):
    app, client, h, a, b = ready
    got = client.post("/api/check/run", json={"boxes": [{"sources": [{"src": a}]}], "focus": "字" * 401},
                      headers=h)
    assert got.status_code == 422
