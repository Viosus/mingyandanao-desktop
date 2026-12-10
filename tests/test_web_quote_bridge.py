# -*- coding: utf-8 -*-
"""手机报价的桥（2026-12-04 报价改版第 8 条，`web/server/routers/quote_bridge.py` + `bll/quote/mobile.py`）。

钉的是：门（只认本机直连 + gls1、外协 403、岗位用不了「报价」403、看不到价 403、存要「存成报价文件」、流动价格表要维护价格）；
手机的订单明细照本仓算法算（同一份价、同一份品牌与利润系数）；算不出的那一行写缺什么、合计不给；品牌 / 系数核不过照样交回、`ok` 假；
存成报价文件、列出来、打开（明细照 order_item 的几格交回）；`/bridge/hello` 认得 `quote`。零联网。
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

LOCAL = ("127.0.0.1", 50123)
PARAMS = {"enabled": True, "density_t_per_m3": 2.5, "breakage_rate": 0.97, "yield_rate_default": 0.85,
          "yield_rate_min": 0.8, "yield_rate_max": 0.9, "coating_markup_divisor": 0.7, "max_width_mm": 3300,
          "max_length_mm": 13000, "profit_default": 0.7}
ITEM = {"seq": 1, "item_no": "BL-1", "spec_text_raw": "12超白钢化", "width_mm": 1000, "height_mm": 2000, "qty": 1}


@pytest.fixture
def bridge(monkeypatch):
    from bll.pricing import brand_table as bt
    from bll.store import db
    from tests import quote_mat

    monkeypatch.setattr("bll.config.load_pricing_config", lambda: {"cost_model": PARAMS})
    conn = db.connect()
    quote_mat.insert_into_db(conn, [{"charge": "raw_glass", "glass": "超白", "thickness_mm": 12, "amount": 1700,
                                     "supplier": "金晶"}])
    cat = next(r["cat"] for r in bt.rows(conn) if r.get("charge") == "mat_cat")
    monkeypatch.setattr("bll.auth.service.can_admin", lambda cfg=None: True)
    bt.add_brand(conn, cat, "信义", 1650)
    conn.close()
    app, fake = testing.make_app()
    fake.users["wx01"] = testing.FakeUser("pw", limits=("files.shared_only",), outsourcer=True)
    fake.roles[9] = {"name": "只看资源", "features": ["orders"], "builtin": False}
    fake.users["sc01"] = testing.FakeUser("pw", role=9)
    fake.users["xs01"] = testing.FakeUser("pw", membership="basic")
    return app, fake, cat


def _c(app, *, local: bool = True) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:8660", client=LOCAL if local else ("10.0.0.9", 50000))


def _h(fake, username: str = "czzs") -> dict:
    return {"X-Brain-Gls1": fake.token_for(username), "X-Brain-Name": "%E5%BC%A0%E4%B8%89"}


def test_hello_knows_quote(bridge):
    app, fake, _cat = bridge
    assert "quote" in _c(app).get("/api/bridge/hello", headers=_h(fake)).json()["features"]


def test_gates(bridge):
    app, fake, _cat = bridge
    body = {"items": [ITEM]}
    assert _c(app, local=False).post("/api/bridge/quote/compute", json=body, headers=_h(fake)).status_code == 403
    assert _c(app).post("/api/bridge/quote/compute", json=body).status_code == 401
    assert _c(app).post("/api/bridge/quote/compute", json=body, headers=_h(fake, "wx01")).status_code == 403
    assert _c(app).post("/api/bridge/quote/compute", json=body, headers=_h(fake, "sc01")).status_code == 403
    r = _c(app).post("/api/bridge/quote/compute", json={"items": []}, headers=_h(fake))
    assert r.status_code == 400 and r.json()["detail"] == "没有要报价的明细。"


def test_compute_with_brands_profit_and_a_missing_line(bridge):
    app, fake, cat = bridge
    c = _c(app)
    meta = c.get("/api/bridge/quote/meta", headers=_h(fake)).json()
    assert meta["can_see"] and meta["profit_default"] == "0.7" and meta["names"]["profit"]
    got = c.post("/api/bridge/quote/compute", json={"items": [ITEM]}, headers=_h(fake)).json()
    assert got["ok"] and got["total_yuan"] and got["total_text"] == "176.74 元" and got["profit"] == "0.7"
    line = got["lines"][0]
    assert line["seq"] == 1 and line["no"] == "BL-1" and line["amount"] and line["unit_price"] and line["reason"] == ""
    assert got["brands"][0]["cat"] == cat and got["brands"][0]["brands"] == ["金晶", "信义"]
    assert "价" not in str(got["brands"][0].get("brands")), "品牌选项里没有价"
    got = c.post("/api/bridge/quote/compute", json={"items": [ITEM], "brands": {cat: "信义"}}, headers=_h(fake)).json()
    assert got["total_text"] == "171.54 元" and got["brands"][0]["chosen"] == "信义"
    got = c.post("/api/bridge/quote/compute", json={"items": [ITEM], "profit": "1.5"}, headers=_h(fake)).json()
    assert not got["ok"] and got["said"] == "利润系数要是大于 0、不大于 1 的数。" and got["lines"]
    got = c.post("/api/bridge/quote/compute", json={"items": [ITEM, {"seq": 2, "spec_text_raw": "12超白钢化"}]},
                 headers=_h(fake)).json()
    assert got["total_yuan"] is None and got["missing"] == 1
    assert got["lines"][1]["amount"] is None and got["lines"][1]["reason"]
    got = c.post("/api/bridge/quote/compute", json={"text": "12超白钢化 1000×2000 1片"}, headers=_h(fake)).json()
    assert got["total_text"] == "176.74 元"


def test_basic_accounts_cannot_see_prices(bridge, monkeypatch):
    app, fake, _cat = bridge
    monkeypatch.setattr("bll.pricing.books.can_see_price", lambda: False)
    c = _c(app)
    assert not c.get("/api/bridge/quote/meta", headers=_h(fake, "xs01")).json()["can_see"]
    assert c.post("/api/bridge/quote/compute", json={"items": [ITEM]}, headers=_h(fake, "xs01")).status_code == 403


def test_save_list_and_open(bridge):
    app, fake, cat = bridge
    c = _c(app)
    got = c.post("/api/bridge/quote/save", json={"items": [ITEM], "title": "手机那一份", "customer": "山东冠鲁",
                                                 "brands": {cat: "信义"}}, headers=_h(fake)).json()
    assert got["ok"] and got["said"] == "已存为第 1 版。" and got["doc_id"]
    rows = c.get("/api/bridge/quote/docs", headers=_h(fake)).json()["rows"]
    assert [r["title"] for r in rows] == ["手机那一份"]
    one = c.get(f"/api/bridge/quote/docs/{got['doc_id']}", headers=_h(fake)).json()
    assert one["total_text"] == "171.54 元" and one["items"][0]["item_no"] == "BL-1"
    assert one["items"][0]["width_mm"] == 1000 and one["customer"] == "山东冠鲁"
    again = c.post("/api/bridge/quote/save", json={"doc_id": got["doc_id"], "items": [dict(ITEM, qty=2)]},
                   headers=_h(fake)).json()
    assert again["ok"] and again["said"] == "已存为第 2 版。" and again["doc_id"] == got["doc_id"]
    assert c.get("/api/bridge/quote/docs/99999", headers=_h(fake)).status_code == 404


def test_brand_table_needs_price_edit(bridge, monkeypatch):
    app, fake, cat = bridge
    c = _c(app)
    table = c.get("/api/bridge/prices/brands", headers=_h(fake)).json()
    assert any(r.get("brand") == "信义" for r in table["rows"])
    jin = next(r for r in table["rows"] if r.get("brand") == "金晶")
    got = c.post("/api/bridge/prices/brand-op", json={"op": "edit_price", "args": {"rule_id": jin["rule_id"],
                                                                                  "amount": "1750"}},
                 headers=_h(fake)).json()
    assert not got["bad"] and "1700 改成 1750" in got["result"]
    monkeypatch.setattr("bll.auth.service.can_admin", lambda cfg=None: False)
    assert c.get("/api/bridge/prices/brands", headers=_h(fake, "xs01")).status_code == 403
