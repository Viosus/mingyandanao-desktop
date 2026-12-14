# -*- coding: utf-8 -*-
"""网页版核对页（2026-10-26 网页版第 3 期）：按框核对、库里那一次、忽略、双击跳原件、从这一单的文件里选、导入与重跑。

钉的是：干活的是电脑版同一份 `bll/check/orchestrate`（报告的行、那几句话逐字是 bll 给的）；库里的文件按原名读、
报告里没有服务器上的路径；双击跳原件交回来源与页码；只看已确认的账号碰不到别的单的核对；点亮只回矩形、文件一个字节都不动。
"""

from __future__ import annotations

import hashlib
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

A_TEXT = "2026-10-26 10:00 王：交期 9 月 30 日\n2026-10-26 10:01 李：好的\n2026-10-26 10:02 王：要精磨四边\n"
B_TEXT = "2026-10-26 10:00 王：交期 10 月 8 日\n2026-10-26 10:01 李：好的\n2026-10-26 10:02 王：要精磨四边\n"


def _logged_in(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def _wait_job(app, job_id, timeout=20.0):
    deadline = time.time() + timeout
    jobs = app.state.brain.jobs
    while time.time() < deadline:
        for owner in ("jxqc|czzs", "jxqc|czwds"):
            job = jobs.get(job_id, owner)
            if job is not None and job.state in ("done", "error", "stopped"):
                return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


def _upload(client, h, name, data):
    got = client.post("/api/uploads", params={"name": name}, content=data, headers=h)
    assert got.status_code == 200, got.text
    return got.json()["token"]


def _seed(tmp_path) -> dict:
    from bll.store import db

    conn = db.connect()
    ids: dict = {}
    ids["A"] = conn.execute("INSERT INTO orders(order_no, customer, status, project_name) VALUES(?,?,?,?)",
                            ("JX260910001", "山东冠鲁玻璃", "complete", "冠鲁A地块")).lastrowid
    ids["B"] = conn.execute("INSERT INTO orders(order_no, customer, status) VALUES(?,?,?)",
                            ("JX260805001", "别家", "collecting")).lastrowid
    # 库里的文件在服务器上只会落在数据盘里（取件缓存、导出产物）；数据盘以外的路径网页服务端一概不认
    # （2026-11-04 安全评估 A1，`tests/test_blob_local_path_guard.py`）
    from bll.config import data_root

    local = data_root() / "exports" / "聊天记录甲.txt"
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_text(A_TEXT, encoding="utf-8")
    ids["lib"] = conn.execute(
        "INSERT INTO files(order_id, sha256, src_path, doc_kind, customer) VALUES(?,?,?,?,?)",
        (ids["A"], hashlib.sha256(A_TEXT.encode("utf-8")).hexdigest(), str(local), "chat", "山东冠鲁玻璃")).lastrowid
    ids["lib_path"] = str(local)
    for key, oid in (("runA", ids["A"]), ("runB", ids["B"])):
        ids[key] = conn.execute(
            "INSERT INTO check_runs(order_id, started_at, passed, summary, checked_rules_json, inputs_json)"
            " VALUES(?,?,?,?,?,?)", (oid, "2026-10-26 09:00:00", 0, "共 2 条发现。", '["area-formula"]',
                                     '{"material_lists": 1}')).lastrowid
    ids["fA"] = conn.execute(
        "INSERT INTO check_findings(check_run_id, rule_id, severity, message, where_text, file_id)"
        " VALUES(?,?,?,?,?,?)", (ids["runA"], "area-formula", "error", "面积算不平", "料单 BL-1", ids["lib"])).lastrowid
    ids["fA2"] = conn.execute(
        "INSERT INTO check_findings(check_run_id, rule_id, severity, message, where_text)"
        " VALUES(?,?,?,?,?)", (ids["runA"], "area-formula", "warning", "差一点", "料单 BL-2")).lastrowid
    ids["fB"] = conn.execute(
        "INSERT INTO check_findings(check_run_id, rule_id, severity, message, where_text)"
        " VALUES(?,?,?,?,?)", (ids["runB"], "area-formula", "error", "B 的发现", "料单 BL-9")).lastrowid
    conn.commit()
    conn.close()
    return ids


@pytest.fixture
def seeded(tmp_path):
    app, fake = testing.make_app()
    ids = _seed(tmp_path)
    return app, fake, ids


def test_meta_is_the_desktop_words(seeded):
    from bll.check import orchestrate as orc

    app, _fake, _ids = seeded
    client, _h = _logged_in(app)
    with client:
        got = client.get("/api/check/meta").json()
    assert got["column"] == orc.REPORT_COLUMN
    assert got["roles"] == [orc.box_role_text(1), orc.box_role_text(2), orc.box_role_text(3)]
    assert got["box_title"].replace("{n}", "3") == orc.box_title(3)
    assert got["said"]["box_reading"].replace("{n}", "4") == orc.box_reading(4)
    assert got["said"]["box_added"].replace("{title}", "核对框 1").replace("{n}", "2") == orc.box_added("核对框 1", 2)
    assert got["said"]["copied"].replace("{n}", "5") == orc.copied_said("1\n2\n3\n4\n5")
    assert [m["label"] for m in got["page_menu"]] == [label for _k, label in orc.PAGE_MENU]
    # 测试里模型恒用不上（conftest）：去抖照模块那一档
    assert got["debounce_ms"] == orc.DEBOUNCE_MS
    rows = [{"id": 1, "severity": "error"}, {"id": 2, "severity": "warning"}]
    d = got["dismiss"]
    kinds = "、".join(sorted({d["kinds"][r["severity"]] for r in rows}))
    assert d["many"].replace("{n}", "2").replace("{kinds}", kinds) == orc.dismiss_label(rows, show_dismissed=False)


def test_box_run_reads_staged_and_library_files_by_their_names_and_no_server_path_leaks(seeded):
    app, _fake, ids = seeded
    client, h = _logged_in(app)
    with client:
        token = _upload(client, h, "聊天记录乙.txt", B_TEXT.encode("utf-8"))
        got = client.post("/api/check/run", json={"boxes": [
            {"sources": [{"src": f"lib-{ids['lib']}"}]},
            {"sources": [{"src": f"staged-{token}"}]},
        ]}, headers=h).json()
        job = _wait_job(app, got["job_id"])
    assert job.state == "done", job.error
    out = job.result
    assert out["ok"], out
    texts = [ln["text"] for ln in out["view"]["lines"]]
    assert texts[0].startswith("核对报告 · 按框核对")
    assert out["summary"] == "按框核对 · 2 个框"
    assert out["result"].startswith("这一次用的是：")
    assert [b["label"] for b in out["boxes"]] == ["核对框 1", "核对框 2"]
    assert out["boxes"][0]["files"][0]["name"] == "聊天记录甲.txt"
    assert out["boxes"][0]["files"][0]["src"] == f"lib-{ids['lib']}"
    blob = repr(out)
    assert "聊天记录乙.txt" in blob and "聊天记录甲.txt" in blob
    from bll.config import data_root

    root = str(data_root())
    assert root not in blob and root.replace("\\", "/") not in blob, "服务器上的目录不上屏"
    assert ids["lib_path"] not in blob
    findings = out["view"]["findings"]
    assert findings and any("交期" in f["tip"] for f in findings), findings
    assert out["view"]["counts"]["all"] == len(findings)

    # 双击报告里那一条：交回来源（暂存的那一份）与名字
    idx = next(i for i, ln in enumerate(out["view"]["lines"]) if ln["finding"] >= 0)
    with client:
        loc = client.post("/api/check/locate", json={"run": out["run"], "index": out["view"]["lines"][idx]["finding"]},
                          headers=h).json()
    assert loc["ok"], loc
    assert loc["src"] in (f"staged-{token}", f"lib-{ids['lib']}")
    assert root not in repr(loc)


def test_the_first_report_goes_out_as_a_progress_event_before_done(seeded, monkeypatch):
    """2026-12-14 用户「可以先摆常规检查结果」：核对员还在查时先交的那一份走一条 phase=partial 的进度事件，
    同跑完那一份一个样子（名字换好、服务器目录不上屏）；done 那一份照旧。"""
    from bll.check import orchestrate as orc

    real = orc.run_boxes

    def with_partial(jobs, **kw):
        partial = kw.pop("partial")
        got = real(jobs, **kw)
        partial(got)
        return got

    monkeypatch.setattr(orc, "run_boxes", with_partial)
    app, _fake, ids = seeded
    client, h = _logged_in(app)
    with client:
        token = _upload(client, h, "聊天记录乙.txt", B_TEXT.encode("utf-8"))
        got = client.post("/api/check/run", json={"boxes": [
            {"sources": [{"src": f"lib-{ids['lib']}"}]},
            {"sources": [{"src": f"staged-{token}"}]},
        ]}, headers=h).json()
        job = _wait_job(app, got["job_id"])
    assert job.state == "done", job.error
    early = [e["data"]["result"] for e in job.events
             if e["event"] == "progress" and e["data"].get("phase") == "partial"]
    assert len(early) == 1
    assert early[0]["ok"] and early[0]["view"]["lines"][0]["text"].startswith("核对报告 · 按框核对")
    assert early[0]["boxes"][0]["files"][0]["name"] == "聊天记录甲.txt"
    from bll.config import data_root

    root = str(data_root())
    assert root not in repr(early) and ids["lib_path"] not in repr(early)
    assert job.result["ok"] and job.result["run"] != early[0]["run"]


def test_box_run_with_all_boxes_empty_says_so(seeded):
    from bll.check import orchestrate as orc

    app, _fake, _ids = seeded
    client, h = _logged_in(app)
    with client:
        got = client.post("/api/check/run", json={"boxes": [{"sources": []}, {"sources": []}]}, headers=h).json()
    assert got == {"job_id": None, "result": orc.EMPTY_BOXES}


def test_a_gone_staged_token_refuses_the_whole_run(seeded):
    app, _fake, _ids = seeded
    client, h = _logged_in(app)
    with client:
        got = client.post("/api/check/run", json={"boxes": [{"sources": [{"src": "staged-" + "0" * 24}]}]}, headers=h)
    assert got.status_code == 400 and got.json()["detail"]


def test_latest_dismiss_restore_round_trip(seeded):
    app, _fake, ids = seeded
    client, h = _logged_in(app)
    with client:
        got = client.get("/api/check/latest").json()
        assert got["found"] and "按库里这一单核对" in got["summary"]
        assert got["result"].startswith("共 2 条发现")
        ids_in_view = {f["id"] for f in got["view"]["findings"]}
        # 最近那一次是 B 那一单的（id 更大）
        assert ids["fB"] in ids_in_view
        said = client.post("/api/check/dismiss", json={"ids": [ids["fB"]]}, headers=h).json()["result"]
        assert said
        hidden = client.get("/api/check/latest", params={"dismissed": True}).json()
        assert {f["id"] for f in hidden["view"]["findings"]} == {ids["fB"]}
        back = client.post("/api/check/dismiss", json={"ids": [ids["fB"]], "restore": True}, headers=h).json()
        assert back["result"]


def test_confirmed_only_person_sees_only_complete_orders_checks(seeded):
    app, fake, ids = seeded
    fake.users["czwds"] = testing.FakeUser("pw3", membership="pro", name="王", caps=None,
                                           limits=("orders.confirmed_only",))
    client, h = _logged_in(app, "czwds", "pw3")
    with client:
        got = client.get("/api/check/latest").json()
        loc = client.post("/api/check/locate", json={"finding_id": ids["fB"]}, headers=h)
        files = client.get("/api/check/order_files", params={"order_id": ids["B"]})
    assert {f["id"] for f in got["view"]["findings"]} == {ids["fA"], ids["fA2"]}, "只看得见 A 那一单的核对"
    assert loc.status_code == 404
    assert files.status_code == 404


def test_locating_a_library_finding_runs_in_a_job_and_points_at_the_file(seeded):
    app, _fake, ids = seeded
    client, h = _logged_in(app)
    with client:
        got = client.post("/api/check/locate", json={"finding_id": ids["fA"]}, headers=h).json()
        job = _wait_job(app, got["job_id"])
    assert job.state == "done", job.error
    assert job.result["ok"] and job.result["src"] == f"lib-{ids['lib']}" and job.result["name"] == "聊天记录甲.txt"


def test_order_files_and_context(seeded):
    from bll.check import orchestrate as orc

    app, _fake, ids = seeded
    client, _h = _logged_in(app)
    with client:
        ctx = client.get("/api/check/context", params={"folder": ids["A"]}).json()
        by_no = client.get("/api/check/context", params={"order_no": "JX260910001"}).json()
        none = client.get("/api/check/context").json()
        files = client.get("/api/check/order_files", params={"order_id": ids["A"]}).json()
    assert ctx["order_id"] == ids["A"] and by_no["order_id"] == ids["A"] and none["order_id"] is None
    assert files["head"] == orc.order_files_head(ctx["who"], 1)
    assert files["rows"][0]["id"] == ids["lib"] and "聊天记录甲.txt" in files["rows"][0]["label"]


def test_import_into_this_order_then_rerun(seeded):
    from bll.check import orchestrate as orc

    app, _fake, ids = seeded
    client, h = _logged_in(app)
    with client:
        token = _upload(client, h, "补件说明.txt", "要精磨四边".encode("utf-8"))
        got = client.post("/api/check/import", json={"tokens": [token], "order_id": ids["A"]}, headers=h).json()
        job = _wait_job(app, got["job_id"])
        assert job.state == "done", job.error
        assert job.result["rerun"] is None and job.result["result"].endswith(orc.ONLY_REGISTERED.strip())
        rr = client.post("/api/check/rerun", json={"order_id": ids["A"]}, headers=h).json()
        job2 = _wait_job(app, rr["job_id"])
    assert job2.state == "done", job2.error
    assert job2.result["result"]


def _pdf_with(text: str, path: Path) -> Path:
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path))
    c.drawString(72, 720, text)
    c.save()
    return path


def test_preview_by_source_finds_and_never_touches_the_file(seeded, tmp_path):
    app, _fake, _ids = seeded
    pdf = _pdf_with("BL-503 glass", tmp_path / "a.pdf")
    data = pdf.read_bytes()
    before = hashlib.sha256(data).hexdigest()
    client, h = _logged_in(app)
    with client:
        token = _upload(client, h, "料单.pdf", data)
        pages = client.get(f"/api/preview/src/staged-{token}/pages").json()
        found = client.get(f"/api/preview/src/staged-{token}/find", params={"q": "BL-503", "page": 1}).json()
        missing = client.get(f"/api/preview/src/staged-{token}/find", params={"q": "ZZZ"}).json()
        img = client.get(f"/api/preview/src/staged-{token}/page/0", params={"px": 400})
        bad = client.get("/api/preview/src/nope/pages")
    assert len(pages["pages"]) == 1
    assert found["hits"] == 1 and found["pages"]["0"], found
    x, y, w, hgt = found["pages"]["0"][0]
    assert 0 < x < pages["pages"][0][0] and 0 < y < pages["pages"][0][1] and w > 0 and hgt > 0
    from bll.widgets.viewer_text import highlight_said

    assert found["said"] == highlight_said("BL-503", 1, True)
    assert missing["hits"] == 0 and missing["said"] == highlight_said("ZZZ", 0, True)
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    assert bad.status_code == 400
    with client:
        again = client.get(f"/api/preview/src/staged-{token}/content")
    assert hashlib.sha256(again.content).hexdigest() == before, "点亮只画在浏览器上，文件一个字节都不动"
