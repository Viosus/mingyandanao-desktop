# -*- coding: utf-8 -*-
"""网页版整理页「转换规则」小窗能维护（2026-11-01，跟上电脑版 2026-10-12 / 10-15 / 10-17 那三段）。

钉的是：列哪几条、能不能改、存那一步、那几句话是 `bll/formats/rules_window`（电脑版面板同一份）交的；
- 最上面两栏「公司共享 / 我自己」，打开先摆我自己；两栏都能新加；
- 我自己的规则存了就生效；公司共享的新加 / 改都是交一份改法——有「审核确认」的当场生效、没有的待确认、生效的那一版不动；
- 程序执行的规则两栏都只读；一格没改就点保存什么都不存；版式改成这一条转换碰不到的照实说一句、不当场确认；
- 两个人的「我自己」互相看不见。零联网、零真模型（存之前定阶段级别那一步，conftest 把模型钉成 mock）。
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
REVIEWER = ("kb.edit", "rules.edit", "kb.review")


def _logged_in(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def _wait_job(app, job_id, owner, timeout=30.0):
    deadline = time.time() + timeout
    jobs = app.state.brain.jobs
    while time.time() < deadline:
        job = jobs.get(job_id, owner)
        if job is not None and job.state in ("done", "error", "stopped"):
            return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


def _pdf_bytes() -> bytes:
    import io

    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(100, 700, "contract 93395.15")
    c.showPage()
    c.save()
    return buf.getvalue()


@pytest.fixture
def app():
    fake = testing.FakeGlassAuth(users={"czzs": testing.FakeUser("pw", name="张三"),
                                        "czls": testing.FakeUser("pw", name="李四"),
                                        "czrev": testing.FakeUser("pw", name="审核人", caps=REVIEWER)})
    got, _fake = testing.make_app(fake)
    return got


def _box(client, h, app) -> dict:
    """框里放一份 PDF、转 Excel · 加工承揽合同：这一条转换带规则。回交给 `format/rules` 的那一份框。"""
    tok = client.post("/api/uploads", params={"name": "合同.pdf"}, content=_pdf_bytes(), headers=h).json()["token"]
    src = f"staged-{tok}"
    got = client.post("/api/format/add", json={"sources": [{"src": src}]}, headers=h).json()
    if "job_id" in got:
        job = _wait_job(app, got["job_id"], _owner(client))
        assert job.state == "done", job.error
    return {"sources": [{"src": src}], "target": "xlsx", "option": "contract"}


def _owner(client) -> str:
    return "jxqc|" + client.get("/api/me").json()["username"]


def _rules(client, h, box, **extra) -> dict:
    got = client.post("/api/format/rules", json={**box, **extra}, headers=h)
    assert got.status_code == 200, got.text
    return got.json()


def _save(app, client, h, box, **fields) -> dict:
    got = client.post("/api/format/rules/save", json={**box, **fields}, headers=h)
    assert got.status_code == 200, got.text
    got = got.json()
    if not got.get("job"):
        return got
    job = _wait_job(app, got["job"], _owner(client))
    assert job.state == "done", job.error
    return job.result


def _versions_of(title: str) -> tuple | None:
    """标题是这个的那一条规则：(状态, 归属, 生效那一版的正文, 等审那一版的正文)。"""
    from bll.store import db

    conn = db.connect()
    try:
        row = conn.execute("SELECT r.status, r.owner, lv.body AS live, pv.body AS pending FROM rules r"
                           " LEFT JOIN rule_versions lv ON lv.id = r.live_version_id"
                           " LEFT JOIN rule_versions pv ON pv.id = r.pending_version_id"
                           " WHERE COALESCE(lv.title, pv.title) = ?", (title,)).fetchone()
    finally:
        conn.close()
    return (row["status"], row["owner"], row["live"], row["pending"]) if row is not None else None


def _seed_company_rule(title="需方照原件写全称", body="需方一格照原件写全称。", layout="contract") -> int:
    from bll.store import db
    from tests.rules_fixtures import insert_rule

    conn = db.connect()
    try:
        return insert_rule(conn, body, feature="format", layout=layout, title=title, slug=f"co-{title}")
    finally:
        conn.close()


# ---------------------------------------------------------------- 摆什么

def test_the_window_opens_on_mine_with_two_tabs_and_the_desktop_words(app):
    from bll.formats import rules_window

    _seed_company_rule()
    client, h = _logged_in(app)
    with client:
        box = _box(client, h, app)
        meta = client.get("/api/format/meta").json()["rules_window"]
        got = _rules(client, h, box, fresh=True)
    assert [t["key"] for t in meta["tabs"]] == [k for k, _l in rules_window.OWNER_TABS] == ["shared", "mine"]
    assert meta["columns"] == list(rules_window.SCOPE_COLUMNS)
    assert got["said"] == "" and got["tab"] == "mine", "登录了先摆「我自己」"
    assert got["tabs"]["mine"] == {"can_add": True, "empty": rules_window.EMPTY_SAID["mine"]}
    assert got["tabs"]["shared"]["can_add"] is True, "公司共享那一栏也能新加（2026-10-15）"
    assert got["layout"] == "contract" and got["rows_min"] == rules_window.SCOPE_ROWS == 6
    assert got["body_lines"] == rules_window.SCOPE_BODY_LINES == 6
    row = next(r for r in got["rules"] if r["title"] == "需方照原件写全称")
    assert row["owner"] == "shared" and row["editable"] is True and row["carried"] is True
    assert row["status"] == "已确认" and row["id"].startswith("rule:")
    assert got["count"] == sum(1 for r in got["rules"] if r["carried"])
    assert got["count_line"].startswith("下一次会带 ")


def test_a_conversion_without_rules_still_says_why(app):
    from bll.formats import planner

    client, h = _logged_in(app)
    with client:
        box = _box(client, h, app)
        raw = _rules(client, h, {**box, "target": "text", "option": ""})
        bad = client.post("/api/format/rules/save", json={**box, "target": "text", "option": "", "tab": "mine",
                                                          "title": "x", "text": "y"}, headers=h)
    assert raw["rules"] == [] and raw["said"] == planner.RAW_TEXT_SAID
    assert bad.status_code == 400


# ---------------------------------------------------------------- 存

def test_my_own_rule_takes_effect_now_and_others_do_not_see_it(app):
    client, h = _logged_in(app)
    with client:
        box = _box(client, h, app)
        got = _save(app, client, h, box, tab="mine", title="合同号照原件抄", text="合同号一格照原件逐字抄，不补前缀。")
        assert got["ok"], got
        assert "我自己的规则，直接生效" in got["result"], got["result"]
        listed = _rules(client, h, box)
        mine = [r for r in listed["rules"] if r["owner"] == "mine"]
        assert [r["title"] for r in mine] == ["合同号照原件抄"] and mine[0]["editable"] and mine[0]["carried"]
    assert _versions_of("合同号照原件抄")[:2] == ("confirmed", "czzs")
    other, h2 = _logged_in(app, "czls")
    with other:
        box2 = _box(other, h2, app)
        seen = _rules(other, h2, box2)
    assert "合同号照原件抄" not in [r["title"] for r in seen["rules"]], "别人的「我自己」看不见"


@pytest.mark.parametrize("who", ["czrev", "czzs"], ids=["reviewer", "proposer"])
def test_adding_and_editing_a_company_rule(app, who):
    """公司共享那一栏：新加一条、改已有的一条——有「审核确认」的当场生效、没有的待确认（生效的那一版不动）；
    一格没改就点保存什么都不存。"""
    from bll.formats import rules_window

    review = who == "czrev"
    _seed_company_rule()
    client, h = _logged_in(app, who)
    with client:
        box = _box(client, h, app)
        added = _save(app, client, h, box, tab="shared", title="交期写成几月几日", text="交货时间写成几月几日。")
        assert added["ok"], added
        state = _versions_of("交期写成几月几日")
        assert state[1] == "", "公司共享那一栏新加的归公司"
        assert state[0] == ("confirmed" if review else "pending"), (state, added["result"])

        listed = _rules(client, h, box)
        row = next(r for r in listed["rules"] if r["title"] == "需方照原件写全称")
        same = _save(app, client, h, box, tab="shared", edit_id=row["id"], title=row["title"], text=row["body"],
                     layout=row["layout"])
        assert same == {"job": "", "result": rules_window.unchanged_said(row["title"]), "ok": False}

        changed = row["body"] + "\n- 补一句。"
        got = _save(app, client, h, box, tab="shared", edit_id=row["id"], title=row["title"], text=changed,
                    layout=row["layout"])
        assert got["ok"], got
    state = _versions_of("需方照原件写全称")
    if review:
        assert state == ("confirmed", "", changed, None), (state, got["result"])
    else:
        assert state == ("confirmed", "", "需方一格照原件写全称。", changed), (state, got["result"])
        assert "待确认" in got["result"], got["result"]


def test_program_rules_stay_read_only(app):
    from bll.formats import rules_window
    from bll.store import db
    from tests.rules_fixtures import insert_rule

    grind = {"name": "磨边", "detect": ["磨"], "value": "精磨四边", "mode": "fill", "when": "always"}
    conn = db.connect()
    try:
        insert_rule(conn, "程序写的正文", feature="format", layout="contract", title="磨边（本厂缺省）",
                    slug="prog-grind", enforce="program", type_code="when_missing", params_json=json.dumps(grind))
    finally:
        conn.close()
    client, h = _logged_in(app, "czrev")
    with client:
        box = _box(client, h, app)
        row = next(r for r in _rules(client, h, box)["rules"] if r["title"].startswith("磨边"))
        assert row["program"] is True and row["editable"] is False
        got = _save(app, client, h, box, tab="shared", edit_id=row["id"], title="随便改", text="随便写")
    assert got == {"job": "", "result": rules_window.CANT_EDIT_SAID, "ok": False}


def test_a_rule_moved_off_this_conversion_is_said_and_not_confirmed(app):
    from bll.formats import rules_window

    client, h = _logged_in(app, "czrev")
    with client:
        box = _box(client, h, app)
        got = _save(app, client, h, box, tab="shared", title="订单抬头写法", text="订单抬头写全称。", layout="order")
    assert got["ok"], got
    assert got["result"].endswith(rules_window.not_here_said(True)), got["result"]
    assert _versions_of("订单抬头写法")[0] == "pending", "不归这一条转换用的不当场确认"


def test_an_unknown_row_or_tab_is_refused(app):
    client, h = _logged_in(app)
    with client:
        box = _box(client, h, app)
        assert client.post("/api/format/rules/save", json={**box, "tab": "mine", "edit_id": "rule:999999",
                                                           "title": "x", "text": "y"}, headers=h).status_code == 404
        assert client.post("/api/format/rules/save", json={**box, "tab": "all", "title": "x", "text": "y"},
                           headers=h).status_code == 400


# ---------------------------------------------------------------- 判据本身（电脑版面板同一份）

def test_editable_and_can_add_are_the_desktop_rules():
    from types import SimpleNamespace

    from bll.formats import rules_window as rw

    mine_row = SimpleNamespace(owner="czzs", extra={})
    shared_row = SimpleNamespace(owner="", extra={})
    program = SimpleNamespace(owner="", extra={"enforce": "program"})
    assert rw.first_tab("czzs") == "mine" and rw.first_tab("") == "shared"
    assert rw.can_add(tab="mine", me="czzs", offline=False) and rw.can_add(tab="shared", me="", offline=False)
    assert not rw.can_add(tab="mine", me="", offline=False), "没登录存不了个人规则"
    assert not rw.can_add(tab="shared", me="czzs", offline=True), "连不上公司库只能看"
    assert rw.editable(None, tab="shared", me="czzs", offline=False)
    assert rw.editable(mine_row, tab="mine", me="czzs", offline=False)
    assert rw.editable(shared_row, tab="shared", me="czzs", offline=False), "2026-10-17 公司共享的也能改"
    assert not rw.editable(program, tab="shared", me="czzs", offline=False), "程序执行的规则只读"
    assert not rw.editable(shared_row, tab="mine", me="czzs", offline=False)
    assert not rw.editable(mine_row, tab="mine", me="czzs", offline=True)
