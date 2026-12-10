"""「优化转换规则」那一扇窗（2026-11-01，明言AI 常用工具栏的第一样；判据在 `bll/rules/optimize.py`）。

用户原话：「只要把人工做的正确格式的文件和所有的输入给到ai会话窗口，会话就会自行对转换规则进行优化……
用户需要可以自行选择修改的规则的分类。」

窗里只有名字（铁律 12）：两个文件框——「人工做的文件」（只装一份）、「输入的文件」（几份都行，框底下照整理页那样
有「临时信息」小文本框）——与「改哪几类规则」那一排勾选（同「AI 规矩」里「版式」那一排，`LayoutChecks`），
底下「开始优化」「取消」。**人工那份和输入分两个框放，程序就不用让模型猜哪份是哪份**。
「开始优化」要人工那份有了、输入有文件或写了临时信息才亮（灰着不说为什么，铁律 12）。

资源页拖来的「库里的文件」（{id, name}）框自己不取件：交给调用方给的 `fetch_library(行, 取回来之后)`，
取回本机之后照常放进框里，并记住它在库里的编号——开始优化时这几份不再登记一遍（同对话页收库里的文件）。

粘贴（2026-11-24 用户「在所有可以放文件的框里加上黏贴功能」）：这扇窗是模态的，主窗口那一份 Ctrl+V 进不来，所以窗上
自己装一份 `PasteFiles`，交给窗自己的 `paste_files` / `paste_image`：指针停在哪个框上就进哪个框，否则进「输入的文件」；
两个框右键都有「粘贴」。截图存成一份 PNG 再放（`paste_files.save_image`）；临时信息框存图没成那一句写在窗底下。

纯界面：点「开始优化」只是把 `values()` 交出去（窗关上），开新对话、登记文件、发那句话是对话页的事。
QDialog 不是 QMessageBox（PySide2 + offscreen 上 QMessageBox.exec 必段错误），并进 `tools/win7_dialog_sweep.py`。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.check_drop_box import CheckDropBox
from ui.widgets.layout_checks import LayoutChecks


def _key(path: str) -> str:
    return str(Path(str(path)).resolve()).lower() if path else ""


class RuleOptimizeDialog(QDialog):
    """`layouts`：「改哪几类规则」一开始勾哪几类（规则版式的写法）。`fetch_library(rows, done)`：库里的文件怎么取回本机，
    `done([(本机路径, 原名, 编号), …], 没取回来的那一句)` 在界面线程上回调；不给就不收库里的文件。"""

    def __init__(self, parent: QWidget | None = None, *, layouts: str = "contract", fetch_library=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("优化转换规则")
        self.setModal(True)
        self.setMinimumWidth(T.px(560))
        self._fetch_library = fetch_library
        #: 本机路径（归一过）→ (库里的编号, 原名)：资源页拖来、取回本机的那几份
        self._library: dict[str, tuple[int, str]] = {}

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(10))
        #: 结果那一句（取不回库里的文件、存不下截图这类），平时空着；摆在「改哪几类规则」下面（框接它的信号，先建）
        self._said = QLabel("")
        self._said.setObjectName("ruleOptimizeSaid")
        self._said.setWordWrap(True)

        boxes = QHBoxLayout()
        boxes.setSpacing(T.px(10))
        self._human = CheckDropBox("人工做的文件", self, single=True)
        self._human.setObjectName("ruleOptimizeHuman")
        self._inputs = CheckDropBox("输入的文件", self, notes="临时信息")
        self._inputs.setObjectName("ruleOptimizeInputs")
        for box in (self._human, self._inputs):
            box.setMinimumHeight(T.px(220))
            box.changed.connect(lambda b=box: self._settle(b))
            box.clicked.connect(lambda b=box: self._pick(b))
            if callable(fetch_library):
                box.library_handler = lambda rows, b=box: self._take_library(b, rows)
            box.paste_handler = lambda rows, paths, image, b=box: self._paste_into(b, rows, paths, image)
            box.notice.connect(self._said.setText)
            boxes.addWidget(box, stretch=1)
        self._inputs.notes_changed.connect(self._sync)
        self._inputs.paste_failed.connect(self._said.setText)
        col.addLayout(boxes, stretch=1)

        col.addWidget(QLabel("改哪几类规则"))
        self._layouts = LayoutChecks(self)
        self._layouts.set_value(layouts or "contract")
        col.addWidget(self._layouts)
        col.addWidget(self._said)


        row = QHBoxLayout()
        row.addStretch(1)
        self._cancel = QPushButton("取消")
        set_btn_role(self._cancel, "ghost")
        self._cancel.clicked.connect(self.reject)
        row.addWidget(self._cancel)
        self._start = QPushButton("开始优化")
        self._start.setObjectName("ruleOptimizeStart")
        set_btn_role(self._start, "primary")
        self._start.clicked.connect(self.accept)
        row.addWidget(self._start)
        col.addLayout(row)
        wire_button_cursors(self)
        self._sync()
        from ui.widgets.paste_files import PasteFiles

        #: 这扇窗自己的 Ctrl+V（模态窗里主窗口那一份进不来）
        self._paste = PasteFiles(self, lambda: self)

    # ---------------------------------------------------------------- 放文件

    def _pick(self, box: CheckDropBox) -> None:
        """点了框：从电脑上选（人工那份只要一份）。"""
        from PySide6.QtWidgets import QFileDialog

        if box is self._human:
            path, _ = QFileDialog.getOpenFileName(self, "人工做的文件", "")
            paths = [path] if path else []
        else:
            paths, _ = QFileDialog.getOpenFileNames(self, "输入的文件", "")
        if paths:
            box.add_paths(paths)

    def _take_library(self, box: CheckDropBox, rows) -> None:
        """资源页拖来的库里的文件：交给调用方取回本机，回来照常放进框里、记住编号。"""
        rows = [r for r in rows or () if isinstance(r, dict) and r.get("id") is not None]
        if not rows or not callable(self._fetch_library):
            return

        def done(got, said: str = "") -> None:
            if said:
                self._said.setText(str(said))
            paths, names = [], {}
            for path, name, fid in got or ():
                if not path:
                    continue
                try:
                    self._library[_key(path)] = (int(fid), str(name or ""))
                except (TypeError, ValueError):
                    continue
                paths.append(path)
                names[path] = str(name or "")
            if paths:
                box.add_paths(paths, names=names)

        said = self._fetch_library(rows, done)
        if said:
            self._said.setText(str(said))

    # ---------------------------------------------------------------- 粘贴（2026-11-24）

    def paste_files(self, rows: list[dict], paths: list[str]) -> str:
        """Ctrl+V 收文件：指针停在哪个框上就进哪个框，否则进「输入的文件」。"""
        return self._paste_into(self._paste_target(), rows, paths)

    def paste_image(self, image) -> str:
        """Ctrl+V 时剪贴板上只有一张截图：存成一份 PNG，进哪个框同 `paste_files`。"""
        return self._paste_into(self._paste_target(), [], [], image)

    def _paste_target(self) -> CheckDropBox:
        return self._human if (self._human.isVisible() and self._human.underMouse()) else self._inputs

    def _paste_into(self, box: CheckDropBox, rows, paths, image=None) -> str:
        if rows:
            if box.library_handler is None:
                return ""
            self._take_library(box, rows)
            return ""
        if not paths and image is not None:
            from ui.widgets.paste_files import save_image

            path, why = save_image(image)
            if not path:
                self._said.setText(why)
                return why
            paths = [path]
        if not paths:
            return ""
        if box is self._human:
            paths = list(paths)[-1:]            # 人工那份只装一份
        _n, said = box.add_paths(list(paths))
        return said

    # ---------------------------------------------------------------- 取值

    def _settle(self, box: CheckDropBox) -> None:
        """框里的文件变了。文件框放进文件时先写「N 份文件，正在读…」、等页面读完再改（`_show_pending`）——
        这扇窗里没有读这一步，不改的话那句橙字一直挂着（CLAUDE.md 2026-09-16「屏幕上的『正在读…』必须有人收」）。"""
        paths = box.paths()
        if paths:
            box.set_result(f"{len(paths)} 份文件", [(p, "") for p in paths])
        self._sync()

    def _sync(self) -> None:
        ready = bool(self._human.paths()) and bool(self._inputs.paths() or self._inputs.notes_text().strip())
        self._start.setEnabled(ready)

    def _entries(self, box: CheckDropBox) -> list[dict]:
        out = []
        for path in box.paths():
            lib = self._library.get(_key(path))
            if lib is not None:
                out.append({"file_id": lib[0], "name": lib[1] or box.display_name(path), "path": path})
            else:
                out.append({"path": path, "name": box.display_name(path)})
        return out

    def values(self) -> dict:
        """点「开始优化」之后交出去的：人工那份、输入几份（{path, name} 或带 file_id 的库里文件）、临时信息、改哪几类。"""
        return {"human": self._entries(self._human), "inputs": self._entries(self._inputs),
                "notes": self._inputs.notes_text().strip(), "layouts": self._layouts.currentData()}
