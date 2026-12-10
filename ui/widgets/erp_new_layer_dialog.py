"""「新建这一层」那一窗（2026-12-04，`bll/erp_api/new_layer`）：合同上某一层 ERP 里哪个产品都没有，照 ERP「产品定义」窗那几格挑一层新的。

用户 2026-12-04：「胶深也需要能新建啊，所有在erp里可以新建的都需要能新建」，问过之后勾了「半成品（某一层）」。在「新建产品」那一窗
（`erp_new_product_dialog`）某一层的下拉里挑「新建这一层」就开它：
- 照这一层的种类摆 ERP 产品定义窗那几格：玻璃 = 厚度、颜色、强化、第一面、第二面、其他；中空 = 厚度、气体、间隔条、封胶；
  夹层 = 厚度、胶膜颜色、胶膜类别。每一格只能从 ERP 的字典里挑（膜面是复选、「其他」手填），预填照合同上这一层的写法认
  （`order_push.new_layer_form` 的 `prefill`），认不出的那一格照样板那一层。
- 底下摆数据：照 ERP 的拼法拼出来的名称、编号（`new_layer.resolve`，换一格当场重拼，零请求）；拼不成就摆那一句原因、「确定」灰着。
零业务逻辑：拼法、校验都在 `bll/erp_api/new_layer`；这扇窗只摆、只把人挑的交回（`spec()`）。真建是录的时候跟新产品一起建。
铁律 12：只有名字、数据与一句结果。`QDialog` 不是 `QMessageBox`（要进 Win7 弹窗关）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from bll.widgets import erp_text as _et
from ui.widgets.wrap_row import WrapRow


class ErpNewLayerDialog(QDialog):
    """`spec()` 交回挑好的那一份 {"kind": …, 各格…}；`exec()` 回 1 = 点了「确定」（这时一定拼得成）。"""

    def __init__(self, form: dict, *, part: str = "", parent=None) -> None:
        super().__init__(parent)
        from bll.erp_api import new_layer

        self.setObjectName("erpNewLayerDialog")
        self.setWindowTitle(_et.NEW_LAYER_TITLE)
        self.setModal(True)
        self._form = form
        self._kind = str(form.get("kind") or "")
        self._fields = list(new_layer.FIELDS.get(self._kind, ()))
        self._boxes: dict = {}
        self._checks: dict = {}
        self._build(part)
        self._preview()

    # ---- 摆 ----
    def _build(self, part: str) -> None:
        from bll.erp_api import new_layer

        dicts, prefill = self._form.get("dicts"), dict(self._form.get("prefill") or {})
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)
        grid = QFormLayout()
        grid.setSpacing(6)
        if part:
            shown = QLabel(part)
            shown.setObjectName("erpNewLayerContract")
            shown.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addRow(_et.NEW_LAYER_CONTRACT, shown)
        for f in self._fields:
            name = new_layer.kind_label(self._kind, f)
            if f == "other":
                edit = QLineEdit(str(prefill.get(f) or ""))
                edit.setObjectName("erpNewLayerOther")
                edit.setAccessibleName(name)
                edit.textChanged.connect(lambda _t: self._preview())
                self._boxes[f] = edit
                grid.addRow(name, edit)
                continue
            options = new_layer.options(dicts, self._kind, f)
            if (self._kind, f) in new_layer.MULTI:
                holder = QWidget()
                row = WrapRow(holder)
                picked = set(prefill.get(f) or [])
                checks = []
                for value, label in options:
                    ck = QCheckBox(label)
                    ck.setObjectName("erpNewLayerCheck")
                    ck.setProperty("value", value)
                    ck.setChecked(value in picked)
                    ck.toggled.connect(lambda _c: self._preview())
                    row.addWidget(ck)
                    checks.append(ck)
                self._checks[f] = checks
                grid.addRow(name, holder)
                continue
            box = QComboBox()
            box.setObjectName("erpNewLayerPick")
            box.setAccessibleName(name)
            if (self._kind, f) in new_layer.OPTIONAL:
                box.addItem(_et.LAYER_NONE, "")
            for value, label in options:
                box.addItem(label, value)
            at = box.findData(str(prefill.get(f) or ""))
            box.setCurrentIndex(at if at >= 0 else (0 if (self._kind, f) in new_layer.OPTIONAL else -1))
            box.currentIndexChanged.connect(lambda _i: self._preview())
            self._boxes[f] = box
            grid.addRow(name, box)
        v.addLayout(grid)
        tail = QFormLayout()
        tail.setSpacing(6)
        self._name = QLabel()
        self._name.setObjectName("erpNewLayerName")
        self._name.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        tail.addRow(_et.NEW_LAYER_NAME, self._name)
        self._no = QLabel()
        self._no.setObjectName("erpNewLayerNo")
        self._no.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        tail.addRow(_et.NEW_LAYER_NO, self._no)
        v.addLayout(tail)
        self._status = QLabel("")
        self._status.setObjectName("erpNewLayerStatus")
        self._status.setWordWrap(True)
        v.addWidget(self._status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self._ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self._ok.setText(_et.NEW_LAYER_OK)
        self._ok.setObjectName("erpNewLayerOk")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(_et.PUSH_CANCEL)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)

    # ---- 拼 ----
    def spec(self) -> dict:
        """现在挑的那一份（交给 `order_push.plan_new_product` 的 picks）。"""
        out: dict = {"kind": self._kind}
        for f in self._fields:
            if f in self._checks:
                out[f] = [str(ck.property("value")) for ck in self._checks[f] if ck.isChecked()]
            elif isinstance(self._boxes.get(f), QLineEdit):
                out[f] = self._boxes[f].text().strip()
            elif f in self._boxes:
                box = self._boxes[f]
                out[f] = str(box.currentData() or "") if box.currentIndex() >= 0 else ""
        return out

    def _resolved(self):
        from bll.erp_api import new_layer

        return new_layer.resolve(self._kind, self.spec(), self._form.get("dicts"), list(self._form.get("combos") or []),
                                 self._form.get("names") or ())

    def _preview(self) -> None:
        got = self._resolved()
        ok = not isinstance(got, str)
        self._name.setText(got[1] if ok else _et.NOT_GIVEN)
        self._no.setText(got[0] if ok else _et.NOT_GIVEN)
        self._status.setText("" if ok else _et.layer_not_made(got))
        self._ok.setEnabled(ok)

    def _accept(self) -> None:
        if isinstance(self._resolved(), str):
            return
        self.accept()
