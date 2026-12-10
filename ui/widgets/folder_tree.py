"""知识库「公司知识」「行业通识」左边那棵文件夹树（2026-11-08，计划 `oss-tag-nifty-candy` 第五节）。

用户 2026-11-07：「现在知识库所有的知识都没有储存原来的格式，且所有知识都没有被分类，所以需要 oss 的一个新分区存储，
也需要一个用文件夹和 tag 分类的知识管理格式。」拍板：左边文件夹树 + 右边列表。

这棵树**只画、只发信号**，业务一件不碰（铁律 9：ui 不碰 bll；判据都在 `bll/knowledge/classify.py`，胶水在
`activity/knowledge_classify_pane.py`）：
- `set_nodes(节点)` 摆树：节点是 `classify.nodes` 交回的那一份（全部、未分类、各文件夹，带数量与第几层），这里只照着摆，
  每一格写「名字（数量）」；文件夹那几格的悬停是它的全路径（数据，`tips.item_data_tip`）。摆的时候不发 `picked`。
- `picked(键)`：人点了哪一格（键 = `all` / `none` / 文件夹编号的字串）；
- `menu_requested(键, 屏幕坐标)`：在哪一格上要了右键菜单（空白处算「全部」）；
- `rows_dropped(键, 页的编号)`：本面板的行拖到了哪一格上（「放进那个文件夹」）；
- `files_dropped(键, 库里的文件, 本机路径)`：文件拖到了哪一格上（「导进那一格」）。

拖放的几条（计划第五节「FolderTree」那一段）：
- `setDragDropOverwriteMode(True)`：放在一格的上下边沿也算放进这一格，不会落到它的上一层（Qt 缺省按边沿判成
  「放在它前面 / 后面」，那就成了放进父文件夹）；`setDropIndicatorShown(True)` 让人看得见放进哪一格；
- 落在哪一格由 `dropMimeData` 的 `parent` 那一格定（Qt 自己按光标算好的）；**「全部」与空白处不收**（「全部」不是
  一个能放东西的地方：那两格不打 `ItemIsDropEnabled`，根节点也去掉）；
- 收三种：本面板的行（`KB_REFS_MIME`，JSON `{"section": 页签键, "refs": [页的编号…]}`，**页签对不上不收**——公司知识的行
  拖不进行业通识那棵树）、本机文件（网址）、资源页的库里的文件（`library_mime.LIBRARY_MIME`）；
- 只回复制（`CopyAction`）：拖到资源管理器之类的地方不会把东西搬走，拖进来的也不会被「移走」。

展开：每点一格、换标签、刷新，面板都整棵重摆；人收起来过的那几格记着、重摆之后照旧收着（2026-11-08 复核：原先每次都全部展开），
新冒出来的照旧展开，选中那一格的上几层一定展开。

宽度：节点名再长也不撑宽页面（知识库这一页最小宽度要塞进工作区下限 600，`tests/test_kb_classify_offscreen.py`
用 0 / 3 / 30 个长名字的文件夹量）——表头只有一列、撑满、名字太长从右边截，横向滚动条不要。

只用 Qt5 也有的接口（Win7 包虽然停在 1.13.0，`packaging/win7` 那层垫片照旧能跑这些用例）。
"""

from __future__ import annotations

import json

from PySide6.QtCore import QByteArray, QMimeData, QPoint, Qt, QTimer, Signal
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTreeWidget, QTreeWidgetItem

from ui.widgets.tips import item_data_tip

#: 本面板的行拖出去的格式：JSON `{"section": "pages" | "industry", "refs": ["db:12", "shipped:x/y", …]}`
KB_REFS_MIME = "application/x-erpf-kb-refs"

#: 一格上记着它的键（全部 / 未分类 / 文件夹编号）
_KEY_ROLE = Qt.ItemDataRole.UserRole + 7
#: 两个程序拼的节点的键（同 `bll/knowledge/classify.ALL_KEY / NONE_KEY`；ui 不 import bll 的判据，这两个字串是约定）
ALL = "all"
NONE = "none"


def make_refs_mime(section: str, refs) -> QMimeData | None:
    """本面板的行拖出去时那一份 mime；一页都没有回 None（调用方据此不起拖）。"""
    picked = [str(r) for r in refs or () if str(r or "").strip()]
    if not picked:
        return None
    mime = QMimeData()
    body = json.dumps({"section": str(section or ""), "refs": picked}, ensure_ascii=False)
    mime.setData(KB_REFS_MIME, QByteArray(body.encode("utf-8")))
    return mime


def refs_in(mime) -> tuple[str, list[str]]:
    """拆出 (页签键, 页的编号)。不是这个格式、内容坏了回 ("", [])。"""
    try:
        if mime is None or not mime.hasFormat(KB_REFS_MIME):
            return "", []
        raw = mime.data(KB_REFS_MIME)
        data = raw.data() if hasattr(raw, "data") else bytes(raw)
        got = json.loads(bytes(data).decode("utf-8"))
    except (AttributeError, TypeError, ValueError, RuntimeError):
        return "", []
    if not isinstance(got, dict):
        return "", []
    refs = got.get("refs")
    if not isinstance(refs, list):
        return "", []
    return str(got.get("section") or ""), [str(r) for r in refs if str(r or "").strip()]


class FolderTree(QTreeWidget):
    """文件夹树（见文件头）。`section` 是这棵树所在的页签键（拖进来的行要同一个页签才收）。"""

    picked = Signal(str)
    menu_requested = Signal(str, QPoint)
    rows_dropped = Signal(str, list)
    files_dropped = Signal(str, list, list)

    def __init__(self, section: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("knowledgeFolderTree")
        self._section = str(section or "")
        self.setColumnCount(1)
        self.setHeaderHidden(True)
        self.setRootIsDecorated(True)
        self.setIndentation(14)
        self.setUniformRowHeights(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        head = self.header()
        head.setStretchLastSection(True)
        head.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        # 收拖放：只收，不往外拖（树上的格子拖不动）；放在边沿也算放进这一格（见文件头）
        self.setDragEnabled(False)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly)
        self.setDragDropOverwriteMode(True)
        self.setDropIndicatorShown(True)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)
        root = self.invisibleRootItem()
        root.setFlags(root.flags() & ~Qt.ItemFlag.ItemIsDropEnabled)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_menu)
        self.currentItemChanged.connect(self._on_current)
        #: 摆树时不发 `picked`（只有人点才算）
        self._filling = False
        #: 人收起来的那几格的键：每点一格、换标签、刷新都整棵重摆，重摆之后照这一份收回去（2026-11-08 复核：原先每次
        #: 都全部展开，人收起来的文件夹点一下别处就又弹开了）；新冒出来的文件夹照旧展开
        self._collapsed: set[str] = set()
        self.itemCollapsed.connect(self._on_collapsed)
        self.itemExpanded.connect(self._on_expanded)

    # ------------------------------------------------------------ 摆

    def set_nodes(self, nodes, current: str = ALL) -> None:
        """照 `classify.nodes` 交回的节点摆树（`node.key / name / count / parent / path`），选中 `current` 那一格
        （没有就选「全部」）。展开：人收起来过的那几格照旧收着，别的（含新冒出来的）都展开；选中的那一格的上几层一定展开
        （AI 带着文件夹进来时得看得见选中的是哪一格）。摆的时候不发 `picked`。"""
        self._filling = True
        try:
            self.clear()
            # 清完再把根节点的「收东西」关掉一次（空白处不收；只为保险，不依赖 clear() 留不留着根节点的旗）
            root = self.invisibleRootItem()
            root.setFlags(root.flags() & ~Qt.ItemFlag.ItemIsDropEnabled)
            items: dict[str, QTreeWidgetItem] = {}
            for node in nodes or ():
                key = str(getattr(node, "key", "") or "")
                if not key:
                    continue
                parent = items.get(str(getattr(node, "parent", "") or ""))
                item = QTreeWidgetItem(parent) if parent is not None else QTreeWidgetItem(self)
                item.setText(0, f"{getattr(node, 'name', '')}（{int(getattr(node, 'count', 0) or 0)}）")
                item.setData(0, _KEY_ROLE, key)
                flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                if key != ALL:
                    flags |= Qt.ItemFlag.ItemIsDropEnabled          # 「全部」不收东西（见文件头）
                item.setFlags(flags)
                path = str(getattr(node, "path", "") or "")
                if key not in (ALL, NONE) and path:
                    item_data_tip(item, path, 0)                   # 名字被截短时，悬停看全路径（数据）
                items[key] = item
            self.expandAll()
            want = items.get(str(current or ALL)) or items.get(ALL)
            up = want.parent() if want is not None else None
            while up is not None:                                   # 选中那一格的上几层展开、不再算收起来的
                self._collapsed.discard(self._key_of(up))
                up = up.parent()
            # 这一回没摆出来的（删了、两张表一时读不出、树上只有「全部」）照旧记着：读得出了照旧收着（文件夹编号不复用）
            for key in self._collapsed:
                if key in items:
                    items[key].setExpanded(False)
            if want is not None:
                self.setCurrentItem(want)
        finally:
            self._filling = False

    def _on_collapsed(self, item) -> None:
        if not self._filling:
            self._collapsed.add(self._key_of(item))

    def _on_expanded(self, item) -> None:
        if not self._filling:
            self._collapsed.discard(self._key_of(item))

    def current_key(self) -> str:
        """现在选中的那一格的键；一格都没有当「全部」。"""
        item = self.currentItem()
        return str(item.data(0, _KEY_ROLE) or ALL) if item is not None else ALL

    def key_rect(self, key: str):
        """这一格在视区里的位置（右键菜单从键盘弹出时摆在它下面）；不在树上回 None。"""
        item = self._item_of(key)
        return self.visualItemRect(item) if item is not None else None

    def _item_of(self, key: str):
        want = str(key or "")
        stack = [self.topLevelItem(i) for i in range(self.topLevelItemCount())]
        while stack:
            item = stack.pop()
            if str(item.data(0, _KEY_ROLE) or "") == want:
                return item
            stack.extend(item.child(i) for i in range(item.childCount()))
        return None

    def _key_of(self, item) -> str:
        return str(item.data(0, _KEY_ROLE) or "") if item is not None else ""

    # ------------------------------------------------------------ 点、右键

    def _on_current(self, current, _previous) -> None:
        if self._filling or current is None:
            return
        self.picked.emit(self._key_of(current))

    def _on_menu(self, pos) -> None:
        item = self.itemAt(pos)
        key = self._key_of(item) or ALL                        # 空白处算「全部」
        self.menu_requested.emit(key, self.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------ 拖进来

    def mimeTypes(self) -> list[str]:  # noqa: N802 - Qt 的名字
        from ui.widgets.library_mime import LIBRARY_MIME

        return [KB_REFS_MIME, LIBRARY_MIME, "text/uri-list"]

    def supportedDropActions(self):  # noqa: N802
        return Qt.DropAction.CopyAction

    def _acceptable(self, mime) -> bool:
        """这一份能不能放进来：本面板同一个页签的行、本机文件、库里的文件。"""
        if mime is None:
            return False
        if mime.hasFormat(KB_REFS_MIME):
            section, refs = refs_in(mime)
            return bool(refs) and section == self._section
        from ui.widgets.library_mime import carries_library_files

        if carries_library_files(mime):
            return True
        return any(u.isLocalFile() and u.toLocalFile() for u in mime.urls()) if mime.hasUrls() else False

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if not self._acceptable(event.mimeData()):
            event.ignore()
            return
        event.setDropAction(Qt.DropAction.CopyAction)
        super().dragEnterEvent(event)
        if event.isAccepted():
            event.setDropAction(Qt.DropAction.CopyAction)

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if not self._acceptable(event.mimeData()):
            event.ignore()
            return
        event.setDropAction(Qt.DropAction.CopyAction)
        super().dragMoveEvent(event)
        if event.isAccepted():
            event.setDropAction(Qt.DropAction.CopyAction)

    def dropEvent(self, event) -> None:  # noqa: N802
        """放下去：照 Qt 的那一套算落在哪一格（`dropMimeData`），**收下了也只回复制**——Qt 缺省按「建议的动作」接，
        从资源管理器拖来的文件建议的常是「移动」，回了移动，资源管理器就会把原文件删掉。"""
        if not self._acceptable(event.mimeData()):
            event.ignore()
            return
        event.setDropAction(Qt.DropAction.CopyAction)
        super().dropEvent(event)
        if event.isAccepted():
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()

    def dropMimeData(self, parent, index, data, action) -> bool:  # noqa: N802, ARG002 - Qt 的签名
        """落在哪一格：`parent` 就是那一格（放在边沿也是它，见文件头）。「全部」与空白处（`parent` 是 None）不收。
        收下了排到下一轮再发信号——拖的那一边（本面板的表）还在 `QDrag.exec` 里等这一下做完。"""
        key = self._key_of(parent)
        if not key or key == ALL or not self._acceptable(data):
            return False
        if data.hasFormat(KB_REFS_MIME):
            _section, refs = refs_in(data)
            QTimer.singleShot(0, lambda k=key, r=list(refs): self.rows_dropped.emit(k, r))
            return True
        from ui.widgets.paste_files import files_in

        rows, paths = files_in(data)
        if not rows and not paths:
            return False
        QTimer.singleShot(0, lambda k=key, a=list(rows), b=list(paths): self.files_dropped.emit(k, a, b))
        return True
