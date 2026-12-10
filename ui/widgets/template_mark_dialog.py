"""标记窗：一张公司的空白单据标成一份出单格式（2026-12-03，单据格式自助管理一期第 3 步）。

摆法
----
- 上面一排：名字、照哪种单据填（原有格式改不了这一格）、表（几张表时挑看哪一张）。
- 左边照原件的样子画出来（字、底色、粗体、合并、列宽行高，同合同预览那一套画法），认出来的格子写上它填什么
  （「〔需方〕」），淡蓝底；表体那一行写上每一列是什么，样例行变淡（存的时候收成一行）。
- 右边两张表：「表头的格子」（格子、标签、填什么——下拉能改）与「表体的列」（列、表头、是什么——下拉能改）。
- 左边下面：选中的格子 + 填什么 + 「指派」（给没认出来的格子指一个字段）、「设为表体」（程序没认出表体时，点中表体那一行的任一格）。
- 下面：「试填一份」（拿一份样例数据照现在的标记填出来看）、「保存」、「取消」；一句结果。

打开时程序已经认过一遍（`template_mark.propose`），认不出的标签在后台交给模型挑（`model_picks`，只交字、不碰工作簿），
回来之后挪进右边那张表。**零业务逻辑**：认、写占位、核都在 `bll/formats/template_mark.py`；存由调用方办
（`company_templates.submit`，要连库、传文件桶，放后台）。

`QDialog` 不是 `QMessageBox`（后者在 PySide2 + offscreen 上必段错误）；进 Win7 弹窗关。铁律 12：只有名字、数据（原件上的字、
认出来的东西）与一句结果。
"""

from __future__ import annotations

import io

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bll.formats import doc_fields as df
from bll.formats import template_mark as tm
from bll.widgets import doc_template_text as tx
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role
from ui.widgets.busy_spinner import BusySpinner
from ui.widgets.cell_widgets import fit_rows, put_cell_widget
from ui.widgets.line_icons import token_color
from ui.widgets.note_line import NoteLine
from ui.widgets.tips import item_data_tip

#: 窗的大小、右边那一栏的宽（像素，随字号缩放；手感参数）
_MIN_W, _MIN_H, _SIDE_PX = 980, 640, 380
#: 左边最多画几行几列（原件更大的照画前这么多；标记只看前面）
_MAX_ROWS, _MAX_COLS = 120, 30
#: 表体样例行画多淡
_FAINT = 0.45


def _choices_fields() -> list:
    return [("", tx.NOT_FILLED)] + [(f.key, f.name) for f in (*df.FIELDS, *df.TOTALS)]


def _choices_roles(kind: str) -> list:
    keys = df.SUM_ROLES if kind == "sum" else tuple(f.key for f in df.ROLES)
    return [("", tx.NOT_FILLED)] + [(k, df.role(k).name) for k in keys if df.role(k) is not None]


def _combo(choices: list, current: str) -> QComboBox:
    box = QComboBox()
    for key, name in choices:
        box.addItem(name, key)
    i = box.findData(current)
    box.setCurrentIndex(i if i >= 0 else 0)
    box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(8)
    return box


class _ModelWorker(QThread):
    """认不出的标签交给模型挑（只交字）。`done(挑中的, 没成的原因)`。"""

    done = Signal(object, str)

    def __init__(self, picture: str, asked: list, parent=None) -> None:
        super().__init__(parent)
        self._picture = picture
        self._asked = list(asked)

    def run(self) -> None:
        try:
            picked, err = tm.model_picks(self._picture, self._asked, should_stop=self.isInterruptionRequested)
        except Exception as exc:  # noqa: BLE001 - 线程里抛出去没人接
            from bll.errtext import said

            picked, err = {}, said(exc)
        self.done.emit(picked, err)


class SheetGrid(QTableWidget):
    """照原件的样子画一张表（字、底色、粗体、合并、列宽行高）；`marks` {(行, 列): 写上的字} 盖在那几格上、淡蓝底。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("templateMarkGrid")
        self.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.setWordWrap(True)

    def show_sheet(self, ws, marks: dict | None = None, faint_rows: set | None = None, tinted: set | None = None) -> None:
        from bll.excel import page_text as pt
        from bll.excel import session
        from ui.widgets.doc_preview_view import _apply_style  # noqa: PLC2701 - 同合同预览那一份画法

        marks = marks or {}
        faint_rows = faint_rows or set()
        tinted = tinted or set()
        n_rows = min(int(ws.max_row or 1), _MAX_ROWS)
        n_cols = min(int(ws.max_column or 1), _MAX_COLS)
        self.blockSignals(True)
        try:
            self.clearSpans()
            self.setRowCount(n_rows)
            self.setColumnCount(n_cols)
            self.setHorizontalHeaderLabels([_col(c) for c in range(1, n_cols + 1)])
            soft = QBrush(token_color("accent.soft"))
            band = QBrush(token_color("table.header"))
            for r in range(1, n_rows + 1):
                for c in range(1, n_cols + 1):
                    cell = ws.cell(row=r, column=c)
                    text = marks.get((r, c))
                    if text is None:
                        text = "" if cell.value is None else str(cell.value)
                    item = QTableWidgetItem(text)
                    st = session._xlsx_cell_style(cell)  # noqa: SLF001 - 同 Excel 页那一份读法
                    if st:
                        _apply_style(item, st)
                    if (r, c) in marks:
                        item.setBackground(soft)
                    elif (r, c) in tinted:
                        item.setBackground(band)
                    if r in faint_rows:
                        fg = QColor(token_color("text.faint"))
                        fg.setAlphaF(_FAINT)
                        item.setForeground(QBrush(fg))
                    if len(text) > 24:
                        item_data_tip(item, text)
                    self.setItem(r - 1, c - 1, item)
            merges, widths, heights = session._xlsx_layout(ws, n_rows, n_cols)  # noqa: SLF001
            for r0, c0, rs, cs in merges:
                if rs > 1 or cs > 1:
                    self.setSpan(r0, c0, rs, cs)
            for c, w in widths.items():
                if 0 <= c < n_cols:
                    self.setColumnWidth(c, pt.column_px(w))
            for r, h in heights.items():
                if 0 <= r < n_rows:
                    self.setRowHeight(r, pt.row_px(h))
        finally:
            self.blockSignals(False)


def _col(c: int) -> str:
    from openpyxl.utils import get_column_letter

    return get_column_letter(c)


class TemplateMarkDialog(QDialog):
    """标一份出单格式。`exec()` 回 Accepted 之后 `marked_bytes()` / `name()` / `base()` 是人定的那一份。"""

    def __init__(self, workbook, mapping, *, key: str, name: str = "", base: str = "", builtin: bool = False,
                 warnings=(), ask_model: bool = True, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("templateMark")
        self.setWindowTitle(tx.MARK_TITLE)
        self.setMinimumSize(T.px(_MIN_W), T.px(_MIN_H))
        self._wb = workbook
        self._mp = mapping
        self._key = key
        self._builtin = builtin
        self._worker = None
        self._marked = b""
        self._build(name, base, warnings)
        self._refresh()
        if ask_model and mapping.unresolved:
            self._start_model()

    # ------------------------------------------------------------ 摆

    def _build(self, name: str, base: str, warnings) -> None:
        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        v.setSpacing(T.px(10))

        top = QHBoxLayout()
        top.setSpacing(T.px(8))
        top.addWidget(QLabel(tx.NAME))
        self._name = QLineEdit(name)
        self._name.setObjectName("templateMarkName")
        self._name.setAccessibleName(tx.NAME)
        top.addWidget(self._name, 2)
        top.addWidget(QLabel(tx.BASE))
        from bll.formats.company_templates import BASES

        self._base = _combo(list(BASES.items()), base)
        self._base.setObjectName("templateMarkBase")
        self._base.setAccessibleName(tx.BASE)
        self._base.setEnabled(not self._builtin)
        top.addWidget(self._base, 1)
        sheet_label = QLabel(tx.SHEET)
        top.addWidget(sheet_label)
        self._sheet = QComboBox()
        self._sheet.setObjectName("templateMarkSheet")
        self._sheet.setAccessibleName(tx.SHEET)
        for ws in self._wb.worksheets:
            self._sheet.addItem(ws.title)
        self._sheet.currentIndexChanged.connect(lambda _i: self._refresh())
        top.addWidget(self._sheet, 1)
        many = len(self._wb.worksheets) > 1
        sheet_label.setVisible(many)
        self._sheet.setVisible(many)
        self._spinner = BusySpinner(self)
        top.addWidget(self._spinner)
        v.addLayout(top)

        for line in warnings or ():
            note = NoteLine(str(line))
            note.setObjectName("templateMarkWarning")
            v.addWidget(note)

        split = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(T.px(6))
        self._grid = SheetGrid()
        self._grid.currentCellChanged.connect(lambda *_a: self._on_pick())
        lv.addWidget(self._grid, 1)
        pick = QHBoxLayout()
        pick.setSpacing(T.px(6))
        pick.addWidget(QLabel(tx.PICKED))
        self._picked = QLabel("")
        self._picked.setObjectName("templateMarkPicked")
        pick.addWidget(self._picked)
        pick.addWidget(QLabel(tx.FILL))
        self._pick_field = _combo(_choices_fields(), "")
        self._pick_field.setObjectName("templateMarkPickField")
        self._pick_field.setAccessibleName(tx.FILL)
        pick.addWidget(self._pick_field, 1)
        self._assign = QPushButton(tx.ASSIGN)
        self._assign.setObjectName("templateMarkAssign")
        self._assign.clicked.connect(self._on_assign)
        pick.addWidget(self._assign)
        self._set_table = QPushButton(tx.SET_TABLE)
        self._set_table.setObjectName("templateMarkSetTable")
        self._set_table.clicked.connect(self._on_set_table)
        pick.addWidget(self._set_table)
        lv.addLayout(pick)
        split.addWidget(left)

        side = QWidget()
        sv = QVBoxLayout(side)
        sv.setContentsMargins(0, 0, 0, 0)
        sv.setSpacing(T.px(6))
        sv.addWidget(QLabel(tx.SLOTS))
        self._slots = QTableWidget(0, 3)
        self._slots.setObjectName("templateMarkSlots")
        self._slots.setHorizontalHeaderLabels(list(tx.SLOT_HEADERS))
        self._slots.verticalHeader().setVisible(False)
        self._slots.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        sv.addWidget(self._slots, 3)
        sv.addWidget(QLabel(tx.COLUMNS))
        self._cols = QTableWidget(0, 3)
        self._cols.setObjectName("templateMarkColumns")
        self._cols.setHorizontalHeaderLabels(list(tx.COLUMN_HEADERS))
        self._cols.verticalHeader().setVisible(False)
        self._cols.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        sv.addWidget(self._cols, 2)
        side.setMinimumWidth(T.px(_SIDE_PX))
        split.addWidget(side)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        v.addWidget(split, 1)

        self._said = NoteLine("")
        self._said.setObjectName("templateMarkSaid")
        v.addWidget(self._said)

        bottom = QHBoxLayout()
        self._try = QPushButton(tx.TRY)
        self._try.setObjectName("templateMarkTry")
        self._try.clicked.connect(self._on_try)
        bottom.addWidget(self._try)
        bottom.addStretch(1)
        self._save = QPushButton(tx.SAVE)
        self._save.setObjectName("templateMarkSave")
        set_btn_role(self._save, "primary")
        self._save.clicked.connect(self._on_save)
        bottom.addWidget(self._save)
        cancel = QPushButton(tx.CANCEL)
        cancel.setObjectName("templateMarkCancel")
        cancel.clicked.connect(self.reject)
        bottom.addWidget(cancel)
        v.addLayout(bottom)

    # ------------------------------------------------------------ 画

    def _ws(self):
        return self._wb[self._sheet.currentText()] if self._sheet.currentText() in self._wb.sheetnames \
            else self._wb.worksheets[0]

    def _marks(self, sheet: str) -> tuple:
        marks, faint, tinted = {}, set(), set()
        for s in self._mp.slots + self._mp.unresolved:
            if s.sheet != sheet or not s.key:
                continue
            r, c = tm.parse_ref(s.cell)
            name = df.name_of(s.key)
            if s.how in ("tick", "paren"):
                base = marks.get((r, c), str(self._ws().cell(row=r, column=c).value or ""))
                marks[(r, c)] = f"{base}〔{name}〕"
            elif s.how in ("tail", "date"):
                marks[(r, c)] = f"{s.label}：〔{name}〕"
            else:
                marks[(r, c)] = f"〔{name}〕"
        for t in self._mp.tables:
            if t.sheet != sheet:
                continue
            prefix = df.SUM if t.kind == "sum" else df.ROW
            for c, role in t.columns.items():
                marks[(t.first_row, c)] = f"〔{df.name_of(prefix + role)}〕"
            if t.group_row:
                marks[(t.group_row, 1)] = f"〔{df.name_of(df.GROUP + 'product')}〕"
            for c, key in t.totals.items():
                marks[(t.totals_row, c)] = f"〔{df.name_of(key)}〕"
            faint |= set(range(t.first_row + 1, t.last_row + 1))
            tinted |= {(t.header_row, c) for c in t.headers}
        return marks, faint, tinted

    def _refresh(self) -> None:
        ws = self._ws()
        marks, faint, tinted = self._marks(ws.title)
        self._grid.show_sheet(ws, marks, faint, tinted)
        self._fill_slots()
        self._fill_cols()

    def _fill_slots(self) -> None:
        rows = sorted(self._mp.slots + self._mp.unresolved, key=lambda s: (s.sheet, tm.parse_ref(s.cell)))
        self._slot_rows = rows
        self._slots.setRowCount(len(rows))
        choices = _choices_fields()
        for i, s in enumerate(rows):
            where = s.cell if len(self._mp.sheets) <= 1 else f"{s.sheet}!{s.cell}"
            self._slots.setItem(i, 0, QTableWidgetItem(where))
            label = QTableWidgetItem(s.label or s.word)
            if len(s.label or "") > 12:
                item_data_tip(label, s.label)
            self._slots.setItem(i, 1, label)
            box = _combo(choices, s.key)
            box.currentIndexChanged.connect(lambda _i, slot=s, b=box: self._on_slot_field(slot, b))
            put_cell_widget(self._slots, i, 2, box)
        fit_rows(self._slots)

    def _fill_cols(self) -> None:
        rows = []
        for t in self._mp.tables:
            for c in sorted(set(t.headers) | set(t.columns)):
                rows.append((t, c))
        self._col_rows = rows
        self._cols.setRowCount(len(rows))
        for i, (t, c) in enumerate(rows):
            where = _col(c) if len(self._mp.sheets) <= 1 else f"{t.sheet}!{_col(c)}"
            self._cols.setItem(i, 0, QTableWidgetItem(where))
            self._cols.setItem(i, 1, QTableWidgetItem(str(t.headers.get(c, "")).replace("\n", "")))
            box = _combo(_choices_roles(t.kind), t.columns.get(c, ""))
            box.currentIndexChanged.connect(lambda _i, table=t, col=c, b=box: self._on_col_role(table, col, b))
            put_cell_widget(self._cols, i, 2, box)
        fit_rows(self._cols)

    # ------------------------------------------------------------ 改

    def _on_slot_field(self, slot, box: QComboBox) -> None:
        tm.set_key(self._mp, slot, str(box.currentData() or ""))
        self._redraw()

    def _on_col_role(self, table, col: int, box: QComboBox) -> None:
        role = str(box.currentData() or "")
        if role:
            table.columns[col] = role
        else:
            table.columns.pop(col, None)
        self._redraw()

    def _redraw(self) -> None:
        ws = self._ws()
        self._grid.show_sheet(ws, *self._marks(ws.title))

    def _current_ref(self) -> tuple:
        r, c = self._grid.currentRow(), self._grid.currentColumn()
        return (r + 1, c + 1) if r >= 0 and c >= 0 else (0, 0)

    def _on_pick(self) -> None:
        r, c = self._current_ref()
        self._picked.setText(f"{_col(c)}{r}" if r else "")

    def _on_assign(self) -> None:
        r, c = self._current_ref()
        if not r:
            self._said.setText(tx.PICK_A_CELL)
            return
        tm.assign(self._wb, self._mp, self._ws().title, r, c, str(self._pick_field.currentData() or ""))
        self._said.setText("")
        self._refresh()

    def _on_set_table(self) -> None:
        r, _c = self._current_ref()
        if not r:
            self._said.setText(tx.PICK_A_CELL)
            return
        if tm.set_table(self._wb, self._mp, self._ws().title, r) is None:
            self._said.setText(tx.NO_TABLE_HERE)
            return
        self._said.setText("")
        self._refresh()

    # ------------------------------------------------------------ 模型

    def _start_model(self) -> None:
        self._spinner.start()
        self._said.setText(tx.READING)
        worker = _ModelWorker(tm.picture(self._wb), tm.asked_of(self._mp))
        worker.done.connect(self._on_model_done)
        worker.finished.connect(worker.deleteLater)
        self._worker = worker
        worker.start()

    def _on_model_done(self, picked: dict, err: str) -> None:
        self._spinner.stop()
        self._worker = None
        if err:
            self._said.setText(err)
        else:
            tm.take_picks(self._mp, picked or {})
            self._said.setText("")
        self._refresh()

    def stop_worker(self) -> None:
        worker = self._worker
        if worker is not None:
            worker.requestInterruption()
            worker.wait()
            self._worker = None

    def done(self, result: int) -> None:  # noqa: D401 - Qt 的名字
        self.stop_worker()
        super().done(result)

    # ------------------------------------------------------------ 试填、保存

    def name(self) -> str:
        return self._name.text().strip()

    def base(self) -> str:
        return str(self._base.currentData() or "")

    def mapping(self):
        return self._mp

    def _marked_now(self) -> bytes:
        """照现在的标记写一份带占位的模板。`apply` 会就地挪格子，所以拿工作簿与对照表的副本写（试填之后还能接着改）。"""
        import copy

        from openpyxl import load_workbook

        book = load_workbook(io.BytesIO(tm.to_bytes(self._wb)))
        tm.apply(book, copy.deepcopy(self._mp))
        return tm.to_bytes(book)

    def _on_try(self) -> None:
        import tempfile
        from pathlib import Path

        from openpyxl import load_workbook

        from bll import exports_template

        try:
            data = self._marked_now()
            with tempfile.TemporaryDirectory() as tmp:
                tpl = Path(tmp) / "t.xlsx"
                tpl.write_bytes(data)
                out, _missing, _note = exports_template.render(tpl, base=self.base(), data=tm.sample_data(),
                                                               values={}, out_path=Path(tmp) / "o.xlsx")
                wb = load_workbook(str(out))
        except Exception as exc:  # noqa: BLE001
            from bll.errtext import said

            self._said.setText(tx.TRY_FAILED + said(exc))
            return
        TryDialog(wb, parent=self).exec()

    def _on_save(self) -> None:
        if not self.name() and not self._builtin:
            self._said.setText(tx.NEED_NAME)
            return
        bad = tm.problems(self._mp, self.base())
        if bad:
            self._said.setText(" ".join(bad))
            return
        try:
            self._marked = self._marked_now()
        except Exception as exc:  # noqa: BLE001
            from bll.errtext import said

            self._said.setText(said(exc))
            return
        self.accept()

    def marked_bytes(self) -> bytes:
        return self._marked


class TryDialog(QDialog):
    """「试填一份」填出来的那一张（只看）。"""

    def __init__(self, workbook, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("templateTry")
        self.setWindowTitle(tx.TRY_TITLE)
        self.setMinimumSize(T.px(820), T.px(560))
        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(12), T.px(12), T.px(12), T.px(12))
        self._wb = workbook
        self._sheet = QComboBox()
        self._sheet.setObjectName("templateTrySheet")
        self._sheet.setAccessibleName(tx.SHEET)
        for ws in workbook.worksheets:
            self._sheet.addItem(ws.title)
        self._sheet.setVisible(len(workbook.worksheets) > 1)
        v.addWidget(self._sheet)
        self._grid = SheetGrid()
        v.addWidget(self._grid, 1)
        self._sheet.currentIndexChanged.connect(lambda i: self._grid.show_sheet(workbook.worksheets[max(0, i)]))
        self._grid.show_sheet(workbook.worksheets[0])
        close = QPushButton(tx.CANCEL)
        close.setObjectName("templateTryClose")
        close.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(close)
        v.addLayout(row)
