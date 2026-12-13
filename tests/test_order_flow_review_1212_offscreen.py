# -*- coding: utf-8 -*-
"""订单助手「一次问一题」复核修掉的那几处（离屏，2026-12-12）。

- 卡片跟着后台重算重摆时，眼前这一题那一块不拆：「其他」里写了一半的字、开着的框都还在；
- 有键正按着时换题先攒着，松手照样算点了那一下，之后再换；
- 确认卡等着点时在卡上点一题不记（不然对话里夹出两条 user）；
- AI 栏本来就开着、这一单头一回摆出来时没有冲突：之后冒出来的冲突照样排到最前面。
复用 `tests/test_order_flow_offscreen.py` 那一套真资源页 + 真明言AI 页 + 假壳层；库是临时 SQLite，零联网、零模型。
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
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QPlainTextEdit, QPushButton  # noqa: E402

from bll.order_assist import flow, settings  # noqa: E402
from tests.inbox_builders import add_file, add_material  # noqa: E402
from tests.test_order_flow_offscreen import (_answer, _click, _make_rig, _open, _option_button, _qcard,  # noqa: E402
                                             _skip_to, _teardown, _wait_worker)

_app = QApplication.instance() or QApplication([])

pytestmark = pytest.mark.usefixtures("no_slot_errors")


@pytest.fixture
def rig(monkeypatch, tmp_path):
    r = _make_rig(monkeypatch, tmp_path)
    yield r
    _teardown(r)


def test_text_typed_in_other_survives_a_background_redraw(rig):
    _open(rig)
    q = next(x for x in rig.ctl._questions if x.item_kind == "text" and x.other)      # noqa: SLF001
    _skip_to(rig, q.item_key)
    qc = _qcard(rig)
    _click(qc.findChild(QPushButton, "questionOther"))
    edit = qc.findChild(QPlainTextEdit, "questionOtherEdit")
    edit.setFocus()
    QTest.keyClicks(edit, "ABC-12")
    rig.ctl.refresh()                     # 资源页后台重算 / 推荐回来：卡片重摆
    QApplication.processEvents()
    assert _qcard(rig) is qc, "眼前这一题那一块不拆"
    edit = qc.findChild(QPlainTextEdit, "questionOtherEdit")
    assert edit is not None and edit.toPlainText() == "ABC-12" and not qc._other_box.isHidden()   # noqa: SLF001


def test_a_pressed_option_keeps_its_click_and_the_new_question_comes_after(rig):
    from ui.widgets.question_card import QuestionCard

    _open(rig)
    qs = [x for x in rig.ctl._questions if x.options]                               # noqa: SLF001
    first, second = qs[0], qs[1]
    card = QuestionCard()
    card.resize(420, 600)
    card.show()
    QTest.qWaitForWindowExposed(card)
    got: list = []
    card.answered.connect(lambda qid, key, text: got.append((qid, key)))
    card.set_question(first, left=2)
    QApplication.processEvents()
    btn = next(b for b in card.findChildren(QPushButton, "assistChoice") if b.isVisible())
    QTest.mousePress(btn, Qt.MouseButton.LeftButton)
    card.set_question(second, left=1)     # 按着没松手时后台换来一题
    assert card.question() is first and btn.isVisible(), "按着的那颗键不拆"
    QTest.mouseRelease(btn, Qt.MouseButton.LeftButton)
    assert got and got[0][0] == first.qid, "松手照样算点了那一下"
    QTest.qWait(400)
    assert card.question() is second, "松手之后换成新那一题"
    card.hide()
    card.deleteLater()
    QApplication.processEvents()


def test_a_click_while_a_confirm_card_waits_is_not_recorded(rig):
    _open(rig)
    _skip_to(rig, "edge")
    qc = _qcard(rig)
    before = len(rig.svc.load_history(rig.chat._session_id))                         # noqa: SLF001
    rig.chat._last_confirm_card = object()                                           # noqa: SLF001 - 假装一张确认卡等着点
    try:
        _click(_option_button(qc, "精磨四边"))
    finally:
        rig.chat._last_confirm_card = None                                           # noqa: SLF001
    assert not _answer(rig, "edge")
    assert len(rig.svc.load_history(rig.chat._session_id)) == before                 # noqa: SLF001
    assert "确认卡" in rig.chat._hint.text() and "这一题没记下" in rig.chat._hint.text()   # noqa: SLF001


def test_a_conflict_appearing_while_the_panel_is_open_goes_first(monkeypatch, tmp_path):
    r = _make_rig(monkeypatch, tmp_path, conflict=False)
    try:
        r.shell.mode = "panel"            # AI 栏本来就开着（第一次自动打开之后的常态）
        _open(r)
        assert r.shell.opened == 0 and settings.has_record(r.oid), "卡片摆在人眼前就记一笔「摆过」"
        assert not settings.seen_today(r.oid), "摆过不算今天自动开过"
        from bll.store import db

        conn = db.connect()
        try:
            mf = add_file(conn, r.oid, "料单.xls", doc_kind="material_list")
            add_material(conn, r.oid, mf, [("6钢+12A+6钢", 1200, 2400)], project="歇甲庄", notes=["精磨四边"])
        finally:
            conn.close()
        r.orders.on_order_changed_outside()
        _wait_worker(r.ctl)
        q = _qcard(r).question()
        assert q.item_key == "edge" and q.step == flow.STEP_DECIDE, "新冒出来的冲突排到最前面"
    finally:
        _teardown(r)
