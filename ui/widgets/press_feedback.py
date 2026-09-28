"""按下去的反馈：按钮往里凹一格、四周荡开一圈回声似的波纹（2026-09-26 用户点名）。

用户原话：「按键会往里凹，周边会出现回声一样的波澜」。除了返回键与侧栏那几颗，全应用的按钮都要。

两半分开做：
- **凹**：QSS 那五种 btnRole 早就有「按下上内边距 +1、下内边距 -1」（`ui/styles/widgets/buttons.qss`，
  `tests/test_ui_feedback_offscreen.py::test_pressing_a_button_sinks_it_by_one_pixel` 锁着）；
  画出来的按钮（`line_icons.IconButton` / `prompt_box.SendButton` / `quick_action_card.QuickActionCard` /
  `brain/visit_list.PlayMark`）在画图标与正文**之前**、画底**之后** `painter.translate(0, press_offset(self))`
  ——底不动、内容往下挪一格，看着就是被按进去了。`chat_bubbles.SuggestChip` 走 QSS（`pages/chat.qss`）。
- **波纹**：`attach(root)` 给树上每颗 `QAbstractButton` 的 `pressed` 接一个 `ripple(btn)`；
  `ripple` 在按钮所在的**顶层窗**上挂一层 `PressRipple`，从按钮边缘往外荡 `spread()` 像素、边荡边淡，
  `DURATION_MS` 之后自己藏起来、删掉。

**为什么波纹是顶层窗的子控件、不是按钮自己的子控件**：Qt 里子控件被父控件的矩形裁掉，
波纹要往按钮**外面**荡，挂在按钮名下就一根都看不见。所以它是 `btn.window()` 的直接子控件、
`raise_()` 到最上面、对鼠标透明（`WA_TransparentForMouseEvents`，松手那一下照常落在按钮上），
几何 = 按钮矩形换算到窗口坐标、四周各放大 `spread()`；按钮夹在滚动区里的再与视口相交
（`_viewport_clip`，顶层窗上的一层不受视口裁剪，不裁一刀，按钮滚出去一半时那圈会画到视口外）。
按钮矩形本身从路径里减掉（`QPainterPath.subtracted`），按钮的脸永远不被盖——盖了就是在按钮上蒙一层紫。
按钮换了顶层窗（眼睛的小浮层借走 / 还回页面控件）时上一圈收掉、在新窗上另起：拿老窗当坐标系去量
它在新窗里的位置，祖先链是断的，Qt5 上当场崩。

**为什么不用应用级事件过滤器统一接**：`eye_bubbles._watch_outside` 那条留档说得清楚——
「常驻的应用级过滤器要不得」（每一个事件都要过一遍它，还会和泡的「点了别处就收」那层搅在一起）。
这里改成挂在 `ui/styles/loader.wire_button_cursors` 上：那 40 多处调用点本来就在每页建完控件之后
跑一遍，波纹跟着手型光标一起接上，页面一行不用改。`attach` 重复调无害（接过的打了 `pressFx="on"`）。
不在任何页面那一遍射程里的（壳层直接建的内容区顶栏与它那排页签、现建现弹的快速跳转与规则窗、
人放文件时现建的附件小块、`set_options` 时现建的选项 chip）各自在建完控件时 `attach(self)` 一次
（2026-09-26 复核补的；`tests/test_press_feedback_offscreen.py` 建一扇真主窗口逐颗查）。
侧栏**不接**：它上面只剩导航项 / 搜索 / 头像块三种，全在 `EXCLUDED` 里（用户点名不要），
`Sidebar.__init__` 里因此没有 `attach`。

**接不到的、有意不接的**：
- 卡片网格右下角那个「···」是 `card_grid.CardDelegate` 画出来的一小块，不是控件，没有 `pressed`
  信号——不出波纹（它按下等于开菜单，菜单冒出来本身就是反馈）；
- `QCheckBox` / `QRadioButton`：勾选框不是「按键」，勾上那一下已经是反馈；
- 返回键：内容区顶栏那颗 `contentBack`，客户页 / 会话记录页页内那两颗打了 `pressFeedback="off"`；
- 侧栏的三种（`navItem` / `sidebarSearch` / `accountButton`）与眼睛头上的泡（`eyeBubbleKey`）：
  用户点名不要。名单在 `EXCLUDED`。
- 标题栏右上角的最小化 / 最大化-还原 / 关闭（`captionMin` / `captionMax` / `captionClose`，
  `ui/widgets/window_chrome.py`，2026-09-28 真无边框）：从窗边上荡出去一圈是坏掉的样子，
  Windows 自己那三颗也不荡，也不往里凹（贴靠布局那条路上它们收不到客户区的按下）。

颜色每次画的时候现取（`accent.primary`），不缓存——同 `arrow_marks` 那条：换主题只重抛光 QSS。
纯界面元素，一个字都不写（铁律 5 放行的那一档，同 `busy_spinner`）。零业务逻辑、零落库。
"""

from __future__ import annotations

import weakref

from PySide6.QtCore import QEasingCurve, QPoint, QRect, QRectF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPainterPath
from PySide6.QtWidgets import QAbstractButton, QAbstractScrollArea, QCheckBox, QRadioButton, QWidget

from bll.widgets.theme import RADIUS, T

#: 波纹往外荡多远（像素，字号 1.0 时的基准；实际取 `spread()`，随字号缩放）
SPREAD = 10
#: 荡一次多久（毫秒）
DURATION_MS = 220
#: 起始的不透明度（0–255），荡到最外圈时归零
ALPHA_MAX = 90
#: 按下去往里凹几格（画出来的按钮用；QSS 那五种角色在 buttons.qss 里也是 1）
SINK_PX = 1
#: 按 objectName 排除的：返回键、侧栏三种、眼睛头上的泡、标题栏右上角那三颗窗口键
EXCLUDED = frozenset({"contentBack", "navItem", "sidebarSearch", "accountButton", "eyeBubbleKey",
                      "captionMin", "captionMax", "captionClose"})
#: 接过波纹的按钮上打的记号（`attach` 重复调不重复接）
WIRED_PROP = "pressFx"
#: 按钮上写这个属性为 "off" = 不要波纹（页内的返回键这么用）
OPT_OUT_PROP = "pressFeedback"
#: 按钮上记着「此刻还在荡的那一圈」的弱引用
_RIPPLE_ATTR = "_press_ripple_ref"


def spread() -> int:
    """波纹往外荡多远（已按字号缩放）。"""
    return T.px(SPREAD)


def press_offset(btn) -> int:
    """画出来的按钮按下时内容往下挪几格。

    用法：画完底之后、画图标与正文之前 `painter.translate(0, press_offset(self))`。
    底不挪——挪了底就是整颗按钮往下跳，不是被按进去。
    """
    try:
        return SINK_PX if btn.isDown() else 0
    except (AttributeError, RuntimeError):
        return 0


def excluded(btn) -> bool:
    """这颗按钮是不是明写的例外（勾选框 / 单选、`EXCLUDED` 里的名字、`pressFeedback="off"`）。"""
    if isinstance(btn, (QCheckBox, QRadioButton)):
        return True
    try:
        return btn.objectName() in EXCLUDED or btn.property(OPT_OUT_PROP) == "off"
    except RuntimeError:
        return True


def is_wired(btn) -> bool:
    try:
        return btn.property(WIRED_PROP) == "on"
    except RuntimeError:
        return False


def attach(root: QWidget) -> int:
    """给 `root` 树上每颗还没接的、不在例外里的 `QAbstractButton` 接上波纹。返回这次接了几颗。

    `root` 自己是按钮也算。接过的打上 `pressFx="on"`，再调一遍不会接第二次。
    """
    buttons = list(root.findChildren(QAbstractButton))
    if isinstance(root, QAbstractButton):
        buttons.insert(0, root)
    wired = 0
    for btn in buttons:
        if is_wired(btn) or excluded(btn):
            continue
        btn.pressed.connect(_slot_for(btn))
        btn.setProperty(WIRED_PROP, "on")
        wired += 1
    return wired


def _slot_for(btn):
    """给这一颗按钮的 `pressed` 造一个槽。

    用闭包工厂而不是循环体里的 lambda：`lambda: ripple(btn)` 里的 `btn` 是迟绑定的，循环跑完之后
    每一颗按钮按下去荡的都是最后那一颗。
    """

    def _fire(*_args) -> None:
        ripple(btn)

    return _fire


def ripple(btn) -> None:
    """在 `btn` 四周荡一圈。置灰的不荡；同一颗按钮同一时刻只有一圈——还在荡就从头再来。"""
    try:
        if not btn.isEnabled():
            return
        win = btn.window()
    except RuntimeError:            # 底下的 C++ 对象已经没了
        return
    if win is None or win is btn:
        # 没有爹的按钮：它自己就是顶层窗，波纹只能挂在它名下，而整圈都在它的矩形外面
        # ——一根都画不出来，不白建一层
        return
    live = _live(btn)
    if live is not None:
        if live.same_window(btn):
            live.restart()
            return
        # 按钮换了顶层窗（眼睛的小浮层把页面控件借走 / 还回去），上一圈还挂在老窗名下：
        # 拿老窗当坐标系量它在新窗里的位置，祖先链是断的，Qt5 上当场崩。老的那一圈收掉，
        # 在它现在所在的窗上另起一圈
        live._finish()
    layer = PressRipple(btn, win)
    setattr(btn, _RIPPLE_ATTR, weakref.ref(layer))
    layer.start()


def _live(btn):
    """`btn` 上此刻还在荡的那一圈；没有（或已经藏了 / 删了）给 None。"""
    ref = getattr(btn, _RIPPLE_ATTR, None)
    layer = ref() if ref is not None else None
    if layer is None:
        return None
    try:
        return None if layer.isHidden() else layer
    except RuntimeError:            # 已经 deleteLater 掉了
        return None


def _accent() -> QColor:
    """波纹的颜色：强调色，现取。token 不在（主题表被人改坏）退一个中性灰，不抛。"""
    try:
        return QColor(T.token("accent.primary"))
    except (KeyError, AttributeError):
        return QColor("#8b94a6")


def _viewport_clip(btn, window):
    """`btn` 到 `window` 之间夹着滚动区（`QAbstractScrollArea`）时，视口在窗口坐标里的矩形
    （套了几层就取交集）；没有夹着给 None。

    波纹层挂在顶层窗上、不受视口裁剪：按钮滚出去一半时，不自己裁一刀，那一圈会画到视口边界外面
    ——看着像按钮下面的东西透了出来。只认「按钮真在这个视口里面」的那几层
    （走到的上一级正是它的 `viewport()`）：滚动条上的按钮不在视口里，不裁。
    """
    clip = None
    child, w = btn, btn.parentWidget()
    while w is not None and w is not window:
        if isinstance(w, QAbstractScrollArea) and child is w.viewport():
            vp = w.viewport()
            rect = QRect(vp.mapTo(window, QPoint(0, 0)), vp.size())
            clip = rect if clip is None else clip.intersected(rect)
        child, w = w, w.parentWidget()
    return clip


class PressRipple(QWidget):
    """一圈波纹：顶层窗上、盖着按钮四周 `spread()` 像素的那一块，只画按钮矩形**外面**。

    自己不接鼠标、不要焦点、不铺底（`WA_NoSystemBackground`——`render()` 进透明图时也是透明的）。
    动画驱动 `_progress` 从 0 到 1：圈从按钮边缘荡到 `spread()` 远、不透明度从 `ALPHA_MAX` 淡到 0，
    到头就 `_finish()`：藏起来、`deleteLater()`。
    """

    def __init__(self, btn: QAbstractButton, window: QWidget) -> None:
        super().__init__(window)
        self.setObjectName("pressRipple")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setAutoFillBackground(False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_ref = weakref.ref(btn)
        self._spread = spread()
        self._progress = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setDuration(DURATION_MS)
        self._anim.setEasingCurve(QEasingCurve(QEasingCurve.Type.OutCubic))
        self._anim.valueChanged.connect(self._on_value)
        self._anim.finished.connect(self._finish)
        self._face = QRect()
        self._place(btn)

    # ---------------------------------------------------------------- 对外

    def start(self) -> None:
        self._progress = 0.0
        self.raise_()
        self.show()
        self._anim.start()

    def restart(self) -> None:
        """同一颗按钮又按了一下：从头再荡一次。按钮可能已经挪过位置，几何重算。

        按钮已经不在这一层所在的窗里（被借到别的顶层窗去了）就不重算——量不出来，
        Qt5 上还会崩；这一圈直接收掉，`ripple()` 会在新窗上另起一圈。
        """
        self._anim.stop()
        btn = self._btn_ref()
        if btn is None or not self.same_window(btn):
            self._finish()
            return
        try:
            self._place(btn)
        except RuntimeError:
            pass
        self.start()

    def same_window(self, btn) -> bool:
        """`btn` 此刻的顶层窗还是不是这一层挂着的那扇。"""
        try:
            return self.parentWidget() is btn.window()
        except RuntimeError:
            return False

    def is_running(self) -> bool:
        return self._anim.state() == QVariantAnimation.State.Running

    def progress(self) -> float:
        return self._progress

    def set_progress(self, value: float) -> None:
        """把圈钉在某一步（用例渲染某一帧用；动画跑着时下一帧会盖掉它）。"""
        self._progress = max(0.0, min(1.0, float(value)))
        self.update()

    def button_rect(self) -> QRect:
        """按钮矩形（本地坐标）。没被视口裁过时就是四周各去掉 `spread()`；裁过之后按 `_place`
        记下的位置算——那时这一层已经不是「按钮四周各放 `spread()`」那么大了。"""
        return QRect(self._face)

    # ---------------------------------------------------------------- 内部

    def _place(self, btn) -> None:
        s = self._spread
        parent = self.parentWidget()
        top_left = btn.mapTo(parent, QPoint(0, 0)) if parent is not None else QPoint(0, 0)
        full = QRect(top_left, btn.size()).adjusted(-s, -s, s, s)
        clip = _viewport_clip(btn, parent) if parent is not None else None
        geo = full if clip is None else full.intersected(clip)
        if geo.isEmpty():
            # 按钮整颗滚出了视口：一根都不该画，留一块 0 大小的层就行
            geo = QRect(full.topLeft(), QSize(0, 0))
        # 按钮的脸在这一层里的位置：几何被视口裁过之后它不再是「四周各去掉 spread」，得单独记
        self._face = QRect(top_left - geo.topLeft(), btn.size())
        self.setGeometry(geo)

    def _on_value(self, value) -> None:
        try:
            self._progress = float(value)
        except (TypeError, ValueError):
            return
        self.update()

    def _finish(self) -> None:
        self._anim.stop()
        self.hide()
        self.deleteLater()

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        p = self._progress
        grow = p * float(self._spread)
        inner = QRectF(self.button_rect())
        outer = inner.adjusted(-grow, -grow, grow, grow)
        radius = float(T.px(RADIUS["button"])) + grow
        ring = QPainterPath()
        ring.addRoundedRect(outer, radius, radius)
        face = QPainterPath()
        face.addRect(inner)
        ring = ring.subtracted(face)            # 按钮的脸永远不画
        color = _accent()
        color.setAlpha(max(0, min(255, int(ALPHA_MAX * (1.0 - p)))))
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.fillPath(ring, color)
        finally:
            painter.end()
