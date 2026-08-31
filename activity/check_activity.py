"""核对页：展示最近一次核对运行的发现列表（violations 如实列出，不遮不掩）。

两条 2026-08-29 按用户反馈补的（第 4、9 条）：
- **规则列显示中文名**。用户原话：「规则的名字不是中文实在难懂」。中文名与一句话
  说明在 `bll/check/rules.py` 的 `RULE_TITLES`/`RULE_DESCS`，原始 `rule_id`
  存在单元格的 UserRole 里供筛选与追溯——**给人看中文，给机器看 id**。
- **右键能打开出问题的那份文件**（第 4 条）。靠 `check_findings.file_id`；
  老数据没这一列的值时降级到订单级并**说清「没记录具体是哪一份」**，
  不假装打开了正确的那份。
"""

from __future__ import annotations

import json

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from activity._base import PageActivity
from ui.styles.loader import mark_table, set_btn_role, wire_button_cursors
from ui.widgets.hint_bar import HintBar
from ui.widgets.table_menu import install_row_menu

_COLUMNS = ("级别", "规则", "位置", "说明", "期望", "实际")
_SEVERITY_ZH = {"error": "错误", "warning": "提醒", "info": "说明"}


class _RunCheckWorker(QThread):
    """跑核对跑在工作线程：真实数据是 380 张任务单 + 150 行料单，
    十条规则跑下来会卡住界面几秒。本线程不碰任何 Qt 控件（公司 worker 范式）。"""

    done = Signal(object, str)      # (check_run_id | None, 中文人话)

    def __init__(self, order_id: int | None = None, parent=None) -> None:
        super().__init__(parent)
        self._order_id = order_id

    def run(self) -> None:  # noqa: D102
        try:
            from bll.check.from_db import run_check_from_db
            from bll.store import db

            conn = db.connect()
            try:
                run_id, said = run_check_from_db(conn, self._order_id)
            finally:
                conn.close()
            self.done.emit(run_id, said)
        except OSError as e:
            self.done.emit(None, f"打不开数据库：{e}")
        except Exception as e:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[check] 跑核对异常: {e!r}", file=sys.stderr, flush=True)
            self.done.emit(None, "跑核对时出错了，请重试；若反复出现请联系管理员")


class CheckActivity(PageActivity):
    page_key = "check"
    theme_key = "check"
    page_title = "信息核对"

    def _build(self) -> None:
        #: 当前只看哪一级（""=看全部）。AI 跳转与阶段条都通过 apply_params 设它。
        self._filter = ""
        self._severities: list[str] = []
        self._run_worker: _RunCheckWorker | None = None
        #: 显示已忽略的发现（v0.4.1：右键可忽略，这个开关把它们找回来看）
        self._show_dismissed = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        head.addStretch()
        self._filter_hint = QLabel("")
        self._filter_hint.setProperty("class", "infoText")
        head.addWidget(self._filter_hint)
        self._clear_filter_btn = QPushButton("看全部")
        set_btn_role(self._clear_filter_btn, "ghost")
        self._clear_filter_btn.clicked.connect(self._clear_filter)
        self._clear_filter_btn.hide()
        head.addWidget(self._clear_filter_btn)
        self._summary = QLabel("")
        self._summary.setProperty("class", "infoText")
        head.addWidget(self._summary)
        refresh = QPushButton("刷新")
        set_btn_role(refresh, "ghost")
        refresh.clicked.connect(self.refresh)
        head.addWidget(refresh)

        # 跑核对（用户反馈第 9 条最要命的那一层：界面上根本没有发起核对的入口，
        # 用户看到的永远是导入那一次的陈旧结果）。
        self._run_btn = QPushButton("跑核对")
        set_btn_role(self._run_btn, "primary")
        self._run_btn.setToolTip("拿库里的合同、料单、任务单重新对一遍")
        self._run_btn.clicked.connect(self.run_check)
        head.addWidget(self._run_btn)
        self._dismissed_btn = QPushButton("看已忽略")
        set_btn_role(self._dismissed_btn, "muted")
        self._dismissed_btn.setToolTip("忽略过的发现不在列表里，点这里找回来看或恢复")
        self._dismissed_btn.clicked.connect(self._toggle_dismissed)
        head.addWidget(self._dismissed_btn)
        layout.addLayout(head)

        self._table = QTableWidget(0, len(_COLUMNS))
        self._table.setHorizontalHeaderLabels(_COLUMNS)
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.setWordWrap(False)
        mark_table(self._table)
        layout.addWidget(self._table, stretch=1)

        # 右键打开出问题的那份文件（用户反馈第 4 条）
        self._rows: list[dict] = []
        self._menu = install_row_menu(
            self._table, kind="check_finding", label="核对发现",
            row_getter=lambda i: self._rows[i] if 0 <= i < len(self._rows) else None,
            on_ask=self._ask_about, on_result=lambda s: self._hint.setText(s),
            extra=self._extend_menu)
        self._menu.ask_ai.connect(self.ask_ai)

        self._bar = HintBar()
        self._bar.navigate.connect(self.navigate)
        layout.addWidget(self._bar)

        self._hint = QLabel("尚未加载数据。点「刷新」读取最近一次核对结果。")
        self._hint.setProperty("class", "infoText")
        layout.addWidget(self._hint)
        wire_button_cursors(self)

    # ---- 跑核对（用户反馈第 9 条） ----

    def run_check(self, order_id: int | None = None) -> str:
        """发起一次核对。返回中文人话——AI 走这条路时这句会回灌给模型。

        跑在工作线程里，所以这里只返回「已开始」；结果到了再由 `_on_checked`
        更新界面。**不假装同步完成**（铁律 3）。
        """
        if self._run_worker is not None:
            return "上一次核对还在跑，等它跑完再来。"
        self._run_btn.setEnabled(False)
        self._run_btn.setText("正在核对…")
        self._hint.setText("正在重新核对：先补任务单归属，再逐条跑规则。")
        self._run_worker = _RunCheckWorker(order_id, self)
        self._run_worker.done.connect(self._on_checked)
        self._run_worker.finished.connect(self._clear_run_worker)
        self._run_worker.start()
        return "已开始重新核对，跑完会在核对页列出结果。"

    def _clear_run_worker(self) -> None:
        self._run_worker = None
        self._run_btn.setEnabled(True)
        self._run_btn.setText("跑核对")

    def _on_checked(self, run_id, said: str) -> None:
        self.refresh()
        self._hint.setText(said)
        self.notify_stage_changed()

    def refresh(self) -> None:
        try:
            from bll.store import db

            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{exc}")
            return
        try:
            run = conn.execute(
                "SELECT id, started_at, passed, summary, checked_rules_json,"
                " inputs_json FROM check_runs ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if run is None:
                self._hint.setText("")
                self._bar.show_hint(
                    "还没有核对记录。导入料单与合同之后，这里会列出所有对不上的地方。",
                    action="去导入单据", page="chat", params={"focus": "import"})
                self._table.setRowCount(0)
                self._severities = []
                return
            wanted = 1 if self._show_dismissed else 0
            findings = conn.execute(
                "SELECT id, file_id, severity, rule_id, where_text, message,"
                " expected, actual"
                " FROM check_findings WHERE check_run_id = ? AND dismissed = ?"
                " ORDER BY CASE severity WHEN 'error' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END, id",
                (run["id"], wanted),
            ).fetchall()
            n_dismissed = conn.execute(
                "SELECT COUNT(*) FROM check_findings WHERE check_run_id = ?"
                " AND dismissed = 1", (run["id"],)).fetchone()[0]
        finally:
            conn.close()

        from bll.check.rules import rule_desc, rule_title

        rules = json.loads(run["checked_rules_json"] or "[]")
        verdict = "通过" if run["passed"] else "未通过"
        # 汇总行也把规则名翻成中文列出来（第 9 条：不知道触发了什么规则）
        names = "、".join(rule_title(r) for r in rules[:6])
        more = f" 等 {len(rules)} 条" if len(rules) > 6 else ""
        self._summary.setText(
            f"{run['started_at']} · 核对 {len(rules)} 条规则 · {verdict}")
        # tooltip 两段：查了什么规则（第 9 条那层）+ 拿什么单据跑的（输入清单）。
        # **追加不替换**——规则名那半是先交付的功能。
        tip = f"这一次查了：{names}{more}" if names else ""
        tip_inputs = self._describe_run_inputs(run)
        if tip_inputs:
            tip = f"{tip}{chr(10)}{tip_inputs}" if tip else tip_inputs
        self._summary.setToolTip(tip)

        self._rows = [dict(f) for f in findings]
        self._table.setRowCount(len(findings))
        for r, row in enumerate(findings):
            rid = str(row["rule_id"] or "")
            values = (
                _SEVERITY_ZH.get(row["severity"], row["severity"]),
                rule_title(rid), row["where_text"], row["message"],
                row["expected"], row["actual"],
            )
            for c, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if c == 1:
                    # 中文给人看，原 id 留在数据里供筛选与追溯
                    item.setData(Qt.ItemDataRole.UserRole, rid)
                    desc = rule_desc(rid)
                    item.setToolTip(f"{desc}（规则 {rid}）" if desc else f"规则 {rid}")
                self._table.setItem(r, c, item)
        self._table.resizeColumnsToContents()
        if self._show_dismissed:
            self._hint.setText(f"这里是被忽略的 {len(findings)} 条发现——"
                               "右键可以恢复显示。" if findings
                               else "没有被忽略的发现。")
        else:
            base = run["summary"] or (f"共 {len(findings)} 条发现。" if findings
                                      else "全部规则通过，无发现。")
            if n_dismissed:
                base += f"　另有 {n_dismissed} 条已忽略（点「看已忽略」查看）。"
            self._hint.setText(base)
        self._severities = [row["severity"] for row in findings]
        if self._filter:
            self._apply_filter()

    @staticmethod
    def _describe_run_inputs(run) -> str:
        """把这次核对的输入清单翻成中文（「没查出问题」很可能只是没喂进去）。"""
        from bll.check.from_db import describe_inputs

        try:
            inputs = json.loads(run["inputs_json"] or "[]")
        except (ValueError, TypeError, KeyError, IndexError):
            return ""
        if not isinstance(inputs, dict) or not inputs:
            return "这条记录没有留下输入清单（v0.3 之前跑的）。"
        return f"这一次用的是：{describe_inputs(inputs)}"

    def _toggle_dismissed(self) -> None:
        self._show_dismissed = not self._show_dismissed
        self._dismissed_btn.setText("回到未忽略" if self._show_dismissed else "看已忽略")
        self.refresh()

    def _extend_menu(self, menu, rows: list[dict]) -> None:
        """右键补「忽略/恢复」（v0.4.1 用户拍板：右键错误和提醒就能有选项）。"""
        if not rows:
            return
        menu.addSeparator()
        zh = {"error": "错误", "warning": "提醒", "info": "说明"}
        kinds = "、".join(sorted({zh.get(str(r.get("severity")), "发现")
                                  for r in rows}))
        if self._show_dismissed:
            menu.addAction(f"恢复这 {len(rows)} 条的显示" if len(rows) > 1
                           else "恢复显示",
                           lambda: self._dismiss_rows(rows, restore=True))
        else:
            act = menu.addAction(f"忽略这 {len(rows)} 条{kinds}" if len(rows) > 1
                                 else f"忽略这条{kinds}",
                                 lambda: self._dismiss_rows(rows, restore=False))
            act.setToolTip("忽略后重跑核对也不再列出；「看已忽略」里随时能恢复")

    def _dismiss_rows(self, rows: list[dict], *, restore: bool) -> None:
        from bll.check.dismiss import dismiss_findings, restore_findings
        from bll.store import db

        ids = [int(r["id"]) for r in rows if r.get("id") is not None]
        if not ids:
            self._hint.setText("这些行没有带出主键，忽略不了。")
            return
        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{exc}")
            return
        try:
            said = (restore_findings if restore else dismiss_findings)(conn, ids)
        finally:
            conn.close()
        self.refresh()
        self.notify_stage_changed()      # 角标里的错误数会变
        self._hint.setText(said)

    def _ask_about(self, rows: list[dict]) -> str:
        """「问 AI」的问句：用中文规则名，别把英文 id 甩给用户看。"""
        from bll.check.rules import rule_title

        names = []
        for row in rows[:3]:
            name = rule_title(str(row.get("rule_id") or ""))
            if name and name not in names:
                names.append(name)
        where = str(rows[0].get("where_text") or "").strip()
        head = "、".join(names) or "这几条核对发现"
        tail = f"（位置：{where}）" if where else ""
        return f"核对里的「{head}」{tail}是什么意思？我该怎么处理？"

    # ---- 定位（AI 跳转与阶段条都走这里） ----

    def apply_params(self, params: dict) -> str:
        """按级别过滤并定位。返回中文人话——AI 跳转后这句会回灌给模型。"""
        severity = str(params.get("severity") or "").strip()
        if severity and severity not in _SEVERITY_ZH:
            # 认不出的级别不静默忽略，也不猜（铁律 3）
            return f"「{severity}」不是有效的级别，核对页只认错误、提醒、说明三级。"

        self._filter = severity
        # focus=errors 是阶段条的口径，等同于只看错误
        if not severity and str(params.get("focus") or "") == "errors":
            self._filter = "error"
        self._apply_filter()

        total = len(self._severities)
        if not total:
            return "已打开核对页，但库里还没有核对记录。"
        if not self._filter:
            return f"已打开核对页，共 {total} 条发现都列在这里。"
        shown = sum(1 for s in self._severities if s == self._filter)
        zh = _SEVERITY_ZH.get(self._filter, self._filter)
        if not shown:
            return f"已打开核对页；这一次没有{zh}级的发现，{total} 条其他发现仍列着。"
        return f"已打开核对页，已筛出 {shown} 条{zh}（共 {total} 条发现）。"

    def _apply_filter(self) -> None:
        """按当前级别隐藏不相干的行（不动数据，只动可见性）。"""
        for r, sev in enumerate(self._severities):
            self._table.setRowHidden(r, bool(self._filter) and sev != self._filter)
        self._filter_hint.setText(
            f"当前只看「{_SEVERITY_ZH.get(self._filter, self._filter)}」——点「看全部」恢复"
            if self._filter else "")
        self._clear_filter_btn.setVisible(bool(self._filter))
        if self._filter:
            for r, sev in enumerate(self._severities):
                if sev == self._filter:
                    self._table.scrollToItem(self._table.item(r, 0))
                    self._table.selectRow(r)
                    break

    def _clear_filter(self) -> None:
        self._filter = ""
        self._apply_filter()
