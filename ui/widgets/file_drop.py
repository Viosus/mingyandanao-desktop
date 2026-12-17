"""拖进对话的文件卡片。

定位（2026-08-28 用户反馈第 2 条）：「会话里需要能直接放入文件，放入文件需要有
两个选项，一个是直接放入，一个是打开已经联通的客户数据库/文件夹」。
**第二个选项（`SourcePicker`：把已链接的本机 / 共享盘目录扫成一棵树让人挑）2026-09-15 删掉**
——用户「把整个应用里面所有链接本地盘的接口全都弃用，这些带来的遗留问题太多了」。
那条链的头是「系统去翻某个本机目录」，正是要弃用的接口；现在对话页「文件」按钮走
QFileDialog 当场选，尾巴（登记 + 上云）一个不少。

两条口径：

1. **人主动拖进来的文件不套 AI 确认卡片**。确认卡片（橙色）是给「AI 发起的写
   操作」用的，用在人自己拖的文件上属于误用——是他自己拖的，不是模型偷偷干的。
   所以这里用对话页的青色，按钮直白写「解析入库 / 只登记档案 / 取消」。
2. **只登记档案** 这个选项必须有：扫描件、手绘图、认不出格式的东西，都不该自动
   解析入库（qwen-vl 会编造公司名，见 CLAUDE.md），但档案该留——留了 sha256
   将来能追溯是哪一份文件。

PDF 选页（2026-10-24 用户「ai对话里需要有这个功能」）：PDF 不止一页时文件名下面多一格「页：全部（N 页）」，
点开是整理页那扇平铺选页的窗（`pdf_pages_dialog.py`，资源管理器那一套选法）。选了之后明言AI 读、转、核对这一份
都只用那几页（对话页把它记进这个会话的文件名单，`bll/ai/file_tools._page_map` 取件时抽页）。按完「让 AI 读」
那一格照旧点得开，改了下一句起照新的读。只管 AI 读哪几页；「解析入库」照旧读整份。

「核对项」（2026-11-04 用户「提要求的方法最好包括……进入文件选中需要核查的项目。这一点需要在ai会话窗里面也能做到」）：
表格、有文字层的 PDF、Word、文本这几种（读起来不用叫模型的）文件名下面多一格「核对项：全部」，点开先在后台把这份读一遍
（同核对框那条 `from_files.read_box`，只读），读完弹核对页那一扇（`check_items_dialog.py`）勾要核的那几行、那几样。
勾的记在卡片上（`check_pick()`），对话页把它记进这个会话的文件名单（`session_files` 那一份的 `check`），明言AI 核对这一份时
只核那几样（`file_tools.check_files`）。扫描件、图片、图纸不摆这一格：读它们要叫视觉模型或转 CAD，点一下等几十秒、还要花钱。

右键两种卡片都有「另存为…」（2026-10-26 用户「右键任何文件都可以跳出另存为功能」）：放进来的那份按它的本机路径、
做好的那份按刚写出来的路径（不在了按 file_id 从库里取回），做法在 `activity/save_as.py`，结果写在卡片下面那一行。

**放进来就读（2026-12-13 用户：「往AI对话框里面放文件的逻辑要和claude code类似，放进去就默认让ai读了，不需要用户去确认，
也不需要确认要不要存进哪一个库，后续agent来存就行。」）**：卡片上那三颗键（让 AI 读 / 解析入库… / 取消）撤了，
上面第 2 条口径（人主动拖进来的要人自己选）跟着作废。对话页一收下就照原先「让 AI 读」那件事做（登记 + 上云 + 拿编号，
不解析、不挂单），一份接一份排着做（`chat_activity._register_queue`）；卡片最下面一行只说到哪了（`set_status`）与结果。
要放进哪一单由明言AI 之后用工具做（`file_parse`、归到订单），或点那一批下面的「新建文件夹放入」（`FileBatchBar`）。

`FileBatchBar`（同日同一条：「一次性放入的文件不管有多少个都要提供新建文件夹然后放入的快捷功能」）：一次放进来的那一批
（拖一次、粘一次、加号选一次）下面一行，一颗「新建文件夹放入」，那一批都拿到编号了才点得动；点了弹新建订单文件夹那一扇，
建好把这一批都归进去（`activity/save_to_folder.save_files`，判据同整理页 `to_folder.put_all_into_folder`），结果写在这一行。

**先挂在输入框上面、能拿掉、一起收入文件夹（2026-12-14 用户：「放进会话的文件没法删除，也没法一起放进文件夹，默认应该是
一次性放很多，然后一起放入。」）**：放进来的先挂在输入框上面那一格（`ui/widgets/chat_attach_tray.py`），发出下一句话时才随话
摆成这里的卡片；那一批就是这一句话带的几份（分几次放的都算一批）。卡片右上角一个叉（`remove_requested`）：从这个对话里
拿掉这一份（库里那一行不删）。`FileBatchBar` 那颗键改叫「收入文件夹」（同首页会话框），点了弹「追加进已有 / 新建文件夹」两项
（`folder_requested(全局坐标)`，菜单在对话页）。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.styles.loader import mark_card, set_btn_role, wire_button_cursors
from ui.widgets.tips import data_tip

#: 判读那一族（格式名、单据名、判档、一行数据）2026-10-27 挪进 `bll/widgets/chat_text.py`（网页版同一份），
#: 这里转引。卡片调的是本模块里的 `describe_file` 这个名字（用例 monkeypatch 它）
from bll.widgets.chat_text import describe_file  # noqa: E402
from bll.widgets.chat_text import pdf_pages as _pdf_pages  # noqa: E402
from bll.widgets.format_text import INTO_FOLDER, SAVE_TO_FOLDER  # noqa: E402


#: 「核对项」那一格只给这几种（读起来不叫模型、不转 CAD）
_CHECK_PICK_FMTS = ("xls", "xlsx", "csv", "pdf_text", "docx", "doc", "text", "rtf", "xls_html", "xml_sheet")


class _CatalogWorker(QThread):
    """把卡片上那一份读一遍，收成「核对项」那一扇要摆的清单（`bll/check/focus.FileCatalog`）。只读，不碰控件。"""

    done = Signal(object, str)          # (FileCatalog | None, 没成时那一句)

    def __init__(self, path: str, parent=None) -> None:
        super().__init__(parent)
        self._path = path

    def run(self) -> None:  # noqa: D102
        try:
            from bll.check import focus as focus_mod
            from bll.check.from_files import read_box

            box = read_box([self._path], label="核对框")
            fc = focus_mod.catalog_of([box]).file(self._path)
            if fc is None or not (fc.rows or len(fc.aspects) > 1 or fc.columns):
                self.done.emit(None, "这份文件里没读出可以挑的项。")
                return
            self.done.emit(fc, "")
        except Exception as exc:  # noqa: BLE001 - 细节进日志，卡片上给人话
            import sys

            print(f"[file_drop] 读核对项没成 {self._path}: {exc!r}", file=sys.stderr, flush=True)
            self.done.emit(None, "这份文件没读成。")


class FileDropCard(QFrame):
    """消息流里的一张文件卡片：文件名 + 判读 + 到哪了（放进来就读，见文件头）。"""

    #: PDF 选的页变了（2026-10-24）
    pages_changed = Signal()
    #: 「核对项」勾的变了（2026-11-04）
    check_changed = Signal()
    #: 点了右上角那个叉（2026-12-14）：从这个对话里拿掉这一份
    remove_requested = Signal()

    def __init__(self, path: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("fileDropCard")
        mark_card(self)
        self._path = path

        fmt, _kind, detail = describe_file(path)
        #: 判出来的格式与那一行判读
        self.fmt = fmt
        self.detail = detail

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(14), T.px(12), T.px(14), T.px(12))
        col.setSpacing(T.px(6))

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(T.px(4))
        name = QLabel(Path(path).name)
        name.setObjectName("fileDropName")
        name.setWordWrap(True)
        head.addWidget(name, 1)
        from ui.widgets.line_icons import IconButton

        self._remove_btn = IconButton("close", "移除", size=T.px(28), icon_size=T.px(16))
        self._remove_btn.clicked.connect(self.remove_requested)
        head.addWidget(self._remove_btn, 0, Qt.AlignmentFlag.AlignTop)
        col.addLayout(head)

        info = QLabel(detail)
        info.setObjectName("fileDropInfo")
        info.setWordWrap(True)
        col.addWidget(info)

        where = QLabel(str(Path(path).parent))
        where.setObjectName("fileDropPath")
        where.setWordWrap(True)
        col.addWidget(where)

        #: 几页（不止一页的 PDF 才有那一格）；选了哪几页（从 0 数，None = 整份）
        self.page_total = 0
        self._pages: tuple[int, ...] | None = None
        self._pages_btn: QPushButton | None = None
        #: 对话页登记成了之后记 (会话, 文件编号)：卡片上再改选页时对话页按它改名单（`chat_activity._on_card_pages`）
        self.registered = None
        #: 放进对话拿到的 [(文件编号, 名字)]（压缩包是里面每一份）：那一批「新建文件夹放入」按它放（`chat_activity._on_batch_folder`）
        self.files_got: list = []
        if fmt.startswith("pdf"):
            self.page_total = _pdf_pages(path)
        if self.page_total > 1:
            btn = QPushButton(self._pages_text())
            btn.setObjectName("fileDropPages")
            set_btn_role(btn, "ghost")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            data_tip(btn, btn.text())           # 选的页多了按钮写不下，悬停摆全文（数据）
            btn.clicked.connect(self._open_pages)
            col.addWidget(btn, 0, Qt.AlignmentFlag.AlignLeft)
            self._pages_btn = btn

        #: 「核对项」（2026-11-04）：勾的（{"items", "aspects", "columns"}，空 = 全部核）、读出来的清单、读它的线程
        self._check_pick: dict = {}
        self._catalog = None
        self._catalog_worker = None
        #: 测试置 False：读完不弹窗（模态会把离屏用例卡死），窗留在 `_check_dialog` 上给用例翻
        self._exec_dialogs = True
        self._check_dialog = None
        self._check_btn: QPushButton | None = None
        if fmt in _CHECK_PICK_FMTS:
            btn = QPushButton(self._check_text())
            btn.setObjectName("fileDropCheck")
            set_btn_role(btn, "ghost")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            data_tip(btn, btn.text())
            btn.clicked.connect(self._open_check)
            col.addWidget(btn, 0, Qt.AlignmentFlag.AlignLeft)
            self._check_btn = btn

        # 到哪了 / 结果（2026-12-13 起放进来就读，三颗键撤了，见文件头）：对话页一收下就写上
        self._status = QLabel("")
        self._status.setObjectName("fileDropInfo")
        self._status.setWordWrap(True)
        self._status.hide()
        col.addWidget(self._status)
        wire_button_cursors(self)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        """右键这张卡片：「另存为…」放进来的这一份（见文件头）。"""
        from activity.save_as import SaveItem, popup

        popup(self, event.globalPos(), [SaveItem(name=Path(self._path).name, path=self._path)],
              say=self._say_saved)
        event.accept()

    def _say_saved(self, text: str) -> None:
        """另存为的结果写在卡片最下面一行（不盖掉放进对话的那一句）。"""
        label = getattr(self, "_saved", None)
        if label is None:
            label = QLabel("")
            label.setObjectName("fileDropInfo")
            label.setWordWrap(True)
            self.layout().addWidget(label)
            self._saved = label
        label.setText(text)

    def path(self) -> str:
        """放进来的这一份的本机路径（「新建文件夹放入」按它与编号放）。"""
        return self._path

    def set_status(self, text: str) -> None:
        """到哪了（「等着放进对话」「正在放进对话」）或放完的结果（人话，不是异常）。选页、核对项那两格不藏：放进来之后照样能改。"""
        self._status.setText(str(text or ""))
        self._status.setVisible(bool(text))

    def set_result(self, text: str) -> None:
        """放完的结果写回卡片（同 `set_status`，留这个名字给收尾那几处读着顺）。"""
        self.set_status(text)

    def menu_entries(self) -> list:
        """这张卡片上那两格（选页、核对项）当右键菜单项交出去：[(名字, 点得动, 点了做什么)]。卡片还没摆出来（挂在输入框上面
        那一格里，2026-12-14）时那一块右键用它。"""
        out = []
        if self._pages_btn is not None:
            out.append((self._pages_text(), True, self._open_pages))
        if self._check_btn is not None:
            out.append((self._check_text(), self._catalog_worker is None, self._open_check))
        return out

    def pages(self) -> list[int] | None:
        """选了哪几页（从 0 数、照原件先后）；整份 = None。"""
        return list(self._pages) if self._pages else None

    def set_pages(self, pages) -> None:
        """只要这几页（None / 全选 = 整份）。真变了才发 `pages_changed`。"""
        total = self.page_total
        if total <= 1 or self._pages_btn is None:
            return
        want = tuple(sorted({int(i) for i in (pages or ()) if 0 <= int(i) < total}))
        new = want if want and len(want) < total else None
        if new == self._pages:
            return
        self._pages = new
        text = self._pages_text()
        self._pages_btn.setText(text)
        data_tip(self._pages_btn, text)
        self.pages_changed.emit()

    def _pages_text(self) -> str:
        """那一格上的字（数据：选了哪几页）。同整理页那个框的写法。"""
        from bll.formats.sheet_pick import pages_text

        if not self._pages:
            return f"页：全部（{self.page_total} 页）"
        return f"页：{pages_text(self._pages, self.page_total)}（共 {self.page_total} 页）"

    # ---------------------------------------------------------------- 核对项（2026-11-04）

    def check_pick(self) -> dict:
        """「核对项」勾的（空字典 = 全部核）。"""
        return {k: list(v) for k, v in self._check_pick.items() if v}

    def set_check_pick(self, pick: dict | None) -> None:
        """只核这几行、这几样（空 = 全部）。真变了才发 `check_changed`。"""
        from bll.ai.session_files import clean_check

        new = clean_check(pick)
        if new == self._check_pick:
            return
        self._check_pick = new
        if self._check_btn is not None:
            text = self._check_text()
            self._check_btn.setText(text)
            data_tip(self._check_btn, text)
        self.check_changed.emit()

    def _check_text(self) -> str:
        from bll.check import focus as focus_mod

        return focus_mod.picks_said(self._check_pick, self._catalog)

    def _open_check(self) -> None:
        """点「核对项」：读过就直接弹窗，没读过先在后台读一遍（读的时候那颗键灰着）。"""
        if self._catalog is not None:
            self._show_check_dialog()
            return
        if self._catalog_worker is not None:
            return
        if self._check_btn is not None:
            self._check_btn.setEnabled(False)
        # 线程挂在窗口底下、不挂在卡片底下：换对话时卡片随消息区一起删掉，挂在卡片上的线程还在跑就是 0xC0000409；
        # 窗口退出前 `main_window.stop_child_threads` 会等它停
        worker = _CatalogWorker(self._path, self.window())
        worker.done.connect(self._on_catalog)
        worker.finished.connect(worker.deleteLater)
        self._catalog_worker = worker
        worker.start()

    def _on_catalog(self, fc, said: str) -> None:
        self._catalog_worker = None
        if self._check_btn is not None:
            self._check_btn.setEnabled(True)
        if fc is None:
            self._say_saved(said)
            return
        self._catalog = fc
        if self._check_btn is not None:
            self._check_btn.setText(self._check_text())
        self._show_check_dialog()

    def _show_check_dialog(self) -> None:
        from PySide6.QtWidgets import QDialog

        from ui.widgets.check_items_dialog import CheckItemsDialog

        dlg = CheckItemsDialog(self._catalog, self._check_pick, display_name=Path(self._path).name,
                               parent=self.window())
        if not self._exec_dialogs:
            self._check_dialog = dlg
            return
        try:
            if dlg.exec() == QDialog.DialogCode.Accepted:
                self.set_check_pick(dlg.pick())
        finally:
            dlg.deleteLater()

    def _open_pages(self) -> None:
        """平铺选页的窗。确定了才改；取消什么都不动。"""
        from PySide6.QtWidgets import QDialog

        from ui.widgets.pdf_pages_dialog import PdfPagesDialog

        dlg = PdfPagesDialog(self._path, selected=self._pages, display_name=Path(self._path).name,
                             parent=self.window())
        try:
            if dlg.exec() == QDialog.DialogCode.Accepted:
                self.set_pages(dlg.pages())
        finally:
            dlg.deleteLater()


class FileBatchBar(QFrame):
    """随一句话发出去的那一批下面一行：「收入文件夹」+ 结果（见文件头）。只摆、不干活，点了发 `folder_requested(全局坐标)`。"""

    #: 点了「收入文件夹」：那颗键左下角的全局坐标（对话页在那儿弹「追加进已有 / 新建文件夹」）
    folder_requested = Signal(object)

    def __init__(self, cards: list, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("fileBatchBar")
        #: 这一批的卡片（先后同放进来的先后）
        self.cards = list(cards)
        row = QHBoxLayout(self)
        row.setContentsMargins(T.px(2), 0, T.px(2), 0)
        row.setSpacing(T.px(8))
        self._said = QLabel("")
        self._said.setObjectName("fileDropInfo")
        self._said.setWordWrap(True)
        self._said.hide()
        row.addWidget(self._said, 1)
        row.addStretch()
        self._btn = QPushButton(INTO_FOLDER)
        self._btn.setObjectName("fileBatchNewFolder")
        set_btn_role(self._btn, "outline")
        self._btn.setEnabled(False)                 # 这一批都拿到编号了才点得动（`set_ready`）
        self._btn.clicked.connect(self._click)
        row.addWidget(self._btn)
        wire_button_cursors(self)

    def _click(self) -> None:
        btn = self._btn
        self.folder_requested.emit(btn.mapToGlobal(btn.rect().bottomLeft()))

    def set_ready(self, ready: bool) -> None:
        """这一批都放完了（拿到编号的才放得进文件夹）：点得动。"""
        self._btn.setEnabled(bool(ready))

    def set_busy(self, busy: bool) -> None:
        """正在列文件夹 / 正在放：灰着，同一批不放两回（跑完由页面 `finish` 放开或收起）。"""
        self._btn.setEnabled(not busy)

    def finish(self, ok: bool) -> None:
        """放进文件夹那一趟跑完：成了收起那颗键（这一批已经在那一单里了），没成照旧能再点。"""
        if ok:
            self._btn.hide()
        else:
            self._btn.setEnabled(True)

    def show_said(self, text: str) -> None:
        """放进文件夹的结果写在这一行（这一行已经被删了就算了）。"""
        try:
            self._said.setText(str(text or ""))
            self._said.setVisible(bool(text))
        except RuntimeError:
            pass


class FileResultCard(QFrame):
    """AI 在对话里**做出来**的那份文件：文件名 + 一句说明 + 「打开」。

    定位（2026-09-20 用户「可以在会话中给到用户加工好的文件」）：在此之前转格式那几条
    出口只在工具结果里留一句「已导出到 <路径>」——而 2026-09-15 起「打开导出目录」
    那一族按钮全删了，用户拿着那句话**没有任何办法打开它**，等于没交付。

    两条口径：
    - **优先按刚写出来的那条路径打开**（同格式页 `_open_product`：产物就在这台机器上，
      刚写完，不必绕一趟云端）；路径不在了再按 file_id 走 `local_path_for` 取件。
    - 打不开要**说人话**（铁律 6）：没装对应程序、文件被占用，每种都有一句中文，
      异常只进日志。

    「存进文件夹」（2026-12-03 用户报「AI 规则维护功能没能把改好的文件真正上传进文件夹」：试转出来的那一份只在本机缓存、
    卡片上只有「打开」）：点了发 `folder_requested(全局坐标)`，页面弹「存进本单 / 存进已有文件夹 / 新建文件夹」那三项
    （`activity/save_to_folder.py`，判据同整理页），结果经 `show_said` 写在卡片底下。
    """

    #: 点了「存进文件夹」：带那颗键左下角的全局坐标（菜单弹在那儿）
    folder_requested = Signal(object)
    #: 双击预览时预览窗露不露面（对话页的 `_exec_dialogs` 交进来；离屏用例只建不露面）
    exec_preview = True

    def __init__(self, name: str, note: str = "", *, file_id: int | None = None,
                 path: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("fileDropCard")
        mark_card(self)
        self._file_id = file_id
        self._path = path
        self._name = str(name or "")

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(14), T.px(12), T.px(14), T.px(12))
        col.setSpacing(T.px(6))

        head = QLabel(f"给你做好的文件：{name}")
        head.setObjectName("fileDropName")
        head.setWordWrap(True)
        col.addWidget(head)

        if note:
            info = QLabel(note)
            info.setObjectName("fileDropInfo")
            info.setWordWrap(True)
            col.addWidget(info)

        row = QHBoxLayout()
        row.setSpacing(T.px(8))
        row.addStretch()
        self._folder_btn = QPushButton(SAVE_TO_FOLDER)
        set_btn_role(self._folder_btn, "outline")
        self._folder_btn.clicked.connect(
            lambda _=False: self.folder_requested.emit(
                self._folder_btn.mapToGlobal(self._folder_btn.rect().bottomLeft())))
        row.addWidget(self._folder_btn)
        self._open_btn = QPushButton("打开")
        set_btn_role(self._open_btn, "primary")
        self._open_btn.clicked.connect(self._open)
        row.addWidget(self._open_btn)
        col.addLayout(row)

        self._said = QLabel("")
        self._said.setObjectName("fileDropInfo")
        self._said.setWordWrap(True)
        self._said.hide()
        col.addWidget(self._said)
        wire_button_cursors(self)

    def _local_path(self) -> tuple:
        """(这份文件在本机的路径, 拿不到时那一句)：刚写出来的那条还在就用它，不在了按 file_id 取回。"""
        path = self._path
        if path and Path(path).exists():
            return path, ""
        if self._file_id is None:
            return "", "这份文件已经不在了，也没有库里的编号可以重新取回。"
        from bll.files_open import local_path_for

        return local_path_for(int(self._file_id))

    def _open(self) -> str:
        """打开这份文件。返回那句中文（离屏测试拿它当返回值）。"""
        from bll.files_open import open_file

        path, why = self._local_path()
        if not path:
            self._say(why)
            return why
        _ok, said = open_file(path)
        self._say(said)
        return said

    def preview(self) -> str:
        """双击这张卡片：进右半屏那扇预览窗（2026-12-16 用户「双击任何文件以后默认半屏预览」，`activity/file_preview`；
        CAD 与认不出的照旧交给 CAD 程序 / 电脑上的程序）。「打开」键照旧交给电脑上的程序。返回那句中文。"""
        path, why = self._local_path()
        if not path:
            self._say(why)
            return why
        from activity.file_preview import show_preview

        said = show_preview(self.window(), path, name=self._name or Path(path).name, exec_=self.exec_preview)
        self._say(said)
        return said

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            self.preview()
            return
        super().mouseDoubleClickEvent(event)

    def _say(self, text: str) -> None:
        self._said.setText(text)
        self._said.show()

    def show_said(self, text: str) -> None:
        """页面把「存进文件夹」的结果写在卡片底下（卡片已经被删了就算了）。"""
        try:
            self._say(text)
        except RuntimeError:
            pass

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        """右键这张卡片：「另存为…」做好的这一份（刚写出来的路径还在就拷它，不在了按 file_id 取回）。"""
        from activity.save_as import SaveItem, popup

        path = self._path if self._path and Path(self._path).exists() else ""
        popup(self, event.globalPos(),
              [SaveItem(name=self._name or Path(self._path).name, file_id=self._file_id, path=path)],
              say=self._say)
        event.accept()
