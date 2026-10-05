"""真无边框的窗框：自绘标题栏那一条、三颗窗口键、以及把 Windows 那层边框拿掉的胶水
（2026-09-28 第三轮第 2 条立）。

用户原话：「虽然有了无边浏览器的设计，但是“明言大脑电脑版V0.9”这几个字还是显示了，说明还没做到
无边框。以及右上角的最小化，全屏化和关闭都用的是windows给的ui，而不是自己设计的。」

**做法是「hybrid」**（调研 r3_survey_frameless 第 1 节，两个绑定上都在隐藏的 HWND 上逐条验过）：
Qt 这边设 `FramelessWindowHint`（于是 Qt 记的边框宽度是 0，几何不漂），Windows 那边把
`WS_THICKFRAME | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX`（开着桌面合成时再加 `WS_CAPTION`）
补回去，再在 `nativeEvent` 里答 `WM_NCCALCSIZE`（整扇窗都是客户区）与 `WM_NCHITTEST`
（哪儿算边、哪儿算标题栏）。这样 Aero Snap、Win+方向键、边缘缩放、最大化到工作区、最小化动画、
系统菜单（Alt+空格、右键标题栏空白处）全都还是 Windows 自己的，一样都不用手写。

**为什么不是另外两条路**：
- 只设 `FramelessWindowHint` 再靠 `startSystemMove/Resize`：样式退成 `WS_POPUP`，贴靠、Win+方向键、
  点任务栏最小化、最小化动画、系统菜单一并没了（`GetSystemMenu` 回 NULL）；
- 不设 `FramelessWindowHint` 只答 `WM_NCCALCSIZE`：Qt 仍以为边框是 (8,31,8,8)（Qt5）/ (0,31,0,0)（Qt6），
  每次挪窗、改大小，客户区与窗口几何就差一个标题栏高，修它要 Qt 的私有接口，Python 够不着；
- Qt 6.11 的 `ExpandedClientAreaHint`：Qt 5.15 没有（Win7 版要两套代码），而且保留原生标题栏语义。

**四件东西**：
- `hit_code(...)`：纯 Qt 层的命中判定，离屏可测。不最大化时四边四角是缩放区；最大化时没有边；
  打开了贴靠布局时最大化键算 `HTMAXBUTTON`；其余按鼠标下那个控件往上找：按钮、输入框、下拉、
  滚动区、`chromeDrag="off"` 一律是客户区，第一个 `chromeDrag="on"` 是标题栏（能拖、双击最大化）。
- `CaptionButton` / `CaptionButtons`：最小化 / 最大化-还原 / 关闭三颗键，**画出来的**（铁律 5：
  图形是界面元素，不是字）。没有悬停说明，读屏名就是名字本身（第三轮第 4 条）。
  不接按下的波纹（`press_feedback.EXCLUDED` 里有它们三个的名字）：窗边上荡出一圈是坏掉的样子，
  Windows 自己的三颗也不荡。
- `FramelessChrome`：装在一扇顶层窗上。构造时加 `FramelessWindowHint`；原生窗口建出来
  （`WinIdChange`）与每次 `Show` 时补样式；窗口的 `nativeEvent` 把消息转给 `native_event`；
  三颗键发的命令走 `WM_SYSCOMMAND`——与 Windows 自己那三颗发的一模一样，所以最小化动画、
  「还原到贴靠前的位置」、关闭时的那道「有没有草稿」闸门全都照旧。离屏 / 非 Windows 退回
  `showMinimized` / `showMaximized` / `showNormal` / `close()`。
- `TitleBar`：`QFrame#titleBar`，整条 `chromeDrag="on"`，高 `T.px(36)`，左边一个放东西的槽，
  中间一段能拖的空白，三颗键贴最右边（最大化时右上角那一个像素就是关闭，Fitts 定律）。

**踩点（都在实现里，别顺手改掉）**：
- `native_event` 整个包在 try 里、出错回 None。Python 在 `nativeEvent` 里抛了，Qt 就按缺省答
  `WM_NCCALCSIZE`，系统边框当场冒回来。
- 调 Win32 用自己 `WinDLL` 出来的那一份函数（`_Win32`），**不改 `ctypes.windll.user32` 上的
  argtypes**——那是全进程共用的同一批函数对象，改了别的模块的调用会跟着变。
- HWND 一律当指针传（`wintypes.HWND` 是 `c_void_p`），样式值先换成有符号的 32 位再写回
  （`WS_POPUP` 那一位让它 ≥ 2^31，裸 int 传进去 ctypes 会溢出）。
- 最大化时 `WM_NCCALCSIZE` 把客户区与所在显示器的工作区取交集——不论 Qt 那边的
  `WM_GETMINMAXINFO` 夹没夹过，结果都对；任务栏设成自动隐藏时在它那一边留 2px，不然它弹不出来。
  **显示器按消息里提议的那个矩形找（`MonitorFromRect`），不按窗口找**：跨显示器挪一扇最大化的窗时，
  第一条 `WM_NCCALCSIZE` 到的时候窗口还在老那块屏上，按窗口找会拿老屏的工作区去夹，客户区塌成 8px 宽
  （复核在副屏上实测）；提议的矩形哪块屏都不沾（在屏幕外）就不夹。
- **夹不夹、怎么夹只在 `nccalc_rect` 一处算**（2026-10-04 卡顿与瘦身第五波）：答消息的 `_on_nccalcsize`
  只交事实（最大化没有、最小化没有、提议的矩形），找工作区那一下按需才调（要跨进程问一次任务栏，约 28 微秒；
  常态窗拖边缩放时每动一下都来一条 `WM_NCCALCSIZE`）。原先那边把「最大化且不是最小化」又写了一遍：
  离屏用例测的是这边这一份；原生用例驱动的倒是真窗口上那一份，可只逮得到「从不夹」「按窗口找屏」，
  丢掉「最大化」或「最小化」任一判时照样绿——现在各有一条探针钉着。
- **装窗框的窗底下不许有自带原生窗口的子控件**（`WA_NativeWindow`，或谁对它调过 `winId()`）：鼠标落在它上面时
  `WM_NCHITTEST` 发给的是它、不是顶层窗，窗边在那一块上就拖不动了；一个 `winId()` 还会把兄弟控件一起传染成原生的。
  现在一个都没有，用例钉着；那个查法（`native_descendants`）程序自己从来不调，2026-10-04 挪进 `tests/chrome_probe.py`。
- 没开桌面合成（Win7 的 Basic / 经典主题）时去掉 `WS_CAPTION`、吞掉 `WM_NCUAHDRAWCAPTION` /
  `WM_NCUAHDRAWFRAME`、`WM_NCACTIVATE` 以 lParam = -1 交给缺省处理——不然经典标题栏会画在客户区上面。
  合成开关一变（`WM_DWMCOMPOSITIONCHANGED`）重新补一遍。
- Win10 / Win7 不最大化时画一道 1px 的边（`chromeBorder="on"`，QSS 在 base.qss）；Win11 系统自己
  画圆角与细边（`window_corners.dwm_round_corners`，只请合成器切，**绝不退回遮罩**——遮罩会把
  缩放边切掉、把最大化弄坏）。边开着时给那一层留 1px 的内边距：QSS 的 border 不挤子控件，
  不留的话边被铺满的子控件盖住；并给那一层打 `WA_StyledBackground`——QWidget 的子类（PageWindow）
  不打这个属性，QSS 的 border 一笔都不画。
- **贴靠布局**（Win11 悬停最大化键弹出的那块）：最大化键命中成 `HTMAXBUTTON` 之后它就不再收到
  客户区的鼠标事件，悬停与按下由 `WM_NCMOUSEMOVE` / `WM_NCMOUSELEAVE` / `WM_NCLBUTTON*` 代劳
  （按下吞掉，免得 Windows 画它那颗经典按钮；抬起时切最大化）。只在 Win11 开（build >= 22000），
  Win+Z 不论开没开都能用。
- 标题栏那一条里凡是能点的东西都得是按钮、或者标 `chromeDrag="off"`，不然点它等于拖窗
  （标题栏区域收不到客户区鼠标事件：没有悬停、没有按下）。
- 窗口显示之后别再 `setWindowTitle` / `setWindowIcon`：没开合成时那会把经典标题栏重画一遍。

纯界面 + Win32 胶水：零业务、零配置、零落库，永不抛（出错写一行 stderr 就算了）。
"""

from __future__ import annotations

import math
import sys

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractScrollArea,
    QAbstractSlider,
    QAbstractSpinBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QTabBar,
    QWidget,
)

from bll.widgets.theme import T

# ── 命中码（winuser.h） ─────────────────────────────────────────────────────
HTCLIENT = 1
HTCAPTION = 2
HTMAXBUTTON = 9
HTLEFT = 10
HTRIGHT = 11
HTTOP = 12
HTTOPLEFT = 13
HTTOPRIGHT = 14
HTBOTTOM = 15
HTBOTTOMLEFT = 16
HTBOTTOMRIGHT = 17

#: 控件上写这个属性标明「这一块能不能拖窗」："on" = 标题栏，"off" = 客户区
DRAG_PROP = "chromeDrag"
#: 画 1px 窗边时打在那一层上的属性（QSS：`[chromeBorder="on"]`）
BORDER_PROP = "chromeBorder"

#: 三颗键的名字（objectName；`press_feedback.EXCLUDED` 按它排除波纹）
BUTTON_NAMES = {"min": "captionMin", "max": "captionMax", "close": "captionClose"}
#: 读屏名（也是这颗键的名字，没有悬停说明）
NAME_MIN = "最小化"
NAME_MAX = "最大化"
NAME_RESTORE = "还原"
NAME_CLOSE = "关闭"

#: 标题栏高（像素，字号 1.0 时的基准；实际走 `T.px`）
BAR_HEIGHT = 36
#: 一颗窗口键多宽（同 Windows 10/11 自己那三颗）
BUTTON_WIDTH = 46
#: 画在键上的那个图形多大（逻辑像素）
GLYPH = 10
#: 任务栏自动隐藏时，最大化的窗在它那一边让出几个像素（不然它弹不出来）
AUTOHIDE_RESERVE_PX = 2
#: 从这一版起 Windows 才有贴靠布局与「窗口圆角偏好」（Windows 11 21H2）
WIN11_BUILD = 22000

# ── Win32 常量 ───────────────────────────────────────────────────────────────
GWL_STYLE = -16
WS_CAPTION = 0x00C00000
WS_SYSMENU = 0x00080000
WS_THICKFRAME = 0x00040000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
#: 无边框窗要补回来的那几位（`WS_CAPTION` 另算：只在开着桌面合成时加）
FRAME_STYLE = WS_THICKFRAME | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX

WM_NCCALCSIZE = 0x0083
WM_NCHITTEST = 0x0084
WM_NCACTIVATE = 0x0086
WM_NCMOUSEMOVE = 0x00A0
WM_NCLBUTTONDOWN = 0x00A1
WM_NCLBUTTONUP = 0x00A2
WM_NCLBUTTONDBLCLK = 0x00A3
WM_NCUAHDRAWCAPTION = 0x00AE
WM_NCUAHDRAWFRAME = 0x00AF
WM_SYSCOMMAND = 0x0112
WM_NCMOUSELEAVE = 0x02A2
WM_DWMCOMPOSITIONCHANGED = 0x031E

SC_MINIMIZE = 0xF020
SC_MAXIMIZE = 0xF030
SC_CLOSE = 0xF060
SC_RESTORE = 0xF120
#: SC_MOVE | HTCAPTION：「从标题栏拖」那一种挪窗（按下之后交给系统的挪窗循环）
SC_DRAGMOVE = 0xF012

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020

SM_CXSIZEFRAME = 32
SM_CXPADDEDBORDER = 92
MONITOR_DEFAULTTONULL = 0
MONITOR_DEFAULTTONEAREST = 2
TME_LEAVE = 0x00000002
TME_NONCLIENT = 0x00000010
ABM_GETSTATE = 0x00000004
ABM_GETTASKBARPOS = 0x00000005
ABS_AUTOHIDE = 0x0000001
#: 任务栏在哪一边（shellapi.h 的 ABE_*）
ABE_LEFT, ABE_TOP, ABE_RIGHT, ABE_BOTTOM = 0, 1, 2, 3

#: 这些控件自己要鼠标：落在它们（或它们里面）的一律算客户区，不算标题栏
_INTERACTIVE = (QAbstractButton, QLineEdit, QAbstractSpinBox, QComboBox,
                QAbstractScrollArea, QAbstractSlider, QTabBar)

_LOGGED: set = set()


def _log_once(key: str, exc: BaseException) -> None:
    """同一处出错只写一行 stderr（nativeEvent 每秒几百条消息，不能每条都写）。"""
    if key in _LOGGED:
        return
    _LOGGED.add(key)
    try:
        if sys.stderr is not None:       # pythonw 下没有 stderr
            sys.stderr.write(f"window_chrome: {key}: {type(exc).__name__}: {exc}\n")
    except Exception:  # noqa: BLE001 - 写日志这一步绝不能再抛
        pass


def windows_build() -> int:
    """Windows 的内部版本号（22000 起是 Win11）；不是 Windows 回 0。"""
    try:
        if sys.platform != "win32":
            return 0
        return int(sys.getwindowsversion().build)
    except Exception:  # noqa: BLE001
        return 0


def is_win11() -> bool:
    return windows_build() >= WIN11_BUILD


def on_native_windows() -> bool:
    """此刻跑的是真正的 Windows 平台插件（离屏、minimal 之类一律 False：它们的 winId 是假句柄）。"""
    if sys.platform != "win32":
        return False
    try:
        return QGuiApplication.platformName() == "windows"
    except Exception:  # noqa: BLE001 - 还没有 QGuiApplication
        return False


# ═════════════════════════════════════════════════════════════════ 纯几何（离屏可测）

def hit_code(window: QWidget, pos, *, border: float, corner: float, maximized: bool,
             max_button: QWidget | None = None, snap_layouts: bool = False) -> int:
    """`window` 客户区里逻辑坐标 `pos` 该回哪个命中码。

    - 不最大化时：离四角 `corner` 以内、且贴着边 `border` 以内是斜向缩放；贴着边是横 / 竖缩放；
      最大化（或全屏）时没有边——贴着屏幕边缘那一圈要照常能点；
    - `snap_layouts` 开着、落在 `max_button` 上：`HTMAXBUTTON`（Win11 悬停出贴靠布局）；
    - 其余：`window.childAt(pos)` 往上找到 `window` 为止——按钮 / 输入框 / 下拉 / 滚动区 /
      `chromeDrag="off"` 是客户区，第一个 `chromeDrag="on"` 是标题栏，都没有就是客户区。
    """
    try:
        x, y = float(pos.x()), float(pos.y())
    except AttributeError:
        x, y = float(pos[0]), float(pos[1])
    w, h = float(window.width()), float(window.height())

    if not maximized and border > 0:
        c = max(float(corner), float(border))
        left, right = x < border, x >= w - border
        top, bottom = y < border, y >= h - border
        near_l, near_r = x < c, x >= w - c
        near_t, near_b = y < c, y >= h - c
        if (top and near_l) or (left and near_t):
            return HTTOPLEFT
        if (top and near_r) or (right and near_t):
            return HTTOPRIGHT
        if (bottom and near_l) or (left and near_b):
            return HTBOTTOMLEFT
        if (bottom and near_r) or (right and near_b):
            return HTBOTTOMRIGHT
        if left:
            return HTLEFT
        if right:
            return HTRIGHT
        if top:
            return HTTOP
        if bottom:
            return HTBOTTOM

    point = QPoint(int(math.floor(x)), int(math.floor(y)))
    if snap_layouts and max_button is not None and _over(window, max_button, point):
        return HTMAXBUTTON

    node = window.childAt(point)
    while node is not None and node is not window:
        if isinstance(node, _INTERACTIVE):
            return HTCLIENT
        flag = node.property(DRAG_PROP)
        if flag == "off":
            return HTCLIENT
        if flag == "on":
            return HTCAPTION
        node = node.parentWidget()
    return HTCLIENT


def _over(window: QWidget, widget: QWidget, point: QPoint) -> bool:
    """`point`（`window` 坐标）落没落在 `widget` 上。藏着的、置灰的不算。"""
    try:
        if widget.isHidden() or not widget.isEnabled():
            return False
        origin = widget.mapTo(window, QPoint(0, 0))
        return (origin.x() <= point.x() < origin.x() + widget.width()
                and origin.y() <= point.y() < origin.y() + widget.height())
    except RuntimeError:            # 底下的 C++ 对象已经没了
        return False


def maximized_client_rect(proposed, work, *, autohide_edges=(), reserve: int = AUTOHIDE_RESERVE_PX):
    """最大化时的客户区（物理像素的 (左, 上, 右, 下)）：与工作区取交集，自动隐藏的任务栏那一边再让 `reserve`。

    交集而不是直接换成工作区：Qt 那边的 `WM_GETMINMAXINFO` 夹没夹过，两种情形都对。
    """
    left = max(int(proposed[0]), int(work[0]))
    top = max(int(proposed[1]), int(work[1]))
    right = min(int(proposed[2]), int(work[2]))
    bottom = min(int(proposed[3]), int(work[3]))
    for edge in autohide_edges or ():
        if edge == ABE_LEFT:
            left += reserve
        elif edge == ABE_TOP:
            top += reserve
        elif edge == ABE_RIGHT:
            right -= reserve
        elif edge == ABE_BOTTOM:
            bottom -= reserve
    right = max(right, left)
    bottom = max(bottom, top)
    return left, top, right, bottom


def nccalc_rect(proposed, *, maximized: bool, minimized: bool, work=None, autohide_edges=(),
                lookup=None):
    """`WM_NCCALCSIZE` 里客户区该是什么：只有最大化（且不是最小化）时才夹进工作区，其余原样
    （原样 = 整扇窗都是客户区，系统边框就没了）。

    **这一笔账只在这里算**（2026-10-04 卡顿与瘦身第五波）：原先真正答消息的
    `FramelessChrome._on_nccalcsize` 自己把「最大化且不是最小化」那道判断又写了一遍——离屏用例测的是
    这里这一份；原生用例驱动的是那一份，从不夹、按窗口找屏都逮得到，丢掉其中「最大化」或「最小化」
    任一判时却照样绿。现在那边只把事实（最大化没有、最小化没有、提议的矩形）交过来，判断与夹取都在这里。

    `lookup`：现找工作区的函数，回 `(工作区, 自动隐藏的任务栏在哪几边)`。**只在要夹的时候才调**
    ——它要跨进程问一次任务栏（复核实测约 28 微秒一次），而不最大化的窗在拖边缩放时每动一下都来一条
    `WM_NCCALCSIZE`。给了 `lookup` 就不看 `work` / `autohide_edges` 这两个参数。
    """
    if not maximized or minimized:
        return tuple(int(v) for v in proposed)
    if lookup is not None:
        work, autohide_edges = lookup()
    if work is None:
        return tuple(int(v) for v in proposed)
    return maximized_client_rect(proposed, work, autohide_edges=autohide_edges)


def wants_border(*, native: bool, composited: bool, build: int, maximized: bool) -> bool:
    """要不要自己画那道 1px 的窗边：只在真 Windows、不最大化、且系统不替我们画的时候
    （没开合成，或 Win11 之前——合成开着的 Win10 对扩进客户区的窗不画边）。"""
    if not native or maximized:
        return False
    if not composited:
        return True
    return build < WIN11_BUILD


# ═════════════════════════════════════════════════════════════════ 三颗窗口键

def _token(name: str) -> QColor:
    try:
        return QColor(T.token(name))
    except (KeyError, AttributeError):
        return QColor("#8b94a6")


class CaptionButton(QAbstractButton):
    """标题栏右上角的一颗窗口键（kind = "min" / "max" / "close"）。

    画法：常态是次要文字色的细线图形、底透明；悬停换一块 `bg.captionHover`，按下 `bg.captionPress`；
    关闭键悬停 / 按下是危险红底配白叉（同 Windows）。颜色画的时候现取，换主题不用重建。
    没有焦点（Tab 走不到它，同 Windows 自己那三颗）、箭头光标（不是手型：原生的样子）。
    """

    def __init__(self, kind: str, parent: QWidget | None = None, *, height: int = 0) -> None:
        super().__init__(parent)
        if kind not in BUTTON_NAMES:
            kind = "close"
        self._kind = kind
        self._maximized = False
        self._nc_hover = False
        self._nc_down = False
        self.setObjectName(BUTTON_NAMES[kind])
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self._size = QSize(T.px(BUTTON_WIDTH), int(height or T.px(BAR_HEIGHT)))
        self.setFixedSize(self._size)
        self._sync_name()

    # ── 状态 ──
    def kind(self) -> str:
        return self._kind

    def is_maximized(self) -> bool:
        return self._maximized

    def set_maximized(self, on: bool) -> None:
        """窗口最大化了没有：最大化键换成「还原」的图形与读屏名。别的两颗不受影响。"""
        on = bool(on)
        if on == self._maximized:
            return
        self._maximized = on
        self._sync_name()
        self.update()

    def set_nc_state(self, hover: bool | None = None, down: bool | None = None) -> None:
        """贴靠布局那条路上替它记悬停 / 按下（那时它收不到客户区的鼠标事件）。"""
        changed = False
        if hover is not None and bool(hover) != self._nc_hover:
            self._nc_hover = bool(hover)
            changed = True
        if down is not None and bool(down) != self._nc_down:
            self._nc_down = bool(down)
            changed = True
        if changed:
            self.update()

    def nc_hover(self) -> bool:
        return self._nc_hover

    def nc_down(self) -> bool:
        return self._nc_down

    def _sync_name(self) -> None:
        if self._kind == "min":
            name = NAME_MIN
        elif self._kind == "max":
            name = NAME_RESTORE if self._maximized else NAME_MAX
        else:
            name = NAME_CLOSE
        self.setAccessibleName(name)

    # ── 尺寸 ──
    def sizeHint(self) -> QSize:  # noqa: N802 - Qt 的名字
        return QSize(self._size)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(self._size)

    # ── 悬停：进出都要重画（QAbstractButton 自己不管） ──
    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)

    # ── 画 ──
    def hovered(self) -> bool:
        return self._nc_hover or self.underMouse()

    def pressed_look(self) -> bool:
        return self._nc_down or self.isDown()

    def background_color(self) -> QColor | None:
        """此刻的底色（None = 透明）。"""
        if not self.isEnabled():
            return None
        down, hover = self.pressed_look(), self.hovered()
        if self._kind == "close":
            if down:
                return _token("state.errorBg").darker(115)
            if hover:
                return _token("state.errorBg")
            return None
        if down:
            return _token("bg.captionPress")
        if hover:
            return _token("bg.captionHover")
        return None

    def glyph_color(self) -> QColor:
        if not self.isEnabled():
            return _token("text.faint")
        if self._kind == "close" and (self.hovered() or self.pressed_look()):
            return _token("text.onBrand")
        if self.hovered() or self.pressed_look():
            return _token("text.primary")
        return _token("text.secondary")

    def glyph_box(self) -> tuple:
        """图形所在的方块（**设备像素**：(左, 上, 边长)），居中、对齐到像素格。"""
        dpr = self._dpr()
        side = max(6, int(round(T.px(GLYPH) * dpr)))
        width_px = self.width() * dpr
        height_px = self.height() * dpr
        return (int(round((width_px - side) / 2.0)), int(round((height_px - side) / 2.0)), side)

    def _dpr(self) -> float:
        try:
            return max(1.0, float(self.devicePixelRatioF()))
        except (AttributeError, RuntimeError):
            return 1.0

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            bg = self.background_color()
            if bg is not None:
                painter.fillRect(self.rect(), bg)
            self._paint_glyph(painter, self.glyph_color())
        finally:
            painter.end()

    def _paint_glyph(self, painter: QPainter, color: QColor) -> None:
        dpr = self._dpr()
        x0, y0, s = self.glyph_box()
        # 线宽按整数个设备像素（100%/150% 是 1，200% 是 2）：细线才清楚，不糊成两道灰
        pen_w = max(1, int(math.floor(dpr)))
        half = pen_w / 2.0
        pen = QPen(color)
        pen.setWidthF(float(pen_w))
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        painter.save()
        try:
            painter.scale(1.0 / dpr, 1.0 / dpr)     # 下面一律按设备像素画，线才落在像素格上
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if self._kind == "close":
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                painter.drawLine(QPointF(x0, y0), QPointF(x0 + s, y0 + s))
                painter.drawLine(QPointF(x0 + s, y0), QPointF(x0, y0 + s))
                return
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            if self._kind == "min":
                y = y0 + s // 2 + half
                painter.drawLine(QPointF(x0, y), QPointF(x0 + s, y))
                return
            if not self._maximized:
                painter.drawRect(QRectF(x0 + half, y0 + half, s - pen_w, s - pen_w))
                return
            # 还原：前面一个方块，后面那个只露出上边、右边与两截短头
            d = max(2, int(round(2 * dpr)))
            front = s - d
            painter.drawRect(QRectF(x0 + half, y0 + d + half, front - pen_w, front - pen_w))
            back = QPolygonF([
                QPointF(x0 + d + half, y0 + d),
                QPointF(x0 + d + half, y0 + half),
                QPointF(x0 + s - half, y0 + half),
                QPointF(x0 + s - half, y0 + front - half),
                QPointF(x0 + front, y0 + front - half),
            ])
            painter.drawPolyline(back)
        finally:
            painter.restore()


class CaptionButtons(QWidget):
    """最小化 / 最大化-还原 / 关闭并排，间距 0。只发信号，谁接谁决定怎么最小化、怎么关。"""

    minimize_requested = Signal()
    maximize_requested = Signal()
    close_requested = Signal()

    def __init__(self, parent: QWidget | None = None, *, height: int = 0) -> None:
        super().__init__(parent)
        self.setObjectName("captionButtons")
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        h = int(height or T.px(BAR_HEIGHT))
        self.min_button = CaptionButton("min", self, height=h)
        self.max_button = CaptionButton("max", self, height=h)
        self.close_button = CaptionButton("close", self, height=h)
        for btn in (self.min_button, self.max_button, self.close_button):
            row.addWidget(btn)
        self.min_button.clicked.connect(self._on_min)
        self.max_button.clicked.connect(self._on_max)
        self.close_button.clicked.connect(self._on_close)
        self.setFixedHeight(h)

    def buttons(self) -> tuple:
        return (self.min_button, self.max_button, self.close_button)

    def set_maximized(self, on: bool) -> None:
        self.max_button.set_maximized(on)

    def is_maximized(self) -> bool:
        return self.max_button.is_maximized()

    def _on_min(self, *_args) -> None:
        self.minimize_requested.emit()

    def _on_max(self, *_args) -> None:
        self.maximize_requested.emit()

    def _on_close(self, *_args) -> None:
        self.close_requested.emit()


class TitleBar(QFrame):
    """自绘标题栏那一条：左边放的东西、中间一段能拖的空白、右边最小化 / 最大化 / 关闭三颗键。

    整条 `chromeDrag="on"`（拖它挪窗、双击最大化，由 Windows 按 `HTCAPTION` 处理）；
    放进来的东西里能点的必须是按钮或标 `chromeDrag="off"`。
    `add_left(widget, stretch)`：往左边那一槽里放；给了 stretch 的那一件吃掉中间的空白
    （比如页签排：它自己的空白底也标 "on"，照样能拖）。
    """

    def __init__(self, parent: QWidget | None = None, *, height: int = 0) -> None:
        super().__init__(parent)
        self.setObjectName("titleBar")
        self.setProperty(DRAG_PROP, "on")
        h = int(height or T.px(BAR_HEIGHT))
        self.setFixedHeight(h)
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(0)
        self._left = QHBoxLayout()
        self._left.setContentsMargins(0, 0, 0, 0)
        self._left.setSpacing(0)
        self._row.addLayout(self._left)
        self._row.addStretch(1)             # 下标 1：中间那段能拖的空白
        self.caption = CaptionButtons(self, height=h)
        self._row.addWidget(self.caption, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)

    def caption_buttons(self) -> CaptionButtons:
        return self.caption

    def left_layout(self) -> QHBoxLayout:
        return self._left

    def add_left(self, widget: QWidget, stretch: int = 0) -> None:
        self._left.addWidget(widget, int(stretch))
        if stretch:
            # 左边那一件要吃掉空白：外层的左槽拿走伸缩，中间那段空白让出来
            self._row.setStretch(0, 1)
            self._row.setStretch(1, 0)


# ═════════════════════════════════════════════════════════════════ Win32 胶水

class _Win32:
    """这个模块自己的一份 Win32 函数（argtypes 设在自己 `WinDLL` 出来的对象上，不碰全局那份）。"""

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self.ctypes = ctypes
        self.wt = wintypes
        user32 = ctypes.WinDLL("user32")
        LRESULT = ctypes.c_ssize_t  # noqa: N806 - Win32 的名字

        def fn(lib, name, restype, argtypes):
            f = getattr(lib, name)
            f.restype = restype
            f.argtypes = argtypes
            return f

        def opt(lib, name, restype, argtypes):
            try:
                return fn(lib, name, restype, argtypes)
            except AttributeError:          # Win7 上没有的那几个（*ForDpi）
                return None

        HWND = wintypes.HWND  # noqa: N806
        self.GetWindowLongW = fn(user32, "GetWindowLongW", ctypes.c_long, [HWND, ctypes.c_int])
        self.SetWindowLongW = fn(user32, "SetWindowLongW", ctypes.c_long, [HWND, ctypes.c_int, ctypes.c_long])
        self.SetWindowPos = fn(user32, "SetWindowPos", wintypes.BOOL,
                               [HWND, HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT])
        self.SendMessageW = fn(user32, "SendMessageW", LRESULT, [HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM])
        self.PostMessageW = fn(user32, "PostMessageW", wintypes.BOOL,
                               [HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM])
        self.DefWindowProcW = fn(user32, "DefWindowProcW", LRESULT,
                                 [HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM])
        self.ScreenToClient = fn(user32, "ScreenToClient", wintypes.BOOL, [HWND, ctypes.POINTER(wintypes.POINT)])
        self.IsZoomed = fn(user32, "IsZoomed", wintypes.BOOL, [HWND])
        self.IsIconic = fn(user32, "IsIconic", wintypes.BOOL, [HWND])
        self.ReleaseCapture = fn(user32, "ReleaseCapture", wintypes.BOOL, [])
        self.GetSystemMetrics = fn(user32, "GetSystemMetrics", ctypes.c_int, [ctypes.c_int])
        self.GetSystemMetricsForDpi = opt(user32, "GetSystemMetricsForDpi", ctypes.c_int, [ctypes.c_int, wintypes.UINT])
        self.GetDpiForWindow = opt(user32, "GetDpiForWindow", wintypes.UINT, [HWND])
        self.MonitorFromWindow = fn(user32, "MonitorFromWindow", ctypes.c_void_p, [HWND, wintypes.DWORD])
        self.MonitorFromRect = fn(user32, "MonitorFromRect", ctypes.c_void_p,
                                  [ctypes.POINTER(wintypes.RECT), wintypes.DWORD])

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

        class TRACKMOUSEEVENT(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                        ("hwndTrack", HWND), ("dwHoverTime", wintypes.DWORD)]

        class APPBARDATA(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", HWND), ("uCallbackMessage", wintypes.UINT),
                        ("uEdge", wintypes.UINT), ("rc", wintypes.RECT), ("lParam", wintypes.LPARAM)]

        class MARGINS(ctypes.Structure):
            _fields_ = [("cxLeftWidth", ctypes.c_int), ("cxRightWidth", ctypes.c_int),
                        ("cyTopHeight", ctypes.c_int), ("cyBottomHeight", ctypes.c_int)]

        self.MONITORINFO, self.TRACKMOUSEEVENT, self.APPBARDATA, self.MARGINS = (
            MONITORINFO, TRACKMOUSEEVENT, APPBARDATA, MARGINS)
        self.MSG = wintypes.MSG
        self.RECT = wintypes.RECT
        self.GetMonitorInfoW = fn(user32, "GetMonitorInfoW", wintypes.BOOL,
                                  [ctypes.c_void_p, ctypes.POINTER(MONITORINFO)])
        self.TrackMouseEvent = fn(user32, "TrackMouseEvent", wintypes.BOOL, [ctypes.POINTER(TRACKMOUSEEVENT)])
        try:
            shell32 = ctypes.WinDLL("shell32")
            self.SHAppBarMessage = fn(shell32, "SHAppBarMessage", ctypes.c_size_t,
                                      [wintypes.DWORD, ctypes.POINTER(APPBARDATA)])
        except (OSError, AttributeError):
            self.SHAppBarMessage = None
        try:
            dwm = ctypes.WinDLL("dwmapi")
            self.DwmIsCompositionEnabled = fn(dwm, "DwmIsCompositionEnabled", ctypes.c_long,
                                              [ctypes.POINTER(wintypes.BOOL)])
            self.DwmExtendFrameIntoClientArea = fn(dwm, "DwmExtendFrameIntoClientArea", ctypes.c_long,
                                                   [HWND, ctypes.POINTER(MARGINS)])
        except (OSError, AttributeError):
            self.DwmIsCompositionEnabled = None
            self.DwmExtendFrameIntoClientArea = None

    # ── 小工具 ──
    def get_style(self, hwnd: int) -> int:
        return int(self.GetWindowLongW(hwnd, GWL_STYLE)) & 0xFFFFFFFF

    def set_style(self, hwnd: int, style: int) -> None:
        style &= 0xFFFFFFFF
        signed = style - (1 << 32) if style >= (1 << 31) else style
        self.SetWindowLongW(hwnd, GWL_STYLE, signed)

    def frame_changed(self, hwnd: int) -> None:
        self.SetWindowPos(hwnd, None, 0, 0, 0, 0,
                          SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)

    def composition_enabled(self) -> bool:
        if self.DwmIsCompositionEnabled is None:
            return False
        flag = self.wt.BOOL(0)
        try:
            if self.DwmIsCompositionEnabled(self.ctypes.byref(flag)) != 0:
                return False
        except OSError:
            return False
        return bool(flag.value)

    def extend_frame(self, hwnd: int, px: int) -> None:
        if self.DwmExtendFrameIntoClientArea is None:
            return
        m = self.MARGINS(px, px, px, px)
        self.DwmExtendFrameIntoClientArea(hwnd, self.ctypes.byref(m))   # 没开合成时回错，无害

    def frame_border(self, hwnd: int) -> int:
        """缩放边多宽（物理像素）：按这扇窗所在显示器的 DPI 取；Win7 没有 *ForDpi，退回系统 DPI 那一份。"""
        dpi = 0
        if self.GetDpiForWindow is not None:
            try:
                dpi = int(self.GetDpiForWindow(hwnd))
            except OSError:
                dpi = 0
        if dpi and self.GetSystemMetricsForDpi is not None:
            value = (int(self.GetSystemMetricsForDpi(SM_CXSIZEFRAME, dpi))
                     + int(self.GetSystemMetricsForDpi(SM_CXPADDEDBORDER, dpi)))
        else:
            value = int(self.GetSystemMetrics(SM_CXSIZEFRAME)) + int(self.GetSystemMetrics(SM_CXPADDEDBORDER))
        return max(1, value)

    def monitor_for(self, hwnd: int, rect=None):
        """找显示器：给了 `rect`（`WM_NCCALCSIZE` 里系统提议的那个矩形，`RECT`）就按它找、
        哪块屏都不沾回 None；没给按窗口自己找最近的那块。

        按提议的矩形找，不按窗口找：跨显示器挪一扇最大化的窗（Win+Shift+方向键、在另一块屏上从
        最小化还原成最大化）时，第一条 `WM_NCCALCSIZE` 到的时候窗口自己的矩形还在老那块屏上，
        `MonitorFromWindow` 答老那块，拿它的工作区去夹新位置的矩形，客户区当场塌成 8px 宽
        （2026-09-28 复核在副屏上实测到）。同 Chromium 的 `OnNCCalcSize`。
        """
        if rect is not None:
            return self.MonitorFromRect(self.ctypes.byref(rect), MONITOR_DEFAULTTONULL) or None
        return self.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST) or None

    def monitor_work(self, mon):
        """显示器 `mon` 的工作区 (左, 上, 右, 下)，与任务栏自动隐藏在哪几边。取不到回 (None, ())。"""
        if not mon:
            return None, ()
        info = self.MONITORINFO()
        info.cbSize = self.ctypes.sizeof(self.MONITORINFO)
        if not self.GetMonitorInfoW(mon, self.ctypes.byref(info)):
            return None, ()
        r = info.rcWork
        return (r.left, r.top, r.right, r.bottom), self._autohide_edges(mon)

    def work_area(self, hwnd: int, rect=None):
        """这扇窗（给了 `rect` 就是提议的那个矩形）所在显示器的工作区与自动隐藏的任务栏在哪几边。
        取不到、或 `rect` 哪块屏都不沾，回 (None, ())——那时不夹（窗在屏幕外，看不见）。"""
        return self.monitor_work(self.monitor_for(hwnd, rect))

    def _autohide_edges(self, mon) -> tuple:
        if self.SHAppBarMessage is None:
            return ()
        abd = self.APPBARDATA()
        abd.cbSize = self.ctypes.sizeof(self.APPBARDATA)
        state = int(self.SHAppBarMessage(ABM_GETSTATE, self.ctypes.byref(abd)))
        if not state & ABS_AUTOHIDE:
            return ()
        pos = self.APPBARDATA()
        pos.cbSize = self.ctypes.sizeof(self.APPBARDATA)
        if not self.SHAppBarMessage(ABM_GETTASKBARPOS, self.ctypes.byref(pos)):
            return ()
        bar_mon = self.MonitorFromRect(self.ctypes.byref(pos.rc), MONITOR_DEFAULTTONEAREST)
        if not bar_mon or int(bar_mon) != int(mon):
            return ()                       # 任务栏在别的显示器上
        return (int(pos.uEdge),)

    def track_nc_leave(self, hwnd: int) -> bool:
        tme = self.TRACKMOUSEEVENT()
        tme.cbSize = self.ctypes.sizeof(self.TRACKMOUSEEVENT)
        tme.dwFlags = TME_LEAVE | TME_NONCLIENT
        tme.hwndTrack = hwnd
        tme.dwHoverTime = 0
        return bool(self.TrackMouseEvent(self.ctypes.byref(tme)))


_API = None          # None = 还没试过；False = 试过、取不到


def _api():
    """取这个模块那份 Win32 函数；不是 Windows、或装不上，回 None。"""
    global _API
    if _API is None:
        if sys.platform != "win32":
            _API = False
        else:
            try:
                _API = _Win32()
            except Exception as exc:  # noqa: BLE001
                _log_once("win32", exc)
                _API = False
    return _API or None


# ═════════════════════════════════════════════════════════════════ 窗框

class FramelessChrome(QObject):
    """把 `window` 变成真无边框、保留 Windows 窗口行为的那层胶水。

    用法（顶层窗的 `__init__` 最前面）::

        self._chrome = FramelessChrome(self, title_bar.caption, border_widget=central)

        def nativeEvent(self, event_type, message):
            chrome = getattr(self, "_chrome", None)
            r = chrome.native_event(event_type, message) if chrome is not None else None
            return r if r else (False, 0)

    - 构造时给窗加 `FramelessWindowHint`（原生窗口还没建，这时加不会闪）；
    - 窗口的 `WinIdChange` 与 `Show` 上补样式（`apply_native`，幂等）；
    - `WindowStateChange` 上换最大化键的图形、开关 1px 窗边；
    - `caption` 的三个信号缺省接到 `minimize` / `toggle_maximize` / `close_like_titlebar`
      （`wire_caption=False` 时由调用方自己接）。
    - 关闭：真 Windows 上发 `SC_CLOSE`（与 Alt+F4 同一条路，Qt 收到的是「系统发起的」关闭）；
      离屏退回 `close()`，那一刻 `closing_from_titlebar()` 为真——窗口的关闭闸门拿它与
      `event.spontaneous()` 取或。
    """

    def __init__(self, window: QWidget, caption: CaptionButtons | None = None, *,
                 border_widget: QWidget | None = None, snap_layouts: bool | None = None,
                 wire_caption: bool = True) -> None:
        super().__init__(window)
        self._window = window
        self._caption = caption
        self._border_widget = border_widget if border_widget is not None else window
        self._snap = is_win11() if snap_layouts is None else bool(snap_layouts)
        self._native = False
        self._hwnd = 0
        self._composited = True
        self._dwm_done = None          # (hwnd, composited)：DWM 那几样对这一份句柄做过了
        self._tracking = False
        self._titlebar_close = False
        self._saved_margins = None
        try:
            window.setWindowFlags(window.windowFlags() | Qt.WindowType.FramelessWindowHint)
        except Exception as exc:  # noqa: BLE001
            _log_once("flags", exc)
        window.installEventFilter(self)
        if caption is not None and wire_caption:
            caption.minimize_requested.connect(self.minimize)
            caption.maximize_requested.connect(self.toggle_maximize)
            caption.close_requested.connect(self.close_like_titlebar)
        self.refresh_state()

    # ── 读状态 ──
    @property
    def window(self) -> QWidget:
        return self._window

    def caption(self) -> CaptionButtons | None:
        return self._caption

    def is_native(self) -> bool:
        """真 Windows 窗框接管了（离屏 / 非 Windows 恒 False）。"""
        return self._native

    def is_composited(self) -> bool:
        return self._composited

    def snap_layouts_enabled(self) -> bool:
        return self._snap

    def border_on(self) -> bool:
        try:
            return self._border_widget.property(BORDER_PROP) == "on"
        except RuntimeError:
            return False

    def closing_from_titlebar(self) -> bool:
        """离屏那条退路上：此刻这次 `close()` 是标题栏关闭键发起的。"""
        return self._titlebar_close

    def _max_button(self) -> CaptionButton | None:
        return self._caption.max_button if self._caption is not None else None

    def _maximized_now(self) -> bool:
        try:
            return bool(self._window.isMaximized() or self._window.isFullScreen())
        except RuntimeError:
            return False

    # ── 事件 ──
    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt 的名字
        # 这扇窗的 Python 那一半已经被垃圾回收清过了（PageWindow 与窗框互相攥着，回收那一刻 C++ 那一半
        # 还在发事件，这边的属性先没了——2026-09-28 复核实见）：什么都不做，也不当成出错记一笔
        window = getattr(self, "_window", None)
        if window is None:
            return False
        try:
            if obj is window:
                kind = event.type()
                if kind == QEvent.Type.WinIdChange or kind == QEvent.Type.Show:
                    self.apply_native()
                elif kind == QEvent.Type.WindowStateChange:
                    # Qt 换窗口状态时可能按它自己的旗标把样式重算一遍（进出全屏就会），补回来；
                    # 样式没变时 apply_native 只读一次样式，不动窗
                    if not (self._native and self.apply_native()):
                        self.refresh_state()
        except Exception as exc:  # noqa: BLE001 - 过滤器里抛了，那扇窗的每个事件都跟着坏
            _log_once("eventFilter", exc)
        return False

    def refresh_state(self) -> None:
        """跟着窗口状态走：最大化键的图形 / 读屏名，1px 窗边开不开。"""
        maximized = self._maximized_now()
        if self._caption is not None:
            try:
                self._caption.set_maximized(bool(self._window.isMaximized()))
            except RuntimeError:
                pass
        self._set_border(wants_border(native=self._native, composited=self._composited,
                                      build=windows_build(), maximized=maximized))

    def _set_border(self, on: bool) -> None:
        widget = self._border_widget
        try:
            if (widget.property(BORDER_PROP) == "on") == bool(on):
                return
            if on:
                # QWidget 的子类（PageWindow 就是）不打这个属性，QSS 的 border 一笔都不画——
                # 边上露出来的是底色（复核离屏实测：边那一列是 bg.work 不是 border.main）。
                # #shellRoot 本来就打着；#pageWindow 打不打底色都是 bg.work，所以打上无害
                widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
                m = widget.contentsMargins()
                self._saved_margins = (m.left(), m.top(), m.right(), m.bottom())
                widget.setContentsMargins(m.left() + 1, m.top() + 1, m.right() + 1, m.bottom() + 1)
                widget.setProperty(BORDER_PROP, "on")
            else:
                if self._saved_margins is not None:
                    widget.setContentsMargins(*self._saved_margins)
                    self._saved_margins = None
                widget.setProperty(BORDER_PROP, "off")
            style = widget.style()
            style.unpolish(widget)
            style.polish(widget)
            widget.update()
        except RuntimeError:
            pass

    # ── 原生那一层 ──
    def _current_hwnd(self) -> int:
        try:
            return int(self._window.internalWinId() or 0)
        except (RuntimeError, TypeError, ValueError):
            return 0

    def apply_native(self) -> bool:
        """把窗框样式补上（幂等）。只在真 Windows 平台上做事；做成了回 True。"""
        try:
            if not on_native_windows():
                return False
            hwnd = self._current_hwnd()
            api = _api()
            if not hwnd or api is None:
                return False
            composited = api.composition_enabled()
            # 先记下来再动样式：SetWindowPos(FRAMECHANGED) 当场就会发 WM_NCCALCSIZE 过来
            self._hwnd = hwnd
            self._composited = composited
            self._native = True
            style = api.get_style(hwnd)
            want = style | FRAME_STYLE
            want = (want | WS_CAPTION) if composited else (want & ~WS_CAPTION)
            # 全屏时 Qt 自己把样式换成整屏的弹出窗，那时补缩放边会把全屏弄坏；退出全屏那一下再补
            if want != style and not self._window.isFullScreen():
                api.set_style(hwnd, want)
                api.frame_changed(hwnd)
            if self._dwm_done != (hwnd, composited):
                self._dwm_done = (hwnd, composited)
                if composited:
                    api.extend_frame(hwnd, 1)       # 有了它才有系统画的阴影
                    if windows_build() >= WIN11_BUILD:
                        from ui.widgets.window_corners import dwm_round_corners

                        dwm_round_corners(self._window)
            self.refresh_state()
            return True
        except Exception as exc:  # noqa: BLE001
            _log_once("apply_native", exc)
            return False

    def native_event(self, event_type, message):
        """窗口 `nativeEvent` 转过来的消息。要替 Windows 答的回 `(True, 结果)`，其余回 None。"""
        if not self._native:
            return None
        try:
            api = _api()
            if api is None:
                return None
            msg = api.MSG.from_address(int(message))
            m = int(msg.message)
            if m == WM_NCHITTEST:
                if int(msg.hWnd or 0) != self._hwnd:
                    return None
                return self._on_hittest(api, msg)
            if m == WM_NCCALCSIZE:
                if int(msg.hWnd or 0) != self._hwnd:
                    return None
                return self._on_nccalcsize(api, msg)
            if self._snap and m in (WM_NCMOUSEMOVE, WM_NCMOUSELEAVE, WM_NCLBUTTONDOWN,
                                    WM_NCLBUTTONUP, WM_NCLBUTTONDBLCLK):
                return self._on_nc_mouse(api, msg)
            if not self._composited:
                if m == WM_NCACTIVATE:
                    # lParam = -1：照常切换激活状态，但不去画那条经典标题栏
                    return True, int(api.DefWindowProcW(msg.hWnd, m, msg.wParam, -1))
                if m in (WM_NCUAHDRAWCAPTION, WM_NCUAHDRAWFRAME):
                    return True, 0
            if m == WM_DWMCOMPOSITIONCHANGED:
                self.apply_native()
            return None
        except Exception as exc:  # noqa: BLE001 - 抛出去 Qt 就按缺省答 NCCALCSIZE，系统边框冒回来
            _log_once("native_event", exc)
            return None

    def _on_nccalcsize(self, api, msg):
        """只交事实、不做判断：最大化没有、最小化没有、提议的矩形；夹不夹、怎么夹归 `nccalc_rect`。"""
        if msg.lParam:
            hwnd = self._hwnd
            # wParam 为真时 lParam 指 NCCALCSIZE_PARAMS，它的第一个成员就是 rgrc[0]；为假时直接是 RECT
            rect = api.RECT.from_address(int(msg.lParam))
            proposed = (rect.left, rect.top, rect.right, rect.bottom)
            got = nccalc_rect(
                proposed, maximized=bool(api.IsZoomed(hwnd)), minimized=bool(api.IsIconic(hwnd)),
                # 显示器按提议的矩形找，不按窗口找（跨屏挪的第一条消息里窗口还在老那块屏上）；
                # 只在要夹的时候才去找（见 `nccalc_rect` 的 `lookup`）
                lookup=lambda: api.work_area(hwnd, rect))
            if got != proposed:
                rect.left, rect.top, rect.right, rect.bottom = got
        return True, 0

    def _on_hittest(self, api, msg):
        lp = int(msg.lParam)
        x = self._short(lp & 0xFFFF)
        y = self._short((lp >> 16) & 0xFFFF)
        pt = api.wt.POINT(x, y)
        api.ScreenToClient(self._hwnd, api.ctypes.byref(pt))
        window = self._window
        try:
            dpr = max(0.5, float(window.devicePixelRatioF()))
        except (AttributeError, RuntimeError):
            dpr = 1.0
        border = api.frame_border(self._hwnd) / dpr
        maximized = bool(api.IsZoomed(self._hwnd)) or window.isFullScreen()
        code = hit_code(window, QPointF(pt.x / dpr, pt.y / dpr), border=border, corner=border * 2,
                        maximized=maximized, max_button=self._max_button(), snap_layouts=self._snap)
        return True, code

    @staticmethod
    def _short(value: int) -> int:
        value &= 0xFFFF
        return value - 0x10000 if value >= 0x8000 else value

    def _on_nc_mouse(self, api, msg):
        btn = self._max_button()
        if btn is None:
            return None
        m = int(msg.message)
        hit = int(msg.wParam)
        if m == WM_NCMOUSEMOVE:
            if hit == HTMAXBUTTON:
                btn.set_nc_state(hover=True)
                if not self._tracking:
                    self._tracking = api.track_nc_leave(self._hwnd)
            else:
                btn.set_nc_state(hover=False, down=False)
            return None                     # 让缺省处理接着跑：贴靠布局是它弹的
        if m == WM_NCMOUSELEAVE:
            self._tracking = False
            btn.set_nc_state(hover=False, down=False)
            return None
        if hit != HTMAXBUTTON:
            return None
        if m in (WM_NCLBUTTONDOWN, WM_NCLBUTTONDBLCLK):
            btn.set_nc_state(hover=True, down=True)
            return True, 0                  # 吞掉：不让 Windows 按经典按钮那一套去跟踪、去画
        if m == WM_NCLBUTTONUP:
            was_down = btn.nc_down()
            btn.set_nc_state(hover=True, down=False)
            if was_down:
                # 用 Post：在消息处理里再同步 SendMessage 一次系统命令会重入 Qt 的窗口过程
                cmd = SC_RESTORE if api.IsZoomed(self._hwnd) else SC_MAXIMIZE
                api.PostMessageW(self._hwnd, WM_SYSCOMMAND, cmd, 0)
            return True, 0
        return None

    def _live_hwnd(self) -> int:
        """真 Windows 窗框接管着、句柄还是那一份时回句柄，否则 0（走 Qt 的退路）。"""
        if not self._native:
            return 0
        hwnd = self._current_hwnd()
        return hwnd if hwnd and hwnd == self._hwnd else 0

    # ── 命令：与 Windows 自己那三颗发的一样 ──
    def minimize(self) -> None:
        try:
            hwnd, api = self._live_hwnd(), _api()
            if hwnd and api is not None:
                api.SendMessageW(hwnd, WM_SYSCOMMAND, SC_MINIMIZE, 0)
                return
            self._window.showMinimized()
        except Exception as exc:  # noqa: BLE001
            _log_once("minimize", exc)

    def toggle_maximize(self) -> None:
        try:
            maximized = bool(self._window.isMaximized())
            hwnd, api = self._live_hwnd(), _api()
            if hwnd and api is not None:
                api.SendMessageW(hwnd, WM_SYSCOMMAND, SC_RESTORE if maximized else SC_MAXIMIZE, 0)
                return
            if maximized:
                self._window.showNormal()
            else:
                self._window.showMaximized()
        except Exception as exc:  # noqa: BLE001
            _log_once("toggle_maximize", exc)

    def close_like_titlebar(self) -> None:
        """标题栏的关闭键：真 Windows 上 **Post** 一条 SC_CLOSE（点击处理先收完尾，关闭以系统发起的身份到，
        与 Alt+F4 一模一样）；离屏退回 `close()`，那一刻 `closing_from_titlebar()` 为真。"""
        try:
            hwnd, api = self._live_hwnd(), _api()
            if hwnd and api is not None:
                api.PostMessageW(hwnd, WM_SYSCOMMAND, SC_CLOSE, 0)
                return
            self._titlebar_close = True
            try:
                self._window.close()
            finally:
                self._titlebar_close = False
        except Exception as exc:  # noqa: BLE001
            _log_once("close", exc)

    def start_move(self) -> bool:
        """从客户区里的一块（比如侧栏的标志）开始挪窗：交给系统的挪窗循环。成了回 True。"""
        try:
            hwnd, api = self._live_hwnd(), _api()
            if hwnd and api is not None:
                api.ReleaseCapture()
                api.SendMessageW(hwnd, WM_SYSCOMMAND, SC_DRAGMOVE, 0)
                return True
            handle = self._window.windowHandle()
            return bool(handle.startSystemMove()) if handle is not None else False
        except Exception as exc:  # noqa: BLE001
            _log_once("start_move", exc)
            return False
