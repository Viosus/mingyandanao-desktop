"""设置页「价目表」那一组（离屏）：价目表与加价规则 2026-10-22 从报价页搬来（`activity/price_books_panel.py`）。

锁的事（与原先报价页上那两段同一套判据，搬家没改）：
- 添加基价要配置或配置正则、单价大于 0；添加规则要名字、金额大于 0，计价方式显示中文；
- 新建空表落在「基价」上；从合同 / 料单建表在设置页里先挑一单（测试里直接给编号）；
- 没看价权限时一行都不摆、说那一句没权限；成本模型那本只给管理员看；
- 设置页 `focus=prices` 带 `tab=rules` 落到加价规则；这一组不把设置页撑过工作区下限 600；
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


def _settings():
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    page._exec_dialogs = False                           # noqa: SLF001
    return page


def test_settings_has_a_price_group_and_stays_narrow(db):
    _seed(db)
    page = _settings()
    assert "prices" in page._nav_buttons and page._nav_buttons["prices"].text() == "价目表"   # noqa: SLF001
    said = page.apply_params({"focus": "prices", "tab": "rules"})
    assert said == "已打开设置页的「价目表」。"
    panel = page._prices                                  # noqa: SLF001
    assert panel._stack.currentWidget() is panel._pages["rules"]   # noqa: SLF001
    assert panel._rules_table.rowCount() == 1             # noqa: SLF001
    assert page.minimumSizeHint().width() <= 600


def test_add_price_item_requires_config_and_price(db):
    _seed(db)
    page = _settings()
    page.apply_params({"focus": "prices"})
    panel = page._prices                                  # noqa: SLF001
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
    page = _settings()
    page.apply_params({"focus": "prices", "tab": "rules"})
    panel = page._prices                                  # noqa: SLF001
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
    page = _settings()
    page.apply_params({"focus": "prices", "tab": "rules"})
    panel = page._prices                                  # noqa: SLF001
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
    page = _settings()
    page.apply_params({"focus": "prices"})
    panel = page._prices                                  # noqa: SLF001
    panel._seed_from_contract()                           # noqa: SLF001 - 测试里不弹挑单窗：什么都不做
    assert calls == []
    panel._seed_from_contract(1)                          # noqa: SLF001
    assert calls == [1] and page._hint.text() == "这一单没有合同价档。"   # noqa: SLF001


def test_no_price_permission_shows_nothing(db, monkeypatch):
    _seed(db)
    monkeypatch.setattr(panel_mod, "can_see_price", lambda: False)
    page = _settings()
    page.apply_params({"focus": "prices"})
    panel = page._prices                                  # noqa: SLF001
    assert "没有查看价格的权限" in page._hint.text() or "未登录" in page._hint.text()   # noqa: SLF001
    assert panel._items_table.rowCount() == 0 and panel._rules_table.rowCount() == 0   # noqa: SLF001
    assert panel._book_box.count() == 0                   # noqa: SLF001


def test_cost_book_is_hidden_from_non_admins(db, monkeypatch):
    from bll.pricing.cost_model import COST_BOOK_NAME

    _seed(db)
    conn = db_mod.connect(db)
    conn.execute("INSERT INTO price_books(name, enabled) VALUES(?, 1)", (COST_BOOK_NAME,))
    conn.commit()
    conn.close()
    monkeypatch.setattr("bll.auth.service.can_admin", lambda cfg=None: False)
    page = _settings()
    page.apply_params({"focus": "prices"})
    box = page._prices._book_box                          # noqa: SLF001
    names = [box.itemText(i) for i in range(box.count())]
    assert names and not any(COST_BOOK_NAME in n for n in names), names


def test_captions_are_names_only(db):
    from PySide6.QtWidgets import QDoubleSpinBox, QLineEdit

    page = _settings()
    for edit in page._prices.findChildren(QLineEdit):     # noqa: SLF001
        ph = edit.placeholderText()
        assert "（" not in ph and "如" not in ph and len(ph) <= 8, ph
    for box in page._prices.findChildren(QDoubleSpinBox):  # noqa: SLF001
        assert box.toolTip() and box.toolTip() == box.accessibleName(), box.toolTip()
