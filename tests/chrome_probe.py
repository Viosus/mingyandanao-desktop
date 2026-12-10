"""窗框那几份用例共用的查法（2026-10-04 卡顿与瘦身第五波，从 `ui/widgets/window_chrome.py` 挪过来）。

`native_descendants` 原先放在窗框模块里，而程序自己从来不调它——只有用例拿它钉着「装窗框的窗底下
没有自带原生窗口的子控件」这条规矩（`test_window_chrome_offscreen` / `test_shell_chrome_offscreen` /
`test_window_chrome_native` 那条真主窗口的子进程）。规矩本身与为什么记在 `ui/widgets/window_chrome.py`
文件头的「踩点」里，这里只放查法。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget


def native_descendants(window: QWidget) -> list:
    """`window` 底下自己带原生窗口的子控件（`WA_NativeWindow`，或谁对它调过 `winId()`）。

    它们各有各的 HWND，鼠标落在上面时 `WM_NCHITTEST` 发给的是它们、不是顶层窗——窗边在那一块上
    就拖不动了。现在一个都没有；装窗框的窗的用例拿这个钉着，别哪天有人顺手 `winId()` 一下。
    """
    out = []
    for child in window.findChildren(QWidget):
        try:
            if child.isWindow():
                continue
            if child.testAttribute(Qt.WidgetAttribute.WA_NativeWindow):
                out.append(child)
        except RuntimeError:
            continue
    return out
