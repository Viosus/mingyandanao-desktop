"""报价页（离屏）。用户反馈第 12 条：「需要专门有一个界面可以记录定价细节」。

锁三条：
- 算不出的行**金额留空并写原因**，绝不用 0 或「参考价」顶替；
- 选中一行能看到逐步计算链（这就是「记录定价细节」的落点）；
- 没看价权限时不藏入口，进来如实说没权限（公司文案惯例）。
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

from bll.store import db as db_mod  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def db(monkeypatch, tmp_path):
    path = str(tmp_path / "pricing_ui.db")
    db_mod.connect(path).close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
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


def _page():
    from activity.pricing_activity import PricingActivity

    return PricingActivity()


# ---------------------------------------------------------------- 报价单

def test_quote_table_shows_computed_amounts(db):
    _seed(db)
    page = _page()
    page.refresh()

    assert page._quote_table.rowCount() == 1          # noqa: SLF001
    row_text = " ".join(
        page._quote_table.item(0, c).text()            # noqa: SLF001
        for c in range(page._quote_table.columnCount()))  # noqa: SLF001
    assert "1-1" in row_text and "128" in row_text and "512" in row_text
    assert "合计金额 512 元" in page._quote_summary.text()   # noqa: SLF001


def test_unpriceable_line_leaves_amount_blank_with_reason(db):
    """**算不出的行不许写 0**：金额栏放的是原因，合计整个不给。"""
    _seed(db, bad_line=True)
    page = _page()
    page.refresh()

    assert page._quote_table.rowCount() == 2          # noqa: SLF001
    amounts = [page._quote_table.item(r, 7).text()     # noqa: SLF001
               for r in range(2)]
    bad = [a for a in amounts if "没有" in a]
    assert bad, amounts
    assert "0" not in bad[0].replace("价目表", "")      # 没拿 0 顶替
    assert "合计暂不给出" in page._quote_summary.text()  # noqa: SLF001
    assert not page._bar.isHidden()                    # noqa: SLF001
    assert "1 行算不出价" in page._bar._text.text()      # noqa: SLF001


def test_selecting_a_line_shows_the_calculation_chain(db):
    """「记录定价细节」的落点：点一行看见每一分钱怎么来的。"""
    _seed(db)
    page = _page()
    page.refresh()
    page._quote_table.selectRow(0)                     # noqa: SLF001

    text = page._explain.text()                        # noqa: SLF001
    assert "计费面积" in text and "基价" in text and "小计" in text
    assert "128" in text and "512" in text
    assert "None" not in text                          # 中文人话，不漏 Python 记号


def test_empty_db_says_the_bare_fact_and_points_nowhere(db):
    """库里一张单都没有：只说事实（2026-09-28 铁律 12，空状态不带引导）。

    原先提示条上是「…先到资源页用「导入资料」把单据导进来」外加一颗只为指路的「去资源页导入」，
    两样都删了：提示条收着，页面底下那一行只写「库里没有订单。」；有了订单那句就不再挂着。"""
    page = _page()
    page.refresh()
    assert page._bar.isHidden()                                       # noqa: SLF001
    assert page._bar._target is None                                  # noqa: SLF001 - 没有指路的键
    assert page._hint.text() == "库里没有订单。"                        # noqa: SLF001
    assert "资源页" not in page._hint.text()                          # noqa: SLF001

    _seed(db)
    page.refresh()
    assert page._hint.text() != "库里没有订单。", "有了订单还挂着「库里没有订单」"   # noqa: SLF001


def test_no_price_book_says_so_not_zero(db):
    _seed(db, with_price=False)
    page = _page()
    page.refresh()
    amount = page._quote_table.item(0, 7).text()       # noqa: SLF001
    assert "价目表" in amount
    assert "合计暂不给出" in page._quote_summary.text()  # noqa: SLF001


def test_saving_makes_a_new_version(db):
    _seed(db)
    page = _page()
    page.refresh()
    page._save_quote()                                 # noqa: SLF001
    assert "第 1 版" in page._hint.text()               # noqa: SLF001
    page._recalc()                                     # noqa: SLF001
    page._save_quote()                                 # noqa: SLF001
    assert "第 2 版" in page._hint.text()               # noqa: SLF001

    conn = db_mod.connect(db)
    versions = [r["version"] for r in conn.execute(
        "SELECT version FROM quotes ORDER BY version")]
    conn.close()
    assert versions == [1, 2]


def test_return_to_orders_export_flow(db):
    """接单页「导出订单」没价转过来：提示条给「报价完成，回去出订单」；算不出的行补齐前不放行；
    放行时没存的先存一版再跳回接单页（focus=export）。2026-09-05 第 2 条。

    2026-09-28 铁律 12：那颗键留着（回程全靠它起头），它旁边那句「这一单是从资源页出订单时转过来的，
    报完价点右边…」删了——提示条上只剩这一刻的结果（有几行算不出价），没有结果就一个字都不写。"""
    _seed(db, bad_line=True)
    page = _page()
    said = page.apply_params({"order_id": 1, "focus": "quote", "return_to": "orders_export"})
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
    page.refresh()
    assert page._bar._alt_signal == "finish_return"           # noqa: SLF001 - 没算不出的行也保留回去的入口
    assert page._bar._text.text() == ""                       # noqa: SLF001 - 键上的字就是说明，旁边不另写
    said = page.finish_and_return()
    # `doc` 带着当初点的是「导出订单」还是「导出合同」——回错一种等于白跑一趟（2026-09-14）
    # 2026-09-24 改版：接单页改叫资源页（页面 key 仍是 orders）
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
    said = page.apply_params({"order_id": 1, "focus": "quote",
                              "return_to": "orders_export", "doc": "contract"})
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
    assert "已新建" in page._hint.text()                # noqa: SLF001


# ---------------------------------------------------------------- 权限

def test_no_price_permission_says_so_and_shows_nothing(db, monkeypatch):
    """没看价权限时**不藏入口**，进来告诉他没权限，且一个数字都不显示。"""
    _seed(db)
    page = _page()
    monkeypatch.setattr(page, "_can_see_price", lambda: False)
    page.refresh()

    assert "没有查看价格的权限" in page._hint.text()     # noqa: SLF001
    assert page._quote_table.rowCount() == 0           # noqa: SLF001
    assert page._items_table.rowCount() == 0           # noqa: SLF001
    assert page._rules_table.rowCount() == 0           # noqa: SLF001


def test_apply_params_locates_section(db):
    _seed(db)
    page = _page()
    said = page.apply_params({"focus": "items"})
    assert "价目表" in said
    assert page._stack.currentWidget() is page._sections["items"]   # noqa: SLF001


def test_section_captions_are_names_only_and_the_explain_line_starts_empty(db):
    """2026-09-25 P10：「基价：按配置、厚度、尺寸档定单价」只剩「基价」；「选中上面某一行看计算过程」
    那句开页不摆，选中一行才写结果（上一条用例盯着结果）。

    2026-09-28 铁律 12：挪进 tooltip 的那两句说明也删了；表下两段「填一个就行 / 触发词留空表示…」、
    四颗键的悬停、带「（如 …）」的占位一并删了。数字框旁边没有字段名，悬停就是名字本身。"""
    from PySide6.QtWidgets import QDoubleSpinBox, QFrame, QLabel, QLineEdit, QPushButton

    page = _page()
    assert page._explain.text() == ""                  # noqa: SLF001
    texts = [w.text() for w in page.findChildren(QLabel)]
    assert "基价" in texts and "加价" in texts and "计算过程" in texts
    assert not any(t.startswith("基价：") or t.startswith("加价：") or "看计算过程" in t
                   for t in texts), texts
    assert not any("填一个就行" in t or "触发词留空" in t for t in texts), texts
    assert not any(w.toolTip() for w in page.findChildren(QFrame)), "说明又挪回 tooltip 了"
    assert not any(b.toolTip() for b in page.findChildren(QPushButton)
                   if b.parent() is not page._bar), "按钮上又挂了悬停说明"   # noqa: SLF001
    for edit in page.findChildren(QLineEdit):
        ph = edit.placeholderText()
        assert "（" not in ph and "如" not in ph and len(ph) <= 8, ph
    for box in page.findChildren(QDoubleSpinBox):
        assert box.toolTip() and box.toolTip() == box.accessibleName(), box.toolTip()


def test_outcomes_carry_no_next_step(db, monkeypatch):
    """结果只说成没成和原因，不接「先建一张 / 到资源页 / 请联系管理员 / 选中那几行看」（铁律 12）。"""
    _seed(db, with_price=False)
    page = _page()
    page.refresh()
    bar = page._bar._text.text()                       # noqa: SLF001
    assert "还没有价目表" in bar and "先建" not in bar, bar
    assert page._bar._alt.isHidden(), "没价目表时那颗「新建价目表」删了（页头本来就有「新建空表」）"  # noqa: SLF001

    page._book_id = None                               # noqa: SLF001
    page._add_item()                                   # noqa: SLF001
    assert page._hint.text() == "还没有价目表。"        # noqa: SLF001
    page._new_book()                                   # noqa: SLF001
    assert page._hint.text() == "已新建一张通用价目表。"   # noqa: SLF001

    monkeypatch.setattr(page, "_can_see_price", lambda: False)
    page.refresh()
    said = page._hint.text()                           # noqa: SLF001
    assert "联系管理员" not in said and "到设置页" not in said, said
