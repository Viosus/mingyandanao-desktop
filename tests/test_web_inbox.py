# -*- coding: utf-8 -*-
"""网页版 AI 收件箱（2026-10-27 网页版第 7 期）：资源页卡片的状态片、检索栏「收件状态」、文件夹里「AI收件箱」页签、
检查项窗、一句话写规则、跳回原件，与后台那一轮（`web/server/inbox.InboxHub`）。

摆什么、写什么、那一句怎么说都是电脑版同一份（`bll/inbox/view` / `actions` / `custom_items` / `board`）——这里钉的是：
路由交出去的就是那一份；写完当场零模型重算、记更改记录；只看已确认的账号看不见别的单；后台那一轮跑的是电脑版那一份 `Pass`、
绑「这一家厂后台」的上下文。零联网、零真模型（conftest 的会话级兜底）。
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


def _logged_in(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def _wait_job(app, job_id, owner="jxqc|czzs", timeout=20.0):
    deadline = time.time() + timeout
    jobs = app.state.brain.jobs
    while time.time() < deadline:
        job = jobs.get(job_id, owner)
        if job is not None and job.state in ("done", "error", "stopped"):
            return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


def _seed() -> dict:
    """两单：A（标过信息收集完全，有一份合同、没上云）、B（信息收集中，空文件夹）。"""
    from bll.store import db

    conn = db.connect()
    ids: dict = {}
    for key, no, customer, status in (("A", "JX260910001", "山东冠鲁玻璃", "complete"),
                                      ("B", "JX260805001", "别家", "collecting")):
        ids[key] = int(conn.execute("INSERT INTO orders(order_no, customer, project_name, order_date, status)"
                                    " VALUES(?,?,?,?,?)", (no, customer, "项目" + key, "2026-09-10", status)).lastrowid)
    ids["f"] = int(conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind) VALUES(?,?,?,?,?)",
                                (ids["A"], "a" * 64, "C:/资料/合同.xls", "xls", "contract")).lastrowid)
    conn.execute("INSERT INTO contracts(order_id, file_id, customer, order_date, requirements_text) VALUES(?,?,?,?,?)",
                 (ids["A"], ids["f"], "山东冠鲁玻璃有限公司", "2026.9.10", "1、精磨四边\n2、客户自提"))
    conn.commit()
    conn.close()
    return ids


@pytest.fixture
def seeded():
    app, fake = testing.make_app()
    fake.users["czwds"] = testing.FakeUser("pw", limits=("orders.confirmed_only",))
    return app, fake, _seed()


def _item(tab: dict, key: str) -> dict:
    for g in tab["groups"]:
        for it in g.get("items") or ():
            if it["key"] == key:
                return it
    raise AssertionError(f"页签上没有 {key}")


def _logs(action: str) -> list:
    from bll.store import db

    conn = db.connect()
    try:
        return [tuple(r) for r in conn.execute("SELECT action, field, new_value FROM change_log WHERE action = ?"
                                               " ORDER BY id", (action,))]
    finally:
        conn.close()


# ---------------------------------------------------------------- 页签：摆的就是 view.payload

def test_the_tab_is_the_same_payload_the_desktop_tree_is_built_from(seeded):
    from bll.inbox import actions, view

    app, _fake, ids = seeded
    client, _h = _logged_in(app)
    with client:
        folder = client.get(f"/api/resources/folder/{ids['A']}").json()
        assert [t["key"] for t in folder["tabs"]] == ["files", "summary", "log", "inbox", "final", "outsource", "rebate"]
        tab = client.get(f"/api/inbox/{ids['A']}", params={"fresh": 1}).json()
    res, _change = actions.evaluate_now(ids["A"])
    want = view.payload(res)
    assert tab["summary"] == want["summary"] and tab["columns"] == ["项", "值", "从哪来"]
    # 「说明」那一组第一次核对时可能多一句（认出的客户名建了档，`customer_link`），只比别的几组
    assert [g["title"] for g in tab["groups"] if g["kind"] != "notes"] == \
        [g["title"] for g in want["groups"] if g["kind"] != "notes"]
    rebate = _item(tab, "rebate")
    assert rebate["value"] == "未提供" and rebate["choice"]["missing"] is True
    assert [o["label"] for o in rebate["options"]] == ["是", "否"], "下拉上的名字去掉问卷上那半句"
    assert [m["key"] for m in rebate["menu"]][:1] == ["fill"]
    assert app.state.brain.inbox.result(ids["A"]) is not None, "进页签那一下记进这一家厂那一份"


def test_a_confirmed_only_account_cannot_reach_a_hidden_order(seeded):
    app, _fake, ids = seeded
    client, h = _logged_in(app, "czwds")
    with client:
        assert client.get(f"/api/inbox/{ids['B']}").status_code == 404
        assert client.post(f"/api/inbox/{ids['B']}/answer", json={"key": "rebate", "value": "否"},
                           headers=h).status_code == 404
        assert client.get(f"/api/inbox/{ids['A']}").status_code == 200


# ---------------------------------------------------------------- 补答 / 下拉直接选

def test_filling_an_item_writes_the_cell_and_re_evaluates_on_the_spot(seeded):
    app, _fake, ids = seeded
    client, h = _logged_in(app)
    with client:
        client.get(f"/api/inbox/{ids['A']}", params={"fresh": 1})
        got = client.post(f"/api/inbox/{ids['A']}/answer", json={"key": "salesman", "action": "fill", "value": "张三"},
                          headers=h).json()
        assert got["result"] == "已记下「业务员姓名」：张三" and got["ok"]
        assert _item(got, "salesman")["status"] == "manual"
        assert ("inbox_answer", "业务员姓名", "张三") in _logs("inbox_answer")
        # 撤回
        back = client.post(f"/api/inbox/{ids['A']}/answer", json={"key": "salesman", "action": "clear"},
                           headers=h).json()
        assert back["result"] == "已撤回「业务员姓名」"
        assert client.post(f"/api/inbox/{ids['A']}/answer", json={"key": "salesman", "action": "boom"},
                           headers=h).status_code == 400


def test_choosing_an_option_fills_or_opens_the_small_window(seeded):
    app, _fake, ids = seeded
    client, h = _logged_in(app)
    with client:
        client.get(f"/api/inbox/{ids['A']}", params={"fresh": 1})
        plain = client.post(f"/api/inbox/{ids['A']}/choose", json={"key": "rebate", "option": "否"}, headers=h).json()
        assert plain["result"] == "已记下「是否有返利」：否" and "dialog" not in plain
        window = client.post(f"/api/inbox/{ids['A']}/choose", json={"key": "raw_glass", "option": "是"},
                             headers=h).json()
        dlg = window["dialog"]
        assert dlg["key"] == "raw_glass" and dlg["detail"] == ["是"] and dlg["preset"] == ""
        assert dlg["title"] == "填写：原片要求"
        saved = client.post(f"/api/inbox/{ids['A']}/answers", json={"picks": {"raw_glass": ["是", "信义"]}},
                            headers=h).json()
        assert saved["result"] == "已记下「原片要求：是：信义」"
        assert client.post(f"/api/inbox/{ids['A']}/choose", json={"key": "nope", "option": "否"},
                           headers=h).status_code == 404


def test_excusing_once_goes_through_the_same_gate_and_sentence(seeded):
    from bll.inbox import actions

    app, _fake, ids = seeded
    client, h = _logged_in(app)
    with client:
        client.get(f"/api/inbox/{ids['A']}", params={"fresh": 1})
        info = client.get(f"/api/inbox/{ids['A']}/excuse/rebate").json()
        assert info["title"] == "不算缺：是否有返利" and info["customer"]
        shown = app.state.brain.inbox.result(ids["A"])
        ok, half, why = actions.waivable(shown, "rebate")
        got = client.post(f"/api/inbox/{ids['A']}/excuse/rebate", json={"mode": "once", "why": "不谈返利"},
                          headers=h).json()
    if ok:
        assert got["result"].startswith(("已标「是否有返利」这一单", "已记下「是否有返利」这一单不算缺"))
    else:
        assert got["result"] == f"「是否有返利」没标不算缺：{why}"


def test_the_rule_preview_composes_the_rule_text_and_the_trial(seeded):
    app, _fake, ids = seeded
    client, h = _logged_in(app)
    with client:
        client.get(f"/api/inbox/{ids['A']}", params={"fresh": 1})
        info = client.get(f"/api/inbox/{ids['A']}/excuse/rebate").json()
        if not info["allow_rule"]:
            pytest.skip("这一项交不了规则（开关或处理）")
        empty = client.post(f"/api/inbox/{ids['A']}/excuse/rebate/preview", json={"mode": "rule"}, headers=h).json()
        assert empty == {"text": "", "trial": [], "problems": [], "ready": False}, "范围没选：什么都不拼"
        body = {"mode": "rule", "scope": "all", "action": info["actions"][0]["key"], "why": "这一家不谈返利"}
        got = client.post(f"/api/inbox/{ids['A']}/excuse/rebate/preview", json=body, headers=h).json()
        assert "收件规则" in got["text"] and got["trial"]


def test_followup_copies_the_same_sentence_as_the_desktop(seeded):
    from bll.inbox import view

    app, _fake, ids = seeded
    client, _h = _logged_in(app)
    with client:
        client.get(f"/api/inbox/{ids['A']}", params={"fresh": 1})
        got = client.get(f"/api/inbox/{ids['A']}/followup").json()
    text, said = view.followup(app.state.brain.inbox.result(ids["A"]))
    assert got == {"text": text, "result": said} and said == "追问清单已复制"


def test_locate_says_not_uploaded_for_a_file_that_is_not_on_the_cloud(seeded):
    app, _fake, ids = seeded
    client, h = _logged_in(app)
    with client:
        got = client.post("/api/inbox-locate", json={"file_id": ids["f"], "quote": "精磨四边"}, headers=h)
    assert got.status_code == 404 and got.json()["detail"] == "这份文件还没上云，网页上取不到。"


def test_a_sentence_draft_runs_as_a_job_and_an_unknown_token_is_refused(seeded):
    app, _fake, ids = seeded
    client, h = _logged_in(app)
    with client:
        client.get(f"/api/inbox/{ids['A']}", params={"fresh": 1})
        assert client.post(f"/api/inbox/{ids['A']}/say", json={"text": " "}, headers=h).status_code == 400
        job = client.post(f"/api/inbox/{ids['A']}/say", json={"text": "封胶没收到不算缺"}, headers=h).json()["job"]
        done = _wait_job(app, job)
        assert done.state == "done" and isinstance(done.result["lines"], list)
        assert client.post(f"/api/inbox/{ids['A']}/say/commit", json={"token": "nope"}, headers=h).status_code == 404


# ---------------------------------------------------------------- 资源页：状态片、收件状态筛 / 排

def test_cards_carry_the_chip_and_the_inbox_filter_and_sort_follow_it(seeded):
    from bll.widgets import card_text

    app, _fake, ids = seeded
    client, _h = _logged_in(app)
    with client:
        client.get(f"/api/inbox/{ids['A']}", params={"fresh": 1})
        got = client.get("/api/resources/orders").json()
        assert [s["key"] for s in got["sorts"]] == ["order_date", "updated", "order_no", "inbox"]
        assert got["inbox_groups"][0] == {"key": "", "label": "全部收件状态"}
        assert set(got["chip_colors"]) == set(card_text.INBOX_COLORS)
        assert got["chip_colors"]["alarm"] == ["--state-error", "--state-errorSoft", 255]
        card = next(c for c in got["cards"] if c.get("key") == ids["A"])
        chip, level, tip = app.state.brain.inbox.chip(ids["A"])
        assert (card["status"], card["status_level"]) == (chip, level) and chip
        # 2026-11-08 起状态片缩成角标挂在文件夹右上角：角标字由服务端给（同电脑版 / 手机，三端一张表）
        assert card["corner"] == card_text.inbox_badge(chip, level) and card["corner"]
        row = next(r for r in got["rows"] if r["id"] == ids["A"])
        assert row["tip"] == tip
        group = card_text.inbox_group(level)
        only = client.get("/api/resources/orders", params={"inbox": group}).json()
        assert [r["id"] for r in only["rows"]] == [ids["A"]]
        assert only["filter_note"] == f"按 收件状态「{card_text.inbox_group_name(group)}」 筛选"
        pending = client.get("/api/resources/orders", params={"inbox": "pending"}).json()
        assert [r["id"] for r in pending["rows"]] == [ids["B"]], "还没核对的那一单"
        by_inbox = client.get("/api/resources/orders", params={"sort": "inbox"}).json()
        assert any(c["kind"] == "header" and c["title"] for c in by_inbox["cards"])


# ---------------------------------------------------------------- 后台那一轮：电脑版那一份 Pass

def test_the_background_pass_is_the_desktop_one_bound_to_the_factory_context(seeded, monkeypatch):
    from bll import context
    from bll.inbox import board
    from web.server.inbox import ACTOR, InboxHub

    app, _fake, ids = seeded
    seen: list = []
    real = board.Pass._work

    def spy(self, conn):
        ctx = context.current()
        seen.append((ctx.actor_text(), ctx.username, bool(getattr(ctx.identity, "authenticated", True))))
        return real(self, conn)

    monkeypatch.setattr(board.Pass, "_work", spy)
    hub = InboxHub(company="jxqc", auto=True, sync=True)
    before = hub.version
    hub.scan([ids["A"], ids["B"]])
    assert seen == [(ACTOR, "", True)], "没有登录账号、更改记录写「AI收件箱@网页」；身份是本厂后台（过得了公司库闸门）"
    assert hub.result(ids["A"]) is not None and hub.result(ids["B"]) is not None
    assert hub.version > before and not hub.is_busy()
    assert hub.chip(ids["A"])[0]
    # 关着就一条线程都不起
    off = InboxHub(company="jxqc", auto=False)
    off.scan([ids["A"]])
    off.recheck(ids["A"])
    assert off.result(ids["A"]) is None and not off.is_busy()


def test_the_background_identity_gets_through_the_company_db_gate():
    """线上连的是公司 MySQL：后台那一轮绑的身份要过得了连公司库那道闸门（2026-11-23，手机「审几个文件」读完只回
    「这台机器还没登录过公司账号，公司数据库要登录之后才能连」——原先绑的是 via=cache 的未登录身份，每一轮一开库就被拦；
    测试连 SQLite 不过闸门，所以这里直接问闸门）。同时它仍然没有账号名、没有维护权限、不受限制。"""
    from bll import context
    from bll.auth import caps, features, limits
    from bll.auth.service import Identity
    from bll.context import RequestContext
    from bll.store import db
    from web.server.inbox import ACTOR, InboxHub

    ctx = InboxHub(company="jxqc", auto=False)._system_context()
    with context.bind(ctx):
        assert db.company_db_login_gate({"engine": "mysql"}) == "", "本厂后台连得上本厂的公司库"
        who = context.current()
        assert who.username == "" and who.actor_text() == ACTOR and who.server_id == "jxqc"
        assert not caps.has(caps.KB_EDIT) and not caps.has(caps.RULES_EDIT), "没有维护权限"
        assert not limits.confirmed_only() and limits.scope_people() is None, "不受「只看已确认」与文件夹范围限制"
        assert not features.restricted(), "没有岗位限制"
    # 对照：真「未登录」的身份照旧被拦（闸门本身没放宽）
    anonymous = RequestContext(identity=Identity(username="", membership="basic", via="cache"), actor=ACTOR)
    with context.bind(anonymous):
        assert db.company_db_login_gate({"engine": "mysql"}) != ""


def test_the_web_app_keeps_the_background_off_in_tests(seeded):
    app, _fake, _ids = seeded
    assert app.state.brain.inbox.auto is False


# ---------------------------------------------------------------- 检查项窗

def test_items_window_lists_buttons_and_adds_an_item_through_the_rules_center(seeded):
    from bll.inbox import custom_items as ci

    app, _fake, _ids = seeded
    client, h = _logged_in(app)
    with client:
        got = client.get("/api/inbox-items").json()
        assert got["columns"] == list(ci.ITEM_COLUMNS) and got["rows"]
        first = got["rows"][0]
        btn = client.post("/api/inbox-items/buttons", json={"keys": [first["key"]]}, headers=h).json()
        assert btn["edit"] is False and btn["stop"] is True, "随程序发的：能停、不能改"
        check = client.post("/api/inbox-items/check", json={"label": "付款方式", "kind": "choice",
                                                           "options": ["现金", "转账"], "when": "process",
                                                           "picked": []}, headers=h).json()
        assert ci.NO_OPTION_PICKED in check["problems"] and check["can_save"] is False
        saved = client.post("/api/inbox-items", json={"label": "付款方式", "kind": "choice", "options": ["现金", "转账"],
                                                     "reason": "要看付款"}, headers=h).json()
        assert saved["ok"] and any(r["values"][0] == "付款方式" for r in saved["rows"])
        own = next(r for r in saved["rows"] if r["values"][0] == "付款方式")
        assert own["custom"] and own["ref"].startswith("rule:")
