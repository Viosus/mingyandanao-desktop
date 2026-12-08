"""PySide6.QtPrintSupport → PySide2.QtPrintSupport（Win7 版垫片，2026-12-07）。

订单文件夹「返利明细」页签那张返利审批表要能打印（用户 2026-12-07 第 6 条：「可编辑、可下载、可打印」），
全仓第一次用到打印：`QPrinter` + `QPrintDialog`，正文交给 `QTextDocument.print_`。Qt5 与 Qt6 在这几样上签名一致，
原样转发；`QPrintDialog.exec()` 照 QtWidgets 那样补成转调 `exec_()` 的真函数（见 `_qt5_compat` 文件头「⚠」那段）。
打包时 Win7 那份 spec 要留 `Qt5PrintSupport.dll` 与 `plugins/printsupport/windowsprintersupport.dll`（`_MUST_KEEP` 盯着）。
"""

from PySide2 import QtPrintSupport as _ps
from PySide2.QtPrintSupport import *     # noqa: F401,F403

from . import _qt5_compat as _compat

_compat.install(_ps)
