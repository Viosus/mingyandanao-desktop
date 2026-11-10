"""能把选中的几行**拖出去**的表（2026-11-08 知识库文件夹与标签，计划 `oss-tag-nifty-candy` 第五节）。

知识库「公司知识」「行业通识」把列表里的几页拖到左边文件夹树的某一格上 = 放进那个文件夹。表照旧是 QTableWidget 的子类
（`tests/test_table_menu.py` 扫的是 QTableWidget，换成别的控件等于绕开「每张表都有右键菜单」那条扫描），只多一件事：

- **只在已经选中的行上按下去才开始拖**；在没选中的行上按下去照旧是框选（按住拖一路选下去）。Qt 缺省开了拖之后，在任何一行
  按下去一挪就拖起来了，人就再也框选不了几行——所以每次按下去之前看一眼：按在选中的行上、没按 Ctrl / Shift，这一下才开拖。
- 拖什么由用这张表的地方给（`set_drag_payload(函数)`，函数回一份 QMimeData 或 None），这张表不知道那是知识页还是别的
  （铁律 9：只管拖，业务一件不碰）；照 `ui/widgets/file_drag_table.py` 自己 `startDrag`，不走缺省那一套（缺省递交的是
  表格内部的单元格文字）。
- **只给复制**（`CopyAction`）：拖到别处不会把行搬走。

表自己不收放下来的东西（`DragOnly`）：文件拖到表上照旧往上交给页面（知识库那一页收文件就是导入）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import QAbstractItemView, QTableWidget


class RowDragTable(QTableWidget):
    """行能拖出去的表（见文件头）。"""

    def __init__(self, rows: int = 0, cols: int = 0, parent=None) -> None:
        super().__init__(rows, cols, parent)
        self._payload = None
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)
        # 平时关着：按在选中的行上那一下才打开（`mousePressEvent`），框选照旧
        self.setDragEnabled(False)

    def set_drag_payload(self, fn) -> None:
        """拖出去的东西：`fn()` 回一份 QMimeData（这一次拖的是选中的那几行），回 None 就不起拖。"""
        self._payload = fn

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt 的名字
        index = self.indexAt(event.position().toPoint()) if hasattr(event, "position") else self.indexAt(event.pos())
        mods = event.modifiers()
        on_selected = (event.button() == Qt.MouseButton.LeftButton and index.isValid() and self._payload is not None
                       and self.selectionModel() is not None and self.selectionModel().isSelected(index)
                       and not mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier))
        self.setDragEnabled(bool(on_selected))
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        super().mouseReleaseEvent(event)
        self.setDragEnabled(False)

    def startDrag(self, actions) -> None:  # noqa: N802, ARG002 - Qt 的签名
        """按住选中的行往外拖：交出 `set_drag_payload` 给的那一份，只给复制。"""
        try:
            mime = self._payload() if self._payload is not None else None
        except Exception:  # noqa: BLE001 - 拼不出就不起拖（拖不动比拖出一份坏东西好）
            mime = None
        if mime is None:
            return
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction)
