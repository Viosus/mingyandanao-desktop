"""格式页：手写 / 拍照 / 扫描的料单 → 识别 → 自检 → 逐格人工核对 → 存为本单料单（第 11 条），
外加「读图纠错」——把图纸画出来、按图层点亮，教系统认识本厂图纸的私有约定（第 16 条）。

第二个业务阶段（接单 → **格式** → 核对 → …）的承载页。两个子页签：

- **料单转换**：把手写 / 拍照 / 扫描（PDF 第一页）的料单交给 qwen-vl 识别成表 → 七类硬约束自检
  （bll/parsers/scan_selfcheck）→ 原图在左、表格在右逐格核对改错 → 勾选无误的行 →
  「存为本单料单」：xlsx 落到 客户/项目/单号 文件夹、入库成本单料单、上云（bll/formats/to_order）。
  也保留导出 Excel / Word / PDF / 编号图 DXF、原图转描图底 DXF 几条出口。
  **识别恒不可信**（CLAUDE.md 实测：6 个字段最好只对 1 个），有 issue 的行默认不勾选，
  永远没有「识别直接入库」的路径——入库的是人核对、勾选、点按钮之后的值。
- **读图纠错**：打开一张 DXF（DWG 经 CAD 通道先转），图画在左边，右边列本图的图层：点哪一层
  哪一层亮、其余压暗；含义在清单里双击填、进读图词典（read_hints，pending → confirmed 闭环）；
  confirmed 的认知会拼进读图提示词。**这一步没有 AI 参与**——是人教系统，系统绝不猜（铁律 3），
  页面明白写出读到了什么（图号 / 文字 / 块）、教过的层有几个。

2026-09-08 用户三条意见后的重做：
- 「AI 识别不仅要做图纸的，也要做料单的，有些料单是手写的」：识别本来就在这一页，但产物只能
  导到导出目录、与订单无关，接单页那一单还是没有料单——现在识别件可以从本单文件夹里挑，
  核对完一键存成本单料单，核对页接着跑；扫描件 PDF 也能识别。
- 「格式界面的操作逻辑要修改」：顶部常显当前单（接单页检索栏锁定的那一单），两个页签都能
  「从本单文件里选」要转的文件，也能拖进来或从电脑上选。
- 「读图纠错根本看不到图，光分了图层，根本不知道 AI 到底有没有纠错」：见上。

识别与读图都跑在 QThread（打视觉模型几秒到几十秒、大图展平也要一两秒，不能卡界面；
worker 不碰控件）。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QSplitter,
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

#: 料单识别接受的后缀（图片 + 扫描件 PDF）；图纸接受的后缀
_SCAN_SUFFIXES = (".png", ".jpg", ".jpeg", ".bmp", ".webp", ".pdf")
_DRAWING_SUFFIXES = (".dxf", ".dwg")

#: 本图图层表的列
_LAYER_COLS = ("显示", "图层", "实体数", "含义（双击填写）", "状态")
_LAYER_SHOW, _LAYER_NAME, _LAYER_COUNT, _LAYER_MEANING, _LAYER_STATUS = range(5)


class _RecognizeWorker(QThread):
    """识别一张照片 / 扫描件：读字节 → vision → selfcheck。全程不碰 Qt 控件。"""

    done = Signal(object, str)      # (ScanTable | None, 中文错误)
    image_ready = Signal(bytes)     # 读到的图片字节（PDF 是渲染出的第一页），给左侧原图看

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
            self.image_ready.emit(bytes(data))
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


class _DrawingWorker(QThread):
    """读一张图纸：DWG 先转 DXF → 图层对词典（survey）→ 摊几何 → 读文字/图号。不碰控件。"""

    done = Signal(object, str)      # (payload dict | None, 中文错误)

    def __init__(self, path: str, parent=None) -> None:
        super().__init__(parent)
        self._path = path

    def run(self) -> None:  # noqa: D102
        payload = {"source": self._path, "dxf": "", "thumbnail": "", "survey": None,
                   "geometry": None, "doc": None, "said": ""}
        try:
            src = Path(self._path)
            if src.suffix.lower() == ".dwg":
                from bll.dwg.channels import DwgChannelError
                from bll.dwg.service import _cache_root, convert_dwg_to_dxf
                from bll.dwg.thumbnails import extract_dwg_thumbnail

                try:
                    payload["dxf"] = str(convert_dwg_to_dxf(src))
                except (DwgChannelError, OSError) as exc:
                    thumb = extract_dwg_thumbnail(src, _cache_root() / "thumbs" / f"{src.stem}.png")
                    payload["thumbnail"] = thumb or ""
                    payload["said"] = (f"{exc}　" if str(exc) else "") + (
                        "这张 DWG 没转成 DXF，只能看内嵌缩略图，图层读不出来；配好 CAD 通道再来读。"
                        if thumb else
                        "这张 DWG 没转成 DXF，也没有内嵌缩略图；配好 CAD 通道（设置页）再来读。")
                    self.done.emit(payload, "")
                    return
            else:
                payload["dxf"] = str(src)

            from bll.dwg.dxf_reader import read_dxf
            from bll.dwg.geometry import extract_geometry
            from bll.readhints.survey import record_survey, survey_dxf
            from bll.store import db

            conn = db.connect()
            try:
                survey = survey_dxf(conn, payload["dxf"])
                said = survey.note
                if survey.unknown:
                    said += "　" + record_survey(conn, survey)
            finally:
                conn.close()
            payload["survey"] = survey
            payload["said"] = said
            payload["geometry"] = extract_geometry(payload["dxf"])
            try:
                payload["doc"] = read_dxf(payload["dxf"])
            except ValueError:
                payload["doc"] = None
            self.done.emit(payload, "")
        except Exception as e:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[format] 读图异常: {e!r}", file=sys.stderr, flush=True)
            self.done.emit(None, "读图时出错了，请重试；若反复出现请联系管理员")


class FormatActivity(PageActivity):
    page_key = "format"
    theme_key = "order"
    page_title = "格式"

    def _build(self) -> None:
        self._table_data = None          # 当前的 ScanTable
        self._worker: _RecognizeWorker | None = None
        self._drawing_worker: _DrawingWorker | None = None
        self._drawing: dict | None = None
        self._source_path = ""
        self._layer_rows: list[dict] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)
        head = QHBoxLayout()
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        head.addStretch()
        # 当前单常显（2026-09-08）：识别出的料单归哪一单、从哪个文件夹挑文件，都看它
        self._ctx_label = QLabel("")
        self._ctx_label.setProperty("class", "infoText")
        self._ctx_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        head.addWidget(self._ctx_label)
        layout.addLayout(head)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_convert_tab(), "料单转换")
        self._tabs.addTab(self._build_readhints_tab(), "读图纠错")
        layout.addWidget(self._tabs, stretch=1)
        wire_button_cursors(self)
        self.setAcceptDrops(True)
        self._sync_context()

    # ------------------------------------------------------------ 当前单

    def _sync_context(self) -> None:
        ctx = self.order_context()
        if ctx.get("order_id") is None:
            self._ctx_label.setText("当前单：没有锁定——到接单页检索栏填上合同号（或单据号），"
                                    "识别出的料单才知道归哪一单。")
            return
        bits = [ctx.get("customer") or "客户未提供", ctx.get("project") or "未命名项目",
                ctx.get("order_no") or "未提供"]
        text = "当前单：" + " / ".join(bits)
        if ctx.get("doc_no"):
            text += f"（单据号 {ctx['doc_no']}）"
        self._ctx_label.setText(text)

    def _order_files(self, which: str) -> list[dict]:
        """当前单名下可转的文件：which='scan' 给料单识别（图片 / PDF），'drawing' 给读图（DXF / DWG）。"""
        ctx = self.order_context()
        oid = ctx.get("order_id")
        if oid is None:
            return []
        from bll.store import db

        try:
            conn = db.connect()
        except OSError:
            return []
        try:
            rows = [dict(r) for r in conn.execute(
                "SELECT id, kind, doc_kind, src_path, archive_path FROM files"
                " WHERE order_id = ? ORDER BY id DESC", (int(oid),))]
        finally:
            conn.close()
        wanted = _SCAN_SUFFIXES if which == "scan" else _DRAWING_SUFFIXES
        out = []
        for r in rows:
            name = Path(str(r.get("archive_path") or r.get("src_path") or "")).name
            if Path(name).suffix.lower() in wanted:
                r["name"] = name
                out.append(r)
        return out

    def _choose_order_file(self, which: str) -> None:
        ctx = self.order_context()
        hint = self._hint if which == "scan" else self._h_hint
        if ctx.get("order_id") is None:
            hint.setText("还没有锁定合同号：先到接单页检索栏填上合同号，这里才知道该看哪个文件夹。")
            return
        rows = self._order_files(which)
        if not rows:
            what = "图片或扫描件 PDF 料单" if which == "scan" else "DXF / DWG 图纸"
            hint.setText(f"合同号「{ctx.get('order_no') or ''}」的文件夹里还没有{what}。"
                         "先在接单页把文件拖进去（或点「导入资料」）。")
            return
        from bll.files_open import best_path

        dlg = QDialog(self)
        dlg.setWindowTitle("从本单文件里选")
        v = QVBoxLayout(dlg)
        v.addWidget(QLabel(f"合同号「{ctx.get('order_no') or ''}」名下的文件（选一份）："))
        lst = QListWidget()
        for r in rows:
            lst.addItem(f"{r.get('doc_kind') or r.get('kind') or ''}　{r['name']}")
        lst.setCurrentRow(0)
        v.addWidget(lst)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("用这份")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        v.addWidget(buttons)
        lst.itemDoubleClicked.connect(lambda _i: dlg.accept())
        if dlg.exec() != QDialog.DialogCode.Accepted or lst.currentRow() < 0:
            return
        row = rows[lst.currentRow()]
        path, note = best_path(row)
        if not path:
            hint.setText(note or "这份文件已经不在了。")
            return
        if which == "scan":
            self._recognize_path(path)
        else:
            self.load_drawing(path)

    # ------------------------------------------------------------ 拖放

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if not paths:
            return
        event.acceptProposedAction()
        self.open_path(paths[0])

    def open_path(self, path: str) -> str:
        """按后缀分流：图纸进读图纠错，图片 / PDF 进料单识别。返回中文说明。"""
        suffix = Path(path).suffix.lower()
        if suffix in _DRAWING_SUFFIXES:
            self._tabs.setCurrentIndex(1)
            self.load_drawing(path)
            return f"正在读图纸 {Path(path).name}。"
        if suffix in _SCAN_SUFFIXES:
            self._tabs.setCurrentIndex(0)
            self._recognize_path(path)
            return f"正在识别料单 {Path(path).name}。"
        said = (f"{Path(path).name}：这一页只认图片 / 扫描件 PDF（料单识别）和 DXF / DWG（读图）。"
                "Excel 料单在接单页「导入资料」直接入库，不用识别。")
        self._hint.setText(said)
        return said

    # ------------------------------------------------------------ 料单转换页签

    def _build_convert_tab(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(8)

        bar = QHBoxLayout()
        pick = QPushButton("选择料单照片或扫描件")
        set_btn_role(pick, "primary")
        pick.setToolTip("手写、拍照、扫描（PDF 第一页）的料单都可以；Excel 料单不用识别，接单页直接导入")
        pick.clicked.connect(self._pick_photo)
        bar.addWidget(pick)
        from_order = QPushButton("从本单文件里选")
        set_btn_role(from_order, "ghost")
        from_order.setToolTip("在当前单（接单页检索栏锁定的那一单）的文件夹里挑一份图片或扫描件来识别")
        from_order.clicked.connect(lambda: self._choose_order_file("scan"))
        bar.addWidget(from_order)
        self._underlay_btn = QPushButton("原图转描图底 DXF")
        set_btn_role(self._underlay_btn, "ghost")
        self._underlay_btn.setToolTip(
            "把原图铺进 DXF 当参照底图，在 CAD 里照着描。手绘线条自动转成 CAD 图做不到，"
            "描图是能做到的最快路径")
        self._underlay_btn.setEnabled(False)
        self._underlay_btn.clicked.connect(self._export_underlay)
        bar.addWidget(self._underlay_btn)
        # 2026-09-08 用户「当然不用百分百准确」：在打底旁边加自动描线出口（OpenCV 抽直线段，参考稿）
        self._sketch_btn = QPushButton("手画图自动描线转 DXF")
        set_btn_role(self._sketch_btn, "ghost")
        self._sketch_btn.setToolTip(
            "把手绘草图的线条自动抽成 DXF 直线段（图层「自动描线」），同一份 DXF 里附原图底图层。"
            "这是参考稿：不定比例、圆弧不抽、会有错线，在 CAD 里对着底图改")
        self._sketch_btn.setEnabled(False)
        self._sketch_btn.clicked.connect(self._export_sketch)
        bar.addWidget(self._sketch_btn)
        bar.addStretch()
        # 主出口：存为本单料单（落单号文件夹 + 入库 + 上云）；四条导出是副出口
        self._save_btn = QPushButton("存为本单料单")
        set_btn_role(self._save_btn, "primary")
        self._save_btn.setToolTip("勾选的行写成料单 Excel 放进合同号文件夹、入库成这一单的料单并上云，"
                                  "核对页接着跑。有问题的行核对完才能勾")
        self._save_btn.setEnabled(False)
        self._save_btn.clicked.connect(self._save_to_order)
        bar.addWidget(self._save_btn)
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
        from ui.widgets.image_viewer import ImageViewer

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        # 左：原图（逐格核对要对着原图看，2026-09-08 之前表格旁边没有图）
        self._photo = ImageViewer(allow_fullscreen=True)
        split.addWidget(self._photo)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(6)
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
        rv.addWidget(self._grid, stretch=1)

        self._issues = QLabel("")
        self._issues.setProperty("class", "infoText")
        self._issues.setWordWrap(True)
        rv.addWidget(self._issues)
        split.addWidget(right)
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 3)
        v.addWidget(split, stretch=1)

        self._hint = QLabel(
            "把手写、拍照或扫描的料单拖进来（或点「选择料单照片或扫描件」、「从本单文件里选」）。"
            "识别只是起个头：每一格都要对着左边的原图人工核对，有问题的行会标出来且默认不勾选；"
            "核对完点「存为本单料单」。")
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)
        v.addWidget(self._hint)
        return page

    def _pick_photo(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择料单照片或扫描件", "",
            "图片与扫描件 (*.png *.jpg *.jpeg *.bmp *.webp *.pdf);;所有文件 (*)")
        if path:
            self._recognize_path(path)

    def _recognize_path(self, path: str) -> None:
        if self._worker is not None:
            self._hint.setText("上一张还在识别，等它出来再拖下一张。")
            return
        self._source_path = path
        self._underlay_btn.setEnabled(Path(path).suffix.lower() != ".pdf")
        self._sketch_btn.setEnabled(Path(path).suffix.lower() != ".pdf")
        self._photo.clear()
        if Path(path).suffix.lower() != ".pdf":
            pix = QPixmap(str(path))
            if not pix.isNull():
                self._photo.set_pixmap(pix)
        self._hint.setText("正在识别……打视觉模型要几秒到几十秒。")
        self._worker = _RecognizeWorker(path, self)
        self._worker.image_ready.connect(self._show_photo_bytes)
        self._worker.done.connect(self._on_recognized)
        self._worker.finished.connect(self._clear_worker)
        self._worker.start()

    def _show_photo_bytes(self, data: bytes) -> None:
        if self._photo.has_image():
            return
        pix = QPixmap()
        if pix.loadFromData(bytes(data)):
            self._photo.set_pixmap(pix)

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
            "对着左边原图逐格核对、把改好的行勾上，然后「存为本单料单」。")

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
        for btn in (*self._export_btns, self._save_btn):
            btn.setEnabled(can)
            if not can:
                btn.setToolTip("先逐格核对并勾选要导出的行")

    # ---- 主出口：存为本单料单（bll/formats/to_order） ----

    def _save_to_order(self) -> str:
        from bll.formats.to_order import save_scan_as_order_material
        from bll.store import db

        if self._table_data is None:
            return ""
        ctx = self.order_context()
        oid = ctx.get("order_id")
        if oid is None:
            said = ("还没有锁定合同号：先到接单页检索栏填上合同号（或单据号），再回来点「存为本单料单」。"
                    "料单必须有归属，这里不会替你编一个合同号。")
            self._hint.setText(said)
            return said
        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库：{exc}"
            self._hint.setText(said)
            return said
        try:
            path, said = save_scan_as_order_material(
                self._table_data, conn, order_id=int(oid), source_path=self._source_path)
        finally:
            conn.close()
        self._hint.setText(said)
        if path:
            self.notify_stage_changed()
        return said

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

        src = self._source_path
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

    def _export_sketch(self) -> None:
        """手画图自动描线成 DXF 参考稿（与 _export_underlay 同口径：不抛，结果写提示条）。"""
        from bll.formats.exporters import export_sketch_dxf
        from bll.store import db

        src = self._source_path
        if not src:
            return
        try:
            conn = db.connect()
        except OSError:
            conn = None
        try:
            path, said = export_sketch_dxf(src, conn=conn)
        finally:
            if conn is not None:
                conn.close()
        self._hint.setText(said)
        if path:
            self.notify_stage_changed()

    # ------------------------------------------------------------ 读图纠错页签

    def _build_readhints_tab(self) -> QWidget:
        from ui.widgets.dxf_view import DxfView

        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(8)

        bar = QHBoxLayout()
        scan = QPushButton("打开图纸（DXF / DWG）")
        set_btn_role(scan, "primary")
        scan.setToolTip("把图画出来、列出图层；词典里还没有的图层记成待确认，逐条教给系统")
        scan.clicked.connect(self._pick_dxf)
        bar.addWidget(scan)
        from_order = QPushButton("从本单文件里选")
        set_btn_role(from_order, "ghost")
        from_order.setToolTip("在当前单的文件夹里挑一张图纸")
        from_order.clicked.connect(lambda: self._choose_order_file("drawing"))
        bar.addWidget(from_order)
        all_layers = QPushButton("全部图层")
        set_btn_role(all_layers, "ghost")
        all_layers.setToolTip("取消点亮，所有图层恢复原色")
        all_layers.clicked.connect(self._show_all_layers)
        bar.addWidget(all_layers)
        fit = QPushButton("适应窗口")
        set_btn_role(fit, "ghost")
        fit.clicked.connect(lambda: self._view.fit())
        bar.addWidget(fit)
        bar.addStretch()
        confirm = QPushButton("确认选中")
        set_btn_role(confirm, "ghost")
        confirm.setToolTip("词典表里选中的条目标为已确认，之后读图就按这个含义认")
        confirm.clicked.connect(self._confirm_hints)
        delete = QPushButton("删除选中")
        set_btn_role(delete, "fail")
        delete.clicked.connect(self._delete_hints)
        for w in (confirm, delete):
            bar.addWidget(w)
        v.addLayout(bar)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        # 左：图（2026-09-08 用户「根本看不到图」）
        self._view = DxfView()
        self._view.setToolTip("滚轮缩放，按住拖动；右边点一层，这一层就亮、其余压暗")
        split.addWidget(self._view)

        right = QSplitter(Qt.Orientation.Vertical)
        right.setChildrenCollapsible(False)
        # 右上：本图的图层清单（点亮 / 显示 / 填含义）
        top = QWidget()
        tv = QVBoxLayout(top)
        tv.setContentsMargins(0, 0, 0, 0)
        tv.setSpacing(4)
        self._layer_note = QLabel("本图图层：先打开一张图纸。")
        self._layer_note.setProperty("class", "infoText")
        self._layer_note.setWordWrap(True)
        tv.addWidget(self._layer_note)
        self._layer_table = QTableWidget(0, len(_LAYER_COLS))
        self._layer_table.setHorizontalHeaderLabels(_LAYER_COLS)
        self._layer_table.verticalHeader().setVisible(False)
        self._layer_table.setAlternatingRowColors(True)
        self._layer_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._layer_table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self._layer_table.horizontalHeader().setStretchLastSection(True)
        self._layer_table.itemSelectionChanged.connect(self._on_layer_selection)
        self._layer_table.itemChanged.connect(self._on_layer_item_changed)
        mark_table(self._layer_table)
        from ui.widgets.table_menu import install_row_menu

        l_menu = install_row_menu(
            self._layer_table, kind="read_hint", label="图层",
            row_getter=lambda i: self._layer_rows[i] if 0 <= i < len(self._layer_rows) else None,
            on_result=lambda t: self._h_hint.setText(t))
        l_menu.ask_ai.connect(self.ask_ai)
        tv.addWidget(self._layer_table, stretch=1)
        self._digest = QLabel("")
        self._digest.setProperty("class", "infoText")
        self._digest.setWordWrap(True)
        self._digest.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        tv.addWidget(self._digest)
        right.addWidget(top)

        # 右下：读图词典（全局）
        bottom = QWidget()
        bv = QVBoxLayout(bottom)
        bv.setContentsMargins(0, 0, 0, 0)
        bv.setSpacing(4)
        dict_note = QLabel("读图词典（所有图纸共用；含义双击填，「确认选中」后才用于读图）")
        dict_note.setProperty("class", "infoText")
        bv.addWidget(dict_note)
        self._h_table = QTableWidget(0, 6)
        self._h_table.setHorizontalHeaderLabels(
            ("编号", "类型", "模式", "含义（双击填写）", "状态", "出现次数"))
        self._h_table.verticalHeader().setVisible(False)
        self._h_table.setAlternatingRowColors(True)
        self._h_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._h_table.horizontalHeader().setStretchLastSection(True)
        self._h_table.itemChanged.connect(self._on_hint_edited)
        mark_table(self._h_table)
        h_menu = install_row_menu(
            self._h_table, kind="read_hint", label="读图认知",
            row_getter=lambda i: (getattr(self, "_h_rows", []) or [None] * (i + 1))[i]
                                  if 0 <= i < len(getattr(self, "_h_rows", [])) else None,
            on_delete=self._menu_delete_hints,
            on_result=lambda t: self._h_hint.setText(t))
        h_menu.ask_ai.connect(self.ask_ai)
        bv.addWidget(self._h_table, stretch=1)
        right.addWidget(bottom)
        right.setStretchFactor(0, 3)
        right.setStretchFactor(1, 2)
        split.addWidget(right)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        v.addWidget(split, stretch=1)

        self._h_hint = QLabel(
            "客户图纸里的图层名、颜色号是绘图室的私有约定（如「!ZN3-玻璃幕墙-4」）。"
            "打开一张图，点右边的某一层，图上就只亮这一层——看清它是玻璃、副框还是辅助线，"
            "把含义填进去。这里没有 AI 参与：是人教系统，系统不猜。")
        self._h_hint.setProperty("class", "infoText")
        self._h_hint.setWordWrap(True)
        v.addWidget(self._h_hint)
        return page

    def _pick_dxf(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择图纸", "", "图纸 (*.dxf *.dwg);;所有文件 (*)")
        if path:
            self.load_drawing(path)

    def load_drawing(self, path: str) -> None:
        """读一张图纸（后台线程）：画图 + 图层清单 + 词典对照 + 读到了什么。"""
        if self._drawing_worker is not None:
            self._h_hint.setText("上一张图还在读，等它出来再开下一张。")
            return
        if Path(path).suffix.lower() == ".dwg":
            self._h_hint.setText(f"正在读 {Path(path).name}……DWG 第一次要先经转换器转成 DXF，"
                                 "大图可能要半分钟（转过一次后有缓存）。")
        else:
            self._h_hint.setText(f"正在读 {Path(path).name}……大图要一两秒。")
        self._drawing_worker = _DrawingWorker(path, self)
        self._drawing_worker.done.connect(self._on_drawing_read)
        self._drawing_worker.finished.connect(self._clear_drawing_worker)
        self._drawing_worker.start()

    def _survey_path(self, path: str) -> None:
        """旧入口名（AI 跳转 / 测试用）：同 load_drawing。"""
        self.load_drawing(path)

    def _clear_drawing_worker(self) -> None:
        self._drawing_worker = None

    def wait_workers(self, timeout_ms: int = 30000) -> None:
        """等后台识别 / 读图跑完并把结果送进界面（离屏测试用；界面上不需要调）。"""
        for w in (self._worker, self._drawing_worker):
            if w is not None:
                w.wait(timeout_ms)
        app = QApplication.instance()
        if app is not None:
            for _ in range(3):
                app.processEvents()

    def _on_drawing_read(self, payload, err: str) -> None:
        if payload is None:
            self._h_hint.setText(err or "读图失败")
            return
        self._drawing = payload
        geom = payload.get("geometry")
        if geom is not None and geom.ok:
            self._view.load_geometry(geom)
        elif payload.get("thumbnail"):
            self._view.load_image(payload["thumbnail"])
        else:
            self._view.clear()
        self.refresh_hints()
        self._fill_layer_table()
        self._fill_digest()
        said = payload.get("said") or ""
        if geom is not None and geom.note and geom.ok:
            said = (said + "　" if said else "") + geom.note
        self._h_hint.setText(said or "已读入。")

    def _hint_index(self) -> dict[tuple[str, str], dict]:
        return {(r["hint_type"], r["pattern"]): r for r in getattr(self, "_h_rows", [])}

    def _fill_layer_table(self) -> None:
        from bll.readhints.library import STATUS_ZH

        payload = self._drawing or {}
        survey = payload.get("survey")
        geom = payload.get("geometry")
        index = self._hint_index()
        rows: list[dict] = []
        if survey is not None:
            for item in survey.items:
                hint = index.get(("layer", item.pattern))
                lg = geom.layers.get(item.pattern) if geom is not None else None
                rows.append({
                    "hint_type": "layer", "pattern": item.pattern, "count": item.count,
                    "id": hint["id"] if hint else None,
                    "meaning": (hint["meaning"] if hint else item.meaning) or "",
                    "status": (hint["status"] if hint else ("confirmed" if item.meaning else "")),
                    "note": item.note,
                    "off": bool(lg.off) if lg is not None else False,
                    "drawn": bool(lg is not None and (lg.polylines or lg.texts)),
                })
        self._layer_rows = rows
        table = self._layer_table
        table.blockSignals(True)
        try:
            table.setRowCount(len(rows))
            for i, r in enumerate(rows):
                show = QTableWidgetItem()
                show.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                visible = self._view.is_layer_visible(r["pattern"]) if r["drawn"] else False
                show.setCheckState(Qt.CheckState.Checked if visible else Qt.CheckState.Unchecked)
                if r["off"]:
                    show.setToolTip("原图里这一层是关闭的（负色号），默认不画；勾上可以看")
                elif not r["drawn"]:
                    show.setToolTip("这一层在图里没有画得出来的东西")
                table.setItem(i, _LAYER_SHOW, show)
                name = QTableWidgetItem(r["pattern"])
                if r["note"]:
                    name.setToolTip(r["note"])
                status = r["status"]
                status_zh = STATUS_ZH.get(status, status) if status else "没教过"
                for c, value in ((_LAYER_NAME, name), (_LAYER_COUNT, QTableWidgetItem(str(r["count"]))),
                                 (_LAYER_MEANING, QTableWidgetItem(r["meaning"])),
                                 (_LAYER_STATUS, QTableWidgetItem(status_zh))):
                    item = value
                    if c != _LAYER_MEANING:
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    table.setItem(i, c, item)
            table.resizeColumnsToContents()
        finally:
            table.blockSignals(False)
        n_conf = sum(1 for r in rows if r["status"] == "confirmed")
        n_pend = sum(1 for r in rows if r["status"] == "pending")
        n_new = len(rows) - n_conf - n_pend
        src = Path(str(payload.get("source") or "")).name
        self._layer_note.setText(
            f"本图图层（{src}）：共 {len(rows)} 个，已确认含义 {n_conf} 个、待确认 {n_pend} 个、"
            f"没教过 {n_new} 个。点一行 = 图上只亮这一层；「含义」列双击填写。")

    def _fill_digest(self) -> None:
        payload = self._drawing or {}
        doc = payload.get("doc")
        geom = payload.get("geometry")
        if doc is None and geom is None:
            self._digest.setText("")
            return
        bits = []
        if doc is not None:
            nos = list(doc.drawing_nos)
            shown = "、".join(nos[:8]) + ("…" if len(nos) > 8 else "")
            bits.append(f"读到：文字 {len(doc.texts)} 条、块引用 {len(doc.blocks)} 个、"
                        f"图号 {len(nos)} 个" + (f"（{shown}）" if nos else "（没有认出图号）"))
        if geom is not None and geom.truncated:
            bits.append(geom.note)
        bits.append("读图纠错没有 AI 参与：图层的含义由人在这里填，系统只按确认过的含义认图。")
        self._digest.setText("　".join(bits))

    def _on_layer_selection(self) -> None:
        model = self._layer_table.selectionModel()
        if model is None:
            return
        names = {self._layer_rows[ix.row()]["pattern"] for ix in model.selectedRows()
                 if 0 <= ix.row() < len(self._layer_rows)}
        self._view.highlight(names)

    def _show_all_layers(self) -> None:
        self._layer_table.clearSelection()
        self._view.highlight(None)

    def _on_layer_item_changed(self, item: QTableWidgetItem) -> None:
        r = item.row()
        if not (0 <= r < len(self._layer_rows)):
            return
        row = self._layer_rows[r]
        if item.column() == _LAYER_SHOW:
            self._view.set_layer_visible(row["pattern"], item.checkState() == Qt.CheckState.Checked)
            return
        if item.column() != _LAYER_MEANING:
            return
        meaning = item.text().strip()
        from bll.readhints.library import add_hint, update_hint
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._h_hint.setText(f"打不开数据库：{exc}")
            return
        try:
            if row.get("id") is not None:
                _ok, said = update_hint(conn, int(row["id"]), meaning=meaning)
            else:
                src = Path(str((self._drawing or {}).get("source") or "")).name
                _ok, said = add_hint(conn, "layer", row["pattern"], meaning, scope=src,
                                     status="pending", source_ref=f"survey:{src}")
        finally:
            conn.close()
        self.refresh_hints()
        self._fill_layer_table()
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
        if self._drawing is not None:
            self._fill_layer_table()
        self._h_hint.setText(said)

    def _selected_hint_ids(self) -> list[int]:
        rows = getattr(self, "_h_rows", [])
        model = self._h_table.selectionModel()
        sel = model.selectedRows() if model else []
        ids = [int(rows[ix.row()]["id"]) for ix in sel if 0 <= ix.row() < len(rows)]
        if ids:
            return ids
        # 词典表没选时，看本图图层表选了哪些已入词典的层（同一动作两处都能发起）
        lmodel = self._layer_table.selectionModel()
        lsel = lmodel.selectedRows() if lmodel else []
        return [int(self._layer_rows[ix.row()]["id"]) for ix in lsel
                if 0 <= ix.row() < len(self._layer_rows)
                and self._layer_rows[ix.row()].get("id") is not None]

    def _confirm_hints(self) -> None:
        from bll.readhints.library import confirm_hints
        from bll.store import db

        ids = self._selected_hint_ids()
        if not ids:
            self._h_hint.setText("先选中要确认的条目（词典表或本图图层表都行）。")
            return
        conn = db.connect()
        try:
            said = confirm_hints(conn, ids)
        finally:
            conn.close()
        self.refresh_hints()
        if self._drawing is not None:
            self._fill_layer_table()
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
        if self._drawing is not None:
            self._fill_layer_table()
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
        if self._drawing is not None:
            self._fill_layer_table()
        return said

    # ------------------------------------------------------------ 生命周期

    def refresh(self) -> None:
        self._sync_context()
        self.refresh_hints()

    def apply_params(self, params: dict) -> str:
        focus = str(params.get("focus") or "").strip()
        path = str(params.get("path") or "").strip()
        if path:
            return self.open_path(path)
        if focus == "readhints":
            self._tabs.setCurrentIndex(1)
            self.refresh_hints()
            n = self._h_table.rowCount()
            pending = sum(1 for r in getattr(self, "_h_rows", [])
                          if r.get("status") == "pending")
            return (f"已打开格式页的「读图纠错」，共 {n} 条读图认知"
                    + (f"，其中 {pending} 条待确认" if pending else "") + "。")
        self._tabs.setCurrentIndex(0)
        return "已打开「格式」页——手写 / 拍照 / 扫描的料单在这里识别、核对、存为本单料单。"
