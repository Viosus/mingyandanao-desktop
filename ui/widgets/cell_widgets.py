"""表格格子里的控件（下拉框这类）：摆进格子、给那一行留够高度、上下留空（2026-11-04）。

由来
----
用户 2026-11-04：「权限管理界面的岗位一栏的所有下拉栏都重叠了，每一行的行距拉开一点。系统性的改善此问题。」
离屏量过：`QTableWidget` 的行高缺省 30px，而下拉框按 base.qss 的 `min-height: 32px` 加上下内边距与边框是 42px；
`setCellWidget` 交给表格的代理（delegate）按格子的字区摆控件，格子比控件矮时 Qt 只会按控件的最小高度往下长——
每一个下拉都压在下一行上（标了 `mark_table` 的表还被 `::item { padding: 7px }` 再往下挤 7px）。
表格自带的 `resizeRowsToContents` 也救不全：它按控件的 sizeHint 定行高，没算那 7px，控件照样顶到下一行。
全仓同一个病的三处：权限管理「人员」表的「岗位」那一列、客户双端同步窗「可能是同一家」「两边不一样」两张表。

做法（只此一处）
----------------
- **往表格格子里放控件一律走 `put_cell_widget(table, row, col, widget)`**（`tests/test_cell_widgets.py` 扫着：`activity/` 与
  `ui/` 里 `setCellWidget` / `setIndexWidget` 只许出现在这份文件里）。连着放好几个时放完调一次 `fit_rows(table)`；
  不调也行，排到事件循环下一轮自己会算（测试要当场读行高就调）。
- 第一次放时给这张表换上 `_CellDelegate`，只改两件事：带控件的格子报「控件自然高度 + 上下各 `CELL_GAP_PX`」那么大
  （`resizeColumnsToContents` / `resizeRowsToContents` / 按内容的列都按它算）；控件按自己的自然高度摆在格子正中、左右各缩
  `CELL_GAP_PX`——不再被字区内边距往下挤，也不被拉得比自己高。画格子的那一半一个字没改。表格已经有自己的代理就不换，只定行高。
- 行高：表里有控件时**每一行一样高**（没有控件的那几行——人员表里管理员那一行——也一样，读起来是一张齐整的表），
  取「控件里最高的那个 + 上下留空」与这一行自己的字要的高度（折了行的长字）里大的；一个控件都没有了退回这张表原来的缺省行高。
  列宽：放过控件的那一列不比「控件的 sizeHint 宽 + 左右留空」窄（拖得动的列才管；按内容 / 拉伸的列 Qt 按代理报的尺寸自己定）。
  只动拖得动 / 定死的行（按内容的行 Qt 自己按代理定）。
- 换字号 / 换主题之后控件的高度会变：表格与视区上装一个事件过滤器，样式变了、表格露出来了、视区里加了控件、控件要重新排版时
  排一次重算（事件循环下一轮、几下并成一次；算出来跟现在一样就什么都不动，不会自己转圈）。

不管的
------
- 树（`QTreeWidget.setItemWidget`）：`QTreeView` 在 `uniformRowHeights` 关着时按控件的 sizeHint 自己定行高，不压行；
  收件箱页签那棵树就是这么摆的（`ui/widgets/inbox_panel._ChoiceCell` 自带上下 2px）。
- 列表（`QListWidget.setItemWidget`）：转换队列、核对框的文件清单各自按宽度给每一行定高（`convert_queue`、`check_drop_box`）。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRect, QSize, QTimer
from PySide6.QtWidgets import QHeaderView, QStyledItemDelegate, QTableWidget, QWidget

from bll.widgets.theme import T

#: 格子里的控件上下（左右）各留多少（基准 16px 字号下的像素，随字号走 `T.px`）
CELL_GAP_PX = 6

_FIXED_MODES = (QHeaderView.ResizeMode.Interactive, QHeaderView.ResizeMode.Fixed)
_REFIT_ON_TABLE = (QEvent.Type.StyleChange, QEvent.Type.FontChange, QEvent.Type.Show)
_REFIT_ON_VIEWPORT = (QEvent.Type.ChildAdded, QEvent.Type.LayoutRequest)


def cell_gap() -> int:
    """控件离格子上下（左右）边的空，像素（随字号缩放）。"""
    return T.px(CELL_GAP_PX)


def natural_height(widget: QWidget) -> int:
    """控件自己要的高度：sizeHint 与最小高度里大的，不超过它的最大高度。"""
    h = max(widget.sizeHint().height(), widget.minimumSizeHint().height(), widget.minimumHeight())
    return max(0, min(h, widget.maximumHeight()))


def natural_width(widget: QWidget) -> int:
    w = max(widget.sizeHint().width(), widget.minimumWidth())
    return max(0, min(w, widget.maximumWidth()))


class _CellDelegate(QStyledItemDelegate):
    """带控件的格子报「控件 + 留空」那么大，控件按自然高度摆在格子正中。没有控件的格子同 Qt 缺省那一个。"""

    def __init__(self, view: QTableWidget) -> None:
        super().__init__(view)
        self._view = view

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        hint = super().sizeHint(option, index)
        view = getattr(self, "_view", None)
        widget = view.indexWidget(index) if view is not None else None
        if widget is None:
            return hint
        gap = cell_gap()
        return QSize(max(hint.width(), natural_width(widget) + 2 * gap),
                     max(hint.height(), natural_height(widget) + 2 * gap))

    def updateEditorGeometry(self, editor, option, index) -> None:  # noqa: N802
        rect = option.rect
        gap = cell_gap()
        h = natural_height(editor)
        top = rect.top() + (rect.height() - h) // 2
        editor.setGeometry(QRect(rect.left() + gap, top, max(0, rect.width() - 2 * gap), h))


class _Fitter(QObject):
    """挂在一张表上：记着原来的缺省行高、放过控件的那几列；样式 / 控件一变排一次 `fit_rows`。"""

    def __init__(self, table: QTableWidget) -> None:
        super().__init__(table)
        self.setObjectName("cellWidgetFitter")
        self._table = table
        self.base = table.verticalHeader().defaultSectionSize()
        self.cols: set[int] = set()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._fit)
        table.installEventFilter(self)
        table.viewport().installEventFilter(self)

    def schedule(self) -> None:
        self._timer.start()

    def _fit(self) -> None:
        table = getattr(self, "_table", None)
        if table is None:
            return
        try:
            fit_rows(table)
        except RuntimeError:        # 表已经被 Qt 收掉了
            pass

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        table = getattr(self, "_table", None)
        if table is None:
            return False
        try:
            kind = event.type()
            if obj is table:
                if kind in _REFIT_ON_TABLE:
                    self.schedule()
            elif kind in _REFIT_ON_VIEWPORT and obj is table.viewport():
                self.schedule()
        except RuntimeError:
            pass
        return False


def _fitter_of(table: QTableWidget) -> _Fitter | None:
    # 只看直接的子对象；不用 findChild 的选项参数——Win7 那套 PySide2 的 findChild 不收它（2026-11-04 实测）
    return next((c for c in table.children() if isinstance(c, _Fitter)), None)


def _install(table: QTableWidget) -> _Fitter:
    fitter = _fitter_of(table)
    if fitter is not None:
        return fitter
    fitter = _Fitter(table)
    if type(table.itemDelegate()) is QStyledItemDelegate:      # Qt 缺省那一个才换；表格自己的代理留着
        table.setItemDelegate(_CellDelegate(table))
    return fitter


def put_cell_widget(table: QTableWidget, row: int, col: int, widget: QWidget) -> None:
    """往第 row 行第 col 列放一个控件（替掉那一格原来的控件）。行高 / 列宽排到下一轮算，要当场读就再调 `fit_rows`。"""
    fitter = _install(table)
    fitter.cols.add(int(col))
    table.setCellWidget(row, col, widget)
    fitter.schedule()


def fit_rows(table: QTableWidget) -> None:
    """按格子里的控件定行高与列宽（见文件头）。没放过控件的表什么都不动。"""
    fitter = _fitter_of(table)
    if fitter is None:
        return
    gap = cell_gap()
    rows = table.rowCount()
    tallest = 0
    widest: dict[int, int] = {}
    for col in sorted(fitter.cols):
        if col >= table.columnCount():
            continue
        for row in range(rows):
            widget = table.cellWidget(row, col)
            if widget is None:
                continue
            tallest = max(tallest, natural_height(widget))
            widest[col] = max(widest.get(col, 0), natural_width(widget))
    grid = 1 if table.showGrid() else 0        # 格线占一像素（`sizeHintForRow` / `visualRect` 都这么算）
    need = tallest + 2 * gap + grid if tallest else 0
    vh = table.verticalHeader()
    changed = False
    default = max(fitter.base, need)
    if vh.defaultSectionSize() != default:
        vh.setDefaultSectionSize(default)
        changed = True
    for row in range(rows):
        if vh.sectionResizeMode(row) not in _FIXED_MODES:
            continue
        want = max(need, table.sizeHintForRow(row)) if need else fitter.base
        if table.rowHeight(row) != want:
            table.setRowHeight(row, want)
            changed = True
    hh = table.horizontalHeader()
    for col, w in widest.items():
        if hh.sectionResizeMode(col) not in _FIXED_MODES:
            continue
        want = min(w + 2 * gap + grid, hh.maximumSectionSize())
        if table.columnWidth(col) < want:
            table.setColumnWidth(col, want)
            changed = True
    if changed or tallest:
        # 当场把控件摆到新的格子里（不然要等表格自己排到下一轮，这期间控件还停在老位置上、压着别的行）
        table.doItemsLayout()
    if changed:
        # 行加高了：「起码看得见三行」的最小高度跟着重算（改缺省行高 Qt 不发 sectionResized，`min_rows` 听不到）
        from ui.widgets.min_rows import refresh

        refresh(table)
