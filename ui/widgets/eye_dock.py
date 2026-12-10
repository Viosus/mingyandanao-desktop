"""点了泡之后冒出来的那个小窗口：明言AI / 整理 / 核对三个小页面（2026-09-23 用户拍板；
2026-09-25 随眼睛浮到桌面上，多一个「半屏」）。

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
1. 借着的时候，那一页上就少了这几件。所以**一旦有人要去那一页**（侧栏、AI 跳转、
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
   ——借了他正看着的那一页当场空掉一块。（2026-09-25 起「工作区正停在它上面」那一半只在主窗口
   摆在桌面上时成立：主窗口最小化了，那一页谁都看不见，照借；主窗口一恢复就还回去，见 `EyeController`。）
6. **借整理 / 核对那几件时，那一页的弹窗与菜单挂到这扇小窗上**（`page.dialog_host = self`，
   页面那边一律 `self.dialog_parent()`）：页面本身还在主窗口里，只有几件被借过来——不改的话，
   从小窗口里点出来的对话框挂在主窗口名下，主窗口最小化着时它可能压根不露面、或者被小窗口盖住。
7. **借整理页那几件时告诉它「借走了」**（`page.set_compact_chrome(True)`，还回去时 `False`）。
   2026-09-27 用户拍板 #16「只留功能、不留说明文字」时，这一下是把小窗里的说明文字收掉、整页上留着；
   **2026-09-28 铁律 12 之后整页上也一句说明都不写了，两副面孔的字一样**，这一下只剩「记一笔借没借」
   （整理页 `_compact`），不收也不放任何字。调用照留：借还的先后与原先一样，放在 `_Loan` 还完之后。
   为什么转不了 / 转出来什么 / 进行到哪照旧写在借来的提示条上，小窗自己的 `_note` 对这一页一个字不写。
8. **小窗自己的字只有名字与结果**（2026-09-28 铁律 12）：几颗键的悬停全删了（「在工作台打开」「核对」
   「增加核对框」「改文件重核」键上有字，不另配说明）；收起键的悬停就是「收起」（原先接「按 Esc 也一样」）；
   `_note` 只说浮层自己那一下的结果（借不到、加了几个框、这一次没出结果），不说「再点一次」这类下一步；
   框里的文件变了只写「N 份文件」（原先「等你点「核对」」）。

**2026-09-25 它从「中央控件的无布局子控件」改成眼睛名下的窗口**（D2、D5）。原先那句
「顶层的非模态窗不跟着主窗口走、会进任务栏与 Alt-Tab」**作废**：不跟着主窗口走正是现在要的
（主窗口最小化了它还在桌面上），工具窗（Tool）也不进任务栏。**「`Qt.Popup` 会抓走键盘」那条理由
照旧成立**——所以它是可以拿焦点的工具窗，绝不是 Popup，也不设「不抢焦点」「显示时不激活」
（那样小会话框里打不了字）。「挂在眼睛身上会被圆形遮罩裁掉」也作废：眼睛没有遮罩了，挂在它名下是
有意的——跟着它活、跟着它死、永远摆在它上面。
它**不透明**（D5）：半屏那么大一扇半透明窗、里面还在流式出字，Win7 上每重画一次都要推一整张
分层位图。**小窗那一种是圆角、但不是画出来的，是切出来的**（2026-09-26 用户拍板「只给无边框的
顶层窗切圆角」）：`window_corners.round_corners`——Win11 请合成器切，别处退回遮罩（边不抗锯齿），
`showEvent` 与 `resizeEvent` 各切一次（遮罩是按此刻的大小切的，半屏换回小窗、屏幕换了都要重切）。
半屏那一种贴着屏幕右边、占满整高，是直角（`square_corners`），只在左边留一道细线。

**两种样子**（`mode`）：`compact` 是摆在眼睛头上的小窗；`half` 是眼睛那块屏可用区的右半边、
占满整高（主窗口最小化时双击眼睛开的那个对话）。

**不点外面就关**：这一层里要放文件、要打字，点一下旁边的表格就关掉会让人抓狂。
关它有四条明路：「收起」、Esc、再点一次同一个泡、Alt+F4（`closeEvent` 照样把借的东西还回去）。

**页头只有整理 / 核对才有**：明言AI 那一页自带一条面板头（`ai_panel_header.py`，归对话页所有，
借进来时切成 dock 模式——那里有「在工作台打开」与收这扇小窗的「收起」）。两条页头叠在一起，
人分不清点的是哪一条。

**「新建订单文件夹」那一个不借东西**（2026-10-08 用户：「在眼睛悬浮气泡的功能列表里面加一个新建订单文件夹
的功能，也是小窗口，有放文件的框和几个可填项的文本框」）：资源页的「新建订单」（原「新建合同号」）是模态框，借不出来，
所以壳层养着一块面板（`activity/eye_new_folder.NewFolderPanel`，业务全走 bll，那边文件头写着）、
经 `page_getter("new_folder")` 交过来；这里只把它整块摆进正文、关的时候拿下来藏着（`_own_panel`），
不走 `_Loan`。页头那颗「在工作台打开」对它不露（没有对应的那一页；建成之后面板上有自己的「打开文件夹」）。

**整理页「要转的文件」框底下的「临时信息」小文本框（2026-10-05）**长在那个框里面，借框时跟着一起借走、
一起还回来，字原样在（框只有一个对象，不另抄一份）。给那个框压的下限加上它占的那一截
（`CheckDropBox.notes_room`）——不加的话三行高的小文本框把文件清单挤成一条缝（实测 8px）。
加了之后缺省 400×600 里产物那一栏整个落到首屏下面（复核实测：要滚 110px，原先 20px），所以
**转出来一份就把小窗滚到产物那一栏**（`_watch_products`，盯那张表的 rowsInserted，还回去时断开）。

纯文字，无 emoji 无象形字符（铁律 5）；图标只从 `line_icons` 取。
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

from bll import errtext
from bll.version import AI_NAME
from bll.widgets.theme import T
from ui.styles.loader import refresh_style, set_btn_role, wire_button_cursors
from ui.widgets import eye_geometry as geo
from ui.widgets.line_icons import IconButton
from ui.widgets.window_corners import round_corners, square_corners

#: 浮层默认多大。真配置在 `config/ui.yaml` 的 `eye.panel`（铁律 4），**这里必须有同样一份缺省**
#: ——升级上来的机器那份 ui.yaml 是当初写出来的，新加的键一行都读不到，
#: 不给代码层缺省就是「浮层在老机器上开出来是个 0×0 的点」而且一句话不说
#: （这个坑本仓踩过六次，最近一次是格式页的 excel_layouts）。
#: `half_ratio` / `half_min_width`（2026-09-25）：半屏那一种占屏幕宽的几成、最窄多宽。
PANEL_DEFAULT = {"width": 400, "height": 600, "min_box_height": 150, "min_box_rows": 4,
                 "half_ratio": 0.5, "half_min_width": 420}

#: 放文件的框至少摆得下几份文件（`eye.panel.min_box_rows`）的上下限：少于 3 行等于没压（铁律 13），
#: 写得太大小窗一开整屏都是空框
_BOX_ROWS_RANGE = (3, 20)

#: 半屏占几成的上下限（写歪了的夹进来：太窄没法读，太宽就把整块屏都盖了）
_HALF_RATIO_RANGE = (0.3, 0.9)

#: 小窗那一种切圆角的半径（像素）。**不过 `T.px`**：base.qss 里 `#eyeDock` 的 `border-radius: 10px`
#: 不随字号缩放（loader 只缩 font-size / min-height / max-height），遮罩要切得和它一样大
#: ——切大了，QSS 画的那 1px 描边在四个角上会被遮罩裁掉。快速跳转那扇窗同一个数。
CORNER_RADIUS = 10

#: 两种样子
MODES = ("compact", "half")

#: 标题栏上写什么（也是这扇小窗的窗口标题）。key 与 `eye_bubbles.BUBBLES` 里除「工作台」之外那几个一致。
#: `new_folder`（2026-10-08）不是借来的页面，是壳层养着的一块面板（`activity/eye_new_folder.py`），
#: 由 `page_getter("new_folder")` 交过来，见文件头末节。
_TITLE = {"chat": AI_NAME, "format": "整理", "check": "核对", "new_folder": "新建订单文件夹"}

#: 不是借来的、整块摆进来的那几个（还的时候只拿下来藏着，不走 `_Loan`）
_OWN_PANELS = ("new_folder",)

#: 借不到东西时那句话的开头（后面接具体原因）
_CANT = "这个小窗口暂时开不了："

#: 出了没想到的错时给用户的那一句。**异常原文只进日志**（铁律 6）——
#: 谁把页面上某个控件改个名，`compact_parts` 当场 AttributeError，
#: 底栏就会写「'FormatActivity' object has no attribute '_src_box_w'」（复核实测）。
#: 只说开不了与原因（铁律 12：原先后面接「到工作台打开那一页一样能用」，是下一步）
_CANT_UNKNOWN = "这个小窗口暂时开不了：这一页的几件东西借不出来"

#: 放文件的那几个框在浮层里的最小高度**由配置给**（`eye.panel.min_box_height`，铁律 4），
#: 上面 `PANEL_DEFAULT` 里有同样一份代码层缺省。
#:
#: 为什么非压这个下限不可：框里那张文件清单是 `(Expanding, Ignored)`——它本来就指望外面
#: 给高度。一放文件、空框提示被 `set_result` 藏起来，整个框的 sizeHint 与 minimumSizeHint
#: 双双塌成 52px，**跟里面装了几份文件无关**，于是清单高度是 0：放了哪几份、每份是什么、
#: 为什么没读，一个字都不画（2026-09-23 对抗式复核实测，还截了图）。
#: **只有显式 `setMinimumHeight` 撑得动**——给里面那张清单设最小高度不行，
#: 竖向 `Ignored` 那条路上 layout 照旧只给 52（复核实跑验过，别往那个方向修）。

#: 借东西时会挂上 `dialog_host` 的那几页（对话页是整页借过来的，它自己就在这扇窗里，不用挂）
_DIALOG_HOST_PAGES = ("format", "check")


def _panel_setting(got: dict, name: str):
    """按缺省值的类型读 `eye.panel` 的一格；写歪了给缺省。"""
    default = PANEL_DEFAULT[name]
    raw = got.get(name, default)
    try:
        if isinstance(raw, bool):
            return default
        if isinstance(default, float):
            value = float(raw)
            if value != value:          # NaN
                return default
            lo, hi = _HALF_RATIO_RANGE
            return max(lo, min(hi, value))
        return int(raw)
    except (TypeError, ValueError, OverflowError):   # yaml 的 .inf 读出来是无穷大
        return default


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
    """小窗口本体：眼睛名下一扇能拿焦点的工具窗（D2、D5）。"""

    #: 浮层关掉了（壳层据此把对话那一格补回来、让眼睛回来）
    closed = Signal()
    #: 「在工作台打开」：请壳层切到这一页（值是页面 key）
    open_page = Signal(str)
    #: 换了样子（值是 "compact" / "half"）：半屏开着时眼睛让开（D7）
    mode_changed = Signal(str)

    def __init__(self, page_getter: Callable[[str], QWidget | None],
                 owner: QWidget | None = None, *, screens_provider=None) -> None:
        # **能拿焦点的工具窗**：不设「不抢焦点」「显示时不激活」，更不是 Popup（会抓走键盘）
        super().__init__(owner, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.setObjectName("eyeDock")
        self.setProperty("dockMode", "compact")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self._page_getter = page_getter
        self._screens_provider = screens_provider
        self._key = ""
        self._mode = "compact"
        #: 这扇窗的角此刻是怎么来的："dwm" / "mask"（小窗那一种圆角由谁切）、"square"（半屏直角）、
        #: "none"（还没显示过）。程序自己只写不读；用例与排查看它（原先的 `corner_style()` 只有用例在调，
        #: 2026-10-06 删了，查法在 `tests/probes_shell.py`）。
        self._corner_style = "none"
        #: 冲着哪只眼睛开的（摆位用）
        self._eye: QWidget | None = owner
        self._loans: list[_Loan] = []
        #: 借核对页的框时把它的自动核对关掉了没有（还回去时要原样打开）
        self._auto_check_off = False
        #: 借整理页那几件时把它的说明文字收掉了没有（`set_compact_chrome`，还回去时要放回）
        self._format_compact = False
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
        #: 整理小窗盯着的「转出来的文件」那张表：(它的 model, 那一栏)；没盯就是 None（2026-10-05）
        self._products_watch = None
        # 小窗里的 Ctrl+V 收文件交给借着的那一页（整理 / 核对 / 明言AI；2026-10-13，ui/widgets/paste_files）
        from ui.widgets.paste_files import PasteFiles

        self._paste_files = PasteFiles(self, lambda: self._page_getter(self._key) if self._key else None)
        #: 配置里说这个浮层多大（开的时候读一次；屏幕变了不再翻配置文件）
        self._want_size = None
        #: 整块摆进来的面板（「新建订单文件夹」，不是借的；没有就是 None）
        self._own_panel: QWidget | None = None

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(12), T.px(10), T.px(12), T.px(10))
        col.setSpacing(T.px(8))
        self._col = col

        # 页头：只有整理 / 核对才露出来（明言AI 那一页自带面板头，见文件头）
        self._head = QWidget(self)
        self._head.setObjectName("eyeDockHead")
        head = QHBoxLayout(self._head)
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(T.px(6))
        self._title = QLabel("")
        self._title.setObjectName("eyeDockTitle")
        head.addWidget(self._title)
        head.addStretch()
        self._full_btn = QPushButton("在工作台打开")
        set_btn_role(self._full_btn, "ghost")
        self._full_btn.clicked.connect(self._on_open_full)
        head.addWidget(self._full_btn)
        self._close_btn = IconButton("collapse", label="收起")
        self._close_btn.clicked.connect(self.close_dock)
        head.addWidget(self._close_btn)
        col.addWidget(self._head)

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
        # 这条上写的是那一下的结果与进度（转不了的原因、转出来什么、做到哪），闲着时是空的（铁律 12）
        self._foot = QHBoxLayout()
        self._foot.setContentsMargins(0, 0, 0, 0)
        self._foot.setSpacing(T.px(6))
        col.addLayout(self._foot)

        # 浮层自己的一句话：只说浮层自己那一下的结果（借不到、加了几个框、这一次没出结果）。
        # 页面那条提示条是借来的，说的是业务，两条不抢话。闲着时藏着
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

    def mode(self) -> str:
        """现在是哪种样子：compact（眼睛头上的小窗）/ half（屏幕右半边）。"""
        return self._mode

    def open_for(self, key: str, eye: QWidget | None = None, *, mode: str = "compact") -> str:
        """开某一个小页面。返回一句中文（壳层拿去写底栏，主窗口最小化时由眼睛说）。

        再点一次同一个泡、同一种样子 = 收起（人点了两下同一个泡，第二下想的是「收起来」）；
        同一个、换一种样子 = 只换样子，不关（双击眼睛把小对话窗撑成半屏，里面的话一句不丢）。
        """
        mode = mode if mode in MODES else "compact"
        title = _TITLE.get(key, key)
        if eye is not None:
            self._eye = eye
        if self._key == key:
            if self._mode == mode:
                self.close_dock()
                return f"「{title}」小窗口已经收起来了。"
            self.set_mode(mode)
            self._bring_up(key)
            return f"「{title}」已经换成半屏。" if mode == "half" else f"「{title}」已经换成小窗口。"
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
        self._title.setText(title)
        self.setWindowTitle(title)
        self._head.setVisible(key != "chat")
        # 「在工作台打开」只给借来的那两页（新建订单文件夹没有对应的一页）
        self._full_btn.setVisible(key not in _OWN_PANELS)
        # 对话页整页借进来、自带面板头：四周不留边，对话铺满这扇窗（留着 12 像素就是一圈框，
        # 像是把一个页面摆在另一个页面里）；整理 / 核对那几件照旧留边
        if key == "chat":
            self._col.setContentsMargins(0, 0, 0, 0)
            self._col.setSpacing(0)
        else:
            self._col.setContentsMargins(T.px(12), T.px(10), T.px(12), T.px(10))
            self._col.setSpacing(T.px(8))
        wire_button_cursors(self)
        self._mode = ""                 # 让 set_mode 当成一次真的换样子（量尺寸、摆位、发信号）
        self.set_mode(mode)
        self.show()
        self._bring_up(key)
        return f"已经打开「{title}」小窗口。"

    def _bring_up(self, key: str) -> None:
        """抬到前面、拿焦点；对话那一页把光标放进输入框。"""
        self.raise_()
        self.activateWindow()
        if key == "chat":
            # 焦点要在**摆出来之后**才放得进去：`focus_input` 自己有一条
            # 「看不见就不放」的守卫（宽度为 0 时放了也没用）
            page = self._page_getter("chat")
            put = getattr(page, "focus_input", None)
            if callable(put):
                put()

    def set_mode(self, mode: str) -> None:
        """换样子：量尺寸、摆位置、发 `mode_changed`。"""
        mode = mode if mode in MODES else "compact"
        changed = mode != self._mode
        self._mode = mode
        self.setProperty("dockMode", mode)
        refresh_style(self)
        self._apply_size(reread=True)
        self._place()
        # 大小没变时 resizeEvent 不来，角还是上一种样子的：这里再切一次（藏着的窗由 showEvent 切）
        self._apply_corners()
        if changed:
            self.mode_changed.emit(mode)

    def _apply_corners(self) -> None:
        """小窗那一种切圆角，半屏那一种还原直角（贴着屏幕边，圆角会露出一道缝）。

        藏着的时候不切：`winId()` 会提前把原生窗建出来，而 `showEvent` 反正会再切一次。
        """
        if self.isHidden():
            return
        if self._mode == "half":
            square_corners(self)
            self._corner_style = "square"
        else:
            # 半径不过 `T.px`：base.qss 里 `#eyeDock` 的 `border-radius: 10px` 不随字号缩放
            # （loader 只缩 font-size / min-height / max-height），遮罩切得比它大，
            # QSS 画的那 1px 描边在四个角上就被裁掉了
            self._corner_style = round_corners(self, CORNER_RADIUS)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._apply_corners()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        # 遮罩是按此刻的大小切的，窗变了它不跟着变：半屏换回小窗、屏幕换了都要重切
        self._apply_corners()

    def close_dock(self) -> None:
        """收起来，并把借走的东西原样放回去。"""
        was = self._key
        self._give_back_all()
        self._key = ""
        self.hide()
        if was:
            self.closed.emit()

    def closeEvent(self, event) -> None:  # noqa: N802
        """Alt+F4 / 别处调了 close()：照样把借走的东西还回去（不然那一页从此缺一块）。"""
        self.close_dock()
        event.accept()

    def reclamp(self) -> None:
        """屏幕变了（插拔屏、任务栏挪了）：按新的可用区重算大小与位置。

        2026-09-25 起它挂在屏幕变化上，不再挂在主窗口的 resize 上——浮层不属于主窗口了。
        """
        if not self.is_open():
            return
        self._apply_size()
        if self._mode == "half":
            self._place()
        else:
            self.move(self._clamped(self.x(), self.y()))

    # ---------------------------------------------------------------- 摆位

    def _area(self) -> QRect:
        """这扇小窗该待在哪块屏的可用区里：眼睛那块；没有眼睛就按自己现在压着的那块。"""
        eye = self._eye
        getter = getattr(eye, "area", None)
        if callable(getter):
            try:
                return QRect(getter())
            except RuntimeError:
                pass
        provider = self._screens_provider or geo.live_screens
        try:
            screens = list(provider() or [])
        except Exception:  # noqa: BLE001
            screens = []
        got = geo.pick_area(screens, at=self.geometry().center())
        return QRect(got[1]) if got is not None else QRect(0, 0, 1280, 720)

    def _place(self) -> None:
        area = self._area()
        if self._mode == "half":
            self.setGeometry(geo.half_rect(area, self._half_ratio(), T.px(self._half_min_width())))
            return
        eye = self._eye
        gap = T.px(10)
        if eye is not None and hasattr(eye, "body_geometry"):
            try:
                anchor = eye.body_geometry()
            except RuntimeError:
                anchor = None
        else:
            anchor = QRect(eye.geometry()) if eye is not None else None
        if anchor is not None:
            pos = geo.above_or_below(area, anchor, self.size(), gap, T.px(4))
            if QRect(pos, self.size()).intersects(anchor):
                # 上下都放不下、钳回屏内时压在了眼睛上（1600×900 及更小的屏上实测：眼睛只剩 4px 一条露着，
                # 双击开半屏、右键「显示主窗口」都点不到了，P7 复核）——改摆到眼睛旁边
                pos, _side = geo.beside(area, anchor, self.size(), gap, T.px(4))
            self.move(pos)
        else:
            self.move(self._clamped(area.x() + area.width() - self.width() - gap,
                                    area.y() + area.height() - self.height() - gap))

    def _clamped(self, x: int, y: int) -> QPoint:
        return geo.clamp_pos(self._area(), self.size(), x, y, T.px(4))

    def _panel(self) -> dict:
        return getattr(self, "_want_size", None) or dict(PANEL_DEFAULT)

    def _box_min_h(self) -> int:
        """放文件的框在浮层里至少多高（配置给，代码层有同样的缺省）。"""
        try:
            return T.px(int(self._panel().get("min_box_height", PANEL_DEFAULT["min_box_height"])))
        except (TypeError, ValueError, OverflowError):   # yaml 的 .inf 读出来是无穷大
            return T.px(PANEL_DEFAULT["min_box_height"])

    def _box_rows(self) -> int:
        """放文件的框至少摆得下几份文件（`eye.panel.min_box_rows`，缺省 4，夹在 3～20）。"""
        try:
            rows = int(self._panel().get("min_box_rows", PANEL_DEFAULT["min_box_rows"]))
        except (TypeError, ValueError, OverflowError):
            rows = PANEL_DEFAULT["min_box_rows"]
        lo, hi = _BOX_ROWS_RANGE
        return max(lo, min(hi, rows))

    def _box_floor(self, widget: QWidget, *, notes: bool = True) -> int:
        """一个放文件的框在小窗里压多高（2026-12-07）：照眼前字号摆得下 `_box_rows()` 份文件，
        老的 `min_box_height` 当保底；整理那个框底下长着「临时信息」，再加上它那一截（`notes`）。
        不是放文件的框（「转出来的文件」那一栏）只有 `min_box_height`。字号在小窗开着时换了，下一次开窗重量。"""
        floor = self._box_min_h()
        rows = getattr(widget, "rows_room", None)
        if callable(rows):
            try:
                floor = max(floor, int(rows(self._box_rows())))
            except (TypeError, ValueError, RuntimeError):
                pass
        room = getattr(widget, "notes_room", None) if notes else None
        return floor + (int(room()) if callable(room) else 0)

    def _half_ratio(self) -> float:
        value = self._panel().get("half_ratio", PANEL_DEFAULT["half_ratio"])
        return value if isinstance(value, float) else float(PANEL_DEFAULT["half_ratio"])

    def _half_min_width(self) -> int:
        try:
            return max(0, int(self._panel().get("half_min_width", PANEL_DEFAULT["half_min_width"])))
        except (TypeError, ValueError, OverflowError):   # yaml 的 .inf 读出来是无穷大
            return int(PANEL_DEFAULT["half_min_width"])

    def _apply_size(self, *, reread: bool = False) -> None:
        """按配置（或记下来的那一份）定大小，再按眼睛那块屏的可用区收上限。

        `reread=False` 时**不碰配置文件**：开浮层那一下读一次就够（2026-09-23 对抗式复核：
        原先挂在窗口 resize 上，拖一次窗口边框就是几十次读盘）。半屏那一种的大小由 `_place`
        按可用区算，这里只管小窗那一种。
        """
        want = getattr(self, "_want_size", None)
        if want is None or reread:
            want = dict(PANEL_DEFAULT)
            try:
                from bll.config import load_ui_config

                got = ((load_ui_config() or {}).get("eye") or {}).get("panel") or {}
                if isinstance(got, dict):
                    for name in PANEL_DEFAULT:
                        if name in got:
                            want[name] = _panel_setting(got, name)
            except Exception:  # noqa: BLE001 - 配置读不出/写歪了就用缺省，不该让浮层开不出来
                want = dict(PANEL_DEFAULT)
            self._want_size = want
        if self._mode == "half":
            return
        # 配置里写了个负数或 0 也不能让浮层开成一个看不见的点（那就成了「点了没反应」）：
        # 先夹到下限，再按可用区收上限
        try:
            w = max(T.px(240), T.px(int(want.get("width") or PANEL_DEFAULT["width"])))
            h = max(T.px(200), T.px(int(want.get("height") or PANEL_DEFAULT["height"])))
        except (TypeError, ValueError, OverflowError):   # yaml 的 .inf 读出来是无穷大
            w, h = T.px(PANEL_DEFAULT["width"]), T.px(PANEL_DEFAULT["height"])
        area = self._area()
        if area.width() > 0:
            pad = T.px(8)
            w = min(w, max(T.px(240), area.width() - pad * 2))
            h = min(h, max(T.px(200), area.height() - pad * 2))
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
        if self._own_panel is not None:
            # 整块摆进来的面板：拿下来藏着（爹仍是正文那块，跟着这扇窗活；下次开再摆回来，字原样在）
            try:
                self._body_col.removeWidget(self._own_panel)
                self._own_panel.hide()
            except RuntimeError:
                pass            # 已经销毁（关窗时）
            self._own_panel = None
        if self._format_compact:
            # 告诉整理页「还回来了」（文件头第 7 条：2026-09-28 起这一下只记一笔借没借，不再放回任何字）。
            # **放在还完之后**：它一抛，东西也已经还成了
            self._format_compact = False
            page = self._page_getter("format")
            restore = getattr(page, "set_compact_chrome", None)
            if callable(restore):
                try:
                    restore(False)
                except RuntimeError:
                    pass        # 页面已经销毁（关主窗口时）
        # 借的时候挂上的弹窗归属摘掉（2026-09-25）：东西还回去了，那一页的对话框又该挂回它自己名下
        for key in _DIALOG_HOST_PAGES:
            owner = self._page_getter(key)
            if owner is not None and getattr(owner, "dialog_host", None) is self:
                owner.dialog_host = None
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
            # （那一页的规矩是「放下就自动核对」）。不补这一下的话，人放进去的单据一次都没被核过，
            # 也没有一个字说过（2026-09-23 对抗式复核实跑逮到）。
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
        if self._products_watch is not None:
            # 「转出来的文件」那张表是页面的长命控件：开一次接一次而不断开，还回去之后页面上
            # 每转出一份都会去滚一扇早就收起来的小窗
            try:
                self._products_watch[0].rowsInserted.disconnect(self._on_product_added)
            except (RuntimeError, TypeError):
                pass
            self._products_watch = None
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
        if key in _OWN_PANELS:
            return self._mount_own(page)
        return f"「{key}」没有小页面。"

    # ---- 新建订单文件夹（2026-10-08，见文件头末节）----

    def _mount_own(self, panel: QWidget) -> str:
        """整块摆进正文。面板自己的爹从此是正文那块（还的时候只拿下来藏着）。"""
        self._body_col.addWidget(panel, 1)
        panel.show()
        self._own_panel = panel
        prepare = getattr(panel, "prepare", None)
        if callable(prepare):
            prepare()
        return ""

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
            return "整理页没有可以借出来的那几件控件。"
        # 放文件的框与产物那一栏**要分到高度**（stretch），中间那一栏按自己的个头摆；
        # 末尾**不留空撑**——留了的话多出来的高度全给空撑，两个框只拿到 sizeHint，
        # 框里那张文件清单就是 0 高（见 `_borrow` 的 min_height 那段）
        # 「要转的文件」框底下长着「临时信息」小文本框（2026-10-05）：下限加上它占的那一截，
        # 文件清单分到的高度才与原先一样（不加的话清单被挤成 8px，同下限那条要治的病）
        # 2026-12-07 起「要转的文件」框照字号摆得下四份文件（`_box_floor`），原先 150 像素只露两份
        for i, widget in enumerate(body):
            floor = self._box_floor(widget)
            self._borrow(widget, self._body_col,
                         stretch=(3, 0, 2)[i] if i < 3 else 0,
                         min_height=floor if i in (0, 2) else 0)
        for i, widget in enumerate(foot):
            self._borrow(widget, self._foot, stretch=1 if i == 0 else 0)
        if len(body) > 2:
            self._watch_products(body[2])
        # 从这扇小窗里点出来的对话框与菜单挂在它名下（见文件头第 6 条）
        page.dialog_host = self
        # 借完告诉它「借走了」（见文件头第 7 条：2026-09-28 起只是记一笔，不收任何字——整页本来就不写说明）。
        # 小窗自己的 `_note` 对这一页一个字不写——页面那条提示条借来了，两条不抢话
        compact = getattr(page, "set_compact_chrome", None)
        if callable(compact):
            # 先记「开过」再开：开到一半抛了，`open_for` 的兜底会把借走的还回去，
            # 还的时候照这个旗关一次（关对没开的是空操作）
            self._format_compact = True
            compact(True)
        return ""

    def _watch_products(self, panel: QWidget) -> None:
        """转出来一份，就把小窗滚到「转出来的文件」那一栏（2026-10-05 复核改）。

        「要转的文件」框多了临时信息那一截之后，缺省 400×600 的小窗里产物那一栏整个落在首屏下面
        （复核实测：要往下滚 110px，原先 20px）——人点了转换，转出来的那一行摆在看不见的地方。
        不靠压缩临时信息或产物栏的下限去抢那几十像素：那两样少了都是「看不全」；
        转出来那一刻把它滚进视野，产物出现在人眼前。只认那一栏里那张表的「多了一行」：
        产物只在真转成了的时候才往里加（`format_activity._add_product`），别的时候不会滚。
        """
        from PySide6.QtWidgets import QTableWidget

        table = panel.findChild(QTableWidget)
        model = table.model() if table is not None else None
        if model is None:
            return
        model.rowsInserted.connect(self._on_product_added)
        self._products_watch = (model, panel)

    def _on_product_added(self, *_args) -> None:
        watch = self._products_watch
        if watch is None:
            return
        try:
            self._scroll.ensureWidgetVisible(watch[1], 0, 0)
        except RuntimeError:
            pass            # 那一栏已经销毁（关主窗口时）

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
            self._borrow(box, icol, stretch=1, min_height=self._box_floor(box, notes=False))
            self._wire_box(box)
        keys = QHBoxLayout()
        keys.setSpacing(T.px(6))
        # 键上有字，不另配悬停说明（铁律 12）
        self._run_btn = QPushButton("核对")
        set_btn_role(self._run_btn, "primary")
        self._run_btn.clicked.connect(self._on_run_check)
        keys.addWidget(self._run_btn)
        # 「增加核对框」是浮层自己的一颗，但干的是页面那件事（`add_box`）——
        # **不借页面那颗**：它按下去会把新框插进页面自己那一排（此刻正藏着），
        # 人在浮层里点了，新框却出现在看不见的地方，看着就像点了没反应。
        add_btn = QPushButton("增加核对框")
        set_btn_role(add_btn, "ghost")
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
        # 从这扇小窗里点出来的对话框与菜单挂在它名下（见文件头第 6 条）
        page.dialog_host = self
        # 「怎么用」的话哪儿都不写（2026-09-28 铁律 12：页面 `set_auto_box_check` 换模式时也不再换上一句用法）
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
        没人在读却说正在读，是本仓最不想再有的那种假话。只写几份文件（事实），不接「等你点「核对」」（铁律 12）。"""
        box = self.sender()
        if box is None or not hasattr(box, "paths"):
            return
        paths = list(box.paths())
        self._boxes_dirty = True
        if paths:
            # `set_result` 收的是路径（名字由框自己按登记的原名翻，2026-09-27 起）
            box.set_result(f"{len(paths)} 份文件", [(p, "") for p in paths])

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
            # 同第一批框一样压下限（原先新加的框没压，一放文件清单就塌成 0 高）
            self._borrow(box, self._box_col, index=self._after_last_box(box),
                         min_height=self._box_floor(box, notes=False))
        except RuntimeError as exc:
            self._say(f"新框加出来了，但没能摆进这个小页面：{errtext.said(exc)}")
            return
        self._wire_box(box)
        # 只说结果（铁律 12：原先接「框与框之间两两都会比对」，是说明）
        self._say(f"已经加到 {len(self._parts_of(page).get('boxes') or [])} 个框")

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
            return
        # 跑起来了：页面提示条上那句「AI 正在看这些文件…要十几秒到一分钟」没借过来，小窗上只剩一个圈在转
        # （2026-09-27 复核实跑）——把它摆到说明行上，人知道在等什么
        hint = getattr(page, "current_hint", None)
        self._say(str(hint() or "") if callable(hint) else "")

    def _on_check_done(self, ok: bool) -> None:
        """页面跑完一次按框核对。成了才换成报告那一面——没成就留在框这一面，
        让人看得见自己放进去的是什么（页面那条提示条已经说了为什么）。"""
        if self._key != "check" or self._report is None or self._inputs is None:
            return
        if not ok:
            # 「下面那行」在页面上，小窗里没有——原因照页面提示条上那句说（2026-09-27 复核）
            page = self._page_getter("check")
            hint = getattr(page, "current_hint", None)
            why = str(hint() or "") if callable(hint) else ""
            self._say(("这一次没有出结果：" + why) if why else "这一次没有出结果。")
            return
        self._boxes_dirty = False
        self._inputs.hide()
        self._report.show()
        self._say("")

    def _on_back_to_boxes(self) -> None:
        # 回到框那一面，一个字不说（铁律 12：原先「换完文件再点一次「核对」…」是下一步）
        if self._report is None or self._inputs is None:
            return
        self._report.hide()
        self._inputs.show()
        self._say("")

    # ---------------------------------------------------------------- 杂

    def _on_open_full(self) -> None:
        key = self._key
        self.close_dock()
        if key:
            self.open_page.emit(key)
