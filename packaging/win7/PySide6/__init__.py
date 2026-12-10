"""Win7 版专用的 `PySide6` 垫片：把导入原样转给 PySide2（Qt 5.15）。

为什么用垫片而不是把 79 个文件改成 PySide2
------------------------------------------
2026-09-09 用户要「做一个 Win7 能用的版本发布网上，Win10 版本不变」。Win7 上不去的
原因有两道坎（当天实测）：① `python314.dll` 要 `api-ms-win-core-path-l1-1-0.dll`
（PathCch*，Win8 才有）；② **Qt6 的 `qwindows.dll` 平台插件要 WinRT**——这个绕不过，
没有平台插件连窗口都开不出来。所以 Win7 版必须是 Python 3.8 + PySide2/Qt5.15。

但**代码库绝不分叉**：分叉意味着以后每个功能都要做两遍，或者 Win7 分支就地冻结。
改成让同一份源码两边都能跑——Win10 版装真 PySide6，Win7 版把这个目录放进 sys.path，
`import PySide6` 就落到这里、再转给 PySide2。源码一行不用改。

只提供**源码真正用到的** 3 个模块（QtWidgets / QtCore / QtGui）。
**故意不提供 QtPdf / QtPdfWidgets**：Qt5 的 Python 绑定里根本没有它们，
这里缺着正好让 `ui/widgets/pdf_viewer.available()` 走它已有的降级路径
（返回 False + 中文原因 → 调用方退回系统程序打开），不用改一行代码。
"""

import PySide2 as _p2
from PySide2 import QtCore as _c, QtGui as _g, QtWidgets as _w

from . import _qt5_compat as _compat

# Qt5 只有 exec_()，Qt6 才有 exec()——在这里一次补齐，源码里那 22 处 `.exec()` 照常能用
_compat.install(_c, _g, _w)
# Qt6 的 event.position() / globalPosition()，Qt5 叫 localPos() / screenPos()
_compat.install_event_aliases(_g, _w)

__version__ = _p2.__version__
__all__ = ["QtCore", "QtGui", "QtWidgets"]
