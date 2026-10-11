"""眼睛泡上的「新建订单文件夹」小窗（离屏，2026-10-08）。

用户原话：「在眼睛悬浮气泡的功能列表里面加一个新建订单文件夹的功能，也是小窗口，有放文件的框和几个可填项的文本框。」

盯的几件：
- 第五颗泡点了开的是眼睛头上的小窗，里面是放文件的框 + 客户 / 合同号 / 项目 / 下单日期 / 交货日期五格；
- 建单走 `order_ops.create_order`、放进来的文件走 `importer.import_paths(order_id=新单)`——落库的是真的一单，
  文件挂到的是这一单；
- 客户空着照 `create_order` 的原因说、一单都不建；
- 建成了：结果那一句、框与各格清空并重新预填、「打开文件夹」进那一单的文件夹、底栏写着结果；
- 关了小窗再开，面板还是同一块（不借页面、不跟着「还」丢掉）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit  # noqa: E402

_app = QApplication.instance() or QApplication([])

_OPEN: list = []


@pytest.fixture(autouse=True)
def _close_windows():
    yield
    while _OPEN:
        win = _OPEN.pop()
        try:
            win.close()
        except RuntimeError:
            pass
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _win():
    from activity.main_window import MainWindow

    win = MainWindow()
    win.resize(1440, 900)
    win.show()
    _app.processEvents()
    _OPEN.append(win)
    return win


def _open_panel(win):
    win._eye_ctl.on_bubble_picked("new_folder")                  # noqa: SLF001
    _app.processEvents()
    dock = win._dock                                              # noqa: SLF001
    assert dock.current_key() == "new_folder"
    panel = win._eye_ctl._new_folder                             # noqa: SLF001
    assert panel is not None and panel.isVisible()
    return dock, panel


def _orders_of(customer: str) -> list[dict]:
    from bll.store import db

    conn = db.connect()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT id, contract_no, customer, project_name, order_date, delivery_date"
            " FROM orders WHERE customer = ?", (customer,))]
    finally:
        conn.close()


def test_the_fifth_bubble_opens_a_small_window_with_a_box_and_five_fields() -> None:
    from bll import clock
    from ui.widgets.check_drop_box import CheckDropBox

    win = _win()
    dock, panel = _open_panel(win)
    assert dock.windowTitle() == "新建订单文件夹"
    assert dock.mode() == "compact"
    assert not dock._full_btn.isVisible(), "没有对应的那一页，「在工作台打开」不露"   # noqa: SLF001
    assert panel.findChild(CheckDropBox) is not None
    names = [e.accessibleName() for e in panel.findChildren(QLineEdit) if e.accessibleName()]
    assert names == ["客户", "合同号", "项目", "下单日期", "交货日期"]
    # 预填：下单日期是今天，合同号是按规则出的号（同资源页「新建合同号」那扇对话框）
    assert panel._order_date.text() == clock.today_str()          # noqa: SLF001
    assert panel._contract.text().strip(), "合同号预填按规则出的号"  # noqa: SLF001


def test_creating_makes_a_real_order_and_imports_the_files_into_it(tmp_path, monkeypatch) -> None:
    from bll.sources import importer

    seen = {}

    def fake_import(conn, paths, **kw):
        seen["paths"] = list(paths)
        seen.update(kw)
        return [], "导入 1 份：甲.txt 已登记。", False

    monkeypatch.setattr(importer, "import_paths", fake_import)
    src = tmp_path / "甲.txt"
    src.write_text("料单", encoding="utf-8")

    win = _win()
    dock, panel = _open_panel(win)
    panel._box.add_paths([str(src)])                              # noqa: SLF001
    panel._customer.setText("新建文件夹测试客户")                 # noqa: SLF001
    panel._project.setText("一号楼")                               # noqa: SLF001
    panel._delivery.setText("2026-11-01")                         # noqa: SLF001
    wanted_no = panel._contract.text().strip()                    # noqa: SLF001
    said: list = []
    monkeypatch.setattr(win, "show_status", lambda text: said.append(text))
    panel._create_btn.click()                                     # noqa: SLF001
    _app.processEvents()

    rows = _orders_of("新建文件夹测试客户")
    assert len(rows) == 1
    row = rows[0]
    assert row["contract_no"] == wanted_no and row["project_name"] == "一号楼"
    assert row["delivery_date"] == "2026-11-01"
    assert seen["order_id"] == row["id"] and seen["paths"] == [str(src)]
    note = panel._note.text()                                     # noqa: SLF001
    assert f"已新建合同号「{wanted_no}」" in note and "导入 1 份" in note
    # 接着建下一单：框与各格清空、合同号重新预填成下一个号
    assert panel._box.paths() == [] and panel._customer.text() == ""   # noqa: SLF001
    assert panel._contract.text().strip() and panel._contract.text().strip() != wanted_no  # noqa: SLF001
    assert not panel._open_btn.isHidden()                         # noqa: SLF001
    assert any(f"已新建合同号「{wanted_no}」" in t for t in said), "结果写进底栏（小窗关了也看得到）"


def test_an_empty_customer_creates_nothing_and_says_why() -> None:
    win = _win()
    _dock, panel = _open_panel(win)
    panel._customer.setText("")                                   # noqa: SLF001
    panel._create_btn.click()                                     # noqa: SLF001
    _app.processEvents()
    assert "客户名不能为空" in panel._note.text()                  # noqa: SLF001
    assert panel._open_btn.isHidden()                             # noqa: SLF001
    assert panel._create_btn.isEnabled()                          # noqa: SLF001


def test_open_folder_closes_the_window_and_enters_that_folder() -> None:
    win = _win()
    dock, panel = _open_panel(win)
    panel._customer.setText("开文件夹测试客户")                    # noqa: SLF001
    panel._create_btn.click()                                     # noqa: SLF001
    _app.processEvents()
    oid = _orders_of("开文件夹测试客户")[0]["id"]
    panel._open_btn.click()                                       # noqa: SLF001
    _app.processEvents()
    assert not dock.is_open()
    orders = win._pages["orders"]                                 # noqa: SLF001
    assert win.current_page_key() == "orders"
    assert orders.current_order_id() == oid, "进的是刚建的那一单的文件夹"


def test_closing_and_reopening_keeps_the_same_panel_and_what_was_typed() -> None:
    win = _win()
    dock, panel = _open_panel(win)
    panel._project.setText("还没建完")                             # noqa: SLF001
    dock.close_dock()
    assert panel.isHidden()
    _dock2, again = _open_panel(win)
    assert again is panel and panel._project.text() == "还没建完"  # noqa: SLF001
    # 别的小窗照旧有「在工作台打开」
    dock.close_dock()
    win._eye_ctl.on_bubble_picked("check")                        # noqa: SLF001
    _app.processEvents()
    assert dock.current_key() == "check"
    assert not dock._full_btn.isHidden()                          # noqa: SLF001
