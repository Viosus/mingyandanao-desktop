"""左侧边栏（2026-09-24 明言大脑电脑版改版，照抄得到大脑的侧栏，逐个元素对过得到1）。

得到1 左栏自上而下：
1. 应用标 + 名字 + 收起侧栏的小图标；
2. 一个浅灰圆角搜索框，写着「搜索」，右边两个小键帽「Ctrl」「K」；
3. 导航项（图标 + 名字，选中那一项是白底圆角胶囊），中间夹两行灰色小标题分组；
4. 最底下是「下载App」和头像 + 昵称。
我们照着摆，意思对上（用户定的）：
1. 公司 logo +「明言大脑」+ 收起侧栏；收起后变成 72px 的图标轨（logo 在上、收起键在下）。
   2026-09-25 用户拍板「放回侧栏顶上」：原先这里是一枚画出来的眼睛标，公司 logo 改版后哪儿都不显示；
   现在按主题取那一版 PNG 等比缩进来（`brand_logo.BrandLogo`，VI 禁拉伸、禁改色、禁裁切）；
2. 搜索框就是 Ctrl+K 快速跳转的入口（`quick_switcher.py`）；
3. 首页 / 资源 / 明言AI，「文件与知识」整理 / 核对 / 知识库，「客户与拜访」客户 / 会话记录；
4. 「下载App」的位置换成「设置」（用户：「当然还包括设置和用户的头像和 id」），下面头像 + 名字。

几条口径：
- **只发信号，不碰页面与配置**：点哪一项、要不要收起、头像菜单选了什么，一律交给壳层。
- **阶段状态挂在导航项上**（原先顶部那条「接单 › 格式 › 核对 › 报价 › 交付」阶段条退休了）：
  卡住的那一步在对应项上挂一个角标、悬停说为什么，**只读**——点一下只是去那一页。
- 右键导航项「在单独窗口打开」：双开窗口原先唯一的入口是阶段条「更多」菜单里那一条，
  阶段条退休后搬到这里。
- 头像菜单：账号与权限 / 关于 / 退出。「退出」在最后（原先「更多」菜单的口径）。
- 所有图标 QPainter 画（铁律 5：文字里不许有图形字符）；文字纯中文。
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QCursor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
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
from ui.widgets.line_icons import IconButton, bind_icon, paint_icon, token_color

#: 阶段 → 它挂在哪一项上（报价与交付都在「资源」里）
STAGE_TO_NAV = {"intake": "orders", "format": "format", "check": "check",
                "quote": "orders", "deliver": "orders"}

#: 侧栏宽度（展开时，随字号缩放前的基准）；收起时是 `T.sider_width`
SIDEBAR_WIDTH = 220

#: 展开时 logo 最高多高、最宽多宽（缩放前的基准）。220 宽的侧栏里要同时放下 logo、
#: 「明言大脑」四个字与收起键：深色版（2.7:1）顶到宽度上限、浅色版（2.1:1）顶到高度上限
LOGO_HEIGHT = 32
LOGO_MAX_WIDTH = 68
#: 收成图标轨时 logo 最高多高（宽度就是图标轨里能用的那么宽）
RAIL_LOGO_HEIGHT = 28


def _standalone_tip() -> str:
    """单机模式那块头像的悬停说明（2026-09-24 复核）。

    原先一律写「全功能可用」——而数据盘上配着公司云库（`db.yaml` 的 engine 是 mysql）的单机机器，
    公司库是被登录闸门挡住、连不上的（`db.company_db_login_gate` 只放公司账号过），
    同 2026-09-15 放行前审指出设置页那句「只字不提库」是一回事。现在按库那边的实话说。
    这里**只读配置、不连库**：`load_db_config` 读一份 yaml，登录闸只在本机验凭据，都不走网络
    （侧栏每次刷身份都会走到这儿，不能为了一句悬停去等 RDS）。
    """
    try:
        from bll.store import db as _db

        cfg = _db.load_db_config() or {}
        if str(cfg.get("engine") or "sqlite").lower() == "mysql" and _db.company_db_login_gate(cfg):
            # 不说「本机上的功能照常用」：数据盘配的是公司云库时，库一连不上，资源、核对、知识库
            # 这些读库的页都是空的——那半句正好是 09-15 放行前审删掉的那种好听的假话
            return ("这台电脑没启用公司账号：公司数据库要登录之后才能连，现在连不上。"
                    "到设置页「账号与权限」登录，那里也写着为什么没在用公司账号。")
    except Exception as exc:  # noqa: BLE001 - 一句悬停说明查不清不该拦住界面
        import sys

        print(f"[sidebar] 查库配置失败: {exc!r}", file=sys.stderr, flush=True)
        return "这台电脑没启用公司账号。账号与数据库的现状到设置页「账号与权限」查看。"
    return "这台电脑没启用公司账号，全功能可用（用的是本机的数据库）。要用公司账号，到设置页「账号与权限」登录。"


class SidebarSearch(QPushButton):
    """得到那个搜索框：放大镜 +「搜索」+ 右边「Ctrl」「K」两个小键帽。点了就是 Ctrl+K。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sidebarSearch")
        self.setFixedHeight(T.px(40))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("搜项目、合同号、客户、文件、知识库和页面（Ctrl+K）")
        self.setAccessibleName("搜索")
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
        self._tip = ""

    def set_rail(self, rail: bool) -> None:
        self._rail = bool(rail)
        self.setText("" if rail else self.label)
        self.setProperty("rail", "true" if rail else "false")
        refresh_style(self)
        self._render_badge()

    def set_badge(self, text: str, *, tone: str = "normal", tip: str = "") -> None:
        """挂一个角标（空串 = 摘掉）。`tone=blocked` 是卡住了。悬停说明写进 tooltip。"""
        self._badge_text = text or ""
        self._badge_tone = tone or "normal"
        self._tip = tip or ""
        self._render_badge()

    def _render_badge(self) -> None:
        # 收成图标轨时角标只剩一个红点，**只有卡住才点**——正在做的那一步也点红点就是误报
        show = bool(self._badge_text) and (not self._rail or self._badge_tone == "blocked")
        self._badge.setText("" if self._rail else self._badge_text)
        self._badge.setProperty("tone", self._badge_tone)
        self._badge.setProperty("dot", "true" if self._rail else "false")
        self._badge.setVisible(show)
        refresh_style(self._badge)
        tip = self._tip
        if self._rail:
            tip = f"{self.label}\n{tip}" if tip else self.label
        self.setToolTip(tip)
        self._place_badge()

    def badge_text(self) -> str:
        """角标上的字（没挂 / 被收起时是空串）。"""
        return self._badge_text if not self._badge.isHidden() else ""

    def badge_tone(self) -> str:
        return self._badge_tone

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
        self._name = name or "未登录"
        self._detail = detail or ""
        self._signed_in = bool(signed_in)
        self.setToolTip(tooltip)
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
    collapse_toggled = Signal(bool)

    def __init__(self, pages=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        wanted = set(pages) if pages is not None else None
        self._wanted = wanted
        self._current = ""
        #: 上一次亮着的**工作区**那一项（不是「明言AI」）：过路页挂在它上面（nav_map.owner_of）
        self._work_owner = ""
        self._collapsed = False          # 人点的
        self._auto_folded = False        # 窗口太窄时自动收的
        self.buttons: dict[str, NavButton] = {}
        self._section_labels: list[QLabel] = []

        col = QVBoxLayout(self)
        self._col = col
        col.setContentsMargins(T.px(12), T.px(12), T.px(12), T.px(12))
        col.setSpacing(T.px(4))

        # 顶上那一行：展开时「logo 明言大脑 ……… 收起键」一行摆开；收成图标轨时 72px 里放不下两样
        # （原先那枚 28px 眼睛标 + 28px 收起键就已经挤出了右边距），改成 logo 在上、收起键在下，
        # 换行在 `_lay_out_head` 里做
        self._head = QGridLayout()
        self._head.setHorizontalSpacing(T.px(8))
        self._head.setVerticalSpacing(T.px(8))
        self._logo = BrandLogo()
        self._wordmark = QLabel("明言大脑")
        self._wordmark.setObjectName("sidebarWordmark")
        self._collapse_btn = IconButton("sidebar", "收起侧栏")
        self._collapse_btn.clicked.connect(self._on_collapse_clicked)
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

        self._apply_width()
        self.refresh_identity()
        # 按下的波纹：只接得上「收起侧栏」那一颗——导航项 / 搜索 / 头像块按 objectName 排除
        # （用户点名侧栏不要，名单在 press_feedback.EXCLUDED）
        from ui.widgets import press_feedback

        press_feedback.attach(self)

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
        """阶段状态 → 导航项角标。卡住的那一步最要紧（红），其次是正在做的那一步的角标。"""
        per_nav: dict[str, list] = {}
        for st in states or []:
            nav = STAGE_TO_NAV.get(getattr(st, "key", ""))
            if nav:
                per_nav.setdefault(nav, []).append(st)
        for key, btn in self.buttons.items():
            stages = per_nav.get(key) or []
            tips = [f"阶段：{s.title}——{s.detail}" for s in stages if s.detail]
            tip = "\n".join(tips)
            blocked = next((s for s in stages if s.state == "blocked"), None)
            active = next((s for s in stages if s.state == "active" and s.badge), None)
            if blocked is not None:
                btn.set_badge(blocked.badge or "卡住了", tone="blocked", tip=tip)
            elif active is not None:
                btn.set_badge(active.badge, tone="normal", tip=tip)
            else:
                btn.set_badge("", tip=tip)

    # ---- 收起成图标轨 ----

    def _on_collapse_clicked(self) -> None:
        # 窗口太窄、侧栏是自动收起的：这颗键灰着（见 `_apply_width`）。万一还是被点到了
        # （程序化地点、将来谁把它改回亮着），也绝不写「人手收起」——那一下会被壳层存进
        # ui.yaml，窗口拉宽之后侧栏就一直是图标轨，人不知道是自己哪一下点的
        if self._auto_folded:
            return
        self.set_collapsed(not self._collapsed, emit=True)

    def set_collapsed(self, collapsed: bool, *, emit: bool = False) -> None:
        self._collapsed = bool(collapsed)
        self._apply_width()
        if emit:
            self.collapse_toggled.emit(self._collapsed)

    def is_collapsed(self) -> bool:
        return self._collapsed

    def set_auto_folded(self, folded: bool) -> None:
        if bool(folded) != self._auto_folded:
            self._auto_folded = bool(folded)
            self._apply_width()

    def is_rail(self) -> bool:
        return self._collapsed or self._auto_folded

    def _lay_out_head(self, rail: bool) -> None:
        """顶上那一行按展开 / 图标轨重新摆（logo 的大小跟着换，等比缩，不拉伸）。"""
        head = self._head
        for w in (self._logo, self._wordmark, self._collapse_btn):
            head.removeWidget(w)
        for c in range(4):
            head.setColumnStretch(c, 0)
        head.setHorizontalSpacing(T.px(8))
        head.setVerticalSpacing(T.px(8))
        # 这一行的高度**不跟着 logo 走**：深浅两版一个顶到高度（32）、一个顶到宽度（25 高），
        # 行高跟着图走的话，换主题时下面搜索框、每一个导航项都会上下跳 4～5 像素（2026-09-25 复核实测）
        head.setRowMinimumHeight(1, 0)
        center = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
        if rail:
            head.setContentsMargins(0, 0, 0, 0)
            head.setRowMinimumHeight(0, T.px(RAIL_LOGO_HEIGHT))
            self._logo.fit_into(T.sider_width - 2 * T.px(12), T.px(RAIL_LOGO_HEIGHT))
            head.addWidget(self._logo, 0, 0, 1, 4, center)
            head.addWidget(self._collapse_btn, 1, 0, 1, 4, center)
        else:
            head.setContentsMargins(T.px(4), 0, 0, 0)
            head.setRowMinimumHeight(0, T.px(LOGO_HEIGHT))
            self._logo.fit_into(T.px(LOGO_MAX_WIDTH), T.px(LOGO_HEIGHT))
            left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            head.addWidget(self._logo, 0, 0, left)
            head.addWidget(self._wordmark, 0, 1, left)
            head.setColumnStretch(2, 1)
            head.addWidget(self._collapse_btn, 0, 3, center)

    def _apply_width(self) -> None:
        rail = self.is_rail()
        self.setFixedWidth(T.sider_width if rail else T.px(SIDEBAR_WIDTH))
        # 边距也按现在的字号重算：logo 的上限是照「侧栏宽 − 两边边距」算的，两头都得跟着字号走
        self._col.setContentsMargins(T.px(12), T.px(12), T.px(12), T.px(12))
        self._col.setSpacing(T.px(4))
        self._lay_out_head(rail)
        self._wordmark.setVisible(not rail)
        # 窗口太窄自动收起时（2026-09-24 复核）：「展开侧栏」原先点了没反应（窗口还是窄，
        # 自动收起照样压着），却把「人手收起」写进了 ui.yaml，窗口拉宽之后侧栏也展不开。
        # 取舍：**灰掉并说为什么**，不做「窄窗里临时展开」——临时展开会让侧栏在一个本来就
        # 放不下的窗口里再多占 150 多像素，工作区与 AI 栏的最小宽度就守不住了
        self._collapse_btn.setEnabled(not self._auto_folded)
        if self._auto_folded:
            self._collapse_btn.setToolTip("窗口太窄，侧栏先收成了图标；把窗口拉宽一些就会展开")
        else:
            self._collapse_btn.setToolTip("展开侧栏" if rail else "收起侧栏")
        self._collapse_btn.setAccessibleName(self._collapse_btn.toolTip())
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
            self._account.set_identity(
                "身份读不出", "按未登录处理", signed_in=False,
                tooltip="账号模块或账号配置读不出来，单价与金额不可见。"
                        "到设置页「账号与权限」查看，重新登录一次；反复出现请联系管理员。")
            return
        if who.authenticated:
            detail = membership_label(who.membership)
            if who.server_id:
                detail = f"{detail} · {who.server_id}"
            self._account.set_identity(who.username or who.label, detail, signed_in=True,
                                       tooltip="到设置页「账号与权限」可以查看权限与重新登录")
            return
        self._account.set_identity(
            "未登录", "单价与金额不可见", signed_in=False,
            tooltip=(who.why_not or "到设置页「账号与权限」登录。") + "　变更记录会记成本机用户。")

    def account_text(self) -> str:
        return self._account.text()

    def account_detail(self) -> str:
        return self._account.detail()

    def refresh_theme(self) -> None:
        """换主题 / 换字号之后：画出来的东西（logo、搜索框、头像）重画一遍。

        logo 深浅两版宽高比不一样（深色版 2.7:1、浅色版 2.1:1），换主题要按新那一版重新定大小，
        不能只重画——只重画就是把新图塞进旧图的格子里。

        **走整套 `_apply_width`，不只重摆那一行**（2026-09-25 复核）：换字号时 logo 按新字号放大，
        而侧栏宽度（220 / 72 乘字号）只有 `_apply_width` 才重设——只重摆那一行，调到「特大」时
        logo 压住「明言大脑」、图标轨上 logo 伸出侧栏被裁掉一截（VI 禁裁切）。
        """
        self._apply_width()
        for w in (self._logo, self._search, self._account, self._collapse_btn):
            w.update()

    # ---- 两个菜单（自检与 Win7 排查会真 exec 它们） ----

    def _build_nav_menu(self, key: str) -> QMenu:
        from activity.nav_map import label_of

        label = label_of(key) or key
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        menu.addAction(f"打开「{label}」", lambda: self._on_clicked(key))
        act = menu.addAction(f"把「{label}」开到单独的窗口", lambda: self.window_requested.emit(key))
        if key == "chat":
            act.setEnabled(False)
            # 只说今天真有的入口。2026-09-24 复核时眼睛还在主窗口里、没有双击，所以删过「双击桌面上
            # 的小眼睛」；P7 起眼睛是桌面顶层窗，双击就开明言AI（eye_controller.on_eye_double_clicked），
            # 单击冒出来的泡也改叫「明言AI」（eye_bubbles.BUBBLES），再说「选『对话』」就指向一个没有的泡
            act.setToolTip("明言AI 不单独开窗：在别的页面点内容区顶上的「明言AI」开关，就在右边打开；"
                           "也可以双击桌面上的小眼睛，或者单击它、点「明言AI」那个泡。")
        else:
            act.setToolTip("开成一扇单独的窗口，可以和主窗口并排摆着用；关掉那扇窗它就回到主窗口。")
        # 收进这一项的那几页也摆在这里（报价 / 交付归资源、词典归知识库、关于归设置）：
        # 侧栏上没有它们自己的项，原先的入口是退休了的「更多」菜单——不摆的话
        # 它们就只剩 Ctrl+K 与 AI 两条路，点是点不到的
        folded = [k for k, owner in FOLDED_OWNER.items()
                  if owner == key and (self._wanted is None or k in self._wanted)]
        if folded:
            from activity.ui_actions import PAGE_TITLES

            menu.addSeparator()
            for k in folded:
                menu.addAction(f"打开「{PAGE_TITLES.get(k, k)}」",
                               lambda k=k: self.nav_requested.emit(k))
        return menu

    def show_nav_menu(self, key: str = "orders", pos: QPoint | None = None) -> None:
        menu = self._build_nav_menu(key)
        menu.exec(pos if pos is not None else QCursor.pos())

    def _build_account_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.addAction("账号与权限", lambda: self.account_requested.emit("account"))
        menu.addAction("关于", lambda: self.account_requested.emit("about"))
        menu.addSeparator()
        menu.addAction("退出", lambda: self.account_requested.emit("exit"))
        return menu

    def show_account_menu(self) -> None:
        menu = self._build_account_menu()
        pos = self._account.mapToGlobal(QPoint(0, 0))
        menu.exec(QPoint(pos.x(), pos.y() - menu.sizeHint().height()))
