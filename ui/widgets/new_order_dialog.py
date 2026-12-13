"""「新建订单」那一扇（2026-11-02 从资源页 `orders_activity._new_order_dialog` 抽出来，整理页「放进云文件夹」也用它）。

几格就是 `bll/widgets/format_text.NEW_FOLDER_FIELDS`：客户（带补全）、订单号、项目、下单日期、交货日期——与资源页
「新建订单」、眼睛「新建订单文件夹」小窗同一套。订单号可以空着（2026-10-23 只用订单号：ERP 里还没开单就没有 JX 号）；
下单日期预填今天（北京时间）；两个日期点选（2026-10-12「日期都变成日历选择格式」）。
调用方能预填客户与交货日期（`customer=` / `delivery_date=`，2026-11-23 起整理页把转格式时填过的那两格带过来，
`bll/formats/to_folder.new_folder_prefill`）；交货日期只收 YYYY-MM-DD，别的写法当没给（那一格是只读点选的，写不进一句约定）。

2026-12-08 多一格「不公开」勾选框（`bll/store/order_private.py`：只有自己看得见、管理员也看不到）：只给登录了公司账号的人摆
（`allow_private` 不给 = 照 `limits.private_applies()`），缺省不勾；`values()` 多一格 `private`（bool，键同 `create_order` 的形参）。

零业务逻辑：建单走调用方（`order_ops.create_order`，订单号的形态、查重、只看收集完全的账号不能建都在它里面），
这里只让人填几格，`values()` 交回去。**客户空着时「新建」灰着**（灰着不说为什么，铁律 12）——一单要归到某个客户名下，
填完点下去再被 `create_order` 说「客户名不能为空」只是多走一趟。

字只有名字（铁律 12）：标题、字段名、两颗键；不写为什么要建、不带占位说明。QDialog 不是 QMessageBox
（后者在 PySide2 + offscreen 上必段错误），Win7 弹窗关真 exec 得到。
"""

from __future__ import annotations

import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCompleter,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QCheckBox,
    QPushButton,
    QWidget,
)

from bll import clock
from bll.widgets import format_text as _ft
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.date_field import DateField

#: 预填的交货日期只收这一种写法（同 `order_ops` 校验的那个）
_ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


class NewOrderDialog(QDialog):
    """客户 / 订单号 / 项目 / 下单日期 / 交货日期 + 「取消」「新建」。`values()` 交回五格（键同 `create_order` 的形参）。"""

    def __init__(self, parent: QWidget | None = None, *, title: str = "新建订单", confirm_text: str = "新建",
                 customers=None, customer: str = "", delivery_date: str = "",
                 allow_private: bool | None = None, project_name: str = "") -> None:
        super().__init__(parent)
        self.setObjectName("newOrderDialog")
        self.setWindowTitle(title)
        self.setMinimumWidth(T.px(380))
        labels = dict(_ft.NEW_FOLDER_FIELDS)

        form = QFormLayout(self)
        form.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(12))
        form.setSpacing(T.px(8))
        self._customer = QLineEdit(str(customer or ""))
        completer = QCompleter([str(c) for c in (customers or ())], self)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._customer.setCompleter(completer)
        self._order_no = QLineEdit()
        self._project = QLineEdit(str(project_name or ""))     # 项目时间线「新建批次」照项目预填（2026-12-13）
        self._order_date = DateField(labels["order_date"], text=clock.today_str())
        delivery = str(delivery_date or "").strip()
        self._delivery = DateField(labels["delivery_date"],
                                   text=delivery if _ISO_DATE_RE.fullmatch(delivery) else "")
        self._edits = {"customer": self._customer, "order_no": self._order_no, "project_name": self._project,
                       "order_date": self._order_date, "delivery_date": self._delivery}
        for key, label in _ft.NEW_FOLDER_FIELDS:
            edit = self._edits[key]
            edit.setObjectName(f"newOrder_{key}")
            edit.setAccessibleName(label)
            form.addRow(label, edit)
        if allow_private is None:
            try:
                from bll.auth import limits

                allow_private = limits.private_applies()
            except Exception:  # noqa: BLE001 - 判不出是谁：不摆（单机没有「自己」可言）
                allow_private = False
        from bll.widgets import folder_text as _fo

        self._private = QCheckBox(_fo.PRIVATE_CHECK)
        self._private.setObjectName("newOrderPrivate")
        self._private.setChecked(False)
        self._private.setVisible(bool(allow_private))
        if allow_private:
            form.addRow("", self._private)

        row = QHBoxLayout()
        row.addStretch()
        cancel = QPushButton(_ft.CANCEL)
        set_btn_role(cancel, "muted")
        cancel.setAutoDefault(False)
        cancel.setDefault(False)
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self._ok = QPushButton(confirm_text)
        self._ok.setObjectName("newOrderCreate")
        set_btn_role(self._ok, "primary")
        # 回车 = 新建（同挑一单那一扇：「取消」不当缺省键，确认那颗钉成缺省键；它灰着时回车什么都不做）
        self._ok.setAutoDefault(True)
        self._ok.setDefault(True)
        self._ok.clicked.connect(self._accept)
        row.addWidget(self._ok)
        form.addRow(row)
        self._customer.textChanged.connect(self._sync)
        wire_button_cursors(self)
        self._sync()

    def _sync(self) -> None:
        self._ok.setEnabled(bool(self._customer.text().strip()))

    def _accept(self) -> None:
        if not self._customer.text().strip():
            return
        self.accept()

    def values(self) -> dict:
        """五格（去掉首尾空白）：customer / order_no / project_name / order_date / delivery_date，外加 private（勾没勾「不公开」）。"""
        out: dict = {key: edit.text().strip() for key, edit in self._edits.items()}
        out["private"] = (not self._private.isHidden()) and self._private.isChecked()
        return out
