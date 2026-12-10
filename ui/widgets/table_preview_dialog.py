"""只读看一份表格（2026-12-07 用户第 9 条：「整理功能里面需要有文件预览」）。

整理页框里的 Excel / CSV 是要转的原件，预览只看个样子、不在这儿改（资源页库里的表照旧进 Excel 编辑页）。
一张工作表一个页签，格子只读；读的是 `bll/widgets/preview_kind.sheets_of`（每张最多两千行六十列）。底下「用电脑程序打开」交给
电脑上的程序看全。格子里是数据；名字只有窗题「预览：文件名」与两颗键。表格交给 `keep_rows`（铁律 13）。
QDialog 不是 QMessageBox（PySide2 + offscreen 上后者必段错误）。
"""

from __future__ import annotations

from PySide6.QtWidgets import (QDialog, QHBoxLayout, QPushButton, QTableWidget, QTableWidgetItem, QTabWidget,
                               QVBoxLayout)

from bll.widgets.theme import T
from bll.widgets.viewer_text import docx_title
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.min_rows import keep_rows

OPEN_NAME = "用电脑程序打开"
CLOSE_NAME = "关闭"


class TablePreviewDialog(QDialog):
    """`TablePreviewDialog(name, sheets, path=…)`：sheets = [(工作表名, 格子)]。"""

    def __init__(self, name: str, sheets: list[tuple[str, list[list[str]]]], *, path: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("tablePreview")
        self.setWindowTitle(docx_title(name))
        self._path = str(path or "")
        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(8), T.px(8), T.px(8), T.px(8))
        self.tabs = QTabWidget()
        self.tables: list[QTableWidget] = []
        for sheet_name, cells in sheets:
            table = QTableWidget()
            table.setObjectName("tablePreviewSheet")
            table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            rows = len(cells)
            cols = max((len(r) for r in cells), default=0)
            table.setRowCount(rows)
            table.setColumnCount(cols)
            for i, row in enumerate(cells):
                for j, value in enumerate(row):
                    if value:
                        table.setItem(i, j, QTableWidgetItem(str(value)))
            keep_rows(table)
            self.tables.append(table)
            self.tabs.addTab(table, sheet_name or f"第 {len(self.tables)} 张")
        col.addWidget(self.tabs, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        if self._path:
            external = QPushButton(OPEN_NAME)
            set_btn_role(external, "ghost")
            external.clicked.connect(self._open_outside)
            row.addWidget(external)
        close = QPushButton(CLOSE_NAME)
        set_btn_role(close, "ghost")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        col.addLayout(row)
        wire_button_cursors(self)
        self.resize(T.px(900), T.px(640))

    def _open_outside(self) -> None:
        from bll.files_open import open_file

        open_file(self._path)
