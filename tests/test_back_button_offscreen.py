"""「返回」入口（离屏，2026-09-07）。

背景：MainWindow.go_back() 与 20 步跳转历史从 2026-08-28 起就在，但全仓没有任何调用方——
用户实测「没有做任何返回键」。于是加了「返回」按钮、壳层挂 Alt+左 快捷键，
两者都走 _on_back；没有历史时按钮置灰、点了也只在底栏说一句而不静默。

2026-09-23 用户点名「很多界面根本没有返回上一步的箭头」，这颗按钮因此配了一枚
**画出来的**箭头图标。下面那条用例的本意一直是「按钮上不许出现箭头**字符**」
（铁律 5 扫的是文字），不是「不许有图标」——判据跟着 2026-09-15
「禁 emoji 继续，只放行界面元素」那条拍板走，见 ui/widgets/arrow_marks.py。

2026-09-24 明言大脑电脑版改版：顶部阶段条退休，这颗按钮搬到内容区顶上那条细栏
（`ui/widgets/content_header.py`，`win._content_header._back_btn`），行为一样不少。
启动页从对话换成了首页，所以「第一次切页」本身就会压一条历史（回得去首页）。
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


def _back_btn(win):
    return win._content_header._back_btn  # noqa: SLF001


def test_back_button_disabled_until_there_is_history() -> None:
    win = _window()
    btn = _back_btn(win)
    assert not btn.isEnabled()
    # 灰着也要说为什么，不许只是一颗点不动的键（铁律 6）
    assert "上一页" in btn.toolTip()
    assert win.go_back() is False
    assert not btn.isEnabled()


def test_back_button_returns_to_previous_page() -> None:
    win = _window()
    assert win.current_page_key() == "home"          # 启动在首页（2026-09-24 改版）
    win._go("orders")  # noqa: SLF001
    win._go("check")  # noqa: SLF001
    assert win.current_page_key() == "check"
    btn = _back_btn(win)
    assert btn.isEnabled()
    btn.click()
    assert win.current_page_key() == "orders"
    assert btn.isEnabled(), "还有首页那一步可回"
    btn.click()
    assert win.current_page_key() == "home"
    # 历史都走完了就该置灰
    assert not btn.isEnabled()


def test_back_shortcut_is_alt_left_and_the_button_says_返回_with_an_arrow() -> None:
    win = _window()
    assert win._back_shortcut.key().toString() == "Alt+Left"  # noqa: SLF001
    btn = _back_btn(win)

    assert btn.text() == "返回"          # 字还在，箭头是加的不是换的
    # 铁律 5 管的是**文字**：箭头（U+2190–U+21FF）与几何图形（U+25A0–U+25FF）
    # 不许出现在 text / tooltip 里。`tests/test_plain_text_ui.py` 扫的也是这些。
    banned = set(range(0x2190, 0x2200)) | set(range(0x25A0, 0x2600))
    assert not [c for c in btn.text() + btn.toolTip() if ord(c) in banned]
    # 而箭头本身**必须在**：2026-09-23 用户要的就是它，图标哪天被谁顺手删了要当场红
    assert not btn.icon().isNull()

    # 快捷键与按钮走的是同一条路（_on_back）：按一下真的回去
    win._go("orders")  # noqa: SLF001
    win._go("check")  # noqa: SLF001
    win._back_shortcut.activated.emit()  # noqa: SLF001
    assert win.current_page_key() == "orders"


def test_back_with_no_history_says_so_in_footer() -> None:
    win = _window()
    win._on_back()  # noqa: SLF001
    assert "没有可返回" in win._footer._alarm_text.text()  # noqa: SLF001
