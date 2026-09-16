"""常用功能与索引栏：展开时夹在对话与工作区之间的第三栏（用户反馈第 6 条）。

「给"常用功能和索引"做一个侧边栏，只不过展开的时候夹在 ai 会话界面和功能界面中间」。

三段内容：
1. **索引**——客户 → 订单 → 单据 的可点树。77 个客户的单据挤在一个库里的现实
   （2026-08-29 实测）使这棵树很有用：点客户就把订单页筛到他名下。
2. **当前阶段**——现在卡在哪一步、下一步去哪。
3. **常用功能**——`kb_entries` 里 `kind='action'` 的条目（第 8 条在记录库页管理，
   这里点了就跳）。这是「插件」的可维护形态：不做脚本插件（与「规则 > AI、
   人在环」冲突），退化成记下来的常用操作。

与 `chat_side_panel.py` 的分工：那根栏留在对话页内管「本轮工具」（对话专属），
本栏是**跨页面常驻**的第三栏。宽度约束由 main_window 统一管（这里不设
setFixedWidth——定死宽度的控件在 QSplitter 里拖不动）。

树节点纯文字、无图形记号（铁律 5）。**别在 __init__ 里 hide()**：
隐藏的 splitter 子控件宽度恒为 0，三元素 setSizes 会白写。
"""

from __future__ import annotations

import json

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui.styles.loader import set_btn_role, wire_button_cursors


class IndexPanel(QFrame):
    """中间栏本体。信号签名与 PageActivity.navigate 一致，壳层直接接 _go。"""

    navigate = Signal(str, object)
    ask = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("indexPanel")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        self._col = QVBoxLayout(inner)
        self._col.setContentsMargins(10, 12, 10, 12)
        self._col.setSpacing(8)
        scroll.setWidget(inner)
        outer.addWidget(scroll)

        cap = QLabel("索引")
        cap.setProperty("class", "panelCaption")
        self._col.addWidget(cap)

        # 搜索栏（用户反馈 v0.4 第 2 条）。纯前端过滤不重查库——
        # 树本来就是全量建好的，77 个客户扫一遍毫秒级。
        self._search = QLineEdit()
        self._search.setPlaceholderText("搜客户或合同号…")
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self._apply_filter)
        self._col.addWidget(self._search)

        self._tree = QTreeWidget()
        self._tree.setHeaderHidden(True)
        self._tree.itemClicked.connect(self._on_tree_click)
        self._col.addWidget(self._tree, stretch=1)

        self._stage_cap = QLabel("当前阶段")
        self._stage_cap.setProperty("class", "panelCaption")
        self._col.addWidget(self._stage_cap)
        self._stage_note = QLabel("")
        self._stage_note.setProperty("class", "infoText")
        self._stage_note.setWordWrap(True)
        self._col.addWidget(self._stage_note)
        self._stage_btn = QPushButton("")
        set_btn_role(self._stage_btn, "ghost")
        self._stage_btn.hide()
        self._col.addWidget(self._stage_btn)

        self._actions_cap = QLabel("常用功能")
        self._actions_cap.setProperty("class", "panelCaption")
        self._col.addWidget(self._actions_cap)
        self._actions_box = QVBoxLayout()
        self._actions_box.setSpacing(4)
        self._col.addLayout(self._actions_box)
        self._col.addStretch()
        wire_button_cursors(self)

    # ------------------------------------------------------------ 刷新

    def refresh(self) -> None:
        """全量重读。调用时机：展开这根栏时、阶段变化时（壳层负责）。"""
        try:
            from bll.store import db

            conn = db.connect()
        except OSError as exc:
            # 「打不开数据库。」四个字没有原因——没登录时人不知道该去登录（2026-09-15）
            self._stage_note.setText(f"打不开数据库：{exc}")
            return
        try:
            self._fill_tree(conn)
            self._fill_stage(conn)
            self._fill_actions(conn)
        finally:
            conn.close()

    # ---- 索引树 ----

    def _fill_tree(self, conn) -> None:
        self._tree.clear()
        # 客户名册以任务单为准（订单表只有 1 行而任务单来自 77 个客户——
        # 索引树要贴着数据的现实长）
        customers = [r[0] for r in conn.execute(
            "SELECT DISTINCT customer FROM task_sheets"
            " WHERE TRIM(customer) <> '' ORDER BY customer")]
        orders = {r["customer"]: r for r in conn.execute(
            "SELECT customer, contract_no, project_name FROM orders")}

        if not customers and not orders:
            root = QTreeWidgetItem(["库里还没有单据"])
            self._tree.addTopLevelItem(root)
            return

        for name in customers:
            node = QTreeWidgetItem([name])
            node.setData(0, Qt.ItemDataRole.UserRole, ("orders", {"keyword": name}))
            order = orders.get(name)
            if order is not None and order["contract_no"]:
                sub = QTreeWidgetItem([f"合同 {order['contract_no']}"])
                sub.setData(0, Qt.ItemDataRole.UserRole,
                            ("orders", {"keyword": order["contract_no"]}))
                node.addChild(sub)
            n = conn.execute("SELECT COUNT(*) FROM task_sheets WHERE customer = ?",
                             (name,)).fetchone()[0]
            if n:
                sub = QTreeWidgetItem([f"任务单 {n} 张"])
                sub.setData(0, Qt.ItemDataRole.UserRole,
                            ("orders", {"keyword": name}))
                node.addChild(sub)
            self._tree.addTopLevelItem(node)
        self._tree.collapseAll()
        if self._search.text().strip():
            self._apply_filter(self._search.text())

    def _apply_filter(self, text: str) -> None:
        """按关键词过滤树。子节点命中时父节点连带显示并展开；清空恢复全部折叠。"""
        keyword = (text or "").strip()
        for i in range(self._tree.topLevelItemCount()):
            node = self._tree.topLevelItem(i)
            if not keyword:
                node.setHidden(False)
                node.setExpanded(False)
                for j in range(node.childCount()):
                    node.child(j).setHidden(False)
                continue
            self_hit = keyword in node.text(0)
            child_hit = False
            for j in range(node.childCount()):
                child = node.child(j)
                hit = keyword in child.text(0)
                # 父节点自己命中时孩子全显示；否则只显示命中的孩子
                child.setHidden(not (hit or self_hit))
                child_hit = child_hit or hit
            node.setHidden(not (self_hit or child_hit))
            node.setExpanded(self_hit or child_hit)

    def _on_tree_click(self, item: QTreeWidgetItem, _column: int) -> None:
        target = item.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(target, tuple) and len(target) == 2:
            self.navigate.emit(target[0], dict(target[1]))

    # ---- 当前阶段 ----

    def _fill_stage(self, conn) -> None:
        from bll.workflow.stages import current_stage, stage_states

        try:
            states = stage_states(conn)
        except Exception:  # noqa: BLE001 - 阶段算不出不该拖垮整栏
            self._stage_note.setText("阶段状态读不出来。")
            self._stage_btn.hide()
            return
        cur = current_stage(states)
        if cur is None:
            self._stage_note.setText("全部阶段都走完了。")
            self._stage_btn.hide()
            return
        self._stage_note.setText(f"{cur.title}——{cur.detail}")
        if cur.next_hint:
            # 不用 disconnect（没连接过会刷 RuntimeWarning）：目标存在属性上，
            # 按钮只连一次、点击时现取
            self._stage_target = cur.hint_target
            self._stage_btn.setText(cur.next_hint)
            if not getattr(self, "_stage_btn_wired", False):
                self._stage_btn.clicked.connect(self._go_stage_target)
                self._stage_btn_wired = True
            self._stage_btn.show()
        else:
            self._stage_btn.hide()

    def _go_stage_target(self) -> None:
        target = getattr(self, "_stage_target", None)
        if target:
            self.navigate.emit(target[0], dict(target[1]))

    # ---- 常用功能 ----

    def _fill_actions(self, conn) -> None:
        _clear(self._actions_box)
        try:
            rows = conn.execute(
                "SELECT title, body, action_json FROM kb_entries"
                " WHERE kind = 'action' ORDER BY updated_at DESC LIMIT 10").fetchall()
        except Exception:  # noqa: BLE001
            rows = []
        if not rows:
            note = QLabel("还没有常用功能。到「记录库」页新建一条并绑定页面，"
                          "就会出现在这里。")
            note.setProperty("class", "infoText")
            note.setWordWrap(True)
            self._actions_box.addWidget(note)
            go = QPushButton("去记录库管理")
            set_btn_role(go, "ghost")
            go.clicked.connect(lambda: self.navigate.emit("kb", {}))
            self._actions_box.addWidget(go)
            wire_button_cursors(self)
            return
        for r in rows:
            try:
                action = json.loads(r["action_json"] or "{}")
            except ValueError:
                action = {}
            page = str(action.get("page") or "")
            btn = QPushButton(str(r["title"]))
            set_btn_role(btn, "muted")
            if page:
                params = action.get("params") or {}
                btn.setToolTip(f"打开「{page}」页")
                btn.clicked.connect(
                    lambda _=False, p=page, a=params: self.navigate.emit(p, dict(a)))
            else:
                # 没绑页面的条目当一句话丢给 AI（body 是要它做的事），不静默装死
                text = str(r["body"] or r["title"])
                btn.setToolTip("这一条没绑定页面，点了会把它填进对话输入框")
                btn.clicked.connect(lambda _=False, t=text: self.ask.emit(t))
            self._actions_box.addWidget(btn)
        wire_button_cursors(self)


def _clear(box) -> None:
    while box.count():
        item = box.takeAt(0)
        w = item.widget()
        if w is not None:
            w.deleteLater()
