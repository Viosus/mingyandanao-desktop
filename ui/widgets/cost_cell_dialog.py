"""成本模型价表「加一格」的窗（2026-12-03 用户：「工厂不能自己改不了各种价格」——原先新的一档 / 新的一类只能靠种子文件导入）。

设置「价目表」里点「加一格…」弹这一扇（只给有「维护价格」的人）：
- 「哪一类」下拉（原片价、中空、SGP 胶片、带料 SGP 胶片、打孔……，`bll/pricing/cost_schema.CHARGES`）；
- 下面是这一类有的那几格（厚度、间隔条、长边上下限……），字的那几格是能自己打字的下拉（缺省几种 + 价表里写过的）；
- 「金额」与单位；「加上」才写库，加不上的原因写在窗底下那一行。
在成本模型那张表上选中了一格再点，就照那一格先填好（16A 照 18A 那一格改一个数就行）。

纯界面：核与写交给设置页给的 `saver(charge, values, amount) -> (编号或 None, 一句)`（`price_updates.add_cell`，连库在那边）。
只有名字、数据、结果（铁律 12）。QDialog，Win7 弹窗关真 exec 得到。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from bll.numfmt import fmt_num
from bll.pricing import cost_schema as cs
from bll.pricing.books import UNIT_ZH
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.note_line import NoteLine
from ui.widgets.tips import name_tip

TITLE = "加一格"


def _text(value) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return fmt_num(value, 6) or str(value)
    return str(value)


class CostCellDialog(QDialog):
    def __init__(self, cells: list[dict], template: dict | None, saver, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("costCellDialog")
        self.setWindowTitle(TITLE)
        self.setModal(True)
        self.setMinimumWidth(T.px(420))
        self._cells = list(cells or [])
        self._saver = saver
        self._template = dict(template or {})
        self._edits: dict[str, QWidget] = {}
        self.added_id: int | None = None

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(8))
        top = QFormLayout()
        self._charge = QComboBox()
        self._charge.setObjectName("costCellCharge")
        name_tip(self._charge, "哪一类")
        for code, zh in cs.charge_list():
            self._charge.addItem(zh, code)
        top.addRow(QLabel("哪一类"), self._charge)
        col.addLayout(top)

        self._form_host = QWidget()
        self._form = QFormLayout(self._form_host)
        self._form.setContentsMargins(0, 0, 0, 0)
        self._form.setVerticalSpacing(T.px(6))
        col.addWidget(self._form_host)

        amount_row = QHBoxLayout()
        self._amount = QLineEdit(_text(self._template.get("amount")))
        self._amount.setObjectName("costCellAmount")
        name_tip(self._amount, "金额")
        amount_row.addWidget(QLabel("金额"))
        amount_row.addWidget(self._amount, 1)
        self._unit = QLabel("")
        self._unit.setObjectName("costCellUnit")
        amount_row.addWidget(self._unit)
        col.addLayout(amount_row)

        self._note = NoteLine()
        self._note.setObjectName("costCellNote")
        col.addWidget(self._note)
        bottom = QHBoxLayout()
        bottom.addStretch()
        cancel = QPushButton("取消")
        set_btn_role(cancel, "ghost")
        cancel.clicked.connect(self.reject)
        bottom.addWidget(cancel)
        self._ok = QPushButton("加上")
        self._ok.setObjectName("costCellAdd")
        set_btn_role(self._ok, "primary")
        self._ok.setAutoDefault(False)
        self._ok.clicked.connect(self.add)
        bottom.addWidget(self._ok)
        col.addLayout(bottom)

        at = self._charge.findData(str(self._template.get("charge") or ""))
        self._charge.setCurrentIndex(at if at >= 0 else 0)
        self._charge.currentIndexChanged.connect(lambda _i: self._fill_form())
        self._fill_form()
        wire_button_cursors(self)

    # ---------------------------------------------------------------- 表单

    def charge(self) -> str:
        return str(self._charge.currentData() or "")

    def _fill_form(self) -> None:
        while self._form.rowCount():
            self._form.removeRow(0)
        self._edits = {}
        charge = self.charge()
        same = self._template.get("charge") == charge
        for key in cs.keys_of(charge):
            name = cs.KEY_ZH.get(key, key)
            value = _text(self._template.get(key)) if same else ""
            if key in cs.NUMERIC:
                w = QLineEdit(value)
            else:
                w = QComboBox()
                w.setEditable(True)
                w.addItem("")
                for s in cs.suggestions(charge, key, self._cells):
                    w.addItem(s)
                w.setCurrentText(value)
            w.setObjectName(f"costCell_{key}")
            name_tip(w, name)
            self._edits[key] = w
            self._form.addRow(QLabel(name), w)
        self._unit.setText(UNIT_ZH.get(cs.unit_of(charge), ""))
        if not same:
            self._amount.clear()

    def values(self) -> dict:
        out = {}
        for key, w in self._edits.items():
            text = (w.currentText() if isinstance(w, QComboBox) else w.text()).strip()
            if text:
                out[key] = text
        return out

    def add(self) -> str:
        rule_id, said = self._saver(self.charge(), self.values(), self._amount.text().strip())
        self._note.setText(said)
        if rule_id is not None:
            self.added_id = rule_id
            self.accept()
        return said
