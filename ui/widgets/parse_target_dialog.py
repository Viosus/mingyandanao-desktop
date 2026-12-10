"""解析入库前问一句：解析出来的数据挂到哪一单名下（2026-09-20 用户拍板）。

用户原话：「解析入库需要让用户选择入哪个库，现在完全不知道解析成什么样、到了哪里。」
在此之前对话页的「解析入库」是**点下去就走**：`import_file(conn, path, parse=True)`
不带任何 order_id，于是料单与任务单落在「没有挂单」那一格、合同按它自己的合同号另立一单
（2026-09-08 留档那条），而卡片上只回一句「已入库料单，3 张分表共 75 行」——
**干了什么说了，落在哪儿一个字没有**。人要么以为它进了当前那一单（多半不是），
要么压根不知道去哪儿找。

这扇窗只做一件事：**把去向摆到人眼前，让他选**。三条口径：

1. **不替人猜**。有锁定的单就把它列在第一条并选中（那是他刚在接单页点过的），
   没有就默认「先不挂单」——**绝不默默挑一个已有的单**。
2. ~~合同那条要提前说~~：**2026-09-28 铁律 12（界面上不写提示）取代**。合同类单据仍按
   **合同上写的合同号**自己归属，不跟这里选的走（`importer.contract_order_id`，挡住「甲客户的单上
   挂着乙客户的合同」）；选了 A 而它落到 B，事后由 `elsewhere_note` 在卡片上如实点名（那是结果）。
   窗里原先那两段说明（「解析入库 = …」「合同类单据按合同上写的那个合同号自己归属…」）删了，
   只留问题（挂到哪一单）、文件名与判读（数据）、三个选项的名字。
   **2026-10-23 起合同上的合同号彻底不读**（用户「只用订单号」）：合同也跟这里选的走——这份文件原先挂过
   哪一单就还挂那一单，否则挂这里选的那一单，都没有才另立一单（`importer.contract_order_id`）。
   这一单的叫法写订单号，没有号写「订单号未提供」。
3. **QDialog 不是 QMessageBox**：`QMessageBox.exec()` 在 PySide2 + offscreen 上必段错误
   （2026-09-14 实测留档），本仓新弹窗一律 QDialog，并进 `tools/win7_dialog_sweep.py`。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.styles.loader import wire_button_cursors

#: 下拉里最多列几单。列全了没意义——最近的那些才是人要挂的，多了还慢。
_MAX_ORDERS = 200


class ParseTargetDialog(QDialog):
    """「解析入库 · 挂到哪一单」。`chosen()` 返回 (order_id | None, 中文说明)。"""

    def __init__(self, file_name: str, detail: str, *, orders: list[dict],
                 current: dict | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("解析入库")
        self.setModal(True)
        self._orders = list(orders or [])[:_MAX_ORDERS]
        self._current = dict(current or {})

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(8))

        # 文件名与判读是数据（窗口标题已经是「解析入库」，这里不再重复那四个字）
        head = QLabel(file_name)
        head.setObjectName("parseTargetFile")
        head.setWordWrap(True)
        col.addWidget(head)

        if detail:
            what = QLabel(detail)
            what.setObjectName("fileDropInfo")     # 复用对话页那一档弱化文字，不另起样式
            what.setWordWrap(True)
            col.addWidget(what)

        col.addWidget(QLabel("挂到哪一单"))

        self._group = QButtonGroup(self)
        self._cur_btn: QRadioButton | None = None
        if self._current.get("order_id") is not None:
            label = self._current.get("order_no") or "订单号未提供"
            project = str(self._current.get("project") or "").strip()
            text = f"当前锁定的这一单：{label}" + (f" · {project}" if project else "")
            self._cur_btn = QRadioButton(text)
            # 名字 + 这一单的订单号与项目（数据），铁律 12 护栏按这个名字认
            self._cur_btn.setObjectName("parseTargetCurrent")
            self._group.addButton(self._cur_btn)
            col.addWidget(self._cur_btn)

        self._pick_btn = QRadioButton("挂到已有的一单")
        self._group.addButton(self._pick_btn)
        col.addWidget(self._pick_btn)

        from bll.store.order_ops import order_label

        self._combo = QComboBox()
        self._combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        for row in self._orders:
            self._combo.addItem(order_label(row), int(row["id"]))
        if not self._orders:
            self._combo.addItem("没有订单", None)
            self._pick_btn.setEnabled(False)
            self._combo.setEnabled(False)
        col.addWidget(self._combo)

        self._none_btn = QRadioButton("先不挂单")
        self._group.addButton(self._none_btn)
        col.addWidget(self._none_btn)

        # **不替人猜**：有锁定的单就默认它，否则默认「先不挂单」
        (self._cur_btn or self._none_btn).setChecked(True)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("开始解析")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        col.addWidget(buttons)
        wire_button_cursors(self)

        # 点下拉就等于选了「挂到已有的一单」——人已经在挑单了，还要他回头去点那个圆点，
        # 是本仓记过的那种「界面默默不按你的意思来」
        self._combo.activated.connect(lambda _i: self._pick_btn.setChecked(True))

    def chosen(self) -> tuple[int | None, str]:
        """(挂到哪一单的 id，一句中文说明)。选了「先不挂单」时 id 是 None。"""
        from bll.widgets import chat_text   # 那一句在 bll（2026-10-27，网页版同一份）

        if self._cur_btn is not None and self._cur_btn.isChecked():
            return (int(self._current["order_id"]),
                    chat_text.where_said(chat_text.WHERE_CURRENT, str(self._current.get("order_no") or "")))
        if self._pick_btn.isChecked():
            oid = self._combo.currentData()
            if oid is not None:
                return int(oid), chat_text.where_said(chat_text.WHERE_PICK, self._combo.currentText())
        return None, chat_text.where_said(chat_text.WHERE_NONE)
