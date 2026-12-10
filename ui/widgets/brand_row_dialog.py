"""流动价格表那几扇小窗（2026-12-04 报价改版）：加一类、改一类、加一个品牌、改价（带生效日期）、改名、「其他」里包含哪些。

一扇窗通吃（`FieldsDialog`）：上面一格一格（名字、数、日期、下拉、几个名字用逗号隔开），底下一行结果、「取消」与确认键。
确认时把这几格交给调用方给的 `saver(values) -> (成没成, 一句)`（写库在 `bll/pricing/brand_table.py`，连库在页面那边）；
没成就留着窗、那一句写在窗底下，成了就关。日期格是能点月历的 `DateField`（2026-10-25「所有日期格都能点月历」）。
「种类」选的不是原片时，颜色与厚度那几格藏起来（`shown_when`）。

只有名字、数据、结果（铁律 12）。QDialog，Win7 弹窗关真 exec 得到。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from bll.pricing import brand_table as bt
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.note_line import NoteLine
from ui.widgets.tips import name_tip


@dataclass
class Field:
    key: str
    name: str
    #: text / num / date / choice / list（几个名字，逗号隔开）
    kind: str = "text"
    value: object = ""
    #: choice 的几项：(码, 名字)
    options: tuple = ()
    #: 只在另一格是这几个值时才摆：(那一格的键, (值…))
    shown_when: tuple = field(default_factory=tuple)


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return "、".join(str(v) for v in value if str(v).strip())
    if isinstance(value, float) and value == int(value):
        return str(int(value))
    return str(value)


class FieldsDialog(QDialog):
    def __init__(self, title: str, fields: list[Field], saver, *, ok_text: str = "确定",
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("brandRowDialog")
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(T.px(380))
        self._fields = list(fields)
        self._saver = saver
        self._edits: dict[str, QWidget] = {}
        self._labels: dict[str, QLabel] = {}

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(8))
        form = QFormLayout()
        form.setHorizontalSpacing(T.px(10))
        form.setVerticalSpacing(T.px(6))
        for f in self._fields:
            if f.kind == "choice":
                w = QComboBox()
                for code, zh in f.options:
                    w.addItem(zh, code)
                at = w.findData(f.value)
                w.setCurrentIndex(at if at >= 0 else 0)
                w.currentIndexChanged.connect(self._sync_shown)
            elif f.kind == "date":
                from ui.widgets.date_field import DateField

                w = DateField(f.name, text=_text(f.value))
            else:
                w = QLineEdit(_text(f.value))
            w.setObjectName(f"brandRowField_{f.key}")
            name_tip(w, f.name)
            label = QLabel(f.name)
            self._edits[f.key] = w
            self._labels[f.key] = label
            form.addRow(label, w)
        col.addLayout(form)

        self._note = NoteLine()
        self._note.setObjectName("brandRowNote")
        col.addWidget(self._note)
        bottom = QHBoxLayout()
        bottom.addStretch()
        cancel = QPushButton("取消")
        set_btn_role(cancel, "ghost")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        bottom.addWidget(cancel)
        self._ok = QPushButton(ok_text)
        self._ok.setObjectName("brandRowOk")
        set_btn_role(self._ok, "primary")
        self._ok.setAutoDefault(False)
        self._ok.clicked.connect(self.save)
        bottom.addWidget(self._ok)
        col.addLayout(bottom)
        self._sync_shown()
        wire_button_cursors(self)

    def _value_of(self, key: str):
        w = self._edits.get(key)
        if isinstance(w, QComboBox):
            return w.currentData()
        return w.text().strip() if w is not None else ""

    def _sync_shown(self, *_args) -> None:
        for f in self._fields:
            if not f.shown_when:
                continue
            other, values = f.shown_when
            on = self._value_of(other) in values
            self._edits[f.key].setVisible(on)
            self._labels[f.key].setVisible(on)

    def values(self) -> dict:
        """眼下填的那几格（藏着的不交；list 那种拆成几个名字）。"""
        out: dict = {}
        for f in self._fields:
            if not self._edits[f.key].isVisibleTo(self) and f.shown_when:
                continue
            v = self._value_of(f.key)
            if f.kind == "list":
                v = [x.strip() for x in str(v).replace("，", "、").replace(",", "、").split("、") if x.strip()]
            out[f.key] = v
        return out

    def save(self) -> str:
        ok, said = self._saver(self.values())
        self._note.setText(said)
        if ok:
            self.accept()
        return said


# ---------------------------------------------------------------- 几种窗的格子

def category_fields(block=None) -> list[Field]:
    """加一类 / 改一类。改的时候种类不能换（计价方式跟着种类走）。"""
    n = bt.NAMES
    glass_on = ("kind", ("raw_glass",))
    fields = []
    if block is None:
        fields.append(Field("kind", n["kind"], "choice", "raw_glass", bt.KIND_CHOICES))
    else:
        glass_on = ()
    fields.append(Field("name", n["name"], "text", getattr(block, "name", "")))
    if block is None or getattr(block, "kind", "") == "raw_glass":
        fields += [
            Field("glass", n["glass"], "choice", getattr(block, "glass", "") or "超白",
                  tuple((g, g) for g in bt.GLASS_CHOICES), glass_on),
            Field("thickness_min", n["thickness_min"], "num", getattr(block, "thickness_min", None), (), glass_on),
            Field("thickness_max", n["thickness_max"], "num", getattr(block, "thickness_max", None), (), glass_on),
        ]
    return fields


def brand_fields() -> list[Field]:
    n = bt.NAMES
    return [Field("brand", n["brand"]), Field("amount", n["price"], "num"), Field("members", n["members"], "list")]


def price_fields(amount=None) -> list[Field]:
    n = bt.NAMES
    return [Field("amount", n["price"], "num", amount), Field("valid_from", n["valid_from"], "date")]


def rename_fields(name: str = "") -> list[Field]:
    return [Field("name", bt.NAMES["brand"], "text", name)]


def members_fields(members=()) -> list[Field]:
    return [Field("members", bt.NAMES["members"], "list", list(members or []))]


__all__ = ["FieldsDialog", "Field", "brand_fields", "category_fields", "members_fields", "price_fields",
           "rename_fields"]
