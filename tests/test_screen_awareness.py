# -*- coding: utf-8 -*-
"""明言AI 看得见另外半边屏幕（2026-12-12 用户第 8 条：「明言AI 不知道用户在哪一页、在做什么，起码要读得到另外半边屏幕上的任务」）。

要钉住的：
- `bll/agent/env.py`：每一种位置怎么说、他正在用的那一页标出来、每页几行每行几个字整段几个字的上限（超了从不是他正在用的
  那一页的行起删）、没有 `screens` 时与原先一字不差、当前单从检索栏来时照实说、`screen_text` 认页名 / 位置词、不在屏幕上照实说；
  上限的代码缺省与随包模板逐格相等。
- 「看屏幕上的页面」（`screen_read`）：常驻、只读、不碰库、有中文名、不算库里的记录；这一轮没交屏幕就不摆；
  点卡回程交来新的快照，工具读到的是新的、messages 里一条都不多插；`ChatResumeWorker` 把它交下去。
零联网（假模型）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

import bll.ai.chat_service as cs  # noqa: E402
from bll.agent import env  # noqa: E402
from bll.ai import tools  # noqa: E402
from bll.ai.llm_client import ChatResult, ToolCall  # noqa: E402
from bll.store import db  # noqa: E402

RAW = {"page": "orders", "page_title": "资源",
       "order": {"order_id": 12, "order_no": "", "customer": "山东冠鲁", "project": "A 地块"},
       "inbox": "收到 18；没收到 3（重要 1）", "format_files": ["合同.pdf", "料单.xls"], "format_notes": True}


def _screen(key, title, role, *, active=False, lines=(), detail=""):
    return {"key": key, "title": title, "role": role, "active": active, "lines": list(lines), "detail": detail}


# ---------------------------------------------------------------- 那一段怎么写

def test_no_screens_means_the_old_text_word_for_word():
    old = env.note(RAW)
    assert env.note({**RAW, "host": "panel", "minimized": False, "screens": []}) == old
    assert "用户此刻在「资源」页" in old and "screen_read" not in old


def test_every_role_has_its_own_words_and_the_active_page_is_marked():
    raw = {"page": "chat", "page_title": "明言AI", "host": "panel", "screens": [
        _screen("format", "整理", "work", active=True, lines=["转成什么格式：转 Excel"]),
        _screen("check", "核对", "window", lines=["核对框 1 · 范本：a.xls"]),
        _screen("quote", "报价", "dock", lines=["x"]),
    ]}
    text = env.note(raw)
    assert "用户此刻在明言AI 里说话（明言AI 在右半边）。" in text
    assert "左边「整理」页（他正在用的就是这一页）此刻：" in text
    assert "  转成什么格式：转 Excel" in text
    assert "单独窗口里的「核对」页此刻：" in text and "眼睛小窗里的「报价」此刻：" in text
    assert env.SCREEN_TAIL in text and "「这一页」「屏幕上的」" in text
    # 用户这一次不在「资源」页那一行：明言AI 在哪儿代替了页名那一行
    assert "用户此刻在「明言AI」页" not in text
    for role, words in (("left", "工作区左半边「甲」页"), ("right", "工作区右半边「甲」页"),
                        ("under", "明言AI 占满窗口之前停在「甲」页"), ("minimized", "主窗口最小化着，最小化前停在「甲」页")):
        got = env.note({"page": "chat", "page_title": "明言AI", "host": "page",
                        "screens": [_screen("a", "甲", role, lines=["l"])]})
        assert words in got and "明言AI 占满窗口" in got
    # 明言AI 不在右半边时 work 那一页不叫「左边」
    got = env.note({"page": "format", "page_title": "整理", "host": "closed",
                    "screens": [_screen("format", "整理", "work", lines=["l"])]})
    assert "工作区「整理」页此刻：" in got and "用户此刻在「整理」页" in got


def test_the_order_line_says_where_the_current_order_comes_from():
    raw = {**RAW, "order": {**RAW["order"], "source": "search"}}
    assert "资源页检索栏「订单号」里填着这一单（当前单）：" in env.note(raw)
    assert "资源页打开着的订单文件夹（当前单）：" in env.note({**RAW, "order": {**RAW["order"], "source": "folder"}})


def test_format_files_are_not_said_twice_when_the_format_page_is_on_screen():
    raw = {**RAW, "host": "panel", "screens": [_screen("format", "整理", "work", lines=["要转的文件：合同.pdf"])]}
    assert "整理页「要转的文件」框里放着" not in env.note(raw)
    # 那一块只交了页名（时间不够、摘不出）时照旧另说一句
    raw["screens"][0]["lines"] = []
    assert "整理页「要转的文件」框里放着：合同.pdf、料单.xls" in env.note(raw)


def test_limits_lines_per_page_chars_per_line_and_the_whole_note(monkeypatch):
    raw = {"page": "chat", "page_title": "明言AI", "host": "panel", "screens": [
        _screen("format", "整理", "work", active=True, lines=[f"甲{i}" for i in range(20)]),
        _screen("check", "核对", "window", lines=["乙" * 500] * 8),
    ]}
    text = env.note(raw)
    assert "  甲7" in text and "  甲8" not in text, "每页只摆 page_lines 行"
    long_line = next(x for x in text.splitlines() if x.startswith("  乙"))
    assert len(long_line) == 2 + env.SCREEN_DEFAULT["line_chars"] and long_line.endswith("…")
    # 整段封顶：从不是他正在用的那一页起删、表头留着
    from bll import config

    monkeypatch.setattr(config, "load_ai_routing_config", lambda: {"agent": {"screen": {"note_chars": 300}}})
    assert env.screen_limits()["note_chars"] == 600, "整段上限不少于 600（少了连正在用的那一页一行都摆不下）"
    small = env.note(raw)
    assert len(small) <= 600 and "  甲0" in small
    assert "单独窗口里的「核对」页此刻：" in small and small.count("  乙") < 8, "先删不是正在用的那一页"
    assert all(f"  甲{i}" in small for i in range(8)), "正在用的那一页一行没删"
    assert "左边「整理」页（他正在用的就是这一页）此刻：" in small


def _assist(n: int) -> dict:
    return {"items": [{"key": f"k{i}", "label": f"第{i}项要求", "group": "重要", "value": "未提供",
                       "recommended": "精磨四边", "why": "客户以前三单都写的是精磨四边，这次照旧"} for i in range(n)],
            "next": ["出合同"], "state": "信息补充中"}


def test_a_long_order_assistant_block_does_not_wipe_the_page_he_is_on():
    """复核（2026-12-12）：订单助手卡摆满 20 项、审单详情那一句 400 字时，原先只会删屏幕上的行——他正在用的那一页删得
    只剩表头，整段还超了上限（1844 > 1800）。现在先缩那一截，正在用的那一页的字留着、上限守住，表头底下不空着。"""
    page = _screen("orders", "资源", "work", active=True,
                   lines=["订单文件夹：山东冠鲁 · A 地块", "页签：文件", "文件 12 份：合同.pdf、料单.xls", "合同预览：加工承揽合同"])
    raw = {**RAW, "page": "chat", "page_title": "明言AI", "host": "panel", "inbox": "收到 18；" + "长" * 400,
           "order_assist": _assist(20), "screens": [page]}
    text = env.note(raw)
    cap = env.SCREEN_DEFAULT["note_chars"]
    assert len(text) <= cap, "上限守住"
    for line in page["lines"]:
        assert "  " + line in text, "他正在用的那一页的字都在"
    # 再挤一点（上限压到 600）：那一页至少留前两行，订单助手缩成几项、说出没摆下几项
    from bll import config

    small_raw = {**raw, "screens": [page, _screen("check", "核对", "window", lines=["c" * 100])]}
    import pytest as _pytest

    mp = _pytest.MonkeyPatch()
    try:
        mp.setattr(config, "load_ai_routing_config", lambda: {"agent": {"screen": {"note_chars": 1200}}})
        small = env.note(small_raw)
    finally:
        mp.undo()
    assert len(small) <= 1200
    assert "  订单文件夹：山东冠鲁 · A 地块" in small and "  页签：文件" in small
    assert "项这里没摆下" in small
    lines = small.splitlines()
    for i, line in enumerate(lines):
        if line.endswith("此刻："):
            assert i + 1 < len(lines) and lines[i + 1].startswith("  "), f"表头「{line}」底下不许空着"
    # 不是正在用的那一页的行删光了：表头底下照实说没摆下；要护着的那一页留到 floor 行
    blocks = [("左边「资源」页此刻：", ["  甲"], True), ("单独窗口里的「核对」页此刻：", ["  " + "乙" * 150] * 3, False)]
    fitted = env._fit(["头"], blocks, ["尾"], 60, floor=1)
    assert fitted == ["头", "左边「资源」页此刻：", "  甲", "单独窗口里的「核对」页此刻：", env.TRIMMED_LINE, "尾"]
    # 本来就没摘到字的那一页：写没摘到，不空着
    bare = env.note({**RAW, "host": "panel", "screens": [_screen("check", "核对", "work", active=True)]})
    assert env.UNREAD_LINE in bare


def test_a_hidden_page_under_the_full_chat_is_not_called_the_one_in_use():
    """复核（2026-12-12）：明言AI 占满窗口时底下压着的那一页看不见，原先也标「他正在用的就是这一页」，与上一行
    「用户此刻在明言AI 里说话（明言AI 占满窗口）」打架。现在不标；「这一页」照旧认得到它。"""
    raw = {"page": "chat", "page_title": "明言AI", "host": "page",
           "screens": [_screen("home", "首页", "under", active=True, lines=["待办：给冠鲁回电话"], detail="首页全文")]}
    text = env.note(raw)
    assert env.ACTIVE_MARK not in text and "明言AI 占满窗口之前停在「首页」页" in text
    assert "首页全文" in env.screen_text(raw, "这一页")
    mini = env.note({**raw, "screens": [_screen("format", "整理", "minimized", lines=["l"])]})
    assert env.ACTIVE_MARK not in mini


def test_env_note_switched_off_sends_no_screen_text(tmp_path, monkeypatch):
    """复核（2026-12-12）：`agent.env_note` 关着时原先只是不摆「看屏幕上的页面」，模型照名字调照样拿到屏幕上的全部字。
    现在三道都拦：`ChatService` 收到就拿掉 `screens`、工具回「没拿到」、这一段不发。"""
    monkeypatch.setattr(env, "enabled", lambda: False)
    spec = tools.TOOLS["screen_read"]
    ctx = tools.ToolContext(session_id=1, mode="normal", source_ref="",
                            env={"screens": [_screen("format", "整理", "work", detail="屏幕上的字")]})
    assert spec.handler(None, {}, ctx) == env.NO_SCREENS
    svc, _db = _service(tmp_path)
    sent: list = []
    monkeypatch.setattr(cs, "chat", _scripted([ChatResult(tool_calls=[ToolCall("c1", "screen_read", "{}")]),
                                               ChatResult(content="好。")], sent))
    sid = svc.create_session("聊")
    svc.run_turn(sid, "看看这一页", lambda *_a: None,
                 env={**RAW, "host": "panel", "screens": [_screen("format", "整理", "work", detail="屏幕上的字")]})
    assert "screen_read" not in sent[0]["tools"]
    assert all("屏幕上的字" not in str(m.get("content") or "") for m in sent[-1]["messages"]), "一个字都没到模型那儿"


def test_the_fixed_prompt_does_not_promise_a_screen_every_turn():
    """复核（2026-12-12）：固定提示词原先写「每一轮都有『应用此刻的样子』…别反问他在哪一页」、常驻名单里写着
    「看屏幕上的页面」，可网页版与开关关着时那一段与那个工具都没有，模型被叫着别问、只能猜。现在说清没有时照实问。"""
    prompt = (ROOT / "config" / "prompt_chat.md").read_text(encoding="utf-8")
    sec = prompt[prompt.index("【你看得见的界面】"):prompt.index("【工具分组】")]
    assert "每一轮用户那句话前面有一段" not in sec
    assert "这一轮没有那一段" in sec and "照实问" in sec
    resident = prompt[prompt.index("常驻的工具只有"):].split("；", 1)[0]
    assert "电脑版拿到屏幕上的页时还有看屏幕上的页面" in resident
    assert resident.replace("（电脑版拿到屏幕上的页时还有看屏幕上的页面）", "").count("看屏幕上的页面") == 0
    desc = tools.TOOLS["open_tools"].description
    assert "电脑版拿到屏幕上的页时还有看屏幕上的页面" in desc


def test_screen_limits_clamp_and_match_the_shipped_template(monkeypatch):
    shipped = yaml.safe_load((ROOT / "config" / "ai_routing.example.yaml").read_text(encoding="utf-8"))
    assert shipped["agent"]["screen"] == env.SCREEN_DEFAULT, "代码缺省与随包模板逐格相等（铁律 4）"
    from bll import config

    monkeypatch.setattr(config, "load_ai_routing_config", lambda: {"agent": {"screen": {
        "pages_max": 99, "page_lines": 0, "line_chars": "abc", "note_chars": True, "budget_ms": 1e30}}})
    got = env.screen_limits()
    assert got["pages_max"] == 8 and got["page_lines"] == 1
    assert got["line_chars"] == env.SCREEN_DEFAULT["line_chars"] and got["note_chars"] == env.SCREEN_DEFAULT["note_chars"]
    assert got["budget_ms"] == 500
    monkeypatch.setattr(config, "load_ai_routing_config", lambda: {"agent": "坏的"})
    assert env.screen_limits() == env.SCREEN_DEFAULT


def test_screen_text_finds_pages_by_key_title_or_place():
    raw = {"host": "panel", "screens": [
        _screen("format", "整理", "work", active=True, lines=["l1"], detail="整理全文"),
        _screen("check", "核对", "window", lines=["c1"]),
    ]}
    assert "整理全文" in env.screen_text(raw, "format") and "整理全文" in env.screen_text(raw, "「整理」页")
    assert "整理全文" in env.screen_text(raw, "左边") and "核对" not in env.screen_text(raw, "左边")
    got = env.screen_text(raw, "单独窗口")
    assert "c1" in got and "整理全文" not in got
    both = env.screen_text(raw, "")
    assert both.index("整理全文") < both.index("c1"), "不给页名：全部，正在用的那一页在前"
    assert env.screen_text(raw, "报价") == "此刻屏幕上没有「报价」页；在屏幕上的是：「整理」、「核对」。"
    assert env.screen_text({}, "") == env.NO_SCREENS
    assert "不是库里的记录" in both


# ---------------------------------------------------------------- 工具

def test_screen_read_is_resident_readonly_offline_and_named():
    from bll.ai import evidence_table
    from bll.ai.tool_names import TOOL_NAME_ZH

    spec = tools.TOOLS["screen_read"]
    assert spec.readonly and spec.needs_ctx and spec.needs_db is False and spec.surface == "data"
    assert "screen_read" in tools.CORE_TOOLS and tools.group_of("screen_read") == ""
    assert TOOL_NAME_ZH["screen_read"] == "看屏幕上的页面"
    assert "看屏幕上的页面" in tools.TOOLS["open_tools"].description
    assert "screen_read" in evidence_table.NOT_RECORDS
    ctx = tools.ToolContext(session_id=1, mode="normal", source_ref="", env={"screens": [
        _screen("format", "整理", "work", detail="框里两份")]})
    assert "框里两份" in spec.handler(None, {"page": "整理"}, ctx)
    assert spec.handler(None, {}, tools.ToolContext(session_id=1, mode="normal", source_ref="")) == env.NO_SCREENS


def _service(tmp_path):
    db_path = str(tmp_path / "screen.db")
    db.connect(db_path).close()
    return cs.ChatService(db_path=db_path), db_path


def _scripted(responses, sent):
    queue = list(responses)

    def fake(messages, **kw):
        sent.append({"messages": [dict(m) for m in messages],
                     "tools": [t["function"]["name"] for t in (kw.get("tools") or [])]})
        return queue.pop(0)

    return fake


def test_the_tool_is_offered_only_when_the_turn_carries_screens(tmp_path, monkeypatch):
    svc, _db = _service(tmp_path)
    sent: list = []
    monkeypatch.setattr(cs, "chat", _scripted([ChatResult(content="好。"), ChatResult(content="好。"),
                                               ChatResult(content="好。")], sent))
    sid = svc.create_session("聊")
    svc.run_turn(sid, "你好", lambda *_a: None)
    svc.run_turn(sid, "你好", lambda *_a: None, env=RAW)
    svc.run_turn(sid, "你好", lambda *_a: None,
                 env={**RAW, "host": "panel", "screens": [_screen("format", "整理", "work", lines=["l"])]})
    assert "screen_read" not in sent[0]["tools"], "网页版不交快照：不摆"
    assert "screen_read" not in sent[1]["tools"], "交了快照、没有屏幕上的页：不摆"
    assert "screen_read" in sent[2]["tools"]


def test_a_resume_brings_the_fresh_screen_without_injecting_messages(tmp_path, monkeypatch):
    from bll.store.customers import create_customer

    svc, db_path = _service(tmp_path)
    conn = db.connect(db_path)
    create_customer(conn, "冠鲁玻璃", {"phone": "0533-1"})
    conn.close()
    sent: list = []
    args = json.dumps({"customer": "冠鲁玻璃", "fields": {"phone": "0533-2"}}, ensure_ascii=False)
    monkeypatch.setattr(cs, "chat", _scripted([
        ChatResult(tool_calls=[ToolCall("c1", "update_customer_info", args)]),
        ChatResult(tool_calls=[ToolCall("c2", "screen_read", "{}")]),
        ChatResult(content="看到了。"),
    ], sent))
    old = {**RAW, "host": "panel", "screens": [_screen("format", "整理", "work", detail="旧的屏幕")]}
    new = {**RAW, "host": "panel", "screens": [_screen("check", "核对", "work", detail="新的屏幕")]}
    sid = svc.create_session("聊")
    state = svc.run_turn(sid, "改电话", lambda *_a: None, env=old)
    assert state is not None and state.awaiting
    before = len(state.messages)
    assert svc.resume(state, True, lambda *_a: None, env=new) is None
    after = sent[1]["messages"]
    assert len(after) == before + 1 and after[-1]["role"] == "tool", "回程只多工具结果那一条，不插 system"
    result = next(m["content"] for m in sent[2]["messages"] if m.get("tool_call_id") == "c2")
    assert "新的屏幕" in result and "旧的屏幕" not in result


def test_the_resume_worker_hands_the_snapshot_down(monkeypatch):
    from bll.ai.stream import ChatResumeWorker

    got: dict = {}

    class Svc:
        def resume(self, state, approved, on_event, **kw):
            got.update(kw)
            return None

    worker = ChatResumeWorker(Svc(), object(), True, env={"screens": [1]})
    worker.run()
    assert got["env"] == {"screens": [1]}
    plain = ChatResumeWorker(Svc(), object(), True)
    plain.run()
    assert got["env"] is None, "没交 = 照用这一轮开头那一份"
