"""报价页「价目表」那一段的「基价与加价规则」「加工费」（离屏，`activity/price_books_panel.py`）。

2026-12-04 报价改版：价目表从设置页挪回报价页（用户：「把价目表从设置里转移到报价功能里面去维护」）。一个类摆两个页签：
`part="books"`「基价与加价规则」、`part="fees"`「加工费」（成本模型那本里剩下的格子）。流动价格那一页在
`tests/test_price_maintenance_offscreen.py`。

锁的事（与原先设置页那一组同一套判据）：
- 添加基价要配置或配置正则、单价大于 0；添加规则要名字、金额大于 0，计价方式显示中文；
- 新建空表落在「基价」上；从合同 / 料单建表先挑一单（测试里直接给编号）；
- 没看价权限时一行都不摆、说那一句没权限；「基价与加价规则」的下拉不摆成本模型那本（它在「加工费」）；
- 「加工费」一格一行、不摆流动价格表那几类与退役的老格子；双击金额改、记历史；没有「维护价格」一格都不摆；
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
from PySide6.QtWidgets import QApplication  # noqa: E402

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


def _books(page, tab="books"):
    page.apply_params({"focus": "prices", "tab": tab})
    return page._prices.books                              # noqa: SLF001


def test_the_quote_page_has_the_price_section_and_stays_narrow(db):
    _seed(db)
    page = _page()
    said = page.apply_params({"focus": "prices", "tab": "rules"})
    assert said == "已打开报价页的「价目表」。"
    panel = page._prices.books                             # noqa: SLF001
    assert page._prices.current_tab() == "books"           # noqa: SLF001
    panel.show_tab("rules")
    assert panel._stack.currentWidget() is panel._pages["rules"]   # noqa: SLF001
    assert panel._rules_table.rowCount() == 1             # noqa: SLF001
    assert page.minimumSizeHint().width() <= 600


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


def test_add_price_item_requires_config_and_price(db):
    _seed(db)
    page = _page()
    panel = _books(page)
    panel._i_config.setText("")                           # noqa: SLF001
    panel._i_pattern.setText("")                          # noqa: SLF001
    panel._i_price.setValue(100)                          # noqa: SLF001
    panel._add_item()                                     # noqa: SLF001
    assert "至少填一个" in page._hint.text()               # noqa: SLF001
    panel._i_config.setText("8厚钢化")                     # noqa: SLF001
    panel._i_price.setValue(0)                            # noqa: SLF001
    panel._add_item()                                     # noqa: SLF001
    assert "大于 0" in page._hint.text()                   # noqa: SLF001
    panel._i_config.setText("8厚钢化")                     # noqa: SLF001
    panel._i_price.setValue(150)                          # noqa: SLF001
    panel._add_item()                                     # noqa: SLF001
    assert page._hint.text() == "已添加一条基价。"          # noqa: SLF001
    assert panel._items_table.rowCount() == 2             # noqa: SLF001


def test_add_rule(db):
    _seed(db)
    page = _page()
    panel = _books(page)
    panel.show_tab("rules")
    panel._r_name.setText("打孔费")                        # noqa: SLF001
    panel._r_kind.setCurrentIndex(panel._r_kind.findData("per_hole"))   # noqa: SLF001
    panel._r_amount.setValue(5)                           # noqa: SLF001
    panel._r_trigger.setText("打孔")                       # noqa: SLF001
    panel._add_rule()                                     # noqa: SLF001
    assert page._hint.text() == "已添加规则「打孔费」。"     # noqa: SLF001
    assert panel._rules_table.rowCount() == 2             # noqa: SLF001
    assert "按孔" in [panel._rules_table.item(r, 2).text() for r in range(2)]   # noqa: SLF001


def test_new_book_lands_on_base_prices_and_says_only_the_outcome(db):
    _seed(db, with_price=False)
    page = _page()
    panel = _books(page)
    panel.show_tab("rules")
    panel._add_item()                                     # noqa: SLF001
    assert page._hint.text() == "还没有价目表。"            # noqa: SLF001
    panel._new_book()                                     # noqa: SLF001
    assert page._hint.text() == "已新建一张通用价目表。"    # noqa: SLF001
    assert panel._stack.currentWidget() is panel._pages["items"] and panel._book_box.count() == 1   # noqa: SLF001


def test_seeding_from_an_order_picks_one_first(db, monkeypatch):
    _seed(db, with_price=False)
    calls = []
    monkeypatch.setattr("bll.pricing.engine.seed_book_from_contract",
                        lambda conn, oid: (calls.append(oid), (None, "这一单没有合同价档。"))[1])
    page = _page()
    panel = _books(page)
    panel._seed_from_contract()                           # noqa: SLF001 - 测试里不弹挑单窗：什么都不做
    assert calls == []
    panel._seed_from_contract(1)                          # noqa: SLF001
    assert calls == [1] and page._hint.text() == "这一单没有合同价档。"   # noqa: SLF001


def test_no_price_permission_shows_nothing(db, monkeypatch):
    _seed(db)
    monkeypatch.setattr(panel_mod, "can_see_price", lambda: False)
    page = _page()
    panel = _books(page)
    assert "没有查看价格的权限" in page._hint.text() or "未登录" in page._hint.text()   # noqa: SLF001
    assert panel._items_table.rowCount() == 0 and panel._rules_table.rowCount() == 0   # noqa: SLF001
    assert panel._book_box.count() == 0                   # noqa: SLF001


def test_the_books_tab_never_lists_the_cost_book(db):
    """成本模型那本 2026-12-04 起在「加工费」那一页单独摆：管理员看「基价与加价规则」的下拉里也没有它。"""
    from bll.pricing.cost_model import COST_BOOK_NAME

    _seed(db)
    conn = db_mod.connect(db)
    conn.execute("INSERT INTO price_books(name, enabled) VALUES(?, 1)", (COST_BOOK_NAME,))
    conn.commit()
    conn.close()
    page = _page()
    box = _books(page)._book_box                          # noqa: SLF001
    names = [box.itemText(i) for i in range(box.count())]
    assert names and not any(COST_BOOK_NAME in n for n in names), names


def test_captions_are_names_only(db):
    from PySide6.QtWidgets import QDoubleSpinBox, QLineEdit

    page = _page()
    for part in (page._prices.books, page._prices.fees):   # noqa: SLF001
        for edit in part.findChildren(QLineEdit):
            ph = edit.placeholderText()
            assert "（" not in ph and "如" not in ph and len(ph) <= 8, ph
        for box in part.findChildren(QDoubleSpinBox):
            assert box.toolTip() and box.toolTip() == box.accessibleName(), box.toolTip()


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
    assert panel._book_box.isHidden() and panel._r_name.isHidden()   # noqa: SLF001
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
