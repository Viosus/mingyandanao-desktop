"""「指定图纸」窗（2026-12-02 车间草稿本）：排单的人定一张任务单的哪一行、整张单挂哪几页图纸。

定位
----
纯视图：不碰库、不起线程。调用方（`activity/shop_activity.py`）先在后台拿好 `pins.choices(conn, v, 订单号)`
（`pages`：这一单文件夹里能挑的全部图纸页；`pins`：现在的记录）与这张单的清单（`service.open_sheet` 的 manifest，要 `rows`），
交进来；人点「保存」窗就 `accept()`，调用方读 `changes()`，在后台对改过的那几项调 `pins.set_row` / `set_sheet` / `set_none` /
`set_all`，再 `shop_board().rematch(订单号)` 让变了的任务单出新版。

摆法
----
- 左边一列：「整张任务单」+ 这张单的每一行（序 楼层编号 宽×高）。
- 右边：这一单全部图纸页的勾选清单（标题、文件名第几页）；现在哪张任务单都没用上的那一页后面写「没对上」（数据，不是提示）。
  选左边哪一项，右边勾着的就是那一项指定的页（`pins["rows"][任务单号][行键]` / `pins["sheets"][任务单号]`）；改勾就是改那一项。
- 底下两个勾选：「这张没有图」「整单的图纸全给每张任务单」。
任务单号按 `model.clean_no` 比（记录里存的是规整过的号）。字只有名字与数据（铁律 12）；纯文字（铁律 5）。QDialog（Win7 弹窗关真 exec 它）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from bll.shop import model, text
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors

TITLE = "指定图纸"
NONE_BOX = "这张没有图"
ALL_BOX = "整单的图纸全给每张任务单"
SAVE_BTN = "保存"
CLOSE_BTN = "关闭"
#: 左边那一列里「整张任务单」那一项的键（行键不会是空串）
SHEET_KEY = ""


def _pick(section, task_no: str):
    """记录里按任务单号取一格（号规整过再比）。"""
    want = model.clean_no(task_no)
    for key, value in (section or {}).items():
        if model.clean_no(key) == want:
            return value
    return None


def _num(value) -> str:
    return model.num_text(value) or text.NOT_GIVEN


class ShopPinDialog(QDialog):
    """`ShopPinDialog(task_no=…, rows=清单的 rows, pages=choices 的 pages, pins=choices 的 pins)`；保存后读 `changes()`。"""

    def __init__(self, *, task_no: str, rows, pages, pins, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("shopPinDialog")
        self.setWindowTitle(f"{TITLE}　{task_no}" if task_no else TITLE)
        self.setModal(True)
        pins = pins if isinstance(pins, dict) else {}
        self._pages = [p for p in (pages or ()) if isinstance(p, dict) and str(p.get("key") or "")]
        known = {str(p["key"]) for p in self._pages}
        mine = _pick(pins.get("rows"), task_no)
        mine = mine if isinstance(mine, dict) else {}
        sheet = _pick(pins.get("sheets"), task_no)
        self._rows = [r for r in (rows or ()) if isinstance(r, dict) and str(r.get("key") or "")]
        # 每一项此刻勾着哪几页（键 → [图纸页键]）；打开时的样子另记一份比改没改
        self._draft: dict = {SHEET_KEY: [str(k) for k in (sheet or []) if str(k) in known]}
        for r in self._rows:
            key = str(r["key"])
            self._draft[key] = [str(k) for k in (mine.get(key) or []) if str(k) in known]
        self._base = {k: list(v) for k, v in self._draft.items()}
        self._base_none = model.clean_no(task_no) in {model.clean_no(t) for t in (pins.get("none") or [])}
        self._base_all = bool(pins.get("all"))
        self._filling = False

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(8))
        head = QLabel(TITLE)
        head.setProperty("class", "formSectionTitle")
        col.addWidget(head)

        body = QHBoxLayout()
        body.setSpacing(T.px(12))
        self._targets = QListWidget()
        self._targets.setObjectName("shopPinTargets")
        whole = QListWidgetItem(text.WHOLE_SHEET)
        whole.setData(Qt.ItemDataRole.UserRole, SHEET_KEY)
        self._targets.addItem(whole)
        for r in self._rows:
            label = text.ROW_LINE.format(seq=_num(r.get("seq")), glass_no=str(r.get("glass_no") or text.NOT_GIVEN),
                                         w=_num(r.get("w")), h=_num(r.get("h")))
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, str(r["key"]))
            self._targets.addItem(item)
        self._targets.currentRowChanged.connect(self._fill_pages)
        body.addWidget(self._targets, 2)
        self._page_list = QListWidget()
        self._page_list.setObjectName("shopPinPages")
        self._page_list.itemChanged.connect(self._on_page_changed)
        body.addWidget(self._page_list, 3)
        col.addLayout(body, 1)

        self._none_box = QCheckBox(NONE_BOX)
        self._none_box.setChecked(self._base_none)
        col.addWidget(self._none_box)
        self._all_box = QCheckBox(ALL_BOX)
        self._all_box.setChecked(self._base_all)
        col.addWidget(self._all_box)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self._save_btn = QPushButton(SAVE_BTN)
        self._save_btn.setObjectName("shopPinSave")
        set_btn_role(self._save_btn, "primary")
        self._save_btn.clicked.connect(self.accept)
        buttons.addWidget(self._save_btn)
        close = QPushButton(CLOSE_BTN)
        set_btn_role(close, "ghost")
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        col.addLayout(buttons)

        self._targets.setCurrentRow(0)
        self.resize(T.px(760), T.px(520))
        wire_button_cursors(self)

    # ---------------------------------------------------------------- 左边选哪一项，右边摆它勾的页

    def _target_key(self) -> str:
        item = self._targets.currentItem()
        return str(item.data(Qt.ItemDataRole.UserRole) or "") if item is not None else SHEET_KEY

    def _fill_pages(self, _row: int = 0) -> None:
        picked = set(self._draft.get(self._target_key(), []))
        self._filling = True
        try:
            self._page_list.clear()
            for page in self._pages:
                where = text.DRAWING_PAGE.format(file=str(page.get("file") or text.NOT_GIVEN),
                                                 page=_num(page.get("page")))
                parts = [str(page.get("title") or "").strip(), where]
                if page.get("unused"):
                    parts.append(text.DRAWING_UNUSED)
                item = QListWidgetItem("　".join(p for p in parts if p))
                item.setData(Qt.ItemDataRole.UserRole, str(page["key"]))
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if str(page["key"]) in picked else Qt.CheckState.Unchecked)
                self._page_list.addItem(item)
        finally:
            self._filling = False

    def _on_page_changed(self, _item) -> None:
        if self._filling:
            return
        picked = []
        for i in range(self._page_list.count()):
            item = self._page_list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                picked.append(str(item.data(Qt.ItemDataRole.UserRole)))
        self._draft[self._target_key()] = picked

    # ---------------------------------------------------------------- 改了什么

    def changes(self) -> dict:
        """改过的那几项：`rows` {行键: [图纸页键]}（空列表 = 不再指定）、`sheet` [图纸页键] 或 None（没改）、
        `none` / `all` 布尔或 None（没改）。"""
        rows = {k: list(v) for k, v in self._draft.items()
                if k != SHEET_KEY and list(v) != self._base.get(k, [])}
        sheet = self._draft.get(SHEET_KEY, [])
        none_now, all_now = self._none_box.isChecked(), self._all_box.isChecked()
        return {"rows": rows,
                "sheet": list(sheet) if list(sheet) != self._base.get(SHEET_KEY, []) else None,
                "none": none_now if none_now != self._base_none else None,
                "all": all_now if all_now != self._base_all else None}
