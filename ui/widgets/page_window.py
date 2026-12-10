"""把一页「拎」到单独的窗口里（2026-09-16 用户：「现在没法左边开接单界面，右边开格式界面，
于是没法直接拖文件进去，这个 erpf 理应支持除了 ai 会话之外的双开窗口」）。

在此之前整个应用只有一个窗口：QSplitter 里摆着 [对话 | 索引 | 页面栈]，同一时刻只看得见一页，
于是「左边接单、右边格式、把文件从这边拖到那边」做不到——而拖文件本来就是这一页最主要的入口。

做法是**把页面控件搬家，不是新建一份**：从 `QStackedWidget` 里 `removeWidget` 之后换个爹，
关窗时原样放回去。所以不存在「两份状态对不上」——它自始至终是同一个对象，
`context_provider` / `navigate` / `stage_changed` 那几条线一根都不用重接。

**2026-09-28 起它和主窗口是同一套自绘窗框**（第三轮第 2 条「真无边框」，`ui/widgets/window_chrome.py`）：
顶上一条外壳灰的标题栏（中间能拖、双击最大化，右边自绘的最小化 / 最大化-还原 / 关闭），
Windows 那层标题与三颗键没了；贴靠、Win+方向键、边缘缩放、最小化动画、系统菜单照旧是 Windows 自己的。
**标题栏左边是这一页的那一枚页签**（第三轮第 1 条「拖页签分屏 / 多开」的第 2 步）：它是一排只有一签的
`TabStrip`，同主窗口那排一样按住能拖——拖着的时候这扇窗实时跟着光标走（原点是按下的那一点），
拖回主窗口的页签条或工作区左右两段就收回去，拖到别处松手就停在那儿（2026-09-28 第三波）；
右键是同一份页签菜单；签上的关闭标 = 关掉这扇窗（页面回主窗口）。**这里一件业务都不做**：
那一排的拖与右键信号由壳层接（`MainWindow.open_in_window` → `SplitController.watch_strip`），
落在哪儿算什么由壳层判。签的样子与读屏名就是页名（铁律 12：名字，不带说明）。
标题栏空白处照旧是拖整扇窗（`chromeDrag="on"`，系统自己的挪窗循环）；签是按钮，是客户区。
关闭键这一扇**什么都不问**（它没有草稿要管）：真 Windows 上照样走 `SC_CLOSE`，离屏退回 `close()`，
两条路都进 `closeEvent`，先把页面还回去再关。

四条踩点（都在实现里，别顺手改掉）：
- **关窗必须把页面还回去**，否则那一页从此在主窗口里消失（栈里空了一格），
  用户会以为功能没了。`closeEvent` 里先交还再关。
- **页面还没交还之前别 `deleteLater`**：页面是主窗口借出去的，不是这扇窗口造的。交还之后壳层
  调 `dispose()` 收掉这扇窗（摘掉窗框的过滤器再 `deleteLater`，两条路都这样：拖回主窗口那条先 `take_page`
  再关窗再收，关窗那条在 `_return_page` 里交还之后就收）——不收的话它与窗框互相攥着，留给垃圾回收，
  回收那一刻窗框的过滤器会读到一个已经清空的对象（2026-09-28 复核）。
- 顶层窗口的样式由 `QApplication` 上那份全局 QSS 管（`ui/styles/loader.apply_app_styles`），
  所以这里**不用**自己套样式；窗口标题照样给（任务栏与 Alt+Tab 上认得出是哪一页），
  **显示之后别再改标题**（没开桌面合成时那会把经典标题栏重画一遍，见 window_chrome 文件头）。
- `take_page` 只摘页面，标题栏留在原地。

零业务逻辑，不读库、不联网。
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QSizePolicy, QVBoxLayout, QWidget

from bll.widgets.theme import T
from ui.widgets.tab_strip import TabStrip
from ui.widgets.window_chrome import FramelessChrome, TitleBar

#: 标题栏左边那一枚页签离窗边多远（字号 1.0 时的基准）
_TITLE_INSET = 12


class PageWindow(QWidget):
    """独立窗口：装着一页，关掉时把它交还给主窗口。"""

    def __init__(self, key: str, page: QWidget, title: str,
                 on_close: Callable[[str], None], parent: QWidget | None = None, *,
                 label: str = "") -> None:
        # parent 给 None：**要的就是一扇真正的顶层窗口**（能和主窗口并排摆、各自最大化）。
        super().__init__(None)
        self._key = key
        self._page = page
        self._on_close = on_close
        self._returned = False
        self.setObjectName("pageWindow")
        # 任务栏与 Alt+Tab 上的名字（窗口里不画它：标题栏左边是这一页那一枚页签）
        self.setWindowTitle(title)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)

        self._title_bar = TitleBar()
        # 构造时就把 FramelessWindowHint 加上（原生窗口还没建，这时加不会闪）；
        # 三颗键缺省接到窗框的最小化 / 最大化 / 关闭
        self._chrome = FramelessChrome(self, self._title_bar.caption)
        self._label = label or (title.split(" · ", 1)[-1] if " · " in title else title)
        # 一排只有一签：能拖回主窗口（信号由壳层接）；只拿自己要的那么宽，后面是拖窗的空白
        self._tabs = TabStrip()
        self._tabs.set_backdrop("chrome")
        self._tabs.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self._tabs.set_tabs([(key, self._label, self._label)])
        self._tabs.set_current(key)
        self._tabs.close_requested.connect(self._on_tab_close)
        self._title_bar.left_layout().addSpacing(T.px(_TITLE_INSET))
        self._title_bar.add_left(self._tabs)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._title_bar)
        lay.addWidget(page, 1)
        page.show()
        # 这扇窗里的 Ctrl+V 收文件交给装着的这一页（2026-10-13，口径在 ui/widgets/paste_files）
        from ui.widgets.paste_files import PasteFiles

        self._paste_files = PasteFiles(self, lambda: self._page)

    @property
    def key(self) -> str:
        return self._key

    @property
    def page(self) -> QWidget:
        return self._page

    def title_bar(self) -> TitleBar:
        """顶上那条自绘标题栏。"""
        return self._title_bar

    def chrome(self) -> FramelessChrome:
        return self._chrome

    def tab_strip(self) -> TabStrip:
        """标题栏左边那一排（只有这一页那一签）：壳层接它的拖与右键。"""
        return self._tabs

    def label(self) -> str:
        """页名（签上写的、读屏名）。"""
        return self._label

    def _on_tab_close(self, _key: str) -> None:
        # 签上的关闭标 = 关掉这扇窗（页面回主窗口，同标题栏的关闭键）
        self.close()

    def take_page(self) -> QWidget:
        """把页面摘出来（交还给主窗口时用）。摘过一次就不再摘第二次。只摘页面，标题栏不动。"""
        self._returned = True
        self.layout().removeWidget(self._page)
        self._page.setParent(None)
        return self._page

    def dispose(self) -> None:
        """页面交还之后壳层收掉这扇窗：摘掉窗框装在它身上的过滤器，再交给 `deleteLater`。

        不收的话这扇窗（没有父对象、归 Python 管）与它的窗框（`_chrome` ↔ 窗框的 `_window`）互相攥着，
        要等垃圾回收哪一轮顺手收——收的那一刻 C++ 那一半还在发事件，窗框那头的 Python 属性已经清空，
        过滤器里一读就错（2026-09-28 复核实见）。交给 Qt 按时收，那一刻就不会发生。
        只在页面交还之后调（`take_page` 过的）：页面是主窗口借出来的，跟着这扇窗删掉就没了。"""
        if not self._returned:
            return
        chrome = getattr(self, "_chrome", None)
        try:
            if chrome is not None:
                self.removeEventFilter(chrome)
            self.deleteLater()
        except RuntimeError:
            pass

    def nativeEvent(self, event_type, message):  # noqa: N802 - Qt 的名字
        # 建窗过程中就会有消息进来，那时 `_chrome` 还没有：先问一句在不在
        chrome = getattr(self, "_chrome", None)
        r = chrome.native_event(event_type, message) if chrome is not None else None
        return r if r else (False, 0)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt 的名字
        # 先把页面还回主窗口再关：漏了这一步，那一页在主窗口里就从此空着
        if not self._returned:
            self._on_close(self._key)
        super().closeEvent(event)
