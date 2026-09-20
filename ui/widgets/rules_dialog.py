"""在应用里改「转换规则」那份知识库——**按条目改，不摆原始 prompt**。

由来：2026-09-18 用户先要「规则需要能在应用里面改，在格式界面里面设置一个按键」，
当天又报**「修改规则一栏显示了裸露的 prompt，应该按序号显示为一条条的条目，
可以选择新增或者删除条目」**。第一版直接摆一个大文本框，里面是发给模型的原始 markdown
（`##`、反引号、缩进、`- `），厂里的人看到的不是「规矩」，是一段代码。
现在：上面挑一种单据，左边按 1 / 2 / 3 列这一节的条目，右边改选中那一条，
底下新增 / 删除 / 上移 / 下移。

**四条别退回去的**：

① **拆条目只分组、不改写任何一行**（`bll/formats/rules_doc`，往返无损，有真文件的用例钉着）。
   这份文件装的是厂里的人一条条攒出来的经验，编辑器吃掉一行**不会有任何一处报错**
   ——下一次转出来的单据只是「格式有点不对」，没人会想到是这儿弄丢的。

② **不替人重排序号**。正文里有「按上面第四条排好」「照 common 第四条排」这种互相指路的
   说法，删一条就把序号顺下来，会把那些指路悄悄指到别的条上。左边那一列 1 / 2 / 3 只是
   显示用的编号，和正文里的「一、二、三」是两回事。

③ **删除不弹确认框**。本仓实测 `QMessageBox.exec()` 在 PySide2 + offscreen 上必段错误，
   新功能一律不再加 QMessageBox（2026-09-14 留档）。所以删了就删了，但**当场说一句**
   「没保存之前按关闭就不算数」——人有退路，且那退路是真的。

④ **存到数据盘那份，不存仓库那份**（装出来的程序里仓库 config 在 `_internal/` 下、
   装在 Program Files 是只读的，往那儿写会静默失败）。窗上把两条路径都写出来。

纯文字、无图标（铁律 5）。读写在 `bll/config`，拆条目在 `bll/formats/rules_doc`，这里只摆控件。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from bll import config as _cfg
from bll.formats import rules_doc as _rules
from ui.styles.loader import set_btn_role

#: 这扇窗改的是哪一份
RULES_NAME = "prompt_doc_format.md"

#: 这份文件非有不可的那几节（少一节就是那一种单据的规矩整段不生效）
_WANT_SECTIONS = ("common", "contract")


class RulesDialog(QDialog):
    """「转换规则」编辑窗。`changed` 为真表示存过，调用方据此说一句话。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.changed = False
        self._doc = _rules.RulesDoc()
        self._at = -1                      # 当前选中第几条（-1 = 没选）
        self._filling = False              # 正在重填控件，别把信号当成人的操作
        self.setWindowTitle("转换规则（喂给 AI 的格式细节）")
        self.setMinimumSize(880, 600)

        box = QVBoxLayout(self)
        head = QLabel(
            "转格式时会把这些规矩连同原件一起交给模型：需方和项目名称怎么分、日期写成什么样子、"
            "玻璃配置写全称、加工要求怎么编号、哪几条不往合同上印。改完保存，下一次转换就按新的来，"
            "不用重启。")
        head.setWordWrap(True)
        head.setProperty("class", "infoText")
        box.addWidget(head)

        pick = QHBoxLayout()
        pick.addWidget(QLabel("这一种单据："))
        self._sec = QComboBox()
        self._sec.currentIndexChanged.connect(self._on_section)
        pick.addWidget(self._sec, 1)
        box.addLayout(pick)

        split = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        lbox = QVBoxLayout(left)
        lbox.setContentsMargins(0, 0, 0, 0)
        self._list = QListWidget()
        self._list.currentRowChanged.connect(self._on_row)
        lbox.addWidget(self._list, 1)
        tools = QHBoxLayout()
        self._add_btn = QPushButton("新增一条")
        self._del_btn = QPushButton("删除这一条")
        self._up_btn = QPushButton("上移")
        self._down_btn = QPushButton("下移")
        for btn, slot in ((self._add_btn, self._on_add), (self._del_btn, self._on_del),
                          (self._up_btn, lambda: self._move(-1)),
                          (self._down_btn, lambda: self._move(1))):
            set_btn_role(btn, "ghost")
            btn.clicked.connect(slot)
            tools.addWidget(btn)
        lbox.addLayout(tools)
        split.addWidget(left)

        self._edit = QPlainTextEdit()
        self._edit.setTabChangesFocus(True)
        self._edit.setPlaceholderText("左边选一条，这里改它的正文。")
        split.addWidget(self._edit)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 4)
        box.addWidget(split, 1)

        self._where = QLabel("")
        self._where.setWordWrap(True)
        self._where.setProperty("class", "infoText")
        box.addWidget(self._where)

        self._note = QLabel("")
        self._note.setWordWrap(True)
        self._note.setProperty("class", "infoText")
        box.addWidget(self._note)

        row = QHBoxLayout()
        self._reset_btn = QPushButton("恢复出厂那一份")
        set_btn_role(self._reset_btn, "ghost")
        self._reset_btn.setToolTip("把这台机器上改过的那一份丢掉，回到随程序发出去的规矩。"
                                   "点了还要再按「保存」才落盘。")
        self._reset_btn.clicked.connect(self._on_reset)
        row.addWidget(self._reset_btn)
        row.addStretch()

        buttons = QDialogButtonBox()
        self._save_btn = buttons.addButton("保存", QDialogButtonBox.ButtonRole.AcceptRole)
        set_btn_role(self._save_btn, "primary")
        close_btn = buttons.addButton("关闭", QDialogButtonBox.ButtonRole.RejectRole)
        set_btn_role(close_btn, "outline")
        buttons.accepted.connect(self._on_save)
        buttons.rejected.connect(self.reject)
        row.addWidget(buttons)
        box.addLayout(row)

        self._load()

    # ------------------------------------------------------------------ 读写

    def _load(self) -> None:
        text, where = _cfg.load_prompt_text(RULES_NAME)
        target = _cfg.user_config_dir() / RULES_NAME
        if where is None:
            # 一份都没有：这台机器上转格式只剩通用规则，说清楚，别让人以为列表是空的就没事
            text = _cfg.builtin_prompt_text(RULES_NAME)
            self._where.setText(f"这台机器上还没有这份规矩。保存会写到：{target}")
        else:
            self._where.setText(f"现在生效的是：{where}\n保存会写到：{target}"
                                + ("（就是这一份）" if where == target else
                                   "（存了之后就按数据盘那一份来，随程序发的那份不动）"))
        self._set_doc(_rules.parse(text))

    def _set_doc(self, doc: _rules.RulesDoc) -> None:
        self._doc = doc
        self._at = -1
        self._filling = True
        try:
            self._sec.clear()
            for sec in doc.sections:
                self._sec.addItem(sec.label, sec.key)
        finally:
            self._filling = False
        if doc.sections:
            self._sec.setCurrentIndex(0)
            self._fill_list()
        else:
            self._list.clear()
            self._edit.setPlainText("")
        self._say()

    def _current_section(self) -> _rules.Section | None:
        key = self._sec.currentData()
        return self._doc.section(str(key)) if key else None

    # ------------------------------------------------------------------ 列表

    def _has_lead(self, sec) -> bool:
        """这一节开头有没有「不属于任何一条」的正文。

        **有就要摆出来**：既不是「一、」也不是 `- ` 的段落会落在这儿，
        如果界面上不显示，人既看不见也改不了，还会以为这一节是空的
        （而它照样在发给模型）。它不能删、不能挪，只能改。
        """
        return sec is not None and any(ln.strip() for ln in sec.lead)

    def _fill_list(self, keep: int = 0) -> None:
        sec = self._current_section()
        self._filling = True
        try:
            self._list.clear()
            if sec is not None:
                if self._has_lead(sec):
                    QListWidgetItem("开头的说明（不算一条规矩，删不掉）", self._list)
                for i, entry in enumerate(sec.entries, start=1):
                    QListWidgetItem(f"{i}.　{entry.label}", self._list)
        finally:
            self._filling = False
        self._at = -1
        n = self._list.count()
        if n:
            self._list.setCurrentRow(max(0, min(keep, n - 1)))
        else:
            self._edit.setPlainText("")
        self._sync_buttons()

    def _offset(self) -> int:
        """列表里第 0 行是不是「开头的说明」（是的话条目从第 1 行起）。"""
        return 1 if self._has_lead(self._current_section()) else 0

    def _commit(self) -> None:
        """把编辑框里的内容写回当前那一条。**换选中项 / 保存之前都要先走这一句**
        ——不然人刚改完就切走，那几个字一声不吭地没了。"""
        sec = self._current_section()
        if sec is None or self._at < 0:
            return
        off = self._offset()
        if off and self._at == 0:
            sec.lead = self._edit.toPlainText().rstrip("\n").split("\n") + [""]
            return
        i = self._at - off
        if 0 <= i < len(sec.entries):
            _rules.set_entry_text(sec.entries[i], self._edit.toPlainText())

    def _on_section(self) -> None:
        if self._filling:
            return
        self._commit()
        self._fill_list()

    def _on_row(self, row: int) -> None:
        if self._filling:
            return
        self._commit()
        sec = self._current_section()
        self._at = row
        off = self._offset()
        if sec is not None and off and row == 0:
            self._edit.setPlainText("\n".join(sec.lead).strip("\n"))
        elif sec is not None and 0 <= row - off < len(sec.entries):
            self._edit.setPlainText(sec.entries[row - off].text)
        else:
            self._edit.setPlainText("")
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        sec = self._current_section()
        n = len(sec.entries) if sec is not None else 0
        off = self._offset()
        i = self._at - off
        on_lead = bool(off) and self._at == 0
        have = sec is not None and 0 <= i < n
        # 「开头的说明」改得、删不得、也挪不得
        self._del_btn.setEnabled(have)
        self._up_btn.setEnabled(have and i > 0)
        self._down_btn.setEnabled(have and i < n - 1)
        self._add_btn.setEnabled(sec is not None)
        self._edit.setEnabled(have or on_lead)

    # ------------------------------------------------------------------ 增删挪

    def _on_add(self) -> None:
        sec = self._current_section()
        if sec is None:
            return
        self._commit()
        # **开头那个记号要跟着这一节的切法走**，否则这一条下次解析会被并进上一条
        sec.entries.append(_rules.make_entry(sec))
        self._fill_list(keep=len(sec.entries) - 1)
        self._edit.setFocus()
        self._note.setText("加了一条。改完按「保存」才落盘。")

    def _on_del(self) -> None:
        sec = self._current_section()
        at = self._at - self._offset()
        if sec is None or not (0 <= at < len(sec.entries)):
            return
        gone = sec.entries.pop(at).label
        self._at = -1
        self._fill_list(keep=at + self._offset())
        # **不弹确认框**（PySide2 + offscreen 上 QMessageBox 必段错误），改成当场说清退路
        self._note.setText(f"已经删掉：{gone[:30]}。没保存之前按「关闭」就不算数。")

    def _move(self, step: int) -> None:
        sec = self._current_section()
        at = self._at - self._offset()
        if sec is None or not (0 <= at < len(sec.entries)):
            return
        self._commit()
        to = at + step
        if not 0 <= to < len(sec.entries):
            return
        sec.entries[at], sec.entries[to] = sec.entries[to], sec.entries[at]
        self._at = -1
        self._fill_list(keep=to + self._offset())
        self._note.setText("挪了一条。**正文里的「一、二、三」没有跟着改**"
                           "——那几个序号是正文的一部分，别处还有「按上面第四条」这种指路。"
                           .replace("**", ""))

    # ------------------------------------------------------------------ 保存

    def _on_reset(self) -> None:
        builtin = _cfg.builtin_prompt_text(RULES_NAME)
        if not builtin.strip():
            self._note.setText("找不到随程序发出去的那一份，这次没动你改的内容。")
            return
        self._set_doc(_rules.parse(builtin))
        self._note.setText("已经把出厂那一份放回来了——还没落盘，按「保存」才算数。")

    def text(self) -> str:
        """现在这些条目拼回去是什么样子（保存写的就是它；用例也看它）。"""
        self._commit()
        return _rules.build(self._doc)

    def _on_save(self) -> None:
        text = self.text()
        try:
            path = _cfg.save_prompt_text(RULES_NAME, text)
        except PermissionError as exc:
            self._note.setText(str(exc))
            return
        except OSError:
            self._note.setText(f"存不下去：写不了 {_cfg.user_config_dir() / RULES_NAME}。"
                               "数据盘可能不在、或者这个目录没有写权限。")
            return
        self.changed = True
        self._where.setText(f"现在生效的是：{path}\n保存会写到：{path}（就是这一份）")
        self._note.setText(f"已经存好了：{path}。下一次转换就按新的来。" + self._missing_note())

    # ------------------------------------------------------------------ 说人话

    def _missing_note(self) -> str:
        """节名少了就当场说——静默不生效是这条链上最难发现的失败。"""
        got = {s.key for s in self._doc.sections if s.entries or s.lead}
        missing = [k for k in _WANT_SECTIONS if k not in got]
        if not missing:
            return ""
        return ("　要注意的：这份规矩里没有「## " + "」「## ".join(missing)
                + "」这一节，对应的那些规矩这一次一条都不会发给模型。")

    def _say(self) -> None:
        if not self._doc.sections:
            self._note.setText(
                "这份规矩里一节都没有（`## common` 那样的节名），所以这里一条都列不出来。"
                "点「恢复出厂那一份」拿回随程序发的那一份，或者找管理员看一眼这个文件。")
            return
        note = self._missing_note()
        self._note.setText(note.lstrip("　") if note else "")
