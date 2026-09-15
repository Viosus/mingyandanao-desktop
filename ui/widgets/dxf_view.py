"""图纸视图：把 bll/dwg/geometry 摊出来的折线与文字按图层画到 QGraphicsView 上。

给格式页「读图纠错」用（2026-09-08 用户：「读图纠错根本看不到图」）。能力：
- 按图层分组画线（每层一个 QGraphicsPathItem，笔宽 0 = 恒 1 像素，缩放不变粗）；
- `highlight(names)`：点亮这些层、其余层压暗到 12% —— 人对图层含义的判断靠这个；
- `set_layer_visible(name, on)`：原图里关着的层默认不显示，可以打开看；
- 滚轮缩放（以鼠标位置为中心）、拖拽平移、`fit()` 全图；
- `load_image(path)`：DWG 没配 CAD 通道时退回内嵌缩略图，至少看得见图长啥样（如实说是缩略图）。
- 黑底、无网格、无任何图形小图标（铁律 5）。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QGraphicsItemGroup,
    QGraphicsPathItem,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
)

_BG = QColor("#000000")
_DIM_OPACITY = 0.12
#: 一层里文字太多时只画前这么多条（幕墙图上千条标注，全画拖慢缩放；名单仍在表里）
_MAX_TEXTS_PER_LAYER = 800
#: 定位记号的线框色。取工控绿黑主题里的强调绿，不引入新色系（铁律 8）
_MARK_RGB = (83, 231, 166)


class DxfView(QGraphicsView):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setBackgroundBrush(QBrush(_BG))
        self.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.SmartViewportUpdate)
        self._groups: dict[str, QGraphicsItemGroup] = {}
        self._off_layers: set[str] = set()
        self._highlight: set[str] | None = None
        #: 定位记号（center_on_text 画的那个方框）。**必须在这里初始化**：
        #: `clear()` 里那一行只在装载新图时跑，没装图就调 center_on_text 会 AttributeError
        #: ——而 Qt 槽里抛异常的表现正好是「点了没反应」（CLAUDE.md Win7 那条）
        self._marker = None
        self._image_item: QGraphicsPixmapItem | None = None
        self._geometry = None

    # ------------------------------------------------------------ 装载

    def clear(self) -> None:
        self._marker = None
        self._scene.clear()
        self._groups = {}
        self._off_layers = set()
        self._highlight = None
        self._image_item = None
        self._geometry = None
        self.resetTransform()

    def load_geometry(self, geom) -> None:
        """`geom` 是 bll.dwg.geometry.DrawingGeometry。y 轴在这里翻转（CAD 向上为正）。"""
        self.clear()
        self._geometry = geom
        for name, layer in geom.layers.items():
            group = QGraphicsItemGroup()
            group.setHandlesChildEvents(False)
            by_color: dict[tuple[int, int, int], QPainterPath] = {}
            for rgb, pts in layer.polylines:
                path = by_color.get(rgb)
                if path is None:
                    path = QPainterPath()
                    by_color[rgb] = path
                path.moveTo(pts[0][0], -pts[0][1])
                for x, y in pts[1:]:
                    path.lineTo(x, -y)
            for rgb, path in by_color.items():
                item = QGraphicsPathItem(path)
                pen = QPen(QColor(*rgb))
                pen.setWidth(0)                      # cosmetic：缩放不变粗
                pen.setCosmetic(True)
                item.setPen(pen)
                item.setBrush(Qt.BrushStyle.NoBrush)
                group.addToGroup(item)
            for x, y, height, text in layer.texts[:_MAX_TEXTS_PER_LAYER]:
                t = QGraphicsSimpleTextItem(text)
                t.setBrush(QBrush(QColor(*layer.rgb)))
                font = QFont()
                font.setPixelSize(10)
                t.setFont(font)
                h = max(float(height), 0.1)
                t.setScale(h / 10.0)
                t.setPos(x, -y - h)
                group.addToGroup(t)
            self._scene.addItem(group)
            self._groups[name] = group
            if layer.off:
                self._off_layers.add(name)
                group.setVisible(False)
        rect = self._scene.itemsBoundingRect()
        if rect.isEmpty() and geom.bbox:
            minx, miny, maxx, maxy = geom.bbox
            rect = QRectF(minx, -maxy, maxx - minx, maxy - miny)
        self._scene.setSceneRect(rect.adjusted(-rect.width() * 0.05, -rect.height() * 0.05,
                                               rect.width() * 0.05, rect.height() * 0.05))
        self.fit()

    def load_image(self, path: str | Path) -> bool:
        """退路：显示一张位图（DWG 内嵌缩略图）。读不出返回 False。"""
        self.clear()
        pix = QPixmap(str(path))
        if pix.isNull():
            return False
        self._image_item = self._scene.addPixmap(pix)
        self._scene.setSceneRect(QRectF(pix.rect()))
        self.fit()
        return True

    # ------------------------------------------------------------ 图层

    def layer_names(self) -> list[str]:
        return list(self._groups)

    def is_layer_off(self, name: str) -> bool:
        return name in self._off_layers

    def set_layer_visible(self, name: str, visible: bool) -> None:
        group = self._groups.get(name)
        if group is not None:
            group.setVisible(visible)

    def is_layer_visible(self, name: str) -> bool:
        group = self._groups.get(name)
        return bool(group is not None and group.isVisible())

    def highlight(self, names) -> None:
        """点亮这些层，其余层压暗；传 None / 空 = 全部恢复。"""
        wanted = {str(n) for n in (names or [])}
        self._highlight = wanted or None
        for name, group in self._groups.items():
            group.setOpacity(1.0 if (not wanted or name in wanted) else _DIM_OPACITY)

    def highlighted(self) -> set[str]:
        return set(self._highlight or ())

    def layer_opacity(self, name: str) -> float:
        group = self._groups.get(name)
        return float(group.opacity()) if group is not None else 0.0

    # ------------------------------------------------------------ 视图

    def fit(self) -> None:
        rect = self._scene.sceneRect()
        if rect.isEmpty():
            return
        self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)

    def center_on_text(self, needle: str, *, zoom: float = 6.0) -> tuple[bool, str]:
        """把图挪到某段文字（图号）那里并圈一下。返回 (找到没有, 中文人话)。

        2026-09-14 为「点一条核对发现要能在图上找到那一处」加的。在此之前这个控件
        只能按**图层**点亮（`highlight`），图号具体画在哪儿一点办法都没有。

        两个必须如实说的边界：
        - **每层只画前 `_MAX_TEXTS_PER_LAYER` 条文字**（大图会卡死），落在这之外的
          图号**图上根本没画**，挪过去也是空的——这时要说「这一号在图上没画出来」，
          不能假装定位了（铁律 3）。
        - 画的时候 y 取的是负值（CAD 向上为正，见 `load_geometry`），所以这里比对
          与居中用的都是场景坐标，**不是 DXF 原坐标**。
        """
        needle = str(needle or "").strip()
        if not needle:
            return False, ""
        hit = None
        for item in self._scene.items():
            if isinstance(item, QGraphicsSimpleTextItem) and needle in item.text():
                hit = item
                break
        if hit is None:
            return False, (f"图上没找到「{needle}」。"
                           "可能它不在这张图里，也可能这一层文字太多、超出了显示上限没画出来。")
        self.resetTransform()
        self.scale(zoom, zoom)
        self.centerOn(hit)
        self._mark(hit)
        return True, f"已把图挪到「{needle}」。"

    def _mark(self, item) -> None:
        """在目标外面套一个方框当记号。**纯线框、不加任何图形小图标**（铁律 5）。"""
        if self._marker is not None:
            self._scene.removeItem(self._marker)
            self._marker = None
        rect = item.sceneBoundingRect()
        pad = max(rect.width(), rect.height()) * 0.35 or 1.0
        pen = QPen(QColor(*_MARK_RGB))
        pen.setCosmetic(True)
        pen.setWidth(2)
        self._marker = self._scene.addRect(rect.adjusted(-pad, -pad, pad, pad), pen)
        self._marker.setZValue(100)

    def wheelEvent(self, event) -> None:  # noqa: N802
        delta = event.angleDelta().y()
        if delta == 0:
            return
        factor = 1.2 if delta > 0 else 1 / 1.2
        self.scale(factor, factor)
        event.accept()

    def has_drawing(self) -> bool:
        return bool(self._groups) or self._image_item is not None

    def scene_center(self) -> QPointF:
        return self._scene.sceneRect().center()
