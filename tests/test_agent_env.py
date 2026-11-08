# -*- coding: utf-8 -*-
"""agent 层第 2 步：环境快照（`bll/agent/env.py` + `chat_service.run_turn(env=)`，2026-11-08）。

要钉住的：那一段全是程序交的事实、没东西不写、一样都没有回空串；摆在用户那句话前面、不存历史、不进第一条 system；
开关关着一个字不发；没号写「未提供」。零联网。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bll.ai.chat_service as cs  # noqa: E402
from bll.agent import env  # noqa: E402
from bll.ai.llm_client import ChatResult  # noqa: E402
from bll.store import db  # noqa: E402

RAW = {"page": "orders", "page_title": "资源",
       "order": {"order_id": 12, "order_no": "", "customer": "山东冠鲁", "project": "A 地块"},
       "inbox": "收到 18；没收到 3（重要 1）", "format_files": ["合同.pdf", "料单.xls"], "format_notes": True}


def test_the_note_only_states_facts_the_shell_gave():
    text = env.note(RAW)
    assert text.startswith("【应用此刻的样子")
    assert "用户此刻在「资源」页" in text
    assert "山东冠鲁 · A 地块 · 订单号未提供（order_id 12）" in text
    assert "审单详情：收到 18；没收到 3（重要 1）" in text
    assert "合同.pdf、料单.xls" in text and "「临时信息」框里写了字" in text
    for bad in ("→", "✓", "▲"):
        assert bad not in text


def test_nothing_to_say_means_an_empty_string():
    assert env.note({}) == "" and env.note(None) == ""
    assert env.note({"page": "", "order": {}, "format_files": []}) == ""


def test_no_current_order_is_said_when_a_page_is_known():
    text = env.note({"page": "format", "page_title": "整理", "order": {"order_id": None}})
    assert "眼下没有当前单" in text and "审单详情" not in text


def test_many_files_are_counted_not_listed_one_by_one():
    text = env.note({"page": "format", "page_title": "整理", "format_files": [f"f{i}.pdf" for i in range(12)]})
    assert "f7.pdf" in text and "f8.pdf" not in text and "等 12 份" in text


def test_the_switch_only_turns_off_when_written_off(monkeypatch):
    from bll import config

    monkeypatch.setattr(config, "load_ai_routing_config", lambda: {"agent": {"env_note": False}})
    assert env.enabled() is False
    monkeypatch.setattr(config, "load_ai_routing_config", lambda: {"agent": {"env_note": "关"}})
    assert env.enabled() is False
    monkeypatch.setattr(config, "load_ai_routing_config", lambda: {"agent": {}})
    assert env.enabled() is True
    monkeypatch.setattr(config, "load_ai_routing_config", lambda: {})
    assert env.enabled() is True


def _service(tmp_path):
    db_path = str(tmp_path / "env.db")
    db.connect(db_path).close()
    return cs.ChatService(db_path=db_path)


def test_run_turn_puts_the_snapshot_before_the_user_line_and_not_into_history(tmp_path, monkeypatch):
    svc = _service(tmp_path)
    sent: list = []

    def fake(messages, **_kw):
        sent.append([dict(m) for m in messages])
        return ChatResult(content="好。")

    monkeypatch.setattr(cs, "chat", fake)
    sid = svc.create_session("聊")
    svc.run_turn(sid, "这一单缺什么", lambda *_a: None, env=RAW)
    msgs = sent[0]
    idx = next(i for i, m in enumerate(msgs) if m["role"] == "system" and m["content"].startswith("【应用此刻的样子"))
    assert idx > 0 and msgs[-1]["role"] == "user" and idx < len(msgs) - 1
    assert "【应用此刻的样子" not in msgs[0]["content"], "不进第一条 system（前缀缓存）"
    assert all("【应用此刻的样子" not in t["content"] for t in svc.load_history(sid))
    # 没交就一个字不多发
    svc.run_turn(sid, "再问一句", lambda *_a: None)
    assert not any(m["content"].startswith("【应用此刻的样子") for m in sent[1] if m["role"] == "system")


def test_run_turn_skips_the_snapshot_when_the_switch_is_off(tmp_path, monkeypatch):
    from bll import config

    svc = _service(tmp_path)
    sent: list = []
    monkeypatch.setattr(cs, "chat", lambda messages, **_kw: (sent.append(list(messages)), ChatResult(content="好。"))[1])
    monkeypatch.setattr(config, "load_ai_routing_config", lambda: {"agent": {"env_note": False}})
    svc.run_turn(svc.create_session("聊"), "问", lambda *_a: None, env=RAW)
    assert not any(str(m.get("content", "")).startswith("【应用此刻的样子") for m in sent[0])
