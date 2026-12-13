"""项目卡片悬停展开的那条时间线（2026-12-13；用户原话见 `bll/projects/timeline.py` 文件头）。

一扇贴在资源页卡片网格视区上的子控件（不是顶层窗：跟着网格走，不抢焦点、不进任务栏），从项目卡片那一格横向展开：

    [项目]  ── 作用 ──>  [第 1 批]  ── 作用 ──>  …  [最新一批]  - - ->  [ + 虚影 ]

- 最左那一张是项目本身（恒蓝边），钉着不动；后面那一串按下单日期排，箭头上那几个字是后一批的作用
  （`timeline.Step.purpose`，程序摘的）；最后一张后面一段虚线箭头接一张虚线的「+」，点一下新建一批（`add_requested`）。
  看的人建不了新文件夹时不摆这一截（`can_add`）。
- 一串放不下就横着滚：滚轮（竖滚横滚都算）、两头画出来的圆钮点一下滑一张；一打开先停在最后那一截（最新的几批）。
- 双击一张子卡片 = 进那个批次文件夹（`open_step`），双击项目那一张 = 进项目（`open_project`）——同资源页「单击只是样子、
  双击才进」（2026-09-28）；子卡片上右键交 `menu_requested(订单 id, 全局坐标)`，项目那一张交 -1。
- 指针离开它一小会儿（`LEAVE_MS`）就收起来；页面在网格滚动、换了一批卡片、离开列表那一层时叫 `hide_now`。

全部自己画（铁律 5：箭头、加号、圆钮是画出来的，字里没有图形字符）；颜色画的那一刻按当前主题取。
悬停只放数据（子卡片那几格，`tips.data_tip`）与名字（「+」那一张叫「新建批次」，`tips.name_tip`）（铁律 12）。
"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPoint, QRect, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from bll.widgets import card_text
from bll.widgets.theme import T
from ui.widgets import tips
from ui.widgets.arrow_marks import paint_chevron

#: 指针离开多久收起来（毫秒）
LEAVE_MS = 220
#: 展开那一下多久（毫秒）；测试与自检置 False 就一步到位
ANIMATE = True
ANIM_MS = 180
ADD_NAME = "新建批次"


def _c(token: str, alpha: int | None = None) -> QColor:
    color = QColor(T.token(token))
    if alpha is not None:
        color.setAlpha(alpha)
    return color


def _wrap(text: str, fm: QFontMetrics, width: int, max_lines: int) -> list[str]:
    """按宽度一个字一个字往下折，最多 `max_lines` 行，最后一行放不下末尾省略。"""
    text = " ".join(str(text or "").split())
    width = max(1, int(width))
    out: list[str] = []
    line = ""
    for i, ch in enumerate(text):
        if fm.horizontalAdvance(line + ch) <= width:
            line += ch
            continue
        if len(out) + 1 >= max_lines:
            out.append(fm.elidedText(line + text[i:], Qt.TextElideMode.ElideRight, width))
            return out
        out.append(line)
        line = ch
    if line:
        out.append(line)
    return out


class ProjectTimeline(QWidget):
    open_step = Signal(int)
    open_project = Signal()
    add_requested = Signal()
    menu_requested = Signal(int, QPoint)
    closed = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("projectTimeline")
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.hide()
        self._key = ""
        self._head: dict = {}
        self._steps: list = []
        self._can_add = False
        self._head_w = T.px(180)
        self._x = 0                 # 那一串横着滚了多少
        self._stick_end = True      # 还没人滚过：展开时一直停在最后那一截
        self._hover: tuple | None = None
        self._from = QRect()
        self._to = QRect()
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(ANIM_MS)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)
        self._leave = QTimer(self)
        self._leave.setSingleShot(True)
        self._leave.setInterval(LEAVE_MS)
        self._leave.timeout.connect(self.hide_now)

    # ---------------------------------------------------------------- 对外

    def key(self) -> str:
        """最近一次展开的是哪个项目（收起来之后照旧交它：点了「+」、双击项目那一张，先收起再交出去）。"""
        return self._key

    def is_open(self) -> bool:
        return self.isVisible()

    def show_over(self, card_rect: QRect, *, key: str, head: dict, steps: list, can_add: bool,
                  head_w: int, bounds: QRect) -> None:
        """从 `card_rect`（视区坐标，项目卡片那一格）展开；`bounds` 是能铺开的范围（一整行卡片那么宽、视区那么高）。"""
        self._key = str(key or "")
        self._head = dict(head or {})
        self._steps = list(steps or ())
        self._can_add = bool(can_add)
        self._head_w = max(T.px(120), int(head_w))
        self._x = 0
        self._stick_end = True
        self._hover = None
        start = QRect(card_rect)
        want = self._pad() * 2 + self._head_w + self._chain_width()
        width = max(start.width(), min(want, bounds.width()))
        x = start.left()
        if x + width > bounds.right() + 1:
            x = max(bounds.left(), bounds.right() + 1 - width)
        y = min(max(start.top(), bounds.top()), max(bounds.top(), bounds.bottom() + 1 - start.height()))
        self._from = QRect(start)
        self._to = QRect(x, y, width, start.height())
        self._leave.stop()
        self._anim.stop()
        if ANIMATE:
            self.setGeometry(self._from)
        else:
            self.setGeometry(self._to)
        self._sync_scroll()
        self.show()
        self.raise_()
        if ANIMATE:
            self._anim.start()
        self.update()

    def hide_now(self) -> None:
        was = self.isVisible()
        self._anim.stop()
        self._leave.stop()
        self._hover = None
        self.hide()
        if was:
            self.closed.emit()

    # ---------------------------------------------------------------- 尺寸

    @staticmethod
    def _pad() -> int:
        return T.px(8)

    def _sub_w(self) -> int:
        return max(T.px(136), int(self._head_w * 0.8))

    def _ghost_w(self) -> int:
        return max(T.px(96), int(self._sub_w() * 0.62))

    def _font(self, px: int, bold: bool = False) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(max(8, T.px(px)))
        font.setBold(bold)
        return font

    def _gap_w(self, label: str) -> int:
        fm = QFontMetrics(self._font(13))
        return max(T.px(64), min(T.px(176), fm.horizontalAdvance(label) + T.px(24)))

    def _slots(self) -> list[tuple]:
        """那一串里每一样在内容坐标里的位置：(种类, x, 宽, 第几批, 箭头上的字)。种类 gap / step / gap_add / ghost。"""
        out = []
        x = 0
        sub_w = self._sub_w()
        for n, step in enumerate(self._steps):
            label = str(getattr(step, "purpose", "") or "")
            w = self._gap_w(label)
            out.append(("gap", x, w, n, label))
            x += w
            out.append(("step", x, sub_w, n, ""))
            x += sub_w
        if self._can_add:
            w = T.px(52)
            out.append(("gap_add", x, w, -1, ""))
            x += w
            out.append(("ghost", x, self._ghost_w(), -1, ""))
            x += self._ghost_w()
        return out

    def _chain_width(self) -> int:
        slots = self._slots()
        return (slots[-1][1] + slots[-1][2]) if slots else 0

    def _chain_rect(self) -> QRect:
        pad = self._pad()
        left = pad + self._head_w
        return QRect(left, pad, max(0, self.width() - pad - left), max(0, self.height() - 2 * pad))

    def _max_x(self) -> int:
        return max(0, self._chain_width() - self._chain_rect().width())

    def _sync_scroll(self) -> None:
        self._x = self._max_x() if self._stick_end else max(0, min(self._x, self._max_x()))

    def _scroll_by(self, dx: int) -> None:
        self._stick_end = False
        self._x = max(0, min(self._max_x(), self._x + int(dx)))
        self.update()

    def _head_rect(self) -> QRect:
        pad = self._pad()
        return QRect(pad, pad, self._head_w, max(1, self.height() - 2 * pad))

    def _slot_rect(self, slot: tuple) -> QRect:
        chain = self._chain_rect()
        return QRect(chain.left() + slot[1] - self._x, chain.top(), slot[2], chain.height())

    def _chevron_rects(self) -> tuple[QRect, QRect]:
        chain = self._chain_rect()
        d = T.px(28)
        # 摆在箭头那条线下面：线上面是箭头上的字，压在中间会把那几个字盖住
        y = min(chain.center().y() + T.px(10), chain.bottom() - d)
        left = QRect(chain.left() + T.px(4), y, d, d) if self._x > 0 else QRect()
        right = QRect(chain.right() - T.px(4) - d + 1, y, d, d) if self._x < self._max_x() else QRect()
        return left, right

    # ---------------------------------------------------------------- 点中

    def _hit(self, pos: QPoint) -> tuple | None:
        left, right = self._chevron_rects()
        if not left.isNull() and left.contains(pos):
            return ("prev", -1)
        if not right.isNull() and right.contains(pos):
            return ("next", -1)
        if self._head_rect().contains(pos):
            return ("head", -1)
        chain = self._chain_rect()
        if not chain.contains(pos):
            return None
        for slot in self._slots():
            if slot[0] in ("step", "ghost") and self._slot_rect(slot).contains(pos):
                return (slot[0], slot[3])
        return None

    def _set_hover(self, hit) -> None:
        if hit == self._hover:
            return
        self._hover = hit
        kind = hit[0] if hit else ""
        if kind == "step" and 0 <= hit[1] < len(self._steps):
            from bll.projects.timeline import data_text

            tips.name_tip(self, "")
            tips.data_tip(self, data_text(self._steps[hit[1]]))
        elif kind == "ghost":
            tips.data_tip(self, "")
            tips.name_tip(self, ADD_NAME)
        else:
            tips.data_tip(self, "")
            tips.name_tip(self, "")
        clickable = kind in ("ghost", "prev", "next")
        if clickable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.unsetCursor()
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._leave.stop()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._set_hover(None)
        if self.isVisible():
            self._leave.start()
        super().leaveEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        self._leave.stop()
        self._set_hover(self._hit(event.position().toPoint()))
        event.accept()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        event.accept()
        if event.button() != Qt.MouseButton.LeftButton:
            return
        hit = self._hit(event.position().toPoint())
        kind = hit[0] if hit else ""
        step = self._sub_w() + T.px(96)
        if kind == "prev":
            self._scroll_by(-step)
        elif kind == "next":
            self._scroll_by(step)
        elif kind == "ghost":
            self.hide_now()
            self.add_requested.emit()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        event.accept()
        hit = self._hit(event.position().toPoint())
        kind = hit[0] if hit else ""
        if kind == "step" and 0 <= hit[1] < len(self._steps):
            oid = int(self._steps[hit[1]].order_id)
            self.hide_now()
            self.open_step.emit(oid)
        elif kind == "head":
            self.hide_now()
            self.open_project.emit()

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        event.accept()
        hit = self._hit(event.pos())
        kind = hit[0] if hit else ""
        if kind == "step" and 0 <= hit[1] < len(self._steps):
            self.menu_requested.emit(int(self._steps[hit[1]].order_id), event.globalPos())
        elif kind == "head":
            self.menu_requested.emit(-1, event.globalPos())

    def wheelEvent(self, event) -> None:  # noqa: N802
        delta = event.angleDelta()
        d = delta.x() if abs(delta.x()) > abs(delta.y()) else delta.y()
        if d:
            self._scroll_by(-d / 120.0 * (self._sub_w() / 2.0))
        event.accept()

    def _on_anim(self, value) -> None:
        t = float(value)

        def lerp(a: int, b: int) -> int:
            return int(round(a + (b - a) * t))

        f, to = self._from, self._to
        self.setGeometry(QRect(lerp(f.x(), to.x()), lerp(f.y(), to.y()), lerp(f.width(), to.width()),
                               lerp(f.height(), to.height())))
        self._sync_scroll()
        self.update()

    def resizeEvent(self, event) -> None:  # noqa: N802
        self._sync_scroll()
        super().resizeEvent(event)

    # ---------------------------------------------------------------- 画

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
            panel = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            path = QPainterPath()
            path.addRoundedRect(panel, float(T.px(12)), float(T.px(12)))
            p.fillPath(path, _c("bg.card"))
            pen = QPen(_c("border.card"))
            pen.setWidthF(1.0)
            p.strokePath(path, pen)
            self._paint_head(p)
            chain = self._chain_rect()
            p.save()
            p.setClipRect(chain)
            for slot in self._slots():
                rect = self._slot_rect(slot)
                if rect.right() < chain.left() or rect.left() > chain.right():
                    continue
                kind = slot[0]
                if kind in ("gap", "gap_add"):
                    self._paint_arrow(p, rect, slot[4], dashed=kind == "gap_add")
                elif kind == "step":
                    self._paint_step(p, rect, slot[3])
                elif kind == "ghost":
                    self._paint_ghost(p, rect)
            p.restore()
            self._paint_chevrons(p)
        finally:
            p.end()

    def _paint_head(self, p: QPainter) -> None:
        rect = self._head_rect()
        hot = bool(self._hover and self._hover[0] == "head")
        box = QRectF(rect).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(box, float(T.px(10)), float(T.px(10)))
        p.fillPath(path, _c("bg.hover" if hot else "bg.card"))
        pen = QPen(_c("accent.primary"))
        pen.setWidthF(2.0)
        p.strokePath(path, pen)
        inner = rect.adjusted(T.px(12), T.px(10), -T.px(12), -T.px(10))
        title_font = self._font(17, bold=True)
        fm = QFontMetrics(title_font)
        y = inner.top()
        p.setFont(title_font)
        p.setPen(_c("text.primary"))
        for line in _wrap(str(self._head.get("title") or ""), fm, inner.width(), 2):
            p.drawText(QRect(inner.left(), y, inner.width(), fm.height()), Qt.AlignmentFlag.AlignLeft
                       | Qt.AlignmentFlag.AlignVCenter, line)
            y += fm.height()
        y += T.px(4)
        line_font = self._font(15)
        lfm = QFontMetrics(line_font)
        p.setFont(line_font)
        p.setPen(_c("text.secondary"))
        foot_font = self._font(14)
        ffm = QFontMetrics(foot_font)
        foot_top = inner.bottom() - ffm.height() + 1
        for text in self._head.get("lines") or ():
            if y + lfm.height() > foot_top:
                break
            p.drawText(QRect(inner.left(), y, inner.width(), lfm.height()),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       lfm.elidedText(str(text), Qt.TextElideMode.ElideRight, inner.width()))
            y += lfm.height() + T.px(2)
        footer = str(self._head.get("footer") or "")
        if footer:
            p.setFont(foot_font)
            p.setPen(_c("text.hint"))
            p.drawText(QRect(inner.left(), foot_top, inner.width(), ffm.height()),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       ffm.elidedText(footer, Qt.TextElideMode.ElideRight, inner.width()))

    def _paint_arrow(self, p: QPainter, rect: QRect, label: str, *, dashed: bool) -> None:
        cy = rect.center().y()
        x0 = rect.left() + T.px(6)
        x1 = rect.right() - T.px(6)
        color = _c("text.hint") if dashed else _c("accent.primary", 200)
        pen = QPen(color)
        pen.setWidthF(max(1.0, T.px(2) * 0.75))
        if dashed:
            pen.setStyle(Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.drawLine(x0, cy, x1 - T.px(2), cy)
        head = T.px(7)
        paint_chevron(p, QRectF(x1 - head, cy - head, head, head * 2), "right", color, pen.widthF())
        if label:
            font = self._font(13)
            fm = QFontMetrics(font)
            p.setFont(font)
            p.setPen(_c("text.secondary"))
            box = QRect(rect.left() + T.px(4), cy - T.px(6) - fm.height(), max(1, rect.width() - T.px(8)), fm.height())
            p.drawText(box, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText(label, Qt.TextElideMode.ElideRight, box.width()))

    def _paint_step(self, p: QPainter, rect: QRect, n: int) -> None:
        if not 0 <= n < len(self._steps):
            return
        step = self._steps[n]
        hot = bool(self._hover and self._hover == ("step", n))
        box = QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(box, float(T.px(8)), float(T.px(8)))
        p.fillPath(path, _c("bg.hover" if hot else "bg.card"))
        pen = QPen(_c("accent.primary" if hot else "border.card"))
        pen.setWidthF(1.5 if hot else 1.0)
        p.strokePath(path, pen)
        inner = rect.adjusted(T.px(10), T.px(8), -T.px(10), -T.px(8))
        title_font = self._font(15, bold=True)
        fm = QFontMetrics(title_font)
        p.setFont(title_font)
        p.setPen(_c("text.primary"))
        y = inner.top()
        for line in _wrap(str(step.title), fm, inner.width(), 2):
            p.drawText(QRect(inner.left(), y, inner.width(), fm.height()),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, line)
            y += fm.height()
        small = self._font(14)
        sfm = QFontMetrics(small)
        p.setFont(small)
        bottom = inner.bottom() + 1
        when = card_text.short_date(step.when.isoformat()) if getattr(step, "when", None) else ""
        if when:
            p.setPen(_c("text.hint"))
            p.drawText(QRect(inner.left(), bottom - sfm.height(), inner.width(), sfm.height()),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, f"{when} 下单")
            bottom -= sfm.height() + T.px(2)
        if step.order_no and bottom - sfm.height() >= y:
            p.setPen(_c("text.secondary"))
            p.drawText(QRect(inner.left(), bottom - sfm.height(), inner.width(), sfm.height()),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       sfm.elidedText(step.order_no, Qt.TextElideMode.ElideRight, inner.width()))

    def _paint_ghost(self, p: QPainter, rect: QRect) -> None:
        hot = bool(self._hover and self._hover[0] == "ghost")
        box = QRectF(rect).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(box, float(T.px(8)), float(T.px(8)))
        if hot:
            p.fillPath(path, _c("bg.hover"))
        color = _c("accent.primary") if hot else _c("text.hint", 170)
        pen = QPen(color)
        pen.setWidthF(1.5)
        pen.setStyle(Qt.PenStyle.DashLine)
        p.strokePath(path, pen)
        font = self._font(13)
        fm = QFontMetrics(font)
        arm = T.px(10)
        cx = rect.center().x()
        cy = rect.center().y() - fm.height() // 2
        plus = QPen(color)
        plus.setWidthF(max(1.5, T.px(2)))
        plus.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(plus)
        p.drawLine(cx - arm, cy, cx + arm, cy)
        p.drawLine(cx, cy - arm, cx, cy + arm)
        p.setFont(font)
        p.setPen(color)
        p.drawText(QRect(rect.left(), cy + arm + T.px(6), rect.width(), fm.height()),
                   Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                   fm.elidedText(ADD_NAME, Qt.TextElideMode.ElideRight, max(1, rect.width() - T.px(8))))

    def _paint_chevrons(self, p: QPainter) -> None:
        for rect, direction, hit in zip(self._chevron_rects(), ("left", "right"), ("prev", "next")):
            if rect.isNull():
                continue
            hot = bool(self._hover and self._hover[0] == hit)
            path = QPainterPath()
            path.addEllipse(QRectF(rect))
            p.fillPath(path, _c("bg.hover" if hot else "bg.card"))
            pen = QPen(_c("border.card"))
            pen.setWidthF(1.0)
            p.strokePath(path, pen)
            inset = rect.width() * 0.34
            paint_chevron(p, QRectF(rect).adjusted(inset, inset, -inset, -inset), direction,
                          _c("accent.primary" if hot else "text.secondary"), max(1.0, T.px(2) * 0.8))
