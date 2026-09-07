"""「返回」入口（离屏，2026-09-07）。

背景：MainWindow.go_back() 与 20 步跳转历史从 2026-08-28 起就在，但全仓没有任何调用方——
用户实测「没有做任何返回键」。现在阶段条上有纯文字「返回」按钮、壳层挂 Alt+左 快捷键，
两者都走 _on_back；没有历史时按钮置灰、点了也只在底栏说一句而不静默。
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _window():
    from activity.main_window import MainWindow

    return MainWindow()


def _current_key(win) -> str:
    return win._page_key_of(win._stack.currentWidget())  # noqa: SLF001


def test_back_button_disabled_until_there_is_history() -> None:
    win = _window()
    assert not win._stage_bar._back_btn.isEnabled()  # noqa: SLF001
    assert win.go_back() is False


def test_back_button_returns_to_previous_page() -> None:
    win = _window()
    win._go("orders")  # noqa: SLF001
    win._go("check")  # noqa: SLF001
    assert _current_key(win) == "check"
    assert win._stage_bar._back_btn.isEnabled()  # noqa: SLF001
    win._stage_bar._back_btn.click()  # noqa: SLF001
    assert _current_key(win) == "orders"
    # 只剩一步历史都走完了就该置灰
    win._stage_bar._back_btn.click()  # noqa: SLF001
    assert not win._stage_bar._back_btn.isEnabled()  # noqa: SLF001


def test_back_shortcut_is_alt_left_and_button_is_plain_text() -> None:
    win = _window()
    assert win._back_shortcut.key().toString() == "Alt+Left"  # noqa: SLF001
    text = win._stage_bar._back_btn.text()  # noqa: SLF001
    assert text == "返回"
    assert win._stage_bar._back_btn.icon().isNull()  # noqa: SLF001 - 铁律 5：无图形记号


def test_back_with_no_history_says_so_in_footer() -> None:
    win = _window()
    win._on_back()  # noqa: SLF001
    assert "没有可返回" in win._footer._alarm_text.text()  # noqa: SLF001
