# -*- coding: utf-8 -*-
"""AI收件箱页签上「一句话写规则」（离屏，2026-10-18，`ui/widgets/inbox_panel.py` + `activity/orders_activity.py`）。

钉住的：输入一句、点「整理」→ 发给资源页翻译（后台任务，用例当场跑）→ 程序读到的那一句摆在下面、能存的才露「存」；
点「存」→ 写库、页签当场重算、框清掉；「取消」什么都不写；没听懂 / 存不进去的只摆原因、没有「存」。
翻译那一步钉成假模型；库是临时 SQLite。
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
from PySide6.QtWidgets import QApplication  # noqa: E402

from activity import inbox_board  # noqa: E402
from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.inbox import answers, custom_items, plain, policy  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_material, add_order, legacy_checklist  # noqa: E402
from ui.widgets.inbox_panel import InboxPanel  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _old_checklist(monkeypatch):
    """照 2026-10-14 之前那份清单测（封胶这类加工选项必答），同别的收件规则用例。"""
    legacy_checklist(monkeypatch)


@pytest.fixture(autouse=True)
def _fresh():
    policy.reset_cache()
    custom_items.reset()
    yield
    policy.reset_cache()
    custom_items.reset()


@pytest.fixture
def switch(monkeypatch):
    from bll import company

    monkeypatch.setattr(company, "load_company_config", lambda: {"inbox": {"rules_enabled": True}})


@pytest.fixture
def as_reviewer(monkeypatch):
    ident = Identity("czzhy", "pro", "cloud", "jxqc", caps=(caps.KB_REVIEW,))
    monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
    monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: "czzhy")
    monkeypatch.setattr("bll.auth.service.display_name", lambda cfg=None: "张浩雨")


def _seed(conn) -> int:
    oid = add_order(conn, contract_no="JX261018001", customer="某某门窗", project="某小区一期")
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    add_contract(conn, oid, cf, customer="某某门窗有限公司", order_date="2026.10.1",
                 requirements="1、精磨四边\n2、钢化打3C标\n3、铁架裸片\n4、客户自提")
    add_material(conn, oid, mf, [("6钢+12A+6钢", 1200, 2400)], project="某小区一期")
    return oid


@pytest.fixture
def page(monkeypatch, tmp_path, switch):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "inbox_plain.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    conn = real(db_path)
    oid = _seed(conn)
    conn.close()
    monkeypatch.setattr(inbox_board, "AUTO", True)
    from activity.orders_activity import OrdersActivity

    p = OrdersActivity()
    p._exec_dialogs = False          # noqa: SLF001
    p._confirm_dialogs = False       # noqa: SLF001
    p._inbox_panel.exec_dialogs = False                       # noqa: SLF001
    p.oid = oid
    yield p
    p.inbox_board.shutdown()
    p.deleteLater()


def _fake(monkeypatch, raw):
    monkeypatch.setattr(plain, "_ask_model", lambda prompt, settings, **k: (raw, ""))


# ---------------------------------------------------------------- 页签控件本身

def test_panel_strip_sends_the_sentence_and_shows_what_was_read() -> None:
    panel = InboxPanel()
    said: list = []
    panel.say_requested.connect(said.append)
    saved: list = []
    panel.say_confirmed.connect(saved.append)
    assert panel._say_box.isHidden() and panel._say.placeholderText() == "一句话写规则"   # noqa: SLF001
    panel._say.setText("  ")                                                           # noqa: SLF001
    panel._say_btn.click()                                                             # noqa: SLF001
    assert said == []
    panel._say.setText("中空单不用追封胶")                                             # noqa: SLF001
    panel._say_btn.click()                                                             # noqa: SLF001
    assert said == ["中空单不用追封胶"] and not panel._say.isEnabled()                 # noqa: SLF001
    good = plain.Draft(kind=plain.RULE, readout="加工是中空的单子，「封胶」没收到不算缺。", trial=["这一单套得上"])
    panel.show_say_draft(good)
    assert not panel._say_box.isHidden() and panel._say.isEnabled()                   # noqa: SLF001
    assert panel._say_out.text() == "加工是中空的单子，「封胶」没收到不算缺。\n这一单套得上"   # noqa: SLF001
    assert not panel._say_ok.isHidden()                                               # noqa: SLF001
    panel._say_ok.click()                                                             # noqa: SLF001
    assert saved == [good] and panel._say.text() == ""                                # noqa: SLF001
    bad = plain.Draft(kind=plain.UNCLEAR, question="你说的「打胶」是封胶还是胶深？")
    panel.show_say_draft(bad)
    assert panel._say_ok.isHidden() and panel._say_out.text() == "你说的「打胶」是封胶还是胶深？"   # noqa: SLF001
    panel._say_no.click()                                                             # noqa: SLF001
    assert panel._say_box.isHidden() and panel._say_draft is None                     # noqa: SLF001


# ---------------------------------------------------------------- 接在资源页上

def _enter(page):
    page.refresh()
    page.enter_folder(page.oid)
    return page._inbox_panel                                   # noqa: SLF001


def test_a_sentence_on_the_tab_becomes_a_rule_and_the_tab_recomputes(page, as_reviewer, monkeypatch) -> None:
    from bll.store import db

    _fake(monkeypatch, {"kind": "rule", "item": "封胶", "action": "不算缺", "conds": [{"item": "加工", "options": ["中空"]}],
                        "reason": "本厂一律黑胶"})
    panel = _enter(page)
    assert panel.row_for("sealant").parent().text(0).startswith("没收到")
    panel._say.setText("中空单不用追封胶，本厂一律黑胶")                                 # noqa: SLF001
    panel._on_say()                                                                     # noqa: SLF001
    assert panel._say_out.text().splitlines()[:2] == ["加工是中空的单子，「封胶」没收到不算缺。", "这一单套得上"]   # noqa: SLF001
    assert not panel._say_ok.isHidden()                                                 # noqa: SLF001
    panel._say_ok.click()                                                               # noqa: SLF001
    hint = page._hint.text()                                                            # noqa: SLF001
    assert "已确认 1 条" in hint and "这一单已标「封胶」不算缺" in hint, hint
    assert panel._say_box.isHidden()                                                    # noqa: SLF001
    conn = db.connect()
    try:
        assert [r.item for r in policy.load(conn).rules] == ["sealant"]
        assert answers.load(conn, page.oid)["sealant"]["mode"] == answers.WAIVE
    finally:
        conn.close()
    assert panel.row_for("sealant").parent().text(0).startswith("不算缺")


def test_this_order_only_goes_through_the_tab_write_path(page, as_reviewer, monkeypatch) -> None:
    from bll.store import db

    _fake(monkeypatch, {"kind": "once", "item": "封胶", "reason": "客户口头说了"})
    panel = _enter(page)
    panel._say.setText("这单封胶不用追了")                                               # noqa: SLF001
    panel._on_say()                                                                     # noqa: SLF001
    assert panel._say_out.text() == "这一单「封胶」没收到不算缺（只这一单）。"              # noqa: SLF001
    panel._say_ok.click()                                                               # noqa: SLF001
    assert page._hint.text() == "已标「封胶」这一单不算缺"                                # noqa: SLF001
    conn = db.connect()
    try:
        assert answers.load(conn, page.oid)["sealant"]["mode"] == answers.WAIVE
        assert not policy.load(conn).rules and not policy.load(conn).pending
    finally:
        conn.close()


def test_a_sentence_the_program_cannot_store_only_shows_why(page, as_reviewer, monkeypatch) -> None:
    from bll.store import db

    _fake(monkeypatch, {"kind": "rule", "item": "尺寸", "action": "不算缺"})
    panel = _enter(page)
    panel._say.setText("尺寸不用追")                                                      # noqa: SLF001
    panel._on_say()                                                                     # noqa: SLF001
    assert "不许放宽" in panel._say_out.text() and panel._say_ok.isHidden()              # noqa: SLF001
    monkeypatch.setattr(plain, "_ask_model", lambda *a, **k: (None, plain.NO_MODEL_SAID))
    panel._say.setText("随便")                                                            # noqa: SLF001
    panel._on_say()                                                                     # noqa: SLF001
    assert panel._say_out.text() == plain.NO_MODEL_SAID + "。" and panel._say_ok.isHidden()   # noqa: SLF001
    conn = db.connect()
    try:
        assert not policy.load(conn).rules and not policy.load(conn).pending
    finally:
        conn.close()


def test_stopping_an_item_from_the_tab_changes_the_checklist(page, as_reviewer, monkeypatch) -> None:
    _fake(monkeypatch, {"kind": "item_stop", "item": "封胶", "reason": "本厂不问打胶"})
    panel = _enter(page)
    panel._say.setText("以后不查封胶了")                                                   # noqa: SLF001
    panel._on_say()                                                                     # noqa: SLF001
    assert panel._say_out.text() == "清单上不再问「封胶」。"                                # noqa: SLF001
    panel._say_ok.click()                                                               # noqa: SLF001
    assert "已确认 1 条" in page._hint.text(), page._hint.text()                         # noqa: SLF001
    assert panel.row_for("sealant") is None
