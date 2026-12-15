# -*- coding: utf-8 -*-
"""「创建助手」与对话里的选项卡（2026-12-15）：对话页那一半。

用户原话：「现在的明言大脑里没法由用户自己创造一个符合自己工作流的agent，虽然确实有模式创建，但是没有ai指引，对用户来讲有门槛，
现在系统性构建一套"agent创建"的0学习成本的模式。」四个答复：界面上叫「助手」；「创建…」那张表单换成 AI 带着建；
AI 问的时候再加可点的选项（通用的）；还要能自己跑（`tests/test_agent_autorun*.py`）。

钉住的口径：
- 常用工具栏有「创建助手」，键上只有名字；建不了助手的人（没登录、岗位用不了「模式切换」）不摆，硬走到说原因；
- 点了开一个「创建助手」模式的新对话、替人发出头一句；对话框里有没发的半句时不开始、说原因；
- 明言AI 交来的选项（`{"choices": …}`）摆成一张卡：一行问题 + 一排键，键上只有选项本身；点一颗 = 那几个字当他的下一句发出去，
  对话框里打了一半的字照留；他往下说了任何一句，之前的卡全灰；
- 正在回答时点不了（说原因，不发）。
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

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])

from bll.ai import work_modes  # noqa: E402
from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402


@pytest.fixture
def chat(tmp_path, monkeypatch):
    from activity.chat_activity import ChatActivity
    from bll.ai.chat_service import ChatService
    from bll.store import db

    ident = Identity("zhy", "basic", "cloud", "jxqc")
    monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
    monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: "zhy")
    path = str(tmp_path / "build_ui.db")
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


def _choices(chat, question="这件活多久做一次？", options=("每天", "每周", "来了新文件就做")):
    chat._on_file_ready({"choices": {"question": question, "options": list(options)}})   # noqa: SLF001
    return chat._choice_cards[-1]                                 # noqa: SLF001


# ---------------------------------------------------------------- 创建助手

def test_the_tools_bar_has_create_assistant_with_only_its_name(chat) -> None:
    chat._sync_rule_entries()                                     # noqa: SLF001
    chip = chat._tools_bar.button("agent_build")                 # noqa: SLF001
    assert chip is not None and chip.text() == "创建助手" and chip.toolTip() == ""
    assert not chip.isHidden()


def test_starting_opens_a_build_conversation_and_sends_the_opening(chat) -> None:
    before = chat._session_id                                     # noqa: SLF001
    assert chat.use_tool("agent_build") == ""
    sid = chat._session_id                                        # noqa: SLF001
    assert sid != before
    assert chat._service.session_mode(sid) == work_modes.AGENT_BUILD   # noqa: SLF001
    assert chat._mode == work_modes.AGENT_BUILD                    # noqa: SLF001
    assert chat.sent == [work_modes.AGENT_BUILD_OPENING], "替人发出头一句"
    row = next(s for s in chat._service.sessions_with_history(with_history=False)["sessions"]   # noqa: SLF001
               if s["id"] == sid)
    assert row["title"] == work_modes.kb_guide_session_title()


def test_a_half_typed_sentence_is_not_overwritten(chat) -> None:
    before = chat._session_id                                     # noqa: SLF001
    chat._input.setPlainText("我正写到一半")                      # noqa: SLF001
    said = chat.start_agent_build()
    assert said == "对话框里还有你没发的半句，没开始建助手。" and chat.sent == []
    assert chat._session_id == before and chat._input.toPlainText() == "我正写到一半"   # noqa: SLF001


def test_nobody_logged_in_has_no_create_assistant(chat, monkeypatch) -> None:
    monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: "")
    monkeypatch.setattr(work_modes, "can_share", lambda: False)
    chat._sync_rule_entries()                                     # noqa: SLF001
    assert chat._tools_bar.button("agent_build").isHidden()       # noqa: SLF001
    said = chat.start_agent_build()
    assert said == work_modes.agent_build_refusal() and said and chat.sent == []


# ---------------------------------------------------------------- 选项卡

def test_choices_show_as_a_card_with_only_the_options(chat) -> None:
    from PySide6.QtWidgets import QLabel, QPushButton

    card = _choices(chat)
    assert card.options() == ["每天", "每周", "来了新文件就做"]
    labels = [w.text() for w in card.findChildren(QLabel)]
    assert labels == ["这件活多久做一次？"]
    for btn in card.findChildren(QPushButton):
        assert btn.toolTip() == "" and btn.text() in card.options()


def test_clicking_an_option_sends_it_and_keeps_the_draft(chat) -> None:
    card = _choices(chat)
    chat._input.setPlainText("半句草稿")                          # noqa: SLF001
    card.show()
    btn = next(b for b in card._buttons if b.text() == "每周")     # noqa: SLF001
    QTest.mouseClick(btn, Qt.MouseButton.LeftButton)
    assert chat.sent == ["每周"]
    assert chat._input.toPlainText() == "半句草稿"                # noqa: SLF001
    assert card.is_retired(), "发出去之后这张卡还能点"


def test_saying_anything_retires_every_card(chat) -> None:
    first = _choices(chat)
    second = _choices(chat, "要不要它自己跑？", ("要", "先不要"))
    chat._input.setPlainText("我自己说")                          # noqa: SLF001
    chat._send()                                                  # noqa: SLF001
    assert chat.sent == ["我自己说"]
    assert first.is_retired() and second.is_retired()
    assert first.parent() is not None and first.options() == ["每天", "每周", "来了新文件就做"], "卡被拿掉了"
    first._pick("每天")                                           # noqa: SLF001
    assert chat.sent == ["我自己说"], "灰掉的卡还发得出去"


def test_no_choice_is_sent_while_answering(chat) -> None:
    card = _choices(chat)
    chat._worker = object()                                       # noqa: SLF001 - 假装正在回答
    try:
        said = chat.send_choice("每天")
    finally:
        chat._worker = None                                       # noqa: SLF001
    assert said and "没发出去" in said and chat.sent == []
    assert not card.is_retired()


def test_empty_options_show_nothing(chat) -> None:
    before = len(chat._choice_cards)                              # noqa: SLF001
    chat._on_file_ready({"choices": {"question": "?", "options": ["", "  "]}})   # noqa: SLF001
    assert len(chat._choice_cards) == before                      # noqa: SLF001
