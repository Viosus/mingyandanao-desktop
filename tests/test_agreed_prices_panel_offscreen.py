"""报价页「价目表」→「约定价」那一页（离屏，`activity/agreed_prices_panel.py`；页签条与搜索框在 `price_maintenance.py`）。

2026-12-06 用户：「基价与加价规则的界面太过于抽象，人类无法理解使用逻辑」「现在条目太多，需要有搜索条目的功能」。
原「基价与加价规则」整页重排、改叫「约定价」（页签 key 仍是 `books`）。bll 那一半（句子、小窗的格子、在不在用、试算）
在 `tests/test_agreed_prices.py`、`tests/test_quote_book_trial.py`，这里只锁界面：

- 左表三列（价目表 / 给谁用 / 现在），通用的那种写「其余客户」；右边抬头与两张表摆的就是 `agreed.page` 交的那几行；
- 小窗新增与修改（没成留着窗、成了关），双击一行 = 修改；删除走 `engine.delete_price_rows`；
- 没有「维护价格」：修改…、删除、改这一本… 灰着，新增与建表键照旧能用；看不到价一行都不摆；
- 搜索：三张表的行与行缓存一一对应，筛着的时候改的是眼前那一行；新增的那一条被筛掉就把搜索框清空；
  换页签清空、「本厂参数」那一页把框藏起来；流动价格、加工费两页同一个框；
- 试算：几行结果摆进列表，对上的单价与加上的费用在两张表里选中；
- 600 宽塞得进（套上真样式表量），拉宽变左右并排、缩回变上下摞；老的 `tab=items|rules` 落到这一页。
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
from PySide6.QtWidgets import QApplication, QBoxLayout, QMenu, QPushButton  # noqa: E402

from activity.agreed_prices_panel import ITEMS, LEFT_MAX_W, LEFT_MIN_W, RULES, AgreedPricesPanel  # noqa: E402
from bll.pricing import agreed, books  # noqa: E402
from bll.quote import service  # noqa: E402
from bll.store import db as db_mod  # noqa: E402
from bll.widgets import quote_text as qt  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def db(monkeypatch, tmp_path):
    path = str(tmp_path / "agreed_ui.db")
    db_mod.connect(path).close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    monkeypatch.setattr("bll.auth.service.can_admin", lambda cfg=None: True)
    monkeypatch.setattr("activity.pricing_activity.can_see_price", lambda: True)
    monkeypatch.setattr(service, "current_role", lambda: "pro")
    return path


def _seed(db_path) -> dict:
    """三本：通用的「标准价目表」（两条单价、两条另加的费用）、冠鲁专属的「冠鲁·合同」（一条单价）、一本空的。"""
    conn = db_mod.connect(db_path)
    conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX260801001','山东冠鲁')")
    cid = conn.execute("INSERT INTO customers(name) VALUES('山东冠鲁')").lastrowid
    std = conn.execute("INSERT INTO price_books(name, enabled) VALUES('标准价目表', 1)").lastrowid
    own = conn.execute("INSERT INTO price_books(name, customer_id, enabled) VALUES('冠鲁·合同', ?, 1)", (cid,)).lastrowid
    empty = conn.execute("INSERT INTO price_books(name, enabled) VALUES('价目表 3', 1)").lastrowid
    i1 = conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(?, '8超白钢化', 210)",
                      (std,)).lastrowid
    i2 = conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(?, '8厚夹胶', 320)",
                      (std,)).lastrowid
    conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(?, '8超白钢化', 198)", (own,))
    r1 = conn.execute(
        "INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json, enabled, seq)"
        " VALUES(?, '打孔费', 'per_hole', 5, ?, 1, 0)",
        (std, json.dumps({"remark_contains": ["打孔"]}, ensure_ascii=False))).lastrowid
    r2 = conn.execute(
        "INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json, enabled, seq)"
        " VALUES(?, '运费', 'fixed', 200, '{}', 1, 0)", (std,)).lastrowid
    conn.commit()
    conn.close()
    return {"std": int(std), "own": int(own), "empty": int(empty), "i1": int(i1), "i2": int(i2),
            "r1": int(r1), "r2": int(r2)}


def _page(tab: str = "books"):
    from activity.pricing_activity import PricingActivity

    page = PricingActivity()
    page._exec_dialogs = False                           # noqa: SLF001
    page.apply_params({"focus": "prices", "tab": tab})
    return page, page._prices.books                      # noqa: SLF001


def _cells(table) -> list[tuple]:
    return [tuple(table.item(r, c).text() for c in range(table.columnCount())) for r in range(table.rowCount())]


def _pick_book(panel, book_id: int) -> None:
    r = next(i for i, row in enumerate(panel._book_rows) if row["id"] == book_id)   # noqa: SLF001
    panel._book_table.selectRow(r)                       # noqa: SLF001


def _said(panel) -> list[str]:
    out: list[str] = []
    panel.said.connect(out.append)
    return out


# ---------------------------------------------------------------- 摆什么

def test_the_tab_is_called_agreed_prices_and_lists_every_book_with_who_and_state(db):
    ids = _seed(db)
    page, panel = _page()
    assert dict(qt.PRICE_TABS)["books"] == "约定价"
    assert page._prices._tabs.buttons["books"].text() == "约定价"       # noqa: SLF001
    assert isinstance(panel, AgreedPricesPanel) and page._prices.current_tab() == "books"   # noqa: SLF001
    heads = [panel._book_table.horizontalHeaderItem(c).text() for c in range(3)]   # noqa: SLF001
    assert heads == list(agreed.BOOK_COLUMNS) == ["价目表", "给谁用", "现在"]
    # 编号大的在前；通用的写「其余客户」；空的那一本挑不上，「标准价目表」照旧在用
    assert _cells(panel._book_table) == [("价目表 3", "其余客户", "空的"),            # noqa: SLF001
                                         ("冠鲁·合同", "山东冠鲁", "在用"),
                                         ("标准价目表", "其余客户", "在用")]
    _pick_book(panel, ids["std"])
    conn = db_mod.connect()
    try:
        want = agreed.page(agreed.snapshot(conn), ids["std"])
    finally:
        conn.close()
    assert panel._head.text() == want["head"] == "标准价目表（其余客户，在用）"       # noqa: SLF001
    assert _cells(panel._items_table) == [tuple(r["cells"]) for r in want["items"]]   # noqa: SLF001
    assert _cells(panel._rules_table) == [tuple(r["cells"]) for r in want["rules"]]   # noqa: SLF001
    assert _cells(panel._items_table)[0] == (str(ids["i1"]), "8超白钢化", "210 元/㎡")   # noqa: SLF001
    assert _cells(panel._rules_table) == [                                           # noqa: SLF001
        (str(ids["r1"]), "打孔费", "备注或配置里有「打孔」：每孔加 5 元"),
        (str(ids["r2"]), "运费", "整单加 200 元（只收一次）")]
    # 那一句放不下时全文在悬停里（数据悬停）
    from tests.probes_shell import is_data_item

    cell = panel._rules_table.item(0, 2)                 # noqa: SLF001
    assert cell.toolTip() == want["rules"][0]["text"] and is_data_item(cell)
    page.deleteLater()


def test_old_item_and_rule_focus_land_here_and_scroll_to_that_table(db):
    _seed(db)
    from activity.pricing_activity import PricingActivity

    page = PricingActivity()
    page._exec_dialogs = False                           # noqa: SLF001
    assert page.apply_params({"focus": "prices", "tab": "rules"}) == "已打开报价页的「价目表」。"
    panel = page._prices.books                           # noqa: SLF001
    assert page._prices.current_tab() == "books" and panel._part == "rules"   # noqa: SLF001
    assert panel._book_table.rowCount() == 3             # noqa: SLF001
    page.apply_params({"focus": "items"})
    assert page._prices.current_tab() == "books" and panel._part == "items"   # noqa: SLF001
    page.deleteLater()


# ---------------------------------------------------------------- 小窗：新增、修改、删除

def test_add_and_edit_a_price_through_the_dialog(db):
    ids = _seed(db)
    page, panel = _page()
    _pick_book(panel, ids["std"])
    said = _said(panel)
    priced: list[bool] = []
    panel.priced.connect(lambda: priced.append(True))
    dlg = panel.add_row(ITEMS)
    assert dlg.windowTitle() == "新增单价"
    dlg._edits["config"].setText("10超白钢化")             # noqa: SLF001
    assert dlg.save() == "单价要大于 0。" and dlg.result() == 0 and not priced, "没成：留着窗、那一句在窗底下"
    dlg._edits["unit_price"].setText("260")               # noqa: SLF001
    assert dlg.save() == "已添加一条单价。" and dlg.result() == 1
    assert said[-1] == "已添加一条单价。" and priced
    assert panel._items_table.rowCount() == 3             # noqa: SLF001
    new_row = panel._items_table.currentRow() if panel._items_table.selectedItems() else -1   # noqa: SLF001
    picked = {i.row() for i in panel._items_table.selectionModel().selectedRows()}           # noqa: SLF001
    assert picked == {2} and panel._item_rows[2]["cells"][1] == "10超白钢化", new_row         # noqa: SLF001

    # 双击一行 = 修改
    panel._items_table.cellDoubleClicked.emit(0, 1)       # noqa: SLF001
    dlg = panel._last_dialog                              # noqa: SLF001
    assert dlg.windowTitle() == "修改单价" and dlg._edits["config"].text() == "8超白钢化"   # noqa: SLF001
    assert dlg.save() == books.UNCHANGED and dlg.result() == 0
    dlg._edits["unit_price"].setText("215")               # noqa: SLF001
    assert dlg.save() == "已修改这一条单价。"
    conn = db_mod.connect()
    try:
        assert conn.execute("SELECT unit_price FROM price_items WHERE id = ?", (ids["i1"],)).fetchone()[0] == 215
    finally:
        conn.close()
    assert _cells(panel._items_table)[0][2] == "215 元/㎡"  # noqa: SLF001
    page.deleteLater()


def test_add_an_extra_charge_and_edit_the_book(db):
    ids = _seed(db)
    page, panel = _page()
    _pick_book(panel, ids["std"])
    dlg = panel.add_row(RULES)
    assert dlg.windowTitle() == "新增另加的费用"
    assert dlg._edits["words"].isHidden(), "「每一行」时条件那几格不摆"                  # noqa: SLF001
    dlg._edits["name"].setText("异形加价")                 # noqa: SLF001
    dlg._edits["when"].setCurrentIndex(dlg._edits["when"].findData(agreed.WHEN_COND))   # noqa: SLF001
    dlg._edits["kind"].setCurrentIndex(dlg._edits["kind"].findData("percent_of_base"))  # noqa: SLF001
    dlg._edits["amount"].setText("15")                    # noqa: SLF001
    assert dlg.save() == "条件一格都没填。" and dlg.result() == 0
    dlg._edits["words"].setText("异形、弧形")               # noqa: SLF001
    assert dlg.save() == "已添加「异形加价」。"
    assert ("异形加价", "备注或配置里有「异形」或「弧形」：加基价的 15%") in [r[1:] for r in _cells(panel._rules_table)]   # noqa: SLF001

    dlg = panel.edit_book()
    assert dlg.windowTitle() == "改这一本"
    assert [dlg._edits["customer"].itemText(i) for i in range(dlg._edits["customer"].count())] == [   # noqa: SLF001
        "其余客户", "山东冠鲁"]
    dlg._edits["name"].setText("通用价")                   # noqa: SLF001
    dlg._edits["enabled"].setCurrentIndex(dlg._edits["enabled"].findData("0"))          # noqa: SLF001
    assert dlg.save() == "已修改价目表「通用价」。"
    assert ("通用价", "其余客户", "停用") in _cells(panel._book_table), "停用的照摆、能再改回来"   # noqa: SLF001
    assert panel._book_id == ids["std"] and panel._head.text() == "通用价（其余客户，停用）"     # noqa: SLF001
    page.deleteLater()


def test_delete_goes_through_the_engine_and_takes_the_selected_rows(db, monkeypatch):
    ids = _seed(db)
    import bll.pricing.engine as engine

    calls = []
    real_delete = engine.delete_price_rows
    monkeypatch.setattr(engine, "delete_price_rows", lambda *a, **k: calls.append(a[1:]) or real_delete(*a, **k))
    page, panel = _page()
    _pick_book(panel, ids["std"])
    said = _said(panel)
    panel.delete_rows(ITEMS)
    assert said[-1] == books.NO_ROW and calls == [], "没选中：说一句，不删"
    panel._items_table.selectAll()                        # noqa: SLF001
    panel.delete_rows(ITEMS)
    assert calls == [(ITEMS, [ids["i1"], ids["i2"]])]
    assert said[-1] == f"已删除 2 条单价（编号 {ids['i1']}、{ids['i2']}）。"
    assert panel._items_table.rowCount() == 0             # noqa: SLF001
    panel._rules_table.selectRow(1)                       # noqa: SLF001
    panel.delete_rows(RULES)
    assert said[-1] == f"已删除 1 条另加的费用（编号 {ids['r2']}）。"
    assert [r[1] for r in _cells(panel._rules_table)] == ["打孔费"]    # noqa: SLF001
    page.deleteLater()


def test_the_row_menu_adds_edit_and_delete(db):
    ids = _seed(db)
    page, panel = _page()
    _pick_book(panel, ids["std"])
    row = panel._rule_rows[0]                             # noqa: SLF001
    menu = QMenu()
    menu.anchor_row = row
    panel._menu_extra(RULES, menu, [row])                 # noqa: SLF001
    acts = {a.text(): a for a in menu.actions() if a.text()}
    assert set(acts) == {"修改…", "删除"} and all(a.isEnabled() for a in acts.values())
    acts["修改…"].trigger()
    assert panel._last_dialog.windowTitle() == "修改另加的费用"         # noqa: SLF001
    assert panel._last_dialog._edits["name"].text() == "打孔费"         # noqa: SLF001
    acts["删除"].trigger()
    assert [r[1] for r in _cells(panel._rules_table)] == ["运费"]      # noqa: SLF001
    page.deleteLater()


# ---------------------------------------------------------------- 权限

def test_without_price_edit_the_edit_keys_are_grey_but_adding_still_works(db, monkeypatch):
    ids = _seed(db)
    monkeypatch.setattr("bll.auth.service.can_admin", lambda cfg=None: False)
    page, panel = _page("brands")                         # 没有「维护价格」：落到约定价
    assert page._prices.current_tab() == "books"          # noqa: SLF001
    _pick_book(panel, ids["std"])
    grey = (panel._edit_book_btn, panel._item_edit_btn, panel._item_del_btn,     # noqa: SLF001
            panel._rule_edit_btn, panel._rule_del_btn)                           # noqa: SLF001
    assert not any(b.isEnabled() for b in grey)
    assert all(not b.toolTip() for b in grey), "灰着不说为什么（铁律 12）"
    others = [b for b in panel.findChildren(QPushButton) if b not in grey]
    assert {b.text() for b in others} == {"从合同建表", "从料单建表", "新建空表", "新增…", "试算"}
    assert all(b.isEnabled() for b in others)
    said = _said(panel)
    dlg = panel.add_row(ITEMS)
    dlg._edits["config"].setText("12超白钢化")             # noqa: SLF001
    dlg._edits["unit_price"].setText("300")               # noqa: SLF001
    assert dlg.save() == "已添加一条单价。", "新增照旧：能看价的人都能加"
    panel._items_table.selectRow(0)                       # noqa: SLF001
    assert panel.edit_row(ITEMS) is None and said[-1] == books.NO_PRICE_EDIT
    panel._items_table.cellDoubleClicked.emit(0, 1)       # noqa: SLF001
    assert said[-1] == books.NO_PRICE_EDIT
    panel.delete_rows(ITEMS)
    assert said[-1] == books.NO_PRICE_EDIT and panel._items_table.rowCount() == 3   # noqa: SLF001
    assert panel.edit_book() is None and said[-1] == books.NO_PRICE_EDIT
    menu = QMenu()
    panel._menu_extra(ITEMS, menu, [panel._item_rows[0]])  # noqa: SLF001
    assert [a.isEnabled() for a in menu.actions() if a.text()] == [False, False]
    panel.new_book()
    assert said[-1] == "已新建一张通用价目表。" and panel._book_table.rowCount() == 4   # noqa: SLF001
    page.deleteLater()


def test_no_price_permission_shows_nothing_and_does_nothing(db, monkeypatch):
    _seed(db)
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: False)
    page, panel = _page()
    assert "没有查看价格的权限" in page._hint.text() or "未登录" in page._hint.text()   # noqa: SLF001
    assert panel._book_table.rowCount() == 0 and panel._items_table.rowCount() == 0   # noqa: SLF001
    assert panel._rules_table.rowCount() == 0 and panel._head.text() == ""           # noqa: SLF001
    assert panel.add_row(ITEMS) is None
    panel.new_book()
    panel.run_trial()
    conn = db_mod.connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM price_books").fetchone()[0] == 3
    finally:
        conn.close()
    page.deleteLater()


# ---------------------------------------------------------------- 建表

def test_seeding_from_an_order_picks_one_first_and_a_new_book_is_selected(db, monkeypatch):
    ids = _seed(db)
    calls = []
    monkeypatch.setattr("bll.pricing.engine.seed_book_from_contract",
                        lambda conn, oid: (calls.append(oid), (None, "这一单没有合同价档。"))[1])
    page, panel = _page()
    said = _said(panel)
    panel.seed_from_contract()                            # 测试里不弹挑单窗：什么都不做
    assert calls == []
    panel.seed_from_contract(1)
    assert calls == [1] and said[-1] == "这一单没有合同价档。"
    _pick_book(panel, ids["std"])
    panel.new_book()
    assert said[-1] == "已新建一张通用价目表。"
    assert _cells(panel._book_table)[0] == ("价目表 4", "其余客户", "空的")           # noqa: SLF001
    assert panel._book_id not in ids.values() and panel._head.text() == "价目表 4（其余客户，空的）"   # noqa: SLF001
    assert panel.add_row(ITEMS).windowTitle() == "新增单价", "新建的那一本选着，接着就能往里加"
    page.deleteLater()


# ---------------------------------------------------------------- 搜索

def test_search_filters_all_three_tables_and_rows_stay_in_step(db):
    ids = _seed(db)
    page, panel = _page()
    box = page._prices._search                            # noqa: SLF001
    assert box.objectName() == "priceSearch" and box.placeholderText() == "搜索" and box.isClearButtonEnabled()
    box.setText("夹胶")
    # 左边只留里面有条目对得上的那一本；右边只摆对得上的那一条——行缓存与表格行一一对应
    assert [r[0] for r in _cells(panel._book_table)] == ["标准价目表"]                # noqa: SLF001
    assert panel._book_id == ids["std"]                   # noqa: SLF001
    assert [r[0] for r in _cells(panel._items_table)] == [str(ids["i2"])]            # noqa: SLF001
    assert [r["id"] for r in panel._item_rows] == [ids["i2"]] and panel._rules_table.rowCount() == 0   # noqa: SLF001
    # 筛着的时候双击第 0 行：改的是眼前那一条，不是没筛时的第 0 行
    panel._items_table.cellDoubleClicked.emit(0, 1)       # noqa: SLF001
    dlg = panel._last_dialog                              # noqa: SLF001
    assert dlg._edits["config"].text() == "8厚夹胶"        # noqa: SLF001
    dlg._edits["unit_price"].setText("333")               # noqa: SLF001
    assert dlg.save() == "已修改这一条单价。"
    conn = db_mod.connect()
    try:
        got = dict(conn.execute("SELECT id, unit_price FROM price_items WHERE price_book_id = ?", (ids["std"],)).fetchall())
    finally:
        conn.close()
    assert got == {ids["i1"]: 210, ids["i2"]: 333} and box.text() == "夹胶", "改的那一条还搜得到：搜索词不动"
    # 空格隔开的几个词都要有；搜名字与给谁用
    box.setText("冠鲁")
    assert [r[0] for r in _cells(panel._book_table)] == ["冠鲁·合同"]                # noqa: SLF001
    box.setText("8 钢化")
    assert sorted(r[0] for r in _cells(panel._book_table)) == ["冠鲁·合同", "标准价目表"]   # noqa: SLF001
    box.setText("没有的东西")
    assert panel._book_table.rowCount() == 0 and panel._items_table.rowCount() == 0   # noqa: SLF001
    assert panel._head.text() == ""                       # noqa: SLF001
    box.clear()
    assert panel._book_table.rowCount() == 3              # noqa: SLF001
    page.deleteLater()


def test_a_new_row_that_the_search_hides_clears_the_search_box(db):
    ids = _seed(db)
    page, panel = _page()
    box = page._prices._search                            # noqa: SLF001
    _pick_book(panel, ids["std"])
    box.setText("夹胶")
    dlg = panel.add_row(ITEMS)
    dlg._edits["config"].setText("12超白钢化")             # noqa: SLF001
    dlg._edits["unit_price"].setText("300")               # noqa: SLF001
    assert dlg.save() == "已添加一条单价。"
    assert box.text() == "", "新增的那一条被搜索词筛掉了：清空搜索框"
    assert panel._items_table.rowCount() == 3             # noqa: SLF001
    picked = {i.row() for i in panel._items_table.selectionModel().selectedRows()}   # noqa: SLF001
    assert [panel._item_rows[r]["cells"][1] for r in picked] == ["12超白钢化"]         # noqa: SLF001
    # 搜得到的新增不清
    box.setText("钢化")
    dlg = panel.add_row(ITEMS)
    dlg._edits["config"].setText("15超白钢化")             # noqa: SLF001
    dlg._edits["unit_price"].setText("400")               # noqa: SLF001
    assert dlg.save() == "已添加一条单价。" and box.text() == "钢化"
    page.deleteLater()


def test_one_search_box_serves_the_page_in_front_and_clears_on_tab_change(db):
    from bll.pricing import brand_table as bt
    from bll.pricing import engine

    ids = _seed(db)
    conn = db_mod.connect()
    try:
        engine.seed_cost_model_book(conn, {"version": "2026", "cells": [
            {"charge": "insulate", "spacer_mm": 12, "length_max_m": 6, "amount": 40, "unit": "per_m2"},
            {"charge": "insulate", "spacer_mm": 16, "length_max_m": 6, "amount": 47, "unit": "per_m2"},
            {"charge": "temper", "thickness_mm": 8, "length_max_m": 6, "amount": 12, "unit": "per_m2"}]})
        rid, _ = bt.add_category(conn, "raw_glass", "19超白", glass="超白", thickness_min=19, thickness_max=19)
        cat = next(r["cat"] for r in bt.rows(conn) if r["rule_id"] == rid)
        bt.add_brand(conn, cat, "金晶", 1700)
        bt.add_brand(conn, cat, "其他", 1600, members=["奥华", "咸宁"])
    finally:
        conn.close()
    page, panel = _page()
    prices = page._prices                                 # noqa: SLF001
    box = prices._search                                  # noqa: SLF001
    box.setText("夹胶")
    assert panel._book_table.rowCount() == 1              # noqa: SLF001

    # 换到加工费：框清空、约定价摆回全部；这个框筛的是加工费
    prices.show_tab("fees")
    assert box.text() == "" and not box.isHidden() and panel._book_table.rowCount() == 3   # noqa: SLF001
    fees = prices.fees
    total = fees._rules_table.rowCount()                  # noqa: SLF001
    assert total == 3
    box.setText("16A")
    assert fees._rules_table.rowCount() == 1 and "16A" in fees._rules_table.item(0, 1).text()   # noqa: SLF001
    said: list[str] = []
    fees.said.connect(said.append)
    name = fees._rules_table.item(0, 1).text()            # noqa: SLF001
    rule_id = int(fees._rule_rows[0]["id"])               # noqa: SLF001
    fees._rules_table.item(0, books.COST_AMOUNT_COL).setText("49")   # noqa: SLF001 - 筛着的时候双击改金额
    assert said[-1] == f"已把「{name}」从 47 改成 49。"
    conn = db_mod.connect()
    try:
        assert conn.execute("SELECT amount FROM price_rules WHERE id = ?", (rule_id,)).fetchone()[0] == 49
    finally:
        conn.close()
    assert box.text() == "16A" and fees._rules_table.rowCount() == 1, "改完那一行还在（不搜金额）"   # noqa: SLF001

    # 换到流动价格：搜到「其他」里的成员，筛着的时候双击改价改对那一行
    prices.show_tab("brands")
    assert box.text() == "" and fees._rules_table.rowCount() == total   # noqa: SLF001
    brands = prices.brands
    box.setText("奥华")
    rows = brands.rows()
    assert [(r["kind"], r["brand"]) for r in rows] == [("brand", "其他"), ("member", "奥华")]
    assert brands._table.rowCount() == 2 and brands._table.item(0, 1).text() == "19超白"   # noqa: SLF001
    box.setText("金晶")
    assert [(r["kind"], r["brand"]) for r in brands.rows()] == [("brand", "金晶")]
    said_b: list[str] = []
    brands.said.connect(said_b.append)
    brands._table.item(0, 3).setText("1750")              # noqa: SLF001
    assert said_b[-1] == "已把「19超白 金晶」从 1700 改成 1750。"
    assert [(r["kind"], r["brand"]) for r in brands.rows()] == [("brand", "金晶")], "改完那一行还在（不搜价）"

    # 本厂参数那一页没有条目：框藏起来、清空
    prices.show_tab("params")
    assert box.isHidden() and box.text() == ""
    prices.show_tab("books")
    assert not box.isHidden() and panel._book_id is not None and ids["std"] in [r["id"] for r in panel._book_rows]   # noqa: SLF001
    page.deleteLater()


# ---------------------------------------------------------------- 试算

def test_trial_lists_the_lines_and_selects_what_matched(db):
    ids = _seed(db)
    page, panel = _page()
    _pick_book(panel, ids["std"])
    said = _said(panel)
    assert panel._trial_edit.placeholderText() == "规格"   # noqa: SLF001
    panel._trial_edit.setText("8超白钢化 1000×2000 2片 打孔2")   # noqa: SLF001
    panel._trial_edit.returnPressed.emit()                # noqa: SLF001 - 回车 = 点「试算」
    lines = [panel._trial_list.item(i).text() for i in range(panel._trial_list.count())]   # noqa: SLF001
    assert lines[:2] == ["8超白钢化 1000×2000 2 片：计费面积 4 ㎡", f"单价照编号 {ids['i1']}：8超白钢化：210 元/㎡"]
    assert any("打孔费" in line for line in lines) and any("运费" in line for line in lines)
    assert said[-1] == "合计 1,060.00 元。"
    picked_items = {panel._item_rows[i.row()]["id"] for i in panel._items_table.selectionModel().selectedRows()}   # noqa: SLF001
    picked_rules = {panel._rule_rows[i.row()]["id"] for i in panel._rules_table.selectionModel().selectedRows()}   # noqa: SLF001
    assert picked_items == {ids["i1"]} and picked_rules == {ids["r1"], ids["r2"]}
    # 换一本：上一本的试算结果不留着
    _pick_book(panel, ids["own"])
    assert panel._trial_list.count() == 0                 # noqa: SLF001
    panel._trial_edit.setText("")                         # noqa: SLF001
    panel.run_trial()
    assert said[-1] == "没给规格。"
    page.deleteLater()


# ---------------------------------------------------------------- 宽窄

class _Host:
    _exec_dialogs = False

    @staticmethod
    def dialog_parent():
        return None


def _settle(n: int = 4) -> None:
    for _ in range(n):
        _app.processEvents()


def test_it_stacks_when_narrow_and_goes_side_by_side_when_wide(db):
    from bll.widgets.theme import T
    from ui.styles.loader import load_app_stylesheet

    _seed(db)
    panel = AgreedPricesPanel(_Host())
    panel.setStyleSheet(load_app_stylesheet())
    panel.refresh()
    try:
        panel.resize(600, 700)
        panel.show()
        _settle()
        assert panel.minimumSizeHint().width() <= 600
        assert panel._split.direction() == QBoxLayout.Direction.TopToBottom     # noqa: SLF001
        assert panel._left.geometry().bottom() <= panel._right.geometry().top()   # noqa: SLF001 - 价目表在上
        panel.resize(1100, 700)
        _settle()
        assert panel._split.direction() == QBoxLayout.Direction.LeftToRight     # noqa: SLF001
        assert panel._left.geometry().right() <= panel._right.geometry().left()   # noqa: SLF001 - 左右并排
        assert T.px(LEFT_MIN_W) <= panel._left.width() <= T.px(LEFT_MAX_W)       # noqa: SLF001
        # 三列一眼看全：不出横向滚动条，「现在」那一列整列在表里
        for table in (panel._book_table, panel._items_table, panel._rules_table):   # noqa: SLF001
            last = table.columnCount() - 1
            assert table.columnViewportPosition(last) + table.columnWidth(last) <= table.viewport().width() + 1
            assert not table.horizontalScrollBar().isVisible()
        panel.resize(600, 700)
        _settle()
        assert panel._split.direction() == QBoxLayout.Direction.TopToBottom     # noqa: SLF001
        assert panel._left.width() > T.px(LEFT_MAX_W), "摞着的时候价目表那一块不封宽"   # noqa: SLF001
        # 摞着也不许把表压到三行以下、和下面的键叠在一起（竖向记成 Ignored 时离屏截图实见）
        seeds = [b for b in panel._left.findChildren(QPushButton)]              # noqa: SLF001
        table_bottom = panel._book_table.geometry().bottom()                    # noqa: SLF001
        assert seeds and all(b.geometry().top() > table_bottom for b in seeds)
        rows_shown = panel._book_table.viewport().height() // max(1, panel._book_table.rowHeight(0))   # noqa: SLF001
        assert rows_shown >= 3
    finally:
        panel.hide()
        panel.deleteLater()


def test_every_price_tab_fits_the_work_area_minimum_with_the_real_stylesheet(db, monkeypatch):
    """页签条右边多了一个搜索框：套上真样式表，四个页签各自最窄都塞得进工作区下限 600，键不被挤窄。"""
    from activity.main_window import _WORK_MIN_W
    from ui.styles.loader import load_app_stylesheet

    _seed(db)
    from activity.pricing_activity import PricingActivity

    page = PricingActivity()
    page._exec_dialogs = False                           # noqa: SLF001
    page.setStyleSheet(load_app_stylesheet())
    page.resize(_WORK_MIN_W, 760)
    page.show()
    try:
        wide = {}
        for key, _name in qt.PRICE_TABS:
            page.apply_params({"focus": "prices", "tab": key})
            _settle(6)
            wide[key] = page.minimumSizeHint().width()
            squeezed = [b.text() for b in page._prices.findChildren(QPushButton)          # noqa: SLF001
                        if type(b) is QPushButton and b.isVisibleTo(page) and b.width() < b.sizeHint().width() - 2]
            assert not squeezed, f"{key}：这几颗键被挤窄了 {squeezed}"
        assert all(w <= _WORK_MIN_W for w in wide.values()), wide
    finally:
        page.hide()
        page.deleteLater()
