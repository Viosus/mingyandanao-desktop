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
"""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.styles.loader import mark_card, set_btn_role, wire_button_cursors

_FMT_ZH = {
    "xls": "老版 Excel", "xlsx": "Excel", "docx": "Word", "dxf": "DXF 图纸",
    "pdf_text": "PDF（有文字层）", "pdf_scan": "PDF（扫描件）",
    "dwg": "DWG 图纸", "image": "图片", "unknown": "认不出的格式",
    # 2026-10-04 换成按内容判档（sniff）之后多出来的几档
    "pdf_vector": "PDF（矢量图纸）", "pdf_scan_marked": "PDF（扫描件，上面描过线）",
    "csv": "CSV 表格", "doc": "老版 Word", "text": "文本", "xls_html": "网页表格改名的假 Excel",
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

    def _decide(self, action: str) -> None:
        for b in self._buttons:
            b.setEnabled(False)
        self.decided.emit(action, self._path)

    def set_result(self, text: str) -> None:
        """把处理结果写回卡片（人话，不是异常）。"""
        for b in self._buttons:
            b.hide()
        done = QLabel(text)
        done.setObjectName("fileDropInfo")
        done.setWordWrap(True)
        self.layout().addWidget(done)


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


def _can_parse(fmt: str) -> bool:
    from bll.sources.scanner import can_auto_parse

    return can_auto_parse(fmt)


def sniff_fmt(path: str | Path) -> str:
    """按内容判档（`bll.formats.sniff`，pdfium，毫秒级），换成导入那一侧认的老格式名
    （`config/sources.yaml` 的 `auto_parse` 与上面的 `_FMT_ZH` 都按这套词写着）。

    换名的口径与核对框 `bll/check/from_files.read_into` 一致：sheet 再看一眼魔数分 xls / xlsx
    （`sniff.sheet_format`，判据只此一处）；CAD 图纸按 DWG 魔数分 dwg / dxf；其余几档
    （pdf_text / pdf_scan / pdf_vector / pdf_scan_marked / docx / doc / csv / text / image /
    xls_html / unknown）原名照用。`pdf_vector`、`pdf_scan_marked` 在 `auto_parse` 里没有，
    「解析入库」于是灰着——矢量图纸交给任务单解析器只会存出一张空壳任务单。
    """
    from bll.formats.sniff import _DWG_MAGIC_PREFIX, sheet_format, sniff  # noqa: PLC2701 - 同仓共用判据

    got = sniff(path)
    kind = got.kind
    if kind == "sheet":
        return sheet_format(path, got) or "xlsx"
    if kind == "drawing":
        try:
            with Path(str(path)).open("rb") as fh:
                head = fh.read(4096)
        except OSError:
            return "unknown"
        if head.startswith(_DWG_MAGIC_PREFIX):
            return "dwg"
        # sniff 认 DXF 只看几个词（SECTION + HEADER / ENTITIES…），一份讲 CAD 的 md / txt 会被它认成图纸
        # （2026-10-04 复核实见：docs/CAD通道装机指引.md 显示成「DXF 图纸」）。卡片上要真见到 DXF 的组码结构
        # ——单独一行「0」紧跟一行「SECTION」，或二进制 DXF 的抬头——才叫 DXF，不然按纯文本算
        return "dxf" if _has_dxf_structure(head) else "text"
    return kind or "unknown"


#: 二进制 DXF 的抬头（AutoCAD 自己写的那一行）
_BINARY_DXF_HEAD = b"AutoCAD Binary DXF"
#: 文本 DXF 的开头结构：组码 0 独占一行、下一行是 SECTION（前后可带空白与回车）
_DXF_SECTION_RE = re.compile(rb"(?m)^[ \t]*0[ \t]*\r?\n[ \t]*SECTION[ \t]*\r?$")


def _has_dxf_structure(head: bytes) -> bool:
    """开头这一段有没有 DXF 的组码结构（不认词，认「组码一行、值一行」的样子）。"""
    if head.startswith(_BINARY_DXF_HEAD):
        return True
    return _DXF_SECTION_RE.search(head) is not None


