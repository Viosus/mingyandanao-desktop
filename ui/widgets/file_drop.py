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
}
_KIND_ZH = {
    "contract": "合同", "material_list": "料单", "task_sheet": "任务单", "base_sheet": "底单",
    "drawing": "图纸", "quote": "报价", "unknown": "未分类",
}


def describe_file(path: str | Path) -> tuple[str, str, str]:
    """(格式, 文档类型, 一句中文说明)。认不出的如实说，不猜。"""
    from bll.sources.scanner import can_auto_parse, classify_doc_kind
    from bll.parsers.registry import detect_format

    p = Path(path)
    fmt = detect_format(p)
    if p.suffix.lower() == ".dxf":
        fmt = "dxf"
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

    if not can_auto_parse(fmt):
        # 说辞跟着按钮走（2026-09-20「只登记档案」改叫「让 AI 读」）：指路指向一个
        # 界面上已经没有的按钮名，人会以为功能没了（同本仓「措辞不同，指路必须一致」那条）
        if fmt in ("pdf_scan", "image"):
            bits.append("扫描件与图片不能自动解析入库；点「让 AI 读」交给我看，或人工录入")
        elif fmt in ("dwg", "dxf"):
            bits.append("图纸不解析成业务数据；点「让 AI 读」我能读图上的文字与图号")
        else:
            bits.append("这个格式不能自动解析；点「让 AI 读」我照样读得了它的内容")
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
        self._read_btn = QPushButton("让 AI 读")
        set_btn_role(self._read_btn, "primary")
        self._read_btn.setToolTip("登记进档案并上云，随后直接问我这份文件的内容就行。"
                                  "不解析、不写业务数据。")
        self._read_btn.clicked.connect(lambda: self._decide("register"))
        row.addWidget(self._read_btn)

        # 末尾的「…」是实话：点它会先问一句「解析出来的数据挂到哪一单」再开工
        self._parse_btn = QPushButton("解析入库…")
        set_btn_role(self._parse_btn, "ghost")
        self._parse_btn.setEnabled(self._can_parse)
        self._parse_btn.setToolTip(
            "这个格式不能自动解析——识别结果会有错，必须人工录入" if not self._can_parse
            else "把内容读成料单 / 合同 / 任务单写进业务库。点了会先问挂到哪一单。")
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


