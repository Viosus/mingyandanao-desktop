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
   `order_context()` 给的那一单，本页不自己另存单号状态。挑哪几份、每一行写什么与整理页那扇窗
   共用 `activity/order_file_choices`（2026-10-04 第五波 W21：与资源页这一单的文件夹同一份判据，
   只经任务单挂上这一单的 PDF 也挑得到；这扇窗只不列导出文书与台账 `CHECK_PICKER_SKIPS`，转格式产物与
   图纸文字清单照列，整理页那扇全列）。另外两条是**人当场从电脑上选**
   （「从电脑上选文件…」「整个文件夹都放进来…」）。**2026-09-15 删掉的三条**：「从本机备份
   文件夹里选」「从已链接的客户文件夹里选」「在文件管理器里打开当前单文件夹」——都是系统
   自己去翻本机归档目录（用户「所有链接本地盘的接口全都弃用」）。
   没锁定单号时如实说并指去接单页，**不猜**（铁律 3）。
3. **右上角「增加核对框」**：想三份四份一起对就加框，两两都会比。
4. **图片与 CAD 先转文字再对**：DXF/DWG 走 `bll/drawings.open_any_drawing` 读图内
   文字与图号（确定性解析，零 AI）；文字版 PDF 读文字层。扫描件与图片 2026-09-23 起由视觉模型逐字抄字
   （`from_files._read_visual`，用户「什么格式都要读内容」），抄出来的东西 `BoxFile.by_model` 标着、
   不入库不落档；抄不出来照旧如实说没读（原先这里写「绝不叫模型」，那是 09-23 之前的口径）。

两套核对并存，互不替换：
- **按框核对**（本页主路，`bll/check/from_files.py`）：只读文件，**不落库**。
- **按库里的单核对**（`bll/check/from_db.py`）：AI 工具、导入后自动重跑、阶段条角标
  都靠它。进本页时先显示它最近一次的结果；一旦框里有了文件，表格换成按框比对的结果。

2026-08-29 按用户反馈补的两条仍然有效：规则列显示中文名（`rule_title`，原始 rule_id
留在 UserRole 里供筛选与追溯）、右键能打开出问题的那份文件（靠 `check_findings.file_id`）。
按框比对的发现**没有库里的主键**，所以「忽略」对它们不适用——界面如实说，不假装忽略了。

2026-09-08 的导入口原样保留（导完自动重跑落到的那一单），2026-09-27 起在右上角「···」里。

2026-09-27 用户两条：右上角只剩「增加核对框」；模型用得上就默认走 AI
---------------------------------------------------------------
原话：「核对界面右上角的按键可以砍到只有增加核对框，所有核对功能只要能有 ai 参与就默认
用 ai 而非模块，模块只是辅助 ai。」

- **右上角**：「刷新 / 订单云文件夹 / 看已忽略 / AI 核对」四颗键撤了，前三样收进一枚「···」
  （`show_page_menu`：导入文件到这一单 / 刷新库里的核对结果 / 看已忽略的发现；没有当前单时
  导入那条置灰，2026-09-28 铁律 12 起灰着不说为什么）；「AI 核对」不再是一颗键，因为它成了缺省。
  原先留作别名的 `show_folder_menu()` 2026-10-04 第五波合并删了：没有 AI 工具、自检名单或 Win7 排查脚本
  按这个名字调，只剩两条用例（改调 `show_page_menu()`）。
- **拖进框那一拍先问模型可不可用**（`bll/ai/availability.llm_available`，判据只此一处：
  ai_review.enabled 关着 / 演示模式 / 没配模型或密钥）：可用就起 `_AiCheckWorker`
  （AI 先认单据、认列、比文字的意思，数字仍由模块算，`bll/check/ai_review`），不可用才起
  `_BoxCheckWorker`。（原先退回模块时提示条第一句说「这一次没用 AI（为什么）」，2026-10-15 删了，见文件末节。）
  两种线程**只有一个槽位** `_box_worker`。
- **合并连续拖入的那一拍分两档**：模块 250ms、AI 1500ms——AI 一趟十几秒到一分钟，人拖第二份
  慢半拍就白跑一趟。AI 正跑着时框里又变了：记下「跑完再补一次」并请求中断那条线程
  （`ai_review.understand` 收 `should_stop`），中断掉的那一趟作废并说一句，不摆过期的结果。
- 原先留着当「现在就让 AI 看」入口的页面方法 `run_ai_check()` 只剩用例在调（AI 工具直接调
  `bll/check/ai_review.run_ai_check`），2026-10-04 删；页面上起 AI 那种线程只走 `run_box_check`。
- 模块那一层（`from_files` / `cross_box`）本身仍然零 AI，源码扫描测试没动；挑不挑 AI 由本页定。

2026-09-28 铁律 12：这一页不写提示
-----------------------------------
用户原话：「你做设计的习惯太差，很喜欢在一个功能旁边加很多备注……不管有没有用，全部都删掉」。
这一页上的字只剩名字、数据（报告、读出了什么、这一次用的是哪几份）、结果（刚做的那一下成没成、
为什么没成）。删掉的：提示条闲着时那句「放下就自动核对」（手动 / 自动两句一起，`_how_to_hint`
没了）、空库时的提示条与「去资源页导入」那颗指路键、选中一条时接在后面的「双击这一行……」、
表头括号里的用法、所有按钮与菜单项的说明悬停（含「导入文件到这一单」灰着时的为什么）、
结果句后面的下一步（「请重试」「先到资源页……」「点上面的……」）。`_bar`（HintBar）对象留着、
本页不再显示它；提示条 `_hint` 留着、闲着时是空的。报告那一列每一行的悬停是报告内容本身（数据），留着。

2026-10-15 用户：「不要出现任何关于ai的工作状况的提醒文字」「检查所有页面上的提醒文字，全删」
（铁律 12 延伸）。这一页删掉的：「AI 核对」那一块（模型名、AI 看了几份、认表经过，整块撤了）、
报告抬头与右上角的「AI 核对」字样（两条路一律「按框核对」）、`run_box_check` 回的「AI 先看这几份文件，
数字由模块算，比完会在下面列出结果」、进度「AI 正在看这些文件……」（两种线程同一句中性的话）、
提示条上的「这一次没用 AI（…），按模块核对。」「AI 这一步没成（…），按模块核对。」「结果不写进数据库。」，
以及词表那句后半截「文字只按字面比」。走不走 AI、退回模块的判据一个字没动。

2026-11-04 用户：「现在核对不能要求只核对几个项，需要能手动提要求，提要求的方法最好包括打字、进入文件选中需要核查的项目……
另一方面，核对的结果呈现过于复杂，语言太过机械，需要做简单化处理，强调核对出来的错误即可。」
-------------------------------------------------------------------------------------------
- **「核对要求」那一格**（框下面一行，占位就是这四个字）：打一句「只核尺寸和数量」「BL-501 到 BL-510」「单价不用核」，
  回车或离开这一格就按它重核（`_on_focus_edited` → `_schedule_check`）；清空 = 照全部核。怎么认在 `bll/check/focus`。
- **「核对项」**：核对跑完，每份读得出东西的文件名下面多一格「核对项：全部」，点开勾要核的那几行、那几样（框自己记着，
  `CheckDropBox.item_picks`），勾完照放了文件一样重核。两种提法在工作线程里并成一份交给 `orchestrate.run_boxes`。
- **报告只突出问题**（`bll/check/report_text`）：「发现 N 处问题」逐条一句话 + 在哪儿，其余收成「对上了 / 要留意 / 没核」
  最多三行。**「要处理的 / 没核成的 / 全部」三颗分区键撤了**：报告短到一屏，再分三拨看只是多一道手续；
  分区那一维 2026-11-15 瘦身时也拿掉了（键撤了之后它恒为「全部」，只剩测试在拨），行只按级别筛
  （`_filter`，AI 跳过来时用，`_refresh_visibility` 一处）。
"""

from __future__ import annotations

from contextlib import contextmanager

from PySide6.QtCore import QEvent, Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QComboBox,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from activity.feature_gates import PageFeatures
from bll import errtext
from bll.check import orchestrate
from bll.widgets import folder_text
from bll.widgets.theme import T
from ui.styles.loader import mark_table, set_btn_role, wire_button_cursors
from ui.widgets.note_line import NoteLine
from ui.widgets.busy_spinner import BusyHintRow
from ui.widgets.check_drop_box import CheckDropBox, _same_path as _same_box_path
from ui.widgets.coach_mark import mark_anchor
from ui.widgets.fold_bar import FoldBar
from ui.widgets.line_icons import IconButton
from ui.widgets.hint_bar import HintBar
from ui.widgets.table_menu import install_row_menu
from ui.widgets.tips import bare_placeholder, data_tip, item_data_tip, name_tip

# 2026-09-14 用户报「晦涩难懂」后重排（原先是 级别/规则/位置/说明/期望/实际 六列）：
# - 「位置」一列拆成两列——原先整列以 60 字符绝对路径打头，而列宽被 mark_table 全局
#   钉死在 320px、表格又不折行，真正有用的「1-玻璃单/表尾备注」正好被截在看不见处；
#   （2026-09-16 更正：那个上限管的是**前四列**，最后一列被压是 `resizeColumnsToContents()`
#   顺手把它也 resize 了一道所致，见 `_build` 与 `_fit_columns` 的留档。本表现在解除了
#   上限、逐列自己夹。**别再照着去改 `mark_table`**——放开全局会把 2026-08-29
#   接单页项目名撑爆视区那次事故原样带回来。）
# - 「期望」「实际」撤出表格——绝大多数规则的 message 里已经把这两样复述了
#   一遍（见 rules.py:196-200、cross_box.py:258-262），摆在表里只是白占宽度；
#   （它们先是进了下方的详情条，2026-09-25 详情条随「备注式叙述全砍」删掉，
#   现在在每一行的 tooltip 里——那是报告内容本身，铁律 12 的「数据」一类。）
# - 表头用大白话，受众是运营部门下单核对的人，不是写规则的人。
#   2026-09-28 铁律 12：表头只写名字，括号里的用法（「双击一条，跳到……」）删了。
#: 2026-09-20 用户：「核对完只给用户看报告，现在的错误表可以弃用。」
#: 于是这张表从「五列的发现表」变成**一列的报告**——每一行就是报告里的一行，
#: 逐条编号、带「应为 / 实际」，由 `bll/check/report_text.build_lines` 排好。
#: **仍然是 QTableWidget 不是 QListWidget**：右键菜单（忽略 / 恢复 / 问 AI / 打开文件）、
#: 多选、双击跳转这一整套都挂在 `install_row_menu(table…)` 上，换控件等于把它们全重写一遍，
#: 而那几样都是真在用的功能。一列的表在外观上就是一段报告。
_COLUMNS = (orchestrate.REPORT_COLUMN,)
#: info 改叫「没核成」——它表示这一项**根本没查**（缺任务单、缺图纸、没得比），
#: 原先叫「说明」，和真问题摆在同一张表里，运营分不出哪些是结论、哪些是没查成。
_SEVERITY_ZH = orchestrate.SEVERITY_ZH
#: 与资源页「导入资料」同一份（`bll/widgets/folder_text.IMPORT_FILTER`，压缩包也列着，2026-11-24）
_IMPORT_FILTER = folder_text.IMPORT_FILTER
#: 开页时摆几个框，也是最少留几个（用户说的「核对框1、核对框2」；
#: 少于两个就没有「框对框」这回事了）
_MIN_BOXES = orchestrate.MIN_BOXES
#: 连续拖入合并成一次核对的等待毫秒数。不是业务限值，是「别跑三遍」的手感参数。
#: 这一档给纯模块那趟（模型用不上时）；模块一趟只要一两秒，多等没意义。
_DEBOUNCE_MS = orchestrate.DEBOUNCE_MS
#: 模型用得上时的那一档（2026-09-27 起拖进框缺省走 AI）。AI 一趟十几秒到一分钟，
#: 人拖第二份文件慢半拍就白跑一趟；1.5 秒是「一批拖完了」的手感，同样不是业务限值。
_AI_DEBOUNCE_MS = orchestrate.AI_DEBOUNCE_MS


def box_role_text(index: int) -> str:
    """第 index 个核对框在比对里是什么角色（1 起数）：范本 / 被查 / 也参与。
    判据与留档在 `bll/check/orchestrate.box_role_text`（2026-10-26 挪过去，网页版核对框同一份）。"""
    return orchestrate.box_role_text(index)

#: 拖窗口时重排列宽的防抖毫秒数。手感参数，不是业务限值。
#: （原先这里还有五列发现表的列宽口径 `_TABLE_W` / `_table_w()` 与 check_rules.yaml 的
#: `presentation.table`。2026-09-20 报告取代发现表、只剩一列铺满，它们从此没人调用——
#: 2026-09-25 P9 验收查出后连同那段配置一起删掉：写好了没人调用 = 这个功能不存在。）
_FIT_DEBOUNCE_MS = 120
#: 那一排核对框最矮多高（px，随字号缩放）、最高占页面高度的几成，以及框长高时下面的核对报告至少留多高
#: （表头加三行，结论那一句还看得见）。2026-11-09 武清：框区原先写死 196px，框 1 放四份加工图只露出一行半，
#: 人以为只放进去一份。手感参数，不是业务限值
_BOX_AREA_MIN_PX = 196
_BOX_AREA_MAX_FRAC = 0.5
_REPORT_KEEP_PX = 200


class _RunCheckWorker(QThread):
    """跑核对跑在工作线程：真实数据是 380 张任务单 + 150 行料单，
    十条规则跑下来会卡住界面几秒。本线程不碰任何 Qt 控件（公司 worker 范式）。"""

    done = Signal(object, str)      # (check_run_id | None, 中文人话)

    def __init__(self, order_id: int | None = None, parent=None) -> None:
        super().__init__(parent)
        self._order_id = order_id

    def run(self) -> None:  # noqa: D102
        # 连库、跑、出错时那一句（打不开数据库 / 跑核对时出错了）都在 orchestrate.run_check_now
        run_id, said = orchestrate.run_check_now(self._order_id)
        self.done.emit(run_id, said)


class _BoxCheckWorker(QThread):
    """按框核对：读文件 + 跑规则。读一份 380 页的任务单要几秒，绝不能卡界面。

    **只读文件，一个字节都不写**（不落库、不归档、不上云）——要留档走导入那条路。
    线程里不碰任何 Qt 控件，结果整包 emit 回主线程。
    """

    done = Signal(object, object, str)   # (boxes | None, CheckReport | None, 中文人话)
    #: 跑到哪了、已用多久、预计还要多久（`bll/check/progress`，每秒一句；在那个报进度的线程里发，排队交给界面线程）
    progressed = Signal(str)

    def __init__(self, jobs: list[tuple[str, list[str]]], parent=None, *,
                 key_column: str = "", focus_text: str = "", picks: dict | None = None) -> None:
        super().__init__(parent)
        self._jobs = jobs
        self._key_column = key_column
        #: 核对要求（2026-11-04）：「核对要求」那一格打的字、各框「核对项」勾的（`bll/check/focus`）
        self._focus_text = focus_text
        self._picks = dict(picks or {})
        #: 跑完之后：报告抬头下面那几行、各框读出来的清单（主线程在 done 之后取）
        self.focus_lines: list = []
        self.catalog = None
        #: 词表没装上时的中文原因（空串 = 装上了）。主线程在 done 之后拼进提示条。
        self.vocab_note = ""
        #: 行号补得怎么样（`bll/check/rowhint.say` 的那句话）。同上，拼进提示条。
        self.row_note = ""
        # 原先还有 `no_ai_why`（这一趟为什么没走 AI，写成提示条第一句「这一次没用 AI（…），按模块核对。」）。
        # 2026-10-15 用户：界面上不说 AI 怎么干的活（铁律 12 延伸），那句与这一格一起删了。

    def run(self) -> None:  # noqa: D102
        # 读框、装词表、跑、补行号、出错时那一句都在 orchestrate.run_boxes（网页版核对同一份）
        got = orchestrate.run_boxes(self._jobs, use_ai=False, key_column=self._key_column,
                                    focus_text=self._focus_text, picks=self._picks, progress=self.progressed.emit)
        self.vocab_note, self.row_note = got.vocab_note, got.row_note
        self.focus_lines, self.catalog = list(got.focus_lines), got.catalog
        self.done.emit(got.boxes if got.report is not None else None, got.report, got.error)

    @staticmethod
    def _vocabulary():
        """语义词表（同义 + 上下位）与没装上时的那一句。判据与留档在 `orchestrate.vocabulary`。"""
        return orchestrate.vocabulary()


class _AiCheckWorker(QThread):
    """AI 核对（2026-09-16 用户：「ai 先看文件、理解语义，遇到数字内容分配给模块去做」）。

    线程里读文件、让模型看、按它的认法读表、跑规则——一个 Qt 控件都不碰；
    **不落库**（同按框核对）。真正的逻辑在 `bll/check/ai_review.run_ai_check`。
    """

    done = Signal(object, object, str)   # (boxes | None, AiCheckResult | None, 中文人话)
    #: 同 `_BoxCheckWorker.progressed`
    progressed = Signal(str)
    #: 核对员开查之前先交的那一份（`orchestrate.BoxRun`）：规则与初看的结果先摆上（2026-12-14 用户「可以先摆常规检查结果」）
    partial = Signal(object)

    def __init__(self, jobs: list[tuple[str, list[str]]], parent=None, *,
                 key_column: str = "", focus_text: str = "", picks: dict | None = None) -> None:
        super().__init__(parent)
        self._jobs = jobs
        self._key_column = key_column
        self._focus_text = focus_text
        self._picks = dict(picks or {})
        self.focus_lines: list = []
        self.catalog = None
        self.vocab_note = ""

    def run(self) -> None:  # noqa: D102
        # `should_stop` 接的是 QThread 自己的中断旗：框里的文件在 AI 看的时候又变了，
        # 页面 `requestInterruption()`，模型那一头流式收到下一片就停。停下来的那一趟页面不摆，等重跑。
        # 读框、装词表、只读勾上的工作表、出错时那一句都在 orchestrate.run_boxes（网页版核对同一份）
        from types import SimpleNamespace

        def first(got) -> None:
            # 页面摆它时从本线程取这三样（同跑完那一份）；先赋值再发信号
            self.vocab_note = got.vocab_note
            self.focus_lines, self.catalog = list(got.focus_lines), got.catalog
            self.partial.emit(got)

        got = orchestrate.run_boxes(self._jobs, use_ai=True, key_column=self._key_column,
                                    should_stop=self.isInterruptionRequested,
                                    focus_text=self._focus_text, picks=self._picks, progress=self.progressed.emit,
                                    partial=first)
        self.vocab_note = got.vocab_note
        self.focus_lines, self.catalog = list(got.focus_lines), got.catalog
        result = SimpleNamespace(report=got.report) if got.report is not None else None
        self.done.emit(got.boxes if result is not None else None, result, got.error)


def _file_size(conn, row: dict) -> int:
    """这条 files 行有多少字节（几份一起取回时合成整批进度圈用，2026-09-27 #13b）。

    行里带着 `size_bytes` 就用它；没带就按 id 查一次；查不到、列是空的、库是用例里的假件，
    一律算 0——这只是给圈算总数，绝不能把取件本身拖黄。
    """
    v = row.get("size_bytes")
    if v is None and row.get("id") is not None:
        try:
            got = conn.execute("SELECT size_bytes FROM files WHERE id = ?",
                               (int(row["id"]),)).fetchone()
            v = dict(got).get("size_bytes") if got is not None else None
        except Exception:  # noqa: BLE001 - 见上：查不到就 0
            v = None
    try:
        return max(0, int(v or 0))
    except (TypeError, ValueError):
        return 0


class CheckActivity(PageActivity):
    """核对页。

    **闲着进本页不摆库里最近一次核对的旧报告**（2026-10-11 用户：新人闲着看见全库最近一次的旧报告，
    会以为是自己弄出来的）。原先 `on_enter()` 走基类那条「先 `refresh()`」的路，一进页就把 `check_runs`
    里最新那一行（可能是别人、别的单、几天前跑的）摆满整页。现在不带参数进页只清成空白（按框核对的结果
    正摆着时不动它）；带参数进页（AI 的 `show_check_errors`、资源页「放进核对框」）照旧先 `refresh()`
    再 `apply_params`；`refresh()` 本身没改——「···」里「刷新库里的核对结果」、导入后重跑还靠它。
    """

    page_key = "check"
    page_title = "核对"          # 2026-09-24 改版：与侧栏一致（原「信息核对」）

    #: 按框核对跑完了，报告已经摆上（True）或者这一次没出结果（False）。
    #: 2026-09-23 给眼睛那个小浮层加的：它要在「跑完」那一刻把几个框换成报告，
    #: 而这一页此前没有任何一个「跑完了」的出口，浮层只能去盯它的私有 worker。
    box_check_shown = Signal(bool)

    def _build(self) -> None:
        #: 岗位能用这一页的哪几样（`activity/feature_gates.py`，2026-11-02）：AI 核对 / 导入文件到这一单 / 复制核对报告。
        #: 建页算一次，换身份 `on_identity_changed` 再算；键与菜单项照它摆 / 藏，硬调到只回那一句
        self._feat = PageFeatures("check.ai", "check.import", "check.copy")
        #: 当前只看哪一级（""=看全部）。AI 跳转与阶段条都通过 apply_params 设它。
        self._filter = ""
        self._severities: list[str] = []
        self._run_worker: _RunCheckWorker | None = None
        #: 按框核对的工作线程，**两种只有这一个槽位**（2026-09-27）：模型用得上时是
        #: `_AiCheckWorker`，用不上时是 `_BoxCheckWorker`。
        self._box_worker: _BoxCheckWorker | _AiCheckWorker | None = None
        #: 程序正在退出（壳层调过 `stop_workers`）：不再起任何工人
        self._closing = False
        #: 框里的文件变了但上一次还在跑：跑完再补一次（别丢掉这次改动）
        self._box_rerun_pending = False
        #: 跑着的那趟 AI 核对看的已经不是框里现在这几份（`_schedule_check` 请它停了）：
        #: 它交回来的结果作废不摆。**页面自己记，不问 `QThread.isInterruptionRequested()`**——
        #: 那个旗在线程收尾时就归 False，而 `done` 是排队送回主线程的，到那时多半已经收尾。
        self._box_worker_stale = False
        #: 显示已忽略的发现（v0.4.1：右键可忽略，这个开关把它们找回来看）
        self._show_dismissed = False
        #: 表格现在显示的是按框比对的结果还是库里那一次的结果
        self._showing_boxes = False
        #: 上次导入停在哪个目录（同接单页；只是省一次点击，不参与任何判定）
        self._last_import_dir = ""
        #: 测试时置 False：文件对话框与云文件夹菜单只建不弹（模态会把离屏测试卡死）
        self._exec_dialogs = True
        self._boxes: list[CheckDropBox] = []
        #: 浮层借走报告时存下来的「这一页原本按什么筛」（见 show_whole_report）
        self._saved_view = None
        #: 「拖进框就自动对」开着没有（2026-09-11 用户拍板的本页规矩，缺省开）。
        #: 眼睛那个小浮层借走这几个框时会关掉它——那个小页面上用户要的是一个「核对」键，
        #: 不关的话放一份扫描件进去就先花几十秒打一次视觉模型，人还没点任何东西。
        #: 还回去时原样打开，本页行为逐字不变。
        self._auto_box_check = True

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        # 那一排核对框能收起来（2026-11-17 用户：「核对功能的界面……很多列表被遮挡、只露出一两行」——框里放了文件，
        # 框区占掉上半截，核对报告只露出抬头那两三行）。框里有文件才摆这一行标题（空着的框是放文件的地方，不许收）；
        # 收着时标题后面写各框几份（数据）。框全空了自己展开。不记进 ui.yaml：下次进来框多半是空的
        head.addSpacing(T.px(12))
        self._boxes_folded = False
        self._boxes_fold = FoldBar("核对框")
        self._boxes_fold.setObjectName("checkBoxesFold")
        self._boxes_fold.fold_toggled.connect(self._on_boxes_fold)
        self._boxes_fold.hide()
        head.addWidget(self._boxes_fold)
        head.addStretch()
        #: 此刻按哪一级筛着（「只看错误」）——状态，不是说明；没筛时是空的
        self._filter_hint = NoteLine("")
        self._filter_hint.setObjectName("checkFilterState")
        head.addWidget(self._filter_hint)
        self._clear_filter_btn = QPushButton("看全部")
        set_btn_role(self._clear_filter_btn, "ghost")
        self._clear_filter_btn.clicked.connect(self._clear_filter)
        self._clear_filter_btn.hide()
        head.addWidget(self._clear_filter_btn)
        #: 这一次是谁跑的（「按框核对 · 2 个框」）——数据；悬停是这一次用的是哪几份（也是数据）
        self._summary = NoteLine("")
        self._summary.setObjectName("checkSummary")
        head.addWidget(self._summary)
        # 右上角只剩两样（2026-09-27 用户：「右上角的按键可以砍到只有增加核对框」）：
        # 一枚「···」收着这一页不常点的三件事（导入文件到这一单 / 刷新库里的核对结果 /
        # 看已忽略的发现，`show_page_menu`），旁边是「增加核对框」。「AI 核对」那颗键没了
        # ——模型用得上时拖进框就走 AI，它成了缺省，不再是一个要人去点的选项。
        # 悬停与读屏名就是名字本身（铁律 12；与资源页那枚「更多」同名）
        self._more_btn = IconButton("more", label="更多")
        self._more_btn.clicked.connect(self.show_page_menu)
        head.addWidget(self._more_btn)
        # 右上角「增加核对框」（2026-09-11 用户）：三份四份一起对时两两都比
        self._add_box_btn = QPushButton("增加核对框")
        mark_anchor(self._add_box_btn, "add")       # 新手引导的锚（config/prompt_tour.md `page:check`）
        set_btn_role(self._add_box_btn, "primary")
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
        self._box_area.setFixedHeight(T.px(_BOX_AREA_MIN_PX))
        layout.addWidget(self._box_area)
        # 框里放了几份就长多高（`_fit_box_area`）：框里的清单一变、页面一变高就排一次，同一轮里只算一遍
        self._box_fit_timer = QTimer(self)
        self._box_fit_timer.setSingleShot(True)
        self._box_fit_timer.setInterval(0)
        self._box_fit_timer.timeout.connect(self._fit_box_area)
        # 那一排横着滚的那一条出来 / 收回去也重排一次（2026-11-09 checkui-7）：框多到要横着滚时它占掉框区下沿十几像素，
        # 不重排的话最后一行压在滚动条底下、清单里冒出竖向滚动条。加框、窗口变窄、框里换了更长的名字都会让它出来
        self._box_area.horizontalScrollBar().rangeChanged.connect(lambda *_a: self._schedule_box_fit())
        # 那一排里进了 / 出了一个框也重排一次（2026-11-09 checkui-6，见 `eventFilter`）：眼睛「核对」小窗借走框、还回来
        self._box_holder = holder
        holder.installEventFilter(self)
        for _ in range(_MIN_BOXES):
            self.add_box(quiet=True)

        # 「核对要求」（2026-11-04 用户：「需要能手动提要求……包括打字」）：打一句，回车或离开这一格就按它重核。
        # 占位与读屏名都只是这四个字（铁律 12：不举例、不说怎么写；怎么写在新手引导与《使用手册》里）
        self._focus_text = ""
        self._focus_edit = QLineEdit()
        self._focus_edit.setObjectName("checkFocus")
        bare_placeholder(self._focus_edit, orchestrate.focus_name())
        name_tip(self._focus_edit, orchestrate.focus_name())
        self._focus_edit.setClearButtonEnabled(True)
        self._focus_edit.returnPressed.connect(self._on_focus_edited)
        self._focus_edit.editingFinished.connect(self._on_focus_edited)
        # 点了那枚清空的叉：字一空就照全部核（不用再回车）
        self._focus_edit.textChanged.connect(lambda t: self._on_focus_edited() if not t.strip() else None)
        mark_anchor(self._focus_edit, "focus")     # 新手引导的锚（config/prompt_tour.md `page:check`）
        layout.addWidget(self._focus_edit)

        # **总结区 2026-09-17 按用户要求砍掉了**（原话「总结的功能也没有砍掉」，
        # 是 09-16「把结论的这一栏直接删掉不要了」那句的完整范围——上一轮我只删了
        # 「结论：…」那一行，没把整块拿掉）。它原先摆的三样（分级计数 / 对上了什么 /
        # 最集中的几类）**都没有丢**：全在「复制核对报告」出的那份报告里
        # （`bll/check/report_text.build`；当时是三节，2026-09-20 起并成两节，
        # 分级计数进了开场那句、对上了什么进了第二节），而那份报告本来就是拿去发给人的。
        # 页面上不再摆第二处结论——同一件事两个地方说，正是 09-14「晦涩难懂」的成因。
        #
        # 原地换成过**只给 AI 用**的一块（2026-09-17 用户：「没有一个地方专门贴 ai 的输出」），
        # 摆的是「AI 核对（模型 X）：AI 看了 N 份文件，认为…。数字全部由模块算。」与 AI 认表的经过。
        # 2026-10-15 用户：「不要出现任何关于ai的工作状况的提醒文字」（铁律 12 延伸）——那一块装的全是
        # AI 怎么干的活，整块撤了（`checkAiTitle` / `checkAiText` 两枚标签一起没了）。AI 看出来的东西
        # 本身照旧是报告里的发现（rule_id `ai-` 开头）。

        # 出「核对报告」要用的四样（每跑完一次核对就换一份）。**页面自己不算数**，
        # 全部原样来自 CheckReport 与 describe_boxes（铁律 3）。
        self._report_rules: list[str] = []
        self._report_tallies: list = []
        self._report_scope = ""
        self._report_heading = ""

        #: 报告抬头下面那几行：这一次的核对要求读成了什么（`BoxRun.focus_lines`，2026-11-04）
        self._report_focus_lines: list = []

        # 分区（要处理的 / 没核成的 / 全部）**那三颗键 2026-11-04 撤了**（用户「呈现过于复杂……强调核对出来的错误即可」）：
        # 报告本身先摆问题、其余收成三行，再分三拨看只是多一道手续。分区那一维 2026-11-15 也拿掉了，行只按级别筛。
        report_row = QHBoxLayout()
        report_row.setSpacing(8)
        # 「核对报告」（2026-09-15 用户：核对报告要出简单版，比手写范本更简洁）。
        # 出的是纯文本，直接进剪贴板——能发微信、能贴进邮件。**刻意不弹窗**：
        # QMessageBox 那条路在 PySide2 + offscreen 上必段错误（CLAUDE.md 比例注记那条），
        # Win7 版的模态关根本验不到它。
        # 报告 2026-09-20 起只有两节（`report_text.build_lines`）：对上了什么与没核成的
        # 都并在第二节里。
        # 2026-09-26 起是一枚「复制」图标键；2026-09-28 起悬停与读屏名就是「复制核对报告」这个名字
        self._report_btn = IconButton("copy", label="复制核对报告")
        self._report_btn.clicked.connect(self._copy_report)
        report_row.addWidget(self._report_btn)
        report_row.addStretch()

        # 「按哪一列对」（2026-09-14 用户：「是要加一个选择器，但是要提供默认选项」）。
        # 只对**通用表格比对**有意义——认得出是料单/合同/任务单时，对齐键是玻璃编号，
        # 由业务规则定死，不该让人改。所以这一组平时整个藏起来（`_key_row`）。
        # 第一项恒为「自动（猜出来的那一列）」，就是默认选项；其余是两边都有的列。
        self._key_column = ""               # ""=自动
        self._key_label = QLabel("按哪一列对")
        self._key_label.setProperty("class", "infoText")
        self._key_box = QComboBox()
        self._key_box.currentIndexChanged.connect(self._on_key_column_changed)
        report_row.addWidget(self._key_label)
        report_row.addWidget(self._key_box)
        self._key_label.hide()
        self._key_box.hide()
        layout.addLayout(report_row)

        # 报告直接摆进页面。原先表在上、详情条在下（可拖的 QSplitter），详情条没选中时
        # 常驻一句「选中上面任意一条，这里会把整段说明摆出来」——2026-09-25 用户拍板这类
        # 备注式叙述全砍。「话看得全」的去处是每一行的 tooltip（含应该是 / 实际是 / 在哪儿）。
        # 2026-09-28 铁律 12：选中一行**什么都不做**——原先会在提示条后面接一句
        # 「双击这一行，我把……打开」（`_on_row_selected` / `_locate_hint`），那是用法说明，删了。
        self._table = QTableWidget(0, len(_COLUMNS))
        # 新手引导「结果在下面」指的是这张报告表（右上角那行 `_summary` 闲着时是空的，指不着）
        mark_anchor(self._table, "summary")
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
        # 报告那一列要能折行：逐条说明本来就长（最长 208 字），一列摆不下就得折，
        # 不然又回到「只看得见前几个字」（2026-09-16 用户报过一次）
        self._table.setWordWrap(True)
        self._table.verticalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents)
        # 双击 = 打开那份文件并尽量停在出问题的那一处（2026-09-14 用户第 2 条）
        self._table.itemDoubleClicked.connect(self._locate_row)
        # 眼睛那个小浮层借这张表当「核对完的那段报告」（见 compact_parts）
        layout.addWidget(self._table, stretch=1)

        # 右键打开出问题的那份文件（用户反馈第 4 条）
        self._rows: list[dict] = []
        self._menu = install_row_menu(
            self._table, kind="check_finding", label="核对发现",
            # 报告一条占好几行，所以经 `_finding_at` 换算；抬头那几行给 None，
            # 右键菜单自己会因为拿不到行而不摆「忽略」那几项
            row_getter=lambda i: (self._rows[self._finding_at(i)]
                                  if self._finding_at(i) >= 0 else None),
            on_ask=self._ask_about, on_result=lambda s: self._hint.setText(s),
            extra=self._extend_menu)
        self._menu.ask_ai.connect(self.ask_ai)

        #: 2026-09-28 铁律 12 起本页**不再显示**这条提示条（空库时那句「还没有核对记录…」与
        #: 「去资源页导入」「去设置页登录」两颗指路键都删了）。对象留着：壳层与用例按 `_bar` 找它。
        self._bar = HintBar()
        self._bar.navigate.connect(self.navigate)
        layout.addWidget(self._bar)

        #: 提示条：只写结果（刚做的那一下成没成、跑到哪、为什么没成）。闲着时是空的（铁律 12）。
        self._hint = QLabel("")
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)
        #: 转圈：核对跑着的时候在提示条左边转（2026-09-15 用户「加载的时候要有转圈的动画」）。
        #: 读一份 20MB 图纸十几秒，此前屏幕上只有一行不会动的「正在读…」。
        self._busy = BusyHintRow(self._hint)
        layout.addWidget(self._busy)
        wire_button_cursors(self)
        self._apply_features()

    # ---- 岗位：这一页摆哪几样（2026-11-02） ----

    def _apply_features(self) -> None:
        """按岗位把用不了的子功能从这一页上拿掉（根本不摆，不是灰着；判据只在 `bll/auth/features.py`）：
        「复制核对报告」那颗键在这里藏；「···」里的「导入文件到这一单」建菜单时问；AI 核对那条路在
        `_schedule_check` / `run_box_check` 里按模块核对走。单机 / 没登录 / admin / 没岗位一样都不藏。"""
        self._feat.reload()
        self._feat.place(self._report_btn, "check.copy")

    def on_identity_changed(self) -> None:
        """登录 / 登出 / 刷新配置之后壳层逐页调：岗位可能换了，门重新开关一遍。"""
        self._apply_features()

    # ---- 核对框 ----

    def add_box(self, *, quiet: bool = False) -> CheckDropBox:
        """加一个核对框。返回新框（测试与 AI 都可能要拿它）。"""
        box = CheckDropBox(f"核对框 {len(self._boxes) + 1}", self, pick_items=True)
        box.set_role(box_role_text(len(self._boxes) + 1))
        # 新手引导只指头两个框（`box1` / `box2`）；后加的不打锚
        if len(self._boxes) < 2:
            mark_anchor(box, f"box{len(self._boxes) + 1}")
        box.changed.connect(self._schedule_check)
        box.changed.connect(self._sync_boxes_fold)
        box.rows_resized.connect(self._schedule_box_fit)
        # 框里一份 Excel 勾的工作表变了（2026-10-21）、「核对项」勾的变了（2026-11-04）：照放了文件一样重核
        box.picks_changed.connect(lambda _p: self._schedule_check())
        box.clicked.connect(lambda b=box: self.show_box_menu(b))
        # 右键框里一份文件「另存为…」那一句结果（2026-10-26）
        box.notice.connect(lambda said: self._hint.setText(said))
        # 资源页文件列表拖来的库里的文件（2026-10-07）：按编号取回再放进这个框，同「从这一单的文件里选」
        box.library_handler = lambda rows, b=box: self.take_library_files(b, rows)
        # 右键「粘贴」（2026-11-24 所有文件框都能粘贴）：右键哪个框就粘进哪个框
        box.paste_handler = lambda rows, paths, image, b=box: (
            self._paste_image_into(b, image) if image is not None else self._paste_into(b, rows, paths))
        self._boxes.append(box)
        # 插在末尾那根 stretch 之前——直接 addWidget 会排到 stretch 后面，看着像没加上
        self._box_row.insertWidget(self._box_row.count() - 1, box)
        wire_button_cursors(box)
        # 加了一个框，那一排可能要横着滚了：框区按新样子重排一次（2026-11-09 checkui-7，同 `remove_box`）
        self._schedule_box_fit()
        if not quiet:
            # 人点「增加核对框」是要往新框里放东西：收着就展开（2026-11-17）
            self._boxes_folded = False
            self._hint.setText(f"已加到 {len(self._boxes)} 个核对框。")
        self._sync_boxes_fold()
        return box

    def remove_box(self, box: CheckDropBox) -> str:
        """去掉一个框。**至少留两个**——少于两个就没有「框对框」这回事了。"""
        if len(self._boxes) <= _MIN_BOXES:
            said = f"至少要留 {_MIN_BOXES} 个核对框。"
            self._hint.setText(said)
            return said
        self._boxes.remove(box)
        self._box_row.removeWidget(box)
        box.setParent(None)
        box.deleteLater()
        for i, b in enumerate(self._boxes, start=1):
            b.set_title(f"核对框 {i}")
            b.set_role(box_role_text(i))      # 去掉一个框之后，谁是范本跟着变
        self._schedule_check()
        self._schedule_box_fit()
        self._sync_boxes_fold()
        said = f"已去掉一个框，现在有 {len(self._boxes)} 个。"
        self._hint.setText(said)
        return said

    # ---- 那一排核对框收 / 展（2026-11-17） ----

    def _on_boxes_fold(self, folded: bool) -> None:
        self._boxes_folded = bool(folded)
        self._sync_boxes_fold()

    def _sync_boxes_fold(self) -> None:
        """框里有没有文件、人收没收，摆那一行标题与框区：框全空 → 标题藏起来、框区摆着（空着的框是放文件的地方）；
        有文件 → 标题摆着，收着时框区藏起来、标题后面写各框几份（数据）。"""
        bar = getattr(self, "_boxes_fold", None)
        area = getattr(self, "_box_area", None)
        if bar is None or area is None:
            return
        counts = [(b.title(), len(b.paths())) for b in self._boxes]
        has = any(n for _t, n in counts)
        if not has:
            self._boxes_folded = False
        folded = self._boxes_folded and has
        bar.setVisible(has)
        bar.set_folded(folded)
        bar.set_summary("　".join(f"{t}：{n} 份" for t, n in counts))
        if area.isHidden() != folded:
            area.setVisible(not folded)
            if not folded:
                self._schedule_box_fit()

    def _schedule_box_fit(self) -> None:
        timer = getattr(self, "_box_fit_timer", None)
        if timer is not None:
            try:
                timer.start()
            except RuntimeError:
                pass            # 关窗拆页面时计时器已经没了

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt 的名字
        """那一排框里进了 / 出了一个控件就重排框区（2026-11-09 checkui-6）：眼睛「核对」小窗借走框、还回来，加框、去框。
        小窗多半在本页藏着时还框（露出来那一下 `showEvent` 再排一次），也有本页一直摆着时还回来的——主窗口从最小化还原、
        小窗还开着，人点侧栏「核对」：本页本来就是当前页，没有 showEvent，原先框区就停在借走时那个高度。"""
        if obj is getattr(self, "_box_holder", None) and event.type() in (QEvent.Type.ChildAdded,
                                                                         QEvent.Type.ChildRemoved):
            self._schedule_box_fit()
        return super().eventFilter(obj, event)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt 的名字
        """露出来那一下把框区重排一次（2026-11-09 checkui-6）。`_fit_box_area` 页面藏着时不算（量不准），
        而藏着的这段时间框里的文件可能变了——眼睛「核对」小窗借走框、在小窗里清空或放进几份再还回来，页面一直藏着；
        露出来时尺寸没变就没有 resizeEvent，空框行高加起来没变也不发 `rows_resized`，原先框区就停在旧的高度
        （清空了还占着 486px、报告被挤到下限；放进八份还是 196px、只露出一行半）。主窗口最小化后还原同样走这里。"""
        super().showEvent(event)
        self._schedule_box_fit()

    def _fit_box_area(self) -> None:
        """那一排核对框按框里最高的那一个要的高度长（2026-11-09 武清：用户报「没法在核对框1中放多个文件」，
        实查是放进去了、框区写死 196px 只露出一行半）。最矮还是原先那么高；长的那一截**只从核对报告多出来的地方借**
        ——报告至少留 `_REPORT_KEEP_PX`（结论那一句照样看得见），框区也不超过页面高度的一半，再多的文件在框里滚动。
        所以矮屏幕上基本是原样，屏幕够高才把每一份都摆出来。
        借到眼睛小窗里的框不算（它们的高度归小窗管）。页面没露出来不算——量不准。"""
        area = getattr(self, "_box_area", None)
        table = getattr(self, "_table", None)
        if area is None or table is None or not self.isVisible() or area.isHidden():
            return                      # 框区收着（2026-11-17）：不量，展开那一下再排
        base = T.px(_BOX_AREA_MIN_PX)
        need = max((b.wanted_height() for b in self._boxes if area.isAncestorOf(b)), default=0)
        bar = area.horizontalScrollBar()
        if need and bar is not None and bar.isVisible():
            need += bar.height()        # 框多了横着滚的那一条也占地方
        # 报告让得出来的那一截：框区长多少报告就矮多少，所以「现在的框区 + 报告超出下限的部分」是框区能到的最高。
        # 窗口变矮、报告已经不够下限时这一截是负的，框区跟着缩回去（最矮还是 base）
        room = table.height() - T.px(_REPORT_KEEP_PX)
        cap = max(base, min(area.height() + room, int(self.height() * _BOX_AREA_MAX_FRAC)))
        h = min(max(base, need), cap)
        if abs(h - area.height()) > 1:
            area.setFixedHeight(h)

    def _on_focus_edited(self) -> None:
        """「核对要求」那一格写好了（回车 / 离开这一格 / 清空）：字变了才重核。框是空的只记下，放了文件时照它核。"""
        text = str(self._focus_edit.text() or "").strip()
        if text == self._focus_text:
            return
        self._focus_text = text
        if any(b.paths() for b in self._boxes):
            self._schedule_check()

    def _item_picks(self) -> dict:
        """各框「核对项」勾的并成一份（{路径: {...}}）。"""
        out: dict = {}
        for b in self._boxes:
            out.update(b.item_picks())
        return out

    def _refresh_clicked(self) -> None:
        """「···」里的「刷新库里的核对结果」= 回到库里那一次的结果。框里有东西时顺手再比一遍。"""
        self._showing_boxes = False
        self.refresh()
        if any(b.paths() for b in self._boxes):
            self._schedule_check()

    def _schedule_check(self) -> None:
        """框里的文件变了：隔一拍再跑，把连续拖入合并成一次。

        关掉自动核对的时候（框被眼睛那个小浮层借走了）这里什么都不做——**跑不跑由那颗
        「核对」键说了算**。注意浮层那边会把框里「正在读…」那句话改掉：没人在读却说
        正在读，是本仓最不想再有的那种假话。
        框全空了就把读文件的备忘清掉（`from_files` 的进程级小缓存，2026-10-04）。
        """
        if not any(b.paths() for b in self._boxes):
            try:
                from bll.check.from_files import clear_read_memo

                clear_read_memo()
            except Exception:  # noqa: BLE001 - 清不掉只是多占一点内存
                pass
        if not getattr(self, "_auto_box_check", True):
            # 手动模式不自动跑；但正跑着的那趟看的已经不是框里现在这几份，照旧作废
            # （2026-09-27 复核实跑：小窗里点「核对」后按 × 拿掉一份，跑完那份又回到框里、× 还点不动）。
            # AI 那种请它停；不补跑——跑不跑由那颗「核对」键说了算
            if self._box_worker is not None:
                self._box_worker_stale = True
                if isinstance(self._box_worker, _AiCheckWorker):
                    self._box_worker.requestInterruption()
            return
        from bll.ai import availability     # 调用时取，conftest 钉的是模块属性

        # 等多久由「这一趟会不会走 AI」定：AI 一趟十几秒到一分钟，人拖第二份慢半拍就白跑
        # （这个岗位用不了「AI 核对」就照模型不可用那一支走：按模块核对，2026-11-02）
        ai_ok, _why = availability.llm_available()
        ai_ok = ai_ok and self._feat.ok("check.ai")
        self._debounce.setInterval(_AI_DEBOUNCE_MS if ai_ok else _DEBOUNCE_MS)
        if self._box_worker is not None:
            # 上一趟还在跑：记下「跑完再补一次」（`_clear_box_worker` 兑现）。跑着的是 AI 那种
            # 就请它停——它看的已经不是框里现在这几份，等它把过期的一趟跑完是白等一分钟。
            self._box_rerun_pending = True
            if isinstance(self._box_worker, _AiCheckWorker):
                self._box_worker_stale = True
                self._box_worker.requestInterruption()
            return
        self._debounce.start()

    def set_auto_box_check(self, on: bool) -> None:
        """开关「拖进框就自动对」。

        只有眼睛那个小浮层会关它（借走框的那段时间），还回去时原样打开。
        关掉的同时把已经排上队的那一拍撤掉，否则刚借走就会自己跑一次。

        **不碰提示条**（2026-09-28 铁律 12）：原先换模式时换上一句「放下就自动核对」/
        「然后点「核对」」，那是用法说明，两句都删了；提示条上此刻若有结果那句话，照旧留着。
        """
        self._auto_box_check = bool(on)
        if not self._auto_box_check and self._debounce.isActive():
            self._debounce.stop()

    def show_whole_report(self, on: bool) -> None:
        """整份报告摆出来，不按级别筛（浮层借走报告的那段时间）。

        **为什么非做不可**：AI 跳过来时这一页可能正按某一级筛着（`_filter`），`_refresh_visibility`
        会把别的级别那几行 `setRowHidden`，而浮层里没有「看全部」那颗键——于是那几条一条都不摆，
        借来的「复制核对报告」出的又是完整的，同一个小页面上屏幕与剪贴板对不上
        （2026-09-23 对抗式复核用冠鲁那两份真文件实跑逮到：30 行里藏了 7 行；那时还有三颗分区键，
        2026-11-04 撤了，分区那一维 11-15 也拿掉了）。

        还回去时原样复位。
        """
        if on:
            if getattr(self, "_saved_view", None) is None:
                # **只存筛选，不存 `_severities`**：那一格是**这一次跑出来的发现有哪些级别**，
                # 由 `_show_findings` 每次重算，存下来再还回去等于拿借之前那一次的级别去配借着时跑出来的结果
                # （2026-09-23 对抗式复核逮到）。
                self._saved_view = self._filter
            self._filter = ""
        else:
            saved = getattr(self, "_saved_view", None)
            if saved is None:
                return
            self._filter = saved
            self._saved_view = None
        self._refresh_visibility()

    def recheck_soon(self) -> None:
        """隔一拍按框重跑一次（走本页自己的防抖）。

        浮层收起来时用它把「在小页面里放进去却一次没核过」的那几份交回本页的规矩
        ——那一页的规矩是「放下就自动核对」。公开一个名字是为了**别让别处去碰
        `_schedule_check`**：那是私有的防抖闸门，什么时候是空操作由本页说了算。
        """
        self._schedule_check()

    def is_box_check_running(self) -> bool:
        """按框核对这会儿跑着没有。浮层拿它判「这一下到底跑起来没有」——
        **别去在返回的那句人话里找子串**，那句话改一个字，浮层就哑了。"""
        return self._box_worker is not None

    def current_hint(self) -> str:
        """提示条上此刻那句话（浮层借框的时候把它摆到自己的说明行上——那条提示条没借过去，
        AI 一趟几十秒里小窗上只有一个圈在转，2026-09-27 复核实跑看到的）。"""
        return str(self._hint.text() or "")

    def workers_running(self) -> bool:
        """两种工人（按框核对 / 按库里那一单核对）有没有还在跑的。壳层退出前问。"""
        return any(w is not None and w.isRunning() for w in (self._box_worker, self._run_worker))

    def stop_workers(self) -> None:
        """退出前把两种工人收干净（2026-09-27 S4 复核抓到）：它们是这一页的子 QThread，
        自动走 AI 之后一趟几十秒是常态，页面随窗口析构时里面还在跑就是 0xC0000409。
        请它停（AI 那种收到下一片就停）、**等到停**（同 brain_tasks / upload_tasks 那条：等 3 秒就放手
        照样崩），之后这一页不再起新工人——排队送回来的 `done` 里可能还会想起一个。
        """
        self._closing = True
        self._debounce.stop()
        for w in (self._box_worker, self._run_worker):
            if w is None:
                continue
            try:
                if w.isRunning():
                    w.requestInterruption()
                    w.wait()
            except RuntimeError:
                pass          # 已经被 Qt 释放了

    def compact_parts(self) -> dict:
        """眼睛那个小浮层要借走的那几件（2026-09-23）。

        用户要的小页面是「两个框 + 一个核对键 + 一个添加核对框键，点了以后这些框和键都
        消失，变成一段核对完的报告」。报告那一段**借这一页现成的**（`_table`）：
        它已经是 `report_text.build_lines` 排好的逐条报告，每一行记着自己是第几条发现，
        双击跳原件、右键那一套都挂在上面——照着再写一份就会两边不一样，而不一样的那一份
        不会有任何一句话说出来。

        「核对」与「增加核对框」两颗键由浮层自己摆：前者这一页压根没有（这一页的规矩是
        拖进去就自动对），后者按下去会把新框插进这一页那一排（此刻正藏着），人看不见。
        两颗都只是转身调本页的 `run_box_check()` / `add_box()`，规矩仍只有一份。
        """
        return {
            "boxes": list(self._boxes),
            "report": self._table,
            "copy_btn": self._report_btn,
            "foot": [self._busy],
        }

    def run_box_check(self) -> str:
        """按框核对一次。返回中文人话（AI 走这条路时这句会回灌给模型）。"""
        # 第三格：这一框里每份 Excel 勾了哪几张表（2026-10-21）
        jobs = [(b.title(), b.paths(), b.sheet_picks()) for b in self._boxes if b.paths()]
        if not jobs:
            self._showing_boxes = False
            self._clear_report_state()
            self._hint.setText(orchestrate.EMPTY_BOXES)
            self.refresh()
            # 返回的这句浮层也会原样摆出来（`eye_dock._on_run_check`），所以同提示条一个口径
            return orchestrate.EMPTY_BOXES
        if self._box_worker is not None:
            self._box_rerun_pending = True     # 上一次还在跑，跑完再补一次，不丢这次改动
            return orchestrate.STILL_RUNNING
        # **模型用得上就走 AI，用不上才是纯模块**（2026-09-27 用户拍板「只要能有 ai 参与就默认
        # 用 ai 而非模块，模块只是辅助 ai」）。判据只此一处：`bll/ai/availability.llm_available`。
        from bll.ai import availability     # 调用时取，conftest 钉的是模块属性

        ai_ok, _why = availability.llm_available()
        # 这个岗位用不了「AI 核对」：照模型不可用那一支，按模块核对（2026-11-02）
        self._start_box_worker(jobs, use_ai=ai_ok and self._feat.ok("check.ai"))
        # 2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒（铁律 12 延伸）——原先两句是
        # 「已开始核对：AI 先看这几份文件，数字由模块算，比完会在下面列出结果。」与
        # 「已开始按核对框比对（这一次没用 AI：…），比完…」，走不走 AI、「比完会在下面」都删了
        return orchestrate.STARTED

    def _start_box_worker(self, jobs: list, *, use_ai: bool) -> None:
        """起那唯一一条按框核对线程。`use_ai` 定起哪一种；两种都落在 `_box_worker` 这一个槽位，
        跑完都到 `_clear_box_worker`（圈停在那儿、「跑完再补一次」也在那儿兑现）。"""
        if getattr(self, "_closing", False):
            return                      # 程序正在退出（`stop_workers` 之后），不再起线程
        for b in self._boxes:
            if b.paths():
                b.show_reading()
        self._busy.set_busy(True)
        self._box_worker_stale = False
        # 进度两种线程说同一句中性的话（2026-10-15：原先 AI 那种写「AI 正在看这些文件……」，
        # 界面上不说 AI 怎么干的活；两句不一样也等于在说走没走 AI）
        self._hint.setText(orchestrate.PROGRESS)
        want = {"key_column": self._key_column, "focus_text": getattr(self, "_focus_text", ""),
                "picks": self._item_picks()}
        if use_ai:
            worker = _AiCheckWorker(jobs, self, **want)
            worker.done.connect(self._on_ai_checked)
            worker.partial.connect(lambda got, w=worker: self._on_ai_partial(w, got))
        else:
            worker = _BoxCheckWorker(jobs, self, **want)
            worker.done.connect(self._on_box_checked)
        worker.progressed.connect(lambda line, w=worker: self._on_box_progress(w, line))
        worker.finished.connect(self._clear_box_worker)
        # 收尾槽跑完再交给 Qt 收（2026-10-04 W11，F6-9）：它是这一页的子对象，光把引用置 None
        # 收不掉，每跑一趟留一个 QThread 和它手上的结果到程序退出
        worker.finished.connect(worker.deleteLater)
        self._box_worker = worker
        worker.start()
        # 本机使用记录（2026-10-08，`bll/use_log.py`；后台画像读它）：只记走 AI 还是模块、几个框有东西
        from bll import use_log

        use_log.record("check", mode="ai" if use_ai else "module", boxes=len(jobs))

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
        self._report_focus_lines = []

    def _show_nothing(self) -> None:
        """清成空白：报告状态、提示条、右上角那一句、表格。库里没有核对记录时（`refresh`）与闲着进本页时
        （`on_enter`，2026-10-11）同一份。

        空着就空着（铁律 12）：原先弹一条「还没有核对记录。放下就自动核对……也可以先到资源页……」
        外加「去资源页导入」那颗指路键，2026-09-28 删了。报告状态也要跟着空，否则这一页会拿
        上一次按框核对的规则名单出一份报告（见 `_clear_report_state`）。
        """
        self._clear_report_state()
        self._hint.setText("")
        self._summary.setText("")
        self._summary.set_tip("")
        self._table.setRowCount(0)
        self._rows = []
        self._severities = []

    def _say_run_result(self, text: str) -> None:
        """这一次核对的结果那句话写上提示条。

        2026-09-28 起选中一行不再往提示条上接「怎么办」（铁律 12），所以也不用再记下来
        等着放回去（原先的 `_run_hint` 与 `_on_row_selected` 一并删了）。
        """
        self._hint.setText(text)

    def _on_box_progress(self, worker, line: str) -> None:
        """跑着的那一趟到哪了（2026-12-14 用户：「如果是长时间任务要告诉用户核对实时进度和预估时间」）。
        不是现在这一趟的（已经换下来、或框里的文件变了被请停的）不摆，免得盖掉结果那一句。"""
        if worker is not self._box_worker or self._box_worker_stale:
            return
        self._hint.setText(line)

    def _clear_box_worker(self) -> None:
        # 接的是 QThread.finished，**成功与失败两条路都会到这里**——
        # 只在 _on_box_checked 的成功分支停圈的话，读不出来时圈会一直转。
        # 后面那个「跑完再补一次」会重新开圈，所以这里先停是对的。
        # 模块那种与 AI 那种线程都落在这一个槽位、都到这里收尾（2026-09-27 起只有一个槽位）。
        self._box_worker = None
        self._box_worker_stale = False
        self._busy.set_busy(False)
        if self._box_rerun_pending:
            self._box_rerun_pending = False
            if self._auto_box_check:
                self._schedule_check()
            else:
                # **手动模式下这一趟是人明确点过的**，`_schedule_check` 在那时是空操作，
                # 于是「等它跑完会自动再对一遍」成了一句永远不会兑现的承诺——
                # 人看到那句话就不会再点，而他改过的文件根本没进过这一趟
                # （2026-09-23 对抗式复核实跑逮到）。承诺过就得跑。
                self.run_box_check()

    def _stale_note(self) -> str:
        """跑着的那趟看的已经不是框里现在这几份、作废时说的话——**按模式说**：
        自动模式会补跑（`_clear_box_worker` 兑现），手动模式（框被浮层借走）不补；
        说「马上再对一遍」而不对，就是本仓最不想再有的假话。
        手动模式原先还接一句「改好之后再点一次「核对」」，是下一步，2026-09-28 删了（铁律 12）。"""
        return orchestrate.stale_note(getattr(self, "_auto_box_check", True))

    def _boxes_stop_reading(self, why: str) -> None:
        """一趟没出结果（出错 / 作废）时把框从「正在读…」放下来（2026-09-27 复核实跑逮到：
        AI 那条路出错之后框上一直挂着「1 份文件，正在读…」）。行照框里此刻的文件摆、说明留空。"""
        for widget in self._boxes:
            paths = widget.paths()
            if paths:
                widget.set_result(orchestrate.box_files_said(len(paths), why), [(p, "") for p in paths])

    def _on_box_checked(self, boxes, report, error: str) -> None:
        if self._box_worker_stale:
            # 手动模式下模块那种也会被标作废（`_schedule_check`）；AI 那种在 `_on_ai_checked` 里先拦
            self._boxes_stop_reading(orchestrate.BOX_STALE)
            self._say_run_result(self._stale_note())
            self.box_check_shown.emit(False)
            return
        if report is None:
            self._boxes_stop_reading(orchestrate.BOX_NOT_DONE)
            self._say_run_result(error or orchestrate.NO_RESULT)
            self.box_check_shown.emit(False)
            return
        from bll.check.from_files import describe_boxes

        catalog = getattr(self._box_worker, "catalog", None)
        for widget in self._boxes:
            # 各框读出来的清单交给框：下面 set_result 照它摆「核对项」那一格（2026-11-04）
            widget.set_catalog(catalog)
            box = next((b for b in boxes if b.label == widget.title()), None)
            if box is None:
                continue
            # 传路径不传 `f.name`：名字由框按登记的原名翻（`display_name`）。原先传的是
            # `BoxFile.name`（= 文件名），云端取回的文件一跑完核对就从原名退回成哈希名
            # （2026-09-27 改框成行控件时顺手修的）。
            # **只摆框里此刻还在的那几份**：跑的这几秒里人可能已经按 × 拿掉一份，照 `box.files`
            # 原样摆回去就是一行「幽灵」——它不在 `_paths` 里，× 点了也没反应（复核实跑逮到）
            now = widget.paths()
            widget.set_result(box.summary_text(),
                              [(f.path, f.note) for f in box.files
                               if any(_same_box_path(f.path, p) for p in now)])

        self._showing_boxes = True
        self._sync_key_selector(boxes)
        self._report_rules = list(report.checked_rules)
        self._report_tallies = list(getattr(report, "tallies", []) or [])
        self._report_scope = describe_boxes(boxes)
        self._report_heading = orchestrate.BOX_HEADING
        self._report_focus_lines = list(getattr(self._box_worker, "focus_lines", []) or [])
        self._show_findings([f.model_dump() for f in report.findings])
        # 右上角只说「这是谁跑的」，**结论归结论区一处说**（2026-09-14）：
        # 原先这里写「通过」、正下方写「6 处提醒」，同屏打架，而「通过」只表示没有 error
        self._summary.setText(orchestrate.summary_line(boxes))
        self._summary.set_tip(orchestrate.SCOPE_PREFIX + describe_boxes(boxes))
        # 2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒（铁律 12 延伸）——原先开头两句
        # 「这一次没用 AI（…），按模块核对。」「结果不写进数据库。」删了（后者是 09-28 留下的那个事实，
        # 这一轮按「提醒」一并删）。下面只说这一次读了哪几份（数据）与两个子步骤的结果：
        # 词表没装上（没登录时词典打不开，语义规则的措辞会像查过词典一样——人得知道这一次没查），
        # 行号补得怎么样（有几条查不到行号是常态，但人得看得出「这一次到底有没有查」，铁律 3）
        vocab_note = str(getattr(self._box_worker, "vocab_note", "") or "")
        row_note = str(getattr(self._box_worker, "row_note", "") or "")
        self._say_run_result(orchestrate.result_sentence(boxes, row_note, vocab_note))
        # 报告摆好了才说「跑完了」——放在最后一句，中途 return 的那几条路不会误报成功
        self.box_check_shown.emit(True)

    # ---- AI 核对（2026-09-16）：AI 先看、模块算 ----

    def _on_ai_partial(self, worker, got) -> None:
        """核对员还在查：规则与初看的结果先摆上（2026-12-14 用户「可以先摆常规检查结果」）。
        圈照转、进度那一句照旧每秒换；查完 `_on_ai_checked` 整份换成最后那份。
        不是现在这一趟的、已经作废的（框里的文件变了）不摆。"""
        if worker is not self._box_worker or self._box_worker_stale or got.report is None:
            return
        self._on_box_checked(got.boxes, got.report, "")

    def _on_ai_checked(self, boxes, result, error: str) -> None:
        if self._box_worker_stale:
            # 框里的文件在 AI 看的时候变了（`_schedule_check` 请它停的），这一趟看的已经不是
            # 现在这几份。作废、说一句（自动模式等 `_clear_box_worker` 按新的再对一遍，
            # 手动模式请人再点）——不摆过期的结果，也不静默丢掉。
            self._boxes_stop_reading(orchestrate.BOX_STALE)
            self._say_run_result(self._stale_note())
            self.box_check_shown.emit(False)
            return
        if result is None or getattr(result, "report", None) is None:
            self._boxes_stop_reading(orchestrate.BOX_NOT_DONE)
            self._say_run_result(error or orchestrate.NO_RESULT)
            # 没出结果也要告诉浮层「这一次没成」，不然它一直等在「正在核对」上
            self.box_check_shown.emit(False)
            return
        # 表格、报告、提示条全走按框核对那条路（口径只有一份；词表没装上那句也在那儿说，
        # 它从 `self._box_worker.vocab_note` 取——此刻那就是这条 AI 线程）。
        # 2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒（铁律 12 延伸）——原先这里另换抬头
        # 「核对报告 · AI 核对」、右上角「AI 核对 · N 个框」、报告「比的是」后面接「AI 核对（模型 X）：
        # AI 看了…」、AI 自己那一块、提示条「AI 这一步没成（…），按模块核对。」，都删了
        self._on_box_checked(boxes, result.report, "")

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
        menu = QMenu(self.dialog_parent())
        # 排在最前：按**库里**这一单名下的文件挑，只在云端的也拉得回来。
        # 2026-09-11 用户报「核对功能没法从云数据库里拉文件」——查实核对页从头到尾没有
        # 一行走云端，三条挑文件的路全是在本机目录里翻，而真库 79 份文件里 78 份
        # 本机根本没有实体（都在 OSS 上）。别的路照旧留着，它们各有各的用处。
        act = menu.addAction("从这一单的文件里选（含云端）")
        act.setEnabled(has_order)          # 没有当前单时灰着，不说为什么（铁律 12）
        act.triggered.connect(lambda _=False: self._pick_from_order_files(box))
        # 2026-09-15 删掉三条走本机归档目录的路（用户「所有链接本地盘的接口全都弃用」）：
        # 「从本机备份文件夹里选」「从已链接的客户文件夹里选」「在文件管理器里打开当前单文件夹」。
        # 留下的两条是**人当场从电脑上选**——那不是「链接本地盘」，是正当的输入口。
        for text, handler in (("从电脑上选文件…", self._pick_from_any_folder),
                              ("整个文件夹都放进来…", self._pick_whole_folder)):
            a = menu.addAction(text)
            a.triggered.connect(lambda _=False, h=handler, b=box: h(b))
        # 剪贴板上有文件（资源页复制的、资源管理器复制的）或一张截图才点得动（2026-10-13 / 10-21，同 Ctrl+V）
        from ui.widgets.paste_files import has_clipboard_files, has_clipboard_image

        a = menu.addAction("粘贴")
        a.setEnabled(has_clipboard_files() or has_clipboard_image())
        a.triggered.connect(lambda _=False, b=box: self.paste_into(b))
        menu.addSeparator()
        a = menu.addAction("清空这个框")
        a.setEnabled(bool(box.paths()))
        a.triggered.connect(lambda _=False, b=box: b.clear_files())
        a = menu.addAction("去掉这个框")
        a.setEnabled(len(self._boxes) > _MIN_BOXES)
        a.triggered.connect(lambda _=False, b=box: self.remove_box(b))
        if self._exec_dialogs:
            # 用完交给 Qt 收（2026-10-04 W11，F9-11）；不 exec 的那条路（用例要翻菜单项）不收
            from activity.file_fetch import dispose

            try:
                menu.exec(box.mapToGlobal(box.rect().bottomLeft()))
            finally:
                dispose(menu)
        return menu

    def _pick_from_any_folder(self, box: CheckDropBox) -> str:
        return self._pick_files(box, self._last_import_dir)

    def order_file_rows_or_why(self) -> tuple[list[dict], str]:
        """当前单名下、**库里**登记的单据文件（不列导出文书与台账），外加一句「为什么列不出来」。
        （只回列表的 `order_file_rows()` 应用里没人调、只剩用例，2026-10-04 第五波合并删了。）

        **空列表不等于「没有文件」**（2026-09-15）：公司库要登录才连（`db.company_db_login_gate`），
        没登录时 `db.connect()` 抛 DbUnavailable，原先这里 `except OSError: return []`，
        上层就对着一张根本没打开的库说「名下库里还没有登记任何单据文件」。当天用户在格式页
        报的「读不了文件」就是这一类错话（那边已改），核对页同一条路一并改：
        连不上库的原因原样带给用户（铁律 6）。

        认的是 `files` 表而不是某个目录——这条路因此不受「归档目录对不上」影响
        （改过客户名/项目名、换号没搬目录、数据盘从 D 换到 E 都一样），
        也是唯一一条能看见**只在云端**那些文件的路。

        哪几份、每一行写什么，与整理页那扇窗共用 `activity/order_file_choices`（2026-10-04 第五波 W21）：
        原先这里只认 files.order_id——只经任务单挂上这一单的 PDF 挑不到；现在按资源页这一单的文件夹
        那份五路并集挑，仍只不列导出文书与台账（2026-09-11 立的口径），转格式产物与图纸文字清单照列
        （理由见 order_file_choices 文件头）。
        """
        ctx = self.order_context()
        oid = ctx.get("order_id")
        if oid is None:
            return [], ""
        from bll.store.order_file_choices import list_order_files
        from bll.store.customer_overview import CHECK_PICKER_SKIPS

        return list_order_files(oid, skip_kinds=CHECK_PICKER_SKIPS)

    def _pick_from_order_files(self, box: CheckDropBox) -> str:
        """「从这一单的文件里选（含云端）」：按库里的记录挑，只在云端的先拉回来再读。"""
        from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QLabel,
                                       QListWidget, QVBoxLayout)

        ctx = self.order_context()
        if ctx.get("order_id") is None:
            said = "没有当前单。"
            self._hint.setText(said)
            return said
        from bll.store.order_ops import order_said

        # 2026-10-23：这一单的叫法是订单号；没号用客户与项目认（订单号未提供）
        who = order_said({"order_no": ctx.get("order_no"), "customer": ctx.get("customer"),
                          "project_name": ctx.get("project")})
        rows, why = self.order_file_rows_or_why()
        if why:
            # 库没打开（多半是没登录）——这不是「没有文件」，是「看不到」，两句话不能混。
            # 原因原样说（铁律 6）；原先另弹一条「去设置页登录」的指路键，2026-09-28 铁律 12 删了
            self._hint.setText(why)
            return why
        if not rows:
            said = f"{who}名下没有单据文件。"
            self._hint.setText(said)
            return said
        if not self._exec_dialogs:
            return f"{len(rows)} 份可选。"

        dlg = QDialog(self.dialog_parent())
        dlg.setWindowTitle(f"从这一单的文件里选（放进「{box.title()}」）")
        v = QVBoxLayout(dlg)
        # 只摆数据：哪一单、几份（原先还有「可多选：」与「要从云端拉回来」的说明，铁律 12 删了；
        # 每一份在哪儿写在它自己那一行上）
        v.addWidget(QLabel(f"{who}名下 {len(rows)} 份"))
        lst = QListWidget()
        lst.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        from bll.store.order_file_choices import choice_label

        for r in rows:
            lst.addItem(choice_label(r))       # 与整理页那扇窗同一句（2026-10-04 第五波 W21）
        lst.setCurrentRow(0)
        v.addWidget(lst)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("放进核对框")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        v.addWidget(buttons)
        from activity.file_fetch import dispose

        # 选中的那几行在收窗之前读出来，读完把窗交给 Qt 收（2026-10-04 W11：原先每开一次留一扇）
        try:
            accepted = dlg.exec() == QDialog.DialogCode.Accepted
            picked = [rows[i.row()] for i in lst.selectedIndexes()] if accepted else []
        finally:
            dispose(dlg)
        if not accepted:
            self._hint.setText("没有选择文件。")
            return "没有选择文件。"
        if not picked:
            self._hint.setText("没有选择文件。")
            return "没有选择文件。"
        return self._take_order_files(box, picked)

    def paste_files(self, rows: list[dict], paths: list[str]) -> str:
        """Ctrl+V 收文件（2026-10-13，口径在 `ui/widgets/paste_files`）：放进哪个框——指针停在哪个框上
        就是哪个；指针不在框上时放进第一个空着的框；都有文件了放进最后一个框。返回中文一句话。"""
        box = self._paste_target_box()
        if box is None:
            return ""
        return self._paste_into(box, rows, paths)

    def paste_image(self, image) -> str:
        """Ctrl+V 时剪贴板上只有一张图（截图，2026-10-21，口径在 `ui/widgets/paste_files`）：存成一份 PNG
        放进框里，挑哪个框同 `paste_files`。返回中文一句话。"""
        box = self._paste_target_box()
        if box is None:
            return ""
        return self._paste_image_into(box, image)

    def paste_into(self, box: CheckDropBox) -> str:
        """框菜单里的「粘贴」：剪贴板上的文件（或只有一张截图时那张图）放进这个框。"""
        from ui.widgets.paste_files import clipboard_files, clipboard_image

        rows, paths = clipboard_files()
        if not rows and not paths:
            image = clipboard_image()
            if image is not None:
                return self._paste_image_into(box, image)
        return self._paste_into(box, rows, paths)

    def _paste_into(self, box: CheckDropBox, rows: list[dict], paths: list[str]) -> str:
        if rows:
            return self.take_library_files(box, rows)
        if paths:
            _added, said = box.add_paths(paths)       # 同拖进这个框（框发 changed，这一页照常排核对）
            return said
        return ""

    def _paste_image_into(self, box: CheckDropBox, image) -> str:
        from ui.widgets.paste_files import save_image

        path, why = save_image(image)
        if not path:
            self._hint.setText(why)
            return why
        return self._paste_into(box, [], [path])

    def _paste_target_box(self) -> CheckDropBox | None:
        live = [b for b in self._boxes if b is not None]
        if not live:
            return None
        for b in live:
            if b.isVisible() and b.underMouse():
                return b
        for b in live:
            if not b.paths():
                return b
        return live[-1]

    def take_library_files(self, box: CheckDropBox, rows) -> str:
        """库里的这几份文件（资源页拖过来的、或右键「放进核对框 N」交过来的，2026-10-07）放进这个框。
        行是 {id, name}；没带编号的不收（回不了库，不猜）。取件同「从这一单的文件里选」（`_take_order_files`）。"""
        picked = []
        for r in rows or ():
            if not isinstance(r, dict) or r.get("id") is None:
                continue
            try:
                picked.append({"id": int(r["id"]), "name": str(r.get("name") or "")})
            except (TypeError, ValueError):
                continue
        if not picked:
            said = "交过来的文件没有库里的编号，没有放进核对框。"
            self._hint.setText(said)
            return said
        return self._take_order_files(box, picked)

    def _take_order_files(self, box: CheckDropBox, rows: list[dict]) -> str:
        """把库里选中的这几份文件拉到本机再放进框。拉不回来的**如实点名**（铁律 3）。

        2026-09-27 #13b：逐份 `blobs.ensure_local`（只在云上的要先下载）跑在
        `activity/upload_tasks.UploadTask`（后台线程）上——原先在界面线程上一份一份下载，
        选中几份大图纸那几十秒就是「点了没反应」。几份的字节进度合成底栏那一枚圈（按库里记的
        `size_bytes` 平移，同格式页「存进本单」的做法；整批大小不知道时圈按每一份自己的走），
        取回来了才在界面线程上 `_take` 进框（带库里登记的原名）。真在线程上跑时立刻返回
        「正在取回」并写进提示条；`upload_tasks.SYNC`（用例）当场跑完时返回的是取回之后那句话。
        """
        from activity import upload_tasks

        rows = [dict(r) for r in rows]

        def job(conn, report):
            from bll.store import blobs

            fn = blobs.ensure_local                # 调用那一刻才取，用例 monkeypatch 得进来
            sizes = [_file_size(conn, r) for r in rows]
            total = sum(sizes)
            done_before = 0
            paths: list[str] = []
            #: 取回来的本机路径 → 库里登记的原名。云端缓存按内容寻址叫 <sha256>.xlsx，不把原名
            #: 带给框，框里（以及跑完核对之后 `set_result` 重摆那一下）显示的就是一串哈希
            #: （2026-09-27 改框成行控件时查出：这里从来没传过 names，`display_name` 无名可翻）
            names: dict[str, str] = {}
            failed: list[str] = []
            for r, size in zip(rows, sizes):
                name = str(r.get("name") or "")

                def shifted(sent, one_total, who, base=done_before):
                    # 这一份自己的 (已传, 总) 平移到整批的位置上，圈才不会每换一份就归零；
                    # 整批大小不知道时只能按这一份自己的走（总不能报 0/0）
                    if total:
                        report(min(total, base + max(0, int(sent))), total, who)
                    else:
                        report(sent, one_total, who)

                try:
                    local, why = fn(conn, r, **upload_tasks.progress_kwargs(fn, shifted, name))
                except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
                    import sys

                    print(f"[check] 取文件失败 {r.get('id')}: {exc!r}", file=sys.stderr, flush=True)
                    local, why = "", "取这份文件时出错了"
                if local:
                    paths.append(str(local))
                    if name:
                        names[str(local)] = name
                else:
                    failed.append(f"{name}（{why or '找不到实体'}）")
                done_before += size
                if total:
                    report(done_before, total, name)   # 这份算完了（缓存命中不报进度，圈别卡在半路）
            if not paths:
                return {}, "选中的文件一份都没取回来：" + "；".join(failed), False
            return {"paths": paths, "names": names, "failed": failed}, "", True

        outcome: list = []

        def on_done(got, said, _ok):
            # 没跑成时 got 是 []（run_task 的口径）、said 是原因；一份都没取回来时 got 是 {}
            if not isinstance(got, dict) or not got.get("paths"):
                said = said or "选中的文件一份都没取回来。"
                self._hint.setText(said)
                outcome.append(said)
                return
            try:
                said = self._take(box, got["paths"], names=got["names"])
            except RuntimeError:
                # 取件挪到线程上之后（#13b）人可能在这几秒里把那个框删了（deleteLater）——文件取回来了，
                # 只是没地方放；说清楚，别让一张没了的框把结果吞掉
                said = f"取回了 {len(got['paths'])} 份文件，但那个核对框已经被删掉了，没放进去。"
                self._hint.setText(said)
                outcome.append(said)
                return
            if got["failed"]:
                said += f"　另有 {len(got['failed'])} 份没取回来：" + "；".join(got["failed"])
                self._hint.setText(said)
            outcome.append(said)

        upload_tasks.run_task(self, job, label="正在取回文件", on_done=on_done)
        if outcome:                                # 当场跑完了（SYNC）
            return outcome[0]
        said = f"正在取回 {len(rows)} 份文件……"
        self._hint.setText(said)
        return said

    def _pick_files(self, box: CheckDropBox, start_dir: str) -> str:
        from PySide6.QtWidgets import QFileDialog

        if not self._exec_dialogs:
            return ""
        paths, _flt = QFileDialog.getOpenFileNames(
            self.dialog_parent(), f"选择要放进「{box.title()}」的文件", start_dir, _IMPORT_FILTER)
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
            self.dialog_parent(), f"选一个文件夹放进「{box.title()}」", self._last_import_dir)
        if not folder:
            self._hint.setText("没有选择文件夹。")
            return "没有选择文件夹。"
        self._last_import_dir = folder
        return self._take(box, [folder])

    def _take(self, box: CheckDropBox, paths: list[str], *, names: dict | None = None) -> str:
        """`names`：路径 → 库里登记的原名（只有「从这一单的文件里选」那条路有；拖进来的本机文件不用）。"""
        _n, said = box.add_paths(paths, names=names)
        self._hint.setText(said)
        return said

    # ---- 跑库里那一单的核对（补件之后用；AI 的 run_check 工具走 bll 同一条路） ----

    def run_check(self, order_id: int | None = None) -> str:
        """发起一次**按库里那一单**的核对。返回中文人话——AI 走这条路时会回灌给模型。

        页面上已经没有「跑核对」按钮了（2026-09-11 用户），但这条路留着：
        从「···」里「导入文件到这一单」补件之后必须重跑，不重跑界面上还是补件之前的发现。
        跑在工作线程里，所以这里只返回「已开始」，**不假装同步完成**（铁律 3）。
        """
        if getattr(self, "_closing", False):
            return orchestrate.RERUN_EXITING
        if self._run_worker is not None:
            return orchestrate.RERUN_BUSY
        self._hint.setText(orchestrate.RERUN_PROGRESS)
        self._busy.set_busy(True)
        self._run_worker = _RunCheckWorker(order_id, self)
        self._run_worker.done.connect(self._on_checked)
        self._run_worker.finished.connect(self._clear_run_worker)
        self._run_worker.finished.connect(self._run_worker.deleteLater)   # 同 _start_box_worker
        self._run_worker.start()
        # 这句会被 `_after_import` 接在导入汇总后面写上提示条，所以只说结果、不带下一步
        return orchestrate.RERUN_STARTED

    def _clear_run_worker(self) -> None:
        self._run_worker = None
        self._busy.set_busy(False)

    # ---- 右上角「···」（2026-09-27：刷新 / 导入文件到这一单 / 看已忽略 收进一个菜单） ----

    def show_page_menu(self):
        """右上角「···」：这一页不常点的三件事。返回菜单（自检闸门与用例查项目用）。

        「导入文件到这一单…」没有当前单时置灰。导入走的仍是接单页那条路
        （`import_paths`，导完自动重跑落到的那一单）。
        「看已忽略的发现」是可勾选的，勾的状态就是此刻显不显示已忽略（`_toggle_dismissed`）。
        2026-09-15 起没有别的条目：「从已链接的客户文件夹里选」「打开这一单的文件夹」都是
        链接本地盘的接口，用户拍板全部弃用。
        2026-09-28 铁律 12：三条的说明悬停与「灰着为什么」一起删了（原 `_IMPORT_TIP` /
        `_NO_ORDER_WHY`），菜单也不再开 `setToolTipsVisible`。
        """
        from PySide6.QtWidgets import QMenu

        has_order = self.order_context().get("order_id") is not None
        # 手工 QMenu，不用 setMenu（Qt 会画三角箭头，违反铁律 5；同资源页「更多」）
        menu = QMenu(self.dialog_parent())
        if self._feat.ok("check.import"):           # 这个岗位用不了就根本不摆这一项（2026-11-02）
            act = menu.addAction("导入文件到这一单…")
            act.setEnabled(has_order)
            act.triggered.connect(lambda _=False: self._import_from_disk())
        act = menu.addAction("刷新库里的核对结果")
        act.triggered.connect(lambda _=False: self._refresh_clicked())
        act = menu.addAction("看已忽略的发现")
        act.setCheckable(True)
        act.setChecked(bool(self._show_dismissed))
        act.triggered.connect(lambda _=False: self._toggle_dismissed())
        if self._exec_dialogs:
            from activity.file_fetch import dispose

            try:
                menu.exec(self._more_btn.mapToGlobal(self._more_btn.rect().bottomLeft()))
            finally:
                dispose(menu)          # exec 期间已经被 Qt 收掉时不报错（PySide2 实见）
        return menu

    def _import_from_disk(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        if self._feat.off("check.import"):
            self._hint.setText(self._feat.said("check.import"))      # 硬走到：只说这一句（铁律 12）
            return
        if not self._exec_dialogs:
            return
        paths, _flt = QFileDialog.getOpenFileNames(
            self.dialog_parent(), "选择要补进这一单的资料", self._last_import_dir, _IMPORT_FILTER)
        if not paths:
            self._hint.setText("没有选择文件。")
            return
        from pathlib import Path

        self._last_import_dir = str(Path(paths[0]).parent)
        self.import_paths(paths)

    def import_paths(self, paths: list[str]) -> str:
        """把文件导进当前单（与资源页同一条路 `upload_tasks.run_import`），导完重跑核对。返回中文结果。

        重跑是要紧的一步：补了件不重跑，界面上还是补件之前的发现，人会以为没修好。

        **重跑的是文件真正落到的那一单**（2026-09-08 审出来的）：原先合同不认传进去的 order_id，
        按合同上的合同号自己找单，导合同十有八九落在另一张单上。2026-10-23 起纸面合同号不再读，合同落在
        传进去的那一单（之前挂过别的单的照旧回那一单，`importer.contract_order_id`）；按落到的那一单重跑这条照留。

        2026-09-27 #13b：导入跑在 `activity/upload_tasks.UploadTask`（后台线程）上，字节进度交给
        底栏那枚环形进度（壳层注进来的 `progress_sink`），跑完 `_after_import` 收尾（汇总写进提示条 /
        通知阶段条 / 对落到的那一单重跑核对）。真在线程上跑时这里**立刻**返回「已开始导入」并写进
        提示条，汇总等跑完再换上去；`upload_tasks.SYNC`（用例）当场跑完时返回的仍是导入那句汇总。
        """
        from activity import upload_tasks

        if self._feat.off("check.import"):
            said = self._feat.said("check.import")
            self._hint.setText(said)
            return said
        ctx = self.order_context()
        oid = ctx.get("order_id")
        if oid is None:
            said = orchestrate.NO_ORDER_IMPORT
            self._hint.setText(said)
            return said
        paths = [str(p) for p in (paths or [])]
        order_id = int(oid)
        target = {"customer": str(ctx.get("customer") or ""), "order_id": order_id}
        outcome: list = []

        def on_done(results, said, parsed_any):
            outcome.append(self._after_import(order_id, results, said, parsed_any))

        upload_tasks.run_import(self, paths, ctx=target, label="正在导入", on_done=on_done)
        if outcome:                      # 当场跑完了（SYNC）：那句汇总已经在手里
            return outcome[0]
        said = f"已开始导入 {len(paths)} 份文件。"
        self._hint.setText(said)
        return said

    def _after_import(self, order_id: int, results, said: str, parsed_any: bool) -> str:
        """导入跑完的收尾（界面线程）：汇总写进提示条、通知阶段条、对落到的那一单重跑核对。

        没跑成也走这里（`results=[]`、`said` 是中文原因）——结果从不静默丢掉；那时不重跑，
        也不说「只登记了档案」（什么都没登记上，那句就是假话）。返回最终那句话。
        """
        self._hint.setText(said)
        self.notify_stage_changed()
        if parsed_any:
            # 只跑收到了单据的那一单，别把全库再跑一次；合同另落一单时跑的是它落到的那一单（orchestrate.rerun_target）
            said += " " + self.run_check(orchestrate.rerun_target(order_id, results))
            self._hint.setText(said)
        elif results:
            # 结果的一部分，接在汇总后面说（原先另弹一条提示条，2026-09-28 起本页不再用它）
            said = f"{said}{orchestrate.ONLY_REGISTERED}".strip()
            self._hint.setText(said)
        return said

    def _on_checked(self, run_id, said: str) -> None:
        self._showing_boxes = False
        self.refresh()
        self._hint.setText(said)
        self.notify_stage_changed()

    def on_enter(self, params: dict | None = None) -> str:
        """进本页（2026-10-11，见类文档串）：带参数照基类（`refresh()` 再 `apply_params`）；
        不带参数不读库、不摆旧报告——按框核对的结果正摆着就留着，否则清成空白。"""
        if params:
            return super().on_enter(params)
        if not self._showing_boxes:
            self._show_nothing()
        return ""

    def on_leave(self) -> None:
        """离开本页：还在后台取的出处文件取回来不再打开（`file_fetch.supersede`，2026-10-04 复核）。

        W11 把「双击报告跳原件」挪进工作线程之后，取件那几秒里人可以走开；不作废的话取回来照样
        `go("excel")` 把人从别的页拽走、或在别的页上弹出 PDF 预览窗。眼睛浮层借这张表跳转不受影响：
        本页在前时浮层不借，所以浮层发起的跳转总在本页 on_leave 之后才起步。缓存照样落盘。"""
        super().on_leave()
        from activity.file_fetch import supersede

        supersede(self)

    # ---- 表格 ----

    def refresh(self) -> None:
        """读库里最近一次核对的结果。按框比对正显示着时不动表格（别把结果冲掉）。"""
        if self._showing_boxes:
            return
        try:
            from bll.store import db

            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{errtext.said(exc)}")
            return
        try:
            # 读最近一次、翻规则名与输入清单、那一句结果都在 orchestrate.latest_run（网页版同一份）；
            # 只看标过「信息收集完全」的文件夹的账号只看他看得见的单的核对（2026-10-20）
            got = orchestrate.latest_run(conn, show_dismissed=self._show_dismissed)
        finally:
            conn.close()
        if not got.found:
            # 库里一次核对记录都没有：清成空白（`_show_nothing`，与闲着进本页同一份）
            self._show_nothing()
            return
        # 右上角只说「什么时候、按什么跑的」；**结论归结论区一处说**（2026-09-14）
        self._report_rules = list(got.rules)
        # **按库里那一单核对没有计数**：`CheckTally` 不落库，报告第一节只会说「跑完没报问题」——如实，不许反推成「都对」
        self._report_tallies = []
        self._report_scope = got.scope
        self._report_heading = got.heading
        self._summary.setText(got.summary)
        # tooltip 两段：查了什么规则 + 拿什么单据跑的（输入清单）。两段都是数据（铁律 12 的数据一类）
        self._summary.set_tip(got.tip)
        self._show_findings(got.rows)
        self._say_run_result(got.said)

    def _show_findings(self, rows: list[dict]) -> None:
        """把一批发现摆进表格，并在表上方出一段总结。
        按框比对与按库核对共用这一份（列与总结的口径都只有一份）。"""
        from bll.check.present import sort_findings

        # 行序按要紧程度（2026-09-16）：按框那条路的原序是**规则注册表顺序**，
        # 一条错误能排在九条「任务单未提供」下面；按库那条是 SQL 的 ORDER BY severity。
        # 同一张表两副面孔，这本身就是用户说的「紊乱」的一部分。
        rows = sort_findings(rows)
        # 一条都没有时按处境说一句事实（2026-09-17 总结区砍掉之后，这句话挪到了提示条）。
        # **不许两种处境共用一句**：在「看已忽略的发现」里看到「这一次没有发现问题」，
        # 人会以为核对本身没问题，其实只是没人忽略过任何东西。
        # 2026-09-28 铁律 12：只留事实，后面那半句「点上面的「复制核对报告」图标」删了。
        if not rows:
            self._say_run_result(orchestrate.empty_said(self._show_dismissed))
        self._rows = rows
        self._severities = [str(row.get("severity") or "") for row in rows]
        # 报告排版归 `report_text`（核对页与对话那条路共用同一份，不会出两种报告）。
        # 每一行带着它对应 `self._rows` 里第几条，`_line_finding` 就是那份对照表
        # ——双击跳转、右键忽略、按级别隐藏都照它走。
        lines = self._build_report_lines()
        self._line_finding = [int(getattr(ln, "finding", -1)) for ln in lines]
        with self._rows_batch():
            self._fill_report_rows(rows, lines)
        self._refresh_visibility()

    @contextmanager
    def _rows_batch(self):
        """一批 `setItem` / `setRowHidden` 期间行高先不跟着量，批完量一遍（2026-10-04 W11，F9-3）。

        报告这张表折行 + 竖表头 `ResizeToContents`：表露着的时候**每塞一格、每放出一行都把整张表
        的行高重量一遍**，摆满 85 行（`presentation.report` 的上限）要 83～115 ms，是平方级的。
        批内换成 `Interactive`、批完换回 `ResizeToContents`——只量一遍，行高与原先逐像素相同
        （实测）。**平时仍是 `ResizeToContents`**：眼睛那个小浮层把这张表借到 400 px 宽的窗里时
        没有本页的 resizeEvent，只有它会跟着宽度把折行重新量。
        可以嵌套：只有最外层那一次换模式、还原模式。
        """
        depth = int(getattr(self, "_rows_batch_depth", 0) or 0)
        vh = self._table.verticalHeader()
        saved = None
        if depth == 0:
            saved = vh.sectionResizeMode(0) if vh.count() else None
            if saved is None:
                saved = QHeaderView.ResizeMode.ResizeToContents
            vh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self._rows_batch_depth = depth + 1
        try:
            yield
        finally:
            self._rows_batch_depth = depth
            if depth == 0:
                vh.setSectionResizeMode(saved)

    def _fill_report_rows(self, rows: list[dict], lines: list) -> None:
        """把报告逐行塞进表格（`_show_findings` 在 `_rows_batch` 里调）。可见性不在这里定。"""
        self._table.setRowCount(len(lines))
        for r, ln in enumerate(lines):
            item = QTableWidgetItem(ln.text)
            idx = int(getattr(ln, "finding", -1))
            if 0 <= idx < len(rows):
                row = rows[idx]
                item.setData(Qt.ItemDataRole.UserRole, str(row.get("rule_id") or ""))
                # 缩写过的东西必须有地方看到全貌（铁律 3）：规则名、说明、应该是 / 实际是 / 在哪儿、出处原文与完整路径
                # ——报告内容本身（铁律 12 的数据一类），拼法在 orchestrate.finding_tip（网页版同一份）
                item_data_tip(item, orchestrate.finding_tip(row))
            elif getattr(ln, "tip", ""):
                # 合成的那几行（「对上了」「没核」）：每一条的原话在这里（数据，2026-11-04）
                item_data_tip(item, ln.tip)
            self._table.setItem(r, 0, item)

    def _build_report_lines(self) -> list:
        """这一次的报告有哪几行。排版归 `bll/check/report_text`（经 orchestrate.report_lines），本页一个数都不算。"""
        return orchestrate.report_lines(self._rows, rules=self._report_rules, tallies=self._report_tallies,
                                        scope=self._report_scope, heading=self._report_heading,
                                        focus_lines=getattr(self, "_report_focus_lines", []))

    def _finding_at(self, idx: int) -> int:
        """报告第 idx 行对应 `self._rows` 里第几条。-1 = 抬头 / 小标题这类，点了没意义。

        **这一处是「表格行号 = 发现下标」那个老假设的唯一替身**：换成报告之后
        一条发现占好几行（编号那行 + 说明 + 应为 / 实际），两者再也不是一一对应。
        """
        got = getattr(self, "_line_finding", [])
        if 0 <= idx < len(got):
            n = int(got[idx])
            if 0 <= n < len(self._rows):
                return n
        return -1

    # 选中一行：什么都不做（2026-09-28 铁律 12）。原先的 `_on_row_selected` 在提示条后面接一句
    # 「双击这一行，我把这份表打开……」、`_locate_hint` 按后缀挑那句话——都是用法说明，一并删了。
    # 真正的「双击 = 打开并定位」照旧在 `_locate_row`，打不开、定位不到的原因在那儿如实说。

    def _locate_row(self, item=None) -> str:
        """双击一条发现：打开那份文件，能定位到哪一层就停在哪一层。

        每一步降级都如实写进底栏——**点了没反应是最糟的表现**（铁律 6）。
        """
        at = item.row() if item is not None else self._table.currentRow()
        idx = self._finding_at(at)
        if idx < 0:
            # 抬头、小标题、「对上了」那几行本来就没有出处——**说一句**，
            # 别让人双击了以为坏了（铁律 6：点了没反应是最糟的表现）。
            # 只说结果，后面那句「双击带编号的那几条」是下一步，2026-09-28 铁律 12 删了
            said = orchestrate.HEADER_LINE
            self._hint.setText(said)
            return said
        row = dict(self._rows[idx])
        from bll.check.locate import plan_for
        from bll.config import load_check_rules

        cfg = load_check_rules() or {}
        if row.get("id") is not None:
            return self._locate_in_background(row, idx, cfg)
        # 按框核对的发现（不落库、没有主键）：出处就是磁盘上的实路径，一个字节都不碰库——
        # 照旧当场算。别挪进 `fetch_then`：那条路一起步就开库，没登录的机器上按框核对的
        # 发现从此一条都跳不过去（按框核对本来就不要库）
        plan = plan_for(row, None, cfg=cfg)
        if not plan.ok:
            self._hint.setText(plan.said)
            return plan.said
        said = plan.said + self._open_plan(plan)
        self._hint.setText(said)
        return said

    def _locate_in_background(self, row: dict, idx: int, cfg: dict) -> str:
        """库里那一单的发现：算计划（查页码、取件、重扫表格）放到后台线程，算完回界面线程打开。

        2026-10-04 W11（F5-8）：原先在界面线程上 `db.connect()` 一次、`local_path_for` 里再
        `db.connect()` 一次，缓存命中也要僵 0.9～1 秒（RDS 上每条新连接 0.6～0.75 秒），没命中时整份
        文件在界面线程上下载。现在走 `activity/file_fetch.fetch_then`：一条连接（任务自己的那条）、
        取件进度画在底栏那枚环上、同一条正在取时再双击不另起一趟、离开这一页或退出时取回来不再弹窗。
        算不出来时（`plan.ok` 为假）那句如实的原因原样交给提示条；连不上库时是 `DbUnavailable`
        的中文原因（经 `file_fetch.plain_failure`）。用例里 `upload_tasks.SYNC` 为真，返回的就是打开
        之后那句话，与原先同步时一样。
        """
        from activity.file_fetch import fetch_then
        from bll.check.locate import plan_for

        holder: dict = {}

        def resolve(conn, progress):
            plan = plan_for(row, conn, cfg=cfg, progress=progress)
            if not plan.ok:
                return None, plan.said
            holder["plan"] = plan
            # 不带 id：取件已经在 plan_for 里用这条连接做完了，`fetch_then` 不再取第二遍
            return {"id": None, "src_path": plan.path}, ""

        def ready(_path, _note, extra):
            plan = extra if extra is not None else holder.get("plan")
            if plan is None:
                return orchestrate.NO_FILE_TO_OPEN
            return plan.said + self._open_plan(plan)

        return fetch_then(self, resolve, ready, say=self._hint.setText,
                          prepare=lambda _p: holder.get("plan"),
                          key=("check_locate", row.get("id"), idx),
                          resolve_progress=True)

    def _open_plan(self, plan) -> str:
        """照计划打开。返回补充说明（打不开时说为什么）。"""
        from bll.files_open import open_at_page, open_file, open_in_cad

        if plan.kind == "excel":
            params = {"path": plan.path, "file_id": plan.file_id}
            if plan.sheet_name:
                params["sheet"] = plan.sheet_name
            if plan.row_no and plan.depth == "row":
                params["row"] = plan.row_no
            self.go("excel", params)
            return ""
        if plan.kind == "pdf":
            # **任何 PDF 都进应用内预览**（2026-10-12 起；原先只有带页码的才进，不带页码的交给系统程序）：
            # 预览窗撑满、能转、能缩、能画。缺渲染库（`ok` 为 False）才退外部——外部那条只有 Edge 认页码，
            # 认不了就整份打开并把页码写进那句中文（`open_at_page` 里已有这套降级，不在这里重写）。
            from ui.widgets.pdf_viewer import PdfPreviewDialog

            # `highlight` 只是**看的时候**亮着（pdfium 找出矩形、画在视图上），
            # 这份 PDF 一个字节都不动（2026-09-20 用户点名）
            from activity.file_fetch import dispose

            dlg = PdfPreviewDialog(plan.path, self.dialog_parent(), page=plan.page,
                                   highlight=plan.highlight, rects=plan.rects)
            # 用完交给 Qt 收（2026-10-04 W11，F6-5）：原先每跳一次就在页面底下留一扇窗，到退出才还。
            # **不用 WA_DeleteOnClose**：关窗那一刻就删，exec 之后再问 `highlight_note()` 就是问一个没了的对象。
            # 收之前先 `shutdown()`：渲染线程不挂在窗底下，不请它停就被人删了窗，它要等一拍才自己发现
            try:
                if dlg.ok:
                    # **先 exec 再问点亮了几处**：找字在线程里跑，模态循环转起来结果才回得来。
                    # 反过来当场问，拿到的恒是 0，会说出一句「没在这份 PDF 里找到」的假话。
                    if self._exec_dialogs:
                        dlg.exec()
                    else:
                        dlg.wait_for_highlight()    # 离屏：没有模态循环，自己等一下
                    return dlg.highlight_note()
            finally:
                dlg.shutdown()
                dispose(dlg)
            if plan.page:
                ok, note = open_at_page(plan.path, plan.page)
            else:
                ok, note = open_file(plan.path)
            return "" if ok else f"　{note}"
        if plan.kind == "image":
            # 照片 / 扫描图也在应用内看（2026-10-12 起；原先一律交给系统程序）：同一扇预览窗，能转能画。
            # 图纸逐处比对那一条带着位置（`plan.rects`，2026-12-14）：点亮不一样的那一块
            from ui.widgets.image_viewer import show_image_dialog

            ok, note = show_image_dialog(self.dialog_parent(), plan.path, exec_=self._exec_dialogs,
                                         rects=plan.rects)
            return "" if ok else f"　{note}"
        if plan.kind == "dxf":
            # 2026-09-28 起交给电脑上的 CAD（同接单页的 `open_in_cad` 那条：COM → 文件关联 →
            # 如实说没找到程序）。原先跳整理页「读图纠错」把视野挪到图号上，那一页整个删了；
            # 核对页自己不装预览控件。图号已经写在 `plan.said` 里。
            ok, note = open_in_cad(plan.path)
            return "" if ok else f"　{note}"
        ok, note = open_file(plan.path)
        return "" if ok else f"　{note}"

    def _toggle_dismissed(self) -> None:
        """「···」里「看已忽略的发现」那条勾上 / 取消（勾的状态每次重建菜单时从这里读）。"""
        self._show_dismissed = not self._show_dismissed
        if self._showing_boxes:
            # 按框比对的发现不落库，没有「已忽略」这回事：换成库里最近一次核对的结果。
            # （原先这里另写一句说明，而紧接着的 refresh 总会把提示条换成那一次的结果——
            # 那句话从来没被人看见过，2026-09-28 铁律 12 顺手删了。）
            self._showing_boxes = False
        self.refresh()

    def _extend_menu(self, menu, rows: list[dict]) -> None:
        """右键补「忽略/恢复」（v0.4.1 用户拍板：右键错误和提醒就能有选项）。

        按框比对的发现没有库里的主键，忽略无从谈起——那种情况**不加这两项**，
        免得点了之后弹一句「没有带出主键」（铁律 6：别把内部术语甩给用户）。
        """
        label = orchestrate.dismiss_label(rows, show_dismissed=self._show_dismissed)
        if not label:
            return
        menu.addSeparator()
        restore = bool(self._show_dismissed)
        menu.addAction(label, lambda: self._dismiss_rows(rows, restore=restore))

    def _dismiss_rows(self, rows: list[dict], *, restore: bool) -> None:
        from bll.check.dismiss import dismiss_findings, restore_findings
        from bll.store import db

        ids = [int(r["id"]) for r in rows if r.get("id") is not None]
        if not ids:
            self._hint.setText(orchestrate.NO_IDS)
            return
        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{errtext.said(exc)}")
            return
        try:
            said = (restore_findings if restore else dismiss_findings)(conn, ids)
        finally:
            conn.close()
        self.refresh()
        self.notify_stage_changed()      # 角标里的错误数会变
        self._hint.setText(said)

    def _copy_report(self) -> str:
        """出一份简单版核对报告，放进剪贴板。返回底栏那句话（测试也拿它当返回值）。

        2026-09-15 用户拍板：核对报告要出简单版，**比手写范本更简洁**。
        内容全部来自这一次的发现与计数，本页一个数都不算（铁律 3）。
        """
        from PySide6.QtWidgets import QApplication

        if self._feat.off("check.copy"):
            said = self._feat.said("check.copy")
            self._hint.setText(said)
            return said
        if not self._rows and not self._report_rules:
            said = orchestrate.NO_REPORT
            self._hint.setText(said)
            return said
        text = orchestrate.report_text(self._rows, rules=self._report_rules, tallies=self._report_tallies,
                                       scope=self._report_scope, heading=self._report_heading)
        clip_board = QApplication.clipboard()
        if clip_board is None:      # 离屏/无剪贴板的环境（自检、测试）
            said = orchestrate.NO_CLIPBOARD
            self._hint.setText(said)
            return said
        clip_board.setText(text)
        said = orchestrate.copied_said(text)
        self._hint.setText(said)
        return said

    def _ask_about(self, rows: list[dict]) -> str:
        """「问 AI」的问句：用中文规则名，别把英文 id 甩给用户看（拼法在 `orchestrate.ask_about`，网页版同一份）。"""
        return orchestrate.ask_about(rows)

    # ---- 明言AI 看这一页（2026-12-12 用户第 8 条） ----

    def env_screen(self) -> dict:
        """每个核对框里放着哪几份、核对要求、总结那一行、报告的前几行、提示条（`activity/env_screen.py`）。
        读的是页面自己记着的与报告表上已经摆着的字（框借给眼睛小窗时照样读得到），不连库。"""
        from activity import env_screen as es

        boxes = []
        for box in self._boxes:
            names = [box.display_name(p) for p in box.paths()]
            head = box.title() + (f" · {box.role_word(box.role())}" if box.role() else "")
            boxes.append(f"{head}：" + ("、".join(names[:6]) + (f" 等 {len(names)} 份" if len(names) > 6 else "")
                                       if names else "空着"))
        report = es.rows(self._table, 200)
        # 摘要照他眼前那几行与选中的那一条摘（复核 2026-12-12：原先恒是报告第 1～3 行，人滚到第 40 行问「这一条」对不上）
        start = es.first_shown_row(self._table)
        in_view = es.rows(self._table, 3, start=start)
        lines = boxes[:4] + [es.labelled("核对要求", es.text_of(self._focus_edit)),
                             es.labelled("总结", es.text_of(self._summary))]
        lines += es.picked(self._table, 1)
        lines += [es.labelled("报告前几行" if start == 0 else f"报告第 {start + 1} 行起", "；".join(in_view)),
                  es.labelled("提示条", es.text_of(self._hint))]
        detail = [x for x in boxes + lines[len(boxes[:4]):] if x]
        if report:
            detail += ["核对报告："] + ["  " + x for x in report]
        return es.pack(lines, detail)

    # ---- 定位（AI 跳转与阶段条都走这里） ----

    def apply_params(self, params: dict) -> str:
        """按级别过滤并定位。返回中文人话——AI 跳转后这句会回灌给模型。

        `files` + `box`（2026-10-07）：资源页文件右键「放进核对框 1 / 2」交过来的库里的文件，放进第 `box` 个框
        （框不够就补到那么多个）。`paths` + `names`（2026-12-07 第 9 条）：整理页框里的本机文件「发送到 ▸ 核对框 N」，
        原样放进那个框（`names` 是路径 → 原名，云端取回的缓存本机叫哈希名）。两样一起给时都放进去。"""
        if params.get("files") or params.get("paths"):
            try:
                n = int(params.get("box") or 1)
            except (TypeError, ValueError):
                n = 1
            n = max(1, min(n, 8))
            while len(self._boxes) < n:
                self.add_box(quiet=True)
            box = self._boxes[n - 1]
            saids = []
            local = [str(p) for p in params.get("paths") or () if p]
            if local:
                names = params.get("names") if isinstance(params.get("names"), dict) else None
                _added, said = box.add_paths(local, names=names)
                self._hint.setText(said)
                saids.append(said)
            if params.get("files"):
                saids.append(self.take_library_files(box, params.get("files")))
            return "已打开核对页，" + "".join(s for s in saids if s)
        severity = str(params.get("severity") or "").strip()
        if severity and severity not in _SEVERITY_ZH:
            # 认不出的级别不静默忽略，也不猜（铁律 3）
            return f"「{severity}」不是有效的级别，核对页只认错误、提醒、说明三级。"

        self._filter = severity
        # focus=errors 是阶段条的口径，等同于只看错误
        if not severity and str(params.get("focus") or "") == "errors":
            self._filter = "error"
        self._refresh_visibility()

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
        # 猜的依据写进 tooltip：自动挑出来的键不说清楚，人没法判断这批「差异」可不可信。
        # 那是算出来的（数据）；前面那句「两张表按这一列……猜得不对就换一列」是用法，
        # 2026-09-28 铁律 12 删了
        data_tip(self._key_box, why or "")

        self._key_box.blockSignals(True)
        try:
            self._key_box.clear()
            # 默认项：把猜出来的那一列写在名字里，人一眼知道现在按什么对的
            self._key_box.addItem(f"自动（{guessed}）" if guessed else "自动（猜不出）", "")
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
        self._schedule_box_fit()        # 页面高了矮了，框区的上限跟着变

    def _fit_columns(self) -> None:
        """报告只有一列，铺满就行。

        2026-09-20 报告取代发现表之后，原先那一大套「前四列量内容 + 挤压 + 文件名
        从中间收」整个不需要了——那几条是为五列表写的（留档见 git 历史）。
        **行高交给 ResizeToContents**（`_build` 里设的）：逐条说明最长 208 字，
        一列摆不下要折行，折了才看得全。
        """
        head = self._table.horizontalHeader()
        head.setStretchLastSection(True)

    def _refresh_visibility(self) -> None:
        """**行可见性只有这一处**（2026-09-14）：按级别筛（`_filter`，AI 跳过来时用）。
        2026-09-14 到 11-04 之间还有一维「分区」（人点三颗键），键撤了之后它恒为「全部」，11-15 瘦身时拿掉。
        """
        # 逐行放出 / 藏起时行高先不跟着量（`_rows_batch`，2026-10-04 W11）；滚到某一行那一步在批外，
        # 那时行高已经量过
        with self._rows_batch():
            for r in range(self._table.rowCount()):
                idx = self._finding_at(r)
                if idx < 0:
                    # **抬头、小标题、「对上了」那几行一律留着**：把它们跟着藏掉，
                    # 剩下的就是一堆没有上下文的碎句子，报告整个散架
                    self._table.setRowHidden(r, False)
                    continue
                sev = self._severities[idx] if idx < len(self._severities) else ""
                self._table.setRowHidden(r, bool(self._filter) and sev != self._filter)
        # 此刻按哪一级筛着——状态；后半句「点「看全部」恢复」是用法，铁律 12 删了（那颗键就在旁边）
        self._filter_hint.setText(
            f"只看{_SEVERITY_ZH.get(self._filter, self._filter)}" if self._filter else "")
        self._clear_filter_btn.setVisible(bool(self._filter))
        # 列宽在这里算：要等隐藏行定下来，否则量的是上一批残留的行
        self._fit_columns()
        if self._filter:
            # 滚到**报告里**那一级的第一行（行号已不等于发现下标，经 `_finding_at` 换算）
            for r in range(self._table.rowCount()):
                idx = self._finding_at(r)
                if idx < 0 or self._table.isRowHidden(r):
                    continue
                if self._severities[idx] == self._filter:
                    self._table.scrollToItem(self._table.item(r, 0))
                    self._table.selectRow(r)
                    break

    def _clear_filter(self) -> None:
        """「看全部」= 级别不筛。"""
        self._filter = ""
        self._refresh_visibility()
