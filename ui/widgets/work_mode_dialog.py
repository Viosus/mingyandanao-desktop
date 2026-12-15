"""「改助手」那一扇窗（2026-10-16 明言AI 工作模式，`bll/ai/work_modes.py`；2026-12-15 起人建的叫「助手」）。

用户原话：「把总结规则做成ai会话的一个既定模式，以后会有更多的工作模式，所以你要把这个模式的开关设置成一个
"模式切换"的按钮，按下以后会有工作模式的列表，以及创建工作模式。」

纯界面：几格摆出来让人填，点「保存」交给调用方的 `on_save(草稿) -> (成没成, 那一句)`；成了就关窗，
没成那一句写在窗底（`workModeSaid`，是结果），窗不关、填了的一个字不丢。存不存、能不能存由 bll 说了算。
格子只有名字（铁律 12）：名称、什么时候用、指令、打开的工具（每组一个勾，名字取 `bll/ai/tools.TOOL_GROUPS` 的中文名）、
全程用强模型、归属（我自己 / 公司共享）。改的时候归属换不了（换了等于另建一个，`work_modes.save` 也不认）。

2026-12-15 用户：「虽然确实有模式创建，但是没有ai指引，对用户来讲有门槛」，拍板「创建…」那张表单换成明言AI 带着建
（「创建助手…」开一个「创建助手」对话），这扇窗只留在「改助手」里；多一格「什么时候用」（明言AI 照它提议启用）。
QDialog 不是 QMessageBox（PySide2 + offscreen 上 QMessageBox.exec 必段错误，见 confirm_dialog.py 文件头），
并进 `tools/win7_dialog_sweep.py`。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors


class WorkModeDialog(QDialog):
    """`groups`：[(组 key, 中文名)]，按工具表的先后。`initial`：改的时候那一个现在的样子
    （name / when / instructions / groups / strong / shared），建的时候不给。"""

    def __init__(self, parent: QWidget | None = None, *, groups, name_max: int = 12, when_max: int = 60,
                 can_mine: bool = True, can_share: bool = False, initial: dict | None = None,
                 on_save=None) -> None:
        super().__init__(parent)
        editing = initial is not None
        initial = dict(initial or {})
        self.setWindowTitle("改助手" if editing else "创建助手")
        self.setModal(True)
        self.setMinimumWidth(T.px(460))
        self._on_save = on_save
        #: 存成了那一句（`on_save` 回来的）；没存成、点了取消都是空串
        self.saved = ""

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(8))

        col.addWidget(QLabel("名称"))
        self._name = QLineEdit(str(initial.get("name") or ""))
        self._name.setObjectName("workModeName")
        self._name.setMaxLength(max(1, int(name_max)))
        col.addWidget(self._name)

        col.addWidget(QLabel("什么时候用"))
        self._when = QLineEdit(str(initial.get("when") or ""))
        self._when.setObjectName("workModeWhen")
        self._when.setMaxLength(max(1, int(when_max)))
        col.addWidget(self._when)

        col.addWidget(QLabel("指令"))
        self._text = QPlainTextEdit()
        self._text.setObjectName("workModeText")
        self._text.setPlainText(str(initial.get("instructions") or ""))
        self._text.setMinimumHeight(self._text.fontMetrics().lineSpacing() * 7 + T.px(16))
        col.addWidget(self._text, stretch=1)

        col.addWidget(QLabel("打开的工具"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(T.px(16))
        grid.setVerticalSpacing(T.px(4))
        wanted = {str(g) for g in (initial.get("groups") or ())}
        self._group_boxes: dict[str, QCheckBox] = {}
        for i, (key, zh) in enumerate(groups or ()):
            box = QCheckBox(str(zh))
            box.setChecked(str(key) in wanted)
            self._group_boxes[str(key)] = box
            grid.addWidget(box, i // 2, i % 2)
        col.addLayout(grid)

        self._strong = QCheckBox("全程用强模型")
        self._strong.setChecked(bool(initial.get("strong")))
        col.addWidget(self._strong)

        col.addWidget(QLabel("归属"))
        owner_row = QHBoxLayout()
        self._owner = QButtonGroup(self)
        self._mine = QRadioButton("我自己")
        self._shared = QRadioButton("公司共享")
        for btn in (self._mine, self._shared):
            self._owner.addButton(btn)
            owner_row.addWidget(btn)
        owner_row.addStretch()
        col.addLayout(owner_row)
        if editing:
            # 归属换不了：两个都灰着，摆的是它现在的归属（数据）
            (self._shared if initial.get("shared") else self._mine).setChecked(True)
            self._mine.setEnabled(False)
            self._shared.setEnabled(False)
        else:
            self._mine.setEnabled(bool(can_mine))
            self._shared.setEnabled(bool(can_share))
            (self._mine if can_mine or not can_share else self._shared).setChecked(True)

        self._said = QLabel("")
        self._said.setObjectName("workModeSaid")
        self._said.setWordWrap(True)
        self._said.hide()
        col.addWidget(self._said)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("取消")
        set_btn_role(cancel, "outline")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self._save_btn = QPushButton("保存")
        set_btn_role(self._save_btn, "primary")
        self._save_btn.setDefault(True)
        self._save_btn.clicked.connect(self._save)
        buttons.addWidget(self._save_btn)
        col.addLayout(buttons)
        wire_button_cursors(self)

    def draft(self) -> dict:
        """窗里现在填的样子（交给 `work_modes.save` 的那几格）。"""
        return {"name": self._name.text().strip(), "when": self._when.text().strip(),
                "instructions": self._text.toPlainText().strip(),
                "groups": [k for k, box in self._group_boxes.items() if box.isChecked()],
                "strong": self._strong.isChecked(), "shared": self._shared.isChecked()}

    def _save(self) -> None:
        if self._on_save is None:
            self.accept()
            return
        ok, said = self._on_save(self.draft())
        if ok:
            self.saved = said
            self.accept()
            return
        self._said.setText(said)
        self._said.show()
