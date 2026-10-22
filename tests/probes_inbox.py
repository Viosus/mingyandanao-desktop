"""AI 收件箱页签只给测试看的几样（2026-10-21）：读页签与「是」那扇小窗的私有控件，不在界面类上加公开方法
（`tests/test_no_test_only_api.py`）。函数名照「要是有这个方法会叫什么」，第一个参数是那个对象。"""

from __future__ import annotations


def cell_for(panel, key: str):
    """页签上这一项「值」那一格摆的下拉（`_ChoiceCell`）；没摆回 None。"""
    return panel._cells.get(key)                     # noqa: SLF001


def shown_option(cell) -> str:
    """那一格下拉上现在摆着的选项原文；空着回空串。"""
    combo = cell.combo
    return str(combo.currentData() or "") if combo.currentIndex() >= 0 else ""


def option_names(cell) -> list:
    """下拉里列的选项（下拉上的名字）。"""
    return [cell.combo.itemText(i) for i in range(cell.combo.count())]


def choose(cell, option: str) -> None:
    """人在那一格的下拉里选一个（按选项原文或下拉上的名字认）：同真选，先换格再发 `activated`。"""
    combo = cell.combo
    for i in range(combo.count()):
        if option in (combo.itemData(i), combo.itemText(i)):
            combo.setCurrentIndex(i)
            combo.activated.emit(i)
            return
    raise KeyError(option)


def set_detail(dialog, text: str) -> None:
    """「是」那扇小窗的「内容」那一格。"""
    dialog._detail.setText(text)                     # noqa: SLF001


def set_option(dialog, option: str) -> None:
    """「是」那扇小窗里挑一个选项（按选项原文）。"""
    combo = dialog._option                           # noqa: SLF001
    combo.setCurrentIndex(combo.findData(option))


def set_field(dialog, key: str, text: str) -> None:
    """「是」那扇小窗里跟着问的那一项填一个值（下拉按选项原文或键上的名字认）。"""
    from PySide6.QtWidgets import QComboBox

    _row, field = dialog._fields[key]                # noqa: SLF001
    if isinstance(field, QComboBox):
        for i in range(field.count()):
            if text in (field.itemData(i), field.itemText(i)):
                field.setCurrentIndex(i)
                return
        raise KeyError(text)
    field.setText(text)


def save_enabled(dialog) -> bool:
    return dialog._save_btn.isEnabled()              # noqa: SLF001


def click_save(dialog) -> None:
    """点「是」那扇小窗的「保存」（灰着就什么都不做，同真点）。"""
    dialog._save_btn.click()                         # noqa: SLF001
