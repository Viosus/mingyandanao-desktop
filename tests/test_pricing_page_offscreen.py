"""报价页（离屏）。2026-10-21 起「报价」那一段是三栏工作台（`activity/quote_workbench.py`）。

锁的事：
- 算不出的行**金额写「算不出」、合计不给**，绝不用 0 或「参考价」顶替（铁律 3）；
- 计算明细每一块钱点开到底：单价、计费面积、小计都在树上，公式由程序写；
- 改一格当场重算，改过的标原值，存版是新的一版（老的 `quotes` 表照写，出单读它）；
- 看法跟账号等级走：basic / pro 只到销售版，管理员才有内部核算；
- 条目没全部确认转不了订单；
- 没看价权限时不藏入口，进来如实说没权限，一个数都不摆；
- 回程：资源页出单没价转过来，「报价完成，回去出X」照旧起头。
"""

from __future__ import annotations

import json
import os
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.quote import service  # noqa: E402
from bll.store import db as db_mod  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def db(monkeypatch, tmp_path):
    path = str(tmp_path / "pricing_ui.db")
    db_mod.connect(path).close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    monkeypatch.setattr(service, "current_role", lambda: "pro")
    return path


def _seed(db_path, *, with_price=True, bad_line=False):
    conn = db_mod.connect(db_path)
    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('HT001','山东冠鲁')")
    conn.execute("INSERT INTO material_lists(order_id, project_name) VALUES(1,'歇甲庄')")
    conn.execute(
        "INSERT INTO material_lines(material_list_id, glass_no, product_config,"
        " width_mm, height_mm, qty, remark) VALUES(1,'1-1','6厚钢化',1000,2000,2,'')")
    if bad_line:
        conn.execute(
            "INSERT INTO material_lines(material_list_id, glass_no, product_config,"
            " width_mm, height_mm, qty, remark)"
            " VALUES(1,'1-2','价目表里没有的配置',1000,1000,1,'')")
    if with_price:
        conn.execute("INSERT INTO price_books(name, enabled) VALUES('标准价目表', 1)")
        conn.execute(
            "INSERT INTO price_items(price_book_id, product_config, unit_price)"
            " VALUES(1, '6厚钢化', 128)")
        conn.execute(
            "INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json,"
            " enabled, seq) VALUES(1, '异形加价', 'percent_of_base', 15, ?, 1, 0)",
            (json.dumps({"remark_contains": ["异形"]}, ensure_ascii=False),))
    conn.commit()
    conn.close()


def _page(monkeypatch=None):
    from activity.pricing_activity import PricingActivity

    page = PricingActivity()
    page._exec_dialogs = False                           # noqa: SLF001
    return page


def _open_order(page, oid=1, **extra):
    return page.apply_params({"order_id": oid, "focus": "quote", **extra})


def _tree_nodes(wb) -> dict:
    """树上现在摆着的节点：key → 节点 dict（看的是界面拿到的那一份，不是账本）。"""
    return {str(n.get("key")): n for n in wb._tree._nodes.values()}   # noqa: SLF001


# ---------------------------------------------------------------- 报价

def test_an_order_opens_as_a_quote_with_the_total_in_the_corner(db):
    _seed(db)
    page = _page()
    said = _open_order(page)
    wb = page._workbench                                   # noqa: SLF001
    assert said == "已打开报价页的「报价」。"
    assert wb._total.text() == "512.00 元"                 # noqa: SLF001
    assert wb._confirm_count.text() == "0/1 已确认"        # noqa: SLF001
    assert wb._item_list.count() == 1                      # noqa: SLF001
    assert "1-1" in wb._item_list.item(0).text() and "512.00" in wb._item_list.item(0).text()   # noqa: SLF001
    assert wb._rows.rowCount() == 1                        # noqa: SLF001
    assert wb.doc.id is None and not wb.is_saved(), "建出来先不存"


def test_every_yuan_opens_down_to_the_unit_price(db):
    """「记录定价细节」的落点：树上看得到计费面积 × 单价 = 基价，单价写着来自价目表哪一行。"""
    _seed(db)
    page = _page()
    _open_order(page)
    wb = page._workbench                                   # noqa: SLF001
    nodes = _tree_nodes(wb)
    item = wb.doc.items[0].key
    base = nodes[f"item:{item}:base"]
    assert base["text"] == "512.00" and "128" in base["shown"] and "㎡" in base["shown"]
    wb._tree.expandAll()                                   # noqa: SLF001
    nodes = _tree_nodes(wb)
    unit = nodes[f"item:{item}:unit_price"]
    assert unit["text"] == "128.00" and "标准价目表" in unit["source"] and unit["editable"]
    assert "None" not in json.dumps(nodes, ensure_ascii=False)


def test_unpriceable_line_says_why_and_gives_no_total(db):
    """**算不出的行不许写 0**：那一行写「算不出」，合计整个不给。"""
    _seed(db, bad_line=True)
    page = _page()
    _open_order(page)
    wb = page._workbench                                   # noqa: SLF001
    assert wb._total.text() == "算不出"                     # noqa: SLF001
    rows = [wb._item_list.item(i).text() for i in range(wb._item_list.count())]   # noqa: SLF001
    assert any("算不出" in r for r in rows), rows
    assert "1 行算不出价" in wb._warnings.text()            # noqa: SLF001
    total = _tree_nodes(wb)["total"]
    assert total["value"] is None and total["text"] == "" and "算不出" in total["missing"]


def test_no_price_book_says_so_not_zero(db):
    _seed(db, with_price=False)
    page = _page()
    _open_order(page)
    wb = page._workbench                                   # noqa: SLF001
    assert wb._total.text() == "算不出"                     # noqa: SLF001
    item = _tree_nodes(wb)[wb.doc.ledger_key if hasattr(wb.doc, "ledger_key") else f"item:{wb.doc.items[0].key}"]
    assert item["value"] is None and "价目表" in item["missing"]


def test_editing_a_cell_recomputes_and_keeps_the_original(db):
    _seed(db)
    page = _page()
    _open_order(page)
    wb = page._workbench                                   # noqa: SLF001
    key = f"item:{wb.doc.items[0].key}:unit_price"
    wb._tree.value_edited.emit(key, "150")                 # noqa: SLF001
    assert wb._total.text() == "600.00 元"                 # noqa: SLF001
    node = _tree_nodes(wb)[key] if key in _tree_nodes(wb) else None
    wb._tree.expandAll()                                   # noqa: SLF001
    node = _tree_nodes(wb)[key]
    assert node["overridden"] and node["default"] == "128"
    assert "150" in page._hint.text()                       # noqa: SLF001
    wb._tree.value_reset.emit(key)                          # noqa: SLF001
    assert wb._total.text() == "512.00 元" and page._hint.text() == "已恢复原值。"   # noqa: SLF001


def test_a_bad_edit_is_refused_and_said(db):
    _seed(db)
    page = _page()
    _open_order(page)
    wb = page._workbench                                   # noqa: SLF001
    wb._tree.value_edited.emit(f"item:{wb.doc.items[0].key}:unit_price", "一百")   # noqa: SLF001
    assert "不是数" in page._hint.text() and wb._total.text() == "512.00 元"        # noqa: SLF001
    assert wb.doc.overrides == {}


def test_saving_makes_a_new_version_and_writes_the_old_quotes_table(db):
    _seed(db)
    page = _page()
    _open_order(page)
    wb = page._workbench                                   # noqa: SLF001
    assert wb.save() == "已存为第 1 版。" and wb.is_saved()
    wb._tree.value_edited.emit(f"item:{wb.doc.items[0].key}:unit_price", "130")   # noqa: SLF001
    assert not wb.is_saved()
    assert wb.save() == "已存为第 2 版。"
    assert page._hint.text() == "已存为第 2 版。"           # noqa: SLF001
    conn = db_mod.connect(db)
    versions = [r[0] for r in conn.execute("SELECT version FROM quote_versions ORDER BY version")]
    legacy = [r[0] for r in conn.execute("SELECT version FROM quotes ORDER BY version")]
    conn.close()
    assert versions == [1, 2] and legacy == [1, 2]
    labels = [wb._version_box.itemText(i) for i in range(wb._version_box.count())]   # noqa: SLF001
    assert labels[0] == "当前" and any(t.startswith("第 1 版") and "512.00" in t for t in labels), labels


def test_looking_at_an_old_version_is_read_only(db):
    _seed(db)
    page = _page()
    _open_order(page)
    wb = page._workbench                                   # noqa: SLF001
    wb.save()
    wb._tree.value_edited.emit(f"item:{wb.doc.items[0].key}:unit_price", "130")   # noqa: SLF001
    wb.save()
    old = next(i for i in range(wb._version_box.count()) if wb._version_box.itemText(i).startswith("第 1 版"))  # noqa: SLF001
    wb._version_box.setCurrentIndex(old)                    # noqa: SLF001
    assert wb._total.text() == "512.00 元"                  # noqa: SLF001
    assert not wb._save_btn.isEnabled()                     # noqa: SLF001
    assert not any(n.get("editable") for n in _tree_nodes(wb).values())
    wb._version_box.setCurrentIndex(0)                      # noqa: SLF001
    assert wb._total.text() == "520.00 元" and wb._save_btn.isEnabled()   # noqa: SLF001


def test_reopening_the_order_opens_the_saved_quote_with_its_edits(db):
    _seed(db)
    page = _page()
    _open_order(page)
    wb = page._workbench                                   # noqa: SLF001
    wb.save()
    wb._tree.value_edited.emit(f"item:{wb.doc.items[0].key}:unit_price", "140")   # noqa: SLF001
    page2 = _page()
    _open_order(page2)
    wb2 = page2._workbench                                 # noqa: SLF001
    assert wb2.doc.id == wb.doc.id and wb2._total.text() == "560.00 元", "改的那一格跟着报价单走"   # noqa: SLF001


def test_views_follow_the_account_level(db, monkeypatch):
    _seed(db)
    page = _page()
    _open_order(page)
    wb = page._workbench                                   # noqa: SLF001
    visible = [k for k, b in wb._views.buttons.items() if not b.isHidden()]   # noqa: SLF001
    assert visible == ["customer", "sales"], "销售看不到内部核算"
    wb._views.picked.emit("customer")                       # noqa: SLF001
    nodes = _tree_nodes(wb)
    assert nodes and not any("formula" in n or "source" in n for n in nodes.values()), "客户版没有公式与来源"
    monkeypatch.setattr(service, "current_role", lambda: "admin")
    page.refresh()
    visible = [k for k, b in wb._views.buttons.items() if not b.isHidden()]   # noqa: SLF001
    assert visible == ["customer", "sales", "internal"]


def test_to_order_needs_every_item_confirmed(db):
    page = _page()
    page.refresh()
    wb = page._workbench                                   # noqa: SLF001
    conn = db_mod.connect(db)
    conn.execute("INSERT INTO price_books(name, enabled) VALUES('通用', 1)")
    conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price) VALUES(1, '6钢', 100)")
    conn.commit()
    conn.close()
    said = wb.new_from_text("6钢 1000×1000 2片\n6钢 500×1000 1片", customer="示例客户", title="示例")
    assert said.startswith("读出 2 行")
    assert wb._total.text() == "250.00 元"                  # noqa: SLF001
    assert wb._source_text.toPlainText().startswith("6钢 1000×1000")   # noqa: SLF001
    wb._to_order()                                          # noqa: SLF001
    assert "没确认" in page._hint.text()                    # noqa: SLF001
    for i in range(wb._item_list.count()):                  # noqa: SLF001
        wb._item_list.item(i).setCheckState(Qt.CheckState.Checked)   # noqa: SLF001
    assert wb._confirm_count.text() == "2/2 已确认"         # noqa: SLF001
    wb.save()
    wb._to_order()                                          # noqa: SLF001
    assert "2 行料单" in page._hint.text(), page._hint.text()   # noqa: SLF001
    assert wb.doc.order_id is not None


def test_confirm_all_and_the_count(db):
    _seed(db, bad_line=True)
    page = _page()
    _open_order(page)
    wb = page._workbench                                   # noqa: SLF001
    wb._confirm_all()                                       # noqa: SLF001
    assert wb._confirm_count.text() == "2/2 已确认"         # noqa: SLF001
    assert all(wb._item_list.item(i).checkState() == Qt.CheckState.Checked     # noqa: SLF001
               for i in range(wb._item_list.count()))        # noqa: SLF001


def test_discount_and_whole_items_change_the_total(db):
    _seed(db)
    page = _page()
    _open_order(page)
    wb = page._workbench                                   # noqa: SLF001
    assert wb.set_whole_item("铁架", "400") == "整单项「铁架」已记上。"
    assert wb._total.text() == "912.00 元"                  # noqa: SLF001
    wb._set_discount()                                      # noqa: SLF001
    wb._tree.value_edited.emit("discount", "12")            # noqa: SLF001
    assert wb._total.text() == "900.00 元"                  # noqa: SLF001


def test_the_doc_list_says_version_total_and_confirmations(db):
    _seed(db)
    page = _page()
    _open_order(page)
    wb = page._workbench                                   # noqa: SLF001
    wb.save()
    wb.show_listing()
    rows = [wb._doc_list.item(i).text() for i in range(wb._doc_list.count())]   # noqa: SLF001
    assert len(rows) == 1 and "第 1 版" in rows[0] and "512.00" in rows[0] and "0/1 已确认" in rows[0], rows


def test_empty_db_says_nothing_and_points_nowhere(db):
    """库里什么都没有：报价单一览是空的，页面底下不挂话、提示条收着（铁律 12）。"""
    page = _page()
    said = page.on_enter({"focus": "quote"})
    assert said == "已打开报价页的「报价」。"
    assert page._bar.isHidden()                                       # noqa: SLF001
    assert page._hint.text() == ""                                    # noqa: SLF001
    assert page._workbench._doc_list.count() == 0                     # noqa: SLF001


def test_return_to_orders_export_flow(db):
    """资源页出单没价转过来：提示条给「报价完成，回去出订单」；算不出的行补齐前不放行；
    放行时没存的先存一版再跳回资源页（focus=export）。2026-09-05 第 2 条。"""
    _seed(db, bad_line=True)
    page = _page()
    said = _open_order(page, return_to="orders_export")
    assert "回去出订单" in said
    assert page._bar._alt_signal == "finish_return"           # noqa: SLF001
    assert page._bar._alt.text() == "报价完成，回去出订单"       # noqa: SLF001
    bar_text = page._bar._text.text()                         # noqa: SLF001
    assert "1 行算不出价" in bar_text
    assert "转过来" not in bar_text and "点右边" not in bar_text, bar_text
    jumps: list[tuple] = []
    page.navigate.connect(lambda p, q: jumps.append((p, q)))
    said = page.finish_and_return()
    assert "1 行算不出价" in said and jumps == []

    conn = db_mod.connect(db)
    conn.execute("DELETE FROM material_lines WHERE glass_no = '1-2'")
    conn.commit()
    conn.close()
    page.apply_params({"order_id": 1, "return_to": "orders_export"})
    assert page._bar._alt_signal == "finish_return"           # noqa: SLF001
    assert page._bar._text.text() == ""                       # noqa: SLF001 - 键上的字就是说明
    said = page.finish_and_return()
    assert "回资源页" in said and jumps == [("orders", {"order_no": "HT001", "focus": "export",
                                                        "doc": "order"})]
    conn = db_mod.connect(db)
    assert conn.execute("SELECT COUNT(*) FROM quotes").fetchone()[0] == 1   # 自动存了一版
    conn.close()
    assert page._bar.isHidden() or page._bar._alt_signal != "finish_return"   # noqa: SLF001


def test_return_remembers_whether_it_was_the_order_or_the_contract(db):
    """从「导出合同」转过来的，提示与跳回都得说「合同」（2026-09-14 起这是两种单据）。"""
    _seed(db)
    page = _page()
    said = _open_order(page, return_to="orders_export", doc="contract")
    assert "回去出合同" in said and "回去出订单" not in said
    jumps: list[tuple] = []
    page.navigate.connect(lambda p, q: jumps.append((p, q)))
    said = page.finish_and_return()
    assert "的合同" in said
    assert jumps == [("orders", {"order_no": "HT001", "focus": "export", "doc": "contract"})]


# ---------------------------------------------------------------- 维护

def test_add_price_item_requires_config_and_price(db):
    _seed(db)
    page = _page()
    page.refresh()
    page.show_section("items")

    page._i_config.setText("")                         # noqa: SLF001
    page._i_pattern.setText("")                        # noqa: SLF001
    page._i_price.setValue(100)                        # noqa: SLF001
    page._add_item()                                   # noqa: SLF001
    assert "至少填一个" in page._hint.text()            # noqa: SLF001

    page._i_config.setText("8厚钢化")                   # noqa: SLF001
    page._i_price.setValue(0)                          # noqa: SLF001
    page._add_item()                                   # noqa: SLF001
    assert "大于 0" in page._hint.text()                # noqa: SLF001

    page._i_config.setText("8厚钢化")                   # noqa: SLF001
    page._i_price.setValue(150)                        # noqa: SLF001
    page._add_item()                                   # noqa: SLF001
    assert "已添加" in page._hint.text()                # noqa: SLF001
    assert page._items_table.rowCount() == 2           # noqa: SLF001


def test_add_rule(db):
    _seed(db)
    page = _page()
    page.refresh()
    page.show_section("rules")
    assert page._rules_table.rowCount() == 1           # noqa: SLF001

    page._r_name.setText("打孔费")                      # noqa: SLF001
    idx = page._r_kind.findData("per_hole")            # noqa: SLF001
    page._r_kind.setCurrentIndex(idx)                  # noqa: SLF001
    page._r_amount.setValue(5)                         # noqa: SLF001
    page._r_trigger.setText("打孔")                     # noqa: SLF001
    page._add_rule()                                   # noqa: SLF001

    assert "打孔费" in page._hint.text()                # noqa: SLF001
    assert page._rules_table.rowCount() == 2           # noqa: SLF001
    kinds = [page._rules_table.item(r, 2).text()       # noqa: SLF001
             for r in range(2)]
    assert "按孔" in kinds                              # 计价方式显示中文


def test_new_book_lands_on_items_section(db):
    _seed(db, with_price=False)
    page = _page()
    page.refresh()
    page._new_book()                                   # noqa: SLF001
    assert page._stack.currentWidget() is page._sections["items"]   # noqa: SLF001
    assert page._tabs.current() == "items" and not page._seed_row.isHidden()   # noqa: SLF001
    assert "已新建" in page._hint.text()                # noqa: SLF001


def test_seed_buttons_only_show_beside_the_price_book(db):
    page = _page()
    page.show_section("quote")
    assert page._seed_row.isHidden()                   # noqa: SLF001
    page.show_section("rules")
    assert not page._seed_row.isHidden()               # noqa: SLF001


# ---------------------------------------------------------------- 权限

def test_no_price_permission_says_so_and_shows_nothing(db, monkeypatch):
    """没看价权限时**不藏入口**，进来告诉他没权限，且一个数字都不显示。"""
    _seed(db)
    page = _page()
    _open_order(page)
    monkeypatch.setattr(page, "_can_see_price", lambda: False)
    page.refresh()
    wb = page._workbench                                   # noqa: SLF001
    assert "没有查看价格的权限" in page._hint.text()     # noqa: SLF001
    assert wb.doc is None and wb._total.text() == "" and wb._item_list.count() == 0   # noqa: SLF001
    assert wb._doc_list.count() == 0 and wb._rows.rowCount() == 0                     # noqa: SLF001
    assert page._items_table.rowCount() == 0           # noqa: SLF001
    assert page._rules_table.rowCount() == 0           # noqa: SLF001


def test_cost_book_is_hidden_from_non_admins(db, monkeypatch):
    from bll.pricing.cost_model import COST_BOOK_NAME

    _seed(db)
    conn = db_mod.connect(db)
    conn.execute("INSERT INTO price_books(name, enabled) VALUES(?, 1)", (COST_BOOK_NAME,))
    conn.commit()
    conn.close()
    page = _page()
    monkeypatch.setattr(page, "_can_admin", lambda: False)
    page.refresh()
    names = [page._book_box.itemText(i) for i in range(page._book_box.count())]   # noqa: SLF001
    assert names and not any(COST_BOOK_NAME in n for n in names), names


def test_apply_params_locates_section(db):
    _seed(db)
    page = _page()
    said = page.apply_params({"focus": "items"})
    assert "价目表" in said
    assert page._stack.currentWidget() is page._sections["items"]   # noqa: SLF001


def test_captions_are_names_only(db):
    """铁律 12：标题只有名字；按钮、框没有悬停说明；占位只写字段名。"""
    from PySide6.QtWidgets import QDoubleSpinBox, QFrame, QLabel, QLineEdit, QPushButton

    page = _page()
    texts = [w.text() for w in page.findChildren(QLabel)]
    assert "基价" in texts and "加价" in texts and "批次详情" in texts and "报价单" in texts
    assert not any(w.toolTip() for w in page.findChildren(QFrame)), "说明又挪回 tooltip 了"
    for b in page.findChildren(QPushButton):
        if b.parent() is page._bar or not b.toolTip():   # noqa: SLF001
            continue
        # 只有图标的键：悬停就是它的名字本身（铁律 12），不接一句说明
        assert b.toolTip() in (b.accessibleName(), b.text()) and "：" not in b.toolTip(), b.toolTip()
    for edit in page.findChildren(QLineEdit):
        ph = edit.placeholderText()
        assert "（" not in ph and "如" not in ph and len(ph) <= 8, ph
    for box in page.findChildren(QDoubleSpinBox):
        assert box.toolTip() and box.toolTip() == box.accessibleName(), box.toolTip()


def test_outcomes_carry_no_next_step(db, monkeypatch):
    """结果只说成没成和原因，不接「先建一张 / 到资源页 / 请联系管理员」（铁律 12）。"""
    _seed(db, with_price=False)
    page = _page()
    page.refresh()
    page._book_id = None                               # noqa: SLF001
    page._add_item()                                   # noqa: SLF001
    assert page._hint.text() == "还没有价目表。"        # noqa: SLF001
    page._new_book()                                   # noqa: SLF001
    assert page._hint.text() == "已新建一张通用价目表。"   # noqa: SLF001

    monkeypatch.setattr(page, "_can_see_price", lambda: False)
    page.refresh()
    said = page._hint.text()                           # noqa: SLF001
    assert "联系管理员" not in said and "到设置页" not in said, said


def test_total_is_never_a_zero_stand_in(db):
    """一行都算不出时合计那一格写「算不出」，不写 0.00（铁律 3）。"""
    _seed(db, with_price=False)
    page = _page()
    _open_order(page)
    wb = page._workbench                                   # noqa: SLF001
    assert "0.00" not in wb._total.text() and wb.computed.ledger.total is None   # noqa: SLF001
    assert Decimal("0") not in [n.value for n in wb.computed.ledger.nodes.values() if n.key == "total"]


def test_an_order_quote_shows_the_material_list_file_as_the_original(db, tmp_path, monkeypatch):
    """挂着订单的报价单：料单登记的那份 PDF 取回来摆在「原件」那一格（取件走 file_fetch，云端为真）。"""
    from bll.store import blobs

    _seed(db)
    pdf = tmp_path / "料单.pdf"
    import pypdfium2 as pdfium
    from bll import pdfium_guard

    with pdfium_guard.held():
        doc = pdfium.PdfDocument.new()
        doc.new_page(200, 200)
        doc.save(str(pdf))
        doc.close()
    conn = db_mod.connect(db)
    fid = int(conn.execute("INSERT INTO files(sha256, src_path, order_id) VALUES('s', ?, 1)", (str(pdf),)).lastrowid)
    conn.execute("UPDATE material_lists SET file_id = ? WHERE id = 1", (fid,))
    conn.commit()
    conn.close()
    monkeypatch.setattr(blobs, "materialize", lambda conn, row, **k: (str(pdf), ""))
    page = _page()
    _open_order(page)
    wb = page._workbench                                   # noqa: SLF001
    assert not wb._center_tabs.buttons["source"].isHidden()   # noqa: SLF001
    assert wb._center.currentWidget() is wb._viewer        # noqa: SLF001
    wb.shutdown()


def test_an_order_with_only_an_excel_material_list_shows_the_rows(db):
    _seed(db)
    conn = db_mod.connect(db)
    fid = int(conn.execute("INSERT INTO files(sha256, src_path, order_id) VALUES('s', 'D:/x/料单.xls', 1)").lastrowid)
    conn.execute("UPDATE material_lists SET file_id = ? WHERE id = 1", (fid,))
    conn.commit()
    conn.close()
    page = _page()
    _open_order(page)
    wb = page._workbench                                   # noqa: SLF001
    assert wb._center_tabs.buttons["source"].isHidden()    # noqa: SLF001 - Excel 料单就是「明细」那一页
    assert wb._center.currentWidget() is wb._rows          # noqa: SLF001
