"""会话里的可填写表单卡片（用户反馈第 4 条）。

「合同如果不能自动生成，在会话界面需要直出可填写的文本框，并提示用户要往文本框
里输入哪些东西，当然，这些信息也是需要可以重复写的、保存的」。

设计要点：
- ~~每一格下面写清该填什么、数据从哪儿来~~：**2026-09-28 铁律 12（界面上不写提示）取代**。
  `config/forms.yaml` 里每一格的 `hint:` 与「（已按库里的数据带出来，可以改）」不再渲染
  ——在代码里停，不靠改模板（升级上来的机器留着自己那份 forms.yaml）。
- **填不出来的如实说**：显示「未提供」并说清为什么（如「最新一版报价里有 41 行算不出价」），
  **绝不填占位数字**。这是这一格的状态（铁律 3），不是提示，留着。
- **可重复写、可保存**：随时「保存草稿」，下次开同一张表可「载入上次」。
- **提交仍过闸门**：点「生成」不直接出文件，先弹确认卡片把最终值原样回显，
  确认才产出（铁律 2 不因为这是表单就放宽）。
- 用对话页的青色而不是确认卡的橙色——这是人在填表，不是 AI 发起的写操作。

2026-09-08 用户三条，都落在这张卡上
------------------------------------
1. 「导出订单界面需要有一个可折叠的小扩展，核对从文件中读出的信息」→ 卡片顶部的
   `ReadoutPanel`：这一单每份文件**读出了什么**逐项摆出来，默认收起，点「展开」看。
   没解析的文件也列，并写清为什么没读（扫描件/图纸/认不出的格式）——这正好回答
   用户同一天问的「格式是 pdf，为什么 AI 没有读」。取数在 `bll/readout.py`。
2. 「硬约束只有产品本身的参数，交期之类的无所谓的」→ 合同项标「建议填」而不是
   「必填」，缺了在确认卡上如实列出来但**不拦**生成（`FormSpec.missing_advised`，
   卡上只列字段名：2026-09-28 起不再接 `advice_text` 那半句说明）。
3. 折叠指示器一律用「展开」「收起」文字，不用三角符号（禁图形小图标，同 ToolStrip）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from bll.forms import FormSpec, draft_said, editor_kind, group_caption, missing_line, required_problem  # noqa: F401
from bll.readout import NOT_READ, readout_caption, readout_row, readout_title
from bll.widgets.theme import T
from ui.styles.loader import mark_card, refresh_style, set_btn_role, wire_button_cursors
from ui.widgets.date_field import DateField
from ui.widgets.flow_label import FlowLabel
from ui.widgets.tips import bare_placeholder

#: 分组标题怎么剥说明只此一处：`bll/forms.group_caption`（2026-10-26 网页版第 2 期挪过去，网页版表单页同一份）；
#: 这里转引，`from ui.widgets.chat_form import group_caption` 的老写法照旧能用（用例在用）


class ReadoutPanel(QFrame):
    """「从文件读出来的信息」：可折叠，默认收起（2026-09-08 用户第 2 条）。

    人要核对的是「这一格空着，到底是文件里没写、还是系统没读出来」。所以这里摆的是
    **解析器读到的原值**，一个字符不动；没读出来的字段照样列，写「未读出」。
    条目由 `bll/readout.order_readout` 给出，本类只负责摆。
    """

    def __init__(self, entries: list[dict], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("readoutPanel")
        self._expanded = False

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(10), T.px(8), T.px(10), T.px(8))
        col.setSpacing(T.px(6))

        head = QHBoxLayout()
        head.setSpacing(T.px(8))
        # 那一句只此一处：`bll/readout.readout_caption`（网页版表单页同一份）
        cap = QLabel(readout_caption(entries))
        cap.setObjectName("readoutCaption")
        head.addWidget(cap)
        head.addStretch()
        self._toggle = QPushButton("展开")
        set_btn_role(self._toggle, "ghost")
        self._toggle.clicked.connect(self._on_toggle)
        head.addWidget(self._toggle)
        col.addLayout(head)

        # 2026-09-28 铁律 12：展开键的悬停说明、没有文件时那句「到资源页「导入资料」…」都删了
        # ——标题上已经写着「没有文件」，那是事实；没东西可展开就不摆展开键
        self._body = QWidget()
        body = QVBoxLayout(self._body)
        body.setContentsMargins(0, T.px(4), 0, 0)
        body.setSpacing(T.px(8))
        for e in entries:
            body.addWidget(self._build_entry(e))
        self._body.hide()
        col.addWidget(self._body)
        if not entries:
            self._toggle.hide()

    def _build_entry(self, entry: dict) -> QWidget:
        host = QWidget()
        v = QVBoxLayout(host)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(T.px(2))

        title = FlowLabel(readout_title(entry))
        title.setObjectName("readoutFile")
        title.setProperty("parsed", "true" if entry.get("parsed") else "false")
        v.addWidget(title)

        if entry.get("reason"):
            why = FlowLabel(entry["reason"])
            why.setObjectName("readoutReason")
            v.addWidget(why)
        for label, value in entry.get("rows") or []:
            row = FlowLabel(readout_row(label, value))
            row.setObjectName("readoutRow")
            row.setProperty("blank", "true" if value == NOT_READ else "false")
            v.addWidget(row)
        return host

    def _on_toggle(self) -> None:
        self._expanded = not self._expanded
        self._body.setVisible(self._expanded)
        self._toggle.setText("收起" if self._expanded else "展开")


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

    def __init__(self, spec: FormSpec, parent: QWidget | None = None, *,
                 readout: list[dict] | None = None) -> None:
        """`readout`：这一单每份文件读出了什么（`bll.readout.order_readout` 的结果）。
        给 None 就不显示那个面板——DB 在宿主那边开，本类不碰库（铁律 9）。"""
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

        # 核对面板放在字段前面：先看清文件里读到了什么，再对着填（2026-09-08 用户第 2 条）
        self._readout = ReadoutPanel(readout) if readout is not None else None
        if self._readout is not None:
            col.addWidget(self._readout)

        for group in spec.groups:
            name = group_caption(group.name)
            if name:
                cap = QLabel(name)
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

        # 字段名只写名字（2026-09-28 铁律 12）：原先接在后面的「（必填）」「（建议填）」删了，
        # 必填 / 建议填只剩字的样子（`required` 属性，chat.qss 里加粗）——必填的缺了，
        # 按「生成」时 `_problem` 会逐项说出来（结果，不是提示）
        label = QLabel(fld.label)
        label.setObjectName("formFieldLabel")
        label.setProperty("required", "true" if (fld.required or fld.advise) else "false")
        v.addWidget(label)

        editor = self._make_editor(fld)
        self._editors[fld.key] = editor
        v.addWidget(editor)

        # 格子底下只写**这一项为什么带不出来**（铁律 3：缺值如实说，那是这一格的状态）。
        # 原先还渲染 forms.yaml 里每一格的 `hint:`（「客户公司全称」「从客户资料带出」这类）与
        # 「（已按库里的数据带出来，可以改）」——2026-09-28 铁律 12 删，**在代码里删**：
        # 升级上来的机器留着自己那份 forms.yaml，改模板改不到它们
        missing = missing_line(fld)                  # 那一句只此一处：`bll/forms.missing_line`
        if missing:
            hint = FlowLabel(missing)
            hint.setObjectName("formFieldHint")
            hint.setProperty("missing", "true")
            v.addWidget(hint)
        return host

    def _make_editor(self, fld) -> QWidget:
        # 用哪种编辑器只此一处：`bll/forms.editor_kind`（2026-10-26 网页版第 2 期挪过去，网页版表单页同一份判据）
        kind = editor_kind(fld)
        if kind == "choice":
            # 选项题（下单信息表）：能选也能自己敲；首项空 = 没答（选填项不答就不进文书）
            from PySide6.QtWidgets import QComboBox

            editor = QComboBox()
            editor.setEditable(True)
            editor.addItem("")
            for opt in fld.options:
                editor.addItem(opt)
            editor.setCurrentText(fld.value or "")
            bare_placeholder(editor.lineEdit(), "未提供")      # 缺值如实说（铁律 3），是数据
            return editor
        if kind == "multiline":
            editor = QPlainTextEdit()
            editor.setPlainText(fld.value)
            editor.setFixedHeight(T.px(72))
            bare_placeholder(editor, "未提供" if not fld.value else "")
            return editor
        if kind == "date":
            # 点选月历（2026-10-25 日期一律能点选）：空着就是空着，不会被「今天」顶替（铁律 3）
            editor = DateField(text=fld.value)
        elif kind == "date_text":
            # 写的是日期、却也可能写一句约定的格（合同「交期」：「定金到账后 15 个工作日」）：能手敲，框尾有月历
            editor = DateField(text=fld.value, editable=True)
        else:
            editor = QLineEdit(fld.value)
            editor.setReadOnly(kind == "readonly")
        editor.setAccessibleName(fld.label)
        bare_placeholder(editor, "未提供")
        return editor

    def values(self) -> dict:
        from PySide6.QtWidgets import QComboBox

        out: dict = {}
        for key, editor in self._editors.items():
            if isinstance(editor, QComboBox):
                out[key] = editor.currentText().strip()
            elif isinstance(editor, QPlainTextEdit):
                out[key] = editor.toPlainText().strip()
            else:
                out[key] = editor.text().strip()       # DateField 也是 QLineEdit：空着就是空串
        return out

    def set_values(self, values: dict) -> None:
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
            else:
                editor.setText(text)

    # ---------------------------------------------------------------- 交互

    def offer_draft(self, when: str) -> None:
        """告诉用户有上次存的草稿可以载入。"""
        if not when:
            return
        # 只说什么时候存的（数据）；原先接的「点「载入上次」接着填」2026-09-28 铁律 12 删（`bll/forms.draft_said`）
        self._draft_line.setText(draft_said(when))
        self._draft_line.show()
        self._load_btn.show()

    def _on_submit(self) -> None:
        """提交前自检：缺了就**逐项列出**，不含糊地说「信息不全」。

        2026-09-08 用户拍板「硬约束只有产品本身的参数，交期之类的无所谓的」：
        必填（产品参数那一类）缺了才拦；合同项只是「建议填」——**不再多要一次点击**，
        缺项直接写进紧接着弹出的确认卡（`form_flow._confirm_form`）。人在那张卡上
        本来就要把最终值看一眼（铁律 2），缺什么在那里说一次就够；用户已经说了
        交期这类无所谓，再拦一道是给不要紧的事加摩擦。文书里那几格照样空着，绝不编数。
        """
        # 判「缺了哪几项必填」仍只在 `FormSpec.missing_required` 一处；措辞只此一处 `bll/forms.required_problem`
        # （2026-10-26 网页版第 2 期挪过去，网页版表单页同一句）：结果一句话说完就停（2026-09-28 铁律 12）
        problem = required_problem(self._spec, self.values())
        if problem:
            self._problem.setText(problem)
            self._problem.setProperty("missing", "true")
            refresh_style(self._problem)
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
        refresh_style(self._problem)
        self._problem.show()
        for editor in self._editors.values():
            if isinstance(editor, (QLineEdit, QPlainTextEdit)):
                editor.setReadOnly(True)
            else:
                editor.setEnabled(False)

    def order_id(self):
        return getattr(self._spec, "order_id", None)
