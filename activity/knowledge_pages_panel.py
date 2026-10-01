"""知识库里「AI 规矩」与「公司知识」两个页签共用的面板（2026-09-30 从 `dict_activity` 抽出来）。

由来：用户 2026-09-30「我本意是想把 ai 规则做进 RAG 里面，这样就可以避免 ai 规则没读全的问题」
「个人转换规则是完全弃用的，这个东西不应该独立于 ai 规则存在」。AI 规则从此就是公司知识表里
「类型 = 规矩」的页（`bll/knowledge/`），和公司知识同一张表、同一套键、同一套按键挑选——所以两个页签
也是同一个编辑器，只差 `rules`：
- `rules=True`（AI 规矩）：只列规矩；类型那一格不摆（恒为规矩）；级别叫「必守 / 应当 / 提示」；
  关掉 / 删除 / 导入要「维护 AI 规则」权限。
- `rules=False`（公司知识）：只列客户档案 / 案例 / 制度文档；级别叫「必带 / 应带 / 提示」；
  关掉 / 删除 / 导入要「维护知识库」权限。
两边都要「审核确认」才能确认。按钮按权限置灰（`sync_caps`），bll 那道闸兜底。

表里同时列**文件里的条目**（来源「随程序发」或「本机文件」：原件在应用里改不了、删不了，
能关掉、能另存一条盖住它）与**公司库里的条目**。在这里新加、改过的一律先是「待确认」，确认之后下一次装配才带。
界面上的确认 / 关掉 / 删除不要口令——人已在环。每次改动后顺手把库里的条目写成本机快照
（转格式与核对那两条路只读快照、不连库）。

`host` 是 `DictActivity`：开库（`_open_db`，顺带记 `_db_why`）、删之前问一句（`_confirm_delete`）、
测试开关（`_exec_dialogs`）、「问 AI」信号都用它的，两个页签一份口径。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui.styles.loader import mark_table, set_btn_role
from ui.widgets.line_icons import IconButton
from ui.widgets.table_menu import install_row_menu
from ui.widgets.tips import bare_placeholder

#: 列表一条都没有、也没带任何筛选条件时底下那一行写的事实（空着只说事实，2026-09-28 铁律 12）。
_NO_PAGES = "没有公司知识页。"
_NO_RULES = "没有 AI 规则。"

#: 文件里的条目按来源怎么称呼（与表里「来源」那一列同一份叫法：随程序发 / 本机文件）
_FILE_SOURCE_SAID = {"shipped": "随程序发的", "local": "本机文件里的"}


def _pages_empty_fact(keyword: str, status_zh: str, *, rules: bool = False) -> str:
    """列表空着时那一句事实：没带筛选才说「没有…」，带了就照筛选条件说。"""
    unit = "条" if rules else "页"
    if keyword and status_zh:
        return f"没有匹配「{keyword}」、{status_zh}的{unit}。"
    if keyword:
        return f"没有匹配「{keyword}」的{unit}。"
    if status_zh:
        return f"没有{status_zh}的{unit}。"
    return _NO_RULES if rules else _NO_PAGES


def _say_state(hint, text: str, last: str) -> str:
    """把列表刷新得出的那一句状态（空着的事实 / 开库失败 / 读页出的问题）写到 `hint` 上，返回这回写的字。

    这一句只在它还成立时挂着：这回没什么要说、而那一行上还是上一回刷新写的那句，就清掉——
    否则加了一条、或把筛选条件清掉之后，表里明明有行，底下还写着「没有…」（2026-09-28 复核，
    同报价页 `_NO_ORDERS` 那条）。那一行上是别的字（动作的结果）时不碰它。
    """
    if text:
        hint.setText(text)
        return text
    if last and hint.text() == last:
        hint.setText("")
    return ""


def _file_pages_said(pages, *, unit: str = "页") -> str:
    """几条**文件里的条目**按来源数一数：「随程序发的 2 页、本机文件里的 1 页」。

    文件里的条目有两种（2026-09-28 起分两档）：随程序发的（安装目录里）与本机文件（数据盘 config 下，
    只在这一台机器上）。两种都**在应用里删不了、只能关掉**，所以「删不了 / 本来就在生效」这类结果
    要对两种都成立，并照实说是哪一种（表里「来源」那一列写什么，这里就说什么）。
    认 `Page`，也认右键菜单交来的行 dict（带 "source"）。
    """
    from bll.knowledge.model import SOURCE_ZH

    counts: dict[str, int] = {}
    for p in pages:
        src = p.get("source") if isinstance(p, dict) else getattr(p, "source", "")
        src = str(src or "")
        counts[src] = counts.get(src, 0) + 1
    order = [s for s in _FILE_SOURCE_SAID if s in counts] + \
            [s for s in counts if s not in _FILE_SOURCE_SAID]
    parts = []
    for src in order:
        head = _FILE_SOURCE_SAID.get(src) or (f"{SOURCE_ZH.get(src, src)}的" if src else "文件里的")
        parts.append(f"{head} {counts[src]} {unit}")
    return "、".join(parts)


def _narrow_combo() -> QComboBox:
    """按内容取最小宽的下拉（缺省策略会按最长一项撑开，几个并排就把页面顶宽）。"""
    combo = QComboBox()
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(4)
    return combo


def _combo_of(words: dict) -> QComboBox:
    combo = _narrow_combo()
    for key, zh in words.items():
        combo.addItem(zh, key)
    return combo


def _pick(combo: QComboBox, key) -> None:
    for i in range(combo.count()):
        if combo.itemData(i) == key:
            combo.setCurrentIndex(i)
            return
    combo.setCurrentIndex(0)


def owner_name() -> str:
    from bll.knowledge.sources import current_owner_name

    return current_owner_name()


def who_label() -> str:
    """记在「谁交的 / 谁改的」那一格里的名字（「张浩雨（czzhy）」，单机 = 本机）。"""
    from bll.knowledge.sources import current_proposer_label

    return current_proposer_label()


class _ConflictWorker(QThread):
    """让 AI 按意思查待确认的规则和已有规则有没有冲突（`bll/knowledge/conflicts.check`）。
    线程里只调模型、不碰任何控件；结果由 `done` 交回面板。"""

    done = Signal(object, str)          # (Report, 这一批的指纹)

    def __init__(self, pending, existing, key: str, parent=None) -> None:
        super().__init__(parent)
        self._pending, self._existing, self._key = pending, existing, key

    def run(self) -> None:  # noqa: D102
        from bll.knowledge import conflicts

        try:
            report = conflicts.check(self._pending, self._existing,
                                     should_stop=self.isInterruptionRequested)
        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[rule-conflicts] 查冲突出错: {exc!r}", file=sys.stderr, flush=True)
            report = conflicts.Report(note="这一次没能让 AI 查冲突。")
        self.done.emit(report, self._key)


class PagesPanel(QWidget):
    """一个页签：列表 + 筛选 + 动作 + 编辑区。`rules` 决定列的是 AI 规则还是公司知识。"""

    #: 测试里置 False：查冲突不起线程，在刷新里当场跑（conftest 把模型钉成 mock，不会真打网）
    _conflict_threads = True

    def __init__(self, host, *, rules: bool) -> None:
        super().__init__()
        self._host = host
        self.rules = rules
        self._noun = "AI 规则" if rules else "公司知识"
        self._unit = "条" if rules else "页"
        #: 这一列表上一回刷新时写在底下那一行的状态（`_say_state`）
        self.state_said = ""
        self.edit_id = ""           # "" 新的 / "db:12" / "shipped:…"
        self.last_export_text = ""  # 离屏用例看导出的内容（不弹文件框时）
        self.rows: list = []        # bll.knowledge.model.Page，与表格行一一对应
        #: AI 查冲突（只在「AI 规矩」页签、看的人有「审核确认」权限、有待确认的规则时跑）
        self.conflicts = None                  # bll.knowledge.conflicts.Report | None
        self._conflict_pages: dict = {}        # id → Page（待确认的 + 已有的，二选一时要用）
        self._conflict_key = ""                # 这一批规则的指纹（结果对不上这一批就不摆）
        self._conflict_workers: list = []      # 还在跑的线程（留着引用，关窗时等它们停）
        self._closing = False
        self._pair = None                      # 编辑区下面那个二选一框现在摆的是哪一对 (a, b)
        self._build()

    # ---------------------------------------------------------------- 搭界面

    def _build(self) -> None:
        from bll.knowledge.model import (FEATURE_ZH, KIND_ZH, KNOWLEDGE_KINDS, LAYOUT_ZH, PRIORITY_ZH,
                                         RULE_PRIORITY_ZH, STAGE_ZH, STATUS_ZH)

        v = QVBoxLayout(self)
        v.setSpacing(8)

        # 按钮分两排：一排九颗会把这一页的最小宽度顶到 800 多，超过工作区的下限 600
        # （2026-09-24 P5 量出来的那条：这一页一宽，明言AI 栏一开三栏互压）
        bar = QHBoxLayout()
        self.keyword = QLineEdit()
        bare_placeholder(self.keyword, "搜索")
        self.keyword.returnPressed.connect(self.refresh)
        search = IconButton("search", label="检索")
        search.clicked.connect(self.refresh)
        self.status = _narrow_combo()
        self.status.addItem("全部状态", "")
        for key, zh in STATUS_ZH.items():
            self.status.addItem(zh, key)
        self.status.currentIndexChanged.connect(lambda _i: self.refresh())
        # 按「用在哪」筛（格式页「转换规则」那颗键跳过来时筛成转格式，2026-09-30）
        self.feature_filter = _narrow_combo()
        self.feature_filter.addItem("全部功能", "")
        for key, zh in FEATURE_ZH.items():
            if key != "any":
                self.feature_filter.addItem(zh, key)
        self.feature_filter.currentIndexChanged.connect(lambda _i: self.refresh())
        new = QPushButton("新增一条" if self.rules else "新增一页")
        set_btn_role(new, "ghost")
        new.clicked.connect(self.new_page)
        for w in (self.keyword, search, self.status, self.feature_filter, new):
            bar.addWidget(w)
        bar.addStretch()
        v.addLayout(bar)

        acts = QHBoxLayout()
        confirm = QPushButton("确认选中")
        set_btn_role(confirm, "primary")
        confirm.clicked.connect(self.confirm_selected)
        hide = QPushButton("关掉选中")
        set_btn_role(hide, "ghost")
        hide.clicked.connect(self.hide_selected)
        delete = QPushButton("删除选中")
        set_btn_role(delete, "fail")
        delete.clicked.connect(self.delete_selected)
        export = QPushButton("导出给别人")
        set_btn_role(export, "ghost")
        export.clicked.connect(self.export_pages)
        imp = QPushButton("从文件导入")
        set_btn_role(imp, "ghost")
        imp.clicked.connect(self.import_pages)
        # 按权限开关（sync_caps）。自己的个人页 bll 那道闸不拦，右键删除照样走得通
        self.confirm_btn, self.hide_btn, self.delete_btn, self.import_btn = confirm, hide, delete, imp
        for w in (confirm, hide, delete, export, imp):
            acts.addWidget(w)
        acts.addStretch()
        v.addLayout(acts)

        # 「AI 查冲突」那一行状态（查着 / 查出几处 / 没查成）；只有「AI 规矩」页签用得上
        self.conflict_note = QLabel("")
        self.conflict_note.setObjectName("dictRuleConflictNote")
        self.conflict_note.setProperty("class", "infoText")
        self.conflict_note.setWordWrap(True)
        self.conflict_note.setVisible(False)
        v.addWidget(self.conflict_note)

        # 「提议人」= 谁交的 / 谁最后改的（2026-09-30：审核的人要分得清哪条是谁写的）；
        # 「冲突」= AI 按意思查出来的（只在「AI 规矩」页签）
        heads = ["编号", "适用", "版式", "阶段", "客户"] + ([] if self.rules else ["类型"]) + \
            ["级别", "状态"] + (["冲突"] if self.rules else []) + ["来源", "提议人", "标题"]
        self.table = QTableWidget(0, len(heads))
        self.table.setHorizontalHeaderLabels(heads)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemSelectionChanged.connect(self.show_selected)
        mark_table(self.table)
        menu = install_row_menu(
            self.table, kind="knowledge_page", label="规则" if self.rules else "知识页",
            row_getter=self.row_dict,
            on_delete=self.menu_delete,
            on_result=lambda t: self.hint.setText(t))
        menu.ask_ai.connect(self._host.ask_ai)
        v.addWidget(self.table, stretch=1)

        # 编辑区：选中一行就摆进来改；「新增」清空它
        edit = QFrame()
        e = QVBoxLayout(edit)
        e.setContentsMargins(0, 0, 0, 0)
        e.setSpacing(6)
        row1 = QHBoxLayout()
        row1.addWidget(QLabel("标题"))
        # 旁边已经摆着字段名，输入框不另写占位（2026-09-28 铁律 12）
        self.title = QLineEdit()
        row1.addWidget(self.title, 1)
        e.addLayout(row1)
        # 键分两排、下拉按内容取最小宽（同格式页那两个下拉的做法），不然这一排就要 700 多
        self.feature = _combo_of(FEATURE_ZH)
        self.layout_combo = _combo_of(LAYOUT_ZH)
        self.stage = _combo_of(STAGE_ZH)
        self.kind = _combo_of({k: KIND_ZH[k] for k in KNOWLEDGE_KINDS})
        self.priority = _narrow_combo()
        for n, zh in (RULE_PRIORITY_ZH if self.rules else PRIORITY_ZH).items():
            self.priority.addItem(zh, n)
        self.priority.setCurrentIndex(1)
        self.owner = _narrow_combo()
        self.owner.addItem("公司共享", "")
        second = (("级别", self.priority), ("归属", self.owner)) if self.rules else \
            (("类型", self.kind), ("级别", self.priority), ("归属", self.owner))
        for group in ((("适用", self.feature), ("版式", self.layout_combo), ("阶段", self.stage)), second):
            row2 = QHBoxLayout()
            for lab, combo in group:
                row2.addWidget(QLabel(lab))
                row2.addWidget(combo)
            row2.addStretch()
            e.addLayout(row2)
        row3 = QHBoxLayout()
        row3.addWidget(QLabel("客户"))
        self.customer = QLineEdit()
        row3.addWidget(self.customer, 1)
        row3.addWidget(QLabel("命中词"))
        self.terms = QLineEdit()
        row3.addWidget(self.terms, 1)
        e.addLayout(row3)
        self.body = QPlainTextEdit()
        bare_placeholder(self.body, "正文")
        self.body.setTabChangesFocus(True)
        self.body.setMaximumHeight(140)
        e.addWidget(self.body)
        row4 = QHBoxLayout()
        save = QPushButton("保存这一条" if self.rules else "保存这一页")
        set_btn_role(save, "primary")
        save.clicked.connect(self.save)
        row4.addWidget(save)
        self.editing = QLabel(self._new_label())
        self.editing.setObjectName("dictRuleEditing" if self.rules else "dictPageEditing")  # 编辑区现在是哪一条
        self.editing.setProperty("class", "infoText")
        self.editing.setWordWrap(True)
        row4.addWidget(self.editing, 1)
        e.addLayout(row4)
        v.addWidget(edit)

        # 二选一（2026-09-30 用户：「检测到新规则本身和已有规则冲突再提出二选一」）：选中一条有冲突的规则时摆出来
        self.conflict_box = QFrame()
        cb = QVBoxLayout(self.conflict_box)
        cb.setContentsMargins(0, 0, 0, 0)
        cb.setSpacing(6)
        self.conflict_text = QLabel("")
        self.conflict_text.setObjectName("dictRuleConflict")
        self.conflict_text.setProperty("class", "infoText")
        self.conflict_text.setWordWrap(True)
        cb.addWidget(self.conflict_text)
        pick = QHBoxLayout()
        self.keep_a_btn = QPushButton("留这一条")
        set_btn_role(self.keep_a_btn, "primary")
        self.keep_a_btn.clicked.connect(lambda: self._resolve(first=True))
        self.keep_b_btn = QPushButton("留另一条")
        set_btn_role(self.keep_b_btn, "ghost")
        self.keep_b_btn.clicked.connect(lambda: self._resolve(first=False))
        pick.addWidget(self.keep_a_btn)
        pick.addWidget(self.keep_b_btn)
        pick.addStretch()
        cb.addLayout(pick)
        self.conflict_box.setVisible(False)
        v.addWidget(self.conflict_box)

        # 开页空着，只写动作的结果（2026-09-28 铁律 12）
        self.hint = QLabel("")
        self.hint.setObjectName("dictRulesHint" if self.rules else "dictPagesHint")
        self.hint.setProperty("class", "infoText")
        self.hint.setWordWrap(True)
        v.addWidget(self.hint)

    def _new_label(self) -> str:
        return "新的一条" if self.rules else "新的一页"

    # ---------------------------------------------------------------- 权限

    def sync_caps(self) -> None:
        """按这个人的维护权限开关按钮（判据在 `bll/auth/caps.py`）。灰着不写原因（铁律 12）。"""
        try:
            from bll.auth import caps

            review = caps.has(caps.KB_REVIEW)
            edit = caps.has(caps.RULES_EDIT if self.rules else caps.KB_EDIT)
        except Exception:  # noqa: BLE001 - 判不出来就当没有（往紧的方向错）
            review = edit = False
        self.confirm_btn.setEnabled(review)
        for btn in (self.hide_btn, self.delete_btn, self.import_btn):
            btn.setEnabled(edit)
        for btn in (self.keep_a_btn, self.keep_b_btn):     # 二选一就是审核
            btn.setEnabled(review)

    # ---------------------------------------------------------------- 列表

    def row_dict(self, i: int):
        if not (0 <= i < len(self.rows)):
            return None
        p = self.rows[i]
        return {"id": p.db_id, "title": p.title, "source": p.source, "page_id": p.id}

    def _mine(self, page) -> bool:
        """这一条属于这个页签吗（规矩归「AI 规矩」，另外三类归「公司知识」）。"""
        from bll.knowledge.model import is_rule

        return is_rule(page) == self.rules

    def refresh(self) -> None:
        self.sync_caps()
        from bll.knowledge import store
        from bll.knowledge.model import (FEATURE_ZH, KIND_ZH, LAYOUT_ZH, SOURCE_ZH, STAGE_ZH, STATUS_ZH,
                                         priority_zh)
        from bll.knowledge.sources import load_shipped

        keyword = self.keyword.text().strip()
        status = str(self.status.currentData() or "")
        feature = str(self.feature_filter.currentData() or "")
        owner = owner_name()
        if self.owner.count() == 1 and owner:
            self.owner.addItem(f"我自己（{owner}）", owner)
        shipped, problems = load_shipped()
        rows = [p for p in shipped
                if self._mine(p)
                and (not status or p.status == status)
                and (not feature or p.feature in (feature, "any"))
                and (not keyword or keyword in (p.title + p.body + p.customer + "、".join(p.match_terms)))]
        why = ""
        conflict_input = None
        conn = self._host._open_db(self.hint)                     # noqa: SLF001 - 同一页的开库口径
        # 开库失败那句（`_open_db` 刚写上）也算这回的状态：下面若还有别的要说，别把它盖掉
        db_said = self.hint.text() if conn is None else ""
        if conn is not None:
            try:
                got, why = store.list_pages(conn, owner=owner, status=status, keyword=keyword,
                                            rules=self.rules)
                if self.rules:
                    conflict_input = self._gather_conflicts(conn, owner)
            finally:
                conn.close()
            if feature:
                got = [p for p in got if p.feature in (feature, "any")]
            # 库里的条目按 (owner, slug) 盖掉同名的文件里的——显示上也一样，不然人看到两条
            keys = {(p.owner, p.slug) for p in got}
            rows = [p for p in rows if (p.owner, p.slug) not in keys] + got
        self.rows = rows
        self.table.setRowCount(len(rows))
        for i, p in enumerate(rows):
            values = [p.db_id if p.db_id is not None else "",
                      FEATURE_ZH.get(p.feature, p.feature), LAYOUT_ZH.get(p.layout, p.layout),
                      STAGE_ZH.get(p.stage, p.stage), p.customer]
            if not self.rules:
                values.append(KIND_ZH.get(p.kind, p.kind))
            values += [priority_zh(p) or str(p.priority), STATUS_ZH.get(p.status, p.status)]
            if self.rules:
                values.append(self._conflict_cell(p))
            values += [SOURCE_ZH.get(p.source, p.source),
                       p.updated_by if p.db_id is not None else "", p.title]
            for c, value in enumerate(values):
                self.table.setItem(i, c, QTableWidgetItem(str(value)))
        self.table.resizeColumnsToContents()
        if self.rules:
            self._start_conflict_check(conflict_input)
        said = [s for s in (db_said, why) if s]
        if problems:
            # 每一条自己点名是哪一份（本机数据盘上的那几份带「本机数据盘上的」），这里不再冠「随程序发的」
            said.append("知识文件里有几条没接进去：" + "；".join(problems))
        if not rows and not said:
            # 库没开成时 db_said 已在 said 里，走不到这儿：没读到库就不说「没有」
            said.append(_pages_empty_fact(keyword, STATUS_ZH.get(status, status), rules=self.rules))
        self.state_said = _say_state(self.hint, " ".join(said), self.state_said)

    def set_feature_filter(self, feature: str) -> None:
        """按「用在哪」筛（不重复刷新：换选项本身就会触发 refresh）。"""
        _pick(self.feature_filter, feature or "")

    # ---------------------------------------------------------------- AI 查冲突（只在「AI 规矩」页签）
    #
    # 2026-09-30 用户：「检测到新规则本身和已有规则冲突再提出二选一，这个检测完全要用语义去理解，
    # 不要靠标签和模块」。判断全交给模型（`bll/knowledge/conflicts.py`），这里只管：什么时候查、
    # 结果摆在哪、二选一点下去交给 `store.resolve_conflict`。**只有看的人有「审核确认」权限才查**
    # ——查一次要花一次强模型，没权限的人看了也点不了二选一。同一批规则查过就走本机缓存。

    def _gather_conflicts(self, conn, owner: str):
        """这一次要查的 (待确认, 已有)。取不到返回 None（维持上一回的结果不动）。"""
        try:
            from bll.knowledge import conflicts

            pending, existing, _why = conflicts.gather(conn, owner)
        except Exception as exc:  # noqa: BLE001 - 查冲突出错不该让列表刷不出来
            import sys

            print(f"[rule-conflicts] 取待查的规则出错: {exc!r}", file=sys.stderr, flush=True)
            return None
        self._conflict_pages = {p.id: p for p in existing + pending}
        return pending, existing

    @staticmethod
    def _can_review() -> bool:
        try:
            from bll.auth import caps

            return caps.has(caps.KB_REVIEW)
        except Exception:  # noqa: BLE001
            return False

    def _set_note(self, text: str) -> None:
        self.conflict_note.setText(text)
        self.conflict_note.setVisible(bool(text))

    def _start_conflict_check(self, got) -> None:
        if got is None:
            return
        pending, existing = got
        if not pending:
            self.conflicts, self._conflict_key = None, ""
            self._set_note("")
            self._refresh_conflict_view()
            return
        if not self._can_review():
            self._set_note("")
            return
        from bll.knowledge import conflicts

        key = conflicts.batch_key(pending, existing)
        running = any(getattr(w, "_key", "") == key and w.isRunning() for w in self._conflict_workers)
        if key == self._conflict_key and (self.conflicts is not None or running):
            self._refresh_conflict_view()
            return
        self._conflict_key = key
        self.conflicts = None
        if self._closing:
            return
        if not self._conflict_threads:
            self.apply_conflicts(conflicts.check(pending, existing), key)
            return
        self._set_note(f"正在让 AI 按意思查这 {len(pending)} 条待确认的规则和已有规则有没有冲突…")
        worker = _ConflictWorker(pending, existing, key, parent=self)
        worker.done.connect(self.apply_conflicts)
        worker.finished.connect(lambda w=worker: self._forget_worker(w))
        self._conflict_workers.append(worker)
        worker.start()

    def _forget_worker(self, worker) -> None:
        if worker in self._conflict_workers:
            self._conflict_workers.remove(worker)
        worker.deleteLater()

    def apply_conflicts(self, report, key: str) -> None:
        """线程交回来的结果。不是这一批的（规则在查的时候又变了）就不摆。"""
        if key != self._conflict_key or self._closing:
            return
        self.conflicts = report
        if not report.ok:
            self._set_note(report.note or "这一次没能让 AI 查冲突。")
        else:
            n = len(report.conflicts)
            said = (f"AI 按意思查了 {len(report.checked)} 条待确认的规则："
                    + (f"{n} 处和别的规则冲突（AI 看出来的，需人工核实）。" if n else "没有发现冲突。"))
            if report.dropped:
                said += f"另有 {report.dropped} 条回答对不上规则编号，没有采用。"
            self._set_note(said)
        self._refresh_conflict_view()

    def _related(self, page_id: str) -> list:
        report = self.conflicts
        if report is None or not report.ok:
            return []
        return report.for_page(page_id)

    def _other(self, c, page_id: str):
        other_id = c.old_id if c.new_id == page_id else c.new_id
        return self._conflict_pages.get(other_id)

    def _conflict_cell(self, page) -> str:
        related = self._related(page.id)
        if not related:
            return ""
        c = related[0]
        other = self._other(c, page.id)
        name = other.title if other is not None else "另一条"
        pending = "（待确认）" if other is not None and other.status == "pending" else ""
        more = f" 等 {len(related)} 处" if len(related) > 1 else ""
        return f"{c.kind}：「{name}」{pending}{more}"

    def _refresh_conflict_view(self) -> None:
        """「冲突」那一列与二选一框跟着结果重摆（不重新读库）。"""
        col = next((i for i in range(self.table.columnCount())
                    if self.table.horizontalHeaderItem(i).text() == "冲突"), None)
        if col is not None:
            for i, p in enumerate(self.rows):
                self.table.setItem(i, col, QTableWidgetItem(self._conflict_cell(p)))
        model = self.table.selectionModel()
        sel = model.selectedRows() if model else []
        if sel and 0 <= sel[0].row() < len(self.rows):
            self._show_pair(self.rows[sel[0].row()])
        else:
            self._show_pair(None)

    def _show_pair(self, page) -> None:
        related = self._related(page.id) if page is not None else []
        other = self._other(related[0], page.id) if related else None
        if not related or other is None:
            self._pair = None
            self.conflict_box.setVisible(False)
            return
        c = related[0]
        self._pair = (page, other)
        text = f"AI 看出来的，需人工核实：「{page.title}」和「{other.title}」{c.kind}——{c.why}"
        if len(related) > 1:
            text += f"（这一条还和另外 {len(related) - 1} 条有冲突）"
        self.conflict_text.setText(text)

        def short(p) -> str:
            return p.title if len(p.title) <= 14 else p.title[:14] + "…"

        self.keep_a_btn.setText(f"留「{short(page)}」")
        self.keep_b_btn.setText(f"留「{short(other)}」")
        self.conflict_box.setVisible(True)

    def _resolve(self, *, first: bool) -> None:
        """二选一：留下点的那一条，另一条驳回（待确认的提议）或关掉（已经生效的）。"""
        if self._pair is None:
            return
        from bll.knowledge import store

        a, b = self._pair
        keep, drop = (a, b) if first else (b, a)
        conn = self._host._open_db(self.hint)                     # noqa: SLF001
        if conn is None:
            return
        try:
            ok, said = store.resolve_conflict(conn, keep, drop, updated_by=who_label())
            if ok:
                note = self._snapshot_said(conn)
                said = (said + " " + note).strip()
        finally:
            conn.close()
        self.refresh()
        self.hint.setText(said)

    def stop_workers(self) -> None:
        """关窗时：请查冲突的线程停下并等到它停（模型那头流式，收到下一片就停）。"""
        self._closing = True
        for worker in list(self._conflict_workers):
            try:
                if worker.isRunning():
                    worker.requestInterruption()
                    worker.wait()
            except RuntimeError:
                pass          # 已经被 Qt 释放了

    def workers_running(self) -> bool:
        return any(w.isRunning() for w in self._conflict_workers)

    # ---------------------------------------------------------------- 编辑区

    def show_selected(self) -> None:
        model = self.table.selectionModel()
        sel = model.selectedRows() if model else []
        if not sel or not (0 <= sel[0].row() < len(self.rows)):
            return
        from bll.knowledge.model import SOURCE_ZH, STATUS_ZH

        p = self.rows[sel[0].row()]
        self.edit_id = p.id
        self.title.setText(p.title)
        _pick(self.feature, p.feature)
        _pick(self.layout_combo, p.layout)
        _pick(self.stage, p.stage)
        _pick(self.kind, p.kind)
        _pick(self.priority, int(p.priority or 2))
        _pick(self.owner, p.owner)
        self.customer.setText(p.customer)
        self.terms.setText("、".join(p.match_terms))
        self.body.setPlainText(p.body)
        facts = [SOURCE_ZH.get(p.source, p.source), STATUS_ZH.get(p.status, p.status)]
        if p.db_id is not None and p.updated_by:
            facts.append(f"提议人 {p.updated_by}")
        text = f"正在改：{p.title}（{'，'.join(facts)}）"
        if p.source_ref:
            text += f"　来历：{p.source_ref}"
        self.editing.setText(text)
        if self.rules:
            self._show_pair(p)

    def new_page(self) -> None:
        self.edit_id = ""
        self.table.clearSelection()
        for box in (self.title, self.customer, self.terms):
            box.clear()
        self.body.clear()
        for combo in (self.feature, self.layout_combo, self.stage, self.kind, self.owner):
            combo.setCurrentIndex(0)
        self.priority.setCurrentIndex(1)
        self.editing.setText(self._new_label())
        self.title.setFocus()

    def page_from_editor(self):
        from bll.knowledge.model import RULE_KIND, Page, slugify, split_terms

        title = self.title.text().strip()
        slug = ""
        if self.edit_id.startswith(("shipped:", "local:")):
            slug = self.edit_id.split("/", 1)[-1]       # 同 slug 才盖得住文件里的那一条
        elif self.edit_id.startswith("db:"):
            row = next((p for p in self.rows if p.id == self.edit_id), None)
            slug = row.slug if row is not None else ""
        return Page(slug=slug or slugify(title), title=title, body=self.body.toPlainText(),
                    feature=str(self.feature.currentData() or "any"),
                    layout=str(self.layout_combo.currentData() or "any"),
                    stage=str(self.stage.currentData() or "global"),
                    kind=RULE_KIND if self.rules else str(self.kind.currentData() or "doc"),
                    priority=int(self.priority.currentData() or 2),
                    owner=str(self.owner.currentData() or ""),
                    customer=self.customer.text().strip(),
                    match_terms=split_terms(self.terms.text()),
                    status="pending", source="db")

    def _snapshot_said(self, conn) -> str:
        """改完顺手刷本机快照；刷成了不说话，没刷成说一句。"""
        from bll.knowledge.sources import refresh_snapshot

        ok, said = refresh_snapshot(conn, owner_name())
        return "" if ok else said

    def save(self) -> None:
        from bll.knowledge import store
        from bll.knowledge.lint import lint_pages, say

        page = self.page_from_editor()
        conn = self._host._open_db(self.hint)                     # noqa: SLF001
        if conn is None:
            return
        who = who_label()
        try:
            if self.edit_id.startswith("db:"):
                ok, said = store.update_page(conn, int(self.edit_id[3:]), page, updated_by=who)
            else:
                ok, said = store.add_page(conn, page, updated_by=who)
            if ok:
                said += " " + self._snapshot_said(conn)
        finally:
            conn.close()
        if ok:
            said += say(lint_pages([page]))
            self.refresh()
            if page.id:
                self.edit_id = page.id
        self.hint.setText(said.strip())

    # ---------------------------------------------------------------- 动作

    def selected(self) -> list:
        model = self.table.selectionModel()
        sel = model.selectedRows() if model else []
        return [self.rows[ix.row()] for ix in sel if 0 <= ix.row() < len(self.rows)]

    def confirm_selected(self) -> None:
        from bll.knowledge import store

        pages = self.selected()
        if not pages:
            self.hint.setText(f"没有选中{self._unit_word()}。")
            return
        ids = [p.db_id for p in pages if p.db_id is not None]
        in_files = [p for p in pages if p.db_id is None]      # 随程序发的 + 本机文件
        said = []
        if ids:
            conn = self._host._open_db(self.hint)                 # noqa: SLF001
            if conn is None:
                return
            try:
                said.append(store.set_status(conn, ids, "confirmed", updated_by=who_label()))
                said.append(self._snapshot_said(conn))
            finally:
                conn.close()
        if in_files:
            said.append(f"{_file_pages_said(in_files, unit=self._unit)}本来就在生效。")
        self.refresh()
        self.hint.setText(" ".join(s for s in said if s))

    def _unit_word(self) -> str:
        return "规则" if self.rules else "页"

    def hide_selected(self) -> None:
        from bll.knowledge import store
        from bll.knowledge.model import Page

        pages = self.selected()
        if not pages:
            self.hint.setText(f"没有选中{self._unit_word()}。")
            return
        conn = self._host._open_db(self.hint)                     # noqa: SLF001
        if conn is None:
            return
        who = who_label()
        said = []
        try:
            ids = [p.db_id for p in pages if p.db_id is not None]
            if ids:
                said.append(store.set_status(conn, ids, "hidden", updated_by=who))
            for p in pages:
                if p.db_id is not None:
                    continue
                # 文件里的条目（随程序发的 / 本机文件）：另存一行同 slug 的「已关掉」公司条目盖住它
                # （原件在安装目录或数据盘上，应用里不改它）
                src_said = _FILE_SOURCE_SAID.get(p.source, "文件里的")
                mask = Page(slug=p.slug, title=p.title, body=p.body, feature=p.feature,
                            layout=p.layout, stage=p.stage, kind=p.kind, priority=p.priority,
                            customer=p.customer, match_terms=p.match_terms, owner="",
                            status="hidden", source="db", source_ref=f"关掉{src_said} {p.id}")
                ok, s = store.add_page(conn, mask, updated_by=who)
                said.append(f"已关掉「{p.title}」。" if ok else s)
            said.append(self._snapshot_said(conn))
        finally:
            conn.close()
        self.refresh()
        self.hint.setText(" ".join(s for s in said if s))

    def delete_selected(self) -> None:
        pages = self.selected()
        if not pages:
            return
        ids = [p.db_id for p in pages if p.db_id is not None]
        in_files = [p for p in pages if p.db_id is None]      # 随程序发的 + 本机文件：删不了，只能关掉
        if not ids:
            self.hint.setText(f"{_file_pages_said(in_files, unit=self._unit)}删不了。")
            return
        noun = f" {self._noun}" if self.rules else self._noun      # 「1 条 AI 规则」「1 页公司知识」
        if not self._host._confirm_delete(                         # noqa: SLF001
                f"删除选中的 {len(ids)} {self._unit}{noun}？删除后不可恢复。"):
            return
        said = self.menu_delete([{"id": i} for i in ids])
        if in_files:
            said += f" 另外{_file_pages_said(in_files, unit=self._unit)}删不了。"
        self.hint.setText(said)

    def menu_delete(self, rows: list[dict]) -> str:
        from bll.knowledge import store

        ids = [int(r["id"]) for r in rows if r.get("id") is not None]
        if not ids:
            # 右键点在文件里的条目上（随程序发的 / 本机文件）：行 dict 带着 "source"，照实说是哪一种
            said = f"{_file_pages_said(rows, unit=self._unit) or '文件里的条目'}删不了。"
            self.hint.setText(said)
            return said
        conn = self._host._open_db(self.hint)                     # noqa: SLF001
        if conn is None:
            return self.hint.text()
        try:
            said = store.delete_pages(conn, ids)
            note = self._snapshot_said(conn)
        finally:
            conn.close()
        # 右键一次选了库里的和文件里的：文件里那几条没删，照实说（不许让人以为全删了）
        in_files = [r for r in rows if r.get("id") is None]
        if in_files:
            said += f" 另外{_file_pages_said(in_files, unit=self._unit)}删不了。"
        self.refresh()
        self.hint.setText((said + " " + note).strip())
        return said

    def export_pages(self) -> None:
        from bll.knowledge.pagefile import EXPORT_SUFFIX, export_text

        pages = self.selected() or list(self.rows)
        if not pages:
            self.hint.setText(f"表里没有可导出的{self._unit_word()}。")
            return
        text = export_text(pages, who=owner_name() or "本机")
        if not self._host._exec_dialogs:                          # noqa: SLF001
            self.last_export_text = text
            self.hint.setText(f"（离屏）已备好 {len(pages)} {self._unit}的导出内容。")
            return
        from PySide6.QtWidgets import QFileDialog

        name = "AI规则" if self.rules else "公司知识"
        path, _f = QFileDialog.getSaveFileName(self, f"导出{self._noun}", f"{name}{EXPORT_SUFFIX}",
                                               f"{self._noun} (*{EXPORT_SUFFIX})")
        if not path:
            return
        try:
            Path(path).write_text(text, encoding="utf-8")
        except OSError as exc:
            self.hint.setText(f"没写成：{exc}")
            return
        self.hint.setText(f"已把 {len(pages)} {self._unit}写到 {path}。")

    def import_pages(self) -> None:
        if not self._host._exec_dialogs:                          # noqa: SLF001
            return
        from PySide6.QtWidgets import QFileDialog

        from bll.knowledge.pagefile import EXPORT_SUFFIX

        # 公司知识页签还收整份的资料文件（国标 PDF、作业指导书 Word），读成一页「参考资料」（2026-09-30）
        kinds = f"{self._noun} (*{EXPORT_SUFFIX})"
        if not self.rules:
            kinds = f"{self._noun}与资料文件 (*{EXPORT_SUFFIX} *.pdf *.docx);;" + kinds
        path, _f = QFileDialog.getOpenFileName(self, f"导入{self._noun}", "", kinds + ";;所有文件 (*)")
        if path:
            self.import_from(path)

    def import_from(self, path: str) -> str:
        """读一份 .erpfkb.md 放进公司库（待确认）。返回说给人听的一句。

        导进哪个页签就只收哪一类：在「AI 规矩」里导的，文件里的知识页不收（反过来一样），并说一句。
        公司知识页签还收 PDF / Word：整份读成一页「参考资料」（按条款切好，只按问题检索，`doc_import`）。"""
        from bll.knowledge import store
        from bll.knowledge.pagefile import parse_export

        try:
            raw = Path(path).read_bytes()
        except OSError as exc:
            said = f"读不出这份文件：{exc}"
            self.hint.setText(said)
            return said
        if not self.rules and raw[:4] in (b"%PDF", b"PK\x03\x04", b"\xd0\xcf\x11\xe0"):
            return self._import_document(path)
        text = raw.decode("utf-8-sig", errors="replace")
        pages, problems, origin = parse_export(text)
        mine = [p for p in pages if self._mine(p)]
        other = len(pages) - len(mine)
        conn = self._host._open_db(self.hint)                     # noqa: SLF001
        if conn is None:
            return self.hint.text()
        try:
            _kept, _skipped, said = store.import_pages(
                conn, mine, owner=str(self.owner.currentData() or ""), status="pending",
                updated_by=who_label())
        finally:
            conn.close()
        if origin:
            said = f"来历：{origin}。" + said
        if other:
            said += (f" 文件里另有 {other} 条不是{self._noun}，这里没收"
                     f"（到「{'公司知识' if self.rules else 'AI 规矩'}」页签导入）。")
        if problems:
            said += " 有几条没进来：" + "；".join(problems)
        self.refresh()
        self.hint.setText(said)
        return said

    def _import_document(self, path: str) -> str:
        """一份 PDF / Word 资料 → 一页「参考资料」，放进公司库（待确认，同「从文件导入」的口径）。"""
        from bll.knowledge import store
        from bll.knowledge.doc_import import from_file

        got = from_file(path)
        if not got.ok or got.page is None:
            self.hint.setText(got.note)
            return got.note
        conn = self._host._open_db(self.hint)                     # noqa: SLF001
        if conn is None:
            return self.hint.text()
        try:
            _kept, _skipped, said = store.import_pages(
                conn, [got.page], owner=str(self.owner.currentData() or ""), status="pending",
                updated_by=who_label())
        finally:
            conn.close()
        said = got.note + said
        if got.warnings:
            said += " " + "；".join(got.warnings)
        self.refresh()
        self.hint.setText(said)
        return said
