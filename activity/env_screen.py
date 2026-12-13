"""各页「此刻屏幕上写着什么」的公共件（2026-12-12 用户第 8 条：「明言AI 不知道用户在哪一页、在做什么，
起码要读得到另外半边屏幕上的任务」）。

定位：每一页的 `PageActivity.env_screen()` 交两样给壳层（`MainWindow.agent_env` → `bll/agent/env.py`）：
- `lines`：几行摘要，每一轮都摆进【应用此刻的样子】（上限 `agent.screen.page_lines` 行，壳层收）；
- `detail`：这一页看得见的全部字，只在模型调 `screen_read` 时才交（上限 `agent.screen.detail_chars`）。

口径（每一页的覆盖都守这几条）
----------------------------
- **只摘看得见的**：控件要 `isVisibleTo(页面)`（页签里没选中的那一页、收起来的那一块、藏着的不算）。
- **界面线程上、不连库、不问模型**：只读控件上已经摆着的字与页面自己记着的东西。
- **口令框一个字不取**（`QLineEdit` 的 echoMode 不是 Normal 的整格跳过）。
- 设置、权限管理、关于这几页只交组名，不交格子里的值（覆盖在各页上）；报价页没有看价权限只交段名（覆盖在报价页上）。
- 走控件树有个数上限（`_MAX_WIDGETS`），表格只取前几行（`_MAX_ROWS`），一页拼得再大也是有界的。

这里只有通用的走法：`walk(页面)` 照阅读先后（上到下、左到右）摘字；`text_of` 一个控件上的字；`rows` 一张表 / 列表 / 树
看得见的行；`pack` 收成交给壳层的那一份。表格先摆**选中的那一格 / 那几行**（`picked`），再从**视口最上面那一行**往下摘
（`first_shown_row`）——人滚到第 40 行、点了一格问「这一格」，模型看得到的是那一格与眼前那几行，不是第 1～3 行（复核 2026-12-12）。
"""

from __future__ import annotations

import html
import re

from PySide6.QtCore import QModelIndex, QPoint, Qt
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QCheckBox, QComboBox, QLabel, QLineEdit,
                               QPlainTextEdit, QRadioButton, QTableView, QTabBar, QTextEdit, QTreeView, QWidget)

#: 一页最多看几个控件（再多的不看：一页拼得再大也有界）
_MAX_WIDGETS = 900
#: 一张表 / 列表最多取几行（给 `screen_read` 的那一份）
_MAX_ROWS = 60
#: 一格最多几个字（多行文本框、长段说明）
_CELL_CHARS = 300
#: 一行里几格之间怎么接
SEP = " · "

_TAG = re.compile(r"<[^>]+>")
_LOOKS_HTML = re.compile(r"<(?:/?[A-Za-z][A-Za-z0-9]*)(?:\s[^>]*)?/?>")


#: 本机的整条路径（盘符开头、或网络路径）：交给模型时只留最后那一截名字（这台电脑上的目录摆在哪儿不是它要知道的）
_LOCAL_PATH = re.compile(r"(?:(?<![A-Za-z0-9])[A-Za-z]:[\\/]|\\\\)[^\s\"'，。；、）)]*")


def _name_only(match) -> str:
    return re.split(r"[\\/]", match.group(0).rstrip("\\/"))[-1]


def flat(text, limit: int = _CELL_CHARS) -> str:
    """并空白、截长：「a  b（换行）c」→「a b c」；本机路径只留最后那一截名字。"""
    out = " ".join(str(text or "").split())
    if ":" in out or "\\\\" in out:
        out = _LOCAL_PATH.sub(_name_only, out)
    return out if len(out) <= limit else out[: max(1, limit - 1)] + "…"


def _plain(text: str) -> str:
    """QLabel 上可能是富文本：去掉标签、换回实体。"""
    if _LOOKS_HTML.search(text):
        text = html.unescape(_TAG.sub(" ", text.replace("<br>", "\n").replace("<br/>", "\n")))
    return text


def shown(widget, page) -> bool:
    """这个控件在 `page` 里看得见没有（`page` 自己藏着不算——壳层只问摆在屏幕上的页）。"""
    if widget is None:
        return False
    try:
        return bool(widget.isVisibleTo(page)) if widget is not page else True
    except RuntimeError:
        return False


def text_of(widget) -> str:
    """一个控件上的字；口令框、空的回空串。"""
    try:
        if isinstance(widget, QLineEdit):
            if widget.echoMode() != QLineEdit.EchoMode.Normal:
                return ""
            return flat(widget.text())
        if isinstance(widget, QLabel):
            return flat(_plain(widget.text() or ""))
        if isinstance(widget, QComboBox):
            return flat(widget.currentText())
        if isinstance(widget, (QPlainTextEdit, QTextEdit)):
            return flat(widget.toPlainText())
        if isinstance(widget, QAbstractButton):
            return flat(widget.text())
    except RuntimeError:
        return ""
    return ""


def labelled(name: str, value) -> str:
    """「名：值」；值是空的回空串。"""
    value = flat(value)
    return f"{name}：{value}" if value else ""


def _cell(model, index) -> str:
    for role in (Qt.ItemDataRole.AccessibleTextRole, Qt.ItemDataRole.DisplayRole):
        try:
            value = model.data(index, role)
        except Exception:  # noqa: BLE001
            value = None
        if value not in (None, ""):
            return flat(value, 120)
    return ""


def _columns(view, model, cols=None) -> list:
    """要摘的那几列：`cols` 圈着的、没藏起来的。"""
    try:
        ncols = model.columnCount()
    except Exception:  # noqa: BLE001
        ncols = 1
    pick = [c for c in range(ncols) if (cols is None or c in cols)]
    if isinstance(view, (QTableView, QTreeView)):
        try:
            pick = [c for c in pick if not view.isColumnHidden(c)]
        except RuntimeError:
            return []
    return pick


def first_shown_row(view) -> int:
    """表 / 列表此刻滚到了哪儿：视口最上面那一行的行号（0 起）。树（行有层级）、认不出的回 0。
    摘要照这一行往下摘（复核 2026-12-12：原先恒从第一行摘，人滚到第 40 行问「这一条」，模型看到的是第 1～3 行）。"""
    if isinstance(view, QTreeView):
        return 0
    try:
        index = view.indexAt(QPoint(2, 2))
    except (RuntimeError, AttributeError):
        return 0
    try:
        if index.isValid() and not index.parent().isValid():
            return int(index.row())
    except RuntimeError:
        return 0
    return 0


def picked(view, limit: int = 3) -> list:
    """此刻选中的是哪一格 / 哪几行（他说「这一格」「这一条」「这个文件」指的就是它）：表格只选了一格时写
    「选中的一格：第 N 行「列名」：值」，选了整行的写「选中：一行的字」，最多 `limit` 行、多的说一共几行。"""
    try:
        model = view.model()
        sel = view.selectionModel()
    except (RuntimeError, AttributeError):
        return []
    if model is None or sel is None:
        return []
    try:
        idxs = [i for i in sel.selectedIndexes() if i.isValid()]
    except Exception:  # noqa: BLE001
        return []
    if not idxs:
        return []
    if len(idxs) == 1 and isinstance(view, QTableView) and \
            view.selectionBehavior() == QAbstractItemView.SelectionBehavior.SelectItems:
        one = idxs[0]
        name = ""
        try:
            name = flat(model.headerData(one.column(), Qt.Orientation.Horizontal, Qt.ItemDataRole.DisplayRole), 40)
        except Exception:  # noqa: BLE001
            name = ""
        where = f"第 {one.row() + 1} 行「{name}」" if name else f"第 {one.row() + 1} 行第 {one.column() + 1} 列"
        return [f"选中的一格：{where}：{_cell(model, one) or '空着'}"]
    pick = _columns(view, model)
    seen: list = []
    for i in sorted(idxs, key=lambda x: (x.parent().row() if x.parent().isValid() else -1, x.row())):
        key = (i.parent().row() if i.parent().isValid() else -1, i.row())
        if key not in seen:
            seen.append(key)
    out: list = []
    for parent_row, row in seen[:limit]:
        parent = QModelIndex()
        for i in idxs:
            if (i.parent().row() if i.parent().isValid() else -1) == parent_row and i.row() == row:
                parent = i.parent()
                break
        line = SEP.join(x for x in (_cell(model, model.index(row, c, parent)) for c in pick) if x)
        if line:
            out.append(f"选中：{line}")
    if len(seen) > limit:
        out.append(f"（一共选中 {len(seen)} 行）")
    return out


def rows(view, limit: int = _MAX_ROWS, cols=None, start: int = 0) -> list:
    """一张表 / 列表 / 树此刻看得见的行（藏着的行与列跳过），一行几格用「 · 」接；树只往下走展开着的。
    `start`：顶层从第几行起（摘要照 `first_shown_row` 从视口里那一行起）。"""
    out: list = []
    try:
        model = view.model()
    except RuntimeError:
        return out
    if model is None:
        return out
    pick = _columns(view, model, cols)

    def hidden(row: int, parent) -> bool:
        try:
            if isinstance(view, QTableView):
                return view.isRowHidden(row)
            if isinstance(view, QTreeView):
                return view.isRowHidden(row, parent)
            is_hidden = getattr(view, "isRowHidden", None)
            return bool(is_hidden(row)) if callable(is_hidden) else False
        except Exception:  # noqa: BLE001
            return False

    def visit(parent, depth: int) -> None:
        try:
            count = model.rowCount(parent)
        except Exception:  # noqa: BLE001
            return
        for r in range(count):
            if len(out) >= limit:
                return
            if depth == 0 and r < start:
                continue
            if hidden(r, parent):
                continue
            cells = [_cell(model, model.index(r, c, parent)) for c in pick]
            line = SEP.join(x for x in cells if x)
            if line:
                out.append("  " * depth + line)
            if isinstance(view, QTreeView):
                first = model.index(r, 0, parent)
                try:
                    if model.hasChildren(first) and view.isExpanded(first):
                        visit(first, depth + 1)
                except Exception:  # noqa: BLE001
                    pass

    visit(QModelIndex(), 0)
    return out


def header_of(view) -> str:
    """一张表的表头（几列的名字）；没有表头回空串。"""
    try:
        model = view.model()
        if model is None or not isinstance(view, (QTableView, QTreeView)):
            return ""
        names = []
        for c in range(model.columnCount()):
            if view.isColumnHidden(c):
                continue
            name = model.headerData(c, Qt.Orientation.Horizontal, Qt.ItemDataRole.DisplayRole)
            if name not in (None, ""):
                names.append(flat(name, 40))
        return SEP.join(names)
    except Exception:  # noqa: BLE001
        return ""


def _reading_order(widgets: list) -> list:
    """同一层的几个控件照阅读先后排：上到下、同一行左到右（差不到半行高算同一行）。"""
    def key(w):
        try:
            g = w.geometry()
            return (g.y() // 12, g.x())
        except RuntimeError:
            return (0, 0)
    return sorted(widgets, key=key)


def walk(page, *, skip=(), max_rows: int = _MAX_ROWS) -> list:
    """照阅读先后摘 `page` 上看得见的字：标签、输入框、下拉、选中的页签与勾选框、表格的表头与前几行。
    `skip`：这几个控件（连同它们底下的）不看——页面覆盖里已经单独摘过、或不该交的那几块。"""
    out: list = []
    seen = [0]
    skipped = {id(w) for w in skip if w is not None}

    def add(text: str) -> None:
        text = flat(text)
        if text and (not out or out[-1] != text):
            out.append(text)

    def visit(widget) -> None:
        if seen[0] >= _MAX_WIDGETS or id(widget) in skipped:
            return
        seen[0] += 1
        if widget is not page and not shown(widget, page):
            return
        if isinstance(widget, QAbstractItemView):
            head = header_of(widget)
            if head:
                add(head)
            # 选中的那一格 / 那几行排在前面（他说「这一格」「这一条」指的就是它），再从视口最上面那一行往下摘
            for line in picked(widget):
                add(line)
            start = first_shown_row(widget)
            if start > 0:
                add(f"（滚到了第 {start + 1} 行，上面还有 {start} 行）")
            for line in rows(widget, max_rows, start=start):
                add(line)
            return
        if isinstance(widget, QTabBar):
            try:
                add(widget.tabText(widget.currentIndex()) + "（选中）")
            except RuntimeError:
                pass
            return
        if isinstance(widget, (QCheckBox, QRadioButton)):
            name = text_of(widget)
            if name:
                add(f"{name}：{'勾上' if widget.isChecked() else '没勾'}")
            return
        if isinstance(widget, QAbstractButton):
            # 按钮只是名字；只摘选中的那种（分段页签、切换键），看得出此刻在哪一格
            try:
                if widget.isCheckable() and widget.isChecked():
                    add(f"「{text_of(widget) or widget.accessibleName()}」（选中）")
            except RuntimeError:
                pass
            return
        if isinstance(widget, QComboBox):
            add(text_of(widget))
            return
        if isinstance(widget, QLineEdit):
            value = text_of(widget)
            if value:
                name = flat(widget.accessibleName() or widget.placeholderText(), 30)
                add(f"{name}：{value}" if name and name != value else value)
            return
        if isinstance(widget, (QPlainTextEdit, QTextEdit)):
            add(text_of(widget))
            return
        if isinstance(widget, QLabel):
            add(text_of(widget))
            return
        try:
            kids = [c for c in widget.children() if isinstance(c, QWidget) and not c.isWindow()]
        except RuntimeError:
            return
        for child in _reading_order(kids):
            visit(child)

    visit(page)
    return out


def pack(lines, detail=None) -> dict:
    """交给壳层的那一份：`lines` 去掉空的；`detail` 不给就是 `lines` 接起来。"""
    kept = [flat(x, 400) for x in (lines or []) if flat(x)]
    if detail is None:
        body = "\n".join(kept)
    elif isinstance(detail, (list, tuple)):
        body = "\n".join(str(x) for x in detail if str(x or "").strip())
    else:
        body = str(detail or "")
    return {"lines": kept, "detail": body}


def default_screen(page) -> dict:
    """没覆盖的页：整页照阅读先后摘，前几行进摘要、全部进 `detail`。页标题那一行不要（页名壳层另给）。"""
    got = walk(page)
    title = flat(getattr(page, "page_title", ""))
    body = [x for x in got if x != title]
    return pack(body[:12], body)


def checked_text(buttons) -> str:
    """一排切换键（分段页签 / 二级导航，`buttons` 是 {key: 按钮} 或按钮的表）里选中的那一颗的名字；没有回空串。"""
    items = buttons.values() if isinstance(buttons, dict) else (buttons or ())
    for btn in items:
        try:
            if btn.isCheckable() and btn.isChecked() and not btn.isHidden():
                return text_of(btn) or flat(btn.accessibleName())
        except RuntimeError:
            continue
    return ""


def names_only(where: str, what: str = "组") -> dict:
    """只交组名的页（设置、权限管理、关于；没有看价权限时的报价页）：格子里的值一个不交（账号、服务器、口令、
    岗位名单、价钱都在里面）。`what`：那一格叫什么（组 / 段）。"""
    line = labelled(f"眼前是这一{what}", where) if where else ""
    return pack([line] if line else [])
