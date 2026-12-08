# -*- coding: utf-8 -*-
"""网页版资源页文件夹「外协」「返利明细」两个页签（2026-12-07 用户第 8、6 条；`web/server/routers/folder_tabs.py`，
判据与写法在 `bll/store/outsource_tab.py`、`bll/rebate_form.py`，电脑版同一份）。

钉的是：
- 外协人员进文件夹只有「外协」一签，文件 / 概况 / 更改记录 / 已制合同一样都不给；「外协」里只看发给他自己的；别家外协进不来；
- 能外发的人：「放入外协」（暂存的文件登记不解析、单据类型外协资料、发给挑的人）、「给哪几位看」、「移到 ▸ 外协」、「移出外协」；
  不能外发的人写那几样 403、文件夹里 `can_share_out` 为假；
- 返利明细：照这一单的明细带出、存了再读照存着的、重新带出扔掉、下载交回暂存里的来源；没有看价权限 403 而且页签不摆。
零联网：假账号服务（`web.server.testing`）。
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


def _app():
    app, fake = testing.make_app()
    fake.users["czfa"] = testing.FakeUser("pw3", name="发件人", caps=("files.share_out",))
    fake.users["wx"] = testing.FakeUser("pw4", membership="basic", name="外协王", caps=(),
                                        limits=("files.shared_only",), outsourcer=True)
    fake.users["wx2"] = testing.FakeUser("pw5", membership="basic", name="外协李", caps=(),
                                         limits=("files.shared_only",), outsourcer=True)
    return app, fake


def _client(app, username, password):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def _seed() -> dict:
    from bll.store import db

    conn = db.connect()
    try:
        ids = {"A": int(conn.execute("INSERT INTO orders(order_no, customer, project_name, status) VALUES(?,?,?,?)",
                                     ("JX261207001", "甲客户", "一号楼", "collecting")).lastrowid)}
        for key, name, kind in (("a1", "合同.pdf", "contract"), ("a2", "料单.xls", "material_list")):
            ids[key] = int(conn.execute(
                "INSERT INTO files(order_id, sha256, src_path, doc_kind, customer) VALUES(?,?,?,?,?)",
                (ids["A"], f"sha-{key}", f"D:/客户/{name}", kind, "甲客户")).lastrowid)
        conn.commit()
        return ids
    finally:
        conn.close()


def _wait_job(app, job_id, owner, timeout=10.0):
    deadline = time.time() + timeout
    jobs = app.state.brain.jobs
    while time.time() < deadline:
        job = jobs.get(job_id, owner)
        if job is not None and job.state in ("done", "error", "stopped"):
            return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


def _kind(fid):
    from bll.store import db

    conn = db.connect()
    try:
        return conn.execute("SELECT doc_kind FROM files WHERE id = ?", (int(fid),)).fetchone()[0]
    finally:
        conn.close()


# ---------------------------------------------------------------- 外协

def test_an_outsourcer_only_gets_the_outsource_tab_with_his_own_files():
    app, _fake = _app()
    ids = _seed()
    staff, h = _client(app, "czfa", "pw3")
    with staff:
        r = staff.post(f"/api/resources/folder/{ids['A']}/outsource/share",
                       json={"file_ids": [ids["a1"]], "usernames": ["wx"]}, headers=h)
        assert r.status_code == 200 and r.json()["ok"], r.text
        assert [f["id"] for f in r.json()["files"]] == [ids["a1"]]
    out, _h = _client(app, "wx", "pw4")
    with out:
        folder = out.get(f"/api/resources/folder/{ids['A']}").json()
        assert [t["key"] for t in folder["tabs"]] == ["outsource"]
        assert folder["files"] == [] and folder["logs"] == [] and folder["summary"] == [] and folder["final"] == []
        assert folder["can_share_out"] is False and "1 份文件" in folder["opened"]
        tab = out.get(f"/api/resources/folder/{ids['A']}/outsource").json()
        assert [f["id"] for f in tab["files"]] == [ids["a1"]] and tab["can_write"] is False
        assert tab["files"][0]["values"][0] == "合同.pdf"
        r = out.post(f"/api/resources/folder/{ids['A']}/outsource/share",
                     json={"file_ids": [ids["a2"]], "usernames": ["wx"]}, headers=_h)
        assert r.status_code == 403
    other, _h2 = _client(app, "wx2", "pw5")
    with other:
        assert other.get(f"/api/resources/folder/{ids['A']}").status_code == 404


def test_staff_put_move_share_and_remove(monkeypatch):
    from bll.auth import outsource_admin as oa

    app, _fake = _app()
    ids = _seed()
    monkeypatch.setattr(oa, "list_outsourcers", lambda **_k: (
        [oa.Outsourcer("wx", "外协王"), oa.Outsourcer("wx2", "外协李")], ""))
    staff, h = _client(app, "czfa", "pw3")
    with staff:
        folder = staff.get(f"/api/resources/folder/{ids['A']}").json()
        assert "outsource" in [t["key"] for t in folder["tabs"]] and folder["can_share_out"] is True
        token = staff.post("/api/uploads", params={"name": "外协图纸.pdf"}, content=b"%PDF-1.4\n%%EOF\n",
                           headers=h).json()["token"]
        job_id = staff.post(f"/api/resources/folder/{ids['A']}/outsource/put",
                            json={"tokens": [token], "usernames": ["wx"]}, headers=h).json()["job_id"]
        job = _wait_job(app, job_id, "jxqc|czfa")
        assert job.state == "done" and job.result["ok"], job.error
        assert "已放入外协 1 份" in job.result["result"], job.result
        tab = staff.get(f"/api/resources/folder/{ids['A']}/outsource").json()
        assert tab["can_write"] and tab["last"] == ["wx"]
        put = next(f for f in tab["files"] if f["file_name"] == "外协图纸.pdf")
        assert put["values"][3] == "外协王" and _kind(put["id"]) == "outsource_file"
        assert put["id"] not in [f["id"] for f in staff.get(f"/api/resources/folder/{ids['A']}").json()["files"]]
        moved = staff.post(f"/api/resources/folder/{ids['A']}/outsource/move_in",
                           json={"file_ids": [ids["a2"]], "usernames": ["wx", "wx2"]}, headers=h).json()
        assert moved["ok"] and "已挪进外协 1 份" in moved["said"] and _kind(ids["a2"]) == "outsource_file"
        shared = staff.post(f"/api/resources/folder/{ids['A']}/outsource/share",
                            json={"file_ids": [ids["a2"]], "usernames": ["wx2"]}, headers=h).json()
        row = next(f for f in shared["files"] if f["id"] == ids["a2"])
        assert row["shared_to"] == ["wx2"] and row["values"][3] == "外协李"
        removed = staff.post(f"/api/resources/folder/{ids['A']}/outsource/remove",
                             json={"file_ids": [ids["a2"]]}, headers=h).json()
        assert removed["ok"] and _kind(ids["a2"]) == "unknown"
        assert ids["a2"] not in [f["id"] for f in removed["files"]]


def test_without_share_out_the_writes_are_403():
    app, _fake = _app()
    ids = _seed()
    plain, h = _client(app, "czzs", "pw")
    with plain:
        folder = plain.get(f"/api/resources/folder/{ids['A']}").json()
        assert folder["can_share_out"] is False
        tab = plain.get(f"/api/resources/folder/{ids['A']}/outsource").json()
        assert tab["can_write"] is False and tab["people"] == []
        r = plain.post(f"/api/resources/folder/{ids['A']}/outsource/move_in",
                       json={"file_ids": [ids["a1"]], "usernames": ["wx"]}, headers=h)
        assert r.status_code == 403
        assert _kind(ids["a1"]) == "contract"


# ---------------------------------------------------------------- 返利明细

def test_the_rebate_form_reads_saves_rebuilds_and_downloads(monkeypatch):
    from bll import exports_order
    from bll import rebate_form as rf

    app, _fake = _app()
    ids = _seed()
    monkeypatch.setattr(rf, "price_ok", lambda: True)
    monkeypatch.setattr(exports_order, "collect_order_sheet", lambda c, o: (
        {"items": [{"product_config": "6mm白玻钢化", "height_mm": 3356.0, "width_mm": 782.0, "qty": 1,
                    "unit_price": 675}]}, []))
    staff, h = _client(app, "czzs", "pw")
    with staff:
        folder = staff.get(f"/api/resources/folder/{ids['A']}").json()
        assert "rebate" in [t["key"] for t in folder["tabs"]]
        got = staff.get(f"/api/resources/folder/{ids['A']}/rebate").json()
        assert got["note"] == rf.FROM_ORDER and got["customer"] == "甲客户"
        assert [(r["product"], r["area"], r["total"]) for r in got["rows"]] == [("6mm白玻钢化", "2.6244", "")]
        body = {"customer": got["customer"], "project": got["project"],
                "rows": [dict(got["rows"][0], rebate_price="155")]}
        saved = staff.post(f"/api/resources/folder/{ids['A']}/rebate", json=body, headers=h).json()
        assert saved["said"] == rf.SAVED and saved["rows"][0]["total"] == "406.78"
        assert saved["totals_line"].endswith("返利总计 406.78")
        again = staff.get(f"/api/resources/folder/{ids['A']}/rebate").json()
        assert again["edited"] and again["rows"][0]["rebate_price"] == "155"
        down = staff.post(f"/api/resources/folder/{ids['A']}/rebate/download", json=body, headers=h).json()
        assert down["source"].startswith("staged-") and down["name"].endswith("返利审批表.xlsx")
        content = staff.get(f"/api/preview/src/{down['source']}/content")
        assert content.status_code == 200 and content.content[:2] == b"PK"
        rebuilt = staff.post(f"/api/resources/folder/{ids['A']}/rebate/rebuild", headers=h).json()
        assert rebuilt["said"] == rf.REBUILT and not rebuilt["edited"] and rebuilt["rows"][0]["rebate_price"] == ""


def test_the_rebate_tab_needs_price_permission(monkeypatch):
    from bll import rebate_form as rf

    app, _fake = _app()
    ids = _seed()
    monkeypatch.setattr(rf, "price_ok", lambda: False)
    staff, h = _client(app, "czzs", "pw")
    with staff:
        folder = staff.get(f"/api/resources/folder/{ids['A']}").json()
        assert "rebate" not in [t["key"] for t in folder["tabs"]]
        r = staff.get(f"/api/resources/folder/{ids['A']}/rebate")
        assert r.status_code == 403 and r.json()["detail"] == rf.NO_PRICE_SAID
        r = staff.post(f"/api/resources/folder/{ids['A']}/rebate", json={"rows": []}, headers=h)
        assert r.status_code == 403
