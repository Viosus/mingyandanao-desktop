"""小眼睛那几层的摆位算术：只认「某块屏幕的可用区」，不认任何控件（2026-09-25，P7）。

P7 让小眼睛浮到桌面最上层（像豆包悬浮球）：它是一个没有父控件的顶层窗口，主窗口最小化了
它还在。从这一刻起「眼睛在哪儿」就**不能再按主窗口算**——主窗口缩到任务栏上时它的宽高
毫无意义，拿它去钳位，眼睛会被钳进一个看不见的矩形里。所以位置改成**按屏幕的可用区算**
（`QScreen.availableGeometry()`，任务栏刨掉了：按整块屏幕算的话，贴底的眼睛会压在任务栏
底下，点不着）。

**为什么单拆一个纯函数模块**
- 同一套「摆到某处再钳进可视区」原先按 `parentWidget()` 写了四遍：眼睛自己的
  `reposition` / `_nearest_corner` / `_margin_for`、说话气泡 `EyeBubble.point_at`（2026-09-25
  随「眼睛不说话」删了）、四个泡 `EyeBubbleMenu.point_at`、浮层 `EyeDock.place_near` / `_clamped`。
  每一处各自钳一次，改一处漏三处是迟早的事。现在它们全都交一个 `area` 进来，算术只此一份。
- **只用 QtCore / QtGui 的值类型**（QRect / QPoint / QSize；`live_screens` 另用
  QGuiApplication 数屏幕）。不建控件、不读配置、不碰主题：阈值（吸附几像素、半屏占几成）
  由调用方每次现读 `ui.yaml` 再传进来（铁律 4 在调用方那一层守）。于是用例拿几个手写的
  QRect 当「屏幕」就能测多屏，不用开窗口，两个绑定上跑法一样。

**多屏与负坐标**：副屏摆在主屏左边或上边时，它的坐标是**负的**（例如 `QRect(-1920, 0, …)`）。
这里每一处都按 `area.x()` / `area.y()` 起算，没有一处假设屏幕从 0 开始——假设了，
眼睛拖到左边那块屏上一松手就会被「钳」回主屏。

**屏幕拔掉之后要回得来**：`pick_area` 的找法是「按名字 > 落点所在的那块 > 离落点最近的那块 >
第一块（主屏）」。存下来的屏幕名**由调用方留着不改**（D9）：外接屏今天拔了、明天插回来，
眼睛回到原来那块上；而拔掉的这段时间它落在还在的屏上，绝不停在一块不存在的屏幕上点不着。

**位置存「角 + 到那个角的真实距离」**，沿用 2026-08-28 用户反馈第 18 条（「小眼睛没法放在
除了四个角之外其他的位置」）的修法：`nearest_corner` 找最近的角，`margin_for` 量到那个角的
真实距离，`anchor_pos` 按它摆回去再钳位。屏幕变小时仍有明确的参照角，任意位置都能停。
横向距离为 0 = 贴着屏幕边，画成得到那种半胶囊的「边签」——**贴的是哪条边要看角**：
左边的角贴左边、右边的角贴右边，所以 `edge_of` 要把角一起交进来（只看边距的话，
右下角的 x==0 说不出是「贴右边」）。认不得的角一律按右下（与眼睛的缺省角一致）。

**放不下时贴左上**：要摆的东西比可用区还大（屏幕极小、或者浮层配置写得太大）时，
`clamp_pos` 把它钉在左上角加 pad，而不是居中或贴右下——浮层的标题栏与「收起」在上面，
钉在左上至少能把它关掉。调用方（浮层）会先按可用区收一次尺寸，这一条只是最后的兜底。

**环形排布的圆钮**（2026-09-27，第二轮 S6 #15：用户「眼睛冒出的泡改成只有图标的圆形按钮，
环形围着眼睛排开」）：`radial_layout` 把 N 颗圆钮的圆心摆在以眼睛圆心为圆心、张开 120 度的
一段弧上，等距、从左到右，缺省扇面朝上；头上放不下（弧连同阴影会越过可用区顶边）就整个翻到
脚下；眼睛贴着屏幕左 / 右边（扇面按原样摆会伸出可用区）时整个扇面往里转 30 度。窗口 = 几个圆
的外接矩形四周各加 `pad`（留给软阴影），最后 `clamp_pos` 进可用区，圆心跟着窗口一起挪。
角度算术走 `QLineF.fromPolar`（Qt 的约定：逆时针为正、90 度朝上，y 轴向下已经替我们翻好），
不另 import math——这个模块只许 import QtCore / QtGui 的值类型（`tests/test_eye_geometry.py`）。
圆钮**不能压到眼睛**：半径由调用方按「眼睛半径 + 间隙 + 圆钮半径」传进来，钳位只会把整个扇面
平移，在真实屏幕上平移量远小于那段间隙（`tests/test_eye_radial_offscreen.py` 拿几百个锚点扫）。

**Win7 版**：Python 3.8 + PySide2（`packaging/win7` 垫片）。注解里写 `tuple[str, QRect]`
没事（有 `from __future__ import annotations`，注解不求值），但**模块级的类型别名是运行时
表达式**，`Screen = tuple[str, QRect]` 在 3.8 上当场 TypeError，所以别名用 `typing.Tuple`。
`tests/test_eye_geometry.py` 有一条用例盯着这件事。

纯算术，没有一个给人看的字（铁律 5 无从谈起）。
"""

from __future__ import annotations

from typing import Sequence, Tuple

from PySide6.QtCore import QLineF, QPoint, QPointF, QRect, QSize
from PySide6.QtGui import QGuiApplication

#: 一块屏幕：(屏幕名, 可用区)。可用区已刨掉任务栏。
#: **必须用 typing.Tuple**：这一行在运行时求值，`tuple[str, QRect]` 在 Python 3.8（Win7 版）上会抛。
Screen = Tuple[str, QRect]

#: 环形排布的圆钮：扇面张开多少度；贴边时整个扇面往里转多少度
FAN_DEGREES = 120.0
FAN_TURN_DEGREES = 30.0

def _is_left(corner: str) -> bool:
    return corner in ("bl", "tl")


def _is_top(corner: str) -> bool:
    return corner in ("tl", "tr")


# ---------------------------------------------------------------- 屏幕


def live_screens() -> list[Screen]:
    """眼下接着的每一块屏幕，**主屏排第一**；没有 QGuiApplication 或一块屏都没有时给 `[]`。

    可用区是空矩形的屏（正在被拔掉的那一刻会有）不列；同名同区的两块（镜像）只列一次。
    """
    if QGuiApplication.instance() is None:
        return []
    try:
        screens = list(QGuiApplication.screens() or [])
        primary = QGuiApplication.primaryScreen()
    except RuntimeError:        # 屏幕列表正在变（拔屏那一刻的底层对象已销毁）
        return []
    if primary is not None:
        screens = [primary] + [s for s in screens if s is not primary]
    out: list[Screen] = []
    for scr in screens:
        try:
            name = str(scr.name() or "")
            area = QRect(scr.availableGeometry())
        except RuntimeError:
            continue
        # 屏幕名要能认出**是哪一块**（P7 复核，2026-09-25 本机实测）：Qt6 在 Windows 上 name() 给的是
        # 显示器**型号**（「Q24G50F」），两块同型号的屏名字一模一样——按名字找永远落在第一块上，
        # 眼睛拖到第二块屏放下又被拽回主屏。型号后面接序列号；序列号也没有 / 也一样，下面按位置编号
        serial = ""
        try:
            serial = str(getattr(scr, "serialNumber", lambda: "")() or "")
        except RuntimeError:
            pass
        key = f"{name}|{serial}" if name and serial else name
        if area.isEmpty() or (key, area) in out:
            continue
        out.append((key, area))
    return _unique_names(out)


def _unique_names(screens: list) -> list:
    """同名的几块屏按**左上角位置**（先左后右、先上后下）编号：第一块不动，其余接 `#2`、`#3`。

    按位置编而不按列出的顺序编：主屏换了一块、列出顺序就变，号跟着变的话存下来的名字会指到另一块屏上。
    """
    by_name: dict = {}
    for i, (name, area) in enumerate(screens):
        by_name.setdefault(name, []).append(i)
    out = list(screens)
    for name, idxs in by_name.items():
        if len(idxs) < 2 or not name:
            continue
        ordered = sorted(idxs, key=lambda i: (screens[i][1].x(), screens[i][1].y()))
        for n, i in enumerate(ordered):
            if n:
                out[i] = (f"{name}#{n + 1}", screens[i][1])
    return out


def _contains(area: QRect, x: float, y: float) -> bool:
    return (area.x() <= x < area.x() + area.width()
            and area.y() <= y < area.y() + area.height())


def _dist2(area: QRect, x: float, y: float) -> float:
    """点到矩形的距离的平方（点在里面是 0）。"""
    dx = max(area.x() - x, 0, x - (area.x() + area.width() - 1))
    dy = max(area.y() - y, 0, y - (area.y() + area.height() - 1))
    return dx * dx + dy * dy


def pick_area(screens: Sequence[Screen], name: str = "",
              at: QPoint | None = None) -> Screen | None:
    """挑一块屏：名字对得上的 > 包含 `at` 的 > 离 `at` 最近的 > 第一块（主屏）。空列表给 None。

    `name` 为空不按名字找（名字为空的屏不会被「空名字」认走）。几块都一样近时取排在前面的
    ——`live_screens` 把主屏排第一，所以打平时落在主屏上。`at` 可以是 QPoint 或 QPointF。
    """
    screens = list(screens or ())
    if not screens:
        return None
    if name:
        same = [scr for scr in screens if scr[0] == name]
        if len(same) == 1 or (same and at is None):
            return same[0]
        if same:
            screens = same      # 老配置里存的是不带编号的型号名、又有几块同名：在它们里面按位置挑
    if at is not None:
        x, y = at.x(), at.y()
        for scr in screens:
            if _contains(scr[1], x, y):
                return scr
        return min(screens, key=lambda scr: _dist2(scr[1], x, y))
    return screens[0]


# ---------------------------------------------------------------- 眼睛：角与边距


def clamp_pos(area: QRect, size: QSize, x: int, y: int, pad: int = 0) -> QPoint:
    """把左上角在 (x, y)、大小为 `size` 的东西钳进可用区，四边各留 `pad`。

    放不下（比可用区减去两个 pad 还大）时钉在左上角加 pad——见文件头「放不下时贴左上」。
    """
    lo_x = area.x() + pad
    hi_x = area.x() + area.width() - size.width() - pad
    lo_y = area.y() + pad
    hi_y = area.y() + area.height() - size.height() - pad
    return QPoint(max(lo_x, min(int(x), hi_x)), max(lo_y, min(int(y), hi_y)))


def anchor_pos(area: QRect, size: QSize, corner: str, margin: tuple[int, int]) -> QPoint:
    """按「角 + 到那个角的距离」算出左上角坐标，再钳进可用区。

    边距比可用区还大（旧配置来自一块更大的屏）时照样钳进来，落在对面那条边上，不会跑出屏。
    """
    w, h = size.width(), size.height()
    mx, my = int(margin[0]), int(margin[1])
    x = area.x() + mx if _is_left(corner) else area.x() + area.width() - w - mx
    y = area.y() + my if _is_top(corner) else area.y() + area.height() - h - my
    return clamp_pos(area, size, x, y)


def nearest_corner(area: QRect, rect: QRect) -> str:
    """`rect` 的中心落在可用区中心的哪一侧，就锚哪个角（"bl" / "br" / "tl" / "tr"）。

    正好压在中线上算右、算下——与缺省角 br 一致。
    """
    left = 2 * rect.x() + rect.width() < 2 * area.x() + area.width()
    top = 2 * rect.y() + rect.height() < 2 * area.y() + area.height()
    return ("tl" if left else "tr") if top else ("bl" if left else "br")


def margin_for(area: QRect, rect: QRect, corner: str) -> tuple[int, int]:
    """`rect` 到可用区某个角的真实距离 (横, 竖)，恒不小于 0。

    与 `anchor_pos` 互逆：`anchor_pos(area, rect.size(), c, margin_for(area, rect, c))`
    在 `rect` 整个落在可用区里时就是 `rect.topLeft()`。
    """
    if _is_left(corner):
        mx = rect.x() - area.x()
    else:
        mx = area.x() + area.width() - rect.x() - rect.width()
    if _is_top(corner):
        my = rect.y() - area.y()
    else:
        my = area.y() + area.height() - rect.y() - rect.height()
    return (max(0, int(mx)), max(0, int(my)))


def snap_margin(margin: tuple[int, int], snap_px: int) -> tuple[int, int]:
    """横向距离小于 `snap_px` 就吸到边上（变成 0）；正好等于 `snap_px` 不吸。竖向不动。

    `snap_px` 为 0 等于不吸附（除非横向本来就是负数——负数也当贴边）。
    """
    x, y = int(margin[0]), int(margin[1])
    if x < int(snap_px):
        x = 0
    return (x, y)


def edge_of(corner: str, margin: tuple[int, int]) -> str:
    """眼睛是不是贴着屏幕边：横向距离为 0 时，左边的角给 "left"、右边的角给 "right"，否则 ""。

    **角要一起交进来**：右下角的 x==0 是贴在右边，只看 margin 说不出是哪条边。
    看的是存下来的边距，不是钳位之后的实际位置——边距大到被钳到对面那条边上时仍画圆盘，
    那不是人放上去的地方。
    """
    if int(margin[0]) > 0:
        return ""
    return "left" if _is_left(corner) else "right"


# ---------------------------------------------------------------- 泡、气泡、浮层


def above_or_below(area: QRect, anchor: QRect, size: QSize, gap: int, pad: int) -> QPoint:
    """摆在 `anchor` 头上、横向居中；头上放不下（会越过可用区顶边加 pad）就摆到它脚下。

    两种情形最后都钳进可用区（紧凑浮层用它；四个泡 2026-09-27 起走 `radial_layout`）。
    """
    x = anchor.x() + (anchor.width() - size.width()) // 2
    y = anchor.y() - gap - size.height()
    if y < area.y() + pad:
        y = anchor.y() + anchor.height() + gap
    return clamp_pos(area, size, x, y, pad)


def beside(area: QRect, anchor: QRect, size: QSize, gap: int,
           pad: int) -> tuple[QPoint, str]:
    """把一扇小窗摆在 `anchor` 旁边、竖向居中，返回 (左上角, 它在锚点的哪一侧贴着)。
    现在只有小浮层贴着眼睛摆时用它（原先的说话气泡 2026-09-25 删了）。

    先摆右边（贴在锚点右侧，给 "left"）；右边放不下就摆左边（给 "right"）；
    两边都放不下时摆在空更多的那一边。最后钳进可用区。
    """
    w = size.width()
    y = anchor.y() + (anchor.height() - size.height()) // 2
    right_x = anchor.x() + anchor.width() + gap
    left_x = anchor.x() - gap - w
    room_right = area.x() + area.width() - pad - right_x
    room_left = anchor.x() - gap - (area.x() + pad)
    if room_right >= w or (room_left < w and room_right >= room_left):
        x, tail = right_x, "left"
    else:
        x, tail = left_x, "right"
    return clamp_pos(area, size, x, y, pad), tail


def _chord(radius: float, degrees: float) -> float:
    """半径 `radius` 的圆上隔 `degrees` 度的两点相距多远（不 import math：只用 QLineF）。"""
    a = QLineF.fromPolar(float(radius), 0.0).p2()
    b = QLineF.fromPolar(float(radius), float(degrees)).p2()
    return QLineF(a, b).length()


def ring_radius(count: int, radius: float, chip: int, spacing: int = 0) -> float:
    """圆钮之间要留 `spacing` 的空：`FAN_DEGREES` 的扇面上相邻圆心的弦短于 `chip + spacing` 时，
    一像素一像素加大半径（扇面不张大——张大了贴边一转就绕到眼睛脚下去，`test_eye_dock_offscreen`
    钉着「有地方时朝上、顶上没地方全翻到脚下」）。返回用的半径，不小于传进来的。

    2026-09-27 复核抓到：40 像素的圆钮、半径 50、120 度均分成 40 度一步，弦长只有 34——四颗每颗压着
    左邻 6 像素，圈线从邻居身上划过；没有一条用例量过圆钮与圆钮之间的距离。多留 1 像素：圆心要取整。
    """
    n = max(0, int(count))
    r = float(radius)
    if n < 2:
        return r
    need = float(int(chip) + max(0, int(spacing)) + 1)
    step = FAN_DEGREES / (n - 1)
    while _chord(r, step) < need:
        r += 1.0
    return r


def _fan_offsets(count: int, radius: float, upward: bool, tilt: float,
                 fan: float = FAN_DEGREES) -> list[QPointF]:
    """`count` 颗圆钮的圆心相对锚点的偏移（屏幕坐标，y 向下），**从左到右**。

    扇面张开 `fan` 度（缺省 `FAN_DEGREES`），`upward` 为真时朝上（中线 90 度）、否则朝下（中线 270 度）；
    `tilt` 是往右转多少度（负数往左），朝上朝下两种扇面「往右」都是屏幕上的右边。
    只有一颗时摆在中线上。
    """
    n = max(0, int(count))
    if n == 0:
        return []
    fan = float(fan)
    step = fan / (n - 1) if n > 1 else 0.0
    sign = 1.0 if upward else -1.0
    out: list[QPointF] = []
    for i in range(n):
        spread = (-fan / 2.0 + i * step) if n > 1 else 0.0
        # Qt 的角：逆时针为正、90 度朝上。朝上的扇面左边那颗在 150 度、右边那颗在 30 度；
        # 朝下的整个取反（210 到 330），于是「spread 增大 = 往右」两种扇面都成立
        angle = sign * (90.0 - spread - float(tilt))
        out.append(QLineF.fromPolar(float(radius), angle).p2())
    return out


def _round_centres(anchor: QPoint, offsets: Sequence[QPointF]) -> list[QPoint]:
    return [QPointF(anchor.x() + o.x(), anchor.y() + o.y()).toPoint() for o in offsets]


def _circles_box(centres: Sequence[QPoint], chip: int, pad: int) -> QRect:
    """几个直径 `chip` 的圆（圆钮控件左上角在圆心减 chip//2）的外接矩形，四周各加 `pad`。"""
    lo = int(chip) // 2
    hi = int(chip) - lo
    left = min(c.x() for c in centres) - lo - int(pad)
    top = min(c.y() for c in centres) - lo - int(pad)
    right = max(c.x() for c in centres) + hi + int(pad)
    bottom = max(c.y() for c in centres) + hi + int(pad)
    return QRect(left, top, right - left, bottom - top)


def radial_layout(area: QRect, anchor: QPoint, count: int, chip: int, radius: int,
                  pad: int, spacing: int = 0) -> tuple[QRect, list[QPoint]]:
    """把 `count` 颗直径 `chip` 的圆钮围着 `anchor`（眼睛圆心，屏幕坐标）排成一段弧。

    返回 (窗口矩形, 每颗圆钮的圆心)，**圆心是屏幕坐标**（与 `area` / `anchor` 同一套），
    从左到右；调用方减去窗口左上角就是窗内坐标。`radius` 是锚点到圆心的距离，由调用方按
    「眼睛半径 + 间隙 + chip/2」算好传进来——圆钮之间留不下 `spacing` 时会被加大（`ring_radius`）；
    `pad` 是窗口四周留给软阴影的空。

    顺序：先按扇面朝上、不转量一遍——伸出可用区左边就往右转 `FAN_TURN_DEGREES`，伸出右边就
    往左转（两边都伸出去的极小屏不转）；转好之后头上放不下（窗口顶边越过可用区顶边）就翻到脚下；
    最后整个窗口 `clamp_pos` 进可用区，圆心跟着平移。贴死屏幕边时那一下平移会把圆钮往眼睛推，
    加大过的半径（`ring_radius`）保证推完仍离底盘一段、不压状态环（复核量过：半径 50 时只剩 1 像素）。
    `count` 为 0 时窗口只剩 pad 那一圈、圆心为空。
    """
    n = max(0, int(count))
    pad = max(0, int(pad))
    if n == 0:
        size = QSize(2 * pad, 2 * pad)
        return QRect(clamp_pos(area, size, anchor.x() - pad, anchor.y() - pad), size), []
    r = ring_radius(n, radius, chip, spacing)
    plain = _circles_box(_round_centres(anchor, _fan_offsets(n, r, True, 0.0)), chip, pad)
    near_left = plain.x() < area.x()
    near_right = plain.x() + plain.width() > area.x() + area.width()
    tilt = 0.0
    if near_left != near_right:
        tilt = FAN_TURN_DEGREES if near_left else -FAN_TURN_DEGREES
    centres = _round_centres(anchor, _fan_offsets(n, r, True, tilt))
    box = _circles_box(centres, chip, pad)
    if box.y() < area.y():
        centres = _round_centres(anchor, _fan_offsets(n, r, False, tilt))
        box = _circles_box(centres, chip, pad)
    pos = clamp_pos(area, box.size(), box.x(), box.y())
    dx, dy = pos.x() - box.x(), pos.y() - box.y()
    return QRect(pos, box.size()), [QPoint(c.x() + dx, c.y() + dy) for c in centres]


def half_rect(area: QRect, ratio: float, min_w: int) -> QRect:
    """半屏浮层：可用区的右边一块，占满整高；宽 = 可用区宽 × ratio，不小于 `min_w`、不大于可用区宽。

    `ratio` 由调用方夹好（EyeDock 夹到 0.3..0.9，写歪了用缺省），这里不再猜。
    """
    w = max(0, min(area.width(), max(int(min_w), int(area.width() * ratio))))
    return QRect(area.x() + area.width() - w, area.y(), w, area.height())
