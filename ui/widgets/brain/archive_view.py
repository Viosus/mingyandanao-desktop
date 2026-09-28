# -*- coding: utf-8 -*-
"""「会话记录 · 团队共享」：销售共享出来的记录，按月份分组的只读卡片列表与一场的总结（2026-09-27 第二轮 S7）。

服务器那边叫 archive（`GET /api/archive/meetings`、`/api/archive/meetings/{mid}`），**只有运营管理账号能看**；
取数、403 怎么说、分页都归页面（`activity/meetings_activity.py`），这里只负责摆、点了只发信号。

只读，而且只能只读
------------------
- 没有播放、编辑、删除、共享、重新生成、本场信息，也没有「···」菜单：那几个端点对别人录的场一律回 404
  （服务器 `meetings.py::_visible_meeting` 只认录音的本人，管理员也一样）。摆一颗点了必错的键，
  比不摆糟——所以一颗都不摆，详情里恒摆一条说明（`ARCHIVE_NO_AUDIO_NOTE`），不看 `has_audio`：
  有没有录音，电脑版这里都放不了。
- 唯一的动作是「复制总结」（发 `copy_requested`，页面把纯文字放进剪贴板）。总结正文放在只读的
  QPlainTextEdit 里，关掉了它自带的右键菜单（那是一份英文菜单，而且团队视图约定没有菜单），
  选中后 Ctrl+C 照样能复制。详情里能选中的标题、副行与那条说明同样关掉了右键菜单
  （2026-09-27 复核 #37：它们右键会弹同一份英文「Copy / Select All」），选中复制照旧。

口径
----
- **键是 `meeting_id` 不是 `id`**（`models.ArchiveItem`）：会话记录那边的 `VisitList` / `group_children`
  按 `id` 认、还会做父子归组，这里不复用它，按服务器给的顺序（录音时间倒序）逐张摆。
- 字全从 `bll.brain.present` 拿：标题 `archive_title`（主题优先，没有用客户名）、淡字行
  `archive_sub_line`——**时长恒写「未提供」**，服务器给的 `duration_text` 是起止一减、对导入的录音是
  上传花的时间，不显示（理由写在那个函数上）。
- 服务器的字（主题、标签、客户名、销售名、总结）一律先过 `present.plain()`，标签一律
  `Qt.TextFormat.PlainText`；总结原文是 Markdown（`# 记录 #N`、`> 免责`、`## 纪要`、`- [x]`……），
  上屏前同样过 `plain()`，复制出去的与屏幕上的是同一份。
- 小件（`ElideLabel` / `TagFlow` / `MiniIcon`、说明条 `_Bar` 与 `_flow` / `_label`）借会话记录那两个
  模块的，不改它们的签名；样式在 `ui/styles/pages/meetings.qss`（`#archiveCard` 一族，月份头、标签、
  时间沿用 `visit*` 那几条）。
"""

from __future__ import annotations

from typing import Any, List, Optional, Sequence

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from bll.brain import present
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role
from ui.widgets.brain.visit_detail import _Bar, _flow, _label
from ui.widgets.brain.visit_list import ElideLabel, MiniIcon, TagFlow
from ui.widgets.line_icons import IconButton

#: 详情里恒摆的那一条：管理员也放不了别人的录音（只说服务器的规矩，不猜别的原因）
ARCHIVE_NO_AUDIO_NOTE = "别人共享的录音在电脑版放不了：明言大脑服务器只让录音的本人回放。"
#: 唯一的动作键（图标键，读屏名是这四个字）
COPY_SUMMARY_LABEL = "复制总结"
COPY_SUMMARY_TIP = "复制总结：把这场的总结复制到剪贴板（纯文字）"
#: 服务器给的总结是空的：正文框里写这一句，复制键灰着说为什么
ARCHIVE_SUMMARY_EMPTY = "这场共享记录没有总结正文。"
COPY_SUMMARY_EMPTY_TIP = "这场共享记录没有总结正文，没有可复制的"
#: 卡片右下角那颗「看」的字（整张卡都能点，这只是告诉人点了是什么）
OPEN_SUMMARY = "查看总结"


def _get(m: Any, key: str, default: Any = None) -> Any:
    if m is None:
        return default
    if isinstance(m, dict):
        return m.get(key, default)
    return getattr(m, key, default)


def _mid_of(item: Any) -> Optional[int]:
    """一场共享记录的编号：`meeting_id`（服务器的键），没有再看 `id`（别名）；布尔不算。"""
    for key in ("meeting_id", "id"):
        v = _get(item, key)
        if isinstance(v, int) and not isinstance(v, bool):
            return v
    return None


def _customer_line(item: Any) -> str:
    """挂在哪家客户名下（已过 `plain()`）。有主题时标题是主题，客户名挪到这里；
    标题已经是客户名（没主题）就不再重复。"""
    customer = present.customer_name_for(item)
    return "" if customer == present.archive_title(item) else customer


# ── 一张卡 ────────────────────────────────────────────────────────────────

class ArchiveCard(QFrame):
    """一场共享记录的卡片：标题、淡字行（销售 / 时长 / 共享时间）、主题标签、客户、录音时间。
    整张可点，点了发 `open_requested(meeting_id)`；没有别的键。"""

    open_requested = Signal(int)

    def __init__(self, item: Any, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("archiveCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._item = item
        self._mid = _mid_of(item)

        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(14), T.px(12), T.px(12), T.px(10))
        v.setSpacing(T.px(6))

        self._title = ElideLabel(present.archive_title(item), "archiveCardTitle")
        v.addWidget(self._title)
        self._sub = ElideLabel(present.archive_sub_line(item), "archiveCardSub")
        v.addWidget(self._sub)

        self._topics = TagFlow()
        topics = present.topic_tags(item)
        self._topics.set_tags([(t, "visitTopicTag") for t in topics])
        self._topics.setVisible(bool(topics))
        v.addWidget(self._topics)

        bottom = QHBoxLayout()
        bottom.setSpacing(T.px(6))
        self._customer = TagFlow()
        customer = _customer_line(item)
        self._customer.set_tags([(customer, "visitTag")] if customer else [])
        bottom.addWidget(self._customer, 1)
        bottom.addWidget(MiniIcon("history", "text.faint"), 0, Qt.AlignmentFlag.AlignVCenter)
        self._when = _label(f"{present.when_label(_get(item, 'started_at'))} 录音", "visitWhen")
        bottom.addWidget(self._when, 0, Qt.AlignmentFlag.AlignVCenter)
        self._open_label = _label(OPEN_SUMMARY, "visitOpenLink")
        bottom.addWidget(self._open_label, 0, Qt.AlignmentFlag.AlignVCenter)
        v.addLayout(bottom)

    # ------------------------------------------------------------------ 查（页面与测试用）

    def item(self) -> Any:
        return self._item

    def mid(self) -> Optional[int]:
        return self._mid

    def title_text(self) -> str:
        return self._title.full_text()

    def sub_text(self) -> str:
        return self._sub.full_text()

    def tag_texts(self) -> List[str]:
        """本场主题标签（已过 `plain()`）。"""
        return self._topics.texts()

    def customer_text(self) -> str:
        texts = self._customer.texts()
        return texts[0] if texts else ""

    def when_text(self) -> str:
        return self._when.text()

    # ------------------------------------------------------------------ 点

    def _open(self) -> None:
        if self._mid is not None:
            self.open_requested.emit(self._mid)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        # position()：Qt6 的写法（pos() 已标废弃）；Win7 垫片把它转成 Qt5 的 localPos()
        if event.button() == Qt.MouseButton.LeftButton \
                and self.rect().contains(event.position().toPoint()):
            self._open()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self._open()
            event.accept()
            return
        super().keyPressEvent(event)


# ── 整张列表 ──────────────────────────────────────────────────────────────

class ArchiveList(QScrollArea):
    """按月份分组的共享记录卡片，末尾一颗「加载更多」。`set_items(已筛好的那几场)`。"""

    open_requested = Signal(int)
    more_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("archiveList")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("archiveListBody")
        self._v = QVBoxLayout(body)
        self._v.setContentsMargins(0, 0, T.px(4), T.px(12))
        self._v.setSpacing(T.px(8))
        self._rows = QVBoxLayout()
        self._rows.setSpacing(T.px(8))
        self._v.addLayout(self._rows)
        self._more_btn = QPushButton("加载更多")
        self._more_btn.setObjectName("visitLoadMore")
        set_btn_role(self._more_btn, "muted")
        self._more_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._more_btn.clicked.connect(self.more_requested)
        self._more_btn.hide()
        self._v.addWidget(self._more_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        self._v.addStretch(1)
        self.setWidget(body)
        self._cards: List[ArchiveCard] = []
        self._months: List[QLabel] = []
        self._sig: List[Any] = []

    # ------------------------------------------------------------------ 摆

    def set_items(self, items: Sequence[Any], *, today=None, force: bool = False) -> None:
        """按服务器给的顺序（录音时间倒序）逐张摆，录音月份变了就插一行月份头。
        摆的东西跟上一次一模一样（编号与服务器原样回来的那一份都没变）就不重建，滚动位置尽量保住。"""
        items = list(items)
        sig = [(_mid_of(it), _get(it, "raw")) for it in items]
        if not force and sig == self._sig and len(self._cards) == len(items):
            return
        self._sig = sig
        bar = self.verticalScrollBar()
        keep = bar.value()
        self._clear()
        last_month = None
        for it in items:
            month = present.month_key(_get(it, "started_at"), today=today)
            if month != last_month:
                head = _label(month, "visitMonth")
                self._rows.addWidget(head)
                self._months.append(head)
                last_month = month
            card = ArchiveCard(it)
            card.open_requested.connect(self.open_requested)
            self._rows.addWidget(card)
            self._cards.append(card)

        def restore() -> None:
            bar.setValue(min(keep, bar.maximum()))

        restore()
        QTimer.singleShot(0, restore)

    def _clear(self) -> None:
        while self._rows.count():
            item = self._rows.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self._cards = []
        self._months = []

    def set_more(self, text: str = "", *, visible: bool = False, enabled: bool = True,
                 tip: str = "") -> None:
        """末尾那颗「加载更多（共 N 场）」（同会话记录列表那一颗）。"""
        self._more_btn.setText(text or "加载更多")
        self._more_btn.setEnabled(bool(enabled))
        self._more_btn.setToolTip(tip if not enabled else "")
        self._more_btn.setVisible(bool(visible))

    # ------------------------------------------------------------------ 查

    def cards(self) -> List[ArchiveCard]:
        return list(self._cards)

    def card_for(self, mid: int) -> Optional[ArchiveCard]:
        for c in self._cards:
            if c.mid() == mid:
                return c
        return None

    def first_item(self) -> Any:
        return self._cards[0].item() if self._cards else None

    def month_headers(self) -> List[str]:
        return [h.text() for h in self._months]

    def more_button(self) -> QPushButton:
        return self._more_btn


# ── 一场的总结 ────────────────────────────────────────────────────────────

class ArchiveDetailView(QWidget):
    """一场共享记录：抬头、恒摆的「放不了录音」说明、「复制总结」、只读的总结正文。
    `set_detail(ArchiveDetail)` 摆出来；`clear()` 什么都不摆（还没取回来 / 取失败了）。"""

    copy_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("archiveDetail")
        self._detail: Any = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, T.px(6), T.px(12))
        outer.setSpacing(T.px(10))

        self._head = QWidget()
        self._head_v = QVBoxLayout(self._head)
        self._head_v.setContentsMargins(0, 0, 0, 0)
        self._head_v.setSpacing(T.px(6))
        # 标题、副行、说明条都能选中复制（Ctrl+C），但右键不弹 Qt 自带的英文「Copy / Select All」
        # 菜单：团队视图约定没有菜单（2026-09-27 复核 #37，同下面总结正文那一格）
        self._title = _flow("", "visitDetailTitle")
        self._title.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self._head_v.addWidget(self._title)
        self._sub = _flow("", "visitDetailSub")
        self._sub.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self._head_v.addWidget(self._sub)
        self._topics = TagFlow()
        self._head_v.addWidget(self._topics)
        outer.addWidget(self._head)

        self._note_bar = _Bar("info")
        note = _flow(ARCHIVE_NO_AUDIO_NOTE, "visitBarText")
        note.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self._note_bar.v.addWidget(note)
        outer.addWidget(self._note_bar)

        actions = QWidget()
        row = QHBoxLayout(actions)
        row.setContentsMargins(0, T.px(2), 0, T.px(2))
        row.setSpacing(T.px(8))
        self._btn_copy = IconButton("copy", COPY_SUMMARY_TIP, label=COPY_SUMMARY_LABEL)
        self._btn_copy.clicked.connect(self.copy_requested)
        row.addWidget(self._btn_copy)
        row.addStretch(1)
        self._actions = actions
        outer.addWidget(actions)

        self._summary = QPlainTextEdit()
        self._summary.setObjectName("archiveSummary")
        self._summary.setReadOnly(True)
        self._summary.setUndoRedoEnabled(False)
        # 自带的右键菜单是英文的「Copy / Select All」，团队视图也约定没有菜单；选中后 Ctrl+C 照样能用
        self._summary.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        outer.addWidget(self._summary, 1)
        self.clear()

    # ------------------------------------------------------------------ 摆

    def clear(self) -> None:
        self._detail = None
        self._title.setText("")
        self._sub.setText("")
        self._topics.set_tags([])
        self._head.hide()
        self._note_bar.hide()
        self._actions.hide()
        self._summary.setPlainText("")
        self._summary.hide()

    def set_detail(self, detail: Any) -> None:
        """摆一场（`models.ArchiveDetail`）；给 None 等于 `clear()`。"""
        if detail is None:
            self.clear()
            return
        self._detail = detail
        item = _get(detail, "item")
        mid = _mid_of(item)
        self._title.setText(present.archive_title(item))
        sub = []
        customer = _customer_line(item)
        if customer:
            sub.append(customer)
        sub.append(present.archive_sub_line(item))
        if mid is not None:
            sub.append(f"记录 #{mid}")
        started = present.minute_label(_get(item, "started_at"))
        sub.append(f"录音 {started}" if started else f"录音时间{present.UNKNOWN}")
        self._sub.setText("　".join(sub))
        topics = present.topic_tags(item)
        self._topics.set_tags([(t, "visitTopicTag") for t in topics])
        self._topics.setVisible(bool(topics))
        text = present.plain(_get(detail, "summary_text"))
        self._summary.setPlainText(text or ARCHIVE_SUMMARY_EMPTY)
        self._btn_copy.setEnabled(bool(text))
        self._btn_copy.setToolTip(COPY_SUMMARY_TIP if text else COPY_SUMMARY_EMPTY_TIP)
        self._head.show()
        self._note_bar.show()
        self._actions.show()
        self._summary.show()

    # ------------------------------------------------------------------ 查（页面与测试用）

    def detail(self) -> Any:
        return self._detail

    def summary_text(self) -> str:
        """正文框里现在摆的字（已过 `plain()`；空总结时是 `ARCHIVE_SUMMARY_EMPTY`）。"""
        return self._summary.toPlainText()

    def title_text(self) -> str:
        return self._title.text()

    def sub_text(self) -> str:
        return self._sub.text()

    def tag_texts(self) -> List[str]:
        return self._topics.texts()

    def copy_button(self) -> IconButton:
        return self._btn_copy

    def summary_widget(self) -> QPlainTextEdit:
        return self._summary

    def visible_texts(self) -> List[str]:
        """现在摆着的全部文字（标签、按钮上的字，外加总结正文），按控件建的顺序。"""
        out: List[str] = []
        for w in self.findChildren(QWidget):
            if not w.isVisibleTo(self):
                continue
            if isinstance(w, (QLabel, QPushButton)) and w.text():
                out.append(w.text())
        if not self._summary.isHidden():
            out.append(self.summary_text())
        return out
