"""「我的记忆」接进对话与整理（2026-10-06，计划 wobbly-popping-storm 第 3 段）。

锁的是：
- 对话：第一轮把这个人的记忆接在第一条 system 末尾、之后几轮这一段逐字不变（前缀缓存）；中途新记的摆在用户那句前面；
  没登录不带；记忆工具在「我的记忆」组、写的过确认卡片、像库里事实的话不记；
- 整理：偏好进填表提示词（没有时提示词逐字节不变）、按记忆填的格点名；常用值从不进提示词，只预填缺漏确认窗的空格
  并标「按你记下的」；不弹窗的那条（对话转格式）按常用值补空格并点名；
- 缺漏确认窗：能记的格才有「以后都这样」、勾了才返回、值没变的不再记一遍；
- 知识库「我的记忆」页签：只列自己的、能改能删，没登录说事实。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])

import bll.ai.chat_service as cs  # noqa: E402
from bll.ai.llm_client import ChatResult, ToolCall  # noqa: E402
from bll.knowledge import memory, sources  # noqa: E402
from bll.knowledge.model import Page  # noqa: E402
from bll.store import db  # noqa: E402


@pytest.fixture()
def me(monkeypatch):
    monkeypatch.setattr(sources, "current_owner_name", lambda: "zhang")
    monkeypatch.setattr(sources, "current_proposer_label", lambda: "张三（zhang）")
    return "zhang"


class Recorder:
    def __init__(self, responses):
        self.queue = list(responses)
        self.calls: list[list[dict]] = []

    def __call__(self, messages, **kwargs):
        self.calls.append([dict(m) for m in messages])
        return self.queue.pop(0)


def _service(tmp_path):
    path = str(tmp_path / "chat.db")
    db.connect(path).close()
    return cs.ChatService(db_path=path), path


# ---------------------------------------------------------------- 对话

def test_chat_freezes_memory_in_the_first_system_and_adds_new_ones_before_the_user_line(
        tmp_path, me, monkeypatch) -> None:
    svc, path = _service(tmp_path)
    conn = db.connect(path)
    assert memory.save(conn, body="回答先说结论", feature="chat")[0]
    conn.close()
    fake = Recorder([ChatResult(content="一"), ChatResult(content="二")])
    monkeypatch.setattr(cs, "chat", fake)
    sid = svc.create_session()
    svc.run_turn(sid, "你好", lambda *a: None)
    conn = db.connect(path)
    assert memory.save(conn, body="合同里需方写全称", feature="any")[0]
    conn.close()
    svc.run_turn(sid, "再来", lambda *a: None)
    first, second = fake.calls
    assert memory.CHAT_HEAD in first[0]["content"] and "回答先说结论" in first[0]["content"]
    assert second[0]["content"] == first[0]["content"], "第一条 system 一轮轮逐字不变（前缀缓存）"
    delta = [m["content"] for m in second if m["role"] == "system" and memory.DELTA_HEAD in m["content"]]
    assert delta and "合同里需方写全称" in delta[0]
    assert second[-1]["role"] == "user"


def test_chat_carries_no_memory_when_not_logged_in(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(sources, "current_owner_name", lambda: "")
    svc, _path = _service(tmp_path)
    fake = Recorder([ChatResult(content="好")])
    monkeypatch.setattr(cs, "chat", fake)
    svc.run_turn(svc.create_session(), "你好", lambda *a: None)
    assert all(memory.CHAT_HEAD not in m["content"] for m in fake.calls[0] if m["role"] == "system")


def test_memory_tools_live_in_their_group_save_runs_directly_and_forget_asks(tmp_path, me, monkeypatch) -> None:
    """2026-11-05 用户拍板「只新增的直接做」：记一条记忆不弹卡（工具条照摆参数与结果）；删记忆照旧要人点确认。"""
    from bll.ai import tools

    assert tools.group_of("memory_save") == "memory" and not tools.TOOLS["memory_save"].readonly
    assert tools.TOOLS["memory_save"].asks is False and tools.TOOLS["memory_forget"].asks is True
    assert tools.TOOLS["memory_list"].readonly
    svc, _path = _service(tmp_path)
    monkeypatch.setattr(cs, "chat", Recorder([
        ChatResult(tool_calls=[ToolCall("c1", "memory_save", json.dumps({"text": "回答先说结论"}))]),
        ChatResult(content="记下了")]))
    events = []
    state = svc.run_turn(svc.create_session(), "记住：回答先说结论", lambda k, p: events.append(k))
    assert state is None and "confirm_required" not in events
    monkeypatch.setattr(cs, "chat", Recorder([
        ChatResult(tool_calls=[ToolCall("c2", "memory_forget", json.dumps({"ids": [1]}))])]))
    events = []
    state = svc.run_turn(svc.create_session(), "把那条记忆删了", lambda k, p: events.append(k))
    assert state is not None and "confirm_required" in events, "删记忆要人点确认"


def test_memory_save_refuses_database_facts(tmp_path, me) -> None:
    from bll.ai import memory_tools

    conn = db.connect(str(tmp_path / "m.db"))
    said = memory_tools.memory_save(conn, {"text": "冠鲁那单合计 622384.45 元"})
    assert "事实一律查库" in said
    said = memory_tools.memory_save(conn, {"text": "回答先说结论", "scope": "chat"})
    assert said.startswith("已记下")
    assert "回答先说结论" in memory_tools.memory_list(conn, {})
    conn.close()


# ---------------------------------------------------------------- 整理

def _txt(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def test_format_prompt_gets_preferences_only_when_there_are_some(tmp_path, me, monkeypatch) -> None:
    from bll.formats import ai_form
    from bll.formats.content import read_contents

    content = read_contents([_txt(tmp_path / "甲合同.txt", "需方：山东冠鲁\n编号 BL-01 高 1200 宽 800 数量 4")])
    prompts = []
    monkeypatch.setattr(ai_form, "_ask", lambda prompt, **kw: (prompts.append(prompt) or
                                                               ({"customer": "山东冠鲁百川幕墙有限公司"}, "")))
    monkeypatch.setattr(ai_form, "_memory_for", lambda layout, probe: None)
    ai_form.fill_doc_form(content, "contract")
    picked = memory.Picked(prefs=[Page(slug="m", title="t", body="冠鲁的合同需方写全称：山东冠鲁百川幕墙有限公司",
                                       kind="memory", owner="zhang", id="db:1")])
    monkeypatch.setattr(ai_form, "_memory_for", lambda layout, probe: picked)
    form = ai_form.fill_doc_form(content, "contract")
    assert memory.FORMAT_HEAD not in prompts[0]
    assert memory.FORMAT_HEAD in prompts[1] and "冠鲁的合同需方写全称" in prompts[1]
    assert prompts[1].replace("\n\n" + memory.render(picked.prefs, memory.FORMAT_HEAD), "") == prompts[0], \
        "除了那一段记忆，提示词一个字不变"
    assert any("按你的记忆填的" in f and "需方" in f for f in form.flags)


def test_value_memory_prefills_the_dialog_and_the_dialogless_path(tmp_path, me, monkeypatch) -> None:
    from bll.formats import any_export
    from bll.formats.ai_form import FormResult

    form = FormResult(ok=True, values={"customer": "甲公司"}, data={"items": []})
    plan = any_export.DocPlan(layout_key="order", title="订单", form=form, ok=True,
                              asks=[("preparer", "制单人：＿＿", ""), ("salesman", "业务经理：＿＿", ""),
                                    ("delivery_date", "交货日期：＿＿", "")])
    pages = [Page(slug="v", title="t", body="格：preparer\n值：王五", kind="memory", owner="zhang",
                  feature="format", layout="order", id="db:9", db_id=9)]
    monkeypatch.setattr(memory, "load_mine", lambda conn=None: (pages, ""))
    any_export._apply_memory(plan, form, "order")
    assert plan.remembered == {"preparer": "王五"}
    assert dict((k, v) for k, _l, v in plan.asks)["preparer"] == "王五"
    assert set(plan.rememberable) == {"preparer", "salesman"}, "交货日期这种订单自己的事不许记"


def test_dialog_marks_remembered_rows_and_returns_only_new_ticks() -> None:
    from PySide6.QtWidgets import QCheckBox, QLabel

    from ui.widgets.missing_info_dialog import FROM_MEMORY, MissingInfoDialog

    dlg = MissingInfoDialog("订单", [("preparer", "制单人：＿＿", "王五"), ("salesman", "业务经理：＿＿", ""),
                                    ("delivery_date", "交货日期：＿＿", "")],
                            remembered={"preparer": "王五"}, rememberable=["preparer", "salesman"])
    labels = [w.text() for w in dlg.findChildren(QLabel) if w.objectName() == "missingInfoField"]
    assert labels[0].endswith(FROM_MEMORY) and not labels[1].endswith(FROM_MEMORY)
    boxes = {b for b in dlg.findChildren(QCheckBox) if b.objectName() == "missingInfoRemember"}
    assert len(boxes) == 2, "只有能记的格才有「以后都这样」"
    dlg._edits["salesman"].setText("张三")                                          # noqa: SLF001
    dlg._keep["salesman"].setChecked(True)                                          # noqa: SLF001
    assert dlg.to_remember() == {"salesman": "张三"}, "按记忆预填、值没变的不用再记一遍"
    dlg.deleteLater()


def test_memory_panel_lists_only_your_own_and_can_delete(tmp_path, me, monkeypatch) -> None:
    from activity.memory_panel import MemoryPanel

    path = str(tmp_path / "p.db")
    conn = db.connect(path)
    assert memory.save(conn, body="回答先说结论", feature="chat")[0]
    monkeypatch.setattr(sources, "current_owner_name", lambda: "li")
    assert memory.save(conn, body="别人的", feature="chat")[0]
    monkeypatch.setattr(sources, "current_owner_name", lambda: "zhang")
    conn.close()

    class Host:
        def _open_db(self, hint):
            return db.connect(path)

    panel = MemoryPanel(Host())
    panel.refresh()
    assert panel.table.rowCount() == 1 and panel.table.item(0, 4).text() == "回答先说结论"
    panel.table.selectRow(0)
    panel.delete_selected()
    assert panel.table.rowCount() == 0
    monkeypatch.setattr(sources, "current_owner_name", lambda: "")
    panel.refresh()
    assert panel.hint.text() == memory.NOT_LOGGED_IN
    panel.deleteLater()
