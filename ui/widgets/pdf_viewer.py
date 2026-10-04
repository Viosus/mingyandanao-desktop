"""应用内 PDF 预览弹窗（接单页「文件」页签，2026-09-04）。

用 Qt 自带的 QtPdf / QPdfView：随 PySide6 6.11 一起装着，零外部依赖。合同 PDF、
CAD 导出的 PDF 在弹窗里直接翻，不跳出程序（用户要求：所有东西在同一个页面里完成）。

- 中文路径：QPdfDocument.load 走 QString，没有 cv2.imread 那个坑（铁律 7）。
- 打不开就如实说，并留「用系统程序打开」的退路（铁律 3 / 6）。
- 工具栏上那几颗 2026-09-26 起是画出来的图标键；悬停与读屏名**只是名字**（「上一页」「放大」），
  2026-09-28 铁律 12 起不再接「：一句说明」。界面文字本身仍是纯文字（铁律 5）。
- 装了残缺 Qt（没有 QtPdf 模块）的机器：`available()` 返回 False，调用方退回系统程序。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from ui.styles.loader import wire_button_cursors
from ui.widgets.line_icons import IconButton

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
        return False, "这台机器的界面库不带 PDF 预览，改用系统程序打开。"
    return True, ""


class PdfPreviewDialog(QDialog):
    """翻页 + 缩放的 PDF 预览。`ok` 为 False 时 `why_not` 里是中文原因。"""

    def __init__(self, path: str | Path, parent: QWidget | None = None, *,
                 page: int | None = None, highlight: str = "") -> None:
        """`highlight` 是要在页上点亮的那串字（玻璃编号、单号这类）。

        **高亮是画在视图上的，绝不碰这份 PDF**（2026-09-20 用户点名：「这个高亮不能修改
        pdf，只能是暂时的高亮」）。走的是 Qt 自带的 `QPdfSearchModel`——它把匹配处画成
        选中块，关掉窗口就没了，文件一个字节没动。**别改成往 PDF 里写注释**：
        那是在改人家的原始单据，和 `custom_form` 那条「空白表上原有的字一个都不动」
        是同一条底线；何况核对看的往往是客户回传的签章件，改一下就说不清了。
        """
        super().__init__(parent)
        self._path = Path(str(path))
        self._highlight = str(highlight or "").strip()
        self._search = None
        #: 要点亮的那一页（搜索结果回来时把视野挪到这一页上那一处）
        self._hl_page = None
        self.ok = False
        self.why_not = ""
        #: 点亮了几处。0 = 那串字在这份 PDF 里没找到（要如实说，别让人以为点亮过）
        self.hits = 0
        self.setWindowTitle(f"预览：{self._path.name}")
        self.resize(960, 720)

        col = QVBoxLayout(self)
        col.setContentsMargins(8, 8, 8, 8)
        col.setSpacing(6)

        bar = QHBoxLayout()
        self._page_label = QLabel("")
        self._page_label.setObjectName("pdfPageLabel")          # 「第 N / M 页」（数据）
        self._page_label.setProperty("class", "infoText")
        bar.addWidget(self._page_label)
        bar.addStretch()
        # 工具栏 2026-09-26 起全是图标键（翻页、适应宽度、放大缩小、外部程序打开、关闭）：
        # 键上不写字，悬停与读屏名就是名字本身（2026-09-28 铁律 12）
        prev_btn = IconButton("chevron-left", label="上一页")
        prev_btn.clicked.connect(self._prev_page)
        bar.addWidget(prev_btn)
        next_btn = IconButton("chevron-right", label="下一页")
        next_btn.clicked.connect(self._next_page)
        bar.addWidget(next_btn)
        fit = IconButton("expand", label="适应宽度")
        fit.clicked.connect(self._fit_width)
        bar.addWidget(fit)
        zoom_in = IconButton("zoom-in", label="放大")
        zoom_in.clicked.connect(self._zoom_in)
        bar.addWidget(zoom_in)
        zoom_out = IconButton("zoom-out", label="缩小")
        zoom_out.clicked.connect(self._zoom_out)
        bar.addWidget(zoom_out)
        external = IconButton("open-external", label="用系统程序打开")
        external.clicked.connect(self._open_external)
        bar.addWidget(external)
        close = IconButton("close", label="关闭")
        close.clicked.connect(self.accept)
        bar.addWidget(close)
        col.addLayout(bar)

        self._view = None
        self._doc = None
        self._hint = QLabel("")
        self._hint.setObjectName("pdfHint")                     # 打不开的原因 / 动作的结果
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
                            "或文件已损坏）。")
            return

        self._view = QPdfView(self)
        self._view.setDocument(self._doc)
        self._view.setPageMode(QPdfView.PageMode.MultiPage)
        self._view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        col.insertWidget(1, self._view, stretch=1)
        nav = self._view.pageNavigator()
        nav.currentPageChanged.connect(self._on_page_changed)
        if page is not None and 1 <= int(page) <= count:
            nav.jump(int(page) - 1, QPointF(), 0)
        self.ok = True
        self._apply_highlight(page)
        self._update_label()

    def _apply_highlight(self, page: int | None) -> None:
        """在视图上点亮那串字。**只读**：`QPdfSearchModel` 自己渲染选中块，不写文件。

        找不到不是错误——很多出处只能定位到页（任务单那一路本来就只有页码），
        那时如实在提示里说一句，**不要假装点亮过**（同本仓反复记的「假成功」那一族）。
        """
        if not self._highlight or self._view is None or self._doc is None:
            return
        try:
            from PySide6.QtPdf import QPdfSearchModel

            self._search = QPdfSearchModel(self)
            self._search.setDocument(self._doc)
            self._search.setSearchString(self._highlight)
            self._view.setSearchModel(self._search)
            # **搜索是异步的**（实测：`setSearchString` 之后当场 `count()` 恒为 0，
            # 连「合同」这种页面上明摆着的词也是 0；它在工作线程里跑，结果靠排队的信号
            # 回来，得事件循环真正转起来才有）。所以这里**不当场读 count**——
            # 当场读出来的 0 会变成一句「没在这份 PDF 里找到」的假话。
            # 接信号，`hits` 随时更新；`highlight_note()` 由调用方在 exec() 之后再问。
            self._hl_page = page
            self._search.countChanged.connect(self._on_search_count)
            self._on_hits(page)
        except Exception as exc:  # noqa: BLE001 - 点不亮不该让预览整个打不开
            import sys

            print(f"[pdf_viewer] 高亮没成: {exc!r}", file=sys.stderr, flush=True)
            self.hits = 0

    # 信号一律接绑定方法、不接捕获 self 的 lambda（2026-10-04 W05，F6-5）：lambda 挂在子控件的连接上，
    # 窗收了之后 Python 那一侧还被这些闭包拽着，整份 PDF 文档跟着留下不还

    def _prev_page(self) -> None:
        self._step(-1)

    def _next_page(self) -> None:
        self._step(1)

    def _zoom_in(self) -> None:
        self._zoom(_ZOOM_STEP)

    def _zoom_out(self) -> None:
        self._zoom(1 / _ZOOM_STEP)

    def _on_page_changed(self, *_args) -> None:
        self._update_label()

    def _on_search_count(self, *_args) -> None:
        self._on_hits(self._hl_page)

    def _on_hits(self, page: int | None) -> None:
        """搜索有结果了：记下几处，并把视野挪到**目标页上**那一处。"""
        if self._search is None or self._view is None:
            return
        self.hits = int(self._search.count())
        if not self.hits:
            return
        want = -1
        for i in range(self.hits):
            got = self._search.resultAtIndex(i)
            if page is not None and int(got.page()) == int(page) - 1:
                want = i
                break
        # 这一页上没有就退回第一处——**但话要说准**：`highlight_note` 只说点亮了几处，
        # 不说「就在你要的那一页」，那得看上面这一轮找没找到
        self._view.setCurrentSearchResultIndex(want if want >= 0 else 0)

    def wait_for_highlight(self, ms: int = 2000) -> int:
        """等搜索出结果（**只给不 exec 的调用方用**：离屏用例、先读数再决定说什么）。

        正常走 `exec()` 的那条路不必调它——模态循环一转结果自然就到了。
        """
        from PySide6.QtCore import QEventLoop, QTimer

        if not self._highlight or self._search is None or self.hits:
            return self.hits
        loop = QEventLoop()
        QTimer.singleShot(max(0, int(ms)), loop.quit)
        self._search.countChanged.connect(loop.quit)
        loop.exec()
        return self.hits

    def highlight_note(self) -> str:
        """给调用方接在提示条后面的那半句（没有要说的就返回空串）。"""
        if not self._highlight:
            return ""
        # 只说这一下做成了什么（2026-09-28 铁律 12：不接「位置要你自己看一眼」这类下一步）；
        # 「没有改这份 PDF」是事实（高亮只画在视图上），留着
        if self.hits:
            return f"　已在页上点亮「{self._highlight}」（{self.hits} 处，没有改这份 PDF）。"
        return f"　没在这份 PDF 里找到「{self._highlight}」，只停到了页。"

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
