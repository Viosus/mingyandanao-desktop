# -*- coding: utf-8 -*-
"""网页版也认权限管理设的那几样（2026-11-01，`bll/auth/limits.py`、`bll/store/folder_people.py`）：

- 看不到公司知识库 / AI 规则的人：侧栏知识库那几段不摆、那几个接口 403 照实说一句；看得见的人照常；
- 有文件夹范围的人：资源页只列和他相关的文件夹（过滤与电脑版同一份 bll，网页版不另写）。
零联网：假账号服务（`web.server.testing`）。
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


def _client(app, username, password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, resp.json()["csrf"]


def test_hidden_knowledge_segments_and_endpoints():
    app, fake = testing.make_app()
    fake.users["czkb"] = testing.FakeUser("pw", name="看不到知识库", limits=("kb.hidden",))
    fake.users["czrl"] = testing.FakeUser("pw", name="看不到规则", limits=("rules.hidden",))
    kb_off, _c1 = _client(app, "czkb")
    rules_off, _c2 = _client(app, "czrl")
    free, _c3 = _client(app, "czzs")
    with kb_off, rules_off, free:
        segs = [s["key"] for s in kb_off.get("/api/shell").json()["knowledge_segments"]]
        assert segs == ["normalize", "skills", "memory"]
        segs = [s["key"] for s in rules_off.get("/api/shell").json()["knowledge_segments"]]
        assert segs == ["pages", "industry", "memory"]
        assert len(free.get("/api/shell").json()["knowledge_segments"]) == 5

        r = kb_off.get("/api/knowledge/pages", params={"tab": "pages"})
        assert r.status_code == 403 and r.json()["detail"] == "这个账号看不到公司知识库。"
        assert kb_off.get("/api/knowledge/pages", params={"tab": "industry"}).status_code == 403
        assert kb_off.get("/api/knowledge/normalize").status_code == 200
        r = rules_off.get("/api/knowledge/normalize")
        assert r.status_code == 403 and r.json()["detail"] == "这个账号看不到 AI 规则。"
        assert rules_off.get("/api/knowledge/pages", params={"tab": "skills"}).status_code == 403
        assert rules_off.get("/api/knowledge/editor", params={"tab": "skills"}).status_code == 403
        assert free.get("/api/knowledge/normalize").status_code == 200


def test_scoped_user_sees_only_related_folders():
    from bll.store import db

    app, fake = testing.make_app()
    fake.users["czsc"] = testing.FakeUser("pw", name="销售乙", people=("u:czsc=销售乙",))
    conn = db.connect()
    try:
        mine = conn.execute("INSERT INTO orders(order_no, customer) VALUES('JXMINE','甲')").lastrowid
        other = conn.execute("INSERT INTO orders(order_no, customer) VALUES('JXOTHER','乙')").lastrowid
        conn.execute("INSERT INTO change_log(actor, action, entity_kind, order_id) VALUES(?,?,?,?)",
                     ("销售乙（czsc）-erp-extension", "import_file", "file", mine))
        conn.execute("INSERT INTO change_log(actor, action, entity_kind, order_id) VALUES(?,?,?,?)",
                     ("czzs@网页", "create_order", "order", other))
        conn.commit()
    finally:
        conn.close()
    scoped, _c = _client(app, "czsc")
    free, _c2 = _client(app, "czzs")
    with scoped, free:
        got = scoped.get("/api/resources/orders").json()
        assert {r["order_no"] for r in got["rows"]} == {"JXMINE"}, got
        got = free.get("/api/resources/orders").json()
        assert {"JXMINE", "JXOTHER"} <= {r["order_no"] for r in got["rows"]}


def test_hidden_rules_cannot_write_inbox_rules_on_the_web():
    app, fake = testing.make_app()
    fake.users["czrl"] = testing.FakeUser("pw", name="看不到规则", limits=("rules.hidden",))
    client, csrf = _client(app, "czrl")
    with client:
        r = client.get("/api/inbox-items")
        assert r.status_code == 403 and r.json()["detail"] == "这个账号看不到 AI 规则。"
        r = client.post("/api/inbox/1/say", json={"text": "封胶没收到不算缺"}, headers={"X-CSRF-Token": csrf})
        assert r.status_code == 403
    from bll.inbox import actions

    assert actions.RULES_HIDDEN_SAID == "这个账号看不到 AI 规则。"


# ---------------------------------------------------------------- 岗位（2026-11-02，`bll/auth/features`）：用不了的功能网页上根本不摆、接口也拦

def _role_app():
    """假账号服务里两个带岗位的人：外协只有资源页整页（`orders.*`）；「只导入」只有资源页 + 导入、首页 + 订单文件夹那一块。"""
    app, fake = testing.make_app()
    fake.roles[5] = {"name": "外协甲", "features": ["orders.*"], "builtin": False}
    fake.roles[6] = {"name": "只导入", "features": ["orders", "orders.import", "home", "home.folders"], "builtin": False}
    fake.users["czwx"] = testing.FakeUser("pw", name="外协", role=5)
    fake.users["czdr"] = testing.FakeUser("pw", name="只导入", role=6)
    return app, fake


def _seed_order() -> int:
    from bll.store import db

    conn = db.connect()
    try:
        oid = conn.execute("INSERT INTO orders(order_no, customer) VALUES('JXROLE','甲')").lastrowid
        conn.commit()
        return int(oid)
    finally:
        conn.close()


def test_a_role_with_only_the_resources_page_sees_nothing_else():
    app, _fake = _role_app()
    client, csrf = _client(app, "czwx")
    with client:
        shell = client.get("/api/shell").json()
        assert [i["key"] for s in shell["nav"] for i in s["items"]] == ["orders"]
        assert [i["key"] for i in shell["bottom"]] == ["settings"], "「设置」谁都收不走"
        assert shell["role"] == "外协甲" and shell["first_page"] == "orders"
        hidden = shell["hidden"]
        for key in ("home", "home.folders", "todos", "chat", "chat.files", "format", "format.xlsx", "check", "check.ai",
                    "pricing", "kb", "kb.pages", "customers", "meetings", "settings.model", "pricing.prices", "dict"):
            assert key in hidden, key
        # 别名跟着它指的那一样走：`dict` → 知识库（用不了）；`excel` / `deliver` / `form` → 资源页的子功能、`about` → 设置（都用得了）
        for key in ("orders", "orders.import", "orders.export", "orders.inbox", "settings", "excel", "deliver", "form", "about"):
            assert key not in hidden, key
        assert shell["knowledge_segments"] == []
        # 「你还可以」只剩去资源页建单那一张（导出合同那几张要整理页、记待办要待办页……都用不了）
        assert [c["key"] for c in shell["quick_actions"]] == ["new_order_folder"]
        assert not ({"format", "check", "chat", "pricing", "kb", "dict", "todos"} & set(shell["open_targets"]))
        assert set(shell["pages"]) == {"orders", "settings", "excel", "deliver", "form", "about"}
        # 硬调用不了那几页的接口：403、照实说一句（`features.hidden_said`）
        r = client.get("/api/format/meta")
        assert r.status_code == 403 and r.json()["detail"] == "这个岗位用不了「整理」。"
        assert client.get("/api/check/meta").json()["detail"] == "这个岗位用不了「核对」。"
        assert client.get("/api/knowledge/normalize").json()["detail"] == "这个岗位用不了「知识库」。"
        assert client.get("/api/knowledge/pages", params={"tab": "pages"}).status_code == 403
        for path in ("/api/chat/meta", "/api/quote/meta", "/api/todos", "/api/customers/meta", "/api/meetings/meta",
                     "/api/settings/model", "/api/prices/meta", "/api/home/quick", "/api/customer_sync/meta"):
            assert client.get(path).status_code == 403, path
        # 资源页的子功能（Excel 编辑、交付、表单）跟着 `orders.*` 一起用得了
        for path in ("/api/excel/meta", "/api/deliver", "/api/forms/contract"):
            assert client.get(path).status_code == 200, path
        # 资源页照常，连它的子功能一起
        got = client.get("/api/resources/orders")
        assert got.status_code == 200
        assert [e["key"] for e in got.json()["import_menu"]] == ["disk", "customer_list"]
        more = [e["key"] for e in got.json()["more_menu"] if e]
        assert {"scope", "customer_profile", "excel", "deliver", "ledger"} <= set(more), "资源页自己的那几项照摆"
        assert not ({"pricing", "prices"} & set(more)), "「更多」里去别页的项不摆"
        made = client.post("/api/resources/orders", json={"customer": "甲"}, headers={"X-CSRF-Token": csrf})
        assert made.status_code == 200
        folder = client.get(f"/api/resources/folder/{int(made.json()['order_id'])}").json()
        assert [t["key"] for t in folder["tabs"]] == ["files", "summary", "log", "inbox", "final", "outsource", "rebate"]
        # Ctrl+K 不列用不了的页
        found = client.get("/api/search", params={"q": "报价"}).json()
        assert not any(h["page"] == "pricing" for h in found["hits"])


def test_sub_features_are_hidden_and_gated_one_by_one():
    app, _fake = _role_app()
    oid = _seed_order()
    client, csrf = _client(app, "czdr")
    h = {"X-CSRF-Token": csrf}
    with client:
        shell = client.get("/api/shell").json()
        assert [i["key"] for s in shell["nav"] for i in s["items"]] == ["home", "orders"]
        assert shell["first_page"] == "home"
        hidden = shell["hidden"]
        assert {"orders.new", "orders.edit", "orders.delete", "orders.inbox", "orders.final", "orders.excel", "orders.deliver",
                "orders.export", "home.quick", "home.todos"} <= set(hidden)
        assert "orders.import" not in hidden and "home.folders" not in hidden
        got = client.get("/api/resources/orders").json()
        assert [e["key"] for e in got["import_menu"]] == ["disk", "customer_list"]
        assert [e["key"] for e in got["more_menu"] if e] == ["scope", "customer_profile"]
        r = client.post("/api/resources/orders", json={"customer": "甲"}, headers=h)
        assert r.status_code == 403 and r.json()["detail"] == "这个岗位用不了「新建订单」。"
        r = client.post("/api/resources/orders/status", json={"ids": [oid], "status": "complete"}, headers=h)
        assert r.status_code == 403 and r.json()["detail"] == "这个岗位用不了「改订单信息」。"
        r = client.post("/api/resources/orders/delete", json={"ids": [oid]}, headers=h)
        assert r.status_code == 403 and r.json()["detail"] == "这个岗位用不了「删除」。"
        folder = client.get(f"/api/resources/folder/{oid}").json()
        assert [t["key"] for t in folder["tabs"]] == ["files", "summary", "log"], "「AI收件箱」「已制合同」两签不摆"
        assert client.get(f"/api/inbox/{oid}").json()["detail"] == "这个岗位用不了「审单详情」。"
        assert client.get("/api/exports/precheck", params={"order_id": oid}).json()["detail"] == "这个岗位用不了「导出订单 / 合同」。"
        assert client.get("/api/home/quick").json()["detail"] == "这个岗位用不了「「你还可以」」。"
        assert client.get("/api/todos").status_code == 403


def test_format_targets_check_ai_and_chat_tools_follow_the_role():
    app, fake = testing.make_app()
    fake.roles[7] = {"name": "只转Excel", "features": ["format", "format.xlsx", "chat", "check"], "builtin": False}
    fake.users["czfx"] = testing.FakeUser("pw", name="只转Excel", role=7)
    client, csrf = _client(app, "czfx")
    h = {"X-CSRF-Token": csrf}
    with client:
        meta = client.get("/api/format/meta").json()
        assert [t["value"] for t in meta["targets"]] == ["xlsx"], "第二个框只摆用得了的目标"
        assert "erp" not in [m["key"] for m in meta["product_menu"]]
        r = client.post("/api/format/convert", json={"sources": [], "target": "pdf"}, headers=h)
        assert r.status_code == 403 and r.json()["detail"] == "这个岗位用不了「转 PDF」。"
        r = client.post("/api/format/rules", json={"sources": []}, headers=h)
        assert r.status_code == 403 and r.json()["detail"] == "这个岗位用不了「转换规则」。"
        assert client.post("/api/format/save_material", json={"sources": []}, headers=h).status_code == 403
        chat_meta = client.get("/api/chat/meta").json()
        assert chat_meta["tools"] == [], "常用工具栏一样都不摆"
        assert client.get("/api/chat/modes").json()["detail"] == "这个岗位用不了「模式切换」。"
        assert client.post("/api/chat/describe", json={}, headers=h).json()["detail"] == "这个岗位用不了「放文件」。"
        check_meta = client.get("/api/check/meta").json()
        assert "import" not in [m["key"] for m in check_meta["page_menu"]]
        from bll.check import orchestrate as orc

        assert check_meta["debounce_ms"] == orc.DEBOUNCE_MS, "用不了 AI 核对：按不叫模型那一档去抖"
        assert client.post("/api/check/import", json={"tokens": [], "order_id": 1}, headers=h).status_code == 403


def test_people_without_a_role_keep_everything():
    from activity.nav_map import NAV_SECTIONS

    app, _fake = testing.make_app()
    client, _c = _client(app, "czzs")
    with client:
        shell = client.get("/api/shell").json()
        assert client.get("/api/format/meta").status_code == 200
    assert shell["hidden"] == [] and shell["role"] == "" and shell["first_page"] == "home"
    assert [i["key"] for s in shell["nav"] for i in s["items"]] == [k for _t, items in NAV_SECTIONS for k, _l, _i in items]

