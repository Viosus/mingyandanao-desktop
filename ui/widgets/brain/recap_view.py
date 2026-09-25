# -*- coding: utf-8 -*-
"""客户详情里的「上次这家」：见客户前扫一眼的五段回看（2026-09-25 P8a）。

数据是服务器读时现算的（`GET /api/customers/{cid}/recap`，契约 v0.10.1，零 LLM、逐条原话核验），
这里**只排版，不打分、不去重、不排序**（反复承诺同一件事本身就是信息，照手机端 `customer_recap.dart`）。

五段的标题、副标、空态文字**逐字取自 `bll.brain.present`**（`RECAP_TITLES` / `RECAP_EMPTY` /
`OPEN_QUESTIONS_NOTE` / `NOT_VERBATIM_NOTE` / `recap_header`），这里一个字都不另写——
两页、测试与手机端对的是同一份。三条口径：
- 一条回看：正文 → 元信息行（`recap_item_meta`：类别 · 日期 · 电话 · mm:ss）→ 不是逐字原话时
  追一行「AI 整理，未对上原话」。**mm:ss 只在逐字原话且有时间点时才出现**（present 那边管）；
- 「上次没谈定的」下面那行副标是契约原话（「上次记到的未确认疑点，可能已谈定」），不许改口；
- 服务器来的文本（原话摘录、待办标题）一律先过 `present.plain()`——模型输出会带 emoji 与 Markdown。

点一条（有 meeting_id 的）发 `meeting_requested(mid)`，页面接去「会话记录」那一场。
没取回来时只说「上次这家没取回来：原因」+ 重试（`StatePanel`），不拿老服务器的办法兜底
（服务器已是 v0.10.5，recap 端点一定在）。样式在 `ui/styles/pages/customers.qss`。

**扫到 0 场时整块只说一句实话**（2026-09-25 复核 R1#9）：服务器 `meetings_scanned == 0` 时，
五段各自的空态（「这几场的待办都完成了」「上次没记到你承诺过什么」）全是假话——一场都没看，
谈不上完成、也谈不上没记到。这时整块只摆 `present.recap_none_scanned_text(is_admin)`：
「你录的记录里还没有这家已复盘的。」，管理员再补半句「服务器只给你看你自己录的……」
（客户管理员看得到全部，会话记录服务器却只给他看自己录的，不说他会以为这家从没被拜访过）。

页面怎么告诉它「是不是管理员」::

    self._recap.set_admin(me.is_admin)      # 取到 /api/me（或本机身份）之后调一次，换账号时再调
    self._recap.set_recap(recap)            # 先调后调都行：set_admin 会按新口径重摆已经摆着的回看

不调就按普通账号说（少半句，但不说假话）。

所有显示服务器文本的 QLabel 都设成纯文本（`Qt.TextFormat.PlainText`，R3#6）：
客户那边的字里夹一个 `<b>`，QLabel 缺省会当富文本渲染。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from bll.brain import present
from bll.widgets.theme import T
from ui.widgets.brain.customer_editor import ClickRow, row_label
from ui.widgets.brain.state_panel import StatePanel

RECAP_LOADING = "正在从明言大脑整理「上次这家」……"
RECAP_FAILED = "上次这家没取回来："


def _plain_label(text: str, object_name: str) -> QLabel:
    """一行服务器文本：纯文本格式、可折行（点击交给外面那一行）。"""
    lab = row_label(text, object_name)
    lab.setTextFormat(Qt.TextFormat.PlainText)
    return lab


class RecapView(QFrame):
    """`show_loading()` / `show_error(err, retry=…)` / `set_recap(recap)` / `clear()`。"""

    #: 人点了某一条：那一条出自哪一场（记录 id）
    meeting_requested = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("customerGroup")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(8))
        title = QLabel(present.RECAP_TITLE)
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setObjectName("customerGroupTitle")
        col.addWidget(title)
        self._header = QLabel("")
        self._header.setObjectName("customerHint")
        self._header.setTextFormat(Qt.TextFormat.PlainText)
        self._header.setWordWrap(True)
        self._header.hide()
        col.addWidget(self._header)
        self._state = StatePanel(self)
        col.addWidget(self._state)
        self._body = QWidget(self)
        self._body_col = QVBoxLayout(self._body)
        self._body_col.setContentsMargins(0, 0, 0, 0)
        self._body_col.setSpacing(T.px(4))
        self._body.hide()
        col.addWidget(self._body)
        #: 段 key → 那一段里每一条的文字（测试与排查用）
        self._texts: Dict[str, List[str]] = {}
        self._rows: List[ClickRow] = []
        self._section_widgets: List[QWidget] = []
        #: 当前账号是不是管理员（页面用 set_admin 告诉它；不告诉就按普通账号说）
        self._is_admin = False
        #: 正摆着的那一份回看（set_admin 换口径时按它重摆）；没摆 / 在转圈 / 出错时为 None
        self._recap: Any = None

    # ------------------------------------------------------------------ 说

    def state_panel(self) -> StatePanel:
        return self._state

    def set_admin(self, is_admin: bool) -> None:
        """当前账号是不是管理员：只影响「一场都没扫到」那句话要不要补后半句。
        正摆着一份回看时按新口径重摆；在转圈、出错时只记下来。"""
        self._is_admin = bool(is_admin)
        if self._recap is not None:
            self.set_recap(self._recap)

    def is_admin(self) -> bool:
        return self._is_admin

    def show_loading(self) -> None:
        self._reset()
        self._state.show_loading(RECAP_LOADING)

    def show_error(self, err: Any, *, retry=None) -> None:
        """没取回来：旧内容一并清掉（不拿上一家的冒充这一家的）。"""
        self._reset()
        self._state.show_error(err, retry=retry, prefix=RECAP_FAILED)

    def clear(self) -> None:
        self._reset()
        self._state.clear()

    def set_recap(self, recap: Any) -> None:
        """摆五段。收 `bll.brain.models.Recap`（页面给的就是它）。
        服务器说一场都没扫到（`meetings_scanned == 0`）时整块只摆一句实话，五段一段都不摆。"""
        self._reset()
        self._state.clear()
        self._recap = recap
        if present.recap_scanned(recap) == 0:
            self._header.setText(present.recap_none_scanned_text(self._is_admin))
            self._header.show()
            return
        self._header.setText(present.recap_header(recap))
        self._header.show()
        for key in present.RECAP_ORDER:
            self._add_section(key, list(getattr(recap, key, None) or []))
        self._body.show()

    # ------------------------------------------------------------------ 查（测试与页面用）

    def header_text(self) -> str:
        return "" if self._header.isHidden() else self._header.text()

    def section_texts(self, key: str) -> List[str]:
        """某一段摆出来的字：每条一项（正文、元信息、免责行用换行连着）；空段是那一句空态。"""
        return list(self._texts.get(key, []))

    def all_texts(self) -> List[str]:
        out: List[str] = []
        for w in self._body.findChildren(QLabel):
            if w.text():
                out.append(w.text())
        return out

    def rows(self) -> List[ClickRow]:
        return list(self._rows)

    # ------------------------------------------------------------------ 内部

    def _reset(self) -> None:
        for w in self._section_widgets:
            self._body_col.removeWidget(w)
            w.hide()
            w.setParent(None)
            w.deleteLater()
        self._section_widgets = []
        self._rows = []
        self._texts = {}
        self._recap = None
        self._header.hide()
        self._header.setText("")
        self._body.hide()

    def _add_section(self, key: str, items: List[Any]) -> None:
        box = QWidget(self._body)
        col = QVBoxLayout(box)
        col.setContentsMargins(0, T.px(8), 0, 0)
        col.setSpacing(T.px(2))
        head = QLabel(present.RECAP_TITLES.get(key, key))
        head.setObjectName("recapSectionTitle")
        head.setTextFormat(Qt.TextFormat.PlainText)
        col.addWidget(head)
        if key == "open_questions":
            note = QLabel(present.OPEN_QUESTIONS_NOTE)
            note.setObjectName("customerHint")
            note.setTextFormat(Qt.TextFormat.PlainText)
            note.setWordWrap(True)
            col.addWidget(note)
        texts: List[str] = []
        for item in items:
            row, text = (self._todo_row(box, item) if key == "todos_open"
                         else self._item_row(box, item))
            if row is None:
                continue
            col.addWidget(row)
            self._rows.append(row)
            texts.append(text)
        if not texts:
            empty = QLabel(present.RECAP_EMPTY.get(key, ""))
            empty.setObjectName("customerHint")
            empty.setTextFormat(Qt.TextFormat.PlainText)
            empty.setWordWrap(True)
            col.addWidget(empty)
            texts.append(empty.text())
        self._texts[key] = texts
        self._body_col.addWidget(box)
        self._section_widgets.append(box)

    def _make_row(self, parent: QWidget, mid: Any) -> ClickRow:
        clickable = isinstance(mid, int) and not isinstance(mid, bool)
        row = ClickRow("recapItem", parent, clickable=clickable)
        if clickable:
            row.setToolTip(f"去「会话记录」看记录 #{mid}")
            row.clicked.connect(lambda m_id=mid: self.meeting_requested.emit(m_id))
        return row

    def _item_row(self, parent: QWidget, item: Any):
        text = present.plain(getattr(item, "text", None))
        if not text:
            return None, ""
        row = self._make_row(parent, getattr(item, "meeting_id", None))
        col = QVBoxLayout(row)
        col.setContentsMargins(T.px(8), T.px(5), T.px(8), T.px(5))
        col.setSpacing(T.px(1))
        col.addWidget(_plain_label(text, "recapText"))
        parts = [text]
        meta = present.recap_item_meta(item)
        if meta:
            col.addWidget(_plain_label(meta, "recapMeta"))
            parts.append(meta)
        if getattr(item, "is_verbatim", False) is not True:
            col.addWidget(_plain_label(present.NOT_VERBATIM_NOTE, "recapMeta"))
            parts.append(present.NOT_VERBATIM_NOTE)
        return row, "\n".join(parts)

    def _todo_row(self, parent: QWidget, card: Any):
        title = present.plain(getattr(card, "title", None)) or present.UNKNOWN
        row = self._make_row(parent, getattr(card, "meeting_id", None))
        col = QVBoxLayout(row)
        col.setContentsMargins(T.px(8), T.px(5), T.px(8), T.px(5))
        col.setSpacing(T.px(1))
        col.addWidget(_plain_label(title, "recapText"))
        parts = [title]
        meta = present.recap_todo_meta(card)
        if meta:
            col.addWidget(_plain_label(meta, "recapMeta"))
            parts.append(meta)
        return row, "\n".join(parts)
