# -*- coding: utf-8 -*-
"""「本场信息」小窗：客户、联系人、目的、对话性质、存放位置（共享 / 撤回）、删除这场录音（2026-09-25 P8a）。

照手机端 `meeting_detail.dart` 的 `_MeetingInfoSheet`：四行当前值 + 各自的修改入口，
一条分隔，存放一行、删除一行。**选一项就关窗、把那一项的动作串交回页面**
（`"customer"` / `"contact"` / `"purpose"` / `"kind"` / `"share"` / `"delete"`；取消是空串），
由页面接着开对应的挑选窗、在线程里发 PATCH——小窗套小窗容易把返回值弄丢（手机端同口径）。

- **不联网就能建出来**：只看传进来的那一场（`MeetingSummary` / `MeetingDetail` / dict），
  Win7 模态排查那一关可以直接 `VisitInfoDialog(None, {...}).exec()`；
- 联系人一行没挂客户时置灰、tooltip「先关联客户」；存放是「只在录音的手机上」时共享键置灰，
  tooltip 写清要回手机上传（`present.SHARE_LOCAL_ACTION`）——**置灰的键都说为什么**；
- 叫法照契约 v0.12.1：「目的」「记录」（不再叫「拜访目的」）；
- QDialog 不是 QMessageBox（后者在 PySide2 离屏上必段错误）。
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from bll.brain import present
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors

TITLE = "本场信息"
DELETE_TEXT = "删除这场录音"
DELETE_NOTE = "音频会被真删，转写与复盘留着"
CONTACT_NEEDS_CUSTOMER = "先关联客户"

#: 动作串（页面据此开对应的挑选窗）
ACTION_CUSTOMER = "customer"
ACTION_CONTACT = "contact"
ACTION_PURPOSE = "purpose"
ACTION_KIND = "kind"
ACTION_SHARE = "share"
ACTION_DELETE = "delete"
ACTIONS = (ACTION_CUSTOMER, ACTION_CONTACT, ACTION_PURPOSE, ACTION_KIND, ACTION_SHARE, ACTION_DELETE)


def _get(m: Any, key: str, default: Any = None) -> Any:
    if m is None:
        return default
    if isinstance(m, dict):
        return m.get(key, default)
    return getattr(m, key, default)


def _s(v: Any) -> str:
    return str(v).strip() if isinstance(v, str) else ""


def share_block_reason(state: Any) -> str:
    """共享键为什么点不了；点得了返回空串。"""
    st = _s(state)
    if st == "local":
        return f"这场录音只在录音的手机上，还没上传，要{present.SHARE_LOCAL_ACTION}后才能共享"
    if not present.share_action_label(st):
        return "服务器没说这场存放在哪，暂时改不了共享"
    return ""


class VisitInfoDialog(QDialog):
    """`VisitInfoDialog.ask(parent, m)` → 动作串（取消 = 空串）。"""

    def __init__(self, parent: Optional[QWidget], meeting: Any) -> None:
        super().__init__(parent)
        self.setObjectName("brainVisitInfo")
        self.setWindowTitle(TITLE)
        self.setModal(True)
        self.setMinimumWidth(T.px(440))
        self._m = meeting
        self._action = ""
        self._buttons: Dict[str, QPushButton] = {}
        self._values: Dict[str, str] = {}

        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(20), T.px(16), T.px(20), T.px(14))
        v.setSpacing(T.px(10))
        head = QLabel(TITLE)
        head.setObjectName("visitInfoTitle")
        v.addWidget(head)

        m = meeting
        has_customer = isinstance(_get(m, "customer_id"), int)
        customer = present.plain(present.customer_name_for(m)) if has_customer else "未关联"
        contact_name = present.plain(_get(m, "contact_name"))
        cid = _get(m, "contact_id")
        contact = contact_name or (f"#{cid}" if isinstance(cid, int) else "未指定")
        purpose = present.plain(_get(m, "visit_purpose")) or "未标注"
        kind = present.kind_text(_get(m, "conversation_kind"))
        share_state = _get(m, "share_state")

        grid = QGridLayout()
        grid.setHorizontalSpacing(T.px(14))
        grid.setVerticalSpacing(T.px(10))
        rows = [
            (ACTION_CUSTOMER, "客户", customer, "更换" if has_customer else "关联", ""),
            (ACTION_CONTACT, "联系人", contact if has_customer else CONTACT_NEEDS_CUSTOMER,
             "指定" if contact == "未指定" else "更换",
             "" if has_customer else CONTACT_NEEDS_CUSTOMER),
            (ACTION_PURPOSE, "目的", purpose, "标注" if purpose == "未标注" else "修改", ""),
            (ACTION_KIND, "对话性质", kind, "修改", ""),
        ]
        r = 0
        for action, label, value, btn_text, blocked in rows:
            self._add_row(grid, r, action, label, value, btn_text, blocked)
            r += 1
        # 分隔线与「存放」一行放在同一张格子里：标签列对齐，不然「存放」那一行的值会往左错开
        line = QFrame()
        line.setObjectName("visitInfoRule")
        line.setFrameShape(QFrame.Shape.HLine)
        line.setFixedHeight(1)
        grid.addWidget(line, r, 0, 1, 3)
        share_text = present.share_action_label(share_state) or "共享给运营"
        self._add_row(grid, r + 1, ACTION_SHARE, "存放", present.share_state_label(share_state),
                      share_text, share_block_reason(share_state))
        v.addLayout(grid)

        del_row = QHBoxLayout()
        del_col = QVBoxLayout()
        del_col.setSpacing(T.px(2))
        del_btn = QPushButton(DELETE_TEXT)
        del_btn.setObjectName("visitInfoDelete")
        set_btn_role(del_btn, "muted")
        del_btn.setToolTip("录音原件会被真删、找不回来；转写与复盘会留着")
        del_btn.clicked.connect(lambda _c=False: self.pick(ACTION_DELETE))
        self._buttons[ACTION_DELETE] = del_btn
        del_col.addWidget(del_btn, 0, Qt.AlignmentFlag.AlignLeft)
        note = QLabel(DELETE_NOTE)
        note.setObjectName("visitInfoNote")
        del_col.addWidget(note)
        del_row.addLayout(del_col)
        del_row.addStretch(1)
        v.addLayout(del_row)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        close = QPushButton("关闭")
        set_btn_role(close, "muted")
        close.setAutoDefault(False)
        close.clicked.connect(self.reject)
        bottom.addWidget(close)
        v.addLayout(bottom)
        wire_button_cursors(self)

    def _add_row(self, grid: QGridLayout, r: int, action: str, label: str, value: str,
                 btn_text: str, blocked: str) -> None:
        lab = QLabel(label)
        lab.setObjectName("visitInfoLabel")
        grid.addWidget(lab, r, 0, Qt.AlignmentFlag.AlignTop)
        val = QLabel(value)
        val.setObjectName("visitInfoValue")
        val.setTextFormat(Qt.TextFormat.PlainText)            # 客户名、联系人、目的是服务器给的字
        val.setWordWrap(True)
        val.setProperty("muted", "true" if blocked else "false")
        grid.addWidget(val, r, 1)
        btn = QPushButton(btn_text)
        btn.setObjectName("visitInfoAction")
        btn.setFlat(True)
        btn.setEnabled(not blocked)
        btn.setToolTip(blocked)
        btn.clicked.connect(lambda _c=False, a=action: self.pick(a))
        grid.addWidget(btn, r, 2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        grid.setColumnStretch(1, 1)
        self._buttons[action] = btn
        self._values[action] = value

    # ------------------------------------------------------------------ 选

    def pick(self, action: str) -> None:
        """选定一项并关窗（没 exec 时只记下结果）。置灰的那一项不收。"""
        btn = self._buttons.get(action)
        if btn is not None and not btn.isEnabled():
            return
        self._action = action if action in ACTIONS else ""
        self.accept()

    def chosen_action(self) -> str:
        # 1 = Accepted（直接比数字：枚举转 int 在 PySide2 / PySide6 上口径不一）
        return self._action if int(self.result()) == 1 else ""

    # ------------------------------------------------------------------ 查（测试用）

    def button(self, action: str) -> Optional[QPushButton]:
        return self._buttons.get(action)

    def value_text(self, action: str) -> str:
        return self._values.get(action, "")

    # ------------------------------------------------------------------ 一步到位

    @staticmethod
    def ask(parent: Optional[QWidget], meeting: Any, *, exec_dialog: bool = True) -> str:
        """弹一次、等人选。返回动作串；取消 / 关窗返回空串。`exec_dialog=False` 只建不弹。"""
        dlg = VisitInfoDialog(parent, meeting)
        if not exec_dialog:
            return ""
        try:
            if int(dlg.exec()) != 1:
                return ""
            return dlg.chosen_action()
        finally:
            dlg.deleteLater()
