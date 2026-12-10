# -*- coding: utf-8 -*-
"""网页版整理页对齐电脑版（2026-11-05）：服务端那一半。

钉的是：
- 队里「拿掉」：不在转的都拿得掉（转完了 / 没转成的也行，同电脑版 `format_activity._drop_job`），在转的那一条拿不掉；
  人按过「停止」之后队里那一条报 `stopping`（键上写「正在停…」、灰着，同电脑版 `_stop_job`）；
- 「当版式的空白表」那个框勾了哪一张工作表，交给这一次转换的 `sheet_pick.only`（同电脑版 `_sheet_picks` 把那个框并进去）；
  勾的不是这份工作簿里的表不算；
- 对照窗：表只摆了前几行时交「前 N 行 / 共 M 行」（`compare_view.cut_note`，电脑版对照窗同一句）；
- 拖进框的文件夹：哪几份算单据照电脑版摊平文件夹那一套口径挑（`scanner.scan_uploaded`），不收的从暂存里删掉，那一句是 `folder_note`。
零联网零真模型（填单据那一步打桩）。
"""

from __future__ import annotations

import io
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from tests.test_web_format import (  # noqa: E402,F401
    _add,
    _logged_in,
    _pdf_bytes,
    _upload,
    _wait_queue,
    app,
)


def _job_of(client, seq):
    return next((j for j in client.get("/api/format/queue").json()["jobs"] if j["seq"] == seq), None)


def test_done_and_failed_jobs_can_be_dropped_but_the_running_one_cannot(app, monkeypatch):
    from bll.formats import any_export

    client, h = _logged_in(app)
    with client:
        src = f"staged-{_upload(client, h, '说明.txt', '交期 9 月 30 日'.encode('utf-8'))}"
        _add(client, h, app, [src])
        body = {"sources": [{"src": src}], "target": "text", "option": ""}
        done = client.post("/api/format/convert", json=body, headers=h).json()
        q, job = _wait_queue(client, done["queued"])
        assert job["state"] == "done" and job["can_drop"] and not job["stopping"]
        pid = q["products"][0]["id"]
        client.post(f"/api/format/queue/{job['seq']}/drop", headers=h)
        after = client.get("/api/format/queue").json()
        assert _job_of(client, job["seq"]) is None
        # 转出来的文件照旧留在「转出来的文件」里
        assert [p["id"] for p in after["products"]] == [pid]

        monkeypatch.setattr(any_export, "export_text_file", lambda *a, **k: ("", "没转成。"))
        failed = client.post("/api/format/convert", json=body, headers=h).json()
        _q, fjob = _wait_queue(client, failed["queued"])
        assert fjob["state"] == "failed" and fjob["can_drop"]
        client.post(f"/api/format/queue/{fjob['seq']}/drop", headers=h)
        assert _job_of(client, fjob["seq"]) is None


def test_the_running_job_reports_stopping_and_cannot_be_dropped(app, monkeypatch):
    from bll.formats import any_export

    gate = threading.Event()
    entered = threading.Event()

    def slow(src, *a, **k):
        entered.set()
        gate.wait(10)
        return "", "已停下来了。"

    monkeypatch.setattr(any_export, "export_text_file", slow)
    client, h = _logged_in(app)
    try:
        with client:
            src = f"staged-{_upload(client, h, '说明.txt', b'x')}"
            _add(client, h, app, [src])
            out = client.post("/api/format/convert", json={"sources": [{"src": src}], "target": "text", "option": ""},
                              headers=h).json()
            assert entered.wait(10)
            job = _job_of(client, out["queued"])
            assert job["state"] == "running" and not job["can_drop"] and not job["stopping"]
            client.post(f"/api/format/queue/{job['seq']}/drop", headers=h)
            assert _job_of(client, job["seq"]) is not None          # 在转的那一条拿不掉
            said = client.post(f"/api/format/queue/{job['seq']}/stop", headers=h).json()["said"]
            from bll.widgets import format_text as ft

            assert said == ft.STOPPING
            assert _job_of(client, job["seq"])["stopping"] is True
            meta = client.get("/api/format/meta").json()
            assert meta["names"]["stopping"] == ft.STOPPING_BUTTON == "正在停…"
            gate.set()
            _q, last = _wait_queue(client, job["seq"])
            assert last["state"] == "stopped" and not last["stopping"] and last["can_drop"]
    finally:
        gate.set()


def _template_xlsx() -> bytes:
    import openpyxl

    wb = openpyxl.Workbook()
    a = wb.active
    a.title = "甲"
    a["A1"] = "送货单"
    a["A2"] = "客户"
    b = wb.create_sheet("乙")
    b["A1"] = "对账单"
    b["A2"] = "客户名称"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_template_box_sheet_pick_reaches_the_plan(app, monkeypatch):
    from bll.formats import convert_jobs, planner
    from web.server import format_work

    seen: dict = {}
    monkeypatch.setattr(convert_jobs, "plan_docs", lambda *a, **k: (seen.update(k) or (None, "没填出这份单据。")))
    client, h = _logged_in(app)
    with client:
        src = f"staged-{_upload(client, h, '下单资料.txt', '需方 冠鲁'.encode('utf-8'))}"
        _add(client, h, app, [src])
        tpl = f"staged-{_upload(client, h, '空白表.xlsx', _template_xlsx())}"
        got = _add(client, h, app, [tpl], template=True)
        assert got["template_ok"], got
        assert got["entries"][0]["sheets"] == ["甲", "乙"]
        sess = format_work.session_of(app.state.brain, type("U", (), {"key": "jxqc|czzs"})())
        tpl_path = sess.template.path
        body = {"sources": [{"src": src}], "target": "xlsx", "option": planner.CUSTOM_LAYOUT, "template": tpl}
        st = client.post("/api/format/sync", json=body, headers=h).json()
        assert st["template"], st
        out = client.post("/api/format/convert", json={**body, "template_sheets": ["乙", "没有这一张"]},
                          headers=h).json()
        assert "queued" in out, out
        _wait_queue(client, out["queued"])
        assert seen["template"] == tpl_path
        assert seen["sheets"].get(tpl_path) == ["乙"]

        seen.clear()
        out = client.post("/api/format/convert", json={**body, "template_sheets": None}, headers=h).json()
        _wait_queue(client, out["queued"])
    assert tpl_path not in (seen.get("sheets") or {})


def test_compare_side_says_when_a_table_is_cut(app, monkeypatch):
    import openpyxl

    from bll.formats import compare_view

    assert compare_view.cut_note(3, 10) == "前 3 行 / 共 10 行"
    assert compare_view.cut_note(5, 5) == ""
    monkeypatch.setattr(compare_view, "MAX_ROWS", 3)
    wb = openpyxl.Workbook()
    for i in range(10):
        wb.active.append([f"BL-{i}", 1000 + i])
    buf = io.BytesIO()
    wb.save(buf)
    client, h = _logged_in(app)
    with client:
        big = f"staged-{_upload(client, h, '长表.xlsx', buf.getvalue())}"
        side = client.get("/api/format/compare/side", params={"src": big}).json()
        assert side["kind"] == "table" and len(side["grid"]) == 3
        assert side["note"] == compare_view.cut_note(3, 10)
        small = f"staged-{_upload(client, h, '说明.txt', b'x')}"
        text = client.get("/api/format/compare/side", params={"src": small}).json()
    assert "note" not in text or not text["note"]


def test_a_dropped_folder_keeps_only_the_documents(app):
    from bll.check.from_files import folder_note

    client, h = _logged_in(app)
    with client:
        pdf = _upload(client, h, "合同.pdf", _pdf_bytes(1))
        txt = _upload(client, h, "说明.txt", b"x")
        tmp = _upload(client, h, "~$合同.xlsx", b"PK")
        got = client.post("/api/format/folder", json={"folder": "冠鲁", "entries": [
            {"token": pdf, "rel": "合同.pdf"}, {"token": txt, "rel": "附件/说明.txt"},
            {"token": tmp, "rel": "~$合同.xlsx"}]}, headers=h).json()
        assert [k["token"] for k in got["keep"]] == [pdf] and got["keep"][0]["name"] == "合同.pdf"
        assert got["note"] == folder_note("冠鲁", 1, "")
        # 不收的那几份从暂存里删掉了：再拿那个号放进框就没有；收下的照常放得进去
        bad = client.post("/api/format/add", json={"sources": [{"src": f"staged-{txt}"}]}, headers=h)
        assert bad.status_code in (400, 404), bad.text
        ok = client.post("/api/format/add", json={"sources": [{"src": f"staged-{pdf}"}]}, headers=h)
    assert ok.status_code == 200 and ok.json()["entries"][0]["name"] == "合同.pdf"
