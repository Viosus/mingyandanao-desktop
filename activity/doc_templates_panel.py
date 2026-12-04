"""设置页「出单格式」那一组：这家公司自己的单据格式，在这里换、新建、改标记、停用、还原、看历史（2026-12-03，单据格式自助管理一期）。

由来：中融玻璃上线计划「中融人员可以在软件里随时更换任一种单据的格式文件，也可以新建一种格式保存使用」。用户拍板一期：
先只做 Excel、交与生效分开（同绘图标准）、入口 = 设置页一组 + 整理页「其他」转完能存成本厂格式。

摆什么
------
一张表（名字 / 照哪种单据 / 状态 / 谁改的 / 什么时候），原有格式一份不少、本厂新建的接在后面；下面一排键：
换成本厂的文件、新建格式、改标记、停用、启用、还原成随程序发的、历史版本、另存为——亮哪几颗只问
`company_templates.row_actions`，灰着不说为什么（铁律 12）。键上的名字不带省略号（护栏把「…」当句读）。

口径（别退回去）
----------------
- **这里一件判据都不写**：认表、写占位、核在 `bll/formats/template_mark.py`；存、取、停用、还原、回滚在
  `bll/formats/company_templates.py`（有「审核确认」的当场生效，没有的停在待确认，由它自己判）。
- **连库、传文件桶都在后台**（设置页的 `_run_job`，同绘图标准）：读现状、交一版、停用 / 启用、还原、读历史、回滚、
  取回现有那一份模板（改标记、另存为）。测试缝只有 `upload_tasks.SYNC`。
- 标记窗（`ui/widgets/template_mark_dialog.py`）在界面线程上开，认不出的标签它自己在后台问模型。
- 连的公司库换了（换了账号）：表清空重读，上一家的格式不带过来。
- 界面上只有名字、数据、结果：结果一句写进设置页底下那一行（`said`）。
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from bll import errtext
from bll.formats import company_templates as ct
from bll.widgets import doc_template_text as tx
from bll.widgets.theme import T
from ui.styles.loader import mark_panel, mark_table, set_btn_role, wire_button_cursors
from ui.widgets.table_menu import install_row_menu
from ui.widgets.tips import item_data_tip
from ui.widgets.wrap_row import WrapRow

log = logging.getLogger(__name__)

#: 设置页 `_run_job` 里这一组的活共用的那一把
JOB_KEY = "doc_templates"


def _connect():
    from bll.store import db

    try:
        return db.connect(), ""
    except OSError as exc:
        return None, errtext.said(exc)


def _read_state():
    conn, why = _connect()
    if conn is None:
        return ct.State(trouble=why)
    try:
        return ct.state(conn)
    finally:
        conn.close()


def _write_job(fn):
    """交一版 / 停用 / 还原 / 回滚（后台跑）：(成没成, 那一句, 之后库里的样子)。`fn(conn)` 回 (成没成, 那一句)。"""
    conn, why = _connect()
    if conn is None:
        return False, why, None
    try:
        ok, said = fn(conn)
        return ok, said, ct.state(conn)
    finally:
        conn.close()


def _history_job(key: str):
    """读这一份格式的每一版（后台跑）：(每一版, 现在生效的那一版的编号, 读不出的原因)。"""
    conn, why = _connect()
    if conn is None:
        return [], None, why
    try:
        from bll.rules import store

        rule = store.find_slot(conn, "", ct.slug_of(key))
        if rule is None:
            return [], None, ""
        live = rule.live_version_id if not rule.closed else None
        return store.versions_of(conn, rule.id), live, ""
    except Exception as exc:  # noqa: BLE001
        return [], None, errtext.said(exc)
    finally:
        conn.close()


def _fetch_job(template, original):
    """把现有那一份模板与原件取回本机（后台跑，可能要走文件桶）：(模板路径, 原件字节, 原件名, 取不回的原因)。"""
    path, why = ct.fetch(template) if template is not None else (None, ct.NOT_HERE)
    if path is None:
        return None, b"", "", why
    data, name = b"", ""
    if original is not None:
        got, _why = ct.fetch(original)
        if got is not None:
            data, name = got.read_bytes(), original.name or got.name
    return path, data, name, ""


class DocTemplatesPanel(QFrame):
    """设置页「出单格式」那一组。`host` 是设置页（借它的 `_run_job` / `dialog_parent` / `_exec_dialogs`）。"""

    said = Signal(str)
    #: 右键「问 AI」（同价目表那一组，设置页接到壳层）
    ask_ai = Signal(str)

    def __init__(self, host) -> None:
        super().__init__()
        self._host = host
        self.setObjectName("docTemplatesPanel")
        mark_panel(self)
        self._state = None
        self._busy = False
        self._db_key = ""
        self._last_dialog = None

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(14), T.px(10), T.px(14), T.px(12))
        col.setSpacing(T.px(8))
        self._table = QTableWidget(0, len(tx.LIST_HEADERS))
        self._table.setObjectName("docTemplatesTable")
        self._table.setHorizontalHeaderLabels(list(tx.LIST_HEADERS))
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.itemSelectionChanged.connect(self._sync_buttons)
        mark_table(self._table)
        # 公用的右键菜单（复制、问 AI；同每一张表）+ 这一组自己的几样（照 `row_actions` 摆）
        menu = install_row_menu(self._table, kind="doc_template", label=tx.SECTION, row_getter=self._row_dict,
                                extra=self._menu_extra)
        menu.ask_ai.connect(self.ask_ai)
        col.addWidget(self._table, 1)

        keys = WrapRow()
        self._buttons: dict = {}
        for action, name, fn in (("replace", tx.REPLACE, self.replace_file), ("new", tx.NEW, self.new_format),
                                 ("edit", tx.EDIT, self.edit_marks), ("disable", tx.DISABLE, self.disable),
                                 ("enable", tx.ENABLE, self.enable), ("restore", tx.RESTORE, self.restore),
                                 ("history", tx.HISTORY, self.show_history), ("save_as", tx.SAVE_AS, self.save_as)):
            btn = QPushButton(name)
            btn.setObjectName(f"docTemplates_{action}")
            set_btn_role(btn, "primary" if action == "new" else "outline")
            btn.clicked.connect(lambda _c=False, f=fn: f())
            self._buttons[action] = btn
            keys.addWidget(btn)
        col.addLayout(keys)
        wire_button_cursors(self)
        self._sync_buttons()

    # ------------------------------------------------------------ 小件

    def _say(self, text: str) -> str:
        self.said.emit(text or "")
        return text or ""

    def _may_exec(self) -> bool:
        return bool(getattr(self._host, "_exec_dialogs", True))

    def _dialog_parent(self):
        parent = getattr(self._host, "dialog_parent", None)
        return parent() if callable(parent) else self

    def _run(self, job, *, label: str, writes: bool, on_done, quiet: bool = False) -> bool:
        runner = getattr(self._host, "_run_job", None)
        if self._busy or not callable(runner):
            if not quiet:
                self._say(tx.BUSY)
            return False
        self._busy = True

        def done(result, failed: bool) -> None:
            self._busy = False
            on_done(result, failed)

        started = bool(runner(JOB_KEY, job, label=label, writes=writes, on_done=done))
        if not started:
            self._busy = False
        return started

    def _row_dict(self, i: int):
        rows = self._state.rows if self._state is not None else []
        if not 0 <= i < len(rows):
            return None
        return dict(zip(tx.LIST_HEADERS, tx.row_cells(rows[i])), key=rows[i].key)

    def _menu_extra(self, menu, _rows) -> None:
        row = self._row()
        allowed = ct.row_actions(row) if row is not None else set()
        menu.addSeparator()
        for action, btn in self._buttons.items():
            if action == "new" or action in allowed:
                menu.addAction(btn.text(), btn.click)

    def _row(self):
        r = self._table.currentRow()
        rows = self._state.rows if self._state is not None else []
        return rows[r] if 0 <= r < len(rows) else None

    def select_key(self, key: str) -> None:
        rows = self._state.rows if self._state is not None else []
        for i, row in enumerate(rows):
            if row.key == key:
                self._table.selectRow(i)
                return

    # ------------------------------------------------------------ 读现状

    def refresh(self) -> None:
        self._check_company()
        self._run(_read_state, label="读取出单格式", writes=False, on_done=self._on_state, quiet=True)

    def on_identity_changed(self) -> None:
        if self._check_company() and self.isVisible():
            self.refresh()

    def _check_company(self) -> bool:
        from bll.store.db_identity import db_key

        key = db_key()
        if not self._db_key:
            self._db_key = key
            return False
        if key == self._db_key:
            return False
        self._db_key = key
        self._state = None
        self._fill()
        return True

    def _on_state(self, state, failed: bool) -> None:
        if failed or state is None:
            self._say(tx.READ_FAILED)
            return
        self._adopt(state)
        if state.trouble:
            self._say(tx.READ_TROUBLE.format(why=state.trouble))

    def _adopt(self, state) -> None:
        keep = self._row().key if self._row() is not None else ""
        self._state = state
        self._fill()
        if keep:
            self.select_key(keep)

    def _fill(self) -> None:
        rows = self._state.rows if self._state is not None else []
        self._table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, text in enumerate(tx.row_cells(row)):
                item = QTableWidgetItem(text)
                if len(text) > 16:
                    item_data_tip(item, text)
                self._table.setItem(r, c, item)
        self._table.resizeColumnsToContents()
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        row = self._row()
        allowed = ct.row_actions(row) if row is not None else set()
        for action, btn in self._buttons.items():
            btn.setEnabled(action == "new" or action in allowed)

    # ------------------------------------------------------------ 换、新建、改标记

    def _pick_original(self) -> str:
        if not self._may_exec():
            return ""
        path, _f = QFileDialog.getOpenFileName(self._dialog_parent(), tx.PICK_FILE, "", tx.FILE_FILTER)
        return path or ""

    def replace_file(self, path: str = "") -> str:
        """「换成本厂的文件」：挑一份空白单据 → 标记窗 → 交一版（原有格式那一行）。"""
        row = self._row()
        if row is None or "replace" not in ct.row_actions(row):
            return self._say(tx.NO_SELECTION)
        path = path or self._pick_original()
        if not path:
            return ""
        rec = row.record
        name = rec.name if rec is not None else ""
        return self.mark_original(path, key=row.key, name=name, base=ct.BUILTIN[row.key], builtin=True)

    def new_format(self, path: str = "") -> str:
        """「新建格式」：挑一份空白单据 → 标记窗（名字缺省取文件名、照合同填）→ 交一版。"""
        path = path or self._pick_original()
        if not path:
            return ""
        return self.mark_original(path, key=ct.new_key(), name=Path(path).stem[:ct.NAME_MAX], base="contract",
                                  builtin=False)

    def mark_original(self, path, *, key: str, name: str, base: str, builtin: bool) -> str:
        """一份空白原件 → 程序认一遍 → 标记窗 → 点了保存就交一版（整理页「其他」存成本厂格式也走这里）。"""
        from bll.formats import template_mark as tm

        try:
            op = tm.open_original(path)
        except ValueError as exc:
            return self._say(tx.OPEN_FAILED.format(name=Path(path).name, why=errtext.said(exc)))
        mp = tm.propose(op.workbook, warnings=op.warnings)
        return self._mark(op.workbook, mp, key=key, name=name, base=base, builtin=builtin, warnings=op.warnings,
                          original=op.original, original_name=op.name, note=f"标记窗：{op.name}")

    def edit_marks(self) -> str:
        """「改标记」：把现有那一份模板取回来（后台），在标记窗里打开再改。"""
        row = self._row()
        if row is None or "edit" not in ct.row_actions(row):
            return self._say(tx.NO_SELECTION)
        template, original = ct.file_of(row), ct.original_of(row)
        params = row.pending or row.live or {}

        def done(result, failed: bool) -> None:
            if failed or result is None:
                self._say(tx.READ_FAILED)
                return
            path, orig_bytes, orig_name, why = result
            if path is None:
                self._say(tx.OPEN_FAILED.format(name=row.title, why=why))
                return
            from openpyxl import load_workbook

            from bll.formats import template_mark as tm

            try:
                wb = load_workbook(str(path))
            except Exception as exc:  # noqa: BLE001
                self._say(tx.OPEN_FAILED.format(name=row.title, why=errtext.said(exc)))
                return
            mp = tm.read_marked(wb)
            self._mark(wb, mp, key=row.key, name=str(params.get("name") or ""),
                       base=ct.BUILTIN.get(row.key, str(params.get("base") or "")), builtin=row.builtin,
                       warnings=(), original=orig_bytes, original_name=orig_name, note=tx.EDIT)

        self._run(lambda: _fetch_job(template, original), label="取回出单格式", writes=False, on_done=done)
        return ""

    def _mark(self, wb, mp, *, key, name, base, builtin, warnings, original, original_name, note) -> str:
        from ui.widgets.template_mark_dialog import TemplateMarkDialog

        dlg = TemplateMarkDialog(wb, mp, key=key, name=name, base=base, builtin=builtin, warnings=warnings,
                                 parent=self._dialog_parent())
        self._last_dialog = dlg
        if not self._may_exec():
            return ""
        accepted = int(dlg.exec()) == 1
        self._last_dialog = None
        if not accepted:
            dlg.deleteLater()
            return ""
        marked, chosen_name, chosen_base = dlg.marked_bytes(), dlg.name(), dlg.base()
        dlg.deleteLater()
        return self.submit(key=key, name=chosen_name, base=chosen_base, marked=marked, original=original,
                           original_name=original_name, note=note)

    def submit(self, *, key, name, base, marked: bytes, original: bytes = b"", original_name: str = "",
               note: str = "") -> str:
        """交一版（后台：留底、传文件桶、写规则中心）。"""
        def job():
            return _write_job(lambda conn: ct.submit(conn, key=key, name=name, base=base, marked=marked,
                                                     original=original, original_name=original_name, note=note))

        self._run(job, label="保存出单格式", writes=True, on_done=lambda r, f: self._on_written(r, f, key))
        return ""

    def _on_written(self, result, failed: bool, key: str = "") -> None:
        if failed or result is None:
            self._say(tx.SAVE_FAILED)
            return
        _ok, said, state = result
        if state is not None:
            self._adopt(state)
            if key:
                self.select_key(key)
        self._say(said)

    # ------------------------------------------------------------ 停用、启用、还原

    def disable(self) -> str:
        return self._set_hidden(True)

    def enable(self) -> str:
        return self._set_hidden(False)

    def _set_hidden(self, hidden: bool) -> str:
        row = self._row()
        if row is None or ("disable" if hidden else "enable") not in ct.row_actions(row):
            return self._say(tx.NO_SELECTION)
        key, current = row.key, dict(row.live) if row.live and not row.closed else None
        self._run(lambda: _write_job(lambda conn: ct.set_hidden(conn, key, hidden, current=current)),
                  label="停用出单格式" if hidden else "启用出单格式", writes=True,
                  on_done=lambda r, f: self._on_written(r, f, key))
        return ""

    def restore(self) -> str:
        row = self._row()
        if row is None or "restore" not in ct.row_actions(row):
            return self._say(tx.NO_SELECTION)
        if self._may_exec():
            from ui.widgets.confirm_dialog import ask

            if not ask(self._dialog_parent(), tx.SECTION, tx.ASK_RESTORE.format(name=ct.builtin_title(row.key)),
                       confirm_text=tx.RESTORE):
                return ""
        key = row.key
        self._run(lambda: _write_job(lambda conn: ct.restore_said(conn, key)), label="还原出单格式", writes=True,
                  on_done=lambda r, f: self._on_written(r, f, key))
        return ""

    # ------------------------------------------------------------ 历史、另存为

    def show_history(self) -> str:
        row = self._row()
        if row is None or "history" not in ct.row_actions(row):
            return self._say(tx.NO_SELECTION)
        key = row.key

        def done(result, failed: bool) -> None:
            if failed or result is None:
                self._say(tx.READ_FAILED)
                return
            versions, live_id, why = result
            if why:
                self._say(tx.READ_TROUBLE.format(why=why))
                return
            from activity.drawing_standard_panel import StandardHistoryDialog
            from bll.auth import caps
            from bll.dwg.draw import standard_form as form

            rows = form.history_rows(versions, live_id, review=caps.has(caps.KB_REVIEW))
            if not rows:
                self._say(tx.NO_HISTORY)
                return
            dlg = StandardHistoryDialog(rows, self._dialog_parent())
            dlg.setObjectName("docTemplatesHistory")
            dlg.setWindowTitle(tx.HISTORY_TITLE)
            self._last_dialog = dlg
            if not self._may_exec():
                return
            accepted = int(dlg.exec()) == 1
            self._last_dialog = None
            picked = dlg.chosen() if accepted else None
            dlg.deleteLater()
            if picked is not None:
                self.rollback_to(key, picked)

        self._run(lambda: _history_job(key), label="读取出单格式的历史", writes=False, on_done=done)
        return ""

    def rollback_to(self, key: str, version_id: int) -> str:
        self._run(lambda: _write_job(lambda conn: ct.rollback(conn, key, int(version_id))), label="回滚出单格式",
                  writes=True, on_done=lambda r, f: self._on_written(r, f, key))
        return ""

    def save_as(self, folder: str = "") -> str:
        """「另存为」：把眼前那一份模板（和原件）存到一个文件夹里。"""
        row = self._row()
        if row is None or "save_as" not in ct.row_actions(row):
            return self._say(tx.NO_SELECTION)
        if not folder and self._may_exec():
            folder = QFileDialog.getExistingDirectory(self._dialog_parent(), tx.PICK_FOLDER, "") or ""
        if not folder:
            return ""
        template, original, title = ct.file_of(row), ct.original_of(row), row.title

        def done(result, failed: bool) -> None:
            if failed or result is None:
                self._say(tx.READ_FAILED)
                return
            path, orig_bytes, orig_name, why = result
            if path is None:
                self._say(tx.OPEN_FAILED.format(name=title, why=why))
                return
            from bll.exports import fresh_path

            try:
                out = fresh_path(Path(folder) / f"{title}.xlsx")
                out.write_bytes(Path(path).read_bytes())
                if orig_bytes:
                    ext = Path(orig_name).suffix or ".xlsx"
                    fresh_path(Path(folder) / f"{title}（原件）{ext}").write_bytes(orig_bytes)
            except OSError as exc:
                self._say(errtext.said(exc))
                return
            self._say(tx.SAVED_TO.format(where=folder))

        self._run(lambda: _fetch_job(template, original), label="取回出单格式", writes=False, on_done=done)
        return ""
