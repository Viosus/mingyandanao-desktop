"""知识库「整理分类」的审核窗（2026-11-08，计划 `oss-tag-nifty-candy` 第四、五节）。

用户拍板：导入时不让 AI 自动归类，把现有的几十页收拾好靠「整理分类」——**AI 出建议、人勾了才放**。建议由
`bll/knowledge/sorting.suggest` 在后台线程里问模型、程序核过（编号在这一批、路径合规、新文件夹不超过上限、标签归一），
这扇窗只摆、只转交（同冲突对照窗、编辑小窗那条口径）：

- 一页一行，四列「应用 / 标题 / 文件夹 / 标签」：「应用」那一格是勾选框，**和现在不一样的那几行预先勾上**（`Suggestion.changed`）；
  「文件夹」每行一个下拉（未分类 + 这棵树上已有的路径 + 这一次建议新建的路径，新的写「工艺 / 钢化（新建）」），缺省选建议的那一个；
  「标签」一个输入框，预填「现有 + 建议」（`Suggestion.prefill`），人改了照改的存。
- 「应用选中」把勾了的那几行交回去（`apply(选择) -> (成没成, 那一句)`，落库是 `sorting.apply`：服务端整份重新核一遍，
  先建浅层再建深层文件夹，标签照框里写的整个换）；成了窗关掉、那一句写在列表下面那一行，没成那一句摆在窗底下。「关闭」什么都不存。
- 界面上不说 AI 做了什么（2026-10-15）：窗题是「整理分类」，表里是数据，窗底只有结果。

QDialog 不是 QMessageBox（PySide2 + offscreen 上后者必段错误）；只用 Qt5 也有的接口。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from bll.widgets.theme import T
from ui.styles.loader import mark_table, set_btn_role, wire_button_cursors
from ui.widgets.cell_widgets import fit_rows, put_cell_widget
from ui.widgets.tips import item_data_tip

#: 四列（名字）
COLUMNS = ("应用", "标题", "文件夹", "标签")
#: 一行都没勾就点了「应用选中」
NOTHING_PICKED = "没有勾选任何一页。"


class KbSortDialog(QDialog):
    """`items` 是 `sorting.Suggestion` 的列表，`shelf` / `section` 用来列已有的文件夹，`new_paths` 是这一次建议新建的路径
    （各层名字的元组），`apply(选择)` 是落库那一下（选择 = [(页, 文件夹编号或新路径, 标签)]，交给 `sorting.apply`）。"""

    def __init__(self, parent, items, *, shelf, section: str, new_paths=(), apply=None) -> None:
        super().__init__(parent)
        from bll.knowledge.maintain import MENU_SORT

        self.setObjectName("kbSortDialog")
        self.setWindowTitle(MENU_SORT)
        self.setModal(True)
        self._items = list(items or ())
        self._apply = apply
        #: 每一行的下拉各项对应的值（整数 = 已有的文件夹编号，0 = 未分类；元组 = 新建的路径）
        self._values: list[list] = []
        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(8))
        self.table = QTableWidget(len(self._items), len(COLUMNS))
        self.table.setObjectName("kbSortTable")
        self.table.setHorizontalHeaderLabels(list(COLUMNS))
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        head.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        head.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        head.setStretchLastSection(True)
        mark_table(self.table)
        options = self._options(shelf, section, new_paths)
        for row, s in enumerate(self._items):
            tick = QTableWidgetItem("")
            tick.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            tick.setCheckState(Qt.CheckState.Checked if getattr(s, "changed", False) else Qt.CheckState.Unchecked)
            self.table.setItem(row, 0, tick)
            title = QTableWidgetItem(str(getattr(s, "title", "") or ""))
            title.setFlags(Qt.ItemFlag.ItemIsEnabled)
            item_data_tip(title, str(getattr(s, "title", "") or ""))
            self.table.setItem(row, 1, title)
            combo = QComboBox()
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(8)
            values = []
            for label, value in options:
                combo.addItem(label)
                values.append(value)
            want = tuple(s.folder) if getattr(s, "new", False) else int(getattr(s, "folder_id", 0) or 0)
            combo.setCurrentIndex(values.index(want) if want in values else 0)
            self._values.append(values)
            # 格子里的控件一律经 `cell_widgets.put_cell_widget`（2026-11-04：直接 setCellWidget 的下拉会压到下一行上）
            put_cell_widget(self.table, row, 2, combo)
            tags = QLineEdit("、".join(str(t) for t in (getattr(s, "prefill", ()) or ())))
            put_cell_widget(self.table, row, 3, tags)
        fit_rows(self.table)
        self.table.setColumnWidth(2, max(self.table.columnWidth(2), T.px(200)))
        col.addWidget(self.table, 1)
        #: 「应用选中」没成时那一句（结果）；成了窗就关，那一句写在列表下面那一行
        self.said = QLabel("")
        self.said.setObjectName("kbSortSaid")
        self.said.setProperty("class", "infoText")
        self.said.setWordWrap(True)
        self.said.setTextFormat(Qt.TextFormat.PlainText)
        col.addWidget(self.said)
        foot = QHBoxLayout()
        foot.addStretch(1)
        self.apply_btn = QPushButton("应用选中")
        set_btn_role(self.apply_btn, "primary")
        self.apply_btn.clicked.connect(self._on_apply)
        self.close_btn = QPushButton("关闭")
        set_btn_role(self.close_btn, "ghost")
        self.close_btn.clicked.connect(self.reject)
        for btn in (self.apply_btn, self.close_btn):
            btn.setAutoDefault(False)
            btn.setDefault(False)
            foot.addWidget(btn)
        col.addLayout(foot)
        wire_button_cursors(self)
        self.resize(T.px(820), T.px(560))

    @staticmethod
    def _options(shelf, section: str, new_paths) -> list[tuple[str, object]]:
        """下拉那几项（同一份给每一行）：未分类、已有的路径、这一次建议新建的路径（标「（新建）」）。"""
        from bll.knowledge.classify import NONE_NAME, PATH_SEP
        from bll.knowledge.sorting import NEW_MARK

        out: list[tuple[str, object]] = [(NONE_NAME, 0)]
        if shelf is not None and getattr(shelf, "ok", False):
            out += [(path, int(fid)) for fid, path in shelf.choices(section, with_none=False)]
        for parts in new_paths or ():
            parts = tuple(str(p) for p in parts)
            if parts:
                out.append((PATH_SEP.join(parts) + NEW_MARK, parts))
        return out

    def _picked(self) -> list[tuple]:
        """勾了的那几行：[(页, 文件夹编号或新路径, 标签框里的字)]。"""
        out = []
        for row, s in enumerate(self._items):
            tick = self.table.item(row, 0)
            if tick is None or tick.checkState() != Qt.CheckState.Checked:
                continue
            combo = self.table.cellWidget(row, 2)
            values = self._values[row]
            at = combo.currentIndex() if combo is not None else 0
            folder = values[at] if 0 <= at < len(values) else 0
            box = self.table.cellWidget(row, 3)
            out.append((s.page, folder, box.text() if box is not None else ""))
        return out

    def _on_apply(self) -> None:
        choices = self._picked()
        if not choices:
            self.said.setText(NOTHING_PICKED)
            return
        if self._apply is None:
            self.accept()
            return
        ok, said = self._apply(choices)
        if ok:
            self.accept()
            return
        self.said.setText(str(said or ""))
