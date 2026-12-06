# -*- coding: utf-8 -*-
"""网页版「价目表」那一段的约定价与三处搜索（2026-12-06，`web/server/routers/prices.py`）。

用户 2026-12-06：「现在条目太多，需要有搜索条目的功能」「基价与加价规则的界面太过于抽象，人类无法理解使用逻辑」。
钉的是：
- 约定价那一页摆的就是 `bll/pricing/agreed.page` 那一份（电脑版同一份）：左边每一本、抬头、两张表每条一句话；
  老的八列与那几个字段名单不再下发；
- 三扇小窗的格子就是 `agreed.item_form / rule_form / book_form`；新增谁能看价谁就能加、修改与改这一本要「维护价格」
  （bll 的那一句照实交回）；
- 试算就是 `bll/quote/trial.book_trial`，不写库；
- 三处搜索走服务端 `q`、判据只在 bll：约定价、加工费、流动价格逐行等于 bll 自己筛出来的；带着搜索词而刚加的那一条被挡住时
  交回没筛过的并标 `dropped`；
- 写库的接口外协人员一律 403；成本价不交给没有「维护价格」的人；
- 右键「问 AI」那两张表的叫法跟着改了名。
"""

from __future__ import annotations

import json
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
    """两本：通用的「标准价目表」（两条单价、两条另加的费用）、冠鲁专属的一本（一条单价）。"""
    from bll.store import db

    conn = db.connect()
    ids: dict = {}
    cid = conn.execute("INSERT INTO customers(name) VALUES('山东冠鲁玻璃')").lastrowid
    ids["b1"] = conn.execute("INSERT INTO price_books(name, enabled) VALUES('标准价目表', 1)").lastrowid
    ids["b2"] = conn.execute("INSERT INTO price_books(name, customer_id, enabled) VALUES('冠鲁专价', ?, 1)",
                             (cid,)).lastrowid
    ids["i1"] = conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(?, '6厚钢化', 128)",
                             (ids["b1"],)).lastrowid
    ids["i2"] = conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(?, '8厚钢化', 160)",
                             (ids["b1"],)).lastrowid
    ids["i3"] = conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(?, '6厚钢化', 120)",
                             (ids["b2"],)).lastrowid
    ids["r1"] = conn.execute(
        "INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json, enabled, seq)"
        " VALUES(?, '异形加价', 'percent_of_base', 15, ?, 1, 0)",
        (ids["b1"], json.dumps({"remark_contains": ["异形"]}, ensure_ascii=False))).lastrowid
    ids["r2"] = conn.execute(
        "INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json, enabled, seq)"
        " VALUES(?, '打孔费', 'per_hole', 5, '{}', 1, 1)", (ids["b1"],)).lastrowid
    conn.commit()
    conn.close()
    return {k: int(v) for k, v in ids.items()}


def _seed_cost() -> int:
    from bll.pricing import engine
    from bll.store import db

    conn = db.connect()
    engine.seed_cost_model_book(conn, {"version": "2026", "cells": [
        {"charge": "insulate", "spacer_mm": 12, "length_max_m": 6, "amount": 35, "unit": "per_m2"},
        {"charge": "insulate", "spacer_mm": 16, "length_max_m": 6, "amount": 38, "unit": "per_m2"}]})
    book = conn.execute("SELECT id FROM price_books WHERE name = '成本模型（自动算价）'").fetchone()["id"]
    conn.close()
    return int(book)


def _app():
    app, fake = testing.make_app()
    fake.users["czpro"] = testing.FakeUser("pw", name="王销售", membership="pro")
    fake.users["czadm"] = testing.FakeUser("pw", name="管理员", membership="admin", caps=None)
    fake.users["czprice"] = testing.FakeUser("pw", name="管价钱的", membership="pro", caps=("price.edit",))
    fake.users["wx"] = testing.FakeUser("pw", name="外协王", membership="pro", caps=("price.edit",),
                                        limits=("files.shared_only",), outsourcer=True)
    return app


def _client(app, username="czpro"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, "pw")
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def _bll_page(book_id=None, q: str = "") -> dict:
    """bll 自己拼的那一页，摆成接口交回的样子（元组变列表）。"""
    from bll.pricing import agreed
    from bll.store import db

    conn = db.connect()
    try:
        got = agreed.page(agreed.snapshot(conn), book_id, q)
    finally:
        conn.close()
    return {
        "books": [{"id": b["id"], "cells": list(b["cells"]), "state": b["state"]} for b in got["books"]],
        "book_id": got["book_id"], "head": got["head"],
        "items": [{"id": r["id"], "cells": list(r["cells"]), "text": r["text"]} for r in got["items"]],
        "rules": [{"id": r["id"], "cells": list(r["cells"]), "text": r["text"], "name": r["name"]}
                  for r in got["rules"]],
    }


def _counts() -> tuple:
    from bll.store import db

    conn = db.connect()
    try:
        return tuple(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                     for t in ("price_books", "price_items", "price_rules", "change_log"))
    finally:
        conn.close()


# ---------------------------------------------------------------- 那一页摆什么

def test_the_page_is_the_shared_one_and_the_old_columns_are_gone():
    from bll.pricing import agreed

    ids = _seed()
    app = _app()
    client, _h = _client(app)
    with client:
        meta = client.get("/api/prices/meta").json()
        assert meta["agreed_names"] == dict(agreed.NAMES)
        assert meta["book_columns"] == list(agreed.BOOK_COLUMNS)
        assert meta["item_columns"] == list(agreed.ITEM_COLUMNS) and meta["rule_columns"] == list(agreed.RULE_COLUMNS)
        for old in ("tabs", "item_fields", "rule_fields", "kinds"):
            assert old not in meta, f"老的 {old} 不再下发（约定价的小窗由 prices/form 交）"
        assert meta["can_see"] is True and meta["can_edit"] is False
        first = client.get("/api/prices/books").json()
        assert first == _bll_page()
        who = {b["id"]: b["cells"] for b in first["books"]}
        assert who[ids["b1"]][:2] == ["标准价目表", agreed.REST] and who[ids["b2"]][:2] == ["冠鲁专价", "山东冠鲁玻璃"]
        assert all(len(b["cells"]) == len(agreed.BOOK_COLUMNS) and b["cells"][2] for b in first["books"])
        assert first["book_id"] == first["books"][0]["id"], "没点名哪一本就摆第一本"
        got = client.get(f"/api/prices/books?book_id={ids['b1']}").json()
        assert got == _bll_page(ids["b1"]) and got["book_id"] == ids["b1"] and got["head"]
        assert [r["id"] for r in got["items"]] == [ids["i1"], ids["i2"]]
        assert all(len(r["cells"]) == len(agreed.ITEM_COLUMNS) for r in got["items"])
        assert [r["name"] for r in got["rules"]] == ["异形加价", "打孔费"], "右键问 AI 的问句里认名字"
        assert all("name" not in r for r in got["items"])
        other = client.get(f"/api/prices/books?book_id={ids['b2']}").json()
        assert other == _bll_page(ids["b2"]) and [r["id"] for r in other["items"]] == [ids["i3"]]
        gone = client.get("/api/prices/books?book_id=999").json()
        assert gone["book_id"] == first["book_id"], "那一本不在了就摆第一本"


def test_the_two_ask_tables_carry_the_new_names():
    from web.server.routers import chat

    assert chat.ASK_TABLES["price_item"] == "约定单价" and chat.ASK_TABLES["price_rule"] == "另加的费用"


# ---------------------------------------------------------------- 三扇小窗

def test_the_three_windows_are_the_shared_forms():
    from bll.pricing import agreed, books

    ids = _seed()
    app = _app()
    client, _h = _client(app)
    with client:
        new = client.get("/api/prices/form?kind=item").json()
        spec = agreed.item_form()
        assert new["title"] == spec["title"] and new["ok"] == spec["ok"]
        assert [(f["key"], f["name"], f["kind"]) for f in new["fields"]] == \
            [(f["key"], f["name"], f["kind"]) for f in spec["fields"]]
        mode = next(f for f in new["fields"] if f["key"] == "mode")
        assert mode["options"] == [{"value": v, "label": n} for v, n in spec["fields"][0]["options"]]
        assert all(f["shown_when"] is None for f in new["fields"])
        edit = client.get(f"/api/prices/form?kind=item&id={ids['i1']}").json()
        values = {f["key"]: f["value"] for f in edit["fields"]}
        assert edit["title"] == "修改单价" and values["config"] == "6厚钢化" and values["unit_price"] == "128"
        assert values["thickness_mm"] == "", "不限的格子空着"
        rule = client.get(f"/api/prices/form?kind=rule&id={ids['r1']}").json()
        by = {f["key"]: f for f in rule["fields"]}
        assert by["name"]["value"] == "异形加价" and by["when"]["value"] == agreed.WHEN_COND
        assert by["words"]["kind"] == "list" and by["words"]["value"] == "异形", "几个词连成一串交给浏览器"
        assert by["words"]["shown_when"] == ["when", [agreed.WHEN_COND]]
        assert by["kind"]["value"] == "percent_of_base" and by["amount"]["value"] == "15"
        assert [f["key"] for f in client.get("/api/prices/form?kind=rule").json()["fields"]] == \
            [f["key"] for f in agreed.rule_form()["fields"]]
        book = client.get(f"/api/prices/form?kind=book&book_id={ids['b2']}").json()
        by = {f["key"]: f for f in book["fields"]}
        assert by["name"]["value"] == "冠鲁专价" and by["customer"]["value"] == "山东冠鲁玻璃"
        assert by["customer"]["options"][0] == {"value": "", "label": agreed.REST}
        assert {"value": "山东冠鲁玻璃", "label": "山东冠鲁玻璃"} in by["customer"]["options"]
        assert by["enabled"]["value"] == "1"
        # 不在了的、认不得的：照实说一句，不摆空窗
        got = client.get("/api/prices/form?kind=item&id=999")
        assert got.status_code == 400 and got.json()["detail"] == books.ROW_GONE
        got = client.get("/api/prices/form?kind=rule&id=999")
        assert got.status_code == 400 and got.json()["detail"] == books.ROW_GONE
        got = client.get("/api/prices/form?kind=book&book_id=999")
        assert got.status_code == 400 and got.json()["detail"] == books.BOOK_GONE
        assert client.get("/api/prices/form?kind=other").status_code == 400


# ---------------------------------------------------------------- 新增、修改、改这一本

def test_adding_is_for_anyone_who_sees_prices_and_editing_needs_the_capability():
    from bll.pricing import books

    ids = _seed()
    app = _app()
    pro, hp = _client(app)
    price, hpr = _client(app, "czprice")
    with pro, price:
        b1 = ids["b1"]
        bad = pro.post("/api/prices/items", json={"book_id": b1, "values": {"unit_price": "10"}}, headers=hp).json()
        assert bad["bad"] is True and bad["result"] == "配置没填。" and len(bad["items"]) == 2
        bad = pro.post("/api/prices/items", json={"book_id": b1, "values": {"config": "10厚钢化", "unit_price": "贵"}},
                       headers=hp).json()
        assert bad["bad"] is True and bad["result"] == "「单价」要是数。"
        ok = pro.post("/api/prices/items", json={"book_id": b1, "values": {
            "mode": "exact", "config": "10厚钢化", "unit_price": "200"}}, headers=hp).json()
        assert ok["bad"] is False and ok["result"].startswith("已添加") and len(ok["items"]) == 3
        assert ok == dict(_bll_page(b1), result=ok["result"], bad=False)
        new_item = max(r["id"] for r in ok["items"])
        # 修改：没有「维护价格」bll 自己拒，那一句照实交回、一格不动
        no = pro.post("/api/prices/items", json={"book_id": b1, "id": ids["i1"], "values": {
            "mode": "exact", "config": "6厚钢化", "unit_price": "130"}}, headers=hp).json()
        assert no["bad"] is True and no["result"] == books.NO_PRICE_EDIT
        assert next(r for r in no["items"] if r["id"] == ids["i1"]) == \
            next(r for r in ok["items"] if r["id"] == ids["i1"])
        done = price.post("/api/prices/items", json={"book_id": b1, "id": ids["i1"], "values": {
            "mode": "exact", "config": "6厚钢化", "unit_price": "130"}}, headers=hpr).json()
        assert done["bad"] is False and done["result"] == "已修改这一条单价。"
        assert "130" in next(r for r in done["items"] if r["id"] == ids["i1"])["text"]
        same = price.post("/api/prices/items", json={"book_id": b1, "id": ids["i1"], "values": {
            "mode": "exact", "config": "6厚钢化", "unit_price": "130"}}, headers=hpr).json()
        assert same["bad"] is True and same["result"] == books.UNCHANGED
        # 另加的费用：新增带条件的一条（几个词写成一串）、修改
        bad = pro.post("/api/prices/rules", json={"book_id": b1, "values": {
            "name": "超长", "when": "cond", "kind": "per_m2", "amount": "8"}}, headers=hp).json()
        assert bad["bad"] is True and bad["result"] == "条件一格都没填。"
        ok = pro.post("/api/prices/rules", json={"book_id": b1, "values": {
            "name": "开缺口", "when": "cond", "words": "缺口、开槽", "kind": "per_notch", "amount": "12"}},
            headers=hp).json()
        assert ok["bad"] is False and ok["result"].startswith("已添加") and len(ok["rules"]) == 3
        new_rule = next(r for r in ok["rules"] if r["name"] == "开缺口")
        assert "缺口" in new_rule["text"] and "开槽" in new_rule["text"] and "12" in new_rule["text"]
        no = pro.post("/api/prices/rules", json={"book_id": b1, "id": ids["r2"], "values": {
            "name": "打孔费", "when": "every", "kind": "per_hole", "amount": "6"}}, headers=hp).json()
        assert no["bad"] is True and no["result"] == books.NO_PRICE_EDIT
        done = price.post("/api/prices/rules", json={"book_id": b1, "id": ids["r2"], "values": {
            "name": "打孔费", "when": "every", "kind": "per_hole", "amount": "6"}}, headers=hpr).json()
        assert done["bad"] is False and done["result"] == "已修改「打孔费」。"
        assert "6" in next(r for r in done["rules"] if r["id"] == ids["r2"])["text"]
        # 改这一本
        no = pro.post("/api/prices/book", json={"book_id": b1, "values": {"name": "标准价", "customer": "",
                                                                         "enabled": "1"}}, headers=hp).json()
        assert no["bad"] is True and no["result"] == books.NO_PRICE_EDIT
        done = price.post("/api/prices/book", json={"book_id": b1, "values": {"name": "标准价", "customer": "",
                                                                             "enabled": "1"}}, headers=hpr).json()
        assert done["bad"] is False and done["result"] == "已修改价目表「标准价」。"
        assert next(b for b in done["books"] if b["id"] == b1)["cells"][0] == "标准价" and done["book_id"] == b1
        assert price.post("/api/prices/book", json={"values": {"name": "x"}}, headers=hpr).status_code == 400
        # 新建一本、删除（要「维护价格」）
        nb = pro.post("/api/prices/new-book", headers=hp).json()
        assert nb["result"] == "已新建一张通用价目表。" and nb["book_id"] == max(b["id"] for b in nb["books"])
        assert nb["items"] == [] and nb["rules"] == []
        denied = pro.post("/api/prices/delete", json={"table": "price_items", "ids": [new_item], "book_id": b1},
                          headers=hp).json()
        assert len(denied["items"]) == 3, "删除要「维护价格」"
        gone = price.post("/api/prices/delete", json={"table": "price_items", "ids": [new_item], "book_id": b1},
                          headers=hpr).json()
        assert [r["id"] for r in gone["items"]] == [ids["i1"], ids["i2"]]
        none = price.post("/api/prices/delete", json={"table": "price_rules", "ids": [], "book_id": b1},
                          headers=hpr).json()
        assert none["result"] == books.NO_ROW


# ---------------------------------------------------------------- 试算

def test_trial_is_the_shared_one_and_writes_nothing(monkeypatch):
    from bll.quote import trial
    from bll.store import db

    ids = _seed()
    app = _app()
    client, h = _client(app)
    text = "6厚钢化 1000×2000 2片"
    with client:
        before = _counts()
        got = client.post("/api/prices/trial", json={"book_id": ids["b1"], "text": text}, headers=h).json()
        assert set(got) == {"ok", "said", "lines", "item_ids", "rule_ids"}
        assert got["ok"] is True and got["item_ids"] == [ids["i1"]], "对上的那条单价带着编号（页面拿它点亮那一行）"
        assert got["lines"] and all(isinstance(x, str) for x in got["lines"])
        assert any("128" in x for x in got["lines"])
        assert _counts() == before, "试算不写库"
        monkeypatch.setattr("bll.pricing.books.can_see_price", lambda: True)
        conn = db.connect()
        try:
            want = trial.book_trial(conn, ids["b1"], text)
        finally:
            conn.close()
        assert got["lines"] == list(want["lines"]) and got["said"] == want["said"]
        assert got["rule_ids"] == [int(i) for i in want["rule_ids"]]
        empty = client.post("/api/prices/trial", json={"book_id": ids["b1"], "text": "  "}, headers=h).json()
        assert empty["ok"] is False and empty["said"] == trial.NO_SPEC and empty["lines"] == []


# ---------------------------------------------------------------- 三处搜索

def test_searching_agreed_prices_is_done_by_the_shared_judgment():
    ids = _seed()
    app = _app()
    client, h = _client(app)
    with client:
        b1 = ids["b1"]
        got = client.get("/api/prices/books", params={"q": "冠鲁"}).json()
        assert got == _bll_page(None, "冠鲁") and [b["id"] for b in got["books"]] == [ids["b2"]]
        got = client.get("/api/prices/books", params={"book_id": b1, "q": "8厚"}).json()
        assert got == _bll_page(b1, "8厚") and [r["id"] for r in got["items"]] == [ids["i2"]] and got["rules"] == []
        got = client.get("/api/prices/books", params={"book_id": b1, "q": "异形"}).json()
        assert got["items"] == [] and [r["id"] for r in got["rules"]] == [ids["r1"]]
        none = client.get("/api/prices/books", params={"q": "没有这一条"}).json()
        assert none["books"] == [] and none["book_id"] is None and none["items"] == []
        # 带着搜索词加一条搜得到的：交回的照样筛过
        ok = client.post("/api/prices/items", json={"book_id": b1, "q": "8厚", "values": {
            "config": "8厚半钢", "unit_price": "150"}}, headers=h).json()
        assert ok["bad"] is False and "dropped" not in ok
        assert [r["cells"][1] for r in ok["items"]] == [r["cells"][1] for r in _bll_page(b1, "8厚")["items"]]
        assert len(ok["items"]) == 2
        # 加的那一条被搜索词挡住：交回没筛过的并标出来（浏览器把搜索框清掉）
        ok = client.post("/api/prices/items", json={"book_id": b1, "q": "8厚", "values": {
            "config": "12厚钢化", "unit_price": "260"}}, headers=h).json()
        assert ok["bad"] is False and ok["dropped"] is True and len(ok["items"]) == 4
        ok = client.post("/api/prices/rules", json={"book_id": b1, "q": "8厚", "values": {
            "name": "加急", "when": "once", "kind": "fixed", "amount": "100"}}, headers=h).json()
        assert ok["bad"] is False and ok["dropped"] is True and any(r["name"] == "加急" for r in ok["rules"])
        # 没存成的不动搜索
        bad = client.post("/api/prices/items", json={"book_id": b1, "q": "8厚", "values": {}}, headers=h).json()
        assert bad["bad"] is True and "dropped" not in bad and len(bad["items"]) == 2
        # 新建的一本被搜索词挡住
        nb = client.post("/api/prices/new-book", json={"q": "冠鲁"}, headers=h).json()
        assert nb["dropped"] is True and nb["book_id"] == max(b["id"] for b in nb["books"])


def test_searching_fees_and_the_brand_table():
    from bll import clock
    from bll.pricing import books, find
    from bll.pricing import brand_table as bt
    from bll.store import db

    _seed()
    book = _seed_cost()
    app = _app()
    admin, ha = _client(app, "czadm")
    with admin:
        fees = admin.get("/api/prices/fees").json()
        assert fees["cost"] is True and fees["book_id"] == book and len(fees["rules"]) == 2
        word = fees["rules"][1]["cells"][1]
        got = admin.get("/api/prices/fees", params={"q": word}).json()
        conn = db.connect()
        try:
            rows = books.cost_rows(conn, book, today=clock.now().date())
        finally:
            conn.close()
        want = find.keep(rows, word, lambda r: [r["cells"][i] for i in books.COST_FIND_COLS])
        assert [r["id"] for r in got["rules"]] == [r["id"] for r in want] == [fees["rules"][1]["id"]]
        assert admin.get("/api/prices/fees", params={"q": "没有这一格"}).json()["rules"] == []
        # 带着搜索词改金额：交回的照样筛过；加一格被搜索词挡住时交回全部并标出来
        edited = admin.post("/api/prices/cost-edit", json={"rule_id": got["rules"][0]["id"], "text": "39", "q": word},
                            headers=ha).json()
        assert edited["bad"] is False and [r["id"] for r in edited["rules"]] == [got["rules"][0]["id"]]
        added = admin.post("/api/prices/cost-cell", json={"charge": "insulate", "values": {
            "spacer_mm": "20", "length_max_m": "6"}, "amount": "42", "q": word}, headers=ha).json()
        assert added["bad"] is False and added["dropped"] is True and len(added["rules"]) == 3
        # 流动价格
        done = admin.post("/api/prices/brand-op", json={"op": "add_category", "args": {
            "kind": "raw_glass", "name": "8mm-12mm", "glass": "白玻", "thickness_min": 8, "thickness_max": 12}},
            headers=ha).json()
        cat = done["blocks"][0]["cat"]
        admin.post("/api/prices/brand-op", json={"op": "add_brand", "args": {
            "cat": cat, "brand": "其他", "amount": "1300", "members": "金晶、奥华"}}, headers=ha)
        admin.post("/api/prices/brand-op", json={"op": "add_brand", "args": {
            "cat": cat, "brand": "南玻", "amount": "1280"}}, headers=ha)
        full = admin.get("/api/prices/brands").json()
        assert [r["brand"] for r in full["rows"]] == ["其他", "金晶", "奥华", "南玻"]
        assert all("hit" not in r for r in full["rows"])
        got = admin.get("/api/prices/brands", params={"q": "金晶"}).json()
        conn = db.connect()
        try:
            blocks = bt.table(conn, clock.now().date())
        finally:
            conn.close()
        want = bt.flat_rows(blocks, expanded={b.rule_id for blk in blocks for b in blk.brands if b.members},
                            query="金晶")
        assert [(r["kind"], r["rule_id"], r["brand"], r["cells"]) for r in got["rows"]] == \
            [(r["kind"], r["rule_id"], r["brand"], list(r["cells"])) for r in want]
        assert [(r["kind"], r["brand"], r.get("hit", False)) for r in got["rows"]] == \
            [("brand", "其他", False), ("member", "金晶", True)], "搜到的是「其他」的成员：那一行带 hit，收着也要摆"
        assert len(got["blocks"]) == 1, "每一类的样子照旧整份交（小窗里的下拉要它）"
        got = admin.get("/api/prices/brands", params={"q": "南玻"}).json()
        assert [r["brand"] for r in got["rows"]] == ["南玻"] and got["rows"][0]["cells"][1] == "8mm-12mm"
        # 带着搜索词加一个搜不到的品牌：交回全部并标出来；搜得到的照样筛过
        added = admin.post("/api/prices/brand-op", json={"op": "add_brand", "q": "南玻", "args": {
            "cat": cat, "brand": "信义", "amount": "1290"}}, headers=ha).json()
        assert added["bad"] is False and added["dropped"] is True
        assert [r["brand"] for r in added["rows"] if r["kind"] == "brand"] == ["其他", "南玻", "信义"]
        price = next(r for r in added["rows"] if r["brand"] == "南玻")
        edited = admin.post("/api/prices/brand-op", json={"op": "edit_price", "q": "南玻", "args": {
            "rule_id": price["rule_id"], "amount": "1285"}}, headers=ha).json()
        assert edited["bad"] is False and "dropped" not in edited
        assert [(r["brand"], r["cells"][3]) for r in edited["rows"]] == [("南玻", "1285")]


# ---------------------------------------------------------------- 权限

def test_outsourcers_cannot_write_through_any_of_these():
    from bll.auth import limits

    ids = _seed()
    _seed_cost()
    app = _app()
    wx, hw = _client(app, "wx")
    posts = (
        ("/api/prices/items", {"book_id": ids["b1"], "values": {"config": "x", "unit_price": "1"}}),
        ("/api/prices/rules", {"book_id": ids["b1"], "values": {"name": "x", "kind": "per_hole", "amount": "1"}}),
        ("/api/prices/book", {"book_id": ids["b1"], "values": {"name": "x"}}),
        ("/api/prices/new-book", {}),
        ("/api/prices/seed", {"kind": "cost"}),
        ("/api/prices/delete", {"table": "price_items", "ids": [ids["i1"]], "book_id": ids["b1"]}),
        ("/api/prices/cost-edit", {"rule_id": 1, "text": "1"}),
        ("/api/prices/notice/apply", {"text": "8mm白玻 1250元/吨", "picks": [0]}),
        ("/api/prices/brand-op", {"op": "add_category", "args": {"kind": "raw_glass", "name": "x"}}),
        ("/api/prices/cost-params", {"params": {}}),
        ("/api/prices/cost-cell", {"charge": "insulate", "values": {"spacer_mm": "20"}, "amount": "1"}),
    )
    with wx:
        before = _counts()
        for path, body in posts:
            got = wx.post(path, json=body, headers=hw)
            assert got.status_code == 403 and got.json()["detail"] == limits.READ_ONLY_SAID + "。", path
        assert _counts() == before


def test_cost_prices_stay_with_people_who_maintain_prices():
    """没有「维护价格」的人：写接口被 bll 拒了之后只交回那一句，不把加工费那张表（内部成本价）带回去。"""
    from bll.pricing import books

    ids = _seed()
    _seed_cost()
    app = _app()
    pro, hp = _client(app)
    admin, _ha = _client(app, "czadm")
    with pro, admin:
        rid = admin.get("/api/prices/fees").json()["rules"][0]["id"]
        assert pro.get("/api/prices/fees").status_code == 403
        assert pro.get("/api/prices/brands", params={"q": "金晶"}).status_code == 403
        for path, body in (
            ("/api/prices/cost-edit", {"rule_id": rid, "text": "99"}),
            ("/api/prices/cost-cell", {"charge": "insulate", "values": {"spacer_mm": "20"}, "amount": "40"}),
            ("/api/prices/delete", {"table": "price_rules", "ids": [rid], "fees": True}),
            ("/api/prices/seed", {"kind": "cost"}),
        ):
            got = pro.post(path, json=body, headers=hp)
            assert got.status_code == 200, path
            assert "rules" not in got.json() and "items" not in got.json(), path
        assert pro.post("/api/prices/seed", json={"kind": "cost"}, headers=hp).json() == \
            {"result": books.COST_ADMIN_ONLY, "bad": True}
        assert [r["id"] for r in admin.get("/api/prices/fees").json()["rules"]][0] == rid, "一格都没动"
        # 约定价那一页里看不到成本模型那本
        assert all("成本模型" not in b["cells"][0] for b in pro.get("/api/prices/books").json()["books"])
        assert {b["id"] for b in pro.get("/api/prices/books").json()["books"]} == {ids["b1"], ids["b2"]}
