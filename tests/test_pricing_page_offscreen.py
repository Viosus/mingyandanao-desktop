"""报价页（离屏）。2026-10-22 起「报价」（照整理页三个框）与「报价文件」两段；2026-12-04 第三段「价目表」从设置页挪回来
（那一段的几个页签在 `tests/test_price_maintenance_offscreen.py`、`tests/test_price_books_panel_offscreen.py`）。

锁的事：
- 放进文件 / 写规格就直接出价，没有「确认」键；算不出的行**金额写「算不出」、合计不给**（铁律 3）；
- 计算明细每一块钱点开到底：单价、计费面积、小计都在树上，公式由程序写；
- 改一格当场重算，改过的标原值；
- 每一格都写在原件上的条目一建就勾上，图纸上读的要人勾；**没全确认存不下**（用户「逐条已确认才能存」）；
- 存成报价文件之后在「报价文件」里看得见；双击回「报价」打开它；右键转成订单、删除；
- 没看价权限时不藏入口，进来如实说没权限，一个数都不摆；
- 回程：资源页出单没价转过来，「报价完成，回去出X」照旧起头；
- 老的 `focus=items|rules` 落到本页「价目表」那一段的「约定价」（2026-12-06 以前叫「基价与加价规则」）；
- 2026-12-04：条目框「利润系数」一格与「品牌」一行，改了重算；条目右键单换某一条的品牌与系数。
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

import ezdxf  # noqa: E402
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
    conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX260801001','山东冠鲁')")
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

    page = PricingActivity()
    page._exec_dialogs = False                           # noqa: SLF001
    return page


def _open_order(page, oid=1, **extra):
    return page.apply_params({"order_id": oid, "focus": "quote", **extra})


def _type_spec(wb, text: str) -> None:
    """往「规格」小框里写字，不等停笔（测试里当场读）。"""
    wb._box.set_notes_text(text)                           # noqa: SLF001
    wb._read_timer.stop()                                  # noqa: SLF001
    wb._start_read()                                       # noqa: SLF001


def _settle(wb) -> None:
    """框里放了文件之后的那一次读（页面上是 0 毫秒的计时器，测试里当场跑）。"""
    if wb._read_timer.isActive():                          # noqa: SLF001
        wb._read_timer.stop()                              # noqa: SLF001
        wb._start_read()                                   # noqa: SLF001


def _tree_nodes(wb) -> dict:
    """树上现在摆着的节点：key → 节点 dict（看的是界面拿到的那一份，不是账本）。"""
    return {str(n.get("key")): n for n in wb._tree._nodes.values()}   # noqa: SLF001


def _drawing(path: Path) -> Path:
    """一片 BL-101：散线围成 1200×1800 的矩形，轮廓里写「2块」、两个孔（图纸上程序数的）。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    for a, b in (((0, 0), (1200, 0)), ((1200, 0), (1200, 1800)), ((1200, 1800), (0, 1800)), ((0, 1800), (0, 0))):
        msp.add_line(a, b)
    msp.add_text("BL-101", dxfattribs={"height": 80}).set_placement((600, 900))
    msp.add_text("2块", dxfattribs={"height": 60}).set_placement((600, 700))
    msp.add_text("6厚钢化", dxfattribs={"height": 60}).set_placement((600, 500))
    msp.add_circle((100, 100), 6.0)
    msp.add_circle((1100, 100), 6.0)
    doc.saveas(path)
    return path


# ---------------------------------------------------------------- 两段

def test_the_page_has_three_sections_and_three_boxes(db):
    page = _page()
    assert [k for k, _ in page._tabs.buttons.items()] == ["quote", "files", "prices"]   # noqa: SLF001
    assert [b.text() for b in page._tabs.buttons.values()] == ["报价", "报价文件", "价目表"]   # noqa: SLF001
    wb = page._workbench                                   # noqa: SLF001
    assert wb._box.title() == "要报价的文件"                # noqa: SLF001
    assert wb._save_btn.text() == "存成报价文件"            # noqa: SLF001
    assert not hasattr(page, "_book_box"), "价目表下拉搬进设置页了"
    assert page.minimumSizeHint().width() <= 600, "三个框并排，不许把这一页撑过工作区下限"


# ---------------------------------------------------------------- 直接出价

def test_spec_text_gives_a_price_straight_away(db):
    _seed(db)
    page = _page()
    page.refresh()
    wb = page._workbench                                   # noqa: SLF001
    _type_spec(wb, "6厚钢化 1000×2000 2片\n6厚钢化 500×1000 1片")
    assert wb._total.text() == "576.00 元"                 # noqa: SLF001
    assert wb._confirm_count.text() == "2/2 已确认", "规格文字每一格都是原件：直接勾上"   # noqa: SLF001
    assert page._hint.text() == "读出 2 行。"               # noqa: SLF001
    assert wb.doc.id is None and not wb.is_saved(), "算出来先不存"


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


def test_an_order_opens_as_a_quote_with_the_total_in_the_corner(db):
    _seed(db)
    page = _page()
    said = _open_order(page)
    wb = page._workbench                                   # noqa: SLF001
    assert said == "已打开报价页的「报价」。"
    assert wb._total.text() == "512.00 元"                 # noqa: SLF001
    assert wb._confirm_count.text() == "1/1 已确认", "订单料单每一格都是原件"   # noqa: SLF001
    assert wb._customer.text() == "山东冠鲁" and wb._title.text() == "JX260801001"   # noqa: SLF001
    assert "1-1" in wb._item_list.item(0).text() and "512.00" in wb._item_list.item(0).text()   # noqa: SLF001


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


def test_total_is_never_a_zero_stand_in(db):
    """一行都算不出时合计那一格写「算不出」，不写 0.00（铁律 3）。"""
    _seed(db, with_price=False)
    page = _page()
    _open_order(page)
    wb = page._workbench                                   # noqa: SLF001
    assert "0.00" not in wb._total.text() and wb.computed.ledger.total is None   # noqa: SLF001
    assert Decimal("0") not in [n.value for n in wb.computed.ledger.nodes.values() if n.key == "total"]


def test_a_drawing_needs_ticking_before_it_can_be_saved(db, tmp_path):
    _seed(db)
    page = _page()
    page.refresh()
    wb = page._workbench                                   # noqa: SLF001
    said = wb.new_from_paths([str(_drawing(tmp_path / "门窗.dxf"))])
    assert said.startswith("「要报价的文件」收进 1 份文件")
    _settle(wb)
    assert wb._confirm_count.text() == "0/1 已确认"         # noqa: SLF001
    assert "图纸" in wb._item_list.item(0).text()           # noqa: SLF001
    assert wb._total.text() == "算不出", "图纸上没写配置：不替人猜，这一行算不出"   # noqa: SLF001
    # 规格里写了同一个编号的配置：并成一行（宽高数量取规格，孔取图纸），仍要人勾
    _type_spec(wb, "BL-101 6厚钢化 1200×1800 2片")
    assert wb._item_list.count() == 1 and wb._confirm_count.text() == "0/1 已确认"   # noqa: SLF001
    assert wb._total.text() == "552.96 元", wb._total.text()   # noqa: SLF001
    assert wb.doc.items[0].holes == 2
    assert wb.save() == "还有 1 条没确认，没存。"
    wb._item_list.item(0).setCheckState(Qt.CheckState.Checked)   # noqa: SLF001
    assert wb._confirm_count.text() == "1/1 已确认"         # noqa: SLF001
    assert wb.save() == "已存为第 1 版。"
    assert wb._title.text() == "门窗"                       # noqa: SLF001


def test_files_that_read_nothing_say_why(db, tmp_path):
    """2026-12-07 起图片、PDF 也读（扫描件与图片抄字）；一张坏掉的图片读不出东西，那一句说读不出的原因，不出价。"""
    page = _page()
    page.refresh()
    wb = page._workbench                                   # noqa: SLF001
    img = tmp_path / "照片.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 32)
    wb.new_from_paths([str(img)])
    _settle(wb)
    assert wb.doc is None and wb._total.text() == ""       # noqa: SLF001
    assert page._hint.text().startswith("「照片.png」里没读出逐片明细"), page._hint.text()   # noqa: SLF001


# ---------------------------------------------------------------- 在明细上改

def test_editing_a_cell_recomputes_and_keeps_the_original(db):
    _seed(db)
    page = _page()
    _open_order(page)
    wb = page._workbench                                   # noqa: SLF001
    key = f"item:{wb.doc.items[0].key}:unit_price"
    wb._tree.value_edited.emit(key, "150")                 # noqa: SLF001
    assert wb._total.text() == "600.00 元"                 # noqa: SLF001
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


def test_changing_the_spec_keeps_edits_only_on_unchanged_rows(db):
    _seed(db)
    page = _page()
    page.refresh()
    wb = page._workbench                                   # noqa: SLF001
    _type_spec(wb, "6厚钢化 1000×2000 2片\n6厚钢化 500×1000 1片")
    wb._tree.value_edited.emit("item:P1:unit_price", "150")   # noqa: SLF001
    wb._tree.value_edited.emit("item:P2:unit_price", "150")   # noqa: SLF001
    _type_spec(wb, "6厚钢化 1000×2000 2片\n6厚钢化 600×1000 1片")
    assert wb.doc.overrides == {"item:P1:unit_price": "150"}, "P2 尺寸变了：在它上面改的单价不再算数"
    assert wb._total.text() == "676.80 元", wb._total.text()   # noqa: SLF001


# ---------------------------------------------------------------- 报价文件

def test_saved_quotes_show_up_in_quote_files_and_open_back(db):
    _seed(db)
    page = _page()
    page.refresh()
    wb = page._workbench                                   # noqa: SLF001
    _type_spec(wb, "6厚钢化 1000×2000 2片")
    wb._customer.setText("示例客户")                        # noqa: SLF001
    wb._customer.editingFinished.emit()                    # noqa: SLF001
    wb._title.setText("示例大厦")                           # noqa: SLF001
    wb._title.editingFinished.emit()                       # noqa: SLF001
    assert wb.save() == "已存为第 1 版。"
    files = page._files                                    # noqa: SLF001
    table = files._table                                   # noqa: SLF001
    assert table.rowCount() == 1
    assert [table.item(0, c).text() for c in range(6)] == ["示例大厦", "示例客户", "512.00", "第 1 版", "1/1", "草稿"]

    wb._clear_box()                                        # noqa: SLF001
    page.show_section("files")
    files._open_row(files._row_of(0))                      # noqa: SLF001
    assert page.current_section() == "quote"
    assert wb._total.text() == "512.00 元" and wb._customer.text() == "示例客户"   # noqa: SLF001
    assert wb._box.notes_text() == "6厚钢化 1000×2000 2片", "规格放回「规格」小框里"   # noqa: SLF001

    files._search.setText("没有这个")                       # noqa: SLF001
    assert table.rowCount() == 0
    files._search.setText("示例")                           # noqa: SLF001
    assert table.rowCount() == 1


def test_quote_files_turn_into_an_order_and_delete(db, monkeypatch):
    _seed(db)
    page = _page()
    page.refresh()
    wb = page._workbench                                   # noqa: SLF001
    _type_spec(wb, "6厚钢化 1000×2000 2片")
    wb._customer.setText("示例客户")                        # noqa: SLF001
    wb._customer.editingFinished.emit()                    # noqa: SLF001
    wb.save()
    files = page._files                                    # noqa: SLF001
    files._to_order(files._row_of(0))                      # noqa: SLF001
    assert "1 行料单" in page._hint.text(), page._hint.text()   # noqa: SLF001
    assert files._table.item(0, 5).text() == "已转订单"     # noqa: SLF001

    said = files._delete_rows([files._row_of(0)])          # noqa: SLF001
    assert said.startswith("已删除报价单") and files._table.rowCount() == 0   # noqa: SLF001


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
    assert wb2.doc.id == wb.doc.id and wb2._total.text() == "560.00 元", "改的那一格跟着报价文件走"   # noqa: SLF001


def test_empty_db_says_nothing_and_points_nowhere(db):
    """库里什么都没有：报价文件是空的，页面底下不挂话、提示条收着（铁律 12）。"""
    page = _page()
    said = page.on_enter({"focus": "quote"})
    assert said == "已打开报价页的「报价」。"
    assert page._bar.isHidden()                                       # noqa: SLF001
    assert page._hint.text() == ""                                    # noqa: SLF001
    assert page._files._table.rowCount() == 0                         # noqa: SLF001
    assert page._files._note.isHidden()                               # noqa: SLF001


# ---------------------------------------------------------------- 回程

def test_return_to_orders_export_flow(db):
    """资源页出单没价转过来：提示条给「报价完成，回去出订单」；算不出的行补齐前不放行；
    放行时没存的先存一版再跳回资源页（focus=export）。2026-09-05 第 2 条。"""
    _seed(db, bad_line=True)
    page = _page()
    said = _open_order(page, return_to="orders_export")
    assert "回去出订单" in said
    assert page._bar._alt_signal == "finish_return"           # noqa: SLF001
    assert page._bar._alt.text() == "报价完成，回去出订单"       # noqa: SLF001
    assert "1 行算不出价" in page._bar._text.text()            # noqa: SLF001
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
    # 2026-10-23：回资源页按这一单的 id 交接（订单号可能是空的），话里说订单号
    assert "回资源页" in said and "订单号「JX260801001」" in said
    assert jumps == [("orders", {"order_id": 1, "focus": "export", "doc": "order"})]
    conn = db_mod.connect(db)
    assert conn.execute("SELECT COUNT(*) FROM quotes").fetchone()[0] == 1   # 自动存了一版
    conn.close()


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
    assert jumps == [("orders", {"order_id": 1, "focus": "export", "doc": "contract"})]


# ---------------------------------------------------------------- 权限与老调用

def test_no_price_permission_says_so_and_shows_nothing(db, monkeypatch):
    """没看价权限时**不藏入口**，进来告诉他没权限，且一个数字都不显示。"""
    _seed(db)
    page = _page()
    _open_order(page)
    page._files.reload(db_mod.connect(db))                 # noqa: SLF001
    monkeypatch.setattr(page, "_can_see_price", lambda: False)
    page.refresh()
    wb = page._workbench                                   # noqa: SLF001
    assert "没有查看价格的权限" in page._hint.text()     # noqa: SLF001
    assert wb.doc is None and wb._total.text() == "" and wb._item_list.count() == 0   # noqa: SLF001
    assert page._files._table.rowCount() == 0              # noqa: SLF001


def test_old_items_and_rules_focus_lands_on_the_price_section(db):
    """2026-12-04：价目表挪回报价页——老的 focus=items|rules 落到本页「价目表」的「约定价」（原「基价与加价规则」），不再跳设置页。"""
    page = _page()
    jumps: list[tuple] = []
    page.navigate.connect(lambda p, q: jumps.append((p, q)))
    said = page.apply_params({"focus": "rules"})
    assert said == "已打开报价页的「价目表」。"
    _app.processEvents()
    assert jumps == []
    assert page.current_section() == "prices" and page._prices.current_tab() == "books"   # noqa: SLF001
    page.apply_params({"focus": "prices", "tab": "params"})
    assert page._prices.current_tab() == "params"          # noqa: SLF001


def test_the_price_section_follows_its_feature_key(db, monkeypatch):
    """岗位用不了「价目表」（`pricing.prices`，老键 `settings.prices` 照认）：那颗页签不摆，硬点名只说一句。"""
    from bll.auth import features

    page = _page()
    assert not page._tabs.buttons["prices"].isHidden()     # noqa: SLF001
    monkeypatch.setattr(features, "allowed", lambda key, ident=None: key != "pricing.prices")
    page.on_identity_changed()
    assert page._tabs.buttons["prices"].isHidden()         # noqa: SLF001
    assert "价目表" in page.apply_params({"focus": "prices"}) and page.current_section() != "prices"


def test_captions_are_names_only(db):
    """铁律 12：按钮、框没有悬停说明；占位只写字段名。"""
    from PySide6.QtWidgets import QFrame, QLineEdit, QPushButton

    page = _page()
    assert not any(w.toolTip() for w in page.findChildren(QFrame)), "说明又挪回 tooltip 了"
    for b in page.findChildren(QPushButton):
        if b.parent() is page._bar or not b.toolTip():   # noqa: SLF001
            continue
        assert b.toolTip() in (b.accessibleName(), b.text()) and "：" not in b.toolTip(), b.toolTip()
    for edit in page.findChildren(QLineEdit):
        ph = edit.placeholderText()
        assert "（" not in ph and "如" not in ph and len(ph) <= 8, ph


# ---------------------------------------------------------------- 品牌与利润系数（2026-12-04）

def _brand_setup(db, monkeypatch):
    from tests import quote_mat

    params = {"enabled": True, "density_t_per_m3": 2.5, "breakage_rate": 0.97, "yield_rate_default": 0.85,
              "yield_rate_min": 0.8, "yield_rate_max": 0.9, "coating_markup_divisor": 0.7, "max_width_mm": 3300,
              "max_length_mm": 13000, "profit_default": 0.7, "thin_as_mm": 8}
    monkeypatch.setattr("bll.config.load_pricing_config", lambda: {"cost_model": params})
    conn = db_mod.connect(db)
    quote_mat.insert_into_db(conn, [{"charge": "raw_glass", "glass": "超白", "thickness_mm": 12, "amount": 1700,
                                     "supplier": "金晶"}])
    conn.close()


def test_brands_row_and_dialog_switch_the_price_for_the_whole_quote(db, monkeypatch):
    """流动价格表里原片 12mm 超白：金晶 1700（缺省）；加一家信义 1650 → 「品牌…」选信义，整单照信义的价算，跟着这一份报价。"""
    from bll.pricing import brand_table as bt

    _brand_setup(db, monkeypatch)
    page = _page()
    page.refresh()
    wb = page._workbench                                   # noqa: SLF001
    _type_spec(wb, "12超白钢化 1000×2000 1片")
    assert wb._total.text() == "176.74 元"                 # noqa: SLF001
    assert not wb._brands_line.isHidden() and wb._brands_line.text() == "12超白：金晶（缺省）"   # noqa: SLF001
    assert wb._profit.text() == "0.7"                      # noqa: SLF001
    conn = db_mod.connect(db)
    cat = next(r["cat"] for r in bt.rows(conn) if r.get("charge") == "mat_cat")
    bt.add_brand(conn, cat, "信义", 1650)
    conn.close()
    _type_spec(wb, "12超白钢化 1000×2000 1片 ")
    dlg = wb.open_brands()
    combo = dlg._combos[cat]                               # noqa: SLF001
    assert [combo.itemText(i) for i in range(combo.count())] == ["用缺省（金晶）", "金晶", "信义"]
    combo.setCurrentIndex(2)
    wb.apply_brands(dlg.picks())
    assert wb.doc.brands == {cat: "信义"} and wb._total.text() == "171.54 元"   # noqa: SLF001
    assert wb._brands_line.text() == "12超白：信义"         # noqa: SLF001


def test_the_profit_box_recomputes_and_refuses_bad_numbers(db, monkeypatch):
    _brand_setup(db, monkeypatch)
    page = _page()
    page.refresh()
    wb = page._workbench                                   # noqa: SLF001
    said: list[str] = []
    wb.said.connect(said.append)
    _type_spec(wb, "12超白钢化 1000×2000 1片")
    wb._profit.setText("0.5")                              # noqa: SLF001
    wb._on_profit_edited()                                 # noqa: SLF001
    assert wb.doc.overrides["coef:profit"] == "0.5"
    assert wb._total.text() == f"{round(1700 * 0.03 / 0.85 / 0.97 / 0.5, 2) * 2:.2f} 元"   # noqa: SLF001
    wb._profit.setText("1.5")                              # noqa: SLF001
    wb._on_profit_edited()                                 # noqa: SLF001
    assert said[-1] == "利润系数要是大于 0、不大于 1 的数。" and wb._profit.text() == "0.5"   # noqa: SLF001
    wb._profit.setText("")                                 # noqa: SLF001
    wb._on_profit_edited()                                 # noqa: SLF001
    assert "coef:profit" not in wb.doc.overrides and wb._profit.text() == "0.7"   # noqa: SLF001


def test_one_item_can_switch_brand_and_profit_alone(db, monkeypatch):
    """条目右键「这一条的品牌与系数…」：只动这一条，第一项写「跟这一单（金晶）」。"""
    from bll.pricing import brand_table as bt

    _brand_setup(db, monkeypatch)
    conn = db_mod.connect(db)
    cat = next(r["cat"] for r in bt.rows(conn) if r.get("charge") == "mat_cat")
    bt.add_brand(conn, cat, "信义", 1650)
    conn.close()
    page = _page()
    page.refresh()
    wb = page._workbench                                   # noqa: SLF001
    _type_spec(wb, "12超白钢化 1000×2000 1片\n12超白钢化 1000×1000 1片")
    keys = [i.key for i in wb.doc.items]
    dlg = wb.open_item_brands(keys[1])
    combo = dlg._combos[cat]                               # noqa: SLF001
    assert combo.itemText(0) == "跟这一单（金晶）"
    combo.setCurrentIndex(combo.findData("信义"))
    wb.apply_brands(dlg.picks(), item_key=keys[1], profit="0.6")
    assert wb.doc.item_brands == {keys[1]: {cat: "信义"}} and not wb.doc.brands
    assert wb.doc.overrides[f"item:{keys[1]}:profit"] == "0.6"
    led = wb.computed.ledger
    assert float(led.nodes[f"item:{keys[0]}:unit_price"].value) == pytest.approx(1700 * 0.03 / 0.85 / 0.97 / 0.7, abs=0.01)
    assert float(led.nodes[f"item:{keys[1]}:unit_price"].value) == pytest.approx(1650 * 0.03 / 0.85 / 0.97 / 0.6, abs=0.01)
