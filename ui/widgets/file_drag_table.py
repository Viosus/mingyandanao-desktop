"""一张能把文件**拖出去**的表（2026-09-15 用户改格式页转格式界面时加的）。

用户原话：「右边栏里出现了文件的转化完的文件名字，让这个文件可以直接从框里拖出去或者
存进选中的云文件夹」。「拖出去」= 从这张表里按住一行拖到资源管理器、微信、邮件附件框，
落地的是**真文件**——靠 `QMimeData.setUrls`，系统级的文件拖放就是这一份协议。

为什么是 QTableWidget 的子类而不是另写一个列表控件：仓库口径「每张表都要有右键菜单」
由 `tests/test_table_menu.py` 全窗口扫描锁定，它扫的是 `QTableWidget`。换成 QListWidget
等于绕开那条扫描——菜单没了，扫描还绿着。所以继承它，只加一件事。

只管拖，业务一件不碰（铁律 9）：路径由页面用 `set_row_path` 挂在行上，
本控件不知道那是转出来的文件还是别的什么。

一个真拖过才知道的口径：**拖出去的是本机那份实体**。云端为真那条口径管的是「取件」，
而系统拖放只能递交本机路径——所以路径不存在的行不给拖（不是不响应，是直接不起拖，
免得人拖过去落一个空文件）。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QMimeData, Qt, QUrl
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import QTableWidget


class FileDragTable(QTableWidget):
    """行上挂着文件路径、可以把文件拖出去的表。"""

    #: 路径挂在第 0 列那一格的 UserRole 上
    _PATH_ROLE = Qt.ItemDataRole.UserRole

    def __init__(self, rows: int = 0, cols: int = 0, parent=None) -> None:
        super().__init__(rows, cols, parent)
        self.setDragEnabled(True)
        self.setDragDropMode(QTableWidget.DragDropMode.DragOnly)
        self.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)

    # ------------------------------------------------------------ 对外

    def set_row_path(self, row: int, path: str) -> None:
        """把这一行代表的文件路径挂上去。第 0 列那一格必须已经存在。"""
        cell = self.item(row, 0)
        if cell is not None:
            cell.setData(self._PATH_ROLE, str(path))

    def path_of(self, row: int) -> str:
        cell = self.item(row, 0) if 0 <= row < self.rowCount() else None
        return str(cell.data(self._PATH_ROLE) or "") if cell is not None else ""

    def selected_paths(self) -> list[str]:
        """选中那几行的文件路径，**只给本机真实存在的那些**（见文件头）。"""
        out: list[str] = []
        for idx in self.selectionModel().selectedRows() if self.selectionModel() else []:
            path = self.path_of(idx.row())
            if path and Path(path).exists() and path not in out:
                out.append(path)
        return out

    # ------------------------------------------------------------ 拖出去

    def startDrag(self, actions) -> None:      # noqa: N802 - Qt 命名
        """按住一行往外拖 = 把那几份文件拖出去。

        不调 `super().startDrag()`：默认实现递交的是表格内部的那套 mime（纯文本单元格），
        拖到资源管理器里什么都不会发生——「点了没反应」的一种（铁律 6）。
        """
        paths = self.selected_paths()
        if not paths:
            return
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(p) for p in paths])
        # 顺带给纯文本接收方（聊天框、记事本）一份文件名，拖过去至少是句人话
        mime.setText("\n".join(Path(p).name for p in paths))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction)
