"""会话里的可填写表单卡片（用户反馈第 4 条）。

「合同如果不能自动生成，在会话界面需要直出可填写的文本框，并提示用户要往文本框
里输入哪些东西，当然，这些信息也是需要可以重复写的、保存的」。

设计要点：
- **每一格下面写清该填什么、数据从哪儿来**——这是第 4 条明确要的。文案在
  `config/forms.yaml` 里，改文案不用动代码。
- **预填与手敲分得开**：预填来的值加一行小字说明来源；填不出来的显示「未提供」
  并说清为什么（如「最新一版报价里有 41 行算不出价」），**绝不填占位数字**。
- **可重复写、可保存**：随时「保存草稿」，下次开同一张表可「载入上次」。
- **提交仍过闸门**：点「生成」不直接出文件，先弹确认卡片把最终值原样回显，
  确认才产出（铁律 2 不因为这是表单就放宽）。
- 用对话页的青色而不是确认卡的橙色——这是人在填表，不是 AI 发起的写操作。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDateEdit,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from bll.forms import FormSpec
from bll.widgets.theme import T
from ui.styles.loader import mark_card, set_btn_role, wire_button_cursors
from ui.widgets.flow_label import FlowLabel


class FormCard(QFrame):
    """一张可填写的表单。"""

    #: 用户点了「保存草稿」，带出当前值
    saved = Signal(dict)
    #: 用户点了「生成」，带出当前值（**调用方还要过确认卡片**）
    submitted = Signal(dict)
    #: 用户点了「取消」
    cancelled = Signal()
    #: 用户点了「载入上次」
    load_draft_requested = Signal()

    def __init__(self, spec: FormSpec, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("formCard")
        mark_card(self)
        self._spec = spec
        self._editors: dict[str, QWidget] = {}

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(10))

        title = QLabel(spec.title)
        title.setObjectName("formTitle")
        col.addWidget(title)

        self._draft_line = QLabel("")
        self._draft_line.setObjectName("formDraftLine")
        self._draft_line.setWordWrap(True)
        self._draft_line.hide()
        col.addWidget(self._draft_line)

        for group in spec.groups:
            if group.name:
                cap = QLabel(group.name)
                cap.setObjectName("formGroupName")
                col.addWidget(cap)
            for fld in group.fields:
                col.addWidget(self._build_field(fld))

        self._problem = FlowLabel("")
        self._problem.setObjectName("formProblem")
        self._problem.hide()
        col.addWidget(self._problem)

        row = QHBoxLayout()
        row.setSpacing(T.px(8))
        self._load_btn = QPushButton("载入上次")
        set_btn_role(self._load_btn, "muted")
        self._load_btn.clicked.connect(self.load_draft_requested)
        self._load_btn.hide()
        row.addWidget(self._load_btn)
        row.addStretch()

        save = QPushButton("保存草稿")
        set_btn_role(save, "ghost")
        save.setToolTip("随时存，下次开这张表可以载入接着填")
        save.clicked.connect(lambda: self.saved.emit(self.values()))
        row.addWidget(save)

        self._submit = QPushButton("生成")
        set_btn_role(self._submit, "primary")
        self._submit.clicked.connect(self._on_submit)
        row.addWidget(self._submit)

        cancel = QPushButton("取消")
        set_btn_role(cancel, "muted")
        cancel.clicked.connect(self.cancelled)
        row.addWidget(cancel)
        col.addLayout(row)

        self._buttons = (self._load_btn, save, self._submit, cancel)
        wire_button_cursors(self)

    # ---------------------------------------------------------------- 字段

    def _build_field(self, fld) -> QWidget:
        host = QWidget()
        v = QVBoxLayout(host)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(T.px(3))

        label_text = fld.label + ("（必填）" if fld.required else "")
        label = QLabel(label_text)
        label.setObjectName("formFieldLabel")
        label.setProperty("required", "true" if fld.required else "false")
        v.addWidget(label)

        editor = self._make_editor(fld)
        self._editors[fld.key] = editor
        v.addWidget(editor)

        # 提示：该填什么、从哪儿来（第 4 条明确要求）
        hint_bits = []
        if fld.hint:
            hint_bits.append(fld.hint)
        if fld.prefilled:
            hint_bits.append("（已按库里的数据带出来，可以改）")
        elif fld.missing_reason:
            hint_bits.append(f"（这一项带不出来：{fld.missing_reason}）")
        if hint_bits:
            hint = FlowLabel("　".join(hint_bits))
            hint.setObjectName("formFieldHint")
            hint.setProperty("missing", "true" if fld.missing_reason else "false")
            v.addWidget(hint)
        return host

    def _make_editor(self, fld) -> QWidget:
        if fld.kind == "choice":
            # 选项题（下单信息表）：能选也能自己敲；首项空 = 没答（选填项不答就不进文书）
            from PySide6.QtWidgets import QComboBox

            editor = QComboBox()
            editor.setEditable(True)
            editor.addItem("")
            for opt in fld.options:
                editor.addItem(opt)
            editor.setCurrentText(fld.value or "")
            editor.lineEdit().setPlaceholderText("未提供")
            return editor
        if fld.kind == "multiline":
            editor = QPlainTextEdit()
            editor.setPlainText(fld.value)
            editor.setFixedHeight(T.px(72))
            editor.setPlaceholderText("未提供" if not fld.value else "")
            return editor
        if fld.kind == "date":
            editor = QDateEdit()
            editor.setCalendarPopup(True)
            editor.setDisplayFormat("yyyy-MM-dd")
            from PySide6.QtCore import QDate

            parsed = QDate.fromString(fld.value, "yyyy-MM-dd")
            editor.setDate(parsed if parsed.isValid() else QDate.currentDate())
            editor.setProperty("wasEmpty", "true" if not fld.value else "false")
            return editor
        editor = QLineEdit(fld.value)
        editor.setReadOnly(fld.kind == "readonly")
        editor.setPlaceholderText("未提供")
        return editor

    def values(self) -> dict:
        from PySide6.QtWidgets import QComboBox

        out: dict = {}
        for key, editor in self._editors.items():
            if isinstance(editor, QComboBox):
                out[key] = editor.currentText().strip()
            elif isinstance(editor, QPlainTextEdit):
                out[key] = editor.toPlainText().strip()
            elif isinstance(editor, QDateEdit):
                # 原本就是空的日期不许被「今天」顶替（铁律 3：不编数）
                if editor.property("wasEmpty") == "true" and not editor.hasFocus():
                    out[key] = ""
                else:
                    out[key] = editor.date().toString("yyyy-MM-dd")
            else:
                out[key] = editor.text().strip()
        return out

    def set_values(self, values: dict) -> None:
        from PySide6.QtCore import QDate
        from PySide6.QtWidgets import QComboBox

        for key, value in (values or {}).items():
            editor = self._editors.get(key)
            if editor is None:
                continue
            text = str(value or "")
            if isinstance(editor, QComboBox):
                editor.setCurrentText(text)
            elif isinstance(editor, QPlainTextEdit):
                editor.setPlainText(text)
            elif isinstance(editor, QDateEdit):
                parsed = QDate.fromString(text, "yyyy-MM-dd")
                if parsed.isValid():
                    editor.setDate(parsed)
                    editor.setProperty("wasEmpty", "false")
            else:
                editor.setText(text)

    # ---------------------------------------------------------------- 交互

    def offer_draft(self, when: str) -> None:
        """告诉用户有上次存的草稿可以载入。"""
        if not when:
            return
        self._draft_line.setText(f"上次保存于 {when}，点「载入上次」接着填。")
        self._draft_line.show()
        self._load_btn.show()

    def _on_submit(self) -> None:
        """提交前自检：必填缺了就**逐项列出**，不含糊地说「信息不全」。"""
        for fld in self._spec.all_fields():
            fld.value = self.values().get(fld.key, "")
        problem = self._spec.check_text()
        if problem:
            self._problem.setText(problem)
            self._problem.show()
            return
        self._problem.hide()
        self.submitted.emit(self.values())

    def set_result(self, text: str) -> None:
        """产出之后把结果写回卡片，按钮收起。"""
        for b in self._buttons:
            b.hide()
        self._problem.setText(text)
        self._problem.setProperty("missing", "false")
        self._problem.show()
        for editor in self._editors.values():
            if isinstance(editor, (QLineEdit, QPlainTextEdit)):
                editor.setReadOnly(True)
            else:
                editor.setEnabled(False)

    def order_id(self):
        return getattr(self._spec, "order_id", None)
