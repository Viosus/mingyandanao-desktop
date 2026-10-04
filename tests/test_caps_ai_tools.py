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


# ---------------------------------------------------------------- 2026-10-04 确认规则只走 skill_confirm、确认前看冲突

def _propose_rules(conn, *titles) -> dict:
    from bll.knowledge import store
    from bll.knowledge.model import Page

    ids = {}
    for title in titles:
        page = Page(slug="", title=title, body=f"{title}：正文。", feature="format", kind="rule", status="pending")
        ok, said = store.add_page(conn, page)
        assert ok, said
        ids[title] = page.db_id
    return ids


def test_kb_page_confirm_refuses_rule_ids(conn, as_user):
    """普通会话里有「审核确认」的人用 kb_page_confirm 就能确认规则（它原先不分类型），绕过了「确认规则只在
    维护模式」和确认前看冲突那一眼。现在规则的编号一条都不收，并说规则用哪个工具。"""
    as_user(_who())
    rid = _propose_rules(conn, "合同号别编")["合同号别编"]
    as_user(_who("kb.review"))
    said = kb_tools.kb_page_confirm(conn, {"ids": [rid]})
    assert f"编号 {rid} 是 AI 规则" in said and "skill_confirm" in said, said
    assert conn.execute("SELECT status FROM knowledge_pages WHERE id=?", (rid,)).fetchone()[0] == "pending"


def _seed_conflict_cache(conn, owner: str, pairs) -> None:
    """照「AI 规矩」页签查过一遍的样子，把这一批的结果写进本机缓存（`conflicts.check` 写的就是这一份）。"""
    from bll.knowledge import conflicts

    pending, existing, _why = conflicts.gather(conn, owner)
    _model, _cfg, shown = conflicts._model_of(None, None)                    # noqa: SLF001
    conflicts._cache_write(conflicts._fingerprint(pending, existing, shown), {   # noqa: SLF001
        "model": shown, "dropped": 0,
        "conflicts": [{"new_id": f"db:{a}", "old_id": f"db:{b}", "kind": "矛盾", "why": "两条说法相反"}
                      for a, b in pairs]})


def test_skill_confirm_reads_the_conflict_cache_before_confirming(conn, as_user):
    as_user(_who())
    ids = _propose_rules(conn, "规则甲", "规则乙", "规则丙")
    as_user(_who("kb.review"))
    said = kb_tools.skill_confirm(conn, {"ids": [ids["规则丙"]]})
    assert said.startswith("已确认 1 页") and "这一批还没让 AI 查过冲突。" in said, said

    _seed_conflict_cache(conn, "sales", [(ids["规则甲"], ids["规则乙"])])
    said = kb_tools.skill_confirm(conn, {"ids": [ids["规则甲"]]})
    assert f"编号 {ids['规则甲']}「规则甲」没确认" in said and "它和「规则乙」矛盾——两条说法相反" in said, said
    assert "还没让 AI 查过" not in said
    status = dict(conn.execute("SELECT title, status FROM knowledge_pages").fetchall())
    assert status == {"规则甲": "pending", "规则乙": "pending", "规则丙": "confirmed"}
