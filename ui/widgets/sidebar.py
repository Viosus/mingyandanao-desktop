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
   宽度用 `QVariantAnimation` 走（`animation_ms`）。三个时长在 ui.yaml `sidebar:`，
   壳层读一次经 `set_timing` 交进来；`set_collapsed` 留作状态 API（`--shots` 与测试用，不走动画）；
2. 搜索框就是 Ctrl+K 快速跳转的入口（`quick_switcher.py`）；
3. 首页 / 资源 / 明言AI，「文件与知识」整理 / 核对 / 知识库，「客户与拜访」客户 / 会话记录；
4. 「下载App」的位置换成「设置」（用户：「当然还包括设置和用户的头像和 id」），下面头像 + 名字。

**两态同一套几何、字淡入淡出、logo 平滑过渡（2026-10-12 人性化改动第 3 条）**。用户原话（2026-10-11）：
「侧栏展开动画生硬（字跳出来、图标上下错位）」。离屏逐像素量过的病根：头行图标轨 28 高、展开 32 高（+4）；
两个分组标题图标轨时 `setVisible(False)` 被布局跳过（下面的项 +24 / +44）；图标轨态的控件随宽度拉宽、居中的图标从
x=29 滑到 101 再在动画到头那一刻跳回 26；字 `setText` / `setVisible` 瞬切。现在：
- **图标轨与展开用同一套几何**：列边距 12 不变，图标轨内宽 `R = 72 − 24 = 48`、展开内宽 `E = 220 − 24 = 196`
  （`rail_inner()` / `full_inner()`）。导航图标 28px 固定在键内 x=10（两态都是，居中在 48 的图标轨内宽里）、名字从 48 起；搜索图标 24px 固定 x=12、
  「搜索」从 44 起、Ctrl / K 键帽右锚到**最终宽** `E − 10`；头像 40px 固定 x=4（2026-10-12 第 2 条图标放大 1.5 倍：原先 18 / 15 / 43、16 / 16 / 40、32 / 8）；头行**两态都 32 高**；分组标题换成
  `_SectionCaption`（从不 hide、固定高）：展开画 14px 的标题，图标轨画一条 24px 宽的短分隔线。于是每一项的 y 两态
  逐像素相同；展开态的位置一律按最终宽 `E` 算而不是 `self.width()`，动画中只是被长大的边裁着，不滑。
- **logo**（用户拍板「展开放大到 68、随动画平滑过渡」）：左上角 x=12 固定，`fit_into(lerp(48, 68, p), 32)` 每帧按进度重算
  （等比不拉伸），行高恒 32、竖向居中；词标「明言大脑」在 logo 右边 8px 处淡入。logo 与词标**直接挂在侧栏上**、手工摆位
  （`_sync_progress`），列布局里那一行只是一个 32 高的空位（`_head`）——这样它们的 `geometry()` 仍是侧栏坐标。
- **淡入淡出模型**：`p = (w − 72) / (220 − 72)`，`reveal = clamp((p − REVEAL_FROM) / (1 − REVEAL_FROM))`，`REVEAL_FROM = 0.78`
  （手感值）——OutCubic 下等于展开最后约 60% 的时间淡入、收起最前约 40% 的时间淡出；只是一个宽度的函数，半路反向也连续。
  字另加 `REVEAL_SLIDE`（6px）的小位移。`_set_reveal` 分发到每个画字的控件的 `set_reveal`。
  `set_expanded` **两个方向都在开头** `_apply_mode(rail=not expanded)`（图标不再动，没理由推迟），`_on_anim_value` 同时设宽度
  与 reveal，到头 reveal 置 1 / 0、收起到头才把词标 hide；`animate=False` 当场到位。
- **NavButton 改自绘**（仍是 QPushButton：QSS 画底 / 悬停 / 选中）：**永不 `setText`**（C++ 的字恒空，QSS 只画底），
  `text()` 覆盖成 `"" if rail else label`（`AccountButton.text()` 早就是这个写法）；`paintEvent` 先 `super()` 画 QSS 底，
  再画固定 x 的图标，再按 `reveal` 的透明度画省略后的名字（用 `self.font()`，QSS `:checked` 的 600 字重照流进来）。
  侧栏上的键不接按下的下沉与波纹（`press_feedback.EXCLUDED`，用户点名）。
- 不用 `QGraphicsOpacityEffect`：在 `WA_OpaquePaintEvent` 的父件里每帧走 pixmap，Win7 Basic 有花屏记录。

几条口径：
- **只发信号，不碰页面与配置**：点哪一项、头像菜单选了什么，一律交给壳层；宽度变了发 `width_changed`，
  壳层照着重新摆浮层。
- **阶段状态挂在导航项上**（原先顶部那条「接单 › 格式 › 核对 › 报价 › 交付」阶段条退休了）：
  卡住的那一步在对应项上挂一个角标，**只读**——点一下只是去那一页。**角标不配悬停说明**
  （2026-09-28 铁律 12，取代了原先「悬停说为什么」）：导航项的悬停只在收成图标轨时说它的名字
  （字藏起来了），展开时字就在键上、不另配悬停。
- 右键导航项「在单独窗口打开」：双开窗口原先唯一的入口是阶段条「更多」菜单里那一条，
  阶段条退休后搬到这里。
- 头像菜单：账号与权限 / 更换头像… / （换过才有）恢复默认头像 / 关于 / 检查更新 / 后台运行 / 退出。「退出」在最后（原先「更多」菜单的口径）；
  「后台运行」（2026-11-23）收起主窗口、只留眼睛在桌面上。
  头像块的名字是实际姓名、不是登录账号，头像能自己换（2026-10-21，见 `AccountButton` 与 `bll/avatar.py`）。
- 所有图标 QPainter 画（铁律 5：文字里不许有图形字符）；文字纯中文。分组标题图标轨上那条短线、
  词标与标题的字都是画出来的界面元素，文案里一个图形字符都没有。
- **悬停只许名字与数据**（2026-09-28 铁律 12）：搜索框悬停就是「搜索」；两个右键菜单不开悬停、
  菜单项不带说明（「把『明言AI』开到单独的窗口」灰着不说为什么）；头像块的悬停是身份那一格的
  **数据**（为什么没登录的原因、单机模式用的是哪个库），不接「到设置页…」「联系管理员」这类下一步。
- **新手引导能把栏按住在展开态**（`hold_open`，2026-10-11）：引导的气泡指着侧栏项时栏不能收，
  `_maybe_collapse` 把它当弹出层开着那样看待；松开之后鼠标不在栏上就当场收回图标轨。
- **「设置」上方的外部入口**（`NAV_LINKS`，2026-10-15「ERP」）：长得与导航项一样（同一个 `NavButton`），
  但**不是一页**——不可勾选、不亮、没有右键菜单、点了发 `link_requested`。它们放在 `self.links`、**不进
  `self.buttons`**（那一份是页面 key，右键菜单、`set_current`、各条用例都按它当页面走）；缺省藏着，
  壳层 `set_link_visible` 开。露面 / 藏起都会改侧栏的全高，所以要重量一次紧凑档（`_remeasure_compact`）。
"""

from __future__ import annotations

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QCursor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from activity.nav_map import (
    FOLDED_OWNER,
    NAV_ADMIN,
    NAV_CAPPED,
    NAV_BOTTOM,
    NAV_LINKS,
    NAV_SECTIONS,
    NOT_A_TRANSIENT_OWNER,
    STAGE_TO_NAV,
    owner_of,
)
from bll.widgets.theme import T
from ui.styles.loader import refresh_style
from ui.widgets.brand_logo import BrandLogo
from ui.widgets.line_icons import paint_icon, token_color
from ui.widgets.tips import data_tip, name_tip

#: 阶段 → 它挂在哪一项上（`STAGE_TO_NAV`）2026-10-26 挪进 `activity/nav_map.py`（网页版服务端同一份），上面照旧同名引用。
#: 挂阶段角标的那几项（`set_states` 只重置它们；「待办」那一项的角标是待办数）
_STAGE_NAVS = frozenset(STAGE_TO_NAV.values())

#: 侧栏宽度（展开时，随字号缩放前的基准）；图标轨是 `T.sider_width`
SIDEBAR_WIDTH = 220
#: 列的左右边距（缩放前）：两态同一个数，图标轨内宽 48、展开内宽 196 都是从它算出来的
COL_PAD = 12

#: 鼠标挪进 / 挪开之后等多久再展开 / 收起，展开收起的动画多长（毫秒）。
#: ui.yaml `sidebar:` 那一段与 `activity/main_window.SIDEBAR_DEFAULT` 都是这一份
#: （壳层从这里取，模板与代码缺省逐格相等，测试钉着）。扫过去的那一下不该把栏弹出来，
#: 所以展开要等一小会；收起等得更久一些，从栏上滑到菜单、再滑回来的路上别把栏抽走。
TIMING_DEFAULT = {"expand_delay_ms": 120, "collapse_delay_ms": 350, "animation_ms": 160}

#: 头行高、logo 的两个宽上限（缩放前）：图标轨 48 宽、展开 68 宽，随动画按进度在两者之间过渡；
#: 行高恒 32（深浅两版 logo 一个顶到高度、一个顶到宽度，行高不跟着图走，换主题下面的项才不上下跳）
LOGO_HEIGHT = 32
LOGO_MAX_WIDTH = 68
RAIL_LOGO_WIDTH = 48

#: 字从宽度进度的哪一刻起淡入（收起时反过来）；`REVEAL_SLIDE` 是淡入时顺带的那一点位移（缩放前）
REVEAL_FROM = 0.78
REVEAL_SLIDE = 6

#: 两态同一套几何（缩放前）：导航图标 28px 在键内 x=10（(48 − 28) / 2，居中在图标轨内宽里）、名字从 48 起；搜索图标 24px 在 x=12、「搜索」从 44 起；
#: 头像 40px 在 x=4；分组标题图标轨上那条短线 24px 宽。2026-10-12 第 2 条（图标 ≥ 1.5 倍）由 18 / 15 / 43、16 / 16 / 40、32 / 8 放大，键高 40 改成 48、搜索框 40 改成 44
NAV_ICON = 28
NAV_ICON_X = 10
#: 导航项的高（缩放前）；窗口高度放不下全部导航项时矮一档（`Sidebar._sync_compact`，2026-10-12）
NAV_H = 48
NAV_H_COMPACT = 40
NAV_TEXT_X = 48
SEARCH_ICON = 24
SEARCH_ICON_X = 12
SEARCH_TEXT_X = 44
AVATAR = 40
AVATAR_X = 4
CAPTION_LINE_W = 24


def rail_inner() -> int:
    """图标轨里能用的宽（去掉两边边距）。"""
    return T.sider_width - 2 * T.px(COL_PAD)


def full_inner() -> int:
    """展开到位之后能用的宽（去掉两边边距）：展开态的位置一律按它算，不按此刻的 `width()`。"""
    return T.px(SIDEBAR_WIDTH) - 2 * T.px(COL_PAD)


def _clamp01(v: float) -> float:
    return 0.0 if v < 0.0 else (1.0 if v > 1.0 else float(v))


def progress_of(width: int) -> float:
    """宽度走到哪了：0 = 图标轨，1 = 展开到位。"""
    span = float(T.px(SIDEBAR_WIDTH) - T.sider_width)
    if span <= 0:
        return 1.0
    return _clamp01((float(width) - T.sider_width) / span)


def reveal_of(progress: float) -> float:
    """字该有多实：进度到 `REVEAL_FROM` 之前是 0，到 1 时是 1。"""
    if REVEAL_FROM >= 1.0:
        return 1.0 if progress >= 1.0 else 0.0
    return _clamp01((float(progress) - REVEAL_FROM) / (1.0 - REVEAL_FROM))


def _slide(reveal: float) -> float:
    """字淡入时从左边那一点滑过来：`final_x − (1 − reveal)·6`。"""
    return (1.0 - reveal) * T.px(REVEAL_SLIDE)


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


class _Reveal:
    """画字的那几个控件共用的一格：字此刻多实（0 = 看不见，1 = 全实），变了才重画。"""

    _reveal = 0.0

    def set_reveal(self, value: float) -> None:
        value = _clamp01(value)
        if abs(value - self._reveal) < 1e-4:
            return
        self._reveal = value
        self._reveal_changed()
        self.update()

    def _reveal_changed(self) -> None:
        """子类要跟着 reveal 做别的事（角标显隐）就覆盖它。"""


class _Wordmark(_Reveal, QWidget):
    """「明言大脑」四个字：画出来的（原先是 QLabel#sidebarWordmark），按 `reveal` 淡入淡出、顺带那一点位移。
    objectName 不变（壳层按它装拖窗的事件过滤器）；`text()` 留给读屏与用例。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sidebarWordmark")
        self._text = "明言大脑"
        self.setAccessibleName(self._text)

    def text(self) -> str:
        return self._text

    def _font(self) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(max(9, T.px(18)))
        font.setWeight(QFont.Weight.DemiBold)
        return font

    def sizeHint(self) -> QSize:  # noqa: N802
        from PySide6.QtGui import QFontMetrics

        fm = QFontMetrics(self._font())
        return QSize(fm.horizontalAdvance(self._text) + T.px(4), T.px(LOGO_HEIGHT))

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        if self._reveal <= 0.0:
            return
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setOpacity(self._reveal)
            painter.setFont(self._font())
            painter.setPen(token_color("text.primary"))
            x = -_slide(self._reveal)
            painter.drawText(QRectF(x, 0, self.width() - x, self.height()),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self._text)
        finally:
            painter.end()


class _SectionCaption(_Reveal, QWidget):
    """分组小标题（「文件与知识」「客户与拜访」）：展开画 14px 的灰字，图标轨画一条 24px 宽、1px 的短分隔线。
    **从不 hide、高度固定**——原先是 QLabel、图标轨时 `setVisible(False)`，布局跳过它，下面的项就上下错位。"""

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("navSection")
        self._title = str(title or "")
        self._rail = False
        self.setAccessibleName(self._title)
        self.refresh_metrics()

    def text(self) -> str:
        return self._title

    def set_rail(self, rail: bool) -> None:
        self._rail = bool(rail)
        self.update()

    def _font(self) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(max(9, T.px(14)))
        return font

    def refresh_metrics(self) -> None:
        """固定高：16px 与这个字号的行高取大的那一个（换字号之后再调一次）。"""
        from PySide6.QtGui import QFontMetrics

        h = max(T.px(16), QFontMetrics(self._font()).height())
        if self.height() != h or self.minimumHeight() != h or self.maximumHeight() != h:
            self.setFixedHeight(h)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(rail_inner(), self.height())

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            reveal = self._reveal
            if reveal > 0.0:
                painter.setOpacity(reveal)
                painter.setFont(self._font())
                painter.setPen(token_color("text.faint"))
                x = T.px(8) - _slide(reveal)
                painter.drawText(QRectF(x, 0, full_inner() - x, self.height()),
                                 int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self._title)
            if reveal < 1.0:
                painter.setOpacity(1.0 - reveal)
                painter.setPen(QPen(token_color("border.main"), 1.0))
                line_w = float(T.px(CAPTION_LINE_W))
                x0 = (rail_inner() - line_w) / 2.0
                y = self.height() / 2.0 + 0.5
                painter.drawLine(QRectF(x0, y, line_w, 0).topLeft(), QRectF(x0, y, line_w, 0).topRight())
        finally:
            painter.end()


class SidebarSearch(_Reveal, QPushButton):
    """得到那个搜索框：放大镜 +「搜索」+ 右边「Ctrl」「K」两个小键帽。点了就是 Ctrl+K。
    图标固定在 x=12（两态都是）；字与键帽按 `reveal` 淡入，键帽右锚到最终宽。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sidebarSearch")
        self.setFixedHeight(T.px(44))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # 悬停与读屏名就是名字（铁律 12）：原先那句「搜项目、合同号…（Ctrl+K）」是用法说明
        name_tip(self, "搜索")
        self._rail = False

    def set_rail(self, rail: bool) -> None:
        self._rail = bool(rail)
        self.update()

    def icon_rect(self) -> QRect:
        """放大镜画在哪（键内坐标）：两态同一个位置。"""
        s = T.px(SEARCH_ICON)
        return QRect(T.px(SEARCH_ICON_X), (self.height() - s) // 2, s, s)

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            radius = float(T.px(8))
            painter.setPen(QPen(token_color("border.search"), 1.0))
            painter.setBrush(token_color("bg.navHover" if self.underMouse() else "bg.search"))
            painter.drawRoundedRect(r, radius, radius)
            paint_icon(painter, QRectF(self.icon_rect()), "search", token_color("text.hint"))
            reveal = self._reveal
            if reveal <= 0.0:
                return
            painter.setOpacity(reveal)
            e = float(full_inner())
            tx = T.px(SEARCH_TEXT_X) - _slide(reveal)
            painter.setPen(token_color("text.faint"))
            painter.drawText(QRectF(tx, 0, e - tx, self.height()),
                             int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                             "搜索")
            # 两个小键帽，右锚到最终宽（动画途中被长大的边裁着，不滑）
            font = QFont(painter.font())
            font.setPixelSize(max(9, T.px(13)))
            painter.setFont(font)
            right = e - T.px(10)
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


class NavButton(_Reveal, QPushButton):
    """导航项：图标 + 名字；选中是白底胶囊（QSS `#navItem:checked`）。收起成图标轨时只剩图标。

    自绘（2026-10-12）：QSS 只画底（C++ 的字恒空，永不 `setText`），图标固定在 x=10，名字按 `reveal` 淡入淡出。
    """

    def __init__(self, key: str, label: str, icon: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.key = key
        self.label = label
        self._icon = icon
        self.setObjectName("navItem")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(T.px(NAV_H))
        self.setAccessibleName(label)
        self._badge = QLabel("", self)
        self._badge.setObjectName("navBadge")
        self._badge.hide()
        self._badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._rail = False
        self._badge_text = ""
        self._badge_tone = "normal"

    def text(self) -> str:  # noqa: D401 - 读屏与用例按它取：图标轨上字藏着
        return "" if self._rail else self.label

    def set_rail(self, rail: bool) -> None:
        self._rail = bool(rail)
        self.setProperty("rail", "true" if rail else "false")
        refresh_style(self)
        self._render_badge()
        self.update()

    def set_compact(self, compact: bool) -> None:
        """矮一档（窗口高度放不下全部导航项时，2026-10-12 加了「待办」之后 1366×768 上差 20px）：48 → 40。"""
        self.setProperty("compact", "true" if compact else "false")
        self.setMinimumHeight(T.px(NAV_H_COMPACT if compact else NAV_H))
        refresh_style(self)

    def set_badge(self, text: str, *, tone: str = "normal") -> None:
        """挂一个角标（空串 = 摘掉）。`tone=blocked` 是卡住了。**不配悬停说明**（铁律 12）。"""
        self._badge_text = text or ""
        self._badge_tone = tone or "normal"
        self._render_badge()

    def _badge_wanted(self) -> bool:
        # 收成图标轨时角标只剩一个点，**只有卡住（红）与待办到点了（主色，2026-10-12）才点**——
        # 正在做的那一步也点红点就是误报
        return bool(self._badge_text) and (not self._rail or self._badge_tone in ("blocked", "due"))

    def _render_badge(self) -> None:
        self._badge.setText("" if self._rail else self._badge_text)
        self._badge.setProperty("tone", self._badge_tone)
        self._badge.setProperty("dot", "true" if self._rail else "false")
        self._sync_badge_visible()
        refresh_style(self._badge)
        # 悬停只在图标轨上说名字（字藏起来了）；展开时字就在键上，不另配悬停（铁律 12）
        self.setToolTip(self.label if self._rail else "")
        self._place_badge()

    def _sync_badge_visible(self) -> None:
        """展开态的角标（带字的那种）跟着字一起露面：字还全透明时它也不摆（没法给 QLabel 调透明度）。"""
        show = self._badge_wanted() and (self._rail or self._reveal > 0.0)
        if show != (not self._badge.isHidden()):
            self._badge.setVisible(show)
            if show:
                self._place_badge()

    def _reveal_changed(self) -> None:
        self._sync_badge_visible()

    def badge_text(self) -> str:
        """角标上的字（没挂 / 被收起时是空串）。"""
        return self._badge_text if not self._badge.isHidden() else ""

    def icon_rect(self) -> QRect:
        """图标画在哪（键内坐标）：两态同一个位置。"""
        s = T.px(NAV_ICON)
        return QRect(T.px(NAV_ICON_X), (self.height() - s) // 2, s, s)

    def _place_badge(self) -> None:
        if self._badge.isHidden():
            return
        self._badge.adjustSize()
        if self._rail:
            side = T.px(8)
            self._badge.setFixedSize(side, side)
            self._badge.move(rail_inner() - side - T.px(10), T.px(8))
        else:
            self._badge.setMinimumSize(0, 0)
            self._badge.setMaximumSize(16777215, 16777215)
            self._badge.adjustSize()
            # 按最终宽摆（动画途中被长大的边裁着，不滑）
            self._badge.move(full_inner() - self._badge.width() - T.px(8),
                             (self.height() - self._badge.height()) // 2)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._place_badge()

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)           # QSS 的底 / 悬停 / 选中（字是空的，它只画底）
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            # 选中那一项图标与名字用主色（2026-10-12 第 7 条「侧栏选中项字用主色」；颜色画时现取，
            # 配对 accent.primary / bg.navActive 在 test_theme_tokens 的 CONTRAST_PAIRS 里）
            ink = token_color("accent.primary" if self.isChecked() else "text.primary")
            paint_icon(painter, QRectF(self.icon_rect()), self._icon, ink)
            reveal = self._reveal
            if reveal <= 0.0:
                return
            painter.setOpacity(reveal)
            painter.setFont(self.font())
            painter.setPen(ink)
            x = T.px(NAV_TEXT_X) - _slide(reveal)
            room = full_inner() - x - T.px(8)
            if not self._badge.isHidden():
                room -= self._badge.width() + T.px(6)
            room = max(1.0, float(room))
            fm = painter.fontMetrics()
            shown = fm.elidedText(self.label, Qt.TextElideMode.ElideRight, int(room))
            painter.drawText(QRectF(x, 0, room, self.height()),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), shown)
        finally:
            painter.end()


class AccountButton(_Reveal, QPushButton):
    """最底下那块：圆头像 + 名字 + 一行小字（身份与公司）。点了弹头像菜单。
    头像固定在 x=4（两态都是）；名字与小字按 `reveal` 淡入。

    圆头像缺省画名字的第一个字；人在头像菜单里换过头像（2026-10-21，`bll/avatar.py`）就画那张图，裁成圆的。
    名字是账号服务记下的中文姓名（`service.shown_name`），不是登录账号。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("accountButton")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(T.px(48))
        self._name = "未登录"
        self._detail = ""
        self._signed_in = False
        self._rail = False
        #: 换过的头像（解好的图）；没换过 / 解不开是 None，画名字的第一个字
        self._avatar: QPixmap | None = None

    def set_identity(self, name: str, detail: str, *, signed_in: bool, tooltip: str = "",
                     avatar: bytes = b"") -> None:
        """`tooltip` 只许是身份那一格的**数据**（没登录的原因、单机用的是哪个库、登录账号），不许是说明（铁律 12）。
        `avatar` 是换过的头像的 PNG 字节（`bll.avatar.load`），空字节 = 没换过；没登录时不画。"""
        self._name = name or "未登录"
        self._detail = detail or ""
        self._signed_in = bool(signed_in)
        self._avatar = None
        if avatar and self._signed_in:
            pix = QPixmap()
            if pix.loadFromData(bytes(avatar)) and not pix.isNull():
                self._avatar = pix
        data_tip(self, tooltip)
        self.setAccessibleName(f"{self._name} {self._detail}".strip())
        self.update()

    def has_avatar(self) -> bool:
        """现在画的是不是换过的头像（头像菜单按它决定摆不摆「恢复默认头像」）。"""
        return self._avatar is not None

    def text(self) -> str:  # noqa: D401 - 测试与读屏按名字取
        return self._name

    def detail(self) -> str:
        return self._detail

    def set_rail(self, rail: bool) -> None:
        self._rail = bool(rail)
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(T.px(180), T.px(48))

    def avatar_rect(self) -> QRect:
        """头像画在哪（键内坐标）：两态同一个位置。"""
        d = T.px(AVATAR)
        return QRect(T.px(AVATAR_X), (self.height() - d) // 2, d, d)

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            if self.underMouse():
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(token_color("bg.navHover"))
                painter.drawRoundedRect(r, T.px(8), T.px(8))
            avatar = QRectF(self.avatar_rect())
            d = avatar.width()
            painter.setPen(Qt.PenStyle.NoPen)
            if self._signed_in and self._avatar is not None:
                # 换过的头像：裁成圆的画（图本身已是正方形，`bll.avatar` 存的时候裁好了）
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                clip = QPainterPath()
                clip.addEllipse(avatar)
                painter.setClipPath(clip)
                painter.drawPixmap(avatar, self._avatar, QRectF(self._avatar.rect()))
                painter.restore()
            elif self._signed_in:
                painter.setBrush(token_color("accent.soft"))
                painter.drawEllipse(avatar)
                painter.setPen(token_color("accent.primary"))
                font = QFont(painter.font())
                font.setPixelSize(max(10, T.px(17)))
                font.setBold(True)
                painter.setFont(font)
                painter.drawText(avatar, int(Qt.AlignmentFlag.AlignCenter), self._name[:1])
            else:
                painter.setBrush(token_color("bg.chip"))
                painter.drawEllipse(avatar)
                s = d * 0.56
                paint_icon(painter, QRectF(avatar.center().x() - s / 2, avatar.center().y() - s / 2,
                                           s, s), "user", token_color("text.faint"))
            reveal = self._reveal
            if reveal <= 0.0:
                return
            painter.setOpacity(reveal)
            tx = avatar.right() + T.px(10) - _slide(reveal)
            tw = full_inner() - (avatar.right() + T.px(10)) - T.px(6)
            font = QFont(self.font())
            font.setPixelSize(max(10, T.px(15)))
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
                small.setPixelSize(max(9, T.px(13)))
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
    #: 点了外部入口（`NAV_LINKS`，2026-10-15「ERP」）：交给壳层去开另一个程序
    link_requested = Signal(str)
    search_requested = Signal()
    #: 头像菜单：account / avatar / avatar_reset / about / update / exit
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
        #: 逻辑状态：要不要展开（鼠标在栏上 / `set_collapsed(False)`）
        self._expanded = False
        #: 画面状态：字、角标此刻是按图标轨摆的还是按展开摆的（动画途中两者会不一样）
        self._rail_mode = None
        #: 字此刻多实（0～1，由宽度算出来，`_set_reveal` 分发给每个画字的控件）
        self._reveal = 0.0
        #: 新手引导正指着侧栏项（`hold_open`，2026-10-11）：按住在展开态，鼠标走开也不收
        self._hold_open = False
        #: 正在给动画换起止值（那两句各发一次 valueChanged，不是帧，`_on_anim_value` 不理）
        self._arming = False
        self.buttons: dict[str, NavButton] = {}
        #: 外部入口（不是页面，见文件头）：key → 按钮，缺省藏着
        self.links: dict[str, NavButton] = {}
        self._section_labels: list[_SectionCaption] = []
        #: 分组小标题 → 它底下那几项的 key（2026-11-02 按岗位藏项：整组都藏了，小标题跟着藏）
        self._section_keys: list[tuple] = []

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
        col.setContentsMargins(T.px(COL_PAD), T.px(COL_PAD), T.px(COL_PAD), T.px(COL_PAD))
        col.setSpacing(T.px(4))

        # 顶上那一行：列布局里只坐一个 32 高的空位；logo 与「明言大脑」直接挂在侧栏上、`_sync_progress` 手工摆
        # （两态行高一样、logo 左上角钉在 x=12，字在它右边淡入——它们的 geometry() 因此仍是侧栏坐标）。
        # 空位对鼠标透明：按在它上面等于按在侧栏上（壳层按侧栏判「搜索框以上那一截」拖窗）
        self._head = QWidget()
        self._head.setObjectName("sidebarHead")
        self._head.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._head.setFixedHeight(T.px(LOGO_HEIGHT))
        col.addWidget(self._head)
        self._logo = BrandLogo(self)
        self._wordmark = _Wordmark(self)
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
                cap = _SectionCaption(title)
                self._section_labels.append(cap)
                self._section_keys.append((cap, tuple(k for k, _l, _i in built)))
                col.addWidget(cap)
            for k, label, icon in built:
                col.addWidget(self._make_button(k, label, icon))

        col.addStretch(1)
        for k, label, icon in NAV_LINKS:
            col.addWidget(self._make_link(k, label, icon))
        # 只给本厂管理员摆的页（2026-11-01「权限管理」）：是页面项（进 `self.buttons`、亮、有右键），缺省藏着，
        # 壳层 `set_item_visible` 按身份开
        for k, label, icon in NAV_CAPPED + NAV_ADMIN:
            if wanted is None or k in wanted:
                btn = self._make_button(k, label, icon)
                btn.hide()
                col.addWidget(btn)
        for k, label, icon in NAV_BOTTOM:
            if wanted is None or k in wanted:
                col.addWidget(self._make_button(k, label, icon))
        self._account = AccountButton()
        self._account.clicked.connect(self.show_account_menu)
        col.addWidget(self._account)

        # 缺省是图标轨（不走动画）；导航项 / 搜索 / 头像块按 objectName 排除在按下波纹之外
        # （用户点名侧栏不要，名单在 press_feedback.EXCLUDED），所以这里没有 press_feedback.attach
        self.set_expanded(False, animate=False)
        self._logo.raise_()
        self._wordmark.raise_()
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

    def _make_link(self, key: str, label: str, icon: str) -> NavButton:
        """外部入口：同一个 NavButton，但不可勾选、没有右键菜单，点了发 `link_requested`；缺省藏着。"""
        btn = NavButton(key, label, icon)
        btn.setCheckable(False)
        btn.clicked.connect(lambda _=False, k=key: self.link_requested.emit(k))
        btn.hide()
        self.links[key] = btn
        return btn

    def set_link_visible(self, key: str, visible: bool) -> None:
        """摆不摆某个外部入口（壳层按本厂资料定）。全高变了，紧凑档重量一次。"""
        btn = self.links.get(key)
        if btn is None or btn.isHidden() == (not visible):
            return
        btn.setVisible(bool(visible))
        self._remeasure_compact()

    def set_item_visible(self, key: str, visible: bool) -> None:
        """摆不摆某个页面项（壳层按身份定：只给管理员的那几项 `NAV_ADMIN`，以及 2026-11-02 起岗位用不了的任何一项，
        `bll/auth/features`——用不了的功能界面上根本不摆）。整组都藏了，那组的小标题跟着藏。全高变了，紧凑档重量一次。"""
        btn = self.buttons.get(key)
        if btn is None or btn.isHidden() == (not visible):
            return
        btn.setVisible(bool(visible))
        self._sync_captions()
        self._remeasure_compact()

    def _sync_captions(self) -> None:
        """分组小标题：底下的项一个都没摆就藏（「文件与知识」四项全藏了，留着一行标题就是指着空处）。"""
        for cap, keys in self._section_keys:
            cap.setVisible(any(not self.buttons[k].isHidden() for k in keys if k in self.buttons))

    def _items(self) -> list:
        """栏上全部的导航项：页面那几项 + 外部入口（换样子、字的淡入淡出、紧凑档都要两样一起走）。"""
        return [*self.buttons.values(), *self.links.values()]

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
            if key not in _STAGE_NAVS:
                continue                 # 不挂阶段的项（「待办」挂的是待办数，`set_todo_count`）这里不碰
            stages = per_nav.get(key) or []
            blocked = next((s for s in stages if s.state == "blocked"), None)
            active = next((s for s in stages if s.state == "active" and s.badge), None)
            if blocked is not None:
                btn.set_badge(blocked.badge or "卡住了", tone="blocked")
            elif active is not None:
                btn.set_badge(active.badge, tone="normal")
            else:
                btn.set_badge("")

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._sync_compact()

    def _sync_compact(self) -> None:
        """窗口矮得放不下全部导航项时，导航项矮一档（48 → 40）；放得下了再回来。2026-10-12 加「待办」之后侧栏要
        约 750px，1366×768 的屏去掉任务栏只剩 728，头像块会被挤出去。全高照不紧凑时量的那一份比（紧凑时不重量，不来回跳）。"""
        if not getattr(self, "_compact", False):
            self._full_h = self.minimumSizeHint().height()
        want = self.height() < getattr(self, "_full_h", 0)
        if want != getattr(self, "_compact", False):
            self._compact = want
            for btn in self._items():
                btn.set_compact(want)

    def _remeasure_compact(self) -> None:
        """栏上的项变了（外部入口露面 / 藏起）：先回到不紧凑量一次全高，再按现在的高度定档。
        紧凑时 `_sync_compact` 不重量（免得来回跳），不回一下的话全高还是加项之前那一份。"""
        if getattr(self, "_compact", False):
            self._compact = False
            for btn in self._items():
                btn.set_compact(False)
        self._sync_compact()

    def set_todo_count(self, n: int) -> None:
        """「待办」挂到点了、没做完的条数（2026-10-12）；0 = 摘掉。图标轨上是一个主色的点。"""
        btn = self.buttons.get("todos")
        if btn is not None:
            btn.set_badge(str(int(n)) if int(n or 0) > 0 else "", tone="due")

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

        两个方向都**先** `_apply_mode(rail=not expanded)`（图标两态同位，没理由推迟），再把宽度动过去：
        每一帧 `_set_width` 顺手按宽度算 reveal（字淡入淡出、logo 按进度缩放），到头 `_finish_mode`
        把 reveal 钉成 1 / 0、收起到头才把词标 hide。`animate=False` 当场到位（换字号、截图、测试）。
        正在动的动画先停掉，从此刻的宽度接着走（reveal 只是宽度的函数，半路反向也连续）。
        """
        self._expanded = bool(expanded)
        self._expand_timer.stop()
        self._collapse_timer.stop()
        self._anim.stop()
        target = T.px(SIDEBAR_WIDTH) if self._expanded else T.sider_width
        self._apply_mode(rail=not self._expanded)
        if not animate or self._animation_ms <= 0 or self.width() == target:
            self._set_width(target)
            self._finish_mode()
            return
        # 换起止值那两句会各发一次 valueChanged（按停着的那份 currentTime 算出来的值——上一次动画停在末尾时
        # 就是新的终点）：那不是一帧，`_on_anim_value` 这期间不理，不然收起一开始就按 72 把字与词标收掉
        self._arming = True
        try:
            self._anim.setStartValue(int(self.width()))
            self._anim.setEndValue(int(target))
        finally:
            self._arming = False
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
        self._sync_progress(width)
        self.width_changed.emit(width)

    def _sync_progress(self, width: int) -> None:
        """按此刻的宽度摆顶上那一行、算字该多实：logo 在 48～68 之间等比缩放、钉在 x=12，词标在它右边；
        字的 reveal 分发下去。"""
        p = progress_of(width)
        pad = T.px(COL_PAD)
        row_h = T.px(LOGO_HEIGHT)
        lo, hi = T.px(RAIL_LOGO_WIDTH), T.px(LOGO_MAX_WIDTH)
        self._logo.fit_into(int(round(lo + (hi - lo) * p)), row_h)
        self._logo.move(pad, pad + (row_h - self._logo.height()) // 2)
        wx = pad + self._logo.width() + T.px(8)
        ww = max(1, pad + full_inner() - wx)
        self._wordmark.setGeometry(wx, pad, ww, row_h)
        self._set_reveal(reveal_of(p))
        # 收起到 72 那一帧就把词标藏起来（`finished` 要晚一拍才到，等它的话「宽到 72 了词标还露着」）
        if not self._expanded and p <= 0.0:
            self._wordmark.hide()

    def _set_reveal(self, value: float) -> None:
        value = _clamp01(value)
        self._reveal = value
        for w in (self._search, self._account, self._wordmark, *self._section_labels, *self._items()):
            w.set_reveal(value)

    def _finish_mode(self) -> None:
        """动画到头（或当场到位）：reveal 钉成 1 / 0，收起到头才把词标藏起来。"""
        self._set_reveal(1.0 if self._expanded else 0.0)
        if not self._expanded:
            self._wordmark.hide()

    def _on_anim_value(self, value) -> None:
        if self._arming:
            return
        try:
            self._set_width(int(value))
        except (TypeError, ValueError):
            return

    def _on_anim_finished(self) -> None:
        self._finish_mode()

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

    def _apply_mode(self, rail: bool) -> None:
        """把栏里的东西按图标轨 / 展开摆好（边距、头行高、分组标题的字高、角标、QSS 的 `rail` 属性）。
        只管样子，不管宽度与透明度——宽度由 `set_expanded` 定、字的 reveal 由 `_sync_progress` 按宽度算。
        展开一开始词标就露面（透明度从 0 淡入）；收起要到动画到头（`_finish_mode`）才藏。"""
        rail = bool(rail)
        self._rail_mode = rail
        # 边距与头行高也按现在的字号重算：logo 的上限是照「侧栏宽 − 两边边距」算的，两头都得跟着字号走
        self._col.setContentsMargins(T.px(COL_PAD), T.px(COL_PAD), T.px(COL_PAD), T.px(COL_PAD))
        self._col.setSpacing(T.px(4))
        self._head.setFixedHeight(T.px(LOGO_HEIGHT))
        if not rail:
            self._wordmark.setVisible(True)
        self._search.set_rail(rail)
        self._account.set_rail(rail)
        for cap in self._section_labels:
            cap.refresh_metrics()
            cap.set_rail(rail)
        for btn in self._items():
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

        名字是**实际姓名**（2026-10-21 用户：「把用户名显示成实际名字，而非账号本身」）：`service.shown_name`，
        账号服务记下的中文姓名，没记下才退回登录账号；登录账号挪进悬停（数据）。头像换过就画换过的那张
        （`bll.avatar`，按公司 + 账号存在本机数据盘；只读一份小 PNG，不联网、不连库）。
        """
        self._avatar_key = ""
        try:
            from bll import avatar
            from bll.auth.service import current_identity, load_auth_config, shown_name
            from bll.auth.tokens import membership_label

            conf = load_auth_config()
            if not bool(conf.get("enabled", False)):
                self._avatar_key = avatar.STANDALONE_KEY
                self._account.set_identity("本机", "单机模式", signed_in=True,
                                           tooltip=_standalone_tip(),
                                           avatar=avatar.load(self._avatar_key))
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
            name = shown_name(who, conf) or who.username or who.label
            self._avatar_key = avatar.key_of(who)
            # 悬停是登录账号（数据）：名字那一行换成了姓名，两个人同名时靠它分得出
            tip = f"账号：{who.username}" if who.username and who.username != name else ""
            self._account.set_identity(name, detail, signed_in=True, tooltip=tip,
                                       avatar=avatar.load(self._avatar_key))
            return
        # 没登录：悬停就是为什么没登录（`why_not`，数据），不另补指路的话
        self._account.set_identity("未登录", "单价与金额不可见", signed_in=False,
                                   tooltip=who.why_not or "")

    def refresh_theme(self) -> None:
        """换主题 / 换字号之后：画出来的东西（logo、搜索框、头像）重画一遍。

        logo 深浅两版宽高比不一样（深色版 2.7:1、浅色版 2.1:1），换主题要按新那一版重新定大小，
        不能只重画——只重画就是把新图塞进旧图的格子里（`_sync_progress` 每次都按当前那一版 `fit_into`）。

        **宽度与样子一起重设，不只重摆那一行**（2026-09-25 复核）：换字号时 logo 按新字号放大，
        而侧栏宽度（220 / 72 乘字号）只有 `set_expanded(animate=False)` 才重设——只重摆那一行，
        调到「特大」时 logo 压住「明言大脑」、图标轨上 logo 伸出侧栏被裁掉一截（VI 禁裁切）。
        正在动的动画停掉、按现在的状态当场到位（新宽度经 `width_changed` 交给壳层重摆浮层）。

        **到位之后把悬停计时器按鼠标此刻的位置重新起起来**（`_rearm_hover_timers`）：`set_expanded`
        把两个计时器都停了，换主题 / 换字号偏偏常发生在鼠标刚离开侧栏之后那几百毫秒里（人从栏上
        滑到设置页点了一下）——只停不重起，栏就一直展开着盖在内容上，直到下一次鼠标进出。
        """
        self.set_expanded(self._expanded, animate=False)
        for w in (self._logo, self._wordmark, self._search, self._account, *self._section_labels,
                  *self._items()):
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
        # 换头像（2026-10-21）：没登录没有「这个人」，灰着（铁律 12：不说为什么）；换过了才摆「恢复默认头像」
        act = menu.addAction("更换头像…", lambda: self.account_requested.emit("avatar"))
        act.setEnabled(bool(getattr(self, "_avatar_key", "")))
        if self._account.has_avatar():
            menu.addAction("恢复默认头像", lambda: self.account_requested.emit("avatar_reset"))
        menu.addSeparator()
        menu.addAction("关于", lambda: self.account_requested.emit("about"))
        # 2026-10-11 自动更新：人自己查一次（结果写底栏）
        menu.addAction("检查更新", lambda: self.account_requested.emit("update"))
        menu.addSeparator()
        # 后台运行（2026-11-23）：主窗口收起来、只留眼睛在桌面上。转不了（眼睛设成不显示）时灰着，不说为什么（铁律 12）；
        # 判据在壳层（`MainWindow.background_unavailable`），经 `background_allowed` 注进来，没注就照常摆
        act = menu.addAction("后台运行", lambda: self.account_requested.emit("background"))
        allowed = getattr(self, "background_allowed", None)
        if callable(allowed):
            act.setEnabled(bool(allowed()))
        menu.addAction("退出", lambda: self.account_requested.emit("exit"))
        return menu

    def show_account_menu(self) -> None:
        menu = self._build_account_menu()
        pos = self._account.mapToGlobal(QPoint(0, 0))
        try:
            menu.exec(QPoint(pos.x(), pos.y() - menu.sizeHint().height()))
        finally:
            _dispose_menu(menu)
