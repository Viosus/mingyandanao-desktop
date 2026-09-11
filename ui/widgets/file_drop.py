"""拖进对话的文件卡片，与「从已链接的文件夹里挑」的选择器。

定位（2026-08-28 用户反馈第 2 条）：「会话里需要能直接放入文件，放入文件需要有
两个选项，一个是直接放入，一个是打开已经联通的客户数据库/文件夹」。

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

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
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
        if fmt in ("pdf_scan", "image"):
            bits.append("扫描件与图片不能自动解析入库，只能先登记档案再人工录入")
        elif fmt in ("dwg", "dxf"):
            bits.append("图纸这里只登记档案，在接单页「文件」里预览或交给 CAD 打开")
        else:
            bits.append("这个格式不能自动解析，只能登记档案")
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

        self._parse_btn = QPushButton("解析入库")
        set_btn_role(self._parse_btn, "primary")
        self._parse_btn.setEnabled(self._can_parse)
        if not self._can_parse:
            self._parse_btn.setToolTip("这个格式不能自动解析——识别结果会有错，必须人工录入")
        self._parse_btn.clicked.connect(lambda: self._decide("parse"))
        row.addWidget(self._parse_btn)

        reg = QPushButton("只登记档案")
        set_btn_role(reg, "ghost")
        reg.setToolTip("不解析内容，只留档：记路径与 sha256，将来可追溯")
        reg.clicked.connect(lambda: self._decide("register"))
        row.addWidget(reg)

        cancel = QPushButton("取消")
        set_btn_role(cancel, "muted")
        cancel.clicked.connect(lambda: self._decide("cancel"))
        row.addWidget(cancel)

        col.addLayout(row)
        self._buttons = (self._parse_btn, reg, cancel)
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


def _can_parse(fmt: str) -> bool:
    from bll.sources.scanner import can_auto_parse

    return can_auto_parse(fmt)


class SourcePicker(QDialog):
    """从**已链接的**客户文件夹里挑文件。

    刻意不用 QFileDialog：用户反馈要的是「打开已经联通的客户数据库/文件夹」——
    一棵已链接资料源的树，而不是又让人从头找一遍盘符。
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("从客户文件夹选择")
        self.resize(T.px(720), T.px(520))
        self._picked: list[str] = []

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(8))

        self._hint = QLabel("")
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)
        col.addWidget(self._hint)

        self._tree = QTreeWidget()
        self._tree.setHeaderLabels(("名称", "类型", "位置"))
        self._tree.setColumnWidth(0, T.px(320))
        self._tree.itemDoubleClicked.connect(lambda *_: self._accept_if_file())
        col.addWidget(self._tree, stretch=1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("选好了")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self._accept_if_file)
        buttons.rejected.connect(self.reject)
        col.addWidget(buttons)

        wire_button_cursors(self)
        self._load()

    def _load(self) -> None:
        from bll.sources.scanner import scan_folder
        from bll.sources.store import load_data_sources
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{exc}")
            return
        try:
            sources = load_data_sources(conn, only_enabled=True)
        finally:
            conn.close()

        if not sources:
            self._hint.setText(
                "还没有链接任何客户资料文件夹。到设置页链接一个之后，"
                "这里就能直接从里面挑文件了。")
            return

        found = 0
        for s in sources:
            node = QTreeWidgetItem((s.label, "文件夹", s.root_path))
            self._tree.addTopLevelItem(node)
            if not s.exists:
                node.setText(1, "连不上")
                node.setDisabled(True)
                continue
            result = scan_folder(s.root_path)
            for item in result.items:
                child = QTreeWidgetItem((
                    Path(item.path).name,
                    _KIND_ZH.get(item.doc_kind, item.doc_kind),
                    item.rel_path))
                child.setData(0, Qt.ItemDataRole.UserRole, item.path)
                node.addChild(child)
                found += 1
            node.setExpanded(True)
        self._hint.setText(
            f"已链接 {len(sources)} 个文件夹，共 {found} 份单据。双击选中。"
            if found else f"已链接 {len(sources)} 个文件夹，但里面没扫到可识别的单据。")

    def _accept_if_file(self) -> None:
        items = self._tree.selectedItems()
        paths = [
            str(i.data(0, Qt.ItemDataRole.UserRole)) for i in items
            if i.data(0, Qt.ItemDataRole.UserRole)]
        if not paths:
            self._hint.setText("请选中一个文件（文件夹本身不能选）。")
            return
        self._picked = paths
        self.accept()

    def picked(self) -> list[str]:
        return list(self._picked)
