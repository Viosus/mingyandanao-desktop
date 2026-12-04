"""规则与知识页的「版式」：一格「都适用」+ 五种单据的勾选框，一条可以勾几种（2026-10-21）。

用户原话：「把合同制作的话术标准和这两个功能共享，把规则适用的范围改成可勾选制，而非武断的适用于全部或者适用于其一。」
在此之前「版式」是一个下拉，只能选「都适用」或者某一种（合同 / 订单 / 对账单 / 订货明细 / 图纸），一条写给合同的
话术要同时管订单与订货明细，就只能复制成三条。

只管摆与取值，判据一个都不在这里（铁律 9）：值的写法、几种怎么接、老版本认哪一个，都在 `bll/knowledge/model.py`
的 `norm_layout` / `layout_set` / `legacy_layout`。

**「都适用」单独一格，不等于五种全勾**（2026-10-21 复核改）：都适用的规则在对话、核对、识图、整理成文、「其他」版式里也带；
五种全勾只管这五种单据的转换。第一版把「全勾」当成都适用，结果一条都适用的规则只取消一个勾，对话与核对里就再也不带它了
（而且一句话都不说），反过来五个全勾又把它带进了界面上没有对应勾选框的那几条路。
- 勾上「都适用」：五种一起勾着、灰着（看得出是全管），值是 `any`；
- 取消「都适用」：五种放开（缺省全勾着），勾哪几种就是哪几种；**最后一种取不掉**——一种都不勾的规则哪儿都用不上；
- `lock_any(True)`：「适用」不是转格式 / 都适用的规则谈不上版式（装配只在转格式里看版式），整排定在「都适用」、灰着。

对外的那几个名字照着下拉写（`currentData()` / `setCurrentIndex(0)` / `changed`），编辑区原先对「版式」那个下拉做的事
（摆一条进来、清空、收件规则锁住）一行不用改。纯文字（铁律 5）；框上只有名字（铁律 12），不挂悬停。

**这家公司新建的出单格式也摆一格**（2026-12-03，`model.pick_layouts`），接在五种后面。一条规则写着这里没有格子的键
（别的电脑新建、这里还没刷到快照的格式，或者已经删了的）**照原样留着**——原先 `currentData()` 只照格子拼，一存就悄悄丢了。
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QWidget

from bll.knowledge.model import LAYOUT_ZH, layout_set, norm_layout, pick_layouts


class LayoutChecks(QWidget):
    """一排勾选框：都适用 | 加工承揽合同 / 订单 / 对账单 / 订货明细 / 图纸。"""

    #: 勾的那几种变了（人点的，或 `set_value`）
    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("layoutChecks")
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        self._filling = False
        self._locked = False
        self._any = QCheckBox(LAYOUT_ZH.get("any", "都适用"))
        self._any.setObjectName("layoutCheck_any")
        self._any.toggled.connect(self._on_any)
        row.addWidget(self._any)
        self._boxes: dict[str, QCheckBox] = {}
        #: 这一条写着、这里没有格子的键（见文件头）：照原样留着，取值时并回去
        self._kept: set[str] = set()
        for key, name in pick_layouts():
            box = QCheckBox(name)
            box.setObjectName(f"layoutCheck_{key}")
            box.toggled.connect(lambda on, k=key: self._on_toggled(k, on))
            self._boxes[key] = box
            row.addWidget(box)
        row.addStretch(1)
        self.set_value("any")

    # ---------------------------------------------------------------- 取值

    def currentData(self) -> str:  # noqa: N802 - 与 QComboBox 同名，编辑区按下拉的写法调它
        if self._any.isChecked():
            return "any"
        picked = [k for k, box in self._boxes.items() if box.isChecked()]
        if picked and self._kept:
            picked += sorted(self._kept)
        return norm_layout(picked or "any")

    # ---------------------------------------------------------------- 摆值

    def set_value(self, value) -> None:
        picked = layout_set(value)
        self._kept = set(picked or ()) - set(self._boxes)
        self._filling = True
        try:
            self._any.setChecked(picked is None)
            for key, box in self._boxes.items():
                box.setChecked(picked is None or key in picked)
                box.setEnabled(picked is not None and not self._locked)
            self._any.setEnabled(not self._locked)
        finally:
            self._filling = False
        self.changed.emit()

    def setCurrentIndex(self, _index: int) -> None:  # noqa: N802 - 同上：编辑区「清空」那一句按下拉的写法调它
        self.set_value("any")

    def lock_any(self, locked: bool, *, keep_value: bool = False) -> None:
        """「适用」不是转格式 / 都适用时整排定在都适用、灰着（见文件头）。`keep_value`：只灰不改值（摆一条已有的进来时）。"""
        self._locked = bool(locked)
        if locked and not keep_value:
            self.set_value("any")
            return
        self._any.setEnabled(not locked)
        for box in self._boxes.values():
            box.setEnabled(not locked and not self._any.isChecked())

    # ---------------------------------------------------------------- 内部

    def _on_any(self, on: bool) -> None:
        if self._filling:
            return
        self._filling = True
        try:
            for box in self._boxes.values():
                box.setChecked(True)                    # 勾上：五种一起勾着、灰着；取消：五种放开，缺省全勾
                box.setEnabled(not on and not self._locked)
        finally:
            self._filling = False
        self.changed.emit()

    def _on_toggled(self, key: str, on: bool) -> None:
        if self._filling:
            return
        if not on and not any(b.isChecked() for b in self._boxes.values()):
            # 最后一个取不掉：一种都不勾的规则哪儿都用不上
            box = self._boxes[key]
            self._filling = True
            try:
                box.setChecked(True)
            finally:
                self._filling = False
            return
        self.changed.emit()
