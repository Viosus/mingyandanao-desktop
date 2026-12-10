# -*- coding: utf-8 -*-
"""网页版客户页的营业执照与开票申请（明言大脑手机版服务器契约 v0.31）。

锁的事：
- 名字从 `customers/meta` 的 `billing` 拿（同电脑版 `invoice_form`）、开票三格进草稿、保存只发改了的那一格；
- 传执照：请求体就是文件，原名照带过去（临时文件名不是人认得的那个），传完临时文件删掉；
- 下执照一律当附件；删执照；从执照读回「读出来的 / 缺省勾哪几格 / 提醒」，判据同电脑版；
- 开票申请：预检带税率那一格的缺省字；出 Excel 时人填的字认成请求体（认不出 400 说是哪一格、一个请求都不发），
  回来的是附件、中文文件名照服务器给的。
全走假的明言大脑服务器（`web.server.testing.FakeBrain`）。
"""

from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import unquote

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from bll.brain import invoice_form as IF  # noqa: E402
from web.server import testing  # noqa: E402

HTTPS = "https://testserver"
GUANLU = {"id": 1, "name": "山东冠鲁", "owner_username": "czzs", "updated_at": "2026-10-01 10:00:00",
          "invoice_title": "山东冠鲁门窗有限公司", "invoice_address": None, "invoice_phone": "0531-1",
          "tax_no": None, "license": None, "contacts": []}


def _client(brain):
    fake = testing.FakeGlassAuth(users={"czzs": testing.FakeUser("pw", name="张三")})
    app, _ = testing.make_app(fake, brain=brain)
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, "czzs", "pw")
    assert resp.status_code == 200, resp.text
    return app, client, {"X-CSRF-Token": resp.json()["csrf"], "X-Requested-With": "brain-web"}


def test_名字与开票三格_保存只发改了的():
    brain = testing.FakeBrain(customers=[dict(GUANLU)])
    _app, client, h = _client(brain)
    with client:
        meta = client.get("/api/customers/meta").json()
        assert meta["groups"]["billing"] == "开票信息"
        assert meta["labels"]["invoice_title"] == "发票抬头（名称）"
        assert meta["billing"]["license_upload"] == IF.LICENSE_UPLOAD
        assert [k for k, _n in meta["billing"]["item_columns"]][:4] == ["name", "spec", "unit", "qty"]
        cust = client.get("/api/customers/1").json()
        assert cust["draft"]["invoice_title"] == "山东冠鲁门窗有限公司" and cust["draft"]["invoice_address"] == ""
        draft = dict(cust["draft"], invoice_address="济南市某路 1 号")
        got = client.put("/api/customers/1", json={"draft": draft, "original": cust["raw"]}, headers=h).json()
        assert got["outcome"] == "saved", got
    patches = [c for c in brain.calls if c[0] == "PATCH"]
    assert len(patches) == 1
    assert brain.customers[0]["invoice_address"] == "济南市某路 1 号"


def test_传执照带原名_临时文件删掉_下删读():
    brain = testing.FakeBrain(customers=[dict(GUANLU)])
    _app, client, h = _client(brain)
    with client:
        got = client.post("/api/customers/1/license", params={"name": "执照.jpg"}, content=b"\xff\xd8\xff" + b"0" * 10,
                          headers={**h, "Content-Type": "application/octet-stream"})
        assert got.status_code == 200, got.text
        assert got.json()["raw"]["license"]["file_name"] == "执照.jpg", "原名照带过去"
        cid, content = brain.license_uploads[0]
        assert cid == 1 and "执照.jpg".encode() in content
        file = client.get("/api/customers/1/license")
        assert file.status_code == 200 and file.content == b"\xff\xd8\xffJPEG"
        assert file.headers["content-disposition"].startswith("attachment")
        assert "执照.jpg" in unquote(file.headers["content-disposition"])
        read = client.post("/api/customers/1/license/read", json={"current": {"invoice_title": "山东冠鲁门窗有限公司"}},
                           headers=h).json()
        assert read["values"]["tax_no"] == "91350100M000100Y44"
        assert read["checked"] == ["invoice_address"], "校验位不对的不勾、一样的不勾"
        assert read["warnings"] == ["统一社会信用代码的校验位对不上"]
        gone = client.post("/api/customers/1/license/delete", json={}, headers=h).json()
        assert gone["raw"]["license"] is None
        miss = client.get("/api/customers/1/license")
        assert miss.status_code == 404 and "这家还没有传营业执照" in miss.json()["detail"]
    from bll.config import data_path

    uploads = Path(data_path("web", "uploads"))
    assert not [p for p in uploads.rglob("*.jpg") if p.is_file()], "传完临时文件删掉"


def test_开票申请_认不出不发_出Excel当附件():
    brain = testing.FakeBrain(customers=[dict(GUANLU)])
    _app, client, h = _client(brain)
    with client:
        d = client.get("/api/customers/1/invoice_request").json()
        assert d["buyer"]["title"] == "山东冠鲁门窗有限公司" and d["tax_rate_text"] == "13"
        bad = client.post("/api/customers/1/invoice_request",
                          json={"rows": [{"name": "钢化玻璃", "qty": "两百", "tax_rate": "13"}]}, headers=h)
        assert bad.status_code == 400 and bad.json()["detail"] == "第 1 行的数量不是数字"
        assert brain.invoice_bodies == [], "认不出一个请求都不发"
        ok = client.post("/api/customers/1/invoice_request",
                         json={"rows": [{"name": "钢化玻璃", "qty": "233.7906", "unit_price_yuan": "175", "tax_rate": "13"},
                                        {"name": "", "tax_rate": "13"}],
                               "project": "某项目", "fee": "400"}, headers=h)
        assert ok.status_code == 200 and ok.content == b"PK\x03\x04"
        assert ok.headers["content-disposition"].startswith("attachment")
        assert unquote(ok.headers["content-disposition"]).endswith("261118山东冠鲁开票申请.xlsx")
    sent = brain.invoice_bodies[0]
    assert sent["project_name"] == "某项目" and sent["processing_fee_yuan"] == 400
    assert sent["items"] == [{"name": "钢化玻璃", "spec": None, "unit": None, "thickness": None, "project": None,
                              "qty": 233.7906, "unit_price_yuan": 175.0, "tax_rate": 0.13}]
