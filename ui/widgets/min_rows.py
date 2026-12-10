"""显示栏位（表格、列表、树）与多行文本框的大小下限：**起码看得见三行**（2026-12-04）。

由来
----
用户 2026-12-04：「录进erp界面的明细和工序两栏实在太窄，连一行都没有完整显示，你需要写进配置文件，每次做这种显示栏位或者文本框
必须有一个大小下限，起码需要能显示三行。」（铁律 13，写在 CLAUDE.md。）离屏套真样式表量过（1000×660 的录单窗）：
- 明细、工序两张表都只有 80 像素高：表头 39、一行 55（格子里的下拉 42 + 上下留空），表身 41 像素连一行都摆不下。表格放在能滚的区里，
  滚动区按每个控件的最小高度排，`QTableWidget` 自己的最小高度只有表头那么点，几块一挤就挤没了。
- 「加工要求」框代码里写着 `setMinimumHeight(150)`，量出来却是 42 像素：base.qss 给 `QTextEdit, QPlainTextEdit` 写了
  `min-height: 32px`，**Qt 每次套样式（polish）都会把样式表里的 min-height 设成控件的最小高度，盖掉代码里设的那个**——
  全应用的多行框都只剩一行高，代码里设多大都没用。

做法（只此一处）
----------------
- **表格、列表、树一律 `keep_rows(view)`，多行文本框一律 `keep_lines(edit)`**（`tests/test_min_rows.py` 扫着：`activity/` 与 `ui/`
  里建这几种控件的地方要在同一份文件里交给它们；2026-12-04 以前的那一批记在那份测试的名单里，只许变短）。
- 最小高度 = 边框 + 表头（露着的话）+ 行数 × 行高 + 横向滚动条（会出来的话，留着它三行照样看得全）；多行框 = 框的边与内边距 +
  行数 × 行距 + 文档上下的留白。行高取表格缺省行高与前几行实际行高里大的（格子里放了下拉的表，`cell_widgets.fit_rows` 会把行加高）。
- **样式一变就重算一次**：控件上装一个事件过滤器，套样式（Polish / StyleChange）、换字号、露出来、行高变了、行数变了时排到事件循环
  下一轮再设（排在 Qt 套完样式之后，样式表的 min-height 盖不回来；算出来一样就不动，不会自己转圈）。
- 行数可以给多（「加工要求」那一格原先的意思是六七行）；给少于三一律按三。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QTimer, Qt
from PySide6.QtWidgets import QAbstractItemView, QPlainTextEdit, QTableView, QTextEdit, QTreeView, QWidget

from bll.widgets.theme import T

#: 显示栏位、文本框起码看得见几行（铁律 13）
MIN_ROWS = 3

_REAPPLY = (QEvent.Type.Polish, QEvent.Type.StyleChange, QEvent.Type.FontChange, QEvent.Type.Show,
            QEvent.Type.PolishRequest)


def _rows_wanted(rows) -> int:
    try:
        return max(MIN_ROWS, int(rows))
    except (TypeError, ValueError):
        return MIN_ROWS


def _row_height(view: QAbstractItemView, rows: int) -> int:
    """一行多高：表格取缺省行高与前几行实际行高里大的；列表 / 树取第一行要的高度，空着按字高估。"""
    if isinstance(view, QTableView):
        h = view.verticalHeader().defaultSectionSize()
        model = view.model()
        count = model.rowCount() if model is not None else 0
        for r in range(min(rows, count)):
            if not view.isRowHidden(r):
                h = max(h, view.rowHeight(r))
        return h
    model = view.model()
    if model is not None and model.rowCount() > 0:
        hint = view.sizeHintForRow(0)
        if hint > 0:
            return hint
    return view.fontMetrics().height() + 2 * T.px(4)


def _header_height(view: QAbstractItemView) -> int:
    header = None
    if isinstance(view, QTableView):
        header = view.horizontalHeader()
    elif isinstance(view, QTreeView):
        header = view.header()
    if header is None or header.isHidden():
        return 0
    return max(header.height(), header.sizeHint().height())


def rows_height(view: QAbstractItemView, rows: int = MIN_ROWS) -> int:
    """这个栏位摆得下 `rows` 行要多高（像素）。"""
    rows = _rows_wanted(rows)
    h = 2 * view.frameWidth() + _header_height(view) + rows * _row_height(view, rows)
    if view.horizontalScrollBarPolicy() != Qt.ScrollBarPolicy.ScrollBarAlwaysOff:
        h += view.horizontalScrollBar().sizeHint().height()
    return h


def lines_height(edit: QWidget, lines: int = MIN_ROWS) -> int:
    """这个多行框摆得下 `lines` 行字要多高（像素）。框的边与内边距：露出来了按实际量（框高减去视区高），没露出来按边框加 QSS 的内边距估。"""
    lines = _rows_wanted(lines)
    line = edit.fontMetrics().lineSpacing()
    doc = edit.document()
    margin = int(round(doc.documentMargin())) if doc is not None else 4
    viewport = edit.viewport()
    if edit.isVisible() and viewport is not None and viewport.height() > 0 and edit.height() > viewport.height():
        chrome = edit.height() - viewport.height()
    else:
        cm = edit.contentsMargins()
        chrome = 2 * edit.frameWidth() + cm.top() + cm.bottom() + 2 * T.px(4)
    return chrome + lines * line + 2 * margin


class _Keeper(QObject):
    """挂在一个控件上：记着要几行；样式 / 字号 / 行高 / 行数一变排一次重设最小高度。"""

    def __init__(self, widget: QWidget, rows: int, measure) -> None:
        super().__init__(widget)
        self.setObjectName("minRowsKeeper")
        self._widget = widget
        self.rows = rows
        self._measure = measure
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self.apply)
        widget.installEventFilter(self)

    def schedule(self, *_args) -> None:
        self._timer.start()

    def apply(self) -> None:
        widget = getattr(self, "_widget", None)
        if widget is None:
            return
        try:
            want = self._measure(widget, self.rows)
            if widget.minimumHeight() != want:
                widget.setMinimumHeight(want)
        except RuntimeError:        # 控件已经被 Qt 收掉了
            pass

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        try:
            if obj is getattr(self, "_widget", None) and event.type() in _REAPPLY:
                self.schedule()
        except RuntimeError:
            pass
        return False


def _keeper_of(widget: QWidget) -> _Keeper | None:
    # 只看直接的子对象（Win7 那套 PySide2 的 findChild 不收选项参数，同 `cell_widgets._fitter_of`）
    return next((c for c in widget.children() if isinstance(c, _Keeper)), None)


def refresh(widget: QWidget) -> None:
    """行高在别处变了（`cell_widgets.fit_rows` 改缺省行高不发 sectionResized）：交给过 `keep_rows` 的排一次重设，没交过的什么都不做。"""
    keeper = _keeper_of(widget)
    if keeper is not None:
        keeper.schedule()


def keep_rows(view: QAbstractItemView, rows: int = MIN_ROWS) -> None:
    """表格、列表、树起码看得见 `rows` 行（不少于三行）：现在设一次，之后样式、字号、行高、行数一变自己重设。"""
    keeper = _keeper_of(view)
    if keeper is None:
        keeper = _Keeper(view, _rows_wanted(rows), rows_height)
        if isinstance(view, QTableView):
            view.verticalHeader().sectionResized.connect(keeper.schedule)
            view.verticalHeader().sectionCountChanged.connect(keeper.schedule)
        model = view.model()
        if model is not None:
            model.rowsInserted.connect(keeper.schedule)
            model.modelReset.connect(keeper.schedule)
            model.layoutChanged.connect(keeper.schedule)
    else:
        keeper.rows = _rows_wanted(rows)
    keeper.apply()
    keeper.schedule()


def keep_lines(edit: QPlainTextEdit | QTextEdit, lines: int = MIN_ROWS) -> None:
    """多行文本框起码看得见 `lines` 行字（不少于三行），样式表的 min-height 盖不掉（见文件头）。"""
    keeper = _keeper_of(edit)
    if keeper is None:
        keeper = _Keeper(edit, _rows_wanted(lines), lines_height)
    else:
        keeper.rows = _rows_wanted(lines)
    keeper.apply()
    keeper.schedule()
