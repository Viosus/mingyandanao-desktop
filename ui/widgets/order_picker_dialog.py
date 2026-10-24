"""挑一单的小窗：首页「导出合同」在没有当前单时用（2026-09-24 明言大脑电脑版改版）。

上面一个搜索框（按订单号 / 项目名 / 客户名过滤，字母不分大小写），下面一列单子，每行
「订单号 · 项目」（`order_ops.order_label`，与对话页「解析入库挂哪一单」同一种写法；没有订单号的单写
「订单号未提供 · 客户 · 项目」）。2026-10-23 起只用订单号：合同号、单据号不再摆、不再按它们搜。
QDialog 不是 QMessageBox（后者在 PySide2 + offscreen 上必段错误），Win7 弹窗关真 exec 得到。

零业务逻辑：单子由调用方查好传进来，它只负责让人挑一条。

2026-10-07：首页「导出合同」「图纸信息提取」每次都先弹这扇窗挑云文件夹（= 一单），挑完直接进整理页；
「也可以不选文件夹直接去界面里」——所以多一颗 `skip_text` 键（给了才有），点它 `skipped()` 为真、窗照常关上。
`current_id` 给了就先高亮那一单（资源页里正开着的那一单），人一路回车就是它。

2026-09-28 铁律 12：窗顶上那句「为什么要挑」（原 `why` 参数）、搜索框里那句「按合同号……找」、
确认键灰着时的悬停说明都删了——标题就是问题，搜索框只写「搜索」，没得选时只说事实。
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
from ui.widgets.tips import bare_placeholder

_ROLE_ORDER = Qt.ItemDataRole.UserRole + 1


class OrderPickerDialog(QDialog):
    def __init__(self, orders, parent: QWidget | None = None, *, title: str = "挑一单",
                 confirm_text: str = "就用这一单", skip_text: str = "",
                 current_id: int | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("orderPicker")
        self.setWindowTitle(title)
        self.setMinimumSize(T.px(460), T.px(420))
        self._orders = [dict(o) for o in (orders or [])]
        self._chosen: dict | None = None
        self._skipped = False
        self._current_id = current_id

        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(12))
        v.setSpacing(T.px(8))
        self._search = QLineEdit()
        bare_placeholder(self._search, "搜索")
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
        self._skip = None
        if skip_text:
            self._skip = QPushButton(skip_text)
            set_btn_role(self._skip, "outline")
            self._skip.setAutoDefault(False)
            self._skip.setDefault(False)
            self._skip.clicked.connect(self._skip_it)
            row.addWidget(self._skip)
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
        needle = key.casefold()
        self._list.clear()
        for o in self._orders:
            hay = " ".join(str(o.get(k) or "") for k in
                           ("order_no", "project_name", "customer")).casefold()
            if needle and needle not in hay:
                continue
            customer = str(o.get("customer") or "").strip()
            # 没有订单号的单 `order_label` 里已经带着客户名，不再接一遍
            tail = f"　{customer}" if customer and str(o.get("order_no") or "").strip() else ""
            item = QListWidgetItem(order_label(o) + tail)
            item.setData(_ROLE_ORDER, o)
            self._list.addItem(item)
        if self._list.count():
            self._list.setCurrentRow(self._row_of_current())
            self._empty.setText("")
        elif not self._orders:
            self._empty.setText("库里没有订单")
        else:
            self._empty.setText(f"没有和「{key}」对得上的单。")
        self._sync()

    def _row_of_current(self) -> int:
        """`current_id` 那一单在列表里第几行；不在（被搜索筛掉了、没给）就第 0 行。"""
        if self._current_id is None:
            return 0
        for i in range(self._list.count()):
            o = self._list.item(i).data(_ROLE_ORDER) or {}
            try:
                if int(o.get("id")) == int(self._current_id):
                    return i
            except (TypeError, ValueError):
                continue
        return 0

    def _skip_it(self) -> None:
        self._skipped = True
        self._chosen = None
        self.accept()

    def skipped(self) -> bool:
        """人点的是「不选文件夹」那一颗（`skip_text`）。"""
        return self._skipped

    def _sync(self) -> None:
        self._ok.setEnabled(self._list.currentItem() is not None)

    def _accept(self) -> None:
        item = self._list.currentItem()
        if item is None:
            return
        self._chosen = item.data(_ROLE_ORDER)
        self.accept()

    def chosen(self) -> dict | None:
        return self._chosen
