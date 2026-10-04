# -*- coding: utf-8 -*-
"""「会话记录」页的列表：按月份分组、电话子记录缩进挂在现场那场之下的「录音笔记卡」（2026-09-25 P8a）。

样子照得到大脑的笔记卡（`docs/明言大脑电脑版ui设计/得到2.png`）
------------------------------------------------------------------
- 顶上一行：加粗的标题（本场主题；没主题用客户名）、旁边一行淡字「客户 · 时间」、状态徽章、「···」；
- 一条灰色的播放条：画出来的播放键 + 「录音时长：N 分 M 秒」，右边「纪要」「转写」两个文字键
  （点了直接进详情的那个页签）；笔记（mode=note）没有录音，不摆这一条；
- 元信息行（电话录音 / 和谁谈）、转写中那句话或失败原因、主题标签、底下一排小标签 +
  右下角「9月23日 10:36 录音」与「查看解析 / 查看」。

口径
----
- **字全从 `bll.brain.present` 拿**（与手机端逐字对照，一处写、两页用）；服务器的自由文本
  （主题、标签、失败原因）先过 `present.plain()` 再上屏；**本控件里的标签一律按纯文字摆**
  （`Qt.TextFormat.PlainText`）——QLabel 缺省会把像 HTML 的字当富文本渲染，服务器给的
  `<b>`、`<a href>` 就会变成加粗、链接（2026-09-25 复核 R3#6）。悬停提示里放服务器的字
  一律走 `plain_tooltip()`（提示没有纯文字开关，只能转义）。
- 图形一律画（播放键、「···」、时间前那枚小钟）——铁律 5 禁的是文字里的象形字符，
  界面元素走 QPainter 不在此限；颜色画的时候现取主题 token，换主题不用重建。
- **灰着的键不说为什么**（2026-09-28 铁律 12，取代原先「置灰的键都挂 tooltip 说清为什么」）：播放、
  纪要、转写、「···」灰着就是灰着；只有图标的那两颗（播放、「···」）悬停与读屏名就是名字本身。
  `play_block_reason` 仍是播放能不能点的判据，页面在别的路上点到时拿它当结果的原因说（不接下一步）。
- 标题、淡字行被截短时悬停给全文（`tips.data_tip`：那是数据）。
- 父子归组与孤儿（父场不在本页）的判据只在 `present.group_children` 一处；本控件只负责摆。
- 纯界面：点了只发信号（打开 / 菜单 / 播放 / 加载更多），不碰服务器。

正在从这台电脑上传的那一场（2026-09-27 第二轮 S7）
--------------------------------------------------
服务器上那场已经建出来、录音还在路上：徽章写「上传中」（不走 `StatusChip.for_meeting`——服务器那边
它是「录音中」，照那个说就像是卡住了）、多一行 `UPLOADING_LINE`（进度，不再接「传完会自动提交生成复盘」），
「···」、播放、纪要、转写四颗键全灰（不说为什么）。哪几场在传只有页面知道，`set_items(uploading=)` 交进来；
页面那边的动作入口另有一道同样的闸（键灰着只是看得见，闸才是拦得住），拒的时候那一句就是这一行。

人按了「停止」、那一趟还没收完的几秒里（2026-09-27 S7 三次复核 #210）：那场不会再提交、会被删掉。
页面把这几场放进 `set_items(stopping=)`，卡片那一行换成 `STOPPING_LINE`（「正在停止上传，这场会被删掉」），
徽章照旧「上传中」（连接还没断干净）。
`stopping` 里的场即使不在 `uploading` 里也按上传中摆（收完之前它还是那一场正在传的录音）。
"""

from __future__ import annotations

import html
from typing import Any, Iterable, List, Optional, Sequence, Tuple

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QPainter, QPainterPath, QPolygonF
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from bll.brain import present
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role
from ui.widgets.brain.status_chip import StatusChip
from ui.widgets.flow_label import FlowLabel
from ui.widgets.line_icons import IconButton, paint_icon, token_color
from ui.widgets.press_feedback import press_offset
from ui.widgets.tips import data_tip, name_tip

#: 播放条右边两颗文字键
MINUTES_LINK = "纪要"
TRANSCRIPT_LINK = "转写"
#: 播放键（只有图标）的名字：悬停与读屏名都是它
PLAY_LABEL = "播放录音"
#: 只存手机的场，播放条上那句（数据：录音在哪）
LOCAL_BAR_TEXT = "录音还在手机上，没传到云端"
#: 「···」（只有图标）的名字
MORE_LABEL = "更多操作"
#: 放不了录音的原因（页面在别的路上点到时当结果说；不接「……之后才能回放」那种下一步，铁律 12）
PLAY_BLOCKED_STOPPED = "录音可能还在手机上补传，放不了"
PLAY_BLOCKED_TRANSCRIBING = "还在转写，放不了"
PLAY_BLOCKED_OTHER = "录音还没整理完，放不了"
#: 正在从这台电脑上传的那一场：徽章上的字、卡片上那一行（进度；页面拒动作时说的也是这一句，2026-09-27 S7）
UPLOADING_LABEL = "上传中"
UPLOADING_LINE = "录音正在从这台电脑上传"
#: 按了「停止」、还没收完的那一场（复核 #210）：不会再提交，会被删掉
STOPPING_LINE = "正在停止上传，这场会被删掉"
#: 转写中那一场卡片上那一行（进度）
TRANSCRIBING_LINE = "语音转写中，AI 正在整理复盘"
NOTE_TRANSCRIBING_LINE = "AI 正在整理这条笔记"


def _get(m: Any, key: str, default: Any = None) -> Any:
    if m is None:
        return default
    if isinstance(m, dict):
        return m.get(key, default)
    return getattr(m, key, default)


def _s(v: Any) -> str:
    return str(v).strip() if isinstance(v, str) else ""


def is_note(m: Any) -> bool:
    return _s(_get(m, "mode")) == "note"


def play_block_reason(m: Any) -> str:
    """这一场为什么放不了录音；放得了返回空串。列表的播放键与详情的「播放录音」共用这一份判据。

    **只有已复盘（analyzed）与复盘失败（failed）的场能放**，与手机端一致（`meeting_detail.dart`
    只在这两种状态出播放条）。2026-09-25 第二轮复核 C2：录音超时已停（stopped）的场一放，服务器就把
    当时已有的块拼成整场录音并记下来；手机上之后补传的那一段，在生成复盘时会被当成「已有整场录音」
    跳过、随后连块一起删掉——回放与留存的录音只剩半截，尾巴永久丢了。这条路手机端从来不走，别放开。
    """
    if is_note(m):
        return "笔记没有录音"
    if _s(_get(m, "share_state")) == "local":
        return "这场录音只在录音的手机上，还没上传，电脑上放不了"
    status = _s(_get(m, "status"))
    if status == "recording":
        return "录音还在进行，放不了"
    if _get(m, "has_audio") is not True:
        return "云端没有这场的录音"
    if status == "stopped":
        return PLAY_BLOCKED_STOPPED
    if status == "transcribing":
        return PLAY_BLOCKED_TRANSCRIBING
    if status not in ("analyzed", "failed"):
        return PLAY_BLOCKED_OTHER
    return ""


def minutes_ready(m: Any) -> bool:
    """「纪要」点得了没有（只有已复盘的场有纪要）。灰着不说为什么（铁律 12）。"""
    return _s(_get(m, "status")) == "analyzed"


def transcript_ready(m: Any) -> bool:
    """「转写」点得了没有（已复盘或复盘失败的场才有转写页签）。"""
    return _s(_get(m, "status")) in ("analyzed", "failed")


def duration_bar_text(m: Any) -> str:
    """播放条上的字：只存手机的场说清录音在哪；其余「录音时长：…」。
    时长只有现场实时录音、已结束的场才说得准（「约 N 分 M 秒」），其余「未提供」——判据在
    `present.recording_length_text`（2026-09-25 复核 R1#1：导入的、超时停的拿起止一减是编出来的数）。"""
    if _s(_get(m, "share_state")) == "local":
        return LOCAL_BAR_TEXT
    return "录音时长：" + present.recording_length_text(m)


def when_text(m: Any) -> str:
    """右下角那行时间：「9月23日 10:36 录音」；笔记写「记下」。"""
    return f"{present.when_label(_get(m, 'started_at'))} {'记下' if is_note(m) else '录音'}"


#: 判据挪到两页共用的 `ui/widgets/brain/plain_text.py`（第二轮复核：客户页漏了这一处）；
#: 名字留在这里，本模块与老调用方照旧 `from ui.widgets.brain.visit_list import plain_tooltip`
from ui.widgets.brain.plain_text import plain_tooltip  # noqa: E402,F401


# ── 小件 ──────────────────────────────────────────────────────────────────

class ElideLabel(QLabel):
    """一行放不下就在末尾收成省略号，全文在悬停里（标题、淡字行用；`tips.data_tip`：悬停里是数据）。

    不用普通 QLabel：不折行的 QLabel 最小宽度 = 整句话的宽度，一个长主题就把卡片撑得比
    对话栏开着时的工作区还宽（同首页 `_NoteLabel` 那条）。
    """

    def __init__(self, text: str = "", name: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        if name:
            self.setObjectName(name)
        self._full = ""
        self.setTextFormat(Qt.TextFormat.PlainText)          # 标题、淡字行都是服务器给的字
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.set_full_text(text)

    def set_full_text(self, text: str) -> None:
        self._full = str(text or "")
        data_tip(self, plain_tooltip(self._full))            # 全文是服务器的字：提示也按纯文字显示
        self.updateGeometry()
        self._fit()

    def full_text(self) -> str:
        return self._full

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.fontMetrics().horizontalAdvance(self._full) + T.px(4),
                     super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(min(T.px(40), self.sizeHint().width()), super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        shown = self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight,
                                              max(1, self.width()))
        if shown != self.text():
            self.setText(shown)


class MiniIcon(QWidget):
    """一枚小线条图标（时间前那枚小钟）。颜色画的时候现取主题。"""

    def __init__(self, name: str, token: str = "text.faint", parent: Optional[QWidget] = None,
                 *, size: int = 0) -> None:
        super().__init__(parent)
        self._name = name
        self._token = token
        side = int(size or T.px(12))
        self.setFixedSize(side, side)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            paint_icon(painter, QRectF(self.rect()), self._name, token_color(self._token))
        finally:
            painter.end()


class PlayMark(QAbstractButton):
    """播放条上那颗：一个实心圆里一个三角（得到那种）。置灰时圆变淡、悬停时换强调色。"""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        side = T.px(20)
        self.setFixedSize(side, side)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName("visitPlayMark")
        name_tip(self, PLAY_LABEL)          # 只有图形：悬停与读屏名就是名字，灰着也不换成原因

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.width(), self.height())

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            if not self.isEnabled():
                token = "text.faint"
            elif self.underMouse() or self.isDown():
                token = "accent.primary"
            else:
                token = "text.secondary"
            r = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(token_color(token))
            painter.drawEllipse(r)
            # 按下去三角往下挪一格、圆底不动（2026-09-26「按键会往里凹」，口径在 press_feedback）
            painter.translate(0, press_offset(self))
            cx, cy, s = r.center().x(), r.center().y(), r.width()
            tri = QPolygonF([QPointF(cx - s * 0.16, cy - s * 0.24),
                             QPointF(cx + s * 0.26, cy),
                             QPointF(cx - s * 0.16, cy + s * 0.24)])
            path = QPainterPath()
            path.addPolygon(tri)
            path.closeSubpath()
            painter.fillPath(path, token_color("bg.card"))
        finally:
            painter.end()

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


class _FlowLayout(QLayout):
    """放不下就折行的横排（标签用）。同 `choice_chips._FlowLayout` 的算法，PySide2 / PySide6 通用。"""

    def __init__(self, parent: Optional[QWidget] = None, *, spacing: int = 6) -> None:
        super().__init__(parent)
        self._items: List[Any] = []
        self._gap = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):  # noqa: N802
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):  # noqa: N802
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._arrange(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._arrange(rect, apply=True)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize(0, 0)
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def _arrange(self, rect: QRect, *, apply: bool) -> int:
        x0, y0 = rect.x(), rect.y()
        right = rect.right()
        x, y, line_h = x0, y0, 0
        for item in self._items:
            hint = item.sizeHint()
            nx = x + hint.width() + self._gap
            if nx - self._gap > right + 1 and line_h > 0:
                x, y = x0, y + line_h + self._gap
                nx = x + hint.width() + self._gap
                line_h = 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = nx
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y()


class TagFlow(QWidget):
    """一排小标签，放不下折行。`set_tags([(文字, objectName), ...])`。"""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._flow = _FlowLayout(self, spacing=T.px(6))
        self._labels: List[QLabel] = []
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_tags(self, tags: Iterable[Tuple[str, str]]) -> None:
        for lab in self._labels:
            self._flow.removeWidget(lab)
            lab.deleteLater()
        self._labels = []
        for text, name in tags:
            lab = QLabel(str(text), self)
            lab.setObjectName(name or "visitTag")
            lab.setTextFormat(Qt.TextFormat.PlainText)       # 标签是服务器给的字
            self._flow.addWidget(lab)
            self._labels.append(lab)
        self.updateGeometry()

    def texts(self) -> List[str]:
        return [lab.text() for lab in self._labels]

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._flow.heightForWidth(width)

    def sizeHint(self) -> QSize:  # noqa: N802
        total = sum(lab.sizeHint().width() for lab in self._labels) \
            + max(0, len(self._labels) - 1) * T.px(6)
        h = max([lab.sizeHint().height() for lab in self._labels] or [0])
        return QSize(total, h)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        w = max([lab.sizeHint().width() for lab in self._labels] or [0])
        return QSize(min(w, T.px(120)), self.heightForWidth(max(1, self.width())))


def _link_button(text: str, name: str = "visitBarLink") -> QPushButton:
    btn = QPushButton(text)
    btn.setObjectName(name)
    btn.setFlat(True)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    return btn


# ── 一张卡 ────────────────────────────────────────────────────────────────

class VisitCard(QFrame):
    """一场记录（或一条笔记）的卡片。点卡片发 `open_requested(mid, "")`。
    `uploading=True`：这一场的录音正从这台电脑上传（见文件头），徽章、那一行说明与四颗键跟着换；
    `stopping=True`：人按了「停止」、还没收完（复核 #210），同样按上传中摆，那一行与悬停换成停止的说法。"""

    open_requested = Signal(int, str)
    menu_requested = Signal(int)
    play_requested = Signal(int)

    def __init__(self, m: Any, *, depth: int = 0, orphan_of: Optional[int] = None,
                 uploading: bool = False, stopping: bool = False,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("visitCard")
        self.setProperty("child", "true" if depth else "false")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._m = m
        self._mid = _get(m, "id") if isinstance(_get(m, "id"), int) else None
        self._depth = int(depth)
        self._orphan_of = orphan_of
        self._stopping = bool(stopping)
        self._uploading = bool(uploading) or self._stopping
        name = present.customer_name_for(m)

        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(14), T.px(12), T.px(12), T.px(10))
        v.setSpacing(T.px(6))

        # 顶上一行：标题 + 淡字 + 状态 + 「···」
        top = QHBoxLayout()
        top.setSpacing(T.px(8))
        self._title = ElideLabel(present.plain(present.display_title(m, name)), "visitCardTitle")
        top.addWidget(self._title, 0, Qt.AlignmentFlag.AlignVCenter)
        self._sub = ElideLabel(present.plain(present.title_sub(m, name)), "visitCardSub")
        top.addWidget(self._sub, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addStretch(1)
        if self._uploading:
            self._chip = StatusChip(UPLOADING_LABEL, "accent")
        else:
            self._chip = StatusChip.for_meeting(m)
        top.addWidget(self._chip, 0, Qt.AlignmentFlag.AlignVCenter)
        self._more = IconButton("more", label=MORE_LABEL)
        self._more.clicked.connect(self._on_more)
        if self._uploading:
            self._more.setEnabled(False)
        top.addWidget(self._more, 0, Qt.AlignmentFlag.AlignVCenter)
        v.addLayout(top)

        # 灰色播放条（笔记没有录音，不摆）
        self._bar: Optional[QFrame] = None
        self._play: Optional[PlayMark] = None
        self._minutes_btn: Optional[QPushButton] = None
        self._transcript_btn: Optional[QPushButton] = None
        if not is_note(m):
            bar = QFrame()
            bar.setObjectName("visitPlayBar")
            bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            row = QHBoxLayout(bar)
            row.setContentsMargins(T.px(10), T.px(5), T.px(8), T.px(5))
            row.setSpacing(T.px(8))
            self._play = PlayMark(bar)
            self._play.setEnabled(not self._uploading and not play_block_reason(m))
            self._play.clicked.connect(self._on_play)
            row.addWidget(self._play, 0, Qt.AlignmentFlag.AlignVCenter)
            dur = ElideLabel(duration_bar_text(m), "visitPlayText")
            row.addWidget(dur, 1, Qt.AlignmentFlag.AlignVCenter)
            self._duration = dur
            self._minutes_btn = _link_button(MINUTES_LINK)
            self._minutes_btn.setEnabled(not self._uploading and minutes_ready(m))
            self._minutes_btn.clicked.connect(lambda _c=False: self._open("review"))
            row.addWidget(self._minutes_btn)
            self._transcript_btn = _link_button(TRANSCRIPT_LINK)
            self._transcript_btn.setEnabled(not self._uploading and transcript_ready(m))
            self._transcript_btn.clicked.connect(lambda _c=False: self._open("outline"))
            row.addWidget(self._transcript_btn)
            v.addWidget(bar)
            self._bar = bar

        # 元信息：电话录音（挂在记录 #P 之下）· 和 X 谈
        meta = present.plain(present.meta_line(m, orphan_of=orphan_of))
        self._meta: Optional[FlowLabel] = None
        if meta:
            self._meta = self._flow(meta, "visitMeta")
            v.addWidget(self._meta)

        status = _s(_get(m, "status"))
        self._note: Optional[FlowLabel] = None
        if self._uploading:
            self._note = self._flow(STOPPING_LINE if self._stopping else UPLOADING_LINE,
                                    "visitWorkingNote")
            v.addWidget(self._note)
        elif status == "transcribing" and _s(_get(m, "share_state")) != "local":
            # 进度（`present.transcribing_note` 后面还接「完成后自动更新」，是说明，不上屏，铁律 12）
            self._note = self._flow(NOTE_TRANSCRIBING_LINE if is_note(m) else TRANSCRIBING_LINE,
                                    "visitWorkingNote")
            v.addWidget(self._note)
        elif status == "failed":
            reason = present.plain(_get(m, "fail_reason"))
            if reason:
                self._note = self._flow(reason, "visitFailNote")
                v.addWidget(self._note)

        topics = present.topic_tags(m)
        self._topics: Optional[TagFlow] = None
        if topics:
            self._topics = TagFlow()
            self._topics.set_tags([(present.plain(t), "visitTopicTag") for t in topics])
            v.addWidget(self._topics)

        # 底下一排：小标签（目的 / 性质 / 导入录音 / 笔记）+ 右下角时间 + 查看
        bottom = QHBoxLayout()
        bottom.setSpacing(T.px(6))
        self._tags = TagFlow()
        self._tags.set_tags([(present.plain(t), "visitTag") for t in present.tags(m)])
        bottom.addWidget(self._tags, 1)
        bottom.addWidget(MiniIcon("history", "text.faint"), 0, Qt.AlignmentFlag.AlignVCenter)
        self._when = QLabel(when_text(m))
        self._when.setObjectName("visitWhen")
        self._when.setTextFormat(Qt.TextFormat.PlainText)
        bottom.addWidget(self._when, 0, Qt.AlignmentFlag.AlignVCenter)
        self._open_label = QLabel(present.open_label(m))
        self._open_label.setObjectName("visitOpenLink")
        self._open_label.setTextFormat(Qt.TextFormat.PlainText)
        bottom.addWidget(self._open_label, 0, Qt.AlignmentFlag.AlignVCenter)
        v.addLayout(bottom)

        self.setToolTip("")

    @staticmethod
    def _flow(text: str, name: str) -> FlowLabel:
        lab = FlowLabel(text)
        lab.setObjectName(name)
        lab.setTextFormat(Qt.TextFormat.PlainText)           # 元信息、失败原因是服务器给的字
        # 卡片整张可点：正文不接鼠标，点在字上也算点卡片
        lab.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        lab.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        return lab

    # ------------------------------------------------------------------ 查（页面与测试用）

    def meeting(self) -> Any:
        return self._m

    def mid(self) -> Optional[int]:
        return self._mid

    def depth(self) -> int:
        return self._depth

    def title_text(self) -> str:
        return self._title.full_text()

    def sub_text(self) -> str:
        return self._sub.full_text()

    def status_text(self) -> str:
        return self._chip.text()

    def meta_text(self) -> str:
        return self._meta.text() if self._meta is not None else ""

    def note_text(self) -> str:
        return self._note.text() if self._note is not None else ""

    def tag_texts(self) -> List[str]:
        return self._tags.texts()

    def topic_texts(self) -> List[str]:
        return self._topics.texts() if self._topics is not None else []

    def bar_text(self) -> str:
        return self._duration.full_text() if self._bar is not None else ""

    def when_text(self) -> str:
        return self._when.text()

    def play_button(self) -> Optional[PlayMark]:
        return self._play

    def minutes_button(self) -> Optional[QPushButton]:
        return self._minutes_btn

    def transcript_button(self) -> Optional[QPushButton]:
        return self._transcript_btn

    def more_button(self) -> IconButton:
        return self._more

    def is_uploading(self) -> bool:
        """这一场是不是正从这台电脑上传（建卡时页面交进来的；按了停止、还没收完的也算）。"""
        return self._uploading

    def is_stopping(self) -> bool:
        """这一场是不是按了「停止」、还没收完（复核 #210）。"""
        return self._stopping

    # ------------------------------------------------------------------ 点

    def _open(self, tab: str = "") -> None:
        if self._mid is not None:
            self.open_requested.emit(self._mid, tab)

    def _on_more(self) -> None:
        # 键盘上的菜单键也走这里：上传中那颗「···」灰着，菜单键同样不出菜单
        if self._mid is not None and not self._uploading:
            self.menu_requested.emit(self._mid)

    def _on_play(self) -> None:
        if self._mid is not None:
            self.play_requested.emit(self._mid)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.pos()):
            self._open("")
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self._open("")
            event.accept()
            return
        if event.key() == Qt.Key.Key_Menu:
            self._on_more()
            event.accept()
            return
        super().keyPressEvent(event)


# ── 整张列表 ──────────────────────────────────────────────────────────────

#: 筛掉的卡片最多藏着留多少张（2026-10-04）：搜索清空时直接摆回来不用重建；一张十几个控件，不一路攒着
_PARK_LIMIT = 200


def _snapshot(m: Any) -> Any:
    """一场的样子（比较用），抄一份浅拷贝：页面会原地改那一份（提交生成复盘后 `m.status = new`
    再重摆），只记着对象本身的话，改完与改前「一样」，卡片就停在旧状态上。
    字典抄字典；`MeetingSummary` 这类对象抄它的字段表；都不是的按对象本身比。"""
    if isinstance(m, dict):
        return dict(m)
    fields = getattr(m, "__dict__", None)
    if isinstance(fields, dict):
        return (type(m), dict(fields))
    return m


def _card_sig(m: Any, depth: int, orphan_of: Optional[int], sending: bool, halting: bool) -> tuple:
    """一张卡片长什么样只看这几样：这一场服务器回来的那一份、缩进、挂在谁下面、在不在传 / 在不在停。"""
    return (_get(m, "id"), _snapshot(m), int(depth), orphan_of, bool(sending), bool(halting))


def _discard_widget(w: QWidget) -> None:
    w.hide()
    w.deleteLater()


class VisitList(QScrollArea):
    """月份分组 + 父子缩进的卡片列表，末尾一颗「加载更多」。`set_items(已筛好的那几场)`。"""

    open_requested = Signal(int, str)
    menu_requested = Signal(int)
    play_requested = Signal(int)
    more_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("visitList")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("visitListBody")
        self._v = QVBoxLayout(body)
        self._v.setContentsMargins(0, 0, T.px(4), T.px(12))
        self._v.setSpacing(T.px(8))
        self._rows = QVBoxLayout()
        self._rows.setSpacing(T.px(8))
        self._v.addLayout(self._rows)
        self._more_btn = QPushButton("加载更多")
        self._more_btn.setObjectName("visitLoadMore")
        set_btn_role(self._more_btn, "muted")
        self._more_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._more_btn.clicked.connect(self.more_requested)
        self._more_btn.hide()
        self._v.addWidget(self._more_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        self._v.addStretch(1)
        self.setWidget(body)
        self._cards: List[VisitCard] = []
        self._months: List[QLabel] = []
        self._sig: List[Any] = []
        #: 筛掉的卡片（场 id -> 卡片），藏着留着；按放进来的先后排，多了先扔最早的（见 `set_items`）
        self._parked: dict = {}

    # ------------------------------------------------------------------ 摆

    def set_items(self, items: Sequence[Any], *, today=None, force: bool = False,
                  uploading: Iterable[int] = (), stopping: Iterable[int] = ()) -> None:
        """按父子归组、按月份分组重摆。滚动位置尽量保住（轮询刷新时不跳回顶上）。

        摆的东西跟上一次一模一样（轮询回来什么都没变）就什么都不动：每 8 秒整排重建一次，
        悬停、焦点会跟着跳。判据是每一张卡片自己的样子（见 `_card_sig`）：这一场服务器回来的那一份、
        缩进层级、挂在哪一场下面，以及在不在 `uploading`（正从这台电脑上传的那几场）里——传完了卡片要换回来；
        在不在 `stopping`（按了「停止」、还没收完的那几场，复核 #210）里——那一行要换成停止的说法。

        **按场比、只重建变了的那几张**（2026-10-04）：原先任何一场变了就整排拆掉重建（30 场 94 ms、
        100 场 314 ms，每张卡片十几个控件逐个抛光），搜索框每敲一个字也是整排重建。现在：
        没变的卡片原样留着、只是重新排进去；筛掉的卡片藏起来留着（换回来时不用再建）；
        「加载更多」只建新的那几张。月份组头与父子缩进照旧每次按这一批重新排。
        `force=True` 照旧整排重建。
        """
        items = list(items)
        stop = set(stopping or ())
        up = set(uploading or ()) | stop

        def sending(m: Any) -> bool:
            mid = _get(m, "id")
            return isinstance(mid, int) and mid in up

        def halting(m: Any) -> bool:
            mid = _get(m, "id")
            return isinstance(mid, int) and mid in stop

        plan = []
        last_month = None
        for m, depth, orphan_of in present.group_children(items):
            if depth == 0:
                month = present.month_key(_get(m, "started_at"), today=today)
                if month != last_month:
                    plan.append(("month", month))
                    last_month = month
            plan.append(("card", m, depth, orphan_of, sending(m), halting(m)))
        sig = [("month", e[1]) if e[0] == "month" else ("card", _card_sig(*e[1:])) for e in plan]
        if not force and sig == self._sig and len(self._cards) == len(items):
            return
        self._sig = sig
        bar = self.verticalScrollBar()
        keep = bar.value()

        if force:
            self._clear()
            self._drop_parked()
        # 现有的卡片按场收进池子（没有 id 的卡片打不开，也认不出是哪一场，照旧重建）；组头按字收
        pool = dict(self._parked)
        self._parked = {}
        for card in self._cards:
            if card.mid() is not None and card.mid() not in pool:
                pool[card.mid()] = card
            else:
                _discard_widget(card)
        months = {}
        for head in self._months:
            months.setdefault(head.text(), []).append(head)
        self._take_rows()
        self._cards = []
        self._months = []

        for entry in plan:
            if entry[0] == "month":
                spare = months.get(entry[1])
                head = spare.pop() if spare else None
                if head is None:
                    head = QLabel(entry[1])
                    head.setObjectName("visitMonth")
                    head.setTextFormat(Qt.TextFormat.PlainText)
                self._rows.addWidget(head)
                head.show()
                self._months.append(head)
                continue
            _tag, m, depth, orphan_of, is_sending, is_halting = entry
            mid = _get(m, "id")
            card_sig = _card_sig(m, depth, orphan_of, is_sending, is_halting)
            card = pool.pop(mid, None) if isinstance(mid, int) else None
            if card is not None and getattr(card, "_list_sig", None) != card_sig:
                _discard_widget(card)
                card = None
            if card is None:
                card = VisitCard(m, depth=depth, orphan_of=orphan_of, uploading=is_sending,
                                 stopping=is_halting)
                card._list_sig = card_sig                      # noqa: SLF001
                card.open_requested.connect(self.open_requested)
                card.menu_requested.connect(self.menu_requested)
                card.play_requested.connect(self.play_requested)
            else:
                card._m = m                                    # noqa: SLF001 - 同一场的新那一份（菜单 / 打开拿它）
            if depth:
                wrap = QHBoxLayout()
                wrap.setContentsMargins(T.px(24), 0, 0, 0)
                wrap.addWidget(card)
                self._rows.addLayout(wrap)
            else:
                self._rows.addWidget(card)
            card.show()
            self._cards.append(card)

        # 这一批里没有的：筛掉的藏起来留着（搜索清空、换回「全部」时直接摆回来），多了才扔
        for mid, card in pool.items():
            card.hide()
            self._parked[mid] = card
        while len(self._parked) > _PARK_LIMIT:
            _discard_widget(self._parked.pop(next(iter(self._parked))))
        for spare in months.values():
            for head in spare:
                _discard_widget(head)

        def restore() -> None:
            bar.setValue(min(keep, bar.maximum()))

        restore()
        QTimer.singleShot(0, restore)

    def _take_rows(self) -> None:
        """把卡片与组头从排列里拿出来（不删控件，下一步按新顺序摆回去）；缩进用的那层小排列删掉。"""
        def take(layout) -> None:
            while layout.count():
                item = layout.takeAt(0)
                inner = item.layout()
                if inner is not None:
                    take(inner)
                    inner.deleteLater()
        take(self._rows)

    def _drop_parked(self) -> None:
        for card in self._parked.values():
            _discard_widget(card)
        self._parked = {}

    def _clear(self) -> None:
        def drop(layout) -> None:
            while layout.count():
                item = layout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.hide()
                    w.deleteLater()
                elif item.layout() is not None:
                    drop(item.layout())
                    item.layout().deleteLater()
        drop(self._rows)
        self._cards = []
        self._months = []

    def set_more(self, text: str = "", *, visible: bool = False, enabled: bool = True) -> None:
        """末尾那颗「加载更多（共 N 场）」。灰着不说为什么（铁律 12）。"""
        self._more_btn.setText(text or "加载更多")
        self._more_btn.setEnabled(bool(enabled))
        self._more_btn.setVisible(bool(visible))

    # ------------------------------------------------------------------ 查

    def cards(self) -> List[VisitCard]:
        return list(self._cards)

    def card_for(self, mid: int) -> Optional[VisitCard]:
        for c in self._cards:
            if c.mid() == mid:
                return c
        return None

    def month_headers(self) -> List[str]:
        return [h.text() for h in self._months]

    def first_meeting(self) -> Any:
        return self._cards[0].meeting() if self._cards else None

    def more_button(self) -> QPushButton:
        return self._more_btn
