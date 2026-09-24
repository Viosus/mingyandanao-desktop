"""首页（2026-09-24 明言大脑电脑版改版，照抄得到大脑电脑版的主页）。

得到1 的主页自上而下：一个大会话框、「你还可以」一排五张卡、「笔记列表」。用户要的是：
- 会话框问的是**「有什么可以帮到你的吗？」**（`ui/widgets/prompt_box.py`）——发出去交给明言AI，
  右半边的 AI 栏展开（得到2 那样）；带附件时只放进对话、不替人按发送（附件那张卡上有
  「让 AI 读 / 解析入库」两条路，要人自己选）；
- 「你还可以」是**导出合同、图纸信息提取、添加客户信息、添加知识库**，留一个口子到五张
  （`activity/home_actions.py`）；
- 下面不是笔记列表，是**原接单页的数据库**——以卡片的样子列项目文件夹（资源页那一份，
  2026-09-24 改版第六步落地；这一步先放一句指路）。

几条口径：
- 本页**不查库**：会话框交给对话，卡片交给目标页，数据库那一块跟资源页共用同一份（当前单只有
  资源页一个主人）。所以首页建起来零副作用，自检与离屏测试随便建。
- 说话只在一处：卡片下面那一行 `_note`（结果、拒绝原因都写这儿，不弹窗）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from activity.home_actions import home_int, registry
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.drag_feedback import PageDragFeedback
from ui.widgets.prompt_box import PromptBox
from ui.widgets.quick_action_card import QuickActionCard, QuickActionRow


class HomeActivity(PageDragFeedback, PageActivity):
    page_key = "home"
    theme_key = "order"
    page_title = "首页"
    #: 测试时置 False：选文件、挑单的对话框只建不弹
    _exec_dialogs = True

    def _build(self) -> None:
        #: 壳层注入：把话（和附件）交给明言AI。返回空串 = 发出去了；非空 = 为什么没发
        self.ai_submitter = None
        #: 壳层注入：去明言AI 页接着写（带话与附件，不发）
        self.ai_expander = None
        #: 壳层注入：跳页并拿回一句中文结果（同对话页的 navigate_handler）
        self.navigate_handler = None
        #: 已注册的页面 key（壳层注入）；卡片按它决定显示哪几张
        self.available_pages: tuple = ()
        self._pick_note = ""

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setObjectName("homeScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        canvas = QWidget()
        canvas.setObjectName("homeCanvas")
        row = QHBoxLayout(canvas)
        row.setContentsMargins(T.px(24), T.px(16), T.px(24), T.px(24))
        row.addStretch()
        column = QWidget()
        column.setMaximumWidth(T.px(home_int("column_max_width")))
        col = QVBoxLayout(column)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(T.px(10))
        row.addWidget(column, stretch=1)
        row.addStretch()
        scroll.setWidget(canvas)
        outer.addWidget(scroll)

        self._prompt = PromptBox(max_lines=home_int("prompt_max_lines"))
        self._prompt.submitted.connect(self._on_submitted)
        self._prompt.expand_requested.connect(self._on_expand)
        col.addWidget(self._prompt)

        more = QLabel("你还可以")
        more.setObjectName("homeSectionTitle")
        col.addWidget(more)
        self._qa_row = QuickActionRow()
        col.addWidget(self._qa_row)
        self._note = QLabel("")
        self._note.setObjectName("homeNote")
        self._note.setWordWrap(True)
        self._note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._note.hide()
        col.addWidget(self._note)

        # 数据库那一块：项目文件夹卡片（资源页那一份，改版第六步接进来）。这一步先指路。
        head = QHBoxLayout()
        head.setContentsMargins(0, T.px(10), 0, 0)
        cap = QLabel("项目文件夹")
        cap.setObjectName("homeSectionTitle")
        head.addWidget(cap)
        head.addStretch()
        col.addLayout(head)
        self._db_note = QLabel("订单、文件与更改记录在「资源」里；项目文件夹的卡片视图接进首页之前，"
                               "先从那里看。")
        self._db_note.setProperty("class", "infoText")
        self._db_note.setWordWrap(True)
        col.addWidget(self._db_note)
        go = QPushButton("去资源")
        set_btn_role(go, "ghost")
        go.clicked.connect(lambda: self.go("orders"))
        head.addWidget(go)
        col.addStretch(1)
        self.setAcceptDrops(True)
        wire_button_cursors(self)
        self.rebuild_actions()

    # ---- 「你还可以」 ----

    def rebuild_actions(self) -> None:
        """按配置与已注册的页面重摆卡片（壳层把页面都建好之后调一次）。"""
        cards = []
        for action in registry(self.available_pages):
            card = QuickActionCard(action.key, action.title, action.subtitle, action.icon,
                                   tooltip=action.tooltip)
            card.clicked.connect(lambda _=False, k=action.key: self.run_quick_action(k))
            cards.append(card)
        self._qa_row.set_cards(cards)
        self._qa_row.setVisible(bool(cards))

    def quick_action_keys(self) -> list[str]:
        return [c.key for c in self._qa_row.cards]

    def run_quick_action(self, key: str) -> str:
        for action in registry(self.available_pages):
            if action.key == key:
                said = str(action.run(self) or "")
                self._say(said)
                return said
        said = f"「你还可以」里没有这一项（{key}）。"
        self._say(said)
        return said

    def _say(self, text: str) -> None:
        self._note.setText(text)
        self._note.setVisible(bool(text))

    # ---- 卡片 handler 要用的几样（见 home_actions） ----

    def go(self, page_key: str, params: dict | None = None) -> str:  # type: ignore[override]
        """跳页并拿回一句中文结果；壳层没注入时退回发信号（离屏单页测试）。"""
        handler = self.navigate_handler
        if callable(handler):
            return str(handler(page_key, params) or "")
        self.navigate.emit(page_key, params)
        return ""

    def ask_open_files(self, title: str, filters: str) -> list[str]:
        if not self._exec_dialogs:
            return []
        paths, _ = QFileDialog.getOpenFileNames(self, title, "", filters)
        return [str(p) for p in paths]

    def pick_order_id(self, what: str) -> int | None:
        """没有当前单时挑一单，返回它的**主键**；取消 / 挑不了返回 None（原因见 `last_pick_note`）。

        返回 id 不返回合同号（2026-09-24 对抗式复核 #2 / #7）：合同号可能是空的（补号失败、
        别的系统直接写库的老单），原先挑中这种单返回空串，调用方就当成「没有选订单」——
        人明明挑了一单，却被告知没挑。合同号也可能重、可能刚换过，按号交接会认错单。
        """
        self._pick_note = ""
        try:
            from bll.store import db, order_ops

            conn = db.connect()
            try:
                orders = order_ops.orders_for_selector(conn, [])
            finally:
                conn.close()
        except OSError as exc:
            # 列不出来不等于没有单（铁律）：说真原因
            self._pick_note = f"列不出订单，{what}没有做：{exc}"
            return None
        if not self._exec_dialogs:
            self._pick_note = (f"还没有当前单。先在资源页点中一单，再点「{what}」；"
                               "或者在这里挑一单。")
            return None
        from ui.widgets.order_picker_dialog import OrderPickerDialog

        dlg = OrderPickerDialog(orders, self, title=f"{what} · 挑一单",
                                confirm_text=what, why="还没有当前单，挑一单来做：")
        if not dlg.exec():
            self._pick_note = f"没有选订单，{what}没有做。"
            return None
        chosen = dlg.chosen() or {}
        try:
            return int(chosen["id"])
        except (KeyError, TypeError, ValueError):
            # 挑中了却没带出主键：说真原因，不说「没有选订单」（那是假话）
            self._pick_note = f"挑中的这一单没有带出编号，{what}没有做；到资源页点中那一单再试。"
            return None

    def last_pick_note(self) -> str:
        return self._pick_note

    # ---- 会话框 ----

    def _on_submitted(self, text: str, paths: list) -> None:
        submit = self.ai_submitter
        if not callable(submit):
            if text:
                self.ask_ai.emit(text)           # 单页跑时退回「只填不发」
            return
        said = str(submit(text, list(paths)) or "")
        if said:
            self._say(said)                      # 没发出去：话留在框里，原因写下面
            return
        self._prompt.clear()
        self._say("")

    def _on_expand(self, text: str, paths: list) -> None:
        """「展开」：去明言AI 页接着写。**只有交接成了才清框**（2026-09-24 对抗式复核 #3 / #15）。

        原先不管壳层那边填没填进去都清：对话框里还有人没发的半句、或者明言AI 正在回答时，
        壳层那边一个字没填，这边却把话和附件全清了——话就这么没了，而且一句都没说。
        现在与 `_on_submitted` 同一个口径：交接函数返回空串（或老写法的 None）= 交出去了，
        框才清；返回一句话 = 没交出去，话和附件都留着，原因写在下面。
        """
        expand = self.ai_expander
        if callable(expand):
            said = str(expand(text, list(paths)) or "")
            if said:
                self._say(said)
                return
            self._prompt.clear()
            self._say("")
        elif text:
            self.ask_ai.emit(text)

    def on_files_dropped(self, paths: list[str]) -> None:
        """拖到首页上的文件：挂进会话框交给明言AI（**不导入**——导入去资源页）。"""
        self._prompt.add_paths(paths)
        self._say(f"已附上 {len(paths)} 份文件，写一句要明言AI 做什么，再点发送。")

    def apply_params(self, params: dict) -> str:
        text = str((params or {}).get("prefill") or "").strip()
        if text:
            self._prompt.set_text(text)
            self._prompt.focus_input()
            return "已打开首页，话已经填在会话框里。"
        return "已打开首页。"

    def focus_prompt(self) -> None:
        self._prompt.focus_input()
