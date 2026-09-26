"""Excel 页：打开 xlsx/xls → 表格编辑 → 保存（自动备份原件）（v0.4 第 7 条）。

用户原话：「通篇没有看到 excel 格式的操作界面，这个应用应该可以直连 excel，
然后用 ai 做 excel 的编辑」。2026-08-30 拍板走应用内编辑页（COM 直连要现场装了
Office/WPS 才验得了，留作后续）。

口径（与 bll/excel/session.py 一体）：
- 保存前恒备份原件（`原名.时间戳.bak.xlsx`），改错了有得回；
- 老 .xls 只能看，改就提示另存 xlsx；.xlsm 直接拒收（写回丢宏）；
- 「问 AI 改这份表」只把带路径的话**填进对话输入框**，发不发由人（人在环）；
  AI 真正动手时走 excel_set_cells 工具 → 确认卡片原值回显（铁律 2）。
- 有未保存改动时换表/换文件要确认，不静默丢。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from activity._base import PageActivity
from ui.styles.loader import (
    apply_message_box_style,
    mark_table,
    set_btn_role,
    wire_button_cursors,
)
from ui.widgets.drag_feedback import PageDragFeedback


def _col_letter(index: int) -> str:
    """1 → A, 27 → AA（Excel 习惯的列标）。"""
    out = ""
    while index > 0:
        index, rem = divmod(index - 1, 26)
        out = chr(ord("A") + rem) + out
    return out


_ALIGN = {"left": Qt.AlignmentFlag.AlignLeft, "center": Qt.AlignmentFlag.AlignHCenter,
          "right": Qt.AlignmentFlag.AlignRight}


def _apply_style(item: QTableWidgetItem, st: dict) -> None:
    """把 bll/excel/session.read_sheet 提取的格式画到格子上（2026-09-07 用户反馈：要像桌面 Excel）。"""
    if st.get("bg"):
        item.setBackground(QBrush(QColor(st["bg"])))
    if st.get("fg"):
        item.setForeground(QBrush(QColor(st["fg"])))
    if st.get("bold") or st.get("italic") or st.get("size"):
        f = item.font()
        if st.get("bold"):
            f.setBold(True)
        if st.get("italic"):
            f.setItalic(True)
        if st.get("size"):
            f.setPointSize(int(st["size"]))
        item.setFont(f)
    if st.get("align") in _ALIGN:
        item.setTextAlignment(_ALIGN[st["align"]] | Qt.AlignmentFlag.AlignVCenter)


class ExcelActivity(PageDragFeedback, PageActivity):
    page_key = "excel"
    theme_key = "order"
    page_title = "Excel 编辑"

    def _build(self) -> None:
        self._path = ""
        #: 当前这份表在 files 表里的 id（从接单页跳过来时带上）。保存后据它回传云端。
        self._file_id: int | None = None
        self._editable = False
        #: 未保存的改动 {(行, 列): 新值}（行列从 1 起）
        self._dirty: dict[tuple[int, int], object] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        head.addStretch()
        open_btn = QPushButton("打开表格文件")
        set_btn_role(open_btn, "primary")
        open_btn.clicked.connect(self._pick_file)
        head.addWidget(open_btn)
        # 2026-09-07 用户反馈「excel 无法用电脑内程序打开」：此前这一页只有应用内编辑，进来就出不去
        self._external_btn = QPushButton("用电脑程序打开")
        set_btn_role(self._external_btn, "ghost")
        self._external_btn.setToolTip("用电脑上装的 Excel / WPS 打开当前这份文件；改完保存后，"
                                      "回资源页那一单的「文件」里点「同步到云端」图标即可回传")
        self._external_btn.clicked.connect(self.open_external)
        head.addWidget(self._external_btn)
        self._sheet_box = QComboBox()
        self._sheet_box.currentIndexChanged.connect(self._on_sheet_changed)
        head.addWidget(self._sheet_box)
        self._save_btn = QPushButton("保存")
        set_btn_role(self._save_btn, "ghost")
        self._save_btn.setEnabled(False)
        self._save_btn.setToolTip("保存前会自动把原件备份成 .bak 文件")
        self._save_btn.clicked.connect(self._save)
        head.addWidget(self._save_btn)
        ask_btn = QPushButton("问 AI 改这份表")
        set_btn_role(ask_btn, "muted")
        ask_btn.setToolTip("把文件路径填进对话，告诉 AI 要改什么；"
                           "它改之前会弹确认卡片给你过目")
        ask_btn.clicked.connect(self._ask_ai_edit)
        head.addWidget(ask_btn)
        # 2026-09-04 用户第 7 条：老 .xls 也要能编辑——转成 xlsx 副本再改（原件不动）
        self._convert_btn = QPushButton("转成可编辑副本")
        set_btn_role(self._convert_btn, "ghost")
        self._convert_btn.setToolTip("老 .xls 只能看。点这里转成 .xlsx 副本（数字、文字、合并格、"
                                     "列宽保留；字体边框不保留），副本放在导出目录，原件不动")
        self._convert_btn.clicked.connect(self._convert_to_xlsx)
        self._convert_btn.hide()
        head.addWidget(self._convert_btn)
        layout.addLayout(head)

        self._table = QTableWidget(0, 0)
        self._table.setAlternatingRowColors(True)
        self._table.itemChanged.connect(self._on_cell_edited)
        mark_table(self._table)
        from ui.widgets.table_menu import install_row_menu

        menu = install_row_menu(
            self._table, kind="excel_row", label="表格行",
            row_getter=lambda i: {"index": i, "path": self._path} if self._path else None,
            on_result=lambda t: self._hint.setText(t))
        menu.ask_ai.connect(self.ask_ai)
        layout.addWidget(self._table, stretch=1)

        self._hint = QLabel(
            "打开一份 .xlsx 就能直接改格子；改完点「保存」，原件会先备份。"
            "也可以点「问 AI 改这份表」让 AI 来动手——它改之前会弹卡片给你确认。")
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)
        layout.addWidget(self._hint)
        wire_button_cursors(self)
        self.setAcceptDrops(True)

    # ------------------------------------------------------------ 拖放与打开

    # 拖放事件一族（含高亮）在 PageDragFeedback 里
    def on_files_dropped(self, paths: list[str]) -> None:
        self._import_then_open(paths[0])

    def _pick_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "打开表格文件", "",
            "Excel 表格 (*.xlsx *.xls);;所有文件 (*)")
        if path:
            self._import_then_open(path)

    def _import_then_open(self, path: str) -> str:
        """本机选的 / 拖进来的表：**先登记进库并上云，再按 file_id 打开**（2026-09-15）。

        原先直接 `open_path(path)`——没有 file_id，改完保存只落本机、不登记、不回传，
        是「所有链接本地盘的接口」里最容易把人改动弄丢的一处（换台机器就没了）。
        现在这一页打开的每一份表都是库里的一行：保存后走 `_resync_to_cloud` 回传。
        只登记档案（`parse=False`）：这里是改表，不是导单据，解析入库由接单页那条路管。
        """
        from bll.files_open import local_path_for
        from bll.sources.importer import import_file
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库，这份表没法登记，也就没法在这里改：{exc}"
            self._hint.setText(said)
            return said
        try:
            result = import_file(conn, path, parse=False)
        finally:
            conn.close()
        if not result.ok or result.file_id is None:
            self._hint.setText(result.message)
            return result.message
        local, note = local_path_for(int(result.file_id))
        if not local:
            self._hint.setText(note)
            return note
        self.open_path(local, int(result.file_id))
        cloud = str(getattr(result, "cloud_note", "") or "")
        said = f"{result.message}{'　' + cloud if cloud else ''}　{self._hint.text()}".strip()
        self._hint.setText(said)
        return said

    def open_path(self, path: str, file_id: int | None = None, *,
                  sheet: str = "", focus: tuple | None = None) -> None:
        """打开一份表。`file_id` 是它在 files 表里的 id（接单页跳过来时带上）。

        `sheet` / `focus` 是 2026-09-14 为「核对页双击一条发现要停在那一行」加的。
        `sheet` 在这份文件里不存在时**如实说并打开第一张**，不静默换表。

        带了 id，保存之后才回传得了云端——2026-09-12 之前这里是最大的一处断链：
        人在这一页改完保存，改动只落在本机那份上，别的机器和 AI 看到的还是旧内容。
        """
        if not self._confirm_discard():
            return
        self._file_id = int(file_id) if file_id is not None else None
        from bll.excel.session import inspect_book

        info, said = inspect_book(path)
        if info is None:
            # 网页伪装的假 xls（ERP 导出的 HTML 表格改名 .xls）:inspect 打不开,但能转成真 xlsx
            from bll.parsers.registry import detect_format

            if detect_format(path) == "xls_html":
                self._path = path
                self._editable = False
                self._table.clearContents()
                self._table.setRowCount(0)
                self._sheet_box.blockSignals(True)
                self._sheet_box.clear()
                self._sheet_box.blockSignals(False)
                self._convert_btn.setVisible(True)
                self._hint.setText(
                    "这份文件名字叫 .xls，内容其实是网页表格（很多 ERP 的「导出 Excel」是这样）。"
                    "点「转成可编辑副本」，我把它转成真正的 .xlsx 再打开。")
                return
            self._hint.setText(said)
            return
        self._path = info["path"]
        self._editable = bool(info["editable"])
        self._dirty = {}
        self._sheet_box.blockSignals(True)
        self._sheet_box.clear()
        for name in info["sheets"]:
            self._sheet_box.addItem(name)
        self._sheet_box.blockSignals(False)
        want = str(sheet or "").strip()
        missing = bool(want) and want not in info["sheets"]
        picked = want if (want and not missing) else info["sheets"][0]
        if picked != info["sheets"][0]:
            self._sheet_box.blockSignals(True)
            self._sheet_box.setCurrentText(picked)
            self._sheet_box.blockSignals(False)
        self._load_sheet(picked, focus=focus)
        if missing:
            self._hint.setText(
                f"这份文件里没有叫「{want}」的分表，打开的是「{picked}」。")
        is_xls = Path(self._path).suffix.lower() == ".xls"
        self._convert_btn.setVisible(not self._editable and is_xls)
        if not self._editable:
            self._hint.setText(info["why_readonly"] + (
                " 或者点「转成可编辑副本」，在副本上改。" if is_xls else ""))

    def open_external(self) -> str:
        """用电脑上的 Excel / WPS 打开当前文件。返回中文结果（也写进底栏）。"""
        from bll.files_open import open_file

        if not self._path:
            said = "还没打开任何表格文件。"
            self._hint.setText(said)
            return said
        _ok, said = open_file(self._path)
        self._hint.setText(said)
        return said

    def _convert_to_xlsx(self) -> str:
        """把当前只读的 .xls 转成 .xlsx 副本并打开它。返回中文结果。"""
        from bll.excel.session import convert_xls_to_xlsx

        if not self._path:
            said = "先打开一份 .xls。"
            self._hint.setText(said)
            return said
        out, said = convert_xls_to_xlsx(self._path)
        if out is None:
            self._hint.setText(said)
            return said
        self.open_path(str(out))
        self._hint.setText(said + " 现在改的是副本。")
        return said

    def _on_sheet_changed(self) -> None:
        if not self._path or self._sheet_box.currentIndex() < 0:
            return
        if not self._confirm_discard():
            return
        self._load_sheet(self._sheet_box.currentText())

    def _load_sheet(self, sheet: str, *, focus: tuple | None = None) -> None:
        """摆一张分表。`focus=(行, 列)`（都是 1 起）时选中并滚到那一格。

        2026-09-14 加 `focus`：核对页双击一条发现要能停在出问题的那一行
        （用户「可以在文档中找到对应的没过核对的地方」）。
        超出内置表格显示上限的行**不假装跳到了**，如实说并劝点「用电脑程序打开」。
        """
        from bll.excel.session import read_sheet

        data, said = read_sheet(self._path, sheet)
        if data is None:
            self._hint.setText(said)
            return
        rows = data["rows"]
        styles = data.get("styles") or {}
        merges = data.get("merges") or []
        col_widths = data.get("col_widths") or {}
        row_heights = data.get("row_heights") or {}
        n_rows = max(len(rows), 1)
        n_cols = max((len(r) for r in rows), default=1)
        self._table.blockSignals(True)
        try:
            self._table.clearSpans()
            self._table.setRowCount(n_rows)
            self._table.setColumnCount(n_cols)
            self._table.setHorizontalHeaderLabels(
                [_col_letter(c + 1) for c in range(n_cols)])
            # 有格式就照 Excel 的样子画，不再叠隔行底色（否则底色与 Excel 对不上）
            self._table.setAlternatingRowColors(not styles)
            for r, row in enumerate(rows):
                for c in range(n_cols):
                    value = row[c] if c < len(row) else ""
                    item = QTableWidgetItem("" if value is None else str(value))
                    if not self._editable:
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    st = styles.get((r, c))
                    if st:
                        _apply_style(item, st)
                    self._table.setItem(r, c, item)
            for r0, c0, rs, cs in merges:
                if (rs > 1 or cs > 1) and r0 < n_rows and c0 < n_cols:
                    self._table.setSpan(r0, c0, min(rs, n_rows - r0), min(cs, n_cols - c0))
            self._table.resizeColumnsToContents()
            # Excel 的列宽单位是「字符数」，约 7 像素一个；行高是磅，96/72 换成像素
            for c, w in col_widths.items():
                if 0 <= c < n_cols:
                    self._table.setColumnWidth(c, max(24, int(w * 7 + 5)))
            for r, h in row_heights.items():
                if 0 <= r < n_rows:
                    self._table.setRowHeight(r, max(16, int(h * 96 / 72)))
        finally:
            self._table.blockSignals(False)
        self._dirty = {}
        self._sync_save_btn()
        name = Path(self._path).name
        note = data.get("truncated") or ""
        said = f"已打开 {name} 的「{sheet}」。{note}".strip()
        if focus:
            said = f"{said}　{self._focus_cell(focus, n_rows, n_cols)}".strip()
        self._hint.setText(said)

    def _focus_cell(self, focus: tuple, n_rows: int, n_cols: int) -> str:
        """选中并滚到 (行, 列)（1 起）。返回一句中文说明；跳不过去就说为什么。"""
        row_no = int(focus[0] or 0)
        col_no = int(focus[1] or 1) if len(focus) > 1 and focus[1] else 1
        if row_no <= 0:
            return ""
        if row_no > n_rows:
            # 内置表格有显示上限（bll/excel/session.read_sheet 的 max_rows），
            # 超了就真的没这一行可选——**不许静默把光标放在别处**（铁律 3）
            # 按钮名直接取那颗按钮上的字（2026-09-25 P9 审计：这里原写「用电脑上的 Excel 打开」，
            # 而按钮叫「用电脑程序打开」，人照着找找不到）。两处各写一份迟早又对不上。
            return (f"这一处在第 {row_no} 行，而这里只显示了前 {n_rows} 行，跳不过去；"
                    f"请点「{self._external_btn.text()}」。")
        col_no = max(1, min(col_no, n_cols))
        self._table.setCurrentCell(row_no - 1, col_no - 1)
        self._table.selectRow(row_no - 1)
        item = self._table.item(row_no - 1, col_no - 1)
        if item is not None:
            self._table.scrollToItem(item, QAbstractItemView.ScrollHint.PositionAtCenter)
        return f"已停在第 {row_no} 行。"

    # ------------------------------------------------------------ 编辑与保存

    def _on_cell_edited(self, item: QTableWidgetItem) -> None:
        if not self._editable:
            return
        self._dirty[(item.row() + 1, item.column() + 1)] = item.text()
        self._sync_save_btn()

    def _sync_save_btn(self) -> None:
        n = len(self._dirty)
        self._save_btn.setEnabled(self._editable and n > 0)
        self._save_btn.setText(f"保存（{n} 处改动）" if n else "保存")

    def _save(self) -> None:
        from bll.excel.session import MAX_CELLS_PER_WRITE, set_cells

        if not self._dirty:
            return
        sheet = self._sheet_box.currentText()
        items = sorted(self._dirty.items())
        # 分批写（session 有单批上限）；每批都备份，最坏也只是多几个备份文件
        total_ok = 0
        for i in range(0, len(items), MAX_CELLS_PER_WRITE):
            batch = [{"cell": f"{_col_letter(col)}{row}", "value": value}
                     for (row, col), value in items[i:i + MAX_CELLS_PER_WRITE]]
            ok, said = set_cells(self._path, sheet, batch)
            if not ok:
                self._hint.setText(said)
                return
            total_ok += len(batch)
        self._dirty = {}
        self._sync_save_btn()
        said = (f"已保存 {total_ok} 处改动。原件改动前的备份在同目录的 .bak 文件里。"
                + self._resync_to_cloud())
        self._hint.setText(said)

    def _resync_to_cloud(self) -> str:
        """保存之后把新内容回传云端。返回补在提示后面的一句话（没有 id 就返回空串）。

        **回传的是「刚才编辑的那条路径」**，不是库里的 `archive_path`——取件改成云端为真
        之后，这一页打开的多半是 `cache/blobs/<键>` 里那份缓存，两者不是同一个文件。
        回传失败只是多一句话，绝不把「已保存」说成失败：文件确实已经存到磁盘上了（铁律 3）。
        """
        if self._file_id is None:
            return ""
        from bll.store import blobs, db

        try:
            conn = db.connect()
        except OSError as exc:
            return f"　没能回传云端：{exc}"
        try:
            changed, note = blobs.resync_if_changed(conn, self._file_id, local_path=self._path)
        except Exception as exc:  # noqa: BLE001 - 回传是旁路，不拦保存
            import sys

            print(f"[excel] 回传失败 {self._file_id}: {exc!r}", file=sys.stderr, flush=True)
            return "　没能回传云端（详见日志），可以到「文件」页签点「同步到云端」图标重试。"
        finally:
            conn.close()
        return f"　{note}" if changed else f"　没有回传云端：{note}"

    def _confirm_discard(self) -> bool:
        """有未保存改动时问一声，不静默丢。"""
        if not self._dirty:
            return True
        box = QMessageBox(self)
        box.setWindowTitle("有未保存的改动")
        box.setText(f"当前表里还有 {len(self._dirty)} 处改动没保存，"
                    "换走的话这些改动就丢了。")
        box.setStandardButtons(QMessageBox.StandardButton.Cancel
                               | QMessageBox.StandardButton.Discard)
        box.button(QMessageBox.StandardButton.Discard).setText("不保存，继续")
        box.button(QMessageBox.StandardButton.Cancel).setText("先回去")
        apply_message_box_style(box)
        return box.exec() == QMessageBox.StandardButton.Discard

    def _ask_ai_edit(self) -> None:
        if not self._path:
            self._hint.setText("先打开一份表格，再让 AI 改。")
            return
        self.ask_ai.emit(f"帮我改这份表:{self._path}\n要改的是:")

    # ------------------------------------------------------------ 生命周期

    def apply_params(self, params: dict) -> str:
        """`path` / `file_id` 之外还认 `sheet` / `row` / `col` / `cell`（2026-09-14）。

        `cell` 走 `bll/excel/session.parse_cell`（"D5" → (5, 4)），别再各写一套地址解析。
        核对页双击一条发现就是从这里进来的。
        """
        path = str(params.get("path") or "").strip()
        if path:
            fid = params.get("file_id")
            focus = None
            cell = str(params.get("cell") or "").strip()
            if cell:
                from bll.excel.session import parse_cell

                focus = parse_cell(cell)
            elif params.get("row"):
                focus = (int(params["row"]), int(params.get("col") or 1))
            self.open_path(path, int(fid) if fid is not None else None,
                           sheet=str(params.get("sheet") or ""), focus=focus)
            return self._hint.text() or f"已尝试打开 {path}。"
        if self._path:
            return f"已打开 Excel 编辑页，当前文件:{Path(self._path).name}。"
        return "已打开 Excel 编辑页。拖一份 .xlsx 进来，或点「打开表格文件」。"

    def refresh(self) -> None:
        """无自动刷新——正在编辑的表被外部改了不该悄悄重载，会冲掉未保存改动。"""
