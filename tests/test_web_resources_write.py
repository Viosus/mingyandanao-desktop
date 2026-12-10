# -*- coding: utf-8 -*-
"""网页版资源页的写那一半（2026-10-26 网页版第 2 期）：导入、放入已制合同、改单据类型、删除、新建、订单号、状态。

钉的是：干活的是电脑版同一份 bll（结果那一句逐字是 bll 给的）；暂存的文件导完了按「上没上云」收拾；
删除先问、问的是电脑版确认框那一句；只看已确认的账号碰不到别的单、也建不了单。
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

from web.server import staging, testing  # noqa: E402

HTTPS = "https://testserver"


def _seed() -> dict:
    from bll.store import db

    conn = db.connect()
    ids: dict = {}
    for key, no, customer, status in (("A", "JX260910001", "山东冠鲁玻璃", "complete"),
                                      ("B", "JX260805001", "别家", "collecting")):
        ids[key] = conn.execute("INSERT INTO orders(order_no, customer, status) VALUES(?,?,?)",
                                (no, customer, status)).lastrowid
    for key, name, order_key, kind in (("f1", "合同一.pdf", "A", "contract"), ("f2", "料单二.xls", "A", "material_list"),
                                       ("fb", "B的图.dxf", "B", "drawing")):
        ids[key] = conn.execute(
            "INSERT INTO files(order_id, sha256, src_path, doc_kind, customer) VALUES(?,?,?,?,?)",
            (ids[order_key], key, f"D:/客户/{name}", kind, "山东冠鲁玻璃" if order_key == "A" else "别家")).lastrowid
    conn.commit()
    conn.close()
    return ids


def _logged_in(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def _wait_job(app, job_id, timeout=10.0):
    deadline = time.time() + timeout
    jobs = app.state.brain.jobs
    while time.time() < deadline:
        for owner in ("jxqc|czzs", "jxqc|czwds"):
            job = jobs.get(job_id, owner)
            if job is not None and job.state in ("done", "error", "stopped"):
                return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


def _upload(client, h, name, data):
    got = client.post("/api/uploads", params={"name": name}, content=data, headers=h)
    assert got.status_code == 200, got.text
    return got.json()["token"]


@pytest.fixture
def seeded():
    app, fake = testing.make_app()
    ids = _seed()
    return app, fake, ids


def _row(fid):
    from bll.store import db

    conn = db.connect()
    try:
        row = conn.execute("SELECT * FROM files WHERE id = ?", (int(fid),)).fetchone()
        return dict(row) if row is not None else None
    finally:
        conn.close()


def test_import_into_a_folder_uses_the_desktop_import_and_keeps_the_staged_copy_when_not_on_cloud(seeded):
    app, _fake, ids = seeded
    client, h = _logged_in(app)
    with client:
        token = _upload(client, h, "冠鲁说明.txt", "这一单要精磨四边。".encode("utf-8"))
        job_id = client.post("/api/resources/import", json={"tokens": [token], "order_id": ids["A"]},
                             headers=h).json()["job_id"]
        job = _wait_job(app, job_id)
    assert job.state == "done", job.error
    result = job.result
    assert "已处理 1 份文件" in result["result"] and "JX260910001" in result["result"]
    assert result["file_ids"], result
    row = _row(result["file_ids"][0])
    assert row["order_id"] == ids["A"]
    staged = Path(row["src_path"])
    assert staged.name == "冠鲁说明.txt" and staged.exists(), "没上云的留着（src_path 指着它）"
    assert (staged.parent / staging.USED_MARK).exists()
    progress = [e for e in job.events if e["event"] == "progress"]
    assert progress and progress[-1]["data"]["verb"] == "正在导入"


def test_import_into_a_folder_the_person_cannot_see_is_refused(seeded):
    app, fake, ids = seeded
    fake.users["czwds"] = testing.FakeUser("pw3", membership="pro", name="王", caps=None,
                                           limits=("orders.confirmed_only",))
    client, h = _logged_in(app, "czwds", "pw3")
    with client:
        token = _upload(client, h, "a.txt", b"x")
        got = client.post("/api/resources/import", json={"tokens": [token], "order_id": ids["B"]}, headers=h)
        made = client.post("/api/resources/orders", json={"customer": "新客户"}, headers=h)
    assert got.status_code == 404
    assert made.status_code == 400 and made.json()["detail"]


def test_tokens_of_someone_else_are_not_usable(seeded):
    app, fake, ids = seeded
    fake.users["czls"] = testing.FakeUser("pw2", name="李四")
    a, ha = _logged_in(app)
    b, hb = _logged_in(app, "czls", "pw2")
    with a, b:
        token = _upload(a, ha, "a.txt", b"x")
        got = b.post("/api/resources/import", json={"tokens": [token], "order_id": ids["A"]}, headers=hb)
    assert got.status_code == 400 and got.json()["detail"] == staging.NO_FILE


def test_doc_kind_one_and_many_say_what_the_desktop_says(seeded):
    from bll.store import folder_actions

    app, _fake, ids = seeded
    client, h = _logged_in(app)
    with client:
        kinds = client.get("/api/resources/doc_kinds").json()
        one = client.post("/api/resources/files/doc_kind", json={"ids": [ids["f1"]], "kind": "drawing"}, headers=h)
        many = client.post("/api/resources/files/doc_kind", json={"ids": [ids["f1"], ids["f2"]], "kind": "contract"},
                           headers=h)
        bad = client.post("/api/resources/files/doc_kind", json={"ids": [ids["f1"]], "kind": "nonsense"}, headers=h)
        final = client.post("/api/resources/files/doc_kind", json={"ids": [ids["f2"]], "kind": kinds["final"]},
                            headers=h)
    assert any(k["key"] == "contract" for k in kinds["kinds"])
    assert one.json()["result"] and "图纸" in one.json()["result"]
    assert many.json()["result"] == folder_actions.doc_kinds_said(2, "contract")
    assert bad.status_code == 400
    assert final.status_code == 200 and _row(ids["f2"])["doc_kind"] == kinds["final"]


def test_delete_files_asks_first_with_the_desktop_sentence(seeded):
    from bll.store import folder_actions

    app, _fake, ids = seeded
    client, h = _logged_in(app)
    with client:
        ask = client.post("/api/resources/files/delete", json={"ids": [ids["f1"]]}, headers=h).json()
        assert _row(ids["f1"]) is not None, "只问不删"
        done = client.post("/api/resources/files/delete", json={"ids": [ids["f1"]], "confirm": True}, headers=h).json()
    assert ask == {"ask": folder_actions.delete_files_question(["合同一.pdf"], 1)}
    assert done["result"] and _row(ids["f1"]) is None


def test_delete_order_asks_like_the_button_or_the_menu(seeded):
    from bll.store import db, folder_actions

    app, _fake, ids = seeded
    client, h = _logged_in(app)
    with client:
        button = client.post("/api/resources/orders/delete", json={"ids": [ids["A"]], "via": "button"},
                             headers=h).json()
        menu = client.post("/api/resources/orders/delete", json={"ids": [ids["A"], ids["B"]]}, headers=h).json()
        done = client.post("/api/resources/orders/delete", json={"ids": [ids["B"]], "confirm": True},
                           headers=h).json()
    assert button["ask"] == "删除订单号「JX260910001」这一单？"
    assert menu["ask"] == folder_actions.delete_rows_question(2, "订单")
    assert done["result"]
    conn = db.connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM orders WHERE id = ?", (ids["B"],)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM files WHERE id = ?", (ids["fb"],)).fetchone()[0] == 1, "名下单据保留"
    finally:
        conn.close()


def test_create_order_then_fill_number_and_mark_complete(seeded):
    from bll.store import db

    app, _fake, _ids = seeded
    client, h = _logged_in(app)
    with client:
        made = client.post("/api/resources/orders", json={"customer": "青岛沐鑫", "project_name": "门店"},
                           headers=h).json()
        oid = made["order_id"]
        assert made["result"].startswith("已新建一单，已打开") and made["result"].endswith("的文件夹，0 份文件。")
        filled = client.post(f"/api/resources/orders/{oid}/order_no", json={"order_no": "jx261026001"},
                             headers=h).json()
        clash = client.post(f"/api/resources/orders/{oid}/order_no", json={"order_no": "JX260910001"}, headers=h)
        status = client.post("/api/resources/orders/status", json={"ids": [oid], "status": "complete"},
                             headers=h).json()
        wrong = client.post("/api/resources/orders/status", json={"ids": [oid], "status": "topping_up"}, headers=h)
    assert filled["result"] and "JX261026001" in filled["result"]
    assert clash.status_code == 400
    assert status["result"]
    assert wrong.status_code == 400
    conn = db.connect()
    try:
        row = conn.execute("SELECT order_no, status, customer FROM orders WHERE id = ?", (oid,)).fetchone()
    finally:
        conn.close()
    assert (row["order_no"], row["status"], row["customer"]) == ("JX261026001", "complete", "青岛沐鑫")


def test_put_final_contracts_registers_without_parsing(seeded):
    from bll.store.customer_overview import FINAL_CONTRACT_KIND

    app, _fake, ids = seeded
    client, h = _logged_in(app)
    with client:
        token = _upload(client, h, "冠鲁成品合同.pdf", b"%PDF-1.4\n%%EOF\n")
        job_id = client.post("/api/resources/final_contracts", json={"tokens": [token], "order_id": ids["A"]},
                             headers=h).json()["job_id"]
        job = _wait_job(app, job_id)
    assert job.state == "done", job.error
    assert job.result["result"].startswith("已放入已制合同 1 份"), job.result
    from bll.store import db

    conn = db.connect()
    try:
        row = conn.execute("SELECT doc_kind, order_id FROM files WHERE src_path LIKE ?", ("%冠鲁成品合同.pdf",)).fetchone()
    finally:
        conn.close()
    assert (row["doc_kind"], row["order_id"]) == (FINAL_CONTRACT_KIND, ids["A"])


def test_bind_files_moves_them_and_the_picker_lists_orders(seeded):
    from bll.store import folder_actions

    app, _fake, ids = seeded
    client, h = _logged_in(app)
    with client:
        picker = client.get("/api/resources/order_picker").json()
        moved = client.post("/api/resources/files/bind", json={"ids": [ids["f1"]], "order_id": ids["B"]},
                            headers=h).json()
        unbound = client.post("/api/resources/files/bind", json={"ids": [ids["f2"]], "order_id": None},
                              headers=h).json()
    assert picker["unbind"] == folder_actions.UNBIND_LABEL
    assert {o["id"] for o in picker["orders"]} == {ids["A"], ids["B"]}
    assert moved["result"] and _row(ids["f1"])["order_id"] == ids["B"]
    assert unbound["result"] and _row(ids["f2"])["order_id"] is None


def test_folder_file_tab_serves_a_server_export_that_never_reached_the_cloud(seeded):
    """这台服务器自己导出的产物上云没成：本体在导出目录里，文件页签照样取得到；别的没上云的照旧说取不到。"""
    from bll.exports import export_root
    from bll.store import db

    app, _fake, ids = seeded
    out = Path(export_root()) / "台账_测试.xlsx"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(b"PK\x03\x04 ledger")
    outside = Path(export_root()).parent / "别处.xlsx"
    outside.write_bytes(b"PK\x03\x04 elsewhere")
    conn = db.connect()
    try:
        fid = conn.execute("INSERT INTO files(order_id, sha256, src_path, doc_kind) VALUES(?,?,?,?)",
                           (ids["A"], "ledger1", str(out), "export")).lastrowid
        stray = conn.execute("INSERT INTO files(order_id, sha256, src_path, doc_kind) VALUES(?,?,?,?)",
                             (ids["A"], "ledger2", str(outside), "export")).lastrowid
        conn.commit()
    finally:
        conn.close()
    client, _h = _logged_in(app)
    with client:
        got = client.get(f"/api/files/{fid}/content")
        refused = client.get(f"/api/files/{stray}/content")
    assert got.status_code == 200 and got.content == b"PK\x03\x04 ledger"
    assert refused.status_code == 404, "导出目录外的不给"
