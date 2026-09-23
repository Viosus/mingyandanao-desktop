"""点了泡之后冒出来的那个小浮层：对话 / 格式 / 核对三个小页面（2026-09-23 用户拍板）。

用户原话（同一条里的三句）：
- 「点击对话的时候会出现一个小会话框，大概就和一般的网页客服 ai 差不多，里面可以放文件，
  可以问，它也会直接给输出的文件。」
- 「点击格式的时候会出现一个框可以放文件进去，下面是转成什么格式的选择框，
  以及选中格式后的额外框和转换规则按键。同样这个也是和会话框一样比较小的一个页面。」
- 「点击核对的时候会出现两个框和一个核对键和一个添加核对框键，点击以后这些框和键都会消失，
  而是变成一段核对完的报告。这也是小页面。」

**做法是「借」，不是「再写一个」。**
--------------------------------------------------------------------
这三件事应用里本来就都有，而且每一件背后都压着一年攒下来的判据：格式页那棵分派树
（`_on_confirm` + `_options_for` + `_convert_blocked` 合计约 300 行，读六样页面状态）、
核对页的报告与计数（`CheckTally`、`report_text.build_lines`、双击跳原件）、对话页的
九个事件槽与挂起回灌时序。**照着抄一份摆进浮层，就是给同一件事造第二份判据**——
本仓为这件事吃过太多次亏（`pdf_scale.is_scale_pair` 与 `sheets` 那一对、
「判档改了读的那侧没跟着改」那两次），修了一处另一处还错着，而错的那一处一句话都不说。

所以浮层**一件业务逻辑都不做**：它把真正的页面控件从那一页上摘下来、竖着摆进自己身上，
关掉时原样放回去。这正是 `ui/widgets/page_window.py`（双开窗口）已经认过的那条路
——「把页面控件搬家，不是新建一份」——只是这里搬的是页面里的**几件**，不是整页，
所以浮层能做得很小，而不是 600px 起步的一整页。

由此白捡的（没有一样是浮层自己写的）：方向确认窗、逐格核对窗、缺漏确认窗、
「为什么不能转」的那句话、停止键、转圈、词表没装上的提示、报告的行号与双击跳原件、
确认卡片与回灌、做好的文件卡片。

**代价说在明处，别绕过**：
1. 借着的时候，那一页上就少了这几件。所以**一旦有人要去那一页**（阶段条、AI 跳转、
   双开窗口、「在工作台打开」），壳层必须先把东西还回去（`MainWindow._return_dock_for`）。
2. **一次只借一份**：同一个控件不可能同时在两个地方，所以开第二个浮层前先关掉第一个。
3. 借核对页那几个框时**把它的自动核对关掉**（`set_auto_box_check(False)`）：那一页的规矩是
   「拖进框就自动对」，而用户在这个小页面上明确要一个「核对」键；不关的话，放一份扫描件
   进去就会先花几十秒打一次视觉模型，人还没点任何东西。还回去时原样打开，
   **并把「在这儿放进去却一次没核过」的那几份交回它自己的规矩去跑**。
4. 借报告时**把那一页的分区与级别筛选解开**（`show_whole_report(True)`）：分区那三颗键
   留在藏着的页面上，浮层里一颗都没有，不解开的话报告自己许诺「下面逐条摆出来」的那十几行
   一条都不摆（真文件实跑：30 行藏了 7 行），而借来的「复制核对报告」出的又是完整的
   ——同一个小页面上屏幕与剪贴板对不上。还回去复位，**但只复位人挑的那几样**：
   `_severities` 是「这一次跑出来的发现有哪些级别」，还它就是拿旧的去配新的。
5. **那一页正摆在人眼前时（开在单独窗口里、或工作区正停在它上面）不借**，如实说一句
   ——借了他正看着的那一页当场空掉一块。

浮层是**中央控件的无布局子控件**（与眼睛、说话气泡同一个爹），不是顶层窗口：
顶层的非模态窗不跟着主窗口走、会进任务栏与 Alt-Tab，`Qt.Popup` 又会抓走键盘（那样小
会话框里打不了字）。挂在眼睛身上更不行——眼睛 44×44 且带圆形遮罩，挂上去会被裁掉。

**不点外面就关**：这一层里要放文件、要打字，点一下旁边的表格就关掉会让人抓狂。
关它有三条明路：标题栏的「收起」、Esc、再点一次同一个泡。（四个泡那一层是点外面就收的，
那一层没有任何输入。）

纯文字，无 emoji 无象形字符（铁律 5）。
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.styles.loader import mark_card, set_btn_role, wire_button_cursors

#: 浮层默认多大。真配置在 `config/ui.yaml` 的 `eye.panel`（铁律 4），**这里必须有同样一份缺省**
#: ——升级上来的机器那份 ui.yaml 是当初写出来的，新加的键一行都读不到，
#: 不给代码层缺省就是「浮层在老机器上开出来是个 0×0 的点」而且一句话不说
#: （这个坑本仓踩过六次，最近一次是格式页的 excel_layouts）。
PANEL_DEFAULT = {"width": 400, "height": 600, "min_box_height": 150}

#: 标题栏上写什么。key 与 `eye_bubbles.BUBBLES` 前三个一致。
_TITLE = {"chat": "对话", "format": "转格式", "check": "核对"}

#: 借不到东西时那句话的开头（后面接具体原因）
_CANT = "这个小页面暂时开不了："

#: 出了没想到的错时给用户的那一句。**异常原文只进日志**（铁律 6）——
#: 谁把页面上某个控件改个名，`compact_parts` 当场 AttributeError，
#: 底栏就会写「'FormatActivity' object has no attribute '_src_box_w'」（复核实测）。
_CANT_UNKNOWN = ("这个小页面暂时开不了：这一页的几件东西借不出来。"
                 "到工作台打开那一页一样能用。")

#: 放文件的那几个框在浮层里的最小高度**由配置给**（`eye.panel.min_box_height`，铁律 4），
#: 上面 `PANEL_DEFAULT` 里有同样一份代码层缺省。
#:
#: 为什么非压这个下限不可：框里那张文件清单是 `(Expanding, Ignored)`——它本来就指望外面
#: 给高度。一放文件、空框提示被 `set_result` 藏起来，整个框的 sizeHint 与 minimumSizeHint
#: 双双塌成 52px，**跟里面装了几份文件无关**，于是清单高度是 0：放了哪几份、每份是什么、
#: 为什么没读，一个字都不画（2026-09-23 对抗式复核实测，还截了图）。
#: **只有显式 `setMinimumHeight` 撑得动**——给里面那张清单设最小高度不行，
#: 竖向 `Ignored` 那条路上 layout 照旧只给 52（复核实跑验过，别往那个方向修）。


class _Loan:
    """借走一个控件，并记下它原来在哪一格，好原样还回去。

    只认 `QBoxLayout`（横竖两种都是它的子类）——要借的那几件全在 QBoxLayout 里。
    认不出原位的**一律不借**（`capture` 返回 None）：借了还不回去，那一页就从此少一块，
    而人会以为功能没了（`page_window` 那三条踩点里最要紧的一条就是「关窗必须交还」）。
    """

    __slots__ = ("widget", "layout", "index", "stretch", "hidden", "min_h")

    def __init__(self, widget: QWidget, layout: QBoxLayout, index: int,
                 stretch: int, hidden: bool) -> None:
        self.widget = widget
        self.layout = layout
        self.index = index
        self.stretch = stretch
        self.hidden = hidden
        #: 借走之前它的最小高度。浮层会给几个框压一个下限（见 `_borrow` 的 min_height），
        #: 还回去时得原样恢复——那是页面的尺寸，不是浮层的
        self.min_h = widget.minimumHeight()

    @classmethod
    def capture(cls, widget: QWidget | None) -> "_Loan | None":
        parent = widget.parentWidget() if widget is not None else None
        if widget is None or parent is None or parent.layout() is None:
            return None
        stack = [parent.layout()]
        while stack:
            lay = stack.pop()
            for i in range(lay.count()):
                item = lay.itemAt(i)
                if item is None:
                    continue
                if item.widget() is widget:
                    if not isinstance(lay, QBoxLayout):
                        return None
                    return cls(widget, lay, i, lay.stretch(i), widget.isHidden())
                sub = item.layout()
                if sub is not None:
                    stack.append(sub)
        return None

    def give_back(self) -> None:
        """放回原来那一格。

        两条都不能省：
        - **stretch 要一起还**，不然那一页的分栏比例就变了（格式页那三个框是 4:3:4）；
        - **藏没藏按现在这一刻算**，不按借走那一刻算——借出去这段时间里页面自己可能
          把它藏了或亮了（`_sync_convert_choices` 就一直在管「存为本单料单」露不露），
          还回去按老状态摆，就等于替页面做了一个它没做的决定。
        """
        widget = self.widget
        hidden_now = widget.isHidden()
        old = widget.parentWidget()
        if old is not None and old.layout() is not None:
            old.layout().removeWidget(widget)
        widget.setMinimumHeight(self.min_h)
        index = min(self.index, self.layout.count())
        self.layout.insertWidget(index, widget, self.stretch)
        # setParent 会把控件变成隐藏的，所以这一句非有不可
        widget.setVisible(not hidden_now)


class EyeDock(QFrame):
    """小浮层本体。父控件应是主窗口的中央控件（与眼睛同一个爹）。"""

    #: 浮层关掉了（壳层据此同步眼睛与阶段条）
    closed = Signal()
    #: 「在工作台打开」：请壳层切到这一页（值是页面 key）
    open_page = Signal(str)

    def __init__(self, page_getter: Callable[[str], QWidget | None],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("eyeDock")
        mark_card(self)
        self._page_getter = page_getter
        self._key = ""
        self._loans: list[_Loan] = []
        #: 借核对页的框时把它的自动核对关掉了没有（还回去时要原样打开）
        self._auto_check_off = False
        #: 借着的时候把那一页的报告筛选解开了没有（还回去要复位）
        self._report_unfiltered = False
        #: 框里的文件在浮层里改过、而这一次还没核对过
        self._boxes_dirty = False
        #: 核对那一页的两副面孔：放文件的那些 / 核对完的报告
        self._inputs: QWidget | None = None
        self._report: QWidget | None = None
        self._box_col: QBoxLayout | None = None
        self._run_btn: QPushButton | None = None
        #: 接过 changed 的那几个核对框。**借来的框是页面的长命控件**，
        #: 开一次接一次而不断开的话，开三次浮层就会连着触发三遍
        self._wired_boxes: list = []
        #: 接过的那个「跑完了」信号（接过才断，没接过也断会打一行 RuntimeWarning）
        self._check_signal = None
        #: 配置里说这个浮层多大（开的时候读一次；resize 不再翻配置文件）
        self._want_size = None

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(12), T.px(10), T.px(12), T.px(10))
        col.setSpacing(T.px(8))

        head = QHBoxLayout()
        head.setSpacing(T.px(6))
        self._title = QLabel("")
        self._title.setObjectName("eyeDockTitle")
        head.addWidget(self._title)
        head.addStretch()
        self._full_btn = QPushButton("在工作台打开")
        set_btn_role(self._full_btn, "ghost")
        self._full_btn.setToolTip("把这几件东西放回它原来那一页，并切到那一页去——"
                                  "地方大，能看见的东西也更多")
        self._full_btn.clicked.connect(self._on_open_full)
        head.addWidget(self._full_btn)
        self._close_btn = QPushButton("收起")
        set_btn_role(self._close_btn, "muted")
        self._close_btn.setToolTip("收起这个小页面（按 Esc 也一样）")
        self._close_btn.clicked.connect(self.close_dock)
        head.addWidget(self._close_btn)
        col.addLayout(head)

        # 正文：能滚。格式那个小页面竖着摆三个框，600px 高常常摆不下，
        # 不让它滚的话最底下那个框会被挤成一条缝（挤没了等于没有）。
        self._scroll = QScrollArea()
        self._scroll.setObjectName("eyeDockScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._body = QWidget()
        self._body.setObjectName("eyeDockBody")
        self._body_col = QVBoxLayout(self._body)
        self._body_col.setContentsMargins(0, 0, 0, 0)
        self._body_col.setSpacing(T.px(8))
        self._scroll.setWidget(self._body)
        col.addWidget(self._scroll, stretch=1)

        # 借来的提示条与停止键摆这一行：在滚动区**外面**，正文滚到哪儿它都看得见。
        # 「按钮灰着却不说为什么」是铁律 6 点名最糟的那种，而那句为什么就写在这条上。
        self._foot = QHBoxLayout()
        self._foot.setContentsMargins(0, 0, 0, 0)
        self._foot.setSpacing(T.px(6))
        col.addLayout(self._foot)

        # 浮层自己的一句话：只说浮层自己的事（借不到、等你点核对）。
        # 页面那条提示条是借来的，说的是业务，两条不抢话。
        self._note = QLabel("")
        self._note.setObjectName("eyeDockNote")
        self._note.setWordWrap(True)
        self._note.hide()
        col.addWidget(self._note)

        # Esc 收起。**限定在浮层里**（WidgetWithChildren）：不抢全局 Esc，
        # 焦点不在浮层里的时候按 Esc 与这儿无关。
        esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        esc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        esc.activated.connect(self.close_dock)

        wire_button_cursors(self)
        self.hide()

    # ---------------------------------------------------------------- 对外

    def current_key(self) -> str:
        """现在开着哪一个（没开返回空串）。"""
        return self._key

    def is_open(self) -> bool:
        return bool(self._key)

    def open_for(self, key: str, eye: QWidget | None = None) -> str:
        """开某一个小页面。返回一句中文（壳层拿去写底栏）。

        再点一次同一个泡 = 收起（人点了两下同一个泡，第二下想的是「收起来」）。
        """
        if self._key == key:
            self.close_dock()
            return f"「{_TITLE.get(key, key)}」小页面已经收起来了。"
        self.close_dock()
        page = self._page_getter(key)
        if page is None:
            return f"{_CANT}没有叫「{key}」的页面。"
        try:
            why = self._mount(key, page)
        except Exception as exc:        # noqa: BLE001 - 借不到不能把整个界面带崩
            import sys
            import traceback

            # 异常原文与堆栈**只进日志**，界面上给中文人话（铁律 6）
            print(f"[eye_dock] 开「{key}」小页面时借控件失败: {exc!r}",
                  file=sys.stderr, flush=True)
            traceback.print_exc()
            self._give_back_all()
            return _CANT_UNKNOWN
        if why:
            self._give_back_all()
            return f"{_CANT}{why}"
        self._key = key
        self._title.setText(_TITLE.get(key, key))
        wire_button_cursors(self)
        self._apply_size(reread=True)
        self.place_near(eye)
        self.show()
        self.raise_()
        if key == "chat":
            # 焦点要在**摆出来之后**才放得进去：`focus_input` 自己有一条
            # 「看不见就不放」的守卫（宽度为 0 时放了也没用）
            put = getattr(page, "focus_input", None)
            if callable(put):
                put()
        return f"已经打开「{_TITLE.get(key, key)}」小页面。"

    def close_dock(self) -> None:
        """收起来，并把借走的东西原样放回去。"""
        was = self._key
        self._give_back_all()
        self._key = ""
        self.hide()
        if was:
            self.closed.emit()

    def place_near(self, eye: QWidget | None) -> None:
        """摆在眼睛旁边：优先摆在它头上，摆不下就往下、往边上挪，恒钳进可视区。"""
        parent = self.parentWidget()
        if parent is None:
            return
        w, h = self.width(), self.height()
        gap = T.px(10)
        if eye is not None:
            eye_rect = QRect(eye.pos(), eye.size())
            x = eye_rect.center().x() - w // 2
            y = eye_rect.top() - h - gap
            if y < gap:
                y = eye_rect.bottom() + gap
        else:
            x = parent.width() - w - gap
            y = parent.height() - h - gap
        self.move(self._clamped(x, y))

    def reclamp(self) -> None:
        """窗口大小变了。**先按新窗口重算大小再钳位**——窗口比浮层还小的时候，
        只挪不缩的话浮层会有一半在窗外，而那一半里可能正好是「确认转换」。"""
        if not self.is_open():
            return
        self._apply_size()
        self.move(self._clamped(self.x(), self.y()))

    # ---------------------------------------------------------------- 摆位

    def _clamped(self, x: int, y: int) -> QPoint:
        parent = self.parentWidget()
        if parent is None:
            return QPoint(int(x), int(y))
        pad = T.px(4)
        x = max(pad, min(int(x), max(pad, parent.width() - self.width() - pad)))
        y = max(pad, min(int(y), max(pad, parent.height() - self.height() - pad)))
        return QPoint(x, y)

    def _box_min_h(self) -> int:
        """放文件的框在浮层里至少多高（配置给，代码层有同样的缺省）。"""
        want = getattr(self, "_want_size", None) or PANEL_DEFAULT
        try:
            return T.px(int(want.get("min_box_height", PANEL_DEFAULT["min_box_height"])))
        except (TypeError, ValueError):
            return T.px(PANEL_DEFAULT["min_box_height"])

    def _apply_size(self, *, reread: bool = False) -> None:
        """按配置（或记下来的那一份）定大小，再按窗口收上限。

        `reread=False` 时**不碰配置文件**：`reclamp` 挂在窗口的 resizeEvent 上，
        拖一次窗口边框会来几十次，每次都去读一遍 ui.yaml 是白花的磁盘 IO
        （2026-09-23 对抗式复核点出来的）。开浮层那一下读一次就够。
        """
        want = getattr(self, "_want_size", None)
        if want is None or reread:
            want = dict(PANEL_DEFAULT)
            try:
                from bll.config import load_ui_config

                got = ((load_ui_config() or {}).get("eye") or {}).get("panel") or {}
                for name in PANEL_DEFAULT:
                    if name in got:
                        want[name] = int(got[name])
            except (OSError, TypeError, ValueError):
                want = dict(PANEL_DEFAULT)  # 配置读不出/写歪了就用缺省，不该让浮层开不出来
            self._want_size = want
        # 配置里写了个负数或 0 也不能让浮层开成一个看不见的点（那就成了「点了没反应」）：
        # 先夹到下限，再按窗口收上限
        w = max(T.px(240), T.px(int(want.get("width") or PANEL_DEFAULT["width"])))
        h = max(T.px(200), T.px(int(want.get("height") or PANEL_DEFAULT["height"])))
        parent = self.parentWidget()
        if parent is not None and parent.width() > 0:
            pad = T.px(8)
            w = min(w, max(T.px(240), parent.width() - pad * 2))
            h = min(h, max(T.px(200), parent.height() - pad * 2))
        self.resize(w, h)

    # ---------------------------------------------------------------- 借与还

    def _borrow(self, widget: QWidget | None, into: QBoxLayout, stretch: int = 0,
                index: int | None = None, min_height: int = 0) -> None:
        """把一件控件借过来摆进 `into`。借不到就抛，由 `open_for` 统一说人话。

        `min_height`：给放文件的那几个框压一个下限。`CheckDropBox` 里那张文件清单是
        `(Expanding, Ignored)`——**它本来就指望外面给高度**，在整页上由那一行的
        stretch 给足。竖着摆进浮层之后没人给，于是一放文件、提示文字被 `set_result`
        藏起来，整个框缩到 52px、清单高度变成 0：放了哪几份、每份读出了什么、
        为什么没读，一个字都看不见（2026-09-23 对抗式复核实测）。
        那几行恰恰是这条链上最要紧的交代通道，所以这里压一个下限，还回去时恢复原值。
        """
        loan = _Loan.capture(widget)
        if loan is None:
            raise RuntimeError("有一件控件认不出原来摆在哪儿，没敢借走")
        loan.layout.removeWidget(widget)
        self._loans.append(loan)
        if min_height:
            widget.setMinimumHeight(min_height)
        if index is None:
            into.addWidget(widget, stretch)
        else:
            into.insertWidget(index, widget, stretch)
        # addWidget 会重新认爹，而认爹那一下 Qt 把控件置成隐藏——所以这一句非有不可。
        # 原本就是显式藏起来的（「停止」「存为本单料单」这些）要接着藏着。
        widget.setVisible(not loan.hidden)

    def _give_back_all(self) -> None:
        # **倒着还**。每一件的下标是**借它那一刻**那条 layout 的实况（前面几件已经拿走了），
        # 所以这是一摞「撤销」：后借的先还，每一步看到的都正是它被借走时的样子。
        # 顺着还必错——核对页那一排是 [框1, 框2, 撑开的空白]，顺着还会把框 2 塞到空白后面，
        # 于是还回去之后那个框贴在最右边，而它的下标、stretch 看上去都还对。
        for loan in reversed(self._loans):
            try:
                loan.give_back()
            except RuntimeError:
                pass            # 控件已经销毁（关窗时）——还不回去也不该再抛
        self._loans = []
        page = self._page_getter("check")
        if self._report_unfiltered:
            whole = getattr(page, "show_whole_report", None)
            if callable(whole):
                whole(False)
            self._report_unfiltered = False
        if self._auto_check_off:
            setter = getattr(page, "set_auto_box_check", None)
            if callable(setter):
                setter(True)
            self._auto_check_off = False
            # **在浮层里放进去却一次都没核过的那几份，交回页面自己的规矩**
            # （那一页的规矩是「放下就自动核对」）。不补这一下的话：框上留着
            # 「等你点「核对」」而那一页根本没有这颗键，提示条同屏写着「放下就自动核对」
            # ——两句话互相打架，而人放进去的单据一次都没被核过，也没有一个字说过
            # （2026-09-23 对抗式复核实跑逮到）。
            if self._boxes_dirty:
                schedule = getattr(page, "recheck_soon", None)
                if callable(schedule) and any(
                        b.paths() for b in (self._parts_of(page).get("boxes") or [])):
                    schedule()
            self._boxes_dirty = False
        for box in self._wired_boxes:
            try:
                box.changed.disconnect(self._on_box_changed)
            except (RuntimeError, TypeError):
                pass
        self._wired_boxes = []
        if self._check_signal is not None:
            # 只断真接过的那一次：没接过也调 disconnect，PySide6 会打一行 RuntimeWarning
            try:
                self._check_signal.disconnect(self._on_check_done)
            except (RuntimeError, TypeError):
                pass
            self._check_signal = None
        for holder in (self._inputs, self._report):
            if holder is not None:
                holder.setParent(None)
                holder.deleteLater()
        self._inputs = None
        self._report = None
        self._run_btn = None
        self._box_col = None
        self._clear_layout(self._body_col)
        self._clear_layout(self._foot)
        self._say("")

    @staticmethod
    def _clear_layout(layout: QBoxLayout) -> None:
        """把这条 layout 里剩下的空格子（stretch、空子布局）清掉。控件此刻已经还回去了。"""
        while layout.count():
            item = layout.takeAt(0)
            sub = item.layout()
            if sub is not None:
                while sub.count():
                    sub.takeAt(0)

    def _say(self, text: str) -> None:
        self._note.setText(text or "")
        self._note.setVisible(bool(text))

    # ---------------------------------------------------------------- 三个小页面

    def _mount(self, key: str, page: QWidget) -> str:
        """把这一页要用的几件借过来摆好。返回空串 = 成功，否则是不能开的原因。"""
        if key == "chat":
            return self._mount_chat(page)
        if key == "format":
            return self._mount_format(page)
        if key == "check":
            return self._mount_check(page)
        return f"「{key}」没有小页面。"

    # ---- 对话 ----

    def _mount_chat(self, page: QWidget) -> str:
        """整页借过来。

        为什么是整页而不是「消息流 + 输入框」两件：对话页的 `ChatService`、
        本会话放进来了哪几份文件（`_session_files`）、挂起回灌的时序都挂在页面对象上，
        拆开就会出现两份。整页借过来则自始至终只有一个对象、一个会话、一份记忆
        ——2026-09-23 刚修好的「读错文件」不会以新形态回来。
        """
        self._borrow(page, self._body_col, stretch=1)
        return ""

    # ---- 格式 ----

    def _mount_format(self, page: QWidget) -> str:
        got = self._parts_of(page)
        body = list(got.get("body") or [])
        foot = list(got.get("foot") or [])
        if not body:
            return "格式页没有可以借出来的那几件控件。"
        # 放文件的框与产物那一栏**要分到高度**（stretch），中间那一栏按自己的个头摆；
        # 末尾**不留空撑**——留了的话多出来的高度全给空撑，两个框只拿到 sizeHint，
        # 框里那张文件清单就是 0 高（见 `_borrow` 的 min_height 那段）
        for i, widget in enumerate(body):
            self._borrow(widget, self._body_col,
                         stretch=(3, 0, 2)[i] if i < 3 else 0,
                         min_height=self._box_min_h() if i in (0, 2) else 0)
        for i, widget in enumerate(foot):
            self._borrow(widget, self._foot, stretch=1 if i == 0 else 0)
        return ""

    # ---- 核对 ----

    def _mount_check(self, page: QWidget) -> str:
        got = self._parts_of(page)
        boxes = list(got.get("boxes") or [])
        report = got.get("report")
        copy_btn = got.get("copy_btn")
        foot = list(got.get("foot") or [])
        if not boxes or report is None:
            return "核对页没有可以借出来的那几件控件。"

        # 自动核对先关掉：这个小页面上人要的是一个「核对」键（见文件头第 3 条）
        setter = getattr(page, "set_auto_box_check", None)
        if callable(setter):
            setter(False)
            self._auto_check_off = True
        # 整份报告都摆出来：分区那三颗键留在藏着的那一页上，浮层里一颗都没有，
        # 不解开筛选的话报告自己许诺「下面逐条摆出来」的那十几行一条都不摆
        whole = getattr(page, "show_whole_report", None)
        if callable(whole):
            whole(True)
            self._report_unfiltered = True

        # 第一面：几个框 + 「核对」+ 「增加核对框」
        self._inputs = QWidget(self._body)
        icol = QVBoxLayout(self._inputs)
        icol.setContentsMargins(0, 0, 0, 0)
        icol.setSpacing(T.px(8))
        self._box_col = icol
        for box in boxes:
            self._borrow(box, icol, stretch=1, min_height=self._box_min_h())
            self._wire_box(box)
        keys = QHBoxLayout()
        keys.setSpacing(T.px(6))
        self._run_btn = QPushButton("核对")
        set_btn_role(self._run_btn, "primary")
        self._run_btn.setToolTip("把框里的单据逐项比一遍。比完这些框和键会收起来，"
                                 "换成一段可以直接发出去的报告")
        self._run_btn.clicked.connect(self._on_run_check)
        keys.addWidget(self._run_btn)
        # 「增加核对框」是浮层自己的一颗，但干的是页面那件事（`add_box`）——
        # **不借页面那颗**：它按下去会把新框插进页面自己那一排（此刻正藏着），
        # 人在浮层里点了，新框却出现在看不见的地方，看着就像点了没反应。
        add_btn = QPushButton("增加核对框")
        set_btn_role(add_btn, "ghost")
        add_btn.setToolTip("再加一个框；框与框之间两两都会比对")
        add_btn.clicked.connect(self._on_add_box)
        keys.addWidget(add_btn)
        keys.addStretch()
        icol.addLayout(keys)
        self._body_col.addWidget(self._inputs, 1)

        # 第二面：核对完的那段报告
        self._report = QWidget(self._body)
        rcol = QVBoxLayout(self._report)
        rcol.setContentsMargins(0, 0, 0, 0)
        rcol.setSpacing(T.px(8))
        rkeys = QHBoxLayout()
        rkeys.setSpacing(T.px(6))
        back = QPushButton("改文件重核")
        set_btn_role(back, "ghost")
        back.setToolTip("回到上面那几个框，换文件或者加框，再点一次「核对」")
        back.clicked.connect(self._on_back_to_boxes)
        rkeys.addWidget(back)
        if copy_btn is not None:
            self._borrow(copy_btn, rkeys)
        rkeys.addStretch()
        rcol.addLayout(rkeys)
        self._borrow(report, rcol, stretch=1)
        self._body_col.addWidget(self._report, 1)
        self._report.hide()

        for i, widget in enumerate(foot):
            self._borrow(widget, self._foot, stretch=1 if i == 0 else 0)

        signal = getattr(page, "box_check_shown", None)
        if signal is not None:
            signal.connect(self._on_check_done)
            self._check_signal = signal
        # 「怎么用」那句话由页面自己说（`set_auto_box_check` 换模式时换掉它），
        # 浮层不在旁边再写一句——同一件事两行字，迟早有一行说错
        return ""

    @staticmethod
    def _parts_of(page: QWidget) -> dict:
        parts = getattr(page, "compact_parts", None)
        return dict(parts() or {}) if callable(parts) else {}

    def _wire_box(self, box) -> None:
        changed = getattr(box, "changed", None)
        if changed is None:
            return
        changed.connect(self._on_box_changed)
        self._wired_boxes.append(box)

    def _on_box_changed(self) -> None:
        """框里的文件变了。**这一页不自动跑**，所以框里那句「正在读…」得改掉——
        没人在读却说正在读，是本仓最不想再有的那种假话。"""
        box = self.sender()
        if box is None or not hasattr(box, "paths"):
            return
        paths = list(box.paths())
        self._boxes_dirty = True
        if paths:
            box.set_result(f"{len(paths)} 份文件，等你点「核对」",
                           [(box.display_name(p), "") for p in paths])

    def _after_last_box(self, new_box) -> int:
        """新框该插在这一列的第几格：最后一个还在页面名册上的框的后面。

        名册以页面为准（`compact_parts()["boxes"]`），不以浮层自己接过几个信号为准
        ——被人从菜单里去掉的框，浮层这边不会收到任何通知。
        """
        page = self._page_getter("check")
        alive = {id(b) for b in (self._parts_of(page).get("boxes") or [])}
        index = 0
        if self._box_col is None:
            return 0
        for i in range(self._box_col.count()):
            item = self._box_col.itemAt(i)
            widget = item.widget() if item is not None else None
            if widget is not None and widget is not new_box and id(widget) in alive:
                index = i + 1
        return index

    def _on_add_box(self) -> None:
        """再加一个框。**页面来加**（角色文字、两两比对那套规矩都在它那儿），
        加完把新框借到浮层这一列里——不然新框会留在页面那一排上，人看不见。"""
        page = self._page_getter("check")
        adder = getattr(page, "add_box", None)
        if not callable(adder) or self._inputs is None:
            self._say("这一页加不了框。")
            return
        box = adder(quiet=True)
        try:
            # 插在**最后一个还活着的框**后面。不能按「接过几个框」数：人在浮层里能从
            # 框自己的菜单里「去掉这个框」（`remove_box`），那时浮层这份计数不会跟着减，
            # 下一个新框就会插到「核对 / 增加核对框」那一排底下去
            # （2026-09-23 对抗式复核实跑逮到）。
            self._borrow(box, self._box_col, index=self._after_last_box(box))
        except RuntimeError as exc:
            self._say(f"新框加出来了，但没能摆进这个小页面：{exc}")
            return
        self._wire_box(box)
        self._say(f"已经加到 {len(self._parts_of(page).get('boxes') or [])} 个框。"
                  "框与框之间两两都会比对。")

    def _on_run_check(self) -> None:
        page = self._page_getter("check")
        runner = getattr(page, "run_box_check", None)
        if not callable(runner):
            self._say("核对跑不起来：这一页没有可用的核对入口。")
            return
        self._say("")
        said = runner()
        # **跑起来没有按状态判，别在返回的那句人话里找子串**——那句话改一个字，
        # 这儿就哑了（同本仓「两处各写一份判据」那一族）。没跑起来就把页面
        # 说的那句原话摆出来：框都空着、上一次还在跑，原因都在那句话里。
        running = getattr(page, "is_box_check_running", None)
        if not (callable(running) and running()):
            self._say(said)

    def _on_check_done(self, ok: bool) -> None:
        """页面跑完一次按框核对。成了才换成报告那一面——没成就留在框这一面，
        让人看得见自己放进去的是什么（页面那条提示条已经说了为什么）。"""
        if self._key != "check" or self._report is None or self._inputs is None:
            return
        if not ok:
            self._say("这一次没有出结果，下面那行说了为什么。")
            return
        self._boxes_dirty = False
        self._inputs.hide()
        self._report.show()
        self._say("")

    def _on_back_to_boxes(self) -> None:
        if self._report is None or self._inputs is None:
            return
        self._report.hide()
        self._inputs.show()
        self._say("换完文件再点一次「核对」。上面那份报告要重跑之后才会更新。")

    # ---------------------------------------------------------------- 杂

    def _on_open_full(self) -> None:
        key = self._key
        self.close_dock()
        if key:
            self.open_page.emit(key)
