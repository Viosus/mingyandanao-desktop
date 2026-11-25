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
③ 页面没有 `paste_files` 的（交付…）按 Ctrl+V 什么都不做，不写字（铁律 12）。2026-11-24 起资源页、报价、AI审单也收（用户「在所有可以放文件的框里加上黏贴功能」）；模态的「优化转换规则」窗自己装一份。文件框右键都有「粘贴」（`CheckDropBox.paste_handler`）。

**粘贴图片（2026-10-21 用户：「给所有文件框加上可以粘贴图片的功能」）**：截图（Win+Shift+S、微信 / QQ 截图）、
网页上「复制图片」放进剪贴板的是图片本身，没有文件。现在剪贴板上只有图片时，Ctrl+V 与文件框菜单里的「粘贴」
把它存成一份 PNG（`<data_root>/cache/pasted/粘贴的图片_<北京时间>.png`，`save_image`），再当一份本机文件放进框里
——之后判档、转换、核对、建单导入走的都是图片那条老路，一个字不多。收图片的是带 `paste_image(image)` 的那几页
（整理、核对、报价、AI审单、眼睛的「新建订单文件夹」、「优化转换规则」窗，各放进自己的文件框）与整理页「临时信息」那个小框（`ChatInput(takes_images=True)`）；
别的页（明言AI、首页、Excel、知识库）不收图片，Ctrl+V 照旧什么都不做。
④ **只认「只有图片」的剪贴板**（`image_in`）：从 Excel、Word、WPS 复制一段表格或文字，剪贴板上除了文字还附着一张
   图（Office 自己画的那一块），不当图片——那是一段字，粘进输入框照旧是字，粘到框上不凭空多出一张表格截图。
   剪贴板上有文件时文件优先（从资源管理器复制的图片文件照旧按文件收，不另存一份）。
⑤ 存图要数据盘在：`data_root` 指着一个不存在的目录时不替它建（2026-09-11 那次「静默建出一个空目录」的事故），
   如实说没地方存。

零业务逻辑：存图只是把剪贴板上的图落成一份文件（铁律 9 管的是 bll 不许 import ui）。
"""

from __future__ import annotations

import sys
from typing import Callable

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QGuiApplication, QImage, QKeySequence, QPixmap, QShortcut

from bll.widgets import pasted as _pasted
from ui.widgets.library_mime import library_rows

__all__ = ["PasteFiles", "clipboard_files", "clipboard_image", "files_in", "has_clipboard_image",
           "image_in", "save_image"]

#: 粘贴的图片落在数据盘的哪一格（`<data_root>/cache/pasted/`）、叫什么（bll/widgets/pasted，网页版同一份）
PASTED_DIR = _pasted.PASTED_DIR
PASTED_STEM = _pasted.PASTED_STEM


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
    """剪贴板上此刻的文件（见 `files_in`）。

    **剪贴板对象要拿在手里再取 mime**（2026-10-21 在 Win7 那套 PySide2 上离屏实测）：写成
    `QGuiApplication.clipboard().mimeData()` 一口气取，临时的那个剪贴板包装一放掉，手上的 mime 就可能成了
    「C++ 对象已经删了」，读它当场 RuntimeError——下面一律接住当没有文件，粘贴就静默不起作用（剪贴板也是经一个
    临时包装写进去的时候撞得到；别的程序写的剪贴板在 Win7 真机上撞不撞没验过）。PySide6 没这回事。"""
    try:
        board = QGuiApplication.clipboard()
        return files_in(board.mimeData())
    except (AttributeError, RuntimeError):
        return [], []


def has_clipboard_files() -> bool:
    rows, paths = clipboard_files()
    return bool(rows or paths)


def image_in(mime) -> QImage | None:
    """一份 mime 里「只有一张图」时的那张图（见文件头第 ④ 条）；带文件、带一段字、没有图的都是 None。"""
    try:
        if mime is None or not mime.hasImage():
            return None
        rows, paths = files_in(mime)
        if rows or paths:
            return None                         # 有文件就按文件收
        if mime.hasText() and mime.text().strip():
            return None                         # Office 复制的一段字，附着的那张图不算
        data = mime.imageData()
    except (AttributeError, RuntimeError, TypeError):
        return None
    if isinstance(data, QPixmap):
        data = data.toImage()
    if not isinstance(data, QImage) or data.isNull():
        return None
    return data


def clipboard_image() -> QImage | None:
    """剪贴板上此刻那张图（见 `image_in`；剪贴板对象拿在手里再取 mime，同 `clipboard_files`）。"""
    try:
        board = QGuiApplication.clipboard()
        return image_in(board.mimeData())
    except (AttributeError, RuntimeError):
        return None


def has_clipboard_image() -> bool:
    return clipboard_image() is not None


def save_image(image: QImage) -> tuple[str, str]:
    """把这张图存成 `<data_root>/cache/pasted/粘贴的图片_<北京时间>.png`。返回 (路径, 没存成的原因)：
    存成了原因是空串，没存成路径是空串。同一秒里粘两张的，后一张名字后面接 _2、_3。"""
    from bll import errtext
    from bll.config import data_path, data_root

    if image is None or image.isNull():
        return "", "剪贴板上的图片是空的，没有放进来。"
    root = data_root()
    if not root.is_dir():
        return "", f"数据根目录 {root} 不存在，粘贴的图片没地方存。"
    folder = data_path(*PASTED_DIR)
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return "", f"粘贴的图片没存下来：{errtext.said(exc).rstrip('。')}。"
    target = _pasted.free_name(folder, _pasted.pasted_base())
    if not image.save(str(target), "PNG"):
        try:
            target.unlink()
        except OSError:
            pass
        print(f"[paste_files] 存图失败 {target}", file=sys.stderr, flush=True)
        return "", "粘贴的图片没存下来。"
    return str(target), ""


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
        """剪贴板变了：有文件、或只有一张图时才开着快捷键（见文件头第 ①、④ 条）。"""
        try:
            self._shortcut.setEnabled(has_clipboard_files() or has_clipboard_image())
        except RuntimeError:            # 窗口已经删了、这一份还没跟着收
            pass

    def paste(self) -> str:
        """把剪贴板上的文件交给眼前那一页的 `paste_files`；只有一张图时交给它的 `paste_image`
        （没有这个方法的页不收图片）。返回那一页说的话（没有人收就是空串）。"""
        rows, paths = clipboard_files()
        image = None if (rows or paths) else clipboard_image()
        if not rows and not paths and image is None:
            return ""
        try:
            page = self._target()
        except RuntimeError:
            return ""
        handler = getattr(page, "paste_files" if image is None else "paste_image", None)
        if not callable(handler):
            return ""
        if image is not None:
            return str(handler(image) or "")
        return str(handler(rows, paths) or "")
