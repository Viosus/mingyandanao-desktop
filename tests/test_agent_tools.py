# -*- coding: utf-8 -*-
"""「助手」那一组工具与常驻的「摆选项」（2026-12-15，`bll/ai/agent_tools.py`）。

用户原话：「现在的明言大脑里没法由用户自己创造一个符合自己工作流的agent，虽然确实有模式创建，但是没有ai指引，对用户来讲有门槛，
现在系统性构建一套"agent创建"的0学习成本的模式。」

钉住的口径：
- 目录（`agent_catalog`）只列这个岗位能开的组、已有的助手与它自己跑没有、上限、能不能建共享的；「助手」那一组自己不列；
- 新建只给自己的直接做（只新增一条，铁律 2）；新建公司共享的、改已有的弹卡；**改只认参数里点了名的**
  （判弹不弹卡拿不到对话，没点名就当新建）；删除恒弹卡（`tools.DELETERS`）；
- 程序核名字、上限、重名、组认得；模型写的字剥 emoji 与箭头；改的时候没给的格照留；
- 看不见的（别人只给自己的）改不了、删不了、设不了自己跑；
- 自己跑：新设直接做，改已有的、关掉弹卡；没给助手判不出，弹卡；删了助手，它的自己跑一起关；
- 摆选项：2～6 个、每个 ≤ 30 字、去重去空，交给对话页（`ctx.outputs`）；不到两个不摆。
- 摆了选项的这一轮就此收尾（2026-12-15 真跑查出来的）：回答 = 调它的那一条的正文（念给他听的那几句），选项排在回答下面，
  不再多调一次模型；正文空着拿问题当回答；问题已经在回答里了，选项上不再摆一遍。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.agent import autorun  # noqa: E402
from bll.ai import agent_tools, tools, work_modes  # noqa: E402
from bll.ai.tools import ToolContext  # noqa: E402
from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(tmp_path / "agents.db")
    yield c
    c.close()


@pytest.fixture
def as_user(monkeypatch):
    def use(username="sales", *granted):
        ident = Identity(username, "basic", "cloud", "jxqc", caps=tuple(granted))
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: username)
        return ident
    use()
    return use


def _ctx(mode="agent_build", sid=5) -> ToolContext:
    return ToolContext(session_id=sid, mode=mode, source_ref=f"session:{sid}")


def _asks(name, conn, args) -> bool:
    return tools.asks_card(tools.TOOLS[name], lambda: conn, args)


def _build(conn, **kw) -> work_modes.WorkMode:
    args = {"name": "对账助手", "instructions": "1. 读对账单\n2. 跟订单比\n3. 对不上的列出来问我", "groups": ["orders"],
            "when": "说到对账的时候"}
    args.update(kw)
    said = agent_tools.agent_save(conn, args, _ctx())
    assert said.startswith("已存下助手「") or said.startswith("已"), said
    return work_modes.load_custom(conn)[0][-1]


# ---------------------------------------------------------------- 登记

def test_the_tools_are_registered_where_they_belong():
    for name in ("agent_catalog", "agent_get", "agent_save", "agent_delete", "agent_trigger_set"):
        assert name in tools.TOOL_GROUPS["agents"][2], name
    assert "ask_choices" in tools.CORE_TOOLS
    assert tools.TOOLS["agent_catalog"].readonly and tools.TOOLS["agent_get"].readonly
    assert tools.TOOLS["ask_choices"].readonly and not tools.TOOLS["ask_choices"].needs_db
    assert "agent_delete" in tools.DELETERS
    assert tools.TOOLS["agent_delete"].asks is True


# ---------------------------------------------------------------- 目录

def test_catalog_lists_groups_assistants_and_limits(conn, as_user):
    built = _build(conn)
    autorun.set_trigger(conn, mode_key=built.key, name=built.name, kind="daily", at="08:00")
    got = json.loads(agent_tools.agent_catalog(conn, {}, _ctx()))
    keys = [g["key"] for g in got["能用的功能组"]]
    assert "orders" in keys and "agents" not in keys
    assert all(g["名字"] and g["能干什么"] for g in got["能用的功能组"])
    shipped = [m["键"] for m in got["随程序发的助手"]]
    assert work_modes.AGENT_BUILD not in shipped and work_modes.NORMAL not in shipped
    mine = got["人建的助手"]
    assert mine == [{"名字": "对账助手", "键": built.key, "什么时候用": "说到对账的时候", "归属": "只给自己",
                     "改得了": True, "自己跑": "每天 08:00"}]
    assert got["上限"]["名字"] == work_modes.settings()["name_max"]
    assert got["能建只给自己的"] is True and got["能建公司共享的"] is False


def test_get_reads_one_by_key_or_name_and_defaults_to_this_conversation(conn, as_user):
    built = _build(conn)
    for args, ctx in (({"assistant": built.key}, _ctx()), ({"assistant": "对账 助手"}, _ctx()), ({}, _ctx(built.key))):
        got = json.loads(agent_tools.agent_get(conn, args, ctx))
        assert got["名字"] == "对账助手" and got["一开始开着的组"] == ["orders"] and "跟订单比" in got["做法"]
    assert agent_tools.agent_get(conn, {}, _ctx()) == "没说是哪一个助手。"
    assert agent_tools.agent_get(conn, {"assistant": "报价助手"}, _ctx()) == "没有「报价助手」这个助手（或者看不见）。"


# ---------------------------------------------------------------- 建 / 改

def test_a_new_one_for_me_runs_without_a_card_and_says_its_key(conn, as_user):
    args = {"name": "对账助手", "instructions": "照对账单核", "groups": ["orders"]}
    assert _asks("agent_save", conn, args) is False
    said = agent_tools.agent_save(conn, args, _ctx(sid=12))
    mode = work_modes.load_custom(conn)[0][0]
    assert said == f"已存下助手「对账助手」。它的键是 {mode.key}。"
    assert mode.owner == "sales" and mode.built_from == 12


def test_shared_or_changing_one_asks(conn, as_user):
    built = _build(conn)
    assert _asks("agent_save", conn, {"name": "x", "instructions": "y", "shared": True}) is True
    assert _asks("agent_save", conn, {"assistant": built.key, "instructions": "新的"}) is True


def test_without_a_named_target_a_save_is_a_new_one_not_an_edit(conn, as_user):
    built = _build(conn)
    said = agent_tools.agent_save(conn, {"name": "对账助手二", "instructions": "别的做法"}, _ctx(built.key))
    assert said.startswith("已存下助手「对账助手二」")
    modes = work_modes.load_custom(conn)[0]
    assert [m.name for m in modes] == ["对账助手", "对账助手二"]
    assert modes[0].instructions.startswith("1. 读对账单"), "没点名就把眼前这个改了（绕过了确认卡）"


def test_an_edit_keeps_what_was_not_given(conn, as_user):
    built = _build(conn)
    said = agent_tools.agent_save(conn, {"assistant": built.key, "instructions": "1. 读对账单\n2. 不问我，直接列"},
                                  _ctx(built.key))
    assert "对账助手" in said
    mode = work_modes.find(conn, built.db_id)
    assert mode.instructions.endswith("不问我，直接列")
    assert mode.when == "说到对账的时候" and mode.groups == ("orders",) and mode.name == "对账助手"


def test_the_program_checks_and_cleans(conn, as_user):
    _build(conn)
    assert agent_tools.agent_save(conn, {"name": "对账助手", "instructions": "x"}, _ctx()) == \
        "已经有叫「对账助手」的助手了，没存。"
    assert agent_tools.agent_save(conn, {"name": "a", "instructions": "x", "groups": ["nope"]}, _ctx()) == \
        "没有这几组工具：nope，没存。"
    agent_tools.agent_save(conn, {"name": "报价助手", "instructions": "先查价 → 再算 ✅", "when": "报价 👍"}, _ctx())
    mode = work_modes.load_custom(conn)[0][-1]
    assert "→" not in mode.instructions and "✅" not in mode.instructions and "👍" not in mode.when


def test_someone_elses_own_assistant_is_invisible(conn, as_user):
    built = _build(conn)
    as_user("other")
    assert agent_tools.agent_get(conn, {"assistant": built.key}, _ctx()).startswith("没有「")
    assert agent_tools.agent_save(conn, {"assistant": built.key, "instructions": "改掉"}, _ctx()).endswith("没存。")
    assert agent_tools.agent_delete(conn, {"assistant": built.key}, _ctx()).endswith("没删。")
    assert work_modes.find(conn, built.db_id).instructions.startswith("1. 读对账单")


def test_brief_says_what_will_happen(conn, as_user):
    b = agent_tools.brief_agent_save(conn, {"name": "对账助手", "instructions": "照对账单核", "groups": ["orders"],
                                            "shared": True}, _ctx())
    assert b.said == "建一个助手「对账助手」，公司共享。" and b.title == "建助手"
    rows = {r.name: r.value for r in b.rows}
    assert rows["一开始开着"] == tools.group_label("orders") and rows["归属"] == "公司共享"
    built = _build(conn)
    b = agent_tools.brief_agent_save(conn, {"assistant": built.key, "name": "对账员"}, _ctx())
    assert b.said == "改助手「对账助手」的做法。" and {r.name: r.value for r in b.rows}["原名"] == "对账助手"


# ---------------------------------------------------------------- 删

def test_delete_needs_a_name_and_turns_off_its_schedule(conn, as_user):
    built = _build(conn)
    autorun.set_trigger(conn, mode_key=built.key, name=built.name, kind="daily", at="08:00")
    assert agent_tools.agent_delete(conn, {}, _ctx(built.key)) == "没说是哪一个助手。没删。"
    b = agent_tools.brief_agent_delete(conn, {"assistant": "对账助手"}, _ctx())
    assert b.said == "删除助手「对账助手」，用它的对话以后照普通对话答。"
    said = agent_tools.agent_delete(conn, {"assistant": "对账助手"}, _ctx())
    assert said == "已删除助手「对账助手」。"
    assert work_modes.load_custom(conn)[0] == []
    assert not autorun.find(conn, built.key).enabled


# ---------------------------------------------------------------- 自己跑

def test_trigger_new_runs_directly_change_and_off_ask(conn, as_user, monkeypatch):
    monkeypatch.setattr(autorun, "allowed", lambda: True)
    built = _build(conn)
    new = {"assistant": built.key, "kind": "daily", "at": "8:00"}
    assert _asks("agent_trigger_set", conn, new) is False
    assert agent_tools.agent_trigger_set(conn, new, _ctx()) == "「对账助手」设好了：每天 08:00自己跑。"
    assert _asks("agent_trigger_set", conn, dict(new, at="9:00")) is True
    assert _asks("agent_trigger_set", conn, {"assistant": built.key, "kind": "off"}) is True
    assert _asks("agent_trigger_set", conn, {"kind": "daily", "at": "8:00"}) is True
    b = agent_tools.brief_agent_trigger_set(conn, {"assistant": built.key, "kind": "weekly", "at": "9:00",
                                                   "weekdays": [1, 5]}, _ctx())
    assert b.said == "让「对账助手」每周一、五 09:00自己跑。"
    assert {r.name: r.value for r in b.rows}["原来"] == "每天 08:00"
    assert agent_tools.agent_trigger_set(conn, {"assistant": built.key, "kind": "off"}, _ctx()) == \
        "「对账助手」不再自己跑了。"


def test_trigger_refused_when_not_allowed(conn, as_user, monkeypatch):
    monkeypatch.setattr(autorun, "allowed", lambda: False)
    monkeypatch.setattr(autorun, "refusal", lambda: "这台电脑上助手自己跑是关着的。")
    built = _build(conn)
    said = agent_tools.agent_trigger_set(conn, {"assistant": built.key, "kind": "daily", "at": "8:00"}, _ctx())
    assert said == "这台电脑上助手自己跑是关着的。没设。"
    assert autorun.find(conn, built.key) is None


# ---------------------------------------------------------------- 摆选项

def test_choices_are_checked_and_handed_to_the_page():
    ctx = _ctx()
    said = agent_tools.ask_choices(None, {"question": "多久做一次？ 👉", "options": ["每天", "每天", " ", "每周 ✅",
                                                                                "x" * 40, "a", "b", "c", "d"]}, ctx)
    assert said.startswith("已在对话里摆出 6 个选项")
    got = ctx.outputs[-1]["choices"]
    assert got["question"] == "多久做一次？"
    assert got["options"] == ["每天", "每周", "x" * 30, "a", "b", "c"]


def _asking_service(tmp_path, monkeypatch, result):
    """真 ChatService + 只答一次的假模型：第二次调模型就算错（摆了选项还要再说一句，就是这一笔要拿掉的那一次）。"""
    import bll.ai.chat_service as cs
    from bll.store import db

    path = str(tmp_path / "choices.db")
    db.connect(path).close()
    calls = []

    def fake(messages, **kwargs):
        calls.append(1)
        assert len(calls) == 1, "摆了选项之后又调了一次模型"
        if kwargs.get("stream_cb") and result.content:
            kwargs["stream_cb"](result.content)
        return result

    monkeypatch.setattr(cs, "chat", fake)
    return cs.ChatService(db_path=path), path


def _choices_call(question, options):
    from bll.ai.llm_client import ToolCall

    return ToolCall("c1", "ask_choices", json.dumps({"question": question, "options": options}, ensure_ascii=False))


def _events():
    from tests.test_chat_service import Events

    return Events()


def _saved_answer(path, sid) -> str:
    from bll.store import db

    c = db.connect(path)
    try:
        return c.execute("SELECT content FROM chat_turns WHERE session_id = ? AND role = 'assistant'", (sid,)).fetchone()[0]
    finally:
        c.close()


def test_a_turn_that_asks_ends_on_what_was_said_with_the_choices_below(tmp_path, monkeypatch):
    from bll.ai.llm_client import ChatResult

    said = "我照这份下单表理了一下：来了料单就建一单、把明细录进去，客户对不上停下来问你。这样做对不对？"
    svc, path = _asking_service(tmp_path, monkeypatch, ChatResult(
        content=said, tool_calls=[_choices_call("这样做对不对？", ["对，就这么存", "有要改的地方"])]))
    sid = svc.create_session()
    ev = _events()
    assert svc.run_turn(sid, "客户对不上就停", ev) is None
    assert [k for k, _ in ev.items if k in ("done", "file_ready")] == ["done", "file_ready"]
    assert ev.last("done") == said
    assert ev.last("file_ready") == {"choices": {"question": "", "options": ["对，就这么存", "有要改的地方"]}}
    assert _saved_answer(path, sid) == said, "念给他听的那几句没存下"


def test_a_bare_ask_answers_with_its_question_and_a_new_question_stays_on_the_card(tmp_path, monkeypatch):
    from bll.ai.llm_client import ChatResult

    svc, path = _asking_service(tmp_path, monkeypatch, ChatResult(
        content="", tool_calls=[_choices_call("要不要它自己跑？", ["每天定时", "有新文件就跑", "不用"])]))
    sid = svc.create_session()
    ev = _events()
    svc.run_turn(sid, "存吧", ev)
    assert ev.last("done") == "要不要它自己跑？"
    assert ev.last("file_ready")["choices"]["question"] == ""
    assert _saved_answer(path, sid) == "要不要它自己跑？"

    svc2, _ = _asking_service(tmp_path / "b", monkeypatch, ChatResult(
        content="存好了。", tool_calls=[_choices_call("要不要它自己跑？", ["每天定时", "不用"])]))
    sid2 = svc2.create_session()
    ev2 = _events()
    svc2.run_turn(sid2, "存吧", ev2)
    assert ev2.last("done") == "存好了。"
    assert ev2.last("file_ready")["choices"]["question"] == "要不要它自己跑？"


def test_fewer_than_two_choices_show_nothing():
    ctx = _ctx()
    assert agent_tools.ask_choices(None, {"question": "?", "options": ["只有一个", "只有一个"]}, ctx) == "选项不到两个，没有摆。"
    assert ctx.outputs == []
