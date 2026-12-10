"""让置顶的小窗一直在最上面（2026-11-16 用户：「修正一下小眼睛没法悬浮在所有窗口之上的问题」）。

眼睛那扇原生窗口其实一直带着置顶位（`WS_EX_TOPMOST`，`Qt.WindowStaysOnTopHint` 给的，探针实查过）。
它还是会被压住，是因为 Windows 的「置顶」只是一层：置顶的窗口之间照样按先后排，**后来顶上来的置顶窗压在前面
的上面**——别家的悬浮球、截图工具、视频播放器的「总在最前」、全屏的游戏与直播窗、会议软件的共享条，一个顶上来
就把眼睛盖住，而我们从来不重新顶回去（Qt 只在显示那一刻置顶一次）。豆包那颗球也是靠自己隔一会儿顶回去的。

做法：眼睛本来就有一个追鼠标的计时器（露着时 60 / 400 毫秒一拍），每隔 `CHECK_S` 秒顺手问一次 `covered`——
z 序里排在它上面的窗口，有没有一扇**别的程序的、看得见的、和它叠在一起的**；有才 `SetWindowPos(HWND_TOPMOST)`
把它（连同它名下的泡与小窗，不带 `SWP_NOOWNERZORDER`）重新顶到最上面，不抢焦点、不挪位置。没被压就什么都不做——
两个都想在最上面的程序只有真叠在一起时才会互相顶，不会每秒白白重排一遍。

不算「压着它」的：
- 我们自己进程的窗口（它名下的泡与小窗、右键菜单、悬停名字、确认框）——把眼睛顶到自己的菜单上面，菜单就点不着了；
- 系统自己的弹出层（`SKIP_CLASSES`：任务栏、开始菜单 / 搜索 / 通知中心、任务栏缩略图、Alt+Tab、右键菜单、悬停提示、
  输入法候选框）——人点开它们就是要看它们，关了眼睛自然露出来，跟它们抢只会盖住开始菜单；
- 点得穿的透明叠层（`WS_EX_TRANSPARENT`：显卡的游戏叠层、护眼软件的调色层）——它们本来就不挡眼睛；
- 藏着的、最小化的、被系统隐身（cloaked：别的虚拟桌面上的、挂起的商店应用）的、和眼睛不沾边的。

只在真正的 Windows 平台插件上做事（离屏、minimal 平台的 `winId` 是假句柄，`window_chrome.on_native_windows`）；
任何一步调用失败都当没被压——眼睛摆不到最上面比整个程序起不来轻得多。
"""

from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes

#: 多久查一次（秒）。眼睛的计时器每一拍都过来，到点才真的查
CHECK_S = 1.0

#: 系统自己的弹出层：压在眼睛上面不算（见文件头）
SKIP_CLASSES = frozenset({
    "Shell_TrayWnd", "Shell_SecondaryTrayWnd",            # 任务栏
    "NotifyIconOverflowWindow", "TopLevelWindowForOverflowXamlIsland",   # 托盘展开
    "Windows.UI.Core.CoreWindow",                         # 开始菜单、搜索、通知中心、操作中心
    "XamlExplorerHostIslandWindow", "MultitaskingViewFrame", "ForegroundStaging",   # Alt+Tab / 任务视图
    "TaskListThumbnailWnd", "TaskListOverlayWnd",          # 任务栏缩略图
    "#32768", "SysShadow", "tooltips_class32",             # 右键菜单、它的阴影、悬停提示
    "IME", "MSCTFIME UI",                                  # 输入法
})

_GW_HWNDPREV = 3
_GWL_EXSTYLE = -20
_WS_EX_TOPMOST = 0x00000008
_WS_EX_TRANSPARENT = 0x00000020
_HWND_TOPMOST = -1
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOACTIVATE = 0x0010
_DWMWA_CLOAKED = 14
#: z 序往上最多看这么多扇（置顶那一层通常十几扇；防一个坏掉的窗口链让它一直走下去）
_MAX_WALK = 512

_API = None


class _Api:
    """user32 / dwmapi 的几个函数，各自声明好参数（不改全局 `ctypes.windll` 上的 argtypes）。"""

    def __init__(self) -> None:
        u = ctypes.WinDLL("user32", use_last_error=True)
        self.GetWindow = u.GetWindow
        self.GetWindow.restype = wintypes.HWND
        self.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
        self.IsWindowVisible = u.IsWindowVisible
        self.IsWindowVisible.restype = wintypes.BOOL
        self.IsWindowVisible.argtypes = [wintypes.HWND]
        self.IsIconic = u.IsIconic
        self.IsIconic.restype = wintypes.BOOL
        self.IsIconic.argtypes = [wintypes.HWND]
        self.GetWindowLongW = u.GetWindowLongW
        self.GetWindowLongW.restype = ctypes.c_long
        self.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        self.GetWindowRect = u.GetWindowRect
        self.GetWindowRect.restype = wintypes.BOOL
        self.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        self.GetWindowThreadProcessId = u.GetWindowThreadProcessId
        self.GetWindowThreadProcessId.restype = wintypes.DWORD
        self.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self.GetClassNameW = u.GetClassNameW
        self.GetClassNameW.restype = ctypes.c_int
        self.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self.SetWindowPos = u.SetWindowPos
        self.SetWindowPos.restype = wintypes.BOOL
        self.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_int, ctypes.c_int, wintypes.UINT]
        try:
            d = ctypes.WinDLL("dwmapi")
            self.DwmGetWindowAttribute = d.DwmGetWindowAttribute
            self.DwmGetWindowAttribute.restype = ctypes.c_long
            self.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        except (OSError, AttributeError):       # Vista 以前没有 dwmapi：就当没有隐身这回事
            self.DwmGetWindowAttribute = None


def _api() -> _Api | None:
    global _API
    if _API is None:
        if sys.platform != "win32":
            return None
        try:
            _API = _Api()
        except (OSError, AttributeError):
            return None
    return _API


def _rect(api: _Api, hwnd) -> tuple | None:
    r = wintypes.RECT()
    if not api.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    if r.right <= r.left or r.bottom <= r.top:
        return None
    return r.left, r.top, r.right, r.bottom


def _overlaps(a: tuple, b: tuple) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _cloaked(api: _Api, hwnd) -> bool:
    if api.DwmGetWindowAttribute is None:
        return False
    value = ctypes.c_int(0)
    try:
        hr = api.DwmGetWindowAttribute(hwnd, _DWMWA_CLOAKED, ctypes.byref(value), ctypes.sizeof(value))
    except OSError:
        return False
    return int(hr or 0) == 0 and value.value != 0


def _class_name(api: _Api, hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    n = api.GetClassNameW(hwnd, buf, 256)
    return buf.value if n > 0 else ""


def covered(hwnd: int, pid: int | None = None) -> bool:
    """`hwnd` 这扇窗此刻是不是被别家的窗口压着了（或者它丢了置顶位）。拿不准一律答 False。"""
    api = _api()
    if api is None or not hwnd:
        return False
    try:
        if not api.IsWindowVisible(hwnd):
            return False
        if not api.GetWindowLongW(hwnd, _GWL_EXSTYLE) & _WS_EX_TOPMOST:
            return True                         # 置顶位被谁摘掉了：普通窗口都能压到它上面
        mine = _rect(api, hwnd)
        if mine is None:
            return False
        own_pid = os.getpid() if pid is None else int(pid)
        other = api.GetWindow(hwnd, _GW_HWNDPREV)
        for _ in range(_MAX_WALK):
            if not other:
                return False
            if _covers(api, other, mine, own_pid):
                return True
            other = api.GetWindow(other, _GW_HWNDPREV)
    except (OSError, ValueError, ctypes.ArgumentError):
        return False
    return False


def _covers(api: _Api, other, mine: tuple, own_pid: int) -> bool:
    """排在上面的这一扇 `other` 算不算压着眼睛（见文件头「不算的」）。"""
    if not api.IsWindowVisible(other) or api.IsIconic(other):
        return False
    owner = wintypes.DWORD(0)
    api.GetWindowThreadProcessId(other, ctypes.byref(owner))
    if owner.value == own_pid:
        return False
    if api.GetWindowLongW(other, _GWL_EXSTYLE) & _WS_EX_TRANSPARENT:
        return False
    rect = _rect(api, other)
    if rect is None or not _overlaps(rect, mine):
        return False
    if _class_name(api, other) in SKIP_CLASSES:
        return False
    return not _cloaked(api, other)


def raise_topmost(hwnd: int) -> bool:
    """把 `hwnd` 顶到置顶那一层的最上面（连同它名下的窗口），不抢焦点、不挪位置、不改大小。"""
    api = _api()
    if api is None or not hwnd:
        return False
    try:
        return bool(api.SetWindowPos(hwnd, _HWND_TOPMOST, 0, 0, 0, 0,
                                     _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE))
    except (OSError, ValueError, ctypes.ArgumentError):
        return False


def keep_on_top(widget) -> bool:
    """`widget`（一扇露着的置顶小窗）被别家压住了就顶回去。返回这一次顶了没有。"""
    try:
        from ui.widgets.window_chrome import on_native_windows

        if not on_native_windows() or widget.isHidden():
            return False
        hwnd = int(widget.winId())
    except (RuntimeError, TypeError, ValueError):       # 窗口正在拆 / 还没有原生句柄
        return False
    if not covered(hwnd):
        return False
    return raise_topmost(hwnd)
