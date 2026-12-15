# -*- coding: utf-8 -*-
"""明言AI 工作模式（2026-10-16，`bll/ai/work_modes.py`）：对话页那一半。

用户原话：「把总结规则做成ai会话的一个既定模式，以后会有更多的工作模式，所以你要把这个模式的开关设置成一个
"模式切换"的按钮，按下以后会有工作模式的列表，以及创建工作模式。」

钉住的口径：
- 输入框那一排有一颗叫「模式切换」的键；对话历史那一栏的「维护模式对话…」没了（挪进了列表）；
- 弹出来的是工作模式的列表（眼前这个对话用的那个勾着）+「创建工作模式…」，有能改的人建模式时多「改」「删」两个子菜单；
  菜单项只有名字；弹之前不连库；
- 点一个就把眼前这个对话换过去：库里记下、面板头名字右边摆出模式名、列表上那一行带前缀、提示条说一句结果；
- 维护模式先验口令；正在回答时换不了；
- 「开始新对话」接着用眼前的模式，维护模式除外；
- 建、改、删人建的模式走对话页那扇窗与确认小窗，删了的模式那个对话的面板头不再摆它。
- 2026-12-15 人建的叫「助手」：「创建工作模式…」那张表单换成「创建助手…」（明言AI 带着建，`tests/test_agent_build_offscreen.py`），
  建不了的人不摆这一项；表单只留在「改助手」里。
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

from PySide6.QtWidgets import QApplication, QInputDialog, QMenu  # noqa: E402

_app = QApplication.instance() or QApplication([])

from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402


def _who(*granted, username="zhang"):
    return Identity(username, "basic", "cloud", "jxqc", caps=tuple(granted))


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: ident.username)
    return use


@pytest.fixture
def page(tmp_path, as_user):
    from activity.chat_activity import ChatActivity
    from bll.ai.chat_service import ChatService
    from bll.store import db

    as_user(_who())
    path = str(tmp_path / "modes_ui.db")
    db.connect(path).close()
    p = ChatActivity()
    p._service = ChatService(db_path=path, cfg={"mock": True})   # noqa: SLF001
    p._reload_sessions()                                          # noqa: SLF001
    yield p
    p.close()
    p.deleteLater()


def _shown(page) -> list:
    """真弹一次「模式切换」：计时器在菜单开着时把里面摆了什么记下来再关掉（同客户页卡片菜单的用例）。
    换掉 QMenu.exec 不顶用——PySide6 照样走真的那一个，菜单一直开着、用例卡死。"""
    from PySide6.QtCore import QTimer

    shown: list = []

    def grab() -> None:
        popup = QApplication.activePopupWidget()
        shown.append(None if popup is None else _items(popup))
        if popup is not None:
            popup.close()

    QTimer.singleShot(0, grab)
    page.show_mode_menu()
    _app.processEvents()
    assert shown and shown[0] is not None, "「模式切换」没弹出菜单"
    return shown[0]


def _items(menu: QMenu) -> list:
    out = []
    for act in menu.actions():
        if act.isSeparator():
            out.append("—")
        elif act.menu() is not None:
            out.append((act.text(), [a.text() for a in act.menu().actions()]))
        else:
            out.append((act.text(), act.isChecked(), act.isEnabled()))
    return out


def _row_text(p) -> str:
    return p._session_list.currentItem().text()                  # noqa: SLF001


# ---------------------------------------------------------------- 键与菜单

def test_the_switch_lives_in_the_input_row_and_the_old_maintenance_button_is_gone(page) -> None:
    from PySide6.QtWidgets import QPushButton

    assert page._mode_btn.text() == "模式切换"                     # noqa: SLF001
    assert page._mode_btn.toolTip() == ""                          # noqa: SLF001
    assert not hasattr(page, "_maint_btn")
    texts = [b.text() for b in page.findChildren(QPushButton)]
    assert not any("维护模式对话" in t for t in texts), texts
    assert page._mode_btn.menu() is None, "不用 setMenu：Qt 会在键上画下拉箭头"  # noqa: SLF001


def test_the_menu_lists_the_modes_with_the_current_one_checked(page, monkeypatch) -> None:
    from bll.ai import work_modes
    from bll.store import db

    calls = []
    real = db.connect
    monkeypatch.setattr(db, "connect", lambda *a, **k: calls.append(1) or real(*a, **k))
    items = _shown(page)
    assert calls == [], "弹「模式切换」之前不许连库"
    # 单机模式有「维护价格」，「价目表维护」（2026-12-06）摆着；没有的人不摆（tests/test_price_maintain.py）
    assert items[:7] == [("普通对话", True, True), ("总结规则", False, True), ("填设备参数", False, True),
                         ("知识库引导", False, True), ("知识库维护", False, True), ("价目表维护", False, True),
                         ("维护模式", False, True)]
    # 2026-12-14 用户第 1 条：用得了订单助手的人多一项「订单助手…」（挑一单进去，tests/test_assistant_offer_1214.py）
    flow = [("订单助手…", False, True)] if work_modes.order_flow_allowed() else []
    assert items[7] == "—" and items[8:8 + len(flow)] == flow
    rest = items[8 + len(flow):]
    if flow:
        assert rest[0] == "—"
        rest = rest[1:]
    assert rest == [("创建助手…", False, True)], "没有人建的模式时没有改 / 删那两个子菜单"


def test_switching_records_the_mode_and_shows_it(page) -> None:
    sid = page._session_id                                         # noqa: SLF001
    page._switch_mode("rule_learn")                                # noqa: SLF001
    assert page._service.session_mode(sid) == "rule_learn"         # noqa: SLF001
    assert page._mode == "rule_learn"                              # noqa: SLF001
    header = page._header._mode_name                               # noqa: SLF001
    assert not header.isHidden() and header._full == "总结规则"     # noqa: SLF001
    assert _row_text(page).startswith("总结规则 · ")
    assert page._hint.text() == "已切换到「总结规则」。"            # noqa: SLF001
    page._switch_mode("normal")                                    # noqa: SLF001
    assert header.isHidden() and not _row_text(page).startswith("总结规则")
    assert page._service.session_mode(sid) == "normal"             # noqa: SLF001


def test_a_new_conversation_keeps_the_mode_except_maintenance(page, monkeypatch) -> None:
    page._switch_mode("rule_learn")                                # noqa: SLF001
    page._new_session()                                            # noqa: SLF001
    assert page._service.session_mode(page._session_id) == "rule_learn"  # noqa: SLF001
    assert page._header._mode_name._full == "总结规则"              # noqa: SLF001

    monkeypatch.setattr("bll.auth.maintenance.is_configured", lambda: True)
    monkeypatch.setattr("bll.auth.maintenance.verify_passphrase", lambda t: (t == "对的", "口令不对。"))
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("对的", True)))
    page._switch_mode("maintenance")                               # noqa: SLF001
    page._new_session()                                            # noqa: SLF001
    assert page._service.session_mode(page._session_id) == "normal", "维护模式每一次都要验口令"  # noqa: SLF001


def test_maintenance_asks_for_the_passphrase_first(page, monkeypatch) -> None:
    sid = page._session_id                                         # noqa: SLF001
    monkeypatch.setattr("bll.auth.maintenance.is_configured", lambda: False)
    page._switch_mode("maintenance")                               # noqa: SLF001
    assert page._service.session_mode(sid) == "normal"             # noqa: SLF001
    assert page._hint.text() == "这台机器还没有配置维护口令，没切换到维护模式。"  # noqa: SLF001

    monkeypatch.setattr("bll.auth.maintenance.is_configured", lambda: True)
    monkeypatch.setattr("bll.auth.maintenance.verify_passphrase", lambda t: (t == "对的", "口令不对。"))
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("错的", True)))
    page._switch_mode("maintenance")                               # noqa: SLF001
    assert page._service.session_mode(sid) == "normal" and page._hint.text() == "口令不对。"  # noqa: SLF001

    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("对的", True)))
    page._switch_mode("maintenance")                               # noqa: SLF001
    assert page._service.session_mode(sid) == "maintenance"        # noqa: SLF001
    assert _row_text(page).startswith("维护 · ")
    assert page._header._mode_name._full == "维护模式"              # noqa: SLF001


def test_no_switching_while_an_answer_is_running(page) -> None:
    sid = page._session_id                                         # noqa: SLF001
    page._worker = object()                                        # noqa: SLF001
    try:
        page._switch_mode("rule_learn")                            # noqa: SLF001
    finally:
        page._worker = None                                        # noqa: SLF001
    assert page._service.session_mode(sid) == "normal"             # noqa: SLF001
    # 原因那半句由 `_busy_refusal` 说（措辞归它管），这里只钉「这一下没做成的是什么」
    assert page._hint.text().endswith("没切换模式。"), page._hint.text()  # noqa: SLF001


def test_the_switch_steps_aside_while_an_answer_is_running(page) -> None:
    """回答的时候本来就换不了模式；「模式切换」藏起来，转圈与「正在思考…」摆在它那个位置上。
    量过：最窄的 AI 栏（320）里输入框那一排只给 301，两样一起要 386，前者藏起来是 272。"""
    page._set_busy(True)                                           # noqa: SLF001
    try:
        assert page._mode_btn.isHidden()                           # noqa: SLF001
    finally:
        page._set_busy(False)                                      # noqa: SLF001
    assert not page._mode_btn.isHidden()                           # noqa: SLF001


def test_opening_a_conversation_with_history_shows_its_mode(page) -> None:
    svc = page._service                                            # noqa: SLF001
    sid = svc.create_session(mode="rule_learn")
    svc._save_turn(sid, "user", "这三份对一对")                     # noqa: SLF001
    page._reload_sessions()                                        # noqa: SLF001
    other = svc.create_session()
    page._reload_sessions(select_id=other)                         # noqa: SLF001
    assert page._header._mode_name.isHidden()                      # noqa: SLF001
    page._open_session(sid)                                        # noqa: SLF001
    assert page._mode == "rule_learn" and page._header._mode_name._full == "总结规则"  # noqa: SLF001


# ---------------------------------------------------------------- 建、改、删人建的

class _FakeDialog:
    """代替「改助手」那扇窗：exec 时照填好的草稿点一次保存。"""

    def __init__(self, draft, on_save):
        self.draft, self.on_save, self.saved = draft, on_save, ""

    def exec(self):
        ok, said = self.on_save(self.draft)
        self.saved = said if ok else ""
        return 1 if ok else 0

    def deleteLater(self):  # noqa: N802
        pass


def test_create_edit_and_delete_a_mode_from_the_menu(page, monkeypatch) -> None:
    # 建的那条路 2026-12-15 起是明言AI 带着建（agent_save），这里直接在库里建一个，再从菜单改、删
    ok, _said, _mode = page._service.save_work_mode(name="出报价", instructions="先查价目表",  # noqa: SLF001
                                                    groups=["pricing"])
    assert ok
    page._reload_modes()                                           # noqa: SLF001
    items = _shown(page)
    assert ("出报价", False, True) in items
    assert ("改助手", ["出报价"]) in items and ("删除助手", ["出报价"]) in items

    key = next(m.key for m in page._modes if m.name == "出报价")    # noqa: SLF001
    page._switch_mode(key)                                         # noqa: SLF001
    assert _row_text(page).startswith("出报价 · ")

    mode = next(m for m in page._modes if m.name == "出报价")       # noqa: SLF001
    draft = {"name": "报价", "when": "要报价的时候", "instructions": "照价目表算", "groups": ["pricing"],
             "strong": True, "shared": False}
    seen = {}
    monkeypatch.setattr(page, "_mode_dialog",
                        lambda initial=None, on_save=None: seen.update(initial=initial) or _FakeDialog(draft, on_save))
    page._edit_mode(mode)                                          # noqa: SLF001
    assert seen["initial"]["name"] == "出报价" and seen["initial"]["when"] == ""
    assert page._hint.text() == "已改好助手「报价」。"               # noqa: SLF001
    assert next(m for m in page._modes if m.name == "报价").when == "要报价的时候"  # noqa: SLF001
    assert _row_text(page).startswith("报价 · ") and page._header._mode_name._full == "报价"  # noqa: SLF001

    class _Yes:
        def exec(self):
            return 1

    asked = []
    monkeypatch.setattr(page, "_mode_delete_confirm", lambda name: asked.append(name) or _Yes())
    page._delete_mode(next(m for m in page._modes if m.name == "报价"))  # noqa: SLF001
    assert asked == ["报价"] and page._hint.text() == "已删除助手「报价」。"  # noqa: SLF001
    assert page._header._mode_name.isHidden(), "删了的模式不再摆在面板头上"  # noqa: SLF001
    assert not _row_text(page).startswith("报价")


def test_a_failed_save_keeps_the_dialog_open_with_the_reason(page) -> None:
    from bll.ai.tools import TOOL_GROUPS
    from ui.widgets.work_mode_dialog import WorkModeDialog

    calls = []
    dlg = WorkModeDialog(None, groups=[(k, e[0]) for k, e in TOOL_GROUPS.items()], can_mine=True,
                         can_share=False, on_save=lambda d: calls.append(d) or (False, "名称是空的，没存。"))
    try:
        assert dlg._mine.isChecked() and not dlg._shared.isEnabled()   # noqa: SLF001
        dlg._group_boxes["rule_learn"].setChecked(True)            # noqa: SLF001
        dlg._save()                                                # noqa: SLF001
        assert calls and calls[0]["groups"] == ["rule_learn"] and calls[0]["shared"] is False
        assert dlg._said.text() == "名称是空的，没存。" and not dlg._said.isHidden()  # noqa: SLF001
        assert dlg.result() == 0 and dlg.saved == ""
    finally:
        dlg.deleteLater()


def test_editing_cannot_move_a_mode_between_mine_and_shared() -> None:
    from ui.widgets.work_mode_dialog import WorkModeDialog

    dlg = WorkModeDialog(None, groups=[("pricing", "报价与价目表")], can_mine=True, can_share=True,
                         initial={"name": "对账", "instructions": "逐笔", "groups": ["pricing"], "shared": True})
    try:
        assert dlg.windowTitle() == "改助手"
        assert dlg._shared.isChecked() and not dlg._shared.isEnabled() and not dlg._mine.isEnabled()  # noqa: SLF001
        assert dlg.draft()["groups"] == ["pricing"]
    finally:
        dlg.deleteLater()


def test_create_is_not_offered_when_neither_mine_nor_shared_is_possible(page, as_user) -> None:
    # 2026-12-15 起用不了的不摆（原先灰着）：建不了助手的人菜单里没有「创建助手…」
    as_user(_who(username=""))
    items = _shown(page)
    assert not any(isinstance(i, tuple) and i[0] == "创建助手…" for i in items), items


def test_the_header_elides_a_long_mode_name_and_keeps_it_in_the_data_tip() -> None:
    from ui.widgets.ai_panel_header import AiPanelHeader

    head = AiPanelHeader()
    try:
        head.set_work_mode("一个很长很长的工作模式名字")
        label = head._mode_name                                    # noqa: SLF001
        label.resize(40, label.height())
        label._fit()                                               # noqa: SLF001
        assert label.text() != "一个很长很长的工作模式名字" and label.text().endswith("…")
        assert label.toolTip() == "一个很长很长的工作模式名字" and label.property("tipKind") == "data"
        label.resize(2000, label.height())
        label._fit()                                               # noqa: SLF001
        assert label.text() == "一个很长很长的工作模式名字" and label.toolTip() == ""
        head.set_work_mode("")
        assert label.isHidden()
    finally:
        head.deleteLater()


def test_the_selftest_menu_gate_includes_the_switch() -> None:
    import inspect

    import main

    assert '"show_mode_menu"' in inspect.getsource(main.selftest_menu_targets)
