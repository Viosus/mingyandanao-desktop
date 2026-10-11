"""格式页「转换规则」小窗（2026-10-05）。

用户原话：「现在有一个问题是用户打开转换规则的时候不直观，最好在整理页面里面切换到了某一个功能以后打开规则就是
一个小窗口，只显示此功能相关的规则，比如切到了转excel里面的合同功能，那么窗口里就显示common和contract类的规则，
可以直接做维护」。拍板：**有「审核确认」权限的人在这扇窗里存一条就生效；没有的照知识库那样存成待确认。**

在此之前「转换规则」那颗键跳到知识库「AI 规矩」页签、只按「转格式」筛——合同、订单、对账单、图纸的规则全摆在一起，
人得自己从「版式」那一列认出哪几条归眼前这一条转换；而「各种单据」（旧的 common）那几条在合同、订单、对账单
下面都带（订货明细不带，同日用户拍板：那几格明细表上没有），光看「版式」那一格是看不出来的。

这扇窗**零业务逻辑**：
- 列哪几条：`PagesPanel(scope=Context)` → `assemble.rules_for`，与装配挑规则**同一份判据**；
- 存、确认、关掉、删除、驳回、二选一：全是 `PagesPanel` 那一套（`activity/knowledge_pages_panel.py`），
  **不另写一条存的路**；当场确认那一步也在面板里（`_confirm_after_save` → `store.confirm_now`）；
- 这一条转换走哪条路、带不带规则：格式页 `_rules_scope` 说了算（照 `_on_confirm` 的分路写，用例拿两边交叉核对）；
  不经过模型 / 不带规则的那几条只摆一句事实，不摆列表；
- 「下一次会带几条」那一句照转格式那条路自己取页（文件 + 本机快照，`rules_for` 不给页）算，不照列表
  （列表上可能筛着状态与关键词）。

`PagesPanel` 要宿主给的几样（同知识库那一页 `DictActivity`）：开库 `_open_db`、删 / 驳回之前问一句
`_confirm_delete`、测试开关 `_exec_dialogs` / `_confirm_dialogs`、「问 AI」信号 `ask_ai`。前两样**直接借
`DictActivity` 那两个函数**（两个宿主一份口径，不抄第二份）；「问 AI」由格式页接到它自己的 `ask_ai` 上；
`_exec_dialogs` 由格式页开窗时照它自己的那一格设（2026-10-05 复核：原先窗上恒为真，离屏开窗之后一点删除就卡住）。
有审核权限的人在这里存一条当场确认（面板 `_confirm_after_save`）——**这一条不经 AI 按意思查冲突**，程序查的两道照拦，
见 `activity/knowledge_pages_panel.py` 文件头。
QDialog 不是 QMessageBox（PySide2 + offscreen 上后者必段错误），进了 `tools/win7_dialog_sweep.py`。
界面上不写提示（铁律 12）：标题是这一条转换的名字，下面一句「下一次会带几条」是数据，其余都是面板自己的字。
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from activity.dict_activity import DictActivity
from ui.styles.loader import set_btn_role


class FormatRulesWindow(QDialog):
    """「转换规则」小窗。`scope` 是这一条转换的 `assemble.Context`；None = 这一条不带规则，只摆 `none_said` 那一句。"""

    #: 表格右键「问 AI」：格式页把它接到自己的 `ask_ai` 上（填进对话输入框，不自动发）
    ask_ai = Signal(str)
    #: 测试时置 False：删除 / 驳回不弹确认框、直接放行（同 `DictActivity`）
    _confirm_dialogs = True
    #: 测试时置 False：确认框只建不 exec、按没确认算
    _exec_dialogs = True

    #: 开库与删之前问一句：借知识库那一页的两个函数（同一份口径，`self` 上用到的几样这里都有）
    _open_db = DictActivity._open_db
    _confirm_delete = DictActivity._confirm_delete

    def __init__(self, title: str, scope=None, none_said: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title or "转换规则")
        self._db_why = ""
        self._last_confirm = None
        self.scope = scope
        self.panel = None
        self.count = None
        self.none_label = None

        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(8)
        # 这一条转换叫什么（「转 Excel · 加工承揽合同（附明细表）」，数据）
        head = QLabel(title)
        head.setObjectName("formatRulesTitle")
        head.setWordWrap(True)
        v.addWidget(head)
        if scope is None:
            # 不带规则的那几条：一句事实（`format_activity` 里那几句）
            self.none_label = QLabel(none_said)
            self.none_label.setObjectName("formatRulesNone")
            self.none_label.setProperty("class", "infoText")
            self.none_label.setWordWrap(True)
            v.addWidget(self.none_label)
            v.addStretch()
            self.resize(440, 170)
        else:
            from activity.knowledge_pages_panel import PagesPanel

            # 「下一次会带几条」（数据，`_sync_count`）
            self.count = QLabel("")
            self.count.setObjectName("formatRulesCount")
            self.count.setProperty("class", "infoText")
            self.count.setWordWrap(True)
            v.addWidget(self.count)
            self.panel = PagesPanel(self, rules=True, scope=scope)
            self.panel.refreshed.connect(self._sync_count)
            # 编辑区那一截是定高的，窗一矮列表就被挤成一行；给列表留个底，窗按屏幕可用区取（1366×768 的机器也放得下）
            self.panel.table.setMinimumHeight(140)
            v.addWidget(self.panel, 1)
            self._fit_screen(960, 820)
        bar = QHBoxLayout()
        bar.addStretch()
        close = QPushButton("关闭")
        set_btn_role(close, "ghost")
        close.clicked.connect(self.reject)
        bar.addWidget(close)
        v.addLayout(bar)
        if self.panel is not None:
            self.panel.refresh()

    def _fit_screen(self, width: int, height: int) -> None:
        """窗的大小：不超过所在屏幕的可用区（留一点边）。取不到屏幕就照给的数。"""
        screen = self.screen() if hasattr(self, "screen") else None
        if screen is None:
            from PySide6.QtGui import QGuiApplication

            screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            width, height = min(width, avail.width() - 40), min(height, avail.height() - 40)
        self.resize(max(width, 480), max(height, 360))

    def _sync_count(self) -> None:
        """「下一次会带 N 条规则（M 字）」：照转格式那条路自己取页（文件 + 本机快照）算——那正是下一次转换会读的那一份。
        客户专用的（已确认）另数：它们只在原文提到那家客户或命中词时才带，这里没有原文。
        程序执行的规则另数（2026-10-09 规则中心：它们不发给模型，由程序照着做）。
        字数超过 `knowledge.yaml` 的 `rules.warn_chars`（代码层同缺省）就标成警示色——只是一个数据事实，规则一条不裁。"""
        if self.panel is None or self.count is None:
            return
        from bll.knowledge.assemble import program_rules_for, render_rules, rules_for
        from bll.knowledge.config import settings
        from bll.knowledge.sources import current_owner_name, load_pages

        try:
            pages, _status = load_pages(None, owner=self.scope.owner)
        except Exception:  # noqa: BLE001 - 取不到页就按空的数
            pages = []
        lines = rules_for(self.scope, pages)
        carried = [line.page for line in lines if line.carried]
        chars = len(render_rules(carried))
        k = sum(1 for line in lines if line.group == "customer" and line.page.status == "confirmed")
        owner = self.scope.owner if self.scope.owner is not None else current_owner_name()
        program = program_rules_for(pages, self.scope, owner)
        said = f"下一次会带 {len(carried)} 条规则（{chars} 字）"
        if k:
            said += f"，另有客户专用的 {k} 条只在原文提到那家客户时带"
        if program:
            said += f"；程序执行的 {len(program)} 条不发给模型"
        try:
            warn = int((settings().get("rules") or {}).get("warn_chars") or 0)
        except (TypeError, ValueError):
            warn = 0
        over = bool(warn) and chars > warn
        self.count.setText(said + "。")
        self.count.setProperty("class", "warnText" if over else "infoText")
        self.count.style().unpolish(self.count)
        self.count.style().polish(self.count)

    def stop_workers(self) -> None:
        """关窗时：面板里查冲突的线程请它停下并等它停（同知识库那一页 `dict.stop_workers`）。"""
        if self.panel is not None:
            self.panel.stop_workers()

    def done(self, result) -> None:  # noqa: D102 - Qt 的名字
        self.stop_workers()
        super().done(result)
