"""「录进 ERP」那几扇窗里点了没反应的键（2026-11-26 用户：「重点搜索一键录入erp功能里面的bug，系统性搜查如"删除选中的行"等
点了没有任何反应的按键」）。

真点控件（下拉的 `activated`、键的鼠标点击），不直接调 `order_push.choose_*`——原有用例都绕过了界面接线，这几处才藏得住：
- 「核对明细」的「删掉选中的行」只认逐片那张表：在附加计费那张表上选一行点它，什么都不发生；一行都没选中也一个字不说；
- 「录进 ERP」窗的「项目」下拉：对上了 / 记住过一个项目时只摆它和「不挂项目」，对错了换不了别的项目；
- 那一窗的最小高度：新建客户、新建销售合同、附加计费、工序都露出来时到 950 像素上下，1366×768 的屏幕上窗底下那一句结果
  和「录进 ERP」键落在屏幕外面——点了不录，原因写在看不见的地方；
- 记住人挑的产品 / 客户 / 项目那一下写库出错：在槽里抛掉，同名的几行不跟着换、销售合同不重挑；
- 设置页「删掉 ERP 账号」：文件删不掉（被占着、没权限）时在槽里抛掉。
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QPushButton, QTableWidget  # noqa: E402

from tests.test_erp_push_ui_offscreen import _draft, _final, _flow, _order, fake, settings_page  # noqa: E402,F401

pytestmark = pytest.mark.usefixtures("no_slot_errors")


@pytest.fixture(autouse=True)
def _close_windows():
    QApplication.instance() or QApplication([])
    yield
    for w in list(QApplication.topLevelWidgets()):
        if w.objectName() in ("erpPushDialog", "erpScanReviewDialog"):
            w.hide()
            w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _push_dialog():
    flow, said = _flow()
    oid = _order()
    flow.start(oid, _draft(), final_id=_final(oid))
    dlg = flow.last_dialog
    dlg.show()
    QApplication.processEvents()
    return dlg


def _review_dialog():
    from ui.widgets.erp_scan_review_dialog import ErpScanReviewDialog

    draft = dict(_draft(), scanned=True)
    draft["contract_extras"] = [{"name": "成品打孔", "qty": "4", "unit": "个", "unit_price": "5", "amount": "20"},
                                {"name": "木箱", "qty": "1", "unit": "个", "unit_price": "300", "amount": "300"}]
    dlg = ErpScanReviewDialog(draft)
    dlg.show()
    QApplication.processEvents()
    return dlg, dlg.findChild(QTableWidget, "erpScanItems"), dlg.findChild(QTableWidget, "erpScanExtras")


def _click_cell(table: QTableWidget, row: int, col: int) -> None:
    rect = table.visualRect(table.model().index(row, col))
    QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())


# ---------------------------------------------------------------- 核对明细

def test_drop_rows_with_nothing_selected_says_so():
    dlg, items, _extras = _review_dialog()
    items.clearSelection()
    QTest.mouseClick(dlg.findChild(QPushButton, "erpScanDropRows"), Qt.MouseButton.LeftButton)
    assert items.rowCount() == 2 and dlg._status.text() == "没有选中行。"                 # noqa: SLF001


def test_drop_rows_removes_a_selected_extra_fee_row():
    dlg, items, extras = _review_dialog()
    _click_cell(extras, 1, 1)
    QTest.mouseClick(dlg.findChild(QPushButton, "erpScanDropRows"), Qt.MouseButton.LeftButton)
    assert extras.rowCount() == 1 and items.rowCount() == 2
    assert extras.item(0, 1).text() == "成品打孔"


def test_selecting_in_one_table_clears_the_other_so_one_click_drops_one_table_only():
    dlg, items, extras = _review_dialog()
    _click_cell(items, 0, 1)
    _click_cell(extras, 0, 1)
    assert not items.selectedIndexes()
    QTest.mouseClick(dlg.findChild(QPushButton, "erpScanDropRows"), Qt.MouseButton.LeftButton)
    assert items.rowCount() == 2 and extras.rowCount() == 1


def test_add_row_goes_to_the_table_last_selected():
    dlg, items, extras = _review_dialog()
    add = dlg.findChild(QPushButton, "erpScanAddRow")
    QTest.mouseClick(add, Qt.MouseButton.LeftButton)
    assert items.rowCount() == 3 and extras.rowCount() == 2                                # 缺省逐片明细
    _click_cell(extras, 0, 1)
    QTest.mouseClick(add, Qt.MouseButton.LeftButton)
    assert extras.rowCount() == 3 and items.rowCount() == 3


# ---------------------------------------------------------------- 录进 ERP

def test_the_project_dropdown_offers_every_project_of_the_customer(fake):
    dlg = _push_dialog()
    box = dlg._project                                                                     # noqa: SLF001
    names = [box.itemText(i) for i in range(box.count())]
    assert names[0] == "尊御府" and "烟台富饶中心" in names                                # 对上了尊御府，另一个也能挑
    i = names.index("烟台富饶中心")
    box.setCurrentIndex(i)
    box.activated.emit(i)
    QApplication.processEvents()
    assert dlg.plan().project["ProjectCode"] == "002794"


def test_the_result_line_and_buttons_fit_a_small_screen_even_with_every_block_shown(fake):
    dlg = _push_dialog()
    box = dlg._customer                                                                    # noqa: SLF001
    i = next(i for i in range(box.count()) if "新建客户" in box.itemText(i))
    box.setCurrentIndex(i)
    box.activated.emit(i)
    QApplication.processEvents()
    for w in (dlg._new_title, dlg._new, dlg._fees_title, dlg._fees, dlg._procs_title,     # noqa: SLF001
              dlg._procs, dlg._contract, dlg._contract_label):                            # noqa: SLF001
        w.setVisible(True)
    QApplication.processEvents()
    assert dlg.minimumSizeHint().height() < 600            # 1366×768 的屏幕可用约 728，标题栏另算
    dlg.resize(1000, 600)
    QApplication.processEvents()
    ok = dlg.findChild(QPushButton, "erpPushOk")
    assert ok.mapTo(dlg, ok.rect().bottomLeft()).y() <= dlg.height()
    assert dlg._status.geometry().bottom() <= dlg.height()                                # noqa: SLF001


def test_picking_a_product_still_takes_when_remembering_it_fails(fake, monkeypatch):
    import bll.forms

    def boom(*_a, **_k):
        raise OSError("disk I/O error")

    monkeypatch.setattr(bll.forms, "save_draft", boom)
    dlg = _push_dialog()
    combo = dlg._lines.cellWidget(1, 2)                                                    # noqa: SLF001
    assert isinstance(combo, QComboBox)
    i = next(i for i in range(combo.count()) if combo.itemText(i) == "8mm超白钢化")
    combo.setCurrentIndex(i)
    combo.activated.emit(i)
    QApplication.processEvents()
    plan = dlg.plan()
    assert plan.lines[1]["item"]["ItemID"] == 310
    shown = dlg._lines.cellWidget(1, 2)                                                    # noqa: SLF001
    assert shown.currentText() == "8mm超白钢化"                                            # 窗照新挑的重摆了


# ---------------------------------------------------------------- 设置页「删掉 ERP 账号」

def test_forgetting_the_erp_account_says_why_when_the_file_cannot_be_removed(settings_page, monkeypatch):
    from bll.erp_api import account

    def locked(*_a, **_k):
        raise PermissionError(13, "另一个程序正在使用此文件")

    monkeypatch.setattr(account, "forget", locked)
    said = settings_page._do_erp_forget()                                                  # noqa: SLF001
    assert said.startswith("没删掉：")
