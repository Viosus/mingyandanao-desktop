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

**Excel 选工作表、PDF 选页（2026-10-21）**：用户原话「不管任何功能里，都在文件框放入excel文件后在文件名的下面出现
一个可下拉选项，勾选需要读取的sheet，默认是所有sheet」「任何的pdf文档放进文件框的时候可以选择转换的页码……平铺所有页，
然后用windows资源管理器里选中的逻辑去操作」。放进框那一刻看文件头（`bll/formats/sheet_pick.probe`）：工作簿不止一张表的，
文件名下面多一格「工作表：全部（N 张）」，点开是一列勾选（勾着点不收菜单，最后一张取不掉）；开了 `pick_pages` 的框（整理页）
里 PDF 不止一页的，多一格「页：全部（N 页）」，点开是平铺选页的窗（`pdf_pages_dialog.py`）。勾的结果框自己记着
（`sheet_picks()` / `page_picks()`，只列没选全的那几份），变了发 `picks_changed(路径)`；**读的那一侧怎么只读勾上的**不归框管：
页面在后台干活之前 `with sheet_pick.only(box.sheet_picks())`，PDF 由页面抽成副本（`pdf_rotate.pages_copy`）。
拿掉一份、清空、换一份（单份框）时那一份的勾选一起丢掉。「当版式的空白表」那个框只装一份 xlsx，也照样能挑用哪一张。

**「核对项」（2026-11-04，只有核对页的框开 `pick_items`）**：用户「提要求的方法最好包括打字、进入文件选中需要核查的项目」。
核对跑完、页面把各框读出来的清单交给框（`set_catalog`，`bll/check/focus.Catalog`）之后，读得出逐片明细或表格的那几份
文件名下面多一格「核对项：全部」（与「工作表：…」并排），点开是 `check_items_dialog.CheckItemsDialog`：勾要核的那几行、那几样。
勾的结果框自己记着（`item_picks()`，键同选表那一格；只列勾过的那几份），变了照样发 `picks_changed(路径)`，页面照放了文件一样重核。
拿掉一份、清空时那一份的勾一起丢掉。框不读文件、不判什么在不在要求里——那是 `bll/check/focus` 的事。

**资源页拖来的「库里的文件」（2026-10-07）**：mime 里只有 {id, name}（`library_mime`），框不取件——给了
`library_handler` 的框才收（整理页源框、核对框），交给它由页面按编号在后台取回；没给的框不亮、不接。

**右键一行「另存为…」（2026-10-26 用户「右键任何文件都可以跳出另存为功能」）**：框里那一份拷一份到人选的地方，
缺省文件名是 `display_name` 翻出来的原名（云端取回的那份本机叫哈希名）。问哪儿、拷贝都在 `activity/save_as.py`；
结果那一句经 `notice` 交给页面写上提示条（框自己没有提示条）。右键的按下 / 松开这一行自己收下，不往清单的
viewport 冒——那边会把松手当成「点了这个框」、先弹出选文件的菜单。`show_file_menu()` 是同一个菜单的入口
（自检的菜单闸门从这里真 exec 一遍；框是空的时那一项灰着）。

**能多选（2026-11-28 用户「所有文件列表都需要可以多选」）**：框里的文件行照资源管理器那样选——**点一行是选中它**
（原先点一行冒泡成框的 `clicked`、弹「从哪儿选文件」，这一下改了：那个菜单只在点框的空白处与标题时弹，点空白处同时不选）、
Ctrl 点加减一份、Shift 点从上一次点的那一份连着选（Ctrl+Shift 在原来选的上面加一段）；点过一行之后框拿着焦点，
Ctrl+A 全选、Delete 拿掉选中的、Esc 不选（选中着几份时 Esc 先归框，眼睛小窗那个 Esc 收起的快捷键轮不到）。
右键一行：它在选中的几份里，菜单管选中的全部（「另存为…（3 份）」「拿掉（3 份）」），不在就先只选它；按住选中的一行拖，
选中的几份一起走（mime 里本应用那一条一行一份，`discard_zones.box_file_paths`），对方回 Move 一起拿掉。
一次拿掉几份 `changed` 只发一次（`_remove_paths`），页面只重跑一遍。选中的记在框里（`_chosen`，与 `_paths` 同一个写法），
行重建（读完、拿掉一份）时照旧选着，文件离开框就从选中里去掉。行上那枚叉照旧只拿掉它自己那一份。

**预览、发送到（2026-12-07 用户「整理需要有文件预览」「文件在应用里来回转」）**：框只开两个口子——`preview_handler(路径, 原名)`
与 `send_handler(路径列表)`（交回几项 (名字, 点不点得动, 点了做什么)，写法同 `activity.save_as.add_entries`）。给了的框（整理页）
右键一行在「另存为…」前面多「预览」（只一份时点得动）与「发送到 ▸ …」，双击一行就是预览（`_FileRow.opened`）；没给的框
右键与双击照旧。2026-12-16 起每个文件框都给了 `preview_handler`（`activity/file_preview.box_handler`，进右半屏那扇预览窗，
用户「双击任何文件以后默认半屏预览」），`send_handler` 照旧只有整理页给。预览在哪儿看、发送到哪儿都是页面的事。
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QMimeData, QPoint, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDrag, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.styles.loader import mark_card, refresh_style, refresh_style_tree
from ui.widgets.discard_zones import BOX_MIME, DiscardZones, box_file_paths, carries_box_file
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


def _key_of(path: str) -> str:
    from bll.formats.sheet_pick import key

    return key(path)


def _local_pos(event) -> QPoint:
    """鼠标事件的本地坐标：Qt6 是 `position()`，Win7 那套 PySide2 只有 `pos()`。"""
    fn = getattr(event, "position", None)
    if callable(fn):
        return fn().toPoint()
    return event.pos()


class _KeepOpenMenu(QMenu):
    """点勾选项不收起来的菜单（选几张工作表要连着点几下；收一次再点开一次太烦）。点在别处、按 Esc 照常收。"""

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        act = self.actionAt(_local_pos(event))
        if act is not None and act.isCheckable() and act.isEnabled():
            act.trigger()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        act = self.activeAction()
        if (act is not None and act.isCheckable() and act.isEnabled()
                and event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter)):
            act.trigger()
            return
        super().keyPressEvent(event)


class _FileRow(QFrame):
    """框里的一份文件：名字（折行）+ 读出了什么 / 为什么没读 + 悬停才露出来的那枚叉。

    三个信号：`remove_requested(path)`（点了叉）、`drag_started(path)`（按住拖出了起拖距离）、
    `picked(path, ctrl, shift)`（在行上普通地点了一下、没拖——框拿它改选中，2026-11-28 起点一行是选中它，
    不再弹框的菜单；见框的文件头「能多选」）。
    """

    remove_requested = Signal(str)
    drag_started = Signal(str)
    #: 点了这一行：(路径, 按着 Ctrl 没有, 按着 Shift 没有)
    picked = Signal(str, bool, bool)
    #: 右键这一行：(路径, 全局坐标)
    menu_requested = Signal(str, QPoint)
    #: 双击这一行（2026-12-07 第 9 条：整理页框里的文件双击在应用里预览）
    opened = Signal(str)

    def __init__(self, path: str, name: str, note: str, parent: QWidget | None = None,
                 picker: QWidget | None = None) -> None:
        super().__init__(parent)
        self.path = str(path)
        #: 文件名下面那一格（Excel 选工作表 / PDF 选页，2026-10-21）；没得选是 None
        self.picker = picker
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
        if picker is not None:
            col.addWidget(picker, 0, Qt.AlignmentFlag.AlignLeft)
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

    def set_chosen(self, on: bool) -> None:
        """选中的样子（`#checkDropRow[chosen="true"]`，check.qss）。没变不刷样式。"""
        want = "true" if on else "false"
        if self.property("chosen") == want:
            return
        self.setProperty("chosen", want)
        refresh_style(self)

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
        if event.button() == Qt.MouseButton.RightButton:
            event.accept()              # 右键是这一行的菜单（contextMenuEvent），不往清单冒
            return
        super().mousePressEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        self.menu_requested.emit(self.path, event.globalPos())
        event.accept()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        """双击：先照常选中（第一下松手时已经选了），再交给框（`opened`）。不调基类——它会再走一遍按下。"""
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = None
            self._dragged = False
            event.accept()
            self.opened.emit(self.path)
            return
        super().mouseDoubleClickEvent(event)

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
                mods = event.modifiers()
                self.picked.emit(self.path, bool(mods & Qt.KeyboardModifier.ControlModifier),
                                 bool(mods & Qt.KeyboardModifier.ShiftModifier))
            return
        if event.button() == Qt.MouseButton.RightButton:
            event.accept()              # 同按下：松开不冒到清单的 viewport（那边会当成点了框）
            return
        super().mouseReleaseEvent(event)


#: 右键菜单里那一项的名字（2026-11-24）
PASTE = "粘贴"
#: 右键一行「拿掉」：拿掉菜单管的那几份（2026-11-28，选中几份时管几份）
REMOVE = "拿掉"
#: 右键一行「预览」「发送到」（2026-12-07 第 9 条，只有给了 `preview_handler` / `send_handler` 的框才有）
PREVIEW = "预览"
SEND_TO = "发送到"


class CheckDropBox(QFrame):
    """一个核对框。"""

    #: 测试缝：False = 右键菜单建出来不 exec，记在 `last_menu` 上（离屏用例看它有哪几项）
    exec_menus = True
    last_menu = None

    #: 框里的文件变了（拖进来、选进来、拿掉一份、清空）——页面收到就重跑核对
    changed = Signal()
    #: 人点了这个框——页面收到就弹「从哪儿选文件」的菜单
    clicked = Signal()
    #: 「临时信息」小文本框里的字变了（只有开了它的框才会发，2026-10-05）
    notes_changed = Signal()
    #: 往「临时信息」小框上粘的图片没存下来：原因（2026-10-21，口径在 `ui/widgets/paste_files`）。页面写上提示条
    paste_failed = Signal(str)
    #: 右键一行「另存为…」之后那一句结果（2026-10-26）。框没有提示条，页面写上自己的
    notice = Signal(str)

    #: 「临时信息」小文本框几行高：够写几句，又不把框里那张文件清单挤没
    _NOTES_LINES = 3

    #: 一份文件选的工作表 / 页变了（2026-10-21）。参数是那份文件的路径
    picks_changed = Signal(str)
    #: 清单里那几行加起来的高度变了（多了 / 少了一份、读完多了说明、宽度变了折行不一样，2026-11-09）。
    #: 页面收到就按 `wanted_height` 重定那一排框有多高——清单竖向是 Ignored，自己撑不高框
    rows_resized = Signal()

    def __init__(self, title: str, parent: QWidget | None = None, *,
                 empty_hint: str = "", single: bool = False, notes: str = "",
                 pick_sheets: bool = True, pick_pages: bool = False, pick_items: bool = False) -> None:
        """`empty_hint` / `single` 是 2026-09-15 给格式页加的两个可选项，缺省行为与核对页逐字不变。

        `single=True` = 这个框只装一份（再拖一份就换掉前一份）。格式页要的是这个：
        转格式的整条链从头到尾只认一份源文件（`_source_path`），框里摆两份却只转一份，
        是「界面说的和实际做的不一样」——那比只装一份难用得多。

        `empty_hint`：2026-09-28 起**不再摆出来**（铁律 12：空框只有名字和虚线框）。
        形参留着只为调用方不必跟着改；传什么都一样。

        `notes`：给了名字就在清单下面摆一个「临时信息」小文本框（2026-10-05，整理页用；见文件头）。

        `pick_sheets` / `pick_pages`（2026-10-21，见文件头）：Excel 选工作表（缺省开，用户「不管任何功能里」）、
        PDF 选页（缺省关，整理页开——只有转换用得上）。`pick_items`（2026-11-04）：「核对项」那一格（核对页开）。
        """
        del empty_hint                      # 见上：空框里不写引导（铁律 12）
        super().__init__(parent)
        self._single = bool(single)
        #: 路径 → 给人看的名字。云端取回的文件在缓存里叫 <sha256>.xlsx（内容寻址），
        #: 框里要显示它在库里登记的原名，不然人看到的是一串哈希（2026-09-15 实测踩到）
        self._names: dict[str, str] = {}
        self.last_note = ""
        self.setObjectName("checkDropBox")
        mark_card(self)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(T.px(260))
        self._paths: list[str] = []
        #: 选中的那几份（2026-11-28，见文件头「能多选」）：与 `_paths` 里同一个写法；Shift 点连着选时从 `_anchor` 那一份起
        self._chosen: list[str] = []
        self._anchor = ""
        # 点一行之后框拿到焦点，Ctrl+A / Delete / Esc 才收得到（不进 Tab 顺序）
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        #: 清单里那几行加起来多高（`_note_rows_height` 记着，变了才发 `rows_resized`）
        self._rows_height = 0
        self._pick_sheets = bool(pick_sheets)
        self._pick_pages = bool(pick_pages)
        #: 放进来时看到的：`sheet_pick.key(路径)` → ("sheets", [表名]) / ("pages", 页数)
        self._pick_info: dict[str, tuple[str, object]] = {}
        #: 人勾的：键同上 → 表名 / 页序号（从 0 数）。没有这一项 = 全部
        self._sheet_sel: dict[str, tuple[str, ...]] = {}
        self._page_sel: dict[str, tuple[int, ...]] = {}
        #: 「核对项」（2026-11-04）：开没开、页面交来的各框读出来的清单、人勾的（键同上 → {"items", "aspects", "columns"}）
        self._pick_items = bool(pick_items)
        self._catalog = None
        self._item_sel: dict[str, dict] = {}
        #: 资源页文件列表拖来的「库里的文件」（`library_mime`，2026-10-07）交给谁：`handler(行列表)`，
        #: 行是 {id, name}。框自己不取件（取件是页面的事，云端为真那一条），没人接就不收这种拖放
        self.library_handler = None
        #: 右键菜单里的「粘贴」交给谁（2026-11-24 用户：「在所有可以放文件的框里加上黏贴功能」）：
        #: `handler(行列表, 本机路径, 图片或 None) -> 一句结果`。框只读剪贴板（判法在 `ui/widgets/paste_files`），
        #: 放进哪儿、库里的文件怎么取回是页面的事；没设就没有「粘贴」（右键照旧）
        self.paste_handler = None
        #: 预览框里的一份交给谁（2026-12-07 第 9 条：「整理需要有文件预览」）：`handler(路径, 原名) -> 一句结果`。
        #: 给了，右键一行多「预览」、双击一行就是它；没给（核对页的框）右键与双击照旧
        self.preview_handler = None
        #: 右键一行「发送到」那几项交给谁（同上）：`handler(路径列表) -> [(名字, 点不点得动, 点了做什么)]`，
        #: 写法同 `activity.save_as.add_entries`；交回空列表就不摆「发送到」
        self.send_handler = None
        #: 这个框收不收截图（「当版式的空白表」只收 xlsx，不收）
        self.takes_images = True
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
        # 粘一张截图进来也是交文件（2026-10-21）：存成 PNG 照文件进框，见 `ui/widgets/paste_files`
        edit = ChatInput(takes_images=True)
        edit.paste_failed.connect(self.paste_failed)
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

    def rows_room(self, n: int) -> int:
        """摆得下 n 份文件（名字一行、读出了什么一行）这个框至少多高，不含「临时信息」那一截（见 `notes_room`）。

        照眼前的字号现量（2026-12-07 用户：「明言小眼睛的小整理界面现在在文件框里默认显示两个文件，看起来不方便，
        要改到起码能显示四个文件」）：标题、状态那两行、框的边距，加上清单里每一行——两行字、行的上下边距、
        清单每一项的内边距与那道底线（check.qss 的 `#checkDropList::item`，QSS 的 padding 不随字号缩放，
        所以那 3px 不过 `T.px`）。行再矮也不比那枚叉矮。"""
        for w in (self, self._title, self._state, self._list):
            w.ensurePolished()
        line = self._list.fontMetrics().lineSpacing()
        row = max(line * 2 + T.px(1), T.px(28)) + T.px(3) * 2 + 3 * 2 + 1
        lay = self.layout()
        chrome = self._title.sizeHint().height() + self._state.fontMetrics().lineSpacing() * 2
        chrome += self._list.frameWidth() * 2
        if lay is not None:
            margins = lay.contentsMargins()
            chrome += margins.top() + margins.bottom() + max(0, lay.spacing()) * 2
        return chrome + max(1, int(n)) * row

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

        files, note = expand_paths(paths, names=names)
        # 上一次收文件时附带的那一句（文件夹里收进几份、压缩包解开了几份，2026-11-18）：整理页「收进 N 份」接在后面
        self.last_note = note
        if self._single and files:
            # 只装一份：换掉前一份，而不是往上堆。不走 clear_files（那会多发一次 changed，
            # 页面就会先按空框重刷一遍，界面闪一下）
            self._paths = []
            self._names = {}
            self._chosen, self._anchor = [], ""
            self._forget_picks()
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
        from bll.check import orchestrate

        if not added:
            said = orchestrate.BOX_ALREADY if files else (note or orchestrate.BOX_NOTHING)
            return 0, said
        self._paths.extend(added)
        for p in added:
            self._probe_picks(p)
        self._show_pending()
        self.changed.emit()
        said = orchestrate.box_added(self._title_text, len(added))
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
        self._forget_picks(found)
        self._take_row(found)
        if not self._paths:
            self._show_empty()
        else:
            self._show_pending()
        self.changed.emit()
        return True, f"已把「{name}」从「{self._title_text}」里拿掉。"

    def _remove_paths(self, paths) -> tuple[int, str]:
        """一次拿掉几份（Delete、右键「拿掉（N 份）」、选中几份一起拖走）：`changed` 只发一次，同 `remove_path`。
        返回 (拿掉了几份, 中文说明)。"""
        found: list[str] = []
        for path in paths or ():
            hit = next((p for p in self._paths if _same_path(p, path)), None)
            if hit is not None and hit not in found:
                found.append(hit)
        if not found:
            return 0, "这个框里没有这份文件。"
        if len(found) == 1:
            ok, said = self.remove_path(found[0])
            return (1 if ok else 0), said
        self._paths = [p for p in self._paths if p not in found]
        for hit in found:
            self._names.pop(hit, None)
            self._forget_picks(hit)
            self._take_row(hit)
        if not self._paths:
            self._show_empty()
        else:
            self._show_pending()
        self.changed.emit()
        return len(found), f"已把 {len(found)} 份文件从「{self._title_text}」里拿掉。"

    def clear_files(self) -> None:
        if not self._paths:
            return
        self._paths = []
        self._names = {}
        self._forget_picks()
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
            from bll.check import orchestrate

            self._set_state(orchestrate.box_reading(len(self._paths)))

    def set_result(self, state_text: str, entries: list[tuple[str, str]]) -> None:
        """读完之后的样子。`entries` 是 (路径, 读出了什么/为什么没读)——名字由 `display_name` 翻。"""
        self._set_state(state_text)
        self._list.clear()
        for path, note in entries:
            path = str(path)
            item = QListWidgetItem()
            item.setData(_PATH_ROLE, path)
            self._list.addItem(item)
            row = _FileRow(path, self.display_name(path), note or "", picker=self._make_picker(path))
            row.remove_requested.connect(self._on_row_remove)
            row.drag_started.connect(self._start_drag)
            row.picked.connect(self._on_row_picked)
            row.menu_requested.connect(self._on_row_menu)
            row.opened.connect(self._on_row_opened)
            self._list.setItemWidget(item, row)
        # 两份不同目录下的同名文件在清单上长得一模一样（复核实跑）：名字撞了的那几行，悬停带上路径
        rows = self.rows()
        names = [r.name for r in rows]
        for r in rows:
            if names.count(r.name) > 1:
                r.show_path_in_tip()
        # 选中的跟着走：行是重建的（读完、拿掉一份都重建），还在框里的那几份照旧选着
        self._set_chosen(self._chosen)
        self._relayout_rows()
        self._list.setVisible(bool(entries))
        self._place_hint(not entries)

    # ------------------------------------------------------------ 选工作表 / 选页（2026-10-21）

    def sheet_picks(self) -> dict[str, list[str]]:
        """{路径: [勾的表名]}——只列没勾全的那几份（勾全了 = 全读，不列）。读的那一侧照它 `sheet_pick.only`。"""
        out: dict[str, list[str]] = {}
        for path in self._paths:
            k = _key_of(path)
            names = self._sheet_names(k)
            want = self._sheet_sel.get(k)
            if names and want and set(want) != set(names):
                out[path] = [n for n in names if n in want]
        return out

    def page_picks(self) -> dict[str, list[int]]:
        """{路径: [页序号（从 0 数）]}——只列没选全的那几份 PDF。"""
        out: dict[str, list[int]] = {}
        for path in self._paths:
            k = _key_of(path)
            total = self._page_total(k)
            want = self._page_sel.get(k)
            if total and want and len(set(want)) < total:
                out[path] = sorted(set(want))
        return out

    def set_sheet_pick(self, path: str, names) -> None:
        """这一份只读这几张表（空 / 全部 = 全读）。最后一张取不掉——一张都不读等于没放这份文件。"""
        k = _key_of(path)
        all_names = self._sheet_names(k)
        wanted = set(names or ())
        want = tuple(n for n in all_names if n in wanted)
        if not want:
            return
        before = self._sheet_sel.get(k, tuple(all_names))
        if len(want) >= len(all_names):
            self._sheet_sel.pop(k, None)
        else:
            self._sheet_sel[k] = want
        if set(before) != set(self._sheet_sel.get(k, tuple(all_names))):
            self._refresh_picker(path)
            self.picks_changed.emit(path)

    def set_page_pick(self, path: str, pages) -> None:
        """这一份 PDF 只转这几页（None / 全部 = 整份）。"""
        k = _key_of(path)
        total = self._page_total(k)
        if not total:
            return
        want = tuple(sorted({int(i) for i in (pages or ()) if 0 <= int(i) < total}))
        before = self._page_sel.get(k)
        if not want or len(want) >= total:
            self._page_sel.pop(k, None)
        else:
            self._page_sel[k] = want
        if before != self._page_sel.get(k):
            self._refresh_picker(path)
            self.picks_changed.emit(path)

    def _sheet_names(self, k: str) -> list[str]:
        kind, data = self._pick_info.get(k, ("", None))
        return list(data) if kind == "sheets" and isinstance(data, list) else []

    def _page_total(self, k: str) -> int:
        kind, data = self._pick_info.get(k, ("", None))
        return int(data or 0) if kind == "pages" else 0

    def _probe_picks(self, path: str) -> None:
        """放进来那一刻看一眼：工作簿有哪几张表、PDF 几页（只看文件头，见 `sheet_pick.probe`）。"""
        if not (self._pick_sheets or self._pick_pages):
            return
        from bll.formats.sheet_pick import probe

        try:
            kind, data = probe(path, sheets=self._pick_sheets, pages=self._pick_pages)
        except Exception as exc:  # noqa: BLE001 - 看不出就当没得选，不拦着放文件
            print(f"[check_drop_box] 看不出能选什么 {path}: {exc!r}", file=sys.stderr, flush=True)
            return
        if kind:
            self._pick_info[_key_of(path)] = (kind, data)

    def _forget_picks(self, path: str | None = None) -> None:
        if path is None:
            self._pick_info.clear()
            self._sheet_sel.clear()
            self._page_sel.clear()
            self._item_sel.clear()
            return
        k = _key_of(path)
        for table in (self._pick_info, self._sheet_sel, self._page_sel, self._item_sel):
            table.pop(k, None)

    # ------------------------------------------------------------ 核对项（2026-11-04）

    def set_catalog(self, catalog) -> None:
        """核对跑完时页面交来各框读出来的清单（`bll/check/focus.Catalog`）。下一次 `set_result` 照它摆「核对项」那一格。"""
        self._catalog = catalog

    def catalog_file(self, path: str):
        """这份文件读出来的那一份（`FileCatalog`）；没开这一格、没核过、读不出可挑的东西回 None。"""
        if not self._pick_items or self._catalog is None:
            return None
        fc = self._catalog.file(path)
        if fc is None or not (fc.rows or len(fc.aspects) > 1 or fc.columns):
            return None
        return fc

    def item_picks(self) -> dict[str, dict]:
        """{路径: {"items": [...], "aspects": [...], "columns": [...]}}——只列勾过的那几份（没勾 = 全部核）。"""
        out: dict[str, dict] = {}
        for path in self._paths:
            pick = self._item_sel.get(_key_of(path))
            if pick and any(pick.get(k) for k in ("items", "aspects", "columns")):
                out[path] = {k: list(pick.get(k) or []) for k in ("items", "aspects", "columns")}
        return out

    def set_item_pick(self, path: str, pick: dict | None) -> None:
        """这一份只核勾的那几行、那几样（空 = 全部）。变了发 `picks_changed`。"""
        k = _key_of(path)
        pick = pick if isinstance(pick, dict) else {}
        clean = {n: [str(v) for v in pick.get(n) or [] if str(v).strip()] for n in ("items", "aspects", "columns")}
        before = self._item_sel.get(k) or {}
        if any(clean.values()):
            self._item_sel[k] = clean
        else:
            self._item_sel.pop(k, None)
        if (before or {}) != (self._item_sel.get(k) or {}):
            self._refresh_picker(path)
            self.picks_changed.emit(path)

    def items_dialog(self, path: str):
        """「核对项」那一扇（不 exec，交给调用方；测试与 Win7 弹窗关从这里拿）。没得挑回 None。"""
        fc = self.catalog_file(path)
        if fc is None:
            return None
        from ui.widgets.check_items_dialog import CheckItemsDialog

        return CheckItemsDialog(fc, self._item_sel.get(_key_of(path)), display_name=self.display_name(path),
                                parent=self.window())

    def _open_items(self, path: str) -> None:
        from PySide6.QtWidgets import QDialog

        dlg = self.items_dialog(path)
        if dlg is None:
            return
        try:
            if dlg.exec() == QDialog.DialogCode.Accepted:
                self.set_item_pick(path, dlg.pick())
        finally:
            dlg.deleteLater()

    def _items_text(self, path: str) -> str:
        from bll.check import focus as focus_mod

        fc = self.catalog_file(path)
        if fc is None:
            return ""
        return focus_mod.picks_said(self._item_sel.get(_key_of(path)), fc)

    def _picker_text(self, path: str) -> str:
        """那一格上写的字（数据：选了哪几张 / 哪几页）。"""
        from bll.formats.sheet_pick import pages_text

        k = _key_of(path)
        names = self._sheet_names(k)
        if len(names) > 1:
            # 那两句在 bll/check/orchestrate.sheets_text（网页版文件框同一份）
            from bll.check import orchestrate

            return orchestrate.sheets_text(self._sheet_sel.get(k), names)
        total = self._page_total(k)
        if total > 1:
            want = self._page_sel.get(k)
            if not want:
                return f"页：全部（{total} 页）"
            return f"页：{pages_text(want, total)}（共 {total} 页）"
        return ""

    def _make_picker(self, path: str) -> QWidget | None:
        """文件名下面那一格：工作簿多于一张表、PDF 多于一页才有选表 / 选页；读出了可挑的东西才有「核对项」。
        两样都有就并排摆（一行）。"""
        sheets = self._make_sheet_picker(path)
        items = self._make_items_picker(path)
        if sheets is None or items is None:
            return sheets if sheets is not None else items
        holder = QWidget()
        holder.setObjectName("checkDropPickers")
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(T.px(6))
        row.addWidget(sheets)
        row.addWidget(items)
        row.addStretch()
        holder.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        return holder

    def _make_items_picker(self, path: str) -> QWidget | None:
        text = self._items_text(path)
        if not text:
            return None
        btn = QPushButton(text)
        btn.setProperty("btnRole", "ghost")
        btn.setObjectName("checkDropItems")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        data_tip(btn, text)
        btn.ensurePolished()
        btn.clicked.connect(lambda _c=False, p=path: self._open_items(p))
        return btn

    def picker_buttons(self, path: str) -> list:
        """那一格里的几颗键（选表 / 选页 / 核对项），按摆的先后。没有就空列表。"""
        row = self.row_for(path)
        if row is None or row.picker is None:
            return []
        if isinstance(row.picker, QPushButton):
            return [row.picker]
        return [w for w in row.picker.findChildren(QPushButton)]

    def _make_sheet_picker(self, path: str) -> QWidget | None:
        """选表 / 选页那一颗（工作簿多于一张表、PDF 多于一页才有）。"""
        text = self._picker_text(path)
        if not text:
            return None
        is_sheets = len(self._sheet_names(_key_of(path))) > 1
        btn = QPushButton(text)
        btn.setProperty("btnRole", "ghost")
        btn.setObjectName("checkDropSheets" if is_sheets else "checkDropPages")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        data_tip(btn, text)                 # 勾的表名多了按钮写不下，悬停摆全文（数据）
        btn.ensurePolished()                # 样式表给的最小高度要先上身，行高才量得对（不然按钮下沿被裁掉）
        if is_sheets:
            btn.clicked.connect(lambda _c=False, p=path, b=btn: self._show_sheet_menu(p, b))
        else:
            btn.clicked.connect(lambda _c=False, p=path: self._open_pages(p))
        return btn

    def _refresh_picker(self, path: str) -> None:
        row = self.row_for(path)
        if row is None or row.picker is None:
            return
        for btn in self.picker_buttons(path):
            text = self._items_text(path) if btn.objectName() == "checkDropItems" else self._picker_text(path)
            btn.setText(text)
            data_tip(btn, text)
        self._relayout_rows()

    def sheet_menu(self, path: str) -> QMenu:
        """那一份工作簿的勾选菜单（每张表一项，勾着的就是要读的）。点勾选项不收菜单。"""
        k = _key_of(path)
        names = self._sheet_names(k)
        want = set(self._sheet_sel.get(k) or names)
        menu = _KeepOpenMenu(self)
        menu.setObjectName("checkDropSheetMenu")
        for name in names:
            act = menu.addAction(name)
            act.setCheckable(True)
            act.setChecked(name in want)
            act.toggled.connect(lambda _on, m=menu, p=path: self._on_sheet_toggled(m, p))
        return menu

    def _on_sheet_toggled(self, menu: QMenu, path: str) -> None:
        picked = [a.text() for a in menu.actions() if a.isCheckable() and a.isChecked()]
        if not picked:
            # 最后一张取不掉：把刚取掉的那一张勾回去（一张都不读等于没放这份文件）
            k = _key_of(path)
            keep = set(self._sheet_sel.get(k) or self._sheet_names(k))
            for act in menu.actions():
                if act.isCheckable():
                    act.blockSignals(True)
                    act.setChecked(act.text() in keep)
                    act.blockSignals(False)
            return
        self.set_sheet_pick(path, picked)

    def _show_sheet_menu(self, path: str, anchor: QWidget) -> None:
        menu = self.sheet_menu(path)
        try:
            menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))
        finally:
            menu.deleteLater()

    def _open_pages(self, path: str) -> None:
        """平铺选页的窗（`pdf_pages_dialog.py`）。确定了才改；取消什么都不动。"""
        from PySide6.QtWidgets import QDialog

        from ui.widgets.pdf_pages_dialog import PdfPagesDialog

        dlg = PdfPagesDialog(path, selected=self._page_sel.get(_key_of(path)),
                             display_name=self.display_name(path), parent=self.window())
        try:
            if dlg.exec() == QDialog.DialogCode.Accepted:
                self.set_page_pick(path, dlg.pages())
        finally:
            dlg.deleteLater()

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

    def show_file_menu(self, path: str = "", pos: QPoint | None = None) -> None:
        """框里文件的右键菜单：「另存为…」「拿掉」「粘贴」（见文件头）。`path` 在选中的那几份里时管选中的全部
        （「另存为…（3 份）」「拿掉（3 份）」），不在时只管它这一份。没给 `path` 时是框里最后那一份；框空着时灰着。"""
        from activity.save_as import SaveItem, popup

        path = str(path or (self._paths[-1] if self._paths else ""))
        chosen = self._chosen_in_order()
        if path and any(_same_path(path, c) for c in chosen):
            targets = chosen
        else:
            targets = [path] if path else []
        items = [SaveItem(name=self.display_name(p), path=p) for p in targets]
        if pos is None:
            pos = self.mapToGlobal(self.rect().center())
        popup(self, pos, items, say=self.notice.emit, before=self._front_actions(targets),
              extra=self._remove_actions(targets) + self._paste_actions())

    def _front_actions(self, targets: list[str]) -> list:
        """右键一行摆在「另存为…」前面的几项（2026-12-07 第 9 条）：「预览」（只一份时点得动）、「发送到 ▸ …」。
        页面没给 `preview_handler` / `send_handler` 的框一项都不多（2026-12-16 起每个框都给了预览，发送到只有整理页给）。"""
        out: list = []
        if callable(self.preview_handler):
            one = targets[0] if len(targets) == 1 else ""
            out.append((PREVIEW, bool(one), lambda p=one: self._on_row_opened(p)))
        if callable(self.send_handler) and targets:
            entries = list(self.send_handler(list(targets)) or ())
            if entries:
                out.append((SEND_TO, True, entries))
        return out

    def _on_row_opened(self, path: str) -> None:
        """双击一行 / 右键「预览」：交给页面在应用里预览（`preview_handler`），那一句结果经 `notice` 交给页面。"""
        if not path or not callable(self.preview_handler):
            return
        said = self.preview_handler(path, self.display_name(path))
        if said:
            self.notice.emit(str(said))

    def _on_row_menu(self, path: str, pos: QPoint) -> None:
        """右键一行：它不在选中的那几份里就先只选它（同资源管理器），再弹菜单。"""
        if not any(_same_path(path, c) for c in self._chosen):
            self._set_chosen([path])
            self._anchor = path
        self.show_file_menu(path, pos)

    def _remove_actions(self, targets: list[str]) -> list:
        """右键菜单里的「拿掉」：拿掉菜单管的那几份（名字；几份时带份数）。"""
        if not targets:
            return []
        inside = [p for p in targets if any(_same_path(p, q) for q in self._paths)]
        label = REMOVE if len(inside) <= 1 else f"{REMOVE}（{len(inside)} 份）"
        return [(label, bool(inside), lambda paths=tuple(inside): self._remove_paths(paths))]

    # ------------------------------------------------------------ 选中（2026-11-28）

    def _chosen_in_order(self) -> list[str]:
        """选中的那几份，按框里的先后。"""
        return [p for p in self._paths if any(_same_path(p, c) for c in self._chosen)]

    def _set_chosen(self, paths) -> None:
        """选中这几份（不在框里的扔掉），每一行照它摆样子。"""
        keep: list[str] = []
        for path in paths or ():
            found = next((q for q in self._paths if _same_path(q, path)), None)
            if found is not None and found not in keep:
                keep.append(found)
        self._chosen = keep
        if self._anchor and not any(_same_path(self._anchor, q) for q in self._paths):
            self._anchor = ""
        for row in self.rows():
            row.set_chosen(any(_same_path(row.path, c) for c in keep))

    def _on_row_picked(self, path: str, ctrl: bool, shift: bool) -> None:
        """点了一行：普通点只选它、Ctrl 点加减它、Shift 点从上一次点的那一份连着选到它（同资源管理器）。"""
        order = [r.path for r in self.rows()]
        at = next((i for i, p in enumerate(order) if _same_path(p, path)), -1)
        start = next((i for i, p in enumerate(order) if self._anchor and _same_path(p, self._anchor)), -1)
        if shift and at >= 0 and start >= 0:
            span = order[min(start, at):max(start, at) + 1]
            self._set_chosen((self._chosen + span) if ctrl else span)
        elif ctrl:
            if any(_same_path(path, c) for c in self._chosen):
                self._set_chosen([c for c in self._chosen if not _same_path(c, path)])
            else:
                self._set_chosen(self._chosen + [path])
            self._anchor = path
        else:
            self._set_chosen([path])
            self._anchor = path
        self.setFocus(Qt.FocusReason.MouseFocusReason)

    def event(self, event) -> bool:  # noqa: A003
        """选中着几份时 Esc 先归框（取消选中）：眼睛小窗上 Esc 是收起小窗的快捷键，不认领就轮不到 keyPressEvent。"""
        if (event.type() == QEvent.Type.ShortcutOverride and getattr(self, "_chosen", None)
                and event.key() == Qt.Key.Key_Escape):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        """Ctrl+A 全选、Delete 拿掉选中的、Esc 不选（框里点过一行、框拿着焦点时）。"""
        if self._paths and event.matches(QKeySequence.StandardKey.SelectAll):
            self._set_chosen(list(self._paths))
            event.accept()
            return
        if self._chosen and event.key() == Qt.Key.Key_Delete:
            self._remove_paths(self._chosen_in_order())
            event.accept()
            return
        if self._chosen and event.key() == Qt.Key.Key_Escape:
            self._set_chosen([])
            event.accept()
            return
        super().keyPressEvent(event)

    # ------------------------------------------------------------ 粘贴（2026-11-24）

    def can_paste(self) -> bool:
        """剪贴板上有这个框收得下的东西：本机文件；库里的文件（框收库里的文件时）；只有一张截图（框收截图时）。"""
        from ui.widgets.paste_files import clipboard_files, has_clipboard_image

        rows, paths = clipboard_files()
        if paths or (rows and callable(self.library_handler)):
            return True
        return bool(self.takes_images and not rows and has_clipboard_image())

    def paste_clipboard(self) -> str:
        """右键「粘贴」：剪贴板上的文件（或只有一张截图时那张图）交给 `paste_handler`。那一句结果也发 `notice`。"""
        from ui.widgets.paste_files import clipboard_files, clipboard_image

        if not callable(self.paste_handler):
            return ""
        rows, paths = clipboard_files()
        if rows and not callable(self.library_handler):
            rows = []
        image = clipboard_image() if (self.takes_images and not rows and not paths) else None
        if not rows and not paths and image is None:
            return ""
        said = str(self.paste_handler(rows, paths, image) or "")
        if said:
            self.notice.emit(said)
        return said

    def _paste_actions(self) -> list:
        """右键菜单里接在后面的那几项（`activity.save_as.popup` 的 `extra`）：设了 `paste_handler` 才有「粘贴」。"""
        if not callable(self.paste_handler):
            return []
        return [(PASTE, self.can_paste(), self.paste_clipboard)]

    def show_box_menu(self, pos: QPoint | None = None) -> None:
        """右键框的空白处：「粘贴」（剪贴板上没有收得下的东西时灰着）。没设 `paste_handler` 不弹。
        **这个菜单进了 `main.py --selftest` 的菜单闸门**。"""
        if not callable(self.paste_handler):
            return
        menu = QMenu(self)
        menu.setObjectName("dropBoxMenu")
        act = menu.addAction(PASTE)
        act.setEnabled(self.can_paste())
        act.triggered.connect(lambda _c=False: self.paste_clipboard())
        if pos is None:
            pos = self.mapToGlobal(self.rect().center())
        if not self.exec_menus:
            self.last_menu = menu
            return
        try:
            menu.exec(pos)
        finally:
            try:
                menu.deleteLater()
            except RuntimeError:
                pass

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        if callable(self.paste_handler):
            self.show_box_menu(event.globalPos())
            event.accept()
            return
        super().contextMenuEvent(event)

    # ------------------------------------------------------------ 拖出去

    def drag_mime(self, path) -> QMimeData:
        """按住一行拖起来时递出去的 mime：系统级的文件 URL + 文件名文本 + 本应用自己那一条。
        `path` 可以是一条，也可以是选中的几条（2026-11-28：本应用那一条一行一份，`discard_zones.box_file_paths` 拆）。"""
        paths = [str(path)] if isinstance(path, str) else [str(p) for p in path]
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(p) for p in paths])
        mime.setText("\n".join(self.display_name(p) for p in paths))
        mime.setData(BOX_MIME, "\n".join(paths).encode("utf-8"))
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
        """按住一行拖出了起拖距离。阻塞到松手；带子与别的框回 Move 才拿掉，资源管理器回 Copy 留着。
        按住的是选中的那几份之一时，选中的几份一起拖（2026-11-28）；不在选中里的只拖它，并先只选它（同资源管理器）。"""
        here = next((p for p in self._paths if _same_path(p, path)), None)
        if here is None:
            return
        chosen = self._chosen_in_order()
        if len(chosen) > 1 and here in chosen:
            paths = chosen
        else:
            paths = [here]
            self._set_chosen(paths)
            self._anchor = here
        drag = QDrag(self)
        drag.setMimeData(self.drag_mime(paths))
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
        self._after_drag(paths, result)

    def _after_drag(self, path, result) -> None:
        """拖放结束：对方回了 Move 才把拖出去的那一份（或那几份）拿掉（判据只在这里）。"""
        if result == Qt.DropAction.MoveAction:
            self._remove_paths([path] if isinstance(path, str) else list(path))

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
                if event.button() == Qt.MouseButton.RightButton and callable(self.paste_handler):
                    return True             # 右键是框的菜单（ContextMenu 那一下弹），不当成「点了这个框」
                self._set_chosen([])        # 点在空白处：不选（同资源管理器），照旧弹框的菜单
                self.clicked.emit()
                return True
            if et == QEvent.Type.ContextMenu and callable(self.paste_handler):
                self.show_box_menu(event.globalPos())
                return True
            if et == QEvent.Type.Resize:
                self._relayout_rows()
        return super().eventFilter(obj, event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._set_chosen([])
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
            paths = [u.toLocalFile() for u in mime.urls() if u.isLocalFile()] or box_file_paths(mime)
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
        self._note_rows_height()

    def _show_empty(self) -> None:
        self._chosen, self._anchor = [], ""
        self._list.clear()
        self._list.hide()
        self._place_hint(True)
        self._set_state("")
        self._note_rows_height()

    def _note_rows_height(self) -> None:
        """清单里那几行加起来的高度变了就发 `rows_resized`（页面重定框区的高）。没变不发——宽度不变的重排一天几百次。"""
        total = sum(self._list.item(i).sizeHint().height() for i in range(self._list.count()))
        if total != self._rows_height:
            self._rows_height = total
            self.rows_resized.emit()

    def wanted_height(self) -> int:
        """把清单里每一行都摆出来、不用在框里滚动，这个框要多高（2026-11-09）。没有文件、框没露出来回 0。

        框里的东西（标题、状态、说明行、「临时信息」）占多高按框此刻的样子量（框高减清单高）——
        清单竖向是 Ignored，拿到的就是剩下的那些，所以这一减正好是清单以外的全部。页面拿它定那一排框有多高
        （`CheckActivity._fit_box_area`），框自己不改自己的高。"""
        if not self._paths or self._list.isHidden() or not self.isVisible() or not self._list.count():
            return 0
        chrome = max(0, self.height() - self._list.height())
        return chrome + self._rows_height + self._list.frameWidth() * 2 + T.px(2)

    def _show_pending(self) -> None:
        """还没读之前先把文件名摆出来——拖完一片空白，人会以为没收到。"""
        from bll.check import orchestrate

        self.set_result(orchestrate.box_reading(len(self._paths)),
                        [(p, "") for p in self._paths])

    def _relayout_rows(self) -> None:
        """按清单此刻的宽度给每一行定高：名字会折行，`setItemWidget` 的行不会自己按宽度算高。"""
        width = self._list.viewport().width()
        for i in range(self._list.count()):
            item = self._list.item(i)
            row = self._list.itemWidget(item)
            if row is None:
                continue
            row.ensurePolished()
            hint = row.sizeHint()
            h = hint.height()
            if width > 0 and row.hasHeightForWidth():
                # 取大的那个：文件名下面有选表 / 选页那一格时，只按折行算的高度会把按钮下沿裁掉（2026-10-21 截图实见）
                h = max(row.heightForWidth(width), row.minimumSizeHint().height(), hint.height())
            if getattr(row, "picker", None) is not None:
                # 清单每一项上下各有一截内边距与一道底线（check.qss 的 #checkDropList::item），行控件拿到的比这里给的矮
                # 那么多——不补上，那一格的下沿就被裁掉
                h += T.px(3) * 2 + 1
            item.setSizeHint(QSize(max(0, width), h))
        self._note_rows_height()
