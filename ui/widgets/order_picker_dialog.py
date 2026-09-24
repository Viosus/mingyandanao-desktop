"""挑一单的小窗：首页「导出合同」在没有当前单时用（2026-09-24 明言大脑电脑版改版）。

上面一个搜索框（按合同号 / 项目名 / 单据号 / 客户名过滤），下面一列单子，每行
「合同号 · 项目（单据号 S…）」（`order_ops.order_label`，与对话页「解析入库挂哪一单」同一种写法）。
QDialog 不是 QMessageBox（后者在 PySide2 + offscreen 上必段错误），Win7 弹窗关真 exec 得到。

零业务逻辑：单子由调用方查好传进来，它只负责让人挑一条。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors

_ROLE_ORDER = Qt.ItemDataRole.UserRole + 1


class OrderPickerDialog(QDialog):
    def __init__(self, orders, parent: QWidget | None = None, *, title: str = "挑一单",
                 confirm_text: str = "就用这一单", why: str = "") -> None:
        super().__init__(parent)
        self.setObjectName("orderPicker")
        self.setWindowTitle(title)
        self.setMinimumSize(T.px(460), T.px(420))
        self._orders = [dict(o) for o in (orders or [])]
        self._chosen: dict | None = None

        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(12))
        v.setSpacing(T.px(8))
        if why:
            note = QLabel(why)
            note.setWordWrap(True)
            note.setProperty("class", "infoText")
            v.addWidget(note)
        self._search = QLineEdit()
        self._search.setPlaceholderText("按合同号、项目名、单据号或客户名找")
        self._search.textChanged.connect(self._fill)
        v.addWidget(self._search)
        self._list = QListWidget()
        self._list.itemDoubleClicked.connect(lambda _item: self._accept())
        self._list.currentRowChanged.connect(lambda _r: self._sync())
        v.addWidget(self._list, stretch=1)
        self._empty = QLabel("")
        self._empty.setProperty("class", "infoText")
        self._empty.setWordWrap(True)
        v.addWidget(self._empty)

        row = QHBoxLayout()
        row.addStretch()
        cancel = QPushButton("取消")
        set_btn_role(cancel, "muted")
        cancel.clicked.connect(self.reject)
        # 回车 = 就用高亮的那一单（2026-09-24 对抗式复核 #4）：QDialog 把焦点链上第一颗
        # autoDefault 的按钮当缺省键，而「取消」建在前面——人在搜索框里打完字按回车，
        # 点下去的是「取消」，首页随即说「没有选订单」，而他明明看着一单高亮着。
        # 所以：「取消」不许当缺省键，确认那颗钉成缺省键；它灰着（没有高亮的单）时回车什么都不做。
        # 搜索框的回车不另接 returnPressed：QLineEdit 把回车往上交给对话框，缺省键已经接住，
        # 再接一次就是同一单确认两遍。
        cancel.setAutoDefault(False)
        cancel.setDefault(False)
        row.addWidget(cancel)
        self._ok = QPushButton(confirm_text)
        set_btn_role(self._ok, "primary")
        self._ok.clicked.connect(self._accept)
        self._ok.setAutoDefault(True)
        self._ok.setDefault(True)
        row.addWidget(self._ok)
        v.addLayout(row)
        wire_button_cursors(self)
        self._fill("")

    def _fill(self, text: str) -> None:
        from bll.store.order_ops import order_label

        key = (text or "").strip()
        self._list.clear()
        for o in self._orders:
            hay = " ".join(str(o.get(k) or "") for k in
                           ("contract_no", "project_name", "doc_no", "customer"))
            if key and key not in hay:
                continue
            customer = str(o.get("customer") or "").strip()
            item = QListWidgetItem(order_label(o) + (f"　{customer}" if customer else ""))
            item.setData(_ROLE_ORDER, o)
            self._list.addItem(item)
        if self._list.count():
            self._list.setCurrentRow(0)
            self._empty.setText("")
        elif not self._orders:
            self._empty.setText("库里还没有订单。先在资源页「导入资料」或「新建合同号」。")
        else:
            self._empty.setText(f"没有和「{key}」对得上的单。")
        self._sync()

    def _sync(self) -> None:
        self._ok.setEnabled(self._list.currentItem() is not None)
        self._ok.setToolTip("" if self._ok.isEnabled() else "先在上面点中一单")

    def _accept(self) -> None:
        item = self._list.currentItem()
        if item is None:
            return
        self._chosen = item.data(_ROLE_ORDER)
        self.accept()

    def chosen(self) -> dict | None:
        return self._chosen
