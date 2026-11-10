"""知识库「AI 规矩」「公司知识」两个页签的编辑小窗（2026-10-20）。

用户原话：「现在的ai规则界面以及公司知识界面同时显示了输入框和规则，能否做成默认只显示规则，只有选中规则或者
新建规则的时候才出现小窗口显示所有的输入框。」

这扇窗**只摆、只转交**（同冲突对照窗、格式页「转换规则」小窗那条口径）：
- 里面的控件仍是 `PagesPanel` 建的那一套——标题、适用 / 版式 / 阶段 / 类型 / 级别 / 归属、客户与命中词（公司知识）、
  正文、「程序读到的」那一行、「保存这一条 / 保存这一页」、「正在改」那一行、历史版本、等审改法的对比，外加二选一
  那个框。面板建好之后整块交给这扇窗（`PagesPanel._build`），存、确认、二选一、历史版本走的还是面板那几条路，
  判据一个字不另写；控件仍是面板的子孙（窗的父对象是面板），面板上按名字找它们的代码一处不用改。
- 什么时候开、什么时候关由面板定（`PagesPanel._open_editor` 与它前后那几处）：人在列表上点一行（左键、没按
  Ctrl / Shift——按着它们是在多选，要批量确认、删除）、在一行上按回车或双击、点「新增一条 / 新增一页」、
  收件箱「看规则」带着编号跳过来。程序自己选中一行（刷新、导入完、冲突对照窗存完）不开。
  存成了就关（结果写在列表下面那一行）；没存成时窗留着，原因写在窗底下那一行（`note`，跟着列表下面那一行走）。
  换页签、离开这一页时藏起来（面板 `hideEvent`），人改了一半的字照留，回来再点同一行接着改。
- 非模态：开着照样能看列表、多选、点「确认选中」。第一次露面摆在面板右边、顶着表格的上沿，不盖住左边那两排键；
  之后关了再开就停在上一次的地方（人拖过的也是）。
- 窗里的键一律不当缺省键：QDialog 里的按钮缺省 autoDefault，在标题框里按回车就会按下排在后面的「保存」或「留这一条」。

字只有名字、数据与结果（铁律 12）；窗题是正在改的那一条的标题（数据），新的一条写「新增一条 / 新增一页」（名字）。
QDialog 不是 QMessageBox（PySide2 + offscreen 上后者必段错误），进了 `tools/win7_dialog_sweep.py`。
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors


class PageEditorWindow(QDialog):
    """编辑小窗。`panel` 是 `PagesPanel`，`editor` 是它建好的编辑区，`conflict_box` 是二选一那个框，
    `save_row` 是编辑区里「保存」那一排（「关闭」接在它最右边）。"""

    def __init__(self, panel, editor: QWidget, conflict_box: QWidget, *, save_row=None) -> None:
        super().__init__(panel)
        self.setObjectName("pageEditorWindow")
        self.setModal(False)
        self._panel = panel
        #: 只在第一次露面时替人摆位置（`_place`）；之后关了再开就停在上一次的地方（人拖过的也是）
        self._placed = False
        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(8))
        col.addWidget(editor, 1)
        col.addWidget(conflict_box)
        #: 在这扇窗里做的那一下的结果（没存成的原因、正在存）：跟着列表下面那一行走（`PagesPanel.hint` 的 `said`）
        self.note = QLabel("")
        self.note.setObjectName("dictEditorNote")
        self.note.setProperty("class", "infoText")
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        col.addWidget(self.note)
        # 「关闭」接在「保存」那一排的最右边（`save_row`，面板给的），不另占一行
        self.close_btn = QPushButton("关闭")
        set_btn_role(self.close_btn, "ghost")
        self.close_btn.clicked.connect(self.close)
        if save_row is not None:
            save_row.addWidget(self.close_btn)
        else:
            foot = QHBoxLayout()
            foot.addStretch(1)
            foot.addWidget(self.close_btn)
            col.addLayout(foot)
        for btn in self.findChildren(QPushButton):
            btn.setAutoDefault(False)
            btn.setDefault(False)
        wire_button_cursors(self)
        # 公司知识 / 行业通识多两行（文件夹 / 标签、原件，2026-11-08）：高 620 → 700，正文那一栏不被挤矮
        width, height = (640, 540) if panel.rules else (700, 700)
        self._fit_screen(T.px(width), T.px(height))
        panel.hint.said.connect(self._mirror)

    # ---- 开 / 关 ----

    def open_for(self, title: str, *, focus: QWidget | None = None) -> None:
        """露面（已经开着就提到前面）。`title` 是窗题，`focus` 给了就把光标放进去（新的一条放进标题框）。"""
        self.setWindowTitle(title)
        if not self.isVisible():
            self.note.clear()
            if not self._placed:
                self._place()
                self._placed = True
            self.show()
        self.raise_()
        self.activateWindow()
        if focus is not None:
            focus.setFocus()

    def _mirror(self, text: str) -> None:
        if self.isVisible():
            self.note.setText(text)

    # ---- 摆位置 ----

    def _screen_area(self):
        screen = self._panel.screen() if hasattr(self._panel, "screen") else None
        if screen is None:
            from PySide6.QtGui import QGuiApplication

            screen = QGuiApplication.primaryScreen()
        return screen.availableGeometry() if screen is not None else None

    def _fit_screen(self, width: int, height: int) -> None:
        """窗的大小：不超过所在屏幕的可用区（留一点边，1366×768 的机器也放得下）。"""
        area = self._screen_area()
        if area is not None:
            width, height = min(width, area.width() - 40), min(height, area.height() - 40)
        self.resize(max(width, 420), max(height, 320))

    def _place(self) -> None:
        """第一次露面：右边贴着面板的右沿、上沿对齐表格的上沿；出了屏幕就收回来。"""
        panel, table = self._panel, self._panel.table
        right = panel.mapToGlobal(QPoint(panel.width(), 0)).x()
        top = table.mapToGlobal(QPoint(0, 0)).y()
        x, y = right - self.width() - T.px(12), top
        area = self._screen_area()
        if area is not None:
            x = max(area.left() + 8, min(x, area.right() - self.width() - 8))
            y = max(area.top() + 8, min(y, area.bottom() - self.height() - 8))
        self.move(x, y)
