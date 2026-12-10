"""工厂自己改价钱的那几扇窗与「新报价」（离屏，2026-12-03）。

锁的事：
- 报价页「价目表」（2026-12-04 从设置页挪来）：流动价格 / 加工费 / 本厂参数三个页签与「加一格…」只给有「维护价格」的人摆；
- 本厂参数那一页摆现在报价用的那一份，改了点「存」写进公司库，核不过的那一句写在底下；
- 加一格：成本模型那张表上选中一格再点，照那一格先填好（16A 照 18A 改一个数）；加上了表上选中新那一格；
- 报价页「新报价」：清掉框、名称、客户与眼前这一份，之后放进来的另起一份；改过没存的先问一句（测试里只回问句、不清）。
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

import activity.price_books_panel as panel_mod  # noqa: E402
from bll.pricing import company_params as cp, engine, price_updates as pu  # noqa: E402
from bll.quote import service  # noqa: E402
from bll.store import db as db_mod  # noqa: E402

_app = QApplication.instance() or QApplication([])

SEED = {"version": "2026", "cells": [
    {"charge": "raw_glass", "glass": "超白", "thickness_mm": 6, "amount": 1700, "unit": "per_ton"},
    {"charge": "insulate", "spacer_mm": 18, "length_max_m": 6, "amount": 50, "unit": "per_m2"},
]}


@pytest.fixture
def db(monkeypatch, tmp_path):
    path = str(tmp_path / "price_ui_1203.db")
    c = db_mod.connect(path)
    engine.seed_cost_model_book(c, SEED)
    c.close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    monkeypatch.setattr(panel_mod, "can_see_price", lambda: True)
    monkeypatch.setattr(service, "current_role", lambda: "pro")
    return path


def _editor(monkeypatch, yes: bool):
    monkeypatch.setattr("bll.pricing.books.can_edit_prices", lambda: yes)
    monkeypatch.setattr(panel_mod, "can_edit_prices", lambda: yes)


def _page(tab: str):
    """报价页「价目表」那一段的某个页签（2026-12-04 从设置页挪来）。"""
    from activity.pricing_activity import PricingActivity

    page = PricingActivity()
    page._exec_dialogs = False                           # noqa: SLF001
    page.apply_params({"focus": "prices", "tab": tab})
    return page, page._prices                            # noqa: SLF001


def _shown(prices) -> list[str]:
    return [k for k, b in prices._tabs.buttons.items() if not b.isHidden()]   # noqa: SLF001


def test_the_editor_tabs_and_add_cell_only_show_for_price_editors(db, monkeypatch):
    _editor(monkeypatch, False)
    page, prices = _page("fees")
    assert prices.current_tab() == "books" and _shown(prices) == ["books"]
    assert prices.fees._add_cell_btn.isHidden()           # noqa: SLF001
    _editor(monkeypatch, True)
    prices.apply_rights()
    prices.show_tab("fees")
    assert _shown(prices) == ["brands", "fees", "books", "params"]
    assert not prices.fees._add_cell_btn.isHidden()       # noqa: SLF001
    page.deleteLater()


def test_params_page_shows_what_quotes_use_and_saves_to_the_company(db, monkeypatch):
    _editor(monkeypatch, True)
    c = db_mod.connect()
    try:                                                  # 1.27.0 那样的老客户端先存过一份利润系数表
        assert cp.save(c, {"cost_model": {"profit": [{"thickness_min": 5, "thickness_max": 19,
                                                       "length_max_mm": 6000, "factor": 0.7}]}})[0]
    finally:
        c.close()
    page, prices = _page("params")
    form = prices.params
    edit = form._edits[("cost_model", "yield_rate_default")]                          # noqa: SLF001
    assert edit.text() == "0.85", "摆现在报价用的那一份（测试里是锦绣前程那一套）"
    assert form._edits[("cost_model", "profit_default")].text() == "0.7"            # noqa: SLF001
    assert not hasattr(form, "_profit"), "利润系数表拿掉了（2026-12-04）"
    edit.setText("八成")
    assert "取材率" in form.save()
    edit.setText("0.82")
    said = form.save()
    assert said.startswith(cp.SAVED)
    c = db_mod.connect()
    try:
        stored = cp.stored(c)
        assert stored["cost_model"]["yield_rate_default"] == 0.82
        assert len(stored["cost_model"]["profit"]) == 1, "还没升级的电脑照旧按它算：存的时候原样带过去"
    finally:
        c.close()
    page.deleteLater()


def test_add_a_cell_from_the_selected_one(db, monkeypatch):
    _editor(monkeypatch, True)
    page, prices = _page("fees")
    panel = prices.fees
    assert panel._cost_mode                               # noqa: SLF001
    row = next(i for i, r in enumerate(panel._rule_rows) if "18A" in r["name"])       # noqa: SLF001
    panel._rules_table.setCurrentCell(row, 1)            # noqa: SLF001
    panel.add_cost_cell()
    dlg = panel._last_cell_dialog                        # noqa: SLF001
    assert dlg.charge() == "insulate" and dlg._edits["spacer_mm"].text() == "18"      # noqa: SLF001
    assert dlg._amount.text() == "50" and dlg._unit.text() == "元/㎡"                 # noqa: SLF001
    dlg._edits["spacer_mm"].setText("16")                # noqa: SLF001
    dlg._amount.setText("48")                             # noqa: SLF001
    said = dlg.add()
    assert said.startswith("已加一格「中空 16A") and dlg.added_id is not None
    cur = panel._rules_table.currentRow()                # noqa: SLF001
    assert panel._rule_rows[cur]["id"] == dlg.added_id    # noqa: SLF001
    page.deleteLater()


def test_new_quote_starts_over_and_asks_when_unsaved(db):
    from activity.pricing_activity import PricingActivity

    page = PricingActivity()
    page._exec_dialogs = False                           # noqa: SLF001
    page.refresh()
    wb = page._workbench                                 # noqa: SLF001
    wb._box.set_notes_text("6超白钢化+18A+6超白钢化 1000×2000 1片")                   # noqa: SLF001
    wb._read_timer.stop()                                # noqa: SLF001
    wb._start_read()                                     # noqa: SLF001
    wb._title.setText("甲公司 门玻璃")                    # noqa: SLF001
    wb._on_title_edited()                                # noqa: SLF001
    assert wb.doc is not None and wb._new_btn.text() == "新报价"                       # noqa: SLF001
    said = wb.new_quote()
    assert said == "「甲公司 门玻璃」还没存，丢掉它另起一份新报价？" and wb.doc is not None
    said = wb.new_quote(force=True)
    assert said == "已另起一份新报价。"
    assert wb.doc is None and wb._box.notes_text() == "" and wb._title.text() == ""    # noqa: SLF001
    page.deleteLater()
