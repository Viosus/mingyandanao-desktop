"""对话里写操作的放行少点按钮（2026-11-05 用户「会话中对于指令的放行过于繁琐，最好让用户尽量少点按钮」）。

拍板「只新增的直接做」：只新增一条、只产一份文件的写操作不弹卡、工具条上把结果露出来；改已有的、删除照旧要确认，
而且模型一次交来的几项摆成**一张**卡，每项一个勾、点一次。走真 QThread + 脚本化的假模型（同 test_chat_resume_timing）。
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop  # noqa: E402
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel  # noqa: E402

from bll.ai.llm_client import ChatResult, ToolCall  # noqa: E402
from bll.store import db  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _pump(predicate, timeout: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            _app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
            if predicate():
                return True
        _app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
    return False


class _Model:
    def __init__(self, script):
        self.script = list(script)

    def __call__(self, messages, **kwargs):
        if not self.script:
            raise AssertionError("假模型的剧本用完了")
        result = self.script.pop(0)
        cb = kwargs.get("stream_cb")
        if cb is not None and result.content:
            cb(result.content)
        return result


def _calls(*pairs) -> ChatResult:
    return ChatResult(tool_calls=[ToolCall(call_id=cid, name=name, arguments=json.dumps(args, ensure_ascii=False))
                                  for cid, name, args in pairs], finish_reason="tool_calls")


@pytest.fixture
def chat_page(tmp_path):
    from activity.main_window import MainWindow
    from bll.ai.chat_service import ChatService
    from bll.store.customers import create_customer

    db_path = str(tmp_path / "erpf.db")
    conn = db.connect(db_path)
    for name in ("冠鲁玻璃", "米兰之窗"):
        create_customer(conn, name, {"phone": "0533-1"})
    conn.close()
    win = MainWindow()
    chat = win._chat                     # noqa: SLF001
    chat._service = ChatService(db_path=db_path, cfg={"mock": False})  # noqa: SLF001
    chat._session_id = chat._service.create_session("少点按钮")        # noqa: SLF001
    chat._session_titled = True                                        # noqa: SLF001
    return chat, db_path


def _phones(db_path):
    conn = db.connect(db_path)
    try:
        return {r["name"]: r["phone"] for r in conn.execute("SELECT name, phone FROM customers")}
    finally:
        conn.close()


def _settled(chat) -> bool:
    return chat._worker is None and chat._resume_request is None  # noqa: SLF001


def test_two_changes_in_one_reply_are_one_card_and_an_unticked_one_is_left_alone(chat_page, monkeypatch) -> None:
    import bll.ai.chat_service as cs
    from ui.widgets.chat_bubbles import ConfirmCard

    chat, db_path = chat_page
    monkeypatch.setattr(cs, "chat", _Model([
        _calls(("c1", "update_customer_info", {"customer": "冠鲁玻璃", "fields": {"phone": "0533-2"}}),
               ("c2", "update_customer_info", {"customer": "米兰之窗", "fields": {"phone": "0311-9"}})),
        ChatResult(content="冠鲁改好了，米兰之窗没改。"),
    ]))
    chat._input.setPlainText("两家的电话都改一下")   # noqa: SLF001
    chat._send()                                     # noqa: SLF001
    assert _pump(lambda: chat._last_confirm_card is not None)   # noqa: SLF001
    _pump(lambda: chat._worker is None)                          # noqa: SLF001
    cards = chat.findChildren(ConfirmCard)
    assert len(cards) == 1, "两项要确认的写操作合成一张卡"
    card = cards[0]
    boxes = card.findChildren(QCheckBox)
    assert len(boxes) == 2 and all(b.isChecked() for b in boxes)
    title = next(lab.text() for lab in card.findChildren(QLabel) if lab.property("class") == "confirmTitle")
    assert title == "确认这 2 项？"
    # 2026-12-06：每一项一句人话（勾选框不带字，读屏名是这一项动作的名字），要改成的值在那一句与逐项行里；
    # 参数原值一字不差，收在各自的「展开原始参数」后面
    assert all(b.text() == "" and b.accessibleName() == "改客户资料" for b in boxes)
    said = [lab.text() for lab in card.findChildren(QLabel) if lab.property("class") == "confirmSaid"]
    assert len(said) == 2 and "冠鲁玻璃" in said[0] and "米兰之窗" in said[1], said
    shown = " ".join(lab.text() for lab in card.findChildren(QLabel)
                     if lab.property("class") in ("confirmSaid", "briefRowValue"))
    assert "0533-2" in shown and "0311-9" in shown, "每一项要改成什么摆在面上"
    raw = [lab for lab in card.findChildren(QLabel) if lab.property("class") == "confirmArgs"]
    assert len(raw) == 2 and all(lab.isHidden() for lab in raw), "那块 JSON 收着"
    assert '"0533-2"' in raw[0].text() and '"0311-9"' in raw[1].text(), "每一项的参数原值都在"
    boxes[1].setChecked(False)
    assert card.skipped() == ["c2"]
    card._ok.click()                                  # noqa: SLF001
    assert _pump(lambda: _settled(chat))
    assert _phones(db_path) == {"冠鲁玻璃": "0533-2", "米兰之窗": "0533-1"}
    results = [lab.text() for lab in card.findChildren(QLabel)
               if lab.property("class") == "confirmState" and lab.text()]
    assert any("冠鲁玻璃" in t for t in results) and any("取消" in t for t in results), results
    assert chat._last_confirm_card is None           # noqa: SLF001
    assert len(chat.findChildren(ConfirmCard)) == 1, "没有第二张卡"


def test_a_new_record_runs_without_a_card_and_shows_its_result(chat_page, monkeypatch) -> None:
    import bll.ai.chat_service as cs
    from ui.widgets.chat_bubbles import ConfirmCard, ToolStrip

    chat, db_path = chat_page
    monkeypatch.setattr(cs, "chat", _Model([
        _calls(("c1", "update_customer_info", {"customer": "青岛沐鑫"})),
        ChatResult(content="建好了。"),
    ]))
    chat._input.setPlainText("新建客户 青岛沐鑫")   # noqa: SLF001
    chat._send()                                     # noqa: SLF001
    assert _pump(lambda: _settled(chat))
    assert _pump(lambda: "青岛沐鑫" in _phones(db_path))
    assert not chat.findChildren(ConfirmCard), "新建不弹卡"
    # 这家还没有 = 新建，名字跟着换（2026-12-06）；名字下面先是「要做的事」那一句，再是结果那一句
    strip = next(s for s in chat.findChildren(ToolStrip) if s._title.text() == "新建客户资料")  # noqa: SLF001
    said = strip._said                               # noqa: SLF001
    assert not said.isHidden() and "青岛沐鑫" in said.text(), "要做的事那一句摆在名字下面"
    summary = strip._summary                         # noqa: SLF001
    assert not summary.isHidden() and "青岛沐鑫" in summary.text(), "结果那一句不折进「展开」里"


def test_a_single_item_card_looks_the_same_as_before() -> None:
    from ui.widgets.chat_bubbles import ConfirmCard

    card = ConfirmCard("todo_delete", "动的是：删掉待办「x」", '{"ids": ["t1"]}',
                       items=[{"call_id": "c1", "name": "todo_delete", "facts": "", "arguments": "{}"}])
    assert not card.findChildren(QCheckBox)
    title = next(lab.text() for lab in card.findChildren(QLabel) if lab.property("class") == "confirmTitle")
    assert title.startswith("确认") and title.endswith("？") and "项" not in title
    assert card.skipped() == []
    assert card.mark_done("已删除。", "todo_delete") is True
