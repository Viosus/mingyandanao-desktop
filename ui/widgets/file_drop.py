"""拖进对话的文件卡片。

定位（2026-08-28 用户反馈第 2 条）：「会话里需要能直接放入文件，放入文件需要有
两个选项，一个是直接放入，一个是打开已经联通的客户数据库/文件夹」。
**第二个选项（`SourcePicker`：把已链接的本机 / 共享盘目录扫成一棵树让人挑）2026-09-15 删掉**
——用户「把整个应用里面所有链接本地盘的接口全都弃用，这些带来的遗留问题太多了」。
那条链的头是「系统去翻某个本机目录」，正是要弃用的接口；现在对话页「文件」按钮走
QFileDialog 当场选，尾巴（登记 + 上云）一个不少。

两条口径：

1. **人主动拖进来的文件不套 AI 确认卡片**。确认卡片（橙色）是给「AI 发起的写
   操作」用的，用在人自己拖的文件上属于误用——是他自己拖的，不是模型偷偷干的。
   所以这里用对话页的青色，按钮直白写「解析入库 / 只登记档案 / 取消」。
2. **只登记档案** 这个选项必须有：扫描件、手绘图、认不出格式的东西，都不该自动
   解析入库（qwen-vl 会编造公司名，见 CLAUDE.md），但档案该留——留了 sha256
   将来能追溯是哪一份文件。

PDF 选页（2026-10-24 用户「ai对话里需要有这个功能」）：PDF 不止一页时文件名下面多一格「页：全部（N 页）」，
点开是整理页那扇平铺选页的窗（`pdf_pages_dialog.py`，资源管理器那一套选法）。选了之后明言AI 读、转、核对这一份
都只用那几页（对话页把它记进这个会话的文件名单，`bll/ai/file_tools._page_map` 取件时抽页）。按完「让 AI 读」
那一格照旧点得开，改了下一句起照新的读。只管 AI 读哪几页；「解析入库」照旧读整份。

右键两种卡片都有「另存为…」（2026-10-26 用户「右键任何文件都可以跳出另存为功能」）：放进来的那份按它的本机路径、
做好的那份按刚写出来的路径（不在了按 file_id 从库里取回），做法在 `activity/save_as.py`，结果写在卡片下面那一行。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.styles.loader import mark_card, set_btn_role, wire_button_cursors
from ui.widgets.tips import data_tip

_FMT_ZH = {
    "xls": "老版 Excel", "xlsx": "Excel", "docx": "Word", "dxf": "DXF 图纸",
    "pdf_text": "PDF（有文字层）", "pdf_scan": "PDF（扫描件）",
    "dwg": "DWG 图纸", "image": "图片", "unknown": "认不出的格式",
    # 2026-10-04 换成按内容判档（sniff）之后多出来的几档
    "pdf_vector": "PDF（矢量图纸）", "pdf_scan_marked": "PDF（扫描件，上面描过线）",
    "csv": "CSV 表格", "doc": "老版 Word", "text": "文本", "xls_html": "网页表格改名的假 Excel",
    "rtf": "RTF 文档", "xml_sheet": "Excel 2003 XML 表格",      # 2026-10-25 老格式
}
_KIND_ZH = {
    "contract": "合同", "material_list": "料单", "task_sheet": "任务单", "base_sheet": "底单",
    "drawing": "图纸", "quote": "报价", "unknown": "未分类",
}


def describe_file(path: str | Path) -> tuple[str, str, str]:
    """(格式, 文档类型, 一行数据：格式 · 从文件名看像什么 · 大小)。认不出的如实说，不猜。

    2026-09-28 铁律 12：原先后面还接一句「扫描件与图片不能自动解析入库；点「让 AI 读」……」
    ——那是「解析入库」为什么灰着的说明 + 下一步，两样都不许再写。灰着就是灰着。

    2026-10-04（卡顿与瘦身 W06）：判档换成 `sniff_fmt`（pdfium），不再走 `registry.detect_format`
    ——后者拿 pdfplumber 抽第 1 页文字，而这张卡片是在界面线程上建的：2.37 MB 的矢量图纸 PDF
    实测卡 4.1 秒，还判成了「扫描件」。
    """
    from bll.sources.scanner import classify_doc_kind

    p = Path(path)
    fmt = sniff_fmt(p)
    kind = classify_doc_kind(p.name)

    fmt_zh = _FMT_ZH.get(fmt, fmt)
    kind_zh = _KIND_ZH.get(kind, kind)
    size_mb = 0.0
    try:
        size_mb = p.stat().st_size / (1024 * 1024)
    except OSError:
        pass

    bits = [fmt_zh]
    bits.append(f"看文件名像{kind_zh}" if kind != "unknown" else "从文件名看不出是什么单据")
    if size_mb >= 0.1:
        bits.append(f"{size_mb:.1f} MB")
    return fmt, kind, "　·　".join(bits)


class FileDropCard(QFrame):
    """消息流里的一张文件卡片：文件名 + 判读 + 三个按钮。"""

    #: (动作, 路径)。动作取 parse / register / cancel
    decided = Signal(str, str)
    #: PDF 选的页变了（2026-10-24）
    pages_changed = Signal()

    def __init__(self, path: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("fileDropCard")
        mark_card(self)
        self._path = path

        fmt, _kind, detail = describe_file(path)
        #: 判出来的格式与那一行判读：对话页问「挂到哪一单」时直接拿这两样，不再判第二遍
        self.fmt = fmt
        self.detail = detail
        self._can_parse = _can_parse(fmt)

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(14), T.px(12), T.px(14), T.px(12))
        col.setSpacing(T.px(6))

        name = QLabel(Path(path).name)
        name.setObjectName("fileDropName")
        name.setWordWrap(True)
        col.addWidget(name)

        info = QLabel(detail)
        info.setObjectName("fileDropInfo")
        info.setWordWrap(True)
        col.addWidget(info)

        where = QLabel(str(Path(path).parent))
        where.setObjectName("fileDropPath")
        where.setWordWrap(True)
        col.addWidget(where)

        #: 几页（不止一页的 PDF 才有那一格）；选了哪几页（从 0 数，None = 整份）
        self.page_total = 0
        self._pages: tuple[int, ...] | None = None
        self._pages_btn: QPushButton | None = None
        #: 对话页登记成了之后记 (会话, 文件编号)：卡片上再改选页时对话页按它改名单（`chat_activity._on_card_pages`）
        self.registered = None
        if fmt.startswith("pdf"):
            self.page_total = _pdf_pages(path)
        if self.page_total > 1:
            btn = QPushButton(self._pages_text())
            btn.setObjectName("fileDropPages")
            set_btn_role(btn, "ghost")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            data_tip(btn, btn.text())           # 选的页多了按钮写不下，悬停摆全文（数据）
            btn.clicked.connect(self._open_pages)
            col.addWidget(btn, 0, Qt.AlignmentFlag.AlignLeft)
            self._pages_btn = btn

        row = QHBoxLayout()
        row.setSpacing(T.px(8))
        row.addStretch()

        # **主按钮是「让 AI 读」**（2026-09-20 用户拍板）：它干的就是原先「只登记档案」
        # 那件事——登记进档案、上云、拿到 file_id——**替掉了那个按钮**。
        # 为什么这才该是高亮的那个：人在对话里放文件，十次有九次是想让 AI 看看它，
        # 而「解析入库」是把内容写成业务数据（料单行、合同价档）、会改库、还会牵出
        # 「挂到哪一单」这一串后果。**把重的那个做成主按钮，等于引着人去点它。**
        # 两颗键都不带悬停说明、灰着也不说为什么（2026-09-28 铁律 12）
        self._read_btn = QPushButton("让 AI 读")
        set_btn_role(self._read_btn, "primary")
        self._read_btn.clicked.connect(lambda: self._decide("register"))
        row.addWidget(self._read_btn)

        # 末尾的「…」是实话：点它会先问一句「解析出来的数据挂到哪一单」再开工
        self._parse_btn = QPushButton("解析入库…")
        set_btn_role(self._parse_btn, "ghost")
        self._parse_btn.setEnabled(self._can_parse)
        self._parse_btn.clicked.connect(lambda: self._decide("parse"))
        row.addWidget(self._parse_btn)

        cancel = QPushButton("取消")
        set_btn_role(cancel, "muted")
        cancel.clicked.connect(lambda: self._decide("cancel"))
        row.addWidget(cancel)

        col.addLayout(row)
        self._buttons = (self._read_btn, self._parse_btn, cancel)
        wire_button_cursors(self)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        """右键这张卡片：「另存为…」放进来的这一份（见文件头）。"""
        from activity.save_as import SaveItem, popup

        popup(self, event.globalPos(), [SaveItem(name=Path(self._path).name, path=self._path)],
              say=self._say_saved)
        event.accept()

    def _say_saved(self, text: str) -> None:
        """另存为的结果写在卡片最下面一行（不碰那三颗键：还没点过的照样能点）。"""
        label = getattr(self, "_saved", None)
        if label is None:
            label = QLabel("")
            label.setObjectName("fileDropInfo")
            label.setWordWrap(True)
            self.layout().addWidget(label)
            self._saved = label
        label.setText(text)

    def _decide(self, action: str) -> None:
        for b in self._buttons:
            b.setEnabled(False)
        self.decided.emit(action, self._path)

    def is_undecided(self) -> bool:
        """三颗键都还没点过（对话页发消息时把这种卡片按「让 AI 读」处理，2026-10-14）。"""
        return self._read_btn.isEnabled()

    def decide(self, action: str) -> None:
        """程序替人点一下（同点那颗键，键一样灰掉）。发消息时还没点的卡片走这里。"""
        self._decide(action)

    def set_result(self, text: str) -> None:
        """把处理结果写回卡片（人话，不是异常）。选页那一格不藏：登记了之后照样能改。"""
        for b in self._buttons:
            b.hide()
        done = QLabel(text)
        done.setObjectName("fileDropInfo")
        done.setWordWrap(True)
        self.layout().addWidget(done)

    def pages(self) -> list[int] | None:
        """选了哪几页（从 0 数、照原件先后）；整份 = None。"""
        return list(self._pages) if self._pages else None

    def set_pages(self, pages) -> None:
        """只要这几页（None / 全选 = 整份）。真变了才发 `pages_changed`。"""
        total = self.page_total
        if total <= 1 or self._pages_btn is None:
            return
        want = tuple(sorted({int(i) for i in (pages or ()) if 0 <= int(i) < total}))
        new = want if want and len(want) < total else None
        if new == self._pages:
            return
        self._pages = new
        text = self._pages_text()
        self._pages_btn.setText(text)
        data_tip(self._pages_btn, text)
        self.pages_changed.emit()

    def _pages_text(self) -> str:
        """那一格上的字（数据：选了哪几页）。同整理页那个框的写法。"""
        from bll.formats.sheet_pick import pages_text

        if not self._pages:
            return f"页：全部（{self.page_total} 页）"
        return f"页：{pages_text(self._pages, self.page_total)}（共 {self.page_total} 页）"

    def _open_pages(self) -> None:
        """平铺选页的窗。确定了才改；取消什么都不动。"""
        from PySide6.QtWidgets import QDialog

        from ui.widgets.pdf_pages_dialog import PdfPagesDialog

        dlg = PdfPagesDialog(self._path, selected=self._pages, display_name=Path(self._path).name,
                             parent=self.window())
        try:
            if dlg.exec() == QDialog.DialogCode.Accepted:
                self.set_pages(dlg.pages())
        finally:
            dlg.deleteLater()


class FileResultCard(QFrame):
    """AI 在对话里**做出来**的那份文件：文件名 + 一句说明 + 「打开」。

    定位（2026-09-20 用户「可以在会话中给到用户加工好的文件」）：在此之前转格式那几条
    出口只在工具结果里留一句「已导出到 <路径>」——而 2026-09-15 起「打开导出目录」
    那一族按钮全删了，用户拿着那句话**没有任何办法打开它**，等于没交付。

    两条口径：
    - **优先按刚写出来的那条路径打开**（同格式页 `_open_product`：产物就在这台机器上，
      刚写完，不必绕一趟云端）；路径不在了再按 file_id 走 `local_path_for` 取件。
    - 打不开要**说人话**（铁律 6）：没装对应程序、文件被占用，每种都有一句中文，
      异常只进日志。
    """

    def __init__(self, name: str, note: str = "", *, file_id: int | None = None,
                 path: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("fileDropCard")
        mark_card(self)
        self._file_id = file_id
        self._path = path
        self._name = str(name or "")

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(14), T.px(12), T.px(14), T.px(12))
        col.setSpacing(T.px(6))

        head = QLabel(f"给你做好的文件：{name}")
        head.setObjectName("fileDropName")
        head.setWordWrap(True)
        col.addWidget(head)

        if note:
            info = QLabel(note)
            info.setObjectName("fileDropInfo")
            info.setWordWrap(True)
            col.addWidget(info)

        row = QHBoxLayout()
        row.setSpacing(T.px(8))
        row.addStretch()
        self._open_btn = QPushButton("打开")
        set_btn_role(self._open_btn, "primary")
        self._open_btn.clicked.connect(self._open)
        row.addWidget(self._open_btn)
        col.addLayout(row)

        self._said = QLabel("")
        self._said.setObjectName("fileDropInfo")
        self._said.setWordWrap(True)
        self._said.hide()
        col.addWidget(self._said)
        wire_button_cursors(self)

    def _open(self) -> str:
        """打开这份文件。返回那句中文（离屏测试拿它当返回值）。"""
        from bll.files_open import open_file

        path = self._path
        if not path or not Path(path).exists():
            if self._file_id is None:
                said = "这份文件已经不在了，也没有库里的编号可以重新取回。"
                self._say(said)
                return said
            from bll.files_open import local_path_for

            path, why = local_path_for(int(self._file_id))
            if not path:
                self._say(why)
                return why
        _ok, said = open_file(path)
        self._say(said)
        return said

    def _say(self, text: str) -> None:
        self._said.setText(text)
        self._said.show()

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        """右键这张卡片：「另存为…」做好的这一份（刚写出来的路径还在就拷它，不在了按 file_id 取回）。"""
        from activity.save_as import SaveItem, popup

        path = self._path if self._path and Path(self._path).exists() else ""
        popup(self, event.globalPos(),
              [SaveItem(name=self._name or Path(self._path).name, file_id=self._file_id, path=path)],
              say=self._say)
        event.accept()


def _pdf_pages(path: str | Path) -> int:
    """这份 PDF 几页；数不出来是 0（那就不摆选页那一格）。"""
    try:
        from bll.formats.pdf_rotate import page_count

        return int(page_count(path) or 0)
    except Exception:  # noqa: BLE001 - 数不出页就当没得选，不拦着放文件
        return 0


def _can_parse(fmt: str) -> bool:
    from bll.sources.scanner import can_auto_parse

    return can_auto_parse(fmt)


def sniff_fmt(path: str | Path) -> str:
    """按内容判档（`bll.formats.sniff`，pdfium，毫秒级），换成导入那一侧认的老格式名
    （`config/sources.yaml` 的 `auto_parse` 与上面的 `_FMT_ZH` 都按这套词写着）。

    换名只此一处：`bll.parsers.registry.legacy_kind`（2026-10-04 W09 收回去的——这里原先自己抄了
    一份，核对框 `bll/check/from_files.read_into` 也抄了一份）。`pdf_vector`、`pdf_scan_marked`
    在 `auto_parse` 里没有，「解析入库」于是灰着——矢量图纸交给任务单解析器只会存出一张空壳任务单。
    """
    from bll.formats.sniff import sniff
    from bll.parsers.registry import legacy_kind

    return legacy_kind(sniff(path), path)
