# -*- coding: utf-8 -*-
"""「客户」页的编辑区：基本信息 / 开票与账期 / 联系人三组表单 + 「历史记录」那一段（2026-09-25 P8a）。

字段、分组、标签文字**照手机端 `mobile_app/lib/pages/customer_edit.dart` 逐字核对**：
- 基本信息：最近联系（已有客户才有）、客户名称（必填）、简称、客户类型、企业性质、行业、
  人员规模（按客户说法记，如「五十来人」）、来源渠道（展会/转介绍/上门等）、地址；
- 开票与账期：税号、开户银行、银行账号、账期/信用备注；
- 联系人：每人一块「联系人 N」+ 主联系人 + 删除，姓名 / 职务、电话 / 微信、决策角色、备注；
  没有联系人时写「还没有联系人，点下面按钮添加。」，底下一颗「添加联系人」。

三条口径（别改松）
------------------
1. **服务器给的、本地清单里没有的枚举值原样保住**：客户类型、企业性质、决策角色都走
   `ChoiceChips`，当前值不在清单里时多摆一颗——手机端读成 null、下次保存把服务器上的值清掉的
   那个毛病（`customer_edit.dart:219-222`）电脑版不犯。取值一律回到 `bll.brain.drafts.CustomerDraft`，
   这里**不做任何业务判断**（校验、只发改动的 PATCH、联系人全量语义都在 drafts 里）。
2. **主联系人至多一个**：点亮一位，其余全部熄掉；再点一下亮着的那位 = 谁都不是主联系人（同手机端）。
3. **电话查重只提醒、不拦**：电话那一格改过、离开焦点时发 `phone_committed`，页面去服务器查
   （`lookup_by_phone`），查到挂在别家客户名下就在那一格下面写一句「这个号码已是「X」的联系人 Y」；
   查没查成都不影响保存。**旧号码的结果不许写在新号码下面**（P8a 第二轮复核 C12）：人在框里动一下，
   代次就加一，在路上的那一趟回来也丢掉；**查的途中切走了页面、结果被作废的，这个号码退回「没查过」**
   （C13），下次失焦或回到页面时补查——不然那句提醒就静默没了。

「历史记录」（`HistoryView`）在这里而不在页面里：它和表单同属「一家客户的详情」，
页面只管取数（`list_meetings(customer_id=…)`）与跳转（点一行去「会话记录」那一场）。
**叫法照契约 v0.12.1**：那一节叫「历史记录」（spec 里的「拜访与通话」已改名），
空态照手机端原文；管理员那句单说——服务器只给你看你自己录的，别让人以为「这家客户没人拜访过」。
2026-09-27 第二轮 S7 起「会话记录」有了管理员才看得到的「团队共享」视图：管理员那句空态指过去，
状态条上摆一颗「去团队共享看」（发 `team_requested`，页面接去会话记录页的团队共享、带上这家客户）。

界面纯文字（铁律 5）：图标一律 `line_icons` 画；服务器来的自由文本（记录的主题、历史记录那一行、
查重提醒）先过 `present.plain()`，显示它们的标签一律 `PlainText`（`<b>` 这类不许被当成富文本画出来，
P8a 复核 R3#6）。**输入框里保留原值**：框里的字要存回服务器，剥过的话一保存就把客户数据改写了。

整块置灰（页面在写、或本机登录失效）走 `set_disabled_reason(原因)`：不光 `setEnabled(False)`，
里面每颗键的 tooltip 都换成那句原因、放开时换回原来的——灰着却不说为什么是铁律 6 点名最糟的那种（R2#10）。
「上一趟保存超时、其实已经存上了」之后页面换底走 `rebase(draft)`（第二轮核验对 C15 的延伸），不走 `load`：
只改和框里现在不一样的那几格，联系人内容对得上时只补服务器给的 id——整块重摆会把电话查重那句提醒、
人正在填的那一格一起冲掉。
样式在 `ui/styles/pages/customers.qss`（选择器都挂在「客户」页的 pageKey 下，不污染别页）。
"""

from __future__ import annotations

from typing import Any, List, Optional, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from bll.brain.drafts import ContactDraft, CustomerDraft
from bll.widgets.theme import T
from ui.styles.loader import refresh_style, set_btn_role
from ui.widgets.brain.choice_chips import ChoiceChips
from ui.widgets.brain.state_panel import StatePanel
from ui.widgets.brain.status_chip import StatusChip
from ui.widgets.line_icons import bind_icon

# ── 标签文字（手机端 customer_edit.dart 原文；页面与测试共用一份） ──────────────────
GROUP_BASIC = "基本信息"
GROUP_BILLING = "开票与账期"
GROUP_CONTACTS = "联系人"
GROUP_HISTORY = "历史记录"

LABELS = {
    "name": "客户名称（必填）",
    "short_name": "简称",
    "company_type": "客户类型",
    "enterprise_nature": "企业性质",
    "industry": "行业",
    "staff_size_text": "人员规模（按客户说法记，如「五十来人」）",
    "source_channel": "来源渠道（展会/转介绍/上门等）",
    "address": "地址",
    "tax_no": "税号",
    "bank_name": "开户银行",
    "bank_account": "银行账号",
    "credit_note": "账期/信用备注",
}
CONTACT_LABELS = {
    "name": "姓名",
    "role": "职务",
    "phone": "电话",
    "wechat": "微信",
    "decision_role": "决策角色",
    "note": "备注",
}
PRIMARY_TEXT = "主联系人"
DELETE_CONTACT_TEXT = "删除"
ADD_CONTACT_TEXT = "添加联系人"
ADD_CONTACT_TIP = "再加一位联系人（点「保存」之后才存进明言大脑）"
NO_CONTACTS_TEXT = "还没有联系人，点下面按钮添加。"

#: 置灰时存「原来那句 tooltip」的动态属性名（放开时换回去）
_NORMAL_TIP_PROP = "brainNormalTip"

#: 历史记录的空态：手机端原文（customer_edit.dart `_historyGroup`，契约 v0.12.1 的新叫法）
HISTORY_EMPTY = "还没有挂在这个客户名下的记录。录音或记笔记时选它，或在记录详情里「关联客户」。"
#: 管理员看到的那句：服务器只给你看你自己录的（admin 也不例外），别让人以为这家没人去过；
#: 销售共享出来的在「会话记录 · 团队共享」里（2026-09-27 第二轮 S7），状态条上那颗键直接过去
HISTORY_EMPTY_ADMIN = ("你自己录的记录里没有挂在这家的（服务器只给你看你自己录的；"
                       "销售共享出来的在「会话记录 · 团队共享」里）。")
#: 管理员空态那颗键
HISTORY_TEAM_ACTION = "去团队共享看"
HISTORY_LOADING = "正在从明言大脑取这家的历史记录……"
HISTORY_FAILED = "历史记录没取回来："

#: 自由文本字段：草稿属性名（= 服务器键名）的摆放顺序，(组, 键)
_TEXT_KEYS = ("name", "short_name", "industry", "staff_size_text", "source_channel", "address",
              "tax_no", "bank_name", "bank_account", "credit_note")


def _label(text: str, object_name: str = "customerFieldLabel") -> QLabel:
    lab = QLabel(text)
    lab.setObjectName(object_name)
    lab.setWordWrap(True)
    return lab


def _field_box(label: str, edit: QWidget) -> QWidget:
    """一格：上面一行小标签、下面输入框（半屏时两格并排也放得下，长标签自己折行）。"""
    box = QWidget()
    col = QVBoxLayout(box)
    col.setContentsMargins(0, 0, 0, 0)
    col.setSpacing(T.px(4))
    col.addWidget(_label(label))
    col.addWidget(edit)
    return box


def _group(title: str) -> tuple:
    """一组：圆角卡片 + 小节标题。返回 (卡片, 卡片里的竖排)。"""
    frame = QFrame()
    frame.setObjectName("customerGroup")
    frame.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    col = QVBoxLayout(frame)
    col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
    col.setSpacing(T.px(10))
    head = QLabel(title)
    head.setObjectName("customerGroupTitle")
    col.addWidget(head)
    return frame, col


class ContactRow(QFrame):
    """一位联系人的编辑块。取值用 `to_draft()`（回到 `ContactDraft`，id 原样带着）。"""

    #: 人点了「删除」（交给编辑区去拿掉这一块）
    remove_requested = Signal(object)
    #: 人点了「主联系人」：(这一块, 要不要设成主联系人)
    primary_requested = Signal(object, bool)
    #: 电话那一格改过、离开了焦点：(这一块, 电话原文)
    phone_committed = Signal(object, str)
    #: 任何一格改了
    changed = Signal()

    def __init__(self, index: int, draft: Optional[ContactDraft] = None, *,
                 roles: Sequence[str] = (), parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("contactRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        d = draft or ContactDraft()
        self._id = d.id
        self._primary = bool(d.is_primary)
        #: 上一次交出去查重的号码（归一化后）；没改过就不再查。None = 还没查成（下次失焦一定查）
        self._committed_phone: Optional[str] = self._norm(d.phone)
        #: 查重的代次：交出去一次加一，人在框里动一下也加一（C12：A 交出去查、人接着改成 B，
        #: A 的结果回来时代次对不上就丢掉，不许写在 B 那一行下面）
        self.lookup_gen = 0
        #: 查重结果被页面作废了（人查的途中切走了页面），回到页面要补查（C13）
        self._phone_unchecked = False

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(12), T.px(10), T.px(12), T.px(10))
        col.setSpacing(T.px(8))

        head = QHBoxLayout()
        head.setSpacing(T.px(8))
        self._title = QLabel("")
        self._title.setObjectName("contactTitle")
        head.addWidget(self._title, 1)
        self._primary_btn = QPushButton(PRIMARY_TEXT)
        set_btn_role(self._primary_btn, "toggle")
        self._primary_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._primary_btn.setToolTip("一家客户只认一位主联系人：点亮这一位，别的自动熄掉；再点一下就谁都不是")
        self._primary_btn.clicked.connect(lambda _c=False: self.primary_requested.emit(
            self, not self._primary))
        head.addWidget(self._primary_btn)
        self._delete_btn = QPushButton(DELETE_CONTACT_TEXT)
        self._delete_btn.setObjectName("contactDelete")
        self._delete_btn.setFlat(True)
        self._delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._delete_btn.setToolTip("拿掉这一位联系人（点「保存」之后才真的从明言大脑删掉）")
        self._delete_btn.clicked.connect(lambda _c=False: self.remove_requested.emit(self))
        head.addWidget(self._delete_btn)
        col.addLayout(head)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(T.px(12))
        grid.setVerticalSpacing(T.px(8))
        self._edits = {}
        for key in ("name", "role", "phone", "wechat", "note"):
            edit = QLineEdit(str(getattr(d, key) or ""))
            edit.setObjectName(f"contact_{key}")
            edit.textEdited.connect(lambda _t="": self.changed.emit())
            self._edits[key] = edit
        self._edits["phone"].textEdited.connect(self._on_phone_edited)
        self._edits["phone"].editingFinished.connect(self._on_phone_done)
        grid.addWidget(_field_box(CONTACT_LABELS["name"], self._edits["name"]), 0, 0)
        grid.addWidget(_field_box(CONTACT_LABELS["role"], self._edits["role"]), 0, 1)
        grid.addWidget(_field_box(CONTACT_LABELS["phone"], self._edits["phone"]), 1, 0)
        grid.addWidget(_field_box(CONTACT_LABELS["wechat"], self._edits["wechat"]), 1, 1)
        # 查重那句单占一行、横跨两格：塞在电话那一格里会把同一行的「微信」挤得上下错位
        self._phone_note = QLabel("")
        self._phone_note.setObjectName("contactPhoneNote")
        self._phone_note.setWordWrap(True)
        self._phone_note.setTextFormat(Qt.TextFormat.PlainText)     # 里面有别家的客户名
        self._phone_note.hide()
        grid.addWidget(self._phone_note, 2, 0, 1, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        col.addLayout(grid)

        col.addWidget(_label(CONTACT_LABELS["decision_role"]))
        self._roles = ChoiceChips(self, options=list(roles), current=d.decision_role, clearable=True)
        self._roles.changed.connect(lambda _v: self.changed.emit())
        col.addWidget(self._roles)
        col.addWidget(_field_box(CONTACT_LABELS["note"], self._edits["note"]))

        self.set_index(index)
        self._paint_primary()

    # ------------------------------------------------------------------ 取 / 设

    @staticmethod
    def _norm(phone: Any) -> str:
        from bll.brain.client import normalize_phone

        return normalize_phone(phone)

    @property
    def contact_id(self) -> Optional[int]:
        return self._id

    def set_contact_id(self, cid: Optional[int]) -> None:
        """换底时补上服务器给的 id（`CustomerEditor.rebase`：上一趟新加的这一位已经落地了）。"""
        self._id = cid

    def set_index(self, index: int) -> None:
        """「联系人 N」（删掉中间一位后其余的重排号）。"""
        self._title.setText(f"联系人 {int(index) + 1}")

    def title_text(self) -> str:
        return self._title.text()

    def is_primary(self) -> bool:
        return self._primary

    def set_primary(self, on: bool) -> None:
        self._primary = bool(on)
        self._paint_primary()

    def _paint_primary(self) -> None:
        self._primary_btn.setProperty("toggleActive", self._primary)
        refresh_style(self._primary_btn)

    def to_draft(self) -> ContactDraft:
        return ContactDraft(
            id=self._id, name=self._edits["name"].text(), role=self._edits["role"].text(),
            phone=self._edits["phone"].text(), wechat=self._edits["wechat"].text(),
            note=self._edits["note"].text(), decision_role=self._roles.value(),
            is_primary=self._primary)

    def edit(self, key: str) -> QLineEdit:
        """某一格的输入框（name / role / phone / wechat / note；测试与页面用）。"""
        return self._edits[key]

    def role_chips(self) -> ChoiceChips:
        return self._roles

    def primary_button(self) -> QPushButton:
        return self._primary_btn

    def delete_button(self) -> QPushButton:
        return self._delete_btn

    # ------------------------------------------------------------------ 电话查重

    def _on_phone_edited(self, _text: str = "") -> None:
        """人在电话框里动了一下（C12）：那句提醒收起来，在路上的那一趟作废（代次加一）；
        交出去的那个号码也不再算「查过了」——提醒已经收起来了，改回原号码再失焦得重新查一遍，
        不然那句提醒就再也回不来。"""
        self.lookup_gen += 1
        self._committed_phone = None
        self._phone_unchecked = False
        self.set_phone_note("")

    def _on_phone_done(self) -> None:
        norm = self._norm(self._edits["phone"].text())
        if norm == self._committed_phone:
            return                     # 没改过（只是焦点离开）：不查，也不动已有的那句提醒
        self._committed_phone = norm
        self._phone_unchecked = False
        self.phone_committed.emit(self, self._edits["phone"].text())

    def mark_phone_unchecked(self) -> None:
        """查重的结果被页面作废了（C13：查的途中人切走了页面）：这个号码退回「没查过」，
        下次失焦或回到页面（`recheck_phone`）时补查——原先交出去那一刻就记成查过了，提醒静默没了。"""
        self._committed_phone = None
        self._phone_unchecked = True

    def phone_unchecked(self) -> bool:
        return self._phone_unchecked

    def recheck_phone(self) -> bool:
        """被作废过的那一次补查一遍（页面回到前台时调）。发出去了返回 True。"""
        if not self._phone_unchecked:
            return False
        self._on_phone_done()
        return True

    def set_phone_note(self, text: str) -> None:
        """电话那一格下面那句（查重结果 / 没查成）。空串 = 藏起来。"""
        text = str(text or "")
        self._phone_note.setText(text)
        self._phone_note.setVisible(bool(text))

    def phone_note(self) -> str:
        return self._phone_note.text()


class CustomerEditor(QWidget):
    """三组表单。`load(draft, …)` 摆值，`draft()` 取值（一个新的 `CustomerDraft`）。"""

    #: 任何一格改了（页面据此判「有没有没保存的改动」时不靠它——那一律拿 draft 比）
    changed = Signal()
    #: 某位联系人的电话改过、离开了焦点：(那一块 ContactRow, 电话原文)
    phone_committed = Signal(object, str)

    def __init__(self, parent: Optional[QWidget] = None, *, company_types: Sequence[str] = (),
                 enterprise_natures: Sequence[str] = (), contact_roles: Sequence[str] = ()) -> None:
        super().__init__(parent)
        self.setObjectName("customerEditor")
        self._company_types = list(company_types)
        self._natures = list(enterprise_natures)
        self._roles = list(contact_roles)
        self._rows: List[ContactRow] = []
        #: 整块置灰的原因（空串 = 放开），见文件头
        self._disabled_reason = ""

        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(T.px(12))

        self._edits = {}
        for key in _TEXT_KEYS:
            edit = QLineEdit()
            edit.setObjectName(f"customer_{key}")
            edit.textEdited.connect(lambda _t="": self.changed.emit())
            self._edits[key] = edit

        # ---- 基本信息 ----
        basic, bcol = _group(GROUP_BASIC)
        self._basic_group = basic
        self._last_contact = QLabel("")
        self._last_contact.setObjectName("customerHint")
        self._last_contact.setTextFormat(Qt.TextFormat.PlainText)
        self._last_contact.hide()
        bcol.addWidget(self._last_contact)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(T.px(12))
        grid.setVerticalSpacing(T.px(10))
        grid.addWidget(_field_box(LABELS["name"], self._edits["name"]), 0, 0)
        grid.addWidget(_field_box(LABELS["short_name"], self._edits["short_name"]), 0, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        bcol.addLayout(grid)
        bcol.addWidget(_label(LABELS["company_type"]))
        self._company_chips = ChoiceChips(self, options=self._company_types, clearable=True)
        self._company_chips.changed.connect(lambda _v: self.changed.emit())
        bcol.addWidget(self._company_chips)
        bcol.addWidget(_label(LABELS["enterprise_nature"]))
        self._nature_chips = ChoiceChips(self, options=self._natures, clearable=True)
        self._nature_chips.changed.connect(lambda _v: self.changed.emit())
        bcol.addWidget(self._nature_chips)
        grid2 = QGridLayout()
        grid2.setContentsMargins(0, 0, 0, 0)
        grid2.setHorizontalSpacing(T.px(12))
        grid2.setVerticalSpacing(T.px(10))
        grid2.addWidget(_field_box(LABELS["industry"], self._edits["industry"]), 0, 0)
        grid2.addWidget(_field_box(LABELS["staff_size_text"], self._edits["staff_size_text"]), 0, 1)
        grid2.addWidget(_field_box(LABELS["source_channel"], self._edits["source_channel"]), 1, 0, 1, 2)
        grid2.addWidget(_field_box(LABELS["address"], self._edits["address"]), 2, 0, 1, 2)
        grid2.setColumnStretch(0, 1)
        grid2.setColumnStretch(1, 1)
        bcol.addLayout(grid2)
        col.addWidget(basic)

        # ---- 开票与账期 ----
        billing, lcol = _group(GROUP_BILLING)
        grid3 = QGridLayout()
        grid3.setContentsMargins(0, 0, 0, 0)
        grid3.setHorizontalSpacing(T.px(12))
        grid3.setVerticalSpacing(T.px(10))
        grid3.addWidget(_field_box(LABELS["tax_no"], self._edits["tax_no"]), 0, 0, 1, 2)
        grid3.addWidget(_field_box(LABELS["bank_name"], self._edits["bank_name"]), 1, 0)
        grid3.addWidget(_field_box(LABELS["bank_account"], self._edits["bank_account"]), 1, 1)
        grid3.addWidget(_field_box(LABELS["credit_note"], self._edits["credit_note"]), 2, 0, 1, 2)
        grid3.setColumnStretch(0, 1)
        grid3.setColumnStretch(1, 1)
        lcol.addLayout(grid3)
        col.addWidget(billing)

        # ---- 联系人 ----
        contacts, ccol = _group(GROUP_CONTACTS)
        self._no_contacts = QLabel(NO_CONTACTS_TEXT)
        self._no_contacts.setObjectName("customerHint")
        self._no_contacts.setWordWrap(True)
        ccol.addWidget(self._no_contacts)
        self._rows_box = QVBoxLayout()
        self._rows_box.setContentsMargins(0, 0, 0, 0)
        self._rows_box.setSpacing(T.px(10))
        ccol.addLayout(self._rows_box)
        add_row = QHBoxLayout()
        self._add_btn = QPushButton(ADD_CONTACT_TEXT)
        set_btn_role(self._add_btn, "ghost")
        self._add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add_btn.setToolTip(ADD_CONTACT_TIP)
        bind_icon(self._add_btn, "plus")
        self._add_btn.clicked.connect(lambda _c=False: self._on_add())
        add_row.addWidget(self._add_btn)
        add_row.addStretch()
        ccol.addLayout(add_row)
        col.addWidget(contacts)

        self.load(CustomerDraft(), is_new=True)

    # ------------------------------------------------------------------ 摆值

    def load(self, draft: CustomerDraft, *, last_contact: Optional[str] = None,
             is_new: bool = False) -> None:
        """把一份草稿摆上来（不发 `changed`）。已有客户顶上多一行「最近联系 …」。"""
        from bll.brain.present import last_contact_label

        d = draft or CustomerDraft()
        for key in _TEXT_KEYS:
            self._edits[key].setText(str(getattr(d, key) or ""))
        self._company_chips.set_options(self._company_types, d.company_type, clearable=True)
        self._nature_chips.set_options(self._natures, d.enterprise_nature, clearable=True)
        if is_new:
            self._last_contact.hide()
            self._last_contact.setText("")
        else:
            self._last_contact.setText(last_contact_label(last_contact))
            self._last_contact.show()
        for row in list(self._rows):
            self._drop_row(row)
        self._rows = []
        for c in d.contacts:
            self._append_row(c)
        self._sync_rows()
        if self._disabled_reason:
            self._apply_disabled_tips()         # 灰着的时候新摆上来的那几颗键也要说为什么

    def rebase(self, draft: CustomerDraft, *, last_contact: Optional[str] = None) -> None:
        """换底（页面在「上一趟保存超时、其实已经存上了」之后调，`CustomerDraft.rebase_after`）：
        只改和框里现在不一样的那几格——人正在填的那一格值没变，就不去动它（光标、没失焦的字都留着）。
        联系人一一对得上（内容相同、只差服务器给的 id）时只补 id，那几块不重摆：电话查重那句提醒
        还挂在上面；对不上才整块重摆。不发 `changed`（同 `load`）。"""
        d = draft or CustomerDraft()
        for key in _TEXT_KEYS:
            want = str(getattr(d, key) or "")
            if self._edits[key].text() != want:
                self._edits[key].setText(want)
        if self._company_chips.value() != d.company_type:
            self._company_chips.set_options(self._company_types, d.company_type, clearable=True)
        if self._nature_chips.value() != d.enterprise_nature:
            self._nature_chips.set_options(self._natures, d.enterprise_nature, clearable=True)
        from bll.brain.present import last_contact_label

        self._last_contact.setText(last_contact_label(last_contact))
        self._last_contact.show()
        rows = list(self._rows)
        same = len(rows) == len(d.contacts) and all(
            row.to_draft().to_payload(with_id=False) == c.to_payload(with_id=False)
            for row, c in zip(rows, d.contacts))
        if same:
            for row, c in zip(rows, d.contacts):
                row.set_contact_id(c.id)
            return
        for row in rows:
            self._drop_row(row)
        self._rows = []
        for c in d.contacts:
            self._append_row(c)
        self._sync_rows()
        if self._disabled_reason:
            self._apply_disabled_tips()

    # ------------------------------------------------------------------ 整块置灰

    def set_disabled_reason(self, reason: str) -> None:
        """整块置灰并说为什么（页面在写 / 本机登录失效）；空串 = 放开。

        灰着时里面每颗键的 tooltip 都换成这句原因（原来那句记在键上），放开时换回原来的。"""
        self._disabled_reason = str(reason or "")
        self.setEnabled(not self._disabled_reason)
        self.setToolTip(self._disabled_reason)
        self._apply_disabled_tips()

    def disabled_reason(self) -> str:
        return self._disabled_reason

    def _apply_disabled_tips(self) -> None:
        reason = self._disabled_reason
        for btn in self.findChildren(QPushButton):
            normal = btn.property(_NORMAL_TIP_PROP)
            if reason:
                if normal is None:
                    btn.setProperty(_NORMAL_TIP_PROP, btn.toolTip())
                btn.setToolTip(reason)
            elif normal is not None:
                btn.setToolTip(str(normal))
                btn.setProperty(_NORMAL_TIP_PROP, None)

    def draft(self) -> CustomerDraft:
        """现在表单上的值 → 一份新的草稿（枚举原值保住，联系人 id 原样带着）。"""
        vals = {key: self._edits[key].text() for key in _TEXT_KEYS}
        return CustomerDraft(
            company_type=self._company_chips.value(),
            enterprise_nature=self._nature_chips.value(),
            contacts=[row.to_draft() for row in self._rows],
            **vals,
        )

    # ------------------------------------------------------------------ 联系人

    def add_contact(self, **kw: Any) -> ContactRow:
        """加一位联系人（页面预填电话时也走这里）。"""
        row = self._append_row(ContactDraft(**kw))
        self._sync_rows()
        if self._disabled_reason:
            self._apply_disabled_tips()
        self.changed.emit()
        return row

    def _on_add(self) -> None:
        row = self.add_contact()
        row.edit("name").setFocus()

    def _append_row(self, draft: ContactDraft) -> ContactRow:
        row = ContactRow(len(self._rows), draft, roles=self._roles, parent=self)
        row.remove_requested.connect(self._on_remove)
        row.primary_requested.connect(self._on_primary)
        row.phone_committed.connect(self.phone_committed)
        row.changed.connect(self.changed)
        self._rows.append(row)
        self._rows_box.addWidget(row)
        return row

    def _drop_row(self, row: ContactRow) -> None:
        self._rows_box.removeWidget(row)
        row.hide()
        row.setParent(None)
        row.deleteLater()

    def _on_remove(self, row: ContactRow) -> None:
        if row not in self._rows:
            return
        self._rows.remove(row)
        self._drop_row(row)
        self._sync_rows()
        self.changed.emit()

    def _on_primary(self, row: ContactRow, on: bool) -> None:
        for r in self._rows:
            r.set_primary(bool(on) and r is row)
        self.changed.emit()

    def _sync_rows(self) -> None:
        for i, r in enumerate(self._rows):
            r.set_index(i)
        self._no_contacts.setVisible(not self._rows)

    def contact_rows(self) -> List[ContactRow]:
        return list(self._rows)

    # ------------------------------------------------------------------ 查（测试与页面用）

    def edit(self, key: str) -> QLineEdit:
        return self._edits[key]

    def company_chips(self) -> ChoiceChips:
        return self._company_chips

    def nature_chips(self) -> ChoiceChips:
        return self._nature_chips

    def last_contact_text(self) -> str:
        return "" if self._last_contact.isHidden() else self._last_contact.text()

    def focus_name(self) -> None:
        self._edits["name"].setFocus()


# ════════════════════════════════════════════════════════════════════ 历史记录

class ClickRow(QFrame):
    """点得动的一行（历史记录、「上次这家」的条目共用）：鼠标左键、回车、空格都算点。

    不用 `event.position()`（Qt5 没有）：松手时用 `QCursor.pos()` 判还在不在这一行上。
    """

    clicked = Signal()

    def __init__(self, object_name: str, parent: Optional[QWidget] = None, *,
                 clickable: bool = True) -> None:
        super().__init__(parent)
        self.setObjectName(object_name)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, clickable)
        self._clickable = clickable
        self._pressed = False
        self.setProperty("clickable", bool(clickable))
        if clickable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def is_clickable(self) -> bool:
        return self._clickable

    def click(self) -> None:
        """替人点一下（测试用；点不动的行什么都不做）。"""
        if self._clickable:
            self.clicked.emit()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self._clickable and event.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._pressed and event.button() == Qt.MouseButton.LeftButton:
            self._pressed = False
            if self.rect().contains(self.mapFromGlobal(QCursor.pos())):
                self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if self._clickable and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter,
                                                Qt.Key.Key_Space):
            self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)


def row_label(text: str, object_name: str) -> QLabel:
    """历史记录与「上次这家」的一行字。装的是服务器来的文字：按纯文字画（`<b>` 不当富文本）。"""
    lab = QLabel(text)
    lab.setObjectName(object_name)
    lab.setTextFormat(Qt.TextFormat.PlainText)
    lab.setWordWrap(True)
    # 字交给行去收点击（QLabel 默认不吃鼠标，事件会往上传到行）
    lab.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    return lab


class HistoryView(QFrame):
    """客户详情里的「历史记录」：这家客户名下（**你自己录的**）记录，一行一场，点一行去那一场。"""

    #: 人点了某一场：记录 id
    meeting_requested = Signal(int)
    #: 管理员在空态上点了「去团队共享看」（页面接去会话记录页的团队共享、带上这家客户）
    team_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("customerGroup")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(8))
        head = QLabel(GROUP_HISTORY)
        head.setObjectName("customerGroupTitle")
        col.addWidget(head)
        self._state = StatePanel(self)
        col.addWidget(self._state)
        self._rows_box = QVBoxLayout()
        self._rows_box.setContentsMargins(0, 0, 0, 0)
        self._rows_box.setSpacing(T.px(6))
        col.addLayout(self._rows_box)
        self._more = QLabel("")
        self._more.setObjectName("customerHint")
        self._more.setWordWrap(True)
        self._more.setTextFormat(Qt.TextFormat.PlainText)
        self._more.hide()
        col.addWidget(self._more)
        self._rows: List[ClickRow] = []
        self._row_texts: List[str] = []

    # ------------------------------------------------------------------ 说

    def state_panel(self) -> StatePanel:
        return self._state

    def show_loading(self) -> None:
        self._clear_rows()
        self._state.show_loading(HISTORY_LOADING)

    def show_error(self, err: Any, *, retry=None) -> None:
        """没取回来：清掉旧的几行（列不出绝不说成没有，也不拿上一家的冒充这一家的）。"""
        self._clear_rows()
        self._state.show_error(err, retry=retry, prefix=HISTORY_FAILED)

    def clear(self) -> None:
        self._clear_rows()
        self._state.clear()

    def set_meetings(self, items: Sequence[Any], *, total: Optional[int] = None,
                     admin: bool = False) -> None:
        """摆出来。空的时候照手机端说一句；管理员另一句（服务器只给你看你自己录的），
        并摆一颗「去团队共享看」——销售共享出来的那几场在那儿（销售没有那个视图，不摆键）。"""
        from bll.brain.present import (
            plain,
            status_tone,
            timeline_label,
            timeline_status,
        )

        self._clear_rows()
        items = list(items or [])
        if not items:
            if admin:
                self._state.show_message(HISTORY_EMPTY_ADMIN, action_text=HISTORY_TEAM_ACTION,
                                         on_action=self._ask_for_team)
            else:
                self._state.show_message(HISTORY_EMPTY)
            return
        self._state.clear()
        for m in items:
            mid = getattr(m, "id", None)
            row = ClickRow("historyRow", self, clickable=isinstance(mid, int))
            if isinstance(mid, int):
                row.setToolTip(f"去「会话记录」看记录 #{mid}")
                row.clicked.connect(lambda m_id=mid: self.meeting_requested.emit(m_id))
            rcol = QVBoxLayout(row)
            rcol.setContentsMargins(T.px(10), T.px(6), T.px(8), T.px(6))
            rcol.setSpacing(T.px(2))
            texts = []
            # 主题单独一行在上（手机端：客户页里客户名是废话，主题才认得出是哪场）；
            # 主题是从纪要首条回落来的（title_source=minutes）就不摆，同手机端
            title = plain(getattr(m, "title", None) or "")
            if title and getattr(m, "title_source", None) != "minutes":
                rcol.addWidget(row_label(title, "historyTitle"))
                texts.append(title)
            # 目的、和谁谈、状态都是服务器来的：过一道 plain()（重复过也不改字，只剥记号）
            line = plain(timeline_label(m)) or "时间未提供"
            line_row = QHBoxLayout()
            line_row.setSpacing(T.px(8))
            line_row.addWidget(row_label(line, "historyLine"), 1)
            texts.append(line)
            status = plain(timeline_status(m))
            if status:
                chip = StatusChip(status, status_tone(getattr(m, "status", None),
                                                      getattr(m, "share_state", None)), row)
                chip.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                line_row.addWidget(chip, 0, Qt.AlignmentFlag.AlignTop)
                texts.append(status)
            rcol.addLayout(line_row)
            self._rows_box.addWidget(row)
            self._rows.append(row)
            self._row_texts.append(" ".join(texts))
        if isinstance(total, int) and total > len(items):
            self._more.setText(f"只列了最近 {len(items)} 场，一共 {total} 场；更早的到「会话记录」里看。")
            self._more.show()

    # ------------------------------------------------------------------ 查（测试用）

    def row_texts(self) -> List[str]:
        return list(self._row_texts)

    def click_row(self, index: int) -> None:
        if 0 <= index < len(self._rows):
            self._rows[index].click()

    def more_text(self) -> str:
        return "" if self._more.isHidden() else self._more.text()

    def _ask_for_team(self) -> None:
        self.team_requested.emit()

    def _clear_rows(self) -> None:
        for row in self._rows:
            self._rows_box.removeWidget(row)
            row.hide()
            row.setParent(None)
            row.deleteLater()
        self._rows = []
        self._row_texts = []
        self._more.hide()
        self._more.setText("")
