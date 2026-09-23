"""「返回」入口（离屏，2026-09-07）。

背景：MainWindow.go_back() 与 20 步跳转历史从 2026-08-28 起就在，但全仓没有任何调用方——
用户实测「没有做任何返回键」。现在阶段条上有「返回」按钮、壳层挂 Alt+左 快捷键，
两者都走 _on_back；没有历史时按钮置灰、点了也只在底栏说一句而不静默。

2026-09-23 用户点名「很多界面根本没有返回上一步的箭头」，这颗按钮因此配了一枚
**画出来的**箭头图标。下面那条用例的本意一直是「按钮上不许出现箭头**字符**」
（铁律 5 扫的是文字），不是「不许有图标」——判据跟着 2026-09-15
「禁 emoji 继续，只放行界面元素」那条拍板走，见 ui/widgets/arrow_marks.py。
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


def test_back_shortcut_is_alt_left_and_the_button_says_返回_with_an_arrow() -> None:
    win = _window()
    assert win._back_shortcut.key().toString() == "Alt+Left"  # noqa: SLF001
    btn = win._stage_bar._back_btn  # noqa: SLF001

    assert btn.text() == "返回"          # 字还在，箭头是加的不是换的
    # 铁律 5 管的是**文字**：箭头（U+2190–U+21FF）与几何图形（U+25A0–U+25FF）
    # 不许出现在 text / tooltip 里。`tests/test_plain_text_ui.py` 扫的也是这些。
    banned = set(range(0x2190, 0x2200)) | set(range(0x25A0, 0x2600))
    assert not [c for c in btn.text() + btn.toolTip() if ord(c) in banned]
    # 而箭头本身**必须在**：2026-09-23 用户要的就是它，图标哪天被谁顺手删了要当场红
    assert not btn.icon().isNull()


def test_back_with_no_history_says_so_in_footer() -> None:
    win = _window()
    win._on_back()  # noqa: SLF001
    assert "没有可返回" in win._footer._alarm_text.text()  # noqa: SLF001
