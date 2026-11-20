"""一行灰字（2026-11-19）：放不下就在末尾省略，全文放在悬停里（数据悬停，`tips.data_tip`）。

用户先报「知识库界面点开一条ai规矩的时候会有大量无效文字在“保存这一条”按键下面，挤掉了规则的文本框。这些灰色提示文字
其实可以完全不显示」，改完之后说「此类问题系统性的改善一下」。查下来同一种病在全仓几十处：灰色的数据行（「按 X 筛选」「共 N 份」
「这一单：客户 · 订单号 · 状态」「比的是：核对框 1 料单 1 份…」「下一次会带 N 条规则」「空着 N 格」）都是会自动换行的 QLabel，
字一长就长成两三行，把正文框、表格、预览往下挤。

规矩（`tests/test_gray_text_one_line.py` 钉着）：**灰字（`class="infoText"`）要么是这一行、最多一行，要么是登记过的那几种**——
人刚做的那一下的结果（闲着是空的）、一页的主体内容本身（订单概况、关于、设置那几格的值）、点下一步之前必须读过的内容（合并稿、
一句话写规矩程序读到的那一句）。新写的灰色数据行一律用这个控件。

用法同 QLabel：`setText(全文)`（换行折成全角空格摆成一行）、`text()` 交回全文（不是省略过的那一份，用例与调用方照旧按全文认）。
悬停：被省略了才摆全文；调用方另有一段数据要放进悬停时调 `set_tip(那一段)`，悬停 = 全文（被省略时）+ 那一段。
横向不撑宽（最小宽只要几个字），放在一排键旁边也不把那一排顶宽。
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget

from ui.widgets.tips import data_tip

#: 最窄留几个字宽（不然整行被挤没，人看不出那儿有字）
_MIN_CHARS = 4


class NoteLine(QLabel):
    """一行灰字：放不下末尾省略、全文在悬停。`text()` 是全文。"""

    def __init__(self, text: str = "", parent: QWidget | None = None, *, elide=Qt.TextElideMode.ElideRight) -> None:
        super().__init__("", parent)
        self.setProperty("class", "infoText")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(False)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._full = ""
        self._extra_tip = ""
        self._elide = elide
        self.setText(text)

    # ---- 字 ----

    def setText(self, text) -> None:  # noqa: N802 - 同 QLabel 的名字
        self._full = str(text or "")
        self._render()

    def text(self) -> str:  # noqa: D401 - 同 QLabel 的名字
        """全文（不是省略过的那一份）。"""
        return self._full

    def set_tip(self, text: str) -> None:
        """另放进悬停的一段数据（比如这一行说的是哪几份文件）；悬停 = 全文（被省略时）+ 这一段。"""
        self._extra_tip = str(text or "")
        self._render()

    def shown_text(self) -> str:
        """眼下真摆出来的那一份（省略过的）。"""
        return super().text()

    def _one_line(self) -> str:
        return " ".join(part.strip() for part in self._full.splitlines() if part.strip()) if "\n" in self._full \
            else self._full

    def _render(self) -> None:
        full = self._one_line()
        room = max(0, self.contentsRect().width())
        shown = full
        if full and room > 0:
            shown = self.fontMetrics().elidedText(full, self._elide, room)
        super().setText(shown)
        cut = bool(full) and shown != full
        tip = "\n".join(t for t in ((self._full if cut else ""), self._extra_tip) if t)
        data_tip(self, tip)

    # ---- 大小 ----

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._render()

    def sizeHint(self) -> QSize:  # noqa: D401
        fm = self.fontMetrics()
        m = self.contentsMargins()
        return QSize(fm.horizontalAdvance(self._one_line()) + m.left() + m.right() + 2,
                     fm.height() + m.top() + m.bottom())

    def minimumSizeHint(self) -> QSize:  # noqa: D401
        fm = self.fontMetrics()
        m = self.contentsMargins()
        return QSize(fm.horizontalAdvance("字") * _MIN_CHARS + m.left() + m.right(), fm.height() + m.top() + m.bottom())


__all__ = ["NoteLine"]
