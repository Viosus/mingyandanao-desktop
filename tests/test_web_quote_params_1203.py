# -*- coding: utf-8 -*-
"""网页版跟上电脑版 2026-12-03 那三样：设置「价目表」的「成本模型系数」「加一格」、报价页「新报价」。

钉的是：干活的是电脑版同一份（`bll/pricing/company_params`、`cost_schema`、`price_updates.add_cell`、`bll/quote/session`、
`bll/widgets/quote_text`），那几句话逐字一样；两颗键只给有「维护价格」的人（`books.can_edit_prices`）；没权限读 403、存 / 加
由 bll 自己拒；外协人员两个写接口 403（`deps.WRITABLE`）；「新报价」改过没存先问、带 `confirm` 才清。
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
SPEC = "6厚钢化 1000×2000 2片\n6厚钢化 500×1000 1片"


def _app():
    app, fake = testing.make_app()
    fake.users["czpro"] = testing.FakeUser("pw", name="王销售", membership="pro")
    fake.users["czadm"] = testing.FakeUser("pw", name="管理员", membership="admin", caps=None)
    fake.users["czprice"] = testing.FakeUser("pw", name="管价钱的", membership="pro", caps=("price.edit",))
    fake.users["wx"] = testing.FakeUser("pw", name="外协王", membership="pro", caps=("price.edit",),
                                        limits=("files.shared_only",), outsourcer=True)
    return app


def _client(app, username="czadm"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, "pw")
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def _seed_cost() -> int:
    from bll.pricing import engine
    from bll.store import db

    conn = db.connect()
    engine.seed_cost_model_book(conn, {"version": "2026", "cells": [
        {"charge": "raw_glass", "glass": "超白", "thickness_mm": 12, "amount": 1700, "unit": "per_ton"},
        {"charge": "insulate", "spacer_mm": 12, "length_max_m": 6, "amount": 35, "unit": "per_m2"}]})
    book = conn.execute("SELECT id FROM price_books WHERE name = '成本模型（自动算价）'").fetchone()["id"]
    conn.close()
    return int(book)


def _form_params(view: dict) -> dict:
    """照那扇窗上摆的拼一份交上去（同前端 paramsBody）。"""
    out: dict = {}
    for f in view["fields"]:
        v = view["values"][f["section"]][f["key"]]
        sec = out.setdefault(f["section"], {})
        if f["kind"] == "bool":
            sec[f["key"]] = bool(v)
        elif f["kind"] == "choice":
            sec[f["key"]] = str(v)
        elif str(v).strip():
            sec[f["key"]] = str(v).strip()
    out.setdefault("cost_model", {})["profit"] = [{k: x for k, x in r.items() if str(x).strip()} for r in view["profit"]]
    return out


def _stored() -> dict:
    from bll.pricing import company_params as cp
    from bll.store import db

    conn = db.connect()
    try:
        return cp.stored(conn)
    finally:
        conn.close()


# ---------------------------------------------------------------- 成本模型系数

def test_cost_params_read_shows_the_fields_and_what_quotes_use_now():
    from bll.numfmt import fmt_num
    from bll.pricing import company_params as cp

    app = _app()
    admin, _ha = _client(app)
    pro, _hp = _client(app, "czpro")
    with admin, pro:
        assert admin.get("/api/prices/meta").json()["can_edit"] is True
        assert pro.get("/api/prices/meta").json()["can_edit"] is False
        view = admin.get("/api/prices/cost-params").json()
        assert view["title"] == cp.ROW_NAME
        assert [(f["section"], f["key"], f["label"], f["kind"]) for f in view["fields"]] == list(cp.FIELDS)
        policy = next(f for f in view["fields"] if f["key"] == "policy")
        assert [(c["value"], c["label"]) for c in policy["choices"]] == list(cp.CHOICES[("rounding", "policy")])
        assert [(c["key"], c["label"]) for c in view["profit_columns"]] == list(cp.PROFIT_COLUMNS)
        # 摆的是现在报价用的那一份（测试照锦绣前程那套 pricing.yaml）
        from bll.store import db

        conn = db.connect()
        try:
            now = cp.form_values(conn)
        finally:
            conn.close()
        density = now["cost_model"]["density_t_per_m3"]
        assert view["values"]["cost_model"]["density_t_per_m3"] == fmt_num(density, 6)
        assert view["values"]["cost_model"]["enabled"] is bool(now["cost_model"].get("enabled", True))
        assert len(view["profit"]) == len(now["cost_model"].get("profit") or [])
        assert view["history"] == []
        # 没有「维护价格」：读都不给读
        got = pro.get("/api/prices/cost-params")
        assert got.status_code == 403 and got.json()["detail"] == "没有「维护价格」权限，价钱改不了。"


def test_cost_params_save_writes_with_permission_and_refuses_without():
    from bll.pricing import company_params as cp

    app = _app()
    price, hpr = _client(app, "czprice")
    pro, hp = _client(app, "czpro")
    with price, pro:
        assert price.get("/api/prices/meta").json()["can_edit"] is True, "授权了「维护价格」的人也能改"
        view = price.get("/api/prices/cost-params").json()
        body = _form_params(view)
        body["quote"]["min_area_m2"] = "0.5"
        # 没权限：bll 自己拒，一格都不写
        no = pro.post("/api/prices/cost-params", json={"params": body}, headers=hp).json()
        assert no["bad"] is True and no["ok"] is False and no["result"] == "没有「维护价格」权限，价钱改不了。"
        assert _stored() == {}
        # 核不过：原因交回来，不写
        broken = dict(body, cost_model=dict(body["cost_model"], breakage_rate="九成"))
        bad = price.post("/api/prices/cost-params", json={"params": broken}, headers=hpr).json()
        assert bad["bad"] is True and bad["params"] is None and bad["result"] == "「破损率系数」要是数。"
        assert _stored() == {}
        done = price.post("/api/prices/cost-params", json={"params": body}, headers=hpr).json()
        assert done["ok"] is True and not done["bad"] and done["result"].startswith(cp.SAVED)
        assert _stored()["quote"]["min_area_m2"] == 0.5
        assert done["params"]["values"]["quote"]["min_area_m2"] == "0.5"
        assert len(done["params"]["history"]) == 1 and "起算面积" in done["params"]["history"][0]
        # 成本模型那本跟着建了（还没有那本的厂第一次存时建一本空的），下拉里看得到
        assert any(b["label"].startswith("成本模型") for b in done["books"])
        again = price.post("/api/prices/cost-params", json={"params": body}, headers=hpr).json()
        assert again["bad"] is True and again["result"] == cp.UNCHANGED


# ---------------------------------------------------------------- 加一格

def test_add_cell_prefills_from_the_picked_cell_adds_and_refuses_a_duplicate():
    from bll.pricing import books, cost_schema as cs

    book = _seed_cost()
    app = _app()
    admin, ha = _client(app)
    pro, hp = _client(app, "czpro")
    with admin, pro:
        rows = admin.get(f"/api/prices/books?book_id={book}").json()["rules"]
        rid = next(r["id"] for r in rows if r["name"] == "12mm超白原片")
        view = admin.get(f"/api/prices/cost-cell?rule_id={rid}").json()
        assert [c["value"] for c in view["charges"]] == [c for c, _n in cs.charge_list()]
        insulate = next(c for c in view["charges"] if c["value"] == "insulate")
        assert insulate["label"] == cs.charge_zh("insulate") and insulate["unit"] == books.UNIT_ZH["per_m2"]
        assert [k["key"] for k in insulate["keys"]] == list(cs.keys_of("insulate"))
        raw = next(c for c in view["charges"] if c["value"] == "raw_glass")
        glass = next(k for k in raw["keys"] if k["key"] == "glass")
        assert glass["numeric"] is False and glass["suggest"][:2] == ["白玻", "超白"]
        assert view["template"] == {"charge": "raw_glass", "amount": "1700",
                                    "values": {"glass": "超白", "thickness_mm": "12"}}
        assert admin.get("/api/prices/cost-cell").json()["template"] is None
        # 加一格：16A 中空
        got = admin.post("/api/prices/cost-cell", json={"charge": "insulate", "values": {"spacer_mm": "16",
                         "length_max_m": "6"}, "amount": "38", "book_id": book}, headers=ha).json()
        assert got["bad"] is False and isinstance(got["added_id"], int)
        assert got["result"].startswith("已加一格") and got["cost"] is True and got["book_id"] == book
        assert any(r["id"] == got["added_id"] for r in got["rules"])
        dup = admin.post("/api/prices/cost-cell", json={"charge": "insulate", "values": {"spacer_mm": "16",
                         "length_max_m": "6"}, "amount": "40", "book_id": book}, headers=ha).json()
        assert dup["bad"] is True and dup["added_id"] is None
        assert dup["result"] == f"价表里已经有这一格了（编号 {got['added_id']}），要改价在那一格上改。"
        wrong = admin.post("/api/prices/cost-cell", json={"charge": "insulate", "values": {"spacer_mm": "宽"},
                           "amount": "40", "book_id": book}, headers=ha).json()
        assert wrong["bad"] is True and wrong["result"] == "「间隔条mm」要是数。"
        # 没有「维护价格」：读 403、加由 bll 拒
        assert pro.get("/api/prices/cost-cell").status_code == 403
        no = pro.post("/api/prices/cost-cell", json={"charge": "insulate", "values": {"spacer_mm": "20"},
                      "amount": "40"}, headers=hp).json()
        assert no["bad"] is True and no["result"] == "没有「维护价格」权限，成本模型价表改不了。"


def test_outsourcer_gets_403_on_both_write_endpoints():
    from bll.auth import limits

    _seed_cost()
    app = _app()
    wx, hw = _client(app, "wx")
    with wx:
        for path, body in (("/api/prices/cost-params", {"params": {"quote": {"min_area_m2": "1"}}}),
                           ("/api/prices/cost-cell", {"charge": "insulate", "values": {"spacer_mm": "20"},
                                                      "amount": "40"})):
            got = wx.post(path, json=body, headers=hw)
            assert got.status_code == 403 and got.json()["detail"] == limits.READ_ONLY_SAID + "。", path
        assert _stored() == {}


# ---------------------------------------------------------------- 新报价

def _seed_book():
    from bll.store import db

    conn = db.connect()
    conn.execute("INSERT INTO price_books(name, enabled) VALUES('标准价目表', 1)")
    conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(1, '6厚钢化', 128)")
    conn.commit()
    conn.close()


def _read(app, client, h, text=SPEC):
    import time

    got = client.post("/api/quote/sources", json={"sources": [], "text": text}, headers=h).json()
    deadline = time.time() + 20
    while time.time() < deadline:
        job = app.state.brain.jobs.get(got["job_id"], "jxqc|czpro")
        if job is not None and job.state in ("done", "error", "stopped"):
            assert job.state == "done", job.error
            return job.result
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


def test_new_quote_asks_when_unsaved_and_clears_with_confirm():
    from bll.widgets import quote_text as qt

    _seed_book()
    app = _app()
    client, h = _client(app, "czpro")
    with client:
        meta = client.get("/api/quote/meta").json()
        assert meta["names"]["new_quote"] == qt.NEW_QUOTE
        state = _read(app, client, h)["state"]
        assert state["has_quote"] and not state["saved"] and state["text"] == SPEC
        ask = client.post("/api/quote/new", json={}, headers=h).json()
        assert ask == {"ask": qt.NEW_ASK.format(title=state["title"] or qt.NO_QUOTE), "title": qt.NEW_QUOTE}
        # 问了没点：眼前这一份照旧在
        assert client.get("/api/quote/state").json()["state"]["has_quote"] is True
        done = client.post("/api/quote/new", json={"confirm": True}, headers=h).json()
        assert done["result"] == qt.NEW_SAID and not done.get("bad")
        s = done["state"]
        assert s["has_quote"] is False and s["sources"] == [] and s["text"] == "" and s["title"] == ""
        assert s["customer"] == "" and s["items"] == []
        # 框里什么都没有：不用问，直接清
        again = client.post("/api/quote/new", json={}, headers=h).json()
        assert "ask" not in again and again["result"] == qt.NEW_SAID
        # 存过之后不改：也不用问
        _read(app, client, h)
        saved = client.post("/api/quote/save", json={"title": "冠鲁试报", "customer": ""}, headers=h).json()
        assert saved["state"]["saved"] is True, saved["result"]
        after = client.post("/api/quote/new", json={}, headers=h).json()
        assert "ask" not in after and after["state"]["has_quote"] is False
