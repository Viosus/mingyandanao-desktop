"""「核对项」那一扇：进到一份文件里，勾这一次要核的那几行、那几样（2026-11-04 用户：「提要求的方法最好包括打字、
进入文件选中需要核查的项目」）。

核对框里每份读得出东西的文件，文件名下面一格「核对项：全部」，点开就是这一扇：
- 上面一排勾选框是**这份文件里有的样子**（尺寸、数量、单价…；普通表格是它的列名），缺省全勾 = 样样都核；
- 下面一张表是**这份文件读出来的一行一行**（编号、工作表、宽、高、数量、单价、配置），第一列勾选，缺省全勾 = 每一片都核；
  「搜索」只是把表里的行筛给人看，勾没勾不变；「全选」「全不选」管的是眼前筛出来的那几行。
- 「确定」才算数，「取消」什么都不改。

窗上只有名字（铁律 12）：没有说明、没有举例。行与样子都来自 `bll/check/focus.FileCatalog`（核对跑完时各框读出来的，
页面交给框），本窗一个数不算、不读文件。交回的是 `{"items": [...], "aspects": [...], "columns": [...]}`——全勾的那一格交空
（= 不限）。QDialog 不是 QMessageBox（后者在 PySide2 + offscreen 上必段错误，Win7 弹窗关真 exec 得到这一扇）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bll.check import focus as focus_mod
from bll.widgets.theme import T
from ui.styles.loader import mark_table, set_btn_role, wire_button_cursors
from ui.widgets.brain.choice_chips import FlowLayout
from ui.widgets.tips import bare_placeholder, item_data_tip

_KEY_ROLE = Qt.ItemDataRole.UserRole


class CheckItemsDialog(QDialog):
    def __init__(self, catalog_file, pick: dict | None = None, *, display_name: str = "",
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("checkItemsDialog")
        self._file = catalog_file
        pick = pick if isinstance(pick, dict) else {}
        name = display_name or getattr(catalog_file, "name", "") or ""
        self.setWindowTitle(f"{focus_mod.ITEMS_TITLE} · {name}" if name else focus_mod.ITEMS_TITLE)
        self.setModal(True)
        self.setMinimumSize(T.px(560), T.px(460))

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(10))

        # ---- 要核的样子（普通表格是它的列） ----
        self._by_column = getattr(catalog_file, "kind", "") == "table"
        if self._by_column:
            options = [(c, c) for c in getattr(catalog_file, "columns", []) or []
                       if c != getattr(catalog_file, "key_header", "")]
            want = set(pick.get("columns") or [])
        else:
            options = [(k, focus_mod.ASPECT_ZH[k]) for k in getattr(catalog_file, "aspects", []) or []
                       if k in focus_mod.ASPECT_ZH]
            want = set(pick.get("aspects") or [])
        self._checks: list[tuple[str, QCheckBox]] = []
        if options:
            row = QWidget()
            flow = FlowLayout(row, spacing=T.px(10))
            for key, label in options:
                box = QCheckBox(label)
                box.setChecked(not want or key in want)
                box.setObjectName("checkItemsAspect")
                flow.addWidget(box)
                self._checks.append((key, box))
            col.addWidget(row)

        # ---- 一行一行 ----
        rows = list(getattr(catalog_file, "rows", []) or [])
        self._show = list(getattr(catalog_file, "show", []) or []) or ["编号"]
        if rows:
            self._search = QLineEdit()
            self._search.setObjectName("checkItemsSearch")
            bare_placeholder(self._search, focus_mod.SEARCH)
            self._search.setClearButtonEnabled(True)
            self._search.textChanged.connect(self._filter_rows)
            col.addWidget(self._search)
        else:
            self._search = None
        self._table = QTableWidget(len(rows), len(self._show))
        self._table.setObjectName("checkItemsTable")
        self._table.setHorizontalHeaderLabels(self._show)
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.horizontalHeader().setStretchLastSection(True)
        mark_table(self._table)
        picked = {focus_mod.fold(k) for k in pick.get("items") or []}
        for r, cat_row in enumerate(rows):
            for c, head in enumerate(self._show):
                text = str(cat_row.cells.get(head, "") or "")
                item = QTableWidgetItem(text)
                if c == 0:
                    item.setData(_KEY_ROLE, cat_row.key)
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    on = not picked or focus_mod.fold(cat_row.key) in picked
                    item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
                item_data_tip(item, text)
                self._table.setItem(r, c, item)
        self._table.resizeColumnsToContents()
        self._table.setVisible(bool(rows))
        col.addWidget(self._table, 1)
        if not rows:
            col.addStretch(1)

        # ---- 底下一排 ----
        bar = QHBoxLayout()
        if rows:
            self._all_on = QPushButton(focus_mod.ALL_ON)
            set_btn_role(self._all_on, "ghost")
            self._all_on.clicked.connect(lambda: self.set_all(True))
            bar.addWidget(self._all_on)
            self._all_off = QPushButton(focus_mod.ALL_OFF)
            set_btn_role(self._all_off, "ghost")
            self._all_off.clicked.connect(lambda: self.set_all(False))
            bar.addWidget(self._all_off)
            #: 勾了几行（数据）
            self._count = QLabel("")
            self._count.setObjectName("checkItemsCount")
            self._count.setProperty("class", "infoText")
            bar.addWidget(self._count)
            self._table.itemChanged.connect(lambda _i: self._sync_count())
        else:
            self._count = None
        bar.addStretch()
        cancel = QPushButton(focus_mod.CANCEL)
        set_btn_role(cancel, "ghost")
        cancel.clicked.connect(self.reject)
        bar.addWidget(cancel)
        ok = QPushButton(focus_mod.OK)
        set_btn_role(ok, "primary")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        bar.addWidget(ok)
        col.addLayout(bar)
        self._sync_count()
        wire_button_cursors(self)

    # ---------------------------------------------------------------- 动作

    def _filter_rows(self, text: str) -> None:
        want = focus_mod.fold(text)
        for r in range(self._table.rowCount()):
            hay = "".join(focus_mod.fold((self._table.item(r, c) or QTableWidgetItem()).text())
                          for c in range(self._table.columnCount()))
            self._table.setRowHidden(r, bool(want) and want not in hay)

    def set_all(self, on: bool) -> None:
        """「全选」「全不选」：只管眼前筛出来的那几行。"""
        state = Qt.CheckState.Checked if on else Qt.CheckState.Unchecked
        self._table.blockSignals(True)
        for r in range(self._table.rowCount()):
            if not self._table.isRowHidden(r):
                item = self._table.item(r, 0)
                if item is not None:
                    item.setCheckState(state)
        self._table.blockSignals(False)
        self._sync_count()

    def set_row_checked(self, key: str, on: bool) -> None:
        for r in range(self._table.rowCount()):
            item = self._table.item(r, 0)
            if item is not None and focus_mod.fold(item.data(_KEY_ROLE)) == focus_mod.fold(key):
                item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)

    def _sync_count(self) -> None:
        if self._count is None:
            return
        total = self._table.rowCount()
        on = sum(1 for r in range(total)
                 if (self._table.item(r, 0) is not None
                     and self._table.item(r, 0).checkState() == Qt.CheckState.Checked))
        self._count.setText(f"{on} / {total}")

    # ---------------------------------------------------------------- 结果

    def pick(self) -> dict:
        """勾的结果。全勾的那一格交空（= 不限）；一行都没勾当没限编号（一份文件一片都不核等于没放它）。"""
        keys, on = [], []
        for r in range(self._table.rowCount()):
            item = self._table.item(r, 0)
            if item is None:
                continue
            key = str(item.data(_KEY_ROLE) or "")
            if key and key not in keys:
                keys.append(key)
                if item.checkState() == Qt.CheckState.Checked:
                    on.append(key)
        items = on if on and len(on) < len(keys) else []
        checked = [k for k, box in self._checks if box.isChecked()]
        limited = checked if checked and len(checked) < len(self._checks) else []
        out = {"items": items, "aspects": [], "columns": []}
        out["columns" if self._by_column else "aspects"] = limited
        return out
