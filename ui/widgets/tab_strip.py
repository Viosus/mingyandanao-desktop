"""内容区顶上那排浏览器式的页签（2026-09-27 用户：「现在没有浏览器式的标签页系统，加一个」）。

**一页一签（用户拍板）**：页面仍是单例——`MainWindow._pages` 里每种页面只有一份控件，开过的页
在这排里各得一个页签，点一下就切过去，能关；页面的状态天然保得住（切走的时候控件只是藏在栈里，
什么都不销毁）。**不做多实例**：一份「资源」页开两签，两份「当前单」对不上是迟早的事
（同 `page_window.py` 那条「把页面控件搬家，不是新建一份」）。明言AI 不进这排（它占满工作区时
没有哪一签是当前的）。2026-09-28 起这排跟着 `ContentHeader` 搬进了自绘标题栏（外壳灰的底上），
`set_backdrop("chrome")` 换悬停与边缘指路标的底色；外面的布局只给它要的那么宽（后面接拖窗的空白），
所以签的总宽一变就 `updateGeometry()`。

这个模块只管**画与点**，一件业务都不做：谁开着、谁是当前、关掉之后落在哪一页，全在
`activity/main_window.py`（`_open_tabs` / `close_tab` / `_sync_tabs`）；这里 `set_tabs` 给什么就摆什么。

**页签是画出来的按钮，不是带字的 QPushButton**：
- 铁律 5 扫的是控件的**文字**（text / placeholder / tooltip / accessibleName），标题放在
  `accessibleName` 与 tooltip 里（读屏与悬停都说得出是哪一页），按钮上不 `setText`；
- 右边那枚关闭标是 `line_icons.paint_icon(..., "close", ...)` 画的，**绝不打一个「×」字符**
  （象形字符进了文字就是违反铁律 5，`tests/test_tab_strip_offscreen.py` 扫着）；
- 标题在 `T.px(56)`（最窄）与 `T.px(140)`（最宽）之间按需要的宽度定，放不下的从右边省略；
- 悬停 `bg.hover`（摆在外壳灰上时 `bg.navHover`，见 `BACKDROPS`）、按下 `bg.active`、
  当前 `bg.active` + 底边一道 `accent.primary`；
  按下去标题与关闭标往下挪一格（`press_feedback.press_offset`，底不动），
  颜色画的时候现取（换主题只重抛光 QSS，缓存的颜色不会跟着变——同 `arrow_marks`）；
- 关闭标的命中矩形在 `mouseReleaseEvent` 里认：按在标上、松在标上才算关，
  按在标上就不走 `QAbstractButton` 那一套（不会顺带把页签「点亮」）。中键松开也关（浏览器的习惯）。

- 悬停只说名字（2026-09-28 铁律 12）：签本身说它的标题（签窄、标题被省略时那是全名），
  关闭标上说「关闭」（`_TabButton.event` 按 QHelpEvent 的位置分；`tooltip_at` 给用例问）。
  原先那两句「切到「X」」「关掉「X」页签（中键也可以）」是用法说明，删了。

**放不下就横向滚，不换行、不缩到看不清**：页签按自己的宽度一个挨一个摆（不进布局，`_relayout`
按 `_offset` 挪），总宽超过这排时 `_offset` 往右滚；`set_current` 与 resize 之后都保证当前那一签
整个露着（`ensure_visible`）。滚轮横着滚。这排的 `minimumSizeHint` 只有一签那么窄——
工作区 600px 的下限（`_WORK_MIN_W`）不许被八个页签顶大。
**被裁掉的那一侧要看得出来还有签**（2026-09-27 复核）：哪一侧有被遮住的签，那一侧边缘就贴一小块
`_EdgeZone`——盖住底下那半截签、画一枚折线箭头（`line_icons` 的 chevron-left / right，画的、
不是字符），点一下往那边滚一签（`scroll_edge`）；两侧都露得全就一块都不摆。`ensure_visible`
给这两块让出地方，当前那一签不会有半截压在箭头底下。

每次重建完页签 `press_feedback.attach(self)` 一次（按下有波纹；`attach` 重复调无害）。
纯界面元素，不读库、不联网。

**按住页签拖（2026-09-28 用户：「虽然有了标签页，但是没法拖拽标签页进行左右分页或者客户端多开」）**
这里只做**拖的那一半手势**，拖到哪儿算什么（调顺序 / 左右分屏 / 开到单独的窗口）由壳层按
`drag_released` 给的全局坐标自己判——这排仍然一件业务都不做，只报「哪一签、光标在哪」。
- **用按键自带的鼠标抓取，不用 QDrag**：按下那一刻 Qt 把鼠标抓给这颗签（隐式抓取），之后光标
  拖到窗口外面、拖到另一块屏上，移动与松手照样送回这颗签。QDrag 走系统拖放那一套：离屏测不了
  （`exec` 当场回 IgnoreAction）、`exec` 是一个阻塞的嵌套事件循环、拖出窗口外 Windows 一律给禁止
  光标、页面上认文件拖放的那几处（高亮框、丢文件的两条带子）还会跟着起反应。
- 左键按下记下全局坐标（按在关闭标上的不记，那一下照旧是「关」）；移动够
  `QApplication.startDragDistance()` 才算拖起来——手抖一下仍是点。拖起来那一刻 `setDown(False)`，
  之后的移动与松手**不交给 `QAbstractButton`**（交给它的话光标回到签上它会把按下态再点亮，
  松手就成了一次点击）。所以拖过的那一下永远不发 `activated`。
- 拖着的时候这颗签 `grabKeyboard()`：Esc 取消。**不装应用级事件过滤器**（`eye_bubbles` 那条留档：
  常驻的应用级过滤器要不得）。
- 取消的几条路：Esc；来了一个左键没按着的移动（松手没送到——抓取丢了）；应用不再是前台
  （`applicationStateChanged`）；`set_tabs` 把正在拖的那一签拿掉了；这排被藏起来；
  `set_drag_enabled(False)`；壳层直接 `cancel_drag()`。每条都只发一次 `drag_cancelled`。
  取消了之后人手里的左键还按着：之后的移动与松手一律吞掉，松手不会变成一次点击；
  松手没送到的那几种，`QAbstractButton` 记着的「按着」也要清掉（`_forget_base_press`），
  不然下回左键按着从别处划过这颗签，它会自己把按下态点亮、松手就成了点击。
- 光标：拖着 = 握拳（`setOverrideCursor`），落不下的地方壳层 `set_drag_allowed(False)` 换成禁止；
  收尾只在 `_end_drag` 一处，只还自己压的那一层（别处压着的等待光标原样留着）。
- 信号：`drag_started(key)`、`drag_moved(key, 全局点)`、`drag_released(key, 全局点)`、
  `drag_cancelled(key)`；右键一签发 `context_requested(key, 全局点)`（菜单由壳层建，这里一个字不写）。
  `drag_press_global()` = 这一趟按下去的那一点（全局，`drag_started` 那一刻就读得到）：单独窗口那一枚签
  拖起来时壳层拿它当原点让窗口实时跟着光标走（2026-09-28 第三波），信号签名不动。
- 帮手：`insert_index_at(全局点)` = 松在这排上会插到第几个缝（按 `_offset` 换算，滚过的也对）、
  `moved_order` 把「插到第几个缝」换成新的先后；`set_insert_marker(i)` 在那个缝上竖一道 2px 强调色
  （画的，-1 收掉）；`set_visible_keys(keys)` = 此刻摆在屏幕上的那几页（分屏时两页）——都铺底，
  底边那道强调色仍只给当前那一签；页签多一种样子 "split"（这一页在分屏的另一格里，签上一枚画出来的
  小标，同 "window"）。
- 这排的空白底色打 `chromeDrag="on"`（自绘标题栏按它判「按住这里拖得动整扇窗」），边缘那两块指路标
  打 `"off"`；签本身是按钮，标题栏那边一律当成可点的。
影子（跟着光标走的那张签的样子）与落点那块半透明底在 `ui/widgets/tab_drag.py`，由壳层按上面的信号摆。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFont, QFontMetrics, QMouseEvent, QPainter
from PySide6.QtWidgets import QAbstractButton, QApplication, QSizePolicy, QToolTip, QWidget

from bll.widgets.theme import RADIUS, T
from ui.widgets import press_feedback
from ui.widgets.line_icons import paint_icon, token_color
from ui.widgets.tips import data_tip, name_tip

#: 一签最窄 / 最宽（字号 1.0 时的基准，实际按 `T.px`）
TAB_MIN_W = 56
TAB_MAX_W = 140
#: 一签多高（内容区顶栏 36px 减上边距 4 之后剩 32，留 2px 呼吸）
TAB_H = 28
#: 标题左边留白 / 关闭标右边留白 / 标题与关闭标之间的缝
PAD_L = 10
PAD_R = 6
GAP = 6
#: 关闭标命中区的边长（图标画在它中间 50%）
CLOSE_SIDE = 16
#: 标题前那枚小标（开在单独窗口里 / 在分屏的另一格里）的边长
MARK_SIDE = 13
#: 两签之间的缝
SPACING = 3
#: 页签状态：空串 = 普通；"window" = 这一页开在单独的窗口里；"split" = 这一页在分屏的另一格里
STATE_WINDOW = "window"
STATE_SPLIT = "split"
#: 有小标的那几种状态，与各自画哪一枚小标（`line_icons` 的名字）
_STATE_MARKS = {STATE_WINDOW: "window", STATE_SPLIT: "split"}
#: 插入位置那一道竖线多宽（字号 1.0 时的基准，至少 2 个像素）
MARKER_W = 2
#: 自绘标题栏认的属性：这块空白按住能拖整扇窗（"on"）/ 不能（"off"）
CHROME_DRAG_PROP = "chromeDrag"
#: 滚轮一格滚多远（字号 1.0 时的基准）
WHEEL_STEP = 60
#: 放不下时贴在左 / 右边缘那一小块的宽，与它上面折线箭头的边长（字号 1.0 时的基准）
EDGE_ZONE_W = 18
EDGE_ICON = 14
#: 边缘那两块的名字（悬停与读屏名同一个，纯文字；铁律 12：只是名字，不接说明）
EDGE_TIPS = {"left": "向左滚动", "right": "向右滚动"}
#: 关闭标的名字（悬停在它上面时说这个）
CLOSE_NAME = "关闭"
#: 这排摆在什么底上：(边缘指路标铺的底, 悬停那一块的底)。2026-09-28 页签排搬进外壳灰的标题栏：
#: `bg.hover` 在外壳灰上看不出来（浅色 #F2F3F5 压 #F5F5F6），那边悬停用侧栏悬停那一格；
#: 边缘指路标要盖住底下被裁的半截签，铺的必须是这排真正的底色，不然是一块白补丁
BACKDROPS = {"work": ("bg.work", "bg.hover"), "chrome": ("bg.chrome", "bg.navHover")}


def _clamp(value: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, value))


def close_tip(title: str) -> str:  # noqa: ARG001 - 签名留着，老调用方不用改
    """悬停在某一签的关闭标上说什么：它的名字「关闭」（铁律 12，不接「中键也可以」）。"""
    return CLOSE_NAME


def moved_order(order, key: str, index: int) -> list:
    """把 `key` 挪到第 `index` 个缝上之后的先后（`index` 同 `insert_index_at`：数的是挪之前的缝，
    0 = 最前、len = 最后）。挪到自己左右两个缝上等于没动。`key` 不在名单里就插进去（从别处拖回来的签）。"""
    order = [str(k) for k in order]
    key = str(key or "")
    if not key:
        return order
    index = _clamp(int(index), 0, len(order))
    if key in order:
        old = order.index(key)
        order.pop(old)
        if index > old:
            index -= 1
    order.insert(index, key)
    return order


def _left_held(event) -> bool:
    """这一下移动时左键还按着没有（两个绑定上 buttons() 的取法一样，按位与之后转 bool）。"""
    try:
        return bool(event.buttons() & Qt.MouseButton.LeftButton)
    except TypeError:
        return event.buttons() == Qt.MouseButton.LeftButton


def _global_point(event) -> QPoint:
    """鼠标事件的全局坐标（Win7 垫片把 `globalPosition` 转成 Qt5 的 `screenPos`）。"""
    return event.globalPosition().toPoint()


class _TabButton(QAbstractButton):
    """一个页签：画出来的标题 + 右边的关闭标。`close_clicked` = 人点了关闭标（不发 `clicked`）。

    按住拖的那一半手势也在这儿接（见文件头「按住页签拖」）：按钮只记按下的点、够远了就交给
    这排（`TabStrip._drag_begin`），之后的移动 / 松手 / Esc 一律转给这排，自己不再当成点击。"""

    close_clicked = Signal()

    def __init__(self, key: str, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._key = key
        self._title = ""
        self._state = ""
        self._current = False
        #: 此刻摆在屏幕上（分屏时两格里的那两页都算）：铺底，但底边那道强调色只给当前那一签
        self._on_screen = False
        self._close_hover = False
        #: 按下那一下落在关闭标上（松开也落在标上才算关；落在别处就当没按）
        self._close_armed = False
        #: 左键按下时的全局坐标（按在关闭标上的不记）；None = 没按着
        self._press_global = None
        #: 已经拖起来了（移动够了起拖距离）
        self._dragging = False
        #: 拖到一半被取消了、左键还按着：之后的移动与松手一律吞掉（松手不许变成一次点击）
        self._swallow = False
        self.setObjectName("pageTab")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.set_title(title)

    # ---------------------------------------------------------------- 数据

    def key(self) -> str:
        return self._key

    def title(self) -> str:
        return self._title

    def set_title(self, title: str) -> None:
        title = str(title or "")
        if title == self._title:
            return
        self._title = title
        # 按钮上不写字（铁律 5 扫文字），读屏名就是标题
        self.setAccessibleName(title)
        self.updateGeometry()
        self.update()

    def state(self) -> str:
        return self._state

    def set_state(self, state: str) -> None:
        state = str(state or "")
        if state == self._state:
            return
        self._state = state
        self.updateGeometry()
        self.update()

    def is_current(self) -> bool:
        return self._current

    def set_current(self, current: bool) -> None:
        current = bool(current)
        if current == self._current:
            return
        self._current = current
        self.update()

    def is_on_screen(self) -> bool:
        return self._on_screen

    def set_on_screen(self, on: bool) -> None:
        on = bool(on)
        if on == self._on_screen:
            return
        self._on_screen = on
        self.update()

    def is_dragging(self) -> bool:
        return self._dragging

    def _strip(self):
        """这颗签所在的那一排（拖的手势交给它）；不在任何一排里给 None。"""
        strip = self.parentWidget()
        return strip if isinstance(strip, TabStrip) else None

    def _reset_drag(self, *, swallow: bool) -> None:
        """拖完 / 取消之后把这颗签的手势状态收干净（这排的 `_end_drag` 调）。"""
        self._dragging = False
        self._press_global = None
        self._swallow = bool(swallow)
        try:
            if QWidget.keyboardGrabber() is self:
                self.releaseKeyboard()
        except RuntimeError:
            pass
        self.update()

    # ---------------------------------------------------------------- 几何

    def close_rect(self) -> QRect:
        """关闭标的命中矩形（本地坐标）。画与点都认这一个。"""
        side = int(T.px(CLOSE_SIDE))
        x = self.width() - int(T.px(PAD_R)) - side
        y = (self.height() - side) // 2
        return QRect(x, y, side, side)

    def tooltip_at(self, pos: QPoint) -> str:
        """鼠标停在本地坐标 `pos` 上该说哪句：关闭标上说「关闭」，别处说签本身那句（tooltip = 标题）。"""
        if self.close_rect().contains(QPoint(pos)):
            return close_tip(self._title)
        return self.toolTip()

    def event(self, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.ToolTip:
            if self._dragging or self._swallow:
                # 拖着的时候不冒悬停说明（它会跟着光标压在落点上面）
                event.accept()
                return True
            # 同一颗按钮两句话，按停在哪儿分（Qt 自己只会拿整颗按钮的 toolTip 说一句）
            QToolTip.showText(event.globalPos(), self.tooltip_at(event.pos()), self)
            event.accept()
            return True
        return super().event(event)

    def _text_font(self) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(max(10, int(T.px(13))))
        return font

    def _mark_width(self) -> int:
        """左边那枚小标（开在单独窗口 / 在分屏另一格）占的宽（含它右边的缝）；普通页签为 0。"""
        return int(T.px(MARK_SIDE) + T.px(GAP)) if self._state in _STATE_MARKS else 0

    def sizeHint(self) -> QSize:  # noqa: N802
        fm = QFontMetrics(self._text_font())
        text_w = fm.horizontalAdvance(self._title)
        want = (int(T.px(PAD_L)) + self._mark_width() + text_w + int(T.px(GAP))
                + int(T.px(CLOSE_SIDE)) + int(T.px(PAD_R)))
        return QSize(_clamp(want, int(T.px(TAB_MIN_W)), int(T.px(TAB_MAX_W))), int(T.px(TAB_H)))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return self.sizeHint()

    # ---------------------------------------------------------------- 画

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            radius = float(T.px(RADIUS["button"]))
            hovered = self.isEnabled() and self.underMouse() and not self._dragging
            if self._current or self._on_screen or self.isDown() or self._dragging:
                fill = "bg.active"
            elif hovered:
                strip = self._strip()
                fill = strip.hover_token() if strip is not None else BACKDROPS["work"][1]
            else:
                fill = ""
            if fill:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(token_color(fill))
                painter.drawRoundedRect(r, radius, radius)
            if self._current:
                # 当前页签：底边一道强调色（浏览器那种「这一签是活的」）
                bar_h = max(2.0, float(T.px(2)))
                inset = float(T.px(8))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(token_color("accent.primary"))
                painter.drawRoundedRect(QRectF(r.left() + inset, r.bottom() - bar_h,
                                               max(0.0, r.width() - 2 * inset), bar_h),
                                        bar_h / 2, bar_h / 2)

            # 按下去内容往下挪一格、底不动（口径在 press_feedback）
            painter.save()
            painter.translate(0, press_feedback.press_offset(self))
            x = float(T.px(PAD_L))
            mark = _STATE_MARKS.get(self._state, "")
            if mark:
                # 开在单独窗口里（"window"）/ 在分屏的另一格里（"split"）：标题前一枚画出来的小标
                s = float(T.px(MARK_SIDE))
                box = QRectF(x, (self.height() - s) / 2.0, s, s)
                paint_icon(painter, box, mark,
                           token_color("accent.primary" if self._current else "text.faint"))
                x += s + float(T.px(GAP))
            close = QRectF(self.close_rect())
            avail = max(0.0, close.left() - float(T.px(GAP)) - x)
            painter.setFont(self._text_font())
            painter.setPen(token_color("text.primary" if (self._current or self._on_screen or hovered)
                                       else "text.secondary"))
            fm = painter.fontMetrics()
            text = fm.elidedText(self._title, Qt.TextElideMode.ElideRight, int(avail))
            painter.drawText(QRectF(x, 0.0, avail, float(self.height())),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), text)
            if self._close_hover:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(token_color("bg.hover" if self._current else "bg.active"))
                painter.drawEllipse(close)
            inset = close.width() * 0.25
            paint_icon(painter, close.adjusted(inset, inset, -inset, -inset), "close",
                       token_color("text.primary" if (self._close_hover or hovered) else "text.faint"))
            painter.restore()
        finally:
            painter.end()

    # ---------------------------------------------------------------- 鼠标

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self._dragging or self._swallow:
            if event.button() != Qt.MouseButton.LeftButton:
                # 拖着 / 刚取消、左键还按着的时候又按了别的键：不理
                event.accept()
                return
            # 左键又按下来了 = 上一回的松手没送到这儿：上一回就此作罢，这一下照常算
            strip = self._strip()
            if self._dragging and strip is not None:
                strip.cancel_drag()
            self._reset_drag(swallow=False)
        # 鼠标位置用 position()（Win7 垫片转成 Qt5 的 localPos()，同 card_grid 那条）
        on_close = self.close_rect().contains(event.position().toPoint())
        if event.button() == Qt.MouseButton.LeftButton and on_close:
            # 按在关闭标上：不走 QAbstractButton 那一套（否则这一签会先被「点亮」再关掉）
            self._close_armed = True
            self._press_global = None
            event.accept()
            return
        self._close_armed = False
        self._press_global = (_global_point(event)
                              if event.button() == Qt.MouseButton.LeftButton else None)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        left = event.button() == Qt.MouseButton.LeftButton
        if self._dragging:
            if left:
                # 按下态早在拖起来时就收了：先交给基类只为清掉它记着的「按着」，不会变成一次点击
                super().mouseReleaseEvent(event)
                strip = self._strip()
                if strip is not None:
                    strip._drag_drop(self, _global_point(event))  # noqa: SLF001
                else:
                    self._reset_drag(swallow=False)
            event.accept()
            return
        if self._swallow:
            if left:
                self._swallow = False
                self._press_global = None
                super().mouseReleaseEvent(event)
            event.accept()
            return
        if left:
            self._press_global = None
        if self._close_armed:
            self._close_armed = False
            on_close = self.close_rect().contains(event.position().toPoint())
            if left and on_close:
                self.close_clicked.emit()
            event.accept()
            return
        if event.button() == Qt.MouseButton.MiddleButton:
            # 浏览器的习惯：中键松在页签上 = 关掉它
            if self.rect().contains(event.position().toPoint()):
                self.close_clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._dragging:
            strip = self._strip()
            if strip is None:
                self._reset_drag(swallow=_left_held(event))
            elif not _left_held(event):
                # 来了一个左键没按着的移动：松手没送到这儿（抓取丢了），当取消；
                # 左键已经不在手里了，后面没有松手可吞——但 QAbstractButton 还记着「按着」，
                # 不清掉的话下回左键按着从别处划过这颗签，它会自己把按下态点亮、松手就成了点击
                strip.cancel_drag()
                self._swallow = False
                self._forget_base_press(event)
            else:
                strip._drag_to(_global_point(event))  # noqa: SLF001
            event.accept()
            return
        if self._swallow:
            if not _left_held(event):
                # 取消之后的那次松手没送到这儿：不用再吞了，基类记着的「按着」也清掉
                self._swallow = False
                self._forget_base_press(event)
            event.accept()
            return
        hover = self.close_rect().contains(event.position().toPoint())
        if hover != self._close_hover:
            self._close_hover = hover
            self.update()
        if self._press_global is not None:
            if not _left_held(event):
                self._press_global = None
            else:
                here = _global_point(event)
                strip = self._strip()
                far = (here - self._press_global).manhattanLength() >= QApplication.startDragDistance()
                if far and strip is not None and strip.drag_enabled():
                    # 拖起来了：按下态收掉，之后的移动 / 松手不再交给 QAbstractButton
                    # （交给它，光标回到签上它会把按下态再点亮，松手就成了一次点击）
                    self.setDown(False)
                    self._close_hover = False
                    self._dragging = True
                    strip._drag_begin(self, here, self._press_global)  # noqa: SLF001
                    event.accept()
                    return
        super().mouseMoveEvent(event)

    def _forget_base_press(self, event) -> None:
        """让 `QAbstractButton` 忘掉它记着的「左键按着」：按下态已经收了，交给它一个松手只会清状态，
        不会变成一次点击（它只在按下态亮着时才认点击）。"""
        self.setDown(False)
        fake = QMouseEvent(QEvent.Type.MouseButtonRelease, event.position(), event.globalPosition(),
                           Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, event.modifiers())
        super().mouseReleaseEvent(fake)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if self._dragging:
            # 拖着的时候键盘抓在这颗签上：Esc 取消，别的键一律吞掉（空格不许顺手「点」一下）
            if event.key() == Qt.Key.Key_Escape:
                strip = self._strip()
                if strip is not None:
                    strip.cancel_drag()
                else:
                    self._reset_drag(swallow=True)
            event.accept()
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        strip = self._strip()
        if strip is not None and not self._dragging and not self._swallow:
            strip._context(self._key, event.globalPos())  # noqa: SLF001
        event.accept()

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()                       # 画出来的东西，悬停要自己重画
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._close_hover = False
        self.update()
        super().leaveEvent(event)


class _InsertMarker(QWidget):
    """拖着一签停在这排上时，「松手会插到这儿」的那一道竖线：2px 强调色，画的、不是字符。
    对鼠标透明（它只在拖的时候露出来，那时鼠标本来就抓在被拖的那颗签上）。"""

    def __init__(self, strip: QWidget) -> None:
        super().__init__(strip)
        self.setObjectName("tabInsertMarker")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.hide()

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(token_color("accent.primary"))   # 画的时候现取（换主题不用重建）
            r = QRectF(self.rect())
            painter.drawRoundedRect(r, r.width() / 2.0, r.width() / 2.0)
        finally:
            painter.end()


class _EdgeZone(QWidget):
    """放不下时贴在这排左 / 右边缘的那一小块：盖住被裁掉半截的那一签、画一枚折线箭头
    （`line_icons` 的 chevron-left / chevron-right，画的、不是字符），点一下往那边滚一签。
    只在那一侧真有被遮住的签时露出来（`TabStrip._sync_edges`）。不是 QAbstractButton
    （没有 pressed 信号，不进波纹那一套）——它是个指路标，不是一颗键。"""

    def __init__(self, direction: str, strip: QWidget) -> None:
        super().__init__(strip)
        self._direction = "left" if direction == "left" else "right"
        self.setObjectName("tabStripEdge")
        # 它不是按钮，自绘标题栏认不出它能点：明写「按这儿不拖窗」
        self.setProperty(CHROME_DRAG_PROP, "off")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        name_tip(self, EDGE_TIPS[self._direction])
        self.hide()

    def direction(self) -> str:
        return self._direction

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            # 底用这排所在那一块的底色（`TabStrip.set_backdrop`）：这排自己是透明的，不铺底的话
            # 被裁的那半截签会从箭头底下透出来
            strip = self.parentWidget()
            back = strip.backdrop_token() if isinstance(strip, TabStrip) else BACKDROPS["work"][0]
            painter.fillRect(self.rect(), token_color(back))
            s = float(T.px(EDGE_ICON))
            box = QRectF((self.width() - s) / 2.0, (self.height() - s) / 2.0, s, s)
            paint_icon(painter, box, "chevron-" + self._direction,
                       token_color("text.primary" if self.underMouse() else "text.secondary"))
        finally:
            painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            strip = self.parentWidget()
            if isinstance(strip, TabStrip):
                strip.scroll_edge(self._direction)
            event.accept()
            return
        super().mousePressEvent(event)

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


class TabStrip(QWidget):
    """一排页签。`activated(key)` = 人点了某一签；`close_requested(key)` = 人点了它的关闭标。

    拖的那几个信号见文件头「按住页签拖」：全局坐标原样交出去，落在哪儿算什么由壳层判。"""

    activated = Signal(str)
    close_requested = Signal(str)
    drag_started = Signal(str)
    drag_moved = Signal(str, QPoint)
    drag_released = Signal(str, QPoint)
    drag_cancelled = Signal(str)
    context_requested = Signal(str, QPoint)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("tabStrip")
        # 这排的空白底按住能拖整扇窗（自绘标题栏按这个属性判；签是按钮，那边自己当成可点的）
        self.setProperty(CHROME_DRAG_PROP, "on")
        self._buttons: dict = {}
        self._order: list = []
        self._current = ""
        #: 此刻摆在屏幕上的那几页（分屏时两页；`set_visible_keys`）
        self._visible: list = []
        #: 内容往左滚了多少像素（放不下时）
        self._offset = 0
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(int(T.px(TAB_H)))
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        #: 左 / 右边缘那两块「这边还有签」的指路标（放不下时才露出来，`_sync_edges`）
        self._edges: dict = {"left": _EdgeZone("left", self), "right": _EdgeZone("right", self)}
        #: 正在被拖的那一签（按钮与 key）；没在拖为 None / 空串
        self._drag_btn = None
        self._drag_key = ""
        #: 这一趟是在哪儿按下去的（全局点，`drag_press_global`）：单独窗口那一枚签拖起来时，
        #: 窗口按「光标离按下那一点多远」跟着挪，不落后一个起拖距离
        self._drag_press = None
        #: 拖的时候压了一层光标（`_end_drag` 只还自己压的这一层）
        self._cursor_pushed = False
        #: 能不能拖（壳层还没接上落点那一半时可以先关掉）
        self._drag_on = True
        #: 插入位置那道竖线与它此刻指着的缝（-1 = 收着）
        self._marker = _InsertMarker(self)
        self._marker_index = -1
        #: 这排摆在什么底上（`BACKDROPS` 的键；`set_backdrop`）
        self._backdrop = "work"
        #: 上一次摆完时所有签一共多宽：变了才 `updateGeometry()`，外面的布局才会重问 sizeHint
        self._laid_width = -1
        app = QApplication.instance()
        if app is not None:
            # 应用不在前台了（切到别的程序、弹了系统对话框）：拖到一半的算取消。信号不是过滤器
            app.applicationStateChanged.connect(self._on_app_state)

    # ---------------------------------------------------------------- 对外

    def set_tabs(self, items) -> None:
        """`items` = [(key, 标题), ...] 或 [(key, 标题, 悬停), ...]，按这个顺序摆。已有的签只改标题与悬停，
        不重建（重建会把悬停状态与正在荡的波纹一起丢掉）；不在名单里的签删掉。

        悬停缺省就是标题（签窄、标题被省略时那是全名；读屏名也是它）。第三格给了、又不同于标题时
        当**数据**挂上（`tips.data_tip`）——只许放数据，不许放「切到 X」这类说明（铁律 12）。"""
        wanted = []
        specs = []
        for item in items:
            key, title, tip = (list(item) + ["", ""])[:3]
            key = str(key or "")
            if not key or key in wanted:
                continue
            wanted.append(key)
            specs.append((key, str(title or key), str(tip or "")))
        if self._drag_key and self._drag_key not in wanted:
            # 正在拖的那一签被拿掉了：先把这一趟收干净（还光标、放键盘），再删按钮
            self.cancel_drag()
        for key in list(self._buttons):
            if key not in wanted:
                btn = self._buttons.pop(key)
                btn.hide()
                btn.setParent(None)
                btn.deleteLater()
        for key, title, tip in specs:
            btn = self._buttons.get(key)
            if btn is None:
                btn = _TabButton(key, title, self)
                btn.clicked.connect(self._activate_slot(key))
                btn.close_clicked.connect(self._close_slot(key))
                btn.show()
                self._buttons[key] = btn
            else:
                btn.set_title(title)
            if tip and tip != title:
                data_tip(btn, tip)
            else:
                btn.setProperty("tipKind", "")
                name_tip(btn, title)
        self._order = wanted
        if self._current not in self._buttons:
            self._current = ""
        self._visible = [k for k in self._visible if k in self._buttons]
        for key, btn in self._buttons.items():
            btn.set_current(key == self._current)
            btn.set_on_screen(key in self._visible)
        # 签少了总宽会缩：滚过的那段要收回来，不然名单只剩一签时左边那块指路标还亮着、指着一片空
        self._clamp_offset()
        self._relayout()
        press_feedback.attach(self)

    def set_current(self, key: str) -> None:
        """把某一签点亮并保证它整个露着。不发信号（壳层按真实状态回写用）。"""
        key = str(key or "")
        self._current = key if key in self._buttons else ""
        for k, btn in self._buttons.items():
            btn.set_current(k == self._current)
        if self._current:
            self.ensure_visible(self._current)

    def set_visible_keys(self, keys) -> None:
        """此刻摆在屏幕上的那几页（分屏时左右两格各一页）：这几签都铺底，底边那道强调色
        仍只给当前那一签（`set_current`）。给空的 = 只有当前那一签铺底（没分屏时的老样子）。
        不发信号。"""
        seen = []
        for key in keys or ():
            key = str(key or "")
            if key and key in self._buttons and key not in seen:
                seen.append(key)
        self._visible = seen
        for k, btn in self._buttons.items():
            btn.set_on_screen(k in seen)

    def visible_keys(self) -> list:
        return list(self._visible)

    def set_tab_state(self, key: str, state: str) -> None:
        """`state` 空串 = 普通；"window" = 这一页开在单独的窗口里；"split" = 这一页在分屏的
        另一格里（后两种签上多一枚画出来的小标）。"""
        btn = self._buttons.get(str(key or ""))
        if btn is None:
            return
        btn.set_state(state)
        self._clamp_offset()             # 小标收掉那一签变窄，总宽跟着缩
        self._relayout()

    def set_backdrop(self, name: str) -> None:
        """这排摆在什么底上："work"（工作区白底，缺省）/ "chrome"（外壳灰，标题栏里）。
        只换悬停那一块与边缘指路标的底色；认不得的名字当 "work"。"""
        name = name if name in BACKDROPS else "work"
        if name == self._backdrop:
            return
        self._backdrop = name
        self.update()
        for btn in self._buttons.values():
            btn.update()
        for zone in self._edges.values():
            zone.update()

    def backdrop(self) -> str:
        return self._backdrop

    def backdrop_token(self) -> str:
        """这排的底色（边缘指路标铺它）。"""
        return BACKDROPS[self._backdrop][0]

    def hover_token(self) -> str:
        """悬停在一签上那一块的底色。"""
        return BACKDROPS[self._backdrop][1]

    def keys(self) -> list:
        return list(self._order)

    def current(self) -> str:
        return self._current

    def tab_button(self, key: str):
        """某一签的按钮（用例点它、看它）；没有给 None。"""
        return self._buttons.get(str(key or ""))

    def offset(self) -> int:
        """内容往左滚了多少像素。"""
        return self._offset

    def content_width(self) -> int:
        """所有签摆开一共多宽。"""
        widths = [self._buttons[k].sizeHint().width() for k in self._order]
        if not widths:
            return 0
        return sum(widths) + int(T.px(SPACING)) * (len(widths) - 1)

    def ensure_visible(self, key: str) -> None:
        """把某一签滚到看得见的地方：左边被遮就贴左边，右边被遮就贴右边，本来就露着不动。"""
        key = str(key or "")
        if key not in self._buttons or key not in self._order:
            return
        width = self.width()
        if width <= 0:
            return
        left = 0
        for k in self._order:
            if k == key:
                break
            left += self._buttons[k].sizeHint().width() + int(T.px(SPACING))
        right = left + self._buttons[key].sizeHint().width()
        if left < self._offset:
            self._offset = left
        elif right > self._offset + width:
            self._offset = right - width
        # 边缘那两块会盖住贴边的半截：不是第一签就给左块让出地方、不是最后一签就给右块让出地方
        # （第一签 / 最后一签贴到边上那一侧本来就没有块——滚到头了）
        zone = int(T.px(EDGE_ZONE_W))
        if 0 < left < self._offset + zone:
            self._offset = left - zone
        if right < self.content_width() and right > self._offset + width - zone:
            self._offset = right + zone - width
        self._clamp_offset()
        self._relayout()

    def scroll_by(self, dx: int) -> None:
        self._offset += int(dx)
        self._clamp_offset()
        self._relayout()

    def scroll_edge(self, side: str) -> None:
        """点了左 / 右边缘那一块：往那边滚一签（贴着那一侧、被遮住的那一签有多宽就滚多远）。"""
        step = self._edge_step(side)
        self.scroll_by(-step if side == "left" else step)

    def edge_zone(self, side: str):
        """左 / 右边缘那一块（用例点它、看它）；side 不是 left / right 给 None。"""
        return self._edges.get(str(side or ""))

    def edge_shown(self, side: str) -> bool:
        """那一侧此刻露着「还有签」的指路标没有。看 `isHidden()`——页面没 show 时 `isVisible` 恒假。"""
        zone = self._edges.get(str(side or ""))
        return zone is not None and not zone.isHidden()

    # ---------------------------------------------------------------- 拖（只报 key 与全局点）

    def drag_enabled(self) -> bool:
        return self._drag_on

    def set_drag_enabled(self, on: bool) -> None:
        """关掉之后按住拖只当没拖（松手照旧是一次点击）；正拖着的那一趟取消。"""
        self._drag_on = bool(on)
        if not self._drag_on:
            self.cancel_drag()

    def dragging_key(self) -> str:
        """正在被拖的那一签；没在拖给空串。"""
        return self._drag_key

    def is_dragging(self) -> bool:
        return bool(self._drag_key)

    def drag_press_global(self):
        """正拖着的那一趟是在哪儿按下去的（全局点，QPoint）；没在拖给 None。
        `drag_started` 发出的那一刻就读得到（接它的那一头拿它当原点）。"""
        if not self._drag_key or self._drag_press is None:
            return None
        return QPoint(self._drag_press)

    def cancel_drag(self) -> bool:
        """把正拖着的那一趟取消（还光标、放键盘、收插入线），发 `drag_cancelled`。没在拖回 False。
        人手里的左键多半还按着：那颗签之后的移动与松手一律吞掉，松手不会变成一次点击。"""
        key = self._drag_key
        if not key:
            return False
        self._end_drag(swallow=True)
        self.drag_cancelled.emit(key)
        return True

    def set_drag_allowed(self, allowed: bool) -> None:
        """光标此刻停的地方能不能落：能 = 握拳，不能 = 禁止。只在拖着的时候有用。"""
        if not self._cursor_pushed:
            return
        shape = Qt.CursorShape.ClosedHandCursor if allowed else Qt.CursorShape.ForbiddenCursor
        QApplication.changeOverrideCursor(shape)

    def contains_global(self, global_pos: QPoint) -> bool:
        """全局点落没落在这排上。"""
        return self.rect().contains(self.mapFromGlobal(QPoint(global_pos)))

    def insert_index_at(self, global_pos: QPoint) -> int:
        """松在这排上会插到第几个缝：0 = 最前，len = 最后；数的是**现在**的先后（被拖的那一签也算），
        换成新的先后用 `moved_order`。只看横坐标，按 `_offset` 换算（滚过的也对）；
        落在这排左右两头之外的贴到看得见的那一头。"""
        local = self.mapFromGlobal(QPoint(global_pos))
        x = _clamp(local.x(), 0, max(0, self.width())) + self._offset
        for i, (_key, left, width) in enumerate(self._spans()):
            if x < left + width / 2.0:
                return i
        return len(self._order)

    def set_insert_marker(self, index: int) -> None:
        """在第 `index` 个缝上竖一道 2px 强调色（插到这儿）；-1 收掉。越界的也收掉。"""
        index = int(index)
        self._marker_index = index if 0 <= index <= len(self._order) and self._order else -1
        self._place_marker()

    def insert_marker_index(self) -> int:
        """插入线此刻指着第几个缝；收着为 -1。"""
        return self._marker_index if not self._marker.isHidden() else -1

    def insert_marker(self) -> QWidget:
        """插入线那个子控件（用例看它的位置）。"""
        return self._marker

    # ---------------------------------------------------------------- 尺寸

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(max(int(T.px(TAB_MIN_W)), self.content_width()), int(T.px(TAB_H)))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        """只有一签那么窄：放不下的滚，不许把工作区的下限顶大。"""
        return QSize(int(T.px(TAB_MIN_W)), int(T.px(TAB_H)))

    # ---------------------------------------------------------------- 内部

    def _activate_slot(self, key: str):
        # 闭包工厂，不用循环体里的 lambda（迟绑定会让每一签都发最后那一个 key）
        def _fire(*_args) -> None:
            self.activated.emit(key)

        return _fire

    def _close_slot(self, key: str):
        def _fire(*_args) -> None:
            self.close_requested.emit(key)

        return _fire

    def _spans(self) -> list:
        """[(key, 左边在内容坐标上的位置, 宽), ...]，按现在的先后。"""
        spacing = int(T.px(SPACING))
        spans = []
        x = 0
        for key in self._order:
            w = self._buttons[key].sizeHint().width()
            spans.append((key, x, w))
            x += w + spacing
        return spans

    def _place_marker(self) -> None:
        """把插入线摆到 `_marker_index` 那个缝上（按 `_offset` 换算）；-1 就收着。"""
        index = self._marker_index
        spans = self._spans()
        if index < 0 or not spans or index > len(spans):
            self._marker.hide()
            return
        spacing = int(T.px(SPACING))
        if index < len(spans):
            gap = spans[index][1] - spacing / 2.0
        else:
            _key, left, width = spans[-1]
            gap = left + width + spacing / 2.0
        w = max(2, int(T.px(MARKER_W)))
        x = int(round(gap - self._offset - w / 2.0))
        x = _clamp(x, 0, max(0, self.width() - w))
        self._marker.setGeometry(x, 0, w, self.height())
        self._marker.show()
        self._marker.raise_()

    def _drag_begin(self, btn, global_pos: QPoint, press: QPoint | None = None) -> None:
        """按钮说它拖起来了：抓键盘（Esc 取消）、压一层握拳光标、发 `drag_started` 与第一下 `drag_moved`。
        `press` = 按下去的那一点（全局）；没给就当是起拖这一点。"""
        if self._drag_key:
            self.cancel_drag()
        self._drag_btn = btn
        self._drag_key = btn.key()
        self._drag_press = QPoint(press) if press is not None else QPoint(global_pos)
        btn.grabKeyboard()
        if not self._cursor_pushed:
            QApplication.setOverrideCursor(Qt.CursorShape.ClosedHandCursor)
            self._cursor_pushed = True
        QToolTip.hideText()
        btn.update()
        key = self._drag_key
        self.drag_started.emit(key)
        if self._drag_key == key:            # 接 drag_started 的那一头可能当场就取消了
            self.drag_moved.emit(key, QPoint(global_pos))

    def _drag_to(self, global_pos: QPoint) -> None:
        if self._drag_key:
            self.drag_moved.emit(self._drag_key, QPoint(global_pos))

    def _drag_drop(self, btn, global_pos: QPoint) -> None:
        """松手：先把这一趟收干净，再发 `drag_released`（接的那一头拿到的是一排干净的签）。"""
        key = self._drag_key
        if not key or btn is not self._drag_btn:
            btn._reset_drag(swallow=False)  # noqa: SLF001
            return
        self._end_drag(swallow=False)
        self.drag_released.emit(key, QPoint(global_pos))

    def _end_drag(self, *, swallow: bool) -> None:
        """拖的收尾只在这一处：放键盘、还光标（只还自己压的那一层）、收插入线、清状态。"""
        btn = self._drag_btn
        self._drag_btn = None
        self._drag_key = ""
        self._drag_press = None
        if btn is not None:
            try:
                btn._reset_drag(swallow=swallow)  # noqa: SLF001
            except RuntimeError:
                pass                         # 按钮已经被 Qt 收掉了
        if self._cursor_pushed:
            self._cursor_pushed = False
            QApplication.restoreOverrideCursor()
        self._marker_index = -1
        self._marker.hide()

    def _context(self, key: str, global_pos: QPoint) -> None:
        if key in self._buttons and not self._drag_key:
            self.context_requested.emit(key, QPoint(global_pos))

    def _on_app_state(self, state) -> None:
        if self._drag_key and state != Qt.ApplicationState.ApplicationActive:
            self.cancel_drag()

    def _clamp_offset(self) -> None:
        room = max(0, self.content_width() - max(0, self.width()))
        self._offset = _clamp(self._offset, 0, room)

    def _relayout(self) -> None:
        # 签多了 / 少了 / 变宽了：sizeHint 跟着变，告诉外面的布局重问一次（标题栏里这排只拿
        # 自己要的那么宽、后面接一段拖窗的空白，不重问的话加了签它也不长）
        width = self.content_width()
        if width != self._laid_width:
            self._laid_width = width
            self.updateGeometry()
        x = -self._offset
        h = self.height()
        for key in self._order:
            btn = self._buttons[key]
            size = btn.sizeHint()
            btn.resize(size)
            btn.move(x, max(0, (h - size.height()) // 2))
            x += size.width() + int(T.px(SPACING))
        self._sync_edges()
        if self._marker_index >= 0:
            self._place_marker()             # 滚了 / 签变宽了：插入线跟着挪到同一个缝上

    def _sync_edges(self) -> None:
        """哪一侧有被遮住的签，那一侧的指路标就摆出来（盖在签上面）；都露得全就都藏。"""
        width = self.width()
        zone_w = int(T.px(EDGE_ZONE_W))
        shown = {"left": self._offset > 0,
                 "right": self.content_width() - self._offset > width}
        for side, x in (("left", 0), ("right", width - zone_w)):
            zone = self._edges[side]
            if shown[side] and width > 0:
                zone.setGeometry(x, 0, zone_w, self.height())
                zone.show()
                zone.raise_()            # 新建的签是后来的子控件，不抬一下就压在它们底下
            else:
                zone.hide()

    def _edge_step(self, side: str) -> int:
        """那一侧贴着边、被遮住的那一签有多宽（含缝）；没有这样的签就退回滚轮那一格。"""
        spacing = int(T.px(SPACING))
        x = 0
        hit = 0
        for key in self._order:
            w = self._buttons[key].sizeHint().width()
            if side == "left":
                if x < self._offset:
                    hit = w + spacing       # 最后一个左边还没露全的
            elif x + w > self._offset + self.width():
                hit = w + spacing           # 第一个右边没露全的
                break
            x += w + spacing
        return hit or int(T.px(WHEEL_STEP))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._clamp_offset()
        self._relayout()
        if self._current:
            self.ensure_visible(self._current)

    def hideEvent(self, event) -> None:  # noqa: N802
        # 这排被藏起来（窗口关了、顶栏收了）：拖到一半的那一趟取消，别把握拳光标留在屏幕上
        self.cancel_drag()
        super().hideEvent(event)

    def wheelEvent(self, event) -> None:  # noqa: N802
        delta = event.angleDelta().x() or event.angleDelta().y()
        if not delta:
            event.ignore()
            return
        # 往上滚 = 内容往回（左）滚
        self.scroll_by(int(-delta / 120.0 * T.px(WHEEL_STEP)))
        event.accept()

    def changeEvent(self, event) -> None:  # noqa: N802
        # 换字号之后每一签的宽高要重量（颜色不用管——画的时候现取）
        if event.type() == QEvent.Type.StyleChange:
            self.setFixedHeight(int(T.px(TAB_H)))
            for btn in self._buttons.values():
                btn.updateGeometry()
            self._clamp_offset()
            self._relayout()
            self.update()
        super().changeEvent(event)
