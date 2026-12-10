"""知识库「我的记忆」页签（2026-10-06，计划 wobbly-popping-storm 第 3 段）。

用户：「跨会话的个人长期记忆库很重要，这主要要作用于 ai 会话和用户在整理功能里面的意见管理。」
这一页让人看见、改掉、删掉自己记下的东西——记忆是会发给模型的，人得管得住它。
**只列自己的**（别人的记忆不摆）；没登录时一行都没有、状态那一行说事实（铁律 12：不写怎么用的说明）。
存取全在 `bll/knowledge/memory.py`，这一页零业务逻辑。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

#: 列名与每一行摆什么在 `bll/widgets/knowledge_text.py`（网页版同一份，2026-10-26）
from bll.widgets.knowledge_text import MEMORY_COLUMNS as COLUMNS  # noqa: E402


class MemoryPanel(QWidget):
    """`MemoryPanel(host)`：host 是知识库那一页（借它的 `_open_db`，同一套开库口径）。"""

    def __init__(self, host, parent=None) -> None:
        super().__init__(parent)
        self._host = host
        self._pages: list = []
        v = QVBoxLayout(self)
        v.setContentsMargins(9, 9, 9, 9)
        v.setSpacing(8)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setObjectName("memoryTable")
        self.table.setHorizontalHeaderLabels(list(COLUMNS))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(len(COLUMNS) - 1, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._on_select)
        # 右键菜单（每张表都要有，`tests/test_table_menu.py`）：记忆也是知识页那张表里的行，口径同「公司知识」
        from ui.widgets.table_menu import install_row_menu

        menu = install_row_menu(
            self.table, kind="knowledge_page", label="记忆",
            row_getter=self._row_dict, on_delete=self._menu_delete,
            on_result=lambda t: self.hint.setText(t))
        if hasattr(host, "ask_ai"):
            menu.ask_ai.connect(host.ask_ai)
        v.addWidget(self.table, stretch=3)

        self.body = QPlainTextEdit()
        self.body.setObjectName("memoryBody")
        v.addWidget(self.body, stretch=1)

        row = QHBoxLayout()
        self.save_btn = QPushButton("保存")
        self.save_btn.setObjectName("memorySave")
        self.save_btn.clicked.connect(self.save_selected)
        self.delete_btn = QPushButton("删除选中")
        self.delete_btn.setObjectName("memoryDelete")
        self.delete_btn.clicked.connect(self.delete_selected)
        self.refresh_btn = QPushButton("刷新")
        self.refresh_btn.clicked.connect(self.refresh)
        for b in (self.save_btn, self.delete_btn, self.refresh_btn):
            row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)

        self.hint = QLabel("")
        self.hint.setObjectName("memoryHint")
        self.hint.setWordWrap(True)
        v.addWidget(self.hint)

    # ---- 读 ----

    def refresh(self) -> None:
        from bll.knowledge import memory

        self._pages = []
        self.table.setRowCount(0)
        self.body.clear()
        if not memory.who():
            self.hint.setText(memory.NOT_LOGGED_IN)
            self._sync_buttons()
            return
        conn = self._host._open_db(self.hint)                 # noqa: SLF001 - 同一页的开库口径
        try:
            pages, why = memory.load_mine(conn)
        finally:
            if conn is not None:
                conn.close()
        self._pages = sorted(pages, key=lambda p: -int(p.db_id or 0))
        from bll.widgets.knowledge_text import memory_note, memory_values

        for page in self._pages:
            r = self.table.rowCount()
            self.table.insertRow(r)
            # 码一律翻成中文、翻不出说「某一格 / 某一种单据」，不摆原码（2026-10-07 放行审，铁律 6）
            for c, text in enumerate(memory_values(page)):
                self.table.setItem(r, c, QTableWidgetItem(text))
        if why and not self._pages:
            self.hint.setText(why)
        elif conn is None and self.hint.text():
            pass                                                 # 开库失败那句 `_open_db` 已经写上了
        else:
            self.hint.setText(memory_note(len(self._pages)))
        self._sync_buttons()

    def _row_dict(self, row: int) -> dict | None:
        if not 0 <= row < len(self._pages):
            return None
        page = self._pages[row]
        return {"id": page.db_id, "title": page.title, "body": page.body, "customer": page.customer}

    def _menu_delete(self, rows: list[dict]) -> str:
        from bll.knowledge import memory

        conn = self._host._open_db(self.hint)                 # noqa: SLF001
        if conn is None:
            return self.hint.text()
        try:
            said = memory.forget(conn, [r.get("id") for r in rows if r.get("id") is not None])
        finally:
            conn.close()
        self.refresh()
        return said

    def _selected(self) -> list:
        rows = sorted({i.row() for i in self.table.selectedItems()})
        return [self._pages[r] for r in rows if 0 <= r < len(self._pages)]

    def _on_select(self) -> None:
        from bll.widgets.knowledge_text import memory_editable

        picked = self._selected()
        # 常用值那种只摆「值」（`knowledge_text.memory_editable`）。格的中文叫法在列表那一列里。
        self.body.setPlainText(memory_editable(picked[0]) if len(picked) == 1 else "")
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        picked = self._selected()
        self.save_btn.setEnabled(len(picked) == 1)
        self.delete_btn.setEnabled(bool(picked))

    # ---- 写 ----

    def save_selected(self) -> None:
        from bll.knowledge import memory

        picked = self._selected()
        if len(picked) != 1:
            return
        page = picked[0]
        conn = self._host._open_db(self.hint)                 # noqa: SLF001
        if conn is None:
            return
        try:
            # 编辑框里常用值那种只有值、格不变（`memory.save_text`，网页版同一份）
            said = memory.save_text(conn, page, self.body.toPlainText())
        finally:
            conn.close()
        self.refresh()
        self.hint.setText(said)

    def delete_selected(self) -> None:
        from bll.knowledge import memory

        picked = self._selected()
        if not picked:
            return
        conn = self._host._open_db(self.hint)                 # noqa: SLF001
        if conn is None:
            return
        try:
            said = memory.forget(conn, [p.db_id for p in picked])
        finally:
            conn.close()
        self.refresh()
        self.hint.setText(said)
