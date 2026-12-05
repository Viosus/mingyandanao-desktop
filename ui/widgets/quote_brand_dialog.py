"""报价时选材料品牌的窗（2026-12-04 报价改版：用户「在计算价格的时候需要能选择所用材料的品牌」，拍板一单每种材料选一次、某一条可单换）。

两处用：
- 条目框「品牌」那一行的「品牌…」：这一单用到的几类，每一类一个下拉——第一项「用缺省（金晶）」（表上的缺省，没设缺省写「用缺省」），
  后面是这一类的品牌；「其他」的成员写成「奥华（其他）」（选它用「其他」那一行的价，明细上写「其他（奥华）」）；
- 条目右键「这一条的品牌与系数…」：这一条用到的几类，第一项「跟这一单（金晶）」；底下另有一格这一条的利润系数（空 = 跟这一单）。

只有名字（铁律 12）：下拉里没有价钱——看不到成本价的人也能选品牌。纯界面，判与存在 `bll/quote/session.py`。
QDialog，Win7 弹窗关真 exec 得到。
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

from bll.widgets import quote_text as qt
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.tips import name_tip


def first_option(row: dict, *, item: bool) -> str:
    """下拉第一项（不单选时用的那一家）的写法。"""
    if item:
        got = row.get("quote_chosen") or row.get("default") or ""
        return f"{qt.NAMES['follow_quote']}（{got}）" if got else qt.NAMES["follow_quote"]
    got = row.get("default") or ""
    return f"{qt.NAMES['follow_default']}（{got}）" if got else qt.NAMES["follow_default"]


def options(row: dict) -> list[tuple[str, str]]:
    """一类的几项：(给人看的, 品牌名)。「其他」的成员写「奥华（其他）」。"""
    others = row.get("others") or {}
    out = []
    for name in row.get("brands") or []:
        shown = f"{name}（{others[name]}）" if name in others else name
        out.append((shown, name))
    return out


class QuoteBrandDialog(QDialog):
    def __init__(self, rows: list[dict], *, item: bool = False, profit: str | None = None,
                 title: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("quoteBrandDialog")
        self.setWindowTitle(title or (qt.NAMES["item_brands"].rstrip("…") if item else qt.NAMES["brands"]))
        self.setModal(True)
        self.setMinimumWidth(T.px(360))
        self._rows = list(rows or [])
        self._combos: dict[str, QComboBox] = {}
        self._profit: QLineEdit | None = None

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(8))
        form = QFormLayout()
        form.setHorizontalSpacing(T.px(10))
        form.setVerticalSpacing(T.px(6))
        for row in self._rows:
            box = QComboBox()
            box.setObjectName("quoteBrandCombo")
            name = str(row.get("name") or row.get("kind_zh") or "")
            name_tip(box, name)
            box.addItem(first_option(row, item=item), "")
            for shown, value in options(row):
                box.addItem(shown, value)
            at = box.findData(str(row.get("chosen") or ""))
            box.setCurrentIndex(at if at >= 0 else 0)
            self._combos[str(row.get("cat"))] = box
            form.addRow(QLabel(name), box)
        if profit is not None:
            self._profit = QLineEdit(profit)
            self._profit.setObjectName("quoteItemProfit")
            name_tip(self._profit, qt.NAMES["profit"])
            form.addRow(QLabel(qt.NAMES["profit"]), self._profit)
        col.addLayout(form)

        bottom = QHBoxLayout()
        bottom.addStretch()
        cancel = QPushButton(qt.NAMES["cancel"])
        set_btn_role(cancel, "ghost")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        bottom.addWidget(cancel)
        ok = QPushButton(qt.NAMES["ok"])
        ok.setObjectName("quoteBrandOk")
        set_btn_role(ok, "primary")
        ok.setAutoDefault(False)
        ok.clicked.connect(self.accept)
        bottom.addWidget(ok)
        col.addLayout(bottom)
        wire_button_cursors(self)

    def picks(self) -> dict:
        """{类别键: 品牌名}（空 = 不单选）。"""
        return {cat: str(box.currentData() or "") for cat, box in self._combos.items()}

    def profit_text(self) -> str | None:
        return None if self._profit is None else self._profit.text().strip()


__all__ = ["QuoteBrandDialog", "first_option", "options"]
