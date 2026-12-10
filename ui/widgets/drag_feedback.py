"""页面级拖放反馈：拖文件到一整页上时，让人看得出这一页收下了（2026-09-15）。

用户原话：「把文件拉到文件框里的时候框也要有反馈，起码让人知道是放进了哪个框」。
核对框（``ui/widgets/check_drop_box.py``）本来就有高亮，缺的是**页面本体**——
接单页 / 对话页 / 格式页 / Excel 页各自收拖放，此前一律没有任何视觉反馈：
文件拖到页面上，除了鼠标指针变个样，屏幕上一动不动。

做法与核对框同一套：置 ``dragOver`` 动态属性 + qss 里 ``#pageRoot[dragOver="true"]``
画一圈强调色内描边。**不画图形、不加文字记号**（铁律 5）。
``#pageRoot`` 常态就留着 2px 透明描边，所以高亮起落时页面内容不会跳一下。

两个踩过的点，改这里之前先读：

1. **关掉高亮必须延迟一小会儿，不能在 dragLeaveEvent 里立刻关。**
   Qt 的规矩是：拖着的指针从页面移到一个同样收拖放的子控件上时，
   **页面收到 dragLeave、子控件收到 dragEnter**。接单页把全部子控件都设成收拖放
   （2026-09-08 用户「拖到表格上没反应」那条），于是拖着在页面上走一遍，
   高亮会一路闪。这里用一个 120ms 的单发定时器兜住：任何 dragEnter/dragMove
   都把它掐掉，只有真的 120ms 没人再报告过位置才关灯。
   副作用也说得通——指针停在会话输入框上时页面不再有 DragMove，灯就灭了：
   那一下由输入框自己收（``prompt_box.ChatInput``，2026-09-26 起把落到框上的文件
   交回页面 / 会话框，不再插成一行路径文字），页面上的灯本来就不该替它亮。
   2026-09-15 那版把「丢在输入框上是插一段路径文字」记成了既成事实——那正是
   后来堵掉的洞，别再照它推论「输入框不收文件」。

2. **子控件也要报位置。**页面自己的 ``dragMoveEvent`` 只在指针压在页面本体上时来。
   给全部子控件装了事件过滤器的页面（接单页），要在过滤器里把
   ``page_drag_over(True)`` 也调一遍，否则灯只在"没有任何控件的空白处"才亮。

子类只要实现 ``on_files_dropped(paths)``；``dragEnterEvent`` 那一族本模块包了。
资源页文件列表拖出来的「库里的文件」（``ui/widgets/library_mime``，2026-10-07）只有实现了
``on_library_files_dropped(rows)`` 的页才收（整理页、明言AI）；没实现的页对它不亮、不接——
资源页自己就是这样：那种拖放落回资源页不是「再导入一遍」。
**mixin 必须写在基类前面**（``class XxxActivity(PageDragFeedback, PageActivity)``）,
写在后面的话 MRO 会先找到 QWidget 的空实现，等于没接上。
"""

from __future__ import annotations

from PySide6.QtCore import QTimer

from ui.styles.loader import refresh_style
from ui.widgets.library_mime import carries_library_files, library_rows

#: 关灯的延迟（毫秒）。够跨过「页面 → 子控件」那一次 leave/enter，又短到人察觉不出。
_OFF_DELAY_MS = 120


class PageDragFeedback:
    """给页面加拖放高亮。与 ``PageActivity`` 一起用，写在它前面。"""

    # ------------------------------------------------------------ 子类实现

    def on_files_dropped(self, paths: list[str]) -> None:
        """收到了这些本机文件路径。子类必须实现。"""
        raise NotImplementedError

    # ------------------------------------------------------------ 高亮开关

    def page_drag_over(self, on: bool) -> None:
        """开灯 / 预约关灯。开是立刻的，关是延迟的（见文件头第 1 点）。"""
        timer = self._drag_off_timer()
        if on:
            timer.stop()
            self._set_drag_over(True)
        else:
            timer.start(_OFF_DELAY_MS)

    def _drag_off_timer(self) -> QTimer:
        timer = getattr(self, "_drag_off_timer_obj", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda: self._set_drag_over(False))
            self._drag_off_timer_obj = timer
        return timer

    def _set_drag_over(self, on: bool) -> None:
        want = "true" if on else "false"
        if self.property("dragOver") == want:
            return                      # dragMove 每动一像素来一次，别白刷样式
        self.setProperty("dragOver", want)
        # 这里**只刷自己**不刷整棵树：页面级的规则是 `#pageRoot[dragOver="true"]`，
        # 没有后代选择器；而接单页底下挂着整张表的几百个控件，拖一次就整棵重抛光
        # 会在拖动过程中卡一下。要是以后加了 `[dragOver=true] #某个子控件` 这种规则，
        # 得换成 refresh_style_tree（核对框就是那种情形，见 check_drop_box）。
        refresh_style(self)

    # ------------------------------------------------------------ 事件

    def _takes_library(self, mime) -> bool:
        """这一回拖的是「库里的文件」，而且这一页接（实现了 ``on_library_files_dropped``）。"""
        return callable(getattr(self, "on_library_files_dropped", None)) and carries_library_files(mime)

    def _accept_drag(self, event) -> None:
        mime = event.mimeData()
        if self._takes_library(mime):
            from PySide6.QtCore import Qt

            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.page_drag_over(True)
        elif mime.hasUrls():
            event.acceptProposedAction()
            self.page_drag_over(True)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        self._accept_drag(event)

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        self._accept_drag(event)

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self.page_drag_over(False)
        super().dragLeaveEvent(event)

    def page_drop_done(self) -> None:
        """文件已经收下：立刻关灯，不走延迟——文件都到手了，灯还亮着是在说假话。

        本模块的 ``dropEvent`` 调它；落在输入框上的那条路（``prompt_box.ChatInput`` 发出
        ``files_dropped`` 之后）也调它，两条路收下文件之后页面的样子一致。
        """
        self._drag_off_timer().stop()
        self._set_drag_over(False)

    def dropEvent(self, event) -> None:  # noqa: N802
        """收下文件：先关灯（立刻，不走延迟），再交给子类。"""
        self.page_drop_done()
        if self._takes_library(event.mimeData()):
            from PySide6.QtCore import Qt

            rows = library_rows(event.mimeData())
            if not rows:
                return
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.on_library_files_dropped(rows)
            return
        paths = [u.toLocalFile() for u in event.mimeData().urls()
                 if u.isLocalFile() and u.toLocalFile()]
        if not paths:
            return
        event.acceptProposedAction()
        self.on_files_dropped(paths)
