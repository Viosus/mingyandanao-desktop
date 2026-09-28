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
   新功能一律不再加 QMessageBox（2026-09-14 留档）。所以删了就删了，**当场说一句结果**
   「已经删掉：X，还没保存」——没保存之前关掉窗就不算数，这条退路是真的（`_on_save` 才落盘）。

④ **存到数据盘那份，不存仓库那份**（装出来的程序里仓库 config 在 `_internal/` 下、
   装在 Program Files 是只读的，往那儿写会静默失败）。窗上把两条路径都写出来。

**界面上不写提示**（2026-09-28 铁律 12）：窗顶那段「转格式时会把这些规矩连同原件一起交给模型…」、
编辑框的占位说明、各颗按钮的悬停说明、图标键灰着时「先在左边选中一条」这类为什么，全部删掉；
图标键的悬停与读屏名就是名字本身。结果那一行只说刚做的那一下成没成，不接「按「保存」才算数」
「他在这个窗里点「从文件导入」就能用上」这类下一步——没保存的状态照实写「还没保存」。

纯文字、无图标（铁律 5）。读写在 `bll/config`，拆条目在 `bll/formats/rules_doc`，这里只摆控件。
"""

from __future__ import annotations

import re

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
from ui.widgets.line_icons import IconButton
from ui.widgets.tips import bare_placeholder

#: 这扇窗改的是哪一份
RULES_NAME = "prompt_doc_format.md"

#: 这份文件非有不可的那几节（少一节就是那一种单据的规矩整段不生效）。
#: `drawing` 是图纸那一节（2026-09-23 用户「给图纸一个专门的规则区」）：CAD 来的原文都接它。
_WANT_SECTIONS = ("common", "contract", "drawing")

#: `bll/formats/rules_store` 回来的话里「下一步怎么做」那几截的记号（「请管理员照…」
#: 「稍后再点「与公司库同步」试试」「在这儿改完保存就会存上去」「看一眼没问题再按保存」
#: 「登录之后再点」「改回去按「保存」就会推上去」）。那边的字不归这扇窗改（另一会话的文件），
#: 窗上只摆事实那几截（2026-09-28 铁律 12：结果一句话说完就停）。
_GUIDE_MARKS = ("请管理员", "稍后再", "再点", "试试", "改完保存", "按保存", "按「保存」", "看一眼")


def _facts_only(said: str) -> str:
    """只留事实：按「。」「；」切成几截，带下一步记号的那截丢掉（记号在「——」后面的只丢后半）。

    **只丢整截、不改写留下来的字**：「已存在这台机器上，但没能存进公司库」这类结果一个字都不能少。
    """
    kept: list[str] = []
    for part in re.findall(r"[^。；]+[。；]?", said or ""):
        if not any(m in part for m in _GUIDE_MARKS):
            kept.append(part)
            continue
        head = part.split("——", 1)[0]
        if head != part and head.strip() and not any(m in head for m in _GUIDE_MARKS):
            kept.append(head.rstrip() + "。")
    text = "".join(kept).strip()
    if text.endswith("；"):
        text = text[:-1] + "。"
    return text


class RulesDialog(QDialog):
    """「转换规则」编辑窗。`changed` 为真表示存过，调用方据此说一句话。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.changed = False
        self._doc = _rules.RulesDoc()
        self._at = -1                      # 当前选中第几条（-1 = 没选）
        #: **列表里此刻摆的是哪一节**（section key）。`_commit` 只许写回这一节——
        #: 2026-09-23 用户报「common 的规则被自动放进 contract，contract 也交换了一个规则
        #: 回去，甚至顶掉了用户写的一条」：`currentIndexChanged` 是下拉**已经换到新一节之后**
        #: 才发的，那时按 `_current_section()` 写回，就把编辑框里（旧一节第 N 条）的正文
        #: 写进了新一节的第 N 条。写回的目标必须是「人刚才在改的那一节」，不是「下拉现在指的那一节」。
        self._shown_key = ""
        self._filling = False              # 正在重填控件，别把信号当成人的操作
        self.setWindowTitle("转换规则")
        self.setMinimumSize(880, 600)

        box = QVBoxLayout(self)
        # 窗顶原先那段「转格式时会把这些规矩连同原件一起交给模型…」的说明删了（2026-09-28 铁律 12）

        pick = QHBoxLayout()
        pick.addWidget(QLabel("单据"))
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
        # 列表下面那四颗 2026-09-26 起是图标键（加号 / 垃圾桶 / 上下折线）；悬停与读屏名就是名字
        # （IconButton 只给 label 时两样都是它），灰着不说为什么（2026-09-28 铁律 12）
        self._add_btn = IconButton("plus", label="新增一条")
        self._del_btn = IconButton("trash", label="删除这一条")
        self._up_btn = IconButton("chevron-up", label="上移")
        self._down_btn = IconButton("chevron-down", label="下移")
        for btn, slot in ((self._add_btn, self._on_add), (self._del_btn, self._on_del),
                          (self._up_btn, lambda: self._move(-1)),
                          (self._down_btn, lambda: self._move(1))):
            btn.clicked.connect(slot)
            tools.addWidget(btn)
        lbox.addLayout(tools)
        split.addWidget(left)

        self._edit = QPlainTextEdit()
        self._edit.setTabChangesFocus(True)
        bare_placeholder(self._edit, "正文")      # 占位只是这一栏的名字（铁律 12）
        split.addWidget(self._edit)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 4)
        box.addWidget(split, 1)

        # 现在生效的是哪一份、保存会写到哪一份、这是谁的规矩——数据（路径与账号），objectName 给提示护栏认
        self._where = QLabel("")
        self._where.setObjectName("rulesWhere")
        self._where.setWordWrap(True)
        self._where.setProperty("class", "infoText")
        box.addWidget(self._where)

        # 刚做的那一下的结果（存好了、删了一条还没保存、导出到哪儿…）
        self._note = QLabel("")
        self._note.setObjectName("rulesNote")
        self._note.setWordWrap(True)
        self._note.setProperty("class", "infoText")
        box.addWidget(self._note)

        row = QHBoxLayout()
        # 下面这几颗按钮一律只有名字，不带悬停说明（2026-09-28 铁律 12）。它们各自做什么：
        # 恢复出厂那一份 = 放回随程序发的规矩（只放进窗里，按保存才落盘）；
        # 导出给别人 / 从文件导入（2026-09-20 用户：「此规则可以导出给别的用户，所以导出导入功能也要做」，
        # 导入同样只放进窗里）；与公司库同步（2026-09-23 用户：「同一账号在不同电脑上需要用到同一个规则，
        # 即是说账号内要云同步，需要有一个云同步的按键」）；升为公司规矩（2026-09-26 公司知识层：
        # 把选中这一条复制成一页公司共享的知识页，个人这份一个字不动，落进公司库是「待确认」）。
        self._reset_btn = QPushButton("恢复出厂那一份")
        set_btn_role(self._reset_btn, "ghost")
        self._reset_btn.clicked.connect(self._on_reset)
        row.addWidget(self._reset_btn)
        self._export_btn = QPushButton("导出给别人")
        set_btn_role(self._export_btn, "ghost")
        self._export_btn.clicked.connect(self._on_export)
        row.addWidget(self._export_btn)
        self._import_btn = QPushButton("从文件导入")
        set_btn_role(self._import_btn, "ghost")
        self._import_btn.clicked.connect(self._on_import)
        row.addWidget(self._import_btn)
        self._sync_btn = QPushButton("与公司库同步")
        set_btn_role(self._sync_btn, "ghost")
        self._sync_btn.clicked.connect(self._on_sync)
        row.addWidget(self._sync_btn)
        self._promote_btn = QPushButton("升为公司规矩")
        set_btn_role(self._promote_btn, "ghost")
        self._promote_btn.clicked.connect(self._on_promote)
        row.addWidget(self._promote_btn)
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

        # 按下的波纹：这扇窗不经过任何页面的 `wire_button_cursors`（格式页现建现弹），自己接
        from ui.widgets import press_feedback

        press_feedback.attach(self)
        self._load()

    # ------------------------------------------------------------------ 读写

    # -------------------------------------------------- 跟着人走（公司库那一份）

    def _owner(self):
        from bll.formats.rules_store import current_owner

        got = getattr(self, "_owner_cache", None)
        if got is None:
            got = current_owner()
            self._owner_cache = got
        return got

    def _with_conn(self, fn):
        """借一次数据库连接。**连不上不是错误**——规则本来就有本机那一份可用。"""
        from bll.store import db

        try:
            conn = db.connect()
        except Exception:  # noqa: BLE001 - 没登录 / 网断 / 单机没配库，都走本机那一份
            return fn(None)
        try:
            return fn(conn)
        finally:
            conn.close()

    def _pull_once(self) -> str:
        """打开窗时从公司库取一次这个人的规则。返回要显示的那句话。

        **只在打开那一刻拉**：窗开着的时候后台去改人正在编辑的东西，是最难查的一类事故。
        """
        from bll.formats.rules_store import pull

        who = self._owner()
        if not who.username:
            # 单机 / 没登录：云端根本没有「这个人」的那一份，**连都不用连**。
            # 这一句省掉的不是零点几秒：`db.connect` 的 connect_timeout 是 8 秒，
            # 配了云库而网不通的机器上，每开一次这个窗就是 8 秒的「点了没反应」。
            return ""
        got = self._with_conn(lambda conn: pull(conn, owner=who))
        return got.said

    def _load(self) -> None:
        self._sync_said = self._pull_once()        # 先拉，再读本机那一份（拉下来会写它）
        text, where = _cfg.load_prompt_text(RULES_NAME)
        target = _cfg.user_config_dir() / RULES_NAME
        if where is None:
            # 一份都没有：这台机器上转格式只剩通用规则，说清楚，别让人以为列表是空的就没事
            text = _cfg.builtin_prompt_text(RULES_NAME)
            self._where.setText(f"这台机器上没有这份规矩。\n保存会写到：{target}")
        else:
            # 两条路径是数据；原先后面还接着「（存了之后就按数据盘那一份来，随程序发的那份不动）」
            # 那句说明，2026-09-28 铁律 12 删了
            self._where.setText(f"现在生效的是：{where}\n保存会写到：{target}")
        self._where.setText(self._where.text() + "\n" + self._owner_line())
        doc = _rules.parse(text)
        added = self._append_missing_sections(doc) if where is not None else []
        self._set_doc(doc)
        if added:
            # 打开窗时程序替人做了一件事（补进缺的节），照实说结果与「还没保存」这个状态
            self._note.setText(
                "已从出厂那一份补进「## " + "」「## ".join(added) + "」这几节（放在最后），还没保存。")

    def _append_missing_sections(self, doc: _rules.RulesDoc) -> list[str]:
        """把出厂版里有、这份里没有的**必有节**补到末尾（2026-09-23 加 drawing 一节时立的）。

        用户机器上那份规矩是他自己攒的、从不与模板合并（`bll/config` 命中第一份就整份返回），
        于是新版新增的一节在每台老机器上都不存在——转换那边会退回出厂那份并说一句，
        但人在这扇窗里**看不见、也改不了**那一节。只补 `_WANT_SECTIONS` 里的，
        人自己删掉的别的节不替他加回来；补的是整节原文，他自己的条目一字不动。
        """
        shipped = _rules.parse(_cfg.builtin_prompt_text(RULES_NAME))
        added: list[str] = []
        for key in _WANT_SECTIONS:
            if doc.section(key) is not None:
                continue
            src = shipped.section(key)
            if src is None:
                continue
            if doc.sections and doc.sections[-1].entries and doc.sections[-1].entries[-1].lines \
                    and doc.sections[-1].entries[-1].lines[-1].strip():
                doc.sections[-1].entries[-1].lines.append("")     # 节与节之间留一行空
            doc.sections.append(_rules.Section(
                key=src.key, title=src.title, header=src.header, lead=list(src.lead),
                entries=[_rules.Entry(lines=list(e.lines)) for e in src.entries]))
            added.append(key)
        return added

    def _owner_line(self) -> str:
        """「这是谁的规则、存在哪儿」——数据，一句话说清，别让人以为改的是全厂共用的那一份。

        2026-09-28 铁律 12 删掉了后面「换台机器不会跟过去 / 换台机器登同一个账号就是这一份」
        那半句解释，只留事实：谁的、存在哪儿、为什么只在本机。
        """
        who = self._owner()
        said = f"这一份是「{who.label}」的规矩"
        if who.standalone:
            # 名字里已经写着「没有登录公司账号」，不再说一遍（2026-09-28 复核）
            return said + "，只存在本机。"
        if not who.username:
            why = who.why_not or ""
            # 名字是「未登录」时，「还没登录公司账号」这句原因等于把名字又说一遍
            return said + (f"，{why}" if why and "没登录" not in why else "") + "，只存在本机。"
        pulled = getattr(self, "_sync_said", "")
        if "还没有存规则的那张表" in pulled:
            # **表还没建的时候别先许诺**（2026-09-23 放行前审逮到的）：「存在本机与公司库」原先
            # 无条件拼上去，而下半句紧接着是「公司库里还没有存规则的那张表……」——一行字里
            # 自己打自己的脸。判据只看「这一次拉取有没有撞上『表还没建』」，不另开一次连库。
            # 拉取那句话说的正是这件事，这里已经说了，**不再接一遍**（2026-09-28 复核：同一件事
            # 说两遍，后面还带着「请管理员…」）
            return said + "，公司库上那张表还没建好，暂时只存在这台机器上。"
        fact = _facts_only(pulled)
        return said + "，存在本机与公司库。" + ("　" + fact if fact else "")

    def _set_doc(self, doc: _rules.RulesDoc) -> None:
        self._doc = doc
        self._at = -1
        self._shown_key = ""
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

    def _shown_section(self) -> _rules.Section | None:
        """列表与编辑框此刻摆的那一节（写回只认它，见 `_shown_key`）。"""
        return self._doc.section(self._shown_key) if self._shown_key else None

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
        self._shown_key = sec.key if sec is not None else ""
        self._filling = True
        try:
            self._list.clear()
            if sec is not None:
                if self._has_lead(sec):
                    # 名字；「不算一条、删不掉」由删除键灰着体现，不写在名字后面（2026-09-28 铁律 12）
                    QListWidgetItem("开头的说明", self._list)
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
        return 1 if self._has_lead(self._shown_section()) else 0

    def _commit(self) -> None:
        """把编辑框里的内容写回当前那一条。**换选中项 / 保存之前都要先走这一句**
        ——不然人刚改完就切走，那几个字一声不吭地没了。"""
        # **只写回列表此刻摆的那一节**（`_shown_section`），不看下拉指到哪儿了：
        # 换节时下拉已经先变了，按它写回就是把旧一节的正文塞进新一节同一位置。
        sec = self._shown_section()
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

    def _on_promote(self) -> None:
        """选中的这一条 → 一页公司共享的知识页（待确认）。个人这份不动。"""
        self._commit()
        sec = self._shown_section()
        i = self._at - self._offset()
        if sec is None or self._at < 0 or not (0 <= i < len(sec.entries)):
            # 结果与原因，不接「先在左边选中…」（2026-09-28 铁律 12）
            on_lead = sec is not None and self._at == 0 and bool(self._offset())
            self._note.setText("「开头的说明」不能升。" if on_lead else "没有选中条目，没有升。")
            return
        entry = sec.entries[i]
        from bll.knowledge.store import promote_rule_entry

        self._note.setText(promote_rule_entry(sec.key, entry.label, entry.text))

    def _on_row(self, row: int) -> None:
        if self._filling:
            return
        self._commit()
        sec = self._shown_section()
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
        sec = self._shown_section()
        n = len(sec.entries) if sec is not None else 0
        off = self._offset()
        i = self._at - off
        on_lead = bool(off) and self._at == 0
        have = sec is not None and 0 <= i < n
        # 「开头的说明」改得、删不得、也挪不得。灰着就是灰着，悬停仍是名字本身
        # （2026-09-28 铁律 12；原先置灰时悬停换成「先在左边选中一条」「已经是第一条了」）
        self._del_btn.setEnabled(have)
        self._up_btn.setEnabled(have and i > 0)
        self._down_btn.setEnabled(have and i < n - 1)
        self._add_btn.setEnabled(sec is not None)
        self._edit.setEnabled(have or on_lead)

    # ------------------------------------------------------------------ 增删挪

    def _on_add(self) -> None:
        sec = self._shown_section()
        if sec is None:
            return
        self._commit()
        # **开头那个记号要跟着这一节的切法走**，否则这一条下次解析会被并进上一条
        sec.entries.append(_rules.make_entry(sec))
        self._fill_list(keep=len(sec.entries) - 1)
        self._edit.setFocus()
        self._note.setText("加了一条，还没保存。")

    def _on_del(self) -> None:
        sec = self._shown_section()
        at = self._at - self._offset()
        if sec is None or not (0 <= at < len(sec.entries)):
            return
        gone = sec.entries.pop(at).label
        self._at = -1
        self._fill_list(keep=at + self._offset())
        # **不弹确认框**（PySide2 + offscreen 上 QMessageBox 必段错误），当场说结果与状态：
        # 「还没保存」是事实，退路（不保存就关窗）是真的；不再接「按「关闭」就不算数」那句指路
        self._note.setText(f"已经删掉：{gone[:30]}，还没保存。")

    def _move(self, step: int) -> None:
        sec = self._shown_section()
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
        # 结果里带一个事实：正文里的「一、二、三」没跟着改（不替人重排序号，见文件头②）
        self._note.setText("挪了一条，正文里的序号没跟着改，还没保存。")

    # ------------------------------------------------------------------ 保存

    def _on_reset(self) -> None:
        builtin = _cfg.builtin_prompt_text(RULES_NAME)
        if not builtin.strip():
            self._note.setText("找不到随程序发出去的那一份，没有换。")
            return
        self._set_doc(_rules.parse(builtin))
        self._note.setText("已经放回出厂那一份，还没保存。")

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
        self._where.setText(f"现在生效的是：{path}\n保存会写到：{path}\n" + self._owner_line())
        # 再推一份到公司库这个人名下。**两件事分开报**：存本机成了而云端没成，
        # 人下次换机器才会发现规则没跟过来，而当时一个字都没说（2026-09-20 口径）。
        from bll.formats.rules_store import push

        said = f"已经存好了：{path}。"
        who = self._owner()
        if who.username:
            got = self._with_conn(lambda conn: push(conn, text, owner=who))
            said += "　" + _facts_only(got.said)
        self._note.setText(said + self._missing_note())

    # ------------------------------------------------------------------ 与公司库同步

    def _on_sync(self) -> None:
        """「与公司库同步」：公司库那一份为准换进窗里并存到本机；公司库没有就把眼前这份存上去。

        判据在 `rules_store.sync` 一处（**不比时间戳挑新的**，那边写着为什么）。
        换进来的先把本机原来那份备份，备份在哪写在提示里——人一眼看得见退路。
        """
        from bll.formats.rules_store import sync

        who = self._owner()
        text = self.text()
        got = self._with_conn(lambda conn: sync(conn, text, owner=who))
        if got.body:
            try:
                path = _cfg.save_prompt_text(RULES_NAME, got.body)
            except (PermissionError, OSError) as exc:
                self._note.setText(f"取回了公司库那一份，但存不进本机：{exc}")
                return
            self._set_doc(_rules.parse(got.body))
            self.changed = True
            self._where.setText(f"现在生效的是：{path}\n保存会写到：{path}\n" + self._owner_line())
        elif got.pushed:
            # 公司库原来没有、推上去了：本机也要落这一份，不然两边又不一样
            try:
                _cfg.save_prompt_text(RULES_NAME, text)
                self.changed = True
            except (PermissionError, OSError) as exc:
                got.said += f"　但本机这份没存下来：{exc}"
        self._note.setText(_facts_only(got.said) + self._missing_note())

    # ------------------------------------------------------------------ 导出 / 导入

    def _on_export(self) -> None:
        """写一份给别人。**导出的是窗里现在这一份**（含还没保存的改动）——
        人点「导出给别人」想给的就是眼前看到的东西。"""
        from PySide6.QtWidgets import QFileDialog

        from bll.formats.rules_store import EXPORT_SUFFIX, export_to

        text = self.text()
        if not text.strip():
            self._note.setText("一条规矩都没有，没有导出。")
            return
        who = self._owner()
        stem = (who.username or "本机") + "的转换规则"
        path, _ = QFileDialog.getSaveFileName(self, "导出转换规则", stem + EXPORT_SUFFIX,
                                              f"转换规则 (*{EXPORT_SUFFIX});;所有文件 (*)")
        if not path:
            return
        try:
            out = export_to(path, text, owner=who)
        except OSError as exc:
            self._note.setText(f"导出没成：写不了那个位置（{exc}）。")
            return
        from bll.formats.rules_store import outline

        # **把导出了什么报出来**（2026-09-23 用户「导出规则的功能现在只能错误的导出一部分规则」）：
        # 导出本来就是整份逐字，但人拿到文件看不出全不全，节数条数摆出来少一节当场看得见
        self._note.setText(f"已导出：{out}。{outline(text)}。")

    def _on_import(self) -> None:
        """读别人给的那一份。**只放进窗里，不落盘**——同「恢复出厂那一份」那条口径：
        覆不覆盖自己那一份，由人看过之后按保存决定。"""
        from PySide6.QtWidgets import QFileDialog

        from bll.formats.rules_store import EXPORT_SUFFIX, import_from

        path, _ = QFileDialog.getOpenFileName(
            self, "选别人给的那份转换规则", "",
            f"转换规则 (*{EXPORT_SUFFIX} *.md);;所有文件 (*)")
        if not path:
            return
        body, said = import_from(path)
        if not body:
            self._note.setText(said)
            return
        from bll.formats.rules_store import outline

        self._set_doc(_rules.parse(body))
        self._note.setText(_facts_only(said) + outline(body) + "。" + self._missing_note())

    # ------------------------------------------------------------------ 说人话

    def _missing_note(self) -> str:
        """节名少了、或者有条目指不明白 / 写了也不生效，就当场说。

        **静默不生效是这条链上最难发现的失败**：规矩是厂里的人在这扇窗里一条条长出来的，
        闸门就该架在源头（2026-09-23）。只提醒、不拦、不改一个字——`rules_lint` 那边
        只查两件可判定的事，判据收得很窄（第一版在真文件上精度只有 40%，误报会让人
        学会忽略提醒，那比没有提醒还糟）。
        """
        got = {s.key for s in self._doc.sections if s.entries or s.lead}
        missing = [k for k in _WANT_SECTIONS if k not in got]
        said = ""
        if missing:
            # 查出来的事实：少了哪几节、那几节的规矩发不出去（不是说明怎么改）
            said = ("　这份规矩里没有「## " + "」「## ".join(missing)
                    + "」这一节，对应的规矩一条都不会发给模型。")
        try:
            from bll.formats.rules_lint import lint, say

            said += say(lint(self._doc))
        except Exception:  # noqa: BLE001 - 提醒坏了不该让人存不了规矩
            pass
        return said

    def _say(self) -> None:
        if not self._doc.sections:
            self._note.setText("这份规矩里一节都没有。")
            return
        note = self._missing_note()
        self._note.setText(note.lstrip("　") if note else "")
