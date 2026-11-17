"""工作区右下角浮着的返回圆钮（2026-10-12 用户：「返回键需要做的大而显眼，且远离左侧边栏」，选的是
「工作区右下角浮着的大圆钮」）。

原先那颗「返回」在标题栏最左边：小、灰字、没底色，而且侧栏一展开（盖在内容列上的那一层，220 宽）正好把它整颗
盖住——人刚在侧栏上点完一页、往右一挪想点返回，得等侧栏收回去。现在它是一枚实心主色圆钮，浮在工作区（AI 半屏开着时是
左边那一格，明言AI 占满时是对话那一格）的右下角，离侧栏最远。

几条口径：
- **画出来的**（QPainter）：圆底 `accent.primary`，箭头 `text.inverse`，走 `arrow_marks.paint_chevron`——铁律 5，
  界面元素不是文字。底下一圈淡阴影也是自己画的几道半透明圆（不用 `QGraphicsDropShadowEffect`：它每帧离屏重绘整颗，
  Win7 没合成时还发黑边）。颜色每次画现取主题，换主题不用另通知。
- **没有可回的就藏起来**（`set_available(False)`）：一颗灰着的大圆钮压在内容上只是挡东西；有得回才露出来。
  判据不在这里，在壳层 `_sync_chrome_state`（原先那颗键灰不灰的同一条判据）。
- 悬停与读屏名就是名字「返回」（`tips.name_tip`，只有图形的键悬停只许名字，铁律 12）。
- 点中判圆不判方框（`hitButton`）：四个角是透明的，点在角上等于点在底下那一页。
- 不接按下的波纹（`press_feedback.EXCLUDED` 认 objectName `contentBack`，用户 2026-09-26 点名返回键不要），
  按下时箭头往下沉 `press_offset`、底色压暗一档。
- 不抢焦点（`NoFocus`）：键盘上 Alt+左 是同一个动作。
- 位置由壳层摆（`MainWindow._place_back_fab`）：它只管自己多大、怎么画。
- **让开当前页右下角的键**（2026-11-16 用户：「权限管理右下角的按键和返回键重叠了」）：同病的还有整理页右栏的
  「存进本单 / 存进指定云文件夹」、报价页「存成报价文件」、外协管理「外协可见…」。不一页一页补 `back_fab_lift`，
  壳层摆的时候按 `obstacles` 找出圆钮底下露着的键 / 下拉 / 输入框，`clear_top` 往上挪到它们上面；页里切页签、
  键挪了藏了，`ObstacleWatch` 与壳层接的 `currentChanged` 再摆一次。表格、文本框这种大块的不算（圆钮浮在它们的
  角上本来就是这么设计的），滚动区里的不算（会跟着滚，摆了也不准）。

纯界面，零 IO。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractScrollArea,
    QAbstractSpinBox,
    QComboBox,
    QLineEdit,
    QWidget,
)

from bll.widgets.theme import T
from ui.widgets.arrow_marks import paint_chevron
from ui.widgets.line_icons import token_color
from ui.widgets.press_feedback import press_offset
from ui.widgets.tips import name_tip

#: 圆的直径（缩放前）。比标题栏里的图标键（36）大一大圈：用户要「大而显眼」
DIAMETER = 56
#: 圆外留给阴影的那一圈（缩放前），控件比圆大这么多
SHADOW = 6
#: 离工作区右边、下边多远（缩放前；壳层摆的时候用）
MARGIN = 24
#: 名字（悬停与读屏名）
NAME = "返回"
#: 让开底下的键时，圆钮（连阴影那一圈）与键之间留多少（缩放前）
CLEAR_GAP = 4
#: 圆钮要让开的控件：能点、能填的那几种
OBSTACLE_KINDS = (QAbstractButton, QComboBox, QLineEdit, QAbstractSpinBox)


def obstacles(page: QWidget | None, target: QWidget, area: QRect, skip: QWidget | None = None) -> list:
    """`page` 里此刻露着、落进 `area`（`target` 坐标）的键 / 下拉 / 输入框：[(控件, target 坐标的矩形)]。

    不算的：藏着的、`skip`（圆钮自己）、不在 `target` 那扇窗里的（页面被拎到单独的窗口、或控件被眼睛小窗借走）、
    长在滚动区里的（`QAbstractScrollArea` 的子孙：会跟着滚）、下拉里面那个输入框（算外面那颗下拉就够了）。
    """
    if page is None:
        return []
    try:
        window = target.window()
        if page.window() is not window:
            return []
        found = []
        for w in page.findChildren(QWidget):
            if w is skip or not isinstance(w, OBSTACLE_KINDS) or not w.isVisible():
                continue
            if w.window() is not window or _scrolls(w, page):
                continue
            r = QRect(w.mapTo(target, w.rect().topLeft()), w.size())
            if r.intersects(area):
                found.append((w, r))
        return found
    except RuntimeError:            # 页面正在拆
        return []


def _scrolls(widget: QWidget, page: QWidget) -> bool:
    a = widget.parentWidget()
    while a is not None and a is not page:
        if isinstance(a, (QAbstractScrollArea, QComboBox, QAbstractSpinBox)):
            return True
        a = a.parentWidget()
    return False


def clear_top(fab: QRect, blocks: list, gap: int, ceiling: int) -> int:
    """圆钮（矩形 `fab`）往上挪到不压着 `blocks` 里任何一块为止，返回新的上沿；顶到 `ceiling` 就停在那儿。

    一次挪到压着的那几块最高那块的上面，挪完再看一遍（上面可能还摞着一颗键）。纯算术，离屏可测。
    """
    r = QRect(fab)
    for _ in range(len(blocks) + 1):
        hit = [b for b in blocks if b.intersects(r)]
        if not hit:
            break
        r.moveBottom(min(b.top() for b in hit) - gap - 1)
        if r.top() <= ceiling:
            r.moveTop(ceiling)
            break
    return r.top()


class BackFab(QAbstractButton):
    """返回圆钮。`clicked` 由壳层接到 `_on_back`。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("contentBack")              # press_feedback.EXCLUDED 认这个名字
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        name_tip(self, NAME)
        side = T.px(DIAMETER + SHADOW * 2)
        self.setFixedSize(side, side)
        self._hover = False
        self.set_available(False)

    # ---- 状态 ----

    def set_available(self, available: bool) -> None:
        """有没有可回的：有就露出来（并浮到最上面），没有就藏起来。"""
        available = bool(available)
        self.setEnabled(available)
        self.setVisible(available)
        if available:
            self.raise_()

    def circle_rect(self) -> QRectF:
        """圆本身（控件坐标）。"""
        pad = T.px(SHADOW)
        d = T.px(DIAMETER)
        return QRectF(pad, pad - T.px(1), d, d)

    def hitButton(self, pos) -> bool:  # noqa: N802
        r = self.circle_rect()
        c = r.center()
        dx, dy = pos.x() - c.x(), pos.y() - c.y()
        return dx * dx + dy * dy <= (r.width() / 2.0) ** 2

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    # ---- 画 ----

    def fill_color(self) -> QColor:
        """圆底此刻的颜色（悬停提亮一点、按下压暗一点）。"""
        base = token_color("accent.primary")
        if self.isDown():
            return base.darker(115)
        if self._hover:
            return base.lighter(110)
        return base

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            circle = self.circle_rect()
            # 阴影：往下错一点的几道半透明圆，越外越淡
            shadow = QColor(0, 0, 0)
            for i, alpha in enumerate((26, 16, 8)):
                grow = T.px(1) * (i + 1)
                ring = circle.adjusted(-grow, -grow + T.px(2), grow, grow + T.px(2))
                shadow.setAlpha(alpha)
                painter.setBrush(shadow)
                painter.drawEllipse(ring)
            path = QPainterPath()
            path.addEllipse(circle)
            painter.fillPath(path, self.fill_color())
            painter.translate(0, press_offset(self))
            d = circle.width()
            box = QRectF(0, 0, d * 0.22, d * 0.36)
            # 折线箭头的视觉重心偏右，往左挪一点才像居中
            box.moveCenter(QPointF(circle.center().x() - d * 0.03, circle.center().y()))
            paint_chevron(painter, box, "left", token_color("text.inverse"), max(2.0, d * 0.07))
        finally:
            painter.end()


class GeometryWatch(QObject):
    """几个控件大小、位置、显隐一变就调一次 `callback`（壳层拿它跟着工作区 / 对话那一格重摆返回圆钮——
    开合 AI 栏走的是 `setSizes`，不发 `splitterMoved`，布局又是排队生效的，当场量到的是旧尺寸）。"""

    _KINDS = None

    def __init__(self, widgets, callback, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._callback = callback
        if GeometryWatch._KINDS is None:
            GeometryWatch._KINDS = frozenset({QEvent.Type.Resize, QEvent.Type.Move,
                                              QEvent.Type.Show, QEvent.Type.Hide})
        for w in widgets:
            if w is not None:
                w.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        try:
            if event.type() in GeometryWatch._KINDS:
                self._callback()
        except Exception:  # noqa: BLE001 - 过滤器里抛了，那个控件的每个事件都跟着坏
            pass
        return False


class ObstacleWatch(GeometryWatch):
    """盯着圆钮这一次让开的那几颗键：它们挪了、变了大小、藏了（页里切走了页签）就调 `callback` 再摆一次。
    每摆一次换一批（`watch`），上一批的过滤器摘掉。"""

    def __init__(self, callback, parent: QObject | None = None) -> None:
        super().__init__((), callback, parent)
        self._watched: list[QWidget] = []

    def watch(self, widgets) -> None:
        widgets = list(widgets)
        if widgets == self._watched:
            return
        for w in self._watched:
            try:
                w.removeEventFilter(self)
            except RuntimeError:        # 那颗键已经拆了
                pass
        self._watched = widgets
        for w in widgets:
            w.installEventFilter(self)
