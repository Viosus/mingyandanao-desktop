"""维护模式会话与规则的权限闸门（用户反馈第 13 条的「高权限对话」；2026-10-14 改口径）。

2026-10-14 用户拍板「普通对话里有审核权限的人可以直接确认规则」：确认 / 修改 / 删除规则不再要维护模式对话，
改按维护权限（`requires_cap`）。三道闸门照旧都要真的拦得住（**不打桩闸门本身**，走 chat_service 的真链路）：
1. 软闸门：没有那一项权限的人，工具表里根本没有 skill_confirm（模型看不见就不会调）；
2. 硬闸门一：没权限的人硬调 skill_confirm，_process_queue 在**弹确认卡片之前**
   拦下——不能让用户确认一个执行不了的操作；
3. 硬闸门二：_exec_tool 再拦一道（它是 handler 唯一的调用口）。
有权限的人在普通对话里看得见、照样过确认卡片（写操作，铁律 2 不因有权限而豁免）。

外加口令三条底线：没配置绝不放行、错口令进不来、口令不落盘不回显。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bll.ai.chat_service as cs  # noqa: E402
from bll.ai.llm_client import ChatResult, ToolCall  # noqa: E402
from bll.store import db  # noqa: E402
from tests.every_row import every_row


class Events:
    def __init__(self):
        self.items: list[tuple[str, object]] = []

    def __call__(self, kind, payload):
        self.items.append((kind, payload))

    def kinds(self):
        return [k for k, _ in self.items]


def scripted_chat(responses):
    queue = list(responses)

    def fake(messages, **kwargs):
        cb = kwargs.get("stream_cb")
        result = queue.pop(0)
        if cb and result.content:
            cb(result.content)
        return result

    return fake


def make_service(tmp_path):
    db_path = str(tmp_path / "chat_test.db")
    db.connect(db_path).close()
    return cs.ChatService(db_path=db_path), db_path


def _configure_passphrase(monkeypatch, passphrase="维护口令"):
    import bll.auth.maintenance as m

    monkeypatch.setattr(m, "_stored_hash", lambda: m.make_hash(passphrase))


def _tool_round(name, arguments):
    return ChatResult(tool_calls=[ToolCall(call_id=f"c_{name}", name=name,
                                           arguments=arguments)],
                      finish_reason="tool_calls")


# ---------------------------------------------------------------- 口令底线

def test_unconfigured_passphrase_blocks_maintenance_session(tmp_path) -> None:
    """没配置口令 = 开不出维护会话（服务层兜底，不信任 UI 校验过了）。"""
    svc, _ = make_service(tmp_path)
    with pytest.raises(ValueError, match="维护口令"):
        svc.create_session("x", mode="maintenance")


def test_wrong_passphrase_is_rejected(monkeypatch) -> None:
    from bll.auth.maintenance import verify_passphrase

    _configure_passphrase(monkeypatch, "对的口令")
    ok, said = verify_passphrase("错的口令")
    assert not ok and said == "口令不对。"
    assert verify_passphrase("对的口令")[0]


@every_row("stored, cause", [
    ("", "还没有配置维护口令"),
    ("不是哈希", "格式不对"),
    ("pbkdf2_sha256$x$zz$zz", "读不出来"),
])
def test_passphrase_refusals_say_why_without_a_next_step(monkeypatch, stored, cause) -> None:
    """开不了维护对话的原因照说（铁律 6），不接「请让管理员跑…」「请重新跑一次…」
    这类下一步（2026-09-28 铁律 12；这几句上对话页的提示条）。没配置照旧不放行。"""
    import bll.auth.maintenance as m

    monkeypatch.setattr(m, "_stored_hash", lambda: stored)
    ok, said = m.verify_passphrase("随便什么")
    assert not ok, "没配置 / 配置坏了也放行了"
    assert cause in said
    for tail in ("请", "跑一次", "再来", "maintenance_passphrase.py"):
        assert tail not in said, (tail, said)


def test_passphrase_never_reaches_the_database(tmp_path, monkeypatch) -> None:
    """口令原文不落盘：库里任何地方都不许出现它。"""
    svc, db_path = make_service(tmp_path)
    _configure_passphrase(monkeypatch, "绝密口令XYZ")
    svc.create_session("维护", mode="maintenance")
    raw = Path(db_path).read_bytes()
    assert "绝密口令XYZ".encode("utf-8") not in raw


def test_mode_is_stored_on_the_session(tmp_path, monkeypatch) -> None:
    svc, _ = make_service(tmp_path)
    _configure_passphrase(monkeypatch)
    sid_n = svc.create_session("普通")
    sid_m = svc.create_session("维护", mode="maintenance")
    assert svc.session_mode(sid_n) == "normal"
    assert svc.session_mode(sid_m) == "maintenance"
    rows = {s["id"]: s.get("mode") for s in svc.sessions_with_history(with_history=False)["sessions"]}
    assert rows[sid_m] == "maintenance"


def test_garbage_mode_falls_back_to_normal(tmp_path) -> None:
    svc, _ = make_service(tmp_path)
    sid = svc.create_session("x", mode="admin")     # 不认识的值不放大权限
    assert svc.session_mode(sid) == "normal"


def _add_rule(conn, title: str) -> None:
    """规则库里放一条待确认的规则（2026-09-30 起 skill_* 工具读写规则库，不再是 skill_entries；
    2026-10-09 起规则在规则中心）。"""
    from bll.knowledge.model import Page
    from bll.rules import store

    ok, said = store.add_page(conn, Page(slug=title, title=title, body="正文", feature="chat",
                                         kind="rule", status="pending"))
    assert ok, said


# ---------------------------------------------------------------- 软闸门

def _no_caps(monkeypatch) -> None:
    """钉一个没有任何维护权限的销售账号（同 tests/test_caps_ai_tools.py 的写法）。"""
    from bll.auth import caps
    from bll.auth.service import Identity

    ident = Identity("sales", "basic", "cloud", "jxqc", caps=())
    monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)


def _all_caps(monkeypatch) -> None:
    from bll.auth import caps
    from bll.auth.service import Identity

    ident = Identity("czzhy", "pro", "cloud", "jxqc", caps=("kb.edit", "rules.edit", "kb.review"))
    monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)


def test_rule_tools_follow_the_caps_not_the_session_mode(monkeypatch) -> None:
    from bll.ai.tools import tool_schemas

    _no_caps(monkeypatch)
    for mode in ("normal", "maintenance"):
        got = {t["function"]["name"] for t in tool_schemas(mode)}
        assert not ({"skill_confirm", "skill_update", "skill_delete"} & got), mode
        # 提议与查看谁都能用
        assert "skill_propose" in got and "skill_list" in got
    _all_caps(monkeypatch)
    normal = {t["function"]["name"] for t in tool_schemas("normal")}
    assert {"skill_confirm", "skill_update", "skill_delete"} <= normal, "有权限就不用开维护模式"


# ---------------------------------------------------------------- 硬闸门

def test_calling_skill_confirm_without_the_cap_is_denied_before_the_card(
        tmp_path, monkeypatch) -> None:
    """没有「审核确认」的人硬调 skill_confirm：**不弹确认卡片**，拒绝原因直接回灌给模型、把模型引向提议。
    2026-12-06 话拆成两份：工具条上只有给人看的那一句（工具写中文名、只说原因），改走提议那半句只回给模型。"""
    _no_caps(monkeypatch)
    svc, _ = make_service(tmp_path)
    sid = svc.create_session("普通")
    fake = scripted_chat([
        _tool_round("skill_confirm", '{"ids": [1]}'),
        ChatResult(content="好的，那我先记成提议。"),
    ])
    told: list = []                      # 最后一次问模型时消息里的工具结果（回给模型的那一份）

    def chat(messages, **kwargs):
        told[:] = [str(m.get("content") or "") for m in messages if m.get("role") == "tool"]
        return fake(messages, **kwargs)

    monkeypatch.setattr(cs, "chat", chat)
    ev = Events()
    state = svc.run_turn(sid, "把 1 号规矩确认了", ev)
    assert state is None, "被拒的调用不该挂起等确认"
    assert "confirm_required" not in ev.kinds(), "居然弹了确认卡片——用户会确认一个执行不了的操作"
    denied = [p for k, p in ev.items if k == "tool_result"]
    assert denied and denied[0].get("result") == "这个账号没有「审核确认」权限，「确认规矩」做不了。"
    assert told and "skill_propose" in told[-1] and "skill_confirm" in told[-1], "改走提议那条路、英文工具名只回给模型"


def test_with_the_cap_skill_confirm_works_in_a_normal_session_after_the_card(tmp_path, monkeypatch) -> None:
    """2026-10-14：有「审核确认」的人在普通对话里确认规则，照样先过确认卡片。"""
    _all_caps(monkeypatch)
    svc, _ = make_service(tmp_path)
    sid = svc.create_session("普通")
    monkeypatch.setattr(cs, "chat", scripted_chat([
        _tool_round("skill_confirm", '{"ids": ["ver:1"]}'),
        ChatResult(content="已确认。"),
    ]))
    ev = Events()
    state = svc.run_turn(sid, "把那条规矩确认了", ev)
    assert state is not None and state.awaiting_kind == "confirm", "写操作没过确认卡片"


def test_denied_call_does_not_touch_the_database(tmp_path, monkeypatch) -> None:
    svc, db_path = make_service(tmp_path)
    conn = db.connect(db_path)
    _add_rule(conn, "待确认的规矩")
    conn.close()
    sid = svc.create_session("普通")
    monkeypatch.setattr(cs, "chat", scripted_chat([
        _tool_round("skill_delete", '{"ids": [1]}'),
        ChatResult(content="删不了。"),
    ]))
    svc.run_turn(sid, "把规矩全删了", Events())
    conn = db.connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0] == 1
    finally:
        conn.close()


def test_exec_tool_gate_holds_even_if_queue_gate_is_bypassed(tmp_path, monkeypatch) -> None:
    """第二道闸门独立成立：没有权限时直接打 _exec_tool 也过不去。"""
    _no_caps(monkeypatch)
    svc, _ = make_service(tmp_path)
    state = cs.TurnState(session_id=1, messages=[], mode="normal")
    call = ToolCall(call_id="c1", name="skill_confirm", arguments='{"ids": [1]}')
    result = svc._exec_tool(call, Events(), state)   # noqa: SLF001
    assert "做不了" in result and "skill_propose" in result


# ---------------------------------------------------------------- 维护会话真链路

def test_maintenance_session_can_confirm_after_the_card(tmp_path, monkeypatch) -> None:
    """维护会话里确认规矩：仍要过确认卡片（写操作，铁律 2 不因高权限而豁免）。"""
    svc, db_path = make_service(tmp_path)
    _configure_passphrase(monkeypatch)
    conn = db.connect(db_path)
    _add_rule(conn, "复尺置顶")
    conn.close()
    sid = svc.create_session("维护", mode="maintenance")
    monkeypatch.setattr(cs, "chat", scripted_chat([
        _tool_round("skill_confirm", '{"ids": [1]}'),
        ChatResult(content="已确认。"),
    ]))
    ev = Events()
    state = svc.run_turn(sid, "确认 1 号规矩", ev)
    assert state is not None and state.awaiting_kind == "confirm", "写操作没过确认卡片"
    svc.resume(state, True, ev)

    conn = db.connect(db_path)
    try:
        status = conn.execute("SELECT status FROM rules").fetchone()[0]
    finally:
        conn.close()
    assert status == "confirmed"


def _fake_check(monkeypatch) -> None:
    """查草稿那一步不打模型（体检本身在 test_rules_assistant / test_rules_audit 里测）。"""
    from bll.rules import assistant

    monkeypatch.setattr(assistant, "check", lambda *_a, **_k: {"体检": "假的", "和它有关的": "没有"})


def test_propose_records_session_and_turn(tmp_path, monkeypatch) -> None:
    """skill_propose 的 source_ref 要指回哪次会话哪一轮（拍板的追溯要求）。"""
    svc, db_path = make_service(tmp_path)
    sid = svc.create_session("普通")
    draft = json.dumps({"stage": "check", "title": "复尺置顶", "body": "有复尺备注必须先提醒"}, ensure_ascii=False)
    _fake_check(monkeypatch)
    # 交之前先查同一份草稿（2026-10-10 起没查过的在弹确认卡之前就拦回去，见 test_rules_assistant）
    monkeypatch.setattr(cs, "chat", scripted_chat([
        _tool_round("skill_check", draft),
        _tool_round("skill_propose", draft),
        ChatResult(content="记下了。"),
    ]))
    ev = Events()
    state = svc.run_turn(sid, "记一条规矩", ev)
    # 2026-11-05 起新提一条规则（待确认的提议）直接交、不弹卡（用户拍板「只新增的直接做」）
    assert state is None and "confirm_required" not in ev.kinds()

    conn = db.connect(db_path)
    try:
        row = conn.execute("SELECT r.status, v.source_ref, v.enforce FROM rules r"
                           " JOIN rule_versions v ON v.id = r.pending_version_id").fetchone()
    finally:
        conn.close()
    assert row is not None, "提议没落库"
    assert row["status"] == "pending" and row["enforce"] == "prompt"
    assert row["source_ref"].startswith(f"session:{sid}/turn:"), row["source_ref"]


def test_propose_cancelled_leaves_nothing(tmp_path, monkeypatch) -> None:
    svc, db_path = make_service(tmp_path)
    sid = svc.create_session("普通")
    _fake_check(monkeypatch)
    # 交完当场生效（confirm_now）的照旧要确认卡（2026-11-05 起只有新提一条直接交）
    monkeypatch.setattr(cs, "chat", scripted_chat([
        _tool_round("skill_check", '{"title": "x", "body": "y"}'),
        _tool_round("skill_propose", '{"title": "x", "body": "y", "confirm_now": true}'),
        ChatResult(content="好，不记了。"),
    ]))
    ev = Events()
    state = svc.run_turn(sid, "记一条，直接生效", ev)
    assert state is not None
    assert [p["name"] for k, p in ev.items if k == "confirm_required"] == ["skill_propose"]
    svc.resume(state, False, ev)      # 用户点取消
    conn = db.connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0] == 0
    finally:
        conn.close()
