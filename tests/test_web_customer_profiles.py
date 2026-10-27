# -*- coding: utf-8 -*-
"""网页版「客户资料」那扇窗与「导入客户资料表」（2026-10-26 网页版第 2 期），照电脑版资源页与 `ui/widgets/customer_dialog.py`。

钉的是：窗上的名字、只读那几行、几句结果与电脑版同一份（`bll/widgets/customer_profile_text.py`）；打开时先认标准名、再认简称别名，
认不出就是新建；名字空着不开；存之前查名字与每一格的校验（过不了不存、窗不关）；改已有的那一家只写打开之后改过的格子
（别处这期间改过的、这扇窗里没动的不盖回去）；一格没改说「没有要改的内容。」；改数据的请求要带会话校验；
导入客户资料表照电脑版那条路（`importer.import_paths`）在后台任务里跑、建档 / 只补空格、暂存那一份没上云就留着打记号。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from bll.widgets import customer_profile_text as cpt  # noqa: E402
from web.server import staging, testing  # noqa: E402

HTTPS = "https://testserver"
OWNER = "jxqc|czzs"


def _logged_in(app, username="czzs"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, "pw")
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"], "X-Requested-With": "brain-web"}


def _wait_job(app, job_id, owner=OWNER, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app.state.brain.jobs.get(job_id, owner)
        if job is not None and job.state in ("done", "error", "stopped"):
            return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


def _seed_customer(name="山东冠鲁玻璃", source="manual", **fields) -> int:
    from bll.store import db
    from bll.store.customers import create_customer

    conn = db.connect()
    try:
        cid, _said = create_customer(conn, name, fields, source=source)
        conn.execute("UPDATE customers SET aliases_json = ? WHERE id = ?", ('["冠鲁"]', cid))
        conn.commit()
    finally:
        conn.close()
    return cid


def _row(cid: int) -> dict:
    from bll.store import db

    conn = db.connect()
    try:
        return dict(conn.execute("SELECT * FROM customers WHERE id = ?", (cid,)).fetchone())
    finally:
        conn.close()


def test_meta_carries_the_desktop_dialog_wording():
    from bll.store.customers import EDITABLE_FIELDS

    app, _ = testing.make_app()
    client, _h = _logged_in(app)
    with client:
        got = client.get("/api/customer_profiles/meta").json()
    assert got["title_edit"] == "客户资料" and got["title_new"] == "新建客户" and got["name_label"] == "客户名称"
    assert got["save"] == "保存" and got["cancel"] == "取消" and got["missing"] == "未提供"
    assert [(f["key"], f["label"]) for f in got["fields"]] == list(EDITABLE_FIELDS)
    assert [f["key"] for f in got["fields"] if f["multiline"]] == ["note"]
    assert got["said"]["no_current"] == "没有当前客户，客户资料没打开。"
    assert got["said"]["unchanged"] == "没有改动客户资料。"
    assert got["import"]["menu"] == "导入客户资料表" and got["import"]["suffix"] == ".xlsx"


def test_open_knows_the_name_or_an_alias_and_otherwise_starts_a_new_one():
    cid = _seed_customer(contact="王总", source="lkd_xlsx")
    app, _ = testing.make_app()
    client, _h = _logged_in(app)
    with client:
        by_name = client.get("/api/customer_profiles/open", params={"name": "山东冠鲁玻璃"}).json()
        by_alias = client.get("/api/customer_profiles/open", params={"name": "冠鲁"}).json()
        new = client.get("/api/customer_profiles/open", params={"name": "  新客户乙 "}).json()
        empty = client.get("/api/customer_profiles/open", params={"name": "  "}).json()
        by_id = client.get(f"/api/customer_profiles/{cid}").json()
        missing = client.get("/api/customer_profiles/99999")
    p = by_name["profile"]
    assert p["id"] == cid and not p["is_new"] and p["title"] == cpt.TITLE_EDIT and p["name"] == "山东冠鲁玻璃"
    assert p["values"]["contact"] == "王总" and p["values"]["phone"] == ""
    ro = {r["key"]: (r["label"], r["value"]) for r in p["readonly"]}
    assert ro["source"] == ("资料来源", "ERP 客户资料"), "来源翻成中文（同电脑版）"
    assert ro["customer_no"] == ("ERP 客户编号", "未提供"), "缺值如实说"
    assert by_alias["profile"]["id"] == cid and by_alias["profile"]["name"] == "山东冠鲁玻璃"
    assert new["profile"]["is_new"] and new["profile"]["id"] is None and new["profile"]["name"] == "新客户乙"
    assert new["profile"]["title"] == cpt.TITLE_NEW and new["profile"]["readonly"] == []
    assert empty == {"opened": False, "text": cpt.NO_CURRENT}
    assert by_id["profile"]["id"] == cid
    assert missing.status_code == 404


def test_save_checks_first_and_writes_only_what_changed():
    cid = _seed_customer(contact="王总", mobile="13800000000")
    app, _ = testing.make_app()
    client, h = _logged_in(app)
    with client:
        opened = client.get("/api/customer_profiles/open", params={"name": "山东冠鲁玻璃"}).json()["profile"]
        original = dict(opened["values"])
        # 打开之后别处把手机改了（这扇窗里没动手机）
        from bll.store import db

        conn = db.connect()
        conn.execute("UPDATE customers SET mobile = ? WHERE id = ?", ("13900000000", cid))
        conn.commit()
        conn.close()
        values = dict(original, contact="  李总 ", address="廊坊")
        bad = client.post("/api/customer_profiles/save", json={
            "name": opened["name"], "values": dict(values, phone="汉字"), "customer_id": cid, "original": original},
            headers=h).json()
        assert bad["outcome"] == "invalid" and "只能是数字" in bad["text"]
        saved = client.post("/api/customer_profiles/save", json={
            "name": opened["name"], "values": values, "customer_id": cid, "original": original}, headers=h).json()
        assert saved == {"outcome": "saved", "text": "已更新客户「山东冠鲁玻璃」的联系人、地址。"}
        row = _row(cid)
        assert row["contact"] == "李总" and row["address"] == "廊坊"
        assert row["mobile"] == "13900000000", "这扇窗里没动的格子不盖回去（比的是打开时的样子）"
        again = client.post("/api/customer_profiles/save", json={
            "name": opened["name"], "values": original, "customer_id": cid, "original": original}, headers=h).json()
        assert again["text"] == "没有要改的内容。"


def test_save_new_needs_a_name_and_creates_it():
    app, _ = testing.make_app()
    client, h = _logged_in(app)
    with client:
        no_name = client.post("/api/customer_profiles/save", json={"name": "  ", "values": {}}, headers=h).json()
        assert no_name == {"outcome": "invalid", "text": cpt.NAME_EMPTY}
        made = client.post("/api/customer_profiles/save",
                           json={"name": "新客户  乙", "values": {"address": "廊坊", "bogus": "x"}}, headers=h).json()
        assert made == {"outcome": "saved", "text": "已新建客户「新客户 乙」。"}
        listed = client.get("/api/customer_profiles", params={"q": "新客户"}).json()["rows"]
    assert [r["name"] for r in listed] == ["新客户 乙"] and listed[0]["address"] == "廊坊"


def test_writes_need_the_csrf_header():
    app, _ = testing.make_app()
    client, _h = _logged_in(app)
    with client:
        resp = client.post("/api/customer_profiles/save", json={"name": "甲", "values": {}},
                           headers={"X-Requested-With": "brain-web"})
        assert resp.status_code == 403
        assert client.post("/api/customer_profiles/import_xlsx", json={"tokens": []},
                           headers={"X-Requested-With": "brain-web"}).status_code == 403


def _workbook(path: Path) -> Path:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "客户资料"
    ws.append(["客户资料"])
    ws.append(["说明"])
    ws.append([])
    ws.append(["客户编号", "客户名称", "客户简称", "联系人", "手机", "地址"])
    ws.append(["01862", "山东冠鲁玻璃", "冠鲁", "张经理", "13800000000", "淄博"])
    ws.append(["02001", "米兰之窗", "", "", "1", "北京"])
    wb.save(str(path))
    return path


def test_import_customer_workbook_runs_the_desktop_path_and_keeps_edited_values(tmp_path):
    cid = _seed_customer(contact="王总")          # 人改过的联系人：导表不覆盖
    app, _ = testing.make_app()
    client, h = _logged_in(app)
    with client:
        src = _workbook(tmp_path / "客户资料.xlsx")
        up = client.post("/api/uploads", params={"name": "客户资料.xlsx"}, content=src.read_bytes(), headers=h).json()
        started = client.post("/api/customer_profiles/import_xlsx", json={"tokens": [up["token"]]}, headers=h)
        assert started.status_code == 200, started.text
        job = _wait_job(app, started.json()["job"])
    assert job.state == "done", job.error
    text = job.result["text"]
    assert "新建档 1 个" in text and "补上 ERP 编号 1 个" in text and "已有档案里你改过的值一律没动" in text
    events = [e for e in job.events if e["event"] == "progress"]
    assert events and events[-1]["data"]["verb"] == cpt.IMPORTING and events[-1]["data"]["total"] > 0
    row = _row(cid)
    assert row["contact"] == "王总" and row["customer_no"] == "01862" and row["mobile"] == "13800000000"
    # 沙箱没配云存储：暂存那一份是唯一的一份（那一行的 src_path 指着它），留着、打「用过」的记号
    from bll.config import data_path
    from bll.context import USERS_DIR, user_slug

    staged = list(Path(data_path(*USERS_DIR, user_slug("jxqc", "czzs"))).glob("staged/*/客户资料.xlsx"))
    assert len(staged) == 1 and (staged[0].parent / staging.USED_MARK).exists()


def test_import_refuses_unknown_tokens_and_orders_it_cannot_see(tmp_path):
    from bll.store import db

    app, _ = testing.make_app(testing.FakeGlassAuth(users={
        "czzs": testing.FakeUser("pw", name="张三", limits=("orders.confirmed_only",))}))
    conn = db.connect()
    oid = conn.execute("INSERT INTO orders(order_no, customer, status) VALUES(?,?,?)",
                       ("JX260801001", "别家", "collecting")).lastrowid
    conn.commit()
    conn.close()
    client, h = _logged_in(app)
    with client:
        nothing = client.post("/api/customer_profiles/import_xlsx", json={"tokens": ["0" * 24]}, headers=h)
        assert nothing.status_code == 400 and nothing.json()["detail"] == staging.NO_FILE
        src = _workbook(tmp_path / "客户资料.xlsx")
        up = client.post("/api/uploads", params={"name": "客户资料.xlsx"}, content=src.read_bytes(), headers=h).json()
        hidden = client.post("/api/customer_profiles/import_xlsx",
                             json={"tokens": [up["token"]], "order_id": oid}, headers=h)
    assert hidden.status_code == 404
