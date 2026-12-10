"""新手引导的气泡：一只小眼睛 + 一句话 +「N / M」+「跳过」「下一步」（2026-10-11 用户点名要的新手引导）。

定位
- 只管**长什么样、摆在哪**。文案由 `bll/onboarding/tour.py` 读（界面与明言AI 的 `app_guide` 工具同一份）；
  什么时候冒、指着谁由壳层的 `activity/tour_controller.py` 定——它只建一只 `CoachMark`，逐步
  `set_step` + `point_at`；锚点靠页面上 `mark_anchor(widget, 名)` 打的记号（`tourAnchor` 属性）、
  `find_anchor(页面, 名)` 找回来。锚名与 `config/prompt_tour.md` 里写的一致。
- 它是主窗口名下的一扇小窗：`Tool | 无边框 | 不抢焦点` + 显示时不激活（`show_quietly`）。
  **不是 Popup**（会抓走键盘，人就点不了它指着的那个控件了）；**不置顶**（主窗口名下的工具窗本来就浮在
  主窗口上面，置顶会盖住别的程序）；**不半透明**（Win7 没开桌面合成时透明的地方会变黑，见 `eye_dock`
  文件头 D5）——窗形是**切**出来的（`window_corners.shaped_mask`：圆角本体 ∪ 伸出去的三角，
  showEvent / resizeEvent / 每次摆位之后各切一次）。
- **不装应用级事件过滤器**：气泡冒着的时候人照样能点它指着的那个控件；点别处不收。收它只有三条路：
  「跳过」「下一步 / 知道了」、Esc。两颗键不要焦点也点得动（`eye_bubbles` 的圆钮就是这么活的：NoFocus）。
- Esc：气泡自己收不到键盘（不抢焦点），所以 Esc 挂在**主窗口**上（`QShortcut`，WindowShortcut，
  只在气泡露着时开着）——人正对着主窗口看引导，按 Esc 就是要跳过。气泡自己也接 keyPressEvent（用例直接发键）。
  代价说在明处：引导冒着的那几秒，主窗口里别处的 Esc（待办栏那一行的取消）被它接走；引导一收就还回去。

**箭头伸出气泡、顶到锚点；锚点上一圈会呼吸的描边（2026-10-12 人性化改动第 6 条，用户「新手引导箭头看不清」）**
病根：原先的指针是画在气泡窗**里面**的 8px 实心小三角（底 14px、离边 1px），不跨过到锚点的 10px 间隙，锚点本身没有任何高亮。
现在：
- `TIP_PX` 8 → 14（底约 25px）、`_TIP_INSET` 20 → 24、`GAP_PX` 10 → 4（尖端离锚点边 4px）。气泡**本体**在三角那一侧
  内缩 `TIP_PX`（`body_rect`），三角住在那条带子里：尖在窗边、底在本体边；窗形 = 圆角本体 ∪ 三角（`_apply_shape`）。
- 底与边自己画（关掉 `WA_StyledBackground`，`base.qss` 里 `#coachMark` 的底 / 边 / 圆角三条删了）：本体 ∪ 三角填
  `bg.card`、描 1px `border.main`；三角再填 `accent.primary`、两条斜边 2px 描边。没开桌面合成时先不抗锯齿地把整个
  窗形铺满（同 `eye_bubbles`：遮罩里每个像素都得画上东西，不然是黑的）。
  代价：Win11 上这扇窗的圆角失去 DWM 的抗锯齿（与 Ctrl+K 在 Win10 上一样），接受。
- `_AnchorRing`：锚点上一圈 2px `accent.primary` 的圆角描边（父件 = 锚点的 `parentWidget()`，兄弟、随锚点走、
  侧栏锚点时就住在侧栏浮层里，不与 `_place_sidebar().raise_()` 打架），对鼠标透明、不铺底、每次露面 / 重摆 `raise_()`；
  呼吸 = `QVariantAnimation` 0 → 1 → 0 循环 1100ms InOutSine 驱动透明度 0.45 + 0.55·v，`hideEvent` 停表（转圈那条规矩）。
  **不走 QSS 的高亮属性**（QSS 边框会改控件几何、对自绘控件无效、还要整树重抛光）；**不让箭头本身呼吸**
  （每帧重切遮罩，Win7 吃不消）。谁戴环、什么时候摘由控制器定（眼睛与居中那几步没有环）。

摆位（全是 `eye_geometry` 的纯算术，按**那块屏幕的可用区**钳位，与眼睛一族同一份判据）
- 锚点窄的（宽不过 `_SMALL_W`：侧栏项、按钮、下拉）摆在它**旁边**（先右后左，`beside`），竖向居中；
  宽的（网格、框、输入框）摆在它**头上**，头上放不下摆脚下（`above_or_below`）。
- 三角沿着锚点的中心挪；钳位之后三角仍指着锚点。三角那一侧多留 `TIP_PX` 的边，所以换一侧气泡的大小会变
  ——先定侧、再量大小、再摆（同一对侧之间大小相同，量一次就够）。
- `point_at(None)` = 居中压在主窗口上（认门的第一步与认不出锚点的那几步），没有三角。
- `reposition()` 按上一次的参数再摆一遍（主窗口挪了、侧栏展开了、字号换了，壳层调它）。

铁律 12：键上只有名字（`BTN_NEXT` / `BTN_SKIP` / `BTN_DONE`，写在 bll 那一份里），没有悬停。
铁律 5：眼睛、三角、那圈描边都是画出来的界面元素；文案里一个图形字符都没有（文案在 md 里，`test_no_stale_page_names` 扫它）。
眼睛的蓝只在 `eye_paint` 里取——本文件一个 `eye.*` 字面量都不写（`tests/test_single_accent.py` 扫着）。
Win7：只用 Qt5.15 与 Qt6 都有的 API（`QRegion(QPolygon)`、`setMask`、`QPainter.setOpacity`、`QVariantAnimation`；
`QShortcut` 从 QtGui 取，垫片转发）。
测试 `tests/test_coach_mark_offscreen.py`。
"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QRect, QRectF, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPainterPath, QPen, QPolygonF, QShortcut
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from bll.onboarding.tour import BTN_DONE, BTN_NEXT, BTN_SKIP
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets import eye_geometry as geo
from ui.widgets import eye_paint as paint
from ui.widgets.eye_assistant import show_quietly as _show_quietly
from ui.widgets.line_icons import token_color
from ui.widgets.window_corners import shaped_mask

#: 页面上给控件打的记号：`widget.setProperty(TOUR_ANCHOR_PROP, 锚名)`
TOUR_ANCHOR_PROP = "tourAnchor"

#: 气泡的窗口标志：工具窗（不进任务栏）、无边框、不抢焦点。不置顶、不是 Popup（文件头）
MARK_FLAGS = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
              | Qt.WindowType.WindowDoesNotAcceptFocus)

#: 文案最宽、眼睛直径、内边距、三角高、气泡离锚点的空、离屏幕边的空（像素，随字号缩放前）
TEXT_MAX_W = 360
MASCOT_PX = 44
PAD_PX = 14
TIP_PX = 14
GAP_PX = 4
EDGE_PX = 8
#: 圆角半径——**不过 `T.px`**：与 Ctrl+K / 眼睛小窗那一种同一个数（同 `eye_dock.CORNER_RADIUS`）
CORNER_RADIUS = 10
#: 锚点不比这个宽就摆在它旁边（侧栏项、按钮、下拉），更宽的摆在头上 / 脚下
_SMALL_W = 240
#: 三角离气泡的角至少多远（别画到圆角上）
_TIP_INSET = 24
#: 三角在哪一侧的四种写法；空串 = 没有三角（居中压在主窗口上那一种）
_SIDES = ("left", "right", "top", "bottom")
#: 三角半底宽 = TIP_PX × 这个数（底约 25px）
_TIP_HALF = 0.9

#: 锚点描边：线宽、圆角、呼吸一轮多久（毫秒）、透明度的下限与摆幅
RING_PX = 2
RING_RADIUS = 8
RING_PERIOD_MS = 1100
RING_ALPHA_MIN = 0.45
RING_ALPHA_SWING = 0.55


def mark_anchor(widget, name: str):
    """给页面上的控件打引导锚名（只设一个动态属性，不动 objectName、不动它的字）。返回控件本身。"""
    widget.setProperty(TOUR_ANCHOR_PROP, str(name or ""))
    return widget


def find_anchor(root, name: str):
    """`root` 自己或它名下第一个打着这个锚名的控件；没有给 None。"""
    want = str(name or "")
    if root is None or not want:
        return None
    try:
        if root.property(TOUR_ANCHOR_PROP) == want:
            return root
        for w in root.findChildren(QWidget):
            if w.property(TOUR_ANCHOR_PROP) == want:
                return w
    except RuntimeError:
        return None
    return None


def _clamp(value: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, int(value)))


class _Mascot(QWidget):
    """气泡左边那只小眼睛：`eye_paint.paint_eye` 现画（颜色由它自己取），不接鼠标。"""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("tourMascot")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.refresh_metrics()

    def refresh_metrics(self) -> None:
        side = T.px(MASCOT_PX)
        if self.width() != side or self.height() != side:
            self.setFixedSize(side, side)

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        p = QPainter(self)
        try:
            r = min(self.width(), self.height()) / 2.0 - 1.0
            centre = QPointF(self.width() / 2.0, self.height() / 2.0)
            paint.paint_eye(p, centre, r, angle=0.6, offset=0.35)
        finally:
            p.end()


class _AnchorRing(QWidget):
    """锚点上那一圈会呼吸的描边：锚点的兄弟（父件 = 锚点的 `parentWidget()`），几何 = 锚点几何，
    对鼠标透明、不铺底；呼吸只改透明度，`hideEvent` 停表。谁戴、什么时候摘由控制器定。"""

    def __init__(self, anchor: QWidget) -> None:
        super().__init__(anchor.parentWidget())
        self.setObjectName("tourRing")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self._anchor = anchor
        self._v = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(0.0)
        self._anim.setKeyValueAt(0.5, 1.0)
        self._anim.setEndValue(0.0)
        self._anim.setDuration(RING_PERIOD_MS)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._anim.setLoopCount(-1)
        self._anim.valueChanged.connect(self._on_value)
        self.follow()

    def anchor(self) -> QWidget:
        return self._anchor

    def follow(self) -> None:
        """按锚点此刻的几何重摆、浮到它上面（锚点挪了、侧栏展开了、字号换了，控制器调它）。"""
        try:
            self.setGeometry(QRect(self._anchor.geometry()))
            self.raise_()
        except RuntimeError:
            pass

    def _on_value(self, value) -> None:
        try:
            self._v = float(value)
        except (TypeError, ValueError):
            return
        self.update()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.raise_()
        if self._anim.state() != QVariantAnimation.State.Running:
            self._anim.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._anim.stop()
        super().hideEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setOpacity(RING_ALPHA_MIN + RING_ALPHA_SWING * max(0.0, min(1.0, self._v)))
            pen = QPen(token_color("accent.primary"))
            pen.setWidthF(float(RING_PX))
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            inset = RING_PX / 2.0 + 1.0            # 2px 的环画在内侧、离边 1px，线不被裁
            r = QRectF(self.rect()).adjusted(inset, inset, -inset, -inset)
            radius = float(T.px(RING_RADIUS))
            p.drawRoundedRect(r, radius, radius)
        finally:
            p.end()


class CoachMark(QWidget):
    """一只气泡。壳层只建一只，逐步 `set_step` + `point_at`；关掉走 `hide()`。"""

    #: 「下一步」/「知道了」按了
    advance = Signal()
    #: 「跳过」按了，或 Esc
    skip = Signal()

    def __init__(self, owner: QWidget) -> None:
        super().__init__(owner, MARK_FLAGS)
        self.setObjectName("coachMark")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        # 底、边、三角自己画（不透明，文件头）：QSS 不铺底
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self._owner = owner
        #: 三角在哪一侧（`_SIDES` 之一或空串）与它沿着那条边的位置（气泡自己的坐标）
        self._side = ""
        self._tip_at = 0
        #: 上一次 `point_at` 的 (锚点矩形, 可用区)，`reposition` 按它再摆；没摆过是 None
        self._last = None

        col = QVBoxLayout(self)
        col.setSpacing(T.px(10))
        row = QHBoxLayout()
        row.setSpacing(T.px(10))
        self._mascot = _Mascot(self)
        row.addWidget(self._mascot, 0, Qt.AlignmentFlag.AlignTop)
        self._text = QLabel("")
        self._text.setObjectName("tourText")
        self._text.setWordWrap(True)
        self._text.setTextFormat(Qt.TextFormat.PlainText)
        self._text.setMaximumWidth(T.px(TEXT_MAX_W))
        self._text.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        row.addWidget(self._text, 1)
        col.addLayout(row)

        foot = QHBoxLayout()
        foot.setSpacing(T.px(8))
        self._step = QLabel("")
        self._step.setObjectName("tourStep")
        foot.addWidget(self._step)
        foot.addStretch(1)
        self._skip = QPushButton(BTN_SKIP)
        self._skip.setObjectName("tourSecondary")
        set_btn_role(self._skip, "ghost")
        self._skip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._skip.clicked.connect(self._on_skip)
        foot.addWidget(self._skip)
        self._next = QPushButton(BTN_NEXT)
        self._next.setObjectName("tourPrimary")
        set_btn_role(self._next, "primary")
        self._next.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._next.clicked.connect(self._on_advance)
        foot.addWidget(self._next)
        col.addLayout(foot)
        wire_button_cursors(self)

        # Esc 挂在主窗口上（文件头）：只在气泡露着时开着
        self._esc = None
        if owner is not None:
            self._esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), owner)
            self._esc.setContext(Qt.ShortcutContext.WindowShortcut)
            self._esc.setEnabled(False)
            self._esc.activated.connect(self._on_skip)

        self._apply_margins()
        self.hide()

    # ---------------------------------------------------------------- 对外

    def set_step(self, text: str, index: int, total: int, last: bool) -> None:
        """换一步的内容：文案、「第几步 / 共几步」（`index` 从 0 起）、最后一步键上写「知道了」。
        露着的时候顺手按上一次的锚点重摆（大小变了）。"""
        self._text.setText(str(text or ""))
        try:
            n, m = int(index) + 1, max(1, int(total))
        except (TypeError, ValueError):
            n, m = 1, 1
        self._step.setText(f"{n} / {m}")
        self._next.setText(BTN_DONE if last else BTN_NEXT)
        self._relayout()
        if not self.isHidden():
            self.reposition()

    def point_at(self, target, area=None) -> None:
        """摆到锚点旁边 / 头上并把三角指过去。`target` 是**屏幕坐标**的 QRect，None = 居中压在主窗口上；
        `area` 是可用区（QRect），不给就按锚点（或主窗口）所在的那块屏幕算。"""
        rect = QRect(target) if target is not None else None
        if rect is not None and rect.isEmpty():
            rect = None
        self._last = (rect, QRect(area) if area is not None else None)
        self._place()

    def reposition(self) -> None:
        """按上一次 `point_at` 的参数再摆一遍（主窗口挪了、侧栏展开了、字号换了）。没摆过什么都不做。"""
        if self._last is not None:
            self._place()

    def show_quietly(self) -> None:
        """露面但不抢活动窗口（人正在主窗口上，焦点留在那儿）。"""
        _show_quietly(self)
        self.raise_()

    # ---------------------------------------------------------------- 摆位

    def _owner_rect(self) -> QRect:
        """主窗口此刻在屏幕上占的矩形（含窗框）；没有主窗口就按主屏可用区。"""
        own = self._owner
        if own is not None:
            try:
                r = QRect(own.frameGeometry())
                if not r.isEmpty():
                    return r
            except RuntimeError:
                pass
        scr = geo.pick_area(geo.live_screens(), "")
        return QRect(scr[1]) if scr else QRect(0, 0, 1280, 720)

    def _area_for(self, at: QPoint) -> QRect:
        scr = geo.pick_area(geo.live_screens(), "", at)
        if scr:
            return QRect(scr[1])
        return QRect(at.x() - 640, at.y() - 360, 1280, 720)

    def _place(self) -> None:
        target, area = self._last if self._last is not None else (None, None)
        gap, pad = T.px(GAP_PX), T.px(EDGE_PX)
        if target is None:
            own = self._owner_rect()
            if area is None:
                area = self._area_for(own.center())
            self._set_side("")
            size = self.size()
            x = own.x() + (own.width() - size.width()) // 2
            y = own.y() + (own.height() - size.height()) // 2
            self.move(geo.clamp_pos(area, size, x, y, pad))
            self._apply_shape()
            self.update()
            return
        if area is None:
            area = self._area_for(target.center())
        inset = T.px(_TIP_INSET)
        if target.width() <= T.px(_SMALL_W):
            # 窄的锚点（侧栏项、按钮、下拉）：摆在旁边。`beside` 回的 tail 就是三角该在的那一侧
            # （贴在锚点右侧 = 三角在气泡左边）；先按「左」量一次大小，侧换了大小不变，不用再量
            self._set_side("left")
            pos, tail = geo.beside(area, target, self.size(), gap, pad)
            if tail != self._side:
                self._set_side(tail if tail in _SIDES else "left")
                pos, _tail = geo.beside(area, target, self.size(), gap, pad)
            self._tip_at = _clamp(target.center().y() - pos.y(), inset, self.height() - inset)
        else:
            # 宽的锚点：头上，放不下脚下。摆在头上 = 三角在气泡底边
            self._set_side("bottom")
            pos = geo.above_or_below(area, target, self.size(), gap, pad)
            side = "bottom" if pos.y() + self.height() <= target.y() else "top"
            if side != self._side:
                self._set_side(side)
                pos = geo.above_or_below(area, target, self.size(), gap, pad)
            self._tip_at = _clamp(target.center().x() - pos.x(), inset, self.width() - inset)
        self.move(pos)
        # 尖的位置变了不一定 resize：每次摆完都重切一次窗形
        self._apply_shape()
        self.update()

    def _set_side(self, side: str) -> None:
        side = side if side in _SIDES else ""
        if side != self._side:
            self._side = side
        self._relayout()

    def _apply_margins(self) -> None:
        """内边距：四边各 `PAD_PX` 加 1 像素边；三角那一侧再加 `TIP_PX`（本体在那一侧内缩，三角住在那条带子里）。"""
        pad = T.px(PAD_PX) + 1
        tip = T.px(TIP_PX)
        left = pad + (tip if self._side == "left" else 0)
        top = pad + (tip if self._side == "top" else 0)
        right = pad + (tip if self._side == "right" else 0)
        bottom = pad + (tip if self._side == "bottom" else 0)
        self.layout().setContentsMargins(left, top, right, bottom)

    def _relayout(self) -> None:
        """边距、字号换了：当场按新的内容量大小、改大小（摆位要用的是此刻的大小，不能等排队的 LayoutRequest）。"""
        self._mascot.refresh_metrics()
        self._text.setMaximumWidth(T.px(TEXT_MAX_W))
        self._apply_margins()
        lay = self.layout()
        lay.activate()
        hint = lay.sizeHint()
        if lay.hasHeightForWidth():
            # 折行的文案：按量出来的宽再问一次高（QLabel 的 sizeHint 与 heightForWidth 偶尔差一像素，
            # 取大的那一个，最后一行不被裁掉）
            hint.setHeight(max(hint.height(), lay.totalHeightForWidth(hint.width())))
        if hint.isValid() and hint != self.size():
            self.resize(hint)

    # ---------------------------------------------------------------- 画与窗形

    def body_rect(self) -> QRect:
        """气泡本体（圆角卡片）占哪一块：整扇窗去掉三角那一侧 `TIP_PX` 的带子。"""
        r = QRect(self.rect())
        tip = T.px(TIP_PX)
        if self._side == "left":
            r.adjust(tip, 0, 0, 0)
        elif self._side == "right":
            r.adjust(0, 0, -tip, 0)
        elif self._side == "top":
            r.adjust(0, tip, 0, 0)
        elif self._side == "bottom":
            r.adjust(0, 0, 0, -tip)
        return r

    def tip_polygon(self) -> QPolygonF:
        """三角：尖在窗边、底在本体边（`TIP_PX` 远），沿着边挪到 `_tip_at`。没有三角给空多边形。"""
        if not self._side:
            return QPolygonF()
        h = float(T.px(TIP_PX))
        half = h * _TIP_HALF
        at = float(self._tip_at)
        w, hh = float(self.width()), float(self.height())
        if self._side == "left":
            pts = [QPointF(0.0, at), QPointF(h, at - half), QPointF(h, at + half)]
        elif self._side == "right":
            pts = [QPointF(w, at), QPointF(w - h, at - half), QPointF(w - h, at + half)]
        elif self._side == "top":
            pts = [QPointF(at, 0.0), QPointF(at - half, h), QPointF(at + half, h)]
        else:
            pts = [QPointF(at, hh), QPointF(at - half, hh - h), QPointF(at + half, hh - h)]
        return QPolygonF(pts)

    def _shape_path(self) -> QPainterPath:
        """本体 ∪ 三角的轮廓（画底与边用）。"""
        path = QPainterPath()
        body = QRectF(self.body_rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path.addRoundedRect(body, float(CORNER_RADIUS), float(CORNER_RADIUS))
        tri = self.tip_polygon()
        if not tri.isEmpty():
            tp = QPainterPath()
            tp.addPolygon(tri)
            tp.closeSubpath()
            path = path.united(tp)
        return path

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        """底、1 像素边、三角都自己画（QSS 不再铺底）：本体 ∪ 三角填 `bg.card`、描 `border.main`，三角填强调色。"""
        p = QPainter(self)
        try:
            card = token_color("bg.card")
            path = self._shape_path()
            if not paint.composition_enabled():
                # 遮罩里的每个像素都得画上东西，不然是黑的：先不抗锯齿地铺满整个窗形
                p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
                p.fillPath(path, card)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(QPen(token_color("border.main"), 1.0))
            p.setBrush(card)
            p.drawPath(path)
            tri = self.tip_polygon()
            if tri.isEmpty():
                return
            accent = QColor(token_color("accent.primary"))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(accent)
            p.drawPolygon(tri)
            # 两条斜边描 2px（底边贴着本体，不描——描了就是一道横在卡片边上的线）
            pen = QPen(accent)
            pen.setWidthF(2.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            apex, a, b = tri.at(0), tri.at(1), tri.at(2)
            p.drawLine(a, apex)
            p.drawLine(apex, b)
        finally:
            p.end()

    def _apply_shape(self) -> None:
        """切窗形（圆角本体 ∪ 三角）。藏着的时候不切：`winId()` 会提前把原生窗建出来，而 showEvent 反正会再切一次。"""
        if self.isHidden():
            return
        try:
            self.setMask(shaped_mask(self.body_rect(), CORNER_RADIUS, self.tip_polygon()))
        except RuntimeError:
            return

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._apply_shape()
        if self._esc is not None:
            self._esc.setEnabled(True)

    def hideEvent(self, event) -> None:  # noqa: N802
        if self._esc is not None:
            self._esc.setEnabled(False)
        super().hideEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        # 遮罩是按此刻的大小切的，窗变了它不跟着变（换一步文案长短不一）
        self._apply_shape()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            event.accept()
            self._on_skip()
            return
        super().keyPressEvent(event)

    # ---------------------------------------------------------------- 内部

    def _on_advance(self) -> None:
        self.advance.emit()

    def _on_skip(self) -> None:
        self.skip.emit()
