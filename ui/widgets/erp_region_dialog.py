"""挑项目地区的小窗（2026-12-07 第 3 条，用户：「项目地区要照 ERP 完整的地区表挑」）：省、市、区县三格，一级挑完下一级照 ERP 的
地区表摆（`bll/erp_api/regions.py`，取下一级交给调用方给的 `children(上一级名字)`）。点「确定」交回名字连起来的那一串
（同 ERP 订单窗口「项目地区」写的样子）；只挑到省或市也行。

零业务逻辑；`QDialog` 不是 `QMessageBox`（这扇窗进 Win7 弹窗关）。铁律 12：窗上只有名字（三格的名字、两颗键）与数据（地区名）。
取下一级出错（ERP 连不上）那一格就空着、窗底下一句原因。
"""

from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QVBoxLayout

from bll.widgets import erp_text as _et


class ErpRegionDialog(QDialog):
    """`children(上一级)` → [名字…]（省那一级的上一级是「中国」）；`start` = (省, 市, 区县) 先摆上的。"""

    def __init__(self, children, start=("", "", ""), *, country: str = "中国", parent=None):
        super().__init__(parent)
        self.setObjectName("erpRegionDialog")
        self.setWindowTitle(_et.FIELD_PROJECT_AREA)
        self._children = children
        self._country = country
        outer = QVBoxLayout(self)
        form = QFormLayout()
        self._boxes = []
        for level, name in enumerate(_et.REGION_LEVELS):
            box = QComboBox()
            box.setObjectName(f"erpRegion_{level}")
            box.setAccessibleName(name)
            box.activated.connect(lambda _i, lv=level: self._picked(lv))
            form.addRow(name, box)
            self._boxes.append(box)
        outer.addLayout(form)
        self._status = QLabel("")
        self._status.setObjectName("erpRegionStatus")
        self._status.setWordWrap(True)
        outer.addWidget(self._status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(_et.REGION_OK)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(_et.PUSH_CANCEL)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        start = (tuple(start) + ("", "", ""))[:3]
        self._load(0, self._country, start[0])
        for level in (1, 2):
            above = self._boxes[level - 1].currentText()
            if not above:
                break
            self._load(level, above, start[level])

    def _load(self, level: int, parent_name: str, pick: str = "") -> None:
        box = self._boxes[level]
        box.clear()
        try:
            names = list(self._children(parent_name)) if parent_name else []
        except Exception as exc:  # noqa: BLE001 - ERP 连不上：那一格空着，说原因（铁律 6）
            from bll import errtext

            names = []
            self._status.setText(getattr(exc, "said", "") or errtext.said(exc))
        for n in names:
            box.addItem(n, n)
        box.setCurrentIndex(box.findData(pick) if pick and box.findData(pick) >= 0 else -1)
        for lower in self._boxes[level + 1:]:
            lower.clear()

    def _picked(self, level: int) -> None:
        if level + 1 < len(self._boxes):
            self._load(level + 1, self._boxes[level].currentText())

    def value(self) -> str:
        """名字连起来（「河北省沧州市青县」）；一格都没挑回 ""。"""
        return "".join(b.currentText() for b in self._boxes if b.currentIndex() >= 0)
