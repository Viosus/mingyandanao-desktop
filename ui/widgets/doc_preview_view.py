"""资源页「文件」页签下面那张合同预览（2026-11-04，业务在 `bll/inbox/doc_preview.py`）。

用户原话：「点进云文件夹的时候第一时间会看到所有的文件，在所有文件的下面会出现一张根据已有信息做的合同，合同上空着的
格子标红，用户可以自行往合同里面填字。虽然默认的是用合同格式预览，用户也需要能用其他的格式预览。」

摆法
----
- 上面一排：版式下拉（缺省加工承揽合同，另有不附明细的、订单、对账单两种）、表多于一张时的表名（合同 + 明细）、转圈、
  一格数据（「空着 N 格」）、「存进本单」。
- 下面一张表照模板的样子摆（合并格、列宽行高、粗体对齐字号同 Excel 页那一份读法）。空着、人能在这儿填的格子铺淡红底
  （`state.errorSoft`，画的是格子的底，不是字——铁律 5 / 12 都不在射程里）；双击（或 F2）就能填：编辑框里先放这一格现在的值，
  「加工要求」整栏是多行框，提货方式是三选一。程序算的格子（面积、金额、合计）不能填。
- **这里一件业务都不做**：填完交 `edited(那一格认谁, 字)` 出去，存库、重拼由页面在后台办，拼回来再 `show_preview` 一次
  （滚动位置与当前格留着）。

铁律 12：界面上只有名字（下拉项、键、表名）与数据（格子里的字、「空着 N 格」那一格、没拼成的原因）。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QStyledItemDelegate,
    QTabBar,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bll.inbox import doc_preview as dp
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role
from ui.widgets.busy_spinner import BusySpinner
from ui.widgets.line_icons import token_color
from ui.widgets.tips import item_data_tip

#: 格子上挂着的那一份 `doc_preview.Cell`
CELL_ROLE = Qt.ItemDataRole.UserRole + 41
_ALIGN = {"left": Qt.AlignmentFlag.AlignLeft, "center": Qt.AlignmentFlag.AlignHCenter,
          "right": Qt.AlignmentFlag.AlignRight}
#: 「加工要求」那种多行框至少多高（像素，随字号缩放）
_MULTILINE_MIN_PX = 140


class _Delegate(QStyledItemDelegate):
    """填一格：编辑框里先放这一格现在的值（不是格子里连着标签的整句）；交上来的字由视图交出去，不直接写进表格。"""

    def __init__(self, view: "DocPreviewView") -> None:
        super().__init__(view)
        self._view = view

    def createEditor(self, parent, option, index):  # noqa: N802
        cell = index.data(CELL_ROLE)
        if cell is None or not getattr(cell, "editable", False):
            return None
        if cell.choices:
            box = QComboBox(parent)
            box.addItems(list(cell.choices))
            # 挑了一项就算填完（不用再点别处）
            box.activated.connect(lambda _i, b=box: (self.commitData.emit(b), self.closeEditor.emit(b)))
            return box
        if cell.multiline:
            edit = QPlainTextEdit(parent)
            edit.setObjectName("docPreviewEditor")
            return edit
        edit = QLineEdit(parent)
        edit.setObjectName("docPreviewEditor")
        return edit

    def setEditorData(self, editor, index) -> None:  # noqa: N802
        cell = index.data(CELL_ROLE)
        text = str(getattr(cell, "edit", "") or "")
        if isinstance(editor, QComboBox):
            i = editor.findText(text)
            editor.setCurrentIndex(i if i >= 0 else 0)
        elif isinstance(editor, QPlainTextEdit):
            editor.setPlainText(text)
        else:
            editor.setText(text)

    def setModelData(self, editor, model, index) -> None:  # noqa: N802, ARG002
        cell = index.data(CELL_ROLE)
        if cell is None:
            return
        if isinstance(editor, QComboBox):
            text = editor.currentText()
        elif isinstance(editor, QPlainTextEdit):
            text = editor.toPlainText()
        else:
            text = editor.text()
        if text == str(cell.edit or ""):
            return
        self._view.edited.emit(cell.target(), text)

    def updateEditorGeometry(self, editor, option, index) -> None:  # noqa: N802, ARG002
        rect = option.rect
        if isinstance(editor, QPlainTextEdit):
            rect = rect.adjusted(0, 0, 0, max(0, T.px(_MULTILINE_MIN_PX) - rect.height()))
        editor.setGeometry(rect)


class DocPreviewView(QWidget):
    """一张预览。信号只往外报人做了什么（换版式 / 填了一格 / 存进本单），事由页面办。"""

    layout_changed = Signal(str)
    edited = Signal(dict, str)
    save_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("docPreview")
        self._preview = None
        self._sheet_index = 0
        col = QVBoxLayout(self)
        col.setContentsMargins(0, T.px(4), 0, 0)
        col.setSpacing(T.px(6))

        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        self._layout_box = QComboBox()
        self._layout_box.setObjectName("docPreviewLayout")
        self._layout_box.activated.connect(self._on_layout_activated)
        bar.addWidget(self._layout_box)
        self._sheet_tabs = QTabBar()
        self._sheet_tabs.setObjectName("docPreviewSheets")
        self._sheet_tabs.setDrawBase(False)
        self._sheet_tabs.setExpanding(False)
        self._sheet_tabs.currentChanged.connect(self._on_sheet_changed)
        self._sheet_tabs.hide()
        bar.addWidget(self._sheet_tabs)
        self._spinner = BusySpinner(self, size=T.icon_px(16))
        bar.addWidget(self._spinner, 0, Qt.AlignmentFlag.AlignVCenter)
        self._note = QLabel("")
        self._note.setObjectName("docPreviewNote")
        self._note.setProperty("class", "infoText")
        self._note.setWordWrap(True)
        bar.addWidget(self._note, stretch=1)
        self._save_btn = QPushButton(dp.SAVE_LABEL)
        self._save_btn.setObjectName("docPreviewSave")
        set_btn_role(self._save_btn, "ghost")
        self._save_btn.setMinimumWidth(self._save_btn.sizeHint().width())
        self._save_btn.clicked.connect(self.save_requested)
        bar.addWidget(self._save_btn)
        col.addLayout(bar)

        self._table = QTableWidget(0, 0)
        self._table.setObjectName("docPreviewTable")
        self._table.horizontalHeader().setVisible(False)
        self._table.verticalHeader().setVisible(False)
        self._table.setWordWrap(True)
        self._table.setEditTriggers(QTableWidget.EditTrigger.DoubleClicked
                                    | QTableWidget.EditTrigger.EditKeyPressed)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.setItemDelegate(_Delegate(self))
        col.addWidget(self._table, stretch=1)

    # ------------------------------------------------------------ 版式

    def set_layouts(self, layouts, current: str) -> None:
        """[(版式键, 名字)]，选中 `current`。不发 `layout_changed`。"""
        self._layout_box.blockSignals(True)
        try:
            self._layout_box.clear()
            for key, title in layouts:
                self._layout_box.addItem(str(title), str(key))
            i = self._layout_box.findData(str(current))
            self._layout_box.setCurrentIndex(i if i >= 0 else 0)
        finally:
            self._layout_box.blockSignals(False)

    def current_layout(self) -> str:
        return str(self._layout_box.currentData() or "")

    def _on_layout_activated(self, _i: int) -> None:
        self.layout_changed.emit(self.current_layout())

    # ------------------------------------------------------------ 摆

    def set_busy(self, on: bool) -> None:
        if on:
            self._spinner.start()
        else:
            self._spinner.stop()

    def set_save_visible(self, on: bool) -> None:
        self._save_btn.setVisible(bool(on))

    def preview(self):
        return self._preview

    def table(self) -> QTableWidget:
        """那张表（页面给它装右键菜单：复制这一格 / 整行、问 AI——`table_menu` 那一套）。"""
        return self._table

    def show_said(self, text: str) -> None:
        """没有预览可摆（还没拼、没拼成）：表清空，那一格写原因（数据 / 结果）。"""
        self._preview = None
        self._table.clearSpans()
        self._table.setRowCount(0)
        self._table.setColumnCount(0)
        self._sheet_tabs.hide()
        self._note.setText(str(text or ""))
        self._save_btn.setEnabled(False)

    def show_preview(self, preview) -> None:
        """摆一张拼好的预览（同一单同一种版式重摆时滚动位置与当前格留着）。"""
        same = (self._preview is not None and preview is not None
                and getattr(self._preview, "order_id", None) == getattr(preview, "order_id", None)
                and getattr(self._preview, "layout", None) == getattr(preview, "layout", None))
        keep = (self._table.verticalScrollBar().value(), self._table.horizontalScrollBar().value(),
                self._table.currentRow(), self._table.currentColumn()) if same else None
        self._preview = preview
        if preview is None or not getattr(preview, "ok", False):
            self.show_said(getattr(preview, "said", "") if preview is not None else "")
            return
        sheets = list(preview.sheets or [])
        self._sheet_tabs.blockSignals(True)
        try:
            while self._sheet_tabs.count():
                self._sheet_tabs.removeTab(0)
            for s in sheets:
                self._sheet_tabs.addTab(s.title)
            if not same:
                self._sheet_index = 0
            self._sheet_index = min(self._sheet_index, max(0, len(sheets) - 1))
            self._sheet_tabs.setCurrentIndex(self._sheet_index)
        finally:
            self._sheet_tabs.blockSignals(False)
        self._sheet_tabs.setVisible(len(sheets) > 1)
        self._note.setText(dp.blanks_said(preview.blanks))
        self._save_btn.setEnabled(True)
        self._fill(sheets[self._sheet_index] if sheets else None)
        if keep is not None:
            v, h, r, c = keep
            if r >= 0 and c >= 0 and r < self._table.rowCount() and c < self._table.columnCount():
                self._table.setCurrentCell(r, c)
            self._table.verticalScrollBar().setValue(v)
            self._table.horizontalScrollBar().setValue(h)

    def _on_sheet_changed(self, i: int) -> None:
        if self._preview is None or not (0 <= i < len(self._preview.sheets)):
            return
        self._sheet_index = i
        self._fill(self._preview.sheets[i])

    def _fill(self, sheet) -> None:
        from bll.excel import page_text as pt

        table = self._table
        table.blockSignals(True)
        try:
            table.clearSpans()
            if sheet is None:
                table.setRowCount(0)
                table.setColumnCount(0)
                return
            table.setRowCount(max(1, sheet.n_rows))
            table.setColumnCount(max(1, sheet.n_cols))
            red = QBrush(token_color("state.errorSoft"))
            for r in range(table.rowCount()):
                for c in range(table.columnCount()):
                    cell = sheet.cells.get((r, c))
                    item = QTableWidgetItem(cell.text if cell is not None else "")
                    st = sheet.styles.get((r, c))
                    if st:
                        _apply_style(item, st)
                    if cell is not None and cell.editable:
                        item.setData(CELL_ROLE, cell)
                        if cell.blank:
                            item.setBackground(red)
                    else:
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    if cell is not None and len(cell.text) > 24:
                        item_data_tip(item, cell.text)          # 截短那一格的全文：数据
                    table.setItem(r, c, item)
            for r0, c0, rs, cs in sheet.merges:
                if (rs > 1 or cs > 1) and r0 < table.rowCount() and c0 < table.columnCount():
                    table.setSpan(r0, c0, min(rs, table.rowCount() - r0), min(cs, table.columnCount() - c0))
            table.resizeColumnsToContents()
            for c, w in sheet.widths.items():
                if 0 <= c < table.columnCount():
                    table.setColumnWidth(c, pt.column_px(w))
            for r, h in sheet.heights.items():
                if 0 <= r < table.rowCount():
                    table.setRowHeight(r, pt.row_px(h))
        finally:
            table.blockSignals(False)

    def changeEvent(self, event) -> None:  # noqa: N802
        # 换主题：淡红底跟着换（颜色每次现取）
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange) and self._preview is not None \
                and getattr(self._preview, "ok", False) and self._preview.sheets:
            self._fill(self._preview.sheets[min(self._sheet_index, len(self._preview.sheets) - 1)])
        super().changeEvent(event)


def _apply_style(item: QTableWidgetItem, st: dict) -> None:
    """`bll/excel/session` 读出来的格式画到格子上（同 Excel 页那一份）。"""
    if st.get("bg"):
        item.setBackground(QBrush(QColor(st["bg"])))
    if st.get("fg"):
        item.setForeground(QBrush(QColor(st["fg"])))
    if st.get("bold") or st.get("italic") or st.get("size"):
        f = item.font()
        if st.get("bold"):
            f.setBold(True)
        if st.get("italic"):
            f.setItalic(True)
        if st.get("size"):
            f.setPointSize(int(st["size"]))
        item.setFont(f)
    align = _ALIGN.get(st.get("align"), Qt.AlignmentFlag.AlignLeft)
    item.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)


__all__ = ["DocPreviewView", "CELL_ROLE"]
