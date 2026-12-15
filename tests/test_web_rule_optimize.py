# -*- coding: utf-8 -*-
"""网页版明言AI 的常用工具栏与「优化转换规则」（2026-11-02，`web/server/routers/chat.py` 的 `/chat/rule-optimize`；
电脑版 `ChatActivity.start_rule_optimize`，判据在 `bll/rules/optimize.py`）。

钉的是：
- `/api/chat/meta` 交常用工具栏的名册（`bll/widgets/chat_text.CHAT_TOOLS`）与「改哪几类规则」那一排；看不到 AI 规则的人没有那一样，
  硬调接口 403 照实说一句；
- 没有人工那份 / 输入与临时信息都空着：照电脑版那两句不开始；
- 开出来的是「总结规则」模式的新对话、名字照电脑版；任务（改哪几类、临时信息）记下；库里的文件直接按角色记、电脑上交进来的
  在后台登记后按角色记；交回替人发的那一句（`optimize.request_text`）。
零联网：假账号服务（`web.server.testing`）。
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


def _app():
    fake = testing.FakeGlassAuth(users={"czzs": testing.FakeUser("pw", name="张三"),
                                        "czrl": testing.FakeUser("pw", name="看不到规则", limits=("rules.hidden",))})
    app, _fake = testing.make_app(fake)
    return app


def _logged_in(app, username="czzs"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, "pw")
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def _wait_job(app, job_id, owner="jxqc|czzs", timeout=20.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app.state.brain.jobs.get(job_id, owner)
        if job is not None and job.state in ("done", "error", "stopped"):
            return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


def _library_file(name="员工合同.xlsx") -> int:
    from bll.store import db

    conn = db.connect()
    try:
        fid = conn.execute("INSERT INTO files(sha256, src_path, doc_kind) VALUES(?,?,?)",
                           (hashlib.sha256(name.encode("utf-8")).hexdigest(), f"D:/单据/{name}", "contract")).lastrowid
        conn.commit()
        return int(fid)
    finally:
        conn.close()


def test_meta_has_the_tools_and_the_layout_row():
    from bll.knowledge.model import LAYOUT_ZH, PICK_LAYOUTS
    from bll.widgets import chat_text

    app = _app()
    client, _h = _logged_in(app)
    hidden, _h2 = _logged_in(app, "czrl")
    with client, hidden:
        meta = client.get("/api/chat/meta").json()
        # 「价目表维护」（2026-12-06）只给有「维护价格」的人摆，czzs 没有（另见 tests/test_web_price_maintain.py）
        assert [(t["key"], t["label"], t["icon"]) for t in meta["tools"]] == [
            t for t in chat_text.CHAT_TOOLS if t[0] != "price_maintain"]
        assert [x["key"] for x in meta["layouts"]] == ["any", *PICK_LAYOUTS]
        assert meta["layouts"][0]["label"] == LAYOUT_ZH["any"]
        # 看不到 AI 规则的人没有「优化转换规则」；「知识库引导」（2026-11-22）照旧在——那一样看的是公司知识库；
        # 「知识库维护」（2026-11-24）也在：公司知识与 AI 规则里看得到一样就能维护那一样；「创建助手」（2026-12-15）看的是
        # 登录着、岗位用得了「模式切换」，与 AI 规则无关
        assert [t["key"] for t in hidden.get("/api/chat/meta").json()["tools"]] == ["kb_guide", "kb_maintain", "agent_build"]
        r = hidden.post("/api/chat/rule-optimize", json={"human": [{"file_id": 1}], "notes": "x"}, headers=_h2)
        assert r.status_code == 403 and r.json()["detail"] == "这个账号看不到 AI 规则。"


def test_nothing_to_learn_from_does_not_start():
    from bll.rules import optimize

    app = _app()
    client, h = _logged_in(app)
    fid = _library_file()
    with client:
        r = client.post("/api/chat/rule-optimize", json={"inputs": [{"file_id": fid}]}, headers=h)
        assert r.status_code == 400 and r.json()["detail"] == optimize.NO_HUMAN
        r = client.post("/api/chat/rule-optimize", json={"human": [{"file_id": fid}], "notes": "  "}, headers=h)
        assert r.status_code == 400 and r.json()["detail"] == optimize.NO_INPUT
        assert client.get("/api/chat/sessions").json()["sessions"] == [], "没开始就不开新对话"


def test_start_opens_a_rule_learn_chat_with_roles_and_the_task():
    from bll import context
    from bll.ai import work_modes
    from bll.auth import service
    from bll.rules import optimize

    app = _app()
    client, h = _logged_in(app)
    fid = _library_file("员工合同.xlsx")
    with client:
        tok = client.post("/api/uploads", params={"name": "下单资料.txt"}, content="C001 6451x1782 2".encode("utf-8"),
                          headers=h).json()["token"]
        got = client.post("/api/chat/rule-optimize", json={
            "human": [{"file_id": fid, "name": "员工合同.xlsx"}], "inputs": [{"token": tok, "name": "下单资料.txt"}],
            "notes": "含税含运费", "layouts": "order"}, headers=h)
        assert got.status_code == 200, got.text
        out = got.json()
        task = optimize.make("order", "含税含运费")
        assert out["mode"] == work_modes.RULE_LEARN and out["title"] == optimize.session_title(task)
        assert out["text"] == optimize.request_text(task, ["员工合同.xlsx"], ["下单资料.txt"])
        assert [(f["file_id"], f.get("role")) for f in out["files"]] == [(fid, optimize.ROLE_HUMAN)]
        job = _wait_job(app, out["job_id"])
        assert job.state == "done", job.error
        roles = {f["name"]: f.get("role") for f in job.result["files"]}
        assert roles == {"员工合同.xlsx": optimize.ROLE_HUMAN, "下单资料.txt": optimize.ROLE_INPUT}
        detail = client.get(f"/api/chat/sessions/{out['id']}").json()
        assert detail["mode"] == work_modes.RULE_LEARN and detail["title"] == optimize.session_title(task)
        assert {f.get("role") for f in detail["files"]} == {optimize.ROLE_HUMAN, optimize.ROLE_INPUT}
    ident = service.Identity(username="czzs", membership="pro", via="cloud", server_id="jxqc")
    with context.bind(context.RequestContext(identity=ident, session_token="t", gls1="g")):
        saved = optimize.load(out["id"])
    assert saved is not None and saved.layouts == "order" and saved.notes == "含税含运费"
