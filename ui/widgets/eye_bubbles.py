"""点一下眼睛，它头上冒出来的那四个泡（2026-09-23 用户拍板；2026-09-25 随眼睛浮到桌面上）。

用户原话：「单击它的时候它头上会冒出四个泡，对话、格式、核对、工作台，点击就可以使用功能。」
2026-09-24 改版之后页面改了名，泡上的字跟着改成 **明言AI / 整理 / 核对 / 工作台**（只改名，
key 一个没动：chat / format / check / workbench）。

在此之前点眼睛只有一件事可做——展开对话栏，而 v0.2 起对话栏本来就常驻展开，于是那一下
**界面上什么都不变**，看着像点了个死物（用户反馈第 18 条就是这么来的）。现在点它是**选功能**。

口径：

1. **不是 QMenu**。这里只要四个按钮，用不着菜单的任何特性；用普通控件顺带绕开
   `main.py --selftest` 的菜单闸门与 Win7 那条 `QMenu.exec_` 雷区。
2. **它是眼睛名下的一扇小窗**（2026-09-25，D2）：`QWidget(eye, Tool|…)`。原先那句
   「父控件是眼睛的爹，不是眼睛自己——挂眼睛身上会被圆形遮罩裁掉」**作废**：眼睛现在是顶层窗、
   没有遮罩，泡挂在它名下是**有意的**——跟着它活、跟着它死、永远摆在它上面，主窗口最小化了也还在。
3. **顺序照用户说的来**，从上往下。不按「最常用的离眼睛最近」重排。
4. **摆不下就往下摆**，恒钳进眼睛那块屏的可用区（`eye_geometry.above_or_below`）。
5. **点别处收起来**，但**弹出层开着时不收**：人从泡上点开一个菜单或文件窗，底下这一层不能先没了。
   只在泡露着的时候往 QApplication 上挂过滤器，收起就摘掉，且只看鼠标按下。判「点在哪儿」看的是
   **那一下落在哪扇窗上**（`obj.window()`）：小浮层也是眼睛名下的窗，顺着爹往上找会一路找到眼睛，
   点小浮层就被当成了点眼睛。
6. **鼠标走开一会儿自己收**（2026-09-25，D11）：点在别的程序上的那一下根本到不了我们的过滤器，
   泡就会一直悬在桌面上。所以鼠标离开眼睛与泡 `eye.bubble_leave_ms` 之后自己收（弹出层 / 模态开着时
   不收，再等一轮）。
7. **配色是眼睛那一族蓝**（2026-09-25 用户「把小眼睛换回本来的蓝配色」）：泡上的线条图标、悬停与
   按下的底色都取 `eye.*`，写明的唯一例外（`tests/test_single_accent.py`）。图标只从
   `line_icons` 取，一枚都不另画。

纯文字，无 emoji 无象形字符（铁律 5）。零业务逻辑：它只发一个 key 出去，干什么由壳层决定。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QRectF, QSize, QTimer, Qt, Signal
from PySide6.QtGui import QPainter, QPainterPath, QRegion
from PySide6.QtWidgets import QApplication, QPushButton, QVBoxLayout, QWidget

from bll.version import AI_NAME
from bll.widgets.theme import T
from ui.widgets import eye_geometry as geo
from ui.widgets import eye_paint as paint
from ui.widgets.eye_assistant import EYE_DEFAULTS, POPUP_FLAGS, show_quietly
from ui.widgets.line_icons import line_icon
from ui.widgets.window_corners import rounded_mask

#: 四个泡：(key, 泡上的字, 悬停时的一句说明)。
#: **前三个 key 与壳层的页面 key 一致**（chat / format / check）——小浮层借的就是那几页的
#: 控件，key 对不上就借错东西；`workbench` 不是某一页，是「回到完整的工作界面」。
#:
#: 为什么这张表写在代码里而不是 config（铁律 4 的边界）：每一条都硬接着一段代码
#: （借哪一页的哪几件控件、点了之后干什么），配置里改一个字并不会改行为——
#: 「旋钮转了没反应比没有旋钮糟」。真正是限值的那几项（浮层多大、泡多久自己收）才进 ui.yaml。
BUBBLES: tuple[tuple[str, str, str], ...] = (
    ("chat", AI_NAME, "开一个小对话框：文件拖进去、问它，做好的文件也直接给你"),
    ("format", "整理", "开一个小转格式框：放文件、选转成什么格式、改转换规则"),
    ("check", "核对", "开一个小核对框：两个框各放一份，点核对出报告"),
    ("workbench", "工作台", "收起小窗口，回到完整的工作界面（主窗口最小化着也会把它拉回来）"),
)

#: 泡上那枚线条图标（`line_icons` 的名字）。明言AI 用对话泡——眼睛就在它底下，再画一只眼睛是重复
_ICONS = {"chat": "chat", "format": "format", "check": "check", "workbench": "workbench"}


class _BubbleChip(QPushButton):
    """一个泡：字 + 左边一枚眼睛蓝的线条图标。按下去底色变蓝时图标换成白的，不然蓝压蓝就没了。"""

    def __init__(self, key: str, caption: str, tip: str, parent: QWidget) -> None:
        super().__init__(caption, parent)
        self.setObjectName("eyeBubbleKey")
        self.setProperty("bubbleKey", key)
        self.setToolTip(tip)
        self.setAccessibleName(caption)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._icon_name = _ICONS.get(key, "chat")
        self.pressed.connect(self._sync_icon)
        self.released.connect(self._sync_icon)
        self._sync_icon()

    def _sync_icon(self) -> None:
        side = T.px(16)
        token = "text.onBrand" if self.isDown() else "eye.body"
        self.setIcon(line_icon(self._icon_name, size=side, token=token))
        self.setIconSize(QSize(side, side))

    def changeEvent(self, event) -> None:  # noqa: N802
        # 换主题 / 换字号：图标是烙进位图的颜色，要重画一枚（同 line_icons.bind_icon 那条）
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.FontChange):
            self._sync_icon()
        super().changeEvent(event)


class EyeBubbleMenu(QWidget):
    """眼睛头上那一列泡：眼睛名下的一扇透明小窗，里面四颗浮着的泡。"""

    #: 点了哪个泡（值取 BUBBLES 的 key）
    picked = Signal(str)

    #: 泡与泡之间的空；泡离眼睛的底盘看着多远
    _GAP = 8

    def __init__(self, owner: QWidget | None = None) -> None:
        super().__init__(owner, POPUP_FLAGS)
        self.setObjectName("eyeBubbleMenu")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        # 不抢焦点的窗从来不是「活动窗口」，Qt 缺省只给活动窗口弹悬停说明——眼睛上那句「双击打开明言AI、拖我换位置」、泡上的说明在真机上一次都不会出现（P7 复核实测）。这个属性让它照弹
        self.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._filtering = False
        #: 冲着哪只眼睛冒的。**点在它身上不算「点了别处」**——眼睛自己会切换，
        #: 这边再收一次的话，「点眼睛收起来」会变成「收起来又立刻冒出来」。
        self._eye: QWidget | None = owner
        #: 鼠标此刻在眼睛上 / 在泡上（两处都不在才开始数「走开多久」）
        self._over_eye = False
        self._over_menu = False
        #: 四周留给软阴影的空
        self._margin = T.px(10)

        col = QVBoxLayout(self)
        col.setContentsMargins(self._margin, self._margin, self._margin, self._margin)
        col.setSpacing(T.px(self._GAP))

        self._buttons: list[QPushButton] = []
        for key, caption, tip in BUBBLES:
            btn = _BubbleChip(key, caption, tip, self)
            btn.clicked.connect(lambda _=False, k=key: self._pick(k))
            col.addWidget(btn)
            self._buttons.append(btn)

        self._leave_timer = QTimer(self)
        self._leave_timer.setSingleShot(True)
        self._leave_timer.setInterval(int(EYE_DEFAULTS["bubble_leave_ms"]))
        self._leave_timer.timeout.connect(self._on_leave_timeout)

        self.adjustSize()
        self.hide()

    # ---------------------------------------------------------------- 对外

    def buttons(self) -> list[QPushButton]:
        """四个泡本身（自检与用例要看上面写的字）。"""
        return list(self._buttons)

    @staticmethod
    def keys() -> list[str]:
        return [key for key, _caption, _tip in BUBBLES]

    def point_at(self, eye) -> None:
        """摆到眼睛头上。上面挤不下就摆到它脚下，两种情形都钳进眼睛那块屏的可用区。"""
        if eye is None:
            return
        self.adjustSize()
        anchor = eye.body_geometry() if hasattr(eye, "body_geometry") else eye.geometry()
        area = eye.area() if hasattr(eye, "area") else anchor
        # 窗口四周那圈留给阴影的空不算间距
        gap = T.px(self._GAP) - self._margin
        self.move(geo.above_or_below(area, anchor, self.size(), gap, 0))

    def show_at(self, eye) -> None:
        self._eye = eye
        self.point_at(eye)
        show_quietly(self)
        self.raise_()
        self._watch_outside(True)
        # 冒出来的那一刻鼠标多半正压在眼睛上（刚点的它）；不在的话（程序替人点的）照样开始数
        self._over_eye = bool(eye is not None and getattr(eye, "underMouse", lambda: False)())
        self._sync_leave_timer()

    def set_leave_ms(self, ms: int) -> None:
        """鼠标离开眼睛与泡多久之后泡自己收（`eye.bubble_leave_ms`，壳层每次冒之前现读一次）。"""
        try:
            self._leave_timer.setInterval(max(1, int(ms)))
        except (TypeError, ValueError):
            self._leave_timer.setInterval(int(EYE_DEFAULTS["bubble_leave_ms"]))

    def leave_ms(self) -> int:
        return self._leave_timer.interval()

    def note_hover(self, inside: bool) -> None:
        """眼睛那边报「鼠标进来了 / 走了」（接 `EyeAssistant.hovered`）。"""
        self._over_eye = bool(inside)
        self._sync_leave_timer()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt 的名字
        self._leave_timer.stop()
        self._watch_outside(False)
        # 点了一颗泡、泡在鼠标底下藏起来：真机上未必还有一个「鼠标离开」送到这扇已藏的窗，
        # 这个标记留着的话下次冒出来就永远不开始数、泡永远不自己收（P7 复核）。藏了就当鼠标不在上面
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

    # ---------------------------------------------------------------- 画与遮罩

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        """每颗泡底下一层软阴影（泡本身由 QSS 画）。没开桌面合成（Win7 经典主题）时不画。"""
        if not paint.composition_enabled():
            return
        radius = float(T.px(16))
        p = QPainter(self)
        try:
            for btn in self._buttons:
                r = QRectF(btn.geometry())
                paint.paint_soft_shadow(
                    p, lambda g, r=r: _pill(r, radius, g), spread=T.px(6), dy=T.px(1))
        finally:
            p.end()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._sync_mask()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._sync_mask()

    def _sync_mask(self) -> None:
        """没开桌面合成时透明的地方会变黑：只留四颗泡本身（同眼睛的圆形遮罩那条）。"""
        if paint.composition_enabled():
            if not self.mask().isEmpty():
                self.clearMask()
            return
        region = QRegion()
        for btn in self._buttons:
            region = region.united(rounded_mask(btn.geometry(), T.px(16)))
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
            # 人从泡上点开了菜单或对话框：这一层不能先没了，再等一轮
            self._leave_timer.start()
            return
        self.hide()

    def _watch_outside(self, on: bool) -> None:
        """只在泡露着的时候盯着「点了别处」。收起就摘掉——常驻的应用级过滤器要不得。"""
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
            # 人从泡上点开了菜单或对话框，这一层不能先没了
            return False
        if not isinstance(obj, QWidget):
            # **真鼠标按下时第一个收到事件的是 QWidgetWindow（QWindow，不是 QWidget）**。
            # 照着它判的话「点在泡上」会被当成「点了别处」，按下那一刻泡就没了，松手时那颗按钮
            # 已经不在，clicked 永远不发——而 `btn.click()` 写的用例照样全绿（它不经过应用级过滤器）。
            # 这一下等会儿还会以 QWidget 的身份再来一趟，到那时再判（2026-09-23 复核实跑逮到）。
            return False
        # 看这一下落在哪扇窗上（D11）。小浮层也是眼睛名下的窗，顺着爹往上找会一路
        # 找到眼睛——点小浮层就被当成了点眼睛，泡永远收不掉
        top = obj.window()
        if top is self or (self._eye is not None and top is self._eye):
            return False
        self.hide()
        return False        # 不吃掉这一下：人点的是下面那个控件，该照常生效


def _pill(rect: QRectF, radius: float, grow: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(rect.adjusted(-grow, -grow, grow, grow), radius + grow, radius + grow)
    return path
