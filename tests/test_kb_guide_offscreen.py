# -*- coding: utf-8 -*-
"""知识库引导的三个入口（2026-11-22）：知识库页头「引导录入」、明言AI 常用工具栏「知识库引导」、外壳把两边接起来。

用户：「很多用户根本不知道要放什么文件和内容进什么库。需要有一个让明言助手对他们进行输入引导的流程。」

钉住的口径：
- 知识库页头最右边一颗「引导录入」，键上只有名字（铁律 12）；看不到公司知识库的人不摆；这一排放不下时折到下一行，
  页面的最小宽度不因它变宽；点了请壳层开始引导，没有壳层时把头一句填进对话框、不替人发；
- 常用工具栏多一样「知识库引导」；点了开一个「知识库引导」模式的新对话、替人发出头一句；
  对话框里有没发的半句时不开始、说原因；
- 外壳：知识库页的 `guide_starter` 接的是外壳的 `start_kb_guide`，它在右边打开明言AI 再交给对话页。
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
    path = str(tmp_path / "guide_ui.db")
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

def test_the_tools_bar_has_the_guide(chat) -> None:
    chip = chat._tools_bar.button("kb_guide")                    # noqa: SLF001
    assert chip is not None and chip.text() == "知识库引导" and chip.toolTip() == "", "键上只有名字"
    assert not chip.isHidden()


def test_starting_the_guide_opens_a_guide_conversation_and_sends_the_opening(chat) -> None:
    before = chat._session_id                                     # noqa: SLF001
    assert chat.use_tool("kb_guide") == ""
    sid = chat._session_id                                        # noqa: SLF001
    assert sid != before
    assert chat._service.session_mode(sid) == work_modes.KB_GUIDE  # noqa: SLF001
    assert chat._mode == work_modes.KB_GUIDE                       # noqa: SLF001
    assert chat.sent == [work_modes.KB_GUIDE_OPENING], "替人发出头一句"
    assert chat._tools_bar.isHidden(), "点了其中一样就收起"        # noqa: SLF001
    rows = chat._service.sessions_with_history(with_history=False)["sessions"]   # noqa: SLF001
    row = next(s for s in rows if s["id"] == sid)
    assert row["title"] == work_modes.kb_guide_session_title()


def test_a_half_typed_sentence_is_not_overwritten(chat) -> None:
    before = chat._session_id                                     # noqa: SLF001
    chat._input.setPlainText("我正写到一半")                      # noqa: SLF001
    said = chat.start_kb_guide()
    assert said == "对话框里还有你没发的半句，没开始引导。"
    assert chat._hint.text() == said and chat.sent == []           # noqa: SLF001
    assert chat._session_id == before and chat._input.toPlainText() == "我正写到一半"   # noqa: SLF001


def test_someone_who_cannot_see_the_library_has_no_guide_in_the_tools_bar(chat, monkeypatch) -> None:
    _as(monkeypatch, Identity("zs", "pro", "cloud", "jxqc", limits=(limits.KB_HIDDEN,)))
    chat._sync_rule_entries()                                     # noqa: SLF001
    assert chat._tools_bar.button("kb_guide").isHidden()          # noqa: SLF001
    said = chat.start_kb_guide()
    assert said == limits.VIEW_HIDDEN_SAID[limits.KB_HIDDEN] + "。" and chat.sent == []


# ---------------------------------------------------------------- 知识库页那一半

def test_the_header_has_a_guide_button_with_only_its_name(kb_page) -> None:
    btn = kb_page._header.guide_btn                               # noqa: SLF001
    assert btn.text() == "引导录入" and btn.accessibleName() == "引导录入" and btn.toolTip() == ""
    kb_page._sync_views()                                         # noqa: SLF001
    assert not btn.isHidden()


def test_clicking_it_asks_the_shell_to_start(kb_page) -> None:
    calls: list = []
    kb_page.guide_starter = lambda: calls.append(1) or ""
    kb_page._header.guide_btn.click()                             # noqa: SLF001
    assert calls == [1]
    kb_page.guide_starter = lambda: "明言AI 正在回答，没开始引导。"
    assert kb_page.start_guide() == "明言AI 正在回答，没开始引导。"


def test_without_a_shell_the_opening_is_only_prefilled(kb_page) -> None:
    asked: list = []
    kb_page.ask_ai.connect(asked.append)
    assert kb_page.guide_starter is None
    assert kb_page.start_guide() == ""
    assert asked == [work_modes.KB_GUIDE_OPENING]


def test_someone_who_cannot_see_the_library_has_no_guide_button(kb_page, monkeypatch) -> None:
    _as(monkeypatch, Identity("zs", "pro", "cloud", "jxqc", limits=(limits.KB_HIDDEN,)))
    kb_page._sync_views()                                         # noqa: SLF001
    assert kb_page._header.guide_btn.isHidden()                   # noqa: SLF001
    calls: list = []
    kb_page.guide_starter = lambda: calls.append(1) or ""
    assert kb_page.start_guide() == limits.VIEW_HIDDEN_SAID[limits.KB_HIDDEN] + "。" and calls == []


def test_the_button_wraps_instead_of_widening_the_page(kb_page) -> None:
    """标题 + 五段页签已经接近工作区下限 600：再并排摆一颗键，这一页会把右边的明言AI 挤窄。放不下就折到下一行。"""
    from activity.main_window import _WORK_MIN_W
    from ui.styles.loader import load_app_stylesheet

    kb_page.setStyleSheet(load_app_stylesheet())
    header, btn = kb_page._header, kb_page._header.guide_btn     # noqa: SLF001
    assert kb_page.minimumSizeHint().width() <= _WORK_MIN_W, kb_page.minimumSizeHint().width()
    kb_page.resize(1100, 600)
    kb_page.show()
    _app.processEvents()
    wide_h = header.height()
    assert btn.geometry().right() >= header.width() - 2, "宽的时候靠右"
    assert btn.geometry().top() < header.tabs.geometry().bottom(), "和页签在同一排"
    kb_page.resize(_WORK_MIN_W, 600)
    _app.processEvents()
    assert btn.geometry().top() >= header.tabs.geometry().bottom(), "放不下：折到页签下面"
    assert header.height() > wide_h and btn.geometry().right() <= header.width()


# ---------------------------------------------------------------- 外壳把两边接起来

def test_the_shell_wires_the_page_to_the_chat(monkeypatch) -> None:
    from activity.main_window import MainWindow

    win = MainWindow()
    try:
        win.resize(1440, 900)
        win.show()
        _app.processEvents()
        page = win._pages["dict"]                                 # noqa: SLF001
        assert page.guide_starter == win.start_kb_guide
        calls: list = []
        monkeypatch.setattr(win._chat, "start_kb_guide", lambda: calls.append(1) or "")   # noqa: SLF001
        assert not win.is_chat_open()
        assert page.start_guide() == ""
        assert calls == [1] and win.is_chat_open(), "右边打开明言AI，再交给对话页"
        monkeypatch.setattr(win._chat, "start_kb_guide", lambda: "对话框里还有你没发的半句，没开始引导。")   # noqa: SLF001
        assert page.start_guide() == "对话框里还有你没发的半句，没开始引导。"
    finally:
        win.close()
