# -*- coding: utf-8 -*-
"""明言AI 在客户页新建 / 改客户（`bll/ai/brain_tools.brain_customer_create / brain_customer_update`，2026-11-05）。

用户原话：「目前没法通过 ai 会话成功添加客户，需作改进。」拍板「加到客户页（与手机同一份）」。
全部走 `httpx.MockTransport`，一次真网都不打；服务器形状照 `tests/test_ai_brain_tools.py` 那一份。
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest

from bll.ai import brain_tools as bt
from bll.ai import tools
from bll.brain.client import BrainClient
from bll.brain.settings import settings_from

BASE = "http://106.15.230.133/sales"
TOKEN = "a" * 48


def _path(req: httpx.Request) -> str:
    p = req.url.path
    return p[len("/sales"):] if p.startswith("/sales") else p


@pytest.fixture
def server(monkeypatch):
    routes: dict = {}
    calls: list = []

    def handler(req: httpx.Request) -> httpx.Response:
        key = (req.method, _path(req))
        body = json.loads(req.content) if req.content else None
        calls.append((req.method, _path(req), dict(req.url.params), body))
        if key not in routes:
            raise AssertionError(f"没想到的请求：{key}")
        resp = routes[key]
        if callable(resp):
            return resp(req)
        status, data = resp
        return httpx.Response(status, json=data)

    def make() -> BrainClient:
        return BrainClient(BASE, TOKEN, settings_from({}), username="张三", transport=httpx.MockTransport(handler))

    monkeypatch.setattr(bt, "_new_client", make)
    return SimpleNamespace(routes=routes, calls=calls)


def _page(*items):
    return {"items": list(items), "total": len(items)}


def _posts(server):
    return [c for c in server.calls if c[0] == "POST"]


# ── 新建 ─────────────────────────────────────────────────────────────────────

def test_create_with_just_a_name_posts_one_customer(server) -> None:
    server.routes[("GET", "/api/customers")] = (200, _page())
    server.routes[("POST", "/api/customers")] = (200, {"id": 31, "name": "米兰之窗门窗有限公司", "contacts": []})
    said = bt.brain_customer_create(None, {"name": "  米兰之窗门窗有限公司 "})
    assert said == "已在客户页新建客户「米兰之窗门窗有限公司」（编号 31）。"
    (_m, _p, _q, body), = _posts(server)
    assert body["name"] == "米兰之窗门窗有限公司" and body["contacts"] == []


def test_create_carries_the_contact_and_customer_fields(server) -> None:
    server.routes[("GET", "/api/customers")] = (200, _page())
    server.routes[("POST", "/api/customers")] = (200, {"id": 32, "name": "青岛沐鑫家居", "contacts": []})
    server.routes[("GET", "/api/customers/lookup")] = (200, {"items": [
        {"customer_id": 7, "customer_name": "老客户甲", "contact_name": "赵六", "phone": "13900000000"}]})
    said = bt.brain_customer_create(None, {
        "name": "青岛沐鑫家居", "address": "青岛市城阳区", "bank": "建设银行", "bank_account": "6227",
        "contact": "孙经理", "phone": 13900000000, "role": "采购",
        "contacts": [{"name": "钱会计", "phone": "0532-1"}]})
    (_m, _p, _q, body), = _posts(server)
    assert body["address"] == "青岛市城阳区"
    assert body["bank_info"] == {"bank": "建设银行", "account": "6227"}
    assert [(c["name"], c["phone"], c["is_primary"]) for c in body["contacts"]] == [
        ("孙经理", "13900000000", True), ("钱会计", "0532-1", False)]
    assert all("id" not in c for c in body["contacts"])
    assert said.startswith("已在客户页新建客户「青岛沐鑫家居」（编号 32）。")
    assert "这个号码已是「老客户甲」的联系人 赵六" in said


def test_create_refuses_an_existing_name_and_does_not_post(server) -> None:
    server.routes[("GET", "/api/customers")] = (200, _page(
        {"id": 5, "name": "山东冠鲁玻璃有限公司", "owner_username": "lisi", "contacts": []}))
    said = bt.brain_customer_create(None, {"name": "山东冠鲁玻璃有限公司"})
    assert said == "没建：已经有这家客户了：「山东冠鲁玻璃有限公司」（编号 5，归属人 lisi）。"
    assert not _posts(server)


def test_create_stops_at_a_similar_name_until_force(server) -> None:
    """「冠鲁」对「山东冠鲁玻璃有限公司」：像简称 / 全称，不建，交回那一家；force=true 才建。"""
    server.routes[("GET", "/api/customers")] = (200, _page(
        {"id": 5, "name": "山东冠鲁玻璃有限公司", "contacts": []}))
    server.routes[("POST", "/api/customers")] = (200, {"id": 40, "name": "冠鲁建设", "contacts": []})
    said = bt.brain_customer_create(None, {"name": "冠鲁建设"})
    assert said == "没建：名字相近的客户已经有了：「山东冠鲁玻璃有限公司」（编号 5）。"
    assert not _posts(server)
    # 名称与核心字各搜了一遍
    assert {c[2].get("q") for c in server.calls if c[0] == "GET"} == {"冠鲁建设", "冠鲁"}
    said = bt.brain_customer_create(None, {"name": "冠鲁建设", "force": True})
    assert said == "已在客户页新建客户「冠鲁建设」（编号 40）。" and len(_posts(server)) == 1


def test_create_without_a_name_or_with_a_nameless_contact_sends_nothing(server) -> None:
    assert bt.brain_customer_create(None, {"phone": "1"}) == "没建：没给客户名称。"
    assert bt.brain_customer_create(None, {"name": "甲", "contacts": [{"phone": "1"}]}) == "没建：有联系人没填姓名。"
    assert server.calls == []


def test_create_timeout_says_unsure(server) -> None:
    server.routes[("GET", "/api/customers")] = (200, _page())

    def slow(req):
        raise httpx.ReadTimeout("慢", request=req)

    server.routes[("POST", "/api/customers")] = slow
    said = bt.brain_customer_create(None, {"name": "新客户乙"})
    assert said.startswith("不确定存上没有："), said


def test_create_follows_the_role_gate(server, monkeypatch) -> None:
    from bll.ai import role_gate

    monkeypatch.setattr(role_gate, "deny", lambda key, tail="": f"这个岗位用不了「{key}」{tail}")
    assert bt.brain_customer_create(None, {"name": "甲"}) == "这个岗位用不了「customers.new」，没建。"
    assert server.calls == []


# ── 改 ───────────────────────────────────────────────────────────────────────

CUSTOMER = {"id": 12, "name": "某某玻璃", "owner_username": "zhangsan", "updated_at": "2026-10-01 10:20:30",
            "address": "旧地址", "bank_info": {"bank": "工商银行", "account": "6222"},
            "contacts": [{"id": 1, "name": "王总", "role": "总经理", "phone": "13800000000", "is_primary": True},
                         {"id": 2, "name": "李工", "phone": None}]}


def test_update_patches_only_what_changed_and_keeps_the_whole_contact_list(server) -> None:
    server.routes[("GET", "/api/customers/12")] = (200, CUSTOMER)
    server.routes[("PATCH", "/api/customers/12")] = (200, CUSTOMER)
    said = bt.brain_customer_update(None, {"customer_id": 12, "address": "新地址", "contact": "李工",
                                           "phone": "0533-8", "bank_account": "6233"})
    (_m, _p, _q, body), = [c for c in server.calls if c[0] == "PATCH"]
    assert body["address"] == "新地址"
    # 开户行与账号是同一格：只改了账号，开户行带着原来的
    assert body["bank_info"] == {"bank": "工商银行", "account": "6233"}
    # 联系人是全量清单，带着 id；王总原样、李工改了电话
    assert [(c.get("id"), c["name"], c["phone"]) for c in body["contacts"]] == [
        (1, "王总", "13800000000"), (2, "李工", "0533-8")]
    assert "name" not in body
    assert said.startswith("已改客户「某某玻璃」：")
    assert "地址 旧地址 改成 新地址" in said and "联系人 李工 的电话 未提供 改成 0533-8" in said


def test_update_with_nothing_new_sends_no_patch(server) -> None:
    server.routes[("GET", "/api/customers/12")] = (200, CUSTOMER)
    assert bt.brain_customer_update(None, {"customer_id": 12, "address": "旧地址"}) == "没改：「某某玻璃」已经是这样了。"
    assert not [c for c in server.calls if c[0] == "PATCH"]


def test_update_someone_elses_customer_says_who_owns_it(server) -> None:
    server.routes[("GET", "/api/customers/12")] = (200, CUSTOMER)
    server.routes[("PATCH", "/api/customers/12")] = (404, {"detail": "客户不存在或已删除"})
    said = bt.brain_customer_update(None, {"customer_id": 12, "address": "新地址"})
    assert said == "没改成：「某某玻璃」在 zhangsan 名下，只有归属人和管理员能改。"


def test_update_brief_says_each_change(server) -> None:
    """确认卡上那一句（2026-12-06 起是 `brief_*`）：一格直接写进句子，几格每格一句；读不到这一家就照参数说。"""
    server.routes[("GET", "/api/customers/12")] = (200, CUSTOMER)
    got = bt.brief_brain_customer_update(None, {"customer_id": 12, "phone": "13900000001"})
    assert got.said == "改客户「某某玻璃」（编号 12，归属人 zhangsan）：联系人 王总 的电话 13800000000 改成 13900000001。"
    many = bt.brief_brain_customer_update(None, {"customer_id": 12, "phone": "13900000001", "address": "新地址"})
    assert many.said == "改客户「某某玻璃」（编号 12，归属人 zhangsan）的 2 格。" and many.unit == "格"
    assert len(many.lines) == 2 and any(x.startswith("地址 ") and x.endswith(" 改成 新地址") for x in many.lines)
    assert not [c for c in server.calls if c[0] == "PATCH"], "那一句只读"
    server.routes[("GET", "/api/customers/12")] = (404, {"detail": "客户不存在或已删除"})
    lost = bt.brief_brain_customer_update(None, {"customer_id": 12, "phone": "13900000001"})
    assert lost.said == "改客户（编号 12，没查到）的信息。" and [(r.name, r.value) for r in lost.rows] == [("电话", "13900000001")]


def test_create_brief_is_written_from_the_arguments_without_a_request(server) -> None:
    got = bt.brief_brain_customer_create(None, {"name": "青岛沐鑫玻璃有限公司", "contact": "王总", "phone": "13900000001",
                                                 "address": "青岛", "contacts": [{"name": "李工", "role": "采购"}]})
    assert got.said == "在客户页新建客户「青岛沐鑫玻璃有限公司」，主联系人 王总，电话 13900000001。"
    assert [(r.name, r.value) for r in got.rows] == [
        ("名称", "青岛沐鑫玻璃有限公司"), ("地址", "青岛"), ("联系人", "王总"), ("电话", "13900000001")]
    assert got.lines == ("李工，职务 采购",) and server.calls == []


# ── 注册 ─────────────────────────────────────────────────────────────────────

def test_create_runs_without_a_card_and_update_asks() -> None:
    from bll.ai.tool_names import TOOL_NAME_ZH

    create, update = tools.TOOLS["brain_customer_create"], tools.TOOLS["brain_customer_update"]
    assert not create.readonly and create.asks is False and create.needs_db is False
    assert not update.readonly and update.asks is True and update.brief is not None and create.brief is not None
    assert tools.group_of("brain_customer_create") == tools.group_of("brain_customer_update") == "customers"
    assert TOOL_NAME_ZH["brain_customer_create"] and TOOL_NAME_ZH["brain_customer_update"]
