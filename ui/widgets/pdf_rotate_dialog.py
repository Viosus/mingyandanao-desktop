"""转换之前先看一眼 PDF 正不正，人确认方向再转（2026-09-18 用户拍板；2026-10-14 改成逐页）。

用户原话：「很简单，pdf 在转换前给用户一个自动预览弹窗，让用户确定旋转就行。」
起因是他报「pdf 有些时候如果没有旋转过就读不出来了」——现在的土办法是自己到看图软件里
转一下再另存，这扇窗就是把那个动作搬进应用里。

**逐页（2026-10-14 用户）**：「pdf要求用户的旋转的时候要把所有页用一列的方式列在旁边，用户可以一眼看到哪几页需要旋转，
也可以选择全部页一起旋转」。所以：
- 左边一列竖排所有页的缩略图（带页码），点一页，右边大预览换成那一页；转过的页缩略图照转后的方向画，
  再描一道主色的框，页码后面写转了多少（一眼看得出哪几页转过）；
- 「这一页…」三颗只转选中的那一页，「全部…」四颗一起转（只有一页时不摆「全部」那一排）；
- **按字的方向先摆好**：缩略图线程开头先问 `auto_orient.text_turns`（零模型、不花钱：有文字层的页按字的角度判），
  判得出要转的页先替人转好，人看一眼确认就行。**人已经动过的页不覆盖**。扫描页（没有字）不在这里问视觉模型
  ——那要花钱、要等十几秒，而人就在窗前，看一眼缩略图比问模型快。
- 确认之后由 `bll/formats/pdf_rotate.apply_turns` 把每一页自己的角度写进同一份副本，下游四条路
  （抽文字 / 划表 / 渲染 / 整份直发给模型）看到的是同一份摆正了的文件。

缩略图在**后台线程**里渲（`_ThumbWorker`，同 `doc_viewer._RenderWorker` 的做法）：几十上百页的文件不卡界面；
每一句 pdfium 都在 `bll/formats/pdf_render.PageRenderer` 里、锁里（bll/pdfium_guard），`QImage` 在出锁之后才建；
线程不挂在窗底下（窗没了线程还在跑就是 0xC0000409），窗关掉（确定 / 取消 / Esc 都走 `done`）时请停、等到停。
缩略图多大、最多渲几页在 `config/formats.yaml` 的 `pdf.rotate_thumb_px` / `pdf.rotate_thumb_max_pages`（铁律 4）。

大预览照旧在界面线程上渲一页（`pdf_rotate.preview_png`，按页记着最近几张），**转的时候不重渲**：
pdfium 渲出来的就是这一页在看图软件里的样子（页上本来的 `/Rotate` 已经算进去），人额外转的那一下在界面上
把图转一下（90 度的整数倍，一个像素都不丢）。

只摆名字（2026-09-28 铁律 12）：窗里是问题 + 文件名、缩略图与页码、预览、这一页转了多少（数据）；
键上只有名字（「这一页顺时针转」「全部转 180 度」），不写怎么用。旋转方向的箭头是图标（QPainter 画的，
`line_icons`），界面文字本身纯文字（铁律 5）。所有算法都在 `bll/formats/pdf_rotate.py`，这里只摆控件。
"""

from __future__ import annotations

import sys
import threading
import weakref
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, QThread, Signal
from PySide6.QtGui import QIcon, QImage, QPainter, QPen, QPixmap, QTransform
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
from ui.widgets.line_icons import bind_icon, token_color

#: 预览区最小高度（像素）。矮了看不出横竖，人就没法判断
_VIEW_MIN_H = 380
#: 记着最近几页渲好的大预览（按页）。一张约 5 MB，来回翻几页够用，不一路攒着
_RENDER_KEEP = 6
#: 活着的缩略图线程（不挂在窗底下：窗 deleteLater 时线程还在跑，Qt 会把一个还在跑的 QThread 析构掉）
_THUMB_WORKERS: set = set()


def _log(msg: str) -> None:
    print(f"[pdf_rotate_dialog] {msg}", file=sys.stderr, flush=True)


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
    for w in list(_THUMB_WORKERS):
        if not _alive(w):
            _THUMB_WORKERS.discard(w)


def _quitting() -> bool:
    try:
        from activity import brain_tasks

        return bool(brain_tasks.quitting())
    except Exception:  # noqa: BLE001
        return False


class _ThumbWorker(QThread):
    """一份 PDF 的缩略图线程：先按字的方向问一遍哪几页该转（零模型），再一页一页渲缩略图。

    只发信号、不碰控件；`stop()` 之后在两页之间退出（渲一页缩略图是零点零几秒的事）。
    """

    #: (页序号（从 0 起）, QImage)
    thumb = Signal(int, object)
    #: {页序号: 顺时针度数}——按字的方向判出来要转的那几页
    suggested = Signal(object)

    def __init__(self, path: Path, pages: list, long_px: int, suggest: bool, owner: QWidget) -> None:
        super().__init__(None)
        self._path = str(path)
        self._pages = list(pages)
        self._long = max(16, int(long_px))
        self._suggest = bool(suggest)
        self._owner = weakref.ref(owner)
        self._stop = threading.Event()
        self.setObjectName("pdfRotateThumbs")
        _prune_workers()
        _THUMB_WORKERS.add(self)
        self.finished.connect(self.deleteLater)

    def stop(self) -> None:
        self._stop.set()

    def _gone(self) -> bool:
        if self._stop.is_set():
            return True
        owner = self._owner()
        return owner is None or not _alive(owner) or _quitting()

    def run(self) -> None:  # noqa: D102
        try:
            if self._suggest and not self._gone():
                from bll.formats.auto_orient import text_turns

                turns, _unsure, _total = text_turns(self._path)
                if self._gone():
                    return
                if turns:
                    self.suggested.emit(dict(turns))
            if not self._pages or self._gone():
                return
            from bll.formats.pdf_render import PageRenderer, open_info

            sizes, _said = open_info(self._path)
            renderer = PageRenderer(self._path)
            try:
                for i in self._pages:
                    if self._gone():
                        return
                    w, h = sizes[i] if 0 <= i < len(sizes) else (595.0, 842.0)
                    got = renderer.render(i, self._long / max(float(w), float(h), 1.0))
                    if got is None:
                        continue
                    data, width, height, stride = got
                    # 出锁之后才建 QImage（`render` 交回来的是已经脱开 pdfium 的字节）
                    image = QImage(data, width, height, stride, QImage.Format.Format_RGB888).copy()
                    if self._gone():
                        return
                    self.thumb.emit(int(i), image)
            finally:
                renderer.close()
        except OSError as exc:
            _log(f"缩略图读不出 {self._path}: {exc}")
        except Exception as exc:  # noqa: BLE001 - 缩略图出不来不该拦住这扇窗，大预览照样渲
            _log(f"缩略图线程出错 {self._path}: {exc!r}")


class PdfRotateDialog(QDialog):
    """一份 PDF 的方向确认窗。`turns()` 返回每一页人定的顺时针角度 {页序号（从 0 起）: 度数}（0 度的页不列）。

    多份文件时由调用方一份一份弹，`index` / `total` 只用来在标题里写「第几份」
    ——**别在一扇窗里塞几份**：人分不清自己正在给哪一份定方向，定错了不会有人发现。
    """

    def __init__(self, path: str | Path, *, index: int = 1, total: int = 1,
                 display_name: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._path = Path(str(path))
        self._page = 1
        self._pages = max(1, pdf_rotate.page_count(self._path))
        #: 每一页人定的顺时针角度（0 / 90 / 180 / 270）
        self._turns = [0] * self._pages
        #: 人动过的页：按字的方向判出来的建议不覆盖它们
        self._touched: set = set()
        #: 按字的方向替人先转好的那几页 {页序号: 度数}
        self._suggested: dict = {}
        #: 页 -> (QPixmap | None, 渲出来没有, 说明)，见 `_rendered`；按用过的先后排
        self._renders: dict = {}
        #: 预览区此刻摆着的那一份（已经按这一页的角度转好），改大小只把它重新缩一下
        self._shown = None
        #: 渲好的缩略图（没转过的样子）{页序号: QPixmap}
        self._thumb_raw: dict = {}
        self._worker = None
        self._worker_started = False
        self._closed = False
        thumbs = pdf_rotate.thumb_settings()
        self._thumb_px = int(thumbs["rotate_thumb_px"])
        self._thumb_cap = int(thumbs["rotate_thumb_max_pages"])
        shown = display_name or self._path.name

        self.setWindowTitle("确认方向" + (f"（第 {index} 份 / 共 {total} 份）"
                                           if total > 1 else ""))
        self.setMinimumWidth(560)
        box = QVBoxLayout(self)

        # 只留问题 + 对象名（2026-09-28 铁律 12）
        head = QLabel(f"{shown}：方向对吗？")
        head.setObjectName("pdfRotateQuestion")
        head.setWordWrap(True)
        box.addWidget(head)

        body = QHBoxLayout()
        # 左边一列：所有页的缩略图 + 页码（数据）。只有一页时不摆
        self._list = QListWidget()
        self._list.setObjectName("pdfRotatePages")
        self._list.setViewMode(QListView.ViewMode.IconMode)
        self._list.setFlow(QListView.Flow.TopToBottom)
        self._list.setWrapping(False)
        self._list.setMovement(QListView.Movement.Static)
        self._list.setResizeMode(QListView.ResizeMode.Adjust)
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._list.setIconSize(QSize(self._thumb_px, self._thumb_px))
        # 格子大小钉死：页码下面多一行「顺时针转 90 度」时整列不跳
        line = self._list.fontMetrics().lineSpacing()
        self._list.setGridSize(QSize(self._thumb_px + T.px(24), self._thumb_px + 2 * line + T.px(14)))
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setFixedWidth(self._thumb_px + T.px(56))
        for i in range(self._pages):
            item = QListWidgetItem(self._thumb_icon(i), self._item_text(i))
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            self._list.addItem(item)
        self._list.setCurrentRow(0)
        self._list.currentRowChanged.connect(self._on_row)
        self._list.setVisible(self._pages > 1)
        body.addWidget(self._list)

        right = QVBoxLayout()
        self._view = QLabel()
        self._view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._view.setMinimumHeight(_VIEW_MIN_H)
        self._view.setObjectName("pdfRotatePreview")
        right.addWidget(self._view, 1)
        # 第几页、这一页转了多少、按字的方向先转好了哪几页、预览渲不出来的原因——数据与结果，objectName 给提示护栏认
        self._note = QLabel("")
        self._note.setObjectName("pdfRotateNote")
        self._note.setWordWrap(True)
        right.addWidget(self._note)
        body.addLayout(right, 1)
        box.addLayout(body, 1)

        # 「这一页…」只转选中的那一页；「全部…」一起转。键上只有名字（铁律 12），方向的箭头是画出来的图标
        one = QHBoxLayout()
        self._left = self._button("这一页逆时针转", "rotate-left", lambda: self._add_turn(-90))
        self._right = self._button("这一页顺时针转", "rotate-right", lambda: self._add_turn(90))
        self._flip = self._button("这一页转 180 度", "", lambda: self._add_turn(180))
        for btn in (self._left, self._right, self._flip):
            one.addWidget(btn)
        one.addStretch(1)
        box.addLayout(one)

        self._all_row = QWidget()
        every = QHBoxLayout(self._all_row)
        every.setContentsMargins(0, 0, 0, 0)
        self._all_left = self._button("全部逆时针转", "rotate-left", lambda: self._add_turn_all(-90))
        self._all_right = self._button("全部顺时针转", "rotate-right", lambda: self._add_turn_all(90))
        self._all_flip = self._button("全部转 180 度", "", lambda: self._add_turn_all(180))
        self._all_reset = self._button("全部不转", "", self._reset_all)
        for btn in (self._all_left, self._all_right, self._all_flip, self._all_reset):
            every.addWidget(btn)
        every.addStretch(1)
        self._all_row.setVisible(self._pages > 1)
        box.addWidget(self._all_row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("按这个方向转")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)

        try:
            from ui.styles.loader import wire_button_cursors

            wire_button_cursors(self)
        except Exception:      # noqa: BLE001 - 样式挂不上不该拦住这扇窗
            pass
        self._size_to_screen()
        self._refresh()

    # ---- 对外 ----

    def turns(self) -> dict:
        """每一页人定的顺时针角度 {页序号（从 0 起）: 90 / 180 / 270}；没转的页不列。"""
        return {i: t % 360 for i, t in enumerate(self._turns) if t % 360}

    # ---- 建控件 ----

    def _button(self, name: str, icon: str, slot) -> QPushButton:
        btn = QPushButton(name)
        btn.setProperty("btnRole", "ghost")
        if icon:
            bind_icon(btn, icon)
        btn.clicked.connect(slot)
        return btn

    def _size_to_screen(self) -> None:
        """有缩略图那一列时窗宽一些；不超过所在屏幕的可用区。"""
        want_w = T.px(880) if self._pages > 1 else T.px(640)
        want_h = T.px(680)
        try:
            screen = self.screen() if hasattr(self, "screen") else None
            if screen is None:
                from PySide6.QtGui import QGuiApplication

                screen = QGuiApplication.primaryScreen()
            if screen is not None:
                area = screen.availableGeometry()
                want_w = min(want_w, max(560, area.width() - 40))
                want_h = min(want_h, max(_VIEW_MIN_H + 160, area.height() - 60))
        except Exception:  # noqa: BLE001 - 取不到屏幕就按缺省大小
            pass
        self.resize(want_w, want_h)

    # ---- 角度 ----

    def _add_turn(self, deg: int) -> None:
        """只转选中的那一页。"""
        i = self._page - 1
        self._turns[i] = (self._turns[i] + deg) % 360
        self._touched.add(i)
        self._suggested.pop(i, None)
        self._update_item(i)
        self._refresh()

    def _add_turn_all(self, deg: int) -> None:
        """全部页一起转（各页在自己现在的角度上再转这么多）。"""
        for i in range(self._pages):
            self._turns[i] = (self._turns[i] + deg) % 360
            self._update_item(i)
        self._touched = set(range(self._pages))
        self._suggested = {}
        self._refresh()

    def _reset_all(self) -> None:
        for i in range(self._pages):
            self._turns[i] = 0
            self._update_item(i)
        self._touched = set(range(self._pages))
        self._suggested = {}
        self._refresh()

    def _on_suggested(self, turns) -> None:
        """按字的方向判出来该转的页先替人转好——人已经动过的页不覆盖。"""
        if self._closed:
            return
        applied = {}
        for i, deg in dict(turns or {}).items():
            i = int(i)
            deg = int(deg) % 360
            if 0 <= i < self._pages and deg and i not in self._touched:
                self._turns[i] = deg
                applied[i] = deg
                self._update_item(i)
        if not applied:
            return
        self._suggested.update(applied)
        self._refresh()

    # ---- 左边那一列 ----

    def _item_text(self, i: int) -> str:
        turn = self._turns[i] % 360
        return f"第 {i + 1} 页" + (f"\n{pdf_rotate.turn_text(turn)}" if turn else "")

    def _update_item(self, i: int) -> None:
        item = self._list.item(i)
        if item is None:
            return
        item.setText(self._item_text(i))
        item.setIcon(self._thumb_icon(i))

    def _thumb_icon(self, i: int) -> QIcon:
        """一页的缩略图：照这一页人定的角度转好摆在正方形中间，转过的页描一道主色的框（画出来的界面元素）。"""
        side = self._thumb_px
        try:
            ratio = float(self.devicePixelRatioF())
        except Exception:  # noqa: BLE001
            ratio = 1.0
        canvas = QPixmap(int(side * ratio), int(side * ratio))
        canvas.setDevicePixelRatio(ratio)
        canvas.fill(Qt.GlobalColor.transparent)
        turn = self._turns[i] % 360 if 0 <= i < len(self._turns) else 0
        painter = QPainter(canvas)
        try:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            raw = self._thumb_raw.get(i)
            inner = side - 6.0
            if raw is not None and not raw.isNull():
                pix = raw.transformed(QTransform().rotate(turn)) if turn else raw
                w, h = float(pix.width()), float(pix.height())
                k = min(inner / max(w, 1.0), inner / max(h, 1.0))
                tw, th = w * k, h * k
                rect = QRectF((side - tw) / 2.0, (side - th) / 2.0, tw, th)
                painter.drawPixmap(rect, pix, QRectF(0, 0, w, h))
            else:
                # 还没渲出来（或超过上限不渲）：只画一张空白页的轮廓，横竖跟着转
                tw, th = inner * 0.70, inner
                if turn in (90, 270):
                    tw, th = th, tw
                rect = QRectF((side - tw) / 2.0, (side - th) / 2.0, tw, th)
                painter.fillRect(rect, token_color("bg.card"))
            pen = QPen(token_color("accent.primary" if turn else "border.main"))
            pen.setWidthF(2.0 if turn else 1.0)
            painter.setPen(pen)
            painter.drawRect(rect.adjusted(-1.0, -1.0, 1.0, 1.0))
        finally:
            painter.end()
        return QIcon(canvas)

    def _on_thumb(self, index: int, image) -> None:
        if self._closed or not 0 <= int(index) < self._pages:
            return
        try:
            pix = QPixmap.fromImage(image)
        except Exception:  # noqa: BLE001
            return
        self._thumb_raw[int(index)] = pix
        self._update_item(int(index))

    def _on_row(self, row: int) -> None:
        if 0 <= row < self._pages and row + 1 != self._page:
            self._page = row + 1
            self._refresh()

    # ---- 缩略图线程 ----

    def _start_thumbs(self) -> None:
        """起缩略图线程：还没渲过的那几页（上限内）+ 按字的方向判一遍（只判一次）。"""
        if self._worker is not None or self._closed:
            return
        want = []
        if self._pages > 1:
            want = [i for i in range(min(self._pages, self._thumb_cap)) if i not in self._thumb_raw]
        suggest = not self._worker_started
        if not want and not suggest:
            return
        self._worker_started = True
        worker = _ThumbWorker(self._path, want, self._render_px(), suggest, self)
        worker.thumb.connect(self._on_thumb)
        worker.suggested.connect(self._on_suggested)
        worker.finished.connect(self._on_worker_finished)
        self._worker = worker
        worker.start()

    def _render_px(self) -> int:
        try:
            ratio = float(self.devicePixelRatioF())
        except Exception:  # noqa: BLE001
            ratio = 1.0
        return int(self._thumb_px * max(1.0, ratio))

    def _on_worker_finished(self) -> None:
        # 不靠 sender() 认是哪一条：线程收尾时自己 deleteLater，先删掉的话 sender() 认不出来。
        # 眼下记着的那一条已经不在跑了就放掉（同一时刻只有一条）
        worker = self._worker
        if worker is None:
            return
        try:
            running = worker.isRunning()
        except RuntimeError:          # C++ 那一半已经没了
            running = False
        if not running:
            self._worker = None

    def _stop_thumbs(self) -> None:
        """请缩略图线程停下、等到停（可重复调）。"""
        worker, self._worker = self._worker, None
        if worker is None:
            return
        try:
            worker.stop()
            if not worker.wait(5000):
                _log(f"缩略图线程 5 秒没停下：{self._path}")
        except RuntimeError:
            pass
        _prune_workers()

    # ---- 大预览 ----

    def _rendered(self) -> tuple:
        """这一页渲出来的图与说明 `(QPixmap | None, png 渲出来没有, 说明)`——**没转过的样子**。

        按页记着（2026-10-04 起按 (页, 角度) 记；2026-10-14 逐页转之后人转的那一下在界面上转图，
        不再为每个角度渲一遍）：只有换页才渲，改大小、转一下只把记着的那张重新转 / 缩一下。
        只记最近几张——一页一张千把像素的图约 5 MB，翻几十页不能一路攒着。"""
        key = self._page
        hit = self._renders.pop(key, None)
        if hit is None:
            png, said = pdf_rotate.preview_png(self._path, page_no=self._page)
            pix = None
            if png:
                pix = QPixmap()
                pix.loadFromData(png, "PNG")
            hit = (pix, bool(png), said)
            if not png:
                # 渲不出来的不记：多半是文件一时被同步盘 / 杀毒占着，换页回来或转一下要能重试
                return hit
        self._renders[key] = hit                       # 放回最后 = 最近用过
        while len(self._renders) > _RENDER_KEEP:
            self._renders.pop(next(iter(self._renders)))
        return hit

    def _refresh(self) -> None:
        pix, rendered, said = self._rendered()
        turn = self._turns[self._page - 1] % 360
        if pix is not None and not pix.isNull() and turn:
            pix = pix.transformed(QTransform().rotate(turn))
        self._shown = (pix, rendered, said)
        self._show_pixmap(pix, rendered, said)
        bits = [said if rendered else "",
                f"这一页{pdf_rotate.turn_text(turn)}" if turn else "这一页没转"]
        turned = sum(1 for t in self._turns if t % 360)
        if self._pages > 1 and turned:
            bits.append(f"一共转了 {turned} 页")
        if self._suggested:
            pages = "、".join(str(i + 1) for i in sorted(self._suggested))
            bits.append(f"第 {pages} 页按字的方向转好了")
        self._note.setText("　".join(b for b in bits if b))

    def _show_pixmap(self, pix, rendered: bool, said: str) -> None:
        """把记着的那张按预览区现在的大小缩进去（改大小只走这一步，不重渲）。"""
        if rendered:
            if pix is not None and not pix.isNull():
                self._view.setPixmap(pix.scaled(
                    self._view.width() or 520, self._view.height() or _VIEW_MIN_H,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation))
            else:
                self._view.setText("预览图显示不出来。")
        else:
            # **渲不出来也要让人能往下走**：说清为什么，按确定就按原方向转
            self._view.setText(said or "这一页渲染不出来。")

    # ---- Qt ----

    def showEvent(self, event):                 # noqa: N802 - Qt 命名
        super().showEvent(event)
        self._closed = False
        self._start_thumbs()                    # 真露出来了才起线程：只建不显示的窗（扫描用例）不起

    def resizeEvent(self, event):      # noqa: N802 - Qt 命名
        super().resizeEvent(event)
        if self._shown is None:
            if self.isVisible():               # 关掉之后（done 已放掉预览）藏着改大小不重渲
                self._refresh()
            return
        self._show_pixmap(*self._shown)       # 渲不出来的那一份也只摆说明，不重渲

    def done(self, r):                         # noqa: D401 - Qt 命名
        # 确定 / 取消 / Esc 都走这里：先把缩略图线程停下、等到停，再放掉记着的整页预览与缩略图
        # （调用方读完 turns() 未必把窗删掉，一张整页预览几 MB）；turns() 只读角度，不受影响。
        self._closed = True
        self._stop_thumbs()
        self._renders.clear()
        self._thumb_raw.clear()
        self._shown = None
        super().done(r)
