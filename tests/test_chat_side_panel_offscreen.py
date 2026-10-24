"""对话右侧功能栏（离屏）。用户反馈第 6 条。

锁三条：
- **窄的时候不出现**——400px 的常驻对话栏里塞右栏会把消息列压到没法读；
- 上下文条目可点跳转（第 6 条的「和其他界面的交互」）；
- 原先还有一区「快捷动作」（常用功能，`kb_entries.action_json`），2026-10-08 常用功能整个删了，这一区跟着去掉。
"""

from __future__ import annotations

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
from ui.widgets.chat_side_panel import ChatSidePanel  # noqa: E402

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
    assert panel.sync_visibility(750) is False
    assert panel.isHidden(), "对话拖宽把功能栏自动带出来了"
    panel.set_pinned(True)
    assert not panel.isHidden()
    assert panel.sync_visibility(500) is True, "手动开的不许被宽度收回去"


def test_panel_appears_only_by_button(db):
    from activity.chat_activity import ChatActivity

    page = ChatActivity()
    page._sync_compact(800)   # noqa: SLF001
    assert page._side_panel.isHidden()         # noqa: SLF001
    page._toggle_side_panel()                  # noqa: SLF001
    assert not page._side_panel.isHidden()     # noqa: SLF001


# ---------------------------------------------------------------- 上下文

def _section_texts(panel, key) -> tuple[list[str], list[str]]:
    """某一区里的 (文字, 按钮上的字)。"""
    from ui.widgets.flow_label import FlowLabel

    box = panel._sections[key]              # noqa: SLF001
    texts, buttons = [], []
    for i in range(box.count()):
        w = box.itemAt(i).widget()
        if isinstance(w, FlowLabel) and w.text():
            texts.append(w.text())
        elif isinstance(w, QPushButton) and w.text():
            buttons.append(w.text())
    return texts, buttons


def test_empty_db_is_a_bare_fact(db):
    """空库只说「没有订单」（2026-09-28 铁律 12：空状态只说事实）——原先那句「可以把单据直接
    拖进对话，或到资源页用「导入资料」」和那颗只为指路的「去资源页导入」都删了。"""
    panel = ChatSidePanel()
    panel.set_pinned(True)      # v0.4.1：手动展开（不再有自动展开）

    texts, buttons = _section_texts(panel, "context")
    assert texts == ["没有订单"], texts
    assert buttons == [], buttons


def test_context_shows_current_order_and_stage(db):
    conn = db_mod.connect(db)
    conn.execute(
        "INSERT INTO orders(order_no, customer) VALUES('JX260001001','山东冠鲁')")
    conn.commit()
    conn.close()

    panel = ChatSidePanel()
    panel.set_pinned(True)      # v0.4.1：手动展开（不再有自动展开）

    from ui.widgets.flow_label import FlowLabel

    texts = " ".join(w.text() for w in panel.findChildren(FlowLabel) if w.text())
    assert "山东冠鲁" in texts and "JX260001001" in texts
    assert "当前：" in texts               # 阶段摘要

    # 只剩打开这一单的那颗；阶段摘要下面那颗「下一步」（next_hint，同阶段底栏）删了（铁律 12）
    _texts, buttons = _section_texts(panel, "context")
    assert buttons == ["看这一单的台账"], buttons


def test_context_jump_carries_the_order(db):
    """跳过去按订单 id 进那一单的文件夹（2026-10-23：没有订单号的单按号当关键词就找不着）。"""
    conn = db_mod.connect(db)
    oid = int(conn.execute("INSERT INTO orders(order_no, customer) VALUES('','冠鲁')").lastrowid)
    conn.commit()
    conn.close()

    panel = ChatSidePanel()
    panel.set_pinned(True)      # v0.4.1：手动展开（不再有自动展开）

    from ui.widgets.flow_label import FlowLabel

    texts = " ".join(w.text() for w in panel.findChildren(FlowLabel) if w.text())
    assert "订单号：未提供" in texts and "合同号" not in texts
    got: list[tuple] = []
    panel.navigate.connect(lambda p, q: got.append((p, q)))
    next(b for b in _buttons(panel) if b.text() == "看这一单的台账").click()
    assert got == [("orders", {"order_id": oid, "focus": "folder"})]


# ---------------------------------------------------------------- 快捷动作（2026-10-08 删了）

def test_there_is_no_common_actions_section_any_more(db):
    """常用功能 2026-10-08 整个删了：功能栏只剩「当前上下文」与「本轮工具」两区，库里还躺着老条目也不摆。"""
    conn = db_mod.connect(db)
    conn.execute("INSERT INTO kb_entries(kind, title, body, action_json) VALUES('action','老条目','正文','{}')")
    conn.commit()
    conn.close()
    panel = ChatSidePanel()
    panel.set_pinned(True)
    assert set(panel._sections) == {"context", "tools"}          # noqa: SLF001
    assert "老条目" not in [b.text() for b in _buttons(panel)]
    assert not hasattr(panel, "ask") and not hasattr(panel, "_fill_actions")


# ---------------------------------------------------------------- 本轮工具

def test_tools_list_updates(db):
    panel = ChatSidePanel()
    panel.set_pinned(True)      # v0.4.1：手动展开（不再有自动展开）
    from ui.widgets.flow_label import FlowLabel

    panel.set_tools([])
    texts = " ".join(w.text() for w in panel.findChildren(FlowLabel) if w.text())
    assert "没有调用工具" in texts

    panel.set_tools(["get_check_report", "show_check_errors"])
    texts = " ".join(w.text() for w in panel.findChildren(FlowLabel) if w.text())
    # 2026-10-14 起摆中文名（同工具条与确认卡那一份），不再摆工具码
    assert "取核对结果" in texts and "带你看核对问题" in texts
    assert "get_check_report" not in texts


def test_chat_records_tools_for_the_panel(db):
    from activity.chat_activity import ChatActivity

    page = ChatActivity()
    page._toggle_side_panel()                     # noqa: SLF001 - 手动展开
    page._on_tool_call({"name": "db_stats", "arguments": "{}"})   # noqa: SLF001
    assert "db_stats" in page._turn_tools          # noqa: SLF001
