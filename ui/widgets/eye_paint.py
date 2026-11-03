"""小眼睛的画法：眼球、贴边半胶囊、状态外圈、软阴影（2026-09-25，P7「小眼睛上桌面」）。

定位
- 纯 QPainter，不建控件。桌面上那只眼睛（EyeAssistant）、它的泡都从这里取同一套画法——
  一只眼睛在两处各画一份，迟早画成两只不一样的眼睛。原先还有一个烙成位图的 ``eye_icon``
  （打算给侧栏「明言AI」那一项用），侧栏一直用的是 ``line_icons`` 的线条眼睛，它只剩用例在调，
  2026-10-04 卡顿与瘦身第五波删了；真要一枚整只眼的图标，照 ``paint_eye`` 现画，别再烙位图。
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

表情（2026-11-02 用户：「给小眼睛加几个表情，比如眨眼、笑、惊讶（眼睛旁边出现红色感叹号）等等，
想办法多加几个，然后把眨眼做成循环播放」）
- 表情只有 ``EXPRESSIONS`` 里登记的几种，画法按名字分支，全在 ``paint_eye`` 里：
  眼皮（``blink`` 0..1 从上往下盖住眼白，盖满画一道闭着的线）、笑（眼白收成一弯朝上的月牙、不画瞳孔）、
  惊讶（眼白放大、瞳孔缩小）、疑惑（往上斜看、一侧眼皮压低）、困（眼皮耷下一半、往下看）、
  难过（眼皮斜着耷下、往下看、眼角挂一滴泪）。眨眼与表情是两样：``blink`` 是眨到哪儿了，
  叠在任何表情上（笑与困本来就闭着，眼睛那边不在这两种上眨）。
- **徽记画在底盘外面**：惊讶配红色感叹号、疑惑配问号（``BADGE_OF``），``paint_badge`` 画一枚
  ``brand.alarmRed`` 的圆片、上面 ``text.onDanger`` 的记号，圆片外面垫一道 ``bg.app`` 与底盘分开；
  落点 ``badge_geometry``：底盘右上角、一半在盘外（贴着右边屏幕边的半胶囊放左上，那一侧才是屏幕里面）。
  记号是画出来的（一根圆头的竖条 + 一个点；一段弧 + 一截短竖 + 一个点），不是字——铁律 5 的边界同箭头
  那条（``arrow_marks``）。
- 眼皮与月牙都用 ``eye.body`` 盖在眼白上：``body=False`` 的调用方（桌面上那只眼睛的底盘记在一张图里）
  底下也是底盘色，盖出来一样。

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
    QPainter,
    QPainterPath,
    QPen,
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

#: 表情（2026-11-02）。空串 = 平常。只认这几个名字，认不得的按平常画。
#: asleep（睡着）是困的下一档：眼闭上、随 ``phase`` 轻轻呼吸，头上飘的小 z 记号另由 ``paint_sleep_marks`` 画
EXPRESSIONS = ("", "smile", "surprised", "puzzled", "sleepy", "asleep", "sad")
#: 带徽记的表情 -> 徽记样式：bang = 感叹号，question = 问号
BADGE_OF = {"surprised": "bang", "puzzled": "question"}
#: 眼白与瞳孔的半径（按底盘半径算）：平常 / 惊讶（眼白放大、瞳孔缩小）
_SCLERA_K, _PUPIL_K = 0.54, 0.24
_WIDE_SCLERA_K, _WIDE_PUPIL_K = 0.60, 0.17
#: 几种表情自带的眼皮（盖住眼白多少，0..1）与斜度（度，正 = 看着的那一侧低）
_LID_OF = {"sleepy": 0.55, "asleep": 1.0, "sad": 0.38, "puzzled": 0.28}
_LID_TILT = {"sad": -18.0, "puzzled": 18.0}
#: 睡着时呼吸：眼球随 phase 上下挪这么多（按底盘半径算）；小 z 记号从哪儿飘到哪儿（按底盘半径算）、几个、多大
_BREATH_K = 0.04
_Z_FROM, _Z_TO, _Z_COUNT = 0.62, 1.22, 3
_Z_SIZE_K = (0.09, 0.08)      # 大小 = r × (0.09 + 0.08 × 飘到哪儿了)
#: 眼皮盖到这儿以上就当闭着，画一道闭着的线
_CLOSED_AT = 0.97
#: 徽记：圆片半径（按底盘半径算）、圆心离底盘圆心多远、在哪个方向（度，屏幕上顺时针为正）
_BADGE_K = 0.30
_BADGE_REACH = 0.98
_BADGE_ANGLE = -50.0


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


def _look(expression: str, angle, offset) -> tuple:
    """这种表情下眼睛朝哪儿看、看得多用力：(弧度, 0.25..1)。

    平常与惊讶照调用方给的方向（惊讶瞳孔缩在中间、偏得少）；困与难过往下看；疑惑往上斜看——
    斜向鼠标那一侧，眼睛还是「冲着人」的。认不出的数按平常（看右下、不用力）。
    """
    try:
        scale = max(0.25, min(1.0, float(offset)))
    except (TypeError, ValueError):
        scale = 0.25
    try:
        a = float(angle)
    except (TypeError, ValueError):
        a = 0.6
    side = 1.0 if math.cos(a) >= 0.0 else -1.0
    if expression == "sleepy":
        return math.pi / 2.0, 0.55
    if expression == "asleep":
        return math.pi / 2.0, 0.4
    if expression == "sad":
        return math.pi / 2.0 - side * 0.3, 0.7
    if expression == "puzzled":
        return -math.pi / 2.0 + side * 0.55, 0.9
    if expression == "surprised":
        return a, scale * 0.6
    return a, scale


def _lid(expression: str, blink, side: float) -> tuple:
    """眼皮盖住眼白多少（0..1）与斜度（度）：表情自带的那一截，再按眨眼往下盖到底。"""
    try:
        b = max(0.0, min(1.0, float(blink)))
    except (TypeError, ValueError):
        b = 0.0
    base = _LID_OF.get(expression, 0.0)
    return base + (1.0 - base) * b, _LID_TILT.get(expression, 0.0) * side


def _paint_lid(p: QPainter, sclera_c: QPointF, sclera_r: float, lid: float, tilt: float,
               tk: dict | None) -> None:
    """眼皮：从眼白顶上往下盖 lid 那么多（用底盘色盖住眼白与瞳孔），盖满画一道闭着的线。
    斜度绕眼白圆心转（正 = 右侧低）。只盖眼白那个圆（裁剪略放大半个像素，盖住抗锯齿那一圈）。"""
    if lid <= 0.01 or sclera_r <= 0.0:
        return
    p.save()
    try:
        clip = QPainterPath()
        clip.addEllipse(sclera_c, sclera_r + 0.75, sclera_r + 0.75)
        p.setClipPath(clip)
        p.translate(sclera_c)
        p.rotate(float(tilt))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_color(tk, "eye.body"))
        top = -sclera_r - 2.0
        p.drawRect(QRectF(-sclera_r * 2.0, top, sclera_r * 4.0, 2.0 + sclera_r * 2.0 * lid))
        if lid >= _CLOSED_AT:
            pen = QPen(_color(tk, "eye.pupil"))
            pen.setWidthF(max(1.0, sclera_r * 0.13))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawLine(QPointF(-sclera_r * 0.78, 0.0), QPointF(sclera_r * 0.78, 0.0))
    finally:
        p.restore()


def _paint_smile(p: QPainter, sclera_c: QPointF, sclera_r: float, tk: dict | None) -> None:
    """笑：眼白收成一弯朝上的月牙（眼白那个圆减掉一个往下挪、略大的圆），不画瞳孔。"""
    if sclera_r <= 0.0:
        return
    crescent = QPainterPath()
    crescent.addEllipse(sclera_c, sclera_r, sclera_r)
    cut = QPainterPath()
    cut.addEllipse(QPointF(sclera_c.x(), sclera_c.y() + sclera_r * 0.42), sclera_r * 1.1, sclera_r * 1.1)
    p.save()
    try:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_color(tk, "eye.sclera"))
        p.drawPath(crescent.subtracted(cut))
    finally:
        p.restore()


def _paint_tear(p: QPainter, sclera_c: QPointF, sclera_r: float, side: float, tk: dict | None) -> None:
    """难过：眼角（看着的那一侧的对面，眼皮低的那一角）底下挂一滴泪，眼白色。"""
    if sclera_r <= 0.0:
        return
    x = sclera_c.x() - side * sclera_r * 0.62
    y = sclera_c.y() + sclera_r * 0.98
    w, h = sclera_r * 0.30, sclera_r * 0.46
    drop = QPainterPath()
    drop.moveTo(x, y - h / 2.0)
    drop.cubicTo(x + w * 0.55, y, x + w * 0.5, y + h * 0.5, x, y + h * 0.5)
    drop.cubicTo(x - w * 0.5, y + h * 0.5, x - w * 0.55, y, x, y - h / 2.0)
    p.save()
    try:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_color(tk, "eye.sclera"))
        p.drawPath(drop)
    finally:
        p.restore()


def paint_eye(p: QPainter, center, r: float, angle: float = 0.6, offset: float = 0.0,
              tk: dict | None = None, *, body: bool = True, expression: str = "",
              blink: float = 0.0, phase: float = 0.0) -> None:
    """一只眼睛：半径 r 的蓝底盘（``body=False`` 时不画，给已经画过 ``paint_eye_body`` 的调用方）、
    眼白、深瞳孔、瞳孔上一点高光。

    ``angle`` 是看的方向（弧度，同 atan2），``offset`` 0..1 是看得多用力：眼白与瞳孔朝同一个
    方向偏，瞳孔偏得多，形成「整只眼在看」——取自 2026-08-28 那版 paintEvent 的算法（那版的
    系数是按直径写的，这里按半径换算，眼睛大小一分不差）。offset 再小也按 0.25 算，
    闲着的时候眼睛也是朝某个方向看着的。

    ``expression`` 是 ``EXPRESSIONS`` 里的一种（空串 = 平常，认不得的按平常）；``blink`` 0..1 是眨到哪儿了
    （0 = 睁着，1 = 闭上），叠在任何表情上（笑本来就闭着，不看它）。``phase`` 0..1 是睡着那段动画走到哪儿了
    （眼球随它轻轻上下、像在呼吸），别的表情不看它。徽记与小 z 记号不在这里画：
    它们在底盘外面，由 ``paint_eye_badge`` / ``paint_sleep_marks`` 单画，调用方四周要留得下它们。
    """
    c = QPointF(center)
    r = max(0.0, float(r))
    expression = expression if expression in EXPRESSIONS else ""
    look_a, scale = _look(expression, angle, offset)
    side = 1.0 if math.cos(look_a) >= 0.0 else -1.0
    cos_a, sin_a = math.cos(look_a), math.sin(look_a)
    if expression == "surprised":
        sclera_r, pupil_r = r * _WIDE_SCLERA_K, r * _WIDE_PUPIL_K
    else:
        sclera_r, pupil_r = r * _SCLERA_K, r * _PUPIL_K
    breath = r * _BREATH_K * math.sin(2.0 * math.pi * _phase01(phase)) if expression == "asleep" else 0.0
    sclera_c = QPointF(c.x() + r * 0.18 * scale * cos_a, c.y() + r * 0.18 * scale * sin_a + breath)
    pupil_c = QPointF(c.x() + r * 0.28 * scale * cos_a, c.y() + r * 0.28 * scale * sin_a + breath)
    glint_r = r * 0.08
    glint_c = QPointF(pupil_c.x() - pupil_r * 0.38, pupil_c.y() - pupil_r * 0.38)

    p.save()
    try:
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        if body:
            p.setBrush(_color(tk, "eye.body"))
            p.drawEllipse(c, r, r)
        if expression == "smile":
            _paint_smile(p, QPointF(c), r * _SCLERA_K, tk)
            return
        sclera = _color(tk, "eye.sclera")
        p.setBrush(sclera)
        p.drawEllipse(sclera_c, sclera_r, sclera_r)
        p.setBrush(_color(tk, "eye.pupil"))
        p.drawEllipse(pupil_c, pupil_r, pupil_r)
        p.setBrush(sclera)
        p.drawEllipse(glint_c, glint_r, glint_r)
        lid, tilt = _lid(expression, blink, side)
        _paint_lid(p, sclera_c, sclera_r, lid, tilt, tk)
        if expression == "sad":
            _paint_tear(p, sclera_c, sclera_r, side, tk)
    finally:
        p.restore()


# ---------------------------------------------------------------- 徽记（感叹号 / 问号）

def badge_geometry(center, r: float, edge: str = "") -> tuple:
    """徽记圆片在哪、多大：(圆心, 半径)。底盘右上角、一半在盘外；贴着右边屏幕边的半胶囊放左上
    （右上那一侧是屏幕外面）。调用方的窗口四周要留得下 ``r * (_BADGE_REACH + _BADGE_K - 1)`` 再加一圈垫底。"""
    c = QPointF(center)
    r = max(0.0, float(r))
    degrees = _BADGE_ANGLE if edge != "right" else -180.0 - _BADGE_ANGLE
    rad = math.radians(degrees)
    at = QPointF(c.x() + r * _BADGE_REACH * math.cos(rad), c.y() + r * _BADGE_REACH * math.sin(rad))
    return at, r * _BADGE_K


def paint_badge(p: QPainter, center, radius: float, kind: str, tk: dict | None = None) -> None:
    """一枚徽记：``brand.alarmRed`` 的圆片，上面 ``text.onDanger`` 的记号——``bang`` 是感叹号
    （圆头竖条 + 一个点）、``question`` 是问号（一段弧 + 一截短竖 + 一个点）；圆片外面垫一道
    ``bg.app``（与蓝底盘分开）。记号是画的，不是字。认不得的 kind 什么都不画。"""
    if kind not in ("bang", "question"):
        return
    c = QPointF(center)
    big = max(0.0, float(radius))
    if big <= 0.0:
        return
    p.save()
    try:
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_color(tk, "bg.app"))
        halo = max(1.0, big * 0.12)
        p.drawEllipse(c, big + halo, big + halo)
        p.setBrush(_color(tk, "brand.alarmRed"))
        p.drawEllipse(c, big, big)
        ink = _color(tk, "text.onDanger")
        pen = QPen(ink)
        pen.setWidthF(max(1.0, big * 0.24))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if kind == "bang":
            p.drawLine(QPointF(c.x(), c.y() - big * 0.50), QPointF(c.x(), c.y() + big * 0.10))
            dot_y, dot_r = c.y() + big * 0.48, big * 0.15
        else:
            box = QRectF(c.x() - big * 0.30, c.y() - big * 0.52, big * 0.60, big * 0.60)
            hook = QPainterPath()
            hook.arcMoveTo(box, 190.0)
            hook.arcTo(box, 190.0, -260.0)
            hook.lineTo(QPointF(c.x(), c.y() + big * 0.26))
            p.drawPath(hook)
            dot_y, dot_r = c.y() + big * 0.56, big * 0.14
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ink)
        p.drawEllipse(QPointF(c.x(), dot_y), dot_r, dot_r)
    finally:
        p.restore()


def paint_eye_badge(p: QPainter, center, r: float, expression: str, edge: str = "",
                    tk: dict | None = None) -> None:
    """这种表情带徽记就画在底盘外面（``badge_geometry`` 那个位置），不带就什么都不画。
    画在状态外圈之后（压在外圈上面）。"""
    kind = BADGE_OF.get(expression)
    if kind is None:
        return
    at, big = badge_geometry(center, r, edge)
    paint_badge(p, at, big, kind, tk)


# ---------------------------------------------------------------- 睡着：头上飘的小 z 记号

def _phase01(phase) -> float:
    try:
        return float(phase) % 1.0
    except (TypeError, ValueError):
        return 0.0


def paint_sleep_marks(p: QPainter, center, r: float, phase: float = 0.0, edge: str = "",
                      tk: dict | None = None) -> None:
    """睡着时头上飘的 ``_Z_COUNT`` 个小 z 记号：从底盘右上（贴着右边屏幕边时左上）的边上往外飘，越飘越大、
    先浓后淡，``phase`` 0..1 转一圈，几个错开三分之一。眼白色、画的（三笔折线），不是字。
    画在底盘外面、压在外圈上；调用方四周要留得下 ``r * (_Z_TO + 0.17 - 1)``。"""
    c = QPointF(center)
    r = max(0.0, float(r))
    if r <= 0.0:
        return
    degrees = _BADGE_ANGLE if edge != "right" else -180.0 - _BADGE_ANGLE
    rad = math.radians(degrees)
    ux, uy = math.cos(rad), math.sin(rad)
    base = _color(tk, "eye.sclera")
    p.save()
    try:
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i in range(_Z_COUNT):
            t = (_phase01(phase) + float(i) / _Z_COUNT) % 1.0
            reach = r * (_Z_FROM + (_Z_TO - _Z_FROM) * t)
            sway = r * 0.06 * math.sin(2.0 * math.pi * t + i)       # 左右晃一点，别排成一条直线
            x = c.x() + ux * reach - uy * sway
            y = c.y() + uy * reach + ux * sway
            s = r * (_Z_SIZE_K[0] + _Z_SIZE_K[1] * t)
            ink = QColor(base)
            ink.setAlphaF(max(0.0, min(1.0, math.sin(math.pi * t))))
            pen = QPen(ink)
            pen.setWidthF(max(1.0, s * 0.42))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            z = QPainterPath()
            z.moveTo(x - s, y - s)
            z.lineTo(x + s, y - s)
            z.lineTo(x - s, y + s)
            z.lineTo(x + s, y + s)
            p.drawPath(z)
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
