"""文件预览的查看器：PDF 与图片同一套工具条——翻页、旋转、缩放、画笔（2026-10-12，人性化改动第 4 条）。

用户原话（2026-10-11）：PDF / 图片预览要「默认撑满并加旋转 / 缩放 / 画笔」。

定位
----
- `DocView(QGraphicsView)`：一页一个 `_PageItem`（局部坐标 = 页点 / 像素），子项是渲好的图、点亮的矩形、画笔的路径；
  旋转在项上（`setTransformOriginPoint + setRotation`），重渲不挪画笔与高亮。**fit 自己算**（`maximumViewportSize`），
  fit 模式粘着：`showEvent` / `resizeEvent` 时重算，人一缩放就解除，按「适应窗口」再挂上
  ——这一下治好了老图片查看器「在控件还是 98×28 时就 fit、之后不再重算」（4000×3000 的图开出来 0.008×）那个病。
- `_RenderWorker(QThread)`：持一个 `bll.formats.pdf_render.PageRenderer`，优先队列（找字优先于渲页），**出锁之后**才建
  `QImage(...).copy()` 再发信号。界面线程从不碰 pdfium。
- `DocViewer(QWidget)`：工具条一排 `IconButton`（**只有名字**，2026-09-28 铁律 12）、左侧数据「第 N / M 页」（`docPageLabel`）
  与 `_hint`（只写上一个动作的结果，`docHint`）。
- `DocPreviewDialog(QDialog)`：标题「预览：<名字>」，**最大化**再 exec；离屏 / 不 exec 时按屏幕可用区减 40px 摆。
- 兼容层在 `ui/widgets/image_viewer.py`（`ImageViewer` / `show_image_dialog`）与 `ui/widgets/pdf_viewer.py`
  （`PdfPreviewDialog` / `available`），公开面没变。

口径
----
- **看的时候亮着，文件一个字节不动**：画笔、旋转、高亮全在视图上；这个模块里没有任何写文件的路（2026-09-20
  用户点名「这个高亮不能修改 pdf，只能是暂时的高亮」）。`tests/test_pdf_highlight_readonly.py` 全文扫这份文件。
- 画笔线宽（场景单位）= 像素宽 / 当前视图比例：缺省 3px 在任何缩放下都写得了字，之后放大像墨迹一样变粗；
  `QPen(RoundCap, RoundJoin)`、非 cosmetic。Ctrl+Z 撤最后一笔，「清除」清全部；不写在界面上（铁律 12）。
- 按需渲染：滚动 / 缩放 / 改大小后 120ms 去抖，只渲可见页 ±1；所需比例 = 视图比例 × 屏幕像素比 × `render_boost`，
  封顶 `max_render_px / 页最长边`；已有的图比例低于所需 / 1.5 才重渲（只升不降）；LRU 保留 `page_cache` 页。
  上限在 `config/formats.yaml` 的 `preview:` 段（`bll/formats/pdf_render.preview_settings`，代码层同缺省）。
- 工具条上的键只有名字：上一页 / 下一页 / 向左转 90 度 / 向右转 90 度 / 放大 / 缩小 / 适应窗口 / 原始大小 / 画笔 /
  六枚颜色圆片（红 橙 黄 绿 蓝 黑）/ 粗细 / 清除 / 全屏查看 / 用系统程序打开 / 关闭。颜色片与粗细只在画笔勾上时露出来。
  信号一律接绑定方法，不接 lambda（窗收了之后闭包还拽着整份文档）。
- 手机照片按 EXIF 摆正（`QImageReader.setAutoTransform(True)`）——顺带治了留档里「同一张照片在两条路上方向不一致」那条已知项。
- Win7（PySide2 / Qt5.15）：QGraphicsView 一族、QButtonGroup、QSpinBox、`setAutoTransform`、`availableGeometry` Qt5 都有；
  `event.position()` 由垫片转 `localPos`。

踩坑
----
- `QGraphicsView.fitInView` 自带 2px 边且在控件没显示时按 0 大小算，所以不用它；`maximumViewportSize()` 是「没有滚动条时
  视口有多大」，fit 按它算，滚动条冒出来再减它的宽。
- 渲染线程的 `QThread` 不挂在窗底下（窗 `deleteLater` 时线程还在跑就是 0xC0000409）：模块级 `_WORKERS` 攥着它，
  `shutdown()` 请停、等到停；被人直接 `deleteLater` 的窗（没走 done / close）线程自己在 0.25 秒内发现主人没了就退出。
- 偏移的 `/Rotate` 页：找字回来的矩形已经是「显示出来的样子」上的坐标（`pdf_render.find`），页项的局部坐标就是它，直接摆。
"""

from __future__ import annotations

import itertools
import queue
import sys
import threading
import weakref
from pathlib import Path

from PySide6.QtCore import QEventLoop, QPointF, QRectF, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QImageReader, QKeySequence, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractButton,
    QButtonGroup,
    QDialog,
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from bll import errtext
from bll.widgets import viewer_text
from bll.widgets.theme import T
from ui.styles.loader import wire_button_cursors
from ui.widgets.note_line import NoteLine
from ui.widgets.line_icons import IconButton, token_color
from ui.widgets.tips import name_tip

_MIN_ZOOM = 0.1
_MAX_ZOOM = 8.0
_ZOOM_STEP = 1.25
_WHEEL_STEP = 1.2
#: 页与页之间留多宽（场景单位）
_PAGE_GAP = 14.0
#: 滚动 / 缩放之后多久再决定渲哪几页（毫秒）
_RENDER_DEBOUNCE_MS = 120
#: 已有的图比例低于「所需 / 这个数」才重渲（只升不降）
_RERENDER_RATIO = 1.5
#: 点亮的那一块：半透明黄（`state.warn`，画的时候现取）
_HL_ALPHA = 110
#: 画笔的六种颜色（名字 → 墨色）。是墨水不是主题色，不随主题走（2026-10-26 挪进 bll/widgets/viewer_text，网页版预览窗同一份）
PEN_COLORS = viewer_text.PEN_COLORS
#: 工具条上可以摆的几组
TOOL_GROUPS = ("pages", "rotate", "zoom", "pen", "fullscreen", "external", "close")
#: 预览窗缺省摆的（窗已经是最大化的，不摆「全屏查看」）
DIALOG_TOOLS = ("pages", "rotate", "zoom", "pen", "external", "close")
#: 画笔的线宽下限（场景单位），别除出一个 0
_MIN_PEN_SCENE = 0.05

#: 活着的渲染线程：窗被 `deleteLater` 掉时 Python 这边不能顺手把一条还在跑的 QThread 也删了
_WORKERS: set = set()


def _log(msg: str) -> None:
    print(f"[doc_viewer] {msg}", file=sys.stderr, flush=True)


def _alive(obj) -> bool:
    """这个 Qt 对象的 C++ 那一半还在不在（PySide6 / Win7 的 PySide2 两边都认）。"""
    if obj is None:
        return False
    try:
        import shiboken6 as shiboken
    except ImportError:
        try:
            import shiboken2 as shiboken
        except ImportError:
            return True
    try:
        return bool(shiboken.isValid(obj))
    except Exception:  # noqa: BLE001
        return False


def _prune_workers() -> None:
    for w in list(_WORKERS):
        if not _alive(w):
            _WORKERS.discard(w)


def _quitting() -> bool:
    try:
        from activity import brain_tasks

        return bool(brain_tasks.quitting())
    except Exception:  # noqa: BLE001
        return False


def size_to_screen(dialog, margin: int = 40) -> None:
    """窗的大小按所在屏幕的可用区减一点边（取不到屏幕就不动），再标成最大化——exec 时就是撑满的。"""
    screen = None
    try:
        screen = dialog.screen() if hasattr(dialog, "screen") else None
    except Exception:  # noqa: BLE001
        screen = None
    if screen is None:
        from PySide6.QtGui import QGuiApplication

        screen = QGuiApplication.primaryScreen()
    if screen is not None:
        avail = screen.availableGeometry()
        dialog.resize(max(480, avail.width() - margin), max(360, avail.height() - margin))
    dialog.setWindowState(Qt.WindowState.WindowMaximized)


# ====================================================================== 场景里的一页

class _PageItem(QGraphicsRectItem):
    """一页：矩形是页的边（纸白底、细边），子项依次是渲好的图（z0）、点亮的矩形（z1）、画笔（z2）。"""

    def __init__(self, index: int, width: float, height: float, *, paper: bool) -> None:
        super().__init__(0.0, 0.0, float(width), float(height))
        self.index = int(index)
        self.paper = bool(paper)
        self.render_scale = 0.0
        self.pix_item = None
        self.marks: list = []
        self.highlights: list = []
        self._live = None
        self._live_path = None
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemClipsChildrenToShape, True)
        if paper:
            self.setBrush(QBrush(QColor("#FFFFFF")))
            pen = QPen(token_color("border.main"))
            pen.setCosmetic(True)
            self.setPen(pen)
        else:
            self.setBrush(QBrush(Qt.BrushStyle.NoBrush))
            self.setPen(QPen(Qt.PenStyle.NoPen))
        self.setTransformOriginPoint(QPointF(float(width) / 2.0, float(height) / 2.0))

    # ---- 图

    def set_image(self, pixmap: QPixmap, render_scale: float) -> None:
        if self.pix_item is None:
            self.pix_item = QGraphicsPixmapItem(self)
            self.pix_item.setZValue(0)
            self.pix_item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.pix_item.setPixmap(pixmap)
        self.render_scale = float(render_scale)
        self.pix_item.setScale(1.0 / max(1e-9, float(render_scale)))

    def drop_image(self) -> None:
        if self.pix_item is not None:
            self.pix_item.setPixmap(QPixmap())
            self.pix_item.setParentItem(None)
            scene = self.pix_item.scene()
            if scene is not None:
                scene.removeItem(self.pix_item)
            self.pix_item = None
        self.render_scale = 0.0

    def has_image(self) -> bool:
        return self.pix_item is not None and not self.pix_item.pixmap().isNull()

    # ---- 点亮

    def add_highlight(self, rect: QRectF) -> None:
        box = QGraphicsRectItem(rect, self)
        color = token_color("state.warn")
        color.setAlpha(_HL_ALPHA)
        box.setBrush(QBrush(color))
        box.setPen(QPen(Qt.PenStyle.NoPen))
        box.setZValue(1)
        self.highlights.append(box)

    # ---- 画笔

    def begin_stroke(self, local: QPointF, color: QColor, width_scene: float) -> None:
        self.end_stroke()
        path = QPainterPath(local)
        path.lineTo(local)                           # 点一下也留一个点
        item = QGraphicsPathItem(path, self)
        pen = QPen(QColor(color))
        pen.setWidthF(max(_MIN_PEN_SCENE, float(width_scene)))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        pen.setCosmetic(False)
        item.setPen(pen)
        item.setZValue(2)
        self._live, self._live_path = item, path

    def extend_stroke(self, local: QPointF) -> None:
        if self._live is None:
            return
        self._live_path.lineTo(local)
        self._live.setPath(self._live_path)

    def end_stroke(self) -> None:
        if self._live is not None:
            self.marks.append(self._live)
        self._live, self._live_path = None, None

    def undo_mark(self) -> bool:
        if not self.marks:
            return False
        item = self.marks.pop()
        self._remove_child(item)
        return True

    def clear_marks(self) -> int:
        n = len(self.marks)
        for item in self.marks:
            self._remove_child(item)
        self.marks = []
        return n

    def _remove_child(self, item) -> None:
        item.setParentItem(None)
        scene = item.scene()
        if scene is not None:
            scene.removeItem(item)

    def set_turn(self, degrees: int) -> None:
        self.setRotation(float(int(degrees) % 360))


# ====================================================================== 视图

class DocView(QGraphicsView):
    """翻页 / 缩放 / 旋转 / 画笔的画布。`need_render(页下标, 比例)` 由外面接到渲染线程。"""

    #: 当前页变了（1 起算）
    page_changed = Signal(int)
    #: 这一页要按这个比例（每点几像素）渲一张图
    need_render = Signal(int, float)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self._pages: list = []
        self._zoom = 1.0
        self._fit_mode = None                         # "page" / "width" / None
        self._turn = 0
        self._pen_on = False
        self._pen_color = QColor(PEN_COLORS[0][1])
        self._pen_px = 3
        self._stroke_page = None
        self._renderable = False
        self._boost = 1.5
        self._max_px = 3000
        self._cache_n = 8
        self._asked: dict = {}
        self._pending_page = None
        self._last_page = 0
        self._dpr_floor = 1.0
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setBackgroundBrush(QBrush(token_color("bg.app")))
        self.setFrameShape(self.Shape.NoFrame)
        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(_RENDER_DEBOUNCE_MS)
        self._render_timer.timeout.connect(self._request_renders)

    # ------------------------------------------------------------ 装内容

    def set_render_params(self, boost: float, max_px: int, cache_n: int) -> None:
        self._boost = max(1.0, float(boost))
        self._max_px = max(200, int(max_px))
        self._cache_n = max(1, int(cache_n))

    def clear(self) -> None:
        self._stroke_page = None
        self._pages = []
        self._asked = {}
        self._pending_page = None
        self._scene.clear()
        self._scene.setSceneRect(QRectF())
        self.resetTransform()
        self._zoom = 1.0
        self._turn = 0
        self._renderable = False
        self._fit_mode = None
        self._last_page = 0

    def set_pixmap(self, pixmap: QPixmap) -> None:
        """一张图片：一页、局部坐标 = 像素，不经渲染线程。"""
        self.clear()
        if pixmap is None or pixmap.isNull():
            return
        item = _PageItem(0, pixmap.width(), pixmap.height(), paper=False)
        self._scene.addItem(item)
        item.set_image(pixmap, 1.0)
        item.render_scale = float("inf")             # 永远不要求重渲
        self._pages = [item]
        self._layout_pages()
        self._fit_mode = "page"
        self._apply_fit()

    def set_pages(self, sizes: list) -> None:
        """一份 PDF：按每页的尺寸（点）先摆出纸白的页，图由 `need_render` → `apply_render` 补上。"""
        self.clear()
        for i, (w, h) in enumerate(sizes):
            item = _PageItem(i, w, h, paper=True)
            self._scene.addItem(item)
            self._pages.append(item)
        self._renderable = True
        self._layout_pages()
        self.fit_width()
        self._schedule_render()

    def has_image(self) -> bool:
        return bool(self._pages)

    def pages(self) -> list:
        return list(self._pages)

    def page_count(self) -> int:
        return len(self._pages)

    # ------------------------------------------------------------ 排版

    def _layout_pages(self) -> None:
        y = 0.0
        widths = []
        for item in self._pages:
            item.set_turn(self._turn)
            item.setPos(0.0, 0.0)
            widths.append(item.sceneBoundingRect().width())
        max_w = max(widths) if widths else 0.0
        for item in self._pages:
            item.setPos(0.0, 0.0)
            br = item.sceneBoundingRect()
            item.setPos(-br.left() + (max_w - br.width()) / 2.0, y - br.top())
            y += br.height() + _PAGE_GAP
        total_h = max(0.0, y - _PAGE_GAP)
        self._scene.setSceneRect(QRectF(0.0, 0.0, max_w, total_h))

    def _fit_size(self) -> tuple:
        """fit 按「最宽的一页 × 最高的一页」算（多页时整份太长，按整份算就成了一条线）。"""
        if not self._pages:
            return 0.0, 0.0
        w = max(item.sceneBoundingRect().width() for item in self._pages)
        h = max(item.sceneBoundingRect().height() for item in self._pages)
        return w, h

    # ------------------------------------------------------------ 缩放

    def _set_zoom(self, target: float) -> None:
        """人缩放：夹在 [0.1, 8]，并解除粘着的 fit。"""
        if not self._pages:
            return
        target = max(_MIN_ZOOM, min(_MAX_ZOOM, float(target)))
        factor = target / self._zoom if self._zoom else 1.0
        if abs(factor - 1.0) < 1e-9:
            return
        self.scale(factor, factor)
        self._zoom = target
        self._fit_mode = None
        self._schedule_render()

    def zoom_by(self, factor: float) -> None:
        if not self._pages:
            return
        old = self.transformationAnchor()
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        try:
            self._set_zoom(self._zoom * float(factor))
        finally:
            self.setTransformationAnchor(old)

    def _zoom_under_mouse(self, factor: float) -> None:
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self._set_zoom(self._zoom * float(factor))

    def fit(self) -> None:
        """适应窗口（整页放得下），之后改窗口大小跟着重算。"""
        if not self._pages:
            return
        self._fit_mode = "page"
        self._apply_fit()

    def fit_width(self) -> None:
        if not self._pages:
            return
        self._fit_mode = "width"
        self._apply_fit()

    def _apply_fit(self) -> None:
        if not self._pages or not self._fit_mode:
            return
        w, h = self._fit_size()
        if w <= 0 or h <= 0:
            return
        size = self.maximumViewportSize()
        vw, vh = max(1, size.width()), max(1, size.height())
        if self._fit_mode == "page":
            scale = min((vw - 2) / w, (vh - 2) / h)
        else:
            total_h = self._scene.sceneRect().height()
            bar = self.verticalScrollBar().sizeHint().width() if total_h * ((vw - 2) / w) > vh else 0
            scale = (vw - 2 - bar) / w
        scale = max(1e-4, scale)
        old = self.transformationAnchor()
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        try:
            self.resetTransform()
            self.scale(scale, scale)
            self._zoom = scale
        finally:
            self.setTransformationAnchor(old)
        if self._pending_page is not None:
            page, self._pending_page = self._pending_page, None
            self.go_to_page(page)
        self._schedule_render()

    def reset_actual(self) -> None:
        """原始大小：图片 1 像素 = 1 像素；PDF 1 点 = 1 像素。"""
        if not self._pages:
            return
        old = self.transformationAnchor()
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        try:
            self.resetTransform()
            self._zoom = 1.0
            self._fit_mode = None
        finally:
            self.setTransformationAnchor(old)
        self._schedule_render()

    # ------------------------------------------------------------ 旋转

    def turn(self) -> int:
        return self._turn

    def rotate_by(self, degrees: int) -> None:
        if not self._pages:
            return
        self._turn = (self._turn + int(degrees)) % 360
        current = self.current_page()
        self._layout_pages()
        if self._fit_mode:
            self._apply_fit()
        if current:
            self.go_to_page(current)
        self._schedule_render()

    # ------------------------------------------------------------ 翻页

    def current_page(self) -> int:
        """1 起算；没有内容返回 0。按视口中线落在哪一页算。"""
        if not self._pages:
            return 0
        center = self.mapToScene(self.viewport().rect().center())
        best, best_d = 1, None
        for item in self._pages:
            br = item.sceneBoundingRect()
            if br.top() <= center.y() <= br.bottom():
                return item.index + 1
            d = min(abs(center.y() - br.top()), abs(center.y() - br.bottom()))
            if best_d is None or d < best_d:
                best, best_d = item.index + 1, d
        return best

    def go_to_page(self, page: int) -> None:
        """滚到第 `page` 页（1 起）的顶上。"""
        if not self._pages:
            self._pending_page = int(page) if page else None
            return
        page = max(1, min(len(self._pages), int(page or 1)))
        br = self._pages[page - 1].sceneBoundingRect()
        vh = self.viewport().height() / max(1e-9, self._zoom)
        self.centerOn(br.center().x(), br.top() + vh / 2.0)
        self._emit_page()
        self._schedule_render()

    def step_page(self, delta: int) -> None:
        if not self._pages:
            return
        self.go_to_page(self.current_page() + int(delta))

    def _emit_page(self) -> None:
        page = self.current_page()
        if page != self._last_page:
            self._last_page = page
            self.page_changed.emit(page)

    # ------------------------------------------------------------ 画笔

    def set_pen_mode(self, on: bool) -> None:
        self._pen_on = bool(on)
        self.setDragMode(QGraphicsView.DragMode.NoDrag if self._pen_on
                         else QGraphicsView.DragMode.ScrollHandDrag)
        self.viewport().setCursor(Qt.CursorShape.CrossCursor if self._pen_on else Qt.CursorShape.OpenHandCursor)

    def set_pen_color(self, color) -> None:
        self._pen_color = QColor(color)

    def set_pen_width_px(self, px: int) -> None:
        self._pen_px = max(1, int(px))

    def pen_width_scene(self) -> float:
        return max(_MIN_PEN_SCENE, self._pen_px / max(1e-9, self._zoom))

    def clear_marks(self) -> int:
        self._stroke_page = None
        return sum(item.clear_marks() for item in self._pages)

    def undo_mark(self) -> bool:
        if self._stroke_page is not None:
            self._stroke_page.end_stroke()
            self._stroke_page = None
        for item in reversed(self._pages):
            if item.undo_mark():
                return True
        return False

    def _page_at(self, scene_pt: QPointF):
        for item in self._pages:
            if item.contains(item.mapFromScene(scene_pt)):
                return item
        return None

    def begin_stroke_at(self, view_pt) -> bool:
        """在视口坐标 `view_pt` 处落笔。返回落没落在某一页上。"""
        scene_pt = self.mapToScene(view_pt)
        item = self._page_at(scene_pt)
        if item is None:
            return False
        item.begin_stroke(item.mapFromScene(scene_pt), self._pen_color, self.pen_width_scene())
        self._stroke_page = item
        return True

    def extend_stroke_at(self, view_pt) -> None:
        if self._stroke_page is None:
            return
        scene_pt = self.mapToScene(view_pt)
        self._stroke_page.extend_stroke(self._stroke_page.mapFromScene(scene_pt))

    def end_stroke(self) -> None:
        if self._stroke_page is not None:
            self._stroke_page.end_stroke()
            self._stroke_page = None

    # ------------------------------------------------------------ 点亮

    def add_highlights(self, page_index: int, rects: list) -> int:
        if not 0 <= int(page_index) < len(self._pages):
            return 0
        item = self._pages[int(page_index)]
        for x, y, w, h in rects:
            item.add_highlight(QRectF(float(x), float(y), max(0.5, float(w)), max(0.5, float(h))))
        return len(rects)

    # ------------------------------------------------------------ 渲染

    def _schedule_render(self) -> None:
        if self._renderable:
            self._render_timer.start()

    def _needed_scale(self, item) -> float:
        try:
            dpr = float(self.devicePixelRatioF())
        except Exception:  # noqa: BLE001
            dpr = 1.0
        want = self._zoom * max(1.0, dpr) * self._boost
        rect = item.rect()
        longest = max(rect.width(), rect.height(), 1.0)
        return max(0.05, min(want, self._max_px / longest))

    def visible_indexes(self, margin: int = 1) -> list:
        if not self._pages:
            return []
        area = self.mapToScene(self.viewport().rect()).boundingRect()
        seen = [item.index for item in self._pages if item.sceneBoundingRect().intersects(area)]
        if not seen:
            seen = [self.current_page() - 1]
        lo, hi = max(0, min(seen) - margin), min(len(self._pages) - 1, max(seen) + margin)
        return list(range(lo, hi + 1))

    def _request_renders(self) -> None:
        if not self._renderable or not self._pages:
            return
        for index in self.visible_indexes():
            item = self._pages[index]
            need = self._needed_scale(item)
            if item.render_scale * _RERENDER_RATIO >= need:
                continue
            if abs(self._asked.get(index, 0.0) - need) < 1e-9:
                continue
            self._asked[index] = need
            self.need_render.emit(index, need)

    def apply_render(self, index: int, scale: float, image: QImage) -> None:
        """渲染线程交回一页的图（界面线程上调）。只升不降：比手上那张还糙的不要。"""
        if not 0 <= int(index) < len(self._pages) or image is None or image.isNull():
            return
        item = self._pages[int(index)]
        if self._asked.get(int(index)) is not None and abs(self._asked[int(index)] - scale) < 1e-9:
            self._asked.pop(int(index), None)
        if item.render_scale >= float(scale):
            return
        item.set_image(QPixmap.fromImage(image), float(scale))
        self._evict()

    def _evict(self) -> None:
        with_image = [item for item in self._pages if item.has_image()]
        if len(with_image) <= self._cache_n:
            return
        keep = set(self.visible_indexes(margin=1))
        current = self.current_page() - 1
        far = sorted((item for item in with_image if item.index not in keep),
                     key=lambda item: -abs(item.index - current))
        for item in far:
            if len([i for i in self._pages if i.has_image()]) <= self._cache_n:
                break
            item.drop_image()

    def rendered_indexes(self) -> list:
        return [item.index for item in self._pages if item.has_image()]

    # ------------------------------------------------------------ 事件

    def wheelEvent(self, event) -> None:  # noqa: N802
        if not self._pages:
            return
        delta = event.angleDelta().y()
        if delta == 0:
            super().wheelEvent(event)
            return
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if ctrl or (len(self._pages) == 1 and not self._pen_on):
            self._zoom_under_mouse(_WHEEL_STEP if delta > 0 else 1.0 / _WHEEL_STEP)
            event.accept()
            return
        super().wheelEvent(event)
        self._emit_page()
        self._schedule_render()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self._pen_on and event.button() == Qt.MouseButton.LeftButton and self._pages:
            if self.begin_stroke_at(event.position().toPoint()):
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._stroke_page is not None:
            self.extend_stroke_at(event.position().toPoint())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._stroke_page is not None:
            self.extend_stroke_at(event.position().toPoint())
            self.end_stroke()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.matches(QKeySequence.StandardKey.Undo):
            self.undo_mark()
            event.accept()
            return
        super().keyPressEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self._fit_mode:
            self._apply_fit()
        else:
            self._schedule_render()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self._fit_mode:
            self._apply_fit()
        else:
            self._schedule_render()

    def scrollContentsBy(self, dx: int, dy: int) -> None:  # noqa: N802
        super().scrollContentsBy(dx, dy)
        self._emit_page()
        self._schedule_render()


# ====================================================================== 渲染线程

class _RenderWorker(QThread):
    """一份 PDF 的渲染 / 找字线程。界面线程只往队列里放活、收信号。"""

    #: (页下标, 比例, QImage)
    rendered = Signal(int, float, object)
    #: (页下标, 找的那串字, 几处, [(x, y, 宽, 高)…])
    found = Signal(int, str, int, object)
    #: 渲不出来 / 打不开的中文原因
    failed = Signal(str)

    def __init__(self, path: str, owner: QWidget) -> None:
        super().__init__(None)
        self._path = str(path)
        self._owner = weakref.ref(owner)
        self._queue = queue.PriorityQueue()
        self._seq = itertools.count()
        self._stop = threading.Event()
        self._wanted: dict = {}
        self._wlock = threading.Lock()
        self.setObjectName("docRenderWorker")
        _prune_workers()
        _WORKERS.add(self)
        self.finished.connect(self.deleteLater)

    # ---- 界面线程这边

    def request_render(self, index: int, scale: float) -> None:
        with self._wlock:
            self._wanted[int(index)] = float(scale)
        self._queue.put((1, next(self._seq), ("render", int(index), float(scale))))

    def request_find(self, index: int, needle: str) -> None:
        self._queue.put((0, next(self._seq), ("find", int(index), str(needle))))

    def stop(self) -> None:
        self._stop.set()
        self._queue.put((-1, next(self._seq), ("stop", 0, 0.0)))

    def _owner_gone(self) -> bool:
        owner = self._owner()
        return owner is None or not _alive(owner)

    # ---- 线程这边

    def run(self) -> None:  # noqa: C901 - 一条循环，分支都在眼前
        from bll.formats.pdf_render import PageRenderer

        renderer = PageRenderer(self._path)
        try:
            while not self._stop.is_set():
                try:
                    _prio, _n, job = self._queue.get(timeout=0.25)
                except queue.Empty:
                    if self._owner_gone() or _quitting():
                        break
                    continue
                kind, index, arg = job
                if kind == "stop":
                    break
                if self._owner_gone() or _quitting():
                    break
                if kind == "render":
                    with self._wlock:
                        if self._wanted.get(index) != arg:
                            continue
                    got = renderer.render(index, arg)
                    if got is None:
                        continue
                    data, width, height, stride = got
                    image = QImage(data, width, height, stride, QImage.Format.Format_RGB888).copy()
                    if not self._stop.is_set():
                        self.rendered.emit(index, float(arg), image)
                elif kind == "find":
                    matches, rects = renderer.find(index, arg)
                    if not self._stop.is_set():
                        self.found.emit(index, str(arg), int(matches), list(rects))
        except OSError as exc:
            self.failed.emit(errtext.said(exc))
        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
            _log(f"渲染线程出错 {self._path}: {exc!r}")
            self.failed.emit("这份 PDF 渲染不出来（文件可能损坏）。")
        finally:
            renderer.close()


# ====================================================================== 颜色圆片

class _ColorChip(QAbstractButton):
    """画笔颜色的一枚圆片（画出来的；名字就是颜色名）。"""

    def __init__(self, name: str, color: str, parent=None) -> None:
        super().__init__(parent)
        self.color = QColor(color)
        self.setCheckable(True)
        side = int(T.px(22))
        self.setFixedSize(side, side)
        self.setObjectName("docPenColor")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        name_tip(self, name)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.width(), self.height())

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            r = QRectF(self.rect()).adjusted(3.0, 3.0, -3.0, -3.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.color)
            painter.drawEllipse(r)
            if self.isChecked() or self.underMouse():
                ring = QPen(token_color("accent.primary" if self.isChecked() else "border.main"))
                ring.setWidthF(2.0)
                painter.setPen(ring)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0))
        finally:
            painter.end()


# ====================================================================== 带工具条的查看器

class DocViewer(QWidget):
    """工具条 + `DocView`。`tools` 选摆哪几组键（见 `TOOL_GROUPS`）。"""

    #: 「用系统程序打开」被点了（对话框接它，查看器自己不知道文件在哪）
    open_external_requested = Signal()
    #: 「关闭」被点了
    close_requested = Signal()
    #: 「全屏查看」被点了
    fullscreen_requested = Signal()
    #: 找字那一步跑完了（有要点亮的那一趟才发，一趟一次）。半屏预览窗不模态，调用方不能「exec 完再问」，
    #: 靠它把「点亮了几处」那半句交回去（2026-12-16）
    highlight_finished = Signal()

    def __init__(self, parent=None, *, tools=("pages", "rotate", "zoom", "pen"),
                 fullscreen: bool = False) -> None:
        super().__init__(parent)
        from bll.formats.pdf_render import preview_settings

        self._settings = preview_settings()
        self._pixmap = QPixmap()
        self._path = ""
        self._worker = None
        self._page_sizes: list = []
        self._first_render = False
        self._hl_needle = ""
        self._hl_pages: set = set()
        self._hl_pending: set = set()
        self.hits = 0
        tools = tuple(tools or ())
        if fullscreen and "fullscreen" not in tools:
            tools = tools + ("fullscreen",)
        self._tools = tools

        # 画布先建：工具条上第一枚颜色片勾上那一下就会往画布里写颜色
        self._view = DocView(self)
        self._view.set_render_params(self._settings["render_boost"], self._settings["max_render_px"],
                                     self._settings["page_cache"])
        self._view.set_pen_width_px(int(self._settings["pen_default_px"]))
        self._view.set_pen_color(QColor(PEN_COLORS[0][1]))
        self._view.page_changed.connect(self._on_page_changed)

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(T.px(4))

        bar = QHBoxLayout()
        bar.setSpacing(T.px(4))
        self._page_label = NoteLine("")
        self._page_label.setObjectName("docPageLabel")        # 「第 N / M 页」（数据）
        bar.addWidget(self._page_label)
        self._hint = QLabel("")
        self._hint.setObjectName("docHint")                   # 上一个动作的结果（打开时空）
        self._hint.setProperty("class", "infoText")
        self._hint.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        bar.addWidget(self._hint, 1)

        self._prev_btn = self._next_btn = None
        if "pages" in tools:
            self._prev_btn = IconButton("chevron-left", label="上一页")
            self._prev_btn.clicked.connect(self._prev_page)
            bar.addWidget(self._prev_btn)
            self._next_btn = IconButton("chevron-right", label="下一页")
            self._next_btn.clicked.connect(self._next_page)
            bar.addWidget(self._next_btn)
        if "rotate" in tools:
            left = IconButton("rotate-left", label="向左转 90 度")
            left.clicked.connect(self._rotate_left)
            bar.addWidget(left)
            right = IconButton("rotate-right", label="向右转 90 度")
            right.clicked.connect(self._rotate_right)
            bar.addWidget(right)
        if "zoom" in tools:
            zoom_in = IconButton("zoom-in", label="放大")
            zoom_in.clicked.connect(self._zoom_in)
            bar.addWidget(zoom_in)
            zoom_out = IconButton("zoom-out", label="缩小")
            zoom_out.clicked.connect(self._zoom_out)
            bar.addWidget(zoom_out)
            fit = IconButton("collapse", label="适应窗口")
            fit.clicked.connect(self._fit)
            bar.addWidget(fit)
            actual = IconButton("actual-size", label="原始大小")
            actual.clicked.connect(self._actual)
            bar.addWidget(actual)
        self._pen_btn = None
        self._pen_tools = None
        self._width_box = None
        self._chips = None
        if "pen" in tools:
            self._pen_btn = IconButton("edit", label="画笔")
            self._pen_btn.setCheckable(True)
            self._pen_btn.toggled.connect(self._on_pen_toggled)
            bar.addWidget(self._pen_btn)
            self._pen_tools = QWidget(self)
            row = QHBoxLayout(self._pen_tools)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(T.px(2))
            self._chips = QButtonGroup(self._pen_tools)
            self._chips.setExclusive(True)
            for i, (name, color) in enumerate(PEN_COLORS):
                chip = _ColorChip(name, color, self._pen_tools)
                self._chips.addButton(chip, i)
                chip.toggled.connect(self._on_chip_toggled)
                row.addWidget(chip)
                if i == 0:
                    chip.setChecked(True)
            self._width_box = QSpinBox(self._pen_tools)
            self._width_box.setRange(1, int(self._settings["pen_max_px"]))
            self._width_box.setValue(int(self._settings["pen_default_px"]))
            self._width_box.setFixedWidth(T.px(56))
            name_tip(self._width_box, "粗细")
            self._width_box.valueChanged.connect(self._on_pen_width)
            row.addWidget(self._width_box)
            clear = IconButton("trash", label="清除")
            clear.clicked.connect(self._clear_marks)
            row.addWidget(clear)
            self._pen_tools.hide()
            bar.addWidget(self._pen_tools)
        if "fullscreen" in tools:
            full = IconButton("expand", label="全屏查看")
            full.clicked.connect(self.fullscreen_requested)
            bar.addWidget(full)
        if "external" in tools:
            external = IconButton("open-external", label="用系统程序打开")
            external.clicked.connect(self.open_external_requested)
            bar.addWidget(external)
        if "close" in tools:
            close = IconButton("close", label="关闭")
            close.clicked.connect(self.close_requested)
            bar.addWidget(close)
        v.addLayout(bar)
        v.addWidget(self._view, stretch=1)
        wire_button_cursors(self)

    # ------------------------------------------------------------ 公开面

    def view(self) -> DocView:
        return self._view

    def settings(self) -> dict:
        return dict(self._settings)

    def path(self) -> str:
        return self._path

    def has_image(self) -> bool:
        return self._view.has_image()

    def page_count(self) -> int:
        return self._view.page_count()

    def current_page(self) -> int:
        return self._view.current_page()

    def pixmap(self) -> QPixmap:
        return self._pixmap

    def clear(self) -> None:
        self.shutdown()
        self._pixmap = QPixmap()
        self._path = ""
        self._page_sizes = []
        self._first_render = False
        self._reset_highlight("")
        self._view.clear()
        self._update_label()

    def set_pixmap(self, pixmap: QPixmap) -> None:
        """一张现成的图（图片预览、整理页的识别原图、Excel 里的图）。"""
        self.shutdown()
        self._pixmap = pixmap if pixmap is not None else QPixmap()
        self._path = ""
        self._page_sizes = []
        self._reset_highlight("")
        self._view.set_pixmap(self._pixmap)
        self._first_render = self._view.has_image()
        self._update_label()

    def set_image_path(self, path, *, rects=()) -> tuple:
        """从文件读一张图（按 EXIF 摆正）。返回 (成败, 中文说明)。
        `rects`：要点亮的几块 [(x, y, 宽, 高)]（摆正之后的像素，核对页图纸逐处比对那一条带的），只画在视图上。"""
        p = Path(str(path or ""))
        if not p.is_file():
            return False, f"文件已经不在了：{p}"
        reader = QImageReader(str(p))
        reader.setAutoTransform(True)
        image = reader.read()
        if image.isNull():
            return False, f"读不出 {p.name} 的图像内容（格式不支持或文件已损坏）。"
        self.set_pixmap(QPixmap.fromImage(image))
        self._path = str(p)
        if rects:
            self._view.add_highlights(0, list(rects))
        return True, f"已预览 {p.name}"

    def set_pdf(self, path, *, page=None, highlight: str = "", rects=()) -> tuple:
        """打开一份 PDF：先摆页、再在线程里渲；`highlight` 在目标页（没给就每一页）上找、找到就点亮。
        `rects`：在目标页（没给页就第一页）上直接点亮的几块 [(x, y, 宽, 高)]（点），不用找字。

        返回 (成败, 中文说明)。失败时视图是空的、说明里是原因。
        """
        from bll.formats import pdf_render

        self.clear()
        ok, why = pdf_render.available()
        if not ok:
            return False, why
        sizes, why = pdf_render.open_info(path)
        if not sizes:
            return False, why
        self._path = str(path)
        self._page_sizes = list(sizes)
        self._view.set_pages(self._page_sizes)
        target = int(page) if page is not None and 1 <= int(page) <= len(sizes) else None
        if rects:
            self._view.add_highlights((target or 1) - 1, list(rects))
        worker = _RenderWorker(self._path, self)
        worker.rendered.connect(self._on_rendered)
        worker.found.connect(self._on_found)
        worker.failed.connect(self._on_failed)
        self._view.need_render.connect(worker.request_render)
        self._worker = worker
        needle = str(highlight or "").strip()
        self._reset_highlight(needle)
        if needle:
            pages = [target - 1] if target else list(range(len(sizes)))
            self._hl_pages = set(pages)
            self._hl_pending = set(pages)
        worker.start()
        if needle:
            for index in pages:
                worker.request_find(index, needle)
        if target:
            self._view.go_to_page(target)
        self._update_label()
        self._view._schedule_render()               # noqa: SLF001 - 同一个模块
        return True, ""

    def highlight_done(self) -> bool:
        """找字那一步跑完没有（没要点亮也算跑完）。"""
        return not self._hl_pending

    def shutdown(self) -> None:
        """请渲染线程停下、等到停、关掉渲染器。可重复调。"""
        worker, self._worker = self._worker, None
        if worker is None:
            return
        try:
            self._view.need_render.disconnect(worker.request_render)
        except (RuntimeError, TypeError):
            pass
        try:
            worker.stop()
            if not worker.wait(5000):
                _log(f"渲染线程 5 秒没停下：{self._path}")
        except RuntimeError:
            pass
        _prune_workers()

    def wait_for_highlight(self, ms: int = 2000) -> int:
        """等找字跑完（同上）。返回点亮了几处。"""
        if self._hl_needle:
            self._spin(self.highlight_done, ms)
        return self.hits

    def _spin(self, pred, ms: int) -> bool:
        if pred():
            return True
        loop = QEventLoop()
        deadline = QTimer()
        deadline.setSingleShot(True)
        deadline.timeout.connect(loop.quit)
        poll = QTimer()
        poll.setInterval(15)

        def tick() -> None:
            if pred():
                loop.quit()

        poll.timeout.connect(tick)
        deadline.start(max(0, int(ms)))
        poll.start()
        try:
            loop.exec()
        finally:
            poll.stop()
            deadline.stop()
        return bool(pred())

    # ------------------------------------------------------------ 线程回来的

    def _stale(self) -> bool:
        """这一下是不是上一份文件的渲染线程排队回来的（2026-12-16 半屏预览窗换着看）：线程停了，
        它停之前发出的信号照样排在事件队列里，送到时眼前已经是另一份——页号对不上、同一串字还会点亮到新文件上。
        直接调（离屏用例）没有发信号的人，不算。"""
        sender = self.sender()
        return sender is not None and sender is not self._worker

    def _on_rendered(self, index: int, scale: float, image) -> None:
        if not isinstance(image, QImage) or self._stale():
            return
        self._view.apply_render(int(index), float(scale), image)
        if not self._first_render and self._view.rendered_indexes():
            self._first_render = True

    def _on_found(self, index: int, needle: str, matches: int, rects) -> None:
        if needle != self._hl_needle or self._stale():
            return
        was_pending = bool(self._hl_pending)
        self._hl_pending.discard(int(index))
        if matches:
            self.hits += int(matches)
            self._view.add_highlights(int(index), list(rects or []))
        if was_pending and not self._hl_pending:
            self.highlight_finished.emit()

    def _on_failed(self, why: str) -> None:
        if self._stale():
            return
        was_pending = bool(self._hl_pending)
        self._hl_pending = set()
        self._hint.setText(str(why or "这份 PDF 渲染不出来。"))
        if was_pending:
            self.highlight_finished.emit()

    def _reset_highlight(self, needle: str) -> None:
        self._hl_needle = needle
        self._hl_pages = set()
        self._hl_pending = set()
        self.hits = 0

    # ------------------------------------------------------------ 工具条

    def _update_label(self) -> None:
        n = self._view.page_count()
        if n > 1 or (n == 1 and self._page_sizes):
            self._page_label.setText(viewer_text.page_label(self._view.current_page(), n))
        else:
            self._page_label.setText("")
        if self._prev_btn is not None:
            multi = n > 1
            self._prev_btn.setVisible(multi)
            self._next_btn.setVisible(multi)

    def _on_page_changed(self, _page: int) -> None:
        self._update_label()

    def _prev_page(self) -> None:
        self._view.step_page(-1)
        self._update_label()

    def _next_page(self) -> None:
        self._view.step_page(1)
        self._update_label()

    def step_page(self, delta: int) -> None:
        self._view.step_page(int(delta))
        self._update_label()

    def _rotate_left(self) -> None:
        self._view.rotate_by(-90)

    def _rotate_right(self) -> None:
        self._view.rotate_by(90)

    def _zoom_in(self) -> None:
        self._view.zoom_by(_ZOOM_STEP)

    def _zoom_out(self) -> None:
        self._view.zoom_by(1.0 / _ZOOM_STEP)

    def _fit(self) -> None:
        self._view.fit()

    def _actual(self) -> None:
        self._view.reset_actual()

    def _on_pen_toggled(self, on: bool) -> None:
        self._view.set_pen_mode(bool(on))
        if self._pen_tools is not None:
            self._pen_tools.setVisible(bool(on))

    def _on_chip_toggled(self, on: bool) -> None:
        if not on or self._chips is None:
            return
        chip = self._chips.checkedButton()
        if chip is not None:
            self._view.set_pen_color(chip.color)

    def _on_pen_width(self, value: int) -> None:
        self._view.set_pen_width_px(int(value))

    def _clear_marks(self) -> None:
        self._view.clear_marks()

    def closeEvent(self, event) -> None:  # noqa: N802
        self.shutdown()
        super().closeEvent(event)


# ====================================================================== 对话框

class DocPreviewDialog(QDialog):
    """「预览：<名字>」那扇窗：最大化、一个 `DocViewer`、翻页键盘。用完 `done()` 会把渲染线程收掉。"""

    def __init__(self, parent=None, *, title: str = "预览", tools=DIALOG_TOOLS) -> None:
        super().__init__(parent)
        self.setObjectName("docPreviewDialog")
        self.setWindowTitle(title or "预览")
        self._path = ""
        self._closed = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(T.px(6), T.px(6), T.px(6), T.px(6))
        lay.setSpacing(T.px(4))
        self.viewer = DocViewer(self, tools=tools)
        self.viewer.open_external_requested.connect(self._open_external)
        self.viewer.close_requested.connect(self.accept)
        lay.addWidget(self.viewer, stretch=1)
        size_to_screen(self)
        wire_button_cursors(self)

    # ---- 装内容

    def show_pixmap(self, pixmap: QPixmap, *, path: str = "") -> None:
        self.viewer.set_pixmap(pixmap)
        self._path = str(path or "")

    def show_image(self, path, *, rects=()) -> tuple:
        ok, said = self.viewer.set_image_path(path, rects=rects)
        self._path = str(path) if ok else ""
        if not ok:
            self.viewer._hint.setText(said)                 # noqa: SLF001 - 同一个模块
        return ok, said

    def show_pdf(self, path, *, page=None, highlight: str = "", rects=()) -> tuple:
        ok, said = self.viewer.set_pdf(path, page=page, highlight=highlight, rects=rects)
        self._path = str(path) if ok else ""
        if not ok:
            self.viewer._hint.setText(said)                 # noqa: SLF001 - 同一个模块
        return ok, said

    def path(self) -> str:
        return self._path

    def page_count(self) -> int:
        return self.viewer.page_count()

    def current_page(self) -> int:
        return self.viewer.current_page()

    def wait_for_highlight(self, ms: int = 2000) -> int:
        return self.viewer.wait_for_highlight(ms)

    def shutdown(self) -> None:
        self.viewer.shutdown()

    # ---- 动作

    def _open_external(self) -> None:
        from bll.files_open import open_file

        if not self._path:
            self.viewer._hint.setText("这张图不是一个文件，没有能交给系统程序的东西。")  # noqa: SLF001
            return
        _ok, said = open_file(self._path)
        self.viewer._hint.setText(said)                     # noqa: SLF001 - 同一个模块

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_PageDown, Qt.Key.Key_Right):
            self.viewer.step_page(1)
        elif event.key() in (Qt.Key.Key_PageUp, Qt.Key.Key_Left):
            self.viewer.step_page(-1)
        else:
            super().keyPressEvent(event)

    def done(self, result: int) -> None:
        self.viewer.shutdown()
        super().done(result)

    def closeEvent(self, event) -> None:  # noqa: N802
        self.viewer.shutdown()
        super().closeEvent(event)
