# -*- coding: utf-8 -*-
"""助手自己跑（2026-12-15，`bll/agent/autorun.py` + `ChatService.run_turn(unattended=True)` / `park` / `parked`）。

用户原话：「现在的明言大脑里没法由用户自己创造一个符合自己工作流的agent……现在系统性构建一套"agent创建"的0学习成本的模式。」
问「建好的助手怎么开始干活」时选了「还要能自己跑」（挂在定时、新文件进来上）。

钉住的口径：
- 定时：到点（北京时间）跑一次；关着机错过的在 `catchup_hours` 之内补最近那一次，超过不补；设上之前的那一次不补；
  每个触发每天最多 `max_runs_per_day` 次。
- 有新文件：只认设上之后进来的、挂在订单上的、这个人看得见的；按客户、单据类型筛；筛掉的也算看过；最新那一份进来
  不到 `files_settle_s` 秒先攒着。
- 抢着跑只跑一份（同一个人开着两台电脑）。
- 没人看着的一轮：`user_said` 不认（这一句是程序写的）、要弹卡的**一项都不做**、整轮挂起；启用卡、选项卡、读屏不做；
  人打开那个对话接回那一轮，点确认才做；另一台电脑先点了这台不做；人自己往下说了一句，挂着的那一轮作废。
身份用 monkeypatch 钉住（同 `tests/test_work_modes.py`），库是临时 SQLite，模型是按顺序吐结果的假模型。
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bll.ai.chat_service as cs  # noqa: E402
from bll.agent import autorun  # noqa: E402
from bll.agent import tasks as agent_tasks  # noqa: E402
from bll.ai import work_modes  # noqa: E402
from bll.ai.llm_client import ChatResult, ToolCall  # noqa: E402
from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.store import db  # noqa: E402
from tests.test_chat_service import Events, _phone_of, _with_customer, scripted_chat  # noqa: E402

CONF = dict(autorun.DEFAULTS)


@pytest.fixture
def me(monkeypatch):
    ident = Identity("sales", "basic", "cloud", "jxqc", caps=())
    monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
    monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: ident.username)
    return ident


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    """一份临时库；`db.connect()` 不带路径的（`sweep` 里那几下）也连它。"""
    path = str(tmp_path / "autorun.db")
    real = db.connect
    monkeypatch.setattr(db, "connect", lambda p=None, *a, **k: real(p or path, *a, **k))
    real(path).close()
    return path


@pytest.fixture
def conn(db_path):
    c = db.connect(db_path)
    yield c
    c.close()


def _mode(conn, name="对账助手") -> work_modes.WorkMode:
    ok, said, mode = work_modes.save(conn, name=name, instructions="把新来的对账单核一遍，对不上的列出来。",
                                     groups=("orders",))
    assert ok, said
    return mode


def _order(conn, no="JX001", customer="信义玻璃") -> int:
    cur = conn.execute("INSERT INTO orders(order_no, customer) VALUES(?, ?)", (no, customer))
    conn.commit()
    return int(cur.lastrowid)


def _file(conn, order_id, name="对账单.xlsx", doc_kind="", created_at="2026-12-15 07:00:00") -> int:
    cur = conn.execute("INSERT INTO files(order_id, src_path, doc_kind, created_at) VALUES(?, ?, ?, ?)",
                       (order_id, f"C:/in/{name}", doc_kind, created_at))
    conn.commit()
    return int(cur.lastrowid)


def _set(conn, mode, kind="daily", **kw) -> autorun.Trigger:
    ok, said, trig = autorun.set_trigger(conn, mode_key=mode.key, name=mode.name, kind=kind, **kw)
    assert ok, said
    return trig


def _at(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M")


# ---------------------------------------------------------------- 定时

def test_daily_is_due_once_after_its_time_and_not_again(conn, me):
    trig = _set(conn, _mode(conn), "daily", at="8:00")
    trig.set_at = "2026-12-14 20:00"
    assert autorun.due_slot(trig, _at("2026-12-15 07:59"), CONF) == ""
    assert autorun.due_slot(trig, _at("2026-12-15 08:00"), CONF) == "2026-12-15 08:00"
    won = autorun.claim(conn, trig, _at("2026-12-15 08:00"), slot="2026-12-15 08:00", conf=CONF)
    assert won is not None and won.last_slot == "2026-12-15 08:00"
    assert autorun.due_slot(won, _at("2026-12-15 09:00"), CONF) == ""
    assert autorun.due_slot(won, _at("2026-12-16 08:01"), CONF) == "2026-12-16 08:00"
    assert autorun.next_slot(won, _at("2026-12-15 09:00")) == _at("2026-12-16 08:00")


def test_a_missed_time_is_caught_up_only_within_the_window_and_not_before_it_was_set(conn, me):
    trig = _set(conn, _mode(conn), "daily", at="08:00")
    trig.set_at = "2026-12-14 20:00"
    assert autorun.due_slot(trig, _at("2026-12-15 19:59"), CONF) == "2026-12-15 08:00"     # 关着机，开机补
    assert autorun.due_slot(trig, _at("2026-12-15 20:01"), CONF) == ""                      # 超过 12 小时不补
    trig.set_at = "2026-12-15 09:00"
    assert autorun.due_slot(trig, _at("2026-12-15 10:00"), CONF) == ""                      # 设上之前的那一次不补


def test_weekly_only_on_its_days(conn, me):
    trig = _set(conn, _mode(conn), "weekly", at="09:30", weekdays="一、三")
    trig.set_at = "2026-12-01 00:00"
    assert trig.weekdays == (1, 3) and trig.describe() == "每周一、三 09:30"
    assert autorun.due_slot(trig, _at("2026-12-15 10:00"), CONF) == ""          # 12-15 是周二，周一那次过了 12 小时
    assert autorun.due_slot(trig, _at("2026-12-16 09:31"), CONF) == "2026-12-16 09:30"
    assert autorun.next_slot(trig, _at("2026-12-16 10:00")) == _at("2026-12-21 09:30")


def test_runs_per_day_are_capped(conn, me):
    trig = _set(conn, _mode(conn), "daily", at="08:00")
    trig.set_at = "2026-12-14 00:00"
    trig.runs = {"2026-12-15": CONF["max_runs_per_day"]}
    assert autorun.due_slot(trig, _at("2026-12-15 08:01"), CONF) == ""
    assert autorun.claim(conn, trig, _at("2026-12-15 08:01"), slot="2026-12-15 08:00", conf=CONF) is None


def test_two_computers_cannot_both_take_the_same_run(conn, me):
    _set(conn, _mode(conn), "daily", at="08:00")
    here = autorun.load_mine(conn)[0]
    there = autorun.load_mine(conn)[0]
    now = _at("2026-12-15 08:00")
    assert autorun.claim(conn, here, now, slot="2026-12-15 08:00", conf=CONF) is not None
    assert autorun.claim(conn, there, now, slot="2026-12-15 08:00", conf=CONF) is None
    again = autorun.reload(conn, there)
    assert again.last_slot == "2026-12-15 08:00" and again.runs == {"2026-12-15": 1}


def test_bad_settings_are_refused_in_words(conn, me):
    mode = _mode(conn)
    for kw, said in (({"kind": "hourly"}, "没说清怎么自己跑"), ({"kind": "daily", "at": "早上"}, "几点跑没说清"),
                     ({"kind": "weekly", "at": "8:00"}, "每周哪几天跑没说清"),
                     ({"kind": "files", "doc_kind": "不存在的单"}, "没有「不存在的单」这种单据类型")):
        ok, why, trig = autorun.set_trigger(conn, mode_key=mode.key, name=mode.name, **kw)
        assert not ok and trig is None and said in why, kw


def test_nobody_logged_in_means_no_trigger(conn, monkeypatch):
    monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: "")
    ok, said, _ = autorun.set_trigger(conn, mode_key="custom:1", name="x", kind="daily", at="08:00")
    assert not ok and said == "没登录，助手不能自己跑。"
    assert not autorun.allowed()


def test_turn_off_keeps_the_row_but_stops_it(conn, me):
    mode = _mode(conn)
    _set(conn, mode, "daily", at="08:00")
    ok, said = autorun.turn_off(conn, mode.key)
    assert ok and said == "「对账助手」不再自己跑了。"
    trig = autorun.find(conn, mode.key)
    assert trig is not None and not trig.enabled
    assert autorun.due_slot(trig, _at("2026-12-15 08:01"), CONF) == ""


# ---------------------------------------------------------------- 有新文件

def test_new_files_start_after_the_trigger_was_set_and_filter(conn, me):
    a, b = _order(conn, "JX001", "信义玻璃"), _order(conn, "JX002", "南玻")
    old = _file(conn, a, "老的.xlsx")
    trig = _set(conn, _mode(conn), "files", customer="信 义", doc_kind="")
    assert trig.last_file_id == old                                   # 不翻旧账
    loose = conn.execute("INSERT INTO files(order_id, src_path) VALUES(NULL, 'C:/in/散的.pdf')").lastrowid
    conn.commit()
    mine = _file(conn, a, "新对账单.xlsx")
    _file(conn, b, "别家的.xlsx")
    files, upto = autorun.new_files(conn, trig, CONF)
    assert [f["file_id"] for f in files] == [mine] and files[0]["name"] == "新对账单.xlsx"
    assert files[0]["order_no"] == "JX001" and files[0]["customer"] == "信义玻璃"
    assert upto > loose and upto > mine                               # 筛掉的也算看过
    autorun.skip_files(conn, trig, upto)
    assert autorun.new_files(conn, autorun.reload(conn, trig), CONF) == ([], upto)


def test_new_files_only_from_orders_this_person_can_see(conn, me, monkeypatch):
    from bll.auth import limits

    seen, hidden = _order(conn, "JX001"), _order(conn, "JX002")
    trig = _set(conn, _mode(conn), "files")
    _file(conn, hidden, "看不见的.xlsx")
    want = _file(conn, seen, "看得见的.xlsx")
    monkeypatch.setattr(limits, "filtering", lambda *a, **k: True)
    monkeypatch.setattr(limits, "orders_where", lambda alias="o", *a, **k: f"{alias}.id = {seen}")
    files, _ = autorun.new_files(conn, trig, CONF)
    assert [f["file_id"] for f in files] == [want]


def test_new_files_by_doc_kind_and_capped(conn, me):
    from bll.store.customer_overview import DOC_KIND_ZH

    code = next(iter(DOC_KIND_ZH))
    order = _order(conn)
    trig = _set(conn, _mode(conn), "files", doc_kind=DOC_KIND_ZH[code])
    assert trig.doc_kind == code
    _file(conn, order, "别的.pdf", doc_kind="zzz")
    ids = [_file(conn, order, f"{i}.xlsx", doc_kind=code) for i in range(4)]
    files, upto = autorun.new_files(conn, trig, dict(CONF, max_files=3))
    assert [f["file_id"] for f in files] == ids[:3] and upto == ids[2]   # 攒满了停在最后那一份，后面的下一次


def test_a_kind_trigger_still_gets_unsorted_files_and_is_told_to_look(conn, me):
    """2026-12-15 真跑：《滨河花园5号楼下单表.xlsx》进了单，按文件名认不出类型、记成未分类，「有新料单就跑」的助手没动、
    这一份还被当看过了。限了单据类型的，没分类的也交，开头那句让它先看是不是这一种；分了别的类的照旧不交。"""
    order = _order(conn)
    trig = _set(conn, _mode(conn), "files", doc_kind="料单")
    assert trig.doc_kind == "material_list"
    other = _file(conn, order, "合同.pdf", doc_kind="contract")
    loose = _file(conn, order, "下单表.xlsx", doc_kind="unknown")
    blank = _file(conn, order, "明细.xlsx", doc_kind="")
    named = _file(conn, order, "料单.xlsx", doc_kind="material_list")
    files, upto = autorun.new_files(conn, trig, CONF)
    assert [f["file_id"] for f in files] == [loose, blank, named] and upto == named and other < loose
    said = autorun.opening(trig, files=files)
    assert "其中 2 份还没分类，先看是不是料单，不是就不做。" in said, said
    assert "这几份还没分类" in autorun.opening(trig, files=files[:2])
    assert "没分类" not in autorun.opening(trig, files=files[2:])
    plain = _set(conn, _mode(conn, "看新文件"), "files")
    assert "没分类" not in autorun.opening(plain, files=files)


def test_files_wait_to_settle():
    files = [{"created_at": "2026-12-15 08:00:00"}, {"created_at": "2026-12-15 08:01:00"}]
    assert autorun.settle_left(files, _at("2026-12-15 08:02"), CONF) == pytest.approx(60.0)
    assert autorun.settle_left(files, _at("2026-12-15 08:03"), CONF) == 0.0
    assert autorun.settle_left([{"created_at": ""}], _at("2026-12-15 08:03"), CONF) == 0.0


# ---------------------------------------------------------------- 看一遍（假服务）

class FakeService:
    """记下被怎么调的；`run_turn` 交一份文件、说一句完。"""

    def __init__(self, calls: list):
        self.calls = calls

    def create_session(self, title="", mode="normal"):
        self.calls.append(("create", mode))
        return 41

    def rename_session(self, sid, title):
        self.calls.append(("rename", title))

    def start_task(self, sid, kind, *, title="", goal="", state=None):
        self.calls.append(("task", kind, title, dict(state or {})))

    def run_turn(self, sid, text, on_event, *, context_files=None, unattended=False):
        assert autorun.is_running(sid)
        self.calls.append(("turn", text, list(context_files or []), unattended))
        on_event("file_ready", {"file_id": 9, "name": "核对结果.xlsx"})
        on_event("done", "核完了")
        return None

    def park(self, state):
        raise AssertionError("没停在卡上，不该挂起")


@pytest.fixture
def allowed(monkeypatch):
    monkeypatch.setattr(autorun, "allowed", lambda: True)


def test_sweep_runs_a_due_time_once(conn, me, allowed):
    mode = _mode(conn)
    trig = _set(conn, mode, "daily", at="08:00")
    trig.set_at = "2026-12-14 00:00"
    autorun._write(conn, trig)                                       # noqa: SLF001
    calls, got = [], []
    now = _at("2026-12-15 08:00")
    results, wait = autorun.sweep(lambda: FakeService(calls), now=now, on_result=got.append)
    assert len(results) == 1 and got == results
    res = results[0]
    assert (res.session_id, res.files_out, res.waiting, res.final) == (41, 1, 0, "核完了")
    assert res.title == "12月15日 08:00 自动" and res.mode_key == mode.key
    assert calls[0] == ("create", mode.key)
    turn = next(c for c in calls if c[0] == "turn")
    assert turn[1].startswith("自动运行：每天 08:00") and turn[3] is True
    task = next(c for c in calls if c[0] == "task")
    assert task[1] == agent_tasks.AUTORUN and task[3]["slot"] == "2026-12-15 08:00"
    assert not autorun.is_running(41)
    assert autorun.find(conn, mode.key).last_session_id == 41
    assert autorun.summary(res) == "对账助手（12月15日 08:00 自动）跑完了：出了 1 份文件。"
    assert 0 < wait <= CONF["poll_minutes"] * 60
    again, _ = autorun.sweep(lambda: FakeService(calls), now=_at("2026-12-15 08:05"))
    assert again == []


def test_sweep_waits_for_files_to_settle_then_hands_them_over(conn, me, allowed):
    mode = _mode(conn)
    order = _order(conn)
    _set(conn, mode, "files")
    fid = _file(conn, order, "对账单.xlsx", created_at="2026-12-15 08:00:00")
    calls: list = []
    results, wait = autorun.sweep(lambda: FakeService(calls), now=_at("2026-12-15 08:01"))
    assert results == [] and 50 <= wait <= 62                          # 还在攒：一分钟后再看
    results, _ = autorun.sweep(lambda: FakeService(calls), now=_at("2026-12-15 08:03"))
    assert len(results) == 1
    turn = next(c for c in calls if c[0] == "turn")
    assert turn[2] == [{"file_id": fid, "name": "对账单.xlsx"}] and "《对账单.xlsx》" in turn[1]
    assert autorun.find(conn, mode.key).last_file_id == fid
    assert autorun.sweep(lambda: FakeService(calls), now=_at("2026-12-15 08:10"))[0] == []


def test_sweep_skips_a_deleted_assistant_and_does_nothing_when_not_allowed(conn, me, monkeypatch):
    mode = _mode(conn)
    trig = _set(conn, mode, "daily", at="08:00")
    trig.set_at = "2026-12-14 00:00"
    autorun._write(conn, trig)                                       # noqa: SLF001
    monkeypatch.setattr(autorun, "allowed", lambda: False)
    assert autorun.sweep(lambda: FakeService([]), now=_at("2026-12-15 08:00"))[0] == []
    monkeypatch.setattr(autorun, "allowed", lambda: True)
    conn.execute("DELETE FROM form_drafts WHERE id = ?", (mode.db_id,))
    conn.commit()
    assert autorun.sweep(lambda: FakeService([]), now=_at("2026-12-15 08:00"))[0] == []


def test_summary_says_only_the_result():
    res = autorun.RunResult(session_id=3, name="对账助手", title="12月15日 08:00 自动", files_out=1, waiting=2)
    assert autorun.summary(res) == "对账助手（12月15日 08:00 自动）停在 2 项改动上，等你确认；出了 1 份文件。"
    assert autorun.summary(autorun.RunResult(name="对账助手", error="连不上模型服务")) == \
        "对账助手这一次没跑成：连不上模型服务"


# ---------------------------------------------------------------- 没人看着的一轮（真服务、假模型）

def _update(phone: str, said: str | None = None) -> str:
    args = {"customer": "冠鲁玻璃", "fields": {"phone": phone}}
    if said is not None:
        args["user_said"] = said
    return json.dumps(args, ensure_ascii=False)


def _run(db_path, monkeypatch, script, conn, me):
    """开一个人建助手、按假模型跑一次没人看着的那一轮；回 (服务, 结果, 触发)。"""
    mode = _mode(conn)
    trig = _set(conn, mode, "daily", at="08:00")
    monkeypatch.setattr(cs, "chat", scripted_chat(script))
    svc = cs.ChatService(db_path=db_path)
    res = autorun.run_once(svc, trig, slot="2026-12-15 08:00", now=_at("2026-12-15 08:00"))
    return svc, res, trig


def test_unattended_ignores_user_said_and_parks_the_card(db_path, conn, me, monkeypatch):
    _with_customer(db_path)
    svc, res, _ = _run(db_path, monkeypatch, [
        # 头一句里有「电话改成」这几个字也不算：那一句是程序写的
        ChatResult(tool_calls=[ToolCall("c1", "update_customer_info", _update("0533-2", "自动运行"))]),
        ChatResult(content="改好了"),
    ], conn, me)
    assert res.error == "" and res.waiting == 1
    assert _phone_of(db_path) == "0533-1", "后台把要确认的改动做了"
    mode_row = conn.execute("SELECT mode, title FROM chat_sessions WHERE id = ?", (res.session_id,)).fetchone()
    assert mode_row["mode"].startswith("custom:") and mode_row["title"] == "12月15日 08:00 自动"
    task = agent_tasks.load(conn, res.session_id)
    assert task.kind == agent_tasks.AUTORUN and "parked" in task.state


def test_screen_tools_are_not_done_unattended(db_path, conn, me, monkeypatch):
    choices = json.dumps({"question": "用哪一份？", "options": ["新的", "老的"]}, ensure_ascii=False)
    seen: list = []
    real = cs.ChatService.run_turn

    def spy(self, sid, text, on_event, **kw):
        def wrap(kind, payload=None):
            seen.append((kind, payload))
            on_event(kind, payload)
        return real(self, sid, text, wrap, **kw)

    monkeypatch.setattr(cs.ChatService, "run_turn", spy)
    _svc, res, _ = _run(db_path, monkeypatch, [
        ChatResult(tool_calls=[ToolCall("c1", "ask_choices", choices)]),
        ChatResult(content="先这样"),
    ], conn, me)
    assert res.waiting == 0 and res.final == "先这样"
    assert not [p for k, p in seen if k == "file_ready"], "没人看着也摆了选项卡"
    result = next(p for k, p in seen if k == "tool_result")
    assert result["result"] == cs.UNATTENDED_SAID


def test_parked_turn_comes_back_and_runs_only_on_confirm(db_path, conn, me, monkeypatch):
    _with_customer(db_path)
    svc, res, _ = _run(db_path, monkeypatch, [
        ChatResult(tool_calls=[ToolCall("c1", "update_customer_info", _update("0533-2"))]),
        ChatResult(content="电话改好了"),
    ], conn, me)
    state, items = svc.parked(res.session_id)
    assert state is not None and len(items) == 1 and items[0]["name"] == "update_customer_info"
    assert state.auto_text and not state.unattended
    other, _ = svc.parked(res.session_id)                  # 另一台电脑也打开了
    ev = Events()
    assert svc.resume(state, True, ev) is None
    assert ev.last("done") == "电话改好了" and _phone_of(db_path) == "0533-2"
    assert svc.parked(res.session_id) == (None, [])
    ev2 = Events()
    assert svc.resume(other, True, ev2) is None
    assert ev2.last("error") == cs.PARKED_GONE                # 那台晚了一步，不再做一遍


def test_talking_in_the_conversation_voids_the_parked_turn(db_path, conn, me, monkeypatch):
    _with_customer(db_path)
    svc, res, _ = _run(db_path, monkeypatch, [
        ChatResult(tool_calls=[ToolCall("c1", "update_customer_info", _update("0533-2"))]),
        ChatResult(content="等你确认"),
    ], conn, me)
    monkeypatch.setattr(cs, "chat", scripted_chat([ChatResult(content="好的，不改了")]))
    assert svc.run_turn(res.session_id, "先别改", Events()) is None
    assert svc.parked(res.session_id) == (None, [])
    assert _phone_of(db_path) == "0533-1"


def test_page_actions_are_not_done_unattended(db_path, conn, me, monkeypatch):
    seen: list = []
    real = cs.ChatService.run_turn

    def spy(self, sid, text, on_event, **kw):
        def wrap(kind, payload=None):
            seen.append((kind, payload))
            on_event(kind, payload)
        return real(self, sid, text, wrap, **kw)

    monkeypatch.setattr(cs.ChatService, "run_turn", spy)
    _svc, res, _ = _run(db_path, monkeypatch, [
        ChatResult(tool_calls=[ToolCall("c1", "open_page", json.dumps({"page": "orders"}))]),
        ChatResult(content="做完了"),
    ], conn, me)
    assert res.waiting == 0 and res.final == "做完了"
    assert not [k for k, _ in seen if k == "ui_action"], "没人看着也去跳页了"
    assert next(p for k, p in seen if k == "tool_result")["result"] == cs.UNATTENDED_SAID
