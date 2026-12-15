"""明言AI 输入框上面那一格「待发的文件」（2026-12-14 用户：「放进会话的文件没法删除，也没法一起放进文件夹，默认应该是一次性放很多，
然后一起放入。」）。

由来
----
2026-12-13 起往对话里放文件「放进来就读」（`chat_activity.offer_files`）：每份文件当场在消息列里出一张卡片、一份接一份登记上云，
每放一次（拖一次、粘一次、加号选一次）那几张卡片下面一行「新建文件夹放入」。用了一天的毛病：卡片一出来就是对话的一部分，放错了
拿不掉；分几次拖进来的文件分在几批里，一批一颗键，没法一起放进一个文件夹；新建之外也不能放进已有的文件夹。

做法（照 Claude Code 的附件、同首页会话框那一排附件）
------------------------------------------------
- 放进来的文件先挂在这一格里（一份一块：名字 + 到哪了 + 叉），**登记上云照旧当场开始、不要人点**（12-13 那一条不退）；
  分几次放的都攒在这一格里，直到人发出下一句话——这几份就是那一句话带的那一批（同 `chat_text.context_rows` 的 batch）。
- 叉：从这一格里拿掉（还在排着的不传了；已经放进对话的从这个对话的文件名单里拿掉，模型之后看不见它）。**库里那一行不删**：
  同一份文件可能早就登记过、挂在别的单上（导入按 sha256 认同一份）。
- 「收入文件夹」（同首页会话框那一颗的名字与两项：追加进已有 / 新建文件夹）：这一格里拿到编号的几份一起放进同一个文件夹，
  都放完了才点得动；放进去之后照留在格里（人可能接着要问明言AI 这几份，同首页）。
- 发出那一句话时这几份随话摆进消息列（卡片照旧：选页、核对项、右键另存为），这一格清空。
- 发出去之前也能选页、勾核对项：块上右键，最前面是那张卡片上的「页：…」「核对项：…」两项（`actions`，卡片放进来那一刻就建好、
  藏着，选的记在卡片上，登记成了照它记进文件名单，同 10-24 / 11-04 那两条）。

纯界面：这里只摆、只发信号；排队、登记、记名单、放进文件夹都在对话页（`activity/chat_activity.py`）。
界面上的字只有名字、数据、结果（铁律 12）：块上那一行是到哪了 / 没放成的原因，叉的悬停与读屏名是「移除」。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from bll.widgets.format_text import INTO_FOLDER
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.line_icons import IconButton
from ui.widgets.note_line import NoteLine
from ui.widgets.wrap_row import WrapRow

#: 一块最宽多宽（AI 栏最窄 320，两块并排还放得下）
CHIP_MAX_W = 220


class TrayChip(QFrame):
    """一份待发的文件：名字（放不下省略、全文在悬停）、下面一行到哪了、右上一个叉。右键「另存为…」同首页附件。"""

    removed = Signal(int)
    #: 右键「另存为…」之后那一句结果
    notice = Signal(str)

    def __init__(self, key: int, name: str, *, path: str = "", file_id: int | None = None, actions=None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.key = int(key)
        self._path = str(path or "")
        self._file_id = file_id
        #: 右键菜单最前面那几项：交回 [(名字, 点不点得动, 点了做什么)]（那张卡片上的选页、核对项）
        self.actions = actions
        self.setObjectName("attachmentChip")
        self.setMaximumWidth(T.px(CHIP_MAX_W))
        row = QHBoxLayout(self)
        row.setContentsMargins(T.px(8), T.px(2), T.px(2), T.px(2))
        row.setSpacing(T.px(2))
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self._name = NoteLine(str(name or ""))
        self._name.setObjectName("trayChipName")
        if self._path:
            self._name.set_tip(self._path)              # 全路径：数据
        col.addWidget(self._name)
        self._status = NoteLine("")
        self._status.setObjectName("trayChipStatus")
        self._status.hide()
        col.addWidget(self._status)
        row.addLayout(col, 1)
        self._close = IconButton("close", "移除", size=T.px(28), icon_size=T.px(16))
        self._close.clicked.connect(lambda: self.removed.emit(self.key))
        row.addWidget(self._close, 0, Qt.AlignmentFlag.AlignTop)
        from ui.widgets import press_feedback

        press_feedback.attach(self)

    def name(self) -> str:
        return self._name.text()

    def set_status(self, text: str) -> None:
        """到哪了（等着放进对话 / 正在放进对话）或放完的结果。空串 = 那一行藏起。"""
        self._status.setText(str(text or ""))
        self._status.setVisible(bool(text))

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        from activity.save_as import SaveItem, popup

        item = (SaveItem(name=self.name(), path=self._path) if self._path
                else SaveItem(name=self.name(), file_id=self._file_id))
        before = list(self.actions() or ()) if callable(self.actions) else []
        popup(self, event.globalPos(), [item], say=self.notice.emit, before=before)
        event.accept()


class AttachTray(QFrame):
    """输入框上面那一格：几块待发的文件 + 一行「结果 …… 收入文件夹」。一块都没有时整格藏起。"""

    #: 点了某一块的叉：那一块的键
    removed = Signal(int)
    #: 点了「收入文件夹」：那颗键左下角的全局坐标（对话页在那儿弹两项菜单）
    folder_requested = Signal(object)
    #: 右键另存为之后那一句
    notice = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("chatAttachTray")
        self._chips: dict[int, TrayChip] = {}
        self._folder_allowed = True
        self._folder_ready = False
        self._folder_busy = False
        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(4), T.px(4), T.px(4), T.px(2))
        col.setSpacing(T.px(4))
        holder = QWidget()
        self._row = WrapRow(holder, spacing=T.px(6))
        col.addWidget(holder)
        foot = QHBoxLayout()
        foot.setContentsMargins(0, 0, 0, 0)
        foot.setSpacing(T.px(8))
        self._said = NoteLine("")
        self._said.setObjectName("traySaid")
        self._said.hide()
        foot.addWidget(self._said, 1)
        foot.addStretch()
        self._folder_btn = QPushButton(INTO_FOLDER)
        self._folder_btn.setObjectName("trayIntoFolder")
        set_btn_role(self._folder_btn, "outline")
        self._folder_btn.clicked.connect(self._on_folder)
        foot.addWidget(self._folder_btn)
        col.addLayout(foot)
        wire_button_cursors(self)
        self._sync()

    # ---- 块 ----

    def add(self, key: int, name: str, *, path: str = "", file_id: int | None = None, status: str = "",
            actions=None) -> TrayChip:
        chip = self._chips.get(int(key))
        if chip is None:
            chip = TrayChip(int(key), name or Path(path).name, path=path, file_id=file_id, actions=actions)
            chip.removed.connect(self.removed)
            chip.notice.connect(self.notice)
            self._row.addWidget(chip)
            self._chips[int(key)] = chip
        chip.set_status(status)
        self._sync()
        return chip

    def set_status(self, key: int, text: str) -> None:
        chip = self._chips.get(int(key))
        if chip is not None:
            chip.set_status(text)

    def remove(self, key: int) -> None:
        chip = self._chips.pop(int(key), None)
        if chip is None:
            return
        self._row.removeWidget(chip)
        chip.setParent(None)
        chip.deleteLater()
        self._sync()

    def clear(self) -> None:
        for key in list(self._chips):
            self.remove(key)
        self.show_said("")

    # ---- 收入文件夹 ----

    def set_folder_allowed(self, on: bool) -> None:
        """这个岗位能不能把文件收进云文件夹（导入资料 + 能新建或能挑单，同首页那一颗）：不能就那颗键根本不摆。"""
        self._folder_allowed = bool(on)
        self._sync()

    def set_folder_ready(self, on: bool) -> None:
        """这一格里的都放完了、有拿到编号的：点得动。"""
        self._folder_ready = bool(on)
        self._sync()

    def set_folder_busy(self, on: bool) -> None:
        """正在列文件夹 / 正在放：灰着，同一批不放两回。"""
        self._folder_busy = bool(on)
        self._sync()

    def show_said(self, text: str) -> None:
        """收入文件夹的结果写在下面那一行（空串藏起）。"""
        try:
            self._said.setText(str(text or ""))
            self._said.setVisible(bool(text))
        except RuntimeError:
            pass

    def _on_folder(self) -> None:
        btn = self._folder_btn
        self.folder_requested.emit(btn.mapToGlobal(btn.rect().bottomLeft()))

    def _sync(self) -> None:
        has = bool(self._chips)
        self.setVisible(has)
        self._folder_btn.setVisible(has and self._folder_allowed)
        self._folder_btn.setEnabled(self._folder_ready and not self._folder_busy)
