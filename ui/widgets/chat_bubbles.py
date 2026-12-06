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
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from bll.ai.tool_names import TOOL_NAME_ZH
from bll.widgets.chat_text import EXAMPLE_QUESTIONS, GREETING  # noqa: F401  （空对话；网页版同一份）
from bll.widgets.chat_text import LINES_PAGE as _LINES_PAGE
from bll.widgets.chat_text import LINES_SHOWN as _LINES_SHOWN
from bll.widgets.chat_text import RAW_ARGS_CLOSE as _RAW_ARGS_CLOSE
from bll.widgets.chat_text import RAW_ARGS_OPEN as _RAW_ARGS_OPEN
from bll.widgets.chat_text import ROWS_FOLD as _ROWS_FOLD
from bll.widgets.chat_text import ROWS_UNFOLD as _ROWS_UNFOLD
from bll.widgets.chat_text import TOOL_ARG_LIMIT as _TOOL_ARG_LIMIT
from bll.widgets.chat_text import TOOL_RESULT_LIMIT as _TOOL_RESULT_LIMIT
from bll.widgets.chat_text import brief_for_display as _brief_for_display
from bll.widgets.chat_text import card_title as _card_title
from bll.widgets.chat_text import clip as _clip
from bll.widgets.chat_text import more_said as _more_said
from bll.widgets.chat_text import raw_args_text as _raw_args_text
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.flow_label import FlowLabel
from ui.widgets.tips import data_tip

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


def _plain(label: FlowLabel) -> FlowLabel:
    """数据标签一律按纯文字摆：值里有尖括号也不当富文本画（库里、文件里来的字什么样都有）。"""
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


def _flat_button(text: str) -> QPushButton:
    """卡片与工具条里那几颗平键（「展开原始参数」「另有 N 格」「收起明细」）：只有名字，没有悬停。"""
    btn = QPushButton(text)
    btn.setProperty("class", "briefToggle")
    btn.setFlat(True)
    return btn


class BriefBlock(QWidget):
    """「要做的事」那一句下面的几样：逐项「中文名  值」两列、逐件那几行、「展开原始参数」（2026-12-06）。

    用户：「每次都不用自然语言告诉用户执行的指令和代码是什么意思」。拍板：程序写一句人话 + 逐项「中文名：值」，
    那块 JSON 收进「展开原始参数」。确认卡与工具条共用这一块；**那一句本身由调用方摆**（单项卡在标题下面、
    多项卡在勾选框旁边、工具条在名字下面），这里从逐项行摆起。

    - 逐项行：`QGridLayout` 两列，名字一列、值一列（值自动折行；截短的那一格悬停给全文，数据悬停）；
    - 逐件行（每格 / 每条一句）：前 `LINES_SHOWN` 条拼成一个标签，其余点「另有 N 格」一块一块补（一块一个标签，
      最多 `LINES_PAGE` 条）——几千格的表也不会建出几千个控件；存档里只留了前几条的写「另有 N 格」一行数据；
    - 原始参数：平键「展开原始参数」，标签建好但藏着，点了才露出来（铁律 2：原值一字不差，只是不摆在面上）；
    - `foldable`：多项卡上每一项的逐项行能「收起明细 / 展开明细」。

    `brief` 的形状见 `bll/ai/tool_brief.read`：`{title, said, rows:[{name, value, full?}], lines, unit, more}`。
    `where`："card" / "tool"，只决定原始参数那一块用哪一身样式。
    """

    def __init__(self, brief: dict, arguments: str = "", parent: QWidget | None = None, *,
                 where: str = "card", raw_limit: int = 0, foldable: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName("briefBlock")
        _fill_width(self)
        brief = brief if isinstance(brief, dict) else {}
        self._unit = str(brief.get("unit") or "项")
        rows = [r for r in (brief.get("rows") or []) if isinstance(r, dict)]
        lines = [str(ln) for ln in (brief.get("lines") or [])]
        self._rest = lines[_LINES_SHOWN:]
        try:
            self._more = max(0, int(brief.get("more") or 0))
        except (TypeError, ValueError):
            self._more = 0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        # ---- 逐项行与逐件行（能整个收起来的那一截）
        self._details = QWidget()
        box = QVBoxLayout(self._details)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        self._lines_box = box
        self._row_values: list[FlowLabel] = []
        if rows:
            grid = QGridLayout()
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setHorizontalSpacing(12)
            grid.setVerticalSpacing(3)
            grid.setColumnStretch(1, 1)
            for i, row in enumerate(rows):
                name = QLabel(str(row.get("name") or ""))
                name.setProperty("class", "briefRowName")
                name.setTextFormat(Qt.TextFormat.PlainText)
                name.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
                value = _plain(body_label(str(row.get("value") or "")))
                value.setProperty("class", "briefRowValue")
                if row.get("full"):
                    data_tip(value, str(row.get("full")))
                grid.addWidget(name, i, 0)
                grid.addWidget(value, i, 1)
                self._row_values.append(value)
            box.addLayout(grid)
        self._line_labels: list[FlowLabel] = []
        self._more_btn: QPushButton | None = None
        if lines:
            self._add_lines(lines[:_LINES_SHOWN])
        if self._rest:
            self._more_btn = _flat_button(_more_said(len(self._rest), self._unit))
            self._more_btn.clicked.connect(self._show_more)
            box.addWidget(self._more_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        elif self._more:
            self._add_tail()
        has_details = bool(rows or lines or self._more)
        self._details.setVisible(has_details)
        layout.addWidget(self._details)

        # ---- 那几颗平键：收起明细、展开原始参数
        raw = _raw_args_text(arguments, raw_limit)
        self._fold_btn: QPushButton | None = None
        self._raw_btn: QPushButton | None = None
        self._raw: FlowLabel | None = None
        if (foldable and has_details) or raw:
            keys = QHBoxLayout()
            keys.setContentsMargins(0, 0, 0, 0)
            keys.setSpacing(10)
            if foldable and has_details:
                self._fold_btn = _flat_button(_ROWS_FOLD)
                self._fold_btn.clicked.connect(self._toggle_rows)
                keys.addWidget(self._fold_btn)
            if raw:
                self._raw_btn = _flat_button(_RAW_ARGS_OPEN)
                self._raw_btn.clicked.connect(self._toggle_raw)
                keys.addWidget(self._raw_btn)
            keys.addStretch()
            layout.addLayout(keys)
        if raw:
            self._raw = _plain(body_label(raw))
            self._raw.setProperty("class", "toolBody" if where == "tool" else "confirmArgs")
            self._raw.hide()
            layout.addWidget(self._raw)

    # ---- 逐件行

    def _add_lines(self, lines: list[str]) -> None:
        label = _plain(body_label("\n".join(lines)))
        label.setProperty("class", "briefLines")
        at = self._lines_box.indexOf(self._more_btn) if self._more_btn is not None else -1
        if at >= 0:
            self._lines_box.insertWidget(at, label)
        else:
            self._lines_box.addWidget(label)
        self._line_labels.append(label)

    def _add_tail(self) -> None:
        """存档里只留了前几条：剩几条写成一行数据（那几条已经不在了，点不开）。"""
        tail = _plain(body_label(_more_said(self._more, self._unit)))
        tail.setProperty("class", "briefLines")
        self._lines_box.addWidget(tail)
        self._line_labels.append(tail)

    def _show_more(self) -> None:
        """「另有 N 格」：再补一块（最多 `LINES_PAGE` 条），补完这颗键就收起来。"""
        page, self._rest = self._rest[:_LINES_PAGE], self._rest[_LINES_PAGE:]
        if page:
            self._add_lines(page)
        if self._more_btn is None:
            return
        if self._rest:
            self._more_btn.setText(_more_said(len(self._rest), self._unit))
            return
        self._more_btn.hide()
        if self._more:
            self._add_tail()

    # ---- 收放

    def _toggle_rows(self) -> None:
        shown = self._details.isHidden()
        self._details.setVisible(shown)
        if self._fold_btn is not None:
            self._fold_btn.setText(_ROWS_FOLD if shown else _ROWS_UNFOLD)

    def _toggle_raw(self) -> None:
        if self._raw is None or self._raw_btn is None:
            return
        shown = self._raw.isHidden()
        self._raw.setVisible(shown)
        self._raw_btn.setText(_RAW_ARGS_CLOSE if shown else _RAW_ARGS_OPEN)


class ToolStrip(QFrame):
    """工具调用条：默认折叠成一行，点「展开」看参数与结果。

    Claude 的做法是让过程可查但不占版面——运营部想知道"这个数是查来的还是编的"，
    展开一看便知（这正是我们踩过编造数据的坑之后最需要的透明度）。

    `wrote=True`（2026-11-05）：没弹确认卡、直接做了的写操作（只新增一条、只产一份文件的那几样）。
    结果那一句不折进「展开」里，就摆在名字下面——干了什么一眼看得见。

    2026-12-06「说人话」：`brief` = 对话服务交来的那一份（`bll/ai/tool_brief`；写操作才有）。有句子就摆在名字下面
    （「进行中」时就看得见，结果句照旧在它下面）；`title` 是这一次动作的名字（空 = 工具中文名）。
    「展开」里的内容**第一次点开才建**（长对话重开要建几百条工具条）：逐项「中文名  值」（没有 brief 的只读工具
    按参数现算，`chat_text.brief_for_display`）、逐件行、「展开原始参数」、结果。那块 JSON 不再直接摆出来。
    """

    #: 中文名只此一份（2026-10-27 挪到 `bll/ai/tool_names.py`，网页版同一份）
    _NAME_ZH = TOOL_NAME_ZH

    def __init__(self, name: str, arguments: str, parent: QWidget | None = None, *,
                 wrote: bool = False, brief: dict | None = None, title: str = "") -> None:
        super().__init__(parent)
        self.setObjectName("toolStrip")
        _fill_width(self)
        self._expanded = False
        self._wrote = bool(wrote)
        self._name = str(name or "")
        self._arguments = str(arguments or "")
        self._brief = brief if isinstance(brief, dict) else None
        self._result_text = ""
        self._built = False
        self._block: BriefBlock | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 7, 12, 7)
        layout.setSpacing(6)

        head = QHBoxLayout()
        head.setSpacing(8)
        zh = str(title or (self._brief or {}).get("title") or "") or self._NAME_ZH.get(name, name)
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

        # 「要做的事」那一句：建的时候就摆（还在跑的时候也看得见）
        self._said = _plain(body_label(str((self._brief or {}).get("said") or "")))
        self._said.setProperty("class", "toolSaid")
        self._said.setVisible(bool(self._said.text().strip()))
        layout.addWidget(self._said)

        self._summary = body_label("")
        self._summary.setProperty("class", "toolSummary")
        self._summary.hide()
        layout.addWidget(self._summary)

        self._detail = QWidget()
        dv = QVBoxLayout(self._detail)
        dv.setContentsMargins(0, 2, 0, 0)
        dv.setSpacing(4)
        self._detail.hide()
        layout.addWidget(self._detail)
        self._result_caption: QLabel | None = None
        self._result: FlowLabel | None = None

        wire_button_cursors(self)

    def _build_detail(self) -> None:
        """「展开」里的那几样，第一次点开才建。"""
        self._built = True
        dv = self._detail.layout()
        shown = _brief_for_display(self._brief, self._name, self._arguments)
        self._block = BriefBlock(shown, self._arguments, where="tool",
                                raw_limit=0 if self._wrote else _TOOL_ARG_LIMIT)
        dv.addWidget(self._block)
        self._result_caption = QLabel("结果")
        self._result_caption.setProperty("class", "toolCaption")
        dv.addWidget(self._result_caption)
        self._result = body_label(self._result_text)
        self._result.setProperty("class", "toolBody")
        dv.addWidget(self._result)
        has_result = bool(self._status.property("state") == "done")
        self._result_caption.setVisible(has_result)
        self._result.setVisible(has_result)
        wire_button_cursors(self._detail)

    def _on_toggle(self) -> None:
        self._expanded = not self._expanded
        if self._expanded and not self._built:
            self._build_detail()
        self._detail.setVisible(self._expanded)
        self._toggle.setText("收起" if self._expanded else "展开")

    def set_result(self, result: str) -> None:
        text = (result or "").strip()
        self._result_text = _clip(text, _TOOL_RESULT_LIMIT)
        self._status.setText("已完成")
        self._status.setProperty("state", "done")
        self._status.style().unpolish(self._status)
        self._status.style().polish(self._status)
        if self._result is not None and self._result_caption is not None:
            self._result.setText(self._result_text)
            self._result.show()
            self._result_caption.show()
        if self._wrote and text:
            self._summary.setText(self._result_text)
            self._summary.show()


class _CardItem:
    """多项确认卡上的一项：勾选框（名字）、说明、参数原值、结果那一行。"""

    def __init__(self, call_id: str, name: str, box, result: QLabel) -> None:
        self.call_id = call_id
        self.name = name
        self.box = box
        self.result = result
        self.done = False


class ConfirmCard(QFrame):
    """写操作确认卡（铁律 2 的 UI 落点）：参数原值回显，点确认才执行。

    视觉上刻意区别于其他消息——橙色警示边 + 更重的底色。这是全应用唯一
    "AI 想改你的数据"的时刻，必须一眼看见、不能划过去。

    2026-11-05 用户「放行过于繁琐，最好让用户尽量少点按钮」：模型一次交来几项要确认的写操作时合成一张卡
    （`items` 多于一项）——每一项一个勾选框（缺省勾上），点一次「确认执行」做勾上的那几项，「取消」一项都不做。

    2026-12-06「说人话」（用户：「每次都不用自然语言告诉用户执行的指令和代码是什么意思」）：带 `brief` 的走新摆法——
    - 一项：标题「确认{这一次动作的名字}？」→ 那一句「要做的事」→ 逐项「中文名  值」→ 逐件行 →「展开原始参数」
      （那块 JSON 收着，点了才露出来；一字不差、不截断）→「确认执行」「取消」；不再有「将写入的内容」小标题；
    - 几项：每一项 = 不带字的勾选框 + 那一句（能折行；勾选框的读屏名是这一项动作的名字）+ 这一项的逐项行
      （能「收起明细 / 展开明细」）+ 各自的「展开原始参数」+ 结果行。
    `brief` 的形状见 `bll/ai/tool_brief.read`（对话页先过 `chat_text.brief_for_display`，没有的按参数现算）。
    **不带 `brief` 的照老摆法**（标题 + 说明 + 「将写入的内容」+ 那几行原样）：表单生成的确认（`activity/form_flow.py`）
    摆的是人填的那几格，不是工具参数。
    """

    decided = Signal(bool)

    def __init__(self, name: str, description: str, arguments: str,
                 parent: QWidget | None = None, *, items: list | None = None,
                 brief: dict | None = None, title: str = "") -> None:
        super().__init__(parent)
        self.setObjectName("confirmCard")
        _fill_width(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 11, 14, 12)
        layout.setSpacing(7)
        self._items: list[_CardItem] = []
        self._blocks: list[BriefBlock] = []
        many = [it for it in (items or []) if isinstance(it, dict)]

        if len(many) <= 1:
            if not isinstance(brief, dict) and many and isinstance(many[0].get("brief"), dict):
                brief = many[0].get("brief")
                title = title or str(many[0].get("title") or "")
            if isinstance(brief, dict):
                self._build_one(layout, name, arguments, brief, title)
            else:
                self._build_plain(layout, name, description, arguments)
        else:
            head = QLabel(f"确认这 {len(many)} 项？")
            head.setProperty("class", "confirmTitle")
            layout.addWidget(head)
            for it in many:
                self._build_item(layout, it)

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

    # ---- 三种摆法

    def _build_plain(self, layout, name: str, description: str, arguments: str) -> None:
        """老摆法（不带 brief）：标题、说明、「将写入的内容」、那几行原样。"""
        zh = ToolStrip._NAME_ZH.get(name, name)
        # 标题就是那一问（2026-10-15：原先写「需要你确认：X」，「需要你…」的口吻按不留提醒删了）
        title = QLabel(_card_title(zh))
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

    def _build_one(self, layout, name: str, arguments: str, brief: dict, title: str) -> None:
        """一项、带 brief：标题 → 那一句 → 逐项行 / 逐件行 / 展开原始参数。"""
        zh = str(title or brief.get("title") or "") or ToolStrip._NAME_ZH.get(name, name)
        head = QLabel(_card_title(zh))
        head.setProperty("class", "confirmTitle")
        head.setWordWrap(True)
        layout.addWidget(head)
        said = str(brief.get("said") or "").strip()
        if said:
            line = _plain(body_label(said))
            line.setProperty("class", "confirmSaid")
            layout.addWidget(line)
        block = BriefBlock(brief, arguments, where="card")
        self._blocks.append(block)
        layout.addWidget(block)

    def _build_item(self, layout, it: dict) -> None:
        """几项合成一张卡时的一项。带 brief：勾选框 + 那一句、逐项行（能收起）、展开原始参数、结果行；不带的照老样子。"""
        item_name = str(it.get("name") or "")
        zh = ToolStrip._NAME_ZH.get(item_name, item_name)
        brief = it.get("brief") if isinstance(it.get("brief"), dict) else None
        if brief is None:
            box = QCheckBox(zh)
            box.setChecked(True)
            box.setProperty("class", "confirmItem")
            box.toggled.connect(self._sync_ok)
            layout.addWidget(box)
            facts = str(it.get("facts") or "")
            if facts:
                desc = body_label(facts)
                desc.setProperty("class", "confirmDesc")
                layout.addWidget(desc)
            args = body_label(str(it.get("arguments") or ""))
            args.setProperty("class", "confirmArgs")
            layout.addWidget(args)
        else:
            title = str(it.get("title") or brief.get("title") or "") or zh
            head = QHBoxLayout()
            head.setContentsMargins(0, 0, 0, 0)
            head.setSpacing(8)
            box = QCheckBox("")
            box.setChecked(True)
            box.setProperty("class", "confirmItem")
            box.setAccessibleName(title)
            box.toggled.connect(self._sync_ok)
            head.addWidget(box, alignment=Qt.AlignmentFlag.AlignTop)
            # 勾选框自己不折行（整句塞进去会把卡片的最小宽度撑爆），那一句放旁边一个能折行的标签
            line = _plain(body_label(str(brief.get("said") or "").strip() or title))
            line.setProperty("class", "confirmSaid")
            head.addWidget(line, 1)
            layout.addLayout(head)
            block = BriefBlock(brief, str(it.get("arguments") or ""), where="card", foldable=True)
            self._blocks.append(block)
            layout.addWidget(block)
        result = QLabel("")
        result.setProperty("class", "confirmState")
        result.setWordWrap(True)
        result.hide()
        layout.addWidget(result)
        self._items.append(_CardItem(str(it.get("call_id") or ""), item_name, box, result))

    def _sync_ok(self) -> None:
        """一项都没勾就没什么可确认的：「确认执行」灰着（不说为什么，铁律 12）。"""
        self._ok.setEnabled(any(it.box.isChecked() for it in self._items))

    def skipped(self) -> list[str]:
        """多项卡上人勾掉的那几项（工具调用编号）；一项的卡恒为空。"""
        return [it.call_id for it in self._items if not it.box.isChecked()]

    def _decide(self, approved: bool) -> None:
        self._ok.setEnabled(False)
        self._cancel.setEnabled(False)
        for it in self._items:
            it.box.setEnabled(False)
        self._state.setText("已确认，执行中…" if approved else "已取消，未执行。")
        self._state.show()
        self.decided.emit(approved)

    def mark_done(self, result: str, name: str = "") -> bool:
        """写回一项的结果；回这张卡上的每一项是不是都有结果了。多项卡按先后找第一项还没结果、名字对得上的那一项
        （执行就是按卡上的先后）；名字一项都对不上就落在第一项还没结果的上面。"""
        text = _clip((result or "").strip(), _TOOL_RESULT_LIMIT)
        if not self._items:
            self._state.setText(text)
            self._state.show()
            return True
        pending = [it for it in self._items if not it.done]
        target = next((it for it in pending if it.name == name), pending[0] if pending else None)
        if target is not None:
            target.done = True
            target.result.setText(text)
            target.result.show()
        if all(it.done for it in self._items):
            self._state.hide()
            return True
        return False


class NoticeLine(QLabel):
    """流内的轻提示（出错、被取消等）。比消息弱，比无声强。"""

    def __init__(self, text: str, kind: str = "info", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("noticeLine")
        self.setProperty("kind", kind)
        self.setWordWrap(True)
        _fill_width(self)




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
        title = QLabel(GREETING)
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
