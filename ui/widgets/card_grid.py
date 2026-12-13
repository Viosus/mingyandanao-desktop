"""资源卡片网格：文件夹与文件摆成得到那样的圆角卡片（2026-09-24 明言大脑电脑版改版）。

用户原话：文件夹要摆成「大的圆角卡片，一行最多五六个（右半边开着明言AI 时两三个）」，
每张卡片上最要紧的是**项目名称（最大、加粗）、客户、订单号**（2026-10-23 起一单只有订单号，原话里说的是「合同号」）；能像 Windows 资源管理器那样在
「大图标」与「详细信息」之间切换；点进文件夹，文件也是卡片（加粗的文件名、文件类型、最后修改日期）。
样子照 `docs/明言大脑电脑版ui设计/得到1.png`、`得到2.png` 的笔记卡：白底圆角、一圈很淡的描边、
留白足、标题加粗、次要信息灰字、日期更浅的灰。

三样东西，资源页与首页各摆一份，**共用同一个模型**（选中各管各的，2026-09-28 起选中只是样子）：
- `CardListModel`：卡片数据（`bll.widgets.card_text.CardItem`）。**内容没变不重置**——
  刷新时选中与滚动位置不能跳；
- `CardDelegate`：一张卡片怎么画。全部自己画（QPainter），**颜色画的那一刻按当前主题取**
  （`T.token`）——同 `arrow_marks.py` 那条：换主题只重抛光 QSS，不认主题的缓存不会跟着变。
  2026-10-04（卡顿第二波）起记了三样，**钥匙里都带着主题**：颜色按 (主题, token)、字体按
  (视图字体, 字号缩放)、整张卡片画好的图按 (卡片内容, 大小, 选中 / 悬停 / 焦点 / 拖放 / 「···」悬停,
  主题, 字号, 字体, 像素比)——滚一格原先把看得见的几十张卡片从头画一遍（FHD 一屏约 8 ms），
  现在只是贴图。图的总量按视区大小封顶（8～64 MB），换一批卡片 / 换主题 / 换字号 / 改尺寸就扔掉；
- `CardGridView`：一个 `QListView`（列表模式、从左到右、自动换行）。选中、滚动、键盘、
  悬停提示、无障碍都是 Qt 自带的，而且**只画看得见的那几张**——上千单也不卡。
  手写一个滚动区就得把选中、键盘、命中测试全重写一遍。

几条实测 / 读源码踩出来的口径，别退回去：
1. **每行几张由这里算，不交给 Qt**：`cols = (可用宽 - 1) // (最小卡宽 + 间距)`，封顶
   `max_columns`；再把卡宽撑满一行（Qt 的 spacing 在卡片两边各留一份，所以设成间距的一半，
   见 `_apply_geometry`）。「可用宽」**必须先扣掉竖滚动条那一条**：Qt 在从左到右、
   换行的布局里是按「滚动条出现之后」的宽度排的（`QListViewPrivate::prepareItemsLayout` 扣的就是
   `PM_ScrollBarExtent`），这里不扣，卡片就会滑到滚动条底下、最右那一列被切掉半张。
   `tests/test_card_grid_offscreen.py` 钉着「没有一张卡片越过视区右边」。
2. **月份组头是一行里唯一的一项**：组头的宽度 = 整行卡片的宽度，换行规则自然把它挤到单独一行；
   组头不能选中（只有 `ItemIsEnabled`），键盘上下左右都跳过它。
3. **单击只改选中的样子，点空白处清掉选中**（2026-09-28 用户「单击一个文件夹后台不应该有任何的
   计算和操作……正如你单击 windows 资源管理器里的任意一个文件夹一样」）：选中不再等于「当前单」
   （当前单 = 双击 / 回车点进去的那个文件夹），所以网格不再发「点了哪一张」的信号，
   左键点空白处或组头（不按 Ctrl / Shift）清掉选中，同资源管理器。
   原先的第 3 条是「点空白处不清选中」——那时选中的就是当前单，点一下空白就把当前单丢了。
4. **「···」就是右键菜单**：按下「···」发的是同一个 `customContextMenuRequested`，
   菜单由 `ui/widgets/table_menu.install_card_menu` 装，与右键、与「详细信息」那张表的菜单是同一份。
5. **Win7 版（Python 3.8 + PySide2）**：鼠标位置用 `event.position()`（垫片转成 `localPos()`），
   **不用** `QHoverEvent.position()`（Qt5 的 QHoverEvent 没有 `localPos`，垫片接不上）；
   悬停由 Qt 自己给 `State_MouseOver`，「···」上的悬停用 `mouseMoveEvent` 自己记。
6. **图形不是文字**（铁律 5）：「···」是画出来的三个点，文件类型角标写 ASCII 字母，
   本模块里一个图形字符都不许出现。
7. **分批排版时「滚到那一张」要等排到它**（2026-09-24 实测）：网格用 `Batched` 排版（上千单
   不卡），模型一重置，排过的只有第一批 100 张；`QListView.scrollTo` 对还没排到的那张拿到的是
   空矩形，**一声不响地什么都不做**。资源页「重选当前单并滚到它」、按 End、按合同号排序后的
   当前单都撞得上——当前卡片停在视区外，人以为没选中。所以 `scrollTo` 排不到时先记下
   （`QPersistentModelIndex`），`updateGeometries`（最后一批排完 Qt 会调它）里再滚一次；
   更新的滚动请求顶掉旧的，模型重置时清掉。同理，拖放高亮与「···」悬停记的是**行号**，
   重置之后那一行已是另一张卡片，一并清掉。

尺寸在 `config/ui.yaml` 的 `cards` 段（铁律 4），`GRID_DEFAULT` 是同一份代码缺省——
升级上来的机器那份 ui.yaml 是当初抄出来的，这一段读不到，照代码缺省摆；
`tests/test_card_grid_offscreen.py` 拿两份比着钉住。
8. **一张网格可以自己压过封顶与最小卡宽**（`set_overrides`，2026-09-25）：首页的文件夹卡要比
   资源页大一号（一行 3～4 张，不是 6 张），而 `cards` 段是两页共用的一份。覆盖值存在网格上，
   `showEvent` 重读配置时**合并进去**，不然人一改 ui.yaml 首页就退回六张。
9. **项目卡片**（`kind="project"`，2026-12-13，`bll/widgets/card_text` 文件头第 9 条）：恒是一圈主色的蓝边，后面右上方叠两层
   淡一些的虚影（一摞卡片）；卡片本身让出虚影那一截（`body_rect`），「···」、字、点中都按让过的那一块算。
   悬停换了卡片发 `hovered(行号)`（离开网格发 -1）——项目卡片悬停展开成时间线由页面接（`ui/widgets/project_timeline.py`），
   网格不认得项目。
"""

from __future__ import annotations

import math
from collections import OrderedDict

from PySide6.QtCore import (
    QAbstractListModel,
    QEvent,
    QItemSelectionModel,
    QModelIndex,
    QPersistentModelIndex,
    QPoint,
    QRect,
    QRectF,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QDrag,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTextLayout,
    QTextOption,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QListView,
    QStyle,
    QStyledItemDelegate,
    QStyleOption,
    QStyleOptionViewItem,
)

from bll.widgets import theme as _theme
from bll.widgets import card_text
from bll.widgets.card_text import SORT_KEYS, CardItem
from bll.widgets.theme import T

#: 卡片网格的缺省配置（`ui.yaml` 的 `cards` 段读不出时用；与 config/ui.example.yaml 同值，
#: `tests/test_card_grid_offscreen.py` 拿两份比着钉住）。像素值是字号 1.0 时的，画的时候按字号缩放。
#: 资源页的「大图标 / 详细信息」2026-09-28 起分成两个开关：`folder_view`（订单文件夹列表）与
#: `file_view`（文件夹里的文件），缺省都是卡片。老的 `view` 一格**不再读**——原先文件夹里点一次
#: 「详细信息」就连文件夹列表、连首页一起改成一行一条，还记进了 ui.yaml（用户「主页的订单文件夹
#: 应该是默认以框的形式排列而非条的形式」），不读它，每台机器都回到卡片一次。
#: 首页的开关是它自己的一格（`home.folder_view`，`activity/home_actions.HOME_DEFAULT`），不在这里
GRID_DEFAULT = {
    "max_columns": 6,
    "min_card_width": 168,
    "gap": 12,
    "folder_card_height": 136,
    "file_card_height": 116,
    "folder_view": "cards",
    "file_view": "cards",
    "sort": "order_date",
}

#: 数字项的上下限：人手改 ui.yaml 写出 `168px`、`六`、10**12、负数时不能让页面建不起来
#: （同首页 `HOME_INT_LIMITS` 那条）。读不成整数退回缺省，读成了但越界的夹到范围里
GRID_INT_LIMITS = {
    "max_columns": (1, 12),
    "min_card_width": (120, 600),
    "gap": (4, 48),
    "folder_card_height": (80, 400),
    "file_card_height": (72, 400),
}

#: 选择项认得的值；认不得退回缺省
#: ui.yaml 里存着的老排法 → 现在的（2026-10-23「按合同号」改成「按订单号」，同 `card_text` 读老键那一处）
_OLD_SORT_KEYS = {"contract_no": "order_no"}

GRID_CHOICES = {
    "folder_view": ("cards", "rows"),
    "file_view": ("cards", "rows"),
    "sort": SORT_KEYS,
}

#: 模型里取整张卡片（`CardItem`）用的角色
ROLE_ITEM = Qt.ItemDataRole.UserRole + 1

#: 画好的卡片图最多占多少（2026-10-04，见 `CardDelegate._pixmap_budget`）：至少 8 MB，最多 64 MB。
#: 是内存上的护栏，不是给人调的业务限值
_PIXMAP_MIN_BYTES = 8 * 1024 * 1024
_PIXMAP_MAX_BYTES = 64 * 1024 * 1024


def _clamped_int(key: str, value):
    """数字项按 `GRID_INT_LIMITS` 夹紧；读不成整数（含 True / False）返回 None，由调用方决定退路。"""
    lo, hi = GRID_INT_LIMITS[key]
    try:
        if isinstance(value, bool):
            raise TypeError(key)
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return max(lo, min(number, hi))


def grid_config() -> dict:
    """现读 `ui.yaml` 的 `cards` 段，逐项校验、夹紧；读不出的项用 `GRID_DEFAULT`。"""
    try:
        from bll.config import load_ui_config

        section = (load_ui_config() or {}).get("cards")
    except Exception:  # noqa: BLE001 - 配置坏了按缺省摆，不拦页面
        section = None
    if not isinstance(section, dict):
        section = {}
    out = {}
    for key in GRID_INT_LIMITS:
        number = _clamped_int(key, section.get(key, GRID_DEFAULT[key]))
        out[key] = int(GRID_DEFAULT[key]) if number is None else number
    for key, choices in GRID_CHOICES.items():
        value = str(section.get(key) or "").strip()
        if key == "sort":
            value = _OLD_SORT_KEYS.get(value, value)
        out[key] = value if value in choices else GRID_DEFAULT[key]
    return out


#: (主题, token) -> QColor（2026-10-04）。键里有主题：换主题取的就是另一格，不会留着旧颜色；
#: 一张卡片要取十来次色，`T.token` 每次都抄一整份主题字典，记一下省掉这一截
_COLOR_CACHE: dict = {}


def _color(token: str) -> QColor:
    """当前主题的色（画的那一刻按当前主题取）；配错 token 退一个中性灰，不抛（同 line_icons.token_color）。

    返回的是一份新的 QColor（调用方会 setAlpha），记着的那一份不会被改脏。"""
    key = (_theme.current_mode(), token)
    hit = _COLOR_CACHE.get(key)
    if hit is None:
        try:
            hit = QColor(T.token(token))
        except (KeyError, AttributeError):
            hit = QColor("#8b94a6")
        if len(_COLOR_CACHE) > 512:
            _COLOR_CACHE.clear()
        _COLOR_CACHE[key] = hit
    return QColor(hit)


def _align(*flags) -> int:
    value = 0
    for flag in flags:
        value |= int(flag)
    return value


_LEFT_MID = _align(Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignVCenter)
_LEFT_BOTTOM = _align(Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignBottom)
_CENTER = _align(Qt.AlignmentFlag.AlignCenter)
_WRAP_CENTER = _align(Qt.AlignmentFlag.AlignCenter, Qt.TextFlag.TextWordWrap)


# ================================================================ 模型

class CardListModel(QAbstractListModel):
    """一列卡片。`set_items` 内容没变就不重置（选中、滚动位置不跳）。"""

    def __init__(self, parent=None, items=()) -> None:
        super().__init__(parent)
        self._items: list = list(items or ())

    # ---- Qt 接口 ----

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802, B008
        return 0 if parent.isValid() else len(self._items)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        item = self.item(index.row()) if index.isValid() else None
        if item is None:
            return None
        if role == ROLE_ITEM:
            return item
        if role == Qt.ItemDataRole.DisplayRole:
            # 组头不给显示文字（P6 复核）：Qt 自带的「打字跳到那一项」按显示文字找，组头的
            # 「9月」「2025年12月」也在里头——打一个数字就落到组头上、选中被清掉，页面却还当
            # 原来那一单是当前单。组头是委托自己按 ROLE_ITEM 画的，读屏走 AccessibleTextRole
            return item.title if item.is_card else None
        if role == Qt.ItemDataRole.ToolTipRole:
            return item.tooltip or None
        if role == Qt.ItemDataRole.AccessibleTextRole:
            return "，".join(x for x in (item.title, *item.lines, item.footer, item.status, item.action) if x)
        return None

    def flags(self, index):
        item = self.item(index.row()) if index.isValid() else None
        if item is None:
            return Qt.ItemFlag.NoItemFlags
        if not item.is_card:
            return Qt.ItemFlag.ItemIsEnabled          # 组头：看得见、选不中
        # ItemIsDragEnabled：只有网格自己 `set_drag_source` 开了往外拖才用得上（文件卡片，2026-10-07）；
        # 文件夹网格不开，这一格对它没有任何作用
        return (Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsDragEnabled)

    # ---- 自己的接口 ----

    def set_items(self, items) -> bool:
        """换一批卡片。内容与上回相同（`CardItem` 相等，`row` 不参与比较）返回 False、**不重置**；
        不同就重置模型并返回 True。

        相等时也把新的那批收下（不发任何信号）：画出来的一样，但行里别的字段（sha256、oss_key……）
        可能换了，菜单与预览拿的得是新的那份。
        """
        items = list(items or ())
        if items == self._items:
            self._items = items
            return False
        self.beginResetModel()
        self._items = items
        self.endResetModel()
        return True

    def replace_item(self, n: int, item) -> bool:
        """换掉第 n 张（AI 收件箱状态片变了，2026-09-28）。**不重置模型**——整批 `set_items` 一重置，
        人选着的卡片就丢了；这里只发那一行的 `dataChanged`，卡片大小不变、不重排。一样就什么都不做。"""
        if not 0 <= n < len(self._items) or self._items[n] == item:
            return False
        self._items[n] = item
        idx = self.index(n, 0)
        self.dataChanged.emit(idx, idx)
        return True

    def items(self) -> list:
        return list(self._items)

    def item(self, n: int):
        """第 n 项（`CardItem`）；越界返回 None。"""
        if 0 <= n < len(self._items):
            return self._items[n]
        return None

    def row_of_key(self, key) -> int:
        """key 对应的那张卡片在第几行（组头不算）；没有返回 -1。"""
        if key is None:
            return -1
        for n, item in enumerate(self._items):
            if item.is_card and item.key == key:
                return n
        return -1

    def card_rows(self) -> list:
        """所有卡片（不含组头）的行号，按顺序。"""
        return [n for n, item in enumerate(self._items) if item.is_card]

    def has_cards(self) -> bool:
        return any(item.is_card for item in self._items)


# ================================================================ 画一张卡片

#: (种类, 宽, 高, 圆角, 耳朵的宽高) -> 摆在原点的外轮廓（2026-10-04）。文件夹那条要 `united` 一次，
#: 每张卡片每次重画都算一遍（实测一张 31 µs）；同样大小的卡片轮廓一模一样，算一次挪过去就行
_OUTLINE_CACHE: dict = {}


def _outline(box: QRectF, kind: str, radius: float) -> QPainterPath:
    """卡片外轮廓（同样大小的只算一次，挪到 box 的位置交出去）。"""
    tab = (float(T.px(6)), float(T.px(72)), float(T.px(6))) if kind == "folder" else None
    key = (kind, round(box.width(), 3), round(box.height(), 3), round(float(radius), 3), tab)
    path = _OUTLINE_CACHE.get(key)
    if path is None:
        path = _outline_at_origin(QRectF(0.0, 0.0, box.width(), box.height()), kind, radius)
        if len(_OUTLINE_CACHE) > 64:
            _OUTLINE_CACHE.clear()
        _OUTLINE_CACHE[key] = path
    return path.translated(box.x(), box.y())


def _outline_at_origin(box: QRectF, kind: str, radius: float) -> QPainterPath:
    """卡片外轮廓。文件夹左上角多一个小耳朵，一眼看得出是文件夹。"""
    path = QPainterPath()
    if kind == "folder":
        tab_h = float(T.px(6))
        tab_w = min(box.width() * 0.42, float(T.px(72)))
        path.addRoundedRect(QRectF(box.x(), box.y() + tab_h, box.width(), box.height() - tab_h),
                            radius, radius)
        tab = QPainterPath()
        small = min(radius, float(T.px(6)))
        tab.addRoundedRect(QRectF(box.x(), box.y(), tab_w, tab_h + radius * 2), small, small)
        return path.united(tab)
    path.addRoundedRect(box, radius, radius)
    return path


def _wrap(text: str, font: QFont, widths: list) -> list:
    """把 `text` 折成至多 `len(widths)` 行（第 i 行宽 `widths[i]`），最后一行放不下就省略成「…」。

    中文没有空格，按「词边界，不行就任意处」折。遇到 BMP 以外的字（QTextLayout 按 UTF-16 数位置，
    Python 按码点数，对不齐）就退成一行省略，不冒险切出半个字。
    """
    text = (text or "").replace("\n", " ").strip()
    if not text or not widths:
        return []
    fm = QFontMetrics(font)
    if any(ord(ch) > 0xFFFF for ch in text):
        return [fm.elidedText(text, Qt.TextElideMode.ElideRight, max(1, int(widths[0])))]
    layout = QTextLayout(text, font)
    option = QTextOption()
    option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    layout.setTextOption(option)
    spans = []
    layout.beginLayout()
    try:
        for width in widths:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(max(1.0, float(width)))
            spans.append((line.textStart(), line.textLength()))
    finally:
        layout.endLayout()
    out = [text[start:start + length].strip() for start, length in spans]
    if spans:
        start, length = spans[-1]
        if start + length < len(text):
            out[-1] = fm.elidedText(text[start:].strip(), Qt.TextElideMode.ElideRight,
                                    max(1, int(widths[len(spans) - 1])))
    return [line for line in out if line]


class _Geometry:
    """一张卡片上各块的位置。画与「点在哪一格上」共用这一份，两边不会对不上。"""

    __slots__ = ("badge", "badge_text", "titles", "lines", "footer", "more", "status", "corner", "corner_text")

    def __init__(self) -> None:
        self.badge = QRect()
        self.badge_text = ""
        self.titles: list = []      # [(QRect, 文字)]
        self.lines: list = []       # [(QRect, 文字, 第几行)]
        self.footer = QRect()
        self.more = QRect()
        self.status = QRect()       # AI 收件箱状态片（页脚右侧，「···」左边；2026-11-08 起文件夹卡片不再摆这里）
        self.corner = QRect()       # 文件夹右上角那枚角标（2026-11-08，压在卡片右上沿）
        self.corner_text = ""


class CardDelegate(QStyledItemDelegate):
    """卡片的画法。父对象是那张 `CardGridView`（尺寸、拖放高亮、「···」悬停都问它）。"""

    def __init__(self, view: "CardGridView") -> None:
        super().__init__(view)
        self._view = view
        #: (视图字体, 字号缩放) -> (几种字体, 它们的 QFontMetrics)；见 `_fonts`
        self._font_key = None
        self._font_set: dict = {}
        self._metric_set: dict = {}
        #: 整张卡片画好的图（见 `_card_pixmap`）：钥匙 -> QPixmap，按用过的先后排
        self._pixmaps = OrderedDict()
        self._pixmap_bytes = 0

    # ---- 缓存（2026-10-04 卡顿第二波：滚一格原先把看得见的几十张卡片从头画一遍） ----

    def clear_cache(self) -> None:
        """扔掉画好的卡片图与记着的字体（换了一批卡片、换主题 / 换字号 / 改了尺寸时网格调）。"""
        self._pixmaps.clear()
        self._pixmap_bytes = 0
        self._font_key = None

    def _pixmap_budget(self) -> int:
        """画好的卡片图最多占多少字节：视区那么大的三屏，夹在 8～64 MB 之间。

        一屏放得下的卡片都要记得住（不然滚一格就互相挤掉，比不记还慢）；记多了又白占内存
        ——这台机器可能只有 8 GB。"""
        vp = self._view.viewport()
        try:
            ratio = max(1.0, float(vp.devicePixelRatioF()))
        except (AttributeError, RuntimeError):
            ratio = 1.0
        screen = int(vp.width() * vp.height() * ratio * ratio * 4)
        return max(_PIXMAP_MIN_BYTES, min(_PIXMAP_MAX_BYTES, screen * 3))

    def _card_pixmap(self, painter: QPainter, option, index, item: CardItem):
        """这张卡片此刻该长的样子，画成一张图记着；同样子再画就直接贴图。画不了返回 None（照常现画）。

        钥匙里有画出来会不一样的每一样：卡片内容（`CardItem`，原始数据行不算）、大小、选中 / 悬停 /
        键盘焦点 / 拖放高亮 / 「···」悬停、当前主题（颜色仍按画的那一刻的主题取）、字号缩放、
        视图字体、屏幕像素比（图按像素比画，高分屏上不糊）。"""
        rect = option.rect
        w, h = rect.width(), rect.height()
        if w <= 0 or h <= 0:
            return None
        try:
            # 像素比取视口的，不取 painter.device()：PySide2 上 painter.device() 会让视口的 Python 包装挂到
            # painter 包装底下，每画完一张卡片 painter 包装一丢、视口包装跟着失效——Win7 包上谁留着
            # viewport() 的引用就 RuntimeError（2026-10-04 发 0.13.0 前的放行审；与上面 `_pixmap_budget` 同一个口径）
            ratio = max(1.0, float(self._view.viewport().devicePixelRatioF()))
        except (AttributeError, RuntimeError):
            ratio = 1.0
        state = option.state
        row = index.row()
        key = (item, w, h,
               bool(state & QStyle.StateFlag.State_Selected),
               bool(state & QStyle.StateFlag.State_MouseOver),
               bool(state & QStyle.StateFlag.State_HasFocus),
               self._view.drop_row() == row, self._view.more_hover_row() == row,
               self._view.action_hover_row() == row,
               _theme.current_mode(), _theme.font_scale(), self._view.font().key(), round(ratio, 3))
        try:
            pm = self._pixmaps.get(key)
        except TypeError:          # 卡片里有不可哈希的东西：不记，照常现画
            return None
        if pm is not None:
            self._pixmaps.move_to_end(key)
            return pm
        pm = QPixmap(int(math.ceil(w * ratio)), int(math.ceil(h * ratio)))
        if pm.isNull():
            return None
        pm.setDevicePixelRatio(ratio)
        pm.fill(Qt.GlobalColor.transparent)
        local = QStyleOptionViewItem(option)
        local.rect = QRect(0, 0, w, h)
        p = QPainter(pm)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
            self._paint_card(p, local, index, item)
        finally:
            p.end()
        self._pixmaps[key] = pm
        self._pixmap_bytes += pm.width() * pm.height() * 4
        budget = self._pixmap_budget()
        while self._pixmap_bytes > budget and len(self._pixmaps) > 1:
            _old, gone = self._pixmaps.popitem(last=False)
            self._pixmap_bytes -= gone.width() * gone.height() * 4
        return pm

    # ---- 字体（跟着视图的字体与字号缩放走） ----

    def _font(self, px: int, *, bold: bool = False) -> QFont:
        font = QFont(self._view.font())
        font.setPixelSize(max(8, T.px(px)))
        font.setBold(bold)
        return font

    def _fonts(self) -> dict:
        """六种字体；视图字体与字号缩放没变就用记着的那一份（原先每张卡片每次重画都新建 6 个 QFont）。
        交出去的字典调用方只读不改。"""
        key = (self._view.font().key(), _theme.font_scale())
        if key != self._font_key:
            self._font_set = {
                "title": self._font(17, bold=True),
                "title_missing": self._font(17),
                "line": self._font(15),
                "foot": self._font(14),
                "badge": self._font(12, bold=True),
                "header": self._font(14),
            }
            self._metric_set = {name: QFontMetrics(f) for name, f in self._font_set.items()}
            self._font_key = key
        return self._font_set

    def _metrics(self, name: str) -> QFontMetrics:
        """`_fonts()` 里那几种字体的 QFontMetrics（同一份记着）。"""
        self._fonts()
        return self._metric_set[name]

    # ---- 尺寸 ----

    def sizeHint(self, option, index) -> QSize:  # noqa: N802, ARG002
        item = index.data(ROLE_ITEM)
        if isinstance(item, CardItem) and not item.is_card:
            return QSize(self._view.row_width(), T.px(32))
        return QSize(self._view.card_width(), self._view.card_height())

    # ---- 位置 ----

    @staticmethod
    def more_rect(card_rect: QRect) -> QRect:
        """「···」那一小块（右下角）。按下它 = 打开这张卡片的菜单。"""
        rect = QRect(card_rect)
        w, h = T.px(28), T.px(22)
        right = rect.right() - T.px(8)
        bottom = rect.bottom() - T.px(8)
        return QRect(right - w + 1, bottom - h + 1, w, h)

    @staticmethod
    def body_rect(item, card_rect: QRect) -> QRect:
        """卡片本身占的那一块：项目卡片让出右上方两层虚影那一截（文件头第 9 条），别的就是整格。"""
        rect = QRect(card_rect)
        if isinstance(item, CardItem) and item.kind == "project":
            s = _STACK_STEP_PX * 2
            return rect.adjusted(0, T.px(s), -T.px(s), 0)
        return rect

    def more_rect_for(self, item, card_rect: QRect) -> QRect:
        """这一张卡片的「···」（按卡片本身那一块算）。"""
        return self.more_rect(self.body_rect(item, card_rect))

    def action_rect(self, item, card_rect: QRect) -> QRect:
        """文件卡片右上角那颗能点的键（「自动制图」，2026-12-09）；这张卡片没有就是空的 QRect。画与点同一份位置。"""
        if not isinstance(item, CardItem) or item.kind != "file" or not item.action:
            return QRect()
        return self._geometry(item, QRect(card_rect)).corner

    def _geometry(self, item: CardItem, rect: QRect, fonts: dict | None = None) -> _Geometry:
        fonts = fonts or self._fonts()
        geo = _Geometry()
        rect = QRect(rect)
        pad_x, pad_y = T.px(14), T.px(12)
        tab_h = T.px(6) if item.kind == "folder" else 0
        left = rect.left() + pad_x
        right = rect.right() - pad_x
        inner_w = max(1, right - left + 1)
        top = rect.top() + tab_h + pad_y

        geo.more = self.more_rect(rect)
        foot_right = geo.more.left() - T.px(6)
        corner = item.corner
        if corner and item.kind == "file":
            # 文件卡片右上角那颗能点的键（2026-12-09「自动制图」）：在卡片里面、贴着右上角，按钮那么高
            cfm = self._metrics("badge")
            ch = max(T.px(24), cfm.height() + T.px(8))
            cw = max(ch, cfm.horizontalAdvance(corner) + T.px(18))
            cw = min(cw, max(T.px(48), int(rect.width() * 0.5)))
            geo.corner = QRect(rect.right() - T.px(8) - cw + 1, rect.top() + T.px(8), cw, ch)
            geo.corner_text = corner
        elif corner:
            # 文件夹右上角挂角标（2026-11-08 用户「『缺？项』没有实装到云文件夹的图标上」）：压在卡片主体的上沿
            # （上面那一截在耳朵那一行里），最多占卡片宽的 45%；页脚不再摆状态片，日期占满
            cfm = self._metrics("badge")
            ch = max(T.px(18), cfm.height() + T.px(4))
            cw = max(ch, cfm.horizontalAdvance(corner) + T.px(12))
            cw = min(cw, max(T.px(40), int(rect.width() * 0.45)))
            geo.corner = QRect(rect.right() - T.px(8) - cw + 1, rect.top(), cw, ch)
            geo.corner_text = corner
        elif item.status:
            # AI 收件箱状态片（2026-09-28）：贴着「···」、页脚那一行垂直居中；日期让出这一截
            sfm = self._metrics("badge")
            sw = sfm.horizontalAdvance(item.status) + T.px(12)
            sh = max(T.px(18), sfm.height() + T.px(4))
            # 最多占页脚那一行的一半多一点：卡片窄（170～210px）时原先把日期整个吃成「…」
            sw = min(sw, max(T.px(40), int((foot_right - left) * 0.55)))
            geo.status = QRect(foot_right - sw, geo.more.top() + max(0, (geo.more.height() - sh) // 2), sw, sh)
            foot_right = geo.status.left() - T.px(6)
        geo.footer = QRect(left, geo.more.top(), max(1, foot_right - left), geo.more.height())
        limit = geo.footer.top() - T.px(2)

        title_font = fonts["title_missing"] if item.title_missing else fonts["title"]
        title_fm = self._metrics("title_missing" if item.title_missing else "title")
        line_h = title_fm.height()
        widths = [inner_w, inner_w]
        first_x = left
        if item.kind == "file":
            bfm = self._metrics("badge")
            geo.badge_text = item.badge or "FILE"
            bw = bfm.horizontalAdvance(geo.badge_text) + T.px(12)
            bh = max(T.px(18), bfm.height() + T.px(4))
            geo.badge = QRect(left, top + max(0, (line_h - bh) // 2), bw, bh)
            first_x = geo.badge.right() + 1 + T.px(8)
            widths = [max(1, right - first_x + 1), inner_w]
        if not geo.corner.isNull() and geo.corner.bottom() >= top:
            # 字号放大之后角标会伸进标题第一行：那一行让到角标左边
            widths[0] = max(1, min(widths[0], geo.corner.left() - T.px(6) - first_x))
        y = top
        for i, text in enumerate(_wrap(item.title, title_font, widths)):
            x = first_x if i == 0 else left
            # 格子宽跟着这一行折行用的宽（缺省就是到右边为止；右上角挂着角标、第一行让开时就到角标左边）
            geo.titles.append((QRect(x, y, max(1, min(right - x + 1, int(widths[min(i, len(widths) - 1)]))), line_h),
                               text))
            y += line_h
        if not geo.titles:
            y += line_h
        y += T.px(6)

        lfm = self._metrics("line")
        lh = lfm.height()
        for n, text in enumerate(item.lines):
            if y + lh > limit:
                break            # 放不下的那行不画（悬停提示里有全文），不压到页脚上
            shown = lfm.elidedText(text, Qt.TextElideMode.ElideRight, inner_w)
            geo.lines.append((QRect(left, y, inner_w, lh), shown, n))
            y += lh + T.px(3)
        return geo

    def field_at(self, item, rect: QRect, pos: QPoint) -> str:
        """指针下面那一格的原值（右键菜单「复制「…」」用）。

        - 标题上：项目名 / 文件名（缺了就不算，退到下面的缺省）；
        - 客户那行：客户名；订单号那行：订单号（没有号就不算，退到下面的缺省）；
        - 别处：文件夹给订单号，文件给文件名；组头给空串。
        2026-10-23 只用订单号：原先那行是「合同号 · 单据号」、指在「·」右边就是单据号，单据号弃用之后只剩订单号。
        """
        if not isinstance(item, CardItem) or not item.is_card:
            return ""
        row = item.row if isinstance(item.row, dict) else {}
        geo = self._geometry(item, self.body_rect(item, rect))
        if not item.title_missing:
            for box, _text in geo.titles:
                if box.contains(pos):
                    return item.title
        for box, _shown, n in geo.lines:
            if not box.contains(pos):
                continue
            if item.kind == "folder" and n == 0:
                value = str(row.get("customer") or "").strip()
                if value:
                    return value
            elif item.kind == "folder" and n == 1:
                value = str(row.get("order_no") or "").strip()
                if value:
                    return value
            elif item.kind == "file":
                return item.lines[n] if n < len(item.lines) else ""
            elif item.kind == "project":
                return (item.copy_values[n + 1] if n + 1 < len(item.copy_values) else "") or ""
        if item.kind == "project":
            return "" if item.title_missing else item.title
        if item.kind == "folder":
            return str(row.get("order_no") or "").strip()
        if item.kind == "file":
            return "" if item.title_missing else item.title
        return ""

    # ---- 描边口径（画与测试共用） ----

    def border_style(self, index, state=None) -> tuple:
        """`(token, 线宽, 是否虚线)`：拖放目标 > 选中 > 悬停 > 常态。"""
        selected = hover = False
        if state is not None:
            selected = bool(state & QStyle.StateFlag.State_Selected)
            hover = bool(state & QStyle.StateFlag.State_MouseOver)
        else:
            sm = self._view.selectionModel()
            selected = bool(sm is not None and sm.isSelected(index))
        if self._view.drop_row() == index.row():
            return ("accent.primary", 2, True)
        item = index.data(ROLE_ITEM) if index is not None and index.isValid() else None
        if selected or (isinstance(item, CardItem) and item.kind == "project"):
            return ("accent.primary", 2, False)
        if hover:
            return ("text.hint", 1, False)
        return ("border.card", 1, False)

    # ---- 画 ----

    def paint(self, painter: QPainter, option, index) -> None:
        item = index.data(ROLE_ITEM)
        if not isinstance(item, CardItem):
            return
        painter.save()
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
            if item.is_card:
                pm = self._card_pixmap(painter, option, index, item)
                if pm is not None:
                    painter.drawPixmap(QRect(option.rect).topLeft(), pm)
                else:
                    self._paint_card(painter, option, index, item)
            else:
                self._paint_header(painter, QRect(option.rect), item)
        finally:
            painter.restore()

    def _paint_header(self, painter: QPainter, rect: QRect, item: CardItem) -> None:
        painter.setFont(self._fonts()["header"])
        painter.setPen(_color("text.faint"))
        box = QRect(rect).adjusted(T.px(2), 0, 0, -T.px(6))
        fm = self._metrics("header")
        painter.drawText(box, _LEFT_BOTTOM,
                         fm.elidedText(item.title, Qt.TextElideMode.ElideRight, max(1, box.width())))

    def _paint_stack(self, painter: QPainter, rect: QRect, selected: bool) -> None:
        """项目卡片后面那两层虚影：越往后越淡，右上方各挪一截。"""
        radius = float(T.px(10))
        step = T.px(_STACK_STEP_PX)
        for n, alpha in ((2, 70), (1, 130)):
            box = QRectF(QRect(rect).adjusted(step * n, step * (2 - n), -step * (2 - n), -step * n))
            box = box.adjusted(0.5, 0.5, -0.5, -0.5)
            path = QPainterPath()
            path.addRoundedRect(box, radius, radius)
            fill = QColor(_color("bg.active" if selected else "bg.card"))
            fill.setAlpha(min(255, alpha + 90))
            painter.fillPath(path, fill)
            line = QColor(_color("accent.primary"))
            line.setAlpha(alpha)
            pen = QPen(line)
            pen.setWidthF(1.0)
            painter.strokePath(path, pen)

    def _paint_card(self, painter: QPainter, option, index, item: CardItem) -> None:
        rect = QRect(option.rect)
        state = option.state
        if item.kind == "project":
            self._paint_stack(painter, rect, bool(state & QStyle.StateFlag.State_Selected))
            rect = self.body_rect(item, rect)
        selected = bool(state & QStyle.StateFlag.State_Selected)
        hover = bool(state & QStyle.StateFlag.State_MouseOver)
        focus = bool(state & QStyle.StateFlag.State_HasFocus)
        token, width, dashed = self.border_style(index, state)

        radius = float(T.px(10))
        half = width / 2.0
        box = QRectF(rect).adjusted(half, half, -half, -half)
        path = _outline(box, item.kind, radius)
        fill = "bg.active" if selected else ("bg.hover" if hover else "bg.card")
        painter.fillPath(path, _color(fill))
        pen = QPen(_color(token))
        pen.setWidthF(float(width))
        if dashed:
            pen.setStyle(Qt.PenStyle.DashLine)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.strokePath(path, pen)

        # 键盘焦点落在一张没选中的卡片上（Ctrl+方向键）时，画一圈细的内环——否则看不出焦点在哪
        if focus and not selected and token != "accent.primary":
            ring = QColor(_color("accent.primary"))
            ring.setAlpha(150)
            inset = float(T.px(3))
            inner = _outline(QRectF(rect).adjusted(inset, inset, -inset, -inset), item.kind,
                             max(2.0, radius - inset))
            ring_pen = QPen(ring)
            ring_pen.setWidthF(1.0)
            painter.strokePath(inner, ring_pen)

        fonts = self._fonts()
        geo = self._geometry(item, rect, fonts)

        if not geo.badge.isNull():
            badge_path = QPainterPath()
            badge_path.addRoundedRect(QRectF(geo.badge), float(T.px(4)), float(T.px(4)))
            painter.fillPath(badge_path, _color("accent.soft"))
            painter.setFont(fonts["badge"])
            painter.setPen(_color("accent.primary"))
            painter.drawText(geo.badge, _CENTER, geo.badge_text)

        painter.setFont(fonts["title_missing"] if item.title_missing else fonts["title"])
        painter.setPen(_color("text.hint" if item.title_missing else "text.primary"))
        for box_rect, text in geo.titles:
            painter.drawText(box_rect, _LEFT_MID, text)

        painter.setFont(fonts["line"])
        painter.setPen(_color("text.secondary"))
        for box_rect, text, _n in geo.lines:
            painter.drawText(box_rect, _LEFT_MID, text)

        if item.footer:
            painter.setFont(fonts["foot"])
            painter.setPen(_color("text.hint"))
            fm = self._metrics("foot")
            painter.drawText(geo.footer, _LEFT_MID,
                             fm.elidedText(item.footer, Qt.TextElideMode.ElideRight,
                                           max(1, geo.footer.width())))

        if item.status and not geo.status.isNull():
            self._paint_status(painter, geo.status, item.status, item.status_level, fonts["badge"],
                               self._metrics("badge"))

        self._paint_more(painter, geo.more, self._view.more_hover_row() == index.row())

        if geo.corner_text and not geo.corner.isNull():
            # 最后画：压在卡片描边上面
            if item.kind == "file":
                self._paint_action(painter, geo.corner, geo.corner_text,
                                   self._view.action_hover_row() == index.row(), fonts["badge"], self._metrics("badge"))
            else:
                self._paint_corner(painter, geo.corner, geo.corner_text, item.status_level, fonts["badge"],
                                   self._metrics("badge"))

    #: 状态片的级别 → (字的颜色, 底色, 底色透明度)：2026-10-27 挪进 `bll/widgets/card_text.INBOX_COLORS`
    #: （网页版同一份），这里转引
    _STATUS_COLORS = card_text.INBOX_COLORS

    @classmethod
    def _paint_status(cls, painter: QPainter, rect: QRect, text: str, level: str, font,
                      fm=None) -> None:
        """AI 收件箱状态片：一块圆角底 + 状态词（数据，不是说明；颜色每次现取，换主题跟着变）。"""
        fg, bg, alpha = cls._STATUS_COLORS.get(level or "", cls._STATUS_COLORS["ok"])
        fill = QColor(_color(bg))
        if alpha < 255:
            fill.setAlpha(alpha)
        path = QPainterPath()
        path.addRoundedRect(QRectF(rect), float(T.px(4)), float(T.px(4)))
        painter.fillPath(path, fill)
        painter.setFont(font)
        painter.setPen(_color(fg))
        fm = fm if fm is not None else QFontMetrics(font)
        painter.drawText(rect, _CENTER, fm.elidedText(text, Qt.TextElideMode.ElideRight,
                                                      max(1, rect.width() - T.px(8))))

    @classmethod
    def _paint_corner(cls, painter: QPainter, rect: QRect, text: str, level: str, font, fm=None) -> None:
        """文件夹右上角那枚角标（2026-11-08）：先垫一层卡片底色（盖住压在下面的那一截描边），再铺状态片同一套淡底、
        描一圈字色的细边，写那几个字。颜色每次现取，换主题跟着变。"""
        fg, bg, alpha = cls._STATUS_COLORS.get(level or "", cls._STATUS_COLORS["ok"])
        radius = float(T.px(9))
        path = QPainterPath()
        path.addRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
        painter.fillPath(path, _color("bg.card"))
        fill = QColor(_color(bg))
        if alpha < 255:
            fill.setAlpha(alpha)
        if alpha > 0:
            painter.fillPath(path, fill)
        ring = QColor(_color(fg))
        ring.setAlpha(110)
        pen = QPen(ring)
        pen.setWidthF(1.0)
        painter.strokePath(path, pen)
        painter.setFont(font)
        painter.setPen(_color(fg))
        fm = fm if fm is not None else QFontMetrics(font)
        painter.drawText(rect, _CENTER, fm.elidedText(text, Qt.TextElideMode.ElideRight,
                                                      max(1, rect.width() - T.px(8))))

    @staticmethod
    def _paint_action(painter: QPainter, rect: QRect, text: str, hot: bool, font, fm=None) -> None:
        """文件卡片右上角那颗能点的键（2026-12-09「自动制图」）：主色实心的胶囊底 + 反白的字（同主按钮的配法），
        指针停在上面时底色浅一档。是画出来的键，字就是它的名字（铁律 5、12）。颜色每次现取，换主题跟着变。"""
        radius = rect.height() / 2.0
        path = QPainterPath()
        path.addRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
        fill = QColor(_color("accent.primary"))
        if hot:
            fill = fill.lighter(115)
        painter.fillPath(path, fill)
        painter.setFont(font)
        painter.setPen(_color("text.inverse"))
        fm = fm if fm is not None else QFontMetrics(font)
        painter.drawText(rect, _CENTER, fm.elidedText(text, Qt.TextElideMode.ElideRight,
                                                      max(1, rect.width() - T.px(10))))

    @staticmethod
    def _paint_more(painter: QPainter, rect: QRect, hot: bool) -> None:
        """「···」：三个实心小圆点（画出来的界面元素，不是文字）。"""
        if hot:
            bg = QPainterPath()
            bg.addRoundedRect(QRectF(rect), float(T.px(5)), float(T.px(5)))
            painter.fillPath(bg, _color("bg.navHover"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_color("text.secondary" if hot else "text.hint"))
        r = max(1.2, T.px(3) / 2.0)
        step = float(T.px(5))
        cx, cy = QRectF(rect).center().x(), QRectF(rect).center().y()
        for dx in (-step, 0.0, step):
            painter.drawEllipse(QRectF(cx + dx - r, cy - r, r * 2, r * 2))


# ================================================================ 网格

_CARD_KINDS = ("folder", "file")
#: 项目卡片后面虚影一层挪多少（字号 1.0 时的像素，画的时候按字号缩放）
_STACK_STEP_PX = 5


class CardGridView(QListView):
    """卡片网格。`kind="folder"` 摆文件夹，`kind="file"` 摆文件。

    信号：
    - `open_requested(CardItem)`：双击卡片、或选中后按回车——打开它（进文件夹 / 预览文件）；
    - `customContextMenuRequested(QPoint)`（Qt 自带，视区坐标）：右键、按「···」、菜单键、
      Shift+F10 都发这一个，菜单由 `table_menu.install_card_menu` 接。
    单击没有自己的信号（文件头第 3 条）：单击只改选中的样子，页面不该为它做任何事。
    """

    open_requested = Signal(object)
    #: 点了文件卡片右上角那颗键（2026-12-09「自动制图」）：交那一张卡片
    action_requested = Signal(object)
    #: 指针底下换了一张卡片（行号；不在任何卡片上 / 离开网格是 -1）。文件头第 9 条
    hovered = Signal(int)

    def __init__(self, parent=None, *, kind: str = "folder") -> None:
        super().__init__(parent)
        self._kind = kind if kind in _CARD_KINDS else "folder"
        self._overrides = {}            # 这一张网格自己压过配置的项（文件头第 8 条）
        self._cfg = grid_config()
        self._cols = 1
        self._card_w = T.px(self._cfg["min_card_width"])
        self._row_w = self._card_w
        self._empty_text = ""
        self._drop_row = -1
        self._more_hover = -1
        self._action_hover = -1         # 指针停在哪张卡片右上角那颗键上（-1 = 没有）
        self._hover_row = -1            # 指针底下那一张（`hovered`）
        self._blank_press = False
        self._focus_entering = False
        self._pending_scroll = None     # (QPersistentModelIndex, 滚动方式)：排到它再滚（文件头第 7 条）
        self._applying_scroll = False

        self.setObjectName("cardGrid")
        self.setViewMode(QListView.ViewMode.ListMode)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(True)
        self.setMovement(QListView.Movement.Static)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setLayoutMode(QListView.LayoutMode.Batched)
        self.setUniformItemSizes(False)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.setMouseTracking(True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        # 缺省不往外拖：云端的文件拖出去要先同步下载，拖的那一下界面会卡住。
        # 文件卡片由页面 `set_drag_source` 开：拖的是库里那几行的编号（`library_mime`），不是本机路径
        self._drag_provider = None
        self.setDragEnabled(False)
        # 收拖放：拖进来的文件由所在页面的事件过滤器处理（导进哪一单）
        self.setAcceptDrops(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        # 底色跟所在页面走（得到的正文区是白的，卡片是 #FCFCFC 一圈淡描边），视区自己不铺底
        self.setAutoFillBackground(False)
        self.viewport().setAutoFillBackground(False)
        self.setItemDelegate(CardDelegate(self))
        self.setModel(CardListModel(self))
        self._apply_geometry()

    # ---- 配置与尺寸 ----

    def _merged(self, cfg: dict) -> dict:
        """配置在下、覆盖在上（文件头第 8 条）。"""
        return {**cfg, **self._overrides}

    def set_overrides(self, *, max_columns=None, min_card_width=None) -> None:
        """这一张网格自己压过 `cards` 段的封顶 / 最小卡宽（首页的文件夹卡要比资源页大一号，
        2026-09-25）。传 None 的项不动；值照 `GRID_INT_LIMITS` 夹紧，读不成整数的不当覆盖。
        之后 `showEvent` 重读配置时仍合并进去，改 ui.yaml 不会把它冲掉。"""
        for key, value in (("max_columns", max_columns), ("min_card_width", min_card_width)):
            if value is None:
                continue
            number = _clamped_int(key, value)
            if number is not None:
                self._overrides[key] = number
        self._cfg = self._merged(grid_config())
        if self._apply_geometry():
            self.scheduleDelayedItemsLayout()
        self.viewport().update()

    def overrides(self) -> dict:
        return dict(self._overrides)

    def config(self) -> dict:
        return dict(self._cfg)

    def _available_width(self) -> int:
        """Qt 排版时实际用的宽度：视区最大宽度，**再扣掉竖滚动条那一条**（见文件头第 1 条）。

        与 `QListViewPrivate::prepareItemsLayout` 同一个算法：滚动条按需出现、又不是浮在内容上的
        那种时扣 `PM_ScrollBarExtent`（外加只画在内容外面的那圈边框）。
        """
        width = self.maximumViewportSize().width()
        style = self.style()
        bar = self.verticalScrollBar()
        overlap = style.pixelMetric(QStyle.PixelMetric.PM_ScrollView_ScrollBarOverlap, None, bar)
        if self.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded and not overlap:
            frame = 0
            if style.styleHint(QStyle.StyleHint.SH_ScrollView_FrameOnlyAroundContents, None, self):
                opt = QStyleOption()
                opt.initFrom(self)
                frame = style.pixelMetric(QStyle.PixelMetric.PM_DefaultFrameWidth, opt, self) * 2
            width -= style.pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent, None, bar) + frame
        return max(1, int(width))

    def _apply_geometry(self) -> bool:
        """按现在的宽度算每行几张、卡片多宽。变了返回 True。

        **Qt 的 `spacing` 在每张卡片两边各留一份**（实测 PySide6 6.11：第二张卡片的 x = 第一张
        + 卡宽 + 2×spacing，下一行的 y 同理；`QListModeViewBase::doStaticLayout` 里步长是
        `spacing + (宽 + spacing)`），所以 `setSpacing(间距 / 2)`，卡片之间看上去才是配置里那个间距。
        一行放得下 `cols` 张的条件是 `cols × (卡宽 + 间距) < 可用宽`，放不下第 `cols + 1` 张的条件是
        `(cols + 1) × (卡宽 + 间距) ≥ 可用宽`——卡宽取 `(可用宽 - 1) // cols - 间距` 两条同时成立，
        组头宽 = 整行卡片宽，它前后的卡片都会被挤到别的行。
        """
        cfg = self._cfg
        half = max(1, (T.px(cfg["gap"]) + 1) // 2)
        gap = 2 * half
        min_w = T.px(cfg["min_card_width"])
        vw = self._available_width()
        cols = max(1, min(int(cfg["max_columns"]), (vw - 1) // (min_w + gap)))
        card_w = max(1, (vw - 1) // cols - gap)
        row_w = cols * (card_w + gap) - gap
        # 卡片高度也算在「变了」里（P6 复核）：只改了配置里的卡片高度时宽度一格没变，原先就不重排，
        # 卡片变高了却还摆在老位置上、上下两排叠在一起（「改完即生效」成了假话）
        height = self.card_height()
        changed = (cols, card_w, row_w, half, height) != (
            self._cols, self._card_w, self._row_w, self.spacing(), getattr(self, "_laid_height", None))
        if changed:
            self._drop_card_cache()          # 卡片换了尺寸，旧尺寸的图用不上了
        self._cols, self._card_w, self._row_w = cols, card_w, row_w
        self._laid_height = height
        if self.spacing() != half:
            self.setSpacing(half)
        return changed

    def columns(self) -> int:
        return self._cols

    def card_width(self) -> int:
        return self._card_w

    def row_width(self) -> int:
        """一整行卡片的宽度（= 月份组头的宽度，这样它总是独占一行）。"""
        return self._row_w

    def card_height(self) -> int:
        key = "file_card_height" if self._kind == "file" else "folder_card_height"
        return T.px(self._cfg[key])

    # ---- 数据 ----

    def card_model(self):
        model = self.model()
        return model if isinstance(model, CardListModel) else None

    def set_items(self, items) -> bool:
        """换卡片（见 `CardListModel.set_items`）。模型不是 `CardListModel` 时什么都不做。"""
        model = self.card_model()
        return model.set_items(items) if model is not None else False

    def current_item(self):
        """当前那张卡片（组头不算）。"""
        index = self.currentIndex()
        item = index.data(ROLE_ITEM) if index.isValid() else None
        return item if isinstance(item, CardItem) and item.is_card else None

    def selected_rows(self) -> list:
        """选中的卡片的行号（按顺序，组头不算）。"""
        sm = self.selectionModel()
        model = self.card_model()
        if sm is None or model is None:
            return []
        rows = sorted({i.row() for i in sm.selectedIndexes()})
        out = []
        for n in rows:
            item = model.item(n)
            if item is not None and item.is_card:
                out.append(n)
        return out

    def selected_items(self) -> list:
        model = self.card_model()
        if model is None:
            return []
        return [model.item(n) for n in self.selected_rows()]

    def card_rect(self, key) -> QRect:
        """key 那张卡片在视区里的位置；没有返回空 QRect。"""
        model = self.card_model()
        row = model.row_of_key(key) if model is not None else -1
        if row < 0:
            return QRect()
        return self.visualRect(model.index(row, 0))

    def select_key(self, key, *, scroll: bool = True) -> bool:
        """选中 key 那张卡片并设为当前（其余的取消选中）；没有这张返回 False。

        `scroll=True` 时滚到它；刚换过一批卡片、分批排版还没排到它时，排到了再滚（文件头第 7 条）。"""
        model = self.card_model()
        row = model.row_of_key(key) if model is not None else -1
        sm = self.selectionModel()
        if row < 0 or sm is None:
            return False
        index = model.index(row, 0)
        sm.setCurrentIndex(index, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        if scroll:
            self.scrollTo(index)
        return True

    # ---- 滚到某一张（分批排版时等排到它，见文件头第 7 条） ----

    def scrollTo(self, index, hint=QAbstractItemView.ScrollHint.EnsureVisible) -> None:  # noqa: N802
        """滚到 `index` 那一张。Qt 自己也走这里（当前项变了、按 End……）。

        分批排版还没排到它（位置是空矩形）时记下来，排到了由 `updateGeometries` 再滚一次；
        之后再有一次滚动请求就顶掉这一个（人点了别的卡片，不能被拽回旧的那张）。
        """
        if index.isValid():
            if self.visualRect(index).isValid():
                self._pending_scroll = None
            else:
                self._pending_scroll = (QPersistentModelIndex(index), hint)
        super().scrollTo(index, hint)

    def updateGeometries(self) -> None:  # noqa: N802
        super().updateGeometries()
        self._apply_pending_scroll()

    def _apply_pending_scroll(self) -> None:
        pending = self._pending_scroll
        if pending is None or self._applying_scroll:
            return
        persistent, hint = pending
        model = self.model()
        if model is None or not persistent.isValid():
            self._pending_scroll = None
            return
        index = model.index(persistent.row(), persistent.column())
        self._applying_scroll = True     # 取位置可能触发排版、排版又会调回这里
        try:
            if not self.visualRect(index).isValid():
                return                   # 还没排到它，等下一批排完
            self._pending_scroll = None
            super().scrollTo(index, hint)
        finally:
            self._applying_scroll = False

    def _drop_card_cache(self) -> None:
        delegate = self.itemDelegate()
        clear = getattr(delegate, "clear_cache", None)
        if callable(clear):
            clear()

    def reset(self) -> None:
        """模型重置（`set_items` 换了一批卡片）：记着行号的那几样一并清掉（文件头第 7 条），
        画好的卡片图也扔掉（2026-10-04：上一批的图留着只是白占内存）。"""
        super().reset()
        self._drop_card_cache()
        self._pending_scroll = None
        self._drop_row = -1
        if self._hover_row >= 0:
            # 换了一批卡片：那一行已是另一张（或没了），交 -1 让页面收起它为那一张摆的东西
            self._hover_row = -1
            self.hovered.emit(-1)
        if self._more_hover >= 0 or self._action_hover >= 0:
            self._more_hover = -1
            self._action_hover = -1
            self.viewport().unsetCursor()

    # ---- 空态与拖放高亮 ----

    def set_empty_text(self, text: str) -> None:
        """一张卡片都没有时，视区正中写的那句话（「列不出订单：…」这类）。空串 = 什么都不写。"""
        self._empty_text = str(text or "")
        self.viewport().update()

    def showing_empty_text(self) -> bool:
        """此刻视区正中是不是写着那句空态的话（有话、且一张卡片都没有）。"""
        model = self.card_model()
        return bool(self._empty_text) and not (model is not None and model.has_cards())

    def set_drop_row(self, n: int) -> None:
        """拖文件经过第 n 张卡片时把它圈成虚线（-1 = 不圈）。组头不圈。"""
        model = self.card_model()
        item = model.item(n) if model is not None else None
        n = n if item is not None and item.is_card else -1
        if n == self._drop_row:
            return
        old, self._drop_row = self._drop_row, n
        for row in (old, n):
            if row >= 0 and model is not None:
                self.viewport().update(self.visualRect(model.index(row, 0)))

    def clear_drop(self) -> None:
        self.set_drop_row(-1)

    def drop_row(self) -> int:
        return self._drop_row

    def more_hover_row(self) -> int:
        """指针正停在哪张卡片的「···」上（-1 = 没有）。"""
        return self._more_hover

    def action_hover_row(self) -> int:
        """指针正停在哪张卡片右上角那颗键上（-1 = 没有）。"""
        return self._action_hover

    # ---- 键盘 ----

    def _is_card_row(self, n: int) -> bool:
        model = self.card_model()
        item = model.item(n) if model is not None else None
        return item is not None and item.is_card

    def _step(self, start: int, direction: int) -> int:
        """从 start 往 direction（±1）找下一张卡片；没有返回 -1。"""
        model = self.card_model()
        if model is None:
            return -1
        n = start + direction
        while 0 <= n < model.rowCount():
            if self._is_card_row(n):
                return n
            n += direction
        return -1

    def _vertical(self, current: int, direction: int) -> int:
        """上一行 / 下一行里横向离得最近的那张卡片（组头那一行自然跳过：它不是卡片）。"""
        model = self.card_model()
        cur = self.visualRect(model.index(current, 0))
        cx = cur.center().x()
        target_top = None
        best, best_dx = -1, None
        n = current + direction
        while 0 <= n < model.rowCount():
            if self._is_card_row(n):
                rect = self.visualRect(model.index(n, 0))
                if rect.isValid():
                    beyond = rect.top() > cur.bottom() if direction > 0 else rect.bottom() < cur.top()
                    if beyond:
                        if target_top is None:
                            target_top = rect.top()
                        elif rect.top() != target_top:
                            break
                        dx = abs(rect.center().x() - cx)
                        if best_dx is None or dx < best_dx:
                            best, best_dx = n, dx
            n += direction
        return best

    def focusInEvent(self, event) -> None:  # noqa: N802
        """焦点进来时**不**替人定一张「当前卡片」。

        Qt 的缺省做法是：没有当前项时，键盘焦点一进来就把第一项设成当前（不选中）。Tab 一下就在
        第一张上画出焦点环，而人什么都没点（当初资源页把「当前项变了」接成「换当前单」时这一下会
        悄悄换掉当前单；2026-09-28 起单击 / 方向键只改样子，这一条留着是为了不凭空冒出焦点环）。
        这里让那一步取不到项；之后按方向键仍会从第一张开始走（`moveCursor` 在没有当前项时给第一张）。
        """
        self._focus_entering = True
        try:
            super().focusInEvent(event)
        finally:
            self._focus_entering = False

    def moveCursor(self, action, modifiers):  # noqa: N802
        """方向键只在卡片之间走，组头一律跳过；Home / End 到第一张 / 最后一张卡片。"""
        if self._focus_entering:
            return QModelIndex()
        model = self.card_model()
        if model is None:
            return super().moveCursor(action, modifiers)
        cards = model.card_rows()
        if not cards:
            return QModelIndex()
        current = self.currentIndex()
        cur = current.row() if current.isValid() and self._is_card_row(current.row()) else -1
        A = QAbstractItemView.CursorAction
        if action == A.MoveHome:
            return model.index(cards[0], 0)
        if action == A.MoveEnd:
            return model.index(cards[-1], 0)
        if cur < 0:
            return model.index(cards[0], 0)
        if action in (A.MoveLeft, A.MovePrevious):
            n = self._step(cur, -1)
        elif action in (A.MoveRight, A.MoveNext):
            n = self._step(cur, 1)
        elif action in (A.MoveUp, A.MoveDown):
            n = self._vertical(cur, -1 if action == A.MoveUp else 1)
        else:
            index = super().moveCursor(action, modifiers)
            direction = -1 if action == A.MovePageUp else 1
            if not index.isValid():
                n = cards[0] if direction < 0 else cards[-1]
            elif self._is_card_row(index.row()):
                n = index.row()
            else:
                n = self._step(index.row(), direction)
                if n < 0:
                    n = self._step(index.row(), -direction)
        return model.index(n if n >= 0 else cur, 0)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            item = self.current_item()
            if item is not None:
                self.open_requested.emit(item)
                event.accept()
                return
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if key == Qt.Key.Key_Menu or (key == Qt.Key.Key_F10 and shift):
            self._menu_from_keyboard()
            event.accept()
            return
        super().keyPressEvent(event)

    def _menu_from_keyboard(self) -> None:
        index = self.currentIndex()
        if index.isValid() and self._is_card_row(index.row()):
            pos = self.visualRect(index).center()
        else:
            pos = self.viewport().rect().center()
        self.customContextMenuRequested.emit(pos)

    # ---- 往外拖（2026-10-07 用户「文件列表没法把文件直接拖出到任何界面」）----

    def set_drag_source(self, provider) -> None:
        """开往外拖：`provider(选中的 CardItem 列表) -> QMimeData | None`；给 None 关掉。

        mime 由页面造（网格不知道卡片背后是什么），返回 None 就不起拖。"""
        self._drag_provider = provider
        self.setDragEnabled(provider is not None)

    def startDrag(self, actions) -> None:  # noqa: N802 - Qt 命名
        """按住选中的卡片拖出去。不调 `super()`：缺省实现递的是模型自己的 mime，谁都不认。"""
        provider = getattr(self, "_drag_provider", None)
        items = self.selected_items() if provider is not None else []
        mime = provider(items) if items else None
        if mime is None:
            return
        drag = QDrag(self)
        drag.setMimeData(mime)
        index = self.currentIndex()
        if index.isValid() and self._is_card_row(index.row()):
            rect = self.visualRect(index)
            if not rect.isEmpty():
                try:
                    drag.setPixmap(self.viewport().grab(rect))
                except (AttributeError, RuntimeError):
                    pass
        drag.exec(Qt.DropAction.CopyAction, Qt.DropAction.CopyAction)

    # ---- 鼠标 ----

    def mousePressEvent(self, event) -> None:  # noqa: N802
        pos = event.position().toPoint()
        index = self.indexAt(pos)
        item = index.data(ROLE_ITEM) if index.isValid() else None
        if not isinstance(item, CardItem) or not item.is_card:
            # 空白处与组头：左键（不按 Ctrl / Shift）清掉选中，同资源管理器（见文件头第 3 条）。
            # 只清选中、不动当前那一格：之后按方向键从原来那张接着走。不交给 Qt——交给它就会从
            # 这里拉框选（起点是上一次的旧位置）
            self._blank_press = True
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            mods = event.modifiers() & (Qt.KeyboardModifier.ControlModifier
                                        | Qt.KeyboardModifier.ShiftModifier)
            sm = self.selectionModel()
            if event.button() == Qt.MouseButton.LeftButton and not mods and sm is not None \
                    and sm.hasSelection():
                sm.clearSelection()
            event.accept()
            return
        self._blank_press = False
        if event.button() == Qt.MouseButton.LeftButton:
            act = self.itemDelegate().action_rect(item, self.visualRect(index))
            if not act.isNull() and act.contains(pos):
                # 点在右上角那颗键上：选中这一张、交出去，不当成「点卡片」（不拉框、不起拖）
                sm = self.selectionModel()
                if sm is not None:
                    sm.setCurrentIndex(index, QItemSelectionModel.SelectionFlag.ClearAndSelect)
                self.setFocus(Qt.FocusReason.MouseFocusReason)
                event.accept()
                self.action_requested.emit(item)
                return
            more = self.itemDelegate().more_rect_for(item, self.visualRect(index))
            if more.contains(pos):
                sm = self.selectionModel()
                if sm is not None and not sm.isSelected(index):
                    sm.setCurrentIndex(index, QItemSelectionModel.SelectionFlag.ClearAndSelect)
                elif sm is not None:
                    sm.setCurrentIndex(index, QItemSelectionModel.SelectionFlag.NoUpdate)
                self.setFocus(Qt.FocusReason.MouseFocusReason)
                event.accept()
                self.customContextMenuRequested.emit(more.bottomLeft())
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        pos = event.position().toPoint()
        self._track_more(pos)
        if self._blank_press and event.buttons() != Qt.MouseButton.NoButton:
            # 在空白处按下后拖动：不拉框选（按下时就没交给 Qt，拉框的起点是上一次的旧位置）
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._blank_press:
            self._blank_press = False
            event.accept()
            return
        # 在卡片上按下、手一抖松在了卡片外面（空隙或组头）：Qt 会按「松开处没有东西」把选中清掉——
        # 按下那一刻点的是卡片，不是空白（P6 复核；2026-09-28 起点空白要清选中，但那是「按在空白上」）。
        # 没在拉框选时一律不交给 Qt
        pos = event.position().toPoint()
        index = self.indexAt(pos)
        on_card = index.isValid() and self._is_card_row(index.row())
        if not on_card and self.state() != QAbstractItemView.State.DragSelectingState:
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        pos = event.position().toPoint()
        index = self.indexAt(pos)
        item = index.data(ROLE_ITEM) if index.isValid() else None
        if not isinstance(item, CardItem) or not item.is_card:
            event.accept()
            return
        if self.itemDelegate().more_rect_for(item, self.visualRect(index)).contains(pos):
            event.accept()                 # 在「···」上连点两下不算「打开」
            return
        if self.itemDelegate().action_rect(item, self.visualRect(index)).contains(pos):
            event.accept()                 # 在右上角那颗键上连点两下也不算「打开」
            return
        super().mouseDoubleClickEvent(event)
        self.open_requested.emit(item)

    def forget_hover(self) -> None:
        """页面为指针底下那一张摆的东西收起来了（项目时间线）：忘掉记着的那一张，指针再一动照常发 `hovered`。"""
        self._hover_row = -1

    def _track_hover(self, pos) -> None:
        """指针底下那一张换了就发 `hovered`（组头、空白、离开网格都是 -1）。"""
        row = -1
        if pos is not None:
            index = self.indexAt(pos)
            if index.isValid() and self._is_card_row(index.row()):
                row = index.row()
        if row != self._hover_row:
            self._hover_row = row
            self.hovered.emit(row)

    def _track_more(self, pos) -> None:
        """指针停在哪张卡片的「···」上、哪张卡片右上角那颗键上：换了才重画那几张、换光标。"""
        self._track_hover(pos)
        row, act = -1, -1
        if pos is not None:
            index = self.indexAt(pos)
            if index.isValid() and self._is_card_row(index.row()):
                rect = self.visualRect(index)
                if self.itemDelegate().more_rect_for(index.data(ROLE_ITEM), rect).contains(pos):
                    row = index.row()
                elif self.itemDelegate().action_rect(index.data(ROLE_ITEM), rect).contains(pos):
                    act = index.row()
        if row == self._more_hover and act == self._action_hover:
            return
        changed = {self._more_hover, row, self._action_hover, act} - {-1}
        self._more_hover, self._action_hover = row, act
        model = self.card_model()
        for n in changed:
            if model is not None:
                self.viewport().update(self.visualRect(model.index(n, 0)))
        if row >= 0 or act >= 0:
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.viewport().unsetCursor()

    def viewportEvent(self, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Leave:
            self._track_more(None)
        return super().viewportEvent(event)

    # ---- 尺寸、主题、空态 ----

    def resizeEvent(self, event) -> None:  # noqa: N802
        changed = self._apply_geometry()
        super().resizeEvent(event)
        if changed:
            self.scheduleDelayedItemsLayout()

    def showEvent(self, event) -> None:  # noqa: N802
        # 每次露出来重读一遍配置（改完即生效）；只在露出来时读，不在每次改尺寸时读（那是白花的 IO）。
        # 覆盖项合并在上面：不合并，首页那张网格每露出来一次就退回资源页的六张
        cfg = self._merged(grid_config())
        if cfg != self._cfg:
            self._cfg = cfg
        if self._apply_geometry():
            self.scheduleDelayedItemsLayout()
        super().showEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802
        # 藏起来（切到别的页、最小化）就把画好的卡片图扔掉：四张网格各能攒到 8～64 MB，
        # 人在别的页干活时那些图谁也看不见。再露出来时第一遍照常现画、顺手记上。
        self._drop_card_cache()
        super().hideEvent(event)

    def changeEvent(self, event) -> None:  # noqa: N802
        kind = event.type()
        if kind in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange, QEvent.Type.FontChange):
            # 换主题 / 换字号：颜色本来就是画的时候现取的，重画一遍就跟上；字号变了卡片尺寸也要重算。
            # 画好的卡片图一并扔掉（钥匙里本来就有主题与字号，这里扔是不让旧图白占着内存）
            self._drop_card_cache()
            if self._apply_geometry():
                self.scheduleDelayedItemsLayout()
            self.viewport().update()
        super().changeEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if not self.showing_empty_text():
            return
        painter = QPainter(self.viewport())
        try:
            font = QFont(self.font())
            font.setPixelSize(max(8, T.px(15)))
            painter.setFont(font)
            painter.setPen(_color("text.hint"))
            box = self.viewport().rect().adjusted(T.px(24), T.px(24), -T.px(24), -T.px(24))
            painter.drawText(box, _WRAP_CENTER, self._empty_text)
        finally:
            painter.end()
