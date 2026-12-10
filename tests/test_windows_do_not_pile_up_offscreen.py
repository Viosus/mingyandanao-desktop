"""用例之间顶层窗口不许越攒越多（2026-09-28 晚，全套卡死查出来的）。

离屏用例没有事件循环，`deleteLater()` 排的删除从来不执行、主窗口又被自己的绑定方法兜成 gc 看不穿的环，
每一扇 MainWindow 带着 34 个顶层控件活到进程结束；全套攒到 8GB，排在后面的分屏用例一台机器上红 6 条、
另一台上单核 100% 卡死。conftest 的 `_drop_windows_this_test_left_behind` 在每条用例收尾把它新建的
顶层窗删掉——这里用两条**按顺序跑**的用例钉住：前一条建一扇真主窗口、走两页，后一条开头数顶层窗。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])

_BEFORE: list[int] = []


def test_a_builds_a_main_window_and_walks_two_pages() -> None:
    from activity.main_window import MainWindow

    _BEFORE.append(len(QApplication.topLevelWidgets()))
    win = MainWindow()
    win.show()
    win._go("orders")                   # noqa: SLF001
    win._go("home")                     # noqa: SLF001
    assert len(QApplication.topLevelWidgets()) > _BEFORE[0], "主窗口连同眼睛、泡本来就是几扇顶层窗"


def test_b_the_next_test_starts_without_them() -> None:
    assert _BEFORE, "要和上一条一起、按顺序跑"
    assert len(QApplication.topLevelWidgets()) <= _BEFORE[0], (
        "上一条用例建的主窗口与它带出来的顶层控件没被收掉——全套里几百处 MainWindow() 会攒成几个 GB")
