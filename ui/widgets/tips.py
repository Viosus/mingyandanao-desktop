"""界面上的悬停与占位只许三样（铁律 12，2026-09-28 立）：名字、数据、结果。这里是唯一的写法。

用户原话：「你做设计的习惯太差，很喜欢在一个功能旁边加很多备注，我现在需要你系统性地排查所有的提示，
不管有没有用，全部都删掉，如果我需要我会让你加回来。」

- `name_tip(w, name)`：只有图标的键——悬停与读屏名都是它的**名字本身**，不接「：一句说明」。
- `data_tip(w, text)`：悬停里放的是**数据**（截短那一格的全文、一条记录的几个字段），不是用法说明；
  打上 `tipKind="data"`，护栏测试据此放行。
- `bare_placeholder(edit, name)`：占位只许是缺掉的那个字段名本身（「搜索」「账号」「日期」），
  不许举例、不许说怎么填；超过 8 个字或带标点当场抛——写的人在开发机上就会看见。

用户点名要回来的提示，登记在 `tests/hint_allowlist.py`（日期 + 原话），别处不许自己加回去。
"""

from __future__ import annotations

_PLACEHOLDER_MAX = 8
_CLAUSE_MARKS = "，。；：,.;:！？!?（）()「」—…"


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
