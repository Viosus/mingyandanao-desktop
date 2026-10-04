# -*- coding: utf-8 -*-
"""客户双端同步的清单窗（2026-10-03，`bll/brain/sync_customers.py` 的界面那一半）。

用户拍板（见那个模块的文件头）：先读两边、算出清单给人看，人认过、勾过、选过、点了「同步」才写。
这扇窗只管看和选，**一个字都不写**——写在客户页起的后台任务里（`apply_plan`）。

五个页签（没有内容的页签藏起来）：
- 「可能是同一家」：每一对一行（电脑端 / 手机端 / 依据 / 是不是同一家）。缺省「未定」——没定的那几家
  两边都不动（不建到对面），下次接着问。**每认一对，别的四个页签按同一份快照重算一遍**
  （`build_plan`，不联网），认成同一家的那一对的格子会出现在「补格子」「两边不一样」里。
  这个页签的行**只增不减**：认过的那几对留在原处、选择看得见、改得回来；重算之后冒出来的新的一对接在后面
  （复核：原先一对认成「是同一家」，同一家的别几对就灰掉、不再算「没定」，被挤出来的那一家缺省勾着建到了对面——
  恰恰是用户说的「名字不完全一样的重复」）。同一家已经对上了别的，这一对仍然要人认：认「是」就是「这一家是
  重复的那一份，不建过去」，那一格写着它已经对上了哪一家。重算之后已经不成问题、又没人认过的那几对灰掉。
- 「只在手机端」「只在电脑端」：勾上的建到另一边；像测试数据的缺省不勾。不是管理员时
  「只在电脑端」整个藏起来（销售只看得到自己名下的客户，往手机端建会多出别人名下早有的客户）。
- 「补格子」：一边空、一边有的格子，以及没人碰过的镜像跟着源头改的格子；缺省都勾上。
- 「两边不一样」：两边都填了、但不一样的格子（含同步之后一边被人清掉的），缺省「不动」；
  「上次同步时」那一列是上次两边一致时的值，看得出是哪边改过。
- 「补格子」「两边不一样」两页都摆着两边各叫什么、怎么对上的（复核：原先只摆电脑端的名字，按 ERP 编号或
  老的对应关系对上的那一家到底是手机端哪一家，人看不到）。

窗上的字只有名字与数据（铁律 12）：页签名带条数，表头是名字，下拉项是名字；
最上面一行读到了多少（数据）、最下面一行照现在的勾选会写多少（数据），对象名登在 `DATA_LABELS`。
服务器来的字上界面前一律过 `present.plain()`（客户页文件头第 10 条）。

测试与 Win7 排查：`decide()` / `set_tick()` / `set_pick()` 替人选；`sync()` 替人点「同步」；
`outcome()` 拿 (清单, 人的决定)。QDialog 不是 QMessageBox，Win7 模态那一关真 exec 得到
（`tools/win7_dialog_sweep.py`）。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Set, Tuple

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from bll.brain.present import plain
from bll.brain.sync_customers import (
    COL_ZH,
    KIND_LOCAL_DUP,
    KIND_SERVER_DUP,
    PICK_LOCAL,
    PICK_SERVER,
    Candidate,
    Choices,
    MatchParams,
    Snapshot,
    SyncPlan,
    build_plan,
    column_limits,
    load_params,
)
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.tips import item_data_tip

TITLE = "双端同步"
SYNC_TEXT = "同步"
CANCEL_TEXT = "取消"

TAB_CANDIDATES = "可能是同一家"
TAB_SERVER_ONLY = "只在手机端"
TAB_LOCAL_ONLY = "只在电脑端"
TAB_CHANGES = "补格子"
TAB_CONFLICTS = "两边不一样"

#: 「是不是同一家」那一格的三项（值 → 字）
DECISIONS = (("", "未定"), ("same", "是同一家"), ("not_same", "不是"))
#: 「用哪边」那一格的三项
PICKS = (("", "不动"), (PICK_LOCAL, "用电脑端的"), (PICK_SERVER, "用手机端的"))
SIDE_ZH = {"local": "电脑端", "server": "手机端"}

_HEAD_CANDIDATES = ("电脑端", "手机端", "依据", "是不是同一家")
_HEAD_SERVER_ONLY = ("建到电脑端", "客户", "归属", "资料")
_HEAD_LOCAL_ONLY = ("建到手机端", "客户", "资料", "建在谁名下")
_HEAD_CHANGES = ("写", "电脑端客户", "手机端客户", "对上的依据", "哪一格", "写到", "原来", "改成")
_HEAD_CONFLICTS = ("电脑端客户", "手机端客户", "对上的依据", "哪一格", "电脑端", "手机端", "上次同步时", "用哪边")

_ROLE_KEY = Qt.ItemDataRole.UserRole + 7

#: 资料那一格摆哪几样、按什么顺序
_BRIEF_COLS = ("short_name", "contact", "mobile", "tax_no", "address", "bank", "bank_account", "customer_no")


def brief(fields: Dict[str, str]) -> str:
    """一家客户的资料摆成一行（数据）：有值的那几格「名 值」用全角空格隔开。"""
    parts = []
    for col in _BRIEF_COLS:
        value = plain(fields.get(col) or "").strip()
        if value:
            parts.append(f"{COL_ZH.get(col, col)} {value}")
    return "　".join(parts)


def _item(text: str, *, tip: str = "") -> QTableWidgetItem:
    item = QTableWidgetItem(plain(text or ""))
    item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
    if tip:
        item_data_tip(item, plain(tip))
    return item


def _check_item(key: str, on: bool) -> QTableWidgetItem:
    item = QTableWidgetItem("")
    item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
    item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
    item.setData(_ROLE_KEY, key)
    return item


def _table(name: str, heads: Tuple[str, ...], stretch: Tuple[int, ...]) -> QTableWidget:
    """一页的表：`stretch` 那几列（装客户资料、值的）分掉余下的宽度，别的列按内容收紧。"""
    t = QTableWidget(0, len(heads))
    t.setObjectName(name)
    t.setHorizontalHeaderLabels(list(heads))
    t.verticalHeader().setVisible(False)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setWordWrap(True)
    head = t.horizontalHeader()
    head.setStretchLastSection(False)
    for col in range(len(heads)):
        head.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch if col in stretch
                                  else QHeaderView.ResizeMode.ResizeToContents)
    return t


class CustomerSyncDialog(QDialog):
    """双端同步的清单。`outcome()` → (清单, 人的决定)；只在人点了「同步」之后有意义。"""

    def __init__(self, parent: Optional[QWidget], snapshot: Snapshot, *,
                 params: Optional[MatchParams] = None,
                 limits: Optional[Dict[str, int]] = None,
                 plan: Optional[SyncPlan] = None) -> None:
        super().__init__(parent)
        self.setObjectName("customerSyncDialog")
        self.setWindowTitle(TITLE)
        self.setModal(True)
        self.setMinimumSize(T.px(900), T.px(520))
        self._snap = snapshot
        self._params = params or load_params()          # 同一个对象：快照上的「像不像」按它记着，重算不重比
        self._limits = column_limits() if limits is None else limits
        #: 认成「是同一家」的几对，**按人认定的先后**（第二轮复核 N6：同一家被两行认了「是」时，先认的那一行
        #: 对上、后认的那一行是重复的一份——与清单上那一格写的「已对上……」一致；原先按编号排，结果反了）
        self._same: List[Tuple[int, int]] = []
        self._not_same: Set[Tuple[int, int]] = set()
        self._ticks: Dict[str, bool] = {}
        self._picks: Dict[str, str] = {}
        self._filling = False
        # 页面在线程里已经算好的那一份就直接用（认「像不像」要两两比，别在界面线程上再算一遍）
        self._plan: SyncPlan = plan if plan is not None else build_plan(
            snapshot, params=self._params, limits=self._limits)
        #: 「可能是同一家」那一页摆过的每一对（只增不减）与每一对的下拉
        self._cand_rows: List[Candidate] = []
        self._decide_boxes: Dict[Tuple[int, int], QComboBox] = {}

        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(18), T.px(16), T.px(18), T.px(14))
        v.setSpacing(T.px(10))

        self._head = QLabel(self._head_text())
        self._head.setObjectName("customerSyncHead")
        self._head.setTextFormat(Qt.TextFormat.PlainText)
        self._head.setWordWrap(True)
        v.addWidget(self._head)

        self._tabs = QTabWidget()
        self._tabs.setObjectName("customerSyncTabs")
        self._t_cand = _table("customerSyncCandidates", _HEAD_CANDIDATES, (0, 1))
        self._t_server = _table("customerSyncServerOnly", _HEAD_SERVER_ONLY, (3,))
        self._t_local = _table("customerSyncLocalOnly", _HEAD_LOCAL_ONLY, (2,))
        self._t_changes = _table("customerSyncChanges", _HEAD_CHANGES, (6, 7))
        self._t_conflicts = _table("customerSyncConflicts", _HEAD_CONFLICTS, (4, 5))
        self._pages = ((self._t_cand, TAB_CANDIDATES), (self._t_server, TAB_SERVER_ONLY),
                       (self._t_local, TAB_LOCAL_ONLY), (self._t_changes, TAB_CHANGES),
                       (self._t_conflicts, TAB_CONFLICTS))
        for table, name in self._pages:
            self._tabs.addTab(table, name)
        for table in (self._t_server, self._t_local, self._t_changes):
            table.itemChanged.connect(self._on_item_changed)
        v.addWidget(self._tabs, stretch=1)

        self._totals = QLabel("")
        self._totals.setObjectName("customerSyncTotals")
        self._totals.setTextFormat(Qt.TextFormat.PlainText)
        self._totals.setWordWrap(True)
        v.addWidget(self._totals)

        row = QHBoxLayout()
        row.addStretch()
        self._cancel_btn = QPushButton(CANCEL_TEXT)
        set_btn_role(self._cancel_btn, "muted")
        self._cancel_btn.setAutoDefault(False)
        self._cancel_btn.clicked.connect(self.reject)
        row.addWidget(self._cancel_btn)
        self._sync_btn = QPushButton(SYNC_TEXT)
        set_btn_role(self._sync_btn, "primary")
        self._sync_btn.setAutoDefault(False)
        self._sync_btn.clicked.connect(self.accept)
        row.addWidget(self._sync_btn)
        v.addLayout(row)

        self._refill()
        wire_button_cursors(self)
        first = next((i for i in range(self._tabs.count()) if self._tabs.isTabVisible(i)), 0)
        self._tabs.setCurrentIndex(first)

    # ------------------------------------------------------------------ 字

    def _head_text(self) -> str:
        plan = self._plan
        server = f"手机端 {plan.server_total} 家" + ("" if plan.admin else "（这个账号名下的）")
        return f"读到：{server}，电脑端 {plan.local_total} 家。"

    def _totals_text(self) -> str:
        plan, ch = self._plan, self.choices()
        local_new = sum(1 for o in plan.server_only if ch.on(o.key, o.default_on))
        server_new = sum(1 for o in plan.local_only if plan.admin and ch.on(o.key, o.default_on))
        local_cells = server_cells = 0
        for c in plan.changes():
            if ch.on(c.key, True):
                if c.side == "local":
                    local_cells += 1
                else:
                    server_cells += 1
        left = 0
        for cf in plan.conflicts():
            pick = ch.picks.get(cf.key, "")
            if pick == PICK_SERVER:
                local_cells += len(cf.server_cells)
            elif pick == PICK_LOCAL:
                server_cells += len(cf.local_cells)
            else:
                left += 1
        text = (f"要写：电脑端新建 {local_new} 家、补改 {local_cells} 格；"
                f"手机端新建 {server_new} 家、补改 {server_cells} 格。")
        if left:
            text += f"两边不一样不动的 {left} 处。"
        undecided = len(plan.candidates)
        if undecided:
            text += f"还没认定的 {undecided} 对两边都不动。"
        return text

    def _linked_note(self, cand: Candidate) -> Tuple[str, str]:
        """这一对里已经对上了别的那一家：(电脑端那一格后面接的, 手机端那一格后面接的)。数据，不是说明。"""
        if cand.kind == KIND_LOCAL_DUP:
            pair = next((p for p in self._plan.pairs if p.sid == cand.sid), None)
            if pair is not None:
                return "", f"已对上电脑端「{pair.name}」"
        if cand.kind == KIND_SERVER_DUP:
            pair = next((p for p in self._plan.pairs if p.lid == cand.lid), None)
            if pair is not None:
                return f"已对上手机端「{pair.server_name}」", ""
            return "已对上手机端这个账号看不到的一家", ""
        return "", ""

    # ------------------------------------------------------------------ 填

    def _refresh_candidates(self) -> None:
        """「可能是同一家」那一页：接上新冒出来的几对；每一对按现在的清单写清楚、该灰的灰掉。"""
        t = self._t_cand
        current = {c.key: c for c in self._plan.candidates}
        for cand in self._plan.candidates:
            if cand.key in self._decide_boxes:
                continue
            r = t.rowCount()
            t.insertRow(r)
            box = QComboBox()
            box.setObjectName("customerSyncDecide")
            for value, text in DECISIONS:
                box.addItem(text, value)
            box.currentIndexChanged.connect(lambda _i, c=cand, b=box: self._on_decide(c.lid, c.sid, b))
            t.setCellWidget(r, 3, box)
            self._cand_rows.append(cand)
            self._decide_boxes[cand.key] = box
        for r, cand in enumerate(self._cand_rows):
            shown = current.get(cand.key, cand)
            l_note, s_note = self._linked_note(shown)
            lt = "\n".join(x for x in (shown.lf["name"], brief(shown.lf), l_note) if x)
            st = "\n".join(x for x in (shown.sf["name"], brief(shown.sf), s_note) if x)
            t.setItem(r, 0, _item(lt, tip=lt))
            t.setItem(r, 1, _item(st, tip=st))
            t.setItem(r, 2, _item("、".join(shown.why)))
            decided = cand.key in self._same or cand.key in self._not_same
            self._decide_boxes[cand.key].setEnabled(decided or cand.key in current)
        t.resizeRowsToContents()

    def _refill(self) -> None:
        """按现在的清单把各页重摆（勾选与选择按 key 记着，重摆不丢）。"""
        self._filling = True
        try:
            self._refresh_candidates()
            self._fill_one_side(self._t_server, self._plan.server_only, local=False)
            self._fill_one_side(self._t_local, self._plan.local_only, local=True)
            self._fill_changes()
            self._fill_conflicts()
        finally:
            self._filling = False
        counts = (len(self._cand_rows), len(self._plan.server_only),
                  len(self._plan.local_only) if self._plan.admin else 0,
                  len(self._plan.changes()), len(self._plan.conflicts()))
        for i, ((_table, name), n) in enumerate(zip(self._pages, counts)):
            self._tabs.setTabText(i, f"{name}（{n}）")
            self._tabs.setTabVisible(i, n > 0)
        self._totals.setText(self._totals_text())

    def _fill_one_side(self, t: QTableWidget, items: List[Any], *, local: bool) -> None:
        t.setRowCount(len(items))
        for r, o in enumerate(items):
            info = brief(o.fields)
            t.setItem(r, 0, _check_item(o.key, self._ticks.get(o.key, o.default_on)))
            t.setItem(r, 1, _item(o.name))
            if local:
                t.setItem(r, 2, _item(info, tip=info))
                t.setItem(r, 3, _item(o.owner))
            else:
                t.setItem(r, 2, _item(o.owner))
                t.setItem(r, 3, _item(info, tip=info))

    def _fill_changes(self) -> None:
        t = self._t_changes
        rows = [(p, c) for p in self._plan.pairs for c in p.changes]
        t.setRowCount(len(rows))
        for r, (pair, c) in enumerate(rows):
            t.setItem(r, 0, _check_item(c.key, self._ticks.get(c.key, True)))
            t.setItem(r, 1, _item(pair.name))
            t.setItem(r, 2, _item(pair.server_name))
            t.setItem(r, 3, _item(pair.how))
            t.setItem(r, 4, _item(COL_ZH.get(c.col, c.col)))
            t.setItem(r, 5, _item(SIDE_ZH[c.side]))
            t.setItem(r, 6, _item(c.old, tip=c.old))
            t.setItem(r, 7, _item(c.new, tip=c.new))

    def _fill_conflicts(self) -> None:
        t = self._t_conflicts
        rows = [(p, c) for p in self._plan.pairs for c in p.conflicts]
        t.setRowCount(len(rows))
        for r, (pair, cf) in enumerate(rows):
            t.setItem(r, 0, _item(pair.name))
            t.setItem(r, 1, _item(pair.server_name))
            t.setItem(r, 2, _item(pair.how))
            t.setItem(r, 3, _item(COL_ZH.get(cf.col, cf.col)))
            t.setItem(r, 4, _item(cf.local, tip=cf.local))
            t.setItem(r, 5, _item(cf.server, tip=cf.server))
            t.setItem(r, 6, _item(cf.base or ""))
            box = QComboBox()
            box.setObjectName("customerSyncPick")
            for value, text in PICKS:
                box.addItem(text, value)
            want = self._picks.get(cf.key, "")
            box.setCurrentIndex(max(0, [v for v, _t in PICKS].index(want)))
            box.currentIndexChanged.connect(lambda _i, k=cf.key, b=box: self._on_pick(k, b))
            t.setCellWidget(r, 7, box)

    # ------------------------------------------------------------------ 人选

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._filling:
            return
        key = item.data(_ROLE_KEY)
        if key:
            self._ticks[str(key)] = item.checkState() == Qt.CheckState.Checked
            self._totals.setText(self._totals_text())

    def _on_pick(self, key: str, box: QComboBox) -> None:
        if self._filling:
            return
        value = str(box.currentData() or "")
        if value:
            self._picks[key] = value
        else:
            self._picks.pop(key, None)
        self._totals.setText(self._totals_text())

    def _on_decide(self, lid: int, sid: int, box: QComboBox) -> None:
        if self._filling:
            return
        value = str(box.currentData() or "")
        key = (int(lid), int(sid))
        if key in self._same:
            self._same.remove(key)
        self._not_same.discard(key)
        if value == "same":
            self._same.append(key)
        elif value == "not_same":
            self._not_same.add(key)
        self._plan = build_plan(self._snap, same=self._same, not_same=self._not_same,
                                params=self._params, limits=self._limits)
        self._refill()

    # ------------------------------------------------------------------ 查与替人点（测试、排查）

    def plan(self) -> SyncPlan:
        return self._plan

    def choices(self) -> Choices:
        return Choices(ticks=dict(self._ticks), picks=dict(self._picks), not_same=set(self._not_same),
                       reviewed=True)

    def outcome(self) -> Tuple[SyncPlan, Choices]:
        """(清单, 人的决定)。点没点「同步」看 exec 的返回值（不是这里）。"""
        return self._plan, self.choices()

    def decide(self, lid: int, sid: int, value: str) -> None:
        """替人认一对：`same` / `not_same` / 空串（未定）。"""
        box = self.decide_box(lid, sid)
        box.setCurrentIndex([v for v, _t in DECISIONS].index(value))

    def decide_box(self, lid: int, sid: int) -> QComboBox:
        box = self._decide_boxes.get((int(lid), int(sid)))
        if box is None:
            raise KeyError((lid, sid))
        return box

    def candidate_keys(self) -> List[Tuple[int, int]]:
        """「可能是同一家」那一页摆着的每一对（按行序）。"""
        return [c.key for c in self._cand_rows]

    def set_tick(self, key: str, on: bool) -> None:
        for t in (self._t_server, self._t_local, self._t_changes):
            for r in range(t.rowCount()):
                item = t.item(r, 0)
                if item is not None and item.data(_ROLE_KEY) == key:
                    item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
                    return
        raise KeyError(key)

    def set_pick(self, key: str, value: str) -> None:
        t = self._t_conflicts
        rows = [cf for p in self._plan.pairs for cf in p.conflicts]
        for r, cf in enumerate(rows):
            if cf.key == key:
                box = t.cellWidget(r, 7)
                box.setCurrentIndex([v for v, _t in PICKS].index(value))
                return
        raise KeyError(key)

    def tab_titles(self) -> List[str]:
        """看得见的页签（带条数）。"""
        return [self._tabs.tabText(i) for i in range(self._tabs.count()) if self._tabs.isTabVisible(i)]

    def head_text(self) -> str:
        return self._head.text()

    def totals_text(self) -> str:
        return self._totals.text()

    def table(self, name: str) -> QTableWidget:
        """按页签名取那一页的表（`TAB_*`）。"""
        for t, tab in self._pages:
            if tab == name:
                return t
        raise KeyError(name)

    def sync(self) -> None:
        """替人点「同步」。"""
        self._sync_btn.click()


def demo_snapshot() -> Snapshot:
    """五个页签都有内容的一份示例快照（Win7 模态那一关与界面护栏建窗用；名字全是「示例」，不是哪一家厂的）。"""
    from bll.brain.models import Customer

    server = [
        {"id": 1, "name": "示例幕墙", "address": "示例市", "contacts": [
            {"id": 11, "name": "王总", "phone": "13800000000", "is_primary": True}]},
        {"id": 2, "name": "示例门窗有限公司", "contacts": []},
        {"id": 3, "name": "示例玻璃", "tax_no": "TAX-1", "contacts": []},
        {"id": 4, "name": "手机端独有客户", "owner_username": "sales01", "contacts": []},
    ]
    local = [
        {"id": 5, "name": "示例市示例幕墙工程有限公司"},
        {"id": 6, "name": "示例门窗有限公司", "address": "示例路 1 号"},
        {"id": 7, "name": "示例玻璃", "tax_no": "TAX-2"},
        {"id": 8, "name": "电脑端独有客户"},
    ]
    for row in local:
        row.setdefault("source", "")
        row.setdefault("profile_json", "{}")
        row.setdefault("updated_at", "2026-10-01 08:00:00")
    return Snapshot(server=[Customer.from_api(c) for c in server], local=local, runner="admin01",
                    admin=True)
