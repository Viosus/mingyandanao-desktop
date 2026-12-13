"""资源页的「项目文件夹」那一层（2026-12-13，`activity/project_view.py`）。

钉着：列表那一层项目是网格最前面的一张卡片（「详细信息」里是表格上面一排项目键，没有项目整排藏着；悬停展开的时间线见
`test_project_timeline_offscreen.py`）；检索栏空着时挂进项目的批次文件夹不在订单那一格里列，
有条件时照常列；点项目键进项目那一层（第三页）、五个页签都摆上了；双击一批进它的文件夹、返回回到项目、再返回回到列表；
看不到价的人金额那几列整列藏起来；导出对账单写得出文件；字里没有图形与箭头。零联网、临时库。
"""

from __future__ import annotations

import copy
import os
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.test_project_folder import CUSTOMER, LEDGER_YAML, ROW_12, ROW_U, _package, _project_raw  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def page(monkeypatch, tmp_path):
    from bll.pricing import price_adjust
    from bll.projects import store
    from bll.sources import importer
    from bll.store import db as db_mod
    from bll.store import order_ops

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    monkeypatch.setattr(importer, "_upload_to_cloud", lambda *a, **k: "")
    db_path = str(tmp_path / "pv.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    conn = real(db_path)
    cfg = yaml.safe_load(LEDGER_YAML.read_text(encoding="utf-8"))
    price_adjust.save_ledger(conn, "wl", copy.deepcopy(cfg.get("wl_adjust", cfg)))
    store.save_project(conn, "zq", _project_raw(), title="某某未来城")
    a = _package(conn, tmp_path, "ZQWL-BLT509 2B#玻璃提料20251021", [("ZQWL-BLT509", [ROW_U, ROW_12], {})])
    b = _package(conn, tmp_path, "ZQWL-BLT510 2B#玻璃提料20251030", [("ZQWL-BLT510", [ROW_12], {})])
    loose, _ = order_ops.create_order(conn, customer=CUSTOMER, project_name="不在项目里的一单")
    conn.commit()
    conn.close()
    from activity.orders_activity import OrdersActivity

    p = OrdersActivity()
    p._exec_dialogs = False        # noqa: SLF001
    p._confirm_dialogs = False     # noqa: SLF001
    p.resize(1100, 760)
    p.refresh()
    QApplication.processEvents()
    yield p, {"a": a, "b": b, "loose": loose}
    p.close()


def _listed_ids(p) -> set:
    return {int(r["id"]) for r in p._order_rows}                 # noqa: SLF001


def test_projects_sit_above_the_cards_and_their_batches_are_tucked_away(page) -> None:
    from bll.widgets import card_text

    p, ids = page
    items = p._folder_model.items()                              # noqa: SLF001
    assert items[0].kind == "header" and items[0].title == card_text.PROJECTS_HEADER
    assert items[1].kind == "project" and items[1].title == "某某未来城"
    assert items[1].footer.startswith("2 批")
    assert items[1].row is None, "订单的右键菜单按 row 取订单那一行，项目卡片不许带"
    strip = p._project_strip                                     # noqa: SLF001
    assert strip.isHidden(), "卡片视图里项目是一张卡片，那一排键不摆"
    assert _listed_ids(p) == {ids["loose"]}                      # 两批收进项目里了
    # 首页那一份没有项目卡片
    home = p.folder_feed().model.items()
    assert not any(it.kind == "project" for it in home)
    assert not any(it.key in ("header:projects", "header:folders") for it in home)
    # 「详细信息」里项目是表格上面那一排键
    p.set_folder_view("rows", remember=False)
    assert not strip.isHidden()
    assert [b.text() for b in strip._buttons] == ["某某未来城"]   # noqa: SLF001
    p.set_folder_view("cards", remember=False)
    assert strip.isHidden()
    # 检索栏有字：照常列出来，项目卡片不摆
    p._f_customer.setText(CUSTOMER)                              # noqa: SLF001
    p.refresh()
    assert {ids["a"], ids["b"], ids["loose"]} <= _listed_ids(p)
    assert not any(it.kind == "project" for it in p._folder_model.items())   # noqa: SLF001


def test_enter_a_project_open_a_batch_and_come_back(page) -> None:
    from activity.project_view import TAB_TITLES

    p, ids = page
    said = p.enter_project("zq")
    QApplication.processEvents()
    assert said == "已打开项目「某某未来城」。"
    assert p._views.currentIndex() == 2 and p.can_handle_back()  # noqa: SLF001
    view = p._project_view                                       # noqa: SLF001
    tabs = view._tabs                                            # noqa: SLF001
    assert [tabs.tabText(i) for i in range(tabs.count())] == list(TAB_TITLES)
    assert view._batches.rowCount() == 2                         # noqa: SLF001
    assert p._crumb_title.full_text() == "某某未来城"            # noqa: SLF001
    # 选中一批：下面列逐行
    view._batches.selectRow(0)                                   # noqa: SLF001
    assert view._lines.rowCount() == 2                           # noqa: SLF001
    # 双击一批：进它的文件夹（它不在订单那一格里也进得去）
    view._batches.cellDoubleClicked.emit(0, 0)                   # noqa: SLF001
    QApplication.processEvents()
    assert p.folder_key() == ids["a"] and p._views.currentIndex() == 1   # noqa: SLF001
    # 返回：回到项目
    assert p.handle_back()
    QApplication.processEvents()
    assert p.folder_key() is None and p._views.currentIndex() == 2       # noqa: SLF001
    # 再返回：回到列表
    assert p.handle_back()
    assert p._views.currentIndex() == 0 and not p.can_handle_back()      # noqa: SLF001


def test_without_price_access_the_money_columns_are_hidden(page, monkeypatch) -> None:
    from bll.ai import tools

    p, _ids = page
    monkeypatch.setattr(tools, "price_allowed", lambda: "看不到价")
    p.enter_project("zq")
    QApplication.processEvents()
    t = p._project_view._batches                                 # noqa: SLF001
    assert t.isColumnHidden(8) and t.isColumnHidden(7) and not t.isColumnHidden(6)
    assert not p._project_view._statement_btn.isEnabled()        # noqa: SLF001


def test_statement_export_writes_a_file(page, monkeypatch, tmp_path) -> None:
    from bll.files_open import open_file  # noqa: F401 - 换掉的是 project_view 里那一份
    from bll.projects import store
    from bll.projects.model import Delivery
    from bll.store import db as db_mod
    from datetime import date

    p, ids = page
    conn = db_mod.connect()
    state, old = store.batch_of(conn, ids["a"])
    state.deliveries = [Delivery(date(2025, 11, 5))]
    store.save_batch(conn, state, old=old)
    conn.commit()
    conn.close()
    opened = []
    monkeypatch.setattr("bll.files_open.open_file", lambda path: (opened.append(path), (True, ""))[1])
    monkeypatch.setattr("bll.projects.exports._out_path", lambda view, what: tmp_path / f"{what}.xlsx")
    p.enter_project("zq")
    QApplication.processEvents()
    view = p._project_view                                       # noqa: SLF001
    assert view._month_table.item(0, 0).text() == "2025-11"     # noqa: SLF001
    view._statement_btn.click()                                  # noqa: SLF001
    assert opened and Path(opened[0]).exists()
    assert view._said.text().startswith("2025-11 对账单：")       # noqa: SLF001


def test_no_pictographs_or_arrows_in_the_project_view(page) -> None:
    import re

    p, _ids = page
    p.enter_project("zq")
    QApplication.processEvents()
    bad = re.compile("[←-⇿■-◿\U0001F300-\U0001FAFF]")
    view = p._project_view                                       # noqa: SLF001
    texts = [view._name.text(), view._info.text(), view._said.text()]  # noqa: SLF001
    for t in (view._batches, view._lines, view._pending, view._month_table, view._contract, view._specs):  # noqa: SLF001
        for r in range(t.rowCount()):
            for c in range(t.columnCount()):
                it = t.item(r, c)
                if it is not None:
                    texts.append(it.text())
    assert not [t for t in texts if bad.search(t)]


def test_right_click_moves_a_folder_into_and_out_of_a_project(page) -> None:
    p, ids = page
    said = p._link_rows_to_project([ids["loose"]], "zq")          # noqa: SLF001
    assert "挂进项目「某某未来城」" in said
    assert ids["loose"] not in _listed_ids(p)
    said = p._link_rows_to_project([ids["loose"]], "")            # noqa: SLF001
    assert "移出项目「某某未来城」" in said
    assert ids["loose"] in _listed_ids(p)
    # 菜单里摆着这一组
    from PySide6.QtWidgets import QMenu

    menu = QMenu()
    p._project_menu(menu, [{"id": ids["a"]}], lambda fn: (lambda *_: fn()))   # noqa: SLF001
    # 按标题在菜单的子对象里找子菜单：PySide2（Win7 那套）上从临时的 QAction 取 `a.menu()`，包装一丢子菜单包装跟着失效
    sub = next(m for m in menu.findChildren(QMenu) if m.title() == "项目文件夹")
    names = [a.text() for a in sub.actions() if a.text()]
    assert names == ["挂进「某某未来城」", "移出项目"]
    assert sub.actions()[-1].isEnabled()
