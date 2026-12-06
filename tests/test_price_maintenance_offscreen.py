"""报价页「价目表」那一段的「流动价格」（离屏，2026-12-04 报价改版，`activity/brand_table_panel.py` / `price_maintenance.py`）。

用户原话：「需要有一张和我给你的图片相似的表格，专门用来维护流动的价格。所有的『其他』虽然都算作一个价格，但是『其他』需要
可以展开，让用户可以写明其他里面具体包含什么品牌，未来如果有一个品牌价格变动，可以通过单独改动单列出来。」

锁的事：
- 表照图上的样子摆：一类一块、类别只在第一行写，没填的价写「未提供」；「其他」能展开，成员一行一行、价写「同其他」；
- 双击价格改：品牌那一行就地改、记一笔历史；成员那一行改 = 单列出来；改不成摆回原样、说原因；
- 右键：设为缺省、并回其他、单列出来；小窗加一类 / 加一个品牌（没成留着窗、成了关）；
- 调价单改投到这张表，厂家下拉里摆着表上的品牌；
- 搜索（2026-12-06）：搜类别名、品牌名、「其他」的成员名；筛着的时候双击改价改的是眼前那一行；
  新加的品牌被搜索词筛掉就把搜索框清空；
- 只给有「维护价格」的人；这一段里改了价，切回「报价」时眼前那一份按新的重算。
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

from bll.pricing import brand_table as bt  # noqa: E402
from bll.quote import service  # noqa: E402
from bll.store import db as db_mod  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def db(monkeypatch, tmp_path):
    path = str(tmp_path / "brand_ui.db")
    db_mod.connect(path).close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    monkeypatch.setattr("bll.auth.service.can_admin", lambda cfg=None: True)
    monkeypatch.setattr("activity.pricing_activity.can_see_price", lambda: True)
    monkeypatch.setattr(service, "current_role", lambda: "pro")
    return path


def _seed(db_path):
    """照用户那张表的样子：19超白 金晶 1700 / 其他（含奥华、咸宁）1600；暖边条 国产（价没填）。"""
    conn = db_mod.connect(db_path)
    rid, _ = bt.add_category(conn, "raw_glass", "19超白", glass="超白", thickness_min=19, thickness_max=19)
    cat = next(r["cat"] for r in bt.rows(conn) if r["rule_id"] == rid)
    bt.add_brand(conn, cat, "金晶", 1700)
    bt.add_brand(conn, cat, "其他", 1600, members=["奥华", "咸宁"])
    bt.set_default(conn, cat, "金晶")
    rid2, _ = bt.add_category(conn, "spacer_warm", "暖边条")
    warm = next(r["cat"] for r in bt.rows(conn) if r["rule_id"] == rid2)
    bt.add_brand(conn, warm, "国产")
    conn.close()
    return cat, warm


def _page():
    from activity.pricing_activity import PricingActivity

    page = PricingActivity()
    page._exec_dialogs = False                           # noqa: SLF001
    page.apply_params({"focus": "prices", "tab": "brands"})
    return page, page._prices.brands                     # noqa: SLF001


def _cells(panel) -> list[tuple]:
    t = panel._table                                     # noqa: SLF001
    return [tuple(t.item(r, c).text() for c in range(t.columnCount())) for r in range(t.rowCount())]


def test_the_table_looks_like_the_users_sheet_and_other_expands(db):
    _seed(db)
    page, panel = _page()
    rows = _cells(panel)
    assert [r[:5] for r in rows] == [("1", "19超白", "金晶（缺省）", "1700", "元/吨"),
                                     ("2", "", "其他", "1600", "元/吨"),
                                     ("3", "暖边条", "国产", "未提供", "元/㎡")]
    other = next(r for r in panel.rows() if r["brand"] == "其他")
    panel.toggle(int(other["rule_id"]))
    rows = _cells(panel)
    assert [r[2:4] for r in rows[2:4]] == [("　奥华", "同其他"), ("　咸宁", "同其他")]
    page.deleteLater()


def test_double_click_edits_a_price_with_history_and_a_member_edit_splits_it_out(db):
    cat, _warm = _seed(db)
    page, panel = _page()
    said: list[str] = []
    panel.said.connect(said.append)
    changed: list[bool] = []
    panel.changed.connect(lambda: changed.append(True))
    panel._table.item(0, 3).setText("1750")              # noqa: SLF001 - 双击改完回车
    assert said[-1] == "已把「19超白 金晶」从 1700 改成 1750。" and changed
    assert panel._history.count() >= 1 and "1700 改成 1750" in panel._history.item(0).text()   # noqa: SLF001
    panel._table.item(0, 3).setText("贵")                # noqa: SLF001
    assert said[-1] == "价格要是数。" and panel._table.item(0, 3).text() == "1750"   # noqa: SLF001
    other = next(r for r in panel.rows() if r["brand"] == "其他")
    panel.toggle(int(other["rule_id"]))
    r = next(i for i, row in enumerate(panel.rows()) if row["kind"] == "member" and row["brand"] == "奥华")
    panel._table.item(r, 3).setText("1650")              # noqa: SLF001 - 在成员那一行改价 = 单列出来
    assert said[-1] == "已把「奥华」从「其他」里单列出来。"
    conn = db_mod.connect()
    try:
        names = bt.B.brand_names(bt.rows(conn), cat)
        aohua = next(x for x in bt.rows(conn) if x.get("brand") == "奥华")
    finally:
        conn.close()
    assert names == ["金晶", "其他", "咸宁", "奥华"] and aohua["amount"] == 1650
    page.deleteLater()


def test_menu_sets_default_and_merges_back(db):
    cat, _warm = _seed(db)
    page, panel = _page()
    from PySide6.QtWidgets import QMenu

    kept: list = []                                      # 菜单留着，不然 QAction 跟着 QMenu 被收掉

    def menu_of(row):
        m = QMenu()
        kept.append(m)
        assert panel.fill_menu(m, row)
        return {a.text(): a for a in m.actions() if a.text()}

    other = next(r for r in panel.rows() if r["brand"] == "其他")
    acts = menu_of(other)
    assert {"改价…", "展开", "其他里包含…", "设为缺省", "改名…", "删除", "删除这一类"} <= set(acts)
    # 公用的那一份右键（复制、全选、问 AI）照每一张表挂着，这张表的几样接在后面
    rm = panel._row_menu                                 # noqa: SLF001
    i = panel.rows().index(other)
    panel._table.selectRow(i)                            # noqa: SLF001
    names = [a.text() for a in rm.build_menu(panel._table.visualRect(panel._table.model().index(i, 2)).center())  # noqa: SLF001
             .actions() if a.text()]
    assert "全选" in names and "问 AI" in names and "设为缺省" in names
    acts["设为缺省"].trigger()
    assert any(r["cells"][2] == "其他（缺省）" for r in panel.rows())
    jin = next(r for r in panel.rows() if r["brand"] == "金晶")
    menu_of(jin)["并回其他"].trigger()
    conn = db_mod.connect()
    try:
        assert bt.B.brand_names(bt.rows(conn), cat) == ["其他", "奥华", "咸宁", "金晶"]
    finally:
        conn.close()
    page.deleteLater()


def test_dialogs_add_a_category_and_a_brand(db):
    _seed(db)
    page, panel = _page()
    dlg = panel.add_category()
    dlg._edits["kind"].setCurrentIndex(dlg._edits["kind"].findData("raw_glass"))   # noqa: SLF001
    dlg._edits["name"].setText("8mm-12mm")                # noqa: SLF001
    assert dlg.save() == "原片要写厚度下限和上限。" and dlg.result() == 0
    dlg._edits["thickness_min"].setText("8")              # noqa: SLF001
    dlg._edits["thickness_max"].setText("12")             # noqa: SLF001
    assert dlg.save() == "已加一类「8mm-12mm」。"
    cat = next(r["cat"] for r in panel.rows() if r["cells"][1] == "8mm-12mm")
    dlg = panel.add_brand(cat)
    dlg._edits["brand"].setText("其他")                   # noqa: SLF001
    dlg._edits["members"].setText("奥华、咸宁")             # noqa: SLF001
    assert dlg.save() == "已在「8mm-12mm」里加「其他」。"
    other = next(r for r in panel.rows() if r["cat"] == cat and r["brand"] == "其他")
    assert other["members"] == ["奥华", "咸宁"]
    dlg = panel.add_category()
    dlg._edits["kind"].setCurrentIndex(dlg._edits["kind"].findData("sealant"))      # noqa: SLF001
    assert dlg._edits["glass"].isHidden(), "不是原片：颜色与厚度那几格不摆"           # noqa: SLF001
    page.deleteLater()


def test_a_price_notice_lands_on_this_table(db):
    _seed(db)
    page, panel = _page()
    panel.import_notice()
    dlg = panel._last_notice_dialog                      # noqa: SLF001
    offered = [dlg._supplier.itemText(i) for i in range(dlg._supplier.count())]   # noqa: SLF001
    # 厂家下拉里摆着表上的品牌（原先 `cost_suppliers` 传 None 恒回空，只有「不分厂家」一项）
    assert offered == ["不分厂家", "金晶", "奥华", "咸宁"], offered
    dlg._text.setPlainText("奥华玻璃调价\n19mm超白 1620元/吨")   # noqa: SLF001
    dlg.read()
    assert len(dlg.picked()) == 1
    said: list[str] = []
    panel.said.connect(said.append)
    panel.apply_notice(dlg.picked())
    assert said[-1] == "已改流动价格表 1 行。"
    assert any(r["brand"] == "奥华" and r["cells"][3] == "1620" for r in panel.rows()), "奥华从「其他」里单列出来"
    page.deleteLater()


def test_only_price_editors_see_the_table(db, monkeypatch):
    _seed(db)
    monkeypatch.setattr("bll.auth.service.can_admin", lambda cfg=None: False)
    page, panel = _page()
    assert page._prices.current_tab() == "books"          # noqa: SLF001
    said: list[str] = []
    panel.said.connect(said.append)
    panel.refresh()
    from bll.pricing import books

    assert panel._table.rowCount() == 0 and said[-1] == books.NO_PRICE_EDIT   # noqa: SLF001
    from PySide6.QtWidgets import QMenu

    assert not panel.fill_menu(QMenu(), {"rule_id": 1, "cat": "x", "kind": "brand", "brand": "金晶"})
    page.deleteLater()


def test_a_price_change_recomputes_the_quote_when_going_back(db):
    _seed(db)
    page, panel = _page()
    page.show_section("quote")
    wb = page._workbench                                  # noqa: SLF001
    wb._box.set_notes_text("19超白钢化 1000×2000 1片")      # noqa: SLF001
    wb._read_timer.stop()                                 # noqa: SLF001
    wb._start_read()                                      # noqa: SLF001
    before = wb._total.text()                             # noqa: SLF001
    assert before.endswith("元")
    page.apply_params({"focus": "prices", "tab": "brands"})
    panel._table.item(0, 3).setText("1900")              # noqa: SLF001
    page.show_section("quote")
    assert wb._total.text() != before                     # noqa: SLF001
    page.deleteLater()


def test_search_finds_members_and_edits_the_row_in_front(db):
    """2026-12-06 用户：「现在条目太多，需要有搜索条目的功能」。搜索框在页签条右边，筛眼前这一页。"""
    cat, _warm = _seed(db)
    page, panel = _page()
    box = page._prices._search                            # noqa: SLF001
    box.setText("奥华")
    # 「其他」收着，成员被搜到：那一行照摆（类别名写在摆出来的第一行、序号照原表），下面只摆搜到的成员
    assert [r[:4] for r in _cells(panel)] == [("2", "19超白", "其他", "1600"), ("", "", "　奥华", "同其他")]
    assert [(r["kind"], r["brand"]) for r in panel.rows()] == [("brand", "其他"), ("member", "奥华")]
    box.setText("暖边 国产")
    assert [r[:3] for r in _cells(panel)] == [("3", "暖边条", "国产")], "空格隔开的几个词都要有"
    box.setText("金晶")
    said: list[str] = []
    panel.said.connect(said.append)
    assert panel._table.rowCount() == 1                  # noqa: SLF001
    panel._table.item(0, 3).setText("1750")              # noqa: SLF001 - 筛着的时候双击改价：改的是眼前那一行
    assert said[-1] == "已把「19超白 金晶」从 1700 改成 1750。"
    assert [r[2:4] for r in _cells(panel)] == [("金晶（缺省）", "1750")], "改完那一行还在（不搜价）"
    conn = db_mod.connect()
    try:
        got = {r["brand"]: r["amount"] for r in bt.rows(conn) if r.get("brand")}
    finally:
        conn.close()
    assert got["金晶"] == 1750 and got["其他"] == 1600
    # 新加的品牌被搜索词筛掉：清空搜索框，整张表摆回来
    dlg = panel.add_brand(cat)
    dlg._edits["brand"].setText("南玻")                   # noqa: SLF001
    dlg._edits["amount"].setText("1680")                  # noqa: SLF001
    assert dlg.save() == "已在「19超白」里加「南玻」。"
    assert box.text() == "" and any(r["brand"] == "南玻" for r in panel.rows())
    assert panel._table.rowCount() == 4                  # noqa: SLF001
    page.deleteLater()
