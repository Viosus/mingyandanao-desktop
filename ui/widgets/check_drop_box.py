"""核对框：一个能拖文件进来、也能点开选文件的框（2026-09-11 用户改核对页逻辑）。

用户原话：「去掉跑核对按键，把文件拖进核对框1、核对框2进行自动核对，点击核对框可以
打开当前订单文件夹或者选择一个订单文件夹，以选择其中文件」。

本组件只管三件事，业务一件不碰（铁律 9）：
1. 收文件——拖进来的、页面塞进来的，文件夹在 `bll.check.from_files.expand_paths`
   里摊平成文件清单（口径与客户资料源扫描同一份）；
2. 报状态——框里装着什么、每份文件读出了什么或**为什么没读**，逐行如实列出；
3. 发信号——`changed`（框里的文件变了，页面据此自动重跑核对）、`clicked`
   （人点了这个框，页面据此弹「从哪儿选文件」的菜单）。

**放进去之后还能拿出来（2026-09-27 用户拍板）**：原话「起码要有鼠标放上去以后会出现红×，
可以删掉，或者说往外拖到一个区域的时候就可以删除（长按住文件进行移动的时候会唤出一片淡红
区域在屏幕上下，把文件拖进去就可以丢掉）」。在此之前文件一进框就只剩一个名字，要拿掉一份
只能清空整个框再放一遍。现在框里的每一份是一行控件（`_FileRow`，`setItemWidget` 挂在
清单上）：鼠标放上去右边露出一枚**画出来的**叉（`line_icons.IconButton("close")`，
不是打一个 × 字符——铁律 5 禁的是文字里的象形字符，界面元素走 QPainter，同转圈与箭头那条），
点它 → `remove_path`；按住一行拖出去 → `_start_drag`：mime 里除了系统级的文件 URL，还带一条
本应用自己的格式 `BOX_MIME`（路径），`discard_zones.DiscardZones` 那两条淡红带子与别的框只认它。
拖进带子或别的框回 `MoveAction`，本框才把它拿掉；拖到资源管理器 / 微信是 `CopyAction`，
原件留在框里（系统拖放只能递交本机路径，同 `file_drag_table` 那条）。**拖回本框是空操作**。

**`set_result` 收的是 (路径, 说明)、不再是 (文件名, 说明)**：名字由框自己按 `display_name`
翻——云端取回的文件本机叫 <sha256>.xlsx，原先核对跑完那一下页面传的是 `BoxFile.name`
（= 文件名），登记的原名就被冲回哈希名了；路径进来、名字这边翻，只此一处。

文字纯文字、无 emoji（铁律 5）；行上那枚叉是 QPainter 画的界面元素（2026-09-15 拍板「只放行界面元素」，
2026-09-27 起 `_FileRow` 用 `IconButton("close")`）。拖放高亮靠 `dragOver` 属性 + qss
（2026-09-15 加强：2px 描边 + 换底 + 标题变色，原先只换 1px 边框，两个框并排时看不出）。
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QMimeData, QPoint, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.styles.loader import mark_card, refresh_style_tree
from ui.widgets.discard_zones import BOX_MIME, DiscardZones, box_file_path, carries_box_file
from ui.widgets.line_icons import IconButton

_EMPTY_HINT = ("把料单、合同、任务单、图纸拖到这里\n"
               "或者点一下这个框，从这一单的文件里选（含云端）")

#: mime 里顺带写一条「是哪个框拖出来的」（值是 `_drag_key()`）：拖回自己这个框要认得出来是
#: 空操作。`QDropEvent.source()` 在真拖放里给得出源控件，但离屏用例合成的事件里是 None，
#: 两处都认、判据只在 `_is_own_drag` 一处。
_SOURCE_MIME = "application/x-erpf-boxfile-source"

_PATH_ROLE = Qt.ItemDataRole.UserRole


def _same_path(a: str, b: str) -> bool:
    """两条路径是不是同一份文件（不分大小写、正反斜杠一视同仁——同 `add_paths` 的去重口径）。"""
    return str(Path(str(a))).lower() == str(Path(str(b))).lower()


def _local_pos(event) -> QPoint:
    """鼠标事件的本地坐标：Qt6 是 `position()`，Win7 那套 PySide2 只有 `pos()`。"""
    fn = getattr(event, "position", None)
    if callable(fn):
        return fn().toPoint()
    return event.pos()


class _FileRow(QFrame):
    """框里的一份文件：名字（折行）+ 读出了什么 / 为什么没读 + 悬停才露出来的那枚叉。

    三个信号：`remove_requested(path)`（点了叉）、`drag_started(path)`（按住拖出了起拖距离）、
    `clicked()`（在行上普通地点了一下、没拖——框把它接成自己的 `clicked`，点一行照旧弹菜单）。
    """

    remove_requested = Signal(str)
    drag_started = Signal(str)
    clicked = Signal()

    def __init__(self, path: str, name: str, note: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.path = str(path)
        self.name = str(name or Path(path).name)
        self.note = str(note or "")
        self._press: QPoint | None = None
        #: 这一次按下之后起过拖没有：起过拖的那次松手不算「点了一下」。真拖放里 Qt 根本不会把
        #: 松手交回来，但离屏合成的事件会——不记这一格，松手会从 QFrame 冒泡到清单的 viewport，
        #: 框的事件过滤器就把它当成点了框（实测撞到）
        self._dragged = False
        self.setObjectName("checkDropRow")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        row = QHBoxLayout(self)
        row.setContentsMargins(T.px(4), T.px(3), T.px(2), T.px(3))
        row.setSpacing(T.px(4))
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(T.px(1))
        self._name = QLabel(self.name)
        self._name.setObjectName("checkDropRowName")
        self._name.setWordWrap(True)
        self._name.setToolTip(self.note or self.name)
        col.addWidget(self._name)
        self._note = QLabel(self.note)
        self._note.setObjectName("checkDropRowNote")
        self._note.setWordWrap(True)
        self._note.setVisible(bool(self.note))
        col.addWidget(self._note)
        row.addLayout(col, 1)

        self._close = IconButton("close", f"把「{self.name}」从这个框里拿掉",
                                 size=T.px(20), icon_size=T.px(10))
        self._close.setObjectName("checkDropRowClose")
        # 藏着也占位：露出来那一刻文字不往左跳
        policy = self._close.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self._close.setSizePolicy(policy)
        self._close.clicked.connect(self._on_close)
        self._close.hide()
        row.addWidget(self._close, 0, Qt.AlignmentFlag.AlignTop)
        # 按下的波纹：行是放文件时现建的，页面那一遍 `wire_button_cursors` 早跑过了，自己接
        from ui.widgets import press_feedback

        press_feedback.attach(self)

    # ---------------------------------------------------------------- 对外

    def close_button(self) -> IconButton:
        return self._close

    # ---------------------------------------------------------------- 悬停

    def show_path_in_tip(self) -> None:
        """名字和框里另一份撞了：悬停时带上路径，人才分得出是哪一份。"""
        self._name.setToolTip(f"{self.note or self.name}\n{self.path}")

    def enterEvent(self, event) -> None:  # noqa: N802
        self._close.show()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._close.hide()
        super().leaveEvent(event)

    # ---------------------------------------------------------------- 点 / 拖

    def _on_close(self) -> None:
        self.remove_requested.emit(self.path)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = _local_pos(event)
            self._dragged = False
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._press is None:
            super().mouseMoveEvent(event)
            return
        if (_local_pos(event) - self._press).manhattanLength() < QApplication.startDragDistance():
            return
        # 拖起来了：之后的松手落在拖放那一层，不再算「点了一下」
        self._press = None
        self._dragged = True
        self.drag_started.emit(self.path)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            pressed_here = self._press is not None
            dragged = self._dragged
            self._press = None
            self._dragged = False
            event.accept()              # 左键松手到此为止，不往清单的 viewport 冒（那边会当成点了框）
            if pressed_here and not dragged:
                self.clicked.emit()
            return
        super().mouseReleaseEvent(event)


class CheckDropBox(QFrame):
    """一个核对框。"""

    #: 框里的文件变了（拖进来、选进来、拿掉一份、清空）——页面收到就重跑核对
    changed = Signal()
    #: 人点了这个框——页面收到就弹「从哪儿选文件」的菜单
    clicked = Signal()

    def __init__(self, title: str, parent: QWidget | None = None, *,
                 empty_hint: str = "", single: bool = False) -> None:
        """`empty_hint` / `single` 是 2026-09-15 给格式页加的两个可选项，缺省行为与核对页逐字不变。

        `single=True` = 这个框只装一份（再拖一份就换掉前一份）。格式页要的是这个：
        转格式的整条链从头到尾只认一份源文件（`_source_path`），框里摆两份却只转一份，
        是「界面说的和实际做的不一样」——那比只装一份难用得多。
        """
        super().__init__(parent)
        self._single = bool(single)
        #: 路径 → 给人看的名字。云端取回的文件在缓存里叫 <sha256>.xlsx（内容寻址），
        #: 框里要显示它在库里登记的原名，不然人看到的是一串哈希（2026-09-15 实测踩到）
        self._names: dict[str, str] = {}
        self.setObjectName("checkDropBox")
        mark_card(self)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(T.px(260))
        self._paths: list[str] = []

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(12), T.px(10), T.px(12), T.px(10))
        col.setSpacing(T.px(4))

        #: 框的名字本身（「核对框 1」）。`title()` 恒回它——页面拿它当框的标识
        #: （`describe_boxes`、跨框发现的 where、`_on_box_checked` 里按 label 找框），
        #: 标题标签上显示的是它加上角色词（见 `_render_title`），两者不能混。
        self._title_text = title
        # 这一框是干嘛的（2026-09-20 用户：「核对框 1 应该是正确的文件，核对框 2 才是
        # 需要核对的文件，这个逻辑要和用户理清楚，可以在框里的描述里简短说一下」）。
        # **这不是新规矩，是把已经在跑的规矩说出来**：`cross_box._piece_diff` 里
        # `expected` 取的是前一个框、`actual` 与 `spot`（双击打开的那一份）取的是后一个框
        # ——「框 1 当范本、错误记在框 2 上」2026-09-16 就落了代码，只是界面上一个字没写，
        # 人只能靠猜。原先是标题下面单独一行整句；2026-09-25 用户拍板「备注式的叙述全砍」，
        # 改成折进标题——「核对框 1 · 范本」，整句留在标题的 tooltip 里。
        # 空串 = 标题只有名字（格式页那两个框没有范本/被查之分）。
        self._role_text = ""
        self._title = QLabel(title)
        self._title.setObjectName("checkDropTitle")
        col.addWidget(self._title)

        self._state = QLabel("空的")
        self._state.setObjectName("checkDropState")
        self._state.setWordWrap(True)
        col.addWidget(self._state)

        #: 空框里那句「把文件拖到这里…」准不准摆出来（2026-09-27 #16：眼睛的整理小窗只留功能、
        #: 不留说明文字，那句话挪进框的悬停提示）。False 时不管框空不空这一行都藏着；
        #: `_place_hint` 是唯一改它显隐的地方。
        self._hint_allowed = True
        #: 藏那句话之前框的悬停提示原文——放回来时要原样恢复，不是清空
        self._tip_before_hint_hidden = ""
        self._hint = QLabel(empty_hint or _EMPTY_HINT)
        self._hint.setObjectName("checkDropHint")
        self._hint.setWordWrap(True)
        col.addWidget(self._hint)

        self._list = QListWidget()
        self._list.setObjectName("checkDropList")
        self._list.setWordWrap(True)
        self._list.setFrameShape(QFrame.Shape.NoFrame)
        self._list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        # 竖向 Ignored：文件多了让**列表自己滚**，别把框顶高、顶到被外面那条裁掉
        # （2026-09-11 截图实见：第 3 份文件的「为什么没读」正好被裁在半句上，
        #  而「为什么没读」恰恰是这一栏最要紧的一句）
        self._list.setSizePolicy(QSizePolicy.Policy.Expanding,
                                 QSizePolicy.Policy.Ignored)
        # 列表自己不收拖放（dragDropMode 默认 NoDragDrop）——Qt 会把拖放事件交给父级，
        # 也就是本框；点在清单空白处则靠 viewport 的事件过滤器转成 clicked
        #（点在某一行上由那一行自己发 clicked，见 `_FileRow`）。
        self._list.viewport().installEventFilter(self)
        self._list.hide()
        col.addWidget(self._list, stretch=1)

        self._set_drag_over(False)

    # ------------------------------------------------------------ 对外

    def paths(self) -> list[str]:
        return list(self._paths)

    def set_hint_visible(self, on: bool) -> None:
        """空框里那句「把文件拖到这里…」摆不摆出来（2026-09-27 #16）。

        眼睛的整理小窗只留功能、不留说明文字：那句话在小窗里藏起来，**但话本身不丢**
        ——藏着的时候接在框的悬停提示前面（鼠标停上去就有），放回来时悬停提示恢复成
        藏之前那一份原文。框空不空由 `_place_hint` 另判：`on=False` 时不管空不空都不摆。
        同一个值调两次是空操作。
        """
        on = bool(on)
        if on == self._hint_allowed:
            return
        self._hint_allowed = on
        if not on:
            self._tip_before_hint_hidden = self.toolTip()
            sentence = self._hint.text().strip()
            base = self._tip_before_hint_hidden.strip()
            self.setToolTip("\n\n".join(t for t in (sentence, base) if t))
        else:
            self.setToolTip(self._tip_before_hint_hidden)
            self._tip_before_hint_hidden = ""
        self._place_hint(not self._paths)

    def hint_visible(self) -> bool:
        """那句空框提示现在允不允许摆出来（不是此刻画没画——框里有文件时它本来就藏着）。"""
        return self._hint_allowed

    def _place_hint(self, show_when_empty: bool) -> None:
        """空框提示的显隐**只此一处**：框空着才有得摆，而且得是 `set_hint_visible` 没禁掉。"""
        self._hint.setVisible(bool(show_when_empty) and self._hint_allowed)

    def display_name(self, path: str) -> str:
        """这份文件给人看的名字：登记过原名的用原名，否则用文件名。

        先按原样查，查不到再按「同一份文件的另一种写法」查（正反斜杠、大小写）：登记原名的
        调用方给的是它手上那条路径，框里存的是 `expand_paths` 归一过的那条，两者不一定逐字相同。
        """
        name = self._names.get(path)
        if not name:
            name = next((n for p, n in self._names.items() if _same_path(p, path)), "")
        return name or Path(path).name

    def add_paths(self, paths, *, names: dict | None = None) -> tuple[int, str]:
        """把这些路径加进框里。返回 (新增了几份, 中文说明)。文件夹会摊平成里面的单据。

        `names`：路径 → 原名（可选）。从云端取回的文件本机叫哈希名，调用方把库里的原名带过来。
        """
        from bll.check.from_files import expand_paths

        files, note = expand_paths(paths)
        if self._single and files:
            # 只装一份：换掉前一份，而不是往上堆。不走 clear_files（那会多发一次 changed，
            # 页面就会先按「空的」重刷一遍，界面闪一下）
            self._paths = []
            self._names = {}
            self._list.clear()
        for p, n in (names or {}).items():
            if n:
                self._names[str(p)] = str(n)
        known = {p.lower() for p in self._paths}
        added: list[str] = []
        for p in files:
            if p.lower() in known:
                continue                  # 同一份文件拖两次只算一次
            known.add(p.lower())
            added.append(p)
        if self._single and len(added) > 1:
            dropped = len(added) - 1
            added = added[-1:]
            note = ((note + " ") if note else "") + f"这个框一次只转一份，用最后那份；另外 {dropped} 份没收。"
        if not added:
            said = "这些文件框里已经有了。" if files else (note or "没有可以核对的文件。")
            return 0, said
        self._paths.extend(added)
        self._show_pending()
        self.changed.emit()
        said = f"「{self._title_text}」收进 {len(added)} 份文件。"
        return len(added), (f"{said}{note}" if note else said)

    def remove_path(self, path: str) -> tuple[bool, str]:
        """把一份文件从框里拿掉。返回 (拿掉了没有, 中文说明)。

        拿掉最后一份之后框的样子与 `clear_files` 一样（提示回来、状态「空的」），
        `changed` 无论如何**只发一次**。找不到这份就如实说，不发信号。
        """
        found = next((p for p in self._paths if _same_path(p, path)), None)
        if found is None:
            return False, "这个框里没有这份文件。"
        name = self.display_name(found)
        self._paths = [p for p in self._paths if p != found]
        self._names.pop(found, None)
        self._take_row(found)
        if not self._paths:
            self._show_empty()
        else:
            self._show_pending()
        self.changed.emit()
        return True, f"已把「{name}」从「{self._title_text}」里拿掉。"

    def clear_files(self) -> None:
        if not self._paths:
            return
        self._paths = []
        self._names = {}
        self._show_empty()
        self.changed.emit()

    def set_title(self, text: str) -> None:
        self._title_text = str(text or "")
        self._render_title()

    def title(self) -> str:
        """框的名字（「核对框 1」），不带角色词——它是页面里这一框的标识。"""
        return self._title_text

    def set_role(self, text: str) -> None:
        """这一框在核对里是什么角色（范本 / 被查）。

        整句（「范本：放你确认没问题的那一份」）由页面给；标题上只摆第一个全角冒号
        之前那个词，整句进标题的 tooltip。空串 = 标题只有名字。
        """
        self._role_text = str(text or "")
        self._render_title()

    def role(self) -> str:
        """页面给的那整句角色说明（空串 = 没有角色）。"""
        return self._role_text

    @staticmethod
    def role_word(text: str) -> str:
        """整句角色说明里摆到标题上的那个词：第一个「：」之前的部分。"""
        return str(text or "").split("：", 1)[0].strip()

    def _render_title(self) -> None:
        word = self.role_word(self._role_text)
        self._title.setText(f"{self._title_text} · {word}" if word else self._title_text)
        self._title.setToolTip(self._role_text)

    def show_reading(self) -> None:
        """正在读这一框的文件（读一份 380 页的任务单要几秒，别让框看着像没反应）。"""
        if self._paths:
            self._state.setText(f"{len(self._paths)} 份文件，正在读…")

    def set_result(self, state_text: str, entries: list[tuple[str, str]]) -> None:
        """读完之后的样子。`entries` 是 (路径, 读出了什么/为什么没读)——名字由 `display_name` 翻。"""
        self._state.setText(state_text or "空的")
        self._list.clear()
        for path, note in entries:
            path = str(path)
            item = QListWidgetItem()
            item.setData(_PATH_ROLE, path)
            self._list.addItem(item)
            row = _FileRow(path, self.display_name(path), note or "")
            row.remove_requested.connect(self._on_row_remove)
            row.drag_started.connect(self._start_drag)
            row.clicked.connect(self.clicked)
            self._list.setItemWidget(item, row)
        # 两份不同目录下的同名文件在清单上长得一模一样（复核实跑）：名字撞了的那几行，悬停带上路径
        rows = self.rows()
        names = [r.name for r in rows]
        for r in rows:
            if names.count(r.name) > 1:
                r.show_path_in_tip()
        self._relayout_rows()
        self._list.setVisible(bool(entries))
        self._place_hint(not entries)

    def rows(self) -> list[_FileRow]:
        """清单上此刻的那几行控件（按显示顺序）。"""
        out: list[_FileRow] = []
        for i in range(self._list.count()):
            w = self._list.itemWidget(self._list.item(i))
            if isinstance(w, _FileRow):
                out.append(w)
        return out

    def row_for(self, path: str) -> _FileRow | None:
        for row in self.rows():
            if _same_path(row.path, path):
                return row
        return None

    # ------------------------------------------------------------ 拖出去

    def drag_mime(self, path: str) -> QMimeData:
        """按住一行拖起来时递出去的 mime：系统级的文件 URL + 文件名文本 + 本应用自己那一条。"""
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(path))])
        mime.setText(self.display_name(path))
        mime.setData(BOX_MIME, str(path).encode("utf-8"))
        mime.setData(_SOURCE_MIME, self._drag_key().encode("utf-8"))
        return mime

    def _drag_key(self) -> str:
        return str(id(self))

    def _is_own_drag(self, event) -> bool:
        """这次拖放是不是从本框拖出去、又拖回本框的。"""
        try:
            if event.source() is self:
                return True
        except (AttributeError, RuntimeError):
            pass
        mime = event.mimeData()
        try:
            raw = mime.data(_SOURCE_MIME)
            data = raw.data() if hasattr(raw, "data") else bytes(raw)
            return bytes(data).decode("utf-8", errors="replace") == self._drag_key()
        except (AttributeError, TypeError, RuntimeError):
            return False

    def _start_drag(self, path: str) -> None:
        """按住一行拖出了起拖距离。阻塞到松手；带子与别的框回 Move 才拿掉，资源管理器回 Copy 留着。"""
        if not any(_same_path(p, path) for p in self._paths):
            return
        drag = QDrag(self)
        drag.setMimeData(self.drag_mime(path))
        row = self.row_for(path)
        if row is not None:
            try:
                drag.setPixmap(row.grab())
            except (AttributeError, RuntimeError):
                pass
        zones = DiscardZones.instance()
        zones.show_for(self)
        try:
            result = drag.exec(Qt.DropAction.MoveAction | Qt.DropAction.CopyAction,
                               Qt.DropAction.CopyAction)
        finally:
            zones.hide_all()
        self._after_drag(path, result)

    def _after_drag(self, path: str, result) -> None:
        """拖放结束：对方回了 Move 才把这一份拿掉（判据只在这里）。"""
        if result == Qt.DropAction.MoveAction:
            self.remove_path(path)

    # ------------------------------------------------------------ 交互

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        """点在文件清单的空白处也算点这个框；清单宽度变了，行高跟着重算（名字会折行）。"""
        if obj is self._list.viewport():
            et = event.type()
            if et == QEvent.Type.MouseButtonRelease:
                self.clicked.emit()
                return True
            if et == QEvent.Type.Resize:
                self._relayout_rows()
        return super().eventFilter(obj, event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        mime = event.mimeData()
        if carries_box_file(mime) and self._is_own_drag(event):
            event.ignore()              # 拖回自己这个框：不亮、不收
            return
        if mime.hasUrls():
            event.acceptProposedAction()
            self._set_drag_over(True)

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        # 这里也置一次位：拖着在两个框之间来回移动时，离开 A 会触发 A 的
        # dragLeaveEvent，而 B 只在**首次**进入时收到 dragEnterEvent——
        # 从 B 移回 A 再移回 B，B 的高亮就不再亮了。
        mime = event.mimeData()
        if carries_box_file(mime) and self._is_own_drag(event):
            event.ignore()
            return
        if mime.hasUrls():
            event.acceptProposedAction()
            self._set_drag_over(True)

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self._set_drag_over(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802
        self._set_drag_over(False)
        mime = event.mimeData()
        if carries_box_file(mime):
            if self._is_own_drag(event):
                event.ignore()          # 从本框拖出去又放回本框：什么都不做
                return
            # 从别的框拖过来：收下并回 Move，那边收到 Move 才把它拿掉——文件是「搬」过来的
            paths = [u.toLocalFile() for u in mime.urls() if u.isLocalFile()] or \
                    [box_file_path(mime)]
            paths = [p for p in paths if p]
            if not paths:
                event.ignore()
                return
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
            self.add_paths(paths)
            return
        paths = [u.toLocalFile() for u in mime.urls() if u.isLocalFile()]
        if not paths:
            return
        event.acceptProposedAction()
        self.add_paths(paths)

    # ------------------------------------------------------------ 内部

    def _set_drag_over(self, on: bool) -> None:
        if self.property("dragOver") == ("true" if on else "false"):
            return                      # dragMoveEvent 每动一像素来一次，别白刷样式
        self.setProperty("dragOver", "true" if on else "false")
        # **必须刷整棵树**：标题与提示文字的高亮写成 `[dragOver=true] #checkDropTitle`
        # 这种后代选择器，Qt 不会因为祖先的动态属性变了就重算后代（见 loader 注释）。
        refresh_style_tree(self)

    def _on_row_remove(self, path: str) -> None:
        ok, said = self.remove_path(path)
        if not ok:
            # 这一行代表的文件已经不在 `_paths` 里了（跑核对的那几秒里被拿掉、结果又把它摆了回来
            # 那一类）：把这行「幽灵」拿掉、状态按此刻真有的文件说——别让 × 点了没反应
            print(f"[check_drop_box] {said}（{path}）", file=sys.stderr, flush=True)
            self._take_row(path)
            self._state.setText(f"{len(self._paths)} 份文件" if self._paths else "空的")
            self._list.setVisible(bool(self._paths))
            self._place_hint(not self._paths)

    def _take_row(self, path: str) -> None:
        """把清单上代表这一份的那一行拿掉（清单自己会把行控件删掉）。"""
        for i in range(self._list.count() - 1, -1, -1):
            item = self._list.item(i)
            if item is not None and _same_path(str(item.data(_PATH_ROLE) or ""), path):
                self._list.takeItem(i)

    def _show_empty(self) -> None:
        self._list.clear()
        self._list.hide()
        self._place_hint(True)
        self._state.setText("空的")

    def _show_pending(self) -> None:
        """还没读之前先把文件名摆出来——拖完一片空白，人会以为没收到。"""
        self.set_result(f"{len(self._paths)} 份文件，正在读…",
                        [(p, "") for p in self._paths])

    def _relayout_rows(self) -> None:
        """按清单此刻的宽度给每一行定高：名字会折行，`setItemWidget` 的行不会自己按宽度算高。"""
        width = self._list.viewport().width()
        for i in range(self._list.count()):
            item = self._list.item(i)
            row = self._list.itemWidget(item)
            if row is None:
                continue
            hint = row.sizeHint()
            h = hint.height()
            if width > 0 and row.hasHeightForWidth():
                h = max(row.heightForWidth(width), row.minimumSizeHint().height())
            item.setSizeHint(QSize(max(0, width), h))
