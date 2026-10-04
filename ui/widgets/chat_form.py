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
from ui.styles.loader import mark_card, refresh_style, set_btn_role, wire_button_cursors
from ui.widgets.flow_label import FlowLabel
from ui.widgets.tips import bare_placeholder

#: 括号里有这些，就是一句用法说明而不是名字的一部分（「（选填；答了的印进…）」）
_CLAUSE_MARKS = "，；。,;"
#: 括号里超过这么多字也当说明——名字里的括号是单位这一类（「（天）」「（万元）」）
_NAME_PAREN_MAX = 6


def group_caption(name: str) -> str:
    """分组标题只写名字（2026-09-28 铁律 12）：去掉末尾那段带说明的括号。

    forms.yaml 里分组名写的是「下单信息（合同上没有的项，选填；答了的印进「加工要求」栏
    与「下单信息表」附件页）」这一类——括号里那半句是用法说明。**在代码里剥**，不靠改模板：
    升级上来的机器留着自己那份 forms.yaml（同字段 `hint:` 不再渲染那条）。

    只剥**末尾**那一段、只剥带句读或偏长的：短括号多半是单位（「（天）」），留着。
    只用在分组标题上——字段名的括号是单位，选项的括号是存进单据的值（`_FORMATS` /
    `wants_detail` 按原文认），两样都不许动。
    """
    text = (name or "").strip()
    if not text or text[-1] not in "）)":
        return text
    depth = 0
    for i in range(len(text) - 1, -1, -1):
        ch = text[i]
        if ch in "）)":
            depth += 1
        elif ch in "（(":
            depth -= 1
            if depth == 0:
                inner = text[i + 1:-1]
                head = text[:i].rstrip()
                if head and (any(m in inner for m in _CLAUSE_MARKS)
                             or len(inner) > _NAME_PAREN_MAX):
                    return head
                return text
    return text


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
        n_parsed = sum(1 for e in entries if e.get("parsed"))
        n_skip = len(entries) - n_parsed
        summary = f"从文件读出来的信息（{len(entries)} 份文件"
        summary += f"，其中 {n_skip} 份没解析）" if n_skip else "）"
        cap = QLabel(summary if entries else "从文件读出来的信息（没有文件）")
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

        state = "已解析" if entry.get("parsed") else "没有解析"
        title = FlowLabel(f"{entry.get('name', '')}　{entry.get('kind', '')}　"
                          f"{entry.get('fmt', '')}　{state}")
        title.setObjectName("readoutFile")
        title.setProperty("parsed", "true" if entry.get("parsed") else "false")
        v.addWidget(title)

        if entry.get("reason"):
            why = FlowLabel(entry["reason"])
            why.setObjectName("readoutReason")
            v.addWidget(why)
        for label, value in entry.get("rows") or []:
            row = FlowLabel(f"{label}：{value}")
            row.setObjectName("readoutRow")
            row.setProperty("blank", "true" if value == "未读出" else "false")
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
        if fld.missing_reason and not fld.prefilled:
            hint = FlowLabel(f"（这一项带不出来：{fld.missing_reason}）")
            hint.setObjectName("formFieldHint")
            hint.setProperty("missing", "true")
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
            bare_placeholder(editor.lineEdit(), "未提供")      # 缺值如实说（铁律 3），是数据
            return editor
        if fld.kind == "multiline":
            editor = QPlainTextEdit()
            editor.setPlainText(fld.value)
            editor.setFixedHeight(T.px(72))
            bare_placeholder(editor, "未提供" if not fld.value else "")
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
        # 只说什么时候存的（数据）；原先接的「点「载入上次」接着填」2026-09-28 铁律 12 删
        self._draft_line.setText(f"上次保存于 {when}")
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
        for fld in self._spec.all_fields():
            fld.value = self.values().get(fld.key, "")
        # 判「缺了哪几项必填」仍只在 `FormSpec.missing_required` 一处；这里只管措辞：
        # 结果一句话说完就停（2026-09-28 铁律 12）——原先 `FormSpec.check_text()` 末尾那句「补齐之后才能生成。」
        # 是下一步，不接。那个函数 2026-10-04 删了，下面这句措辞从此只此一份
        missing = self._spec.missing_required()
        if missing:
            names = "、".join(f.label for f in missing)
            self._problem.setText(f"还有 {len(missing)} 项必填没写：{names}，没生成。")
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
