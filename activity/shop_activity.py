"""侧栏「生产」→「车间」页（2026-12-02 车间草稿本）：排单的人下发生产任务单，工人看分到自己工序的单、打开来勾单与手写。

由来
----
用户 2026-12-02：「现在需要有一个给车间用的草稿本功能：将云文件夹中的图纸和 erp 中的 JX 号一一对应……工人可以在明言大脑中
看到最新的生产任务单和其对应的图纸（工人能看到哪些单由排单的人决定），并且可以直接打开生产任务单进行勾单和手动标注，这些标注
都要分图层……」业务全在 `bll/shop/`（谁看得见、谁能写哪一层只在 `access.py`；会上屏的话只在 `text.py`），这一页只摆、只调它。
平板上的那一半在手机 App 里；电脑版这一页是排单的人干活的地方，工人在电脑上同样看得见分给他的单。

摆法
----
- 顶上一行（放不下就折行，`WrapRow`）：标题；排单的人多一排段切换「待下发 / 已下发 / 完工」（`service.SEGMENT_ZH`）；
  一个输入框（占位「流程卡号」）回车 → 后台 `find.find`，找到就选中那张单、打开它、点亮那一行，找不到在状态行写那一句；
  排单的人另有「同步」（`shop_board().sync_now`：框里是订单号 / 任务单号就只同步那一张订单，空着照 `scope` 同步）、
  「读已导入的任务单」（`read_pdf([订单号])`，框里没有订单号时灰着）、「车间名单」；最右一颗「刷新」。
- 状态行（`_hint`）写人刚做的那一下的结果（bll 交回的那一句）；下面一行灰字是同步附带的那几句（`shop_board().last_notes`，
  放不下末尾省略、全文在悬停）。
- 左表：任务单号、客户、项目、产品、进度（工人：他那几道工序各勾了几行 / 共几行；排单的人：每道工序都摆，「切割 3/5  钢化 1/5」）、
  状态（撤回了 / 走完流程 / ERP 里撤了用警示色）、同步于。下面一行数据「N 张任务单」。
- 右详情（选中一张时，后台 `service.open_sheet` 取）：一行数据（任务单号、客户、项目、状态、同步时间）；工序进度表（工序 |
  车间勾了几行 / 共几行 | 最后是谁几点勾的 | ERP 报的进度，没有写「未提供」）；图纸对应表（标题 | 怎么对上的 `HOW_ZH` |
  给不给工人——还等排单的人点过的写「等核过」，工人拿到的清单里本来就没有它们）；一排键：所有人「打开任务单」；
  排单的人「下发」「撤回」「标成完工」「退回已下发」「往前」「往后」「只给几个人」「指定图纸」「核过选中」。
  哪颗能按照这张单的状态定，不能按就灰着、不说为什么（铁律 12）。每颗干完在状态行写 bll 交回的那一句、后台重列。

身份与门
----
- 车间用不了（`service.me()` 的 `enabled` / `ready` 假：没登录、外协、岗位没有「车间」、公司库没建那四张表）时整页只摆状态行那一句 `why`。
- 排单那几颗键与段切换：**不是排单的人（`viewer.planner`）或岗位没有 `shop.plan` 时根本不摆**（不是灰着）——`shop.plan` 这把钥匙的门。
- 岗位没有 `shop.mark` 时「打开任务单」照摆（能看），查看窗的可写层置空（`activity/shop_viewer.py`）——`shop.mark` 这把钥匙的门。
  能不能写最后由 bll 判（`access.layers`）。外协人员侧栏上不摆这一项（`shop_visible`，壳层问它）。

写法照 `activity/outsource_activity.py`：建页不连库，进门才在后台读（`service.me(hello=True)` + `service.list_sheets`）；
一律 `upload_tasks.run_task`（`upload_tasks.SYNC` 是唯一的测试缝），代次作废晚回来的列表与详情；关窗时 `stop_workers`
等后台读写停，开着的查看窗一起关。同步 / 读任务单 / 重新对图交给壳层那一份 `ShopBoard`（`shop_board_provider` 注入），
它的 `changed` 重列、`said` 写状态行、`busy_changed` 转圈并灰掉同步那两颗。
字只有名字、数据、结果（铁律 12），会上屏的句子都取自 `bll/shop/text.py`；纯文字（铁律 5）；悬停与占位走 `ui/widgets/tips.py`。
Win7（Python 3.8 + PySide2）同一份：运行时不求值 3.9+ 的类型写法、枚举全限定。
"""

from __future__ import annotations

from collections import namedtuple

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush
from PySide6.QtWidgets import (
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from activity.shop_viewer import BackgroundJobs, SheetViewer, viewer_of
from bll import errtext
from bll.shop import access, manifest as mf, model, service, store, text
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.busy_spinner import BusySpinner
from ui.widgets.coach_mark import mark_anchor
from ui.widgets.details_table import DetailsTable
from ui.widgets.line_icons import IconButton, token_color
from ui.widgets.note_line import NoteLine
from ui.widgets.segmented_tabs import SegmentedTabs
from ui.widgets.tips import bare_placeholder
from ui.widgets.wrap_row import WrapRow

#: 三张表的表头（名字）
LIST_COLUMNS = ("任务单号", "客户", "项目", "产品", "进度", "状态", "同步于")
STEP_COLUMNS = ("工序", "车间勾了", "最后勾的", "ERP 报的")
DRAWING_COLUMNS = ("图纸", "怎么对上的", "给不给工人")
STEPS_CAPTION = "工序进度"
DRAWINGS_CAPTION = "图纸"
#: 键的名字
SYNC_BTN = "同步"
PDF_BTN = "读已导入的任务单"
CREW_BTN = "车间名单"
OPEN_BTN = "打开任务单"
RELEASE_BTN = "下发"
WITHDRAW_BTN = "撤回"
FINISH_BTN = "标成完工"
REOPEN_BTN = "退回已下发"
UP_BTN = "往前"
DOWN_BTN = "往后"
ONLY_BTN = "只给几个人"
PINS_BTN = "指定图纸"
CHECK_BTN = "核过选中"
#: 后台任务的名字（底栏、退出确认用）
LABEL_LIST = "读车间任务单"
LABEL_DETAIL = "读任务单"
LABEL_CREW = "读车间名单"
LABEL_CREW_SAVE = "存车间名单"
LABEL_PINS = "读图纸对应"
LABEL_PINS_SAVE = "存图纸对应"
#: 列表上这几种状态用警示色
_ALERT_STATES = (model.WITHDRAWN, model.DONE, model.GONE)

#: 挑人小窗要的形状：`.key` = 账号、`.label` = 姓名
_Pick = namedtuple("_Pick", "key label")


def shop_visible(ident=None) -> bool:
    """侧栏摆不摆「车间」：岗位用得了这一页、而且不是外协人员（外协进来 bll 也拦，侧栏上干脆不摆）。"""
    from bll.auth import features, limits

    return features.page_allowed(access.FEATURE_PAGE, ident) and not limits.is_outsourcer(ident)


def _int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def ticks_text(row: dict, steps) -> str:
    """进度那一格：这几道工序各勾了几行 / 共几行（`切割 3/5  钢化 1/5`）。没有工序可摆是空串。"""
    progress = row.get("progress") if isinstance(row.get("progress"), dict) else {}
    ticks = progress.get("ticks") if isinstance(progress.get("ticks"), dict) else {}
    rows = _int(progress.get("rows"))
    return "  ".join(text.STEP_TICKS.format(step=s, done=_int(ticks.get(s)), rows=rows) for s in steps)


def _shown_steps(row: dict, me: dict, planner: bool) -> list:
    """列表进度那一格摆哪几道：排单的人摆整条流程；工人摆他能写的那几层（岗位不能勾单时摆他名下的工序）。"""
    flow = [str(s) for s in (row.get("flow") or [])]
    if planner:
        return flow
    mine = {str(s) for s in (row.get("writable") or [])} | {str(s) for s in (me.get("steps") or [])}
    return [s for s in flow if s in mine]


class ShopActivity(PageActivity):
    page_key = "shop"
    page_title = text.PAGE_NAME
    #: 壳层注入：`MainWindow.shop_board`（同步 / 读任务单 / 重新对图都交给它排队）。单独建页的用例里自己塞一个
    shop_board_provider = None
    #: 测试里置 False：小窗只建不 exec（`_last_dialog` 留着给用例点）
    _exec_dialogs = True

    def _build(self) -> None:
        from activity.feature_gates import PageFeatures

        self._feat = PageFeatures(access.FEATURE_PLAN, access.FEATURE_MARK)
        self._jobs = BackgroundJobs(self)
        self._me: dict = {}                  # service.me() 交回的那一份（没读过是空的）
        self._segment = service.SEG_DRAFT    # 排单的人眼下看哪一段
        self._sheets: list = []              # 列表上的每一行（service.list_sheets 的 dict；表格行号 ↔ 下标）
        self._sid = None                     # 选中的那一张
        self._opened: dict = {}              # 选中那一张的 service.open_sheet（右详情）
        self._step_rows: list = []
        self._dwg_rows: list = []
        self._list_gen = 0
        self._detail_gen = 0
        self._viewers: dict = {}             # 单号 → SheetViewer（开着的查看窗）
        self._board = None
        self._entered = False
        self._filling = False
        self._split_sized = False
        self._last_dialog = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(T.px(24), T.px(20), T.px(24), T.px(20))
        layout.setSpacing(T.px(10))

        head = WrapRow(spacing=T.px(10))
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        self._seg = SegmentedTabs([(k, service.SEGMENT_ZH[k]) for k in service.SEGMENTS])
        self._seg.set_current(self._segment)
        self._seg.picked.connect(self._on_segment)
        head.addWidget(self._seg)
        self._find = QLineEdit()
        self._find.setObjectName("shopFind")
        bare_placeholder(self._find, "流程卡号")
        self._find.returnPressed.connect(self.find_now)
        self._find.textChanged.connect(lambda _t: self._sync_buttons())
        head.addWidget(self._find)
        self._spinner = BusySpinner(self, size=T.icon_px(16))
        head.addWidget(self._spinner)
        head.addStretch()
        self._sync_btn = self._button(SYNC_BTN, self.sync_now)
        head.addWidget(self._sync_btn)
        self._pdf_btn = self._button(PDF_BTN, self.read_pdf)
        head.addWidget(self._pdf_btn)
        self._crew_btn = self._button(CREW_BTN, self.open_crew)
        head.addWidget(self._crew_btn)
        self._refresh_btn = IconButton("refresh", label="刷新")
        self._refresh_btn.clicked.connect(self.refresh)
        head.addWidget(self._refresh_btn)
        layout.addLayout(head)

        self._hint = QLabel("")
        self._hint.setObjectName("shopHint")             # 人刚做的那一下的结果（bll 的原话）；车间用不了时那一句原因
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)
        self._hint.setTextFormat(Qt.TextFormat.PlainText)
        self._hint.hide()
        layout.addWidget(self._hint)
        self._notes = NoteLine("")
        self._notes.setObjectName("shopNotes")           # 同步附带的那几句（数据：哪张图纸没出成、页图没上云）
        self._notes.hide()
        layout.addWidget(self._notes)

        self._body = QSplitter(Qt.Orientation.Horizontal)
        self._body.setObjectName("shopBody")
        self._body.setChildrenCollapsible(False)
        left = QWidget()
        lcol = QVBoxLayout(left)
        lcol.setContentsMargins(0, 0, 0, 0)
        lcol.setSpacing(T.px(6))
        self._table = self._details(LIST_COLUMNS, "shopSheetTable", lambda i: self._row_at(self._sheets, i))
        self._table.set_key_columns(0, 1, 2)
        self._table.itemSelectionChanged.connect(self._on_row)
        self._table.itemDoubleClicked.connect(lambda _item: self.open_selected())
        mark_anchor(self._table, "list")
        lcol.addWidget(self._table, 1)
        self._count = NoteLine("")
        self._count.setObjectName("shopCount")           # 几张任务单（数据）
        lcol.addWidget(self._count)
        self._body.addWidget(left)

        self._detail = QWidget()
        dcol = QVBoxLayout(self._detail)
        dcol.setContentsMargins(0, 0, 0, 0)
        dcol.setSpacing(T.px(6))
        self._detail_head = NoteLine("")
        self._detail_head.setObjectName("shopDetailHead")   # 任务单号、客户、项目、状态、同步时间（数据）
        dcol.addWidget(self._detail_head)
        dcol.addWidget(self._caption(STEPS_CAPTION))
        self._steps_table = self._details(STEP_COLUMNS, "shopStepsTable", lambda i: self._row_at(self._step_rows, i))
        self._steps_table.set_key_columns(0)
        dcol.addWidget(self._steps_table, 1)
        dcol.addWidget(self._caption(DRAWINGS_CAPTION))
        self._dwg_table = self._details(DRAWING_COLUMNS, "shopDrawingTable", lambda i: self._row_at(self._dwg_rows, i))
        self._dwg_table.set_key_columns(0)
        self._dwg_table.itemSelectionChanged.connect(self._sync_buttons)
        dcol.addWidget(self._dwg_table, 1)
        actions = WrapRow(spacing=T.px(6))
        self._open_btn = self._button(OPEN_BTN, self.open_selected)
        mark_anchor(self._open_btn, "open")
        self._release_btn = self._button(RELEASE_BTN, lambda: self._act(RELEASE_BTN, service.release))
        mark_anchor(self._release_btn, "release")
        self._withdraw_btn = self._button(WITHDRAW_BTN, lambda: self._act(WITHDRAW_BTN, service.withdraw))
        self._finish_btn = self._button(FINISH_BTN, lambda: self._act(FINISH_BTN, service.finish))
        self._reopen_btn = self._button(REOPEN_BTN, lambda: self._act(REOPEN_BTN, service.reopen))
        self._up_btn = self._button(UP_BTN, lambda: self._act(UP_BTN, service.move, -1))
        self._down_btn = self._button(DOWN_BTN, lambda: self._act(DOWN_BTN, service.move, 1))
        self._only_btn = self._button(ONLY_BTN, self.ask_only)
        self._pins_btn = self._button(PINS_BTN, self.open_pins)
        self._check_btn = self._button(CHECK_BTN, self.check_selected)
        for btn in (self._open_btn, self._release_btn, self._withdraw_btn, self._finish_btn, self._reopen_btn,
                    self._up_btn, self._down_btn, self._only_btn, self._pins_btn, self._check_btn):
            actions.addWidget(btn)
        dcol.addLayout(actions)
        self._detail.hide()
        self._body.addWidget(self._detail)
        self._body.setStretchFactor(0, 3)
        self._body.setStretchFactor(1, 2)
        layout.addWidget(self._body, 1)

        #: 只给排单的人摆的那几样（不是排单的人根本不摆，铁律 12：不灰着）
        self._plan_widgets = (self._seg, self._sync_btn, self._pdf_btn, self._crew_btn, self._release_btn,
                              self._withdraw_btn, self._finish_btn, self._reopen_btn, self._up_btn, self._down_btn,
                              self._only_btn, self._pins_btn, self._check_btn)
        wire_button_cursors(self)
        self._apply_role()
        self._sync_buttons()

    # ---------------------------------------------------------------- 建控件的几样

    @staticmethod
    def _button(name: str, slot) -> QPushButton:
        btn = QPushButton(name)
        set_btn_role(btn, "ghost")
        btn.clicked.connect(lambda _=False: slot())
        return btn

    @staticmethod
    def _caption(name: str) -> QLabel:
        cap = QLabel(name)
        cap.setProperty("class", "formSectionTitle")
        return cap

    def _details(self, headers, name: str, row_getter) -> DetailsTable:
        from ui.widgets.table_menu import install_row_menu

        table = DetailsTable(0, len(headers))
        table.setObjectName(name)
        table.setHorizontalHeaderLabels(list(headers))
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        menu = install_row_menu(table, kind="shop", label="任务单", row_getter=row_getter, on_result=self._say)
        menu.ask_ai.connect(self.ask_ai)
        return table

    @staticmethod
    def _row_at(rows: list, i: int):
        return rows[i] if 0 <= i < len(rows) else None

    def _say(self, said) -> None:
        """状态行写一句（空着就收起来，不占一行）。"""
        said = str(said or "")
        self._hint.setText(said)
        self._hint.setVisible(bool(said))

    def _note(self, said) -> None:
        """同步附带的那几句（空着就收起来）。"""
        said = str(said or "")
        self._notes.setText(said)
        self._notes.setVisible(bool(said) and not self._body.isHidden())

    # ---------------------------------------------------------------- 身份

    def _ready(self) -> bool:
        return bool(self._me.get("ready")) and bool(self._me.get("enabled"))

    def _is_planner(self) -> bool:
        return bool(self._me.get("planner")) and self._feat.ok(access.FEATURE_PLAN)

    def _apply_role(self) -> None:
        """按此刻的身份摆：车间用不了只剩状态行；排单那几样只给排单的人。"""
        known = bool(self._me)
        ok = self._ready() or not known
        planner = self._is_planner()
        for w in self._plan_widgets:
            w.setVisible(planner)
        self._find.setVisible(ok)
        self._refresh_btn.setVisible(True)
        self._body.setVisible(ok)
        self._count.setVisible(ok)
        self._notes.setVisible(ok and bool(self._notes.text()))
        self._hint.setVisible(bool(self._hint.text()))

    def on_identity_changed(self) -> None:
        """换了账号：上一个人看到的单、开着的查看窗都不许留着。"""
        self._feat.reload()
        self._close_viewers()
        self._me, self._sheets, self._sid, self._opened = {}, [], None, {}
        self._list_gen += 1
        self._detail_gen += 1
        self._fill_list()
        self._show_detail(False)
        self._say("")
        self._note("")
        self._apply_role()
        if self._entered:
            self.refresh()

    # ---------------------------------------------------------------- 进门 / 刷新

    def on_enter(self, params: dict | None = None) -> str:
        self._entered = True
        self._bind_board()
        if params and any(k in params for k in ("order_no", "find", "sheet_id")):
            return self.apply_params(params)
        self.refresh()
        return self.apply_params(params) if params else ""

    def refresh(self) -> None:
        self._load(select=self._sid)

    def apply_params(self, params: dict) -> str:
        """`{"order_no": "JX…"}` 选中这一单排在最前的那张（排单的人没有这一单就把订单号填进框里）；
        `{"find": "JX….001"}` 同回车；`{"sheet_id": n}` 选中并打开。返回给 AI 的一句。"""
        params = params or {}
        self._say("")
        if params.get("sheet_id") not in (None, ""):
            sid = _int(params.get("sheet_id"))
            self._load(select=sid, open_it=True)
        elif str(params.get("find") or "").strip():
            self._find.setText(str(params.get("find")).strip())
            self.find_now()
        elif str(params.get("order_no") or "").strip():
            no = model.split_no(str(params.get("order_no")))[0]
            self._load(query=no, order_no=no)
        else:
            return ""
        return self._hint.text() or self._said_for_ai()

    def _said_for_ai(self) -> str:
        row = self._row_at(self._sheets, self._index_of(self._sid))
        if row is not None:
            return f"已打开「{self.page_title}」页，选中了 {row.get('task_no') or ''}"
        return f"已打开「{self.page_title}」页"

    def _load(self, *, select=None, open_it: bool = False, row_key: str = "", query: str = "",
              order_no: str = "") -> None:
        """后台读：他是谁（顺手自登记）+ 这一段的任务单；给了 `query` 先找（订单号 / 任务单号 / 流程卡号），
        找到的那张在别的段里就换到那一段。读回来选中、要打开就打开。"""
        self._list_gen += 1
        gen, seg = self._list_gen, self._segment
        query = str(query or "").strip()

        def job(conn) -> dict:
            from bll.shop import find

            info = service.me(conn, hello=True)
            out = {"me": info, "sheets": [], "found": None, "segment": seg}
            if not (info.get("ready") and info.get("enabled")):
                return out
            try:
                v = access.viewer(conn)
                found = find.find(conn, v, query).to_dict() if query else None
                target = found["sheet_id"] if found and found["ok"] else select
                if v.planner and target:
                    sheet = store.get_sheet(conn, target)
                    if sheet is not None:
                        out["segment"] = service.segment_of(sheet)
                out["sheets"] = service.list_sheets(conn, v, segment=out["segment"])
                out["found"] = found
            except store.ShopUnavailable as exc:
                out["error"] = errtext.said(exc)
            return out

        def done(payload, said: str) -> None:
            if gen != self._list_gen:
                return                                   # 晚回来的：后面又读过一次
            self._on_loaded(payload, said, select=select, open_it=open_it, row_key=row_key, order_no=order_no)

        self._spinner.start()
        if not self._jobs.run(job, label=LABEL_LIST, on_done=done):
            self._spinner.stop()

    def _on_loaded(self, payload, said: str, *, select, open_it: bool, row_key: str, order_no: str) -> None:
        self._sync_spinner()
        if payload is None:
            self._say(said)
            return
        self._me = dict(payload.get("me") or {})
        self._feat.reload()
        self._apply_role()
        if not self._ready():
            self._close_viewers()
            self._sheets, self._sid, self._opened = [], None, {}
            self._fill_list()
            self._show_detail(False)
            self._say(str(self._me.get("why") or ""))
            return
        if payload.get("error"):
            self._say(payload["error"])
            return
        if self._is_planner():
            self._segment = str(payload.get("segment") or self._segment)
            self._seg.set_current(self._segment)
        self._sheets = list(payload.get("sheets") or [])
        found = payload.get("found")
        target = select
        if found is not None:
            if found.get("ok"):
                target = found.get("sheet_id")
                row_key = row_key or str(found.get("row_key") or "")
                self._say(str(found.get("said") or ""))
            else:
                target = None
                if order_no and self._is_planner():
                    self._find.setText(order_no)         # 排单的人还没有这一单：订单号填进框里，点「同步」就读它
                else:
                    self._say(str(found.get("said") or ""))
        self._fill_list(select=target)
        if target is not None and self._index_of(target) >= 0:
            self._load_detail()
            if open_it:
                self.open_sheet_id(target, row_key=row_key)

    # ---------------------------------------------------------------- 列表

    def _index_of(self, sid) -> int:
        if sid is None:
            return -1
        for i, row in enumerate(self._sheets):
            if _int(row.get("id")) == _int(sid):
                return i
        return -1

    def _fill_list(self, select=None) -> None:
        """照 `_sheets` 重摆左表；`select` 给了选它，没给保住原来选中的那一张（没了就清掉右边）。"""
        want = select if select is not None else self._sid
        planner = self._is_planner()
        t = self._table
        self._filling = True
        try:
            t.setRowCount(len(self._sheets))
            alert = QBrush(token_color("state.warn"))
            for i, row in enumerate(self._sheets):
                values = (str(row.get("task_no") or ""), str(row.get("customer") or text.NOT_GIVEN),
                          str(row.get("project") or text.NOT_GIVEN), str(row.get("product") or text.NOT_GIVEN),
                          ticks_text(row, _shown_steps(row, self._me, planner)),
                          str(row.get("state_zh") or ""), str(row.get("synced_at") or ""))
                for c, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    if c == 5 and str(row.get("state") or "") in _ALERT_STATES:
                        item.setForeground(alert)
                    t.setItem(i, c, item)
            t.fit_columns()
            at = self._index_of(want)
            t.clearSelection()
            if at >= 0:
                t.selectRow(at)
                t.setCurrentCell(at, 0)
        finally:
            self._filling = False
        self._count.setText(text.SHEET_COUNT.format(n=len(self._sheets)) if self._sheets else text.SHEET_NONE)
        new_sid = _int(self._sheets[at]["id"]) if at >= 0 else None
        if new_sid != self._sid:
            self._sid = new_sid
            self._opened = {}
            if new_sid is None:
                self._show_detail(False)
        self._sync_buttons()

    def _on_row(self) -> None:
        if self._filling:
            return
        rows = sorted({ix.row() for ix in self._table.selectionModel().selectedRows()})
        cur = self._table.currentRow()
        i = cur if cur in rows else (rows[0] if rows else -1)
        sid = _int(self._sheets[i]["id"]) if 0 <= i < len(self._sheets) else None
        if sid == self._sid and self._opened:
            return
        self._sid = sid
        self._opened = {}
        if sid is None:
            self._show_detail(False)
            self._sync_buttons()
            return
        self._load_detail()

    def _on_segment(self, key: str) -> None:
        if key == self._segment:
            return
        self._segment = key
        self._load(select=self._sid)

    # ---------------------------------------------------------------- 右详情

    def _show_detail(self, on: bool) -> None:
        was_hidden = self._detail.isHidden()
        self._detail.setVisible(bool(on))
        if on and was_hidden and not self._split_sized and self._body.width() > 0:
            # 第一次摊开右详情：左表占一多半（之后人拖过分隔条就照人的）
            total = self._body.width()
            left = int(total * 0.56)
            self._body.setSizes([left, max(1, total - left)])
            self._split_sized = True
        if not on:
            self._step_rows, self._dwg_rows = [], []
            self._steps_table.setRowCount(0)
            self._dwg_table.setRowCount(0)
            self._detail_head.setText("")

    def _load_detail(self) -> None:
        sid = self._sid
        if sid is None:
            return
        self._detail_gen += 1
        gen = self._detail_gen

        def job(conn) -> dict:
            v, why = viewer_of(conn)
            if v is None:
                return {"opened": None, "said": why}
            try:
                got = service.open_sheet(conn, v, sid)
            except store.ShopUnavailable as exc:
                return {"opened": None, "said": errtext.said(exc)}
            return {"opened": got, "said": "" if got else text.NO_SHEET}

        def done(payload, said: str) -> None:
            if gen != self._detail_gen or sid != self._sid:
                return
            opened = (payload or {}).get("opened")
            if not opened:
                self._say((payload or {}).get("said") or said or text.NO_SHEET)
                self._show_detail(False)
                self._sync_buttons()
                return
            self._opened = opened
            self._fill_detail()

        self._jobs.run(job, label=LABEL_DETAIL, on_done=done)

    def _fill_detail(self) -> None:
        opened = self._opened
        sheet = opened.get("sheet") if isinstance(opened.get("sheet"), dict) else {}
        manifest = opened.get("manifest") if isinstance(opened.get("manifest"), dict) else {}
        parts = [str(sheet.get("task_no") or text.NOT_GIVEN), str(sheet.get("customer") or text.NOT_GIVEN),
                 str(sheet.get("project") or text.NOT_GIVEN), str(sheet.get("state_zh") or "")]
        if sheet.get("synced_at"):
            parts.append(text.SYNCED_AT.format(at=sheet.get("synced_at")))
        self._detail_head.setText("　".join(p for p in parts if p))

        progress = sheet.get("progress") if isinstance(sheet.get("progress"), dict) else {}
        ticks = progress.get("ticks") if isinstance(progress.get("ticks"), dict) else {}
        last = progress.get("last") if isinstance(progress.get("last"), dict) else {}
        erp = progress.get("erp") if isinstance(progress.get("erp"), dict) else {}
        rows = _int(progress.get("rows"))
        self._step_rows = []
        for step in [str(s) for s in (sheet.get("flow") or [])]:
            who = last.get(step) if isinstance(last.get(step), dict) else {}
            said = erp.get(step) if isinstance(erp.get(step), dict) else None
            self._step_rows.append({
                "name": step,
                "ticks": text.TICKS_OF.format(done=_int(ticks.get(step)), rows=rows),
                "last": text.LAST_TICK.format(name=who.get("by_name") or "", at=who.get("at") or "").strip()
                if who else "",
                "erp": text.ERP_TICKS.format(done=_int(said.get("done")), total=_int(said.get("total")))
                if said is not None else text.NOT_GIVEN})
        self._fill_table(self._steps_table, [(r["name"], r["ticks"], r["last"], r["erp"]) for r in self._step_rows])

        self._dwg_rows = []
        for page in [p for p in (manifest.get("drawings") or []) if isinstance(p, dict)]:
            how = str(page.get("how") or "")
            title = str(page.get("title") or "").strip() or text.NOT_GIVEN
            if page.get("from_order"):
                title = text.FROM_ORDER.format(name=title, order_no=page["from_order"])
            self._dwg_rows.append({
                "key": str(page.get("key") or ""), "title": title,
                "how": mf.HOW_ZH.get(how, how or text.NOT_GIVEN), "pending": bool(page.get("pending")),
                "give": text.DRAWING_PENDING if page.get("pending") else text.DRAWING_GIVEN})
        self._fill_table(self._dwg_table, [(r["title"], r["how"], r["give"]) for r in self._dwg_rows])
        self._show_detail(True)
        self._sync_buttons()

    @staticmethod
    def _fill_table(table: DetailsTable, rows) -> None:
        table.setRowCount(len(rows))
        for i, values in enumerate(rows):
            for c, value in enumerate(values):
                table.setItem(i, c, QTableWidgetItem(str(value)))
        table.fit_columns()

    def _sheet_now(self) -> dict:
        """选中那一张此刻的样子：右详情读回来了用它（更新），不然用列表上那一行。"""
        sheet = self._opened.get("sheet") if isinstance(self._opened.get("sheet"), dict) else None
        if sheet is not None and _int(sheet.get("id")) == _int(self._sid):
            return sheet
        return self._row_at(self._sheets, self._index_of(self._sid)) or {}

    def _pending_picked(self) -> list:
        rows = sorted({ix.row() for ix in self._dwg_table.selectionModel().selectedRows()})
        return [self._dwg_rows[i]["key"] for i in rows
                if 0 <= i < len(self._dwg_rows) and self._dwg_rows[i]["pending"] and self._dwg_rows[i]["key"]]

    # ---------------------------------------------------------------- 键的灰亮

    def _board_busy(self) -> bool:
        board = self._board
        try:
            return bool(board is not None and board.is_busy())
        except RuntimeError:
            return False

    def _box_order_no(self) -> str:
        """框里认出的订单号（订单号 / 任务单号 / 流程卡号都取前面那一截，形态对得上才算）；认不出是空串。"""
        from bll.store import order_ops

        raw = self._find.text().strip()
        if not raw:
            return ""
        no = model.split_no(raw)[0]
        return no if order_ops.is_order_no(no) else ""

    def _sync_buttons(self) -> None:
        busy = self._board_busy()
        planner = self._is_planner()
        sheet = self._sheet_now() if self._sid is not None else {}
        state = str(sheet.get("state") or "")
        has_pages = _int(sheet.get("rev")) > 0
        at, count = self._index_of(self._sid), len(self._sheets)
        self._open_btn.setEnabled(bool(sheet) and has_pages)
        self._release_btn.setEnabled(planner and state in (model.DRAFT, model.WITHDRAWN) and has_pages)
        self._withdraw_btn.setEnabled(planner and state == model.RELEASED)
        self._finish_btn.setEnabled(planner and state in (model.DRAFT, model.RELEASED, model.WITHDRAWN))
        self._reopen_btn.setEnabled(planner and state == model.DONE)
        self._up_btn.setEnabled(planner and at > 0)
        self._down_btn.setEnabled(planner and 0 <= at < count - 1)
        self._only_btn.setEnabled(planner and bool(sheet) and state != model.GONE)
        self._pins_btn.setEnabled(planner and bool(sheet) and bool(sheet.get("order_no")) and bool(self._opened))
        self._check_btn.setEnabled(planner and bool(self._pending_picked()))
        self._sync_btn.setEnabled(not busy)
        self._pdf_btn.setEnabled(not busy and bool(self._box_order_no()))

    def _sync_spinner(self) -> None:
        if self._board_busy():
            self._spinner.start()
        else:
            self._spinner.stop()

    # ---------------------------------------------------------------- 找

    def find_now(self) -> None:
        """回车：按订单号 / 任务单号 / 流程卡号找，找到就选中那张、打开它、点亮那一行；找不到在状态行写那一句。"""
        query = self._find.text().strip()
        if query:
            self._load(query=query, open_it=True)

    # ---------------------------------------------------------------- 排单的人做的事

    def _act(self, label: str, fn, *args) -> None:
        """一颗排单的键：后台调 `fn(conn, v, 单号, *args)` → (成没成, 那一句)；写进状态行、后台重列。"""
        sid = self._sid
        if sid is None:
            return

        def job(conn) -> dict:
            v, why = viewer_of(conn)
            if v is None:
                return {"ok": False, "said": why}
            ok, said = fn(conn, v, sid, *args)
            return {"ok": bool(ok), "said": str(said or "")}

        def done(payload, said: str) -> None:
            self._say((payload or {}).get("said") or said)
            self._load(select=self._sid)

        self._jobs.run(job, label=label, on_done=done, ask_on_quit=True)

    def ask_only(self) -> None:
        """「只给几个人」：先在后台读车间名单，再开挑人的小窗（先勾着的是这张单现在只给的那几个）。"""
        sid, sheet = self._sid, self._sheet_now()
        if sid is None:
            return
        only = [str(u) for u in (sheet.get("only") or [])]

        def job(conn) -> dict:
            try:
                return {"crew": [(m.username, m.name, m.role, m.active) for m in store.crew(conn)]}
            except store.ShopUnavailable as exc:
                return {"error": errtext.said(exc)}

        def done(payload, said: str) -> None:
            if payload is None or "error" in payload:
                self._say((payload or {}).get("error") or said)
                return
            people = [_Pick(u, name or u) for u, name, role, active in payload["crew"]
                      if (active and role == store.ROLE_WORKER) or u in only]
            self._open_only(sid, people, only)

        self._jobs.run(job, label=LABEL_CREW, on_done=done)

    def _open_only(self, sid: int, people, only) -> None:
        from ui.widgets.people_picker_dialog import PeoplePickerDialog

        dlg = PeoplePickerDialog(people, only, title=ONLY_BTN, scope_mode=False, parent=self.dialog_parent())
        self._last_dialog = dlg
        dlg.accepted.connect(lambda: self._act(ONLY_BTN, service.set_only, dlg.values()[1]))
        if self._exec_dialogs:
            dlg.exec()
            dlg.deleteLater()

    def open_crew(self) -> None:
        """「车间名单」：后台读名单与工序名单，开窗；窗里点保存再在后台逐个存，结果一句一句摆回窗里。"""
        def job(conn) -> dict:
            try:
                crew = [{"username": m.username, "name": m.name, "role": m.role, "steps": list(m.steps),
                         "active": m.active} for m in store.crew(conn)]
                return {"crew": crew, "steps": store.known_steps(conn)}
            except store.ShopUnavailable as exc:
                return {"error": errtext.said(exc)}

        def done(payload, said: str) -> None:
            if payload is None or "error" in payload:
                self._say((payload or {}).get("error") or said)
                return
            self._show_crew(payload["crew"], payload["steps"])

        self._jobs.run(job, label=LABEL_CREW, on_done=done)

    def _show_crew(self, crew, steps) -> None:
        from ui.widgets.shop_crew_dialog import ShopCrewDialog

        dlg = ShopCrewDialog(crew, steps, admin=bool(self._me.get("admin")), parent=self.dialog_parent())
        self._last_dialog = dlg
        dlg.save_requested.connect(lambda changes: self._save_crew(dlg, changes))
        if self._exec_dialogs:
            dlg.exec()
            dlg.deleteLater()

    def _save_crew(self, dlg, changes) -> None:
        if not changes:
            dlg.show_results([text.CREW_SAME])
            return

        def job(conn) -> dict:
            v, why = viewer_of(conn)
            if v is None:
                return {"lines": [why], "saved": []}
            lines, saved = [], []
            try:
                known = store.known_steps(conn)
                for c in changes:
                    ok, said = access.set_member(conn, v, c["username"], name=c.get("name"), role=c.get("role"),
                                                 steps=c.get("steps"), active=c.get("active"),
                                                 known_steps=known if c.get("steps") is not None else None)
                    lines.append(str(said or ""))
                    if ok:
                        saved.append(c["username"])
            except store.ShopUnavailable as exc:
                lines.append(errtext.said(exc))
            return {"lines": lines, "saved": saved}

        def done(payload, said: str) -> None:
            try:
                dlg.show_results((payload or {}).get("lines") or [said], (payload or {}).get("saved") or [])
            except RuntimeError:
                pass                                     # 窗已经关了

        self._jobs.run(job, label=LABEL_CREW_SAVE, on_done=done, ask_on_quit=True)

    def open_pins(self) -> None:
        """「指定图纸」：后台拿这一单能挑的全部图纸页与现在的记录，开窗；保存后在后台改记录、重新对图。"""
        sheet = self._sheet_now()
        order_no, task_no = str(sheet.get("order_no") or ""), str(sheet.get("task_no") or "")
        manifest = self._opened.get("manifest") if isinstance(self._opened.get("manifest"), dict) else {}
        if not order_no:
            return

        def job(conn) -> dict:
            from bll.shop import pins

            v, why = viewer_of(conn)
            if v is None:
                return {"error": why}
            return {"choices": pins.choices(conn, v, order_no)}

        def done(payload, said: str) -> None:
            if payload is None or "error" in payload:
                self._say((payload or {}).get("error") or said)
                return
            got = payload.get("choices") or {}
            if not got.get("ok"):
                self._say(str(got.get("said") or ""))
                return
            if got.get("said"):
                self._say(str(got.get("said")))
            self._show_pins(order_no, task_no, mf.rows(manifest), got.get("pages") or [], got.get("pins") or {})

        self._jobs.run(job, label=LABEL_PINS, on_done=done)

    def _show_pins(self, order_no: str, task_no: str, rows, pages, pins_now) -> None:
        from ui.widgets.shop_pin_dialog import ShopPinDialog

        dlg = ShopPinDialog(task_no=task_no, rows=rows, pages=pages, pins=pins_now, parent=self.dialog_parent())
        self._last_dialog = dlg
        dlg.accepted.connect(lambda: self._save_pins(order_no, task_no, dlg.changes()))
        if self._exec_dialogs:
            dlg.exec()
            dlg.deleteLater()

    def _save_pins(self, order_no: str, task_no: str, ch: dict) -> None:
        if not (ch.get("rows") or ch.get("sheet") is not None or ch.get("none") is not None
                or ch.get("all") is not None):
            self._say(text.PINS_SAME.format(order_no=order_no))
            return

        def job(conn) -> dict:
            from bll.shop import pins

            v, why = viewer_of(conn)
            if v is None:
                return {"ok": False, "said": why}
            said = ""
            for row_key, keys in (ch.get("rows") or {}).items():
                ok, said = pins.set_row(conn, v, order_no, task_no, row_key, keys)
                if not ok:
                    return {"ok": False, "said": said}
            if ch.get("sheet") is not None:
                ok, said = pins.set_sheet(conn, v, order_no, task_no, ch["sheet"])
                if not ok:
                    return {"ok": False, "said": said}
            if ch.get("none") is not None:
                ok, said = pins.set_none(conn, v, order_no, task_no, ch["none"])
                if not ok:
                    return {"ok": False, "said": said}
            if ch.get("all") is not None:
                ok, said = pins.set_all(conn, v, order_no, ch["all"])
                if not ok:
                    return {"ok": False, "said": said}
            return {"ok": True, "said": said}

        self._jobs.run(job, label=LABEL_PINS_SAVE, on_done=lambda p, s: self._after_pins(order_no, p, s),
                       ask_on_quit=True)

    def check_selected(self) -> None:
        """「核过选中」：图纸表里选中的还等点过的那几页，并进这张单「核过」的记录，再重新对图。"""
        keys = self._pending_picked()
        sheet = self._sheet_now()
        order_no, task_no = str(sheet.get("order_no") or ""), str(sheet.get("task_no") or "")
        if not keys or not order_no:
            return

        def job(conn) -> dict:
            from bll.shop import pins

            v, why = viewer_of(conn)
            if v is None:
                return {"ok": False, "said": why}
            try:
                record = store.load_pins(conn, order_no)
            except store.ShopUnavailable as exc:
                return {"ok": False, "said": errtext.said(exc)}
            want = model.clean_no(task_no)
            now = []
            for key, value in (record.get("checked") or {}).items():
                if model.clean_no(key) == want and isinstance(value, list):
                    now = [str(k) for k in value]
            ok, said = pins.set_checked(conn, v, order_no, task_no, now + [k for k in keys if k not in now])
            return {"ok": bool(ok), "said": str(said or "")}

        self._jobs.run(job, label=CHECK_BTN, on_done=lambda p, s: self._after_pins(order_no, p, s), ask_on_quit=True)

    def _after_pins(self, order_no: str, payload, said: str) -> None:
        self._say((payload or {}).get("said") or said)
        if (payload or {}).get("ok"):
            board = self._bind_board()
            if board is not None:
                board.rematch(order_no)

    # ---------------------------------------------------------------- 同步（壳层那一份 ShopBoard）

    def _bind_board(self):
        if self._board is not None:
            return self._board
        provider = self.shop_board_provider
        if not callable(provider):
            return None
        board = provider()
        if board is None:
            return None
        board.changed.connect(self._on_board_changed)
        board.said.connect(self._on_board_said)
        board.busy_changed.connect(self._on_board_busy)
        board.progress.connect(self._on_board_progress)
        self._board = board
        self._on_board_busy(self._board_busy())
        return board

    def sync_now(self) -> None:
        """「同步」：框里是订单号 / 任务单号就只同步那一张订单，空着照 `scope` 同步一轮。"""
        board = self._bind_board()
        if board is None:
            return
        no = self._box_order_no()
        board.sync_now([no] if no else [])

    def read_pdf(self) -> None:
        """「读已导入的任务单」：框里那张订单已经导进来的任务单 PDF（没有 ERP 账号、ERP 读不出逐行明细时的退路）。"""
        board = self._bind_board()
        no = self._box_order_no()
        if board is not None and no:
            board.read_pdf([no])

    def _on_board_changed(self) -> None:
        if self._entered:
            self._load(select=self._sid)

    def _on_board_said(self, said: str) -> None:
        board = self._board
        self._say(str(said or ""))
        notes = list(getattr(board, "last_notes", []) or []) if board is not None else []
        self._note("；".join(str(n) for n in notes if str(n)))

    def _on_board_busy(self, _busy: bool) -> None:
        self._sync_spinner()
        self._sync_buttons()

    def _on_board_progress(self, said: str) -> None:
        if said:
            self._say(str(said))

    # ---------------------------------------------------------------- 查看窗

    def open_selected(self) -> None:
        if self._sid is not None:
            self.open_sheet_id(self._sid)

    def open_sheet_id(self, sid, *, row_key: str = "") -> None:
        """打开一张任务单的查看窗（已经开着就抬到前面）；`row_key` 给了点亮那一行。"""
        sid = _int(sid)
        if not sid:
            return
        viewer = self._viewers.get(sid)
        if viewer is None:
            viewer = SheetViewer(self, sid, can_mark=self._feat.ok(access.FEATURE_MARK),
                                 poll_s=_int(self._me.get("poll_s")) or 4,
                                 max_batch=_int(self._me.get("max_batch")) or 100,
                                 say=self._say, on_closed=self._viewer_closed)
            self._viewers[sid] = viewer
        viewer.open(row_key)

    def _viewer_closed(self, sid: int) -> None:
        self._viewers.pop(_int(sid), None)

    def _close_viewers(self) -> None:
        for viewer in list(self._viewers.values()):
            try:
                viewer.close()
            except RuntimeError:
                pass
        self._viewers.clear()

    # ---------------------------------------------------------------- 收尾

    def stop_workers(self) -> None:
        """关窗时（壳层收尾）：关掉开着的查看窗、停轮询，等后台读写停。"""
        for viewer in list(self._viewers.values()):
            try:
                viewer.stop()
            except RuntimeError:
                pass
        self._viewers.clear()
        self._jobs.stop(wait=True)
