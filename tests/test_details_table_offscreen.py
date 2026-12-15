"""「详细信息」那种表（`ui/widgets/details_table.DetailsTable`，2026-10-12 人性化改动第 8 条）。

用户原话（2026-10-11）：资源页「详细信息」列被截且难看（要照 Windows 资源管理器改）。锁的是**意图**：
- 藏着填的表露出来之后列是按内容量过的（原先只在填表那一刻 `resizeColumnsToContents()`，之后切视图、换字号都不重算），
  关键列（合同号 / 客户名称这类）给到 480、别的列封 320，`visualItemRect` 不截字；
- 字号换了（FontChange）不重填也重算；藏起来再露出来也重算；
- `mark_table` 照旧打了 `zjRole="table"`，但 320 的封顶放回 -1、`detailsStyle="true"`、不画格线、不折行、行高 30；
- 资源页的订单表 / 文件表 / 更改记录与首页那张表都是它，关键列对得上；
- QSS 登记进 loader、`base.qss` 的隔行色用 `table.rowAlt`（13 张 zjRole 表都受益）。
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

from PySide6.QtGui import QFont, QFontMetrics  # noqa: E402
from PySide6.QtWidgets import QApplication, QTableWidget, QTableWidgetItem  # noqa: E402

from bll.widgets import theme  # noqa: E402
from bll.widgets.theme import T  # noqa: E402
from ui.styles import loader  # noqa: E402
from ui.widgets.details_table import KEY_MAX_W, ROW_H, DetailsTable, _pad  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])

#: 比 100px（首页那张表原先的 defaultSectionSize）宽得多、又在 480 的关键列上限之内的两个值
LONG_NO = "20260814051-1-ABCDEFGHIJ"              # 24 个字符的合同号（约 290px）
LONG_NAME = "青岛锦绣前程玻璃有限责任公司二厂"      # 16 个字的客户名（约 220px；字号放大之后仍不到 480）


def _settle(n: int = 4) -> None:
    for _ in range(n):
        _app.processEvents()


def _table(rows: int = 3) -> DetailsTable:
    t = DetailsTable(0, 4)
    t.setHorizontalHeaderLabels(["合同号", "客户名称", "状态", "备注"])
    t.set_key_columns(0, "客户名称")
    t.setRowCount(rows)
    for r in range(rows):
        for c, text in enumerate((LONG_NO, LONG_NAME, "已核对", "x" * 200)):
            t.setItem(r, c, QTableWidgetItem(text))
    return t


def _text_w(table: QTableWidget, r: int, c: int) -> int:
    return QFontMetrics(table.font()).horizontalAdvance(table.item(r, c).text())


@pytest.fixture(autouse=True)
def _scale_back():
    theme.set_font_scale(1.0)
    yield
    theme.set_font_scale(1.0)


# ---------------------------------------------------------------- 构造

def test_construction_marks_the_table_and_lifts_the_320_cap() -> None:
    t = DetailsTable(0, 2)
    assert t.property("zjRole") == "table", "mark_table 照旧（样式与核对页那张同一族）"
    assert t.property("detailsStyle") == "true"
    # setMaximumSectionSize(-1) = 放回 Qt 的缺省上限（1048575），取回来的不是 -1；判的是「不再封在 320」
    assert t.horizontalHeader().maximumSectionSize() > T.px(KEY_MAX_W), \
        "mark_table 的 320 封顶要放回去，列宽由 fit_columns 自己封"
    assert not t.showGrid() and not t.wordWrap() and t.alternatingRowColors()
    assert t.verticalHeader().isHidden()
    assert t.verticalHeader().defaultSectionSize() == T.px(ROW_H)
    head = t.horizontalHeader()
    assert head.stretchLastSection() and not head.highlightSections() and not head.sectionsClickable()


def test_installing_the_row_menu_keeps_extended_selection() -> None:
    from ui.widgets.table_menu import install_row_menu

    t = _table()
    install_row_menu(t, kind="order", row_getter=lambda i: None)
    assert t.selectionMode() == QTableWidget.SelectionMode.ExtendedSelection


# ---------------------------------------------------------------- 列宽

def test_a_table_filled_while_hidden_fits_its_columns_when_shown() -> None:
    """藏着填（切视图之前那一页在 QStackedWidget 底下）、露出来之后关键列宽 ≥ 字宽 + pad，格子不截字。"""
    t = _table()
    t.fit_columns()                       # 页面填完表调的那一下
    t.resize(1200, 300)
    t.show()
    _settle()
    pad = _pad()
    for c in (0, 1):
        assert t.columnWidth(c) >= _text_w(t, 0, c) + pad, (c, t.columnWidth(c), _text_w(t, 0, c))
        assert t.visualItemRect(t.item(0, c)).width() >= _text_w(t, 0, c) + pad
    t.close()


def test_fitted_columns_are_at_least_what_qt_itself_would_give_a_visible_table() -> None:
    """量出来的列宽不许比 Qt 自己对**露着的**表量出来的窄（`sizeHintForColumn` 走委托的 sizeHint，
    含 QSS 内边距与委托的 textMargin）——否则字照样被省略成「…」（2026-10-12 截图实见：pad 少算了委托那 3px）。
    真样式表、真字号 1.15（用户机器那一档）。"""
    theme.set_font_scale(1.15)
    t = _table()
    t.setStyleSheet(loader.load_app_stylesheet())
    t.setItem(0, 0, QTableWidgetItem("JX-DEMO-01"))
    t.setItem(0, 1, QTableWidgetItem("演示客户甲"))
    t.resize(1600, 300)
    t.show()
    _settle()
    for c in (0, 1, 2):
        assert t.columnWidth(c) >= t.sizeHintForColumn(c), (c, t.columnWidth(c), t.sizeHintForColumn(c))
    assert _pad(t) >= 2 * T.px(8) + 2 * 3 + 2, "pad 要含委托两边各 PM_FocusFrameHMargin + 1"
    t.close()


def test_key_columns_may_reach_480_and_the_rest_stop_at_320() -> None:
    t = _table()
    t.setItem(0, 0, QTableWidgetItem("X" * 400))
    t.setItem(0, 2, QTableWidgetItem("Y" * 400))
    t.fit_columns()
    assert t.columnWidth(0) == T.px(KEY_MAX_W), "关键列封 480"
    assert t.columnWidth(2) == T.px(loader._MAX_COLUMN_W), "非关键列封 320（loader 那一份数）"
    assert t.key_column_indexes() == {0, 1}, "按列号与按表头名都认"


def test_a_font_change_refits_without_refilling() -> None:
    """换字号（设置页重抛光发 FontChange）不重填也重算：列宽跟着新字宽走。"""
    t = _table()
    t.resize(1200, 300)
    t.show()
    _settle()
    before = t.columnWidth(1)
    big = QFont(t.font())
    big.setPixelSize(max(12, t.font().pixelSize() if t.font().pixelSize() > 0 else 14) + 10)
    t.setFont(big)                         # FontChange → 排到下一拍再量
    _settle()
    assert t.columnWidth(1) > before
    assert t.columnWidth(1) >= _text_w(t, 0, 1) + _pad()
    t.close()


def test_hide_and_show_refits() -> None:
    t = _table()
    t.resize(1200, 300)
    t.show()
    _settle()
    t.hide()
    t.setColumnWidth(0, 50)                # 有人把它弄窄了（切视图之后字号换过那种）
    t.show()
    _settle()
    assert t.columnWidth(0) >= _text_w(t, 0, 0) + _pad()
    t.close()


def test_the_last_column_is_left_to_the_stretch() -> None:
    t = _table()
    t.resize(1200, 300)
    t.show()
    _settle()
    t.fit_columns()
    total = sum(t.columnWidth(c) for c in range(t.columnCount()))
    assert total >= t.viewport().width() - 2, "最后一列拉伸把表铺满"
    assert t.columnWidth(3) > T.px(loader._MAX_COLUMN_W) or total <= t.viewport().width() + 2
    t.close()


def test_a_bigger_font_scale_gives_bigger_caps() -> None:
    theme.set_font_scale(1.3)
    t = _table()
    t.setItem(0, 0, QTableWidgetItem("X" * 400))
    t.fit_columns()
    assert t.columnWidth(0) == T.px(KEY_MAX_W) == round(KEY_MAX_W * 1.3)


# ---------------------------------------------------------------- 三张表都是它

def test_the_resources_and_home_tables_are_details_tables(monkeypatch, tmp_path) -> None:
    from activity.home_activity import HomeActivity
    from tests.probes_pages import rows_table
    from tests.test_resources_page_offscreen import _page

    orders, _ids, _db = _page(monkeypatch, tmp_path)
    home = HomeActivity()
    try:
        assert isinstance(orders._orders_table, DetailsTable)        # noqa: SLF001
        assert isinstance(orders._files_table, DetailsTable)         # noqa: SLF001
        assert isinstance(orders._log_table, DetailsTable)           # noqa: SLF001
        assert orders._orders_table.key_column_indexes() == {0, 1}     # noqa: SLF001 - 订单号 / 客户名称
        assert orders._files_table.key_column_indexes() == {0, 4}      # noqa: SLF001 - 文件名 / 所属订单
        heads = [orders._orders_table.horizontalHeaderItem(c).text() for c in (0, 1)]      # noqa: SLF001
        assert heads == ["订单号", "客户名称"]
        heads = [orders._files_table.horizontalHeaderItem(c).text() for c in (0, 4)]       # noqa: SLF001
        assert heads == ["文件名", "所属订单"]
        home.bind_folder_feed(orders.folder_feed())
        home.refresh()
        table = rows_table(home)
        assert isinstance(table, DetailsTable)
        assert table.key_column_indexes() == {0, 1}                  # 订单号 / 客户名称
        # 真数据：订单号那一列的宽 ≥ 最长那一格的字宽 + pad（原先 defaultSectionSize=100 在 100px 处被截）
        if table.rowCount():
            longest = max(QFontMetrics(table.font()).horizontalAdvance(table.item(r, 0).text())
                          for r in range(table.rowCount()))
            assert table.columnWidth(0) >= longest + _pad()
    finally:
        home.close()
        home.deleteLater()
        orders.close()
        _settle()


def test_number_columns_are_drawn_right_aligned_with_their_header() -> None:
    """装数量的列（「大小」）照资源管理器右对齐：格子按委托画、表头跟着（2026-10-21）。"""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QStyleOptionViewItem

    t = DetailsTable(0, 3)
    t.setHorizontalHeaderLabels(["文件名", "大小", "登记时间"])
    t.set_number_columns("大小")
    t.setRowCount(2)
    for r, (name, size) in enumerate((("合同.xls", "12.3 KB"), ("料单.xlsx", "1.2 MB"))):
        t.setItem(r, 0, QTableWidgetItem(name))
        t.setItem(r, 1, QTableWidgetItem(size))
        t.setItem(r, 2, QTableWidgetItem("10月21日"))
    try:
        assert t.number_column_indexes() == {1}
        right = Qt.AlignmentFlag.AlignRight
        for c, want in ((0, False), (1, True), (2, False)):
            opt = QStyleOptionViewItem()
            t.itemDelegate().initStyleOption(opt, t.model().index(0, c))
            assert bool(opt.displayAlignment & right) is want, c
        head = Qt.AlignmentFlag(t.horizontalHeaderItem(1).textAlignment())
        assert head & right
        assert not (Qt.AlignmentFlag(t.horizontalHeaderItem(0).textAlignment()) & right)
        # 页面重换表头（setHorizontalHeaderLabels）之后量一次列宽，表头对齐跟着回来
        t.setHorizontalHeaderLabels(["文件名", "大小", "登记时间"])
        t.fit_columns()
        assert Qt.AlignmentFlag(t.horizontalHeaderItem(1).textAlignment()) & right
    finally:
        t.deleteLater()
        _settle()


def test_the_resource_file_tables_right_align_their_size_column(monkeypatch, tmp_path) -> None:
    from tests.test_resources_page_offscreen import _page

    orders, _ids, _db = _page(monkeypatch, tmp_path)
    try:
        assert orders._files_table.number_column_indexes() == {3}    # noqa: SLF001 - 「大小」
        assert orders._final_table.number_column_indexes() == {1}    # noqa: SLF001 - 已制合同的「大小」
    finally:
        orders.close()
        _settle()


# ---------------------------------------------------------------- 样式登记

def test_the_stylesheet_is_registered_and_base_uses_the_alt_row_token() -> None:
    assert "details_table" in loader.WIDGET_STYLES
    assert (ROOT / "ui" / "styles" / "widgets" / "details_table.qss").is_file()
    qss = loader.load_widget_stylesheet("details_table")
    assert 'QTableWidget[detailsStyle="true"]' in qss and "@{" not in qss
    base = (ROOT / "ui" / "styles" / "base.qss").read_text(encoding="utf-8")
    block = base[base.index('QTableWidget[zjRole="table"] {'):]
    block = block[:block.index("\n}")]
    assert "alternate-background-color: @{table.rowAlt}" in block
    assert "alternate-background-color: @{bg.panel}" not in block


@every_row("mode", ["light", "dark"])
def test_alternating_rows_are_really_two_colours(mode: str) -> None:
    """真拿样式表铺一次、读像素：第 0 行与第 1 行的底色不一样（浅色主题原先两行都是白）。"""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QColor

    old = theme.current_mode()
    theme.set_mode(mode)
    try:
        t = _table(rows=2)
        t.setStyleSheet(loader.load_app_stylesheet())
        t.resize(1600, 200)
        t.show()
        _settle()
        img = t.viewport().grab().toImage()
        # 「状态」那一格右边贴着格边的那个像素（字靠左、右边是空的）；x 夹在图里，别采到图外（图外是无效色）
        r0 = t.visualItemRect(t.item(0, 2))
        r1 = t.visualItemRect(t.item(1, 2))
        x = min(r0.right() - 2, img.width() - 2)
        p0 = img.pixelColor(QPoint(x, r0.center().y()))
        p1 = img.pixelColor(QPoint(x, r1.center().y()))
        assert p0 != p1, (mode, p0.name(), p1.name())
        tokens = theme.tokens(mode)
        assert {p0.name().lower(), p1.name().lower()} == {QColor(tokens["table.row"]).name().lower(),
                                                          QColor(tokens["table.rowAlt"]).name().lower()}
        t.close()
    finally:
        theme.set_mode(old)
