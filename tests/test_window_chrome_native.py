"""真无边框窗框的 Win32 那一半（`ui/widgets/window_chrome.py`）：只在 Windows 上跑。

离屏平台的 `winId` 是个假句柄、`nativeEvent` 一次都不会被调，所以样式位、`WM_NCCALCSIZE`、
`WM_NCHITTEST` 这些在 `test_window_chrome_offscreen.py` 里一条都验不到——这里是它们唯一的自动化覆盖。

做法照调研时的探针：起一个子进程，平台插件用真的 `windows`，建一扇**从不显示**的窗
（几何放在 (-10000, -10000)，只 `winId()` 把原生窗口建出来，一次都不 show），装上窗框，然后：
- 样式位：THICKFRAME / SYSMENU / MINIMIZEBOX / MAXIMIZEBOX 都在，开着桌面合成时还有 CAPTION；
- 客户区 == 窗口矩形（系统边框没了），Qt 记的边框宽度是 0；
- 直接给它发 `WM_NCHITTEST`：四边四角、标题栏空白、标题栏里的按钮、正文、最大化键（贴靠布局开着）；
- `WM_NCCALCSIZE`：常态窗原样——**含一个压着任务栏、跨过工作区下边的矩形**；最大化又最小化、矩形在屏上也不夹
  （2026-10-04：夹不夹只在 `nccalc_rect` 一处判之后，丢掉「最大化」或「最小化」那一判时只有这两条会红）；
- 贴靠布局那几条非客户区鼠标消息：悬停 / 按下 / 离开记在最大化键上，按下被吞掉；
- 再跑一遍「没开桌面合成」（Win7 Basic / 经典主题那条路，拿假的合成状态顶上）：没有 CAPTION、
  `WM_NCACTIVATE` 自己答、画 1px 窗边。
全程窗口不可见（子进程最后自己查 `IsWindowVisible`），不在用户屏幕上闪任何东西；一次几秒内跑完。
**不发会真去最大化 / 关闭的消息**（那会把窗显示出来）。
另有一条拿**真主窗口**跑（2026-09-28 壳层接上窗框之后）：整个 MainWindow 建在一扇从不摆上屏的原生窗口里，
查标题栏里摆的那一条（返回 / 页签 / 开窗 / 明言AI）、三颗窗口键、正文、侧栏标志各自是标题栏还是客户区。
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

_SCRIPT = r'''
import ctypes, json, os, sys, time
from ctypes import wintypes

t0 = time.time()
sys.path.insert(0, os.environ["CHROME_ROOT"])
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QPushButton, QVBoxLayout, QWidget

app = QApplication([])
from ui.widgets import window_chrome as wc

mode = sys.argv[1]
api = wc._api()
if mode == "nocomp":
    api.composition_enabled = lambda: False      # Win7 Basic / 经典主题那条路

u = ctypes.WinDLL("user32")
u.SendMessageW.restype = ctypes.c_ssize_t
u.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
u.GetWindowLongW.restype = ctypes.c_long
u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
u.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
u.IsWindowVisible.argtypes = [wintypes.HWND]


class Win(QWidget):
    def nativeEvent(self, event_type, message):
        chrome = getattr(self, "chrome", None)
        r = chrome.native_event(event_type, message) if chrome is not None else None
        return r if r else (False, 0)


win = Win()
win.setObjectName("pageWindow")
bar = wc.TitleBar(win)
win.chrome = wc.FramelessChrome(win, bar.caption, snap_layouts=True)
lay = QVBoxLayout(win)
lay.setContentsMargins(0, 0, 0, 0)
lay.setSpacing(0)
lay.addWidget(bar)
label = QLabel("tab")
bar.add_left(label)
button = QPushButton("back")
bar.add_left(button)
body = QFrame()
lay.addWidget(body, 1)
win.setGeometry(-10000, -10000, 800, 600)
for w in [win] + win.findChildren(QWidget):
    if w.layout() is not None:
        w.layout().activate()

hwnd = int(win.winId())            # 建原生窗口 -> WinIdChange -> apply_native；从不 show
out = {"native": win.chrome._native, "composited": win.chrome._composited}
out["style"] = u.GetWindowLongW(hwnd, -16) & 0xFFFFFFFF
c, r = wintypes.RECT(), wintypes.RECT()
u.GetClientRect(hwnd, ctypes.byref(c))
u.GetWindowRect(hwnd, ctypes.byref(r))
out["client"] = [c.right - c.left, c.bottom - c.top]
out["window"] = [r.right - r.left, r.bottom - r.top]
fm = win.windowHandle().frameMargins()
out["qt_frame_margins"] = [fm.left(), fm.top(), fm.right(), fm.bottom()]

dpr = win.devicePixelRatioF()


def phys(p):
    return r.left + int(round(p.x() * dpr)), r.top + int(round(p.y() * dpr))


def hit_at(x, y):
    lp = ((y & 0xFFFF) << 16) | (x & 0xFFFF)
    return int(u.SendMessageW(hwnd, 0x0084, 0, lp))


def center(w):
    return w.mapTo(win, w.rect().center())


cap = bar.caption
empty = QPoint((button.mapTo(win, QPoint(0, 0)).x() + button.width() + cap.mapTo(win, QPoint(0, 0)).x()) // 2,
               bar.height() // 2)
out["hits"] = {
    "left": hit_at(r.left + 1, r.top + (r.bottom - r.top) // 2),
    "right": hit_at(r.right - 2, r.top + (r.bottom - r.top) // 2),
    "top": hit_at(r.left + (r.right - r.left) // 3, r.top + 1),
    "bottom": hit_at(r.left + (r.right - r.left) // 2, r.bottom - 2),
    "top_left": hit_at(r.left + 1, r.top + 1),
    "bottom_right": hit_at(r.right - 2, r.bottom - 2),
    "caption": hit_at(*phys(empty)),
    "label": hit_at(*phys(center(label))),
    "button": hit_at(*phys(center(button))),
    "client": hit_at(*phys(center(body))),
    "min": hit_at(*phys(center(cap.min_button))),
    "max": hit_at(*phys(center(cap.max_button))),
    "close": hit_at(*phys(center(cap.close_button))),
}

# WM_NCCALCSIZE（wParam 为假：lParam 就是一个 RECT）：不最大化时原样 = 整扇窗都是客户区
rc = wintypes.RECT(0, 0, 1000, 800)
u.SendMessageW(hwnd, 0x0083, 0, ctypes.addressof(rc))
out["nccalc"] = [rc.left, rc.top, rc.right, rc.bottom]
# 常态窗被拖得一半压在任务栏上（矩形跨过工作区的下边）：同样原样。上面那个矩形整个落在工作区里，
# 「最大化才夹」那道判断丢了也看不出来（2026-10-04 复核用变异实测：丢掉 IsZoomed 那一判全套照绿）
work, _edges = api.work_area(hwnd)
out["straddle"] = None
if work is not None:
    straddle = [work[0] + 100, work[3] - 300, work[0] + 900, work[3] + 300]
    rc = wintypes.RECT(*straddle)
    u.SendMessageW(hwnd, 0x0083, 0, ctypes.addressof(rc))
    out["straddle"] = {"proposal": straddle, "answer": [rc.left, rc.top, rc.right, rc.bottom]}

# 贴靠布局那几条非客户区鼠标消息（不发会真的去最大化的那一条）。
# 只在最大化键真是 HTMAXBUTTON、且悬停已经记上时才发「按下」：没被吞掉的 WM_NCLBUTTONDOWN
# 会让 DefWindowProc 进经典按钮的跟踪循环、等一次永远不会来的松手——子进程就挂住了
mx = cap.max_button
xy = phys(center(mx))
lp = ((xy[1] & 0xFFFF) << 16) | (xy[0] & 0xFFFF)
out["nc_hover"] = out["nc_down"] = False
out["nc_down_result"] = None
out["after_leave"] = None
out["maximized_after_up"] = None
if out["hits"]["max"] == 9:
    u.SendMessageW(hwnd, 0x00A0, 9, lp)                      # WM_NCMOUSEMOVE, HTMAXBUTTON
    out["nc_hover"] = mx._nc_hover
    if out["nc_hover"]:
        out["nc_down_result"] = int(u.SendMessageW(hwnd, 0x00A1, 9, lp))   # WM_NCLBUTTONDOWN
        out["nc_down"] = mx.nc_down()
        u.SendMessageW(hwnd, 0x02A2, 0, 0)                   # WM_NCMOUSELEAVE
        out["after_leave"] = [mx._nc_hover, mx.nc_down()]
        u.SendMessageW(hwnd, 0x00A2, 9, lp)                  # WM_NCLBUTTONUP：没按住，不该切最大化
        out["maximized_after_up"] = win.isMaximized()

if mode == "nocomp":
    out["ncactivate"] = int(u.SendMessageW(hwnd, 0x0086, 1, 0))
    out["nchdrawcaption"] = int(u.SendMessageW(hwnd, 0x00AE, 0, 0))
    from tests.probes_shell import border_on              # 查法 2026-10-06 起在用例这边

    out["border_on"] = border_on(win.chrome)
    m = win.contentsMargins()
    out["margins"] = [m.left(), m.top(), m.right(), m.bottom()]

out["visible"] = bool(u.IsWindowVisible(hwnd))
out["qt_hidden"] = win.isHidden()
win.destroy()
app.processEvents()
out["elapsed"] = time.time() - t0
print("RESULT " + json.dumps(out))
'''

# 最大化的窗跨显示器挪：WM_NCCALCSIZE 夹的是哪块屏的工作区（复核实测：按窗口找显示器时，
# 第一条消息里窗口还在老那块屏上，客户区被老屏的工作区夹成 8px 宽）。窗口同样从不显示：
# 只把 WS_MAXIMIZE 那一位写进样式（IsZoomed 就是看它），不发 SC_MAXIMIZE
_MAXMON_SCRIPT = r'''
import ctypes, json, os, sys, time
from ctypes import wintypes

t0 = time.time()
sys.path.insert(0, os.environ["CHROME_ROOT"])
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

app = QApplication([])
from ui.widgets import window_chrome as wc

api = wc._api()
u = ctypes.WinDLL("user32")
u.SendMessageW.restype = ctypes.c_ssize_t
u.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
u.GetWindowLongW.restype = ctypes.c_long
u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
u.SetWindowLongW.restype = ctypes.c_long
u.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                           ctypes.c_int, wintypes.UINT]
u.IsWindowVisible.argtypes = [wintypes.HWND]
u.IsZoomed.argtypes = [wintypes.HWND]
u.IsIconic.argtypes = [wintypes.HWND]
u.MonitorFromRect.restype = ctypes.c_void_p
u.MonitorFromRect.argtypes = [ctypes.POINTER(wintypes.RECT), wintypes.DWORD]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


class WINDOWPOS(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("hwndInsertAfter", wintypes.HWND), ("x", ctypes.c_int),
                ("y", ctypes.c_int), ("cx", ctypes.c_int), ("cy", ctypes.c_int), ("flags", wintypes.UINT)]


class NCCALCSIZE_PARAMS(ctypes.Structure):
    _fields_ = [("rgrc", wintypes.RECT * 3), ("lppos", ctypes.c_void_p)]


u.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MONITORINFO)]
ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(wintypes.RECT),
                          wintypes.LPARAM)
u.EnumDisplayMonitors.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ENUM, wintypes.LPARAM]

monitors = []


def _collect(hmon, _hdc, _prc, _lp):
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(MONITORINFO)
    if u.GetMonitorInfoW(hmon, ctypes.byref(info)):
        w = info.rcWork
        monitors.append({"handle": int(hmon), "work": [w.left, w.top, w.right, w.bottom]})
    return True


_cb = ENUM(_collect)
u.EnumDisplayMonitors(None, None, _cb, 0)


class Win(QWidget):
    def nativeEvent(self, event_type, message):
        chrome = getattr(self, "chrome", None)
        r = chrome.native_event(event_type, message) if chrome is not None else None
        return r if r else (False, 0)


def inflate(r, d=8):
    return [r[0] - d, r[1] - d, r[2] + d, r[3] + d]


def expected(proposal, handle):
    work, edges = api.monitor_work(handle)
    return list(wc.maximized_client_rect(proposal, work, autohide_edges=edges))


A = monitors[0]
win = Win()
bar = wc.TitleBar(win)
win.chrome = wc.FramelessChrome(win, bar.caption, snap_layouts=False)
QVBoxLayout(win).addWidget(bar)
win.setGeometry(A["work"][0] + 40, A["work"][1] + 40, 800, 600)
hwnd = int(win.winId())            # 建原生窗口 -> apply_native；从不 show
style = (u.GetWindowLongW(hwnd, -16) & 0xFFFFFFFF) | 0x01000000       # WS_MAXIMIZE
u.SetWindowLongW(hwnd, -16, style - (1 << 32) if style >= (1 << 31) else style)
out = {"native": win.chrome._native, "zoomed": bool(u.IsZoomed(hwnd)), "monitors": len(monitors)}


def nccalc(rect):
    wp = WINDOWPOS()
    params = NCCALCSIZE_PARAMS()
    for i in range(3):
        params.rgrc[i] = wintypes.RECT(*rect)
    params.lppos = ctypes.addressof(wp)
    u.SendMessageW(hwnd, 0x0083, 1, ctypes.addressof(params))
    r = params.rgrc[0]
    return [r.left, r.top, r.right, r.bottom]


# 1. 假的第二块屏（一块屏的机器上也跑）：MonitorFromWindow 答老那块，提议的矩形在新那块上
OLD, NEW = 0x10001, 0x10002
old_work = list(A["work"])
new_work = [old_work[2], old_work[1], old_work[2] + 1440, old_work[1] + 2500]
real_mfw, real_mfr = api.MonitorFromWindow, api.MonitorFromRect
api.MonitorFromWindow = lambda h, f: OLD
api.MonitorFromRect = lambda prc, f: NEW
api.monitor_work = lambda mon: {OLD: (tuple(old_work), ()), NEW: (tuple(new_work), ())}.get(mon, (None, ()))
try:
    out["fake"] = {"proposal": inflate(new_work), "answer": nccalc(inflate(new_work)), "work": new_work}
finally:
    api.MonitorFromWindow, api.MonitorFromRect = real_mfw, real_mfr
    del api.monitor_work

# 2. 真显示器：窗口自己那块屏上照常夹；哪块屏都不沾的提议（屏幕外）不夹
out["own"] = {"answer": nccalc(inflate(A["work"])), "expected": expected(inflate(A["work"]), A["handle"])}
off = [-32000, -32000, -31000, -31500]
out["offscreen"] = {"proposal": off, "answer": nccalc(off)}

# 3. 有第二块真屏时：窗口还在 A 上，提议的矩形在 B 上（直接发一条）；再真的 SetWindowPos 挪过去，
#    途中每一条 WM_NCCALCSIZE 的答案都要按提议那块屏夹
if len(monitors) >= 2:
    B = monitors[1]
    out["window_on"] = int(api.MonitorFromWindow(hwnd, 2) or 0)
    out["a_handle"], out["b_handle"] = A["handle"], B["handle"]
    prop = inflate(B["work"])
    out["cross"] = {"answer": nccalc(prop), "expected": expected(prop, B["handle"])}
    log = []
    orig = win.chrome._on_nccalcsize

    def spy(api_, msg, orig=orig, log=log):
        rect = api_.RECT.from_address(int(msg.lParam)) if msg.lParam else None
        before = [rect.left, rect.top, rect.right, rect.bottom] if rect else None
        res = orig(api_, msg)
        if rect is not None and api_.IsZoomed(win.chrome._hwnd):
            mon = u.MonitorFromRect(ctypes.byref(wintypes.RECT(*before)), 0)
            log.append({"before": before, "after": [rect.left, rect.top, rect.right, rect.bottom],
                        "expected": expected(before, int(mon)) if mon else before})
        return res

    win.chrome._on_nccalcsize = spy
    u.SetWindowPos(hwnd, None, prop[0], prop[1], prop[2] - prop[0], prop[3] - prop[1], 0x0004 | 0x0010)
    del win.chrome._on_nccalcsize
    out["move"] = log

# 4. 最大化又最小化（WS_MAXIMIZE 与 WS_MINIMIZE 都在，IsIconic 看的是后者）、提议的矩形在屏上：不夹。
#    真最小化时系统给的矩形在 -32000、哪块屏都不沾，「最小化不夹」那一判丢了也看不出来——这里给一个屏上的。
#    **放在最后**：WS_MINIMIZE 用 SetWindowLongW 写得上、撤不掉（实测），写上之后再挪窗会被摆到 -32000
WS_MINIMIZE = 0x20000000
both = (u.GetWindowLongW(hwnd, -16) & 0xFFFFFFFF) | WS_MINIMIZE
u.SetWindowLongW(hwnd, -16, both - (1 << 32) if both >= (1 << 31) else both)
out["iconic"] = bool(u.IsIconic(hwnd))
out["maxmin"] = {"proposal": inflate(A["work"]), "answer": nccalc(inflate(A["work"]))}

out["visible"] = bool(u.IsWindowVisible(hwnd))
win.destroy()
app.processEvents()
out["elapsed"] = time.time() - t0
print("RESULT " + json.dumps(out))
'''

# 真主窗口（2026-09-28 接上窗框之后）：整个 MainWindow 建在一扇**从不摆上屏**的原生窗口里
# （`WA_DontShowOnScreen`：Qt 里照常 show、布局与尺寸事件都到，Windows 那边从不 ShowWindow），
# 放在 (-30000, -30000)。建之前照 `main.py --selftest` 把库、界面配置、待办、导出目录、明言大脑服务器
# 都隔离掉（验证动作不碰真数据盘），眼睛那扇桌面顶层窗不让它冒出来。然后查样式位、客户区、
# 对标题栏的空白 / 页签之间的缝 / 页签 / 返回 / 三颗窗口键 / 正文 / 侧栏标志 / 四边四角发 WM_NCHITTEST。
_MAIN_SCRIPT = r'''
import ctypes, json, os, sys, time
from ctypes import wintypes

t0 = time.time()
root = os.environ["CHROME_ROOT"]
sys.path.insert(0, root)
os.chdir(root)
from main import _isolate_db_for_selftest

_isolate_db_for_selftest()

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication

app = QApplication([])
app.setStyle("Fusion")
from ui.styles.loader import apply_app_styles

apply_app_styles(app)

from activity.eye_controller import EyeController

EyeController._show_eye = lambda self: None     # 眼睛是桌面上的顶层窗，这里一律不让它露面

from activity.main_window import MainWindow

u = ctypes.WinDLL("user32")
u.SendMessageW.restype = ctypes.c_ssize_t
u.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
u.GetWindowLongW.restype = ctypes.c_long
u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
u.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
u.IsWindowVisible.argtypes = [wintypes.HWND]

win = MainWindow()
win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
win.setGeometry(-30000, -30000, 1440, 900)
win._open_tabs.extend(["orders", "check"])      # 三签：量得到页签之间的缝（不 _go：不进任何一页的门）
win._sync_tabs()
win.show()
for _ in range(5):
    app.processEvents()
hwnd = int(win.winId())
out = {"native": win.chrome()._native, "composited": win.chrome()._composited,
       "snap": win.chrome()._snap}
out["style"] = u.GetWindowLongW(hwnd, -16) & 0xFFFFFFFF
c, r = wintypes.RECT(), wintypes.RECT()
u.GetClientRect(hwnd, ctypes.byref(c))
u.GetWindowRect(hwnd, ctypes.byref(r))
out["client"] = [c.right - c.left, c.bottom - c.top]
out["window"] = [r.right - r.left, r.bottom - r.top]
fm = win.windowHandle().frameMargins()
out["qt_frame_margins"] = [fm.left(), fm.top(), fm.right(), fm.bottom()]
dpr = win.devicePixelRatioF()


def phys(p):
    return r.left + int(round(p.x() * dpr)), r.top + int(round(p.y() * dpr))


def hit_at(x, y):
    lp = ((y & 0xFFFF) << 16) | (x & 0xFFFF)
    return int(u.SendMessageW(hwnd, 0x0084, 0, lp))


def center(w):
    return w.mapTo(win, w.rect().center())


bar = win.title_bar()
cap = bar.caption
header = win._content_header
strip = header.tab_strip()
first = strip.tab_button(strip.keys()[0])
out["tabs"] = strip.keys()
out["hits"] = {
    "left": hit_at(r.left + 1, r.top + (r.bottom - r.top) // 2),
    "right": hit_at(r.right - 2, r.top + (r.bottom - r.top) // 2),
    "top": hit_at(r.left + (r.right - r.left) // 2, r.top + 1),
    "bottom": hit_at(r.left + (r.right - r.left) // 2, r.bottom - 2),
    "top_left": hit_at(r.left + 1, r.top + 1),
    "bottom_right": hit_at(r.right - 2, r.bottom - 2),
    "band": hit_at(*phys(QPoint(cap.mapTo(win, QPoint(0, 0)).x() - 12, bar.height() // 2))),
    "tab_gap": hit_at(*phys(first.mapTo(win, QPoint(first.width() + 1, first.height() // 2)))),
    "tab": hit_at(*phys(center(first))),
    "back": hit_at(*phys(center(header._back_btn))),
    "window_btn": hit_at(*phys(center(header._window_btn))),
    "chat_btn": hit_at(*phys(center(header._chat_btn))),
    "min": hit_at(*phys(center(cap.min_button))),
    "max": hit_at(*phys(center(cap.max_button))),
    "close": hit_at(*phys(center(cap.close_button))),
    "body": hit_at(*phys(center(win._stack))),
    "logo": hit_at(*phys(center(win._sidebar._logo))),
    "search": hit_at(*phys(center(win._sidebar._search))),
}
rc = wintypes.RECT(0, 0, 1000, 800)
u.SendMessageW(hwnd, 0x0083, 0, ctypes.addressof(rc))
out["nccalc"] = [rc.left, rc.top, rc.right, rc.bottom]
out["caption_right"] = cap.mapTo(win, QPoint(cap.width(), 0)).x()
out["win_width"] = win.width()
# Win10 / Win7（以及没开合成时）不最大化，窗框给 central 画 1px 窗边、留 1px 内边距：三颗键离窗口最右边差那 1px
from tests.chrome_probe import native_descendants      # 查法 2026-10-04 起在用例这边
from tests.probes_shell import border_on                # 查法 2026-10-06 起在用例这边

out["border_on"] = bool(border_on(win.chrome()))

out["native_children"] = len(native_descendants(win))
out["visible"] = bool(u.IsWindowVisible(hwnd))
out["eye_hidden"] = win._eye.isHidden()
out["elapsed"] = time.time() - t0
print("RESULT " + json.dumps(out), flush=True)
sys.stdout.flush()
os._exit(0)                                      # 不走 Qt 的收尾：窗口从没露过面，省掉析构竞争
'''

WS_CAPTION = 0x00C00000
WS_SYSMENU = 0x00080000
WS_THICKFRAME = 0x00040000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000


def _run(tmp_path: Path, mode: str, source: str = _SCRIPT) -> dict:
    script = tmp_path / f"chrome_native_{mode}.py"
    script.write_text(source, encoding="utf-8")
    # 环境照父进程（Win7 版那套靠 PYTHONPATH 挂垫片，子进程要跟着），只把 Qt 的平台换成真的
    env = {k: v for k, v in os.environ.items() if not k.startswith("QT_")}
    env["QT_QPA_PLATFORM"] = "windows"
    env["PYTHONUTF8"] = "1"
    env["CHROME_ROOT"] = str(ROOT)
    proc = subprocess.run([sys.executable, str(script), mode], cwd=str(ROOT), env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("RESULT ")]
    assert proc.returncode == 0 and lines, f"子进程没跑完：{proc.returncode}\n{proc.stdout}\n{proc.stderr}"
    return json.loads(lines[-1][len("RESULT "):])


def _check_common(out: dict) -> None:
    from ui.widgets import window_chrome as wc

    assert out["native"], "真 Windows 平台插件上窗框该接管"
    assert not out["visible"] and out["qt_hidden"], "窗口不许显示出来"
    style = out["style"]
    for bit, name in ((WS_THICKFRAME, "THICKFRAME"), (WS_SYSMENU, "SYSMENU"),
                      (WS_MINIMIZEBOX, "MINIMIZEBOX"), (WS_MAXIMIZEBOX, "MAXIMIZEBOX")):
        assert style & bit, f"样式里少了 {name}：{hex(style)}（没它就没有贴靠 / 最小化动画 / 系统菜单）"
    assert out["client"] == out["window"], f"客户区 {out['client']} 不等于窗口 {out['window']}：系统边框还在"
    assert out["qt_frame_margins"] == [0, 0, 0, 0], "Qt 记的边框宽度要是 0，不然几何会漂"
    assert out["nccalc"] == [0, 0, 1000, 800], "不最大化时 WM_NCCALCSIZE 原样"
    assert out["straddle"] is not None, "前提：找得到离这扇窗最近那块屏的工作区"
    assert out["straddle"]["answer"] == out["straddle"]["proposal"], \
        f"常态窗压着任务栏时也原样（只有最大化才夹进工作区）：{out['straddle']}"
    hits = out["hits"]
    assert hits["left"] == wc.HTLEFT
    assert hits["right"] == wc.HTRIGHT
    assert hits["top"] == wc.HTTOP
    assert hits["bottom"] == wc.HTBOTTOM
    assert hits["top_left"] == wc.HTTOPLEFT
    assert hits["bottom_right"] == wc.HTBOTTOMRIGHT
    assert hits["caption"] == wc.HTCAPTION, "标题栏空白处要能拖"
    assert hits["label"] == wc.HTCAPTION, "标题栏里的字也能拖"
    assert hits["button"] == wc.HTCLIENT, "标题栏里的按钮要能点"
    assert hits["client"] == wc.HTCLIENT
    assert hits["min"] == wc.HTCLIENT and hits["close"] == wc.HTCLIENT
    assert hits["max"] == wc.HTMAXBUTTON, "贴靠布局开着时最大化键是 HTMAXBUTTON"
    assert out["nc_hover"], "非客户区悬停要记在最大化键上"
    assert out["nc_down_result"] == 0 and out["nc_down"], "按下被吞掉、记成按下"
    assert out["after_leave"] == [False, False], "离开要清掉"
    assert out["maximized_after_up"] is False
    assert out["elapsed"] < 20, f"子进程太慢：{out['elapsed']:.1f}s"


def test_hybrid_frame_on_a_hidden_real_window(tmp_path: Path) -> None:
    out = _run(tmp_path, "comp")
    _check_common(out)
    if out["composited"]:
        assert out["style"] & WS_CAPTION, "开着桌面合成时要有 CAPTION（最小化动画靠它）"


def test_non_composited_path(tmp_path: Path) -> None:
    """Win7 Basic / 经典主题：没有 CAPTION、NCACTIVATE 自己答、画 1px 窗边。"""
    out = _run(tmp_path, "nocomp")
    _check_common(out)
    assert not out["composited"]
    assert not out["style"] & WS_CAPTION, "没开合成时要去掉 CAPTION，不然经典标题栏会画出来"
    assert out["ncactivate"] != 0, "WM_NCACTIVATE 照常切换激活（DefWindowProc 以 lParam=-1 回真）"
    assert out["nchdrawcaption"] == 0
    assert out["border_on"], "没开合成时系统不画边，自己画 1px"
    assert out["margins"] == [1, 1, 1, 1], "边开着时给那一层留 1px"


def test_the_real_main_window_is_frameless_on_a_hidden_native_window(tmp_path: Path) -> None:
    """真主窗口接上窗框之后（2026-09-28）：样式位齐、客户区就是整扇窗、标题栏哪儿能拖哪儿能点
    与设计一致——整条链（壳层 nativeEvent → 窗框 → 命中判定 → 标题栏里摆的那一条）在真 Windows 上走通。"""
    from ui.widgets import window_chrome as wc

    out = _run(tmp_path, "main", _MAIN_SCRIPT)
    assert out["native"], "真 Windows 平台插件上窗框该接管"
    assert not out["visible"], "主窗口不许摆上屏"
    assert out["eye_hidden"], "眼睛不许冒到桌面上"
    style = out["style"]
    for bit, name in ((WS_THICKFRAME, "THICKFRAME"), (WS_SYSMENU, "SYSMENU"),
                      (WS_MINIMIZEBOX, "MINIMIZEBOX"), (WS_MAXIMIZEBOX, "MAXIMIZEBOX")):
        assert style & bit, f"样式里少了 {name}：{hex(style)}"
    if out["composited"]:
        assert style & WS_CAPTION
    assert out["client"] == out["window"], f"客户区 {out['client']} 不等于窗口 {out['window']}：系统边框还在"
    assert out["qt_frame_margins"] == [0, 0, 0, 0]
    assert out["nccalc"] == [0, 0, 1000, 800]
    # Win10 / Win7 不最大化时有 1px 窗边（窗框留了 1px 内边距），三颗键贴着的是窗边里面那一列（2026-09-28 复核：
    # 原先写死相等，这台 Win11 上系统画边、不留内边距才过；换一台 Win10 当场就红）
    inset = 1 if out["border_on"] else 0
    assert out["caption_right"] == out["win_width"] - inset, "三颗窗口键要贴着窗口最右边"
    assert out["native_children"] == 0, "有自带原生窗口的子控件，窗边在那一块上拖不动"
    assert len(out["tabs"]) == 3
    hits = out["hits"]
    assert hits["left"] == wc.HTLEFT and hits["right"] == wc.HTRIGHT
    assert hits["top"] == wc.HTTOP and hits["bottom"] == wc.HTBOTTOM
    assert hits["top_left"] == wc.HTTOPLEFT and hits["bottom_right"] == wc.HTBOTTOMRIGHT
    assert hits["band"] == wc.HTCAPTION, "标题栏中间那段空白要能拖"
    assert hits["tab_gap"] == wc.HTCAPTION, "页签之间的空白要能拖"
    for name in ("tab", "back", "window_btn", "chat_btn", "min", "close", "body", "logo", "search"):
        assert hits[name] == wc.HTCLIENT, f"{name} 该是客户区（能点），实为 {hits[name]}"
    assert hits["max"] == (wc.HTMAXBUTTON if out["snap"] else wc.HTCLIENT)
    assert out["elapsed"] < 60, f"子进程太慢：{out['elapsed']:.1f}s"


def test_maximized_nccalcsize_clamps_to_the_monitor_of_the_proposed_rect(tmp_path: Path) -> None:
    """跨显示器挪一扇最大化的窗：夹客户区用的是提议的那个矩形所在的屏，不是窗口此刻所在的屏
    （复核实测：按窗口找，第一条 WM_NCCALCSIZE 把客户区夹成 8px 宽）。"""
    out = _run(tmp_path, "maxmon", _MAXMON_SCRIPT)
    assert out["native"] and out["zoomed"], "前提：窗框接管着、窗口算最大化"
    assert not out["visible"], "窗口不许显示出来"

    fake = out["fake"]
    assert fake["answer"] == fake["work"], \
        f"窗口还在老屏上、提议的矩形在新屏上：该夹进新屏的工作区 {fake['work']}，实为 {fake['answer']}"

    assert out["own"]["answer"] == out["own"]["expected"], "窗口自己那块屏上照常夹进工作区"
    assert out["offscreen"]["answer"] == out["offscreen"]["proposal"], \
        "提议的矩形哪块屏都不沾（屏幕外）：不夹，别夹成一个 0 宽的客户区"
    assert out["iconic"], "前提：WS_MINIMIZE 那一位写上了"
    assert out["maxmin"]["answer"] == out["maxmin"]["proposal"], \
        f"又最大化又最小化、提议的矩形在屏上：不夹（{out['maxmin']}）"

    if out["monitors"] >= 2:
        assert out["window_on"] == out["a_handle"] != out["b_handle"], "前提：窗口此刻在第一块屏上"
        assert out["cross"]["answer"] == out["cross"]["expected"], "直接发一条：按提议那块屏夹"
        assert out["move"], "真挪过去时该收到 WM_NCCALCSIZE"
        for step in out["move"]:
            assert step["after"] == step["expected"], f"挪的途中有一条夹错了：{step}"
    assert out["elapsed"] < 20, f"子进程太慢：{out['elapsed']:.1f}s"
