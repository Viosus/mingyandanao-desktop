"""车间草稿本的任务单窗：看一张生产任务单的页图与对上的图纸页，在上面勾单、手写（2026-12-02）。

定位
----
`ShopSheetWindow(QDialog)` 是一扇**非模态**的窗、纯视图：不碰库、不发网络、不起线程。外面的控制器把
`bll/shop/service.open_sheet` 交回的那一份喂给 `show_sheet`，页图取回来了调 `set_page_image`，别的设备写的标注
隔几秒调一次 `apply_marks`，自己提交的那几条回话了调 `settle`，任务单的状态 / 版本变了调 `set_head`；
窗这边要页图发 `page_wanted(sha)`、人写了东西发 `ops_ready(操作)`、版本换了发 `reload_wanted()`、关窗发 `closed()`。
画、点、写全在 `ui/widgets/shop_canvas.ShopCanvas`，这里只摆它周围的几样。

摆法
----
- 最上面一行数据：任务单号、客户、项目、状态、同步时间；撤回了 / 走完流程了 / ERP 里撤了 / 任务单改过时，
  这一行后面用警示色写那一句（`bll/shop/text.py`），前三种与「版本换了还没重取」时画布锁上。
- 工具条：勾、笔、橡皮（三选一，再点一下亮着的那颗就回到拖动平移）、撤销、放大、缩小、适应宽度、转页
  （眼前这一页顺时针转 90°，只转看的样子，见 `shop_canvas` 文件头）；
  笔亮着时多出三档线宽与墨色（图层色 + `viewer_text.PEN_COLORS` 那六种，颜色片是画出来的）。
- 页签：任务单各页与每张图纸页。点页签滚到那一页，滚到另一页页签跟着走；点一行「图」那一格跳到对上的图纸页。
- 左边图层面板：每道工序一行——显不显、层名（色块是画的）、写不写这一层（单选；不可写的灰着）。
  缺省显示可写的那几层与「排单」那一层（一层都写不了时全显示），缺省写可写的第一层；正在写的那一层恒显示。
- 最下面一行：这一下的结果（被退回的原因、勾上了哪一行）。

铁律 12：窗上的字只有名字、数据与结果；只有图标的键悬停就是它的名字；灰着的键不说为什么。
换一版清单（同一张任务单再 `show_sheet`）时已经到手的页图、人挑的图层显隐与正在写的那一层都留着。
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QRadioButton,
    QScrollArea,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from bll.shop import config as shop_config
from bll.shop import ink, manifest as mf, model, text
from bll.widgets import viewer_text
from bll.widgets.theme import T
from ui.styles.loader import wire_button_cursors
from ui.widgets import shop_canvas
from ui.widgets.line_icons import IconButton, token_color
from ui.widgets.note_line import NoteLine
from ui.widgets.shop_canvas import ShopCanvas
from ui.widgets.tips import name_tip

#: 三种写的工具：(工具, 图标, 名字)
TOOL_KEYS = ((shop_canvas.TOOL_TICK, "tick", "勾"), (shop_canvas.TOOL_PEN, "edit", "笔"),
             (shop_canvas.TOOL_ERASER, "eraser", "橡皮"))
UNDO_NAME = "撤销"
ZOOM_IN_NAME = "放大"
ZOOM_OUT_NAME = "缩小"
FIT_NAME = "适应宽度"
ROTATE_NAME = "转页"
#: 三档线宽的名字，与 `ink.PEN_WIDTHS` 一一对应
WIDTH_NAMES = ("细", "中", "粗")
#: 墨色里排第一的那一枚：跟着当前图层的颜色
LAYER_INK_NAME = "图层色"
SHOW_NAME = "显示"
LAYER_NAME = "图层"
WRITE_NAME = "写"
WRITE_LAYER_NAME = "写这一层"
SHEET_TAB = "任务单"
DRAWING_TAB = "图纸"
HEAD_CUSTOMER = "客户：{value}"
HEAD_PROJECT = "项目：{value}"
MISSING = "未提供"
STATE_UNKNOWN = "未知状态"

_ZOOM_STEP = 1.25
#: 这几种状态下不能勾也不能写
_SHUT_STATES = (model.WITHDRAWN, model.DONE, model.GONE)


def _int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _dicts(value) -> list:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _edge_pen() -> QPen:
    """色块外面那一道细边：深色主题下「排单」那一层的近黑色、墨色里的黑也看得出是一块颜色。"""
    pen = QPen(token_color("border.ctrl"))
    pen.setWidthF(1.0)
    return pen


class _Swatch(QWidget):
    """图层名前面那一小块颜色（画出来的）。"""

    def __init__(self, color: str, parent=None) -> None:
        super().__init__(parent)
        side = int(T.px(14))
        self.setFixedSize(side, side)
        self._color = QColor(color)

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(_edge_pen())
            painter.setBrush(QBrush(self._color))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5), 3.0, 3.0)
        finally:
            painter.end()


class _Chip(QAbstractButton):
    """工具条上一枚可勾选的小圆片（画出来的）：勾上或悬停时外面套一圈。名字就是悬停与读屏名。"""

    def __init__(self, name: str, parent=None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        side = int(T.px(24))
        self.setFixedSize(side, side)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        name_tip(self, name)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.width(), self.height())

    def _paint_ring(self, painter) -> None:
        if self.isChecked() or self.underMouse():
            ring = QPen(token_color("accent.primary" if self.isChecked() else "border.main"))
            ring.setWidthF(2.0)
            painter.setPen(ring)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0))

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


class _InkChip(_Chip):
    """一枚墨色。`follows_layer` 的那一枚画的是当前图层的颜色，交给画布的是空串（= 跟着图层走）。"""

    def __init__(self, name: str, color: str, parent=None, *, follows_layer: bool = False) -> None:
        super().__init__(name, parent)
        self.setObjectName("shopInkChip")
        self.follows_layer = bool(follows_layer)
        self.ink = str(color)

    def set_ink(self, color: str) -> None:
        self.ink = str(color)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(_edge_pen())
            painter.setBrush(QBrush(QColor(self.ink)))
            painter.drawEllipse(QRectF(self.rect()).adjusted(4.5, 4.5, -4.5, -4.5))
            self._paint_ring(painter)
        finally:
            painter.end()


class _WidthChip(_Chip):
    """一档线宽：圆片里画一个那么粗的点。"""

    def __init__(self, name: str, width_dp: int, parent=None) -> None:
        super().__init__(name, parent)
        self.setObjectName("shopWidthChip")
        self.width_dp = int(width_dp)

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(token_color("text.primary" if self.isEnabled() else "text.faint")))
            widest = float(max(ink.PEN_WIDTHS))
            dot = max(3.0, (self.width() - 10.0) * self.width_dp / widest)
            center = QRectF(self.rect()).center()
            painter.drawEllipse(center, dot / 2.0, dot / 2.0)
            self._paint_ring(painter)
        finally:
            painter.end()


class ShopSheetWindow(QDialog):
    """一张生产任务单的查看 / 标注窗（非模态）。公开方法由外面的控制器调，信号由它接。"""

    #: 要这张页图（sha）：`show_sheet` 之后对每张还没有图的页各发一次
    page_wanted = Signal(str)
    #: 人刚写下的一批操作（`bll/shop/ink.py` 的格式），拿去提交
    ops_ready = Signal(list)
    #: 任务单出了新版本（或者从不能写回到了能写）：重新取一次再 `show_sheet`
    reload_wanted = Signal()
    #: 窗关了
    closed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("shopSheetWindow")
        self.setWindowTitle(text.PAGE_NAME)
        self.setModal(False)
        self.setSizeGripEnabled(True)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)

        self._sheet_id = None
        self._sheet: dict = {}
        self._state = ""
        self._rev = 0
        self._rev_asked = 0                # 已经为哪个版本发过 reload_wanted（每隔几秒来一次状态，别发一串）
        self._synced_at = ""
        self._stale = False                # 版本换了、还没重取
        self._has_changed = False          # 这一版和上一版比有改过的行
        self._images: dict = {}            # 页图的 sha → 本机路径（已经到手的）
        self._layers: list = []
        self._writable: list = []
        self._colors: dict = {}
        self._visible: dict = {}           # 图层名 → 人挑的显不显
        self._layer_rows: dict = {}        # 图层名 → {"show", "write", "widgets"}
        self._tab_keys: list = []
        self._syncing = False
        self._shown = False
        self._closed_sent = False

        self._canvas = ShopCanvas(self)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(T.px(10), T.px(8), T.px(10), T.px(8))
        outer.setSpacing(T.px(6))

        # ---- 最上面一行数据
        head = QHBoxLayout()
        head.setSpacing(T.px(12))
        self._head = NoteLine("", self)
        self._head.setObjectName("shopSheetHead")
        head.addWidget(self._head)
        self._alert = NoteLine("", self)
        self._alert.setObjectName("shopSheetAlert")
        self._alert.setProperty("class", "warnText")
        self._alert.hide()
        head.addWidget(self._alert)
        head.addStretch(1)
        outer.addLayout(head)

        # ---- 工具条
        bar = QHBoxLayout()
        bar.setSpacing(T.px(4))
        self._tool_btns: dict = {}
        for tool, icon, name in TOOL_KEYS:
            btn = IconButton(icon, label=name)
            btn.setCheckable(True)
            bar.addWidget(btn)
            self._tool_btns[tool] = btn
        self._tool_btns[shop_canvas.TOOL_TICK].clicked.connect(self._on_tick_tool)
        self._tool_btns[shop_canvas.TOOL_PEN].clicked.connect(self._on_pen_tool)
        self._tool_btns[shop_canvas.TOOL_ERASER].clicked.connect(self._on_eraser_tool)
        self._undo_btn = IconButton("undo", label=UNDO_NAME)
        self._undo_btn.clicked.connect(self._canvas.undo)
        bar.addWidget(self._undo_btn)
        bar.addWidget(self._bar_gap())
        zoom_in = IconButton("zoom-in", label=ZOOM_IN_NAME)
        zoom_in.clicked.connect(self._zoom_in)
        bar.addWidget(zoom_in)
        zoom_out = IconButton("zoom-out", label=ZOOM_OUT_NAME)
        zoom_out.clicked.connect(self._zoom_out)
        bar.addWidget(zoom_out)
        fit = IconButton("fit-width", label=FIT_NAME)
        fit.clicked.connect(self._canvas.fit_width)
        bar.addWidget(fit)
        rotate = IconButton("rotate-right", label=ROTATE_NAME)
        rotate.clicked.connect(self._rotate_page)
        bar.addWidget(rotate)

        self._pen_tools = QWidget(self)
        pen_row = QHBoxLayout(self._pen_tools)
        pen_row.setContentsMargins(0, 0, 0, 0)
        pen_row.setSpacing(T.px(2))
        pen_row.addWidget(self._bar_gap())
        self._width_chips: list = []
        self._width_group = QButtonGroup(self._pen_tools)
        self._width_group.setExclusive(True)
        for name, width_dp in zip(WIDTH_NAMES, ink.PEN_WIDTHS):
            chip = _WidthChip(name, width_dp, self._pen_tools)
            self._width_group.addButton(chip)
            chip.toggled.connect(self._on_pen_picked)
            pen_row.addWidget(chip)
            self._width_chips.append(chip)
        pen_row.addWidget(self._bar_gap())
        self._ink_chips: list = []
        self._ink_group = QButtonGroup(self._pen_tools)
        self._ink_group.setExclusive(True)
        self._layer_chip = _InkChip(LAYER_INK_NAME, shop_config.DEFAULTS["layers"]["planner_color"],
                                    self._pen_tools, follows_layer=True)
        for chip in [self._layer_chip] + [_InkChip(name, color, self._pen_tools)
                                          for name, color in viewer_text.PEN_COLORS]:
            self._ink_group.addButton(chip)
            chip.toggled.connect(self._on_pen_picked)
            pen_row.addWidget(chip)
            self._ink_chips.append(chip)
        self._width_chips[1].setChecked(True)
        self._layer_chip.setChecked(True)
        self._pen_tools.hide()
        bar.addWidget(self._pen_tools)
        bar.addStretch(1)
        outer.addLayout(bar)

        # ---- 页签
        self._tabs = QTabBar(self)
        self._tabs.setObjectName("shopPageTabs")
        self._tabs.setExpanding(False)
        self._tabs.setDrawBase(False)
        self._tabs.setUsesScrollButtons(True)
        self._tabs.setElideMode(Qt.TextElideMode.ElideRight)
        self._tabs.currentChanged.connect(self._on_tab)
        outer.addWidget(self._tabs)

        # ---- 图层面板 + 画布
        body = QHBoxLayout()
        body.setSpacing(T.px(8))
        self._layer_scroll = QScrollArea(self)
        self._layer_scroll.setObjectName("shopLayerPanel")
        self._layer_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._layer_scroll.setWidgetResizable(True)
        self._layer_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        panel = QWidget(self._layer_scroll)
        self._layer_grid = QGridLayout(panel)
        self._layer_grid.setContentsMargins(0, 0, T.px(4), 0)
        self._layer_grid.setHorizontalSpacing(T.px(8))
        self._layer_grid.setVerticalSpacing(T.px(6))
        for col, name in enumerate((SHOW_NAME, LAYER_NAME, WRITE_NAME)):
            cap = QLabel(panel)
            cap.setObjectName("shopLayerCaption")
            cap.setText(name)
            self._layer_grid.addWidget(cap, 0, col, 1, 1,
                                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._layer_grid.setColumnStretch(1, 1)
        self._layer_grid.setRowStretch(999, 1)
        self._write_group = QButtonGroup(panel)
        self._write_group.setExclusive(True)
        self._layer_panel = panel
        self._layer_scroll.setWidget(panel)
        body.addWidget(self._layer_scroll)
        body.addWidget(self._canvas, 1)
        outer.addLayout(body, 1)

        # ---- 最下面一行结果
        self._said = NoteLine("", self)
        self._said.setObjectName("shopSheetSaid")
        outer.addWidget(self._said)

        self._canvas.ops_made.connect(self.ops_ready)
        self._canvas.said.connect(self.say)
        self._canvas.drawing_requested.connect(self._canvas.show_page)
        self._canvas.page_changed.connect(self._on_canvas_page)
        self._size_to_screen()
        self._fit_layer_panel()
        self._sync_tools()
        wire_button_cursors(self)

    # ================================================================ 外面喂进来的

    def show_sheet(self, opened) -> None:
        """摆一张任务单：`service.open_sheet` 交回的那一份（`sheet` / `manifest` / `layers` / `writable` / `head`）。
        同一张单再来一次（出了新版本）时页图、图层的显隐与正在写的那一层都留着。"""
        opened = opened if isinstance(opened, dict) else {}
        sheet = opened.get("sheet") if isinstance(opened.get("sheet"), dict) else {}
        manifest = opened.get("manifest") if isinstance(opened.get("manifest"), dict) else {}
        head = opened.get("head") if isinstance(opened.get("head"), dict) else {}
        sheet_id = sheet.get("id", head.get("id"))
        if self._sheet_id is None or sheet_id != self._sheet_id:
            self._canvas.clear()
            self._images = {}
            self._visible = {}
            self._said.setText("")
        self._sheet_id = sheet_id
        self._sheet = dict(sheet)
        self._state = str(head.get("state") or sheet.get("state") or "")
        self._rev = _int(head.get("rev") or sheet.get("rev"))
        self._rev_asked = 0
        self._synced_at = str(head.get("synced_at") or sheet.get("synced_at") or manifest.get("synced_at") or "")
        self._stale = False
        task_no = str(sheet.get("task_no") or "")
        self.setWindowTitle(f"{text.PAGE_NAME}　{task_no}" if task_no else text.PAGE_NAME)

        flow = [{"name": str(f.get("name") or ""), "color": str(f.get("color") or "")}
                for f in _dicts(manifest.get("flow")) if str(f.get("name") or "")]
        layers = [str(n) for n in (opened.get("layers") or ()) if str(n)] or [f["name"] for f in flow]
        known = {f["name"] for f in flow}
        flow += [{"name": n, "color": ""} for n in layers if n not in known]
        self._colors = {f["name"]: f["color"] or shop_config.DEFAULTS["layers"]["planner_color"] for f in flow}
        self._layers = layers
        self._writable = [n for n in layers if n in {str(w) for w in (opened.get("writable") or ())}]
        changed = [str(k) for k in (manifest.get("changed") or ()) if str(k)] \
            if isinstance(manifest.get("changed"), list) else []
        self._has_changed = bool(changed) or bool(manifest.get("head_changed"))

        pages = self._pages_of(manifest)
        limit = _int(opened.get("max_points")) or shop_config.settings()["marks"]["max_points"]
        self._canvas.set_limits(limit)
        self._canvas.set_pages(pages)
        self._canvas.set_rows(mf.rows(manifest), flow)
        self._canvas.set_changed(changed)
        self._canvas.set_writable(self._writable)
        self._fill_layers()
        self._fill_tabs(pages)
        self._refresh_head()
        for sha, path in self._images.items():
            self._canvas.set_page_image(sha, path)
        asked = set()
        for page in pages:
            sha = page["sha"]
            if sha and sha not in self._images and sha not in asked:
                asked.add(sha)
                self.page_wanted.emit(sha)

    def set_page_image(self, sha, path) -> None:
        """这张页图取回来了（本机路径）。"""
        sha, path = str(sha or ""), str(path or "")
        if not sha or not path:
            return
        self._images[sha] = path
        self._canvas.set_page_image(sha, path)

    def apply_marks(self, marks) -> None:
        """别的设备（与自己早先）写的一批标注。"""
        self._canvas.apply_marks(marks)

    def settle(self, results) -> None:
        """自己刚提交的那几条，服务端逐条的回话。"""
        self._canvas.settle(results)

    def set_head(self, head) -> None:
        """任务单现在的状态 / 版本（每隔几秒来一次）：状态变了改那一行并锁上或放开，版本变了发 `reload_wanted`。"""
        if not isinstance(head, dict) or self._sheet_id is None:
            return
        state = str(head.get("state") or self._state)
        rev = _int(head.get("rev"))
        was_shut = self._state in _SHUT_STATES
        state_changed = state != self._state
        self._state = state
        if str(head.get("synced_at") or ""):
            self._synced_at = str(head.get("synced_at"))
        reload = False
        if rev and rev != self._rev and rev != self._rev_asked:
            self._rev_asked = rev
            self._stale = True
            reload = True
        if state_changed and was_shut and state not in _SHUT_STATES:
            reload = True                        # 回到能写了：能写哪几层要重取
        self._refresh_head()
        if reload:
            self.reload_wanted.emit()

    def light_row(self, row_key) -> None:
        """点亮一行并滚过去（按流程卡号找到的那一行）。"""
        self._canvas.light_row(row_key)

    def say(self, said) -> None:
        """最下面那一行写这一下的结果。"""
        self._said.setText(str(said or ""))

    # ================================================================ 最上面一行、锁

    def _locked_now(self) -> bool:
        return self._stale or self._state in _SHUT_STATES

    def _alert_text(self) -> str:
        if self._state == model.WITHDRAWN:
            return text.WITHDRAWN
        if self._state == model.DONE:
            return text.DONE
        if self._state == model.GONE:
            return text.GONE
        if self._stale or self._has_changed:
            return text.CHANGED
        return ""

    def _refresh_head(self) -> None:
        sheet = self._sheet
        parts = [str(sheet.get("task_no") or MISSING),
                 HEAD_CUSTOMER.format(value=str(sheet.get("customer") or MISSING)),
                 HEAD_PROJECT.format(value=str(sheet.get("project") or MISSING)),
                 model.STATE_ZH.get(self._state, STATE_UNKNOWN)]
        if self._synced_at:
            parts.append(text.SYNCED_AT.format(at=self._synced_at))
        self._head.setText("　".join(parts))
        alert = self._alert_text()
        self._alert.setText(alert)
        self._alert.setVisible(bool(alert))
        self._canvas.set_locked(self._locked_now())
        self._sync_tools()

    # ================================================================ 页签

    def _pages_of(self, manifest: dict) -> list:
        """清单 → 画布要的页：任务单页在前、图纸页在后，各带页签上的名字。"""
        out = []
        sheets = _dicts(manifest.get("pages"))
        for i, page in enumerate(sheets):
            title = SHEET_TAB if len(sheets) == 1 else f"{SHEET_TAB} {i + 1}"
            out.append({"key": str(page.get("key") or ""), "sha": str(page.get("sha") or ""),
                        "w": page.get("w"), "h": page.get("h"), "title": title})
        for i, page in enumerate(_dicts(manifest.get("drawings"))):
            title = str(page.get("title") or "").strip() or f"{DRAWING_TAB} {i + 1}"
            out.append({"key": str(page.get("key") or ""), "sha": str(page.get("sha") or ""),
                        "w": page.get("w"), "h": page.get("h"), "title": title})
        return [p for p in out if p["key"]]

    def _fill_tabs(self, pages) -> None:
        self._syncing = True
        try:
            while self._tabs.count():
                self._tabs.removeTab(0)
            self._tab_keys = []
            for page in pages:
                self._tabs.addTab(page["title"].replace("&", "&&"))      # 页签把单个 & 当快捷键记号吃掉
                self._tab_keys.append(page["key"])
            here = self._canvas.current_page()
            if here in self._tab_keys:
                self._tabs.setCurrentIndex(self._tab_keys.index(here))
        finally:
            self._syncing = False

    def _on_tab(self, index: int) -> None:
        if self._syncing or not 0 <= index < len(self._tab_keys):
            return
        self._canvas.show_page(self._tab_keys[index])

    def _on_canvas_page(self, key: str) -> None:
        if key not in self._tab_keys:
            return
        self._syncing = True
        try:
            self._tabs.setCurrentIndex(self._tab_keys.index(key))
        finally:
            self._syncing = False

    # ================================================================ 图层面板

    def _fill_layers(self) -> None:
        """照这张单的图层重摆面板。人挑过的显隐与正在写的那一层，图层还在就留着。"""
        active = self._active_layer()
        for row in self._layer_rows.values():
            self._write_group.removeButton(row["write"])
            for widget in row["widgets"]:
                self._layer_grid.removeWidget(widget)
                widget.setParent(None)
                widget.deleteLater()
        self._layer_rows = {}
        if active not in self._writable:
            active = self._writable[0] if self._writable else ""
        shown = set(self._writable) | set(self._layers[-1:]) if self._writable else set(self._layers)
        self._syncing = True
        try:
            for i, name in enumerate(self._layers):
                show = QCheckBox(self._layer_panel)
                name_tip(show, SHOW_NAME)
                show.setChecked(bool(self._visible.get(name, name in shown)))
                show.toggled.connect(self._on_layers_changed)
                tag = QWidget(self._layer_panel)
                tag_row = QHBoxLayout(tag)
                tag_row.setContentsMargins(0, 0, 0, 0)
                tag_row.setSpacing(T.px(6))
                tag_row.addWidget(_Swatch(self._colors.get(name, ""), tag))
                label = QLabel(tag)
                label.setObjectName("shopLayerName")
                label.setTextFormat(Qt.TextFormat.PlainText)
                label.setText(name)
                tag_row.addWidget(label)
                tag_row.addStretch(1)
                write = QRadioButton(self._layer_panel)
                name_tip(write, WRITE_LAYER_NAME)
                write.setEnabled(name in self._writable)
                self._write_group.addButton(write)
                write.setChecked(name == active)
                write.toggled.connect(self._on_layers_changed)
                self._layer_grid.addWidget(show, i + 1, 0)
                self._layer_grid.addWidget(tag, i + 1, 1)
                self._layer_grid.addWidget(write, i + 1, 2)
                self._layer_rows[name] = {"show": show, "write": write, "widgets": [show, tag, write]}
        finally:
            self._syncing = False
        self._fit_layer_panel()
        self._apply_layers()

    def _fit_layer_panel(self) -> None:
        """面板照内容定宽（滚动区自己记着头一回量的宽度，换了一批图层不会跟着变）。"""
        bar = self._layer_scroll.verticalScrollBar().sizeHint().width()
        self._layer_scroll.setFixedWidth(self._layer_panel.sizeHint().width() + bar + T.px(4))

    def _active_layer(self) -> str:
        for name, row in self._layer_rows.items():
            if row["write"].isChecked() and row["write"].isEnabled():
                return name
        return ""

    def _on_layers_changed(self, _checked: bool = False) -> None:
        if not self._syncing:
            self._apply_layers()

    def _apply_layers(self) -> None:
        """面板上现在的样子交给画布：哪几层显示、写哪一层。正在写的那一层恒显示。"""
        active = self._active_layer()
        self._syncing = True
        try:
            for name, row in self._layer_rows.items():
                show = row["show"]
                if name == active:
                    show.setChecked(True)
                show.setEnabled(name != active)
        finally:
            self._syncing = False
        for name, row in self._layer_rows.items():
            self._visible[name] = row["show"].isChecked()
            self._canvas.set_layer_visible(name, row["show"].isChecked())
        self._canvas.set_active_layer(active)
        self._layer_chip.set_ink(self._colors.get(active) or shop_config.DEFAULTS["layers"]["planner_color"])
        self._sync_pen()
        self._sync_tools()

    # ================================================================ 工具条

    def _bar_gap(self) -> QWidget:
        gap = QFrame(self)
        gap.setFrameShape(QFrame.Shape.VLine)
        gap.setFixedHeight(T.px(20))
        return gap

    def _pick_tool(self, tool: str) -> None:
        """三颗写的工具三选一；再点一下亮着的那颗 = 回到拖动平移。"""
        on = self._tool_btns[tool].isChecked()
        for key, btn in self._tool_btns.items():
            if key != tool:
                btn.setChecked(False)
        self._canvas.set_tool(tool if on else shop_canvas.TOOL_HAND)
        self._pen_tools.setVisible(on and tool == shop_canvas.TOOL_PEN)

    def _on_tick_tool(self) -> None:
        self._pick_tool(shop_canvas.TOOL_TICK)

    def _on_pen_tool(self) -> None:
        self._pick_tool(shop_canvas.TOOL_PEN)

    def _on_eraser_tool(self) -> None:
        self._pick_tool(shop_canvas.TOOL_ERASER)

    def _rotate_page(self) -> None:
        self._canvas.rotate_page()

    def _zoom_in(self) -> None:
        self._canvas.zoom_by(_ZOOM_STEP)

    def _zoom_out(self) -> None:
        self._canvas.zoom_by(1.0 / _ZOOM_STEP)

    def _on_pen_picked(self, checked: bool) -> None:
        if checked:
            self._sync_pen()

    def _sync_pen(self) -> None:
        color = ""
        for chip in self._ink_chips:
            if chip.isChecked() and not chip.follows_layer:
                color = chip.ink
        width = ink.PEN_WIDTHS[1]
        for chip in self._width_chips:
            if chip.isChecked():
                width = chip.width_dp
        self._canvas.set_pen(color, width)

    def _sync_tools(self) -> None:
        """写不了的时候（锁着、一层都写不了）勾、笔、橡皮、撤销灰着。"""
        can = bool(self._active_layer()) and not self._locked_now()
        for btn in self._tool_btns.values():
            btn.setEnabled(can)
        self._undo_btn.setEnabled(can)

    # ================================================================ 窗

    def _size_to_screen(self) -> None:
        """照所在屏幕的可用区撑到八成多，摆在正中。"""
        screen = self.screen() if hasattr(self, "screen") else None
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        width = min(area.width(), max(640, int(area.width() * 0.85)))
        height = min(area.height(), max(480, int(area.height() * 0.85)))
        self.resize(width, height)
        self.move(area.left() + (area.width() - width) // 2, area.top() + (area.height() - height) // 2)

    def _send_closed(self) -> None:
        if self._shown and not self._closed_sent:
            self._closed_sent = True
            self.closed.emit()

    def showEvent(self, event) -> None:  # noqa: N802
        self._shown = True
        self._closed_sent = False
        super().showEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.matches(QKeySequence.StandardKey.Undo):
            self._canvas.undo()
            event.accept()
            return
        super().keyPressEvent(event)

    def done(self, result: int) -> None:
        super().done(result)
        self._send_closed()

    def closeEvent(self, event) -> None:  # noqa: N802
        super().closeEvent(event)
        self._send_closed()
