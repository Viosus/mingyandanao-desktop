"""对话右侧的功能栏（用户反馈第 6 条）。

「现在会话界面的右侧完全可以放一些功能，比如插件、文本查看、和其他界面的交互等等」。

**什么时候出现**：这条反馈是在对话还是整页时提的；v0.2 把对话改成了左侧约 400px
的常驻栏，那个宽度里再塞一根右栏会把消息列压到没法读（实测 1280 窗口下加右栏会把
消息列压到 614px）。所以改成**把对话拖宽到 900px 以上才出现**——想用就拖宽，
不想用就不占地方。

**放什么**（照反馈里点的三样）：
- 当前上下文：现在是哪一单、卡在哪一步、报价出了没——**每条可点跳转**（第 6 条的
  「和其他界面的交互」）；
- 快捷动作：`kb_entries` 里 `kind='action'` 的条目。这是「插件」的可维护形态——
  不做真正的脚本插件（与「规则 > AI、人在环」冲突且维护成本高，已在 kb 页留档），
  退化成「记下来的常用操作」，点一下就执行；
- 本轮工具：这一轮 AI 调了哪些工具（「文本查看」的落点）。

顺带把 `kb_entries.action_json` 用起来——那一列建了从来没人写过。
"""

from __future__ import annotations

import json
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

from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.flow_label import FlowLabel

#: 低于这个对话宽度就不显示右栏（再窄消息列就没法读了）
#: 自动露出右栏的对话宽度门槛。
#: 2026-08-29 从 900 降到 700（用户反馈第 3 条）：900 太高，实际几乎见不到这根栏。
#: 现在另有一枚「功能栏」按钮可以**手动**叫出来，自动门槛只是个默认值。
MIN_CHAT_WIDTH = 700

#: 右栏自身的宽度
PANEL_WIDTH = 240


class ChatSidePanel(QFrame):
    """对话右侧的功能栏。默认隐藏，对话够宽时才露出来。"""

    #: 请求跳转（与 PageActivity.navigate 同签名）
    navigate = Signal(str, object)
    #: 请求把一句话丢进输入框
    ask = Signal(str)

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
                             ("actions", "快捷动作"),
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
        """刷新两个区。**连不上库要说出来，不能静默**（2026-09-15）：

        公司库要登录才连（`db.company_db_login_gate`）之后，没登录时 `db.connect()` 抛
        DbUnavailable。原先这里 `except Exception: return`——侧栏就那么空着或挂着上一次的内容，
        人不知道是没订单、还是没登录、还是侧栏坏了。0.6.7/0.6.8 已带闸门发到真机，这是常态。
        现在：连不上库 → 「当前上下文」区只留一句原因 + 一条去登录的链接；其它异常照旧
        不拖垮对话，但也留一句「侧栏读不出来」而不是什么都不说。
        """
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._show_only_note(f"读不到库：{exc}", link=("去设置页登录", "settings", {}))
            return
        except Exception as exc:  # noqa: BLE001 - 辅助面板失败不该拖垮对话，但要留一句话
            # 英文类名只进日志（铁律 6；2026-09-25 P9 复核查出原先「侧栏读不出来（RuntimeError）」上了屏）
            print(f"[chat_side_panel] 连库出错：{type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
            self._show_only_note(_UNREADABLE)
            return
        try:
            self._fill_context(conn)
            self._fill_actions(conn)
        except Exception as exc:  # noqa: BLE001
            print(f"[chat_side_panel] 读侧栏出错：{type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
            self._show_only_note(_UNREADABLE)
            return
        finally:
            conn.close()

    def _show_only_note(self, text: str, *, link: tuple | None = None) -> None:
        """两个区都清掉，只在「当前上下文」留一句话（可选一条链接）。"""
        for key in ("context", "actions"):
            _clear(self._sections[key])
        box = self._sections["context"]
        box.addWidget(_note(text))
        if link is not None:
            label, page, params = link
            box.addWidget(self._link(label, page, params))

    def _fill_context(self, conn) -> None:
        from bll.workflow.stages import current_stage, stage_states

        box = self._sections["context"]
        _clear(box)

        row = conn.execute(
            "SELECT contract_no, customer FROM orders ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if row is None:
            box.addWidget(_note("库里还没有订单。可以把单据直接拖进对话，或到资源页用「导入资料」。"))
            # 原先指向 chat 自己（2026-09-25 P9 查出）：点了只调对话页 apply_params，回的那句又被壳层
            # 丢掉，界面上什么都不变。去资源页的「导入资料」（对话留在右边，走 _go_keep_chat）
            box.addWidget(self._link("去资源页导入", "orders", {"focus": "import"}))
            return

        who = row["customer"] or "未提供客户名"
        no = row["contract_no"] or "未提供合同号"
        box.addWidget(_note(f"{who}\n{no}"))
        box.addWidget(self._link("看这一单的台账", "orders", {"keyword": no}))

        states = stage_states(conn)
        cur = current_stage(states)
        if cur is not None:
            box.addWidget(_note(f"当前：{cur.title}——{cur.detail}"))
            if cur.next_hint:
                page, params = cur.hint_target
                box.addWidget(self._link(cur.next_hint, page, params))

    def _fill_actions(self, conn) -> None:
        """快捷动作：kb_entries 里 kind='action' 的条目。

        这是「插件」的可维护形态——不做真正的脚本插件（与「规则 > AI、人在环」
        冲突且维护成本高），退化成「记下来的常用操作」。
        """
        box = self._sections["actions"]
        _clear(box)

        try:
            rows = conn.execute(
                "SELECT title, body, action_json FROM kb_entries"
                " WHERE kind = 'action' ORDER BY updated_at DESC LIMIT 8").fetchall()
        except Exception as exc:  # noqa: BLE001
            # **列不出不等于没有**（2026-09-25 P9 验收查出）：原先吞掉异常、照「一条都没有」说
            # 「还没有记下常用操作」——库里明明记着，人却被告知没有、还被指去重新建一遍
            print(f"[chat_side_panel] 读常用操作出错：{type(exc).__name__}: {exc}",
                  file=sys.stderr, flush=True)
            box.addWidget(_note("常用操作这会儿读不出来，不等于没有记下。稍后再看，或到知识库「记录库」里找。"))
            box.addWidget(self._link("去记录库", "kb", {}))
            return

        if not rows:
            box.addWidget(_note(
                "还没有记下常用操作。在记录库里新建「常用功能」条目，就会出现在这里。"))
            box.addWidget(self._link("去记录库", "kb", {}))
            return

        for r in rows:
            try:
                action = json.loads(r["action_json"] or "{}")
            except ValueError:
                action = {}
            page = str(action.get("page") or "")
            if page:
                box.addWidget(self._link(r["title"], page, action.get("params") or {}))
            else:
                # 没绑页面的条目就当一句话丢给 AI（body 里写的是要它做什么）
                text = str(r["body"] or r["title"])
                btn = QPushButton(r["title"])
                set_btn_role(btn, "muted")
                btn.setToolTip(text[:120])
                btn.clicked.connect(lambda _=False, t=text: self.ask.emit(t))
                box.addWidget(btn)
        wire_button_cursors(self)

    def set_tools(self, names: list[str]) -> None:
        """本轮 AI 调了哪些工具（「文本查看」的落点）。"""
        box = self._sections["tools"]
        _clear(box)
        if not names:
            box.addWidget(_note("这一轮还没有调用工具。"))
            return
        for name in names[-8:]:
            box.addWidget(_note(f"· {name}"))

    def _link(self, caption: str, page: str, params: dict) -> QPushButton:
        btn = QPushButton(caption)
        set_btn_role(btn, "outline")
        btn.clicked.connect(
            lambda _=False, p=page, q=dict(params or {}): self.navigate.emit(p, q))
        btn.setCursor(btn.cursor())
        return btn


#: 侧栏自己读不出来时那一句（不是「没有」，是这会儿读不出来；原因只进日志）
_UNREADABLE = "侧栏这会儿读不出来，不等于没有内容。稍后再看，或直接问明言AI。"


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
