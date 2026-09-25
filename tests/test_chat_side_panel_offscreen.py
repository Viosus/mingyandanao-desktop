"""对话右侧功能栏（离屏）。用户反馈第 6 条。

锁三条：
- **窄的时候不出现**——400px 的常驻对话栏里塞右栏会把消息列压到没法读；
- 上下文条目可点跳转（第 6 条的「和其他界面的交互」）；
- 快捷动作读的是 `kb_entries.action_json`——那一列建了从来没人写过，
  这就是「插件」退化成「记录库条目」之后的落点。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from bll.store import db as db_mod  # noqa: E402
from ui.widgets.chat_side_panel import MIN_CHAT_WIDTH, ChatSidePanel  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def db(monkeypatch, tmp_path):
    path = str(tmp_path / "panel.db")
    db_mod.connect(path).close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    return path


def _buttons(panel) -> list[QPushButton]:
    return [b for b in panel.findChildren(QPushButton) if b.text()]


# ---------------------------------------------------------------- 显隐

def test_hidden_when_chat_is_narrow(db):
    """默认隐藏，窄宽都不自动出现（v0.4.1：一切栏只听按钮）。"""
    panel = ChatSidePanel()
    assert panel.isHidden()
    assert panel.sync_visibility(400) is False
    assert panel.isHidden()


def test_shows_only_by_hand(db):
    """v0.4.1 起**再宽也不自动展开**——手动 set_pinned 才开，开了拖窄也不收。"""
    panel = ChatSidePanel()
    assert panel.sync_visibility(MIN_CHAT_WIDTH + 50) is False
    assert panel.isHidden(), "对话拖宽把功能栏自动带出来了"
    panel.set_pinned(True)
    assert not panel.isHidden()
    assert panel.sync_visibility(500) is True, "手动开的不许被宽度收回去"


def test_panel_appears_only_by_button(db):
    from activity.chat_activity import ChatActivity

    page = ChatActivity()
    page._sync_compact(MIN_CHAT_WIDTH + 100)   # noqa: SLF001
    assert page._side_panel.isHidden()         # noqa: SLF001
    page._toggle_side_panel()                  # noqa: SLF001
    assert not page._side_panel.isHidden()     # noqa: SLF001


# ---------------------------------------------------------------- 上下文

def test_empty_db_offers_to_import(db):
    panel = ChatSidePanel()
    panel.set_pinned(True)      # v0.4.1：手动展开（不再有自动展开）

    captions = [b.text() for b in _buttons(panel)]
    assert "去资源页导入" in captions

    # 去资源页的「导入资料」（2026-09-25 P9）：原先指向 chat 自己，点了界面上什么都不变
    got: list[tuple] = []
    panel.navigate.connect(lambda p, q: got.append((p, q)))
    next(b for b in _buttons(panel) if b.text() == "去资源页导入").click()
    assert got == [("orders", {"focus": "import"})]


def test_context_shows_current_order_and_stage(db):
    conn = db_mod.connect(db)
    conn.execute(
        "INSERT INTO orders(contract_no, customer) VALUES('HT001','山东冠鲁')")
    conn.commit()
    conn.close()

    panel = ChatSidePanel()
    panel.set_pinned(True)      # v0.4.1：手动展开（不再有自动展开）

    from ui.widgets.flow_label import FlowLabel

    texts = " ".join(w.text() for w in panel.findChildren(FlowLabel) if w.text())
    assert "山东冠鲁" in texts and "HT001" in texts
    assert "当前：" in texts               # 阶段摘要

    captions = [b.text() for b in _buttons(panel)]
    assert "看这一单的台账" in captions


def test_context_jump_carries_the_order(db):
    conn = db_mod.connect(db)
    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('HT001','冠鲁')")
    conn.commit()
    conn.close()

    panel = ChatSidePanel()
    panel.set_pinned(True)      # v0.4.1：手动展开（不再有自动展开）
    got: list[tuple] = []
    panel.navigate.connect(lambda p, q: got.append((p, q)))
    next(b for b in _buttons(panel) if b.text() == "看这一单的台账").click()
    assert got == [("orders", {"keyword": "HT001"})]


# ---------------------------------------------------------------- 快捷动作

def test_actions_come_from_kb_entries(db):
    """**终于用上 kb_entries.action_json**——那一列建了从来没人写过。"""
    conn = db_mod.connect(db)
    conn.execute(
        "INSERT INTO kb_entries(kind, title, body, action_json) VALUES(?,?,?,?)",
        ("action", "看最近的核对结果", "打开核对页",
         json.dumps({"page": "check", "params": {"severity": "error"}})))
    conn.execute(
        "INSERT INTO kb_entries(kind, title, body, action_json) VALUES(?,?,?,?)",
        ("action", "统计本月任务单", "帮我统计一下这个月有多少张任务单", "{}"))
    conn.commit()
    conn.close()

    panel = ChatSidePanel()
    panel.set_pinned(True)      # v0.4.1：手动展开（不再有自动展开）
    captions = [b.text() for b in _buttons(panel)]
    assert "看最近的核对结果" in captions
    assert "统计本月任务单" in captions

    # 绑了页面的 → 跳转
    got: list[tuple] = []
    panel.navigate.connect(lambda p, q: got.append((p, q)))
    next(b for b in _buttons(panel) if b.text() == "看最近的核对结果").click()
    assert got == [("check", {"severity": "error"})]

    # 没绑页面的 → 把 body 丢进输入框让 AI 干
    asked: list[str] = []
    panel.ask.connect(asked.append)
    next(b for b in _buttons(panel) if b.text() == "统计本月任务单").click()
    assert asked == ["帮我统计一下这个月有多少张任务单"]


def test_no_actions_points_at_the_kb(db):
    panel = ChatSidePanel()
    panel.set_pinned(True)      # v0.4.1：手动展开（不再有自动展开）
    from ui.widgets.flow_label import FlowLabel

    texts = " ".join(w.text() for w in panel.findChildren(FlowLabel) if w.text())
    assert "还没有记下常用操作" in texts
    assert "去记录库" in [b.text() for b in _buttons(panel)]


def test_actions_that_cannot_be_read_are_not_called_missing(db, capsys):
    """列不出不等于没有（2026-09-25 P9）：读常用操作那一句 SQL 出错时，原先吞掉异常、照「一条都没有」
    说「还没有记下常用操作」——库里明明记着，人却被告知没有。现在说读不出来，英文只进日志。"""
    from ui.widgets.flow_label import FlowLabel

    class _Broken:
        def execute(self, *_a, **_k):
            raise RuntimeError("no such table: kb_entries")

    panel = ChatSidePanel()
    panel._fill_actions(_Broken())          # noqa: SLF001
    box = panel._sections["actions"]        # noqa: SLF001
    texts = " ".join(w.text() for w in panel.findChildren(FlowLabel)
                     if w.text() and box.indexOf(w) >= 0)
    assert "读不出来" in texts and "不等于没有" in texts
    assert "还没有记下常用操作" not in texts
    assert "RuntimeError" not in texts and "kb_entries" not in texts
    assert "RuntimeError" in capsys.readouterr().err


def test_broken_action_json_does_not_crash(db):
    conn = db_mod.connect(db)
    conn.execute(
        "INSERT INTO kb_entries(kind, title, body, action_json)"
        " VALUES('action','坏条目','正文','{不是合法 JSON')")
    conn.commit()
    conn.close()

    panel = ChatSidePanel()
    panel.set_pinned(True)      # v0.4.1：手动展开（不再有自动展开）
    assert "坏条目" in [b.text() for b in _buttons(panel)]   # 退化成「问 AI」，不崩


# ---------------------------------------------------------------- 本轮工具

def test_tools_list_updates(db):
    panel = ChatSidePanel()
    panel.set_pinned(True)      # v0.4.1：手动展开（不再有自动展开）
    from ui.widgets.flow_label import FlowLabel

    panel.set_tools([])
    texts = " ".join(w.text() for w in panel.findChildren(FlowLabel) if w.text())
    assert "还没有调用工具" in texts

    panel.set_tools(["get_check_report", "show_check_errors"])
    texts = " ".join(w.text() for w in panel.findChildren(FlowLabel) if w.text())
    assert "get_check_report" in texts and "show_check_errors" in texts


def test_chat_records_tools_for_the_panel(db):
    from activity.chat_activity import ChatActivity

    page = ChatActivity()
    page._toggle_side_panel()                     # noqa: SLF001 - 手动展开
    page._on_tool_call({"name": "db_stats", "arguments": "{}"})   # noqa: SLF001
    assert "db_stats" in page._turn_tools          # noqa: SLF001
