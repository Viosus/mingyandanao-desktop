"""Excel 页：打开 xlsx/xls → 表格编辑 → 保存（自动备份原件）（v0.4 第 7 条）。

用户原话：「通篇没有看到 excel 格式的操作界面，这个应用应该可以直连 excel，
然后用 ai 做 excel 的编辑」。2026-08-30 拍板走应用内编辑页（COM 直连要现场装了
Office/WPS 才验得了，留作后续）。

口径（与 bll/excel/session.py 一体）：
- 保存前恒备份原件（`原名.时间戳.bak.xlsx`），改错了有得回；
- 老 .xls 只能看；「转成 xlsx」出一份新的、**登记成库里新的一份**（原件不动）再打开；.xlsm 直接拒收（写回丢宏）；
- 「问 AI 改这份表」只把带文件编号的话**填进对话输入框**，发不发由人（人在环）；
  AI 真正动手时走 excel_set_cells 工具 → 确认卡片原值回显（铁律 2）。
- 有未保存改动时换表/换文件要确认，不静默丢。

2026-09-28 铁律 12（界面上不写提示）：四颗键的悬停说明、开页那段「打开一份 .xlsx 就能直接改格子…」、
结果句后面那些指去某颗键、「可以到…重试」的下一步一并删了。「有未保存的改动」那一问顺手从 QMessageBox 换成
`ConfirmDialog`（QMessageBox 在 PySide2 + offscreen 上必段错误，Win7 弹窗关验不到它；
`ui/widgets/confirm_dialog.py` 文件头记着这是最后一处），正文只剩问题本身。

2026-10-12 人性化改动第 5 条（用户：「Excel 在应用里改不了也看不到图」），病根都在代码里：
(a) **第二次保存必失败**：回传成功后缓存文件被 `os.replace` 到新键，`_path` 没跟着改 → 下一次「找不到文件」。
    现在 `resync_if_changed(..., on_moved=self._set_path)`，搬完路径跟上。
(b) **切表取消之后改动写进新表**：下拉已经指到新表、`_save` 按下拉取表名。现在记 `self._sheet`（`_load_sheet` 里设），
    取消时把下拉放回去，`_save` 只写 `self._sheet`。
(c) **数字按字串写**：`session.num_or_text`——"1300" 写回去是数 1300、"007" 仍是文字、"=" 开头是公式、空串是空格。
(d) **.xls 的「转成可编辑副本」出的副本没有 file_id、不回传、丢样式**：改名「转成 xlsx」，转出来登记成库里新的一份
    （原件那一行的 order_id / 客户跟过去），按 file_id 打开；样式由 `convert_xls_to_xlsx` 带过去。连不上库就不登记、原因接在后面。
图片：`read_sheet` 给的浮动图（锚点那一格）与 WPS 嵌入格的图（`=DISPIMG()`）在格里等比画缩略（`_ImageDelegate`），
嵌入格的格子文字清空、不可编辑；双击那一格开 `DocPreviewDialog` 看原图。**保存会丢东西要先问**（`inspect_book` 的
`lossy`：WPS / 365 嵌入格的图、图形、WMF / EMF、表单控件，openpyxl 3.1.5 存不回去）——`ConfirmDialog`
「这份表里的…存不进去，照样保存？」（2026-10-15 起不接「丢了找不回来」），`_exec_dialogs=False` 当取消。
2026-10-15 用户：界面上不留提醒（铁律 12 延伸）——保存成了那句不再接「备份在同目录的 .bak 文件里」，
两扇确认框只留问题。
小件：公式格悬停给 Excel 存过的缓存值；Ctrl+V 从当前格粘贴（按制表符 / 换行拆、越界截断）；
资源页拖来的 Excel 卡片（`on_library_files_dropped`）按编号后台取回再打开。
2026-10-26 网页版第 2 期：这一页的字（键名、结果句、两扇确认框）、列标与格子地址、列宽行高换算、粘贴怎么拆、
跳到某一行的判据、「转成 xlsx」登记那一步挪进 `bll/excel/page_text.py` 与 `bll/excel/library.py`，网页版
（`web/server/excel_work.py`）说同一句话；这里转调，字一个没改。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QBrush, QColor, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QLabel,
    QPushButton,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from activity._base import PageActivity
from bll import errtext
from bll.excel import page_text as pt
from ui.styles.loader import (
    mark_table,
    set_btn_role,
    wire_button_cursors,
)
from ui.widgets.drag_feedback import PageDragFeedback
from ui.widgets.tips import item_data_tip
from ui.widgets.wrap_row import WrapRow

#: 格子数据里放缩略图的角色号（`tips.TIP_KIND_ROLE` 在 0x0100 + 0x0E12，这里离它远一点）
_IMG_ROLE = Qt.ItemDataRole.UserRole + 41
#: 有图的行至少撑这么高（像素），不然缩略只剩一道线（2026-10-26 起数在 `bll/excel/page_text`，网页版同一个）
_IMG_ROW_MIN_PX = pt.IMAGE_ROW_MIN_PX

#: 1 → A, 27 → AA（2026-10-26 挪进 `bll/excel/page_text.col_letter`：网页版说同样的列标、同样的格子地址）
_col_letter = pt.col_letter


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


class _ImageDelegate(QStyledItemDelegate):
    """格子里带缩略图（`_IMG_ROLE`）的，在格里等比居中画出来；没有图的格子照常。"""

    def paint(self, painter, option, index) -> None:  # noqa: N802
        super().paint(painter, option, index)
        pix = index.data(_IMG_ROLE)
        if not isinstance(pix, QPixmap) or pix.isNull():
            return
        rect = option.rect.adjusted(2, 2, -2, -2)
        if rect.width() <= 0 or rect.height() <= 0:
            return
        scaled = pix.scaled(rect.size(), Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)
        x = rect.x() + (rect.width() - scaled.width()) // 2
        y = rect.y() + (rect.height() - scaled.height()) // 2
        painter.drawPixmap(x, y, scaled)


class ExcelActivity(PageDragFeedback, PageActivity):
    page_key = "excel"
    page_title = pt.PAGE_TITLE

    #: 测试时置 False：「有未保存的改动」「保存会丢东西」那两问只建不 exec、按「取消」算（不丢改动、不写文件）——
    #: 离屏跑模态会卡住，而没人按下确认就不该把改动丢掉（同知识库页的删除确认）；图片预览窗同样只建不 exec
    _exec_dialogs = True

    def _build(self) -> None:
        #: 最近一次确认框（离屏用例看它问了什么）
        self._last_confirm = None
        #: 最近一次开的图片预览窗（离屏用例看它开了什么）
        self._last_preview = None
        self._path = ""
        #: 当前这份表在 files 表里的 id（从接单页跳过来时带上）。保存后据它回传云端。
        self._file_id: int | None = None
        self._editable = False
        #: 此刻摆着的那张分表（`_save` 只写它，切表取消时下拉放回它）
        self._sheet = ""
        #: 保存会丢掉的东西（`inspect_book` 的 lossy），空 = 没发现
        self._lossy: list = []
        #: 哪几格有图：{(行0, 列0): ref}，双击按 ref 取原图
        self._image_refs: dict = {}
        #: 未保存的改动 {(行, 列): 新值}（行列从 1 起）
        self._dirty: dict[tuple[int, int], object] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)

        # 顶上这一行放不下就折行、键靠右（2026-12-02：排成一行要 902，超过工作区下限 600）
        head = WrapRow(spacing=10)
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        head.addStretch()
        open_btn = QPushButton(pt.OPEN_NAME)
        set_btn_role(open_btn, "primary")
        open_btn.clicked.connect(self._pick_file)
        head.addWidget(open_btn)
        # 2026-09-07 用户反馈「excel 无法用电脑内程序打开」：此前这一页只有应用内编辑，进来就出不去
        self._external_btn = QPushButton(pt.EXTERNAL_NAME)
        set_btn_role(self._external_btn, "ghost")
        self._external_btn.clicked.connect(self.open_external)
        head.addWidget(self._external_btn)
        self._sheet_box = QComboBox()
        self._sheet_box.currentIndexChanged.connect(self._on_sheet_changed)
        head.addWidget(self._sheet_box)
        self._save_btn = QPushButton(pt.SAVE_NAME)
        set_btn_role(self._save_btn, "ghost")
        self._save_btn.setEnabled(False)
        self._save_btn.clicked.connect(self._save)
        head.addWidget(self._save_btn)
        ask_btn = QPushButton(pt.ASK_AI_NAME)
        set_btn_role(ask_btn, "muted")
        ask_btn.clicked.connect(self._ask_ai_edit)
        head.addWidget(ask_btn)
        # 2026-09-04 用户第 7 条：老 .xls 也要能编辑——转成 xlsx（登记成库里新的一份）再改，原件不动
        self._convert_btn = QPushButton(pt.CONVERT_NAME)
        set_btn_role(self._convert_btn, "ghost")
        self._convert_btn.clicked.connect(self._convert_to_xlsx)
        self._convert_btn.hide()
        head.addWidget(self._convert_btn)
        layout.addLayout(head)

        self._table = QTableWidget(0, 0)
        self._table.setAlternatingRowColors(True)
        self._table.setItemDelegate(_ImageDelegate(self._table))
        self._table.itemChanged.connect(self._on_cell_edited)
        self._table.cellDoubleClicked.connect(self._on_cell_double_clicked)
        self._table.installEventFilter(self)
        mark_table(self._table)
        from ui.widgets.table_menu import install_row_menu

        menu = install_row_menu(
            self._table, kind="excel_row", label="表格行",
            row_getter=lambda i: {"index": i, "path": self._path} if self._path else None,
            on_result=lambda t: self._hint.setText(t))
        menu.ask_ai.connect(self.ask_ai)
        layout.addWidget(self._table, stretch=1)

        # 开页空着，只写动作的结果（2026-09-28 铁律 12）
        self._hint = QLabel("")
        self._hint.setObjectName("excelHint")
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)
        layout.addWidget(self._hint)
        wire_button_cursors(self)
        self.setAcceptDrops(True)

    # ------------------------------------------------------------ 拖放与打开

    # 拖放事件一族（含高亮）在 PageDragFeedback 里
    def on_files_dropped(self, paths: list[str]) -> None:
        self._import_then_open(paths[0])

    def paste_files(self, rows: list[dict], paths: list[str]) -> str:
        """Ctrl+V 收文件（2026-10-13，口径在 `ui/widgets/paste_files`）：同拖进这一页——打开它。
        剪贴板上没有文件时这个快捷键关着，表格自己的「从当前格往下粘贴文字」照旧。"""
        if rows:
            return self.on_library_files_dropped(rows)
        return self._import_then_open(paths[0]) if paths else ""

    def on_library_files_dropped(self, rows: list[dict]) -> str:
        """资源页文件列表拖来的「库里的文件」（{id, name}，2026-10-12）：按编号在后台取回再打开。

        几份一起拖来只开第一份（这一页一次只编辑一份表），其余说一句。没带编号的不收（回不了库，不猜）。
        """
        from activity.file_fetch import fetch_then

        picked = [r for r in (rows or ()) if isinstance(r, dict) and r.get("id") is not None]
        if not picked:
            said = pt.NO_LIBRARY_ID
            self._hint.setText(said)
            return said
        row = picked[0]
        fid = int(row["id"])
        name = str(row.get("name") or "")
        rest = pt.only_first(len(picked) - 1)

        def ready(path: str, note: str, _extra) -> str:
            self.open_path(path, fid)
            opened = self._hint.text()
            return f"{note} {opened}".strip() + rest

        return fetch_then(self, {"id": fid}, ready, say=self._hint.setText, name=name)

    def _pick_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, pt.OPEN_NAME, "", pt.PICK_FILTER)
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
            said = pt.import_db_failed(errtext.said(exc))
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
        said = pt.imported(result.message, cloud, self._hint.text())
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
                self._sheet = ""
                self._lossy = []
                self._image_refs = {}
                self._table.clearContents()
                self._table.setRowCount(0)
                self._sheet_box.blockSignals(True)
                self._sheet_box.clear()
                self._sheet_box.blockSignals(False)
                self._convert_btn.setVisible(True)
                # 只说是什么；怎么办由露出来的那颗「转成 xlsx」自己说（2026-09-28 铁律 12）
                self._hint.setText(pt.HTML_XLS)
                return
            self._hint.setText(said)
            return
        self._path = info["path"]
        self._editable = bool(info["editable"])
        self._lossy = list(info.get("lossy") or [])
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
            self._hint.setText(pt.missing_sheet(want, picked))
        is_xls = Path(self._path).suffix.lower() == ".xls"
        self._convert_btn.setVisible(not self._editable and is_xls)
        if not self._editable:
            self._hint.setText(info["why_readonly"])

    def open_external(self) -> str:
        """用电脑上的 Excel / WPS 打开当前文件。返回中文结果（也写进底栏）。"""
        from bll.files_open import open_file

        if not self._path:
            said = pt.NOTHING_OPEN
            self._hint.setText(said)
            return said
        _ok, said = open_file(self._path)
        self._hint.setText(said)
        return said

    def _convert_to_xlsx(self) -> str:
        """把当前只读的 .xls 转成 .xlsx、**登记成库里新的一份**（原件没有动）并打开它。返回中文结果。

        2026-10-12 之前出的副本落在 exports/ 而且不带 file_id——从此不回传云端、换台机器就没了。
        现在 `import_file(conn, out, parse=False, order_id=原件那一行的, customer=原件那一行的)`，
        再按 file_id 打开；连不上库就不登记（照样打开本机那份）、原因接在后面。
        """
        from bll.excel.session import convert_xls_to_xlsx

        if not self._path:
            said = pt.NO_XLS_OPEN
            self._hint.setText(said)
            return said
        refused = self._kb_refusal()
        if refused:
            # 知识库原件（2026-11-08）：不转出一份能改的副本（登记成业务那一边的一份，看不到知识库的人也看得见）
            self._hint.setText(refused)
            return refused
        old_name = Path(self._path).name
        out, conv_said = convert_xls_to_xlsx(self._path)
        if out is None:
            self._hint.setText(conv_said)
            return conv_said
        fid, local, note = self._register_copy(out)
        self.open_path(local or str(out), fid)
        said = pt.converted(old_name, out.name, conv_said, note)
        self._hint.setText(said)
        return said

    def _register_copy(self, out: Path) -> tuple:
        """把转出来的 xlsx 登记进库（原件那一行的 order_id / 客户跟过去）。返回 (file_id, 本机路径, 一句话)。
        连不上库 / 登记没成时 file_id 为 None、路径为空、那句话说原因。
        登记那一步 2026-10-26 挪进 `bll/excel/library.register_copy`（网页版「转成 xlsx」同一份）。"""
        from bll.excel.library import register_copy
        from bll.files_open import local_path_for
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            return None, "", pt.not_registered(errtext.said(exc))
        try:
            fid, note = register_copy(conn, out, self._file_id)
        finally:
            conn.close()
        if fid is None:
            return None, "", note
        local, _lnote = local_path_for(int(fid))
        return int(fid), local or "", note

    def _on_sheet_changed(self) -> None:
        if not self._path or self._sheet_box.currentIndex() < 0:
            return
        want = self._sheet_box.currentText()
        if want == self._sheet:
            return
        if not self._confirm_discard():
            # 取消了就把下拉放回正摆着的那张表——不然 `_save` 会把改动写进新选中的那张（2026-10-12 (b)）
            self._sheet_box.blockSignals(True)
            self._sheet_box.setCurrentText(self._sheet)
            self._sheet_box.blockSignals(False)
            return
        self._load_sheet(want)

    def _load_sheet(self, sheet: str, *, focus: tuple | None = None) -> None:
        """摆一张分表。`focus=(行, 列)`（都是 1 起）时选中并滚到那一格。

        2026-09-14 加 `focus`：核对页双击一条发现要能停在出问题的那一行
        （用户「可以在文档中找到对应的没过核对的地方」）。
        超出内置表格显示上限的行**不假装跳到了**，如实说跳不过去（2026-09-28 起不再劝点哪颗键）。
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
        formulas = data.get("formulas") or {}
        cell_images = data.get("cell_images") or {}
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
                    # 嵌入格的图：格子里写的 =DISPIMG() 不是给人看的，清空、不可编辑（2026-10-12）
                    is_image = (r, c) in cell_images
                    item = QTableWidgetItem(pt.shown_value(value, is_image))
                    if not self._editable or is_image:
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    st = styles.get((r, c))
                    if st:
                        _apply_style(item, st)
                    cached = formulas.get((r, c))
                    if cached is not None and not is_image:
                        item_data_tip(item, pt.formula_said(cached))
                    self._table.setItem(r, c, item)
            for r0, c0, rs, cs in merges:
                if (rs > 1 or cs > 1) and r0 < n_rows and c0 < n_cols:
                    self._table.setSpan(r0, c0, min(rs, n_rows - r0), min(cs, n_cols - c0))
            self._table.resizeColumnsToContents()
            # Excel 的列宽单位是「字符数」，约 7 像素一个；行高是磅，96/72 换成像素（换算在 page_text，网页版同一份）
            for c, w in col_widths.items():
                if 0 <= c < n_cols:
                    self._table.setColumnWidth(c, pt.column_px(w))
            for r, h in row_heights.items():
                if 0 <= r < n_rows:
                    self._table.setRowHeight(r, pt.row_px(h))
            self._fill_images(data, n_rows, n_cols)
        finally:
            self._table.blockSignals(False)
        self._sheet = sheet
        self._dirty = {}
        self._sync_save_btn()
        name = Path(self._path).name
        note = data.get("truncated") or ""
        said = pt.opened(name, sheet, note, int(data.get("image_count") or 0))
        if focus:
            said = f"{said}　{self._focus_cell(focus, n_rows, n_cols)}".strip()
        self._hint.setText(said)

    def _fill_images(self, data: dict, n_rows: int, n_cols: int) -> None:
        """把缩略图放进格子的数据里（委托画）、记下每一格对应的原图引用。"""
        self._image_refs = {}
        thumbs = data.get("image_thumbs") or {}
        for (r, c), ref in (data.get("cell_images") or {}).items():
            thumb = thumbs.get(ref)
            if thumb:
                self._put_image(r, c, ref, thumb, n_rows, n_cols)
        for img in data.get("images") or []:
            self._put_image(int(img["row"]), int(img["col"]), str(img["ref"]), img.get("thumb") or b"",
                            n_rows, n_cols)

    def _put_image(self, r: int, c: int, ref: str, thumb: bytes, n_rows: int, n_cols: int) -> None:
        if not (0 <= r < n_rows and 0 <= c < n_cols) or not thumb:
            return
        pix = QPixmap()
        if not pix.loadFromData(thumb):
            return
        item = self._table.item(r, c)
        if item is None:
            item = QTableWidgetItem("")
            self._table.setItem(r, c, item)
        item.setData(_IMG_ROLE, pix)
        self._image_refs[(r, c)] = ref
        if self._table.rowHeight(r) < _IMG_ROW_MIN_PX:
            self._table.setRowHeight(r, _IMG_ROW_MIN_PX)

    def _on_cell_double_clicked(self, row: int, col: int) -> None:
        """双击有图的那一格：开预览窗看原图（`DocPreviewDialog`，能转能缩）。没有图的格子不管（照常编辑）。"""
        ref = self._image_refs.get((row, col))
        if not ref:
            return
        from bll.excel.session import sheet_image

        data, said = sheet_image(self._path, self._sheet, ref)
        pix = QPixmap()
        if not data or not pix.loadFromData(data):
            self._hint.setText(said or pt.IMAGE_UNREADABLE)
            return
        from activity.file_fetch import dispose
        from ui.widgets.doc_viewer import DocPreviewDialog

        cell = pt.cell_ref(row + 1, col + 1)
        dlg = DocPreviewDialog(self.dialog_parent(), title=pt.preview_title(Path(self._path).name, self._sheet, cell),
                               tools=("rotate", "zoom", "pen", "close"))
        dlg.show_pixmap(pix)
        if not self._exec_dialogs:
            if self._last_preview is not None:
                dispose(self._last_preview)
            self._last_preview = dlg
            return
        try:
            dlg.exec()
        finally:
            dispose(dlg)

    def _focus_cell(self, focus: tuple, n_rows: int, n_cols: int) -> str:
        """选中并滚到 (行, 列)（1 起）。返回一句中文说明；跳不过去就说为什么。

        内置表格有显示上限（bll/excel/session.read_sheet 的 max_rows），超了就真的没这一行可选——
        **不许静默把光标放在别处**（铁律 3）。判据与那两句话在 `bll/excel/page_text.focus_target`（网页版同一份）。
        """
        r0, c0, said = pt.focus_target(focus, n_rows, n_cols)
        if r0 is None:
            return said
        self._table.setCurrentCell(r0, c0)
        self._table.selectRow(r0)
        item = self._table.item(r0, c0)
        if item is not None:
            self._table.scrollToItem(item, QAbstractItemView.ScrollHint.PositionAtCenter)
        return said

    # ------------------------------------------------------------ 编辑与保存

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        """表格上的 Ctrl+V：从当前格往右往下粘贴（2026-10-12）。别的键照旧。"""
        if obj is getattr(self, "_table", None) and event.type() == QEvent.Type.KeyPress \
                and event.matches(QKeySequence.StandardKey.Paste):
            self._paste_clipboard()
            return True
        return super().eventFilter(obj, event)

    def _paste_clipboard(self) -> str:
        from PySide6.QtWidgets import QApplication

        text = QApplication.clipboard().text()
        return self._paste_text(text)

    def _paste_text(self, text: str) -> str:
        """把一段制表符 / 换行分隔的文字从当前格开始写进表格（越界的截掉）。返回「已粘贴 R 行 C 列。」。"""
        if not self._path:
            said = pt.NOT_OPEN
            self._hint.setText(said)
            return said
        if not self._editable:
            said = pt.PASTE_READONLY
            self._hint.setText(said)
            return said
        lines = pt.paste_rows(text)
        if not lines:
            said = pt.PASTE_EMPTY
            self._hint.setText(said)
            return said
        r0 = max(0, self._table.currentRow())
        c0 = max(0, self._table.currentColumn())
        n_rows, n_cols = self._table.rowCount(), self._table.columnCount()
        rows_done, cols_done = 0, 0
        for i, line in enumerate(lines):
            r = r0 + i
            if r >= n_rows:
                break
            wrote = 0
            for j, value in enumerate(line):
                c = c0 + j
                if c >= n_cols:
                    break
                item = self._table.item(r, c)
                if item is None:
                    item = QTableWidgetItem("")
                    self._table.setItem(r, c, item)
                if not (item.flags() & Qt.ItemFlag.ItemIsEditable):
                    continue
                if item.text() != value:
                    item.setText(value)                  # itemChanged → _on_cell_edited 记脏
                else:
                    self._dirty[(r + 1, c + 1)] = value
                wrote += 1
            rows_done += 1
            cols_done = max(cols_done, wrote)
        self._sync_save_btn()
        said = pt.pasted(rows_done, cols_done)
        self._hint.setText(said)
        return said

    def _on_cell_edited(self, item: QTableWidgetItem) -> None:
        if not self._editable:
            return
        self._dirty[(item.row() + 1, item.column() + 1)] = item.text()
        self._sync_save_btn()

    def _sync_save_btn(self) -> None:
        n = len(self._dirty)
        self._save_btn.setEnabled(self._editable and n > 0)
        self._save_btn.setText(pt.save_label(n))

    def _save(self) -> None:
        from bll.excel.session import num_or_text, write_cells

        if not self._dirty:
            return
        refused = self._kb_refusal()
        if refused:
            # 知识库原件只能看（2026-11-08）：**写之前**拒——写了，缓存里那一份就变了，回传又不收（`blobs.resync_if_changed`）
            self._hint.setText(refused)
            return
        if self._lossy and not self._confirm_lossy():
            return
        sheet = self._sheet or self._sheet_box.currentText()
        cells = [{"cell": pt.cell_ref(row, col), "value": num_or_text(value)}
                 for (row, col), value in sorted(self._dirty.items())]
        ok, said = write_cells(self._path, sheet, cells)
        if not ok:
            self._hint.setText(said)
            return
        total = len(cells)
        self._dirty = {}
        self._sync_save_btn()
        # 2026-10-15：原先接「原件改动前的备份在同目录的 .bak 文件里」，是提醒，删了（备份照做）
        said = pt.saved(total) + self._resync_to_cloud()
        self._hint.setText(said)

    def _kb_refusal(self) -> str:
        """这一份是不是知识库里的原件（2026-11-08 知识库原件存进 OSS 的 kb 分区）：是就回那一句（只能看，没有改），不是回空串。
        没有库里的编号（本机文件）不问库；连不上库照旧放行——那时回传那一步会说连不上，本机那份照存。"""
        if self._file_id is None:
            return ""
        from bll.store import db
        from bll.store.blobs import KB_READONLY_SAID
        from bll.store.customer_overview import kb_original_ids

        try:
            conn = db.connect()
        except OSError:
            return ""
        try:
            kb = kb_original_ids(conn, [int(self._file_id)])
        except Exception as exc:  # noqa: BLE001 - 判不出就照旧（回传那一步还会拦一次）
            import sys

            print(f"[excel] 查原件出错 {self._file_id}: {exc!r}", file=sys.stderr, flush=True)
            kb = set()
        finally:
            conn.close()
        return KB_READONLY_SAID if int(self._file_id) in kb else ""

    def _set_path(self, new_path: str) -> None:
        """回传之后缓存文件搬到了新键的位置（`blobs.resync_if_changed(on_moved=)`）：这一页跟着换路径。"""
        if new_path:
            self._path = str(new_path)

    def _resync_to_cloud(self) -> str:
        """保存之后把新内容回传云端。返回补在提示后面的一句话（没有 id 就返回空串）。

        **回传的是「刚才编辑的那条路径」**，不是库里的 `archive_path`——取件改成云端为真
        之后，这一页打开的多半是 `cache/blobs/<键>` 里那份缓存，两者不是同一个文件。
        回传成功后那份缓存会被搬到新键的位置，`on_moved` 把新路径交回来（不然第二次保存就「找不到文件」）。
        回传失败只是多一句话，绝不把「已保存」说成失败：文件确实已经存到磁盘上了（铁律 3）。
        """
        if self._file_id is None:
            return ""
        from bll.store import blobs, db

        try:
            conn = db.connect()
        except OSError as exc:
            return pt.resync_db_failed(errtext.said(exc))
        try:
            changed, note = blobs.resync_if_changed(conn, self._file_id, local_path=self._path,
                                                    on_moved=self._set_path)
        except Exception as exc:  # noqa: BLE001 - 回传是旁路，不拦保存
            import sys

            print(f"[excel] 回传失败 {self._file_id}: {exc!r}", file=sys.stderr, flush=True)
            return pt.RESYNC_FAILED
        finally:
            conn.close()
        return pt.resync_said(changed, note)

    def _run_confirm(self, dlg) -> bool:
        """把一扇 `ConfirmDialog` 问出去。`_exec_dialogs=False` 只建不弹、按「取消」算（离屏用例看 `_last_confirm`）。"""
        if not self._exec_dialogs:
            if self._last_confirm is not None:
                self._last_confirm.deleteLater()
            self._last_confirm = dlg
            return False
        try:
            # 直接比 1（= Accepted）：枚举转 int 在 PySide2 / PySide6 上口径不一
            return int(dlg.exec()) == 1
        finally:
            dlg.deleteLater()

    def _confirm_discard(self) -> bool:
        """有未保存改动时问一声，不静默丢。

        `ConfirmDialog`（QDialog），不是 QMessageBox：后者在 PySide2 + offscreen 上必段错误，
        Win7 弹窗关里这一问一直验不到。丢改动是危险动作：确认键红、缺省焦点在「取消」。
        正文只剩问题本身（2026-09-28 铁律 12；2026-10-15 起不可逆那半句也删了）。没人按下「不保存，继续」就不该丢。
        """
        if not self._dirty:
            return True
        from ui.widgets.confirm_dialog import ConfirmDialog

        dlg = ConfirmDialog(self.dialog_parent(), pt.DISCARD_TITLE, pt.discard_body(len(self._dirty)),
                            confirm_text=pt.DISCARD_OK, cancel_text=pt.CANCEL, danger=True)
        return self._run_confirm(dlg)

    def _confirm_lossy(self) -> bool:
        """保存会把表里的东西丢掉（WPS / 365 嵌入格的图、图形、WMF / EMF、表单控件）：先问一句（2026-10-12）。"""
        if not self._lossy:
            return True
        from ui.widgets.confirm_dialog import ConfirmDialog

        dlg = ConfirmDialog(self.dialog_parent(), pt.LOSSY_TITLE, pt.lossy_body(self._lossy),
                            confirm_text=pt.LOSSY_OK, cancel_text=pt.CANCEL, danger=True)
        return self._run_confirm(dlg)

    def _ask_ai_edit(self) -> None:
        if not self._path:
            self._hint.setText(pt.NOT_OPEN)
            return
        # AI 工具只认 file_id：带编号的话模型才找得到这份表（那句话在 page_text.ask_ai_text）
        self.ask_ai.emit(pt.ask_ai_text(self._file_id, Path(self._path).name))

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
        return pt.page_said(Path(self._path).name if self._path else "")

    def env_screen(self) -> dict:
        """明言AI 看这一页（2026-12-12 用户第 8 条，`activity/env_screen.py`）：开着哪一份、哪一张分表、选中的是哪一格
        （「D5：值」，他说「这一格」指的就是它），再是眼前那几行。只读界面，不连库。"""
        from activity import env_screen as es

        lines = [es.labelled("开着的表", Path(self._path).name if self._path else ""),
                 es.labelled("分表", self._sheet)]
        try:
            cur = self._table.currentIndex()
            picked_rows = sorted({i.row() for i in self._table.selectedIndexes()})
        except RuntimeError:
            cur, picked_rows = None, []
        if cur is not None and cur.isValid():
            # 表格点一格会选中整行（`mark_table`）：「这一格」是光标所在那一格
            item = self._table.item(cur.row(), cur.column())
            value = es.flat(item.text() if item is not None else "", 120)
            lines.append(f"选中的格：{pt.cell_ref(cur.row() + 1, cur.column() + 1)}：{value or '空着'}")
        if len(picked_rows) > 1:
            lines.append(f"选中 {len(picked_rows)} 行：第 {picked_rows[0] + 1} 行到第 {picked_rows[-1] + 1} 行")
        start = es.first_shown_row(self._table)
        shown = es.rows(self._table, 3, start=start)
        if shown:
            lines.append(es.labelled(f"第 {start + 1} 行起", "；".join(shown)))
        lines.append(es.labelled("提示条", es.text_of(self._hint)))
        return es.pack(lines, es.walk(self))

    def refresh(self) -> None:
        """无自动刷新——正在编辑的表被外部改了不该悄悄重载，会冲掉未保存改动。"""
