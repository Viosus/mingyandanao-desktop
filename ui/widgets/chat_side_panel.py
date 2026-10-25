"""对话右侧的功能栏（用户反馈第 6 条）。

「现在会话界面的右侧完全可以放一些功能，比如插件、文本查看、和其他界面的交互等等」。

**什么时候出现**：这条反馈是在对话还是整页时提的；v0.2 把对话改成了左侧约 400px
的常驻栏，那个宽度里再塞一根右栏会把消息列压到没法读（实测 1280 窗口下加右栏会把
消息列压到 614px）。所以改成**把对话拖宽到 900px 以上才出现**——想用就拖宽，
不想用就不占地方。**v0.4.1 起这条作废**：不再按宽度自动露出（用户拍板：任何栏都只听自己的键），
那个宽度门槛 `MIN_CHAT_WIDTH` 从此只剩用例在读，2026-10-04 卡顿与瘦身第五波合并删了。

**放什么**（照反馈里点的三样）：
- 当前上下文：现在是哪一单、卡在哪一步、报价出了没——**每条可点跳转**（第 6 条的
  「和其他界面的交互」）；
- 本轮工具：这一轮 AI 调了哪些工具（「文本查看」的落点）。

原先中间还有一区「快捷动作」（`kb_entries` 里 `kind='action'` 的常用功能），2026-10-08 常用功能整个删了
（用户：「常用功能这个库直接删掉，用户的操作习惯可以 ai 总结直接存进个人记忆」），这一区随之去掉。
"""

from __future__ import annotations

import sys

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from bll import errtext
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role
from ui.widgets.flow_label import FlowLabel

#: 右栏自身的宽度
PANEL_WIDTH = 240


class ChatSidePanel(QFrame):
    """对话右侧的功能栏。默认隐藏，只听「功能栏」那颗键（v0.4.1 起不按宽度自动露出）。"""

    #: 请求跳转（与 PageActivity.navigate 同签名）
    navigate = Signal(str, object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("chatSidePanel")
        self.setFixedWidth(T.px(PANEL_WIDTH))
        #: None = 跟着宽度自动决定；True/False = 用户手动定死了（见 set_pinned）
        self._pinned: bool | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        host = QWidget()
        self._col = QVBoxLayout(host)
        self._col.setContentsMargins(T.px(12), T.px(14), T.px(12), T.px(14))
        self._col.setSpacing(T.px(14))
        scroll.setWidget(host)
        outer.addWidget(scroll)

        self._sections: dict[str, QVBoxLayout] = {}
        for key, caption in (("context", "当前上下文"),
                             ("tools", "本轮工具")):
            self._sections[key] = self._add_section(caption)
        self._col.addStretch()

        self.hide()

    def _add_section(self, caption: str) -> QVBoxLayout:
        cap = QLabel(caption)
        cap.setObjectName("sidePanelCaption")
        self._col.addWidget(cap)
        box = QVBoxLayout()
        box.setSpacing(T.px(4))
        self._col.addLayout(box)
        return box

    # ---------------------------------------------------------------- 显隐

    def sync_visibility(self, chat_width: int) -> bool:
        """v0.4.1 起**不再按宽度自动展开**（用户拍板：任何栏都不自动开启，
        全听各自的按钮）。这个方法只剩一件事：报告当前显隐，让按钮文案同步。
        `chat_width` 参数保留是为了不改一圈调用方的签名。
        """
        if self._pinned is not None:
            return bool(self._pinned)
        return not self.isHidden()

    def set_pinned(self, show: bool) -> None:
        """用户手动收/放。从此这根栏的显隐由他说了算，宽度不再自动覆盖。"""
        self._pinned = bool(show)
        self.setVisible(self._pinned)
        if self._pinned:
            self.refresh()

    # ---------------------------------------------------------------- 内容

    def refresh(self) -> None:
        """刷新「当前上下文」。**连不上库要说出来，不能静默**（2026-09-15）：

        公司库要登录才连（`db.company_db_login_gate`）之后，没登录时 `db.connect()` 抛
        DbUnavailable。原先这里 `except Exception: return`——侧栏就那么空着或挂着上一次的内容，
        人不知道是没订单、还是没登录、还是侧栏坏了。0.6.7/0.6.8 已带闸门发到真机，这是常态。
        现在：连不上库 → 「当前上下文」区只留一句原因；其它异常照旧不拖垮对话，但也留一句
        「侧栏读不出来」而不是什么都不说。（原先原因底下还挂一条「去设置页登录」的链接，
        2026-09-28 铁律 12 删：只为指路的跳转键不留。）
        """
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._show_only_note(f"读不到库：{errtext.said(exc)}")
            return
        except Exception as exc:  # noqa: BLE001 - 辅助面板失败不该拖垮对话，但要留一句话
            # 英文类名只进日志（铁律 6；2026-09-25 P9 复核查出原先「侧栏读不出来（RuntimeError）」上了屏）
            print(f"[chat_side_panel] 连库出错：{type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
            self._show_only_note(_UNREADABLE)
            return
        try:
            self._fill_context(conn)
        except Exception as exc:  # noqa: BLE001
            print(f"[chat_side_panel] 读侧栏出错：{type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
            self._show_only_note(_UNREADABLE)
            return
        finally:
            conn.close()

    def _show_only_note(self, text: str) -> None:
        """「当前上下文」清掉，只留一句话。"""
        _clear(self._sections["context"])
        self._sections["context"].addWidget(_note(text))

    def _fill_context(self, conn) -> None:
        """这一单是谁、卡在哪一步——只摆数据。

        2026-09-28 铁律 12：空库时原先那句「可以把单据直接拖进对话，或到资源页用「导入资料」」
        与「去资源页导入」那颗跳转键删了，只说「没有订单」；阶段摘要下面那颗「下一步」键
        （`next_hint`，与阶段底栏同一份）也删了——只为指路的跳转键不留。「看这一单的台账」留着：
        它打开的就是上面摆着的这一单（点数据开数据），不是指路。
        """
        from bll.workflow.stages import current_stage, stage_states

        box = self._sections["context"]
        _clear(box)

        from bll.auth import limits   # 只看标过「信息收集完全」的文件夹的账号（2026-10-20）：只摆他看得见的单

        row = conn.execute(
            "SELECT id, order_no, customer FROM orders WHERE 1 = 1" + limits.order_clause()
            + " ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if row is None:
            box.addWidget(_note("没有订单"))
            return

        # 2026-10-23 只用订单号：没号的单写「订单号：未提供」；跳过去按订单 id 进那一单的文件夹
        # （原先按号当关键词找，没号的单就找不着）
        who = row["customer"] or "未提供客户名"
        no = str(row["order_no"] or "").strip()
        box.addWidget(_note(f"{who}\n{no or '订单号：未提供'}"))
        box.addWidget(self._link("看这一单的台账", "orders", {"order_id": int(row["id"]), "focus": "folder"}))

        states = stage_states(conn)
        cur = current_stage(states)
        if cur is not None:
            box.addWidget(_note(f"当前：{cur.title}——{cur.detail}"))

    def set_tools(self, names: list[str]) -> None:
        """本轮 AI 调了哪些工具（「文本查看」的落点）。"""
        box = self._sections["tools"]
        _clear(box)
        if not names:
            box.addWidget(_note("这一轮没有调用工具"))
            return
        # 摆中文名（同工具条与确认卡那一份，`ToolStrip._NAME_ZH`）：原先摆的是工具码，人看到的是一串英文（铁律 6）
        from ui.widgets.chat_bubbles import ToolStrip

        for name in names[-8:]:
            box.addWidget(_note(f"· {ToolStrip._NAME_ZH.get(name, name)}"))   # noqa: SLF001

    def _link(self, caption: str, page: str, params: dict) -> QPushButton:
        btn = QPushButton(caption)
        set_btn_role(btn, "outline")
        btn.clicked.connect(
            lambda _=False, p=page, q=dict(params or {}): self.navigate.emit(p, q))
        btn.setCursor(btn.cursor())
        return btn


#: 侧栏自己读不出来时那一句（不是「没有」，是读不出来；原因只进日志）。
#: 2026-09-28 铁律 12：不再接「不等于没有内容。稍后再看，或直接问明言AI」
_UNREADABLE = "侧栏读不出来"


def _note(text: str) -> QWidget:
    label = FlowLabel(text)
    label.setObjectName("sidePanelNote")
    return label


def _clear(box: QVBoxLayout) -> None:
    while box.count():
        item = box.takeAt(0)
        w = item.widget()
        if w is not None:
            w.setParent(None)      # 先断父子，否则残影还在
            w.deleteLater()
