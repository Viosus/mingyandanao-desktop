"""表格行的右键菜单（用户反馈第 7 条）。

原话：「需要在每一个功能界面做到右键某信息可以有选项打开其所属的文件，
右键还需要包括从列表中删除、全选、移动、问 ai 选项」。

九张表各写一遍菜单是不可维护的，所以集中在这里：页面只提供**数据与回调**，
菜单的组织、置灰、文案由本模块统一负责。

几条口径：

1. **查不到文件就置灰**（2026-09-28 铁律 12：灰着的菜单项不说为什么，原先挂在悬停里的原因
   一并删掉）。订单 / 变更日志这类本来就没有「所属文件」的表，那两项干脆不加。
2. **删除必须确认**，确认框只写删的是几条什么、删了收不回来。
3. **「移动」= 把选中的单据归到某个订单**。这不是随口加的功能：实测 380 张任务单
   来自 77 个不同客户而库里只有 1 个订单，自动回填只认得出 15 张，
   **剩下 365 张只能人工归属**——这就是用户为什么把「全选」和「移动」放在一起说，
   它们是一套批量操作。
4. **「问 AI」只填输入框不发送**（人在环，与阶段底栏的「问 AI」同一口径）。
5. 菜单项一律纯中文、无图形记号（铁律 5，有测试扫）。
6. **文件列表复制的是文件（2026-10-13）**：给了 `copy_mime`（资源页文件卡片与「详细信息」）时多一项
   「复制文件」，Ctrl+C 也连文件一起复制——剪贴板里是「库里的文件」格式 + 原来那段文字，粘进整理 / 核对 /
   明言AI 是那几份文件、粘进输入框还是那段字（收的一边见 `ui/widgets/paste_files`）。
7. **「另存为…」（2026-10-26 用户「右键任何文件都可以跳出另存为功能」）**：「打开所属文件」下面一项，
   亮不亮跟它同一个判据（有所属文件才亮）；文件列表多选了几份时是「另存为…（N 份）」、存进一个文件夹。
   问存到哪儿、取件、拷贝、说结果全在 `activity/save_as.py`（这里只交「哪几份」）；点下去之前一句库都不查，
   右键那几种表（任务单、核对发现……）照 `_open` 的办法在后台先查它属于哪份文件。

**卡片也用这一份菜单（2026-09-24 明言大脑电脑版改版）**：资源页与首页的文件夹、文件改成
得到那样的卡片（`ui/widgets/card_grid.py`），「详细信息」那张表照旧在。卡片的右键、卡片上的「···」、
表格的右键**必须是同一份菜单**——各写一份，迟早一边多一项、一边少一项，人换个视图就找不到那个功能了。
所以菜单只跟一层「视图适配」打交道：
- `_TableAdapter`：表格（今天的写法原样搬进来，一个字的行为都没改）；
- `_CardAdapter`：卡片网格。差别只有两处叫法：「复制整行」在卡片上叫「复制全部信息」
  （卡片不是一行），「复制这一格」复制的是指针下面那一项（项目名 / 客户 / 合同号……）。
另外多了一个可选的第一项 `on_open`（订单叫「打开」、文件叫「预览」）：卡片没有「双击以外」的
打开入口，键盘用户与只会用右键的人要有一条路。`build_menu(pos)` 与弹出（`_show`）拆开，
测试能不弹窗就比较两种视图的菜单是不是一样。
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QItemSelectionModel, QModelIndex, QObject, Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QMenu, QTableWidget

from bll import errtext
from bll.auth import features
from ui.widgets.card_grid import ROLE_ITEM, CardGridView


#: 没有「所属文件」概念的表：不加「打开所属文件」那一项
_NO_FILE_KINDS = ("order", "change_log", "account",      # account：设置页「维护权限」那张人名单（2026-09-29）
                  "quote_doc",                          # quote_doc：报价页「报价文件」那张表（2026-10-22）
                  "doc_preview",                        # doc_preview：资源页「文件」页签下面那张合同预览（2026-11-04）
                  "shop",                               # shop：车间页的任务单、工序进度、图纸对应三张表（2026-12-02）
                  "rebate",                             # rebate：资源页文件夹「返利明细」那张返利审批表（2026-12-07）
                  "project")                            # project：资源页项目那一层的几张表（2026-12-13）

#: `on_open` 那一项的叫法：订单（文件夹）是「打开」，文件是「预览」
_OPEN_LABELS = {"order": "打开", "file": "预览"}
#: 打开这一行所属的那份文件（核对发现、任务单、料单行……）；文件表那一行本身就是文件时叫「用电脑程序打开」（2026-12-07）
OPEN_OWNER = "打开所属文件"
OPEN_ITSELF = "用电脑程序打开"


class _TableAdapter:
    """菜单眼里的表格：今天的写法原样搬进来（行 = 表格的行，格 = 单元格）。"""

    def __init__(self, table: QTableWidget) -> None:
        self.widget = table

    def install(self) -> None:
        self.widget.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.widget.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)

    def viewport(self):
        return self.widget.viewport()

    def index_at(self, pos):
        return self.widget.indexAt(pos)

    def ensure_selected(self, index) -> None:
        if index.isValid() and not self.widget.selectionModel().isSelected(index):
            self.widget.selectRow(index.row())      # 右键未选中的行 = 先选它

    def selected_numbers(self) -> list:
        return sorted({i.row() for i in self.widget.selectedIndexes()})

    def cell_text(self, row: int, col: int) -> str:
        item = self.widget.item(row, col)
        return (item.text() if item is not None else "").strip()

    def text_at(self, index, pos) -> str:  # noqa: ARG002 - 表格只看是哪一格
        return self.cell_text(index.row(), index.column()) if index.isValid() else ""

    def row_text(self, row: int) -> str:
        return "\t".join(self.cell_text(row, c) for c in range(self.widget.columnCount())
                         if not self.widget.isColumnHidden(c))

    def joined(self, rows: list) -> str:
        """「复制整行」复制的那一段：每行一行。"""
        return "\n".join(self.row_text(r) for r in rows)

    def select_all(self) -> None:
        self.widget.selectAll()

    def count(self) -> int:
        return self.widget.rowCount()

    def current_number(self) -> int:
        """当前行（键盘停在的那一行）；没有返回 -1。"""
        return self.widget.currentRow()

    def copy_current(self):
        """Ctrl+C 复制什么：一行选中时是当前格，多行选中时是整行。返回 (文字, 说法) 或 None。"""
        rows = self.selected_numbers()
        if not rows:
            return None
        if len(rows) == 1:
            cur = self.widget.currentIndex()
            col = cur.column() if cur.isValid() and cur.row() == rows[0] else 0
            return self.cell_text(rows[0], col), ""
        return "\n".join(self.row_text(r) for r in rows), f"{len(rows)} 行"

    @staticmethod
    def copy_all_label(n: int) -> str:
        return f"复制整行（{n} 行）" if n > 1 else "复制整行"

    @staticmethod
    def copy_all_what(n: int) -> str:
        return f"{n} 行" if n > 1 else "整行"

    def target_of(self, row: int, row_getter):
        """「打开 / 预览」交给回调的东西：表格那一行的行缓存。"""
        return row_getter(row)


class _CardAdapter:
    """菜单眼里的卡片网格：行 = 一张卡片（组头不算），「这一格」= 指针下面那一项。"""

    def __init__(self, view: CardGridView) -> None:
        self.widget = view

    def install(self) -> None:
        self.widget.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)

    def _item(self, n: int):
        model = self.widget.card_model()
        return model.item(n) if model is not None else None

    def viewport(self):
        return self.widget.viewport()

    def index_at(self, pos):
        index = self.widget.indexAt(pos)
        item = index.data(ROLE_ITEM) if index.isValid() else None
        if item is None or not item.is_card:
            return QModelIndex()                     # 组头与空白处都不算点在某张卡片上
        return index

    def ensure_selected(self, index) -> None:
        sm = self.widget.selectionModel()
        if index.isValid() and sm is not None and not sm.isSelected(index):
            sm.setCurrentIndex(index, QItemSelectionModel.SelectionFlag.ClearAndSelect)

    def selected_numbers(self) -> list:
        return self.widget.selected_rows()

    def text_at(self, index, pos) -> str:
        if not index.isValid():
            return ""
        item = self._item(index.row())
        return self.widget.itemDelegate().field_at(item, self.widget.visualRect(index), pos)

    def row_text(self, row: int) -> str:
        item = self._item(row)
        if item is None:
            return ""
        return "\t".join(str(v).strip() for v in item.copy_values)

    def joined(self, rows: list) -> str:
        """「复制全部信息」复制的那一段：每张一行（组头选不中，不会在里面）。"""
        return "\n".join(self.row_text(r) for r in rows)

    def select_all(self) -> None:
        self.widget.selectAll()

    def count(self) -> int:
        model = self.widget.card_model()
        return len(model.card_rows()) if model is not None else 0

    def current_number(self) -> int:
        """当前那张卡片（键盘停在的那一张，组头不算）的行号；没有返回 -1。"""
        index = self.widget.currentIndex()
        item = index.data(ROLE_ITEM) if index.isValid() else None
        return index.row() if item is not None and item.is_card else -1

    def copy_current(self):
        """Ctrl+C：卡片没有「当前格」，复制选中那几张的全部信息。"""
        rows = self.selected_numbers()
        if not rows:
            return None
        return self.joined(rows), self.copy_all_what(len(rows))

    @staticmethod
    def copy_all_label(n: int) -> str:
        return f"复制全部信息（{n} 张）" if n > 1 else "复制全部信息"

    @staticmethod
    def copy_all_what(n: int) -> str:
        return f"{n} 张" if n > 1 else "全部信息"

    def target_of(self, row: int, row_getter):  # noqa: ARG002 - 卡片交的是整张卡片
        """「打开 / 预览」交给回调的是整张卡片（`CardItem`）：与网格双击、回车发的
        `open_requested(CardItem)` 是同一样东西，页面一个处理函数接住菜单、双击、回车三处，
        不必各写一份「这张卡片是哪一单 / 哪份文件」的判断。"""
        item = self._item(row)
        return item if item is not None and item.is_card else None

    def default_row(self, row: int):
        """没给 `row_getter` 时：文件夹 / 文件卡片的原始行；组头不带行，给 None。"""
        item = self._item(row)
        return item.row if item is not None and isinstance(item.row, dict) else None


class RowMenu(QObject):
    """挂在一张表（或一张卡片网格）上的右键菜单。用 `install_row_menu()` /
    `install_card_menu()` 建，别直接 new。"""

    #: 请求把一句话填进对话输入框
    ask_ai = Signal(str)

    def __init__(self, table, *, kind: str,
                 row_getter: Callable[[int], dict | None],
                 label: str = "记录",
                 on_delete: Callable[[list[dict]], str] | None = None,
                 on_move: Callable[[list[dict]], str] | None = None,
                 on_ask: Callable[[list[dict]], str] | None = None,
                 on_result: Callable[[str], None] | None = None,
                 extra: Callable[[QMenu, list[dict]], None] | None = None,
                 on_open: Callable[[object], str] | None = None,
                 open_label: str | None = None,
                 copy_mime: Callable[[list[dict]], object] | None = None,
                 delete_feature: str | None = None,
                 copy_items: bool = True) -> None:
        super().__init__(table)
        self._table = table
        self._view = _CardAdapter(table) if isinstance(table, CardGridView) else _TableAdapter(table)
        self._kind = kind
        self._row_getter = row_getter
        self._label = label
        self._on_delete = on_delete
        #: 「从列表中删除」归哪一把岗位钥匙（`bll/auth/features.py` 的键，2026-11-02）：这个岗位用不了就根本不摆那一项，
        #: 硬调到只回那一句。不给 = 不归岗位管（老调用照旧）
        self._delete_feature = delete_feature
        self._on_move = on_move
        self._on_ask = on_ask
        self._on_result = on_result
        self._extra = extra
        self._on_open = on_open
        self._open_label = open_label or _OPEN_LABELS.get(kind, "打开")
        #: 复制时连「库里的文件」一起放进剪贴板（资源页文件列表给，2026-10-13，`ui/widgets/paste_files`）：
        #: `copy_mime(行列表)` 回一份 QMimeData（只带那个格式），这里再把原来那段文字放进去
        self._copy_mime = copy_mime
        #: 右键菜单里摆不摆「复制文件 / 复制这一格 / 复制整行」（2026-12-07 用户第 9 条：「复制功能以及预览不重要，重要的是
        #: 能在应用里来回转、随意存」——资源页文件夹里那几张文件表不摆）。Ctrl+C 照旧能复制，不归这一格管
        self._copy_items = bool(copy_items)

        table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        table.customContextMenuRequested.connect(self._show)
        self._view.install()
        # 复制（2026-09-08 用户：「单号要能复制……所有订单里的信息，除了几个数字外都要能复制，
        # 包括日期」）：表格默认 Ctrl+C 什么都不做，这里接管——一行选中时复制点中的那一格，
        # 多行选中时整行按制表符拼接；右键菜单也有「复制这一格 / 复制整行」。
        # 卡片上 Ctrl+C 复制的是选中那几张的全部信息（卡片没有「当前格」）。
        table.installEventFilter(self)

    # ---------------------------------------------------------------- 复制

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QKeySequence

        # 表格被回收的那一刻（页面没被 Qt 删、留给 Python 的循环回收）包装对象的 __dict__ 可能已经清空，
        # 而表格的隐藏事件还会送到这里——直接读 self._table 就抛 AttributeError（2026-09-28 复核复现）
        if obj is getattr(self, "_table", None) and event.type() == QEvent.Type.KeyPress \
                and event.matches(QKeySequence.StandardKey.Copy):
            self.copy_selection()
            return True
        return super().eventFilter(obj, event)

    def copy_text(self, text: str, what: str = "") -> None:
        from PySide6.QtWidgets import QApplication

        if not text:
            self._say("这一格是空的，没有可复制的内容。")
            return
        QApplication.clipboard().setText(text)
        shown = text if len(text) <= 40 else text[:40] + "…"
        self._say(f"已复制{what}：{shown}")

    def copy_files(self, rows: list[dict], text: str = "") -> bool:
        """把这几份文件放进剪贴板（「库里的文件」格式 + 一段文字），能粘进整理 / 核对 / 明言AI。
        没给 `copy_mime`、或这几行一份带编号的都没有时什么都不做，回 False。"""
        from PySide6.QtWidgets import QApplication

        if self._copy_mime is None or not rows:
            return False
        mime = self._copy_mime(rows)
        if mime is None:
            return False
        from ui.widgets.library_mime import library_rows

        picked = library_rows(mime)
        names = [r["name"] or f"文件 #{r['id']}" for r in picked]
        mime.setText(text or "\n".join(names))
        QApplication.clipboard().setMimeData(mime)
        shown = "、".join(names[:3]) + ("……" if len(names) > 3 else "")
        self._say(f"已复制 {len(names)} 份文件：{shown}" if len(names) > 1 else f"已复制文件：{shown}")
        return True

    def copy_selection(self) -> None:
        """Ctrl+C：表格一行选中时复制当前格、多行选中时复制整行（每行一行、格间制表符）；
        卡片复制选中那几张的全部信息。给了 `copy_mime`（资源页文件列表）时连文件一起复制：
        粘进输入框还是那段文字，粘进整理 / 核对 / 明言AI 是那几份文件。"""
        got = self._view.copy_current()
        if got is None:
            return
        text, what = got
        if text and self.copy_files(self.selected_rows(), text):
            return
        self.copy_text(text, what)

    # ---------------------------------------------------------------- 选中行

    def selected_rows(self) -> list[dict]:
        """选中的那些行（按表里的顺序）。取不到行缓存的行跳过。"""
        return self._rows_of(self._view.selected_numbers())

    def _rows_of(self, numbers) -> list[dict]:
        out = []
        for index in numbers:
            row = self._row_getter(index)
            if row:
                out.append(row)
        return out

    def _anchor_number(self, index, picked: list):
        """「这一单 / 这一份」那几项打在谁身上（2026-09-24 P6 复核）：点在哪一行 / 哪张卡片上（右键、
        「···」都带着位置）就是它；没指着哪一张（菜单键、面包屑上的「···」）就是键盘停着的那一张
        ——它得在选中的里面；都说不清时只有正好选中一张才算，选了好几张就是 None（说不清是哪一张）。

        原先那几项一律拿选中的第一行：多选了 C、B，在 B 上右键，「打开」「复制」打在 B 上，
        「按库里这一单出合同」却出给了 C——同一份菜单里两种「这一单」。"""
        if index.isValid():
            return index.row()
        cur = self._view.current_number()
        if cur >= 0 and cur in picked:
            return cur
        return picked[0] if len(picked) == 1 else None

    # ---------------------------------------------------------------- 菜单

    def build_menu(self, pos, *, only=None) -> QMenu:
        """在视区坐标 `pos` 处要弹的那份菜单（不弹）。右键点在没选中的行 / 卡片上 = 先选它。

        `only`（行号的列表）：这份菜单只讲这几行，**不看、也不动**选中（面包屑上的「···」只讲开着的
        那个文件夹，列表里选着别的几张也不相干，P6 复核）。

        「这一单 / 这一份」打在谁身上交给 `extra` 的方式：菜单对象上的 `anchor_row` 属性
        （那一行的行缓存；说不清是哪一张时是 None），见 `_anchor_number`。`extra` 的签名不变，
        不读它的调用方行为照旧。
        """
        view = self._view
        if only is None:
            index = view.index_at(pos)
            view.ensure_selected(index)
            sel_rows = view.selected_numbers()
            anchor_n = self._anchor_number(index, sel_rows)
        else:
            index = QModelIndex()
            sel_rows = sorted({int(n) for n in only if n is not None and int(n) >= 0})
            anchor_n = sel_rows[0] if len(sel_rows) == 1 else None
        rows = self._rows_of(sel_rows)

        menu = QMenu(self._table)
        menu.anchor_row = self._row_getter(anchor_n) if anchor_n is not None else None
        if self._on_open is not None:
            self._add_open_action(menu, index, sel_rows)
        # 复制两项放最前：订单号 / 客户名 / 日期……随手复制到微信、ERP 里去（`copy_items=False` 的表不摆，Ctrl+C 照旧）
        if self._copy_items:
            if self._copy_mime is not None:
                # 文件列表多一项「复制文件」：粘进整理 / 核对 / 明言AI 的是这几份文件（2026-10-13）
                act_files = menu.addAction(f"复制文件（{len(rows)} 份）" if len(rows) > 1 else "复制文件",
                                           lambda: self.copy_files(rows))
                act_files.setEnabled(bool(rows))
            cell = view.text_at(index, pos) if index.isValid() else ""
            shown = cell if len(cell) <= 24 else cell[:24] + "…"
            act_copy = menu.addAction(f"复制「{shown}」" if cell else "复制这一格",
                                      lambda: self.copy_text(cell))
            act_copy.setEnabled(bool(cell))
            act_copy_row = menu.addAction(
                view.copy_all_label(len(sel_rows)),
                lambda: self.copy_text(view.joined(sel_rows), view.copy_all_what(len(sel_rows))))
            act_copy_row.setEnabled(bool(sel_rows))
            menu.addSeparator()
        self._add_file_actions(menu, rows)
        menu.addSeparator()

        act_all = menu.addAction("全选", view.select_all)
        act_all.setEnabled(view.count() > 0)

        if self._on_move is not None:
            act = menu.addAction(f"移动这 {len(rows)} 条…" if len(rows) > 1 else "移动…",
                                 lambda: self._run(self._on_move, rows))
            act.setEnabled(bool(rows))
        if self._on_delete is not None and self._delete_allowed():
            act = menu.addAction(
                f"从列表中删除（{len(rows)} 条）" if len(rows) > 1 else "从列表中删除",
                lambda: self._delete(rows))
            act.setEnabled(bool(rows))

        # 「问 AI」：这个岗位用不了明言AI 就根本不摆（`bll/auth/features.py`，2026-11-02）
        if features.allowed("chat"):
            menu.addSeparator()
            act_ask = menu.addAction("问 AI", lambda: self._ask(rows))
            act_ask.setEnabled(bool(rows))

        if self._extra is not None:
            self._extra(menu, rows)
        return menu

    def _show(self, pos) -> None:
        menu = self.build_menu(pos)
        try:
            menu.exec(self._view.viewport().mapToGlobal(pos))
        finally:
            # 菜单挂在表上，不收就每右键一次多一个（卡片网格右键、「···」都走这里，次数更多）
            try:
                menu.deleteLater()
            except RuntimeError:
                # exec 期间菜单已经被 Qt 收掉了（PySide2 上 Win7 点击关实见：关弹出层那一下连对象一起删了）；
                # 槽里抛出去就是「点了没反应」，这里本来就只是收尾，收不了就算了
                pass

    def _add_open_action(self, menu: QMenu, index, picked: list) -> None:
        """第一项「打开 / 预览」：点在哪张就开哪张；键盘弹出（没有指着的那张）时看是不是正好选中一张。
        开不了就灰着，不说为什么（铁律 12）。"""
        view = self._view
        target = None
        if index.isValid():
            target = view.target_of(index.row(), self._row_getter)
        elif len(picked) == 1:
            target = view.target_of(picked[0], self._row_getter)
        act = menu.addAction(self._open_label, lambda: self._run(self._on_open, target))
        act.setEnabled(target is not None)
        menu.addSeparator()

    def _add_file_actions(self, menu: QMenu, rows: list[dict]) -> None:
        """「打开所属文件」三兄弟。查不到就置灰（不说为什么，铁律 12）。

        订单 / 变更日志这类表没有「所属文件」的概念，两项干脆不加（订单行有自己的「打开订单文件夹」）。"""
        if self._kind in _NO_FILE_KINDS:
            return
        from bll.store import links

        # **弹菜单之前一句库都不查**（2026-10-04 卡顿与瘦身 W05）。原先每一次右键都先 `db.connect()`
        # 再问 `resolve_file`，只为决定这一项亮不亮：实测 0.40～0.49 秒，库连不上就是 8 秒，
        # 连记录库、词典这种根本没有所属文件的表也照连。现在分三种：
        # - 本来就没有所属文件 / 还不支持 / 没带主键的行（`links.needs_db` 为 False）：
        #   `resolve_file(None, …)` 当场给出结论，不查库，照旧置灰（「没有」与「找不到」的原因不变）；
        # - 文件行（kind="file"）：行里就带着 file_id 与文件名，直接用；
        # - 其余（任务单、核对发现、料单行……）：亮着，**点下去那一刻**在后台查它属于哪份文件
        #   （`activity/file_fetch.fetch_then`），查不到如实说一句——灰着不说为什么本来就是铁律 12，
        #   先亮着并不丢任何话。
        ref = None
        lazy_row = None
        if len(rows) == 1:
            row = rows[0]
            try:
                if not links.needs_db(self._kind, row):
                    ref = links.resolve_file(None, self._kind, row)
                elif self._kind == "file":
                    ref = links.FileRef(file_id=int(row["id"]), src_path=str(row.get("src_path") or ""),
                                        archive_path=str(row.get("archive_path") or ""),
                                        doc_kind=str(row.get("doc_kind") or ""), kind="file")
                else:
                    lazy_row = dict(row)
            except (OSError, ValueError, KeyError, TypeError):
                # 行里的东西认不出：置灰，不报错
                ref, lazy_row = None, None

        ok = (ref is not None and ref.ok) or lazy_row is not None
        # 只剩「打开所属文件」：原先还有一项按 files.archive_path 在本机找目录并打开的，
        # 2026-09-15 删（用户「所有链接本地盘的接口全都弃用」）——文件本体在云端、本机多半没有。
        # 文件表那一行本身就是文件，叫「用电脑程序打开」（2026-12-07 第 9 条：右键要一眼看得懂）
        act = menu.addAction(OPEN_ITSELF if self._kind == "file" else OPEN_OWNER,
                             lambda: self._open(ref, "file", lazy_row))
        act.setEnabled(ok)
        # 「另存为…」（文件头第 7 条）：一份时与「打开所属文件」同一个判据；文件列表多选了几份时一起存
        save_items = self._save_items(rows, ref if ok else None, lazy_row)
        from activity.save_as import ACTION

        act_save = menu.addAction(ACTION if len(save_items) <= 1 else f"{ACTION}（{len(save_items)} 份）",
                                  lambda: self._save_as(save_items))
        act_save.setEnabled(bool(save_items))

        # 图纸才有「用 CAD 打开」（用户反馈第 12 条）
        # **只看记录里那个文件名的后缀，不取件**：菜单是点右键那一刻现搭的，
        # 为了决定要不要摆一个菜单项而去云端下一份文件，人会以为程序卡死了（2026-09-12）。
        # 点下去才查库的那几种表，看的是行里自己带着的文件名（`source_ref` 这类）；行里没带就不摆
        if ok:
            from pathlib import Path

            from bll.files_open import CAD_SUFFIXES

            if ref is not None:
                named = str(ref.archive_path or ref.src_path or "")
            else:
                named = next((str(lazy_row.get(k) or "") for k in
                              ("source_ref", "source_file", "src_path", "file_name")
                              if str(lazy_row.get(k) or "").strip()), "")
            if named and Path(named).suffix.lower() in CAD_SUFFIXES:
                menu.addAction("用 CAD 打开", lambda: self._open(ref, "cad", lazy_row))

    # ---------------------------------------------------------------- 动作

    def _open(self, ref, how: str, lazy_row: dict | None = None) -> str:
        """「打开所属文件 / 用 CAD 打开」。返回中文一句话（`upload_tasks.SYNC` 时是打开之后那句）。

        取件（连库 + 缓存核对 + 没命中时下载）与「这一行属于哪份文件」的查询都在后台线程上
        （`activity/file_fetch.fetch_then`，2026-10-04 W05），取回来再交给系统程序 / CAD。"""
        from pathlib import Path

        from bll import files_open
        from bll.store.links import KNOWLEDGE_PAGE as links_kb

        def opener(path: str):
            # 点下去那一刻才取（用例 monkeypatch 得进来）
            return {"file": files_open.open_file, "cad": files_open.open_in_cad}[how](path)

        kb_page = ref is not None and ref.kind == links_kb
        kb_name = self._shown_name(ref.src_path) if kb_page else ""

        def kb_copy(path: str) -> tuple:
            # 知识页挂着的原件（2026-11-08）：交给系统程序的是一份临时只读副本（`originals.open_copy`）——
            # 交缓存那份本身的话，人在 Word / Excel 里改了不回传，下次取件按哈希核对又把它删了
            from bll.knowledge import originals

            return originals.open_copy(path, kb_name or Path(path).name)

        def ready(path: str, note: str, extra) -> str:
            if kb_page:
                # 副本在取件那条后台线程里就拷好了（`fetch_then` 的 `prepare`：整份算哈希 + 拷贝，原件可到 100 MB，
                # 别放在界面线程上）；预处理没成（extra 不是那一对）才在这儿补拷一次
                copy, why = extra if isinstance(extra, tuple) and len(extra) == 2 else kb_copy(path)
                if not copy:
                    return f"{note}{why}" if note else why
                path = copy
            _ok, said = opener(path)
            return f"{note}{said}" if note else said

        if ref is None and lazy_row is None:
            said = "这一条没有关联到任何文件。"
            self._say(said)
            return said
        if ref is not None and ref.file_id is None:
            # 没有 file_id 的那种（按框核对的发现不落库）走 ref 里那条实路径——
            # 回不了库，别拿它去问库（2026-09-14）
            if not ref.src_path:
                said = ref.why_not or "文件已经不在了。"
                self._say(said)
                return said
            said = ready(ref.src_path, "", None)
            self._say(said)
            return said
        from activity.file_fetch import fetch_then, page_of

        owner = page_of(self._table)
        if ref is not None:
            # 按 file_id 取件：拼 src/archive 两列的裸 dict 回不了库，云端那份看不见（2026-09-12）
            return fetch_then(owner, int(ref.file_id), ready, say=self._say,
                              name=self._shown_name(ref.archive_path or ref.src_path),
                              prepare=kb_copy if kb_page else None)
        kind = self._kind
        row = dict(lazy_row)

        def resolve(conn):
            from bll.store import links

            found = links.resolve_file(conn, kind, row)
            if not found.ok:
                return None, found.why_not or f"这条{links.KINDS.get(kind, self._label)}没有关联到任何文件"
            return {"id": found.file_id, "src_path": found.src_path,
                    "archive_path": found.archive_path}, ""

        return fetch_then(owner, resolve, ready, say=self._say,
                          key=("menu", kind, row.get("id"), how))

    def _save_items(self, rows: list[dict], ref, lazy_row: dict | None) -> list:
        """「另存为…」存哪几份（`activity.save_as.SaveItem`）。一份：所属文件那一份（`ref` / `lazy_row`，同「打开所属文件」）；
        文件列表（kind="file"）多选了几份：每一份带库里编号的（没编号的按行里那条本机路径）。"""
        from activity.save_as import SaveItem, row_name

        if self._kind == "file" and len(rows) > 1:
            out = []
            for row in rows:
                fid = row.get("id")
                try:
                    fid = int(fid) if fid is not None else None
                except (TypeError, ValueError):
                    fid = None
                item = SaveItem(name=row_name(row), file_id=fid,
                                path="" if fid is not None else str(row.get("src_path") or ""))
                if item.usable():
                    out.append(item)
            return out
        if ref is not None:
            name = row_name(rows[0]) if self._kind == "file" and rows else ""
            name = name or self._shown_name(ref.archive_path or ref.src_path)
            item = SaveItem(name=name, file_id=ref.file_id,
                            path=str(ref.src_path or "") if ref.file_id is None else "")
            return [item] if item.usable() else []
        if lazy_row is not None:
            kind = self._kind
            row = dict(lazy_row)
            label = self._label

            def resolve(conn):
                from bll.store import links

                found = links.resolve_file(conn, kind, row)
                if not found.ok:
                    return None, found.why_not or f"这条{links.KINDS.get(kind, label)}没有关联到任何文件"
                return {"id": found.file_id, "src_path": found.src_path,
                        "archive_path": found.archive_path}, ""

            return [SaveItem(name=row_name(row), resolve=resolve)]
        return []

    def _save_as(self, items: list) -> str:
        from activity.save_as import save_as

        return save_as(self._table, items, say=self._say)

    @staticmethod
    def _shown_name(raw: str) -> str:
        from pathlib import Path

        raw = str(raw or "").strip()
        return Path(raw.replace("\\", "/")).name if raw else ""

    def _delete_allowed(self) -> bool:
        """「从列表中删除」这把岗位钥匙开不开；没登记钥匙的恒开。"""
        return not self._delete_feature or features.allowed(self._delete_feature)

    def _delete(self, rows: list[dict]) -> None:
        if not rows or self._on_delete is None:
            return
        if not self._delete_allowed():
            self._say(features.hidden_said(self._delete_feature))      # 硬调到：只说这一句（铁律 12）
            return
        # QDialog 不是 QMessageBox（2026-09-24）：后者在 PySide2 + offscreen 上必段错误，
        # Win7 弹窗关一次都没真 exec 过它；改版后「···」按钮与卡片右键也会走到这里，入口更多了
        from ui.widgets.confirm_dialog import ask

        # 只留问题与对象（铁律 12；2026-10-15 起「删除后不可恢复」那半句也删了）。那一句在 folder_actions（网页同一份）
        from bll.store.folder_actions import delete_rows_question

        body = delete_rows_question(len(rows), self._label)
        if not ask(self._table, "确认删除", body, confirm_text="删除", danger=True):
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
            said = f"打不开数据库：{errtext.said(exc)}"
        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[table_menu] 动作失败: {exc!r}", file=sys.stderr, flush=True)
            said = "这个操作没做成。"
        self._say(said)

    def _say(self, said: str) -> None:
        if said and self._on_result is not None:
            self._on_result(said)


#: 「问 AI」的兜底问句 2026-10-27 挪进 `bll/widgets/chat_text.default_question`（网页版同一份）
from bll.widgets.chat_text import default_question as _default_question  # noqa: E402


def install_row_menu(table: QTableWidget, *, kind: str,
                     row_getter: Callable[[int], dict | None],
                     **kwargs) -> RowMenu:
    """给一张表装上右键菜单。返回菜单对象（接它的 `ask_ai` 信号）。"""
    return RowMenu(table, kind=kind, row_getter=row_getter, **kwargs)


def install_card_menu(view: CardGridView, *, kind: str,
                      row_getter: Callable[[int], dict | None] | None = None,
                      **kwargs) -> RowMenu:
    """给一张卡片网格装上右键菜单（右键、「···」、菜单键、Shift+F10 都弹它）。

    - `kind`：`"order"`（文件夹卡片）/ `"file"`（文件卡片），口径同表格（决定有没有
      「打开所属文件」、第一项叫「打开」还是「预览」）；
    - `row_getter(n)`：第 n 行（模型行号）的行缓存；不给就用卡片自己带的原始行
      （组头没有，它本来也选不中）；
    - 其余关键字同 `install_row_menu`，外加 `on_open(CardItem) -> str`：第一项「打开 / 预览」，
      交给它的是**整张卡片**，与网格的 `open_requested` 同一样东西（见 `_CardAdapter.target_of`）。

    返回菜单对象（接它的 `ask_ai` 信号）。网格设为可多选（「全选」「移动」是一套批量操作）。
    """
    view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    if row_getter is None:
        adapter = _CardAdapter(view)
        row_getter = adapter.default_row
    return RowMenu(view, kind=kind, row_getter=row_getter, **kwargs)
