"""线条图标（ui/widgets/line_icons.py）：每一枚都画得出来、颜色跟着主题走、没有图形字符。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QRectF  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.widgets import theme  # noqa: E402
from ui.widgets import line_icons  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _ink(name: str, side: int = 48) -> int:
    img = QImage(side, side, QImage.Format.Format_ARGB32)
    img.fill(0)
    painter = QPainter(img)
    try:
        line_icons.paint_icon(painter, QRectF(0, 0, side, side), name, QColor("#000000"))
    finally:
        painter.end()
    return sum(1 for y in range(side) for x in range(side) if img.pixelColor(x, y).alpha() > 40)


@pytest.mark.parametrize("name", line_icons.ICON_NAMES)
def test_every_icon_draws_something(name: str) -> None:
    ink = _ink(name)
    assert 20 < ink < 48 * 48 * 0.8, f"{name} 画出来 {ink} 个像素，不像一枚线条图标"


def test_unknown_name_draws_nothing_and_does_not_raise() -> None:
    assert _ink("no-such-icon") == 0


def test_the_nav_and_quick_action_icons_exist() -> None:
    """侧栏、首页「你还可以」、工具栏、AI 面板头要用的名字一个都不能少。"""
    for name in ("home", "folder", "eye", "convert", "check", "book", "users", "chat", "gear",
                 "search", "sidebar", "grid", "list", "filter", "sort", "refresh", "more",
                 "expand", "collapse", "send", "paperclip", "contract", "drawing", "user-plus",
                 "book-plus", "new-chat", "history", "window", "logout", "user", "play",
                 "workbench", "close", "files"):
        assert name in line_icons.ICON_NAMES, name


def test_icon_colour_follows_the_theme() -> None:
    """颜色画的时候现取：同一个 token，深浅两套画出来的颜色不同（不许缓存成一枚位图）。"""
    colours = {}
    for mode in ("light", "dark"):
        theme.set_mode(mode)
        img = line_icons.icon_pixmap("more", size=24, token="text.primary", ratio=1.0).toImage()
        opaque = [img.pixelColor(x, y) for y in range(24) for x in range(24)
                  if img.pixelColor(x, y).alpha() == 255]
        assert opaque, mode
        colours[mode] = opaque[0].name()
    assert colours["light"] != colours["dark"]
    assert colours["light"].lower() == theme.tokens("light")["text.primary"].lower()


def test_icon_button_says_what_it_does_in_words() -> None:
    btn = line_icons.IconButton("search", "搜索（Ctrl+K）")
    assert btn.toolTip() == "搜索（Ctrl+K）"
    assert btn.accessibleName() == "搜索（Ctrl+K）"
    assert btn.text() == "", "图标按钮上不写字；说明在 tooltip 与读屏名里"
    btn.grab()                                       # 能画，不抛


def test_bound_icons_are_redrawn_when_the_style_changes() -> None:
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QPushButton

    btn = QPushButton("刷新")
    line_icons.bind_icon(btn, "refresh")
    first = btn.icon().pixmap(16, 16).toImage()
    theme.set_mode("dark" if theme.current_mode() == "light" else "light")
    QApplication.sendEvent(btn, QEvent(QEvent.Type.StyleChange))
    second = btn.icon().pixmap(16, 16).toImage()
    assert first != second, "换了主题，按钮上的图标要跟着重画"


def test_module_contains_no_pictographs() -> None:
    """铁律 5：本模块只存「怎么画」，一个图形字符都不许有。"""
    from tests.test_plain_text_ui import _pictograph_in

    src = (ROOT / "ui" / "widgets" / "line_icons.py").read_text(encoding="utf-8")
    assert not _pictograph_in(src)
