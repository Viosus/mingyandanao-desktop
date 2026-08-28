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
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        head.addStretch()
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
