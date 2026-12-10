# -*- coding: utf-8 -*-
"""「会话记录」里点开的一场：抬头、状态说明、动作行、三个页签（2026-09-25 P8a）。

逐块照 spec §5「Detail」与手机端 `pages/meeting_detail.dart`（文字对得上）。

「重新生成复盘」（2026-09-27 第二轮 S7 / P8b）
--------------------------------------------
- 动作行上多一颗「重新生成复盘」，**只在已复盘 / 复盘失败、不是笔记、录音已在云端的场摆出来**
  （判据 `can_rerun`）；点了只发 `rerun_requested`，先问一句、在线程里跑、超时怎么说都归页面。
  服务器不拦「录音超时已停」的场，但放开就会把手机上没传完的块作废，所以闸在这里（与播放同一条理由）。
- 2026-09-28 铁律 12：纪要没生成、复盘失败、复盘内容缺失那三处**一律不再指路**（原先指向这颗键、
  或者指去手机上操作），只说事实；键灰着不说为什么。
- 页面跑重新生成的那一两分钟里调 `set_rerun_busy(True)`：键灰着，别让人连点；那三处末尾多一句进度
  `RERUN_BUSY_LINE`（「正在重新生成复盘。」）。
- 超时之后页面「不确定成没成」、按住那几分钟时调 `set_rerun_held(True)`（2026-09-27 复核 #2）：键照样灰着，
  那三处末尾改说 `RERUN_HELD_LINE`（「上一次重新生成服务器没回话，可能还在跑。」——这是事实，防的是同一场
  跑两轮；闸在页面与这颗灰键上，不在这句话上）。按住比「正在生成」优先（按住那几分钟里两个都举着）。
  两个名单进出时，摆着的这一场的复盘 / 纲要页签当场重摆（页签与滚动不动）。

导入的场（mode=imported：从这台电脑上传的录音，也有手机上导入的文件与通话录音）
--------------------------------------------------------------------------------
- 这种场没有「手机上的块」：整份录音一次传上来，传完自动提交生成复盘。没提交就会停在「录音中」，
  所以「录音中」的导入场也摆「生成复盘」（云端收到录音才可点），说明条只说事实：停在录音中、
  云端收没收到录音（2026-09-28 铁律 12：原先还说下一步点哪里、手机上怎么办，删掉）。
- **云端没收到录音时不说原因**（2026-09-27 第二轮 S7 复核 #8）：电脑这边分不出「还在传」与「上传中途断了」。
  停在「录音中」的那条说明条用浅色不用警示色（录音超时已停的照旧用警示色：那是服务器真把它停了，复核 #120）。
- 正在从这台电脑上传的那一场（`set_uploading`）：徽章写「上传中」，说明条是 `UPLOADING_LINE`，
  生成 / 播放 / 删除灰着，抬头的「关联客户」「本场信息」也灰着（点了页面只会回一句「还在上传」，
  复核 #38）。人按了「停止」、还没收完的那几秒（`set_uploading(..., stopping=)`，2026-09-27 复核 #210）：
  说明条改说 `STOPPING_LINE`（「正在停止上传，这场会被删掉」）。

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
- 灰着的键不说为什么；只有图标的键（播放、复制）悬停与读屏名就是名字；副标题、「怎么用」的说明一律不摆
  （2026-09-28 铁律 12，取代原先「置灰的键都挂 tooltip 说清为什么」）；
- 纯界面：一切动作只发信号，由页面（`activity/meetings_activity.py`）在线程里跟服务器打交道。
- 2026-10-15 用户：界面上不说 AI 怎么干的活（铁律 12 延伸）——「AI 正在转写并整理复盘」换成「正在转写并生成复盘。」，
  「说话人角色由 AI 推断」那一行、高亮时刻下面那行「AI 整理，未对上原话」、性质后面的「（AI 判定）」、
  说话人后面的「（AI 推断）」都不摆了（`present` 里那几样只剩明言AI 的工具读给模型）。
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

from bll.auth import features
from bll.brain import present
from bll.widgets.theme import T
from ui.styles.loader import refresh_style, set_btn_role
from ui.widgets.brain.status_chip import StatusChip
from ui.widgets.brain.visit_list import (
    STOPPING_LINE,
    UPLOADING_LABEL,
    TagFlow,
    is_note,
    play_block_reason,
)
from ui.widgets.flow_label import FlowLabel
from ui.widgets.line_icons import IconButton
from ui.widgets.segmented_tabs import SegmentedTabs

# ── 这一版电脑端的说法（与手机端不同的几处，理由见文件头） ─────────────────────

#: 详情上的字、页签、「摆不摆 / 点不点得了」的判据挪到 `bll/brain/meeting_view.py`（2026-10-26：网页版会话记录页
#: 摆同一套），这里转引；改一句两边一起变
from bll.brain.meeting_view import (  # noqa: E402,F401
    ALERTS_TITLE,
    ATTACHMENTS_EMPTY,
    ATTACHMENTS_FAILED,
    ATTACHMENTS_LOADING,
    ATTACHMENTS_TITLE,
    BACK_TO_PARENT,
    BUILD_CUSTOMER,
    CHAPTERS_TITLE,
    CHILD_CALL_LINK,
    CLIENT_MINUTES_LABEL,
    COLLAPSE,
    COPY_LABEL,
    DEBRIEF_MISSING_HEAD,
    DECISIONS_TITLE,
    DELETE_LABEL,
    EXPAND,
    FAILED_NO_REASON_TEXT,
    FINISH_LABEL,
    HAS_AUDIO_TEXT,
    IMPORTED_STUCK_TEXT,
    INFO_LABEL,
    ITEMS_TITLE,
    LINK_CUSTOMER,
    LOCAL_ONLY_TEXT,
    MINUTES_MISSING_TEXT,
    NO_AUDIO_TEXT,
    NOTE_DRAFT_TEXT,
    NOTE_TEXT_TITLE,
    NOTE_TODOS_TITLE,
    NOTE_TRANSCRIBING_TEXT,
    OPEN_ATTACHMENT,
    ORDER_CHECK_SKIPPED_TEXT,
    PLAY_LABEL,
    PPT_LABEL,
    PRECHECK_TITLE,
    RECORDING_STUCK_TEXT,
    RERUN_BUSY_LINE,
    RERUN_HELD_LINE,
    RERUN_LABEL,
    SUMMARY_EMPTY,
    TAB_LABELS,
    TRANSCRIBING_TEXT,
    TRANSCRIPT_FAILED,
    TRANSCRIPT_LOADING,
    TRANSCRIPT_TITLE,
    UNLINKED_TEXT,
    UPLOADING_BAR,
    call_breaks_text,
    can_rerun,
    is_imported,
    kind_code as _kind_code,
    normalize_tab,
    section_missing_line,
    tab_keys_for,
)


def _get(m: Any, key: str, default: Any = None) -> Any:
    if m is None:
        return default
    if isinstance(m, dict):
        return m.get(key, default)
    return getattr(m, key, default)


def _s(v: Any) -> str:
    return str(v).strip() if isinstance(v, str) else ""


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
    #: 手机 v0.30：复制对客纪要 / 下载汇报 PPT 交电脑上的程序打开（取、下载都归页面）
    copy_client_minutes_requested = Signal()
    ppt_requested = Signal()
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
        #: 岗位开不开「重新生成复盘」「删除」这两颗（页面 `set_feature_flags` 按 `bll/auth/features.py` 设，2026-11-02）：
        #: 用不了就根本不摆，不是灰着
        self._allow_rerun = True
        self._allow_delete = True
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
        # 播放 / 复制 2026-09-26 起是图标键（三角 / 两张纸）：悬停与读屏名都是「播放录音」「复制纪要」，
        # 灰着也不换（铁律 12）
        self._btn_play = IconButton("play", label=PLAY_LABEL)
        self._btn_play.clicked.connect(self.play_requested)
        self._btn_copy = IconButton("copy", label=COPY_LABEL)
        self._btn_copy.clicked.connect(self.copy_minutes_requested)
        self._btn_client = QPushButton(CLIENT_MINUTES_LABEL)
        self._btn_client.setObjectName("visitClientMinutesBtn")
        set_btn_role(self._btn_client, "outline")
        self._btn_client.clicked.connect(self.copy_client_minutes_requested)
        self._btn_ppt = QPushButton(PPT_LABEL)
        self._btn_ppt.setObjectName("visitPptBtn")
        set_btn_role(self._btn_ppt, "outline")
        self._btn_ppt.clicked.connect(self.ppt_requested)
        self._btn_finish = QPushButton(FINISH_LABEL)
        set_btn_role(self._btn_finish, "primary")
        self._btn_finish.clicked.connect(self.finish_requested)
        self._btn_rerun = QPushButton(RERUN_LABEL)
        self._btn_rerun.setObjectName("visitRerunBtn")
        set_btn_role(self._btn_rerun, "outline")
        self._btn_rerun.clicked.connect(self.rerun_requested)
        self._btn_delete = QPushButton(DELETE_LABEL)
        self._btn_delete.setObjectName("visitDeleteBtn")
        set_btn_role(self._btn_delete, "muted")
        self._btn_delete.clicked.connect(self.delete_requested)
        for b in (self._btn_play, self._btn_copy, self._btn_client, self._btn_ppt, self._btn_finish, self._btn_rerun):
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
            self._head_v.addWidget(_flow(call_breaks_text(len(breaks)), "visitWarnText"))

        # 正在从这台电脑上传的那一场：页面对它的写操作一律回「还在上传」，这两颗先灰着（复核 #38；灰着不说为什么）；
        # `set_uploading` 进出名单时重摆抬头，传完就放开
        uploading = self.is_uploading()
        if _get(m, "customer_id") is None:
            row = QHBoxLayout()
            row.addWidget(_flow(UNLINKED_TEXT, "visitWarnText"), 1)
            link = _link(LINK_CUSTOMER)
            link.clicked.connect(self.link_customer)
            if uploading:
                link.setEnabled(False)
            row.addWidget(link, 0, Qt.AlignmentFlag.AlignVCenter)
            self._head_v.addLayout(row)

        contact = _s(_get(m, "contact_name"))
        purpose = _s(_get(m, "visit_purpose"))
        summary = " · ".join([f"联系人 {contact}" if contact else "未指定联系人",
                              purpose or "未标注目的",
                              present.kind_label(_get(m, "conversation_kind"))])
        row = QHBoxLayout()
        row.addWidget(_flow(present.plain(summary), "visitDetailSummary"), 1)
        info = _link(INFO_LABEL)
        info.setEnabled(not uploading)
        info.clicked.connect(self.info_requested)
        row.addWidget(info, 0, Qt.AlignmentFlag.AlignVCenter)
        self._head_v.addLayout(row)

        facts = _get(m, "facts")
        facts_name = present.plain(facts.get("customer_name")) if isinstance(facts, dict) else ""
        if _s(_get(m, "status")) == "analyzed" and _get(m, "customer_id") is None and facts_name:
            bar = _Bar("accent")
            bar.v.addWidget(_flow(f"录音里提到客户「{facts_name}」，还没有建档关联。", "visitBarText"))
            # 「建档并关联」去客户页新建一家：这个岗位用不了「新建客户」就根本不摆这颗键（事实那一句照说，2026-11-02）
            if features.allowed("customers.new"):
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
        self._btn_play.setVisible(not note)
        self._btn_play.setEnabled(not uploading and not play_block_reason(m))
        self._btn_copy.setEnabled(status == "analyzed")
        for b in (self._btn_client, self._btn_ppt):
            b.setVisible(not note)
            b.setEnabled(status == "analyzed" and not uploading)
        # 「生成复盘」：超时被停的场；导入的场停在「录音中」也给（整份一次传上来，没有手机上的块；
        # 云端收到录音才能点）
        show_finish = not note and not local and (
            status == "stopped" or (status == "recording" and imported))
        self._btn_finish.setVisible(show_finish)
        has_audio = _get(m, "has_audio") is True
        self._btn_finish.setEnabled(show_finish and has_audio and not uploading)
        self._btn_rerun.setVisible(can_rerun(m) and self._allow_rerun)
        self._sync_rerun_busy()
        self._btn_delete.setVisible(self._allow_delete)
        self._btn_delete.setEnabled(not uploading)

    def set_feature_flags(self, *, rerun: bool, delete: bool) -> None:
        """页面按岗位设「重新生成复盘」「删除」摆不摆（`bll/auth/features.py` 的 `meetings.rerun` / `meetings.delete`，
        2026-11-02）：用不了的根本不摆。摆着一场就当场重排动作行。"""
        self._allow_rerun = bool(rerun)
        self._allow_delete = bool(delete)
        if self._m is not None:
            self._sync_actions()

    def _sync_rerun_busy(self) -> None:
        """「重新生成复盘」能不能点：页面正在跑这一场、或「不确定成没成」按住的那几分钟里灰着（不说为什么）。"""
        self._btn_rerun.setEnabled(not (self.is_rerun_busy() or self.is_rerun_held()))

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

    def _rerun_line(self) -> str:
        """那三处（失败、纪要没生成、复盘内容缺失）末尾的一句进度：按住的那几分钟里说可能还在跑，
        页面正在跑的那一两分钟里说正在生成（复核 #211）；按得动时什么都不说（不指路，铁律 12）。
        只对摆着那颗键的场说（`can_rerun`）。"""
        if not can_rerun(self._m):
            return ""
        state = self._rerun_state()
        if state == "held":
            return RERUN_HELD_LINE
        if state == "busy":
            return RERUN_BUSY_LINE
        return ""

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

    # ================================================================== 状态说明

    def _build_notes(self) -> None:
        _clear_layout(self._notes_v)
        m = self._m
        status = _s(_get(m, "status"))
        note = is_note(m)
        imported = is_imported(m)
        has_audio = _get(m, "has_audio") is True
        lines: List[Tuple[str, str]] = []
        audio = HAS_AUDIO_TEXT if has_audio else NO_AUDIO_TEXT
        if self.is_uploading():
            lines.append((STOPPING_LINE + "。" if self.is_stopping() else UPLOADING_BAR, "info"))
        elif _s(_get(m, "share_state")) == "local":
            lines.append((LOCAL_ONLY_TEXT, "info"))
        elif status == "transcribing":
            lines.append((NOTE_TRANSCRIBING_TEXT if note else TRANSCRIBING_TEXT, "info"))
        elif status in ("recording", "stopped") and note:
            lines.append((NOTE_DRAFT_TEXT, "info"))
        elif status == "recording" and imported:
            # 导入的场整份是从文件传上来的，看云端收没收到。没收到也用浅色：多半只是还在传（复核 #8）
            lines.append((IMPORTED_STUCK_TEXT + audio, "info"))
        elif status == "recording":
            lines.append((RECORDING_STUCK_TEXT, "info"))
        elif status == "stopped":
            lines.append((present.STOPPED_NOTE + audio, "warn"))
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
                # v0.30 顺序（同手机 App 纪要页、minutes.md 与 meeting_view）：摘要 → 纪要 → 来访客户 → 问答回顾
                # → 待跟进 → 我方承诺 → 高亮时刻 → 关系线索 → 成交信号 → 订单核对 → 复盘
                blocks = [self._overview_block(), self._minutes_block(), self._visitors_block(), self._qa_block(),
                          self._todos_block(), self._promises_block(), self._highlights_block(),
                          self._summary_block(), self._signals_block(), self._order_check_block(),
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
    def _section(title: str) -> Tuple[QWidget, QVBoxLayout]:
        """一节：只有标题（名字）。原先还能带一行副标题说明，2026-09-28 铁律 12 删掉。"""
        box = QWidget()
        box.setObjectName("visitSection")
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(T.px(6))
        v.addWidget(_label(title, "visitSectionTitle"))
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
        return w

    # ------------------------------------------------------------------ 复盘页签

    def _failed_block(self) -> QWidget:
        m = self._m
        bar = _Bar("error")
        bar.v.addWidget(_label("笔记整理失败" if is_note(m) else "复盘生成失败", "visitErrorTitle"))
        reason = present.plain(_get(m, "fail_reason")) or FAILED_NO_REASON_TEXT
        bar.v.addWidget(_flow(reason, "visitBarText"))
        line = self._rerun_line()
        if line:
            bar.v.addWidget(_flow(line, "visitMuted"))
        return bar

    def _minutes_block(self) -> Optional[QWidget]:
        m = self._m
        minutes = _get(m, "minutes")
        box, v = self._section(present.MINUTES_TITLE)
        if minutes is None:
            if _s(_get(m, "status")) != "analyzed":
                return None
            # 只说事实；跑着、按住的那几分钟里接一句进度（`_rerun_line`）。手机端原文还接
            # 「点下方「重新生成复盘」即可」那句指路，不照抄（铁律 12）
            v.addWidget(_flow(MINUTES_MISSING_TEXT + self._rerun_line(), "visitMuted"))
            return box
        warnings = present.warnings_of(minutes)
        topics = present.minutes_outline(m)
        self._warn_lines(v, warnings)
        if not topics and not warnings:
            v.addWidget(_flow(present.MINUTES_EMPTY, "visitMuted"))
        # v0.30：议题 + 要点（发言人是末尾的归属括注）；「定下的事」不再挂在纪要里（承诺单列、待办在待跟进、
        # 成交信号在成交信号那一节），同 meeting_view / 手机 App
        for title, detail, points in topics:
            v.addWidget(_flow(title, "visitTopicTitle"))
            if detail:
                v.addWidget(_flow(detail, "visitBody"))
            for p in points:
                v.addWidget(_flow(f"· {p}", "visitBody"))
        return box

    def _overview_block(self) -> Optional[QWidget]:
        """摘要（v0.30）：复盘页签第一块；老纪要没有就不摆。"""
        text = present.overview_text(_get(self._m, "minutes"))
        if not text:
            return None
        box, v = self._section(present.OVERVIEW_TITLE)
        v.addWidget(_flow(text, "visitBody"))
        return box

    def _visitors_block(self) -> Optional[QWidget]:
        lines = present.visitor_lines(_get(self._m, "minutes"))
        if not lines:
            return None
        box, v = self._section(present.VISITORS_TITLE)
        for line in lines:
            v.addWidget(_flow(line, "visitBody"))
        return box

    def _qa_block(self) -> Optional[QWidget]:
        """问答回顾（v0.30）：问答模式或本场问过明言才摆。"""
        m = self._m
        if not present.qa_shown(m):
            return None
        box, v = self._section(present.QA_TITLE)
        pairs = present.qa_pairs(m)
        if not pairs:
            v.addWidget(_flow(present.QA_EMPTY, "visitMuted"))
        for q, a in pairs:
            v.addWidget(_flow(q, "visitBody"))
            v.addWidget(_flow(a, "visitMuted"))
        return box

    def _promises_block(self) -> Optional[QWidget]:
        rows = present.promise_rows(_get(self._m, "minutes"))
        if not rows:
            return None
        box, v = self._section(present.PROMISES_TITLE)
        for row in rows:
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
        box, v = self._section(present.HIGHLIGHTS_TITLE)
        for row in rows:
            v.addWidget(self._note_row(row))
        return box

    def _signals_block(self) -> Optional[QWidget]:
        rows = present.signal_rows(_get(self._m, "deal_signals") or [])
        if not rows:
            return None
        box, v = self._section(present.SIGNALS_TITLE)
        for row in rows:
            v.addWidget(self._note_row(row))
        return box

    def _todos_block(self) -> Optional[QWidget]:
        m = self._m
        todos = [c for c in (_get(m, "cards") or []) if _get(c, "kind") == "todo"]
        if not todos:
            return None
        note = is_note(m)
        box, v = self._section(NOTE_TODOS_TITLE if note else present.FOLLOWUP_TITLE)
        for card in todos:
            cid = _get(card, "id")
            row = QHBoxLayout()
            row.setSpacing(T.px(8))
            box_ = QCheckBox()
            box_.setObjectName("visitTodoBox")
            box_.setChecked(_get(card, "resolved") is True)
            title = present.plain(_get(card, "title")) or "（这条待办没有标题）"
            box_.setAccessibleName(title)
            if isinstance(cid, int):
                # 勾没勾从框上现读，不靠 clicked 带过来的那个布尔：PySide2 上带默认参数的 lambda
                # 会接到无参的那个重载，checked 恒为 False（3.8 + PySide2 实跑抓到的）
                box_.clicked.connect(
                    lambda _c=False, c=cid, b=box_: self.todo_toggled.emit(c, b.isChecked()))
                self._todo_boxes[cid] = box_
            else:
                box_.setEnabled(False)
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
        hr.addWidget(_flow(ORDER_CHECK_SKIPPED_TEXT if skipped else present.ORDER_CHECK_TITLE,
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
        """「复盘内容缺失」那条的正文：只说事实（复核 #127 的几种指路 2026-09-28 铁律 12 删掉）；
        跑着、按住的那几分钟里接一句进度（`_rerun_line`）。"""
        return DEBRIEF_MISSING_HEAD + self._rerun_line()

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
                bar.v.addWidget(_flow(section_missing_line(sec.missing_text), "visitWarnText"))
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
        mid = self.mid()
        if self._tr_state == "" and mid is not None:
            self._tr_state = "loading"
            QTimer.singleShot(0, lambda m_=mid: self._want_transcript(m_))
        if self._tr_state == "loading":
            v.addWidget(_flow(TRANSCRIPT_LOADING, "visitMuted"))
        elif self._tr_state == "error":
            v.addWidget(_flow(f"{TRANSCRIPT_FAILED}{self._tr_error}", "visitErrorText"))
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

    # ------------------------------------------------------------------ 补充资料

    def _attachments_block(self) -> QWidget:
        box, v = self._section(ATTACHMENTS_TITLE)
        mid = self.mid()
        if self._att_state == "" and mid is not None:
            self._att_state = "loading"
            QTimer.singleShot(0, lambda m_=mid: self._want_attachments(m_))
        if self._att_state == "loading":
            v.addWidget(_flow(ATTACHMENTS_LOADING, "visitMuted"))
        elif self._att_state == "error":
            v.addWidget(_flow(f"{ATTACHMENTS_FAILED}{self._att_error}", "visitErrorText"))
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
            btn.clicked.connect(lambda _c=False, a=att: self.attachment_open.emit(a))
        else:
            btn.setEnabled(False)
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

    def section_titles(self) -> List[str]:
        return [w.text() for w in self._content.findChildren(QLabel)
                if w.objectName() == "visitSectionTitle" and w.isVisibleTo(self._body)]

    def status_text(self) -> str:
        chip = getattr(self, "_chip", None)
        return chip.text() if chip is not None and self._m is not None else ""
