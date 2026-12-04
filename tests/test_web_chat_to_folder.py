# -*- coding: utf-8 -*-
"""网页版明言AI 做出来的文件「存进文件夹」（2026-12-03，同电脑版 `activity/save_to_folder.py`）。

用户报「AI 规则维护功能没能把改好的文件真正上传进文件夹」：试转出来的那一份只挂了一个号、卡片上只有「下载」。现在：
- `GET /api/chat/files/folder_menu` 交「存进本单 / 存进已有文件夹 / 新建文件夹」（`format_text.products_folder_menu`）；
- `GET /api/chat/files/folders` 交挑单那一扇（不摆第三颗键）/ 新建那一扇的几格（**写在 `/chat/files/{号}` 前面**，不然被当成号）；
- `POST /api/chat/files/to_folder`：只挂了号的当「转出来的文件」交（converted），有编号的当库里的文件交；别人的号取不到。
存的那一步 monkeypatch 成假的（判据 `to_folder.put_all_into_folder` 在整理页那几份用例里钉着）。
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
OWNERS = ("jxqc|czzs", "jxqc|czls")


@pytest.fixture()
def app():
    fake = testing.FakeGlassAuth(users={"czzs": testing.FakeUser("pw", name="张三"),
                                        "czls": testing.FakeUser("pw", name="李四")})
    made, _fake = testing.make_app(fake)
    return made


def _logged_in(app, username="czzs"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, "pw")
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def _wait_job(app, job_id, timeout=20.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        for owner in OWNERS:
            job = app.state.brain.jobs.get(job_id, owner)
            if job is not None and job.state in ("done", "error", "stopped"):
                return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


def _token(app, owner="jxqc|czzs") -> tuple[str, Path]:
    from bll.config import data_path
    from web.server import chat as hub_mod

    path = Path(data_path("cache", "rule_trial", "玻璃明细_照现有规则.xlsx"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"PK\x03\x04fake")
    uc = app.state.brain.chats.get(owner)

    class _Job:
        def __init__(self):
            self.events = []

        def emit(self, kind, data):
            self.events.append((kind, data))

    job = _Job()
    hub_mod.Relay(job, uc, 1)("file_ready", {"file_id": None, "name": path.name, "path": str(path), "note": ""})
    return job.events[-1][1]["token"], path


def _fake_store(monkeypatch, calls: list):
    from bll.formats import to_folder

    def fake(conn, files, made, *, order_id=None, new_order=None, sheets=None, progress=None):
        calls.append({"files": list(files), "made": list(made), "order_id": order_id, "new_order": new_order})
        return to_folder.Packed(True, "已存进那一单。", order={"order_id": order_id})

    monkeypatch.setattr(to_folder, "put_all_into_folder", fake)


def test_the_menu_and_the_picker_come_from_the_chat_router(app):
    from bll.widgets import format_text as ft

    client, _h = _logged_in(app)
    with client:
        menu = client.get("/api/chat/files/folder_menu").json()
        assert [m["label"] for m in menu["items"]] == [label for _k, label in ft.PRODUCTS_FOLDER_MENU]
        assert menu["said"]["cancelled"] == ft.SAVE_CANCELLED
        pick = client.get("/api/chat/files/folders").json()          # 不被 /chat/files/{号} 吞掉
        assert pick["title"] == ft.TO_FOLDER_TITLE and pick["skip"] == ""
        new = client.get("/api/chat/files/folders?mode=new").json()
        assert new["new"]["title"] == ft.NEW_FOLDER_TITLE


def test_a_trial_file_with_only_a_token_is_stored_as_a_converted_product(app, monkeypatch):
    calls: list = []
    _fake_store(monkeypatch, calls)
    token, path = _token(app)
    client, h = _logged_in(app)
    with client:
        got = client.post("/api/chat/files/to_folder", headers=h,
                          json={"token": token, "name": path.name, "order_id": 7}).json()
        job = _wait_job(app, got["job_id"])
    assert job.state == "done" and job.result["ok"] and job.result["said"] == "已存进那一单。"
    assert calls[0]["order_id"] == 7 and calls[0]["files"] == []
    assert [(m.path, m.doc_kind) for m in calls[0]["made"]] == [(str(path.resolve()), "converted")]


def test_a_registered_file_goes_by_its_id(app, monkeypatch):
    calls: list = []
    _fake_store(monkeypatch, calls)
    client, h = _logged_in(app)
    with client:
        got = client.post("/api/chat/files/to_folder", headers=h,
                          json={"file_id": 37, "name": "合同.xlsx", "order_id": 9}).json()
        _wait_job(app, got["job_id"])
    assert calls[0]["made"] == [] and [f.file_id for f in calls[0]["files"]] == [37]


def test_someone_elses_token_is_not_found_and_no_target_stores_nothing(app, monkeypatch):
    calls: list = []
    _fake_store(monkeypatch, calls)
    token, _path = _token(app, owner="jxqc|czzs")
    other, h = _logged_in(app, "czls")
    with other:
        assert other.post("/api/chat/files/to_folder", headers=h,
                          json={"token": token, "order_id": 7}).status_code == 404
        no_target = other.post("/api/chat/files/to_folder", headers=h, json={"token": token}).json()
    assert no_target["ok"] is False and calls == []
