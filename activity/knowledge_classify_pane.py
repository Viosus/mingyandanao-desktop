"""知识库「公司知识」「行业通识」两个页签的文件夹、标签与原件那一层胶水（2026-11-08，计划 `oss-tag-nifty-candy` 第五节）。

用户 2026-11-07：「现在知识库所有的知识都没有储存原来的格式，且所有知识都没有被分类，所以需要 oss 的一个新分区存储，
也需要一个用文件夹和 tag 分类的知识管理格式。」拍板：左边文件夹树 + 右边列表；点一行照旧弹编辑小窗，小窗多「文件夹」「标签」
「原件」三格；导入时不让 AI 自动归类（选了文件夹进那个文件夹，没选进「未分类」），归类靠「整理分类」（AI 出建议、人勾了才放）。

`activity/knowledge_pages_panel.py` 已经两千多行，这一层的控件与接线都在这里，面板只多几十行：
- 列表那一边（`build_split`）：横向分栏 [左：新建文件夹（图标键）、整理分类、文件夹树 `ui/widgets/folder_tree.FolderTree`]
  [右：标签下拉（不可编辑）+ 面板的那张表]，左栏最小 `T.px(120)`、开头 180，两边都不许被拖没（`childrenCollapsible False`）；
- 编辑小窗那几格（`build_label_row` / `build_original_row`）：「文件夹」下拉（未分类 + 路径，悬停是全路径——数据）、「标签」输入框
  （补全按「、」切开后只补最后一段）、「原件　<数据>　[打开][另存为][补上原件 | 换一份]」。**这几格由面板在 `_build` 里、
  `PageEditorWindow(...)` 之前建好**：编辑小窗在建的那一刻才把窗里的键 autoDefault 关掉、挂上光标；知识库那一页在建好之后才给
  面板里的输入框挂上「文件交给页面」的过滤——晚建的那几格就漏了（标题里按回车会按到新键、拖到标签框的文件会变成一段路径）。

判据一个字都不在这里（铁律 9 的另一半：页面只摆、只转交）：树上的几格、怎么筛、标签下拉那几项是 `bll/knowledge/classify.nodes /
pick / tag_choices`；写文件夹、标签是 `classify.add_folder / rename_folder / delete_folder / set_folder / change_tags / rename_tag /
remove_tag`；原件那一格是 `originals.describe / cell / cloud_text`，补上 / 换一份是 `originals.attach_path`，打开交给系统程序的是
`originals.open_copy` 拷出来的一份临时只读副本；整理分类是 `sorting.scope_pages / allowed / suggest / apply`。界面上的字只有名字、
数据与一句结果（铁律 12），不说 AI 干了什么（2026-10-15）。

几条口径（计划第五节「刷新」「两张表不在时」那几段）：
- **点树上一格、换标签只在本地重筛，不连库**（面板 `refilter`，用例把 `db.connect` 换成会抛的去点）；
- 选中的那一格刷新之后照留，文件夹没了退回「全部」；标签下拉重填时屏蔽信号；选中的标签在眼前这一格里一页都没有时照样留着
  （数是 0），列表空着那一句照筛选条件说（「「工艺 / 钢化」里没有标签是「中空」的页。」）；
- **两张表不在时**（`classify.load` 回 ok=False：表没建 / 没权限 / 读不出）：刷新时不说话；树上只有「全部」；标签下拉、表里「标签」
  那一列、编辑小窗的文件夹 / 标签那一行都藏起来；点「新建文件夹」「整理分类」照实说那一句（`MISSING_SAID`）；原件照常；
- 没权限的那几项灰着、不说为什么（铁律 12）；判不出权限当没有（往紧的方向错）；
- 标签下拉右键「改名」「从所有页去掉」打在这个页签**不筛**的那一份上（`_tab_pages`：搜索框、状态、「用在哪」都不管），
  不打在眼前列着的那几行上——带着关键词改名会把一个标签裂成两个（2026-11-08 复核，网页版 `_visible_rows` 同口径）；
- 「打开」交给系统程序的临时只读副本在取件那条后台线程上拷（`fetch_then` 的 `prepare`）：整份核哈希 + 拷贝，原件可到 100 MB，
  不放在界面线程上；PDF（预览窗用得了时）与图片在程序自己的预览窗里读缓存那份，不拷；
- 两张表读不出时 AI 带着文件夹进来（`focus_dict` 的 `folder`），照读不出的那一句说（`unavailable_said`），不说「没有这个文件夹」。

测试缝：`_ask_text` / `_ask_item` / `_ask_file` 三个模块级函数（`QInputDialog` / `QFileDialog` 的薄包装，用例打桩，不弹真窗）；
`_tree_menu(键)` / `_tag_menu()` 只搭菜单不弹（`show_tree_menu` / `show_tag_menu` 搭完再 exec，自检从后两个真 exec 一遍）；
`KnowledgeClassifyPane._sort_threads`（置 False 时整理分类不起线程、当场问假模型）；确认框走知识库那一页的 `_confirm_delete`
（`_confirm_dialogs` / `_exec_dialogs` 那两个开关照旧管着）。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QStringListModel, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCompleter,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.styles.loader import set_btn_role
from ui.widgets.note_line import NoteLine
from ui.widgets.folder_tree import ALL, FolderTree, make_refs_mime
from ui.widgets.line_icons import IconButton
from ui.widgets.tips import data_tip

#: 左栏（文件夹树）最窄多宽、开头多宽（像素随字号缩放）
LEFT_MIN_PX = 120
LEFT_START_PX = 180
#: 「补上原件 / 换一份」那一趟在底栏进度环旁边写的动词
ATTACH_LABEL = "正在上传原件"
#: 整理分类在后台问模型时那一句（中性进度，不提 AI，2026-10-15）
SORTING_SAID = "正在整理分类……"
SORT_BUSY_SAID = "上一次整理分类还在跑。"
#: 标签下拉的第一项
ALL_TAGS = "全部标签"
#: 补全时一个标签与下一个之间的分隔（同 `bll/knowledge/model.split_terms` 认的那几种，换行除外）
_TAG_SEP = re.compile(r"[、,，;；]")


# ---------------------------------------------------------------- 测试缝：三扇系统小窗的薄包装

def _ask_text(parent, title: str, label: str, text: str = "") -> str | None:
    """问一个名字（新建文件夹、改名）。点了取消回 None。"""
    from PySide6.QtWidgets import QInputDialog

    got, ok = QInputDialog.getText(parent, title, label, text=text)
    return str(got) if ok else None


def _ask_item(parent, title: str, label: str, items, text: str = "") -> str | None:
    """从已有的几个里挑一个、也能自己写一个（加标签）。点了取消回 None。"""
    from PySide6.QtWidgets import QInputDialog

    items = [str(i) for i in items or ()]
    if text and text not in items:
        items = [text, *items]
    got, ok = QInputDialog.getItem(parent, title, label, items or [""], 0, True)
    return str(got) if ok else None


def _ask_file(parent, title: str) -> str:
    """挑一份文件（补上原件 / 换一份）。点了取消回空串。"""
    from PySide6.QtWidgets import QFileDialog

    path, _filter = QFileDialog.getOpenFileName(parent, title, "", "所有文件 (*)")
    return str(path or "")


# ---------------------------------------------------------------- 小件

class _TagCompleter(QCompleter):
    """标签框的补全：按「、」（与逗号、分号）切开，只补最后那一段，前面写好的几个照留。"""

    def splitPath(self, path):  # noqa: N802 - Qt 的名字
        return [_TAG_SEP.split(str(path or ""))[-1].strip()]

    def pathFromIndex(self, index):  # noqa: N802
        picked = str(super().pathFromIndex(index) or "")
        box = self.widget()
        text = box.text() if box is not None and hasattr(box, "text") else ""
        last = _TAG_SEP.split(text)[-1] if text else ""
        return text[:len(text) - len(last)] + picked


class _SortWorker(QThread):
    """整理分类：一批页交给模型要建议（`sorting.suggest`，会打网）。线程里只问模型、不碰任何控件；库连接在线程里开、用完就关。"""

    done = Signal(object)                     # sorting.Suggested

    def __init__(self, pages, section: str, shelf, parent=None) -> None:
        super().__init__(parent)
        self._pages, self._section, self._shelf = list(pages), section, shelf

    def run(self) -> None:  # noqa: D102
        from bll import errtext
        from bll.knowledge import sorting
        from bll.store import db

        try:
            conn = db.connect()
        except Exception as exc:  # noqa: BLE001 - DbUnavailable 带中文原因（照说）；别的只说打不开
            why = errtext.said(exc) if isinstance(exc, OSError) and errtext.said(exc) else "打不开数据库"
            self.done.emit(sorting.Suggested(ok=False, said=f"没整理成：{why.rstrip('。')}。"))
            return
        try:
            got = sorting.suggest(conn, self._pages, section=self._section, shelf=self._shelf,
                                  should_stop=self.isInterruptionRequested)
        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
            print(f"[kb-sort] 整理分类出错: {exc!r}", file=sys.stderr, flush=True)
            got = sorting.Suggested(ok=False, said="没整理成：出错了。")
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001 - 关不上也不该把结果吞掉
                pass
        self.done.emit(got)


# ---------------------------------------------------------------- 这一层

class KnowledgeClassifyPane(QObject):
    """一个页签（`section` = 「pages」公司知识 /「industry」行业通识）的文件夹树、标签下拉、编辑小窗那三格。`panel` 是那个
    `PagesPanel`（开库、刷新、写结果那一行都借它的）。"""

    #: 测试里置 False：整理分类不起线程，当场跑（conftest 把模型钉成 mock）
    _sort_threads = True

    def __init__(self, panel, section: str) -> None:
        super().__init__(panel)
        self.panel = panel
        self.section = section if section in ("pages", "industry") else "pages"
        #: 这一回刷新读到的两张表（`classify.load`；None = 还没读过）、每一页挂着的原件（`originals.describe`）
        self.shelf = None
        self.originals: dict = {}
        #: 树上选中的那一格（`all` / `none` / 文件夹编号的字串）与标签下拉选中的那一个（空 = 全部标签）
        self.node = ALL
        self.tag = ""
        #: 最近一次「整理分类」的审核窗（`_exec_dialogs` 关着时它不弹，用例照它点）与附带的那一句
        self.sort_dialog = None
        self._sort_note = ""
        self._vocabulary = QStringListModel([], self)
        # 列表那一边
        self.tree = FolderTree(self.section)
        self.tree.picked.connect(self._on_pick)
        self.tree.menu_requested.connect(self.show_tree_menu)
        self.tree.rows_dropped.connect(self._on_rows_dropped)
        self.tree.files_dropped.connect(self._on_files_dropped)
        from bll.knowledge.maintain import MENU_NEW_FOLDER, MENU_SORT

        self.new_folder_btn = IconButton("folder-plus", label=MENU_NEW_FOLDER)
        self.new_folder_btn.clicked.connect(lambda: self.new_folder())
        self.sort_btn = QPushButton(MENU_SORT)
        set_btn_role(self.sort_btn, "ghost")
        self.sort_btn.clicked.connect(lambda: self.start_sort())
        from activity.knowledge_pages_panel import _narrow_combo

        self.tag_combo = _narrow_combo()
        self.tag_combo.setObjectName("knowledgeTagFilter")
        self.tag_combo.addItem(ALL_TAGS, "")
        self.tag_combo.currentIndexChanged.connect(self._on_tag_changed)
        self.tag_combo.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tag_combo.customContextMenuRequested.connect(
            lambda pos: self.show_tag_menu(self.tag_combo.mapToGlobal(pos)))
        self.tag_combo.setVisible(False)
        # 编辑小窗那几格（`build_label_row` / `build_original_row` 建）
        self.folder_combo = None
        self.tags_edit = None
        self.label_row = None
        self.original_row = None
        self.original_label = None
        self.open_btn = self.save_as_btn = self.attach_btn = None

    # ================================================================ 搭

    def build_split(self, table) -> QSplitter:
        """[左：新建文件夹、整理分类、文件夹树] [右：标签下拉 + `table`]。"""
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(6)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.addWidget(self.new_folder_btn)
        head.addWidget(self.sort_btn)
        head.addStretch()
        lv.addLayout(head)
        lv.addWidget(self.tree, 1)
        left.setMinimumWidth(T.px(LEFT_MIN_PX))
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(6)
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.addWidget(self.tag_combo)
        bar.addStretch()
        rv.addLayout(bar)
        rv.addWidget(table, 1)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setObjectName("knowledgeClassifySplit")
        split.addWidget(left)
        split.addWidget(right)
        split.setChildrenCollapsible(False)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setSizes([T.px(LEFT_START_PX), T.px(LEFT_START_PX) * 4])
        self.split = split
        return split

    def build_label_row(self) -> QWidget:
        """编辑小窗「标题」下面那一行：文件夹 [下拉]　标签 [输入框]。"""
        from activity.knowledge_pages_panel import _narrow_combo

        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(QLabel("文件夹"))
        self.folder_combo = _narrow_combo()
        self.folder_combo.setObjectName("dictPageFolder")
        self.folder_combo.addItem("未分类", 0)
        self.folder_combo.currentIndexChanged.connect(self._sync_folder_tip)
        h.addWidget(self.folder_combo, 1)
        h.addWidget(QLabel("标签"))
        self.tags_edit = QLineEdit()
        self.tags_edit.setObjectName("dictPageTags")
        completer = _TagCompleter(self._vocabulary, self.tags_edit)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.tags_edit.setCompleter(completer)
        h.addWidget(self.tags_edit, 2)
        row.setVisible(False)
        self.label_row = row
        return row

    def build_original_row(self) -> QWidget:
        """编辑小窗正文下面那一行：原件　<数据>　[打开][另存为][补上原件 | 换一份]。"""
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(QLabel("原件"))
        self.original_label = NoteLine("未提供")
        self.original_label.setObjectName("dictPageOriginal")
        self.original_label.setTextFormat(Qt.TextFormat.PlainText)
        self.original_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.original_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        h.addWidget(self.original_label, 1)
        from activity.save_as import ACTION as SAVE_AS

        self.open_btn = QPushButton("打开")
        self.save_as_btn = QPushButton(SAVE_AS)
        self.attach_btn = QPushButton("补上原件")
        for btn, slot in ((self.open_btn, self.open_original), (self.save_as_btn, self.save_original),
                          (self.attach_btn, self.attach_original)):
            set_btn_role(btn, "ghost")
            btn.clicked.connect(lambda _checked=False, s=slot: s())
            h.addWidget(btn)
        row.setVisible(False)
        self.original_row = row
        return row

    # ================================================================ 状态

    def available(self) -> bool:
        """两张表读得出来（树、标签、编辑小窗那一行都摆）。"""
        return self.shelf is not None and bool(getattr(self.shelf, "ok", False))

    def tags_of(self, page) -> tuple:
        """这一页的标签（表里「标签」那一格）；两张表不在时空着。"""
        return tuple(self.shelf.tags_of(page)) if self.available() else ()

    def tags_lookup(self):
        """给 `listing.filter_file_rows(tags_of=)` 的那个函数；两张表不在时 None（关键词不按标签命中）。"""
        return self.shelf.tags_of if self.available() else None

    def original_of(self, page):
        """这一页挂着的原件（`originals.describe` 判过的；None = 未提供）。"""
        return self.originals.get(str(getattr(page, "id", "") or ""))

    def offline(self, said: str = "") -> None:
        """这一回刷新没开成库：两张表、原件都当读不出（树上只有「全部」，原件「未提供」）。`said` 是开库没成那一句：
        这时点「新建文件夹」「整理分类」照它说（库根本没开成，说「表还没建」是假话）。"""
        from bll.knowledge import classify

        self.shelf = classify.Shelf(ok=False, said=str(said or ""))
        self.originals = {}

    def reset(self) -> None:
        """树退回「全部」、标签退回「全部标签」（AI 带参数进来、`select_page` 要的那一页被筛掉时）。"""
        self.node, self.tag = ALL, ""

    def read(self, conn, got: list, *, keyword: str, status: str, owner: str, keep) -> list:
        """刷新时在已经开着的那条连接上多读的（至多三趟往返）：两张表（`classify.load`）、关键词按标签命中而标题正文没命中的那几页
        （`store.pages_by_ids`，`keep(页)` 筛过这一页签、这一项功能的才留）、这几页挂着的原件（`originals.describe`）。
        返回补齐之后的库里的页。读不出的那一样当没有（列表照常列）。"""
        from bll.knowledge import classify, originals, store

        self.shelf = classify.load(conn)
        out = list(got)
        if keyword and self.shelf.ok:
            have = {p.db_id for p in out}
            refs = classify.tag_hit_refs(self.shelf, keyword)
            ids = [int(r[3:]) for r in refs if r.startswith("db:") and r[3:].isdigit() and int(r[3:]) not in have]
            if ids:
                extra, _why = store.pages_by_ids(conn, ids, owner=owner, status=status)
                out += [p for p in extra if keep(p)]
        try:
            # 这几页都是这一页签列着的（公司共享的、他自己的）：岗位用得了这一页签时，原件「有一页他看得见的页引用着」不用再查
            vouch = not classify._base_refusal(self.section)                  # noqa: SLF001 - 同一道闸
            self.originals = originals.describe(conn, [p for p in out if p.db_id is not None and keep(p)],
                                                shelf=self.shelf, pages_visible=vouch)
        except Exception as exc:  # noqa: BLE001 - 原件那一格读不出就是「未提供」，列表照常
            print(f"[kb-classify] 读原件出错: {exc!r}", file=sys.stderr, flush=True)
            self.originals = {}
        return out

    def show_rows(self, rows) -> list:
        """全部的行（除文件夹、标签外都筛过）→ 树、标签下拉、编辑小窗的文件夹下拉与补全词表跟着摆；交回眼前这一格、这个标签筛出来的行。
        纯本地，不连库（面板刷新与 `refilter` 都走这里）。"""
        from bll.knowledge import classify

        rows = list(rows or ())
        table = self.panel.table
        col = self._tags_column()
        if not self.available():
            self.node, self.tag = ALL, ""
            self.tree.set_nodes([classify.Node(key=ALL, name=classify.ALL_NAME, count=len(rows))], ALL)
            self.tag_combo.setVisible(False)
            if col is not None:
                table.setColumnHidden(col, True)
            if self.label_row is not None:
                self.label_row.setVisible(False)
            self._vocabulary.setStringList([])
            return rows
        shelf = self.shelf
        fid = classify.node_folder(self.node)
        if fid:
            f = shelf.folders.get(int(fid))
            if f is None or f.section != self.section:
                self.node = ALL                     # 选中的那个文件夹没了（删了、挪到另一棵树）：退回「全部」
        vocab = shelf.known_tags(rows)
        if self.tag and classify.fold(self.tag) not in {classify.fold(t) for t in vocab}:
            self.tag = ""                           # 这个标签哪一页都没有了
        self.tree.set_nodes(classify.nodes(shelf, rows, self.section, self.tag), self.node)
        self._fill_tags(classify.tag_choices(shelf, rows, self.node))
        self.tag_combo.setVisible(True)
        if col is not None:
            table.setColumnHidden(col, False)
        self._fill_folder_choices()
        self._vocabulary.setStringList(vocab)
        return classify.pick(shelf, rows, self.node, self.tag)

    def _tags_column(self):
        from bll.knowledge.listing import TAGS_COLUMN

        table = self.panel.table
        for c in range(table.columnCount()):
            head = table.horizontalHeaderItem(c)
            if head is not None and head.text() == TAGS_COLUMN:
                return c
        return None

    def _fill_tags(self, choices) -> None:
        """标签下拉：「全部标签」+「钢化（6）」…；选中的那个在眼前这一格里一页都没有时照样留着（数是 0）。重填时屏蔽信号。"""
        from bll.knowledge import classify

        combo = self.tag_combo
        combo.blockSignals(True)
        try:
            combo.clear()
            combo.addItem(ALL_TAGS, "")
            shown = {classify.fold(t) for t, _n in choices}
            for tag, n in choices:
                combo.addItem(f"{tag}（{n}）", tag)
            if self.tag and classify.fold(self.tag) not in shown:
                combo.addItem(f"{self.tag}（0）", self.tag)
            at = next((i for i in range(combo.count())
                       if classify.fold(str(combo.itemData(i) or "")) == classify.fold(self.tag)), 0)
            combo.setCurrentIndex(at if self.tag else 0)
        finally:
            combo.blockSignals(False)

    def _fill_folder_choices(self) -> None:
        """编辑小窗的文件夹下拉：未分类 + 这棵树上平铺的路径；重填时选中的那一个照留。"""
        combo = self.folder_combo
        if combo is None or not self.available():
            return
        keep = combo.currentData()
        combo.blockSignals(True)
        try:
            combo.clear()
            for fid, path in self.shelf.choices(self.section):
                combo.addItem(path, int(fid))
            at = combo.findData(keep)
            combo.setCurrentIndex(at if at >= 0 else 0)
        finally:
            combo.blockSignals(False)
        self._sync_folder_tip()

    def _sync_folder_tip(self, _i=None) -> None:
        if self.folder_combo is not None:
            data_tip(self.folder_combo, self.folder_combo.currentText())     # 全路径（数据；名字被截短时看得全）

    def node_path(self) -> str:
        """树上选中的那一格是哪个文件夹（列表空着那一句、导入问句用）：「工艺 / 钢化」「未分类」；「全部」是空串。"""
        from bll.knowledge import classify

        fid = classify.node_folder(self.node)
        if fid is None or not self.available():
            return ""
        return self.shelf.path_text(fid)

    def folder_for_import(self, folder_id=None):
        """导进来的页放进哪个文件夹：`folder_id` 不给 = 树上选中的那一格（「全部」「未分类」= 不放进文件夹）；给 0 = 不放；
        给了编号就是它（这棵树上没有它就不放）。回编号或 None。"""
        from bll.knowledge import classify

        if not self.available():
            return None
        fid = classify.node_folder(self.node) if folder_id is None else folder_id
        try:
            fid = int(fid or 0)
        except (TypeError, ValueError):
            return None
        f = self.shelf.folders.get(fid) if fid else None
        return fid if f is not None and f.section == self.section else None

    def folder_text(self, folder_id) -> str:
        """一个文件夹的路径（导入问句里写的那一截）；不放进文件夹是空串。"""
        if not folder_id or not self.available():
            return ""
        return self.shelf.path_text(int(folder_id))

    def show_folder(self, folder) -> tuple[bool, str]:
        """AI 带着文件夹进来（`focus_dict` 的 `folder`）：选中那一格。回 (找着没有, 路径)。「全部」「未分类」也认。
        只动树上那一格与列表，不连库（这一回刷新刚读过）。"""
        from bll.knowledge import classify

        text = str(folder or "").strip()
        if text == classify.ALL_NAME:
            self.node = ALL
            return True, ""
        if not self.available():
            return False, text
        fid = self.shelf.resolve_path(self.section, text)
        if fid is None:
            return False, text
        self.node = classify.node_key(fid)
        return True, self.shelf.path_text(fid)

    # ================================================================ 编辑小窗那三格

    def show_page(self, page) -> None:
        """编辑区摆进这一页：文件夹下拉、标签框照它现在的分类，原件那一行照它挂着的原件。"""
        if self.label_row is not None:
            on = self.available()
            self.label_row.setVisible(on)
            if on:
                self._pick_folder(self.shelf.folder_of(page))
                self.tags_edit.setText("、".join(self.shelf.tags_of(page)))
            else:
                self.tags_edit.clear()
            # 改不动这一页分类的人（公司的页、没有「维护知识库」）：两格灰着、不说为什么（铁律 12；同网页版 `labelLocked`，
            # 判据 `classify.can_label`）。原先两格亮着，挑好文件夹按保存才被拒（2026-11-08 终审）
            self._label_enabled(self._can_label(page))
        self._show_original(page)

    @staticmethod
    def _can_label(page) -> bool:
        from bll.knowledge import classify

        return classify.can_label([page])

    def _label_enabled(self, on: bool) -> None:
        for box in (self.folder_combo, self.tags_edit):
            if box is not None:
                box.setEnabled(bool(on))

    def show_new(self) -> None:
        """新的一页：文件夹缺省是树上选中的那个文件夹（「全部」「未分类」= 未分类），标签空着，没有原件那一行。"""
        if self.label_row is not None:
            on = self.available()
            self.label_row.setVisible(on)
            self._pick_folder(self.folder_for_import(None) or 0)
            self.tags_edit.clear()
            self._label_enabled(True)          # 新的一页：分类跟着存一次写好（`classify.label_new`，人人可）
        self._show_original(None)

    def _pick_folder(self, fid) -> None:
        combo = self.folder_combo
        if combo is None:
            return
        at = combo.findData(int(fid or 0))
        combo.setCurrentIndex(at if at >= 0 else 0)
        self._sync_folder_tip()

    def folder_value(self):
        """存的时候交给 `maintain.save_labelled` 的文件夹（None = 那一格没摆、不动）。"""
        if self.label_row is None or self.label_row.isHidden() or not self.available():
            return None
        data = self.folder_combo.currentData()
        try:
            return int(data or 0)
        except (TypeError, ValueError):
            return 0

    def tags_value(self):
        """存的时候交给 `maintain.save_labelled` 的标签（None = 那一格没摆、不动；人写的原样交，规矩在 bll）。"""
        if self.label_row is None or self.label_row.isHidden() or not self.available():
            return None
        return self.tags_edit.text()

    def _show_original(self, page) -> None:
        """原件那一行：库里的页才摆（随程序发 / 本机文件的页、还没存的新页没有这一行）。"""
        row = self.original_row
        if row is None:
            return
        if page is None or getattr(page, "db_id", None) is None:
            row.setVisible(False)
            return
        from bll.knowledge import classify, originals

        orig = self.original_of(page)
        seen = orig is not None and orig.visible
        self.original_label.setText(originals.cell(orig))
        self.original_label.set_tip(originals.cloud_text(orig))
        self.open_btn.setEnabled(seen)
        self.save_as_btn.setEnabled(seen)
        self.attach_btn.setText("换一份" if seen else "补上原件")
        try:
            can = classify.can_label([page])
        except Exception:  # noqa: BLE001 - 判不出就当不能
            can = False
        self.attach_btn.setEnabled(can)
        row.setVisible(True)

    def _editing(self):
        """编辑区现在摆着的那一页（库里的才有原件）；没有回 None。"""
        page = getattr(self.panel, "_edit_row", None)
        if page is None or str(getattr(page, "id", "")) != str(getattr(self.panel, "edit_id", "")):
            return None
        return page

    def _dialog_parent(self):
        win = getattr(self.panel, "editor_window", None)
        return win if win is not None and win.isVisible() else self.panel

    def _exec_ok(self) -> bool:
        return bool(getattr(self.panel._host, "_exec_dialogs", True))             # noqa: SLF001

    def open_original(self) -> str:
        """「打开」：后台取回原件；PDF 与图片在程序自己的预览窗里看，别的交给系统程序的是一份临时只读副本
        （`originals.open_copy`——交缓存那份本身的话，人在 Word 里改了不回传，下次取件按哈希核对删掉）。"""
        page = self._editing()
        orig = self.original_of(page) if page is not None else None
        if orig is None or not orig.visible:
            return ""
        from activity.file_fetch import fetch_then, page_of

        name, kind, sha = orig.name, orig.preview, orig.sha256

        def ready(path: str, note: str, extra) -> str:
            said = self._show_fetched(path, name, kind, sha, prepared=extra)
            return f"{note} {said}".strip() if note else said

        return fetch_then(page_of(self.panel), int(orig.file_id), ready, say=self.panel.hint.setText, name=name,
                          prepare=None if self._previewed_here(kind) else self._copy_for(name, sha))

    @staticmethod
    def _previewed_here(kind: str) -> bool:
        """这一种在程序自己的预览窗里看（PDF 要预览窗用得了、图片总是），不用拷临时副本。"""
        if kind == "image":
            return True
        if kind == "pdf":
            from ui.widgets.pdf_viewer import available

            return bool(available()[0])
        return False

    @staticmethod
    def _copy_for(name: str, sha: str):
        """交给 `fetch_then(prepare=)` 的那个函数：在取件那条后台线程里就把临时只读副本拷好（整份核哈希 + 拷贝，原件可到 100 MB，
        别放在界面线程上）。回 (副本路径, 拷不出来时那一句)。"""
        def prepare(path: str) -> tuple:
            from bll.knowledge import originals

            return originals.open_copy(path, name, sha=sha)

        return prepare

    def _show_fetched(self, path: str, name: str, kind: str, sha: str, *, prepared=None) -> str:
        from activity.file_fetch import dispose
        from bll import files_open
        from bll.knowledge import originals

        parent = self._dialog_parent()
        if kind == "pdf":
            from ui.widgets.pdf_viewer import PdfPreviewDialog, available

            ok, _why = available()
            if ok:
                dlg = PdfPreviewDialog(path, parent)
                dlg.setWindowTitle(f"预览：{name}")
                said = f"已预览 {name}" if dlg.ok else dlg.why_not
                try:
                    if self._exec_ok():
                        dlg.exec()
                finally:
                    dlg.shutdown()
                    dispose(dlg)
                return said
        elif kind == "image":
            from ui.widgets.image_viewer import show_image_dialog

            _ok, said = show_image_dialog(parent, path, title=f"预览：{name}", exec_=self._exec_ok())
            return said
        # 副本一般在后台线程里已经拷好了（`_copy_for`）；预处理没成、或 PDF 预览窗用不了（退回系统程序）才在这儿拷
        copy, why = (prepared if isinstance(prepared, tuple) and len(prepared) == 2
                     else originals.open_copy(path, name, sha=sha))
        if not copy:
            return why
        _ok, said = files_open.open_file(copy)
        return said

    def save_original(self) -> str:
        """「另存为」：原名是缺省文件名（`activity/save_as.py`，取件与拷贝都在后台）。"""
        page = self._editing()
        orig = self.original_of(page) if page is not None else None
        if orig is None or not orig.visible:
            return ""
        from activity.save_as import SaveItem, save_as

        return save_as(self._dialog_parent(), [SaveItem(name=orig.name, file_id=int(orig.file_id))],
                       say=self.panel.hint.setText)

    def attach_original(self) -> str:
        """「补上原件 / 换一份」：挑一份文件，后台登记、上云、挂到这一页上（换一份 = 另挂一行，旧行不动；`originals.attach_path`）。"""
        page = self._editing()
        if page is None or page.db_id is None:
            return ""
        path = _ask_file(self._dialog_parent(), self.attach_btn.text() if self.attach_btn is not None else "补上原件")
        if not path:
            return ""
        from activity import upload_tasks
        from activity.file_fetch import page_of
        from bll.knowledge.maintain import who_label

        who = who_label()
        name = Path(path).name
        outcome: list = []

        def job(conn, _report):
            from bll.knowledge import originals

            ok, said = originals.attach_path(conn, page, path, name=name, updated_by=who)
            return said, said, ok

        def on_done(said, why, _ok):
            text = str(said if isinstance(said, str) and said else why or "原件没有挂上。")
            outcome.append(text)
            if getattr(self.panel, "_closing", False):
                return
            self.panel.refresh()
            self.panel.hint.setText(text)
            self._refresh_editor_original()

        upload_tasks.run_task(page_of(self.panel), job, label=ATTACH_LABEL, on_done=on_done)
        if outcome:                             # 当场跑完了（SYNC）
            return outcome[0]
        said = f"{ATTACH_LABEL}「{name}」……"
        self.panel.hint.setText(said)
        return said

    def _refresh_editor_original(self) -> None:
        """挂好了原件、列表刷新过：编辑区摆着的还是这一页的话，原件那一行照新读到的重摆。"""
        page = self._editing()
        if page is None:
            return
        fresh = next((p for p in getattr(self.panel, "_all_rows", []) if p.id == page.id), None)
        self._show_original(fresh or page)

    # ================================================================ 树上一格、标签下拉

    def _on_pick(self, key: str) -> None:
        self.node = str(key or ALL)
        self.panel.refilter()

    def _on_tag_changed(self, _i=None) -> None:
        self.tag = str(self.tag_combo.currentData() or "")
        self.panel.refilter()

    def sync_caps(self) -> None:
        """按权限开关两颗键（灰着不说为什么，铁律 12）。表没建时照旧亮着（点下去照实说那一句）。"""
        from bll.knowledge import classify

        try:
            can = classify.can_edit(self.section)
        except Exception:  # noqa: BLE001
            can = False
        self.new_folder_btn.setEnabled(can)
        self.sort_btn.setEnabled(self._can_sort(self._sort_pages()[0]))

    def _can_sort(self, pages) -> bool:
        from bll.knowledge import sorting

        if not pages:
            try:
                from bll.knowledge import classify

                return not classify._base_refusal(self.section)        # noqa: SLF001 - 同一道闸
            except Exception:  # noqa: BLE001
                return False
        ok, _create, _why = sorting.allowed(pages, self.section)
        return ok

    # ================================================================ 菜单

    def _menu(self, parent) -> QMenu:
        return QMenu(parent)

    def show_tree_menu(self, key=None, pos=None) -> None:
        """树上一格的右键：全部 / 未分类上「新建文件夹」「整理分类」；文件夹上「新建子文件夹」「改名」「删除文件夹」。"""
        key = str(key or self.tree.current_key() or ALL)
        menu = self._tree_menu(key)
        if pos is None:
            rect = self.tree.key_rect(key)
            pos = self.tree.viewport().mapToGlobal(rect.bottomLeft() if rect is not None else QPoint(0, 0))
        self._exec_menu(menu, pos)

    def _tree_menu(self, key: str) -> QMenu:
        """树上 `key` 那一格的右键菜单（不弹）。没权限的那几项灰着、不说为什么。"""
        from bll.knowledge import classify, maintain

        menu = self._menu(self.tree)
        fid = classify.node_folder(key)
        try:
            can = classify.can_edit(self.section)
        except Exception:  # noqa: BLE001
            can = False
        if fid:
            for name, act in ((maintain.MENU_NEW_SUB, self._new_sub_action(fid)),
                              (maintain.MENU_RENAME, self._rename_action(fid)),
                              (maintain.MENU_DEL_FOLDER, self._delete_action(fid))):
                menu.addAction(name, act).setEnabled(can)
        else:
            menu.addAction(maintain.MENU_NEW_FOLDER, lambda: self.new_folder(0)).setEnabled(can)
            menu.addAction(maintain.MENU_SORT, lambda: self.start_sort()).setEnabled(
                self._can_sort(self._sort_pages()[0]))
        return menu

    @staticmethod
    def _exec_menu(menu: QMenu, pos) -> None:
        try:
            menu.exec(pos)
        finally:
            try:
                menu.deleteLater()
            except RuntimeError:
                pass

    def _new_sub_action(self, fid):
        return lambda: self.new_folder(fid)

    def _rename_action(self, fid):
        return lambda: self.rename_folder(fid)

    def _delete_action(self, fid):
        return lambda: self.delete_folder(fid)

    def show_tag_menu(self, pos=None) -> None:
        """标签下拉的右键：「改名」「从所有页去掉」（作用于这个页签里他看得见、改得动的页；选的是「全部标签」时两项都灰着）。"""
        menu = self._tag_menu()
        if pos is None:
            pos = self.tag_combo.mapToGlobal(self.tag_combo.rect().bottomLeft())
        self._exec_menu(menu, pos)

    def _tag_menu(self) -> QMenu:
        """标签下拉的右键菜单（不弹）：打在下拉现在选着的那个标签上。"""
        from bll.knowledge import classify, maintain

        tag = self.tag
        holders = [p for p in getattr(self.panel, "_all_rows", []) if tag and self._has_tag(p, tag)]
        try:
            can = any(classify.can_label([p]) for p in holders)
        except Exception:  # noqa: BLE001
            can = False
        menu = self._menu(self.tag_combo)
        menu.addAction(maintain.MENU_RENAME, lambda: self.rename_tag(tag)).setEnabled(bool(tag) and can)
        menu.addAction(maintain.MENU_TAG_DROP, lambda: self.drop_tag(tag)).setEnabled(bool(tag) and can)
        return menu

    def _has_tag(self, page, tag: str) -> bool:
        from bll.knowledge import classify

        want = classify.fold(tag)
        return any(classify.fold(t) == want for t in self.tags_of(page))

    def add_row_menu(self, menu, rows) -> None:
        """行右键多出来的几项：「放进文件夹」（未分类 + 平铺的路径）、「加标签…」、「去掉标签」、「整理分类」。灰着不说为什么。
        两张表不在时只摆「整理分类」（点下去照实说那一句）。"""
        from bll.knowledge import classify, maintain

        pages = self._pages_of(rows)
        menu.addSeparator()
        if self.available():
            try:
                can = bool(pages) and classify.can_label(pages)
            except Exception:  # noqa: BLE001
                can = False
            sub = menu.addMenu(maintain.MENU_TO_FOLDER)
            for fid, path in self.shelf.choices(self.section):
                sub.addAction(path, self._move_action(pages, fid))
            sub.menuAction().setEnabled(can)
            menu.addAction(maintain.MENU_ADD_TAG, lambda: self.add_tag(pages)).setEnabled(can)
            have: list[str] = []
            for p in pages:
                for t in self.tags_of(p):
                    if classify.fold(t) not in {classify.fold(x) for x in have}:
                        have.append(t)
            rm = menu.addMenu(maintain.MENU_REMOVE_TAG)
            for t in sorted(have, key=classify.natural):
                rm.addAction(t, self._untag_action(pages, t))
            rm.menuAction().setEnabled(can and bool(have))
        menu.addAction(maintain.MENU_SORT, lambda: self.start_sort(pages)).setEnabled(self._can_sort(pages))

    def _move_action(self, pages, fid):
        return lambda: self.move_pages(pages, fid)

    def _untag_action(self, pages, tag):
        return lambda: self._change_tags(pages, remove=[tag])

    def _pages_of(self, rows) -> list:
        """右键交来的行（`row_dict` 那种，带 page_id）→ 这个页签里的那几页。"""
        want = [str(r.get("page_id") or "") for r in rows or () if isinstance(r, dict)]
        by_id = {p.id: p for p in getattr(self.panel, "_all_rows", [])}
        for p in getattr(self.panel, "rows", []):
            by_id.setdefault(p.id, p)
        return [by_id[i] for i in want if i in by_id]

    # ================================================================ 拖到树上

    def _on_rows_dropped(self, key: str, refs: list) -> None:
        """本面板的几行拖到了树上某一格：放进那个文件夹（「未分类」= 放回未分类）。"""
        from bll.knowledge import classify

        fid = classify.node_folder(key)
        if fid is None:
            return
        by_id = {p.id: p for p in getattr(self.panel, "_all_rows", [])}
        pages = [by_id[r] for r in refs if r in by_id]
        if pages:
            self.move_pages(pages, fid)

    def _on_files_dropped(self, key: str, rows: list, paths: list) -> None:
        """文件拖到了树上某一格：导进那一格（问「确认导入」那一步由知识库那一页做；树上已经排到了下一轮才发这个信号）。"""
        from bll.knowledge import classify

        fid = classify.node_folder(key)
        if fid is None:
            return
        self.panel._host.take_files(list(rows), list(paths), folder_id=int(fid))    # noqa: SLF001

    # ================================================================ 写（每一样都开库、写、刷新、说那一句）

    def _write(self, fn) -> str:
        """开库（知识库那一页的口径）→ `fn(conn) -> 那一句` → 关库 → 刷新 → 写到列表下面那一行。"""
        panel = self.panel
        conn = panel._host._open_db(panel.hint)                                   # noqa: SLF001
        if conn is None:
            return panel.hint.text()
        try:
            said = fn(conn)
        finally:
            conn.close()
        panel.refresh()
        panel.hint.setText(said)
        return said

    def unavailable_said(self) -> str:
        """两张表读不出时为什么（表没建 / 没权限 / 读库没成 / 库没开成那一句，`classify.load` 或 `offline` 交来的）；
        读得出时空串。点分类动作、AI 带着文件夹进来时照它说——那时说「没有这个文件夹」是假话（文件夹可能在，只是读不出）。"""
        from bll.knowledge import classify

        if self.available():
            return ""
        return (getattr(self.shelf, "said", "") if self.shelf is not None else "") or classify.MISSING_SAID

    def _missing(self) -> str:
        """两张表不在（或读不出）时点了分类动作：照实说那一句。"""
        said = self.unavailable_said()
        self.panel.hint.setText(said)
        return said

    def new_folder(self, parent_id=None) -> str:
        """「新建文件夹」：`parent_id` 不给 = 树上选中的那个文件夹下面（选的是「全部」「未分类」就建在最上一层）。"""
        from bll.knowledge import classify, maintain

        if not self.available():
            return self._missing()
        if parent_id is None:
            parent_id = classify.node_folder(self.node) or 0
        name = _ask_text(self._dialog_parent(), maintain.MENU_NEW_FOLDER, "文件夹名")
        if name is None:
            return ""
        who = maintain.who_label()
        return self._write(lambda conn: classify.add_folder(conn, self.section, name, parent_id=int(parent_id or 0),
                                                            updated_by=who)[1])

    def rename_folder(self, folder_id) -> str:
        from bll.knowledge import classify, maintain

        if not self.available():
            return self._missing()
        f = self.shelf.folders.get(int(folder_id))
        if f is None:
            self.panel.hint.setText(classify.GONE_SAID)
            return classify.GONE_SAID
        name = _ask_text(self._dialog_parent(), maintain.MENU_RENAME, "文件夹名", text=f.name)
        if name is None:
            return ""
        who = maintain.who_label()
        return self._write(lambda conn: classify.rename_folder(conn, int(folder_id), name, updated_by=who)[1])

    def delete_folder(self, folder_id) -> str:
        """「删除文件夹」：先问一句（只有问题与对象名，铁律 12）；里面的页挪到上一层（`classify.delete_folder`）。"""
        from bll.knowledge import classify, maintain

        if not self.available():
            return self._missing()
        if int(folder_id) not in self.shelf.folders:
            self.panel.hint.setText(classify.GONE_SAID)
            return classify.GONE_SAID
        ask = maintain.folder_delete_question(self.shelf.path_text(int(folder_id)))
        if not self.panel._host._confirm_delete(ask, title=maintain.MENU_DEL_FOLDER, confirm_text="删除"):  # noqa: SLF001
            return ""
        who = maintain.who_label()
        return self._write(lambda conn: classify.delete_folder(conn, int(folder_id), updated_by=who)[1])

    def move_pages(self, pages, folder_id) -> str:
        """把这几页放进一个文件夹（0 = 放回未分类）。页本身一个字不动、不退回待确认（`classify.set_folder`）。"""
        from bll.knowledge import classify, maintain

        if not self.available():
            return self._missing()
        who = maintain.who_label()
        return self._write(lambda conn: classify.set_folder(conn, list(pages), int(folder_id or 0),
                                                            updated_by=who)[1])

    def add_tag(self, pages) -> str:
        """「加标签…」：从这个页签已有的标签里挑一个，或者自己写一个（`classify.change_tags`，人填的拒收太长太多的）。"""
        from bll.knowledge import classify, maintain

        if not self.available():
            return self._missing()
        if not pages:
            self.panel.hint.setText(classify.NOTHING_SAID)
            return classify.NOTHING_SAID
        title = maintain.MENU_ADD_TAG.rstrip("…").rstrip(".")
        text = _ask_item(self._dialog_parent(), title, "标签", self._vocabulary.stringList())
        if text is None:
            return ""                               # 点了取消
        if not text.strip():
            # 什么都没写就点了确定：说一句（原先一个字都不说，同「新建文件夹」那一扇的「文件夹名是空的。」）
            self.panel.hint.setText(classify.EMPTY_TAG_SAID)
            return classify.EMPTY_TAG_SAID
        return self._change_tags(pages, add=[text])

    def _change_tags(self, pages, *, add=(), remove=()) -> str:
        from bll.knowledge import classify, maintain

        if not self.available():
            return self._missing()
        who = maintain.who_label()
        return self._write(lambda conn: classify.change_tags(conn, list(pages), add=list(add), remove=list(remove),
                                                             updated_by=who)[1])

    def rename_tag(self, tag: str) -> str:
        """标签下拉右键「改名」：这个页签里他看得见、改得动的页上的这个标签都改。"""
        from bll.knowledge import classify, maintain

        if not self.available():
            return self._missing()
        if not tag:
            return ""
        new = _ask_text(self._dialog_parent(), maintain.MENU_RENAME, "标签名", text=tag)
        if new is None:
            return ""                               # 点了取消
        if not new.strip():
            self.panel.hint.setText(classify.EMPTY_NEW_TAG_SAID)
            return classify.EMPTY_NEW_TAG_SAID
        who = maintain.who_label()
        if classify.fold(self.tag) == classify.fold(tag):
            self.tag = classify.norm_tag(new)       # 下拉正筛着这个标签：改完接着筛改过名的那一个
        return self._write(lambda conn: classify.rename_tag(conn, self._tab_pages(conn), tag, new, updated_by=who)[1])

    def drop_tag(self, tag: str) -> str:
        """标签下拉右键「从所有页去掉」：先问一句，再从这个页签里他看得见、改得动的页上去掉。"""
        from bll.knowledge import classify, maintain

        if not self.available():
            return self._missing()
        if not tag:
            return ""
        if not self.panel._host._confirm_delete(maintain.tag_drop_question(tag), title=maintain.MENU_REMOVE_TAG,  # noqa: SLF001
                                                 confirm_text="去掉"):
            return ""
        who = maintain.who_label()
        if classify.fold(self.tag) == classify.fold(tag):
            self.tag = ""
        return self._write(lambda conn: classify.remove_tag(conn, self._tab_pages(conn), tag, updated_by=who)[1])

    def _tab_pages(self, conn) -> list:
        """这个页签上（**不筛**）他看得见的每一条：属于这一页签的文件里的页（随程序发 / 本机文件）+ 库里公司共享的与他自己的页。
        标签改名、「从所有页去掉」打在这些页上（2026-11-08 复核：原先打在面板的 `_all_rows` 上——那一份是搜索框、状态、「用在哪」
        筛剩下的，带着关键词改名，没搜出来的那几页还挂着老名字，一个标签裂成两个；网页版 `_visible_rows` 同口径）。
        库里那一份读不出时退回上一回刷新列着的库里的页（只会少改，不会多改）。在 `_write` 开着的那条连接上多读一趟。"""
        from bll.knowledge import listing, store
        from bll.knowledge.maintain import owner_name
        from bll.knowledge.model import is_hard_rule
        from bll.knowledge.sources import load_shipped

        industry = self.section == "industry"
        try:
            shipped, _problems = load_shipped()
        except Exception as exc:  # noqa: BLE001 - 文件里的页读不出就当没有（库里的照改）
            print(f"[kb-classify] 读知识文件出错: {exc!r}", file=sys.stderr, flush=True)
            shipped = []
        files = listing.filter_file_rows([p for p in shipped if not is_hard_rule(p)], rules=False, industry=industry)
        got, why = store.list_pages(conn, owner=owner_name(), rules=False)
        if why:
            got = [p for p in getattr(self.panel, "_all_rows", []) if getattr(p, "db_id", None) is not None]
        got = [p for p in got if listing.belongs(p, False, industry=industry)]
        return listing.merge(files, got)

    # ================================================================ 整理分类

    def _sort_pages(self, pages=None, conn=None) -> tuple[list, str]:
        """整理哪几页：给了就是那几页（右键选中的）；没给就是表上选中的；都没有就是这个页签「未分类」里的全部（`sorting.scope_pages`）。
        「全部」不管搜索框、状态、「用在哪」（2026-11-08 终审，同网页版、同使用手册「没选就整理这一页签「未分类」里的全部」）：
        给了 `conn` 就在它上面读这个页签不筛的那一份（`_tab_pages`）；没给（按钮亮不亮那一下，不连库）用眼前列着的行。"""
        from bll.knowledge import sorting

        if not self.available():
            return list(pages or ()), ""
        picked = list(pages) if pages else list(self.panel.selected())
        rows = getattr(self.panel, "_all_rows", [])
        if not picked and conn is not None:
            rows = self._tab_pages(conn)
        return sorting.scope_pages(self.shelf, rows, self.section, selected=picked or None)

    def _sort_busy(self) -> bool:
        return any(isinstance(w, _SortWorker) and w.isRunning() for w in getattr(self.panel, "_conflict_workers", []))

    def start_sort(self, pages=None) -> str:
        """「整理分类」：后台问模型要建议，回来摆审核窗；人勾了「应用选中」才放（`sorting.apply`）。"""
        from bll.knowledge import sorting

        panel = self.panel
        if not self.available():
            return self._missing()
        if self._sort_busy():
            panel.hint.setText(SORT_BUSY_SAID)
            return SORT_BUSY_SAID
        if pages or panel.selected():
            picked, note = self._sort_pages(pages)
        else:
            # 没选：这个页签「未分类」里的全部（不筛的那一份，要读一趟库）
            conn = panel._host._open_db(panel.hint)                               # noqa: SLF001
            if conn is None:
                return panel.hint.text()
            try:
                picked, note = self._sort_pages(None, conn=conn)
            finally:
                conn.close()
        if not picked:
            panel.hint.setText(sorting.NOTHING_SAID)
            return sorting.NOTHING_SAID
        ok, _create, why = sorting.allowed(picked, self.section)
        if not ok:
            said = f"{str(why).rstrip('。')}，没有整理。"
            panel.hint.setText(said)
            return said
        self._sort_note = note
        if not self._sort_threads:
            conn = panel._host._open_db(panel.hint)                               # noqa: SLF001
            if conn is None:
                return panel.hint.text()
            try:
                got = sorting.suggest(conn, picked, section=self.section, shelf=self.shelf)
            finally:
                conn.close()
            return self._sort_done(got)
        worker = _SortWorker(picked, self.section, self.shelf, parent=panel)
        worker.done.connect(self._sort_done)
        worker.finished.connect(lambda w=worker: panel._forget_worker(w))        # noqa: SLF001
        panel._conflict_workers.append(worker)                                   # noqa: SLF001
        worker.start()
        panel.hint.setText(SORTING_SAID)
        return SORTING_SAID

    def _sort_done(self, got) -> str:
        """建议回来了：没整理成照说那一句；有建议就摆审核窗（`_exec_dialogs` 关着时只建不弹，留在 `sort_dialog` 上）。"""
        from bll.knowledge import sorting

        panel = self.panel
        if getattr(panel, "_closing", False):
            return ""
        if not getattr(got, "ok", False):
            said = str(getattr(got, "said", "") or "")
            panel.hint.setText(said)
            return said
        if not got.items:
            said = str(got.said or sorting.NOTHING_SAID)
            panel.hint.setText(said)
            return said
        from activity.kb_sort_dialog import KbSortDialog

        if self.sort_dialog is not None:
            try:
                self.sort_dialog.deleteLater()
            except RuntimeError:
                pass
        dlg = KbSortDialog(panel, got.items, shelf=self.shelf, section=self.section, new_paths=got.new_paths,
                           apply=self._apply_sort)
        self.sort_dialog = dlg
        lead = " ".join(s for s in (self._sort_note, str(got.said or "")) if s)
        panel.hint.setText(lead)
        if self._exec_ok():
            try:
                dlg.exec()
            finally:
                self.sort_dialog = None
                dlg.deleteLater()
        return lead

    def _apply_sort(self, choices) -> tuple[bool, str]:
        """审核窗「应用选中」：交给 `sorting.apply`（整份重新核一遍），刷新，写那一句。回 (成没成, 那一句) 给审核窗。"""
        from bll.knowledge import maintain, sorting

        panel = self.panel
        conn = panel._host._open_db(panel.hint)                                   # noqa: SLF001
        if conn is None:
            return False, panel.hint.text()
        try:
            ok, said = sorting.apply(conn, choices, section=self.section, updated_by=maintain.who_label())
        finally:
            conn.close()
        panel.refresh()
        panel.hint.setText(said)
        return ok, said

    # ================================================================ 拖出去（面板的表）

    def drag_mime(self):
        """面板那张表拖出去的东西：选中那几页的编号（`folder_tree.make_refs_mime`）。"""
        return make_refs_mime(self.section, [p.id for p in self.panel.selected()])
