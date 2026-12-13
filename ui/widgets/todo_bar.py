"""首页「待办事项」那一条（2026-09-27 第二轮 S5 #5）：只管画与交互，数据在 `activity/todo_feed.py`。

摆在会话框那截（「你还可以」+ 那行提示）与「订单文件夹」之间：一行表头（「待办事项」+ 未完成的数 +
拉会后待办时的转圈 + 「记一条待办」的加号 + 收起 / 展开的折角），下面是清单。

**清单在自己里面滚**（2026-12-12 用户第 7 条「待办显示的地方太小，有时滚不动」）：原先最多摆 8 条、其余收成一行字，
那一行点不动，多出来的那几条在首页上根本看不到。现在清单装在一个滚动区里（`homeTodoScroll`）：最多摆
`max_rows` 条（ui.yaml `home.todos.max_rows`，缺省 100），一屏露出 `visible_rows` 条那么高（缺省 8，不少于 3），
多的在清单里面滚；再多才收成「还有 N 条」，点它去侧栏「待办」页（`more_requested`）。首页「只有网格滚」那条规矩
从此有这一处例外：这个滚动区不包着网格，网格外面照旧一层滚动区都不套（`test_only_the_grid_scrolls` 照这样钉）。
重摆时清单滚到哪儿照留，焦点所在那一行原先在眼里就还在眼里（按各行高度自己算，不用 `ensureWidgetVisible`：
新建的行还没排版，拿缺省位置一算就把清单拽回顶上，2026-12-12 复核实跑）；原先就滚出去了的不拽回去。

**点一条**：有去处的（会后待办去会话记录那一场）去那一页；能改的（手写的、服务器上能改提醒的）开「改待办」小窗
（`edit_requested` 由页面接，`ui/widgets/todo_edit_dialog.py`）——**点一下不再等于勾掉它**（原先点手写那一条就勾掉、
首页只摆没做完的，那一条当场消失，人以为改不了）。勾掉只有勾选框与空格。右键一行弹「修改… / 完成（取消完成） /
清掉提醒时间 / 去会话记录 / 删除」（`build_row_menu`，页面 exec）。加的那一条回来换了真键（`follow_key`），焦点跟过去。

几条口径：
- **本件零 IO、零业务判据**：条目是 `bll.todos.model.TodoItem`，能不能勾由 `can_toggle()` 说、
  种类标签由 `model.tag_of()` 给（会后 / 手写；2026-10-12 拿掉了「卡住 / 进行中」那一种）、角标的数由 `open_count()` 算——
  这里只把它们摆出来（首页交来的是到点了、没做完的那几条，`TodoFeed.home_items`）；点了什么发信号，
  做什么（跳页、记勾、记一条、删一条）由页面决定。
- 收起 / 展开是一枚**图标键**（用户 #5 点名），不写字；收起了表头还在、角标照写数。记不记住由页面管：
  `toggled` 只在人点了那枚键时发，`set_collapsed` 不发——开机按配置摆的那一下不该写盘。
- 「记一条待办」：点加号露出一行输入框（表头下面、清单上面，**收起着也记得了**），回车记、Esc 取消；
  空的不记。
- 手写的那几条带一枚删除的图标键，常显、不做「悬停才露」：键盘上 Tab 得到，读屏也报得出。
  删不弹确认——一条手写的待办，删错了再写一条就是。
- 每一行能 Tab 到：回车 = 点它（`activated`），空格 = 勾 / 取消勾（只对能勾的）。
- 空着只写一句「没有待办」。数据那边给的 `note`（拉不到会后待办之类的原因）一句摆在底下、全文在
  悬停里，没有就藏起来——**有 note 时不写「没有待办」**：拉不到不等于没有。不写说明性的段落
  （用户点名去掉那类文字，结果只留一句）。
- 铁律 5：文字里一个图形字符都没有，加号 / 折角 / 垃圾桶全是 `line_icons` 画的。
- 铁律 12（2026-09-28）：图标键与勾选框的悬停、读屏名只写名字；输入框的占位只写「待办」
  （原先「写一条待办，回车记下」是在教人怎么用）；行与截短那一句的悬停是全文，算数据。
"""

from __future__ import annotations

from typing import List, Optional

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, Signal
from PySide6.QtWidgets import QApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from bll.todos.model import KIND_MEETING, TodoItem, open_count, tag_of
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.busy_spinner import BusySpinner
from ui.widgets.line_icons import IconButton
from ui.widgets.tips import bare_placeholder, data_tip, name_tip

#: 一屏露出几条那么高（多的在清单里面滚）与最多摆几条（再多收成「还有 N 条」）的代码缺省，
#: 与 `activity/home_actions.HOME_DEFAULT["todos"]` 的 `visible_rows` / `max_rows` 同值（首页照 ui.yaml 读了交进来，`set_limits`）
VISIBLE_ROWS = 8
MAX_ROWS = 100
#: 一条都没有时那一句（空状态只说事实）。名字不叫 EMPTY_* / *_TIP（护栏按名字认「说明」）
NONE_TEXT = "没有待办"
#: 「记一条待办」输入框的占位：字段名本身
ADD_PLACEHOLDER = "待办"
MORE_TEXT = "还有 {n} 条"
#: 几颗图标键与勾选框的名字（悬停与读屏名都是它）
ADD_NAME = "记一条待办"
COLLAPSE_NAME = "收起待办"
EXPAND_NAME = "展开待办"
REMOVE_NAME = "删掉这条待办"
CHECK_NAME = "完成"
#: 一行右键那几项的名字（同侧栏「待办」页那一份，`activity/todos_activity.show_tree_menu`）
MENU_EDIT = "修改…"
MENU_DONE = "完成"
MENU_UNDONE = "取消完成"
MENU_CLEAR_REMIND = "清掉提醒时间"
MENU_MEETING = "去会话记录"
MENU_REMOVE = "删除"


class _ElideLabel(QLabel):
    """放不下就在末尾收成省略号、全文在悬停里的一行字。

    不折行的 QLabel 最小宽度 = 整句话的宽度（首页 `_NoteLabel` 那条留档）：待办的标题带客户名、
    项目名，一长就把首页撑得比 AI 栏半屏时的工作区还宽。
    """

    def __init__(self, name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(name)
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def set_full_text(self, text: str) -> None:
        self._full = str(text or "")
        data_tip(self, self._full)          # 截短那一句的全文：数据
        self.updateGeometry()
        self._fit()

    def full_text(self) -> str:
        return self._full

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.fontMetrics().horizontalAdvance(self._full) + T.px(4),
                     super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(min(T.px(48), self.sizeHint().width()), super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        shown = self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight,
                                              max(1, self.width()))
        if shown != self.text():
            self.setText(shown)


class _AddEdit(QLineEdit):
    """「记一条待办」那行输入框：回车走 `returnPressed`（Qt 自带），Esc 发 `cancelled`。"""

    cancelled = Signal()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class _TodoRow(QFrame):
    """一条待办：[勾选框（能勾的才有）] 种类标签 标题 一句说明 [删除（手写的才有）]。

    整行能 Tab 到、能点：点 / 回车发 `activated`，空格勾。勾选框自己不要焦点——焦点在行上，
    空格就是它的开关，免得 Tab 一行要停两下。
    """

    activated = Signal(object)
    done_changed = Signal(str, bool)
    removed = Signal(str)
    #: 右键：(这一条, 屏幕上的点)
    menu_requested = Signal(object, QPoint)

    def __init__(self, item: TodoItem, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.item = item
        self.setObjectName("homeTodoRow")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setProperty("done", "true" if item.done else "false")
        self._pressed = False
        lay = QHBoxLayout(self)
        lay.setContentsMargins(T.px(6), T.px(3), T.px(4), T.px(3))
        lay.setSpacing(T.px(6))
        self._check: Optional[QCheckBox] = None
        if item.can_toggle():
            box = QCheckBox()
            box.setObjectName("homeTodoCheck")
            box.setChecked(bool(item.done))
            name_tip(box, CHECK_NAME)
            box.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            box.toggled.connect(self._on_toggled)
            lay.addWidget(box, 0, Qt.AlignmentFlag.AlignVCenter)
            self._check = box
        tag = QLabel(tag_of(item))
        tag.setObjectName("homeTodoTag")
        tag.setProperty("kind", str(item.kind or ""))
        lay.addWidget(tag, 0, Qt.AlignmentFlag.AlignVCenter)
        self._tag = tag
        self._title = _ElideLabel("homeTodoTitle")
        self._title.set_full_text(item.title)
        lay.addWidget(self._title, 3)
        self._detail: Optional[_ElideLabel] = None
        if item.detail:
            self._detail = _ElideLabel("homeTodoDetail")
            self._detail.set_full_text(item.detail)
            lay.addWidget(self._detail, 2)
        self._trash: Optional[IconButton] = None
        if item.can_edit():                       # 本机手写的、服务器上手加的能删；AI 提的只能勾
            self._trash = IconButton("trash", REMOVE_NAME, size=T.px(32), icon_size=T.px(20))
            self._trash.setObjectName("homeTodoRemove")
            self._trash.clicked.connect(self._on_remove_clicked)
            lay.addWidget(self._trash, 0, Qt.AlignmentFlag.AlignVCenter)
        data_tip(self, item.detail or item.title)        # 这一条的全文：数据
        self.setAccessibleName(f"{tag_of(item)}：{item.title}")

    # ---- 供页面与用例问的 ----

    def focus_children(self) -> List[QWidget]:
        """行里能拿键盘焦点的子件（Tab 顺序用）：勾选框本身 NoFocus（由行接空格），垃圾桶能 Tab 到。"""
        out: List[QWidget] = []
        for w in (self._check, self.remove_button()):
            if w is not None and w.focusPolicy() != Qt.FocusPolicy.NoFocus:
                out.append(w)
        return out

    def remove_button(self) -> Optional[IconButton]:
        return self._trash

    # ---- 交互 ----

    def _on_toggled(self, checked: bool) -> None:
        self.done_changed.emit(self.item.key, bool(checked))

    def _on_remove_clicked(self, *_args) -> None:
        self.removed.emit(self.item.key)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._pressed:
            self._pressed = False
            # `position()`：Qt6 的写法，Win7 那套垫片转成 `localPos()`（同 card_grid）
            if self.rect().contains(event.position().toPoint()):
                self.activated.emit(self.item)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self.menu_requested.emit(self.item, event.globalPos())
        event.accept()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat():
                self.activated.emit(self.item)
            event.accept()
            return
        if key == Qt.Key.Key_Space and self._check is not None:
            if not event.isAutoRepeat():
                self._check.toggle()
            event.accept()
            return
        super().keyPressEvent(event)


class TodoBar(QFrame):
    """首页的「待办事项」条。用法：`set_items(items, note)` 摆内容，几个信号往外报人做了什么。

    信号：
    - `toggled(bool)`：人点了收起 / 展开那枚键，值 = 收起了没有；
    - `activated(TodoItem)`：点了一条（鼠标或回车）——页面按它有没有去处、能不能改定做什么；
    - `done_changed(key, done)`：勾 / 取消勾了一条（勾选框、空格、右键「完成」）；
    - `added(title)`：在输入框里回车记了一条；
    - `removed(key)`：点了手写那条的删除（垃圾桶、右键「删除」）；
    - `edit_requested(TodoItem)`：右键「修改…」；
    - `remind_cleared(key)`：右键「清掉提醒时间」；
    - `menu_requested(TodoItem, QPoint)`：右键了一行（页面拿 `build_row_menu` 弹）；
    - `more_requested()`：点了「还有 N 条」。
    """

    toggled = Signal(bool)
    activated = Signal(object)
    done_changed = Signal(str, bool)
    added = Signal(str)
    removed = Signal(str)
    edit_requested = Signal(object)
    remind_cleared = Signal(str)
    menu_requested = Signal(object, QPoint)
    more_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("homeTodoBar")
        self._items: List[TodoItem] = []
        self._rows: List[_TodoRow] = []
        self._collapsed = False
        self._visible_rows = VISIBLE_ROWS
        self._max_rows = MAX_ROWS
        #: 加的那一条回来换了真键：老键对新键（焦点跟过去，`follow_key`）
        self._aliases: dict = {}
        #: 重摆之后清单要滚回到的位置（滚动范围排好之后放回去一次）
        self._restore_to: Optional[int] = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(T.px(10), T.px(6), T.px(10), T.px(6))
        outer.setSpacing(T.px(4))

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(T.px(6))
        self._title = QLabel("待办事项")
        self._title.setObjectName("homeSectionTitle")
        head.addWidget(self._title)
        self._badge = QLabel("")
        self._badge.setObjectName("homeCountBadge")
        self._badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._badge.hide()
        head.addWidget(self._badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self._spinner = BusySpinner(size=T.icon_px(14))
        head.addWidget(self._spinner, 0, Qt.AlignmentFlag.AlignVCenter)
        head.addStretch()
        self._add_btn = IconButton("plus", ADD_NAME, size=T.px(32), icon_size=T.px(20))
        self._add_btn.setObjectName("homeTodoAdd")
        self._add_btn.clicked.connect(self._on_add_clicked)
        head.addWidget(self._add_btn)
        self._toggle_btn = IconButton("chevron-up", COLLAPSE_NAME, size=T.px(32), icon_size=T.px(20))
        self._toggle_btn.setObjectName("homeTodoToggle")
        self._toggle_btn.clicked.connect(self._on_toggle_clicked)
        head.addWidget(self._toggle_btn)
        outer.addLayout(head)

        # 输入框在表头下面、清单上面：收起着也记得了
        self._editor = _AddEdit()
        self._editor.setObjectName("homeTodoInput")
        bare_placeholder(self._editor, ADD_PLACEHOLDER)
        self._editor.setClearButtonEnabled(False)
        self._editor.returnPressed.connect(self._commit_add)
        self._editor.cancelled.connect(self._cancel_add)
        self._editor.hide()
        outer.addWidget(self._editor)

        self._body = QWidget()
        self._body.setObjectName("homeTodoBody")
        body = QVBoxLayout(self._body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(T.px(2))
        # 清单在自己里面滚（见文件头）：一屏露出 `visible_rows` 条那么高，多的在这里面滚
        self._scroll = QScrollArea()
        self._scroll.setObjectName("homeTodoScroll")
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._rows_host = QWidget()
        self._rows_host.setObjectName("homeTodoRows")
        self._rows_lay = QVBoxLayout(self._rows_host)
        self._rows_lay.setContentsMargins(0, 0, 0, 0)
        self._rows_lay.setSpacing(T.px(2))
        self._rows_lay.addStretch(1)
        self._scroll.setWidget(self._rows_host)
        vbar = self._scroll.verticalScrollBar()
        vbar.rangeChanged.connect(self._on_range_changed)
        vbar.actionTriggered.connect(self._forget_restore)
        self._scroll.hide()
        body.addWidget(self._scroll)
        # 「还有 N 条」：最多摆的那么多条之外还有几条（数据），点它去侧栏「待办」页
        self._more = QPushButton("")
        self._more.setObjectName("homeTodoMore")
        set_btn_role(self._more, "ghost")
        self._more.clicked.connect(lambda _c=False: self.more_requested.emit())
        self._more.hide()
        body.addWidget(self._more, 0, Qt.AlignmentFlag.AlignLeft)
        self._empty = QLabel(NONE_TEXT)
        self._empty.setObjectName("homeTodoEmpty")
        body.addWidget(self._empty)
        self._note = _ElideLabel("homeTodoNote")
        self._note.hide()
        body.addWidget(self._note)
        outer.addWidget(self._body)

        wire_button_cursors(self)
        self.set_items([], "")

    # ---- 对外 ----

    def set_limits(self, visible_rows: int, max_rows: int) -> None:
        """一屏露出几条那么高（不少于 3，铁律 13）、最多摆几条（不少于一屏那么多）。首页照 ui.yaml 读了交进来。"""
        visible = max(3, int(visible_rows))
        most = max(visible, int(max_rows))
        if (visible, most) == (self._visible_rows, self._max_rows):
            return
        self._visible_rows, self._max_rows = visible, most
        self._row_signature = None                     # 摆的条数变了：下一次照新的上限重建
        self.set_items(self._items, self._note.full_text())

    def set_items(self, items, note: str = "") -> None:
        """摆这一批条目（最多 `max_rows` 条，多的写「还有 N 条」）；`note` 是数据那边的一句话。"""
        self._items = list(items or [])
        shown = self._items[:self._max_rows]
        # 行只在条目真变了才重建（复核实跑：取会后待办时每个进度回调都重摆一遍，行闪、焦点被甩掉，
        # 按到一半的勾在重建的行上落空）。签名 = 每行看得见的那几样
        signature = [(t.key, t.kind, t.title, t.detail, bool(t.done), bool(t.can_edit())) for t in shown]
        if signature != getattr(self, "_row_signature", None):
            focused_key = self._focused_row_key()
            # 焦点那一行重摆之前在不在眼里：在才在重摆之后把它留在眼里；原先就滚出去了的不拽回去
            keep_key = focused_key if focused_key and self._row_in_view(focused_key) else None
            if self._rows and self._restore_to is None:
                self._restore_to = int(self._scroll.verticalScrollBar().value())
            for row in self._rows:
                row.hide()
                self._rows_lay.removeWidget(row)
                row.setParent(None)
                row.deleteLater()
            # 换下来的行留一个引用到下一回：勾掉一条的那一下首页就把它摘了（2026-10-12 起首页只摆没做完的），
            # 正在发 toggled 的那颗勾选框不能在它自己的信号里被 Python 回收删掉，等 deleteLater 在下一拍收
            self._retired = list(self._rows)
            self._rows = []
            for i, item in enumerate(shown):
                row = _TodoRow(item, self._rows_host)
                row.activated.connect(self.activated.emit)
                row.done_changed.connect(self.done_changed.emit)
                row.removed.connect(self.removed.emit)
                row.menu_requested.connect(self.menu_requested.emit)
                self._rows_lay.insertWidget(i, row)
                self._rows.append(row)
            self._row_signature = signature
            self._chain_tab_order()
            self._fit_scroll()
            # 焦点那一行原先在眼里：按新各行的高度算它落在哪儿，要放回的位置挪到刚好露出它。
            # 不用 `ensureWidgetVisible`：新建的行这时还没排版、停在缺省位置，它会把清单整个拽回顶上（2026-12-12 复核实跑）
            if keep_key:
                base = self._restore_to
                if base is None:
                    base = int(self._scroll.verticalScrollBar().value())
                want = self._value_showing(self._aliases.get(keep_key, keep_key), base)
                if want is not None:
                    self._restore_to = want
            # 清单滚到哪儿照留：拆行、建行都还没排版，滚动条的范围还是老的，当场放回去；排完范围变了再放一次
            target = self._restore_to
            if target is not None:
                vbar = self._scroll.verticalScrollBar()
                vbar.setValue(min(target, vbar.maximum()))
                if vbar.maximum() >= target:
                    self._restore_to = None
            # 焦点跟着 key 走：勾一下、删一条之后焦点不许甩到页面上别的输入框里去（复核实跑：
            # 落到了 AI 输入框 / 侧栏搜索框，再按一下空格就打进去了）
            if focused_key is not None:
                self._restore_focus(focused_key)
        extra = len(self._items) - len(shown)
        self._more.setText(MORE_TEXT.format(n=extra) if extra > 0 else "")
        self._more.setVisible(extra > 0)
        text = str(note or "").strip()
        self._note.set_full_text(text)
        self._note.setVisible(bool(text))
        # 有 note（拉不到、没登录……）时不写「没有待办」：零条不等于没有
        self._empty.setVisible(not self._items and not text)
        n = open_count(self._items)
        self._badge.setText(str(n) if n > 0 else "")
        self._badge.setVisible(n > 0)
        wire_button_cursors(self)          # 新建的那几枚删除键也要有手型与按下的波纹

    def follow_key(self, old: str, new: str) -> None:
        """加的那一条回来换了真键：焦点所在那一行跟着换过去（数据那边 `key_moved`）。"""
        if old and new and old != new:
            self._aliases[str(old)] = str(new)
            if len(self._aliases) > 50:
                self._aliases.pop(next(iter(self._aliases)))

    def build_row_menu(self, item: Optional[TodoItem] = None) -> QMenu:
        """一行的右键菜单（页面负责 exec；没给条目时几项都灰着，自检从这里真弹一遍）。
        名字与侧栏「待办」页那一份一样（`todos_activity.show_tree_menu`），多一项「完成 / 取消完成」。"""
        menu = QMenu(self)
        editable = item is not None and item.can_edit()
        remindable = item is not None and item.can_remind()
        act = menu.addAction(MENU_EDIT, lambda i=item: self.edit_requested.emit(i))
        act.setEnabled(editable or remindable)
        done = bool(getattr(item, "done", False))
        act = menu.addAction(MENU_UNDONE if done else MENU_DONE,
                             lambda i=item, d=not done: self.done_changed.emit(i.key, d))
        act.setEnabled(item is not None and item.can_toggle())
        act = menu.addAction(MENU_CLEAR_REMIND, lambda i=item: self.remind_cleared.emit(i.key))
        act.setEnabled(remindable and bool(getattr(item, "remind_at", "")))
        act = menu.addAction(MENU_MEETING, lambda i=item: self.activated.emit(i))
        act.setEnabled(item is not None and item.kind == KIND_MEETING and bool(item.target))
        menu.addSeparator()
        act = menu.addAction(MENU_REMOVE, lambda i=item: self.removed.emit(i.key))
        act.setEnabled(editable)
        return menu

    def _fit_scroll(self) -> None:
        """清单那一块多高：露出的那几条（最多 `visible_rows` 条）加上行距；一条都没有就整块藏起来。"""
        rows = self._rows
        if not rows:
            self._scroll.hide()
            return
        gap = self._rows_lay.spacing()
        n = min(len(rows), self._visible_rows)
        height = sum(r.sizeHint().height() for r in rows[:n]) + gap * max(0, n - 1)
        if len(rows) > n:
            height += gap + max(T.px(6), rows[n].sizeHint().height() // 3)   # 露出下一条的一截：一眼看得出还能往下滚
        self._scroll.setFixedHeight(max(1, height))
        self._scroll.show()

    def _on_range_changed(self, _lo: int, hi: int) -> None:
        target = self._restore_to
        if target is None:
            return
        self._scroll.verticalScrollBar().setValue(min(int(target), int(hi)))
        if hi >= target:
            self._restore_to = None

    def _row_in_view(self, key: str) -> bool:
        """这一行此刻露没露在清单那一块里（露出一截也算）。拿的是重摆之前排好了的几何。"""
        vbar = self._scroll.verticalScrollBar()
        top, height = int(vbar.value()), self._scroll.viewport().height()
        for row in self._rows:
            if row.item.key == key:
                y = row.geometry().y()
                return row.isVisible() and y < top + height and y + row.geometry().height() > top
        return False

    def _value_showing(self, key: str, base: int) -> Optional[int]:
        """从 `base` 起滚多少刚好整行露出 `key` 那一行：各行高度照 sizeHint 加行距算（同 `_fit_scroll`），
        不等排版。没有这一行回 None。"""
        gap = self._rows_lay.spacing()
        y = 0
        for row in self._rows:
            h = row.sizeHint().height()
            if row.item.key == key:
                view = self._scroll.maximumHeight()          # `_fit_scroll` 刚设的固定高（没框、没横条：就是视口高）
                value = int(base)
                if y < value:
                    value = y
                elif y + h > value + view:
                    value = y + h - view
                return max(0, value)
            y += h + gap
        return None

    def _forget_restore(self, _action: int = 0) -> None:
        self._restore_to = None

    def changeEvent(self, event) -> None:  # noqa: N802 - 换字号 / 换主题：行高变了，清单那一块跟着重量
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange) and hasattr(self, "_scroll"):
            self._fit_scroll()

    def _focused_row_key(self) -> Optional[str]:
        """焦点此刻在哪一行里（行本身或它的勾选框 / 垃圾桶）；不在这条栏里返回 None。"""
        w = QApplication.focusWidget()
        while w is not None and w is not self:
            if isinstance(w, _TodoRow):
                return w.item.key
            w = w.parentWidget()
        if w is self:
            return ""                                  # 焦点在栏的头行上：重建后不动它
        return None

    def _restore_focus(self, key: str) -> None:
        if not key:
            return
        key = self._aliases.get(key, key)
        for row in self._rows:
            if row.item.key == key:
                # 只给焦点：滚到哪儿由 set_items 按原先在不在眼里算好了放回去（见 `_value_showing`）
                row.setFocus(Qt.FocusReason.OtherFocusReason)
                return
        # 那一行没了（删掉 / 做完滚出清单）：焦点回到栏的头行，不落到别处
        self._toggle_btn.setFocus(Qt.FocusReason.OtherFocusReason)

    def _chain_tab_order(self) -> None:
        """Tab 顺序：加号、收起键、然后逐行（行本身，再到行内能拿焦点的垃圾桶），别让新建的行排到整页最后。"""
        prev: QWidget = self._toggle_btn
        for row in self._rows:
            QWidget.setTabOrder(prev, row)
            prev = row
            for child in row.focus_children():
                QWidget.setTabOrder(prev, child)
                prev = child

    def items(self) -> List[TodoItem]:
        return list(self._items)

    def item_of(self, key: str) -> Optional[TodoItem]:
        """按 key 找这一批里的那一条（页面拿它认种类，不解析 key 的前缀）。"""
        for item in self._items:
            if item.key == key:
                return item
        return None

    def rows(self) -> List[_TodoRow]:
        """此刻摆出来的那几行（最多 `max_rows`）。"""
        return list(self._rows)

    def open_count(self) -> int:
        return open_count(self._items)

    def note_text(self) -> str:
        return self._note.full_text()

    def set_collapsed(self, collapsed: bool) -> None:
        """收起 / 展开清单。**不发 `toggled`**——那是人点了键才发的（见文件头）。"""
        self._collapsed = bool(collapsed)
        self._body.setVisible(not self._collapsed)
        self._toggle_btn.set_icon_name("chevron-down" if self._collapsed else "chevron-up")
        name_tip(self._toggle_btn, EXPAND_NAME if self._collapsed else COLLAPSE_NAME)

    def set_busy(self, busy: bool) -> None:
        """拉会后待办时表头转个圈；停了就藏。"""
        if busy:
            self._spinner.start()
        else:
            self._spinner.stop()

    def is_busy(self) -> bool:
        return self._spinner.is_spinning()

    def start_adding(self) -> None:
        """露出输入框并把光标放进去（= 点加号）。"""
        self._editor.show()
        self._editor.setFocus(Qt.FocusReason.OtherFocusReason)
        self._editor.selectAll()

    # ---- 内部 ----

    def _on_toggle_clicked(self, *_args) -> None:
        self.set_collapsed(not self._collapsed)
        self.toggled.emit(self._collapsed)

    def _on_add_clicked(self, *_args) -> None:
        self.start_adding()

    def _commit_add(self) -> None:
        text = self._editor.text().strip()
        self._editor.clear()
        self._editor.hide()
        self._add_btn.setFocus(Qt.FocusReason.OtherFocusReason)
        if text:
            self.added.emit(text)

    def _cancel_add(self) -> None:
        self._editor.clear()
        self._editor.hide()
        self._add_btn.setFocus(Qt.FocusReason.OtherFocusReason)
