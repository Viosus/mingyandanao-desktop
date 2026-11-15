# -*- coding: utf-8 -*-
"""网页版报价页与设置「价目表」（2026-10-27 网页版第 6 期）。

钉的是：干活的是电脑版同一份（`bll/quote/session.py`、`service.py`、`bll/widgets/quote_text.py`、`bll/pricing/books.py`），
那几句话逐字一样；整页受看价权限门控；框里的来源（库里的 / 交上来的）读成条目、报价单里记来源不记服务器路径；
本单改一格、恢复、确认、整单项、让价、存版、报价文件打开 / 删除 / 转订单；从资源页出单转过来的回程；价目表读写与管理员闸门。
"""

from __future__ import annotations

import json
import sys
import time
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


def _seed(*, order: bool = False) -> dict:
    from bll.store import db

    conn = db.connect()
    ids: dict = {}
    conn.execute("INSERT INTO price_books(name, enabled) VALUES('标准价目表', 1)")
    conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(1, '6厚钢化', 128)")
    conn.execute(
        "INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json, enabled, seq)"
        " VALUES(1, '异形加价', 'percent_of_base', 15, ?, 1, 0)",
        (json.dumps({"remark_contains": ["异形"]}, ensure_ascii=False),))
    if order:
        ids["order"] = conn.execute("INSERT INTO orders(order_no, customer, status, project_name) VALUES(?,?,?,?)",
                                    ("JX260910001", "山东冠鲁玻璃", "complete", "冠鲁A地块")).lastrowid
        ml = conn.execute("INSERT INTO material_lists(order_id, project_name) VALUES(?, '冠鲁A地块')",
                          (ids["order"],)).lastrowid
        conn.execute("INSERT INTO material_lines(material_list_id, glass_no, product_config, width_mm, height_mm, qty,"
                     " remark) VALUES(?,'1-1','6厚钢化',1000,2000,2,'')", (ml,))
    conn.commit()
    conn.close()
    return ids


def _app():
    app, fake = testing.make_app()
    fake.users["czpro"] = testing.FakeUser("pw", name="王销售", membership="pro")
    fake.users["czadm"] = testing.FakeUser("pw", name="管理员", membership="admin", caps=None)
    fake.users["czbas"] = testing.FakeUser("pw", name="新销售", membership="basic")
    return app


def _client(app, username="czpro"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, "pw")
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def _wait(app, job_id, owner="jxqc|czpro", timeout=20.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app.state.brain.jobs.get(job_id, owner)
        if job is not None and job.state in ("done", "error", "stopped"):
            return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


def _read(app, client, h, sources=(), text=SPEC, **extra):
    got = client.post("/api/quote/sources", json={"sources": list(sources), "text": text, **extra}, headers=h).json()
    job = _wait(app, got["job_id"])
    assert job.state == "done", job.error
    return job.result


def _find(node, pred):
    if pred(node):
        return node
    for c in node.get("children") or []:
        hit = _find(c, pred)
        if hit is not None:
            return hit
    return None


def test_without_price_permission_nothing_is_shown():
    _seed()
    app = _app()
    basic, h = _client(app, "czbas")
    with basic:
        meta = basic.get("/api/quote/meta").json()
        denied = "当前账号没有查看价格的权限，报价内容不予显示。"
        assert meta["can_see"] is False and meta["denied"] == denied
        got = basic.get("/api/quote/state")
        assert got.status_code == 403 and got.json()["detail"] == denied
        assert basic.post("/api/quote/sources", json={"text": SPEC}, headers=h).status_code == 403
        assert basic.get("/api/prices/books").status_code == 403


def test_spec_text_gives_a_price_like_the_desktop():
    from bll.widgets import quote_text as qt

    _seed()
    app = _app()
    client, h = _client(app)
    with client:
        meta = client.get("/api/quote/meta").json()
        assert [s["label"] for s in meta["sections"]] == ["报价", "报价文件"]
        assert meta["file_columns"] == list(qt.FILE_COLUMNS) and meta["debounce_ms"] == 800
        got = _read(app, client, h)
        s = got["state"]
        assert got["result"] == "读出 2 行。"
        assert s["total_text"] == "576.00 元" and s["count_text"] == "2/2 已确认"
        assert len(s["items"]) == 2 and s["items"][0]["checked"] and "6厚钢化" in s["items"][0]["head"]
        assert s["doc_id"] is None and not s["saved"], "算出来先不存"
        tree = s["view"]["tree"]
        assert tree["slot"]["tone"] == qt.SLOT_PLAIN and "meta" in tree and "copy" in tree
        unit = _find(tree, lambda n: n["key"].endswith(":unit_price"))
        assert unit is not None and unit["editable"] and unit["slot"]["text"]


def test_change_a_cell_reset_it_and_save():
    from bll.widgets import quote_text as qt

    _seed()
    app = _app()
    client, h = _client(app)
    with client:
        s = _read(app, client, h)["state"]
        unit = _find(s["view"]["tree"], lambda n: n["key"].endswith(":unit_price"))
        got = client.post("/api/quote/value", json={"key": unit["key"], "text": "150"}, headers=h).json()
        assert not got["bad"] and got["result"].startswith(f"「{unit['name']}」改成 150")
        changed = _find(got["state"]["view"]["tree"], lambda n: n["key"] == unit["key"])
        assert changed["overridden"] and "原值 128" in changed["meta"] and changed["resettable"]
        bad = client.post("/api/quote/value", json={"key": unit["key"], "text": "abc"}, headers=h).json()
        assert bad["bad"] and bad["result"] == "「abc」不是数。"
        back = client.post("/api/quote/reset", json={"key": unit["key"]}, headers=h).json()
        assert back["result"] == qt.RESET_SAID and back["state"]["total_text"] == "576.00 元"
        whole = client.post("/api/quote/whole", json={"name": "运费", "amount": "50"}, headers=h).json()
        assert whole["result"] == "整单项「运费」已记上。" and not whole["bad"]
        disc = client.post("/api/quote/discount", headers=h).json()
        assert disc["edit_key"] == "discount"
        saved = client.post("/api/quote/save", json={"title": "测试报价", "customer": "山东冠鲁玻璃"}, headers=h).json()
        assert not saved["bad"] and saved["result"].startswith("已存为第 1 版") and saved["state"]["saved"]
        files = client.get("/api/quote/files").json()
        assert files["note"] == "" and [r["title"] for r in files["rows"]] == ["测试报价"]
        assert files["rows"][0]["cells"][3] == "第 1 版"


def test_library_files_are_remembered_as_sources_not_server_paths(tmp_path):
    from bll.store import db

    _seed()
    from openpyxl import Workbook

    from bll.config import data_root

    # 库里的文件在服务器上只会落在数据盘里；数据盘以外的路径网页服务端一概不认（2026-11-04 安全评估 A1）
    sheet = data_root() / "exports" / "料单甲.xlsx"
    sheet.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "1-玻璃单"
    ws.append(["项目名称：测试项目"])
    ws.append(["序号", "玻璃编号", "玻璃配置", "规格尺寸（mm）", "", "数量（块）", "备注"])
    ws.append(["", "", "", "宽度 W", "高度 H"])
    ws.append([1, "BL-101", "6厚钢化", 1000, 2000, 2, ""])
    wb.save(str(sheet))
    conn = db.connect()
    fid = conn.execute("INSERT INTO files(sha256, src_path, doc_kind) VALUES(?,?,?)",
                       ("ab" * 32, str(sheet), "material")).lastrowid
    conn.commit()
    conn.close()
    app = _app()
    client, h = _client(app)
    with client:
        got = _read(app, client, h, sources=[{"src": f"lib-{fid}", "name": "料单甲.xlsx"}], text="")
        s = got["state"]
        assert s["sources"] == [{"src": f"lib-{fid}", "name": "料单甲.xlsx", "note": s["sources"][0]["note"],
                                 "sheets": None}]
        assert str(tmp_path) not in json.dumps(got, ensure_ascii=False), "服务器上的路径不交给浏览器"
        assert s["has_quote"] and s["sources"][0]["note"] == "1 行" and s["total_text"] == "512.00 元"
        client.post("/api/quote/save", json={"title": "库里的", "customer": ""}, headers=h)
        doc_id = client.get("/api/quote/files").json()["rows"][0]["id"]
        app.state.brain.quotes.clear()   # 眼前那一份清掉（同服务重启之后：一份都不留），再打开存下的那一份
        opened = client.post("/api/quote/open", json={"doc_id": doc_id}, headers=h).json()
        assert [x["src"] for x in opened["state"]["sources"]] == [f"lib-{fid}"], "还在的原件放回框里"
        assert opened["state"]["title"] == "库里的" and opened["result"] == ""


def test_delete_asks_first_and_to_order_needs_a_customer():
    _seed()
    app = _app()
    client, h = _client(app)
    with client:
        _read(app, client, h)
        client.post("/api/quote/save", json={"title": "删掉的", "customer": ""}, headers=h)
        doc_id = client.get("/api/quote/files").json()["rows"][0]["id"]
        no = client.post(f"/api/quote/files/{doc_id}/to-order", headers=h).json()
        assert no["bad"] and no["result"] == "没有转：报价单上没写客户。"
        ask = client.post("/api/quote/files/delete", json={"ids": [doc_id]}, headers=h).json()
        assert ask["ask"] == "从列表中删除选中的 1 条报价文件？"
        done = client.post("/api/quote/files/delete", json={"ids": [doc_id], "confirm": True}, headers=h).json()
        assert done["result"] == "已删除报价单「删掉的」。"
        assert client.get("/api/quote/files").json()["rows"] == []


def test_coming_from_an_export_returns_to_the_same_document():
    from bll.widgets import quote_text as qt

    ids = _seed(order=True)
    app = _app()
    client, h = _client(app)
    with client:
        got = client.post("/api/quote/open-order", json={"order_id": ids["order"], "return_to": "orders_export",
                                                         "doc": "contract"}, headers=h).json()
        s = got["state"]
        assert s["has_quote"] and s["returning"]["action"] == qt.return_action("contract")
        back = client.post("/api/quote/finish-return", headers=h).json()
        assert not back.get("bad"), back["result"]
        assert back["go"] == {"page": "orders", "params": {"order_id": ids["order"], "focus": "export",
                                                           "doc": "contract"}}
        assert back["result"].startswith("报价已就绪，回资源页出") and back["result"].endswith("的合同。")
        assert back["state"]["returning"] is None


def test_price_books_read_write_and_admin_gates():
    from bll.pricing import books

    _seed()
    app = _app()
    client, h = _client(app)
    admin, ha = _client(app, "czadm")
    with client, admin:
        meta = client.get("/api/prices/meta").json()
        assert meta["item_columns"] == list(books.ITEM_COLUMNS) and meta["can_admin"] is False
        got = client.get("/api/prices/books").json()
        assert [b["label"] for b in got["books"]] == ["标准价目表（通用）"] and got["book_id"] == 1
        assert got["items"][0]["cells"][1] == "6厚钢化" and got["rules"][0]["cells"][4] == "异形"
        bad = client.post("/api/prices/items", json={"book_id": 1, "unit_price": 10}, headers=h).json()
        assert bad["bad"] and bad["result"] == "配置与配置正则至少填一个。"
        ok = client.post("/api/prices/items", json={"book_id": 1, "product_config": "8厚钢化", "unit_price": 160},
                         headers=h).json()
        assert ok["result"] == "已添加一条基价。" and len(ok["items"]) == 2
        rule = client.post("/api/prices/rules", json={"book_id": 1, "name": "打孔", "kind": "per_hole",
                                                      "amount": 5, "trigger": "孔"}, headers=h).json()
        assert rule["result"] == "已添加规则「打孔」。"
        nb = client.post("/api/prices/new-book", headers=h).json()
        assert nb["result"] == "已新建一张通用价目表。" and nb["book_id"] == 2
        cost = client.post("/api/prices/seed", json={"kind": "cost"}, headers=h).json()
        assert cost["bad"] and cost["result"] == books.COST_ADMIN_ONLY
        denied = client.post("/api/prices/delete", json={"table": "price_items", "ids": [1], "book_id": 1},
                             headers=h).json()
        assert len(denied["items"]) == 2, "删价目行只给管理员"
        done = admin.post("/api/prices/delete", json={"table": "price_items", "ids": [1], "book_id": 1},
                          headers=ha).json()
        assert len(done["items"]) == 1


def test_the_desktop_workbench_and_the_web_share_one_session():
    from activity import quote_workbench
    from bll.quote.session import VIEW, QuoteSession

    assert quote_workbench.VIEW == VIEW == "sales"
    assert "QuoteSession" in Path(quote_workbench.__file__).read_text(encoding="utf-8")
    assert QuoteSession().is_saved() is False
