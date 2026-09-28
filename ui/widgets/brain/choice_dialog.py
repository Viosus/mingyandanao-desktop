# -*- coding: utf-8 -*-
"""单选小窗 + 一行可选的「清除」：联系人、拜访目的、对话性质（2026-09-25 P8a）。

照手机端那几个底部弹层（`_PurposePickSheet` / `_KindPickSheet` / 联系人挑选）：
一句问题、可选的一行对象名（`note`：「文件：X」「客户：X」）、一列选项（当前那一项后面写「当前」）、
有当前值时多一行「清除……」。点一项就选定关窗（同手机端，不另要一颗「确定」）。
`note` 只放对象名，不放说明（2026-09-28 铁律 12：对话框里问题之外的解释一律删）。

**当前值不在选项里时照样列出来**（同 `ChoiceChips`）：服务器上的值比电脑版的清单多时，
人一眼看得见现在是什么，不至于以为「没标」。

**按钮上的 `&` 写成 `&&`**（复核 C31，与 `ChoiceChips` 共用 `choice_chips.button_text`）：
「清除」与「取消」两颗键的字交给 QPushButton 之前转一道，不然 `&` 被当成助记符、少显示一个字。
选项列表是 QListWidget，不认助记符，那边的字照原样摆；`chosen()` 返回的一律是原值。

用法::

    picked = ChoiceDialog.choose(self, "目的", purposes, prompt="这次是去做什么的？",
                                 current=m.visit_purpose, clear_text="清除标注")
    if picked is None:                  # 取消 / 关窗
        return
    if picked is ChoiceDialog.CLEAR:    # 点了「清除」
        value = None
    else:
        value = picked                  # 选中的那个值

测试与 Win7 排查：`choose(..., exec_dialog=False)` 只建不弹、按取消算；
或者自己建 `ChoiceDialog(...)`，用 `pick(value)` / `pick_clear()` 替人点。
QDialog 不是 QMessageBox（后者在 PySide2 离屏上必段错误），Win7 模态那一关真 exec 得到。
"""

from __future__ import annotations

from typing import Any, List, Optional, Sequence, Tuple

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.brain.choice_chips import button_text

_ROLE_VALUE = Qt.ItemDataRole.UserRole + 1
CURRENT_MARK = "（当前）"


class _Clear:
    """「清除」那一行的哨兵（与「取消」的 None、与合法值都分得开）。"""

    def __repr__(self) -> str:
        return "ChoiceDialog.CLEAR"


def _norm(options: Sequence[Any]) -> List[Tuple[Any, str]]:
    out: List[Tuple[Any, str]] = []
    for o in options or ():
        if isinstance(o, (tuple, list)) and len(o) >= 2:
            out.append((o[0], str(o[1])))
        else:
            out.append((o, str(o)))
    return out


class ChoiceDialog(QDialog):
    """单选。`chosen()`：None = 没选（取消），`ChoiceDialog.CLEAR` = 点了清除，其余 = 选中的值。"""

    CLEAR = _Clear()

    def __init__(self, parent: Optional[QWidget], title: str, options: Sequence[Any], *,
                 current: Any = None, prompt: str = "", note: str = "",
                 clear_text: str = "", cancel_text: str = "取消") -> None:
        super().__init__(parent)
        self.setObjectName("brainChoiceDialog")
        self.setWindowTitle(title or "请选择")
        self.setModal(True)
        self.setMinimumWidth(T.px(360))
        self._chosen: Any = None

        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(18), T.px(16), T.px(18), T.px(14))
        v.setSpacing(T.px(8))

        head = QLabel(prompt or title or "请选择")
        head.setObjectName("brainChoiceTitle")
        head.setTextFormat(Qt.TextFormat.PlainText)
        head.setWordWrap(True)
        v.addWidget(head)
        if note:
            tip = QLabel(note)
            tip.setObjectName("brainChoiceNote")
            tip.setTextFormat(Qt.TextFormat.PlainText)
            tip.setWordWrap(True)
            v.addWidget(tip)

        self._list = QListWidget()
        self._list.setObjectName("brainChoiceList")
        items = _norm(options)
        known = [val for val, _l in items]
        if current is not None and current != "" and current not in known:
            # 清单外的当前值是服务器存的：显示过一道 plain()（R3#5），选中返回的仍是原值
            from bll.brain.present import plain

            items.append((current, plain(str(current)) or "清单外的值"))
        for value, label in items:
            text = label + (CURRENT_MARK if (current is not None and value == current) else "")
            item = QListWidgetItem(text)
            item.setData(_ROLE_VALUE, value)
            self._list.addItem(item)
        self._list.itemClicked.connect(self._on_item)
        self._list.itemActivated.connect(self._on_item)
        if current is not None:
            for i in range(self._list.count()):
                if self._list.item(i).data(_ROLE_VALUE) == current:
                    self._list.setCurrentRow(i)
                    break
        v.addWidget(self._list, stretch=1)

        row = QHBoxLayout()
        self._clear_btn: Optional[QPushButton] = None
        if clear_text:
            self._clear_btn = QPushButton(button_text(clear_text))
            set_btn_role(self._clear_btn, "muted")
            self._clear_btn.clicked.connect(self.pick_clear)
            row.addWidget(self._clear_btn)
        row.addStretch()
        cancel = QPushButton(button_text(cancel_text or "取消"))
        set_btn_role(cancel, "muted")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        v.addLayout(row)
        wire_button_cursors(self)

    # ------------------------------------------------------------------ 选

    def _on_item(self, item: QListWidgetItem) -> None:
        self.pick(item.data(_ROLE_VALUE))

    def pick(self, value: Any) -> None:
        """选定一个值并关窗（没 exec 时只记下结果）。"""
        self._chosen = value
        self.accept()

    def pick_clear(self) -> None:
        self._chosen = ChoiceDialog.CLEAR
        self.accept()

    def chosen(self) -> Any:
        # 1 = Accepted（直接比数字：枚举转 int 在 PySide2 / PySide6 上口径不一）
        return self._chosen if int(self.result()) == 1 else None

    def values(self) -> List[Any]:
        return [self._list.item(i).data(_ROLE_VALUE) for i in range(self._list.count())]

    def labels(self) -> List[str]:
        return [self._list.item(i).text() for i in range(self._list.count())]

    def has_clear(self) -> bool:
        return self._clear_btn is not None

    # ------------------------------------------------------------------ 一步到位

    @staticmethod
    def choose(parent: Optional[QWidget], title: str, options: Sequence[Any], *,
               current: Any = None, prompt: str = "", note: str = "", clear_text: str = "",
               exec_dialog: bool = True) -> Any:
        """弹一次、等人点。返回 None（取消）/ `ChoiceDialog.CLEAR` / 选中的值。

        `exec_dialog=False`：只建不弹、按取消算（测试、离屏扫描用）。
        """
        dlg = ChoiceDialog(parent, title, options, current=current, prompt=prompt, note=note,
                           clear_text=clear_text)
        if not exec_dialog:
            return None
        # 直接比 1（= Accepted）：枚举转 int 在 PySide2 / PySide6 上口径不一，数字两边都认
        if int(dlg.exec()) != 1:
            return None
        return dlg.chosen()
