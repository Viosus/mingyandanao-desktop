"""PDF 选页：所有页平铺成缩略图，照资源管理器的选法挑要转的那几页（2026-10-21）。

用户原话：「任何的pdf文档放进文件框的时候可以选择转换的页码，这个需要更方便的ui让他们可以平铺所有页，
然后用windows资源管理器里选中的逻辑去操作，因为有时候会超过20页。」

入口：文件框里 PDF 那一行文件名下面那一格「页：…」（`ui/widgets/check_drop_box.py`），点开就是这扇窗。
选法就是资源管理器那一套（Qt 的 ExtendedSelection 本来就是它）：单击选一页、Ctrl 加减一页、Shift 连选一段、
在空白处按住拖一个框框选、Ctrl+A 全选。确定之后框里那一格写「页：1-3、7（共 23 页）」，转换时程序把这几页抽成
一份副本再转（`bll/formats/pdf_rotate.pages_copy`）。一页都不选不许确定（一页都不转等于没放这份文件）。

缩略图在后台线程里渲（借方向确认窗那条 `_ThumbWorker`：每一句 pdfium 在锁里、`QImage` 出锁之后才建、线程不挂在窗底下、
关窗请停并等到停）；渲多大、最多渲几页照 `config/formats.yaml` 的 `pdf.rotate_thumb_px` / `rotate_thumb_max_pages`，
超出的页只摆页码，照样能选。

只摆名字与数据（铁律 12）：文件名、页码、「选了 N 页 / 共 M 页」；键上只有名字。纯文字（铁律 5）。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListView,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from bll.formats import pdf_rotate
from bll.widgets.theme import T
from ui.widgets.line_icons import token_color


class PdfPagesDialog(QDialog):
    """一份 PDF 的选页窗。`pages()` 交回选中的页（从 0 数、照原件先后）；整份都选了交回 None（= 全部）。"""

    def __init__(self, path: str | Path, *, selected=None, display_name: str = "",
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._path = Path(str(path))
        self._total = max(0, pdf_rotate.page_count(self._path))
        self._worker = None
        self._closed = False
        thumbs = pdf_rotate.thumb_settings()
        self._thumb_px = max(96, int(thumbs["rotate_thumb_px"]))
        self._thumb_cap = int(thumbs["rotate_thumb_max_pages"])
        shown = display_name or self._path.name

        self.setWindowTitle("选页")
        self.setMinimumWidth(560)
        box = QVBoxLayout(self)

        head = QLabel(shown)
        head.setObjectName("pdfPagesFile")           # 文件名（数据）
        head.setWordWrap(True)
        box.addWidget(head)

        self._list = QListWidget()
        self._list.setObjectName("pdfPagesGrid")
        self._list.setViewMode(QListView.ViewMode.IconMode)
        self._list.setFlow(QListView.Flow.LeftToRight)
        self._list.setWrapping(True)
        self._list.setMovement(QListView.Movement.Static)
        self._list.setResizeMode(QListView.ResizeMode.Adjust)
        self._list.setUniformItemSizes(True)
        # 资源管理器那一套选法：单击 / Ctrl / Shift / 框选 / Ctrl+A
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._list.setSelectionRectVisible(True)
        self._list.setIconSize(QSize(self._thumb_px, self._thumb_px))
        line = self._list.fontMetrics().lineSpacing()
        self._list.setGridSize(QSize(self._thumb_px + T.px(24), self._thumb_px + line + T.px(16)))
        self._list.setSpacing(T.px(4))
        blank = self._blank_icon()
        for i in range(self._total):
            item = QListWidgetItem(blank, str(i + 1))
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            item.setData(Qt.ItemDataRole.UserRole, i)
            self._list.addItem(item)
        box.addWidget(self._list, 1)

        foot = QHBoxLayout()
        self._count = QLabel("")
        self._count.setObjectName("pdfPagesCount")    # 选了几页（数据）
        foot.addWidget(self._count, 1)
        self._all_btn = QPushButton("全选")
        self._all_btn.setProperty("btnRole", "ghost")
        self._all_btn.clicked.connect(self._list.selectAll)
        self._none_btn = QPushButton("全不选")
        self._none_btn.setProperty("btnRole", "ghost")
        self._none_btn.clicked.connect(self._list.clearSelection)
        foot.addWidget(self._all_btn)
        foot.addWidget(self._none_btn)
        box.addLayout(foot)

        self._buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                         | QDialogButtonBox.StandardButton.Cancel)
        self._ok = self._buttons.button(QDialogButtonBox.StandardButton.Ok)
        self._ok.setText("确定")
        self._buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        self._buttons.accepted.connect(self.accept)
        self._buttons.rejected.connect(self.reject)
        box.addWidget(self._buttons)

        self._list.itemSelectionChanged.connect(self._sync_count)
        self.set_pages(selected)
        try:
            from ui.styles.loader import wire_button_cursors

            wire_button_cursors(self)
        except Exception:  # noqa: BLE001 - 样式挂不上不该拦住这扇窗
            pass
        self._size_to_screen()

    # ---------------------------------------------------------------- 对外

    def pages(self) -> list[int] | None:
        """选中的页（从 0 数、照原件先后）；整份都选了 → None。"""
        got = sorted(int(it.data(Qt.ItemDataRole.UserRole)) for it in self._list.selectedItems())
        if not got or len(got) >= self._total:
            return None
        return got

    def set_pages(self, pages) -> None:
        """照这几页选上（None / 空 = 全选）。"""
        want = None if not pages else {int(i) for i in pages}
        self._list.blockSignals(True)
        try:
            self._list.clearSelection()
            for i in range(self._list.count()):
                item = self._list.item(i)
                item.setSelected(want is None or i in want)
        finally:
            self._list.blockSignals(False)
        self._sync_count()

    # ---------------------------------------------------------------- 内部

    def _selected_count(self) -> int:
        return len(self._list.selectedItems())

    def _sync_count(self) -> None:
        n = self._selected_count()
        self._count.setText(f"选了 {n} 页 / 共 {self._total} 页")
        self._ok.setEnabled(n > 0)

    def _blank_icon(self) -> QIcon:
        """还没渲出来的页：一张空白页的轮廓（画出来的界面元素）。"""
        side = self._thumb_px
        pix = QPixmap(side, side)
        pix.fill(Qt.GlobalColor.transparent)
        from PySide6.QtGui import QPainter, QPen

        painter = QPainter(pix)
        try:
            w, h = side * 0.66, side * 0.94
            x, y = (side - w) / 2.0, (side - h) / 2.0
            painter.fillRect(int(x), int(y), int(w), int(h), token_color("bg.card"))
            pen = QPen(token_color("border.main"))
            painter.setPen(pen)
            painter.drawRect(int(x), int(y), int(w), int(h))
        finally:
            painter.end()
        return QIcon(pix)

    def _framed(self, pix: QPixmap) -> QIcon:
        """渲好的一页摆在正方形中间、描一道细边（白纸摆在白底上，不描边看不出一页在哪儿）。画出来的界面元素。"""
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainter, QPen

        side = self._thumb_px
        try:
            ratio = float(self.devicePixelRatioF())
        except Exception:  # noqa: BLE001
            ratio = 1.0
        canvas = QPixmap(int(side * ratio), int(side * ratio))
        canvas.setDevicePixelRatio(ratio)
        canvas.fill(Qt.GlobalColor.transparent)
        painter = QPainter(canvas)
        try:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            inner = side - 4.0
            w, h = float(pix.width()), float(pix.height())
            k = min(inner / max(w, 1.0), inner / max(h, 1.0))
            rect = QRectF((side - w * k) / 2.0, (side - h * k) / 2.0, w * k, h * k)
            painter.drawPixmap(rect, pix, QRectF(0, 0, w, h))
            painter.setPen(QPen(token_color("border.main")))
            painter.drawRect(rect.adjusted(-0.5, -0.5, 0.5, 0.5))
        finally:
            painter.end()
        return QIcon(canvas)

    def _on_thumb(self, index: int, image) -> None:
        if self._closed or not 0 <= int(index) < self._list.count():
            return
        try:
            pix = QPixmap.fromImage(image)
        except Exception:  # noqa: BLE001
            return
        self._list.item(int(index)).setIcon(self._framed(pix))

    def _start_thumbs(self) -> None:
        if self._worker is not None or self._closed or not self._total:
            return
        from ui.widgets.pdf_rotate_dialog import _ThumbWorker      # noqa: PLC2701 - 同一套缩略图线程

        try:
            ratio = float(self.devicePixelRatioF())
        except Exception:  # noqa: BLE001
            ratio = 1.0
        want = list(range(min(self._total, self._thumb_cap)))
        worker = _ThumbWorker(self._path, want, int(self._thumb_px * max(1.0, ratio)), False, self)
        worker.thumb.connect(self._on_thumb)
        worker.finished.connect(self._on_worker_finished)
        self._worker = worker
        worker.start()

    def _on_worker_finished(self) -> None:
        worker = self._worker
        if worker is None:
            return
        try:
            running = worker.isRunning()
        except RuntimeError:
            running = False
        if not running:
            self._worker = None

    def _stop_thumbs(self) -> None:
        worker, self._worker = self._worker, None
        if worker is None:
            return
        try:
            worker.stop()
            worker.wait(5000)
        except RuntimeError:
            pass

    def _size_to_screen(self) -> None:
        want_w, want_h = T.px(960), T.px(700)
        try:
            screen = self.screen() if hasattr(self, "screen") else None
            if screen is None:
                from PySide6.QtGui import QGuiApplication

                screen = QGuiApplication.primaryScreen()
            if screen is not None:
                area = screen.availableGeometry()
                want_w = min(want_w, max(560, area.width() - 40))
                want_h = min(want_h, max(360, area.height() - 60))
        except Exception:  # noqa: BLE001
            pass
        self.resize(want_w, want_h)

    # ---------------------------------------------------------------- Qt

    def showEvent(self, event):  # noqa: N802 - Qt 命名
        super().showEvent(event)
        self._closed = False
        self._start_thumbs()

    def done(self, r):  # noqa: D401 - Qt 命名
        self._closed = True
        self._stop_thumbs()
        super().done(r)
