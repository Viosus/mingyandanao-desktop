# -*- coding: utf-8 -*-
"""网页版核对页、报价页、设置「价目表」对齐电脑版（2026-11-05 网页版对齐）服务端那一半。

钉的是：
- 核对页「核对项」那一扇的搜索比的那一串（每一行的 `hay`）是电脑版 `bll/check/focus.fold` 折出来的——「BL 501」找得到
  「BL501」，全角半角、大小写不算不一样（电脑版 `check_items_dialog._filter_rows` 同一份）；折之前先把服务器上的路径换成原名；
- 设置「价目表」加价规则那几行带 `name`（右键「问 AI」的问句里认它，同电脑版那一行的行缓存）；
- 报价文件、价目行、加价规则三张表右键「问 AI」的问句：叫法照电脑版那三张表的 install_row_menu label，
  拼法是电脑版同一份 `chat_text.default_question`。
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

A_CSV = "玻璃编号,宽,高,数量\nBL501,1000,2000,2\nBL-2,1500,2000,1\n"
B_CSV = "玻璃编号,宽,高,数量\nBL501,1000,2000,2\nBL-2,1510,2000,1\n"


def _logged_in(app, username="czzs"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, "pw")
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def _wait_job(app, job_id, owner="jxqc|czzs", timeout=20.0):
    deadline = time.time() + timeout
    jobs = app.state.brain.jobs
    while time.time() < deadline:
        job = jobs.get(job_id, owner)
        if job is not None and job.state in ("done", "error", "stopped"):
            return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


def _upload(client, h, name, data):
    got = client.post("/api/uploads", params={"name": name}, content=data, headers=h)
    assert got.status_code == 200, got.text
    return got.json()["token"]


# ── 核对项的搜索 ─────────────────────────────────────────────────────────


def test_catalog_rows_carry_the_desktop_fold_for_searching():
    from bll.check.focus import CatalogRow, FileCatalog, fold
    from web.server.routers.check import _catalog_json

    fc = FileCatalog(path="x", kind="pieces", key_header="编号", show=["编号", "配置"],
                     rows=[CatalogRow(key="BL501", cells={"编号": "ＢＬ５０１", "配置": "6mm 钢化"}),
                           CatalogRow(key="BL-2", cells={"编号": "BL-2", "配置": "D:/srv/data/甲.xls"})])
    out = _catalog_json(fc, [("D:/srv/data/甲.xls", "甲.xls")])
    rows = out["rows"]
    assert rows[0]["hay"] == fold("ＢＬ５０１") + fold("6mm 钢化") == "bl5016mm钢化"
    # 「BL 501」「bl501」「ＢＬ　５０１」都找得到那一行，另一行找不到（同电脑版 _filter_rows：want in hay）
    for needle in ("BL 501", "bl501", "ＢＬ　５０１", "6MM钢"):
        assert fold(needle) in rows[0]["hay"], needle
        assert fold(needle) not in rows[1]["hay"], needle
    # 折之前先换掉服务器上的路径（折过的字后面的 `_plain` 认不出来）
    assert rows[1]["cells"][1] == "甲.xls" and "srv" not in rows[1]["hay"]


def test_box_run_catalogs_hand_over_the_folded_rows():
    from bll.check.focus import fold

    app, _fake = testing.make_app()
    client, h = _logged_in(app)
    with client:
        a = _upload(client, h, "甲.csv", ("﻿" + A_CSV).encode("utf-8"))
        b = _upload(client, h, "乙.csv", ("﻿" + B_CSV).encode("utf-8"))
        got = client.post("/api/check/run", json={"boxes": [{"sources": [{"src": f"staged-{a}"}]},
                                                             {"sources": [{"src": f"staged-{b}"}]}]}, headers=h).json()
        job = _wait_job(app, got["job_id"])
    assert job.state == "done", job.error
    cat = job.result["catalogs"][f"staged-{b}"]
    by_key = {r["key"]: r for r in cat["rows"]}
    assert set(by_key) == {"BL501", "BL-2"}
    for r in cat["rows"]:
        assert r["hay"] == "".join(fold(c) for c in r["cells"])
    assert fold("BL 501") in by_key["BL501"]["hay"] and fold("BL 501") not in by_key["BL-2"]["hay"]


# ── 价目表与三张表的「问 AI」 ──────────────────────────────────────────


def _seed_prices() -> None:
    from bll.store import db

    conn = db.connect()
    conn.execute("INSERT INTO price_books(name, enabled) VALUES('标准价目表', 1)")
    conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(1, '6厚钢化', 128)")
    conn.execute(
        "INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json, enabled, seq)"
        " VALUES(1, '异形加价', 'percent_of_base', 15, ?, 1, 0)",
        (json.dumps({"remark_contains": ["异形"]}, ensure_ascii=False),))
    conn.commit()
    conn.close()


def _price_app():
    app, fake = testing.make_app()
    fake.users["czpro"] = testing.FakeUser("pw", name="王销售", membership="pro")
    return app


def test_price_rule_rows_carry_their_name_for_asking():
    _seed_prices()
    app = _price_app()
    client, _h = _logged_in(app, "czpro")
    with client:
        got = client.get("/api/prices/books").json()
    assert got["rules"][0]["name"] == "异形加价"
    assert "name" not in got["items"][0]       # 单价那一行没有能认的那一格（电脑版那一行的行缓存里也没有）


def test_quote_and_price_tables_ask_like_the_desktop_menus():
    """问句里叫那张表什么照电脑版：报价文件（quote_files.py）、约定单价 / 另加的费用（agreed_prices_panel.py，
    2026-12-06「基价与加价规则」重排成「约定价」，两张表跟着改了名）、加工费（price_books_panel.py）。"""
    from bll.pricing import agreed
    from bll.widgets.chat_text import default_question
    from web.server.routers import chat as chat_router

    for path, label in (("activity/quote_files.py", 'label="报价文件"'),
                        ("activity/agreed_prices_panel.py", '"price_item", "约定单价"'),
                        ("activity/agreed_prices_panel.py", '"price_rule", n["rules"]'),
                        ("activity/price_books_panel.py", 'label="加工费"')):
        assert label in (ROOT / path).read_text(encoding="utf-8"), (path, label)
    assert chat_router.ASK_TABLES["price_item"] == "约定单价"
    assert chat_router.ASK_TABLES["price_rule"] == agreed.NAMES["rules"] == "另加的费用"
    assert chat_router.ASK_TABLES["price_fee"] == "加工费"
    app = _price_app()
    client, h = _logged_in(app, "czpro")
    with client:
        quote = client.post("/api/chat/ask-text", json={"kind": "table", "table": "quote_doc",
                                                        "rows": [{"title": "冠鲁A地块报价"}]}, headers=h).json()
        items = client.post("/api/chat/ask-text", json={"kind": "table", "table": "price_item", "rows": [{}, {}]},
                            headers=h).json()
        rules = client.post("/api/chat/ask-text", json={"kind": "table", "table": "price_rule",
                                                        "rows": [{"name": "异形加价"}]}, headers=h).json()
        fee = client.post("/api/chat/ask-text", json={"kind": "table", "table": "price_fee",
                                                      "rows": [{"name": "中空 12A"}]}, headers=h).json()
    assert quote["text"] == default_question("报价文件", [{"title": "冠鲁A地块报价"}])
    assert items["text"] == default_question("约定单价", [{}, {}]) == "选中的这 2 条约定单价，帮我看看有没有问题？"
    assert rules["text"] == default_question("另加的费用", [{"name": "异形加价"}]) == \
        "关于另加的费用异形加价，帮我看看有没有问题？"
    assert fee["text"] == default_question("加工费", [{"name": "中空 12A"}])


# ── 前端那几处有没有接上（源码层面钉住，别让后来的改动悄悄拿掉） ──────────


def _src(rel: str) -> str:
    return (ROOT / "web" / "client" / "src" / rel).read_text(encoding="utf-8")


def test_client_pages_wire_the_desktop_table_behaviours():
    check = _src("pages/CheckPage.vue")
    # 报告：全选 / Ctrl+C / Shift 一段（useSelection）/ 复制「X」；刷新库里的结果之后框里有东西再比一遍；框里一行右键下载、拖出去下载
    for needle in ("useSelection", "copyCellEntry", "zh.name.selectAll", "addEventListener('copy', onCopy)",
                   "refreshLatest", "fileMenu(ev, i, s)", "setDownloadUrl", "foldText"):
        assert needle in check, needle
    quote = _src("pages/QuotePage.vue")
    for needle in ("table: 'quote_doc'", "onFilesKey", "addEventListener('copy', onCopy)", "onDiscardDrop",
                   "setDownloadUrl", "SPEC_ID", "spec.value = ''"):
        assert needle in quote, needle
    # 「丢掉」那两条不许插进 denied / 报价 / 报价文件那一串 v-if 中间（插进去拖着的时候报价那一段整个不见）
    tpl = quote[quote.index("<template>"):]
    head, tail = tpl.split('v-if="denied"', 1)
    between = tail.split('v-else-if="meta && section === \'quote\'"', 1)[0]
    assert "v-if=" not in between and 'v-if="moving"' in head
    prices = _src("components/AgreedPricesSection.vue")     # 约定价那一页（2026-12-06 从 PriceBooksSection 拆出来）
    for needle in ("'price_item'", "'price_rule'", "rowMenu('items'", "rowMenu('rules'"):
        assert needle in prices, needle
    fees = _src("components/PriceBooksSection.vue")         # 加工费那一页：问句里叫「加工费」
    for needle in ("'price_fee'", "rowMenu("):
        assert needle in fees, needle
    tree = _src("components/FormulaTree.vue")
    for needle in ("ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight", '@dblclick="activate(r)"'):
        assert needle in tree, needle
    state = _src("pages/checkState.ts")
    # 照电脑版 focus.fold：NFKC + 小写 + 去空白
    assert "normalize('NFKC')" in state and "toLowerCase()" in state and "\\s+" in state
