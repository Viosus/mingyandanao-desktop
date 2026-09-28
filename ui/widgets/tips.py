"""界面上的悬停与占位只许三样（铁律 12，2026-09-28 立）：名字、数据、结果。这里是唯一的写法。

用户原话：「你做设计的习惯太差，很喜欢在一个功能旁边加很多备注，我现在需要你系统性地排查所有的提示，
不管有没有用，全部都删掉，如果我需要我会让你加回来。」

- `name_tip(w, name)`：只有图标的键——悬停与读屏名都是它的**名字本身**，不接「：一句说明」。
- `data_tip(w, text)`：悬停里放的是**数据**（截短那一格的全文、一条记录的几个字段），不是用法说明；
  打上 `tipKind="data"`，护栏测试据此放行。
- `bare_placeholder(edit, name)`：占位只许是缺掉的那个字段名本身（「搜索」「账号」「日期」），
  不许举例、不许说怎么填；超过 8 个字或带标点当场抛——写的人在开发机上就会看见。
- `item_data_tip(item, text, column=0)`：表格 / 列表 / 树的**一格**上的数据悬停（那一行的出处、
  核对发现的全文、云端对象键）。格子不是控件，打不上 `tipKind` 属性，就在格子自己的数据里记一个
  `TIP_KIND_ROLE = "data"`，`is_data_item` 读它。QTableWidgetItem / QListWidgetItem / QTreeWidgetItem /
  QStandardItem 四种都认（四家 `setData` 的参数顺序各不相同，判据只在这一处）。

用户点名要回来的提示，登记在 `tests/hint_allowlist.py`（日期 + 原话），别处不许自己加回去。
护栏 `tests/test_no_hints_ui.py`：`activity/` 与 `ui/` 里 `setToolTip` / `setPlaceholderText` /
`setStatusTip` / `setWhatsThis` 只许出现在这个文件里（清空 `""` 除外），别处一律走这几个函数。
"""

from __future__ import annotations

_PLACEHOLDER_MAX = 8
_CLAUSE_MARKS = "，。；：,.;:！？!?（）()「」—…"

#: 格子数据里记「这一格的悬停是数据」的那个角色号（Qt.UserRole 往后挪一大截，别跟页面自己用的
#: UserRole + n 撞上）。是个普通整数：两个绑定（PySide6 / Win7 的 PySide2）上 setData 都收 int。
TIP_KIND_ROLE = 0x0100 + 0x0E12


def name_tip(widget, name: str) -> None:
    """悬停与读屏名都设成名字本身。名字为空就两样都清掉。"""
    name = (name or "").strip()
    widget.setToolTip(name)
    widget.setAccessibleName(name)


def data_tip(widget, text: str) -> None:
    """悬停里放数据（截短那一格的全文、记录的字段）。不是说明。"""
    widget.setToolTip(text or "")
    widget.setProperty("tipKind", "data" if text else "")


def bare_placeholder(edit, name: str) -> None:
    """占位只许是字段名本身。"""
    name = (name or "").strip()
    if len(name) > _PLACEHOLDER_MAX or any(m in name for m in _CLAUSE_MARKS):
        raise ValueError(f"占位只许是字段名本身（不超过 {_PLACEHOLDER_MAX} 个字、不带标点）：{name!r}")
    edit.setPlaceholderText(name)


def _is_tree_item(item) -> bool:
    from PySide6.QtWidgets import QTreeWidgetItem

    return isinstance(item, QTreeWidgetItem)


def _is_standard_item(item) -> bool:
    from PySide6.QtGui import QStandardItem

    return isinstance(item, QStandardItem)


def item_data_tip(item, text: str, column: int = 0) -> None:
    """一格上的悬停放数据（那一行的全文、出处、对象键）。空串 = 摘掉。`column` 只对树的格子有用。"""
    text = text or ""
    kind = "data" if text else None
    if _is_tree_item(item):
        item.setToolTip(column, text)
        item.setData(column, TIP_KIND_ROLE, kind)
    elif _is_standard_item(item):
        item.setToolTip(text)
        item.setData(kind, TIP_KIND_ROLE)
    else:                                   # QTableWidgetItem / QListWidgetItem
        item.setToolTip(text)
        item.setData(TIP_KIND_ROLE, kind)


def is_data_item(item, column: int = 0) -> bool:
    """这一格的悬停是不是经 `item_data_tip` 打上的数据。"""
    if _is_tree_item(item):
        return item.data(column, TIP_KIND_ROLE) == "data"
    return item.data(TIP_KIND_ROLE) == "data"
