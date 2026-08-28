"""核对页：展示最近一次核对运行的发现列表（violations 如实列出，不遮不掩）。

M1 版：读库展示；重跑核对走 tools/import_samples.py 或 M2 的对话 run_check 工具。
"""

from __future__ import annotations

import json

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

_COLUMNS = ("级别", "规则", "位置", "说明", "期望", "实际")
_SEVERITY_ZH = {"error": "错误", "warning": "提醒", "info": "说明"}


class CheckActivity(PageActivity):
    page_key = "check"
    theme_key = "check"
    page_title = "信息核对"

    def _build(self) -> None:
        #: 当前只看哪一级（""=看全部）。AI 跳转与阶段条都通过 apply_params 设它。
        self._filter = ""
        self._severities: list[str] = []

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

        self._bar = HintBar()
        self._bar.navigate.connect(self.navigate)
        layout.addWidget(self._bar)

        self._hint = QLabel("尚未加载数据。点「刷新」读取最近一次核对结果。")
        self._hint.setProperty("class", "infoText")
        layout.addWidget(self._hint)
        wire_button_cursors(self)

    def refresh(self) -> None:
        try:
            from bll.store import db

            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{exc}")
            return
        try:
            run = conn.execute(
                "SELECT id, started_at, passed, summary, checked_rules_json"
                " FROM check_runs ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if run is None:
                self._hint.setText("")
                self._bar.show_hint(
                    "还没有核对记录。导入料单与合同之后，这里会列出所有对不上的地方。",
                    action="去导入单据", page="chat", params={"focus": "import"})
                self._table.setRowCount(0)
                self._severities = []
                return
            findings = conn.execute(
                "SELECT severity, rule_id, where_text, message, expected, actual"
                " FROM check_findings WHERE check_run_id = ?"
                " ORDER BY CASE severity WHEN 'error' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END, id",
                (run["id"],),
            ).fetchall()
        finally:
            conn.close()

        rules = json.loads(run["checked_rules_json"] or "[]")
        verdict = "通过" if run["passed"] else "未通过"
        self._summary.setText(f"{run['started_at']} · 核对 {len(rules)} 条规则 · {verdict}")
        self._table.setRowCount(len(findings))
        for r, row in enumerate(findings):
            values = (
                _SEVERITY_ZH.get(row["severity"], row["severity"]),
                row["rule_id"], row["where_text"], row["message"],
                row["expected"], row["actual"],
            )
            for c, value in enumerate(values):
                self._table.setItem(r, c, QTableWidgetItem(str(value)))
        self._table.resizeColumnsToContents()
        self._hint.setText(run["summary"] or (f"共 {len(findings)} 条发现。" if findings else "全部规则通过，无发现。"))
        self._severities = [row["severity"] for row in findings]
        if self._filter:
            self._apply_filter()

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
