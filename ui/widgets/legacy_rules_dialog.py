"""「从文件导入」旧的转换规则之前的预检窗（2026-10-04 用户拍板）。

用户原话：「没法确认另外一台机子上是否有冲突的规则」。另一台电脑的旧规则拷过来（或旧规则窗导出的那一份），
原先一导就交成待确认的提议、全公司审核的人都看得见，没有「先看一眼再决定交不交」的路。这扇窗**只看不写**：
把 `bll/knowledge/migrate_rules.preview_legacy` 算出来的计划摆到人眼前——
- 会交哪几条：标题、存成什么、会不会接替随程序发的规则（「接替随程序发的」那一列）；
- 几条是出厂原样、几条库里已经有了、几条之前被驳回过（抬头那一行）；
- 冲突：程序查出的「同一条规则的两个版本」在前（零模型），AI 按意思查出的跟在后面——AI 那一步在后台跑，
  跑完页面调 `show_ai` 填进来，跑着的时候那一行写「正在让 AI 按意思查…」；
- 「这份是谁的」缺省空着：交上去时来历写「由 X 从文件《…》导入（原是 Y 的）」，导入的人记在提议人那一格。
人点「交上去」才由页面去写库（`migrate_rules.import_legacy`，和启动迁移同一份计划）；「取消」什么都不写。

窗上的字只有名字与数据（铁律 12）：表头、两颗键、「这份是谁的」是名字；抬头、选中那一条的明细、AI 那一行是数据
（对象名 `legacyRulesHead` / `legacyRulesDetail` / `legacyRulesAiNote`）。格子不配悬停。
正文与明细一律按纯文字画（规则正文里有反引号、星号与尖括号，不许被当成富文本）。

QDialog 不是 QMessageBox（后者在 PySide2 + offscreen 上 exec 必段错误），Win7 模态那一关真 exec 得到；
`demo_preview()` 给那一关与界面护栏建窗用（名字全是通用写法，不是哪一家厂的）。零业务逻辑：判据全在 bll。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.styles.loader import mark_table, set_btn_role, wire_button_cursors

#: 表头（名字）
_HEADS = ("标题", "接替随程序发的", "冲突")


def _plain_label(object_name: str) -> QLabel:
    label = QLabel()
    label.setObjectName(object_name)
    label.setProperty("class", "infoText")
    # 先定格式再放字：规则正文与来历里有反引号、尖括号，不许被猜成富文本
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


class LegacyRulesDialog(QDialog):
    """预检窗。`owner_text()` 拿「这份是谁的」那一格；`exec()` 返回 1 = 人点了「交上去」。"""

    def __init__(self, parent: QWidget | None, preview, *, file_name: str) -> None:
        super().__init__(parent)
        self.setObjectName("legacyRulesDialog")
        self.setWindowTitle("导入旧转换规则")
        self.setModal(True)
        self.setMinimumWidth(T.px(560))
        self._preview = preview
        self._items = list(getattr(preview, "items", []) or [])

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(8))

        self._head = _plain_label("legacyRulesHead")
        meta = preview.meta_said() if hasattr(preview, "meta_said") else ""
        self._head.setText(" ".join(s for s in (f"《{file_name}》：{preview.summary()}", meta) if s))
        col.addWidget(self._head)

        self._table = QTableWidget(len(self._items), len(_HEADS))
        self._table.setObjectName("legacyRulesTable")
        self._table.setHorizontalHeaderLabels(list(_HEADS))
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.horizontalHeader().setStretchLastSection(True)
        mark_table(self._table)
        self._table.itemSelectionChanged.connect(self._show_row)
        col.addWidget(self._table, stretch=1)

        self._detail = _plain_label("legacyRulesDetail")
        col.addWidget(self._detail)

        self._body = QPlainTextEdit()
        self._body.setObjectName("legacyRulesBody")
        self._body.setReadOnly(True)
        self._body.setMaximumHeight(T.px(140))
        col.addWidget(self._body)

        self._ai = _plain_label("legacyRulesAiNote")
        col.addWidget(self._ai)

        row = QHBoxLayout()
        row.addWidget(QLabel("这份是谁的"))
        self._owner = QLineEdit()
        self._owner.setObjectName("legacyRulesOwner")
        row.addWidget(self._owner, 1)
        col.addLayout(row)

        buttons = QHBoxLayout()
        buttons.addStretch()
        self._cancel = QPushButton("取消")
        set_btn_role(self._cancel, "muted")
        self._cancel.clicked.connect(self.reject)
        buttons.addWidget(self._cancel)
        self._ok = QPushButton("交上去")
        set_btn_role(self._ok, "primary")
        self._ok.clicked.connect(self.accept)
        self._ok.setEnabled(bool(self._items))
        buttons.addWidget(self._ok)
        col.addLayout(buttons)
        wire_button_cursors(self)

        self._fill()
        self.show_ai(preview)
        if self._items:
            self._table.selectRow(0)

    # ---------------------------------------------------------------- 摆

    def _fill(self) -> None:
        for i, item in enumerate(self._items):
            values = (getattr(item.page, "title", ""), item.replaces, item.conflict_cell())
            for c, value in enumerate(values):
                self._table.setItem(i, c, QTableWidgetItem(str(value or "")))
        self._table.resizeColumnsToContents()

    def _show_row(self) -> None:
        model = self._table.selectionModel()
        sel = model.selectedRows() if model else []
        if not sel or not (0 <= sel[0].row() < len(self._items)):
            self._detail.setText("")
            self._body.setPlainText("")
            return
        item = self._items[sel[0].row()]
        shipped = getattr(self._preview, "shipped_titles", {}) or {}
        self._detail.setText("\n".join(item.detail_lines(shipped)))
        self._body.setPlainText(str(getattr(item.page, "body", "") or ""))

    def set_checking(self) -> None:
        """AI 那一步在后台跑着：那一行写在查（结果回来由 `show_ai` 换掉）。"""
        self._ai.setText(f"正在让 AI 按意思查这 {len(self._items)} 条和已有规则有没有冲突…")
        self._ai.setVisible(True)

    def show_ai(self, preview) -> None:
        """AI 查冲突的结果（或程序那一半）摆上来：「冲突」那一列、AI 那一行、选中那一条的明细一起换。"""
        self._preview = preview
        col = _HEADS.index("冲突")
        for i, item in enumerate(self._items):
            self._table.setItem(i, col, QTableWidgetItem(item.conflict_cell()))
        n = preview.version_count() if hasattr(preview, "version_count") else 0
        said = " ".join(s for s in (f"程序查出 {n} 处同一条规则的两个版本。" if n else "",
                                    str(getattr(preview, "ai_note", "") or "")) if s)
        self._ai.setText(said)
        self._ai.setVisible(bool(said))
        self._show_row()

    # ---------------------------------------------------------------- 取

    def owner_text(self) -> str:
        return self._owner.text().strip()

    def set_owner(self, text: str) -> None:
        """测试与 Win7 那一关替人填「这份是谁的」。"""
        self._owner.setText(text)

    def head_text(self) -> str:
        return self._head.text()

    def ai_text(self) -> str:
        return self._ai.text()

    def cell_text(self, row: int, head: str) -> str:
        item = self._table.item(row, _HEADS.index(head))
        return item.text() if item is not None else ""


def demo_preview():
    """一份示例预检（Win7 模态那一关、界面护栏建窗用；不连库、不调模型）。"""
    from bll.knowledge.migrate_rules import Preview, PreviewItem
    from bll.knowledge.model import Page

    def page(i: int, slug: str, title: str, body: str, ref: str) -> Page:
        p = Page(slug=slug, title=title, body=body, feature="format", layout="forms", kind="rule",
                 status="pending", source="db", source_ref=ref)
        p.db_id, p.id = -i, f"new:{i}"
        return p

    shipped = {"fmt-product-config-full-name": "玻璃配置写全称，不照抄简写"}
    edit = page(1, "fmt-product-config-full-name-2", "玻璃配置写全称，不照抄简写",
                "玻璃配置照原件原样抄，不补 mm。",
                "由 示例（demo01） 从文件《示例.erpfrules.md》导入（旧 common 节第三条）；"
                "确认后会接替随程序发的「玻璃配置写全称，不照抄简写」")
    other = Page(slug="fmt-product-config-full-name", title="玻璃配置写全称，不照抄简写",
                 body="补 mm、钢写成钢化。", feature="format", layout="forms", kind="rule",
                 status="pending", source="db")
    other.db_id, other.id = 8, "db:8"
    new = page(2, "送货地址照原件抄", "送货地址照原件抄", "原件写了送货地址就抄进加工要求最后一行。",
               "由 示例（demo01） 从文件《示例.erpfrules.md》导入（旧 common 节第六条）")
    items = [PreviewItem(page=edit, slug=edit.slug, replaces=shipped["fmt-product-config-full-name"],
                         version_root="fmt-product-config-full-name", versions=[other]),
             PreviewItem(page=new, slug=new.slug,
                         ai=[("矛盾", "「交货时间原件没写就填 null」（随程序发）", "一条要求照抄送货地址，一条不碰")])]
    return Preview(origin="由 示例（demo01） 从文件《示例.erpfrules.md》导入", items=items, unchanged=14,
                   duplicate=1, rejected=1, meta={"from": "demo01", "at": "2026-09-20 10:00:00"},
                   shipped_titles=shipped, ai_ok=True,
                   ai_note="AI 按意思查了这 2 条要交的规则：1 处和别的规则冲突（AI 看出来的，需人工核实）。")
