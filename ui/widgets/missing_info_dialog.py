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

2026-10-15 用户：「不要出现任何关于ai的工作状况的提醒文字，比如……"复查多处没守住"」「检查所有页面上的提醒文字，全删」
（铁律 12 延伸）——「AI 复查还有 N 处说没守住规则」那一块（`review` 参数、计数句、原话标签）与窗底下那串
「填的时候查出来的问题原文」（`flags` 参数）都删了：窗上只剩问题 + 对象名 + 要填的那几格。
「（按你记下的）」「（本厂缺省）」照留——说的是预填的那个值从哪儿来的（数据），不是提醒。

跑两遍比一比（2026-10-23，`bll/formats/twice.py`）：同一份原件填了两遍、两遍不一样的那几格也在这扇窗里问，
那一格是一个能自己写的下拉，**下拉里是两遍各自给的值（数据），编辑框照旧空着开**——第 1 条不松：挑一个、写一个、留空都由人。
窗上不说这几格是怎么来的（2026-10-15：不说 AI 怎么干的活）。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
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

from ui.widgets.date_field import DateField, looks_like_date, put_in_combo

from bll.widgets import format_text as _ft  # noqa: E402 - 字与网页版同一份（2026-10-27）

#: 一次最多摆多少格、预填的值从哪儿来那几个字、「以后都这样」：都在 `bll/widgets/format_text.py`（网页版同一份）
MAX_ASKS = _ft.MISSING_MAX_ASKS
FROM_MEMORY = _ft.FROM_MEMORY
FROM_FACTORY = _ft.FROM_FACTORY
REMEMBER_TEXT = _ft.REMEMBER_TEXT


class MissingInfoDialog(QDialog):
    """「这几格没读出来，要不要就这样出」。`filled()` 给人填进去的那几格；`to_remember()` 给勾了「以后都这样」的。"""

    def __init__(self, title: str, asks, parent=None, *,
                 remembered=None, rememberable=(), factory=None, choices=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(_ft.MISSING_TITLE)
        self._asks = list(asks or [])[:MAX_ASKS]
        self._cut = max(0, len(asks or []) - MAX_ASKS)
        self._edits: dict[str, QLineEdit] = {}
        self._choices = {k: [str(x) for x in v if str(x or "").strip()] for k, v in (choices or {}).items()}
        self._remembered = dict(remembered or {})
        self._rememberable = set(rememberable or ())
        self._factory = dict(factory or {})
        self._keep: dict[str, QCheckBox] = {}
        self._build(title)

    def _build(self, title: str) -> None:
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)

        # 只留问题 + 对象名（2026-09-28 铁律 12；原先后面接着「现在填进去，或者留空就这样出
        # （留空的格子在单据上也空着，不会编数）」那句说明——留空就空着是代码的规矩，不靠这句话）
        n = len(self._asks) + self._cut
        head = QLabel(_ft.missing_question(title, n))
        head.setObjectName("missingInfoQuestion")
        head.setWordWrap(True)
        v.addWidget(head)

        if self._asks:
            inner = QWidget()
            form = QFormLayout(inner)
            form.setContentsMargins(0, 0, 0, 0)
            form.setSpacing(6)
            for key, label, value in self._asks:
                options = self._choices.get(key) or []
                # 日期那几格（订货时间、交货时间、签订日期…）框尾带月历图标，照旧能手敲一句约定（2026-10-25）
                dated = looks_like_date(key, label)
                box = None
                if options:
                    # 两遍各自给的值摆进下拉（2026-10-23）；编辑框照旧空着开，下拉里一个都不替人选
                    box = QComboBox()
                    box.setObjectName("missingInfoChoices")
                    box.setEditable(True)
                    if dated:
                        put_in_combo(box)
                    box.addItems(options)
                    box.setCurrentIndex(-1)
                    edit = box.lineEdit()
                else:
                    edit = DateField(editable=True) if dated else QLineEdit()
                # **空着开**：预填一个猜的值，人一路回车就把它印进要签章的单据（铁律 3）。
                # 唯一的例外是这个人自己记下的常用值（不是猜的），名字后面标出来（2026-10-06）
                edit.setText(str(value or ""))
                edit.setAccessibleName(str(label or key))
                self._edits[key] = edit
                field_widget = box if box is not None else edit
                remembered = bool(value) and self._remembered.get(key) == value
                factory = bool(value) and not remembered and self._factory.get(key) == value
                # 这一格在表上的那句话（取自模板，数据），objectName 给提示护栏认
                name = QLabel(str(label or key) + (FROM_MEMORY if remembered else FROM_FACTORY if factory else ""))
                name.setObjectName("missingInfoField")
                if key in self._rememberable:
                    row = QWidget()
                    h = QHBoxLayout(row)
                    h.setContentsMargins(0, 0, 0, 0)
                    h.addWidget(field_widget, 1)
                    keep = QCheckBox(REMEMBER_TEXT)
                    keep.setObjectName("missingInfoRemember")
                    keep.setChecked(remembered)
                    self._keep[key] = keep
                    h.addWidget(keep)
                    form.addRow(name, row)
                else:
                    form.addRow(name, field_widget)
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setWidget(inner)
            area.setMinimumHeight(min(320, 40 + 34 * len(self._asks)))
            v.addWidget(area)

        if self._cut:
            # 事实：还有几格没列出来（不静默截断；问题那一句的格数里已经算上了它们）
            more = QLabel(_ft.missing_more(self._cut))
            more.setObjectName("missingInfoMore")
            more.setWordWrap(True)
            more.setProperty("class", "infoText")
            v.addWidget(more)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(_ft.MISSING_OK)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(_ft.MISSING_CANCEL)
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
