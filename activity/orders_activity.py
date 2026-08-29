"""订单页：订单/任务单总览表（读 SQLite，刷新按需连接）。

M1 版：展示已入库的生产任务单列表与订单统计；导入入口是 tools/import_samples.py
（CLI）或后续 M2 的 AI 对话 import_file 工具。价格字段本页不显示（敏感字段，
按 CLAUDE.md 口径先一律隐藏，M4 接账号权限后放开给有权限角色）。
"""

from __future__ import annotations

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

_COLUMNS = ("任务单号", "质量等级", "客户名称", "项目名称", "业务员", "制单日期", "交货日期", "数量", "面积㎡")


class OrdersActivity(PageActivity):
    page_key = "orders"
    theme_key = "order"
    page_title = "订单"

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        head.addStretch()
        self._stats = QLabel("")
        self._stats.setProperty("class", "infoText")
        head.addWidget(self._stats)
        refresh = QPushButton("刷新")
        set_btn_role(refresh, "ghost")
        refresh.clicked.connect(self.refresh)
        head.addWidget(refresh)
        export_plain = QPushButton("导出提料分单")
        set_btn_role(export_plain, "ghost")
        export_plain.setToolTip("下车间版：不含单价与金额")
        export_plain.clicked.connect(lambda: self._export_material(with_price=False))
        head.addWidget(export_plain)
        self._export_priced_btn = QPushButton("导出带价料单")
        set_btn_role(self._export_priced_btn, "ghost")
        self._export_priced_btn.clicked.connect(lambda: self._export_material(with_price=True))
        head.addWidget(self._export_priced_btn)
        layout.addLayout(head)

        self._table = QTableWidget(0, len(_COLUMNS))
        self._table.setHorizontalHeaderLabels(_COLUMNS)
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.horizontalHeader().setStretchLastSection(True)
        mark_table(self._table)
        layout.addWidget(self._table, stretch=1)

        # 右键菜单（用户反馈第 7 条）。「移动」在这一页尤其要紧：实测 380 张任务单
        # 来自 77 个不同客户，而库里只有 1 个订单，365 张需要人工归属。
        self._rows: list[dict] = []
        self._menu = install_row_menu(
            self._table, kind="task_sheet", label="任务单",
            row_getter=lambda i: self._rows[i] if 0 <= i < len(self._rows) else None,
            on_delete=self._delete_rows, on_move=self._move_rows,
            on_result=self._hint_later)
        self._menu.ask_ai.connect(self.ask_ai)

        self._bar = HintBar()
        self._bar.navigate.connect(self.navigate)      # 转给壳层去跳转
        layout.addWidget(self._bar)

        self._hint = QLabel("尚未加载数据。点「刷新」读取数据库。")
        self._hint.setProperty("class", "infoText")
        layout.addWidget(self._hint)
        wire_button_cursors(self)

    def refresh(self) -> None:
        try:
            from bll.store import db, stores

            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{exc}")
            return
        try:
            # id 必须带出来（2026-08-29）：右键菜单要靠主键回查所属文件、
            # 批量移动也要靠它。原先只 SELECT 显示用的九列，行和库里的记录断了联系。
            rows = conn.execute(
                "SELECT id, file_id, order_id, task_no, quality_grade, customer,"
                " project_name, salesman, order_date, delivery_date,"
                " total_qty, total_area_m2"
                " FROM task_sheets ORDER BY task_no"
            ).fetchall()
            self._stats.setText(stores.order_stats_text(conn))
        finally:
            conn.close()

        #: 行缓存：表格里第 r 行对应的库记录（右键菜单要用）
        self._rows = [dict(r) for r in rows]
        self._table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            values = (
                row["task_no"], row["quality_grade"], row["customer"],
                row["project_name"], row["salesman"], row["order_date"],
                row["delivery_date"],
                "" if row["total_qty"] is None else str(row["total_qty"]),
                "" if row["total_area_m2"] is None else f"{row['total_area_m2']:.2f}",
            )
            for c, value in enumerate(values):
                self._table.setItem(r, c, QTableWidgetItem(str(value)))
        self._table.resizeColumnsToContents()
        if rows:
            self._hint.setText(f"共 {len(rows)} 张任务单。")
            self._bar.clear()
        else:
            self._hint.setText("")
            self._bar.show_hint(
                "库里还没有单据。把料单、合同或任务单导进来，才能核对与报价。",
                action="去接单页导入", page="chat", params={"focus": "import"})
        self._sync_price_permission()

    # ---- 右键菜单的三个动作（用户反馈第 7 条） ----

    def _hint_later(self, said: str) -> None:
        self._hint.setText(said)

    def _delete_rows(self, rows: list[dict]) -> str:
        """从库里删任务单（连同明细）。**不动磁盘上的原始文件**。"""
        from bll.store import db

        ids = [int(r["id"]) for r in rows if r.get("id") is not None]
        if not ids:
            return "选中的行没有带出主键，删不了。"
        conn = db.connect()
        try:
            with conn:
                conn.executemany("DELETE FROM task_lines WHERE task_sheet_id = ?",
                                 [(i,) for i in ids])
                conn.executemany("DELETE FROM task_sheets WHERE id = ?",
                                 [(i,) for i in ids])
        finally:
            conn.close()
        self.refresh()
        self.notify_stage_changed()
        return f"已从列表中删除 {len(ids)} 张任务单（磁盘上的原始文件没有动）。"

    def _move_rows(self, rows: list[dict]) -> str:
        """把选中的任务单归到某个订单。"""
        from PySide6.QtWidgets import QInputDialog

        from bll.store import db, links

        ids = [int(r["id"]) for r in rows if r.get("id") is not None]
        if not ids:
            return "选中的行没有带出主键，移不了。"
        conn = db.connect()
        try:
            orders = links.orders_for_picker(conn)
            if not orders:
                return ("库里还没有订单，没法归属。先导入一份合同或料单建出订单，"
                        "再回来移动。")
            labels = ["（取消归属）"] + [
                f"{o['customer'] or '未提供客户'} · {o['contract_no'] or '无合同号'}"
                f" · {o['project_name'] or '未提供项目'}" for o in orders]
            choice, ok = QInputDialog.getItem(
                self, "移动到哪个订单", f"把选中的 {len(ids)} 张任务单归到：",
                labels, 0, False)
            if not ok:
                return ""
            i = labels.index(choice)
            order_id = None if i == 0 else int(orders[i - 1]["id"])
            said = links.move_task_sheets(conn, ids, order_id)
        finally:
            conn.close()
        self.refresh()
        self.notify_stage_changed()
        return said

    # ---- 定位（AI 跳转与阶段条都走这里） ----

    def apply_params(self, params: dict) -> str:
        """按关键词定位到某一行。返回中文人话——AI 跳转后这句会回灌给模型。"""
        keyword = str(params.get("keyword") or "").strip()
        if not keyword:
            # 没给关键词就是单纯打开这一页，如实说，不假装定位了
            n = self._table.rowCount()
            return f"已打开订单页，共 {n} 张任务单。" if n else "已打开订单页，库里还没有单据。"

        hits = []
        for r in range(self._table.rowCount()):
            row_text = " ".join(
                (self._table.item(r, c).text() if self._table.item(r, c) else "")
                for c in range(self._table.columnCount()))
            if keyword in row_text:
                hits.append(r)

        if not hits:
            return f"已打开订单页，但没找到含「{keyword}」的单据。"

        self._table.selectRow(hits[0])
        self._table.scrollToItem(self._table.item(hits[0], 0))
        first = self._table.item(hits[0], 0)
        task_no = first.text() if first else "未提供"
        if len(hits) == 1:
            return f"已打开订单页并定位到「{task_no}」。"
        return f"已打开订单页，含「{keyword}」的有 {len(hits)} 张，已定位到第一张「{task_no}」。"

    def _sync_price_permission(self) -> None:
        """无看价权限时不隐藏按钮，而是禁用并在标题后缀标注（公司文案惯例）。"""
        allowed = True
        try:
            from bll.auth.service import can_see_price

            allowed = can_see_price()
        except ImportError:
            allowed = True  # 账号模块未就绪 → 单机模式缺省可见
        btn = getattr(self, "_export_priced_btn", None)
        if btn is None:
            return
        btn.setEnabled(allowed)
        btn.setText("导出带价料单" if allowed else "导出带价料单（无权限）")

    def _export_material(self, *, with_price: bool) -> None:
        from PySide6.QtWidgets import QMessageBox

        from ui.styles.loader import apply_message_box_style

        try:
            from bll.exports import export_material_list
            from bll.store import db

            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{exc}")
            return
        try:
            path = export_material_list(conn, with_price=with_price)
        except ValueError as exc:
            self._hint.setText(str(exc))
            return
        except OSError as exc:
            self._hint.setText(f"导出文件写不出去：{exc}")
            return
        finally:
            conn.close()

        kind = "带单价料单" if with_price else "提料分单（下车间版，不含价格）"
        msg = f"已导出{kind}：{path}"
        self._hint.setText(msg)
        box = QMessageBox(self)
        box.setWindowTitle("导出完成")
        box.setText(msg)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.button(QMessageBox.StandardButton.Ok).setText("知道了")
        apply_message_box_style(box)
        box.exec()
