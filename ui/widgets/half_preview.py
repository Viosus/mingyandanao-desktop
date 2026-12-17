"""半屏预览窗（2026-12-16 用户：「双击任何文件以后默认半屏预览」）。

定位
----
- 一扇**不模态**的窗（`Qt.Window`，挂在发起那一页所在的那扇窗名下：浮在它上面、不另占任务栏、那扇窗最小化时跟着藏），
  第一次露面摆在那扇窗所在屏幕**工作区的右半边**，左半边照常操作；再双击别的文件就在**同一扇窗里换着看**
  （`preview_window` 单例；发起的窗换了——比如从单独窗口里的页双击——旧的那扇收掉、在新的那扇窗名下另起一扇）。
  人挪过、拉过大小之后再换文件不挪它；关掉之后下一次重新摆回右半边。
- 里面三种：PDF / 图片走 `doc_viewer.DocViewer`（能转能缩能画、按页找字点亮、按矩形点亮，同原来那扇最大化的预览窗）；
  表格只读格子（一张工作表一个页签，`bll/widgets/preview_kind.sheets_of` 读的，每张最多两千行六十列）；Word / 文字看字
  （`preview_kind.text_of`）。原先那两扇模态的 `table_preview_dialog` / `text_preview_dialog`（2026-12-07）并进来、删了。
  CAD 与认不出的不进这扇窗（调用方交给 CAD 程序 / 电脑上的程序，`activity/file_preview.py`）。
- 窗上只有名字、数据、结果（铁律 12）：窗题「预览：<名字>」、工具条与底下那几颗键（名字）、格子与正文（数据）、
  「第 N / M 页」、上一个动作的结果。

口径
----
- 换文件之前先停上一份的渲染线程（`DocViewer.set_pdf` / `set_pixmap` / `clear` 里的 `shutdown`，等到停）；
  上一份排队回来的渲染与找字结果由 `DocViewer._stale` 挡掉；换下来的那一套表格页签 `deleteLater`（F6-5：不攒）。
- 关窗 = 停渲染线程 + 整扇窗 `deleteLater`（closeEvent 里自己做，不用 `WA_DeleteOnClose`）；下一次双击另起一扇。
  程序退出时壳层 `closeEvent` 调 `close_all()`：渲染线程不挂在窗底下，析构一条还在跑的 QThread 就是 0xC0000409。
- **文件一个字节都不动**：这个模块里没有写文件的路（同 `doc_viewer`，`tests/test_pdf_highlight_readonly.py` 一起扫）。
- 点亮的结果（找字在线程里跑）：窗不模态，调用方不能「exec 完再问」——`on_highlight(回调)` 在找字跑完那一下把那半句交回去，
  只认最近一次装进来的那一份（换了文件、关了窗就不再回）。不露面的调用方（离屏用例）自己 `wait_for_highlight()`。
- Win7（PySide2 / Qt5.15）：`QWidget.screen()` 5.14 起有，取不到按窗口中心 `screenAt`、再退主屏；只用 QtCore / QtGui / QtWidgets。
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import (QHBoxLayout, QPlainTextEdit, QPushButton, QStackedWidget, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from bll.widgets.theme import T
from bll.widgets.viewer_text import docx_title, highlight_said
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.doc_viewer import DIALOG_TOOLS, DocViewer, _alive
from ui.widgets.min_rows import keep_lines, keep_rows

#: 表格 / 文字那两页底下那两颗键（名字；PDF 与图片的在 `DocViewer` 工具条上）
OPEN_NAME = "用电脑程序打开"
CLOSE_NAME = "关闭"

#: 眼前这一扇（没有就是 None）
_INSTANCE = None


def _log(msg: str) -> None:
    print(f"[half_preview] {msg}", file=sys.stderr, flush=True)


def right_half(avail: QRect) -> QRect:
    """一块屏工作区的右半边（宽是奇数时多出来的那一像素给右半边）。"""
    half = avail.width() // 2
    return QRect(avail.x() + half, avail.y(), avail.width() - half, avail.height())


def _screen_of(widget):
    """这扇窗在哪块屏上：`QWidget.screen()`（Qt 5.14 起），取不到按窗口中心找，再退主屏。"""
    from PySide6.QtGui import QGuiApplication

    if widget is not None:
        try:
            screen = widget.screen()
            if screen is not None:
                return screen
        except (AttributeError, RuntimeError):
            pass
        try:
            screen = QGuiApplication.screenAt(widget.frameGeometry().center())
            if screen is not None:
                return screen
        except (AttributeError, RuntimeError):
            pass
    return QGuiApplication.primaryScreen()


class HalfPreview(QWidget):
    """右半屏那扇预览窗。用 `preview_window(parent)` 拿，别自己建（同一时刻只许有一扇）。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self.setObjectName("halfPreview")
        self.setWindowTitle(docx_title(""))
        self._kind = ""                 # pdf / image / table / text
        self._path = ""
        self._name = ""
        self._needle = ""
        self._on_note = None
        self._target = QRect()
        self._closing = False
        self.tabs = None
        self.tables: list = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(T.px(6), T.px(6), T.px(6), T.px(6))
        lay.setSpacing(T.px(4))
        self._stack = QStackedWidget(self)
        lay.addWidget(self._stack, 1)

        # PDF / 图片：同原来那扇预览窗的查看器与工具条
        self.viewer = DocViewer(self._stack, tools=DIALOG_TOOLS)
        self.viewer.open_external_requested.connect(self._open_external)
        self.viewer.close_requested.connect(self.close)
        self.viewer.highlight_finished.connect(self._on_highlight_finished)
        self._stack.addWidget(self.viewer)

        # 表格：一张工作表一个页签（换文件时整套换掉）
        self._table_page = QWidget(self._stack)
        self._table_col = QVBoxLayout(self._table_page)
        self._table_col.setContentsMargins(0, 0, 0, 0)
        self._table_col.addLayout(self._bottom_row())
        self._stack.addWidget(self._table_page)

        # 文字
        self._text_page = QWidget(self._stack)
        text_col = QVBoxLayout(self._text_page)
        text_col.setContentsMargins(0, 0, 0, 0)
        self.text = QPlainTextEdit(self._text_page)
        self.text.setObjectName("halfPreviewText")
        self.text.setReadOnly(True)
        keep_lines(self.text, 12)
        text_col.addWidget(self.text, 1)
        text_col.addLayout(self._bottom_row())
        self._stack.addWidget(self._text_page)

        # 下限压低：1024 宽的屏右半边也就 512，下限比它大的话窗会伸出屏幕右边
        self.setMinimumSize(T.px(320), T.px(240))
        wire_button_cursors(self)

    def _bottom_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addStretch(1)
        external = QPushButton(OPEN_NAME)
        set_btn_role(external, "ghost")
        external.clicked.connect(self._open_external)
        row.addWidget(external)
        close = QPushButton(CLOSE_NAME)
        set_btn_role(close, "ghost")
        close.clicked.connect(self.close)
        row.addWidget(close)
        return row

    # ------------------------------------------------------------ 看什么

    def kind(self) -> str:
        return self._kind

    def path(self) -> str:
        return self._path

    def name(self) -> str:
        return self._name

    def page_count(self) -> int:
        return self.viewer.page_count() if self._kind in ("pdf", "image") else 0

    def current_page(self) -> int:
        return self.viewer.current_page() if self._kind in ("pdf", "image") else 0

    # ------------------------------------------------------------ 装内容

    def _loaded(self, kind: str, path, name: str) -> None:
        self._kind = kind
        self._path = str(path or "")
        self._name = str(name or "") or Path(self._path).name
        self.setWindowTitle(docx_title(self._name))

    def _drop_table(self) -> None:
        """换下来的表格页签交给 Qt 收（几千格的表不攒在窗里）。"""
        tabs, self.tabs = self.tabs, None
        self.tables = []
        if tabs is not None:
            try:
                self._table_col.removeWidget(tabs)
                tabs.hide()
                tabs.deleteLater()
            except RuntimeError:
                pass

    def _leave_viewer(self) -> None:
        """要摆表格 / 文字了：停掉渲染线程、放掉整页的图。"""
        self._on_note = None
        self._needle = ""
        self.viewer.clear()

    def show_pdf(self, path, *, name: str = "", page=None, highlight: str = "", rects=()) -> tuple:
        """装一份 PDF：停到 `page`、在那一页（没给页就每一页）找 `highlight` 点亮、在那一页点亮 `rects`。
        返回 (成败, 一句)；没成时窗里是空的、工具条右边那一格写着原因。"""
        self._on_note = None
        self._drop_table()
        self.text.clear()
        self._stack.setCurrentWidget(self.viewer)
        shown = str(name or "") or Path(str(path)).name
        ok, why = self.viewer.set_pdf(path, page=page, highlight=highlight, rects=rects)
        if not ok:
            self._needle = ""
            self._loaded("", "", shown)
            why = why or "这份 PDF 打不开。"
            self.viewer._hint.setText(why)                  # noqa: SLF001 - 结果那一格
            return False, why
        self._needle = str(highlight or "").strip()
        self._loaded("pdf", path, shown)
        self.viewer._hint.setText("")                       # noqa: SLF001
        return True, f"已预览 {shown}"

    def show_image(self, path, *, name: str = "", rects=()) -> tuple:
        """装一张图片（按 EXIF 摆正，`rects` 只画在视图上）。返回 (成败, 一句)；读不出时窗里原来那份不动。"""
        shown = str(name or "") or Path(str(path)).name
        ok, said = self.viewer.set_image_path(path, rects=rects)
        if not ok:
            return False, said
        self._on_note = None
        self._needle = ""
        self._drop_table()
        self.text.clear()
        self._stack.setCurrentWidget(self.viewer)
        self._loaded("image", path, shown)
        self.viewer._hint.setText("")                       # noqa: SLF001
        return True, f"已预览 {shown}"

    def show_table(self, name: str, sheets, *, path: str = "") -> str:
        """装一份表格：sheets = [(工作表名, 格子)]（`bll/widgets/preview_kind.sheets_of` 读好的）。返回一句。"""
        self._leave_viewer()
        self._drop_table()
        self.text.clear()
        tabs = QTabWidget(self._table_page)
        tabs.setObjectName("halfPreviewTabs")
        tables: list = []
        for sheet_name, cells in sheets or []:
            table = QTableWidget()
            table.setObjectName("tablePreviewSheet")
            table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            table.setRowCount(len(cells))
            table.setColumnCount(max((len(r) for r in cells), default=0))
            for i, row in enumerate(cells):
                for j, value in enumerate(row):
                    if value:
                        table.setItem(i, j, QTableWidgetItem(str(value)))
            keep_rows(table)
            tables.append(table)
            tabs.addTab(table, sheet_name or f"第 {len(tables)} 张")
        self._table_col.insertWidget(0, tabs, 1)
        self.tabs, self.tables = tabs, tables
        self._stack.setCurrentWidget(self._table_page)
        self._loaded("table", path, name)
        return f"已预览 {self._name}"

    def show_text(self, name: str, text: str, *, path: str = "") -> str:
        """装一份文字（Word / 老版 Word / RTF / 文本，`preview_kind.text_of` 读好的）。返回一句。"""
        self._leave_viewer()
        self._drop_table()
        self.text.setPlainText(str(text or ""))
        self._stack.setCurrentWidget(self._text_page)
        self._loaded("text", path, name)
        return f"已预览 {self._name}"

    # ------------------------------------------------------------ 点亮

    @property
    def hits(self) -> int:
        return int(self.viewer.hits)

    def highlight_done(self) -> bool:
        return self.viewer.highlight_done()

    def wait_for_highlight(self, ms: int = 2000) -> int:
        """等找字出结果（只给不露面的调用方用：离屏用例）。返回点亮了几处。"""
        if not self._needle or self._kind != "pdf":
            return self.hits
        return self.viewer.wait_for_highlight(ms)

    def highlight_note(self) -> str:
        """接在结果后面的那半句（没要点亮回空串；没找完不说找不到，`viewer_text.highlight_said`）。"""
        if not self._needle or self._kind != "pdf":
            return ""
        return highlight_said(self._needle, self.hits, self.viewer.highlight_done())

    def on_highlight(self, callback) -> None:
        """找字跑完时把那半句交给 `callback(那半句)`（一次）。没要点亮、或已经找完了，不登记（调用方当场问 `highlight_note`）。"""
        if self._needle and self._kind == "pdf" and not self.viewer.highlight_done():
            self._on_note = callback
        else:
            self._on_note = None

    def _on_highlight_finished(self) -> None:
        callback, self._on_note = self._on_note, None
        if callback is None:
            return
        try:
            callback(self.highlight_note())
        except RuntimeError:
            pass                    # 那一页 / 那条提示已经被 Qt 收了：话没处说就算了

    # ------------------------------------------------------------ 露面与收

    def place(self) -> None:
        """摆到发起那扇窗所在屏幕工作区的右半边（`_target`；露面之后再按系统边框收一收，`_fit_frame`）。"""
        screen = _screen_of(self.parentWidget() or self)
        if screen is None:
            return
        self._target = right_half(screen.availableGeometry())
        self.setGeometry(self._target)

    def _fit_frame(self) -> None:
        """`setGeometry` 管的是不带标题栏与边框的那一块；露面之后按系统边框收进去，整扇窗（连标题栏）正好是右半边。"""
        if self._target.isNull():
            return
        frame, inner = self.frameGeometry(), self.geometry()
        left, top = inner.x() - frame.x(), inner.y() - frame.y()
        right, bottom = frame.right() - inner.right(), frame.bottom() - inner.bottom()
        if left or top or right or bottom:
            self.setGeometry(self._target.adjusted(left, top, -right, -bottom))

    def present(self, *, show: bool = True) -> None:
        """露面：原来藏着就先摆到右半边；最小化着就还原；抬到最前。`show=False`（离屏用例）只摆不露面。"""
        if self.isHidden():
            self.place()
            if not show:
                return
            self.show()
            self._fit_frame()
        elif not show:
            return
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()

    def shutdown(self) -> None:
        """停渲染线程、等到停（可重复调）。"""
        self._on_note = None
        try:
            self.viewer.shutdown()
        except RuntimeError:
            pass

    def dispose(self) -> None:
        """收掉这一扇：停线程、藏起来、交给 Qt 删。"""
        global _INSTANCE
        if self._closing:
            return
        self._closing = True
        if _INSTANCE is self:
            _INSTANCE = None
        self.shutdown()
        try:
            self.hide()
            self.deleteLater()
        except RuntimeError:
            pass

    def _open_external(self) -> None:
        from bll.files_open import open_file

        if not self._path:
            return
        _ok, said = open_file(self._path)
        if self._kind in ("pdf", "image"):
            self.viewer._hint.setText(said)                 # noqa: SLF001 - 结果那一格

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.close()
        elif self._kind in ("pdf", "image") and key in (Qt.Key.Key_PageDown, Qt.Key.Key_Right):
            self.viewer.step_page(1)
        elif self._kind in ("pdf", "image") and key in (Qt.Key.Key_PageUp, Qt.Key.Key_Left):
            self.viewer.step_page(-1)
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802
        super().closeEvent(event)
        if event.isAccepted():
            self.dispose()


def current():
    """眼前那一扇（没有、已经收了都是 None）。"""
    w = _INSTANCE
    if w is None or not _alive(w) or w._closing:              # noqa: SLF001 - 同一个模块
        return None
    return w


def _anchor_of(parent):
    if parent is None:
        return None
    try:
        return parent.window()
    except (AttributeError, RuntimeError):
        return None


def preview_window(parent=None) -> HalfPreview:
    """拿那一扇预览窗：有就用它（换着看），没有就在 `parent` 所在那扇窗名下新起一扇。
    发起的那扇窗换了（单独窗口里的页、眼睛的小窗），旧的收掉、在新的名下另起——同一时刻只有一扇。"""
    global _INSTANCE
    anchor = _anchor_of(parent)
    w = current()
    if w is not None:
        try:
            same = w.parentWidget() is anchor
        except RuntimeError:
            same = False
        if same:
            return w
        w.dispose()
    w = HalfPreview(anchor)
    _INSTANCE = w
    return w


def close_all() -> None:
    """收掉那一扇（壳层关窗、离屏用例收尾）：停渲染线程、等到停。"""
    global _INSTANCE
    w = current()
    _INSTANCE = None
    if w is not None:
        try:
            w.dispose()
        except RuntimeError as exc:
            _log(f"收预览窗没成：{exc!r}")
