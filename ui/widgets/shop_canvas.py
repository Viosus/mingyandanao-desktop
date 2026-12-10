"""车间草稿本的画布：任务单页与图纸页上点格子打勾、手写，勾与笔迹按工序分图层（2026-12-02）。

定位
----
`ShopCanvas(QGraphicsView)` 只管显示与输入：不碰库、不发网络、不起线程。外面（`shop_sheet_window.ShopSheetWindow`）
把一版清单拆开喂给它——页（`set_pages`）、页图（`set_page_image`）、行与工序（`set_rows`）、别的设备写的标注
（`apply_marks`）、自己那几条的对账结果（`settle`）；它把人在页上点的、写的变成一条条操作发出去（`ops_made`）。

口径
----
- **两端画出来一个样**：平板端是另一个仓库的 Flutter App。笔迹的量化、抽稀、简化、断笔与勾的字形都在
  `bll/shop/ink.py`（纯函数），这里只调它，不另写一份；笔迹的点先 `ink.prepare` 再 `ink.clamp_to_page`
  （服务端存之前做的也是这一下，写出页边的那一截两边贴着同一条边）。
- **坐标**：一页一个矩形项，局部坐标就是页的点（1/72 英寸，原点左上）；页图按「页宽点 / 图宽像素」缩上去，
  怎么缩放、贴没贴页图都不动笔迹的坐标。操作里存的是分点（点 × 10）。
- **状态与图形分开**：服务端认了的（`_base_*`）与自己刚写、还没回话的（`_pending`）是数据；页上画成什么样由
  `_sync_tick` / `_sync_stroke` 照这两份现对。换一版清单（`set_pages` / `set_rows`）只重画，标注一条不丢；
  勾按「行键 + 工序」接上、版面没动的页上的手写留着。没回话的那几条画得淡一档。
- **图层**：每页每个图层一个容器项，显隐只动容器；勾与橡皮只认当前图层，当前图层不可写、不可见或这张单锁着时，
  勾 / 笔 / 橡皮一条操作都不产生（那时拖动就是平移）。
- **页图按需读**：一张页图几兆到几十兆位图，只给视口附近的几页读进来，离远了就放掉（`_IMAGE_KEEP`）。
- 图形项一律存进字典（页键 / cid →  项），不从场景里回取：Win7 那套 PySide2 上从临时对象取子对象会失效。
- **转页只转看的样子**（2026-12-07 用户：「查看窗加一颗「转页」」——扫描图纸常是横着扫进来的）：`rotate_page` 给一页
  的矩形项加 90° 的倍数的旋转，页图、勾、笔迹都是它的子项跟着转；页里的坐标一个不变，存的操作照旧是原页的点。
  视口坐标换页里的点一律 `mapFromScene`，页的「看上去」的宽高与左上角记在 `_page_origin` / `_vis_size`，
  别再拿 `item.pos()` / `rect()` 当看上去的位置。转了几下按页键记在这一扇窗里（换一张任务单不忘，关窗就没了）。

工具
----
`hand`（缺省）拖动平移；`tick` 点一行 = 对当前图层那一格取反（点在这一行的任何地方都算，拖动照样平移）；
`pen` 按住写一笔；`eraser` 点到（或拖过）当前图层的一笔就整笔擦掉。`hand` / `tick` 下点「图」那一格发
`drawing_requested`。任何工具下 Ctrl + 滚轮缩放、滚轮滚动。
"""

from __future__ import annotations

import math
import re

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsView,
)

from bll.shop import config as shop_config
from bll.shop import ink, model, text
from ui.widgets.line_icons import token_color

TOOL_HAND = "hand"
TOOL_TICK = "tick"
TOOL_PEN = "pen"
TOOL_ERASER = "eraser"
TOOLS = (TOOL_HAND, TOOL_TICK, TOOL_PEN, TOOL_ERASER)

#: 这一页的图读不出来（文件坏了、不是图）时说的那一句
IMAGE_BROKEN = "这一页的图读不出来。"

_MIN_ZOOM = 0.1
_MAX_ZOOM = 8.0
_WHEEL_STEP = 1.2
#: 页与页之间留多宽（点）
_PAGE_GAP = 14.0
#: 按下到松开挪了不超过这么多像素算「点了一下」
_CLICK_SLOP_PX = 4.0
#: 橡皮离一笔多近算擦到（像素；再加上那一笔自己的半个线宽）
_ERASE_SLOP_PX = 6.0
#: 还没回话的那几条画得淡一档
_PENDING_OPACITY = 0.55
#: 同时留着几页的页图
_IMAGE_KEEP = 6
#: 滚动 / 缩放之后多久再决定读哪几页的图（毫秒）
_IMAGE_DEBOUNCE_MS = 60
_ROW_LIGHT_ALPHA = 46
_ROW_CHANGED_ALPHA = 52
_Z_IMAGE = 0
_Z_CHANGED = 1
_Z_LIGHT = 2
_Z_DWG = 3
_Z_LAYER = 10
#: 对上了图纸的「图」格：淡底的透明度
_DWG_FILL_ALPHA = 40
_Z_LIVE = 1000

_HEX_RE = re.compile(r"#[0-9A-F]{6}\Z")
_TICK_OPS = (ink.OP_TICK, ink.OP_UNTICK)


def _fallback_ink() -> str:
    """清单里没给颜色的图层用哪一色（就是「排单」那一层的缺省色）。"""
    return str(shop_config.DEFAULTS["layers"]["planner_color"])


def _hex(value) -> str:
    """`#RRGGBB`（大写）；不是这个样子回空串。"""
    got = str(value or "").strip().upper()
    return got if _HEX_RE.match(got) else ""


def _cell_rect(value):
    """清单里的一格 `[x0, y0, x1, y1]`（点）→ QRectF；写坏了回 None。"""
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        x0, y0, x1, y1 = [float(v) for v in value]
    except (TypeError, ValueError):
        return None
    if not (x1 > x0 and y1 > y0):
        return None
    return QRectF(x0, y0, x1 - x0, y1 - y0)


def _good_pts(pts) -> list:
    """一笔的点（扁平的整数分点）：不成对、不是数的回空。"""
    if not isinstance(pts, (list, tuple)) or len(pts) < 2 or len(pts) % 2:
        return []
    out = []
    for value in pts:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return []
        out.append(float(value))
    return out


def _polyline_distance(pts, x: float, y: float) -> float:
    """点 (x, y) 到折线 `pts`（同一种单位、扁平）的最近距离。"""
    n = len(pts) // 2
    if n == 0:
        return float("inf")
    best = float("inf")
    for i in range(max(1, n - 1)):
        ax, ay = pts[2 * i], pts[2 * i + 1]
        j = min(i + 1, n - 1)
        bx, by = pts[2 * j], pts[2 * j + 1]
        dx, dy = bx - ax, by - ay
        if dx == 0 and dy == 0:
            d2 = (x - ax) ** 2 + (y - ay) ** 2
        else:
            t = ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)
            t = 0.0 if t < 0 else (1.0 if t > 1 else t)
            d2 = (x - (ax + t * dx)) ** 2 + (y - (ay + t * dy)) ** 2
        best = min(best, d2)
    return math.sqrt(best)


def _ink_item(pts, width_dp, color: str, parent):
    """一条折线（分点）画成一个图形项：圆头圆角、线宽 `width_dp / 10` 点；只有一个点（或几个点叠在一处）
    画直径等于线宽的实心圆。点写坏了回 None。"""
    pts = _good_pts(pts)
    if not pts:
        return None
    scale = float(ink.SCALE)
    width = max(0.05, float(width_dp or 0) / scale)
    ink_color = QColor(_hex(color) or _fallback_ink())
    xs = [v / scale for v in pts[0::2]]
    ys = [v / scale for v in pts[1::2]]
    if all(abs(x - xs[0]) < 1e-9 and abs(y - ys[0]) < 1e-9 for x, y in zip(xs, ys)):
        item = QGraphicsEllipseItem(xs[0] - width / 2.0, ys[0] - width / 2.0, width, width, parent)
        item.setPen(QPen(Qt.PenStyle.NoPen))
        item.setBrush(QBrush(ink_color))
        return item
    path = QPainterPath(QPointF(xs[0], ys[0]))
    for x, y in zip(xs[1:], ys[1:]):
        path.lineTo(QPointF(x, y))
    item = QGraphicsPathItem(path, parent)
    pen = QPen(ink_color)
    pen.setWidthF(width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    pen.setCosmetic(False)
    item.setPen(pen)
    item.setBrush(QBrush(Qt.BrushStyle.NoBrush))
    return item


class ShopCanvas(QGraphicsView):
    """任务单页与图纸页的画布。公开方法都是外面那扇窗在调；信号见下。"""

    #: 人刚写下的一条或几条操作（`bll/shop/ink.py` 的格式，带 cid），外面拿去提交
    ops_made = Signal(list)
    #: 点了某一行「图」那一格：这一行对上的第一张图纸页的页键
    drawing_requested = Signal(str)
    #: 一句结果（被服务端退回的原因、勾上了哪一行、页图读不出来）
    said = Signal(str)
    #: 视口正中换到了另一页（页键）
    page_changed = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("shopCanvas")
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)

        # ---- 页
        self._pages: list = []             # [{"key", "sha", "w", "h", "title"}]，照先后
        self._page_index: dict = {}        # 页键 → 第几页
        self._page_items: dict = {}        # 页键 → 页的矩形项
        self._pix_items: dict = {}         # 页键 → 贴在页上的页图项（只有读进来的那几页）
        self._image_paths: dict = {}       # 页图的 sha → 本机路径
        self._bad_images: set = set()      # 读不出来的 sha（不再每次滚动都读一遍）
        self._turns: dict = {}             # 页键 → 转了几个 90°（只是看的样子；换一张任务单不忘）
        self._page_origin: dict = {}       # 页键 → 这一页看上去的左上角（场景坐标）

        # ---- 行与图层
        self._rows: dict = {}              # 行键 → 清单里那一行
        self._rows_on: dict = {}           # 第几页 → [行…]
        self._layers: list = []            # 图层名，照工艺流程的先后（最后是「排单」）
        self._layer_colors: dict = {}      # 图层名 → #RRGGBB
        self._layer_visible: dict = {}     # 图层名 → 显不显（没记过 = 显）
        self._layer_items: dict = {}       # (页键, 图层名) → 容器项
        self._active = ""                  # 当前写哪一层（空 = 只看）
        self._writable: set = set()
        self._locked = False

        # ---- 标注：数据
        self._seen: set = set()            # 服务端认过的 cid（重来的不再画）
        self._base_ticks: dict = {}        # (行键, 图层) → (序号, 勾着没有)
        self._base_strokes: dict = {}      # cid → 那一笔
        self._base_erased: dict = {}       # 被擦那一笔的 cid → {在哪一层擦的…}
        self._pending: dict = {}           # cid → 自己刚写、还没回话的那一条（照先后）
        self._undo: list = []              # 自己这一次打开以来写的勾与笔迹：一次动作一组

        # ---- 标注：图形
        self._tick_items: dict = {}        # (行键, 图层) → 勾
        self._stroke_items: dict = {}      # cid → 笔迹
        self._changed: list = []           # 改过的行键
        self._changed_items: dict = {}     # 行键 → 垫着的那一层警示淡色
        self._lit = ""                     # 点亮的行键
        self._lit_item = None
        self._dwg_items: dict = {}         # 行键 → 「图」格上的记号（这一行对上了图纸才有）

        # ---- 工具与笔
        self._tool = TOOL_HAND
        self._pen_color = ""               # 空 = 跟着当前图层的颜色
        self._pen_width = int(ink.PEN_WIDTHS[1])
        self._max_points = int(shop_config.DEFAULTS["marks"]["max_points"])
        self._live = None                  # 正在写的那一笔：{"key", "points", "path", "item"}
        self._erasing = False
        self._press = None                 # 这一下按在视口的哪儿（判是不是「点了一下」）

        # ---- 视图
        self._zoom = 1.0
        self._fit = True                   # 粘着「适应宽度」：改窗口大小跟着重算，人一缩放就解除
        self._fit_page = ""                # 按哪一页的宽度适应
        self._last_page = ""
        self._jumping = False

        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self.setBackgroundBrush(QBrush(token_color("bg.app")))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self._image_timer = QTimer(self)
        self._image_timer.setSingleShot(True)
        self._image_timer.setInterval(_IMAGE_DEBOUNCE_MS)
        self._image_timer.timeout.connect(self._sync_images)

    # ================================================================ 装内容

    def clear(self) -> None:
        """换了一张任务单：页、行、标注、撤销、页图全忘掉。"""
        self._seen = set()
        self._base_ticks = {}
        self._base_strokes = {}
        self._base_erased = {}
        self._pending = {}
        self._undo = []
        self._image_paths = {}
        self._bad_images = set()
        self._rows = {}
        self._rows_on = {}
        self._layers = []
        self._layer_colors = {}
        self._layer_visible = {}
        self._changed = []
        self._lit = ""
        self._active = ""
        self._writable = set()
        self._locked = False
        self._fit = True
        self._fit_page = ""
        self.set_pages([])
        self._sync_mode()

    def set_pages(self, pages) -> None:
        """摆页：`[{"key", "sha", "w", "h", "title"}]`，任务单页在前、图纸页在后，竖着排。页图没到之前是空白页。
        标注照手上的数据重画；原来停在哪一页、页还在就停回去。"""
        anchor = self._top_anchor()
        self._forget_items()
        self._scene.clear()
        self._pages = []
        self._page_index = {}
        for raw in pages or ():
            if not isinstance(raw, dict):
                continue
            key = str(raw.get("key") or "")
            try:
                width, height = float(raw.get("w") or 0), float(raw.get("h") or 0)
            except (TypeError, ValueError):
                continue
            if not key or key in self._page_index or width <= 0 or height <= 0:
                continue
            self._page_index[key] = len(self._pages)
            self._pages.append({"key": key, "sha": str(raw.get("sha") or ""), "w": width, "h": height,
                                "title": str(raw.get("title") or "")})
            item = QGraphicsRectItem(0.0, 0.0, width, height)
            item.setBrush(QBrush(QColor("#FFFFFF")))
            pen = QPen(token_color("border.main"))
            pen.setCosmetic(True)
            item.setPen(pen)
            item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemClipsChildrenToShape, True)
            item.setRotation(90.0 * (self._turns.get(key, 0) % 4))
            self._scene.addItem(item)
            self._page_items[key] = item
        self._layout_pages()
        self._index_rows()
        self._render_marks()
        if self._fit_page not in self._page_items:
            self._fit_page = self._pages[0]["key"] if self._pages else ""
        if anchor is not None and anchor[0] not in self._page_items:
            anchor = None
        if self._fit:
            self._apply_fit(anchor if anchor is not None else ("", 0.0))
        else:
            self._restore_top(anchor)
        if self._last_page not in self._page_items:
            first = self._pages[0]["key"] if self._pages else ""
            self._last_page = anchor[0] if anchor is not None else first
        self._sync_images()

    def set_page_image(self, sha, path) -> None:
        """这张页图到了：贴到用这个 sha 的页上（离视口远的页等滚到跟前再读）。"""
        sha, path = str(sha or ""), str(path or "")
        if not sha or not path:
            return
        self._image_paths[sha] = path
        self._bad_images.discard(sha)
        self._sync_images()

    def set_rows(self, rows, flow) -> None:
        """清单的 `rows`（这一行在第几页由 `page` 下标定）与 `flow`（`[{"name", "color"}]`，图层的先后与颜色）。"""
        self._rows = {}
        for row in rows or ():
            if isinstance(row, dict) and str(row.get("key") or ""):
                self._rows[str(row.get("key"))] = row
        self._layers = []
        self._layer_colors = {}
        for step in flow or ():
            if not isinstance(step, dict):
                continue
            name = str(step.get("name") or "")
            if name and name not in self._layer_colors:
                self._layers.append(name)
                self._layer_colors[name] = _hex(step.get("color")) or _fallback_ink()
        self._index_rows()
        self._drop_mark_items()
        self._render_marks()

    def set_limits(self, max_points) -> None:
        """一笔最多多少个点（超了断成几笔）。"""
        try:
            self._max_points = max(2, int(max_points))
        except (TypeError, ValueError):
            pass

    # ================================================================ 图层与工具

    def set_layer_visible(self, name, visible) -> None:
        name = str(name or "")
        self._layer_visible[name] = bool(visible)
        for (_page, layer), item in self._layer_items.items():
            if layer == name:
                item.setVisible(bool(visible))
        self._sync_mode()

    def set_active_layer(self, name) -> None:
        """当前写哪一层；空 = 只看。"""
        self._active = str(name or "")
        self._sync_mode()

    def set_writable(self, names) -> None:
        self._writable = {str(n) for n in (names or ()) if str(n)}
        self._sync_mode()

    def set_locked(self, locked) -> None:
        """这张单现在能不能写（撤回了、走完流程了、换了版本还没重取时锁上）。"""
        self._locked = bool(locked)
        if self._locked:
            self._cancel_live()
        self._sync_mode()

    def set_tool(self, name) -> None:
        self._tool = name if name in TOOLS else TOOL_HAND
        self._cancel_live()
        self._sync_mode()

    def set_pen(self, color, width_dp) -> None:
        """笔的颜色（`#RRGGBB`；空 = 跟着当前图层的颜色）与线宽（分点，`ink.PEN_WIDTHS` 那三档）。"""
        self._pen_color = _hex(color)
        try:
            width = int(width_dp)
        except (TypeError, ValueError):
            width = int(ink.PEN_WIDTHS[1])
        self._pen_width = min(max(width, ink.W_MIN), ink.W_MAX)

    def _can_write(self) -> bool:
        return bool(not self._locked and self._active and self._active in self._writable
                    and self._layer_visible.get(self._active, True))

    def _tool_now(self) -> str:
        """眼下真起作用的工具：写不了的时候勾、笔、橡皮都退成平移。"""
        if self._tool != TOOL_HAND and not self._can_write():
            return TOOL_HAND
        return self._tool

    def _sync_mode(self) -> None:
        tool = self._tool_now()
        if tool in (TOOL_PEN, TOOL_ERASER):
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        else:
            self._cancel_live()
            self._erasing = False
            if self.dragMode() != QGraphicsView.DragMode.ScrollHandDrag:
                self.viewport().unsetCursor()
                self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)

    # ================================================================ 标注：进来的与对账

    def apply_marks(self, marks) -> None:
        """服务端来的一批标注（带 `seq`）：按 cid 去重，照序号画上。自己那几条的回声先到，就当它认了。"""
        ticks, strokes = set(), set()
        batch = [m for m in (marks or ()) if isinstance(m, dict)]
        for mark in sorted(batch, key=lambda m: int(m.get("seq") or 0)):
            cid = str(mark.get("cid") or "")
            if not cid or cid in self._seen:
                continue
            self._seen.add(cid)
            self._pending.pop(cid, None)
            self._absorb(mark, int(mark.get("seq") or 0), ticks, strokes)
        self._sync_touched(ticks, strokes)

    def settle(self, results) -> None:
        """自己刚写的那几条，服务端逐条回话了：`rejected` 的撤掉并说原因，`ok / dup / noop` 的留着。"""
        ticks, strokes = set(), set()
        saids = []
        for res in results or ():
            if not isinstance(res, dict):
                continue
            cid = str(res.get("cid") or "")
            op = self._pending.pop(cid, None)
            if op is None:
                continue
            status = str(res.get("status") or "")
            why = str(res.get("said") or "")
            kind = op.get("op")
            self._touch(op, ticks, strokes)
            if status == "rejected":
                self._forget_undo(cid)
                if kind == ink.OP_ERASE and not self._stroke_known(str(op.get("target") or "")):
                    why = ""                     # 要擦的那一笔自己就没写成，原因那一笔已经说过了
                if why:
                    saids.append(why)
                continue
            self._seen.add(cid)
            if status == "noop":
                # 服务端那边本来就是这个样子（别的设备先做了）：照它的，不等那一条增量来了才不闪
                self._forget_undo(cid)
                if kind in _TICK_OPS:
                    key = (str(op.get("row") or ""), str(op.get("layer") or ""))
                    seq = self._base_ticks.get(key, (0, False))[0]
                    self._base_ticks[key] = (seq, kind == ink.OP_TICK)
                elif kind == ink.OP_ERASE:
                    self._base_erased.setdefault(str(op.get("target") or ""), set()).add(str(op.get("layer") or ""))
                if why:
                    saids.append(why)
                continue
            self._absorb(op, int(res.get("seq") or 0), ticks, strokes)
            if status == "ok" and kind in _TICK_OPS:
                shape = text.TICKED if kind == ink.OP_TICK else text.UNTICKED
                saids.append(shape.format(seq=self._row_seq(str(op.get("row") or "")), layer=str(op.get("layer") or "")))
        self._sync_touched(ticks, strokes)
        for line in saids:
            self.said.emit(line)

    def _absorb(self, op: dict, seq: int, ticks: set, strokes: set) -> None:
        """一条服务端认了的操作并进数据。勾：同一个 (行, 图层) 上序号大的说了算。"""
        kind = op.get("op")
        layer = str(op.get("layer") or "")
        if kind in _TICK_OPS:
            key = (str(op.get("row") or ""), layer)
            old = self._base_ticks.get(key)
            if old is None or seq >= old[0]:
                self._base_ticks[key] = (seq, kind == ink.OP_TICK)
            ticks.add(key)
        elif kind == ink.OP_STROKE:
            cid = str(op.get("cid") or "")
            self._base_strokes[cid] = dict(op)
            strokes.add(cid)
        elif kind == ink.OP_ERASE:
            target = str(op.get("target") or "")
            self._base_erased.setdefault(target, set()).add(layer)
            strokes.add(target)

    def _touch(self, op: dict, ticks: set, strokes: set) -> None:
        kind = op.get("op")
        if kind in _TICK_OPS:
            ticks.add((str(op.get("row") or ""), str(op.get("layer") or "")))
        elif kind == ink.OP_STROKE:
            strokes.add(str(op.get("cid") or ""))
        elif kind == ink.OP_ERASE:
            strokes.add(str(op.get("target") or ""))

    def _sync_touched(self, ticks, strokes) -> None:
        for key in ticks:
            self._sync_tick(key)
        for cid in strokes:
            self._sync_stroke(cid)

    def _stroke_known(self, cid: str) -> bool:
        if cid in self._base_strokes:
            return True
        op = self._pending.get(cid)
        return op is not None and op.get("op") == ink.OP_STROKE

    def _forget_undo(self, cid: str) -> None:
        kept = []
        for group in self._undo:
            group = [op for op in group if op.get("cid") != cid]
            if group:
                kept.append(group)
        self._undo = kept

    # ================================================================ 标注：现在该画成什么样

    def _tick_wanted(self, key) -> tuple:
        """这一格现在勾着没有、是不是还没回话：(勾着, 没回话)。"""
        on = self._base_ticks.get(key, (0, False))[1]
        waiting = False
        for op in self._pending.values():
            if op.get("op") in _TICK_OPS and (op.get("row"), op.get("layer")) == key:
                on = op.get("op") == ink.OP_TICK
                waiting = True
        return on, waiting

    def _stroke_wanted(self, cid: str) -> tuple:
        """这一笔现在还在不在、是不是还没回话：(那一笔 | None, 没回话)。擦与被擦的要在同一层。"""
        op = self._base_strokes.get(cid)
        waiting = False
        if op is None:
            op = self._pending.get(cid)
            if op is None or op.get("op") != ink.OP_STROKE:
                return None, False
            waiting = True
        layer = str(op.get("layer") or "")
        if layer in self._base_erased.get(cid, ()):
            return None, False
        for other in self._pending.values():
            if other.get("op") == ink.OP_ERASE and other.get("target") == cid and other.get("layer") == layer:
                return None, False
        return op, waiting

    def _cell_of(self, row_key: str, layer: str):
        """这一行这道工序的勾单格：(页键, QRectF)；没有这一行、这一页、这一格回 None。"""
        row = self._rows.get(row_key)
        if row is None:
            return None
        cells = row.get("cells")
        rect = _cell_rect(cells.get(layer)) if isinstance(cells, dict) else None
        page = self._row_page(row)
        if rect is None or page is None:
            return None
        return page, rect

    def _row_page(self, row: dict):
        try:
            index = int(row.get("page") or 0)
        except (TypeError, ValueError):
            return None
        if not 0 <= index < len(self._pages):
            return None
        return self._pages[index]["key"]

    def _row_seq(self, row_key: str) -> str:
        """这一行是第几行（订序；清单里没写就照它在清单里的先后数）。"""
        row = self._rows.get(row_key) or {}
        said = model.num_text(row.get("seq"))
        if said:
            return said
        keys = list(self._rows)
        return str(keys.index(row_key) + 1) if row_key in keys else ""

    def _layer_color(self, layer: str) -> str:
        return self._layer_colors.get(layer) or _fallback_ink()

    def _layer_item(self, page_key: str, layer: str):
        """这一页这个图层的容器项（头一回用到时建）。"""
        key = (page_key, layer)
        item = self._layer_items.get(key)
        if item is not None:
            return item
        page = self._page_items.get(page_key)
        if page is None:
            return None
        rect = page.rect()
        item = QGraphicsRectItem(0.0, 0.0, rect.width(), rect.height(), page)
        item.setPen(QPen(Qt.PenStyle.NoPen))
        item.setBrush(QBrush(Qt.BrushStyle.NoBrush))
        index = self._layers.index(layer) if layer in self._layers else len(self._layers)
        item.setZValue(_Z_LAYER + index)
        item.setVisible(self._layer_visible.get(layer, True))
        self._layer_items[key] = item
        return item

    def _sync_tick(self, key) -> None:
        row_key, layer = key
        on, waiting = self._tick_wanted(key)
        item = self._tick_items.get(key)
        place = self._cell_of(row_key, layer) if on else None
        if place is None:
            if item is not None:
                self._drop(item)
                del self._tick_items[key]
            return
        if item is None:
            page_key, rect = place
            parent = self._layer_item(page_key, layer)
            if parent is None:
                return
            cell = [rect.left(), rect.top(), rect.right(), rect.bottom()]
            item = _ink_item(ink.tick_glyph(cell), ink.tick_width(cell), self._layer_color(layer), parent)
            if item is None:
                return
            self._tick_items[key] = item
        item.setOpacity(_PENDING_OPACITY if waiting else 1.0)

    def _sync_stroke(self, cid: str) -> None:
        op, waiting = self._stroke_wanted(cid)
        item = self._stroke_items.get(cid)
        page_key = str(op.get("page") or "") if op is not None else ""
        if op is None or page_key not in self._page_items:
            if item is not None:
                self._drop(item)
                del self._stroke_items[cid]
            return
        if item is None:
            parent = self._layer_item(page_key, str(op.get("layer") or ""))
            if parent is None:
                return
            item = _ink_item(op.get("pts"), op.get("w"), str(op.get("color") or ""), parent)
            if item is None:
                return
            self._stroke_items[cid] = item
        item.setOpacity(_PENDING_OPACITY if waiting else 1.0)

    def _render_marks(self) -> None:
        """照手上的数据把勾、笔迹、改过的行、点亮的行全画上（换了页或换了行之后）。"""
        for key in set(self._base_ticks) | {(op.get("row"), op.get("layer")) for op in self._pending.values()
                                            if op.get("op") in _TICK_OPS}:
            self._sync_tick(key)
        for cid in set(self._base_strokes) | {c for c, op in self._pending.items() if op.get("op") == ink.OP_STROKE}:
            self._sync_stroke(cid)
        self._sync_changed()
        self._sync_light()
        self._sync_dwg()

    # ================================================================ 行：改过的、点亮的

    def set_changed(self, row_keys) -> None:
        """改过的行垫一层警示淡色。"""
        self._changed = [str(k) for k in (row_keys or ()) if str(k)]
        self._sync_changed()

    def light_row(self, row_key) -> None:
        """点亮一行（垫在页图之上、标注之下）并滚过去；空 = 熄掉。"""
        self._lit = str(row_key or "")
        self._sync_light()
        band = self._row_band(self._lit)
        if band is None:
            return
        page_key, rect = band
        center = self._page_items[page_key].mapToScene(rect.center())
        self._jumping = True
        try:
            self.centerOn(center.x(), center.y())
        finally:
            self._jumping = False
        self._emit_page()
        self._image_timer.start()

    def _row_band(self, row_key: str):
        """这一行在页上占的那一条：(页键, QRectF)。"""
        row = self._rows.get(row_key)
        if row is None:
            return None
        page_key = self._row_page(row)
        if page_key is None or page_key not in self._page_items:
            return None
        try:
            y0, y1 = float(row.get("y0") or 0), float(row.get("y1") or 0)
        except (TypeError, ValueError):
            return None
        if y1 <= y0:
            return None
        return page_key, QRectF(0.0, y0, self._page_items[page_key].rect().width(), y1 - y0)

    def _band_item(self, row_key: str, token: str, alpha: int, z: int):
        band = self._row_band(row_key)
        if band is None:
            return None
        page_key, rect = band
        item = QGraphicsRectItem(rect, self._page_items[page_key])
        color = token_color(token)
        color.setAlpha(alpha)
        item.setBrush(QBrush(color))
        item.setPen(QPen(Qt.PenStyle.NoPen))
        item.setZValue(z)
        return item

    def _sync_changed(self) -> None:
        for item in self._changed_items.values():
            self._drop(item)
        self._changed_items = {}
        for row_key in self._changed:
            item = self._band_item(row_key, "state.warn", _ROW_CHANGED_ALPHA, _Z_CHANGED)
            if item is not None:
                self._changed_items[row_key] = item

    def _sync_light(self) -> None:
        self._drop(self._lit_item)
        self._lit_item = self._band_item(self._lit, "accent.primary", _ROW_LIGHT_ALPHA, _Z_LIGHT) if self._lit else None

    def _sync_dwg(self) -> None:
        """对上了图纸的行，「图」那一格画一个记号：主色描边 + 淡底，中间一张折了角的小纸（全是画的，不是字）。
        没对上的行只剩页图上那个空方框——任务单页每一行都印着这一格，哪一行有图由清单的 `drawings` 说。"""
        for item in self._dwg_items.values():
            self._drop(item)
        self._dwg_items = {}
        for key, row in self._rows.items():
            if not [k for k in (row.get("drawings") or ()) if str(k)]:
                continue
            rect = _cell_rect(row.get("dwg"))
            page_key = self._row_page(row)
            if rect is None or page_key is None or page_key not in self._page_items:
                continue
            side = min(rect.width(), rect.height())
            frame = QGraphicsRectItem(rect, self._page_items[page_key])
            line = QPen(token_color("accent.primary"))
            line.setWidthF(max(1.0, side * 0.06))
            line.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            fill = token_color("accent.primary")
            fill.setAlpha(_DWG_FILL_ALPHA)
            frame.setPen(line)
            frame.setBrush(QBrush(fill))
            frame.setZValue(_Z_DWG)
            w, h = side * 0.42, side * 0.56
            x0, y0 = rect.center().x() - w / 2.0, rect.center().y() - h / 2.0
            fold = w * 0.35
            sheet = QPainterPath()
            sheet.moveTo(x0, y0)
            sheet.lineTo(x0 + w - fold, y0)
            sheet.lineTo(x0 + w, y0 + fold)
            sheet.lineTo(x0 + w, y0 + h)
            sheet.lineTo(x0, y0 + h)
            sheet.closeSubpath()
            sheet.moveTo(x0 + w - fold, y0)
            sheet.lineTo(x0 + w - fold, y0 + fold)
            sheet.lineTo(x0 + w, y0 + fold)
            glyph = QGraphicsPathItem(sheet, frame)
            glyph.setPen(line)
            glyph.setBrush(QBrush(Qt.BrushStyle.NoBrush))
            self._dwg_items[key] = frame

    # ================================================================ 图形项的生灭

    def _drop(self, item) -> None:
        if item is None:
            return
        item.setParentItem(None)
        scene = item.scene()
        if scene is not None:
            scene.removeItem(item)

    def _drop_mark_items(self) -> None:
        """勾、笔迹、图层容器、垫着的两种淡色全拿掉（先孩子后容器），数据不动。"""
        self._cancel_live()
        for item in list(self._tick_items.values()) + list(self._stroke_items.values()):
            self._drop(item)
        for item in list(self._changed_items.values()) + [self._lit_item] + list(self._dwg_items.values()):
            self._drop(item)
        for item in self._layer_items.values():
            self._drop(item)
        self._tick_items, self._stroke_items, self._layer_items = {}, {}, {}
        self._changed_items, self._lit_item, self._dwg_items = {}, None, {}

    def _forget_items(self) -> None:
        """场景要整个清掉了：手上的图形项一个都不再碰。"""
        self._live = None
        self._erasing = False
        self._page_items, self._pix_items, self._layer_items = {}, {}, {}
        self._tick_items, self._stroke_items = {}, {}
        self._changed_items, self._lit_item, self._dwg_items = {}, None, {}

    def _index_rows(self) -> None:
        self._rows_on = {}
        for row in self._rows.values():
            try:
                index = int(row.get("page") or 0)
            except (TypeError, ValueError):
                continue
            self._rows_on.setdefault(index, []).append(row)

    # ================================================================ 排版与页图

    def _vis_size(self, page: dict) -> tuple:
        """这一页看上去的 (宽, 高)：转了单数个 90° 时宽高对调。"""
        if self._turns.get(page["key"], 0) % 2:
            return page["h"], page["w"]
        return page["w"], page["h"]

    def _layout_pages(self) -> None:
        sizes = [self._vis_size(p) for p in self._pages]
        widest = max([w for w, _ in sizes] or [0.0])
        y = 0.0
        self._page_origin = {}
        for page, (vis_w, vis_h) in zip(self._pages, sizes):
            item = self._page_items[page["key"]]
            item.setPos(0.0, 0.0)
            box = item.mapToParent(item.rect()).boundingRect()
            left = (widest - vis_w) / 2.0
            item.setPos(left - box.left(), y - box.top())
            self._page_origin[page["key"]] = QPointF(left, y)
            y += vis_h + _PAGE_GAP
        self._scene.setSceneRect(QRectF(0.0, 0.0, widest, max(0.0, y - _PAGE_GAP)))

    def rotate_page(self, key=None) -> str:
        """把一页（不给就是眼前这一页）顺时针转 90°，只转看的样子；停回这一页。交回转的是哪一页（没有页回空串）。"""
        key = str(key or self.current_page() or "")
        if key not in self._page_items:
            return ""
        turns = (self._turns.get(key, 0) + 1) % 4
        if turns:
            self._turns[key] = turns
        else:
            self._turns.pop(key, None)
        self._page_items[key].setRotation(90.0 * turns)
        self._layout_pages()
        self._sync_light()
        self._sync_changed()
        self._fit_page = key
        if self._fit:
            self._apply_fit((key, 0.0))
        else:
            self._restore_top((key, 0.0))
        if key != self._last_page:
            self._last_page = key
            self.page_changed.emit(key)
        self._image_timer.start()
        return key

    def _near_pages(self) -> list:
        """视口里看得见的页，外加前后各一页（页键，照先后）。"""
        if not self._pages:
            return []
        area = self.mapToScene(self.viewport().rect()).boundingRect()
        seen = [i for i, page in enumerate(self._pages)
                if self._page_items[page["key"]].sceneBoundingRect().intersects(area)]
        if not seen:
            seen = [self._page_index.get(self._center_page(), 0)]
        lo, hi = max(0, min(seen) - 1), min(len(self._pages) - 1, max(seen) + 1)
        return [self._pages[i]["key"] for i in range(lo, hi + 1)]

    def _sync_images(self) -> None:
        """视口附近的页把页图读进来贴上；离远了的放掉。"""
        if not self._pages:
            return
        near = self._near_pages()
        for key in near:
            if key in self._pix_items:
                continue
            page = self._pages[self._page_index[key]]
            sha = page["sha"]
            path = self._image_paths.get(sha)
            if not path or sha in self._bad_images:
                continue
            pixmap = QPixmap(path)
            if pixmap.isNull() or pixmap.width() <= 0:
                self._bad_images.add(sha)
                self.said.emit(IMAGE_BROKEN)
                continue
            item = QGraphicsPixmapItem(pixmap, self._page_items[key])
            item.setZValue(_Z_IMAGE)
            item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
            item.setScale(page["w"] / float(pixmap.width()))
            self._pix_items[key] = item
        if len(self._pix_items) > _IMAGE_KEEP:
            here = self._page_index.get(self._center_page(), 0)
            far = sorted((k for k in self._pix_items if k not in near),
                         key=lambda k: -abs(self._page_index.get(k, 0) - here))
            for key in far:
                if len(self._pix_items) <= _IMAGE_KEEP:
                    break
                self._drop(self._pix_items.pop(key))

    # ================================================================ 缩放与翻页

    def fit_width(self) -> None:
        """眼前这一页撑满视口的宽度；之后改窗口大小跟着重算，人一缩放就解除。"""
        if not self._pages:
            return
        self._fit = True
        self._fit_page = self.current_page() or self._pages[0]["key"]
        self._apply_fit()

    def zoom_by(self, factor) -> None:
        """照视口正中缩放，夹在 0.1～8 倍。"""
        if not self._pages:
            return
        old = self.transformationAnchor()
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        try:
            self._set_zoom(self._zoom * float(factor))
        finally:
            self.setTransformationAnchor(old)

    def _set_zoom(self, target: float) -> None:
        target = max(_MIN_ZOOM, min(_MAX_ZOOM, float(target)))
        factor = target / self._zoom if self._zoom else 1.0
        if abs(factor - 1.0) < 1e-9:
            return
        self.scale(factor, factor)
        self._zoom = target
        self._fit = False
        self._image_timer.start()

    def _apply_fit(self, anchor=None) -> None:
        """照 `_fit_page` 那一页的宽度定缩放；视口顶上原来是哪一页的哪儿（`anchor`，不给就现量）照旧停在那儿。"""
        item = self._page_items.get(self._fit_page)
        if item is None or item.rect().width() <= 0:
            return
        if anchor is None:
            anchor = self._top_anchor()
        width = self._vis_size(self._pages[self._page_index[self._fit_page]])[0]
        size = self.maximumViewportSize()
        view_w, view_h = max(1, size.width()), max(1, size.height())
        scale = (view_w - 2) / width
        if self._scene.sceneRect().height() * scale > view_h:
            scale = (view_w - 2 - self.verticalScrollBar().sizeHint().width()) / width
        scale = max(1e-4, scale)
        old = self.transformationAnchor()
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self._jumping = True
        try:
            self.resetTransform()
            self.scale(scale, scale)
            self._zoom = scale
        finally:
            self._jumping = False
            self.setTransformationAnchor(old)
        self._restore_top(anchor)
        self._image_timer.start()

    def show_page(self, key) -> None:
        """滚到这一页的顶上（粘着「适应宽度」时照这一页的宽度重算）。"""
        key = str(key or "")
        item = self._page_items.get(key)
        if item is None:
            return
        self._fit_page = key
        if self._fit:
            self._apply_fit((key, 0.0))
        else:
            self._restore_top((key, 0.0))
        if key != self._last_page:
            self._last_page = key
            self.page_changed.emit(key)
        self._sync_images()

    def current_page(self) -> str:
        """眼下停在哪一页（页键）；没有页回空串。"""
        return self._last_page if self._last_page in self._page_items else self._center_page()

    def _center_page(self) -> str:
        """视口正中落在哪一页（页键）；没有页回空串。"""
        if not self._pages:
            return ""
        center = self.mapToScene(self.viewport().rect().center())
        best, best_d = self._pages[0]["key"], None
        for page in self._pages:
            rect = self._page_items[page["key"]].sceneBoundingRect()
            if rect.top() <= center.y() <= rect.bottom():
                return page["key"]
            d = min(abs(center.y() - rect.top()), abs(center.y() - rect.bottom()))
            if best_d is None or d < best_d:
                best, best_d = page["key"], d
        return best

    def _emit_page(self) -> None:
        key = self._center_page()
        if key and key != self._last_page:
            self._last_page = key
            self.page_changed.emit(key)

    def _top_anchor(self):
        """视口顶上现在是哪一页的哪儿：(页键, 离那一页的顶多少点)。重算缩放、换一版清单之后照它停回去。"""
        if not self._pages:
            return None
        y = self.mapToScene(QPoint(0, 0)).y()
        key, offset = self._pages[0]["key"], 0.0
        for page in self._pages:
            top = self._origin(page["key"]).y()
            if top <= y:
                key, offset = page["key"], y - top
        return key, offset

    def _restore_top(self, anchor) -> None:
        """把视口的顶停回 `anchor` 那儿（那一页不在了就停到第一页的顶上）；横向照适应的那一页居中。"""
        if not self._pages:
            return
        key, offset = anchor if anchor is not None else ("", 0.0)
        if key not in self._page_items:
            key, offset = self._pages[0]["key"], 0.0
        page = self._pages[self._page_index[key]]
        offset = min(max(0.0, float(offset)), self._vis_size(page)[1])
        lane = self._fit_page if self._fit and self._fit_page in self._page_items else key
        lane_w = self._vis_size(self._pages[self._page_index[lane]])[0]
        view_h = self.viewport().height() / max(1e-9, self._zoom)
        self._jumping = True
        try:
            self.centerOn(self._origin(lane).x() + lane_w / 2.0,
                          self._origin(key).y() + offset + view_h / 2.0)
        finally:
            self._jumping = False

    # ================================================================ 人写的：勾、笔、橡皮、撤销

    def _issue(self, op: dict) -> dict:
        """给一条新操作起编号、记成「还没回话」。"""
        op = dict(op)
        op["cid"] = ink.new_cid()
        self._pending[op["cid"]] = op
        return op

    def _send(self, ops) -> None:
        if ops:
            self.ops_made.emit([dict(op, pts=list(op["pts"])) if "pts" in op else dict(op) for op in ops])

    def _toggle_tick(self, row_key: str) -> None:
        layer = self._active
        if self._cell_of(row_key, layer) is None:
            return
        key = (row_key, layer)
        on, _waiting = self._tick_wanted(key)
        op = self._issue({"op": ink.OP_UNTICK if on else ink.OP_TICK, "layer": layer, "row": row_key})
        self._undo.append([op])
        self._sync_tick(key)
        self._send([op])

    def _pen_ink(self) -> str:
        return self._pen_color or self._layer_color(self._active)

    def _begin_stroke(self, pos) -> bool:
        key, local = self._page_under(pos)
        if key is None:
            return False
        path = QPainterPath(local)
        path.lineTo(local)
        item = QGraphicsPathItem(path, self._page_items[key])
        pen = QPen(QColor(self._pen_ink()))
        pen.setWidthF(max(0.05, self._pen_width / float(ink.SCALE)))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        item.setPen(pen)
        item.setZValue(_Z_LIVE)
        self._live = {"key": key, "points": [(local.x(), local.y())], "path": path, "item": item}
        return True

    def _extend_stroke(self, pos) -> None:
        live = self._live
        if live is None:
            return
        local = self._page_items[live["key"]].mapFromScene(self._to_scene(pos))
        point = (local.x(), local.y())
        if point == live["points"][-1]:
            return
        live["points"].append(point)
        live["path"].lineTo(QPointF(point[0], point[1]))
        live["item"].setPath(live["path"])

    def _finish_stroke(self) -> None:
        live, self._live = self._live, None
        if live is None:
            return
        self._drop(live["item"])
        if not self._can_write():
            return
        page = self._pages[self._page_index[live["key"]]]
        ops = []
        for pts in ink.prepare(live["points"], max_points=self._max_points):
            ops.append(self._issue({"op": ink.OP_STROKE, "layer": self._active, "page": live["key"],
                                    "color": self._pen_ink(), "w": self._pen_width,
                                    "pts": ink.clamp_to_page(pts, page["w"], page["h"])}))
        if not ops:
            return
        self._undo.append(list(ops))
        for op in ops:
            self._sync_stroke(op["cid"])
        self._send(ops)

    def _cancel_live(self) -> None:
        live, self._live = self._live, None
        if live is not None:
            self._drop(live["item"])

    def _erase_under(self, pos) -> None:
        key, local = self._page_under(pos)
        if key is None or not self._can_write():
            return
        scale = float(ink.SCALE)
        slop = _ERASE_SLOP_PX / max(1e-9, self._zoom)
        hit, hit_d = "", None
        for cid in self._stroke_items:
            op, _waiting = self._stroke_wanted(cid)
            if op is None or op.get("layer") != self._active or op.get("page") != key:
                continue
            d = _polyline_distance(_good_pts(op.get("pts")), local.x() * scale, local.y() * scale) / scale
            if d <= slop + float(op.get("w") or 0) / scale / 2.0 and (hit_d is None or d <= hit_d):
                hit, hit_d = cid, d
        if not hit:
            return
        op = self._issue({"op": ink.OP_ERASE, "layer": self._active, "target": hit})
        self._sync_stroke(hit)
        self._send([op])

    def undo(self) -> None:
        """撤自己这一次打开以来最后写的那一下：笔迹发一条擦、勾发一条反向的；没有可撤的什么都不做。"""
        if self._locked:
            return
        while self._undo:
            ops = []
            for old in self._undo.pop():
                layer = str(old.get("layer") or "")
                if layer not in self._writable:
                    continue
                if old.get("op") == ink.OP_STROKE:
                    cid = str(old.get("cid") or "")
                    if self._stroke_wanted(cid)[0] is None:
                        continue                 # 已经擦掉了
                    ops.append(self._issue({"op": ink.OP_ERASE, "layer": layer, "target": cid}))
                    self._sync_stroke(cid)
                else:
                    key = (str(old.get("row") or ""), layer)
                    want = old.get("op") != ink.OP_TICK
                    if self._tick_wanted(key)[0] == want:
                        continue                 # 已经是那个样子了
                    ops.append(self._issue({"op": ink.OP_TICK if want else ink.OP_UNTICK, "layer": layer,
                                            "row": key[0]}))
                    self._sync_tick(key)
            if ops:
                self._send(ops)
                return

    # ================================================================ 坐标与命中

    def _to_scene(self, pos) -> QPointF:
        """视口坐标（可以带小数）→ 场景坐标。"""
        inverted = self.viewportTransform().inverted()
        matrix = inverted[0] if isinstance(inverted, tuple) else inverted
        return matrix.map(QPointF(pos))

    def _page_under(self, pos) -> tuple:
        """视口坐标落在哪一页上：(页键, 页里的点)；不在任何一页上回 (None, None)。"""
        scene = self._to_scene(pos)
        for page in self._pages:
            local = self._page_items[page["key"]].mapFromScene(scene)
            if 0.0 <= local.x() <= page["w"] and 0.0 <= local.y() <= page["h"]:
                return page["key"], local
        return None, None

    def _origin(self, key: str) -> QPointF:
        """这一页看上去的左上角（场景坐标）。"""
        origin = self._page_origin.get(key)
        return origin if origin is not None else self._page_items[key].pos()

    def _row_under(self, page_key: str, local):
        for row in self._rows_on.get(self._page_index.get(page_key, -1), ()):
            try:
                y0, y1 = float(row.get("y0") or 0), float(row.get("y1") or 0)
            except (TypeError, ValueError):
                continue
            if y0 <= local.y() < y1:
                return row
        return None

    def _clicked(self, pos) -> None:
        """平移 / 勾这两种工具下点了一下：点在「图」那一格跳到对上的图纸页；勾工具下点在一行上取反那一格。"""
        key, local = self._page_under(pos)
        if key is None:
            return
        row = self._row_under(key, local)
        if row is None:
            return
        dwg = _cell_rect(row.get("dwg"))
        if dwg is not None and dwg.contains(local):
            pages = [str(k) for k in (row.get("drawings") or ()) if str(k)]
            if pages:
                self.drawing_requested.emit(pages[0])
            return
        if self._tool_now() == TOOL_TICK:
            self._toggle_tick(str(row.get("key") or ""))

    # ================================================================ 事件

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._pages:
            pos = QPointF(event.position())
            tool = self._tool_now()
            self._press = pos
            if tool == TOOL_PEN:
                self._press = None
                self._begin_stroke(pos)
                event.accept()
                return
            if tool == TOOL_ERASER:
                self._press = None
                self._erasing = True
                self._erase_under(pos)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._live is not None:
            self._extend_stroke(QPointF(event.position()))
            event.accept()
            return
        if self._erasing:
            self._erase_under(QPointF(event.position()))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._live is not None:
            self._extend_stroke(QPointF(event.position()))
            self._finish_stroke()
            event.accept()
            return
        if self._erasing:
            self._erasing = False
            event.accept()
            return
        super().mouseReleaseEvent(event)
        press, self._press = self._press, None
        if press is not None and event.button() == Qt.MouseButton.LeftButton:
            pos = QPointF(event.position())
            if abs(pos.x() - press.x()) + abs(pos.y() - press.y()) <= _CLICK_SLOP_PX:
                self._clicked(pos)

    def wheelEvent(self, event) -> None:  # noqa: N802
        if not self._pages:
            return
        delta = event.angleDelta().y()
        if delta and bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
            self._set_zoom(self._zoom * (_WHEEL_STEP if delta > 0 else 1.0 / _WHEEL_STEP))
            event.accept()
            return
        super().wheelEvent(event)

    def scrollContentsBy(self, dx: int, dy: int) -> None:  # noqa: N802
        super().scrollContentsBy(dx, dy)
        if not self._jumping:
            self._emit_page()
        self._image_timer.start()

    def resizeEvent(self, event) -> None:  # noqa: N802
        anchor = self._top_anchor()              # 先记下视口顶上是哪儿：Qt 自己那一下是照正中摆的
        self._jumping = True
        try:
            super().resizeEvent(event)
        finally:
            self._jumping = False
        if self._fit:
            self._apply_fit(anchor)
        self._image_timer.start()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self._fit:
            self._apply_fit()
        self._image_timer.start()

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange):
            self.setBackgroundBrush(QBrush(token_color("bg.app")))
