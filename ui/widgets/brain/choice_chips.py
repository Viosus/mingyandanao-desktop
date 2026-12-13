# -*- coding: utf-8 -*-
"""一排可点的选项（chip）：客户类型、企业性质、决策角色、状态筛选（2026-09-25 P8a）。

按钮用 `btnRole="toggle"`（`ui/styles/base.qss` 里那一档分段按钮），选中那颗打 `toggleActive=true`。
一排放不下自动折行（`FlowLayout`）：对话栏开着时工作区只剩 600px，六颗决策角色排一行会把页面撑宽。
会话记录卡片上那排小标签（`visit_list.TagFlow`）用的也是这一份（2026-10-05 卡顿与瘦身第五波收尾：
那边原先抄着一份不认 contentsMargins 的，两份在外边距为 0 时排法逐像素相同，收成这一份）。

**当前值不在选项里时多摆一颗把它保住**：服务器那边的允许值可以比电脑版的清单多（厂里改过配置），
手机端遇到这种值就读成空、下次保存把服务器上的值清掉了（`customer_edit.dart` 的毛病）。
这里多摆的那一颗照样可选、可点回去，人不动它，它就原样存回去。
那一颗上**显示**的字过一道 `present.plain()`（服务器上的值可能带 emoji / Markdown，2026-09-25 复核
R3#5），`value()` 仍返回原值——显示与存回去分开，存回去一个字符都不改。

**按钮上的 `&` 一律写成 `&&`**（复核 C31）：QPushButton 把文字里的 `&` 当助记符，服务器上存的
「工程&门窗」会显示成「工程门窗」、「门」字带下划线，还平白多出一个 Alt+门 快捷键。
只改交给按钮的那一串（`button_text`，ChoiceDialog 也用它），`labels()` 与 `value()` 都还是原样的字。

- `clearable=True`：再点一下选中的那颗 = 清空（值变 None，手机端同口径）；
- `clearable=False`：总有一颗亮着（状态筛选那种，「全部」是空串值）。
选项可以是字符串（值即文字），也可以是 (值, 文字)（对话性质 business → 生意洽谈）。
"""

from __future__ import annotations

from typing import Any, Iterable, List, Optional, Sequence, Tuple

from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtWidgets import QLayout, QPushButton, QSizePolicy, QWidget

from bll.widgets.theme import T
from ui.styles.loader import refresh_style, set_btn_role


class FlowLayout(QLayout):
    """放不下就折行的横排（Qt 自带的例子改写，PySide2 / PySide6 通用）。认 contentsMargins。
    这里与 `visit_list.TagFlow` 共用这一份。

    几样尺寸的答法（2026-12-12 用户第 7 条「订单助手卡太小、有时滚不动」时查过）：
    - `expandingDirections` 只往横里长（同 `ui/widgets/wrap_row.WrapRow`）：原先没写，Qt 当它两个方向都要长，
      宿主在竖排里平白分走多余的高度；
    - 藏着的那几颗（`isEmpty()`）不占地方：原先藏起来的键照样排进去，一排里留着一个空洞；
    - `sizeHint` **照旧是 `minimumSize`**（最宽那一颗）：复核（2026-12-12）量过，改成「排成一行那么宽」之后没有自己答
      sizeHint 的宿主跟着变宽——核对项小窗（40 列的表）开出来约 1280 像素宽（原先 560）；订单助手卡那一题的选项
      早不用它排了。要一行的自然宽的宿主自己答（`ChoiceChips` / `TagFlow` 就是这么做的）。
    折了行有多高一律问 `heightForWidth`。"""

    def __init__(self, parent: Optional[QWidget] = None, *, spacing: int = 6) -> None:
        super().__init__(parent)
        self._items: List[Any] = []
        self._gap = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):  # noqa: N802
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):  # noqa: N802
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientation.Horizontal

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._arrange(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._arrange(rect, apply=True)

    def sizeHint(self) -> QSize:  # noqa: N802
        """最宽那一颗（见类说明：排成一行的自然宽会把没自己答 sizeHint 的宿主撑宽）。"""
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize(0, 0)
        for item in self._shown():
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _shown(self) -> List[Any]:
        """要摆的那几项：藏着的（`isEmpty()`）不占地方。"""
        return [item for item in self._items if not item.isEmpty()]

    def _arrange(self, rect: QRect, *, apply: bool) -> int:
        m = self.contentsMargins()
        x0, y0 = rect.x() + m.left(), rect.y() + m.top()
        right = rect.right() - m.right()
        x, y, line_h = x0, y0, 0
        for item in self._shown():
            hint = item.sizeHint()
            nx = x + hint.width() + self._gap
            if nx - self._gap > right + 1 and line_h > 0:
                x, y = x0, y + line_h + self._gap
                nx = x + hint.width() + self._gap
                line_h = 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = nx
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y() + m.bottom()


Option = Tuple[Optional[str], str]

#: 清单外的值过完 plain() 什么都不剩时（整个是 emoji / 记号）那颗键上的字
UNNAMED_EXTRA = "清单外的值"


def _shown(value: Optional[str]) -> str:
    """清单外那颗键上**显示**的字：服务器存的值过一道 `plain()`（可能带 emoji / Markdown，R3#5）。
    只改显示，`value()` 仍是服务器上的原值——人不动它，它就原样存回去。"""
    from bll.brain.present import plain

    return plain(value) or UNNAMED_EXTRA


def button_text(label: str) -> str:
    """一段字交给按钮之前：`&` 写成 `&&`，Qt 就照字面画、不当助记符（C31）。
    ChoiceDialog 的按钮也走这一处。"""
    return str(label or "").replace("&", "&&")


def _norm_options(options: Iterable[Any]) -> List[Option]:
    out: List[Option] = []
    seen = set()
    for o in options or ():
        if isinstance(o, (tuple, list)) and len(o) >= 2:
            value, label = o[0], str(o[1])
        else:
            value, label = o, str(o)
        value = None if value is None else str(value)
        if value in seen:
            continue
        seen.add(value)
        out.append((value, label))
    return out


class ChoiceChips(QWidget):
    """`set_options(...)` 摆选项，`value()` 取值，`changed(object)` 在人点了之后发（新值或 None）。"""

    changed = Signal(object)

    def __init__(self, parent: Optional[QWidget] = None, *, options: Sequence[Any] = (),
                 current: Optional[str] = None, clearable: bool = True) -> None:
        super().__init__(parent)
        self.setObjectName("brainChoiceChips")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self._flow = FlowLayout(self, spacing=T.px(6))
        self._options: List[Option] = []
        self._extra: Optional[Option] = None
        self._value: Optional[str] = None
        self._clearable = True
        self._buttons: List[Tuple[Optional[str], QPushButton]] = []
        #: 每颗键上给人看的字（没转义 `&` 的那一份），与 `_buttons` 一一对应
        self._labels: List[str] = []
        self.set_options(options, current, clearable=clearable)

    # ------------------------------------------------------------------ 摆

    def set_options(self, options: Sequence[Any], current: Optional[str] = None, *,
                    clearable: bool = True) -> None:
        """重摆一排。`current` 不在选项里（且不是 None / 空）时多摆一颗保住它。不发 `changed`。"""
        self._options = _norm_options(options)
        self._clearable = bool(clearable)
        cur = None if current is None else str(current)
        if cur == "" and not any(v == "" for v, _l in self._options):
            cur = None
        known = {v for v, _l in self._options}
        self._extra = (cur, _shown(cur)) if (cur is not None and cur not in known) else None
        if cur is None and not self._clearable and self._options:
            cur = self._options[0][0]
        self._value = cur
        self._rebuild()

    def _rebuild(self) -> None:
        for _v, btn in self._buttons:
            self._flow.removeWidget(btn)
            btn.deleteLater()
        self._buttons = []
        self._labels = []
        items = list(self._options) + ([self._extra] if self._extra else [])
        for value, label in items:
            btn = QPushButton(button_text(label), self)
            set_btn_role(btn, "toggle")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, v=value: self._on_click(v))
            self._flow.addWidget(btn)
            self._buttons.append((value, btn))
            self._labels.append(label)
        self._paint()
        self.updateGeometry()
        # 按下的波纹：这排键是 `set_options` 时现建的，页面那一遍 `wire_button_cursors` 跑在它们
        # 建出来之前（或者根本没跑），每次重摆都自己接一遍（接过的不重复接）
        from ui.widgets import press_feedback

        press_feedback.attach(self)

    def _paint(self) -> None:
        for value, btn in self._buttons:
            btn.setProperty("toggleActive", value == self._value)
            refresh_style(btn)

    # ------------------------------------------------------------------ 取 / 设

    def value(self) -> Optional[str]:
        return self._value

    def set_value(self, value: Optional[str], *, emit: bool = False) -> None:
        """程序里设值（缺省不发 `changed`）。不在选项里的值同样多摆一颗保住。"""
        v = None if value is None else str(value)
        known = {x for x, _l in self._options}
        if v is not None and v not in known and (self._extra is None or self._extra[0] != v):
            self._extra = (v, _shown(v))
            self._value = v
            self._rebuild()
        else:
            self._value = v if (v is not None or self._clearable) else self._value
            self._paint()
        if emit:
            self.changed.emit(self._value)

    def options(self) -> List[Optional[str]]:
        """当前摆着的全部值（含多摆的那一颗）。"""
        return [v for v, _b in self._buttons]

    def labels(self) -> List[str]:
        """每颗键上人看到的字（`&` 照原样，不是交给按钮的 `&&` 那一串）。"""
        return list(self._labels)

    # ------------------------------------------------------------------ 点

    def _on_click(self, value: Optional[str]) -> None:
        if value == self._value:
            if not self._clearable:
                return
            self._value = None
        else:
            self._value = value
        self._paint()
        self.changed.emit(self._value)

    def click(self, value: Optional[str]) -> None:
        """替人点一下（测试用）。"""
        self._on_click(value)

    # ------------------------------------------------------------------ 尺寸

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._flow.heightForWidth(width)

    def sizeHint(self) -> QSize:  # noqa: N802
        total_w = sum(b.sizeHint().width() for _v, b in self._buttons) \
            + max(0, len(self._buttons) - 1) * T.px(6)
        h = max([b.sizeHint().height() for _v, b in self._buttons] or [0])
        return QSize(total_w, h)
