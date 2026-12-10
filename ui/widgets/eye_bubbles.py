"""点一下眼睛，围着它冒出来的那四颗圆钮（2026-09-23 用户拍板；2026-09-25 随眼睛浮到桌面上；
2026-09-27 第二轮 S6 #15 改成图标圆钮、环形排布、带动画）。

用户原话（2026-09-23）：「单击它的时候它头上会冒出四个泡，对话、格式、核对、工作台，点击就可以
使用功能。」2026-09-24 改版之后页面改了名，四颗叫 **明言AI / 整理 / 核对 / 工作台**（只改名，
key 一个没动：chat / format / check / workbench）。
2026-10-08 用户：「在眼睛悬浮气泡的功能列表里面加一个新建订单文件夹的功能，也是小窗口」——第五颗
**新建订单文件夹**（key `new_folder`，摆在「工作台」前面），开的小窗见 `eye_dock` 文件头末节。
2026-09-25 用户：「眼睛冒出的泡改成只有图标的圆形按钮，环形围着眼睛排开，带动画。」于是：

1. **圆钮只有图标，钮上不写字**。名字在读屏名（`accessibleName`）与悬停（`toolTip`）里，
   **两处都只是名字**（2026-09-28 铁律 12：原先悬停是「名：一句说明」，说明删了），用例也按读屏名找。
   直径 `T.px(CHIP_PX)`（40）；`bg.card` 底 + 1 像素 `eye.body` 圈 + 半径一半大的 `eye.body` 线条图标；
   悬停底换 `eye.soft`；按下底换 `eye.body`、图标换 `text.inverse`（2026-10-12 起：深色主题的主色是
   亮蓝、配深字，与主按钮「主色底 + text.inverse 字」同一个约定；浅色下 `text.inverse` 恒白，与原先
   `text.onBrand` 一样），并按 `press_feedback.press_offset` 往下凹一格。**全部 QPainter 现画、颜色画时现取**
   ——没有 QSS（`base.qss` 里那几条胶囊规则同日删了），换主题不用重建。
2. **不用布局，位置由 `eye_geometry.radial_layout` 算**：四颗圆心落在以眼睛圆心为圆心、张开 120 度
   的弧上，从左到右、缺省朝上；头上放不下翻到脚下；眼睛贴着屏幕左右边时扇面往里转 30 度；
   窗口 = 几个圆的外接矩形加阴影边，钳进眼睛那块屏的可用区。**圆钮不压眼睛、也不互相压**：半径 =
   眼睛半径 + `GAP_PX` + 圆钮半径，圆钮之间留不下 `SPACING_PX` 时再加大（`eye_geometry.ring_radius`
   ——复核抓到 120 度均分、半径 50 时四颗每颗压着左邻 6 像素；加大过的半径也让贴边钳位之后仍离
   状态环一段）。点中判圆不判方框（`hitButton`）。
3. **动画**：一条 `QVariantAnimation` 0 到 1（`POP_MS` 毫秒、OutCubic），第 i 颗按
   `clamp((t - STAGGER*i) / SPAN, 0, 1)` 取自己的进度，缩放 `SCALE_FROM` 到 1、不透明度同一个数
   ——四颗从左到右接连冒出来。`hide_animated()` 把它倒着放完再藏；`_finish_now()` 一步跳到头
   （用例与 `--shots` 用；藏起来那一刻停动画）。**本模块自己的三条收起路（点了一颗、点了别处、鼠标走开
   计时）仍当场 `hide()`**——点了一颗要立刻让位给小窗，那几条路的用例（`test_eye_dock_offscreen`）钉着
   「收起立刻不可见」；壳层 `EyeController.on_eye_clicked` 的第二下走 `hide_animated()`（倒放完才藏）。
4. **Win7 没开桌面合成（经典主题）**：半透明窗口透明的地方会变黑，退回遮罩——`_sync_mask` 是四个圆
   的并集（`eye_paint.circle_mask`），眼睛不在这扇窗里，所以眼睛照常点得着；那时不画阴影、
   **不放动画**（缩小到一半的圆钮，遮罩里露出来的是黑的），直接到位。

沿用没变的口径：

5. **不是 QMenu**。四颗按钮用不着菜单的任何特性；普通控件顺带绕开 `main.py --selftest` 的菜单闸门
   与 Win7 那条 `QMenu.exec_` 雷区。
6. **它是眼睛名下的一扇小窗**（`QWidget(eye, Tool|…)`）：跟着它活、跟着它死、永远摆在它上面，
   主窗口最小化了也还在。
7. **点别处收起来，但弹出层开着时不收**：人从圆钮上点开一个菜单或文件窗，底下这一层不能先没了。
   只在圆钮露着的时候往 QApplication 上挂过滤器，收起就摘掉，且只看鼠标按下。判「点在哪儿」看的是
   **那一下落在哪扇窗上**（`obj.window()`）：小浮层也是眼睛名下的窗，顺着爹往上找会一路找到眼睛。
   **真鼠标按下时第一个收到事件的是 QWidgetWindow（QWindow，不是 QWidget）**，那一趟必须放过
   （2026-09-23 复核实跑逮到：照着它判，按下那一刻圆钮就没了、松手时按钮已经不在，clicked 永远不发）。
8. **鼠标走开一会儿自己收**（2026-09-25，D11）：点在别的程序上的那一下根本到不了我们的过滤器。
9. **配色取 `eye.*` 一族**（2026-09-25 用户「把小眼睛换回本来的蓝配色」时它是「只留一支强调色」唯一写明的例外；
   2026-10-12 换成拂晓蓝之后眼睛跟主色、例外取消，键名没变，`theme.py` 文件头）。图标只从 `line_icons` 取
   （`paint_icon`），一枚都不另画。
10. objectName 仍叫 `eyeBubbleKey`：`press_feedback.EXCLUDED` 按这个名字不给它接波纹（用户点名不要）。

纯文字，无 emoji 无象形字符（铁律 5；图标是画出来的界面元素，不在此限——`arrow_marks` 那条判例）。
零业务逻辑：它只发一个 key 出去，干什么由壳层决定。
"""

from __future__ import annotations

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPoint,
    QRect,
    QRectF,
    QSize,
    QTimer,
    Qt,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QPainter, QPainterPath, QPen, QRegion
from PySide6.QtWidgets import QAbstractButton, QApplication, QWidget

from bll.version import AI_NAME
from bll.widgets.theme import T
from ui.widgets import eye_geometry as geo
from ui.widgets import eye_paint as paint
from ui.widgets.eye_assistant import EYE_DEFAULTS, POPUP_FLAGS, show_quietly
from ui.widgets.line_icons import paint_icon, token_color
from ui.widgets.press_feedback import press_offset
from ui.widgets.tips import name_tip

#: 四颗圆钮：(key, 名)。名进读屏名与悬停（两处同一个名字，铁律 12）；钮上不写字。
#: 2026-09-28 之前每颗还带一句悬停说明（「开一个小核对框：两个框各放一份…」），删了。
#: **前三个 key 与壳层的页面 key 一致**（chat / format / check）——小浮层借的就是那几页的
#: 控件，key 对不上就借错东西；`workbench` 不是某一页，是「回到完整的工作界面」。
#:
#: 为什么这张表写在代码里而不是 config（铁律 4 的边界）：每一条都硬接着一段代码
#: （借哪一页的哪几件控件、点了之后干什么），配置里改一个字并不会改行为——
#: 「旋钮转了没反应比没有旋钮糟」。真正是限值的那几项（浮层多大、圆钮多久自己收）才进 ui.yaml。
BUBBLES: tuple[tuple[str, str], ...] = (
    ("chat", AI_NAME),
    ("format", "整理"),
    ("check", "核对"),
    ("new_folder", "新建订单文件夹"),
    ("workbench", "工作台"),
)

#: 每颗上那枚线条图标（`line_icons` 的名字）。明言AI 用对话泡——眼睛就在旁边，再画一只眼睛是重复
_ICONS = {"chat": "chat", "format": "format", "check": "check", "new_folder": "folder-plus",
          "workbench": "workbench"}

#: 圆钮直径、圆钮与眼睛底盘之间的空、窗口四周留给软阴影的空（像素，随字号缩放前）。
#: 2026-10-12 第 2 条（图标 ≥ 1.5 倍）：圆钮 40 改成 52、图标占直径 0.5 改成 0.58（约 30px）、离盘的空 12 改成 14
CHIP_PX = 52
#: 圆钮离眼睛盘的空（眼睛的状态环在盘外 4 像素，复核抓到 8 太贴、贴边时压在环上）
GAP_PX = 14
#: 圆钮与圆钮之间至少留多少空（放不下就张大扇面、再加大半径——`eye_geometry._spread_for`）
SPACING_PX = 4
SHADOW_PX = 10
#: 软阴影的散开与下沉（`paint_soft_shadow`）；`SHADOW_PX` 必须盖得住两者之和，不然阴影被窗边裁掉
SHADOW_SPREAD_PX = 6
SHADOW_DY_PX = 1
#: 冒出来的动画：总时长（毫秒）、第 i 颗晚多少（占总进度）、每颗自己占多长、起始缩放
POP_MS = 180
#: 第 i 颗晚 STAGGER*i 起步、各自用 SPAN 的时间长到位：STAGGER*(颗数-1) + SPAN = 1（最后一颗恰好在动画结束时到位；
#: 2026-10-08 加第五颗之后 SPAN 由颗数算，写死 0.64 的话第五颗动画放完只长到八成）。0.12 > 一帧（60Hz 是 0.093），
#: 相邻两颗才分得开（复核量过 0.08 时第 0、1 颗同一帧到位）
STAGGER = 0.12
SPAN = 1.0 - STAGGER * (len(BUBBLES) - 1)
SCALE_FROM = 0.4


def chip_diameter() -> int:
    """圆钮直径（已按字号缩放）。"""
    return T.px(CHIP_PX)


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def local_progress(t: float, index: int) -> float:
    """第 `index` 颗在总进度 `t` 时自己的进度：`clamp((t - STAGGER*i) / SPAN, 0, 1)`。"""
    return _clamp01((float(t) - STAGGER * int(index)) / SPAN)


def _disc(rect: QRectF, grow: float) -> QPainterPath:
    path = QPainterPath()
    path.addEllipse(rect.adjusted(-grow, -grow, grow, grow))
    return path


def eye_disc(eye) -> tuple:
    """眼睛圆盘的 (圆心, 半径)，屏幕坐标。贴边半胶囊取圆的那一头（与 `EyeAssistant._eye_center` 同一个点）。

    没有 `body_geometry` 的（用例里的替身）按它的几何矩形算。
    """
    if hasattr(eye, "body_geometry"):
        body = QRect(eye.body_geometry())
        r = body.height() // 2
        edge = eye.edge() if hasattr(eye, "edge") else ""
        if edge == "right":
            cx = body.x() + r
        elif edge == "left":
            cx = body.x() + body.width() - r
        else:
            cx = body.x() + body.width() // 2
        return QPoint(cx, body.y() + r), r
    g = QRect(eye.geometry())
    return g.center(), min(g.width(), g.height()) // 2


class _BubbleChip(QAbstractButton):
    """一颗圆钮：画出来的圆 + 眼睛蓝的线条图标，钮上不写字。

    `progress` 是冒出来的动画进度（0 没露、1 到位）：画的时候按它缩放（`SCALE_FROM` 到 1）
    并当不透明度。颜色每次画时现取（`token_color`），换主题不用重建。
    """

    def __init__(self, key: str, caption: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("eyeBubbleKey")
        self.setProperty("bubbleKey", key)
        self._key = key
        # 悬停与读屏名都只是名字（铁律 12）
        name_tip(self, caption)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._icon_name = _ICONS.get(key, "chat")
        self._progress = 1.0
        self.refresh_metrics()

    def key(self) -> str:
        return self._key

    def refresh_metrics(self) -> None:
        """字号换了：直径跟着换。"""
        side = chip_diameter()
        if self.width() != side or self.height() != side:
            self.setFixedSize(side, side)

    def sizeHint(self) -> QSize:  # noqa: N802
        side = chip_diameter()
        return QSize(side, side)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return self.sizeHint()

    def progress(self) -> float:
        return self._progress

    def set_progress(self, value: float) -> None:
        value = _clamp01(value)
        if value != self._progress:
            self._progress = value
            self.update()

    def hitButton(self, pos) -> bool:  # noqa: N802
        """只有点在圆里才算点了这颗：控件是方的，圆外那四个角不算（复核抓到：两颗挨着时点在
        这颗圆里的一处，接到的是方角盖在上面的邻居）。"""
        side = float(self.width())
        r = side / 2.0
        dx = float(pos.x()) + 0.5 - r
        dy = float(pos.y()) + 0.5 - r
        return dx * dx + dy * dy <= r * r

    def painted_circle(self) -> QRectF:
        """此刻画出来的那个圆（自己的坐标）：按进度缩放、圆心不动。阴影与遮罩照它画。"""
        side = float(self.width())
        scale = SCALE_FROM + (1.0 - SCALE_FROM) * self._progress
        d = side * scale
        off = (side - d) / 2.0
        return QRectF(off, off, d, d)

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        p = QPainter(self)
        try:
            composited = paint.composition_enabled()
            down = self.isDown()
            hover = self.isEnabled() and self.underMouse()
            fill = "eye.body" if down else ("eye.soft" if hover else "bg.card")
            if not composited:
                # 遮罩里的每个像素都得画上东西，不然是黑的：先不抗锯齿地铺满整个圆
                p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(token_color(fill))
                p.drawEllipse(self.rect())
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setOpacity(self._progress)
            circle = self.painted_circle().adjusted(0.5, 0.5, -0.5, -0.5)
            pen = QPen(token_color("eye.body"))
            pen.setWidthF(1.0)
            p.setPen(pen)
            p.setBrush(token_color(fill))
            p.drawEllipse(circle)
            s = circle.width() * 0.58
            box = QRectF(circle.center().x() - s / 2.0, circle.center().y() - s / 2.0, s, s)
            # 按下去图标往下挪一格、底不动（2026-09-26「按键会往里凹」，口径在 press_feedback）
            p.translate(0, press_offset(self))
            paint_icon(p, box, self._icon_name,
                       token_color("text.inverse" if down else "eye.body"))
        finally:
            p.end()

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()                       # 画出来的东西，悬停要自己重画
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


class EyeBubbleMenu(QWidget):
    """围着眼睛那一圈圆钮：眼睛名下的一扇透明小窗，里面四颗浮着的圆钮，不用布局。"""

    #: 点了哪一颗（值取 BUBBLES 的 key）
    picked = Signal(str)

    def __init__(self, owner: QWidget | None = None) -> None:
        super().__init__(owner, POPUP_FLAGS)
        self.setObjectName("eyeBubbleMenu")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        # 不抢焦点的窗从来不是「活动窗口」，Qt 缺省只给活动窗口弹悬停说明——圆钮上那句说明在真机上
        # 一次都不会出现（P7 复核实测）。这个属性让它照弹
        self.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._filtering = False
        #: 冲着哪只眼睛冒的。**点在它身上不算「点了别处」**——眼睛自己会切换，
        #: 这边再收一次的话，「点眼睛收起来」会变成「收起来又立刻冒出来」。
        self._eye: QWidget | None = owner
        #: 鼠标此刻在眼睛上 / 在圆钮上（两处都不在才开始数「走开多久」）
        self._over_eye = False
        self._over_menu = False

        self._chips: list[_BubbleChip] = []
        for key, caption in BUBBLES:
            chip = _BubbleChip(key, caption, self)
            chip.clicked.connect(lambda _=False, k=key: self._pick(k))
            self._chips.append(chip)

        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setDuration(POP_MS)
        # OutCubic 不是 OutBack：OutBack 会冲过 1，而进度被钳在 0..1 里、圆钮又画在自己 40 像素的方框里，
        # 冲过的那一段既画不出来又白占最后 76ms（复核量过：三颗在 104ms 前全到位、之后空转）
        self._anim.setEasingCurve(QEasingCurve(QEasingCurve.Type.OutCubic))
        self._anim.valueChanged.connect(self._on_anim_value)
        self._anim.finished.connect(self._on_anim_finished)

        self._leave_timer = QTimer(self)
        self._leave_timer.setSingleShot(True)
        self._leave_timer.setInterval(int(EYE_DEFAULTS["bubble_leave_ms"]))
        self._leave_timer.timeout.connect(self._on_leave_timeout)

        side = chip_diameter() + 2 * T.px(SHADOW_PX)
        self.setFixedSize(side, side)
        self.hide()

    # ---------------------------------------------------------------- 对外

    def buttons(self) -> list[QAbstractButton]:
        """四颗圆钮本身（自检与用例按读屏名找）。"""
        return list(self._chips)

    @staticmethod
    def keys() -> list[str]:
        return [key for key, _caption in BUBBLES]

    def point_at(self, eye) -> None:
        """围着眼睛摆好（`eye_geometry.radial_layout`）：朝上、放不下翻到脚下、贴边往里转，
        钳进眼睛那块屏的可用区。眼睛被拖着走时壳层每一步都调它。"""
        if eye is None:
            return
        for chip in self._chips:
            chip.refresh_metrics()
        anchor, eye_r = eye_disc(eye)
        area = eye.area() if hasattr(eye, "area") else QRect(anchor.x() - 640, anchor.y() - 360,
                                                             1280, 720)
        d = chip_diameter()
        margin = T.px(SHADOW_PX)
        radius = eye_r + T.px(GAP_PX) + d // 2
        rect, centres = geo.radial_layout(area, anchor, len(self._chips), d, radius, margin,
                                          spacing=T.px(SPACING_PX))
        self.setFixedSize(rect.size())
        self.move(rect.topLeft())
        lo = d // 2
        for chip, centre in zip(self._chips, centres):
            chip.move(centre.x() - rect.x() - lo, centre.y() - rect.y() - lo)
        self._sync_mask()

    def show_at(self, eye) -> None:
        self._eye = eye
        self.point_at(eye)
        self._pop(True)
        show_quietly(self)
        self.raise_()
        self._watch_outside(True)
        # 冒出来的那一刻鼠标多半正压在眼睛上（刚点的它）；不在的话（程序替人点的）照样开始数
        self._over_eye = bool(eye is not None and getattr(eye, "underMouse", lambda: False)())
        self._sync_leave_timer()

    def hide_animated(self) -> None:
        """把冒出来的动画倒着放完再藏起来。已经藏着、或正在收，什么都不做。"""
        if self.isHidden():
            return
        if (self._anim.state() == QVariantAnimation.State.Running
                and self._anim.direction() == QVariantAnimation.Direction.Backward):
            return
        self._pop(False)

    def _finish_now(self) -> None:
        """动画一步跳到头：正在冒的全部到位；正在收的当场藏起来。用例与没开桌面合成时用。"""
        backward = self._anim.direction() == QVariantAnimation.Direction.Backward
        self._anim.stop()
        self._apply(0.0 if backward else 1.0)
        if backward and not self.isHidden():
            self.hide()

    def set_leave_ms(self, ms: int) -> None:
        """鼠标离开眼睛与圆钮多久之后自己收（`eye.bubble_leave_ms`，壳层每次冒之前现读一次）。"""
        try:
            self._leave_timer.setInterval(max(1, int(ms)))
        except (TypeError, ValueError):
            self._leave_timer.setInterval(int(EYE_DEFAULTS["bubble_leave_ms"]))

    def note_hover(self, inside: bool) -> None:
        """眼睛那边报「鼠标进来了 / 走了」（接 `EyeAssistant.hovered`）。"""
        self._over_eye = bool(inside)
        self._sync_leave_timer()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt 的名字
        self._anim.stop()
        self._leave_timer.stop()
        self._watch_outside(False)
        # 点了一颗、圆钮在鼠标底下藏起来：真机上未必还有一个「鼠标离开」送到这扇已藏的窗，
        # 这个标记留着的话下次冒出来就永远不开始数、永远不自己收（P7 复核）。藏了就当鼠标不在上面
        self._over_menu = False
        super().hideEvent(event)

    def enterEvent(self, event) -> None:  # noqa: N802
        self._over_menu = True
        self._sync_leave_timer()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._over_menu = False
        self._sync_leave_timer()
        super().leaveEvent(event)

    # ---------------------------------------------------------------- 动画

    def _pop(self, forward: bool) -> None:
        direction = (QVariantAnimation.Direction.Forward if forward
                     else QVariantAnimation.Direction.Backward)
        if not paint.composition_enabled():
            # 没开桌面合成：遮罩外是黑的，缩小的圆钮周围会露黑——不放动画，直接到位
            self._anim.stop()
            self._anim.setDirection(direction)
            self._finish_now()
            return
        if self._anim.state() == QVariantAnimation.State.Running:
            # 半路掉头（冒到一半又收）：从此刻这一帧倒着放，不先跳到头再倒（复核抓到那一跳）
            self._anim.setDirection(direction)
            return
        self._anim.setDirection(direction)
        self._apply(0.0 if forward else 1.0)
        self._anim.start()

    def collapsing(self) -> bool:
        """正在倒放收起（露着、动画在跑、方向是倒的）。壳层拿它判「这一下点眼睛是要重新冒泡」。"""
        return (not self.isHidden() and self._anim.state() == QVariantAnimation.State.Running
                and self._anim.direction() == QVariantAnimation.Direction.Backward)

    def _apply(self, t: float) -> None:
        for i, chip in enumerate(self._chips):
            chip.set_progress(local_progress(t, i))
        self.update()                       # 阴影跟着圆钮一起长

    def _on_anim_value(self, value) -> None:
        try:
            self._apply(float(value))
        except (TypeError, ValueError):
            pass

    def _on_anim_finished(self) -> None:
        if self._anim.direction() == QVariantAnimation.Direction.Backward:
            self.hide()

    # ---------------------------------------------------------------- 画与遮罩

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        """每颗圆钮底下一层软阴影（圆钮本身自己画）。没开桌面合成（Win7 经典主题）时不画。"""
        if not paint.composition_enabled():
            return
        p = QPainter(self)
        try:
            for chip in self._chips:
                if chip.progress() <= 0.0:
                    continue
                circle = chip.painted_circle().translated(chip.x(), chip.y())
                p.setOpacity(chip.progress())
                paint.paint_soft_shadow(
                    p, lambda g, r=circle: _disc(r, g), spread=T.px(SHADOW_SPREAD_PX), dy=T.px(SHADOW_DY_PX))
        finally:
            p.end()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._sync_mask()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._sync_mask()

    def _sync_mask(self) -> None:
        """没开桌面合成时透明的地方会变黑：只留四个圆本身（同眼睛的圆形遮罩那条）。
        眼睛不在这扇窗里，所以遮罩之外仍然点得着它。"""
        if paint.composition_enabled():
            if not self.mask().isEmpty():
                self.clearMask()
            return
        region = QRegion()
        for chip in self._chips:
            region = region.united(paint.circle_mask(chip.geometry()))
        self.setMask(region)

    # ---------------------------------------------------------------- 内部

    def _pick(self, key: str) -> None:
        self.hide()
        self.picked.emit(key)

    def _sync_leave_timer(self) -> None:
        if self.isHidden() or self._over_eye or self._over_menu:
            self._leave_timer.stop()
        elif not self._leave_timer.isActive():
            self._leave_timer.start()

    def _on_leave_timeout(self) -> None:
        if self.isHidden() or self._over_eye or self._over_menu:
            return
        app = QApplication.instance()
        if app is not None and (app.activePopupWidget() is not None
                                or app.activeModalWidget() is not None):
            # 人从圆钮上点开了菜单或对话框：这一层不能先没了，再等一轮
            self._leave_timer.start()
            return
        self.hide()

    def _watch_outside(self, on: bool) -> None:
        """只在圆钮露着的时候盯着「点了别处」。收起就摘掉——常驻的应用级过滤器要不得。"""
        app = QApplication.instance()
        if app is None or on == self._filtering:
            return
        if on:
            app.installEventFilter(self)
        else:
            app.removeEventFilter(self)
        self._filtering = on

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt 的名字
        if event.type() != QEvent.Type.MouseButtonPress or not self.isVisible():
            return False
        app = QApplication.instance()
        if app is not None and (app.activePopupWidget() is not None
                                or app.activeModalWidget() is not None):
            # 人从圆钮上点开了菜单或对话框，这一层不能先没了
            return False
        if not isinstance(obj, QWidget):
            # **真鼠标按下时第一个收到事件的是 QWidgetWindow（QWindow，不是 QWidget）**。
            # 照着它判的话「点在圆钮上」会被当成「点了别处」，按下那一刻就没了，松手时那颗按钮
            # 已经不在，clicked 永远不发——而 `btn.click()` 写的用例照样全绿（它不经过应用级过滤器）。
            # 这一下等会儿还会以 QWidget 的身份再来一趟，到那时再判（2026-09-23 复核实跑逮到）。
            return False
        # 看这一下落在哪扇窗上（D11）。小浮层也是眼睛名下的窗，顺着爹往上找会一路
        # 找到眼睛——点小浮层就被当成了点眼睛，永远收不掉
        top = obj.window()
        if top is self or (self._eye is not None and top is self._eye):
            return False
        self.hide()
        return False        # 不吃掉这一下：人点的是下面那个控件，该照常生效
