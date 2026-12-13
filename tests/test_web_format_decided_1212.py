# -*- coding: utf-8 -*-
"""网页版整理页：审单里人定的那一段（2026-12-12，同电脑版 `test_handoff_decided_1212`）。

- `/format/carry` 交回放进框的那一段（不含人定的几项）、工艺审核那一句，外加「审单详情里人定的：磨边」那一句（数据）；
- 「确认转换」时服务端照 `order_id` 现算人定的那一段，接在临时信息最后交给填表那一步；首页交接那一趟（`ignore_notes`）不接。
零联网零真模型（填单据那一步打桩）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from tests.test_web_format import _add, _logged_in, _upload, _wait_job, _wait_queue, app  # noqa: E402,F401


def _seed_decided() -> int:
    from bll.inbox import answers, service
    from bll.store import db
    from tests.inbox_builders import add_contract, add_file, add_material, item

    conn = db.connect()
    try:
        oid = int(conn.execute("INSERT INTO orders(order_no, customer, status, project_name) VALUES(?,?,?,?)",
                               ("JX261212001", "冠鲁", "complete", "")).lastrowid)
        conn.commit()
        cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
        add_contract(conn, oid, cf, customer="山东冠鲁玻璃有限公司", requirements="1、粗磨四边\n2、包装：铁架裸片")
        mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
        add_material(conn, oid, mf, [("6钢+12A+6钢", 1200, 2400)], notes=["精磨四边"])
        shown = service.evaluate(conn, oid, model_evidence=[], plant={})
        answers.fill(conn, oid, "edge", "精磨四边", seen=item(shown, "edge").heard)
    finally:
        conn.close()
    return oid


def test_carry_names_the_decided_items_and_keeps_them_out_of_the_box(app):
    from bll.inbox import handoff

    oid = _seed_decided()
    client, h = _logged_in(app)
    with client:
        started = client.post("/api/format/carry", json={"order_id": oid}, headers=h).json()
        job = _wait_job(app, started["job_id"])
    assert job.state == "done", job.error
    got = job.result
    assert got["decided"] == "审单详情里人定的：磨边"
    assert got["block"].startswith(handoff.HEAD) and "磨边" not in got["block"]
    assert handoff.DECIDED_HEAD not in got["block"]


def test_convert_appends_the_decided_block_after_the_notes(app, monkeypatch, tmp_path):
    from bll.formats import any_export, convert_jobs
    from bll.formats.any_export import DocPlan
    from bll.inbox import handoff

    oid = _seed_decided()
    seen: list = []
    plan = DocPlan(kind="layout", layout_key="contract", title="加工承揽合同", ok=True, asks=[])

    def fake_plan(*a, **k):
        seen.append(k.get("notes"))
        return plan, ""

    monkeypatch.setattr(convert_jobs, "plan_docs", fake_plan)

    def fake_render(p, *, conn=None, filled=None):
        out = tmp_path / "合同.xlsx"
        out.write_bytes(b"PK")
        return str(out), "已出合同。"

    monkeypatch.setattr(any_export, "render_plan", fake_render)
    client, h = _logged_in(app)
    with client:
        src = f"staged-{_upload(client, h, '下单资料.txt', '加工要求：粗磨四边'.encode('utf-8'))}"
        _add(client, h, app, [src])
        body = {"sources": [{"src": src}], "target": "xlsx", "option": "contract", "order_id": oid,
                "notes": "交期 12 月 20 日"}
        out = client.post("/api/format/convert", json=body, headers=h).json()
        _wait_queue(client, out["queued"])
        out2 = client.post("/api/format/convert", json={**body, "ignore_notes": True}, headers=h).json()
        _wait_queue(client, out2["queued"])
    assert seen[0] == ("交期 12 月 20 日\n" + handoff.DECIDED_HEAD
                       + "\n磨边：精磨四边（文件上另写着：粗磨四边）")
    assert not seen[1], "首页交接那一趟：临时信息与人定的那一段都不用"
