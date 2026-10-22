"""计算明细树：报价页右边那一栏「计算明细」（2026-10-21 独立报价功能）。

用户给的样子在 `docs/明言大脑电脑版ui设计/报价界面.png`：右栏头上是单号与总价（那一行归页面），下面一棵可以
收放的「计算明细」——每一行是一张圆角浅色卡片：一枚画出来的折线箭头、节点的**名字**、名字后面紧跟一段小灰字的
**公式**（放不下就折行）、最右边是**值**，单位用小一号的字（`166.75 元`、`120 元/小时`）；子节点往右缩进。

喂进来的是 `bll.quote_core.view_of(ledger, view, role=…)` 交出来的嵌套 dict（看法裁剪在 bll 那一处做完，
这里**一个字段都不自己裁**）：每个节点有 key / name / kind / unit / value（原值字符串或 None）/ text（排好的值）/
missing（算不出的原因）/ status / children；销售版与内部核算另有 formula / shown / source / editable / default /
floor / overridden / flags / note / residual。客户版没有公式与来源，公式那一格就空着。

**画法**（一行一张卡片，全由 `_Delegate` 画，`drawRow` 整个接过来——不让 Qt 的样式再画一层选中底与分支线）：
- 名字：深度 0、1 加粗；公式接在名字最后一行的后面，放不下就从下一行起折（`QTextLayout` 逐行给宽度）；
- 公式那一格：销售版 / 内部核算优先摆 `shown`（代了数的式子），末尾那段「= 本行的值」与右边的值重复，去掉；
  `shown` 只是把值再说一遍（参数叶子、输入叶子）就摆 `formula`（参数叶子那里是出处），都没有时输入叶子摆它的
  来历 `status`（原件 / 图纸 / 人填）。客户版一个字不摆；
- 算不出的节点：右边不写值，公式那一格换成 `missing` 原文，用出错色；
- 值：右对齐，数字逐位等宽（自己按最宽的数字定格子画，不靠字体的 tnum——Qt5 没有那个接口），单位小一号；
  能在本单改的（`editable`）用强调色，低于底价的（flags 里有 below_floor）用出错色；
- 名字与公式下面一行小字是**数据**（铁律 12 放行的那一类，不是提示）：节点的 `note`（小计那一行是玻璃配置）、
  本单改过的写「原值 X」、低于底价的写「底价 X」、有尾差的写「尾差 X」；
- 有子节点的卡片铺强调色的淡底（`accent.soft`），叶子铺 `bg.card`，叶子前面是一小段横线（画的，不是字符——
  铁律 5 管文字不管界面元素）。颜色一律画的那一刻按 token 现取（`T.token`），换主题不留旧色。

**收放状态按路径记**：同一个 key 在一棵树里会出现好几次（这是一张有向无环图，`item:1:width` 同时挂在单片面积
与每片周长底下），只按 key 记，收起一处就收起全部。路径 = 从根到这一格的 key 连起来（同一个父节点下同一个 key
出现两次的，第二个起加 `#2`）。每次 `set_view` 重建模型：见过的路径照记下的开 / 收，没见过的照缺省——根与它的
直接子节点展开，再往下收着（第一次画出来就是这个样子）。当前行与滚动位置也按路径还原（每改一格页面都会重画一次）。

**改值**：`editable` 的节点双击、F2、回车都开一个 QLineEdit（摆在值那一块），填的是原值字符串；回车 / 失焦提交，
只去掉首尾空白、不验数（页面验），跟原值一样就不发。`value_edited(key, text)` **排到下一拍才发**：页面收到就会
`set_view` 重建模型，那时编辑器还在提交的半路上，当场清模型等于把正在关的编辑器连同它的索引一起拆掉。
Tab 不跳到下一格去开编辑器（重画之后那一格就不是它了），当回车用。

**右键**：改这一格（只对能改的）、恢复原值（只对本单改过的，发 `value_reset(key)`）、复制（名字 + 两个空格 + 值
与单位，算不出的复制原因）。只有名字，不带说明（铁律 12）。键盘的菜单键 / Shift+F10 弹在当前行上。

信号：`value_edited(str, str)`、`value_reset(str)`、`node_selected(str)`（当前行换了；重画还原到同一行不发）。
对外方法只有 `set_view(view)`；测试要看的私有状态从 `tests/test_formula_tree_offscreen.py` 里直接取（不在类上开
只给测试用的公开方法，`tests/test_no_test_only_api.py` 盯着）。

宽度：排版宽度按「控件宽 − 边框 − 竖滚动条宽」算，**不看滚动条此刻露没露**——露没露会改宽度、宽度又改行高、
行高又决定露不露，按露出来算就不会来回跳。没有横向滚动，长字一律折行，不截断、不挂悬停。

Win7：只用 Qt5.15 与 Qt6 都有的 API（PySide2 5.15.2.1 上逐个枚举与 `drawRow` / `state` / `QTextLayout` 核过）；
菜单 `exec` 走 packaging/win7 垫片补的真函数；`QTimer.singleShot` 用两参数写法。
"""

from __future__ import annotations

from collections import Counter
from decimal import Decimal, InvalidOperation

from PySide6.QtCore import QEvent, QLineF, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QFont,
    QFontMetricsF,
    QPainter,
    QPen,
    QStandardItem,
    QStandardItemModel,
    QTextLayout,
    QTextOption,
)
from PySide6.QtWidgets import (
    QAbstractItemDelegate,
    QAbstractItemView,
    QApplication,
    QFrame,
    QLineEdit,
    QMenu,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTreeView,
)

from bll.widgets import theme as _theme
from bll.widgets.theme import RADIUS, T
from ui.widgets.arrow_marks import paint_chevron

#: 每一格记着自己的路径（找节点用）、深度、有没有子节点
ROLE_PATH = Qt.ItemDataRole.UserRole + 0x21
ROLE_DEPTH = Qt.ItemDataRole.UserRole + 0x22
ROLE_KIDS = Qt.ItemDataRole.UserRole + 0x23

#: 尺寸（缩放前，一律走 T.px）
INDENT = 12          # 每深一层往右缩多少
ROW_GAP = 6          # 两张卡片之间的竖向空隙
PAD_X = 10           # 卡片里左右留白
PAD_Y = 8            # 卡片里上下留白
CHEVRON_W = 14       # 箭头那一格的宽
GAP = 6              # 箭头与名字、名字与公式之间
VALUE_GAP = 12       # 字与右边的值之间
MIN_CARD_H = 36      # 卡片最矮（编辑器要摆得下）
MIN_TEXT_W = 60      # 字那一栏最窄
MIN_TAIL_W = 56      # 名字最后一行后面剩下不到这么宽，公式就从下一行起
EDITOR_MIN_W = 120   # 编辑框最窄

#: 几种字的像素（缩放前）
NAME_PX = 15
FORMULA_PX = 13
VALUE_PX = 15
UNIT_PX = 12
META_PX = 12

#: 公式那一格写什么、用什么色
_SLOT_PLAIN = "plain"
_SLOT_ERROR = "error"


def _color(token: str) -> QColor:
    """按 token 现取当前主题色；配错 token 退一个中性灰，不抛（同 line_icons.token_color）。"""
    try:
        return QColor(T.token(token))
    except (KeyError, AttributeError):
        return QColor("#8b94a6")


def _join(parent: str, seg: str) -> str:
    return seg if not parent else parent + "\n" + seg


def _norm(text: str) -> str:
    """比「是不是同一个数」用：去掉千分位逗号与空白。"""
    return "".join(str(text or "").replace(",", "").split())


def _places_of(text: str) -> int | None:
    """「12,312.00」这种排好的数有几位小数；不是数回 None。"""
    raw = _norm(text)
    if not raw:
        return None
    try:
        Decimal(raw)
    except (InvalidOperation, ValueError):
        return None
    return len(raw.split(".", 1)[1]) if "." in raw else 0


def _number(raw, like: str = "") -> str:
    """把原值字符串（「285.0」「-0.01」）照 `like`（这一行排好的值）的小数位与千分位写；认不出照原样。"""
    if raw is None:
        return ""
    text = str(raw).strip()
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError):
        return text
    places = _places_of(like)
    if places is None:
        exponent = value.as_tuple().exponent
        places = -exponent if isinstance(exponent, int) and exponent < 0 else 0
    try:
        return f"{value:,.{places}f}"
    except (ValueError, InvalidOperation):
        return text


def formula_slot(node: dict) -> tuple[str, str]:
    """公式那一格摆什么、用哪种色：(文字, plain / error)。判据只在这一处，画与量高都调它。"""
    if node.get("value") is None and node.get("missing"):
        return str(node.get("missing") or ""), _SLOT_ERROR
    if "formula" not in node and "shown" not in node:
        return "", _SLOT_PLAIN                     # 客户版：不给公式与来源
    own = f"{node.get('text') or ''} {node.get('unit') or ''}".strip()
    shown = str(node.get("shown") or "").strip()
    if shown and own:
        head, sep, tail = shown.rpartition(" = ")
        if sep and _norm(tail) == _norm(own):
            shown = head.strip()                   # 「… = 12,312.00 元」与右边的值重复
        elif _norm(shown) == _norm(own):
            shown = ""                             # 只是把值再说一遍
    text = shown or str(node.get("formula") or "").strip()
    if not text and node.get("kind") == "input":
        text = str(node.get("status") or "").strip()
    return text, _SLOT_PLAIN


def meta_line(node: dict) -> str:
    """名字与公式下面那一行小字（数据）：备注、原值、底价、尾差。"""
    unit = str(node.get("unit") or "").strip()
    like = str(node.get("text") or "")
    parts = []
    note = str(node.get("note") or "").strip()
    if note:
        parts.append(note)
    flags = node.get("flags") or []
    if (node.get("overridden") or "overridden" in flags) and node.get("default") is not None:
        parts.append(f"原值 {_number(node.get('default'), like)} {unit}".strip())
    if "below_floor" in flags and node.get("floor") is not None:
        parts.append(f"底价 {_number(node.get('floor'), like)} {unit}".strip())
    if node.get("residual") not in (None, ""):
        parts.append(f"尾差 {_number(node.get('residual'), like)} {unit}".strip())
    return "  ".join(parts)


def _lay(text: str, font: QFont, first_x: float, first_w: float, rest_x: float, rest_w: float,
         y0: float) -> tuple[QTextLayout, float]:
    """排一段会折行的字：第一行从 (first_x, y0) 起、宽 first_w，往下各行从 rest_x 起、宽 rest_w。回 (排好的, 底边)。"""
    layout = QTextLayout(text, font)
    option = QTextOption()
    option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    layout.setTextOption(option)
    layout.beginLayout()
    y = y0
    first = True
    while True:
        line = layout.createLine()
        if not line.isValid():
            break
        line.setLineWidth(max(1.0, first_w if first else rest_w))
        line.setPosition(QPointF(first_x if first else rest_x, y))
        y += line.height()
        first = False
    layout.endLayout()
    return layout, y


def _digit_cell(fm: QFontMetricsF) -> float:
    return max(fm.horizontalAdvance(d) for d in "0123456789")


def _tab_width(fm: QFontMetricsF, text: str) -> float:
    """数字逐位等宽时这一串有多宽。"""
    cell = _digit_cell(fm)
    return sum(cell if ch.isdigit() else fm.horizontalAdvance(ch) for ch in text)


def _draw_tab(painter: QPainter, fm: QFontMetricsF, x: float, baseline: float, text: str) -> None:
    """数字逐位等宽地画：每个数字摆在同样宽的格子正中，别的字照原宽。"""
    cell = _digit_cell(fm)
    for ch in text:
        adv = fm.horizontalAdvance(ch)
        if ch.isdigit():
            painter.drawText(QPointF(x + (cell - adv) / 2.0, baseline), ch)
            x += cell
        else:
            painter.drawText(QPointF(x, baseline), ch)
            x += adv


class _Geo:
    """一行算好的位置（以这一行左上角为原点）。"""

    __slots__ = ("height", "card", "chevron", "name", "formula", "formula_text", "formula_kind",
                 "meta", "meta_text", "value_text", "unit_text", "value_right", "value_w", "inner_right")

    def __init__(self) -> None:
        self.height = 0
        self.card = QRect()
        self.chevron = QRectF()
        self.name: QTextLayout | None = None
        self.formula: QTextLayout | None = None
        self.formula_text = ""
        self.formula_kind = _SLOT_PLAIN
        self.meta: QTextLayout | None = None
        self.meta_text = ""
        self.value_text = ""
        self.unit_text = ""
        self.value_right = 0.0
        self.value_w = 0.0
        self.inner_right = 0.0


class _Delegate(QStyledItemDelegate):
    """一行一张卡片的画法、量高与编辑器。父对象是那棵 `FormulaTree`。"""

    #: 编辑器提交了：(路径, 去掉首尾空白的字)。由树转成 `value_edited`。
    committed = Signal(str, str)

    def __init__(self, view: "FormulaTree") -> None:
        super().__init__(view)
        self._view = view
        self._geos: dict = {}
        self._font_key = None
        self._fonts: dict = {}
        self._metrics: dict = {}

    # ---------------------------------------------------------------- 缓存

    def _forget(self) -> None:
        self._geos.clear()
        self._font_key = None

    def _font_set(self) -> dict:
        key = (self._view.font().key(), _theme.font_scale())
        if key != self._font_key:
            base = self._view.font()

            def make(px: int, bold: bool = False) -> QFont:
                f = QFont(base)
                f.setPixelSize(max(8, T.px(px)))
                f.setBold(bold)
                return f

            self._fonts = {
                "name": make(NAME_PX), "name_bold": make(NAME_PX, True),
                "formula": make(FORMULA_PX), "value": make(VALUE_PX), "value_bold": make(VALUE_PX, True),
                "unit": make(UNIT_PX), "meta": make(META_PX),
            }
            self._metrics = {k: QFontMetricsF(f) for k, f in self._fonts.items()}
            self._font_key = key
            self._geos.clear()
        return self._fonts

    # ---------------------------------------------------------------- 量

    def _geometry(self, path: str, node: dict, depth: int, kids: bool) -> _Geo:
        fonts = self._font_set()
        width = self._view._text_width()
        key = (path, width)
        geo = self._geos.get(key)
        if geo is not None:
            return geo
        m = self._metrics
        geo = _Geo()
        margin_y = T.px(ROW_GAP) / 2.0
        pad_x, pad_y = T.px(PAD_X), T.px(PAD_Y)
        left = T.px(4) + depth * T.px(INDENT)
        right = max(left + T.px(MIN_TEXT_W) * 2, width - T.px(4))
        inner_left = left + pad_x
        inner_right = right - pad_x
        text_left = inner_left + T.px(CHEVRON_W) + T.px(GAP)

        strong = depth <= 1
        vfm = m["value_bold" if strong else "value"]
        ufm = m["unit"]
        geo.value_text = str(node.get("text") or "") if node.get("value") is not None else ""
        geo.unit_text = str(node.get("unit") or "").strip() if geo.value_text else ""
        value_w = 0.0
        if geo.value_text:
            value_w = _tab_width(vfm, geo.value_text)
            if geo.unit_text:
                value_w += T.px(3) + ufm.horizontalAdvance(geo.unit_text)
        geo.value_w = value_w
        geo.value_right = inner_right
        geo.inner_right = inner_right
        text_right = inner_right - (value_w + T.px(VALUE_GAP) if value_w else 0)
        text_w = max(float(T.px(MIN_TEXT_W)), text_right - text_left)

        top = margin_y + pad_y
        name = str(node.get("name") or "")
        name_font = fonts["name_bold" if strong else "name"]
        geo.name, bottom = _lay(name, name_font, text_left, text_w, text_left, text_w, top)

        slot, kind = formula_slot(node)
        geo.formula_text, geo.formula_kind = slot, kind
        if slot:
            ffm = m["formula"]
            last = geo.name.lineAt(geo.name.lineCount() - 1) if geo.name.lineCount() else None
            if last is not None:
                tail_x = last.x() + last.naturalTextWidth() + T.px(GAP)
                tail_w = text_left + text_w - tail_x
            else:
                tail_x, tail_w = text_left, text_w
            if last is not None and tail_w >= T.px(MIN_TAIL_W):
                nfm = m["name_bold" if strong else "name"]
                y0 = last.y() + nfm.ascent() - ffm.ascent()     # 与名字同一条基线
                geo.formula, fbottom = _lay(slot, fonts["formula"], tail_x, tail_w, text_left, text_w, y0)
            else:
                geo.formula, fbottom = _lay(slot, fonts["formula"], text_left, text_w, text_left, text_w,
                                            bottom + T.px(2))
            bottom = max(bottom, fbottom)

        geo.meta_text = meta_line(node)
        if geo.meta_text:
            geo.meta, bottom = _lay(geo.meta_text, fonts["meta"], text_left, text_w, text_left, text_w,
                                    bottom + T.px(2))

        content_h = max(bottom - top, vfm.height() if value_w else 0.0)
        card_h = max(float(T.px(MIN_CARD_H)), content_h + 2 * pad_y)
        geo.card = QRect(int(left), int(round(margin_y)), int(right - left), int(round(card_h)))
        geo.height = int(round(card_h + 2 * margin_y))
        cy = geo.card.top() + geo.card.height() / 2.0
        geo.chevron = QRectF(inner_left, cy - T.px(CHEVRON_W) / 2.0, T.px(CHEVRON_W), T.px(CHEVRON_W))
        self._geos[key] = geo
        return geo

    def _row(self, index):
        view = self._view
        path = index.data(ROLE_PATH)
        node = view._nodes.get(path) if path is not None else None
        depth = int(index.data(ROLE_DEPTH) or 0)
        kids = bool(index.data(ROLE_KIDS))
        return path, node, depth, kids

    def sizeHint(self, option, index) -> QSize:  # noqa: N802, ARG002
        path, node, depth, kids = self._row(index)
        if node is None:
            return QSize(self._view._text_width(), T.px(MIN_CARD_H))
        return QSize(self._view._text_width(), self._geometry(path, node, depth, kids).height)

    # ---------------------------------------------------------------- 画

    def paint(self, painter: QPainter, option, index) -> None:
        path, node, depth, kids = self._row(index)
        if node is None:
            return
        view = self._view
        geo = self._geometry(path, node, depth, kids)
        selected = view.selectionModel() is not None and view.selectionModel().isSelected(index)
        hover = path == view._hover_path
        flags = node.get("flags") or []
        painter.save()
        try:
            painter.translate(QPointF(option.rect.left(), option.rect.top()))
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

            fill = _color("accent.soft" if kids else "bg.card")
            if hover:
                fill = fill.lighter(122) if _theme.current_mode() == "dark" else fill.darker(104)
            radius = float(T.px(RADIUS["card"]))
            if selected:
                pen = QPen(_color("accent.primary"))
                pen.setWidthF(max(1.5, 1.5 * _theme.font_scale()))
            else:
                pen = QPen(_color("border.subtle"))
                pen.setWidthF(1.0)
            painter.setPen(pen)
            painter.setBrush(fill)
            painter.drawRoundedRect(QRectF(geo.card).adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)

            if kids:
                box = geo.chevron
                cx, cy = box.center().x(), box.center().y()
                long_side, short_side = T.px(9), T.px(5)
                if view.isExpanded(index):
                    mark = QRectF(cx - long_side / 2.0, cy - short_side / 2.0, long_side, short_side)
                    direction = "down"
                else:
                    mark = QRectF(cx - short_side / 2.0, cy - long_side / 2.0, short_side, long_side)
                    direction = "right"
                paint_chevron(painter, mark, direction, _color("text.hint"), max(1.2, 1.5 * _theme.font_scale()))
            else:
                dash = QPen(_color("border.ctrl"))
                dash.setWidthF(max(1.2, 1.4 * _theme.font_scale()))
                dash.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(dash)
                cy = geo.chevron.center().y()
                painter.drawLine(QLineF(geo.chevron.left() + T.px(2), cy, geo.chevron.right() - T.px(2), cy))

            origin = QPointF(0, 0)
            if geo.name is not None:
                painter.setPen(_color("text.primary"))
                geo.name.draw(painter, origin)
            if geo.formula is not None:
                painter.setPen(_color("state.error" if geo.formula_kind == _SLOT_ERROR else "text.hint"))
                geo.formula.draw(painter, origin)
            if geo.meta is not None:
                painter.setPen(_color("text.hint"))
                geo.meta.draw(painter, origin)

            if geo.value_text:
                strong = depth <= 1
                vfont = self._fonts["value_bold" if strong else "value"]
                vfm = self._metrics["value_bold" if strong else "value"]
                ufm = self._metrics["unit"]
                cy = geo.card.top() + geo.card.height() / 2.0
                baseline = cy + (vfm.ascent() - vfm.descent()) / 2.0
                x_end = geo.value_right
                if geo.unit_text:
                    unit_w = ufm.horizontalAdvance(geo.unit_text)
                    painter.setFont(self._fonts["unit"])
                    painter.setPen(_color("text.hint"))
                    painter.drawText(QPointF(x_end - unit_w, baseline), geo.unit_text)
                    x_end -= unit_w + T.px(3)
                if "below_floor" in flags:
                    token = "state.error"
                elif node.get("editable"):
                    token = "accent.primary"
                else:
                    token = "text.primary"
                painter.setFont(vfont)
                painter.setPen(_color(token))
                _draw_tab(painter, vfm, x_end - _tab_width(vfm, geo.value_text), baseline, geo.value_text)
        finally:
            painter.restore()

    # ---------------------------------------------------------------- 改值

    def createEditor(self, parent, option, index):  # noqa: N802, ARG002
        editor = QLineEdit(parent)
        editor.setObjectName("formulaTreeEditor")
        editor.setFrame(True)
        return editor

    def setEditorData(self, editor, index) -> None:  # noqa: N802
        _path, node, _depth, _kids = self._row(index)
        raw = "" if node is None or node.get("value") is None else str(node.get("value"))
        editor.setText(raw)
        editor.selectAll()

    def setModelData(self, editor, model, index) -> None:  # noqa: N802, ARG002
        """不往模型里写：交给页面验、重算、重画。跟原值一样就当没改。"""
        path, node, _depth, _kids = self._row(index)
        if node is None or path is None:
            return
        text = editor.text().strip()
        raw = "" if node.get("value") is None else str(node.get("value")).strip()
        if text == raw:
            return
        self.committed.emit(str(path), text)

    def updateEditorGeometry(self, editor, option, index) -> None:  # noqa: N802
        path, node, depth, kids = self._row(index)
        if node is None:
            super().updateEditorGeometry(editor, option, index)
            return
        geo = self._geometry(path, node, depth, kids)
        h = min(max(editor.sizeHint().height(), T.px(28)), geo.card.height())
        w = max(geo.value_w + T.px(16), float(T.px(EDITOR_MIN_W)))
        w = min(w, geo.card.width() - 2 * T.px(PAD_X))
        top = option.rect.top() + geo.card.top() + (geo.card.height() - h) // 2
        right = option.rect.left() + geo.inner_right + T.px(4)
        editor.setGeometry(QRect(int(right - w), int(top), int(w), int(h)))

    def eventFilter(self, editor, event) -> bool:  # noqa: N802
        """Tab / Shift+Tab 当回车：提交、关掉，不跳到下一格开编辑器（重画之后那一格就不是它了）。"""
        if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            self.commitData.emit(editor)
            self.closeEditor.emit(editor, QAbstractItemDelegate.EndEditHint.NoHint)
            return True
        return super().eventFilter(editor, event)


class FormulaTree(QTreeView):
    """计算明细树。喂 `set_view(view_of(...))`；改值、恢复原值、选中行都走信号。"""

    value_edited = Signal(str, str)
    value_reset = Signal(str)
    node_selected = Signal(str)

    def __init__(self, parent=None) -> None:
        # 先把自己的状态放好：下面的 setModel / 抛光会发事件、走到 changeEvent 与 resizeEvent
        self._nodes: dict = {}
        self._items: dict = {}
        self._expanded: dict = {}
        self._hover_path = None
        self._rebuilding = False
        self._laid_width = -1
        self._relayout_queued = False
        self._pending_edits: list = []
        super().__init__(parent)
        self.setObjectName("formulaTree")
        self._delegate = _Delegate(self)
        self._delegate.committed.connect(self._on_committed)
        self.setItemDelegate(self._delegate)
        self._model = QStandardItemModel(self)
        self.setModel(self._model)
        self.setHeaderHidden(True)
        self.setRootIsDecorated(False)
        self.setIndentation(0)
        self.setUniformRowHeights(False)
        self.setItemsExpandable(True)
        self.setExpandsOnDoubleClick(True)
        self.setAnimated(False)
        self.setAllColumnsShowFocus(True)
        self.setWordWrap(True)
        self.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                             | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.selectionModel().currentChanged.connect(self._on_current_changed)
        self.expanded.connect(self._on_expanded)
        self.collapsed.connect(self._on_collapsed)

    # ---------------------------------------------------------------- 喂数据

    def set_view(self, view) -> None:
        """按 `view_of(...)` 交来的整份（或直接一棵树）重建；收放、当前行、滚动位置按路径还原。"""
        tree = view.get("tree") if isinstance(view, dict) and "tree" in view else view
        before = self._current_path()
        before_key = self._key_of(before)
        scroll = self.verticalScrollBar().value()
        self._rebuilding = True
        try:
            self._model.clear()
            self._nodes.clear()
            self._items.clear()
            self._delegate._forget()
            self._hover_path = None
            if isinstance(tree, dict) and tree:
                rows: list = []
                root = self._build(tree, "", str(tree.get("key") or ""), 0, rows)
                self._model.appendRow(root)
                for path, item, depth, kids in rows:
                    if not kids:
                        continue
                    want = self._expanded.get(path)
                    if want is None:
                        want = depth <= 1
                        self._expanded[path] = want
                    self.setExpanded(item.index(), bool(want))
            self._laid_width = self._text_width()
            self.doItemsLayout()
            item = self._items.get(before) if before else None
            if item is not None:
                # 还原当前行时关掉自动滚动：QTreeView.scrollTo 会把收着的祖先一层层展开，
                # 人收起来的那一枝重画一次就被撑开了
                auto = self.hasAutoScroll()
                self.setAutoScroll(False)
                try:
                    self.setCurrentIndex(item.index())
                finally:
                    self.setAutoScroll(auto)
            self.verticalScrollBar().setValue(scroll)
        finally:
            self._rebuilding = False
        after_key = self._key_of(self._current_path())
        if after_key != before_key:
            self.node_selected.emit(after_key)
        self.viewport().update()

    def _build(self, node: dict, parent: str, seg: str, depth: int, rows: list) -> QStandardItem:
        path = _join(parent, seg)
        kids = [c for c in (node.get("children") or []) if isinstance(c, dict)]
        item = QStandardItem(str(node.get("name") or ""))
        item.setEditable(bool(node.get("editable")))
        item.setData(path, ROLE_PATH)
        item.setData(depth, ROLE_DEPTH)
        item.setData(bool(kids), ROLE_KIDS)
        self._nodes[path] = {k: v for k, v in node.items() if k != "children"}
        self._items[path] = item
        rows.append((path, item, depth, bool(kids)))
        count = Counter(str(c.get("key") or "") for c in kids)
        seen: Counter = Counter()
        for child in kids:
            key = str(child.get("key") or "")
            seen[key] += 1
            child_seg = key if count[key] == 1 else f"{key}#{seen[key]}"
            item.appendRow(self._build(child, path, child_seg, depth + 1, rows))
        return item

    # ---------------------------------------------------------------- 小工具

    def _text_width(self) -> int:
        """排版宽度：控件宽 − 边框 − 竖滚动条宽（不看滚动条露没露，见文件头）。"""
        bar = self.verticalScrollBar().sizeHint().width()
        return max(T.px(160), self.width() - 2 * self.frameWidth() - bar)

    def _path_of(self, index) -> str:
        if index is None or not index.isValid():
            return ""
        return str(index.data(ROLE_PATH) or "")

    def _current_path(self) -> str:
        return self._path_of(self.currentIndex())

    def _key_of(self, path: str) -> str:
        node = self._nodes.get(path) if path else None
        return str(node.get("key") or "") if node else ""

    def _index_of(self, path: str):
        item = self._items.get(path)
        return item.index() if item is not None else None

    def _on_chevron(self, index, pos) -> bool:
        """`pos`（视口坐标）是不是点在这一行的箭头那一块上（只对有子节点的行）。"""
        if not index.isValid() or not index.data(ROLE_KIDS):
            return False
        path = self._path_of(index)
        node = self._nodes.get(path)
        if node is None:
            return False
        geo = self._delegate._geometry(path, node, int(index.data(ROLE_DEPTH) or 0), True)
        top = self.visualRect(index).top()
        card = geo.card
        hit = QRect(card.left(), top + card.top(),
                    int(geo.chevron.right() - card.left()) + T.px(GAP), card.height())
        return hit.contains(pos)

    def _toggle(self, path: str) -> None:
        index = self._index_of(path)
        if index is not None and index.isValid() and index.data(ROLE_KIDS):
            self.setExpanded(index, not self.isExpanded(index))

    # ---------------------------------------------------------------- 信号

    def _on_expanded(self, index) -> None:
        path = self._path_of(index)
        if path:
            self._expanded[path] = True

    def _on_collapsed(self, index) -> None:
        path = self._path_of(index)
        if path:
            self._expanded[path] = False

    def _on_current_changed(self, current, previous) -> None:  # noqa: ARG002
        if self._rebuilding:
            return
        self.node_selected.emit(self._key_of(self._path_of(current)))

    def _on_committed(self, path: str, text: str) -> None:
        """排到下一拍再发（见文件头：页面一收到就重建模型，编辑器这时还在提交的半路上）。"""
        key = self._key_of(path)
        if not key:
            return
        self._pending_edits.append((key, text))
        QTimer.singleShot(0, self._flush_edits)

    def _flush_edits(self) -> None:
        pending, self._pending_edits = self._pending_edits, []
        for key, text in pending:
            try:
                self.value_edited.emit(key, text)
            except RuntimeError:          # 树已经拆了
                return

    # ---------------------------------------------------------------- 右键

    def _menu_for(self, index):
        """这一行的右键菜单（没有这一行回 None）。只有名字，不带说明（铁律 12）。"""
        path = self._path_of(index)
        node = self._nodes.get(path)
        if node is None:
            return None
        menu = QMenu(self)
        if node.get("editable"):
            edit = menu.addAction("改这一格")
            edit.triggered.connect(lambda _c=False, p=path: self._edit_path(p))
        flags = node.get("flags") or []
        if node.get("editable") and (node.get("overridden") or "overridden" in flags):
            reset = menu.addAction("恢复原值")
            reset.triggered.connect(lambda _c=False, k=str(node.get("key") or ""): self.value_reset.emit(k))
        copy = menu.addAction("复制")
        copy.triggered.connect(lambda _c=False, p=path: self._copy_path(p))
        return menu

    def edit_key(self, key: str) -> bool:
        """把计算明细里 key 那一格选中并打开编辑框（报价页「让价」那颗键用）。找不到 / 改不了回 False。"""
        for path, node in self._nodes.items():
            if str(node.get("key") or "") == key and node.get("editable"):
                self._edit_path(path)
                return True
        return False

    def _edit_path(self, path: str) -> None:
        index = self._index_of(path)
        if index is None or not index.isValid():
            return
        self.setCurrentIndex(index)
        self.scrollTo(index)
        self.edit(index)

    def _copy_path(self, path: str) -> None:
        node = self._nodes.get(path)
        if node is None:
            return
        name = str(node.get("name") or "")
        if node.get("value") is not None:
            tail = f"{node.get('text') or ''} {node.get('unit') or ''}".strip()
        else:
            tail = str(node.get("missing") or "").strip()
        QApplication.clipboard().setText(f"{name}  {tail}".rstrip())

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        if event.reason() == QContextMenuEvent.Reason.Keyboard:
            index = self.currentIndex()
            if not index.isValid():
                return
            rect = self.visualRect(index)
            where = self.viewport().mapToGlobal(rect.center())
        else:
            index = self.indexAt(event.pos())
            where = event.globalPos()
        if not index.isValid():
            return
        self.setCurrentIndex(index)
        menu = self._menu_for(index)
        if menu is None:
            return
        try:
            menu.exec(where)
        finally:
            menu.deleteLater()
        event.accept()

    # ---------------------------------------------------------------- 鼠标与键盘

    def mousePressEvent(self, event) -> None:  # noqa: N802
        pos = event.position().toPoint()
        index = self.indexAt(pos)
        toggle = ""
        if event.button() == Qt.MouseButton.LeftButton and self._on_chevron(index, pos):
            toggle = self._path_of(index)
        super().mousePressEvent(event)
        if toggle:
            self._toggle(toggle)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        pos = event.position().toPoint()
        index = self.indexAt(pos)
        if event.button() == Qt.MouseButton.LeftButton and self._on_chevron(index, pos):
            # 双击箭头：按下那一下已经收 / 放过了，第二下不再翻回去（同 Qt 自带树在分支标记上的做法），
            # 也不开编辑框
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        super().mouseMoveEvent(event)
        path = self._path_of(self.indexAt(event.position().toPoint())) or None
        if path != self._hover_path:
            self._hover_path = path
            self.viewport().update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        super().leaveEvent(event)
        if self._hover_path is not None:
            self._hover_path = None
            self.viewport().update()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) \
                and self.state() != QAbstractItemView.State.EditingState:
            index = self.currentIndex()
            node = self._nodes.get(self._path_of(index))
            if node is not None:
                if node.get("editable"):
                    self.edit(index)
                    event.accept()
                    return
                if index.data(ROLE_KIDS):
                    self.setExpanded(index, not self.isExpanded(index))
                    event.accept()
                    return
        super().keyPressEvent(event)

    # ---------------------------------------------------------------- 画与排

    def drawRow(self, painter, options, index) -> None:  # noqa: N802
        """整行交给委托画：不让样式再画一层选中底、焦点框与分支线。"""
        opt = QStyleOptionViewItem(options)
        opt.rect = QRect(0, options.rect.top(), self.viewport().width(), options.rect.height())
        self._delegate.paint(painter, opt, index)

    def drawBranches(self, painter, rect, index) -> None:  # noqa: N802, ARG002
        return

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        width = self._text_width()
        if width != self._laid_width:
            self._laid_width = width
            self._delegate._forget()
            self.doItemsLayout()

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._queue_relayout()

    def _queue_relayout(self) -> None:
        """换字号 / 换主题那一串事件合并成一次，排到下一拍重量行高。"""
        if self._relayout_queued:
            return
        self._relayout_queued = True
        QTimer.singleShot(0, self._relayout_later)

    def _relayout_later(self) -> None:
        self._relayout_queued = False
        try:
            self._delegate._forget()
            self.doItemsLayout()
        except RuntimeError:
            return              # 树已经拆了
