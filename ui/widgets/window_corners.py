"""窗口圆角那几件（2026-09-25 立；2026-09-26 补 `round_corners` / `square_corners`）。

四件东西（第四件 `dwm_round_corners` 是 2026-09-28 加的，见下）：

- `rounded_mask(rect, radius) -> QRegion`：圆角矩形遮罩。没开桌面合成时（Win7 经典主题 / 关了 Aero）
  切给无边框的窗——那时透明的角会变黑，只好切掉。它原先住在 `eye_assistant.py`，说话气泡与四个泡
  共用；2026-09-25 用户拍板「眼睛气泡不要切到一个页面就自己开始说话，最好一句话都不说，只当一个
  桌面助手的作用」，说话气泡整个删了，遮罩就从眼睛模块里搬出来单住——它本来就不是眼睛的事。
  2026-09-27（S6）起四个泡改成圆钮，用的是 `eye_paint.circle_mask` 的并集，不再从这里取；
  现在取它的是 `round_corners` 的退路（眼睛小窗、Ctrl+K）。
- `round_corners(widget, radius) -> "dwm" | "mask" | "none"`：给一扇**无边框的顶层窗**切圆角。
  Win11（build >= 22000）先请桌面合成器来切（`DwmSetWindowAttribute` 的
  `DWMWA_WINDOW_CORNER_PREFERENCE = DWMWCP_ROUND`）：由系统画、边是抗锯齿的、半径由系统定
  （约 8px、随 DPI 缩放，QSS 里 10px 的 border-radius 与它只差一两个像素）。老 Windows、非 Windows、
  离屏平台（`winId` 不是真句柄，DWM 回 E_HANDLE）、任何异常，一律退回 `setMask(rounded_mask(...))`
  ——**遮罩的边不抗锯齿**，会有一圈锯齿，接受。遮罩是按此刻的大小切的，窗一变大它不跟着变，
  所以调用方要在 `showEvent` 与 `resizeEvent` 里各切一次。
- `square_corners(widget) -> "dwm" | "mask" | "none"`：还原直角。Win11 上告诉合成器
  `DWMWCP_DONOTROUND`（回 0 才算成，记作 "dwm"），无论成没成都把遮罩清掉（记作 "mask"）。

**为什么是切、不是画（2026-09-26 用户拍板，D5 的延伸）**：眼睛头上的小窗与 Ctrl+K 快速跳转这两扇窗
被明确拒绝了半透明（`WA_TranslucentBackground`）——Win7 上分层窗口每重画一次都要推一整张位图，
半屏那么大一扇里还在流式出字，代价付不起；而且没开合成时透明的四角是黑的。所以圆角只能靠
「合成器切」或「遮罩切」，遮罩是退路，边不抗锯齿是它的代价。
**`round_corners` / `square_corners` 只给那种「真·无边框」的小顶层窗用**（眼睛小窗、Ctrl+K）
——对话框仍带系统边框，Win11 自己就是圆角的，切遮罩反而会把系统边框切坏。

**2026-09-28 起主窗口与双开窗口也是无边框的了**（第三轮第 2 条，`ui/widgets/window_chrome.py`），
但它们走的是「hybrid」：Windows 那边照样留着缩放边与标题栏样式。**这两扇窗绝不许 `round_corners`**
——它退回遮罩时会把缩放边切掉、把最大化弄坏。它们只用第四件：
- `dwm_round_corners(widget) -> "dwm" | "none"`：只请 Win11 的合成器切圆角，切不动就算了，
  **从不 `setMask`**。Win11 对这种窗本来就会画圆角，这一下只是明说一声（保险）；Win10 / Win7 上
  它什么都不做，那边的 1px 窗边由 `window_chrome` 画。

**永不抛**：这几个函数跑在 `showEvent` / `resizeEvent` / 原生窗口建出来那一刻，抛了那扇窗就开不出来。
HWND 用 `c_void_p` 传（不是裸 int）：64 位上裸 int 会被 ctypes 按 32 位 C int 截掉高位。
纯几何 + 一次系统调用，零业务、零配置。
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QRect, QRectF
from PySide6.QtGui import QPainterPath, QPolygon, QRegion

#: dwmapi.h 里的三个数（Windows 11 SDK）：属性号，与「别切」「切成圆角」两个取值
_DWMWA_WINDOW_CORNER_PREFERENCE = 33
_DWMWCP_DONOTROUND = 1
_DWMWCP_ROUND = 2
#: 从这一版起 Windows 才认「窗口圆角偏好」（Windows 11 21H2）；更早的版本 DWM 直接回错
_WIN11_BUILD = 22000


def rounded_mask(rect: QRect, radius: float) -> QRegion:
    """圆角矩形遮罩（没开桌面合成时给泡用：透明的角会变黑，只好切掉）。"""
    path = QPainterPath()
    path.addRoundedRect(QRectF(rect), float(radius), float(radius))
    return QRegion(path.toFillPolygon().toPolygon())


def shaped_mask(body: QRect, radius: float, polygon=None) -> QRegion:
    """圆角本体 ∪ 一块多边形（2026-10-12 新手引导的气泡：本体之外伸出一枚指着锚点的三角）。

    `polygon` 收 QPolygon 或 QPolygonF（后者按整数取整），空的 / 不给就只是 `rounded_mask`。
    同那一族：是切，不是画——这扇窗不半透明（Win7 没合成器），伸出去的三角只能靠遮罩露出来。
    """
    region = rounded_mask(QRect(body), float(radius))
    if polygon is None:
        return region
    poly = polygon.toPolygon() if hasattr(polygon, "toPolygon") else QPolygon(polygon)
    if poly.isEmpty():
        return region
    return region.united(QRegion(poly))


def _dwm_corners(widget, preference: int) -> bool:
    """请 Win11 的合成器按 `preference` 处理这扇窗的角。

    成了 True；不是 Windows、不到 Win11、句柄不是真的（离屏）、调用回非 0、任何异常一律 False，
    由调用方退回遮罩。
    """
    try:
        if sys.platform != "win32" or sys.getwindowsversion().build < _WIN11_BUILD:
            return False
        import ctypes

        hwnd = int(widget.winId())
        if not hwnd:
            return False
        pref = ctypes.c_int(int(preference))
        hr = ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), _DWMWA_WINDOW_CORNER_PREFERENCE,
            ctypes.byref(pref), ctypes.sizeof(pref))
        return int(hr or 0) == 0
    except Exception:  # noqa: BLE001 - 取不到 dwmapi / 句柄坏了都只是「退回遮罩」，绝不能把窗带崩
        return False


def round_corners(widget, radius: int) -> str:
    """给一扇无边框顶层窗切圆角。回 "dwm"（Win11 合成器切的）/ "mask"（遮罩切的）/ "none"（切不动）。"""
    try:
        if widget is None:
            return "none"
        if _dwm_corners(widget, _DWMWCP_ROUND):
            # 合成器接手了：之前退回遮罩留下的那一份要摘掉，不然两道锯齿边叠在系统的圆角上
            widget.clearMask()
            return "dwm"
        widget.setMask(rounded_mask(widget.rect(), max(0.0, float(radius))))
        return "mask"
    except Exception:  # noqa: BLE001 - 窗已经拆了（RuntimeError）之类：不抛，说切不动
        return "none"


def dwm_round_corners(widget) -> str:
    """只请 Win11 的合成器把这扇窗切成圆角。回 "dwm"（成了）/ "none"（不是 Win11、离屏、失败）。

    **从不退回遮罩**：给主窗口与双开窗口用（它们留着系统的缩放边，遮罩会把边切掉、把最大化弄坏）。
    """
    try:
        if widget is None:
            return "none"
        return "dwm" if _dwm_corners(widget, _DWMWCP_ROUND) else "none"
    except Exception:  # noqa: BLE001 - 窗已经拆了之类：不抛
        return "none"


def square_corners(widget) -> str:
    """还原直角。回 "dwm"（Win11 合成器改回不切）/ "mask"（只清了遮罩）/ "none"（连遮罩都清不了）。"""
    try:
        if widget is None:
            return "none"
        how = "dwm" if _dwm_corners(widget, _DWMWCP_DONOTROUND) else "mask"
        widget.clearMask()
        return how
    except Exception:  # noqa: BLE001
        return "none"
