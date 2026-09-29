# -*- coding: utf-8 -*-
"""对话里维护知识库的工具与权限闸门（2026-09-29，`bll/ai/kb_tools.py` + `ToolSpec.requires_cap`）。

锁：
- 没有那一项权限的工具，模型看不见（tool_schemas 软闸），真调了出卡片前与执行前都拦（_deny_reason 硬闸），
  拦下时那句话要把人引向「提议」；
- 公司知识：查 / 提议（人人可，存成待确认）/ 改（回到待确认）/ 关掉 / 确认各走各的权限；
- 记录库：改、确认；
- AI 不能删：新工具名里没有 delete / remove，handler 里没有删除（test_ai_no_delete 另有总锁）。
身份钉在 `bll.auth.caps._identity`，库是临时 SQLite。
"""

from __future__ import annotations

import json

import pytest

from bll.ai import kb_tools, tools
from bll.ai.chat_service import TurnState, _deny_reason
from bll.auth import caps
from bll.auth.service import Identity

_NEW = ("kb_update", "kb_confirm", "kb_page_search", "kb_page_propose", "kb_page_update",
        "kb_page_hide", "kb_page_confirm")


def _who(*granted, membership="basic"):
    return Identity("sales", membership, "cloud", "jxqc", caps=tuple(granted))


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: ident.username)
    return use


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(tmp_path / "ai_kb.db")
    yield c
    c.close()


def _names(mode="normal"):
    return {s["function"]["name"] for s in tools.tool_schemas(mode)}


def test_tools_without_the_cap_are_hidden_from_the_model(as_user):
    as_user(_who())
    got = _names()
    assert "kb_page_propose" in got and "kb_add" in got and "kb_page_search" in got, "提议与只读人人可见"
    for name in ("kb_update", "kb_confirm", "kb_page_update", "kb_page_hide", "kb_page_confirm",
                 "confirm_remark_template"):
        assert name not in got, name
    assert "skill_confirm" not in _names("maintenance"), "维护模式也要权限"
    as_user(_who("kb.edit", "rules.edit", "kb.review"))
    assert set(_NEW) <= _names() and {"skill_confirm", "skill_update"} <= _names("maintenance")


def test_the_hard_gate_stops_before_the_card_and_points_to_proposing(as_user):
    as_user(_who())
    state = TurnState(session_id=1, messages=[])
    why = _deny_reason(tools.TOOLS["kb_page_update"], state)
    assert "没有「维护知识库」权限" in why and "kb_page_propose" in why
    assert _deny_reason(tools.TOOLS["kb_page_propose"], state) == ""
    as_user(_who("kb.edit"))
    assert _deny_reason(tools.TOOLS["kb_page_update"], state) == ""


def test_new_tools_never_delete():
    for name in _NEW:
        assert "delete" not in name and "remove" not in name
        assert tools.TOOLS[name].readonly == (name == "kb_page_search")


def test_knowledge_page_lifecycle_through_chat(conn, as_user):
    as_user(_who())
    said = kb_tools.kb_page_propose(conn, {"title": "青县工厂钢化炉尺寸", "body": "宽不超过 3600",
                                           "feature": "chat", "match_terms": "钢化、炉子"})
    assert "待确认" in said
    found = json.loads(kb_tools.kb_page_search(conn, {"keyword": "钢化炉"}))
    assert found["count"] == 1 and found["pages"][0]["status"] == "待确认"
    pid = found["pages"][0]["id"]
    assert "没有「维护知识库」权限" in kb_tools.kb_page_update(conn, {"id": pid, "body": "改"})
    assert "没有「审核确认」权限" in kb_tools.kb_page_confirm(conn, {"ids": [pid]})

    as_user(_who("kb.edit", "kb.review"))
    assert "已修改" in kb_tools.kb_page_update(conn, {"id": pid, "body": "宽不超过 3600，长 22000"})
    assert kb_tools.kb_page_confirm(conn, {"ids": [pid]}).startswith("已确认")
    assert kb_tools.kb_page_hide(conn, {"ids": [pid]}).startswith("已关掉")
    row = conn.execute("SELECT status, body, match_terms FROM knowledge_pages WHERE id=?", (pid,)).fetchone()
    assert row[0] == "hidden" and "22000" in row[1] and "钢化" in row[2]


def test_record_library_update_and_confirm_through_chat(conn, as_user):
    from bll.store import kb_entries

    as_user(_who())
    new_id, _said = kb_entries.add(conn, "note", "自爆", "先看均质")
    assert "没有「维护知识库」权限" in kb_tools.kb_update(conn, {"id": new_id, "body": "改"})
    assert "没有「审核确认」权限" in kb_tools.kb_confirm(conn, {"ids": [new_id]})
    as_user(_who("kb.edit", "kb.review"))
    assert "已修改" in kb_tools.kb_update(conn, {"id": new_id, "body": "先看是否均质、再看安装"})
    assert kb_tools.kb_confirm(conn, {"ids": [new_id]}).startswith("已确认")
    assert conn.execute("SELECT status FROM kb_entries WHERE id=?", (new_id,)).fetchone()[0] == "active"


def test_the_kb_add_tool_falls_back_to_a_proposal(conn, as_user):
    as_user(_who())
    said = tools._kb_add(conn, {"kind": "note", "title": "t", "body": "b"})   # noqa: SLF001
    assert "待确认的提议" in said
