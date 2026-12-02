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
- 2026-11-21 起底子是整理功能填出来的那一份：那一排多一颗「填写」（填过了叫「重新填写」），点了交 `fill_requested` 出去；
  填着的时候转圈、那一格数据写「正在填写……」（`set_filling` / `set_note`）。设置成手动时只有点它才填。
- 2026-11-23 版式选着「外协单」时那一排多一颗「调整外协单」，点了交 `adjust_requested` 出去（页面弹确认窗：勾哪几片外协、
  补外协厂家与单价）；别的版式不摆。
- 2026-11-24 版式下拉后面一格「自动报价」（勾了，没写单价的行照价目表补，`doc_preview._auto_quote`）：人点了交
  `auto_quote_toggled` 出去，勾不勾由页面存、重拼回来照 `Preview.auto_quote` 摆；看不到价、岗位用不了报价、外协单与已存的单据不摆。

铁律 12：界面上只有名字（下拉项、键、表名）与数据（格子里的字、「空着 N 格」那一格、没拼成的原因）。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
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
from ui.widgets.note_line import NoteLine
from ui.widgets.busy_spinner import BusySpinner
from ui.widgets.fold_bar import FoldBar
from ui.widgets.line_icons import token_color
from ui.widgets.tips import item_data_tip
from ui.widgets.wrap_row import WrapRow

#: 格子上挂着的那一份 `doc_preview.Cell`
CELL_ROLE = Qt.ItemDataRole.UserRole + 41
_ALIGN = {"left": Qt.AlignmentFlag.AlignLeft, "center": Qt.AlignmentFlag.AlignHCenter,
          "right": Qt.AlignmentFlag.AlignRight}
#: 「加工要求」那种多行框至少多高（像素，随字号缩放）
_MULTILINE_MIN_PX = 140
#: 预览那张表最矮多高（像素，随字号缩放；手感参数，2026-11-17）
_TABLE_MIN_PX = 36
#: 版式下拉最窄多宽（像素，随字号缩放）：窄的时候它跟着缩、名字末尾省略，宽的时候照样摆全（2026-12-02）
_LAYOUT_BOX_MIN_PX = 140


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
    #: 人点了「填写 / 重新填写」（2026-11-21）：让整理功能照现在的原件填眼前这一种版式
    fill_requested = Signal()
    #: 人点了「合同预览」那一行标题收 / 展（2026-11-17）：现在收着没有。记不记住、分栏怎么让由页面定
    fold_toggled = Signal(bool)
    #: 人点了「调整外协单」（2026-11-23，只在版式选着外协单时摆）：页面弹确认窗
    adjust_requested = Signal()
    #: 人点了「自动报价」那一格（2026-11-24）：现在勾着没有。存、重拼由页面办
    auto_quote_toggled = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("docPreview")
        self._preview = None
        self._sheet_index = 0
        col = QVBoxLayout(self)
        col.setContentsMargins(0, T.px(4), 0, 0)
        col.setSpacing(T.px(6))

        # 这一行放不下就折行（2026-12-02：套上真样式表一行要 967，资源页进文件夹最窄顶到 1019、超过工作区下限 600），
        # 右边那几颗键是靠右的一组（`wrap_row.WrapRow`）
        bar = WrapRow(spacing=T.px(6))
        self._bar = bar
        # 「合同预览」那一行标题能收起来（2026-11-17 用户：「预览功能不能折叠，导致页面拥挤」）：收着只剩这一行
        # （标题、转圈、「空着 N 格」那一格），文件那一块拿到全部高度
        self._fold = FoldBar(dp.PREVIEW_NAME)
        self._fold.setObjectName("docPreviewFold")
        self._fold.fold_toggled.connect(self._on_fold)
        bar.addWidget(self._fold)
        self._layout_box = QComboBox()
        self._layout_box.setObjectName("docPreviewLayout")
        self._layout_box.activated.connect(self._on_layout_activated)
        self._layout_box.setMinimumWidth(T.px(_LAYOUT_BOX_MIN_PX))
        bar.addWidget(self._layout_box)
        # 「自动报价」（2026-11-24）：只接人点的那一下（`clicked`），程序摆勾（`set_auto_quote`）不往外报
        self._auto_quote = QCheckBox(dp.AUTO_QUOTE_LABEL)
        self._auto_quote.setObjectName("docPreviewAutoQuote")
        self._auto_quote.clicked.connect(lambda on=False: self.auto_quote_toggled.emit(bool(on)))
        self._auto_quote.hide()
        bar.addWidget(self._auto_quote)
        self._sheet_tabs = QTabBar()
        self._sheet_tabs.setObjectName("docPreviewSheets")
        self._sheet_tabs.setDrawBase(False)
        self._sheet_tabs.setExpanding(False)
        self._sheet_tabs.currentChanged.connect(self._on_sheet_changed)
        self._sheet_tabs.hide()
        bar.addWidget(self._sheet_tabs)
        self._spinner = BusySpinner(self, size=T.icon_px(16))
        bar.addWidget(self._spinner, 0, Qt.AlignmentFlag.AlignVCenter)
        self._note = NoteLine("")
        self._note.setObjectName("docPreviewNote")
        bar.addWidget(self._note, stretch=1)
        bar.add_stretch()
        self._fill_btn = QPushButton(dp.FILL_LABEL)
        self._fill_btn.setObjectName("docPreviewFill")
        set_btn_role(self._fill_btn, "ghost")
        widest = self._fill_btn.sizeHint().width()
        self._fill_btn.setText(dp.REFILL_LABEL)
        self._fill_btn.setMinimumWidth(max(widest, self._fill_btn.sizeHint().width()))   # 换名字时键不跳
        self._fill_btn.setText(dp.FILL_LABEL)
        self._fill_btn.clicked.connect(lambda _=False: self.fill_requested.emit())
        self._fill_btn.hide()
        bar.addWidget(self._fill_btn)
        from bll.inbox import outsource_doc as _od

        self._adjust_btn = QPushButton(_od.ADJUST_LABEL)
        self._adjust_btn.setObjectName("docPreviewAdjust")
        set_btn_role(self._adjust_btn, "ghost")
        self._adjust_btn.setMinimumWidth(self._adjust_btn.sizeHint().width())
        self._adjust_btn.clicked.connect(lambda _=False: self.adjust_requested.emit())
        self._adjust_btn.hide()
        bar.addWidget(self._adjust_btn)
        self._save_btn = QPushButton(dp.SAVE_LABEL)
        self._save_btn.setObjectName("docPreviewSave")
        set_btn_role(self._save_btn, "ghost")
        self._save_btn.setMinimumWidth(self._save_btn.sizeHint().width())
        self._save_btn.clicked.connect(self.save_requested)
        bar.addWidget(self._save_btn)
        # 最右边那颗收 / 展键（2026-11-19 用户：「现在依然没法折叠资源界面的预览功能」——标题前那枚小箭头人看不出能点）：
        # 写着字、收着时也在，点它等于点那一行标题（同一个 `fold_toggled`，页面记住、让分栏）
        self._fold_btn = QPushButton(dp.FOLD_SHOW)
        self._fold_btn.setObjectName("docPreviewFoldBtn")
        set_btn_role(self._fold_btn, "outline")
        widest = self._fold_btn.sizeHint().width()       # 两个名字一样长，换字时键不跳
        self._fold_btn.setText(dp.FOLD_HIDE)
        self._fold_btn.setMinimumWidth(max(widest, self._fold_btn.sizeHint().width()))
        self._fold_btn.clicked.connect(lambda _=False: self._fold.click())
        bar.addWidget(self._fold_btn)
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
        # 表最矮只要这么高（2026-11-17）：放在分栏里时它的下限会一路加到整个主窗口的下限上，原先 85px 加上文件那一块，
        # 进一个文件夹主窗口就不许矮过 836——屏幕放不下，各页底下那截落到屏幕外面。要多看就拖分栏，不看就收起来
        self._table.setMinimumHeight(T.px(_TABLE_MIN_PX))
        col.addWidget(self._table, stretch=1)
        #: 「存进本单」该不该摆（页面定的）：收着时藏起来，展开时照这个摆回去
        self._save_wanted = True
        #: 「填写」该不该摆（页面定的，没有看价权限 / 岗位用不了不摆）
        self._fill_wanted = False
        #: 「自动报价」该不该摆（页面定的，`doc_preview.auto_quote_usable`）
        self._auto_quote_wanted = False
        #: 转圈的两样来由：在拼预览、整理功能在填
        self._busy_build = False
        self._busy_fill = False

    # ------------------------------------------------------------ 收 / 展（2026-11-17）

    def set_folded(self, on: bool) -> None:
        """程序摆收 / 展（不发 `fold_toggled`）。收着：版式下拉、表名、表格、「存进本单」都藏起来，整块只剩标题那一行高
        （`setMaximumHeight`：放在分栏里时，分栏把让出来的高度交给上面那一块）。"""
        self._fold.set_folded(on)
        self._apply_fold()

    def _on_fold(self, on: bool) -> None:
        # 先交出去、再收：页面要在收起之前记下分栏原来的样子（展开时摆回去）
        self.fold_toggled.emit(bool(on))
        self._apply_fold()

    def _apply_fold(self) -> None:
        on = self._fold.folded()
        self._layout_box.setVisible(not on)
        self._auto_quote.setVisible(self._auto_quote_wanted and not on)
        self._sheet_tabs.setVisible(not on and self._sheet_tabs.count() > 1)
        self._table.setVisible(not on)
        self._save_btn.setVisible(self._save_wanted and not on)
        self._fill_btn.setVisible(self._fill_wanted and not on)
        self._sync_adjust()
        self._fold_btn.setText(dp.FOLD_SHOW if on else dp.FOLD_HIDE)
        self._fit_folded_height()

    def _fit_folded_height(self) -> None:
        """收着时整块只剩标题那一行高；那一行窄的时候会折成两行，按眼前的宽度算（`resizeEvent` 里再算一遍）。"""
        if not self._fold.folded():
            self.setMaximumHeight(16777215)
            return
        m = self.layout().contentsMargins()
        single = max(self._fold.sizeHint().height(), self._layout_box.sizeHint().height())
        rows = self._bar.heightForWidth(self.width()) if self.width() > 0 else 0
        self.setMaximumHeight(max(single, rows) + m.top() + m.bottom())

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt 的名字
        super().resizeEvent(event)
        if self._fold.folded():
            self._fit_folded_height()

    # ------------------------------------------------------------ 版式

    def set_layouts(self, layouts, current: str) -> None:
        """[(版式键, 名字)]，选中 `current`。不发 `layout_changed`。名单与选中的都没变就不动
        （每拼一次都会来问一遍：外协单那一项带着片数；下拉正开着时重建一遍会把它收掉）。"""
        layouts = [(str(k), str(t)) for k, t in layouts]
        box = self._layout_box
        if (layouts == [(str(box.itemData(i) or ""), box.itemText(i)) for i in range(box.count())]
                and str(current) == self.current_layout()):
            return
        self._layout_box.blockSignals(True)
        try:
            self._layout_box.clear()
            for key, title in layouts:
                self._layout_box.addItem(str(title), str(key))
            i = self._layout_box.findData(str(current))
            self._layout_box.setCurrentIndex(i if i >= 0 else 0)
        finally:
            self._layout_box.blockSignals(False)
        self._sync_adjust()

    def current_layout(self) -> str:
        return str(self._layout_box.currentData() or "")

    def _on_layout_activated(self, _i: int) -> None:
        self._sync_adjust()
        self.layout_changed.emit(self.current_layout())

    def _sync_adjust(self) -> None:
        """「调整外协单」只在版式选着外协单、预览没收着时摆。"""
        self._adjust_btn.setVisible(self.current_layout() == dp.OUTSOURCE and not self._fold.folded())

    # ------------------------------------------------------------ 摆

    def set_busy(self, on: bool) -> None:
        self._busy_build = bool(on)
        self._sync_spinner()

    def set_filling(self, on: bool) -> None:
        """整理功能正在填眼前这一种版式（转圈；拼预览那一下停了也接着转）。"""
        self._busy_fill = bool(on)
        self._sync_spinner()

    def _sync_spinner(self) -> None:
        if self._busy_build or self._busy_fill:
            self._spinner.start()
        else:
            self._spinner.stop()

    def set_fill(self, label: str, *, visible: bool, enabled: bool = True) -> None:
        """「填写 / 重新填写」那颗键：叫什么、摆不摆、能不能点（填着的时候灰着）。"""
        self._fill_wanted = bool(visible)
        self._fill_btn.setText(str(label))
        self._fill_btn.setEnabled(bool(enabled))
        self._fill_btn.setVisible(self._fill_wanted and not self._fold.folded())

    def set_auto_quote(self, checked: bool, *, visible: bool) -> None:
        """「自动报价」那一格：勾没勾、摆不摆（不发 `auto_quote_toggled`）。"""
        self._auto_quote_wanted = bool(visible)
        self._auto_quote.setChecked(bool(checked))
        self._auto_quote.setVisible(self._auto_quote_wanted and not self._fold.folded())

    def set_note(self, text: str) -> None:
        """那一格数据换一句（填着的时候「正在填写……」、人点了没填成时的原因）。"""
        self._note.setText(str(text or ""))

    def set_save_visible(self, on: bool) -> None:
        self._save_wanted = bool(on)
        self._save_btn.setVisible(self._save_wanted and not self._fold.folded())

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
        self._sheet_tabs.setVisible(len(sheets) > 1 and not self._fold.folded())
        self._note.setText(dp.note_of(preview))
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
