"""外协单的确认窗：哪几片外协由人勾，外协厂家、工序、日期、备注、单价在同一扇窗里补（2026-11-23）。

用户：「需要能手工点外协的几张，起码要有调整的办法。外协单生成的时候要自动弹出让用户进行确认和内容补写，以防工艺审查出问题。」

摆法
----
- 上面四格：外协厂家、外协工序、委托日期（点月历）、交货日期（点月历，也能写一句约定）。
- 中间一棵树：一种产品一组（组那一行的勾管它下面全部的行；最右一格是这一种的单价，那一种的每一片都用它），
  组下面一片一行：编号、高度、宽度、数量、工艺审核对这一行的结论与理由（数据；全文在悬停里）。
  **工艺审核判「外协」的行缺省勾着，人勾上 / 去掉的说了算**——没有结论的行照样能勾。
- 下面：已勾几行（数据）、备注（多行，先放合同上说工艺的那几行）、「确认」「取消」。

零业务逻辑：摆的是 `bll/inbox/outsource_doc.Choice`，`answer()` 交回 `outsource_doc.apply_answer` 认的那个样子；
存不存、存哪儿、出不出文件由调用方（资源页的合同预览、整理页）办。

别退回去的
----------
1. **卖给客户的价不在这扇窗里**：单价那一格只放人以前在外协单上定过的价（`Choice.prices`），空着开。
2. 「确认」在一行都没勾时灰着（没有外协的玻璃就没有外协单）；单价写的不是数不收、那一行结果说是哪一个。
3. 抬头那几格只交人动过的（备注没动就不交：没存过的备注跟着合同上的加工要求走）；委托日期确认那一刻定下来，恒交。
4. `QDialog` 不是 `QMessageBox`（后者在 PySide2 + offscreen 上必段错误）；进 Win7 弹窗关。

铁律 12：窗上只有名字（格的名字、列名、键）与数据（那几行、结论与理由、已勾几行），外加人点了之后的一句结果。
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from bll.inbox import outsource_doc as od
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role
from ui.widgets.date_field import DateField
from ui.widgets.note_line import NoteLine
from ui.widgets.tips import item_data_tip

#: 一行认谁挂在哪个角色上
KEY_ROLE = Qt.ItemDataRole.UserRole + 51
#: 列：编号 / 高度 / 宽度 / 数量 / 工艺审核 / 单价
_COL_NO, _COL_H, _COL_W, _COL_QTY, _COL_REVIEW, _COL_PRICE = range(6)
#: 窗的大小、备注框的高、「工艺审核」那一列的宽、一片那一行的高（像素，随字号缩放；手感参数）
_MIN_W, _MIN_H, _REMARK_PX, _REVIEW_PX, _ROW_PX = 960, 620, 96, 250, 30
#: 产品名称空着的那一组写什么（铁律 3：缺值如实说；网页版同一句）
_NO_NAME = od.NO_NAME


class OutsourceConfirmDialog(QDialog):
    """确认外协单。`exec()` 回 Accepted 之后 `answer()` 是人定的那一份。"""

    def __init__(self, choice, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("outsourceConfirm")
        self.setWindowTitle(od.CONFIRM_TITLE)
        self._choice = choice
        self._priced = bool(getattr(choice, "priced", True))
        self._head0 = {k: str(v or "") for k, v in (getattr(choice, "head", None) or {}).items()}
        self._rows: list[QTreeWidgetItem] = []
        self._price_edits: dict[str, QLineEdit] = {}
        self._build()
        self._sync()

    # ------------------------------------------------------------ 摆

    def _build(self) -> None:
        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        v.setSpacing(T.px(10))

        grid = QGridLayout()
        grid.setHorizontalSpacing(T.px(8))
        grid.setVerticalSpacing(T.px(8))
        self._outsourcer = QLineEdit(self._head0.get("outsourcer", ""))
        self._process = QLineEdit(self._head0.get("outsource_process", ""))
        self._order_date = DateField(od.HEAD_LABELS["order_date"], text=self._head0.get("order_date", ""))
        self._delivery = DateField(od.HEAD_LABELS["delivery_date"], text=self._head0.get("delivery_date", ""),
                                   editable=True)
        fields = (("outsourcer", self._outsourcer), ("outsource_process", self._process),
                  ("order_date", self._order_date), ("delivery_date", self._delivery))
        for i, (key, edit) in enumerate(fields):
            edit.setObjectName(f"outsourceConfirm_{key}")
            edit.setAccessibleName(od.HEAD_LABELS[key])
            label = QLabel(od.HEAD_LABELS[key])
            label.setObjectName("outsourceConfirmField")
            grid.addWidget(label, i // 2, (i % 2) * 2)
            grid.addWidget(edit, i // 2, (i % 2) * 2 + 1)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        v.addLayout(grid)

        tree = QTreeWidget()
        tree.setObjectName("outsourceConfirmRows")
        tree.setColumnCount(6)
        tree.setHeaderLabels([od.COLUMNS["glass_no"], od.COLUMNS["height"], od.COLUMNS["width"],
                              od.COLUMNS["qty"], od.COLUMNS["review"], od.COLUMNS["price"]])
        tree.setRootIsDecorated(True)
        tree.setUniformRowHeights(False)
        tree.setSelectionMode(QTreeWidget.SelectionMode.NoSelection)
        tree.setColumnHidden(_COL_PRICE, not self._priced)
        head = tree.header()
        head.setStretchLastSection(False)
        head.setSectionResizeMode(_COL_NO, QHeaderView.ResizeMode.Stretch)
        for col in (_COL_H, _COL_W, _COL_QTY):
            head.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        # 产品名称写在第一列（一长串全称），所以伸缩的只有它；「工艺审核」定宽、拖得动，全文在悬停里
        head.setSectionResizeMode(_COL_REVIEW, QHeaderView.ResizeMode.Interactive)
        head.setSectionResizeMode(_COL_PRICE, QHeaderView.ResizeMode.Fixed)
        tree.setColumnWidth(_COL_REVIEW, T.px(_REVIEW_PX))
        tree.setColumnWidth(_COL_PRICE, T.px(132))
        self._tree = tree
        self._fill_rows()
        tree.itemChanged.connect(self._on_item_changed)
        v.addWidget(tree, 1)

        self._count = NoteLine("")
        self._count.setObjectName("outsourceConfirmCount")
        v.addWidget(self._count)

        label = QLabel(od.HEAD_LABELS["requirements"])
        label.setObjectName("outsourceConfirmField")
        v.addWidget(label)
        self._remark = QPlainTextEdit(self._head0.get("requirements", ""))
        self._remark.setObjectName("outsourceConfirm_requirements")
        self._remark.setAccessibleName(od.HEAD_LABELS["requirements"])
        self._remark.setFixedHeight(T.px(_REMARK_PX))
        self._remark.setTabChangesFocus(True)
        v.addWidget(self._remark)

        # 结果行：闲着是空的；人点了「确认」而单价写的不是数时说是哪一个
        self._said = NoteLine("")
        self._said.setObjectName("outsourceConfirmSaid")
        v.addWidget(self._said)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self._ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self._ok.setText(od.CONFIRM_LABEL)
        self._ok.setObjectName("outsourceConfirmOk")
        set_btn_role(self._ok, "primary")
        cancel = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        cancel.setText("取消")
        # 在输入框里按回车不当成点了「确认」（那几格多半还没补完）
        self._ok.setAutoDefault(False)
        self._ok.setDefault(False)
        cancel.setAutoDefault(False)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)
        self.setMinimumSize(T.px(_MIN_W), T.px(_MIN_H))

    def _fill_rows(self) -> None:
        """一种产品一组（照第一次出现的先后），组下面一片一行。"""
        tree = self._tree
        groups: dict[str, QTreeWidgetItem] = {}
        prices = getattr(self._choice, "prices", None) or {}
        tree.blockSignals(True)
        try:
            for cand in getattr(self._choice, "rows", None) or []:
                config = str(cand.config or "")
                group = groups.get(config)
                if group is None:
                    group = QTreeWidgetItem(tree)
                    group.setText(_COL_NO, config or _NO_NAME)
                    item_data_tip(group, config or _NO_NAME, _COL_NO)
                    group.setFlags((group.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
                                   & ~Qt.ItemFlag.ItemIsSelectable)
                    group.setCheckState(_COL_NO, Qt.CheckState.Unchecked)
                    font = group.font(_COL_NO)
                    font.setBold(True)
                    group.setFont(_COL_NO, font)
                    groups[config] = group
                    if self._priced:
                        edit = QLineEdit(str(prices.get(config) or ""))
                        edit.setObjectName("outsourceConfirmPrice")
                        edit.setAccessibleName(od.COLUMNS["price"])
                        edit.textEdited.connect(lambda _t: self._said.setText(""))
                        self._price_edits[config] = edit
                        tree.setItemWidget(group, _COL_PRICE, edit)
                row = QTreeWidgetItem(group)
                row.setData(_COL_NO, KEY_ROLE, cand.key)
                row.setText(_COL_NO, cand.glass_no)
                row.setText(_COL_H, cand.height)
                row.setText(_COL_W, cand.width)
                row.setText(_COL_QTY, cand.qty)
                review = cand.review_text()
                row.setText(_COL_REVIEW, review)
                full = cand.review_full()
                if full and full != review or len(full) > 16:
                    item_data_tip(row, full, _COL_REVIEW)
                if len(cand.glass_no) > 16:
                    item_data_tip(row, cand.glass_no, _COL_NO)
                row.setSizeHint(_COL_NO, QSize(0, T.px(_ROW_PX)))
                row.setFlags((row.flags() | Qt.ItemFlag.ItemIsUserCheckable) & ~Qt.ItemFlag.ItemIsSelectable)
                row.setCheckState(_COL_NO, Qt.CheckState.Checked if cand.picked else Qt.CheckState.Unchecked)
                for col in (_COL_H, _COL_W, _COL_QTY):
                    row.setTextAlignment(col, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self._rows.append(row)
        finally:
            tree.blockSignals(False)
        tree.expandAll()

    # ------------------------------------------------------------ 状态

    def _on_item_changed(self, _item, column: int) -> None:
        if column == _COL_NO:
            self._sync()

    def picked(self) -> list[str]:
        """现在勾着的那几行（行键，照窗里的先后）。"""
        return [str(row.data(_COL_NO, KEY_ROLE)) for row in self._rows
                if row.checkState(_COL_NO) == Qt.CheckState.Checked]

    def _sync(self) -> None:
        n = len(self.picked())
        self._count.setText(od.PICKED_SHAPE.format(n=n))
        self._ok.setEnabled(n > 0)

    def _on_accept(self) -> None:
        from bll.numfmt import parse_num

        if not self.picked():
            return
        for edit in self._price_edits.values():
            text = edit.text().strip()
            if text and parse_num(text) is None:
                self._said.setText(od.PRICE_NOT_A_NUMBER.format(text=text))
                edit.setFocus()
                return
        self.accept()

    # ------------------------------------------------------------ 交回

    def answer(self) -> dict:
        """人定的那一份（`outsource_doc.apply_answer` 认的样子）：勾的行、缺省勾的行、动过的抬头格、按产品的单价。"""
        now = {"outsourcer": self._outsourcer.text().strip(), "outsource_process": self._process.text().strip(),
               "order_date": self._order_date.text().strip(), "delivery_date": self._delivery.text().strip(),
               "requirements": self._remark.toPlainText().rstrip()}
        head = {k: v for k, v in now.items() if v != self._head0.get(k, "").rstrip()}
        head["order_date"] = now["order_date"]            # 委托日期确认那一刻定下来
        out = {"picked": self.picked(), "defaults": list(getattr(self._choice, "defaults", None) or []), "head": head}
        if self._priced:
            before = getattr(self._choice, "prices", None) or {}
            out["prices"] = {config: edit.text().strip() for config, edit in self._price_edits.items()
                             if edit.text().strip() != str(before.get(config) or "").strip()}
        return out


__all__ = ["OutsourceConfirmDialog", "KEY_ROLE"]
