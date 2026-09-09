"""铁律 5 护栏：界面上一律纯文字，禁 emoji、禁图形记号、禁 Markdown 记号。

这条护栏是 2026-08-28 补的——当天写设置页时，我自己在说明文案里写了
`系统**只读扫描**`，Markdown 星号原样显示在界面上。提示词里禁过、代码层给模型
输出加过净化闸门（bll/ai/sanitize.py），唯独**我们自己手写的界面文案**没人管。

做法：把每个页面建出来，遍历所有可见控件的文字（QLabel/QPushButton/QCheckBox 的
text、占位符、tooltip），逐字符查违禁区段。运行时扫比正则扫源码准——源码里
docstring、给模型的提示词、正则表达式里出现星号都是正常的。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QCheckBox,
    QComboBox,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
)

_app = QApplication.instance() or QApplication([])

#: emoji 与图形记号的 Unicode 区段。
#: 中文标点、全角空格、书名号这些排版字符**不在其列**——它们是正常中文文案。
_PICTOGRAPH_RANGES = (
    (0x1F000, 0x1FAFF),   # emoji、麻将牌、扑克、各类象形符号
    (0x2190, 0x21FF),     # 箭头
    (0x2460, 0x24FF),     # 带圈数字与字母
    (0x2500, 0x257F),     # 制表符
    (0x25A0, 0x25FF),     # 几何图形（■▲●◆）
    (0x2600, 0x27BF),     # 杂项符号与装饰符号（☀★✓✗✦）
    (0x2B00, 0x2BFF),     # 杂项符号与箭头
    (0xFE0F, 0xFE0F),     # emoji 变体选择符
)

#: Markdown 记号：出现在界面文案里就是事故（Qt 不会把它渲染成格式）
_MARKDOWN_MARKERS = ("**", "##", "```", "|---", "- [ ]", "- [x]")

_PAGE_CLASSES = (
    ("activity.chat_activity", "ChatActivity"),
    ("activity.orders_activity", "OrdersActivity"),
    ("activity.check_activity", "CheckActivity"),
    ("activity.pricing_activity", "PricingActivity"),
    ("activity.dict_activity", "DictActivity"),
    ("activity.kb_activity", "KbActivity"),
    ("activity.settings_activity", "SettingsActivity"),
    ("activity.about_activity", "AboutActivity"),
)


def _pictograph_in(text: str) -> str:
    for ch in text:
        code = ord(ch)
        if any(lo <= code <= hi for lo, hi in _PICTOGRAPH_RANGES):
            return ch
    return ""


def _visible_texts(root) -> list[tuple[str, str]]:
    """(来源描述, 文字) 列表。占位符与 tooltip 也算——用户一样看得见。"""
    out: list[tuple[str, str]] = []
    for kind, widgets in (
        ("文字", root.findChildren(QLabel)),
        ("按钮", root.findChildren(QPushButton)),
        ("勾选", root.findChildren(QCheckBox)),
    ):
        for w in widgets:
            if w.text():
                out.append((f"{kind}", w.text()))
    for w in root.findChildren(QLineEdit):
        if w.placeholderText():
            out.append(("占位符", w.placeholderText()))
    for w in root.findChildren(QPlainTextEdit):
        if w.placeholderText():
            out.append(("占位符", w.placeholderText()))
    for w in root.findChildren(QComboBox):
        for i in range(w.count()):
            out.append(("下拉项", w.itemText(i)))
    for w in root.findChildren(object):
        tip = getattr(w, "toolTip", None)
        if callable(tip):
            text = tip()
            if text:
                out.append(("悬停提示", text))
    return out


@pytest.mark.parametrize(("module", "cls"), _PAGE_CLASSES)
def test_page_text_is_plain(module: str, cls: str) -> None:
    import importlib

    page = getattr(importlib.import_module(module), cls)()
    offenders: list[str] = []
    for where, text in _visible_texts(page):
        bad = _pictograph_in(text)
        if bad:
            offenders.append(f"{where}「{text[:40]}」含图形记号 {bad!r}")
        for marker in _MARKDOWN_MARKERS:
            if marker in text:
                offenders.append(f"{where}「{text[:40]}」含 Markdown 记号 {marker!r}")
    assert not offenders, f"{cls} 违反铁律 5：\n" + "\n".join(offenders)


def test_stage_bar_and_footer_text_is_plain() -> None:
    from bll.store import db as db_mod
    from bll.workflow.stages import stage_states
    from ui.widgets.stage_bar import StageBar
    from ui.widgets.stage_footer import StageFooter

    conn = db_mod.connect(":memory:")
    states = stage_states(conn)
    conn.close()

    for widget in (StageBar(), StageFooter()):
        widget.set_states(states)
        for where, text in _visible_texts(widget):
            assert not _pictograph_in(text), f"{where}「{text}」"
            for marker in _MARKDOWN_MARKERS:
                assert marker not in text, f"{where}「{text}」含 {marker!r}"


def test_the_guard_actually_catches_things() -> None:
    """守卫本身要能逮住东西，否则它是个摆设。"""
    assert _pictograph_in("已完成 ✅") == "✅"
    assert _pictograph_in("警告 ⚠️")
    assert _pictograph_in("→ 下一步")
    assert _pictograph_in("正常的中文，含「书名号」与全角空格　") == ""
    assert _pictograph_in("含 ASCII 星号 * 和括号（）") == ""
