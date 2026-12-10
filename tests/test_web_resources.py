# -*- coding: utf-8 -*-
"""网页版资源页只读浏览（2026-10-26 网页版第 1 期）：列订单文件夹、检索栏、进文件夹、当前范围、取文件。

数与字一律是电脑版同一份判据（customer_overview / card_text / folder_text），这里钉的是：路由交出去的就是那一份；
只看已确认的账号看不见别的单与那几份文件；没上云的文件照实说取不到、绝不去补传（那是写）。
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


def _seed() -> dict:
    """三单两家客户（A 标过信息收集完全）；四份文件：A 自己挂的（上了云）、只经 A 的任务单挂到 A 的、谁都不挂的、B 的。"""
    from bll.sources.store import upsert_customer
    from bll.store import db

    conn = db.connect()
    upsert_customer(conn, "山东冠鲁玻璃")
    ids: dict = {}
    for key, no, customer, project, od, status in (
            ("A", "JX260910001", "山东冠鲁玻璃", "歇甲庄", "2026-09-10", "complete"),
            ("B", "JX260805001", "别家", "项目二", "2026-08-05", "collecting"),
            ("C", "", "山东冠鲁玻璃", "", "2026-09-20", "collecting")):
        ids[key] = conn.execute(
            "INSERT INTO orders(order_no, customer, project_name, order_date, status) VALUES(?,?,?,?,?)",
            (no, customer, project, od, status)).lastrowid
    for key, name, order_key, kind, oss in (("f_own", "A自己的合同.pdf", "A", "contract", "erpf/blobs/aa"),
                                            ("f_sheet", "只经任务单挂的.pdf", None, "task_sheet", ""),
                                            ("f_loose", "散着的图.dxf", None, "drawing", ""),
                                            ("f_b", "B的料单.xls", "B", "material_list", "erpf/blobs/bb")):
        ids[key] = conn.execute(
            "INSERT INTO files(order_id, sha256, src_path, doc_kind, customer, oss_key) VALUES(?,?,?,?,?,?)",
            (ids[order_key] if order_key else None, key, f"D:/客户/{name}", kind,
             "山东冠鲁玻璃" if order_key != "B" else "别家", oss)).lastrowid
    conn.execute("INSERT INTO task_sheets(order_id, task_no, customer, project_name, salesman, quality_grade, file_id)"
                 " VALUES(?,?,?,?,?,?,?)", (ids["A"], "T1", "山东冠鲁玻璃", "歇甲庄", "王五", "A", ids["f_sheet"]))
    conn.commit()
    conn.close()
    return ids


def _client(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client


@pytest.fixture
def seeded():
    app, fake = testing.make_app()
    ids = _seed()
    return app, fake, ids


def test_orders_list_cards_and_rows_in_one_order(seeded):
    app, _fake, ids = seeded
    with _client(app) as client:
        got = client.get("/api/resources/orders").json()
    assert got["columns"][0] == "订单号"
    assert [r["id"] for r in got["rows"]] == [ids["C"], ids["A"], ids["B"]], "按下单日期新的在前（card_text.sort_orders）"
    folders = [c for c in got["cards"] if c["kind"] == "folder"]
    assert [c["key"] for c in folders] == [r["id"] for r in got["rows"]], "卡片与表格同一个顺序"
    assert any(c["kind"] == "header" for c in got["cards"]), "按月分组的组头"
    c_card = next(c for c in folders if c["key"] == ids["C"])
    assert c_card["title"] == "项目名：未提供" and c_card["title_missing"]
    assert got["rows"][0]["values"][0] == "未提供"
    assert [s["key"] for s in got["sorts"]] == ["order_date", "updated", "order_no", "inbox"], "按收件状态第 7 期接上"
    assert got["where"] == "库里" and got["current"] is None


def test_filter_bar_customer_exact_lock_and_bad_date(seeded):
    app, _fake, ids = seeded
    with _client(app) as client:
        mine = client.get("/api/resources/orders", params={"customer": "山东冠鲁玻璃"}).json()
        locked = client.get("/api/resources/orders", params={"order_no": "jx260910001"}).json()
        partial = client.get("/api/resources/orders", params={"order_no": "0805"}).json()
        bad = client.get("/api/resources/orders", params={"date_from": "9月1日"})
        choices = client.get("/api/resources/choices").json()
    assert {r["id"] for r in mine["rows"]} == {ids["A"], ids["C"]}
    assert mine["where"] == "「山东冠鲁玻璃」名下"
    assert len(locked["rows"]) == 3 and locked["current"]["id"] == ids["A"], "精确锁定一单时列表不缩成一行"
    assert locked["where"] == "订单号「JX260910001」名下"
    assert [r["id"] for r in partial["rows"]] == [ids["B"]] and partial["current"] is None
    assert bad.status_code == 400 and bad.json()["detail"] == "制单日期格式不对，不是 YYYY-MM-DD。"
    assert choices["salesmen"] == ["王五"] and choices["grades"] == ["A"]
    assert "JX260910001" in choices["order_numbers"]


def test_folder_lists_its_files_summary_log_and_final(seeded):
    app, _fake, ids = seeded
    with _client(app) as client:
        got = client.get(f"/api/resources/folder/{ids['A']}").json()
        gone = client.get("/api/resources/folder/99999")
    names = {f["file_name"] for f in got["files"]}
    assert names == {"A自己的合同.pdf", "只经任务单挂的.pdf"}, "五路并集：经任务单挂到这一单的也算"
    sheet = next(f for f in got["files"] if f["file_name"] == "只经任务单挂的.pdf")
    assert sheet["values"][4], "「所属订单」不写未归属（folder_text.shown_file）"
    assert got["summary_title"] == "当前单「JX260910001」的概况"
    assert got["summary"][0] == "订单号：JX260910001" and got["summary"][3] == "状态：信息收集完全"
    assert got["summary"][-2].startswith("任务单：1 张")
    assert got["files_note"] == "共 2 份"
    assert got["log_note"] == "订单号「JX260910001」名下没有变动记录"
    tabs = [t["key"] for t in got["tabs"]]
    assert tabs == ["files", "summary", "log", "inbox", "final", "outsource", "rebate"], "AI收件箱第 7 期接上；外协、返利明细 2026-12-07"
    assert got["final"] == []
    assert gone.status_code == 404 and "不在当前范围里" in gone.json()["detail"]


def test_scope_view_follows_the_filter_bar(seeded):
    app, _fake, _ids = seeded
    with _client(app) as client:
        got = client.get("/api/resources/scope", params={"customer": "山东冠鲁玻璃"}).json()
    assert got["summary"][0] == "范围：「山东冠鲁玻璃」名下"
    assert got["summary"][1] == "订单：2 个（其中 1 个已有任务单）"
    assert "B的料单.xls" not in {f["file_name"] for f in got["files"]}


def test_confirmed_only_account_sees_only_its_folders_and_files(seeded):
    app, fake, ids = seeded
    fake.users["czwds"] = testing.FakeUser("pw3", membership="pro", name="王", caps=None,
                                           limits=("orders.confirmed_only",))
    with _client(app, "czwds", "pw3") as client:
        rows = client.get("/api/resources/orders").json()["rows"]
        other = client.get(f"/api/resources/folder/{ids['B']}")
        hidden = client.get(f"/api/files/{ids['f_b']}/content")
    assert [r["id"] for r in rows] == [ids["A"]]
    assert other.status_code == 404
    assert hidden.status_code == 404 and "看不到的订单文件夹" in hidden.json()["detail"]


def test_file_content_reads_from_the_cloud_and_never_uploads(seeded, monkeypatch, tmp_path):
    from bll.store import blobs

    app, _fake, ids = seeded
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4 test")
    xls = tmp_path / "b.xls"
    xls.write_bytes(b"\xd0\xcf\x11\xe0")
    seen = []

    def fake_materialize(conn, row, **_kw):
        seen.append(int(row["id"]))
        return (str(pdf) if int(row["id"]) == ids["f_own"] else str(xls)), ""

    monkeypatch.setattr(blobs, "materialize", fake_materialize)
    monkeypatch.setattr(blobs, "upload_file", lambda *a, **k: pytest.fail("读文件不许补传"))
    with _client(app) as client:
        inline = client.get(f"/api/files/{ids['f_own']}/content", params={"inline": 1})
        as_file = client.get(f"/api/files/{ids['f_b']}/content", params={"inline": 1})
        local_only = client.get(f"/api/files/{ids['f_loose']}/content")
        missing = client.get("/api/files/99999/content")
    assert inline.status_code == 200 and inline.content == b"%PDF-1.4 test"
    assert inline.headers["content-disposition"].startswith("inline;")
    assert "filename*=UTF-8''A%E8%87%AA" in inline.headers["content-disposition"]
    assert inline.headers["x-content-type-options"] == "nosniff"
    assert as_file.headers["content-disposition"].startswith("attachment;"), "xls 不内联"
    assert local_only.status_code == 404 and local_only.json()["detail"] == "这份文件还没上云，网页上取不到。"
    assert missing.status_code == 404
    assert seen == [ids["f_own"], ids["f_b"]], "没上云的那份连 materialize 都不调"


def test_narrow_plan_and_header_lines(seeded):
    app, _fake, ids = seeded
    with _client(app) as client:
        one = client.get(f"/api/resources/narrow/{ids['A']}").json()
        no_number = client.get(f"/api/resources/narrow/{ids['C']}").json()
        by_customer = client.get(f"/api/resources/narrow/{ids['B']}", params={"by_customer": 1}).json()
        locked = client.get("/api/resources/orders", params={"order_no": "JX260910001"}).json()
        folder = client.get(f"/api/resources/folder/{ids['C']}").json()
    assert one == {"customer": None, "order_no": "JX260910001", "result": "已只看订单号「JX260910001」的内容。"}
    assert no_number["customer"] == "山东冠鲁玻璃" and no_number["order_no"] == ""
    assert by_customer["customer"] == "别家" and by_customer["result"] == "已只看客户「别家」的内容。"
    assert locked["stats"].endswith("　｜　当前单：JX260910001")
    assert folder["meta"] == "山东冠鲁玻璃 · 订单号：未提供 · 信息收集中"
    assert folder["current_name"] == "山东冠鲁玻璃（订单号未提供）"
