"""成本模型系数的窗（2026-12-03 用户：「工厂不能自己改不了各种价格」，系数、舍入口径、起算面积 / 起步价 / 让价上限按公司存进公司库）。

设置「价目表」里点「成本模型系数…」弹这一扇（只给有「维护价格」的人）：
- 上面一格一格：用不用成本模型、玻璃密度、破损率、取材率与上下限、镀膜系数、短边 / 长边上限、价表上没有的宽度 / 厚度怎么靠、
  面积怎么算、面积 / 金额保留几位、面积进位步长、起算面积、起步价、让价上限——摆的是**现在报价用的那一份**；
- 中间一张「利润系数」表：一行一档（厚度下限 / 上限、长边下限 / 上限、系数），「加一行」「删掉选中的行」；
- 下面是改动记录（数据，新的在前）；「存」才写进公司库，「取消」什么都不改。

纯界面：读、核、存交给 `bll/pricing/company_params`（设置页给 `saver(params) -> (成没成, 一句)`，连库在那边）。
空着的格子 = 不设（同 pricing.yaml 里不写那一项）。只有名字、数据、结果（铁律 12）。QDialog，Win7 弹窗关真 exec 得到。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bll.numfmt import fmt_num
from bll.pricing import company_params as cp
from bll.widgets.theme import T
from ui.styles.loader import mark_table, set_btn_role, wire_button_cursors
from ui.widgets.note_line import NoteLine
from ui.widgets.tips import name_tip

TITLE = "成本模型系数"


def _text(value) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return fmt_num(value, 6) or str(value)
    return str(value)


class CostParamsDialog(QDialog):
    def __init__(self, values: dict, history: list[str], saver, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("costParamsDialog")
        self.setWindowTitle(TITLE)
        self.setModal(True)
        self.setMinimumSize(T.px(560), T.px(520))
        self._saver = saver
        self._edits: dict[tuple[str, str], QWidget] = {}

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(8))

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        inner = QVBoxLayout(body)
        inner.setContentsMargins(0, 0, T.px(6), 0)
        inner.setSpacing(T.px(8))
        form = QFormLayout()
        form.setHorizontalSpacing(T.px(10))
        form.setVerticalSpacing(T.px(6))
        for sec, key, name, kind in cp.FIELDS:
            value = (values.get(sec) or {}).get(key)
            if kind == "bool":
                w = QCheckBox()
                w.setChecked(bool(value) if value is not None else True)
            elif kind == "choice":
                w = QComboBox()
                for code, zh in cp.CHOICES[(sec, key)]:
                    w.addItem(zh, code)
                at = w.findData(str(value or ""))
                w.setCurrentIndex(at if at >= 0 else 0)
            else:
                w = QLineEdit(_text(value))
            w.setObjectName(f"costParam_{sec}_{key}")
            name_tip(w, name)
            self._edits[(sec, key)] = w
            form.addRow(QLabel(name), w)
        inner.addLayout(form)

        inner.addWidget(QLabel("利润系数"))
        self._profit = QTableWidget(0, len(cp.PROFIT_COLUMNS))
        self._profit.setObjectName("costParamsProfit")
        self._profit.setHorizontalHeaderLabels([n for _k, n in cp.PROFIT_COLUMNS])
        self._profit.verticalHeader().setVisible(False)
        self._profit.horizontalHeader().setStretchLastSection(True)
        self._profit.setMinimumHeight(T.px(160))
        mark_table(self._profit)
        for row in (values.get("cost_model") or {}).get("profit") or []:
            self._add_profit_row(row)
        inner.addWidget(self._profit)
        acts = QHBoxLayout()
        add = QPushButton("加一行")
        set_btn_role(add, "ghost")
        add.clicked.connect(lambda: self._add_profit_row({}))
        acts.addWidget(add)
        drop = QPushButton("删掉选中的行")
        set_btn_role(drop, "ghost")
        drop.clicked.connect(self._drop_profit_rows)
        acts.addWidget(drop)
        acts.addStretch()
        inner.addLayout(acts)

        inner.addWidget(QLabel("改动记录"))
        self._history = QListWidget()
        self._history.setObjectName("costParamsHistory")
        self._history.setMaximumHeight(T.px(110))
        for line in history or []:
            self._history.addItem(line)
        inner.addWidget(self._history)
        scroll.setWidget(body)
        col.addWidget(scroll, 1)

        self._note = NoteLine()
        self._note.setObjectName("costParamsNote")
        col.addWidget(self._note)
        bottom = QHBoxLayout()
        bottom.addStretch()
        cancel = QPushButton("取消")
        set_btn_role(cancel, "ghost")
        cancel.clicked.connect(self.reject)
        bottom.addWidget(cancel)
        self._save_btn = QPushButton("存")
        self._save_btn.setObjectName("costParamsSave")
        set_btn_role(self._save_btn, "primary")
        self._save_btn.setAutoDefault(False)
        self._save_btn.clicked.connect(self.save)
        bottom.addWidget(self._save_btn)
        col.addLayout(bottom)
        wire_button_cursors(self)

    # ---------------------------------------------------------------- 利润系数表

    def _add_profit_row(self, row: dict) -> None:
        r = self._profit.rowCount()
        self._profit.insertRow(r)
        for c, (key, _name) in enumerate(cp.PROFIT_COLUMNS):
            self._profit.setItem(r, c, QTableWidgetItem(_text(row.get(key))))

    def _drop_profit_rows(self) -> None:
        rows = sorted({i.row() for i in self._profit.selectedIndexes()}, reverse=True)
        if not rows:
            self._note.setText("没有选中行。")
            return
        for r in rows:
            self._profit.removeRow(r)
        self._note.setText("")

    # ---------------------------------------------------------------- 交出去

    def params(self) -> dict:
        """表单上眼下填的那一份（三段；空着的格子不写）。"""
        out: dict = {sec: {} for sec in cp.SECTIONS}
        for (sec, key), w in self._edits.items():
            if isinstance(w, QCheckBox):
                out[sec][key] = w.isChecked()
            elif isinstance(w, QComboBox):
                out[sec][key] = w.currentData()
            else:
                text = w.text().strip()
                if text:
                    out[sec][key] = text
        rows = []
        for r in range(self._profit.rowCount()):
            row = {}
            for c, (key, _name) in enumerate(cp.PROFIT_COLUMNS):
                item = self._profit.item(r, c)
                text = item.text().strip() if item is not None else ""
                if text:
                    row[key] = text
            if row:
                rows.append(row)
        out["cost_model"]["profit"] = rows
        return out

    def save(self) -> str:
        ok, said = self._saver(self.params())
        self._note.setText(said)
        if ok:
            self.accept()
        return said
