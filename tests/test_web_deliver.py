# -*- coding: utf-8 -*-
"""网页版交付页、导出台账、「按库里这一单出订单 / 合同」的前置（2026-10-26 网页版第 2 期）。

判据与那几句话是电脑版同一份（`bll/exports_flow.py`，电脑版交付页与资源页 `_export_doc` 转调它）；这里钉的是：
路由交出去的就是那一份；三条导出与台账在后台任务里出、登记进档案、交得出文件编号、拿得回来（没上云的从这个进程的导出目录交）；
带价那条没有看价权限的账号既灰着、直接调也拦；转报价那一种网页版不说「已转到报价页」；看不见的单照实说不在范围里。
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


def _seed(*, priced: bool = True, lines: bool = True) -> dict:
    """两单：A（JX260811001，标过信息收集完全，料单两片）与 B（别家，收集中，没有明细也没有合同价档）；外加一张任务单。"""
    from bll.store import db, order_ops

    conn = db.connect()
    conn.execute("INSERT INTO task_sheets(task_no, customer, project_name, salesman) VALUES"
                 "('JX260811001.1','山东冠鲁建设有限公司','一期幕墙','王五')")
    a, _ = order_ops.create_order(conn, customer="山东冠鲁建设有限公司", project_name="一期幕墙",
                                  order_date="2026-09-05", delivery_date="2026-09-30", order_no="JX260811001")
    b, _ = order_ops.create_order(conn, customer="别家", project_name="项目二", order_date="2026-09-06")
    conn.execute("UPDATE orders SET status = 'complete' WHERE id = ?", (a,))
    conn.execute("UPDATE task_sheets SET order_id = ? WHERE task_no = 'JX260811001.1'", (a,))
    fid = conn.execute("INSERT INTO files(sha256, src_path) VALUES('x','a.xls')").lastrowid
    if lines:
        ml = conn.execute("INSERT INTO material_lists(order_id, file_id, has_price) VALUES(?,?,1)", (a, fid)).lastrowid
        for i, (h, w, qty, area, price) in enumerate(((2000, 1000, 1, 2.0, 300.0), (1500, 800, 2, 2.4, 300.0)), 1):
            conn.execute(
                "INSERT INTO material_lines(material_list_id, seq, glass_no, product_config, width_mm, height_mm, qty,"
                " total_area_m2, unit_price, amount) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (ml, i, f"C{i:03d}", "6mm钢化", w, h, qty, area, price if priced else None,
                 round(area * price, 2) if priced else None))
    conn.commit()
    conn.close()
    return {"A": a, "B": b}


def _client(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, resp.json()["csrf"]


def _wait(app, job_id, owner="jxqc|czzs", timeout=20.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app.state.brain.jobs.get(job_id, owner)
        if job is not None and job.state in ("done", "error", "stopped"):
            return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


def test_deliver_page_lists_history_and_says_the_desktop_sentences():
    from bll.exports_flow import HISTORY_COLUMNS, NO_EXPORTS, contract_target_said

    app, _fake = testing.make_app()
    ids = _seed()
    client, _csrf = _client(app)
    with client:
        got = client.get("/api/deliver").json()
        assert got["columns"] == list(HISTORY_COLUMNS)
        assert got["rows"] == [] and got["note"] == NO_EXPORTS
        assert got["can_price"] is True
        assert got["contract"] == {"order_id": None, "said": contract_target_said(None)}
        one = client.get(f"/api/deliver?order_id={ids['A']}").json()
        assert one["contract"]["order_id"] == ids["A"]
        assert one["contract"]["said"] == "合同表单按资源里当前那一单（订单号 JX260811001）预填。"


def test_three_exports_run_in_jobs_register_and_download():
    app, _fake = testing.make_app()
    _seed()
    client, csrf = _client(app)
    h = {"X-CSRF-Token": csrf}
    with client:
        for what, head in (("plain", "已导出提料分单（下车间版，不含价格）:"), ("priced", "已导出带单价料单:"),
                           ("sheets", "已导出生产任务单:")):
            resp = client.post("/api/deliver/export", json={"what": what}, headers=h)
            assert resp.status_code == 200, resp.text
            job = _wait(app, resp.json()["job_id"])
            assert job.state == "done", job.error
            result = job.result
            assert result["ok"] is True, result
            assert result["said"].startswith(head) and result["said"].endswith("（没上云）"), result["said"]
            item = result["file"]
            assert isinstance(item["id"], int) and item["name"].endswith(".xlsx")
            assert item["name"] in result["said"], "网页上写文件名，不写服务器上的路径"
            assert ":\\" not in result["said"] and "/exports/" not in result["said"]
            got = client.get(f"/api/exports/files/{item['id']}/content")
            assert got.status_code == 200, got.text
            assert got.content[:2] == b"PK", "交出来的就是那份 xlsx"
            assert "attachment" in got.headers["content-disposition"]
        rows = client.get("/api/deliver").json()["rows"]
        assert len(rows) == 3, "三份都登记成导出记录（交付阶段数的就是它）"
        assert all(r["cloud"] == "还没上云" for r in rows)
        assert all(r["values"][1] == "表格" for r in rows), "类型那一格按后缀说，不摆英文码 export"


def test_export_kind_reads_the_suffix_and_never_shows_the_code():
    from bll.exports_flow import export_kind_zh

    assert export_kind_zh({"kind": "export_docx"}) == "文书"
    assert export_kind_zh({"kind": "export"}, "合同.docx") == "文书"
    assert export_kind_zh({"kind": "export"}, "提料单.xlsx") == "表格"
    assert export_kind_zh({"kind": "export"}, "没有后缀") == "未知类型"
    assert export_kind_zh({"kind": "plugin_code"}, "x.bin") == "未知类型"


def test_priced_export_is_refused_without_price_permission():
    fake = testing.FakeGlassAuth(users={"czjc": testing.FakeUser("pw", membership="basic")})
    app, _ = testing.make_app(fake)
    _seed()
    client, csrf = _client(app, "czjc")
    with client:
        assert client.get("/api/deliver").json()["can_price"] is False
        resp = client.post("/api/deliver/export", json={"what": "priced"}, headers={"X-CSRF-Token": csrf})
        assert resp.status_code == 403
        bad = client.post("/api/deliver/export", json={"what": "whatever"}, headers={"X-CSRF-Token": csrf})
        assert bad.status_code == 400


def test_export_without_material_lines_says_why_in_the_result():
    app, _fake = testing.make_app()
    _seed(lines=False)
    client, csrf = _client(app)
    with client:
        resp = client.post("/api/deliver/export", json={"what": "plain"}, headers={"X-CSRF-Token": csrf})
        job = _wait(app, resp.json()["job_id"])
        assert job.state == "done" and job.result == {"ok": False, "said": "库里没有料单明细可导出", "file": None}


def test_ledger_follows_the_filter_bar_and_names_the_customer():
    app, _fake = testing.make_app()
    _seed()
    client, csrf = _client(app)
    h = {"X-CSRF-Token": csrf}
    with client:
        resp = client.post("/api/exports/ledger", json={"customer": "山东冠鲁建设有限公司"}, headers=h)
        job = _wait(app, resp.json()["job_id"])
        assert job.state == "done", job.error
        assert job.result["ok"] is True
        assert job.result["said"] == f"已导出「山东冠鲁建设有限公司」的订单台账：{job.result['file']['name']}"
        everyone = _wait(app, client.post("/api/exports/ledger", json={}, headers=h).json()["job_id"])
        assert everyone.result["said"].startswith("已导出全部客户的订单台账：")
        wrong = _wait(app, client.post("/api/exports/ledger", json={"date_from": "2026/1/1"}, headers=h).json()["job_id"])
        assert wrong.result["ok"] is False
        assert wrong.result["said"].startswith("检索栏的条件有误，台账没有导出：")


def test_ledger_customer_falls_back_to_the_open_folder():
    from bll.exports_flow import ledger_customer
    from bll.store import db

    _seed()
    conn = db.connect()
    try:
        assert ledger_customer(conn, "山东冠鲁建设有限公司") == "山东冠鲁建设有限公司"
        assert ledger_customer(conn, "山东冠", "别家") == "别家", "半截文字不算，退回当前单的客户"
        assert ledger_customer(conn, "", "") == ""
    finally:
        conn.close()


def test_precheck_routes_like_the_desktop_and_never_claims_a_quote_page():
    app, _fake = testing.make_app()
    ids = _seed(priced=False)
    client, _csrf = _client(app)
    with client:
        got = client.get(f"/api/exports/precheck?order_id={ids['A']}&form_key=order").json()
        assert got["kind"] == "quote" and got["page"] == "pricing"
        assert got["said"] == "订单号「JX260811001」有 2 片玻璃还没有价格（料单不带价，报价也没算出来），已转到报价页。"
        assert got["stay_said"] == "订单号「JX260811001」有 2 片玻璃还没有价格（料单不带价，报价也没算出来），订单没有导出。"
        none = client.get(f"/api/exports/precheck?order_id={ids['B']}&form_key=contract").json()
        assert none["kind"] == "none" and none["page"] == ""
        assert none["said"] == none["stay_said"] == "「别家 · 项目二」这一单（订单号未提供）名下既没有料单明细，也没有合同价档，合同没有导出。"
        assert client.get(f"/api/exports/precheck?order_id={ids['A']}&form_key=x").status_code == 400
        assert client.get("/api/exports/precheck?order_id=99999&form_key=order").json()["detail"] == "这一单已经不在了。"


def test_precheck_opens_the_form_when_prices_are_complete():
    app, _fake = testing.make_app()
    ids = _seed()
    client, _csrf = _client(app)
    with client:
        got = client.get(f"/api/exports/precheck?order_id={ids['A']}&form_key=contract").json()
    assert got["kind"] == "form" and got["page"] == "form"
    assert got["params"] == {"form": "contract", "order_id": ids["A"]}
    assert got["said"] == "订单号「JX260811001」的价格齐了，已打开合同表单。"


def test_confirmed_only_account_cannot_reach_other_orders():
    fake = testing.FakeGlassAuth(users={"czwds": testing.FakeUser("pw", limits=("orders.confirmed_only",))})
    app, _ = testing.make_app(fake)
    ids = _seed()
    client, _csrf = _client(app, "czwds")
    with client:
        hidden = client.get(f"/api/exports/precheck?order_id={ids['B']}&form_key=order")
        assert hidden.status_code == 404
        assert "不在你能看的范围里" in hidden.json()["detail"]
        assert client.get(f"/api/exports/precheck?order_id={ids['A']}&form_key=contract").status_code == 200


def test_desktop_export_doc_says_the_same_as_the_shared_precheck():
    """电脑版资源页 `_export_doc` 与网页版同一份前置：一字不差。"""
    from bll.exports_flow import precheck
    from bll.store import db

    ids = _seed(priced=False)
    conn = db.connect()
    try:
        plan = precheck(conn, ids["A"], "contract", who="订单号「JX260811001」")
    finally:
        conn.close()
    assert plan.kind == "quote"
    assert plan.params == {"order_id": ids["A"], "focus": "quote", "return_to": "orders_export", "doc": "contract"}


def test_products_outside_the_export_folder_are_not_served_from_disk(tmp_path):
    """没上云的行：只有这个进程导出目录里、本系统自己写出来的产物才从磁盘交；别处的路径一律说取不到。"""
    from bll.store import db

    outside = tmp_path / "secret.xlsx"
    outside.write_bytes(b"PK")
    app, _fake = testing.make_app()
    conn = db.connect()
    fid = conn.execute("INSERT INTO files(sha256, src_path, doc_kind) VALUES('y', ?, 'export')",
                       (str(outside),)).lastrowid
    conn.commit()
    conn.close()
    client, _csrf = _client(app)
    with client:
        got = client.get(f"/api/exports/files/{fid}/content")
    assert got.status_code == 404 and got.json()["detail"] == "这份文件还没上云，网页上取不到。"
