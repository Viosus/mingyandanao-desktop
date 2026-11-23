"""眼睛助手：浮在桌面最上层的那只小眼睛（2026-09-25 起，P7「小眼睛上桌面」）。

定位（2026-08-28 用户反馈第 3 条「左下角的眼睛互动感太弱，也不能调位置」）。它有两样东西：

1. **能拖**：拖到任意位置，松手锚到最近的角、记下到那个角的真实距离，存进 ui.yaml，下次还在那儿；
2. **有状态**：闲着 / 在想 / 在说 / 出错——一眼看出 AI 在干什么（状态是底盘外面那一圈）。

**它不说话**（2026-09-25 用户拍板：「眼睛气泡不要切到一个页面就自己开始说话，最好一句话都不说，
只当一个桌面助手的作用」）。原先第三样「会说话」——切到陌生页面冒一个引导气泡、主窗口最小化时在
眼睛旁边说一句结果——连同 `say / hush / EyeBubble`、配置里的 `tips / seen / notice_ms`、右键菜单的
「重新显示各页引导」一起删了。壳层要说的话一律写进主窗口的状态条；主窗口最小化着又出了问题时，
眼睛只亮红圈、把那句话挂在自己的悬停说明里（`set_note`），人凑近才读得到，眼睛自己一个字不冒。

**2026-09-25 浮到桌面上**（用户原话：「右下角一直存在着一个ai助手的图标……这个助手就是我们的
小眼睛，功能以及设计好了，就是美术风格要统一，以及要在所有窗口之上悬浮，可以像豆包ai一样在
应用最小化的时候依然存在于桌面上」；同日「把小眼睛换回本来的蓝配色，现在的橙色配色弃用了」）。
由此推翻了原先文件头那两条（2026-08-28 起）：
- ~~「不能放进布局……它是 MainWindow 中央控件的无布局子控件，靠 raise_() 浮在最上层」~~——
  子控件跟着主窗口一起最小化，豆包那样的悬浮球做不出来。现在它是**没有父控件的顶层窗口**
  （`Tool | 无边框 | 置顶 | 不抢焦点`，半透明，显示时不激活，关窗不算「最后一扇窗」），
  四个泡、小浮层都是**它名下的窗口**（`QWidget(eye, Tool|…)`）：跟着它活、跟着它死，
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
- **置顶要自己守**（2026-11-16 用户：「修正一下小眼睛没法悬浮在所有窗口之上的问题」）：置顶位一直在，可别家后来
  顶上来的置顶窗会压在它上面，Qt 只在显示那一刻置顶一次。追鼠标的计时器每秒顺手问一次 `topmost.keep_on_top`，
  真被别家的窗口压着才顶回去（自己的菜单、系统的开始菜单与任务栏不算），见 `ui/widgets/topmost.py`。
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

**表情与眨眼**（2026-11-02 用户：「给小眼睛加几个表情，比如眨眼、笑、惊讶（眼睛旁边出现红色感叹号）
等等，想办法多加几个，然后把眨眼做成循环播放」）。画法在 `eye_paint`（`EXPRESSIONS`），这里管什么时候换：
- **眨眼循环播放，缺省关着**（2026-11-03 用户「眨眼的动画先关掉」：`eye.blink` 缺省 false，写 true 才眨）：
  开着时露着的每隔 `eye.blink_every_ms` 里随机的一段就眨一下（`_blink_now`，240ms 的闭上再睁开，五次里约一次
  连眨两下），藏起来就停；笑与困本来就闭着，这两种上不眨。醒来那一下也跟着这个开关。
- **表情谁来定**，按来源分三档、高的压低的（`_EXPR_RANK`）：状态（出错亮红圈时惊讶、配红色感叹号）
  > 心情（对话页报的：答完了笑一下、按了停止难过一下、等人确认时疑惑、配问号）（壳层经 `set_state` 交来）
  > 困 / 睡着（闲着又很久没人动鼠标：`eye.sleep_after_s` 犯困、`eye.asleep_after_s` 睡着——闭眼、随 `_sleep_timer`
  轻轻呼吸、头上飘小 z；鼠标一动就醒，眨眼开着时醒来眨一下、睡着被叫醒的连眨两下）。
  **鼠标停在眼睛上、点它、点它冒出来的圆钮都不换表情**（2026-11-03 用户「点击眼睛的时候也不要有任何表情」
  「包括指着眼睛的时候也不要有表情」）：原先悬停就笑、点圆钮笑一下，都拿掉了。
  新的一轮活（在想 / 在忙 / 在说）把心情与困收掉；回到闲着不收心情（它有自己的计时器）。
- 心情经 `set_state` 进来（`_MOODS`：answered / stopped / asking），**它们不是状态**——外圈照旧按闲着画，
  只换表情；对话页那条 `eye_state_handler` 就这么一条线，不另开一条。
- 仍然一个字不说：表情是画出来的，悬停照旧只有名字。

纯界面：它只发信号、只存自己的位置；要干什么由壳层（`activity/eye_controller.py`）决定。
"""

from __future__ import annotations

import math
import random
import time

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QTimer,
    QVariantAnimation,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QCursor, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

from bll.version import AI_NAME
from bll.widgets.theme import T, tokens
from ui.widgets import eye_geometry as geo
from ui.widgets import eye_paint as paint
from ui.widgets import topmost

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
    "blink": False,
    "blink_every_ms": [2500, 6000],
    "sleep_after_s": 180,
    "asleep_after_s": 600,
    # 关主窗口（标题栏 ×、Alt+F4）时转到后台运行、只留眼睛在桌面上，不退出（2026-11-23）；缺省照旧退出
    "close_to_background": False,
}

#: 数字那几格的上下限（写歪了夹进来，不让一个 0 或负数把泡变成一闪就没）
_LIMITS = {
    "edge_snap": (0, 64),
    "bubble_leave_ms": (500, 60000),
    "alert_hold_ms": (0, 60000),        # 0 = 出错的红圈不留，紧跟着的「闲着」立刻冲掉它
    "sleep_after_s": (0, 86400),        # 0 = 从不犯困
    "asleep_after_s": (0, 86400),       # 0 = 从不睡着
}
#: 两次眨眼之间至少隔这么久（毫秒）：配置写得再小也不许眨成抽搐
_BLINK_FLOOR_MS = 300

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

#: 心情（2026-11-02）：对话页经 `set_state` 报的三样，**不是状态**——外圈照闲着画，只换表情。
#: answered 答完了笑一下、stopped 按了停止难过一下（都只留 `MOOD_HOLD_MS`）、asking 等人确认时疑惑（配问号，
#: 留到下一轮活开始）
_MOODS = {"answered": "smile", "stopped": "sad", "asking": "puzzled"}
#: 这几种表情本来就闭着眼，不在上面眨
_NO_BLINK = ("smile", "sleepy", "asleep")
#: 表情的来源与它的分量：高的压低的、同档可以换（见文件头「表情谁来定」）。
#: 没有「悬停」这一档：鼠标停在眼睛上不换表情（2026-11-03）
_EXPR_RANK = {"state": 3, "mood": 2, "api": 2, "sleep": 0}

#: 眼睛与四个泡共用的窗口标志（D1）：工具窗（不进任务栏与 Alt-Tab）、无边框、置顶、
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
    #: 右键菜单里的动作（show_main / chat / hide），壳层负责真正执行并存配置
    menu_action = Signal(str)
    #: 眼睛所在那块屏的可用区变了（任务栏挪了 / 改了高、改分辨率 / 缩放、换到另一块屏）。
    #: 眼睛自己已经重摆了；壳层接去让小窗 / 半屏窗也照新可用区重摆（P7 复核：原先只有眼睛跟着动）
    area_changed = Signal()

    #: 底盘直径、四周留给软阴影与状态外圈的空（像素，随字号缩放前）。窗口是 (56 + 2×12) 见方（2026-10-12 第 2 条由 44 + 2×10 放大，眼睛仍比 52 的圆钮大）
    _DISC = 56
    _PAD = 12
    #: 追鼠标的节奏：鼠标 2 秒内动过、或者正在想 / 在忙（外圈要转）时 60ms，否则退到 400ms
    _TRACK_MS = 60
    _IDLE_MS = 400
    _ACTIVE_S = 2.0
    #: 在想 / 在忙时外圈每一拍转多少度
    _SPIN_STEP = 12
    #: 眨眼循环的测试开关（类属性：测试与自检、截图置 False，一只眼睛都不许凭空眨——截图要可比、用例收尾时
    #: 晚到的计时器不许再画）。真开关是配置 `eye.blink`（缺省关），两个都开着才自己排下一次；
    #: 关着时 `_blink_now` 照样能眨（用例点名眨那一下），只是不自己排下一次
    BLINK_AUTO = True
    #: 眨一下多久（闭上再睁开，毫秒）；五次里约一次连眨两下
    _BLINK_MS = 240
    _DOUBLE_BLINK_ODDS = 0.2
    #: 答完了笑一下、按了停止难过一下各留多久（毫秒）
    MOOD_HOLD_MS = 2500
    #: 睡着那段动画：多久走一帧、一圈多久（毫秒）。10 帧每秒，小 z 慢慢飘够用了——
    #: 睡着是整台机器都闲着的时候，不许为它把进程吵醒 60 次每秒
    _SLEEP_FRAME_MS = 100
    _SLEEP_CYCLE_MS = 2400
    #: 瞳孔至少挪这么多像素才重画（2026-10-04；挪不到半个像素肉眼看不出，白画一遍阴影）
    _PUPIL_STEP_PX = 0.5
    #: 多久重查一次桌面合成开没开（秒）。Win7 上换主题会把它开开关关
    _COMPOSITION_RECHECK_S = 5.0
    #: 钟。单拆出来是为了让用例换掉它（`eye._now = lambda: t`）
    _now = staticmethod(time.monotonic)

    def __init__(self, *, screens_provider=None) -> None:
        super().__init__(None, POPUP_FLAGS)
        self.setObjectName("eyeAssistant")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        # 不抢焦点的窗从来不是「活动窗口」，Qt 缺省只给活动窗口弹悬停——眼睛与泡上的名字在真机上一次都不会
        # 出现（P7 复核实测）。这个属性让它照弹（名字只剩图标可认，悬停是唯一叫得出它的地方，别摘）
        self.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        # 关窗口不等于退程序：它不算「最后一扇窗」（Tool 窗缺省就不算，写明更稳）
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setWindowTitle(AI_NAME)
        side = T.px(self._DISC + 2 * self._PAD)
        self.setFixedSize(side, side)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        #: 悬停的底稿 = 它的名字（2026-09-28 铁律 12：原先「单击选功能…双击打开…拖我换位置」是用法说明，删了）；
        #: 壳层挂上来的那句结果（`set_note`）另起一行接在后面，清掉之后又只剩名字
        self._base_tip = AI_NAME
        self.setAccessibleName(AI_NAME)
        self._note = ""
        self._sync_tooltip()
        #: 主窗口转到了后台运行（2026-11-23，壳层 `set_background_mode` 告诉它）：右键「后台运行」那一项灰着
        self._background = False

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
        #: 挂在它身上、要跟着它走的那几层（四个泡）。**只此一份清单**（2026-09-23）
        self._popups: list[QWidget] = []
        #: 桌面合成开着吗（没开 = Win7 经典主题：退回圆形遮罩、不画阴影）
        self._composited = True
        self._comp_checked = -1e9
        #: 上一次查「有没有被别家的窗口压着」是什么时候（`topmost.keep_on_top`）
        self._topmost_checked = -1e9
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

        # 表情与眨眼（2026-11-02，见文件头）
        self._expression = ""
        self._expr_source = ""
        self._blink = 0.0
        self._blink_again = False
        self._rng = random.Random()
        # 留多久的表情到点自己收
        self._expr_timer = QTimer(self)
        self._expr_timer.setSingleShot(True)
        self._expr_timer.timeout.connect(self._on_expression_over)
        # 眨眼循环：这一次眨完排下一次，间隔在 `eye.blink_every_ms` 里随机
        self._blink_timer = QTimer(self)
        self._blink_timer.setSingleShot(True)
        self._blink_timer.timeout.connect(self._blink_now)
        # 眨那一下：0 到 1 走一遍，折成「闭上再睁开」
        self._blink_anim = QVariantAnimation(self)
        self._blink_anim.setStartValue(0.0)
        self._blink_anim.setEndValue(1.0)
        self._blink_anim.setDuration(self._BLINK_MS)
        self._blink_anim.setEasingCurve(QEasingCurve(QEasingCurve.Type.InOutSine))
        self._blink_anim.valueChanged.connect(self._on_blink_value)
        self._blink_anim.finished.connect(self._on_blink_done)
        # 睡着那段动画（呼吸 + 飘的小 z）：只在睡着且露着时跑
        self._sleep_phase = 0.0
        self._sleep_timer = QTimer(self)
        self._sleep_timer.setInterval(self._SLEEP_FRAME_MS)
        self._sleep_timer.timeout.connect(self._on_sleep_frame)

    # ---------------------------------------------------------------- 屏幕与位置

    def area(self) -> QRect:
        """眼睛所在那块屏的可用区：存下来的屏 > 眼睛现在压着的那块 > 离它最近的 > 主屏。"""
        at = self.geometry().center() if self.isVisible() else None
        got = geo.pick_area(self._screens(), self._screen_name, at)
        if got is None:
            # 一块屏都数不出来（极少见：拔屏的那一瞬间）。给一块够大的假区，别让算术除零
            return QRect(0, 0, 1280, 720)
        return QRect(got[1])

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
        """底盘（圆盘或贴边半胶囊）在屏幕上的矩形——泡与小窗照着它摆，不照着窗口四周那圈空。"""
        body = self._body_rect().toAlignedRect()
        return QRect(self.geometry().topLeft() + body.topLeft(), body.size())

    def attach_popup(self, widget: QWidget) -> None:
        """让某一层跟着眼睛走（它得有 `point_at(eye)`）。壳层建好四个泡之后调一次。"""
        if widget is not None and widget not in self._popups:
            self._popups.append(widget)

    def _follow_popups(self) -> None:
        """眼睛挪了：把跟着它的那几层重新摆一遍。露着的才摆。"""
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
        mood = _MOODS.get(state)
        if mood is not None:
            # 心情（2026-11-02）：不是状态，外圈照闲着画，只换表情；等人确认的那一种留到下一轮活开始
            hold = 0 if state == "asking" else self.MOOD_HOLD_MS
            self._set_expression(mood, "mood", hold)
            state = "idle"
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
        if state == "idle":
            self.set_note("")          # 回到闲着，挂在悬停说明上的那句话就过时了
        # 表情跟着状态走：出错惊讶（配红色感叹号）、红圈灭了就收；新的一轮活把心情与困收掉
        if state == "alert":
            self._set_expression("surprised", "state", 0)
        elif self._expr_source == "state":
            self._clear_expression()
        if state in ("thinking", "busy", "speaking") and self._expr_source in ("mood", "sleep"):
            self._clear_expression()
        self._retime()
        self.update()

    def _on_alert_hold_over(self) -> None:
        if self._state == "alert":
            self._apply_state("idle")

    def state(self) -> str:
        return self._state

    def set_note(self, text: str) -> None:
        """把一句**结果**挂到悬停上（名字一行 + 这一句）。空串 = 摘掉。

        眼睛不说话（2026-09-25 用户拍板），这是它唯一能带话的地方：主窗口最小化着又出了问题时，
        壳层让它亮红圈、把那句话挂在这儿，人凑近才读得到。回到「闲着」、或者人点了它，就摘掉。
        挂的只许是那一下的结果与原因（铁律 12 的「结果」），闲着时悬停只有名字。
        """
        self._note = str(text or "").strip()
        self._sync_tooltip()

    def note(self) -> str:
        return self._note

    def set_background_mode(self, on: bool) -> None:
        """主窗口是不是在后台运行（2026-11-23）。只管右键菜单那一项灰不灰，眼睛自己画什么不变。"""
        self._background = bool(on)

    def _sync_tooltip(self) -> None:
        tip = self._base_tip if not self._note else f"{self._base_tip}\n{self._note}"
        if tip != self.toolTip():
            self.setToolTip(tip)

    # ---------------------------------------------------------------- 表情与眨眼（2026-11-02）

    def _set_expression(self, name: str, source: str, hold_ms: int) -> bool:
        """换表情。分量低于眼下这个的换不动（回 False）；换上了就重算留多久、笑与困时把眨眼停掉。"""
        name = name if name in paint.EXPRESSIONS else ""
        if not name:
            self._clear_expression()
            return True
        if self._expression and _EXPR_RANK.get(source, 0) < _EXPR_RANK.get(self._expr_source, 0):
            return False
        self._expression, self._expr_source = name, source
        self._expr_timer.stop()
        if hold_ms and int(hold_ms) > 0:
            self._expr_timer.start(int(hold_ms))
        if name in _NO_BLINK and self._blink_anim.state() == QVariantAnimation.State.Running:
            self._blink_anim.stop()
            self._blink, self._blink_again = 0.0, False
        self._sync_sleep_anim()
        self.update()
        return True

    def _clear_expression(self) -> None:
        self._expr_timer.stop()
        if not self._expression:
            return
        self._expression, self._expr_source = "", ""
        self._sync_sleep_anim()
        self.update()
        # 笑 / 困那阵子没眨，收掉之后接着循环
        if not self._blink_timer.isActive():
            self._schedule_blink()

    def _on_expression_over(self) -> None:
        self._clear_expression()

    def _blink_span(self) -> tuple:
        """两次眨眼之间隔多久（毫秒，[低, 高]）：读 `eye.blink_every_ms`，低的不许低于 `_BLINK_FLOOR_MS`。"""
        raw = eye_setting("blink_every_ms")
        try:
            lo = max(_BLINK_FLOOR_MS, int(raw[0]))
            hi = max(lo, int(raw[1]))
        except (TypeError, ValueError, IndexError):
            lo, hi = EYE_DEFAULTS["blink_every_ms"]
        return lo, hi

    def _schedule_blink(self) -> None:
        """排下一次眨眼（循环播放的那一环）。藏着、配置 `eye.blink` 关着（缺省）、或 `BLINK_AUTO` 关着就不排。"""
        if not self.BLINK_AUTO or self.isHidden() or not eye_setting("blink"):
            return
        lo, hi = self._blink_span()
        self._blink_timer.start(self._rng.randint(lo, hi))

    def _blink_now(self) -> None:
        """眨一下（循环里的那一下，也给醒来时用）。笑与困本来就闭着，不眨、直接等下一次。"""
        self._blink_timer.stop()
        if self.isHidden():
            return
        if self._expression in _NO_BLINK:
            self._schedule_blink()
            return
        if self._blink_anim.state() == QVariantAnimation.State.Running:
            return
        self._blink_again = self._rng.random() < self._DOUBLE_BLINK_ODDS
        self._blink_anim.start()

    def _on_blink_value(self, value) -> None:
        try:
            level = 1.0 - abs(2.0 * float(value) - 1.0)
        except (TypeError, ValueError):
            return
        if abs(level - self._blink) >= 0.04:
            self._blink = level
            self.update()

    def _on_blink_done(self) -> None:
        self._blink = 0.0
        self.update()
        if self._blink_again and not self.isHidden() and self._expression not in _NO_BLINK:
            self._blink_again = False
            self._blink_anim.start()
            return
        self._blink_again = False
        self._schedule_blink()

    def _stop_blinking(self) -> None:
        self._blink_timer.stop()
        if self._blink_anim.state() == QVariantAnimation.State.Running:
            self._blink_anim.stop()
        self._blink, self._blink_again = 0.0, False

    def _sync_sleep_anim(self) -> None:
        """睡着那段动画只在「睡着 + 露着」时跑；别的时候停、相位归零（醒来那一帧眼球在原位）。"""
        if self._expression == "asleep" and not self.isHidden():
            if not self._sleep_timer.isActive():
                self._sleep_timer.start()
            return
        if self._sleep_timer.isActive():
            self._sleep_timer.stop()
        self._sleep_phase = 0.0

    def _on_sleep_frame(self) -> None:
        if self._expression != "asleep" or self.isHidden():
            self._sync_sleep_anim()
            return
        self._sleep_phase = (self._sleep_phase + float(self._SLEEP_FRAME_MS) / self._SLEEP_CYCLE_MS) % 1.0
        self.update()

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
            if self._expr_source == "sleep":
                # 有人动鼠标了：醒来；眨眼开着时眨一下，睡着了被叫醒的连眨两下（关着就只是睁眼）
                was_asleep = self._expression == "asleep"
                self._clear_expression()
                if eye_setting("blink"):
                    self._blink_now()
                    if was_asleep:
                        self._blink_again = True
        elif self._state == "idle" and not self._wants_fast(now) and self._expr_source in ("", "sleep"):
            # 闲着又很久没人动鼠标：先犯困（眼皮耷下一半），更久就睡着（闭眼、呼吸、飘小 z）。
            # 只在慢档上查，每拍读一次配置也就 0.4 秒一次
            idle = now - self._cursor_at
            asleep_after = eye_setting("asleep_after_s")
            sleep_after = eye_setting("sleep_after_s")
            if asleep_after > 0 and idle >= asleep_after and self._expression != "asleep":
                self._set_expression("asleep", "sleep", 0)
            elif sleep_after > 0 and idle >= sleep_after and not self._expression:
                self._set_expression("sleepy", "sleep", 0)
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
                # 瞳孔挪不到半个像素就不重画（2026-10-04）：鼠标在别的程序里、离眼睛很远地动，
                # 方向角每拍只变一丁点，原先照样每 60ms 整只眼睛连阴影重画一遍（实测 16 次/秒）
                if self._pupil_shift(angle, offset) >= self._PUPIL_STEP_PX:
                    self._angle, self._offset = angle, offset
                    dirty = True
        if dirty:
            self.update()
        if now - self._comp_checked > self._COMPOSITION_RECHECK_S:
            self._sync_composition()
        if now - self._topmost_checked >= topmost.CHECK_S:
            # 被别家后来顶上来的置顶窗压住了就顶回去（2026-11-16「小眼睛没法悬浮在所有窗口之上」，见 topmost.py）
            self._topmost_checked = now
            topmost.keep_on_top(self)
        want = self._TRACK_MS if self._wants_fast(now) else self._IDLE_MS
        if self._timer.interval() != want:
            self._timer.setInterval(want)

    def _pupil_shift(self, angle: float, offset: float) -> float:
        """看向 (angle, offset) 时瞳孔中心离上一次画的位置多远（像素）。
        与 `eye_paint.paint_eye` 同一个算法：瞳孔偏 r × 0.28 × max(0.25, min(1, offset))。"""
        r = self._body_rect().height() / 2.0

        def at(a: float, o: float) -> tuple:
            scale = r * 0.28 * max(0.25, min(1.0, float(o)))
            return scale * math.cos(a), scale * math.sin(a)

        x0, y0 = at(self._angle, self._offset)
        x1, y1 = at(angle, offset)
        return math.hypot(x1 - x0, y1 - y0)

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
            self.set_note("")          # 人点了它：挂着的那句话算看过了
            self.clicked.emit()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        """双击 = 开对话。**不调 super**：那会把它再当成一次按下，后面的松手就成了第二次单击。"""
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self._drag_from = None
        self._moved = False
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.set_note("")
        self.double_clicked.emit()

    def enterEvent(self, event) -> None:  # noqa: N802
        # 鼠标停上来不换表情（2026-11-03 用户「包括指着眼睛的时候也不要有表情」；原先在这儿笑一下）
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
        同日删掉「重新显示各页引导」：眼睛不再说话，没有引导可以重新显示。

        2026-11-23 加「后台运行」与「退出」（用户：「加上后台运行选项，只让小眼睛在桌面上」）：主窗口收起来、
        任务栏上也没有它，桌面上只剩这只眼睛——那时眼睛就是唯一的入口，得能从这儿把程序关掉。
        已经在后台时「后台运行」灰着（铁律 12：不说为什么）。
        """
        from PySide6.QtWidgets import QMenu

        menu = QMenu(self)
        menu.addAction("显示主窗口", lambda: self.menu_action.emit("show_main"))
        act = menu.addAction("后台运行", lambda: self.menu_action.emit("background"))
        act.setEnabled(not self._background)
        menu.addAction("打开小对话框", lambda: self.menu_action.emit("chat"))
        menu.addSeparator()
        menu.addAction("回到左下角", lambda: self._snap_to("bl"))
        menu.addAction("回到右下角", lambda: self._snap_to("br"))
        menu.addSeparator()
        menu.addAction("不显示眼睛助手", lambda: self.menu_action.emit("hide"))
        menu.addSeparator()
        menu.addAction("退出", lambda: self.menu_action.emit("quit"))
        try:
            menu.exec(at if at is not None else self.geometry().center())
        finally:
            # 用完就收（2026-10-04）：挂在眼睛上的 QMenu 不收，每右键一次多一扇藏着的菜单窗。
            # 照旧把它交回去（自检与用例要读它的几项），收是排在事件队列里的，读完才真删；
            # exec 期间 Qt 可能已经删了它（PySide2 上实见，同 table_menu._show），收不了就算了
            try:
                menu.deleteLater()
            except RuntimeError:
                pass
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
        self._schedule_blink()
        self._sync_sleep_anim()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        self._stop_blinking()
        self._sleep_timer.stop()
        # 眼睛让开了（半屏对话开着、或者被关掉）：从它身上长出来的小窗一起收，别悬在半空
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
        头上，要防的误关并不存在。被关了就停计时器；壳层下次需要它时（半屏对话收了、
        设置里再打开）照常把它摆出来。
        """
        self._timer.stop()
        self._stop_blinking()
        self._sleep_timer.stop()
        super().closeEvent(event)
        event.accept()

    def dispose(self) -> None:
        """壳层关窗前调：停计时器（追鼠标、红圈、表情、眨眼、睡着的呼吸）、断屏幕信号。"""
        for timer in (self._timer, self._alert_timer, self._expr_timer, self._sleep_timer):
            timer.stop()
        self._stop_blinking()
        self._unhook_screens()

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

    def _paint_static(self, p: QPainter, tk: dict, body: QRectF) -> None:
        """不随眼珠动的那一层：没开合成时垫底的圆、底盘与软阴影。"""
        if not self._composited:
            # 没开合成：遮罩里面的每个像素都得画上东西，不然是黑的
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(tk.get("bg.app") or "#ffffff"))
            p.drawEllipse(QRectF(self._ring_box()))
        paint.paint_eye_body(p, body, self._edge, tk, shadow=self._composited)

    def _static_layer(self, tk: dict, body: QRectF):
        """底盘 + 软阴影画一次记成一张图（2026-10-04）：8 层阴影占了每一帧的七成，而在想 / 在忙时
        外圈要 60ms 转一拍。钥匙里有窗口大小、像素比、贴哪条边、合成开没开、底盘的矩形与**这一层用到的
        三个颜色**——颜色仍是画的时候现取的（`tokens()`），换主题钥匙就变，不会留着旧颜色。
        画不出来（尺寸为 0 之类）返回 None，照原样直接画。"""
        try:
            ratio = max(1.0, float(self.devicePixelRatioF()))
        except (AttributeError, RuntimeError):
            ratio = 1.0
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return None
        key = (w, h, round(ratio, 3), self._edge, self._composited,
               (body.x(), body.y(), body.width(), body.height()),
               tk.get("eye.body"), tk.get("shadow.base"), tk.get("bg.app"))
        cached = getattr(self, "_layer_cache", None)
        if cached is not None and cached[0] == key:
            return cached[1]
        pm = QPixmap(int(math.ceil(w * ratio)), int(math.ceil(h * ratio)))
        if pm.isNull():
            return None
        pm.setDevicePixelRatio(ratio)
        pm.fill(Qt.GlobalColor.transparent)
        lp = QPainter(pm)
        try:
            lp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            self._paint_static(lp, tk, body)
        finally:
            lp.end()
        self._layer_cache = (key, pm)
        return pm

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            tk = tokens()
            body = self._body_rect()
            layer = self._static_layer(tk, body)
            if layer is not None:
                p.drawPixmap(0, 0, layer)
            else:
                self._paint_static(p, tk, body)
            paint.paint_state_ring(p, body, self._edge, self._state, self._spin, tk)
            centre, radius = self._eye_center(), body.height() / 2.0
            paint.paint_eye(p, centre, radius, self._angle, self._offset, tk, body=False,
                            expression=self._expression, blink=self._blink, phase=self._sleep_phase)
            # 徽记（惊讶的感叹号、疑惑的问号）与睡着时飘的小 z 在底盘外面、压在外圈上：窗口四周留的 `_PAD` 装得下
            paint.paint_eye_badge(p, centre, radius, self._expression, self._edge, tk)
            if self._expression == "asleep":
                paint.paint_sleep_marks(p, centre, radius, self._sleep_phase, self._edge, tk)
        finally:
            p.end()

