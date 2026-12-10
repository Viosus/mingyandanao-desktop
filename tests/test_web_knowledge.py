# -*- coding: utf-8 -*-
"""网页版知识库（2026-10-26 网页版第 1 期）：归一词典与用户记忆。

表头、每一行摆什么、那一句数是电脑版同一份（bll/widgets/knowledge_text.py）；权限的闸在 bll（normalize_dict / memory），
这里钉住路由交出去的就是那一份、没权限的人新增成提议 / 确认与删除不动、记忆只摆也只删得了自己的。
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


def _client(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, resp.json()["csrf"]


def test_normalize_add_is_a_proposal_without_rules_edit_and_reviewer_confirms():
    app, fake = testing.make_app()
    fake.users["czsh"] = testing.FakeUser("pw2", name="审", caps=("kb.edit", "kb.review", "rules.edit"))
    proposer, c1 = _client(app)
    reviewer, c2 = _client(app, "czsh", "pw2")
    with proposer, reviewer:
        added = proposer.post("/api/knowledge/normalize", json={"dict_type": "膜系", "variant": "双银", "standard": "双银Low-E"},
                              headers={"X-CSRF-Token": c1}).json()
        assert added["result"] == "已记下「双银」（待确认：没有「维护 AI 规则」权限）。"
        assert added["columns"] == ["编号", "类型", "哪家的写法", "变体", "标准名", "状态"]
        row = added["rows"][0]
        assert row["values"][1:] == ["膜系", "", "双银", "双银Low-E", "待确认"] and row["pending"]
        # 2026-12-05：表上本厂的在前，后面是随程序发的行业术语（没有编号、行键是负数、状态「随程序发」）
        shipped = [r for r in added["rows"] if r["id"] < 0]
        assert shipped and len(shipped) == len(added["rows"]) - 1
        assert all(r["values"][0] == "" and r["values"][5] == "随程序发" and not r["pending"] for r in shipped)
        assert added["note"] == f"本厂 1 条，随程序发 {len(shipped)} 条。"
        assert added["caps"] == {"review": False, "rules_edit": False, "kb_edit": True}
        denied = proposer.post("/api/knowledge/normalize/confirm", json={"ids": [row["id"]]},
                               headers={"X-CSRF-Token": c1}).json()
        assert denied["result"].endswith("没有确认。") and denied["rows"][0]["pending"]
        ok = reviewer.post("/api/knowledge/normalize/confirm", json={"ids": [row["id"]]},
                           headers={"X-CSRF-Token": c2}).json()
        assert ok["result"] == "已确认 1 条。" and ok["rows"][0]["values"][5] == "生效"
        # 随程序发的不在公司库里：确认、删除都只认本厂的那几条
        kept = reviewer.post("/api/knowledge/normalize/delete", json={"ids": [shipped[0]["id"]]},
                             headers={"X-CSRF-Token": c2}).json()
        assert kept["result"] == "选中的是随程序发的词条，没有改。" and len(kept["rows"]) == len(ok["rows"])
        gone = reviewer.post("/api/knowledge/normalize/delete", json={"ids": [row["id"]]},
                             headers={"X-CSRF-Token": c2}).json()
        assert gone["result"] == "已删除 1 条。" and all(r["id"] < 0 for r in gone["rows"])
        scoped = reviewer.post("/api/knowledge/normalize",
                               json={"dict_type": "玻璃颜色", "variant": "Y0", "standard": "优质浮法", "scope": "信义"},
                               headers={"X-CSRF-Token": c2}).json()
        assert scoped["rows"][0]["values"][1:5] == ["玻璃颜色", "信义", "Y0", "优质浮法"]
        empty = proposer.post("/api/knowledge/normalize", json={"dict_type": "膜系", "variant": " ", "standard": "x"},
                              headers={"X-CSRF-Token": c1})
        assert empty.status_code == 400 and empty.json()["detail"] == "变体与标准名都要填。"


def test_memory_lists_and_edits_only_my_own():
    from bll import context
    from bll.auth import service
    from bll.knowledge import memory
    from bll.store import db

    app, fake = testing.make_app()
    fake.users["czls"] = testing.FakeUser("pw2", name="李四")
    conn = db.connect()
    for who, body in (("czzs", "称呼我张工"), ("czls", "回答短一点")):
        ident = service.Identity(username=who, membership="pro", via="cloud", server_id=testing.COMPANY)
        with context.bind(context.RequestContext(identity=ident, session_token="t", gls1="g")):
            ok, said = memory.save(conn, body=body, feature="chat")
            assert ok, said
    conn.close()
    mine, csrf = _client(app)
    other, _c = _client(app, "czls", "pw2")
    with mine, other:
        got = mine.get("/api/knowledge/memory").json()
        assert got["columns"] == ["编号", "用在", "单据", "客户", "内容"]
        assert [r["text"] for r in got["rows"]] == ["称呼我张工"] and got["note"] == "共 1 条。"
        assert got["rows"][0]["values"][1] == "对话"
        mid = got["rows"][0]["id"]
        theirs = other.get("/api/knowledge/memory").json()["rows"]
        assert [r["text"] for r in theirs] == ["回答短一点"]
        steal = mine.put(f"/api/knowledge/memory/{theirs[0]['id']}", json={"text": "x"}, headers={"X-CSRF-Token": csrf})
        assert steal.status_code == 404
        edited = mine.put(f"/api/knowledge/memory/{mid}", json={"text": "称呼我张总"}, headers={"X-CSRF-Token": csrf}).json()
        assert [r["text"] for r in edited["rows"]] == ["称呼我张总"]
        mine.post("/api/knowledge/memory/delete", json={"ids": [theirs[0]["id"]]}, headers={"X-CSRF-Token": csrf})
        assert [r["text"] for r in other.get("/api/knowledge/memory").json()["rows"]] == ["回答短一点"], "删不了别人的"
        gone = mine.post("/api/knowledge/memory/delete", json={"ids": [mid]}, headers={"X-CSRF-Token": csrf}).json()
        assert gone["rows"] == []


def test_pages_and_rules_list_like_the_desktop_panel():
    from bll import context
    from bll.auth import service
    from bll.knowledge import listing, store
    from bll.knowledge.model import Page
    from bll.store import db

    app, _fake = testing.make_app()
    conn = db.connect()
    ident = service.Identity(username="czzs", membership="pro", via="cloud", server_id=testing.COMPANY, caps=("kb.edit",))
    with context.bind(context.RequestContext(identity=ident, session_token="t", gls1="g")):
        ok, said = store.add_page(conn, Page(slug="glass-tip", title="中空玻璃常识", body="12A 是空气层", feature="chat",
                                             kind="doc", status="pending", source="db"), updated_by="张三（czzs）")
        assert ok, said
    conn.close()
    client, _csrf = _client(app)
    with client:
        pages = client.get("/api/knowledge/pages", params={"tab": "pages"}).json()
        none = client.get("/api/knowledge/pages", params={"tab": "pages", "keyword": "不存在的词"}).json()
        rules = client.get("/api/knowledge/pages", params={"tab": "skills"}).json()
    assert pages["columns"] == listing.columns(False)
    mine = next(r for r in pages["rows"] if r["title"] == "中空玻璃常识")
    assert mine["values"][-1] == "中空玻璃常识" and mine["body"] == "12A 是空气层"
    assert dict(mine["facts"])["状态"] == "待确认"
    assert none["rows"] == [] and none["note"] == "没有匹配「不存在的词」的页。"
    # 第 7 期起「冲突」那一列摆上（程序查的那一种谁打开都有；AI 体检的只读缓存，没体检过的由页面另起一件任务去查）
    assert rules["columns"] == listing.columns(True) and rules["columns"][-1] == "标题"
    assert [o["key"] for o in rules["owners"]] == ["", "shared", "mine"] and pages["owners"] == []
    assert "inbox" in [f["key"] for f in rules["features"]] and "inbox" not in [f["key"] for f in pages["features"]]
    assert all(r["values"][-1] for r in rules["rows"]), "程序规则不摆、每一行都有标题"
