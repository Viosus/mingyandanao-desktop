"""报价页「价目表」那一段的「加工费」，与这一段放在报价页里的几件事（离屏，`activity/price_books_panel.py`）。

2026-12-04 报价改版：价目表从设置页挪回报价页（用户：「把价目表从设置里转移到报价功能里面去维护」）。
2026-12-06「基价与加价规则」整页重排成「约定价」、搬去 `activity/agreed_prices_panel.py`（用例在
`tests/test_agreed_prices_panel_offscreen.py`），这个面板收成只管「加工费」（成本模型那本里剩下的格子）。
流动价格那一页在 `tests/test_price_maintenance_offscreen.py`。

锁的事：
- 「加工费」一格一行、不摆流动价格表那几类与退役的老格子；双击金额改、记历史；没有「维护价格」一格都不摆；
- 「删除选中」删的是表上那一格、说的是「加工费」；筛着的时候新加的那一格被筛掉就把搜索框清空；
- 约定价那一页不摆成本模型那本（它在「加工费」）；
- 设置页再也没有「价目表」那一组，老的 `focus=prices` 转到报价页；这一段不把报价页撑过工作区下限 600；
- 结果只说成没成，不接下一步（铁律 12）。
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
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

import activity.price_books_panel as panel_mod  # noqa: E402
from bll.store import db as db_mod  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def db(monkeypatch, tmp_path):
    path = str(tmp_path / "prices_ui.db")
    db_mod.connect(path).close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    monkeypatch.setattr(panel_mod, "can_see_price", lambda: True)
    monkeypatch.setattr("activity.pricing_activity.can_see_price", lambda: True)
    monkeypatch.setattr("bll.auth.service.can_admin", lambda cfg=None: True)
    return path


def _seed(db_path, *, with_price=True):
    conn = db_mod.connect(db_path)
    conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX260801001','山东冠鲁')")
    if with_price:
        conn.execute("INSERT INTO price_books(name, enabled) VALUES('标准价目表', 1)")
        conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(1, '6厚钢化', 128)")
        conn.execute(
            "INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json, enabled, seq)"
            " VALUES(1, '异形加价', 'percent_of_base', 15, ?, 1, 0)",
            (json.dumps({"remark_contains": ["异形"]}, ensure_ascii=False),))
    conn.commit()
    conn.close()


def _page():
    from activity.pricing_activity import PricingActivity

    page = PricingActivity()
    page._exec_dialogs = False                           # noqa: SLF001
    return page


def test_the_quote_page_has_the_price_section_and_stays_narrow(db):
    _seed(db)
    page = _page()
    said = page.apply_params({"focus": "prices", "tab": "rules"})
    assert said == "已打开报价页的「价目表」。"
    panel = page._prices.books                             # noqa: SLF001
    assert page._prices.current_tab() == "books"           # noqa: SLF001 - 老的 rules 落到「约定价」
    assert panel._rules_table.rowCount() == 1 and panel._items_table.rowCount() == 1   # noqa: SLF001
    for key in ("brands", "fees", "books", "params"):
        page._prices.show_tab(key)                         # noqa: SLF001
        assert page.minimumSizeHint().width() <= 600, key


def test_settings_no_longer_has_a_price_group_and_forwards_the_old_focus(db):
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    page._exec_dialogs = False                           # noqa: SLF001
    assert "prices" not in page._nav_buttons             # noqa: SLF001
    jumps: list[tuple] = []
    page.navigate.connect(lambda p, q: jumps.append((p, q)))
    assert page.apply_params({"focus": "prices", "tab": "rules"}) == "已打开报价页的「价目表」。"
    _app.processEvents()
    assert jumps == [("pricing", {"focus": "prices", "tab": "rules"})]


def test_the_agreed_tab_never_lists_the_cost_book(db):
    """成本模型那本 2026-12-04 起在「加工费」那一页单独摆：有「维护价格」的人看「约定价」的左表里也没有它。"""
    from bll.pricing.cost_model import COST_BOOK_NAME

    _seed(db)
    _seed_cost(db)
    page = _page()
    page.apply_params({"focus": "prices", "tab": "books"})
    table = page._prices.books._book_table                 # noqa: SLF001
    names = [table.item(r, 0).text() for r in range(table.rowCount())]
    assert names == ["标准价目表"] and COST_BOOK_NAME not in names


def test_captions_are_names_only(db):
    from PySide6.QtWidgets import QLineEdit, QPushButton

    page = _page()
    for part in (page._prices, page._prices.books, page._prices.fees):   # noqa: SLF001
        for edit in part.findChildren(QLineEdit):
            ph = edit.placeholderText()
            assert "（" not in ph and "如" not in ph and len(ph) <= 8, ph
        for btn in part.findChildren(QPushButton):
            assert not btn.toolTip() and len(btn.text()) <= 8, btn.text()


# ---------------------------------------------------------------- 加工费（成本模型那本，2026-12-02 能改价；2026-12-04 单独一页）

def _seed_cost(db_path):
    from bll.pricing import engine

    conn = db_mod.connect(db_path)
    engine.seed_cost_model_book(conn, {"version": "2026", "cells": [
        {"charge": "raw_glass", "glass": "超白", "thickness_mm": 12, "amount": 1700, "unit": "per_ton"},
        {"charge": "insulate", "spacer_mm": 12, "length_max_m": 6, "amount": 40, "unit": "per_m2"},
        {"charge": "insulate", "spacer_mm": 16, "length_max_m": 6, "amount": 47, "unit": "per_m2"},
        {"charge": "pvb", "length_max_m": 8, "amount": 20, "unit": "per_layer_m2"}]})
    conn.close()


def test_fees_show_one_cell_per_row_without_the_moved_ones_and_edit_with_history(db):
    from bll.pricing import books

    _seed_cost(db)
    page = _page()
    page.apply_params({"focus": "prices", "tab": "fees"})
    panel = page._prices.fees                              # noqa: SLF001
    table = panel._rules_table                             # noqa: SLF001
    heads = [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]
    assert heads == list(books.COST_COLUMNS)
    names = [table.item(r, 1).text() for r in range(table.rowCount())]
    assert len(names) == 2 and all("中空" in n for n in names), names   # 原片 / PVB 在流动价格表里，老格子不摆
    assert {b.text() for b in panel.findChildren(QPushButton)} == {"加一格…", "导入成本模型价表", "删除选中"}
    said = []
    panel.said.connect(said.append)
    amount = table.item(0, books.COST_AMOUNT_COL)
    assert amount.flags() & Qt.ItemFlag.ItemIsEditable
    old = amount.text()
    amount.setText("44")                                   # 双击改完回车：itemChanged 写库
    assert said[-1] == f"已把「{names[0]}」从 {old} 改成 44。"
    r = [table.item(i, 1).text() for i in range(table.rowCount())].index(names[0])
    table.setCurrentCell(r, books.COST_AMOUNT_COL)
    assert panel._history.count() == 1 and f"{old} 改成 44" in panel._history.item(0).text()   # noqa: SLF001
    table.item(r, books.COST_AMOUNT_COL).setText("贵")
    assert said[-1] == "金额要是数。"
    page.close()


def test_fees_need_price_edit(db, monkeypatch):
    _seed_cost(db)
    monkeypatch.setattr("bll.auth.service.can_admin", lambda cfg=None: False)
    page = _page()
    assert page._prices._tabs.buttons["fees"].isHidden()  # noqa: SLF001
    page._prices.fees.refresh()                            # noqa: SLF001
    assert page._prices.fees._rules_table.rowCount() == 0  # noqa: SLF001


def test_delete_selected_removes_that_cell_and_calls_it_a_fee(db):
    from bll.pricing import books

    _seed_cost(db)
    page = _page()
    page.apply_params({"focus": "prices", "tab": "fees"})
    panel = page._prices.fees                              # noqa: SLF001
    said = []
    panel.said.connect(said.append)
    panel._delete_row()                                    # noqa: SLF001
    assert said[-1] == books.NO_ROW, "没选中：说一句，不删"
    table = panel._rules_table                             # noqa: SLF001
    page._prices._search.setText("16A")                    # noqa: SLF001 - 筛着的时候删的是眼前那一格
    assert table.rowCount() == 1
    rule_id = int(panel._rule_rows[0]["id"])               # noqa: SLF001
    table.setCurrentCell(0, 1)
    panel._delete_row()                                    # noqa: SLF001
    assert said[-1] == f"已删除 1 条加工费（编号 {rule_id}）。"
    page._prices._search.clear()                           # noqa: SLF001
    left = [table.item(r, 1).text() for r in range(table.rowCount())]
    assert len(left) == 1 and "12A" in left[0]
    page.close()


def test_a_new_cell_that_the_search_hides_clears_the_search_box(db):
    from bll.pricing import price_updates as pu

    _seed_cost(db)
    page = _page()
    page.apply_params({"focus": "prices", "tab": "fees"})
    panel = page._prices.fees                              # noqa: SLF001
    box = page._prices._search                             # noqa: SLF001
    box.setText("16A")
    rule_id, said = panel.save_cost_cell("insulate", {"spacer_mm": 18, "length_max_m": 6}, 50)
    assert rule_id is not None and said.startswith("已加一格")
    assert box.text() == "", "新加的那一格被搜索词筛掉了：清空搜索框"
    cur = panel._rules_table.currentRow()                  # noqa: SLF001
    assert panel._rule_rows[cur]["id"] == rule_id and panel._rules_table.rowCount() == 3   # noqa: SLF001
    conn = db_mod.connect(db)
    try:
        assert any(int(c["rule_id"]) == rule_id for c in pu.book_cells(conn, pu.cost_book_id(conn)))
    finally:
        conn.close()
    page.close()
