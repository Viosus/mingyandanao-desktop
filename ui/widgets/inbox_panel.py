"""资源页文件夹里的「AI收件箱」页签（2026-09-28）。

只摆一份 `bll/inbox/service.InboxResult`，业务一件不做：填写、确认、撤回、打开出处、让 AI 读、重新核对、
停止都发信号交给资源页（`activity/orders_activity.py`）去办，那边再交给 `bll/inbox/answers` 与
`activity/inbox_board`。

摆法：
- 顶上一句结论（`InboxResult.summary()`）+ 转圈 + 停止 + 三颗图标键（复制追问清单 / 让 AI 读一遍 / 重新核对）；
- 一棵树：没收到 / 有冲突 / 可推断 / 已收到 / 不用问·待定·可不填（最后一组缺省收起）、工厂能不能做、说明。
  每行三列：项 | 值 | 从哪来。**规则依据、原文片段、哪几行要问，一律放悬停**（铁律 12：界面只写名字、数据、结果）。
- 双击：没收到 / 没收齐 / 有冲突 / 可推断 → 补答小窗；已收到 → 打开出处那份文件。右键菜单同几样。
纯文字（铁律 5）。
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
from ui.widgets.tips import item_data_tip

_ROLE = Qt.ItemDataRole.UserRole
_COLUMNS = ("项", "值", "从哪来")

#: 能补答的状态
_ASKABLE = ("missing", "partial", "conflict", "inferred", "manual", "confirmed")


def _group_key(text: str) -> str:
    """分组的名字（去掉后面的条数与结论），重摆时按它记住哪几组展开着。"""
    import re

    return re.split("[（：]", str(text or ""), maxsplit=1)[0]


def _signature(result, ai_said: str) -> tuple:
    """这一份摆出来是什么样（比「要不要重摆」用）：每一项的状态、值、出处、说明，外加结论与说明页。"""
    items = tuple((r.spec.key, r.status, r.value, r.note, _sources(r.evidences),
                   tuple((e.value, e.quote, e.rule) for e in r.evidences)) for r in result.items)
    cap = result.capability
    cap_sig = (cap.summary, tuple((g.config, g.status, g.lines, tuple(g.reasons)) for g in cap.groups),
               len(cap.missing)) if cap is not None else None
    return (result.order_id, result.summary(), items, cap_sig, tuple(result.notes), ai_said)


def _sources(evidences) -> str:
    return "；".join(dict.fromkeys(str(e.source) for e in evidences if str(e.source or "")))


def _tooltip(res) -> str:
    from bll.inbox.checklist import STATUS_ZH

    lines = [f"{res.spec.label}：{STATUS_ZH.get(res.status, res.status)}"]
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
    return "\n".join(lines)


class InboxAnswerDialog(QDialog):
    """补答一项：单选给问卷选项（可以手写「其他」），填空就是一格。**不预填任何猜的值**（铁律 3）。

    `exec()` 之后看 `action`：fill（保存）/ confirm（确认推断）/ clear（撤回）/ ""（取消）。
    """

    def __init__(self, parent: QWidget | None, *, label: str, kind: str, options=(),
                 inferred: str = "", can_clear: bool = False) -> None:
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

    #: 测试缝：False = 补答小窗不 exec，改由 `answer_hook(dialog)` 决定（离屏用例用）
    exec_dialogs = True

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("inboxPanel")
        self._result = None
        self.answer_hook = None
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
        col.addLayout(top)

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

    def show_result(self, result, *, ai_said: str = "", reading: bool = False) -> None:
        self._result = result
        self._copy_btn.setEnabled(True)
        self._read_btn.setEnabled(True)
        self._recheck_btn.setEnabled(True)
        summary = result.summary()
        if reading:
            summary = f"AI 正在读这一单的文件；{summary}"
        self._summary.setText(summary)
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
        for name, rows in result.groups():
            group = self._group(f"{name}（{len(rows)}）")
            for r in rows:
                self._row(group, r)
            group.setExpanded(expanded.get(name, not name.startswith("不用问")))
        self._capability(result, expanded)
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

    def _row(self, group: QTreeWidgetItem, res) -> None:
        value = res.value
        if not value:
            value = res.note if res.status in ("pending", "not_needed") else "未提供"
        label = f"{res.spec.no}. {res.spec.label}" if res.spec.no else res.spec.label
        it = QTreeWidgetItem(group, [label, value, _sources(res.evidences)])
        tip = _tooltip(res)
        for c in range(len(_COLUMNS)):
            item_data_tip(it, tip, c)
        file_id = next((e.file_id for e in res.evidences if e.file_id), None)
        it.setData(0, _ROLE, {"key": res.spec.key, "status": res.status, "file_id": file_id,
                              "shown": res.value, "label": res.spec.label, "kind": res.spec.kind,
                              "options": list(res.spec.options)})

    def _capability(self, result, expanded: dict) -> None:
        cap = result.capability
        if cap is None:
            return
        from bll.inbox.capability import STATUS_ZH

        group = self._group(f"工厂能不能做：{cap.summary}")
        for g in cap.groups:
            it = QTreeWidgetItem(group, [g.config, f"{STATUS_ZH.get(g.status, g.status)}（{g.lines} 行）",
                                         "；".join(g.reasons)])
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
        if d["status"] in ("received",) and d.get("file_id"):
            self.open_file_requested.emit(int(d["file_id"]))
            return
        if d["status"] in _ASKABLE:
            self.answer(d["key"])

    def answer(self, key: str) -> str:
        """给这一项补答（弹小窗）。返回做了什么：fill / confirm / clear / 空串。"""
        item = self.row_for(key)
        d = item.data(0, _ROLE) if item is not None else None
        if not isinstance(d, dict):
            return ""
        dlg = InboxAnswerDialog(self, label=d["label"], kind=d["kind"], options=d["options"],
                                inferred=d["shown"] if d["status"] == "inferred" else "",
                                can_clear=d["status"] in ("manual", "confirmed"))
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
        return action

    def _on_menu(self, pos) -> None:
        item = self._tree.itemAt(pos)
        menu = self.build_menu(item)
        if menu is not None:
            try:
                menu.exec(self._tree.viewport().mapToGlobal(pos))
            finally:
                menu.deleteLater()                        # 不释放的话每右键一次就挂一个 QMenu 在页签下面

    def build_menu(self, item: QTreeWidgetItem | None) -> QMenu | None:
        """这一行的右键菜单（离屏用例与 Win7 那一关直接拿它）。"""
        d = item.data(0, _ROLE) if item is not None else None
        if not isinstance(d, dict):
            return None
        menu = QMenu(self)
        key = d["key"]
        if d["status"] in _ASKABLE:
            menu.addAction("填写…", lambda: self.answer(key))
        if d["status"] == "inferred":
            menu.addAction("确认", lambda: self.confirm_requested.emit(key, d["shown"]))
        if d["status"] in ("manual", "confirmed"):
            menu.addAction("撤回", lambda: self.clear_requested.emit(key))
        if d.get("file_id"):
            menu.addAction("打开出处文件", lambda: self.open_file_requested.emit(int(d["file_id"])))
        return menu if menu.actions() else None
