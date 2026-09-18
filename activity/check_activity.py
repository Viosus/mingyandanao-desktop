"""核对页：把要对的单据拖进核对框，框与框之间当场对一遍；发现如实列出（不遮不掩）。

2026-09-11 用户改了这一页的使用逻辑
-----------------------------------
原话：「去掉跑核对按键，把文件拖进核对框1、核对框2进行自动核对，点击核对框可以打开
当前订单文件夹或者选择一个订单文件夹，以选择其中文件，设置一个右上角按钮增加核对框
数量。这一步如果有图片或者cad，最好能先提取其中信息、转成文本形式再进行核对。
这部分最好少用 ai 辅助，能用模块用模块。」

落地成四条：

1. **没有「跑核对」按钮了**。框里文件一变就自动重跑（`_schedule_check`，隔一拍合并
   连续拖入，避免拖三份文件跑三遍）。`run_check()` 这个方法**留着**——补件导入之后
   要重跑库里那一单，AI 的 run_check 工具也走同一条路（`bll/check/from_db.py`）。
2. **点框 = 选文件**：菜单第一项是「从这一单的文件里选（含云端）」——按 `files` 表里的
   记录挑，取件走 `blobs.materialize`，因此不受归档目录对不对得上影响；单号取壳层
   `order_context()` 给的那一单，本页不自己另存单号状态。另外两条是**人当场从电脑上选**
   （「从电脑上选文件…」「整个文件夹都放进来…」）。**2026-09-15 删掉的三条**：「从本机备份
   文件夹里选」「从已链接的客户文件夹里选」「在文件管理器里打开当前单文件夹」——都是系统
   自己去翻本机归档目录（用户「所有链接本地盘的接口全都弃用」）。
   没锁定单号时如实说并指去接单页，**不猜**（铁律 3）。
3. **右上角「增加核对框」**：想三份四份一起对就加框，两两都会比。
4. **图片与 CAD 先转文字再对**：DXF/DWG 走 `bll/drawings.open_any_drawing` 读图内
   文字与图号（确定性解析，零 AI）；文字版 PDF 读文字层。**扫描件与手绘照片没有可靠
   的自动读取路径**（CLAUDE.md 实测：6 个字段最好只对 1 个），框里如实写明读不出、
   并指去格式页做「识别 + 逐格人工核对」，绝不偷偷叫模型编一份出来。

两套核对并存，互不替换：
- **按框核对**（本页主路，`bll/check/from_files.py`）：只读文件，**不落库**。
- **按库里的单核对**（`bll/check/from_db.py`）：AI 工具、导入后自动重跑、阶段条角标
  都靠它。进本页时先显示它最近一次的结果；一旦框里有了文件，表格换成按框比对的结果。

2026-08-29 按用户反馈补的两条仍然有效：规则列显示中文名（`rule_title`，原始 rule_id
留在 UserRole 里供筛选与追溯）、右键能打开出问题的那份文件（靠 `check_findings.file_id`）。
按框比对的发现**没有库里的主键**，所以「忽略」对它们不适用——界面如实说，不假装忽略了。

2026-09-08 的「订单云文件夹」导入口原样保留（导完自动重跑落到的那一单）。
"""

from __future__ import annotations

import json

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QComboBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from bll.widgets.theme import T
from ui.styles.loader import mark_table, set_btn_role, wire_button_cursors
from ui.widgets.busy_spinner import BusyHintRow
from ui.widgets.check_drop_box import CheckDropBox
from ui.widgets.hint_bar import HintBar
from ui.widgets.table_menu import install_row_menu

# 2026-09-14 用户报「晦涩难懂」后重排（原先是 级别/规则/位置/说明/期望/实际 六列）：
# - 「位置」一列拆成两列——原先整列以 60 字符绝对路径打头，而列宽被 mark_table 全局
#   钉死在 320px、表格又不折行，真正有用的「1-玻璃单/表尾备注」正好被截在看不见处；
#   （2026-09-16 更正：那个上限管的是**前四列**，最后一列被压是 `resizeColumnsToContents()`
#   顺手把它也 resize 了一道所致，见 `_build` 与 `_fit_columns` 的留档。本表现在解除了
#   上限、逐列自己夹。**别再照着去改 `mark_table`**——放开全局会把 2026-08-29
#   接单页项目名撑爆视区那次事故原样带回来。）
# - 「期望」「实际」撤进下方的详情条——绝大多数规则的 message 里已经把这两样复述了
#   一遍（见 rules.py:196-200、cross_box.py:258-262），摆在表里只是白占宽度；
# - 表头用大白话，受众是运营部门下单核对的人，不是写规则的人。
_COLUMNS = ("要紧程度", "查的是什么", "哪份文件", "哪一处", "怎么回事")
#: info 改叫「没核成」——它表示这一项**根本没查**（缺任务单、缺图纸、没得比），
#: 原先叫「说明」，和真问题摆在同一张表里，运营分不出哪些是结论、哪些是没查成。
_SEVERITY_ZH = {"error": "错误", "warning": "提醒", "info": "没核成"}
#: 与接单页「导入资料」同一份（`activity/orders_activity._IMPORT_FILTER`）
_IMPORT_FILTER = ("单据与图纸 (*.xls *.xlsx *.pdf *.docx *.dwg *.dxf *.png *.jpg *.jpeg *.bmp)"
                  ";;所有文件 (*.*)")
#: 开页时摆几个框，也是最少留几个（用户说的「核对框1、核对框2」；
#: 少于两个就没有「框对框」这回事了）
_MIN_BOXES = 2
#: 连续拖入合并成一次核对的等待毫秒数。不是业务限值，是「别跑三遍」的手感参数。
_DEBOUNCE_MS = 250

#: 发现表各列的宽度口径（2026-09-16 用户报「『怎么回事』一栏总是不拉伸，
#: 以至于只能显示前几个字」）。真值以 `config/check_rules.yaml` 的
#: `presentation.table` 为准，**这里的缺省是代码层的同一份**——
#: 现场机器上的 check_rules.yaml 是装机那天铺的，覆盖安装原样保留，
#: 新增的段在所有升级上来的机器上一行都读不到（0.6.8 那次 material-dup
#: 缺省严重度的教训，见 `bll/check/rules._sev` 的留档）。
_TABLE_W = {
    "rule_max_w_px": 220,      # 「查的是什么」最宽
    "file_max_w_px": 320,      # 「哪份文件」最宽
    "where_max_w_px": 320,     # 「哪一处」最宽
    "file_min_w_px": 140,      # 挤的时候「哪份文件」收到这么窄为止
    "where_min_w_px": 240,     # 挤的时候「哪一处」收到这么窄为止
    "message_w_px": 480,       # 「怎么回事」想要这么宽
    "message_min_w_px": 320,   # 实在挤不出来就横向滚动，不把它压成几个字
}

#: 拖窗口时重排列宽的防抖毫秒数。手感参数，不是业务限值。
_FIT_DEBOUNCE_MS = 120


def _table_w() -> dict:
    """现读发现表的列宽口径，逐格回落代码层缺省。配置坏了也不许白屏。"""
    out = dict(_TABLE_W)
    try:
        from bll.config import load_check_rules

        got = ((load_check_rules() or {}).get("presentation") or {}).get("table") or {}
        for key in out:
            val = got.get(key)
            if isinstance(val, (int, float)) and val > 0:
                out[key] = int(val)
    except Exception:
        pass
    return out


class _MiddleElide(QStyledItemDelegate):
    """文字太长时从**中间**收，不从末尾收（2026-09-16）。

    只给发现表的「哪份文件」那一列用。真实单据的文件名前缀常常一模一样
    （`26.8.13山东冠鲁昌平区…` 与 `26.8.13山东冠鲁歇甲城…` 前九个字逐字相同），
    默认的 ElideRight 把两行画成同一串字，人分不出哪条发现是哪份单子。
    **在画的时候收，不改格子里的文字**——改文字就要自己管幂等，
    而且会让按文本断言的测试与「复制这一格」的人拿到带省略号的假名字。
    """

    def initStyleOption(self, option, index):    # noqa: N802  (Qt 的名字)
        super().initStyleOption(option, index)
        option.textElideMode = Qt.TextElideMode.ElideMiddle


class _RunCheckWorker(QThread):
    """跑核对跑在工作线程：真实数据是 380 张任务单 + 150 行料单，
    十条规则跑下来会卡住界面几秒。本线程不碰任何 Qt 控件（公司 worker 范式）。"""

    done = Signal(object, str)      # (check_run_id | None, 中文人话)

    def __init__(self, order_id: int | None = None, parent=None) -> None:
        super().__init__(parent)
        self._order_id = order_id

    def run(self) -> None:  # noqa: D102
        try:
            from bll.check.from_db import run_check_from_db
            from bll.store import db

            conn = db.connect()
            try:
                run_id, said = run_check_from_db(conn, self._order_id)
            finally:
                conn.close()
            self.done.emit(run_id, said)
        except OSError as e:
            self.done.emit(None, f"打不开数据库：{e}")
        except Exception as e:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[check] 跑核对异常: {e!r}", file=sys.stderr, flush=True)
            self.done.emit(None, "跑核对时出错了，请重试；若反复出现请联系管理员")


class _BoxCheckWorker(QThread):
    """按框核对：读文件 + 跑规则。读一份 380 页的任务单要几秒，绝不能卡界面。

    **只读文件，一个字节都不写**（不落库、不归档、不上云）——要留档走导入那条路。
    线程里不碰任何 Qt 控件，结果整包 emit 回主线程。
    """

    done = Signal(object, object, str)   # (boxes | None, CheckReport | None, 中文人话)

    def __init__(self, jobs: list[tuple[str, list[str]]], parent=None, *,
                 key_column: str = "") -> None:
        super().__init__(parent)
        self._jobs = jobs
        self._key_column = key_column
        #: 词表没装上时的中文原因（空串 = 装上了）。主线程在 done 之后拼进提示条。
        self.vocab_note = ""
        #: 行号补得怎么样（`bll/check/rowhint.say` 的那句话）。同上，拼进提示条。
        self.row_note = ""

    def run(self) -> None:  # noqa: D102
        try:
            from bll.check.from_files import read_box, run_box_check

            boxes = [read_box(paths, label=label) for label, paths in self._jobs]
            vocab, self.vocab_note = self._vocabulary()
            report = run_box_check(boxes, vocab=vocab, key_column=self._key_column)
            self._add_row_hints(report)
            self.done.emit(boxes, report, "")
        except Exception as e:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[check] 按框核对异常: {e!r}", file=sys.stderr, flush=True)
            self.done.emit(None, None,
                           "读这些文件时出错了，请重试；若反复出现请联系管理员")

    def _add_row_hints(self, report) -> None:
        """把位置精确到行号（2026-09-16 用户「位置确实要精确到行号」）。

        **在这里做而不是在 `bll/check/from_files.run_box_check` 里做**：跟装词表
        同一个理由——那个模块有「按框核对一个字节都不写」的源码扫描测试，
        而 `rowhint` 调的 `locate.py` 那一头是会连库的。行号算不出来不该让
        整次核对崩掉，所以整段用 try 包住，细节只进日志（铁律 6）。
        """
        try:
            from bll.check.rowhint import annotate, say
            from bll.config import load_check_rules

            self.row_note = say(annotate(getattr(report, "findings", None) or [],
                                         cfg=load_check_rules() or {}))
        except Exception as e:      # noqa: BLE001 - 补不上行号就不补，核对结果照出
            import sys

            print(f"[check] 补行号失败: {e!r}", file=sys.stderr, flush=True)

    @staticmethod
    def _vocabulary():
        """语义词表（同义 + 上下位），从词典页那张 `normalize_dict` 装。

        **在这里装而不是在 `bll/check/from_files.py` 里装**：那个模块有
        「按框核对一个字节都不写」的源码扫描测试，连 `db.connect` 这个字样都不许出现。
        装不上就退回纯字面比对——词表读不到不该让整次核对崩掉（铁律 6）。
        """
        from bll.check.semantics import Vocabulary

        conn = None
        try:
            from bll.store import db

            conn = db.connect()
            return Vocabulary.from_db(conn), ""
        except Exception as exc:    # noqa: BLE001 - 词表是锦上添花，读不到就比字面
            import sys

            print(f"[check] 语义词表读不到，本次按字面比: {exc!r}",
                  file=sys.stderr, flush=True)
            # **要说出来**（2026-09-15，erpf-21 离屏复现）：没登录时 db.connect() 抛 DbUnavailable，
            # 原先这里静默退回空词表按字面比，而空词表下 semantics._plain 会对每个不相等的格说
            # 「词典里也查不到这两个词的关系」——词典根本没打开却宣称查过。
            return Vocabulary(), f"这一次没用上词典页的语义词表，文字只按字面比——原因：{exc}"
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:   # noqa: BLE001 - 关不掉也不该让核对崩
                    pass


class _AiCheckWorker(QThread):
    """AI 核对（2026-09-16 用户：「ai 先看文件、理解语义，遇到数字内容分配给模块去做」）。

    线程里读文件、让模型看、按它的认法读表、跑规则——一个 Qt 控件都不碰；
    **不落库**（同按框核对）。真正的逻辑在 `bll/check/ai_review.run_ai_check`。
    """

    done = Signal(object, object, str)   # (boxes | None, AiCheckResult | None, 中文人话)

    def __init__(self, jobs: list[tuple[str, list[str]]], parent=None, *,
                 key_column: str = "") -> None:
        super().__init__(parent)
        self._jobs = jobs
        self._key_column = key_column
        self.vocab_note = ""

    def run(self) -> None:  # noqa: D102
        try:
            from bll.check.ai_review import run_ai_check
            from bll.check.from_files import read_box

            boxes = [read_box(paths, label=label) for label, paths in self._jobs]
            vocab, self.vocab_note = _BoxCheckWorker._vocabulary()   # noqa: SLF001 - 同页共用
            result = run_ai_check(boxes, vocab=vocab, key_column=self._key_column)
            self.done.emit(boxes, result, "")
        except Exception as e:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[check] AI 核对异常: {e!r}", file=sys.stderr, flush=True)
            self.done.emit(None, None, "AI 核对时出错了，请重试；若反复出现请联系管理员")


class CheckActivity(PageActivity):
    page_key = "check"
    theme_key = "check"
    page_title = "信息核对"

    def _build(self) -> None:
        #: 当前只看哪一级（""=看全部）。AI 跳转与阶段条都通过 apply_params 设它。
        self._filter = ""
        self._severities: list[str] = []
        self._run_worker: _RunCheckWorker | None = None
        self._box_worker: _BoxCheckWorker | None = None
        self._ai_worker: _AiCheckWorker | None = None
        #: 框里的文件变了但上一次还在跑：跑完再补一次（别丢掉这次改动）
        self._box_rerun_pending = False
        #: 显示已忽略的发现（v0.4.1：右键可忽略，这个开关把它们找回来看）
        self._show_dismissed = False
        #: 表格现在显示的是按框比对的结果还是库里那一次的结果
        self._showing_boxes = False
        #: 上次导入停在哪个目录（同接单页；只是省一次点击，不参与任何判定）
        self._last_import_dir = ""
        #: 测试时置 False：文件对话框与云文件夹菜单只建不弹（模态会把离屏测试卡死）
        self._exec_dialogs = True
        self._boxes: list[CheckDropBox] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        head.addStretch()
        self._filter_hint = QLabel("")
        self._filter_hint.setProperty("class", "infoText")
        head.addWidget(self._filter_hint)
        self._clear_filter_btn = QPushButton("看全部")
        set_btn_role(self._clear_filter_btn, "ghost")
        self._clear_filter_btn.clicked.connect(self._clear_filter)
        self._clear_filter_btn.hide()
        head.addWidget(self._clear_filter_btn)
        self._summary = QLabel("")
        self._summary.setProperty("class", "infoText")
        head.addWidget(self._summary)
        refresh = QPushButton("刷新")
        set_btn_role(refresh, "ghost")
        refresh.setToolTip("重读库里最近一次核对的结果（核对框里的比对是即时的，不用刷新）")
        refresh.clicked.connect(self._refresh_clicked)
        head.addWidget(refresh)
        # 订单云文件夹（2026-09-08 用户第 4 条）：核对页当场补件，不用退回接单页
        self._folder_btn = QPushButton("订单云文件夹")
        set_btn_role(self._folder_btn, "ghost")
        self._folder_btn.setToolTip("把缺的合同、料单、图纸补进当前单：落库、归档到"
                                    "客户/项目/合同号 三层、同时上云；导完自动重跑核对")
        self._folder_btn.clicked.connect(self.show_folder_menu)
        head.addWidget(self._folder_btn)
        self._dismissed_btn = QPushButton("看已忽略")
        set_btn_role(self._dismissed_btn, "muted")
        self._dismissed_btn.setToolTip("忽略过的发现不在列表里，点这里找回来看或恢复")
        self._dismissed_btn.clicked.connect(self._toggle_dismissed)
        head.addWidget(self._dismissed_btn)
        # 「AI 核对」（2026-09-16 用户：「ai 先看文件、理解语义，遇到数字内容分配给模块去做」）。
        # 拖进框自动跑的那条路仍是零 AI（即时、不花钱）；这枚按钮才叫模型，
        # AI 认单据、认列、比文字的意思，数字仍由模块算，结果不落库。
        self._ai_btn = QPushButton("AI 核对")
        set_btn_role(self._ai_btn, "outline")
        self._ai_btn.setToolTip("让 AI 先看框里的文件：认出是什么单据、哪一列是哪一样、"
                                "两份单据的文字是不是一个意思；数字仍由模块算。"
                                "AI 的意见都标「需人工核实」，不写进数据库")
        self._ai_btn.clicked.connect(self.run_ai_check)
        head.addWidget(self._ai_btn)
        # 右上角「增加核对框」（2026-09-11 用户）：三份四份一起对时两两都比
        self._add_box_btn = QPushButton("增加核对框")
        set_btn_role(self._add_box_btn, "primary")
        self._add_box_btn.setToolTip("再加一个框；框与框之间两两都会比对")
        self._add_box_btn.clicked.connect(lambda: self.add_box())
        head.addWidget(self._add_box_btn)
        layout.addLayout(head)

        #: 框里文件变动后的合并计时器（拖三份文件只跑一次）。**必须建在加框之前**
        #: ——框一建好就连着 changed → _schedule_check，计时器还没有就会炸。
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(_DEBOUNCE_MS)
        self._debounce.timeout.connect(self.run_box_check)
        #: 窗口宽度变了要重排列宽（stretch 只管最后一列，前四列的挤压得自己重算）。
        #: 防抖是因为拖窗口会连着来几十个 resizeEvent，每个都重排会卡。
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.setInterval(_FIT_DEBOUNCE_MS)
        self._fit_timer.timeout.connect(self._fit_columns)

        # 核对框一排（框多了横向滚动，不挤扁）
        self._box_area = QScrollArea()
        self._box_area.setObjectName("checkBoxArea")
        self._box_area.setWidgetResizable(True)
        self._box_area.setFrameShape(QFrame.Shape.NoFrame)
        self._box_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget()
        self._box_row = QHBoxLayout(holder)
        self._box_row.setContentsMargins(0, 0, 0, 0)
        self._box_row.setSpacing(10)
        self._box_row.addStretch()          # 框靠左排，别被拉伸成满屏一个
        self._box_area.setWidget(holder)
        self._box_area.setFixedHeight(T.px(196))
        layout.addWidget(self._box_area)
        for _ in range(_MIN_BOXES):
            self.add_box(quiet=True)

        # 总结（2026-09-11 用户：「核对功能没有出总结，很难一眼看出问题在哪里」）。
        # 摆在发现表**正上方**：一眼看见「错在哪一类、几处、举个例」，不用自己去表里翻。
        # 内容由 bll/check/engine.highlights 归组，数字与措辞全用发现本身带的，一个字不编。
        self._digest = QLabel("")
        self._digest.setProperty("class", "infoText")
        self._digest.setWordWrap(True)
        self._digest.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._digest.hide()                 # 没跑过核对就什么都不说
        layout.addWidget(self._digest)

        # 分区（2026-09-14）：实跑里 15 行发现有 9 行是「XX未提供，无法核对」的没核成条目，
        # 和真问题挤在一张表里，5 条复尺、1 条抬头被埋掉。按钮上直接写真实条数、一点就开
        # ——**不是「更多…」那种能被忽视的写法**，铁律 3 不许把问题藏没。
        # 刻意用按钮不用菜单：新增 QMenu 要过 main.py --selftest 的菜单闸门与 Win7 的
        # QMenu.exec 雷区，这里没有用菜单的理由。
        # 出「核对报告」要用的四样（每跑完一次核对就换一份）。**页面自己不算数**，
        # 全部原样来自 CheckReport 与 describe_boxes（铁律 3）。
        self._report_rules: list[str] = []
        self._report_tallies: list = []
        self._report_scope = ""
        self._report_heading = ""

        self._bucket = "todo"
        #: 人自己点过分区按钮没有。点过就不再替他挑缺省分区（见 `_pick_default_bucket`）
        self._bucket_touched = False
        bucket_row = QHBoxLayout()
        bucket_row.setSpacing(8)
        self._todo_btn = QPushButton("要处理的")
        self._todo_btn.setToolTip("核对出来的错误与提醒——真正要你看的东西")
        self._todo_btn.clicked.connect(lambda: self._set_bucket("todo"))
        self._blocked_btn = QPushButton("没核成的")
        self._blocked_btn.setToolTip("这些项根本没查成：缺任务单、缺图纸、两边没得比。"
                                     "没核成不等于没问题，只是这一次查不了")
        self._blocked_btn.clicked.connect(lambda: self._set_bucket("cannot_check"))
        self._all_btn = QPushButton("全部")
        self._all_btn.setToolTip("两样都列出来")
        self._all_btn.clicked.connect(lambda: self._set_bucket("all"))
        for b in (self._todo_btn, self._blocked_btn, self._all_btn):
            set_btn_role(b, "ghost")
            bucket_row.addWidget(b)
        # 「核对报告」（2026-09-15 用户：核对报告要出简单版，比手写范本更简洁）。
        # 出的是纯文本，直接进剪贴板——能发微信、能贴进邮件。**刻意不弹窗**：
        # QMessageBox 那条路在 PySide2 + offscreen 上必段错误（CLAUDE.md 比例注记那条），
        # Win7 版的模态关根本验不到它。
        self._report_btn = QPushButton("复制核对报告")
        self._report_btn.setToolTip("把这一次核对写成三段话——对得上的 / 要处理的 / 没核成的"
                                    "——复制到剪贴板，可以直接发出去")
        self._report_btn.clicked.connect(self._copy_report)
        set_btn_role(self._report_btn, "ghost")
        bucket_row.addWidget(self._report_btn)
        bucket_row.addStretch()

        # 「按哪一列对」（2026-09-14 用户：「是要加一个选择器，但是要提供默认选项」）。
        # 只对**通用表格比对**有意义——认得出是料单/合同/任务单时，对齐键是玻璃编号，
        # 由业务规则定死，不该让人改。所以这一组平时整个藏起来（`_key_row`）。
        # 第一项恒为「自动（猜出来的那一列）」，就是默认选项；其余是两边都有的列。
        self._key_column = ""               # ""=自动
        self._key_label = QLabel("按哪一列对：")
        self._key_label.setProperty("class", "infoText")
        self._key_box = QComboBox()
        self._key_box.setToolTip("两张表按这一列的值一一对上再逐列比。"
                                 "缺省是自动猜的那一列；猜得不对就在这里换一列。")
        self._key_box.currentIndexChanged.connect(self._on_key_column_changed)
        bucket_row.addWidget(self._key_label)
        bucket_row.addWidget(self._key_box)
        self._key_label.hide()
        self._key_box.hide()
        layout.addLayout(bucket_row)

        # 表在上、详情在下，可拖。详情条是「话看得全」的落点：最后一列虽然已经吃掉了
        # 剩余全部宽度（2026-09-16），窄窗下 127 字的说明仍看不全，tooltip 与这里是去处。
        split = QSplitter(Qt.Orientation.Vertical)
        split.setChildrenCollapsible(False)
        self._table = QTableWidget(0, len(_COLUMNS))
        self._table.setHorizontalHeaderLabels(_COLUMNS)
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.setWordWrap(False)
        mark_table(self._table)
        # **本表解除全局 320px 列宽上限**（2026-09-16）。`mark_table` 给九张表统一钉了
        # 320px，那个上限本身是对的——接单页的项目名能量到 547px，不兜着会把七列撑出
        # 视区（2026-08-29 那次事故）。但它同时夹住了**这张表最后一列**：
        # `_fill_rows` 末尾的 `resizeColumnsToContents()` 对每一列调 `resizeSection`，
        # 而 `resizeSection` 内部 `qBound(min, size, maximumSectionSize())`，
        # 于是 min(内容 1651px, 上限 320) = 320，把建表时 stretch 好的 1198px 整个盖掉。
        # 实测：调用前 [100,100,100,100,1198]，调用后 [52,151,320,235,320]，
        # 表格右边空着 520px，而 127 字的说明只看得见 24 个字。
        # 这里解除上限、改由 `_fit_columns` 逐列夹更紧的值（前四列各有显式上限，
        # 没有一列跑得飞）。**只解这一张表**——写进 `mark_table` 会一次改掉全部 19 张。
        # 注意：`setMaximumSectionSize` 传 16777215 这类大数会被 Qt **静默忽略**，
        # 只有 -1 有效（实测，PySide6 与 PySide2 一致）。
        self._table.horizontalHeader().setMaximumSectionSize(-1)
        #: 「哪份文件」那一列从中间收（真实文件名前缀常常一模一样，见 `_MiddleElide`）。
        #: delegate 存成属性，否则 PySide 那头没人持有引用会被回收掉。
        self._file_elide = _MiddleElide(self._table)
        self._table.setItemDelegateForColumn(2, self._file_elide)
        split.addWidget(self._table)

        self._detail = QLabel("选中上面任意一条，这里会把整段说明摆出来。")
        self._detail.setProperty("class", "infoText")
        self._detail.setWordWrap(True)
        self._detail.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        detail_box = QScrollArea()
        detail_box.setWidgetResizable(True)
        detail_box.setFrameShape(QFrame.Shape.NoFrame)
        detail_box.setWidget(self._detail)
        detail_box.setMinimumHeight(T.px(96))
        split.addWidget(detail_box)
        split.setStretchFactor(0, 4)
        split.setStretchFactor(1, 1)
        self._table.itemSelectionChanged.connect(self._on_row_selected)
        # 双击 = 打开那份文件并尽量停在出问题的那一处（2026-09-14 用户第 2 条）
        self._table.itemDoubleClicked.connect(self._locate_row)
        layout.addWidget(split, stretch=1)

        # 右键打开出问题的那份文件（用户反馈第 4 条）
        self._rows: list[dict] = []
        self._menu = install_row_menu(
            self._table, kind="check_finding", label="核对发现",
            row_getter=lambda i: self._rows[i] if 0 <= i < len(self._rows) else None,
            on_ask=self._ask_about, on_result=lambda s: self._hint.setText(s),
            extra=self._extend_menu)
        self._menu.ask_ai.connect(self.ask_ai)

        self._bar = HintBar()
        self._bar.navigate.connect(self.navigate)
        layout.addWidget(self._bar)

        self._hint = QLabel("把要对的单据拖进上面的核对框，放下就自动核对。")
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)
        #: 转圈：核对跑着的时候在提示条左边转（2026-09-15 用户「加载的时候要有转圈的动画」）。
        #: 读一份 20MB 图纸十几秒，此前屏幕上只有一行不会动的「正在读…」。
        self._busy = BusyHintRow(self._hint)
        layout.addWidget(self._busy)
        wire_button_cursors(self)

    # ---- 核对框 ----

    def add_box(self, *, quiet: bool = False) -> CheckDropBox:
        """加一个核对框。返回新框（测试与 AI 都可能要拿它）。"""
        box = CheckDropBox(f"核对框 {len(self._boxes) + 1}", self)
        box.changed.connect(self._schedule_check)
        box.clicked.connect(lambda b=box: self.show_box_menu(b))
        self._boxes.append(box)
        # 插在末尾那根 stretch 之前——直接 addWidget 会排到 stretch 后面，看着像没加上
        self._box_row.insertWidget(self._box_row.count() - 1, box)
        wire_button_cursors(box)
        if not quiet:
            self._hint.setText(f"已加到 {len(self._boxes)} 个核对框；"
                               "框与框之间两两都会比对。")
        return box

    def remove_box(self, box: CheckDropBox) -> str:
        """去掉一个框。**至少留两个**——少于两个就没有「框对框」这回事了。"""
        if len(self._boxes) <= _MIN_BOXES:
            said = f"至少要留 {_MIN_BOXES} 个核对框，不能再少了。"
            self._hint.setText(said)
            return said
        self._boxes.remove(box)
        self._box_row.removeWidget(box)
        box.setParent(None)
        box.deleteLater()
        for i, b in enumerate(self._boxes, start=1):
            b.set_title(f"核对框 {i}")
        self._schedule_check()
        said = f"已去掉一个框，现在有 {len(self._boxes)} 个。"
        self._hint.setText(said)
        return said

    def _refresh_clicked(self) -> None:
        """「刷新」= 回到库里那一次的结果。框里有东西时顺手再比一遍。"""
        self._showing_boxes = False
        self.refresh()
        if any(b.paths() for b in self._boxes):
            self._schedule_check()

    def _schedule_check(self) -> None:
        """框里的文件变了：隔一拍再跑，把连续拖入合并成一次。"""
        self._debounce.start()

    def run_box_check(self) -> str:
        """按框核对一次。返回中文人话（AI 走这条路时这句会回灌给模型）。"""
        jobs = [(b.title(), b.paths()) for b in self._boxes if b.paths()]
        if not jobs:
            self._showing_boxes = False
            self._clear_report_state()
            self._hint.setText("核对框都是空的。把要对的单据拖进框里，放下就自动核对。")
            self.refresh()
            return "核对框都是空的，没有可核对的文件。"
        if self._box_worker is not None:
            self._box_rerun_pending = True     # 上一次还在跑，跑完再补一次，不丢这次改动
            return "上一次按框核对还在跑，等它跑完会自动再对一遍。"
        for b in self._boxes:
            if b.paths():
                b.show_reading()
        self._hint.setText("正在读这些文件并逐项比对…")
        self._busy.set_busy(True)
        self._box_worker = _BoxCheckWorker(jobs, self, key_column=self._key_column)
        self._box_worker.done.connect(self._on_box_checked)
        self._box_worker.finished.connect(self._clear_box_worker)
        self._box_worker.start()
        return "已开始按核对框比对，比完会在下面列出结果。"

    def _clear_report_state(self) -> None:
        """把「出报告要用的那四样」清干净（2026-09-16）。

        用户报「什么都不放会出现两框逐片对账」的另一半就在这里：这四样只在**跑出
        一次结果**时被换掉，从没有人在「这一次没有结果」时清过。于是把框里的文件
        拿掉之后，表格空了、`_rows` 空了，而 `_report_rules` 还是上一次按框核对那
        14 条——点「复制核对报告」出来的是一份抬头写着「按框核对」、比的是
        「核对框 1：料单 1 份（75 行）」、第一节点名「两框逐片对账…跑完没报问题」的
        **干净报告**，而框里此刻什么都没放。

        比留着旧发现更糟的是：`_rows` 已经空了，第二、三节于是全空，只剩第一节那份
        「12 条规则跑完没报问题」——**残留状态恰好只留下了报喜的那一半**。
        清空之后 `_copy_report` 的守卫会如实说「还没有核对结果，出不了报告」。
        """
        self._report_rules = []
        self._report_tallies = []
        self._report_scope = ""
        self._report_heading = ""

    def _clear_box_worker(self) -> None:
        # 接的是 QThread.finished，**成功与失败两条路都会到这里**——
        # 只在 _on_box_checked 的成功分支停圈的话，读不出来时圈会一直转。
        # 后面那个「跑完再补一次」会重新开圈，所以这里先停是对的。
        self._box_worker = None
        self._busy.set_busy(False)
        if self._box_rerun_pending:
            self._box_rerun_pending = False
            self._schedule_check()

    def _on_box_checked(self, boxes, report, error: str) -> None:
        if report is None:
            self._hint.setText(error or "按框核对没有出结果。")
            return
        from bll.check.from_files import describe_boxes

        filled = [b for b in boxes if b.files]
        for widget in self._boxes:
            box = next((b for b in boxes if b.label == widget.title()), None)
            if box is None:
                continue
            widget.set_result(box.summary_text(),
                              [(f.name, f.note) for f in box.files])

        self._showing_boxes = True
        self._sync_key_selector(boxes)
        self._report_rules = list(report.checked_rules)
        self._report_tallies = list(getattr(report, "tallies", []) or [])
        self._report_scope = describe_boxes(boxes)
        self._report_heading = "核对报告 · 按框核对"
        self._show_findings([f.model_dump() for f in report.findings])
        # 右上角只说「这是谁跑的」，**结论归结论区一处说**（2026-09-14）：
        # 原先这里写「通过」、正下方写「6 处提醒」，同屏打架，而「通过」只表示没有 error
        self._summary.setText(f"按框核对 · {len(filled)} 个框")
        self._summary.setToolTip("这一次用的是：" + describe_boxes(boxes))
        # **不落库**要说在明处：人会拿这一页当台账，得知道这些发现关页就没了。
        # 这句从句尾提到句首——原先它排在 report.summary 与输入清单后面，
        # 是一行 13px 灰字里最要紧、却最容易被漏掉的一句。
        # 词表没装上要说在提示条上（2026-09-15）：没登录时词典打不开，文字只按字面比，
        # 而语义规则的措辞会像查过词典一样——人得知道这一次没查
        vocab_note = str(getattr(self._box_worker, "vocab_note", "") or "")
        # 行号补得怎么样也说在明处：有几条查不到行号是常态（缺件说明、跨框合成出处
        # 本来就不指向某一行），但人得看得出「这一次到底有没有查」（铁律 3）
        row_note = str(getattr(self._box_worker, "row_note", "") or "")
        self._hint.setText(
            "按框比对是即时的，不写进数据库（要留档请用「订单云文件夹」把这一单导进去）。"
            f"这一次用的是：{describe_boxes(boxes)}"
            + (f"　{row_note}" if row_note else "")
            + (f"　{vocab_note}" if vocab_note else ""))
        self._bar.hide()

    # ---- AI 核对（2026-09-16）：AI 先看、模块算 ----

    def run_ai_check(self) -> str:
        """让 AI 看框里的文件一次。返回中文人话（测试也拿它当返回值）。"""
        jobs = [(b.title(), b.paths()) for b in self._boxes if b.paths()]
        if not jobs:
            said = "核对框都是空的，AI 没有可看的文件。把要对的单据拖进框里再点「AI 核对」。"
            self._hint.setText(said)
            return said
        if self._ai_worker is not None:
            said = "上一次 AI 核对还在跑，请稍等。"
            self._hint.setText(said)
            return said
        if self._box_worker is not None:
            said = "自动核对还在跑，等它跑完再点「AI 核对」。"
            self._hint.setText(said)
            return said
        for b in self._boxes:
            if b.paths():
                b.show_reading()
        self._hint.setText("AI 正在看这些文件：认单据、认列、比文字的意思；数字交给模块算……"
                           "要十几秒到一分钟。")
        self._busy.set_busy(True)
        self._ai_btn.setEnabled(False)
        self._ai_worker = _AiCheckWorker(jobs, self, key_column=self._key_column)
        self._ai_worker.done.connect(self._on_ai_checked)
        self._ai_worker.finished.connect(self._clear_ai_worker)
        self._ai_worker.start()
        return "已开始 AI 核对，比完会在下面列出结果。"

    def _clear_ai_worker(self) -> None:
        # 接的是 QThread.finished：成功与失败两条路都到这里，圈才停得下来
        self._ai_worker = None
        self._ai_btn.setEnabled(True)
        if self._box_worker is None:
            self._busy.set_busy(False)

    def _on_ai_checked(self, boxes, result, error: str) -> None:
        if result is None or getattr(result, "report", None) is None:
            self._hint.setText(error or "AI 核对没有出结果。")
            return
        from bll.check.from_files import describe_boxes

        vocab_note = str(getattr(self._ai_worker, "vocab_note", "") or "")
        # 表格、总结、报告四样全走按框核对那条路（口径只有一份）；下面只补 AI 那几句
        self._on_box_checked(boxes, result.report, "")
        self._report_heading = "核对报告 · AI 核对"
        ai_lines = result.describe_lines()
        self._report_scope = describe_boxes(boxes) + "。" + ai_lines[0]
        current = self._digest.text()
        self._digest.setText(chr(10).join(ai_lines + ([current] if current else [])))
        self._digest.show()
        filled = [b for b in boxes if b.files]
        self._summary.setText(f"AI 核对 · {len(filled)} 个框")
        self._hint.setText(
            ("AI 这一步没成：" + result.error + " 下面的结果全是模块算的。" if not result.ok
             else "AI 的意见都标着「需人工核实」，数字全部由模块算。")
            + "结果不写进数据库。"
            + (f"　{vocab_note}" if vocab_note else ""))

    # ---- 点框：从哪儿选文件 ----

    def show_box_menu(self, box: CheckDropBox | None = None):
        """点了某个框：给「从哪儿选文件」的选项。返回菜单（测试查项目用）。

        `box=None` 时用第一个框——`main.py --selftest` 的菜单闸门要能零参数把这个菜单
        **真的 exec 一遍**（Win7 那次「点了没反应」就是栽在模态菜单从没被真正调用过，
        见 main.py 的 `_selftest_menus`）。
        """
        from PySide6.QtWidgets import QMenu

        box = box or self._boxes[0]
        ctx = self.order_context()
        has_order = ctx.get("order_id") is not None
        menu = QMenu(self)
        # 排在最前：按**库里**这一单名下的文件挑，只在云端的也拉得回来。
        # 2026-09-11 用户报「核对功能没法从云数据库里拉文件」——查实核对页从头到尾没有
        # 一行走云端，三条挑文件的路全是在本机目录里翻，而真库 79 份文件里 78 份
        # 本机根本没有实体（都在 OSS 上）。别的路照旧留着，它们各有各的用处。
        act = menu.addAction("从这一单的文件里选（含云端）")
        act.setEnabled(has_order)
        act.setToolTip("按库里这一单名下的文件挑；只在云端的会先拉回本机再读"
                       if has_order else "还没锁定合同号——先到接单页锁定这一单")
        act.triggered.connect(lambda _=False: self._pick_from_order_files(box))
        # 2026-09-15 删掉三条走本机归档目录的路（用户「所有链接本地盘的接口全都弃用」）：
        # 「从本机备份文件夹里选」「从已链接的客户文件夹里选」「在文件管理器里打开当前单文件夹」。
        # 留下的两条是**人当场从电脑上选**——那不是「链接本地盘」，是正当的输入口。
        for text, handler, tip in (
                ("从电脑上选文件…", self._pick_from_any_folder,
                 "从电脑上挑一份或几份要对的文件"),
                ("整个文件夹都放进来…", self._pick_whole_folder,
                 "选一个文件夹，把里面认得出的单据一次全收进这个框")):
            a = menu.addAction(text)
            a.setToolTip(tip)
            a.triggered.connect(lambda _=False, h=handler, b=box: h(b))
        menu.addSeparator()
        a = menu.addAction("清空这个框")
        a.setEnabled(bool(box.paths()))
        a.triggered.connect(lambda _=False, b=box: b.clear_files())
        a = menu.addAction("去掉这个框")
        a.setEnabled(len(self._boxes) > _MIN_BOXES)
        a.triggered.connect(lambda _=False, b=box: self.remove_box(b))
        if self._exec_dialogs:
            menu.exec(box.mapToGlobal(box.rect().bottomLeft()))
        return menu

    def _pick_from_any_folder(self, box: CheckDropBox) -> str:
        return self._pick_files(box, self._last_import_dir)

    def order_file_rows(self) -> list[dict]:
        """当前单名下、**库里**登记的单据文件（不含导出产物与台账）。只要列表；要原因用下面那个。"""
        rows, _why = self.order_file_rows_or_why()
        return rows

    def order_file_rows_or_why(self) -> tuple[list[dict], str]:
        """同上，多回一句「为什么列不出来」。

        **空列表不等于「没有文件」**（2026-09-15）：公司库要登录才连（`db.company_db_login_gate`），
        没登录时 `db.connect()` 抛 DbUnavailable，原先这里 `except OSError: return []`，
        上层就对着一张根本没打开的库说「名下库里还没有登记任何单据文件」。当天用户在格式页
        报的「读不了文件」就是这一类错话（那边已改），核对页同一条路一并改：
        连不上库的原因原样带给用户（铁律 6）。

        认的是 `files` 表而不是某个目录——这条路因此不受「归档目录对不上」影响
        （改过客户名/项目名、换号没搬目录、数据盘从 D 换到 E 都一样），
        也是唯一一条能看见**只在云端**那些文件的路。
        """
        ctx = self.order_context()
        oid = ctx.get("order_id")
        if oid is None:
            return [], ""
        from bll.store import blobs, db
        from bll.store.customer_overview import DOC_KIND_ZH

        try:
            conn = db.connect()
        except OSError as exc:
            return [], f"列不出这一单的文件——{exc}"
        try:
            rows = [dict(r) for r in conn.execute(
                "SELECT id, src_path, archive_path, oss_key, kind, doc_kind"
                " FROM files WHERE order_id = ? AND doc_kind NOT IN ('export', 'ledger')"
                " ORDER BY id", (int(oid),))]
        finally:
            conn.close()
        from pathlib import Path

        for r in rows:
            raw = str(r.get("archive_path") or r.get("src_path") or "")
            r["name"] = Path(raw.replace("\\", "/")).name or "（无文件名）"
            r["kind_zh"] = DOC_KIND_ZH.get(str(r.get("doc_kind") or ""),
                                           str(r.get("doc_kind") or "")) or "未分类"
            # 「在哪儿」三种说法（2026-09-15 收口）：本机缓存 = 已经取回来过、点了马上能用；
            # 云端 = 要现取；还没上云 = 只在导入它的那台机器上。**不再探本机两列路径**
            # （原先按 archive_path / src_path is_file() 标「本机备份」——那是按本机目录下结论，
            # 用户「所有链接本地盘的接口全都弃用」）。这只是给人看的标注，真取件一律走 materialize。
            r["cached"] = blobs.is_cached(r)
            r["backup"] = not str(r.get("oss_key") or "").strip()
            r["local"] = r["cached"]
        return rows, ""

    def _pick_from_order_files(self, box: CheckDropBox) -> str:
        """「从这一单的文件里选（含云端）」：按库里的记录挑，只在云端的先拉回来再读。"""
        from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QLabel,
                                       QListWidget, QVBoxLayout)

        ctx = self.order_context()
        no = str(ctx.get("order_no") or "")
        if ctx.get("order_id") is None:
            said = ("还没锁定合同号，不知道该看哪一单的文件。"
                    "先到接单页在检索栏填上合同号（或点某一行订单），再回来选。")
            self._hint.setText(said)
            return said
        rows, why = self.order_file_rows_or_why()
        if why:
            # 库没打开（多半是没登录）——这不是「没有文件」，是「看不到」，两句话不能混。
            # 指路统一指到设置页「账号与权限」（与顶栏、db.connection_status 同一个出口）
            self._hint.setText(why)
            self._bar.show_hint(why, action="去设置页登录", page="settings", kind="warn")
            return why
        if not rows:
            said = (f"合同号「{no}」名下库里还没有登记任何单据文件。"
                    "先在接单页把文件导进来，或用下面那几条从文件夹里挑。")
            self._hint.setText(said)
            return said
        if not self._exec_dialogs:
            return f"{len(rows)} 份可选。"

        dlg = QDialog(self)
        dlg.setWindowTitle(f"从这一单的文件里选（放进「{box.title()}」）")
        v = QVBoxLayout(dlg)
        n_cloud = sum(1 for r in rows if not r["local"])
        tail = f"，其中 {n_cloud} 份本机没有、要从云端拉回来" if n_cloud else ""
        v.addWidget(QLabel(f"合同号「{no}」名下共 {len(rows)} 份{tail}。可多选："))
        lst = QListWidget()
        lst.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        for r in rows:
            if r["cached"]:
                where = "本机缓存"
            elif r.get("oss_key"):
                where = "云端"
            else:
                where = "还没上云（只在导入它的那台机器上）"
            lst.addItem(f"{r['kind_zh']}　{r['name']}　（{where}）")
        lst.setCurrentRow(0)
        v.addWidget(lst)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("放进核对框")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        v.addWidget(buttons)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            self._hint.setText("没有选择文件。")
            return "没有选择文件。"
        picked = [rows[i.row()] for i in lst.selectedIndexes()]
        if not picked:
            self._hint.setText("没有选择文件。")
            return "没有选择文件。"
        return self._take_order_files(box, picked)

    def _take_order_files(self, box: CheckDropBox, rows: list[dict]) -> str:
        """把库里选中的这几份文件拉到本机再放进框。拉不回来的**如实点名**（铁律 3）。"""
        from bll.store import blobs, db

        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库，取不了文件：{exc}"
            self._hint.setText(said)
            return said
        paths: list[str] = []
        failed: list[str] = []
        try:
            for r in rows:
                try:
                    local, why = blobs.ensure_local(conn, r)
                except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
                    import sys

                    print(f"[check] 取文件失败 {r.get('id')}: {exc!r}", file=sys.stderr, flush=True)
                    local, why = "", "取这份文件时出错了，请重试"
                if local:
                    paths.append(local)
                else:
                    failed.append(f"{r['name']}（{why or '找不到实体'}）")
        finally:
            conn.close()
        if not paths:
            said = "选中的文件一份都没取回来：" + "；".join(failed)
            self._hint.setText(said)
            return said
        said = self._take(box, paths)
        if failed:
            said += f"　另有 {len(failed)} 份没取回来：" + "；".join(failed)
            self._hint.setText(said)
        return said

    def _pick_files(self, box: CheckDropBox, start_dir: str) -> str:
        from PySide6.QtWidgets import QFileDialog

        if not self._exec_dialogs:
            return ""
        paths, _flt = QFileDialog.getOpenFileNames(
            self, f"选择要放进「{box.title()}」的文件", start_dir, _IMPORT_FILTER)
        if not paths:
            self._hint.setText("没有选择文件。")
            return "没有选择文件。"
        from pathlib import Path

        self._last_import_dir = str(Path(paths[0]).parent)
        return self._take(box, paths)

    def _pick_whole_folder(self, box: CheckDropBox) -> str:
        from PySide6.QtWidgets import QFileDialog

        if not self._exec_dialogs:
            return ""
        folder = QFileDialog.getExistingDirectory(
            self, f"选一个文件夹放进「{box.title()}」", self._last_import_dir)
        if not folder:
            self._hint.setText("没有选择文件夹。")
            return "没有选择文件夹。"
        self._last_import_dir = folder
        return self._take(box, [folder])

    def _take(self, box: CheckDropBox, paths: list[str]) -> str:
        _n, said = box.add_paths(paths)
        self._hint.setText(said)
        return said

    # ---- 跑库里那一单的核对（补件之后用；AI 的 run_check 工具走 bll 同一条路） ----

    def run_check(self, order_id: int | None = None) -> str:
        """发起一次**按库里那一单**的核对。返回中文人话——AI 走这条路时会回灌给模型。

        页面上已经没有「跑核对」按钮了（2026-09-11 用户），但这条路留着：
        「订单云文件夹」补件之后必须重跑，不重跑界面上还是补件之前的发现。
        跑在工作线程里，所以这里只返回「已开始」，**不假装同步完成**（铁律 3）。
        """
        if self._run_worker is not None:
            return "上一次核对还在跑，等它跑完再来。"
        self._hint.setText("正在重新核对这一单：先补任务单归属，再逐条跑规则。")
        self._busy.set_busy(True)
        self._run_worker = _RunCheckWorker(order_id, self)
        self._run_worker.done.connect(self._on_checked)
        self._run_worker.finished.connect(self._clear_run_worker)
        self._run_worker.start()
        return "已开始重新核对，跑完会在核对页列出结果。"

    def _clear_run_worker(self) -> None:
        self._run_worker = None
        self._busy.set_busy(False)

    # ---- 订单云文件夹（2026-09-08 用户第 4 条） ----

    def show_folder_menu(self):
        """「订单云文件夹」的选项。没锁定单号时不弹菜单，如实说并指路（铁律 3）。"""
        from PySide6.QtWidgets import QMenu

        ctx = self.order_context()
        if ctx.get("order_id") is None:
            said = ("还没锁定合同号，不知道该把文件导到哪一单。"
                    "先到接单页在检索栏填上合同号（或点某一行订单），再回来导。")
            self._hint.setText(said)
            self._bar.show_hint(said, action="去接单页", page="orders", kind="warn")
            return None
        # 手工 QMenu，不用 setMenu（Qt 会画三角箭头，违反铁律 5；同接单页「导入资料」）
        menu = QMenu(self)
        # 2026-09-15 只剩「导入文件到这一单」：「从已链接的客户文件夹里选」（系统翻本机 / 共享盘目录树）
        # 与「打开这一单的文件夹」（本机归档目录）都是链接本地盘的接口，用户拍板全部弃用
        for text, handler in (("导入文件到这一单", self._import_from_disk),):
            act = menu.addAction(text)
            act.triggered.connect(lambda _=False, h=handler: h())
        if self._exec_dialogs:
            menu.exec(self._folder_btn.mapToGlobal(
                self._folder_btn.rect().bottomLeft()))
        return menu

    def _import_from_disk(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        if not self._exec_dialogs:
            return
        paths, _flt = QFileDialog.getOpenFileNames(
            self, "选择要补进这一单的资料", self._last_import_dir, _IMPORT_FILTER)
        if not paths:
            self._hint.setText("没有选择文件。")
            return
        from pathlib import Path

        self._last_import_dir = str(Path(paths[0]).parent)
        self.import_paths(paths)

    def import_paths(self, paths: list[str]) -> str:
        """把文件导进当前单（与接单页同一条路），导完重跑核对。返回中文结果。

        重跑是要紧的一步：补了件不重跑，界面上还是补件之前的发现，人会以为没修好。

        **重跑的是文件真正落到的那一单**（2026-09-08 审出来的）：合同不认传进去的 order_id，
        它按合同上的合同号自己找单（`importer._import_contract`，口径 5），而 ERPF 自建单的
        单号是 JX / LS 号，与纸面合同号不是一个号段——所以导合同十有八九落在另一张单上。
        照着当前单号盲目重跑，等于对一张什么都没收到的单跑核对，还报「补件成功」。
        """
        from bll.sources.importer import import_paths as do_import, landed_orders
        from bll.store import db

        ctx = self.order_context()
        oid = ctx.get("order_id")
        if oid is None:
            said = "还没锁定合同号，先到接单页锁定这一单再导。"
            self._hint.setText(said)
            return said
        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库：{exc}"
            self._hint.setText(said)
            return said
        try:
            res, said, parsed_any = do_import(
                conn, paths, customer=str(ctx.get("customer") or ""),
                order_id=int(oid), order_no=str(ctx.get("order_no") or ""))
        finally:
            conn.close()
        self._hint.setText(said)
        self.notify_stage_changed()
        if parsed_any:
            # 只跑收到了单据的那一单，别把全库再跑一次；合同另落一单时跑的是它落到的那一单
            landed = landed_orders(res)
            target = int(oid) if int(oid) in landed else (landed[0] if landed else int(oid))
            said += " " + self.run_check(target)
            self._hint.setText(said)
        else:
            self._bar.show_hint("这批文件没有解析出可核对的内容（只登记了档案）。",
                                kind="warn")
        return said

    def _on_checked(self, run_id, said: str) -> None:
        self._showing_boxes = False
        self.refresh()
        self._hint.setText(said)
        self.notify_stage_changed()

    # ---- 表格 ----

    def refresh(self) -> None:
        """读库里最近一次核对的结果。按框比对正显示着时不动表格（别把结果冲掉）。"""
        if self._showing_boxes:
            return
        try:
            from bll.store import db

            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{exc}")
            return
        try:
            run = conn.execute(
                "SELECT id, started_at, passed, summary, checked_rules_json,"
                " inputs_json FROM check_runs ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if run is None:
                # 库里一次核对记录都没有：**报告状态也要跟着空**，否则这一页会拿
                # 上一次按框核对的规则名单出一份报告（见 `_clear_report_state`）。
                self._clear_report_state()
                self._hint.setText("")
                self._bar.show_hint(
                    "还没有核对记录。把要对的单据拖进上面的核对框，放下就自动核对；"
                    "也可以先把单据导进某一单再核对。",
                    action="去导入单据", page="chat", params={"focus": "import"})
                self._table.setRowCount(0)
                self._rows = []
                self._severities = []
                return
            wanted = 1 if self._show_dismissed else 0
            findings = conn.execute(
                "SELECT id, file_id, severity, rule_id, where_text, message,"
                " expected, actual"
                " FROM check_findings WHERE check_run_id = ? AND dismissed = ?"
                " ORDER BY CASE severity WHEN 'error' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END, id",
                (run["id"], wanted),
            ).fetchall()
            n_dismissed = conn.execute(
                "SELECT COUNT(*) FROM check_findings WHERE check_run_id = ?"
                " AND dismissed = 1", (run["id"],)).fetchone()[0]
        finally:
            conn.close()

        from bll.check.rules import rule_title

        rules = json.loads(run["checked_rules_json"] or "[]")
        # 汇总行也把规则名翻成中文列出来（第 9 条：不知道触发了什么规则）
        names = "、".join(rule_title(r) for r in rules[:6])
        more = f" 等 {len(rules)} 条" if len(rules) > 6 else ""
        # 右上角只说「什么时候、按什么跑的」；**结论归结论区一处说**（2026-09-14）
        self._report_rules = list(rules)
        # **按库里那一单核对没有计数**：`CheckTally` 不落库（共库上 erpf_app 没有
        # ALTER 权限，给 check_runs 加列会让所有客户端连不上库）。报告第一节因此
        # 只会说「跑完没报问题」——这是如实的，不许反推成「都对」。
        self._report_tallies = []
        self._report_scope = self._describe_run_inputs(run) or ""
        self._report_heading = f"核对报告 · 按库里这一单核对 · {run['started_at']}"
        self._summary.setText(
            f"{run['started_at']} · 按库里这一单核对 · 查了 {len(rules)} 条规则")
        # tooltip 两段：查了什么规则（第 9 条那层）+ 拿什么单据跑的（输入清单）。
        # **追加不替换**——规则名那半是先交付的功能。
        tip = f"这一次查了：{names}{more}" if names else ""
        tip_inputs = self._describe_run_inputs(run)
        if tip_inputs:
            tip = f"{tip}{chr(10)}{tip_inputs}" if tip else tip_inputs
        self._summary.setToolTip(tip)

        self._show_findings([dict(f) for f in findings])
        if self._show_dismissed:
            self._hint.setText(f"这里是被忽略的 {len(findings)} 条发现——"
                               "右键可以恢复显示。" if findings
                               else "没有被忽略的发现。")
        else:
            base = run["summary"] or (f"共 {len(findings)} 条发现。" if findings
                                      else "查过的规则都没挑出毛病。")
            if n_dismissed:
                base += f"　另有 {n_dismissed} 条已忽略（点「看已忽略」查看）。"
            self._hint.setText(base)

    def _show_findings(self, rows: list[dict]) -> None:
        """把一批发现摆进表格，并在表上方出一段总结。
        按框比对与按库核对共用这一份（列与总结的口径都只有一份）。"""
        from bll.check.present import location_cells, sort_findings, where_tooltip
        from bll.check.rules import rule_desc, rule_title

        # 行序按要紧程度（2026-09-16）：按框那条路的原序是**规则注册表顺序**，
        # 一条错误能排在九条「任务单未提供」下面；按库那条是 SQL 的 ORDER BY severity。
        # 同一张表两副面孔，这本身就是用户说的「紊乱」的一部分。
        rows = sort_findings(rows)
        self._fill_digest(rows)
        self._rows = rows
        self._severities = [str(row.get("severity") or "") for row in rows]
        self._table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            rid = str(row.get("rule_id") or "")
            where = str(row.get("where_text", row.get("where", "")) or "")
            src = str(row.get("source_ref", row.get("source_file", "")) or "")
            at_file, at = location_cells(
                where, source_file=src, severity=str(row.get("severity") or ""),
                at_hint=str(row.get("at_hint") or ""),
                at_where=str(row.get("at_where") or ""))
            values = (
                _SEVERITY_ZH.get(row.get("severity"), row.get("severity") or ""),
                rule_title(rid), at_file, at, row.get("message", ""),
            )
            for c, value in enumerate(values):
                item = QTableWidgetItem(str(value if value is not None else ""))
                if c == 1:
                    # 中文给人看，原 id 留在数据里供筛选与追溯。
                    # tooltip 只给中文说明——「（规则 area-formula）」那半是给写规则的人看的，
                    # 受众是运营，技术词收进 UserRole 就够（2026-09-14）。
                    item.setData(Qt.ItemDataRole.UserRole, rid)
                    item.setToolTip(rule_desc(rid) or rule_title(rid))
                elif c in (2, 3):
                    # 缩写过的东西必须有地方看到全貌，否则就是把信息藏了（铁律 3）
                    item.setToolTip(where_tooltip(where, source_file=src) or str(value))
                else:
                    # 每一格都给 tooltip：窄窗下最后一列仍可能被截，全文要有去处
                    item.setToolTip(str(value or ""))
                self._table.setItem(r, c, item)
        # **这里原先是 `resizeColumnsToContents()`**——它把最后一列也一并 resize，
        # 被全局 320px 上限夹住，于是把建表时 stretch 好的宽度整个盖掉（见 `_build`
        # 里那段留档）。现在只量前四列、最后一列留给 stretch，由 `_fit_columns` 做。
        self._pick_default_bucket()
        self._refresh_visibility()
        self._on_row_selected()

    def _pick_default_bucket(self) -> None:
        """人没点过分区按钮时，替他挑一个**表里有东西**的分区（2026-09-16）。

        缺省是「要处理的」，而真实一跑里这一格常常是 0 条（12 条发现里 8 条是
        「没核成」）——于是人打开看到的是一张空表，三个分区按钮里两个还被
        `setEnabled(False)` 置灰，看上去就是「一个位置都没列出来」。
        有要处理的就停在要处理的，一条都没有就退到「全部」。
        **人点过一次分区按钮就再不替他做主**（`_bucket_touched`）。
        """
        if getattr(self, "_bucket_touched", False):
            return
        if not self._severities:
            # 一条发现都没有时**不动分区**。空结果不该把人挪到别的分区去——
            # 而且这里一动，下一次真有发现时看到的就是上一次空跑留下的那个分区。
            return
        from bll.check.present import count_buckets

        n = count_buckets([{"severity": s} for s in self._severities], cfg=self._cfg())
        self._bucket = "todo" if n["todo"] else "all"

    @staticmethod
    def _cfg() -> dict:
        """现读核对配置。**分区判定的三处必须用同一份**——`_refresh_visibility` 的
        `bucket_of`、`_sync_bucket_buttons` 的 `count_buckets`、`_pick_default_bucket`
        原先都不传 cfg，而 `_fill_digest` 传了；现场改过 `presentation.triage` 之后
        按钮上的条数、实际过滤、总结区三者会各说各话。配置坏了用缺省，不让页面白屏。
        """
        try:
            from bll.config import load_check_rules

            return load_check_rules() or {}
        except Exception:       # noqa: BLE001 - 铁律 6：细节进日志，界面不炸
            return {}

    def _on_row_selected(self) -> None:
        """选中哪一条，详情条就把那一条摆全。

        表格不折行，而最长一条说明 208 字——窄窗下必然看不全，
        所以「看全」这件事有一个固定的去处。分段用中文词加全角冒号，
        不用 `-`/`*` 做项目符号（铁律 5 纯文字）。
        """
        rows = self._table.selectionModel().selectedRows() if self._table.selectionModel() else []
        idx = rows[0].row() if rows else self._table.currentRow()
        if not (0 <= idx < len(self._rows)):
            self._detail.setText("选中上面任意一条，这里会把整段说明摆出来。")
            return
        from bll.check.present import location_cells
        from bll.check.rules import rule_desc, rule_title

        row = self._rows[idx]
        rid = str(row.get("rule_id") or "")
        where = str(row.get("where_text", row.get("where", "")) or "")
        src = str(row.get("source_ref", row.get("source_file", "")) or "")
        # 与表里那两格同一份口径（2026-09-16）——同一条发现在表里写「本次没有」、
        # 在详情条里写另一句话，人会以为是两回事
        at_file, at = location_cells(where, source_file=src,
                                     severity=str(row.get("severity") or ""),
                                     at_hint=str(row.get("at_hint") or ""),
                                     at_where=str(row.get("at_where") or ""))
        bits = [f"怎么回事：{row.get('message') or '未提供'}"]
        if row.get("expected"):
            bits.append(f"应该是：{row['expected']}")
        if row.get("actual") and str(row.get("actual")) != "未提供":
            bits.append(f"实际是：{row['actual']}")
        at_line = "　".join(x for x in (at_file, at) if x)
        bits.append(f"在哪儿：{at_line or '这一条没有记下具体出处'}")
        if rule_desc(rid):
            bits.append(f"这条在查什么：{rule_desc(rid)}")
        bits.append(f"怎么办：{self._locate_hint(row)}")
        self._detail.setText("\n".join(bits))
        self._detail.setToolTip(rule_title(rid))

    @staticmethod
    def _locate_hint(row: dict) -> str:
        """详情条最后那句「怎么办」。**只看文件名后缀，不碰磁盘不查库**
        ——它随每次选中行触发，不能在这里做 IO。真正的定位在 `_locate_row`。"""
        from pathlib import Path

        raw = str(row.get("source_ref") or row.get("source_file") or "").strip()
        if not raw:
            return "这一条没有记下是哪份文件，只能自己去订单文件夹里翻。"
        suffix = Path(raw).suffix.lower()
        if suffix in (".xls", ".xlsx", ".xlsm"):
            return "双击这一行，我把这份表打开，能定位到哪一行就停在哪一行。"
        if suffix == ".pdf":
            return "双击这一行，我把这份 PDF 打开，知道页码就停在那一页。"
        if suffix == ".dxf":
            return "双击这一行打开图纸，我把视野挪到那个图号上；图上没画出来的会如实说。"
        if suffix == ".dwg":
            return "这是 DWG，只能用电脑上的 CAD 打开，定位不到具体位置。"
        if suffix in (".png", ".jpg", ".jpeg", ".bmp", ".webp"):
            return "这是图片或扫描件，标不出具体位置；要逐格核对请去格式页。"
        return "双击这一行，我把这份文件打开。"

    def _locate_row(self, item=None) -> str:
        """双击一条发现：打开那份文件，能定位到哪一层就停在哪一层。

        每一步降级都如实写进底栏——**点了没反应是最糟的表现**（铁律 6）。
        """
        idx = item.row() if item is not None else self._table.currentRow()
        if not (0 <= idx < len(self._rows)):
            return ""
        row = self._rows[idx]
        conn = None
        try:
            if row.get("id") is not None:
                from bll.store import db

                conn = db.connect()
            from bll.check.locate import plan_for
            from bll.config import load_check_rules

            plan = plan_for(row, conn, cfg=load_check_rules() or {})
        except OSError as exc:
            said = f"打不开数据库：{exc}"
            self._hint.setText(said)
            return said
        finally:
            if conn is not None:
                conn.close()

        if not plan.ok:
            self._hint.setText(plan.said)
            return plan.said
        said = plan.said + self._open_plan(plan)
        self._hint.setText(said)
        return said

    def _open_plan(self, plan) -> str:
        """照计划打开。返回补充说明（打不开时说为什么）。"""
        from bll.files_open import open_at_page, open_file

        if plan.kind == "excel":
            params = {"path": plan.path, "file_id": plan.file_id}
            if plan.sheet_name:
                params["sheet"] = plan.sheet_name
            if plan.row_no and plan.depth == "row":
                params["row"] = plan.row_no
            self.go("excel", params)
            return ""
        if plan.kind == "pdf" and plan.page:
            # 内置预览优先（能停页）；Win7 版没有 QtPdf，`ok` 为 False 时退外部。
            # 外部那条只有 Edge 认页码，认不了就整份打开并把页码写进那句中文
            # ——`open_at_page` 里已有这套降级，不在这里重写。
            from ui.widgets.pdf_viewer import PdfPreviewDialog

            dlg = PdfPreviewDialog(plan.path, self, page=plan.page)
            if dlg.ok:
                dlg.exec()
                return ""
            ok, note = open_at_page(plan.path, plan.page)
            return "" if ok else f"　{note}"
        if plan.kind == "dxf":
            # 图纸走格式页的「读图纠错」：那里有现成的 DxfView，能画能点亮能挪视野。
            # 核对页自己不装预览控件（它一个预览都没有，也不该为这一条破例）
            self.go("format", {"focus": "readhints", "path": plan.path,
                               "drawing_no": plan.drawing_no})
            return ""
        ok, note = open_file(plan.path)
        return "" if ok else f"　{note}"

    @staticmethod
    def _describe_run_inputs(run) -> str:
        """把这次核对的输入清单翻成中文（「没查出问题」很可能只是没喂进去）。"""
        from bll.check.from_db import describe_inputs

        try:
            inputs = json.loads(run["inputs_json"] or "[]")
        except (ValueError, TypeError, KeyError, IndexError):
            return ""
        if not isinstance(inputs, dict) or not inputs:
            return "这条记录没有留下输入清单（v0.3 之前跑的）。"
        return f"这一次用的是：{describe_inputs(inputs)}"

    def _toggle_dismissed(self) -> None:
        self._show_dismissed = not self._show_dismissed
        self._dismissed_btn.setText("回到未忽略" if self._show_dismissed else "看已忽略")
        if self._showing_boxes:
            # 按框比对的发现不落库，没有「已忽略」这回事。如实说，不假装切过去了。
            self._showing_boxes = False
            self._hint.setText("按框比对的发现不写进数据库，也就没有「已忽略」一说；"
                               "下面显示的是库里最近一次核对的结果。")
        self.refresh()

    def _extend_menu(self, menu, rows: list[dict]) -> None:
        """右键补「忽略/恢复」（v0.4.1 用户拍板：右键错误和提醒就能有选项）。

        按框比对的发现没有库里的主键，忽略无从谈起——那种情况**不加这两项**，
        免得点了之后弹一句「没有带出主键」（铁律 6：别把内部术语甩给用户）。
        """
        if not rows or not any(r.get("id") is not None for r in rows):
            return
        menu.addSeparator()
        zh = {"error": "错误", "warning": "提醒", "info": "说明"}
        kinds = "、".join(sorted({zh.get(str(r.get("severity")), "发现")
                                  for r in rows}))
        if self._show_dismissed:
            menu.addAction(f"恢复这 {len(rows)} 条的显示" if len(rows) > 1
                           else "恢复显示",
                           lambda: self._dismiss_rows(rows, restore=True))
        else:
            act = menu.addAction(f"忽略这 {len(rows)} 条{kinds}" if len(rows) > 1
                                 else f"忽略这条{kinds}",
                                 lambda: self._dismiss_rows(rows, restore=False))
            act.setToolTip("忽略后重跑核对也不再列出；「看已忽略」里随时能恢复")

    def _dismiss_rows(self, rows: list[dict], *, restore: bool) -> None:
        from bll.check.dismiss import dismiss_findings, restore_findings
        from bll.store import db

        ids = [int(r["id"]) for r in rows if r.get("id") is not None]
        if not ids:
            self._hint.setText("这些行没有带出主键，忽略不了。")
            return
        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{exc}")
            return
        try:
            said = (restore_findings if restore else dismiss_findings)(conn, ids)
        finally:
            conn.close()
        self.refresh()
        self.notify_stage_changed()      # 角标里的错误数会变
        self._hint.setText(said)

    def _fill_digest(self, rows: list[dict]) -> None:
        """表格上方那段：一句能照着做的结论 + 分级计数 + 最集中的几类。

        全通过时也要说一句——「跑完了、没问题」和「根本没跑」在界面上必须分得出来。

        2026-09-14 重做（用户报「晦涩难懂」）：
        - 原先右上角写「通过」、这里写「结论：…」，同屏打架；「通过」只表示
          「没有 error」而界面一个字没解释，那个词已退休。
          **「结论：…」那一行 2026-09-16 也按用户要求删掉了**——现在这一段
          只报数（几处错误、几项没核成、对上了什么），不替人下结论。
        - 「没核成」单独计数，不再混进「N 处说明」——它表示这一项根本没查。
        - 空表时按处境分四种说法：原先四种处境共用「这一次没有发现问题」，
          在「看已忽略」里看到这句会以为核对本身没问题。
        """
        from bll.check.engine import highlights
        from bll.check.present import count_buckets
        from bll.check.rules import rule_title

        try:
            from bll.config import load_check_rules

            cfg = load_check_rules() or {}
        except Exception:       # noqa: BLE001 - 配置坏了不该让页面白屏
            cfg = {}

        if not rows:
            self._digest.setText(self._empty_digest_text())
            self._digest.show()
            return

        n = count_buckets(rows, cfg=cfg)
        counts = "、".join(p for p in (f"{n['error']} 处错误" if n["error"] else "",
                                       f"{n['warning']} 处提醒" if n["warning"] else "",
                                       f"{n['cannot_check']} 项没核成" if n["cannot_check"] else "")
                           if p)
        # **「结论：…」那一行 2026-09-16 按用户要求删掉了**（原话「把结论的这一栏
        # 直接删掉不要了」）。它由 `present.verdict_line` 出，说的是「先别下单 /
        # 有几处要先看一眼」这类替人做主的话。`verdict_line` 本身留着——
        # 它是纯函数、有测试锁着，将来别处要用还在；这里只是不再摆在总结区。
        lines = []
        if counts:
            lines.append(f"这一次：{counts}。")
        # **这一句不是结论，是覆盖率**：一跑下来没有错误没有提醒、却有几项根本没核成时，
        # 光报数会被读成「全对」。「没查过」和「查过没问题」必须分得出来（铁律 3，
        # 同 2026-09-15「零条发现不等于对上了」那条）。删掉的是替人做主的那句
        # 「先别下单 / 要先看一眼」，不是这一句。
        if n["cannot_check"] and not n["todo"]:
            lines.append("没核成的那几项不等于全对——缺的东西补齐再核一遍才算数。")
        # 「对上了什么」——2026-09-15 补。在此之前总结区只说对不上的与没核成的，
        # 于是一次把 8 个价档逐档对平、75 行面积全算平的核对，界面上一个字都没有，
        # 看着就像「啥也没核出来」（用户报「核对两个 excel 竟然有 9 处没核对上」的成因）。
        # 只列**规则自己报了计数**的那几条，没报计数的一个字不提（不反推）。
        done = []
        for t in self._report_tallies:
            n = int(getattr(t, "compared", 0) or 0)
            if n > 0:
                done.append(f"{rule_title(str(getattr(t, 'rule_id', '')))} {n} "
                            f"{getattr(t, 'unit', '') or '项'}")
        if done:
            lines.append("对上了：" + "、".join(done) + "。")
        detail = highlights(rows, cfg=cfg)
        if detail:
            lines.append("最集中的几类——")
            lines += [f"　· {line}" for line in detail]
        self._digest.setText(chr(10).join(lines))
        self._digest.show()

    def _copy_report(self) -> str:
        """出一份简单版核对报告，放进剪贴板。返回底栏那句话（测试也拿它当返回值）。

        2026-09-15 用户拍板：核对报告要出简单版，**比手写范本更简洁**。
        内容全部来自这一次的发现与计数，本页一个数都不算（铁律 3）。
        """
        from PySide6.QtWidgets import QApplication

        from bll.check.report_text import build

        if not self._rows and not self._report_rules:
            said = "还没有核对结果，出不了报告。把单据拖进核对框，放下就自动核对。"
            self._hint.setText(said)
            return said
        try:
            from bll.config import load_check_rules

            cfg = load_check_rules() or {}
        except Exception:       # noqa: BLE001 - 配置坏了不该让按钮变成死键
            cfg = {}
        text = build(self._rows, checked_rules=self._report_rules,
                     tallies=self._report_tallies, scope=self._report_scope,
                     heading=self._report_heading or "核对报告", cfg=cfg)
        clip_board = QApplication.clipboard()
        if clip_board is None:      # 离屏/无剪贴板的环境（自检、测试）
            said = "这台机器上取不到剪贴板，报告没能复制。"
            self._hint.setText(said)
            return said
        clip_board.setText(text)
        said = f"核对报告已复制（{len(text.splitlines())} 行），可以直接粘贴发出去。"
        self._hint.setText(said)
        return said

    def _empty_digest_text(self) -> str:
        """一条发现都没有时说什么。**四种处境四种说法**，不许共用一句。"""
        if self._show_dismissed:
            return ("这里列的是被忽略过的发现。现在一条都没有"
                    "——说明还没有人忽略过任何东西。")
        return "这一次没有发现问题。"

    def _ask_about(self, rows: list[dict]) -> str:
        """「问 AI」的问句：用中文规则名，别把英文 id 甩给用户看。"""
        from bll.check.rules import rule_title

        names = []
        for row in rows[:3]:
            name = rule_title(str(row.get("rule_id") or ""))
            if name and name not in names:
                names.append(name)
        where = str(rows[0].get("where_text") or rows[0].get("where") or "").strip()
        head = "、".join(names) or "这几条核对发现"
        tail = f"（位置：{where}）" if where else ""
        return f"核对里的「{head}」{tail}是什么意思？我该怎么处理？"

    # ---- 定位（AI 跳转与阶段条都走这里） ----

    def apply_params(self, params: dict) -> str:
        """按级别过滤并定位。返回中文人话——AI 跳转后这句会回灌给模型。"""
        severity = str(params.get("severity") or "").strip()
        if severity and severity not in _SEVERITY_ZH:
            # 认不出的级别不静默忽略，也不猜（铁律 3）
            return f"「{severity}」不是有效的级别，核对页只认错误、提醒、说明三级。"

        self._filter = severity
        # focus=errors 是阶段条的口径，等同于只看错误
        if not severity and str(params.get("focus") or "") == "errors":
            self._filter = "error"
        self._apply_filter()

        total = len(self._severities)
        if not total:
            return "已打开核对页，但还没有核对结果——把要对的单据拖进核对框就会自动核对。"
        if not self._filter:
            return f"已打开核对页，共 {total} 条发现都列在这里。"
        shown = sum(1 for s in self._severities if s == self._filter)
        zh = _SEVERITY_ZH.get(self._filter, self._filter)
        if not shown:
            return f"已打开核对页；这一次没有{zh}级的发现，{total} 条其他发现仍列着。"
        return f"已打开核对页，已筛出 {shown} 条{zh}（共 {total} 条发现）。"

    # ---- 「按哪一列对」选择器（2026-09-14）----

    def _sync_key_selector(self, boxes) -> None:
        """按这一次读到的表刷新选择器。**第一项恒为「自动（…）」，那就是默认值。**

        只有**通用表格比对**才谈得上「按哪一列对」：认得出是料单/合同/任务单时，
        对齐键是玻璃编号，由业务规则定死，让人改反而是错的——那种情况整组藏起来。
        """
        with_tables = [b for b in (boxes or []) if getattr(b, "tables", None)]
        if len(with_tables) < 2:
            self._key_label.hide()
            self._key_box.hide()
            self._key_column = ""
            return

        from bll.check.generic_diff import guess_key_column, shared_columns

        left, right = with_tables[0].tables[0], with_tables[1].tables[0]
        guessed, _r, why = guess_key_column(left, right)
        options = shared_columns(left, right)
        # 猜的依据写进 tooltip：自动挑出来的键不说清楚，人没法判断这批「差异」可不可信
        self._key_box.setToolTip(
            "两张表按这一列的值一一对上再逐列比。缺省是自动猜的那一列；猜得不对就换一列。"
            + (chr(10) + why if why else ""))

        self._key_box.blockSignals(True)
        try:
            self._key_box.clear()
            # 默认项：把猜出来的那一列写在名字里，人一眼知道现在按什么对的
            self._key_box.addItem(f"自动（{guessed}）" if guessed else "自动（猜不出，请选一列）", "")
            for name in options:
                self._key_box.addItem(name, name)
            want = self._key_column
            idx = self._key_box.findData(want) if want else 0
            self._key_box.setCurrentIndex(idx if idx >= 0 else 0)
            if idx < 0:
                self._key_column = ""       # 选过的那一列这次没有了，退回自动
        finally:
            self._key_box.blockSignals(False)
        self._key_label.show()
        self._key_box.show()

    def _on_key_column_changed(self, _index: int = 0) -> None:
        """换了对齐列就重跑一次——**只重跑，不改已经读出来的文件**。"""
        chosen = str(self._key_box.currentData() or "")
        if chosen == self._key_column:
            return
        self._key_column = chosen
        said = (f"改成按《{chosen}》列对，正在重比……" if chosen
                else "改回自动挑对齐列，正在重比……")
        self._hint.setText(said)
        self.run_box_check()

    def _set_bucket(self, bucket: str) -> None:
        """切分区：要处理的 / 没核成的 / 全部。只动可见性，不动数据。"""
        self._bucket_touched = True
        self._bucket = bucket
        self._refresh_visibility()

    def resizeEvent(self, event):    # noqa: N802  (Qt 的名字)
        """窗口一变宽就重排列宽。**防抖**，拖窗口时不会每帧重排。

        必要性：`stretchLastSection` 只让最后一列吃掉剩余宽度，前四列的挤压
        （见 `_fit_columns`）是我们自己算的，窗口变了不重算就会一直停在
        窄窗时收下去的那一档。顺带兜住「页面还没布局完、viewport 偏小
        导致一次性收到下限」那一下。
        """
        super().resizeEvent(event)
        timer = getattr(self, "_fit_timer", None)
        if timer is not None:
            timer.start()

    def _fit_columns(self) -> None:
        """排发现表的列宽：前四列量内容并各自封顶，**最后一列吃掉剩下的全部宽度**。

        2026-09-16 用户报「『怎么回事』一栏总是不拉伸，以至于只能显示前几个字」。
        根因与修法见 `_build` 里 `setMaximumSectionSize(-1)` 那段留档。这里只做三件事：

        1. **只量前四列**。`resizeColumnsToContents()` 连最后一列一起量，
           量出来的是整句话的宽度（127 字那条要 1651px），再被上限夹回 320——
           正是「总是不拉伸」。最后一列一格都不碰，`stretchLastSection` 自己会铺满。
        2. **挤压**。前四列加起来太宽时，依次把「哪份文件」「哪一处」往下限收，
           腾出来的宽度全给最后一列。收到下限还不够就**宁可横向滚动**，
           也不把说明压成几个字（关掉 stretch、给最后一列一个显式下限宽度）。
           这里绝不能退回 `resizeColumnToContents(最后一列)`——那正是在修的那个 bug。
        3. 文件名那一列**从中间收**——两份真实单据的文件名前九个字逐字相同
           （`26.8.13山东冠鲁…`），默认的 ElideRight 会把两行显示成同一串字，
           人分不出哪条是哪份。这件事由 `_MiddleElide` 这个 delegate 在**画的时候**做，
           **不改格子里的文字**（改文字就要管幂等、还会让按文本断言的测试看到省略号）。

        实测（13px 字号、1600px 视区）：五列合计恰好等于视区、零横向滚动，
        最后一列 805px，127 字的说明看得见 61 字；1920 下 1125px、85 字。
        PySide6 与 Win7 那套 PySide2 逐条同结论。
        """
        head = self._table.horizontalHeader()
        if head is None or self._table.columnCount() < len(_COLUMNS):
            return
        w = _table_w()
        for c in range(len(_COLUMNS) - 1):
            self._table.resizeColumnToContents(c)
        for c, cap in ((1, w["rule_max_w_px"]), (2, w["file_max_w_px"]),
                       (3, w["where_max_w_px"])):
            if self._table.columnWidth(c) > cap:
                self._table.setColumnWidth(c, cap)

        view = self._table.viewport().width()
        if view <= 0:
            # 还没布局（离屏、刚建好还没 show）。这时量出来的宽度没有意义，
            # 挤压会把列收到下限并留在那儿。等 resizeEvent 再来一次。
            return
        used = sum(self._table.columnWidth(c) for c in range(len(_COLUMNS) - 1))
        spare = view - used
        if spare < w["message_w_px"]:
            # **只收缺的那一点，不要整列砸到下限**（2026-09-16 复核实测捞出来的）。
            # 原先是 `setColumnWidth(c, floor)` 无条件到底：缺 1px 也把「哪份文件」
            # 那 180px 整段收走，于是**窗口变窄反而让最后一列变宽**——
            # 实测 1366 宽时 [52,151,283,320,510]，缩到 1280 变成 [52,151,140,320,567]，
            # 窄了 86px、最后一列却宽了 57px。更糟的是「哪份文件」恒定停在 140px，
            # 而真实两份单据的名字在 140px 上用 ElideMiddle 画出来**逐字相同**
            # （`26.8.1….xls`）——正是 `_MiddleElide` 写了一整段留档要防的那件事，
            # 被这里的下限自己打掉了。现在按需取，宽度随窗口单调。
            for c, floor in ((2, w["file_min_w_px"]), (3, w["where_min_w_px"])):
                need = w["message_w_px"] - spare
                if need <= 0:
                    break
                give = self._table.columnWidth(c) - floor
                take = min(give, need)
                if take > 0:
                    self._table.setColumnWidth(c, self._table.columnWidth(c) - take)
                    spare += take
        if spare >= w["message_min_w_px"]:
            head.setStretchLastSection(True)
        else:
            # 窄到连下限都给不出：关掉 stretch、显式给下限宽，出横向滚动条。
            # 半句话比多一根滚动条严重得多（同「回答长度」那条的口径）。
            head.setStretchLastSection(False)
            self._table.setColumnWidth(len(_COLUMNS) - 1, w["message_min_w_px"])

    def _refresh_visibility(self) -> None:
        """**行可见性只有这一处**（2026-09-14）。

        级别过滤（`_filter`，AI 与阶段条用）与分区（`_bucket`，人点的）取交集。
        在此之前只有 `_filter` 一个维度，分区是这次新加的——两套各管各的必然打架，
        所以合并成一个函数，`_apply_filter` 退化成它的别名（外部调用方不必跟着改）。
        """
        from bll.check.present import bucket_of

        cfg = self._cfg()
        for r, sev in enumerate(self._severities):
            by_sev = bool(self._filter) and sev != self._filter
            by_bucket = self._bucket != "all" and bucket_of(sev, cfg=cfg) != self._bucket
            self._table.setRowHidden(r, by_sev or by_bucket)
        self._filter_hint.setText(
            f"当前只看「{_SEVERITY_ZH.get(self._filter, self._filter)}」——点「看全部」恢复"
            if self._filter else "")
        self._clear_filter_btn.setVisible(bool(self._filter))
        self._sync_bucket_buttons()
        # 列宽在这里算：要等隐藏行定下来，否则量的是上一批残留的行
        self._fit_columns()
        if self._filter:
            for r, sev in enumerate(self._severities):
                if sev == self._filter and not self._table.isRowHidden(r):
                    self._table.scrollToItem(self._table.item(r, 0))
                    self._table.selectRow(r)
                    break

    #: 老名字留成别名——`apply_params` 与测试都在调它，没必要跟着改
    _apply_filter = _refresh_visibility

    def _sync_bucket_buttons(self) -> None:
        """按钮上写真实条数，当前分区的那个按下去。条数是数出来的，不估（铁律 3）。"""
        from bll.check.present import count_buckets

        n = count_buckets([{"severity": s} for s in self._severities], cfg=self._cfg())
        for key, btn, label in (("todo", self._todo_btn, "要处理的"),
                                ("cannot_check", self._blocked_btn, "没核成的"),
                                ("all", self._all_btn, "全部")):
            total = len(self._severities) if key == "all" else n[key]
            mark = "／当前" if self._bucket == key else ""
            btn.setText(f"{label}（{total}）{mark}")
            btn.setEnabled(not (total == 0 and key != "all"))

    def _clear_filter(self) -> None:
        """「看全部」= 级别不筛 **且** 分区回到全部。

        两样必须一起复位：只清 `_filter` 的话，人点了「看全部」还停在「要处理的」分区里，
        没核成的那几条仍然看不见——那就是又一次「界面说了假话」。
        """
        self._filter = ""
        self._bucket = "all"
        self._bucket_touched = True
        self._refresh_visibility()
