"""小眼睛被别家的置顶窗压住时顶回去（`ui/widgets/topmost.py`，2026-11-16）：只在 Windows 上跑。

用户：「修正一下小眼睛没法悬浮在所有窗口之上的问题」。眼睛的原生窗口一直带着置顶位，可置顶窗之间照样按先后排，
后来顶上来的别家置顶窗会压在它上面。离屏平台的 `winId` 是假句柄，z 序在那儿一条都验不到，所以这里照
`test_window_chrome_native.py` 的做法起一个子进程、用真的 `windows` 平台插件：

- 一扇**全透明**的置顶小窗（眼睛的那一套标志），摆在 (-20000, -20000)——不落在任何一块屏上，用户桌面上什么都看不见，
  显示时不激活、不抢焦点；
- 再起一个**别的进程**，在同一处建一扇置顶、不激活、几乎全透明的原生窗口压在它上面；
- 查：没别人时不算被压；别家那扇一上来就算被压；`keep_on_top` 顶回去之后不再被压、确实排到了别家那扇上面；
  自己进程后来的窗口压在上面不算（不然会把眼睛顶到自己的右键菜单上面）；置顶位被摘掉了也算被压、顶回去之后置顶位又在了。
全程子进程最后查一遍：两扇窗都不在任何一块屏上。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="只有 Windows 有这一层")

# 别家的那扇窗：原生 Win32、置顶、不激活、透明度 1/255，读到标准输入关掉就退出
_COMPETITOR = r'''
import ctypes, sys
from ctypes import wintypes
u = ctypes.WinDLL("user32"); k = ctypes.WinDLL("kernel32")
u.DefWindowProcW.restype = ctypes.c_ssize_t
u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
proc = WNDPROC(lambda h, m, w, l: u.DefWindowProcW(h, m, w, l))
class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]
k.GetModuleHandleW.restype = wintypes.HMODULE
hinst = k.GetModuleHandleW(None)
wc = WNDCLASSW(); wc.lpfnWndProc = proc; wc.hInstance = hinst; wc.lpszClassName = "ErpfTopmostProbe"
u.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
u.RegisterClassW(ctypes.byref(wc))
u.CreateWindowExW.restype = wintypes.HWND
u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int,
                              ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
                              wintypes.HINSTANCE, wintypes.LPVOID]
ex = 0x8 | 0x80 | 0x08000000 | 0x80000            # TOPMOST | TOOLWINDOW | NOACTIVATE | LAYERED
h = u.CreateWindowExW(ex, "ErpfTopmostProbe", "", 0x80000000, -20000, -20000, 120, 120, None, None, hinst, None)
u.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_ubyte, wintypes.DWORD]
u.SetLayeredWindowAttributes(h, 0, 1, 2)          # LWA_ALPHA：1/255，看不见但照样「看得见」
u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
u.ShowWindow(h, 4)                                 # SW_SHOWNOACTIVATE
u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
u.SetWindowPos(h, wintypes.HWND(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x10)
print(int(h), flush=True)
sys.stdin.read()
u.DestroyWindow.argtypes = [wintypes.HWND]
u.DestroyWindow(h)
'''

_SCRIPT = r'''
import ctypes, json, os, subprocess, sys
from ctypes import wintypes
sys.path.insert(0, os.environ["TOPMOST_ROOT"])
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget
app = QApplication([])
from ui.widgets import topmost
from ui.widgets.eye_assistant import POPUP_FLAGS

u = ctypes.WinDLL("user32")
u.GetWindow.restype = wintypes.HWND
u.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
u.GetWindowLongW.restype = ctypes.c_long
u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
u.MonitorFromRect.restype = wintypes.HANDLE
u.MonitorFromRect.argtypes = [ctypes.POINTER(wintypes.RECT), wintypes.DWORD]
u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]


def make():
    w = QWidget(None, POPUP_FLAGS)
    w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    w.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
    w.setGeometry(-20000, -20000, 80, 80)
    w.show()
    for _ in range(5):
        app.processEvents()
    return w


def off_screen(h):
    r = wintypes.RECT()
    u.GetWindowRect(h, ctypes.byref(r))
    return not u.MonitorFromRect(ctypes.byref(r), 0)      # MONITOR_DEFAULTTONULL


def above(h, other):
    p = u.GetWindow(h, 3)
    while p:
        if int(p) == int(other):
            return True
        p = u.GetWindow(p, 3)
    return False


res = {}
eye = make()
h = int(eye.winId())
res["alone"] = topmost.covered(h)
comp = subprocess.Popen([sys.executable, "-c", os.environ["TOPMOST_COMPETITOR"]],
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
try:
    other = int(comp.stdout.readline().strip() or 0)
    res["competitor_up"] = bool(other)
    res["competitor_above"] = above(h, other)
    res["covered_by_competitor"] = topmost.covered(h)
    res["raised"] = topmost.keep_on_top(eye)
    res["covered_after_raise"] = topmost.covered(h)
    res["competitor_still_above"] = above(h, other)
    res["raised_again"] = topmost.keep_on_top(eye)          # 没被压：什么都不做
    mine = make()                                           # 自己进程后来的窗口压在上面
    res["own_window_above"] = above(h, int(mine.winId()))
    res["covered_by_own"] = topmost.covered(h)
    u.SetWindowPos(h, wintypes.HWND(-2), 0, 0, 0, 0, 0x1 | 0x2 | 0x10)     # HWND_NOTOPMOST：置顶位被摘掉
    res["lost_topmost_bit"] = not (u.GetWindowLongW(h, -20) & 0x8)
    res["covered_when_not_topmost"] = topmost.covered(h)
    res["raised_back"] = topmost.keep_on_top(eye)
    res["topmost_bit_back"] = bool(u.GetWindowLongW(h, -20) & 0x8)
    res["off_screen"] = off_screen(h) and off_screen(other) and off_screen(int(mine.winId()))
finally:
    comp.stdin.close()
    comp.wait(10)
print(json.dumps(res))
'''


def test_eye_is_raised_back_over_a_foreign_topmost_window() -> None:
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "windows"
    env["TOPMOST_ROOT"] = str(ROOT)
    env["TOPMOST_COMPETITOR"] = _COMPETITOR
    if "PySide2" not in sys.modules:
        # 开发机上 shell 里要是还留着 Win7 那条垫片路径，会把这一套 Qt6 带歪：拿掉。真在 Win7 那套上跑时
        # （`PySide6` 就是转给 PySide2 的垫片，2026-12-02 起全套也在那套上跑）得留着，不然子进程找不到 PySide6
        env.pop("PYTHONPATH", None)
    proc = subprocess.run([sys.executable, "-X", "utf8", "-c", _SCRIPT], env=env, cwd=str(ROOT),
                          capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert proc.returncode == 0, proc.stderr[-3000:]
    res = json.loads(proc.stdout.strip().splitlines()[-1])
    assert res["off_screen"], f"探针窗口不许落到用户的屏幕上：{res}"
    assert res["alone"] is False, res
    assert res["competitor_up"] and res["competitor_above"], res
    assert res["covered_by_competitor"] is True, "别家后来的置顶窗压在上面：算被压"
    assert res["raised"] is True and res["covered_after_raise"] is False, res
    assert res["competitor_still_above"] is False, "顶回去之后排在别家那扇上面"
    assert res["raised_again"] is False, "没被压就不重排"
    assert res["own_window_above"] is True and res["covered_by_own"] is False, \
        "自己进程的窗口（菜单、泡、小窗）压在上面不算"
    assert res["lost_topmost_bit"] and res["covered_when_not_topmost"] is True, res
    assert res["raised_back"] and res["topmost_bit_back"], "置顶位被摘掉了：顶回去之后置顶位又在了"
