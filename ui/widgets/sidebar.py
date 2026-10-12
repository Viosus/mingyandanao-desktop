"""左侧边栏（2026-09-24 明言大脑电脑版改版，照抄得到大脑的侧栏，逐个元素对过得到1）。

得到1 左栏自上而下：
1. 应用标 + 名字 + 收起侧栏的小图标；
2. 一个浅灰圆角搜索框，写着「搜索」，右边两个小键帽「Ctrl」「K」；
3. 导航项（图标 + 名字，选中那一项是白底圆角胶囊），中间夹两行灰色小标题分组；
4. 最底下是「下载App」和头像 + 昵称。
我们照着摆，意思对上（用户定的）：
1. 公司 logo +「明言大脑」；缺省是 72px 的图标轨（只剩 logo），鼠标挪进去才展开成 220px 的一整栏。
   2026-09-25 用户拍板「放回侧栏顶上」：原先这里是一枚画出来的眼睛标，公司 logo 改版后哪儿都不显示；
   现在按主题取那一版 PNG 等比缩进来（`brand_logo.BrandLogo`，VI 禁拉伸、禁改色、禁裁切）。
   2026-09-27 用户拍板「把左侧边栏的展开逻辑从按键换成鼠标挪进微缩侧边栏的时候就会自动展开，
   鼠标挪开就会自动收起」：那颗「收起侧栏」键、窗口太窄自动收起（`autofold_below`）、
   记在 ui.yaml 里的 `sidebar.collapsed` 三样一起退休——展开与否不再是一个要人记住的状态。
   展开是**盖在内容列上面的浮层**，工作区一个像素都不挪（壳层 `_place_sidebar` 摆位；
   推着走的话每次悬停两张卡片网格与五五分的 AI 栏都要重排一遍，正是用户抱怨的卡顿）：
   `enterEvent` 起一个短延时（`expand_delay_ms`，扫过去不算）再展开；`leaveEvent` 起一个
   稍长的延时（`collapse_delay_ms`）再收，收之前 `_maybe_collapse` 看一眼——导航项的右键菜单、
   头像菜单、Ctrl+K 那扇窗开着（`activePopupWidget` / `activeModalWidget`，弹出层一开 Qt 就给侧栏
   发 Leave）或者鼠标其实还在栏上，就再等一轮，别把人正在用的菜单底下的栏抽走。
   宽度用 `QVariantAnimation` 走（`animation_ms`）：展开先动宽度、到位了才把字摆出来
   （有地方了才有字，不然字被裁一半）；收起先把字收掉再动宽度。三个时长在 ui.yaml `sidebar:`，
   壳层读一次经 `set_timing` 交进来；`set_collapsed` / `is_rail` 留作状态 API（`--shots` 与测试用，
   `set_collapsed` 不走动画）；
2. 搜索框就是 Ctrl+K 快速跳转的入口（`quick_switcher.py`）；
3. 首页 / 资源 / 明言AI，「文件与知识」整理 / 核对 / 知识库，「客户与拜访」客户 / 会话记录；
4. 「下载App」的位置换成「设置」（用户：「当然还包括设置和用户的头像和 id」），下面头像 + 名字。

几条口径：
- **只发信号，不碰页面与配置**：点哪一项、头像菜单选了什么，一律交给壳层；宽度变了发 `width_changed`，
  壳层照着重新摆浮层。
- **阶段状态挂在导航项上**（原先顶部那条「接单 › 格式 › 核对 › 报价 › 交付」阶段条退休了）：
  卡住的那一步在对应项上挂一个角标，**只读**——点一下只是去那一页。**角标不配悬停说明**
  （2026-09-28 铁律 12，取代了原先「悬停说为什么」）：导航项的悬停只在收成图标轨时说它的名字
  （字藏起来了），展开时字就在键上、不另配悬停。
- 右键导航项「在单独窗口打开」：双开窗口原先唯一的入口是阶段条「更多」菜单里那一条，
  阶段条退休后搬到这里。
- 头像菜单：账号与权限 / 关于 / 退出。「退出」在最后（原先「更多」菜单的口径）。
- 所有图标 QPainter 画（铁律 5：文字里不许有图形字符）；文字纯中文。
- **悬停只许名字与数据**（2026-09-28 铁律 12）：搜索框悬停就是「搜索」；两个右键菜单不开悬停、
  菜单项不带说明（「把『明言AI』开到单独的窗口」灰着不说为什么）；头像块的悬停是身份那一格的
  **数据**（为什么没登录的原因、单机模式用的是哪个库），不接「到设置页…」「联系管理员」这类下一步。
- **新手引导能把栏按住在展开态**（`hold_open`，2026-10-11）：引导的气泡指着侧栏项时栏不能收，
  `_maybe_collapse` 把它当弹出层开着那样看待；松开之后鼠标不在栏上就当场收回图标轨。
"""

from __future__ import annotations

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QCursor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QLabel,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from activity.nav_map import (
    FOLDED_OWNER,
    NAV_BOTTOM,
    NAV_SECTIONS,
    NOT_A_TRANSIENT_OWNER,
    owner_of,
)
from bll.widgets.theme import T
from ui.styles.loader import refresh_style
from ui.widgets.brand_logo import BrandLogo
from ui.widgets.line_icons import bind_icon, paint_icon, token_color
from ui.widgets.tips import data_tip, name_tip

#: 阶段 → 它挂在哪一项上（报价与交付都在「资源」里）
STAGE_TO_NAV = {"intake": "orders", "format": "format", "check": "check",
                "quote": "orders", "deliver": "orders"}

#: 侧栏宽度（展开时，随字号缩放前的基准）；图标轨是 `T.sider_width`
SIDEBAR_WIDTH = 220

#: 鼠标挪进 / 挪开之后等多久再展开 / 收起，展开收起的动画多长（毫秒）。
#: ui.yaml `sidebar:` 那一段与 `activity/main_window.SIDEBAR_DEFAULT` 都是这一份
#: （壳层从这里取，模板与代码缺省逐格相等，测试钉着）。扫过去的那一下不该把栏弹出来，
#: 所以展开要等一小会；收起等得更久一些，从栏上滑到菜单、再滑回来的路上别把栏抽走。
TIMING_DEFAULT = {"expand_delay_ms": 120, "collapse_delay_ms": 350, "animation_ms": 160}

#: 展开时 logo 最高多高、最宽多宽（缩放前的基准）。220 宽的侧栏里要同时放下 logo 与
#: 「明言大脑」四个字：深色版（2.7:1）顶到宽度上限、浅色版（2.1:1）顶到高度上限
LOGO_HEIGHT = 32
LOGO_MAX_WIDTH = 68
#: 收成图标轨时 logo 最高多高（宽度就是图标轨里能用的那么宽）
RAIL_LOGO_HEIGHT = 28


def _dispose_menu(menu) -> None:
    """菜单用完就收（2026-10-04）：`QMenu(self)` 挂在侧栏上，不收就每右键一次多一扇藏着的菜单窗
    （约 174 KB，换主题还要逐个重抛光）。exec 期间 Qt 可能已经把它删了（PySide2 上实见，同
    `table_menu._show`），收不了就算了。"""
    try:
        menu.deleteLater()
    except RuntimeError:
        pass


def _standalone_tip() -> str:
    """单机模式那块头像的悬停：**这台机器的身份与库是什么样**（数据，2026-09-24 复核）。

    原先一律写「全功能可用」——而数据盘上配着公司云库（`db.yaml` 的 engine 是 mysql）的单机机器，
    公司库是被登录闸门挡住、连不上的（`db.company_db_login_gate` 只放公司账号过），
    同 2026-09-15 放行前审指出设置页那句「只字不提库」是一回事。现在按库那边的实话说。
    这里**只读配置、不连库**：`load_db_config` 读一份 yaml，登录闸只在本机验凭据，都不走网络
    （侧栏每次刷身份都会走到这儿，不能为了一句悬停去等 RDS）。
    2026-09-28 铁律 12：只说现状，不接「到设置页「账号与权限」登录」这类下一步。
    """
    try:
        from bll.store import db as _db

        cfg = _db.load_db_config() or {}
        if str(cfg.get("engine") or "sqlite").lower() == "mysql" and _db.company_db_login_gate(cfg):
            # 不说「本机上的功能照常用」：数据盘配的是公司云库时，库一连不上，资源、核对、知识库
            # 这些读库的页都是空的——那半句正好是 09-15 放行前审删掉的那种好听的假话
            return "这台电脑没启用公司账号，公司数据库要登录之后才能连，现在连不上"
    except Exception as exc:  # noqa: BLE001 - 一句悬停查不清不该拦住界面
        import sys

        print(f"[sidebar] 查库配置失败: {exc!r}", file=sys.stderr, flush=True)
        return "这台电脑没启用公司账号，数据库配置读不出来"
    return "这台电脑没启用公司账号，全功能可用（用的是本机的数据库）"


class SidebarSearch(QPushButton):
    """得到那个搜索框：放大镜 +「搜索」+ 右边「Ctrl」「K」两个小键帽。点了就是 Ctrl+K。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sidebarSearch")
        self.setFixedHeight(T.px(40))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # 悬停与读屏名就是名字（铁律 12）：原先那句「搜项目、合同号…（Ctrl+K）」是用法说明
        name_tip(self, "搜索")
        self._rail = False

    def set_rail(self, rail: bool) -> None:
        self._rail = bool(rail)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            radius = float(T.px(8))
            painter.setPen(QPen(token_color("border.search"), 1.0))
            painter.setBrush(token_color("bg.navHover" if self.underMouse() else "bg.search"))
            painter.drawRoundedRect(r, radius, radius)
            s = float(T.px(16))
            if self._rail:
                box = QRectF((self.width() - s) / 2, (self.height() - s) / 2, s, s)
                paint_icon(painter, box, "search", token_color("text.hint"))
                return
            x = float(T.px(12))
            paint_icon(painter, QRectF(x, (self.height() - s) / 2, s, s), "search",
                       token_color("text.hint"))
            painter.setPen(token_color("text.faint"))
            painter.drawText(QRectF(x + s + T.px(8), 0, self.width(), self.height()),
                             int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                             "搜索")
            # 两个小键帽，靠右
            font = QFont(painter.font())
            font.setPixelSize(max(9, T.px(11)))
            painter.setFont(font)
            right = self.width() - T.px(10)
            for cap in ("K", "Ctrl"):
                w = painter.fontMetrics().horizontalAdvance(cap) + T.px(10)
                cap_rect = QRectF(right - w, (self.height() - T.px(20)) / 2, w, T.px(20))
                painter.setPen(QPen(token_color("border.search"), 1.0))
                painter.setBrush(token_color("bg.app"))
                painter.drawRoundedRect(cap_rect, T.px(4), T.px(4))
                painter.setPen(token_color("text.hint"))
                painter.drawText(cap_rect, int(Qt.AlignmentFlag.AlignCenter), cap)
                right -= w + T.px(4)
        finally:
            painter.end()

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


class NavButton(QPushButton):
    """导航项：图标 + 名字；选中是白底胶囊（QSS `#navItem:checked`）。收起成图标轨时只剩图标。"""

    def __init__(self, key: str, label: str, icon: str, parent: QWidget | None = None) -> None:
        super().__init__(label, parent)
        self.key = key
        self.label = label
        self.setObjectName("navItem")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(T.px(40))
        self.setAccessibleName(label)
        bind_icon(self, icon, token="text.primary", size=T.px(18))
        self._badge = QLabel("", self)
        self._badge.setObjectName("navBadge")
        self._badge.hide()
        self._badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._rail = False
        self._badge_text = ""
        self._badge_tone = "normal"

    def set_rail(self, rail: bool) -> None:
        self._rail = bool(rail)
        self.setText("" if rail else self.label)
        self.setProperty("rail", "true" if rail else "false")
        refresh_style(self)
        self._render_badge()

    def set_badge(self, text: str, *, tone: str = "normal") -> None:
        """挂一个角标（空串 = 摘掉）。`tone=blocked` 是卡住了。**不配悬停说明**（铁律 12）。"""
        self._badge_text = text or ""
        self._badge_tone = tone or "normal"
        self._render_badge()

    def _render_badge(self) -> None:
        # 收成图标轨时角标只剩一个红点，**只有卡住才点**——正在做的那一步也点红点就是误报
        show = bool(self._badge_text) and (not self._rail or self._badge_tone == "blocked")
        self._badge.setText("" if self._rail else self._badge_text)
        self._badge.setProperty("tone", self._badge_tone)
        self._badge.setProperty("dot", "true" if self._rail else "false")
        self._badge.setVisible(show)
        refresh_style(self._badge)
        # 悬停只在图标轨上说名字（字藏起来了）；展开时字就在键上，不另配悬停（铁律 12）
        self.setToolTip(self.label if self._rail else "")
        self._place_badge()

    def badge_text(self) -> str:
        """角标上的字（没挂 / 被收起时是空串）。"""
        return self._badge_text if not self._badge.isHidden() else ""

    def _place_badge(self) -> None:
        if self._badge.isHidden():
            return
        self._badge.adjustSize()
        if self._rail:
            side = T.px(8)
            self._badge.setFixedSize(side, side)
            self._badge.move(self.width() - side - T.px(10), T.px(8))
        else:
            self._badge.setMinimumSize(0, 0)
            self._badge.setMaximumSize(16777215, 16777215)
            self._badge.adjustSize()
            self._badge.move(self.width() - self._badge.width() - T.px(8),
                             (self.height() - self._badge.height()) // 2)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._place_badge()


class AccountButton(QPushButton):
    """最底下那块：圆头像（名字的第一个字）+ 名字 + 一行小字（身份与公司）。点了弹头像菜单。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("accountButton")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(T.px(48))
        self._name = "未登录"
        self._detail = ""
        self._signed_in = False
        self._rail = False

    def set_identity(self, name: str, detail: str, *, signed_in: bool, tooltip: str = "") -> None:
        """`tooltip` 只许是身份那一格的**数据**（没登录的原因、单机用的是哪个库），不许是说明（铁律 12）。"""
        self._name = name or "未登录"
        self._detail = detail or ""
        self._signed_in = bool(signed_in)
        data_tip(self, tooltip)
        self.setAccessibleName(f"{self._name} {self._detail}".strip())
        self.update()

    def text(self) -> str:  # noqa: D401 - 测试与读屏按名字取
        return self._name

    def detail(self) -> str:
        return self._detail

    def set_rail(self, rail: bool) -> None:
        self._rail = bool(rail)
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(T.px(180), T.px(48))

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            if self.underMouse():
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(token_color("bg.navHover"))
                painter.drawRoundedRect(r, T.px(8), T.px(8))
            d = float(T.px(32))
            x = float(T.px(6)) if not self._rail else (self.width() - d) / 2
            avatar = QRectF(x, (self.height() - d) / 2, d, d)
            painter.setPen(Qt.PenStyle.NoPen)
            if self._signed_in:
                painter.setBrush(token_color("accent.soft"))
                painter.drawEllipse(avatar)
                painter.setPen(token_color("accent.primary"))
                font = QFont(painter.font())
                font.setPixelSize(max(10, T.px(15)))
                font.setBold(True)
                painter.setFont(font)
                painter.drawText(avatar, int(Qt.AlignmentFlag.AlignCenter), self._name[:1])
            else:
                painter.setBrush(token_color("bg.chip"))
                painter.drawEllipse(avatar)
                s = d * 0.56
                paint_icon(painter, QRectF(avatar.center().x() - s / 2, avatar.center().y() - s / 2,
                                           s, s), "user", token_color("text.faint"))
            if self._rail:
                return
            tx = avatar.right() + T.px(10)
            tw = self.width() - tx - T.px(6)
            font = QFont(self.font())
            font.setPixelSize(max(10, T.px(13)))
            painter.setFont(font)
            painter.setPen(token_color("text.primary"))
            fm = painter.fontMetrics()
            line_h = fm.height()
            top = (self.height() - line_h * (2 if self._detail else 1)) / 2
            painter.drawText(QRectF(tx, top, tw, line_h),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                             fm.elidedText(self._name, Qt.TextElideMode.ElideRight, int(tw)))
            if self._detail:
                small = QFont(font)
                small.setPixelSize(max(9, T.px(11)))
                painter.setFont(small)
                painter.setPen(token_color("text.faint"))
                sfm = painter.fontMetrics()
                painter.drawText(QRectF(tx, top + line_h, tw, line_h),
                                 int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                                 sfm.elidedText(self._detail, Qt.TextElideMode.ElideRight, int(tw)))
        finally:
            painter.end()

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


class Sidebar(QFrame):
    """左侧边栏。页面只建壳层传进来的那几个 key 对应的项（别的页面谁先落地都不怕）。"""

    nav_requested = Signal(str)
    window_requested = Signal(str)
    search_requested = Signal()
    #: 头像菜单：account / about / exit
    account_requested = Signal(str)
    #: 宽度变了（动画的每一帧、以及换字号之后）：壳层照着重摆浮层
    width_changed = Signal(int)

    def __init__(self, pages=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # 不透明（2026-10-04）：展开动画每一帧原先连底下那一页一起重画（实测一次展开 433 次绘制）；
        # 侧栏的 QSS 底色本来就是铺满的一整块纯色（base.qss `#sidebar`），自己在 paintEvent 里铺上
        # 同一个 token，样子一个像素不变，底下的页面就不用跟着画了
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        wanted = set(pages) if pages is not None else None
        self._wanted = wanted
        self._current = ""
        #: 上一次亮着的**工作区**那一项（不是「明言AI」）：过路页挂在它上面（nav_map.owner_of）
        self._work_owner = ""
        #: 逻辑状态：要不要展开（鼠标在栏上 / `set_collapsed(False)`）。`is_rail()` 回答的是它
        self._expanded = False
        #: 画面状态：字、分组标题、角标此刻是按图标轨摆的还是按展开摆的（动画途中两者会不一样）
        self._rail_mode = None
        #: 新手引导正指着侧栏项（`hold_open`，2026-10-11）：按住在展开态，鼠标走开也不收
        self._hold_open = False
        self.buttons: dict[str, NavButton] = {}
        self._section_labels: list[QLabel] = []

        # 鼠标挪进 / 挪开之后的两个延时与宽度动画（时长见 TIMING_DEFAULT，壳层 `set_timing` 可改）
        self._expand_timer = QTimer(self)
        self._expand_timer.setSingleShot(True)
        self._expand_timer.timeout.connect(self._on_expand_timer)
        self._collapse_timer = QTimer(self)
        self._collapse_timer.setSingleShot(True)
        self._collapse_timer.timeout.connect(self._maybe_collapse)
        self._anim = QVariantAnimation(self)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim_value)
        self._anim.finished.connect(self._on_anim_finished)
        self.set_timing(TIMING_DEFAULT["expand_delay_ms"], TIMING_DEFAULT["collapse_delay_ms"],
                        TIMING_DEFAULT["animation_ms"])

        col = QVBoxLayout(self)
        self._col = col
        col.setContentsMargins(T.px(12), T.px(12), T.px(12), T.px(12))
        col.setSpacing(T.px(4))

        # 顶上那一行：展开时「logo 明言大脑」一行摆开；图标轨上只剩 logo 居中（`_lay_out_head`）。
        # 2026-09-27 之前这一行右边还有一颗收起键、图标轨上它在 logo 下面——键随鼠标展开一起退休了
        self._head = QGridLayout()
        self._head.setHorizontalSpacing(T.px(8))
        self._head.setVerticalSpacing(T.px(8))
        self._logo = BrandLogo()
        self._wordmark = QLabel("明言大脑")
        self._wordmark.setObjectName("sidebarWordmark")
        col.addLayout(self._head)
        col.addSpacing(T.px(10))

        self._search = SidebarSearch()
        self._search.clicked.connect(self.search_requested)
        col.addWidget(self._search)
        col.addSpacing(T.px(10))

        for title, items in NAV_SECTIONS:
            built = [(k, label, icon) for k, label, icon in items
                     if wanted is None or k in wanted]
            if not built:
                continue
            if title:
                col.addSpacing(T.px(6))
                cap = QLabel(title)
                cap.setObjectName("navSection")
                self._section_labels.append(cap)
                col.addWidget(cap)
            for k, label, icon in built:
                col.addWidget(self._make_button(k, label, icon))

        col.addStretch(1)
        for k, label, icon in NAV_BOTTOM:
            if wanted is None or k in wanted:
                col.addWidget(self._make_button(k, label, icon))
        self._account = AccountButton()
        self._account.clicked.connect(self.show_account_menu)
        col.addWidget(self._account)

        # 缺省是图标轨（不走动画）；导航项 / 搜索 / 头像块按 objectName 排除在按下波纹之外
        # （用户点名侧栏不要，名单在 press_feedback.EXCLUDED），所以这里没有 press_feedback.attach
        self.set_expanded(False, animate=False)
        self.refresh_identity()

    # ---- 导航项 ----

    def _make_button(self, key: str, label: str, icon: str) -> NavButton:
        btn = NavButton(key, label, icon)
        btn.clicked.connect(lambda _=False, k=key: self._on_clicked(k))
        btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        btn.customContextMenuRequested.connect(
            lambda pos, k=key, b=btn: self.show_nav_menu(k, b.mapToGlobal(pos)))
        self.buttons[key] = btn
        return btn

    def _on_clicked(self, key: str) -> None:
        # 高亮由壳层在真的切过去之后再设（set_current）；这里先把勾还原，免得点了没切成还亮着
        self.set_current(self._current)
        self.nav_requested.emit(key)

    def set_current(self, page_key: str) -> None:
        """某一页打开了：亮对应那一项（收进别处的页面亮它的归属项，过路页不改高亮）。

        过路页挂在**上一个工作区页面**那一项上，不挂在「明言AI」上（2026-09-24 复核）：
        从明言AI 页出来、AI 又开了 Excel，原先侧栏还亮着明言AI，而工作区摆的是 Excel。
        """
        owner = owner_of(page_key, self._work_owner) if page_key else ""
        self._current = owner
        if owner and owner not in NOT_A_TRANSIENT_OWNER:
            self._work_owner = owner
        for k, btn in self.buttons.items():
            btn.setChecked(k == owner)

    def current(self) -> str:
        return self._current

    def set_states(self, states) -> None:
        """阶段状态 → 导航项角标。卡住的那一步最要紧（红），其次是正在做的那一步的角标。
        角标上的字是算出来的数据（「8 个错误」这类）；为什么卡住不再挂进悬停（铁律 12）。"""
        per_nav: dict[str, list] = {}
        for st in states or []:
            nav = STAGE_TO_NAV.get(getattr(st, "key", ""))
            if nav:
                per_nav.setdefault(nav, []).append(st)
        for key, btn in self.buttons.items():
            stages = per_nav.get(key) or []
            blocked = next((s for s in stages if s.state == "blocked"), None)
            active = next((s for s in stages if s.state == "active" and s.badge), None)
            if blocked is not None:
                btn.set_badge(blocked.badge or "卡住了", tone="blocked")
            elif active is not None:
                btn.set_badge(active.badge, tone="normal")
            else:
                btn.set_badge("")

    # ---- 图标轨 / 展开：鼠标挪进来展开、挪开收起 ----

    def set_timing(self, expand_ms: int, collapse_ms: int, anim_ms: int) -> None:
        """三个时长（毫秒）：挪进去等多久展开、挪开等多久收起、宽度动画多长。壳层从 ui.yaml 读来。"""
        self._expand_timer.setInterval(max(0, int(expand_ms)))
        self._collapse_timer.setInterval(max(0, int(collapse_ms)))
        self._animation_ms = max(0, int(anim_ms))
        self._anim.setDuration(self._animation_ms)

    def set_collapsed(self, collapsed: bool) -> None:
        """状态 API（`--shots` 与测试用）：当场收成图标轨 / 展开，不走动画。"""
        self.set_expanded(not collapsed, animate=False)

    def is_rail(self) -> bool:
        """现在是不是图标轨（逻辑状态；展开动画途中字还没摆出来，这里已经是 False）。"""
        return not self._expanded

    def hold_open(self, on: bool) -> None:
        """新手引导指着侧栏项的那几步把栏按住在展开态（2026-10-11，`activity/tour_controller.py` 调）。

        按住：当场展开（不走动画，气泡要按展开后的几何摆）；`_maybe_collapse` 把它当弹出层开着那样看待
        ——鼠标走开也只是再等一轮，不收。松开：鼠标不在栏上就当场收成图标轨；还在栏上就留着，
        之后照常走鼠标离开那条路。宽度变了照旧发 `width_changed`（壳层按它重摆气泡）。
        """
        on = bool(on)
        self._hold_open = on
        if on:
            if not self._expanded or self._rail_mode is not False:
                self.set_expanded(True, animate=False)
            return
        if not self.underMouse():
            self.set_expanded(False, animate=False)

    def set_expanded(self, expanded: bool, *, animate: bool = True) -> None:
        """展开 / 收成图标轨。

        展开：先把宽度动过去，到位（`_on_anim_finished`）才 `_apply_mode(rail=False)` 把字摆出来
        ——有地方了才有字，不然动画途中字被裁掉半截；收起反过来：先按图标轨把字收掉，再动宽度。
        `animate=False` 当场到位（换字号、截图、测试）。正在动的动画先停掉，从此刻的宽度接着走。
        """
        self._expanded = bool(expanded)
        self._expand_timer.stop()
        self._collapse_timer.stop()
        self._anim.stop()
        target = T.px(SIDEBAR_WIDTH) if self._expanded else T.sider_width
        if not self._expanded:
            self._apply_mode(rail=True)
        if not animate or self._animation_ms <= 0 or self.width() == target:
            self._set_width(target)
            if self._expanded:
                self._apply_mode(rail=False)
            return
        self._anim.setStartValue(int(self.width()))
        self._anim.setEndValue(int(target))
        self._anim.start()

    def paintEvent(self, event) -> None:  # noqa: N802
        """先铺底色（`bg.sidebar`，画的时候现取，换主题跟着变），再交给 QFrame 照常画。

        设了 WA_OpaquePaintEvent 之后 Qt 不再替它铺 QSS 的背景，这里铺的就是 base.qss 里同一个 token。"""
        p = QPainter(self)
        try:
            p.fillRect(event.rect(), QColor(T.token("bg.sidebar")))
        except (KeyError, AttributeError):
            p.fillRect(event.rect(), self.palette().window())
        finally:
            p.end()
        super().paintEvent(event)

    def _set_width(self, width: int) -> None:
        width = int(width)
        if self.width() != width or self.minimumWidth() != width or self.maximumWidth() != width:
            self.setFixedWidth(width)
        self.width_changed.emit(width)

    def _on_anim_value(self, value) -> None:
        try:
            self._set_width(int(value))
        except (TypeError, ValueError):
            return

    def _on_anim_finished(self) -> None:
        if self._expanded:
            self._apply_mode(rail=False)

    def _on_expand_timer(self) -> None:
        if not self._expanded:
            self.set_expanded(True)

    def _maybe_collapse(self) -> None:
        """收起前看一眼：弹出层 / 模态窗开着，或者鼠标其实还在栏上，就再等一轮。

        导航项右键、头像菜单、Ctrl+K 那扇窗一开，Qt 就给栏发 Leave（弹出层抓走了鼠标）——
        照收不误的话，人正在用的菜单底下那一栏当场缩没了。
        """
        app = QApplication.instance()
        busy = app is not None and (app.activePopupWidget() is not None
                                    or app.activeModalWidget() is not None)
        # 新手引导按住着（`hold_open`）同弹出层开着一样：再等一轮，不收
        if busy or self._hold_open or self.underMouse():
            self._collapse_timer.start()
            return
        if self._expanded:
            self.set_expanded(False)

    def enterEvent(self, event) -> None:  # noqa: N802
        self._collapse_timer.stop()
        if not self._expanded:
            self._expand_timer.start()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._expand_timer.stop()
        if self._expanded:
            self._collapse_timer.start()
        super().leaveEvent(event)

    def _lay_out_head(self, rail: bool) -> None:
        """顶上那一行按展开 / 图标轨重新摆（logo 的大小跟着换，等比缩，不拉伸）。

        展开：logo 靠左、「明言大脑」紧挨着它；图标轨：只剩 logo 居中（字标藏起来）。
        """
        head = self._head
        for w in (self._logo, self._wordmark):
            head.removeWidget(w)
        for c in range(3):
            head.setColumnStretch(c, 0)
        head.setHorizontalSpacing(T.px(8))
        head.setVerticalSpacing(T.px(8))
        # 这一行的高度**不跟着 logo 走**：深浅两版一个顶到高度（32）、一个顶到宽度（25 高），
        # 行高跟着图走的话，换主题时下面搜索框、每一个导航项都会上下跳 4～5 像素（2026-09-25 复核实测）
        center = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
        if rail:
            head.setContentsMargins(0, 0, 0, 0)
            head.setRowMinimumHeight(0, T.px(RAIL_LOGO_HEIGHT))
            self._logo.fit_into(T.sider_width - 2 * T.px(12), T.px(RAIL_LOGO_HEIGHT))
            head.addWidget(self._logo, 0, 0, 1, 3, center)
        else:
            head.setContentsMargins(T.px(4), 0, 0, 0)
            head.setRowMinimumHeight(0, T.px(LOGO_HEIGHT))
            self._logo.fit_into(T.px(LOGO_MAX_WIDTH), T.px(LOGO_HEIGHT))
            left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            head.addWidget(self._logo, 0, 0, left)
            head.addWidget(self._wordmark, 0, 1, left)
            head.setColumnStretch(2, 1)

    def _apply_mode(self, rail: bool) -> None:
        """把栏里的东西按图标轨 / 展开摆好（顶上那一行、字、分组标题、角标、QSS 的 `rail` 属性）。
        只管样子，不管宽度——宽度由 `set_expanded` 定（动画途中两者各走各的）。"""
        rail = bool(rail)
        self._rail_mode = rail
        # 边距也按现在的字号重算：logo 的上限是照「侧栏宽 − 两边边距」算的，两头都得跟着字号走
        self._col.setContentsMargins(T.px(12), T.px(12), T.px(12), T.px(12))
        self._col.setSpacing(T.px(4))
        self._lay_out_head(rail)
        self._wordmark.setVisible(not rail)
        self._search.set_rail(rail)
        self._account.set_rail(rail)
        for cap in self._section_labels:
            cap.setVisible(not rail)
        for btn in self.buttons.values():
            btn.set_rail(rail)
        self.setProperty("rail", "true" if rail else "false")
        refresh_style(self)

    # ---- 头像与身份 ----

    def refresh_identity(self) -> None:
        """按当前账号配置刷一次头像块。读不了账号模块 / 配置就**按未登录处理**，不拦界面。

        三种状态（原先顶栏那块的口径，doc 21 §2.3）：单机 / 已登录 / 未登录。**单机模式也显示**
        「本机 · 单机模式」——得到的侧栏底部永远有头像块，藏起来会空一块（2026-09-24 改版取舍）。

        读不出来的那一支（2026-09-24 复核）原先也画成「本机 · 单机模式」、按已登录画头像
        ——单机 = 全员管理员 = 单价财务全开，而同一个坏掉的状态下看价门（`can_see_price`）
        与公司库的登录闸都按「没权限 / 拦住」处理，界面上的话与程序的实际行为正好相反。
        现在与设置页「账号与权限」同一口径：身份读不出，按未登录处理，原文进 stderr。
        """
        try:
            from bll.auth.service import current_identity, load_auth_config
            from bll.auth.tokens import membership_label

            conf = load_auth_config()
            if not bool(conf.get("enabled", False)):
                self._account.set_identity("本机", "单机模式", signed_in=True,
                                           tooltip=_standalone_tip())
                return
            who = current_identity(conf)
        except Exception as exc:  # noqa: BLE001 - 头像块画不出来不该拦住整个界面
            import sys

            print(f"[sidebar] 读身份失败: {exc!r}", file=sys.stderr, flush=True)
            # 只说读不出来与后果（铁律 12：不接「到设置页…」「反复出现请联系管理员」）
            self._account.set_identity(
                "身份读不出", "按未登录处理", signed_in=False,
                tooltip="账号模块或账号配置读不出来，单价与金额不可见")
            return
        if who.authenticated:
            detail = membership_label(who.membership)
            if who.server_id:
                detail = f"{detail} · {who.server_id}"
            self._account.set_identity(who.username or who.label, detail, signed_in=True)
            return
        # 没登录：悬停就是为什么没登录（`why_not`，数据），不另补指路的话
        self._account.set_identity("未登录", "单价与金额不可见", signed_in=False,
                                   tooltip=who.why_not or "")

    def refresh_theme(self) -> None:
        """换主题 / 换字号之后：画出来的东西（logo、搜索框、头像）重画一遍。

        logo 深浅两版宽高比不一样（深色版 2.7:1、浅色版 2.1:1），换主题要按新那一版重新定大小，
        不能只重画——只重画就是把新图塞进旧图的格子里。

        **宽度与样子一起重设，不只重摆那一行**（2026-09-25 复核）：换字号时 logo 按新字号放大，
        而侧栏宽度（220 / 72 乘字号）只有 `set_expanded(animate=False)` 才重设——只重摆那一行，
        调到「特大」时 logo 压住「明言大脑」、图标轨上 logo 伸出侧栏被裁掉一截（VI 禁裁切）。
        正在动的动画停掉、按现在的状态当场到位（新宽度经 `width_changed` 交给壳层重摆浮层）。

        **到位之后把悬停计时器按鼠标此刻的位置重新起起来**（`_rearm_hover_timers`）：`set_expanded`
        把两个计时器都停了，换主题 / 换字号偏偏常发生在鼠标刚离开侧栏之后那几百毫秒里（人从栏上
        滑到设置页点了一下）——只停不重起，栏就一直展开着盖在内容上，直到下一次鼠标进出。
        """
        self.set_expanded(self._expanded, animate=False)
        for w in (self._logo, self._search, self._account):
            w.update()
        self._rearm_hover_timers()

    def _rearm_hover_timers(self) -> None:
        """状态与鼠标对不上时，把该等的那一个计时器起起来；对得上就什么都不起。

        展开着而鼠标不在栏上 → 起收起计时器（到点 `_maybe_collapse` 仍会看一眼弹出层与鼠标）；
        图标轨而鼠标在栏上 → 起展开计时器。看的是 `underMouse()`（Qt 随 Enter / Leave 维护的
        WA_UnderMouse），不另记一份「鼠标在不在」。
        """
        under = self.underMouse()
        if self._expanded and not under:
            self._collapse_timer.start()
        elif not self._expanded and under:
            self._expand_timer.start()

    # ---- 两个菜单（自检与 Win7 排查会真 exec 它们） ----

    def _build_nav_menu(self, key: str) -> QMenu:
        from activity.nav_map import label_of

        label = label_of(key) or key
        menu = QMenu(self)
        menu.addAction(f"打开「{label}」", lambda: self._on_clicked(key))
        act = menu.addAction(f"把「{label}」开到单独的窗口", lambda: self.window_requested.emit(key))
        if key == "chat":
            # 明言AI 不单独开窗：灰着，不说为什么（2026-09-28 铁律 12；菜单也不开悬停）
            act.setEnabled(False)
        # 收进这一项的那几页也摆在这里（报价 / 交付归资源、词典归知识库、关于归设置）：
        # 侧栏上没有它们自己的项，原先的入口是退休了的「更多」菜单——不摆的话
        # 它们就只剩 Ctrl+K 与 AI 两条路，点是点不到的
        from activity.ui_actions import PAGE_TITLES

        # 跟这一项同名的不再摆一遍（2026-10-08 常用功能删了之后，知识库就是 dict 页：「打开「知识库」」已经在上面）
        folded = [k for k, owner in FOLDED_OWNER.items()
                  if owner == key and (self._wanted is None or k in self._wanted)
                  and PAGE_TITLES.get(k, k) != label]
        if folded:

            menu.addSeparator()
            for k in folded:
                menu.addAction(f"打开「{PAGE_TITLES.get(k, k)}」",
                               lambda k=k: self.nav_requested.emit(k))
        return menu

    def show_nav_menu(self, key: str = "orders", pos: QPoint | None = None) -> None:
        menu = self._build_nav_menu(key)
        try:
            menu.exec(pos if pos is not None else QCursor.pos())
        finally:
            _dispose_menu(menu)

    def _build_account_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.addAction("账号与权限", lambda: self.account_requested.emit("account"))
        menu.addAction("关于", lambda: self.account_requested.emit("about"))
        # 2026-10-11 自动更新：人自己查一次（结果写底栏）
        menu.addAction("检查更新", lambda: self.account_requested.emit("update"))
        menu.addSeparator()
        menu.addAction("退出", lambda: self.account_requested.emit("exit"))
        return menu

    def show_account_menu(self) -> None:
        menu = self._build_account_menu()
        pos = self._account.mapToGlobal(QPoint(0, 0))
        try:
            menu.exec(QPoint(pos.x(), pos.y() - menu.sizeHint().height()))
        finally:
            _dispose_menu(menu)
