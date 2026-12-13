"""对内 / 对外绘图确认窗：左原图、中参数表、右按当前参数实时重画的预览（2026-12-02 手画图转绘，2026-12-10 分两份，判据在 `bll/dwg/redraw_review.py`）。

用户拍板：手画草图读成参数之后**人对着原图确认**才出图；不放草图也能从空白填起（那时没有左边那一栏）。

摆法
----
- 左：原图（能缩放、旋转）；没有图就不摆这一栏。
- 中：参数表（一棵树）——一组一组：外形、每个孔、每个开口、圆角、五金开口、彩釉带、第二片、图上的字；
  四列 名字 / 值 / 来历 / 状态。数与字那一格是输入框，选择那一格是下拉；「定位」那几行名字就是基准（下拉，能换）。
  图上读来的数「状态」那一格写「待核」、带一个勾：勾一行清一行，勾组头清一整组；人改过的那一格自己就清了。
  表下面一排「加孔」「加开口」…，与「删掉这一组」。
- 右：预览（`ui/widgets/cad_preview`），画的就是照当前参数出的那份文档；改一格停 150 毫秒重画。
- 底：这一下的结果（缺哪个数、哪里拼不成、还有几格待核），「出图」（没有待核的、画得出才亮）与「取消」。

一件业务都不做：改一格交给 `redraw_review.set_value`，能不能出图问 `redraw_review.status`；`spec()` 交回确认过的参数，
落文件由整理页办。铁律 12：窗上的字只有名字、数据与这一下的结果；缺值写「未提供」。
"""

from __future__ import annotations

import copy
import logging

from PySide6.QtCore import QThread, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QGuiApplication, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bll.dwg import redraw_review as rv
from ui.styles.loader import set_btn_role
from ui.widgets.brain.choice_chips import FlowLayout
from ui.widgets.cad_preview import CadPreview
from ui.widgets.line_icons import token_color
from ui.widgets.tips import bare_placeholder

log = logging.getLogger(__name__)

TITLE = "对内绘图"
OK_TEXT = "出图"
CANCEL_TEXT = "取消"
DROP_TEXT = "删掉这一组"
_PATH_ROLE = Qt.ItemDataRole.UserRole + 61
_KIND_ROLE = Qt.ItemDataRole.UserRole + 62
_REDRAW_MS = 150


class _NoWheelCombo(QComboBox):
    """滚轮滚这棵树时不许顺手把下拉换了一格（换一格就是改了一个参数）。"""

    def wheelEvent(self, event) -> None:  # noqa: N802
        event.ignore()


class _RereadWorker(QThread):
    """换了一页之后重读那一页图上的尺寸（2026-12-10 多张图）。不碰控件，只发结果。"""

    done = Signal(object)               # SketchRead

    def __init__(self, png: bytes, std: dict | None, parent=None) -> None:
        super().__init__(parent)
        self._png = png
        self._std = std

    def run(self) -> None:              # pragma: no cover - 线程体，离屏用例走 SYNC
        from bll.dwg import sketch_read

        got = sketch_read.read_sketch([self._png], self._std,
                                      should_stop=self.isInterruptionRequested)
        self.done.emit(got)


class RedrawDialog(QDialog):
    """`exec()` 回 Accepted = 人点了「出图」（没有待核的、画得出）；`spec()` 交回确认过的参数。

    `pages`（2026-12-10 多张图）：一份图纸的每一页（`[{"title": str, "png": bytes}]`，CAD 图纸照「自动」分页），
    多于一页时左栏顶上摆一页「图」下拉，换一页重读那一页上的尺寸（后台线程），参数表跟着重摆——
    数只在人核对之后才落地（铁律 1～3）。
    2026-12-12：从客户 CAD 上直接读的，每一页带着那一片的参数（`spec`）——换页不重读，各片改的各自留着，
    「出图」要每一片都画得出（`specs()` 交回全部）。`std_out`：右边的预览按这一份（公共格式）摆，出图照旧按 `std`。"""

    def __init__(self, spec, std: dict | None, parent=None, *, image: bytes = b"", note: str = "",
                 title: str = "", pages: list | None = None, std_out: dict | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("redrawDialog")
        self.setWindowTitle(title or TITLE)
        self.setModal(True)
        self.setSizeGripEnabled(True)
        self._spec = copy.deepcopy(spec)
        self._std = std
        self._filling = False
        self._paths: list[str] = []
        self._edits: dict[str, QLineEdit] = {}
        self._items: dict[str, QTreeWidgetItem] = {}
        self._can_draw = False
        #: 多张图（2026-12-10）：[{"title", "png"}]；不足两张时走老样子
        self._pages = [p for p in (pages or ()) if isinstance(p, dict) and (p.get("png") or "spec" in p)]
        #: 每一页带着自己那一片的参数（客户 CAD 直接读的）：换页不重读
        self._own_specs = bool(self._pages) and all("spec" in p for p in self._pages)
        if self._own_specs:
            self._pages = [dict(p, spec=copy.deepcopy(p["spec"])) for p in self._pages]
        self._std_preview = std_out or std
        self._page_no = 0
        self._page_box = None
        self._reread: QThread | None = None
        self._reading = False
        self._closing = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(10)
        split = QSplitter(Qt.Orientation.Horizontal, self)
        split.setChildrenCollapsible(False)
        outer.addWidget(split, 1)

        self._viewer = None
        if len(self._pages) > 1:
            from ui.widgets.image_viewer import ImageViewer

            left = QWidget(self)
            lv = QVBoxLayout(left)
            lv.setContentsMargins(0, 0, 0, 0)
            lv.setSpacing(6)
            self._page_box = QComboBox()
            self._page_box.setObjectName("redrawPage")
            self._page_box.setAccessibleName("图")
            for i, page in enumerate(self._pages):
                label = f"第 {i + 1} / {len(self._pages)} 页"
                if str(page.get("title") or ""):
                    label += f" · {page['title']}"
                self._page_box.addItem(label, i)
            self._page_box.activated.connect(self._switch_page)
            lv.addWidget(self._page_box)
            self._viewer = ImageViewer(self, allow_fullscreen=False, tools=("rotate", "zoom"))
            self._viewer.setObjectName("redrawSource")
            self._viewer.setMinimumWidth(220)
            self._set_page_image(self._pages[0]["png"])
            lv.addWidget(self._viewer, 1)
            split.addWidget(left)
        else:
            pix = QPixmap()
            if image and pix.loadFromData(image) and not pix.isNull():
                from ui.widgets.image_viewer import ImageViewer

                self._viewer = ImageViewer(self, allow_fullscreen=False, tools=("rotate", "zoom"))
                self._viewer.setObjectName("redrawSource")
                self._viewer.set_pixmap(pix)
                self._viewer.setMinimumWidth(220)
                split.addWidget(self._viewer)

        mid = QWidget(self)
        mv = QVBoxLayout(mid)
        mv.setContentsMargins(0, 0, 0, 0)
        mv.setSpacing(8)
        self._tree = QTreeWidget(mid)
        self._tree.setObjectName("redrawParams")
        self._tree.setColumnCount(len(rv.COLUMNS))
        self._tree.setHeaderLabels(list(rv.COLUMNS))
        self._tree.setRootIsDecorated(True)
        self._tree.setUniformRowHeights(False)
        self._tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        # 名字、来历、状态三列按内容定宽，值那一列吃剩下的；不许横向滚（来历与「待核」要一眼看得到）
        self._tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        header = self._tree.header()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(64)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col in (0, 2, 3):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self._tree.itemChanged.connect(self._on_item_changed)
        self._tree.currentItemChanged.connect(lambda *_a: self._sync_drop())
        mv.addWidget(self._tree, 1)

        # 那一排键放不下就折行（窗窄的时候七八颗键挤成一个字）
        self._adds = QWidget(mid)
        ah = FlowLayout(self._adds, spacing=6)
        self._add_btns: dict[str, QPushButton] = {}
        for what, name in rv.ADDABLE.items():
            btn = QPushButton(name, self._adds)
            btn.setObjectName(f"redrawAdd_{what}")
            set_btn_role(btn, "ghost")
            btn.setAutoDefault(False)
            btn.clicked.connect(lambda _=False, w=what: self._add(w))
            ah.addWidget(btn)
            self._add_btns[what] = btn
        self._drop_btn = QPushButton(DROP_TEXT, self._adds)
        self._drop_btn.setObjectName("redrawDrop")
        set_btn_role(self._drop_btn, "ghost")
        self._drop_btn.setAutoDefault(False)
        self._drop_btn.clicked.connect(lambda _=False: self._drop())
        ah.addWidget(self._drop_btn)
        mv.addWidget(self._adds)
        mid.setMinimumWidth(380)
        split.addWidget(mid)

        self._preview = CadPreview(self)
        self._preview.setMinimumWidth(260)
        split.addWidget(self._preview)
        if self._viewer is not None:
            split.setSizes([380, 460, 420])
        else:
            split.setSizes([480, 480])

        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        self._result = QLabel(note, self)
        self._result.setObjectName("redrawResult")
        self._result.setTextFormat(Qt.TextFormat.PlainText)
        self._result.setWordWrap(True)
        bottom.addWidget(self._result, 1)
        self._ok = QPushButton(OK_TEXT, self)
        self._ok.setObjectName("redrawOk")
        set_btn_role(self._ok, "primary")
        self._ok.setAutoDefault(False)
        self._ok.clicked.connect(lambda _=False: self._accept())
        cancel = QPushButton(CANCEL_TEXT, self)
        cancel.setObjectName("redrawCancel")
        set_btn_role(cancel, "ghost")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        bottom.addWidget(self._ok)
        bottom.addWidget(cancel)
        outer.addLayout(bottom)

        self._note = str(note or "")
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(_REDRAW_MS)
        self._timer.timeout.connect(self._refresh)
        self._size_to_screen()
        self._fill()
        self._refresh(keep_note=True)

    # ------------------------------------------------------------ 对外

    def spec(self):
        """确认过的参数（一份拷贝）。"""
        return copy.deepcopy(self._spec)

    # ------------------------------------------------------------ 摆

    def _size_to_screen(self) -> None:
        want_w = 1280 if self._viewer is not None else 980
        want_h = 760
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            want_w, want_h = min(want_w, area.width() - 40), min(want_h, area.height() - 60)
        self.resize(max(640, want_w), max(420, want_h))

    def _fill(self, focus: str = "") -> None:
        """整棵树照参数重摆。`focus`：摆完滚到、选中这一组。"""
        bar = self._tree.verticalScrollBar()
        pos = bar.value()
        keep = focus or self._current_path()
        self._filling = True
        try:
            self._tree.clear()
            self._edits, self._items = {}, {}
            rows = rv.rows(self._spec, self._std)
            self._paths = [r.path for r in rows]
            parent: QTreeWidgetItem | None = None
            for r in rows:
                if r.kind == "group":
                    parent = QTreeWidgetItem(self._tree, [r.label, "", "", ""])
                    font = parent.font(0)
                    font.setBold(True)
                    parent.setFont(0, font)
                    parent.setData(0, _PATH_ROLE, r.path)
                    parent.setData(0, _KIND_ROLE, "group" if r.removable else "fixed")
                    parent.setExpanded(True)
                    self._items[r.path] = parent
                    continue
                item = QTreeWidgetItem(parent if parent is not None else self._tree, [r.label, "", r.src, ""])
                item.setData(0, _PATH_ROLE, r.path)
                item.setData(0, _KIND_ROLE, r.kind)
                self._items[r.path] = item
                if r.kind in ("seen", "unread"):
                    continue
                if r.kind == "choice":
                    self._tree.setItemWidget(item, 1, self._combo(r.path, r.choices, r.chosen, r.label))
                    continue
                if r.kind == "ref":
                    item.setText(0, "")
                    self._tree.setItemWidget(item, 0, self._combo(r.label_path, r.choices, r.chosen, "基准"))
                edit = QLineEdit(r.value, self._tree)
                edit.setMinimumWidth(96)
                edit.setObjectName("redrawValue")
                edit.setAccessibleName(r.label)
                bare_placeholder(edit, rv.NOT_GIVEN)
                edit.editingFinished.connect(lambda p=r.path, e=edit: self._on_edit(p, e))
                self._tree.setItemWidget(item, 1, edit)
                self._edits[r.path] = edit
            self._paint_states(rows)
        finally:
            self._filling = False
        bar.setValue(pos)
        target = self._items.get(keep)
        if target is not None:
            self._tree.setCurrentItem(target)
            if focus:
                self._tree.scrollToItem(target)
        for what, btn in self._add_btns.items():
            btn.setVisible(rv.can_add(self._spec, what, self._std))
        self._sync_drop()

    def _combo(self, path: str, choices, chosen: str, name: str) -> QComboBox:
        combo = _NoWheelCombo(self._tree)
        combo.setObjectName("redrawChoice")
        combo.setAccessibleName(name)
        combo.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        for key, zh in choices:
            combo.addItem(zh, key)
        i = combo.findData(chosen)
        combo.setCurrentIndex(i if i >= 0 else 0)
        combo.activated.connect(lambda _i, p=path, c=combo: self._on_choice(p, c))
        return combo

    def _paint_states(self, rows=None) -> None:
        """来历与「待核」那两列照参数现写（不重摆树：输入框的焦点留着）。"""
        rows = rows if rows is not None else rv.rows(self._spec, self._std)
        red = QBrush(token_color("state.error"))
        plain = QBrush(token_color("text.primary"))
        pending_in: dict[str, bool] = {}
        was = self._filling
        self._filling = True
        try:
            for r in rows:
                item = self._items.get(r.path)
                if item is None or r.kind in ("group", "seen"):
                    continue
                item.setText(2, r.src)
                if r.review:
                    item.setText(3, rv.state_text(r))
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    item.setCheckState(3, Qt.CheckState.Unchecked)
                    item.setForeground(3, red)
                    pending_in[r.group] = True
                else:
                    item.setText(3, "")
                    item.setData(3, Qt.ItemDataRole.CheckStateRole, None)
                    item.setForeground(3, plain)
            for r in rows:
                if r.kind != "group":
                    continue
                head = self._items.get(r.path)
                if head is None:
                    continue
                if pending_in.get(r.path):
                    head.setText(3, rv.REVIEW)
                    head.setFlags(head.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    head.setCheckState(3, Qt.CheckState.Unchecked)
                    head.setForeground(3, red)
                else:
                    head.setText(3, "")
                    head.setData(3, Qt.ItemDataRole.CheckStateRole, None)
        finally:
            self._filling = was

    def _current_path(self) -> str:
        item = self._tree.currentItem()
        return str(item.data(0, _PATH_ROLE) or "") if item is not None else ""

    def _current_group(self) -> str:
        item = self._tree.currentItem()
        while item is not None and item.parent() is not None:
            item = item.parent()
        if item is None or item.data(0, _KIND_ROLE) != "group":
            return ""
        return str(item.data(0, _PATH_ROLE) or "")

    def _sync_drop(self) -> None:
        self._drop_btn.setEnabled(bool(self._current_group()))

    # ------------------------------------------------------------ 人动了一下

    def _on_edit(self, path: str, edit: QLineEdit) -> None:
        if self._filling:
            return
        try:
            cur = rv.get(self._spec, path)
        except (KeyError, IndexError, AttributeError):
            return
        text = edit.text().strip()
        shown = self._shown(cur)
        if text == shown:
            return
        why = rv.set_value(self._spec, path, text)
        if why:
            edit.setText(shown)
            self._say(why)
            return
        edit.setText(self._shown(rv.get(self._spec, path)))
        self._paint_states()
        self._schedule()

    @staticmethod
    def _shown(cur) -> str:
        from bll.numfmt import fmt_num

        v = getattr(cur, "v", "")
        if isinstance(v, str):
            return v
        return fmt_num(v) if v is not None else ""

    def _on_choice(self, path: str, combo: QComboBox) -> None:
        if self._filling:
            return
        why = rv.set_value(self._spec, path, str(combo.currentData() or ""))
        if why:
            self._say(why)
        # 换一样选择，底下的行可能跟着变（方孔 / 圆孔、角上 / 边上…）：排到下一轮整棵重摆（别在下拉自己的信号里拆掉它）
        QTimer.singleShot(0, self._refill)

    def _refill(self) -> None:
        self._fill()
        self._schedule()

    def _on_item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if self._filling or column != 3 or item.checkState(3) != Qt.CheckState.Checked:
            return
        rv.confirm(self._spec, str(item.data(0, _PATH_ROLE) or ""))
        self._paint_states()
        self._schedule()

    def _add(self, what: str) -> None:
        group = rv.add(self._spec, what, self._std)
        if group:
            self._fill(focus=group)
            self._schedule()

    def _drop(self) -> None:
        group = self._current_group()
        if group and rv.remove(self._spec, group):
            self._fill()
            self._schedule()

    # ------------------------------------------------------------ 能不能出图、预览

    def _say(self, text: str) -> None:
        self._result.setText(str(text or ""))

    def _schedule(self) -> None:
        self._timer.start()

    def _refresh(self, keep_note: bool = False) -> None:
        status = rv.status(self._spec, self._std)
        self._can_draw = status.can_draw          # 「出图」不灰（主色键灰着和亮着一个样）：点了画不了就把原因写在旁边
        said = status.said
        if keep_note and self._note:
            said = " ".join(s for s in (self._note, said) if s)
        self._say(said)
        picture = None
        if status.built is not None and status.built.ok:
            try:
                from bll.dwg import draw
                from bll.dwg.draw.picture import picture_of

                built = status.built
                if self._std_preview is not self._std:     # 预览按公共格式那一份标准摆
                    other = draw.build(self._spec, self._std_preview)
                    built = other if other.ok else built
                picture = picture_of(draw.to_doc(built))
            except Exception:  # noqa: BLE001 - 预览画不出不拦人改参数；出图那一步另有自检
                log.exception("手画图转绘：预览没画成")
        self._preview.set_picture(picture)

    def specs(self) -> list:
        """每一页那一片确认过的参数：[(这一片叫什么, 参数)]（客户 CAD 直接读的才有；别的回空表）。"""
        if not self._own_specs:
            return []
        self._pages[self._page_no]["spec"] = copy.deepcopy(self._spec)
        return [(str(p.get("title") or ""), copy.deepcopy(p["spec"])) for p in self._pages]

    def _accept(self) -> None:
        if self._reading:
            self._say("正在读这一页图上的尺寸")
            return
        # 还停在某个输入框里的那一格先收下（点键不一定让输入框先失焦）
        for path, edit in list(self._edits.items()):
            if edit.hasFocus():
                self._on_edit(path, edit)
        self._timer.stop()
        self._refresh()
        if not self._can_draw:
            return
        if self._own_specs:
            self._pages[self._page_no]["spec"] = copy.deepcopy(self._spec)
            for i, page in enumerate(self._pages):
                if not rv.status(page["spec"], self._std).can_draw:
                    if self._page_box is not None:
                        self._page_box.setCurrentIndex(i)
                    self._switch_page()
                    return
        self.accept()

    # ------------------------------------------------------------ 多张图（2026-12-10）

    def _set_page_image(self, png: bytes) -> None:
        pix = QPixmap()
        if png and pix.loadFromData(png) and not pix.isNull():
            self._viewer.set_pixmap(pix)

    def _set_reading(self, reading: bool) -> None:
        """正在重读某一页：表与键先冻着（读完整个重摆），「出图」不亮。"""
        self._reading = reading
        self._tree.setEnabled(not reading)
        self._adds.setEnabled(not reading)
        if reading:
            self._say("正在读这一页图上的尺寸")

    @staticmethod
    def _read_page(png: bytes, std) -> object:
        from bll.dwg import sketch_read

        return sketch_read.read_sketch([png], std)

    def _switch_page(self, _i: int = 0) -> None:
        if self._reading or self._closing:
            return
        i = self._page_box.currentIndex()
        if i < 0 or i >= len(self._pages) or i == self._page_no:
            return
        if self._own_specs:
            # 各片的参数各自留着：换走之前先存下这一片改的，换来的那一片照它自己的摆
            self._pages[self._page_no]["spec"] = copy.deepcopy(self._spec)
            self._page_no = i
            self._set_page_image(self._pages[i].get("png") or b"")
            self._spec = copy.deepcopy(self._pages[i]["spec"])
            self._fill()
            self._refresh(keep_note=True)
            return
        self._page_no = i
        self._set_page_image(self._pages[i]["png"])
        self._set_reading(True)
        try:
            from activity import upload_tasks

            if upload_tasks.SYNC:
                self._on_reread(self._read_page(self._pages[i]["png"], self._std))
                return
        except Exception:  # noqa: BLE001 - 判不出测试缝就照真跑
            pass
        worker = _RereadWorker(self._pages[i]["png"], self._std, self)
        self._reread = worker
        worker.done.connect(self._on_reread)
        worker.finished.connect(self._on_reread_finished)
        worker.start()

    def _on_reread(self, got) -> None:
        """那一页读回来了：参数表照新读到的那一份整个重摆（图上读来的数一律待核，同第一次读）。"""
        if self._closing:
            return
        self._set_reading(False)
        if getattr(got, "stopped", False):
            self._say("已停下来了，这一页的数没有重读。")
            return
        self._spec = copy.deepcopy(getattr(got, "spec", None) or rv.blank())
        self._note = str(getattr(got, "said", "") or "")
        self._fill()
        self._refresh(keep_note=True)

    def _on_reread_finished(self) -> None:
        worker, self._reread = self._reread, None
        if worker is not None:
            worker.deleteLater()

    def reject(self) -> None:
        """关窗：正在重读的那条线程先请停、等它停（析构一条还在跑的 QThread 进程当场就没了）。"""
        self._closing = True
        worker = self._reread
        if worker is not None and worker.isRunning():
            worker.requestInterruption()
            worker.wait(30000)
        super().reject()
