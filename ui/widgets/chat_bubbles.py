"""对话页消息流组件（Claude 式文档流，非气泡）。

设计口径（2026-08-27 按 Claude 界面范式重做）：
- **不用左右分置的气泡**。气泡是即时通讯的语言，一屏塞不下几句话，长回答尤其难读。
  改成文档流：内容区居中限宽，用户消息是带左边线的浅色块，助手消息**无背景**、
  文字直接落在页面上——读长文时视线不被框线切碎。
- **发言者用小标签而非头像**（UI 纯文字铁律，禁图标）：「你」/「助手」。
- **工具调用默认折叠成一行**，只显示做了什么；要看参数与结果再点「展开」。
  Claude 的做法是把过程透明化但不喧宾夺主——正文才是主角。
- **流式输出时末尾带光标**（用「▌」字符，非图形），停笔即消失。
- 折叠指示器一律用「展开」「收起」文字，不用三角符号（禁图形小图标）。

样式在 ui/styles/pages/chat.qss；本文件只搭结构与交互。
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.flow_label import FlowLabel

# 内容区宽度上限：单行 60-75 个汉字最易读，超过就要来回扫视。
# 限宽在**列容器**上做，不在各消息组件上做——组件一律撑满列宽，
# 否则自动换行的 QLabel 算不出正确高度，消息会叠在一起（2026-08-27 截图实测到）。
CONTENT_MAX_WIDTH = 760


def _fill_width(widget: QWidget) -> None:
    """让组件横向撑满、纵向按内容取高（自动换行的高度才算得准）。"""
    policy = widget.sizePolicy()
    policy.setHorizontalPolicy(QSizePolicy.Policy.Preferred)
    policy.setVerticalPolicy(QSizePolicy.Policy.Minimum)
    policy.setHeightForWidth(True)
    widget.setSizePolicy(policy)

_TOOL_ARG_LIMIT = 600
_TOOL_RESULT_LIMIT = 800
_STREAM_CURSOR = "▌"
#: 收笔之后助手正文的互动方式：能选、能点网址（`setOpenExternalLinks` 要这一位才生效，2026-10-12 联网查）
_FINISHED_FLAGS = (Qt.TextInteractionFlag.TextSelectableByMouse
                   | Qt.TextInteractionFlag.LinksAccessibleByMouse)

_ROLE_LABEL = {"user": "你", "assistant": "助手"}


def body_label(text: str = "") -> FlowLabel:
    """正文标签：按实际列宽算高（见 ui/widgets/flow_label.py 的根因说明）。

    消息正文/工具结果/确认卡参数一律走这里——用普通 QLabel 会让消息流虚高、
    滚到底只剩最后一两行（2026-08-27 实测 12 条回答虚高 1296px）。
    """
    return FlowLabel(text)


class MessageBlock(QFrame):
    """一条消息。role: user / assistant。append_text 供流式增量。

    用户块有背景与左边线，助手块无背景（文档流观感）。
    """

    def __init__(self, role: str, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.role = role
        self.setObjectName("userBlock" if role == "user" else "assistantBlock")
        _fill_width(self)
        self._streaming = False
        self._text = text

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 12) if role == "user" else \
            layout.setContentsMargins(2, 4, 2, 4)
        layout.setSpacing(4)

        self._role_label = QLabel(_ROLE_LABEL.get(role, role))
        self._role_label.setProperty("class", "roleLabel")
        self._role_label.setProperty("role", role)
        layout.addWidget(self._role_label)

        self._body = body_label("")
        self._body.setProperty("class", "messageBody")
        layout.addWidget(self._body)
        if role == "assistant":
            # 收笔之后的助手正文（含重开会话摆回来的记录）走 `_render` 的那条链接路，
            # 一开始就带着 LinksAccessibleByMouse（`set_streaming` 只在状态变了才改旗）
            self._body.setTextInteractionFlags(_FINISHED_FLAGS)
        self._render()

    # ---- 文本 ----

    def text(self) -> str:
        return self._text

    def set_text(self, text: str) -> None:
        self._text = text
        self._render()

    def append_text(self, piece: str) -> None:
        self._text += piece
        self._render()

    def set_streaming(self, streaming: bool) -> None:
        """流式中末尾显示光标；收笔时去掉。

        **流式期间正文不给选中，收笔恢复**（2026-10-04，卡顿排查 F9-1）：可选中的 QLabel 背后挂着一份
        QTextDocument，每刷一次分片都要把整段字重新排版好几遍——6000 字的回答一次刷新 16 毫秒，
        不可选中时 7 毫秒。字还在往外冒的时候本来也没法好好选；收笔那一下（含点「停止」）恢复可选中，
        复制回答照旧。
        """
        if streaming != self._streaming:
            self._body.setTextInteractionFlags(
                Qt.TextInteractionFlag.NoTextInteraction if streaming
                else (_FINISHED_FLAGS if self.role == "assistant"
                      else Qt.TextInteractionFlag.TextSelectableByMouse))
        self._streaming = streaming
        self._render()

    def _render(self) -> None:
        """正文怎么摆：用户气泡与流式中是纯文字；**收笔之后的助手正文走 `set_text_with_links`**
        （2026-10-12 联网查：回答里的来源网址要点得开）。`_on_done` 与重开会话摆回来的记录都经这里——
        链接只在这一处生成，不在页面上另写一份。"""
        if self.role == "assistant" and not self._streaming:
            self._body.set_text_with_links(self._text)
            return
        self._body.setText(self._text + (_STREAM_CURSOR if self._streaming else ""))


class ToolStrip(QFrame):
    """工具调用条：默认折叠成一行，点「展开」看参数与结果。

    Claude 的做法是让过程可查但不占版面——运营部想知道"这个数是查来的还是编的"，
    展开一看便知（这正是我们踩过编造数据的坑之后最需要的透明度）。
    """

    _NAME_ZH = {
        "excel_read": "读 Excel 表格", "excel_set_cells": "改 Excel 单元格",
        "read_hint_propose": "记一条读图认知",
        "skill_propose": "提议一条规矩",
        "skill_check": "查一条规则的草稿",
        "skill_list": "查看规矩",
        "skill_confirm": "确认规矩",
        "skill_update": "修改规矩",
        "skill_delete": "删除规矩",
        "run_check": "重新核对",
        "open_page": "打开页面",
        "open_tools": "打开工具组",
        "memory_list": "查看用户记忆", "memory_save": "记进用户记忆", "memory_forget": "删掉记忆",
        "show_check_errors": "带你看核对问题",
        "open_order": "定位订单",
        "open_form": "打开表单",
        "focus_dict": "定位词典",
        "db_stats": "统计库存量", "query_task_sheets": "查任务单",
        "get_task_sheet": "取任务单详情", "search_material_lines": "查料单明细",
        "get_contract": "取合同信息", "get_check_report": "取核对结果",
        "search_remarks": "检索话术库", "compose_remark": "排版备注",
        # 常用功能那四个工具 2026-10-08 删了，名字留着：回放老对话时工具条不出英文
        "kb_search": "检索常用功能", "kb_add": "写入常用功能",
        "kb_update": "改常用功能", "kb_confirm": "确认常用功能",
        "kb_page_search": "查公司知识", "kb_page_propose": "提议公司知识",
        "search_reference": "查国标与工艺资料",
        "kb_page_update": "改公司知识", "kb_page_hide": "关掉公司知识", "kb_page_confirm": "确认公司知识",
        "add_remark_template": "话术入库", "confirm_remark_template": "确认话术",
        "update_order_field": "改订单字段", "export_task_sheets_csv": "导出任务单",
        "export_material_list": "导出料单", "read_drawing_text": "读图纸文字",
        "link_drawing_no": "查图号关联",
        "order_files": "列这一单的文件",
        "recent_files": "找最近放进来的文件",
        "read_file": "读文件内容",
        "convert_file": "转格式",
        "check_files": "拿文件互相核对",
        # 2026-09-28：确认卡上不再摆工具说明（铁律 12），标题就是这一格——缺了就只剩英文码
        # （铁律 2 / 6）。`tests/test_chat_ui_offscreen.py` 盯着 TOOLS 里每一个都得有中文名
        "db_status": "查连的是哪个库",
        "app_guide": "查功能用法",
        "web_search": "联网查",
        "create_order": "新建订单",
        "get_order": "查一单",
        # 「填单据号」2026-10-23 随单据号弃用删了，名字留着：重开老对话时工具条照旧摆中文
        "set_doc_no": "填单据号",
        "assign_to_order": "归到某一单",
        "add_chat_note": "记一条沟通记录",
        "order_export_readiness": "出单前查缺项",
        "get_customer_info": "查客户资料",
        # 下面三个若依工具 2026-10-14 删了，名字留着：重开老对话时工具条照旧摆中文
        "get_customer_finance": "查客户回款与欠款",
        "get_receivables": "查全厂应收",
        "update_customer_info": "改客户资料",
        "sync_crm": "同步综合管理系统",
        # 2026-10-14：明言AI 接上应用里其余功能、删除放开
        "skill_get": "看一条规矩全文", "skill_reject": "驳回规矩", "skill_close": "关掉规矩",
        "skill_reopen": "重新打开规矩",
        "kb_page_get": "看公司知识全文", "kb_page_delete": "删除公司知识",
        "search_files": "在全库找文件", "file_delete": "删除文件", "file_set_kind": "改单据类型",
        "file_parse": "解析入库",
        "order_delete": "删除订单", "order_rename": "填改订单号",
        "sessions_list": "列对话", "chat_session_delete": "删除对话",
        "todo_list": "查看待办", "todo_add": "记一条待办", "todo_update": "改待办", "todo_delete": "删除待办",
        "inbox_status": "看收件箱结论",
        "inbox_rule_draft": "读一句收件规矩", "inbox_rule_save": "存一条收件规矩",
        "quote_preview": "试算报价", "quote_save": "存一版报价",
        "price_books": "查看价目表", "price_rows_delete": "删除价目行",
        "normalize_list": "查归一词典", "normalize_add": "加一条归一词", "normalize_delete": "删除归一词",
        "normalize_confirm": "确认归一词",
        "brain_customers": "列手机端客户", "brain_customer": "看手机端客户",
        "brain_meetings": "列会话记录", "brain_meeting": "看一场会话记录",
        "brain_customer_delete": "删除手机端客户", "brain_meeting_delete": "删除会话记录",
        # 2026-10-16：规则学习（`bll/ai/rule_learn_tools.py`）
        "contract_diff": "对照两份合同", "rule_trial": "按草稿试转",
        "rule_sample_list": "查看规则样本", "rule_sample_add": "存一份规则样本", "rule_sample_delete": "删除规则样本",
    }

    def __init__(self, name: str, arguments: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("toolStrip")
        _fill_width(self)
        self._expanded = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 7, 12, 7)
        layout.setSpacing(6)

        head = QHBoxLayout()
        head.setSpacing(8)
        zh = self._NAME_ZH.get(name, name)
        self._title = QLabel(f"{zh}")
        self._title.setProperty("class", "toolTitle")
        head.addWidget(self._title)
        self._status = QLabel("进行中")
        self._status.setProperty("class", "toolStatus")
        head.addWidget(self._status)
        head.addStretch()
        self._toggle = QPushButton("展开")
        self._toggle.setProperty("class", "toolToggle")
        self._toggle.setFlat(True)
        self._toggle.clicked.connect(self._on_toggle)
        head.addWidget(self._toggle)
        layout.addLayout(head)

        self._detail = QWidget()
        dv = QVBoxLayout(self._detail)
        dv.setContentsMargins(0, 2, 0, 0)
        dv.setSpacing(4)
        args = (arguments or "").strip()
        if args and args != "{}":
            cap = QLabel("参数")
            cap.setProperty("class", "toolCaption")
            dv.addWidget(cap)
            body = body_label(_clip(args, _TOOL_ARG_LIMIT))
            body.setProperty("class", "toolBody")
            dv.addWidget(body)
        self._result_caption = QLabel("结果")
        self._result_caption.setProperty("class", "toolCaption")
        self._result_caption.hide()
        dv.addWidget(self._result_caption)
        self._result = body_label("")
        self._result.setProperty("class", "toolBody")
        self._result.hide()
        dv.addWidget(self._result)
        self._detail.hide()
        layout.addWidget(self._detail)

        wire_button_cursors(self)

    def _on_toggle(self) -> None:
        self._expanded = not self._expanded
        self._detail.setVisible(self._expanded)
        self._toggle.setText("收起" if self._expanded else "展开")

    def set_result(self, result: str) -> None:
        text = (result or "").strip()
        self._result.setText(_clip(text, _TOOL_RESULT_LIMIT))
        self._result.show()
        self._result_caption.show()
        self._status.setText("已完成")
        self._status.setProperty("state", "done")
        self._status.style().unpolish(self._status)
        self._status.style().polish(self._status)


class ConfirmCard(QFrame):
    """写操作确认卡（铁律 2 的 UI 落点）：参数原值回显，点确认才执行。

    视觉上刻意区别于其他消息——橙色警示边 + 更重的底色。这是全应用唯一
    "AI 想改你的数据"的时刻，必须一眼看见、不能划过去。
    """

    decided = Signal(bool)

    def __init__(self, name: str, description: str, arguments: str,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("confirmCard")
        _fill_width(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 11, 14, 12)
        layout.setSpacing(7)

        zh = ToolStrip._NAME_ZH.get(name, name)
        # 标题就是那一问（2026-10-15：原先写「需要你确认：X」，「需要你…」的口吻按不留提醒删了）
        title = QLabel(f"确认{zh}？")
        title.setProperty("class", "confirmTitle")
        layout.addWidget(title)

        if description:
            desc = body_label(description)
            desc.setProperty("class", "confirmDesc")
            layout.addWidget(desc)

        cap = QLabel("将写入的内容")
        cap.setProperty("class", "confirmCaption")
        layout.addWidget(cap)
        args = body_label(arguments)
        args.setProperty("class", "confirmArgs")
        layout.addWidget(args)

        row = QHBoxLayout()
        row.setSpacing(8)
        self._ok = QPushButton("确认执行")
        set_btn_role(self._ok, "primary")
        self._cancel = QPushButton("取消")
        set_btn_role(self._cancel, "muted")
        row.addWidget(self._ok)
        row.addWidget(self._cancel)
        row.addStretch()
        layout.addLayout(row)

        self._state = QLabel("")
        self._state.setProperty("class", "confirmState")
        self._state.setWordWrap(True)
        self._state.hide()
        layout.addWidget(self._state)

        self._ok.clicked.connect(lambda: self._decide(True))
        self._cancel.clicked.connect(lambda: self._decide(False))
        wire_button_cursors(self)

    def _decide(self, approved: bool) -> None:
        self._ok.setEnabled(False)
        self._cancel.setEnabled(False)
        self._state.setText("已确认，执行中…" if approved else "已取消，未执行。")
        self._state.show()
        self.decided.emit(approved)

    def mark_done(self, result: str) -> None:
        self._state.setText(_clip((result or "").strip(), _TOOL_RESULT_LIMIT))
        self._state.show()


class NoticeLine(QLabel):
    """流内的轻提示（出错、被取消等）。比消息弱，比无声强。"""

    def __init__(self, text: str, kind: str = "info", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("noticeLine")
        self.setProperty("kind", kind)
        self.setWordWrap(True)
        _fill_width(self)


#: 空对话时摆出来的示例问题（点了就发这一句）
EXAMPLE_QUESTIONS = (
    "任务单 JX260801004.1 是哪个客户的？有几片玻璃？",
    "最近一次信息核对发现了什么问题？",
    "中空玻璃充氩气，AI 规则里是怎么写的",
    "把「客户带料要去掉切割工序」记进知识库",
)


class SuggestChip(QPushButton):
    """一颗示例问题：**跟着栏宽折行**，不在窄栏里被裁掉（2026-09-24 对抗式复核 #25）。

    `QPushButton` 自己不会折行，而它的 `minimumSizeHint` 就是整句一行那么宽——AI 栏拖到最窄
    （320）时整张引导的最小宽度被这一颗撑到 390，比滚动区的可视宽度还宽，横向滚动条又是关着的，
    问题的后半句就看不见了。改版前那张引导用的是折行的 QLabel，没有这个毛病。

    做法：仍是 `QPushButton`（`#suggestChip` 那套样式、光标、点击都不用动），只是
    ① 最小宽度只要几个字，布局可以把它压窄；② 按拿到的宽度把整句**在字与字之间**断成几行
    （按钮认 `\\n`），高度按行数算（heightForWidth）。点了发出去的永远是**原句**，不是断过行的。
    """

    #: 最窄压到几个字宽（再窄一行就放不下一个词了）
    _MIN_CHARS = 6

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._full = text
        policy = QSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def full_text(self) -> str:
        return self._full

    def _extra(self) -> tuple[int, int]:
        """按钮在文字之外多占的宽高（内边距、边框，随样式变），拿当前这段字反推。"""
        base = QPushButton.sizeHint(self)
        text = self.fontMetrics().size(0, self.text())
        return max(0, base.width() - text.width()), max(0, base.height() - text.height())

    def _wrapped(self, width: int) -> str:
        """把原句按 `width` 像素断成几行：逐字往下排，排不下就换行（中文句子没有空格可断）。"""
        fm = self.fontMetrics()
        avail = max(1, width - self._extra()[0])
        lines: list[str] = []
        line = ""
        for ch in self._full:
            if line and fm.horizontalAdvance(line + ch) > avail:
                lines.append(line)
                line = ch
            else:
                line += ch
        if line:
            lines.append(line)
        return "\n".join(lines)

    def sizeHint(self):  # noqa: N802 - Qt 的名字
        """想要的大小 = 整句一行。**按原句算、不按断过行的字算**，否则越断越窄、布局来回抖。"""
        ew, eh = self._extra()
        text = self.fontMetrics().size(0, self._full)
        return QSize(text.width() + ew, text.height() + eh)

    def minimumSizeHint(self):  # noqa: N802
        ew, eh = self._extra()
        fm = self.fontMetrics()
        narrow = min(fm.horizontalAdvance(self._full[:self._MIN_CHARS]) + ew, self.sizeHint().width())
        return QSize(narrow, fm.size(0, "字").height() + eh)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        eh = self._extra()[1]
        return self.fontMetrics().size(0, self._wrapped(width)).height() + eh

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        wrapped = self._wrapped(self.width())
        if wrapped != self.text():
            self.setText(wrapped)


class EmptyHint(QWidget):
    """空对话时的样子（2026-09-24 照抄得到2：一句问候 + 几颗可点的示例问题）。

    得到2 右半边 AI 栏空着时是「Hi, 来和小步聊聊」加两颗浅灰圆角的示例问题，点一颗就问那一句。
    我们一样：问候、四颗示例 chip（点了发出去，`picked`）。
    AI 栏再窄，问候与示例问题都跟着折行，不被裁掉（复核 #25，见 `SuggestChip`）。

    2026-09-28 铁律 12（界面上不写提示）：问候留着；chip 的悬停「点一下就问这一句」与底下那句
    「查库里的数据我一定先调工具……我留在右边」删了。
    """

    #: 点了哪一颗示例问题
    picked = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("emptyHint")
        _fill_width(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 40, 2, 0)
        layout.setSpacing(10)
        title = QLabel("你好，来和明言AI聊聊")
        title.setObjectName("greeting")
        title.setProperty("class", "emptyTitle")
        title.setWordWrap(True)          # 22px 的问候在最窄的 AI 栏里也要放得下
        layout.addWidget(title)
        self.chips: list[QPushButton] = []
        for line in EXAMPLE_QUESTIONS:
            chip = SuggestChip(line)
            chip.setObjectName("suggestChip")
            chip.clicked.connect(lambda _=False, t=line: self.picked.emit(t))
            self.chips.append(chip)
            layout.addWidget(chip, alignment=Qt.AlignmentFlag.AlignLeft)
        wire_button_cursors(self)


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + "…（已截断）"


# 兼容旧名（离屏测试与既有代码按 MessageBubble/ToolCard 引用）
MessageBubble = MessageBlock
ToolCard = ToolStrip
