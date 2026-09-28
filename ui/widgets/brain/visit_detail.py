# -*- coding: utf-8 -*-
"""「会话记录」里点开的一场：抬头、状态说明、动作行、三个页签（2026-09-25 P8a）。

逐块照 spec §5「Detail」与手机端 `pages/meeting_detail.dart`（文字对得上）。

「重新生成复盘」（2026-09-27 第二轮 S7 / P8b）
--------------------------------------------
- 动作行上多一颗「重新生成复盘」，**只在已复盘 / 复盘失败、不是笔记、录音已在云端的场摆出来**
  （判据 `can_rerun`）；点了只发 `rerun_requested`，先问一句、在线程里跑、超时怎么说都归页面。
  服务器不拦「录音超时已停」的场，但放开就会把手机上没传完的块作废，所以闸在这里（与播放同一条理由）。
- 凡是指向这颗键的话（纪要没生成、复盘失败、复盘内容缺失）**只在这颗键摆出来、而且按得动时才说**；笔记、
  只存手机的场上没有这颗键，那几句照旧指去手机上操作——不许指向一颗界面上并不存在的键（「措辞不同，指路必须一致」）。
- 页面跑重新生成的那一两分钟里调 `set_rerun_busy(True)`：键灰着、悬停说正在生成，别让人连点；失败那一块、
  「纪要没生成」那句与「复盘内容缺失」那条同时改说「正在重新生成，跑完这里会跟着更新」，不再叫人去点那颗灰着的键
  （2026-09-27 S7 三次复核 #211 / #206：原先只有按住时换说法，跑着的那一两分钟里照旧指向灰键）。
- 超时之后页面「不确定成没成」、按住那几分钟时调 `set_rerun_held(True)`（2026-09-27 复核 #2）：键照样灰着，
  悬停改说「上一次没回话、可能还在跑、过几分钟刷新」；那三处也改说这个。按住比「正在生成」优先
  （按住那几分钟里两个都举着）。两个名单进出时，摆着的这一场的复盘 / 纲要页签当场重摆（页签与滚动不动）。
- 「复盘内容缺失」那条（已复盘、服务器没给复盘）同样按这几种换（2026-09-27 复核 #127）：键摆着能点时用手机端
  原话「可以重新生成一次」；跑着、按住时改说为什么；没有那颗键（只存手机的场）时指去手机上，不说「可以重新生成」。

导入的场（mode=imported：从这台电脑上传的录音，也有手机上导入的文件与通话录音）
--------------------------------------------------------------------------------
- 这种场没有「手机上的块」：整份录音一次传上来，传完自动提交生成复盘。没提交就会停在「录音中」，
  所以「录音中」的导入场也摆「生成复盘」（云端收到录音才可点），说明条不说「录音块在手机上、要补传」
  那句，改说云端收没收到录音、下一步点哪里。
- **云端没收到录音时不说原因**（2026-09-27 第二轮 S7 复核 #8）：手机上导入的由手机在后台传，
  还在传、等网络重试都是这个样子，电脑这边分不出「还在传」与「上传中途断了」。所以那句话两条路都说
  （手机上的等它传完或点「重试上传」；从这台电脑传断了的删掉重传）。停在「录音中」的那条说明条用浅色
  不用警示色（录音超时已停的照旧用警示色：那是服务器真把它停了，复核 #120）。
- 正在从这台电脑上传的那一场（`set_uploading`）：徽章写「上传中」，说明条换成「传完会自动提交」，
  生成 / 播放 / 删除灰着，抬头的「关联客户」「本场信息」也灰着（点了页面只会回一句「还在上传」，
  复核 #38）。人按了「停止」、还没收完的那几秒（`set_uploading(..., stopping=)`，2026-09-27 复核 #210）：
  说明条改说「正在停止上传、会删掉这场，不会提交生成复盘」，那几颗灰键的悬停也改说停止，不再说「传完」。

页签
----
- 录音：复盘 / 纲要与转写 / 补充资料（已复盘或复盘失败时才有）；
- 笔记（mode=note，契约 v0.12）：笔记 / 补充资料——没有录音，就没有转写与复盘点评。
- 转写与补充资料**第一次打开那个页签时才去取**（发 `transcript_wanted` / `attachments_wanted`，
  页面在线程里取完调 `set_transcript` / `set_attachments` 交回来）；轮询刷新时不重取。
  但**人点了「重新取这一场」**（页面调 `invalidate_aux()`）、或者**同一场的状态变了**（进出失败 /
  转写中 / 已复盘：手机上重新生成了、转完了）要重取——一直摆着第一次取的空转写，就是把「列不出」
  说成「没有」（2026-09-25 第二轮复核 C24）。
- **轮询刷新时保持当前页签与滚动位置**（`set_meeting` 同一场时只重摆内容，页签不动、滚动条放回原处）。
  同一场接连摆两次（改目的 / 性质：先换上写回来的，再重取一遍）也要放得回去：新摆的子控件当场显出来
  （`_show_built`，不然重排时正文塌成空、位置被夹到 0），第二次用第一次之前记下的位置（2026-09-27 复核 #39）。

口径
----
- 服务器给的自由文本（纪要、复盘、摘要、原话、失败原因、文件名）**一律先过 `present.plain()`**，
  摆的标签一律 `Qt.TextFormat.PlainText`（`_flow` / `_label` 两个入口里设好了，别绕开它们新建 QLabel）；
- 缺值写「未提供」，不编数；
- 置灰的键都挂 tooltip 说清为什么；
- 纯界面：一切动作只发信号，由页面（`activity/meetings_activity.py`）在线程里跟服务器打交道。
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from bll.brain import present
from bll.widgets.theme import T
from ui.styles.loader import refresh_style, set_btn_role
from ui.widgets.brain.status_chip import StatusChip
from ui.widgets.brain.visit_list import (
    STOPPING_NOTE,
    STOPPING_TIP,
    UPLOADING_LABEL,
    UPLOADING_NOTE,
    UPLOADING_TIP,
    TagFlow,
    is_note,
    play_block_reason,
)
from ui.widgets.flow_label import FlowLabel
from ui.widgets.line_icons import IconButton
from ui.widgets.segmented_tabs import SegmentedTabs

# ── 这一版电脑端的说法（与手机端不同的几处，理由见文件头） ─────────────────────

#: 动作行上的字
PLAY_LABEL = "播放录音"
COPY_LABEL = "复制纪要"
FINISH_LABEL = "生成复盘"
DELETE_LABEL = "删除这场录音"
INFO_LABEL = "本场信息"
INFO_TIP = "客户、联系人、目的、对话性质、存放位置都在这里改"
PLAY_TIP = "播放录音：先把录音下载到本机，再用电脑上的播放器打开"
COPY_TIP = "复制纪要：把这场的纪要复制到剪贴板（纯文字，能直接贴进微信）"
#: 「生成复盘」的说明：一生成，手机上没传完的录音就再也传不上来了（第二轮复核 C3，点了还会再问一句）
FINISH_TIP = "让服务器转写这段录音、整理复盘，通常几分钟；先确认手机上这场的录音都传完了"
FINISH_NO_AUDIO = "云端还没有这场的录音，要在手机上补传后才能生成复盘"
DELETE_TIP = "录音原件会被真删、找不回来；转写与复盘会留着"
#: 「重新生成复盘」那颗键（2026-09-27 S7）：字、能点时的说明、页面跑着时的说明
RERUN_LABEL = "重新生成复盘"
RERUN_TIP = "会让服务器重新跑一遍 AI 复盘，大约一两分钟"
RERUN_BUSY_TIP = "正在重新生成复盘……"
#: 页面按住那几分钟（`set_rerun_held`，复核 #2）：键的悬停，与失败那一块 / 纪要没生成那句 / 复盘内容缺失那条的最后一行
#: （这时那颗键灰着，不能再说「点上面的键」）。意思与页面的 `RERUN_MAYBE_RUNNING` 一致
RERUN_HELD_TIP = "上一次重新生成服务器没回话，可能还在跑，先别再点；过几分钟点「刷新」再看"
RERUN_HELD_HINT = "上一次重新生成服务器没回话，可能还在跑；过几分钟点「刷新」看复盘有没有换新。"
#: 页面正在跑的那一两分钟（`set_rerun_busy`，复核 #211）：那三处的最后一行（键灰着，不能再说「点上面的键」）
RERUN_BUSY_HINT = "正在重新生成复盘，大约一两分钟，跑完这里会跟着更新。"
#: 复盘失败那一块的最后一行：有那颗键时指向它；笔记、只存手机的场没有那颗键，照旧指去手机上
FAILED_RERUN_HINT = "要重来，点上面的「重新生成复盘」。"
NOTE_RERUN_ON_PHONE = "笔记的重新整理这一版电脑上还没做，要重来请在手机上点「重新生成」。"
LOCAL_RERUN_ON_PHONE = "这场录音只在录音的手机上，电脑上重新生成不了，要重来请在手机上操作。"
#: 纪要没生成、又没有那颗键时（只存手机的场）：`present.MINUTES_MISSING` 指向那颗键，这里不能用它
MINUTES_MISSING_ON_PHONE = "这场还没生成纪要。" + LOCAL_RERUN_ON_PHONE
#: 「复盘内容缺失」那条的前半句（= `present.DEBRIEF_MISSING_NOTE` 去掉末尾「可以重新生成一次。」，用例钉着两边一致）。
#: 后半句按有没有那颗键、在不在跑、按没按住换（`_debrief_missing_text`，复核 #127 / #211）
DEBRIEF_MISSING_HEAD = "这条记录标记为已复盘，但服务器没有返回复盘内容，纪要与复盘点评都展示不了。"
#: 导入的场停在「录音中」/「录音超时已停」时那一条说明与「生成复盘」的悬停。
#: 云端没收到录音时**不说原因**：手机上导入的（文件、通话录音）由手机在后台传，还在传、等网络重试
#: 都是这个样子，电脑这边分不出「还在传」与「断了」（2026-09-27 复核 #8），两条路都说给人听
IMPORTED_HAS_AUDIO_TAIL = "云端已经收到录音，点上面的「生成复盘」就行。"
IMPORTED_NO_AUDIO_TAIL = ("云端还没收到录音：在手机上导入的，手机可能还在上传，等它传完（或在手机上点「重试上传」）；"
                          "从这台电脑上传、中途断了的，可以删掉这场后重新上传。")
IMPORTED_STUCK_NOTE = "这条导入的录音还停在「录音中」，没有提交生成复盘。" + IMPORTED_HAS_AUDIO_TAIL
IMPORTED_STUCK_NO_AUDIO = "这条导入的录音还停在「录音中」，" + IMPORTED_NO_AUDIO_TAIL
IMPORTED_FINISH_TIP = "把已经传上来的录音交给服务器转写、生成复盘，通常几分钟"
#: 导入的场、云端还没录音时「生成复盘」的悬停：不提状态（「录音超时已停」的场上说「还停在录音中」就自相矛盾）
IMPORTED_FINISH_NO_AUDIO = "云端还没收到这场的录音，收到后才能生成复盘"
STOPPED_CAN_FINISH = ("云端有这场的录音。先在手机上确认这场的录音都传完了，再点上面的「生成复盘」；"
                      "手机上还有没传完的，直接在手机上点「补传本机录音并生成复盘」。")
NOTE_DRAFT_NOTE = "这条笔记还没整理：要在手机上点「整理这条笔记」，AI 会起主题、提待办。"
#: 成交信号的副标：手机端写「点时间回听原话」，电脑版的时间不能点
SIGNALS_SUBTITLE = "只列这场谈到了哪些成交要件，不打分、不算概率；时间是录音里的位置，回听请点上面的「播放录音」图标。"
NOTE_TODOS_TITLE = "待办"
NOTE_TODOS_INTRO = "AI 从笔记里提的和你自己加的都在这里；勾掉的重新整理也不会弹回来。"
ALERTS_TITLE = "过程提醒"
PRECHECK_TITLE = "录单前检查"
ITEMS_TITLE = "玻璃明细"
CHAPTERS_TITLE = "本场章节"
TRANSCRIPT_TITLE = "转写全文"
NOTE_TEXT_TITLE = "笔记原文"
ATTACHMENTS_TITLE = "补充资料"
ATTACHMENTS_INTRO = "手机上传的补充资料（料单、图纸、合同、微信文字等），这里只读；要添加请在手机上传。"
ATTACHMENTS_EMPTY = "这场还没有补充资料。要添加请在手机上传。"
SUMMARY_EMPTY = "本场未生成要点"
CHILD_CALL_LINK = "查看这通电话的复盘"
BACK_TO_PARENT = "回到现场那场"
LINK_CUSTOMER = "关联客户"
BUILD_CUSTOMER = "建档并关联"
EXPAND, COLLAPSE = "展开", "收起"
OPEN_ATTACHMENT = "打开"

#: 页签（键 → 字）
TAB_LABELS = {"review": "复盘", "outline": "纲要与转写", "attachments": "补充资料", "note": "笔记"}
_MEETING_TABS = ("review", "outline", "attachments")
_NOTE_TABS = ("note", "attachments")
#: apply_params 里 tab 的各种写法 → 页签键
TAB_ALIASES = {
    "review": "review", "复盘": "review", "minutes": "review", "纪要": "review",
    "outline": "outline", "纲要与转写": "outline", "transcript": "outline", "转写": "outline",
    "纲要": "outline",
    "attachments": "attachments", "补充资料": "attachments", "files": "attachments",
    "note": "note", "笔记": "note",
}


def _get(m: Any, key: str, default: Any = None) -> Any:
    if m is None:
        return default
    if isinstance(m, dict):
        return m.get(key, default)
    return getattr(m, key, default)


def _s(v: Any) -> str:
    return str(v).strip() if isinstance(v, str) else ""


def _kind_code(v: Any) -> str:
    """对话性质的码（business / social / mixed）；概要里是字符串、全量里是对象，两种都认。"""
    if isinstance(v, str):
        return v.strip()
    return _s(_get(v, "kind"))


def is_imported(m: Any) -> bool:
    """从电脑 / 手机文件导入的录音（整份一次传上来，没有「手机上还没传完的块」）。"""
    return _s(_get(m, "mode")) == "imported"


def can_rerun(m: Any) -> bool:
    """这一场摆不摆「重新生成复盘」：已复盘或复盘失败、不是笔记、录音已在云端（不是只存手机）。
    凡是指向那颗键的话都先问这一句（见文件头）。"""
    if m is None or is_note(m) or _s(_get(m, "share_state")) == "local":
        return False
    return _s(_get(m, "status")) in ("analyzed", "failed")


def tab_keys_for(m: Any) -> Tuple[str, ...]:
    """这一场有哪几个页签：已复盘 / 复盘失败才分页签；笔记是「笔记 / 补充资料」。"""
    if m is None or _s(_get(m, "status")) not in ("analyzed", "failed"):
        return ()
    return _NOTE_TABS if is_note(m) else _MEETING_TABS


def normalize_tab(tab: Any, m: Any = None) -> str:
    """把 apply_params 里给的 tab 认成页签键；笔记上的「复盘」当「笔记」。认不出返回空串。"""
    key = TAB_ALIASES.get(_s(tab) if isinstance(tab, str) else "", "")
    if m is not None and is_note(m):
        if key in ("review", "outline"):
            key = "note"
    elif key == "note":
        key = "review"
    return key


def _flow(text: str, name: str = "visitBody", *, selectable: bool = True) -> FlowLabel:
    """一段会折行的字。一律按纯文字摆：这里摆的多半是服务器给的字（纪要、原话、文件名……），
    QLabel 缺省会把像 HTML 的字当富文本渲染（2026-09-25 复核 R3#6）。"""
    lab = FlowLabel(str(text or ""))
    lab.setObjectName(name)
    lab.setTextFormat(Qt.TextFormat.PlainText)
    if not selectable:
        lab.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
    return lab


def _label(text: str, name: str) -> QLabel:
    """一行不折的字（小标题、标签、时间）。同 `_flow`，一律按纯文字摆。"""
    lab = QLabel(str(text or ""))
    lab.setObjectName(name)
    lab.setTextFormat(Qt.TextFormat.PlainText)
    return lab


def _link(text: str, name: str = "visitLink") -> QPushButton:
    btn = QPushButton(text)
    btn.setObjectName(name)
    btn.setFlat(True)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    return btn


def _show_built(container: QWidget) -> None:
    """刚摆进 `container` 的子控件当场显出来（2026-09-27 第二轮 S7 复核 #39）。

    往一个已经显示着的父控件的布局里加子控件，Qt 是**排队**把它们显出来的；排到之前布局把它们当成
    藏着的、不算高度。先到的那一次重排就看见一个几乎空着的正文：滚动条上限塌到 0、位置被夹到 0，
    等子控件显出来上限恢复了，位置却回不去——改目的 / 性质时详情连着摆两次，滚到 300 的位置跳回顶上。
    这里照 Qt 排队那一步的判据当场显：被人明确藏起来的（`hide()` / `setVisible(False)`）一个不动。"""
    for w in container.children():
        if isinstance(w, QWidget) and w.isHidden() \
                and not w.testAttribute(Qt.WidgetAttribute.WA_WState_ExplicitShowHide):
            w.show()


def _clear_layout(layout) -> None:
    """清空一个布局。**只 hide + deleteLater，不当场删**：清空常常是由布局里某颗键的点击触发的
    （「展开」「重试」），当场删掉正在发信号的那颗键会崩。"""
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.deleteLater()
        elif item.layout() is not None:
            _clear_layout(item.layout())
            item.layout().deleteLater()


class _Bar(QFrame):
    """一条浅底说明条：tone = info（灰）/ warn（黄边）/ error（红边）/ accent（淡紫底）。"""

    def __init__(self, tone: str = "info", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("visitBar")
        self.setProperty("tone", tone)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(T.px(12), T.px(9), T.px(12), T.px(9))
        self.v.setSpacing(T.px(4))
        refresh_style(self)


class VisitDetail(QWidget):
    """一场的详情。`set_meeting(MeetingDetail)` 摆出来；同一场再调一次 = 轮询刷新（页签与滚动不动）。"""

    #: 去看另一场（回到现场那场 / 来电边界挂的那通电话）
    open_meeting = Signal(int)
    #: 「未关联客户」那一行的「关联客户」
    link_customer = Signal()
    #: 「建档并关联」，带录音里识别出的客户名
    build_customer = Signal(str)
    info_requested = Signal()
    play_requested = Signal()
    copy_minutes_requested = Signal()
    finish_requested = Signal()
    #: 「重新生成复盘」（先问一句、跑模型都归页面）
    rerun_requested = Signal()
    delete_requested = Signal()
    #: 勾 / 取消勾一条待办（卡片 id, 勾没勾）
    todo_toggled = Signal(int, bool)
    #: 第一次打开「纲要与转写」/「补充资料」时要页面去取
    transcript_wanted = Signal(int)
    attachments_wanted = Signal(int)
    attachment_open = Signal(object)
    tab_changed = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("visitDetail")
        self._m: Any = None
        #: 上一次摆的时候这一场的状态（写请求回来会就地改 `self._m.status`，不能拿 `self._m` 比）
        self._shown_status = ""
        self._tab = ""
        self._tab_keys: Tuple[str, ...] = ()
        self._tabs: Optional[SegmentedTabs] = None
        self._order_open: Optional[bool] = None
        self._tr_state = ""          # "" 没取 / loading / ok / error
        self._tr_segments: List[Any] = []
        self._tr_error = ""
        self._att_state = ""
        self._att_items: List[Any] = []
        self._att_error = ""
        self._todo_boxes: Dict[int, QCheckBox] = {}
        #: 页面正在重新生成复盘的那几场（`set_rerun_busy`）
        self._rerun_busy: Set[int] = set()
        #: 页面「不确定成没成」按住的那几场（`set_rerun_held`）
        self._rerun_held: Set[int] = set()
        #: 正从这台电脑上传录音的那几场（`set_uploading`）
        self._uploading: Set[int] = set()
        #: 其中按了「停止」、还没收完的那几场（`set_uploading(stopping=)`，复核 #210）
        self._stopping: Set[int] = set()
        #: 重摆之后要放回的滚动位置，真放回去之前一直记着（`_restore_scroll`）；同一场接连摆几次时
        #: 后几次不读当时的滚动条（可能正夹在半截），用第一次之前记下的那个（复核 #39）
        self._scroll_target: Optional[int] = None
        self._scroll_gen = 0

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self._scroll = QScrollArea()
        self._scroll.setObjectName("visitDetailScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(self._scroll)

        body = QWidget()
        body.setObjectName("visitDetailBody")
        self._body = body
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, T.px(6), T.px(20))
        bl.setSpacing(T.px(10))

        self._head = QWidget()
        self._head_v = QVBoxLayout(self._head)
        self._head_v.setContentsMargins(0, 0, 0, 0)
        self._head_v.setSpacing(T.px(6))
        bl.addWidget(self._head)

        # 动作行（常驻，按状态改显隐与置灰）
        actions = QWidget()
        row = QHBoxLayout(actions)
        row.setContentsMargins(0, T.px(2), 0, T.px(2))
        row.setSpacing(T.px(8))
        # 播放 / 复制 2026-09-26 起是图标键（三角 / 两张纸），读屏名仍是「播放录音」「复制纪要」；
        # 悬停提示按状态换（`_sync_actions`）：能点时说干什么，置灰时说为什么
        self._btn_play = IconButton("play", PLAY_TIP, label=PLAY_LABEL)
        self._btn_play.clicked.connect(self.play_requested)
        self._btn_copy = IconButton("copy", COPY_TIP, label=COPY_LABEL)
        self._btn_copy.clicked.connect(self.copy_minutes_requested)
        self._btn_finish = QPushButton(FINISH_LABEL)
        set_btn_role(self._btn_finish, "primary")
        self._btn_finish.clicked.connect(self.finish_requested)
        self._btn_rerun = QPushButton(RERUN_LABEL)
        self._btn_rerun.setObjectName("visitRerunBtn")
        set_btn_role(self._btn_rerun, "outline")
        self._btn_rerun.setToolTip(RERUN_TIP)
        self._btn_rerun.clicked.connect(self.rerun_requested)
        self._btn_delete = QPushButton(DELETE_LABEL)
        self._btn_delete.setObjectName("visitDeleteBtn")
        set_btn_role(self._btn_delete, "muted")
        self._btn_delete.setToolTip(DELETE_TIP)
        self._btn_delete.clicked.connect(self.delete_requested)
        for b in (self._btn_play, self._btn_copy, self._btn_finish, self._btn_rerun):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            row.addWidget(b)
        row.addStretch(1)
        self._btn_delete.setCursor(Qt.CursorShape.PointingHandCursor)
        row.addWidget(self._btn_delete)
        self._actions = actions
        bl.addWidget(actions)

        self._notes = QWidget()
        self._notes_v = QVBoxLayout(self._notes)
        self._notes_v.setContentsMargins(0, 0, 0, 0)
        self._notes_v.setSpacing(T.px(6))
        bl.addWidget(self._notes)

        self._tabs_holder = QWidget()
        self._tabs_row = QHBoxLayout(self._tabs_holder)
        self._tabs_row.setContentsMargins(0, T.px(6), 0, T.px(2))
        bl.addWidget(self._tabs_holder)

        self._content = QWidget()
        self._content_v = QVBoxLayout(self._content)
        self._content_v.setContentsMargins(0, T.px(4), 0, 0)
        self._content_v.setSpacing(T.px(18))
        bl.addWidget(self._content)
        bl.addStretch(1)
        self._scroll.setWidget(body)
        self.clear()

    # ================================================================== 摆

    def clear(self) -> None:
        """什么都不摆（刚切过来还没取回来 / 取失败了）。"""
        self._m = None
        self._shown_status = ""
        self._tab = ""
        self._tab_keys = ()
        self._order_open = None
        self._scroll_target = None
        self._scroll_gen += 1                # 还排着的放回作废：摆的东西已经没了
        self._reset_aux()
        _clear_layout(self._head_v)
        _clear_layout(self._notes_v)
        _clear_layout(self._content_v)
        self._drop_tabs()
        self._actions.hide()
        self._tabs_holder.hide()

    def _reset_aux(self) -> None:
        self._tr_state, self._tr_segments, self._tr_error = "", [], ""
        self._att_state, self._att_items, self._att_error = "", [], ""
        self._todo_boxes = {}

    def invalidate_aux(self) -> None:
        """人点了「重新取这一场」：转写与补充资料作废，开着的是那两个页签之一就当场重取（C24）。
        轮询刷新不调它（那条路照旧不重取）。"""
        self._tr_state, self._tr_segments, self._tr_error = "", [], ""
        self._att_state, self._att_items, self._att_error = "", [], ""
        if self._m is not None and self._tab in ("outline", "attachments"):
            self._render_keep_scroll()

    def meeting(self) -> Any:
        return self._m

    def mid(self) -> Optional[int]:
        mid = _get(self._m, "id")
        return mid if isinstance(mid, int) else None

    def set_meeting(self, m: Any, *, tab: str = "") -> None:
        """摆一场。同一场（轮询刷新）：页签与滚动位置不动；换了一场：从头摆，页签用 `tab` 或第一个。"""
        if m is None:
            self.clear()
            return
        same = self._m is not None and _get(self._m, "id") == _get(m, "id")
        if not same:
            keep = 0
        elif self._scroll_target is not None:
            keep = self._scroll_target               # 上一次摆的还没放回去：接着用那一次记下的
        else:
            keep = self._scroll.verticalScrollBar().value()
        status = _s(_get(m, "status"))
        if not same:
            self._tab = ""
            self._order_open = None
            self._reset_aux()
        elif status != self._shown_status:
            # 同一场、状态变了（失败后手机上重新生成、转写完了……）：第一次取的转写与资料不再作数（C24）
            self._reset_aux()
        self._m = m
        self._shown_status = status
        self._build_head()
        self._sync_actions()
        self._build_notes()
        keys = tab_keys_for(m)
        wanted = normalize_tab(tab, m) if tab else ""
        if wanted and wanted in keys:
            self._tab = wanted
        elif self._tab not in keys:
            self._tab = keys[0] if keys else ""
        if keys != self._tab_keys or self._tabs is None:
            self._tab_keys = keys
            self._drop_tabs()
            if keys:
                self._tabs = SegmentedTabs([(k, TAB_LABELS[k]) for k in keys])
                self._tabs.picked.connect(self._on_tab_picked)
                self._tabs_row.addWidget(self._tabs)
                self._tabs_row.addStretch(1)
                _show_built(self._tabs_holder)
        if self._tabs is not None:
            self._tabs.set_current(self._tab)
        self._tabs_holder.setVisible(bool(keys))
        self._render_content()
        self._restore_scroll(keep)

    def _drop_tabs(self) -> None:
        _clear_layout(self._tabs_row)
        self._tabs = None

    # ------------------------------------------------------------------ 页签

    def tab_keys(self) -> Tuple[str, ...]:
        return self._tab_keys

    def tab_labels(self) -> List[str]:
        return [TAB_LABELS[k] for k in self._tab_keys]

    def current_tab(self) -> str:
        return self._tab

    def set_tab(self, key: str) -> bool:
        """切到某个页签（认得 `TAB_ALIASES` 里的写法）。这一场没有那个页签返回 False。"""
        k = normalize_tab(key, self._m) or key
        if k not in self._tab_keys:
            return False
        if k != self._tab:
            self._tab = k
            if self._tabs is not None:
                self._tabs.set_current(k)
            self._render_content()
            self.tab_changed.emit(k)
        return True

    def _on_tab_picked(self, key: str) -> None:
        if key != self._tab:
            self._tab = key
            self._render_content()
            self.tab_changed.emit(key)

    def tab_bar(self) -> Optional[SegmentedTabs]:
        return self._tabs

    # ------------------------------------------------------------------ 滚动（测试用）

    def scroll_value(self) -> int:
        return self._scroll.verticalScrollBar().value()

    def set_scroll_value(self, v: int) -> None:
        self._scroll.verticalScrollBar().setValue(int(v))

    def scroll_area(self) -> QScrollArea:
        return self._scroll

    # ================================================================== 抬头

    def _build_head(self) -> None:
        _clear_layout(self._head_v)
        m = self._m
        mid = _get(m, "id")
        note = is_note(m)
        served = present.plain(_get(m, "customer_name"))
        topic = present.plain(_get(m, "title"))
        title = topic or served or f"记录 #{mid}"

        top = QHBoxLayout()
        top.setSpacing(T.px(10))
        top.addWidget(_flow(title, "visitDetailTitle"), 1)
        if self.is_uploading():
            self._chip = StatusChip(UPLOADING_LABEL, "accent")     # 同列表卡片，见文件头
        else:
            self._chip = StatusChip.for_meeting(m)
        top.addWidget(self._chip, 0, Qt.AlignmentFlag.AlignTop)
        self._head_v.addLayout(top)

        started = present.minute_label(_get(m, "started_at"))
        sub = []
        if topic:
            sub.append(present.customer_name_for(m))
        if served or topic:
            sub.append(f"记录 #{mid}")
        if started:
            sub.append(("记于 " if note else "录音 ") + started)
        if sub:
            self._head_v.addWidget(_flow(present.plain("　".join(sub)), "visitDetailSub"))

        topics = present.topic_tags(m)
        if topics:
            flow = TagFlow()
            flow.set_tags([(present.plain(t), "visitTopicTag") for t in topics])
            self._head_v.addWidget(flow)

        parent_id = _get(m, "parent_meeting_id")
        breaks = list(_get(m, "call_breaks") or [])
        if isinstance(parent_id, int):
            row = QHBoxLayout()
            row.addWidget(_flow(f"这是一通电话的录音，挂在记录 #{parent_id} 之下", "visitDetailNote"), 1)
            back = _link(BACK_TO_PARENT)
            back.clicked.connect(lambda _c=False, p=parent_id: self.open_meeting.emit(p))
            row.addWidget(back, 0, Qt.AlignmentFlag.AlignVCenter)
            self._head_v.addLayout(row)
        elif _s(_get(m, "segment_kind")) == "phone":
            self._head_v.addWidget(_flow(present.PHONE_RECORDING_NOTE, "visitDetailNote"))
        elif breaks:
            self._head_v.addWidget(_flow(present.call_breaks_note(len(breaks)), "visitWarnText"))

        # 正在从这台电脑上传的那一场：页面对它的写操作一律回「还在上传」，这两颗先灰着说清楚（复核 #38）；
        # `set_uploading` 进出名单时重摆抬头，传完就放开
        uploading = self.is_uploading()
        if _get(m, "customer_id") is None:
            row = QHBoxLayout()
            row.addWidget(_flow("未关联客户", "visitWarnText"), 1)
            link = _link(LINK_CUSTOMER)
            link.clicked.connect(self.link_customer)
            if uploading:
                link.setEnabled(False)
                link.setToolTip(self._upload_tip())
            row.addWidget(link, 0, Qt.AlignmentFlag.AlignVCenter)
            self._head_v.addLayout(row)

        contact = _s(_get(m, "contact_name"))
        purpose = _s(_get(m, "visit_purpose"))
        summary = " · ".join([f"联系人 {contact}" if contact else "未指定联系人",
                              purpose or "未标注目的",
                              present.kind_text(_get(m, "conversation_kind"))])
        row = QHBoxLayout()
        row.addWidget(_flow(present.plain(summary), "visitDetailSummary"), 1)
        info = _link(INFO_LABEL)
        info.setToolTip(self._upload_tip() if uploading else INFO_TIP)
        info.setEnabled(not uploading)
        info.clicked.connect(self.info_requested)
        row.addWidget(info, 0, Qt.AlignmentFlag.AlignVCenter)
        self._head_v.addLayout(row)

        facts = _get(m, "facts")
        facts_name = present.plain(facts.get("customer_name")) if isinstance(facts, dict) else ""
        if _s(_get(m, "status")) == "analyzed" and _get(m, "customer_id") is None and facts_name:
            bar = _Bar("accent")
            bar.v.addWidget(_flow(f"录音里提到客户「{facts_name}」，还没有建档关联。", "visitBarText"))
            btn = QPushButton(BUILD_CUSTOMER)
            set_btn_role(btn, "outline")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, n=facts_name: self.build_customer.emit(n))
            bar.v.addWidget(btn, 0, Qt.AlignmentFlag.AlignRight)
            self._head_v.addWidget(bar)
        _show_built(self._head)

    # ================================================================== 动作行

    def _sync_actions(self) -> None:
        m = self._m
        self._actions.show()
        status = _s(_get(m, "status"))
        note = is_note(m)
        local = _s(_get(m, "share_state")) == "local"
        imported = is_imported(m)
        uploading = self.is_uploading()
        why = self._upload_tip() if uploading else play_block_reason(m)
        self._btn_play.setVisible(not note)
        self._btn_play.setEnabled(not why)
        self._btn_play.setToolTip(why or PLAY_TIP)
        ready = status == "analyzed"
        self._btn_copy.setEnabled(ready)
        self._btn_copy.setToolTip(COPY_TIP if ready else present.MINUTES_NOT_READY)
        # 「生成复盘」：超时被停的场；导入的场停在「录音中」也给（整份一次传上来，没有手机上的块；
        # 云端收到录音才能点）
        show_finish = not note and not local and (
            status == "stopped" or (status == "recording" and imported))
        self._btn_finish.setVisible(show_finish)
        has_audio = _get(m, "has_audio") is True
        self._btn_finish.setEnabled(show_finish and has_audio and not uploading)
        if uploading:
            self._btn_finish.setToolTip(self._upload_tip())
        elif imported:
            self._btn_finish.setToolTip(IMPORTED_FINISH_TIP if has_audio else IMPORTED_FINISH_NO_AUDIO)
        else:
            self._btn_finish.setToolTip(FINISH_TIP if has_audio else FINISH_NO_AUDIO)
        self._btn_rerun.setVisible(can_rerun(m))
        self._sync_rerun_busy()
        self._btn_delete.setEnabled(not uploading)
        self._btn_delete.setToolTip(self._upload_tip() if uploading else DELETE_TIP)

    def _sync_rerun_busy(self) -> None:
        """「重新生成复盘」能不能点、悬停说什么：页面正在跑这一场时灰着说「正在生成」；
        「不确定成没成」按住的那几分钟灰着说为什么（按住优先：那几分钟里 busy 也举着）。"""
        busy = self.is_rerun_busy()
        held = self.is_rerun_held()
        self._btn_rerun.setEnabled(not (busy or held))
        self._btn_rerun.setToolTip(RERUN_HELD_TIP if held else RERUN_BUSY_TIP if busy else RERUN_TIP)

    def set_rerun_busy(self, busy: bool, mid: Optional[int] = None) -> None:
        """页面开始 / 跑完重新生成复盘时调。`mid` 不给 = 现在摆着的这一场；
        `busy=False` 又不给 `mid` = 全部放开（跑完那一刻人可能已经切到别的场，不能按「现在这一场」放）。
        摆着的这一场进出名单时，失败那一块 / 纪要没生成那句 / 复盘内容缺失那条当场换说法（复核 #211）。"""
        before = self._rerun_state()
        if busy:
            key = mid if isinstance(mid, int) else self.mid()
            if key is not None:
                self._rerun_busy.add(key)
        elif isinstance(mid, int):
            self._rerun_busy.discard(mid)
        else:
            self._rerun_busy.clear()
        if self._m is not None:
            self._sync_rerun_busy()
            self._rerun_rerender(before)

    def is_rerun_busy(self) -> bool:
        mid = self.mid()
        return mid is not None and mid in self._rerun_busy

    def set_rerun_held(self, held: bool, mid: Optional[int] = None) -> None:
        """页面按住 / 放开「不确定成没成」的那一场时调（复核 #2），`mid` 的口径同 `set_rerun_busy`。
        摆着的这一场进出按住时，那颗键与失败那一块 / 纪要没生成那句 / 复盘内容缺失那条当场换说法
        （页签与滚动不动）。"""
        before = self._rerun_state()
        if held:
            key = mid if isinstance(mid, int) else self.mid()
            if key is not None:
                self._rerun_held.add(key)
        elif isinstance(mid, int):
            self._rerun_held.discard(mid)
        else:
            self._rerun_held.clear()
        if self._m is None:
            return
        self._sync_rerun_busy()
        self._rerun_rerender(before)

    def is_rerun_held(self) -> bool:
        mid = self.mid()
        return mid is not None and mid in self._rerun_held

    def _rerun_state(self) -> str:
        """摆着的这一场那颗键为什么灰着：`held`（按住，优先）/ `busy`（页面正在跑）/ 空串（按得动）。"""
        if self.is_rerun_held():
            return "held"
        return "busy" if self.is_rerun_busy() else ""

    def _rerun_rerender(self, before: str) -> None:
        """`_rerun_state` 变了、这一场摆着那颗键时重摆复盘 / 纲要页签：那三处的说法跟着换，页签与滚动不动。"""
        if (self._rerun_state() != before and can_rerun(self._m)
                and self._tab in ("review", "outline")):
            self._render_keep_scroll()

    def _rerun_hint(self, fallback: str, lead: str = "") -> str:
        """指向「重新生成复盘」的那一句（`fallback`）只在那颗键按得动时说：按住的那几分钟里改说为什么、
        过几分钟刷新；页面正在跑的那一两分钟里改说正在生成（复核 #211）。`lead` 是换说法时接在前面的半句。"""
        state = self._rerun_state()
        if state == "held":
            return lead + RERUN_HELD_HINT
        if state == "busy":
            return lead + RERUN_BUSY_HINT
        return fallback

    def set_uploading(self, mids: Iterable[int], stopping: Iterable[int] = ()) -> None:
        """页面交进来：哪几场的录音正从这台电脑上传；`stopping` 是其中按了「停止」、还没收完的那几场
        （复核 #210，不在 `mids` 里也按上传中摆）。摆着的这一场进出这两张名单时，
        抬头的徽章、动作行与说明条当场重摆（页签内容不动：「录音中」的场本来就没有页签）。"""
        before = (self.is_uploading(), self.is_stopping())
        self._stopping = {x for x in (stopping or ()) if isinstance(x, int)}
        self._uploading = {x for x in (mids or ()) if isinstance(x, int)} | self._stopping
        changed = self.mid() is not None and (self.is_uploading(), self.is_stopping()) != before
        if changed and self._m is not None:
            self._build_head()
            self._sync_actions()
            self._build_notes()

    def is_uploading(self) -> bool:
        """摆着的这一场是不是正从这台电脑上传录音（按了停止、还没收完的也算）。"""
        mid = self.mid()
        return mid is not None and mid in self._uploading

    def is_stopping(self) -> bool:
        """摆着的这一场是不是按了「停止」、还没收完（复核 #210）。"""
        mid = self.mid()
        return mid is not None and mid in self._stopping

    def _upload_tip(self) -> str:
        """上传中那几颗灰键的悬停：按了停止之后不能再说「传完才能操作」（复核 #210）。"""
        return STOPPING_TIP if self.is_stopping() else UPLOADING_TIP

    def head_link(self, text: str) -> Optional[QPushButton]:
        """抬头里那几颗链接样的键（「关联客户」「本场信息」「回到现场那场」）按字找；没摆就是 None。"""
        for b in self._head.findChildren(QPushButton):
            if b.text() == text and not b.isHidden():
                return b
        return None

    def action_button(self, text: str) -> Optional[QPushButton]:
        """按键上的字找动作行上那颗键；图标键（播放 / 复制）按读屏名找（字就在那里）。"""
        for b in (self._btn_play, self._btn_copy, self._btn_finish, self._btn_rerun,
                  self._btn_delete):
            if b.text() == text or b.accessibleName() == text:
                return b
        return None

    # ================================================================== 状态说明

    def _build_notes(self) -> None:
        _clear_layout(self._notes_v)
        m = self._m
        status = _s(_get(m, "status"))
        note = is_note(m)
        imported = is_imported(m)
        has_audio = _get(m, "has_audio") is True
        lines: List[Tuple[str, str]] = []
        if self.is_uploading():
            lines.append(((STOPPING_NOTE if self.is_stopping() else UPLOADING_NOTE) + "。", "info"))
        elif _s(_get(m, "share_state")) == "local":
            lines.append((present.LOCAL_ONLY_NOTE, "info"))
        elif status == "transcribing":
            lines.append((present.NOTE_TRANSCRIBING_NOTE if note else present.TRANSCRIBING_NOTE, "info"))
        elif status in ("recording", "stopped") and note:
            lines.append((NOTE_DRAFT_NOTE, "info"))
        elif status == "recording" and imported:
            # 「录音块在手机上、要补传」对导入的场不对：整份是从文件传上来的，看云端收没收到。
            # 没收到也用浅色：手机上导入的多半只是还在传，不是出了错（复核 #8）
            lines.append((IMPORTED_STUCK_NOTE if has_audio else IMPORTED_STUCK_NO_AUDIO, "info"))
        elif status == "recording":
            lines.append((present.RECORDING_STUCK_NOTE, "info"))
        elif status == "stopped":
            if imported:
                tail = IMPORTED_HAS_AUDIO_TAIL if has_audio else IMPORTED_NO_AUDIO_TAIL
            else:
                tail = STOPPED_CAN_FINISH if has_audio else FINISH_NO_AUDIO + "。"
            lines.append((present.STOPPED_NOTE + tail, "warn"))
        for text, tone in lines:
            bar = _Bar(tone)
            bar.v.addWidget(_flow(text, "visitBarText"))
            if note and status in ("recording", "stopped"):
                raw = present.plain(_get(m, "note_text"))
                if raw:
                    bar.v.addWidget(_flow(raw, "visitMuted"))
            self._notes_v.addWidget(bar)
        _show_built(self._notes)
        self._notes.setVisible(bool(lines))

    # ================================================================== 页签内容

    def _render_content(self) -> None:
        _clear_layout(self._content_v)
        self._todo_boxes = {}
        m = self._m
        if m is None or not self._tab:
            self._content.hide()
            return
        self._content.show()
        failed = _s(_get(m, "status")) == "failed"
        blocks: List[Optional[QWidget]] = []
        if self._tab == "review":
            if failed:
                blocks = [self._failed_block()]
            else:
                blocks = [self._minutes_block(), self._summary_block(), self._highlights_block(),
                          self._signals_block(), self._todos_block(), self._order_check_block(),
                          *self._debrief_blocks(), self._alerts_block()]
        elif self._tab == "note":
            if failed:
                blocks = [self._failed_block(), self._note_text_block()]
            else:
                blocks = [self._note_text_block(), self._highlights_block(), self._signals_block(),
                          self._todos_block(), self._order_check_block(), self._alerts_block()]
        elif self._tab == "outline":
            blocks = ([self._failed_block()] if failed else [self._chapters_block()]) \
                + [self._transcript_block()]
        elif self._tab == "attachments":
            blocks = [self._attachments_block()]
        for b in blocks:
            if b is not None:
                self._content_v.addWidget(b)
        _show_built(self._content)

    # ------------------------------------------------------------------ 共用小件

    @staticmethod
    def _section(title: str, subtitle: str = "") -> Tuple[QWidget, QVBoxLayout]:
        box = QWidget()
        box.setObjectName("visitSection")
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(T.px(6))
        v.addWidget(_label(title, "visitSectionTitle"))
        if subtitle:
            v.addWidget(_flow(subtitle, "visitSectionNote"))
        return box, v

    @staticmethod
    def _warn_lines(v: QVBoxLayout, warnings: Sequence[str]) -> None:
        if warnings:
            bar = _Bar("warn")
            for w in warnings:
                bar.v.addWidget(_flow(w, "visitWarnText"))
            v.addWidget(bar)

    @staticmethod
    def _note_row(row: Any, *, quote: bool = True) -> QWidget:
        """高亮时刻 / 成交信号 / 定下的事那一行：[标签] 原话 ［mm:ss］，下面一行小字免责。"""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(T.px(2))
        line = QHBoxLayout()
        line.setSpacing(T.px(8))
        if row.tag:
            tag = _label(row.tag, "visitTag")
            line.addWidget(tag, 0, Qt.AlignmentFlag.AlignTop)
        if row.clock:
            # 时间紧跟标签（录音里的位置），不甩到最右边：宽屏上离原话太远就对不上了
            line.addWidget(_label(row.clock, "visitClock"), 0, Qt.AlignmentFlag.AlignVCenter)
        text = f"「{row.text}」" if (quote and row.text) else row.text
        line.addWidget(_flow(text, "visitBody"), 1)
        v.addLayout(line)
        if row.note:
            v.addWidget(_flow(row.note, "visitMuted"))
        return w

    # ------------------------------------------------------------------ 复盘页签

    def _failed_block(self) -> QWidget:
        m = self._m
        bar = _Bar("error")
        bar.v.addWidget(_label("笔记整理失败" if is_note(m) else "复盘生成失败", "visitErrorTitle"))
        reason = present.plain(_get(m, "fail_reason")) or present.FAILED_NO_REASON
        bar.v.addWidget(_flow(reason, "visitBarText"))
        if can_rerun(m):
            hint = self._rerun_hint(FAILED_RERUN_HINT)
        else:
            hint = NOTE_RERUN_ON_PHONE if is_note(m) else LOCAL_RERUN_ON_PHONE
        bar.v.addWidget(_flow(hint, "visitMuted"))
        return bar

    def _minutes_block(self) -> Optional[QWidget]:
        m = self._m
        minutes = _get(m, "minutes")
        box, v = self._section(present.MINUTES_TITLE)
        if minutes is None:
            if _s(_get(m, "status")) != "analyzed":
                return None
            # present 那句指向「重新生成复盘」：那颗键摆出来了才说它（跑着、按住的那几分钟里它灰着，改说为什么）
            text = (self._rerun_hint(present.MINUTES_MISSING, "这场还没生成纪要。") if can_rerun(m)
                    else MINUTES_MISSING_ON_PHONE)
            v.addWidget(_flow(text, "visitMuted"))
            return box
        warnings = present.warnings_of(minutes)
        topics = present.minutes_topics(minutes)
        decisions = present.decision_rows(minutes)
        self._warn_lines(v, warnings)
        if not topics and not decisions and not warnings:
            v.addWidget(_flow(present.MINUTES_EMPTY, "visitMuted"))
        for title, detail in topics:
            v.addWidget(_flow(title, "visitTopicTitle"))
            if detail:
                v.addWidget(_flow(detail, "visitBody"))
        if decisions:
            v.addWidget(_label(present.MINUTES_DECISIONS_TITLE, "visitSubTitle"))
            for row in decisions:
                v.addWidget(self._note_row(row))
        return box

    def _summary_block(self) -> Optional[QWidget]:
        """本场要点 / 关系线索（契约 v0.7 summary；纪要已在第一屏时只留关系线索）。"""
        m = self._m
        s = _get(m, "summary")
        social = _kind_code(_get(m, "conversation_kind")) == "social"
        if s is None and not social:
            return None
        hide_topics = _get(m, "minutes") is not None
        box, v = self._section("关系线索" if hide_topics else "本场要点")
        if s is None:
            v.addWidget(_flow(SUMMARY_EMPTY, "visitMuted"))
            return box
        warnings = present.warnings_of(s)
        topics = [] if hide_topics else present.minutes_topics(s)
        raw_cues = s.get("relationship_cues") if isinstance(s, dict) else None
        cues = [c for c in (present.plain(x) for x in (raw_cues or []) if isinstance(x, str)) if c]
        self._warn_lines(v, warnings)
        if not topics and not cues and not warnings:
            v.addWidget(_flow("本场没有提炼出关系线索" if hide_topics else "本场没有提炼出要点",
                              "visitMuted"))
        for title, detail in topics:
            v.addWidget(_flow(title, "visitTopicTitle"))
            if detail:
                v.addWidget(_flow(detail, "visitBody"))
        if cues:
            v.addWidget(_label("原话摘录" if hide_topics else "关系线索（原话摘录）",
                               "visitSectionNote" if hide_topics else "visitSubTitle"))
            for c in cues:
                v.addWidget(_flow(f"「{c}」", "visitBody"))
        return box

    def _highlights_block(self) -> Optional[QWidget]:
        rows = present.highlight_rows(_get(self._m, "highlights") or [])
        if not rows:
            return None
        box, v = self._section(present.HIGHLIGHTS_TITLE, present.HIGHLIGHTS_SUBTITLE)
        for row in rows:
            v.addWidget(self._note_row(row))
        return box

    def _signals_block(self) -> Optional[QWidget]:
        rows = present.signal_rows(_get(self._m, "deal_signals") or [])
        if not rows:
            return None
        box, v = self._section(present.SIGNALS_TITLE, SIGNALS_SUBTITLE)
        for row in rows:
            v.addWidget(self._note_row(row))
        return box

    def _todos_block(self) -> Optional[QWidget]:
        m = self._m
        todos = [c for c in (_get(m, "cards") or []) if _get(c, "kind") == "todo"]
        if not todos:
            return None
        note = is_note(m)
        box, v = self._section(NOTE_TODOS_TITLE if note else present.TODOS_TITLE,
                               NOTE_TODOS_INTRO if note else present.TODOS_INTRO)
        for card in todos:
            cid = _get(card, "id")
            row = QHBoxLayout()
            row.setSpacing(T.px(8))
            box_ = QCheckBox()
            box_.setObjectName("visitTodoBox")
            box_.setChecked(_get(card, "resolved") is True)
            title = present.plain(_get(card, "title")) or "（这条待办没有标题）"
            box_.setAccessibleName(title)
            box_.setToolTip("勾上 = 完成；勾掉的重跑复盘也不会弹回来")
            if isinstance(cid, int):
                # 勾没勾从框上现读，不靠 clicked 带过来的那个布尔：PySide2 上带默认参数的 lambda
                # 会接到无参的那个重载，checked 恒为 False（3.8 + PySide2 实跑抓到的）
                box_.clicked.connect(
                    lambda _c=False, c=cid, b=box_: self.todo_toggled.emit(c, b.isChecked()))
                self._todo_boxes[cid] = box_
            else:
                box_.setEnabled(False)
                box_.setToolTip("服务器没给这条待办的编号，改不了")
            row.addWidget(box_, 0, Qt.AlignmentFlag.AlignTop)
            col = QVBoxLayout()
            col.setSpacing(T.px(2))
            lab = _flow(title, "visitTodoTitle")
            lab.setProperty("done", "true" if _get(card, "resolved") is True else "false")
            col.addWidget(lab)
            for d in present.todo_details(card):
                col.addWidget(_flow(d, "visitMuted"))
            row.addLayout(col, 1)
            v.addLayout(row)
        return box

    def _order_open_now(self) -> bool:
        if self._order_open is not None:
            return self._order_open
        return _get(self._m, "order_context_skipped") is not True

    def _order_check_block(self) -> QWidget:
        m = self._m
        skipped = _get(m, "order_context_skipped") is True
        opened = self._order_open_now()
        box = QWidget()
        box.setObjectName("visitSection")
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(T.px(6))
        head = QFrame()
        head.setObjectName("visitFoldHead")
        head.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        hr = QHBoxLayout(head)
        hr.setContentsMargins(T.px(12), T.px(8), T.px(8), T.px(8))
        hr.addWidget(_flow(present.ORDER_CHECK_SKIPPED_TITLE if skipped else present.ORDER_CHECK_TITLE,
                           "visitSectionTitle", selectable=False), 1)
        toggle = _link(COLLAPSE if opened else EXPAND)
        toggle.setObjectName("visitFoldToggle")
        toggle.clicked.connect(self._toggle_order)
        hr.addWidget(toggle, 0, Qt.AlignmentFlag.AlignVCenter)
        self._fold_toggle = toggle
        v.addWidget(head)
        if not opened:
            return box
        facts = _get(m, "facts")
        groups = present.facts_groups(facts, customer_name=present.plain(_get(m, "customer_name")),
                                      contact_name=present.plain(_get(m, "contact_name")))
        for i, (gtitle, kvs) in enumerate(groups):
            v.addWidget(_label(gtitle, "visitSubTitle"))
            v.addWidget(self._kv_grid(kvs))
            if i == 0:
                v.addWidget(_label(ITEMS_TITLE, "visitSubTitle"))
                items = present.facts_item_rows(facts)
                if not items:
                    v.addWidget(_flow(present.FACTS_ITEMS_EMPTY, "visitMuted"))
                for head_text, detail in items:
                    v.addWidget(_flow(head_text, "visitBody"))
                    v.addWidget(_flow(detail, "visitMuted"))
        flags = [c for c in (_get(m, "cards") or [])
                 if _get(c, "kind") in ("missing_info", "risk")]
        if flags:
            v.addWidget(_label(PRECHECK_TITLE, "visitSubTitle"))
            for c in flags:
                v.addWidget(self._card_bar(c))
        return box

    def _toggle_order(self) -> None:
        self._order_open = not self._order_open_now()
        self._render_content()

    def order_check_open(self) -> bool:
        return self._order_open_now()

    @staticmethod
    def _kv_grid(kvs: Sequence[Tuple[str, str]]) -> QWidget:
        w = QWidget()
        g = QGridLayout(w)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(T.px(14))
        g.setVerticalSpacing(T.px(4))
        for r, (k, val) in enumerate(kvs):
            g.addWidget(_label(k, "visitKvLabel"), r, 0, Qt.AlignmentFlag.AlignTop)
            lab = _flow(val, "visitKvValue")
            lab.setProperty("missing", "true" if val == present.UNKNOWN else "false")
            g.addWidget(lab, r, 1)
        g.setColumnStretch(1, 1)
        return w

    def _card_bar(self, c: Any) -> QWidget:
        kind = _s(_get(c, "kind"))
        tone = "error" if kind == "risk" else "warn"
        bar = _Bar(tone)
        title = present.plain(_get(c, "title"))
        bar.v.addWidget(_flow(f"【{present.card_kind_label(kind)}】{title}", "visitCardBarTitle"))
        body = present.plain(_get(c, "body"))
        if body:
            bar.v.addWidget(_flow(body, "visitBarText"))
        return bar

    def _debrief_missing_text(self) -> str:
        """「复盘内容缺失」那条的正文，判据同 `_minutes_block`（复核 #127）：「重新生成复盘」摆着能点时
        用手机端原话；跑着、按住的那几分钟里那颗键灰着，改说为什么（`_rerun_hint`）；没有那颗键时指去手机上。"""
        m = self._m
        if can_rerun(m):
            return self._rerun_hint(present.DEBRIEF_MISSING_NOTE, DEBRIEF_MISSING_HEAD)
        return DEBRIEF_MISSING_HEAD + (NOTE_RERUN_ON_PHONE if is_note(m) else LOCAL_RERUN_ON_PHONE)

    def _debrief_blocks(self) -> List[QWidget]:
        m = self._m
        debrief = _get(m, "debrief")
        if debrief is None:
            bar = _Bar("warn")
            bar.v.addWidget(_label(present.DEBRIEF_MISSING_TITLE, "visitWarnTitle"))
            bar.v.addWidget(_flow(self._debrief_missing_text(), "visitBarText"))
            return [bar]
        box, v = self._section(present.DEBRIEF_GROUP_TITLE)
        for sec in present.debrief_sections(debrief):
            v.addWidget(_label(sec.title, "visitSubTitle"))
            if not sec.ok:
                bar = _Bar("warn")
                bar.v.addWidget(_flow(sec.missing_text, "visitWarnText"))
                v.addWidget(bar)
            v.addWidget(_flow(sec.content or "（本节暂无内容）",
                              "visitBody" if sec.content else "visitMuted"))
        return [box]

    def _alerts_block(self) -> Optional[QWidget]:
        m = self._m
        shown = self._order_open_now()
        cards = []
        for c in _get(m, "cards") or []:
            kind = _s(_get(c, "kind"))
            if kind == "todo":
                continue
            if shown and kind in ("missing_info", "risk"):
                continue
            cards.append(c)
        if not cards:
            return None
        box, v = self._section(ALERTS_TITLE)
        for c in cards:
            v.addWidget(self._card_bar(c))
        return box

    def _note_text_block(self) -> QWidget:
        box, v = self._section(NOTE_TEXT_TITLE)
        raw = present.plain(_get(self._m, "note_text"))
        v.addWidget(_flow(raw or "（空）", "visitBody" if raw else "visitMuted"))
        return box

    # ------------------------------------------------------------------ 纲要与转写

    def _chapters_block(self) -> Optional[QWidget]:
        ch = _get(self._m, "chapters")
        if not isinstance(ch, dict):
            return None
        items = [x for x in (ch.get("items") or []) if isinstance(x, dict)] \
            if isinstance(ch.get("items"), list) else []
        warnings = present.warnings_of(ch)
        if not items and not warnings:
            return None
        box, v = self._section(CHAPTERS_TITLE)
        self._warn_lines(v, warnings)
        for it in items:
            rng = present.chapter_range(it)
            title = present.plain(it.get("title"))
            v.addWidget(_flow((f"{rng}　" if rng else "") + (title or "（这一章没有标题）"),
                              "visitTopicTitle"))
            summary = present.plain(it.get("summary"))
            if summary:
                v.addWidget(_flow(summary, "visitBody"))
        return box

    def _transcript_block(self) -> QWidget:
        m = self._m
        box, v = self._section(TRANSCRIPT_TITLE)
        roles = _get(m, "speaker_roles")
        if roles:
            v.addWidget(_flow(present.SPEAKER_INFERRED_NOTE, "visitSectionNote"))
        mid = self.mid()
        if self._tr_state == "" and mid is not None:
            self._tr_state = "loading"
            QTimer.singleShot(0, lambda m_=mid: self._want_transcript(m_))
        if self._tr_state == "loading":
            v.addWidget(_flow("正在取转写……", "visitMuted"))
        elif self._tr_state == "error":
            v.addWidget(_flow(f"转写没取回来：{self._tr_error}", "visitErrorText"))
            retry = QPushButton("重试")
            set_btn_role(retry, "muted")
            retry.setCursor(Qt.CursorShape.PointingHandCursor)
            retry.clicked.connect(self._retry_transcript)
            v.addWidget(retry, 0, Qt.AlignmentFlag.AlignLeft)
        else:
            lines = present.transcript_lines(self._tr_segments, roles, _get(m, "call_breaks") or [])
            if not lines:
                v.addWidget(_flow(present.TRANSCRIPT_EMPTY, "visitMuted"))
            for line in lines:
                v.addWidget(self._transcript_line(line))
        return box

    def _transcript_line(self, line: Any) -> QWidget:
        w = QWidget()
        lv = QVBoxLayout(w)
        lv.setContentsMargins(0, T.px(2), 0, T.px(2))
        lv.setSpacing(T.px(1))
        if line.kind == "break":
            bar = _Bar("warn")
            bar.v.addWidget(_flow(line.text, "visitWarnText"))
            if line.child_meeting_id is not None:
                link = _link(CHILD_CALL_LINK)
                link.clicked.connect(lambda _c=False, c=line.child_meeting_id: self.open_meeting.emit(c))
                bar.v.addWidget(link, 0, Qt.AlignmentFlag.AlignLeft)
            lv.addWidget(bar)
            return w
        head = "　".join(x for x in (line.clock, line.speaker) if x)
        if head:
            lv.addWidget(_label(head, "visitClock"))
        lv.addWidget(_flow(line.text, "visitBody"))
        return w

    def _want_transcript(self, mid: int) -> None:
        if self.mid() == mid and self._tr_state == "loading":
            self.transcript_wanted.emit(mid)

    def _retry_transcript(self) -> None:
        self._tr_state = ""
        self._render_content()

    def set_transcript(self, mid: int, segments: Sequence[Any]) -> None:
        if mid != self.mid():
            return
        self._tr_state, self._tr_segments, self._tr_error = "ok", list(segments or []), ""
        if self._tab == "outline":
            self._render_keep_scroll()

    def set_transcript_error(self, mid: int, message: str) -> None:
        if mid != self.mid():
            return
        self._tr_state, self._tr_error = "error", str(message or "")
        if self._tab == "outline":
            self._render_keep_scroll()

    def transcript_state(self) -> str:
        return self._tr_state

    # ------------------------------------------------------------------ 补充资料

    def _attachments_block(self) -> QWidget:
        box, v = self._section(ATTACHMENTS_TITLE, ATTACHMENTS_INTRO)
        mid = self.mid()
        if self._att_state == "" and mid is not None:
            self._att_state = "loading"
            QTimer.singleShot(0, lambda m_=mid: self._want_attachments(m_))
        if self._att_state == "loading":
            v.addWidget(_flow("正在取补充资料……", "visitMuted"))
        elif self._att_state == "error":
            v.addWidget(_flow(f"补充资料没取回来：{self._att_error}", "visitErrorText"))
            retry = QPushButton("重试")
            set_btn_role(retry, "muted")
            retry.setCursor(Qt.CursorShape.PointingHandCursor)
            retry.clicked.connect(self._retry_attachments)
            v.addWidget(retry, 0, Qt.AlignmentFlag.AlignLeft)
        elif not self._att_items:
            v.addWidget(_flow(ATTACHMENTS_EMPTY, "visitMuted"))
        else:
            for att in self._att_items:
                v.addWidget(self._attachment_row(att))
        return box

    def _attachment_row(self, att: Any) -> QWidget:
        row = QFrame()
        row.setObjectName("visitAttachment")
        row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        h = QHBoxLayout(row)
        h.setContentsMargins(T.px(12), T.px(8), T.px(10), T.px(8))
        h.setSpacing(T.px(10))
        col = QVBoxLayout()
        col.setSpacing(T.px(2))
        name = present.plain(_get(att, "filename"))
        aid = _get(att, "id")
        col.addWidget(_flow(name or (f"资料 #{aid}" if isinstance(aid, int) else "（没有文件名）"),
                            "visitAttachName"))
        meta = [present.attachment_kind_label(_get(att, "kind")),
                present.size_text(_get(att, "size_bytes"))]
        doc_kind = present.plain(_get(att, "doc_kind"))
        if doc_kind:
            meta.append(doc_kind)
        meta.append(present.extract_status_label(att))
        col.addWidget(_flow(" · ".join(meta), "visitMuted"))
        note = present.plain(_get(att, "note"))
        if note:
            col.addWidget(_flow(f"备注：{note}", "visitBody"))
        h.addLayout(col, 1)
        btn = QPushButton(OPEN_ATTACHMENT)
        set_btn_role(btn, "muted")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        if isinstance(aid, int):
            btn.setToolTip("下载到本机，再用电脑上的程序打开")
            btn.clicked.connect(lambda _c=False, a=att: self.attachment_open.emit(a))
        else:
            btn.setEnabled(False)
            btn.setToolTip("服务器没给这份资料的编号，下载不了")
        h.addWidget(btn, 0, Qt.AlignmentFlag.AlignVCenter)
        return row

    def _want_attachments(self, mid: int) -> None:
        if self.mid() == mid and self._att_state == "loading":
            self.attachments_wanted.emit(mid)

    def _retry_attachments(self) -> None:
        self._att_state = ""
        self._render_content()

    def set_attachments(self, mid: int, items: Sequence[Any]) -> None:
        if mid != self.mid():
            return
        self._att_state, self._att_items, self._att_error = "ok", list(items or []), ""
        if self._tab == "attachments":
            self._render_keep_scroll()

    def set_attachments_error(self, mid: int, message: str) -> None:
        if mid != self.mid():
            return
        self._att_state, self._att_error = "error", str(message or "")
        if self._tab == "attachments":
            self._render_keep_scroll()

    def attachments_state(self) -> str:
        return self._att_state

    # ------------------------------------------------------------------ 待办

    def apply_card(self, card: Any) -> None:
        """一条待办改成功了：把服务器回的那张卡换进这一场的数据里，勾选状态跟着它。"""
        cid = _get(card, "id")
        cards = list(_get(self._m, "cards") or [])
        for i, c in enumerate(cards):
            if _get(c, "id") == cid:
                cards[i] = card
        if self._m is not None and not isinstance(self._m, dict):
            try:
                self._m.cards = cards
            except AttributeError:
                pass
        box = self._todo_boxes.get(cid) if isinstance(cid, int) else None
        if box is not None:
            box.blockSignals(True)
            box.setChecked(_get(card, "resolved") is True)
            box.blockSignals(False)

    def revert_todo(self, card_id: int) -> None:
        """改没成：勾选框放回服务器上的样子（这一场数据里那张卡的 resolved）。"""
        for c in _get(self._m, "cards") or []:
            if _get(c, "id") == card_id:
                box = self._todo_boxes.get(card_id)
                if box is not None:
                    box.blockSignals(True)
                    box.setChecked(_get(c, "resolved") is True)
                    box.blockSignals(False)
                return

    def todo_box(self, card_id: int) -> Optional[QCheckBox]:
        return self._todo_boxes.get(card_id)

    # ------------------------------------------------------------------ 内部

    def _render_keep_scroll(self) -> None:
        keep = self._scroll_target
        if keep is None:
            keep = self._scroll.verticalScrollBar().value()
        self._render_content()
        self._restore_scroll(keep)

    def _restore_scroll(self, keep: int) -> None:
        """重摆之后把滚动位置放回 `keep`：当场放一次，排到下一轮重排之后再放一次。
        接连摆了几次只有最后排的那一次算数；真放回去之前 `keep` 一直记着，接着摆的那一次拿它
        而不是去读当时的滚动条（复核 #39）。"""
        bar = self._scroll.verticalScrollBar()
        self._scroll_target = keep
        self._scroll_gen += 1
        gen = self._scroll_gen

        def later() -> None:
            if gen != self._scroll_gen:
                return                       # 后面又摆过一次（或清空了）：由那一次放
            self._scroll_target = None
            bar.setValue(min(keep, bar.maximum()))

        bar.setValue(min(keep, bar.maximum()))
        QTimer.singleShot(0, later)

    # ------------------------------------------------------------------ 查（测试与截图用）

    def visible_texts(self) -> List[str]:
        """现在摆着的全部文字（标签与按钮），按控件建的顺序。"""
        out: List[str] = []
        for w in self._body.findChildren(QWidget):
            if not w.isVisibleTo(self._body):
                continue
            if isinstance(w, QLabel) and w.text():
                out.append(w.text())
            elif isinstance(w, QPushButton) and w.text():
                out.append(w.text())
        return out

    def status_notes(self) -> List[Tuple[str, str]]:
        """动作行下面那几条状态说明：[(第一行字, 色调 info / warn / error / accent)]，按摆的顺序。"""
        out: List[Tuple[str, str]] = []
        if self._notes.isHidden():
            return out
        for i in range(self._notes_v.count()):
            bar = self._notes_v.itemAt(i).widget()
            if isinstance(bar, _Bar) and not bar.isHidden() and bar.v.count():
                first = bar.v.itemAt(0).widget()
                text = first.text() if isinstance(first, QLabel) else ""
                out.append((text, str(bar.property("tone") or "")))
        return out

    def section_titles(self) -> List[str]:
        return [w.text() for w in self._content.findChildren(QLabel)
                if w.objectName() == "visitSectionTitle" and w.isVisibleTo(self._body)]

    def status_text(self) -> str:
        chip = getattr(self, "_chip", None)
        return chip.text() if chip is not None and self._m is not None else ""
