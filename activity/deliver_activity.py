"""交付页：把要给车间/客户的东西**导出到指定文件夹**（用户反馈 v0.4 第 5 条）。

原话：「接单和交付页面不该是同一个，接单是从链接的文件夹中拉取，交付是输出到
指定文件夹」。此前交付阶段落在订单页上（STAGE_PAGES["deliver"]="orders"），
导出按钮也挤在台账头部——职责混在一起。现在分家：

- **接单**（订单页）：台账 + 从客户资料源拉取导入；
- **交付**（本页）：四条导出出口 + 导出历史 + 导出目录管理。

价格口径照抄订单页的两道闸（别混）：提料分单是「下车间版」按定义无价格；
带价版才查账号权限 `can_see_price`，无权限**不藏按钮**、标注说明（公司文案惯例）。
导出历史读 `files` 里 doc_kind='export' 的登记（`register_export` 落的），
交付阶段的完成判定（`bll/workflow/stages._stage_deliver`）数的就是它。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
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
from ui.widgets.table_menu import install_row_menu

#: 导出记录 kind → 中文（登记时 register_export 写的 kind）
_EXPORT_KIND_ZH = {
    "export_xlsx": "表格", "export_csv": "表格(CSV)", "export_docx": "文书",
    "export_pdf": "PDF", "export_dxf": "图纸",
}


class DeliverActivity(PageActivity):
    page_key = "deliver"
    theme_key = "order"
    page_title = "交付"

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        head.addStretch()
        self._dir_label = QLabel("")
        self._dir_label.setProperty("class", "infoText")
        head.addWidget(self._dir_label)
        # 「打开导出目录」2026-09-15 删（用户「所有链接本地盘的接口全都弃用」）：导出产物登记进
        # files 并上云，从下面的历史表双击就能打开，本机目录不再是入口
        change_dir = QPushButton("改导出目录")
        set_btn_role(change_dir, "ghost")
        change_dir.setToolTip("导出目录在设置页的「高级」组里选")
        change_dir.clicked.connect(
            lambda: self.go("settings", {"focus": "advanced"}))
        head.addWidget(change_dir)
        layout.addLayout(head)

        # 四条导出出口
        bar = QHBoxLayout()
        plain = QPushButton("导出提料分单")
        set_btn_role(plain, "primary")
        plain.setToolTip("下车间版：不含单价与金额")
        plain.clicked.connect(lambda: self._export_material(with_price=False))
        bar.addWidget(plain)
        self._priced_btn = QPushButton("导出带价料单")
        set_btn_role(self._priced_btn, "ghost")
        self._priced_btn.clicked.connect(lambda: self._export_material(with_price=True))
        bar.addWidget(self._priced_btn)
        sheets = QPushButton("导出生产任务单")
        set_btn_role(sheets, "ghost")
        sheets.clicked.connect(self._export_task_sheets)
        bar.addWidget(sheets)
        self._contract_btn = QPushButton("生成合同文书")
        set_btn_role(self._contract_btn, "ghost")
        self._contract_btn.setToolTip("在工作区打开合同表单，预填后确认生成 Word")
        self._contract_btn.clicked.connect(
            lambda: self.go("form", {"form": "contract"}))
        bar.addWidget(self._contract_btn)
        bar.addStretch()
        layout.addLayout(bar)

        cap = QLabel("导出历史（登记在文件档案里的交付产物）")
        cap.setProperty("class", "panelCaption")
        layout.addWidget(cap)

        self._table = QTableWidget(0, 3)
        self._table.setHorizontalHeaderLabels(("时间", "类型", "文件"))
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.horizontalHeader().setStretchLastSection(True)
        mark_table(self._table)
        self._rows: list[dict] = []
        menu = install_row_menu(
            self._table, kind="file", label="导出记录",
            row_getter=lambda i: self._rows[i] if 0 <= i < len(self._rows) else None,
            on_result=lambda t: self._hint.setText(t))
        menu.ask_ai.connect(self.ask_ai)
        self._table.itemDoubleClicked.connect(self._open_row)
        layout.addWidget(self._table, stretch=1)

        self._hint = QLabel("双击一条记录直接打开文件（本体在云端，会自动取回本机）。")
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)
        layout.addWidget(self._hint)
        wire_button_cursors(self)

    # ------------------------------------------------------------ 数据

    def refresh(self) -> None:
        from bll.exports import export_root
        from bll.store import db

        try:
            self._dir_label.setText(f"导出到:{export_root()}")
        except OSError:
            self._dir_label.setText("导出目录建不出来，去设置页检查")
        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库:{exc}")
            self._db_why = str(exc)
            return
        self._db_why = ""
        try:
            rows = [dict(r) for r in conn.execute(
                "SELECT id, src_path, archive_path, oss_key, kind, created_at FROM files"
                " WHERE doc_kind = 'export' ORDER BY id DESC LIMIT 200")]
        finally:
            conn.close()
        self._rows = rows
        self._table.setRowCount(len(rows))
        from pathlib import Path

        for i, r in enumerate(rows):
            values = (str(r.get("created_at") or ""),
                      _EXPORT_KIND_ZH.get(str(r.get("kind") or ""), r.get("kind") or ""),
                      Path(str(r.get("src_path") or "")).name)
            for c, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if c == 2:
                    # 悬停说的是云端状态，不再显示导出那一刻的本机路径（2026-09-15）
                    key = str(r.get("oss_key") or "").strip()
                    item.setToolTip(f"云端：{key}" if key else "还没上云（等补传）")
                self._table.setItem(i, c, item)
        self._table.resizeColumnsToContents()
        self._sync_price_permission()
        if not rows:
            self._hint.setText("还没有导出过任何交付文件。上面四枚按钮就是出口。")

    def apply_params(self, params: dict) -> str:
        why = getattr(self, "_db_why", "")
        if why:
            # 这句会回给 AI 转述给用户：库没打开就不能说「还没有导出记录」（2026-09-15）
            return f"已打开交付页，但列不出导出历史：打不开数据库——{why}"
        n = self._table.rowCount()
        return (f"已打开交付页，导出历史共 {n} 条。" if n
                else "已打开交付页，还没有导出记录——四枚导出按钮在页面上方。")

    # ------------------------------------------------------------ 动作

    def _sync_price_permission(self) -> None:
        """带价版按权限标注（不藏入口，公司文案惯例；口径与原订单页一致）。"""
        try:
            from bll.auth.service import can_see_price

            allowed = can_see_price()
        except Exception:  # noqa: BLE001 - 鉴权模块出问题时按保守处理
            allowed = False
        self._priced_btn.setEnabled(allowed)
        self._priced_btn.setText("导出带价料单" if allowed else "导出带价料单（无权限）")

    def _open_row(self, item: QTableWidgetItem) -> None:
        """双击一条导出记录：**按 file_id 取件**再打开（2026-09-15）。

        原先直接 `open_file(src_path)`——那是导出那一刻写文件的本机路径，换台机器、
        改过导出目录、数据盘搬过家就是「文件已经不在了」，而这一行明明带着 id、本体在云端。
        """
        from bll.files_open import local_path_for, open_file

        i = item.row()
        if not (0 <= i < len(self._rows)):
            return
        fid = self._rows[i].get("id")
        if fid is None:
            self._hint.setText("这一条没有带库里的编号，没法取件。")
            return
        path, note = local_path_for(int(fid))
        if not path:
            self._hint.setText(note or "这份文件取不回来。")
            return
        _ok, said = open_file(path)
        self._hint.setText(f"{note} {said}".strip() if note else said)

    def _export_material(self, *, with_price: bool) -> None:
        try:
            from bll.exports import export_material_list
            from bll.store import db

            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库:{exc}")
            return
        try:
            # export_material_list 内部已 register_export（W4·A5），这里不再重复登记
            path = export_material_list(conn, with_price=with_price)
        except ValueError as exc:
            self._hint.setText(str(exc))
            return
        except OSError as exc:
            self._hint.setText(f"导出文件写不出去:{exc}")
            return
        finally:
            conn.close()
        kind = "带单价料单" if with_price else "提料分单（下车间版，不含价格）"
        self._after_export(f"已导出{kind}:{path}")

    def _export_task_sheets(self) -> None:
        try:
            from bll.exports import export_task_sheets
            from bll.store import db

            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库:{exc}")
            return
        try:
            path = export_task_sheets(conn)      # 内部已 register_export
        except ValueError as exc:
            self._hint.setText(str(exc))
            return
        except OSError as exc:
            self._hint.setText(f"导出文件写不出去:{exc}")
            return
        finally:
            conn.close()
        self._after_export(f"已导出生产任务单:{path}")

    def _after_export(self, msg: str) -> None:
        self.refresh()
        self._hint.setText(msg)
        self.notify_stage_changed()
