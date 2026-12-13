# -*- coding: utf-8 -*-
"""知识库「原件」页签（2026-12-11）：像资源管理器一样列知识库的全部原件，多选批量打开 / 另存为 / 补传上云 / 删除。

用户 2026-12-11：「唯一需要的功能是能够批量管理原件，你加一个类似于资源管理器一样的原件管理功能就行」——
录入的文件本体（`files.doc_kind = 'kb_original'`，2026-11-08 起存进 OSS 的 kb 分区）原来只在编辑小窗与右键里露个头，
人找不到、更没法成批收拾。这里把全部原件摆成一张表：

| 名称 | 大小 | 状态 | 登记时间 | 挂在 |
|------|------|------|----------|------|

- 「名称」是登记时的原名；「状态」是「云端 / 还没上云」，悬停是对象键或原因（数据）；「登记时间」按北京时间写
  （同资源页的文件卡片，`card_text.epoch_local`，不跟机器时区走）；「挂在」是引用它的那几页里**他看得见的**
  （公司共享的或他自己的、岗位用得了那一段的，标题全在悬停里；别人的个人页一个字不露）。一页都没挂的 = 孤儿，
  只有有「维护知识库」的人才列得出来；只挂在他看不见的页上的不是孤儿、不列（`originals.managed_rows`，2026-12-12 复核）。
  **孤儿只能删，打不开、另存不了**（2026-12-12 复核：删掉一页个人知识页之后它的原件就成了孤儿，谁传的说不清；原先有
  「维护知识库」的人都打得开、存得下）：「打开」「另存为…」两颗键在选中的全是孤儿时灰着，双击孤儿说一句没有打开，
  右键那一行不带原件编号（「打开所属文件」「另存为…」灰着）；判据 `originals.orphan_open_refusal`；
- 双击 / 回车 = 打开：后台取回（`file_fetch.fetch_then`），PDF 与图片在程序自己的预览窗里看，别的交给系统程序的
  是一份临时只读副本（`originals.open_copy`，同编辑小窗「打开」那条口径）；右键照旧有「打开所属文件」「另存为…」
  「复制」「问 AI」（`table_menu` 的 knowledge_page 那一份）；
- 「另存为…」：一份弹另存为窗、几份选一个文件夹存、原名（`activity/save_as.py`，全仓同一份）；
- 「补传上云」：这台电脑上种子还在、没上云的几份传上去（`originals.upload_missing`，后台、底栏画进度）；一份要传的都没有时
  说「这台电脑上没有要补传的原件。」（`upload_missing` 这时交空串，原先点了一个字都不写）；
- 「删除选中」：先问「删除选中的 N 份原件？」；其中挂着知识页的再问「连着挂着的「标题」…一起删？」——一起删走
  `store.delete_pages`（它自己再过权限闸），只删原件就把那些页的 file_id 置空（「原件」从此是未提供）；连 OSS 对象
  一起删（`originals.delete`，RAM 子账号没给 DeleteObject 会 403，那一份整份不动、点名说原因）。还挂在他看不见的页上的、
  别的行共用对象与种子的那几种，`originals.delete` 自己守着（见它的文件说明）。

判据与写库都在 `bll/knowledge/originals.py`（`managed_rows` / `delete`），这里只摆、只转交（铁律 9）。删除要
「维护知识库」；看不到公司知识库与行业通识两段的人连页签都不摆（dict_activity 的门）。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui.styles.loader import mark_table, set_btn_role
from ui.widgets.min_rows import keep_rows
from ui.widgets.note_line import NoteLine
from ui.widgets.table_menu import install_row_menu
from ui.widgets.tips import item_data_tip

#: 表头（「挂在」= 引用它的那几页知识页）
COLS = ("名称", "大小", "状态", "登记时间", "挂在")
#: 状态那一格的字（数据；悬停是对象键 / 还没上云）
ON_CLOUD = "云端"
NOT_ON_CLOUD = "还没上云"
#: 删除那一趟在底栏进度环旁边写的动词
DELETE_LABEL = "正在删除原件"
#: 补传那一趟的动词
UPLOAD_LABEL = "正在补传原件"
#: 「补传上云」点下去、这台电脑上一份要补传的都没有时那一句（结果；`originals.upload_missing` 这时交空串）
NOTHING_TO_UPLOAD = "这台电脑上没有要补传的原件。"
#: 「挂在」那一格与删除问句里一次最多点几个标题（后面的说「等 N 页」）
_NAMES_CAP = 6


def _when(mtime) -> str:
    """登记时间（数据；库里没有就是空串）。北京时间（2026-09-11「时间一律走北京时间」）：同资源页的文件卡片走
    `card_text.epoch_local`，不跟机器时区走——原先 `time.localtime`，美东那台开发机上一份原件差 12 小时。"""
    from bll.widgets.card_text import epoch_local

    at = epoch_local(mtime)
    return at.strftime("%Y-%m-%d %H:%M") if at is not None else ""


def _titles(pages) -> str:
    """「挂在」那一格：几页标题用顿号接；悬停（item_data_tip）是全文，别处取全文用 `_titles_text`。"""
    return "、".join(str(getattr(p, "title", "") or "") for p in pages or ())


def _titles_text(pages, cap: int = _NAMES_CAP) -> str:
    """问句 / 悬停里点标题的那一句：一次最多点几个，后面的说「等 N 页」。"""
    pages = list(pages or ())
    names = "、".join(f"「{getattr(p, 'title', '') or '未提供'}」" for p in pages[:cap])
    return names + (f"等 {len(pages)} 页" if len(pages) > cap else "")


class OriginalsPanel(QWidget):
    """知识库「原件」那一栏。`host` 是 `DictActivity`（借它的 `_open_db` / `_confirm_delete` / `ask_ai`）。"""

    def __init__(self, host) -> None:
        super().__init__(host)
        self.host = host
        self.rows: list[dict] = []

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)

        bar = QHBoxLayout()
        self.open_btn = QPushButton("打开")
        self.save_btn = QPushButton("另存为…")
        self.upload_btn = QPushButton("补传上云")
        self.delete_btn = QPushButton("删除选中")
        set_btn_role(self.open_btn, "ghost")
        set_btn_role(self.save_btn, "ghost")
        set_btn_role(self.upload_btn, "ghost")
        set_btn_role(self.delete_btn, "fail")
        self.open_btn.clicked.connect(lambda _=False: self.open_selected())
        self.save_btn.clicked.connect(lambda _=False: self.save_selected())
        self.upload_btn.clicked.connect(lambda _=False: self.upload_missing())
        self.delete_btn.clicked.connect(lambda _=False: self.delete_selected())
        for w in (self.open_btn, self.save_btn, self.upload_btn, self.delete_btn):
            bar.addWidget(w)
        bar.addStretch()
        v.addLayout(bar)

        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(list(COLS))
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.activated.connect(lambda _ix: self.open_selected())
        self.table.itemSelectionChanged.connect(self._sync_caps)
        mark_table(self.table)
        keep_rows(self.table)                      # 铁律 13：起码看得见三行
        menu = install_row_menu(
            self.table, kind="knowledge_page", label="原件",
            row_getter=self._row_dict, on_result=lambda t: self.hint.setText(t))
        menu.ask_ai.connect(host.ask_ai)
        v.addWidget(self.table, 1)

        self.hint = NoteLine("")
        self.hint.setObjectName("dictOriginalsNote")
        v.addWidget(self.hint)
        self._sync_caps()

    # ---------------------------------------------------------------- 权限与选中

    def _can_edit(self) -> bool:
        """删原件、列孤儿都要「维护知识库」。判不出当没有。"""
        try:
            from bll.auth import caps

            return bool(caps.has(caps.KB_EDIT))
        except Exception:  # noqa: BLE001
            return False

    def _selected(self) -> list[dict]:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        return [self.rows[r.row()] for r in rows if 0 <= r.row() < len(self.rows)]

    def _sync_caps(self) -> None:
        from bll.knowledge.originals import orphan_open_refusal

        rows = self._selected()
        openable, _orphans = orphan_open_refusal(rows)
        self.open_btn.setEnabled(bool(openable))       # 选中的全是孤儿：打不开、另存不了（灰着不说为什么，铁律 12）
        self.save_btn.setEnabled(bool(openable))
        self.delete_btn.setEnabled(bool(rows) and self._can_edit())

    def _row_dict(self, i: int) -> dict | None:
        """右键菜单那一行（`links.KNOWLEDGE_PAGE`：file_id + 原名，不查库）。孤儿那一行不带原件编号：「打开所属文件」
        「另存为…」灰着（孤儿只能删，见文件头）。"""
        if not (0 <= i < len(self.rows)):
            return None
        row = self.rows[i]
        fid = None if row.get("orphan") else row["id"]
        return {"id": row["id"], "title": row["name"], "file_id": fid, "file_name": row["name"]}

    # ---------------------------------------------------------------- 列表

    def refresh(self) -> str:
        """读一遍原件（进门、切到这一页签、删完 / 补传完都走这里）。开库没成、读不出，原因写在结果那一行，表照旧摆上一回的。
        返回读不出时那一句（读成了、开库没成回空串——开库没成的原因在 `host._db_why`），`apply_params` 回给明言AI 时照它说，
        不拿上一回的条数说「共 N 份」。"""
        from bll.knowledge import originals
        from bll.store.customer_overview import size_text

        conn = self.host._open_db(self.hint)
        if conn is None:
            return ""
        try:
            rows, why = originals.managed_rows(conn, with_orphans=self._can_edit())
        finally:
            conn.close()
        if why:
            self.hint.setText(why)
            return why
        self.rows = list(rows)
        table = self.table
        table.blockSignals(True)
        try:
            table.clearSelection()
            table.setRowCount(len(rows))
            for i, r in enumerate(rows):
                key = str(r.get("oss_key") or "").strip()
                on_cloud = bool(key)
                values = [r.get("name") or "未命名",
                          size_text(r.get("size_bytes")),
                          ON_CLOUD if on_cloud else NOT_ON_CLOUD,
                          _when(r.get("mtime")),
                          _titles(r.get("pages"))]
                for c, value in enumerate(values):
                    table.setItem(i, c, QTableWidgetItem(str(value)))
                item_data_tip(table.item(i, 2), f"云端：{key}" if on_cloud else NOT_ON_CLOUD, 2)
                if r.get("pages"):
                    item_data_tip(table.item(i, 4), _titles_text(r["pages"]), 4)
        finally:
            table.blockSignals(False)
        table.resizeColumnsToContents()
        self._sync_caps()
        return ""

    # ---------------------------------------------------------------- 打开 / 另存为

    def open_selected(self) -> str:
        """双击 / 回车 /「打开」：后台取回第一份选中的，PDF 与图片在程序预览窗里看，别的交系统程序一份只读副本。
        孤儿打不开（见文件头）：选中的全是孤儿时说一句没有打开。"""
        from bll.knowledge import originals

        selected = self._selected()
        if not selected:
            return ""
        rows, _orphans = originals.orphan_open_refusal(selected)
        if not rows:
            said = originals.ORPHAN_NOT_OPENED.format(name=str(selected[0].get("name") or "未命名"))
            self.hint.setText(said)
            return said
        from activity.file_fetch import fetch_then, page_of
        from bll.store.customer_overview import preview_kind, preview_table

        row = rows[0]
        name = str(row.get("name") or "")
        kind = preview_kind(name, preview_table())
        sha = str(row.get("sha256") or "")

        def ready(path: str, note: str, extra) -> str:
            said = self._show_fetched(path, name, kind, sha, prepared=extra)
            return f"{note} {said}".strip() if note else said

        return fetch_then(page_of(self), int(row["id"]), ready, say=self.hint.setText, name=name,
                          prepare=None if self._previewed_here(kind) else self._copy_for(name, sha))

    @staticmethod
    def _previewed_here(kind: str) -> bool:
        """这一种在程序自己的预览窗里看，不用拷临时副本。"""
        if kind == "image":
            return True
        if kind == "pdf":
            from ui.widgets.pdf_viewer import available

            return bool(available()[0])
        return False

    @staticmethod
    def _copy_for(name: str, sha: str):
        """在取件那条后台线程里把临时只读副本拷好（原件可到 100 MB，别放在界面线程上）。"""

        def prepare(path: str) -> tuple:
            from bll.knowledge import originals

            return originals.open_copy(path, name, sha=sha)

        return prepare

    def _show_fetched(self, path: str, name: str, kind: str, sha: str, *, prepared=None) -> str:
        """取回来之后打开（同编辑小窗「打开」那一条：PDF 预览窗、图片查看器、别的系统程序）。"""
        from bll import files_open
        from bll.knowledge import originals

        parent = self.window()
        if kind == "pdf":
            from ui.widgets.pdf_viewer import PdfPreviewDialog, available

            ok, _why = available()
            if ok:
                dlg = PdfPreviewDialog(path, parent)
                dlg.setWindowTitle(f"预览：{name}")
                said = f"已预览 {name}" if dlg.ok else dlg.why_not
                try:
                    if getattr(self.host, "_exec_dialogs", True):
                        dlg.exec()
                finally:
                    dlg.shutdown()
                    from activity.file_fetch import dispose

                    dispose(dlg)
                return said
        elif kind == "image":
            from ui.widgets.image_viewer import show_image_dialog

            _ok, said = show_image_dialog(parent, path, title=f"预览：{name}",
                                          exec_=bool(getattr(self.host, "_exec_dialogs", True)))
            return said
        copy, why = (prepared if isinstance(prepared, tuple) and len(prepared) == 2
                     else originals.open_copy(path, name, sha=sha))
        if not copy:
            return why
        _ok, said = files_open.open_file(copy)
        return said

    def save_selected(self) -> str:
        """「另存为…」：一份弹另存为窗，几份选一个文件夹，原名（`activity/save_as.py` 全仓同一份）。
        孤儿另存不了（见文件头）：跳过，结果那一句后面说挡下了几份；全是孤儿时只说那一句。"""
        from bll.knowledge import originals

        selected = self._selected()
        if not selected:
            return ""
        rows, orphans = originals.orphan_open_refusal(selected)
        tail = originals.ORPHAN_NOT_SAVED.format(n=orphans) if orphans else ""
        if not rows:
            self.hint.setText(tail)
            return tail
        from activity.save_as import SaveItem, save_as

        def say(text: str) -> None:
            self.hint.setText(f"{text} {tail}".strip() if tail else text)

        items = [SaveItem(name=str(r.get("name") or ""), file_id=int(r["id"])) for r in rows]
        said = save_as(self, items, say=say)
        return f"{said} {tail}".strip() if (said and tail) else said

    # ---------------------------------------------------------------- 补传 / 删除

    def upload_missing(self) -> str:
        """「补传上云」：这台电脑上种子还在、还没上云的几份传上去（后台，底栏画进度）。"""
        from activity import upload_tasks
        from bll.knowledge import originals

        outcome: list = []

        def job(conn, report):
            ok, bad, said = originals.upload_missing(conn, should_stop=None)
            if not said and not (ok or bad):
                said = NOTHING_TO_UPLOAD            # 一份要传的都没有：点了也要有一句结果（2026-11-26 点了没反应那一族）
            return (ok, bad), said, ok > 0

        def on_done(_payload, said, _ok):
            self.hint.setText(str(said or ""))
            outcome.append(str(said or ""))
            self.refresh()

        upload_tasks.run_task(self, job, label=UPLOAD_LABEL, on_done=on_done)
        if outcome:                             # 当场跑完了（SYNC）
            return outcome[0]
        self.hint.setText(UPLOAD_LABEL + "……")
        return UPLOAD_LABEL + "……"

    def delete_selected(self) -> str:
        """「删除选中」：问一句删原件；挂着的再问连着那几页一起删不——一起删走 `store.delete_pages`，
        只删原件就把那些页的 file_id 置空。连 OSS 对象一起删（`originals.delete`，后台）。"""
        rows = self._selected()
        if not rows:
            return ""
        if not self._can_edit():
            return ""
        if not self.host._confirm_delete(f"删除选中的 {len(rows)} 份原件？"):        # noqa: SLF001
            return ""
        pages = [p for r in rows for p in (r.get("pages") or ())]
        with_pages = False
        if pages:
            with_pages = self.host._confirm_delete(                              # noqa: SLF001
                f"连着挂着的{_titles_text(pages)}一起删？", title="确认删除",
                confirm_text="一起删", cancel_text="只删原件")
        ids = [int(r["id"]) for r in rows]
        from activity import upload_tasks
        from bll.knowledge import maintain, originals

        who = maintain.who_label()
        outcome: list = []

        def job(conn, report):
            n, said = originals.delete(conn, ids, with_pages=with_pages, updated_by=who)
            return n, said, n > 0

        def on_done(_payload, said, _ok):
            self.hint.setText(str(said or ""))
            outcome.append(str(said or ""))
            self.refresh()

        upload_tasks.run_task(self, job, label=DELETE_LABEL, transfer=False, on_done=on_done)
        if outcome:                             # 当场跑完了（SYNC）
            return outcome[0]
        self.hint.setText(DELETE_LABEL + "……")
        return DELETE_LABEL + "……"
