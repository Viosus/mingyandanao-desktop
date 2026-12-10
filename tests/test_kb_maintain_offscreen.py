# -*- coding: utf-8 -*-
"""「知识库维护」的三个入口（2026-11-24）：知识库页头「AI 维护」、明言AI 常用工具栏「知识库维护」、外壳把两边接起来。

用户：「公司知识库需要有一个独立的ai对话窗口做维护，可以直接从知识库进入，和明言助手共享历史和模型，其实就是明言助手的
知识库维护模式。」拍板「右半边、另加新模式」。

钉住的口径：
- 知识库页头「引导录入」左边一颗「AI 维护」，键上只有名字（铁律 12）；两样都看不到的人不摆；这一排放不下时两颗一起折到下一行，
  页面的最小宽度不因它变宽；点了请壳层开始，没有壳层时照实说、什么都不开；
- 常用工具栏多一样「知识库维护」；点了开一个「知识库维护」模式的新对话、**不替人发话**、光标放进对话框；
  对话框里有没发的半句时不开始、说原因；
- 外壳：知识库页的 `maintain_starter` 接的是外壳的 `start_kb_maintain`，它在右边打开明言AI 再交给对话页；
  环境快照照知识库页摆着的页签说。
"""

from __future__ import annotations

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

from bll.ai import work_modes  # noqa: E402
from bll.auth import caps, limits  # noqa: E402
from bll.auth.service import Identity  # noqa: E402


def _as(monkeypatch, ident) -> None:
    monkeypatch.setattr("bll.auth.service.current_identity", lambda: ident)


@pytest.fixture
def chat(tmp_path, monkeypatch):
    from activity.chat_activity import ChatActivity
    from bll.ai.chat_service import ChatService
    from bll.store import db

    monkeypatch.setattr(caps, "_identity", lambda ident_=None: Identity("zhy", "basic", "cloud", "jxqc"))
    path = str(tmp_path / "maintain_ui.db")
    db.connect(path).close()
    p = ChatActivity()
    p._exec_dialogs = False                                       # noqa: SLF001
    p._service = ChatService(db_path=path, cfg={"mock": True})   # noqa: SLF001
    p._reload_sessions()                                          # noqa: SLF001
    sent: list = []
    p._dispatch = lambda text: sent.append(text)                 # noqa: SLF001 - 不真起一轮
    p.sent = sent
    yield p
    p.close()
    p.deleteLater()


@pytest.fixture
def kb_page():
    from activity.dict_activity import DictActivity

    p = DictActivity()
    yield p
    p.close()
    p.deleteLater()


# ---------------------------------------------------------------- 明言AI 那一半

def test_the_tools_bar_has_it(chat) -> None:
    chip = chat._tools_bar.button("kb_maintain")                 # noqa: SLF001
    assert chip is not None and chip.text() == "知识库维护" and chip.toolTip() == "", "键上只有名字"
    assert not chip.isHidden()


def test_starting_opens_a_maintenance_conversation_without_sending_anything(chat) -> None:
    before = chat._session_id                                     # noqa: SLF001
    assert chat.use_tool("kb_maintain") == ""
    sid = chat._session_id                                        # noqa: SLF001
    assert sid != before
    assert chat._service.session_mode(sid) == work_modes.KB_MAINTAIN   # noqa: SLF001
    assert chat._mode == work_modes.KB_MAINTAIN                    # noqa: SLF001
    assert chat.sent == [], "不替人发话：他是来改东西的，先听他说"
    assert chat._input.toPlainText() == ""                         # noqa: SLF001
    assert chat._tools_bar.isHidden(), "点了其中一样就收起"        # noqa: SLF001
    rows = chat._service.sessions_with_history(with_history=False)["sessions"]   # noqa: SLF001
    assert next(s for s in rows if s["id"] == sid)["title"] == work_modes.kb_guide_session_title()


def test_a_half_typed_sentence_is_kept(chat) -> None:
    before = chat._session_id                                     # noqa: SLF001
    chat._input.setPlainText("我正写到一半")                      # noqa: SLF001
    said = chat.start_kb_maintain()
    assert said == "对话框里还有你没发的半句，没开始知识库维护。"
    assert chat._session_id == before and chat._input.toPlainText() == "我正写到一半"   # noqa: SLF001


def test_someone_who_sees_neither_has_no_entry(chat, monkeypatch) -> None:
    _as(monkeypatch, Identity("zs", "pro", "cloud", "jxqc", limits=(limits.KB_HIDDEN, limits.RULES_HIDDEN)))
    chat._sync_rule_entries()                                     # noqa: SLF001
    assert chat._tools_bar.button("kb_maintain").isHidden()       # noqa: SLF001
    assert chat.start_kb_maintain() == limits.VIEW_HIDDEN_SAID[limits.KB_HIDDEN] + "。" and chat.sent == []


# ---------------------------------------------------------------- 知识库页那一半

def test_the_header_has_a_maintain_button_left_of_the_guide(kb_page) -> None:
    btn, guide = kb_page._header.maintain_btn, kb_page._header.guide_btn   # noqa: SLF001
    assert btn.text() == "AI 维护" and btn.accessibleName() == "AI 维护" and btn.toolTip() == ""
    kb_page._sync_views()                                         # noqa: SLF001
    assert not btn.isHidden() and not guide.isHidden()
    calls: list = []
    kb_page.maintain_starter = lambda: calls.append(1) or ""
    btn.click()
    assert calls == [1]
    kb_page.maintain_starter = None
    assert kb_page.start_maintain() == "这里打不开明言AI，没开始知识库维护。"


def test_someone_who_sees_neither_has_no_button(kb_page, monkeypatch) -> None:
    _as(monkeypatch, Identity("zs", "pro", "cloud", "jxqc", limits=(limits.KB_HIDDEN, limits.RULES_HIDDEN)))
    kb_page._sync_views()                                         # noqa: SLF001
    assert kb_page._header.maintain_btn.isHidden()                # noqa: SLF001
    calls: list = []
    kb_page.maintain_starter = lambda: calls.append(1) or ""
    assert kb_page.start_maintain() == limits.VIEW_HIDDEN_SAID[limits.KB_HIDDEN] + "。" and calls == []


def test_both_buttons_wrap_together_instead_of_widening_the_page(kb_page) -> None:
    from activity.main_window import _WORK_MIN_W
    from ui.styles.loader import load_app_stylesheet

    kb_page.setStyleSheet(load_app_stylesheet())
    header = kb_page._header                                      # noqa: SLF001
    btn, guide = header.maintain_btn, header.guide_btn
    assert kb_page.minimumSizeHint().width() <= _WORK_MIN_W, kb_page.minimumSizeHint().width()
    kb_page.resize(1100, 600)
    kb_page.show()
    _app.processEvents()
    assert guide.geometry().right() >= header.width() - 2, "引导录入靠右"
    assert btn.geometry().right() < guide.geometry().left(), "AI 维护在它左边"
    assert btn.geometry().top() < header.tabs.geometry().bottom(), "和页签在同一排"
    kb_page.resize(_WORK_MIN_W, 600)
    _app.processEvents()
    assert btn.geometry().top() >= header.tabs.geometry().bottom(), "放不下：两颗一起折到页签下面"
    assert abs(btn.geometry().top() - guide.geometry().top()) <= 2 and btn.geometry().right() < guide.geometry().left()
    assert guide.geometry().right() <= header.width()


def test_the_page_tells_the_environment_which_tab_is_open(kb_page) -> None:
    kb_page._tabs.setCurrentIndex(kb_page._TAB_INDEX["skills"])  # noqa: SLF001
    got = kb_page.env_focus()
    assert got["knowledge_tab"] == "AI 规矩" and "knowledge_item" not in got


# ---------------------------------------------------------------- 外壳把两边接起来

def test_the_shell_wires_the_page_to_the_chat(monkeypatch) -> None:
    from activity.main_window import MainWindow

    win = MainWindow()
    try:
        win.resize(1440, 900)
        win.show()
        _app.processEvents()
        page = win._pages["dict"]                                 # noqa: SLF001
        assert page.maintain_starter == win.start_kb_maintain
        calls: list = []
        monkeypatch.setattr(win._chat, "start_kb_maintain", lambda: calls.append(1) or "")   # noqa: SLF001
        assert not win.is_chat_open()
        assert page.start_maintain() == ""
        assert calls == [1] and win.is_chat_open(), "右边打开明言AI，再交给对话页"
        win._go("dict")                                           # noqa: SLF001
        _app.processEvents()
        assert win.agent_env().get("knowledge_tab"), "环境快照照知识库页摆着的页签说"
    finally:
        win.close()
