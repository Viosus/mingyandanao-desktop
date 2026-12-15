# -*- coding: utf-8 -*-
"""客户开票信息 + 营业执照 + 开票申请单（明言大脑手机版服务器契约 v0.31）在电脑版客户端层的那一半。

锁的事：
- `Customer.from_api` 认开票三格与 license；`CustomerDraft` 三格进新建请求体、只发改了的（diff_patch）、换底认得它们；
- 客户端：传执照是多部分表单（PUT，文件那一格 `file`，可另给原名）、删执照 DELETE、从执照读 POST、
  下执照落本机缓存（网页拒收、后缀只认白名单）、开票申请预检形状不对报认不出、出 Excel 带 JSON 体并取服务器给的中文文件名、
  400 原句照说；
- `disposition_name`：RFC5987 中文名优先、去路径与非法字符。
全走 `httpx.MockTransport`，一次真网都不打。
"""

from __future__ import annotations

import json
from urllib.parse import quote

import httpx
import pytest

from bll.brain import cache
from bll.brain.client import BrainClient, disposition_name
from bll.brain.drafts import CustomerDraft
from bll.brain.errors import BrainError
from bll.brain.models import Customer
from bll.brain.settings import settings_from
from tests.every_row import every_row

BASE = "http://106.15.230.133/sales"
TOKEN = "a" * 48
LICENSE = {"file_name": "执照.jpg", "content_type": "image/jpeg", "size_bytes": 10,
           "uploaded_at": "2026-11-18 09:00:00", "uploaded_by": "zhangsan"}


def _client(handler) -> BrainClient:
    return BrainClient(BASE, TOKEN, settings_from({}), username="张三", transport=httpx.MockTransport(handler))


def _customer(**extra) -> dict:
    return {"id": 7, "name": "天津某某玻璃有限公司", "tax_no": "91350100M000100Y43",
            "bank_info": {"bank": "某某银行", "account": "0302"}, "address": "某路 7 号",
            "invoice_title": "天津某某玻璃有限公司", "invoice_address": None, "invoice_phone": "15000000000",
            "license": LICENSE, "updated_at": "2026-11-18 10:00:00", "contacts": [], **extra}


def test_模型认开票三格与执照() -> None:
    c = Customer.from_api(_customer())
    assert c.invoice_title == "天津某某玻璃有限公司" and c.invoice_address is None and c.invoice_phone == "15000000000"
    assert c.license == LICENSE
    assert Customer.from_api({"id": 1, "name": "甲", "license": "坏的"}).license is None


def test_草稿_三格进请求体_只发改了的() -> None:
    original = Customer.from_api(_customer())
    d = CustomerDraft.from_customer(original)
    assert d.invoice_title == "天津某某玻璃有限公司" and d.invoice_address == ""
    assert d.diff_patch(original) == {}
    d.invoice_address = " 某路 7 号 "
    d.invoice_phone = ""
    assert d.diff_patch(original) == {"invoice_address": "某路 7 号", "invoice_phone": None}
    body = CustomerDraft(name="乙", invoice_title="乙公司").to_create_payload()
    assert body["invoice_title"] == "乙公司" and body["invoice_address"] is None and body["invoice_phone"] is None
    assert CustomerDraft(invoice_phone="1").is_dirty(None)


def test_传执照是多部分表单_回改后的客户(tmp_path) -> None:
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json=_customer())

    f = tmp_path / "执照.png"
    f.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 8)
    c = _client(handler).upload_license(7, f)
    req = seen[0]
    assert req.method == "PUT" and req.url.path == "/sales/api/customers/7/license"
    assert req.headers["content-type"].startswith("multipart/form-data")
    assert b'name="file"' in req.content and b"image/png" in req.content
    assert c.license == LICENSE
    with pytest.raises(BrainError) as e:
        _client(handler).upload_license(7, tmp_path / "没有这份.jpg")
    assert e.value.kind == "disk" and len(seen) == 1, "本机读不了不发请求"


def test_删执照_从执照读() -> None:
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.method, req.url.path))
        if req.method == "DELETE":
            return httpx.Response(200, json=_customer(license=None))
        return httpx.Response(200, json={"fields": {"invoice_title": "甲", "tax_no": None, "invoice_address": None},
                                         "tax_no_check": None, "source": "image", "warnings": []})

    cl = _client(handler)
    assert cl.delete_license(7).license is None
    got = cl.read_license(7)
    assert got["fields"]["invoice_title"] == "甲"
    assert seen == [("DELETE", "/sales/api/customers/7/license"), ("POST", "/sales/api/customers/7/license/read")]


def test_下执照落本机缓存_网页拒收() -> None:
    def ok(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"\xff\xd8\xffJPEG", headers={"content-type": "image/jpeg"})

    p = _client(ok).download_license(7, file_name="执照.jpg")
    assert p.parent == cache.attachment_dir("张三") and p.suffix == ".jpg" and p.name.startswith("license_7_")
    assert p.read_bytes() == b"\xff\xd8\xffJPEG"

    def html(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>", headers={"content-type": "text/html"})

    with pytest.raises(BrainError) as e:
        _client(html).download_license(7, file_name="执照.jpg")
    assert e.value.kind == "bad_response"

    def gone(req: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "这家还没有传营业执照"})

    with pytest.raises(BrainError) as e:
        _client(gone).download_license(7)
    assert "这家还没有传营业执照" in str(e.value)


def test_开票申请预检与出Excel() -> None:
    seen = []
    name = "261118天津某某玻璃有限公司开票申请.xlsx"

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.method == "GET":
            return httpx.Response(200, json={"buyer": {"title": "甲"}, "missing": [], "warnings": []})
        return httpx.Response(200, content=b"PK\x03\x04", headers={
            "content-type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "content-disposition": f"attachment; filename=\"invoice_request_7.xlsx\"; filename*=UTF-8''{quote(name)}"})

    cl = _client(handler)
    assert cl.invoice_request_draft(7)["buyer"]["title"] == "甲"
    data, got = cl.invoice_request_xlsx(7, {"items": [{"name": "钢化玻璃", "qty": 1}]})
    assert data == b"PK\x03\x04" and got == name
    post = seen[1]
    assert post.method == "POST" and post.url.path == "/sales/api/customers/7/invoice_request.xlsx"
    assert json.loads(post.content) == {"items": [{"name": "钢化玻璃", "qty": 1}]}

    def bad_shape(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"missing": []})

    with pytest.raises(BrainError) as e:
        _client(bad_shape).invoice_request_draft(7)
    assert e.value.kind == "bad_response"

    def bad_body(req: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"detail": "第 1 行的数量须为数字"})

    with pytest.raises(BrainError) as e:
        _client(bad_body).invoice_request_xlsx(7, {"items": [{"qty": "x"}]})
    assert "第 1 行的数量须为数字" in str(e.value)


@every_row("header,want", [
    ("attachment; filename=\"a.xlsx\"; filename*=UTF-8''" + quote("开票申请.xlsx"), "开票申请.xlsx"),
    ('attachment; filename="plain.xlsx"', "plain.xlsx"),
    ("attachment; filename*=UTF-8''" + quote("..\\坏/名:字?.xlsx"), "名字.xlsx"),
    ("", ""),
])
def test_disposition_name(header, want) -> None:
    assert disposition_name(header) == want
