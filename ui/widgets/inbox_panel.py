"""资源页文件夹里的「AI收件箱」页签（2026-09-28）。

只摆一份 `bll/inbox/service.InboxResult`，业务一件不做：填写、确认、撤回、打开出处、让 AI 读、重新核对、
停止都发信号交给资源页（`activity/orders_activity.py`）去办，那边再交给 `bll/inbox/answers` 与
`activity/inbox_board`。

摆法：
- 顶上一句结论（`InboxResult.summary()`）+ 转圈 + 停止 + 图标键（复制追问清单 / 让 AI 读一遍 / 重新核对，
  收件规则开关打开时多一颗「收件规则」，跳到知识库「AI 规矩」并筛好「收件核对」）；
- 一棵树：没收到 / 有冲突 / 可推断 / 已收到 / 不算缺 / 不用问·待定·可不填（后两组缺省收起，2026-10-04 起
  「不算缺」由 `bll/inbox/service` 分出）、工厂能不能做、说明。
  每行三列：项 | 值 | 从哪来。**规则依据、原文片段、哪几行要问，一律放悬停**（铁律 12：界面只写名字、数据、结果）。
- 双击：没收到 / 没收齐 / 有冲突 / 可推断 → 补答小窗；已收到 → 打开出处那份文件。右键菜单同几样。
纯文字（铁律 5）。

「不算缺」（2026-10-04 用户拍板「是否无关紧要用户也需要判断」，判法在 `bll/inbox/policy.py`）：
- 右键按行摆：「不算缺…」（现在算缺、判得的行，`excusable`）/「撤回不算缺」（这一单那一格还在就有——被证据盖过去的
  也撤得掉，评审第 16 条）/「这一单还是要问」（按收件规则放过的行）/「撤回要问」/「看规则」（有规则编号或待审核规则的行）。
  可推断行的菜单不变（填写… / 确认）。填写窗里也有一颗「不算缺」。
- 「不算缺…」弹 `ui/widgets/inbox_excuse_dialog.InboxExcuseDialog`：窗里要的数据（开关、客户、条件能摆的值、
  没读到的文件、试跑、规则全文）由资源页经 `excuse_context(key)` 交进来，这里只管弹窗与把人的选择发出去
  （`excuse_requested`）——这一份控件不做业务。测试缝同补答小窗：`exec_dialogs=False` + `excuse_hook`。
- 「从哪来」那一格：被放过的写「按规则「…」」或「人工（谁）」；悬停接上 `rule_notes`（按哪条规则、谁几号确认、
  理由、这一单人工判的、待审核的、要等哪一项定下来——都是数据）。`_signature` 带上这几格，判完之后状态与值都没变，
  不带的话页签不重摆，人看到的就是点了没反应。

直接选（2026-10-21 用户在截图上批的：「更改为可直接勾选的是/否，是则跳出填空框或其它选项的选择」；
2026-10-22 用户：「选项的 ui 做的太粗糙，希望做成下拉式列表，如果核查出来了是选项中的某一项，直接显示此选项」）：
- 单选题没着落（没收到 / 没收齐 / 有冲突 / 可推断 / 人工填的 / 已确认）那一行，「值」那一格摆一个下拉（`_ChoiceCell`），
  列这一项的全部选项（「否 / 是」题就是「是」「否」，钢化是「全钢 / 半钢 / 弯钢 / 不钢化」，包装是那几种包法）。
  核查推断出来的、人填过 / 确认过的正好是一个选项时下拉直接摆着它；没收到的下拉里摆灰色「未提供」；
  没收齐、有冲突的不摆选项，原来那句值跟在后面。下拉一样宽排成一列（`_COMBO_MIN_W`）。
  文件里读到的（已收到）照旧只摆字。下拉不收滚轮（`_ChoiceCombo`）：滚动这棵树时指针扫过它，不许替人记下一个答案。
- 选一个不用再写什么、后面也不跟着问的选项：当场记下（可推断的、选的正好是推断的那一个 = 确认推断）。
- 选一个要写具体的、或后面跟着要问几项的选项：弹 `InboxPickDialog`——选了「其他」写是什么、跟着的那几项
  （`checklist.follow_ups`：选了这一个之后才问的，比如钢化之后的马克、夹层之后的胶片）一起填，点「保存」一次记下
  （`answers_requested`）。窗里**一格都不预填**（铁律 3），空着的就是没填。没记下（取消了、写库没成）下拉放回原来那一个。
- 下拉在 `_ROLE` 那份数据之外另记在 `_cells`（测试从 `tests/probes_inbox.py` 取）；那一行原来的字（「未提供」、可推断的值）照旧在
  `text(1)` 里、字色透明——复制、读屏、测试看的仍是它。

有冲突的那一行与「选了什么都没发生」（2026-12-12 用户：「一些下拉选不上——比如磨边『精磨四边』、是 / 否的项」；
「审单查出几份文件说法不一样时，人要能在审单里挑对的那一个」。真鼠标、真键盘在 PySide6 与 PySide2 上点过，
`tests/test_inbox_choice_clicks_1212.py`）：
- 下拉里先摆几份资料各写的那几种、弹出来的列表里每一项后面接是哪份资料说的（`_NoteDelegate`，收起时只摆名字）；
  填空题有冲突也摆下拉，末尾「其他…」弹补答小窗自己写（小窗里几份资料各写的摆成能挑能改的下拉，一格不预填）。
  项与先后全在 `view.cell_entries`（网页版、订单助手卡同一份）。人在这一行上填过（老格子没记 `seen`）的下拉上摆着他填的那一个。
- 列表开着时不重摆（`show_result` 攒着那一份，列表收起再摆）：原先后台读完一份文件交来新的一份，整棵树当场重摆，
  开着列表的那个下拉被收掉，人点下去的那一项落了空。
- 记没记下看页签手上那一份结论换没换（`_on_pick`）：原先只看「这一格还在不在」，记下了而摆的样子一个字没变时
  把下拉放回了原来那一个。

「AI审单」页「审几个文件」那一页（散件，`set_loose`，2026-12-12 取代原先的只读）：下拉照样能挑、「其他…」照样能写，
右键与双击只有填写、确认、撤回、打开出处文件（`view.row_data(loose=True)`）；写进去是 AI审单页的事
（`bll/inbox/actions.write_loose`，按审单键存，`bll/inbox/loose_answers`）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QMenu,
                               QPushButton, QSizePolicy, QStyledItemDelegate, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from bll.widgets.theme import T
from ui.styles.loader import refresh_style, set_btn_role, wire_button_cursors
from ui.widgets.note_line import NoteLine
from ui.widgets.busy_spinner import BusySpinner
from ui.widgets.date_field import DateField, looks_like_date
from ui.widgets.line_icons import IconButton
from ui.widgets.temper_pick_dialog import TemperPickDialog
from ui.widgets.tips import bare_placeholder, data_tip, item_data_tip

_ROLE = Qt.ItemDataRole.UserRole
#: 页签上摆的字与判据（每一行的名字 / 值 / 从哪来 / 悬停、哪几行能补答、下拉、右键菜单、几组怎么分）2026-10-27 挪进
#: `bll/inbox/view.py`（网页版同一份），这里转引
from bll.inbox import view as _view  # noqa: E402

_COLUMNS = _view.COLUMNS
#: 下拉至少这么宽（逻辑像素，随字号缩放），一列排齐
_COMBO_MIN_W = 120
#: 弹出来的列表里名字后面接着出处时，列表最宽这么多（再长截掉，2026-12-12）
_POPUP_MAX_W = 480
#: 列表开着时攒下的那一份多久看一次列表收了没有（毫秒，2026-12-12）
_PENDING_POLL_MS = 120
option_name = _view.option_name
_group_key = _view.group_key


def _relaxed(r) -> tuple:
    """收件规则与这一单的人工判断改过的那几格（`policy.apply` 写的）。老结果（没套过规则的）各格都是缺省值。"""
    return (getattr(r, "required", None), bool(getattr(r, "partial_ok", False)), getattr(r, "excused_kind", ""),
            getattr(r, "excused_by", ""), getattr(r, "waived_by", ""), getattr(r, "asked_by", ""),
            tuple(getattr(r, "rule_ids", ()) or ()), tuple(getattr(r, "pending_rules", ()) or ()),
            tuple(getattr(r, "waiting_rules", ()) or ()), bool(getattr(r, "excusable", False)),
            tuple(getattr(r, "rule_notes", ()) or ()))


def _signature(result, ai_said: str) -> tuple:
    """这一份摆出来是什么样（比「要不要重摆」用）：每一项的状态、值、出处、说明、算不算缺的那几格，外加结论与说明页。
    「算不算缺」那几格必须在里面（2026-10-04）：标了「不算缺」之后状态与值一个字没变，不带它们页签就不重摆。"""
    items = tuple((r.spec.key, r.status, r.value, r.note, _sources(r.evidences),
                   tuple((e.value, e.quote, e.rule) for e in r.evidences), _relaxed(r),
                   bool(getattr(r.spec, "important", False))) for r in result.items)
    cap = result.capability
    cap_sig = (cap.summary, tuple((g.config, g.status, g.lines, tuple(g.reasons)) for g in cap.groups),
               len(cap.missing)) if cap is not None else None
    # 产品明细与尺寸展开的那几行（2026-10-14）：读后记录多读出一行、改了一个尺寸，状态与值可能都没变
    products = tuple(getattr(result, "products", None) or ())
    # 工艺审核逐片那一组（2026-10-19）：参数表读出来之后每一片的结论会变，别的一个字都没变
    rv = getattr(result, "review", None)
    rv_sig = (rv.summary, rv.note, tuple(rv.missing),
              tuple((r.no, r.size, r.name, r.status, tuple(r.reasons)) for r in rv.rows)) if rv is not None else None
    # 世上没有的玻璃（2026-11-17）：摆的是哪几种、哪几层
    gx_sig = tuple((f.config, f.layers, f.source) for f in (getattr(result, "nonexistent", None) or ()))
    return (result.order_id, result.summary(), items, cap_sig, tuple(result.notes), ai_said, products, rv_sig, gx_sig)


def _paint_red(item: QTreeWidgetItem, columns) -> None:
    """这一行（这几格）的字标红（2026-11-17 审单详情标红，判据在 `bll/inbox/view.py`）。颜色是界面元素，每次摆时现取。"""
    from ui.widgets.line_icons import token_color

    red = QBrush(token_color("state.error"))
    for c in columns:
        item.setForeground(c, red)


_inline = _view.inline
_sources = _view.sources
_tooltip = _view.tooltip


#: 下拉里那一项是哪份资料说的（出处，数据）存在这个角色上；列表里由 `_NoteDelegate` 接在名字后面画，
#: 下拉收起时只摆名字（2026-12-12）
_NOTE_ROLE = Qt.ItemDataRole.UserRole + 7
#: 下拉收着时不许换格的那几个键（`_ChoiceCombo.keyPressEvent`）
_MOVE_KEYS = frozenset(int(k) for k in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown,
                                         Qt.Key.Key_Home, Qt.Key.Key_End))


class _NoteDelegate(QStyledItemDelegate):
    """弹出来的那张列表里，每一项名字后面接上出处（「精磨四边 · 料单《料单.xls》 · 表尾备注」）。下拉收起时摆的是名字本身。"""

    def initStyleOption(self, option, index) -> None:  # noqa: N802
        super().initStyleOption(option, index)
        note = index.data(_NOTE_ROLE)
        if note:
            option.text = f"{option.text} · {note}"


class _ChoiceCombo(QComboBox):
    """「值」那一格的下拉：滚轮一律不收（2026-10-22）。

    QComboBox 自己的 wheelEvent 不看焦点就换格、而且照样发 `activated`——人滚动这棵树时指针扫过下拉，
    就等于替他记下了一个答案。不收的滚轮交给外面那棵树接着滚；弹出来的列表是另一个控件，照常能滚。

    记着列表弹没弹开过（2026-12-12）：列表开着时页签不重摆（`InboxPanel.show_result` 问 `popup_open`）——原先后台换来
    一份新结论就整棵树重摆、把开着列表的那个下拉收掉，人点下去的那一项落了空。只对弹开过的才去问列表在不在
    （`view()` 第一次问会现建那张列表）。"""

    _popped = False

    def wheelEvent(self, event) -> None:  # noqa: N802
        event.ignore()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        """列表收着时，方向键、翻页、Home / End、敲一个字都不换格（2026-12-12 复核）：QComboBox 自己收着也照它们换格、
        照样发 `activated`——人在列表里点过一次、焦点留在这个下拉上，之后按一下方向键就替他记下了相邻那一项
        （有冲突那一行还会把几份资料的说法一起记成「看过」，冲突当场消失）。同滚轮那条一个理由。
        打开列表照旧（Alt+上下、F4、空格），列表弹开之后在列表里怎么挪、回车选中都照常。"""
        key = int(event.key())
        alt = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
        if key in _MOVE_KEYS and not alt:
            event.ignore()
            return
        text = event.text() or ""
        if key != int(Qt.Key.Key_Space) and text and text.isprintable():
            event.ignore()
            return
        super().keyPressEvent(event)

    def showPopup(self) -> None:  # noqa: N802
        self._popped = True
        super().showPopup()

    def popup_open(self) -> bool:
        return bool(self._popped) and self.view().isVisible()


class _ChoiceCell(QWidget):
    """「值」那一格（2026-10-22 用户：「选项的 ui 做的太粗糙，希望做成下拉式列表，如果核查出来了是选项中的某一项，
    直接显示此选项」）：一个下拉，列这一项的全部选项（键上的名字去掉「（附图纸）」这类半句）。
    核查推断出来的（可推断）、人定的（人工填的、已确认）正好是其中一个选项时直接摆着它；没收到的摆灰色「未提供」，
    没收齐的不摆选项。
    有冲突的（2026-12-12）：几份资料各写的那几种排在前面，弹出来的列表里每一项后面接是哪份资料说的（`_NoteDelegate`）；
    填空题有冲突也摆这个下拉，末尾「其他…」自己写；人在这一行上填过的摆着他填的那一个。项与先后全在 `view.cell_entries`。
    后面跟着这一行原来的值里下拉摆不下的那一截（「全钢（4 行）」的「（4 行）」、「其他：倒棱」的「倒棱」、几份资料各写的，数据）。
    人在下拉里选了一个（选的正是摆着的那一个也算）发 `picked`（那一项的值）；记不记、弹不弹窗由页签定，没记下就 `revert()`，
    记下了而页签没重摆（摆的样子一个字没变）就 `keep()`。"""

    picked = Signal(str)

    def __init__(self, entries, values: tuple, shown: str, parent: QWidget | None = None, *,
                 missing: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName("inboxChoiceCell")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, T.px(2), 0, T.px(2))
        row.setSpacing(T.px(6))
        entries = [e for e in (entries or ()) if str(e.get("value") or "")]
        combo = _ChoiceCombo()
        combo.setObjectName("inboxChoiceCombo")
        combo.setItemDelegate(_NoteDelegate(combo))
        for i, e in enumerate(entries):
            combo.addItem(str(e.get("label") or e["value"]), str(e["value"]))
            if e.get("note"):
                combo.setItemData(i, str(e["note"]), _NOTE_ROLE)
        values = tuple(values or ())
        self._initial = combo.findData(values[0]) if len(values) == 1 else -1
        combo.setCurrentIndex(self._initial)
        self._missing = bool(missing)
        if missing:
            # 没收到：下拉里摆灰色的「未提供」，同别的没收到的行（铁律 3）；不在列表里，选不中。
            # 灰色由样式表按 `unset` 属性上（base.qss）：样式表给下拉定的正文色压过调色板里的占位色，
            # 不另上的话它和选上的「否」一样深，看着像选了一个叫「未提供」的选项
            bare_placeholder(combo, "未提供")
        self.combo = combo
        self._sync_unset()
        combo.currentIndexChanged.connect(self._sync_unset)
        # 一样宽排成一列（「是 / 否」那几个原先窄得参差不齐）；选项长的照长的来，弹开的列表按最长那一个的宽
        # （「防雨膜+全封闭木箱」不许被截）；后面接着出处的那几项最宽到 `_POPUP_MAX_W`，再长就截掉（出处是数据，
        # 地址、文件名长起来能有几十个字）
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        combo.setMinimumContentsLength(4)
        combo.setMinimumWidth(T.px(_COMBO_MIN_W))
        fm = combo.fontMetrics()
        longest = max((fm.horizontalAdvance(combo.itemText(i)) for i in range(combo.count())), default=0)
        noted = max((fm.horizontalAdvance(f"{combo.itemText(i)} · {combo.itemData(i, _NOTE_ROLE)}")
                     for i in range(combo.count()) if combo.itemData(i, _NOTE_ROLE)), default=0)
        combo.view().setMinimumWidth(max(longest, min(noted, T.px(_POPUP_MAX_W))) + T.px(48))
        combo.activated.connect(self._on_combo)
        row.addWidget(combo)
        rest = self._rest(shown)
        if rest:
            # 放不下就截掉、不挤下拉（全文在悬停里）
            value = QLabel(rest)
            value.setObjectName("inboxChoiceValue")
            value.setTextFormat(Qt.TextFormat.PlainText)
            value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            value.setMinimumWidth(0)
            data_tip(value, shown)
            row.addWidget(value, stretch=1)
        else:
            row.addStretch(1)
        wire_button_cursors(self)

    def _rest(self, shown: str) -> str:
        """这一行原来的值里，下拉上摆着的那个选项之外还要写的那一截。没摆选项就是整句（`view.cell_rest`）。"""
        name = self.combo.currentText() if self.combo.currentIndex() >= 0 else ""
        return _view.cell_rest(shown, name)

    def _sync_unset(self, *_a) -> None:
        """没收到、下拉上又什么都没摆：挂 `unset`，样式表把「未提供」画成提示灰。"""
        unset = self._missing and self.combo.currentIndex() < 0
        if bool(self.combo.property("unset")) != unset:
            self.combo.setProperty("unset", unset)
            refresh_style(self.combo)

    def revert(self) -> None:
        """没记下（小窗取消了、写库没成）：下拉放回原来摆着的那一个，别让人以为选上了。"""
        self.combo.setCurrentIndex(self._initial)

    def keep(self) -> None:
        """记下了、页签却没重摆（重算出来的那一份摆出来一个字没变）：下拉停在人选的那一个上，之后要放回也放回到它。"""
        self._initial = self.combo.currentIndex()

    def _on_combo(self, index) -> None:
        # PySide2 上 `activated` 有数字与文字两种重载：送来的是文字（下拉上的名字）就按名字找回那一项
        if isinstance(index, str):
            index = self.combo.findText(index)
        opt = self.combo.itemData(index) if isinstance(index, int) and index >= 0 else ""
        if opt:
            self.picked.emit(str(opt))


class InboxPickDialog(QDialog):
    """点了「是」、或点了一个要写具体的 / 后面跟着要问几项的选项（2026-10-21）：几个选项挑一个、写具体的、跟着的几项一起填。
    **一格都不预填**（铁律 3）。`exec()` 之后看 `action`（save / 空串）与 `picks()`。

    `choices`：能选的那几个选项（「是」那一边的、或人点的那一个）；`follow`：{选项: [跟着问的项 ItemSpec…]}。"""

    def __init__(self, parent: QWidget | None, *, spec, choices, follow: dict, preset: str = "") -> None:
        super().__init__(parent)
        self.setObjectName("inboxPickDialog")
        self.setWindowTitle(f"填写：{spec.label}")
        self.setModal(True)
        self.setMinimumWidth(T.px(420))
        self.action = ""
        self._spec = spec
        self._choices = tuple(choices)
        self._follow = {k: list(v) for k, v in (follow or {}).items()}
        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(20), T.px(18), T.px(20), T.px(16))
        v.setSpacing(T.px(10))
        self._option = None
        if len(self._choices) > 1:
            self._option = QComboBox()
            self._option.setObjectName("inboxPickOption")
            for opt in self._choices:
                self._option.addItem(option_name(opt), opt)
            if preset in self._choices:
                self._option.setCurrentIndex(self._choices.index(preset))
            self._option.currentIndexChanged.connect(self._sync)
            v.addWidget(self._row(spec.label, self._option))
        self._detail = QLineEdit()
        self._detail.setObjectName("inboxPickDetail")
        self._detail_row = self._row("内容", self._detail)
        v.addWidget(self._detail_row)
        #: 跟着问的那几项：键 → (那一行, 输入框)；同一项在几个选项下面都有时只摆一份
        self._fields: dict = {}
        for opt in self._choices:
            for child in self._follow.get(opt, []):
                if child.key in self._fields:
                    continue
                if child.kind == "choice" and child.options:
                    field = QComboBox()
                    field.addItem("", "")
                    for o in child.options:
                        field.addItem(option_name(o), o)
                elif looks_like_date(child.key, child.label):
                    # 跟着问的是日期（交货日期这类）：框尾带月历，照旧能手敲「N 天」（2026-10-25）
                    field = DateField(editable=True)
                else:
                    field = QLineEdit()
                field.setObjectName(f"inboxPick_{child.key}")
                row = self._row(child.label, field)
                self._fields[child.key] = (row, field)
                v.addWidget(row)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("取消")
        set_btn_role(cancel, "muted")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        save = QPushButton("保存")
        set_btn_role(save, "primary")
        save.setObjectName("inboxPickSave")
        save.clicked.connect(self._save)
        save.setDefault(True)
        buttons.addWidget(save)
        v.addLayout(buttons)
        self._save_btn = save
        self._detail.textChanged.connect(self._sync)
        self._sync()
        wire_button_cursors(self)

    @staticmethod
    def _row(label: str, field: QWidget) -> QWidget:
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(T.px(8))
        name = QLabel(label)
        name.setTextFormat(Qt.TextFormat.PlainText)
        name.setMinimumWidth(T.px(110))
        h.addWidget(name)
        h.addWidget(field, stretch=1)
        return box

    def option(self) -> str:
        if self._option is not None:
            return str(self._option.currentData() or "")
        return self._choices[0] if self._choices else ""

    def _sync(self, *_a) -> None:
        opt = self.option()
        wants_detail = opt in self._spec.detail
        self._detail_row.setVisible(wants_detail)
        shown = {c.key for c in self._follow.get(opt, [])}
        for key, (row, _field) in self._fields.items():
            row.setVisible(key in shown)
        # 「其他」没写是什么：保存灰着（一个「其他」记下去等于没答）
        self._save_btn.setEnabled(bool(opt) and (not wants_detail or bool(self._detail.text().strip())))

    def field_keys(self) -> list:
        """现在摆着的跟着问的那几项（键）。"""
        return [k for k, (row, _f) in self._fields.items() if not row.isHidden()]

    def picks(self) -> dict:
        """{项的键: (值, 具体)}：这一项选的那个选项（选了要写具体的带上那一句）+ 摆着的、填了的跟着问的几项。"""
        opt = self.option()
        out = {self._spec.key: (opt, self._detail.text().strip() if opt in self._spec.detail else "")}
        for key in self.field_keys():
            _row, field = self._fields[key]
            value = str(field.currentData() or "") if isinstance(field, QComboBox) else field.text().strip()
            if value:
                out[key] = (value, "")
        return out

    def _save(self) -> None:
        if not self._save_btn.isEnabled():
            return
        self.action = "save"
        self.accept()


class InboxAnswerDialog(QDialog):
    """补答一项：单选给问卷选项（可以手写「其他」），填空就是一格。**不预填任何猜的值**（铁律 3）。

    `exec()` 之后看 `action`：fill（保存）/ confirm（确认推断）/ clear（撤回）/ excuse（不算缺，页签接着弹
    「不算缺」小窗）/ ""（取消）。`can_excuse`：这一行现在算缺、判得（2026-10-04）。
    """

    def __init__(self, parent: QWidget | None, *, label: str, kind: str, options=(),
                 inferred: str = "", can_clear: bool = False, can_excuse: bool = False,
                 key: str = "", said=()) -> None:
        super().__init__(parent)
        self.setObjectName("inboxAnswerDialog")
        self.setWindowTitle(f"填写：{label}")
        self.setModal(True)
        self.setMinimumWidth(T.px(380))
        self.action = ""
        self._inferred = inferred
        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(20), T.px(18), T.px(20), T.px(16))
        v.setSpacing(T.px(12))
        if inferred:
            shown = QLabel()
            shown.setTextFormat(Qt.TextFormat.PlainText)
            shown.setText(f"推断的值：{inferred}")
            shown.setWordWrap(True)
            shown.setObjectName("inboxInferred")
            v.addWidget(shown)
        said = [str(s) for s in (said or ()) if str(s or "").strip()]
        if kind == "choice" and options:
            self._edit = QComboBox()
            self._edit.setEditable(True)
            self._edit.addItems([str(o) for o in options])
            self._edit.setCurrentIndex(-1)
            self._edit.setEditText("")
        elif said and not looks_like_date(key, label):
            # 有冲突的填空题（2026-12-12）：几份资料各写的那几种摆成能挑能改的下拉，一格不预填（铁律 3）
            self._edit = QComboBox()
            self._edit.setEditable(True)
            self._edit.addItems(list(dict.fromkeys(said)))
            self._edit.setCurrentIndex(-1)
            self._edit.setEditText("")
        elif looks_like_date(key, label):
            # 填的是日期（下单日期、交货日期）：框尾带月历，照旧能手敲「N 天」（2026-10-25）
            self._edit = DateField(editable=True)
        else:
            self._edit = QLineEdit()
        self._edit.setObjectName("inboxAnswerEdit")
        v.addWidget(self._edit)
        row = QHBoxLayout()
        if can_clear:
            clear = QPushButton("撤回")
            set_btn_role(clear, "ghost")
            clear.clicked.connect(lambda: self._done("clear"))
            row.addWidget(clear)
        if can_excuse:
            # 2026-10-04：这一项现在算缺、判得——填不上的时候人当场判它不要紧（接着弹「不算缺」小窗）
            excuse = QPushButton("不算缺")
            excuse.setObjectName("inboxExcuseButton")
            set_btn_role(excuse, "ghost")
            excuse.clicked.connect(lambda: self._done("excuse"))
            row.addWidget(excuse)
        row.addStretch()
        cancel = QPushButton("取消")
        set_btn_role(cancel, "muted")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        if inferred:
            ok_inferred = QPushButton("确认推断")
            set_btn_role(ok_inferred, "ghost")
            ok_inferred.clicked.connect(lambda: self._done("confirm"))
            row.addWidget(ok_inferred)
        save = QPushButton("保存")
        set_btn_role(save, "primary")
        save.clicked.connect(lambda: self._done("fill"))
        save.setDefault(True)
        row.addWidget(save)
        v.addLayout(row)
        # 空着时「保存」灰着（原先空着按保存什么都不发生、窗口开着，没有一点反应）
        self._save = save
        if isinstance(self._edit, QComboBox):
            self._edit.editTextChanged.connect(self._sync_save)
        else:
            self._edit.textChanged.connect(self._sync_save)
        self._sync_save()
        wire_button_cursors(self)

    def _sync_save(self, *_a) -> None:
        self._save.setEnabled(bool(self.value()))

    def value(self) -> str:
        if isinstance(self._edit, QComboBox):
            return self._edit.currentText().strip()
        return self._edit.text().strip()

    def set_value(self, text: str) -> None:
        if isinstance(self._edit, QComboBox):
            self._edit.setEditText(text)
        else:
            self._edit.setText(text)

    def _done(self, action: str) -> None:
        if action == "fill" and not self.value():
            return                                   # 空着按保存：什么都不做（清空走「撤回」）
        self.action = action
        self.accept()


class InboxPanel(QWidget):
    """文件夹里的「AI收件箱」页签。"""

    fill_requested = Signal(str, str)        # (项的键, 值)
    confirm_requested = Signal(str, str)     # (项的键, 确认时看到的值)
    clear_requested = Signal(str)            # 项的键
    open_file_requested = Signal(int, str)   # (file_id, 那一项的原文片段：跳到它；空串 = 只打开，2026-10-21)
    read_requested = Signal()                # 让 AI 读一遍（含老文件）
    recheck_requested = Signal()
    stop_requested = Signal()
    said = Signal(str)                       # 一句结果（资源页写进提示条）
    # ---- 2026-10-04「不算缺」与收件规则
    excuse_requested = Signal(str, object)   # (项的键, {"mode": once / rule, "why", "rule", "also_waive"})
    unexcuse_requested = Signal(str)         # 撤回这一单的「不算缺」
    ask_requested = Signal(str)              # 这一单还是要问（推翻收件规则的放宽，只管这一单）
    unask_requested = Signal(str)            # 撤回「这一单还是要问」
    rules_requested = Signal(str)            # 看规则：规则编号；空串 = 只筛「收件核对」
    items_requested = Signal()               # 2026-10-14 收件检查项：开「检查项」窗（新加 / 停用清单上的项）
    # 一句话写规则（2026-10-18，`bll/inbox/plain`）：那一句交给资源页去翻译；人看过程序读到的那一句、点「存」才存
    say_requested = Signal(str)              # 一句话原文
    say_confirmed = Signal(object)           # 人点了「存」：`plain.Draft`
    # 直接勾（2026-10-21）：「是」那扇小窗点了保存 / 选了一个要带具体的选项——{项的键: (值, 具体)} 一次记下
    answers_requested = Signal(object)
    # 逐片、逐层选钢化（2026-12-07 用户第 12 条，`bll/inbox/temper_pick`）：「逐片…」那扇窗点了保存——（每一组, 每一行）的选择
    temper_requested = Signal(object, object)
    # 合同草稿那一行（2026-10-21）2026-11-21 并进了「文件」页签下面的合同预览（用户：「并进预览、删掉那一行」）
    # 草稿那一行原先有「录进 ERP」（2026-11-18）；2026-11-20 起只录「已制合同」里的合同，那颗键拿掉了

    #: 测试缝：False = 补答小窗不 exec，改由 `answer_hook(dialog)` 决定（离屏用例用）
    exec_dialogs = True

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("inboxPanel")
        self._result = None
        self.answer_hook = None
        #: 测试缝（同 `answer_hook`）：`exec_dialogs=False` 时「不算缺」小窗交给它替人看窗、点键
        self.excuse_hook = None
        #: 资源页给的：项的键 → 「不算缺」小窗要的数据（`InboxExcuseDialog` 的关键字参数）。不给就只有「只这一单」
        self.excuse_context = None
        #: 测试缝（同 `answer_hook`）：`exec_dialogs=False` 时「是」那扇小窗交给它替人填、点保存
        self.pick_hook = None
        #: 测试缝（同 `answer_hook`）：`exec_dialogs=False` 时「逐片…」那扇窗交给它替人选、点保存
        self.temper_hook = None
        #: 「值」那一格摆的键：项的键 → `_ChoiceCell`（重摆时整份换掉）
        self._cells: dict = {}
        #: 下拉的列表开着时交来的那一份（结论, AI 那一句）：等列表收起再摆（2026-12-12，`show_result`）
        self._pending = None
        self._pending_timer = QTimer(self)
        self._pending_timer.setSingleShot(True)
        self._pending_timer.setInterval(_PENDING_POLL_MS)
        self._pending_timer.timeout.connect(self._flush_pending)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, T.px(8), 0, 0)
        col.setSpacing(T.px(8))

        top = QHBoxLayout()
        top.setSpacing(T.px(6))
        self._summary = NoteLine("")
        self._summary.setObjectName("inboxSummary")
        self._summary.setTextFormat(Qt.TextFormat.PlainText)
        self._summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        top.addWidget(self._summary, stretch=1)
        self._spinner = BusySpinner(self)
        top.addWidget(self._spinner)
        self._stop_btn = IconButton("stop", label="停止")
        self._stop_btn.clicked.connect(self.stop_requested)
        self._stop_btn.hide()
        top.addWidget(self._stop_btn)
        self._copy_btn = IconButton("copy", label="复制追问清单")
        self._copy_btn.clicked.connect(self.copy_followup)
        top.addWidget(self._copy_btn)
        self._read_btn = IconButton("play", label="让 AI 读一遍")
        self._read_btn.clicked.connect(self.read_requested)
        top.addWidget(self._read_btn)
        self._recheck_btn = IconButton("refresh", label="重新核对")
        self._recheck_btn.clicked.connect(self.recheck_requested)
        top.addWidget(self._recheck_btn)
        # 收件规则（2026-10-04）：跳到知识库「AI 规矩」、筛好「收件核对」。按公司下发的开关关着时不摆（`set_rules_enabled`）
        self._rules_btn = IconButton("book", label="收件规则")
        self._rules_btn.clicked.connect(lambda: self.rules_requested.emit(""))
        self._rules_btn.hide()
        top.addWidget(self._rules_btn)
        # 收件检查项（2026-10-14）：清单上加项、停项。不受收件规则开关管，一直摆着
        self._items_btn = IconButton("list", label="检查项")
        self._items_btn.clicked.connect(self.items_requested)
        top.addWidget(self._items_btn)
        col.addLayout(top)

        # 一句话写规则（2026-10-18）：输入框 + 「整理」；程序读到的那一句摆在下面，人点「存」才写库（铁律 2）
        say = QHBoxLayout()
        say.setSpacing(T.px(6))
        self._say = QLineEdit()
        self._say.setObjectName("inboxSayEdit")
        bare_placeholder(self._say, "一句话写规则")
        self._say.returnPressed.connect(self._on_say)
        say.addWidget(self._say, stretch=1)
        self._say_spinner = BusySpinner(self)
        say.addWidget(self._say_spinner)
        self._say_btn = IconButton("send", label="整理")
        self._say_btn.clicked.connect(self._on_say)
        say.addWidget(self._say_btn)
        col.addLayout(say)
        self._say_box = QWidget()
        self._say_box.setObjectName("inboxSayBox")
        box = QHBoxLayout(self._say_box)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(T.px(6))
        self._say_out = QLabel("")
        self._say_out.setObjectName("inboxSayReadout")
        self._say_out.setProperty("class", "infoText")
        self._say_out.setTextFormat(Qt.TextFormat.PlainText)
        self._say_out.setWordWrap(True)
        self._say_out.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(self._say_out, stretch=1)
        self._say_ok = QPushButton("存")
        self._say_ok.setObjectName("inboxSayOk")
        set_btn_role(self._say_ok, "primary")
        self._say_ok.clicked.connect(self._on_say_ok)
        box.addWidget(self._say_ok, alignment=Qt.AlignmentFlag.AlignTop)
        self._say_no = QPushButton("取消")
        self._say_no.setObjectName("inboxSayCancel")
        set_btn_role(self._say_no, "ghost")
        self._say_no.clicked.connect(self.clear_say)
        box.addWidget(self._say_no, alignment=Qt.AlignmentFlag.AlignTop)
        self._say_box.hide()
        self._say_draft = None
        col.addWidget(self._say_box)

        self._tree = QTreeWidget()
        self._tree.setObjectName("inboxTree")
        self._tree.setColumnCount(len(_COLUMNS))
        self._tree.setHeaderLabels(list(_COLUMNS))
        self._tree.setAlternatingRowColors(True)
        self._tree.setUniformRowHeights(False)
        self._tree.setWordWrap(True)
        self._tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._tree.customContextMenuRequested.connect(self._on_menu)
        self._tree.itemDoubleClicked.connect(self._on_double)
        header = self._tree.header()
        header.setStretchLastSection(True)
        self._tree.setColumnWidth(0, T.px(170))
        # 「值」那一格要摆下三颗选项键（2026-10-21：260 时「工厂装柜」被截掉一半）
        self._tree.setColumnWidth(1, T.px(300))
        col.addWidget(self._tree, stretch=1)
        self.show_empty("")

    # ------------------------------------------------------------ 摆

    def show_empty(self, text: str) -> None:
        """没有结论可摆（没有当前单 / 还没核对）。"""
        self._pending = None
        self._result = None
        self._shown_sig = None
        self._tree.clear()
        self._summary.setText(text)
        self._summary.set_tip("")
        self._copy_btn.setEnabled(False)
        self._read_btn.setEnabled(bool(text))
        # 「重新核对」空着时也能点：第一轮就没核对成（连不上库）时，页签上得有办法再来一次
        self._recheck_btn.setEnabled(bool(text))

    def set_busy(self, busy: bool) -> None:
        if busy:
            self._spinner.start()
        else:
            self._spinner.stop()
        self._stop_btn.setVisible(busy)

    # ------------------------------------------------------------ 一句话写规则（2026-10-18）

    def _on_say(self) -> None:
        text = self._say.text().strip()
        if not text:
            return
        self.set_say_busy(True)
        self.say_requested.emit(text)

    def set_say_busy(self, busy: bool) -> None:
        self._say.setEnabled(not busy)
        self._say_btn.setEnabled(not busy)
        if busy:
            self._say_spinner.start()
        else:
            self._say_spinner.stop()

    def show_say_draft(self, draft) -> None:
        """程序读到的那一句（`plain.Draft`）摆出来；能存的才露「存」。"""
        self.set_say_busy(False)
        self._say_draft = draft
        self._say_out.setText("\n".join(draft.lines()))
        self._say_ok.setVisible(bool(getattr(draft, "ok", False)))
        self._say_box.show()

    def clear_say(self) -> None:
        self.set_say_busy(False)
        self._say_draft = None
        self._say_out.setText("")
        self._say_box.hide()

    def _on_say_ok(self) -> None:
        draft = self._say_draft
        if draft is None or not getattr(draft, "ok", False):
            return
        self._say.clear()
        self.say_confirmed.emit(draft)

    def set_rules_enabled(self, on: bool, *, visible: bool = True) -> None:
        """收件规则开关（按公司下发，`policy.switch_on`，资源页每次摆页签时告诉这里）：开着才摆「收件规则」那颗键。
        `visible`（2026-11-01 权限管理）：看不到 AI 规则的人「收件规则」「检查项」「一句话写规则」一样都不摆
        （`bll/auth/limits.can_view_rules`；收件规则与检查项就是 AI 规则）。结论里那几句「按规则不算缺」照旧——那是结果。
        散件（`set_loose`）时这几样一律不摆。"""
        visible = bool(visible) and not self._loose
        self._rules_btn.setVisible(bool(on) and bool(visible))
        self._items_btn.setVisible(bool(visible))
        for w in (self._say, self._say_btn):
            w.setVisible(bool(visible))
        if not visible:
            self._say_box.hide()
            self._say_spinner.stop()

    #: 散件（「AI审单」页「审几个文件」，`bll/inbox/loose.py`）：几份还没放进文件夹的文件没有「这一单」。
    #: 2026-11-08 起只读（只许打开出处文件）；2026-12-12 起能答（`bll/inbox/loose_answers`），只有填写、确认、撤回
    _loose = False

    def set_loose(self, on: bool) -> None:
        """散件那一页：收件规则、检查项、一句话写规则不摆（之后 `set_rules_enabled` 也不会把它们摆回来），「值」那一格照常摆
        下拉能挑；右键、双击只有填写、确认、撤回、打开出处文件（`view.row_data(loose=True)`；「不算缺」「还是要问」「看规则」
        「逐片…」是这一单的事）。2026-12-12 取代原先的「只读」（`set_read_only`，那时散件一格都不能答）。"""
        self._loose = bool(on)
        if self._loose:
            for w in (self._rules_btn, self._items_btn, self._say, self._say_btn, self._say_box):
                w.hide()
            self._say_spinner.stop()
        else:
            self._items_btn.show()
            for w in (self._say, self._say_btn):
                w.show()
        self._shown_sig = None
        if self._result is not None:
            self.show_result(self._result)

    #: 摆哪几组（2026-11-24「AI审单」三步工作流程，`bll/inbox/audit_flow.py`）：all = 全摆（缺省，资源页「审单详情」只用它）；
    #: items = 清单那几组与「说明」（第 2 步「找缺项」）；review = 不存在的玻璃、工艺审核、工厂能不能做、与内控标准 / 国标不同（第 3 步）
    _sections = "all"
    SECTIONS = ("all", "items", "review")

    def set_sections(self, which: str) -> None:
        """只摆哪几组（见 `_sections`）；顶上那一句跟着换成这几组的那一句。"""
        which = which if which in self.SECTIONS else "all"
        if which == self._sections:
            return
        self._sections = which
        self._shown_sig = None
        if self._result is not None:
            self.show_result(self._result)

    def sections(self) -> str:
        return self._sections

    def show_result(self, result, *, ai_said: str = "") -> None:
        """2026-10-15 起顶上那一句不再接「AI 正在读这一单的文件；」（用户：界面上不说 AI 怎么干的活，铁律 12 延伸）
        ——在读时转圈与「停止」照旧露着（`set_busy`）。

        有哪个下拉的列表正开着（2026-12-12）：这一份先攒着（`_pending`），列表收起再摆——原先后台读完一份文件、交来新的
        一份就整棵树重摆，开着列表的那个下拉被收掉，人点下去的那一项落了空（「选了什么都没发生」）。人在列表里点中一项时，
        Qt 先收列表、再发 `activated`，所以人这一下写完交回来的那一份照常当场摆上（攒着的那一份跟着作废）。"""
        if result is not None and self._popup_open():
            self._pending = (result, ai_said)
            self._pending_timer.start()
            return
        self._pending = None
        self._result = result
        self._copy_btn.setEnabled(True)
        self._read_btn.setEnabled(True)
        self._recheck_btn.setEnabled(True)
        # 顶上只说有问题的几样（2026-11-17 用户「字太多」，`InboxResult.headline`）；完整那一句在悬停里（数据）。
        # 只摆几组时（AI审单的第 2、3 步）说这几组的那一句（`bll/inbox/audit_flow`，与步骤卡片上那一句是同一句）
        if self._sections == "all":
            self._summary.setText(result.headline())
        else:
            from bll.inbox import audit_flow

            pick = audit_flow.items_result if self._sections == "items" else audit_flow.review_result
            self._summary.setText(pick(result)[1])
        self._summary.set_tip(result.summary())
        # 摆的东西一个字没变就不重摆（补答一格会连发两三次 changed，每次都整棵重摆，滚动回顶、选中丢了）
        sig = (_signature(result, ai_said), self._sections)
        if sig == getattr(self, "_shown_sig", None):
            return
        self._shown_sig = sig
        scroll = self._tree.verticalScrollBar().value()
        cur = self._tree.currentItem()
        cur_key = (cur.data(0, _ROLE) or {}).get("key") if cur is not None and isinstance(cur.data(0, _ROLE), dict) else None
        expanded = {}
        for i in range(self._tree.topLevelItemCount()):
            top = self._tree.topLevelItem(i)
            expanded[_group_key(top.text(0))] = top.isExpanded()
            for j in range(top.childCount()):
                sub = top.child(j)
                if sub.childCount():
                    expanded[_group_key(sub.text(0))] = sub.isExpanded()
        self._tree.clear()
        self._cells = {}
        pieces = list(getattr(result, "products", None) or ())
        # 工艺审核与工厂能不能做摆在最上面（2026-10-20 用户：「工艺审查的结果并没有显示」——原先排在几组清单之后，
        # 三四十行以下，页签露出来的那一截里根本看不到）
        # 世上没有的玻璃（2026-11-17）排在最最上面：规格对不上，下面几组判的都可能跟着变
        review = self._sections in ("all", "review")
        items = self._sections in ("all", "items")
        if review:
            self._nonexistent(result, expanded)
            self._review(result, expanded)
            self._capability(result, expanded)
            self._internal(result, expanded)
            self._standards(result, expanded)
        for name, rows in (result.groups() if items else ()):
            group = self._group(f"{name}（{len(rows)}）", problem=_view.group_problem(name))
            for r in rows:
                self._row(group, r, pieces, expanded)
            # 「不算缺」与「不用问 / 待定 / 可不填」缺省收起（哪几组由 service 定，`InboxResult.folded`）
            group.setExpanded(expanded.get(name, not result.folded(name)))
        notes = (list(result.notes) + ([ai_said] if ai_said else [])) if items else []
        if notes:
            group = self._group("说明")
            for text in notes:
                it = QTreeWidgetItem(group, [text, "", ""])
                it.setFirstColumnSpanned(True)
                item_data_tip(it, text, 0)
            group.setExpanded(expanded.get("说明", True))
        # 摆回原来的位置：选中的那一项、滚动条
        if cur_key:
            item = self.row_for(cur_key)
            if item is not None:
                self._tree.setCurrentItem(item)
        self._tree.verticalScrollBar().setValue(scroll)

    def _popup_open(self) -> bool:
        """有没有哪个下拉的列表正开着。"""
        for cell in list(self._cells.values()):
            try:
                if cell.combo.popup_open():
                    return True
            except RuntimeError:            # 那一格已经被 Qt 收掉了
                continue
        return False

    def _flush_pending(self) -> None:
        """列表收起了就把攒着的那一份摆上；还开着就再等一会儿。"""
        if self._pending is None:
            return
        if self._popup_open():
            self._pending_timer.start()
            return
        result, ai_said = self._pending
        self._pending = None
        self.show_result(result, ai_said=ai_said)

    def _group(self, text: str, *, problem: bool = False) -> QTreeWidgetItem:
        """一组的标题行（加粗）。`problem`：这一组里有问题（2026-11-17 标红，`view.group_problem` 那几样）——组名也标红，
        收着也看得见。"""
        it = QTreeWidgetItem(self._tree, [text, "", ""])
        font = QFont(it.font(0))
        font.setBold(True)
        it.setFont(0, font)
        it.setFirstColumnSpanned(True)
        it.setData(0, _ROLE, None)
        if problem:
            _paint_red(it, (0,))
        return it

    def _row(self, group: QTreeWidgetItem, res, pieces=(), expanded: dict | None = None) -> None:
        # 三格的字、悬停、标不标红、背后记着的那几样都在 `bll/inbox/view.py`（网页版同一份）
        it = QTreeWidgetItem(group, [_view.row_label(res), _view.row_value(res), _view.row_where(res)])
        tip = _tooltip(res)
        for c in range(len(_COLUMNS)):
            item_data_tip(it, tip, c)
        if _view.row_problem(res):
            # 有问题的项（2026-11-17：算缺的——没收到、没收齐——与有冲突的，`view.row_problem`）名字与值标红；
            # 重要的项没收到（2026-10-14 起标红）另加粗。颜色是界面元素，不是字
            _paint_red(it, (0, 1))
            if _view.important_missing(res):
                font = QFont(it.font(0))
                font.setBold(True)
                it.setFont(0, font)
        self._product_rows(it, res.spec.key, pieces, expanded or {})
        if _inline(res):
            self._choice_cell(it, res, tip)
        d = _view.row_data(res, loose=self._loose)
        if not self._loose and _view.temper_pickable(self._result, res):
            # 「钢化」那一行：一起选的下拉旁边「逐片…」（2026-12-07）；已收到的那一行没有下拉，键单独摆在「值」那一格
            d["temper_pick"] = True
            self._temper_button(it, res, tip)
        it.setData(0, _ROLE, d)

    def _choice_cell(self, it: QTreeWidgetItem, res, tip: str) -> None:
        """「值」那一格摆下拉（2026-10-21 键，2026-10-22 改下拉）。那一行原来的字留在 `text(1)` 里、字色透明
        （复制、读屏、测试照旧看它）；没收到的下拉里摆灰色的「未提供」，不在后面再写一遍。
        核查推断出来的、人定的正好是一个选项时下拉直接摆着它；没收齐的不摆，有冲突的只摆人在这一行上填过的那一个
        （2026-12-12，摆资料里的哪一个都像这一单已经定了），原来那句值照旧跟在后面（`view.choice_values` / `choice_shown`）。
        列哪几项、什么先后、出处在 `view.cell_entries`（有冲突时几份资料各写的排在前面，填空题末尾「其他…」）。"""
        cell = _ChoiceCell(_view.cell_entries(res), _view.choice_values(res), _view.choice_shown(res),
                           missing=res.status == "missing")
        data_tip(cell, tip)
        cell.picked.connect(lambda opt, key=res.spec.key, c=cell: self._on_pick(c, key, opt))
        it.setForeground(1, QBrush(QColor(0, 0, 0, 0)))
        self._tree.setItemWidget(it, 1, cell)
        self._cells[res.spec.key] = cell

    def _temper_button(self, it: QTreeWidgetItem, res, tip: str) -> None:
        """「逐片…」那颗键：有下拉就接在下拉后面，没有（已收到、不用问）就和那一行的值摆在一格里。"""
        btn = QPushButton(_view.TEMPER_PICK_NAME)
        btn.setObjectName("inboxTemperPick")
        set_btn_role(btn, "outline")
        btn.clicked.connect(self.pick_temper)
        cell = self._cells.get(res.spec.key)
        if cell is not None:
            cell.layout().insertWidget(1, btn)
        else:
            holder = QWidget()
            holder.setObjectName("inboxChoiceCell")
            row = QHBoxLayout(holder)
            row.setContentsMargins(0, T.px(2), 0, T.px(2))
            row.setSpacing(T.px(6))
            value = QLabel(_view.row_value(res))
            value.setObjectName("inboxChoiceValue")
            value.setTextFormat(Qt.TextFormat.PlainText)
            value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            value.setMinimumWidth(0)
            data_tip(value, tip)
            row.addWidget(value, stretch=1)
            row.addWidget(btn)
            it.setForeground(1, QBrush(QColor(0, 0, 0, 0)))
            self._tree.setItemWidget(it, 1, holder)
        wire_button_cursors(btn)

    def pick_temper(self) -> str:
        """「逐片…」：打开逐片选钢化那扇窗（`TemperPickDialog`，数据 `temper_pick.dialog_data`），保存了就把选择发出去
        （`temper_requested`，资源页写库、当场重算）。返回 save / 空串（取消了、这一单没有能逐片选的配置）。"""
        from bll.inbox import temper_pick

        data = temper_pick.dialog_data(getattr(self._result, "temper", None))
        if not data["groups"]:
            return ""
        dlg = TemperPickDialog(self, data)
        if self.exec_dialogs:
            dlg.exec()
        elif self.temper_hook is not None:
            self.temper_hook(dlg)
        picks = dlg.picks() if dlg.action == "save" else None
        dlg.deleteLater()
        if picks is None:
            return ""
        self.temper_requested.emit(*picks)
        return "save"

    def _on_pick(self, cell: "_ChoiceCell", key: str, option: str) -> None:
        """下拉里选了一个：交给 `choose`。记没记下看页签手上那一份结论换没换（资源页写完当场重算、把新算的那一份
        交回来，`show_result`）：换了就是记下了——摆的样子变了页签已经重摆（`_cells` 换了一份），一个字没变
        （同一个再选一次）下拉就停在人选的那一个上（`keep`）；没换就是没记下（小窗取消了、写库没成、这一项不在页签上），
        下拉放回原来摆着的那一个（`revert`）。

        2026-12-12 改：原先只看「这一格还在不在」——记下了而摆的样子一个字没变时页签不重摆，这一格还在，
        于是把人刚记下的那一个放回了原来那一个，看着就是没选上。"""
        before = self._result
        self.choose(key, option)
        if self._cells.get(key) is not cell:
            return
        try:
            if self._result is before:
                cell.revert()
            else:
                cell.keep()
        except RuntimeError:        # 那一格已经被 Qt 收掉了
            pass

    def _product_rows(self, it: QTreeWidgetItem, key: str, pieces, expanded: dict) -> None:
        """「产品明细」下面一种产品一行、「尺寸」下面一行尺寸一行（2026-10-14 用户：「全部产品都读出来，然后在 ai 收件箱里
        可以详细展开查看」）。字与排法全在 `bll/inbox/products`（数据，铁律 12，`view.piece_rows`）；缺省收着，
        人展开过的照人的来。"""
        rows = _view.piece_rows(key, pieces)
        if not rows:
            return
        for cells, file_id, quote, bad in rows:
            sub = QTreeWidgetItem(it, list(cells))
            for c, text in enumerate(cells):
                if text:
                    item_data_tip(sub, text, c)
            if bad:
                _paint_red(sub, (0, 1))      # 没写宽高或数量的那一行（2026-11-17）
            sub.setData(0, _ROLE, {"piece": True, "file_id": file_id, "quote": quote})
        if rows:
            it.setExpanded(expanded.get(_group_key(it.text(0)), False))

    def _nonexistent(self, result, expanded: dict) -> None:
        """世界上没有的玻璃规格（2026-11-17，`bll/inbox/glass_exists`）：一种产品一行——配置 / 哪几层（21mm 的单片玻璃、
        PVB 1.0mm、中空层 35mm）/ 从哪来；每一层为什么算没有在悬停里（数据：标准里有哪几种）。整行标红（同卡片上那枚
        状态片，颜色是界面元素）。双击 / 右键打开出处那份文件、停在那一句上（同产品明细那几行）。"""
        found = list(getattr(result, "nonexistent", None) or ())
        if not found:
            return
        from bll.inbox.glass_exists import GROUP

        group = self._group(_view.exists_title(found), problem=True)
        for f in found:
            cells, tip = _view.exists_cells(f)
            it = QTreeWidgetItem(group, list(cells))
            for c in range(len(_COLUMNS)):
                item_data_tip(it, tip, c)
            _paint_red(it, range(len(_COLUMNS)))
            it.setData(0, _ROLE, {"piece": True, "file_id": f.file_id, "quote": f.quote})
        group.setExpanded(expanded.get(GROUP, True))

    def _review(self, result, expanded: dict) -> None:
        """工艺审核（2026-10-19，`bll/inbox/process_review`）：按结论分几组（外协 / 要确认 / 判断不了 / 能做），
        每组下面一片一行——编号 · 尺寸 × 数量 / 玻璃配置 / 理由（数据，不是说明）。参数表那一头的事实（还没读出来 /
        知识库里没有）与缺的设备参数各一行。

        2026-10-20 按结论分组：几十上百片平铺下来，外协的那两片埋在能做的中间；外协与要确认缺省展开，
        判断不了与能做缺省收着（人展开过的照人的来）。"""
        rv = getattr(result, "review", None)
        if rv is None:
            return
        group = self._group(_view.review_title(rv), problem=_view.review_has_problem(rv))
        if rv.note:
            it = QTreeWidgetItem(group, [rv.note, "", ""])
            it.setFirstColumnSpanned(True)
            item_data_tip(it, rv.note, 0)
        # 分组与先后在 `view.review_groups`（认不得的结论码照原样另摆一组，不丢）
        for title, zh, rows, opened in _view.review_groups(rv):
            self._review_status(group, rows, title, expanded.get(zh, opened),
                                problem=bool(rows) and _view.status_problem(rows[0].status))
        if rv.missing:
            sub = QTreeWidgetItem(group, [_view.review_missing_title(rv), "", ""])
            sub.setFirstColumnSpanned(True)
            for title in rv.missing:
                pi = QTreeWidgetItem(sub, [title, "", ""])
                item_data_tip(pi, title, 0)
            sub.setExpanded(expanded.get(_group_key(_view.review_missing_title(rv)), False))
        # 有外协 / 要确认的片才缺省展开（2026-11-17 用户「字太多」）：全是能做 / 判断不了时收着，只露那一行标题
        group.setExpanded(expanded.get("工艺审核", _view.review_has_problem(rv)))

    def _standards(self, result, expanded: dict) -> None:
        """客户加工标准与国标的逐条比对（2026-10-25，`bll/inbox/standards`）：不同的一组排在工厂判断下面、一条一行
        （哪一项与结论、客户原句、国标出处与原句；差在哪在悬停里），「国标里没找到对应条文」「与国标一致」两小组收着。
        双击一行打开那份文件、停在客户那一句上。"""
        found = list(getattr(result, "standards", None) or ())
        if not found:
            return
        head, diff, parts = _view.standards_parts(found)
        group = self._group(head, problem=bool(diff))
        for d in diff:
            _paint_red(self._standard_row(group, d), range(len(_COLUMNS)))
        for title, rows in parts:
            sub = QTreeWidgetItem(group, [title, "", ""])
            sub.setFirstColumnSpanned(True)
            sub.setData(0, _ROLE, None)
            for d in rows:
                self._standard_row(sub, d)
            sub.setExpanded(expanded.get(_group_key(title), False))
        group.setExpanded(expanded.get("客户标准与国标不同", bool(diff)))

    @staticmethod
    def _standard_row(parent: QTreeWidgetItem, d) -> QTreeWidgetItem:
        cells, _tip = _view.standard_cells(d)
        it = QTreeWidgetItem(parent, list(cells))
        # 三格各自的悬停在 `view.standard_tips`（网页版同一份）；空串 = 那一格不挂
        for c, text in enumerate(_view.standard_tips(d)):
            item_data_tip(it, text, c)
        it.setData(0, _ROLE, {"piece": True, "file_id": d.file_id, "quote": d.quote})
        return it

    def _internal(self, result, expanded: dict) -> None:
        """客户加工要求与本厂内控标准的逐条比对（2026-11-08，`bll/inbox/internal_std`）：不同的一组排在「客户标准与国标不同」
        上面、一条一行（哪一项与结论、客户原句、内控出处与原句；差在哪在悬停里），「内控标准里没写」「与内控标准一致」两小组收着。
        双击一行打开那份文件、停在客户那一句上（同国标那一组）。"""
        found = list(getattr(result, "internal", None) or ())
        if not found:
            return
        head, diff, parts = _view.internal_parts(found)
        group = self._group(head, problem=bool(diff))
        for d in diff:
            _paint_red(self._internal_row(group, d), range(len(_COLUMNS)))
        for title, rows, opened in parts:
            sub = QTreeWidgetItem(group, [title, "", ""])
            sub.setFirstColumnSpanned(True)
            sub.setData(0, _ROLE, None)
            for d in rows:
                self._internal_row(sub, d)
            sub.setExpanded(expanded.get(_group_key(title), opened))
        group.setExpanded(expanded.get(_view.INTERNAL_GROUP, bool(diff)))

    @staticmethod
    def _internal_row(parent: QTreeWidgetItem, d) -> QTreeWidgetItem:
        cells, _tip = _view.internal_cells(d)
        it = QTreeWidgetItem(parent, list(cells))
        for c, text in enumerate(_view.internal_tips(d)):
            item_data_tip(it, text, c)
        it.setData(0, _ROLE, {"piece": True, "file_id": d.file_id, "quote": d.quote})
        return it

    @staticmethod
    def _review_status(group: QTreeWidgetItem, rows: list, title: str, opened: bool, *, problem: bool = False) -> None:
        """工艺审核下面结论相同的那几片：「外协（2 片）」一行，下面一片一行（三格与悬停在 `view.review_cells`：
        编号一格、尺寸 × 数量与配置一格——第一列窄、又缩进了两层，编号与尺寸挤在一起时尺寸被截掉）。"""
        sub = QTreeWidgetItem(group, [title, "", ""])
        sub.setFirstColumnSpanned(True)
        sub.setData(0, _ROLE, None)
        if problem:
            _paint_red(sub, (0,))            # 外协 / 要确认那一小组（2026-11-17 标红）
        common = _view.review_common(rows)    # 每片理由都一样：组名后面说一次、格子里空着（2026-12-02）
        for r in rows:
            cells, tip = _view.review_cells(r, common)
            it = QTreeWidgetItem(sub, list(cells))
            for c in range(len(_COLUMNS)):
                item_data_tip(it, tip, c)
            if problem:
                _paint_red(it, range(len(_COLUMNS)))
        sub.setExpanded(opened)

    def _capability(self, result, expanded: dict) -> None:
        cap = result.capability
        if not _view.capability_shown(cap):
            return                          # 一种都没判、也没有要填的参数：整组不摆（2026-11-17 用户「字太多」）
        group = self._group(_view.capability_title(cap), problem=_view.capability_has_problem(cap))
        for g in cap.groups:
            # 2026-10-15 起 AI 照知识库按产品判：只有产品名、没有逐行尺寸的那种不写「0 行」（`view.capability_cells`）
            cells, tip = _view.capability_cells(g)
            it = QTreeWidgetItem(group, list(cells))
            for c in range(len(_COLUMNS)):
                item_data_tip(it, tip, c)
            if _view.status_problem(g.status):
                _paint_red(it, range(len(_COLUMNS)))
        if cap.missing:
            sub = QTreeWidgetItem(group, [_view.capability_missing_title(cap), "", ""])
            sub.setFirstColumnSpanned(True)
            for p in cap.missing:
                pi = QTreeWidgetItem(sub, [p.title, p.unit, ""])
                item_data_tip(pi, p.ask, 0)
            sub.setExpanded(expanded.get(_group_key(_view.capability_missing_title(cap)), False))
        group.setExpanded(expanded.get("工厂能不能做", _view.capability_has_problem(cap)))

    # ------------------------------------------------------------ 查（测试与菜单用）

    def result(self):
        return self._result

    def summary_text(self) -> str:
        return self._summary.text()

    def tree(self) -> QTreeWidget:
        return self._tree

    def row_for(self, key: str) -> QTreeWidgetItem | None:
        for i in range(self._tree.topLevelItemCount()):
            g = self._tree.topLevelItem(i)
            for j in range(g.childCount()):
                d = g.child(j).data(0, _ROLE)
                if isinstance(d, dict) and d.get("key") == key:
                    return g.child(j)
        return None

    def reveal(self, key: str) -> bool:
        """选中这一项那一行、展开它那一组、滚到它（2026-12-13 订单助手「这一题没过去」那一块的「看审单详情」）。没有这一行回假。"""
        item = self.row_for(key)
        if item is None:
            return False
        parent = item.parent()
        if parent is not None:
            parent.setExpanded(True)
        self._tree.setCurrentItem(item)
        self._tree.scrollToItem(item)
        return True

    # ------------------------------------------------------------ 动

    def copy_followup(self) -> str:
        """复制追问清单。返回说给人听的那一句。"""
        text, said = _view.followup(self._result)       # 清单没读到时别说「不缺什么」——那是一句假的「齐了」
        if text:
            QApplication.clipboard().setText(text)
        self.said.emit(said)
        return said

    def _on_double(self, item: QTreeWidgetItem, _col: int = 0) -> None:
        d = item.data(0, _ROLE) if item is not None else None
        # 双击做什么在 `view.double_click`：产品明细 / 尺寸展开的那一行与已收到的行打开出处文件、停在那一句原文上
        # （2026-10-21）；能补答的弹补答小窗
        do = _view.double_click(d)
        if do == "open":
            self.open_file_requested.emit(int(d["file_id"]), str(d.get("quote") or ""))
        elif do == "answer":
            self.answer(d["key"])

    def answer(self, key: str) -> str:
        """给这一项补答（弹小窗）。返回做了什么：fill / confirm / clear / excuse / 空串。
        excuse = 点了填写窗里的「不算缺」：接着弹「不算缺」小窗（`excuse`）。"""
        item = self.row_for(key)
        d = item.data(0, _ROLE) if item is not None else None
        if not isinstance(d, dict):
            return ""
        # 撤回也认这一单的「不算缺」「还是要问」那两种格（2026-10-04）
        dlg = InboxAnswerDialog(self, label=d["label"], kind=d["kind"], options=d["options"], key=key,
                                inferred=d["shown"] if d["status"] == "inferred" else "",
                                can_clear=_view.can_clear(d),
                                can_excuse=bool(d.get("excusable")), said=d.get("said") or ())
        if self.exec_dialogs:
            dlg.exec()
        elif self.answer_hook is not None:
            self.answer_hook(dlg)
        action = dlg.action
        if action == "fill":
            self.fill_requested.emit(key, dlg.value())
        elif action == "confirm":
            self.confirm_requested.emit(key, d["shown"])
        elif action == "clear":
            self.clear_requested.emit(key)
        dlg.deleteLater()
        if action == "excuse":
            self.excuse(key)
        return action

    def choose(self, key: str, option: str) -> str:
        """「值」那一格的下拉里选了一个（2026-10-21 键，2026-10-22 改下拉）：`option` 是选项原文。
        不用再写什么、后面也不跟着问的：当场记下（可推断、选的正好是推断的那一个 = 确认推断）；否则弹小窗写具体的、
        填跟着问的几项。返回做了什么：fill / confirm / save（小窗里保存了）/ 空串（取消了、或这一项不在页签上）。
        怎么办由 `view.choose_plan` 定（网页版同一份）。填空题有冲突那一行（2026-12-12）选的是几份资料各写的那几种之一，
        当场记下；选「其他…」弹补答小窗（返回同 `answer`）。"""
        plan = _view.choose_plan(self._result, key, option)
        if plan is None:
            return ""
        if plan["do"] == "other":
            # 「其他…」（2026-12-12）：几份资料各写的都不对，弹补答小窗自己写
            return self.answer(key)
        if plan["do"] == "confirm":
            self.confirm_requested.emit(key, plan["value"])
            return "confirm"
        if plan["do"] == "fill":
            self.fill_requested.emit(key, plan["value"])
            return "fill"
        dlg = InboxPickDialog(self, spec=plan["spec"], choices=plan["choices"], follow=plan["follow"],
                              preset=plan["preset"])
        if self.exec_dialogs:
            dlg.exec()
        elif self.pick_hook is not None:
            self.pick_hook(dlg)
        picks = dlg.picks() if dlg.action == "save" else None
        dlg.deleteLater()
        if not picks:
            return ""
        self.answers_requested.emit(picks)
        return "save"

    def excuse(self, key: str) -> str:
        """「不算缺…」：弹「不算缺」小窗（`InboxExcuseDialog`），人点了「确定」就把选择发出去（`excuse_requested`）。
        返回 once / rule / 空串（没判）。窗里的数据由资源页经 `excuse_context(key)` 给；这里不做业务。
        只对现在算缺、判得的行（`excusable`）弹。"""
        item = self.row_for(key)
        d = item.data(0, _ROLE) if item is not None else None
        if not isinstance(d, dict) or not d.get("excusable"):
            return ""
        from ui.widgets.inbox_excuse_dialog import InboxExcuseDialog

        ctx: dict = {}
        if self.excuse_context is not None:
            try:
                ctx = dict(self.excuse_context(key) or {})
            except Exception:  # noqa: BLE001 - 数据没备齐也让人判这一单（只少几行数据、少「以后都不算缺」那一档）
                import logging

                logging.getLogger(__name__).exception("「不算缺」小窗的数据没备齐")
                ctx = {}
        ctx.setdefault("label", d["label"])
        ctx.setdefault("key", key)
        dlg = InboxExcuseDialog(self, **ctx)
        if self.exec_dialogs:
            dlg.exec()
        elif self.excuse_hook is not None:
            self.excuse_hook(dlg)
        mode = dlg.action
        opts = dlg.opts() if mode else None
        dlg.deleteLater()
        if mode:
            self.excuse_requested.emit(key, opts)
        return mode

    def _on_menu(self, pos) -> None:
        item = self._tree.itemAt(pos)
        menu = self.build_menu(item)
        if menu is not None:
            try:
                menu.exec(self._tree.viewport().mapToGlobal(pos))
            finally:
                menu.deleteLater()                        # 不释放的话每右键一次就挂一个 QMenu 在页签下面

    def build_menu(self, item: QTreeWidgetItem | None) -> QMenu | None:
        """这一行的右键菜单（离屏用例与 Win7 那一关直接拿它）。

        2026-10-04 按行多几项：不算缺…（现在算缺、判得）/ 撤回不算缺（这一单那一格还在，含被证据盖过去的）/
        这一单还是要问（按收件规则放过的）/ 撤回要问 / 看规则（有规则编号或待审核规则）。可推断行不变。"""
        d = item.data(0, _ROLE) if item is not None else None
        keys = _view.menu_keys(d)            # 有哪几项、按什么先后在 `view.menu_keys`（网页版同一份）
        if not keys:
            return None
        menu = QMenu(self)
        key = d.get("key", "")
        actions = {
            "fill": lambda: self.answer(key),
            "confirm": lambda: self.confirm_requested.emit(key, d["shown"]),
            "clear": lambda: self.clear_requested.emit(key),
            "excuse": lambda: self.excuse(key),
            "unexcuse": lambda: self.unexcuse_requested.emit(key),
            "ask": lambda: self.ask_requested.emit(key),
            "unask": lambda: self.unask_requested.emit(key),
            "rules": lambda: self.rules_requested.emit(str(d["rule_ref"])),
            "open": lambda: self.open_file_requested.emit(int(d["file_id"]), str(d.get("quote") or "")),
            "temper": self.pick_temper,
        }
        for k in keys:
            menu.addAction(_view.MENU_ZH[k], actions[k])
        return menu
