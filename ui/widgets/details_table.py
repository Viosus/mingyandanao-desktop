"""「详细信息」那种表：列显示全、照 Windows 资源管理器的样子（2026-10-12，人性化改动第 8 条）。

用户原话（2026-10-11）：资源页「详细信息」列被截且难看（要照 Windows 资源管理器改）。

病根（离屏实测）：订单表 / 文件表只在**填表那一刻** `resizeColumnsToContents()`，之后切视图、换字号、换主题都不重算，
`mark_table` 又把每列封顶在 320px；首页那张「详细信息」更是从来没量过列宽——`defaultSectionSize=100`，合同号 /
单据号 / 客户名称在 100px 处被截。外加 `showGrid` 开着、格子 7px 内边距、表头 42 高、浅色主题隔行色与行色都是白。

这里只做三件事，**QTableWidget 的接口、表头原文、`item(r, c).text()`、RowMenu / SelectRows / ExtendedSelection 一个都不动**
（资源页、首页那一串用例照过）：
- 构造：`loader.mark_table(self)`（`zjRole="table"` 照旧，**不改 `mark_table` 本身**——核对页注释点名别改）之后把
  `maximumSectionSize` 放回 -1（只有 -1 Qt 真认），打上 `detailsStyle="true"` 让 `ui/styles/widgets/details_table.qss` 认得出；
  不画格线、不折行、隔行色、藏竖表头、行高 `T.px(30)`、表头最后一列拉伸、不高亮、左对齐、**先不开点击排序**
  （`setSortingEnabled` 会物理重排 item、打坏页面 `_order_rows[i]` 与 RowMenu 的下标映射；正确做法是发 `sort_requested(列)`
  接页面已有的 `_sort_key`，记成后续）。
- `set_key_columns(...)`：哪几列是「关键列」（列号或表头名）——它们封顶 `T.px(480)`，别的列封顶 `T.px(loader._MAX_COLUMN_W)`。
- `fit_columns()`：**自己用 QFontMetrics 量、不看可见性**。`sizeHintForColumn` 藏着时量全部行、露着时只量可见行，正是
  「填的时候量对了、露出来又不对」的机关。每列 `w = max(表头字宽 + pad + 4, 所有行字宽 + pad)`，`pad = 2·T.px(8) + 2`
  （QSS 里格子左右各 8px 内边距 + 两边 1px），最多扫 2000 行；最后一列由 stretch 管、不设；超出就横向滚
  （「显示全」的正解）。三处调用：填完表（页面调）、`showEvent`（切视图时 stack 翻页会发 Show）、
  `changeEvent(FontChange | StyleChange)`（换字号 / 换主题重抛光）——后者合并成一个 `QTimer.singleShot(0, …)`，
  用两参数写法（Win7 那套 PySide2 不认带上下文对象的三参数）。

- `set_number_columns(...)`（2026-10-21，借鉴黑湖科技调研那一批的「几处界面小改」）：哪几列装的是数量（「大小」这类），
  照资源管理器那样**格子与表头都右对齐**，一列数的个位上下对得齐。对齐交给委托在画的时候定（`_AlignDelegate`），
  页面重填多少遍都不用逐格去设；日期列照资源管理器留左对齐。

Win7：只用 Qt5.15 与 Qt6 都有的 API（`horizontalAdvance` 5.11 起有）。
测试 `tests/test_details_table_offscreen.py`。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QStyledItemDelegate, QTableWidget

from bll.widgets.theme import T
from ui.styles import loader
from ui.styles.loader import mark_table, refresh_style

#: 关键列（合同号 / 单据号 / 客户名称 / 文件名这类）最宽多宽（缩放前）；其余列封顶 `loader._MAX_COLUMN_W`
KEY_MAX_W = 480
#: 行高（缩放前）：固定行高撑节奏，格子不再靠内边距撑高
ROW_H = 30
#: 量列宽最多扫多少行（上千单时别为了量列宽把每一行的字都量一遍）
MAX_SCAN_ROWS = 2000


def _pad(table=None) -> int:
    """一格里字之外要留的宽：QSS `::item { padding: 0 8px }` 两边 + 委托自己画字时两边各留的
    `PM_FocusFrameHMargin + 1`（QStyledItemDelegate 的 textMargin，Fusion 下是 3）+ 两边各 1px。
    少算了这一截，列宽 = 字宽 + 16 时字照样被省略成「…」（2026-10-12 截图实见）。"""
    margin = 3
    if table is not None:
        try:
            from PySide6.QtWidgets import QStyle

            margin = int(table.style().pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin, None, table)) + 1
        except (AttributeError, RuntimeError, TypeError):
            margin = 3
    return 2 * T.px(8) + 2 * max(0, margin) + 2


class _AlignDelegate(QStyledItemDelegate):
    """装数量的那几列画成右对齐（列号现问表，表头名换了也跟着走）。"""

    def __init__(self, table: "DetailsTable") -> None:
        super().__init__(table)
        self._table = table

    def initStyleOption(self, option, index) -> None:  # noqa: N802 - Qt 的名字
        super().initStyleOption(option, index)
        try:
            right = index.column() in self._table.number_column_indexes()
        except RuntimeError:
            return              # 表已经拆了
        if right:
            option.displayAlignment = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter


class DetailsTable(QTableWidget):
    """照资源管理器「详细信息」的样子摆的表：列按内容量、关键列给得更宽、最后一列拉伸。"""

    def __init__(self, *args, **kwargs) -> None:
        # 先把自己的状态放好：mark_table 里的 polish 会发 StyleChange、走到 changeEvent
        self._key_columns: tuple = ()
        self._number_columns: tuple = ()
        self._fit_queued = False
        super().__init__(*args, **kwargs)
        mark_table(self)
        head = self.horizontalHeader()
        # mark_table 把每列封顶 320：这里放回去（只有 -1 Qt 真认），列宽由 fit_columns 自己封
        head.setMaximumSectionSize(-1)
        head.setStretchLastSection(True)
        head.setHighlightSections(False)
        head.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        head.setSectionsClickable(False)
        self.setProperty("detailsStyle", "true")
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setAlternatingRowColors(True)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(T.px(ROW_H))
        refresh_style(self)

    # ---------------------------------------------------------------- 列

    def set_key_columns(self, *columns) -> None:
        """哪几列是关键列（列号或表头名都认）：它们封顶 `KEY_MAX_W`，别的列封顶 `loader._MAX_COLUMN_W`。"""
        self._key_columns = tuple(columns)

    def set_number_columns(self, *columns) -> None:
        """哪几列装的是数量（列号或表头名都认）：格子与表头右对齐（见文件头）。"""
        self._number_columns = tuple(columns)
        if columns and not isinstance(self.itemDelegate(), _AlignDelegate):
            self.setItemDelegate(_AlignDelegate(self))
        self._align_headers()
        self.viewport().update()

    def number_column_indexes(self) -> set:
        """装数量的那几列此刻的列号（同 `key_column_indexes`，每次现算）。"""
        return self._indexes(self._number_columns)

    def _align_headers(self) -> None:
        numbers = self.number_column_indexes()
        for c in range(self.columnCount()):
            head = self.horizontalHeaderItem(c)
            if head is None:
                continue
            want = (Qt.AlignmentFlag.AlignRight if c in numbers else Qt.AlignmentFlag.AlignLeft)                 | Qt.AlignmentFlag.AlignVCenter
            head.setTextAlignment(want)

    def key_column_indexes(self) -> set:
        """关键列此刻的列号（表头名在填表之后才对得上，所以每次量的时候现算）。"""
        return self._indexes(self._key_columns)

    def _indexes(self, columns) -> set:
        out = set()
        for key in columns:
            if isinstance(key, int):
                out.add(key)
                continue
            for c in range(self.columnCount()):
                item = self.horizontalHeaderItem(c)
                if item is not None and item.text() == str(key):
                    out.add(c)
        return out

    def fit_columns(self) -> None:
        """按表头与每一格的字量列宽（不看可见性），关键列封 `KEY_MAX_W`、其余封 `loader._MAX_COLUMN_W`；
        最后一列由 stretch 管、不设。"""
        cols = self.columnCount()
        if cols <= 0:
            return
        if self._number_columns:
            # 表头是页面 setHorizontalHeaderLabels 现换的：每次量列宽时跟着摆一遍对齐
            self._align_headers()
        fm = QFontMetrics(self.font())
        hfm = QFontMetrics(self.horizontalHeader().font())
        pad = _pad(self)
        keys = self.key_column_indexes()
        rows = min(self.rowCount(), MAX_SCAN_ROWS)
        last = cols - 1 if self.horizontalHeader().stretchLastSection() else -1
        for c in range(cols):
            if c == last:
                continue
            head = self.horizontalHeaderItem(c)
            width = hfm.horizontalAdvance(head.text() if head is not None else "") + pad + 4
            for r in range(rows):
                item = self.item(r, c)
                if item is None:
                    continue
                text = item.text()
                if text:
                    width = max(width, fm.horizontalAdvance(text) + pad)
            cap = T.px(KEY_MAX_W) if c in keys else T.px(loader._MAX_COLUMN_W)
            width = min(width, cap)
            if self.columnWidth(c) != width:
                self.setColumnWidth(c, width)

    # ---------------------------------------------------------------- 什么时候重量

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        # 切视图时 QStackedWidget 翻页会发 Show：藏着填的表这时候再量一遍（字号可能早就换过了）
        self.fit_columns()

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._queue_fit()

    def _queue_fit(self) -> None:
        """换字号 / 换主题重抛光那一串 StyleChange 合并成一次：排到事件循环下一拍再量。"""
        if getattr(self, "_fit_queued", False):
            return
        self._fit_queued = True
        QTimer.singleShot(0, self._fit_later)

    def _fit_later(self) -> None:
        self._fit_queued = False
        try:
            self.fit_columns()
        except RuntimeError:
            return              # 表已经拆了
