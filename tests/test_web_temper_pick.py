"""网页版审单详情：「钢化」那一行「逐片…」那扇窗（2026-12-07 用户第 12 条，`bll/inbox/temper_pick`，电脑版同一份）。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from bll.inbox import temper_pick  # noqa: E402
from web.server import testing  # noqa: E402

HTTPS = "https://testserver"
TWO = "6mm钢化+12A+6mm钢化"


def _logged_in(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def _seed() -> int:
    from bll.store import db

    conn = db.connect()
    oid = int(conn.execute("INSERT INTO orders(order_no, customer, project_name, order_date, status)"
                           " VALUES(?,?,?,?,?)", ("JX260910001", "山东冠鲁玻璃", "项目A", "2026-09-10",
                                                  "complete")).lastrowid)
    fid = int(conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind) VALUES(?,?,?,?,?)",
                           (oid, "a" * 64, "C:/资料/料单.xls", "xls", "material")).lastrowid)
    ml = int(conn.execute("INSERT INTO material_lists(order_id, file_id, project_name) VALUES(?,?,?)",
                          (oid, fid, "项目A")).lastrowid)
    for i, (w, h) in enumerate(((1200, 800), (1500, 900)), 1):
        conn.execute("INSERT INTO material_lines(material_list_id, glass_no, product_config, width_mm, height_mm, qty)"
                     " VALUES(?,?,?,?,?,?)", (ml, f"BL-{i}", TWO, w, h, 1))
    conn.commit()
    conn.close()
    return oid


def _item(tab: dict, key: str) -> dict:
    for g in tab["groups"]:
        for it in g.get("items") or ():
            if it["key"] == key:
                return it
    raise AssertionError(f"页签上没有 {key}")


def test_the_temper_row_opens_the_same_dialog_data_and_saves():
    app, _fake = testing.make_app()
    oid = _seed()
    client, h = _logged_in(app)
    with client:
        tab = client.get(f"/api/inbox/{oid}", params={"fresh": 1}).json()
        row = _item(tab, "temper")
        assert row["temper_pick"] == "逐片…"
        assert any(m["key"] == "temper" for m in row["menu"])
        data = client.get(f"/api/inbox/{oid}/temper").json()
        assert data["texts"]["title"] == "逐片选钢化" and data["options"] == list(temper_pick.LABELS)
        g = data["groups"][0]
        assert g["text"] == f"{TWO}（2 行）"
        assert [x["doc"] for x in g["layers"]] == ["全钢", "全钢"]
        assert [r["text"] for r in g["rows"]] == ["BL-1 1200×800 × 1", "BL-2 1500×900 × 1"]
        rk = g["rows"][1]["key"]
        got = client.post(f"/api/inbox/{oid}/temper", json={"groups": {g["key"]: ["", "半钢"]},
                                                            "pieces": {rk: ["弯钢", ""], "别的键": ["全钢"]}},
                          headers=h).json()
        assert got["ok"] and got["result"] == "已记下「钢化（逐片）」：改了 2 条"
        assert "全钢+半钢" in _item(got, "temper")["value"]
        again = client.get(f"/api/inbox/{oid}/temper").json()
        assert again["groups"][0]["picks"] == ["", "半钢"]
        assert again["groups"][0]["rows"][1]["picks"] == ["弯钢", ""]
