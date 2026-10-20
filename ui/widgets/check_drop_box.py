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

**2026-09-28 铁律 12：空框只有名字和虚线框**。原先空框里那句「把料单、合同、任务单、图纸拖到这里
或者点一下这个框……」（`_EMPTY_HINT`，调用方还能用 `empty_hint=` 换一句）与状态行上的「空的」都删了；
标题上的角色只摆那个词（「核对框 1 · 范本」），整句说明不再挂进悬停；叉的悬停与读屏名就是它的名字。
`_hint` 这个标签对象与 `empty_hint=` 形参**留着**（用例按 `_hint` 找它；传了 `empty_hint=` 也不摆），
只是那一行从此什么都不摆。原先给眼睛的整理小窗加的开关 `set_hint_visible` / `hint_visible`
到这时只剩记账、没人调，2026-10-04 删。

**「临时信息」小文本框（2026-10-05，只有整理页开）**：用户原话「整理功能里面的文件筐里面需要有一个
小文本框可以写一些临时得到的信息，而不是非得写进文件再上传文件」。`CheckDropBox(..., notes="临时信息")`
才在清单下面摆一个名字 + 三行高的 `QPlainTextEdit`（没有占位字，铁律 12）；不传就没有，核对页那两个框
逐字不变。框里的字**只在这个控件里**：不存盘、不进库、不上传，拿掉文件 / 清空这个框都不动它，
只有人自己删。往这个小框上粘贴一份复制的文件是**交文件**，不是插一段路径——走
`prompt_box.ChatInput` 那两个口（同对话页输入框 2026-09-26 那条），收到的文件照常进框。
**拖到这个小框上的文件由框自己收**（复核改：小框的视口装了框的事件过滤器，带文件的拖放转给框的
dragEnter / dragMove / drop）——交给文字控件收它只回 Copy，从别的框拖来的那份在那边不会被拿掉，
同一份文件同时摆在两个框里；拖着经过小框时框的高亮也会灭。只拖一段字的照旧插进小框。
它长在框里面，所以眼睛的整理小窗借这个框时它跟着一起走、一起还回来，字原样在。

**资源页拖来的「库里的文件」（2026-10-07）**：mime 里只有 {id, name}（`library_mime`），框不取件——给了
`library_handler` 的框才收（整理页源框、核对框），交给它由页面按编号在后台取回；没给的框不亮、不接。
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
from ui.widgets.library_mime import carries_library_files, library_rows
from ui.widgets.line_icons import IconButton
from ui.widgets.tips import data_tip

#: mime 里顺带写一条「是哪个框拖出来的」（值是 `_drag_key()`）：拖回自己这个框要认得出来是
#: 空操作。`QDropEvent.source()` 在真拖放里给得出源控件，但离屏用例合成的事件里是 None，
#: 两处都认、判据只在 `_is_own_drag` 一处。
_SOURCE_MIME = "application/x-erpf-boxfile-source"

_PATH_ROLE = Qt.ItemDataRole.UserRole


def _same_path(a: str, b: str) -> bool:
    """两条路径是不是同一份文件（不分大小写、正反斜杠一视同仁——同 `add_paths` 的去重口径）。"""
    return str(Path(str(a))).lower() == str(Path(str(b))).lower()


def _carries_files(mime) -> bool:
    """这次拖放带不带本机文件（别的框拖来的那条也算）。只拖了一段字、或网页链接的不算。"""
    if mime is None:
        return False
    if carries_box_file(mime):
        return True
    return mime.hasUrls() and any(u.isLocalFile() and u.toLocalFile() for u in mime.urls())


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
        data_tip(self._name, self.note or self.name)      # 读出了什么 / 名字全文——数据
        col.addWidget(self._name)
        self._note = QLabel(self.note)
        self._note.setObjectName("checkDropRowNote")
        self._note.setWordWrap(True)
        self._note.setVisible(bool(self.note))
        col.addWidget(self._note)
        row.addLayout(col, 1)

        # 悬停与读屏名就是名字本身（铁律 12）；带上是哪一份——一框好几行，读屏得分得出拿掉的是谁
        self._close = IconButton("close", label=f"拿掉「{self.name}」",
                                 size=T.px(28), icon_size=T.px(16))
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
        data_tip(self._name, f"{self.note or self.name}\n{self.path}")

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
    #: 「临时信息」小文本框里的字变了（只有开了它的框才会发，2026-10-05）
    notes_changed = Signal()

    #: 「临时信息」小文本框几行高：够写几句，又不把框里那张文件清单挤没
    _NOTES_LINES = 3

    def __init__(self, title: str, parent: QWidget | None = None, *,
                 empty_hint: str = "", single: bool = False, notes: str = "") -> None:
        """`empty_hint` / `single` 是 2026-09-15 给格式页加的两个可选项，缺省行为与核对页逐字不变。

        `single=True` = 这个框只装一份（再拖一份就换掉前一份）。格式页要的是这个：
        转格式的整条链从头到尾只认一份源文件（`_source_path`），框里摆两份却只转一份，
        是「界面说的和实际做的不一样」——那比只装一份难用得多。

        `empty_hint`：2026-09-28 起**不再摆出来**（铁律 12：空框只有名字和虚线框）。
        形参留着只为调用方不必跟着改；传什么都一样。

        `notes`：给了名字就在清单下面摆一个「临时信息」小文本框（2026-10-05，整理页用；见文件头）。
        """
        del empty_hint                      # 见上：空框里不写引导（铁律 12）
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
        #: 资源页文件列表拖来的「库里的文件」（`library_mime`，2026-10-07）交给谁：`handler(行列表)`，
        #: 行是 {id, name}。框自己不取件（取件是页面的事，云端为真那一条），没人接就不收这种拖放
        self.library_handler = None
        #: 「临时信息」那个小文本框与它的名字（没开就是 None，见 `_build_notes`）。
        #: 放在装事件过滤器之前：过滤器一装上就可能来事件，那时这两格得已经在
        self._notes_name: QLabel | None = None
        self._notes = None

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
        # 改成折进标题——「核对框 1 · 范本」。2026-09-28 铁律 12 起标题的悬停也不再挂整句。
        # 空串 = 标题只有名字（格式页那两个框没有范本/被查之分）。
        self._role_text = ""
        self._title = QLabel(title)
        self._title.setObjectName("checkDropTitle")
        col.addWidget(self._title)

        #: 框里装着什么（「2 份文件，正在读…」「1 份文件：合同 1 份」）——数据。空框时空着、藏着
        #: （原先写「空的」，2026-09-28 铁律 12：空框只有名字和虚线框）
        self._state = QLabel("")
        self._state.setObjectName("checkDropState")
        self._state.setWordWrap(True)
        self._state.hide()
        col.addWidget(self._state)

        #: 原先空框里那句引导的标签。**对象留着、恒空、恒藏**（用例按 `_hint` 找它，钉「空框不写引导」；
        #: 格式页并不找它——2026-10-04 核过，整理页那几处 `_hint` 是页面自己的提示条）
        self._hint = QLabel("")
        self._hint.setObjectName("checkDropHint")
        self._hint.setWordWrap(True)
        self._hint.hide()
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

        if notes:
            self._build_notes(col, notes)

        self._set_drag_over(False)

    def _build_notes(self, col: QVBoxLayout, name: str) -> None:
        """清单下面摆名字 + 小文本框。只摆名字，不写占位字、不挂说明（铁律 12）。"""
        from ui.widgets.prompt_box import ChatInput

        # 框空着、清单藏起来时，多出来的高度给这根撑子：小文本框留在框底，不被拉成一大块。
        # 清单露着时它带 stretch=1，这根（stretch 0）一点高度都分不到，清单照旧占满
        col.addStretch(0)
        self._notes_name = QLabel(name)
        self._notes_name.setObjectName("checkDropNotesName")
        self._notes_name.setCursor(Qt.CursorShape.IBeamCursor)
        # 点名字 = 点进小文本框；不往上冒到框身上（那会当成点了框、弹「从哪儿拿文件」的菜单）
        self._notes_name.installEventFilter(self)
        col.addWidget(self._notes_name)
        edit = ChatInput()
        edit.setObjectName("checkDropNotes")
        edit.setAccessibleName(name)
        edit.setTabChangesFocus(True)
        edit.setFixedHeight(edit.fontMetrics().lineSpacing() * self._NOTES_LINES + T.px(16))
        edit.textChanged.connect(self.notes_changed)
        # 粘贴到这个小框上的文件照常进框（ChatInput 只交文件、不插路径文字）
        edit.files_dropped.connect(self.add_paths)
        # 资源页复制的库里的文件粘到这个小框上（2026-10-13）：同拖到框上，交给页面按编号取回
        edit.library_dropped.connect(self._on_notes_library)
        # **拖到这个小框上的文件交给框自己收**（2026-10-05 复核改，见 `eventFilter`）：
        # 交给文字控件收的话它只会回 Copy——从别的框拖过来的那份在那边不会被拿掉，
        # 同一份文件同时摆在两个框里；拖着经过小框时框的高亮也灭了，而在那儿松手其实是被收下的
        edit.viewport().installEventFilter(self)
        col.addWidget(edit)
        self._notes = edit

    def notes_room(self) -> int:
        """名字 + 小文本框一共占多高（没开就是 0）。眼睛的整理小窗给这个框压下限时要加上它
        ——不加的话小文本框把文件清单挤成一条缝（2026-10-05 实测 8px）。"""
        if self._notes is None or self._notes_name is None:
            return 0
        spacing = max(0, self.layout().spacing()) if self.layout() is not None else 0
        return self._notes_name.sizeHint().height() + self._notes.height() + spacing * 2

    def notes_text(self) -> str:
        """小文本框里此刻的字，原样（不剥空白——剥不剥是页面的口径）。没开就是空串。"""
        return self._notes.toPlainText() if self._notes is not None else ""

    def set_notes_text(self, text: str) -> None:
        """换掉小文本框里的字（整理页把 AI 收件箱读到的资料带进来，2026-10-20）。光标与滚动停在开头
        （框只有三行高，停在末尾的话开头那一行名字就滚出去了）；照常发 `notes_changed`。没开就什么都不做。"""
        if self._notes is None:
            return
        self._notes.setPlainText(str(text or ""))
        cursor = self._notes.textCursor()
        cursor.movePosition(cursor.MoveOperation.Start)
        self._notes.setTextCursor(cursor)
        self._notes.ensureCursorVisible()

    # ------------------------------------------------------------ 对外

    def paths(self) -> list[str]:
        return list(self._paths)

    def _place_hint(self, show_when_empty: bool) -> None:  # noqa: ARG002 - 留着这个名字给老调用点
        """空框那一行的显隐**只此一处**：恒藏（铁律 12：空框只有名字和虚线框）。"""
        self._hint.setVisible(False)

    def _set_state(self, text: str) -> None:
        """状态行（框里装着什么）的字与显隐只此一处：空串就藏起来，不占一行。"""
        text = str(text or "")
        self._state.setText(text)
        self._state.setVisible(bool(text))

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
            # 页面就会先按空框重刷一遍，界面闪一下）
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

        拿掉最后一份之后框的样子与 `clear_files` 一样（只剩名字和虚线框），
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

        页面给的是角色的名字（「范本」）；万一给的是「词：一句说明」那种老写法，标题上也只摆
        第一个全角冒号之前那个词。空串 = 标题只有名字。
        2026-09-28 铁律 12：整句不再进标题的悬停。
        """
        self._role_text = str(text or "")
        self._render_title()

    def role(self) -> str:
        """页面给的那个角色（空串 = 没有角色）。"""
        return self._role_text

    @staticmethod
    def role_word(text: str) -> str:
        """摆到标题上的那个词：第一个「：」之前的部分（只给了一个词时就是它本身）。"""
        return str(text or "").split("：", 1)[0].strip()

    def _render_title(self) -> None:
        word = self.role_word(self._role_text)
        self._title.setText(f"{self._title_text} · {word}" if word else self._title_text)

    def show_reading(self) -> None:
        """正在读这一框的文件（读一份 380 页的任务单要几秒，别让框看着像没反应）。"""
        if self._paths:
            self._set_state(f"{len(self._paths)} 份文件，正在读…")

    def set_result(self, state_text: str, entries: list[tuple[str, str]]) -> None:
        """读完之后的样子。`entries` 是 (路径, 读出了什么/为什么没读)——名字由 `display_name` 翻。"""
        self._set_state(state_text)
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
        """点在文件清单的空白处也算点这个框；清单宽度变了，行高跟着重算（名字会折行）。
        点「临时信息」那个名字 = 点进小文本框，不算点框（2026-10-05）。"""
        if obj is self._notes_name and self._notes is not None:
            if event.type() == QEvent.Type.MouseButtonRelease:
                self._notes.setFocus()
                return True
            return super().eventFilter(obj, event)
        if self._notes is not None and obj is self._notes.viewport():
            # 带文件的拖放落在小文本框上：照框身上那一套收（别的框拖来的回 Move、高亮亮着）。
            # 只拖了一段字的照旧交给文字控件插进去
            et = event.type()
            handler = {QEvent.Type.DragEnter: self.dragEnterEvent,
                       QEvent.Type.DragMove: self.dragMoveEvent,
                       QEvent.Type.Drop: self.dropEvent}.get(et)
            if handler is not None and (_carries_files(event.mimeData())
                                        or self._takes_library(event.mimeData())):
                handler(event)
                return True
            if et == QEvent.Type.DragLeave:
                self._set_drag_over(False)
            return super().eventFilter(obj, event)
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

    def _on_notes_library(self, rows: list) -> None:
        if callable(self.library_handler) and rows:
            self.library_handler(rows)

    def _takes_library(self, mime) -> bool:
        """这一回拖的是资源页的「库里的文件」、而且有人接。"""
        return callable(self.library_handler) and carries_library_files(mime)

    def _accept_library(self, event) -> None:
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        self._set_drag_over(True)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        mime = event.mimeData()
        if self._takes_library(mime):
            self._accept_library(event)
            return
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
        if self._takes_library(mime):
            self._accept_library(event)
            return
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
        if self._takes_library(mime):
            # 资源页拖来的库里的文件：交给页面按编号取回（Copy——资源页那边什么都不拿掉）
            rows = library_rows(mime)
            if not rows:
                event.ignore()
                return
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.library_handler(rows)
            return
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
            self._set_state(f"{len(self._paths)} 份文件" if self._paths else "")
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
        self._set_state("")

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
