"""可缩放的图片查看器（用户反馈 v0.4 第 6 条：图纸预览视野局限）。

原先图纸预览是一个 QLabel 缩略图，既不能放大也不能全屏——DWG 缩略图上的
细节根本看不清。这里给三样：

- **滚轮缩放**（0.1x–8x，锚在鼠标位置）；
- **拖动平移**（按住左键拖）；
- **全屏查看**（QDialog 最大化，里面还是同一个查看器，Esc 关）。

工具栏那几颗 2026-09-26 起是画出来的图标键；悬停与读屏名只是名字（2026-09-28 铁律 12），
界面文字本身仍是纯文字（铁律 5）。工具条左边原先那句「滚轮缩放，按住拖动」是用法说明，
同日删了（`_hint` 那一格留着、空着）。QGraphicsView 的实现比手写 paintEvent 便宜且
自带平滑变换，滚动条样式吃全局 QSS（第 10 条加粗过的那套）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from ui.styles.loader import wire_button_cursors
from ui.widgets.line_icons import IconButton

_MIN_ZOOM = 0.1
_MAX_ZOOM = 8.0


class _ZoomView(QGraphicsView):
    """滚轮缩放 + 拖动平移的画布。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self._item: QGraphicsPixmapItem | None = None
        self._zoom = 1.0
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

    def set_pixmap(self, pixmap: QPixmap) -> None:
        self._scene.clear()
        self._item = None
        if pixmap.isNull():
            return
        self._item = self._scene.addPixmap(pixmap)
        self._scene.setSceneRect(self._item.boundingRect())
        self.fit()

    def has_image(self) -> bool:
        return self._item is not None

    def zoom(self) -> float:
        return self._zoom

    def wheelEvent(self, event) -> None:  # noqa: N802
        if self._item is None:
            return
        factor = 1.2 if event.angleDelta().y() > 0 else 1 / 1.2
        self.zoom_by(factor)

    def zoom_by(self, factor: float) -> None:
        if self._item is None:
            return
        target = max(_MIN_ZOOM, min(_MAX_ZOOM, self._zoom * factor))
        factor = target / self._zoom
        if abs(factor - 1.0) < 1e-6:
            return
        self._zoom = target
        self.scale(factor, factor)

    def fit(self) -> None:
        """适应窗口。"""
        if self._item is None:
            return
        self.resetTransform()
        self.fitInView(self._item, Qt.AspectRatioMode.KeepAspectRatio)
        # fitInView 改的是变换矩阵，把当前实际倍率取回来当 _zoom 的基准
        self._zoom = float(self.transform().m11()) or 1.0
        self._zoom = max(_MIN_ZOOM, min(_MAX_ZOOM, self._zoom))

    def reset_actual(self) -> None:
        """原始大小（1:1 像素）。"""
        if self._item is None:
            return
        self.resetTransform()
        self._zoom = 1.0


class ImageViewer(QWidget):
    """带工具条的查看器：适应窗口 / 原始大小 / 全屏查看。"""

    def __init__(self, parent: QWidget | None = None, *,
                 allow_fullscreen: bool = True) -> None:
        super().__init__(parent)
        self._pixmap = QPixmap()

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)

        bar = QHBoxLayout()
        self._hint = QLabel("")
        self._hint.setProperty("class", "infoText")
        bar.addWidget(self._hint)
        bar.addStretch()
        # 工具栏 2026-09-26 起是图标键：适应窗口（往里收的箭头）、原始大小（框里一块像素）、
        # 全屏查看（往外撑的箭头）。键上不写字，悬停与读屏名就是名字本身（2026-09-28 铁律 12）
        fit = IconButton("collapse", label="适应窗口")
        fit.clicked.connect(lambda: self._view.fit())
        bar.addWidget(fit)
        actual = IconButton("actual-size", label="原始大小")
        actual.clicked.connect(lambda: self._view.reset_actual())
        bar.addWidget(actual)
        if allow_fullscreen:
            full = IconButton("expand", label="全屏查看")
            full.clicked.connect(self.show_fullscreen)
            bar.addWidget(full)
        v.addLayout(bar)

        self._view = _ZoomView(self)
        v.addWidget(self._view, stretch=1)
        wire_button_cursors(self)

    # ------------------------------------------------------------ API

    def set_pixmap(self, pixmap: QPixmap) -> None:
        self._pixmap = pixmap
        self._view.set_pixmap(pixmap)

    def clear(self) -> None:
        self.set_pixmap(QPixmap())

    def has_image(self) -> bool:
        return self._view.has_image()

    def view(self) -> _ZoomView:
        return self._view

    def show_fullscreen(self) -> None:
        """全屏对话框（最大化）。Esc 或「关闭」退出。"""
        if self._pixmap.isNull():
            return
        dlg = QDialog(self.window())
        dlg.setWindowTitle("图纸预览")
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(8, 8, 8, 8)
        inner = ImageViewer(dlg, allow_fullscreen=False)
        inner.set_pixmap(self._pixmap)
        lay.addWidget(inner, stretch=1)
        close = IconButton("close", label="关闭")
        close.clicked.connect(dlg.accept)
        lay.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
        wire_button_cursors(dlg)
        dlg.showMaximized()
        try:
            dlg.exec()
        finally:
            _dispose(dlg)              # 用完就收：Win7 版不收的话每次全屏都留一份整图（F9-12）


def show_image_dialog(parent: QWidget | None, path, *, title: str = "",
                      exec_: bool = True) -> tuple[bool, str]:
    """把一张图片文件在弹窗里打开（接单页「文件」页签，2026-09-04）。

    返回 (是否打开成功, 中文说明)。读不出来如实说，不弹空窗。
    QPixmap 走 QString 路径，中文路径没问题（铁律 7）。`exec_=False` 给测试用。
    """
    from pathlib import Path

    p = Path(str(path or ""))
    if not p.is_file():
        return False, f"文件已经不在了：{p}"
    pixmap = QPixmap(str(p))
    if pixmap.isNull():
        return False, f"读不出 {p.name} 的图像内容（格式不支持或文件已损坏）。"
    dlg = QDialog(parent)
    dlg.setWindowTitle(title or f"预览：{p.name}")
    dlg.resize(960, 720)
    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(8, 8, 8, 8)
    viewer = ImageViewer(dlg, allow_fullscreen=True)
    viewer.set_pixmap(pixmap)
    lay.addWidget(viewer, stretch=1)
    close = IconButton("close", label="关闭")
    close.clicked.connect(dlg.accept)
    lay.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
    wire_button_cursors(dlg)
    try:
        if exec_:
            dlg.exec()
    finally:
        # 用完就收（2026-10-04 W05，F6-5）：原先窗挂在页面下面从不删，每看一张 4000×3000 的照片
        # 就留下约 48 MB 的整图不还，看二三十张就是上 GB
        _dispose(dlg)
    return True, f"已预览 {p.name}"


def _dispose(dlg) -> None:
    """把用完的预览窗交给 Qt 收；exec 期间已经被 Qt 收掉的不报错（PySide2 实见）。"""
    try:
        dlg.deleteLater()
    except RuntimeError:
        pass
