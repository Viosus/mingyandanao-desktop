"""资源页文件夹里的「AI收件箱」页签（2026-09-28）。

只摆一份 `bll/inbox/service.InboxResult`，业务一件不做：填写、确认、撤回、打开出处、让 AI 读、重新核对、
停止都发信号交给资源页（`activity/orders_activity.py`）去办，那边再交给 `bll/inbox/answers` 与
`activity/inbox_board`。

摆法：
- 顶上一句结论（`InboxResult.summary()`）+ 转圈 + 停止 + 图标键（复制追问清单 / 让 AI 读一遍 / 重新核对，
  收件规则开关打开时多一颗「收件规则」，跳到知识库「AI 规矩」并筛好「收件核对」）；
- 一棵树：没收到 / 有冲突 / 可推断 / 已收到 / 不算缺 / 不用问·待定·可不填（后两组缺省收起，2026-10-04 起
  「不算缺」由 `bll/inbox/service` 分出）、工厂能不能做、说明。
  每行三列：项 | 值 | 从哪来。**规则依据、原文片段、哪几行要问，一律放悬停**（铁律 12：界面只写名字、数据、结果）。
- 双击：没收到 / 没收齐 / 有冲突 / 可推断 → 补答小窗；已收到 → 打开出处那份文件。右键菜单同几样。
纯文字（铁律 5）。

「不算缺」（2026-10-04 用户拍板「是否无关紧要用户也需要判断」，判法在 `bll/inbox/policy.py`）：
- 右键按行摆：「不算缺…」（现在算缺、判得的行，`excusable`）/「撤回不算缺」（这一单那一格还在就有——被证据盖过去的
  也撤得掉，评审第 16 条）/「这一单还是要问」（按收件规则放过的行）/「撤回要问」/「看规则」（有规则编号或待审核规则的行）。
  可推断行的菜单不变（填写… / 确认）。填写窗里也有一颗「不算缺」。
- 「不算缺…」弹 `ui/widgets/inbox_excuse_dialog.InboxExcuseDialog`：窗里要的数据（开关、客户、条件能摆的值、
  没读到的文件、试跑、规则全文）由资源页经 `excuse_context(key)` 交进来，这里只管弹窗与把人的选择发出去
  （`excuse_requested`）——这一份控件不做业务。测试缝同补答小窗：`exec_dialogs=False` + `excuse_hook`。
- 「从哪来」那一格：被放过的写「按规则「…」」或「人工（谁）」；悬停接上 `rule_notes`（按哪条规则、谁几号确认、
  理由、这一单人工判的、待审核的、要等哪一项定下来——都是数据）。`_signature` 带上这几格，判完之后状态与值都没变，
  不带的话页签不重摆，人看到的就是点了没反应。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QMenu,
                               QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.busy_spinner import BusySpinner
from ui.widgets.line_icons import IconButton
from ui.widgets.tips import bare_placeholder, item_data_tip

_ROLE = Qt.ItemDataRole.UserRole
_COLUMNS = ("项", "值", "从哪来")

#: 能补答的状态
_ASKABLE = ("missing", "partial", "conflict", "inferred", "manual", "confirmed")


def _group_key(text: str) -> str:
    """分组的名字（去掉后面的条数与结论），重摆时按它记住哪几组展开着。"""
    import re

    return re.split("[（：]", str(text or ""), maxsplit=1)[0]


def _relaxed(r) -> tuple:
    """收件规则与这一单的人工判断改过的那几格（`policy.apply` 写的）。老结果（没套过规则的）各格都是缺省值。"""
    return (getattr(r, "required", None), bool(getattr(r, "partial_ok", False)), getattr(r, "excused_kind", ""),
            getattr(r, "excused_by", ""), getattr(r, "waived_by", ""), getattr(r, "asked_by", ""),
            tuple(getattr(r, "rule_ids", ()) or ()), tuple(getattr(r, "pending_rules", ()) or ()),
            tuple(getattr(r, "waiting_rules", ()) or ()), bool(getattr(r, "excusable", False)),
            tuple(getattr(r, "rule_notes", ()) or ()))


def _signature(result, ai_said: str) -> tuple:
    """这一份摆出来是什么样（比「要不要重摆」用）：每一项的状态、值、出处、说明、算不算缺的那几格，外加结论与说明页。
    「算不算缺」那几格必须在里面（2026-10-04）：标了「不算缺」之后状态与值一个字没变，不带它们页签就不重摆。"""
    items = tuple((r.spec.key, r.status, r.value, r.note, _sources(r.evidences),
                   tuple((e.value, e.quote, e.rule) for e in r.evidences), _relaxed(r),
                   bool(getattr(r.spec, "important", False))) for r in result.items)
    cap = result.capability
    cap_sig = (cap.summary, tuple((g.config, g.status, g.lines, tuple(g.reasons)) for g in cap.groups),
               len(cap.missing)) if cap is not None else None
    # 产品明细与尺寸展开的那几行（2026-10-14）：读后记录多读出一行、改了一个尺寸，状态与值可能都没变
    products = tuple(getattr(result, "products", None) or ())
    # 工艺审核逐片那一组（2026-10-19）：参数表读出来之后每一片的结论会变，别的一个字都没变
    rv = getattr(result, "review", None)
    rv_sig = (rv.summary, rv.note, tuple(rv.missing),
              tuple((r.no, r.size, r.name, r.status, tuple(r.reasons)) for r in rv.rows)) if rv is not None else None
    return (result.order_id, result.summary(), items, cap_sig, tuple(result.notes), ai_said, products, rv_sig)


def _sources(evidences) -> str:
    return "；".join(dict.fromkeys(str(e.source) for e in evidences if str(e.source or "")))


def _tooltip(res) -> str:
    from bll.inbox.checklist import STATUS_ZH

    level = "（重要）" if getattr(res.spec, "important", False) else ""
    lines = [f"{res.spec.label}{level}：{STATUS_ZH.get(res.status, res.status)}"]
    if res.note:
        lines.append(res.note)
    for e in res.evidences:
        bit = f"{e.source}：{e.value}" if e.source else str(e.value)
        if e.lines and e.scope:
            bit += f"（{e.scope}，{e.lines} 行）"
        if e.partial:
            bit += f"；{e.partial}"
        lines.append(bit)
        if e.rule:
            lines.append(f"  依据：{e.rule}")
        elif e.quote and e.quote != e.value:
            lines.append(f"  原文：{e.quote}")
    # 收件规则与这一单的人工判断（按哪条规则、谁几号确认、理由、待审核、要等哪一项……都是数据，`policy.apply` 拼好的）
    lines += [str(x) for x in (getattr(res, "rule_notes", ()) or ()) if str(x)]
    return "\n".join(lines)


def _rule_ref(res) -> int | None:
    """「看规则」跳到哪一条：定了这一项的规则 > 待审核的 > 在等控制项定下来的。没有回 None。"""
    for got in ((getattr(res, "rule_ids", ()) or ()),
                tuple(x[0] for x in (getattr(res, "pending_rules", ()) or ()) if x),
                tuple(x[0] for x in (getattr(res, "waiting_rules", ()) or ()) if x)):
        for rid in got:
            if rid is not None and int(rid) > 0:
                return int(rid)
    return None


class InboxAnswerDialog(QDialog):
    """补答一项：单选给问卷选项（可以手写「其他」），填空就是一格。**不预填任何猜的值**（铁律 3）。

    `exec()` 之后看 `action`：fill（保存）/ confirm（确认推断）/ clear（撤回）/ excuse（不算缺，页签接着弹
    「不算缺」小窗）/ ""（取消）。`can_excuse`：这一行现在算缺、判得（2026-10-04）。
    """

    def __init__(self, parent: QWidget | None, *, label: str, kind: str, options=(),
                 inferred: str = "", can_clear: bool = False, can_excuse: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName("inboxAnswerDialog")
        self.setWindowTitle(f"填写：{label}")
        self.setModal(True)
        self.setMinimumWidth(T.px(380))
        self.action = ""
        self._inferred = inferred
        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(20), T.px(18), T.px(20), T.px(16))
        v.setSpacing(T.px(12))
        if inferred:
            shown = QLabel()
            shown.setTextFormat(Qt.TextFormat.PlainText)
            shown.setText(f"推断的值：{inferred}")
            shown.setWordWrap(True)
            shown.setObjectName("inboxInferred")
            v.addWidget(shown)
        if kind == "choice" and options:
            self._edit = QComboBox()
            self._edit.setEditable(True)
            self._edit.addItems([str(o) for o in options])
            self._edit.setCurrentIndex(-1)
            self._edit.setEditText("")
        else:
            self._edit = QLineEdit()
        self._edit.setObjectName("inboxAnswerEdit")
        v.addWidget(self._edit)
        row = QHBoxLayout()
        if can_clear:
            clear = QPushButton("撤回")
            set_btn_role(clear, "ghost")
            clear.clicked.connect(lambda: self._done("clear"))
            row.addWidget(clear)
        if can_excuse:
            # 2026-10-04：这一项现在算缺、判得——填不上的时候人当场判它不要紧（接着弹「不算缺」小窗）
            excuse = QPushButton("不算缺")
            excuse.setObjectName("inboxExcuseButton")
            set_btn_role(excuse, "ghost")
            excuse.clicked.connect(lambda: self._done("excuse"))
            row.addWidget(excuse)
        row.addStretch()
        cancel = QPushButton("取消")
        set_btn_role(cancel, "muted")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        if inferred:
            ok_inferred = QPushButton("确认推断")
            set_btn_role(ok_inferred, "ghost")
            ok_inferred.clicked.connect(lambda: self._done("confirm"))
            row.addWidget(ok_inferred)
        save = QPushButton("保存")
        set_btn_role(save, "primary")
        save.clicked.connect(lambda: self._done("fill"))
        save.setDefault(True)
        row.addWidget(save)
        v.addLayout(row)
        # 空着时「保存」灰着（原先空着按保存什么都不发生、窗口开着，没有一点反应）
        self._save = save
        if isinstance(self._edit, QComboBox):
            self._edit.editTextChanged.connect(self._sync_save)
        else:
            self._edit.textChanged.connect(self._sync_save)
        self._sync_save()
        wire_button_cursors(self)

    def _sync_save(self, *_a) -> None:
        self._save.setEnabled(bool(self.value()))

    def value(self) -> str:
        if isinstance(self._edit, QComboBox):
            return self._edit.currentText().strip()
        return self._edit.text().strip()

    def set_value(self, text: str) -> None:
        if isinstance(self._edit, QComboBox):
            self._edit.setEditText(text)
        else:
            self._edit.setText(text)

    def _done(self, action: str) -> None:
        if action == "fill" and not self.value():
            return                                   # 空着按保存：什么都不做（清空走「撤回」）
        self.action = action
        self.accept()


class InboxPanel(QWidget):
    """文件夹里的「AI收件箱」页签。"""

    fill_requested = Signal(str, str)        # (项的键, 值)
    confirm_requested = Signal(str, str)     # (项的键, 确认时看到的值)
    clear_requested = Signal(str)            # 项的键
    open_file_requested = Signal(int)        # file_id
    read_requested = Signal()                # 让 AI 读一遍（含老文件）
    recheck_requested = Signal()
    stop_requested = Signal()
    said = Signal(str)                       # 一句结果（资源页写进提示条）
    # ---- 2026-10-04「不算缺」与收件规则
    excuse_requested = Signal(str, object)   # (项的键, {"mode": once / rule, "why", "rule", "also_waive"})
    unexcuse_requested = Signal(str)         # 撤回这一单的「不算缺」
    ask_requested = Signal(str)              # 这一单还是要问（推翻收件规则的放宽，只管这一单）
    unask_requested = Signal(str)            # 撤回「这一单还是要问」
    rules_requested = Signal(str)            # 看规则：规则编号；空串 = 只筛「收件核对」
    items_requested = Signal()               # 2026-10-14 收件检查项：开「检查项」窗（新加 / 停用清单上的项）
    # 一句话写规则（2026-10-18，`bll/inbox/plain`）：那一句交给资源页去翻译；人看过程序读到的那一句、点「存」才存
    say_requested = Signal(str)              # 一句话原文
    say_confirmed = Signal(object)           # 人点了「存」：`plain.Draft`

    #: 测试缝：False = 补答小窗不 exec，改由 `answer_hook(dialog)` 决定（离屏用例用）
    exec_dialogs = True

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("inboxPanel")
        self._result = None
        self.answer_hook = None
        #: 测试缝（同 `answer_hook`）：`exec_dialogs=False` 时「不算缺」小窗交给它替人看窗、点键
        self.excuse_hook = None
        #: 资源页给的：项的键 → 「不算缺」小窗要的数据（`InboxExcuseDialog` 的关键字参数）。不给就只有「只这一单」
        self.excuse_context = None
        col = QVBoxLayout(self)
        col.setContentsMargins(0, T.px(8), 0, 0)
        col.setSpacing(T.px(8))

        top = QHBoxLayout()
        top.setSpacing(T.px(6))
        self._summary = QLabel("")
        self._summary.setObjectName("inboxSummary")
        self._summary.setProperty("class", "infoText")
        self._summary.setTextFormat(Qt.TextFormat.PlainText)
        self._summary.setWordWrap(True)
        self._summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        top.addWidget(self._summary, stretch=1)
        self._spinner = BusySpinner(self)
        top.addWidget(self._spinner)
        self._stop_btn = IconButton("stop", label="停止")
        self._stop_btn.clicked.connect(self.stop_requested)
        self._stop_btn.hide()
        top.addWidget(self._stop_btn)
        self._copy_btn = IconButton("copy", label="复制追问清单")
        self._copy_btn.clicked.connect(self.copy_followup)
        top.addWidget(self._copy_btn)
        self._read_btn = IconButton("play", label="让 AI 读一遍")
        self._read_btn.clicked.connect(self.read_requested)
        top.addWidget(self._read_btn)
        self._recheck_btn = IconButton("refresh", label="重新核对")
        self._recheck_btn.clicked.connect(self.recheck_requested)
        top.addWidget(self._recheck_btn)
        # 收件规则（2026-10-04）：跳到知识库「AI 规矩」、筛好「收件核对」。按公司下发的开关关着时不摆（`set_rules_enabled`）
        self._rules_btn = IconButton("book", label="收件规则")
        self._rules_btn.clicked.connect(lambda: self.rules_requested.emit(""))
        self._rules_btn.hide()
        top.addWidget(self._rules_btn)
        # 收件检查项（2026-10-14）：清单上加项、停项。不受收件规则开关管，一直摆着
        self._items_btn = IconButton("list", label="检查项")
        self._items_btn.clicked.connect(self.items_requested)
        top.addWidget(self._items_btn)
        col.addLayout(top)

        # 一句话写规则（2026-10-18）：输入框 + 「整理」；程序读到的那一句摆在下面，人点「存」才写库（铁律 2）
        say = QHBoxLayout()
        say.setSpacing(T.px(6))
        self._say = QLineEdit()
        self._say.setObjectName("inboxSayEdit")
        bare_placeholder(self._say, "一句话写规则")
        self._say.returnPressed.connect(self._on_say)
        say.addWidget(self._say, stretch=1)
        self._say_spinner = BusySpinner(self)
        say.addWidget(self._say_spinner)
        self._say_btn = IconButton("send", label="整理")
        self._say_btn.clicked.connect(self._on_say)
        say.addWidget(self._say_btn)
        col.addLayout(say)
        self._say_box = QWidget()
        self._say_box.setObjectName("inboxSayBox")
        box = QHBoxLayout(self._say_box)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(T.px(6))
        self._say_out = QLabel("")
        self._say_out.setObjectName("inboxSayReadout")
        self._say_out.setProperty("class", "infoText")
        self._say_out.setTextFormat(Qt.TextFormat.PlainText)
        self._say_out.setWordWrap(True)
        self._say_out.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(self._say_out, stretch=1)
        self._say_ok = QPushButton("存")
        self._say_ok.setObjectName("inboxSayOk")
        set_btn_role(self._say_ok, "primary")
        self._say_ok.clicked.connect(self._on_say_ok)
        box.addWidget(self._say_ok, alignment=Qt.AlignmentFlag.AlignTop)
        self._say_no = QPushButton("取消")
        self._say_no.setObjectName("inboxSayCancel")
        set_btn_role(self._say_no, "ghost")
        self._say_no.clicked.connect(self.clear_say)
        box.addWidget(self._say_no, alignment=Qt.AlignmentFlag.AlignTop)
        self._say_box.hide()
        self._say_draft = None
        col.addWidget(self._say_box)

        self._tree = QTreeWidget()
        self._tree.setObjectName("inboxTree")
        self._tree.setColumnCount(len(_COLUMNS))
        self._tree.setHeaderLabels(list(_COLUMNS))
        self._tree.setAlternatingRowColors(True)
        self._tree.setUniformRowHeights(False)
        self._tree.setWordWrap(True)
        self._tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._tree.customContextMenuRequested.connect(self._on_menu)
        self._tree.itemDoubleClicked.connect(self._on_double)
        header = self._tree.header()
        header.setStretchLastSection(True)
        self._tree.setColumnWidth(0, T.px(170))
        self._tree.setColumnWidth(1, T.px(260))
        col.addWidget(self._tree, stretch=1)
        self.show_empty("")

    # ------------------------------------------------------------ 摆

    def show_empty(self, text: str) -> None:
        """没有结论可摆（没有当前单 / 还没核对）。"""
        self._result = None
        self._shown_sig = None
        self._tree.clear()
        self._summary.setText(text)
        self._copy_btn.setEnabled(False)
        self._read_btn.setEnabled(bool(text))
        # 「重新核对」空着时也能点：第一轮就没核对成（连不上库）时，页签上得有办法再来一次
        self._recheck_btn.setEnabled(bool(text))

    def set_busy(self, busy: bool) -> None:
        if busy:
            self._spinner.start()
        else:
            self._spinner.stop()
        self._stop_btn.setVisible(busy)

    # ------------------------------------------------------------ 一句话写规则（2026-10-18）

    def _on_say(self) -> None:
        text = self._say.text().strip()
        if not text:
            return
        self.set_say_busy(True)
        self.say_requested.emit(text)

    def set_say_busy(self, busy: bool) -> None:
        self._say.setEnabled(not busy)
        self._say_btn.setEnabled(not busy)
        if busy:
            self._say_spinner.start()
        else:
            self._say_spinner.stop()

    def show_say_draft(self, draft) -> None:
        """程序读到的那一句（`plain.Draft`）摆出来；能存的才露「存」。"""
        self.set_say_busy(False)
        self._say_draft = draft
        self._say_out.setText("\n".join(draft.lines()))
        self._say_ok.setVisible(bool(getattr(draft, "ok", False)))
        self._say_box.show()

    def clear_say(self) -> None:
        self.set_say_busy(False)
        self._say_draft = None
        self._say_out.setText("")
        self._say_box.hide()

    def _on_say_ok(self) -> None:
        draft = self._say_draft
        if draft is None or not getattr(draft, "ok", False):
            return
        self._say.clear()
        self.say_confirmed.emit(draft)

    def set_rules_enabled(self, on: bool) -> None:
        """收件规则开关（按公司下发，`policy.switch_on`，资源页每次摆页签时告诉这里）：开着才摆「收件规则」那颗键。"""
        self._rules_btn.setVisible(bool(on))

    def rules_enabled(self) -> bool:
        return not self._rules_btn.isHidden()

    def show_result(self, result, *, ai_said: str = "") -> None:
        """2026-10-15 起顶上那一句不再接「AI 正在读这一单的文件；」（用户：界面上不说 AI 怎么干的活，铁律 12 延伸）
        ——在读时转圈与「停止」照旧露着（`set_busy`）。"""
        self._result = result
        self._copy_btn.setEnabled(True)
        self._read_btn.setEnabled(True)
        self._recheck_btn.setEnabled(True)
        self._summary.setText(result.summary())
        # 摆的东西一个字没变就不重摆（补答一格会连发两三次 changed，每次都整棵重摆，滚动回顶、选中丢了）
        sig = _signature(result, ai_said)
        if sig == getattr(self, "_shown_sig", None):
            return
        self._shown_sig = sig
        scroll = self._tree.verticalScrollBar().value()
        cur = self._tree.currentItem()
        cur_key = (cur.data(0, _ROLE) or {}).get("key") if cur is not None and isinstance(cur.data(0, _ROLE), dict) else None
        expanded = {}
        for i in range(self._tree.topLevelItemCount()):
            top = self._tree.topLevelItem(i)
            expanded[_group_key(top.text(0))] = top.isExpanded()
            for j in range(top.childCount()):
                sub = top.child(j)
                if sub.childCount():
                    expanded[_group_key(sub.text(0))] = sub.isExpanded()
        self._tree.clear()
        pieces = list(getattr(result, "products", None) or ())
        # 工艺审核与工厂能不能做摆在最上面（2026-10-20 用户：「工艺审查的结果并没有显示」——原先排在几组清单之后，
        # 三四十行以下，页签露出来的那一截里根本看不到）
        self._review(result, expanded)
        self._capability(result, expanded)
        for name, rows in result.groups():
            group = self._group(f"{name}（{len(rows)}）")
            for r in rows:
                self._row(group, r, pieces, expanded)
            # 「不算缺」与「不用问 / 待定 / 可不填」缺省收起（哪几组由 service 定，`InboxResult.folded`）
            group.setExpanded(expanded.get(name, not result.folded(name)))
        notes = list(result.notes) + ([ai_said] if ai_said else [])
        if notes:
            group = self._group("说明")
            for text in notes:
                it = QTreeWidgetItem(group, [text, "", ""])
                it.setFirstColumnSpanned(True)
                item_data_tip(it, text, 0)
            group.setExpanded(expanded.get("说明", True))
        # 摆回原来的位置：选中的那一项、滚动条
        if cur_key:
            item = self.row_for(cur_key)
            if item is not None:
                self._tree.setCurrentItem(item)
        self._tree.verticalScrollBar().setValue(scroll)

    def _group(self, text: str) -> QTreeWidgetItem:
        it = QTreeWidgetItem(self._tree, [text, "", ""])
        font = QFont(it.font(0))
        font.setBold(True)
        it.setFont(0, font)
        it.setFirstColumnSpanned(True)
        it.setData(0, _ROLE, None)
        return it

    def _row(self, group: QTreeWidgetItem, res, pieces=(), expanded: dict | None = None) -> None:
        value = res.value
        if not value:
            value = res.note if res.status in ("pending", "not_needed") else "未提供"
        label = f"{res.spec.no}. {res.spec.label}" if res.spec.no else res.spec.label
        excused_kind = str(getattr(res, "excused_kind", "") or "")
        # 「从哪来」：被放过的写按哪条规则 / 哪个人（2026-10-04）；出处原文照旧在悬停里
        where = str(getattr(res, "excused_by", "") or "") if excused_kind else ""
        it = QTreeWidgetItem(group, [label, value, where or _sources(res.evidences)])
        tip = _tooltip(res)
        for c in range(len(_COLUMNS)):
            item_data_tip(it, tip, c)
        if getattr(res.spec, "important", False) and res.counts_as_missing:
            # 重要的项没收到（2026-10-14）：这一行的名字与值标红，同卡片上那枚状态片（颜色是界面元素，不是字）
            from PySide6.QtGui import QBrush

            from ui.widgets.line_icons import token_color

            red = QBrush(token_color("state.error"))
            it.setForeground(0, red)
            it.setForeground(1, red)
        self._product_rows(it, res.spec.key, pieces, expanded or {})
        file_id = next((e.file_id for e in res.evidences if e.file_id), None)
        it.setData(0, _ROLE, {"key": res.spec.key, "status": res.status, "file_id": file_id,
                              "shown": res.value, "label": res.spec.label, "kind": res.spec.kind,
                              "options": list(res.spec.options),
                              "excusable": bool(getattr(res, "excusable", False)),
                              "excused_kind": excused_kind,
                              "waived": bool(getattr(res, "waived_by", "")),
                              "asked": bool(getattr(res, "asked_by", "")),
                              "rule_ref": _rule_ref(res)})

    def _product_rows(self, it: QTreeWidgetItem, key: str, pieces, expanded: dict) -> None:
        """「产品明细」下面一种产品一行、「尺寸」下面一行尺寸一行（2026-10-14 用户：「全部产品都读出来，然后在 ai 收件箱里
        可以详细展开查看」）。字与排法全在 `bll/inbox/products`（数据，铁律 12）；缺省收着，人展开过的照人的来。"""
        from bll.inbox import products as pm

        if key == pm.PRODUCT_KEY:
            rows = [(pm.product_cells(p), p.file_id) for p in pm.products(pieces)]
        elif key == pm.SIZES_KEY:
            sized = pm.sized(pieces)
            rows = [(pm.size_cells(i, p), p.file_id) for i, p in enumerate(sized[:pm.MAX_SIZE_ROWS], 1)]
            if len(sized) > pm.MAX_SIZE_ROWS:
                rows.append(((f"还有 {len(sized) - pm.MAX_SIZE_ROWS} 行", "", ""), None))
        else:
            return
        for cells, file_id in rows:
            sub = QTreeWidgetItem(it, list(cells))
            for c, text in enumerate(cells):
                if text:
                    item_data_tip(sub, text, c)
            sub.setData(0, _ROLE, {"piece": True, "file_id": file_id})
        if rows:
            it.setExpanded(expanded.get(_group_key(it.text(0)), False))

    def _review(self, result, expanded: dict) -> None:
        """工艺审核（2026-10-19，`bll/inbox/process_review`）：按结论分几组（外协 / 要确认 / 判断不了 / 能做），
        每组下面一片一行——编号 · 尺寸 × 数量 / 玻璃配置 / 理由（数据，不是说明）。参数表那一头的事实（还没读出来 /
        知识库里没有）与知识库里没写的参数各一行。

        2026-10-20 按结论分组：几十上百片平铺下来，外协的那两片埋在能做的中间；外协与要确认缺省展开，
        判断不了与能做缺省收着（人展开过的照人的来）。"""
        from bll.inbox.capability import CONFIRM, OK, OUTSOURCE, UNKNOWN

        rv = getattr(result, "review", None)
        if rv is None:
            return
        group = self._group(f"工艺审核：{rv.summary or '没得判'}")
        if rv.note:
            it = QTreeWidgetItem(group, [rv.note, "", ""])
            it.setFirstColumnSpanned(True)
            item_data_tip(it, rv.note, 0)
        by_status: dict = {}
        for r in rv.rows:
            by_status.setdefault(r.status, []).append(r)
        for status in (OUTSOURCE, CONFIRM, UNKNOWN, OK):
            rows = by_status.pop(status, [])
            if rows:
                self._review_status(group, rows, rows[0].status_zh,
                                    expanded.get(rows[0].status_zh, status in (OUTSOURCE, CONFIRM)))
        for rows in by_status.values():            # 认不得的结论码：照原样另摆一组，不丢
            self._review_status(group, rows, rows[0].status_zh, expanded.get(rows[0].status_zh, True))
        if rv.missing:
            sub = QTreeWidgetItem(group, [f"知识库里没写的参数（{len(rv.missing)}）", "", ""])
            sub.setFirstColumnSpanned(True)
            for title in rv.missing:
                pi = QTreeWidgetItem(sub, [title, "", ""])
                item_data_tip(pi, title, 0)
            sub.setExpanded(expanded.get("知识库里没写的参数", False))
        group.setExpanded(expanded.get("工艺审核", True))

    @staticmethod
    def _review_status(group: QTreeWidgetItem, rows: list, zh: str, opened: bool) -> None:
        """工艺审核下面结论相同的那几片：「外协（2 片）」一行，下面一片一行。"""
        sub = QTreeWidgetItem(group, [f"{zh}（{len(rows)} 片）", "", ""])
        sub.setFirstColumnSpanned(True)
        sub.setData(0, _ROLE, None)
        for r in rows:
            # 编号一格、尺寸 × 数量与配置一格（第一列窄、又缩进了两层，编号与尺寸挤在一起时尺寸被截掉）
            size = r.size + (f" × {r.qty}" if r.qty else "")
            what = "　".join(x for x in (size, r.name or "") if x)
            reasons = "；".join(r.reasons)
            it = QTreeWidgetItem(sub, [r.no, what, reasons])
            tip = "\n".join([f"{r.no} · {size}", r.name or "", r.status_zh] + list(r.reasons))
            for c in range(len(_COLUMNS)):
                item_data_tip(it, tip, c)
        sub.setExpanded(opened)

    def _capability(self, result, expanded: dict) -> None:
        cap = result.capability
        if cap is None:
            return
        from bll.inbox.capability import STATUS_ZH

        group = self._group(f"工厂能不能做：{cap.summary}")
        for g in cap.groups:
            # 2026-10-15 起 AI 照知识库按产品判：只有产品名、没有逐行尺寸的那种（合同价档、AI 读到的产品明细）不写「0 行」
            shown = STATUS_ZH.get(g.status, g.status) + (f"（{g.lines} 行）" if g.lines else "")
            it = QTreeWidgetItem(group, [g.config, shown, "；".join(g.reasons)])
            tip = "\n".join([g.config] + list(g.reasons))
            for c in range(len(_COLUMNS)):
                item_data_tip(it, tip, c)
        if cap.missing:
            sub = QTreeWidgetItem(group, [f"还没填的设备参数（{len(cap.missing)}）", "", ""])
            sub.setFirstColumnSpanned(True)
            for p in cap.missing:
                pi = QTreeWidgetItem(sub, [p.title, p.unit, ""])
                item_data_tip(pi, p.ask, 0)
            sub.setExpanded(expanded.get("还没填的设备参数", False))
        group.setExpanded(expanded.get("工厂能不能做", True))

    # ------------------------------------------------------------ 查（测试与菜单用）

    def result(self):
        return self._result

    def summary_text(self) -> str:
        return self._summary.text()

    def tree(self) -> QTreeWidget:
        return self._tree

    def row_for(self, key: str) -> QTreeWidgetItem | None:
        for i in range(self._tree.topLevelItemCount()):
            g = self._tree.topLevelItem(i)
            for j in range(g.childCount()):
                d = g.child(j).data(0, _ROLE)
                if isinstance(d, dict) and d.get("key") == key:
                    return g.child(j)
        return None

    # ------------------------------------------------------------ 动

    def copy_followup(self) -> str:
        """复制追问清单。返回说给人听的那一句。"""
        res = self._result
        text = res.followup_text() if res is not None else ""
        if res is None or not res.items:
            said = "没有核对结果，没有追问清单"         # 清单没读到时别说「不缺什么」——那是一句假的「齐了」
        elif not text:
            said = "这一单不缺什么，没有要追问的"
        else:
            QApplication.clipboard().setText(text)
            said = "追问清单已复制"
        self.said.emit(said)
        return said

    def _on_double(self, item: QTreeWidgetItem, _col: int = 0) -> None:
        d = item.data(0, _ROLE) if item is not None else None
        if not isinstance(d, dict):
            return
        if d.get("piece"):
            # 产品明细 / 尺寸展开的那一行：打开它出自的那份文件
            if d.get("file_id"):
                self.open_file_requested.emit(int(d["file_id"]))
            return
        if d["status"] in ("received",) and d.get("file_id"):
            self.open_file_requested.emit(int(d["file_id"]))
            return
        if d["status"] in _ASKABLE:
            self.answer(d["key"])

    def answer(self, key: str) -> str:
        """给这一项补答（弹小窗）。返回做了什么：fill / confirm / clear / excuse / 空串。
        excuse = 点了填写窗里的「不算缺」：接着弹「不算缺」小窗（`excuse`）。"""
        item = self.row_for(key)
        d = item.data(0, _ROLE) if item is not None else None
        if not isinstance(d, dict):
            return ""
        # 撤回也认这一单的「不算缺」「还是要问」那两种格（2026-10-04）
        dlg = InboxAnswerDialog(self, label=d["label"], kind=d["kind"], options=d["options"],
                                inferred=d["shown"] if d["status"] == "inferred" else "",
                                can_clear=d["status"] in ("manual", "confirmed") or bool(d.get("waived"))
                                or bool(d.get("asked")),
                                can_excuse=bool(d.get("excusable")))
        if self.exec_dialogs:
            dlg.exec()
        elif self.answer_hook is not None:
            self.answer_hook(dlg)
        action = dlg.action
        if action == "fill":
            self.fill_requested.emit(key, dlg.value())
        elif action == "confirm":
            self.confirm_requested.emit(key, d["shown"])
        elif action == "clear":
            self.clear_requested.emit(key)
        dlg.deleteLater()
        if action == "excuse":
            self.excuse(key)
        return action

    def excuse(self, key: str) -> str:
        """「不算缺…」：弹「不算缺」小窗（`InboxExcuseDialog`），人点了「确定」就把选择发出去（`excuse_requested`）。
        返回 once / rule / 空串（没判）。窗里的数据由资源页经 `excuse_context(key)` 给；这里不做业务。
        只对现在算缺、判得的行（`excusable`）弹。"""
        item = self.row_for(key)
        d = item.data(0, _ROLE) if item is not None else None
        if not isinstance(d, dict) or not d.get("excusable"):
            return ""
        from ui.widgets.inbox_excuse_dialog import InboxExcuseDialog

        ctx: dict = {}
        if self.excuse_context is not None:
            try:
                ctx = dict(self.excuse_context(key) or {})
            except Exception:  # noqa: BLE001 - 数据没备齐也让人判这一单（只少几行数据、少「以后都不算缺」那一档）
                import logging

                logging.getLogger(__name__).exception("「不算缺」小窗的数据没备齐")
                ctx = {}
        ctx.setdefault("label", d["label"])
        ctx.setdefault("key", key)
        dlg = InboxExcuseDialog(self, **ctx)
        if self.exec_dialogs:
            dlg.exec()
        elif self.excuse_hook is not None:
            self.excuse_hook(dlg)
        mode = dlg.action
        opts = dlg.opts() if mode else None
        dlg.deleteLater()
        if mode:
            self.excuse_requested.emit(key, opts)
        return mode

    def _on_menu(self, pos) -> None:
        item = self._tree.itemAt(pos)
        menu = self.build_menu(item)
        if menu is not None:
            try:
                menu.exec(self._tree.viewport().mapToGlobal(pos))
            finally:
                menu.deleteLater()                        # 不释放的话每右键一次就挂一个 QMenu 在页签下面

    def build_menu(self, item: QTreeWidgetItem | None) -> QMenu | None:
        """这一行的右键菜单（离屏用例与 Win7 那一关直接拿它）。

        2026-10-04 按行多几项：不算缺…（现在算缺、判得）/ 撤回不算缺（这一单那一格还在，含被证据盖过去的）/
        这一单还是要问（按收件规则放过的）/ 撤回要问 / 看规则（有规则编号或待审核规则）。可推断行不变。"""
        d = item.data(0, _ROLE) if item is not None else None
        if not isinstance(d, dict):
            return None
        menu = QMenu(self)
        if d.get("piece"):
            if d.get("file_id"):
                menu.addAction("打开出处文件", lambda: self.open_file_requested.emit(int(d["file_id"])))
            return menu if menu.actions() else None
        key = d["key"]
        if d["status"] in _ASKABLE:
            menu.addAction("填写…", lambda: self.answer(key))
        if d["status"] == "inferred":
            menu.addAction("确认", lambda: self.confirm_requested.emit(key, d["shown"]))
        if d["status"] in ("manual", "confirmed"):
            menu.addAction("撤回", lambda: self.clear_requested.emit(key))
        if d.get("excusable"):
            menu.addAction("不算缺…", lambda: self.excuse(key))
        if d.get("waived"):
            menu.addAction("撤回不算缺", lambda: self.unexcuse_requested.emit(key))
        if d.get("excused_kind") == "rule" and not d.get("asked"):
            menu.addAction("这一单还是要问", lambda: self.ask_requested.emit(key))
        if d.get("asked"):
            menu.addAction("撤回要问", lambda: self.unask_requested.emit(key))
        if d.get("rule_ref"):
            menu.addAction("看规则", lambda: self.rules_requested.emit(str(d["rule_ref"])))
        if d.get("file_id"):
            menu.addAction("打开出处文件", lambda: self.open_file_requested.emit(int(d["file_id"])))
        return menu if menu.actions() else None
