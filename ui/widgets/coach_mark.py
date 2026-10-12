"""新手引导的气泡：一只小眼睛 + 一句话 +「N / M」+「跳过」「下一步」（2026-10-11 用户点名要的新手引导）。

定位
- 只管**长什么样、摆在哪**。文案由 `bll/onboarding/tour.py` 读（界面与明言AI 的 `app_guide` 工具同一份）；
  什么时候冒、指着谁由壳层的 `activity/tour_controller.py` 定——它只建一只 `CoachMark`，逐步
  `set_step` + `point_at`；锚点靠页面上 `mark_anchor(widget, 名)` 打的记号（`tourAnchor` 属性）、
  `find_anchor(页面, 名)` 找回来。锚名与 `config/prompt_tour.md` 里写的一致。
- 它是主窗口名下的一扇小窗：`Tool | 无边框 | 不抢焦点` + 显示时不激活（`show_quietly`）。
  **不是 Popup**（会抓走键盘，人就点不了它指着的那个控件了）；**不置顶**（主窗口名下的工具窗本来就浮在
  主窗口上面，置顶会盖住别的程序）；**不半透明**（Win7 没开桌面合成时透明的地方会变黑，见 `eye_dock`
  文件头 D5）——圆角照小窗那一种**切**出来（`window_corners.round_corners`，showEvent / resizeEvent 各切一次）。
- **不装应用级事件过滤器**：气泡冒着的时候人照样能点它指着的那个控件；点别处不收。收它只有三条路：
  「跳过」「下一步 / 知道了」、Esc。两颗键不要焦点也点得动（`eye_bubbles` 的圆钮就是这么活的：NoFocus）。
- Esc：气泡自己收不到键盘（不抢焦点），所以 Esc 挂在**主窗口**上（`QShortcut`，WindowShortcut，
  只在气泡露着时开着）——人正对着主窗口看引导，按 Esc 就是要跳过。气泡自己也接 keyPressEvent（用例直接发键）。
  代价说在明处：引导冒着的那几秒，主窗口里别处的 Esc（待办栏那一行的取消）被它接走；引导一收就还回去。

摆位（全是 `eye_geometry` 的纯算术，按**那块屏幕的可用区**钳位，与眼睛一族同一份判据）
- 锚点窄的（宽不过 `_SMALL_W`：侧栏项、按钮、下拉）摆在它**旁边**（先右后左，`beside`），竖向居中；
  宽的（网格、框、输入框）摆在它**头上**，头上放不下摆脚下（`above_or_below`）。
- 指向锚点那一侧画一枚小三角（`paintEvent`，强调色，画在卡片里、尖朝着锚点），顺着锚点的中心挪；
  钳位之后三角仍指着锚点。三角那一侧多留 `TIP_PX` 的边，所以换一侧气泡的大小会变——先定侧、再量大小、
  再摆（同一对侧之间大小相同，量一次就够）。
- `point_at(None)` = 居中压在主窗口上（认门的第一步与认不出锚点的那几步）。
- `reposition()` 按上一次的参数再摆一遍（主窗口挪了、侧栏展开了、字号换了，壳层调它）。

铁律 12：键上只有名字（`BTN_NEXT` / `BTN_SKIP` / `BTN_DONE`，写在 bll 那一份里），没有悬停。
铁律 5：眼睛与三角是画出来的界面元素；文案里一个图形字符都没有（文案在 md 里，`test_no_stale_page_names` 扫它）。
眼睛的蓝只在 `eye_paint` 里取——本文件一个 `eye.*` 字面量都不写（`tests/test_single_accent.py` 扫着）。
Win7：只用 Qt5.15 与 Qt6 都有的 API；`QShortcut` 从 QtGui 取（垫片转发）。
测试 `tests/test_coach_mark_offscreen.py`。
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, QRect, Qt, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPolygonF, QShortcut
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from bll.onboarding.tour import BTN_DONE, BTN_NEXT, BTN_SKIP
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets import eye_geometry as geo
from ui.widgets import eye_paint as paint
from ui.widgets.eye_assistant import show_quietly as _show_quietly
from ui.widgets.window_corners import round_corners

#: 页面上给控件打的记号：`widget.setProperty(TOUR_ANCHOR_PROP, 锚名)`
TOUR_ANCHOR_PROP = "tourAnchor"

#: 气泡的窗口标志：工具窗（不进任务栏）、无边框、不抢焦点。不置顶、不是 Popup（文件头）
MARK_FLAGS = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
              | Qt.WindowType.WindowDoesNotAcceptFocus)

#: 文案最宽、眼睛直径、内边距、三角高、气泡离锚点的空、离屏幕边的空（像素，随字号缩放前）
TEXT_MAX_W = 360
MASCOT_PX = 36
PAD_PX = 14
TIP_PX = 8
GAP_PX = 10
EDGE_PX = 8
#: 圆角半径——**不过 `T.px`**：base.qss 里 `#coachMark` 的 `border-radius: 10px` 不随字号缩放，
#: 遮罩切得比它大，QSS 画的那 1 像素边在四个角上就被裁掉（同 `eye_dock.CORNER_RADIUS`）
CORNER_RADIUS = 10
#: 锚点不比这个宽就摆在它旁边（侧栏项、按钮、下拉），更宽的摆在头上 / 脚下
_SMALL_W = 240
#: 三角离气泡的角至少多远（别画到圆角上）
_TIP_INSET = 20
#: 三角在哪一侧的四种写法；空串 = 没有三角（居中压在主窗口上那一种）
_SIDES = ("left", "right", "top", "bottom")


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
        # QSS 的底色与 1 像素边由 QStyle 铺（不透明，文件头）
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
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
        self.update()

    def _set_side(self, side: str) -> None:
        side = side if side in _SIDES else ""
        if side != self._side:
            self._side = side
        self._relayout()

    def _apply_margins(self) -> None:
        """内边距：四边各 `PAD_PX` 加 1 像素边；三角那一侧再加 `TIP_PX`。"""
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

    # ---------------------------------------------------------------- 画与圆角

    def paintEvent(self, event) -> None:  # noqa: N802
        """底与 1 像素边是 QSS 铺的（WA_StyledBackground）；这里只画指向锚点的那枚小三角。"""
        super().paintEvent(event)
        if not self._side:
            return
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(Qt.PenStyle.NoPen)
            try:
                p.setBrush(QColor(T.token("accent.primary")))
            except (KeyError, AttributeError):
                p.setBrush(QColor("#8b94a6"))
            p.drawPolygon(self._tip_polygon())
        finally:
            p.end()

    def _tip_polygon(self) -> QPolygonF:
        """三角：尖贴着气泡那条边、底在卡片里 `TIP_PX` 远，沿着边挪到 `_tip_at`。"""
        h = float(T.px(TIP_PX))
        half = h * 0.9
        at = float(self._tip_at)
        w, hh = float(self.width()), float(self.height())
        if self._side == "left":
            pts = [QPointF(1.0, at), QPointF(1.0 + h, at - half), QPointF(1.0 + h, at + half)]
        elif self._side == "right":
            pts = [QPointF(w - 1.0, at), QPointF(w - 1.0 - h, at - half), QPointF(w - 1.0 - h, at + half)]
        elif self._side == "top":
            pts = [QPointF(at, 1.0), QPointF(at - half, 1.0 + h), QPointF(at + half, 1.0 + h)]
        else:
            pts = [QPointF(at, hh - 1.0), QPointF(at - half, hh - 1.0 - h), QPointF(at + half, hh - 1.0 - h)]
        return QPolygonF(pts)

    def _apply_corners(self) -> None:
        """藏着的时候不切：`winId()` 会提前把原生窗建出来，而 showEvent 反正会再切一次（同 `eye_dock`）。"""
        if self.isHidden():
            return
        round_corners(self, CORNER_RADIUS)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._apply_corners()
        if self._esc is not None:
            self._esc.setEnabled(True)

    def hideEvent(self, event) -> None:  # noqa: N802
        if self._esc is not None:
            self._esc.setEnabled(False)
        super().hideEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        # 遮罩是按此刻的大小切的，窗变了它不跟着变（换一步文案长短不一）
        self._apply_corners()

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
