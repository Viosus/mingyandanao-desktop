"""PySide6.QtTest → PySide2.QtTest（Win7 版垫片）。

**只给测试用**，生产代码一行都不 import 它（`main.py` 那条启动路上没有它）。
加它是为了守住「整套 pytest 在 PySide2/3.8 上也能跑」这条已经写进 CLAUDE.md 的性质
——2026-09-23 给「点眼睛冒四个泡」补的两条回归用例必须走 `QTest.mouseClick(窗口, …)`
那条**平台事件**的路：真实鼠标按下时 Qt 第一个 notify 的是 QWidgetWindow（QWindow，
不是 QWidget），而那正是那次 blocker 的成因，`btn.click()` 照不出来。

Qt5 与 Qt6 的 QTest 在这两条用例用到的那几个函数上签名一致，所以原样转发即可。
"""

from PySide2.QtTest import *        # noqa: F401,F403
