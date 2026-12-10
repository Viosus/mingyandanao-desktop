"""本机使用记录 + 后台使用画像（2026-10-08）。

用户：「常用功能这个库直接删掉，用户的操作习惯可以 ai 总结直接存进个人记忆。以及现在需要开发在不和 ai 窗口
对话的时候就可以通过用户的使用日志判断用户的使用习惯，通过其做的工作判断 ta 的画像。这个总结在后台自动做，
频率不能太高，占用必须极小，花费最好能控制一下。」

锁的：
- 使用记录只记做了哪类事（字段名单之外的一律丢、值截短），没登录不记，按人读回；
- 画像：记录不够 / 刚总结过不问模型；mock 不存；回来的画像只能是偏好形状、存成这个人一条已确认的
  对话用记忆、位置固定（第二次覆盖不另起）；数字在统计里找不到的那句丢掉；人改过的那一版交给模型时标明；
- 画像只进对话、不进整理；定时器到点才起线程、没到点不起。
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

from bll import use_log  # noqa: E402
from bll.ai import llm_client  # noqa: E402
from bll.knowledge import memory, profile, sources, store  # noqa: E402
from bll.store import db  # noqa: E402

NOW = datetime(2026, 10, 8, 15, 0, 0)
REAL_LLM = {"mock": False, "text": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                                    "model": "qwen3.8-max", "api_key": "sk-test"}}


@pytest.fixture()
def me(monkeypatch):
    monkeypatch.setattr(sources, "current_owner_name", lambda: "zhang")
    monkeypatch.setattr(sources, "current_proposer_label", lambda: "张三（zhang）")
    return "zhang"


@pytest.fixture()
def conn(tmp_path):
    c = db.connect(str(tmp_path / "p.db"))
    yield c
    c.close()


def _fill(n: int, *, owner_ok=True, start: datetime | None = None) -> None:
    """往使用记录里塞 n 条（时间从 start 起每条往后一分钟）。"""
    path = use_log.log_path()
    assert path is not None
    start = start or NOW - timedelta(days=2)
    rows = []
    for i in range(n):
        when = (start + timedelta(minutes=i)).strftime("%Y-%m-%d %H:%M:%S")
        kind = ("page", "convert", "check", "chat")[i % 4]
        row = {"时间": when, "人": "zhang" if owner_ok else "li", "事": kind}
        if kind == "page":
            row["page"] = "整理"
        elif kind == "convert":
            row.update(target="转 Excel", option="加工承揽合同（附明细）", files=1)
        elif kind == "check":
            row.update(mode="ai", boxes=2)
        else:
            row["tools"] = ["读文件"]
        rows.append(json.dumps(row, ensure_ascii=False))
    with open(path, "a", encoding="utf-8") as f:
        f.write("\n".join(rows) + "\n")


def _fake_chat(reply: str, calls: list):
    def chat(messages, **kw):
        calls.append((messages, kw))
        return llm_client.ChatResult(content=reply, finish_reason="stop")
    return chat


# ---------------------------------------------------------------- 使用记录

def test_nothing_is_logged_when_nobody_is_logged_in(monkeypatch) -> None:
    monkeypatch.setattr(sources, "current_owner_name", lambda: "")
    assert use_log.record("page", page="整理") is False
    path = use_log.log_path()
    assert path is None or not path.is_file() or "整理" not in path.read_text(encoding="utf-8-sig")


def test_only_listed_fields_are_kept_and_values_are_short(me) -> None:
    assert use_log.record("convert", target="转 Excel", option="X" * 80, files=3,
                          file_name="冠鲁合同.xls", customer="山东冠鲁") is True
    assert use_log.record("nonsense", page="x") is False
    rows = use_log.read_rows("zhang")
    assert len(rows) == 1
    row = rows[0]
    assert row["事"] == "convert" and row["target"] == "转 Excel" and row["files"] == 3
    assert len(row["option"]) <= 24
    assert "file_name" not in row and "customer" not in row, "文件名、客户名不许进使用记录"


def test_rows_are_read_back_per_person_and_after_a_time(me) -> None:
    _fill(4, start=NOW - timedelta(days=1))
    _fill(3, owner_ok=False)
    assert len(use_log.read_rows("zhang")) == 4
    since = (NOW - timedelta(days=1) + timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M:%S")
    assert len(use_log.read_rows("zhang", since=since)) == 2
    assert use_log.read_rows("") == []


def test_digest_is_counts_only() -> None:
    rows = [{"时间": "2026-10-06 09:10:00", "人": "z", "事": "page", "page": "核对"},
            {"时间": "2026-10-06 14:10:00", "人": "z", "事": "convert", "target": "转 Excel", "option": "订单"},
            {"时间": "2026-10-07 14:30:00", "人": "z", "事": "check", "mode": "ai"},
            {"时间": "2026-10-07 20:00:00", "人": "z", "事": "chat", "tools": ["读文件", "查订单"]},
            {"时间": "2026-10-07 20:05:00", "人": "z", "事": "import", "where": "资源", "files": 3}]
    text = profile.digest(rows)
    assert "有使用记录的天数：2" in text
    assert "核对 1" in text and "转 Excel·订单 1" in text and "AI 核对 1" in text
    assert "导入文件：1 次，共 3 份" in text and "读文件 1" in text
    assert profile.digest([]) == ""


# ---------------------------------------------------------------- 什么时候总结

def test_quick_due_respects_the_last_run_and_the_last_try(me) -> None:
    profile.AUTO, saved = True, profile.AUTO
    try:
        assert profile.quick_due("zhang", now=NOW)
        profile._write_state("zhang", last_run=(NOW - timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S"))
        assert not profile.quick_due("zhang", now=NOW), "24 小时内总结过就不再总结"
        assert profile.quick_due("zhang", now=NOW + timedelta(hours=22))
        profile._write_state("zhang", last_try=(NOW + timedelta(hours=21)).strftime("%Y-%m-%d %H:%M:%S"))
        assert not profile.quick_due("zhang", now=NOW + timedelta(hours=22)), "没成之后隔 6 小时才再试"
        assert not profile.quick_due("", now=NOW)
    finally:
        profile.AUTO = saved


def test_auto_off_in_tests_means_never_due(me) -> None:
    assert profile.AUTO is False, "conftest 会话级兜底：测试全程不跑后台画像"
    assert not profile.quick_due("zhang", now=NOW)


@pytest.fixture()
def auto_on():
    saved = profile.AUTO
    profile.AUTO = True
    yield
    profile.AUTO = saved


def test_too_few_records_never_calls_the_model(me, conn, auto_on, monkeypatch) -> None:
    calls: list = []
    monkeypatch.setattr(llm_client, "chat", _fake_chat("{}", calls))
    _fill(5)
    ok, said = profile.run("zhang", conn=conn, llm_cfg=REAL_LLM, now=NOW)
    assert not ok and "5" in said and calls == []


def test_mock_model_never_saves(me, conn, auto_on, monkeypatch) -> None:
    calls: list = []
    monkeypatch.setattr(llm_client, "chat", _fake_chat("{}", calls))
    _fill(40)
    ok, _said = profile.run("zhang", conn=conn, llm_cfg={"mock": True}, now=NOW)
    assert not ok and calls == []
    assert conn.execute(f"SELECT COUNT(1) FROM {store.TABLE}").fetchone()[0] == 0


def test_a_summary_is_saved_as_one_confirmed_chat_memory(me, conn, auto_on, monkeypatch) -> None:
    calls: list = []
    reply = json.dumps({"profile": "看起来主要做合同转换与核对",
                        "habits": ["常把文件转成加工承揽合同", "核对多走 AI", "大约一共做了 999 份合同",
                                   "**常在下午做事** 😀"]}, ensure_ascii=False)
    monkeypatch.setattr(llm_client, "chat", _fake_chat(reply, calls))
    _fill(40)
    ok, said = profile.run("zhang", conn=conn, llm_cfg=REAL_LLM, now=NOW)
    assert ok, said
    assert len(calls) == 1
    messages, kw = calls[0]
    assert kw.get("thinking") is False
    sent = "\n".join(m["content"] for m in messages)
    assert "统计" in sent and "冠鲁" not in sent
    rows = conn.execute(f"SELECT owner, kind, status, slug, feature, body, updated_by FROM {store.TABLE}").fetchall()
    assert len(rows) == 1
    owner, kind, status, slug, feature, body, by = rows[0]
    assert (owner, kind, status, slug, feature) == ("zhang", "memory", "confirmed", profile.SLUG, "chat")
    assert body.startswith(profile.HEAD) and "看起来主要做合同转换与核对" in body
    assert "999" not in body, "统计里没有的数字那一句丢掉"
    assert "**" not in body and "😀" not in body
    assert by == profile.WRITER
    page = store.row_to_page(conn.execute(f"SELECT * FROM {store.TABLE}").fetchone())
    assert memory.value_of(page) == ("", ""), "画像永远不是常用值"
    # 第二次（到点、又攒够了）覆盖同一条，不另起
    later = NOW + timedelta(hours=25)
    _fill(40, start=NOW + timedelta(hours=1))
    ok, said = profile.run("zhang", conn=conn, llm_cfg=REAL_LLM, now=later)
    assert ok, said
    assert conn.execute(f"SELECT COUNT(1) FROM {store.TABLE}").fetchone()[0] == 1
    # 刚总结过：再跑不问模型
    n = len(calls)
    assert not profile.run("zhang", conn=conn, llm_cfg=REAL_LLM, now=later + timedelta(hours=1))[0]
    assert len(calls) == n


def test_an_edited_profile_is_handed_back_as_the_persons_own_words(me, conn, auto_on, monkeypatch) -> None:
    calls: list = []
    monkeypatch.setattr(llm_client, "chat", _fake_chat(json.dumps({"profile": "做合同"}, ensure_ascii=False), calls))
    _fill(40)
    assert profile.run("zhang", conn=conn, llm_cfg=REAL_LLM, now=NOW)[0]
    pid = conn.execute(f"SELECT id FROM {store.TABLE}").fetchone()[0]
    assert memory.edit(conn, pid, "我是营运部的，主要管核对") == "已存。"
    _fill(40, start=NOW + timedelta(hours=1))
    assert profile.run("zhang", conn=conn, llm_cfg=REAL_LLM, now=NOW + timedelta(hours=25))[0]
    sent = calls[-1][0][-1]["content"]
    assert "（本人改过）我是营运部的，主要管核对" in sent


def test_garbage_from_the_model_saves_nothing_and_backs_off(me, conn, auto_on, monkeypatch) -> None:
    monkeypatch.setattr(llm_client, "chat", _fake_chat("我觉得他很勤快", []))
    _fill(40)
    ok, _said = profile.run("zhang", conn=conn, llm_cfg=REAL_LLM, now=NOW)
    assert not ok
    assert conn.execute(f"SELECT COUNT(1) FROM {store.TABLE}").fetchone()[0] == 0
    assert not profile.quick_due("zhang", now=NOW + timedelta(hours=1)), "没成之后隔一阵再试，不每小时打一次模型"


def test_the_profile_goes_to_chat_only(me) -> None:
    from bll.knowledge.model import Page

    page = Page(slug=profile.SLUG, title=profile.TITLE, body=profile.HEAD + "做合同", kind="memory",
                owner="zhang", status="confirmed", feature="chat", db_id=1)
    assert memory.select([page], owner="zhang", feature="chat").prefs == [page]
    assert memory.select([page], owner="zhang", feature="format").empty


# ---------------------------------------------------------------- 定时器

def test_scheduler_starts_a_worker_only_when_due(me, monkeypatch) -> None:
    from PySide6.QtWidgets import QApplication, QWidget

    _app = QApplication.instance() or QApplication([])

    from activity import profile_task

    started: list = []
    monkeypatch.setattr(profile_task.ProfileWorker, "start", lambda self, *a: started.append(self))
    host = QWidget()
    sched = profile_task.ProfileScheduler(host)
    monkeypatch.setattr(profile, "quick_due", lambda owner, **kw: False)
    assert sched.tick() is False and started == []
    monkeypatch.setattr(profile, "quick_due", lambda owner, **kw: owner == "zhang")
    assert sched.tick() is True and len(started) == 1
    sched.stop()
    assert sched.tick() is False and len(started) == 1
    host.deleteLater()


def test_the_persons_own_lines_are_carried_by_the_program_not_the_prompt(me, conn, auto_on, monkeypatch) -> None:
    """模型丢了人写的那一行也照样留着；人自己删掉的不再补回（2026-10-14 真跑：flash 把人加的那行丢了，从此没了）。"""
    calls: list = []
    monkeypatch.setattr(llm_client, "chat", _fake_chat(json.dumps({"profile": "做合同", "habits": ["核对多走 AI"]},
                                                                  ensure_ascii=False), calls))
    _fill(40)
    assert profile.run("zhang", conn=conn, llm_cfg=REAL_LLM, now=NOW)[0]
    pid, body = conn.execute(f"SELECT id, body FROM {store.TABLE}").fetchone()
    assert memory.edit(conn, pid, body + "\n- 本人补充：我主要负责华东区客户的对账") == "已存。"
    t = NOW
    for _ in range(2):                    # 人改过之后那一次、程序自己写过之后再一次，都还在
        t += timedelta(hours=25)
        _fill(40, start=t - timedelta(hours=2))
        assert profile.run("zhang", conn=conn, llm_cfg=REAL_LLM, now=t)[0]
        body = conn.execute(f"SELECT body FROM {store.TABLE}").fetchone()[0]
        assert body.startswith(profile.HEAD + "做合同")
        assert "- 本人补充：我主要负责华东区客户的对账" in body.splitlines()
        assert body.count("核对多走 AI") == 1
    # 人自己把那一行删了：不再补回
    assert memory.edit(conn, pid, profile.HEAD + "做合同\n- 核对多走 AI") == "已存。"
    t += timedelta(hours=25)
    _fill(40, start=t - timedelta(hours=2))
    assert profile.run("zhang", conn=conn, llm_cfg=REAL_LLM, now=t)[0]
    assert "华东区" not in conn.execute(f"SELECT body FROM {store.TABLE}").fetchone()[0]


def test_without_knowing_the_last_auto_text_no_line_is_claimed_as_the_persons() -> None:
    assert profile.human_lines(profile.HEAD + "做合同\n- 甲", "", []) == []
    assert profile.human_lines(profile.HEAD + "改过的概括\n- 甲", profile.HEAD + "做合同\n- 甲", []) == ["改过的概括"]
