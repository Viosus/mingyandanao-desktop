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

from PySide6.QtCore import Qt, Signal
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

_ROLE_LABEL = {"user": "你", "assistant": "助手"}


def _selectable(label: QLabel) -> QLabel:
    """正文一律可选中复制——运营部要把结果粘到别处去。

    传进来的若是普通 QLabel 也照旧处理；新代码应直接用 `body_label()`。
    """
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
    _fill_width(label)
    return label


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

        self._body = body_label(text)
        self._body.setProperty("class", "messageBody")
        layout.addWidget(self._body)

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
        """流式中末尾显示光标；收笔时去掉。"""
        self._streaming = streaming
        self._render()

    def _render(self) -> None:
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
        "skill_list": "查看规矩",
        "skill_confirm": "确认规矩",
        "skill_update": "修改规矩",
        "skill_delete": "删除规矩",
        "run_check": "重新核对",
        "open_page": "打开页面",
        "show_check_errors": "带你看核对问题",
        "open_order": "定位订单",
        "open_form": "打开表单",
        "focus_dict": "定位词典",
        "db_stats": "统计库存量", "query_task_sheets": "查任务单",
        "get_task_sheet": "取任务单详情", "search_material_lines": "查料单明细",
        "get_contract": "取合同信息", "get_check_report": "取核对结果",
        "search_remarks": "检索话术库", "compose_remark": "排版备注",
        "kb_search": "检索记录库", "kb_add": "写入记录库",
        "add_remark_template": "话术入库", "confirm_remark_template": "确认话术",
        "update_order_field": "改订单字段", "export_task_sheets_csv": "导出任务单",
        "export_material_list": "导出料单", "read_drawing_text": "读图纸文字",
        "link_drawing_no": "查图号关联",
        "order_files": "列这一单的文件",
        "recent_files": "找最近放进来的文件",
        "read_file": "读文件内容",
        "convert_file": "转格式",
        "check_files": "拿文件互相核对",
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
        title = QLabel(f"需要你确认：{zh}")
        title.setProperty("class", "confirmTitle")
        layout.addWidget(title)

        if description:
            desc = body_label(description)
            desc.setProperty("class", "confirmDesc")
            layout.addWidget(desc)

        cap = QLabel("将写入的内容（原值）")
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


class EmptyHint(QWidget):
    """空会话时的引导：说清能问什么，比一片空白友好。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("emptyHint")
        _fill_width(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 40, 2, 0)
        layout.setSpacing(10)
        title = QLabel("可以这样问我")
        title.setProperty("class", "emptyTitle")
        layout.addWidget(title)
        for line in (
            "任务单 JX260801004.1 是哪个客户的？有几片玻璃？",
            "最近一次信息核对发现了什么问题？",
            "中空工序关于充氩气的话术，挑一条常用的",
            "把「客户带料要去掉切割工序」记进记录库",
        ):
            item = QLabel(line)
            item.setProperty("class", "emptyItem")
            item.setWordWrap(True)
            layout.addWidget(item)
        tail = QLabel("查库里的数据我一定先调工具再回答；要改数据会先弹卡片给你过目。"
                      "点上方阶段条或直接吩咐我，右边会展开对应的工作界面。")
        tail.setProperty("class", "emptyTail")
        tail.setWordWrap(True)
        layout.addWidget(tail)


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + "…（已截断）"


# 兼容旧名（离屏测试与既有代码按 MessageBubble/ToolCard 引用）
MessageBubble = MessageBlock
ToolCard = ToolStrip
