# -*- coding: utf-8 -*-
"""网页版资源页跟上电脑版的那几样（2026-11-05 网页版对齐）：

- 换了排法 / 看法、出了文件夹、进了文件夹之后结果行那一句，网格正中那一句（筛空了），都是电脑版
  `bll/widgets/folder_text` 那一份（电脑版 `orders_activity` 转调同一份）；
- 文件那一格的悬停是云端状态（`exports_flow.history_cloud`，电脑版资源页与交付页同一句）；
- 连不上库：503、detail 是原因本身（首页与资源页拼成「列不出订单：打不开数据库——原因」），不交一张「0 个」的空列表；
- 岗位用不了收件箱：没有「按收件状态」、没有「收件状态」那一格的选项、卡片上没有状态片；
- 只看标过「信息收集完全」的账号：「新建订单」灰着（`can_new`），闸门照旧在 `order_ops.create_order`。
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

from tests.test_web_resources import _client, _seed, seeded  # noqa: E402,F401
from web.server import testing  # noqa: E402

HTTPS = "https://testserver"


def test_folder_text_sentences_are_the_desktop_ones():
    from bll.widgets import folder_text as ft

    assert ft.BACK_TO_LIST == "已回到资源列表"
    assert ft.view_switched("cards") == "已切换成大图标" and ft.view_switched("rows") == "已切换成详细信息"
    assert ft.sort_changed("order_no") == "已改成按订单号"
    assert ft.sort_changed("nope") == ""
    assert ft.grid_empty_text("") == ""
    assert ft.grid_empty_text("按 客户 筛选") == "按现在的筛选列出来 0 个订单文件夹（按 客户 筛选）。"
    assert ft.grid_empty_text("按 客户 筛选", "连不上") == "列不出订单：打不开数据库——连不上"
    assert ft.orders_unavailable("连不上") == "列不出订单：打不开数据库——连不上"


def test_orders_carry_the_result_sentences_and_the_empty_text(seeded):
    from bll.widgets import folder_text as ft

    app, _fake, _ids = seeded
    with _client(app) as client:
        got = client.get("/api/resources/orders").json()
        empty = client.get("/api/resources/orders", params={"project_name": "没有这个项目"}).json()
    assert got["sort_said"] == {k: ft.sort_changed(k) + "。" for k, _l in ft.SORT_CHOICES}
    assert got["views_said"] == {"cards": "已切换成大图标。", "rows": "已切换成详细信息。"}
    assert got["back_said"] == "已回到资源列表。"
    assert got["empty_text"] == "", "有卡片时网格正中不写字"
    assert got["can_new"] is True
    assert empty["rows"] == []
    assert empty["empty_text"] == ft.grid_empty_text(empty["filter_note"])
    assert empty["empty_text"].startswith("按现在的筛选列出来 0 个订单文件夹（")


def test_folder_says_opened_and_file_rows_carry_the_cloud_tip(seeded):
    from bll.store.order_ops import order_said
    from bll.widgets import folder_text as ft

    app, _fake, ids = seeded
    with _client(app) as client:
        a = client.get(f"/api/resources/folder/{ids['A']}").json()
        c = client.get(f"/api/resources/folder/{ids['C']}").json()
        scope = client.get("/api/resources/scope").json()
    assert a["opened"] == ft.folder_opened("JX260910001", "", 2) + "。" == "已打开订单号「JX260910001」的文件夹，2 份文件。"
    assert c["opened"] == ft.folder_opened("", order_said({"customer": "山东冠鲁玻璃"}), 0) + "。"
    tips = {f["file_name"]: f["tips"] for f in a["files"]}
    assert tips["A自己的合同.pdf"] == ["云端：erpf/blobs/aa"]
    assert tips["只经任务单挂的.pdf"] == ["还没上云"]
    assert all(len(f["tips"]) == 1 for f in scope["files"]), "当前范围那张表同一份"


def test_orders_say_why_when_the_database_is_down(seeded, monkeypatch):
    from bll.store import db
    from bll.store.dbapi import DbUnavailable

    app, _fake, _ids = seeded
    with _client(app) as client:
        def down(*_a, **_k):
            raise DbUnavailable("公司数据库连不上")

        monkeypatch.setattr(db, "connect", down)
        r = client.get("/api/resources/orders")
    assert r.status_code == 503, "列不出不等于没有：不交一张空列表"
    assert r.json()["detail"] == "公司数据库连不上"


def test_a_role_without_the_inbox_sees_no_inbox_sort_filter_or_chips(seeded):
    app, fake, _ids = seeded
    fake.roles[6] = {"name": "无收件箱", "features": ["orders", "orders.import", "home", "home.folders"], "builtin": False}
    fake.users["czdr"] = testing.FakeUser("pw", name="无收件箱", role=6)
    with _client(app, "czdr") as client:
        got = client.get("/api/resources/orders", params={"sort": "inbox", "inbox": "customer"}).json()
    assert [s["key"] for s in got["sorts"]] == ["order_date", "updated", "order_no"]
    assert "inbox" not in got["sort_said"]
    assert got["sort"] == "order_date", "这个岗位没有的排法退回缺省"
    assert got["inbox_groups"] == [] and got["inbox"] == ""
    assert not any(c.get("status") for c in got["cards"]), "不摆状态片"
    assert all(r["tip"] == "" for r in got["rows"])


def test_confirmed_only_account_gets_new_order_greyed():
    app, fake = testing.make_app()
    fake.users["czwds"] = testing.FakeUser("pw", limits=("orders.confirmed_only",))
    _seed()
    client = TestClient(app, base_url=HTTPS)
    assert testing.login(client, "czwds", "pw").status_code == 200
    with client:
        got = client.get("/api/resources/orders").json()
    assert got["can_new"] is False
