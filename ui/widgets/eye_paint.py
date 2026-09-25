"""小眼睛的画法：眼球、贴边半胶囊、状态外圈、软阴影（2026-09-25，P7「小眼睛上桌面」）。

定位
- 纯 QPainter，不建控件。桌面上那只眼睛（EyeAssistant）、它的泡、以后侧栏「明言AI」那一项的
  图标都从这里取同一套画法——一只眼睛在两处各画一份，迟早画成两只不一样的眼睛。
- 线条图标不在这里：图标只有 ``ui/widgets/line_icons.py`` 一处（改版计划「统一接口约定」），
  这里不另起 ``line_icon``。四个泡要的 chat / format / check / workbench 那边都有。

配色（2026-09-25 用户拍板「把小眼睛换回本来的蓝配色，现在的橙色配色弃用了」）
- 眼睛回到 2026-08-28 建它时的样子：蓝底盘（当年的 brand.blue，现在叫 ``eye.body``）、
  浅眼白、深瞳孔（``git show 1d262cc:ui/widgets/eye_assistant.py``）。当年底盘整片换成状态色，
  现在底盘恒蓝、状态改成外面一圈。全应用其余地方仍只留一支得到紫（``accent.primary``）；
  ``eye.*`` 是写明的唯一例外，``tests/test_single_accent.py`` 按名单放行。
- 瞳孔两套主题都是深的（``eye.pupil``）。P3 那版拿 ``text.primary`` / ``bg.app`` 当眼白与
  瞳孔，浅色主题下两者对调——眼白成了深色、瞳孔成了白的。
- **状态外圈画在底盘外面、底下垫一道 ``bg.app``**：浅色主题的状态色是为白底调的
  （state.warn #8a6200、state.error #c2334f），直接压在蓝底盘上对比度只有 1.2:1，等于没画。
  垫一道 bg.app 之后外圈跟它比，``tests/test_theme_tokens.py`` 的 CONTRAST_PAIRS 锁着那几对。
- 颜色每次画的时候现取（调用方传当场的 ``tokens()``，或者不传由这里现取），**绝不缓存**：
  换主题时缓存下来的颜色不会跟着变（同 ``arrow_marks`` / ``line_icons`` 那条）。

软阴影
- 叠 ``SHADOW_STEPS`` 层逐层外扩的形状，每层同样淡；叠出来贴着形状那一圈约 ``SHADOW_PEAK``
  （24/255），往外线性降到 0。颜色取 ``shadow.base``（改版计划定的名字，没有 shadow.soft）。
- 贴边的半胶囊只在圆的那一侧有阴影：平的那一侧贴着屏幕边，不往外扩。

Win7（改版计划 P7「Win7 兜底」）
- 没开桌面合成（Win7 经典主题 / 关了 Aero）时，半透明窗口的透明像素会变成黑的：那时眼睛
  要退回 ``setMask`` 圆形、不画阴影。``composition_enabled()`` 判这件事，``circle_mask()`` 给遮罩。
  遮罩是圆的，所以那时眼睛也该按圆盘画（edge 传空串），别画贴边半胶囊。
- 只用 Qt5.15 与 Qt6 都有的 API；运行时不用 3.9+ 的语法（Python 3.8 + PySide2 走
  ``packaging/win7`` 垫片）。

铁律 5：这里画的是界面元素不是文字，一个图形字符都不许出现。
"""

from __future__ import annotations

import ctypes
import math
import sys
from typing import Callable

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRegion,
)

from bll.widgets.theme import T, tokens

#: 软阴影叠几层
SHADOW_STEPS = 8
#: 软阴影叠出来贴着形状那一圈的不透明度（0-255），往外线性降到 0
SHADOW_PEAK = 24

#: 状态 -> 外圈颜色 token。不在这里的状态（idle、认不得的）不画外圈
RING_TOKENS = {
    "thinking": "state.warn",
    "busy": "state.warn",
    "alert": "state.error",
    "speaking": "eye.speaking",
}
#: 在想 / 在忙画一段转着的 270 度弧，其余画整圈
RING_SPINNING = ("thinking", "busy")
#: 外圈宽、外圈与底盘之间那道缝（像素，随字号缩放前）
RING_WIDTH = 2
RING_GAP = 1
#: 弧占整圈多少
_ARC_DEGREES = 270

#: 贴边的两种写法；空串 = 圆盘
EDGES = ("", "left", "right")


# ---------------------------------------------------------------- 取色

def _color(tk: dict | None, key: str) -> QColor:
    """从这一次的 token 表取色；表里没有就现取当前主题；都没有给中性灰，绝不抛。"""
    value = (tk or {}).get(key) or tokens().get(key) or "#808080"
    return QColor(value)


# ---------------------------------------------------------------- 形状

def _tab_geometry(rect: QRectF) -> tuple:
    """半胶囊的几何量：(左, 上, 右, 下, 圆那一侧的半径)。半径不超过半高，也不超过宽。"""
    x0, y0, x1, y1 = rect.left(), rect.top(), rect.right(), rect.bottom()
    rad = max(0.0, min(rect.height() / 2.0, rect.width()))
    return x0, y0, x1, y1, rad


def _grown(rect, edge: str, grow: float) -> QRectF:
    """往外扩 grow；贴边的那一侧（平的那一侧）不扩。grow 可以是负数（往里收）。"""
    r, g = QRectF(rect), float(grow)
    if edge == "right":
        return r.adjusted(-g, -g, 0.0, g)
    if edge == "left":
        return r.adjusted(0.0, -g, g, g)
    return r.adjusted(-g, -g, g, g)


def eye_body_path(rect, edge: str = "", grow: float = 0.0) -> QPainterPath:
    """底盘的形状（封闭）。edge 为空是 rect 里的圆盘；"right" / "left" 是平的一侧贴着那条边、
    里侧是半圆的半胶囊（得到那只吉祥物标签的样子）。grow 往外扩，平的那一侧不扩。"""
    r = _grown(rect, edge, grow)
    path = QPainterPath()
    if edge not in ("left", "right"):
        path.addEllipse(r)
        return path
    x0, y0, x1, y1, rad = _tab_geometry(r)
    if edge == "right":
        path.moveTo(x1, y1)
        path.lineTo(x1, y0)                                     # 平的一侧（贴屏幕边）
        path.lineTo(x0 + rad, y0)
        path.arcTo(QRectF(x0, y0, rad * 2.0, r.height()), 90.0, 180.0)
    else:
        path.moveTo(x0, y0)
        path.lineTo(x0, y1)                                     # 平的一侧（贴屏幕边）
        path.lineTo(x1 - rad, y1)
        path.arcTo(QRectF(x1 - rad * 2.0, y0, rad * 2.0, r.height()), 270.0, 180.0)
    path.closeSubpath()
    return path


def _tab_outline(rect, edge: str, grow: float) -> tuple:
    """半胶囊**不含平的那一侧**的轮廓（描边与外圈用），外加平的那一侧的长度。

    平的一侧贴着屏幕边，那里描一道深边或亮一圈都是画在屏幕外面的东西，不画。
    轮廓接着平的一侧往下走（贴右边时从右上角往左走，贴左边时从左下角往右走），走完回到
    平侧另一个角——两种都是屏幕上逆时针，外圈的弧因此两边转向一致。
    """
    r = _grown(rect, edge, grow)
    x0, y0, x1, y1, rad = _tab_geometry(r)
    path = QPainterPath()
    if edge == "right":
        path.moveTo(x1, y0)
        path.lineTo(x0 + rad, y0)
        path.arcTo(QRectF(x0, y0, rad * 2.0, r.height()), 90.0, 180.0)
        path.lineTo(x1, y1)
    else:
        path.moveTo(x0, y1)
        path.lineTo(x1 - rad, y1)
        path.arcTo(QRectF(x1 - rad * 2.0, y0, rad * 2.0, r.height()), 270.0, 180.0)
        path.lineTo(x0, y0)
    return path, r.height()


# ---------------------------------------------------------------- 软阴影

def paint_soft_shadow(p: QPainter, path_for: Callable[[float], QPainterPath],
                      color: QColor | None = None, spread: int | None = None,
                      dy: float | None = None, *, peak: int = SHADOW_PEAK) -> None:
    """软阴影：``path_for(grow)`` 给出往外扩 grow 像素的形状，叠 SHADOW_STEPS 层。

    每层同样淡（peak / 层数），逐层外扩到 ``spread``，整体往下挪 ``dy``——叠出来贴着形状
    那一圈约 peak，往外线性降到 0，偏下（阴影往下落）。``color`` 不传 = 现取 ``shadow.base``；
    ``spread`` / ``dy`` 不传 = ``T.px(8)`` / ``T.px(2)``（眼睛窗口四周只留了 10 像素）。
    Win7 没开桌面合成时别调它（透明像素会变黑，见 ``composition_enabled``）。
    """
    base = QColor(color) if color is not None else _color(None, "shadow.base")
    spread_px = float(T.px(8) if spread is None else max(1, int(spread)))
    shift = float(T.px(2) if dy is None else dy)
    step = max(0.0, min(255.0, float(peak))) / SHADOW_STEPS / 255.0
    layer = QColor(base)
    layer.setAlphaF(min(1.0, step))
    p.save()
    try:
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(layer)
        for i in range(SHADOW_STEPS):
            grow = spread_px * (i + 1) / SHADOW_STEPS
            p.drawPath(path_for(grow).translated(0.0, shift))
    finally:
        p.restore()


# ---------------------------------------------------------------- 底盘与眼球

def paint_eye_body(p: QPainter, rect, edge: str = "", tk: dict | None = None, *,
                   shadow: bool = False) -> None:
    """底盘：edge 为空画 rect 里的圆盘，"right" / "left" 画贴着那条边的半胶囊。

    填 ``eye.body``，外面一道 1 像素、比底盘略深的边；半胶囊平的那一侧不描边（贴着屏幕边）。
    ``shadow=True`` 先在底下画一层软阴影（形状与底盘同源；Win7 没开合成时别开）。
    """
    edge = edge if edge in EDGES else ""
    if shadow:
        paint_soft_shadow(p, lambda g: eye_body_path(rect, edge, g), _color(tk, "shadow.base"))
    body = _color(tk, "eye.body")
    p.save()
    try:
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(body)
        p.drawPath(eye_body_path(rect, edge))
        pen = QPen(body.darker(125))
        pen.setWidthF(1.0)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if edge:
            outline, _flat = _tab_outline(rect, edge, -0.5)
            p.drawPath(outline)
        else:
            p.drawEllipse(_grown(rect, "", -0.5))
    finally:
        p.restore()


def paint_eye(p: QPainter, center, r: float, angle: float = 0.6, offset: float = 0.0,
              tk: dict | None = None, *, body: bool = True) -> None:
    """一只眼睛：半径 r 的蓝底盘（``body=False`` 时不画，给已经画过 ``paint_eye_body`` 的调用方）、
    眼白、深瞳孔、瞳孔上一点高光。

    ``angle`` 是看的方向（弧度，同 atan2），``offset`` 0..1 是看得多用力：眼白与瞳孔朝同一个
    方向偏，瞳孔偏得多，形成「整只眼在看」——取自 2026-08-28 那版 paintEvent 的算法（那版的
    系数是按直径写的，这里按半径换算，眼睛大小一分不差）。offset 再小也按 0.25 算，
    闲着的时候眼睛也是朝某个方向看着的。
    """
    c = QPointF(center)
    r = max(0.0, float(r))
    try:
        scale = max(0.25, min(1.0, float(offset)))
    except (TypeError, ValueError):
        scale = 0.25
    cos_a, sin_a = math.cos(float(angle)), math.sin(float(angle))
    sclera_r, pupil_r = r * 0.54, r * 0.24
    sclera_c = QPointF(c.x() + r * 0.18 * scale * cos_a, c.y() + r * 0.18 * scale * sin_a)
    pupil_c = QPointF(c.x() + r * 0.28 * scale * cos_a, c.y() + r * 0.28 * scale * sin_a)
    glint_r = r * 0.08
    glint_c = QPointF(pupil_c.x() - pupil_r * 0.38, pupil_c.y() - pupil_r * 0.38)

    p.save()
    try:
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        if body:
            p.setBrush(_color(tk, "eye.body"))
            p.drawEllipse(c, r, r)
        sclera = _color(tk, "eye.sclera")
        p.setBrush(sclera)
        p.drawEllipse(sclera_c, sclera_r, sclera_r)
        p.setBrush(_color(tk, "eye.pupil"))
        p.drawEllipse(pupil_c, pupil_r, pupil_r)
        p.setBrush(sclera)
        p.drawEllipse(glint_c, glint_r, glint_r)
    finally:
        p.restore()


# ---------------------------------------------------------------- 状态外圈

def _dashed(pen_width: float, perimeter: float, start: float) -> QPen:
    """一段占整圈 270 度的虚线笔：花样的一个周期 = 整圈长，亮 3/4、暗 1/4，从 start 起。
    Qt 的虚线花样与偏移都以笔宽为单位，所以全部除以笔宽。"""
    pen = QPen()
    pen.setWidthF(pen_width)
    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    unit = max(0.01, pen_width)
    on = perimeter * _ARC_DEGREES / 360.0 / unit
    off = max(0.01, perimeter / unit - on)
    pen.setDashPattern([on, off])
    pen.setDashOffset((start % perimeter) / unit if perimeter > 0 else 0.0)
    return pen


def paint_state_ring(p: QPainter, rect, edge: str, state: str, spin: float = 0.0,
                     tk: dict | None = None) -> None:
    """状态外圈，画在底盘**外面**（rect 是底盘那个矩形，与 ``paint_eye_body`` 同一个）。

    在想 / 在忙：``state.warn`` 黄的 270 度弧，按 ``spin``（度）转；出错：``state.error`` 整圈；
    说话：``eye.speaking`` 整圈；闲着与认不得的状态：什么都不画。宽 ``T.px(2)``，与底盘隔
    ``T.px(1)``，底下垫一道 ``bg.app``（跟它比对比度，见文件头）——外圈连同那道垫底一共占
    底盘外面 ``T.px(1) * 2 + T.px(2)`` 像素，调用方四周要留出这么多。贴边的半胶囊只沿圆的
    那一侧与上下两条边画，平的那一侧（贴屏幕边）不画；转的弧转到那一侧就隐进屏幕边。
    """
    key = RING_TOKENS.get(state)
    if key is None:
        return
    edge = edge if edge in EDGES else ""
    width = float(T.px(RING_WIDTH))
    gap = float(T.px(RING_GAP))
    mid = gap + width / 2.0                     # 外圈中线离底盘多远
    halo_w = width + gap * 2.0
    spinning = state in RING_SPINNING
    layers = ((_color(tk, "bg.app"), halo_w), (_color(tk, key), width))

    p.save()
    try:
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if not edge:
            ring = _grown(rect, "", mid)
            for colour, w in layers:
                pen = QPen(colour)
                pen.setWidthF(w)
                pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                p.setPen(pen)
                if spinning:
                    # Qt 的角度逆时针为正；起点取 -spin，spin 越大弧越往顺时针转
                    p.drawArc(ring, int(round(-float(spin) * 16)), _ARC_DEGREES * 16)
                else:
                    p.drawEllipse(ring)
            return
        outline, flat = _tab_outline(rect, edge, mid)
        perimeter = outline.length() + flat
        for colour, w in layers:
            if spinning:
                # 整圈 = 轮廓 + 平的一侧。轮廓从平侧的一个角出发，所以花样起点先让过平的一侧
                pen = _dashed(w, perimeter, flat + perimeter * (float(spin) % 360.0) / 360.0)
                pen.setColor(colour)
            else:
                pen = QPen(colour)
                pen.setWidthF(w)
                pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            p.setPen(pen)
            p.drawPath(outline)
    finally:
        p.restore()


# ---------------------------------------------------------------- 图标

def _ratio() -> float:
    app = QGuiApplication.instance()
    try:
        return max(1.0, float(app.devicePixelRatio())) if app is not None else 1.0
    except AttributeError:
        return 1.0


def eye_icon(size: int) -> QIcon:
    """一枚眼睛图标（整只眼，含蓝底盘），给侧栏「明言AI」那一项这类地方用。

    颜色在这一刻取定、烙进位图：换主题之后要重新调一次（同 ``line_icons.bind_icon`` 那条）。
    """
    side = max(8, int(size))
    ratio = _ratio()
    pm = QPixmap(int(round(side * ratio)), int(round(side * ratio)))
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    try:
        paint_eye(painter, QPointF(side / 2.0, side / 2.0), side / 2.0 - 0.5, 0.6, 0.0)
    finally:
        painter.end()
    return QIcon(pm)


# ---------------------------------------------------------------- Win7 兜底

def _on_windows() -> bool:
    return sys.platform == "win32"


def composition_enabled() -> bool:
    """桌面合成开着吗（Aero / DWM）。关着时半透明窗口的四角会变黑，眼睛要退回圆形遮罩。

    只在调用明确成功（HRESULT 为 0）且回报「没开」时才答 False；不是 Windows、dwmapi 取不到、
    调用失败，一律答 True——Win8 起合成恒开，拿不准时按常态走，别把好机器上的眼睛切成方块。
    不缓存：Win7 上换主题会把合成开开关关。
    """
    if not _on_windows():
        return True
    try:
        flag = ctypes.c_int(1)
        hr = ctypes.windll.dwmapi.DwmIsCompositionEnabled(ctypes.byref(flag))
        if int(hr or 0) != 0:
            return True
        return bool(flag.value)
    except Exception:  # noqa: BLE001 - 取不到 dwmapi 就按常态走，绝不能让眼睛起不来
        return True


def circle_mask(size) -> QRegion:
    """没开桌面合成时给眼睛窗口的圆形遮罩：size 是边长（从 0,0 起的正方形里的内切圆），
    也可以直接给一个 QRect（圆盘所在的那个矩形）。

    逐行按「格子中心在不在圆里」拼出来，不用 ``QRegion(rect, Ellipse)``：后者实测上下不对称
    （64 边长时第 0 行整行是空的、包围盒成了 64x63），圆盘顶上那一行会被切掉。
    """
    if isinstance(size, QRect):
        box = QRect(size)
    else:
        side = max(1, int(size))
        box = QRect(0, 0, side, side)
    half_w, half_h = box.width() / 2.0, box.height() / 2.0
    region = QRegion()
    if half_w <= 0 or half_h <= 0:
        return region
    for row in range(box.height()):
        dy = (row + 0.5 - half_h) / half_h
        room = 1.0 - dy * dy
        if room <= 0:
            continue
        span = half_w * math.sqrt(room)
        left, right = int(round(half_w - span)), int(round(half_w + span))
        if right > left:
            region = region.united(QRect(box.x() + left, box.y() + row, right - left, 1))
    return region
