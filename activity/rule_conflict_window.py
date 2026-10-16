"""规则冲突对照窗（2026-10-12 用户：「需要有一个办法搞清楚AI规则之间的冲突具体在哪里，可以有一个小窗口，
左边放原文，右边放和其起冲突的规则，让用户可以对照着改」）。

「AI 规矩」页签选中一条有冲突的规则，冲突框里点「对照着改」开这扇窗（非模态，开着照样能看列表）：
- 顶上一行是冲突种类与理由（2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒（铁律 12 延伸）——原先前面挂的
  「AI 看出来的，需人工核实」「程序查出来的」两种署名都摘了，护栏那一栏的「（规则推翻不了它）」也删了）；
- 左栏 = 选中的这一条，右栏 = 和它冲突的那一条（这一条和几条冲突，右栏顶上一个下拉换着看）；每栏标题框 + 正文框 +
  一行数据（用在哪、状态、来源），**打架的那一句标亮**——体检里模型逐字摘的、程序核过的那一句
  （`bll/rules/audit.Finding.a_text / b_text`），改着字时跟着重找，改没了就不标；
- 每栏一颗「保存这一条」：与编辑区「保存」走同一条路（`PagesPanel.save_rule_text`：AI 定阶段级别 → 写入口），
  有「审核确认」的当场生效、没有的存成待确认（用户拍板）；存完面板刷新、体检重跑，这扇窗跟着重摆，
  这一对不再打架就写「这一对没有再查出冲突。」；
- 护栏那一栏、程序执行的规则（正文由程序按参数写）只读，没有保存键；
- 底下「留左边这条」「留右边这条」「不算冲突」转调面板原有的二选一与「不算冲突」（闸门、口径一个字不另写）。

窗口只摆、只转交，判据与写库全在面板与 `bll/rules/store`（零业务逻辑，同格式页「转换规则」小窗那条口径）。
字只有名字、数据与结果（铁律 12）。纯文字，无 emoji 无象形字符（铁律 5）。
"""

from __future__ import annotations

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.line_icons import token_color

TITLE = "规则冲突对照"
#: 这一对在新的体检结果里不见了（改过之后不再打架、判过「不算冲突」、二选一了）
NO_LONGER_TEXT = "这一对没有再查出冲突。"
GONE_TEXT = "这一条已经不在列表里了。"


def identity(page) -> tuple:
    """认一条规则：库里的按规则编号（改过之后编号从 ver:N 变成 rule:N，规则编号不变），文件里的按归属 + slug，
    护栏按护栏编号。"""
    if page is None:
        return ()
    if str(page.id or "").startswith("guard:"):
        return ("guard", page.id)
    if page.db_id is not None:
        return ("db", int(page.db_id))
    return ("slug", page.owner or "", page.slug)


def find_span(text: str, quote: str) -> tuple[int, int]:
    """`quote` 在 `text` 里的位置（中间的空白可多可少，同 `audit.verified_quote` 那个口径）；找不到 (-1, -1)。"""
    chars = [c for c in str(quote or "") if not c.isspace()]
    if not chars:
        return -1, -1
    pattern = r"\s*".join(re.escape(c) for c in chars)
    m = re.search(pattern, str(text or ""))
    return (m.start(), m.end()) if m else (-1, -1)


class RulePane(QWidget):
    """一栏：名字 + 标题框 + 一行数据 + 正文框 + 保存键。"""

    save_requested = Signal()

    def __init__(self, name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(T.px(6))
        self.head = QHBoxLayout()
        self.head.setSpacing(T.px(6))
        self.name = QLabel(name)
        self.name.setProperty("class", "formSectionTitle")
        self.head.addWidget(self.name)
        self.head.addStretch(1)
        col.addLayout(self.head)
        self.title = QLineEdit()
        self.title.setObjectName("ruleConflictTitle")
        self.title.setAccessibleName("标题")
        col.addWidget(self.title)
        self.meta = QLabel("")
        self.meta.setObjectName("ruleConflictMeta")
        self.meta.setProperty("class", "infoText")
        self.meta.setWordWrap(True)
        self.meta.setTextFormat(Qt.TextFormat.PlainText)
        col.addWidget(self.meta)
        self.body = QPlainTextEdit()
        self.body.setObjectName("ruleConflictBody")
        self.body.setAccessibleName("正文")
        self.body.textChanged.connect(self._rehighlight)
        col.addWidget(self.body, 1)
        self.save_btn = QPushButton("保存这一条")
        set_btn_role(self.save_btn, "primary")
        self.save_btn.clicked.connect(self.save_requested)
        keys = QHBoxLayout()
        keys.addStretch(1)
        keys.addWidget(self.save_btn)
        col.addLayout(keys)
        self.page = None
        self._quote = ""
        self._shown: tuple = ()

    def dirty(self) -> bool:
        """人改过、还没存。"""
        return bool(self._shown) and (self.title.text(), self.body.toPlainText()) != self._shown[1:]

    def show_rule(self, page, quote: str, *, editable: bool, meta: str) -> None:
        """摆一条。人正在改的就是这一条（身份相同、改过没存）时只换标亮与数据，不冲掉人敲的字。"""
        same = bool(self._shown) and self._shown[0] == identity(page)
        self.page = page
        self._quote = str(quote or "")
        self.meta.setText(meta)
        if page is None:
            self.title.clear()
            self.body.clear()
            self._shown = ()
        elif not (same and self.dirty()):
            self.title.setText(page.title)
            self.body.setPlainText(page.body)
            self._shown = (identity(page), page.title, page.body)
        for w in (self.title, self.body):
            w.setReadOnly(not editable)
        self.save_btn.setVisible(editable)
        self._rehighlight()

    def mark_saved(self, page) -> None:
        """存成了：以后按这一份认「改过没有」。"""
        self.page = page
        self._shown = (identity(page), self.title.text(), self.body.toPlainText())

    def _rehighlight(self) -> None:
        start, end = find_span(self.body.toPlainText(), self._quote)
        if start < 0:
            self.body.setExtraSelections([])
            return
        cursor = QTextCursor(self.body.document())
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        fmt = QTextCharFormat()
        fmt.setBackground(token_color("state.errorSoft"))
        sel = QTextEdit.ExtraSelection()
        sel.cursor = cursor
        sel.format = fmt
        self.body.setExtraSelections([sel])


class RuleConflictWindow(QDialog):
    """对照窗。`panel` 是「AI 规矩」页签那个 `PagesPanel`。"""

    def __init__(self, panel, page) -> None:
        super().__init__(panel.window())
        self.setObjectName("ruleConflictWindow")
        self.setWindowTitle(TITLE)
        self.setModal(False)
        self._panel = panel
        self._left_ident = identity(page)
        self._left_ref = page.id
        self._right_ident: tuple = ()
        self._hits: list = []
        #: 正在存的是哪一栏（`rule_saved` 回来时认）
        self._saving = None

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(16), T.px(16), T.px(16))
        col.setSpacing(T.px(10))
        self.why = QLabel("")
        self.why.setObjectName("ruleConflictWhy")
        self.why.setProperty("class", "infoText")
        self.why.setWordWrap(True)
        self.why.setTextFormat(Qt.TextFormat.PlainText)
        self.why.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        col.addWidget(self.why)

        self.left = RulePane("这一条")
        self.right = RulePane("和它冲突的")
        self.others = QComboBox()
        self.others.setObjectName("ruleConflictOthers")
        self.others.setAccessibleName("和它冲突的")
        self.others.currentIndexChanged.connect(lambda _i: self._show_hit())
        self.right.head.insertWidget(1, self.others, 1)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.addWidget(self.left)
        split.addWidget(self.right)
        col.addWidget(split, 1)
        self.left.save_requested.connect(lambda: self._save(self.left))
        self.right.save_requested.connect(lambda: self._save(self.right))

        keys = QHBoxLayout()
        keys.setSpacing(T.px(6))
        self.keep_left_btn = QPushButton("留左边这条")
        self.keep_right_btn = QPushButton("留右边这条")
        self.dismiss_btn = QPushButton("不算冲突")
        for b, role in ((self.keep_left_btn, "ghost"), (self.keep_right_btn, "ghost"), (self.dismiss_btn, "ghost")):
            set_btn_role(b, role)
            keys.addWidget(b)
        keys.addStretch(1)
        self.close_btn = QPushButton("关闭")
        set_btn_role(self.close_btn, "ghost")
        self.close_btn.clicked.connect(self.close)
        keys.addWidget(self.close_btn)
        col.addLayout(keys)
        self.keep_left_btn.clicked.connect(lambda: self._keep(True))
        self.keep_right_btn.clicked.connect(lambda: self._keep(False))
        self.dismiss_btn.clicked.connect(self._dismiss)

        self.result = QLabel("")
        self.result.setObjectName("ruleConflictResult")
        self.result.setProperty("class", "infoText")
        self.result.setWordWrap(True)
        col.addWidget(self.result)

        panel.rule_saved.connect(self._on_saved)
        self.resize(T.px(1040), T.px(640))
        wire_button_cursors(self)
        self.reload()

    # ---- 摆 ----

    def show_for(self, page) -> None:
        """换成另一条（窗口开着时在列表里选了另一条、又点了「对照着改」）。"""
        self._left_ident, self._left_ref, self._right_ident = identity(page), page.id, ()
        self.result.clear()
        self.reload()

    def _pick_left(self):
        cands = self._panel.rules_matching(self._left_ident)
        if not cands:
            return None
        with_hits = [p for p in cands if self._panel.related_conflicts(p.id)]
        pool = with_hits or cands
        return next((p for p in pool if p.id == self._left_ref), pool[0])

    def reload(self) -> None:
        """按面板现在的列表与体检结果重摆（面板刷新、体检结果回来、存完都调）。"""
        left = self._pick_left()
        if left is None:
            self.why.setText(GONE_TEXT)
            self._hits = []
            self.left.show_rule(None, "", editable=False, meta="")
            self._fill_others()
            self._show_hit()
            return
        self._left_ref = left.id
        self._hits = list(self._panel.related_conflicts(left.id))
        self._fill_others()
        self._show_hit()

    def _fill_others(self) -> None:
        self.others.blockSignals(True)
        self.others.clear()
        want = 0
        for i, hit in enumerate(self._hits):
            other = self._panel.conflict_side(hit.other)
            name = other.title if other is not None else "另一条"
            self.others.addItem(f"{hit.kind}：{name}", i)
            if self._right_ident and identity(other) == self._right_ident:
                want = i
        if self._hits:
            self.others.setCurrentIndex(want)
        self.others.blockSignals(False)
        self.others.setVisible(len(self._hits) > 1)

    def _current_hit(self):
        i = self.others.currentIndex()
        return self._hits[i] if 0 <= i < len(self._hits) else None

    def _show_hit(self) -> None:
        left = self._pick_left()
        hit = self._current_hit()
        review = self._panel.can_review_rules()
        if hit is None:
            if left is not None:
                self.why.setText(NO_LONGER_TEXT)
            self.left.show_rule(left, "", editable=self._editable(left), meta=self._meta(left))
            # 右边照摆刚才那一条（不再打架了，人可能还想再看一眼），找不到就摆原来那一份
            again = self._panel.rules_matching(self._right_ident) if self._right_ident else []
            right = again[0] if again else self.right.page
            self.right.show_rule(right, "", editable=self._editable(right), meta=self._meta(right))
            for b in (self.keep_left_btn, self.keep_right_btn, self.dismiss_btn):
                b.setVisible(False)
            return
        right = self._panel.conflict_side(hit.other)
        self._right_ident = identity(right)
        # 只摆冲突本身：「程序查出来的：」「AI 看出来的，需人工核实：」两种署名 2026-10-15 都摘了（铁律 12 延伸）
        if hit.by == "program":
            self.why.setText(hit.why)
        else:
            self.why.setText(f"{hit.kind}——{hit.why}")
        f = hit.finding
        quote_left = quote_right = ""
        if f is not None:
            quote_left, quote_right = (f.a_text, f.b_text) if f.a == left.id else (f.b_text, f.a_text)
        self.left.show_rule(left, quote_left, editable=self._editable(left), meta=self._meta(left))
        self.right.show_rule(right, quote_right, editable=self._editable(right), meta=self._meta(right))
        guard = right is not None and str(right.id).startswith("guard:")
        for b in (self.keep_left_btn, self.keep_right_btn):
            b.setVisible(not guard and right is not None)
            b.setEnabled(review)
        self.dismiss_btn.setVisible(hit.by == "ai")
        self.dismiss_btn.setEnabled(review)

    @staticmethod
    def _editable(page) -> bool:
        """护栏、程序执行的规则（正文由程序按参数写）不在这里改。"""
        if page is None or str(page.id or "").startswith("guard:"):
            return False
        return (page.extra or {}).get("enforce") != "program"

    @staticmethod
    def _meta(page) -> str:
        if page is None:
            return ""
        if str(page.id or "").startswith("guard:"):
            return "程序护栏"
        from bll.knowledge.model import FEATURE_ZH, LAYOUT_ZH, SOURCE_ZH, STATUS_ZH

        bits = [f"用在：{FEATURE_ZH.get(page.feature, page.feature)}"]
        if page.layout not in ("", "any"):
            bits.append(f"单据：{LAYOUT_ZH.get(page.layout, page.layout)}")
        bits.append(STATUS_ZH.get(page.status, page.status))
        bits.append(SOURCE_ZH.get(page.source, page.source))
        if page.db_id is not None:
            bits.append(f"编号 {page.db_id}")
        return "　".join(b for b in bits if b)

    # ---- 动作 ----

    def _save(self, pane: RulePane) -> None:
        if pane.page is None or self._saving is not None:
            return
        self._saving = pane
        self.result.setText("正在存……")
        self._panel.save_rule_text(pane.page, pane.title.text(), pane.body.toPlainText())

    def _on_saved(self, page, said: str) -> None:
        pane = self._saving
        if pane is None:
            return                     # 编辑区那边存的，不是这扇窗
        self._saving = None
        self.result.setText(said)
        if page is not None and pane is not None:
            pane.mark_saved(page)
            if pane is self.left:
                self._left_ident, self._left_ref = identity(page), page.id
            else:
                self._right_ident = identity(page)
        self.reload()

    def _keep(self, keep_left: bool) -> None:
        hit = self._current_hit()
        left = self._pick_left()
        if hit is None or left is None:
            return
        self.result.setText(self._panel.resolve_pair(left, self._panel.conflict_side(hit.other), hit,
                                                     keep_first=keep_left))
        self.reload()

    def _dismiss(self) -> None:
        hit = self._current_hit()
        left = self._pick_left()
        if hit is None or left is None:
            return
        self.result.setText(self._panel.dismiss_hit(left, self._panel.conflict_side(hit.other), hit))
        self.reload()
