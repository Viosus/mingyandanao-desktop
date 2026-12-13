# -*- coding: utf-8 -*-
"""网页版「订单号」那一窗（2026-12-12 一个文件夹几个订单号，同电脑版 `ui/widgets/order_numbers_dialog.py`）。

钉的是：整组换走电脑版同一个函数（`order_ops.set_order_numbers`，结果那一句逐字是它给的）；一个号在别的单上 400、
一个字不改；列文件夹与进文件夹都交「这一单记着的全部订单号」，检索栏补全名册收另记的号；老的 `/order_no` 照旧能用。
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

HTTPS = "https://testserver"


def _seed() -> dict:
    from bll.store import db

    conn = db.connect()
    ids = {}
    for key, no in (("A", "JX261212101"), ("B", "JX261212201")):
        ids[key] = conn.execute("INSERT INTO orders(order_no, customer, status) VALUES(?,?,?)",
                                (no, "山东冠鲁玻璃", "collecting")).lastrowid
    conn.commit()
    conn.close()
    return ids


def _logged_in(app):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, "czzs", "pw")
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def test_the_whole_set_of_numbers_is_replaced_and_listed():
    from bll.store import db, order_ops

    app, _fake = testing.make_app()
    ids = _seed()
    client, h = _logged_in(app)
    oid = ids["A"]
    with client:
        got = client.post(f"/api/resources/orders/{oid}/order_nos",
                          json={"order_nos": ["JX261212101", "jx261212102"]}, headers=h)
        clash = client.post(f"/api/resources/orders/{oid}/order_nos",
                            json={"order_nos": ["JX261212101", "JX261212201"]}, headers=h)
        twice = client.post(f"/api/resources/orders/{oid}/order_nos",
                            json={"order_nos": ["JX261212101", "JX261212101"]}, headers=h)
        rows = client.get("/api/resources/orders").json()["rows"]
        folder = client.get(f"/api/resources/folder/{oid}").json()
        choices = client.get("/api/resources/choices").json()
        old = client.post(f"/api/resources/orders/{ids['B']}/order_no", json={"order_no": "JX261212202"}, headers=h)
    assert got.status_code == 200, got.text
    assert got.json()["result"].startswith("订单号还是「JX261212101」，另记「JX261212102」"), got.json()
    assert clash.status_code == 400 and "另一单" in clash.json()["detail"]
    assert twice.status_code == 400
    conn = db.connect()
    try:
        assert order_ops.order_numbers(conn, oid) == ["JX261212101", "JX261212102"], "撞号那一次一个字没改"
    finally:
        conn.close()
    row = next(r for r in rows if r["id"] == oid)
    assert row["order_nos"] == ["JX261212101", "JX261212102"] and row["order_no"] == "JX261212101"
    assert folder["order"]["order_nos"] == ["JX261212101", "JX261212102"]
    assert "JX261212102" in choices["order_numbers"]
    assert old.status_code == 200 and "JX261212202" in old.json()["result"]


def test_the_window_reads_the_numbers_fresh_and_a_stale_set_is_refused():
    """复核（2026-12-12）：列表与文件夹里带的号是列出来那一刻的。那一窗打开之前现读（`GET …/order_nos`），整组换时交回它
    （`before`）；窗开着时别处另记了一个号（ERP 录入），整组换就不改、400 照实说——不许把人没见过的号悄悄拿掉。"""
    from bll.store import db, order_ops

    app, _fake = testing.make_app()
    ids = _seed()
    client, h = _logged_in(app)
    oid = ids["A"]
    with client:
        seen = client.get(f"/api/resources/orders/{oid}/order_nos").json()["order_nos"]
        conn = db.connect()
        try:
            order_ops.add_order_no(conn, oid, "JX261212103")          # 窗开着时 ERP 录入另记了一个
        finally:
            conn.close()
        stale = client.post(f"/api/resources/orders/{oid}/order_nos",
                            json={"order_nos": ["JX261212109"], "before": seen}, headers=h)
        fresh = client.get(f"/api/resources/orders/{oid}/order_nos").json()["order_nos"]
        ok = client.post(f"/api/resources/orders/{oid}/order_nos",
                         json={"order_nos": [*fresh, "JX261212104"], "before": fresh}, headers=h)
    assert seen == ["JX261212101"]
    assert stale.status_code == 400
    assert stale.json()["detail"] == "这一单的订单号刚被改过，现在是「JX261212101、JX261212103」，没有改。"
    assert fresh == ["JX261212101", "JX261212103"]
    assert ok.status_code == 200, ok.text
    conn = db.connect()
    try:
        assert order_ops.order_numbers(conn, oid) == ["JX261212101", "JX261212103", "JX261212104"]
    finally:
        conn.close()
