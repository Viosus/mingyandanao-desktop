"""丢文件的两片淡红区域：从核对框 / 转格式框里按住一份文件往外拖时，屏幕上下各浮出一条
「拖到这里丢掉」（2026-09-27 用户拍板）。

用户原话：「起码要有鼠标放上去以后会出现红×，可以删掉，或者说往外拖到一个区域的时候就
可以删除（长按住文件进行移动的时候会唤出一片淡红区域在屏幕上下，把文件拖进去就可以丢掉）」。
红叉那一半在 `check_drop_box._FileRow` 里；这里是「往外拖」那一半。

**为什么是两扇独立的顶层小窗、贴着屏幕上下沿，而不是框所在页面里的两块**：
放文件的框不止在一个地方——核对页整页上、格式页上、眼睛的小浮层里（`eye_dock` 把页面控件
借过去）、拎出来的独立窗口里（`page_window`）。它们各是各的顶层窗，页面里的一块区域在
浮层与独立窗口里根本不在同一扇窗上、画不出来。屏幕级的两条带子在哪扇窗上拖都在，
而且拖着文件往屏幕边上甩本来就是人最自然的「扔掉」动作。

**只收自己的拖放**（`BOX_MIME`）：从资源管理器拖进来的文件、别的控件拖出来的文本一律不收
——这两条带子只在框里的文件被拖起来那一刻才露出来，别的时候藏着，收了别人的也无处安放。
拖进来就回 `MoveAction`（框那边收到 Move 才把文件从框里拿掉；拖到资源管理器是 Copy，
原件留在框里）。

**不透明**（不开 `WA_TranslucentBackground`）：Win7 Basic 主题下没有合成器，半透明的顶层窗
要么全黑要么根本不画。淡红是 `state.errorSoft` 那支实色，不靠 alpha。

单例（`DiscardZones.instance()`）：一个进程里只需要这两条带子，几个框共用；`hide_all` 只藏
不删——反复 deleteLater 再重建两扇顶层窗，Qt5 上退出时容易撞析构竞争，conftest 的
`_close_qt_windows_before_exit` 会把留下来的顶层窗收干净。

带子上只画它的名字「丢掉」，画在正中（QPainter 画字不是图形记号，铁律 5 无碍）；原先画的是一句
「拖到这里丢掉」——那是用法说明，2026-09-28 铁律 12 起只留名字（同空框只留名字那条）。
颜色每次画时现取（`T.token`），换主题不用重建。零业务逻辑、零落库。
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QObject, QRect, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from bll.widgets.theme import T

#: 框里那份文件被拖起来时 mime 里带的自定义格式：值是 utf-8 的路径。只有本应用的框会发它，
#: 也只有本模块的两条带子和别的框会认它。
BOX_MIME = "application/x-erpf-boxfile"

#: 两条带子多高（字号 1.0 时的基准，实际 `T.px`）
ZONE_HEIGHT = 72

#: 带子的名字（画在正中）。只是名字，不写「拖到这里…」那种用法（铁律 12）
ZONE_TEXT = "丢掉"

_INSTANCE: DiscardZones | None = None


def _color(token: str) -> QColor:
    """按 token 现取主题色；配错 token 退一个中性灰，不抛（同 line_icons.token_color）。"""
    try:
        return QColor(T.token(token))
    except (KeyError, AttributeError):
        return QColor("#8b94a6")


def carries_box_file(mime) -> bool:
    """这份 mime 是不是本应用的框拖出来的那一份。

    `hasFormat` 用 getattr 取：离屏用例里有一批手写的假 mime（只有 `hasUrls` / `urls`），
    `tests/test_ui_feedback_offscreen.py` 拿它们直调框的 dragEnterEvent，这里不能因为
    多问一句就 AttributeError。
    """
    has = getattr(mime, "hasFormat", None)
    try:
        return bool(has and has(BOX_MIME))
    except (TypeError, RuntimeError):
        return False


def box_file_paths(mime) -> list[str]:
    """mime 里带的那几条路径（不是我们的 mime 给空列表）。框里选中几份一起拖时一行一条（2026-11-28）。"""
    if not carries_box_file(mime):
        return []
    try:
        raw = mime.data(BOX_MIME)
        data = raw.data() if hasattr(raw, "data") else bytes(raw)
        text = bytes(data).decode("utf-8", errors="replace")
    except (AttributeError, TypeError, RuntimeError, UnicodeDecodeError):
        return []
    return [p for p in text.split("\n") if p]


def box_file_path(mime) -> str:
    """mime 里带的第一条路径（不是我们的 mime 给空串）。"""
    got = box_file_paths(mime)
    return got[0] if got else ""


class _DiscardZone(QWidget):
    """一条带子：贴着屏幕上沿或下沿的、不透明的、只收 `BOX_MIME` 的顶层小窗。"""

    def __init__(self, owner: DiscardZones, where: str) -> None:
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self._owner = owner
        self._where = where
        self._hot = False
        self.setObjectName("discardZone")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setProperty("hot", "false")

    # ---------------------------------------------------------------- 对外

    def where(self) -> str:
        return self._where

    def _set_hot(self, on: bool) -> None:
        on = bool(on)
        if on == self._hot:
            return
        self._hot = on
        self.setProperty("hot", "true" if on else "false")
        self.update()

    # ---------------------------------------------------------------- 拖放

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if not carries_box_file(event.mimeData()):
            event.ignore()
            return
        event.setDropAction(Qt.DropAction.MoveAction)
        event.accept()
        self._set_hot(True)

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if not carries_box_file(event.mimeData()):
            event.ignore()
            return
        event.setDropAction(Qt.DropAction.MoveAction)
        event.accept()
        self._set_hot(True)

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self._set_hot(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802
        self._set_hot(False)
        path = box_file_path(event.mimeData())
        if not path:
            event.ignore()
            return
        # 回 Move：框那边拿到 Move 才把文件从框里拿掉。这里只发信号、不碰任何框
        event.setDropAction(Qt.DropAction.MoveAction)
        event.accept()
        self._owner.discard.emit(path)

    # ---------------------------------------------------------------- 画

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            rect = self.rect()
            # 底：常态淡红（实色，不透明），拖到上面时换成危险按钮那支深红
            painter.fillRect(rect, _color("state.errorBg" if self._hot else "state.errorSoft"))
            # 2px 虚线描边
            pen = QPen(_color("state.error"))
            pen.setWidthF(2.0)
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect.adjusted(1, 1, -2, -2))
            # 字：常态压淡红用正文色；深红底上换 text.onDanger（那支是给 state.errorBg 配的白），
            # 正文色在浅色主题下是深字，压深红只有 2:1 出头，看不清
            font = painter.font()
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QPen(_color("text.onDanger" if self._hot else "text.primary")))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, ZONE_TEXT)
        finally:
            painter.end()


class DiscardZones(QObject):
    """两条带子的东家：`show_for` 摆到光标所在屏幕的上下沿、`hide_all` 收起来。

    `discard(path)`：文件被拖进任一条带子。框那边不必接它——`drag.exec` 回的 Move 已经够用；
    它给的是「有人想知道谁被丢了」那种场合（底栏说一句、记日志）。
    """

    discard = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._top = _DiscardZone(self, "top")
        self._bottom = _DiscardZone(self, "bottom")

    # ---------------------------------------------------------------- 单例

    @classmethod
    def instance(cls) -> DiscardZones:
        """进程里那一对；两条带子是无父件的顶层窗，被收掉了（测试收尾清顶层窗、会话收尾）就重建一对
        （同 `tab_drag.TabDragGhost.instance`）——拿着死掉的 C++ 对象，下一次拖文件一摆带子就抛。"""
        global _INSTANCE
        if _INSTANCE is not None:
            try:
                for zone in _INSTANCE.zones():
                    zone.isHidden()
            except RuntimeError:
                _INSTANCE = None
        if _INSTANCE is None:
            _INSTANCE = cls()
        return _INSTANCE

    # ---------------------------------------------------------------- 对外

    def zones(self) -> tuple[_DiscardZone, _DiscardZone]:
        """(上面那条, 下面那条)。"""
        return self._top, self._bottom

    def show_for(self, widget: QWidget | None = None) -> None:
        """把两条带子摆到**光标所在那块屏幕**的上沿与下沿并露出来。

        按光标定屏幕而不是按 `widget`：拖是从光标那儿起的，人要甩的也是那块屏幕的边；
        `widget` 只在取不到光标所在屏幕时当退路（多屏机器上光标可能正落在两屏的缝里）。
        """
        screen = None
        try:
            screen = QGuiApplication.screenAt(QCursor.pos())
        except (AttributeError, TypeError, RuntimeError):
            screen = None
        if screen is None and widget is not None:
            handle = getattr(widget.window(), "windowHandle", None)
            win = handle() if callable(handle) else None
            screen = win.screen() if win is not None else None
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        g: QRect = screen.availableGeometry()
        h = max(24, T.px(ZONE_HEIGHT))
        self._top.setGeometry(g.x(), g.y(), g.width(), h)
        self._bottom.setGeometry(g.x(), g.y() + g.height() - h, g.width(), h)
        for zone in (self._top, self._bottom):
            zone._set_hot(False)        # noqa: SLF001
            zone.show()
            zone.raise_()

    def hide_all(self) -> None:
        """收起来。只藏不删（见文件头）。"""
        for zone in (self._top, self._bottom):
            try:
                zone._set_hot(False)    # noqa: SLF001
                zone.hide()
            except RuntimeError:        # 顶层窗已被 conftest 收掉
                print("[discard_zones] 带子已被回收，跳过", file=sys.stderr, flush=True)
