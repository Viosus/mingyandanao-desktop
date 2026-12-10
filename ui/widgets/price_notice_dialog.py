"""导入调价单的窗（2026-12-02 用户：「原片的价格和玻璃辅材的价格是浮动的，需要有办法去实时更新」，拍板要「调价单整列导入」）。

设置「价目表」里成本模型那本（只给管理员）点「导入调价单…」弹这一扇：
- 「从文件读…」挑一份调价单（Excel / Word / 文字版 PDF / txt），或者把微信里的调价通知粘进「调价通知」那一格点「读一下」；
- 「厂家」「生效日期」两格：通篇只提到一家厂、写了「X 月 X 日起」时程序先填上，人能改；
- 下面一张表是程序读成的「哪一格从多少改到多少」，每一行一个勾，做不了的那几行灰着、最后一格写为什么；
- 「改价」才写库（只写勾着的），「取消」什么都不改。
图片、扫描件程序不认图上的字，那种交给明言AI（「把这张调价通知照着改」）。

纯界面：读与算交给 `planner(path, text, supplier, valid_from) -> (planned, supplier, valid_from, 一句)`（设置页给，连库在那边），
交回勾着的那几格（`picked()`）。只有名字、数据、结果（铁律 12）。QDialog 不是 QMessageBox，Win7 弹窗关真 exec 得到。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bll.pricing import books
from bll.widgets.theme import T
from ui.styles.loader import mark_table, set_btn_role, wire_button_cursors
from ui.widgets.date_field import DateField
from ui.widgets.note_line import NoteLine
from ui.widgets.tips import bare_placeholder, name_tip

#: 选文件那扇窗认的后缀（只管看得见，认不认照内容）
_FILTER = "调价单 (*.xls *.xlsx *.csv *.doc *.docx *.pdf *.txt);;所有文件 (*)"


class PriceNoticeDialog(QDialog):
    def __init__(self, planner, suppliers: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("priceNoticeDialog")
        self.setWindowTitle(books.NAMES["notice_title"])
        self.setModal(True)
        self.setMinimumSize(T.px(640), T.px(520))
        self._planner = planner
        self._planned: list = []
        self._path = ""
        #: 测试里不弹选文件那扇窗
        self._exec_dialogs = True

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(8))

        top = QHBoxLayout()
        pick = QPushButton(books.NAMES["notice_file"])
        pick.setObjectName("priceNoticePick")
        pick.clicked.connect(self._pick_file)
        top.addWidget(pick)
        self._file = NoteLine()
        self._file.setObjectName("priceNoticeFile")
        top.addWidget(self._file, 1)
        col.addLayout(top)

        self._text = QPlainTextEdit()
        self._text.setObjectName("priceNoticeText")
        bare_placeholder(self._text, books.NAMES["notice_text"])
        self._text.setMaximumHeight(T.px(110))
        col.addWidget(self._text)

        row = QHBoxLayout()
        row.setSpacing(T.px(6))
        self._supplier = QComboBox()
        self._supplier.setObjectName("priceNoticeSupplier")
        self._supplier.setEditable(True)
        name_tip(self._supplier, books.NAMES["supplier"])
        self._supplier.addItem(books.NAMES["supplier_none"], "")
        for s in suppliers:
            self._supplier.addItem(s, s)
        bare_placeholder(self._supplier.lineEdit(), books.NAMES["supplier"])
        row.addWidget(QLabel(books.NAMES["supplier"]))
        row.addWidget(self._supplier, 1)
        self._date = DateField(editable=True)
        self._date.setObjectName("priceNoticeDate")
        bare_placeholder(self._date, books.NAMES["valid_from"])
        row.addWidget(QLabel(books.NAMES["valid_from"]))
        row.addWidget(self._date, 1)
        read = QPushButton(books.NAMES["notice_read"])
        read.setObjectName("priceNoticeRead")
        read.clicked.connect(self.read)
        row.addWidget(read)
        col.addLayout(row)

        self._table = QTableWidget(0, len(books.NOTICE_COLUMNS))
        self._table.setObjectName("priceNoticeTable")
        self._table.setHorizontalHeaderLabels(books.NOTICE_COLUMNS)
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.itemChanged.connect(lambda _item: self._sync_ok())
        mark_table(self._table)
        col.addWidget(self._table, 1)

        self._said = NoteLine()
        self._said.setObjectName("priceNoticeSaid")
        col.addWidget(self._said)

        acts = QHBoxLayout()
        acts.addStretch()
        self._ok = QPushButton(books.NAMES["notice_apply"])
        self._ok.setObjectName("priceNoticeApply")
        set_btn_role(self._ok, "primary")
        self._ok.setEnabled(False)
        self._ok.setAutoDefault(False)
        self._ok.clicked.connect(self.accept)
        acts.addWidget(self._ok)
        cancel = QPushButton(books.NAMES.get("cancel", "取消"))
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        acts.addWidget(cancel)
        col.addLayout(acts)
        wire_button_cursors(self)

    # ---------------------------------------------------------------- 读

    def supplier(self) -> str:
        text = self._supplier.currentText().strip()
        return "" if text == books.NAMES["supplier_none"] else text

    def _pick_file(self) -> None:
        if not self._exec_dialogs:
            return
        path, _ = QFileDialog.getOpenFileName(self, books.NAMES["notice_file"], "", _FILTER)
        if path:
            self.read_file(path)

    def read_file(self, path: str) -> None:
        from pathlib import Path

        self._path = str(path)
        self._file.setText(Path(path).name)
        self.read()

    def read(self) -> None:
        planned, supplier, valid_from, said = self._planner(self._path, self._text.toPlainText(), self.supplier(),
                                                            self._date.text().strip())
        if supplier and not self.supplier():
            at = self._supplier.findText(supplier)
            if at < 0:
                self._supplier.addItem(supplier, supplier)
                at = self._supplier.count() - 1
            self._supplier.setCurrentIndex(at)
        if valid_from and not self._date.text().strip():
            self._date.setText(valid_from)
        self._fill(planned)
        self._said.setText(said)

    def _fill(self, planned) -> None:
        self._planned = list(planned or [])
        rows = books.notice_rows(self._planned)
        self._table.blockSignals(True)
        self._table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, value in enumerate(row["cells"]):
                item = QTableWidgetItem(str(value))
                flags = item.flags()
                if c == 0:
                    if row["ok"]:
                        item.setFlags(flags | Qt.ItemFlag.ItemIsUserCheckable)
                        item.setCheckState(Qt.CheckState.Checked)
                    else:
                        item.setFlags(flags & ~Qt.ItemFlag.ItemIsEnabled)
                elif not row["ok"]:
                    item.setFlags(flags & ~Qt.ItemFlag.ItemIsEnabled)
                self._table.setItem(r, c, item)
        self._table.resizeColumnsToContents()
        self._table.blockSignals(False)
        self._sync_ok()

    def _sync_ok(self) -> None:
        self._ok.setEnabled(bool(self.picked()))

    def picked(self) -> list:
        """勾着、做得了的那几格（`price_updates.Planned`）。"""
        out = []
        for r, p in enumerate(self._planned):
            item = self._table.item(r, 0)
            if p.action and item is not None and item.checkState() == Qt.CheckState.Checked:
                out.append(p)
        return out
