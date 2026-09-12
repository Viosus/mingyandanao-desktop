"""应用内 PDF 预览弹窗（接单页「文件」页签，2026-09-04）。

用 Qt 自带的 QtPdf / QPdfView：随 PySide6 6.11 一起装着，零外部依赖。合同 PDF、
CAD 导出的 PDF 在弹窗里直接翻，不跳出程序（用户要求：所有东西在同一个页面里完成）。

- 中文路径：QPdfDocument.load 走 QString，没有 cv2.imread 那个坑（铁律 7）。
- 打不开就如实说，并留「用系统程序打开」的退路（铁律 3 / 6）。
- 按钮纯文字（铁律 5）。
- 装了残缺 Qt（没有 QtPdf 模块）的机器：`available()` 返回 False，调用方退回系统程序。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui.styles.loader import set_btn_role, wire_button_cursors

_ZOOM_STEP = 1.25


def available() -> tuple[bool, str]:
    """这台机器的 Qt 带不带 PDF 模块。

    Win7 版（PySide2/Qt5）**一定走到这条降级路径**——Qt5 的 Python 绑定里根本没有 QtPdf，
    垫片也有意不提供（见 packaging/win7/PySide6/__init__.py）。所以这句话不是异常情况的
    提示，而是那一版的常态说辞，更得说人话：**异常原文只进日志**（里面是
    「cannot import name 'QtPdf' from 'PySide6' (C:\\erpf7\\src\\...)」这种英文加构建机路径，
    给用户看没有任何用处，还违反铁律 6；2026-09-12 Win7 排查时扫出来的）。
    """
    try:
        from PySide6 import QtPdf, QtPdfWidgets  # noqa: F401
    except ImportError as exc:
        import sys

        print(f"[pdf_viewer] 没有 QtPdf，走降级路径：{exc!r}", file=sys.stderr, flush=True)
        return False, "这台机器的界面库不带 PDF 预览（Win7 版就是这样），改用系统程序打开。"
    return True, ""


class PdfPreviewDialog(QDialog):
    """翻页 + 缩放的 PDF 预览。`ok` 为 False 时 `why_not` 里是中文原因。"""

    def __init__(self, path: str | Path, parent: QWidget | None = None, *,
                 page: int | None = None) -> None:
        super().__init__(parent)
        self._path = Path(str(path))
        self.ok = False
        self.why_not = ""
        self.setWindowTitle(f"预览：{self._path.name}")
        self.resize(960, 720)

        col = QVBoxLayout(self)
        col.setContentsMargins(8, 8, 8, 8)
        col.setSpacing(6)

        bar = QHBoxLayout()
        self._page_label = QLabel("")
        self._page_label.setProperty("class", "infoText")
        bar.addWidget(self._page_label)
        bar.addStretch()
        prev_btn = QPushButton("上一页")
        set_btn_role(prev_btn, "muted")
        prev_btn.clicked.connect(lambda: self._step(-1))
        bar.addWidget(prev_btn)
        next_btn = QPushButton("下一页")
        set_btn_role(next_btn, "muted")
        next_btn.clicked.connect(lambda: self._step(1))
        bar.addWidget(next_btn)
        fit = QPushButton("适应宽度")
        set_btn_role(fit, "muted")
        fit.clicked.connect(self._fit_width)
        bar.addWidget(fit)
        zoom_in = QPushButton("放大")
        set_btn_role(zoom_in, "muted")
        zoom_in.clicked.connect(lambda: self._zoom(_ZOOM_STEP))
        bar.addWidget(zoom_in)
        zoom_out = QPushButton("缩小")
        set_btn_role(zoom_out, "muted")
        zoom_out.clicked.connect(lambda: self._zoom(1 / _ZOOM_STEP))
        bar.addWidget(zoom_out)
        external = QPushButton("用系统程序打开")
        set_btn_role(external, "ghost")
        external.clicked.connect(self._open_external)
        bar.addWidget(external)
        close = QPushButton("关闭")
        set_btn_role(close, "ghost")
        close.clicked.connect(self.accept)
        bar.addWidget(close)
        col.addLayout(bar)

        self._view = None
        self._doc = None
        self._hint = QLabel("")
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)

        ok, why = available()
        if ok:
            self._build_view(col, page)
        else:
            self.why_not = why
        if not self.ok:
            self._hint.setText(self.why_not or "这份 PDF 打不开。")
        col.addWidget(self._hint)
        wire_button_cursors(self)

    # ------------------------------------------------------------ 构建

    def _build_view(self, col: QVBoxLayout, page: int | None) -> None:
        from PySide6.QtPdf import QPdfDocument
        from PySide6.QtPdfWidgets import QPdfView

        self._doc = QPdfDocument(self)
        self._doc.load(str(self._path))
        count = int(self._doc.pageCount())
        if count <= 0:
            self.why_not = (f"读不出 {self._path.name} 的内容（可能不是有效的 PDF，"
                            "或文件已损坏）。可以试试用系统程序打开。")
            return

        self._view = QPdfView(self)
        self._view.setDocument(self._doc)
        self._view.setPageMode(QPdfView.PageMode.MultiPage)
        self._view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        col.insertWidget(1, self._view, stretch=1)
        nav = self._view.pageNavigator()
        nav.currentPageChanged.connect(lambda *_: self._update_label())
        if page is not None and 1 <= int(page) <= count:
            nav.jump(int(page) - 1, QPointF(), 0)
        self.ok = True
        self._update_label()

    # ------------------------------------------------------------ 动作

    def page_count(self) -> int:
        return int(self._doc.pageCount()) if self._doc is not None else 0

    def current_page(self) -> int:
        """1 起算；没打开返回 0。"""
        if self._view is None:
            return 0
        return int(self._view.pageNavigator().currentPage()) + 1

    def _update_label(self) -> None:
        n = self.page_count()
        self._page_label.setText(f"第 {self.current_page()} / {n} 页" if n else "")

    def _step(self, delta: int) -> None:
        if self._view is None:
            return
        target = self.current_page() - 1 + delta
        if 0 <= target < self.page_count():
            self._view.pageNavigator().jump(target, QPointF(), 0)

    def _fit_width(self) -> None:
        if self._view is not None:
            from PySide6.QtPdfWidgets import QPdfView

            self._view.setZoomMode(QPdfView.ZoomMode.FitToWidth)

    def _zoom(self, factor: float) -> None:
        if self._view is None:
            return
        from PySide6.QtPdfWidgets import QPdfView

        self._view.setZoomMode(QPdfView.ZoomMode.Custom)
        self._view.setZoomFactor(max(0.2, min(8.0, float(self._view.zoomFactor()) * factor)))

    def _open_external(self) -> None:
        from bll.files_open import open_file

        _ok, said = open_file(self._path)
        self._hint.setText(said)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_PageDown, Qt.Key.Key_Right):
            self._step(1)
        elif event.key() in (Qt.Key.Key_PageUp, Qt.Key.Key_Left):
            self._step(-1)
        else:
            super().keyPressEvent(event)
