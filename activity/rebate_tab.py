"""订单文件夹「返利明细」页签：那张返利审批表，能改、能下载、能打印（2026-12-07 用户第 6 条）。

用户：「在云文件夹的已制合同旁边加一个『返利明细』页签，里面是返利审批表（docs 里有空白的和填好的），可编辑、可下载、可打印」。
带出什么、几格怎么算、人改了存哪儿都在 `bll/rebate_form.py`（网页版同一份）；下载那一份的版式在 `bll/exports_rebate_xls.py`。
这一份只摆界面：

- **进这个页签才读**（`ensure_loaded`）：带出要读这一单的已制合同（只在云上的先取回），进文件夹那一趟不为它多等；
  读在后台（`upload_tasks.run_task`），回来按代次丢掉过时的（又进了别的单）。
- **改了就存**：表里的格、客户、项目改一格，停 `_SAVE_DELAY_MS` 存一次整张（`rebate_form.save`，后台、一次只存一趟，
  存的时候又改了就接着再存一趟）；结算面积、返利总计、合计当场重算（数据，不是提示）。
- 「照合同重新带出」扔掉改过的那一张（先问一句，只留问题 + 对象，铁律 12）；「加一行」「删掉选中的行」；
- 「下载」= 渲成 xlsx 另存为（不登记进档案）；「打印」= 系统打印窗 + `QTextDocument`（`rebate_form.printable_html`）。
带价单据：没有看价权限这个页签根本不摆（`rebate_form.price_ok`，判据在 bll；资源页 `_set_order_only_tabs` 问它）。
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bll import errtext
from bll import rebate_form as rf
from ui.styles.loader import set_btn_role
from ui.widgets.line_icons import IconButton
from ui.widgets.min_rows import keep_rows
from ui.widgets.note_line import NoteLine
from ui.widgets.table_menu import install_row_menu
from ui.widgets.wrap_row import WrapRow

_log = logging.getLogger(__name__)

#: 改一格之后停多久存一次（毫秒；手感参数——连着改几格只存一趟）
_SAVE_DELAY_MS = 800
#: 读 / 存那两趟的名字（退出确认那句话用它）
_LOAD_LABEL = "读返利审批表"
_SAVE_LABEL = "存返利审批表"
#: 表上能改的列（下标照 `rf.COLUMNS`）→ `Row` 的那一格；结算面积（4）与返利总计（7）是算出来的
_EDIT_COLS = {0: "product", 1: "height", 2: "width", 3: "qty", 5: "contract_price", 6: "rebate_price"}
_AREA_COL, _TOTAL_COL = 4, 7
#: 数那几列右对齐（同 `ui/widgets/doc_preview_view` 的写法：不转 int，PySide6 上 int 那个重载已废弃）
_RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter


class RebateTab(QWidget):
    """一个资源页一个。`page` 是资源页（借它的提示条、`_exec_dialogs`、`dialog_parent`、`run_task` 那一套接线）。"""

    def __init__(self, page) -> None:
        super().__init__()
        self._page = page
        self._oid: int | None = None
        self._loaded_for: int | None = None
        self._gen = 0
        self._rebate: rf.Rebate | None = None
        self._filling = False
        self._saving = False
        self._dirty = False
        self._last_dir = ""
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 8, 0, 0)
        col.setSpacing(8)

        bar = WrapRow(spacing=6)
        self._rebuild_btn = QPushButton(rf.REBUILD_LABEL)
        set_btn_role(self._rebuild_btn, "outline")
        self._rebuild_btn.clicked.connect(lambda: self.rebuild())
        bar.addWidget(self._rebuild_btn)
        self._add_btn = IconButton("plus", rf.ADD_ROW_LABEL)
        self._add_btn.clicked.connect(lambda: self.add_row())
        bar.addWidget(self._add_btn)
        self._drop_btn = IconButton("trash", rf.DROP_ROW_LABEL)
        self._drop_btn.clicked.connect(lambda: self.drop_rows())
        bar.addWidget(self._drop_btn)
        self._download_btn = QPushButton(rf.DOWNLOAD_LABEL)
        set_btn_role(self._download_btn, "outline")
        self._download_btn.clicked.connect(lambda: self.download())
        bar.addWidget(self._download_btn)
        self._print_btn = QPushButton(rf.PRINT_LABEL)
        set_btn_role(self._print_btn, "outline")
        self._print_btn.clicked.connect(lambda: self.print_now())
        bar.addWidget(self._print_btn)
        bar.addStretch()
        self._note = NoteLine("")
        self._note.setObjectName("rebateNote")
        bar.addWidget(self._note, stretch=2)
        col.addLayout(bar)

        head = QHBoxLayout()
        head.setSpacing(6)
        self._customer = QLineEdit()
        self._customer.setObjectName("rebateCustomer")
        self._project = QLineEdit()
        self._project.setObjectName("rebateProject")
        for label, edit in (("客户名称", self._customer), ("项目名称", self._project)):
            head.addWidget(QLabel(label))
            head.addWidget(edit, 1)
            edit.textEdited.connect(lambda _t: self._changed())
        col.addLayout(head)

        self._table = QTableWidget(0, len(rf.COLUMNS))
        self._table.setObjectName("rebateTable")
        self._table.setHorizontalHeaderLabels(list(rf.COLUMNS))
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                    | QAbstractItemView.EditTrigger.EditKeyPressed
                                    | QAbstractItemView.EditTrigger.AnyKeyPressed)
        header = self._table.horizontalHeader()
        header.setStretchLastSection(False)
        # 产品名称最长、最要紧：它占剩下的宽；数那几列照表头与格子里的字宽（缺省 100 像素一列，产品名称被截成「6mm白玻…」）
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._table.itemChanged.connect(self._on_item_changed)
        keep_rows(self._table)
        # 右键同全仓每一张表（复制这一格 / 整行、全选、问 AI），外加加一行 / 删掉选中的行；表上的格子不属于哪一份文件，
        # 没有「打开所属文件」（`table_menu._NO_FILE_KINDS` 的 rebate）。问 AI 只带产品名称，不带价
        self._menu = install_row_menu(self._table, kind="rebate", label=rf.TAB_NAME, row_getter=self._row_of,
                                      on_result=self._say, extra=self._menu_extra)
        self._menu.ask_ai.connect(page.ask_ai)
        col.addWidget(self._table, stretch=1)
        self._totals = NoteLine("")
        self._totals.setObjectName("rebateTotals")
        col.addWidget(self._totals)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(_SAVE_DELAY_MS)
        self._save_timer.timeout.connect(self._save_now)
        self._sync_buttons()

    # ---------------------------------------------------------------- 资源页调

    def set_order(self, order_id) -> None:
        """进了哪一单的文件夹（None = 出来了 / 范围视图）。换了单就扔掉眼前这一张、等进这个页签再读。"""
        oid = order_id if isinstance(order_id, int) and not isinstance(order_id, bool) else None
        if oid == self._oid:
            return
        self._flush()
        self._oid = oid
        self._loaded_for = None
        self._gen += 1
        self._show(None)

    def ensure_loaded(self) -> str:
        """这个页签露出来了：这一单还没读过就读（后台）。返回此刻那一句（用例里当场读完是结果）。"""
        if self._oid is None or self._loaded_for == self._oid:
            return ""
        return self.reload()

    def reload(self) -> str:
        oid = self._oid
        if oid is None:
            return ""
        self._loaded_for = oid
        self._gen += 1
        gen = self._gen
        outcome: list[str] = []

        def job(conn, _report):
            got = rf.build(conn, oid)
            return got, got.said, True

        def on_done(payload, said, _ok):
            if gen != self._gen or oid != self._oid:
                return                                        # 又进了别的单 / 又读了一趟
            if isinstance(payload, rf.Rebate):
                self._show(payload)
                outcome.append(payload.said)
            else:
                self._loaded_for = None                       # 没读成：下次进这个页签再读
                self._note.setText(str(said or ""))
                outcome.append(str(said or ""))

        from activity import upload_tasks

        upload_tasks.run_task(self._page, job, label=_LOAD_LABEL, on_done=on_done, transfer=False,
                              ask_on_quit=False)
        return outcome[0] if outcome else ""

    def stop(self) -> None:
        """关窗前：手上还没存的那几格当场存一趟（后台照样被壳层等到停）。"""
        self._flush()

    # ---------------------------------------------------------------- 摆

    def _show(self, rebate: rf.Rebate | None) -> None:
        self._rebate = rebate
        self._filling = True
        try:
            self._customer.setText(rebate.customer if rebate else "")
            self._project.setText(rebate.project if rebate else "")
            rows = list(rebate.rows) if rebate else []
            self._table.setRowCount(len(rows))
            for r, row in enumerate(rows):
                self._put_row(r, row)
        finally:
            self._filling = False
        self._refresh_computed()
        if rebate is None:
            self._note.setText("")
        else:
            self._note.setText(rebate.said or rebate.source)
        self._sync_buttons()

    def _put_row(self, r: int, row: rf.Row) -> None:
        for c, key in _EDIT_COLS.items():
            item = QTableWidgetItem(str(getattr(row, key) or ""))
            if c != 0:
                item.setTextAlignment(_RIGHT)
            self._table.setItem(r, c, item)
        for c in (_AREA_COL, _TOTAL_COL):
            item = QTableWidgetItem("")
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            item.setTextAlignment(_RIGHT)
            self._table.setItem(r, c, item)

    def _refresh_computed(self) -> None:
        """结算面积、返利总计两列与下面那一行合计照眼前的格子重算（数据）。"""
        rebate = self._rebate
        if rebate is None:
            self._totals.setText("")
            return
        self._filling = True
        try:
            for r, row in enumerate(rebate.rows):
                self._cell(r, _AREA_COL).setText(rf.fmt(rf.area(row, rebate.min_area), 4))
                self._cell(r, _TOTAL_COL).setText(rf.fmt(rf.rebate_total(row, rebate.min_area), 2))
        finally:
            self._filling = False
        self._totals.setText(rf.totals_line(rebate))

    def _cell(self, r: int, c: int) -> QTableWidgetItem:
        item = self._table.item(r, c)
        if item is None:
            item = QTableWidgetItem("")
            self._table.setItem(r, c, item)
        return item

    def _sync_buttons(self) -> None:
        have = self._rebate is not None
        for w in (self._rebuild_btn, self._add_btn, self._drop_btn, self._download_btn, self._print_btn,
                  self._customer, self._project, self._table):
            w.setEnabled(have and self._oid is not None)

    # ---------------------------------------------------------------- 改

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._filling or self._rebate is None:
            return
        key = _EDIT_COLS.get(item.column())
        r = item.row()
        if key is None or not (0 <= r < len(self._rebate.rows)):
            return
        setattr(self._rebate.rows[r], key, item.text().strip())
        self._changed()

    def _changed(self) -> None:
        if self._filling or self._rebate is None:
            return
        self._rebate.customer = self._customer.text().strip()
        self._rebate.project = self._project.text().strip()
        self._rebate.edited = True
        self._rebate.source = rf.FROM_EDITED
        self._dirty = True
        self._refresh_computed()
        self._save_timer.start()

    def _row_of(self, index: int) -> dict | None:
        rows = self._rebate.rows if self._rebate is not None else []
        if not 0 <= index < len(rows):
            return None
        return {"index": index, "name": rows[index].product}

    def _menu_extra(self, menu, rows: list[dict]) -> None:
        menu.addSeparator()
        act = menu.addAction(rf.ADD_ROW_LABEL, self.add_row)
        act.setEnabled(self._rebate is not None)
        picked = [int(r["index"]) for r in rows or () if isinstance(r, dict) and r.get("index") is not None]
        act = menu.addAction(rf.DROP_ROW_LABEL, lambda: self.drop_rows(picked))
        act.setEnabled(bool(picked))

    def _say(self, said: str) -> None:
        if said:
            self._page._hint.setText(said)  # noqa: SLF001 - 资源页的提示条

    def add_row(self) -> str:
        if self._rebate is None:
            return ""
        self._rebate.rows.append(rf.Row())
        r = len(self._rebate.rows) - 1
        self._filling = True
        try:
            self._table.setRowCount(len(self._rebate.rows))
            self._put_row(r, self._rebate.rows[r])
        finally:
            self._filling = False
        self._table.setCurrentCell(r, 0)
        self._changed()
        return ""

    def drop_rows(self, rows: list[int] | None = None) -> str:
        """删掉选中的行（`rows` 给了按它删，用例与网页版那条路）。没选中说一句。"""
        if self._rebate is None:
            return ""
        picked = sorted({int(i) for i in (rows if rows is not None else
                                          [x.row() for x in self._table.selectedIndexes()])
                         if 0 <= int(i) < len(self._rebate.rows)}, reverse=True)
        if not picked:
            self._page._hint.setText(rf.NO_ROWS_PICKED)  # noqa: SLF001 - 资源页的提示条
            return rf.NO_ROWS_PICKED
        for i in picked:
            del self._rebate.rows[i]
        self._show(self._rebate)
        self._changed()
        return ""

    def rebuild(self, *, confirmed: bool = False) -> str:
        """「照合同重新带出」：扔掉改过的那一张、照已制合同 / 明细重新带出。改过的先问一句。"""
        if self._oid is None or self._rebate is None:
            return ""
        if self._rebate.edited and not confirmed and not self._ask_rebuild():
            return ""
        oid = self._oid
        self._save_timer.stop()
        self._dirty = False
        self._gen += 1
        gen = self._gen
        outcome: list[str] = []

        def job(conn, _report):
            said = rf.forget(conn, oid)
            got = rf.build(conn, oid)
            return got, said, True

        def on_done(payload, said, _ok):
            if gen != self._gen or oid != self._oid:
                return
            if isinstance(payload, rf.Rebate):
                self._show(payload)
            self._page._hint.setText(str(said or ""))  # noqa: SLF001
            outcome.append(str(said or ""))

        from activity import upload_tasks

        self._loaded_for = oid
        upload_tasks.run_task(self._page, job, label=_LOAD_LABEL, on_done=on_done, transfer=False)
        return outcome[0] if outcome else ""

    def _ask_rebuild(self) -> bool:
        if not getattr(self._page, "_confirm_dialogs", True):
            return True
        from ui.widgets.confirm_dialog import ask

        return ask(self._page.dialog_parent(), rf.REBUILD_LABEL, "照合同重新带出这一单的返利审批表？",
                   confirm_text=rf.REBUILD_LABEL, cancel_text="再想想")

    # ---------------------------------------------------------------- 存

    def _flush(self) -> None:
        if self._dirty:
            self._save_timer.stop()
            self._save_now()

    def _save_now(self) -> str:
        """存整张（后台；一次只存一趟，存的时候又改了就接着再存）。"""
        if self._rebate is None or self._oid is None or not self._dirty:
            return ""
        if self._saving:
            self._save_timer.start()
            return ""
        self._saving = True
        self._dirty = False
        oid = self._oid
        snapshot = rf.from_json(oid, self._rebate.to_json(), min_area=self._rebate.min_area)
        outcome: list[str] = []

        def job(conn, _report):
            said = rf.save(conn, oid, snapshot)
            return None, said, said == rf.SAVED

        def on_done(_payload, said, ok):
            self._saving = False
            if not ok:
                self._dirty = True                             # 没存成：留着，下次改一格再存
                self._page._hint.setText(str(said or ""))     # noqa: SLF001
            outcome.append(str(said or ""))
            if self._dirty and self._oid == oid:
                self._save_timer.start()

        from activity import upload_tasks

        upload_tasks.run_task(self._page, job, label=_SAVE_LABEL, on_done=on_done, transfer=False)
        return outcome[0] if outcome else ""

    # ---------------------------------------------------------------- 下载 / 打印

    def download(self, path: str | None = None) -> str:
        """渲成 xlsx 另存为（`path` 给了就不问，用例那条路）。不登记进档案。"""
        if self._rebate is None:
            return ""
        from bll.exports_rebate_xls import file_stem, render_rebate

        if path is None:
            if not getattr(self._page, "_exec_dialogs", True):
                return ""
            from PySide6.QtWidgets import QFileDialog

            start = str(Path(self._last_dir or str(Path.home())) / f"{file_stem(self._rebate.customer, self._rebate.project)}.xlsx")
            path, _flt = QFileDialog.getSaveFileName(self._page.dialog_parent(), rf.DOWNLOAD_TITLE, start,
                                                     "Excel 工作簿 (*.xlsx)")
            if not path:
                return ""
        if not str(path).lower().endswith(".xlsx"):
            path = f"{path}.xlsx"
        try:
            out, said = render_rebate(self._rebate, out_path=path)
        except (PermissionError, ValueError, OSError) as exc:
            said = f"返利审批表没下载成：{errtext.said(exc)}"
            self._page._hint.setText(said)  # noqa: SLF001
            return said
        self._last_dir = str(Path(out).parent)
        said = f"已存到 {out}。"
        self._page._hint.setText(said)  # noqa: SLF001
        return said

    def printable(self) -> str:
        """打印那一份的 HTML（用例拿它核内容）。"""
        return rf.printable_html(self._rebate) if self._rebate is not None else ""

    def print_now(self) -> str:
        """系统打印窗 + `QTextDocument` 印出来。离屏用例不弹窗。"""
        if self._rebate is None or not getattr(self._page, "_exec_dialogs", True):
            return ""
        from PySide6.QtGui import QTextDocument
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter

        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        dlg = QPrintDialog(printer, self._page.dialog_parent())
        dlg.setWindowTitle(rf.PRINT_LABEL)
        try:
            if int(dlg.exec()) != 1:
                return ""
        finally:
            dlg.deleteLater()
        doc = QTextDocument()
        doc.setHtml(self.printable())
        try:
            doc.print_(printer)
        except Exception as exc:  # noqa: BLE001 - 打印机那一层出什么错都只说没印成
            _log.exception("打印返利审批表出错")
            said = f"返利审批表没印成：{errtext.said(exc)}"
            self._page._hint.setText(said)  # noqa: SLF001
            return said
        said = "已交给打印机。"
        self._page._hint.setText(said)  # noqa: SLF001
        return said
