"""眼睛助手：浮在桌面最上层的那只小眼睛（2026-09-25 起，P7「小眼睛上桌面」）。

定位（2026-08-28 用户反馈第 3 条「左下角的眼睛互动感太弱，也不能调位置」、
第 5 条「切到词典/话术库时眼睛需要作为 AI 小助手起指引作用」）。它有三样东西：

1. **能拖**：拖到任意位置，松手锚到最近的角、记下到那个角的真实距离，存进 ui.yaml，下次还在那儿；
2. **会说话**：切到陌生页面时冒一个气泡讲三句以内的人话，带「知道了 / 别再提示」；
3. **有状态**：闲着 / 在想 / 在说 / 出错——一眼看出 AI 在干什么（状态是底盘外面那一圈）。

**2026-09-25 浮到桌面上**（用户原话：「右下角一直存在着一个ai助手的图标……这个助手就是我们的
小眼睛，功能以及设计好了，就是美术风格要统一，以及要在所有窗口之上悬浮，可以像豆包ai一样在
应用最小化的时候依然存在于桌面上」；同日「把小眼睛换回本来的蓝配色，现在的橙色配色弃用了」）。
由此推翻了原先文件头那两条（2026-08-28 起）：
- ~~「不能放进布局……它是 MainWindow 中央控件的无布局子控件，靠 raise_() 浮在最上层」~~——
  子控件跟着主窗口一起最小化，豆包那样的悬浮球做不出来。现在它是**没有父控件的顶层窗口**
  （`Tool | 无边框 | 置顶 | 不抢焦点`，半透明，显示时不激活，关窗不算「最后一扇窗」），
  泡、说话气泡、小浮层都是**它名下的窗口**（`QWidget(eye, Tool|…)`）：跟着它活、跟着它死，
  永远摆在它上面；绝不挂在主窗口名下——Windows 上挂在主窗口名下的窗会跟着主窗口一起最小化。
- ~~「圆外要能点穿：用 setMask 切成圆形」~~——半透明窗口的透明像素本来就点得穿（Windows 上的
  分层窗口按像素判），遮罩反而会把软阴影裁掉。**只在没开桌面合成时**（Win7 经典主题 / 关了 Aero）
  退回圆形遮罩、不画阴影（`eye_paint.composition_enabled`），那时透明像素会变黑。
- 「窗口缩放要钳位」变成「**按屏幕的可用区钳位**」：位置存「角 + 到那个角的距离 + 哪块屏」，
  量的是那块屏去掉任务栏之后的可用区（`eye_geometry`），不再是主窗口——主窗口最小化了，
  拿它的宽高去钳，眼睛会被钳进一个看不见的矩形里。那块屏拔掉了就落在还在的屏上，名字留着。
- 缺省位置从「右下角 (16, 96)」改成「右下角 (0, 200)」：横向 0 = 贴着屏幕右边，画成得到那种
  半胶囊的边签；200 让开 Windows 右下角弹通知的那一块。原先那个 96 是为了让开主窗口底部两条栏，
  浮到桌面上之后那条理由不存在了。
- 「颜色一律读 token」照旧（v0.1 在 paintEvent 里硬编码了三处 QColor，切浅色时眼睛还是深色的）；
  画法全在 `eye_paint`，颜色是写明的唯一例外 `eye.*` 那一族蓝（`tests/test_single_accent.py`）。

**单击与双击**：单击在**松手那一刻**就发 `clicked`（旧契约，冒四个泡；自检、右键菜单、几条用例都
同步依赖它），双击另发 `double_clicked`（开对话）。没有「等双击间隔过了再算单击」——那会给最常用的
一下平白加 400 多毫秒；代价是双击时泡会闪一下（第一下冒出来、双击那一下收掉），只闪两次点击之间
那一百多毫秒。双击后面还跟着一次松手，那一次没有对应的按下，`_drag_from is None` 一句就挡掉。

**离屏平台的一个坑**（2026-09-25 实测，两个绑定都一样）：离屏平台**不认**「显示时不激活」，
显示任何非提示窗都会把它变成活动窗口——眼睛一出来，主窗口输入框里的焦点就没了。所以显示这几扇
小窗一律走 `show_quietly`：显示之前谁是活动窗口，显示之后把它交还。真 Windows 上这一下是对已经在
前台的窗口再激活一次，什么都不变。

纯界面：它只发信号、只存自己的位置；要干什么由壳层（`activity/eye_controller.py`）决定。
"""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QPainter, QPainterPath, QRegion
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from bll.version import AI_NAME
from bll.widgets.theme import T, tokens
from ui.widgets import eye_geometry as geo
from ui.widgets import eye_paint as paint

#: 眼睛那一段配置的代码层缺省。**必须与 config/ui.example.yaml 的 eye 段逐格相等**
#: （tests/test_eye_free_position.py 锁着）：升级上来的机器那份 ui.yaml 是当初写出来的，
#: 新加的键一行都读不到，不给代码层缺省就是「眼睛在老机器上一句话不说地退回怪样子」
#: （这个坑本仓踩过六次）。
EYE_DEFAULTS = {
    "enabled": True,
    "corner": "br",
    "offset": [0, 200],
    "screen": "",
    "edge_snap": 12,
    "bubble_leave_ms": 2500,
    "alert_hold_ms": 8000,
    "notice_ms": 6000,
}

#: 数字那几格的上下限（写歪了夹进来，不让一个 0 或负数把泡变成一闪就没）
_LIMITS = {
    "edge_snap": (0, 64),
    "bubble_leave_ms": (500, 60000),
    "alert_hold_ms": (0, 60000),        # 0 = 出错的红圈不留，紧跟着的「闲着」立刻冲掉它
    "notice_ms": (500, 60000),
}

#: 吸附角
CORNERS = ("bl", "br", "tl", "tr")

#: 状态与它的中文说明（给读屏与提示用）。外圈颜色在 `eye_paint.RING_TOKENS`。纯文字（铁律 5）。
_STATES = {
    "idle": "",
    "thinking": "正在想",
    "speaking": "正在回答",
    "alert": "有问题要看",
    "busy": "正在忙",
}

#: 眼睛、四个泡、说话气泡共用的窗口标志（D1）：工具窗（不进任务栏与 Alt-Tab）、无边框、置顶、
#: **不抢焦点**——点眼睛不该把人正在打字的那个程序的焦点抢走（豆包那颗球就是这样）。
#: 小浮层不用这一套：它里面要打字，见 `eye_dock.py`。
POPUP_FLAGS = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
               | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)


def eye_setting(key: str):
    """现读 `ui.yaml` 的 `eye.<key>`（铁律 4：每次用都现读，改完即生效）。

    按缺省值的类型收：开关只认真假、数字夹进 `_LIMITS`、偏移要两个不小于 0 的整数、角只认那四个。
    读不出、写歪了一律给缺省，绝不抛——眼睛起不来比眼睛摆歪了糟得多。
    """
    default = EYE_DEFAULTS[key]
    try:
        from bll.config import is_legacy_eye_offset, load_ui_config

        cfg = load_ui_config() or {}
        raw = ((cfg.get("eye") if isinstance(cfg, dict) else None) or {}).get(key, default)
        if key == "offset" and is_legacy_eye_offset(cfg, raw):
            # 老模板那个按主窗口量的 [16, 96]：当没设过（同 migrate_ui_config 的判据，见 bll/config）
            raw = default
    except Exception:  # noqa: BLE001 - 配置模块没就绪 / 文件坏了，照缺省
        return list(default) if isinstance(default, list) else default
    return _coerce(key, raw)


def _coerce(key: str, raw):
    default = EYE_DEFAULTS[key]
    try:
        if isinstance(default, bool):
            return bool(raw) if isinstance(raw, (bool, int)) else default
        if isinstance(default, int):
            if isinstance(raw, bool) or raw is None:
                return default
            lo, hi = _LIMITS.get(key, (-(10 ** 9), 10 ** 9))
            return max(lo, min(hi, int(raw)))
        if isinstance(default, list):
            # 只认两个数的列表：写成一句话「16,96」时逐字取会得到 [1, 6]（P7 复核实测）
            if not isinstance(raw, (list, tuple)) or len(raw) < 2:
                return list(default)
            return [max(0, int(raw[0])), max(0, int(raw[1]))]
        value = "" if raw is None else str(raw).strip()
        if key == "corner":
            return value if value in CORNERS else default
        return value
    except (TypeError, ValueError, IndexError, KeyError, OverflowError):
        # OverflowError：yaml 里的 `.inf` / `1.0e+400` 读出来是无穷大，int() 抛的是它不是 ValueError——
        # 漏了它，offset 写成无穷大时整个程序起不来（2026-09-25 真 ui.yaml 被写坏时实见）
        return list(default) if isinstance(default, list) else default


def show_quietly(widget: QWidget) -> None:
    """显示一扇不该抢焦点的小窗，并把活动窗口交还给显示之前那一扇（见文件头「离屏平台的一个坑」）。

    显示之前没有活动窗口（人正用着别的程序）就什么都不交——更不许把我们的窗口拽到前台。
    """
    app = QApplication.instance()
    before = app.activeWindow() if app is not None else None
    widget.show()
    if before is None or before is widget:
        return
    try:
        if not before.isHidden():
            before.activateWindow()
    except RuntimeError:
        pass            # 那扇窗已经没了


def rounded_mask(rect: QRect, radius: float) -> QRegion:
    """圆角矩形遮罩（没开桌面合成时给泡与气泡用：透明的角会变黑，只好切掉）。"""
    path = QPainterPath()
    path.addRoundedRect(QRectF(rect), float(radius), float(radius))
    return QRegion(path.toFillPolygon().toPolygon())


def _cursor_pos() -> QPoint:
    """鼠标在屏幕上的位置。单拆一个函数，用例好换掉它（离屏平台的鼠标不会动）。"""
    return QCursor.pos()


class EyeAssistant(QWidget):
    """桌面上那只眼睛。**没有父控件**（D1），由壳层的 `EyeController` 持有。"""

    #: 单击（松手那一刻就发）：壳层接去冒四个泡
    clicked = Signal()
    #: 双击：壳层接去开对话
    double_clicked = Signal()
    #: 鼠标进 / 出眼睛（四个泡接去管「鼠标走开多久自己收起」）
    hovered = Signal(bool)
    #: 说话气泡里的动作被点了（如「知道了」「别再提示」）
    bubble_action = Signal(str)
    #: 右键菜单里的动作（show_main / chat / hide / reset_tips），壳层负责真正执行并存配置
    menu_action = Signal(str)
    #: 眼睛所在那块屏的可用区变了（任务栏挪了 / 改了高、改分辨率 / 缩放、换到另一块屏）。
    #: 眼睛自己已经重摆了；壳层接去让小窗 / 半屏窗也照新可用区重摆（P7 复核：原先只有眼睛跟着动）
    area_changed = Signal()

    #: 底盘直径、四周留给软阴影与状态外圈的空（像素，随字号缩放前）。窗口是 (44 + 2×10) 见方
    _DISC = 44
    _PAD = 10
    #: 追鼠标的节奏：鼠标 2 秒内动过、或者正在想 / 在忙（外圈要转）时 60ms，否则退到 400ms
    _TRACK_MS = 60
    _IDLE_MS = 400
    _ACTIVE_S = 2.0
    #: 在想 / 在忙时外圈每一拍转多少度
    _SPIN_STEP = 12
    #: 多久重查一次桌面合成开没开（秒）。Win7 上换主题会把它开开关关
    _COMPOSITION_RECHECK_S = 5.0
    #: 钟。单拆出来是为了让用例换掉它（`eye._now = lambda: t`）
    _now = staticmethod(time.monotonic)

    def __init__(self, *, screens_provider=None) -> None:
        super().__init__(None, POPUP_FLAGS)
        self.setObjectName("eyeAssistant")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        # 不抢焦点的窗从来不是「活动窗口」，Qt 缺省只给活动窗口弹悬停说明——眼睛上那句「双击打开明言AI、拖我换位置」、泡上的说明在真机上一次都不会出现（P7 复核实测）。这个属性让它照弹
        self.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        # 关窗口不等于退程序：它不算「最后一扇窗」（Tool 窗缺省就不算，写明更稳）
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setWindowTitle(AI_NAME)
        side = T.px(self._DISC + 2 * self._PAD)
        self.setFixedSize(side, side)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip(f"单击选功能：{AI_NAME}、整理、核对、工作台。双击打开{AI_NAME}对话。拖我换位置")

        self._screens_provider = screens_provider or geo.live_screens
        self._screen_name = ""
        self._corner = EYE_DEFAULTS["corner"]
        self._margin = (int(EYE_DEFAULTS["offset"][0]), int(EYE_DEFAULTS["offset"][1]))
        #: 贴着哪条屏幕边（"left" / "right"），空串 = 圆盘
        self._edge = ""
        self._angle = 0.6
        self._offset = 0.0
        self._spin = 0.0
        self._state = "idle"
        self._drag_from: QPoint | None = None
        self._moved = False
        self._bubble: EyeBubble | None = None
        #: 挂在它身上、要跟着它走的那几层（四个泡）。**只此一份清单**（2026-09-23）
        self._popups: list[QWidget] = []
        #: 桌面合成开着吗（没开 = Win7 经典主题：退回圆形遮罩、不画阴影）
        self._composited = True
        self._comp_checked = -1e9
        self._last_cursor = QPoint(-99999, -99999)
        self._cursor_at = self._now()
        self._hooked_handle = None
        self._hooked_screen = None

        # 追鼠标：显示时开、藏起来就停（常驻的 60ms 计时器会让整个进程永远闲不下来）
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        # 出错的红圈至少亮这么久（D13）：紧跟着的「闲着」不许当场把它冲掉
        self._alert_timer = QTimer(self)
        self._alert_timer.setSingleShot(True)
        self._alert_timer.timeout.connect(self._on_alert_hold_over)
        # 说话气泡自己收起（主窗口最小化时那句说明）
        self._hush_timer = QTimer(self)
        self._hush_timer.setSingleShot(True)
        self._hush_timer.timeout.connect(self.hush)

    # ---------------------------------------------------------------- 屏幕与位置

    def set_screens_provider(self, provider) -> None:
        """换掉「眼下有哪几块屏」的来源（用例拿几块手写的屏来测多屏）。"""
        self._screens_provider = provider or geo.live_screens
        self.reposition()

    def area(self) -> QRect:
        """眼睛所在那块屏的可用区：存下来的屏 > 眼睛现在压着的那块 > 离它最近的 > 主屏。"""
        at = self.geometry().center() if self.isVisible() else None
        got = geo.pick_area(self._screens(), self._screen_name, at)
        if got is None:
            # 一块屏都数不出来（极少见：拔屏的那一瞬间）。给一块够大的假区，别让算术除零
            return QRect(0, 0, 1280, 720)
        return QRect(got[1])

    def screen_name(self) -> str:
        return self._screen_name

    def set_screen_name(self, name: str) -> None:
        """记下停在哪块屏上。那块屏不在也照记——插回来就回到那块上（D9）。"""
        self._screen_name = str(name or "")

    def set_corner(self, corner: str, margin: tuple[int, int] | None = None) -> None:
        self._corner = corner if corner in CORNERS else EYE_DEFAULTS["corner"]
        if margin:
            self._margin = (max(0, int(margin[0])), max(0, int(margin[1])))
        self.reposition()

    def corner(self) -> str:
        return self._corner

    def margin(self) -> tuple[int, int]:
        return self._margin

    def edge(self) -> str:
        """现在贴着哪条屏幕边（"left" / "right"），空串 = 按圆盘画。"""
        return self._edge

    def reposition(self) -> None:
        """按「角 + 距离 + 哪块屏」摆好，恒钳进那块屏的可用区。**正在拖的时候不动**。"""
        if self._drag_from is not None and self._moved:
            return
        area = self.area()
        self.move(geo.anchor_pos(area, self.size(), self._corner, self._margin))
        self._apply_edge()
        self._follow_popups()

    def drop_at(self, pos: QPoint) -> None:
        """拖完松手：停在 `pos`，锚到那块屏上最近的角，边距取实际落点（离边太近就吸成贴边）。

        用户反馈第 18 条「小眼睛没法放在除了四个角之外其他的位置」的修法照旧：记的是到最近那个角的
        **真实距离**，不是只换角。拖到哪块屏上就记那块屏的名字。
        """
        self.move(pos)
        got = geo.pick_area(self._screens(), at=self.geometry().center())
        if got is not None:
            self._screen_name, area = got[0], QRect(got[1])
        else:
            area = self.area()
        rect = self.geometry()
        corner = geo.nearest_corner(area, rect)
        margin = geo.snap_margin(geo.margin_for(area, rect, corner), eye_setting("edge_snap"))
        self._corner, self._margin = corner, margin
        self.reposition()
        self._save_position()

    def _screens(self) -> list:
        try:
            return list(self._screens_provider() or [])
        except Exception:  # noqa: BLE001 - 屏幕列表正在变（拔屏那一刻），先按没有算
            return []

    def _apply_edge(self) -> None:
        edge = geo.edge_of(self._corner, self._margin) if self._composited else ""
        if edge != self._edge:
            self._edge = edge
            self.update()

    def body_geometry(self) -> QRect:
        """底盘（圆盘或贴边半胶囊）在屏幕上的矩形——泡与气泡照着它摆，不照着窗口四周那圈空。"""
        body = self._body_rect().toAlignedRect()
        return QRect(self.geometry().topLeft() + body.topLeft(), body.size())

    def attach_popup(self, widget: QWidget) -> None:
        """让某一层跟着眼睛走（它得有 `point_at(eye)`）。壳层建好四个泡之后调一次。"""
        if widget is not None and widget not in self._popups:
            self._popups.append(widget)

    def _follow_popups(self) -> None:
        """眼睛挪了：把跟着它的那几层重新摆一遍。露着的才摆。"""
        if self._bubble is not None and not self._bubble.isHidden():
            self._bubble.point_at(self)
        for widget in self._popups:
            try:
                if not widget.isHidden():
                    widget.point_at(self)
            except RuntimeError:
                pass        # 控件已经销毁（关窗时）

    def refresh_metrics(self) -> None:
        """字号换了：窗口跟着换大小，再摆一遍（设置页改外观之后由壳层调）。"""
        side = T.px(self._DISC + 2 * self._PAD)
        if self.width() != side:
            self.setFixedSize(side, side)
        self._sync_mask()
        self.reposition()
        self.update()

    # ---------------------------------------------------------------- 状态

    def set_state(self, state: str) -> None:
        """idle / thinking / speaking / alert / busy。认不出的状态回落 idle。

        **出错的红圈至少亮 `eye.alert_hold_ms`**（D13）：对话页出错时先报 alert，紧跟着这一轮收尾
        又报 idle——原先 idle 当场把 alert 冲掉，红圈一次都没被人看见过。现在 alert 之后来的 idle
        先等一等；在想 / 在忙 / 在说这些是新的事，照常当场生效。
        """
        state = state if state in _STATES else "idle"
        if self._state == "alert" and state == "idle":
            hold = eye_setting("alert_hold_ms")
            if hold > 0:
                if not self._alert_timer.isActive():
                    self._alert_timer.start(hold)
                return
        self._alert_timer.stop()
        self._apply_state(state)

    def _apply_state(self, state: str) -> None:
        self._state = state
        self._retime()
        self.update()

    def _on_alert_hold_over(self) -> None:
        if self._state == "alert":
            self._apply_state("idle")

    def state(self) -> str:
        return self._state

    def set_look(self, angle: float) -> None:
        """让它看向某个方向（弧度）。AI 流式输出时看向对话栏。"""
        self._angle = angle
        self._offset = 1.0
        self.update()

    def look_at(self, widget: QWidget) -> None:
        """看向某个控件（比记弧度直观）。"""
        if widget is None or not widget.isVisible():
            return
        target = widget.mapToGlobal(widget.rect().center())
        here = self.geometry().topLeft() + self._eye_center().toPoint()
        dx, dy = target.x() - here.x(), target.y() - here.y()
        if math.hypot(dx, dy) >= 1.0:
            self.set_look(math.atan2(dy, dx))

    # ---------------------------------------------------------------- 追鼠标

    def _wants_fast(self, now: float) -> bool:
        return self._state in ("thinking", "busy") or (now - self._cursor_at) < self._ACTIVE_S

    def _retime(self) -> None:
        """按现在该有的节奏重设计时器间隔。藏着的时候不开（hideEvent 停了它）。"""
        if self.isHidden():
            return
        want = self._TRACK_MS if self._wants_fast(self._now()) else self._IDLE_MS
        if not self._timer.isActive():
            self._timer.start(want)
        elif self._timer.interval() != want:
            self._timer.setInterval(want)

    def _tick(self) -> None:
        if self.isHidden():
            self._timer.stop()
            return
        now = self._now()
        pos = _cursor_pos()
        if pos != self._last_cursor:
            self._last_cursor = QPoint(pos)
            self._cursor_at = now
        dirty = False
        if self._state in ("thinking", "busy"):
            self._spin = (self._spin + self._SPIN_STEP) % 360.0
            dirty = True
        # 拖动中或正在想 / 正在说话时不追鼠标（那时它该看着该看的地方）
        if self._drag_from is None and self._state not in ("thinking", "speaking"):
            center = self.geometry().topLeft() + self._eye_center().toPoint()
            dx, dy = pos.x() - center.x(), pos.y() - center.y()
            dist = math.hypot(dx, dy)
            if dist >= 1.0:
                angle, offset = math.atan2(dy, dx), min(1.0, dist / 240.0)
                if abs(angle - self._angle) > 1e-3 or abs(offset - self._offset) > 1e-3:
                    self._angle, self._offset = angle, offset
                    dirty = True
        if dirty:
            self.update()
        if now - self._comp_checked > self._COMPOSITION_RECHECK_S:
            self._sync_composition()
        want = self._TRACK_MS if self._wants_fast(now) else self._IDLE_MS
        if self._timer.interval() != want:
            self._timer.setInterval(want)

    # ---------------------------------------------------------------- 桌面合成（Win7 兜底）

    def _sync_composition(self) -> None:
        self._comp_checked = self._now()
        comp = bool(paint.composition_enabled())
        if comp != self._composited:
            self._composited = comp
            self._apply_edge()
            self.update()
        self._sync_mask()

    def _ring_box(self) -> QRect:
        """圆盘连同状态外圈（及外圈底下垫的那道底色）所占的正方形。"""
        pad, disc = T.px(self._PAD), T.px(self._DISC)
        room = T.px(paint.RING_GAP) * 2 + T.px(paint.RING_WIDTH)
        return QRect(pad - room, pad - room, disc + 2 * room, disc + 2 * room)

    def _sync_mask(self) -> None:
        if self._composited:
            if not self.mask().isEmpty():
                self.clearMask()
        else:
            self.setMask(paint.circle_mask(self._ring_box()))

    # ---------------------------------------------------------------- 交互

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_from = event.position().toPoint()
            self._moved = False
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_from is None:
            return
        delta = event.position().toPoint() - self._drag_from
        if not self._moved and delta.manhattanLength() < 4:
            return          # 手抖不算拖动，否则点一下就被当成拖
        self._moved = True
        self._cursor_at = self._now()
        self.move(self.pos() + delta)
        self._follow_popups()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._drag_from is None:
            # 双击后面跟着的那一次松手（没有对应的按下）：吞掉，别再算一次单击（D3）
            return
        was_drag = self._moved
        self._drag_from = None
        self._moved = False
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        if was_drag:
            self.drop_at(self.pos())
        elif event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        """双击 = 开对话。**不调 super**：那会把它再当成一次按下，后面的松手就成了第二次单击。"""
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self._drag_from = None
        self._moved = False
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.double_clicked.emit()

    def enterEvent(self, event) -> None:  # noqa: N802
        self.hovered.emit(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.hovered.emit(False)
        super().leaveEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        """右键菜单（用户反馈第 18 条：点它没有任何功能，也没法让它别出现）。"""
        self.show_menu(event.globalPos())

    def show_menu(self, at=None):
        """把右键菜单真的弹出来。`at` 缺省是眼睛自己的中心。

        单拆出来是为了**让它进得了闸门**：`main.py --selftest` 与 `tools/win7_click_sweep.py`
        那两关是按「对象 + 方法名」去 exec 菜单的，而 `contextMenuEvent` 要一个事件对象，喂不进去
        ——于是这个菜单从 2026-08-28 建起来那天起就没被任何一关真正 exec 过（2026-09-23 复核点出来的）。
        名字别改（自检与 Win7 排查按名字找它）。

        2026-09-25 第一条加「显示主窗口」：主窗口最小化之后，桌面上唯一还看得见的就是这只眼睛。
        「打开小对话框」是一条真的快捷方式（直接开那个小对话窗），与「冒四个泡」不是一回事。
        """
        from PySide6.QtWidgets import QMenu

        menu = QMenu(self)
        menu.addAction("显示主窗口", lambda: self.menu_action.emit("show_main"))
        menu.addAction("打开小对话框", lambda: self.menu_action.emit("chat"))
        menu.addSeparator()
        menu.addAction("回到左下角", lambda: self._snap_to("bl"))
        menu.addAction("回到右下角", lambda: self._snap_to("br"))
        menu.addSeparator()
        menu.addAction("重新显示各页引导", lambda: self.menu_action.emit("reset_tips"))
        menu.addAction("不显示眼睛助手", lambda: self.menu_action.emit("hide"))
        menu.exec(at if at is not None else self.geometry().center())
        return menu

    def _snap_to(self, corner: str) -> None:
        """「回到左下角 / 右下角」：用缺省的那个距离（右下角就是贴边的那枚边签）。"""
        offset = EYE_DEFAULTS["offset"]
        self.set_corner(corner, (int(offset[0]), int(offset[1])))
        self._save_position()

    def _save_position(self) -> None:
        try:
            from bll.config import update_ui_config

            update_ui_config(eye={"corner": self._corner,
                                  "offset": list(self._margin),
                                  "screen": self._screen_name})
        except Exception:  # noqa: BLE001 - 存不下不该影响使用
            pass

    # ---------------------------------------------------------------- 显示 / 收起 / 关

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._hook_window()
        self._sync_composition()
        self.reposition()
        self._retime()
        # 气泡等着眼睛出来再露面（主窗口第一次显示之前就要说的话）
        if self._bubble is not None and self._bubble.isHidden():
            self._bubble.point_at(self)
            show_quietly(self._bubble)

    def hideEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        # 眼睛让开了（半屏对话开着、或者被关掉）：从它身上长出来的小窗一起收，别悬在半空
        if self._bubble is not None:
            self._bubble.hide()
        for widget in self._popups:
            try:
                widget.hide()
            except RuntimeError:
                pass
        super().hideEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802
        """**关它的请求一律答应**，别学设计稿那样「不是 dispose 就不理」（2026-09-25 实跑逮到）。

        Qt 退出程序（`QApplication.quit()`、Windows 注销 / 关机时的 WM_QUERYENDSESSION）是挨个
        去关每一扇还露着的窗，**只要有一扇不肯关，整个退出就作废**——`main.py --shots` 拍完照
        当场卡死在那儿，真机上就是「关机被明言大脑拦住了」。它有「不抢焦点」，Alt+F4 本来就落不到它
        头上，要防的误关并不存在。被关了就收好气泡、停计时器；壳层下次需要它时（半屏对话收了、
        设置里再打开）照常把它摆出来。
        """
        self.hush()
        self._timer.stop()
        super().closeEvent(event)
        event.accept()

    def dispose(self) -> None:
        """壳层关窗前调：停计时器、断屏幕信号、收气泡。"""
        for timer in (self._timer, self._alert_timer, self._hush_timer):
            timer.stop()
        self._unhook_screens()
        self.hush()

    # ---------------------------------------------------------------- 屏幕信号

    def _hook_window(self) -> None:
        handle = self.windowHandle()
        if handle is None or handle is self._hooked_handle:
            return
        self._unhook_screens()
        self._hooked_handle = handle
        handle.screenChanged.connect(self._on_screen_changed)
        self._hook_screen(handle.screen())

    def _hook_screen(self, screen) -> None:
        old = self._hooked_screen
        if old is screen:
            return
        if old is not None:
            try:
                old.availableGeometryChanged.disconnect(self._on_area_changed)
            except (RuntimeError, TypeError):
                pass
        self._hooked_screen = screen
        if screen is not None:
            screen.availableGeometryChanged.connect(self._on_area_changed)

    def _unhook_screens(self) -> None:
        self._hook_screen(None)
        handle, self._hooked_handle = self._hooked_handle, None
        if handle is not None:
            try:
                handle.screenChanged.disconnect(self._on_screen_changed)
            except (RuntimeError, TypeError):
                pass

    def _on_screen_changed(self, screen) -> None:
        self._hook_screen(screen)
        self.reposition()
        self.area_changed.emit()

    def _on_area_changed(self, *_args) -> None:
        # 任务栏挪了 / 改了高：可用区变了，按记下的角与距离重摆
        self.reposition()
        self.area_changed.emit()

    # ---------------------------------------------------------------- 气泡

    def say(self, text: str, *, actions: tuple[tuple[str, str], ...] = (),
            auto_hide_ms: int = 0) -> None:
        """冒个气泡说句话。`actions` 是 ((按钮文字, 动作名), …)；`auto_hide_ms` 给了就到点自己收。

        不再要求有爹：气泡是**眼睛名下的窗口**。眼睛还没露面（主窗口还没显示过）时气泡先建好等着，
        眼睛一出来它跟着出来。
        """
        if not str(text or "").strip():
            return
        self.hush()
        self._bubble = EyeBubble(str(text), actions, self)
        self._bubble.acted.connect(self._on_bubble_acted)
        self._bubble.point_at(self)
        if not self.isHidden():
            show_quietly(self._bubble)
        self.set_state("speaking")
        if auto_hide_ms and int(auto_hide_ms) > 0:
            self._hush_timer.start(int(auto_hide_ms))

    def hush(self) -> None:
        """收起气泡。**当场藏起来**，再交给 deleteLater——气泡留着爹（眼睛），没有事件循环的时候
        （用例里）也会跟着眼睛一起没。原先那句 setParent(None) 会在用例里留下一扇没爹、露着的窗。"""
        self._hush_timer.stop()
        bubble, self._bubble = self._bubble, None
        if bubble is not None:
            try:
                bubble.hide()
                bubble.deleteLater()
            except RuntimeError:
                pass
        if self._state == "speaking":
            self.set_state("idle")

    def is_talking(self) -> bool:
        return self._bubble is not None

    def bubble(self):
        """眼下那个说话气泡（没有就 None）。"""
        return self._bubble

    def _on_bubble_acted(self, action: str) -> None:
        self.hush()
        self.bubble_action.emit(action)

    # ---------------------------------------------------------------- 绘制

    def _body_rect(self) -> QRectF:
        """底盘在窗口里的矩形：圆盘居中；贴边时是一条平的一侧顶到窗口边的半胶囊。"""
        pad, disc, w = T.px(self._PAD), T.px(self._DISC), self.width()
        if self._edge == "right":
            return QRectF(pad, pad, w - pad, disc)
        if self._edge == "left":
            return QRectF(0, pad, w - pad, disc)
        return QRectF(pad, pad, disc, disc)

    def _eye_center(self) -> QPointF:
        """眼珠画在哪：圆盘的圆心；贴边时是半胶囊圆的那一头的圆心（与圆盘时同一个点，形态换了眼珠不跳）。"""
        body = self._body_rect()
        half = body.height() / 2.0
        if self._edge == "right":
            return QPointF(body.left() + half, body.center().y())
        if self._edge == "left":
            return QPointF(body.right() - half, body.center().y())
        return body.center()

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            tk = tokens()
            body = self._body_rect()
            if not self._composited:
                # 没开合成：遮罩里面的每个像素都得画上东西，不然是黑的
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(tk.get("bg.app") or "#ffffff"))
                p.drawEllipse(QRectF(self._ring_box()))
            paint.paint_eye_body(p, body, self._edge, tk, shadow=self._composited)
            paint.paint_state_ring(p, body, self._edge, self._state, self._spin, tk)
            paint.paint_eye(p, self._eye_center(), body.height() / 2.0, self._angle,
                            self._offset, tk, body=False)
        finally:
            p.end()


class EyeBubble(QWidget):
    """眼睛旁边的说话气泡：眼睛名下的一扇小窗，里面一张卡片（`#eyeBubble`）。纯文字。"""

    acted = Signal(str)

    #: 指向眼睛那一侧（"left" = 气泡在眼睛右边）。留着给读的人与用例看摆向
    _TAIL = 8

    def __init__(self, text: str, actions: tuple[tuple[str, str], ...],
                 owner: QWidget | None = None) -> None:
        super().__init__(owner, POPUP_FLAGS)
        self.setObjectName("eyeBubbleWin")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        # 不抢焦点的窗从来不是「活动窗口」，Qt 缺省只给活动窗口弹悬停说明——眼睛上那句「双击打开明言AI、拖我换位置」、泡上的说明在真机上一次都不会出现（P7 复核实测）。这个属性让它照弹
        self.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._tail_side = "left"
        #: 卡片四周留给软阴影的空
        self._margin = T.px(10)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(self._margin, self._margin, self._margin, self._margin)
        self._card = QFrame(self)
        self._card.setObjectName("eyeBubble")
        outer.addWidget(self._card)

        col = QVBoxLayout(self._card)
        col.setContentsMargins(T.px(14), T.px(10), T.px(14), T.px(10))
        col.setSpacing(T.px(8))

        label = QLabel(text)
        label.setObjectName("eyeBubbleText")
        label.setWordWrap(True)
        label.setMaximumWidth(T.px(300))
        col.addWidget(label)

        if actions:
            row = QHBoxLayout()
            row.setSpacing(T.px(8))
            row.addStretch()
            for caption, action in actions:
                btn = QPushButton(caption)
                btn.setObjectName("eyeBubbleBtn")
                btn.clicked.connect(lambda _=False, a=action: self.acted.emit(a))
                row.addWidget(btn)
            col.addLayout(row)

        from ui.styles.loader import wire_button_cursors

        wire_button_cursors(self)
        self.adjustSize()

    def card(self) -> QFrame:
        return self._card

    def point_at(self, eye) -> None:
        """摆到眼睛旁边（右边放不下就摆左边），恒钳进眼睛那块屏的可用区。"""
        self.adjustSize()
        anchor = eye.body_geometry() if hasattr(eye, "body_geometry") else eye.geometry()
        area = eye.area() if hasattr(eye, "area") else QRect(anchor)
        # 窗口四周那圈留给阴影的空不算间距：卡片离眼睛的底盘看着约 8 像素
        pos, tail = geo.beside(area, anchor, self.size(), T.px(8) - self._margin, 0)
        self._tail_side = tail
        self.move(pos)

    def _card_rect(self) -> QRectF:
        return QRectF(self._card.geometry())

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        if not paint.composition_enabled():
            return          # Win7 没开合成：不画阴影（透明像素会变黑，见 showEvent 的遮罩）
        r, radius = self._card_rect(), float(T.px(12))
        p = QPainter(self)
        try:
            paint.paint_soft_shadow(p, lambda g: _rounded_path(r, radius, g))
        finally:
            p.end()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._sync_mask()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._sync_mask()

    def _sync_mask(self) -> None:
        if paint.composition_enabled():
            if not self.mask().isEmpty():
                self.clearMask()
        else:
            self.setMask(rounded_mask(self._card.geometry(), T.px(12)))


def _rounded_path(rect: QRectF, radius: float, grow: float) -> QPainterPath:
    """往外扩 grow 的圆角矩形（软阴影一层一层往外画）。"""
    path = QPainterPath()
    path.addRoundedRect(rect.adjusted(-grow, -grow, grow, grow), radius + grow, radius + grow)
    return path
