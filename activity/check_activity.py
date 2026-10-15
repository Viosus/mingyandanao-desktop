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
   （`from_files._read_visual`，用户「什么格式都要读内容」），抄出来的东西恒标「视觉模型抄录、需人工核对」、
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
  （`show_page_menu`：导入文件到这一单 / 刷新库里的核对结果 / 看已忽略的发现；没锁定合同号时
  导入那条置灰，2026-09-28 铁律 12 起灰着不说为什么）；「AI 核对」不再是一颗键，因为它成了缺省。
  原先留作别名的 `show_folder_menu()` 2026-10-04 第五波合并删了：没有 AI 工具、自检名单或 Win7 排查脚本
  按这个名字调，只剩两条用例（改调 `show_page_menu()`）。
- **拖进框那一拍先问模型可不可用**（`bll/ai/availability.llm_available`，判据只此一处：
  ai_review.enabled 关着 / 演示模式 / 没配模型或密钥）：可用就起 `_AiCheckWorker`
  （AI 先认单据、认列、比文字的意思，数字仍由模块算，`bll/check/ai_review`），不可用才起
  `_BoxCheckWorker`，并在提示条第一句说「这一次没用 AI（为什么）」——退回模块不许是静默的。
  两种线程**只有一个槽位** `_box_worker`；`_ai_worker` 只是它的只读视图。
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
"""

from __future__ import annotations

import json
from contextlib import contextmanager

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QComboBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from bll import errtext
from bll.widgets.theme import T
from ui.styles.loader import mark_table, set_btn_role, wire_button_cursors
from ui.widgets.busy_spinner import BusyHintRow
from ui.widgets.check_drop_box import CheckDropBox, _same_path as _same_box_path
from ui.widgets.coach_mark import mark_anchor
from ui.widgets.line_icons import IconButton
from ui.widgets.hint_bar import HintBar
from ui.widgets.table_menu import install_row_menu
from ui.widgets.tips import data_tip, item_data_tip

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
_COLUMNS = ("核对报告",)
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
#: 这一档给纯模块那趟（模型用不上时）；模块一趟只要一两秒，多等没意义。
_DEBOUNCE_MS = 250
#: 模型用得上时的那一档（2026-09-27 起拖进框缺省走 AI）。AI 一趟十几秒到一分钟，
#: 人拖第二份文件慢半拍就白跑一趟；1.5 秒是「一批拖完了」的手感，同样不是业务限值。
_AI_DEBOUNCE_MS = 1500


def box_role_text(index: int) -> str:
    """第 index 个核对框在比对里是什么角色（1 起数）。

    2026-09-20 用户：「核对框 1 应该是正确的文件，核对框 2 才是需要核对的文件，
    这个逻辑要和用户理清楚，可以在框里的描述里简短说一下。」

    **说的是代码本来就在做的事**，不是新规矩：`cross_box._piece_diff` 里 `expected`
    取前一个框、`actual` 与 `spot`（双击跳过去打开的那一份）取后一个框，
    「框 1 当范本、错误记在框 2 上」2026-09-16 就落了代码——界面上却一个字没写。

    第三个框起**不能只说「和范本比」**：`compare_boxes` 是**两两都比**的
    （(1,2)、(1,3)、(2,3)…），通则是「编号小的那一框当范本」。说成只跟框 1 比，
    是一句好听的假话。

    2026-09-28 铁律 12：只回角色的**名字**（标题上「核对框 1 · 范本」那个词）。原先的整句
    （「范本：放你确认没问题的那一份」等）挂在标题的悬停里，是说明，删了。
    """
    if index <= 1:
        return "范本"
    if index == 2:
        return "被查"
    return "也参与"

#: 按框核对跑完时提示条上的那个事实：这些发现关页就没了（人会拿这一页当台账）。
#: 铁律 12 下只留事实，不接「要留档请用…」的下一步。两条路（模块 / AI）共用这一句。
_NOT_SAVED = "结果不写进数据库。"

#: 拖窗口时重排列宽的防抖毫秒数。手感参数，不是业务限值。
#: （原先这里还有五列发现表的列宽口径 `_TABLE_W` / `_table_w()` 与 check_rules.yaml 的
#: `presentation.table`。2026-09-20 报告取代发现表、只剩一列铺满，它们从此没人调用——
#: 2026-09-25 P9 验收查出后连同那段配置一起删掉：写好了没人调用 = 这个功能不存在。）
_FIT_DEBOUNCE_MS = 120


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
            self.done.emit(None, f"打不开数据库：{errtext.said(e)}")
        except Exception as e:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[check] 跑核对异常: {e!r}", file=sys.stderr, flush=True)
            self.done.emit(None, "跑核对时出错了。")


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
        #: 这一趟为什么没走 AI（2026-09-27 起模型可用就缺省走 AI，退回模块要说在明处）。
        #: 页面起线程时填，`_on_box_checked` 把它写成提示条第一句；空串 = 没人问过这个问题
        #: （直接调 `_on_box_checked` 的用例、AI 那条路复用它时）。
        self.no_ai_why = ""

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
            self.done.emit(None, None, "读这些文件时出错了。")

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
            return Vocabulary(), f"这一次没用上知识库「归一词典」里的语义词表，文字只按字面比——原因：{errtext.said(exc)}"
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
            # `should_stop` 接的是 QThread 自己的中断旗：框里的文件在 AI 看的时候又变了，
            # 页面 `requestInterruption()`，模型那一头流式收到下一片就停（`ai_review.understand`
            # 一路透传到 `llm_client.chat`）。停下来的那一趟页面不摆，等重跑。
            result = run_ai_check(boxes, vocab=vocab, key_column=self._key_column,
                                  should_stop=self.isInterruptionRequested)
            self.done.emit(boxes, result, "")
        except Exception as e:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[check] AI 核对异常: {e!r}", file=sys.stderr, flush=True)
            self.done.emit(None, None, "AI 核对时出错了。")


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
        #: 当前只看哪一级（""=看全部）。AI 跳转与阶段条都通过 apply_params 设它。
        self._filter = ""
        self._severities: list[str] = []
        #: 与 `_severities` 一一对应：AI 看出来的（`ai-` 开头）不按级别分区（`present.bucket_of`）
        self._rule_ids: list[str] = []
        self._run_worker: _RunCheckWorker | None = None
        #: 按框核对的工作线程，**两种只有这一个槽位**（2026-09-27）：模型用得上时是
        #: `_AiCheckWorker`，用不上时是 `_BoxCheckWorker`。`_ai_worker` 是它的只读视图。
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
        head.addStretch()
        #: 此刻按哪一级筛着（「只看错误」）——状态，不是说明；没筛时是空的
        self._filter_hint = QLabel("")
        self._filter_hint.setObjectName("checkFilterState")
        self._filter_hint.setProperty("class", "infoText")
        head.addWidget(self._filter_hint)
        self._clear_filter_btn = QPushButton("看全部")
        set_btn_role(self._clear_filter_btn, "ghost")
        self._clear_filter_btn.clicked.connect(self._clear_filter)
        self._clear_filter_btn.hide()
        head.addWidget(self._clear_filter_btn)
        #: 这一次是谁跑的（「按框核对 · 2 个框」）——数据；悬停是这一次用的是哪几份（也是数据）
        self._summary = QLabel("")
        self._summary.setObjectName("checkSummary")
        self._summary.setProperty("class", "infoText")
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
        self._box_area.setFixedHeight(T.px(196))
        layout.addWidget(self._box_area)
        for _ in range(_MIN_BOXES):
            self.add_box(quiet=True)

        # **总结区 2026-09-17 按用户要求砍掉了**（原话「总结的功能也没有砍掉」，
        # 是 09-16「把结论的这一栏直接删掉不要了」那句的完整范围——上一轮我只删了
        # 「结论：…」那一行，没把整块拿掉）。它原先摆的三样（分级计数 / 对上了什么 /
        # 最集中的几类）**都没有丢**：全在「复制核对报告」出的那份报告里
        # （`bll/check/report_text.build`；当时是三节，2026-09-20 起并成两节，
        # 分级计数进了开场那句、对上了什么进了第二节），而那份报告本来就是拿去发给人的。
        # 页面上不再摆第二处结论——同一件事两个地方说，正是 09-14「晦涩难懂」的成因。
        #
        # 原地换成**只给 AI 用**的一块（用户同日第二条：「没有一个地方专门贴 ai 的输出」）。
        # 在此之前 AI 的话是**塞进总结区**的（`_on_ai_checked` 往 `_digest` 前面插几行），
        # 于是 AI 说的和模块算的混在一段灰字里分不出谁说的；总结区一砍，AI 的输出
        # 连唯一的落点都没了。所以这两件事是同一件事。
        self._ai_panel = QWidget()
        self._ai_panel.setObjectName("aiOutput")
        ai_box = QVBoxLayout(self._ai_panel)
        ai_box.setContentsMargins(T.px(10), T.px(8), T.px(10), T.px(8))
        ai_box.setSpacing(T.px(4))
        self._ai_title = QLabel("AI 核对")
        self._ai_title.setObjectName("checkAiTitle")      # AI 说的话（数据），跑过才有
        self._ai_title.setProperty("class", "infoText")
        ai_box.addWidget(self._ai_title)
        self._ai_text = QLabel("")
        self._ai_text.setObjectName("checkAiText")
        self._ai_text.setProperty("class", "infoText")
        self._ai_text.setWordWrap(True)
        self._ai_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ai_box.addWidget(self._ai_text)
        ai_scroll = QScrollArea()
        ai_scroll.setWidgetResizable(True)
        ai_scroll.setFrameShape(QFrame.Shape.NoFrame)
        ai_scroll.setWidget(self._ai_panel)
        ai_scroll.setMaximumHeight(T.px(150))   # 话多了自己滚，别把发现表挤没
        self._ai_scroll = ai_scroll
        ai_scroll.hide()                        # AI 没看过这一次就整块不出现
        layout.addWidget(ai_scroll)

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
        self._todo_btn.clicked.connect(lambda: self._set_bucket("todo"))
        self._blocked_btn = QPushButton("没核成的")
        self._blocked_btn.clicked.connect(lambda: self._set_bucket("cannot_check"))
        self._all_btn = QPushButton("全部")
        self._all_btn.clicked.connect(lambda: self._set_bucket("all"))
        for b in (self._todo_btn, self._blocked_btn, self._all_btn):
            set_btn_role(b, "ghost")
            bucket_row.addWidget(b)
        # 「核对报告」（2026-09-15 用户：核对报告要出简单版，比手写范本更简洁）。
        # 出的是纯文本，直接进剪贴板——能发微信、能贴进邮件。**刻意不弹窗**：
        # QMessageBox 那条路在 PySide2 + offscreen 上必段错误（CLAUDE.md 比例注记那条），
        # Win7 版的模态关根本验不到它。
        # 报告 2026-09-20 起只有两节（`report_text.build_lines`）：对上了什么与没核成的
        # 都并在第二节里。
        # 2026-09-26 起是一枚「复制」图标键；2026-09-28 起悬停与读屏名就是「复制核对报告」这个名字
        self._report_btn = IconButton("copy", label="复制核对报告")
        self._report_btn.clicked.connect(self._copy_report)
        bucket_row.addWidget(self._report_btn)
        bucket_row.addStretch()

        # 「按哪一列对」（2026-09-14 用户：「是要加一个选择器，但是要提供默认选项」）。
        # 只对**通用表格比对**有意义——认得出是料单/合同/任务单时，对齐键是玻璃编号，
        # 由业务规则定死，不该让人改。所以这一组平时整个藏起来（`_key_row`）。
        # 第一项恒为「自动（猜出来的那一列）」，就是默认选项；其余是两边都有的列。
        self._key_column = ""               # ""=自动
        self._key_label = QLabel("按哪一列对")
        self._key_label.setProperty("class", "infoText")
        self._key_box = QComboBox()
        self._key_box.currentIndexChanged.connect(self._on_key_column_changed)
        bucket_row.addWidget(self._key_label)
        bucket_row.addWidget(self._key_box)
        self._key_label.hide()
        self._key_box.hide()
        layout.addLayout(bucket_row)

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

    # ---- 核对框 ----

    def add_box(self, *, quiet: bool = False) -> CheckDropBox:
        """加一个核对框。返回新框（测试与 AI 都可能要拿它）。"""
        box = CheckDropBox(f"核对框 {len(self._boxes) + 1}", self)
        box.set_role(box_role_text(len(self._boxes) + 1))
        # 新手引导只指头两个框（`box1` / `box2`）；后加的不打锚
        if len(self._boxes) < 2:
            mark_anchor(box, f"box{len(self._boxes) + 1}")
        box.changed.connect(self._schedule_check)
        box.clicked.connect(lambda b=box: self.show_box_menu(b))
        # 资源页文件列表拖来的库里的文件（2026-10-07）：按编号取回再放进这个框，同「从这一单的文件里选」
        box.library_handler = lambda rows, b=box: self.take_library_files(b, rows)
        self._boxes.append(box)
        # 插在末尾那根 stretch 之前——直接 addWidget 会排到 stretch 后面，看着像没加上
        self._box_row.insertWidget(self._box_row.count() - 1, box)
        wire_button_cursors(box)
        if not quiet:
            self._hint.setText(f"已加到 {len(self._boxes)} 个核对框。")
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
        said = f"已去掉一个框，现在有 {len(self._boxes)} 个。"
        self._hint.setText(said)
        return said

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
        ai_ok, _why = availability.llm_available()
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
        """整份报告摆出来，不按分区也不按级别筛（浮层借走报告的那段时间）。

        **为什么非做不可**：报告自己第一句就写着「没核成的 13 类。下面逐条摆出来」，
        而这一页缺省停在「要处理的」分区，`_refresh_visibility` 会把另外那十几行
        `setRowHidden`。整页上人还有三颗带条数的分区键可以调出来，**浮层里一颗都没有**
        ——于是那 13 类一条都不摆、一个字也不提，读起来像「这一单没什么事」。
        借来的「复制核对报告」出的又是完整的 30 行，同一个小页面上屏幕与剪贴板对不上。
        （2026-09-23 对抗式复核用冠鲁那两份真文件实跑逮到：30 行里藏了 7 行。）

        还回去时原样复位——这一页上那三颗键是它自己的规矩，不因为借过一次就变了。
        """
        if on:
            if getattr(self, "_saved_view", None) is None:
                # **只存「人挑的那几样」，不存 `_severities`**：那一格是**这一次跑出来的
                # 发现有哪些级别**，由 `_show_findings` 每次重算。把它一起存下来再还回去，
                # 等于用「借之前那一次」的级别去配「借着的时候跑出来的」那份结果，
                # 三颗分区键当场报假数（0 条 error 时写 2 条）——2026-09-23 对抗式复核逮到，
                # 而这条是修上一条的时候自己引进来的。
                self._saved_view = (self._bucket, self._bucket_touched, self._filter)
            self._bucket = "all"
            # 置 touched：不然 `_show_findings` 里的 `_pick_default_bucket` 会把它挑回「要处理的」
            self._bucket_touched = True
            self._filter = ""
        else:
            saved = getattr(self, "_saved_view", None)
            if saved is None:
                return
            self._bucket, self._bucket_touched, self._filter = saved
            self._saved_view = None
        self._refresh_visibility()
        self._sync_bucket_buttons()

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
        jobs = [(b.title(), b.paths()) for b in self._boxes if b.paths()]
        if not jobs:
            self._showing_boxes = False
            self._clear_report_state()
            self._hint.setText("核对框都是空的。")
            self.refresh()
            # 返回的这句浮层也会原样摆出来（`eye_dock._on_run_check`），所以同提示条一个口径
            return "核对框都是空的。"
        if self._box_worker is not None:
            self._box_rerun_pending = True     # 上一次还在跑，跑完再补一次，不丢这次改动
            return "上一次按框核对还在跑，等它跑完会自动再对一遍。"
        # **模型用得上就走 AI，用不上才是纯模块**（2026-09-27 用户拍板「只要能有 ai 参与就默认
        # 用 ai 而非模块，模块只是辅助 ai」）。判据只此一处：`bll/ai/availability.llm_available`。
        from bll.ai import availability     # 调用时取，conftest 钉的是模块属性

        ai_ok, why = availability.llm_available()
        self._start_box_worker(jobs, use_ai=ai_ok, no_ai_why=why)
        if ai_ok:
            return "已开始核对：AI 先看这几份文件，数字由模块算，比完会在下面列出结果。"
        return f"已开始按核对框比对（这一次没用 AI：{why}），比完会在下面列出结果。"

    def _start_box_worker(self, jobs: list, *, use_ai: bool, no_ai_why: str = "") -> None:
        """起那唯一一条按框核对线程。`use_ai` 定起哪一种；两种都落在 `_box_worker` 这一个槽位，
        跑完都到 `_clear_box_worker`（圈停在那儿、「跑完再补一次」也在那儿兑现）。"""
        if getattr(self, "_closing", False):
            return                      # 程序正在退出（`stop_workers` 之后），不再起线程
        for b in self._boxes:
            if b.paths():
                b.show_reading()
        self._busy.set_busy(True)
        self._box_worker_stale = False
        if use_ai:
            self._hint.setText("AI 正在看这些文件……")
            worker = _AiCheckWorker(jobs, self, key_column=self._key_column)
            worker.done.connect(self._on_ai_checked)
        else:
            self._hint.setText("正在读这些文件并逐项比对……")
            worker = _BoxCheckWorker(jobs, self, key_column=self._key_column)
            worker.no_ai_why = str(no_ai_why or "")
            worker.done.connect(self._on_box_checked)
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
        # AI 那块同理：框空了还挂着上一次 AI 的话，看着就像它刚看过这一次（2026-09-17）
        self._clear_ai_output()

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
        data_tip(self._summary, "")
        self._table.setRowCount(0)
        self._rows = []
        self._severities = []
        self._rule_ids = []

    def _say_run_result(self, text: str) -> None:
        """这一次核对的结果那句话写上提示条。

        2026-09-28 起选中一行不再往提示条上接「怎么办」（铁律 12），所以也不用再记下来
        等着放回去（原先的 `_run_hint` 与 `_on_row_selected` 一并删了）。
        """
        self._hint.setText(text)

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
        if getattr(self, "_auto_box_check", True):
            return "框里的文件在核对的时候变了，这一趟作废，马上按现在框里的文件再对一遍。"
        return "框里的文件在核对的时候变了，这一趟作废。"

    def _boxes_stop_reading(self, why: str) -> None:
        """一趟没出结果（出错 / 作废）时把框从「正在读…」放下来（2026-09-27 复核实跑逮到：
        AI 那条路出错之后框上一直挂着「1 份文件，正在读…」）。行照框里此刻的文件摆、说明留空。"""
        for widget in self._boxes:
            paths = widget.paths()
            if paths:
                widget.set_result(f"{len(paths)} 份文件，{why}", [(p, "") for p in paths])

    def _on_box_checked(self, boxes, report, error: str) -> None:
        if self._box_worker_stale:
            # 手动模式下模块那种也会被标作废（`_schedule_check`）；AI 那种在 `_on_ai_checked` 里先拦
            self._boxes_stop_reading("还没核")
            self._say_run_result(self._stale_note())
            self.box_check_shown.emit(False)
            return
        if report is None:
            self._boxes_stop_reading("这一次没核成")
            self._say_run_result(error or "按框核对没有出结果。")
            self.box_check_shown.emit(False)
            return
        from bll.check.from_files import describe_boxes

        filled = [b for b in boxes if b.files]
        for widget in self._boxes:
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
        # 上一次 AI 说的话不许留在屏幕上配这一次模块跑的结果（同「残留报告」那个病）。
        # `_on_ai_checked` 会在这之后再把 AI 那块摆回来。
        self._clear_ai_output()
        self._sync_key_selector(boxes)
        self._report_rules = list(report.checked_rules)
        self._report_tallies = list(getattr(report, "tallies", []) or [])
        self._report_scope = describe_boxes(boxes)
        self._report_heading = "核对报告 · 按框核对"
        self._show_findings([f.model_dump() for f in report.findings])
        # 右上角只说「这是谁跑的」，**结论归结论区一处说**（2026-09-14）：
        # 原先这里写「通过」、正下方写「6 处提醒」，同屏打架，而「通过」只表示没有 error
        self._summary.setText(f"按框核对 · {len(filled)} 个框")
        data_tip(self._summary, "这一次用的是：" + describe_boxes(boxes))
        # **不落库**要说在明处：人会拿这一页当台账，得知道这些发现关页就没了。
        # 2026-09-28 铁律 12 只留这个事实（调研口径第 4 条「防丢数据的后果只留事实」），
        # 原先的「按框比对是即时的……（要留档请用右上角「···」里的…）」说明与下一步删了。
        # 词表没装上要说在提示条上（2026-09-15）：没登录时词典打不开，文字只按字面比，
        # 而语义规则的措辞会像查过词典一样——人得知道这一次没查
        vocab_note = str(getattr(self._box_worker, "vocab_note", "") or "")
        # 行号补得怎么样也说在明处：有几条查不到行号是常态（缺件说明、跨框合成出处
        # 本来就不指向某一行），但人得看得出「这一次到底有没有查」（铁律 3）
        row_note = str(getattr(self._box_worker, "row_note", "") or "")
        # 这一趟为什么没走 AI（2026-09-27 起模型可用就缺省走 AI）：退回模块**必须说在第一句**，
        # 不然人以为 AI 看过了。空串 = 没人问过这个问题（AI 那条路复用本函数、用例直接调）。
        no_ai_why = str(getattr(self._box_worker, "no_ai_why", "") or "")
        self._say_run_result(
            (f"这一次没用 AI（{no_ai_why}），按模块核对。" if no_ai_why else "")
            + _NOT_SAVED
            + f"这一次用的是：{describe_boxes(boxes)}"
            + (f"　{row_note}" if row_note else "")
            + (f"　{vocab_note}" if vocab_note else ""))
        # 报告摆好了才说「跑完了」——放在最后一句，中途 return 的那几条路不会误报成功
        self.box_check_shown.emit(True)

    # ---- AI 核对（2026-09-16）：AI 先看、模块算 ----

    @property
    def _ai_worker(self):
        """此刻跑着的如果是 AI 那种线程就是它，否则 None——**只读视图**（2026-09-27）。

        两种线程只有 `_box_worker` 一个槽位；这个名字留着是因为用例与 `_on_ai_checked` 按它
        读 `vocab_note`。别给它加 setter：两处各存一份「谁在跑」，迟早一处说跑着一处说没跑。
        """
        w = self._box_worker
        return w if isinstance(w, _AiCheckWorker) else None

    def _on_ai_checked(self, boxes, result, error: str) -> None:
        worker = self._box_worker
        if self._box_worker_stale:
            # 框里的文件在 AI 看的时候变了（`_schedule_check` 请它停的），这一趟看的已经不是
            # 现在这几份。作废、说一句（自动模式等 `_clear_box_worker` 按新的再对一遍，
            # 手动模式请人再点）——不摆过期的结果，也不静默丢掉。
            self._boxes_stop_reading("还没核")
            self._say_run_result(self._stale_note())
            self.box_check_shown.emit(False)
            return
        if result is None or getattr(result, "report", None) is None:
            self._boxes_stop_reading("这一次没核成")
            self._say_run_result(error or "AI 核对没有出结果。")
            # 没出结果也要告诉浮层「这一次没成」，不然它一直等在「正在核对」上
            self.box_check_shown.emit(False)
            return
        from bll.check.from_files import describe_boxes

        vocab_note = str(getattr(worker, "vocab_note", "") or "")
        # 表格与报告走按框核对那条路（口径只有一份）；AI 说的话单独摆
        self._on_box_checked(boxes, result.report, "")
        self._report_heading = "核对报告 · AI 核对"
        ai_lines = result.describe_lines()
        # `describe_boxes` 自己以「。」收尾，中间不再补一个（原先印成「。。」，2026-10-11 修）
        self._report_scope = describe_boxes(boxes) + ai_lines[0]
        self._show_ai_output(ai_lines)
        filled = [b for b in boxes if b.files]
        self._summary.setText(f"AI 核对 · {len(filled)} 个框")
        # 提示条只说结果：AI 那一步没成就说没成、为什么（浮层借走框时 AI 那块不在小窗里，
        # 这一句是那儿唯一的交代），然后是「不写进数据库」这个事实。「需人工核实 / 数字由模块算」
        # 由 AI 那块标题说（`describe_lines` 的第一行），原先这里再抄一遍，2026-09-28 铁律 12 删了。
        err = str(getattr(result, "error", "") or "").strip().rstrip("。")
        failed = ("" if result.ok else
                  f"AI 这一步没成（{err}），按模块核对。" if err else "AI 这一步没成，按模块核对。")
        self._say_run_result(failed + _NOT_SAVED
                             + (f"　{vocab_note}" if vocab_note else ""))

    def _show_ai_output(self, lines: list[str]) -> None:
        """把 AI 说的话摆进它自己那块（2026-09-17 用户「没有一个地方专门贴 ai 的输出」）。

        在此之前 AI 的话是塞进总结区的，和模块算出来的数字混在一段灰字里，
        分不出哪句是谁说的——而总结区这一轮按用户要求整块砍掉了，
        不给它另开一块，AI 的输出就一个字都没地方去。
        标题里带上模型名与成没成，正文逐行原样摆（**一句都不改写**，铁律 3）。
        """
        lines = [str(x) for x in (lines or []) if str(x).strip()]
        if not lines:
            self._clear_ai_output()
            return
        self._ai_title.setText(lines[0])
        # 只有一行时正文空着（原先填一句「（AI 这一次没有别的话要说。）」，2026-09-28 铁律 12 删了）
        self._ai_text.setText(chr(10).join(lines[1:]))
        self._ai_text.setVisible(len(lines) > 1)
        self._ai_scroll.show()

    def _clear_ai_output(self) -> None:
        """把 AI 那块收起来。**每次重新按框核对都要收**——上一次 AI 说的话留在屏幕上，
        配着这一次模块刚跑出来的发现，看着就像 AI 也参与了这一次（同「残留报告」那个病）。
        """
        self._ai_title.setText("AI 核对")
        self._ai_text.setText("")
        self._ai_text.hide()
        self._ai_scroll.hide()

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
        act.setEnabled(has_order)          # 没锁定合同号时灰着，不说为什么（铁律 12）
        act.triggered.connect(lambda _=False: self._pick_from_order_files(box))
        # 2026-09-15 删掉三条走本机归档目录的路（用户「所有链接本地盘的接口全都弃用」）：
        # 「从本机备份文件夹里选」「从已链接的客户文件夹里选」「在文件管理器里打开当前单文件夹」。
        # 留下的两条是**人当场从电脑上选**——那不是「链接本地盘」，是正当的输入口。
        for text, handler in (("从电脑上选文件…", self._pick_from_any_folder),
                              ("整个文件夹都放进来…", self._pick_whole_folder)):
            a = menu.addAction(text)
            a.triggered.connect(lambda _=False, h=handler, b=box: h(b))
        # 剪贴板上有文件（资源页复制的、资源管理器复制的）才点得动（2026-10-13，同 Ctrl+V）
        from ui.widgets.paste_files import has_clipboard_files

        a = menu.addAction("粘贴")
        a.setEnabled(has_clipboard_files())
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
        from activity.order_file_choices import list_order_files
        from bll.store.customer_overview import CHECK_PICKER_SKIPS

        return list_order_files(oid, skip_kinds=CHECK_PICKER_SKIPS)

    def _pick_from_order_files(self, box: CheckDropBox) -> str:
        """「从这一单的文件里选（含云端）」：按库里的记录挑，只在云端的先拉回来再读。"""
        from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QLabel,
                                       QListWidget, QVBoxLayout)

        ctx = self.order_context()
        no = str(ctx.get("order_no") or "")
        if ctx.get("order_id") is None:
            said = "还没锁定合同号。"
            self._hint.setText(said)
            return said
        rows, why = self.order_file_rows_or_why()
        if why:
            # 库没打开（多半是没登录）——这不是「没有文件」，是「看不到」，两句话不能混。
            # 原因原样说（铁律 6）；原先另弹一条「去设置页登录」的指路键，2026-09-28 铁律 12 删了
            self._hint.setText(why)
            return why
        if not rows:
            said = f"合同号「{no}」名下没有单据文件。"
            self._hint.setText(said)
            return said
        if not self._exec_dialogs:
            return f"{len(rows)} 份可选。"

        dlg = QDialog(self.dialog_parent())
        dlg.setWindowTitle(f"从这一单的文件里选（放进「{box.title()}」）")
        v = QVBoxLayout(dlg)
        # 只摆数据：哪一单、几份（原先还有「可多选：」与「要从云端拉回来」的说明，铁律 12 删了；
        # 每一份在哪儿写在它自己那一行上）
        v.addWidget(QLabel(f"合同号「{no}」名下 {len(rows)} 份"))
        lst = QListWidget()
        lst.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        from activity.order_file_choices import choice_label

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

    def paste_into(self, box: CheckDropBox) -> str:
        """框菜单里的「粘贴」：剪贴板上的文件放进这个框。"""
        from ui.widgets.paste_files import clipboard_files

        rows, paths = clipboard_files()
        return self._paste_into(box, rows, paths)

    def _paste_into(self, box: CheckDropBox, rows: list[dict], paths: list[str]) -> str:
        if rows:
            return self.take_library_files(box, rows)
        if paths:
            _added, said = box.add_paths(paths)       # 同拖进这个框（框发 changed，这一页照常排核对）
            return said
        return ""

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
            return "程序正在退出，这一次没有重新核对。"
        if self._run_worker is not None:
            return "上一次核对还在跑。"
        self._hint.setText("正在重新核对这一单……")
        self._busy.set_busy(True)
        self._run_worker = _RunCheckWorker(order_id, self)
        self._run_worker.done.connect(self._on_checked)
        self._run_worker.finished.connect(self._clear_run_worker)
        self._run_worker.finished.connect(self._run_worker.deleteLater)   # 同 _start_box_worker
        self._run_worker.start()
        # 这句会被 `_after_import` 接在导入汇总后面写上提示条，所以只说结果、不带下一步
        return "已开始重新核对。"

    def _clear_run_worker(self) -> None:
        self._run_worker = None
        self._busy.set_busy(False)

    # ---- 右上角「···」（2026-09-27：刷新 / 导入文件到这一单 / 看已忽略 收进一个菜单） ----

    def show_page_menu(self):
        """右上角「···」：这一页不常点的三件事。返回菜单（自检闸门与用例查项目用）。

        「导入文件到这一单…」没锁定合同号时置灰。导入走的仍是接单页那条路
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

        **重跑的是文件真正落到的那一单**（2026-09-08 审出来的）：合同不认传进去的 order_id，
        它按合同上的合同号自己找单（`importer._import_contract`，口径 5），而 ERPF 自建单的
        单号是 JX / LS 号，与纸面合同号不是一个号段——所以导合同十有八九落在另一张单上。
        照着当前单号盲目重跑，等于对一张什么都没收到的单跑核对，还报「补件成功」。

        2026-09-27 #13b：导入跑在 `activity/upload_tasks.UploadTask`（后台线程）上，字节进度交给
        底栏那枚环形进度（壳层注进来的 `progress_sink`），跑完 `_after_import` 收尾（汇总写进提示条 /
        通知阶段条 / 对落到的那一单重跑核对）。真在线程上跑时这里**立刻**返回「已开始导入」并写进
        提示条，汇总等跑完再换上去；`upload_tasks.SYNC`（用例）当场跑完时返回的仍是导入那句汇总。
        """
        from activity import upload_tasks

        ctx = self.order_context()
        oid = ctx.get("order_id")
        if oid is None:
            said = "还没锁定合同号，没有导入。"
            self._hint.setText(said)
            return said
        paths = [str(p) for p in (paths or [])]
        order_id = int(oid)
        target = {"customer": str(ctx.get("customer") or ""), "order_id": order_id,
                  "order_no": str(ctx.get("order_no") or "")}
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
        from bll.sources.importer import landed_orders

        self._hint.setText(said)
        self.notify_stage_changed()
        if parsed_any:
            # 只跑收到了单据的那一单，别把全库再跑一次；合同另落一单时跑的是它落到的那一单
            landed = landed_orders(results or [])
            target = order_id if order_id in landed else (landed[0] if landed else order_id)
            said += " " + self.run_check(target)
            self._hint.setText(said)
        elif results:
            # 结果的一部分，接在汇总后面说（原先另弹一条提示条，2026-09-28 起本页不再用它）
            said = f"{said}　这批文件没有解析出可核对的内容，只登记了档案。".strip()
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
            run = conn.execute(
                "SELECT id, started_at, passed, summary, checked_rules_json,"
                " inputs_json FROM check_runs ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if run is None:
                # 库里一次核对记录都没有：清成空白（`_show_nothing`，与闲着进本页同一份）
                self._show_nothing()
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
        # 报告那一行自己接「比的是：」，这里不带「这一次用的是：」（2026-10-11 之前两边都带，
        # 印出来是「比的是：这一次用的是：…」）
        self._report_scope = self._describe_run_inputs(run) or ""
        self._report_heading = f"核对报告 · 按库里这一单核对 · {run['started_at']}"
        self._summary.setText(
            f"{run['started_at']} · 按库里这一单核对 · 查了 {len(rules)} 条规则")
        # tooltip 两段：查了什么规则（第 9 条那层）+ 拿什么单据跑的（输入清单）。
        # **追加不替换**——规则名那半是先交付的功能。两段都是数据（铁律 12 的数据一类）。
        tip = f"这一次查了：{names}{more}" if names else ""
        tip_inputs = self._describe_run_inputs(run, prefix=True)
        if tip_inputs:
            tip = f"{tip}{chr(10)}{tip_inputs}" if tip else tip_inputs
        data_tip(self._summary, tip)

        self._show_findings([dict(f) for f in findings])
        if self._show_dismissed:
            self._say_run_result(f"已忽略的发现 {len(findings)} 条。" if findings
                                 else "没有被忽略的发现。")
        else:
            base = run["summary"] or (f"共 {len(findings)} 条发现。" if findings
                                      else "查过的规则都没挑出毛病。")
            if n_dismissed:
                base += f"　另有 {n_dismissed} 条已忽略。"
            self._say_run_result(base)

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
            self._say_run_result("没有被忽略的发现。" if self._show_dismissed
                                 else "这一次没有发现问题。")
        self._rows = rows
        self._severities = [str(row.get("severity") or "") for row in rows]
        self._rule_ids = [str(row.get("rule_id") or "") for row in rows]
        # 报告排版归 `report_text`（核对页与对话那条路共用同一份，不会出两种报告）。
        # 每一行带着它对应 `self._rows` 里第几条，`_line_finding` 就是那份对照表
        # ——双击跳转、右键忽略、按分区隐藏都照它走。
        lines = self._build_report_lines()
        self._line_finding = [int(getattr(ln, "finding", -1)) for ln in lines]
        with self._rows_batch():
            self._fill_report_rows(rows, lines)
        self._pick_default_bucket()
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
        from bll.check.present import location_cells, where_tooltip
        from bll.check.rules import rule_title

        self._table.setRowCount(len(lines))
        for r, ln in enumerate(lines):
            item = QTableWidgetItem(ln.text)
            idx = int(getattr(ln, "finding", -1))
            if 0 <= idx < len(rows):
                row = rows[idx]
                rid = str(row.get("rule_id") or "")
                where = str(row.get("where_text", row.get("where", "")) or "")
                src = str(row.get("source_ref", row.get("source_file", "")) or "")
                item.setData(Qt.ItemDataRole.UserRole, rid)
                # 缩写过的东西必须有地方看到全貌，否则就是把信息藏了（铁律 3）。
                # 2026-09-25 详情条删掉之后，「应该是 / 实际是 / 在哪儿」三行也搬到这里
                # ——与表里那两格同一份口径（`location_cells`）。这是**报告内容本身**
                # （铁律 12 的数据一类）。打头那一行 2026-09-28 起只写规则的名字：原先写的是
                # `rule_desc`（「这条规则查的是什么」的说明，2026-10-04 连同说明表一起删了），
                # 那是说明，不是数据。
                at_file, at = location_cells(
                    where, source_file=src, severity=str(row.get("severity") or ""),
                    at_hint=str(row.get("at_hint") or ""),
                    at_where=str(row.get("at_where") or ""))
                at_line = "　".join(x for x in (at_file, at) if x)
                actual = str(row.get("actual") or "")
                item_data_tip(item, "\n".join(x for x in (
                    rule_title(rid),
                    str(row.get("message") or ""),
                    f"应该是：{row['expected']}" if row.get("expected") else "",
                    f"实际是：{actual}" if actual and actual != "未提供" else "",
                    f"在哪儿：{at_line}" if at_line else "",
                    # 出处原文与完整路径是数据（两样都空时回空串，2026-10-04）
                    where_tooltip(where, source_file=src),
                ) if x))
            self._table.setItem(r, 0, item)

    def _build_report_lines(self) -> list:
        """这一次的报告有哪几行。排版归 `bll/check/report_text`，本页一个数都不算。"""
        from bll.check.report_text import build_lines

        try:
            from bll.config import load_check_rules

            cfg = load_check_rules() or {}
        except Exception:       # noqa: BLE001 - 配置坏了不该让报告整个出不来
            cfg = {}
        return build_lines(self._rows, checked_rules=self._report_rules,
                           tallies=self._report_tallies, scope=self._report_scope,
                           heading=self._report_heading or "核对报告", cfg=cfg)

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

        n = count_buckets(self._bucket_rows(), cfg=self._cfg())
        self._bucket = "todo" if n["todo"] else "all"

    @staticmethod
    def _cfg() -> dict:
        """现读核对配置。**分区判定的三处必须用同一份**——`_refresh_visibility` 的
        `bucket_of`、`_sync_bucket_buttons` 的 `count_buckets`、`_pick_default_bucket`
        原先都不传 cfg（`_fill_digest` 那时传了，它 2026-09-17 随总结区一起删了）；
        现场改过 `presentation.triage` 之后
        按钮上的条数、实际过滤、总结区三者会各说各话。配置坏了用缺省，不让页面白屏。
        """
        try:
            from bll.config import load_check_rules

            return load_check_rules() or {}
        except Exception:       # noqa: BLE001 - 铁律 6：细节进日志，界面不炸
            return {}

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
            said = "这一行是报告的抬头或小结，没有对应的出处。"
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
                return "这一条没法定位到文件。"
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
                                   highlight=plan.highlight)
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
            # 照片 / 扫描图也在应用内看（2026-10-12 起；原先一律交给系统程序）：同一扇预览窗，能转能画
            from ui.widgets.image_viewer import show_image_dialog

            ok, note = show_image_dialog(self.dialog_parent(), plan.path, exec_=self._exec_dialogs)
            return "" if ok else f"　{note}"
        if plan.kind == "dxf":
            # 2026-09-28 起交给电脑上的 CAD（同接单页的 `open_in_cad` 那条：COM → 文件关联 →
            # 如实说没找到程序）。原先跳整理页「读图纠错」把视野挪到图号上，那一页整个删了；
            # 核对页自己不装预览控件。图号已经写在 `plan.said` 里。
            ok, note = open_in_cad(plan.path)
            return "" if ok else f"　{note}"
        ok, note = open_file(plan.path)
        return "" if ok else f"　{note}"

    @staticmethod
    def _describe_run_inputs(run, *, prefix: bool = False) -> str:
        """把这次核对的输入清单翻成中文（「没查出问题」很可能只是没喂进去）。

        `prefix=True` 在清单前面接「这一次用的是：」（右上角那一句的悬停）；报告的 `scope` 不接——
        `report_text` 那一行自己写「比的是：」，两个都接就是「比的是：这一次用的是：…」（2026-10-11 修）。
        没留下清单的那一句两边一样。"""
        from bll.check.from_db import describe_inputs

        try:
            inputs = json.loads(run["inputs_json"] or "[]")
        except (ValueError, TypeError, KeyError, IndexError):
            return ""
        if not isinstance(inputs, dict) or not inputs:
            return "这条记录没有留下输入清单（v0.3 之前跑的）。"
        text = describe_inputs(inputs)
        return f"这一次用的是：{text}" if prefix else text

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
            menu.addAction(f"忽略这 {len(rows)} 条{kinds}" if len(rows) > 1
                           else f"忽略这条{kinds}",
                           lambda: self._dismiss_rows(rows, restore=False))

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

        from bll.check.report_text import build

        if not self._rows and not self._report_rules:
            said = "还没有核对结果，出不了报告。"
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
        said = f"核对报告已复制（{len(text.splitlines())} 行）。"
        self._hint.setText(said)
        return said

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
        """按级别过滤并定位。返回中文人话——AI 跳转后这句会回灌给模型。

        `files` + `box`（2026-10-07）：资源页文件右键「放进核对框 1 / 2」交过来的库里的文件，放进第 `box` 个框
        （框不够就补到那么多个）。"""
        if params.get("files"):
            try:
                n = int(params.get("box") or 1)
            except (TypeError, ValueError):
                n = 1
            n = max(1, min(n, 8))
            while len(self._boxes) < n:
                self.add_box(quiet=True)
            said = self.take_library_files(self._boxes[n - 1], params.get("files"))
            return f"已打开核对页，{said}"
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
        """报告只有一列，铺满就行。

        2026-09-20 报告取代发现表之后，原先那一大套「前四列量内容 + 挤压 + 文件名
        从中间收」整个不需要了——那几条是为五列表写的（留档见 git 历史）。
        **行高交给 ResizeToContents**（`_build` 里设的）：逐条说明最长 208 字，
        一列摆不下要折行，折了才看得全。
        """
        head = self._table.horizontalHeader()
        head.setStretchLastSection(True)

    def _refresh_visibility(self) -> None:
        """**行可见性只有这一处**（2026-09-14）。

        级别过滤（`_filter`，AI 与阶段条用）与分区（`_bucket`，人点的）取交集。
        在此之前只有 `_filter` 一个维度，分区是这次新加的——两套各管各的必然打架，
        所以合并成一个函数，`_apply_filter` 退化成它的别名（外部调用方不必跟着改）。
        """
        from bll.check.present import bucket_of

        cfg = self._cfg()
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
                rid = self._rule_ids[idx] if idx < len(self._rule_ids) else ""
                by_sev = bool(self._filter) and sev != self._filter
                by_bucket = self._bucket != "all" and bucket_of(sev, cfg=cfg, rule_id=rid) != self._bucket
                self._table.setRowHidden(r, by_sev or by_bucket)
        # 此刻按哪一级筛着——状态；后半句「点「看全部」恢复」是用法，铁律 12 删了（那颗键就在旁边）
        self._filter_hint.setText(
            f"只看{_SEVERITY_ZH.get(self._filter, self._filter)}" if self._filter else "")
        self._clear_filter_btn.setVisible(bool(self._filter))
        self._sync_bucket_buttons()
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

    #: 老名字留成别名——`apply_params` 与测试都在调它，没必要跟着改
    _apply_filter = _refresh_visibility

    def _bucket_rows(self) -> list[dict]:
        """分区计数用的那几格（级别 + 规则；AI 的意见不按级别分区）。"""
        ids = self._rule_ids if len(self._rule_ids) == len(self._severities) else [""] * len(self._severities)
        return [{"severity": s, "rule_id": r} for s, r in zip(self._severities, ids)]

    def _sync_bucket_buttons(self) -> None:
        """按钮上写真实条数，当前分区的那个按下去。条数是数出来的，不估（铁律 3）。"""
        from bll.check.present import count_buckets

        n = count_buckets(self._bucket_rows(), cfg=self._cfg())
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
