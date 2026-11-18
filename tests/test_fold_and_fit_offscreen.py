"""能收起来的几块、主窗口放得进一块矮屏幕（2026-11-17）。

用户原话：「现在云文件夹页面里面 ai 审单的预览功能不能折叠，导致页面拥挤，同样的问题在很多知识库和核对功能的界面里面
也存在，导致很多列表被遮挡、只露出一两行的情况。」

查下来是两件事叠在一起：
- 几块不能收：资源页「文件」页签下面的合同预览、核对页那一排核对框、知识库编辑小窗里的改法对比。现在各有一行能收的标题
  （`ui/widgets/fold_bar.FoldBar`）。
- **主窗口不许矮过 783px**（首页一排卡片保底），进一个文件夹（合同预览开着）更是 836——1366×768 的屏幕可用区只有 728，
  150% 缩放的笔记本 690 上下，窗口底下那截（各页列表的下半截、底栏）落在屏幕外面。现在任何一页都不超过 `_WINDOW_MAX_MIN`。
离屏、临时库，零模型。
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
from PySide6.QtCore import QMimeData, QPoint, Qt  # noqa: E402
from PySide6.QtGui import QDragEnterEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.inbox_builders import add_file, add_material, add_order  # noqa: E402

_app = QApplication.instance() or QApplication([])

#: 主窗口最矮能到多高的上限（150% 缩放的 1920×1080 笔记本，扣掉任务栏约 688 可用）
_WINDOW_MAX_MIN = 688


def _settle(n: int = 6) -> None:
    for _ in range(n):
        _app.processEvents()


# ---------------------------------------------------------------- 那一行标题

def test_fold_bar_toggles_and_says_only_its_name() -> None:
    from ui.widgets.fold_bar import FoldBar

    bar = FoldBar("核对框")
    got = []
    bar.fold_toggled.connect(got.append)
    assert not bar.folded()
    bar.click()
    assert bar.folded() and got == [True]
    bar.set_folded(False)                    # 程序摆：不发信号
    assert not bar.folded() and got == [True]
    assert bar.toolTip() == bar.accessibleName() == "核对框", "悬停与读屏名只有名字（铁律 12）"
    bar.set_folded(True)
    narrow = bar.sizeHint().width()
    bar.set_summary("核对框 1：2 份")
    assert bar.sizeHint().width() > narrow, "收着时后面那一格数据要占地方"
    bar.deleteLater()


def test_dragging_a_file_over_a_folded_bar_opens_it() -> None:
    from ui.widgets.fold_bar import FoldBar

    bar = FoldBar("核对框", folded=True)
    got = []
    bar.fold_toggled.connect(got.append)
    mime = QMimeData()
    mime.setText("x")
    ev = QDragEnterEvent(QPoint(4, 4), Qt.DropAction.CopyAction, mime, Qt.MouseButton.NoButton,
                         Qt.KeyboardModifier.NoModifier)
    bar.dragEnterEvent(ev)
    assert not bar.folded() and got == [False]
    assert not ev.isAccepted(), "文件不放在标题上"
    bar.deleteLater()


def test_folds_are_remembered_in_ui_yaml() -> None:
    from bll.config import load_ui_config
    from ui.widgets import fold_bar

    assert fold_bar.remembered("zz.test", default=True) is True
    fold_bar.remember("zz.test", False)
    assert fold_bar.remembered("zz.test", default=True) is False
    assert load_ui_config()["folds"]["zz.test"] is False


# ---------------------------------------------------------------- 合同预览

@pytest.fixture
def page(monkeypatch, tmp_path):
    from activity import inbox_board
    from bll.store import db as db_mod

    db_path = str(tmp_path / "fold_page.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    conn = real(db_path)
    oid = add_order(conn, order_no="JX-A", project="歇甲庄")
    fid = add_file(conn, oid, "A料单.xls", doc_kind="material_list")
    add_material(conn, oid, fid, [("6钢+12A+6钢", 1200, 800), ("8钢", 500, 400)])
    conn.close()
    monkeypatch.setattr(inbox_board, "AUTO", False)
    from activity.orders_activity import OrdersActivity

    p = OrdersActivity()
    p._exec_dialogs = False          # noqa: SLF001
    p._confirm_dialogs = False       # noqa: SLF001
    p.oid = oid
    p.resize(1200, 820)
    p.show()
    yield p
    p.inbox_board.shutdown()
    p.contract_drafts.shutdown()
    p.deleteLater()
    _app.processEvents()


def _open(page) -> None:
    page.refresh()
    page.enter_folder(page.oid)
    _settle()
    page._preview_build(force=True)        # noqa: SLF001
    _settle()


def test_the_contract_preview_folds_and_gives_the_files_the_room(page) -> None:
    from ui.widgets import fold_bar

    _open(page)
    view = page._preview_view              # noqa: SLF001
    split = page._files_split              # noqa: SLF001
    assert view.isVisible() and not view._fold.folded()
    open_files, open_preview = split.sizes()
    view._fold.click()                     # noqa: SLF001 - 人点那一行标题
    _settle()
    assert view._fold.folded()
    assert view._table.isHidden() and view._layout_box.isHidden()   # noqa: SLF001
    folded_files, folded_preview = split.sizes()
    assert folded_files > open_files and folded_preview < open_preview
    assert folded_preview <= view._fold.sizeHint().height() + 40      # noqa: SLF001 - 只剩那一行
    assert fold_bar.remembered("orders.preview") is True
    view._fold.click()                     # noqa: SLF001
    _settle()
    assert not view._fold.folded() and not view._table.isHidden()          # noqa: SLF001
    back_files, back_preview = split.sizes()
    assert abs(back_files - open_files) <= 4 and abs(back_preview - open_preview) <= 4, "展开时摆回收起之前那样"
    assert fold_bar.remembered("orders.preview") is False


def test_a_remembered_fold_is_kept_on_the_next_page(page, monkeypatch) -> None:
    from ui.widgets import fold_bar

    fold_bar.remember("orders.preview", True)
    from activity.orders_activity import OrdersActivity

    other = OrdersActivity()
    try:
        assert other._preview_view._fold.folded()          # noqa: SLF001
    finally:
        other.inbox_board.shutdown()
        other.contract_drafts.shutdown()
        other.deleteLater()
        fold_bar.remember("orders.preview", False)


def test_save_button_stays_hidden_while_folded(page) -> None:
    _open(page)
    view = page._preview_view              # noqa: SLF001
    view.set_folded(True)
    view.set_save_visible(True)
    assert view._save_btn.isHidden()       # noqa: SLF001
    view.set_folded(False)
    assert not view._save_btn.isHidden()   # noqa: SLF001
    view.set_save_visible(False)
    view.set_folded(True)
    view.set_folded(False)
    assert view._save_btn.isHidden(), "页面说不摆的，展开时也不摆回来"   # noqa: SLF001


# ---------------------------------------------------------------- 核对框

@pytest.fixture
def check_page(tmp_path):
    from activity.check_activity import CheckActivity

    p = CheckActivity()
    p.set_auto_box_check(False)
    p.resize(1200, 700)
    p.show()
    _settle()
    yield p
    p.stop_workers()
    p.deleteLater()
    _app.processEvents()


def test_the_box_row_folds_only_when_it_holds_files(check_page, tmp_path) -> None:
    page = check_page
    bar, area = page._boxes_fold, page._box_area   # noqa: SLF001
    assert bar.isHidden() and not area.isHidden(), "空着的框是放文件的地方：不摆收的那一行"
    a = tmp_path / "a.txt"
    a.write_text("一", encoding="utf-8")
    b = tmp_path / "b.txt"
    b.write_text("二", encoding="utf-8")
    page._boxes[0].add_paths([str(a)])             # noqa: SLF001
    page._boxes[1].add_paths([str(b)])             # noqa: SLF001
    _settle()
    assert not bar.isHidden() and not bar.folded()
    bar.click()
    _settle()
    assert area.isHidden() and bar.folded()
    assert bar._summary == "核对框 1：1 份　核对框 2：1 份"   # noqa: SLF001 - 收着时后面写各框几份（数据）
    page.add_box()                                 # 人点「增加核对框」：展开
    _settle()
    assert not area.isHidden() and not bar.folded()
    bar.click()
    _settle()
    for box in page._boxes:                        # noqa: SLF001
        box.clear_files()
    _settle()
    assert bar.isHidden() and not area.isHidden(), "框全空了自己展开"


# ---------------------------------------------------------------- 主窗口放得进矮屏幕

def test_the_main_window_fits_a_short_screen_on_every_page(monkeypatch, tmp_path) -> None:
    """每一页、连同进了文件夹（合同预览开着）的资源页，主窗口最矮都不超过 `_WINDOW_MAX_MIN`。"""
    from activity import inbox_board
    from activity.main_window import MainWindow
    from bll.store import db as db_mod

    db_path = str(tmp_path / "fit.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    conn = real(db_path)
    oid = add_order(conn, order_no="JX-A", project="歇甲庄")
    fid = add_file(conn, oid, "A料单.xls", doc_kind="material_list")
    add_material(conn, oid, fid, [("6钢+12A+6钢", 1200, 800)])
    conn.close()
    monkeypatch.setattr(inbox_board, "AUTO", False)
    win = MainWindow()
    win.resize(1366, 600)
    win.show()
    _settle()
    try:
        worst = {}
        for key in list(win._pages):               # noqa: SLF001
            win._go(key)                           # noqa: SLF001
            _settle(3)
            worst[key] = win.minimumSizeHint().height()
        orders = win._pages["orders"]              # noqa: SLF001
        win._go("orders")                          # noqa: SLF001
        orders.refresh()
        orders.enter_folder(oid)
        _settle()
        orders._preview_build(force=True)          # noqa: SLF001
        _settle()
        assert orders._preview_view.isVisible()    # noqa: SLF001
        worst["orders(folder)"] = win.minimumSizeHint().height()
        too_tall = {k: v for k, v in worst.items() if v > _WINDOW_MAX_MIN}
        assert not too_tall, f"这几页把主窗口撑得比屏幕高：{too_tall}"
    finally:
        win.close()
        _settle()
