"""审单详情「钢化」那一行旁边的「逐片…」那扇窗（2026-12-07 用户第 12 条，判据与存取在 `bll/inbox/temper_pick`）。

用户原话：「在ai审单界面，每一片玻璃都应该能单独选择钢化类型，包括每一片玻璃里的不同片也有不同的钢化类型。
当然，肯定需要保留现在的一起选钢化类型的模式。」

一棵树：第一列是玻璃（同一种配置一组「6mm钢化+12A+6mm钢化（12 行）」，组能展开到每一行），后面每一片玻璃一列（「第1片」「第2片」…，
几片的组都对齐成一格一格；三片的组比两片的多一格）。每个下拉第一项是「这一级不选、照上一级」：组那一级写「资料：全钢」
（一起选过就是「一起选：全钢」），行那一级写「同组：全钢」（组那一级改了，行的这一项跟着改字）。
哪一级算数：单行 > 组 > 一起选 > 资料（`temper_pick.prepare`）。窗里**一格都不替人选**：下拉一开始摆的是存着的选择，
没选过的摆「照上一级」（铁律 3）。

行的下拉展开那一组时才建（一组几百行，一进窗就建几千个下拉太慢）；没展开过的行，存的时候不交（存着的照旧）。
窗上的字取自 `temper_pick.TEXTS`（网页版同一份）。`exec()` 之后看 `action`（save / 空串）与 `picks()`。只有名字与数据（铁律 12）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QPushButton, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from bll.inbox import temper_pick
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.min_rows import keep_rows
from ui.widgets.tips import name_tip

_ROLE = Qt.ItemDataRole.UserRole
#: 每一片那一列多宽（下拉放得下「一起选：不钢化」）
_PANE_COL_W = 168


class _NoWheelCombo(QComboBox):
    """滚轮一律不收（同审单详情「值」那一格的下拉）：滚这棵树时指针扫过下拉，不许替人换了选择。"""

    def wheelEvent(self, event) -> None:  # noqa: N802
        event.ignore()


class _RowCombos:
    """一行（组或一行玻璃）每一片一个下拉，各占一列：第一项「照上一级」（数据是空串），后面四种。"""

    def __init__(self, tree: QTreeWidget, item: QTreeWidgetItem, layers: list, fallbacks: list, picks: list,
                 options: list) -> None:
        self.combos: list[QComboBox] = []
        for i, layer in enumerate(layers):
            combo = _NoWheelCombo()
            combo.setObjectName("temperPickCombo")
            name_tip(combo, str(layer.get("name") or ""))
            combo.addItem(str(fallbacks[i] if i < len(fallbacks) else ""), "")
            for opt in options:
                combo.addItem(str(opt), str(opt))
            want = str(picks[i] if i < len(picks) else "")
            combo.setCurrentIndex(max(0, combo.findData(want)) if want else 0)
            holder = QWidget()
            holder.setObjectName("temperPickCell")
            row = QHBoxLayout(holder)
            row.setContentsMargins(T.px(4), T.px(2), T.px(4), T.px(2))
            row.addWidget(combo)
            tree.setItemWidget(item, 1 + i, holder)
            self.combos.append(combo)

    def values(self) -> list:
        return [str(c.currentData() or "") for c in self.combos]

    def set_fallback(self, i: int, text: str) -> None:
        if 0 <= i < len(self.combos):
            self.combos[i].setItemText(0, text)


class TemperPickDialog(QDialog):
    """逐片选钢化（见文件头）。`data` = `temper_pick.dialog_data` 那一份（电脑版、网页版同一份）。"""

    def __init__(self, parent: QWidget | None, data: dict) -> None:
        super().__init__(parent)
        self.setObjectName("temperPickDialog")
        texts = dict((data or {}).get("texts") or temper_pick.TEXTS)
        self._texts = texts
        self.setWindowTitle(str(texts.get("title") or ""))
        self.action = ""
        self._data = data or {}
        self._all = str(self._data.get("all") or "")
        self._options = list(self._data.get("options") or temper_pick.LABELS)
        self._groups: dict = {}            # 组键 → 那一组的数据
        self._group_cells: dict = {}       # 组键 → _RowCombos
        self._row_cells: dict = {}         # 行键 → (组键, _RowCombos)
        panes = max([len(g.get("layers") or []) for g in self._data.get("groups") or []] + [1])
        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(16), T.px(16), T.px(16), T.px(16))
        v.setSpacing(T.px(10))
        tree = QTreeWidget()
        tree.setObjectName("temperPickTree")
        tree.setColumnCount(1 + panes)
        tree.setHeaderLabels([str(texts.get("glass") or "")]
                             + [str(texts.get("pane") or "").format(i=i) for i in range(1, panes + 1)])
        tree.setUniformRowHeights(False)
        tree.setWordWrap(True)
        tree.setAlternatingRowColors(True)
        tree.setColumnWidth(0, T.px(300))
        for i in range(panes):
            tree.setColumnWidth(1 + i, T.px(_PANE_COL_W))
        tree.header().setStretchLastSection(False)
        keep_rows(tree)
        self._tree = tree
        for g in self._data.get("groups") or []:
            self._add_group(g)
        tree.itemExpanded.connect(self._on_expanded)
        v.addWidget(tree, stretch=1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("取消")
        set_btn_role(cancel, "muted")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        save = QPushButton("保存")
        set_btn_role(save, "primary")
        save.setObjectName("temperPickSave")
        save.clicked.connect(self._save)
        save.setDefault(True)
        buttons.addWidget(save)
        v.addLayout(buttons)
        self.resize(T.px(300 + _PANE_COL_W * panes + 64), T.px(560))
        wire_button_cursors(self)

    # ------------------------------------------------------------ 摆

    def _add_group(self, g: dict) -> None:
        key = str(g.get("key") or "")
        self._groups[key] = g
        it = QTreeWidgetItem(self._tree, [str(g.get("text") or g.get("config") or "")])
        it.setData(0, _ROLE, ("group", key))
        layers = list(g.get("layers") or [])
        if not layers:
            it.setText(1, str(self._texts.get("unreadable") or ""))
        else:
            docs = [str(layer.get("doc") or "") for layer in layers]
            fallbacks = [temper_pick.fallback_text(d, all_value=self._all, group=True) for d in docs]
            cell = _RowCombos(self._tree, it, layers, fallbacks, list(g.get("picks") or []), self._options)
            for i, combo in enumerate(cell.combos):
                combo.currentIndexChanged.connect(lambda _x, k=key, n=i: self._sync_rows(k, n))
            self._group_cells[key] = cell
        for r in g.get("rows") or []:
            child = QTreeWidgetItem(it, [str(r.get("text") or r.get("label") or "")])
            child.setData(0, _ROLE, ("row", str(r.get("key") or "")))
        more = int(g.get("more") or 0)
        if more:
            child = QTreeWidgetItem(it, [str(self._texts.get("more") or "").format(n=more)])
            child.setData(0, _ROLE, None)

    def _level(self, gkey: str) -> list:
        """组那一级每一片眼下算哪一种（窗里组的下拉选了就是它，没选就照一起选 / 资料）。"""
        g = self._groups.get(gkey) or {}
        docs = [str(layer.get("doc") or "") for layer in g.get("layers") or []]
        cell = self._group_cells.get(gkey)
        picked = cell.values() if cell is not None else [""] * len(docs)
        return [picked[i] or self._all or docs[i] for i in range(len(docs))]

    def _on_expanded(self, item: QTreeWidgetItem) -> None:
        tag = item.data(0, _ROLE)
        if not (isinstance(tag, tuple) and tag[0] == "group"):
            return
        gkey = tag[1]
        g = self._groups.get(gkey) or {}
        layers = list(g.get("layers") or [])
        if not layers:
            return
        rows = {str(r.get("key") or ""): r for r in g.get("rows") or []}
        level = self._level(gkey)
        for i in range(item.childCount()):
            child = item.child(i)
            ctag = child.data(0, _ROLE)
            if not (isinstance(ctag, tuple) and ctag[0] == "row") or ctag[1] in self._row_cells:
                continue
            r = rows.get(ctag[1]) or {}
            fallbacks = [temper_pick.fallback_text(x, group=False) for x in level]
            cell = _RowCombos(self._tree, child, layers, fallbacks, list(r.get("picks") or []), self._options)
            self._row_cells[ctag[1]] = (gkey, cell)
        wire_button_cursors(self)

    def _sync_rows(self, gkey: str, i: int) -> None:
        """组那一级改了：这一组每一行下拉的「照上一级」那一项跟着改字。"""
        level = self._level(gkey)
        text = temper_pick.fallback_text(level[i] if i < len(level) else "", group=False)
        for _rk, (gk, cell) in self._row_cells.items():
            if gk == gkey:
                cell.set_fallback(i, text)

    # ------------------------------------------------------------ 取值

    def picks(self) -> tuple[dict, dict]:
        """（每一组, 每一行）的选择：{键: [每一片]}。只交摆出来的（行的下拉没建过的不交，存着的照旧）。"""
        groups = {k: cell.values() for k, cell in self._group_cells.items()}
        pieces = {k: cell.values() for k, (_g, cell) in self._row_cells.items()}
        return groups, pieces

    def _save(self) -> None:
        self.action = "save"
        self.accept()
