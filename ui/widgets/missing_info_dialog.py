"""转格式遇到缺漏信息时的确认窗（2026-09-20 用户：「如果 ai 转格式遇到缺漏信息，
需要弹窗向用户确认」）。

在此之前缺漏只写进提示条那一句话里——人拿到的是一份已经落好的单据，缺了哪几格要自己
从一长串「要注意的」里读出来，而那句话还可能被别的提示挤掉。现在**落文件之前**先问一次。

为什么做成可以就地填、而不是只有「知道了」一个键：铁律 2 的口径是「参数原值回显给用户，
点确认才执行」——只让人确认、不让人改，人看见「需方空着」也只能取消重来，
而他手里明明就有那个名字。**人填进去的值优先于模型**（也优先于空着）。

三条别退回去的：
1. **一个格子都不替人填**（铁律 3）：编辑框一律**空着**开，不带占位文字
   （2026-09-28 铁律 12 删了原先那句「没读出来，可以填；留空就空着」——每一行左边就是那一格的名字）。
   预填一个猜出来的值，人一路回车就把猜的值印进要签章的单据里了。
2. **「取消」是真的不出文件**，不是「出一份再说」——半份单据比没有单据糟。
3. **`QDialog` 不是 `QMessageBox`**：后者在 PySide2 + offscreen 上必段错误
   （CLAUDE.md 那条），而这扇窗要进 Win7 弹窗关。

「我的记忆」（2026-10-06，用户「人勾选，AI 可提议」「临时信息 > 原件 > 记忆」）：第 1 条唯一的例外是
**这个人自己以前记下的常用值**——那不是猜的，是他确认过的；预填时那一行的名字后面标「按你记下的」。
能记的格（`bll/knowledge/memory.rememberable`）旁边一个「以后都这样」，勾了才记（这一下就是确认）。
没登录时这个勾不出现（调用方不给 `rememberable`）。

零业务逻辑：它只负责把 `asks` 摆出来、把人填的收回去。判据在 `any_export.DocPlan`。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

#: 一次最多摆多少格。再多就不是「确认缺漏」而是让人重录一遍单据了，
#: 超出的部分如实说一句，不静默截断。
MAX_ASKS = 20
#: 按「我的记忆」预填的那一行，名字后面接这几个字（2026-10-06）
FROM_MEMORY = "（按你记下的）"
#: 按程序规则预填本厂写法的那一行（2026-10-09 规则中心）：厂里定下的写法，不是猜的
FROM_FACTORY = "（本厂缺省）"
REMEMBER_TEXT = "以后都这样"


class MissingInfoDialog(QDialog):
    """「这几格没读出来，要不要就这样出」。`filled()` 给人填进去的那几格；`to_remember()` 给勾了「以后都这样」的。"""

    def __init__(self, title: str, asks, flags, parent=None, *, review=None,
                 remembered=None, rememberable=(), factory=None) -> None:
        super().__init__(parent)
        #: AI 复查之后仍没守住的那几处（2026-09-30）：一处一行的人话，**只摆不改**——
        #: 那是 AI 看出来的，要人看一眼再决定出不出
        self._review = [str(x) for x in (review or []) if str(x).strip()]
        self.setWindowTitle("有几格没读出来" if asks else "出之前看一眼")
        self._asks = list(asks or [])[:MAX_ASKS]
        self._cut = max(0, len(asks or []) - MAX_ASKS)
        self._edits: dict[str, QLineEdit] = {}
        self._remembered = dict(remembered or {})
        self._rememberable = set(rememberable or ())
        self._factory = dict(factory or {})
        self._keep: dict[str, QCheckBox] = {}
        self._build(title, list(flags or []))

    def _build(self, title: str, flags: list[str]) -> None:
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)

        # 只留问题 + 对象名（2026-09-28 铁律 12；原先后面接着「现在填进去，或者留空就这样出
        # （留空的格子在单据上也空着，不会编数）」那句说明——留空就空着是代码的规矩，不靠这句话）
        n = len(self._asks) + self._cut
        bits = []
        if n:
            bits.append(f"有 {n} 格没读出来")
        if self._review:
            bits.append(f"AI 复查还有 {len(self._review)} 处说没守住规则")
        head = QLabel(f"《{title}》{'，'.join(bits) or '填好了'}，就这样出吗？")
        head.setObjectName("missingInfoQuestion")
        head.setWordWrap(True)
        v.addWidget(head)

        if self._review:
            # AI 复查的原话（数据），objectName 给提示护栏认
            said = QLabel("\n".join(f"{i + 1}. {x}" for i, x in enumerate(self._review)))
            said.setObjectName("missingInfoReview")
            said.setWordWrap(True)
            said.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            v.addWidget(said)

        if self._asks:
            inner = QWidget()
            form = QFormLayout(inner)
            form.setContentsMargins(0, 0, 0, 0)
            form.setSpacing(6)
            for key, label, value in self._asks:
                edit = QLineEdit()
                # **空着开**：预填一个猜的值，人一路回车就把它印进要签章的单据（铁律 3）。
                # 唯一的例外是这个人自己记下的常用值（不是猜的），名字后面标出来（2026-10-06）
                edit.setText(str(value or ""))
                self._edits[key] = edit
                remembered = bool(value) and self._remembered.get(key) == value
                factory = bool(value) and not remembered and self._factory.get(key) == value
                # 这一格在表上的那句话（取自模板，数据），objectName 给提示护栏认
                name = QLabel(str(label or key) + (FROM_MEMORY if remembered else FROM_FACTORY if factory else ""))
                name.setObjectName("missingInfoField")
                if key in self._rememberable:
                    row = QWidget()
                    h = QHBoxLayout(row)
                    h.setContentsMargins(0, 0, 0, 0)
                    h.addWidget(edit, 1)
                    keep = QCheckBox(REMEMBER_TEXT)
                    keep.setObjectName("missingInfoRemember")
                    keep.setChecked(remembered)
                    self._keep[key] = keep
                    h.addWidget(keep)
                    form.addRow(name, row)
                else:
                    form.addRow(name, edit)
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setWidget(inner)
            area.setMinimumHeight(min(320, 40 + 34 * len(self._asks)))
            v.addWidget(area)
        elif not self._review:
            none = QLabel("没有空着的格子")
            none.setProperty("class", "infoText")
            v.addWidget(none)

        if self._cut:
            # 事实：还有几格没列出来、单据上空着（不静默截断）
            more = QLabel(f"另有 {self._cut} 格没列出来，单据上空着。")
            more.setObjectName("missingInfoMore")
            more.setWordWrap(True)
            more.setProperty("class", "infoText")
            v.addWidget(more)

        if flags:
            # 这一份单据填的时候查出来的问题原文（数据），objectName 给提示护栏认
            said = QLabel("；".join(flags))
            said.setObjectName("missingInfoFlags")
            said.setWordWrap(True)
            said.setProperty("class", "infoText")
            said.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            v.addWidget(said)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("就这样出")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("先不出")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)

    def filled(self) -> dict:
        """人真填了字的那几格。**空的不返回**——空与「没填」在下游是一回事。"""
        out = {}
        for key, edit in self._edits.items():
            said = edit.text().strip()
            if said:
                out[key] = said
        return out

    def to_remember(self) -> dict:
        """勾了「以后都这样」、又有值的那几格（格 → 值）。值没变的（本来就是按记忆预填的）不返回：不用再记一遍。"""
        got = self.filled()
        return {k: got[k] for k, box in self._keep.items()
                if box.isChecked() and k in got and self._remembered.get(k) != got[k]}
