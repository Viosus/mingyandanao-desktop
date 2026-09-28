"""拖页签时屏幕上的两样东西：落点那块半透明底（`DropIndicator`）与跟着光标走的影子（`TabDragGhost`）
（2026-09-28 用户：「虽然有了标签页，但是没法拖拽标签页进行左右分页或者客户端多开」）。

拖的手势本身在 `ui/widgets/tab_strip.py`（按住页签的鼠标抓取，不用 QDrag，理由在那边文件头）；
拖到哪儿算什么（左半 / 右半分屏、放回页签条调顺序、拖出主窗口开到单独的窗口）由壳层判，
壳层按 `TabStrip.drag_*` 那几个信号把这两样摆出来、收回去。本模块一件业务都不做。

**一个字都不写**（2026-09-28 用户第 4 条「提示全部删掉」+ 铁律 5）：落点只用一块画出来的
半透明强调色 + 2px 描边说「松手落在这儿」，落不下的地方什么都不摆（光标换成禁止，由页签那排管）。
两样都没有 tooltip、没有读屏名、没有窗口标题；颜色画的时候现取（`T.token`），换主题不用重建
——同 `arrow_marks` 那条：缓存下来的颜色不会跟着 QSS 变。

**DropIndicator 是主窗口正文里的一个子控件**（壳层建在正文 `contentBody` 名下——明言AI 占满工作区时
工作区是藏着的，中间那一段照样要摆得出落点）：子控件画半透明没有任何问题
（它画在父窗口的底上，不需要窗口合成器），对鼠标透明（`WA_TransparentForMouseEvents`），
露出来时 `raise_()` 到最上面。`show_rect` 给父控件坐标里的一块，`half_rect` 算左半 / 右半。
**两种样子**（2026-09-28 第三波补充拍板：工作区左 35% / 右 35% 分屏、中间 30% 开到单独的窗口——
主窗口最大化、只有一块屏时「拖到窗口外」够不着，中间那一段就是拖出窗口的路）：半边 = 半透明底铺满
那一半；窗口轮廓 = 工作区正中一扇小窗的轮廓（`window_rect`），顶上一道实一些的「标题栏」、里面几乎透明，
与半边一眼分得开。都没有字。

**TabDragGhost 是一扇顶层小窗、单例、只藏不删**（同 `discard_zones.DiscardZones`）：
- 拖出主窗口之外它还得看得见，所以不能是主窗口的子控件；
- **不透明**（不开 `WA_TranslucentBackground`）：Win7 Basic 主题下没有合成器，半透明的顶层窗
  要么全黑要么不画；
- `Tool | 无边框 | 置顶 | WindowTransparentForInput | WindowDoesNotAcceptFocus` +
  `WA_ShowWithoutActivating`：它从不抢焦点、鼠标穿过去（拖的时候鼠标抓在页签上，影子只是看的）；
- 画的是被拖那颗签的样子（`btn.grab()`），拖出窗口外时再加一张页面缩略图（壳层在起拖那一刻
  `page.grab()` 一次、之后只开关不重抓）；离光标右下 `GHOST_OFFSET`，贴到屏幕边上就翻到光标另一侧
  ——它永远不压在光标底下；
- 只藏不删：反复 deleteLater 再重建顶层窗，Qt5 上退出时容易撞析构竞争；会话收尾 conftest 的
  `_close_qt_windows_before_exit` 会把它收掉，所以 `instance()` 认得「底下的 C++ 对象已经没了」、
  没了就重建一扇。
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from bll.widgets.theme import RADIUS, T
from ui.widgets.line_icons import token_color

#: 落点那块底的不透明度（0–255）：看得出「这一半会被占」，又盖不死底下那一页
FILL_ALPHA = 46
#: 落点描边宽（字号 1.0 时的基准，至少 2 个像素）
BORDER_W = 2
#: 左右两半之间留的缝（字号 1.0 时的基准；与两格之间那道分隔条一样宽）
HALF_GAP = 8
#: 影子离光标多远（往右、往下；字号 1.0 时的基准）
GHOST_OFFSET = (12, 16)
#: 影子上那张页面缩略图最大多宽 / 多高（字号 1.0 时的基准）
THUMB_MAX_W = 240
THUMB_MAX_H = 150
#: 影子四周留白（字号 1.0 时的基准）
GHOST_PAD = 4
#: 落点的两种样子：半边（左 / 右分屏：半透明底 + 描边铺满那一半）与窗口轮廓（工作区中间那一段：
#: 开到单独的窗口——居中一个小窗口的轮廓，顶上一道实一些的「标题栏」，里面几乎透明）
STYLE_HALF = "half"
STYLE_WINDOW = "window"
#: 窗口轮廓顶上那一道多高（字号 1.0 时的基准）与它的不透明度；轮廓里面那块底的不透明度
WINDOW_BAND_H = 14
WINDOW_BAND_ALPHA = 130
WINDOW_FILL_ALPHA = 16
#: 窗口轮廓的高宽比（横着的一扇窗）
WINDOW_ASPECT = 0.72

_GHOST = None


def half_rect(rect: QRect, side: str, gap: int = 0) -> QRect:
    """`rect` 的左半 / 右半（两半之间留 `gap`，各让一半）。`side` 不是 left / right 给整块。"""
    rect = QRect(rect)
    if side not in ("left", "right") or rect.width() <= 0:
        return rect
    gap = max(0, int(gap))
    left_w = (rect.width() - gap) // 2
    right_w = rect.width() - gap - left_w
    if side == "left":
        return QRect(rect.x(), rect.y(), max(0, left_w), rect.height())
    return QRect(rect.x() + left_w + gap, rect.y(), max(0, right_w), rect.height())


def window_rect(area: QRect, width: int, gap: int = 0) -> QRect:
    """工作区 `area` 正中一扇「窗口」的轮廓：宽 `width`（再各让 `gap`），高按 `WINDOW_ASPECT`，
    都不超出 `area`（四边各留 `gap`）。`area` 是空的给空矩形。"""
    area = QRect(area)
    gap = max(0, int(gap))
    if area.width() <= 2 * gap or area.height() <= 2 * gap:
        return QRect()
    w = max(1, min(int(width) - 2 * gap, area.width() - 2 * gap))
    h = max(1, min(int(round(w * WINDOW_ASPECT)), area.height() - 2 * gap))
    x = area.x() + (area.width() - w) // 2
    y = area.y() + (area.height() - h) // 2
    return QRect(x, y, w, h)


def ghost_position(cursor: QPoint, size: QSize, screen: QRect | None = None,
                   offset: tuple | None = None) -> QPoint:
    """影子左上角放哪儿：缺省在光标右下 `offset`；给了屏幕的可用区域就不出界——右边放不下翻到
    光标左边、下边放不下翻到光标上边（翻过去仍隔着同样的距离，不压在光标底下）。"""
    ox, oy = offset if offset is not None else (int(T.px(GHOST_OFFSET[0])), int(T.px(GHOST_OFFSET[1])))
    cursor = QPoint(cursor)
    w, h = max(0, size.width()), max(0, size.height())
    x = cursor.x() + ox
    y = cursor.y() + oy
    if screen is not None and screen.isValid():
        if x + w > screen.x() + screen.width():
            x = cursor.x() - ox - w
        if y + h > screen.y() + screen.height():
            y = cursor.y() - oy - h
        x = max(screen.x(), x)
        y = max(screen.y(), y)
    return QPoint(x, y)


def _logical_size(pm: QPixmap) -> QSize:
    """位图在界面上占多大（grab 出来的位图带着设备像素比，`size()` 是物理像素）。"""
    if pm is None or pm.isNull():
        return QSize(0, 0)
    ratio = max(1.0, float(pm.devicePixelRatio()))
    return QSize(int(round(pm.width() / ratio)), int(round(pm.height() / ratio)))


def scaled_thumbnail(pm: QPixmap, max_w: int = 0, max_h: int = 0) -> QPixmap:
    """把一张页面截图等比缩进宽 `max_w`、高 `max_h` 的框里（留 0 = 按 `THUMB_MAX_*` 随字号走）；
    空的给空位图。"""
    if pm is None or pm.isNull():
        return QPixmap()
    max_w = int(max_w or T.px(THUMB_MAX_W))
    max_h = int(max_h or T.px(THUMB_MAX_H))
    ratio = max(1.0, float(pm.devicePixelRatio()))
    target = QSize(max(1, int(max_w * ratio)), max(1, int(max_h * ratio)))
    out = pm.scaled(target, Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation)
    out.setDevicePixelRatio(ratio)
    return out


class DropIndicator(QWidget):
    """落点那块，摆在父控件坐标里的某一块上。两种样子（`STYLE_*`）：半边 = 一块半透明强调色 + 2px 描边
    铺满工作区的左半 / 右半；窗口轮廓 = 工作区正中一扇小窗的轮廓（顶上一道实一些的「标题栏」），
    说「松手开到单独的窗口」——两种一眼分得开。对鼠标透明、不拿焦点、没有字。
    建在壳层的正文那一块名下，拖的时候 `show_rect`，拖完 `hide_indicator`。"""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("tabDropIndicator")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._style = STYLE_HALF
        self.hide()

    def indicator_style(self) -> str:
        """此刻是哪一种样子（`STYLE_HALF` / `STYLE_WINDOW`）。"""
        return self._style

    def show_rect(self, rect: QRect, style: str = STYLE_HALF) -> None:
        """把落点摆到父控件坐标里的 `rect` 上并露出来；空的矩形 = 收掉。`style` 见 `STYLE_*`。

        壳层每挪一下鼠标就调一次：位置与样子都没变、又已经露着，就什么都不做——它不是实底，
        `update()` 一次底下那一页（卡片格、报价表）就跟着重画一次，拖起来一卡一卡的（Win7 更明显）。
        位置变了 Qt 自己会重画新旧两块；只换了样子才自己 `update()`；`raise_()` 只在刚露出来或挪了位置时做。"""
        rect = QRect(rect)
        if rect.width() <= 0 or rect.height() <= 0:
            self.hide_indicator()
            return
        style = STYLE_WINDOW if style == STYLE_WINDOW else STYLE_HALF
        restyled = style != self._style
        self._style = style
        moved = self.geometry() != rect
        if moved:
            self.setGeometry(rect)
        if self.isHidden():
            self.show()
            self.raise_()
        elif moved:
            self.raise_()
        elif restyled:
            self.update()

    def show_half(self, side: str, within: QRect | None = None, gap: int | None = None) -> None:
        """落点摆在 `within`（缺省父控件整块）的左半 / 右半上。"""
        parent = self.parentWidget()
        if within is None:
            within = parent.rect() if parent is not None else QRect()
        self.show_rect(half_rect(within, side, int(T.px(HALF_GAP)) if gap is None else gap))

    def hide_indicator(self) -> None:
        self.hide()

    def is_showing(self) -> bool:
        """露着没有。看 `isHidden()`——窗口没 show 时 `isVisible` 恒假。"""
        return not self.isHidden()

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            accent = token_color("accent.primary")
            bw = float(max(2, int(T.px(BORDER_W))))
            r = QRectF(self.rect()).adjusted(bw / 2.0, bw / 2.0, -bw / 2.0, -bw / 2.0)
            radius = float(T.px(RADIUS["panel"]))
            fill = QColor(accent)
            fill.setAlpha(WINDOW_FILL_ALPHA if self._style == STYLE_WINDOW else FILL_ALPHA)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawRoundedRect(r, radius, radius)
            if self._style == STYLE_WINDOW:
                # 顶上一道「标题栏」：裁在圆角里面画，看着就是一扇窗
                path = QPainterPath()
                path.addRoundedRect(r, radius, radius)
                band = QColor(accent)
                band.setAlpha(WINDOW_BAND_ALPHA)
                band_h = min(r.height(), float(max(4, int(T.px(WINDOW_BAND_H)))))
                painter.save()
                painter.setClipPath(path)
                painter.fillRect(QRectF(r.left(), r.top(), r.width(), band_h), band)
                painter.restore()
            pen = QPen(accent)
            pen.setWidthF(bw)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(r, radius, radius)
        finally:
            painter.end()


class TabDragGhost(QWidget):
    """跟着光标走的影子：被拖那颗签的样子，拖出主窗口外时下面再加一张页面缩略图。
    单例（`instance()`），只藏不删；不透明、从不抢焦点、鼠标穿过去。没有字。"""

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setObjectName("tabDragGhost")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._tab = QPixmap()
        self._thumb = QPixmap()
        self._thumb_shown = False
        self._cursor = QPoint()

    # ---------------------------------------------------------------- 单例

    @classmethod
    def instance(cls) -> TabDragGhost:
        """进程里那一扇；底下的 C++ 对象被收掉了（会话收尾关了全部顶层窗）就重建一扇。"""
        global _GHOST
        if _GHOST is not None:
            try:
                _GHOST.isHidden()
            except RuntimeError:
                _GHOST = None
        if _GHOST is None:
            _GHOST = cls()
        return _GHOST

    # ---------------------------------------------------------------- 对外

    def start(self, tab: QPixmap, thumbnail: QPixmap | None = None,
              at: QPoint | None = None) -> None:
        """起拖：记下签的样子与（可选的）页面缩略图，摆到光标旁边露出来。缩略图先不露，
        拖出主窗口外时壳层 `set_thumbnail_shown(True)`。"""
        self._tab = QPixmap(tab) if tab is not None and not tab.isNull() else QPixmap()
        self._thumb = scaled_thumbnail(thumbnail) if thumbnail is not None else QPixmap()
        self._thumb_shown = False
        self._fit()
        self.move_to(QCursor.pos() if at is None else at)
        self.show()
        self.raise_()

    def set_thumbnail_shown(self, on: bool) -> None:
        """缩略图露不露（拖出主窗口外 = 露，回到窗口里 = 收）。没有缩略图时不变。"""
        on = bool(on) and not self._thumb.isNull()
        if on == self._thumb_shown:
            return
        self._thumb_shown = on
        self._fit()
        self.move_to(self._cursor)
        self.update()

    def thumbnail_shown(self) -> bool:
        return self._thumb_shown

    def move_to(self, global_pos: QPoint) -> None:
        """光标到了 `global_pos`：影子跟过去（在光标右下，贴到屏幕边上翻到另一侧）。"""
        self._cursor = QPoint(global_pos)
        screen = None
        try:
            screen = QGuiApplication.screenAt(self._cursor)
        except (AttributeError, TypeError, RuntimeError):
            screen = None
        area = screen.availableGeometry() if screen is not None else None
        self.move(ghost_position(self._cursor, self.size(), area))

    def finish(self) -> None:
        """拖完了：藏起来、放掉两张位图（只藏不删，见文件头）。"""
        self.hide()
        self._tab = QPixmap()
        self._thumb = QPixmap()
        self._thumb_shown = False

    def is_showing(self) -> bool:
        return not self.isHidden()

    # ---------------------------------------------------------------- 内部

    def _content_size(self) -> QSize:
        pad = int(T.px(GHOST_PAD))
        tab = _logical_size(self._tab)
        w, h = tab.width(), tab.height()
        if self._thumb_shown:
            thumb = _logical_size(self._thumb)
            w = max(w, thumb.width())
            h += pad + thumb.height()
        if w <= 0 or h <= 0:
            w, h = int(T.px(56)), int(T.px(28))       # 没有签的样子：一小块空白底，照样跟着光标
        return QSize(w + 2 * pad, h + 2 * pad)

    def _fit(self) -> None:
        self.setFixedSize(self._content_size())

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            rect = self.rect()
            # 不透明的实色底 + 1px 描边（Win7 没有合成器，不靠 alpha）
            painter.fillRect(rect, token_color("bg.card"))
            pen = QPen(token_color("border.main"))
            pen.setWidthF(1.0)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect.adjusted(0, 0, -1, -1))
            pad = int(T.px(GHOST_PAD))
            y = pad
            if not self._tab.isNull():
                painter.drawPixmap(QPoint(pad, y), self._tab)
                y += _logical_size(self._tab).height() + pad
            if self._thumb_shown and not self._thumb.isNull():
                painter.drawPixmap(QPoint(pad, y), self._thumb)
        finally:
            painter.end()
