"""图纸预览：把一张「画」（`bll/dwg/draw/picture.Picture`）画在一张白纸上（2026-12-02，手画图转绘）。

用在「手画图转绘」的确认窗（按当前参数实时重画）与设置页「绘图标准」的示例图。画的是真文档收成的线与填充
（`picture_of`），这里只管摆：整张放进控件、滚轮以指针为中心缩放、按住拖动、双击回到整张。

- 白纸不随主题变：图纸上的 7 号色在白底上是黑的，深色主题里也照纸面的样子看。
- 线宽分两档画：图层 / 标注样式里 0.30 毫米及以上的画 2 像素，别的 1 像素（用户点名要看得出玻璃线与标记线）。
- 一个字都不写（铁律 12）；读屏名就是「预览」。
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from bll.widgets.theme import tokens

#: 这么粗（毫米）及以上的线画成粗的那一档
BOLD_FROM_MM = 0.30
#: 纸边留白（像素）
_PAD = 14.0
_ZOOM_MIN, _ZOOM_MAX = 1.0, 40.0


class CadPreview(QWidget):
    """见模块文件头。`set_picture(None)` = 空白纸。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("cadPreview")
        self.setAccessibleName("预览")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(160, 160)
        self._box = (0.0, 0.0, 0.0, 0.0)
        self._strokes: list[tuple[QPainterPath, QColor, bool]] = []
        self._fills: list[tuple[QPainterPath, QColor]] = []
        self._zoom = 1.0
        self._pan = QPointF(0.0, 0.0)
        self._drag_from: QPointF | None = None

    # ------------------------------------------------------------ 数据

    def set_picture(self, picture) -> None:
        """换一张画。外接框没怎么变时保留人缩放、拖动过的位置（改一格尺寸不该把人正看着的那一块甩走）。"""
        old = self._box
        self._strokes, self._fills = [], []
        if picture is None or picture.empty:
            self._box = (0.0, 0.0, 0.0, 0.0)
            self.reset_view()
            self.update()
            return
        self._box = tuple(picture.box)
        groups: dict[tuple, QPainterPath] = {}
        for s in picture.strokes:
            if len(s.pts) < 2:
                continue
            path = groups.setdefault((s.rgb, s.lw >= BOLD_FROM_MM), QPainterPath())
            path.moveTo(s.pts[0][0], s.pts[0][1])
            for x, y in s.pts[1:]:
                path.lineTo(x, y)
        self._strokes = [(path, QColor(*rgb), bold) for (rgb, bold), path in groups.items()]
        fills: dict[tuple, QPainterPath] = {}
        for f in picture.fills:
            path = fills.get(f.rgb)
            if path is None:
                path = fills[f.rgb] = QPainterPath()
                path.setFillRule(Qt.FillRule.OddEvenFill)
            for ring in f.rings:
                path.moveTo(ring[0][0], ring[0][1])
                for x, y in ring[1:]:
                    path.lineTo(x, y)
                path.closeSubpath()
        self._fills = [(path, QColor(*rgb)) for rgb, path in fills.items()]
        if not self._same_extent(old, self._box):
            self.reset_view()
        self.update()

    @staticmethod
    def _same_extent(a, b) -> bool:
        wa, ha = a[2] - a[0], a[3] - a[1]
        wb, hb = b[2] - b[0], b[3] - b[1]
        if wa <= 0 or ha <= 0 or wb <= 0 or hb <= 0:
            return False
        return abs(wa - wb) <= 0.25 * wa and abs(ha - hb) <= 0.25 * ha

    def has_picture(self) -> bool:
        return bool(self._strokes or self._fills)

    def reset_view(self) -> None:
        self._zoom = 1.0
        self._pan = QPointF(0.0, 0.0)
        self.update()

    # ------------------------------------------------------------ 换算

    def _fit(self) -> tuple[float, float, float]:
        """整张放进控件时的 (比例, 左上角 x, 左上角 y)（像素）。"""
        x0, y0, x1, y1 = self._box
        w, h = max(x1 - x0, 1e-6), max(y1 - y0, 1e-6)
        k = min((self.width() - 2 * _PAD) / w, (self.height() - 2 * _PAD) / h)
        k = max(k, 1e-6)
        return k, (self.width() - w * k) / 2.0, (self.height() - h * k) / 2.0

    def _apply(self, painter: QPainter) -> None:
        k, ox, oy = self._fit()
        x0, _y0, _x1, y1 = self._box
        painter.translate(self._pan)
        painter.translate(ox * self._zoom + (1 - self._zoom) * self.width() / 2.0,
                          oy * self._zoom + (1 - self._zoom) * self.height() / 2.0)
        painter.scale(k * self._zoom, -k * self._zoom)       # 图纸的 y 朝上
        painter.translate(-x0, -y1)

    # ------------------------------------------------------------ 画

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#FFFFFF"))
        frame = QPen(QColor(tokens().get("border.ctrl", "#C8CCD4")))
        frame.setWidth(1)
        painter.setPen(frame)
        painter.drawRect(QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0))
        if not self.has_picture():
            painter.end()
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setClipRect(QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0))
        self._apply(painter)
        painter.setPen(Qt.PenStyle.NoPen)
        for path, color in self._fills:
            painter.setBrush(QBrush(color))
            painter.drawPath(path)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for path, color, bold in self._strokes:
            pen = QPen(color)
            pen.setCosmetic(True)
            pen.setWidthF(2.0 if bold else 1.0)
            painter.setPen(pen)
            painter.drawPath(path)
        painter.end()

    # ------------------------------------------------------------ 缩放、拖动

    def wheelEvent(self, event) -> None:  # noqa: N802
        if not self.has_picture():
            return
        step = event.angleDelta().y()
        if not step:
            return
        factor = 1.25 if step > 0 else 0.8
        new_zoom = min(_ZOOM_MAX, max(_ZOOM_MIN, self._zoom * factor))
        if new_zoom == self._zoom:
            return
        # 指针底下那一点不动
        pos = event.position()
        cx, cy = self.width() / 2.0, self.height() / 2.0
        ratio = new_zoom / self._zoom
        self._pan = QPointF(pos.x() - cx - (pos.x() - cx - self._pan.x()) * ratio,
                            pos.y() - cy - (pos.y() - cy - self._pan.y()) * ratio)
        self._zoom = new_zoom
        if self._zoom == _ZOOM_MIN:
            self._pan = QPointF(0.0, 0.0)
        self.update()
        event.accept()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.has_picture():
            self._drag_from = event.position() - self._pan
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_from is not None:
            self._pan = event.position() - self._drag_from
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_from = None
            self.unsetCursor()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        self.reset_view()
