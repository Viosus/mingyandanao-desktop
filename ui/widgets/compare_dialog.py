"""原件与产物对照（2026-10-21 用户拍板「可以全做」，调研黑湖科技那天定的第三件）。

整理页「转换队列」里转好了的那一条、或「转出来的文件」里那一份，右键「对照」开这一扇窗：
左边原件、右边产物，两边各自滚动（不做联动）。
- PDF / 图片：现成的 `ui/widgets/doc_viewer.DocViewer`（翻页、转、缩放，渲染在它自己的线程里，碰 pdfium 守
  `bll/pdfium_guard` 的锁规矩——那是它的规矩，这里不另写一份）；
- Excel / CSV：一张只读表，照第一张工作表摆；产物（xlsx）带上合并格（摆在左上那一格、`setSpan` 并起来）；
  原件走 `bll.check.table_read.read_grids`（老 xls 也读得出，按内容判 xls / xlsx / csv）；
- Word / txt / 临时信息：只读文字；
- 别的（CAD 图纸、认不出的）：一句为什么摆不出来（结果，不是说明）。
几份原件 / 几份产物时那一边上面多一个下拉，挑看哪一份。

窗上只有名字（「原件」「产物」与文件名，下拉里是文件名）与数据（表太长时「前 N 行 / 共 M 行」），没有说明（铁律 12）。

**读文件在线程里**（`_LoadWorker`，大 xlsx、大 PDF 别卡界面线程）：线程只读、只交回纯数据或 QImage（QImage 能在别的线程建，
QPixmap 不能），不碰控件；窗收起来时请它停、等到停（`shutdown`）——QThread 不挂在窗底下，模块级 `_LOADERS` 攥着，
同 `doc_viewer` 那条「窗 deleteLater 时线程还在跑就是 0xC0000409」。
QDialog 不是 QMessageBox（后者在 PySide2 + offscreen 上 exec 必段错误）；进了 `tools/win7_dialog_sweep.py` 的名单。
"""

from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QImage, QImageReader, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.styles.loader import mark_table, wire_button_cursors
from ui.widgets.doc_viewer import DocViewer, size_to_screen

#: 只读表最多摆多少行 / 多少列（再多照实写「前 N 行 / 共 M 行」）
MAX_ROWS = 2000
MAX_COLS = 100
#: 只读文字最多摆多少字
MAX_CHARS = 200_000

#: 活着的读文件线程：窗被收掉时 Python 这边不能顺手把一条还在跑的 QThread 也删了
_LOADERS: set = set()
_LOCK = threading.Lock()


def _read_text_file(path: Path) -> str:
    data = path.read_bytes()[: MAX_CHARS * 4]
    for enc in ("utf-8-sig", "gbk"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


def _xlsx_grid(path: Path) -> dict:
    """产物 xlsx 的第一张工作表：格子 + 合并区（左上那一格放值，其余空着；`spans` 交给表 `setSpan`）。"""
    import io

    from openpyxl import load_workbook

    src = str(path)
    if path.suffix.lower() not in (".xlsx", ".xlsm"):
        src = io.BytesIO(path.read_bytes())
    book = load_workbook(src, data_only=True)
    try:
        ws = book.worksheets[0]
        n_rows, n_cols = int(ws.max_row or 0), int(ws.max_column or 0)
        rows = min(n_rows, MAX_ROWS)
        cols = min(n_cols, MAX_COLS)
        from bll.numfmt import cell_text

        grid = [["" if v is None else cell_text(v) for v in line]
                for line in ws.iter_rows(min_row=1, max_row=rows, max_col=cols, values_only=True)] if rows else []
        spans = []
        for rng in ws.merged_cells.ranges:
            r0, c0, r1, c1 = rng.min_row - 1, rng.min_col - 1, rng.max_row - 1, rng.max_col - 1
            if r0 >= rows or c0 >= cols:
                continue
            r1, c1 = min(r1, rows - 1), min(c1, cols - 1)
            if r1 > r0 or c1 > c0:
                spans.append((r0, c0, r1 - r0 + 1, c1 - c0 + 1))
        return {"grid": grid, "spans": spans, "rows": n_rows, "cols": n_cols, "sheet": ws.title}
    finally:
        try:
            book.close()
        except Exception:  # noqa: BLE001
            pass


def _sheet_grid(path: Path, fmt: str) -> dict:
    """原件的表（xls / xlsx / csv）：第一张工作表的格子。"""
    from bll.check.table_read import read_grids

    got = read_grids(path, max_rows=MAX_ROWS, max_cols=MAX_COLS, fmt=fmt)
    if not got:
        return {}
    sheet, grid, n_rows, n_cols = got[0]
    return {"grid": grid, "spans": [], "rows": n_rows, "cols": n_cols, "sheet": sheet}


def read_side(path: str, *, merges: bool = False) -> tuple[str, object]:
    """读一边要摆的东西。回 (kind, payload)：
    - ("pdf", 路径) / ("image", QImage)
    - ("table", {grid, spans, rows, cols, sheet})
    - ("text", 文字)
    - ("none", 为什么摆不出来)
    不抛。`merges=True`：xlsx 带上合并区（产物那一边）。"""
    p = Path(str(path or ""))
    if not p.is_file():
        return "none", f"文件已经不在了：{p.name or path}"
    try:
        from bll.formats.sniff import sheet_format, sniff

        got = sniff(p)
        kind = got.kind
        if got.is_pdf:
            return "pdf", str(p)
        if kind == "image":
            reader = QImageReader(str(p))
            reader.setAutoTransform(True)
            image = reader.read()
            if image.isNull():
                return "none", f"读不出 {p.name} 的图像内容。"
            return "image", image
        if kind in ("sheet", "csv"):
            fmt = sheet_format(p, got)
            table = _xlsx_grid(p) if (merges and fmt == "xlsx") else _sheet_grid(p, fmt)
            if not table:
                return "none", f"读不出 {p.name} 的表格内容。"
            return "table", table
        if kind == "docx":
            from bll.parsers.docx_io import docx_full_text

            return "text", docx_full_text(p)[:MAX_CHARS]
        if kind == "text":
            return "text", _read_text_file(p)[:MAX_CHARS]
        return "none", f"{p.name} 是{got.zh}，这里摆不出来。"
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话（铁律 6）
        import sys

        print(f"[compare] 读 {p.name} 出错：{exc!r}", file=sys.stderr, flush=True)
        return "none", f"读 {p.name} 的时候出错了。"


class _LoadWorker(QThread):
    """读一边的文件（只读、不碰控件）。`loaded(编号, kind, payload)`。"""

    loaded = Signal(int, str, object)

    def __init__(self, token: int, path: str, merges: bool) -> None:
        super().__init__(None)
        self._token = int(token)
        self._path = str(path)
        self._merges = bool(merges)
        self._stop = False

    def request_stop(self) -> None:
        self._stop = True

    def run(self) -> None:  # noqa: D102
        kind, payload = read_side(self._path, merges=self._merges)
        if not self._stop:
            self.loaded.emit(self._token, kind, payload)


def _forget(worker) -> None:
    with _LOCK:
        _LOADERS.discard(worker)
    try:
        worker.deleteLater()
    except RuntimeError:
        pass


class ComparePane(QWidget):
    """一边：名字（「原件」/「产物」）+ 几份时的下拉 + 文件名 + 内容。"""

    def __init__(self, title: str, files: list, *, merges: bool = False, notes: str = "",
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("comparePane")
        self._files = [(str(p), str(n or Path(str(p)).name)) for p, n in (files or [])]
        self._notes = str(notes or "")
        self._merges = bool(merges)
        self._token = 0
        self._worker: _LoadWorker | None = None
        self.kind = ""
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(T.px(4))
        head = QHBoxLayout()
        head.setSpacing(T.px(8))
        cap = QLabel(title, self)
        cap.setProperty("class", "formSectionTitle")
        head.addWidget(cap)
        self.picker = QComboBox(self)
        choices = [n for _p, n in self._files] + (["临时信息"] if self._notes else [])
        for name in choices:
            self.picker.addItem(name)
        self.picker.setVisible(len(choices) > 1)
        self.picker.currentIndexChanged.connect(self._on_pick)
        head.addWidget(self.picker)
        self.name_label = QLabel("", self)
        self.name_label.setObjectName("compareFileName")
        self.name_label.setProperty("class", "infoText")
        head.addWidget(self.name_label, 1)
        col.addLayout(head)
        self.note = QLabel("", self)
        self.note.setObjectName("compareNote")
        self.note.setProperty("class", "infoText")
        self.note.setWordWrap(True)
        self.note.hide()
        col.addWidget(self.note)
        self.stack = QStackedWidget(self)
        self.viewer = DocViewer(self.stack, tools=("pages", "rotate", "zoom"))
        self.table = QTableWidget(0, 0, self.stack)
        self.table.setObjectName("compareTable")
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        mark_table(self.table)
        self.text = QPlainTextEdit(self.stack)
        self.text.setObjectName("compareText")
        self.text.setReadOnly(True)
        self.empty = QLabel("", self.stack)
        self.empty.setObjectName("compareEmpty")
        self.empty.setProperty("class", "infoText")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        for w in (self.viewer, self.table, self.text, self.empty):
            self.stack.addWidget(w)
        col.addWidget(self.stack, 1)
        self._on_pick(0)

    # ---------------------------------------------------------------- 挑哪一份

    def _on_pick(self, index: int) -> None:
        self._stop_worker()
        self.viewer.clear()
        self.note.hide()
        self._token += 1
        if 0 <= index < len(self._files):
            path, name = self._files[index]
            self.name_label.setText(name)
            self._show_empty("")
            self.kind = "loading"
            worker = _LoadWorker(self._token, path, self._merges)
            worker.loaded.connect(self._on_loaded)
            worker.finished.connect(lambda w=worker: _forget(w))
            with _LOCK:
                _LOADERS.add(worker)
            self._worker = worker
            worker.start()
            return
        if self._notes:
            self.name_label.setText("临时信息")
            self.kind = "text"
            self.text.setPlainText(self._notes)
            self.stack.setCurrentWidget(self.text)
            return
        self.name_label.setText("")
        self._show_empty("没有文件。")

    def _show_empty(self, said: str) -> None:
        self.kind = "none"
        self.empty.setText(said)
        self.stack.setCurrentWidget(self.empty)

    def _on_loaded(self, token: int, kind: str, payload) -> None:
        if token != self._token:
            return                       # 换过一份了：这一份读回来的不摆
        self._worker = None
        if kind == "pdf":
            ok, why = self.viewer.set_pdf(payload)
            if ok:
                self.kind = "pdf"
                self.stack.setCurrentWidget(self.viewer)
            else:
                self._show_empty(why)
        elif kind == "image" and isinstance(payload, QImage):
            self.viewer.set_pixmap(QPixmap.fromImage(payload))
            self.kind = "image"
            self.stack.setCurrentWidget(self.viewer)
        elif kind == "table" and isinstance(payload, dict):
            self._fill_table(payload)
        elif kind == "text":
            self.kind = "text"
            self.text.setPlainText(str(payload or ""))
            self.stack.setCurrentWidget(self.text)
        else:
            self._show_empty(str(payload or ""))

    def _fill_table(self, table: dict) -> None:
        from openpyxl.utils import get_column_letter

        grid = list(table.get("grid") or [])
        n_cols = max((len(r) for r in grid), default=0)
        t = self.table
        t.clearSpans()
        t.setRowCount(len(grid))
        t.setColumnCount(n_cols)
        t.setHorizontalHeaderLabels([get_column_letter(c + 1) for c in range(n_cols)])
        for r, line in enumerate(grid):
            for c, value in enumerate(line):
                if value not in (None, ""):
                    t.setItem(r, c, QTableWidgetItem(str(value)))
        for r0, c0, rs, cs in table.get("spans") or []:
            if r0 < len(grid) and c0 < n_cols:
                t.setSpan(r0, c0, max(1, min(rs, len(grid) - r0)), max(1, min(cs, n_cols - c0)))
        # 量列宽只看前 200 行（几千行的表逐格量一遍要好几秒，全在界面线程上）
        t.horizontalHeader().setResizeContentsPrecision(200)
        t.resizeColumnsToContents()
        total = int(table.get("rows") or len(grid))
        if total > len(grid):
            self.note.setText(f"前 {len(grid)} 行 / 共 {total} 行")
            self.note.show()
        self.kind = "table"
        self.stack.setCurrentWidget(t)

    # ---------------------------------------------------------------- 收

    def _stop_worker(self) -> None:
        worker, self._worker = self._worker, None
        if worker is None:
            return
        try:
            worker.request_stop()
            worker.wait()
        except RuntimeError:
            pass

    def shutdown(self) -> None:
        """请读文件的线程停、等到停，再收掉渲染线程。可重复调。"""
        self._token += 1
        self._stop_worker()
        self.viewer.shutdown()


class CompareDialog(QDialog):
    """「对照」那扇窗：左边原件、右边产物。用完 `done()` 会把读文件与渲染的线程收掉。"""

    def __init__(self, parent=None, *, originals: list, products: list, notes: str = "",
                 title: str = "") -> None:
        super().__init__(parent)
        self.setObjectName("compareDialog")
        self.setWindowTitle(f"对照：{title}" if title else "对照")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(T.px(8), T.px(8), T.px(8), T.px(8))
        split = QSplitter(Qt.Orientation.Horizontal, self)
        split.setChildrenCollapsible(False)
        self.left = ComparePane("原件", originals, notes=notes, parent=split)
        self.right = ComparePane("产物", products, merges=True, parent=split)
        split.addWidget(self.left)
        split.addWidget(self.right)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 1)
        lay.addWidget(split, 1)
        size_to_screen(self)
        wire_button_cursors(self)

    def shutdown(self) -> None:
        self.left.shutdown()
        self.right.shutdown()

    def done(self, result: int) -> None:
        self.shutdown()
        super().done(result)

    def closeEvent(self, event) -> None:  # noqa: N802
        self.shutdown()
        super().closeEvent(event)
