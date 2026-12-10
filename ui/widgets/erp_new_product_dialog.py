"""「新建产品」那一窗（2026-12-02，`bll/erp_api/new_product`）：合同上这个产品 ERP 里没有，照 ERP 现成的层拼一个新产品，
一层一行摆给人看、就地挑。

用户 2026-12-02：「录入erp的时候没法新建产品名称，依旧只能对应erp现有的产品」；查下来是合同上某一层的写法 ERP 里一个都没有
（差几个字），或者拼出来的名字和合同不逐字一样，整份就作废了。拍板「逐层从 ERP 半成品里挑」：
- 一层一行：第几层、合同上这一层、ERP 里的这一层（下拉，能打字搜；能挑的 = 产品清单里同一种位置上 ERP 用过的层名，最像的在前，
  `order_push.layer_choices` 零请求）。程序找到了的预选，找不到的空着等人挑。
- 底下摆数据：产品名称（照挑的各层按 ERP 规矩拼）、照着建的那个现成产品；拼出来的名字 ERP 里已经有了也说出来（点了就用那一个）。
- 换了一层就照新挑的重拼（`order_push.plan_new_product`，读几次 ERP 产品的层；界面线程上最多等 `UI_WAIT_S` 秒）。
- 每一层都挑了、拼得成才能点「新建这个产品」；ERP 里根本没有这种结构的现成产品时，窗底下只说那一句原因。
- 每一层下拉最后一项「新建这一层」（2026-12-04 用户「所有在erp里可以新建的都需要能新建」）：开「新建这一层」那一窗
  （`erp_new_layer_dialog`，照 ERP 产品定义窗那几格从字典里挑），挑好的那一份当这一层的挑法交给 `plan_new_product`；
  新拼的那一层在下拉里写「名字（新建）」。
- 合同上写的胶深 ERP 胶深字典里没有（「胶深18mm」而字典里只有 8 / 10 / 12）：底下一格「新建胶深「18mm」」，勾上就照这一档重拼
  （`order_push.choose_new_entry`，录的时候先在 ERP 胶深里加这一档，`bll/erp_api/datadict`），去掉就退回去（同一天同一句话）。

零业务逻辑：拼法、挑法都在 `bll/erp_api`；这扇窗只摆、只把人挑的交回（`picks()`），真建是录的时候（`order_push._ensure_products`）。
铁律 12：只有名字、数据与一句结果。`QDialog` 不是 `QMessageBox`（要进 Win7 弹窗关）。
"""

from __future__ import annotations

from contextlib import contextmanager

from PySide6.QtCore import QStringListModel, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from bll.widgets import erp_text as _et
from ui.widgets.cell_widgets import fit_rows, put_cell_widget
from ui.widgets.min_rows import keep_rows
from ui.widgets.tips import bare_placeholder


def _item(text: str) -> QTableWidgetItem:
    it = QTableWidgetItem(str(text))
    it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
    return it


class ErpNewProductDialog(QDialog):
    """`picks()` 交回 {层号: ERP 层名}（人挑的与程序找到的都在里面）；`exec()` 回 1 = 点了「新建这个产品」。"""

    def __init__(self, plan, row: int, *, session=None, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("erpNewProductDialog")
        self.setWindowTitle(_et.NEW_PRODUCT_TITLE)
        self.setModal(True)
        self.resize(760, 460)
        self._plan = plan
        self._row = row
        self._session = session
        self._filling = False
        self._picks: dict = {}
        self._build()
        self._fill()

    # ---- 摆 ----
    def _build(self) -> None:
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)
        head = QFormLayout()
        head.setSpacing(6)
        self._contract = QLabel()
        self._contract.setObjectName("erpNewProductContract")
        self._contract.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        head.addRow(_et.NEW_PRODUCT_CONTRACT, self._contract)
        v.addLayout(head)
        self._layers = QTableWidget(0, len(_et.LAYER_COLUMNS))
        self._layers.setObjectName("erpNewProductLayers")
        self._layers.setHorizontalHeaderLabels(list(_et.LAYER_COLUMNS))
        self._layers.verticalHeader().setVisible(False)
        self._layers.horizontalHeader().setStretchLastSection(True)
        keep_rows(self._layers)                          # 起码看得见三行（铁律 13）
        v.addWidget(self._layers, 1)
        tail = QFormLayout()
        tail.setSpacing(6)
        self._name = QLabel()
        self._name.setObjectName("erpNewProductName")
        self._name.setWordWrap(True)
        self._name.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        tail.addRow(_et.NEW_PRODUCT_NAME, self._name)
        self._template = QLabel()
        self._template.setObjectName("erpNewProductTemplate")
        self._template.setWordWrap(True)
        tail.addRow(_et.NEW_PRODUCT_TEMPLATE, self._template)
        self._existing_label = QLabel(_et.NEW_PRODUCT_EXISTING)
        self._existing = QLabel()
        self._existing.setObjectName("erpNewProductExisting")
        tail.addRow(self._existing_label, self._existing)
        v.addLayout(tail)
        self._glue = QCheckBox()
        self._glue.setObjectName("erpNewProductGlue")
        self._glue.setVisible(False)
        self._glue.toggled.connect(self.toggle_glue)
        v.addWidget(self._glue)
        self._status = QLabel("")
        self._status.setObjectName("erpNewProductStatus")
        self._status.setWordWrap(True)
        v.addWidget(self._status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self._ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self._ok.setText(_et.NEW_PRODUCT_OK)
        self._ok.setObjectName("erpNewProductOk")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(_et.PUSH_CANCEL)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)

    def _draft(self):
        from bll.erp_api import match

        line = self._plan.lines[self._row]
        return self._plan.product_drafts.get(match.norm(line["product"]))

    def _fill(self) -> None:
        from bll.erp_api import order_push

        plan, row = self._plan, self._row
        line = plan.lines[row]
        self._contract.setText(str(line["product"] or _et.NOT_GIVEN))
        choices = order_push.layer_choices(plan, row)
        self._filling = True
        try:
            self._layers.setRowCount(len(choices))
            for r, choice in enumerate(choices):
                self._layers.setItem(r, 0, _item(str(r + 1)))
                self._layers.setItem(r, 1, _item(choice["part"]))
                put_cell_widget(self._layers, r, 2, self._layer_box(r, choice))
                if choice["pick"]:
                    self._picks[r] = choice["pick"]
                else:
                    self._picks.pop(r, None)
        finally:
            self._filling = False
        self._layers.resizeColumnsToContents()
        fit_rows(self._layers)
        self._show_result()

    def _layer_box(self, r: int, choice: dict) -> QComboBox:
        box = QComboBox()
        box.setObjectName("erpNewProductLayerPick")
        box.setAccessibleName(_et.LAYER_COLUMNS[2])
        options = list(choice["options"])
        spec = choice.get("spec")
        if choice["pick"] and choice["pick"] not in options and not spec:
            options.insert(0, choice["pick"])
        if spec:                                    # 挑过「新建这一层」：那一份在最上面（数据就是那一份挑法）
            shown = choice["pick"] + (_et.LAYER_NEW_MARK if choice.get("new") else "") if choice["pick"] else _et.NEW_LAYER
            box.addItem(shown, dict(spec))
        for name in options:
            box.addItem(name, name)
        box.addItem(_et.NEW_LAYER, {_et.NEW_LAYER_KEY: True})
        box.setEditable(True)
        box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        completer = QCompleter(QStringListModel(options, box), box)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        box.setCompleter(completer)
        box.setCurrentIndex(0 if spec else (box.findData(choice["pick"]) if choice["pick"] else -1))
        if not choice["pick"] and not spec:
            bare_placeholder(box.lineEdit(), "搜索")
        box.activated.connect(lambda i, layer=r, b=box: self.pick_layer(layer, b.itemData(i)))
        completer.activated[str].connect(lambda text, layer=r: self.pick_layer(layer, text))
        return box

    def _show_result(self) -> None:
        """底下那几格与「新建这个产品」能不能点：照现在这一份草稿。"""
        from bll.erp_api import order_push

        draft = self._draft()
        ready = order_push.can_create_product(self._plan, self._row)
        name = str((ready.form.get("itemname") if ready is not None else "") or "")
        self._name.setText(name or _et.NOT_GIVEN)
        self._template.setText(str(getattr(draft, "template", "") or _et.NOT_GIVEN))
        existing = order_push.same_name_item(self._plan, ready) if ready is not None else None
        self._existing_label.setVisible(existing is not None)
        self._existing.setVisible(existing is not None)
        self._existing.setText(str((existing or {}).get("ItemName") or ""))
        self._ok.setEnabled(ready is not None)
        glue, chosen = order_push.glue_choice(self._plan, self._row)
        self._glue.blockSignals(True)
        try:
            self._glue.setText(_et.new_glue(glue) if glue else "")
            self._glue.setAccessibleName(_et.new_glue(glue) if glue else "")
            self._glue.setChecked(chosen)
            self._glue.setVisible(bool(glue))
        finally:
            self._glue.blockSignals(False)
        problems = list(getattr(draft, "problems", []) or []) if ready is None else []
        self._status.setText(_et.product_not_made(self._plan.lines[self._row]["product"], problems[0])
                             if problems else "")

    @contextmanager
    def _waiting(self):
        from bll.erp_api.session import UI_WAIT_S

        waiting = getattr(self._session, "waiting", None)
        if callable(waiting):
            with waiting(UI_WAIT_S):
                yield
        else:
            yield

    # ---- 人挑 ----
    #: 「新建这一层」那一窗 exec 不 exec（None = 看平台：离屏不 exec，窗建好留在 `last_new_layer_dialog` 给用例自己点）
    _exec_new_layer = None
    last_new_layer_dialog = None

    def new_layer(self, layer: int) -> bool:
        """第 layer 层（从 0 数）挑了「新建这一层」：读 ERP 字典（每一份草稿一次）、开「新建这一层」那一窗，点了「确定」就照挑的重拼。
        开不出（样板没有、字典读不出）把原因写在窗底下；取消、开不出回 False（下拉退回原来那一个）。"""
        from bll.erp_api import order_push
        from bll.erp_api.session import ErpError
        from ui.widgets.erp_new_layer_dialog import ErpNewLayerDialog

        try:
            with self._waiting():
                form = order_push.new_layer_form(self._session, self._plan, self._row, layer)
        except ErpError as exc:
            self._status.setText(exc.said)
            self._fill()
            return False
        if isinstance(form, str):
            self._status.setText(_et.layer_not_made(form))
            self._fill()
            return False
        parts = order_push.layer_choices(self._plan, self._row)
        part = parts[layer]["part"] if 0 <= layer < len(parts) else ""
        dlg = ErpNewLayerDialog(form, part=part, parent=self)
        self.last_new_layer_dialog = dlg
        run = self._exec_new_layer
        if run is None:
            from PySide6.QtGui import QGuiApplication

            run = QGuiApplication.platformName() != "offscreen"
        if not run:
            self._fill()
            return False
        try:
            if int(dlg.exec()) != 1:
                self._fill()
                return False
            spec = dlg.spec()
        finally:
            dlg.deleteLater()
        self.pick_layer(layer, spec)
        return True

    def toggle_glue(self, on: bool) -> None:
        """「新建胶深」勾上 / 去掉：记下来（录的时候先在 ERP 胶深里加这一档）、用到合同胶深的新建产品草稿照旧的挑法重拼，再摆。"""
        from bll.erp_api import order_push
        from bll.erp_api.session import ErpError

        if self._filling:
            return
        glue, _chosen = order_push.glue_choice(self._plan, self._row)
        why = ""
        try:
            with self._waiting():
                if on and glue:
                    why = order_push.choose_new_entry(self._plan, "glue", glue, session=self._session)
                else:
                    order_push.clear_new_entry(self._plan, "glue", session=self._session)
        except ErpError as exc:
            self._status.setText(exc.said)
            return
        self._fill()
        if why:
            self._status.setText(_et.dict_not_made(why))

    def pick_layer(self, layer: int, name) -> None:
        """第 layer 层（从 0 数）挑了 ERP 的这一层（层名），或「新建这一层」那一窗交回的挑法（dict）：照新挑的重拼一份
        （读几次 ERP 产品的层），再摆。挑的是「新建这一层」那一项就开那一窗（`new_layer`）。"""
        from bll.erp_api import order_push
        from bll.erp_api.session import ErpError

        if self._filling:
            return
        if (isinstance(name, dict) and name.get(_et.NEW_LAYER_KEY)) or name == _et.NEW_LAYER:
            self.new_layer(layer)
            return
        if not isinstance(name, dict):
            name = str(name or "").strip()
        if not name or self._picks.get(layer) == name:
            return
        self._picks[layer] = name
        draft = self._draft()
        picks = dict(getattr(draft, "picks", {}) or {})
        picks[layer] = name
        try:
            with self._waiting():
                order_push.plan_new_product(self._session, self._plan, self._row, picks)
        except ErpError as exc:
            self._status.setText(exc.said)
            return
        self._fill()

    def picks(self) -> dict:
        """人挑过的那几层（{层号: ERP 层名，或「新建这一层」的挑法 dict}）；程序找到、人没动的不在里面（交回去照旧由程序找）。"""
        draft = self._draft()
        return dict(getattr(draft, "picks", {}) or {})
