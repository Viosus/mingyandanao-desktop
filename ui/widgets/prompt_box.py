"""首页顶上那个大会话框：「有什么可以帮到你的吗？」（2026-09-24 明言大脑电脑版改版）。

照着得到1 顶上那个框摆，**逐个元素按意思翻**：
- 占位字：得到是「记录现在的想法…」，我们是用户定的「有什么可以帮到你的吗？」；
- 右上角「展开」：得到是把编辑框放大；我们是**去明言AI 页接着写**（话与附件都带过去，不替人发）；
- 左下角那排富文本键（图片 / 加粗 / 字色 / 斜体 / 列表）是给**笔记**用的，问 AI 用不上——
  只留意思对得上的那一个：**附件**（选文件交给明言AI 读）；
- 麦克风**不做**：本仓没有任何语音链路，摆一颗点不动的键就是骗人；
- 右下角发送：没字时灰、有字时是强调色。**Enter 发送，Shift+Enter 换行**（同对话页的手感）；
- 文件拖到输入框上 / 粘贴进来也是附件（`ChatInput`，2026-09-26）——对话页的输入框用的是同一个类。
  资源页复制的「库里的文件」（2026-10-13，`ui/widgets/paste_files`）粘进来也是附件：挂一个只有名字的
  附件块（`add_library`），发送 / 展开时跟着话交给明言AI（壳层按编号记成这一回的文件，不再登记）。

纯界面：发送 / 展开只发信号，发到哪儿由首页与壳层定。

2026-09-28 铁律 12：三颗图标键（展开 / 附件 / 发送）与附件上的叉，悬停与读屏名都只写名字；
占位「有什么可以帮到你的吗？」按用户拍板留着（它是这个框的名字，登记在 `tests/hint_allowlist.py`）。

「收入文件夹」（2026-11-04 用户：「在首页上在ai对话框里面多加一个按键“收入文件夹”，此选项在用户放入文件时出现，
点击后会有“追加进已有”和“新建文件夹”两个功能选项」）：附件键右边一颗文字键，**只在框里挂着附件时露出来**
（本机文件或库里的文件都算；这个岗位放不了文件、或首页说用不了导入资料时整颗不摆，`set_into_folder_allowed`）。
点它只发 `into_folder_requested(全局坐标)`——那两项菜单、挑哪一单、放进去都在首页办（`activity/home_activity.py`）；
放着的时候首页把它灰掉（`set_into_folder_busy`），同一批不放两回。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QRectF, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.format_text import INTO_FOLDER
from bll.widgets.theme import T
from ui.styles.loader import refresh_style, set_btn_role
from ui.widgets.library_mime import carries_library_files, library_rows
from ui.widgets.line_icons import IconButton, paint_icon, token_color
from ui.widgets.press_feedback import press_offset
from ui.widgets.tips import data_tip, name_tip

PLACEHOLDER = "有什么可以帮到你的吗？"
#: 库里的文件在附件里的键：`library:<编号>`（不是路径，`paths()` 不交它）
_LIBRARY_KEY = "library:"


class ChatInput(QPlainTextEdit):
    """会话输入框：文件拖到它上面（或粘贴进来）是**交文件**，不是插一段路径文字（2026-09-26）。

    堵的洞：QPlainTextEdit 自己收文件拖放——缺省 `canInsertFromMimeData` 对带网址的 mime
    一律答「能插」，丢下去就把 `file:///C:/x/料单.xls` 当成一行字插进正文。首页与对话页都收
    页面级拖放（`drag_feedback.PageDragFeedback`），偏偏人最顺手的落点——正在打字的那个框——
    是页面上唯一一块**收下了却办错事**的地方；2026-09-15 那份留档只把它记成「灯灭了是对的」。

    做法只动 Qt 文字控件的两个口：`canInsertFromMimeData` 与 `insertFromMimeData`。
    拖放（dragEnter / drop）与粘贴（Ctrl+V）在 QWidgetTextControl 里**都走这两个口**，
    所以：带本机文件的 mime 一律发 `files_dropped([路径…])`、正文一个字不动；纯文字照旧交给
    父类插进去。粘贴一份从资源管理器复制的文件，效果与拖进来相同——名字里的 dropped 指的是
    「落到框上的文件」。文件之外的东西（网页链接、图片剪贴）不是本机文件，仍按 Qt 缺省处理。

    资源页复制的「库里的文件」（2026-10-13）同样不插字：发 `library_dropped([{id, name}…])`。
    那份 mime 里还带着一段文字（粘进别的输入框用），在这里认文件、不认字。

    `takes_images=True`（2026-10-21，整理页文件框里那个「临时信息」小框开）：剪贴板上只有一张图（截图）时，
    粘进来是把它存成一份 PNG、照文件发 `files_dropped`（口径在 `ui/widgets/paste_files` 文件头第 ④、⑤ 条）。
    缺省关：对话页与首页的输入框收到图片照旧按 Qt 缺省处理（什么都不插）。
    """

    files_dropped = Signal(list)
    library_dropped = Signal(list)
    #: 粘进来的图片没存下来（数据盘不在、写不进去）：原因。收的那一边写到它说结果的地方
    paste_failed = Signal(str)
    #: 这个岗位放不了文件（2026-11-02，`set_takes_files(False)`）而有文件落到框上 / 粘进来：收的那一边说一句原因
    files_refused = Signal()

    def __init__(self, parent: QWidget | None = None, *, takes_images: bool = False) -> None:
        super().__init__(parent)
        self._takes_images = bool(takes_images)
        #: 收不收文件（2026-11-02 按岗位管功能：`chat.files` 用不了的人，拖到框上、粘进来的文件一律不收、不插成路径）
        self._takes_files = True

    def set_takes_files(self, on: bool) -> None:
        self._takes_files = bool(on)

    def _image(self, src):
        if not self._takes_images:
            return None
        from ui.widgets.paste_files import image_in

        return image_in(src)

    @staticmethod
    def _local_files(src) -> list:
        if src is None or not src.hasUrls():
            return []
        return [u.toLocalFile() for u in src.urls() if u.isLocalFile() and u.toLocalFile()]

    def canInsertFromMimeData(self, src) -> bool:  # noqa: N802
        if carries_library_files(src) or self._local_files(src) or self._image(src) is not None:
            # 放不了文件的人：拖到框上的文件一律拒收（光标是禁止的那种），**不退回父类**——退回去就被插成一行路径
            return self._takes_files
        return super().canInsertFromMimeData(src)

    def insertFromMimeData(self, src) -> None:  # noqa: N802
        rows = library_rows(src)
        paths = [] if rows else self._local_files(src)
        if (rows or paths) and not self._takes_files:
            self.files_refused.emit()               # 粘进来的文件（Ctrl+V 不过 canInsert 那一道）：不插、说一句
            return
        if rows:
            self.library_dropped.emit(rows)
            return
        if paths:
            self.files_dropped.emit(paths)
            return
        image = self._image(src)
        if image is not None:
            from ui.widgets.paste_files import save_image

            path, why = save_image(image)
            if path:
                self.files_dropped.emit([path])
            else:
                self.paste_failed.emit(why)
            return
        super().insertFromMimeData(src)


class SendButton(QPushButton):
    """发送键：圆角方块，没字时灰（得到那样）、有字时强调色，中间一个画出来的纸飞机。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("promptSend")
        self.setFixedSize(T.px(48), T.px(40))      # 2026-10-12 第 2 条：40×32·16 改成 48×40·24
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        name_tip(self, "发送")

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            on = self.isEnabled()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(token_color("accent.primary" if on else "bg.disabled"))
            painter.drawRoundedRect(QRectF(self.rect()), T.px(8), T.px(8))
            s = float(T.px(24))
            box = QRectF((self.width() - s) / 2, (self.height() - s) / 2, s, s)
            # 按下去纸飞机往下挪一格、底不动（2026-09-26「按键会往里凹」，口径在 press_feedback）
            painter.translate(0, press_offset(self))
            paint_icon(painter, box, "send", token_color("text.inverse" if on else "text.faint"))
        finally:
            painter.end()


class AttachmentChip(QFrame):
    """框里挂着的一份附件：文件名 + 一个画出来的叉。右键「另存为…」（2026-10-26，`activity/save_as.py`）：
    本机的拷本机那份，库里的文件（`add_library`）按编号取回；结果经 `notice` 交给框。"""

    removed = Signal(str)
    #: 右键「另存为…」之后那一句结果
    notice = Signal(str)

    def __init__(self, path: str, parent: QWidget | None = None, *, label: str = "") -> None:
        super().__init__(parent)
        self.path = path
        self.setObjectName("attachmentChip")
        row = QHBoxLayout(self)
        row.setContentsMargins(T.px(8), T.px(2), T.px(2), T.px(2))
        row.setSpacing(T.px(2))
        # 库里的文件（`add_library`）没有本机路径：显示登记的名字，悬停写名字
        shown = QLabel(label or Path(path).name)
        data_tip(shown, shown.text() if path.startswith(_LIBRARY_KEY) else path)   # 全路径 / 名字：数据
        self._shown = shown.text()
        row.addWidget(shown)
        close = IconButton("close", "移除", size=T.px(28), icon_size=T.px(16))
        close.clicked.connect(lambda: self.removed.emit(self.path))
        row.addWidget(close)
        # 按下的波纹：附件是人放进来时现建的，页面那一遍 `wire_button_cursors` 早跑过了，自己接
        from ui.widgets import press_feedback

        press_feedback.attach(self)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        from activity.save_as import SaveItem, popup

        if self.path.startswith(_LIBRARY_KEY):
            try:
                fid = int(self.path[len(_LIBRARY_KEY):])
            except ValueError:
                fid = None
            item = SaveItem(name=self._shown, file_id=fid)
        else:
            item = SaveItem(name=self._shown, path=self.path)
        popup(self, event.globalPos(), [item], say=self.notice.emit)
        event.accept()


class PromptBox(QFrame):
    submitted = Signal(str, list)          # (话, 附件路径)
    expand_requested = Signal(str, list)
    #: 点了「收入文件夹」（2026-11-04）：那颗键左下角的全局坐标（首页在那儿弹「追加进已有 / 新建文件夹」）
    into_folder_requested = Signal(object)
    #: 附件右键「另存为…」之后那一句结果（2026-10-26）；页面写到自己那一行上
    notice = Signal(str)

    def __init__(self, parent: QWidget | None = None, *, max_lines: int = 6) -> None:
        super().__init__(parent)
        self.setObjectName("promptBox")
        self.setProperty("focused", "false")
        self._paths: list[str] = []
        #: 粘进来的「库里的文件」（2026-10-13）：[{id, name}]，与 `_paths` 分开记
        self._library: list[dict] = []
        self._max_lines = max(2, int(max_lines))
        #: 测试时置 False：附件的文件对话框只建不弹
        self._exec_dialogs = True
        #: 这个岗位能不能放文件（2026-11-02，`set_files_allowed`；`bll/auth/features` 的 `chat.files`）
        self._files_allowed = True
        #: 首页说这个岗位能不能把附件收进云文件夹（2026-11-04，`set_into_folder_allowed`；导入资料那一把）
        self._into_folder_allowed = True

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(14), T.px(10), T.px(10), T.px(10))
        col.setSpacing(T.px(6))

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        # 拖到框上 / 粘贴进来的文件走附件那条路（ChatInput），不再被当成一行路径文字插进正文
        self._input = ChatInput()
        self._input.setObjectName("promptInput")
        self._input.setPlaceholderText(PLACEHOLDER)
        self._input.setFrameShape(QFrame.Shape.NoFrame)
        self._input.textChanged.connect(self._sync)
        self._input.files_dropped.connect(self.add_paths)
        self._input.library_dropped.connect(self.add_library)
        self._input.files_refused.connect(self._say_files_refused)
        self._input.installEventFilter(self)
        top.addWidget(self._input, stretch=1)
        self._expand_btn = IconButton("expand", "展开")
        self._expand_btn.clicked.connect(self._on_expand)
        top.addWidget(self._expand_btn, alignment=Qt.AlignmentFlag.AlignTop)
        col.addLayout(top)

        self._chips = QHBoxLayout()
        self._chips.setContentsMargins(0, 0, 0, 0)
        self._chips.setSpacing(T.px(6))
        self._chips.addStretch()
        col.addLayout(self._chips)

        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, 0, 0)
        self._attach_btn = IconButton("paperclip", "附件")
        self._attach_btn.clicked.connect(self._pick_files)
        bottom.addWidget(self._attach_btn)
        # 「收入文件夹」（2026-11-04）：只在挂着附件时露出来（`_sync`），点了交给首页弹两项菜单
        self._folder_btn = QPushButton(INTO_FOLDER)
        self._folder_btn.setObjectName("promptIntoFolder")
        set_btn_role(self._folder_btn, "outline")
        self._folder_btn.clicked.connect(self._on_into_folder)
        self._folder_btn.hide()
        bottom.addWidget(self._folder_btn)
        bottom.addStretch()
        self._send_btn = SendButton()
        self._send_btn.clicked.connect(self._on_send)
        bottom.addWidget(self._send_btn)
        col.addLayout(bottom)
        self._sync()

    # ---- 文字 ----

    def text(self) -> str:
        return self._input.toPlainText()

    def set_text(self, text: str) -> None:
        self._input.setPlainText(text or "")
        cursor = self._input.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self._input.setTextCursor(cursor)

    def clear(self) -> None:
        self._input.clear()
        for path in list(self._paths):
            self.remove_path(path)
        for row in list(self._library):
            self.remove_path(f"{_LIBRARY_KEY}{row['id']}")

    def focus_input(self) -> None:
        self._input.setFocus()

    def _sync(self) -> None:
        self._send_btn.setEnabled(bool(self._input.toPlainText().strip() or self._paths
                                       or self._library))
        self._send_btn.update()
        # 「收入文件夹」只在框里挂着附件时露出来；放不了文件、首页说用不了导入资料时根本不摆
        self._folder_btn.setVisible(bool(self._paths or self._library) and self._files_allowed
                                    and self._into_folder_allowed)
        lines = max(2, min(self._max_lines, int(self._input.document().blockCount())))
        line_h = self._input.fontMetrics().lineSpacing()
        self._input.setFixedHeight(int(lines * line_h + T.px(14)))

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is getattr(self, "_input", None):
            if event.type() == QEvent.Type.KeyPress and hasattr(event, "key"):
                if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                        return False                      # Shift+Enter 换行
                    self._on_send()
                    return True
            elif event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
                self.setProperty("focused", "true" if event.type() == QEvent.Type.FocusIn
                                 else "false")
                refresh_style(self)
        return super().eventFilter(obj, event)

    # ---- 附件 ----

    def set_files_allowed(self, on: bool) -> None:
        """这个岗位能不能往框里放文件（2026-11-02 按岗位管功能，`chat.files`）：不能就根本不摆「附件」那颗键，
        拖到框上 / 粘进来的文件也不收（`ChatInput.set_takes_files`），硬塞进来只说一句原因（`notice`）。"""
        self._files_allowed = bool(on)
        self._attach_btn.setVisible(self._files_allowed)
        self._input.set_takes_files(self._files_allowed)
        self._sync()

    def set_into_folder_allowed(self, on: bool) -> None:
        """首页按岗位说能不能把附件收进云文件夹（导入资料那一把，2026-11-04）：不能就那颗键根本不摆。"""
        self._into_folder_allowed = bool(on)
        self._sync()

    def set_into_folder_busy(self, on: bool) -> None:
        """首页正在列文件夹 / 正在放：那颗键灰着（不说为什么，铁律 12），同一批不放两回。"""
        self._folder_btn.setEnabled(not on)

    def files_allowed(self) -> bool:
        return self._files_allowed

    def _say_files_refused(self) -> None:
        from bll.auth import features

        self.notice.emit(features.hidden_said("chat.files") + "。")

    def paths(self) -> list[str]:
        return list(self._paths)

    def add_paths(self, paths) -> None:
        if paths and not self._files_allowed:
            self._say_files_refused()
            return
        for p in paths or []:
            p = str(p)
            if p and p not in self._paths:
                self._paths.append(p)
                chip = AttachmentChip(p)
                chip.notice.connect(self.notice)
                chip.removed.connect(self.remove_path)
                self._chips.insertWidget(self._chips.count() - 1, chip)
        self._sync()

    def add_library(self, rows) -> int:
        """挂上几份库里的文件（{id, name}；没编号的不收、已挂着的不重复）。返回这一回新挂上的份数。"""
        added = 0
        if rows and not self._files_allowed:
            self._say_files_refused()
            return 0
        for r in rows or ():
            try:
                fid = int(r.get("id"))
            except (AttributeError, TypeError, ValueError):
                continue
            if any(x["id"] == fid for x in self._library):
                continue
            name = str(r.get("name") or "") or f"文件 #{fid}"
            self._library.append({"id": fid, "name": name})
            chip = AttachmentChip(f"{_LIBRARY_KEY}{fid}", label=name)
            chip.notice.connect(self.notice)
            chip.removed.connect(self.remove_path)
            self._chips.insertWidget(self._chips.count() - 1, chip)
            added += 1
        self._sync()
        return added

    def attachments(self) -> list:
        """发出去的附件：本机路径（字符串）在前，库里的文件（{id, name}）在后。"""
        return list(self._paths) + [dict(r) for r in self._library]

    def remove_path(self, path: str) -> None:
        if path in self._paths:
            self._paths.remove(path)
        if path.startswith(_LIBRARY_KEY):
            self._library = [r for r in self._library if f"{_LIBRARY_KEY}{r['id']}" != path]
        for i in range(self._chips.count()):
            w = self._chips.itemAt(i).widget()
            if isinstance(w, AttachmentChip) and w.path == path:
                self._chips.removeWidget(w)
                w.setParent(None)
                w.deleteLater()
                break
        self._sync()

    def _pick_files(self) -> None:
        if not self._exec_dialogs or not self._files_allowed:
            return
        paths, _ = QFileDialog.getOpenFileNames(self, "选文件交给明言AI", "", "所有文件 (*.*)")
        self.add_paths(paths)

    # ---- 发出去 ----

    def _on_send(self) -> None:
        text = self._input.toPlainText().strip()
        if not text and not self._paths and not self._library:
            return
        self.submitted.emit(text, self.attachments())

    def _on_expand(self) -> None:
        self.expand_requested.emit(self._input.toPlainText().strip(), self.attachments())

    def _on_into_folder(self) -> None:
        btn = self._folder_btn
        self.into_folder_requested.emit(btn.mapToGlobal(btn.rect().bottomLeft()))
