"""对话页：Claude 式文档流 + 会话侧栏 + 底部输入区。

版式（2026-08-27 按 Claude 界面范式重做，见 ui/widgets/chat_bubbles.py 头部口径）：
- 消息流内容居中限宽，不拉满屏幕——一行 60-75 汉字最易读；
- 助手消息无背景直接落在页面上，用户消息是带青左线的浅块；
- 工具调用折叠成一行，想查再展开（过程透明但不喧宾夺主）；
- **Enter 发送、Shift+Enter 换行**（跟 Claude 一致；旧版是 Ctrl+Enter）；
- 输入框随内容长高（1-8 行），生成中变「停止」。

对话内核在 bll/ai/chat_service.py（QThread 包装 bll/ai/stream.py），本页只做界面。
llm mock=true 时全流程可离线演示。

工作模式（2026-10-16 用户：「把总结规则做成ai会话的一个既定模式……"模式切换"的按钮，按下以后会有工作模式的列表，
以及创建工作模式」，`bll/ai/work_modes.py`）：输入框那一排的「模式切换」弹出模式列表（普通对话 / 总结规则 / 维护模式 /
人建的），点一个就把**眼前这个对话**换过去（下一句起照它答，记在 chat_sessions.mode）；维护模式先验口令。
列表下面是「创建工作模式…」和改、删人建的那两组。面板头名字右边摆着眼前这个对话的模式（普通对话不摆）。
「开始新对话」接着用眼前的模式（维护模式除外——每一次都要验口令）。原先对话历史那一栏里的「维护模式对话…」
那颗键随之拿掉，维护模式挪进了这个列表。人建模式的列表进对话页时读一次（`_reload_sessions`），弹菜单之前不连库。

助手（2026-12-15 用户：「现在的明言大脑里没法由用户自己创造一个符合自己工作流的agent，虽然确实有模式创建，但是没有ai指引，
对用户来讲有门槛」，见 `bll/ai/work_modes.py` 文件头「助手」）：人建的工作模式界面上叫「助手」。「模式切换」里「创建工作模式…」
那张表单换成「创建助手…」（`start_agent_build`：开一个「创建助手」对话、替人发出头一句，明言AI 一次问一件事带着建），
表单只留在「改助手」里（多一格「什么时候用」）；常用工具栏也有「创建助手」。明言AI 问话时带的可点选项（`ask_choices`）
经 `_on_file_ready` 摆成 `ui/widgets/choice_card.ChoiceCard`，点一颗 = 那几个字当他的下一句发出去（`send_choice`），
他之后发出任何一句那张卡就灰掉。助手自己跑（`bll/agent/autorun`）停在确认卡上的那一轮，打开那个对话时照原样摆出那张卡
（`_show_parked`），点了从挂起处接着跑。

右边那一列（2026-09-26 用户「对话历史的展开放到 ai 会话的右边」）：对话历史与功能栏
**竖着叠在消息流右侧同一列里**（`#chatRightColumn`，最宽取功能栏那份 `PANEL_WIDTH`）——
上半是对话历史（开始新对话 / 列表），下半是功能栏；两样各有各的开关
（面板头的「对话历史」= `toggle_history`、输入框那排的「功能栏」键），列本身没有开关，
哪一样露着它就露着，两样都藏着它就整列不占位（`_sync_right_col`）。
**列的宽度让着消息列**：对话摆在右半边 AI 栏（最窄 320px）或眼睛的小窗（缺省 400px）里时，
一根 240px 的定宽柱子会把消息列压到输入框那一排都摆不下、发送键伸到页面外面去（2026-09-26
复核实见：320px 时列右边超出页面 80px）。所以列宽 = min(PANEL_WIDTH, 页宽 − 消息列的最小宽)；
让到 `_COL_MIN_W` 以下就整列藏起来，**绝不裁掉一截**。原先藏列时还在输入框下面说一句「这一栏太窄」，
2026-09-28 铁律 12（界面上不写提示）起不说了：列藏着就是藏着，栏一拉宽自己回来。
**2026-09-15 / 09-23 那套「最左边缘悬浮触发带 + 浮出的『对话历史』按钮 + 鼠标移开自动收」
随之退役**：那两次拍板被这一次推翻，`ui/widgets/arrow_marks.EdgeArrowTab` 一并删了。

常用工具栏（2026-11-01 用户：「只要把人工做的正确格式的文件和所有的输入给到ai会话窗口，会话就会自行对转换规则进行优化。
这个功能带来的还有ai会话窗口的常用工具栏，平常收起为一个图标，点击可以展开。用户需要可以自行选择修改的规则的分类」）：
输入框那一排加号右边一枚「常用工具」图标键，点开输入框上面露出一条工具（`ui/widgets/chat_tools_bar.py`，先只有
「优化转换规则」一样），点了其中一样就收起。「优化转换规则」弹 `ui/widgets/rule_optimize_dialog.py`（人工做的文件、输入的文件
+ 临时信息、改哪几类规则），点「开始优化」→ `start_rule_optimize`：开一个「总结规则」模式的新对话、记下任务
（`bll/rules/optimize.py`）、文件按角色记进这个对话（本机文件出卡片、放进来就登记；库里的文件直接记编号）、
替人发出那一句，传完文件才发（同 `_held_send`）。之后一路怎么跑、哪几类能改、试转不弹卡，全在 bll 那一层判。

2026-10-15 用户：「不要出现任何关于ai的工作状况的提醒文字」「检查所有页面上的提醒文字，全删」（铁律 12 延伸）。
这一页删掉的：删对话确认框里的「删了找不回来」；拦住换会话 / 发送时的「明言AI 正在回答上一个问题」改成
「上一个问题还在回答」；写操作确认卡的「删掉之后：…」那一族（确认卡 2026-12-06 起只读 `brief`，原先按行首认数据的那份名单删了）；
转格式结果后面的「　要注意的：…」在源头就不拼了（`bll/formats/any_export`），确认卡与做好的文件卡上只剩结果。
对话里的旁白（`chat_service` 的 notice）也删了三句：知识页裁掉了几页、分流口径没读进来、回答里的标准号是凭记忆说的。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from activity.form_flow import FormFlowMixin
from bll import errtext
from bll.ai.chat_service import ChatService, TurnState
from bll.ai.stream import ChatResumeWorker, ChatTurnWorker
from bll.widgets.theme import T
from ui.styles.loader import (
    refresh_style,
    set_btn_role,
    wire_button_cursors,
)
from ui.widgets.chat_bubbles import (
    CONTENT_MAX_WIDTH,
    ConfirmCard,
    EmptyHint,
    MessageBlock,
    NoticeLine,
    ToolStrip,
)
from ui.widgets.busy_spinner import BusySpinner
from ui.widgets.chat_side_panel import PANEL_WIDTH, ChatSidePanel
from ui.widgets.coach_mark import mark_anchor
from ui.widgets.drag_feedback import PageDragFeedback
from ui.widgets.line_icons import IconButton
from ui.widgets.prompt_box import ChatInput, SendButton
from ui.widgets.tips import name_tip

#: 列表上的名字、确认卡只摆数据、打开对话先摆几条、文件名单与「解析入库」那句话：
#: 2026-10-27 挪进 `bll/widgets/chat_text.py`（网页版第 4 期用同一份），这里转引，原来的名字照旧在
from bll.widgets.chat_text import (  # noqa: E402
    brief_for_display as _brief_for_display,
    history_render_turns,
    session_label as _session_label,
)


_INPUT_MIN_H = 44
_INPUT_MAX_H = 168        # 约 8 行，再多就滚动
_MESSAGE_SPACING = 18     # 消息间距：Claude 的呼吸感靠这个

#: 流式分片攒多久刷一次（2026-10-04 卡顿排查 F9-1）。每刷一次都要把整条回答按列宽重新排版，
#: 回答越长一次越贵（实测 6000 字一次 7~16 毫秒，普通电脑再慢两三倍），固定 50 毫秒的话长回答
#: 会把界面线程吃满、打字滚动都发顿。所以短回答仍是 50 毫秒，从 1500 字起间隔随长度往上走，
#: 6000 字到 150 毫秒封顶；上一次刷新本身花得久（慢机器）也跟着放宽。一秒刷六七次，看着仍是连续的。
_FLUSH_MIN_MS = 50
_FLUSH_MAX_MS = 150
_FLUSH_GROW_FROM = 1500
_FLUSH_GROW_TO = 6000

#: 「更早的对话」那颗钉子：补上来的那一批排完版、滚动范围这么久不再变，就算沉降完了，钉子自己放开
#: （2026-10-04 复核 #1）。原先一直挂到人自己滚一下，沉降完之后人再点开上面那条工具条的「展开」，
#: 钉子照样把他看着的那条拉回原位，他刚点的那颗键被推出视口。从最后一次范围变化起算，不是从点键起算：
#: 慢机器上一批要排好几轮，每轮都会重新起算。
_ANCHOR_SETTLE_MS = 400

#: 消息列（面板头 + 消息流 + 输入区）至少要留多宽，右边那一列才许占位。
#: 真正的下限**现算**（`_main_min_width`）：输入区那一行的 `minimumSizeHint()`——两边 28px 留白
#: 加上加号 / 功能栏 / 转圈 / 发送那几颗键，2026-09-26 量出来是 204px；面板头那一条也算进去。
#: 这个数只是现算那份的地板：字号缩放、多一颗键都由现算跟着走，但不许低于它——一行消息
#: 至少得挤得下几个字。**输入框下面那行结果不参与**：写进去的那句话（「打不开数据库：…」）
#: 会把一行的最小宽撑大，拿它算列宽就会跟着那句话忽宽忽窄。
_MAIN_MIN_W = 204
#: 右边那一列窄到这个数以下就不摆了：对话历史的一行标题、功能栏的一颗快捷键都放不下，
#: 硬摆出来只剩半截字。此时列整个藏起来（不许裁掉一截；2026-09-28 起也不写「太窄」那句）。
_COL_MIN_W = 160

#: 「哪个会话」没传：按当下这个会话算（老调用方式，用例直接调 `_after_file_import` 时就是这样）
_NOW_SESSION = object()


@dataclass
class _TrayEntry:
    """输入框上面那一格里的一份文件（2026-12-14，`ui/widgets/chat_attach_tray.py`）：放进来那一刻建，发出那一句话时随话摆进消息列。

    `got` 是登记成了拿到的 [(文件编号, 名字)]（压缩包是里面每一份）；`removed` = 人点了叉；`sent` = 已经随一句话发出去了。
    `flight` 是排进登记那一列时记的会话（在传的份数按它记）；`pending` 是登记成了而当时还没有会话的那一份结果（发出去那一刻再记）。"""
    key: int
    path: str
    name: str
    session: object
    state: str = "queued"           # queued / running / done / failed
    got: list = field(default_factory=list)
    said: str = ""
    removed: bool = False
    sent: bool = False
    library: bool = False
    card: object = None
    bar: object = None
    flight: object = None
    pending: object = None

    def busy(self) -> bool:
        return not self.removed and self.state in ("queued", "running")


def _quitting() -> bool:
    """壳层已经在退出（`brain_tasks.begin_quit`，关窗那一刻打开）。"""
    try:
        from activity import brain_tasks

        return bool(brain_tasks.quitting())
    except Exception:  # noqa: BLE001 - 问不出就按没在退出算
        return False


class ChatActivity(PageDragFeedback, FormFlowMixin, PageActivity):

    #: 兜底路径下表单仍可开在会话里（测试与旧链路用）；正路是工作区的表单页
    _FORM_WHERE = "对话"
    page_key = "chat"
    page_title = "明言AI"
    #: 这一页不铺网格底（2026-10-12 第 10 条）：大段文字的阅读面要干净，别的页照 PageActivity 的缺省画
    backdrop_grid = False
    #: 测试时置 False：「文件」按钮的文件对话框只建不弹（同别的页的口径，模态会把离屏测试卡死）
    _exec_dialogs = True
    #: 面板头上的「收起」被点了（2026-09-24 改版）。壳层接去收右半边的 AI 栏；
    #: 桌面浮窗里接去收浮窗。对话页自己不知道自己摆在哪儿，所以只发信号。
    collapse_requested = Signal()
    #: 借在眼睛浮窗里时面板头的「在工作台打开」（只在 dock 模式露出来）
    open_full_requested = Signal()
    #: 明言AI 改了手写待办（2026-10-14）：壳层接去让 TodoFeed 重读 todos.json
    todos_changed = Signal()
    #: 明言AI 改了价目表（`bll/ai/price_tools.PRICE_WRITE_TOOLS` 里的一样做成了，2026-12-06）：
    #: 壳层接去让报价页左边那张表重读、眼前那份报价按新价重算
    prices_changed = Signal()
    #: 明言AI 补了审单详情（`bll/ai/assist_tools.ASSIST_WRITE_TOOLS` 里的一样做成了，2026-12-09 订单助手）：
    #: 壳层让资源页把打开着的那一单重算一遍、订单助手卡跟着换
    order_changed = Signal()
    #: 换了一个对话 / 这个对话换了模式（2026-12-12 订单助手「一次问一题」）：订单助手卡跟着换——这个对话是不是那一单的
    #: 订单助手对话，是就摆题，不是就只摆一颗「订单助手」（`activity/order_assist_controller.py`）
    flow_changed = Signal()

    def _build(self) -> None:
        self._service: ChatService | None = None
        self._session_id: int | None = None
        self._worker: ChatTurnWorker | ChatResumeWorker | None = None
        self._current_block: MessageBlock | None = None
        #: 挂起中的这一轮上下文。**由挂起事件本身带来**（worker.state），
        #: 不再等 worker 的 finished——那个信号来得比事件晚，等它就会漏掉回灌。
        self._suspended: TurnState | None = None
        #: 已经排好队、等当前 worker 收尾后再起的回灌请求 (state, approved, result)。
        self._resume_request: tuple[TurnState, bool, str | None, tuple] | None = None
        self._last_confirm_card: ConfirmCard | None = None
        self._session_titled = False
        #: 眼前这个对话的工作模式键（chat_sessions.mode，`bll/ai/work_modes.py`）
        self._mode = "normal"
        #: 「模式切换」里摆的模式（随程序发的 + 这个人看得见的人建模式），进对话页 / 重列会话时读一次
        self._modes: list = []
        #: 人建的那几个读不出来时那一句（弹「模式切换」时写在提示条上）
        self._modes_why = ""
        #: 眼前这个对话里还点得了的选项卡（`_show_choices`；他发出下一句就灰掉）
        self._choice_cards: list = []
        self._empty_hint: EmptyHint | None = None
        self._live_tools: dict[str, ToolStrip] = {}
        #: 这个对话里还没摆出来的那段较早的记录（按先后，`_show_session` 只摆最后几条，见
        #: `history_render_turns`）。点「更早的对话」从它的尾巴上一批一批往上摆。
        self._older_turns: list[dict] = []
        #: 「更早的对话」点下去那一刻人正看着的那条消息，与它离视口顶边多远 (控件, 偏移)。
        #: 布局沉降期间每次滚动范围变了都按它把视口拉回原处；人自己一滚就放开（见 `_hold_anchor`）。
        self._anchor: tuple[QWidget, int] | None = None
        self._anchoring = False
        #: 范围 `_ANCHOR_SETTLE_MS` 毫秒不再变就放开钉子（每次范围变化都重新起算）
        self._anchor_release = QTimer(self)
        self._anchor_release.setSingleShot(True)
        self._anchor_release.setInterval(_ANCHOR_SETTLE_MS)
        self._anchor_release.timeout.connect(self._release_anchor)
        # 流式分片缓冲（见 _on_chunk：FlowLabel 每次 setText 要重排，攒一攒再写）
        self._chunk_buffer: list[str] = []
        #: 上一次刷分片花了多少毫秒（`_flush_interval` 据它在慢机器上放宽间隔）
        self._last_flush_ms = 0.0
        self._flush_timer = QTimer(self)
        self._flush_timer.setSingleShot(True)
        self._flush_timer.timeout.connect(self._flush_chunks)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self._sidebar = self._build_sidebar()
        root.addWidget(self._build_main(), stretch=1)
        # 右边那一列：对话历史在上、功能栏在下（2026-09-26 用户「对话历史的展开放到 ai 会话的右边」）
        root.addWidget(self._build_right_column())
        wire_button_cursors(self)
        self._input.installEventFilter(self)
        # 按岗位开门关门（2026-11-02，`bll/auth/features`）：加号 / 拖文件、「模式切换」、「常用工具」
        self._apply_features()
        self._compact = False
        #: 放进来的文件一份接一份登记上云（2026-12-13 放进来就读）：[`_TrayEntry`]，眼下有没有一份在跑。
        #: 不一份一条线程同时起：一次拖几十份就是几十条线程、几十个库连接
        self._register_queue: list = []
        #: 输入框上面那一格待发的文件（2026-12-14）：{会话: [`_TrayEntry`]}；发出那一句时随话摆进消息列（`sent`），
        #: 在传的、发过的照样留在列里（发消息时等它们传完、卡片跟着改结果），跑完又发过的下一次发消息时清掉
        self._tray_items: dict = {}
        self._tray_seq = 0
        #: 「收入文件夹」正在列文件夹 / 正在放（同一批不放两回）
        self._tray_packing = False
        self._register_busy = False
        #: 每个会话里用户放进对话、已经拿到 file_id 的文件 {session_id: [{file_id, name, seq}, …]}，
        #: 先放的在前。每一轮发给对话服务，工具不传编号时默认只用**最近那一批**（2026-09-23 用户
        #: 「时常读错文件，引用错误的历史文件……前后脚放进对话框……默认只读这几个」；2026-10-14
        #: 「不错误读取会话历史中的文件，而是正确读取用户最近发的文件」）。`seq` = 放的时候这个会话已经发过几句话，
        #: seq 最大的那几份就是最近那一批。名单存一份在本机（`bll/ai/session_files.py`），重开程序、重开老对话还在。
        self._session_files: dict = {}
        #: 每个会话发过几句话 {session_id: n}（给 seq 用，同上一起落盘）
        self._session_sends: dict = {}
        #: 每个会话里正在导入、还没拿到编号的文件份数 {session_id: n}
        self._imports_in_flight: dict = {}
        #: 等文件放好再发的那句话 {session_id: 文字}（发的时候还有文件在传，2026-10-14）
        self._held_send: dict = {}
        #: 上一次替人填进输入框的那一句（`prefill_input`）：框里还是它、人一个字没改时，再「问 AI」就换成新的那一句
        self._prefilled = ""
        #: 「优化转换规则」里本机文件的角色 {(会话, 路径): human / input}（2026-11-01）：登记成了记进文件名单那一行
        self._file_roles: dict = {}
        #: 订单助手对话（2026-12-12）：会话 → (哪一单, 任务里记着的状态)；不是订单助手对话的记 (None, {})。
        #: 第一次问时读库（`ChatService.flow_state`），之后跳过 / 复制过追问照内存这一份改、顺手存回去
        self._flow_meta: dict = {}
        #: 会话里开着的表单卡片 {form_key: 卡片}
        self._form_cards: dict = {}
        #: 这一页的对话是按谁列的（`chat_owner.scope_key()`，2026-12-08 对话按人分）；None = 还没列过
        self._owner_key: str | None = None
        #: 换了人时上一个人的那一轮还在答：等它停下再清（`_on_worker_finished`）
        self._owner_switch_pending = False
        #: 本轮调过的工具名（右侧功能栏显示）
        self._turn_tools: list = []
        self.setAcceptDrops(True)        # 文件可以直接拖进对话
        # 会话历史默认收起（v0.4.1 用户拍板：不要默认开启）。开关是面板头上的「对话历史」
        # （toggle_history），列表开在右边那一列的上半（2026-09-26）。
        # 置 pinned——resize 的自动逻辑从此不碰它，开关全听人的。
        self._sidebar.hide()
        self._sidebar_pinned = True
        self._sync_right_col()

    # ---------------- 右边那一列：对话历史 + 功能栏 ----------------

    def _build_sidebar(self) -> QWidget:
        """对话历史那半（开始新对话 / 列表）。宽度不自己定——2026-09-26 起它是
        右边那一列的上半，跟着列走（原先 `setFixedWidth(212)`，比功能栏窄一截，叠在同一列里
        就会露出一条底色）。"""
        panel = QFrame()
        panel.setObjectName("sessionPanel")
        v = QVBoxLayout(panel)
        v.setContentsMargins(10, 14, 10, 12)
        v.setSpacing(8)

        new_btn = QPushButton("开始新对话")
        set_btn_role(new_btn, "outline")
        new_btn.clicked.connect(self._new_session)
        v.addWidget(new_btn)

        # 原先这里还有一颗「维护模式对话…」（用户反馈第 13 条：只有高权限对话可以更改 skill），
        # 2026-10-16 起维护模式挪进输入框那一排「模式切换」的列表里（`show_mode_menu`）

        cap = QLabel("对话历史")
        cap.setProperty("class", "panelCaption")
        v.addWidget(cap)

        self._session_list = QListWidget()
        self._session_list.itemClicked.connect(self._on_session_clicked)
        # 右键菜单：重命名 / 删除（用户反馈第 2 条——之前会话建了就删不掉）
        self._session_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._session_list.customContextMenuRequested.connect(self._session_menu)
        # 「右键对话可重命名或删除」原先是列表底下常驻的一行字，2026-09-25 挪进 tooltip，
        # 2026-09-28 铁律 12（界面上不写提示）连 tooltip 一起删
        v.addWidget(self._session_list, stretch=1)
        return panel

    # ---------------- 会话的重命名与删除（反馈第 2 条） ----------------

    def _session_menu(self, pos) -> None:
        item = self._session_list.itemAt(pos)
        if item is None or self._service is None:
            return
        sid = item.data(Qt.ItemDataRole.UserRole)
        menu = QMenu(self)
        menu.addAction("重命名…", lambda: self._rename_session(sid, item))
        act_del = menu.addAction("删除这个对话", lambda: self._delete_session(sid, item))
        if self._worker is not None and sid == self._session_id:
            # 正在生成的会话不许删：worker 还会往它里面写轮次（灰着不说为什么，铁律 12）
            act_del.setEnabled(False)
        try:
            menu.exec(self._session_list.viewport().mapToGlobal(pos))
        finally:
            # 每点一次右键就新建一个菜单，用完不删就一直挂在窗口底下（2026-10-04 卡顿排查 F9-11）。
            # PySide2 上 exec 期间 Qt 可能已经把它删了，所以接住 RuntimeError（同 table_menu）
            try:
                menu.deleteLater()
            except RuntimeError:
                pass

    def _rename_session(self, session_id: int, item: QListWidgetItem) -> None:
        assert self._service is not None
        # 预填**原始标题**不是显示名——显示名可能带「维护 · 」前缀，
        # 用户直接点确定的话前缀就被落进库里，下次显示变成「维护 · 维护 · …」
        original = str(item.data(Qt.ItemDataRole.UserRole + 2) or item.text())
        mode = str(item.data(Qt.ItemDataRole.UserRole + 1) or "normal")
        title, ok = QInputDialog.getText(self, "重命名对话", "新的名字",
                                         text=original)
        if not ok:
            return
        title = title.strip()
        if not title:
            return
        try:
            self._service.rename_session(session_id, title)
        except OSError as exc:
            # 没登录时服务层 _connect() 抛 DbUnavailable；原先从 QMenu 的槽里逸出，改名无反应（2026-09-15）
            self._hint.setText(f"打不开数据库，没改成：{errtext.said(exc)}")
            return
        item.setText(_session_label(title[:20], mode, self._mode_names()))
        item.setData(Qt.ItemDataRole.UserRole + 2, title[:20])
        if session_id == self._session_id:
            self._session_titled = True

    def _delete_confirm(self, label: str, n: int):
        """删对话前那扇确认小窗。单独拆出来是给 `tools/win7_dialog_sweep.py` 真 exec 一遍用的
        ——`_delete_session` 弹的就是它建的这一扇，同一份字、同一种键。

        2026-09-26 从 QMessageBox 换成 `ConfirmDialog`（QDialog）：前者在 PySide2 + offscreen 上
        必段错误，Win7 弹窗关一次都没真 exec 过它；危险动作缺省焦点在「取消」，手滑回车不删。

        2026-09-28 铁律 12：正文只留问题 + 对象名 + 删了找不回来那半句（条数是数据，留着）。
        2026-10-15 用户「检查所有页面上的提醒文字，全删」：「删了找不回来」也删，只剩问题 + 对象名。
        """
        from ui.widgets.confirm_dialog import ConfirmDialog

        return ConfirmDialog(
            self, "确认删除",
            f"删除对话「{label}」和里面的 {n} 条记录？",
            confirm_text="删除", cancel_text="取消", danger=True)

    def _delete_session(self, session_id: int, item: QListWidgetItem) -> None:
        """删会话。**必须先确认**（用户反馈第 2 条明确要求），删完不可恢复。"""
        assert self._service is not None
        try:
            n = self._service.count_turns(session_id)
        except OSError as exc:
            # 没登录时这里先抛，连确认框都弹不出来——「点了没反应」（2026-09-15）
            self._hint.setText(f"打不开数据库，删不了：{errtext.said(exc)}")
            return
        # 直接比 1（= Accepted）：枚举转 int 在 PySide2 / PySide6 上口径不一，数字两边都认
        if int(self._delete_confirm(item.text(), n).exec()) != 1:
            return

        try:
            said = self._service.delete_session(session_id)
        except OSError as exc:
            self._hint.setText(f"打不开数据库，删不了：{errtext.said(exc)}")
            return
        self._session_files.pop(session_id, None)
        self._session_sends.pop(session_id, None)
        if session_id == self._session_id:
            # 删的是当前会话：把这一轮的残留状态一并收干净，
            # 否则挂起上下文会指向一个已经不存在的会话。
            self._session_id = None
            self._suspended = None
            self._resume_request = None
            self._last_confirm_card = None
            self._current_block = None
            self._clear_messages()
        self._reload_sessions()
        self._hint.setText(said)

    #: `_sync_compact` 的门槛：页宽低于它记 `_compact = True`，并且**只在对话历史没被人定死时**
    #: 才顺手把历史收起来——而 `_build` 一上来就置 `_sidebar_pinned = True`（v0.4.1「任何栏都
    #: 不自动开、不自动收」），所以这一下实际不会触发；留着是因为几处调用方（测试）按它模拟宽窄。
    #: 「消息列别被压扁」这件事由 `_sync_right_col` 管：右边那一列先让宽，让到 `_COL_MIN_W`
    #: 以下就整列藏起来（2026-09-26）。数字沿用 2026-08-28 那次截图定的 560。
    _COMPACT_W = 560

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._sync_compact(self.width())
        # 右边那一列按新宽度重排：够宽就 PANEL_WIDTH，不够先让给消息列，再让不出就整列藏起来
        self._sync_right_col()

    def _sync_compact(self, width: int) -> None:
        panel = getattr(self, "_side_panel", None)
        if panel is not None:
            panel.sync_visibility(width)
            if hasattr(self, "_panel_btn"):
                self._sync_panel_btn()
        compact = width < self._COMPACT_W
        if compact == getattr(self, "_compact", None):
            return
        self._compact = compact
        # **用户手动收放过就不再自动改**（用户反馈第 3 条）：原先每次 resize
        # 都按宽度重设一遍可见性，用户点开的会话列表会在下一次拖窗口时被弹回去。
        if not getattr(self, "_sidebar_pinned", False):
            self._sidebar.setVisible(not compact)
            self._sync_right_col()

    def _build_right_column(self) -> QWidget:
        """消息流右边那一列：上半对话历史、下半功能栏。

        2026-09-26 用户「对话历史的展开放到 ai 会话的右边」。两样各自有开关（面板头的
        「对话历史」、输入框那排的「功能栏」），列本身没有开关——哪一样露着它就露着，
        两样都藏着它就整列不占位（`_sync_right_col`）。宽度**最宽**取功能栏那份 `PANEL_WIDTH`：
        功能栏原本就是这个宽，历史列表原先自己定死 212px，现在跟着列走；页面窄了列先让宽
        （`_sync_right_col`），功能栏自己那句 `setFixedWidth(PANEL_WIDTH)` 也跟着列改——
        不改的话列让了宽、功能栏还是 240px，照样从列里伸出去被裁掉。
        """
        self._side_panel = ChatSidePanel()
        self._side_panel.navigate.connect(self.navigate)

        col = QWidget()
        col.setObjectName("chatRightColumn")
        # QSS 里给它的底色与左边那条分栏线要靠这一句才画得出来（plain QWidget 缺省不画样式表背景）
        col.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        col.setFixedWidth(T.px(PANEL_WIDTH))
        v = QVBoxLayout(col)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(self._sidebar, stretch=1)
        v.addWidget(self._side_panel, stretch=1)
        self._right_col = col
        return col

    def back_fab_lift(self) -> int:
        """明言AI 占满工作区时，返回圆钮摆在这一页右下角：让开输入框那一块（发送键在它右下角）。"""
        composer = getattr(self, "_composer", None)
        if composer is None or composer.isHidden():
            return 0
        from PySide6.QtCore import QPoint

        return max(0, self.height() - composer.mapTo(self, QPoint(0, 0)).y())

    def _main_min_width(self) -> int:
        """消息列至少要留多宽（像素）：输入区那一行与面板头的最小宽现算，与 `_MAIN_MIN_W` 取大。

        输入区那一行 = 两边留白（`_bottom_row` 的 contentsMargins）+ 输入框那块（`_composer`）。
        故意不拿整块 `bottom` 的 `minimumSizeHint()`——它把输入框下面那行结果也算进去
        （见 `_MAIN_MIN_W` 的注释）。
        """
        want = T.px(_MAIN_MIN_W)
        row = getattr(self, "_bottom_row", None)
        composer = getattr(self, "_composer", None)
        if row is not None and composer is not None:
            m = row.contentsMargins()
            want = max(want, composer.minimumSizeHint().width() + m.left() + m.right())
        header = getattr(self, "_header", None)
        if header is not None:
            want = max(want, header.minimumSizeHint().width())
        return want

    def _sync_right_col(self) -> None:
        """右边那一列只在对话历史、功能栏至少一样露着时才占位，而且**宽度让着消息列**。

        两样都藏着还留着一根 240px 的空柱子，消息列就白白被压窄。判 `isHidden()` 不判
        `isVisible()`：页面没 show 时后者恒 False，列就永远开不了（同 `_sync_panel_btn` 那条）。
        每一处改这两样显隐的地方（`_toggle_sidebar` / `_toggle_side_panel` / `set_host_mode` /
        `_sync_compact`）与 `resizeEvent` 都要调一次——漏一处就是「点了功能栏、列没出来」
        或「拖窄了栏、列伸到页面外面去」。

        宽度：列宽 = min(PANEL_WIDTH, 页宽 − 消息列的最小宽)。够宽就是 240px；右半边 AI 栏、
        眼睛的小窗那种几百像素的地方先让宽；让到 `_COL_MIN_W` 以下（AI 栏拉到最窄 320px 时
        只剩 116px）就整列藏起来。宽回去了列自己回来。原先藏列时还在输入框下面写一句「这一栏
        太窄」，2026-09-28 铁律 12（界面上不写提示）起不写了——那一行只写动作的结果。
        列里两样东西的显隐（`_sidebar` / `_side_panel` 的 `isHidden()`）一律不动：藏的是列，
        人的选择留着，栏一拉宽就照他选的露出来。
        """
        col = getattr(self, "_right_col", None)
        if col is None:
            return
        wanted = not self._sidebar.isHidden() or not self._side_panel.isHidden()
        width = min(T.px(PANEL_WIDTH), max(0, self.width() - self._main_min_width()))
        fits = width >= T.px(_COL_MIN_W)
        if wanted and fits:
            col.setFixedWidth(width)
            self._side_panel.setFixedWidth(width)
        col.setVisible(wanted and fits)

    def _toggle_sidebar(self) -> None:
        """收起/展开对话历史。点过之后就由人说了算，resize 不再覆盖。"""
        self._sidebar_pinned = True
        self._sidebar.setVisible(self._sidebar.isHidden())
        self._sync_right_col()

    def _toggle_side_panel(self) -> None:
        """收起/展开右侧功能栏。同样一经手动切换就不再被宽度自动覆盖。"""
        panel = getattr(self, "_side_panel", None)
        if panel is None:
            return
        panel.set_pinned(panel.isHidden())
        self._sync_right_col()
        self._sync_panel_btn()

    def _sync_panel_btn(self) -> None:
        """「功能栏」那枚图标键：功能栏露着就勾上，藏着就不勾。悬停与读屏名恒为「功能栏」
        （2026-09-28 铁律 12：图标键的悬停就是它的名字，不跟着状态换一句说明）。

        判 `isHidden()` 不判 `isVisible()`——对话页没 show 时后者恒 False，键会一直不勾。
        """
        panel = getattr(self, "_side_panel", None)
        if panel is not None:
            self._panel_btn.setChecked(not panel.isHidden())

    # ---------------- 主区 ----------------

    def _build_main(self) -> QWidget:
        main = QWidget()
        v = QVBoxLayout(main)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        # 面板头（2026-09-24 照抄得到2 右半边 AI 栏顶上那一条）：收起、眼睛 + 明言AI、
        # 新建对话、对话历史。只有一份，对话页摆到哪儿它跟到哪儿（见 set_host_mode）。
        from ui.widgets.ai_panel_header import AiPanelHeader

        self._header = AiPanelHeader()
        self._header.collapse_requested.connect(self.collapse_requested)
        self._header.open_full_requested.connect(self.open_full_requested)
        self._header.new_session_requested.connect(self.new_session)
        self._header.history_requested.connect(self.toggle_history)
        v.addWidget(self._header)

        # 原先这里有一行常驻小字「还没有链接客户资料文件夹」（用户反馈第 10 条），
        # 2026-09-15 随「链接本机文件夹」整套功能一起删（用户「所有链接本地盘的接口全都弃用」）

        # 消息流：外层滚动，内层居中限宽
        #
        # 布局口径（2026-08-27 修滚动 bug 时定，别改回去）：
        # canvas 用 QVBoxLayout —— 上面是居中的消息列，**末尾 stretch 放在这一层**。
        # 早先把 stretch 放在消息列内部，它会把「canvas 虚高」全吸成最后一条消息
        # 下方的空白，滚到底就只剩一两行可见（详见 ui/widgets/flow_label.py 头部）。
        self._scroll = QScrollArea()
        self._scroll.setObjectName("messageScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        canvas = QWidget()
        canvas_col = QVBoxLayout(canvas)
        canvas_col.setContentsMargins(28, 22, 28, 28)
        canvas_col.setSpacing(0)

        center_row = QHBoxLayout()
        center_row.setContentsMargins(0, 0, 0, 0)
        center_row.addStretch()
        column = QWidget()
        column.setMaximumWidth(CONTENT_MAX_WIDTH)
        column_v = QVBoxLayout(column)
        column_v.setContentsMargins(0, 0, 0, 0)
        column_v.setSpacing(_MESSAGE_SPACING)
        # 「更早的对话」（2026-10-04 用户拍板 D12）：长对话打开时只摆最后几条，这颗键摆在消息列最上面，
        # 一次往上补一批。**放在 `_messages` 外面**：`_clear_messages` 清的是 `_messages` 里的全部控件，
        # 键在里面就会跟着被删掉；藏着的时候不占位（QVBoxLayout 跳过藏着的项，间距也不算）。
        # 键上只有名字（铁律 12），不写还剩几条。
        self._earlier_btn = QPushButton("更早的对话")
        self._earlier_btn.setObjectName("chatEarlierBtn")
        set_btn_role(self._earlier_btn, "ghost")
        self._earlier_btn.clicked.connect(self._show_earlier)
        self._earlier_btn.hide()
        column_v.addWidget(self._earlier_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        self._messages = QVBoxLayout()
        self._messages.setContentsMargins(0, 0, 0, 0)
        self._messages.setSpacing(_MESSAGE_SPACING)
        column_v.addLayout(self._messages)
        center_row.addWidget(column, stretch=1)
        center_row.addStretch()
        canvas_col.addLayout(center_row)
        canvas_col.addStretch()          # ← 虚高由这里吸收，不挤压消息列

        self._scroll.setWidget(canvas)
        # 消息列与订单助手卡之间一根上下可拖的分隔条（2026-12-12 用户第 7 条「订单助手卡太小，有时滚不动」，
        # `ui/widgets/assist_split.py`）：消息列在上、卡在下（卡由下面建好后 `set_card` 交进去），输入框在分隔条外面
        from ui.widgets.assist_split import AssistSplit

        self._assist_split = AssistSplit(self._scroll, max_width=CONTENT_MAX_WIDTH)
        v.addWidget(self._assist_split, stretch=1)

        # 粘底：内容长高时自动跟到底；用户手动上翻则松手，不再强行拽回
        self._stick_bottom = True
        vbar = self._scroll.verticalScrollBar()
        vbar.rangeChanged.connect(self._on_scroll_range_changed)
        vbar.valueChanged.connect(self._on_scroll_value_changed)

        # 输入区：同样居中限宽，与消息流对齐
        bottom = QWidget()
        bottom_row = QHBoxLayout(bottom)
        bottom_row.setContentsMargins(28, 0, 28, 16)
        # 留着给 `_main_min_width` 读两边留白：消息列的最小宽由这一行算出来
        self._bottom_row = bottom_row
        bottom_row.addStretch()
        holder = QWidget()
        holder.setMaximumWidth(CONTENT_MAX_WIDTH)
        hv = QVBoxLayout(holder)
        hv.setContentsMargins(0, 0, 0, 0)
        hv.setSpacing(5)

        self._composer = QFrame()
        self._composer.setObjectName("composer")
        self._composer.setProperty("focused", "false")
        cv = QVBoxLayout(self._composer)
        cv.setContentsMargins(4, 4, 6, 6)
        cv.setSpacing(2)

        # 输入框自己也收文件（2026-09-26）：拖到框上 / 粘贴进来的本机文件走 offer_files 出卡片，
        # 不再被 QPlainTextEdit 插成一行路径文字（ChatInput 文件头说的那个洞）
        # 占位原先是「问订单、跑核对、查话术、记录事项…」，2026-09-28 铁律 12 删（占位里不举例）
        self._input = ChatInput()
        self._input.setObjectName("chatInput")
        mark_anchor(self._input, "input")           # 新手引导的锚（config/prompt_tour.md `page:chat`）
        self._input.setFixedHeight(_INPUT_MIN_H)
        self._input.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._input.textChanged.connect(self._autosize_input)
        self._input.files_dropped.connect(self._on_input_files)
        # 资源页复制的库里的文件粘进输入框（2026-10-13）：同拖到这一页上
        self._input.library_dropped.connect(self._on_input_library)
        # 这个岗位放不了文件（2026-11-02 `chat.files`）而粘进来了：说一句原因
        self._input.files_refused.connect(self._say_files_refused)
        # 常用工具栏（2026-11-01）：缺省收起，输入框那一排「常用工具」键开合；点了其中一样就收起
        from ui.widgets.chat_tools_bar import ChatToolsBar

        self._tools_bar = ChatToolsBar()
        self._tools_bar.picked.connect(self.use_tool)
        optimize_key = self._tools_bar.button("rule_optimize")
        if optimize_key is not None:
            mark_anchor(optimize_key, "rule_optimize")
        self._sync_rule_entries()           # 看不到 AI 规则的人不摆「优化转换规则」（2026-11-01）
        cv.addWidget(self._tools_bar)
        # 待发的文件（2026-12-14，`ui/widgets/chat_attach_tray.py`）：放进来的先挂在输入框上面，叉能拿掉、一起收入文件夹，
        # 发出下一句话时随话摆进消息列；一份都没有时整格藏着
        from ui.widgets.chat_attach_tray import AttachTray

        self._tray = AttachTray()
        self._tray.removed.connect(self._on_tray_remove)
        self._tray.folder_requested.connect(self.show_tray_folder_menu)
        self._tray.notice.connect(lambda said: self._hint.setText(said))
        cv.addWidget(self._tray)
        cv.addWidget(self._input)

        action_row = QHBoxLayout()
        action_row.setContentsMargins(6, 0, 0, 0)
        action_row.setSpacing(8)
        # 加号（2026-09-26 起是图标键，读屏名仍是「文件」）：从电脑上当场选一份或几份（2026-09-15 改）。
        # 原先是「打开已链接的客户文件夹去挑」——系统去翻本机 / 共享盘目录树，链条的头就是本地盘，
        # 用户拍板全部弃用；当场选的文件后续照旧走 offer_files → 卡片 → import_file（登记 + 上云），
        # 尾巴一个不少。悬停与读屏名都只是「文件」（2026-09-28 铁律 12）。
        self._file_btn = IconButton("plus", label="文件")
        mark_anchor(self._file_btn, "file")         # 新手引导的锚
        self._file_btn.clicked.connect(self._pick_from_disk)
        action_row.addWidget(self._file_btn)

        # 常用工具（2026-11-01）：收起时就是这一枚图标，点开输入框上面露出那一条（`_tools_bar`）；露着就勾上
        self._tools_btn = IconButton("toolbox", label="常用工具")
        self._tools_btn.setCheckable(True)
        mark_anchor(self._tools_btn, "tools")
        self._tools_btn.clicked.connect(self._toggle_tools)
        action_row.addWidget(self._tools_btn)

        # 对话历史的收起/展开按钮**不在这一排**（2026-09-15 用户「把会话输入框里的展开按钮删掉」）：
        # 它在面板头上（`AiPanelHeader` 的「对话历史」→ toggle_history），列表开在右边那一列。

        # 右侧功能栏的收起/展开（用户反馈第 3、6 条）。2026-09-26 起是一枚可勾选的图标键：
        # 功能栏露着就勾上（`_sync_panel_btn`）；悬停与读屏名恒为「功能栏」
        self._panel_btn = IconButton("panel-right", label="功能栏")
        self._panel_btn.setCheckable(True)
        self._panel_btn.clicked.connect(self._toggle_side_panel)
        action_row.addWidget(self._panel_btn)

        # 「模式切换」（2026-10-16 用户点名要这个名字的键）：弹出工作模式列表与「创建工作模式…」。
        # 不用 QPushButton.setMenu——那样 Qt 在键上画一个下拉箭头，键也会变宽；菜单由 `show_mode_menu` 自己弹。
        # **回答的时候藏起来**（`_set_busy`）：那时本来就换不了模式（`_busy_refusal`），转圈与「正在思考…」接着摆在
        # 它这个位置上——最窄的 AI 栏（320）里这一排只放得下其中一样（量过：两样一起要 386，栏里只给 301）
        self._mode_btn = QPushButton("模式切换")
        self._mode_btn.setObjectName("chatModeBtn")
        set_btn_role(self._mode_btn, "ghost")
        mark_anchor(self._mode_btn, "mode")         # 新手引导的锚（config/prompt_tour.md `page:chat`）
        self._mode_btn.clicked.connect(self.show_mode_menu)
        action_row.addWidget(self._mode_btn)

        #: 「正在思考…」旁边转的那个圈（2026-09-15）。眼睛的 thinking 态离输入框很远，
        #: 人的视线在这一排上，所以这里也要有个动的东西。
        self._busy_spinner = BusySpinner(self, size=T.icon_px(14))
        action_row.addWidget(self._busy_spinner)
        self._busy_hint = QLabel("")
        self._busy_hint.setObjectName("busyHint")
        action_row.addWidget(self._busy_hint)
        action_row.addStretch()
        # 停止 / 发送两颗 2026-09-26 起是图标键：停止是一枚方块，发送就是首页输入框那颗纸飞机
        # （`prompt_box.SendButton`，强调色底，同一份画法），读屏名仍是「停止」「发送」
        self._stop_btn = IconButton("stop", label="停止")
        self._stop_btn.clicked.connect(self._stop)
        self._stop_btn.hide()
        action_row.addWidget(self._stop_btn)
        self._send_btn = SendButton()
        name_tip(self._send_btn, "发送")
        self._send_btn.clicked.connect(self._send)
        action_row.addWidget(self._send_btn)
        cv.addLayout(action_row)
        # 订单助手卡（2026-12-09，`ui/widgets/order_assist_card.py`）：摆在输入框上面，绑资源页打开着的那个文件夹；
        # 摆什么、点了做什么都在壳层的控制器那一侧（`activity/order_assist_controller.py`），这一页只给它一个位置。
        # 2026-12-12 起那个位置是消息列下面、分隔条的下半格（`_assist_split`），不再挤在输入框那一块里
        from ui.widgets.order_assist_card import OrderAssistCard

        self.order_card = OrderAssistCard()
        self._assist_split.set_card(self.order_card)
        hv.addWidget(self._composer)

        # 输入框下面那一行只写动作的结果（打不开库、开不了新对话这类），平时是空的。
        # 「Enter 发送，Shift+Enter 换行」原先常驻在这里，2026-09-25 挪进输入框的 tooltip，
        # 2026-09-28 铁律 12（界面上不写提示）连 tooltip 一起删
        self._hint = QLabel("")
        self._hint.setObjectName("chatHint")
        # 折行：这一行要在 320px 宽的 AI 栏里装下「打不开数据库：…」那类长话，
        # 不折的话后半句被裁掉——原因那半截正好没了（同底栏那条 58 字被截成 38 字的教训）
        self._hint.setWordWrap(True)
        hv.addWidget(self._hint)

        bottom_row.addWidget(holder, stretch=1)
        bottom_row.addStretch()
        v.addWidget(bottom)
        return main

    def _autosize_input(self) -> None:
        """输入框随内容长高，到上限转滚动（Claude 的输入手感）。

        坑：QPlainTextEdit 的 `document().size().height()` 返回的是**视觉行数**
        （QPlainTextDocumentLayout 的约定），不是像素高度——直接当像素用会导致
        输入框永远不长高。必须自己乘行高。
        """
        layout = self._input.document().documentLayout()
        lines = max(1, int(layout.documentSize().height()))
        line_h = self._input.fontMetrics().lineSpacing()
        target = int(min(max(_INPUT_MIN_H, lines * line_h + 18), _INPUT_MAX_H))
        if target != self._input.height():
            self._input.setFixedHeight(target)

    # ---------------- 懒加载 ----------------

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self._service is None:
            self._init_service()

    def _init_service(self) -> None:
        from bll.ai import chat_owner

        # 记下这一页的对话是按谁列的（2026-12-08）：之后换了人（`on_identity_changed`）就清掉重列
        self._owner_key = chat_owner.scope_key()
        try:
            # 工具的中文名交给对话服务：「依据」表的「说明」页照工具条那一份写（bll 不许 import ui，铁律 9）
            self._service = ChatService(tool_names=ToolStrip._NAME_ZH)   # noqa: SLF001
            self._reload_sessions()
        except OSError as exc:
            # 读对话列表那一下连不上库：服务也不留（2026-11-26 查「点了没反应」的键）——原先服务留着、一个对话都没开，
            # 之后进门、交话都只看「服务在不在」，再也不重试，库恢复了「发送」照样一声不吭
            self._service = None
            self._hint.setText(f"打不开数据库：{errtext.said(exc)}")

    def _ensure_session(self) -> str:
        """交一句话之前：有可用的对话回空串；没有就再连一次库、再开一次（第一次进门时库连不上过），还不行回原因
        （同时写在底下那行提示里）。"""
        if self._service is None:
            self._init_service()
        if self._service is None:
            return self._refuse(self._hint.text() or "打不开数据库，没发出去。")
        if self._session_id is None and self._worker is None:
            try:
                self._reload_sessions()
            except OSError as exc:
                return self._refuse(f"打不开数据库，没发出去：{errtext.said(exc)}")
        if self._session_id is None:
            return self._refuse(self._hint.text() or "打不开数据库，没发出去。")
        return ""

    def _reload_sessions(self, select_id: int | None = None) -> None:
        assert self._service is not None
        self._session_list.clear()
        # 会话列表与要打开的那个会话的记录一条连接读完（2026-10-04，F10-13：第一次进对话页原先连 2~3 次库）
        # 正在回答时只刷新列表（见下面那段早退），记录用不上：别在界面线程上白读一整段长会话（2026-10-04 复核）
        busy = self._worker is not None
        entry = self._service.sessions_with_history(select_id, with_history=not busy)
        sessions = entry["sessions"]
        # 「模式切换」里摆的模式同一条连接读回来（2026-10-16）：列表上的「总结规则 · …」前缀要它们的名字
        if entry.get("modes"):
            self._modes = list(entry["modes"])
        self._modes_why = str(entry.get("modes_why") or "")
        names = self._mode_names()
        for s in sessions:
            mode = str(s.get("mode") or "normal")
            item = QListWidgetItem(_session_label(s["title"], mode, names))
            item.setData(Qt.ItemDataRole.UserRole, s["id"])
            item.setData(Qt.ItemDataRole.UserRole + 1, mode)
            # 原始标题单独存一份：重命名预填要用它，不能用带前缀的显示名
            item.setData(Qt.ItemDataRole.UserRole + 2, s["title"])
            self._session_list.addItem(item)
        if self._worker is not None and self._select_session_row(self._session_id):
            # 正在回答时**只刷新列表、不重开会话**（2026-09-24 对抗式复核 #11）：重开会把消息区
            # 清空，正往里写的那条回答跟着没了。走到这里的只剩「右键删掉另一个会话」那一条
            # ——换会话、新建对话在回答期间都已经拦住了。
            return
        if not sessions:
            self._new_session()
            return
        if busy:
            # 正在回答的那个会话不在列表里了（罕见）：照常打开目标会话，这时才读它的记录
            entry = self._service.sessions_with_history(select_id)
        target = entry["target"]
        self._select_session_row(target)
        self._show_session(target, entry["history"], entry["mode"], entry["history_error"])

    def add_autorun_session(self, session_id: int, title: str, mode: str) -> None:
        """助手自己跑出了一个新对话（2026-12-15，`activity/agent_autorun`）：列表最上面添一行，**不重开眼前的对话**
        （人可能正看着别的对话）。这一页还没打开过就不管：打开时现读。"""
        if self._service is None:
            return
        for row in range(self._session_list.count()):
            if self._session_list.item(row).data(Qt.ItemDataRole.UserRole) == session_id:
                return
        item = QListWidgetItem(_session_label(title, mode, self._mode_names()))
        item.setData(Qt.ItemDataRole.UserRole, session_id)
        item.setData(Qt.ItemDataRole.UserRole + 1, mode)
        item.setData(Qt.ItemDataRole.UserRole + 2, title)
        self._session_list.insertItem(0, item)

    def _select_session_row(self, session_id) -> bool:
        """在历史列表里把某个会话选中。返回找没找到这一行。"""
        if session_id is None:
            return False
        for i in range(self._session_list.count()):
            if self._session_list.item(i).data(Qt.ItemDataRole.UserRole) == session_id:
                self._session_list.setCurrentRow(i)
                return True
        return False

    def _busy_refusal(self, outcome: str) -> str:
        """明言AI 正在回答时，换会话、开新对话、从别处交话过来一律拦住。返回原因（空串 = 不忙）。

        2026-09-24 对抗式复核 #11：回答途中点「新建对话」或换一个会话，`_clear_messages` 把正在
        流式写入的那条回答删掉了，而 `_current_block` 还指着它——下一段分片与收尾时
        `set_streaming` 都撞上已经释放的控件抛异常，收尾抛在 `_set_busy(False)` 之前，于是输入框
        一直只读、「停止」一直亮着、提示一直「正在思考…」。原先只有 `submit()` 看 `_worker`。
        措辞与 `submit()` 那句同一个样子：原因在前、这一下没做成的是什么在后（`outcome`），
        同时写在底下那行提示里。2026-09-28 铁律 12：不再接「等它说完或先点停止」那条下一步。
        2026-10-15：原因原先写「明言AI 正在回答上一个问题」，界面上不让 AI 当进度的主语（铁律 12 延伸），
        改成「上一个问题还在回答」——意思不变。
        """
        if self._worker is None:
            if self._session_id in self._held_send:
                return self._refuse(f"上一句还在等放进对话的文件传完，{outcome}。")
            return ""
        return self._refuse(f"上一个问题还在回答，{outcome}。")

    def _new_session(self) -> None:
        if self._service is None:
            return
        # 面板头「新建对话」、侧栏「开始新会话」都走这里：回答途中不许换（复核 #11）
        if self._busy_refusal("没开新对话"):
            return
        # 新对话接着用眼前这个对话的工作模式（2026-10-16）；维护模式除外——每一次都要验口令
        # 订单助手那种（2026-12-12）也不接着用：它是一单一个、进文件夹时开的
        mode = self._mode if self._mode not in ("maintenance", "order_flow") else "normal"
        try:
            sid = self._service.create_session(mode=mode)
        except OSError as exc:
            # 没登录时 _init_service 已把原因写在提示条上，但点「开始新会话」本身也得有回应，
            # 不然人以为按钮坏了（2026-09-15，两轮扫描里被反驳过——理由是「原因在别处可见」——
            # 但按钮无声这件事本身没被反驳）
            self._hint.setText(f"打不开数据库，开不了新对话：{errtext.said(exc)}")
            return
        self._session_titled = False
        self._reload_sessions(select_id=sid)

    # ---------------- 工作模式（2026-10-16，`bll/ai/work_modes.py`，见文件头） ----------------

    def _all_modes(self) -> list:
        """「模式切换」里摆的：进对话页时读到的那一份；一份都没读到（打不开库）时只摆随程序发的三个。"""
        from bll.ai import work_modes

        return list(self._modes) or work_modes.builtins()

    def _mode_names(self) -> dict:
        """模式键 → 名字（列表上「总结规则 · …」那种前缀、面板头那一小段用）。"""
        return {m.key: m.name for m in self._all_modes()}

    def _sync_mode_label(self) -> None:
        """面板头名字右边那一小段跟着眼前这个对话的模式走（普通对话、认不出的模式不摆）。"""
        name = "" if self._mode == "normal" else self._mode_names().get(self._mode, "")
        self._header.set_work_mode(name)

    def _relabel_rows(self) -> None:
        """模式的名字变了（改名、删了）之后，把列表上每一行的前缀重写一遍（只动显示名，原始标题照旧）。"""
        names = self._mode_names()
        for i in range(self._session_list.count()):
            item = self._session_list.item(i)
            title = str(item.data(Qt.ItemDataRole.UserRole + 2) or item.text())
            mode = str(item.data(Qt.ItemDataRole.UserRole + 1) or "normal")
            item.setText(_session_label(title, mode, names))

    def _row_mode(self, session_id) -> str | None:
        """列表上那一行记着的模式；列表上没有这一行回 None（由调用方去库里查）。"""
        for i in range(self._session_list.count()):
            item = self._session_list.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == session_id:
                return str(item.data(Qt.ItemDataRole.UserRole + 1) or "normal")
        return None

    def show_mode_menu(self) -> None:
        """「模式切换」：工作模式的列表（眼前这个对话用的那个勾着），下面「创建助手…」与改、删人建的（2026-12-15 起叫「助手」）。

        **弹之前不连库**：人建的那几个是进对话页 / 重列会话时一起读好的（`sessions_with_history`）。
        菜单项只有名字（铁律 12）；建不了助手的人不摆「创建助手…」。岗位用不了「模式切换」的（2026-11-02）只说一句。"""
        from bll.ai import work_modes

        if not getattr(self, "_modes_allowed", True):
            from bll.auth import features

            self._hint.setText(features.hidden_said("chat.modes") + "。")
            return
        if self._modes_why:
            self._hint.setText(self._modes_why)
        menu = QMenu(self)
        # 「订单助手」那种（2026-12-12）不摆进列表：它由进订单文件夹那一下开，眼前正是它时照摆、勾着
        modes = [m for m in self._all_modes() if getattr(m, "in_menu", True) or m.key == self._mode]
        custom = [m for m in modes if not m.builtin]
        for mode in modes:
            if mode is (custom[0] if custom else None):
                menu.addSeparator()
            act = menu.addAction(mode.name, lambda key=mode.key: self._switch_mode(key))
            act.setCheckable(True)
            act.setChecked(mode.key == self._mode)
        # 「订单助手…」（2026-12-14 用户第 1 条：「没有在ai会话界面直接进入订单助手的途径」）：挑一单，进那一单的文件夹与它的订单助手对话
        if work_modes.order_flow_allowed():
            from bll.order_assist import text as assist_text

            menu.addSeparator()
            menu.addAction(assist_text.PICK_MENU, self.pick_order_for_assist)
        menu.addSeparator()
        # 「创建助手…」（2026-12-15）：原先那张「创建工作模式…」表单换成明言AI 带着建；建不了的人不摆（用不了的不摆，不是灰着）
        if work_modes.agent_build_allowed():
            menu.addAction(f"{work_modes.AGENT_BUILD_TITLE}…", self.start_agent_build)
        me = work_modes.who()
        mine = [m for m in custom if work_modes.can_change(m, me)]
        if mine:
            edit_menu = menu.addMenu("改助手")
            for mode in mine:
                edit_menu.addAction(mode.name, lambda m=mode: self._edit_mode(m))
            delete_menu = menu.addMenu("删除助手")
            for mode in mine:
                delete_menu.addAction(mode.name, lambda m=mode: self._delete_mode(m))
        # 键在页面最底下那一排：菜单摆在键的上面（摆不下 Qt 自己挪）
        pos = self._mode_btn.mapToGlobal(QPoint(0, -menu.sizeHint().height()))
        try:
            menu.exec(pos)
        finally:
            # 用完就删（同对话列表的右键菜单，2026-10-04 卡顿排查 F9-11）；PySide2 上 exec 期间 Qt 可能已经删了它
            try:
                menu.deleteLater()
            except RuntimeError:
                pass

    def _switch_mode(self, key: str) -> None:
        """把眼前这个对话换到 `key` 那个工作模式，下一句起照它答。维护模式先验口令。"""
        if self._service is None:
            self._init_service()
        if self._service is None or self._session_id is None:
            return                     # 打不开库：原因 `_init_service` 已经写在提示条上
        if key == self._mode:
            return
        if self._busy_refusal("没切换模式"):
            return
        if key == "maintenance" and not self._passphrase_ok():
            return
        try:
            mode = self._service.set_session_mode(self._session_id, key)
        except ValueError as exc:
            self._hint.setText(errtext.said(exc))
            return
        except OSError as exc:
            self._hint.setText(f"打不开数据库，没切换模式：{errtext.said(exc)}")
            return
        self._mode = mode
        if mode == "maintenance":
            # 维护模式的对话不用第一句话改名（「维护 · 」前缀已经说明它是什么，同 `_show_session`）
            self._session_titled = True
        for i in range(self._session_list.count()):
            item = self._session_list.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == self._session_id:
                item.setData(Qt.ItemDataRole.UserRole + 1, mode)
        self._relabel_rows()
        self._sync_mode_label()
        self._hint.setText(f"已切换到「{self._mode_names().get(mode, '普通对话')}」。")
        self.flow_changed.emit()

    def _passphrase_ok(self) -> bool:
        """换到维护模式之前验口令（第 13 条的「高权限对话」）。

        口令原文只在这个函数的局部变量里走一遭——不存、不回显、不进日志。"""
        from bll.auth.maintenance import is_configured, verify_passphrase

        if not is_configured():
            # 原先还接了一段「请让管理员跑 tools/maintenance_passphrase.py…」，2026-09-28 铁律 12 删
            self._hint.setText("这台机器还没有配置维护口令，没切换到维护模式。")
            return False
        text, ok = QInputDialog.getText(self, "维护模式", "维护口令", QLineEdit.EchoMode.Password)
        if not ok:
            return False
        passed, why = verify_passphrase(text)
        if not passed:
            self._hint.setText(why or "口令不对。")
            return False
        return True

    def _mode_dialog(self, initial: dict | None = None, on_save=None):
        """「改助手」那一扇窗（2026-12-15 起建的那条路是「创建助手…」，这扇窗只用来改）。拆出来是给
        `tools/win7_dialog_sweep.py` 真 exec 一遍用的。"""
        from bll.ai import tools as tools_mod
        from bll.ai import work_modes
        from ui.widgets.work_mode_dialog import WorkModeDialog

        conf = work_modes.settings()
        groups = [(key, entry[0]) for key, entry in tools_mod.TOOL_GROUPS.items()]
        return WorkModeDialog(self, groups=groups, name_max=conf["name_max"], when_max=conf["when_max"],
                              can_mine=bool(work_modes.who()), can_share=work_modes.can_share(),
                              initial=initial, on_save=on_save)

    def _edit_mode(self, mode) -> None:
        self._open_mode_dialog(mode)

    def _open_mode_dialog(self, mode) -> None:
        """改一个人建的助手（`mode` 空 = 建一个，现在只有 Win7 弹窗关那条路这么开）。存成了重读一遍列表，那一句写在提示条上。"""
        if self._service is None:
            self._init_service()
        if self._service is None or not self._exec_dialogs:
            return
        db_id = None if mode is None else mode.db_id
        initial = None if mode is None else {
            "name": mode.name, "when": getattr(mode, "when", ""), "instructions": mode.instructions,
            "groups": list(mode.groups), "strong": mode.strong, "shared": not mode.owner}

        def on_save(draft: dict) -> tuple[bool, str]:
            try:
                ok, said, _saved = self._service.save_work_mode(db_id=db_id, **draft)
            except OSError as exc:
                return False, f"打不开数据库，没存：{errtext.said(exc)}"
            return ok, said

        dialog = self._mode_dialog(initial, on_save)
        try:
            # 直接比 1（= Accepted）：枚举转 int 在 PySide2 / PySide6 上口径不一，数字两边都认
            if int(dialog.exec()) != 1 or not dialog.saved:
                return
            said = dialog.saved
        finally:
            dialog.deleteLater()
        self._reload_modes()
        self._hint.setText(said)

    def _mode_delete_confirm(self, name: str):
        """删人建的助手前那扇确认小窗（拆出来同 `_delete_confirm`：给 Win7 弹窗关真 exec 用）。
        正文只有问题 + 对象名（铁律 12）。"""
        from ui.widgets.confirm_dialog import ConfirmDialog

        return ConfirmDialog(self, "删除助手", f"删除助手「{name}」？",
                             confirm_text="删除", danger=True)

    def _delete_mode(self, mode) -> None:
        if self._service is None or not self._exec_dialogs:
            return
        if int(self._mode_delete_confirm(mode.name).exec()) != 1:
            return
        try:
            said = self._service.delete_work_mode(mode.key)
        except OSError as exc:
            self._hint.setText(f"打不开数据库，没删：{errtext.said(exc)}")
            return
        self._reload_modes()
        self._hint.setText(said)

    def _reload_modes(self) -> None:
        """建、改、删过人建的模式之后重读一遍列表，列表上的前缀与面板头那一小段跟着换。"""
        try:
            modes, why = self._service.work_modes()
        except OSError as exc:
            self._modes_why = f"自己建的助手读不出来：{errtext.said(exc)}"
            return
        self._modes, self._modes_why = list(modes), why
        self._relabel_rows()
        self._sync_mode_label()

    def _on_session_clicked(self, item: QListWidgetItem) -> None:
        sid = item.data(Qt.ItemDataRole.UserRole)
        if sid == self._session_id:
            return
        if self._busy_refusal("没换对话"):
            # 列表上的高亮已经跟着鼠标挪过去了：挪回正在回答的那一个，别让人以为已经换了
            self._select_session_row(self._session_id)
            return
        self._session_titled = True
        self._open_session(sid, str(item.data(Qt.ItemDataRole.UserRole + 1) or "normal"))

    def _open_session(self, session_id: int, mode: str | None = None) -> None:
        """打开一个会话。`mode` 不给就看列表上那一行记着的；列表上没有这一行才去库里查（2026-10-16 起
        有记录的会话也要知道模式：面板头摆着它）。"""
        assert self._service is not None
        if mode is None:
            mode = self._row_mode(session_id)
        try:
            history = self._service.load_history(session_id)
            if mode is None:
                mode = self._service.session_mode(session_id)
            why = ""
        except OSError as exc:
            history, mode, why = [], "normal", errtext.said(exc)
        self._show_session(session_id, history, mode, why)

    def _show_session(self, session_id: int, history: list, mode: str, why: str) -> None:
        """把一个会话摆进消息区。`why` 非空 = 记录读不出来（中文原因）。"""
        self._session_id = session_id
        self._mode = str(mode or "normal")
        self._sync_mode_label()
        self._clear_messages()
        # 输入框上面那一格照这个会话重摆（2026-12-14：待发的文件按会话记）
        self._render_tray()
        self.flow_changed.emit()
        # 消息区已经清空了，历史读不出来（没登录时 db.connect() 抛 DbUnavailable）必须在流里
        # 说一句，否则人看到的是一片空白、以为这个会话本来就是空的（2026-09-15）
        if why:
            self._add(NoticeLine(f"这个对话的记录读不出来：{why}", "error"))
            return
        # 维护会话恒视为已命名——「维护 · 」前缀已说明身份，
        # 不然空的维护会话被点开再发言，首条消息会把前缀顶掉
        # 订单助手对话（2026-12-12）开的时候就起好了名字（客户 · 项目 · 订单号），第一句话不再改它
        self._session_titled = bool(history) or mode in ("maintenance", "order_flow")
        if not history:
            self._show_empty_hint()
            return
        # 只摆最后几条（D12）；更早的留在 `_older_turns`，「更早的对话」点一次往上补一批。
        # 记录整段照旧一次读回来（不分页读）：读的那一步一条语句，贵的是排版，见 `history_render_turns`
        n = history_render_turns()
        self._older_turns = list(history[:-n]) if len(history) > n else []
        for turn in history[-n:]:
            for widget in self._turn_widgets(turn):
                self._messages.addWidget(widget)
        self._sync_earlier_btn()
        self._show_parked(session_id)
        self._scroll_to_bottom()

    def _show_parked(self, session_id: int) -> None:
        """助手自己跑停在确认卡上的那一轮（2026-12-15，`ChatService.parked`）：照原样摆出那张卡，点了从挂起处接着跑
        （`_on_confirm_decided` 同一条路）。只有人建的助手的对话会有；读不出当没有（不拦打开对话）。"""
        if self._service is None or not str(self._mode).startswith("custom:") or self._worker is not None:
            return
        try:
            state, items = self._service.parked(session_id)
        except OSError as exc:
            import sys

            print(f"[chat] 后台挂起的那一轮没读出来: {exc!r}", file=sys.stderr, flush=True)
            return
        if state is None or not items:
            return
        first = items[0]
        self._on_confirm_required({"name": first.get("name"), "arguments": first.get("arguments"),
                                   "title": first.get("title"), "brief": first.get("brief"), "items": items})
        self._suspended = state

    @staticmethod
    def _turn_widgets(turn: dict) -> list[QWidget]:
        """一条记录摆成的控件：消息块，后面跟着按 tool_calls_json 重建的工具条（先摆的、后补的都走这里）。

        工具记录坏了（不是 JSON、不是一列工具调用）这一条照样摆出来，工具条换成一句说明
        （2026-10-04 复核 #3）。原先在这里抛异常：打开时只摆最后几条碰不到，点「更早的对话」才撞上，
        槽里抛异常就是「点了没反应」，而且这一批连同更早的记录从此再也摆不出来。
        """
        from bll.order_assist import flow as assist_flow
        from bll.widgets.chat_text import tool_trace

        if turn.get("role") == "user" and assist_flow.is_flow_line(turn.get("content")):
            # 订单助手卡上点过的那几下（2026-12-12）：一行一下，不摆成一个气泡
            from ui.widgets.question_card import FlowAnswerLine

            return [FlowAnswerLine(line) for line in assist_flow.split_lines(turn["content"])]
        widgets: list[QWidget] = [MessageBlock(turn["role"], turn["content"])]
        trace = tool_trace(turn)
        if trace is None:                   # 坏在半截也整条不要，免得摆出半份
            return widgets + [NoticeLine("这一条的工具记录读不出来。", "warn")]
        strips: list[QWidget] = []
        for t in trace:
            # 存档里带着「要做的事」那一句的是写操作（2026-12-06）：重开对话照样摆那一句与结果；
            # 老记录与只读工具没有这一格，只摆名字，参数第一次点「展开」时按中文名现摆
            brief = t.get("brief")
            strip = ToolStrip(t["name"], t["arguments"], brief=brief, wrote=bool(brief))
            if t["result"]:
                strip.set_result(t["result"])
            strips.append(strip)
        return widgets + strips

    def _sync_earlier_btn(self) -> None:
        """还有没摆出来的较早记录才露「更早的对话」；全摆出来了键就收起来。"""
        self._earlier_btn.setVisible(bool(self._older_turns))

    def _show_earlier(self) -> None:
        """「更早的对话」：往消息列最上面补一批较早的记录（一次 `history_render_turns` 条）。

        视口钉在人点键那一刻正看着的那条消息上——内容是在上面长出来的，不拉回顶上、也不跳到底。
        """
        older = self._older_turns
        if not older:
            self._sync_earlier_btn()
            return
        n = history_render_turns()
        # 先把这一批摆成控件、再从没摆的那段里摘掉：摆的时候出了错（坏掉的 tool_calls_json），
        # 这一批还留在 `_older_turns` 里，键也还在，不会凭空少一截
        widgets = [w for turn in older[-n:] for w in self._turn_widgets(turn)]
        self._older_turns = older[:-n]
        anchor = self._top_visible_widget()
        vbar = self._scroll.verticalScrollBar()
        offset = self._canvas_y(anchor) - vbar.value() if anchor is not None else 0
        for i, widget in enumerate(widgets):
            self._messages.insertWidget(i, widget)
        self._sync_earlier_btn()
        self._stick_bottom = False
        self._anchor = (anchor, offset) if anchor is not None else None
        self._hold_anchor()
        self._anchor_release.start()
        # 新补的这几条要等下一拍排完版才知道多高：那时滚动范围会变，`_on_scroll_range_changed`
        # 会再拉一次；这一拍也补一次，范围恰好没变（比如没显示出来）时位置照样对
        QTimer.singleShot(0, self._hold_anchor)

    def _canvas_y(self, widget: QWidget) -> int:
        """控件顶边在整块可滚动画布上的纵坐标。"""
        return widget.mapTo(self._scroll.widget(), QPoint(0, 0)).y()

    def _top_visible_widget(self) -> QWidget | None:
        """消息列里视口顶边处的那条（下边沿在视口顶边以下的第一条）；一条都没有返回 None。"""
        top = self._scroll.verticalScrollBar().value()
        first = None
        for i in range(self._messages.count()):
            widget = self._messages.itemAt(i).widget()
            if widget is None or widget.isHidden():
                continue
            if first is None:
                first = widget
            if self._canvas_y(widget) + widget.height() > top:
                return widget
        return first

    def _release_anchor(self) -> None:
        """补上来的那一批沉降完了：放开钉子（不动视口，也不重新粘底——人此刻在上面看着）。"""
        self._anchor = None

    def _hold_anchor(self) -> None:
        """按 `_anchor` 把视口拉回去：那条消息离视口顶边还是点键那一刻的距离。"""
        anchor = self._anchor
        if anchor is None:
            return
        widget, offset = anchor
        try:
            canvas = self._scroll.widget()
            if canvas is None or not canvas.isAncestorOf(widget):
                self._anchor = None          # 那条已经不在消息列里了（换会话、被清掉）
                return
            vbar = self._scroll.verticalScrollBar()
            self._anchoring = True
            try:
                vbar.setValue(self._canvas_y(widget) - offset)
            finally:
                self._anchoring = False
        except RuntimeError:                 # 控件已经析构：这一下不拉了
            self._anchor = None

    # ---------------- 消息流 ----------------

    def _show_empty_hint(self) -> None:
        self._empty_hint = EmptyHint()
        # 示例问题是可点的 chip（得到2 那样）：点了就是替人发这一句——话是现成的、人点的
        picked = getattr(self._empty_hint, "picked", None)
        if picked is not None:
            picked.connect(self.submit)
        self._add(self._empty_hint)

    def _drop_empty_hint(self) -> None:
        if self._empty_hint is not None:
            self._messages.removeWidget(self._empty_hint)
            self._empty_hint.setParent(None)      # 先断父子，否则残影还在
            self._empty_hint.deleteLater()
            self._empty_hint = None

    def _clear_messages(self) -> None:
        """清空消息流。

        坑：只调 deleteLater() 不够——它是**延迟**删除，widget 虽已移出布局但
        父子关系还在，下一帧仍会被画在原位，切换会话时看得到上一会话的残影
        （2026-08-27 截图实测到）。必须先 setParent(None) 断开再排队删除。

        注：消息列里已**没有末尾 stretch**（移到 canvas 层了），所以清到 0 为止。

        **指着被清掉的控件的那几个引用一并放掉**（2026-09-24 对抗式复核 #11）：`_current_block`
        留着的话，下一段分片（`_flush_chunks`）与收尾（`_on_worker_finished`）都会去碰一个已经释放的
        控件抛 RuntimeError；攒着没写的分片与那只 50ms 的计时器是上一个会话的，也不许写进这一个。
        """
        self._empty_hint = None
        # 上一个对话里还没摆出来的那段较早记录与「更早的对话」的钉子都是上一个对话的，一并放掉
        self._older_turns = []
        self._anchor = None
        self._sync_earlier_btn()
        self._live_tools.clear()
        self._current_block = None
        self._last_confirm_card = None
        self._choice_cards = []
        self._flush_timer.stop()
        self._chunk_buffer.clear()
        while self._messages.count() > 0:
            item = self._messages.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def _add(self, widget: QWidget) -> None:
        """文档流：顺排、撑满列宽，不做左右分置。

        **不要加 alignment**：一旦对齐，widget 只按 sizeHint 取宽，
        自动换行的 QLabel 就算不出正确高度，消息会叠在一起（截图实测过）。
        限宽由列容器 setMaximumWidth 负责；末尾 stretch 在 canvas 层不在这里。
        """
        self._messages.addWidget(widget)
        self._scroll_to_bottom()

    # ---- 滚动：粘底而非一次性定时器 ----

    def _on_scroll_value_changed(self, value: int) -> None:
        """用户手动上翻就松开粘底；翻回底部再粘上。

        「更早的对话」钉着视口时（`_anchor`），只有人自己滚这一下才放开那颗钉子；`_hold_anchor`
        自己拉的那一下不算，也不许把粘底重新粘上（全摆得下时值恰好等于最大值）。
        """
        if self._anchoring:
            return
        self._anchor = None
        vbar = self._scroll.verticalScrollBar()
        self._stick_bottom = value >= vbar.maximum() - 4

    def _on_scroll_range_changed(self, *_args) -> None:
        """内容长高时若处于粘底状态就跟到底。

        这条比 `singleShot(0) + setValue(maximum)` 可靠：布局沉降会多次触发
        rangeChanged，每次都跟；而一次性定时器只在那一刻滚一次，收笔后
        maximum 还会再涨约 90px，就留下几行看不到（2026-08-27 实测）。

        刚点过「更早的对话」时按钉子走（`_hold_anchor`）：上面长出来的那一截不许把人看着的那条推走。
        """
        if self._anchor is not None:
            self._hold_anchor()
            self._anchor_release.start()      # 还在沉降：从这一次变化重新起算
            return
        if self._stick_bottom:
            vbar = self._scroll.verticalScrollBar()
            vbar.setValue(vbar.maximum())

    def _scroll_to_bottom(self) -> None:
        """请求滚到底（重新粘上，并立刻跟一次）。

        下一拍再跟一次的那个定时器，开火时页面可能已经没了（关掉的单独窗口、用例收尾）：
        对着析构掉的滚动条 setValue 会抛 RuntimeError，在槽里抛就是「点了没反应」那一类（2026-10-04）。
        """
        self._anchor = None               # 要到底了：「更早的对话」那颗钉子放开
        self._stick_bottom = True
        vbar = self._scroll.verticalScrollBar()
        vbar.setValue(vbar.maximum())

        def _follow() -> None:
            try:
                if self._stick_bottom:
                    vbar.setValue(vbar.maximum())
            except RuntimeError:      # 页面已经析构：这一拍不跟了
                pass

        QTimer.singleShot(0, _follow)

    # ---------------- 输入交互 ----------------

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        # 用 getattr 而不是直接 self._input：**析构期真的会走到这里**——
        # Python 侧的 __dict__ 已经清空，C++ 侧的事件过滤器还挂着，
        # 于是 Qt 把一个 Hide 事件投过来，直接取属性会 AttributeError 刷屏
        # （2026-08-29 在离屏测试的 gc 阶段抓到调用栈确认）。
        if obj is not None and obj is getattr(self, "_input", None):
            if event.type() == QEvent.Type.KeyPress:
                # 事件本身就是 QKeyEvent 时直接用，别拿它去拷贝构造：
                # PySide2（Win7 版）没有 `QKeyEvent(QKeyEvent)` 这个构造，会抛
                # "not enough arguments"，回车发送整个失灵（2026-09-09 打 Win7 包时撞到）。
                # 两个绑定都会把 KeyPress 直接投递成 QKeyEvent，所以这条是常态路径。
                key = event if hasattr(event, "key") else QKeyEvent(event)
                if key.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    mods = key.modifiers()
                    # Shift+Enter 换行；单 Enter 发送（Claude 手感）
                    if mods & Qt.KeyboardModifier.ShiftModifier:
                        return False
                    self._send()
                    return True
            elif event.type() == QEvent.Type.FocusIn:
                self._composer.setProperty("focused", "true")
                refresh_style(self._composer)
            elif event.type() == QEvent.Type.FocusOut:
                self._composer.setProperty("focused", "false")
                refresh_style(self._composer)
        return super().eventFilter(obj, event)

    def apply_params(self, params: dict) -> str:
        """对话页的参数入口。`form` 开表单，`focus=import` 提示怎么放文件。"""
        form = str(params.get("form") or "").strip()
        if form:
            # v0.4.1：表单开在工作区的表单页，不占会话（用户拍板：会话优先级最高）
            handler = getattr(self, "navigate_handler", None)
            if callable(handler):
                return str(handler("form", {"form": form}) or "")
            self.navigate.emit("form", {"form": form})
            return f"已请求在工作区打开「{form}」表单。"
        if str(params.get("focus") or "") == "import":
            return ("把料单、合同直接拖进对话（拖到输入框上也行）就能导入；"
                    "或者点输入框旁边的加号，从电脑上选。")
        return "已打开明言AI对话。"

    def focus_input(self) -> bool:
        """把光标放进输入框。返回是否真的放进去了。

        壳层点眼睛时调这个（用户反馈第 18 条）。以前壳层调的是
        `self._chat.setFocus()`——焦点落在**容器**上，输入框里什么都不会发生，
        看着就像点了个死物。
        """
        if not self.isVisible() or self.width() <= 0:
            return False
        self._input.setFocus()
        return self._input.hasFocus()

    def prefill_input(self, text: str) -> str:
        """把一句话填进输入框并聚焦，**不自动发送**。返回空串 = 填上了；否则是为什么没填（同时写在底下那行提示里）。

        表格右键的「问 AI」和眼睛助手都走这里。故意不替用户按发送——问题是替他
        起的头，发不发、改不改由他决定（人在环）。正在生成时不打断，也不覆盖用户
        自己已经打了一半的字。

        2026-11-26（查「点了没反应」的键）：原先这两种情形只把光标挪过去、一个字不说，于是第一次「问 AI」之后
        再右键别的行「问 AI」毫无反应。现在框里正是上一次替人填的那一句、人一个字没改时换成这一句；
        人自己写过的照旧不动、正在回答照旧不打断，都说一句为什么没填。
        """
        if self._worker is not None:
            self._input.setFocus()
            return self._busy_refusal("这一句没填进去")
        now = self._input.toPlainText()
        if now.strip() and now != self._prefilled:
            self._input.setFocus()
            return self._refuse("对话框里还有你没发的半句，这一句没填进去。")
        self._input.setPlainText(text)
        self._prefilled = text
        self._autosize_input()
        cursor = self._input.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self._input.setTextCursor(cursor)
        self._input.setFocus()
        return ""

    # ---------------- 2026-09-24 改版：面板头与首页会话框用的几个口 ----------------

    def new_session(self) -> str:
        """面板头「新建对话」。返回空串 = 开了（或者本来就开不了、原因已写在提示里）；
        回答途中返回为什么没开（复核 #11，拦在 `_new_session` 里，侧栏那颗键一样拦）。"""
        if self._service is None:
            self._init_service()
        why = self._busy_refusal("没开新对话")
        if why:
            return why
        self._new_session()
        return ""

    def toggle_history(self) -> None:
        """面板头「对话历史」：显示 / 收起以前的对话——开在消息流右边那一列的上半（2026-09-26）。

        **这是唯一的开关**：左边缘那套悬浮触发带与浮出的按钮已退役。
        """
        self._toggle_sidebar()

    def set_host_mode(self, mode: str) -> None:
        """对话页被摆到哪儿了：page（占满工作区）/ panel（右半边 AI 栏）/ dock（桌面浮窗）。

        面板头跟着换键；摆在半边栏或浮窗里时**历史列表一律先收着**（得到2 只在点「对话历史」时
        才露出来）——那两处本来就窄，右边那一列（240px）常开会把消息列压到没法读。
        功能栏不动：它有自己的键，人开着就留着。判 `isHidden()`——页面没 show 时 `isVisible()`
        恒 False，明明开着的历史就收不掉。
        """
        self._header.set_host_mode(mode)
        if mode in ("panel", "dock") and not self._sidebar.isHidden():
            self._sidebar.hide()
            self._sync_right_col()

    def submit(self, text: str, *, new_session: bool = False) -> str:
        """替人把一句话**发出去**（首页会话框用）。返回空串 = 发出去了；否则是为什么没发。

        与 `prefill_input` 分工：那一条是「替人起个头、发不发由人定」（表格右键的「问 AI」、
        阶段底栏），这一条是人自己在首页会话框里按了发送——话是他写的，发送是他按的。
        每条拒绝都同时写在对话页底下那行提示里。
        """
        text = (text or "").strip()
        if not text:
            return self._refuse("没有要发的内容。")
        why = self.refusal_reason()
        if why:
            return why
        if new_session:
            self._new_session()
        if self._session_id is None:
            return self._refuse("还没有可用的对话，发不出去。")
        self._input.setPlainText(text)
        self._send()
        return ""

    def refusal_reason(self) -> str:
        """现在往对话里交一句话会不会被拒：拒就返回原因（同时写在底下那行提示里），能交返回空串。

        `submit()` 与首页会话框另外两条交接（带附件发送、「展开」）**共用这一份判据**
        （2026-09-24 对抗式复核 #3 / #15）。那两条原先直接 `prefill_input`，而它在「正在回答」或
        「输入框里已经有半句」时只把光标放进去就返回——话一个字没填，壳层照样回「交出去了」，
        首页把框清空，话就这么没了，一句都没说。三条路说同一句话，判据只此一处。
        """
        why = self._busy_refusal("没发出去") or self._ensure_session()
        if why:
            return why
        if self._input.toPlainText().strip():
            self._input.setFocus()
            return self._refuse("对话框里还有你没发的半句，这一句没发出去。")
        return ""

    def assist_idle(self) -> bool:
        """订单助手这一下能不能自动把 AI 栏打开（2026-12-09 拍板「不打断」）：没在回答、没在等文件传完、
        框里没有没发的字、没有等人点的确认卡。只看、不写提示、不挪光标（`refusal_reason` 会写那两样）。"""
        if self._worker is not None or self._session_id in self._held_send:
            return False
        if self._input.toPlainText().strip() or self._tray_entries():
            return False                     # 框里有没发的字、输入框上面挂着没发的文件（2026-12-14）：人正写着
        return getattr(self, "_last_confirm_card", None) is None

    def show_hint(self, said: str) -> None:
        """底下那一行写一句结果（2026-12-09 订单助手：卡上点了一下的结果）。只写结果与原因（铁律 12）。"""
        self._hint.setText(str(said or ""))

    # ---------------- 订单助手的「一次问一题」（2026-12-12 用户第 3 条，`bll/order_assist/flow.py`） ----------------
    #
    # 一单一个「订单助手」模式的对话（任务里记着哪一单，`bll/agent/tasks` kind = order_flow）。进订单文件夹时控制器替人开
    # （`enter_order_flow(auto=True)`：对话闲着、眼前这个对话是空的或本来就是订单助手对话才换，不打断人正说着的话）；
    # 人在别的对话里点卡上那颗「订单助手」也走这里（不看眼前那个对话有没有话）。人在卡上点了哪一个，`record_flow_line`
    # 记一行「订单助手：…」进这个对话（不问模型）。题怎么排、点了写什么都在控制器与 `flow.py`，这一页只管对话这一头。

    def flow_order(self) -> int | None:
        """眼前这个对话是哪一单的订单助手对话；不是回 None（读不出也回 None）。"""
        from bll.ai import work_modes

        sid = self._session_id
        if sid is None or self._mode != work_modes.ORDER_FLOW or self._service is None:
            return None
        if sid not in self._flow_meta:
            try:
                self._flow_meta[sid] = self._service.flow_state(sid)
            except OSError:
                return None
        return self._flow_meta[sid][0]

    def flow_state(self) -> dict:
        """眼前这个订单助手对话的状态（跳过了哪几题、复制过追问没有、一项一项填）；不是订单助手对话回 {}。"""
        if self.flow_order() is None:
            return {}
        return dict(self._flow_meta.get(self._session_id, (None, {}))[1])

    def save_flow_state(self, state: dict) -> str:
        """改了状态（跳过一题、拿回来、复制过追问）：内存这一份当场换，存进任务。回空串 = 存上了，否则是没存上的原因（结果）。"""
        oid = self.flow_order()
        sid = self._session_id
        if oid is None or sid is None or self._service is None:
            return ""
        self._flow_meta[sid] = (oid, dict(state or {}))
        try:
            self._service.save_flow_state(sid, dict(state or {}))
        except OSError as exc:
            return self._refuse(f"打不开数据库，这一下没存进对话：{errtext.said(exc)}")
        return ""

    def flow_refusal(self) -> str:
        """卡上点了一题、而这时候不能记（正在回答、确认卡还等着点）：回原因（同时写在底下那行提示里）；能记回空串。

        确认卡等着点时（2026-12-12 复核）：人打的那一句已经存了、回答要等卡点完才存，这时记一行「订单助手：…」就夹在两者中间，
        交给模型的成了两条 user 挨着，那一行还排在一个没看过它的回答前面。"""
        why = self._busy_refusal("这一题没记下")
        if why:
            return why
        if getattr(self, "_last_confirm_card", None) is not None or getattr(self, "_suspended", None) is not None:
            return self._refuse("还有一张确认卡等着，这一题没记下。")
        return ""

    def _session_empty(self) -> bool:
        """眼前这个对话一句话都没有（新开的、空着的）。"""
        if self._session_id is None:
            return True
        if self._empty_hint is not None:
            return True
        try:
            return self._service is not None and self._service.count_turns(self._session_id) == 0
        except OSError:
            return False

    def enter_order_flow(self, order_id, title: str = "", *, auto: bool = False) -> str:
        """换到这一单的订单助手对话（这个人这一单还没有就开一个）。回空串 = 换好了（或者本来就在），否则是为什么没换。

        `auto`（进文件夹那一下替人开的）：对话闲着（`assist_idle`），眼前这个对话是空的、或本来就是订单助手对话才换，
        原因不写在提示条上（人没点任何东西）；眼前那个空对话直接改成这一单的订单助手对话（不多留一个空对话）。
        人点卡上那颗「订单助手」：只在正回答时不换（`_busy_refusal`），原因写在提示条上。"""
        from bll.ai import work_modes
        from bll.order_assist import flow as assist_flow

        try:
            oid = int(order_id)
        except (TypeError, ValueError):
            return "没有这一单。"
        if self._service is None:
            self._init_service()
        if self._service is None:
            reason = self._hint.text() or "打不开数据库，没打开订单助手。"
            return reason if auto else self._refuse(reason)
        if self.flow_order() == oid:
            return ""
        if auto:
            if not self.assist_idle():
                return "对话正忙着。"
            if self._mode != work_modes.ORDER_FLOW and not self._session_empty():
                return "眼前这个对话里已经有话。"
        else:
            why = self._busy_refusal("没打开订单助手")
            if why:
                return why
        name = str(title or "").strip() or assist_flow.task_title(oid)
        try:
            sid, state = self._service.order_flow_session(oid)
            if sid is None:
                state = {"order_id": oid}
                if (auto and self._session_id is not None and self._mode == work_modes.NORMAL
                        and self._session_empty()):
                    sid = self._session_id
                    self._service.set_session_mode(sid, work_modes.ORDER_FLOW)
                else:
                    sid = self._service.create_session(mode=work_modes.ORDER_FLOW)
                self._service.rename_session(sid, name)
                self._service.start_task(sid, work_modes.ORDER_FLOW, title=assist_flow.task_title(oid),
                                         state=state)
        except (OSError, ValueError) as exc:
            reason = f"打不开数据库，没打开订单助手：{errtext.said(exc)}"
            return reason if auto else self._refuse(reason)
        self._flow_meta[sid] = (oid, dict(state or {"order_id": oid}))
        self._session_titled = True
        self._reload_sessions(select_id=sid)
        if self._session_id != sid:
            reason = "这一单的订单助手对话没打开。"
            return reason if auto else self._refuse(reason)
        return ""

    # ---------------- 从对话里进订单助手、提议启用助手（2026-12-14 用户第 1、3 条） ----------------

    def pick_order_for_assist(self) -> str:
        """「模式切换」里点了「订单助手…」：后台列这个人看得见的订单文件夹，回来弹挑单那一扇，挑了就进那一单（`open_order_assist`）。
        返回当场能说的那一句（列着的时候是空串）。"""
        from activity import upload_tasks
        from bll.order_assist import text as assist_text

        why = self._busy_refusal("没打开订单助手")
        if why:
            return why

        def job(conn, _report):
            from bll.store import order_ops

            return order_ops.orders_for_selector(conn, []), "", True

        outcome: list = []

        def on_done(orders, said, ok):
            if not ok or not isinstance(orders, list):
                outcome.append(self._refuse(str(said or "") or "订单文件夹没列出来，没打开订单助手。"))
                return
            oid = self._ask_order(orders, title=assist_text.CARD_NAME, confirm=assist_text.PICK_CONFIRM)
            outcome.append(self.open_order_assist(oid) if oid is not None else "")

        upload_tasks.run_task(self, job, label="正在列订单文件夹", on_done=on_done, transfer=False, ask_on_quit=False)
        return outcome[0] if outcome else ""

    def _ask_order(self, orders: list, *, title: str, confirm: str) -> int | None:
        """挑一单（`OrderPickerDialog`）；取消、离屏用例回 None。"""
        if not self._exec_dialogs:
            return None
        from ui.widgets.order_picker_dialog import OrderPickerDialog

        dlg = OrderPickerDialog(orders, self.dialog_parent(), title=title, confirm_text=confirm)
        try:
            if not dlg.exec():
                return None
            try:
                return int((dlg.chosen() or {})["id"])
            except (KeyError, TypeError, ValueError):
                return None
        finally:
            dlg.deleteLater()

    def open_order_assist(self, order_id, title: str = "") -> str:
        """进这一单的订单助手：换到这一单的订单助手对话（`enter_order_flow`，人点的、不看眼前对话有没有话），再把这一单的文件夹
        开在左边（订单助手卡跟着资源页打开的那个文件夹拼，`activity/order_assist_controller.py`）。回空串 = 进了，否则是原因。"""
        why = self.enter_order_flow(order_id, title)
        if why:
            return why
        try:
            oid = int(order_id)
        except (TypeError, ValueError):
            return "没有这一单。"
        self.request_navigate("orders", {"order_id": oid})
        return ""

    def _show_offer(self, offer: dict) -> None:
        """明言AI 提议启用某个助手：摆一张「启用 X？」的小卡（`ui/widgets/assistant_offer.py`）。眼前已经是它就不摆。"""
        from bll.ai import work_modes
        from ui.widgets.assistant_offer import AssistantOfferCard

        kind = str(offer.get("kind") or "")
        if kind == work_modes.ORDER_FLOW:
            try:
                if self.flow_order() == int(offer.get("order_id")):
                    return
            except (TypeError, ValueError):
                return
        elif kind == self._mode:
            return
        card = AssistantOfferCard(offer)
        card.accepted.connect(lambda o, c=card: self._accept_offer(c, o))
        self._add(card)
        self._scroll_to_bottom()

    def _show_choices(self, choices: dict) -> None:
        """明言AI 问话时带的几颗选项（`ui/widgets/choice_card.py`）：点一颗 = 那几个字当他的下一句发出去。"""
        from ui.widgets.choice_card import ChoiceCard

        options = [str(x) for x in (choices.get("options") or []) if str(x or "").strip()]
        if not options:
            return
        card = ChoiceCard(str(choices.get("question") or ""), options)
        card.chosen.connect(self.send_choice)
        self._choice_cards.append(card)
        self._add(card)
        self._scroll_to_bottom()

    def send_choice(self, text: str) -> str:
        """点了一颗选项：那几个字当他的下一句发出去（对话框里打了一半的字照留）。回空串 = 发出去了，否则是原因。"""
        text = " ".join(str(text or "").split())
        if not text:
            return ""
        why = self._busy_refusal("没发出去")
        if why:
            return why
        draft = self._input.toPlainText()
        self._input.setPlainText(text)
        self._send()
        if self._input.toPlainText().strip() == text:
            # 没发出去（开不了对话之类，原因 `_send` 已经写在提示条上）：选项的字别留在框里
            self._input.setPlainText(draft)
            return self._hint.text() or "没发出去。"
        if draft.strip():
            self._input.setPlainText(draft)
            self._autosize_input()
        return ""

    def _retire_choices(self) -> None:
        """他往下说了一句：之前摆的选项都灰掉（点不了老问题）。"""
        for card in self._choice_cards:
            try:
                card.retire()
            except RuntimeError:
                pass                                   # 随换对话一起清掉了
        self._choice_cards = []

    def _accept_offer(self, card, offer: dict) -> str:
        """那张小卡上点了「启用」：订单助手进那一单（`open_order_assist`），别的助手把眼前这个对话换过去（同「模式切换」）。
        结果写在卡上那一行（成了收起两颗键）。回那一句。"""
        from bll.ai import work_modes

        kind = str(offer.get("kind") or "")
        name = str(offer.get("name") or "")
        if kind == work_modes.ORDER_FLOW:
            why = self.open_order_assist(offer.get("order_id"), "")
        else:
            why = self._busy_refusal(f"没换到「{name}」")
            if not why:
                self._switch_mode(kind)
                if self._mode != kind:
                    why = self._hint.text() or f"没换到「{name}」。"
        said = why or f"已启用{name}。"
        try:
            card.show_said(said, done=not why)
        except RuntimeError:
            pass                                       # 换到订单助手对话时这张卡随原来那个对话的消息列一起清掉了
        return said

    def record_flow_line(self, line: str) -> str:
        """人在卡上点了一下：记一行「订单助手：…」进眼前这个对话、摆在消息列最后（不问模型）。
        回空串 = 记上了，否则是没记上的原因（同时写在底下那行提示里）。"""
        from bll.order_assist import flow as assist_flow
        from ui.widgets.question_card import FlowAnswerLine

        text = " ".join(str(line or "").split())
        if not text or self._service is None or self._session_id is None:
            return ""
        try:
            why = self._service.record_flow_line(self._session_id, text)
        except OSError as exc:
            return self._refuse(f"打不开数据库，这一下没记进对话：{errtext.said(exc)}")
        if why:
            return self._refuse(why)
        self._drop_empty_hint()
        self._session_titled = True
        self._add(FlowAnswerLine(assist_flow.LINE_HEAD + text))
        return ""

    def _refuse(self, why: str) -> str:
        self._hint.setText(why)
        return why

    def _send(self) -> None:
        if self._worker is not None:
            return
        text = self._input.toPlainText().strip()
        if not text:
            return
        if self._ensure_session():          # 连不上库开不了对话：原因写在提示条上、字留在框里（原先一声不吭）
            return
        from bll.agent import autorun

        if autorun.is_running(self._session_id):
            # 助手正在后台自己跑这一个对话（2026-12-15）：两轮同时写一个对话会搅在一起，字留在框里
            self._refuse("这个对话助手还在自己跑。")
            return
        self._input.clear()
        self._autosize_input()
        self._retire_choices()
        self._drop_empty_hint()
        self._add(MessageBlock("user", text))
        # 输入框上面那一格待发的文件随这一句摆进消息列（2026-12-14）：这几份就是这一句话带的那一批
        session = self._session_id
        self._adopt_tray()
        self._attach_tray(session)
        # 放进来的文件还在登记上云的，等它们放完再发（2026-10-14 用户「正确读取用户最近发的文件」）：
        # 原先发消息那一刻没拿到编号的文件一律不算进去，模型不知道有它，只能去全库最近登记的文件里猜。
        # 2026-12-13 起文件放进来就读（卡片上没有键了），排着的、在传的都等（拿掉的不等）
        if self._tray_busy(session):
            self._held_send[session] = text
            self._set_busy(True)
            self._busy_hint.setText("正在放进对话的文件还没传完，传完就发。")
            return
        self._dispatch(text)

    def _dispatch(self, text: str) -> None:
        """把这句话交给对话服务（`_send` 收了字、处理完文件之后；等文件传完的那一句也走这里）。"""
        if self._service is None or self._session_id is None or self._worker is not None:
            return
        if not self._session_titled:
            # **给会话起名不许拦住发送**（2026-09-15，erpf-21 复现）：没登录时 rename_session 里的
            # db.connect() 抛 DbUnavailable，而这时用户那条消息已经上屏、输入框已经清空——异常在
            # 槽里逸出去，永远没有回复、也没有一行错误。真正能把「连不上库」说给人听的是
            # run_turn 里那条 on_event("error") 正路，得让它跑到。起名失败就下次再起。
            try:
                self._service.rename_session(self._session_id, text[:20])
            except OSError as exc:
                import sys

                print(f"[chat] 给会话起名失败（不拦发送）: {exc!r}", file=sys.stderr, flush=True)
            else:
                self._session_titled = True
                row = self._session_list.currentRow()
                if row >= 0:
                    item = self._session_list.item(row)
                    mode = str(item.data(Qt.ItemDataRole.UserRole + 1) or "normal")
                    item.setText(_session_label(text[:20], mode, self._mode_names()))
                    item.setData(Qt.ItemDataRole.UserRole + 2, text[:20])
        self._set_busy(True)
        self._stop_asked = False        # 新的一轮：上一轮按没按过停止不算数
        self._turn_tools = []
        #: 这一轮调过的工具（不管功能栏开没开），一轮答完记进本机使用记录（2026-10-08，`bll/use_log.py`）
        self._turn_used = []
        self._current_block = None
        files = self.context_files()
        # 发过一句话：之后再放进来的文件是新的一批（seq 加一）
        self._files_of(self._session_id)
        self._session_sends[self._session_id] = self._session_sends.get(self._session_id, 0) + 1
        self._save_files(self._session_id)
        worker = ChatTurnWorker(self._service, self._session_id, text, self,
                                context_files=files, env=self.env_snapshot())
        self._wire_worker(worker)
        self._worker = worker
        worker.start()

    def env_snapshot(self) -> dict:
        """壳层注入的环境快照（`env_provider`，`MainWindow.agent_env`，2026-11-08）：人在哪一页、当前单、审单详情、
        整理框里的文件，2026-12-12 起还有此刻摆在屏幕上的每一页上的字（`screens`）。发一句之前、点确认卡 / 界面动作
        做完回程之前各拼一次（界面线程上）。没注入（单独跑、离屏用例）是空字典；拼不出也是空——快照拿不到不该拦住发送。"""
        provider = getattr(self, "env_provider", None)
        if provider is None:
            return {}
        try:
            return dict(provider() or {})
        except Exception as exc:  # noqa: BLE001
            import sys

            print(f"[chat] 环境快照没拼出来: {exc!r}", file=sys.stderr, flush=True)
            return {}

    def _stop(self) -> None:
        """停止生成：请求中断线程，界面立即解锁。

        底层 HTTP 请求可能还要跑完当前分片才真正结束，故如实提示「正在停止」。
        """
        worker = self._worker
        if worker is None:
            # 还在等文件传完的那一句：不发了（文件照样传完、记进这个对话）
            if self._held_send.pop(self._session_id, None) is not None:
                self._set_busy(False)
                self._busy_hint.setText("这一句没发出去。")
            return
        self._busy_hint.setText("正在停止…")
        # 这一轮是人按停的：答完那一下眼睛难过一下、不笑（2026-11-02；done 来的时候线程可能已经结束，
        # `isInterruptionRequested` 那时恒为 False，所以自己记一笔）
        self._stop_asked = True
        worker.requestInterruption()
        if self._current_block is not None:
            self._current_block.set_streaming(False)

    def _wire_worker(self, worker) -> None:
        worker.chunk.connect(self._on_chunk)
        worker.tool_call.connect(self._on_tool_call)
        worker.tool_result.connect(self._on_tool_result)
        worker.confirm_required.connect(self._on_confirm_required)
        worker.ui_action.connect(self._on_ui_action)
        worker.file_ready.connect(self._on_file_ready)
        worker.notice.connect(self._on_notice)
        worker.done.connect(self._on_done)
        worker.error.connect(self._on_error)
        worker.finished.connect(self._on_worker_finished)
        # 跑完就释放（2026-10-04 卡顿排查 F6-9）：挂在页面底下的 QThread 置 None 也不会走，
        # 一直攥着这一轮的上下文到退出。接在 `_on_worker_finished` 之后：它在同一个槽里先读完
        # worker.state，deleteLater 是排队的，回到事件循环才删；挂起的那一份已经存在 `_suspended` 上
        worker.finished.connect(worker.deleteLater)

    # ---------------- 事件 ----------------

    def _ensure_block(self) -> MessageBlock:
        if self._current_block is None:
            self._last_flush_ms = 0.0   # 新的一条回答从 50 毫秒起算，别背着上一条的账
            self._current_block = MessageBlock("assistant")
            self._current_block.set_streaming(True)
            self._add(self._current_block)
        return self._current_block

    def _on_chunk(self, piece: str) -> None:
        """流式分片：缓冲后合并刷新。

        FlowLabel 每次 setText 都要按当前宽度重算高度并触发父布局重排，
        逐字刷新在长回答上会明显卡顿。攒一段（50~150 毫秒，见 `_flush_interval`）一次性写，
        观感一样但省一个量级。
        """
        self._chunk_buffer.append(piece)
        if not self._flush_timer.isActive():
            self._flush_timer.start(self._flush_interval())

    def _flush_interval(self) -> int:
        """这一次攒多少毫秒再刷：按正在写的这条回答有多长、上一次刷新花了多久（见 `_FLUSH_MIN_MS`）。"""
        block = self._current_block
        if block is None:
            # 新的一条回答（工具条 / 文件卡片之后另起的一块也算）：第一刷从 50 毫秒起算，
            # 别背着上一块最后一刷的账（`_ensure_block` 要等到刷的时候才建块，在这之后）
            self._last_flush_ms = 0.0
        try:
            n = len(block.text()) if block is not None else 0
        except RuntimeError:            # 块已经被清掉了（换会话的那一瞬）
            n = 0
        span = _FLUSH_GROW_TO - _FLUSH_GROW_FROM
        by_len = _FLUSH_MIN_MS + (_FLUSH_MAX_MS - _FLUSH_MIN_MS) * min(1.0, max(0, n - _FLUSH_GROW_FROM) / span)
        by_cost = 4.0 * self._last_flush_ms
        return int(min(_FLUSH_MAX_MS, max(_FLUSH_MIN_MS, by_len, by_cost)))

    def _flush_chunks(self) -> None:
        if not self._chunk_buffer:
            return
        started = time.perf_counter()
        text = "".join(self._chunk_buffer)
        self._chunk_buffer.clear()
        self._ensure_block().append_text(text)
        # 只在粘着底的时候跟到底（2026-10-04 复核 #2）。原先每一刷都强行 `_scroll_to_bottom`：
        # 回答途中点「更早的对话」，下一刷就把钉子拔掉、把人拽回最底下；人自己往上翻看前面的话，
        # 每一刷也都被拽回去——与上面「用户手动上翻则松手，不再强行拽回」那条粘底规矩自相矛盾。
        # 粘着底时照旧显式跟一次（范围变化那条也会跟，这里多保一道）；人翻回底下就重新粘上。
        if self._stick_bottom and self._anchor is None:
            self._scroll_to_bottom()
        self._last_flush_ms = (time.perf_counter() - started) * 1000.0

    def _note_tool(self, name: str) -> None:
        used = getattr(self, "_turn_used", None)
        if used is not None:
            used.append(name)
        panel = getattr(self, "_side_panel", None)
        if panel is None or panel.isHidden():
            return
        self._turn_tools.append(name)
        panel.set_tools(self._turn_tools)

    def _on_tool_call(self, payload: dict) -> None:
        # 工具阶段开始：先把缓冲写完，再撤掉空的流式块，工具条入流
        self._flush_chunks()
        self._discard_empty_block()
        name = str(payload.get("name"))
        # 没弹卡、直接做了的写操作（新增类、优化对话里已同意的）：结果那一句摆在名字下面（2026-11-05）
        # 写操作带着「要做的事」那一句（`brief`，2026-12-06）：建的时候就摆在名字下面，还在跑也看得见
        brief = payload.get("brief") if isinstance(payload.get("brief"), dict) else None
        strip = ToolStrip(name, str(payload.get("arguments") or ""), wrote=payload.get("readonly") is False,
                          brief=brief, title=str(payload.get("title") or ""))
        self._live_tools[name] = strip
        self._add(strip)
        self._note_tool(name)

    def _on_tool_result(self, payload: dict) -> None:
        result = str(payload.get("result") or "")
        name = str(payload.get("name") or "")
        # 取消 / 被权限闸门拦下的那一趟什么都没改（`cancelled`），不算「干完了」
        finished = not payload.get("cancelled")
        if name in ("todo_add", "todo_update", "todo_delete") and finished:
            self.todos_changed.emit()
        if finished and name in self._price_write_tools():
            self.prices_changed.emit()
        if finished and name in self._assist_write_tools():
            self.order_changed.emit()
        if name == "chat_session_delete" and finished:
            # AI 删了几个对话（2026-10-14）：右边那张对话历史跟着重列，别摆着已经没了的对话；
            # 内存里记的别的对话的文件名单放掉（本机那份已经随删对话丢了，用到时再读）
            keep = self._session_id
            for sid in [k for k in self._session_files if k != keep]:
                self._session_files.pop(sid, None)
                self._session_sends.pop(sid, None)
            self._reload_sessions()
        # 一条工具条只收一次结果，收了就放下（2026-11-05）：同一个工具这一轮先直接做了一次、后面又上了确认卡时，
        # 卡上那一项的结果不许落到前面那条工具条上
        strip = self._live_tools.pop(name, None)
        if strip is not None:
            strip.set_result(result)
            # 会改数据的界面动作（surface="ui" 且 readonly=False）过了确认卡之后走的是
            # 工具条不是卡片——干完同样要报给壳层
            if finished and self._is_write_tool(name):
                self.notify_stage_changed()
            return
        # 写操作没有工具条（确认卡片把它替下去了），结果写回卡片——
        # 原先点完「确认执行」卡上永远停在「执行中…」，干成没干成一个字都没有。
        card = self._last_confirm_card
        if card is not None:
            # 几项合成一张卡时按卡上的先后一项一项写回，都有结果了才放下这张卡（2026-11-05）
            if card.mark_done(result, name):
                self._last_confirm_card = None
            # 写操作干完了 → 壳层重算阶段、首页的文件夹标「变了」（2026-09-25 起首页回来
            # 不重列：不报这一声，AI 建的单、改的号在首页上要等到 `stale_after_s` 才看得见）
            if finished:
                self.notify_stage_changed()

    @staticmethod
    def _assist_write_tools() -> tuple:
        """会改审单详情的那几个工具（`bll/ai/assist_tools.ASSIST_WRITE_TOOLS`）。取不到按没有算。"""
        try:
            from bll.ai.assist_tools import ASSIST_WRITE_TOOLS

            return tuple(ASSIST_WRITE_TOOLS)
        except Exception:  # noqa: BLE001
            return ()

    @staticmethod
    def _price_write_tools() -> tuple:
        """会改价目表的那几个工具（名单只在 `bll/ai/price_tools.PRICE_WRITE_TOOLS`，网页版同一份）。取不到按没有算。"""
        try:
            from bll.ai.price_tools import PRICE_WRITE_TOOLS

            return tuple(PRICE_WRITE_TOOLS)
        except Exception:  # noqa: BLE001
            return ()

    @staticmethod
    def _is_write_tool(name: str) -> bool:
        """这个工具会不会改数据（`ToolSpec.readonly` 为假）。认不出的名字按不会改算。"""
        from bll.ai.tools import TOOLS

        spec = TOOLS.get(name)
        return spec is not None and not spec.readonly

    def _on_file_ready(self, payload: dict) -> None:
        """工具做出了一份文件：在消息流里摆一张能点开的卡片（2026-09-20）。

        **本方法恒在主线程执行**（Qt 跨线程信号自动排队）。卡片摆在工具条之后、
        模型把话说完之前——人一眼就看得到东西出来了，不必等模型收笔。
        """
        from ui.widgets.file_drop import FileResultCard

        self._flush_chunks()
        self._discard_empty_block()
        if isinstance(payload.get("offer"), dict):
            # 「启用某个助手？」那张小卡（2026-12-14，`bll/ai/assistant_tools.py`）：同一条路交来，不是文件
            self._show_offer(dict(payload["offer"]))
            return
        if isinstance(payload.get("choices"), dict):
            # 几颗可点的选项（2026-12-15，`ask_choices`）：同一条路交来，不是文件
            self._show_choices(dict(payload["choices"]))
            return
        name = str(payload.get("name") or "").strip() or "（无文件名）"
        fid = payload.get("file_id")
        file_id = int(fid) if isinstance(fid, int) else None
        path = str(payload.get("path") or "")
        card = FileResultCard(name, str(payload.get("note") or ""), file_id=file_id, path=path)
        card.exec_preview = bool(self._exec_dialogs)     # 双击卡片进半屏预览窗（2026-12-16）；离屏只建不露面
        # 「存进文件夹」（2026-12-03：试转出来的那一份原先只在本机缓存，人没有办法把它放进云文件夹，`activity/save_to_folder.py`）
        card.folder_requested.connect(
            lambda pos, c=card, n=name, p=path, f=file_id: self.show_card_folder_menu(c, pos, name=n, path=p, file_id=f))
        self._add(card)
        self._scroll_to_bottom()

    def show_card_folder_menu(self, card=None, pos=None, *, name: str = "", path: str = "",
                              file_id: int | None = None):
        """卡片上「存进文件夹」那三项（存进本单 / 存进已有文件夹 / 新建文件夹）。**进了 `main.py --selftest` 的菜单闸门**
        （自检不带卡片调：没有文件，弹在光标处、不点任何一项）。离屏用例只建不弹（建出来就算数）。"""
        from PySide6.QtGui import QCursor

        from activity import save_to_folder

        say = card.show_said if card is not None else (lambda _text: None)
        menu = save_to_folder.build_menu(
            self, lambda how: save_to_folder.save_file(self, how, path=path, name=name, file_id=file_id, say=say))
        if self._exec_dialogs:
            menu.exec(pos if pos is not None else QCursor.pos())
            menu.deleteLater()
        return menu

    def _discard_empty_block(self) -> None:
        if self._current_block is not None:
            self._current_block.set_streaming(False)
            if not self._current_block.text():
                self._messages.removeWidget(self._current_block)
                self._current_block.setParent(None)   # 先断父子，否则残影还在
                self._current_block.deleteLater()
        self._current_block = None

    def _on_confirm_required(self, payload: dict) -> None:
        self._flush_chunks()
        self._discard_empty_block()
        self._capture_state()
        # 模型一次交来几项要确认的写操作时合成一张卡（2026-11-05，`items` 多于一项）；一项的照旧
        # 卡上摆的是程序写的那一句 + 逐项「中文名  值」（`brief`，2026-12-06），那块 JSON 收进「展开原始参数」；
        # 写给模型的工具说明（`description`）不上屏。没带 brief 的（不该有）按参数现算通用渲染，照样不摆 JSON
        items = [{"call_id": str(it.get("call_id") or ""), "name": str(it.get("name") or ""),
                  "title": str(it.get("title") or ""), "arguments": str(it.get("arguments") or ""),
                  "brief": _brief_for_display(it.get("brief"), str(it.get("name") or ""), it.get("arguments"))}
                 for it in (payload.get("items") or []) if isinstance(it, dict)]
        name = str(payload.get("name"))
        arguments = str(payload.get("arguments") or "")
        card = ConfirmCard(name, "", arguments, items=items, title=str(payload.get("title") or ""),
                           brief=_brief_for_display(payload.get("brief"), name, arguments))
        card.decided.connect(self._on_confirm_decided)
        self._last_confirm_card = card
        self._add(card)
        self._busy_hint.setText(f"有 {len(items)} 项写操作等待你确认" if len(items) > 1 else "有一项写操作等待你确认")
        self._sync_eye("asking")        # 眼睛疑惑着等人定（配问号），下一轮活开始就收（2026-11-02）

    def _on_confirm_decided(self, approved: bool) -> None:
        state = self._suspended
        self._suspended = None
        if self._service is None or state is None:
            return
        self._busy_hint.setText("")
        card = self._last_confirm_card
        skip = card.skipped() if card is not None else []
        self._enqueue_resume(state, approved, None, skip)

    # ---------------- 文件投放（用户反馈第 2、10 条）----------------

    # 拖放事件一族在 PageDragFeedback 里（含高亮），这里只说收下之后干嘛
    def on_files_dropped(self, paths: list[str]) -> None:
        """文件拖进对话（用户反馈第 2 条的第一个选项）。每份文件出一张卡片、放进来就读（2026-12-13，见 `offer_files`）。

        只登记上云、拿编号，**不解析入库、不挂单**：拖进来 ≠ 认可它的内容进业务库，进哪一单之后由明言AI 用工具做，
        或点那一批下面的「新建文件夹放入」。
        """
        self.offer_files(paths)

    def on_library_files_dropped(self, rows: list[dict]) -> int:
        """资源页的文件拖进对话（2026-10-07）：它们本来就在库里、有编号，**不再登记一遍**，
        直接记成本会话里「刚放进来的文件」（同拖进一份本机文件、按「让 AI 读」之后那一步），
        下一轮发给对话服务当缺省（`context_files`）。返回记进去了几份（「发送到 ▸ 明言AI」说结果用）。"""
        if rows and not self._files_allowed():
            self._say_files_refused()            # 岗位放不了文件（2026-11-02）：一份都不记
            return 0
        if self._session_id is None:
            self._add(NoticeLine("还没有打开的对话，文件没有放进来。", "warn"))
            self._scroll_to_bottom()
            return 0
        files = self._files_of(self._session_id)
        seq = self._session_sends.get(self._session_id, 0)
        added = 0
        for r in rows or ():
            try:
                fid = int(r.get("id"))
            except (AttributeError, TypeError, ValueError):
                continue
            name = str(r.get("name") or "") or f"文件 #{fid}"
            files[:] = [f for f in files if f.get("file_id") != fid]
            files.append({"file_id": fid, "name": name, "seq": seq})
            # 2026-12-14 起也挂在输入框上面那一格里（同本机文件）：叉能拿掉、能一起收入文件夹，发出那一句时随话摆进消息列
            entry = self._new_tray_entry("", name, library=True)
            entry.state, entry.got = "done", [(fid, name)]
            self._tray.add(entry.key, name, file_id=fid)
            added += 1
        if added:
            self._save_files(self._session_id)
            self._sync_tray_folder()
        return added

    def paste_files(self, rows: list[dict], paths: list[str]) -> str:
        """Ctrl+V 收文件（2026-10-13，口径在 `ui/widgets/paste_files`）：库里的文件记成这一回的文件，
        本机文件出卡片——同拖进这一页。"""
        if rows:
            self.on_library_files_dropped(rows)
        if paths:
            self.offer_files(paths)
        return ""

    def _on_input_library(self, rows: list[dict]) -> None:
        """库里的文件落在输入框上（Ctrl+V 粘贴资源页复制的文件，或拖到框上）：同拖到页面上。"""
        self.on_library_files_dropped(rows)
        self.page_drop_done()

    def _on_input_files(self, paths: list[str]) -> None:
        """文件落在输入框上（拖到框上，或 Ctrl+V 粘贴一份复制来的文件）：与拖到页面上同一条路。

        灯要**立刻**灭：页面在指针进输入框那一刻已经安排了延迟关灯，但文件已经收下了，
        再亮 120ms 也是在说假话——与 `PageDragFeedback.dropEvent` 一个口径。
        """
        self.offer_files(paths)
        self.page_drop_done()

    def offer_files(self, paths: list[str]) -> None:
        """给每份文件出一张卡片，**放进来就读**。拖拽、拖到输入框上、加号（「文件」图标）、粘贴都走这里。
        岗位放不了文件的（2026-11-02，`chat.files`）：一张卡都不出，只说一句原因。

        2026-12-13 用户：「往AI对话框里面放文件的逻辑要和claude code类似，放进去就默认让ai读了，不需要用户去确认，
        也不需要确认要不要存进哪一个库，后续agent来存就行。一次性放入的文件不管有多少个都要提供新建文件夹然后放入的快捷功能」。
        原先卡片上三颗键（让 AI 读 / 解析入库… / 取消）要人点；现在一收下就排进 `_register_queue` 照原先「让 AI 读」那件事做
        （登记 + 上云 + 拿编号，不解析、不挂单），一份接一份。

        2026-12-14 用户：「放进会话的文件没法删除，也没法一起放进文件夹，默认应该是一次性放很多，然后一起放入。」放进来的先挂在
        输入框上面那一格（`AttachTray`，一份一块、带叉），分几次放的都攒在那里，那一格下面一颗「收入文件夹」（追加进已有 / 新建文件夹）
        把这几份一起放进一个文件夹；发出下一句话时这几份随话摆进消息列（`_attach_tray`），卡片照旧。登记照旧当场开始，不等人点。"""
        from bll.widgets import chat_text
        from ui.widgets.file_drop import FileDropCard

        if paths and not self._files_allowed():
            self._say_files_refused()
            return
        for path in paths:
            entry = self._new_tray_entry(str(path), Path(str(path)).name)
            # 那张卡片现在就建好、先藏着（挂在这一页底下）：发出去之前块上右键就能选页、勾核对项，选的记在卡片上，
            # 登记成了照它记进文件名单；发出那一句时摆进消息列（`_attach_tray`）
            card = FileDropCard(entry.path, self)
            card.hide()
            card.pages_changed.connect(lambda c=card: self._on_card_pages(c))
            # 卡片上「核对项」勾的变了（2026-11-04）：同选页，名单里那一条跟着改
            card.check_changed.connect(lambda c=card: self._on_card_pages(c))
            card.remove_requested.connect(lambda c=card, en=entry: self._on_card_remove(c, en))
            card.set_status(chat_text.DROP_QUEUED)
            entry.card = card
            self._tray.add(entry.key, entry.name, path=entry.path, status=chat_text.DROP_QUEUED,
                           actions=card.menu_entries)
            self._queue_register(entry)
        self._sync_tray_folder()

    def _new_tray_entry(self, path: str, name: str, *, library: bool = False) -> _TrayEntry:
        """记一份待发的文件（挂在眼前这个会话名下；还没有会话的记在 None 名下，`_render_tray` 一有会话就认过去）。"""
        self._tray_seq += 1
        entry = _TrayEntry(key=self._tray_seq, path=path, name=name, session=self._session_id, library=library)
        self._tray_items.setdefault(self._session_id, []).append(entry)
        return entry

    def _tray_entries(self, session=_NOW_SESSION, *, waiting: bool = True) -> list:
        """这个会话还挂在输入框上面那一格里的几份（没拿掉、没发出去）；`waiting=False` 时连发出去了还在传的也算上。"""
        if session is _NOW_SESSION:
            session = self._session_id
        rows = [e for e in self._tray_items.get(session, []) if not e.removed]
        return [e for e in rows if not e.sent] if waiting else [e for e in rows if not e.sent or e.busy()]

    def _tray_busy(self, session) -> bool:
        """这个会话里还有放进来没传完的（挂着的、随话发出去了还在传的都算）：发消息要等它们。"""
        return any(e.busy() for e in self._tray_items.get(session, []))

    def _entry_of(self, key: int):
        for rows in self._tray_items.values():
            for e in rows:
                if e.key == key:
                    return e
        return None

    def _render_tray(self) -> None:
        """照眼前这个会话重摆输入框上面那一格（换了会话、换了人）。还没有会话时放进来的那几份，一有会话就认到它名下。"""
        from bll.widgets import chat_text

        self._adopt_tray()
        self._tray.clear()
        for e in self._tray_entries():
            status = {"queued": chat_text.DROP_QUEUED, "running": chat_text.DROP_RUNNING}.get(e.state, "")
            if e.state == "failed":
                status = e.said
            actions = getattr(e.card, "menu_entries", None) if e.card is not None else None
            self._tray.add(e.key, e.name, path=e.path, file_id=e.got[0][0] if e.library and e.got else None,
                           status=status, actions=actions)
        self._sync_tray_folder()

    def _adopt_tray(self) -> None:
        """还没有会话时放进来的那几份，一有会话就认到它名下（登记成了而当时没处记的那一份这时记进去）。"""
        sid = self._session_id
        if sid is None or not self._tray_items.get(None):
            return
        for e in self._tray_items.pop(None):
            e.session = sid
            self._tray_items.setdefault(sid, []).append(e)
            if e.pending is not None and not e.removed:
                result, e.pending = e.pending, None
                e.got = self._remember_file_in(sid, result, e.path, card=e.card)
            if e.flight is None and e.busy():
                # 在传的份数原先记在「没有会话」名下：挪到这个会话名下（发消息时按会话等）
                self._imports_in_flight[None] = max(0, self._imports_in_flight.get(None, 0) - 1)
                self._imports_in_flight[sid] = self._imports_in_flight.get(sid, 0) + 1
                e.flight = sid

    def _sync_tray_folder(self) -> None:
        """「收入文件夹」点不点得动：那一格里的都传完了、有拿到编号的、没在放。"""
        rows = self._tray_entries()
        ready = bool(rows) and not any(e.busy() for e in rows) and any(e.got for e in rows)
        self._tray.set_folder_ready(ready)
        self._tray.set_folder_busy(self._tray_packing)

    def _on_tray_remove(self, key: int) -> None:
        """点了那一格里某一块的叉：从这个对话里拿掉（还在排着的不传了；放进对话的从文件名单里拿掉；库里那一行不删）。"""
        entry = self._entry_of(key)
        self._tray.remove(key)
        if entry is not None:
            self._drop_entry(entry)
            if not entry.sent:                       # 还没摆进消息列的那张卡片一起扔掉
                self._drop_card(entry.card)
                entry.card = None
        self._sync_tray_folder()

    def _drop_entry(self, entry: _TrayEntry) -> None:
        """拿掉一份（那一格里的叉、消息列里卡片上的叉都走这里）。"""
        if entry.removed:
            return
        was_queued = entry.state == "queued"
        entry.removed = True
        if was_queued and entry in self._register_queue:
            self._register_queue.remove(entry)
            self._imports_in_flight[entry.flight] = max(0, self._imports_in_flight.get(entry.flight, 0) - 1)
        fids = {int(fid) for fid, _name in entry.got}
        session = entry.session
        if fids and session is not None:
            rows = self._files_of(session)
            rows[:] = [r for r in rows if r.get("file_id") not in fids]
            self._save_files(session)
        self._batch_settled(entry.bar)
        if session is not None:
            self._release_held_send(session)

    def show_tray_folder_menu(self, pos=None):
        """「收入文件夹」那两项：追加进已有 / 新建文件夹（同首页会话框那一颗）。**进了 `main.py --selftest` 的菜单闸门**。
        离屏用例只建不弹（建出来就算数）。"""
        return self._folder_menu(lambda how: self._tray_into_folder(how), pos, anchor=self._tray)

    def _folder_menu(self, act, pos, *, anchor):
        from PySide6.QtWidgets import QMenu

        from bll.formats.to_folder import can_new_folder
        from bll.widgets import format_text as ft

        menu = QMenu(self.dialog_parent())
        menu.addAction(ft.INTO_EXISTING).triggered.connect(lambda _=False: act("existing"))
        if can_new_folder():
            menu.addAction(ft.TO_FOLDER_NEW).triggered.connect(lambda _=False: act("new"))
        if self._exec_dialogs:
            menu.exec(pos if pos is not None else anchor.mapToGlobal(anchor.rect().bottomLeft()))
            menu.deleteLater()
        return menu

    @staticmethod
    def _folder_items(entries) -> list:
        """几份 → `save_to_folder.save_files` 要的那几项：拿到编号的才放（没放成的那几份块上写着原因）；压缩包是里面每一份。"""
        items = []
        for e in entries:
            if e.removed:
                continue
            items.extend({"path": e.path, "name": name, "file_id": int(fid)} for fid, name in e.got)
        return items

    def _tray_into_folder(self, how: str) -> str:
        """「收入文件夹」点了一项：那一格里拿到编号的几份一起放进同一个文件夹（`save_to_folder.save_files`，判据同整理页）。
        放进去之后照留在格里（人可能接着要问明言AI 这几份，同首页会话框）。返回那一句。"""
        from activity import save_to_folder

        if self._tray_packing:
            return ""
        self._tray_packing = True
        self._sync_tray_folder()

        def saved(_ok: bool) -> None:
            self._tray_packing = False
            self._sync_tray_folder()

        return save_to_folder.save_files(self, how, self._folder_items(self._tray_entries()),
                                         say=self._tray.show_said, on_saved=saved)

    @staticmethod
    def _batch_folder_allowed() -> bool:
        """发出去那一批下面「收入文件夹」摆不摆：用得了「导入资料」（同首页会话框那一颗）。"""
        from bll.auth import features

        return features.allowed("orders.import")

    def show_batch_folder_menu(self, bar, pos=None):
        """发出去那一批下面「收入文件夹」那两项（同输入框上面那一格）。"""
        return self._folder_menu(lambda how: self._on_batch_folder(bar, how), pos, anchor=bar)

    def _on_batch_folder(self, bar, how: str = "new") -> str:
        """那一批下面「收入文件夹」点了一项：拿到编号的那几份一起放进那一单（`save_to_folder.save_files`）。返回那一句。"""
        from activity import save_to_folder

        bar.set_busy(True)
        return save_to_folder.save_files(self, how, self._folder_items(getattr(bar, "entries", ())),
                                         say=bar.show_said, on_saved=bar.finish)

    def _attach_tray(self, session) -> None:
        """发出一句话：那一格里的几份随话摆进消息列（本机文件一份一张卡片、库里的文件一行），下面一行「收入文件夹」，那一格清空。
        还在传的卡片上写着到哪了，传完 `_after_file_import` 改成结果。"""
        from ui.widgets.file_drop import FileBatchBar

        rows = self._tray_items.get(session, [])
        rows[:] = [e for e in rows if not e.removed and (not e.sent or e.busy())]      # 发过又传完的这一回不用再记
        entries = [e for e in rows if not e.sent]
        if not entries:
            return
        library = []
        cards = []
        for e in entries:
            e.sent = True
            self._tray.remove(e.key)
            if e.library:
                library.extend(f"{name}（文件编号 #{fid}）" for fid, name in e.got)
                continue
            card = e.card
            try:
                self._add(card)
                card.show()
            except (RuntimeError, AttributeError):       # 卡片没了（换人时随这一页清掉）：这一份只是不摆
                e.card = None
                continue
            cards.append(card)
        if library:
            self._add(NoticeLine("已放进对话：" + "、".join(library)))
        if self._batch_folder_allowed():
            bar = FileBatchBar(cards)
            bar.entries = list(entries)
            for e in entries:
                e.bar = bar
            bar.folder_requested.connect(lambda pos, b=bar: self.show_batch_folder_menu(b, pos))
            self._add(bar)
            self._batch_settled(bar)
        self._tray.show_said("")
        self._sync_tray_folder()

    def _on_card_remove(self, card, entry: _TrayEntry) -> None:
        """消息列里那张文件卡片上点了叉：从这个对话里拿掉这一份（同那一格里的叉），卡片收起。"""
        self._drop_entry(entry)
        self._tray.remove(entry.key)
        self._sync_tray_folder()
        self._drop_card(card)
        entry.card = None

    @staticmethod
    def _drop_card(card) -> None:
        if card is None:
            return
        try:
            card.setParent(None)
            card.deleteLater()
        except RuntimeError:
            pass

    def _remember_file_in(self, session, result, path: str, card=None) -> list:
        """这份文件在本会话里拿到了 file_id：记下来，下一轮发给对话服务当缺省（2026-09-23）。记在**放文件时**那个会话名下
        （传的这几秒里人可能换了会话，2026-10-04 复核）。回记下的 [(文件编号, 名字)]（压缩包是里面每一份；没记回 []）。

        只记**拿到编号的**（登记成了、或解析入库成了）；取消的、导入失败的没有编号，
        模型也读不了它。同一份放两次只记一次，但挪到最后——「刚放进来的」按最近那次算。

        `card`：那张文件卡片。PDF 在卡片上选了页（2026-10-24）就连那几页一起记，并在卡片上记下
        (会话, 文件编号)——之后人在卡片上再改选页，名单里这一条跟着改（`_on_card_pages`）。"""
        if session is None or not getattr(result, "ok", False):
            return []
        fid = getattr(result, "file_id", None)
        if not fid:
            return []
        from bll.widgets.chat_text import remember_row

        many = list(getattr(result, "file_ids", None) or [])
        if len(many) > 1:
            # 压缩包拆开解析入库的（2026-11-18，`importer._import_archive`）：里面每一份都记进这个对话
            names = list(getattr(result, "file_names", None) or [])
            sends = self._session_sends.get(session, 0)
            role = self._file_roles.pop((session, path), "")
            got = []
            for i, one in enumerate(many):
                shown = names[i] if i < len(names) else Path(path).name
                remember_row(self._files_of(session), int(one), shown, sends, {}, role=role)
                got.append((int(one), shown))
            self._save_files(session)
            self._card_got(card, got)
            return got

        remember_row(self._files_of(session), int(fid), Path(path).name,
                     self._session_sends.get(session, 0), self._card_page_pick(card),
                     role=self._file_roles.pop((session, path), ""))
        self._save_files(session)
        if card is not None:
            try:
                card.registered = (session, int(fid))
            except (AttributeError, RuntimeError, TypeError):
                pass
        self._card_got(card, [(int(fid), Path(path).name)])
        return [(int(fid), Path(path).name)]

    @staticmethod
    def _card_got(card, got: list) -> None:
        """在卡片上记下这一份拿到的编号与名字（压缩包是里面每一份）：那一批「新建文件夹放入」按它放。卡片没了就算了。"""
        if card is None:
            return
        try:
            card.files_got = list(got)
        except (AttributeError, RuntimeError, TypeError):
            pass

    @staticmethod
    def _card_page_pick(card) -> dict:
        """卡片上选了哪几页：{"pages": [从 0 数], "page_total": N}；没选、不是 PDF、卡片没了都是 {}。
        「核对项」勾过（2026-11-04）再多一格 `check`。"""
        get = getattr(card, "pages", None)
        if card is None or not callable(get):
            return {}
        out: dict = {}
        try:
            pages = get()
            total = int(getattr(card, "page_total", 0) or 0)
            if pages:
                out.update({"pages": list(pages), "page_total": total})
            check = getattr(card, "check_pick", None)
            check = check() if callable(check) else None
            if check:
                out["check"] = dict(check)
        except (RuntimeError, TypeError, ValueError):
            return {}
        return out

    def _on_card_pages(self, card) -> None:
        """卡片上的选页改了（2026-10-24）。已经放进对话（拿到编号）的那一份，名单里那一条跟着改，下一句起照新选的读；
        还在排着、还在传的不用管——登记成了那一下照卡片上此刻选的记。"""
        reg = getattr(card, "registered", None)
        if not reg:
            return
        session, fid = reg
        rows = self._files_of(session)
        hit = False
        for r in rows:
            if r.get("file_id") == fid:
                r.pop("pages", None)
                r.pop("page_total", None)
                r.pop("check", None)
                r.update(self._card_page_pick(card))
                hit = True
        if hit:
            self._save_files(session)

    def context_files(self) -> list[dict]:
        """本会话里用户放进对话、已有 file_id 的文件，**新的在前**（每轮随消息发给对话服务）。
        每份带 `batch`：最近那一批为真，工具不传编号时只用它们（判据在 `bll/widgets/chat_text.context_rows`）。"""
        from bll.widgets.chat_text import context_rows

        if self._session_id is None:
            return []
        return context_rows(self._files_of(self._session_id))

    def _files_of(self, session) -> list:
        """这个会话的文件名单（内存里没有就先从本机那份读回来）。"""
        if session not in self._session_files:
            files, sends = [], 0
            if session is not None:
                from bll.ai import session_files

                files, sends = session_files.load(session)
            self._session_files[session] = files
            self._session_sends[session] = max(sends, self._session_sends.get(session, 0))
        return self._session_files[session]

    def _save_files(self, session) -> None:
        if session is None:
            return
        from bll.ai import session_files

        session_files.save(session, self._session_files.get(session, []),
                           self._session_sends.get(session, 0))

    # ---------------- 常用工具栏（2026-11-01，见文件头） ----------------

    def _toggle_tools(self) -> None:
        """「常用工具」：开合输入框上面那一条（露着就勾上）。岗位用不了常用工具栏的（2026-11-02）什么都不开。"""
        if not getattr(self, "_tools_allowed", True):
            self._tools_bar.hide()
            self._tools_btn.setChecked(False)
            return
        shown = self._tools_bar.isHidden()
        self._tools_bar.setVisible(shown)
        self._tools_btn.setChecked(shown)

    def on_identity_changed(self) -> None:
        """换了账号 / 刷了令牌（壳层 `refresh_identity` 逐页转调）：看不看得见 AI 规则、岗位用得了哪几样可能变了；
        换了人（含登出）就把上一个人的对话从这一页上清掉、按现在这个人重列（`_sync_owner`）。"""
        self._sync_rule_entries()
        self._apply_features()
        self._sync_owner()

    def _sync_owner(self) -> None:
        """对话按人分（2026-12-08 用户：「ai会话历史……没有做到用户之间隔离，需要马上做」，`bll/ai/chat_owner`）。

        设置页每次露面都会转调一次，所以先比「这一页是按谁列的」：一样就什么都不做。换了人（登录了另一个账号、登出了）：
        - 上一个人的那一轮还在答：请它停（停下之前分片照旧往上一个人的对话里写，库里那份是他的），停下了再清；
        - 别的时候当场清：消息区、对话列表、输入框、挂起的确认卡、这一页记着的文件名单全清掉；服务也扔掉，
          这一页露着就按现在这个人当场重列，没露着等下一次露面再列（不在登录那一刻替人建空对话）。"""
        from bll.ai import chat_owner

        if self._owner_key is None:
            return                              # 这一页还没列过对话：露面时（`_init_service`）按现在这个人列
        key = chat_owner.scope_key()
        if key == self._owner_key:
            return
        self._owner_key = key
        if self._worker is not None:
            self._owner_switch_pending = True
            self._resume_request = None
            self._stop()
            return
        self._switch_owner()

    def _switch_owner(self) -> None:
        """清掉上一个人留在这一页上的一切（见 `_sync_owner`）。"""
        self._session_id = None
        self._suspended = None
        self._resume_request = None
        self._last_confirm_card = None
        self._current_block = None
        for rows in self._tray_items.values():       # 上一个人挂着没发的文件：藏着的卡片一起扔掉
            for e in rows:
                if not e.sent:
                    self._drop_card(e.card)
                    e.card = None
        for book in (self._session_files, self._session_sends, self._imports_in_flight,
                     self._held_send, self._file_roles, self._form_cards, self._tray_items):
            book.clear()
        self._tray.clear()
        self._clear_messages()
        self._session_list.clear()
        self._input.clear()
        self._hint.setText("")
        self._service = None
        if self.isVisible():
            self._init_service()

    # ---- 按岗位开门关门（2026-11-02，`bll/auth/features`） ----

    @staticmethod
    def _files_allowed() -> bool:
        """这个岗位能不能往对话里放文件（`chat.files`）。"""
        from bll.auth import features

        return features.allowed("chat.files")

    def _say_files_refused(self) -> None:
        from bll.auth import features

        self._add(NoticeLine(features.hidden_said("chat.files") + "。", "warn"))
        self._scroll_to_bottom()

    def _apply_features(self) -> None:
        """用不了的那几样根本不摆（用户「用户的界面上根本就不显示此功能相应的选项和界面」）：`chat.files` → 加号不摆、
        拖到框上 / 粘进来的文件不收；`chat.modes` → 「模式切换」不摆；`chat.tools` → 「常用工具」不摆、那一条收起。
        建页跑一次、换账号再跑。"""
        from bll.auth import features

        files_ok = features.allowed("chat.files")
        self._file_btn.setVisible(files_ok)
        self._input.set_takes_files(files_ok)
        # 「收入文件夹」跟着资源页「导入资料」那一把（同首页会话框那一颗，2026-12-14）
        self._tray.set_folder_allowed(files_ok and features.allowed("orders.import"))
        self._modes_allowed = features.allowed("chat.modes")
        busy = not self._stop_btn.isHidden()        # 回答的时候「模式切换」本来就让位给转圈（`_set_busy`）
        self._mode_btn.setVisible(self._modes_allowed and not busy)
        self._tools_allowed = features.allowed("chat.tools")
        self._tools_btn.setVisible(self._tools_allowed)
        if not self._tools_allowed:
            self._tools_bar.hide()
            self._tools_btn.setChecked(False)

    def _sync_rule_entries(self) -> None:
        """看不到 AI 规则的人（2026-11-01 权限管理）：常用工具栏里「优化转换规则」不摆。进门与换账号时各摆一次。"""
        from bll.auth import limits

        btn = self._tools_bar.button("rule_optimize") if getattr(self, "_tools_bar", None) is not None else None
        if btn is not None:
            try:
                btn.setVisible(limits.can_view_rules())
            except Exception:  # noqa: BLE001 - 判不出来就照旧摆着
                btn.setVisible(True)
        # 「知识库引导」（2026-11-22）：看不到公司知识库、岗位用不了知识库的人不摆（`work_modes.kb_guide_allowed`）
        guide = self._tools_bar.button("kb_guide") if getattr(self, "_tools_bar", None) is not None else None
        if guide is not None:
            try:
                from bll.ai import work_modes

                guide.setVisible(work_modes.kb_guide_allowed())
            except Exception:  # noqa: BLE001
                guide.setVisible(True)
        # 「知识库维护」（2026-11-24）：判据 `work_modes.kb_maintain_allowed`
        maintain = self._tools_bar.button("kb_maintain") if getattr(self, "_tools_bar", None) is not None else None
        if maintain is not None:
            try:
                from bll.ai import work_modes

                maintain.setVisible(work_modes.kb_maintain_allowed())
            except Exception:  # noqa: BLE001
                maintain.setVisible(True)
        # 「价目表维护」（2026-12-06）：判据 `work_modes.price_maintain_allowed`（要「维护价格」）；判不出按没有
        price = self._tools_bar.button("price_maintain") if getattr(self, "_tools_bar", None) is not None else None
        if price is not None:
            try:
                from bll.ai import work_modes

                price.setVisible(bool(work_modes.price_maintain_allowed()))
            except Exception:  # noqa: BLE001
                price.setVisible(False)
        # 「创建助手」（2026-12-15）：判据 `work_modes.agent_build_allowed`；判不出按没有
        build = self._tools_bar.button("agent_build") if getattr(self, "_tools_bar", None) is not None else None
        if build is not None:
            try:
                from bll.ai import work_modes

                build.setVisible(bool(work_modes.agent_build_allowed()))
            except Exception:  # noqa: BLE001
                build.setVisible(False)

    def use_tool(self, key: str) -> str:
        """点了常用工具栏里的一样：先收起那一条，再做那一样。返回中文一句话（空串 = 窗开着、由人接着填）。"""
        self._tools_bar.hide()
        self._tools_btn.setChecked(False)
        if key == "rule_optimize":
            return self._open_rule_optimize()
        if key == "kb_guide":
            return self.start_kb_guide()
        if key == "kb_maintain":
            return self.start_kb_maintain()
        if key == "price_maintain":
            return self.start_price_maintain()
        if key == "agent_build":
            return self.start_agent_build()
        return ""

    def start_agent_build(self) -> str:
        """「创建助手」（2026-12-15；「模式切换」里「创建助手…」、常用工具栏那一样、启用卡）：开一个「创建助手」模式的新对话，
        替人发出头一句（`work_modes.AGENT_BUILD_OPENING`）——明言AI 一次问一件事、带着把他的一件活建成助手。
        返回空串 = 发出去了，否则是为什么没开始（同时写在底下那行提示里）。"""
        from bll.ai import work_modes

        why = work_modes.agent_build_refusal()
        if why:
            return self._refuse(why)
        if self._service is None:
            self._init_service()
        if self._service is None:
            return self._refuse(self._hint.text() or "打不开数据库，没开始建助手。")
        why = self._busy_refusal("没开始建助手")
        if why:
            return why
        if self._input.toPlainText().strip():
            self._input.setFocus()
            return self._refuse("对话框里还有你没发的半句，没开始建助手。")
        try:
            sid = self._service.create_session(mode=work_modes.AGENT_BUILD)
            self._service.rename_session(sid, work_modes.kb_guide_session_title())
        except OSError as exc:
            return self._refuse(f"打不开数据库，没开始建助手：{errtext.said(exc)}")
        self._session_titled = True
        self._reload_sessions(select_id=sid)
        if self._session_id != sid:
            return self._refuse("新对话没打开，没开始建助手。")
        self._input.setPlainText(work_modes.AGENT_BUILD_OPENING)
        self._send()
        return ""

    def start_kb_maintain(self) -> str:
        """「知识库维护」（2026-11-24；知识库页的「AI 维护」、常用工具栏那一样）：开一个「知识库维护」模式的新对话，
        **不替人发话**、光标放进对话框——他是来改东西的，先听他说要干什么。同一个对话历史、同一份模型路由。
        返回空串 = 开好了，否则是为什么没开始（同时写在底下那行提示里）。"""
        from bll.ai import work_modes

        return self._start_quiet_mode(work_modes.KB_MAINTAIN, work_modes.kb_maintain_refusal(), "知识库维护")

    def start_price_maintain(self) -> str:
        """「价目表维护」（2026-12-06；报价页「价目表」那一段的「AI 维护」、常用工具栏那一样）：开一个「价目表维护」
        模式的新对话，同样不替人发话、光标放进对话框。返回空串 = 开好了，否则是为什么没开始。"""
        from bll.ai import work_modes

        return self._start_quiet_mode(work_modes.PRICE_MAINTAIN, work_modes.price_maintain_refusal(), "价目表维护")

    def _start_quiet_mode(self, mode: str, why: str, what: str) -> str:
        """两个「维护」模式共用的开法：开一个 `mode` 的新对话（对话名 = 当天日期）、不替人发话、光标放进对话框。
        `why` 是这个人用不了时的那一句（空 = 用得了）；`what` 是这件事的名字，拼进「没开始 X」那几句里。"""
        from bll.ai import work_modes

        if why:
            return self._refuse(why)
        if self._service is None:
            self._init_service()
        if self._service is None:
            return self._refuse(self._hint.text() or f"打不开数据库，没开始{what}。")
        why = self._busy_refusal(f"没开始{what}")
        if why:
            return why
        if self._input.toPlainText().strip():
            self._input.setFocus()
            return self._refuse(f"对话框里还有你没发的半句，没开始{what}。")
        try:
            sid = self._service.create_session(mode=mode)
            self._service.rename_session(sid, work_modes.kb_guide_session_title())
        except OSError as exc:
            return self._refuse(f"打不开数据库，没开始{what}：{errtext.said(exc)}")
        self._session_titled = True
        self._reload_sessions(select_id=sid)
        if self._session_id != sid:
            return self._refuse(f"新对话没打开，没开始{what}。")
        self._input.setFocus()
        return ""

    def start_kb_guide(self) -> str:
        """「知识库引导」（2026-11-22；常用工具栏那一样、知识库页的「引导录入」）：开一个「知识库引导」模式的新对话，
        替人发出头一句（`work_modes.KB_GUIDE_OPENING`）——明言AI 先看知识库现在有什么、还缺什么，再一类一类问。
        返回空串 = 发出去了，否则是为什么没开始（同时写在底下那行提示里）。"""
        from bll.ai import work_modes

        why = work_modes.kb_guide_refusal()
        if why:
            return self._refuse(why)
        if self._service is None:
            self._init_service()
        if self._service is None:
            return self._refuse(self._hint.text() or "打不开数据库，没开始引导。")
        why = self._busy_refusal("没开始引导")
        if why:
            return why
        if self._input.toPlainText().strip():
            self._input.setFocus()
            return self._refuse("对话框里还有你没发的半句，没开始引导。")
        try:
            sid = self._service.create_session(mode=work_modes.KB_GUIDE)
            self._service.rename_session(sid, work_modes.kb_guide_session_title())
        except OSError as exc:
            return self._refuse(f"打不开数据库，没开始引导：{errtext.said(exc)}")
        self._session_titled = True
        self._reload_sessions(select_id=sid)
        if self._session_id != sid:
            return self._refuse("新对话没打开，没开始引导。")
        self._input.setPlainText(work_modes.KB_GUIDE_OPENING)
        self._send()
        return ""

    def _rule_optimize_dialog(self):
        """「优化转换规则」那扇窗（建出来、不弹；`tools/win7_dialog_sweep.py` 也从这里拿）。"""
        from ui.widgets.rule_optimize_dialog import RuleOptimizeDialog

        return RuleOptimizeDialog(self, layouts=self._last_optimize_layouts(), fetch_library=self._fetch_library_files)

    def _open_rule_optimize(self) -> str:
        """弹「优化转换规则」那扇窗，点「开始优化」就照它开干（`start_rule_optimize`）。"""
        from bll.auth import limits

        if not limits.can_view_rules():
            # 看不到 AI 规则的人（2026-11-01 权限管理）：常用工具栏里那一样已经藏了，代码硬调到这里也照实说一句
            return limits.VIEW_HIDDEN_SAID[limits.RULES_HIDDEN] + "。"
        why = self._busy_refusal("没开始优化")
        if why:
            return why
        if not self._exec_dialogs:
            return ""
        dlg = self._rule_optimize_dialog()
        try:
            if dlg.exec() != dlg.DialogCode.Accepted:
                return ""
            values = dlg.values()
        finally:
            dlg.deleteLater()
        return self.start_rule_optimize(values)

    def _last_optimize_layouts(self) -> str:
        """「改哪几类规则」一开始勾哪几类：这个程序里上一次点「开始优化」时勾的，没有就加工承揽合同。"""
        return str(getattr(self, "_optimize_layouts", "") or "contract")

    def _fetch_library_files(self, rows, done) -> str:
        """「优化转换规则」那扇窗里拖进来的库里的文件：按编号在后台取回本机（只在云上的先下载），
        回来交给 `done([(路径, 原名, 编号), …], 没取回来的那一句)`。返回中文一句话（空串 = 已经交给后台）。"""
        from activity import upload_tasks
        from bll.store import blobs

        picked = []
        for r in rows or ():
            try:
                picked.append((int(r["id"]), str(r.get("name") or "")))
            except (KeyError, TypeError, ValueError):
                continue
        if not picked:
            return ""

        def job(conn, _report):
            got, notes = [], []
            for fid, name in picked:
                path, note = blobs.materialize(conn, {"id": fid})
                if path:
                    got.append((path, name or Path(path).name, fid))
                elif note:
                    notes.append(f"「{name or fid}」{note}")
            return got, "；".join(notes), False

        def on_done(got, said, _flag):
            done(got if isinstance(got, list) else [], said)

        upload_tasks.run_task(self, job, label="正在取回文件", on_done=on_done, transfer=False)
        return ""

    def start_rule_optimize(self, values: dict) -> str:
        """「开始优化」（2026-11-01）：开一个「总结规则」模式的新对话、记下任务（改哪几类、临时信息）、文件按角色记进去、
        替人发出那一句（文件传完才发）。`values` 是那扇窗交出来的（`RuleOptimizeDialog.values()`）。
        返回空串 = 发出去了（或排着等文件传完），否则是为什么没开始（同时写在底下那行提示里）。"""
        from bll.ai import work_modes
        from bll.rules import optimize
        from bll.widgets.chat_text import remember_row

        human = [e for e in (values or {}).get("human") or [] if isinstance(e, dict)]
        inputs = [e for e in (values or {}).get("inputs") or [] if isinstance(e, dict)]
        notes = str((values or {}).get("notes") or "").strip()
        if not human:
            return self._refuse(optimize.NO_HUMAN)
        if not inputs and not notes:
            return self._refuse(optimize.NO_INPUT)
        if self._service is None:
            self._init_service()
        if self._service is None:
            return self._refuse(self._hint.text() or "打不开数据库，没开始优化。")
        why = self._busy_refusal("没开始优化")
        if why:
            return why
        if self._input.toPlainText().strip():
            self._input.setFocus()
            return self._refuse("对话框里还有你没发的半句，没开始优化。")
        task = optimize.make((values or {}).get("layouts") or "contract", notes)
        try:
            sid = self._service.create_session(mode=work_modes.RULE_LEARN)
            self._service.rename_session(sid, optimize.session_title(task))
        except OSError as exc:
            return self._refuse(f"打不开数据库，没开始优化：{errtext.said(exc)}")
        self._optimize_layouts = task.layouts
        optimize.save(sid, task)
        text = optimize.request_text(task, [str(e.get("name") or "") for e in human],
                                     [str(e.get("name") or "") for e in inputs])
        try:
            # 任务（2026-11-08 agent 层）：现在就建、带着改哪几类与临时信息，存公司库——换一台电脑接着跑也认得
            self._service.start_task(sid, work_modes.RULE_LEARN, title=optimize.session_title(task), goal=text,
                                     state={"optimize": task.to_dict()})
        except OSError as exc:
            import sys

            print(f"[chat] 优化任务没存进库（照本机那份跑）: {exc!r}", file=sys.stderr, flush=True)
        self._session_titled = True
        self._reload_sessions(select_id=sid)
        if self._session_id != sid:
            return self._refuse("新对话没打开，没开始优化。")
        rows = self._files_of(sid)
        local: list[str] = []
        for role, entries in ((optimize.ROLE_HUMAN, human), (optimize.ROLE_INPUT, inputs)):
            for e in entries:
                if e.get("file_id"):
                    # 库里的文件：已经有编号，直接记（同对话页收库里的文件，不再登记一遍）
                    remember_row(rows, int(e["file_id"]), str(e.get("name") or ""), 0, role=role)
                elif e.get("path"):
                    self._file_roles[(sid, str(e["path"]))] = role
                    local.append(str(e["path"]))
        self._save_files(sid)
        if local:
            self.offer_files(local)
        self._input.setPlainText(text)
        self._send()
        return ""

    def _pick_from_disk(self) -> None:
        """「文件」按钮：从电脑上当场选文件放进对话（2026-09-15，替掉翻已链接文件夹那条）。"""
        from PySide6.QtWidgets import QFileDialog

        if not self._exec_dialogs:
            return
        paths, _ = QFileDialog.getOpenFileNames(self, "选择要放进对话的文件", "")
        if paths:
            self.offer_files(paths)

    def _queue_register(self, entry: _TrayEntry) -> None:
        """排进「放进对话」那一列（界面线程）：这个会话算一份在传的（发消息时等它），轮到了再登记上云。"""
        entry.flight = entry.session
        self._imports_in_flight[entry.flight] = self._imports_in_flight.get(entry.flight, 0) + 1
        self._register_queue.append(entry)
        self._next_register()

    def _set_entry_status(self, entry: _TrayEntry, text: str) -> None:
        """一份到哪了 / 结果：那一格里那一块（还挂着、又是眼前这个会话的）与消息列里那张卡片（发出去了）都写上。"""
        if not entry.sent and entry.session == self._session_id:
            self._tray.set_status(entry.key, text)
        if entry.card is not None:
            try:
                entry.card.set_status(text)
            except RuntimeError:                     # 卡片随会话切换被删了：照样放，编号记在放的那个会话名下
                entry.card = None

    def _next_register(self) -> None:
        """眼下没在放、列里还有：放下一份（界面线程）。

        2026-09-27 #13b：登记 + 上云跑在 `activity/upload_tasks.UploadTask`（后台线程）上，字节进度交给底栏的进度圈；
        跑完 `_after_file_import` 收尾（卡片写结果 / 记编号 / 通知阶段条）。2026-12-13 起不要人点、一份接一份（见 `offer_files`）。
        正在退出时排着的不再起：退出那一步等的是它当时手上那几条线程。"""
        if self._register_busy or not self._register_queue:
            return
        from activity import upload_tasks
        from bll import use_log
        from bll.sources import importer
        from bll.widgets import chat_text

        if _quitting():
            for e in self._register_queue:
                self._imports_in_flight[e.flight] = max(0, self._imports_in_flight.get(e.flight, 0) - 1)
            self._register_queue.clear()
            return
        entry = self._register_queue.pop(0)
        self._register_busy = True
        entry.state = "running"
        self._set_entry_status(entry, chat_text.DROP_RUNNING)
        use_log.record("import", where=self.page_title, files=1)
        path, name = entry.path, entry.name

        def job(conn, report):
            fn = importer.import_file            # 调用那一刻才取，用例 monkeypatch 得进来
            kwargs = {"parse": False, "order_id": None}
            kwargs.update(upload_tasks.progress_kwargs(fn, report, name))
            result = fn(conn, path, **kwargs)
            # `import_said` 只看 conn 与 result、不碰控件，在工作线程上拼那句话是安全的
            said = chat_text.import_said(conn, result, "register", None, "")
            return result, said, bool(getattr(result, "ok", False))

        def on_done(result, said, _ok):
            self._register_busy = False
            self._imports_in_flight[entry.flight] = max(0, self._imports_in_flight.get(entry.flight, 0) - 1)
            # 没跑成时 `result` 是 `[]`（`run_task` 的口径）——只把原因写上卡片
            self._after_file_import(entry, result if not isinstance(result, list) else None, said)
            self._batch_settled(entry.bar)
            self._sync_tray_folder()
            if entry.session is not None:
                self._release_held_send(entry.session)
            self._next_register()

        try:
            upload_tasks.run_task(self, job, label="正在放进对话", on_done=on_done)
        except Exception:
            # 起都没起来：别让「正在放」一直挂着，后面排着的从此一份都不放
            self._register_busy = False
            entry.state = "failed"
            self._imports_in_flight[entry.flight] = max(0, self._imports_in_flight.get(entry.flight, 0) - 1)
            raise

    def _batch_settled(self, bar) -> None:
        """发出去那一批放完一份：都放完了、有拿到编号的，「收入文件夹」点得动；一份都没拿到编号（或都拿掉了）就收起那一行。"""
        if bar is None:
            return
        try:
            entries = [e for e in getattr(bar, "entries", ()) if not e.removed]
            if any(e.busy() for e in entries):
                return
            if any(e.got for e in entries):
                bar.set_ready(True)
            else:
                bar.hide()
        except RuntimeError:                         # 那一行随会话切换被删了
            pass

    def _after_file_import(self, entry: _TrayEntry, result, said: str) -> None:
        """放进对话这份文件跑完的收尾（界面线程）。`result` 为 None = 没跑成（`said` 是中文原因）。

        编号记在放进来时那个会话名下（`entry.session`）——人在传的这几秒里换了会话，不许把 A 会话的文件摆进 B（2026-10-04 复核）；
        放进来时还没有会话的，眼下有了就认眼下这个，还没有就先留着（`pending`，`_render_tray` 一有会话就记）。
        传的时候人点了叉（`removed`）：一样都不记。
        """
        entry.said = str(said or "")
        ok = result is not None and bool(getattr(result, "ok", False))
        entry.state = "done" if ok else "failed"
        if entry.removed:
            return
        # 放成了那一块上不再写字（块在就是放好了）；没放成写原因。消息列里的卡片照旧写结果
        if not entry.sent and entry.session == self._session_id:
            self._tray.set_status(entry.key, "" if ok else entry.said)
        if entry.card is not None:
            try:
                entry.card.set_result(entry.said)
            except RuntimeError:
                entry.card = None
        if result is None:
            self._scroll_to_bottom()
            return
        session = entry.session
        if session is None and self._session_id is not None:
            # 按键时还没有会话（新会话第一句之前）：照老规矩认当下这个
            session = entry.session = self._session_id
            self._tray_items.setdefault(session, []).append(entry)
            rows = self._tray_items.get(None, [])
            if entry in rows:
                rows.remove(entry)
        if session is None:
            entry.pending = result
        else:
            entry.got = self._remember_file_in(session, result, entry.path, card=entry.card)
        # 登记了一份文件，阶段完成度可能变（接单那步就是看有没有单据）
        self.notify_stage_changed()
        # 解析入库之后的自动核对 → 报价试算（v0.4 第 4 条）随卡片上「解析入库…」一起撤了（2026-12-13，见 `offer_files`）：
        # 放进来的只登记、不解析，没有新数据可核
        self._scroll_to_bottom()

    def _release_held_send(self, session) -> None:
        """等文件传完再发的那一句：这个会话里的文件都传完了（成没成都算完、拿掉的不等）就发出去。
        人这时换到了别的会话就不发（那一句已经上过屏、没有回答，人回来看得到）。"""
        if self._tray_busy(session):
            return
        text = self._held_send.pop(session, None)
        if text is None or session != self._session_id:
            return
        self._set_busy(False)
        self._busy_hint.setText("")
        self._dispatch(text)

    # ---------------- 可填写表单（用户反馈第 4 条）----------------

    # ---------------- AI 操作界面 ----------------

    def _on_ui_action(self, payload: dict) -> None:
        """AI 请求操作界面。**本方法恒在主线程执行**（Qt 跨线程信号自动排队）。

        流程：翻译动作 → 发 navigate 让壳层跳转 → 壳层回一句中文结果 →
        回灌给模型。动作干不了时如实回灌，不静默跳到别处装作成功（铁律 3）。
        """
        from activity.ui_actions import resolve

        self._flush_chunks()
        self._capture_state()
        action = str(payload.get("action") or "")
        page, params, problem = resolve(action, payload.get("arguments") or {})

        if problem:
            self._resume_with(problem)
            return

        # navigate 是「请求」不是「命令」：壳层执行完把中文结果回给我们。
        # 没接壳层时（单页测试）拿不到结果，如实说，不编。
        said = self.request_navigate(page, params)
        self._resume_with(said or f"已请求打开「{page}」页，但没拿到执行结果。")

    def request_navigate(self, page: str, params: dict) -> str:
        """请壳层跳转并**要一句中文结果回来**。

        `navigate` 是无返回值的信号，所以这里用一个可被壳层覆写的回调位：
        MainWindow 建页时把 `navigate_handler` 挂上，拿不到就退回信号（结果为空）。
        """
        handler = getattr(self, "navigate_handler", None)
        if callable(handler):
            return str(handler(page, params) or "")
        self.navigate.emit(page, params)
        return ""

    def _resume_with(self, result: str) -> None:
        """把界面动作的执行结果回灌给模型，本轮接着往下走。"""
        state = self._suspended
        self._suspended = None
        if self._service is None:
            return
        if state is None:
            # 拿不到这一轮的上下文就没法接着说下去。**如实说**，不静默吞掉
            # ——这正是 2026-08-29 之前那个「跳完页 AI 就再也不回话」的样子。
            self._add(NoticeLine("界面动作已执行，但这一轮的上下文丢了，AI 没法接着说。",
                                 kind="error"))
            self._scroll_to_bottom()
            return
        self._enqueue_resume(state, True, result)

    # ---------------- 挂起与回灌的时序 ----------------

    def _capture_state(self) -> None:
        """挂起事件到达时，把 worker 身上的这一轮上下文收下来。

        为什么不等 `finished`（2026-08-29 修的 bug）：`ui_action` 与
        `confirm_required` 都是 worker **还在跑**的时候发的，Qt 队列里排在
        `finished` 前面。等 finished 再存 state，回灌那一步就永远拿不到。
        """
        worker = self._worker
        state = getattr(worker, "state", None) if worker is not None else None
        if state is not None:
            self._suspended = state

    def _enqueue_resume(self, state: TurnState, approved: bool,
                        result: str | None, skip=()) -> None:
        """请求回灌。worker 还在跑就排队，等它收尾了再起——**不能当场换 worker**：
        旧 worker 的 `finished` 随后会到，会把刚建的新 worker 一并清掉。
        """
        if self._service is None:
            return
        if self._worker is not None:
            self._resume_request = (state, approved, result, tuple(skip or ()))
            return
        self._start_resume(state, approved, result, skip)

    def _start_resume(self, state: TurnState, approved: bool,
                      result: str | None, skip=()) -> None:
        if self._service is None:
            return
        self._current_block = None
        # 点卡 / 界面动作做完这一刻的屏幕（2026-12-12）：在界面线程上现拼，跟着回程交给对话服务——`screen_read`
        # 读到的是此刻的样子（`open_page` 之后换了页也看得到）。拼不出是空，照用这一轮开头那一份
        env = self.env_snapshot()
        worker = ChatResumeWorker(self._service, state, approved, self, result=result, skip=skip, env=env or None)
        self._wire_worker(worker)
        self._worker = worker
        self._set_busy(True)
        worker.start()

    def _on_notice(self, message: str) -> None:
        """流内旁白（如提示词文件丢了）。**不动 busy 状态、不碰当前气泡**——
        它不是终局事件，只是插在流里的一行提醒。"""
        self._flush_chunks()
        self._add(NoticeLine(message, kind="warn"))

    def _on_done(self, final: str) -> None:
        self._flush_timer.stop()
        self._flush_chunks()
        self._log_turn()
        block = self._ensure_block()
        # 一律换成净化后的 `final`（2026-10-12）：原先只在气泡空着时才换，流式答完屏上留的是**没净化的**那份
        # （存库的是净化的，重开会话才变），「（已停止）」那一行也从来没上过屏。换成 final 之后由
        # `MessageBlock._render` 把回答里的网址做成能点开的链接（联网查的来源）。
        block.set_text(final)
        block.set_streaming(False)
        self._scroll_to_bottom()
        # 眼睛的心情（2026-11-02）：答完了笑一下，人按停的难过一下；出错那条路不走这儿（`_on_error` 报 alert）
        stopped = bool(getattr(self, "_stop_asked", False))
        self._stop_asked = False
        self._sync_eye("stopped" if stopped else "answered")

    def _log_turn(self) -> None:
        """一轮答完：记一笔「让 AI 做了哪几类事」进本机使用记录（只记工具的中文名，不记原话与回答）。"""
        from bll import use_log

        used = list(getattr(self, "_turn_used", None) or [])
        self._turn_used = []
        zh = [ToolStrip._NAME_ZH.get(n, "") for n in used if n != "open_tools"]   # noqa: SLF001
        use_log.record("chat", tools=[z for z in zh if z])

    def _on_error(self, message: str) -> None:
        self._flush_timer.stop()
        self._flush_chunks()
        self._sync_eye("alert")
        self._discard_empty_block()
        self._add(NoticeLine(message, kind="error"))

    def _on_worker_finished(self) -> None:
        sender = self.sender()
        if sender is not None and self._worker is not None and sender is not self._worker:
            return          # 迟到的旧 worker 收尾信号，不许动当前这个
        worker = self._worker if sender is None else sender
        self._worker = None
        self._release_stop_hook(worker)
        if self._current_block is not None:
            self._current_block.set_streaming(False)

        if self._owner_switch_pending:
            # 答的时候换了人（2026-12-08，`_sync_owner`）：这一轮停下了，上一个人的东西这时才清；挂起的确认、
            # 等着接着答的那一下都不要
            self._owner_switch_pending = False
            self._resume_request = None
            self._suspended = None
            self._set_busy(False)
            self._switch_owner()
            return

        pending = self._resume_request
        self._resume_request = None
        if pending is not None:
            self._start_resume(*pending)
            return

        state = getattr(worker, "state", None) if worker is not None else None
        if state is not None and state.awaiting:
            # 挂起等确认：不解锁发送（避免并发轮次搅乱确认队列）
            self._set_busy(False, keep_hint=True)
            return
        # 正常收尾：这一轮结束了，挂起上下文必须清掉，
        # 否则下一次跳转会拿上一轮的旧 state 去回灌。
        self._suspended = None
        self._set_busy(False)

    def _release_stop_hook(self, worker) -> None:
        """服务上的「停没停」查询还指着这个跑完的 worker 就摘掉（2026-10-04，F6-9）。

        `_BaseChatWorker` 建的时候把自己的 `isInterruptionRequested` 挂到服务上；不摘的话那个绑定方法
        攥着最后一个 worker 的包装和它身上的整轮上下文一直不放。已经换成下一个 worker 的不动。"""
        service = self._service
        hook = getattr(service, "_should_stop", None) if service is not None else None
        if hook is not None and worker is not None and getattr(hook, "__self__", None) is worker:
            service._should_stop = None             # noqa: SLF001

    def _set_busy(self, busy: bool, *, keep_hint: bool = False) -> None:
        self._send_btn.setVisible(not busy)
        self._stop_btn.setVisible(busy)
        # 回答的时候换不了模式：「模式切换」让出位置给转圈与「正在思考…」（见它建的地方）；
        # 岗位用不了「模式切换」的（2026-11-02）回答完也不摆
        self._mode_btn.setVisible(not busy and getattr(self, "_modes_allowed", True))
        self._input.setReadOnly(busy)
        if busy:
            self._busy_hint.setText("正在思考…")
            self._busy_spinner.start()
        else:
            self._busy_spinner.stop()
            if not keep_hint:
                self._busy_hint.setText("")
        self._sync_eye("thinking" if busy else "idle")

    def _sync_eye(self, state: str) -> None:
        """把 AI 的忙闲状态告诉眼睛（用户反馈第 3 条：互动感）。

        **走壳层注入的 `eye_state_handler`**（同 `navigate_handler`），不再 `self.window()` 去找
        （2026-09-25，P7）：对话页被眼睛的小窗整页借走时，`window()` 是那扇小窗，找不到
        `set_eye_state`——状态就这么一声不吭地停止更新了，而人正对着小窗等它回答。
        壳层没接眼睛时（单页测试）静默跳过——对话页不该依赖壳层存在。
        """
        handler = getattr(self, "eye_state_handler", None)
        if callable(handler):
            try:
                handler(state)
            except RuntimeError:
                pass                # 眼睛已经拆了（关窗时）
