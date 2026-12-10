"""PySide6.QtGui → PySide2.QtGui（Win7 版垫片）。

两处 Qt6/Qt5 差异在这里抹平，源码不用改：
1. Qt6 把 QAction / QShortcut 从 QtWidgets 挪到了 QtGui；Qt5 里它们还在 QtWidgets。
2. Qt6 把 QFontDatabase 的查询方法改成了**静态**；Qt5 得先实例化
   （`QFontDatabase.families()` 在 Qt5 上直接调会抛
   "descriptor 'families' ... needs an argument"，2026-09-09 实测撞到）。
"""

from PySide2.QtGui import *                           # noqa: F401,F403
from PySide2.QtGui import QFontDatabase as _QFontDatabase5
from PySide2.QtWidgets import QAction, QShortcut      # noqa: F401 - Qt6 挪到 QtGui 的两个


class QFontDatabase(_QFontDatabase5):
    """把 Qt6 的静态用法转成 Qt5 的实例用法。

    只包 `families()`——`addApplicationFont` / `applicationFontFamilies` 在 Qt5 本来就是
    静态的（`bll/widgets/cjk_font.py` 用到的就这三个）。实例化要求 QApplication 已存在，
    调用点都在 `apply_app_styles` 之后，满足。
    """

    @staticmethod
    def families(*args):
        return _QFontDatabase5().families(*args)
