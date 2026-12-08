# -*- coding: utf-8 -*-
"""网页版明言AI（2026-10-27 网页版第 4 期）。模型一律是脚本化的假实现（monkeypatch `chat_service.chat`），零联网。

钉的是：
- 对话按人分（`bll/ai/chat_owner`，2026-12-08 起主人记在公司库、两端同一份）：网页上张三建的对话李四看不见、删不掉，
  AI 的「列对话 / 删对话」也只认自己的；单机模式（用例里没绑上下文的电脑版）不筛；
- 一轮是一件后台任务，事件转成 `chat`（分片、工具条、确认卡、跳页、文件、done），不撞任务器自己的 done / error；
- 确认卡（铁律 2）：写操作挂起、卡片只摆数据那几行与参数原值，点了确认才执行；卡片作废照实说；
- 界面动作在同一件任务里接着答（「已转到「X」页。」回给模型），浏览器收到 navigate；
- 放进对话的文件：判读是电脑版那一句、让 AI 读之后记进这个对话的文件名单、下一句交给模型当缺省；
- 依据表这类没登记的产物按号取，别人取不到；维护口令没配置照说；工作模式建、换、删。
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from web.server import testing  # noqa: E402

HTTPS = "https://testserver"
OWNERS = ("jxqc|czzs", "jxqc|czls")


def _app():
    fake = testing.FakeGlassAuth(users={"czzs": testing.FakeUser("pw", name="张三"),
                                        "czls": testing.FakeUser("pw", name="李四")})
    app, _fake = testing.make_app(fake)
    return app


def _logged_in(app, username="czzs"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, "pw")
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def _wait_job(app, job_id, timeout=20.0):
    deadline = time.time() + timeout
    jobs = app.state.brain.jobs
    while time.time() < deadline:
        for owner in OWNERS:
            job = jobs.get(job_id, owner)
            if job is not None and job.state in ("done", "error", "stopped"):
                return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


def _chat_events(job):
    return [e["data"] for e in job.events if e["event"] == "chat"]


def scripted(responses, seen=None):
    """按顺序吐 ChatResult 的假模型；`seen` 收每一次交给模型的 messages。"""
    queue = list(responses)

    def fake(messages, **kwargs):
        if seen is not None:
            seen.append(messages)
        cb = kwargs.get("stream_cb")
        result = queue.pop(0)
        if cb and result.content:
            cb(result.content)
        return result

    return fake


@pytest.fixture
def app():
    return _app()


def _new_session(client, h, mode="normal"):
    got = client.post("/api/chat/sessions", json={"mode": mode}, headers=h)
    assert got.status_code == 200, got.text
    return got.json()["id"]


def _send(app, client, h, sid, text):
    got = client.post(f"/api/chat/sessions/{sid}/turns", json={"text": text}, headers=h)
    assert got.status_code == 200, got.text
    return _wait_job(app, got.json()["job_id"])


def test_meta_carries_the_desktop_words(app):
    from bll.widgets import chat_text

    client, _h = _logged_in(app)
    with client:
        got = client.get("/api/chat/meta").json()
        # 确认卡与工具条上逐件那几行先摆几条、一次补几条：与电脑版同一份限值（2026-12-06）
        assert (got["lines_shown"], got["lines_page"]) == (chat_text.LINES_SHOWN, chat_text.LINES_PAGE) == (8, 300)
    assert got["greeting"] == chat_text.GREETING
    assert got["examples"] == list(chat_text.EXAMPLE_QUESTIONS)
    assert got["history_turns"] == chat_text.history_render_turns()
    assert got["maintenance_ready"] is False


def test_sessions_are_per_person_on_both_ends(app):
    from bll.ai.chat_service import _sessions
    from bll.store import db

    a, ha = _logged_in(app, "czzs")
    b, hb = _logged_in(app, "czls")
    with a, b:
        sa = _new_session(a, ha)
        sb = _new_session(b, hb)
        mine = [s["id"] for s in a.get("/api/chat/sessions").json()["sessions"]]
        theirs = [s["id"] for s in b.get("/api/chat/sessions").json()["sessions"]]
        assert mine == [sa] and theirs == [sb]
        assert b.get(f"/api/chat/sessions/{sa}").status_code == 404
        assert b.delete(f"/api/chat/sessions/{sa}", headers=hb).status_code == 404
        assert b.post(f"/api/chat/sessions/{sa}/turns", json={"text": "你好"}, headers=hb).status_code == 404
    conn = db.connect()
    try:
        # 没绑上下文 = 电脑版；这一套用例开着账号系统、电脑版这边没登录：谁的都不是（2026-12-08 起电脑版同样按主人筛）
        assert {r["id"] for r in _sessions(conn)} & {sa, sb} == set()
    finally:
        conn.close()


def test_ai_tools_only_see_and_delete_your_own_sessions(app):
    from bll import context
    from bll.ai import chat_owner, library_tools
    from bll.ai.chat_service import delete_session_rows
    from bll.store import db

    a, ha = _logged_in(app, "czzs")
    b, hb = _logged_in(app, "czls")
    with a, b:
        sa = _new_session(a, ha)
        sb = _new_session(b, hb)
    from bll.auth.service import Identity

    ctx_b = context.RequestContext(identity=Identity(username="czls", membership="pro", via="cloud", server_id="jxqc"))
    conn = db.connect()
    try:
        with context.bind(ctx_b):
            listed = json.loads(library_tools.sessions_list(conn, {}))["对话"]
            assert [r["session_id"] for r in listed] == [sb]
            brief = library_tools.brief_chat_session_delete(conn, {"session_ids": [sa]})
            assert "没有会删掉的" in brief.said, "别人的对话不摆名字、不说会删"
            assert list(brief.lines) == [f"没查到，不会动：编号 {sa}"]
            assert delete_session_rows(conn, sa) == "这个对话已经不在了。"
            assert chat_owner.allows(sb, conn) and not chat_owner.allows(sa, conn)
        assert conn.execute("SELECT COUNT(*) FROM chat_sessions WHERE id = ?", (sa,)).fetchone()[0] == 1
        # 没绑上下文 = 电脑版，这一套用例开着账号系统、电脑版没登录：一个都不是他的（单机模式才不筛，见 test_user_isolation_1208）
        assert chat_owner.visible_ids(conn) == set() and not chat_owner.allows(sa, conn)
    finally:
        conn.close()


def test_a_plain_turn_streams_and_saves_and_names_the_session(app, monkeypatch):
    import bll.ai.chat_service as cs
    from bll.ai.llm_client import ChatResult

    monkeypatch.setattr(cs, "chat", scripted([ChatResult(content="你好，来源见 https://example.com/a。")]))
    client, h = _logged_in(app)
    with client:
        sid = _new_session(client, h)
        job = _send(app, client, h, sid, "冠鲁那一单的交期是哪天，帮我查一下")
        assert job.state == "done" and job.result["state"] == "done"
        kinds = [e["k"] for e in _chat_events(job)]
        assert "chunk" in kinds and kinds[-1] == "done"
        done = _chat_events(job)[-1]
        assert {"t": "url", "v": "https://example.com/a"} in done["parts"]
        assert done["parts"][-1] == {"t": "text", "v": "。"}
        assert not any(e["event"] in ("done", "error") and e["data"].get("k") for e in job.events)
        detail = client.get(f"/api/chat/sessions/{sid}").json()
        assert [t["role"] for t in detail["history"]] == ["user", "assistant"]
        assert detail["title"] == "冠鲁那一单的交期是哪天，帮我查一下"[:20]
        listed = client.get("/api/chat/sessions").json()["sessions"]
        assert listed[0]["label"] == detail["title"]


def _with_customers(*names):
    from bll.store import db
    from bll.store.customers import create_customer

    conn = db.connect()
    for name in names:
        create_customer(conn, name, {"phone": "0533-1"})
    conn.close()


def _phones():
    from bll.store import db

    conn = db.connect()
    rows = {r["name"]: r["phone"] for r in conn.execute("SELECT name, phone FROM customers")}
    conn.close()
    return rows


def test_write_tools_wait_for_the_card_and_run_only_when_confirmed(app, monkeypatch):
    """改已有的东西要确认卡（铁律 2）。2026-11-05 起新增类直接做，这里换成改一家已有客户的电话。"""
    import bll.ai.chat_service as cs
    from bll.ai.llm_client import ChatResult, ToolCall

    _with_customers("冠鲁玻璃")
    args = json.dumps({"customer": "冠鲁玻璃", "fields": {"phone": "0533-2"}}, ensure_ascii=False)
    monkeypatch.setattr(cs, "chat", scripted([
        ChatResult(tool_calls=[ToolCall("c1", "update_customer_info", args)]),
        ChatResult(content="改好了"),
    ]))
    client, h = _logged_in(app)
    with client:
        sid = _new_session(client, h)
        job = _send(app, client, h, sid, "把冠鲁的电话改成 0533-2")
        assert job.result["state"] == "confirm"
        card = job.result["card"]
        assert card["zh"] and card["name"] == "update_customer_info"
        assert "0533-2" in card["arguments"]
        assert [it["call_id"] for it in card["items"]] == ["c1"]
        # 2026-12-06：卡上是程序拼的那一句与逐项「中文名：值」（`brief`），标题是这一次动作的名字；
        # 参数原值一字不差（上面那一条），浏览器把它收在「展开原始参数」后面
        assert card["title"] == "改客户资料" == card["brief"]["title"]
        assert card["brief"]["said"] == "把客户资料里「冠鲁玻璃」的联系电话从 0533-1 改成 0533-2。"
        assert card["brief"]["rows"] and all(set(r) <= {"name", "value", "full"} for r in card["brief"]["rows"])
        assert "customer" not in json.dumps(card["brief"], ensure_ascii=False), "面上不摆参数的英文名"
        assert card["items"][0]["brief"] == card["brief"] and card["items"][0]["title"] == card["title"]
        # `facts` 留给还没刷新的老页面：那一句 + 逐项行的纯文字
        facts = card["facts"].splitlines()
        assert facts[0] == card["brief"]["said"]
        assert facts[1:] == [f"{r['name']}：{r['value']}" for r in card["brief"]["rows"]]
        assert client.get(f"/api/chat/sessions/{sid}").json()["card"]["name"] == "update_customer_info"
        assert _phones()["冠鲁玻璃"] == "0533-1"
        refused = client.post(f"/api/chat/sessions/{sid}/turns", json={"text": "再来一句"}, headers=h)
        assert refused.status_code == 400 and refused.json()["detail"] == "还有一项写操作没确认，没发出去。"
        got = client.post(f"/api/chat/sessions/{sid}/confirm", json={"approved": True}, headers=h)
        job2 = _wait_job(app, got.json()["job_id"])
        assert job2.result["state"] == "done" and job2.result["wrote"]
        assert _chat_events(job2)[-1] == {"k": "done", "text": "改好了", "parts": [{"t": "text", "v": "改好了"}]}
        assert _phones()["冠鲁玻璃"] == "0533-2"
        # 重开对话：存档里带着那一句的工具条照样摆那一句与结果（`wrote`），参数原值不截
        tools = [t for turn in client.get(f"/api/chat/sessions/{sid}").json()["history"] for t in (turn["tools"] or [])]
        kept = next(t for t in tools if t["name"] == "update_customer_info")
        assert kept["brief"]["said"] == card["brief"]["said"] and kept["title"] == "改客户资料"
        assert kept["wrote"] is True and kept["result"] and "0533-2" in kept["arguments"]
        stale = client.post(f"/api/chat/sessions/{sid}/confirm", json={"approved": True}, headers=h)
        assert stale.status_code == 400 and stale.json()["detail"] == "这一轮已经不在了，确认卡作废了。"


def test_several_changes_share_one_card_and_unticked_ones_are_skipped(app, monkeypatch):
    """几项要确认的写操作合成一张卡（`card.items`），浏览器交回勾掉的那几项（`skip`）；新增类直接做、工具条带 `wrote`。"""
    import bll.ai.chat_service as cs
    from bll.ai.llm_client import ChatResult, ToolCall

    _with_customers("冠鲁玻璃", "米兰之窗")
    a = json.dumps({"customer": "冠鲁玻璃", "fields": {"phone": "0533-2"}}, ensure_ascii=False)
    b = json.dumps({"customer": "米兰之窗", "fields": {"phone": "0311-9"}}, ensure_ascii=False)
    new = json.dumps({"customer": "青岛沐鑫"}, ensure_ascii=False)
    monkeypatch.setattr(cs, "chat", scripted([
        ChatResult(tool_calls=[ToolCall("c1", "update_customer_info", a), ToolCall("c2", "update_customer_info", new),
                               ToolCall("c3", "update_customer_info", b)]),
        ChatResult(content="好了"),
    ]))
    client, h = _logged_in(app)
    with client:
        sid = _new_session(client, h)
        job = _send(app, client, h, sid, "改两家电话、加一家")
        card = job.result["card"]
        assert [it["call_id"] for it in card["items"]] == ["c1", "c3"]
        assert all(it["zh"] for it in card["items"])
        said = [it["brief"]["said"] for it in card["items"]]
        assert "冠鲁玻璃" in said[0] and "0533-2" in said[0] and "米兰之窗" in said[1] and "0311-9" in said[1], said
        assert [it["title"] for it in card["items"]] == ["改客户资料", "改客户资料"]
        got = client.post(f"/api/chat/sessions/{sid}/confirm", json={"approved": True, "skip": ["c3"]}, headers=h)
        job2 = _wait_job(app, got.json()["job_id"])
        assert job2.result["state"] == "done"
        phones = _phones()
        assert phones["冠鲁玻璃"] == "0533-2" and phones["米兰之窗"] == "0533-1" and "青岛沐鑫" in phones
        events = _chat_events(job2)
        wrote = [e for e in events if e["k"] == "tool_call"]
        assert [e["wrote"] for e in wrote] == [True], "新建那一项没弹卡，工具条带 wrote"
        assert wrote[0]["title"] == "新建客户资料" and "青岛沐鑫" in wrote[0]["brief"]["said"], "那一句随 tool_call 就到"
        results = [e for e in events if e["k"] == "tool_result"]
        assert [e["cancelled"] for e in results] == [False, False, True]
        assert events.index(wrote[0]) < min(events.index(e) for e in results if e["name"] == "update_customer_info"
                                            and not e["cancelled"] and "青岛沐鑫" in e["result"]), "那一句先于结果"


def test_page_jumps_go_to_the_browser_and_the_turn_carries_on(app, monkeypatch):
    import bll.ai.chat_service as cs
    from bll.ai.llm_client import ChatResult, ToolCall

    monkeypatch.setattr(cs, "chat", scripted([
        ChatResult(tool_calls=[ToolCall("c1", "open_page", json.dumps({"page": "check"}))]),
        ChatResult(content="已经带你到核对页了"),
    ]))
    client, h = _logged_in(app)
    with client:
        sid = _new_session(client, h)
        job = _send(app, client, h, sid, "带我去核对页")
        assert job.result["state"] == "done"
        nav = [e for e in _chat_events(job) if e["k"] == "navigate"]
        assert nav == [{"k": "navigate", "page": "check", "params": {}}]
        results = [e for e in _chat_events(job) if e["k"] == "tool_result"]
        assert results[-1]["result"] == "已转到「核对」页。"
        history = client.get(f"/api/chat/sessions/{sid}").json()["history"]
        assert history[-1]["tools"][0]["result"] == "已转到「核对」页。"


def test_stop_reads_the_job_on_this_thread():
    from web.server import chat as hub_mod

    class _Job:
        def __init__(self, stop):
            self._stop = stop

        def should_stop(self):
            return self._stop

    assert hub_mod._stopped() is False                       # noqa: SLF001
    token = hub_mod._JOB.set(_Job(True))                     # noqa: SLF001
    try:
        assert hub_mod._stopped() is True                    # noqa: SLF001
    finally:
        hub_mod._JOB.reset(token)                            # noqa: SLF001
    hub = hub_mod.ChatHub()
    assert hub.get("jxqc|a").service is not hub.get("jxqc|b").service
    assert hub.get("jxqc|a").service is hub.get("jxqc|a").service


def test_files_put_into_the_chat_are_described_registered_and_given_to_the_model(app, monkeypatch):
    import bll.ai.chat_service as cs
    from bll.ai.llm_client import ChatResult
    from bll.widgets import chat_text

    client, h = _logged_in(app)
    with client:
        sid = _new_session(client, h)
        tok = client.post("/api/uploads", params={"name": "冠鲁料单.txt"}, content="BL-1 1200x800 2".encode("utf-8"),
                          headers=h).json()["token"]
        desc = client.post("/api/chat/describe", json={"token": tok}, headers=h).json()
        assert desc["name"] == "冠鲁料单.txt"
        assert desc["detail"].startswith(chat_text.FMT_ZH["text"])
        got = client.post(f"/api/chat/sessions/{sid}/files", json={"token": tok, "action": "register"}, headers=h)
        job = _wait_job(app, got.json()["job_id"])
        assert job.state == "done", job.error
        fid = job.result["file_id"]
        assert job.result["ok"] and f"文件编号 #{fid}。" in job.result["result"]
        files = client.get(f"/api/chat/sessions/{sid}").json()["files"]
        assert [f["file_id"] for f in files] == [fid]
        seen: list = []
        monkeypatch.setattr(cs, "chat", scripted([ChatResult(content="读了")], seen))
        _send(app, client, h, sid, "看看这份")
        prompt = "\n".join(str(m.get("content") or "") for m in seen[0])
        assert "冠鲁料单.txt" in prompt and str(fid) in prompt
        put = client.put(f"/api/chat/sessions/{sid}/files/{fid}/pages", json={"pages": [2, 0, 2], "page_total": 5},
                         headers=h).json()
        assert put["files"][0]["pages"] == [0, 2] and put["files"][0]["page_total"] == 5


def test_library_files_go_straight_into_the_chat(app):
    import hashlib

    from bll.store import db

    conn = db.connect()
    fid = conn.execute("INSERT INTO files(sha256, src_path, doc_kind) VALUES(?,?,?)",
                       (hashlib.sha256(b"x").hexdigest(), "", "material_list")).lastrowid
    conn.commit()
    conn.close()
    client, h = _logged_in(app)
    with client:
        sid = _new_session(client, h)
        got = client.post(f"/api/chat/sessions/{sid}/library", json={"files": [{"id": fid, "name": "x"}]}, headers=h)
        assert got.status_code == 200, got.text
        assert [f["file_id"] for f in got.json()["files"]] == [fid]
        assert got.json()["result"].startswith("已放进对话：")


def test_parse_with_nothing_parsed_has_no_relay(app):
    client, h = _logged_in(app)
    with client:
        sid = _new_session(client, h)
        tok = client.post("/api/uploads", params={"name": "随手记.txt"}, content="随便写的".encode("utf-8"),
                          headers=h).json()["token"]
        got = client.post(f"/api/chat/sessions/{sid}/files", json={"token": tok, "action": "parse", "where": "none"},
                          headers=h)
        job = _wait_job(app, got.json()["job_id"])
        assert job.state == "done", job.error
        assert job.result["pipeline"] is None
        bad = client.post(f"/api/chat/sessions/{sid}/files", json={"token": tok, "action": "eat"}, headers=h)
        assert bad.status_code == 400


def test_products_without_a_file_id_are_fetched_by_token_and_only_by_their_owner(app, tmp_path):
    from bll.config import data_path
    from web.server import chat as hub_mod

    path = Path(data_path("cache", "chat_evidence", "依据_测试.xlsx"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"PK\x03\x04fake")
    a, _ha = _logged_in(app, "czzs")
    b, _hb = _logged_in(app, "czls")
    hub = app.state.brain.chats
    uc = hub.get("jxqc|czzs")

    class _Job:
        def __init__(self):
            self.events = []

        def emit(self, kind, data):
            self.events.append((kind, data))

    job = _Job()
    relay = hub_mod.Relay(job, uc, 1)
    relay("file_ready", {"file_id": None, "name": path.name, "path": str(path), "note": ""})
    token = job.events[-1][1]["token"]
    assert token and job.events[-1][1]["file_id"] is None
    with a, b:
        assert a.get(f"/api/chat/files/{token}").content == b"PK\x03\x04fake"
        assert b.get(f"/api/chat/files/{token}").status_code == 404
    uc.files["outside"] = str(tmp_path / "x.txt")
    (tmp_path / "x.txt").write_text("x", encoding="utf-8")
    assert hub_mod.product_path(uc, "outside") is None


def test_maintenance_without_a_passphrase_is_refused(app):
    client, h = _logged_in(app)
    with client:
        sid = _new_session(client, h)
        got = client.put(f"/api/chat/sessions/{sid}/mode", json={"mode": "maintenance", "passphrase": "x"}, headers=h)
        assert got.status_code == 400 and got.json()["detail"] == "还没有配置维护口令，没切换到维护模式。"
        new = client.post("/api/chat/sessions", json={"mode": "maintenance"}, headers=h).json()
        assert new["mode"] == "normal"


def test_work_modes_save_switch_and_delete(app):
    client, h = _logged_in(app)
    with client:
        sid = _new_session(client, h)
        saved = client.post("/api/chat/modes", json={"name": "查单子", "instructions": "只查不改", "groups": [],
                                                      "strong": False, "shared": False}, headers=h).json()
        assert saved["ok"], saved
        custom = [m for m in saved["modes"] if not m["builtin"]]
        assert custom and custom[0]["name"] == "查单子" and custom[0]["can_change"]
        key = custom[0]["key"]
        sw = client.put(f"/api/chat/sessions/{sid}/mode", json={"mode": key}, headers=h).json()
        assert sw["mode"] == key and sw["result"] == "已切换到「查单子」。"
        listed = client.get("/api/chat/sessions").json()["sessions"]
        assert listed[0]["label"].startswith("查单子 · ")
        gone = client.delete(f"/api/chat/modes/{key}", headers=h).json()
        assert all(m["key"] != key for m in gone["modes"])


def test_rename_ask_delete_and_delete(app):
    client, h = _logged_in(app)
    with client:
        sid = _new_session(client, h)
        assert client.patch(f"/api/chat/sessions/{sid}", json={"title": "改个名"}, headers=h).json()["title"] == "改个名"
        ask = client.get(f"/api/chat/sessions/{sid}/ask-delete").json()["ask"]
        assert ask == "删除对话「改个名」和里面的 0 条记录？"
        said = client.delete(f"/api/chat/sessions/{sid}", headers=h).json()["result"]
        assert said == "已删除对话「改个名」，连同 0 条对话记录。"
        assert client.get(f"/api/chat/sessions/{sid}").status_code == 404


def test_ask_text_is_the_desktop_question(app):
    from bll.check import orchestrate
    from bll.store import db
    from bll.widgets.chat_text import default_question

    conn = db.connect()
    oid = conn.execute("INSERT INTO orders(order_no, customer, status) VALUES(?,?,?)",
                       ("JX260910001", "冠鲁", "complete")).lastrowid
    conn.commit()
    conn.close()
    client, h = _logged_in(app)
    with client:
        got = client.post("/api/chat/ask-text", json={"kind": "orders", "ids": [oid]}, headers=h).json()
        assert got["text"] == default_question("订单", [{"order_no": "JX260910001"}])
        assert got["text"] == "关于订单JX260910001，帮我看看有没有问题？"
        got = client.post("/api/chat/ask-text", json={"kind": "customers", "rows": [{"id": 3, "name": "冠鲁"}]},
                          headers=h).json()
        assert got["text"] == "关于客户冠鲁，帮我看看有没有问题？"
        assert client.post("/api/chat/ask-text", json={"kind": "whatever"}, headers=h).status_code == 400
        chk = [{"rule_id": "area-formula", "where": "料单 BL-1"}]
        got = client.post("/api/chat/ask-text", json={"kind": "check", "rows": chk}, headers=h).json()
        assert got["text"] == orchestrate.ask_about(chk)
        got = client.post("/api/chat/ask-text", json={"kind": "excel", "file_id": 7, "name": "料单.xlsx"},
                          headers=h).json()
        assert got["text"] == "帮我改这份表（文件编号 7，料单.xlsx）："


def test_side_context_is_the_desktop_panel(app):
    from bll.store import db

    conn = db.connect()
    conn.execute("INSERT INTO orders(order_no, customer, status) VALUES(?,?,?)", ("", "冠鲁", "complete"))
    conn.commit()
    conn.close()
    client, _h = _logged_in(app)
    with client:
        got = client.get("/api/chat/side").json()
    assert got["context"]["who"] == "冠鲁" and got["context"]["no"] == "订单号：未提供"


def test_open_order_by_keyword_lands_on_its_folder_and_unbuilt_pages_are_said(app, monkeypatch):
    import bll.ai.chat_service as cs
    from bll.ai.llm_client import ChatResult, ToolCall
    from bll.store import db

    conn = db.connect()
    oid = conn.execute("INSERT INTO orders(order_no, customer, status, project_name) VALUES(?,?,?,?)",
                       ("JX260910001", "山东冠鲁玻璃", "complete", "冠鲁A地块")).lastrowid
    conn.commit()
    conn.close()
    monkeypatch.setattr(cs, "chat", scripted([
        ChatResult(tool_calls=[ToolCall("c1", "open_order", json.dumps({"keyword": "冠鲁"}, ensure_ascii=False))]),
        ChatResult(tool_calls=[ToolCall("c2", "open_page", json.dumps({"page": "format"}))]),
        ChatResult(tool_calls=[ToolCall("c3", "focus_dict", json.dumps({"tab": "industry"}))]),
        ChatResult(content="好了"),
    ]))
    client, h = _logged_in(app)
    with client:
        sid = _new_session(client, h)
        got = client.post(f"/api/chat/sessions/{sid}/turns",
                          json={"text": "打开冠鲁那一单", "pages": ["orders", "dict", "chat"]}, headers=h)
        job = _wait_job(app, got.json()["job_id"])
    assert job.result["state"] == "done"
    nav = [e for e in _chat_events(job) if e["k"] == "navigate"]
    assert nav[0] == {"k": "navigate", "page": "orders", "params": {"order_id": oid}}
    assert nav[1] == {"k": "navigate", "page": "dict", "params": {"focus": "industry"}}
    results = [e["result"] for e in _chat_events(job) if e["k"] == "tool_result"]
    assert results[0] == "已打开订单号「JX260910001」的文件夹。"
    assert results[1] == "网页版还没有「整理」页，没有转过去。"


def test_locate_order_says_what_it_did_not_find(app):
    from web.server import chat as hub_mod

    params, said = hub_mod.locate_order({"focus": "row", "keyword": "没有这家"})
    assert params == {} and said == "订单台账里没找到含「没有这家」的单据。"
    params, said = hub_mod.locate_order({"order_id": 99999})
    assert params == {} and said == "没有编号 99999 这一单。"


def test_a_stale_running_entry_does_not_block_or_deadlock_the_next_turn(app, monkeypatch):
    """排着队就被停掉的那一件从没跑过、自己清不掉「在跑」那一条：下一句照发（判的时候顺手清掉，锁要可重入）。"""
    import bll.ai.chat_service as cs
    from bll.ai.llm_client import ChatResult

    monkeypatch.setattr(cs, "chat", scripted([ChatResult(content="好")]))
    client, h = _logged_in(app)
    with client:
        sid = _new_session(client, h)
        uc = app.state.brain.chats.get("jxqc|czzs")
        uc.running[sid] = "早就不在了的任务"
        job = _send(app, client, h, sid, "接着说")
    assert job.result["state"] == "done"
    assert sid not in uc.running
