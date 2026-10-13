"""Ctrl+V 收文件（2026-10-13 用户：「以及现在所有的功能界面里面不能直接黏贴在资源页里复制的文件」）。

查实两半都没有：资源页文件列表的 Ctrl+C 只往剪贴板放一段文字（当前那一格 / 整行），各功能页也没有
谁在 Ctrl+V 时看剪贴板上有没有文件——只有对话页与首页的输入框收「从资源管理器复制的本机文件」
（`prompt_box.ChatInput`）。现在：

- 资源页文件列表复制时**同时**放两样：原来那段文字（粘进输入框照旧是那段字）+ 本应用自己的
  「库里的文件」格式（`library_mime`，{id, name}，与拖出去的是同一样东西）；
- 主窗口、单独开出来的页面窗、眼睛小窗各装一个 `PasteFiles`：剪贴板上有文件（库里的文件，或从
  资源管理器复制的本机文件）时按 Ctrl+V，交给眼前那一页的 `paste_files(rows, paths)`——整理页放进
  「要转的文件」框、核对页放进指针下面那个框、明言AI 放进对话、首页挂成附件、Excel 页打开它。

**三条口径，别退回去**：
① **只在剪贴板上有文件时才接 Ctrl+V**（`dataChanged` 时开关快捷键）：没有文件时快捷键关着，
   Ctrl+V 照旧交给有焦点的那个控件——Excel 页表格自己的「从当前格往下粘贴文字」、各处输入框，
   一样都不抢。有文件时，能自己粘贴文字的控件（输入框）仍然先拿到 Ctrl+V（Qt 先问焦点控件要不要
   这个按键：输入框要，快捷键就不响），它们照旧粘贴文字；对话页、首页、整理页「临时信息」那几个
   输入框认得文件，粘进去的是文件（`ChatInput`）。
② **库里的文件不重新登记、不下载到剪贴板**：剪贴板上只有编号与名字，收的那一页按编号在后台取回
   （同拖放，`blobs.materialize`，云端为真）。所以粘到本应用以外的地方（资源管理器、微信）不起作用。
③ 页面没有 `paste_files` 的（资源页、报价、交付…）按 Ctrl+V 什么都不做，不写字（铁律 12）。

零业务逻辑（铁律 9：ui 不碰 bll）。
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut

from ui.widgets.library_mime import library_rows

__all__ = ["PasteFiles", "clipboard_files", "files_in"]


def files_in(mime) -> tuple[list[dict], list[str]]:
    """一份 mime 里的文件：(库里的文件 [{id, name}], 本机路径)。两样都没有就是两个空列表。

    库里的文件优先——资源页复制的那份同时带着一段文字，没有网址；从资源管理器复制的只有网址。"""
    rows = library_rows(mime)
    if rows:
        return rows, []
    try:
        if mime is None or not mime.hasUrls():
            return [], []
        return [], [u.toLocalFile() for u in mime.urls() if u.isLocalFile() and u.toLocalFile()]
    except (AttributeError, RuntimeError):
        return [], []


def clipboard_files() -> tuple[list[dict], list[str]]:
    """剪贴板上此刻的文件（见 `files_in`）。"""
    try:
        return files_in(QGuiApplication.clipboard().mimeData())
    except (AttributeError, RuntimeError):
        return [], []


def has_clipboard_files() -> bool:
    rows, paths = clipboard_files()
    return bool(rows or paths)


class PasteFiles(QObject):
    """装在一扇窗上的「Ctrl+V 收文件」。`target()` 回眼前该收文件的那一页（没有就 None）。"""

    def __init__(self, window, target: Callable[[], object | None]) -> None:
        super().__init__(window)
        self._target = target
        self._shortcut = QShortcut(QKeySequence(QKeySequence.StandardKey.Paste), window)
        self._shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        self._shortcut.activated.connect(self.paste)
        QGuiApplication.clipboard().dataChanged.connect(self._sync)
        self._sync()

    def _sync(self) -> None:
        """剪贴板变了：有文件才开着快捷键（见文件头第 ① 条）。"""
        try:
            self._shortcut.setEnabled(has_clipboard_files())
        except RuntimeError:            # 窗口已经删了、这一份还没跟着收
            pass

    def paste(self) -> str:
        """把剪贴板上的文件交给眼前那一页。返回那一页说的话（没有人收就是空串）。"""
        rows, paths = clipboard_files()
        if not rows and not paths:
            return ""
        try:
            page = self._target()
        except RuntimeError:
            return ""
        handler = getattr(page, "paste_files", None)
        if not callable(handler):
            return ""
        return str(handler(rows, paths) or "")
