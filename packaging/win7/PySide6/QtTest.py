"""PySide6.QtTest → PySide2.QtTest（Win7 版垫片）。

**只给测试用**，生产代码一行都不 import 它（`main.py` 那条启动路上没有它）。
加它是为了守住「整套 pytest 在 PySide2/3.8 上也能跑」这条已经写进 CLAUDE.md 的性质
——2026-09-23 给「点眼睛冒四个泡」补的两条回归用例必须走 `QTest.mouseClick(窗口, …)`
那条**平台事件**的路：真实鼠标按下时 Qt 第一个 notify 的是 QWidgetWindow（QWindow，
不是 QWidget），而那正是那次 blocker 的成因，`btn.click()` 照不出来。

Qt5 与 Qt6 的 QTest 在这两条用例用到的那几个函数上签名一致，所以原样转发即可。
"""

from PySide2.QtTest import *        # noqa: F401,F403
from PySide2.QtTest import QTest as _QTest

if not hasattr(_QTest, "qWait"):
    # PySide2 5.15 的 QTest 没绑 qWait（PySide6 有）。2026-12-02 在这套环境上跑全套测试时 35 条用例栽在这一句上
    # （自动更新、新手引导、扩展更新那几份）。照 Qt 自己的做法补一个：转着事件循环等这么多毫秒。
    def _q_wait(ms: int) -> None:
        from PySide2.QtCore import QEventLoop, QTimer

        loop = QEventLoop()
        QTimer.singleShot(max(0, int(ms)), loop.quit)
        loop.exec_()

    _QTest.qWait = staticmethod(_q_wait)
