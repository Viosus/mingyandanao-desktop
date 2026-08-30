"""格式页：手写/拍照单据 → 识别 → 自检 → 逐格人工核对 → 导出（第 11 条），
外加「读图纠错」——教系统认识本厂图纸的私有约定（第 16 条）。

第六个业务阶段（接单 → **格式** → 核对 → …）的承载页。两个子页签：

- **格式转换**：拖进一张手写料单照片 → qwen-vl 识别成表 → 七类硬约束自检
  （bll/parsers/scan_selfcheck）→ 表格里逐格核对改错 → 勾选无误的行 →
  导出 Excel/Word/PDF/DXF（或把原图作光栅底图嵌进 DXF 供人描）。
  **识别恒不可信**（CLAUDE.md 实测：6 个字段最好只对 1 个），有 issue 的行
  默认不勾选，永远没有「识别直接入库」的路径。
- **读图纠错**：扫一张 DXF 把没教过的图层列出来，人逐条给含义
  （read_hints，pending → confirmed 闭环）；confirmed 的认知会拼进读图提示词。

识别跑在 QThread（打视觉模型要几秒到几十秒，不能卡界面；worker 不碰控件）。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from ui.styles.loader import mark_table, set_btn_role, wire_button_cursors

#: 识别表的列 = ScanTable 的列 + 前置的勾选列
_CHECK_COL = 0


class _RecognizeWorker(QThread):
    """识别一张照片：读字节 → vision → selfcheck。全程不碰 Qt 控件。"""

    done = Signal(object, str)      # (ScanTable | None, 中文错误)

    def __init__(self, path: str, parent=None) -> None:
        super().__init__(parent)
        self._path = path

    def run(self) -> None:  # noqa: D102
        try:
            from bll.parsers.scan_material import read_image_bytes, recognize_material_photo
            from bll.parsers.scan_selfcheck import selfcheck
            from bll.store import db

            data, err = read_image_bytes(self._path)
            if err:
                self.done.emit(None, err)
                return
            conn = db.connect()
            try:
                table = recognize_material_photo(data, source_file=self._path,
                                                 conn=conn)
                if table.rows:
                    selfcheck(table, conn=conn)
            finally:
                conn.close()
            self.done.emit(table, "")
        except Exception as e:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[format] 识别异常: {e!r}", file=sys.stderr, flush=True)
            self.done.emit(None, "识别时出错了，请重试；若反复出现请联系管理员")


class FormatActivity(PageActivity):
    page_key = "format"
    theme_key = "order"
    page_title = "格式"

    def _build(self) -> None:
        self._table_data = None          # 当前的 ScanTable
        self._worker: _RecognizeWorker | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        layout.addWidget(title)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_convert_tab(), "格式转换")
        self._tabs.addTab(self._build_readhints_tab(), "读图纠错")
        layout.addWidget(self._tabs, stretch=1)
        wire_button_cursors(self)
        self.setAcceptDrops(True)

    # ------------------------------------------------------------ 拖放

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if not paths:
            return
        event.acceptProposedAction()
        suffix = Path(paths[0]).suffix.lower()
        if suffix == ".dxf":
            self._tabs.setCurrentIndex(1)
            self._survey_path(paths[0])
        else:
            self._tabs.setCurrentIndex(0)
            self._recognize_path(paths[0])

    # ------------------------------------------------------------ 格式转换页签

    def _build_convert_tab(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(8)

        bar = QHBoxLayout()
        pick = QPushButton("选择手写件照片")
        set_btn_role(pick, "primary")
        pick.clicked.connect(self._pick_photo)
        bar.addWidget(pick)
        self._underlay_btn = QPushButton("原图转描图底 DXF")
        set_btn_role(self._underlay_btn, "ghost")
        self._underlay_btn.setToolTip(
            "把原图铺进 DXF 当参照底图，在 CAD 里照着描。手绘线条自动转成 CAD 图做不到，"
            "描图是能做到的最快路径")
        self._underlay_btn.setEnabled(False)
        self._underlay_btn.clicked.connect(self._export_underlay)
        bar.addWidget(self._underlay_btn)
        bar.addStretch()
        # 四条导出出口（核对完才可用）
        self._export_btns: list[QPushButton] = []
        for text, handler in (("导出 Excel", self._export_xlsx),
                              ("导出 Word", self._export_docx),
                              ("导出 PDF", self._export_pdf),
                              ("导出编号图 DXF", self._export_dxf)):
            btn = QPushButton(text)
            set_btn_role(btn, "ghost")
            btn.setEnabled(False)
            btn.clicked.connect(handler)
            bar.addWidget(btn)
            self._export_btns.append(btn)
        v.addLayout(bar)

        from bll.parsers.scan_table import COLUMNS

        self._grid = QTableWidget(0, len(COLUMNS) + 1)
        self._grid.setHorizontalHeaderLabels(["入库", *[zh for _k, zh in COLUMNS]])
        self._grid.verticalHeader().setVisible(False)
        self._grid.setAlternatingRowColors(True)
        self._grid.horizontalHeader().setStretchLastSection(True)
        # 表格可编辑——「逐格人工核对」就是在这里改
        self._grid.itemChanged.connect(self._on_cell_edited)
        mark_table(self._grid)
        from ui.widgets.table_menu import install_row_menu

        # 右键（第 7 条的覆盖要求）。识别行没入库，「打开所属文件」会置灰说明原因
        g_menu = install_row_menu(
            self._grid, kind="scan_row", label="识别行",
            row_getter=self._scan_row_dict,
            on_result=lambda t: self._hint.setText(t))
        g_menu.ask_ai.connect(self.ask_ai)
        v.addWidget(self._grid, stretch=1)

        self._issues = QLabel("")
        self._issues.setProperty("class", "infoText")
        self._issues.setWordWrap(True)
        v.addWidget(self._issues)

        self._hint = QLabel(
            "把手写或拍照的料单拖进来（或点「选择手写件照片」）。识别只是起个头："
            "每一格都要人工核对，有问题的行会标出来且默认不勾选。")
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)
        v.addWidget(self._hint)
        return page

    def _pick_photo(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择手写件照片", "",
            "图片 (*.png *.jpg *.jpeg);;所有文件 (*)")
        if path:
            self._recognize_path(path)

    def _recognize_path(self, path: str) -> None:
        if self._worker is not None:
            self._hint.setText("上一张还在识别，等它出来再拖下一张。")
            return
        self._source_path = path
        self._underlay_btn.setEnabled(True)
        self._hint.setText("正在识别……打视觉模型要几秒到几十秒。")
        self._worker = _RecognizeWorker(path, self)
        self._worker.done.connect(self._on_recognized)
        self._worker.finished.connect(self._clear_worker)
        self._worker.start()

    def _clear_worker(self) -> None:
        self._worker = None

    def _on_recognized(self, table, err: str) -> None:
        if table is None:
            self._hint.setText(err or "识别失败")
            return
        self._table_data = table
        self._fill_grid()
        if not table.rows:
            self._hint.setText(table.note or "没识别出内容。")
            return
        n_issues = sum(1 for r in table.detail_rows if r.issues)
        self._hint.setText(
            f"{table.note}　自检发现 {n_issues} 行有问题（已标出、默认不勾选）。"
            "逐格核对、把改好的行勾上，然后导出。")

    def _fill_grid(self) -> None:
        from bll.parsers.scan_table import COLUMNS

        table = self._table_data
        self._grid.blockSignals(True)
        try:
            rows = table.detail_rows if table else []
            self._grid.setRowCount(len(rows))
            for i, row in enumerate(rows):
                check = QTableWidgetItem()
                check.setFlags(Qt.ItemFlag.ItemIsUserCheckable
                               | Qt.ItemFlag.ItemIsEnabled)
                check.setCheckState(Qt.CheckState.Checked if row.selected
                                    else Qt.CheckState.Unchecked)
                if row.issues:
                    check.setToolTip("；".join(row.issues))
                self._grid.setItem(i, _CHECK_COL, check)
                for c, (key, _zh) in enumerate(COLUMNS, start=1):
                    item = QTableWidgetItem(row.get(key))
                    if row.issues:
                        item.setToolTip("；".join(row.issues))
                    self._grid.setItem(i, c, item)
            self._grid.resizeColumnsToContents()
        finally:
            self._grid.blockSignals(False)
        self._sync_issue_label()
        self._sync_export_buttons()

    def _on_cell_edited(self, item: QTableWidgetItem) -> None:
        """人工改格/勾选 → 回写 ScanTable → 重跑自检（规则 > AI，改完当场复检）。"""
        from bll.parsers.scan_table import COLUMNS
        from bll.parsers.scan_selfcheck import selfcheck
        from bll.store import db

        table = self._table_data
        if table is None:
            return
        rows = table.detail_rows
        r = item.row()
        if not (0 <= r < len(rows)):
            return
        row = rows[r]
        if item.column() == _CHECK_COL:
            wanted = item.checkState() == Qt.CheckState.Checked
            if wanted and row.issues:
                # 有问题的行不许勾——先改好，自检过了才放行
                self._grid.blockSignals(True)
                item.setCheckState(Qt.CheckState.Unchecked)
                self._grid.blockSignals(False)
                self._hint.setText("这一行还有问题没解决：" + "；".join(row.issues))
                return
            row.selected = wanted
            self._sync_export_buttons()
            return

        key = COLUMNS[item.column() - 1][0]
        from bll.parsers.scan_table import ScanCell

        cell = row.cells.get(key)
        if cell is None:
            cell = ScanCell(key=key)
            row.cells[key] = cell
        cell.raw = item.text()
        try:
            conn = db.connect()
            try:
                selfcheck(table, conn=conn)
            finally:
                conn.close()
        except OSError:
            selfcheck(table)
        self._fill_grid()

    def _sync_issue_label(self) -> None:
        table = self._table_data
        if table is None:
            self._issues.setText("")
            return
        bits = list(table.issues)
        for row in table.detail_rows:
            for issue in row.issues:
                bits.append(f"第 {row.index + 1} 行：{issue}")
        self._issues.setText("；".join(bits[:8]) + ("…" if len(bits) > 8 else ""))

    def _sync_export_buttons(self) -> None:
        table = self._table_data
        can = bool(table and any(r.selected for r in table.detail_rows))
        for btn in self._export_btns:
            btn.setEnabled(can)
            if not can:
                btn.setToolTip("先逐格核对并勾选要导出的行")

    # ---- 四条导出出口（bll/formats/exporters，全部登记档案） ----

    def _export_with(self, fn) -> None:
        from bll.store import db

        if self._table_data is None:
            return
        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{exc}")
            return
        try:
            _path, said = fn(self._table_data, conn=conn)
        finally:
            conn.close()
        self._hint.setText(said)
        self.notify_stage_changed()

    def _export_xlsx(self) -> None:
        from bll.formats.exporters import export_scan_xlsx

        self._export_with(export_scan_xlsx)

    def _export_docx(self) -> None:
        from bll.formats.exporters import export_scan_docx

        self._export_with(export_scan_docx)

    def _export_pdf(self) -> None:
        from bll.formats.exporters import export_scan_pdf

        self._export_with(export_scan_pdf)

    def _export_dxf(self) -> None:
        from bll.formats.exporters import export_scan_dxf

        self._export_with(export_scan_dxf)

    def _export_underlay(self) -> None:
        from bll.formats.exporters import export_underlay_dxf
        from bll.store import db

        src = getattr(self, "_source_path", "")
        if not src:
            return
        try:
            conn = db.connect()
        except OSError:
            conn = None
        try:
            _path, said = export_underlay_dxf(src, conn=conn)
        finally:
            if conn is not None:
                conn.close()
        self._hint.setText(said)

    # ------------------------------------------------------------ 读图纠错页签

    def _build_readhints_tab(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(8)

        bar = QHBoxLayout()
        scan = QPushButton("扫一张 DXF 找未知项")
        set_btn_role(scan, "primary")
        scan.setToolTip("把图里出现、词典里还没有的图层列出来，逐条教给系统")
        scan.clicked.connect(self._pick_dxf)
        confirm = QPushButton("确认选中")
        set_btn_role(confirm, "ghost")
        confirm.clicked.connect(self._confirm_hints)
        delete = QPushButton("删除选中")
        set_btn_role(delete, "fail")
        delete.clicked.connect(self._delete_hints)
        for w in (scan, confirm, delete):
            bar.addWidget(w)
        bar.addStretch()
        v.addLayout(bar)

        self._h_table = QTableWidget(0, 6)
        self._h_table.setHorizontalHeaderLabels(
            ("编号", "类型", "模式", "含义（双击填写）", "状态", "出现次数"))
        self._h_table.verticalHeader().setVisible(False)
        self._h_table.setAlternatingRowColors(True)
        self._h_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._h_table.horizontalHeader().setStretchLastSection(True)
        self._h_table.itemChanged.connect(self._on_hint_edited)
        mark_table(self._h_table)
        from ui.widgets.table_menu import install_row_menu

        h_menu = install_row_menu(
            self._h_table, kind="read_hint", label="读图认知",
            row_getter=lambda i: (getattr(self, "_h_rows", []) or [None] * (i + 1))[i]
                                  if 0 <= i < len(getattr(self, "_h_rows", [])) else None,
            on_delete=self._menu_delete_hints,
            on_result=lambda t: self._h_hint.setText(t))
        h_menu.ask_ai.connect(self.ask_ai)
        v.addWidget(self._h_table, stretch=1)

        self._h_hint = QLabel(
            "客户图纸里的图层名、颜色号是绘图室的私有约定（如「!ZN3-玻璃幕墙-4」）。"
            "系统读得出这些名字但不知道含义——在这里逐条教它，教过并确认的下次读图就认识了。")
        self._h_hint.setProperty("class", "infoText")
        self._h_hint.setWordWrap(True)
        v.addWidget(self._h_hint)
        return page

    def _pick_dxf(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 DXF 图纸", "", "DXF 图纸 (*.dxf);;所有文件 (*)")
        if path:
            self._survey_path(path)

    def _survey_path(self, path: str) -> None:
        from bll.readhints.survey import record_survey, survey_dxf
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._h_hint.setText(f"打不开数据库：{exc}")
            return
        try:
            result = survey_dxf(conn, path)
            said = result.note
            if result.unknown:
                said += "　" + record_survey(conn, result)
        finally:
            conn.close()
        self.refresh_hints()
        self._h_hint.setText(said)

    def refresh_hints(self) -> None:
        from bll.readhints.library import HINT_TYPES, STATUS_ZH, list_hints
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._h_hint.setText(f"打不开数据库：{exc}")
            return
        try:
            rows = list_hints(conn)
        finally:
            conn.close()
        self._h_rows = rows
        self._h_table.blockSignals(True)
        try:
            self._h_table.setRowCount(len(rows))
            for i, r in enumerate(rows):
                values = (str(r["id"]), HINT_TYPES.get(r["hint_type"], r["hint_type"]),
                          r["pattern"], r["meaning"],
                          STATUS_ZH.get(r["status"], r["status"]),
                          str(r["seen_count"]))
                for c, value in enumerate(values):
                    item = QTableWidgetItem(str(value))
                    if c != 3:      # 只有「含义」列可编辑
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    self._h_table.setItem(i, c, item)
            self._h_table.resizeColumnsToContents()
        finally:
            self._h_table.blockSignals(False)

    def _on_hint_edited(self, item: QTableWidgetItem) -> None:
        if item.column() != 3:
            return
        rows = getattr(self, "_h_rows", [])
        if not (0 <= item.row() < len(rows)):
            return
        from bll.readhints.library import update_hint
        from bll.store import db

        conn = db.connect()
        try:
            _ok, said = update_hint(conn, int(rows[item.row()]["id"]),
                                    meaning=item.text())
        finally:
            conn.close()
        self.refresh_hints()
        self._h_hint.setText(said)

    def _selected_hint_ids(self) -> list[int]:
        rows = getattr(self, "_h_rows", [])
        model = self._h_table.selectionModel()
        sel = model.selectedRows() if model else []
        return [int(rows[ix.row()]["id"]) for ix in sel if 0 <= ix.row() < len(rows)]

    def _confirm_hints(self) -> None:
        from bll.readhints.library import confirm_hints
        from bll.store import db

        ids = self._selected_hint_ids()
        if not ids:
            self._h_hint.setText("先选中要确认的条目。")
            return
        conn = db.connect()
        try:
            said = confirm_hints(conn, ids)
        finally:
            conn.close()
        self.refresh_hints()
        self._h_hint.setText(said)

    def _delete_hints(self) -> None:
        from bll.readhints.library import delete_hints
        from bll.store import db

        ids = self._selected_hint_ids()
        if not ids:
            return
        conn = db.connect()
        try:
            said = delete_hints(conn, ids)
        finally:
            conn.close()
        self.refresh_hints()
        self._h_hint.setText(said)

    def _scan_row_dict(self, i: int) -> dict | None:
        table = self._table_data
        rows = table.detail_rows if table else []
        if not (0 <= i < len(rows)):
            return None
        row = rows[i]
        return {"glass_no": row.get("glass_no"), "index": row.index}

    def _menu_delete_hints(self, rows: list[dict]) -> str:
        from bll.readhints.library import delete_hints
        from bll.store import db

        ids = [int(r["id"]) for r in rows if r.get("id") is not None]
        conn = db.connect()
        try:
            said = delete_hints(conn, ids)
        finally:
            conn.close()
        self.refresh_hints()
        return said

    # ------------------------------------------------------------ 生命周期

    def refresh(self) -> None:
        self.refresh_hints()

    def apply_params(self, params: dict) -> str:
        focus = str(params.get("focus") or "").strip()
        if focus == "readhints":
            self._tabs.setCurrentIndex(1)
            self.refresh_hints()
            n = self._h_table.rowCount()
            pending = sum(1 for r in getattr(self, "_h_rows", [])
                          if r.get("status") == "pending")
            return (f"已打开格式页的「读图纠错」，共 {n} 条读图认知"
                    + (f"，其中 {pending} 条待确认" if pending else "") + "。")
        self._tabs.setCurrentIndex(0)
        return "已打开「格式」页——手写件在这里识别、核对、转换格式。"
