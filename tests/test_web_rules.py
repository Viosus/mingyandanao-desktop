# -*- coding: utf-8 -*-
"""网页版知识库的维护（2026-10-27 网页版第 7 期）：「AI 规矩」「公司知识」「行业通识」三个页签上人点的那几下。

存、确认、驳回、关掉、删除、放进 / 放回行业通识、历史版本、从文件导入、拖文件进来、导出、冲突那一列——写库与权限的闸在
`bll/rules/store` / `bll/knowledge/store`，那一句在 `bll/knowledge/maintain`（电脑版面板同一份）。这里钉的是：路由交给的就是
那几处；没有「审核确认」的人确认不了；删除与驳回先回问句；存一条规则是后台任务（AI 定阶段级别）。零联网、零真模型。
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

from web.server import testing  # noqa: E402

HTTPS = "https://testserver"
REVIEWER = ("kb.edit", "rules.edit", "kb.review")


def _logged_in(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def _wait_job(app, job_id, owner, timeout=20.0):
    deadline = time.time() + timeout
    jobs = app.state.brain.jobs
    while time.time() < deadline:
        job = jobs.get(job_id, owner)
        if job is not None and job.state in ("done", "error", "stopped"):
            return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


@pytest.fixture
def app_users():
    app, fake = testing.make_app()
    fake.users["czrev"] = testing.FakeUser("pw", name="审核人", caps=REVIEWER)
    return app, fake


def _save(app, client, h, owner, tab, fields, edit_id="", confirm_now=False) -> dict:
    got = client.post("/api/knowledge/save", json={"tab": tab, "edit_id": edit_id, "fields": fields,
                                                    "confirm_now": confirm_now}, headers=h).json()
    if not got.get("job"):
        return got
    job = _wait_job(app, got["job"], owner)
    assert job.state == "done", job.error
    return job.result


def _row(app_client, tab, title):
    rows = app_client.get("/api/knowledge/pages", params={"tab": tab}).json()["rows"]
    return next((r for r in rows if r["title"] == title), None)


# ---------------------------------------------------------------- 编辑小窗

def test_editor_choices_are_the_desktop_ones(app_users):
    from bll.knowledge import maintain

    app, _fake = app_users
    client, h = _logged_in(app)
    with client:
        rules = client.get("/api/knowledge/editor", params={"tab": "skills"}).json()
        pages = client.get("/api/knowledge/editor", params={"tab": "pages"}).json()
        read = client.post("/api/knowledge/readout", json={"tab": "skills", "fields": {
            "feature": "inbox", "body": rules["skeleton"], "title": ""}}, headers=h).json()
    want = maintain.editor_choices(True, inbox_on=True)
    assert [f["key"] for f in rules["choices"]["features"]] == [f["key"] for f in want["features"]]
    assert rules["choices"]["priorities"][0]["label"] == "必守" and pages["choices"]["priorities"][0]["label"] == "必带"
    assert rules["skeleton"] and pages["skeleton"] == ""
    assert read["readout"].startswith(("程序读到的", "程序读不出")), "收件规则：正文下面那一行"


def test_saving_a_page_and_a_rule_goes_through_the_store_and_stays_pending(app_users):
    app, _fake = app_users
    client, h = _logged_in(app)
    with client:
        got = _save(app, client, h, "jxqc|czzs", "pages",
                    {"title": "中空玻璃常识", "body": "12A 是空气层", "feature": "chat", "kind": "doc"})
        assert got["ok"] and "待确认" in got["result"]
        row = _row(client, "pages", "中空玻璃常识")
        assert row is not None and row["status"] == "pending" and row["fields"]["feature"] == "chat"
        assert row["editing"].startswith("正在改：中空玻璃常识")
        rule = _save(app, client, h, "jxqc|czzs", "skills",
                     {"title": "合同抬头写全称", "body": "需方写全称。", "feature": "format", "layout": "contract"})
        assert rule["ok"] and rule["id"].startswith("ver:")
        assert client.post("/api/knowledge/save", json={"tab": "pages", "edit_id": "db:999999", "fields": {"title": "x"}},
                           headers=h).status_code == 404
        assert client.post("/api/knowledge/save", json={"tab": "pages", "fields": {"title": " "}},
                           headers=h).status_code == 400


def test_confirm_needs_the_review_cap_and_the_store_gate_says_so(app_users):
    app, _fake = app_users
    client, h = _logged_in(app)
    with client:
        _save(app, client, h, "jxqc|czzs", "pages", {"title": "钢化常识", "body": "钢化之后不能切", "feature": "chat"})
        row = _row(client, "pages", "钢化常识")
        assert client.get("/api/knowledge/pages", params={"tab": "pages"}).json()["caps"] == {"review": False, "edit": True}
        client.post("/api/knowledge/confirm", json={"tab": "pages", "ids": [row["id"]]}, headers=h)
        assert _row(client, "pages", "钢化常识")["status"] == "pending", "没有审核确认：确认不了"
    rev, hr = _logged_in(app, "czrev")
    with rev:
        said = rev.post("/api/knowledge/confirm", json={"tab": "pages", "ids": [row["id"]]}, headers=hr).json()
        assert said["ok"] and _row(rev, "pages", "钢化常识")["status"] == "confirmed"
        assert rev.post("/api/knowledge/confirm", json={"tab": "pages", "ids": []},
                        headers=hr).json()["result"] == "没有选中页。"


def test_reject_and_delete_ask_first_then_do_it(app_users):
    app, _fake = app_users
    rev, h = _logged_in(app, "czrev")
    with rev:
        _save(app, rev, h, "jxqc|czrev", "skills", {"title": "交货时间写法", "body": "写成几月几日。", "feature": "format"})
        row = _row(rev, "skills", "交货时间写法")
        ask = rev.post("/api/knowledge/reject", json={"tab": "skills", "ids": [row["id"]]}, headers=h).json()
        assert ask == {"ask": "驳回选中的 1 条提议？", "title": "确认驳回", "ok_text": "驳回"}
        done = rev.post("/api/knowledge/reject", json={"tab": "skills", "ids": [row["id"]], "confirm": True},
                        headers=h).json()
        assert done["ok"] and _row(rev, "skills", "交货时间写法") is None
        _save(app, rev, h, "jxqc|czrev", "pages", {"title": "要删的一页", "body": "x", "feature": "chat"})
        page = _row(rev, "pages", "要删的一页")
        ask = rev.post("/api/knowledge/delete", json={"tab": "pages", "ids": [page["id"]]}, headers=h).json()
        assert ask["ask"] == "删除选中的 1 页公司知识？"
        rev.post("/api/knowledge/delete", json={"tab": "pages", "ids": [page["id"]], "confirm": True}, headers=h)
        assert _row(rev, "pages", "要删的一页") is None
        # 一条都对不上（列表刷新过、交来的编号已经不在）：说一句，同确认 / 驳回 / 关掉（2026-11-26，原先回空串）
        gone = rev.post("/api/knowledge/delete", json={"tab": "pages", "ids": [page["id"]]}, headers=h).json()
        assert gone == {"result": "没有选中页。", "ok": False}


def test_hiding_and_moving_a_reference_page_into_industry(app_users):
    from bll import context
    from bll.auth import service
    from bll.knowledge import store
    from bll.knowledge.model import REFERENCE, Page
    from bll.store import db

    app, _fake = app_users
    conn = db.connect()
    ident = service.Identity(username="czrev", membership="pro", via="cloud", server_id=testing.COMPANY, caps=REVIEWER)
    with context.bind(context.RequestContext(identity=ident, session_token="t", gls1="g")):
        ok, said = store.add_page(conn, Page(slug="gb-1", title="中空玻璃国标摘录", body="### 1 范围\n适用于中空玻璃。",
                                             kind=REFERENCE, status="confirmed", source="db"), updated_by="审核人（czrev）")
        assert ok, said
    conn.close()
    rev, h = _logged_in(app, "czrev")
    with rev:
        row = _row(rev, "pages", "中空玻璃国标摘录")
        assert row is not None and row["reference"]
        moved = rev.post("/api/knowledge/section", json={"tab": "pages", "ids": [row["id"]]}, headers=h).json()
        assert moved["ok"] and _row(rev, "pages", "中空玻璃国标摘录") is None
        back = _row(rev, "industry", "中空玻璃国标摘录")
        assert back is not None
        hid = rev.post("/api/knowledge/hide", json={"tab": "industry", "ids": [back["id"]]}, headers=h).json()
        assert hid["ok"] and _row(rev, "industry", "中空玻璃国标摘录")["status"] == "hidden"
        assert rev.post("/api/knowledge/section", json={"tab": "skills", "ids": [back["id"]]},
                        headers=h).status_code == 400


def test_marking_a_reference_page_as_the_internal_standard(app_users):
    """右键「设为内控标准 / 不再当内控标准」（2026-11-08）：同电脑版 `maintain.internal_menu` / `mark_internal`。"""
    from bll import context
    from bll.auth import service
    from bll.knowledge import maintain, store
    from bll.knowledge.model import REFERENCE, Page
    from bll.store import db

    app, _fake = app_users
    conn = db.connect()
    ident = service.Identity(username="czrev", membership="pro", via="cloud", server_id=testing.COMPANY, caps=REVIEWER)
    with context.bind(context.RequestContext(identity=ident, session_token="t", gls1="g")):
        ok, said = store.add_page(conn, Page(slug="qc-1", title="质量检验标准（本厂）", body="### 1 尺寸\n边长偏差±1.0。",
                                             kind=REFERENCE, status="confirmed", source="db"), updated_by="审核人（czrev）")
        assert ok, said
    conn.close()
    rev, h = _logged_in(app, "czrev")
    with rev:
        payload = rev.get("/api/knowledge/pages", params={"tab": "pages"}, headers=h).json()
        assert payload["menu"]["internal_on"] == maintain.MENU_TO_INTERNAL
        row = _row(rev, "pages", "质量检验标准（本厂）")
        assert row is not None and row["reference"] and not row["internal"]
        on = rev.post("/api/knowledge/internal", json={"tab": "pages", "ids": [row["id"]], "internal": True},
                      headers=h).json()
        assert on["ok"] and on["result"].startswith("设为内控标准 1 页。")
        row = _row(rev, "pages", "质量检验标准（本厂）")
        assert row["internal"] and row["status"] == "confirmed"           # 还在公司知识页签，状态不变
        off = rev.post("/api/knowledge/internal", json={"tab": "pages", "ids": [row["id"]], "internal": False},
                       headers=h).json()
        assert off["ok"] and not _row(rev, "pages", "质量检验标准（本厂）")["internal"]
        industry = rev.get("/api/knowledge/pages", params={"tab": "industry"}, headers=h).json()
        assert industry["menu"]["internal_on"] == "" and industry["menu"]["internal_off"] == ""
        assert rev.post("/api/knowledge/internal", json={"tab": "industry", "ids": [row["id"]]},
                        headers=h).status_code == 400


def test_history_lists_versions_of_a_rule(app_users):
    app, _fake = app_users
    rev, h = _logged_in(app, "czrev")
    with rev:
        _save(app, rev, h, "jxqc|czrev", "skills", {"title": "项目名称怎么写", "body": "照原件。", "feature": "format"})
        row = _row(rev, "skills", "项目名称怎么写")
        rev.post("/api/knowledge/confirm", json={"tab": "skills", "ids": [row["id"]]}, headers=h)
        live = _row(rev, "skills", "项目名称怎么写")
        assert live["status"] == "confirmed"
        editor = rev.get("/api/knowledge/editor", params={"tab": "skills", "edit_id": live["id"]}).json()
        assert editor["history"] is True
        got = rev.get("/api/knowledge/history", params={"id": live["id"]}).json()
        assert got["items"] and got["items"][0]["label"].startswith("第 1 版")
        assert rev.get("/api/knowledge/history", params={"id": "rule:999999"}).status_code == 404


# ---------------------------------------------------------------- 导入 / 拖文件进来 / 导出

def _upload(client, h, name, data):
    got = client.post("/api/uploads", params={"name": name}, content=data, headers=h)
    assert got.status_code == 200, got.text
    return got.json()["token"]


def test_importing_an_export_file_lands_pending_and_exporting_gives_the_text_back(app_users):
    from bll.knowledge.model import Page
    from bll.knowledge.pagefile import export_text

    app, _fake = app_users
    client, h = _logged_in(app)
    text = export_text([Page(slug="paint-tip", title="彩釉常识", body="彩釉面朝室内。", feature="chat", kind="doc",
                             status="confirmed", source="db")], who="别家")
    with client:
        token = _upload(client, h, "公司知识.erpfkb.md", text.encode("utf-8"))
        # 2026-11-08 起「从文件导入」是后台任务（同拖进来：PDF / Word 要读全文、登记原件）
        started = client.post("/api/knowledge/import", json={"tab": "pages", "tokens": [token]}, headers=h).json()
        job = _wait_job(app, started["job"], "jxqc|czzs")
        assert job.state == "done" and job.result["ok"] and "来历" not in job.result["result"]
        row = _row(client, "pages", "彩釉常识")
        assert row is not None and row["status"] == "pending"
        out = client.post("/api/knowledge/export", json={"tab": "pages", "ids": [row["id"]]}, headers=h).json()
        assert out["name"] == "公司知识.erpfkb.md" and "彩釉常识" in out["text"]


def test_dropping_files_asks_first_then_imports_in_a_job(app_users):
    from bll.knowledge import maintain

    app, _fake = app_users
    client, h = _logged_in(app)
    with client:
        ask = client.post("/api/knowledge/drop/ask", json={"tab": "pages", "files": [{"id": 1, "name": "工艺.docx"}]},
                          headers=h).json()
        assert (ask["title"], ask["ok_text"]) == maintain.import_question(["工艺.docx"])[:1] + (maintain.IMPORT_OK,)
        assert ask["body"] == maintain.import_question(["工艺.docx"])[1]
        assert client.post("/api/knowledge/drop/ask", json={"tab": "skills"}, headers=h).status_code == 400
        token = _upload(client, h, "钢化说明.txt", "钢化玻璃不能再切割。\n钢化之后不能打孔。".encode("utf-8"))
        started = client.post("/api/knowledge/drop", json={"tab": "pages", "tokens": [{"token": token,
                                                                                    "name": "钢化说明.txt"}]},
                              headers=h).json()
        assert started["result"] == maintain.import_started(1)
        job = _wait_job(app, started["job"], "jxqc|czzs")
        assert job.state == "done" and job.result["result"]


def test_conflicts_column_and_pair_routes_refuse_unknown_pairs(app_users):
    app, _fake = app_users
    rev, h = _logged_in(app, "czrev")
    with rev:
        got = rev.get("/api/knowledge/pages", params={"tab": "skills"}).json()
        assert "冲突" in got["columns"] and "conflict_note" in got
        assert rev.post("/api/knowledge/resolve", json={"a": "rule:1", "b": "rule:2"}, headers=h).status_code == 404
        assert rev.post("/api/knowledge/dismiss", json={"a": "rule:1", "b": "rule:2"}, headers=h).status_code == 404
    client, hz = _logged_in(app)
    with client:
        assert client.post("/api/knowledge/audit", headers=hz).status_code == 400, "没有审核确认不体检"
