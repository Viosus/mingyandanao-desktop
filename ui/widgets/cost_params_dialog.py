"""本厂参数那一页（2026-12-03 起按公司存进公司库的成本模型系数、舍入口径、起算面积 / 起步价 / 让价上限）。

2026-12-04 报价改版：原先是设置「价目表」里「成本模型系数…」弹的一扇窗，现在是报价页「价目表」→「本厂参数」那一页本身
（`CostParamsForm`，摆在页签里，不再弹窗；文件名照旧）。**利润系数表拿掉了**（用户：「系数并不是一个能靠ai和程序计算的东西，
所以现在只需要给用户在计算价格的时候留一个框填系数就行了」）——这里只有「缺省利润系数」（报价框里先填它），另加三道阀门
（薄于多少按多少算、厚于多少交给人、胶片超过多长要拼接）与「没写颜色按」。

- 上面一格一格：摆的是**现在报价用的那一份**；空着的格子 = 不设（同 pricing.yaml 里不写那一项）；
- 下面是改动记录（数据，新的在前）；「存」写进公司库（`company_params.save` 判权限、核、记历史），结果写在底下那一行。

纯界面：读、核、存交给 `bll/pricing/company_params`（页面给 `saver(params) -> (成没成, 一句)`，连库在那边）。
只有名字、数据、结果（铁律 12）。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from bll.numfmt import fmt_num
from bll.pricing import company_params as cp
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role
from ui.widgets.note_line import NoteLine
from ui.widgets.tips import name_tip

def _text(value) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return fmt_num(value, 6) or str(value)
    return str(value)


class CostParamsForm(QFrame):
    """「本厂参数」那一页。`set_values(values, history)` 摆，`save()` 交给 `saver`。"""

    def __init__(self, saver, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("costParamsForm")
        self._saver = saver
        self._edits: dict[tuple[str, str], QWidget] = {}

        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(T.px(8))

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        inner = QVBoxLayout(body)
        inner.setContentsMargins(0, 0, T.px(6), 0)
        inner.setSpacing(T.px(8))
        form = QFormLayout()
        form.setHorizontalSpacing(T.px(10))
        form.setVerticalSpacing(T.px(6))
        for sec, key, name, kind in cp.FIELDS:
            if kind == "bool":
                w = QCheckBox()
            elif kind == "choice":
                w = QComboBox()
                for code, zh in cp.CHOICES[(sec, key)]:
                    w.addItem(zh, code)
            else:
                w = QLineEdit()
            w.setObjectName(f"costParam_{sec}_{key}")
            name_tip(w, name)
            self._edits[(sec, key)] = w
            form.addRow(QLabel(name), w)
        inner.addLayout(form)

        inner.addWidget(QLabel("改动记录"))
        self._history = QListWidget()
        self._history.setObjectName("costParamsHistory")
        self._history.setMaximumHeight(T.px(110))
        inner.addWidget(self._history)
        inner.addStretch()
        scroll.setWidget(body)
        col.addWidget(scroll, 1)

        bottom = QHBoxLayout()
        self._note = NoteLine()
        self._note.setObjectName("costParamsNote")
        bottom.addWidget(self._note, 1)
        self._save_btn = QPushButton("存")
        self._save_btn.setObjectName("costParamsSave")
        set_btn_role(self._save_btn, "primary")
        self._save_btn.setAutoDefault(False)
        self._save_btn.clicked.connect(self.save)
        bottom.addWidget(self._save_btn)
        col.addLayout(bottom)

    def set_values(self, values: dict, history: list[str]) -> None:
        """摆现在报价用的那一份与改动记录。"""
        for (sec, key), w in self._edits.items():
            value = (values.get(sec) or {}).get(key)
            if isinstance(w, QCheckBox):
                w.setChecked(bool(value) if value is not None else True)
            elif isinstance(w, QComboBox):
                at = w.findData(str(value or ""))
                w.setCurrentIndex(at if at >= 0 else 0)
            else:
                w.setText(_text(value))
        self._history.clear()
        for line in history or []:
            self._history.addItem(line)

    # ---------------------------------------------------------------- 交出去

    def params(self) -> dict:
        """表单上眼下填的那一份（三段；空着的格子不写；没有利润系数表——存的时候 `company_params.save` 原样带过去）。"""
        out: dict = {sec: {} for sec in cp.SECTIONS}
        for (sec, key), w in self._edits.items():
            if isinstance(w, QCheckBox):
                out[sec][key] = w.isChecked()
            elif isinstance(w, QComboBox):
                out[sec][key] = w.currentData()
            else:
                text = w.text().strip()
                if text:
                    out[sec][key] = text
        return out

    def save(self) -> str:
        _ok, said = self._saver(self.params())
        self._note.setText(said)
        return said
