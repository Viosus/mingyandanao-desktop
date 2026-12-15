# -*- coding: utf-8 -*-
"""网页版知识库那几条写接口的闸（2026-11-08 安全评估；知识库原件与文件夹那一笔的上线第 2 步，单独先发）。

原先三处漏的：
- `/knowledge/drop/ask`、`/knowledge/drop` 只看页签名是不是 pages / industry，**没过 `_check_tab`**：看不到公司知识库的人
  （限制 `kb.hidden`）照样把文件导进公司知识；
- `/knowledge/drop` 收资源页拖来的库里的文件是按编号收的，**没过 `hidden_file_ids`**：只看收集完全的账号按编号就能把
  看不到的订单文件夹里的文件读进知识库（读全文、写要点、存成公司知识页之后谁都看得见）；
- 知识库的写接口都没挂 `WRITABLE`：没岗位的外协人员（或管理员给外协岗位多勾了知识库）在网页上改得了公司知识。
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
from tests.every_row import every_row

HTTPS = "https://testserver"


def _client(app, username, password):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def _app():
    app, fake = testing.make_app()
    fake.users["kbh"] = testing.FakeUser("pw2", name="看不到知识库", limits=("kb.hidden",))
    fake.users["czwds"] = testing.FakeUser("pw3", name="王德石", limits=("orders.confirmed_only",))
    fake.users["wx"] = testing.FakeUser("pw4", membership="basic", name="外协王", caps=(),
                                        limits=("files.shared_only",), outsourcer=True)
    return app, fake


def _seed_hidden_file() -> int:
    """一单还在收集中（只看收集完全的账号看不见）、挂着一份文件：回那份文件的编号。"""
    from bll.config import data_root
    from bll.store import db

    conn = db.connect()
    try:
        oid = int(conn.execute("INSERT INTO orders(order_no, customer, status) VALUES(?,?,?)",
                               ("JX260901009", "乙客户", "collecting")).lastrowid)
        folder = data_root() / "exports"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "乙客户合同.pdf"
        path.write_bytes(b"%PDF-1.4 hidden")
        fid = int(conn.execute(
            "INSERT INTO files(order_id, sha256, src_path, doc_kind, customer, kind) VALUES(?,?,?,?,?,?)",
            (oid, "cd" * 32, str(path), "contract", "乙客户", "pdf")).lastrowid)
        conn.commit()
        return fid
    finally:
        conn.close()


@every_row("url", ["/api/knowledge/drop/ask", "/api/knowledge/drop"])
def test_an_account_that_cannot_see_the_knowledge_base_cannot_drop_files_into_it(url):
    from bll.auth import limits

    app, _fake = _app()
    client, h = _client(app, "kbh", "pw2")
    with client:
        r = client.post(url, json={"tab": "pages", "files": [{"id": 1, "name": "工艺.docx"}]}, headers=h)
    assert r.status_code == 403, r.text
    assert r.json()["detail"] == limits.tab_hidden_said("pages") + "。"


def test_drop_refuses_library_files_the_account_cannot_see_and_starts_nothing():
    from bll.store.customer_overview import hidden_file_said

    app, _fake = _app()
    fid = _seed_hidden_file()
    client, h = _client(app, "czwds", "pw3")
    with client:
        r = client.post("/api/knowledge/drop", json={"tab": "pages", "files": [{"id": fid, "name": "乙客户合同.pdf"}]},
                        headers=h)
    assert r.status_code == 403, r.text
    assert r.json()["detail"].endswith("，没有导入。")
    assert r.json()["detail"].startswith(hidden_file_said()[:8])
    jobs = app.state.brain.jobs.list("jxqc|czwds")
    assert not [j for j in jobs if j.kind == "knowledge_drop"], "看不见的文件一份都不该交给后台去读"


@every_row("method,url,body", [
    ("post", "/api/knowledge/save", {"tab": "pages", "fields": {"title": "试一页"}}),
    ("post", "/api/knowledge/confirm", {"tab": "pages", "ids": ["db:1"]}),
    ("post", "/api/knowledge/delete", {"tab": "pages", "ids": ["db:1"], "confirm": True}),
    ("post", "/api/knowledge/import", {"tab": "pages", "tokens": []}),
    ("post", "/api/knowledge/drop/ask", {"tab": "pages", "files": [{"id": 1, "name": "a.pdf"}]}),
    ("post", "/api/knowledge/drop", {"tab": "pages", "files": [{"id": 1, "name": "a.pdf"}]}),
    ("post", "/api/knowledge/section", {"tab": "pages", "ids": ["db:1"]}),
    ("post", "/api/knowledge/internal", {"tab": "pages", "ids": ["db:1"]}),
    ("post", "/api/knowledge/normalize", {"dict_type": "customer", "variant": "甲", "standard": "甲公司"}),
    ("post", "/api/knowledge/normalize/delete", {"ids": [1]}),
    ("put", "/api/knowledge/memory/1", {"text": "改一句"}),
    ("post", "/api/knowledge/memory/delete", {"ids": [1], "confirm": True}),
])
def test_an_outsourcer_cannot_change_the_knowledge_base(method, url, body):
    from bll.auth import limits

    app, _fake = _app()
    client, h = _client(app, "wx", "pw4")
    with client:
        r = getattr(client, method)(url, json=body, headers=h)
    assert r.status_code == 403, (url, r.status_code, r.text)
    assert r.json()["detail"] == limits.READ_ONLY_SAID + "。"


def test_an_ordinary_employee_still_gets_the_drop_question():
    from bll.knowledge import maintain

    app, _fake = _app()
    client, h = _client(app, "czzs", "pw")
    with client:
        r = client.post("/api/knowledge/drop/ask", json={"tab": "pages", "files": [{"id": 1, "name": "工艺.docx"}]},
                        headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["title"] == maintain.import_question(["工艺.docx"])[0]
