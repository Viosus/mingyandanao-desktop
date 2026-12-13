# -*- coding: utf-8 -*-
"""网页版「AI收件箱」页签：有冲突的那一行在下拉里挑（2026-12-12，判据同电脑版 `bll/inbox/view.cell_entries`）。

钉：交给浏览器的那一份带着下拉里列哪几项（几份资料各写的带出处、填空题末尾「其他…」）与几份资料各写的什么；
选了资料里的一种就记、这一行定了；「其他…」不写任何东西（浏览器自己弹补答那一扇），也不报「没有这一项」。
零联网、零真模型（conftest 的会话级兜底）。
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


def _seed() -> int:
    """一单：磨边有冲突（合同粗磨、料单精磨），业务员有冲突（两张任务单一张张三、一张李四）。"""
    from bll.store import db
    from tests.inbox_builders import add_contract, add_file, add_material, add_task_sheet

    conn = db.connect()
    try:
        oid = int(conn.execute("INSERT INTO orders(order_no, customer, project_name, order_date, status)"
                               " VALUES(?,?,?,?,?)", ("JX260910001", "山东冠鲁玻璃", "项目A", "2026-09-10",
                                                      "collecting")).lastrowid)
        conn.commit()
        cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
        add_contract(conn, oid, cf, requirements="1、粗磨四边")
        mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
        add_material(conn, oid, mf, [("6钢+12A+6钢", 1200, 2400)], notes=["精磨四边"])
        t1 = add_file(conn, oid, "任务单1.pdf", doc_kind="task_sheet")
        t2 = add_file(conn, oid, "任务单2.pdf", doc_kind="task_sheet")
        add_task_sheet(conn, oid, t1, salesman="张三", task_no="JX260910001.1")
        add_task_sheet(conn, oid, t2, salesman="李四", task_no="JX260910001.2")
    finally:
        conn.close()
    return oid


def _item(tab: dict, key: str) -> dict:
    for g in tab["groups"]:
        for it in g.get("items") or ():
            if it["key"] == key:
                return it
    raise AssertionError(f"页签上没有 {key}")


def test_conflict_rows_carry_the_entries_and_a_pick_settles_them():
    app, _fake = testing.make_app()
    oid = _seed()
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, "czzs", "pw")
    assert resp.status_code == 200, resp.text
    h = {"X-CSRF-Token": resp.json()["csrf"]}
    with client:
        tab = client.get(f"/api/inbox/{oid}", params={"fresh": 1}).json()
        edge, sales = _item(tab, "edge"), _item(tab, "salesman")
        assert [(o["value"], o["note"]) for o in edge["choice"]["options"]][:2] == [
            ("粗磨四边", "合同《合同.xls》 · 加工要求"), ("精磨四边", "料单《料单.xls》 · 表尾备注")]
        assert edge["choice"]["picked"] == ""
        assert [o["label"] for o in sales["choice"]["options"]] == ["张三", "李四", "其他…"]
        assert [s["value"] for s in sales["said"]] == ["张三", "李四"]
        other = client.post(f"/api/inbox/{oid}/choose", json={"key": "salesman", "option": sales["choice"]["other"]},
                            headers=h)
        assert other.status_code == 200 and other.json()["result"] == ""          # 什么都没写
        got = client.post(f"/api/inbox/{oid}/choose", json={"key": "salesman", "option": "李四"}, headers=h).json()
        assert got["result"] == "已记下「业务员姓名」：李四" and got["ok"]
        assert _item(got, "salesman")["status"] == "manual"
        picked = client.post(f"/api/inbox/{oid}/choose", json={"key": "edge", "option": "精磨四边"}, headers=h).json()
        row = _item(picked, "edge")
        assert row["status"] == "manual" and row["choice"]["picked"] == "精磨四边"
