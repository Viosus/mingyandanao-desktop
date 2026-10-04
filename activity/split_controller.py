"""工作区左右分屏、按住页签拖（调顺序 / 左右分屏 / 拖出单独的窗口 / 从单独的窗口拖回来）
（2026-09-28 第三轮第 1 条）。

用户原话：「虽然有了标签页，但是没法拖拽标签页进行左右分页或者客户端多开。」
拍板（scratchpad/r3_decisions.md 第 1 条，调研 r3_survey_tabs.md 的 C / D / E 三节）：
- 拖用「按住页签键的鼠标抓取」，不用 QDrag（手势那一半在 `ui/widgets/tab_strip.py`，影子与落点那块在
  `ui/widgets/tab_drag.py`，这里只按信号判「落在哪儿算什么」）；
- 放到工作区左边 / 右边那一段 = 左右分屏，**最多两格**：主格仍是 `_stack`（页面栈），副格是 `_side_pane`；
  放回页签条 = 调顺序 / 取消分屏 / 把开在单独窗口里的页收回来；放到工作区中间那一段、或拖出主窗口外 =
  开到单独的窗口（带落点；三段怎么分见下面「工作区分三段」）；
- 「客户端多开」= 同一个进程里拖出单独的窗口（页面仍是单例、状态共享），不起第二个进程；
- 单独窗口标题栏上那一枚页签照样能拖：拖回页签条或左右半边就收回来；
- 明言AI 打开后放不下两格：取消分屏（当前活动那格留着），**不自动恢复**；
- 侧栏、Ctrl+K、AI 跳页都落到主格；副格只由拖拽 / 页签右键菜单改变；
- 页签右键菜单五项：在左边分屏 / 在右边分屏 / 取消分屏 / 开到单独的窗口 / 关掉这个页签（名字，不是提示）；
- 放不下只用禁止光标与不显示落点表示，**不写任何字**（铁律 12）。

**分屏的结构**：外层 `_split` 仍是两格 [工作区 | AI 栏]（`test_shell_layout` / `test_v041_layout` / 眼睛的
`_chat_holder` 那条都靠它），分屏嵌在工作区**里面**：`panes` = QSplitter[_stack, side_pane]，副格没用时藏着。
左右哪一边是副格由 `side_pane` 在 `panes` 里排第几决定（`insertWidget(0, …)` 把已有的子控件挪到最前，
两个绑定上实测一样）。主格永远是 `_stack`，`current_page_key()` 的意思不变（40 多处断言靠它）；
另有 `active_key()`（人此刻在用哪一格：`QApplication.focusChanged`、点它的页签、放下去那一下都会改）
与 `visible_keys()`（此刻摆在工作区里的一两页，从左到右）。

**进门 / 离开**（`on_enter` / `on_leave`，客户与会话记录两页全靠它们取数、置「本页露着」）：
| 从 → 到 | 调什么 |
|---|---|
| 主格当前 → 副格 | 不调（一直露着） |
| 栈里藏着 → 副格 | `on_enter(None)` |
| 副格 → 主格当前（升上去） | 不调 |
| 副格 → 栈里藏着 | `on_leave()` |
| 副格 → 单独窗口、单独窗口 → 副格 / 主格当前（拖回来） | 不调 |
| 单独窗口关掉 → 栈里藏着 | `on_leave()`（外壳原有的 `_return_page`） |
| 主格当前 → 栈里藏着（别的页顶上来） | `on_leave()`（原有的 `_switch_stack`） |

**窗口下限**：分屏开着时每格至少 `PANE_MIN_W`，Qt 在总宽不够时会**悄悄违反**子控件的下限（调研实测两格被
挤成 512 / 506），那正是 2026-09-16 那次「三栏互相压住」的病——所以两道都要：分屏开着把主窗口的下限抬到
放得下两格（`MainWindow._sync_min_width`），`_apply_cells` 要把工作区收窄到放不下两格时先取消分屏
（`fit_work`：AI 栏五五分赢，v0.4.1 第 3 条）。
**下限与 `can_put` 必须是同一组数**（2026-09-28 复核）：`_sync_min_width` 取的就是「`room() == need()`
那一刻窗口有多宽」——图标轨 + `need()`（两格没放大的 600 + 中间分隔条）+ 正文右边那条缝 + 窗边，宽窗口上
开着 AI 栏还留着分屏时再加 AI 栏的下限与它那道分隔条（`_apply_cells` 每次都重算）。原先那边按字号放大、
这边不放大，字号「大」时 1366 宽的窗口放行了分屏、下限却跳到 1491，窗口被撑出屏幕。

**「客户端多开」不做单实例闸**：用户要的就是多开；同一个进程里拖出来的窗共享同一份页面与状态。

**工作区分三段（2026-09-28 第三波补充拍板，scratchpad/r3_decisions_w3.md 第一节）**：复核指出主窗口最大化、
只有一块屏时「拖到窗口外」根本够不着，拖出单独窗口等于做不到。所以工作区（页面那一块，不含标题栏页签条；
明言AI 占满工作区时就是明言AI 那一块）横着分三段：
- 左边 35%（`SIDE_BAND`）= 左分屏，右边 35% = 右分屏——落点是那一半的半透明底；
- **中间 30% = 开到单独的窗口**（落点在松手的地方）——落点是正中一扇小窗的轮廓（`tab_drag.STYLE_WINDOW`），
  与半边一眼分得开；
- 放不下分屏（窗口太窄、明言AI 占着、只有一签）时左右两段不亮、光标是禁止，**中间那一段照旧能拖出窗口**；
- 拖到主窗口外面照旧 = 开到单独的窗口。
分屏开着时也按这三段分（不按那道分隔条分）：左右两段落进那一格，中间照旧是拖出去。

**单独窗口那一枚签拖起来，那扇窗实时跟着光标走**（同一份拍板）：原点是**按下去的那一点**
（`TabStrip.drag_press_global`），不再落后一个起拖距离；判落点时**把它自己的几何排除在外**（它就在光标底下）；
停在主窗口的页签条或左右两段上 = 摆出落点、那扇窗淡下去（`DOCK_OPACITY`，不淡的话它正好盖住落点），
松手收回主窗口；停在别处松手 = 那扇窗就停在那儿（放不下分屏时的左右两段也算「别处」：
不亮、光标照常是抓着的手，不换禁止——窗已经跟着走过去了，禁止光标说的与它做的对不上）；
Esc 取消 = 回到按下时的位置。这一路不摆影子
（窗口自己就是影子）。那扇窗最大化 / 全屏着时不跟着走（最大化的窗挪不得），照样能拖回主窗口。

纯界面编排：不读库、不联网、不写字到屏幕上（落点只是画出来的底与轮廓）。
"""

from __future__ import annotations

from typing import NamedTuple

from PySide6.QtCore import QObject, QPoint, QRect, QSize, Qt
from PySide6.QtGui import QCursor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QMenu,
    QSplitter,
    QSplitterHandle,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.widgets import eye_geometry
from ui.widgets.line_icons import token_color
from ui.widgets.tab_drag import (
    HALF_GAP,
    STYLE_HALF,
    STYLE_WINDOW,
    DropIndicator,
    TabDragGhost,
    half_rect,
    window_rect,
)
from ui.widgets.tab_strip import moved_order

#: 分屏时每一格至少多宽（与页面栈的下限同一个数：每一页都得在 600 里活得下去，见 main_window `_WORK_MIN_W`）
PANE_MIN_W = 600
#: 两格之间那道分隔条多宽（字号 1.0 时的基准；与工作区和 AI 栏之间那条缝一样宽）
PANE_GAP = 8
#: 工作区右边那条缝（主窗口没显示过时估两格有多宽要刨掉它；同 main_window `_PANEL_GAP`）
_BODY_GAP = 8
#: 拖出来的窗：光标落在新窗的哪儿（相对窗口左上角，字号 1.0 时的基准）——标题栏里那枚页签的中间一带
TEAR_GRAB = (60, 18)
SIDES = ("left", "right")
#: 页签右键菜单五项的名字（铁律 12：菜单项只写名字）
MENU_LEFT = "在左边分屏"
MENU_RIGHT = "在右边分屏"
MENU_UNSPLIT = "取消分屏"
MENU_WINDOW = "开到单独的窗口"
MENU_CLOSE = "关掉这个页签"
#: 拖的来源：主窗口标题栏那排页签 / 单独窗口标题栏上那一枚
SOURCE_MAIN = "main"
SOURCE_WINDOW = "window"
#: 工作区左右两段各占多宽（比例）：左边这一段 = 左分屏、右边这一段 = 右分屏，中间剩下的 = 开到单独的窗口
#: （2026-09-28 第三波补充拍板：35% / 30% / 35%）
SIDE_BAND = 0.35
#: 单独窗口那一枚签拖着、停在收得回去的地方（页签条 / 左右两段）时，那扇窗淡到多少：
#: 它跟着光标走，不淡的话正好盖住主窗口里的落点与插入线
DOCK_OPACITY = 0.6
#: 松手就是「开到单独的窗口 / 那扇窗停在这儿」的两种落点（主窗口外 / 工作区中间那一段）
FLOAT_KINDS = ("outside", "window")


class DropZone(NamedTuple):
    """松手落在哪儿：`kind` = strip（页签条，含标题栏那一行上没有键的空白）/ left / right（工作区左右两段）/
    window（工作区中间那一段：开到单独的窗口）/ outside（主窗口外）/ none（侧栏、AI 栏、底栏、标题栏上的键、
    我们别的窗上——松手什么都不做）。
    `index` 只对 strip 有意义（插到第几个缝）；`allowed` = 这儿落得下（落不下只换禁止光标、不摆落点）。"""

    kind: str = "none"
    index: int = -1
    allowed: bool = False


def other_side(side: str) -> str:
    return "right" if side == "left" else "left"


def band_of(rect: QRect, x: int, side: float = SIDE_BAND) -> str:
    """横坐标 `x` 落在 `rect` 那三段里的哪一段：left（左边 `side`）/ right（右边 `side`）/ middle（中间）。
    `rect` 是空的给空串。纯算术，只看横坐标（纵坐标由调用方先判在不在里面）。"""
    rect = QRect(rect)
    width = rect.width()
    if width <= 0:
        return ""
    frac = (int(x) - rect.x()) / float(width)
    if frac < side:
        return "left"
    if frac >= 1.0 - side:
        return "right"
    return "middle"


def tear_off_position(at: QPoint, size: QSize, screens=None, grab=None) -> QPoint:
    """拖出来的那扇窗左上角放哪儿：光标落在它标题栏那枚页签上（`grab` = 光标相对窗口左上角，缺省
    `TEAR_GRAB`），再钳进光标所在那块屏的可用区（`eye_geometry.pick_area` / `clamp_pos`，多屏、负坐标都对）。
    `screens` 为空（没有屏幕信息）就不钳。纯算术，用例拿手写的 QRect 当屏幕测。"""
    at = QPoint(at)
    if grab is None:
        grab = (int(T.px(TEAR_GRAB[0])), int(T.px(TEAR_GRAB[1])))
    x = at.x() - int(grab[0])
    y = at.y() - int(grab[1])
    picked = eye_geometry.pick_area(list(screens or ()), at=at) if screens else None
    if picked is None:
        return QPoint(x, y)
    return eye_geometry.clamp_pos(picked[1], QSize(size), x, y)


def fit_into(size: QSize, at: QPoint, screens=None, grab=None) -> QSize:
    """拖出来的窗多大：不比光标所在那块屏的可用区大（大了就钉在左上角、右下角出屏，标题栏上的键点不着）；
    再收到「光标落在它那枚签上（`grab`，同 `tear_off_position`）时右边、下边放得下」那么大——
    主窗口最大化时拖到工作区中间松手，新窗照主窗口的大小开出来几乎占满整块屏，只能钉在左上角，
    离松手那一点老远（2026-09-28 第三波：「落点在松手的地方」）。收也不收到那块屏的一半以下
    （贴着屏边松手时宁可让它往回挪一点，也不开出一扇窄条）；页面自己的下限由 Qt 再兜一次。"""
    size = QSize(size)
    at = QPoint(at)
    picked = eye_geometry.pick_area(list(screens or ()), at=at) if screens else None
    if picked is None:
        return size
    area = picked[1]
    size = size.boundedTo(area.size())
    if grab is None:
        grab = (int(T.px(TEAR_GRAB[0])), int(T.px(TEAR_GRAB[1])))
    room_w = area.x() + area.width() - (at.x() - int(grab[0]))
    room_h = area.y() + area.height() - (at.y() - int(grab[1]))
    width = min(size.width(), max(room_w, area.width() // 2))
    height = min(size.height(), max(room_h, area.height() // 2))
    return QSize(width, height)


class _PaneHandle(QSplitterHandle):
    """两格之间那道分隔条：工作区白底上一道 1px 的细线（悬停深一档）。画的，颜色画的时候现取——
    不进 QSS（`ui/styles/base.qss` 不归这一块管），换主题也不用重建（同 `arrow_marks`）。"""

    def __init__(self, orientation, parent) -> None:
        super().__init__(orientation, parent)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), token_color("bg.work"))
            line = token_color("border.main" if self.underMouse() else "border.subtle")
            inset = int(T.px(12))
            x = self.width() // 2
            painter.fillRect(QRect(x, inset, 1, max(0, self.height() - 2 * inset)), line)
        finally:
            painter.end()

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


class _PaneSplitter(QSplitter):
    """工作区里那对 [主格 | 副格]（或 [副格 | 主格]）。分隔条是自己画的 `_PaneHandle`。"""

    def createHandle(self):  # noqa: N802 - Qt 的名字
        return _PaneHandle(self.orientation(), self)


class SplitController(QObject):
    """分屏与拖页签的状态和动作。外壳（`MainWindow`）只留一行转调；页面栈、页签名单、历史、单独窗口
    这几样仍是外壳的，这里按外壳的名字读写（同 `EyeController` 的先例，D12）。"""

    def __init__(self, window, stack: QWidget, overlay: QWidget) -> None:
        super().__init__(window)
        self._win = window
        self._stack = stack
        #: 副格里此刻是哪一页（空串 = 没分屏）与副格在哪一边
        self._key = ""
        self._side = ""
        #: 人此刻在用的是副格（True）还是主格
        self._split_active = False
        #: 正在挪页面（挪的途中焦点会乱跳，这时候不认 focusChanged）
        self._busy = 0
        #: 正在拖的那一趟：(key, 来源)
        self._drag = None
        #: 单独窗口那一枚签拖着、那扇窗跟着光标走：(那扇窗, 按下时它在哪, 按下的那一点)；不跟着走为 None
        self._live = None
        #: 这一趟起拖时的屏幕（跟着走时钳上边用；拖的途中屏幕不会变，不每下都问一遍）
        self._screens = []

        self.panes = _PaneSplitter(Qt.Orientation.Horizontal)
        self.panes.setObjectName("splitPanes")
        self.panes.setChildrenCollapsible(False)
        self.panes.setHandleWidth(int(T.px(PANE_GAP)))
        self.side_pane = QFrame()
        self.side_pane.setObjectName("splitPane")
        self.side_pane.setMinimumWidth(PANE_MIN_W)
        self._side_lay = QVBoxLayout(self.side_pane)
        self._side_lay.setContentsMargins(0, 0, 0, 0)
        self._side_lay.setSpacing(0)
        self.panes.addWidget(stack)
        self.panes.addWidget(self.side_pane)
        self.side_pane.hide()

        #: 落点那块（主窗口正文里的子控件，对鼠标透明，没有字）。建在正文名下不建在工作区名下：
        #: 明言AI 占满工作区时工作区藏着，中间那一段的窗口轮廓照样要摆得出来
        self._overlay = overlay
        self.indicator = DropIndicator(overlay)

        app = QApplication.instance()
        if app is not None:
            # 信号，不是应用级过滤器（eye_bubbles 那条留档：常驻的应用级过滤器要不得）
            app.focusChanged.connect(self._on_focus_changed)

    # ================================================================ 读状态

    def is_split(self) -> bool:
        return bool(self._key)

    def split_key(self) -> str:
        return self._key

    def split_side(self) -> str:
        return self._side if self._key else ""

    def split_active(self) -> bool:
        return bool(self._key) and self._split_active

    def active_key(self) -> str:
        """人此刻在用的那一页：副格活着就是副格那一页，否则是主格（页面栈）当前那一页。"""
        if self.split_active():
            return self._key
        return self._win.current_page_key()

    def visible_keys(self) -> list:
        """此刻摆在工作区里的一两页（从左到右）；工作区藏着（明言AI 占满）时是空的。"""
        win = self._win
        if not win.is_workspace_open():
            return []
        primary = win.current_page_key()
        keys = [primary] if primary else []
        if self._key:
            keys = [self._key] + keys if self._side == "left" else keys + [self._key]
        return keys

    def off_stack(self, key: str) -> bool:
        """这一页不在页面栈里（开在单独窗口、或者在副格）：切栈、返回、落邻居都得跳过它。"""
        key = str(key or "")
        return bool(key) and (key in self._win._windows or key == self._key)  # noqa: SLF001

    def pane_of(self, key: str) -> str:
        """分屏时 `key` 摆在哪一边；没分屏或者它不在两格里给空串。"""
        if not self._key:
            return ""
        if key == self._key:
            return self._side
        if key and key == self._win.current_page_key():
            return other_side(self._side)
        return ""

    def pane_page(self):
        """副格里那一页的控件（没分屏为 None）。"""
        item = self._side_lay.itemAt(0) if self._side_lay.count() else None
        return item.widget() if item is not None else None

    # ================================================================ 放得下吗

    def need(self) -> int:
        """两格并排至少要多宽（两格的下限 + 中间那道分隔条）。"""
        return int(self._stack.minimumWidth() + self.side_pane.minimumWidth() + self.panes.handleWidth())

    def cell_frame(self) -> int:
        """两格外面那一层 `workCell` 的左右边框加起来多宽。全局样式给它画了 1px 边（base.qss `#workCell`），
        两格能分的只是框里面那一截：从外面量的地方（窗口下限、`fit_work` 拿到的工作区宽、窗口没显示时估的
        `room`）都要刨掉它。2026-09-28 查出：不刨的话缩到下限两格各 599——离屏单跑的用例没有全局样式、一直是绿的，
        排在给整个应用上过样式的用例后面才红（真程序恒有全局样式，红的那一面才是真的）。"""
        cell = self.panes.parentWidget()
        if cell is None:
            return 0
        cell.ensurePolished()
        m = cell.contentsMargins()
        return int(m.left() + m.right())

    def room(self) -> int:
        """工作区此刻能给两格多宽。主窗口没显示过（自检、有的用例）时按窗口宽估。"""
        win = self._win
        if not win.is_workspace_open():
            return 0
        if not win.isHidden():
            width = self.panes.width()
            if width > 0:
                return int(width)
        total = max(0, win.width() - T.sider_width - int(T.px(_BODY_GAP)) - self.cell_frame())
        if win.is_chat_open():
            total //= 2
        return int(total)

    def can_put(self, key: str, side: str) -> bool:
        """`key` 那一页能不能摆进 `side` 那一半。四条都要满足：工作区开着且不是明言AI 页、不是明言AI、
        放得下两格、另一半有页可摆（没分屏时拖的就是眼前这一页的话，得另有一签能顶到另一半去）。
        已经在那一半上的不算（松手什么都不变，不摆落点）。"""
        win = self._win
        key = str(key or "")
        if side not in SIDES or not key or key == "chat" or key not in win._pages:  # noqa: SLF001
            return False
        if not win.is_workspace_open() or win.is_chat_page():
            return False
        if self.room() < self.need():
            return False
        if self._key:
            return self.pane_of(key) != side
        primary = win.current_page_key()
        if key == primary:
            return bool(self._other_for(key))
        return bool(primary)

    def _other_for(self, key: str) -> str:
        """没分屏时把眼前这一页 `key` 挪到半边去，另一半摆谁：历史里最近的一页 > 右邻 > 左邻
        （都得是开着签、在页面栈里的页）。没有给空串。"""
        win = self._win
        tabs = list(win._open_tabs)  # noqa: SLF001

        def ok(k: str) -> bool:
            page = win._pages.get(k)  # noqa: SLF001
            return bool(k and k != key and k != "chat" and page is not None and k in tabs
                        and not self.off_stack(k) and self._stack.indexOf(page) >= 0)

        for k, _params in reversed(win._history):  # noqa: SLF001
            if ok(k):
                return k
        if key in tabs:
            i = tabs.index(key)
            for k in tabs[i + 1:]:
                if ok(k):
                    return k
            for k in reversed(tabs[:i]):
                if ok(k):
                    return k
        return ""

    # ================================================================ 挪页面（只挪，不调进门 / 离开）

    def _stack_add(self, page, *, current: bool = False) -> None:
        if self._stack.indexOf(page) < 0:
            self._stack.addWidget(page)
        if current:
            self._stack.setCurrentWidget(page)

    def _stack_remove(self, page) -> None:
        if self._stack.indexOf(page) >= 0:
            self._stack.removeWidget(page)

    def _pane_put(self, page) -> None:
        self._side_lay.addWidget(page)
        page.show()

    def _pane_take(self):
        """把副格里那一页从布局里摘下来（控件还挂在副格名下，调用方马上给它换个地方）。"""
        page = self.pane_page()
        if page is not None:
            self._side_lay.removeWidget(page)
        return page

    def _show_pane(self, side: str) -> None:
        """副格摆到 `side` 那一边、露出来、两格五五分，主窗口下限抬到放得下两格。"""
        self._side = side
        if side == "left":
            self.panes.insertWidget(0, self.side_pane)
        else:
            self.panes.insertWidget(0, self._stack)
        self.side_pane.show()
        total = max(self.room(), self.need())
        half = total // 2
        self.panes.setSizes([half, total - half])
        self._win._sync_min_width()  # noqa: SLF001

    def _hide_pane(self) -> None:
        """副格收起来、状态清掉、主窗口下限放回去。页面由调用方先挪走。"""
        self.side_pane.hide()
        self._key = ""
        self._side = ""
        self._split_active = False
        self.panes.insertWidget(0, self._stack)
        self._win._sync_min_width()  # noqa: SLF001

    def _take_from_window(self, key: str):
        """把开在单独窗口里的那一页摘回来（不调进门 / 离开），那扇窗关掉、收掉（`PageWindow.dispose`：
        摘掉窗框的过滤器再 deleteLater，不留给垃圾回收——见那边的说明）。没有那扇窗给 None。"""
        win = self._win
        holder = win._windows.pop(key, None)  # noqa: SLF001
        if holder is None:
            return None
        page = holder.take_page()
        try:
            holder.close()
            dispose = getattr(holder, "dispose", None)
            if callable(dispose):
                dispose()
            else:
                holder.deleteLater()
        except RuntimeError:
            pass
        return page

    @staticmethod
    def _enter(page, params=None) -> None:
        fn = getattr(page, "on_enter", None)
        if callable(fn):
            fn(params)

    @staticmethod
    def _leave(page) -> None:
        fn = getattr(page, "on_leave", None)
        if callable(fn):
            fn()

    def _push_history(self, page) -> None:
        win = self._win
        key = win._page_key_of(page)  # noqa: SLF001
        if key:
            win._history.append((key, None))  # noqa: SLF001
            del win._history[:-win._HISTORY_MAX]  # noqa: SLF001

    # ================================================================ 动作

    def put(self, key: str, side: str, *, check: bool = True) -> bool:
        """把 `key` 那一页摆进 `side` 那一半（拖到左半 / 右半、菜单「在左边 / 右边分屏」、从单独窗口拖回半边
        都走这里）。进门 / 离开照文件头那张表。放不下回 False，什么都不动。"""
        win = self._win
        key = str(key or "")
        if check and not self.can_put(key, side):
            return False
        page = win._pages[key]  # noqa: SLF001
        win._return_dock_for(key)  # noqa: SLF001
        windowed = key in win._windows  # noqa: SLF001
        primary = win.current_page_key()
        self._busy += 1
        try:
            if windowed:
                self._take_from_window(key)
            if self._key:
                if side == self._side:
                    # 落在副格那一半：顶掉副格里那一页（它回栈里藏着），拖的是主格那一页就两格对调
                    if key == primary:
                        self._swap()
                    else:
                        old = self._pane_take()
                        if old is not None:
                            self._stack_add(old)
                        self._stack_remove(page)
                        self._pane_put(page)
                        self._key = key
                        if old is not None:
                            self._leave(old)
                        if not windowed:
                            self._enter(page)
                    self._split_active = True
                else:
                    # 落在主格那一半：拖的是副格那一页就对调，别的页就顶上主格（原来那页回栈里藏着）
                    if key == self._key:
                        self._swap()
                    else:
                        win._switch_stack(key, None, record=True, enter=not windowed)  # noqa: SLF001
                    self._split_active = False
            else:
                if key == primary:
                    other = self._other_for(key)
                    if not other:
                        return False
                    # 顶到主格的那一页可能正被眼睛的小窗借着几件（它此前藏在栈里）：先还回去
                    win._return_dock_for(other)  # noqa: SLF001
                    other_page = win._pages[other]  # noqa: SLF001
                    # 先把栈停到另一页上再摘：摘掉当前页时 QStackedWidget 会自己随便挑个邻居顶上
                    self._stack.setCurrentWidget(other_page)
                    self._stack_remove(page)
                    self._pane_put(page)
                    self._key = key
                    self._show_pane(side)
                    self._enter(other_page)
                else:
                    self._stack_remove(page)
                    self._pane_put(page)
                    self._key = key
                    self._show_pane(side)
                    if not windowed:
                        self._enter(page)
                self._split_active = True
            if key not in win._open_tabs:  # noqa: SLF001
                win._open_tabs.append(key)  # noqa: SLF001
        finally:
            self._busy -= 1
        win._sync_chrome_state()  # noqa: SLF001
        self._focus_active()
        return True

    def _swap(self) -> None:
        """两格对调：副格那一页升到主格当前、主格那一页挪进副格。两页一直露着，不调进门 / 离开。"""
        win = self._win
        primary_page = self._stack.currentWidget()
        pane_page = self._pane_take()
        if pane_page is None or primary_page is None:
            return
        self._stack_add(pane_page, current=True)
        self._stack_remove(primary_page)
        self._pane_put(primary_page)
        self._key = win._page_key_of(primary_page)  # noqa: SLF001

    def unsplit(self, keep: str = "primary", *, record: bool = True) -> bool:
        """取消分屏。`keep` = 留哪一页在眼前：primary（主格，副格那页回栈里藏着 → `on_leave`）/
        split（副格那页升到主格当前、不调进门，原来主格那页回栈里藏着 → `on_leave`，`record` 时压进历史）/
        active（人此刻在用的那一格）。没分屏回 False。"""
        if not self._key:
            return False
        win = self._win
        if keep == "active":
            keep = "split" if self._split_active else "primary"
        self._busy += 1
        try:
            pane_page = self._pane_take()
            if keep == "split" and pane_page is not None:
                old = self._stack.currentWidget()
                self._stack_add(pane_page, current=True)
                if record and old is not None and old is not pane_page:
                    self._push_history(old)
                self._hide_pane()
                if old is not None and old is not pane_page:
                    self._leave(old)
            else:
                if pane_page is not None:
                    self._stack_add(pane_page)
                self._hide_pane()
                if pane_page is not None:
                    self._leave(pane_page)
        finally:
            self._busy -= 1
        win._sync_chrome_state()  # noqa: SLF001
        return True

    def fit_work(self, work) -> None:
        """外壳要把工作区摆成 `work` 宽（`_apply_cells`）：放不下两格就先取消分屏、留下人此刻在用的那一格
        （AI 栏五五分赢，v0.4.1 第 3 条；**不自动恢复**）。工作区要藏起来（`work` 为 None）时不动分屏。"""
        if self._key and work is not None and int(work) - self.cell_frame() < self.need():
            self.unsplit("active")

    def detach(self, key: str) -> bool:
        """分屏时两格里露着的一页要拎进单独的窗口：把它摘出来（不在栈里、也不在副格里，调用方马上交给
        新窗），另一页留在主格当前、分屏收掉。两页一直露着，不调进门 / 离开。`key` 不在两格里回 False。"""
        win = self._win
        if not self._key or key not in (self._key, win.current_page_key()):
            return False
        self._busy += 1
        try:
            if key == self._key:
                self._pane_take()
            else:
                pane_page = self._pane_take()
                if pane_page is not None:
                    self._stack_add(pane_page, current=True)
                self._stack_remove(win._pages[key])  # noqa: SLF001
            self._hide_pane()
        finally:
            self._busy -= 1
        return True

    def redock(self, key: str, side: str | None = None, index: int | None = None) -> bool:
        """把开在单独窗口里的那一页收回主窗口：`side` 给了就摆进那一半，没给就回页面栈当主格当前
        （原来那页回栈里藏着、压进历史）；`index` 给了就把它的签挪到第几个缝。它一直露着，不调进门。"""
        win = self._win
        key = str(key or "")
        if key not in win._windows:  # noqa: SLF001
            return False
        if side:
            if not self.put(key, side):
                return False
        else:
            self._busy += 1
            try:
                self._take_from_window(key)
                win._switch_stack(key, None, record=True, enter=False)  # noqa: SLF001
            finally:
                self._busy -= 1
            self._focus_active()
        if index is not None and index >= 0:
            self.move_tab(key, index)
        return True

    def move_tab(self, key: str, index: int) -> None:
        """把 `key` 那一签挪到第 `index` 个缝上（`TabStrip.insert_index_at` 数的缝）。"""
        win = self._win
        win._open_tabs[:] = moved_order(win._open_tabs, key, index)  # noqa: SLF001
        win._sync_tabs()  # noqa: SLF001

    def activate(self, which: str) -> None:
        """人点了分屏里某一格的签（或者 Ctrl+Tab 轮到它）：那一格成为活动格，焦点放进去。"""
        if not self._key:
            return
        self._split_active = which == "split"
        self._win._sync_chrome_state()  # noqa: SLF001
        self._focus_active()

    def refresh_theme(self) -> None:
        """换了字号：两格之间那道分隔条跟着量一次（颜色画的时候现取，不用管）。"""
        self.panes.setHandleWidth(int(T.px(PANE_GAP)))

    def on_primary_switched(self) -> None:
        """主格换了一页（侧栏、Ctrl+K、AI、返回都落到主格）：活动格回到主格。"""
        self._split_active = False

    def _focus_active(self) -> None:
        """焦点放进活动的那一格（已经在里面就不动，别抢人正在打字的输入框）。"""
        if not self._key:
            return
        container = self.side_pane if self._split_active else self._stack
        page = self.pane_page() if self._split_active else self._stack.currentWidget()
        if page is None:
            return
        try:
            focused = QApplication.focusWidget()
            if focused is not None and container.isAncestorOf(focused):
                return
            self._busy += 1
            try:
                page.setFocus(Qt.FocusReason.OtherFocusReason)
            finally:
                self._busy -= 1
        except RuntimeError:
            pass

    def _on_focus_changed(self, _old, new) -> None:
        """焦点落进哪一格，哪一格就是活动格（侧栏高亮、开窗、Ctrl+W、返回都跟着它）。"""
        if self._busy or not self._key or new is None:
            return
        try:
            if self.side_pane.isAncestorOf(new):
                active = True
            elif self._stack.isAncestorOf(new):
                active = False
            else:
                return
        except RuntimeError:
            return
        if active != self._split_active:
            self._split_active = active
            self._win._sync_chrome_state()  # noqa: SLF001

    # ================================================================ 落在哪儿

    def _main_up(self) -> bool:
        win = self._win
        try:
            return not win.isHidden() and not win.isMinimized()
        except RuntimeError:
            return False

    @staticmethod
    def _contains(widget, gpos: QPoint) -> bool:
        try:
            return (widget is not None and not widget.isHidden()
                    and widget.frameGeometry().contains(QPoint(gpos)))
        except RuntimeError:
            return False

    @staticmethod
    def _global_rect(widget) -> QRect:
        return QRect(widget.mapToGlobal(QPoint(0, 0)), widget.size())

    def _top_at(self, gpos: QPoint, skip=None):
        """真 Windows 上问系统光标底下是我们哪一扇顶层窗（按 z 序，影子是穿透的、不算；`skip` 也不算——
        单独窗口那一枚签拖着时那扇窗就在光标底下，判落点得把它排除在外，按几何往下判）；
        离屏与别的平台给 None，按几何判（离屏的 topLevelAt 不认 z 序，用例得是确定的）。"""
        from ui.widgets.window_chrome import on_native_windows

        if not on_native_windows():
            return None
        try:
            top = QApplication.topLevelAt(QPoint(gpos))
        except RuntimeError:
            return None
        if top is TabDragGhost.instance() or (skip is not None and top is skip):
            return None
        return top

    def _over_our_windows(self, gpos: QPoint, skip=None) -> bool:
        """落在我们别的顶层窗上（单独窗口、眼睛、小窗、四个泡）：松手什么都不做。"""
        win = self._win
        for holder in list(win._windows.values()):  # noqa: SLF001
            if holder is not skip and self._contains(holder, gpos):
                return True
        for name in ("_eye", "_dock", "_bubbles"):
            if self._contains(getattr(win, name, None), gpos):
                return True
        return False

    def _body_widget(self):
        """工作区那一块（页面那一块，不含标题栏页签条）是哪个控件：工作区露着 = 两格那一块；
        明言AI 占满工作区 = 明言AI 那一格。都没有（工作区藏着、明言AI 也被借走了）给 None。"""
        win = self._win
        try:
            if not win._work_cell.isHidden() and not self.panes.isHidden():  # noqa: SLF001
                return self.panes
            holder = getattr(win, "_chat_holder", None)
            if win.is_chat_page() and holder is not None and not holder.isHidden():
                return holder
        except RuntimeError:
            pass
        return None

    def band_at(self, gpos: QPoint) -> str:
        """落在工作区三段里的哪一段：left / middle / right（`SIDE_BAND`，按工作区的宽算，分屏时也一样）；
        不在工作区上给空串。"""
        body = self._body_widget()
        if body is None:
            return ""
        rect = self._global_rect(body)
        gpos = QPoint(gpos)
        if not rect.contains(gpos):
            return ""
        return band_of(rect, gpos.x())

    def _on_title_band(self, gpos: QPoint) -> bool:
        """落在主窗口标题栏那一行上、又不在任何一颗键上（返回 / 开窗 / 明言AI、右边三颗窗口键）：
        页签后面那段空白、签与签之间的缝、细栏两头的边距。这一带松手算落在页签条上
        （2026-09-28 复核：页签排只有签那么宽，签后面那段最顺手的空白原先落不下——把单独窗口那枚签
        拖回来、把一签拖到最后，都得正好松在某一签上）。"""
        win = self._win
        bar = getattr(win, "_title_bar", None)
        if bar is None or not self._over(bar, gpos):
            return False
        keys = [getattr(bar, "caption", None)]
        header = getattr(win, "_content_header", None)
        buttons = getattr(header, "button_widgets", None)
        if callable(buttons):
            keys.extend(buttons())
        return not any(self._over(w, gpos) for w in keys)

    def _over(self, widget, gpos: QPoint) -> bool:
        """`widget` 露着、全局点落在它身上（按它在屏幕上的矩形，子控件也能判）。"""
        try:
            return (widget is not None and not widget.isHidden()
                    and self._global_rect(widget).contains(QPoint(gpos)))
        except RuntimeError:
            return False

    def zone(self, key: str, gpos: QPoint, source: str = SOURCE_MAIN) -> DropZone:
        """全局点 `gpos` 上松手算什么（纯几何）。见 `DropZone`。

        判的先后：落在我们别的窗上 → none；主窗口上：侧栏 → none、页签条与标题栏那一行上没有键的空白
        （`_on_title_band`）→ strip（插到离得最近的缝，签后面那段空白 = 最后）、工作区左右两段 → left / right
        （放不下分屏就落不下）、工作区中间那一段 → window（开到单独的窗口，总落得下）、
        别处（标题栏上的键、AI 栏、底栏）→ none；主窗口外 → outside。
        单独窗口拖自己那一枚签（`source="window"`）：那扇窗跟着光标走、就在光标底下，**判的时候把它排除在外**；
        收不回去的地方（none，以及放不下分屏时的左右两段）一律算 outside——松手那扇窗就停在那儿，
        光标照常是抓着的手（2026-09-28 复核：落不下的半边原先仍答「左 / 右、落不下」，
        光标成了禁止，而那扇窗早已跟着走过去、松手也停在那儿——光标说的与窗做的对不上）。"""
        win = self._win
        key = str(key or "")
        gpos = QPoint(gpos)
        if not key or key == "chat" or key not in win._pages:  # noqa: SLF001
            return DropZone()
        own = win._windows.get(key) if source == SOURCE_WINDOW else None  # noqa: SLF001
        found = self._zone_under(key, gpos, own)
        if own is not None and (found.kind == "none" or (found.kind in SIDES and not found.allowed)):
            return DropZone("outside", -1, True)
        return found

    def _zone_under(self, key: str, gpos: QPoint, own) -> DropZone:
        """`zone` 的几何那一半（`own` = 判的时候当它不存在的那扇单独窗口）。"""
        win = self._win
        top = self._top_at(gpos, skip=own)
        if top is not None and top is not win:
            return DropZone()
        if self._main_up() and win.frameGeometry().contains(gpos):
            sidebar = getattr(win, "_sidebar", None)
            if sidebar is not None and not sidebar.isHidden() and self._global_rect(sidebar).contains(gpos):
                return DropZone()
            strip = win._content_header.tab_strip()  # noqa: SLF001
            if strip.isVisible() and (strip.contains_global(gpos) or self._on_title_band(gpos)):
                return DropZone("strip", strip.insert_index_at(gpos), True)
            band = self.band_at(gpos)
            if band in SIDES:
                return DropZone(band, -1, self.can_put(key, band))
            if band == "middle":
                return DropZone("window", -1, True)
            return DropZone()
        if self._over_our_windows(gpos, skip=own):
            return DropZone()
        return DropZone("outside", -1, True)

    # ================================================================ 松手

    def drop(self, key: str, gpos: QPoint, source: str = SOURCE_MAIN) -> str:
        """在 `gpos` 上松手：按 `zone` 做。回做了哪一种（strip / left / right / window / outside；
        什么都没做给空串）。"""
        return self.apply_drop(key, self.zone(key, gpos, source), gpos, source)

    def apply_drop(self, key: str, zone: DropZone, gpos: QPoint | None = None,
                   source: str = SOURCE_MAIN, moved: bool = False) -> str:
        """照 `zone` 做。`moved` = 这一趟里那扇单独窗口已经跟着光标走到了松手的地方（不用再挪）。"""
        win = self._win
        key = str(key or "")
        if not zone.allowed or not key:
            return ""
        if zone.kind == "strip":
            if key in win._windows:  # noqa: SLF001
                self.redock(key, None, zone.index)
            elif key == self._key:
                # 副格那一签放回页签条：取消分屏、它升到主格当前（原来那页回栈里藏着）
                self.unsplit("split")
                self.move_tab(key, zone.index)
            else:
                self.move_tab(key, zone.index)
            return "strip"
        if zone.kind in SIDES:
            return zone.kind if self.put(key, zone.kind) else ""
        if zone.kind in FLOAT_KINDS and gpos is not None:
            if key in win._windows:  # noqa: SLF001
                if not (source == SOURCE_WINDOW and moved):
                    self._move_window(key, gpos)
            else:
                win.open_in_window(key, at=QPoint(gpos))
            return zone.kind
        return ""

    @staticmethod
    def _pinned(holder) -> bool:
        """那扇窗最大化 / 全屏着（挪不得：挪一扇最大化的窗，它还记着自己是最大化的，样子就乱了）。"""
        try:
            return bool(holder.isMaximized() or holder.isFullScreen())
        except RuntimeError:
            return True

    def _move_window(self, key: str, gpos: QPoint) -> None:
        """开在单独窗口里的那一页被拖到别处松手（从主窗口页签条上拖它那一签、或者不是一路跟着走过来的）：
        那扇窗挪过去，光标落在它标题栏那枚签上，钳进那块屏的可用区。最大化着的不挪，只抬到前面。"""
        holder = self._win._windows.get(key)  # noqa: SLF001
        if holder is None:
            return
        if not self._pinned(holder):
            holder.move(tear_off_position(gpos, holder.size(), eye_geometry.live_screens()))
        self._win._raise_window(holder)  # noqa: SLF001

    def _follow(self, gpos: QPoint) -> None:
        """单独窗口那一枚签拖着：那扇窗跟着光标走——按下那一点在哪儿，它就在光标底下那一点上
        （原点是按下的那一点，不落后一个起拖距离）。只钳上边：标题栏不许跑到那块屏的可用区上面去，
        别的边随它出屏（同 Windows 自己拖标题栏；光标总在某块屏上，按下的那一点就总够得着）。"""
        live = self._live
        if live is None:
            return
        holder, origin, press = live
        gpos = QPoint(gpos)
        target = QPoint(origin) + (gpos - QPoint(press))
        picked = eye_geometry.pick_area(self._screens, at=gpos) if self._screens else None
        if picked is not None:
            target.setY(max(target.y(), picked[1].y()))
        try:
            if holder.pos() != target:
                holder.move(target)
        except RuntimeError:
            self._live = None

    def _fade(self, on: bool) -> None:
        """跟着走的那扇窗淡下去（停在收得回去的地方）/ 还原。只在变了的时候动。"""
        live = self._live
        if live is None:
            return
        want = DOCK_OPACITY if on else 1.0
        try:
            if abs(float(live[0].windowOpacity()) - want) > 0.01:
                live[0].setWindowOpacity(want)
        except RuntimeError:
            pass

    def place_torn_off(self, holder, at: QPoint) -> None:
        """拖出来新开的那扇窗：不比那块屏大、光标落在它那枚签上（`tear_off_position`）。"""
        screens = eye_geometry.live_screens()
        size = fit_into(holder.size(), at, screens)
        # 页面自己的下限：还没露面时 resize 不按布局的下限夹，露面那一下才撑开——按撑开之前的大小
        # 算位置，右下角就会出屏（离屏实测差 14px），所以先按下限撑好再算
        size = size.expandedTo(holder.minimumSizeHint()).expandedTo(holder.minimumSize())
        holder.resize(size)
        holder.move(tear_off_position(at, holder.size(), screens))

    # ================================================================ 拖的时候屏幕上那两样

    def watch_strip(self, strip, source: str) -> None:
        """接一排页签的拖与右键（主窗口标题栏那排 / 单独窗口标题栏上那一枚）。"""
        strip.drag_started.connect(lambda key: self.on_drag_started(key, source))
        strip.drag_moved.connect(lambda key, pos: self.on_drag_moved(key, pos, source))
        strip.drag_released.connect(lambda key, pos: self.on_drag_released(key, pos, source))
        strip.drag_cancelled.connect(lambda key: self.on_drag_cancelled(key, source))
        strip.context_requested.connect(lambda key, pos: self.show_tab_menu(key, pos, source))

    def _strip_of(self, key: str, source: str):
        win = self._win
        if source == SOURCE_WINDOW:
            holder = win._windows.get(key)  # noqa: SLF001
            getter = getattr(holder, "tab_strip", None)
            return getter() if callable(getter) else None
        return win._content_header.tab_strip()  # noqa: SLF001

    def is_dragging(self) -> bool:
        return self._drag is not None

    def on_drag_started(self, key: str, source: str = SOURCE_MAIN) -> None:
        """起拖。主窗口那排：影子露出来（签的样子；从主窗口拖一页正露着的，另备一张页面缩略图，
        拖出窗外 / 拖到工作区中间那一段才露）。单独窗口那一枚：不摆影子——那扇窗自己跟着光标走
        （原点 = 按下的那一点，`TabStrip.drag_press_global`）；最大化 / 全屏着的不跟着走。"""
        win = self._win
        self._drag = (key, source)
        self._live = None
        self._screens = []
        strip = self._strip_of(key, source)
        if source == SOURCE_WINDOW:
            holder = win._windows.get(key)  # noqa: SLF001
            getter = getattr(strip, "drag_press_global", None)
            press = getter() if callable(getter) else None
            if holder is not None and press is not None and not self._pinned(holder):
                self._live = (holder, QPoint(holder.pos()), QPoint(press))
                self._screens = eye_geometry.live_screens()
            return
        btn = strip.tab_button(key) if strip is not None else None
        tab_pm = btn.grab() if btn is not None else QPixmap()
        thumb = None
        page = win._pages.get(key)  # noqa: SLF001
        if (page is not None and key not in win._windows  # noqa: SLF001
                and not page.isHidden()):
            thumb = page.grab()
        TabDragGhost.instance().start(tab_pm, thumb)

    def on_drag_moved(self, key: str, gpos: QPoint, source: str = SOURCE_MAIN) -> None:
        """拖着挪：影子（或那扇单独窗口）跟着光标；落在页签条上竖插入线、落在左右两段上铺那一半、
        落在中间那一段上摆窗口轮廓、落不下换禁止光标（不写字）。"""
        gpos = QPoint(gpos)
        if source == SOURCE_WINDOW:
            self._follow(gpos)
        zone = self.zone(key, gpos, source)
        win = self._win
        main_strip = win._content_header.tab_strip()  # noqa: SLF001
        main_strip.set_insert_marker(zone.index if zone.kind == "strip" else -1)
        if zone.kind in SIDES and zone.allowed:
            self.indicator.show_rect(self.indicator_rect(zone.kind), STYLE_HALF)
        elif zone.kind == "window" and zone.allowed and source == SOURCE_MAIN:
            self.indicator.show_rect(self.window_indicator_rect(), STYLE_WINDOW)
        else:
            self.indicator.hide_indicator()
        if source == SOURCE_WINDOW:
            self._fade(zone.allowed and (zone.kind == "strip" or zone.kind in SIDES))
        else:
            ghost = TabDragGhost.instance()
            ghost.move_to(gpos)
            ghost.set_thumbnail_shown(zone.kind in FLOAT_KINDS and key not in win._windows)  # noqa: SLF001
        strip = self._strip_of(key, source)
        if strip is not None:
            strip.set_drag_allowed(zone.allowed)

    def on_drag_released(self, key: str, gpos: QPoint, source: str = SOURCE_MAIN) -> None:
        gpos = QPoint(gpos)
        if source == SOURCE_WINDOW:
            self._follow(gpos)
        zone = self.zone(key, gpos, source)
        moved = self._live is not None
        self._end_visuals()
        self.apply_drop(key, zone, gpos, source, moved)

    def on_drag_cancelled(self, key: str, source: str = SOURCE_MAIN) -> None:  # noqa: ARG002
        """取消（Esc、切走了程序……）：跟着走的那扇窗回到按下时的位置。"""
        live = self._live
        if live is not None:
            try:
                live[0].move(QPoint(live[1]))
            except RuntimeError:
                pass
        self._end_visuals()

    def _end_visuals(self) -> None:
        """拖完 / 取消：影子藏起来、落点与插入线收掉、淡下去的那扇窗还原。光标由页签那排自己还。"""
        self._fade(False)
        self._drag = None
        self._live = None
        self._screens = []
        self.indicator.hide_indicator()
        TabDragGhost.instance().finish()
        try:
            self._win._content_header.tab_strip().set_insert_marker(-1)  # noqa: SLF001
        except RuntimeError:
            pass

    def _overlay_rect(self, widget) -> QRect:
        """`widget` 在落点那一层（主窗口正文）坐标里的矩形。"""
        return QRect(widget.mapTo(self._overlay, QPoint(0, 0)), widget.size())

    def indicator_rect(self, side: str) -> QRect:
        """左右两段的落点在正文里的位置：分屏时就是那一格本身，没分屏是两格那一块的左半 / 右半。"""
        panes = self.panes
        if self._key:
            return self._overlay_rect(panes.widget(0 if side == "left" else 1))
        return half_rect(self._overlay_rect(panes), side, int(T.px(HALF_GAP)))

    def window_indicator_rect(self) -> QRect:
        """中间那一段的落点：工作区正中一扇小窗的轮廓（宽 = 中间那一段的宽）。工作区没了给空矩形。"""
        body = self._body_widget()
        if body is None:
            return QRect()
        area = self._overlay_rect(body)
        width = int(area.width() * (1.0 - 2 * SIDE_BAND))
        return window_rect(area, width, int(T.px(HALF_GAP)))

    # ================================================================ 页签右键菜单

    def tab_menu_items(self, key: str, source: str = SOURCE_MAIN) -> list:
        """[(名字, 能不能点, 点了做什么), ...]——菜单照它建，用例也照它看。灰着的不说为什么（铁律 12）。

        单独窗口标题栏上那一枚签（`source="window"`）：「关掉这个页签」= 关掉那扇窗（页面回主窗口，
        同签上的关闭标）；主窗口页签条上的那一签关掉只去掉签、窗不动（`close_tab` 的老口径）。"""
        win = self._win
        key = str(key or "")
        known = key in win._pages and key != "chat"  # noqa: SLF001
        windowed = key in win._windows  # noqa: SLF001
        in_view = bool(self._key) and key in (self._key, win.current_page_key())
        keep = "split" if key == self._key else "primary"
        if source == SOURCE_WINDOW and windowed:
            closable = True

            def close() -> None:
                holder = win._windows.get(key)  # noqa: SLF001
                if holder is not None:
                    holder.close()
        else:
            closable = key in win._open_tabs  # noqa: SLF001

            def close() -> None:
                win._on_tab_close(key)  # noqa: SLF001
        return [
            (MENU_LEFT, self.can_put(key, "left"), lambda: self.put(key, "left")),
            (MENU_RIGHT, self.can_put(key, "right"), lambda: self.put(key, "right")),
            (MENU_UNSPLIT, in_view, lambda: self.unsplit(keep)),
            (MENU_WINDOW, known and not windowed, lambda: win._on_window_requested(key)),  # noqa: SLF001
            (MENU_CLOSE, closable, close),
        ]

    def build_tab_menu(self, key: str, source: str = SOURCE_MAIN) -> QMenu:
        menu = QMenu(self._win)
        for name, enabled, fn in self.tab_menu_items(key, source):
            act = menu.addAction(name)
            act.setEnabled(bool(enabled))
            act.triggered.connect(lambda _checked=False, fn=fn: fn())
        return menu

    def show_tab_menu(self, key: str = "home", pos: QPoint | None = None,
                      source: str = SOURCE_MAIN) -> None:
        """页签右键菜单（主窗口页签条与单独窗口那一枚都走这里；自检与 Win7 排查从 `show_tab_menu()` 真 exec）。"""
        menu = self.build_tab_menu(key, source)
        if pos is None:
            btn = self._win._content_header.tab_strip().tab_button(key)  # noqa: SLF001
            pos = btn.mapToGlobal(QPoint(0, btn.height())) if btn is not None else QCursor.pos()
        try:
            menu.exec(QPoint(pos))
        finally:
            # 用完就收（2026-10-04）：不收就每右键一次页签多一扇藏着的菜单窗（约 174 KB，换主题逐个重抛光）。
            # exec 期间 Qt 可能已经删了它（PySide2 上实见，同 table_menu._show），收不了就算了
            try:
                menu.deleteLater()
            except RuntimeError:
                pass
