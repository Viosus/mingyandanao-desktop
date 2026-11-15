# -*- coding: utf-8 -*-
"""agent 层第 1 步：任务有身份（`bll/agent/tasks.py` + `chat_service` 接线，2026-11-08）。

要钉住的：任务存公司库那一行（零 DDL）读写往返；「总结规则」对话第一轮自动建任务、每一轮摆【任务】那一段；
工具调用之后对上的步骤标做了、被拦的不算；`skill_check` 查过的草稿跨服务实例（重开程序）仍算查过；
普通对话不记任务；删对话任务一起删。模型全是脚本化假实现，零联网。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bll.ai.chat_service as cs  # noqa: E402
from bll.agent import tasks  # noqa: E402
from bll.ai.llm_client import ChatResult, ToolCall  # noqa: E402
from bll.store import db  # noqa: E402


def _call(cid, name, args):
    return ChatResult(tool_calls=[ToolCall(call_id=cid, name=name, arguments=json.dumps(args, ensure_ascii=False))],
                      finish_reason="tool_calls")


def _scripted(replies):
    queue = list(replies)

    def fake(messages, **_kw):
        fake.sent.append([dict(m) for m in messages])
        return queue.pop(0)

    fake.sent = []
    return fake


@pytest.fixture
def svc(tmp_path, monkeypatch):
    from bll.auth import caps
    from bll.auth.service import Identity

    monkeypatch.setattr(caps, "_identity", lambda ident_=None: Identity("zhy", "basic", "cloud", "jxqc"))
    monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: "zhy")
    db_path = str(tmp_path / "agent.db")
    db.connect(db_path).close()
    return cs.ChatService(db_path=db_path)


def _task_of(svc, sid):
    """库里这个对话的任务（读法同对话服务开轮时那一份 `tasks.load`）。"""
    conn = db.connect(svc._db_path)  # noqa: SLF001
    try:
        return tasks.load(conn, sid)
    finally:
        conn.close()


def _task_note(messages) -> str:
    return next((m["content"] for m in messages if m["role"] == "system" and m["content"].startswith("【任务")), "")


# ---------------------------------------------------------------- 存取

def test_a_task_round_trips_through_form_drafts(tmp_path):
    conn = db.connect(str(tmp_path / "t.db"))
    task = tasks.make(7, "rule_learn", title="优化转换规则（合同）", goal="照员工那份改规则", owner="zhy",
                      state={"optimize": {"kind": "rule_optimize", "layouts": "contract", "notes": ""}})
    assert [s.key for s in task.steps] == ["files", "diff", "draft", "trial", "check", "propose", "sample"]
    tasks.save(conn, task)
    row = conn.execute("SELECT form_key, order_id, title FROM form_drafts").fetchone()
    assert row["form_key"] == "agent-task:s7" and row["order_id"] is None and row["title"] == "优化转换规则（合同）"
    back = tasks.load(conn, 7)
    assert back is not None and back.goal == task.goal and back.owner == "zhy" and back.db_id == task.db_id
    assert back.state["optimize"]["layouts"] == "contract" and not back.done
    # 再存一遍是改那一行，不是另插一行
    tasks.record_tool(back, "contract_diff", "对照出 5 处差异")
    tasks.save(conn, back)
    assert conn.execute("SELECT COUNT(*) FROM form_drafts").fetchone()[0] == 1
    assert tasks.load(conn, 7).step("diff").done
    assert tasks.load(conn, 8) is None
    tasks.forget(conn, 7)
    conn.commit()
    assert tasks.load(conn, 7) is None
    conn.close()


def test_a_bad_row_is_treated_as_no_task(tmp_path):
    conn = db.connect(str(tmp_path / "t.db"))
    conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json) VALUES(?,?,?,?)",
                 ("agent-task:s3", None, "坏的", "{not json"))
    conn.commit()
    assert tasks.load(conn, 3) is None
    conn.close()


def test_ensure_keeps_what_is_there_and_merges_state(tmp_path):
    conn = db.connect(str(tmp_path / "t.db"))
    first = tasks.ensure(conn, 5, "rule_learn", title="甲", goal="第一句")
    again = tasks.ensure(conn, 5, "rule_learn", title="乙", goal="第二句", state={"optimize": {"kind": "rule_optimize"}})
    assert again.db_id == first.db_id and again.title == "甲" and again.goal == "第一句"
    assert again.state["optimize"]["kind"] == "rule_optimize"
    conn.close()


# ---------------------------------------------------------------- 记账与那一段

def test_tools_mark_steps_and_model_only_steps_before_them():
    task = tasks.make(1, "rule_learn", goal="g")
    tasks.record_tool(task, "skill_propose", "没有交：这个对话只许改合同", ok=False)
    assert not task.step("propose").done and task.log[-1]["ok"] is False
    tasks.record_tool(task, "rule_trial", "试转出来「x.xlsx」，差异 3 处")
    assert task.step("trial").done and task.step("draft").done, "起草是模型自己动脑子的一步：试转了就算起草过了"
    assert not task.step("files").done and not task.step("diff").done, "前面带工具的步骤没调过就不算做了"
    text = tasks.note(task)
    assert text.startswith("【任务") and "3. 差异分四类" in text and "：做了" in text and "：还没" in text
    assert "rule_trial" in text and "没成" in text and "skill_propose" in text
    for bad in ("→", "✓", "✔", "▲"):
        assert bad not in text


def test_answer_marks_done_only_when_every_step_is_done():
    task = tasks.make(1, "rule_learn", goal="g")
    for name in ("read_file", "contract_diff", "rule_trial", "skill_check", "skill_propose"):
        tasks.record_tool(task, name, "ok")
    tasks.record_answer(task, "交了。")
    assert not task.done, "还没问要不要存样本"
    tasks.record_tool(task, "rule_sample_add", "存了")
    tasks.record_answer(task, "存了。")
    assert task.done and "上一轮已经做完" in tasks.note(task)
    tasks.record_turn(task, "再改一条")
    assert not task.done and task.turns == 1


def test_the_log_is_capped_and_summaries_are_short():
    task = tasks.make(1, "rule_learn")
    for i in range(tasks.LOG_KEEP + 10):
        tasks.record_tool(task, "read_file", "x" * 500 + str(i))
    assert len(task.log) == tasks.LOG_KEEP
    assert len(task.log[-1]["said"]) <= tasks.SAID_MAX


# ---------------------------------------------------------------- 接进对话服务

def test_a_rule_learn_chat_gets_a_task_and_the_note_each_turn(svc, monkeypatch):
    sid = svc.create_session("总结", mode="rule_learn")
    fake = _scripted([_call("c1", "db_stats", {}), ChatResult(content="看完了。")])
    monkeypatch.setattr(cs, "chat", fake)
    assert svc.run_turn(sid, "照员工那份总结规则", lambda *_a: None) is None
    note = _task_note(fake.sent[0])
    assert note and "第 1 轮" in note and "目标：照员工那份总结规则" in note
    assert "1. 分清几份文件" in note and "：还没" in note
    task = _task_of(svc, sid)
    assert task is not None and task.kind == "rule_learn" and task.turns == 1 and task.owner == "zhy"
    assert task.log and task.log[0]["tool"] == "db_stats" and task.log[-1]["tool"] == ""
    # 第二轮：轮数加一、那一段照记录写；历史里没有那一段（不存）
    fake2 = _scripted([ChatResult(content="好。")])
    monkeypatch.setattr(cs, "chat", fake2)
    svc.run_turn(sid, "继续", lambda *_a: None)
    assert "第 2 轮" in _task_note(fake2.sent[0])
    assert all("【任务" not in m["content"] for m in fake2.sent[0] if m["role"] in ("user", "assistant"))
    assert all("【任务" not in t["content"] for t in svc.load_history(sid))


def test_a_normal_chat_has_no_task(svc, monkeypatch):
    sid = svc.create_session("聊天")
    fake = _scripted([ChatResult(content="你好")])
    monkeypatch.setattr(cs, "chat", fake)
    svc.run_turn(sid, "你好", lambda *_a: None)
    assert _task_note(fake.sent[0]) == "" and _task_of(svc, sid) is None


def test_checked_drafts_survive_a_new_service_instance(svc, monkeypatch):
    """断线 / 重开程序：上一个实例里 skill_check 查过的草稿，新实例照旧算查过——交规则不用再查一遍。"""
    from bll.ai import tools
    from bll.rules import assistant

    sid = svc.create_session("总结", mode="rule_learn")
    draft = {"title": "磨边照原件写", "body": "原件写了精磨就写成「磨边：精磨四边」", "feature": "format", "layout": "contract"}
    monkeypatch.setattr(assistant, "check", lambda *_a, **_k: {"体检": "假的", "和它有关的": "没有"})
    fake = _scripted([_call("c1", "skill_check", draft), ChatResult(content="查过了。")])
    monkeypatch.setattr(cs, "chat", fake)
    svc.run_turn(sid, "查一下这条", lambda *_a: None)
    task = _task_of(svc, sid)
    assert task.step("check").done and task.checked() == {assistant.draft_key(draft)}

    fresh = cs.ChatService(db_path=svc._db_path)  # noqa: SLF001
    sent: list = []
    monkeypatch.setitem(tools.TOOLS, "skill_propose",
                        type(tools.TOOLS["skill_propose"])(**{**tools.TOOLS["skill_propose"].__dict__,
                                                             "handler": lambda conn, args, ctx=None: (sent.append(args), "交了，编号 9")[1]}))
    fake2 = _scripted([_call("c2", "skill_propose", draft), ChatResult(content="交了。")])
    monkeypatch.setattr(cs, "chat", fake2)
    events: list = []
    fresh.run_turn(sid, "交吧", lambda k, p: events.append((k, p)))
    result = next(p for k, p in events if k == "tool_result" and p["name"] == "skill_propose")
    assert not result.get("cancelled") and sent, "新实例从任务里读回了查过的草稿，没拦"
    assert "查过的草稿 1 份" in _task_note(fake2.sent[0])
    assert _task_of(fresh, sid).step("propose").done


def test_the_optimize_task_lives_in_the_db_task(svc, monkeypatch):
    """「开始优化」存进任务的 `state["optimize"]`：换一台电脑（本机 session_files 里没有）照样只许改那几类。"""
    from bll.ai import session_files
    from bll.rules import optimize

    sid = svc.create_session("优化", mode="rule_learn")
    svc.start_task(sid, "rule_learn", title="优化转换规则（合同）", goal="优化",
                   state={"optimize": optimize.make("contract").to_dict()})
    assert session_files.load_task(sid) is None, "本机那份没写——任务在库里"
    fake = _scripted([ChatResult(content="好。")])
    monkeypatch.setattr(cs, "chat", fake)
    svc.run_turn(sid, "优化转换规则：…", lambda *_a: None, context_files=[{"file_id": 1, "name": "员工.xls", "role": "human"}])
    note = next(m["content"] for m in fake.sent[0] if m["role"] == "system" and m["content"].startswith("【优化转换规则"))
    assert "只许改这几类转换规则：加工承揽合同" in note


def test_an_old_local_optimize_task_is_carried_into_the_db_task(svc, monkeypatch):
    from bll.rules import optimize

    sid = svc.create_session("老对话", mode="rule_learn")
    optimize.save(sid, optimize.make("order", "全是超白"))
    fake = _scripted([ChatResult(content="好。")])
    monkeypatch.setattr(cs, "chat", fake)
    svc.run_turn(sid, "继续", lambda *_a: None)
    task = _task_of(svc, sid)
    assert task.state["optimize"]["layouts"] == "order" and task.state["optimize"]["notes"] == "全是超白"


def test_deleting_the_chat_deletes_its_task(svc, monkeypatch):
    sid = svc.create_session("总结", mode="rule_learn")
    fake = _scripted([ChatResult(content="好。")])
    monkeypatch.setattr(cs, "chat", fake)
    svc.run_turn(sid, "开始", lambda *_a: None)
    assert _task_of(svc, sid) is not None
    svc.delete_session(sid)
    conn = db.connect(svc._db_path)  # noqa: SLF001
    assert conn.execute("SELECT COUNT(*) FROM form_drafts WHERE form_key LIKE 'agent-task:%'").fetchone()[0] == 0
    conn.close()
