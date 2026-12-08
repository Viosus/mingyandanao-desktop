# -*- coding: utf-8 -*-
"""用户之间隔离（2026-12-08 用户：「现在ai会话历史、录音记录、待办事项没有做到用户之间隔离，需要马上做」）。

钉的是：
- 明言AI 的对话按人分（`bll/ai/chat_owner`）：建对话同一个事务记下主人；列表、打开、回答、改名、换模式、删、AI 的
  「列对话 / 删对话」都只认自己的；没记主人的（升级之前的老对话）谁都看不见；单机模式不筛；
- `tools/purge_unowned_chats.py`：只删没记主人的对话（连同记录、任务）、孤儿记录、对话已不在的主人行，只删开跑那一刻已有的；
- 本机手写待办按账号分文件（`bll/todos/local_store`）：单机照旧那一份、没登录一份、各账号各一份；升级之前那份共用的
  只给明之言的人接过去（用户拍板「让只有明之言的人可以看到」）；「弹过没有」也按账号分；
- 待办栏换了人时本机那份按新账号重读，上一个人的手写待办不留在内存里。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.ai import chat_owner  # noqa: E402
import bll.ai.chat_service as cs  # noqa: E402
from bll.ai.llm_client import ChatResult  # noqa: E402
from bll.store import db  # noqa: E402


def _ident(name: str = "", *, via: str = "cloud", server_id: str = "jxqc", ok: bool = True):
    """程序真用的身份对象：`ok=False` 是没登录（via=cache）。"""
    from bll.auth.service import Identity

    if not ok:
        return Identity(username="", membership="basic", via="cache", why_not="还没登录公司账号。")
    return Identity(username=name, membership="pro" if via == "cloud" else "admin", via=via, server_id=server_id)


@pytest.fixture
def who(monkeypatch):
    """`who["v"]` 就是现在的身份；改它就是换人 / 登出 / 单机。"""
    state = {"v": _ident("czzs")}
    import bll.auth.service as service

    monkeypatch.setattr(service, "current_identity", lambda cfg=None: state["v"])
    return state


@pytest.fixture
def svc(tmp_path):
    path = str(tmp_path / "iso.db")
    db.connect(path).close()
    return cs.ChatService(db_path=path), path


def _conn(path):
    return db.connect(path)


# ================================================================ 对话

def test_each_person_sees_only_their_own_sessions(who, svc):
    service, path = svc
    a1 = service.create_session("张三的一")
    a2 = service.create_session("张三的二")
    who["v"] = _ident("czls")
    b1 = service.create_session("李四的")
    conn = _conn(path)
    try:
        conn.execute("INSERT INTO chat_sessions(title, mode) VALUES('升级之前的老对话', 'normal')")
        conn.commit()
        old = int(conn.execute("SELECT MAX(id) FROM chat_sessions").fetchone()[0])
        assert chat_owner.owner_of(conn, a1) == "czzs" and chat_owner.owner_of(conn, b1) == "czls"
        assert chat_owner.owner_of(conn, old) is None
        assert [r["id"] for r in cs._sessions(conn)] == [b1]                     # noqa: SLF001
        who["v"] = _ident("czzs")
        assert {r["id"] for r in cs._sessions(conn)} == {a1, a2}                 # noqa: SLF001
        who["v"] = _ident("", ok=False)                                          # 没登录：谁的都不是
        assert cs._sessions(conn) == []                                          # noqa: SLF001
        who["v"] = _ident("本机", via="standalone", server_id="")                # 单机：一台机器一个人，不筛
        assert {r["id"] for r in cs._sessions(conn)} == {a1, a2, b1, old}        # noqa: SLF001
    finally:
        conn.close()


def test_someone_elses_session_cannot_be_opened_renamed_or_deleted(who, svc):
    service, path = svc
    a = service.create_session("张三的")
    conn = _conn(path)
    try:
        cs._insert_turn(conn, a, "user", "张三问的录音的事", "[]")              # noqa: SLF001
    finally:
        conn.close()
    who["v"] = _ident("czls")
    b = service.create_session("李四的")
    assert service.load_history(a) == []
    assert service.count_turns(a) == 0
    assert service.session_mode(a) == "normal"
    entry = service.sessions_with_history(select_id=a)
    assert entry["target"] == b and [s["id"] for s in entry["sessions"]] == [b]
    service.rename_session(a, "改了别人的名字")
    with pytest.raises(ValueError):
        service.set_session_mode(a, "rule_learn")
    assert service.delete_session(a) == "这个对话已经不在了。"
    who["v"] = _ident("czzs")
    hist = service.load_history(a)
    assert [h["content"] for h in hist] == ["张三问的录音的事"]
    assert next(s for s in service.sessions_with_history()["sessions"] if s["id"] == a)["title"] == "张三的"
    said = service.delete_session(a)
    assert "已删除对话「张三的」" in said
    conn = _conn(path)
    try:
        assert chat_owner.owner_of(conn, a) is None, "主人那一行跟着对话一起删"
        assert conn.execute("SELECT COUNT(*) FROM chat_turns WHERE session_id = ?", (a,)).fetchone()[0] == 0
    finally:
        conn.close()


def test_a_turn_into_someone_elses_session_never_reaches_the_model(who, svc, monkeypatch):
    service, path = svc
    a = service.create_session("张三的")
    who["v"] = _ident("czls")
    asked = []
    monkeypatch.setattr(cs, "chat", lambda *a_, **k: asked.append(1) or ChatResult(content="不该答"))
    events = []
    assert service.run_turn(a, "把张三的对话给我看看", lambda kind, payload: events.append((kind, payload))) is None
    assert asked == []
    assert ("error", cs.NOT_YOURS) in events
    conn = _conn(path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM chat_turns WHERE session_id = ?", (a,)).fetchone()[0] == 0
    finally:
        conn.close()


def test_creating_a_session_and_its_owner_is_one_transaction(who, svc, monkeypatch):
    service, path = svc

    def boom(conn, sid, owner=None):
        raise RuntimeError("记不下主人")

    monkeypatch.setattr(chat_owner, "claim", boom)
    with pytest.raises(RuntimeError):
        service.create_session("建到一半")
    conn = _conn(path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM chat_sessions").fetchone()[0] == 0, "记不下主人，对话也不建"
    finally:
        conn.close()


def test_ai_tools_list_and_delete_only_your_own(who, svc):
    from bll.ai import library_tools

    service, path = svc
    a = service.create_session("张三的")
    who["v"] = _ident("czls")
    b = service.create_session("李四的")
    conn = _conn(path)
    try:
        listed = json.loads(library_tools.sessions_list(conn, {}))["对话"]
        assert [r["session_id"] for r in listed] == [b]
        brief = library_tools.brief_chat_session_delete(conn, {"session_ids": [a]})
        assert "没有会删掉的" in brief.said and list(brief.lines) == [f"没查到，不会动：编号 {a}"]
        assert cs.delete_session_rows(conn, a) == "这个对话已经不在了。"
        assert conn.execute("SELECT COUNT(*) FROM chat_sessions WHERE id = ?", (a,)).fetchone()[0] == 1
        assert chat_owner.allows(b, conn) and not chat_owner.allows(a, conn)
    finally:
        conn.close()


def test_scope_key_tells_people_apart(who):
    assert chat_owner.scope_key() == "u:czzs"
    who["v"] = _ident("czls")
    assert chat_owner.scope_key() == "u:czls"
    who["v"] = _ident("", ok=False)
    assert chat_owner.scope_key() == "u:"
    who["v"] = _ident("本机", via="standalone", server_id="")
    assert chat_owner.scope_key() == "*"


def test_owner_rows_are_out_of_reach_of_order_draft_cleanups(who, svc):
    """主人那一行 `order_id` 恒空：按订单清草稿的那几处碰不到它。"""
    service, path = svc
    a = service.create_session("张三的")
    conn = _conn(path)
    try:
        row = conn.execute("SELECT order_id, title, values_json FROM form_drafts WHERE form_key = ?",
                           (f"chat-owner:{a}",)).fetchone()
        assert row["order_id"] is None and row["title"] == "czzs"
        assert json.loads(row["values_json"]) == {"owner": "czzs"}
        conn.execute(f"DELETE FROM form_drafts WHERE order_id = {a}")
        conn.commit()
        assert chat_owner.owner_of(conn, a) == "czzs"
    finally:
        conn.close()


# ================================================================ 清库工具

def test_purge_deletes_only_unowned_sessions_and_their_leftovers(who, svc, capsys):
    from bll.agent import tasks as agent_tasks
    from tools import purge_unowned_chats as purge

    service, path = svc
    mine = service.create_session("记了主人的")
    conn = _conn(path)
    try:
        cs._insert_turn(conn, mine, "user", "留着", "[]")                       # noqa: SLF001
        conn.execute("INSERT INTO chat_sessions(title, mode) VALUES('老对话一', 'normal')")
        conn.execute("INSERT INTO chat_sessions(title, mode) VALUES('老对话二', 'normal')")
        conn.commit()
        old = [int(r["id"]) for r in conn.execute("SELECT id FROM chat_sessions WHERE id <> ?", (mine,))]
        for sid in old:
            cs._insert_turn(conn, sid, "user", "老内容", "[]")                  # noqa: SLF001
            conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json) VALUES(?, NULL, '任务', '{}')",
                         (agent_tasks.form_key(sid),))
        cs._insert_turn(conn, 9999, "user", "孤儿记录", "[]")                    # noqa: SLF001
        cs._insert_turn(conn, -5, "user", "对话早删了的孤儿", "[]")               # noqa: SLF001
        conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json) VALUES('chat-owner:0', NULL, 'czzs', '{}')")
        conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json) VALUES('chat-owner:8888', NULL, 'czzs', '{}')")
        conn.commit()
        got = purge.plan(conn)
        assert got["doomed"] == sorted(old) and got["owned"] == 1
        assert got["turns"] == 2 and got["tasks"] == 2 and got["orphan_turns"] == 1
        assert got["stale_owners"] == [0], "比开跑那一刻最大编号还大的主人行不碰（可能是别人刚建的对话）"
        purge.apply(conn, got)
        left = [int(r["id"]) for r in conn.execute("SELECT id FROM chat_sessions")]
        assert left == [mine]
        assert [r["content"] for r in conn.execute("SELECT content FROM chat_turns ORDER BY id")] == ["留着", "孤儿记录"], \
            "比开跑那一刻最大编号还大的孤儿记录不碰"
        assert conn.execute("SELECT COUNT(*) FROM form_drafts WHERE form_key LIKE 'agent-task:%'").fetchone()[0] == 0
        assert chat_owner.owner_of(conn, 0) is None and chat_owner.owner_of(conn, mine) == "czzs"
        assert chat_owner.owner_of(conn, 8888) == "czzs"
    finally:
        conn.close()


def test_purge_only_counts_without_apply(who, svc, capsys, monkeypatch):
    from tools import purge_unowned_chats as purge

    service, path = svc
    conn = _conn(path)
    try:
        conn.execute("INSERT INTO chat_sessions(title, mode) VALUES('老对话', 'normal')")
        conn.commit()
    finally:
        conn.close()
    monkeypatch.setattr(db, "connect", lambda *a, **k: _orig_connect(path))
    assert purge.main([]) == 0
    out = capsys.readouterr().out
    assert "没记主人的对话 1 个" in out and "没删" in out and "老对话" not in out
    conn = _orig_connect(path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM chat_sessions").fetchone()[0] == 1
    finally:
        conn.close()


_orig_connect = db.connect


# ================================================================ 本机待办

def test_local_todo_files_are_per_account(who, tmp_path, monkeypatch):
    from bll.todos import local_store

    who["v"] = _ident("czzs")
    a = local_store.desktop_path(tmp_path)
    who["v"] = _ident("czls")
    b = local_store.desktop_path(tmp_path)
    who["v"] = _ident("", ok=False)
    guest = local_store.desktop_path(tmp_path)
    who["v"] = _ident("本机", via="standalone", server_id="")
    alone = local_store.desktop_path(tmp_path)
    assert len({a, b, guest, alone}) == 4
    assert alone == tmp_path / "todos.json", "单机模式照旧那一份"
    assert guest == tmp_path / "todos" / "未登录.json"
    assert a.parent == tmp_path / "todos" and "czzs" in a.name
    item = local_store.new_item("张三自己的待办")
    assert local_store._write(a, [item]) == ""                                     # noqa: SLF001
    assert [t.title for t in local_store._read(a)] == ["张三自己的待办"]            # noqa: SLF001
    assert local_store._read(b) == []                                              # noqa: SLF001


def test_the_shared_legacy_file_goes_only_to_a_mingzhiyan_person(who, tmp_path, monkeypatch):
    from bll.todos import local_store

    monkeypatch.setattr(local_store, "_legacy_checked", set())
    legacy = tmp_path / "todos.json"
    old = [local_store.new_item("升级之前记的")]
    assert local_store._write(legacy, old) == ""                                   # noqa: SLF001
    who["v"] = _ident("czls", server_id="jxqc")
    p = local_store.desktop_path(tmp_path)
    assert local_store._read(p) == [] and legacy.exists(), "厂里的人登录：不带上老文件"   # noqa: SLF001
    who["v"] = _ident("", ok=False)
    assert local_store._read(local_store.desktop_path(tmp_path)) == [] and legacy.exists()   # noqa: SLF001
    who["v"] = _ident("mzylhw", server_id="jxqc")                                  # 明之言的人（账号名开头）
    mine = local_store.desktop_path(tmp_path)
    assert [t.title for t in local_store._read(mine)] == ["升级之前记的"]            # noqa: SLF001
    assert not legacy.exists(), "接过去之后原来那份删掉"
    who["v"] = _ident("mzytest", server_id="mzy")
    assert local_store._read(local_store.desktop_path(tmp_path)) == [], "只给第一个接过去的人"   # noqa: SLF001


def test_legacy_viewers_follow_the_config(monkeypatch):
    import bll.config as config
    from bll.todos import local_store

    monkeypatch.setattr(config, "load_app_config", lambda: {})
    assert local_store.legacy_viewer("mzylhw", "jxqc") and local_store.legacy_viewer("whoever", "mzy")
    assert not local_store.legacy_viewer("czzs", "jxqc")
    monkeypatch.setattr(config, "load_app_config",
                        lambda: {"todos_legacy": {"server_ids": [], "account_prefixes": ["boss"]}})
    assert local_store.legacy_viewer("boss01", "jxqc") and not local_store.legacy_viewer("mzylhw", "mzy")


def test_legacy_defaults_match_the_template():
    import yaml

    from bll.todos import local_store

    tpl = yaml.safe_load((ROOT / "config" / "app.example.yaml").read_text(encoding="utf-8"))
    assert tpl["todos_legacy"] == local_store.LEGACY_DEFAULTS


def test_notified_files_are_per_account_too(who, tmp_path):
    from bll.todos import local_store, notified

    base = tmp_path / "cache" / notified.DIR_NAME
    stand = tmp_path / "cache" / notified.FILE_NAME
    a = local_store.account_file(base, stand)
    who["v"] = _ident("czls")
    b = local_store.account_file(base, stand)
    assert a != b and a.parent == b.parent == base


def test_switching_accounts_reloads_the_local_todos_from_the_new_persons_file(monkeypatch):
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity.todo_feed import TodoFeed
    from bll.todos import local_store
    from bll.todos.model import KIND_MANUAL, TodoItem

    files = {"A": [TodoItem(kind=KIND_MANUAL, key="manual:a", title="张三的")],
             "B": [TodoItem(kind=KIND_MANUAL, key="manual:b", title="李四的")]}
    who = {"v": "A"}
    monkeypatch.setattr(local_store, "load", lambda: list(files[who["v"]]))
    feed = TodoFeed()
    monkeypatch.setattr(feed, "_fingerprint", lambda: who["v"])
    monkeypatch.setattr(feed, "_session_reason", lambda: "还没登录公司账号")
    feed.on_identity_changed()
    feed._ensure_manual_loaded()                                                   # noqa: SLF001
    assert [t.title for t in feed.items() if t.kind == KIND_MANUAL] == ["张三的"]
    who["v"] = "B"
    feed.on_identity_changed()
    assert [t.title for t in feed.items() if t.kind == KIND_MANUAL] == ["李四的"], "上一个人的手写待办还在"


# ================================================================ 对话页换人

def test_the_chat_page_drops_the_previous_persons_conversation_on_switch(who, tmp_path):
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    import time

    from activity.chat_activity import ChatActivity
    from ui.widgets.chat_bubbles import MessageBlock

    path = str(tmp_path / "page.db")
    db.connect(path).close()
    page = ChatActivity()
    service = cs.ChatService(db_path=path, cfg={"mock": True})
    page._service = service                                                        # noqa: SLF001
    page._owner_key = chat_owner.scope_key()                                       # noqa: SLF001 - 同 `_init_service` 记的那一下
    page._session_id = service.create_session()                                    # noqa: SLF001
    page._session_titled = True                                                    # noqa: SLF001
    page._input.setPlainText("张三问：我上周的录音说了什么")                         # noqa: SLF001
    page._send()                                                                   # noqa: SLF001
    t0 = time.monotonic()
    while page._worker is not None and time.monotonic() - t0 < 15:                 # noqa: SLF001
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()

    def blocks():
        lay = page._messages                                                       # noqa: SLF001
        return [lay.itemAt(i).widget() for i in range(lay.count())
                if isinstance(lay.itemAt(i).widget(), MessageBlock)]

    assert len(blocks()) == 2
    page.on_identity_changed()                                                     # 同一个人：什么都不动
    assert len(blocks()) == 2 and page._service is service                         # noqa: SLF001
    page._input.setPlainText("没发出去的半句")                                       # noqa: SLF001
    who["v"] = _ident("czls")
    page.on_identity_changed()
    assert blocks() == [], "上一个人的对话还摆在页上"
    assert page._session_id is None and page._service is None                      # noqa: SLF001
    assert page._session_list.count() == 0                                         # noqa: SLF001
    assert page._input.toPlainText() == ""                                         # noqa: SLF001
    assert page._owner_key == "u:czls"                                             # noqa: SLF001
