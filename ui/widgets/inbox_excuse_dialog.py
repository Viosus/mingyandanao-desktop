"""AI收件箱「不算缺」小窗（2026-10-04 用户拍板，实现计划第 8 步）。

用户原话：「是否无关紧要用户也需要判断」——一项没收到 / 没收齐要不要紧，**由在场的人当场判**，程序和模型都不替人判。
页签上右键「不算缺…」（填写窗里也有这颗键）弹这一扇，两档（缺省「只这一单」）：

- **只这一单**：这一单那一格记成「不算缺」（`bll/inbox/answers.waive`，存在 form_drafts、记更改记录、能撤回），
  理由可以空着；
- **以后都不算缺**：交一条**待确认**的收件规则（`policy.make_page` → `knowledge.store.add_page`），审核确认之后
  全公司装了新版的机器才按它判；「这一单也先不算缺」缺省勾着——同一个窗里顺手把这一单也标了。
  **只在按公司下发的收件规则开关打开时摆出来**（拍板第 4 条，`policy.switch_on`；关着时这扇窗只有「只这一单」）。
  要挑的几格：范围（所有客户 / 只这家）、条件（只摆这一单**已着落**的「加工」「运输」那几个值，`relax.class_keys`）、
  处理（不算缺；这一行没收齐时多一项「没收齐不算缺」；判不得的项只有后者）、理由（必填）。
  **订单没有客户时范围不给缺省**：只剩「所有客户」一项，也要人明着点一下才算选了（评审第 4 条：原先只剩它、
  又缺省选着，人被迫交出一条全局规则而不自知）。

窗里摆的数据（铁律 12：界面上只有名字、数据、结果）：
- 这一单还有几份文件 AI 没读到内容（DWG / 14 天前登记的 / 上次没读成，评审第 16 条：原件里可能正好写着这一项）；
- 将要交上去的规则全文（只读，随选项现拼——程序将来照着执行的就是这一份）；
- 拿草拟的规则对这一单与资源页列着的单当场跑一遍的结果（评审第 2 条：「这一单套得上 / 套不上：…」
  「这次核对过的另外 N 单里……能套上 M 单」）；
- 存不进去的原因（同 store 写入口那一道，`policy.check_page`）——这时「确定」灰着。
选了「以后都不算缺」而范围没选、理由空着、存不进去时「确定」灰着，不写为什么（铁律 12）。

**零业务逻辑**：数据由页面（资源页）算好交进来——`preview(rule)` 回那几行试跑结果，`compose(rule)` 回
（规则全文, 存不进去的原因）；这里只按人的选择拼一条 `policy.InboxRule`。
QDialog 不是 QMessageBox（后者在 PySide2 + offscreen 上 exec 必段错误），Win7 模态那一关真 exec 得到；
`demo_kwargs()` 给那一关与界面护栏建窗用（不连库、不调模型，名字是通用写法，不是哪一家厂的）。纯文字（铁律 5）。
"""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors

_log = logging.getLogger(__name__)

#: `action` 的两种：只这一单 / 以后都不算缺（交一条收件规则）
ONCE = "once"
RULE = "rule"


def _data_label(object_name: str) -> QLabel:
    """装数据的那几枚标签：按纯文字画（规则全文、客户名里可能有尖括号）、能选中复制。"""
    label = QLabel()
    label.setObjectName(object_name)
    label.setProperty("class", "infoText")
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


class InboxExcuseDialog(QDialog):
    """「不算缺：{项名}」。`exec()` 之后看 `action`：once / rule / ""（取消）；`opts()` 是交给页签发出去的那一份。

    `classes`：((控制项的键, 名字, (这一单已着落的值, …)), …)——条件那一格只摆这些；
    `actions`：((处理的码, 名字), …)——「以后都不算缺」能选的处理；空着就不摆那一档；
    `preview(rule)` → [试跑结果的几行]；`compose(rule)` → (规则全文, [存不进去的原因])。"""

    def __init__(self, parent: QWidget | None, *, label: str, key: str, allow_rule: bool = False,
                 customer: str = "", classes=(), actions=(), unread: str = "", preview=None,
                 compose=None) -> None:
        super().__init__(parent)
        self.setObjectName("inboxExcuseDialog")
        self.setWindowTitle(f"不算缺：{label}")
        self.setModal(True)
        self.setMinimumWidth(T.px(440))
        self.action = ""
        self._key = str(key)
        self._customer = str(customer or "").strip()
        self._preview = preview
        self._compose = compose
        self._problems: list = []
        #: 试跑结果按（范围, 条件, 处理）记着：理由不影响套不套得上，敲理由时不再把列着的那几单重跑一遍
        self._trials: dict = {}
        actions = [(str(code), str(zh)) for code, zh in actions or ()]
        allow_rule = bool(allow_rule) and bool(actions)

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(20), T.px(18), T.px(20), T.px(16))
        col.setSpacing(T.px(10))

        # 数据：这一单还有几份文件 AI 没读到内容（原件里可能正好写着这一项）
        self._unread = _data_label("inboxExcuseUnread")
        self._unread.setText(str(unread or ""))
        self._unread.setVisible(bool(unread))
        col.addWidget(self._unread)

        # 两档：只这一单（缺省）/ 以后都不算缺（开关打开、这一项能交规则时才摆）
        self._modes = QButtonGroup(self)
        self._once = QRadioButton("只这一单")
        self._rule = QRadioButton("以后都不算缺")
        for btn in (self._once, self._rule):
            self._modes.addButton(btn)
        self._once.setChecked(True)
        modes = QHBoxLayout()
        modes.addWidget(self._once)
        modes.addWidget(self._rule)
        modes.addStretch()
        for btn in (self._once, self._rule):
            btn.setVisible(allow_rule)
        col.addLayout(modes)

        why_row = QHBoxLayout()
        why_row.addWidget(QLabel("理由"))
        self._why = QLineEdit()
        self._why.setObjectName("inboxExcuseWhy")
        why_row.addWidget(self._why, 1)
        col.addLayout(why_row)

        # ---- 以后都不算缺：范围、条件、处理、这一单也先不算缺、规则全文、试跑结果
        self._rule_box = QFrame()
        self._rule_box.setObjectName("inboxExcuseRuleBox")
        grid = QGridLayout(self._rule_box)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(T.px(10))
        grid.setVerticalSpacing(T.px(8))

        grid.addWidget(QLabel("范围"), 0, 0, Qt.AlignmentFlag.AlignTop)
        scopes = QHBoxLayout()
        self._scopes = QButtonGroup(self)
        self._all = QRadioButton("所有客户")
        self._scopes.addButton(self._all)
        scopes.addWidget(self._all)
        self._mine: QRadioButton | None = None
        if self._customer:
            self._mine = QRadioButton(f"只这家：{self._customer}")
            # 名字 + 这一单的客户（数据），铁律 12 护栏按这个对象名认
            self._mine.setObjectName("inboxExcuseScopeMine")
            self._scopes.addButton(self._mine)
            scopes.addWidget(self._mine)
            self._all.setChecked(True)
        # 订单没有客户：范围不给缺省，「所有客户」也要人明着点一下（评审第 4 条）
        scopes.addStretch()
        grid.addLayout(scopes, 0, 1)

        grid.addWidget(QLabel("条件"), 1, 0, Qt.AlignmentFlag.AlignTop)
        conds = QVBoxLayout()
        conds.setSpacing(T.px(4))
        self._cond_boxes: list = []                  # [((控制项的键, 值), QCheckBox)]
        for ctrl, name, values in classes or ():
            line = QHBoxLayout()
            for value in values or ():
                box = QCheckBox(f"{name}是{value}")
                box.setObjectName("inboxExcuseCond")      # 控制项的名字 + 这一单着落的值（数据）
                self._cond_boxes.append(((str(ctrl), str(value)), box))
                line.addWidget(box)
            line.addStretch()
            conds.addLayout(line)
        if not self._cond_boxes:
            conds.addWidget(QLabel("不限"))
        grid.addLayout(conds, 1, 1)

        grid.addWidget(QLabel("处理"), 2, 0, Qt.AlignmentFlag.AlignTop)
        acts = QHBoxLayout()
        self._actions = QButtonGroup(self)
        self._action_btns: list = []                 # [(处理的码, QRadioButton)]
        for code, zh in actions:
            btn = QRadioButton(zh)
            self._actions.addButton(btn)
            self._action_btns.append((code, btn))
            acts.addWidget(btn)
        if self._action_btns:
            self._action_btns[0][1].setChecked(True)
        acts.addStretch()
        grid.addLayout(acts, 2, 1)

        self._also = QCheckBox("这一单也先不算缺")
        self._also.setChecked(True)
        grid.addWidget(self._also, 3, 1)

        grid.addWidget(QLabel("规则全文"), 4, 0, Qt.AlignmentFlag.AlignTop)
        self._text = QPlainTextEdit()
        self._text.setObjectName("inboxExcuseRule")
        self._text.setReadOnly(True)
        self._text.setMaximumHeight(T.px(130))
        grid.addWidget(self._text, 4, 1)

        self._trial = _data_label("inboxExcuseTrial")
        grid.addWidget(self._trial, 5, 1)
        col.addWidget(self._rule_box)

        row = QHBoxLayout()
        row.addStretch()
        cancel = QPushButton("取消")
        set_btn_role(cancel, "muted")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self._ok = QPushButton("确定")
        set_btn_role(self._ok, "primary")
        self._ok.setDefault(True)
        self._ok.clicked.connect(self._done)
        row.addWidget(self._ok)
        col.addLayout(row)

        for btn in [self._once, self._rule, self._all, self._mine] + [b for _c, b in self._action_btns]:
            if btn is not None:
                btn.toggled.connect(self._sync)
        for _pair, box in self._cond_boxes:
            box.toggled.connect(self._sync)
        self._why.textChanged.connect(self._sync)
        self._sync()
        wire_button_cursors(self)

    # ------------------------------------------------------------ 拼

    def why(self) -> str:
        return self._why.text().strip()

    def rule(self):
        """按人现在的选择拼一条 `policy.InboxRule`；范围或处理还没选时回 None。只在「以后都不算缺」那一档有意义。"""
        from bll.inbox.policy import InboxRule

        if self._mine is not None and self._mine.isChecked():
            customers = (self._customer,)
        elif self._all.isChecked():
            customers = ()
        else:
            return None
        action = next((code for code, btn in self._action_btns if btn.isChecked()), "")
        if not action:
            return None
        conds: dict = {}
        for (ctrl, value), box in self._cond_boxes:
            if box.isChecked():
                conds.setdefault(ctrl, []).append(value)
        return InboxRule(item=self._key, action=action, customers=customers,
                         conds=tuple((c, tuple(v)) for c, v in conds.items()), reason=self.why())

    def opts(self) -> dict:
        """交给页签发出去的那一份：{"mode": once / rule, "why", "rule"（rule 那一档才有）, "also_waive"}。"""
        rule_mode = self.action == RULE
        return {"mode": self.action, "why": self.why(), "rule": self.rule() if rule_mode else None,
                "also_waive": bool(self._also.isChecked()) if rule_mode else True}

    def _compose_of(self, rule) -> tuple:
        """(规则全文, 存不进去的原因)。拼不出来不许让窗口动不了：记日志、当存不进去。"""
        try:
            if self._compose is not None:
                body, problems = self._compose(rule)
                return str(body or ""), [str(p) for p in problems or ()]
            from bll.inbox import policy

            return policy.format_body(rule), []
        except Exception:  # noqa: BLE001 - 堆栈只进日志
            _log.exception("收件规则全文没拼成")
            return "", ["规则全文这一次没拼成"]

    def _preview_of(self, rule) -> list:
        if self._preview is None:
            return []
        key = (rule.customers, rule.conds, rule.action)
        if key not in self._trials:
            try:
                self._trials[key] = [str(x) for x in self._preview(rule) or () if str(x)]
            except Exception:  # noqa: BLE001 - 试跑出错只是少几行数据
                _log.exception("收件规则试跑出错")
                self._trials[key] = []
        return list(self._trials[key])

    def _sync(self, *_a) -> None:
        rule_mode = self._rule.isChecked()
        was = self._rule_box.isVisibleTo(self)
        self._rule_box.setVisible(rule_mode)
        if rule_mode:
            rule = self.rule()
            if rule is None:
                self._text.setPlainText("")
                self._trial.setText("")
                self._problems = []
            else:
                body, self._problems = self._compose_of(rule)
                self._text.setPlainText(body)
                lines = self._preview_of(rule)
                if self._problems:
                    lines.append("存不进去：" + "；".join(p.rstrip("。") for p in self._problems))
                self._trial.setText("\n".join(lines))
        self._ok.setEnabled(self.can_confirm())
        if was != rule_mode:
            self.adjustSize()

    def can_confirm(self) -> bool:
        """「确定」亮不亮：只这一单恒亮；以后都不算缺要范围、处理选了，理由写了，存得进去。"""
        if not self._rule.isChecked():
            return True
        return self.rule() is not None and bool(self.why()) and not self._problems

    def _done(self) -> None:
        if not self.can_confirm():
            return
        self.action = RULE if self._rule.isChecked() else ONCE
        self.accept()

    # ------------------------------------------------------------ 测试与 Win7 那一关用

    def rule_allowed(self) -> bool:
        """「以后都不算缺」那一档摆没摆出来（开关关着 / 这一项交不了规则时不摆）。"""
        return not self._rule.isHidden()

    def pick_rule_mode(self, on: bool = True) -> None:
        (self._rule if on else self._once).setChecked(True)

    def pick_scope(self, mine: bool) -> None:
        btn = self._mine if mine else self._all
        if btn is not None:
            btn.setChecked(True)

    def scope_chosen(self) -> str:
        """现在选的范围：all / mine / ""（还没选）。"""
        if self._mine is not None and self._mine.isChecked():
            return "mine"
        return "all" if self._all.isChecked() else ""

    def scope_names(self) -> list:
        return [b.text() for b in (self._all, self._mine) if b is not None]

    def cond_names(self) -> list:
        return [box.text() for _pair, box in self._cond_boxes]

    def pick_conds(self, *names: str) -> None:
        for _pair, box in self._cond_boxes:
            box.setChecked(box.text() in names)

    def action_names(self) -> list:
        return [btn.text() for _code, btn in self._action_btns]

    def pick_action(self, code: str) -> None:
        for c, btn in self._action_btns:
            if c == code:
                btn.setChecked(True)

    def set_why(self, text: str) -> None:
        self._why.setText(text)

    def set_also_waive(self, on: bool) -> None:
        self._also.setChecked(bool(on))

    def confirm(self) -> None:
        """同点「确定」。"""
        self._done()

    def rule_text(self) -> str:
        return self._text.toPlainText()

    def trial_text(self) -> str:
        return self._trial.text()

    def unread_text(self) -> str:
        return self._unread.text() if not self._unread.isHidden() else ""


def demo_kwargs() -> dict:
    """Win7 弹窗关与界面护栏建窗用的示例（不连库、不调模型；名字是通用写法，不是哪一家厂的）。"""
    return dict(label="封胶", key="sealant", allow_rule=True, customer="示例门窗有限公司",
                classes=(("process", "加工", ("中空",)), ("transport", "运输", ("客户自提",))),
                actions=(("excuse", "不算缺"),),
                unread="这一单有 1 份文件 AI 没读到内容：DWG / DXF 图纸 1 份",
                preview=lambda _rule: ["这一单套得上", "这次核对过的另外 3 单里，「封胶」没收到或没收齐的 2 单，能套上 2 单"],
                compose=None)
