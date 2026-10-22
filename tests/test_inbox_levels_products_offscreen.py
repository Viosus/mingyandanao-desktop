"""AI 收件箱 2026-10-14 那三条的界面一半（离屏）：页签上「产品明细」「尺寸」能展开、重要的项没收到标红；
「检查项」窗多一列「级别」、一颗「级别」键。业务口径在 `tests/test_inbox_levels_products.py`。"""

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

from bll.inbox import custom_items, policy, service  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_material, add_order, new_db  # noqa: E402
from tests.test_plain_text_ui import _pictograph_in  # noqa: E402
from ui.widgets.inbox_items_dialog import InboxItemsDialog, InboxLevelDialog, demo_kwargs  # noqa: E402
from ui.widgets.inbox_panel import InboxPanel  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _fresh():
    policy.reset_cache()
    custom_items.reset()
    yield
    policy.reset_cache()
    custom_items.reset()


@pytest.fixture
def shown(tmp_path):
    conn = new_db(tmp_path)
    oid = add_order(conn, contract_no="JX261014011", customer="某某门窗", project="某小区")
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, requirements="1、精磨四边\n2、客户自提")
    mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    add_material(conn, oid, mf, [("6钢+12A+6钢", 1200, 2400), ("6钢+12A+6钢", None, None),
                                 ("8钢+1.52PVB+8钢", 800, 1600)])
    res = service.evaluate(conn, oid, model_evidence=[], plant={})
    panel = InboxPanel()
    panel.show_result(res)
    yield panel, res, mf
    panel.deleteLater()
    conn.close()


def test_product_and_size_rows_expand(shown):
    panel, _res, mf = shown
    prod = panel.row_for("product_detail")
    assert prod.childCount() == 2 and not prod.isExpanded()
    assert [prod.child(i).text(0) for i in range(2)] == ["6钢+12A+6钢", "8钢+1.52PVB+8钢"]
    assert prod.child(0).text(1) == "2 行 · 2 片"
    sizes = panel.row_for("sizes")
    assert sizes.childCount() == 3
    assert sizes.child(1).text(1).startswith("宽高未提供")
    opened = []
    panel.open_file_requested.connect(lambda fid, quote: opened.append((fid, quote)))
    panel._on_double(sizes.child(0))                       # noqa: SLF001
    # 交出去的是出处文件 + 那一行要停到的字（2026-10-21：打开时停在那一行原文上）
    assert [fid for fid, _q in opened] == [mf] and opened[0][1]
    menu = panel.build_menu(sizes.child(0))
    assert [a.text() for a in menu.actions()] == ["打开出处文件"]
    menu.deleteLater()
    # 展开过的照人的来：同一份结论摆第二遍不收回去；换了一份还记得
    sizes.setExpanded(True)
    panel.show_result(panel.result(), ai_said="x")
    assert panel.row_for("sizes").isExpanded()


def test_an_important_missing_row_is_painted_red(shown):
    from ui.widgets.line_icons import token_color

    panel, res, _mf = shown
    assert res.chip()[1] == service.LEVEL_IMPORTANT
    sizes = panel.row_for("sizes")
    assert sizes.foreground(0).color() == token_color("state.error")
    assert "（重要）" in sizes.toolTip(1)
    plain = panel.row_for("salesman")
    assert plain.foreground(0).color() != token_color("state.error")


def test_panel_texts_stay_plain(shown):
    panel, _res, _mf = shown
    tree = panel.tree()
    stack = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    texts = []
    while stack:
        it = stack.pop()
        texts += [it.text(c) for c in range(3)] + [it.toolTip(c) for c in range(3)]
        stack += [it.child(j) for j in range(it.childCount())]
    assert not [t for t in texts if _pictograph_in(t)]


def test_items_window_has_a_level_column_and_button():
    kw = demo_kwargs()
    got = []
    kw["levels"] = lambda picks, level, reason: got.append((picks, level, reason)) or "已交"
    dlg = InboxItemsDialog(None, **kw)
    dlg.exec_dialogs = False
    try:
        table = dlg._table                                  # noqa: SLF001
        heads = [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]
        assert heads[2] == "级别"
        assert [table.item(r, 2).text() for r in range(table.rowCount())] == ["重要", "必答", "必答", "必答"]
        table.selectRow(1)                                  # 充气：改过级别
        assert dlg._level.isEnabled() and dlg._restore.isEnabled()      # noqa: SLF001

        def pick(win: InboxLevelDialog) -> bool:
            assert win.level() == "必答"                     # 停在它现在的级别，不替人挑别的
            win._level.setCurrentText("重要")                  # noqa: SLF001
            return True
        dlg.level_hook = pick
        assert dlg.level_selected() == "已交"
        assert got == [([("gas", "rule:8")], "重要", "")]
        table.clearSelection()
        table.selectRow(2)                                  # 运输方式：停用了的，不能定级别
        assert not dlg._level.isEnabled() and dlg._restore.isEnabled()  # noqa: SLF001
    finally:
        dlg.deleteLater()


def test_level_dialog_save_is_grey_until_a_level_is_picked():
    win = InboxLevelDialog(None, names=["充气", "封胶"], current="")
    try:
        assert win.level() == "" and not win._save.isEnabled()          # noqa: SLF001
        win._level.setCurrentText("可不填")                    # noqa: SLF001
        assert win._save.isEnabled() and win.level() == "可不填"          # noqa: SLF001
        assert win.windowTitle() == "定级别：充气、封胶"
    finally:
        win.deleteLater()
