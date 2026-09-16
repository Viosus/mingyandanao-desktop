"""表格行的右键菜单（用户反馈第 7 条）。

原话：「需要在每一个功能界面做到右键某信息可以有选项打开其所属的文件，
右键还需要包括从列表中删除、全选、移动、问 ai 选项」。

九张表各写一遍菜单是不可维护的，所以集中在这里：页面只提供**数据与回调**，
菜单的组织、置灰、文案由本模块统一负责。

几条口径：

1. **查不到文件就置灰并说清原因，不静默**（铁律 3）。归一词典、话术库这类条目
   本来就不属于任何文件，菜单里明说「记录库条目是你自己写的，不属于某一份文件」，
   而不是给一个点了没反应的菜单项。文件找不着、只剩归档副本，也都如实写进提示。
2. **删除必须确认**，文案写清删的是什么、几条、可不可恢复。
3. **「移动」= 把选中的单据归到某个订单**。这不是随口加的功能：实测 380 张任务单
   来自 77 个不同客户而库里只有 1 个订单，自动回填只认得出 15 张，
   **剩下 365 张只能人工归属**——这就是用户为什么把「全选」和「移动」放在一起说，
   它们是一套批量操作。
4. **「问 AI」只填输入框不发送**（人在环，与阶段底栏的「问 AI」同一口径）。
5. 菜单项一律纯中文、无图形记号（铁律 5，有测试扫）。
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QMenu, QMessageBox, QTableWidget

from ui.styles.loader import apply_message_box_style


#: 没有「所属文件」概念的表：不加「打开所属文件 / 打开所在订单文件夹」两项
_NO_FILE_KINDS = ("order", "change_log")


class RowMenu(QObject):
    """挂在一张表上的右键菜单。用 `install_row_menu()` 建，别直接 new。"""

    #: 请求把一句话填进对话输入框
    ask_ai = Signal(str)

    def __init__(self, table: QTableWidget, *, kind: str,
                 row_getter: Callable[[int], dict | None],
                 label: str = "记录",
                 on_delete: Callable[[list[dict]], str] | None = None,
                 on_move: Callable[[list[dict]], str] | None = None,
                 on_ask: Callable[[list[dict]], str] | None = None,
                 on_result: Callable[[str], None] | None = None,
                 extra: Callable[[QMenu, list[dict]], None] | None = None) -> None:
        super().__init__(table)
        self._table = table
        self._kind = kind
        self._row_getter = row_getter
        self._label = label
        self._on_delete = on_delete
        self._on_move = on_move
        self._on_ask = on_ask
        self._on_result = on_result
        self._extra = extra

        table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        table.customContextMenuRequested.connect(self._show)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        # 复制（2026-09-08 用户：「单号要能复制……所有订单里的信息，除了几个数字外都要能复制，
        # 包括日期」）：表格默认 Ctrl+C 什么都不做，这里接管——一行选中时复制点中的那一格，
        # 多行选中时整行按制表符拼接；右键菜单也有「复制这一格 / 复制整行」。
        table.installEventFilter(self)

    # ---------------------------------------------------------------- 复制

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QKeySequence

        if obj is self._table and event.type() == QEvent.Type.KeyPress \
                and event.matches(QKeySequence.StandardKey.Copy):
            self.copy_selection()
            return True
        return super().eventFilter(obj, event)

    def cell_text(self, row: int, col: int) -> str:
        item = self._table.item(row, col)
        return (item.text() if item is not None else "").strip()

    def row_text(self, row: int) -> str:
        return "\t".join(self.cell_text(row, c) for c in range(self._table.columnCount())
                         if not self._table.isColumnHidden(c))

    def copy_text(self, text: str, what: str = "") -> None:
        from PySide6.QtWidgets import QApplication

        if not text:
            self._say("这一格是空的，没有可复制的内容。")
            return
        QApplication.clipboard().setText(text)
        shown = text if len(text) <= 40 else text[:40] + "…"
        self._say(f"已复制{what}：{shown}")

    def copy_selection(self) -> None:
        """Ctrl+C：一行选中时复制当前格；多行选中时复制整行（每行一行、格间制表符）。"""
        rows = sorted({i.row() for i in self._table.selectedIndexes()})
        if not rows:
            return
        if len(rows) == 1:
            cur = self._table.currentIndex()
            col = cur.column() if cur.isValid() and cur.row() == rows[0] else 0
            self.copy_text(self.cell_text(rows[0], col))
            return
        self.copy_text("\n".join(self.row_text(r) for r in rows), f"{len(rows)} 行")

    # ---------------------------------------------------------------- 选中行

    def selected_rows(self) -> list[dict]:
        """选中的那些行（按表里的顺序）。取不到行缓存的行跳过。"""
        out = []
        for index in sorted({i.row() for i in self._table.selectedIndexes()}):
            row = self._row_getter(index)
            if row:
                out.append(row)
        return out

    # ---------------------------------------------------------------- 菜单

    def _show(self, pos) -> None:
        index = self._table.indexAt(pos)
        if index.isValid() and not self._table.selectionModel().isSelected(index):
            self._table.selectRow(index.row())      # 右键未选中的行 = 先选它
        rows = self.selected_rows()

        menu = QMenu(self._table)
        # 复制两项放最前：单号 / 单据号 / 客户名 / 日期……随手复制到微信、ERP 里去
        cell = self.cell_text(index.row(), index.column()) if index.isValid() else ""
        shown = cell if len(cell) <= 24 else cell[:24] + "…"
        act_copy = menu.addAction(f"复制「{shown}」" if cell else "复制这一格",
                                  lambda: self.copy_text(cell))
        act_copy.setEnabled(bool(cell))
        sel_rows = sorted({i.row() for i in self._table.selectedIndexes()})
        act_copy_row = menu.addAction(
            f"复制整行（{len(sel_rows)} 行）" if len(sel_rows) > 1 else "复制整行",
            lambda: self.copy_text("\n".join(self.row_text(r) for r in sel_rows),
                                   f"{len(sel_rows)} 行" if len(sel_rows) > 1 else "整行"))
        act_copy_row.setEnabled(bool(sel_rows))
        act_copy_row.setToolTip("按表头顺序、格与格之间用制表符隔开，贴进 Excel 会自动分列")
        menu.addSeparator()
        self._add_file_actions(menu, rows)
        menu.addSeparator()

        act_all = menu.addAction("全选", self._table.selectAll)
        act_all.setEnabled(self._table.rowCount() > 0)

        if self._on_move is not None:
            act = menu.addAction(f"移动这 {len(rows)} 条…" if len(rows) > 1 else "移动…",
                                 lambda: self._run(self._on_move, rows))
            act.setEnabled(bool(rows))
        if self._on_delete is not None:
            act = menu.addAction(
                f"从列表中删除（{len(rows)} 条）" if len(rows) > 1 else "从列表中删除",
                lambda: self._delete(rows))
            act.setEnabled(bool(rows))

        menu.addSeparator()
        act_ask = menu.addAction("问 AI", lambda: self._ask(rows))
        act_ask.setEnabled(bool(rows))
        act_ask.setToolTip("把这几条的信息填进对话输入框，发不发由你决定")

        if self._extra is not None:
            self._extra(menu, rows)

        menu.exec(self._table.viewport().mapToGlobal(pos))

    def _add_file_actions(self, menu: QMenu, rows: list[dict]) -> None:
        """「打开所属文件」三兄弟。查不到就置灰 + tooltip 写原因。

        订单 / 变更日志这类表没有「所属文件」的概念，两项干脆不加（订单行有自己的「打开订单文件夹」），
        免得把内部 kind 键（如 order）拼进置灰理由露给用户（铁律 6，2026-09-07 审计）。"""
        if self._kind in _NO_FILE_KINDS:
            return
        from bll.store import links

        ref = None
        why = ""
        if not rows:
            why = "先选中一行"
        elif len(rows) > 1:
            why = "一次只能打开一份文件，请只选一行"
        else:
            try:
                from bll.store import db

                conn = db.connect()
                try:
                    ref = links.resolve_file(conn, self._kind, rows[0])
                finally:
                    conn.close()
            except OSError as exc:
                why = f"打不开数据库：{exc}"
            except (ValueError, KeyError):
                # 这种表（如变更日志）没有「所属文件」的概念：两项置灰，不报错
                why = "这一条没有对应的文件"
            else:
                why = ref.why_not

        ok = ref is not None and ref.ok
        row0 = rows[0] if rows else {}
        for text, handler in (
            ("打开所属文件", lambda: self._open(ref, "file")),
            # 2026-09-07 用户第 9 条：打开的是**所在订单文件夹**（客户/项目/单号 那一层），
            # 没挂单号才退回文件自己的目录
            ("打开所在订单文件夹", lambda: self._open_order_folder(row0, ref)),
        ):
            act = menu.addAction(text, handler)
            act.setEnabled(ok)
            if not ok:
                act.setToolTip(why or "这一条找不到对应的文件")

        # 图纸才有「用 CAD 打开」（用户反馈第 12 条）
        # **只看记录里那个文件名的后缀，不取件**：菜单是点右键那一刻现搭的，
        # 为了决定要不要摆一个菜单项而去云端下一份文件，人会以为程序卡死了（2026-09-12）。
        if ok and ref is not None:
            from pathlib import Path

            from bll.files_open import CAD_SUFFIXES

            named = str(ref.archive_path or ref.src_path or "")
            if named and Path(named).suffix.lower() in CAD_SUFFIXES:
                menu.addAction("用 CAD 打开", lambda: self._open(ref, "cad"))

    # ---------------------------------------------------------------- 动作

    def _open_order_folder(self, row: dict, ref) -> None:
        from bll.files_open import open_order_folder

        payload = dict(row or {})
        if ref is not None:
            payload.setdefault("src_path", ref.src_path)
            payload.setdefault("archive_path", ref.archive_path)
        _ok, said = open_order_folder(payload)
        self._say(said)

    def _open(self, ref, how: str) -> None:
        from bll.files_open import local_path_for, open_file, open_in_cad, reveal_in_explorer

        if ref is None:
            self._say("这一条没有关联到任何文件。")
            return
        # 按 file_id 取件：拼 src/archive 两列的裸 dict 回不了库，云端那份看不见（2026-09-12）。
        # 没有 file_id 的那种（按框核对的发现不落库）走 ref 里那条实路径——
        # `local_path_for(None)` 查不出东西，别拿它去问库（2026-09-14）。
        if ref.file_id is None:
            path, note = ref.src_path, ""
        else:
            path, note = local_path_for(ref.file_id)
        if not path:
            self._say(note or "文件已经不在了。")
            return
        opener = {"file": open_file, "folder": reveal_in_explorer,
                  "cad": open_in_cad}[how]
        _ok, said = opener(path)
        self._say(f"{note}{said}" if note else said)

    def _delete(self, rows: list[dict]) -> None:
        if not rows or self._on_delete is None:
            return
        box = QMessageBox(self._table)
        box.setWindowTitle("确认删除")
        box.setText(f"从列表中删除选中的 {len(rows)} 条{self._label}？"
                    f"{chr(10)}只删库里的记录，不会动磁盘上的原始文件。"
                    f"{chr(10)}删除后不可恢复。")
        box.setStandardButtons(QMessageBox.StandardButton.Cancel
                               | QMessageBox.StandardButton.Ok)
        box.button(QMessageBox.StandardButton.Ok).setText("删除")
        box.button(QMessageBox.StandardButton.Cancel).setText("取消")
        apply_message_box_style(box)
        if box.exec() != QMessageBox.StandardButton.Ok:
            return
        self._run(self._on_delete, rows)

    def _ask(self, rows: list[dict]) -> None:
        if not rows:
            return
        if self._on_ask is not None:
            text = self._on_ask(rows)
        else:
            text = _default_question(self._label, rows)
        if text:
            self.ask_ai.emit(text)

    def _run(self, handler, rows: list[dict]) -> None:
        try:
            said = handler(rows)
        except OSError as exc:
            # 2026-09-15：公司库要登录才连之后，没登录时 handler 里的 db.connect() 抛
            # DbUnavailable（OSError 子类），原先被下面那句「这个操作没做成，请重试」盖掉
            # ——重试一百次也一样，人不知道是要去登录。原因原样给人（铁律 6）。
            said = f"打不开数据库：{exc}"
        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[table_menu] 动作失败: {exc!r}", file=sys.stderr, flush=True)
            said = "这个操作没做成，请重试；若反复出现请联系管理员。"
        self._say(said)

    def _say(self, said: str) -> None:
        if said and self._on_result is not None:
            self._on_result(said)


def _default_question(label: str, rows: list[dict]) -> str:
    """没给 `on_ask` 时的兜底问句：把能认出的标识列出来，认不出就说几条。

    **不编内容**——只用行里真有的字段，一个字都不猜（铁律 3）。
    """
    keys = ("task_no", "glass_no", "drawing_no", "contract_no", "rule_id",
            "title", "name", "text")
    marks = []
    for row in rows[:5]:
        for key in keys:
            value = str(row.get(key) or "").strip()
            if value:
                marks.append(value)
                break
    if not marks:
        return f"选中的这 {len(rows)} 条{label}，帮我看看有没有问题？"
    tail = "、".join(marks) + ("等" if len(rows) > len(marks) else "")
    return f"关于{label}{tail}，帮我看看有没有问题？"


def install_row_menu(table: QTableWidget, *, kind: str,
                     row_getter: Callable[[int], dict | None],
                     **kwargs) -> RowMenu:
    """给一张表装上右键菜单。返回菜单对象（接它的 `ask_ai` 信号）。"""
    return RowMenu(table, kind=kind, row_getter=row_getter, **kwargs)
