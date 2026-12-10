"""能收起来的那一块的标题（2026-11-17）。

用户原话：「现在云文件夹页面里面 ai 审单的预览功能不能折叠，导致页面拥挤，同样的问题在很多知识库和核对功能的界面里面
也存在，导致很多列表被遮挡、只露出一两行的情况。」

一行能点的标题：画出来的折线箭头（展开朝下、收着朝右）+ 名字 + 收着时的一格数据（「核对框 1：3 份　核对框 2：5 份」）。
点一下、或焦点在它上面时按空格 / 回车，收 / 展一次，发 `fold_toggled(现在收着没有)`；收的是谁由用它的那一页定
（这里不碰别的控件）。拖着文件经过它时自己展开（收着的那一块多半是放文件的地方，同资源管理器的树：拖着停上去就展开）。

用在：资源页「文件」页签下面的合同预览（`doc_preview_view`）、核对页那一排核对框、知识库编辑小窗里「和生效那一版的
对比」与二选一那一块。

记不记住收着由用它的那一页定（`remembered` / `remember`，存 `ui.yaml` 的 `folds` 段——每个人自己的界面习惯，同主题字号）。

字只有名字与数据（铁律 12）：名字就是那一块叫什么，收着时那一格是数据；悬停与读屏名就是名字（`tips.name_tip`）。
箭头是画的（铁律 5：界面元素不是文字）。
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import QAbstractButton, QSizePolicy, QWidget

from bll.widgets.theme import T
from ui.widgets.arrow_marks import paint_chevron
from ui.widgets.line_icons import token_color
from ui.widgets.tips import name_tip

#: 标题一行多高（逻辑像素，随字号缩放）
BAR_H = 30


def remembered(key: str, default: bool = False) -> bool:
    """这一块上一次是收着的吗（`ui.yaml` 的 `folds`）。读不出、没记过、不是真假值都按 `default`。"""
    try:
        from bll.config import load_ui_config

        got = (load_ui_config().get("folds") or {}).get(key)
    except Exception:  # noqa: BLE001 - 读不出就按缺省摆，不拦建页
        return default
    return got if isinstance(got, bool) else default


def remember(key: str, folded: bool) -> None:
    """记下这一块现在收着没有。写不进去就算了（下次按缺省摆）。"""
    if not key:
        return
    try:
        from bll.config import update_ui_config

        update_ui_config(folds={key: bool(folded)})
    except Exception:  # noqa: BLE001 - 记不住只是下次多点一下
        pass


class FoldBar(QAbstractButton):
    """一行标题。`checked` = 收着（`isChecked()` 与 `folded()` 是一回事）。"""

    fold_toggled = Signal(bool)

    def __init__(self, name: str, parent: QWidget | None = None, *, folded: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName("foldBar")
        self._name = str(name or "")
        self._summary = ""
        self.setCheckable(True)
        self.setChecked(bool(folded))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setAcceptDrops(True)
        self.setProperty("pressFeedback", "off")         # 一行标题，不接按下的波纹
        name_tip(self, self._name)
        self.toggled.connect(self._on_toggled)

    # ---- 状态 ----

    def folded(self) -> bool:
        return self.isChecked()

    def set_folded(self, on: bool) -> None:
        """程序摆收 / 展（不发 `fold_toggled`）。"""
        self.blockSignals(True)
        try:
            self.setChecked(bool(on))
        finally:
            self.blockSignals(False)
        self.updateGeometry()           # 收着时后面多一格数据，要的宽不一样
        self.update()

    def set_summary(self, text: str) -> None:
        """收着时名字后面那一格（数据）；展开时不摆。"""
        text = str(text or "")
        if text != self._summary:
            self._summary = text
            self.updateGeometry()
            self.update()

    def _on_toggled(self, on: bool) -> None:
        self.updateGeometry()
        self.update()
        self.fold_toggled.emit(bool(on))

    # ---- 拖着文件经过：收着就展开 ----

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt 的名字
        if self.isChecked():
            self.setChecked(False)
        event.ignore()          # 文件不放在标题上：展开之后接着往下拖到框里

    # ---- 大小与画 ----

    def _font(self, bold: bool) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(T.px(15))
        font.setBold(bold)
        return font

    def sizeHint(self) -> QSize:  # noqa: D401
        from PySide6.QtGui import QFontMetrics

        w = T.px(28) + QFontMetrics(self._font(True)).horizontalAdvance(self._name) + T.px(8)
        if self.isChecked() and self._summary:
            w += T.px(12) + QFontMetrics(self._font(False)).horizontalAdvance(self._summary)
        return QSize(w, T.px(BAR_H))

    def minimumSizeHint(self) -> QSize:  # noqa: D401
        from PySide6.QtGui import QFontMetrics

        return QSize(T.px(28) + QFontMetrics(self._font(True)).horizontalAdvance(self._name), T.px(BAR_H))

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt 的名字
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect()
        if self.underMouse() or self.hasFocus():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(token_color("bg.hover"))
            p.drawRoundedRect(QRectF(r).adjusted(0.5, 0.5, -0.5, -0.5), T.px(6), T.px(6))
        side = T.px(10)
        box = QRectF(T.px(8), (r.height() - side) / 2.0, side, side)
        paint_chevron(p, box, "right" if self.isChecked() else "down", token_color("text.secondary"),
                      max(1.2, T.px(2) * 0.8))
        x = T.px(26)
        p.setFont(self._font(True))
        p.setPen(token_color("text.primary"))
        name_w = p.fontMetrics().horizontalAdvance(self._name)
        p.drawText(QRectF(x, 0, max(0, r.width() - x), r.height()),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self._name)
        if self.isChecked() and self._summary:
            sx = x + name_w + T.px(12)
            room = r.width() - sx - T.px(6)
            if room > T.px(16):
                p.setFont(self._font(False))
                p.setPen(token_color("text.secondary"))
                text = p.fontMetrics().elidedText(self._summary, Qt.TextElideMode.ElideRight, int(room))
                p.drawText(QRectF(sx, 0, room, r.height()),
                           int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), text)
        p.end()

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


__all__ = ["BAR_H", "FoldBar", "remember", "remembered"]
