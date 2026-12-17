"""格式页（侧栏上叫「整理」）：各种文件之间转格式；Excel 料单逐格读成料单表 → 自检 → 逐格人工核对
→ 存为本单料单（第 11 条）。

**2026-10-26 用户「整理界面的『按料单识别』按键和功能都删掉弃用」**：中栏那颗「按料单识别」（把手写 / 拍照 /
扫描件交给视觉模型认成玻璃料单表）连同它的后台线程整条删了。下面那几段说「识别」的留档讲的是它，读的时候
换成「Excel 料单逐格读出来的那张表」——料单表从此只有这一种来源（`_read_sheet_path`，数逐格取自原件；2026-12-15 起
客户的表头没记过的问一次模型认列，在后台读）；扫描件、
图片转 Excel / PDF / Word / 提取文字照旧走 qwen 整理那条路，转 DXF 的描图底 / 自动描线照旧。核对框里那条
「抄出来的字像料单再按料单识别一遍」是核对自己的（`bll/check/from_files`），不在这一页，没动。

**2026-11-21 用户「导入的扫描件要能读，识别后逐格核对再入库」**：识别**照旧不自动跑在这页**，换成导入时
后台识别（资源页 / 新建文件夹 / 聊天放文件那条路，`bll/formats/scan_draft`）：登记档案之后把第 1 页识别成
料单表存成草稿挂在文件编号下。这一页打开那份文件时（`_accept_source` → `_load_scan_draft`）把草稿摆进逐格
核对表，原图与表格并排核对、勾选、点「存为本单料单」才入库——识别表 needs_review 恒 True、有问题的行勾不上、
`_ensure_reviewed` 那道逐格核对窗的闸一道没松；核对完存好的草稿随之清掉（`_clear_scan_draft`）。

第二个业务阶段（接单 → **格式** → 核对 → …）的承载页。**只有一页，没有子页签**
（2026-09-28 用户「把读图纠错的整个功能删掉，现在完全不需要这个功能了」：原先的第二个
子页签「读图纠错」——把 DXF 画出来、按图层点亮、人工给图层写含义进 read_hints 词典、
确认过的拼进料单识别提示词——连同 `bll/readhints/`、`bll/dwg/geometry.py`、
`ui/widgets/dxf_view.py` 整个删掉；页签容器随之拿掉，转换那一页直接摆在页面上）。

- **料单转换**（2026-10-26 起视觉识别那一半删了，见上）：把手写 / 拍照 / 扫描（PDF 第一页）的料单交给视觉模型识别成表 → 七类硬约束自检
  （bll/parsers/scan_selfcheck）→ 原图在左、表格在右逐格核对改错 → 勾选无误的行 → 转格式。
  **识别恒不可信**（CLAUDE.md 实测：6 个字段最好只对 1 个），有 issue 的行默认不勾选，
  永远没有「识别直接入库」的路径——入库的是人核对、勾选、双击之后的值。

  2026-09-15 用户又改了一次：「转格式功能长得太复杂了，我们根本不需要预览，也不需要三个栏，
  就左边栏里放进去文件，中间有个确认按钮，下面有栏位选择转化格式，右边栏里出现了文件的
  转化完的文件名字，让这个文件可以直接从框里拖出去或者存进选中的云文件夹。」现在是三个框：
    左 = 一个拖放框（`CheckDropBox`，与核对页同一个控件，开 `single=True` 只装一份
         ——转格式整条链只认一份源文件，框里摆两份却只转一份就是界面骗人）；
         点一下弹菜单：从本单/云端选、从电脑选、清空。
    中 = 「确认转换」按钮 + **按钮下面**那个格式栏位（用户指定的顺序）。转不了时按钮是灰的；
         放了文件、换了格式之后转不了的原因写在提示条上（那是那一下操作的结果），
         灰着的按钮本身不带悬停说明（铁律 12）。
    右 = 转出来的文件（`FileDragTable`）：双击打开，**按住一行能直接拖到资源管理器或聊天窗口**
         （`QMimeData.setUrls`，拖的是真文件），选中点「存进本单」走 `stores.register_export`
         登记进这一单并上云——不是往某个目录里拷一份（口径「云端为真」）。
  **砍掉的是「常年摆在页面上的预览与逐格核对表」，不是核对本身**：识别出来的数字不经人
  逐格核对就落地，这条防线由铁律 1/2/3 与 2026-08-27 视觉实测（6 个字段最好只对 1 个）
  一起顶着。它现在是点「确认转换」时弹出来的那扇窗（`_ensure_review_dialog`），
  原图与表格仍然并排（2026-09-08 定的核对姿势），有 issue 的行仍然默认不勾；
  同一份文件核对过一次，接着转第二种格式不再重复弹（`_reviewed_for`）。
  「一行都没勾就不转」那道闸门从 `_convert_blocked` 挪进了 `_ensure_reviewed`——留在原处
  就成了「按钮灰着，而让人去勾的那张表根本不在眼前」。
  **能力边界没变**：这几条转换全部从识别出来的料单表出发，只认图片与扫描件 PDF；
  xls / 文字版 PDF / DXF 摆进左框只为让人看见文件名，提示条会说清为什么转不了。
  口径照 CLAUDE.md：Excel 料单与合同、文字版 PDF 合同在资源页「导入资料」直接入库，
  不必经过这一页；扫描件与图片只能在这里识别，且**恒不自动入库**，必须逐格核对、勾选、走
  「存为本单料单」（2026-09-16 之前是格式下拉里的「转 Excel 并存为本单料单」一条，
  下拉简化后搬成中栏一颗按钮）。
  **界面上不写提示**（2026-09-28 铁律 12，用户「系统性地排查所有的提示，不管有没有用，全部都删掉」）：
  原先挂在「要转的文件」框悬停里的那段用途说明（`_PURPOSE_TEXT`）、提示条上的闲话（`_IDLE_HINT`）、
  确认按钮的每种转法说明（`_TARGET_TIPS`）、第二个框每一条的悬停说明、各颗按钮的悬停说明，
  以及每句结果后面「在「X」里选…」「点「X」…」「进度写在这里」这类下一步，全部删掉。
  提示条闲着时是空的，只写三样：刚做的那一下成没成、正在做到哪、做不成的原因。
  `set_compact_chrome` 留着（眼睛的整理小窗借这几件时开关它），现在两副面孔的字是一样的。
  「按图上的比例」那条两步式的说明挪进按钮上的字：第一次点之后按钮写「按 1:5 转换」、
  提示条写「比例 1:5」（铁律 12 的特例一：机制非说不可时，话写在按钮名上，不写成一句说明）。
  拖一份 DWG/DXF 进来只是收进框（2026-09-28 起落框不再在后台先读一遍图），
  转 Excel / PDF / 图片 / DXF 各自经 `bll/dwg/service` 转换读图（有缓存）。

2026-09-08 用户三条意见后的重做：
- 「AI 识别不仅要做图纸的，也要做料单的，有些料单是手写的」：识别本来就在这一页，但产物只能
  导到导出目录、与订单无关，接单页那一单还是没有料单——现在识别件可以从本单文件夹里挑，
  核对完一键存成本单料单，核对页接着跑；扫描件 PDF 也能识别。
- 「格式界面的操作逻辑要修改」：顶部常显当前单（接单页检索栏锁定的那一单），
  「从本单文件里选」要转的文件，也能拖进来或从电脑上选。挑哪几份、每一行写什么与核对页那扇窗
  共用 `activity/order_file_choices`（2026-10-04 第五波 W21：与资源页这一单的文件夹同一份五路并集，
  单据类型写中文；这扇窗连本系统出的产物也列——「存进本单（云文件夹）」存进来的转格式产物与图纸
  文字清单别的页面都列不出来，见 `_order_files`）。
- （第三条「读图纠错根本看不到图」说的是 2026-09-28 删掉的那个页签。）

识别与转换都跑在 QThread（打视觉模型几秒到几十秒、大图转换也要十几秒，不能卡界面；
worker 不碰控件）。

2026-10-04 卡顿排查（W08）：
- 转 DXF 那几条（矢量原样转、按图上的比例、描图底、自动描线、编号图）原先在界面线程上当场转，
  稠密图纸一次卡 7～10 秒；现在走 `_ExportWorker`（`_run_dxf`），模块级几个转接把 progress /
  should_stop 收下不用、把落 PNG 那一步也挪进线程。它们停不下来，所以不摆「停止」；
  交给出口的是原件不是转正副本；收尾一处（`_on_dxf_done`），产物按 `export` 记。
- 「按图上的比例」：第一下在线程里找比例（`_ScaleWorker`），第二下用第一下找到的数（认这份文件的
  改动时间与大小），比例刚摆上按钮的一个双击间隔里鼠标点进来的不算确认（不走模态，铁律 2）。
- 第二个框（版式）建页时不摆，第一次露出来 / 眼睛小窗借 / 放文件 / 换目标时才摆（`_ensure_choices`）：
  建页不再用 openpyxl 打开 6 份模板。版式表头的缓存挪进 `bll/formats/excel_layouts`，按模板改动时间认。
- 「要转的文件」那个菜单 exec 完就 deleteLater。

2026-10-05「转换规则」那颗键改开小窗（用户：「切换到了某一个功能以后打开规则就是一个小窗口，只显示此功能相关的规则……
可以直接做维护」）：`_open_rules` → `activity/format_rules_window.py`，只列眼前这一条转换会带的规则。带不带、带哪一种
版式由 `_rules_scope` 照 `_on_confirm` 的分路说了算（用例交叉核对，改分路时两边一起改）；不带规则的那几条只摆一句事实。
眼睛的整理小窗借着这颗键时同样开这扇窗（挂在小窗名下）。

2026-10-05「临时信息」（用户：「整理功能里面的文件筐里面需要有一个小文本框可以写一些临时得到的信息，
而不是非得写进文件再上传文件」；拍板：当成多一份来源，只有这段字也能转，字一直留着直到人自己删，
不存库、不上传）：
- 「要转的文件」框底下一个名字 +「临时信息」小文本框（`CheckDropBox(..., notes=…)`，核对页的框没有它）。
  它长在框里，眼睛的整理小窗借这个框时一起借走、一起还回来。字只在这个控件里：不写库、不写盘、
  不进 change_log、不上传；拿掉文件 / 清空这个框 / 转完都不动它。
- 用得上它的转法（`_run_export(..., notes=True)` 与 `_run_doc_plan`）：转 Excel / PDF / Word 走模型的那几条
  （不指定、厂里的版式、「其他」）与提取文字的三条 qwen 整理——`read_contents` 把它并成最后一份，
  标题「【第 N 份 / 共 M 份：临时信息】」，模型看得见，数字回查当它是原文。只有它时产物叫「临时信息_…」。
- 用不上的转法：转 DXF、转图片、图纸清单 / 立面图统计、图纸画成 PDF / 图片、核对过的料单表摆表、
  原样纯文字。只有临时信息时它们拦下并说一句原因（「框里只有临时信息，转不了 DXF。」）；有文件时
  照常只转文件，结果那句后面接一次「临时信息这一次没用上。」（`_notes_unused_said`）。
- 首页交过来一批文件直接开跑的那一趟不用它（同那一趟先把框里原先的文件拿出去，2026-09-24）。

2026-10-14 用户两条：
- 「放几份图纸转pdf的时候就问用户是分开转还是并成一份」：框里几份**全是**图纸、转 PDF 时，「确认转换」先弹
  `_DrawingsPdfModeDialog`（「分开转」「并成一份」「取消」，QDialog）；两种都走 `_ExportWorker`
  （`_drawings_pdf` → `any_export.export_drawings_pdf`），分页那一条对每一份都管用。原先这里没拦，几份图纸
  掉进 qwen 整理那条路、分页那一条还被当成版式交了过去。混着别的文件（主文件是图纸）照「一次只转一份」拦。
- 「pdf要求用户的旋转的时候要把所有页用一列的方式列在旁边……也可以选择全部页一起旋转」：方向确认窗改成逐页
  （`ui/widgets/pdf_rotate_dialog.py`），`dlg.turns()` 交回每一页的角度，`pdf_rotate.apply_turns` 写进副本。

2026-10-15 用户：「不要出现任何关于ai的工作状况的提醒文字」「检查所有页面上的提醒文字，全删」（铁律 12 延伸）：
- 识别途中「图片已发给模型，等它看图……」「模型正在回传识别结果：已到第 N 行……」删了（有转圈与「停止」），
  开头那句改成「正在识别……」；转换途中 bll 那一侧的「正在让 qwen…」也删了；
- 缺漏确认窗不再摆 AI 复查那几处、也不再为它们单独弹窗；「先不出」那句只说没读出来的格数；
  出完单据之后「有 N 格没读出来，单据上空着」不再接在结果后面；
- 「转换规则」小窗里不带规则的那几句不提模型（「这一条转换不带规则。」）；
- 识别完那句「自检发现 N 行有问题」后面的「（已标出、默认不勾选）」删了（勾不勾照旧由自检定）。

2026-10-21 转换队列（用户调研黑湖科技之后拍板「可以全做」，任务本身与口径在 `activity/format_queue.py`）：
- 转着的时候再点「确认转换」不拦，**排进队**；前一条转完自动接着转下一条（一次只转一条）。原先那句「上一份还在转。」
  （`_convert_blocked` / 几个出口里）删了；确认键转着的时候照样亮着。连点两下同一条不排两份（`_submit` 认签名）。
- **开跑时一律读任务里存的值，不读页面**：各个出口（`_run_export` / `_run_dxf` / `_run_doc_plan` / `_export_sheet_index` /
  `_export_takeoff` / `_export_with`）只在点的那一刻把要用的东西装进 `ConvertJob.params`，真开跑在 `_launch`。
  人要点的几道确认（方向确认窗、选页、`_convert_blocked`、按图上比例的两步式、逐格核对窗、分开转还是并成一份）照旧在
  点的那一刻走完，过了才排进队。找比例那一下另占一个位子（`_scale_worker`），不跟转换抢。
- 缺漏确认窗：排着轮到的那一条停在「待补 N 格」，人点那一条才弹（`_pop_now` 判当场弹不弹）；后面照常往下转。
- 队列在右边那一栏「转出来的文件」上面（`ui/widgets/convert_queue.py`），每一条：名字、状态、分步进度
  （读原件 / 填表 / 出文件，判据在 `format_queue`）；转好了的点一下就选中产物表里那一份，没转成的悬停是原因；
  右键：对照 / 停止 / 拿掉。「停止」只停在转的那一条，排着的照常往下转。
- 对照（同日第三件）：转好了的那一条或「转出来的文件」里那一份右键「对照」，开 `ui/widgets/compare_dialog.py`：
  左边原件、右边产物。
- 退出：有排着 / 待补的，关窗那道问一句（`unsaved_reason`）；在转的那一条照旧等它停（`stop_workers`），排着的不跑。

2026-11-13 用户两条（「整理功能只有转 excel-合同的工作流最完整」）：
- 「其他」那条：空白表放进「当版式的空白表」框之后自动弹 `_CustomKindDialog` 问这张表是什么单据
  （加工承揽合同 / 订单 / 对账单 / 订货明细 / 其他），定下的版式 key 记在 `self._custom_kind`、
  随任务交进 bll（`template_kind`）——填表按它挑那一类的 AI 规则（`custom_form.fill_blank_form(kind=)`），
  「转换规则」小窗跟着列那一类；换一份空白表重新问，拿掉 / 读不了回到「其他」。
- 订货明细（detail）与「其他」与合同同形：跑两遍比一比（`twice`）、两遍不一样的格子清空摆成下拉问人、
  空白表上标签右边空着的格子问人，缺漏确认窗过了才落文件（`any_export._plan_table` / `_plan_custom`）。
  订货明细走 `_run_doc_plan`（`_export_content` 里那条分支），带「原始表」的工作簿照旧一次写成「最终表」。
"""

from __future__ import annotations

import logging

from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, QThread, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from activity import format_queue as fq
from activity._base import PageActivity
from bll import errtext
from ui.styles.loader import mark_table, set_btn_role, wire_button_cursors
from ui.widgets.note_line import NoteLine
from ui.widgets.busy_spinner import BusyHintRow
from ui.widgets.coach_mark import mark_anchor
from ui.widgets.drag_feedback import PageDragFeedback
from ui.widgets.tips import item_data_tip

from bll.formats import planner as _planner  # noqa: E402 - 只 import 标准库，启动路上不拖 openpyxl
from bll.widgets import format_text as _ft  # noqa: E402 - 这一页上的字，网页版同一份（2026-10-27）
from bll.widgets import doc_template_text as _tx_doc  # noqa: E402 - 出单格式那几个字（2026-12-03）
from bll.formats import convert_jobs as _convert_jobs  # noqa: E402 - 一次转换的活本身（只 import 标准库）

log = logging.getLogger(__name__)

#: 识别表的列 = ScanTable 的列 + 前置的勾选列
_CHECK_COL = 0

#: **后缀不决定任何功能能不能用**
#: （2026-09-16 用户「不要让后缀影响功能，就算我没放『料单』的后缀，也要可以正常转格式」）。
#: 判据一律是 `bll/formats/sniff.sniff`，在文件落进框、拿得到本体那一刻判一次，
#: 结果存在 `self._sniff` 上给格式框的判据用（`_options_for` / `_convert_blocked`）。
#: 原先这里还有一个 `_DRAWING_SUFFIXES`，只给读图纠错页签粗筛本单文件用，2026-09-28 随那一页删掉。


def _shrinkable(combo) -> None:
    """让下拉能跟着栏位缩窄。

    QComboBox 的最小宽度默认由**最长的那一条**撑着，于是一条长文案就能把整页的最小宽度
    顶上去——2026-09-16 用户报的「开对话框时格式界面 ui 有重叠」正是这么来的
    （那条 39 个字的选项一个人要 498px）。改成按「最少显示几个字」算，长的那条在框里
    显示不全，弹出的列表里是全文。
    """
    from PySide6.QtWidgets import QComboBox as _C

    combo.setSizeAdjustPolicy(_C.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(6)


#: 「转成什么格式」那个下拉：**六条**（09-16 定的五条，09-17 加了「转图片」；
#: 2026-09-16 用户「现在转格式的选择栏长得太复杂，
#: 直接简化成『转excel』『转pdf』『提取文字』『转word』『转dxf』这几个选项。
#: 多余的工作可以在文件转出来以后再说」）。
#:
#: 在此之前是分组的 12 条，最长的一条 39 个字，**光这一个控件的最小宽度就要 498px**，
#: 把整页的最小宽度顶到 1032px——而外壳给工作区的下限只有 560px，于是一开对话栏
#: （它占 400px）工作区就不够，页面缩不下去、内容顶出去互相压在一起。用户同日报的
#: 「在开启 ai 对话框的时候，格式界面的 ui 有重叠」就是这条，实测同一根因；
#: 换成短名之后这个下拉只要 114px。
#:
#: 「具体怎么转」不再让人在这里挑，改由**这份文件是什么**决定（同一天定的按内容判档口径）；
#: 真正挑不掉的那几种（版式、转 DXF 的做法）摆进第二个框，见 `_options_for`。
_TARGETS = _planner.TARGETS

#: 「提取文字」下面那三条 qwen 整理、图纸怎么分页：判据与名字都在 `bll/formats/planner`（2026-10-27 网页版第 5 期挪过去）
_TEXT_OPTIONS = _planner.TEXT_OPTIONS
_PAGE_MODES = _planner.PAGE_MODES

#: 三种「整理成一张表」的目标（版式对这三种都管用——2026-09-16 用户
#: 「excel 转 pdf 的时候也需要可以选择导出的格式」）
_TABLE_TARGETS = _planner.TABLE_TARGETS

#: 「其他」：人自己放一张空白表当版式（2026-09-20 用户第 2 条）。
#: **这个字面量与 `bll.formats.any_export.CUSTOM_LAYOUT` 必须一样**，两边不一致时
#: 界面选了「其他」而 bll 认不出，是那种一声不吭的失败。
#: 为什么不直接 import 过来：这个文件**一个模块级的 bll import 都没有**（四十多处全是
#: 函数里现导），而 `any_export` 一进来就拖着 openpyxl / ai_convert / content / excel_layouts
#: ——页面建得起来是在启动路上的事。所以照本仓已有的办法：各写一份 + 用例钉死两边相等
#: （同 `sheets.is_scale_pair is pdf_scale.is_scale_pair` 那条）。
_CUSTOM_LAYOUT = _planner.CUSTOM_LAYOUT

#: 「要转的文件」框底下那个小文本框的名字（2026-10-05）。**与 `bll.formats.content.NOTES_NAME`
#: 必须一样**（同 `_CUSTOM_LAYOUT` 那条：这个文件不在模块级 import bll，各写一份、用例钉死两边相等）。
_NOTES_NAME = "临时信息"
#: 框里写着临时信息、而这一条转法用不上它时，接在结果那句后面的一句（只说一次，只在出了文件时说）
_NOTES_UNUSED = _ft.NOTES_UNUSED
#: AI 收件箱读到的资料带进「临时信息」（2026-10-20，`_carry_inbox`）。测试缝：conftest 会话级关掉
#: （这一页在用例里成百次进门、点名一单，每次都在后台算一遍收件结论），要它的用例自己打开
INBOX_CARRY = True

#: 没有当前单时提示条上那一句（2026-10-23 只用订单号：原先写「还没有锁定合同号」，而当前单不一定有号）
_NO_CURRENT = _ft.NO_CURRENT


def _ctx_said(ctx: dict) -> str:
    """说到当前单时的叫法（`order_ops.order_said`）：有号「订单号「JX…」」，没号「「客户 · 项目」这一单（订单号未提供）」。"""
    from bll.store.order_ops import order_said

    ctx = ctx or {}
    return order_said({"order_no": ctx.get("order_no"), "customer": ctx.get("customer"),
                       "project_name": ctx.get("project")})


def _ask_name(parent, title: str, label: str, text: str):
    """问一个名字（`QInputDialog` 的薄包装，「转出来的文件」改名用，2026-11-23）。取消回 None。
    单独一个模块级函数：用例打桩，不弹真窗（同 `knowledge_classify_pane._ask_text`）。"""
    from PySide6.QtWidgets import QInputDialog

    got, ok = QInputDialog.getText(parent, title, label, text=text)
    return str(got) if ok else None


#: 图纸转 Excel 的「玻璃尺寸统计（立面图）」（2026-09-29 用户：「要让 qwen 也能实现一样的功能」，
#: 照 Claude 给 S1 配套楼平立面图出的那份统计）。程序读数、qwen 看语义，见 `bll/formats/glass_takeoff.py`
_TAKEOFF = _planner.TAKEOFF

#: PDF 转 Excel 的「照原样排版」（2026-10-13 用户：「把pdf转成一模一样的excel，格式字体等等都一样」）。
#: 有文字层的页不经过模型：字、线、字体、红章照 PDF 上的位置搬进格子，见 `bll/formats/pdf_excel.py`；
#: 扫描页（同日第二版）程序找线与每一行字的位置、视觉模型只认字，见 `bll/formats/pdf_excel_scan.py`
_PDF_SAME = _planner.PDF_SAME

#: 「转换规则」小窗里，不带规则的那几条转换各摆的那一句事实（2026-10-05，`_rules_scope`）
#: 2026-10-15 起这几句不提模型怎么干的活（用户：不讲 AI 的工作状况），只说带不带规则
_NO_MODEL_SAID = _planner.NO_MODEL_SAID
_SHEET_SAID = _planner.SHEET_SAID
_RAW_TEXT_SAID = _planner.RAW_TEXT_SAID
_TAKEOFF_SAID = _planner.TAKEOFF_SAID
_PDF_SAME_SAID = _planner.PDF_SAME_SAID

#: 第二个框的标题，跟着目标变
_OPTION_LABEL = _planner.OPTION_LABEL

#: 「转 DXF」下面那几种做法 → 各自的出口方法名
_DXF_HANDLERS = {
    "redraw": "_export_redraw",
    "redraw_out": "_export_redraw",
    "numbering": "_export_dxf",
    "underlay": "_export_underlay",
    "sketch": "_export_sketch",
    "pdf_raw": "_export_pdf_dxf",
    "pdf_scaled": "_export_pdf_dxf_scaled",
}

class _ExportWorker(QThread):
    """任何文件 → 文字 / Excel（bll/formats/any_export）：读内容 + 调 qwen + 落文件都在线程里。

    调 qwen 要几十秒到一两分钟，主线程上跑就是「点了没反应」。与 `_ScaleWorker` 同一套
    约定：只发信号不碰控件；`done` 三条路（成功 / 失败 / 异常）都发，收尾接 `finished`。
    """

    done = Signal(str, str)         # (产物路径，空串=没转成; 中文说明)
    progress = Signal(str)          # 转换途中的一句进度

    def __init__(self, fn, src: str, parent=None, *, sheets: dict | None = None, **kwargs) -> None:
        super().__init__(parent)
        self._fn = fn
        self._src = src
        self._kwargs = kwargs           # 例如「导出 Excel 的格式」选的那种版式
        #: 框里每份 Excel 勾了哪几张表（2026-10-21，`bll/formats/sheet_pick`）：线程里读之前套上
        self._sheets = dict(sheets or {})
        self._stop = False

    def request_stop(self) -> None:
        """用户按了「停止」。流式那一层每收一个分片查一次，断连后按正常结果返回。"""
        self._stop = True

    #: 这一条能不能中途停（DXF 那几条出口停不下来：bll 那一侧不认 should_stop，2026-10-04）。
    #: 停不下来的活**不摆「停止」**——摆了、点了、提示条写「这一次不会出文件」，而文件照样出来，
    #: 那是一句假话。
    stoppable = True

    def run(self) -> None:  # noqa: D102
        path, said = _export_job(self._fn, self._src, self._kwargs,
                                 progress=self.progress.emit, should_stop=lambda: self._stop,
                                 sheets=self._sheets)
        self.done.emit(path, said)


#: `_ExportWorker` 的活本身：连库 → 调出口 → 拼一句结果（2026-10-27 挪进 `bll/formats/convert_jobs`，网页版同一段代码）。
#: 测试缝 `upload_tasks.SYNC` 下 DXF 出口当场跑完时走的也是它（见 `_start_export`）。
_export_job = _convert_jobs.export_job


# ---- 转 DXF 那几条出口的转接（2026-10-04 卡顿排查 F7-6）----
# 原先 `_on_confirm` 在界面线程上直接调这几条：一页稠密的矢量图纸转 DXF 要把窗口卡住 7～10 秒
# （Win7 上更久），自动描线 0.6 秒，按比例那条每点一次还要再找一遍比例 1.5 秒。现在一律交给
# `_ExportWorker`（与转 PDF / 图片同一条路），这几个转接只做两件事：把 worker 递过来的
# progress / should_stop 收下不用（bll 那一侧不认这两个参数），以及把扫描件 / 图片先落一张 PNG
# 的那一步（`image_for_cad`）也挪进线程。出口本身「(路径, 中文说明)、不抛」的口径不变。
# pdfium 那把全进程锁（bll/pdfium_guard）由 bll 里每个调 pdfium 的地方按段自己拿，这几个转接
# **不在外面整段包**：第一轮那样包，转一次 DXF 就把锁攥上 7～10 秒，别的页面放文件判档全得等。

_dxf_pdf = _convert_jobs.dxf_pdf
_dxf_underlay = _convert_jobs.dxf_underlay
_dxf_sketch = _convert_jobs.dxf_sketch
_dxf_numbering = _convert_jobs.dxf_numbering
_pdf_same = _convert_jobs.pdf_same
_images_pdf = _convert_jobs.images_pdf
_drawings_pdf = _convert_jobs.drawings_pdf


#: 「分开转 / 并成一份」那扇小窗回的两个值（取消回空串）
_SPLIT, _MERGE = _ft.SPLIT, _ft.MERGE


class _DrawingsPdfModeDialog(QDialog):
    """框里几份图纸转 PDF：分开转（每份一份 PDF）还是并成一份（2026-10-14 用户「放几份图纸转pdf的时候
    就问用户是分开转还是并成一份」）。

    QDialog 不是 QMessageBox（后者在 PySide2 + offscreen 上 exec 必段错误，Win7 那一关验不到）；
    样子照 `ui/widgets/confirm_dialog.py`（同一个 objectName，同一套样式）。窗上只写问题 + 几份（铁律 12），
    三颗键的名字就是做法。`choice()` 回 `_SPLIT` / `_MERGE`，取消 / Esc / 关窗回空串。
    """

    def __init__(self, parent: QWidget | None, count: int) -> None:
        super().__init__(parent)
        from bll.widgets.theme import T

        self._choice = ""
        self.setObjectName("confirmDialog")
        self.setWindowTitle(_ft.DRAWINGS_PDF_TITLE)
        self.setModal(True)
        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(20), T.px(18), T.px(20), T.px(16))
        v.setSpacing(T.px(14))
        body = QLabel()
        body.setObjectName("confirmBody")
        body.setTextFormat(Qt.TextFormat.PlainText)
        body.setText(_ft.drawings_pdf_question(count))
        body.setWordWrap(True)
        v.addWidget(body)
        # 一句话摆得下一行就别折（折出半个「份？」不好看），太长再折
        want = body.fontMetrics().horizontalAdvance(body.text()) + T.px(48)
        self.setMinimumWidth(min(max(T.px(380), want), T.px(640)))
        row = QHBoxLayout()
        row.addStretch()
        self._cancel = QPushButton("取消")
        set_btn_role(self._cancel, "muted")
        self._cancel.clicked.connect(self.reject)
        # 两种做法一样分量（不替人偏向哪一种）：都是描边键，回车落在「分开转」上（每份照单份那条出，什么都不并）
        self._split = QPushButton("分开转")
        set_btn_role(self._split, "outline")
        self._split.clicked.connect(lambda: self._pick(_SPLIT))
        self._merge = QPushButton("并成一份")
        set_btn_role(self._merge, "outline")
        self._merge.clicked.connect(lambda: self._pick(_MERGE))
        for btn in (self._cancel, self._split, self._merge):
            row.addWidget(btn)
        v.addLayout(row)
        self._split.setDefault(True)
        self._split.setAutoDefault(True)
        self._split.setFocus()
        wire_button_cursors(self)

    def _pick(self, choice: str) -> None:
        self._choice = choice
        self.accept()

    def choice(self) -> str:
        """人点的那一种：`_SPLIT` / `_MERGE`；取消、Esc、关窗都是空串。"""
        return self._choice if self.result() == 1 else ""


class _CustomKindDialog(QDialog):
    """「其他」那条：空白表放进框里之后问这张表是什么单据（2026-11-13 用户：「放进格式后自动弹出的小窗
    以确认这点并连接上相应的 ai 规则」）。

    样子照 `_DrawingsPdfModeDialog`（同一个 objectName、同一套样式，窗上只写问题 + 键名，铁律 12）。
    五颗键各是一种单据，点哪颗 `choice()` 回哪个版式 key（「其他」= 空串 = 不按哪一种）；
    取消 / Esc / 关窗回 None（照原来那份，不改）。
    """

    #: 键名 → 版式 key（同 `ai_form._DOC_ZH` 的那几种；「其他」没有固定的版式）
    _KINDS = (("contract", "加工承揽合同"), ("order", "订单"), ("statement", "对账单"),
              ("detail", "订货明细"), ("", "其他"))

    def __init__(self, name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        from bll.widgets.theme import T

        self._choice = None
        self.setObjectName("confirmDialog")
        self.setWindowTitle("这张表是什么单据")
        self.setModal(True)
        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(20), T.px(18), T.px(20), T.px(16))
        v.setSpacing(T.px(14))
        body = QLabel()
        body.setObjectName("confirmBody")
        body.setTextFormat(Qt.TextFormat.PlainText)
        body.setText(f"《{name}》是什么单据？")
        body.setWordWrap(True)
        v.addWidget(body)
        want = body.fontMetrics().horizontalAdvance(body.text()) + T.px(48)
        self.setMinimumWidth(min(max(T.px(420), want), T.px(760)))
        row = QHBoxLayout()
        row.addStretch()
        self._cancel = QPushButton("取消")
        set_btn_role(self._cancel, "muted")
        self._cancel.clicked.connect(self.reject)
        row.addWidget(self._cancel)
        last: QPushButton | None = None
        for key, label in self._KINDS:
            btn = QPushButton(label)
            set_btn_role(btn, "outline")
            btn.clicked.connect(lambda _checked=False, k=key: self._pick(k))
            row.addWidget(btn)
            if key == "":
                last = btn          # 「其他」（不按哪一种）当缺省：回车落在它上面（同原先只带「都适用」规则的行为）
        v.addLayout(row)
        if last is not None:
            last.setDefault(True)
            last.setAutoDefault(True)
            last.setFocus()
        wire_button_cursors(self)

    def _pick(self, choice) -> None:
        self._choice = choice
        self.accept()

    def choice(self):
        """人点的那一种版式 key（「其他」= 空串）；取消、Esc、关窗都是 None（照原来那份）。"""
        return self._choice if self.result() == 1 else None


def _file_stamp(path: str) -> tuple | None:
    """(改动时间, 大小)：「按图上的比例」那次回显认的是**这一份文件的这一个样子**。"""
    try:
        st = Path(path).stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


class _ScaleWorker(QThread):
    """「按图上的比例」第一次点：在线程里找图上的比例注记（`pdf_scale.recover_scale`）。

    稠密图纸上要一秒多，原先每点一次都在界面线程上找一遍。结果交回界面线程，由那边把比例
    摆上按钮（回显只在界面线程上写）。不碰 Qt 控件；`done` 三条路都发（出错发 None）。
    """

    done = Signal(object)            # ScaleFinding 或 None
    stoppable = False                # 找比例停不下来，也很快：不摆「停止」

    def __init__(self, src: str, parent=None) -> None:
        super().__init__(parent)
        self._src = src

    def run(self) -> None:  # noqa: D102
        self.done.emit(_find_scale(self._src))


class _ConfirmMouseClock(QObject):
    """记下确认键上最后一次鼠标松开的时刻（`page._confirm_mouse_t`），给 `_too_soon_after_echo` 用。

    只记不拦（返回 False，事件照常交给按钮）：判「双击的第二下」要知道这一下是不是鼠标点的、
    在比例摆出来之后多久点的——代码里调的 `click()` 没有鼠标事件，不会被当成双击。
    """

    def __init__(self, page) -> None:
        super().__init__(page)
        self._page = page

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt 命名
        if event.type() == QEvent.Type.MouseButtonRelease:
            import time

            self._page._confirm_mouse_t = time.monotonic()
        return False


_find_scale = _convert_jobs.find_scale
_order_no_for_files = _convert_jobs.order_no_for_files


class _DocPlanWorker(QThread):
    """「填单据」那一半（读文件 + 调 qwen），**不落文件**。

    2026-09-20 用户「如果 ai 转格式遇到缺漏信息，需要弹窗向用户确认」：确认窗只能在
    GUI 线程上弹，而填表要几十秒必须在线程里——所以劈成两半，线程只管填，
    主线程拿着 `plan.asks` 弹一次窗，人补的值并回去再渲染（渲染是纯 openpyxl，快）。
    """

    done = Signal(object, str)      # (DocPlan 或 None, 出岔子时的中文说明)
    progress = Signal(str)

    def __init__(self, src, parent=None, *, sheets: dict | None = None,
                 order_file_ids: list | None = None, **kwargs) -> None:
        super().__init__(parent)
        self._src = src
        self._kwargs = kwargs
        self._sheets = dict(sheets or {})      # 框里每份 Excel 勾了哪几张表（2026-10-21）
        self._order_file_ids = list(order_file_ids or ())   # 框里每一份的库编号（本机文件是 None）
        self._stop = False

    def request_stop(self) -> None:
        self._stop = True

    def run(self) -> None:          # pragma: no cover - 线程体，离屏用例直接调 bll
        # 活本身在 `bll/formats/convert_jobs.plan_docs`（网页版同一段）；订单号在这条线程上查
        plan, why = _convert_jobs.plan_docs(self._src, progress=self.progress.emit,
                                            should_stop=lambda: self._stop, sheets=self._sheets,
                                            order_file_ids=self._order_file_ids, **self._kwargs)
        self.done.emit(plan, why)


#: 手画图转绘的前一半（读草图，不落文件）：资源页「自动制图」同用这一个（2026-12-09 挪进 `activity/redraw_folder`）
from activity.redraw_folder import RedrawPlanWorker as _RedrawPlanWorker  # noqa: E402


class _SheetIndexWorker(QThread):
    """把一份或几份图纸读成「玻璃清单 + 每张小图 + 图号对照」的 xlsx。不碰任何 Qt 控件。

    2026-09-21 起接受几份一起（加工图 + 编号图放一起，图号对照才对得上）。
    """

    progress = Signal(str)
    done = Signal(str, str)        # (产物路径或空串, 中文说明)
    #: 「停止」只停画编号对照图那一段（2026-10-21 复核：大图那一段要几分钟、原先停不下来）——清单照出，
    #: 所以停的时候不说「这一次不会出文件」（`_on_stop_clicked`）
    keeps_file_on_stop = True

    def __init__(self, path, parent=None) -> None:
        super().__init__(parent)
        self._path = list(path) if isinstance(path, (list, tuple)) else path
        self._stop = False

    def request_stop(self) -> None:
        self._stop = True

    def run(self) -> None:          # pragma: no cover - 线程体，离屏用例直接调 bll
        path, said = _convert_jobs.sheet_index(self._path, progress=self.progress.emit,
                                               should_stop=lambda: self._stop)
        self.done.emit(path, said)


class _TakeoffWorker(QThread):
    """立面图 → 玻璃尺寸统计 xlsx。读图十几二十秒、qwen 再二三十秒，一定在线程里。不碰 Qt 控件。"""

    progress = Signal(str)
    done = Signal(str, str)        # (产物路径或空串, 一句结果)

    def __init__(self, path, parent=None) -> None:
        super().__init__(parent)
        self._path = list(path) if isinstance(path, (list, tuple)) else path
        self._stop = False

    def request_stop(self) -> None:
        self._stop = True

    def run(self) -> None:          # pragma: no cover - 线程体，离屏用例直接调 bll
        path, said = _convert_jobs.takeoff(self._path, progress=self.progress.emit,
                                           should_stop=lambda: self._stop)
        self.done.emit(path, said)


class FormatActivity(PageDragFeedback, PageActivity):
    page_key = "format"
    page_title = "整理"          # 2026-09-24 改版：侧栏上叫「整理」（原「格式」），key 不变
    #: 文件右键「发送到 ▸ 明言AI」交给谁（2026-12-07 第 9 条）：壳层注入 `MainWindow.give_files_to_ai`
    ai_files_handler = None

    def _build(self) -> None:
        #: 别的入口点名交过来的那一单（首页「导出合同」「图纸信息提取」先挑云文件夹再直接进这一页，
        #: 2026-10-07）：(点名那一刻资源页的当前单, 那一单的上下文)。见 `order_context`
        self._pinned_order = None
        self._table_data = None          # 当前的 ScanTable
        #: Excel 逐格读出来的那一张（`_read_sheet_path`）；改一格之后复检按哪条路跑看 `_table_verbatim`
        self._sheet_table = None
        #: 第几次后台读 Excel 料单表（`_read_sheet_path`）：读完时已经不是最近那一次就不摆
        self._sheet_reads = 0
        #: 眼睛的整理小窗借着这几件没有（2026-09-27 #16）。2026-09-28 铁律 12 之后两副面孔的字
        #: 一样（整页上也不写说明了），这个标志只剩「借没借」这一层意思，给壳层与用例看。
        self._compact = False
        self._export_worker: _ExportWorker | None = None
        #: 「按图上的比例」第一下找比例的那条线程（2026-10-21 起另占一个位子：转换排着队时照样能找）
        self._scale_worker: _ScaleWorker | None = None
        #: 转换队列（2026-10-21，`activity/format_queue.py`）：全部任务（排队中 / 在转 / 待补 / 转完了的），
        #: 在转的那一条，下一个编号，正在落进右栏的那一条（`_add_product` 认它记产物归哪一条）
        self._jobs: list = []
        self._running_job = None
        self._job_seq = 0
        self._landing_job = None
        self._source_path = ""
        #: 框里的**全部**文件（2026-09-18 用户「那就改成接受多份转」）。
        #: `_source_path` 仍然是「主文件」= 最后放进来的那一份，图纸 / Excel 料单 /
        #: 转 DXF 这些一次只对一份的事情照旧只看它；只有「提取文字」与
        #: 「转 Excel / PDF / Word」那条内容路会把这一串全部读进去。
        self._source_paths: list[str] = []
        #: 原件路径 → 转正之后那份副本的路径（2026-09-18 用户「pdf 在转换前给用户一个
        #: 自动预览弹窗，让用户确定旋转就行」）。只在 `_run_export` 那一处顶掉原件；
        #: 判档、计数、界面上显示的名字一律仍看原件。
        self._rotated: dict[str, str] = {}
        #: 原件路径 → 只抽了选中那几页的副本（2026-10-21 用户「pdf文档放进文件框的时候可以选择转换的页码」）。
        #: 「确认转换」那一下才抽（`_prepare_pages`），方向确认窗问的是这份副本；转正的副本再盖在它上面（`_effective`）
        self._paged: dict[str, str] = {}
        #: 源文件给人看的名字。云端取回的文件本机叫 <sha256>.xlsx，提示条与核对窗要用库里的原名
        self._source_name = ""
        #: 源文件在 files 表里的 id（从「这一单的文件里选（含云端）」打开的才有；拖进来的本机文件没有）。
        #: 存为本单料单时按它回标 review_status——云端取回的识别件路径是 cache/ 那份，按路径回标必落空
        self._source_file_id: int | None = None
        #: 框里每一份带着 files.id 的文件：路径 → id（2026-09-27 框里的文件能单份拿掉之后加的）。
        #: `_source_file_id` 只记主文件那一份；拿掉一份非主文件后主文件不变、id 不能丢，
        #: 拿掉主文件后新主文件（最后那份）的 id 要从这里找回来——不然只有「重新从
        #: 这一单的文件里选一遍」才拿得回 id，存为本单料单那一步就按路径回标、必落空。
        #: 键按 `_pkey` 归一（框里存的是反斜杠，文件对话框给的是正斜杠）。
        self._file_ids: dict[str, int] = {}
        #: 这份识别件人逐格核对过没有（存的是核对过的那份文件路径）。同一份核对一次，
        #: 接着转第二种格式不再重复弹核对窗
        self._reviewed_for = ""
        #: `open_path` 自己往左框里塞文件那一下，别让框的 changed 再走一遍（会重复识别）
        self._filling_box = False
        #: 离屏测试把它置 False，跳过真正 exec 的模态框（约定同 activity/check_activity.py）
        self._exec_dialogs = True
        self._sheet_worker = None
        #: 后台拿着 pdfium 时落进框、判档挪后的 PDF（`_sniff_guarded` / `_resniff_deferred`）
        self._sniff_deferred: set = set()
        #: 「按图上的比例转 DXF」两步式回显：上一次点「确认转换」摆出来的是哪一份图的哪个比例
        #: （(源路径, mm_per_pt, 图上原文)），同一份、同一个数再点一次才用。只记数不记文件的话，
        #: 换一份写着同样比例的图点一次就出图了，那份图上的比例人一眼都没看过（2026-09-25 P9）。
        #: 记着的时候确认按钮上写「按 1:5 转换」（`_confirm_label`）——按钮上的字就是那句回显
        self._pending_scale = None
        #: 「临时信息」小文本框里有没有字（只在有 ↔ 没有之间变了才重算两个框与确认键，
        #: 不是每敲一个字就重建一遍第二个框，2026-10-05）
        self._notes_present = False
        #: 首页交过来一批文件、直接开跑的那一趟不用临时信息（`_confirm_handed_over`）：
        #: 那一趟框里只能是交过来的那一批，人早先写的字同早先放的文件一样不该混进去
        self._ignore_notes_once = False
        #: 图纸清单 / 立面图统计那一趟没用上临时信息（结果那句后面要说一次，见 `_NOTES_UNUSED`）
        self._sheet_notes_unused = False
        #: AI 收件箱带进临时信息的那一段（2026-10-20，`_carry_inbox`）：放进去的原文（还原样在框里时才非空）、
        #: 它是哪一单的、人动过 / 删过那一段的几单（这几单这一次开着程序不再往里放）、第几趟（只认最后一趟的结果）、
        #: 工艺审核那一句 (哪一单, 那一句)——摆在「当前单」那一行后面
        self._carry_text = ""
        self._carry_oid = None
        self._carry_dropped: set = set()
        self._carry_gen = 0
        self._carry_review: tuple = (None, "")
        #: 这一单审单详情里人定的那几项（2026-12-12，`handoff.parts_for_order`）：(哪一单, 「审单详情里人定的」那一段, 那几项的名字)。
        #: **不放进能改的临时信息框**，转换时接在临时信息最后（`_notes_for_run`）；名字摆在「当前单」那一行后面
        self._decided: tuple = (None, "", ())
        #: 「存进文件夹」那一趟正在跑（2026-11-02 起，`_run_into_folder`；列文件夹那一会儿也算）：跑着时那颗键灰着，同一批不存两回
        self._packing = False
        #: 新建文件夹那一扇预填的客户与交货日期（2026-11-23，`to_folder.new_folder_prefill`）：点「存进文件夹」里
        #: 那两项的那一刻按要存的那几份转出来的单据算好（`_prefill_for_page`），`_ask_new_folder` 弹窗时读
        self._folder_prefill: dict = {}
        #: 「其他」那张空白表是什么单据（2026-11-13 用户：放进格式后自动弹小窗确认、连上相应的 ai 规则）。
        #: 版式 key（contract / order / statement / detail），空串 = 没定（「其他」，只带「都适用」的规则）。
        #: 换一份空白表重新弹窗问；空白表拿掉 / 读不了时回到空串
        self._custom_kind = ""

        layout = QVBoxLayout(self)
        # 左右留白从 24 收到 12（2026-09-16）：页面的最小宽度 = 转换那一页(约 560) + 左右留白，
        # 24 的时候是 610，超过外壳给工作区的下限，一开对话栏三栏就互相压住。
        # 上下不动，看着还是一样的。
        layout.setContentsMargins(12, 20, 12, 20)
        layout.setSpacing(10)
        head = QHBoxLayout()
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        head.addStretch()
        # 当前单常显（2026-09-08）：识别出的料单归哪一单、从哪个文件夹挑文件，都看它。
        # 这一行是**数据**（库里那一单的客户 / 项目 / 订单号），objectName 给提示护栏认
        self._ctx_label = NoteLine("")
        self._ctx_label.setObjectName("formatOrderContext")
        self._ctx_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        head.addWidget(self._ctx_label)
        layout.addLayout(head)

        # 2026-09-28 用户「把读图纠错的整个功能删掉」：原先这里是一个两页签的 QTabWidget
        # （料单转换 / 读图纠错），第二页删掉之后只剩一页，页签容器一并拿掉，
        # 转换那一页直接摆进来。`_convert_page` 是它的句柄（测试量宽度用）。
        self._convert_page = self._build_convert_tab()
        layout.addWidget(self._convert_page, stretch=1)
        wire_button_cursors(self)
        self.setAcceptDrops(True)
        self._sync_context()
        # 按岗位开门关门（2026-11-02）：第一个框、「转换规则」、「存进本单」那两颗
        self._apply_features()

    # ------------------------------------------------------------ 当前单

    def order_context(self) -> dict:
        """这一页认的「当前单」：别处点名交过来的那一单优先，其余照壳层（资源页的当前单）。

        2026-10-07 用户：「导出合同按钮会导去云文件夹选择，选完文件夹会直接进到整理界面而不是先进资源界面」。
        首页挑的那一单不在资源页上「打开」（那会是一个人看不见的当前单，2026-09-28 拿掉过的「悄悄锁定」），
        只钉在这一页上：挑文件、「存进本单」、存为本单料单、标题那一行认的都是它。
        **资源页的当前单一变（进了别的文件夹、出来了），钉住的就作废**——最近一次点名的那一单说了算，
        不会出现「资源页开着 B、这一页还在往 A 里存」。
        """
        shell = PageActivity.order_context(self)
        pin = getattr(self, "_pinned_order", None)
        if pin is not None:
            base, ctx = pin
            if shell.get("order_id") == base:
                return dict(ctx)
            self._pinned_order = None
        return shell

    def _pin_order(self, order_id) -> str:
        """把这一单钉成这一页的当前单。成了返回空串，不成返回原因（钉不上就不钉，照旧认资源页那一单）。"""
        try:
            oid = int(order_id)
        except (TypeError, ValueError):
            return f"没认出是哪一单（编号「{order_id}」不是一个订单编号）。"
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            return f"打不开数据库：{errtext.said(exc)}"
        from bll.auth import limits

        try:
            row = conn.execute("SELECT id, order_no, customer, project_name, status FROM orders"
                               " WHERE id = ?", (oid,)).fetchone()
            # 这个账号看不见那一单（只看收集完全 / 文件夹范围，`bll/auth/limits.py`）：范围那一半要查库，趁连接还开着问
            seen = row is None or limits.can_see(conn, dict(row))
        finally:
            conn.close()
        if row is None:
            return "库里没有这一单。"
        row = dict(row)
        if not seen:
            return limits.hidden_said() + "。"
        base = PageActivity.order_context(self).get("order_id")
        self._pinned_order = (base, {
            "order_id": oid,
            "order_no": str(row.get("order_no") or ""),
            "customer": str(row.get("customer") or ""),
            "project": str(row.get("project_name") or ""),
        })
        self._sync_context()
        return ""

    def _sync_context(self) -> None:
        ctx = self.order_context()
        review_oid, review = getattr(self, "_carry_review", (None, ""))
        # 收件箱工艺审核逐片的结论（数据，2026-10-20）只跟着它那一单摆；怎么写在 `format_text.context_line`（网页版同一份）。
        # 审单详情里人定的那几项（2026-12-12）摆名字，那一段全文进悬停（数据）
        decided_oid, decided_text, decided_names = getattr(self, "_decided", (None, "", ()))
        here = decided_oid is not None and decided_oid == ctx.get("order_id")
        self._ctx_label.setText(_ft.context_line(
            ctx, review if (review and review_oid == ctx.get("order_id")) else "",
            decided_names if here else ()))
        self._ctx_label.set_tip(decided_text if here else "")

    def _order_files(self, which: str) -> tuple[list[dict], str]:
        """当前单名下可转的文件（这一单名下的每一份都列，不按后缀筛）。

        `which`（'scan' / 'any'）留在签名里，这里不按它筛。原先还有一个 'drawing'
        只列 DXF / DWG，给读图纠错页签用，2026-09-28 那一页整个删了。

        返回 (文件行, 为什么列不出来)。**空列表不等于「没有文件」**——2026-09-15 起公司库要登录
        才连（`db.company_db_login_gate`），没登录时 `db.connect()` 抛 DbUnavailable，原先这里
        `except OSError: return []`，上层就对着一张根本没打开的库说「文件夹里还没有文件」。
        用户当天报「转格式读不了文件」，追到底就是这句错话：真因是没登录，OSS 权限根本没问题。
        连不上库的原因必须原样带给用户（铁律 6），所以多回一个中文说明。

        「这一单的每一份」= 资源页这一单的文件夹那份五路并集，再加本系统出的产物（2026-10-04 第五波 W21，
        与核对页那扇窗共用 `activity/order_file_choices`）：原先这里只认 files.order_id——只经任务单挂上
        这一单的 PDF 挑不到，行上还把单据类型的英文码原样印出来（「drawing_sheets　…」）。
        **本系统出的产物照旧列**（`include_outputs=True`，2026-10-04 复核）：这一页自己有「存进本单
        （云文件夹）」，存进来的转格式产物与图纸文字清单在资源页文件夹、Ctrl+K、交付页都不出现，这扇窗
        再不列，换一台机器就没有任何页面挑得回它们——第一版照核对页不列，存完点开就说「文件夹里没有文件」。
        产物行上写的是中文单据类型，与客户来的原件分得开。新的排在前面（与原先一样）。
        """
        ctx = self.order_context()
        oid = ctx.get("order_id")
        if oid is None:
            return [], ""
        from activity.order_file_choices import list_order_files

        rows, why = list_order_files(oid, include_outputs=True)
        rows.reverse()
        return rows, why

    def _choose_order_file(self, which: str) -> None:
        ctx = self.order_context()
        hint = self._hint
        if ctx.get("order_id") is None:
            hint.setText(_NO_CURRENT)
            return
        rows, why = self._order_files(which)
        if why:
            # 库没打开（多半是没登录）——这不是「没有文件」，是「看不到」，两句话不能混
            hint.setText(why)
            return
        if not rows:
            what = {"scan": "图片或扫描件 PDF 料单"}.get(which, "文件")
            hint.setText(f"{_ctx_said(ctx)}的文件夹里没有{what}。")
            return
        dlg = QDialog(self.dialog_parent())
        dlg.setWindowTitle(_ft.ORDER_FILES_TITLE if which == "any" else "从本单文件里选")
        v = QVBoxLayout(dlg)
        # 只摆对象名（是哪一单的文件），不写「认的是库里的记录…」这类说明（2026-09-28 铁律 12）
        head = QLabel(_ctx_said(ctx))
        head.setObjectName("formatPickOrderNo")
        v.addWidget(head)
        lst = QListWidget()
        lst.setObjectName("formatPickList")
        # 能多选（2026-11-28 用户：「整理功能的从云库/本单里选功能需要能多选文件」）：同核对页那扇与网页版那扇，
        # Ctrl 点加减一份、Shift 点连着选一段、Ctrl+A 全选；挑中的几份按列表上的先后一份份取回放进框
        lst.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        from activity.order_file_choices import choice_label

        for r in rows:
            # 与核对页那扇窗同一句（2026-10-04 第五波 W21：原先这里印英文码「drawing_sheets　…」，铁律 6）
            lst.addItem(choice_label(r))
        lst.setCurrentRow(0)
        v.addWidget(lst)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText(_ft.ORDER_FILES_OK)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(_ft.CANCEL)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        v.addWidget(buttons)
        # 一份都没选中（Ctrl 点掉了最后一份）时「用选中的」灰着——点了没反应最糟
        lst.itemSelectionChanged.connect(lambda: ok.setEnabled(bool(lst.selectedIndexes())))
        lst.itemDoubleClicked.connect(lambda _i: dlg.accept())
        from activity.file_fetch import dispose

        # 选中的那几行在收窗之前读出来，读完把窗交给 Qt 收（同核对页那扇，原先每开一次留一扇）
        try:
            accepted = dlg.exec() == QDialog.DialogCode.Accepted
            picked = [rows[i] for i in sorted({ix.row() for ix in lst.selectedIndexes()})] if accepted else []
        finally:
            dispose(dlg)
        if not picked:
            return
        self._fetch_rows(picked, which)

    def _fetch_order_file(self, row: dict, which: str) -> str:
        """把库里这一条文件取回本机（只在云上的要先下载）再放进框。返回中文一句话。

        2026-09-27 #13b：下载跑在 `activity/upload_tasks.UploadTask`（后台线程）上，字节进度交给
        底栏的进度圈——原先 `best_path` 在界面线程上下载，一份大图纸那几秒钟就是「点了没反应」。
        取件口径仍是 `blobs.materialize` 那一处（`files_open.best_path` 只是给它开库的壳），
        这里用任务手上的 conn 直接调它。取回来了才 `open_path`（界面线程）。
        真在线程上跑时立刻返回「正在取回」并写进提示条；`upload_tasks.SYNC` 当场跑完时返回的是
        取回之后那句话。
        """
        from activity import upload_tasks

        hint = self._hint
        from bll.ai.tools import name_of   # 文件名的取法只此一份（2026-10-04 第五波 W21）

        row = dict(row)
        name = str(row.get("name") or name_of(row) or "")
        fid = int(row["id"]) if row.get("id") is not None else None

        def job(conn, report):
            from bll.store import blobs

            if fid is None:
                # 同 files_open.local_path_for：没带编号的行回不了库，如实说、不看本机
                return "", "这条记录没有带库里的编号，没法按云端取件。", False
            fn = blobs.materialize                 # 调用那一刻才取，用例 monkeypatch 得进来
            path, note = fn(conn, row, **upload_tasks.progress_kwargs(fn, report, name))
            return str(path or ""), str(note or ""), bool(path)

        outcome: list = []

        def on_done(path, note, _ok):
            if not path:                           # 没跑成时 path 是 []（run_task 的口径）
                said = note or "这份文件已经不在了。"
                hint.setText(said)                 # 「正在取回」换成取不回的原因
            else:
                # 云端取回的文件本机叫哈希名，把库里登记的原名带给框与提示条。
                # 提示条由 `open_path` 那一路自己写（每一支都写，`_say_result`）：取回之后那句
                # 「正在取回」就被换掉了；转不了时它留着的是 `_note_blocked` 写的原因——
                # 这里再拿「已收进」盖一遍，按钮灰着就一个字都没说（2026-09-28 复核）
                said = str(self.open_path(path, name=name, file_id=fid) or "")
            outcome.append(said)

        upload_tasks.run_task(self, job, label="正在取回文件", on_done=on_done)
        if outcome:                                # 当场跑完了（SYNC）
            return outcome[0]
        said = f"正在取回「{name}」……"
        hint.setText(said)
        return said

    # ------------------------------------------------------------ 拖放

    def take_library_files(self, rows) -> str:
        """库里的这几份文件（资源页文件列表拖过来的、或右键「放进整理」交过来的，2026-10-07）：
        逐份按编号取回（只在云上的先下载，走 `_fetch_order_file` 那一条）再放进「要转的文件」框。
        行是 {id, name}；没带编号的不收（回不了库，不猜）。返回中文一句话。"""
        picked = []
        for r in rows or ():
            if not isinstance(r, dict) or r.get("id") is None:
                continue
            try:
                picked.append({"id": int(r["id"]), "name": str(r.get("name") or "")})
            except (TypeError, ValueError):
                continue
        if not picked:
            said = "交过来的文件没有库里的编号，没有放进框里。"
            self._hint.setText(said)
            return said
        return self._fetch_rows(picked, "any")

    def _fetch_rows(self, rows: list[dict], which: str) -> str:
        """库里的几份文件逐份取回（`_fetch_order_file`）放进「要转的文件」框；几份时提示条说一共几份在取。
        「从云库/本单里选」挑中的几份与资源页交过来的几份都走这里。返回中文一句话。"""
        said = ""
        for row in rows:
            said = self._fetch_order_file(row, which)
        if len(rows) > 1:
            from activity import upload_tasks

            if not upload_tasks.SYNC:
                said = f"正在取回 {len(rows)} 份文件……"
                self._hint.setText(said)
        return said

    def on_library_files_dropped(self, rows: list[dict]) -> None:
        """资源页的文件拖到这一页上（没落在框上）：同落在框上。"""
        self.take_library_files(rows)

    def paste_files(self, rows: list[dict], paths: list[str]) -> str:
        """Ctrl+V 收文件（2026-10-13，口径在 `ui/widgets/paste_files`）：同拖进「要转的文件」框——
        资源页复制的库里的文件按编号取回，从资源管理器复制的本机文件直接放进去。指针停在「其他」那张
        空白表的框上时，本机文件放进那个框（同拖到那个框上）。返回中文一句话。"""
        if paths and not rows and self._tpl_box.isVisible() and self._tpl_box.underMouse():
            _added, said = self._tpl_box.add_paths(paths)
            return said
        if rows:
            return self.take_library_files(rows)
        return self.open_paths(paths) if paths else ""

    def _paste_into_source(self, rows: list[dict], paths: list[str], image=None) -> str:
        """「要转的文件」框右键「粘贴」：库里的文件按编号取回，本机文件直接放，只有一张截图时存成 PNG 再放。"""
        if rows:
            return self.take_library_files(rows)
        if paths:
            return self.open_paths(paths)
        return self.paste_image(image) if image is not None else ""

    def paste_image(self, image) -> str:
        """Ctrl+V 时剪贴板上只有一张图（截图，2026-10-21，口径在 `ui/widgets/paste_files`）：存成一份 PNG，
        同粘贴一份本机图片文件放进「要转的文件」框。「当版式的空白表」那个框只收 xlsx，图片不放进那里。"""
        from ui.widgets.paste_files import save_image

        path, why = save_image(image)
        if not path:
            self._hint.setText(why)
            return why
        return self.open_paths([path])

    # 拖放事件一族（含高亮）在 PageDragFeedback 里
    def on_files_dropped(self, paths: list[str]) -> None:
        """拖到页面空白处 = 拖进那个框，**几份就收几份**。

        2026-09-18 之前这里写的是 `open_path(paths[0])`：一声不吭丢掉其余的，而且取的是
        **第一份**——而拖到框上走的是另一条路，它会如实说「一次只转一份，用最后那份」。
        同一个动作两种结果、其中一条还不说话，是这仓库反复记的那类毛病。
        """
        self.open_paths(paths)

    def open_paths(self, paths: list[str]) -> str:
        """一次收几份进框（拖进来、或者从文件对话框里多选）。返回中文说明。

        逐份塞进框、只在最后跑一次路由（`_accept_source`）——每塞一份就判一次档，
        一份 PDF 就白判好几次；而框里已有的那几份也没必要重判。
        """
        paths = [p for p in paths if p]
        if not paths:
            return "没有可收的文件。"
        if len(paths) == 1:
            return self.open_path(paths[0])
        self._filling_box = True
        try:
            _added, box_said = self._src_box.add_paths(paths)
        finally:
            self._filling_box = False
        if not self._src_box.paths():
            self._say_result(box_said)
            return box_said
        self._accept_source(self._src_box.paths()[-1])
        n = len(self._source_paths)
        # 只说结果（2026-09-28 铁律 12）。框里有几份、每一份是什么，框自己那几行写着
        # （`_show_source`：「N 份文件」+ 逐份一行）；里面有压缩包时接上「解开了几份」那一句（2026-11-18）
        said = f"收进 {n} 份文件。" + (self._src_box.last_note + "。" if self._src_box.last_note else "")
        self._say_result(said)
        return said

    def open_path(self, path: str, name: str = "", file_id: int | None = None) -> str:
        """页面级入口（拖到页面上、菜单里选、别的页转过来）：把这一份放进左边那个框。

        放进框 → 框发 changed → `_accept_source` 按后缀分流。这里自己先把路由跑一遍
        并返回中文说明，是因为调用方要那句话；`_filling_box` 挡住框的信号，免得跑两遍。
        `name` 是这份文件给人看的名字：从云端取回的文件本机叫 <sha256>.xlsx（内容寻址），
        「从这一单的文件里选」会把库里登记的原名带过来；拖进来的本机文件不用传。
        """
        self._filling_box = True
        try:
            _added, box_said = self._src_box.add_paths([path], names={path: name} if name else None)
        finally:
            self._filling_box = False
        in_box = self._src_box.paths()
        if in_box and not any(self._pkey(p) == self._pkey(path) for p in in_box):
            # 压缩包（2026-11-18）：框里放的是里面的文件，最后那份当主文件；那句话说解开了几份
            self._accept_source(in_box[-1], self._src_box.display_name(in_box[-1]), self._file_id_of(in_box[-1]))
            self._say_result(box_said)
            return box_said
        if file_id is not None:
            self._file_ids[self._pkey(path)] = int(file_id)
        return self._accept_source(path, name, file_id)

    @staticmethod
    def _pkey(path: str) -> str:
        """路径当字典键 / 比是不是同一份时的归一写法（同 `apply_params` 里那条：正反斜杠、大小写）。"""
        return str(Path(str(path))).lower()

    def _file_id_of(self, path: str) -> int | None:
        return self._file_ids.get(self._pkey(path))

    def _prune_to(self, paths: list[str]) -> None:
        """框里还剩这几份：转正副本与 files.id 里不再在框里的那几条一起去掉。"""
        keep = {self._pkey(p) for p in paths}
        self._rotated = {k: v for k, v in self._rotated.items() if self._pkey(k) in keep}
        self._paged = {k: v for k, v in self._paged.items() if self._pkey(k) in keep}
        self._file_ids = {k: v for k, v in self._file_ids.items() if k in keep}

    def _accept_source(self, path: str, name: str = "", file_id: int | None = None) -> str:
        """**按内容**分流：只有真扫描件才进料单识别。返回中文说明。

        2026-09-16 用户「不要让后缀影响功能，就算我没放『料单』的后缀，也要可以正常转格式」。
        在此之前这里按后缀判，`.pdf` 在 `_SCAN_SUFFIXES` 里，于是**任何 PDF 一落进框就被自动
        送去打视觉模型**（玻璃料单专用提示词、只看第 1 页），文字版 PDF 的文字层整个被绕过，
        用户等一分钟拿到一句「照片太糊、太斜或者根本不是料单」——他报的「pdf 表格转 excel
        没法识别文字」就是这句话。`bll/dwg/pdf_classify.py` 的文件头 2026-09-14 就点名过这条。
        现在一律走 `bll/formats/sniff.sniff`（PDF 走 pdfium，0.01~0.06 秒）。

        **认不出的格式也照样收**（2026-09-14 定的口径，这次保留）：摆进框里让人看见文件名，
        再由提示条说清为什么转不了，比当场拒收有用——在此之前这一页直接不收，
        人连文件名都看不到。
        """
        self._source_name = name or self._src_box.display_name(path)
        self._source_file_id = file_id          # 拖进来的本机文件走这里时是 None
        # 框里可能不止这一份：内容那条路要读全部，别的路只认这一份（见 `_source_paths`）
        self._source_paths = list(self._src_box.paths()) or [path]
        self._sniff = self._sniff_guarded(path)
        shown = self._source_name
        if self._sniff.kind == "drawing":
            self._source_path = path
            self._table_data = None
            self._reviewed_for = ""
            # 这一行是 2026-09-14 补的：在此之前图纸分支**从不设 `_source_path`**
            # （全文件只有识别那两条设过），而中间那棵树第一句就是 `src = self._source_path`
            # ——于是拖一份 DWG 进来，整棵树恒灰、每一条的理由都是「先选一份文件」。
            # 以前没人发现，是因为在此之前没有任何一条转换是吃图纸的。
            self._show_source(path)
            # 2026-09-28 起落框不再在后台先读一遍图（那是给读图纠错页签用的，整个删了）：
            # 转 Excel / PDF / 图片 / DXF 各自经 `bll/dwg/service` 转换并读图（有缓存）。
            # 这句只说结果，不接「选哪一条、到哪一页」（2026-09-28 用户「提示全部删掉」）。
            said = f"{shown} 是{self._sniff.zh}，已收进「要转的文件」那个框。"
            self._say_result(said)
            self._offer_oda_install(path)
            return said
        kind = self._sniff.kind
        if kind in ("sheet", "csv"):
            # Excel / CSV 是逐格读出来的，落框就读（2026-12-15 起在后台：没记过的客户表头问一次模型认列）
            return self._read_sheet_path(path, shown)
        self._source_path = path
        self._table_data = None
        self._reviewed_for = ""
        self._photo.clear()
        self._grid.setRowCount(0)
        got = self._sniff
        if got.kind == "image":
            pix = QPixmap(str(path))
            if not pix.isNull():
                self._photo.set_pixmap(pix)
        self._show_source(path)
        if got.kind in ("pdf_scan", "pdf_scan_marked", "image") and self._load_scan_draft(path):
            # 导入时识别过、存了草稿（2026-11-21）：逐格核对表直接摆出来，`_ensure_reviewed` 照旧弹核对窗
            said = f"{shown}：{self._table_data.note}"
            self._say_result(said)
            return said
        from bll.formats.content import READABLE_KINDS

        if kind == "archive":
            # 解不开的压缩包（解得开的放进框时已经换成了里面的文件，2026-11-18）：说为什么解不开
            from bll import archive
            from bll.formats.planner import ARCHIVE_NOT_OPENED

            why = archive.unpack(path).error
            said = f"压缩包「{shown}」{why}" if why else ARCHIVE_NOT_OPENED.format(name=shown)
            self._hint.setText(said)
            return said
        if kind not in READABLE_KINDS:
            said = f"{shown}：{(self._sniff.why or '这种文件这一页还不会读').rstrip('。')}。"
            self._hint.setText(said)
            return said
        # **落框只收下，不自动开工**（2026-09-16 用户反复在说的那件事）。
        # 在此之前图片与扫描件一落框就被送去打一次「玻璃料单」视觉识别：实测 196 秒，
        # 对一份扫描合同还注定认不出；这期间「提取文字」被拦着，识别完闸门又没重算，
        # 按钮索性永远灰着——用户报的「pdf 没法提取文字，我怀疑图片也不能」就是它。
        # 后来改成中栏一颗「按料单识别」点了才认；2026-10-26 用户「整理界面的『按料单识别』按键和功能都删掉弃用」，
        # 那颗键与识别那条路整个删了（扫描件、图片转 Excel / PDF / Word 照旧走 qwen 整理那条路）。
        # 这句只说结果（2026-09-28 铁律 12）：原先后面接着「在「转成什么格式」里选…点确认」一类下一步，删了。
        said = f"{shown} 是{self._sniff.zh}，已收进「要转的文件」那个框。"
        self._say_result(said)
        return said

    #: 这一回程序里已经问过「要不要下载安装 ODA 转换器」（一回只问一次，别每放一份 DWG 都问）
    _oda_offered = False

    def _offer_oda_install(self, path: str) -> bool:
        """放进来的是 DWG、本机又没有 CAD 转换器：问一句要不要现在从 ODA 官网下载安装（2026-10-12 用户「不要让用户
        自己下了」；不随包发的原因见 `bll/dwg/oda_install.py` 文件头）。点了就去设置页「CAD 通道」开始装。
        DXF 不用转换器、Windows 10 以前的系统官网没有能用的版本、这一回问过了，都不问。返回问了没有。"""
        if FormatActivity._oda_offered or not self._exec_dialogs:
            return False
        try:
            with open(str(path), "rb") as fh:
                if not fh.read(4).startswith(b"AC1"):          # DWG 的头四个字节是 AC1x
                    return False
        except OSError:
            return False
        from bll.dwg import oda_install
        from bll.dwg.service import channel_status

        if not oda_install.supported()[0] or channel_status().get("ok"):
            return False
        FormatActivity._oda_offered = True
        if self._ask_oda_install():
            self.go("settings", {"focus": "cad", "install_oda": True})
        return True

    def _ask_oda_install(self) -> bool:
        from ui.widgets.confirm_dialog import ConfirmDialog

        dlg = ConfirmDialog(self.dialog_parent(), "下载安装转换器",
                            "本机没有 CAD 转换器，读不了 DWG。现在从 ODA 官网下载安装？",
                            confirm_text="下载安装", cancel_text="取消")
        try:
            return int(dlg.exec()) == 1
        finally:
            dlg.deleteLater()

    def _say_result(self, said: str) -> None:
        """放文件这一下的结果写上提示条——**除非**现在选的格式对它转不了。

        转不了时 `_show_source` → `_sync_convert_choices` 已经把那句为什么写在提示条上了
        （`_note_blocked`），那才是人接着要知道的：拿「已收进」盖掉它，按钮灰着就一个字都没说。
        """
        shown = getattr(self, "_blocked_shown", "")
        if shown and self._hint.text() == shown:
            return
        self._hint.setText(said)

    # ------------------------------------------------------------ 转换那一页（原「料单转换」页签）

    def _build_convert_tab(self) -> QWidget:
        """三个框：左边放文件、中间确认 + 选格式、右边是转出来的文件（2026-09-15 用户重做）。

        用户原话：「我格式里面的转格式功能长得太复杂了，我们根本不需要预览，也不需要三个栏，
        就左边栏里放进去文件，中间有个确认按钮，下面有栏位选择转化格式，右边栏里出现了文件的
        转化完的文件名字，让这个文件可以直接从框里拖出去或者存进选中的云文件夹。」

        砍掉的是 09-14 那版的**预览与逐格核对表**（原图 + 表格常年占着左半个页面）、
        以及中间那棵四组可展开的树。
        """
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(8)

        # 提示条先建——下面几个框的右键菜单、栏位联动都会往它写字。
        # **闲着时是空的**（2026-09-28 铁律 12）：只写刚做的那一下成没成、正在做到哪、做不成的原因。
        # 结果里要提到某个框时说框的名字，不说它在左边还是中间（2026-09-23）：
        # 眼睛那个小浮层是把这三个框竖着摆的（见 `compact_parts`）。
        self._hint = QLabel("")
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)

        row = QHBoxLayout()
        row.setSpacing(12)
        # 三个框各留一个引用：眼睛那个小浮层要把它们**借走**竖着摆
        # （见 ui/widgets/eye_dock.py 与本类的 `compact_parts`）。同一个对象搬家，
        # 不是新建一份——新建就会有两份状态，而这一页的状态（框里放了什么、
        # 识别出的表、能选哪几种格式）正是整条链的判据。
        self._src_box_w = self._build_source_box()
        self._convert_box_w = self._build_convert_box()
        self._product_box_w = self._build_product_box()
        row.addWidget(self._src_box_w, 4)
        row.addWidget(self._convert_box_w, 3)
        row.addWidget(self._product_box_w, 4)
        v.addLayout(row, stretch=1)

        #: 转圈：识别 / 图纸清单跑着的时候在提示条左边转（2026-09-15 用户「加载的时候要有转圈的动画」）
        self._busy = BusyHintRow(self._hint)
        busy_row = QHBoxLayout()
        busy_row.setContentsMargins(0, 0, 0, 0)
        busy_row.addWidget(self._busy, stretch=1)
        # 「停止」：2026-09-16 补。打一次模型要几十秒到几分钟，之前**中途停不掉**
        # （llm_client 早就支持 should_stop，两个调用点一个都没传），人只能干等。
        # 停下来不写半截文件（半截产物比没有产物糟）——这句只在按下之后的结果里说。
        self._stop_btn = QPushButton("停止")
        set_btn_role(self._stop_btn, "ghost")
        self._stop_btn.clicked.connect(self._on_stop_clicked)
        self._stop_btn.hide()
        busy_row.addWidget(self._stop_btn)
        v.addLayout(busy_row)

        # 逐格核对那套（原图 + 表格）挪进一个平时不显示的窗口，见 _ensure_review_dialog。
        # 识别出来的数字**永远要人逐格看过才能落地**，这条没松；松的只是「它是不是一直摆在页面上」。
        self._ensure_review_dialog()
        # **建页时不摆第二个框**（2026-10-04 卡顿排查 F8-2）：原先这里当场 `_sync_convert_choices()`，
        # 而「转 Excel」下面那几种版式要用 openpyxl 打开 6 份模板读表头——每次启动多 0.25 秒 CPU、
        # 27MB 内存、近 300 个模块（numpy / PIL / lxml 跟着进来），哪怕这一页一次都不打开。
        # 改成第一次真要用时才摆（`_ensure_choices`：这一页第一次露出来、眼睛小窗来借、
        # 放进文件、换目标）。在那之前框空着，确认键灰着（框里也确实什么都没有）。
        self._choices_ready = False
        self._confirm_btn.setEnabled(False)
        self._layout_combo.hide()
        self._option_label.hide()
        return page

    def _ensure_choices(self) -> None:
        """第二个框与确认键第一次真要用时才摆（见 `_build_convert_tab` 末尾那条）。

        之后每次刷新照旧走 `_sync_convert_choices`（它自己把 `_choices_ready` 置上），
        这里只补「还一次都没摆过」那一下，所以人选过的那条（`_option_wanted`）不受影响。
        """
        if getattr(self, "_choices_ready", True):
            return
        self._sync_convert_choices()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        super().showEvent(event)
        self._ensure_choices()
        self._check_company_data()

    def compact_parts(self) -> dict:
        """眼睛那个小浮层要借走的那几件，按它从上到下摆的顺序（2026-09-23）。

        用户要的小页面是「一个放文件的框 + 下面转成什么格式的选择框 + 选中格式后的额外框
        + 转换规则按键」——正好就是这一页左边那个框加中间那一栏，竖着摆。
        所以**把这几件借给它，不是照着再写一份**：`_options_for` / `_convert_blocked` /
        `_on_confirm` 这三段判据加起来三百行、读六样页面状态，抄一份就会出现
        「同一份文件，大页面零模型摆表、小页面花几十秒叫 qwen」这种两个答案（铁律 1）。

        借出去期间这一页上就少了这三栏，所以壳层**必须在有人要来这一页之前还回去**
        （`MainWindow._return_dock_for`）。`foot` 那两件（提示条带转圈、停止键）不能省：
        转出来什么、进行到哪、为什么转不了，都写在提示条上。
        借走之后小窗调 `set_compact_chrome(True)`，还回来之前调 `set_compact_chrome(False)`。
        借走之前先把第二个框摆好（`_ensure_choices`）：这一页可能一次都没露出来过。
        """
        self._ensure_choices()
        return {
            "body": [self._src_box_w, self._convert_box_w, self._product_box_w],
            "foot": [self._busy, self._stop_btn],
        }

    def set_compact_chrome(self, on: bool) -> None:
        """眼睛的整理小窗借走这几件之后开、还回去之前关（2026-09-27 用户拍板 #16）。

        #16 那时的做法是小窗里把说明文字收掉、整页上留着（框里那句「把文件拖到这里…」、
        提示条上的闲话、确认按钮的每种转法说明）。2026-09-28 铁律 12 之后整页上也一句不写了，
        两副面孔的字已经一样，所以这里只记「借没借」（`_compact`）。入口留着是因为壳层
        （`ui/widgets/eye_dock.py`）借还时调它。同一个值调两次是空操作。
        """
        self._compact = bool(on)

    def _refresh_confirm_state(self, target: str) -> str:
        """算一遍「现在能不能转、为什么不能」，写进确认按钮（能不能点、按钮上的字）。返回那句为什么，空串 = 能转。

        **灰着的按钮不带悬停说明**（2026-09-28 铁律 12：灰着就是灰着）。为什么转不了，
        在放文件、换格式那一下写进提示条（`_sync_convert_choices` → `_note_blocked`）——
        那是那一下操作的结果，框空着、什么都没动时提示条是空的。
        """
        why = self._convert_blocked(target) if target else "没选要转的格式。"
        self._confirm_btn.setEnabled(not why)
        self._confirm_btn.setText(self._confirm_label(target))
        return why

    def _confirm_label(self, target: str) -> str:
        """确认按钮上写什么：「按图上的比例」回显过一次、下一次点就按它转时写「按 1:5 转换」，
        别的时候都是「确认转换」（铁律 12 特例一：机制非说不可时，话写在按钮名上）。

        回显记着的不是现在这一份图、这一种做法时，那次回显**作废**——不然按钮上写着
        「确认转换」，点下去却按上一次看过的比例出了图，人没在按钮上看见过那个比例（铁律 2）。
        """
        pend = self._pending_scale
        if pend and not (target == "dxf" and self._current_option() == "pdf_scaled"
                         and pend[0] == self._source_path):
            self._pending_scale = pend = None
        return f"按 {pend[2]} 转换" if pend else "确认转换"

    # ---- 左：要转的文件 ----

    def _build_source_box(self) -> QWidget:
        """一个拖放框，可以装几份。

        复用核对页那个 `CheckDropBox`（同一种交互：拖进来、点一下弹菜单）。
        **2026-09-18 之前这里是 `single=True`**：转格式整条链只认一份源文件，框里摆两份
        却只转一份，界面说的和实际做的不一样。用户那天问「现在是否不支持多个文件转成
        一个文件」，答「不支持」，他说「那就改成接受多份转」——于是整条链（`read_contents`
        → qwen → 渲染）都收多份，这个框跟着放开。
        一次只对一份的那几种转换（图纸、料单识别、转 DXF）仍然只认**最后放进来的那一份**，
        并且在框里放着好几份时会**明说**，不静默挑一份就转（`_convert_blocked`）。
        """
        from ui.widgets.check_drop_box import CheckDropBox

        # 空框只摆名字与虚线框（2026-09-28 铁律 12）：原先框里那句「把要转格式的文件拖到这里…」
        # 与挂在悬停里的那段用途说明（`_PURPOSE_TEXT`）一起删了，不传 `empty_hint`。
        # `notes=`：框底下那个「临时信息」小文本框（2026-10-05，见 `_notes_text`）——长在框里，
        # 眼睛的整理小窗借这个框时它跟着走
        # PDF 能选页（2026-10-21）；Excel 选工作表是每个文件框都有的
        self._src_box = CheckDropBox("要转的文件", notes=_NOTES_NAME, pick_pages=True)
        # 框的通用下限 260（核对页那几个并排的框靠它）在这一页放到 210（2026-10-15 发 1.0 前在 PySide2 上量的）：
        # Qt5 上三栏最小宽 260 + 146 + 188 加间距是 632，比外壳给工作区的下限 600 宽，Win7 上 1280 宽一开对话栏
        # 第 1 栏就压住第 2 栏（0.6.13 起每次发版都记成已知、一直没治；放到 220 还差 4 像素，页面外面还有一圈边距）。
        # 框里的文件名本来就从中间省略，窄 50 不碍事
        from bll.widgets.theme import T

        self._src_box.setMinimumWidth(T.px(210))
        mark_anchor(self._src_box, "source")        # 新手引导的锚（config/prompt_tour.md `page:format`）
        self._src_box.changed.connect(self._on_source_box_changed)
        # 资源页文件列表拖来的库里的文件：按编号取回再放进来（2026-10-07）
        self._src_box.library_handler = self.take_library_files
        self._src_box.clicked.connect(self._show_source_menu)
        # 右键「粘贴」（2026-11-24 用户「在所有可以放文件的框里加上黏贴功能」）：同左键菜单里那一项、同 Ctrl+V
        self._src_box.paste_handler = self._paste_into_source
        self._src_box.notes_changed.connect(self._on_notes_changed)
        self._src_box.picks_changed.connect(self._on_source_picks_changed)
        # 粘到小框上的图片没存下来（2026-10-21）：原因写上提示条
        self._src_box.paste_failed.connect(lambda why: self._hint.setText(why))
        # 右键框里一份文件「另存为…」那一句结果（2026-10-26）
        self._src_box.notice.connect(lambda said: self._hint.setText(said))
        # 右键一行「预览」「发送到」、双击一行在应用里预览（2026-12-07 第 9 条：「整理需要有文件预览」）
        self._src_box.preview_handler = self._preview_file
        self._src_box.send_handler = self._send_entries
        return self._src_box

    # ---- 预览、发送到（2026-12-07 第 9 条：文件在应用里来回转） ----

    def _preview_file(self, path: str, name: str = "") -> str:
        """在应用里预览一份本机文件（`activity/file_preview`：PDF / 图片照原样、Excel 只读表格、Word 与文字看字，
        CAD 与认不出的交给电脑上的程序）。返回中文一句话（也写进提示条）。"""
        from activity.file_preview import show_preview

        said = show_preview(self.dialog_parent(), str(path), name=name or Path(str(path)).name,
                            exec_=self._exec_dialogs)
        if said:
            self._hint.setText(said)
        return said

    def _send_entries(self, paths, *, products: bool = False) -> list:
        """「发送到」那几项：核对框 1 / 核对框 2、明言AI、云文件夹…（写法同 `activity.save_as.add_entries`）。
        岗位用不了核对 / 明言AI 的那一项根本不摆；「云文件夹…」要用得了「存进文件夹」那一套（同「存进文件夹」那颗键）。
        `products=True`：打在「转出来的文件」上（存进云文件夹时当转出来的单据登记，不当框里的原件导入）。"""
        from bll.auth import features
        from bll.widgets import folder_text

        paths = [str(p) for p in paths or () if p]
        names = dict(folder_text.SEND_TARGETS)
        out: list = []
        if features.allowed("check"):
            out.append((names["check1"], bool(paths), lambda: self.send_to_check(paths, 1)))
            out.append((names["check2"], bool(paths), lambda: self.send_to_check(paths, 2)))
        if features.allowed("chat"):
            out.append((names["chat"], bool(paths), lambda: self.send_to_ai(paths)))
        out.append((_ft.SEND_FOLDER, bool(paths) and not self._packing,
                    lambda: self.send_to_folder(paths, products=products)))
        return out

    def _send_name(self, path: str) -> str:
        """这一份交出去时叫什么：框里的照框里摆的原名（云端取回的缓存本机叫哈希名），别的照文件名。"""
        if any(self._pkey(p) == self._pkey(path) for p in self._src_box.paths()):
            return self._src_box.display_name(path)
        return Path(path).name

    def send_to_check(self, paths, box: int = 1) -> str:
        """「发送到 ▸ 核对框 N」：这几份原样放进核对页第 N 个框（本机文件，核对页按它自己的规矩自动核）。"""
        paths = [str(p) for p in paths or () if p and Path(str(p)).is_file()]
        if not paths:
            said = "文件不在了，没有放进核对框。"
            self._hint.setText(said)
            return said
        said = self.go("check", {"paths": paths, "names": {p: self._send_name(p) for p in paths}, "box": int(box)})
        return said or _ft.sent_to(f"核对框 {int(box)}", len(paths))

    def send_to_ai(self, paths) -> str:
        """「发送到 ▸ 明言AI」：库里有编号的按编号交（不再登记一遍），本机文件交给对话出卡片。打开 AI 栏归壳层。"""
        rows, local = [], []
        for p in paths or ():
            fid = self._file_id_of(str(p))
            if fid is not None:
                rows.append({"id": int(fid), "name": self._send_name(str(p))})
            elif Path(str(p)).is_file():
                local.append(str(p))
        handler = self.ai_files_handler
        if not callable(handler):
            said = "这里打不开明言AI，没有交过去。"
            self._hint.setText(said)
            return said
        if not rows and not local:
            said = "文件不在了，没有交给明言AI。"
            self._hint.setText(said)
            return said
        said = str(handler(rows, local) or "")
        if said:
            self._hint.setText(said)
        return said

    def send_to_folder(self, paths, *, products: bool = False) -> str:
        """「发送到 ▸ 云文件夹…」：挑一单，只把这几份存进去（页面上别的文件不动）。框里的照「存进文件夹」那一套导入 /
        归过来，转出来的按各自的单据类型登记并上云（`to_folder.put_all_into_folder`）。返回中文一句话。"""
        if self._packing:
            said = _ft.SAVE_BUSY
            self._hint.setText(said)
            return said
        want = {self._pkey(str(p)) for p in paths or () if p}
        if not want:
            said = _ft.SAVE_NOTHING
            self._hint.setText(said)
            return said
        self._folder_prefill = {}

        def store(*, order_id: int | None = None, new_order: dict | None = None) -> str:
            return self._store_these(want, products=products, order_id=order_id, new_order=new_order)

        return self._list_folders(store, how="existing")

    def _store_these(self, want: set, *, products: bool, order_id=None, new_order=None) -> str:
        from bll.formats.to_folder import Made

        if products:
            files = []
            made = [Made(path=str(r.get("src_path")), doc_kind=str(r.get("doc_kind") or "export"),
                         name=Path(str(r.get("src_path"))).name, was=list(r.get("was") or ()))
                    for r in self._product_rows if self._pkey(str(r.get("src_path") or "")) in want]
        else:
            files = [f for f in self._box_files() if self._pkey(f.path) in want]
            made = []
        if not files and not made:
            said = _ft.SAVE_NOTHING
            self._hint.setText(said)
            return said
        sheets = {k: v for k, v in dict(self._src_box.sheet_picks()).items() if self._pkey(k) in want}

        def work(conn, report):
            from bll.formats import to_folder

            fn = to_folder.put_all_into_folder
            return fn(conn, files, made, order_id=order_id, new_order=new_order, sheets=sheets, progress=report)

        return self._run_into_folder(work, label=_ft.SAVE_VERB, started=_ft.save_started(len(files) + len(made)))

    # ---- 「临时信息」：框底下那个小文本框（2026-10-05） ----
    #
    # 用户原话：「整理功能里面的文件筐里面需要有一个小文本框可以写一些临时得到的信息，而不是非得
    # 写进文件再上传文件」。拍板：当成多一份来源；只有这段字、一份文件都没有也能转（要模型整理的那几条）；
    # 字一直留在框里，只有人自己删；不存库、不存盘、不上传。
    # 哪几条用得上它：转 Excel（不指定 / 厂里的版式 / 其他）、转 PDF / Word（不指定 / 明细）、
    # 提取文字的三条 qwen 整理——这些都走 `read_contents(..., notes=…)`，它是最后一份。
    # 用不上的：转 DXF、转图片、图纸清单与立面图统计、图纸画成 PDF / 图片、拿核对过的料单表摆表、
    # 原样纯文字（零模型抽文件里的电子文字；人写的字本来就是字，抽一遍什么都不多，混进去产物上
    # 「从文件里直接抽出来的」那句就成了假话）。只有临时信息时这几条拦下、说一句原因；
    # 有文件时照常只转文件，结果那句后面接一次 `_NOTES_UNUSED`。

    def _notes_text(self) -> str:
        """框底下那段临时信息（剥掉首尾空白；空串 = 没写）。"""
        box = getattr(self, "_src_box", None)
        return box.notes_text().strip() if box is not None else ""

    def box_file_names(self) -> list[str]:
        """「要转的文件」框里几份文件的名字（只有名字，不带路径；给壳层拼环境快照，`MainWindow.agent_env`，2026-11-08）。"""
        from pathlib import Path

        return [Path(p).name for p in self._all_sources() if p]

    def notes_present(self) -> bool:
        """「临时信息」框里写了字没有（同上，只给环境快照）。"""
        return bool(self._notes_text())

    def env_screen(self) -> dict:
        """明言AI 看这一页（2026-12-12 用户第 8 条，`activity/env_screen.py`）：转成什么、版式、框里的文件与临时信息、
        转出来的文件、队列里在转 / 待补的那几条、提示条。读的是页面自己记着的（借给眼睛小窗时照样读得到），不连库。"""
        from activity import env_screen as es

        names = self.box_file_names()
        shown = "、".join(names[:8]) + (f" 等 {len(names)} 份" if len(names) > 8 else "")
        notes = self._notes_text()
        products = es.rows(self._products, 40) if getattr(self, "_products", None) is not None else []
        jobs = [j for j in (getattr(self, "_jobs", None) or []) if j.is_open()]
        option = es.text_of(self._layout_combo) if getattr(self, "_option_shown", False) else ""
        lines = [es.labelled("转成什么格式", es.text_of(self._fmt_combo)), es.labelled("版式", option),
                 es.labelled("要转的文件", shown), es.labelled("临时信息", es.flat(notes, 80)),
                 es.labelled("转出来的文件", (f"{len(products)} 份：" + "；".join(products[:3])) if products else ""),
                 es.labelled("队列", "；".join(f"{j.name}（{j.state_text()}）" for j in jobs[:3])),
                 es.labelled("提示条", es.text_of(self._hint))]
        detail = [x for x in lines if x]
        if notes:
            detail.append("临时信息全文：" + notes[:1500])
        if products:
            detail += ["转出来的文件（新的在前）："] + ["  " + x for x in products]
        if jobs:
            detail += ["队列："] + [f"  {j.name}（{j.state_text()}）" for j in jobs]
        return es.pack(lines, detail)

    def _notes_for_run(self) -> str:
        """这一趟转换能用的临时信息：首页交接直接开跑的那一趟不用（`_confirm_handed_over`）。
        审单详情里人定的那一段（2026-12-12，不在框里）接在最后（`_decided_for_run`）。"""
        if getattr(self, "_ignore_notes_once", False):
            return ""
        return "\n".join(x for x in (self._notes_text(), self._decided_for_run()) if x)

    def _decided_for_run(self) -> str:
        """「审单详情里人定的」那一段（`handoff.parts_for_order`）：是眼前这一单的、框里放着文件时才用——
        只有它一段、一份文件都没有时没有谁跟它打架，也不该替人起一趟转换。"""
        oid, text, _names = getattr(self, "_decided", (None, "", ()))
        if not text or oid is None or oid != self.order_context().get("order_id"):
            return ""
        return text if self._all_sources() else ""

    def _own_notes(self) -> str:
        """临时信息里**人自己写的**那部分：AI 收件箱带进来、原样没动的那一段去掉。
        「临时信息这一次没用上」只为人写的字说（带进来的那一段转 DXF 本来就用不上，每转一次说一遍是噪声）；
        闲着的页面上也不因为带进来的那一段挂一句「转不了」。转换照旧用整段（`_notes_for_run`）。"""
        text = self._notes_text()
        carried = getattr(self, "_carry_text", "").strip()
        if carried and carried in text:
            text = text.replace(carried, "", 1).strip()
        return text

    # ---- AI 收件箱读到的资料带进「临时信息」（2026-10-20） ----
    #
    # 用户原话：「现在ai收件箱读出来的资料没有自动带入到整理界面，需要带。」带什么、为什么不带合同号见
    # `bll/inbox/handoff.py` 文件头。这里只管三件事：当前单一换（进门、点名一单）就在后台零模型算一遍这一单的
    # 收件结论；回来的那一段放进框底下的临时信息（框空着就整段放、人写过字就摆在人写的前面）；**人动过那一段
    # 就不再碰它**——改了一个字、删了几行，那几行从此是人自己的字，这一单这一次开着程序不再往里放。
    # 换到另一单时，上一单那段还原样在框里就换成这一单的；没有当前单了就把它拿掉（原样在的才拿）。

    def on_inbox_changed(self, order_id) -> None:
        """资源页那一单的收件结论变了（2026-12-12，壳层把 `OrdersActivity.folder_state_changed` 接过来）：这一页露着、
        当前单正是它时重取一遍（人刚在审单详情里定了冲突里的哪一个，转换时要照它）。没露着的等下一次进门（`refresh`）再取。"""
        try:
            oid = int(order_id)
        except (TypeError, ValueError):
            return
        if oid < 0 or not self.isVisible() or self.order_context().get("order_id") != oid:
            return
        self._carry_inbox()

    def _carry_inbox(self) -> None:
        if not INBOX_CARRY or getattr(self, "_closing", False):
            return
        oid = self.order_context().get("order_id")
        self._carry_gen += 1
        gen = self._carry_gen
        if oid is None:
            self._apply_carry(None, "")
            self._carry_review = (None, "")
            self._decided = (None, "", ())
            self._sync_context()
            return
        from activity import upload_tasks

        def job(conn, _report):
            from bll.inbox import handoff

            return handoff.parts_for_order(conn, int(oid)), "", True

        def on_done(payload, _said, ok):
            try:
                if gen != self._carry_gen or getattr(self, "_closing", False):
                    return                  # 后面又换过一单：这一趟作废
                if not ok or not isinstance(payload, tuple) or len(payload) != 4:
                    return                  # 没算成（连不上库）：框里摆着的什么都不换
                if self.order_context().get("order_id") != oid:
                    return
                block, decided, review, names = payload
                self._apply_carry(oid, str(block or ""))
                self._carry_review = (oid, str(review or ""))
                # 审单详情里人定的那一段（2026-12-12）：不进框，转换时接在最后（`_notes_for_run`）
                self._decided = (oid, str(decided or ""), tuple(names or ()))
                self._sync_context()
            except RuntimeError:            # 页面已经关了
                return

        upload_tasks.run_task(self, job, label="正在取收件箱资料", on_done=on_done,
                              transfer=False, ask_on_quit=False)

    def _apply_carry(self, oid, block: str) -> None:
        """把这一单的那一段换进临时信息框（见上面那段说明）。`block` 空 = 这一单没什么可带的。"""
        box = getattr(self, "_src_box", None)
        if box is None:
            return
        cur = box.notes_text()
        prev = self._carry_text
        if prev and prev not in cur:
            # 人动过放进去的那一段：那几行从此算人自己的字，这一单不再往里放
            if self._carry_oid is not None:
                self._carry_dropped.add(self._carry_oid)
            prev = ""
            self._carry_text, self._carry_oid = "", None
        if oid is not None and oid in self._carry_dropped:
            block = ""
        if prev:
            i = cur.find(prev)
            before, after = cur[:i], cur[i + len(prev):]
            if not block and after.startswith("\n"):
                after = after[1:]
            new = before + block + after
        elif block:
            new = block + ("\n" + cur if cur.strip() else "")
        else:
            new = cur
        # 先记下放进去的是哪一段、再换字：换字那一下就发 notes_changed，那边要认得出哪段不是人写的（`_own_notes`）
        self._carry_text = block if (block and block in new) else ""
        self._carry_oid = oid if self._carry_text else None
        if new != cur:
            box.set_notes_text(new)

    @staticmethod
    def _notes_unused_said(path: str, said: str, unused: bool) -> str:
        """出了文件、而框里的临时信息这一条用不上：结果那句后面接一次 `_NOTES_UNUSED`。"""
        if unused and path and said:
            return f"{said}　{_NOTES_UNUSED}"
        return said

    def _on_notes_changed(self) -> None:
        """小文本框里的字变了：只在「有字 ↔ 没字」之间变了才重算两个框与确认键。"""
        present = bool(self._notes_text())
        if present == self._notes_present:
            return
        self._notes_present = present
        self._sync_convert_choices()

    def _show_source_menu(self) -> None:
        """点左框 → 从哪儿拿文件。**这个菜单进了 `main.py --selftest` 的菜单闸门**：
        Win7 那次就是栽在菜单从没被真正 exec 过（CLAUDE.md Win7 那条）。"""
        from PySide6.QtWidgets import QMenu

        from ui.widgets.paste_files import has_clipboard_files, has_clipboard_image

        menu = QMenu(self.dialog_parent())
        menu_zh = dict(_ft.SOURCE_MENU)
        act_order = menu.addAction(menu_zh["order"])
        act_local = menu.addAction(menu_zh["local"])
        # 剪贴板上有文件（资源页复制的、资源管理器复制的）或一张截图才点得动（2026-10-13 / 10-21，同 Ctrl+V）
        act_paste = menu.addAction(menu_zh["paste"])
        act_paste.setEnabled(has_clipboard_files() or has_clipboard_image())
        menu.addSeparator()
        act_clear = menu.addAction(menu_zh["clear"])
        act_clear.setEnabled(bool(self._src_box.paths()))
        # 没锁定单时灰着，不说为什么（2026-09-28 铁律 12）
        act_order.setEnabled(self.order_context().get("order_id") is not None)
        if not self._exec_dialogs:      # 离屏用例：不真 exec，菜单建出来就算数
            return
        # exec 完就释放（2026-10-04 F9-11）：原先每点一次框就留下一个藏着的顶层菜单，
        # 一直到退出。用 deleteLater 不用 WA_DeleteOnClose——下面还要拿 picked 跟这几个动作比，
        # 它们是菜单的子对象。PySide2 上 Qt 可能已在 exec 里把它删了，所以包着 RuntimeError。
        try:
            picked = menu.exec(self._src_box.mapToGlobal(self._src_box.rect().center()))
            self._on_source_menu_picked(picked, act_order, act_local, act_clear, act_paste)
        finally:
            try:
                menu.deleteLater()
            except RuntimeError:
                pass

    def _on_source_menu_picked(self, picked, act_order, act_local, act_clear, act_paste=None) -> None:
        if picked is act_order:
            self._choose_order_file("any")
        elif act_paste is not None and picked is act_paste:
            from ui.widgets.paste_files import clipboard_files

            rows, paths = clipboard_files()
            if rows:
                self.take_library_files(rows)
            elif paths:
                self.open_paths(paths)
            else:
                from ui.widgets.paste_files import clipboard_image

                image = clipboard_image()
                if image is not None:
                    self.paste_image(image)
        elif picked is act_local:
            paths, _ = QFileDialog.getOpenFileNames(self.dialog_parent(), "选要转的文件", "",
                                                    "所有文件 (*)")
            if paths:
                self.open_paths(list(paths))      # 结果它自己写上提示条
        elif picked is act_clear:
            self._src_box.clear_files()

    def _on_source_box_changed(self) -> None:
        """框里的文件变了。`open_path` 自己塞进来的那次不在这里再走一遍（会重复识别）。

        三种情形（2026-09-27 框里的文件能单份拿掉之后分开的）：
        - 空了 → 整页归零（连转正副本、files.id、主文件的 id 与名字一起清）；
        - **拿掉的是一份非主文件** → 主文件不动：不重判它的档、不丢它的 files.id
          （原先一律 `_accept_source(paths[-1])`，于是拿掉别的一份，主文件的 id 就被
          `_accept_source(..., file_id=None)` 冲掉，存为本单料单那一步按路径回标必落空）；
        - 放进来一份、或拿掉的正是主文件 → 最后那份当主文件（「主文件 = 最后放进来的那一份」
          的口径不动，`tests/test_format_convert_boxes_offscreen.py` 锁着），它的 files.id
          与登记的原名从 `_file_ids` / 框里找回来。
        """
        if self._filling_box:
            return
        paths = self._src_box.paths()
        if not paths:
            self._source_paths = []
            self._source_path = ""
            self._source_name = ""
            self._source_file_id = None
            self._rotated = {}
            self._paged = {}
            self._file_ids = {}
            self._table_data = None
            self._reviewed_for = ""
            self._grid.setRowCount(0)
            self._photo.clear()
            # 提示条也归零：框空了、按钮灰了，那句「库里的 X 已收进框…」还挂着就是假话（2026-09-27 复核）。
            # 归零 = 空着（2026-09-28 铁律 12：闲着不写字，灰着的按钮不说为什么）。
            # 后台有活在跑时不动它：那一行写的是进度，清空会把进度抹成一片空白（复核抓到）
            if not self._workers():
                self._hint.setText("")
            self._sync_convert_choices()
            return
        main = self._source_path
        added = len(paths) > len(self._source_paths)
        main_still_here = bool(main) and any(self._pkey(p) == self._pkey(main) for p in paths)
        if main_still_here and not added:
            self._source_paths = list(paths)
            self._prune_to(paths)
            # 框里的清单与「N 份文件」那句要跟着少一份（`_show_source` 末尾会 `_sync_convert_choices`）；
            # 主文件走 `_sniff_of` 那份缓存，不重判
            self._show_source(main)
            return
        last = paths[-1]
        self._prune_to(paths)
        self._accept_source(last, self._src_box.display_name(last), self._file_id_of(last))

    # ---- 中：确认 + 选格式 ----

    def _build_convert_box(self) -> QWidget:
        from PySide6.QtWidgets import QComboBox

        box = QWidget()
        bv = QVBoxLayout(box)
        bv.setContentsMargins(0, 0, 0, 0)
        bv.setSpacing(6)
        bv.addStretch()

        self._confirm_btn = QPushButton("确认转换")
        mark_anchor(self._confirm_btn, "confirm")   # 新手引导的锚
        set_btn_role(self._confirm_btn, "primary")
        self._confirm_btn.clicked.connect(self._on_confirm)
        # 「按图上的比例」第二下的双击闸门要知道这一下是不是鼠标点的（`_too_soon_after_echo`）
        self._confirm_mouse_t = None
        self._confirm_clock = _ConfirmMouseClock(self)
        self._confirm_btn.installEventFilter(self._confirm_clock)
        bv.addWidget(self._confirm_btn)

        # 这一行是下拉的名字（字段名，不是说明），整页与眼睛的整理小窗里都留着
        self._fmt_caption = QLabel("转成什么格式")
        self._fmt_caption.setObjectName("_fmt_caption")
        self._fmt_caption.setProperty("class", "infoText")
        self._fmt_caption.setWordWrap(True)
        bv.addWidget(self._fmt_caption)

        # 栏位在按钮**下面**（用户原话：「中间有个确认按钮，下面有栏位选择转化格式」）
        self._fmt_combo = QComboBox()
        mark_anchor(self._fmt_combo, "target")      # 新手引导的锚
        _shrinkable(self._fmt_combo)
        self._fill_targets()                        # 只摆这个岗位能用的那几条（2026-11-02）
        self._fmt_combo.currentIndexChanged.connect(self._on_target_changed)
        bv.addWidget(self._fmt_combo)

        # 2026-09-16 用户两条：「『转成什么格式』的选择框下面保持干净，不要写任何的备注。
        # 此选择框下面再加一个框，用来选择导出 excel 的格式」、
        # 「在没有选到转 excel 的选项时，导出 excel 格式的选择栏不应该出现」。
        # 所以：原先那个写说明与理由的 `_fmt_why` 标签删了（2026-09-28 起说明一句不留，
        # 为什么转不了在放文件、换格式那一下写进页面底下那条提示条），
        # 这个框**没得选的时候连标题一起藏起来**，不是灰着摆在那儿。
        self._option_label = NoteLine("")
        bv.addWidget(self._option_label)
        self._layout_combo = QComboBox()
        _shrinkable(self._layout_combo)
        self._layout_combo.currentIndexChanged.connect(self._on_option_changed)
        bv.addWidget(self._layout_combo)

        # 选了「其他」才露出来的那个框（2026-09-20 用户：「导出格式加一个『其他』，
        # 选择『其他』时会出现文件框，可以把其他格式的文件放进去，让 ai 填写放进去的格式」）。
        # 放进来的是一张**空白表**（当版式用），不是要转的资料——两个框装的东西不是一回事，
        # 所以另起一个，不往左边那个框里混。
        from ui.widgets.check_drop_box import CheckDropBox

        # 同「要转的文件」那个框：只摆名字与虚线框，不传 `empty_hint`（2026-09-28 铁律 12）
        self._tpl_box = CheckDropBox("当版式的空白表", single=True)
        self._tpl_box.setMinimumHeight(88)
        # 它在中间那一栏：框的通用下限 260 一露出来就把这一页顶到 674、超过工作区下限 600（2026-12-02），跟着那一栏的宽度走
        from bll.widgets.theme import T

        self._tpl_box.setMinimumWidth(T.px(160))
        self._tpl_box.clicked.connect(self._pick_custom_template)
        # 右键「粘贴」（2026-11-24）：只收本机文件（只当版式用一张 xlsx），库里的文件与截图不收
        self._tpl_box.takes_images = False
        self._tpl_box.paste_handler = lambda _rows, paths, _image: self._tpl_box.add_paths(paths)[1] if paths else ""
        self._tpl_box.preview_handler = self._preview_file     # 双击一行进半屏预览窗（2026-12-16）
        self._tpl_box.changed.connect(self._on_custom_template_changed)
        self._tpl_box.notice.connect(lambda said: self._hint.setText(said))
        self._tpl_box.hide()
        bv.addWidget(self._tpl_box)
        bv.addStretch()

        # 「存为本单料单」从格式下拉里搬出来（用户「多余的工作可以在文件转出来以后再说」）：
        # 它不是一种格式，是一个**动作**——把核对过的料单入库成当前单的料单，
        # 核对页与报价页接着才有数可用。只在手上真有料单表（Excel 逐格读出来的那张）时才露出来。
        # 旁边原先那颗「按料单识别」（扫描件 / 图片交给视觉模型认成料单表）2026-10-26 用户「删掉弃用」，整条删了。

        self._save_order_btn = QPushButton("存为本单料单")
        set_btn_role(self._save_order_btn, "outline")
        self._save_order_btn.clicked.connect(self._save_to_order)
        self._save_order_btn.hide()
        bv.addWidget(self._save_order_btn)

        # 这里原先有一颗「放进云文件夹」（2026-11-02 / 11-19：框里的文件放进一单）。2026-11-23 用户：「整理功能里面只显示一个
        # “存进文件夹”按钮……现在是页面中间下方有一个，输出文件的框里面也有一个」——两颗并成右栏那一颗「存进文件夹」
        # （`_build_product_box`：框里的文件与转出来的文件一起存，`to_folder.put_all_into_folder`）

        # 「转换规则」（2026-09-18 用户：「规则需要能在应用里面改，在格式界面里面设置一个按键，
        # 可以打开规则进行修改」）。**常驻**，不跟着选了什么格式露出 / 藏起来：人多半是先看见
        # 转出来的东西不对，才想起来去改规矩，那时候他手上未必正选着合同。
        # 2026-09-30 起它跳到知识库的「AI 规矩」页签、只列转格式用的规则——转换规则并进了 AI 规则
        # （用户：「个人转换规则是完全弃用的，这个东西不应该独立于 ai 规则存在」），原先那扇改
        # 本机 prompt_doc_format.md 的窗随之撤掉。
        # 2026-10-05 起它开一扇小窗、只列眼前这一条转换会带的规则（`_open_rules`），不再跳页。
        self._rules_btn = QPushButton("转换规则")
        set_btn_role(self._rules_btn, "ghost")
        self._rules_btn.clicked.connect(self._open_rules)
        bv.addWidget(self._rules_btn)
        self._sync_rule_entries()           # 看不到 AI 规则的人不摆（2026-11-01）
        return box

    def _sync_rule_entries(self) -> None:
        """看不到 AI 规则的人（2026-11-01 权限管理，`bll/auth/limits.can_view_rules`）与岗位用不了「转换规则」的
        （2026-11-02，`bll/auth/features` 的 `format.rules`）：「转换规则」那颗键不摆（两道任一不过就不摆）。
        转换照样按规则转（只管看）。进门与换账号时各摆一次。"""
        from bll.auth import features, limits

        btn = getattr(self, "_rules_btn", None)
        if btn is not None:
            try:
                btn.setVisible(limits.can_view_rules() and features.allowed("format.rules"))
            except Exception:  # noqa: BLE001 - 判不出来就照旧摆着
                btn.setVisible(True)

    def on_identity_changed(self) -> None:
        self._apply_features()

    # ---- 按岗位开门关门（2026-11-02，`bll/auth/features`） ----

    def _fill_targets(self) -> None:
        """「转成什么格式」只摆这个岗位能用的那几条（`planner.targets_for`，网页版同一份）；重摆时人选着的那一条还在就
        接着选上。一条都没有时框空着、确认键灰着（`_refresh_confirm_state` 对空目标就是灰，不写字）。"""
        combo = self._fmt_combo
        keep = str(combo.currentData() or "")
        combo.blockSignals(True)
        try:
            combo.clear()
            for key, text in _planner.targets_for():
                combo.addItem(text, key)
            i = combo.findData(keep) if keep else -1
            if i >= 0:
                combo.setCurrentIndex(i)
        finally:
            combo.blockSignals(False)

    def _apply_features(self) -> None:
        """用不了的根本不摆：第一个框只列 `format.<目标>` 能用的；`format.rules` → 「转换规则」不摆；
        `format.save_material` → 「存为本单料单」、「存进文件夹」里的「存进本单」不摆。
        （原先 `format.erp_entry` 还管右键「录入 ERP…」——给 ERP 助手插件存待录入单，插件 2026-12-08 弃用、12-09 删了。）
        建页跑一次、换账号再跑；目标换了就把第二个框与确认键重算一遍。"""
        from bll.auth import features

        before = self._current_target()
        self._fill_targets()
        self._save_allowed = features.allowed("format.save_material")   # 「存进文件夹」点开时按它摆不摆「存进本单」
        self._sync_rule_entries()
        if getattr(self, "_choices_ready", False) and (before != self._current_target() or not self._save_allowed):
            self._on_target_changed()

    def _open_rules(self) -> None:
        """「转换规则」：开一扇小窗，只列眼前这一条转换（转成什么 + 第二个框那一条 + 框里有没有 CAD 图纸）会带的规则，
        在窗里直接维护（2026-10-05 用户：「切换到了某一个功能以后打开规则就是一个小窗口，只显示此功能相关的规则，
        比如切到了转excel里面的合同功能，那么窗口里就显示common和contract类的规则，可以直接做维护」）。

        窗挂在 `dialog_parent()` 名下：眼睛的整理小窗借着这颗键时挂在小窗上。离屏用例（`_exec_dialogs=False`）
        只建不 exec，建好的那扇留在 `last_rules_window` 给用例看。"""
        from activity.format_rules_window import FormatRulesWindow

        title, scope, none_said = self._rules_scope()
        old = getattr(self, "last_rules_window", None)
        if old is not None:
            try:
                old.stop_workers()
                old.deleteLater()
            except RuntimeError:
                pass                     # 已经被 Qt 释放了
        dlg = FormatRulesWindow(title, scope, none_said, parent=self.dialog_parent())
        # 窗里删除 / 驳回之前那扇确认框跟着这一页的测试开关走（2026-10-05 复核：原先窗上恒 exec，离屏会卡住）
        dlg._exec_dialogs = self._exec_dialogs                        # noqa: SLF001
        dlg.ask_ai.connect(self.ask_ai)
        self.last_rules_window = dlg
        if not self._exec_dialogs:
            return
        try:
            dlg.exec()
        finally:
            self.last_rules_window = None
            dlg.deleteLater()

    def _rules_scope(self) -> tuple[str, object, str]:
        """「转换规则」小窗摆哪一类（2026-10-05）：(这一条转换叫什么, 装配现场 `assemble.Context` 或 None, 不带规则时那一句)。

        判据在 `bll/formats/planner.rules_scope`（2026-10-27 挪过去，网页版同一份）：**照 `_on_confirm` 的分路一条一条写**
        （`tests/test_format_rules_window.py` 拿两边交叉核对，别只改一边）。这一条本身转不了（`_convert_blocked` 给出的
        文件那一头的原因）就不列规则、摆那一句；上一份还在转时那一类原因是一时的，照常列规则。
        """
        from bll.knowledge.assemble import Context

        target = self._current_target()
        option = self._current_option()
        title = self._fmt_combo.currentText()
        if self._layout_combo.count():
            title += " · " + self._layout_combo.currentText()
        if option == _CUSTOM_LAYOUT and getattr(self, "_custom_kind", ""):
            # 空白表定成了哪一种单据，窗名里带上它（2026-11-13）
            from bll.formats.ai_form import _DOC_ZH

            title += " · " + _DOC_ZH.get(self._custom_kind, self._custom_kind)
        got = _planner.rules_scope(self._plan_box(), target, option,
                                   busy=self._export_worker is not None,
                                   blocked=lambda: self._convert_blocked(target))
        if not got.carries:
            return title, None, got.said
        return title, Context(feature="format", layout=got.layout, drawing=got.drawing), ""

    def _plan_box(self):
        """把框里此刻装着什么装进 `planner.Box`（判据的全部输入）。判档走 `_sniff_of` / `_sniff_one`
        （主文件那份有缓存；用例拿它们打桩）。"""
        paths = self._all_sources()
        got = self._sniff_of(self._source_path)
        kinds = []
        for p in paths:
            each = got if p == self._source_path else self._sniff_one(p)
            kinds.append(each.kind if each is not None else "")
        return _planner.Box(
            primary=self._source_path, name=self._source_name, sniff=got, kinds=tuple(kinds),
            notes=self._notes_text(), table=bool(self._table_data and self._table_data.rows),
            scale_busy=self._scale_worker is not None, layouts=self._layouts,
            final_sheet=lambda: self._final_sheet_plan() is not None,
            can_convert_pdf=self._can_convert_pdf,
            custom_kind=getattr(self, "_custom_kind", ""),
            draw_standards=self._draw_standards(),
            wl_price=self._wl_price_offered())

    @staticmethod
    def _wl_price_offered() -> bool:
        """「价格确认书（联动调价）」摆不摆：这家公司的库里有没有联动调价台账（`company_data`，照记下的那一份，不碰库）。"""
        try:
            from bll.ai import company_data

            return company_data.offered("price_adjust")
        except Exception:  # noqa: BLE001 - 判不出就不摆
            return False

    def _check_company_data(self) -> None:
        """记下的「库里有哪几类数据」该再查了就在后台查一次（`company_data.refresh`，同明言AI 那几个只给有数据的厂摆的工具）；
        查完「价格确认书（联动调价）」摆不摆变了才重摆第二个框。"""
        if getattr(self, "_closing", False) or getattr(self, "_data_task", None) is not None:
            return
        try:
            from bll.ai import company_data

            if not company_data.due():
                return
        except Exception:  # noqa: BLE001
            return
        before = self._wl_price_offered()

        def job(conn, _report):
            return company_data.refresh(conn)

        def on_done(_got, _said, _ok):
            self._data_task = None
            if getattr(self, "_closing", False) or self._wl_price_offered() == before:
                return
            self._fill_option_combo()
            self._sync_convert_choices()

        from activity import upload_tasks

        self._data_task = True          # 测试缝 SYNC 里 on_done 在 run_task 返回之前就跑完了，先占上再看
        task = upload_tasks.run_task(self, job, label="正在查公司库", on_done=on_done,
                                     transfer=False, ask_on_quit=False)
        if self._data_task is not None:
            self._data_task = task

    @staticmethod
    def _draw_standards() -> frozenset:
        """这家公司配了哪几份绘图标准（「对内绘图」「对外绘图」亮不亮）。只读本机的规则快照，不连库。"""
        try:
            from bll.dwg.draw import company

            return frozenset(w for w in company.WHICH if company.ready(w))
        except Exception:  # noqa: BLE001 - 判不出就当没配（那两条灰着）
            return frozenset()

    def _on_target_changed(self, _i: int = 0) -> None:
        """换了「转成什么格式」：第二个框整个重建（能选什么由目标 + 这份文件决定）。"""
        self._fill_option_combo()
        self._sync_convert_choices()

    def _on_option_changed(self, _i: int = 0) -> None:
        """换了第二个框里的一条：只重算闸门，**不重建这个框**。

        重建会把人刚点的那一条抹掉（见 `_fill_option_combo` 的说明）。闸门要重算是因为
        有些版式对某些文件转不了，理由得跟着变。
        """
        self._option_wanted = str(self._layout_combo.currentData() or "")
        self._filling_options = True
        try:
            self._sync_convert_choices()
        finally:
            self._filling_options = False

    @staticmethod
    def _text_options(kind: str) -> list[tuple[str, str, bool]]:
        """「提取文字」下面那个框：输出文本的格式（2026-09-22 用户点名）。判据在 `planner.text_options`。"""
        return _planner.text_options(kind)

    def _options_for(self, target: str) -> list[tuple[str, str, bool]]:
        """第二个框里该摆哪几条：(值, 显示文字, 能不能选)。由目标 + 这份文件是什么一起决定，
        判据在 `bll/formats/planner.options_for`（2026-10-27 挪过去，网页版同一份）。
        返回空列表或只有一条时，调用方把这个框连标题一起藏起来（用户第 2 条）。每一条只摆名字（铁律 12）。
        """
        return _planner.options_for(self._plan_box(), target)

    def _fill_option_combo(self) -> None:
        """重建第二个框。没得选就连标题一起藏起来（用户第 2 条）。

        **重建必须把人选过的那一条接着选上**（2026-09-16 用户「点了别的格式，但是切不过去」）：
        这个框的 `currentIndexChanged` 接的是 `_sync_convert_choices`，而它第一句就是重建这个框
        ——于是人在弹出列表里点「加工承揽合同」，`clear()` 一下回到第 0 条「不指定」，
        signals 又是屏蔽着的，**连一声都不吭**。表面上是「点了切不过去」，
        实际后果更糟：他明明选了合同版式，转出来的却是不指定那条平表
        （前一天报的「文字一点都没提取出来」正是这么来的）。
        """
        target = self._current_target()
        opts = self._options_for(target)
        combo = self._layout_combo
        # 人明确点过的那一条记着（`_option_wanted`）：在「转 PDF」下面没有合同这一条，
        # 切过去再切回来时要能接着选上，不然一样是「他选了、我们没用」
        keep = (str(combo.currentData() or "") if getattr(self, "_option_shown", False) else "") \
            or getattr(self, "_option_wanted", "")
        combo.blockSignals(True)
        try:
            combo.clear()
            for value, text, usable in opts:
                combo.addItem(text, value)
                if not usable:
                    # 摆出来但点不中（灰着，不说为什么——2026-09-28 铁律 12）。
                    # 悄悄少一项，人只会以为系统没有这个功能（铁律 3）
                    model = combo.model()
                    item = model.item(combo.count() - 1) if hasattr(model, "item") else None
                    if item is not None:
                        item.setEnabled(False)
            # 换了目标之后人选过的那一条可能不在了（合同只在「转 Excel」下面摆），那就不勉强；
            # 第 0 条灰着就挑第一条能选的（`planner.pick_index`，网页版同一份）
            back = _planner.pick_index(opts, keep)
            if back >= 0:
                combo.setCurrentIndex(back)
        finally:
            combo.blockSignals(False)
        # **别用 isVisible() 当判据**：页面在 QStackedWidget 里不是当前页时，
        # 子控件的 isVisible() 一律是 False，那会让「选了哪种版式」凭空变成「不指定」。
        # 记一个自己的标志位。
        self._option_shown = len(opts) > 1
        combo.setVisible(self._option_shown)
        self._option_label.setVisible(self._option_shown)
        self._option_label.setText(_OPTION_LABEL.get(target, "") if self._option_shown else "")

    def _layouts(self) -> list:
        """厂里那几种版式。缓存在 `excel_layouts` 里、按模板文件的改动时间认（2026-10-04 F8-2）：
        模板没改过时这里只是读一次配置加几次 stat；改了模板下一次刷新就是新的，不用重启。
        原先缓存挂在这一页上、页面一建出来就读——启动时多开 6 份 xlsx，见 `_ensure_choices`。"""
        from bll.formats.excel_layouts import available

        return available()

    def _log_convert(self, option: str) -> None:
        """记一笔「转了什么」进本机使用记录（2026-10-08，`bll/use_log.py`）：只记两个框里的显示名与几份文件，
        不记文件名、不记内容。"""
        from bll import use_log

        layout = getattr(self, "_layout_combo", None)
        shown = layout.currentText() if (option and layout is not None and layout.count()) else ""
        use_log.record("convert", target=self._fmt_combo.currentText(), option=shown,
                       files=len(self._all_sources()))

    def _current_target(self) -> str:
        data = self._fmt_combo.currentData() if hasattr(self, "_fmt_combo") else None
        return str(data or "")

    def _current_option(self) -> str:
        """第二个框里现在是哪一条。

        **「藏起来」是因为没得挑，不是因为没有值**（2026-09-16 对抗式复核查出的
        「点了没反应」）：原先这里拿 `_option_shown` 当「人有没有选过」，而那个标志的含义
        是 `len(opts) > 1`——一份 Excel 料单转 DXF 时只有「编号图」一条、框被藏起来，
        于是值被读成空串，`_DXF_HANDLERS.get("")` 拿不到出口，`_on_confirm` 一声不吭地
        return：按钮亮着、点下去不出文件、提示条一个字不变。
        判据改成「框里有条目就回它的值」，显不显示仍按 `len(opts) > 1`——两件事分开。
        """
        combo = getattr(self, "_layout_combo", None)
        if combo is None:
            return ""
        self._ensure_choices()          # 一次都没摆过时先摆（别的代码路径不经过露出这一页）
        if not combo.count():
            return ""
        return str(combo.currentData() or "")

    # ---- 提示条与转圈：几条后台路（转换 / 找比例 / 图纸清单）共用一条提示条，谁也不许盖掉谁 ----

    def _workers(self) -> list:
        """现在还在跑的后台活。转圈停不停、提示条能不能改，都看它。"""
        return [w for w in (getattr(self, "_export_worker", None),
                            getattr(self, "_sheet_worker", None),
                            getattr(self, "_scale_worker", None)) if w is not None]

    def workers_running(self) -> bool:
        """还有没有后台活在跑（壳层退出前问：有就先把窗口藏起来再等）。"""
        out = False
        for w in self._workers():
            try:
                out = out or w.isRunning()
            except RuntimeError:
                pass              # 已经被 Qt 释放了
        return out

    def stop_workers(self) -> None:
        """退出前把这一页的后台活收干净（2026-10-04 卡顿排查实锤的闪退）。

        转换 / 填单据 / 图纸清单 / 立面图统计都是这一页的子 QThread（parent=self），
        一趟几十秒到几分钟是常态；人在这时关程序，页面随窗口析构、里面还在跑的 QThread 跟着被析构
        就是 qFatal（0xC0000409，两个绑定都复现过）。所以同核对页 `stop_workers` 那条：请它停、
        **等到停**（不设时限——等 3 秒就放手照样崩），之后这一页不再起新的活。
        """
        self._closing = True
        for job in list(getattr(self, "_jobs", []) or []):
            if job.state == fq.AWAITING:
                self._discard_job_plans(job)      # 待补的不会再落文件了
        for w in self._workers():
            try:
                if not w.isRunning():
                    continue
                stop = getattr(w, "request_stop", None)
                if callable(stop):
                    stop()
                w.requestInterruption()
                w.wait()
            except RuntimeError:
                pass              # 已经被 Qt 释放了

    def _on_stop_clicked(self) -> None:
        """停掉所有正在跑的后台活。真正停下来要等模型那一侧断开，所以先说一声。"""
        stopped = 0
        unstoppable = False
        job = self._running_job
        for w in self._workers():
            # 停不下来的（转 DXF、找比例）不算：别对着一条照样会出文件的活说「这一次不会出文件」
            if hasattr(w, "request_stop") and getattr(w, "stoppable", True):
                w.request_stop()
                stopped += 1
                if getattr(w, "keeps_file_on_stop", False):
                    unstoppable = True           # 图纸清单停的只是编号对照图那一段，清单照出：不说「不会出文件」
                elif job is not None and job.worker is w:
                    job.stop_requested = True    # 只停在转的那一条：排着的照常往下转（2026-10-21）
            elif not getattr(w, "stoppable", True):
                unstoppable = True
        if stopped:
            # 旁边还有一条停不下来的（例如识别时又起了转 DXF）：它照样会出文件，
            # 「这一次不会出文件」那半句就不能说（S-format 复核）
            self._hint.setText("正在停……" if unstoppable else "正在停……这一次不会出文件。")
            self._stop_btn.setEnabled(False)
            self._stop_btn.setText("正在停…")

    def _sync_busy(self) -> None:
        """还有活在跑就继续转圈。

        2026-09-16 审出来的：原先谁跑完谁就 `set_busy(False)`，于是识别先回来就把圈灭了，
        而「整理成 Excel」还在后台跑一分多钟——页面看着像已经停了。
        """
        workers = self._workers()
        running = bool(workers)
        self._busy.set_busy(running)
        btn = getattr(self, "_stop_btn", None)
        if btn is not None:
            # 「停止」只在有**停得下来**的活时露出来（转 DXF 那几条停不下来，2026-10-04）
            btn.setVisible(any(getattr(w, "stoppable", True) for w in workers))
            if running and not btn.isEnabled():
                pass                      # 已经按过停止了，保持「正在停…」
            else:
                btn.setEnabled(True)
                btn.setText("停止")

    def _note_blocked(self, said: str) -> None:
        """写一句「现在转不了」。**后台有活在跑时不写**——那会盖掉进度。
        记下写的是哪句：目标换成能转的那一种之后，这句要撤掉（`_sync_convert_choices`），
        不然按钮亮着、提示条还写着「转不了」（复核抓到，老毛病）。"""
        if not self._workers():
            self._hint.setText(said)
            self._blocked_shown = said

    def _clear_blocked_note(self) -> None:
        """上一次写的「转不了」还挂在提示条上、而现在能转了：清掉（闲着的提示条是空的）。"""
        shown = getattr(self, "_blocked_shown", "")
        if shown and self._hint.text() == shown and not self._workers():
            self._hint.setText("")
        self._blocked_shown = ""

    def _all_sources(self) -> list[str]:
        """框里的全部文件。**别直接读 `_source_paths`**——别的代码路径（AI 的
        `apply_params`、离屏用例）会只设 `_source_path` 不设这一串，那时要退回它那一份，
        否则「点了没反应」（同 `_sniff_of` 那条记的事故）。"""
        if self._source_paths:
            return list(self._source_paths)
        return [self._source_path] if self._source_path else []

    def _sniff_of(self, src: str):
        """这份源文件是什么（按内容判）。没有源文件返回 None。

        缓存一次就够（`_accept_source` 放文件那一刻已经判好），但**别假设一定有**：
        别的代码路径（AI 的 `apply_params`、离屏用例）会直接设 `_source_path`，
        那时缓存是空的或指着上一份文件——不补判就会 `NoneType has no attribute`，
        而 Qt 槽里抛异常的表现正好是「点了没反应」（CLAUDE.md Win7 那条记的同一种事故）。
        """
        if not src:
            return None
        got = getattr(self, "_sniff", None)
        if got is not None and got.path == str(src):
            return got
        self._sniff = self._sniff_guarded(src)
        return self._sniff

    #: 判档挪后时那一份的说法（`_sniff_guarded`）。kind 留 unknown：不冒充判出来的档。
    _SNIFF_LATER = "后台正在处理 PDF，这一份还没认"

    def _sniff_guarded(self, path: str):
        """界面线程上判档：PDF 要碰 pdfium，**只在拿得到全进程那把锁时判**（bll/pdfium_guard）。

        2026-10-04 S-format 复核实测：转 DXF / 找比例挪进后台线程之后，那 7～10 秒里往框里放一份
        PDF，界面线程的 `classify_pdf` 与后台的 pdfium 撞在一起，进程直接 abort、日志一个字不留。
        最多等 `pdfium_guard.GUI_TRY_S`（30 毫秒；等着的时候后台攥满 5 毫秒就让，复核第二轮），
        还拿不到就**不再等**：先按「还没认」摆进框，记下来，过一小会儿再试
        （`_arm_resniff_retry`；锁现在由 bll 按段拿、一段零点一秒上下，转 DXF 写文件那几秒根本不拿），
        那条活跑完（`_clear_export_worker` / `_clear_scale_worker` 这几处）也再判一次
        （`_resniff_deferred`）。不是 PDF 的不碰 pdfium，照常当场判。
        """
        from bll import pdfium_guard
        from bll.formats.sniff import Sniff, sniff

        if not pdfium_guard.is_pdf_file(path):
            return sniff(path)
        with pdfium_guard.try_hold(pdfium_guard.GUI_TRY_S) as ok:
            if ok:
                return sniff(path)
        if getattr(self, "_sniff_deferred", None) is None:
            self._sniff_deferred = set()
        self._sniff_deferred.add(str(path))
        self._arm_resniff_retry()
        return Sniff(path=str(path), kind="unknown", why=self._SNIFF_LATER)

    #: 判档挪后之后隔多久再试一次（毫秒）。不必等那条活整个跑完：锁一段只攥零点一秒上下
    _RESNIFF_RETRY_MS = 250

    def _arm_resniff_retry(self) -> None:
        """过 `_RESNIFF_RETRY_MS` 再试一次挪后的判档（同一时刻只排一个）。"""
        if getattr(self, "_resniff_armed", False) or getattr(self, "_closing", False):
            return
        from PySide6.QtCore import QTimer

        self._resniff_armed = True
        QTimer.singleShot(self._RESNIFF_RETRY_MS, self._on_resniff_retry)

    def _on_resniff_retry(self) -> None:
        self._resniff_armed = False
        try:
            self._resniff_deferred()
        except RuntimeError:         # 页面已经拆掉了（Qt 那一半没了）：这一次就算了
            log.debug("挪后的判档补不上：页面已关", exc_info=True)

    def _resniff_deferred(self) -> None:
        """挪后的判档补上（后台那条 pdfium 的活刚放手）。还拿不到就过一会儿再试。

        锁只试一下看空不空，**判档本身不在这把锁里做**：下面 `_show_source` 是整段界面刷新，
        拿着 pdfium 的锁刷界面就是把锁攥长、还在锁里发 Qt 信号（bll/pdfium_guard 的口径不许）。
        刷新里那几次判档各自再 `try_hold`，又撞上就再挪后。
        """
        pending = getattr(self, "_sniff_deferred", None)
        if not pending or getattr(self, "_closing", False):
            return
        from bll import pdfium_guard

        with pdfium_guard.try_hold(pdfium_guard.GUI_TRY_S) as ok:
            pass
        if not ok:
            self._arm_resniff_retry()
            return
        self._sniff_deferred = set()
        in_box = {str(p) for p in self._all_sources()}
        if not (pending & in_box):
            return                   # 挪后的那几份已经被拿出框了
        got = getattr(self, "_sniff", None)
        if got is not None and got.path in pending:
            self._sniff = None       # 主文件那份缓存是「还没认」：让 `_sniff_of` 重判
        if self._source_path:
            self._show_source(self._source_path)

    def _sync_convert_choices(self) -> None:
        """按「框里放了什么、选了哪个目标」刷新两个框、确认按钮与那个入库按钮。

        放了文件却转不了：理由写进**页面底下那条提示条**（那是放文件、换格式这一下的结果）。
        框空着时什么都不写，确认按钮灰着、不带悬停说明（2026-09-28 铁律 12：灰着就是灰着；
        此前 2026-09-16「按钮灰着却不说为什么是最糟的那种」那条由铁律 12 取代）。
        """
        self._choices_ready = True
        target = self._current_target()
        # 能选哪几种做法由「目标 + 这份文件是什么」一起决定，所以每次刷新都重建一遍
        if not getattr(self, "_filling_options", False):
            self._filling_options = True
            try:
                self._fill_option_combo()
            finally:
                self._filling_options = False
        self._sync_template_box()
        why = self._refresh_confirm_state(target)
        has_table = bool(self._table_data and self._table_data.rows)
        btn = getattr(self, "_save_order_btn", None)
        if btn is not None:
            # 「存为本单料单」只在真有料单表时露出来：它是动作不是格式；岗位用不了「存进本单」的不摆（2026-11-02）
            btn.setVisible(has_table and getattr(self, "_save_allowed", True))
        self._sync_folder_btn()
        if why and (self._source_path or self._own_notes()):
            # 已经放了文件（或写了临时信息，2026-10-05）却转不了：把原因说出来
            self._note_blocked(why)
        else:
            # 能转了，或者框与临时信息都空了：上一句「转不了」撤掉（闲着的提示条是空的）
            self._clear_blocked_note()

    def _on_confirm(self) -> None:
        """确认转换。用到料单表的先弹逐格核对窗，核对过才真转。"""
        target = self._current_target()
        why = self._convert_blocked(target)
        if why:
            self._hint.setText(why)
            return
        option = self._current_option()
        box = self._plan_box()          # 判档、几份、有没有料单表：按点下去这一刻算
        # 选了页的 PDF 先抽成只有那几页的副本（2026-10-21），方向确认窗只问这几页
        self._prepare_pages()
        # **方向先确认，再转**（2026-09-18 用户拍板）：躺着的页转出来的表是转置的、
        # 数字可能是倒的，而防幻觉那道闸门拦不住——所以这一步在所有出口之前
        if not self._confirm_pdf_rotation(target):
            return
        self._log_convert(option)
        # 走哪条出口由 `bll/formats/planner.route` 定（2026-10-27 挪过去，网页版同一份；先后照原来这里一条一条判的）。
        # 框里不止一份时，只对一份的那几条捷径让开（料单表、图纸那两条），一律走内容那条路
        r = _planner.route(box, target, option)
        if r.kind == "text_ai":
            # 2026-09-22：让 qwen 按语义整理（分段文字 / Excel / Word），走「不指定版式」那条
            from bll.formats.any_export import export_content_as

            fmt, label = r.args
            self._run_export(export_content_as, label, multi=True, notes=True,
                             fmt=fmt, layout_key="")
        elif r.kind == "text_raw":
            self._export_text()
        elif r.kind == "dxf":
            name = _DXF_HANDLERS.get(r.args[0])
            if name == "_export_dxf" and not self._ensure_reviewed():
                return
            handler = getattr(self, name, None) if name else None
            if handler is None:
                # **静默 return 是这一页最糟的失败**：按钮亮着、点下去什么都不发生
                self._hint.setText(f"「{self._source_name or '这份文件'}」没有可用的转 DXF 做法。")
                return
            handler()
        elif r.kind == "drawing_render":
            # 图纸画成 PDF / 图片（2026-09-17）。大图要一两分钟，走后台线程 + 停止键
            self._export_drawing(*r.args)
        elif r.kind == "drawings_pdf":
            # 框里几份图纸转 PDF：先问分开转还是并成一份（2026-10-14）
            mode = self._ask_drawings_pdf_mode(len(self._drawing_sources()))
            if not mode:
                self._hint.setText("取消了，没有转。")
                return
            self._export_drawings_pdf(r.args[0], merge=mode == _MERGE)
        elif r.kind == "pdf_images":
            self._export_pdf_images()
        elif r.kind == "takeoff":
            self._export_takeoff()
        elif r.kind == "detail_takeoff":
            # 加工图（一片一张的详图）→ 员工那张玻璃尺寸表（2026-11-09 武清，零模型，`bll/formats/detail_takeoff`）
            self._export_detail_takeoff()
        elif r.kind == "sheet_index":
            # 一份图纸，或框里**全是**图纸（加工图 + 编号图一起出一份清单，图号对照才对得上）
            self._export_sheet_index()
        elif r.kind == "pdf_same":
            self._export_pdf_same()
        elif r.kind == "table":
            # 手上有核对过的料单表：**一律用它**，别再去问一遍模型（铁律 1；2026-09-16）
            if not self._ensure_reviewed():
                return
            tgt, opt = r.args
            if opt:
                self._export_scan_with_layout(tgt, opt)
            else:
                {"xlsx": self._export_xlsx, "pdf": self._export_pdf,
                 "docx": self._export_docx}[tgt]()
        elif r.kind == "content":
            # 合同 / 订单 / 对账单 / 「其他」回原文件让 qwen 填表单再套真模板；订货明细 + 带「原始表」的工作簿
            # 写进「最终表」；别的交给 qwen 整理
            self._export_content(*r.args)
        else:
            self._hint.setText(r.said)

    # ---- 逐格核对：平时不显示的那个窗口 ----

    def _ensure_review_dialog(self) -> QDialog:
        """原图在左、识别表在右，逐格核对、勾选无误的行。

        **为什么它还在**：用户说「不需要预览」，指的是这套东西不该常年占着页面。但
        「识别出来的数字不经人逐格核对就落地」是铁律 1/2/3 与 2026-08-27 视觉实测
        （6 个字段最好只对 1 个）一起顶着的防线——所以它从「页面的一半」变成
        「点确认时弹出来的一扇窗」，**一格都没少**：原图与表格仍然并排（2026-09-08 定的
        核对姿势，挤成上下就废了「对着图一格格看」），有 issue 的行仍然默认不勾。
        """
        if getattr(self, "_review_dlg", None) is not None:
            dlg = self._review_dlg
            # 这扇窗建一次留着用：这一页借进眼睛的小窗 / 还回来之后，要挂到眼下那个主人名下
            # （2026-09-25，见 `PageActivity.dialog_parent`）
            host = self.dialog_parent()
            if dlg.parentWidget() is not host:
                dlg.setParent(host, dlg.windowFlags())
            return dlg
        from bll.parsers.scan_table import COLUMNS
        from ui.widgets.image_viewer import ImageViewer
        from ui.widgets.table_menu import install_row_menu

        from ui.widgets.doc_viewer import size_to_screen

        dlg = QDialog(self.dialog_parent())
        dlg.setWindowTitle("逐格核对识别结果")
        # 2026-10-12 起撑满（人性化改动第 4 条）：原图那一半要看得清字，1100×680 里一张手机照片只剩一小块；
        # 不 exec 的那条路（离屏）按屏幕可用区减 40px 摆
        size_to_screen(dlg)
        dv = QVBoxLayout(dlg)
        # 抬头与下面那行问题清单都是**数据**（文件名、读出几行、自检查出的问题），objectName 给提示护栏认
        self._review_head = NoteLine("")
        self._review_head.setObjectName("formatReviewHead")
        dv.addWidget(self._review_head)

        inner = QSplitter(Qt.Orientation.Horizontal)
        inner.setChildrenCollapsible(False)
        # 原图能转、能缩、能画（对着照片核对数字时圈一下），工具条只摆这三组（2026-10-12）
        self._photo = ImageViewer(allow_fullscreen=True, tools=("rotate", "zoom", "pen"))
        inner.addWidget(self._photo)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(6)
        self._grid = QTableWidget(0, len(COLUMNS) + 1)
        self._grid.setHorizontalHeaderLabels(["入库", *[zh for _k, zh in COLUMNS]])
        self._grid.verticalHeader().setVisible(False)
        self._grid.setAlternatingRowColors(True)
        self._grid.horizontalHeader().setStretchLastSection(True)
        self._grid.itemChanged.connect(self._on_cell_edited)
        mark_table(self._grid)
        g_menu = install_row_menu(
            self._grid, kind="scan_row", label="识别行",
            row_getter=self._scan_row_dict,
            on_result=lambda t: self._hint.setText(t))
        g_menu.ask_ai.connect(self.ask_ai)
        rv.addWidget(self._grid, stretch=1)

        self._issues = NoteLine("")
        self._issues.setObjectName("formatReviewIssues")
        rv.addWidget(self._issues)
        inner.addWidget(right)
        inner.setStretchFactor(0, 2)
        inner.setStretchFactor(1, 3)
        dv.addWidget(inner, stretch=1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("用勾上的行转")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        dv.addWidget(buttons)
        self._review_dlg = dlg
        return dlg

    #: 会真的去读 PDF 内容的那几个目标。**转 DXF 不在里面**：矢量图纸转 CAD 那条
    #: 自己按 `/Rotate` 算坐标（`bll/dwg/pdf_vector._rotate_page`），再给它一份转过的
    #: 副本等于转两次。
    _ROTATE_TARGETS = ("text", "xlsx", "pdf", "docx", "image")

    def _confirm_pdf_rotation(self, target: str) -> bool:
        """转换之前，逐份 PDF 弹预览窗让人确认方向。人取消就返回 False（这一趟不转）。

        2026-09-18 用户：「很简单，pdf 在转换前给用户一个自动预览弹窗，让用户确定旋转就行。」
        起因是他报「pdf 有些时候如果没有旋转过就读不出来了」。

        **为什么值得每次都问一遍**（同日 21 个 agent 实测出来的）：一页横躺着的 PDF，
        pdfplumber 划出来的表会**整张转置**，其中一个躺向上每一格的字符串还是**倒着的**
        （93395.15 会变成 51.59339），而 `check_numbers` 那道防幻觉闸门**拦不住**
        ——倒过来的数本来就在原文里，回查必然查得到。转正之后一个数不差。
        所以这一下确认的不是「好不好看」，是**数对不对**。

        2026-10-14 起逐页：窗左边一列是所有页的缩略图，每一页各有自己的角度（`dlg.turns()`），
        `pdf_rotate.apply_turns` 把它们写进同一份副本；一页都没转就不生副本（同原先 `turn == 0`）。

        关掉走 `config/formats.yaml` 的 `pdf.confirm_rotation`（铁律 4）；
        离屏用例里 `_exec_dialogs=False`，不弹窗、按「不转」走，老用例逐字不变。
        """
        self._rotated = {}
        if target not in self._ROTATE_TARGETS or not self._ask_rotation_on():
            return True
        from bll.formats import pdf_rotate

        pdfs = [p for p in self._all_sources() if pdf_rotate.is_pdf(p)]
        if not pdfs or not self._exec_dialogs:
            return True
        from PySide6.QtWidgets import QDialog

        from ui.widgets.pdf_rotate_dialog import PdfRotateDialog

        said: list[str] = []
        for i, path in enumerate(pdfs, start=1):
            # 选了页的问的是只有那几页的副本（2026-10-21）；转正写进的也是它
            dlg = PdfRotateDialog(self._copy_of(self._paged, path) or path, index=i, total=len(pdfs),
                                  display_name=self._src_box.display_name(path),
                                  parent=self.dialog_parent())
            accepted = dlg.exec() == QDialog.DialogCode.Accepted
            # 每一页自己的角度（2026-10-14 逐页转）：{页序号: 顺时针度数}，没转的页不列
            turns = dlg.turns()
            # 窗挂在主窗口下面，不拆就一直留到退出（每一扇还记着几张预览图）；
            # 不用 WA_DeleteOnClose：上面还要在 exec 回来之后读 turns()
            dlg.deleteLater()
            if not accepted:
                self._hint.setText("这一次没转——你在方向确认那一步点了取消。")
                return False
            if not turns:
                continue
            base = self._copy_of(self._paged, path) or path
            out, why = pdf_rotate.apply_turns(base, turns)
            if str(out) != str(base):
                self._rotated[str(path)] = str(out)
            if why:
                said.append(f"{Path(path).name}：{why}")
        if said:
            self._hint.setText("　".join(said))
        return True

    # ---- 选页 / 选工作表（2026-10-21）----

    def _final_sheet_plan(self):
        """框里这一份是不是带「原始表」的工作簿（`final_sheet.detect`，只看表名）。不是 → None。"""
        if not self._source_path:
            return None
        try:
            from bll.formats import final_sheet

            return final_sheet.detect(self._source_path)
        except Exception:  # noqa: BLE001 - 判不出就当不是，照常走
            return None

    def _sheet_picks(self) -> dict:
        """框里每份 Excel 勾了哪几张表（要转的文件 + 当版式的空白表），交给后台线程套 `sheet_pick.only`。"""
        picks = dict(self._src_box.sheet_picks())
        tpl = getattr(self, "_tpl_box", None)
        if tpl is not None:
            picks.update(tpl.sheet_picks())
        return picks

    def _copy_of(self, table: dict, path: str) -> str:
        """`_paged` / `_rotated` 里这一份的副本。**按 `_pkey` 认**（2026-10-21 复核）：框里存的是规整过的反斜杠路径，
        「从电脑上选」与拖到页面上给的是正斜杠，主文件那几个出口拿 `_source_path` 去查——逐字查就查不中，选的页、
        转的正对转图片、照原样排版、转 DXF 全不生效，而且一句话都不说。"""
        if not path:
            return ""
        got = table.get(path)
        if got:
            return got
        key = self._pkey(path)
        return next((v for k, v in table.items() if self._pkey(k) == key), "")

    def _effective(self, path: str) -> str:
        """真拿去转的那一份：转正的副本 > 只有选中那几页的副本 > 原件。判档、计数、显示的名字一律仍看原件。"""
        return self._copy_of(self._rotated, path) or self._copy_of(self._paged, path) or path

    def _prepare_pages(self) -> None:
        """「确认转换」那一下：框里选了页的 PDF 各抽成一份只有那几页的副本（`pdf_rotate.pages_copy`）。
        抽不成的照整份转，并把那一句写上提示条（只转几页还是整份，人得知道）。"""
        self._paged = {}
        from bll.formats import pdf_rotate

        said: list[str] = []
        for path, pages in self._src_box.page_picks().items():
            out, why = pdf_rotate.pages_copy(path, pages, name=self._src_box.display_name(path))
            if str(out) != str(path):
                self._paged[str(path)] = str(out)
            elif why:
                said.append(f"{self._src_box.display_name(path)}：{why}")
        if said:
            self._hint.setText("　".join(said))

    def _on_source_picks_changed(self, path: str) -> None:
        """框里一份文件选的工作表 / 页变了。抽好的副本、转正的副本、找好的比例都是照原来那几页做的，作废；
        主文件是 Excel 就照新勾的那几张重读料单表（`_accept_source`，同重新放一次）。"""
        key = self._pkey(path)
        self._paged = {k: v for k, v in self._paged.items() if self._pkey(k) != key}
        self._rotated = {k: v for k, v in self._rotated.items() if self._pkey(k) != key}
        pend = self._pending_scale
        if pend and self._pkey(pend[0]) == key:
            self._pending_scale = None
            self._confirm_btn.setText("确认转换")
        if self._source_path and self._pkey(self._source_path) == key:
            got = self._sniff_of(self._source_path)
            if got is not None and got.kind in ("sheet", "csv"):
                self._accept_source(self._source_path, self._source_name, self._source_file_id)
                return
        self._sync_convert_choices()

    def _ask_rotation_on(self) -> bool:
        """要不要弹方向确认窗。**代码层缺省是弹**——升级上来的机器读不到新增的配置段
        （`bll/config` 命中第一份就整份返回、不与模板合并，这个坑本仓踩过三次），
        缺省不弹的话这个功能在那些机器上等于不存在，而且一句话都不会说。"""
        try:
            from bll.config import load_formats_config

            return bool(((load_formats_config() or {}).get("pdf") or {})
                        .get("confirm_rotation", True))
        except Exception:      # noqa: BLE001 - 配置读不出就按弹处理
            return True

    def _ensure_reviewed(self, doing: str = "转") -> bool:
        """这份识别件人核对过没有。没核对过就把核对窗弹出来；核对完才返回 True。

        同一份文件核对过一次，接着转第二种格式不再重复弹（`_reviewed_for` 记的就是这个）。
        `doing` 只管那两句话里的动词：「存为本单料单」也走这道闸门（P9），
        它被取消时要说「没有存」，不说「没有转」。
        """
        table = self._table_data
        if table is None:
            self._hint.setText("还没有料单表。")
            return False
        if self._reviewed_for != self._source_path:
            dlg = self._ensure_review_dialog()
            n_issues = sum(1 for r in table.detail_rows if r.issues)
            # 抬头只摆数据：哪份文件、读出了什么、自检查出几行（2026-09-28 铁律 12 删掉了后面
            # 「对着左边的原图逐格核对，把没问题的行勾上…」那句怎么核的说明）
            self._review_head.setText(
                f"{self._source_name or Path(self._source_path).name}：{table.note or ''}　"
                f"自检发现 {n_issues} 行有问题。")
            if self._exec_dialogs and dlg.exec() != QDialog.DialogCode.Accepted:
                self._hint.setText(f"取消了，没有{doing}。")
                return False
            self._reviewed_for = self._source_path
        if not any(r.selected for r in table.detail_rows):
            self._hint.setText(f"一行都没勾上，没有可{doing}的内容。")
            return False
        return True

    # ---- 右：转出来的文件 ----

    def _build_product_box(self) -> QWidget:
        from ui.widgets.file_drag_table import FileDragTable
        from ui.widgets.table_menu import install_row_menu

        box = QWidget()
        bv = QVBoxLayout(box)
        bv.setContentsMargins(0, 0, 0, 0)
        bv.setSpacing(6)
        # 转换队列（2026-10-21）：空着时整栏藏起来；摆在「转出来的文件」上面——转着的、排着的、转好了的
        # 一眼看得见，转好的那一条点一下就选中下面那张表里的那一份。它长在这一栏里，眼睛的整理小窗借这一栏时一起借走
        from ui.widgets.convert_queue import ConvertQueue

        self._queue = ConvertQueue(box)
        self._queue.clicked.connect(self._on_queue_clicked)
        self._queue.activated.connect(self._on_queue_activated)
        self._queue.menu_requested.connect(self._on_queue_menu)
        bv.addWidget(self._queue)
        title = QLabel("转出来的文件")
        title.setProperty("class", "infoText")
        title.setWordWrap(True)
        bv.addWidget(title)

        self._products = FileDragTable(0, 3)
        mark_anchor(self._products, "products")     # 新手引导的锚
        self._products.setHorizontalHeaderLabels(list(_ft.PRODUCT_COLUMNS))
        # 怎么用这一栏（双击打开、按住拖走、选中存进本单）一句不写（2026-09-28 铁律 12）
        self._products.verticalHeader().setVisible(False)
        self._products.setAlternatingRowColors(True)
        self._products.horizontalHeader().setStretchLastSection(True)
        # 2026-11-14 用户「输出一多，用户就不知道哪个文件是最新的，而输出的时候文件名字往往显示不全，文件的前几个字又同质化严重」：
        # 最新的排最上面、最新那一批加粗；「时间」只写时分秒（量着字宽给），「格式」给一个固定宽，剩下的全给文件名；
        # 放不下的从中间省略（开头是日期与客户、结尾是「_2」与后缀，两头都要看得见），全名在悬停（`_refresh_product_cells`）
        from PySide6.QtWidgets import QHeaderView

        from bll.widgets.theme import T

        head = self._products.horizontalHeader()
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        head.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        self._products.setColumnWidth(1, T.px(96))
        self._products.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self._product_batch = 0          # 不是从队里落进来的那几份（「存为本单料单」、用例直接调出口），一次一批
        self._products.itemDoubleClicked.connect(self._on_product_double_clicked)
        mark_table(self._products)
        self._product_rows: list[dict] = []
        p_menu = install_row_menu(
            self._products, kind="file", label="转出来的文件",
            row_getter=lambda i: self._product_rows[i] if 0 <= i < len(self._product_rows) else None,
            on_result=lambda t: self._hint.setText(t),
            extra=self._product_menu_extra)
        p_menu.ask_ai.connect(self.ask_ai)
        bv.addWidget(self._products, stretch=1)

        # 「修改」「改名」（2026-11-23 用户：「在整理界面可以直接修改输出的文件，包括文件名，然后在保存的时候可以直接把
        # 修改好的文件存进云文件夹」）：打在选中的那一份上（右栏只有一份时不用选）。「修改」= Excel 在应用里的 Excel 页改
        # （保存时回传到库里登记着它的那一行）、别的格式交给电脑上的程序；「改名」只换名字、后缀不动。双击一行也是「修改」，
        # 右键里同样有这两项，外加「从列表里拿掉」（`_product_menu_extra`）。改过的再点「存进文件夹」存的就是改过的那一份
        # ——库里登记过它就换成新的，不多出一行（`to_folder._put_products`）
        self._edit_btn = QPushButton(_ft.PRODUCT_EDIT)
        self._edit_btn.setObjectName("formatProductEdit")
        set_btn_role(self._edit_btn, "outline")
        self._edit_btn.clicked.connect(lambda _=False: self.edit_product())
        self._rename_btn = QPushButton(_ft.PRODUCT_RENAME)
        self._rename_btn.setObjectName("formatProductRename")
        set_btn_role(self._rename_btn, "outline")
        self._rename_btn.clicked.connect(lambda _=False: self.rename_product())
        tools = QHBoxLayout()
        tools.setContentsMargins(0, 0, 0, 0)
        tools.setSpacing(6)
        tools.addWidget(self._edit_btn, stretch=1)
        tools.addWidget(self._rename_btn, stretch=1)
        bv.addLayout(tools)

        # 「存进文件夹」（2026-11-23 用户：「整理功能里面只显示一个“存进文件夹”按钮，默认存储所有页面上的文件（如果已经转出来了
        # 文件就一起存储，没转出来就只存储放进去的文件），现在是页面中间下方有一个，输出文件的框里面也有一个」）：
        # 中间那颗「放进云文件夹」（2026-11-02）与这里的「存进云文件夹」（2026-11-17）并成这一颗——「要转的文件」框里的全部文件
        # 与「转出来的文件」里的全部文件一起存进同一个云文件夹（`to_folder.put_all_into_folder`）。点了弹三项：
        # 存进本单 / 存进已有文件夹 / 新建文件夹（`show_folder_menu`，摆哪几项只在 `format_text.products_folder_menu`）。
        # 手工 QMenu 不用 setMenu：Qt 会在按钮上画三角箭头（铁律 5，同首页「收入文件夹」）。
        # 不灰（只在上一趟还在存时灰）：页面上一份文件都没有时点了说一句结果
        self._folder_btn = QPushButton(_ft.SAVE_TO_FOLDER)
        self._folder_btn.setObjectName("formatSaveToFolder")
        set_btn_role(self._folder_btn, "outline")    # 同原先中间那颗「放进云文件夹」；主色的灰着看不出来（存的那一趟它灰着）
        self._folder_btn.clicked.connect(lambda _=False: self.show_folder_menu())
        # 原先下面还摞着一颗「录入 ERP」（2026-11-19，给 ERP 助手插件存待录入单）；插件 2026-12-08 弃用、12-09 删了
        bv.addWidget(self._folder_btn)
        return box

    def build_folder_menu(self):
        """「存进文件夹」那三项：存进本单（当前单；没有当前单时灰着，不说为什么）/ 存进已有文件夹（挑一单）/
        新建文件夹（填几格再存）。岗位用不了「存进本单」、不能新建的人那一项不摆。
        页面上一份文件都没有也照建（点了只说一句）。"""
        from PySide6.QtWidgets import QMenu

        from bll.formats.to_folder import can_new_folder

        menu = QMenu(self.dialog_parent())
        acts = {"order": self._save_to_current,
                "existing": lambda: self._on_save_to_folder("existing"),
                "new": lambda: self._on_save_to_folder("new")}
        for key, label in _ft.products_folder_menu(can_save=getattr(self, "_save_allowed", True),
                                                   can_new=can_new_folder()):
            act = menu.addAction(label)
            act.triggered.connect(lambda _=False, k=key: acts[k]())
            if key == "order":
                act.setEnabled(self.order_context().get("order_id") is not None)
        return menu

    def show_folder_menu(self, pos=None):
        """在 `pos`（全局坐标；不给就在那颗键左下角）弹「存进文件夹」那三项。**进了 `main.py --selftest` 的菜单闸门**。
        离屏用例只建不弹（建出来就算数）。"""
        menu = self.build_folder_menu()
        if self._exec_dialogs:
            if pos is None:
                btn = self._folder_btn
                pos = btn.mapToGlobal(btn.rect().bottomLeft())
            menu.exec(pos)
            menu.deleteLater()
        return menu

    # ---- 「存进文件夹」（2026-11-23：框里的文件与转出来的文件一起存；原 11-02「放进云文件夹」+ 11-17「存进云文件夹」） ----

    def _sync_folder_btn(self) -> None:
        """「存进文件夹」那颗：只在上一趟还在存（或还在列文件夹）时灰着；页面上没有文件时不灰（点了说一句结果）。"""
        btn = getattr(self, "_folder_btn", None)
        if btn is None:
            return
        try:
            btn.setEnabled(not self._packing)
        except RuntimeError:
            pass                                 # 页面已经没了（关主窗口时）

    def _box_files(self) -> list:
        """框里的全部文件（临时信息那段字不算）：路径、原名、库里的编号（本机文件是 None）。"""
        from bll.formats.to_folder import BoxFile

        return [BoxFile(path=str(p), name=self._src_box.display_name(p), file_id=self._file_id_of(p))
                for p in self._src_box.paths()]

    @staticmethod
    def _stamp_of(path: str):
        """这一份此刻的样子（改动时间、大小）：存进文件夹那一刻记一份，之后对一对就知道人改过没有。读不了回 None。"""
        try:
            st = Path(path).stat()
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def _products_to_store(self, order_id) -> list:
        """「转出来的文件」里这一趟要存的：全部。只有早先存进了**别的**文件夹、之后又没改过的不算——它已经在它那个
        文件夹里（库里一份只归一单，再存只会多一句「没有挪」）。`order_id` = 这一趟存进哪一单（新建一单时是 None）。
        改过名的带上原来叫过的路径（`Made.was`），库里按它认回登记着的那一行。"""
        from bll.formats.to_folder import Made

        out = []
        for r in self._product_rows:
            path = str(r.get("src_path") or "")
            if not path:
                continue
            stored = r.get("stored")
            if (isinstance(stored, dict) and stored.get("order_id") != order_id
                    and stored.get("path") == path and stored.get("stamp") == self._stamp_of(path)):
                continue
            out.append(Made(path=path, doc_kind=str(r.get("doc_kind") or "export"), name=Path(path).name,
                            was=list(r.get("was") or ())))
        return out

    def _save_to_current(self) -> str:
        """「存进本单」：页面上的全部文件（框里的 + 转出来的）存进当前单（资源页开着的、或别处点名钉在这一页上的那一单）。"""
        if self._packing:
            said = _ft.SAVE_BUSY
            self._hint.setText(said)
            return said
        oid = self.order_context().get("order_id")
        if oid is None:
            # 文件不会替人归到一个编出来的单上——没锁定就不存
            said = f"{_NO_CURRENT.rstrip('。')}，没有存进文件夹。"
            self._hint.setText(said)
            return said
        return self._store_all(order_id=int(oid))

    def _on_save_to_folder(self, how: str = "existing") -> str:
        """「存进已有文件夹」（`how="existing"`，挑一单）/「新建文件夹」（`how="new"`，填几格）：页面上的全部文件
        （「要转的文件」框里的 + 「转出来的文件」里的）存进那一单。返回中文一句话（也写进提示条）。"""
        if self._packing:
            said = _ft.SAVE_BUSY
            self._hint.setText(said)
            return said
        if not self._src_box.paths() and not self._product_rows:
            said = _ft.SAVE_NOTHING
            self._hint.setText(said)
            return said
        self._folder_prefill = self._prefill_for_page()
        return self._list_folders(self._store_all, how=how)

    def _prefill_for_page(self) -> dict:
        """新建那一扇的预填：这一趟要存的那几份转出来的单据真印出去的客户与交货日期（`to_folder.new_folder_prefill`，
        几份说法不一样的那一格空着——两拨并成一张单子算一次，2026-11-23）。"""
        from bll.formats.to_folder import new_folder_prefill

        want = {self._pkey(m.path) for m in self._products_to_store(None)}
        return new_folder_prefill([r.get("erp") for r in self._product_rows
                                   if self._pkey(str(r.get("src_path") or "")) in want])

    def _store_all(self, *, order_id: int | None = None, new_order: dict | None = None) -> str:
        """挑定了（或就是当前单）：页面上此刻的全部文件存进去——框里的照「放进云文件夹」（本机文件导入、库里的散件归过来），
        转出来的按各自的单据类型登记并上云、改过的换成新的（`to_folder.put_all_into_folder`）。两样都空就不存。"""
        files = self._box_files()
        made = self._products_to_store(order_id)
        if not files and not made:
            said = _ft.SAVE_NOTHING
            self._hint.setText(said)
            return said
        sheets = dict(self._src_box.sheet_picks())   # 框里每份 Excel 勾了哪几张表，解析时只读那几张

        def work(conn, report):
            from bll.formats import to_folder

            fn = to_folder.put_all_into_folder    # 调用那一刻才取，用例 monkeypatch 得进来
            return fn(conn, files, made, order_id=order_id, new_order=new_order, sheets=sheets, progress=report)

        return self._run_into_folder(work, label=_ft.SAVE_VERB, started=_ft.save_started(len(files) + len(made)))

    def _mark_stored(self, got) -> None:
        """存完了：进了那一单的那几份转出来的文件各记一笔——哪一单、库里的编号、那一刻的样子（之后对得出人又改过没有）；
        改名之前叫过的路径用完了（库里那一行已经换成现在的名字）。"""
        order = getattr(got, "order", None) or {}
        ids = getattr(got, "product_ids", None) or {}
        oid = order.get("order_id")
        if oid is None or not ids:
            return
        by_key = {self._pkey(str(p)): fid for p, fid in ids.items()}
        for r in self._product_rows:
            path = str(r.get("src_path") or "")
            fid = by_key.get(self._pkey(path))
            if fid is None:
                continue
            r["file_id"] = int(fid)
            r["stored"] = {"order_id": int(oid), "path": path, "stamp": self._stamp_of(path)}
            r["was"] = []

    def _list_folders(self, act, how: str = "existing") -> str:
        """先在后台列订单文件夹与客户名册（连库不卡界面），回来弹挑文件夹那一扇（`_on_folders_listed`），
        挑定了交给 `act(order_id=…)` 或 `act(new_order=…)`。`how`：`existing` = 只挑一单；`new` = 只填新建那几格
        （「存进文件夹」菜单里那两项）。返回中文一句话。"""
        from activity import upload_tasks

        def job(conn, _report):
            from bll.formats.to_folder import can_new_folder
            from bll.store import customer_overview, order_ops

            orders = order_ops.orders_for_selector(conn, []) if how != "new" else []
            customers = list(customer_overview.customer_choices(conn)) if how != "existing" else []
            # 岗位用不了「新建订单」、只看标过「信息收集完全」的文件夹的账号不能新建（`order_ops.create_order` 那道闸）：那颗键不摆
            return {"orders": orders, "customers": customers, "can_new": can_new_folder()}, "", True

        outcome: list = []

        def on_done(payload, said, ok):
            try:
                self._packing = False            # 列回来了：弹窗是模态的，不会再点出第二扇
                self._sync_folder_btn()
            except RuntimeError:
                return                           # 页面已经没了（关主窗口时）
            if not ok or not isinstance(payload, dict):
                # 列不出来不等于没有单：说真原因（`said` 是任务交回的中文原因）
                text = _ft.to_folder_list_failed(str(said or "").strip() or _ft.SAVE_CANCELLED)
                self._hint.setText(text)
                outcome.append(text)
                return
            outcome.append(self._on_folders_listed(payload, act, how))

        # 从点下去到列回来这一会儿键就灰着：连点两下不会列两趟、弹两扇
        self._packing = True
        self._sync_folder_btn()
        upload_tasks.run_task(self, job, label="正在列订单文件夹", on_done=on_done,
                              transfer=False, ask_on_quit=False)
        if outcome:                              # 当场跑完了（SYNC）
            return outcome[0]
        return ""

    def _on_folders_listed(self, payload: dict, act=None, how: str = "existing") -> str:
        """订单文件夹列回来了：挑一单（`how="existing"`）或直接填新建那几格（`how="new"`），定了交给 `act`
        （缺省 = 存页面上的全部文件）。返回中文一句话。"""
        act = act or self._store_all
        if how == "new":
            got, oid = ("new", None) if bool(payload.get("can_new")) else ("cancel", None)
        else:
            current = self.order_context().get("order_id")
            got, oid = self._ask_folder(list(payload.get("orders") or ()), current)
        if got == "picked" and oid is not None:
            return act(order_id=int(oid))
        if got == "new":
            fields = self._ask_new_folder(list(payload.get("customers") or ()))
            if fields is not None:
                return act(new_order=fields)
        said = _ft.SAVE_CANCELLED
        self._hint.setText(said)
        return said

    def _ask_folder(self, orders: list, current) -> tuple[str, int | None]:
        """挑一单：`("picked", id)` 挑了已有的；`("cancel", None)` 取消。
        当前单（资源页开着的、或别处点名钉在这一页上的）先高亮着。离屏用例不弹窗，当取消。"""
        if not self._exec_dialogs:
            return "cancel", None
        from ui.widgets.order_picker_dialog import OrderPickerDialog

        try:
            cur = int(current) if current is not None else None
        except (TypeError, ValueError):
            cur = None
        dlg = OrderPickerDialog(orders, self.dialog_parent(), title=_ft.TO_FOLDER_TITLE,
                                confirm_text=_ft.TO_FOLDER_CONFIRM, current_id=cur)
        try:
            if not dlg.exec():
                return "cancel", None
            chosen = dlg.chosen() or {}
            try:
                return "picked", int(chosen["id"])
            except (KeyError, TypeError, ValueError):
                return "cancel", None
        finally:
            dlg.deleteLater()

    def _ask_new_folder(self, customers: list) -> dict | None:
        """新建一单的那几格（同资源页「新建订单」那一扇）。取消 / 离屏用例回 None。
        转格式时填过的客户与交货日期先填好（`_folder_prefill`，点下去那一刻算的；2026-11-23），人照样能改。"""
        if not self._exec_dialogs:
            return None
        from ui.widgets.new_order_dialog import NewOrderDialog

        pre = dict(self._folder_prefill or {})
        dlg = NewOrderDialog(self.dialog_parent(), title=_ft.NEW_FOLDER_TITLE, confirm_text=_ft.NEW_FOLDER_CREATE,
                             customers=customers, customer=str(pre.get("customer") or ""),
                             delivery_date=str(pre.get("delivery_date") or ""))
        try:
            return dlg.values() if dlg.exec() else None
        finally:
            dlg.deleteLater()

    def _run_into_folder(self, work, *, label: str, started: str) -> str:
        """`work(conn, report)` 交回一个 `to_folder.Packed`，在后台跑；跑着时那颗键灰着。
        成了把那一单钉成这一页的当前单（之后「存进本单」也存进它，右上角那一行跟着换）、转出来的那几份记下存到了哪儿
        （`_mark_stored`）。返回中文一句话。"""
        from activity import upload_tasks

        self._packing = True
        self._sync_folder_btn()

        def job(conn, report):
            got = work(conn, report)
            return got, got.said, bool(got.ok)

        outcome: list = []

        def on_done(got, said, ok):
            try:
                self._packing = False
                self._sync_folder_btn()
                self._hint.setText(said)
            except RuntimeError:
                return                           # 页面已经没了（关主窗口时）
            outcome.append(said)
            order = getattr(got, "order", None)
            if ok and isinstance(order, dict) and order.get("order_id") is not None:
                self._mark_stored(got)
                base = PageActivity.order_context(self).get("order_id")
                self._pinned_order = (base, dict(order))
                self._sync_context()
                self.notify_stage_changed()     # 库里多了文件（也可能多了一单）：首页、资源页、角标重算

        upload_tasks.run_task(self, job, label=label, on_done=on_done)
        if outcome:                              # 当场跑完了（SYNC）
            return outcome[0]
        self._hint.setText(started)
        return started

    def _load_scan_draft(self, path: str) -> bool:
        """这份文件导入时识别过、存了草稿（`bll/formats/scan_draft`，2026-11-21）：摆进逐格核对表。

        没草稿回 False，照旧只收进「要转的文件」。原图也摆上（扫描件 PDF 渲第 1 页），核对窗里才有的对。
        """
        from bll.formats import scan_draft
        from bll.store import db

        try:
            conn = db.connect()
        except OSError:
            return False
        try:
            table = scan_draft.load_for(conn, path, file_id=self._source_file_id)
        finally:
            conn.close()
        if table is None:
            return False
        if self._sniff.kind != "image":
            from bll.formats.content import first_page_png

            png, _why = first_page_png(path)
            if png:
                pix = QPixmap()
                pix.loadFromData(png)
                if not pix.isNull():
                    self._photo.set_pixmap(pix)
        self._table_data = table
        self._sheet_table = None          # 不是 Excel 逐格读出来的：复检按视觉识别口径（`_table_verbatim`）
        self._reviewed_for = ""           # 还没逐格核对过，点「存为本单料单」先弹核对窗
        self._fill_grid()
        return True

    def _clear_scan_draft(self) -> None:
        """核对完存成本单料单了：这份文件的识别草稿清掉（2026-11-21）。认不出编号就不动。"""
        from bll.formats import scan_draft
        from bll.store import db

        try:
            conn = db.connect()
        except OSError:
            return
        try:
            scan_draft.delete_for(conn, self._source_path, file_id=self._source_file_id)
        finally:
            conn.close()

    def _read_sheet_path(self, path: str, shown: str = "") -> str:
        """Excel 料单 / 合同表体 → 识别表（数逐格取自原件；bll/parsers/sheet_scan）。

        2026-09-16 用户「xls 需要能提取内容啊，需要能从 xls 转格式啊」。值是逐格读出来的原文，
        没问题的行已在 bll 里勾上；有问题的行（编号重复、算术对不上）留给核对窗处理——
        全都没问题就不弹核对窗（`_reviewed_for` 直接记上），让人再逐行点一遍勾是把人当校验器用。
        这张表之后改一格，复检照这条路的口径跑（`_table_verbatim`，2026-10-04）。

        2026-12-15 起读法经 `bll/formats/column_map`：没记过的客户表头要问一次模型（打网）、记下的表头在公司库里，
        所以挪到后台（`upload_tasks.run_task`，界面线程上不连库、不调模型）。测试缝 `SYNC` 当场跑完、返回那一句；
        真在线程上跑时返回空串，读完由 `on_done` 摆表、写提示条。读的时候框里换了文件（或同一份又放了一次）就不摆旧的。
        """
        from activity import upload_tasks
        from bll.formats import sheet_pick
        from bll.parsers.sheet_scan import read_sheet_table

        self._source_path = path
        self._table_data = None
        self._sheet_table = None
        self._reviewed_for = ""
        self._photo.clear()
        self._grid.setRowCount(0)
        self._show_source(path)
        picks = self._sheet_picks()
        shown = shown or self._source_name or Path(path).name
        self._sheet_reads += 1
        seq = self._sheet_reads
        outcome: list[str] = []

        def job(conn, _report):
            with sheet_pick.only(picks):      # 只读框里勾上的那几张表（2026-10-21）
                table = read_sheet_table(path, conn=conn)
            conn.commit()                     # 认过的客户表头（`column_map`）随这一笔落库
            return table, "", True

        def on_done(table, said, ok):
            try:
                if seq != self._sheet_reads or self._source_path != path:
                    return                    # 读的时候换了文件
                if not ok or not hasattr(table, "rows"):
                    text = f"{shown}：{said}" if said else ""
                    self._hint.setText(text)
                    outcome.append(text)
                    return
                self._sheet_table = table
                self._table_data = table
                self._fill_grid()
                # 只说读出了什么（2026-09-28 铁律 12 删掉了后面「在「转成什么格式」里选…点「确认转换」…」）。
                # 有几行有问题 `table.note` 里已经写着（sheet_scan 的「自检 N 行有问题」），这里不再接一遍
                text = f"{shown}：{table.note}"
                if not table.rows:
                    self._hint.setText(text)
                else:
                    if not any(r.issues for r in table.detail_rows):
                        self._reviewed_for = path
                    self._say_result(text)
                outcome.append(text)
            except RuntimeError:
                return                        # 页面已经没了（关主窗口时）

        upload_tasks.run_task(self, job, label="正在读表", on_done=on_done, transfer=False, ask_on_quit=False)
        return outcome[0] if outcome else ""

    def _fill_grid(self) -> None:
        from bll.parsers.scan_table import COLUMNS

        table = self._table_data
        self._grid.blockSignals(True)
        try:
            rows = table.detail_rows if table else []
            self._grid.setRowCount(len(rows))
            # 格子上的悬停是**数据**：这一行自检查出来的问题原文（铁律 12 放行的那一类，不是用法说明）
            for i, row in enumerate(rows):
                check = QTableWidgetItem()
                check.setFlags(Qt.ItemFlag.ItemIsUserCheckable
                               | Qt.ItemFlag.ItemIsEnabled)
                check.setCheckState(Qt.CheckState.Checked if row.selected
                                    else Qt.CheckState.Unchecked)
                if row.issues:
                    item_data_tip(check, "；".join(row.issues))
                self._grid.setItem(i, _CHECK_COL, check)
                for c, (key, _zh) in enumerate(COLUMNS, start=1):
                    item = QTableWidgetItem(row.get(key))
                    if row.issues:
                        item_data_tip(item, "；".join(row.issues))
                    self._grid.setItem(i, c, item)
            self._grid.resizeColumnsToContents()
        finally:
            self._grid.blockSignals(False)
        self._sync_issue_label()
        self._sync_convert_choices()

    @property
    def _table_verbatim(self) -> bool:
        """表格里摆的这张是不是 Excel 逐格读出来的（`_read_sheet_path`，2026-10-04 第五波合并）。

        **按对象认，不另记一个布尔**：给 `_table_data` 赋值的地方有七八处（换文件、清框、识别回来……），
        另记一个布尔就得处处记得改回去；漏一处，就会拿 Excel 那条路的口径（编号为空不算问题、不做库内比对）
        去复检一张视觉识别出来的表——那是放宽视觉护栏。按对象认，换成别的表、清空都自然不算。
        """
        return self._table_data is not None and self._table_data is self._sheet_table

    def _on_cell_edited(self, item: QTableWidgetItem) -> None:
        """人工改格/勾选 → 回写 ScanTable → 重跑自检（规则 > AI，改完当场复检）。"""
        from bll.parsers.scan_table import COLUMNS
        from bll.parsers.scan_selfcheck import selfcheck
        from bll.store import db

        table = self._table_data
        if table is None:
            return
        rows = table.detail_rows
        r = item.row()
        if not (0 <= r < len(rows)):
            return
        row = rows[r]
        if item.column() == _CHECK_COL:
            wanted = item.checkState() == Qt.CheckState.Checked
            if wanted and row.issues:
                # 有问题的行不许勾——先改好，自检过了才放行
                self._grid.blockSignals(True)
                item.setCheckState(Qt.CheckState.Unchecked)
                self._grid.blockSignals(False)
                self._hint.setText("这一行还有问题没解决：" + "；".join(row.issues))
                return
            row.selected = wanted
            self._sync_convert_choices()
            return

        key = COLUMNS[item.column() - 1][0]
        from bll.parsers.scan_table import ScanCell

        cell = row.cells.get(key)
        if cell is None:
            cell = ScanCell(key=key)
            row.cells[key] = cell
        cell.raw = item.text()
        if self._table_verbatim:
            # Excel 逐格读出来的表：复检照读进来时那条路跑（`sheet_scan` 用的就是 verbatim=True）——编号为空
            # 不算问题、不做库内比对、面积按核对规则的容差，也就不用在界面线程上开库（2026-10-04 第五波合并：
            # 原先这里一律按视觉识别那条路复检，厂里订单版首列本来就空的编号被标「没读出来」、整行勾掉）
            selfcheck(table, verbatim=True)
            self._fill_grid()
            return
        try:
            conn = db.connect()
            try:
                selfcheck(table, conn=conn)
            finally:
                conn.close()
        except OSError as exc:
            # 没库也自检（算术/量纲那几条不靠库），但要说清词典那几条没跑（2026-09-15）
            selfcheck(table)
            self._hint.setText(f"这次自检没用上库里的词典（打不开数据库：{errtext.said(exc)}），只查了算术与量纲。")
        self._fill_grid()

    def _sync_issue_label(self) -> None:
        table = self._table_data
        if table is None:
            self._issues.setText("")
            return
        bits = list(table.issues)
        for row in table.detail_rows:
            for issue in row.issues:
                bits.append(f"第 {row.index + 1} 行：{issue}")
        self._issues.setText("；".join(bits[:8]) + ("…" if len(bits) > 8 else ""))

    def _convert_blocked(self, target: str) -> str:
        """这个目标现在能不能转。能转返回空串，不能转返回中文原因（铁律 6）。

        判据在 `bll/formats/planner.convert_blocked`（2026-10-27 挪过去，网页版同一份）：一律按内容判、不看后缀
        （2026-09-16 用户「不要让后缀影响功能」）；转着的时候不拦（2026-10-21 起再点一次就排进队），只有找比例那一下要等；
        原因只说原因（2026-09-28 铁律 12）。这句话也回给 AI（`apply_params` 的「没有开始转：…」），同一句，不另写一份。
        """
        return _planner.convert_blocked(self._plan_box(), target, self._current_option())

    def _notes_only_blocked(self, target: str) -> str:
        """框里一份文件都没有、只写了临时信息时，这个目标能不能转（2026-10-05，判据在 `planner.notes_only_blocked`）。"""
        return _planner.notes_only_blocked(self._plan_box(), target, self._current_option())

    def _can_convert_pdf(self, src: str) -> tuple[bool, str]:
        """`exporters.can_convert_pdf` 记一次：同一份文件（路径 + 改动时间 + 大小）不再重判。

        这道闸每刷新一次界面就要问一遍（点确认、换目标、转完收尾各一次），稠密图纸上一次要
        0.25～0.3 秒，全在界面线程上（2026-10-04 F7-6 实测：DXF 挪进线程之后剩下的就是它）。
        文件一改改动时间就变，自然重判。
        """
        from bll import pdfium_guard
        from bll.dwg.pdf_classify import load_params

        stamp = _file_stamp(src)
        # 键里带上 dwg.yaml 里那几格判据（铁律 4：改完即生效）；load_params 走 bll.config 的
        # 按改动时间缓存，几乎不花时间
        try:
            params = tuple(sorted(load_params().items()))
        except Exception:      # noqa: BLE001 - 读不出判据就不记，每次照判
            params = None
        key = (src, stamp, params)
        memo = getattr(self, "_pdf_ok_memo", None)
        if stamp is not None and params is not None and memo is not None and memo[0] == key:
            return memo[1]
        from bll.formats.exporters import can_convert_pdf

        with pdfium_guard.try_hold(pdfium_guard.GUI_TRY_S) as ok:
            if not ok:
                # 后台正拿着 pdfium（bll/pdfium_guard）：不判、不记；记进挪后的那一串，
                # 那条活放手时 `_resniff_deferred` 重刷这一页（闸门跟着重算）
                if getattr(self, "_sniff_deferred", None) is None:
                    self._sniff_deferred = set()
                self._sniff_deferred.add(str(src))
                self._arm_resniff_retry()
                return False, "后台正在处理 PDF，这一份还没判。"
            got = can_convert_pdf(src)
        # **只记「能转」**：转不了的里面有一时打不开（还在写、被占着）这种，记下来就一直判成转不了
        if stamp is not None and params is not None and got[0]:
            self._pdf_ok_memo = (key, got)
        return got

    # ---- 三栏的交互：选文件 / 点确认转 / 产物清单 ----

    def _show_source(self, path: str) -> None:
        """换了源文件：把左边那个框从「正在读…」改成读出来的结果，再刷新中间那两格。

        文件名由左边那个框自己显示（`CheckDropBox` 列的就是框里装着什么），
        这里不再另摆一个标签——两处显示同一件事，迟早有一处忘了更新。

        **「正在读…」那句必须有人来收**（2026-09-16 截图看到的）：放文件那一刻框自己写上
        「1 份文件，正在读…」，而这一页判档只要几十毫秒、判完从没改回来，于是那句橙字
        一直挂着。人看见的是「它还在读」，其实早就读完了（铁律 3/6：屏幕上不许挂假话）。

        **框里有几份就列几份**（2026-09-18 用户报「我没法把两个文件同时放进转化框，
        也没法分别放进，就算后台放进了，也没显示放进去了」）：这一句原先写死
        `set_result("1 份文件：…", [(这一份, …)])`，而 `set_result` 会先 `clear()` 再摆
        ——于是**后台明明收了两份，列表被重建成只剩最后那一份、状态还写着「1 份文件」**。
        那是 09-16 框只收一份时写的，09-18 把框放开成多份时漏了这一处：
        收文件那一侧改了、显示这一侧没跟着改，人看到的就是「没放进去」。
        （同一族教训：判档改了读的那侧也要跟着改。）
        """
        paths = self._all_sources() or ([path] if path else [])
        if not paths:
            self._sync_convert_choices()
            return
        entries: list[tuple[str, str]] = []
        for p in paths:
            got = self._sniff_of(p) if p == self._source_path else self._sniff_one(p)
            if got is None:
                said = ""
            else:
                said = got.zh if got.kind != "unknown" else (got.why or "这种文件还不会读")
            # 传路径：名字由框自己按登记的原名翻（`display_name`，2026-09-27 起 `set_result` 收路径）
            entries.append((p, said))
        if len(entries) == 1:
            state = f"1 份文件：{entries[0][1]}" if entries[0][1] else "1 份文件"
        else:
            # 只写几份（数据）。原先接着「，一起转成一份」——那是在讲转换会怎么做，
            # 而且对转 DXF / 转图片是假话（那两条一次只转一份，放几份就拦住）
            state = f"{len(entries)} 份文件"
        self._src_box.set_result(state, entries)
        self._sync_convert_choices()

    def _sniff_one(self, path: str):
        """判一份**不是主文件**的档，只为在框里显示它是什么。

        不走 `_sniff_of` 的那份缓存——那份缓存记的是主文件，拿它去判别的文件会把
        主文件的判档结果冲掉（下一次 `_convert_blocked` 就按错的档拦人）。
        """
        try:
            return self._sniff_guarded(path)
        except Exception:      # noqa: BLE001 - 判不出就只显示文件名，不该拦住这一页
            return None

    def _db_or_why(self):
        """落单据那一步（`_on_doc_planned`）用：返回 (conn 或 None, 连不上的原因)。
        转 DXF 那几条 2026-10-04 起走 `_ExportWorker`，连库与「没登记进档案」那句话在 `_export_job` 里。"""
        from bll.store import db

        try:
            return db.connect(), ""
        except OSError as exc:
            return None, errtext.said(exc)

    # ---- 转 DXF：一律在后台线程里转（2026-10-04 卡顿排查 F7-6） ----

    def _run_dxf(self, fn, label: str, *, need_src: bool = True, **kwargs) -> bool:
        """起一条转 DXF 的后台活。起了（或测试里当场转完）返回 True。

        **交给出口的是原件，不是转正的副本**（`_ROTATE_TARGETS` 里没有 dxf）：矢量图纸那条自己
        按 `/Rotate` 算坐标，再给它一份转过的副本就是转两次——所以这里不走 `_run_export`
        那一处替换。
        """
        if getattr(self, "_closing", False):
            return False             # 正在退出：不再起新的后台活（stop_workers 之后）
        src = self._source_path
        if need_src and not src:
            return False
        src = self._copy_of(self._paged, src) or src   # 选了页的 PDF 只转那几页（2026-10-21）；转正的副本照旧不给它
        # 转 DXF 只认文件：框底下写着临时信息时，结果那句后面说一次没用上（2026-10-05）
        unused = bool(self._own_notes())
        # 排进队（2026-10-21）：开跑要用的这一刻全装进任务里，开跑时不再读页面
        job = self._new_job("dxf", label, fn=fn, params={
            "fn": fn, "src": src, "kwargs": dict(kwargs), "unused": unused,
            "sheets": self._sheet_picks(), "busy_text": "正在转 DXF……"})
        return self._submit(job)

    def _on_dxf_done(self, path: str, said: str, label: str) -> None:
        """转 DXF 那几条共用的收尾：结果写提示条，产物进右栏。

        出口自己按 `export` 登记过档案（`register_export`），右栏同一个码（交付阶段数的就是它）；
        连不上库时那句「这份产物没登记进档案：…」由 `_export_job` 统一接上，只有一种说法。
        """
        if getattr(self, "_closing", False):
            return                   # 正在退出：排队送到的结果不再登记产物（同 _on_export_done）
        self._hint.setText(said)
        self._show_handoff_note()
        for one in (path.split("\n") if path else [path]):     # 几份是换行接起来的（对内绘图几片，2026-12-12）
            self._add_product(one, label)
        if path:
            self.notify_stage_changed()

    def _export_pdf_dxf(self, mm_per_pt: float | None = None) -> None:
        """矢量 PDF 图纸 → DXF（出口不抛，结果写提示条）。"""
        self._run_dxf(_dxf_pdf, "DXF（PDF 图纸）" if mm_per_pt is None else "DXF（PDF 图纸·按比例）",
                      mm_per_pt=mm_per_pt)

    def _export_pdf_dxf_scaled(self) -> None:
        """按图上的比例注记转。**比例先回显给人确认才用**（铁律 2）。

        比例错了玻璃就切错，而玻璃是定制品——这是这条链上唯一会害人的一格，
        所以它和别的转换不一样，多一道确认。图上没写、或写了两个不一样的，就不给数，
        如实说并让人走不定比例那一条（铁律 3）。

        2026-10-04（F7-6）起两步各在哪儿跑：第一下在后台线程里找比例（`_ScaleWorker`，稠密图纸
        一秒多），找到了由界面线程把比例写上按钮；第二下**不再找一遍**，直接用第一下找到的
        那个数——认的是「这一份文件、这个改动时间与大小」（`_pending_scale` 第 4 项），
        文件换了或被改过就重新找、重新回显。第二下有两道闸：后台还在跑时确认键是灰的；
        比例刚摆上按钮的那一个双击间隔里，鼠标点进来的不算（`_too_soon_after_echo`）——
        不然一次双击的第二下会落在刚出现的比例上，确认了一个人没看见的数。
        """
        src = self._source_path
        if not src:
            return
        if self._scale_worker is not None:
            self._hint.setText("正在找图上的比例……")
            return
        stamp = _file_stamp(src)
        pend = self._pending_scale
        if pend and stamp is not None and pend[0] == src and pend[3] == stamp:
            if self._too_soon_after_echo(pend[4]):
                return               # 双击的第二下：比例才刚摆出来，不算确认
            self._pending_scale = None
            self._confirm_btn.setText("确认转换")
            self._export_pdf_dxf(mm_per_pt=pend[1])
            return
        self._pending_scale = None
        if getattr(self, "_closing", False):
            return
        from activity import upload_tasks

        look = self._copy_of(self._paged, src) or src    # 选了页的只看那几页（2026-10-21）
        if getattr(upload_tasks, "SYNC", False):         # 测试缝：当场找完（同 _start_export）
            self._on_scale_found(src, stamp, _find_scale(look))
            return
        self._hint.setText("正在找图上的比例……")
        worker = _ScaleWorker(look, self)
        # 另占一个位子（2026-10-21）：转换排着队、前一条还在转时，这一下照样能找（找到了才排进队）
        self._scale_worker = worker
        worker.done.connect(lambda found, s=src, st=stamp: self._on_scale_found(s, st, found))
        worker.finished.connect(self._clear_scale_worker)
        self._sync_busy()
        worker.start()
        self._refresh_confirm_state(self._current_target())

    def _clear_scale_worker(self) -> None:
        """找比例那条线程收尾（接 finished）：放开确认键，挪后的判档补上。"""
        self._scale_worker = None
        self._sync_busy()
        self._resniff_deferred()
        self._sync_convert_choices()

    def _too_soon_after_echo(self, shown_at: float) -> bool:
        """这一下是不是鼠标在比例刚摆上按钮的一个双击间隔里点进来的（`_ConfirmMouseClock` 记的时刻）。

        间隔用系统的双击间隔（人在控制面板里设的那个），不另设一个数。只认鼠标：
        代码里调 `click()`（AI 交接、用例）没有鼠标事件，不受这道闸影响。
        """
        t = getattr(self, "_confirm_mouse_t", None)
        self._confirm_mouse_t = None     # 一次松手只认一次：之后代码里调的 click() 不受它影响
        if t is None:
            return False
        guard = max(QApplication.doubleClickInterval(), 1) / 1000.0
        return 0.0 <= t - shown_at < guard

    def _on_scale_found(self, src: str, stamp, found) -> None:
        """找比例那一下的结果（界面线程上）。回显只在这里写：按钮上的字与提示条上的「比例 1:5」。"""
        import time

        if getattr(self, "_closing", False):
            return
        if src != self._source_path:
            return                   # 找的时候框里换了文件：这个比例不是现在这一份的，不摆
        if found is None:
            self._pending_scale = None
            self._hint.setText("找图上的比例时出错了。")
            self._confirm_btn.setText("确认转换")
            self._show_handoff_note()
            return
        if not found.found:
            self._hint.setText(found.say)
            self._pending_scale = None
            self._confirm_btn.setText("确认转换")
            self._show_handoff_note()
            return
        # 两步式回显：第一次点「确认转换」只把比例摆出来，再点一次才真转。
        # （2026-09-14 定的时候入口是中间那棵树上的一项、双击它；2026-09-16 下拉简化之后
        # 入口是「转 DXF 的做法」选这一条 + 「确认转换」按钮，回显那句话 P9 才跟着改过来。）
        # 2026-09-28 铁律 12：「没问题就再点一次「确认转换」」那句说明删了，**话挪进按钮上的字**
        # ——第一次点之后按钮写「按 1:5 转换」，提示条写「比例 1:5」（特例一）。人看见的按钮名
        # 就是下一次点会做的事，比例原文就在按钮上，比一句说明更难看漏。
        # 为什么不用 QMessageBox：2026-09-14 实测 `QMessageBox.exec()` 在 PySide2 + offscreen
        # 上必段错误（三种关法都炸，拿现成的 orders_activity._confirm 直接调也炸），
        # 于是 Win7 那一关根本验不到它——本仓所有 QMessageBox 确认框在那一关上都没真 exec 过
        # （详见 tools/win7_dialog_sweep.py 里记的覆盖缺口）。比例错了玻璃就切错，
        # 这一格恰恰最不该靠「没验过的模态」把关，所以改成不走模态的两步式。
        # 记的是 (源路径, mm_per_pt, 图上原文, 文件的改动时间与大小, 摆上按钮的时刻)：
        # 第二下按它转、不再找一遍（`_export_pdf_dxf_scaled`）
        self._pending_scale = (src, found.mm_per_pt, found.note_text, stamp, time.monotonic())
        self._hint.setText(f"比例 {found.note_text}")
        self._confirm_btn.setText(f"按 {found.note_text} 转换")
        self._show_handoff_note()      # 首页交接那一趟：「框里原先的 N 份已先拿出去」跟到这一下的结果

    def _drawing_sources(self) -> list[str]:
        """框里**全部**文件都是图纸时返回全部路径，否则返回空表。

        加工图 DWG 与编号图 DWG 一起放进框里，清单里的「图号对照」才对得上
        （编号图上的加工图号 → 加工图那份文件的第几张）。混着别的文件就不走这条。
        """
        paths = self._all_sources()
        if not paths:
            return []
        for p in paths:
            got = self._sniff_of(p) if p == self._source_path else self._sniff_one(p)
            if got is None or got.kind != "drawing":
                return []
        return list(paths)

    def _export_sheet_index(self) -> None:
        """图纸 → 「玻璃清单 + 每张小图 + 图号对照」的 xlsx（2026-09-21 起，此前只出「每张小图一行」）。

        **走后台线程**：真实 20MB 编号图光 ezdxf.readfile 就要 14 秒，在 UI 线程上跑
        就是用户报过的那个「点了没反应」（CLAUDE.md Win7 那条：Qt 槽里卡住/抛异常，
        表现完全一样）。同一时刻只许跑一个，第二次点就如实说还在跑。
        框里全是图纸时几份一起出一份清单。
        """
        if getattr(self, "_closing", False):
            return                   # 正在退出：不再起新的后台活（stop_workers 之后）
        src = self._drawing_sources() or ([self._source_path] if self._source_path else [])
        if not src:
            return
        # 排进队（2026-10-21）：转着别的时候不再说「上一份清单还在整理」；开跑在 `_start_sheet`
        job = self._new_job("sheet", "Excel（图纸清单：玻璃 / 小图 / 图号对照）", multi=True, params={
            "src": src if len(src) > 1 else src[0],
            "unused": bool(self._own_notes())})   # 图纸清单只认图纸（2026-10-05）
        self._submit(job)

    def _export_takeoff(self) -> None:
        """幕墙立面图 → 玻璃尺寸统计 xlsx（程序读数 + qwen 看部位与待确认）。

        和图纸清单**共用一个线程槽**（`_sheet_worker`）：同一时刻只跑一份读图的活，
        停止键与转圈照旧由 `_workers` / `_sync_busy` 管，不另起一套。
        """
        if getattr(self, "_closing", False):
            return                   # 正在退出：不再起新的后台活（stop_workers 之后）
        src = self._drawing_sources() or ([self._source_path] if self._source_path else [])
        if not src:
            return
        # 排进队（2026-10-21）：转着别的时候不再说「上一份图纸还在读」；开跑在 `_start_sheet`
        job = self._new_job("takeoff", "Excel（玻璃尺寸统计）", multi=True, params={
            "src": src if len(src) > 1 else src[0],
            "unused": bool(self._own_notes())})   # 立面图统计只认图纸（2026-10-05）
        self._submit(job)

    def _export_detail_takeoff(self) -> None:
        """加工图 → 玻璃尺寸表 xlsx（2026-11-09）：框里一份或几份图纸，一份一张工作表。走普通的转换队列（`export` 那一种），
        停止键、转圈、右栏都照旧；只认图纸（框里写着临时信息时结果后面说一句没用上）。
        框里显示的名字一起交下去（同 `_export_drawings_pdf` 的 names=，2026-11-09 复核 takeoff-2）：从这一单的文件 / 资源页取进框的
        图纸本机按内容寻址叫一串哈希，工作表名、说明页、进度、产物名原先全是那串哈希。"""
        if getattr(self, "_closing", False):
            return
        src = self._drawing_sources() or ([self._source_path] if self._source_path else [])
        if not src:
            return
        from bll.formats.detail_takeoff import export_detail_takeoff_xlsx

        names = [self._src_box.display_name(p) for p in src]
        job = self._new_job("export", "Excel（玻璃尺寸表）", multi=True, fn=export_detail_takeoff_xlsx, params={
            "fn": export_detail_takeoff_xlsx, "src": src if len(src) > 1 else src[0], "kwargs": {"names": names},
            "unused": bool(self._own_notes()), "sheets": {}, "busy_text": "正在读加工图……"})
        self._submit(job)

    def _on_takeoff_done(self, path: str, said: str) -> None:
        if getattr(self, "_closing", False):
            return                   # 正在退出：排队送到的结果不再弹窗、不再登记产物（2026-10-04 复核）
        self._sheet_worker = None
        self._sync_busy()
        self._hint.setText(self._notes_unused_said(path, said, self._sheet_notes_unused))
        self._add_product(path, "Excel（玻璃尺寸统计）", doc_kind="converted")
        if path:
            self.notify_stage_changed()

    def _on_sheet_index_done(self, path: str, said: str) -> None:
        if getattr(self, "_closing", False):
            return                   # 正在退出：排队送到的结果不再弹窗、不再登记产物（2026-10-04 复核）
        self._sheet_worker = None
        self._sync_busy()
        self._hint.setText(self._notes_unused_said(path, said, self._sheet_notes_unused))
        self._show_handoff_note()
        self._add_product(path, "Excel（图纸清单：玻璃 / 小图 / 图号对照）", doc_kind="drawing_sheets")
        if path:
            self.notify_stage_changed()

    def _add_product(self, path: str, fmt: str, *, doc_kind: str = "export", _batch=None) -> None:
        """右栏：记一条「转出来的文件」。只记真转成了的（path 非空）。

        `doc_kind` 要跟着这一条转换走（2026-09-16 审出来的）：转换那一刻已经按
        `converted` / `drawing_sheets` 登记过了，右栏原先一律硬写 `export`，
        再点「存进本单」就把它改写成 `export`——交付阶段数的正是那个码，
        转一份 PDF 就能把交付判成 done。

        **最新的排最上面**（2026-11-14，`format_text.product_order` 那一份口径）：一次转换落出来的几份是一批
        （队里那一条的编号；不是从队里落进来的一次调用一批，编号对照图跟着它那一份走 `_batch`），新的一批插在最上面，
        同一批里照落出来的先后。`_product_rows` 与表上的行一一对应、同一个先后（右键、队列选中都按下标对）。
        """
        if not path:
            return
        from bll import clock
        from PySide6.QtWidgets import QTableWidgetItem as _Item

        # 这一份是哪一条任务转出来的、原件是哪几份（2026-10-21：队列里点一下选中它、右键「对照」左边摆原件）。
        # 不是从队里落进来的（「存为本单料单」、用例直接调出口）记眼下框里那几份
        job = self._landing_job
        if _batch is None:
            if job is not None:
                _batch = ("job", job.seq)
            else:
                self._product_batch += 1
                _batch = ("loose", self._product_batch)
        row = 0
        while row < len(self._product_rows) and self._product_rows[row].get("batch") == _batch:
            row += 1
        self._product_rows.insert(row, {"src_path": str(path), "archive_path": "",
                                        "kind": "export", "doc_kind": doc_kind,
                                        "job": job.seq if job is not None else None,
                                        "batch": _batch, "time": clock.now_str(),
                                        "sources": list(job.sources) if job is not None else self._source_pairs(),
                                        "notes": job.notes if job is not None else self._notes_text(),
                                        "erp": (getattr(self, "_erp_by_path", None) or {}).pop(path, None),
                                        "blank": (getattr(self, "_blank_by_path", None) or {}).pop(path, None)})
        self._products.insertRow(row)
        for col, text in enumerate(("", fmt, Path(path).name)):
            self._products.setItem(row, col, _Item(text))
        self._products.set_row_path(row, str(path))
        self._refresh_product_cells()
        self._products.scrollToTop()
        # 2026-09-25 起第一份转出来时在提示条后面接过一句「已列进那一栏，可以直接拖出去」；
        # 2026-09-28 铁律 12 删了（那是用法说明）。提示条上留的是调用方刚写的这一次转换的结果。
        # 编号对照图（2026-10-21，bll/dwg/bubbles）：图纸清单 / 玻璃尺寸统计 / 图纸来的单据旁边那一份，跟着摆一行
        from bll.dwg.bubbles import DOC_KIND as _BUBBLES_KIND, companion_of

        extra = companion_of(path)
        if extra:
            self._add_product(extra, "PDF（编号对照图）", doc_kind=_BUBBLES_KIND, _batch=_batch)

    def _refresh_product_cells(self) -> None:
        """「转出来的文件」每一行摆什么（2026-11-14，`format_text` 那几个函数，网页版同一份）：时间只写时分秒、
        文件名折掉几份共同的开头、全名与完整时间在悬停（数据）、最新那一批加粗。真文件名（拖走、打开、存进本单）不动。"""
        from bll import clock

        rows = self._product_rows
        names = [Path(str(r.get("src_path") or "")).name for r in rows]
        shown = _ft.product_shown_names(names)
        today = clock.today_str()
        newest = rows[0].get("batch") if rows else None
        for i, r in enumerate(rows):
            cells = [self._products.item(i, c) for c in range(3)]
            if any(c is None for c in cells):
                continue
            when = str(r.get("time") or "")
            cells[0].setText(_ft.product_time(when, today))
            item_data_tip(cells[0], when)
            item_data_tip(cells[1], cells[1].text())
            cells[2].setText(shown[i])
            item_data_tip(cells[2], names[i])
            bold = r.get("batch") == newest
            for cell in cells:
                font = cell.font()
                if font.bold() != bold:
                    font.setBold(bold)
                    cell.setFont(font)

    # ---- 「转出来的文件」：修改、改名、从列表里拿掉（2026-11-23） ----
    #
    # 用户：「在整理界面可以直接修改输出的文件，包括文件名，然后在保存的时候可以直接把修改好的文件存进云文件夹」。
    # 改的都是本机 `<数据盘>/exports` 里转出来的那一份；改完再点「存进文件夹」，库里登记过它就换成新的（不多出一行）。

    def _picked_product_row(self):
        """「修改」「改名」打在哪一份上：选中的那一份；一份都没选中时右栏只有一份就是它。选了几份 / 没得挑回 None。"""
        picked = {self._pkey(str(p)) for p in self._products.selected_paths()}
        rows = [r for r in self._product_rows if self._pkey(str(r.get("src_path") or "")) in picked]
        if len(rows) == 1:
            return rows[0]
        if not rows and len(self._product_rows) == 1:
            return self._product_rows[0]
        return None

    def _on_product_double_clicked(self, item) -> None:
        """双击一行 = 「修改」那一份。"""
        i = item.row()
        if 0 <= i < len(self._product_rows):
            self.edit_product(self._product_rows[i])

    def edit_product(self, row=None) -> str:
        """「修改」：Excel（.xlsx）在应用里的 Excel 页改——先在后台认出库里登记着它的那一行（没登记过就按它的单据类型登记），
        按编号打开，保存时回传到那一行；别的格式（Word、PDF、文字、图纸、.xls）与岗位用不了 Excel 页的，交给电脑上的程序，
        改完存盘就行。返回中文一句话（也写进提示条；在后台认的那一会儿回空串）。"""
        row = row if isinstance(row, dict) else self._picked_product_row()
        if row is None:
            said = _ft.PICK_ONE_PRODUCT
            self._hint.setText(said)
            return said
        path = str(row.get("src_path") or "")
        if not Path(path).is_file():
            said = _ft.product_gone(Path(path).name)
            self._hint.setText(said)
            return said
        from bll.auth import features
        from bll.files_open import open_file

        if Path(path).suffix.lower() != ".xlsx" or not features.allowed("orders.excel"):
            _ok, said = open_file(path)
            self._hint.setText(said)
            return said
        from activity import upload_tasks

        was = list(row.get("was") or ())
        kind = str(row.get("doc_kind") or "export")

        def job(conn, _report):
            from bll.formats.to_folder import registered_rows
            from bll.store import stores

            rows = registered_rows(conn, path, was)
            fid = int(rows[0]["id"]) if rows else stores.register_export(conn, path, doc_kind=kind)
            return fid, "", fid is not None

        outcome: list = []

        def on_done(fid, _said, ok):
            try:
                if ok and isinstance(fid, int):
                    row["file_id"] = int(fid)
                    self.go("excel", {"path": path, "file_id": int(fid)})
                    text = ""
                else:
                    # 认不出库里那一行（连不上库）：在应用里改完回传不了，交给电脑上的程序
                    _ok, text = open_file(path)
                self._hint.setText(text)
            except RuntimeError:
                return                           # 页面已经没了（关主窗口时）
            outcome.append(text)

        upload_tasks.run_task(self, job, label="正在打开", on_done=on_done, transfer=False, ask_on_quit=False)
        return outcome[0] if outcome else ""

    def rename_product(self, row=None, new_name: str | None = None) -> str:
        """「改名」：给一份转出来的文件换名字（后缀不动，`bll/formats/product_files.rename`）。不给 `new_name` 就弹一格问
        （取消 = 什么都不做）。只动本机那一份；原来叫过的路径记在这一行上，「存进文件夹」时库里按它认回登记着的那一行、
        把名字换成新的。返回中文一句话（也写进提示条）。"""
        row = row if isinstance(row, dict) else self._picked_product_row()
        if row is None:
            said = _ft.PICK_ONE_PRODUCT
            self._hint.setText(said)
            return said
        old = str(row.get("src_path") or "")
        if new_name is None:
            if not self._exec_dialogs:
                return ""
            new_name = _ask_name(self.dialog_parent(), _ft.RENAME_TITLE, _ft.RENAME_FIELD, Path(old).stem)
            if new_name is None:
                return ""
        from bll.formats import product_files

        new, said = product_files.rename(old, str(new_name))
        self._hint.setText(said)
        if not new:
            return said
        row["was"] = [*(row.get("was") or ()), old]
        row["src_path"] = new
        try:
            i = self._product_rows.index(row)
        except ValueError:
            i = -1
        if i >= 0:
            self._products.set_row_path(i, new)
        job = self._job_of(row.get("job")) if row.get("job") is not None else None
        if job is not None:                      # 队里那一条记着的产物路径跟着换（双击打开、右键「对照」都按它）
            job.products = [new if self._pkey(str(p)) == self._pkey(old) else p for p in (job.products or [])]
        self._refresh_product_cells()
        return said

    def drop_products(self, rows=None) -> str:
        """「从列表里拿掉」：这几份不再摆在「转出来的文件」里（之后「存进文件夹」也不带它们）。文件本身不删。"""
        rows = [r for r in (rows or []) if isinstance(r, dict)]
        if not rows:
            one = self._picked_product_row()
            rows = [one] if one is not None else []
        if not rows:
            said = _ft.PICK_ONE_PRODUCT
            self._hint.setText(said)
            return said
        names = []
        for r in rows:
            try:
                i = self._product_rows.index(r)
            except ValueError:
                continue
            names.append(Path(str(r.get("src_path") or "")).name)
            del self._product_rows[i]
            self._products.removeRow(i)
        self._refresh_product_cells()
        said = _ft.product_dropped(names) if names else _ft.PICK_ONE_PRODUCT
        self._hint.setText(said)
        return said

    # ---- 主出口：存为本单料单（bll/formats/to_order） ----

    def _save_to_order(self) -> str:
        """「存为本单料单」：把核对勾选过的料单入库成当前这一单的料单。

        **先过逐格核对窗**（P9，2026-09-25 补回来的）：2026-09-16 之前它是格式下拉里的一条，
        和别的料单出口一起走 `_SCAN_KEYS` → `_ensure_reviewed`；搬成按钮时那道闸门没跟着搬，
        于是识别完直接点它，没问题的行（默认勾着）就不经人看一眼入了库，识别件还被回标成
        「核对过了」——文件头写着「永远没有」的那条「识别直接入库」。
        先查当前单再弹核对窗：没锁定单就让人核对一遍、最后才说存不进去，是白让人干活。
        """
        from bll.formats.to_order import save_scan_as_order_material
        from bll.store import db

        if self._table_data is None:
            return ""
        ctx = self.order_context()
        oid = ctx.get("order_id")
        if oid is None:
            # 料单必须有归属，这里不会替人编一个归属——没锁定就不存
            said = f"{_NO_CURRENT.rstrip('。')}，没有存。"
            self._hint.setText(said)
            return said
        if not self._ensure_reviewed("存"):
            return self._hint.text()
        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库：{errtext.said(exc)}"
            self._hint.setText(said)
            return said
        try:
            path, said = save_scan_as_order_material(
                self._table_data, conn, order_id=int(oid), source_path=self._source_path,
                source_file_id=self._source_file_id)
        finally:
            conn.close()
        self._hint.setText(said)
        self._add_product(path, "Excel（本单料单）")
        if path:
            self._clear_scan_draft()     # 这份的识别草稿用完了（2026-11-21）
            self.notify_stage_changed()
        return said

    # ---- 四条导出出口（bll/formats/exporters，全部登记档案） ----

    def _export_with(self, fn, fmt: str = "") -> None:
        """核对过的料单表直接摆成 Excel / PDF / Word（零模型，在界面线程上当场出，很快）。
        2026-10-21 起也排队：前一条还在转时排在它后面；料单表复制一份交给任务（排着的时候人还能改格子）。"""
        if self._table_data is None:
            return
        job = self._new_job("table", fmt, params={
            "fn": fn, "table": self._copy_table(self._table_data),
            # 核对过的料单表只摆它自己：框底下的临时信息用不上，说一次（2026-10-05）
            "unused": bool(self._own_notes())})
        self._submit(job)

    def _run_table(self, job) -> None:
        """`_export_with` 那一条轮到了：当场出（同原先 `_export_with` 的身子，只是读任务里存的料单表）。"""
        from bll.store import db

        p = job.params
        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库：{errtext.said(exc)}"
            self._hint.setText(said)
            self._end_job(job, [], said)
            return
        try:
            path, said = p["fn"](p["table"], conn=conn)
        finally:
            conn.close()
        job.got(bool(path))
        said = self._notes_unused_said(path, said, bool(p.get("unused")))
        self._hint.setText(said)
        prev_landing, self._landing_job = self._landing_job, job
        try:
            self._add_product(path, job.label)
        finally:
            self._landing_job = prev_landing   # 还原：模态窗里另一条落地过也不串（2026-10-21 复核）
        self.notify_stage_changed()
        self._end_job(job, [path], said)

    def _export_xlsx(self) -> None:
        from bll.formats.exporters import export_scan_xlsx

        self._export_with(export_scan_xlsx, "Excel")

    def _export_docx(self) -> None:
        from bll.formats.exporters import export_scan_docx

        self._export_with(export_scan_docx, "Word")

    def _export_pdf(self) -> None:
        from bll.formats.exporters import export_scan_pdf

        self._export_with(export_scan_pdf, "PDF")

    def _export_dxf(self) -> None:
        """料单表 → 编号图 DXF。走后台线程（2026-10-04 F7-6，与另外几条 DXF 出口一条路）；
        交给线程的是料单表的一份副本：转的那一会儿人还能在核对窗里改格子。"""
        if self._table_data is None:
            return
        self._run_dxf(_dxf_numbering, "DXF（编号图）", need_src=False,
                      scan_table=self._copy_table(self._table_data))

    @staticmethod
    def _copy_table(table):
        """料单表复制一份交给任务：排着、转着的那一会儿人还能在核对窗里改格子（2026-10-04 起转 DXF 就这么做）。"""
        import copy

        try:
            return copy.deepcopy(table)
        except Exception:  # noqa: BLE001 - 复制不了就用原表（与原先在界面线程上直接用一样）
            return table

    # ---- 任何文件 → 文字 / Excel（qwen 主线，bll/formats/any_export；跑在线程里） ----

    def _export_text(self) -> None:
        from bll.formats.any_export import export_text_file

        self._run_export(export_text_file, "文字（txt）", multi=True)

    def _export_drawing(self, target: str, page_mode: str) -> None:
        """CAD 图纸 → PDF / 图片。分页方式是第二个框里选的那一条。

        **一定走后台线程**：真实 19MB 编号图光读文件就要 14 秒，整份画完要几分钟
        （CLAUDE.md Win7 那条：UI 线程上卡住，表现就是「点了没反应」）。
        `_run_export` 那条路自带进度条与「停止」。
        """
        from bll.formats.any_export import export_drawing_images, export_drawing_pdf

        if target == "pdf":
            self._run_export(export_drawing_pdf, "PDF（图纸）", page_mode=page_mode)
        else:
            self._run_export(export_drawing_images, "图片（图纸）", page_mode=page_mode)

    def _ask_drawings_pdf_mode(self, count: int) -> str:
        """框里几份图纸转 PDF：问一句分开转还是并成一份。回 `_SPLIT` / `_MERGE`，取消回空串。

        离屏用例（`_exec_dialogs=False`）不真弹：按「分开转」走（每份照单份那条出，什么都不并）。
        窗用完就拆（同方向确认窗那条：挂在页面上不拆就一直留到退出）。
        """
        dlg = _DrawingsPdfModeDialog(self.dialog_parent(), count)
        try:
            if not self._exec_dialogs:
                return _SPLIT
            dlg.exec()
            return dlg.choice()
        finally:
            dlg.deleteLater()

    def _export_drawings_pdf(self, page_mode: str, *, merge: bool) -> None:
        """框里几份图纸 → PDF：分开转（每份一份）或并成一份（书签按每份图纸、每张小图分好）。

        与单份那条同一条后台线程（`_run_export` → `_ExportWorker`，能停、停了不出文件）；分页那一条
        （第二个框）对每一份都管用。产物的名字与书签用框里显示的名字（云端取回的件按内容寻址命名）。
        """
        paths = self._all_sources()
        names = [self._src_box.display_name(p) for p in paths]
        label = "PDF（图纸，并成一份）" if merge else "PDF（图纸）"
        self._run_export(_drawings_pdf, label, multi=True, merge=merge, names=names,
                         page_mode=page_mode)

    def _export_pdf_images(self) -> None:
        """PDF → 图片（逐页渲，不经过模型）。"""
        self._run_export(_images_pdf, "图片（PDF 逐页）")

    def _export_pdf_same(self) -> None:
        """PDF → 照原样排版的 Excel（扫描页由视觉模型认字，跑在线程里，能停）。"""
        self._run_export(_pdf_same, "Excel（照原样排版）")

    def _export_content(self, target: str, option: str) -> None:
        """任何文件 → xlsx / pdf / docx（qwen 主线，跑在线程里）。

        选了厂里版式（合同 / 订单）时走 `export_doc_with_layout`：qwen 填表单 →
        **接单页那条路同一份渲染代码**出真模板。不选版式才是通用的那张表。
        2026-09-16 用户「转化出的 excel 的合同格式完全不对，导出这一步的填表你必须让 ai 来」。
        """
        from bll.formats.any_export import TABLE_FORMATS, export_content_as
        from bll.formats.planner import doc_label, is_doc_plan

        what = TABLE_FORMATS.get(target, target)
        if is_doc_plan(target, option):
            # 2026-09-20 起走「填 → 问缺漏 → 落文件」那条（`_run_doc_plan`），
            # 不再一口气跑完 `export_doc_with_layout`——那个函数留给用例与别的调用方。
            # 判据只在 `planner.is_doc_plan`（2026-11-01 起大合同在「转 Word」下面也走这一条）
            self._run_doc_plan(doc_label(option), layout_key=option)
            return
        if target == "xlsx" and option == "detail" and not self._final_sheet_plan():
            # 订货明细（2026-11-13 用户：与转 excel-合同的工作流一致）也走「跑两遍 → 问缺漏 → 落文件」；
            # 带「原始表」的工作簿照旧一次写成同一份工作簿的「最终表」
            self._run_doc_plan(doc_label("detail"), layout_key="detail")
            return
        title = self._layout_combo.currentText() if option else ""
        self._run_export(export_content_as,
                         f"{what}（qwen 整理·{title}）" if option else f"{what}（qwen 整理）",
                         multi=True, notes=True, fmt=target, layout_key=option)

    def _export_scan_with_layout(self, target: str, option: str) -> None:
        """核对过的料单表 + 厂里版式 → xlsx / pdf / docx。**零模型调用**（铁律 1）。

        走线程只是为了和别的出口一个姿势；它其实很快（没有网络往返）。
        """
        from bll.formats.any_export import TABLE_FORMATS, export_scan_table_as

        table = self._table_data
        if table is None:
            return
        title = self._layout_combo.currentText()
        what = TABLE_FORMATS.get(target, target)
        self._run_export(export_scan_table_as, f"{what}（{title}）",
                         fmt=target, layout_key=option, scan_table=self._copy_table(table),
                         source_name=self._source_name or Path(self._source_path).name)

    def _run_export(self, fn, label: str, *, multi: bool = False, notes: bool = False,
                    **kwargs) -> None:
        """起一条后台转换。`label` 只是右栏那一列显示的名字；**别叫 fmt**——
        出口自己也有一个 `fmt` 参数（要出 xlsx 还是 pdf），重名会撞成
        「got multiple values for argument」。

        `multi=True`：把**框里全部文件**交给出口（`read_contents` 并成一份内容）。
        只有内容那条路这么传；一次只对一份的那几种照旧传主文件。
        `notes=True`：这个出口收框底下那段临时信息（2026-10-05，`notes=` 交给 bll）；
        这时框里一份文件都没有也照样转。不收的出口在框里写着临时信息时，结果那句后面说一次没用上。
        """
        if getattr(self, "_closing", False):
            return                   # 正在退出：不再起新的后台活（stop_workers 之后）
        src = self._all_sources() if multi else self._source_path
        text = self._notes_for_run() if notes else ""
        if text:
            kwargs["notes"] = text
        if not src and not text:
            return
        unused = bool(self._own_notes()) and not text
        # **转正的副本在这里顶掉原件**（2026-09-18）。替换只放这一处：所有后台转换都
        # 从这个漏斗走，放在这儿改一次就够，判档 / 计数那些仍然看原件（不然文件名都变了）。
        src = ([self._effective(p) for p in src] if isinstance(src, list)
               else self._effective(src))
        # 排进队（2026-10-21）：开跑要用的这一刻全装进任务里——人排完队又换了框里的文件、换了勾的工作表，
        # 排着的这一条照这一刻的转。开跑在 `_start_export`
        job = self._new_job("export", label, multi=multi, fn=fn, notes=text, params={
            "fn": fn, "src": src, "kwargs": dict(kwargs), "unused": unused,
            "sheets": self._sheet_picks(), "busy_text": "正在读文件内容……"})
        self._submit(job)

    def _start_export(self, job) -> None:
        """一条 `export` / `dxf` 任务轮到了：起一条 `_ExportWorker`。**只读任务里存的东西**。

        `dxf`（2026-10-04 F7-6）：① 那几条出口停不下来，不摆「停止」（`stoppable`）；
        ② 测试里（`upload_tasks.SYNC`，本仓唯一的测试缝）当场在调用线程上跑完——同一段
        `_export_job`，结果照样交给收尾。2026-10-21 起转着的时候确认键不再灰掉（再点一次就排进队）；
        「按图上的比例」那条的双击闸门在找比例那一下（`_scale_worker`），不在这里。
        """
        p = job.params
        fn, src, kwargs = p["fn"], p["src"], dict(p.get("kwargs") or {})
        dxf = job.kind == "dxf"
        sheets = dict(p.get("sheets") or {})
        if dxf:
            from activity import upload_tasks

            if getattr(upload_tasks, "SYNC", False):
                path, said = _export_job(fn, src, kwargs, progress=None,
                                         should_stop=lambda: False, sheets=sheets)
                self._job_result(job, path, said)
                return
        self._hint.setText(p.get("busy_text") or "正在读文件内容……")
        worker = _ExportWorker(fn, src, self, sheets=sheets, **kwargs)
        if dxf:
            worker.stoppable = False
        self._export_worker = worker
        job.worker = worker
        self._sync_busy()
        worker.progress.connect(lambda text, j=job: self._on_job_progress(j, text))
        worker.done.connect(lambda path, said, j=job: self._job_result(j, path, said))
        worker.finished.connect(lambda w=worker: self._on_worker_finished(w))
        worker.start()

    # ---------------------------------------------------- 「其他」：人自己放的那张版式

    def _sync_template_box(self) -> None:
        """「其他」那个框跟着选中的版式露出 / 收起（用户 2026-09-20 第 2 条）。

        **必须挂在 `_sync_convert_choices` 上，不能写在 `_fill_option_combo` 里**：
        换第二个框里那一条时走的是 `_on_option_changed`，而它**有意不重建那个框**
        （2026-09-16「点了别的格式，但是切不过去」那条修法），于是写在重建函数里的
        这一句在「人刚选中『其他』」那一刻根本不会执行——选了「其他」而框不出来，
        正是第一版实测到的样子。

        判据也**不能用 `combo.isVisible()`**：页面在 QStackedWidget 里不是当前页时
        子控件一律 False（同 `_current_option` 那条）。用 `_option_shown` 与当前值。
        """
        tpl = getattr(self, "_tpl_box", None)
        if tpl is None:
            return
        tpl.setVisible(bool(getattr(self, "_option_shown", False))
                       and self._current_option() == _CUSTOM_LAYOUT)

    def _custom_template_path(self) -> str:
        paths = self._tpl_box.paths() if hasattr(self, "_tpl_box") else []
        return paths[-1] if paths else ""

    def _pick_custom_template(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self.dialog_parent(), "选一张当版式的空白表", "",
                                              "Excel 工作簿 (*.xlsx);;所有文件 (*)")
        if path:
            self._tpl_box.add_paths([path])

    def _on_custom_template_changed(self) -> None:
        """放进来就**当场读一遍**，读不了立刻说——别等人点了「确认转换」、
        白等一分钟的模型调用之后才告诉他这份表用不了。读成了接着弹小窗问这张表是什么单据
        （2026-11-13 用户：放进格式后自动弹出的小窗，确认这点并连上相应的 ai 规则）。"""
        path = self._custom_template_path()
        if not path:
            # 空白表被拿掉了：别让「这张表读出来 N 行 × M 列」还挂在提示条上（2026-09-27 复核）
            self._hint.setText("空白表已从框里拿掉。")
            self._custom_kind = ""
            self._sync_convert_choices()
            return
        from bll.formats.custom_form import read_blank_form

        got = read_blank_form(path)
        if not got.ok:
            self._custom_kind = ""
            self._hint.setText(got.why)
        else:
            # 只说读出了什么（印着字的格子不会被动，那是 `custom_form` 的规矩，不在这里讲）
            said = (f"这张表读出来 {got.nrows} 行 × {got.ncols} 列，"
                    f"印着字的格子有 {len(got.printed)} 个。")
            self._hint.setText(said + ("　" + got.truncated if got.truncated else ""))
            # 放进格式后自动弹小窗：定了就照那一种单据挑规则、跑两遍（与转 excel-合同同一份口径）
            kind = self._ask_custom_kind(got.name)
            if kind is not None:
                self._custom_kind = kind
        self._sync_convert_choices()

    def _ask_custom_kind(self, name: str):
        """空白表放进「当版式的空白表」框之后问它是什么单据。回版式 key（「其他」= 空串）；
        取消 / Esc / 关窗回 None（照原来那份）。离屏（`_exec_dialogs=False`）不弹、回 None。"""
        if not self._exec_dialogs:
            return None
        dlg = _CustomKindDialog(name, self.dialog_parent())
        try:
            dlg.exec()
            return dlg.choice()
        finally:
            dlg.deleteLater()

    # ---------------------------------------------------- 填单据 → 确认缺漏 → 落文件

    def _run_doc_plan(self, label: str, *, layout_key: str) -> None:
        """厂里那几种版式 / 「其他」那条：先填，**缺漏先问人**，确认了才落文件。"""
        if getattr(self, "_closing", False):
            return                   # 正在退出：不再起新的后台活（stop_workers 之后）
        src = self._all_sources()
        # 厂里的版式与「其他」都收临时信息（2026-10-05）：只有它、一份文件都没有也照样填
        text = self._notes_for_run()
        if not src and not text:
            return
        unused = bool(self._own_notes()) and not text
        src = [self._effective(p) for p in src]
        template = self._custom_template_path() if layout_key == _CUSTOM_LAYOUT else None
        if layout_key == _CUSTOM_LAYOUT and not template:
            self._hint.setText("「当版式的空白表」里还没有表，没有转。")
            return
        # 人已经在逐格核对窗里核过这张料单表（只这一份文件）：逐片明细就用它，不让模型重读同一张图
        # （2026-10-06：原先选合同 / 订单一律回原件重读，人刚改过的那几格被丢掉）。没核过的照旧回原件
        reviewed = None
        if (layout_key != _CUSTOM_LAYOUT and len(src) == 1 and self._table_data is not None
                and self._table_data.rows and self._reviewed_for
                and self._reviewed_for == self._source_path):
            reviewed = self._copy_table(self._table_data)
        # 合同上「合同号」那一格印订单号（2026-10-23 只用订单号）：框里每一份都是同一单名下的库里文件、那一单有号
        # 才印，判据 `order_ops.order_no_of_files`（与明言AI 那条路同一份；查库在线程里）。不看资源页开着哪一单——
        # 放行审实见：开着冠鲁那一单、拖进别家的下单资料，合同上印的是冠鲁的号
        file_ids = [self._file_id_of(p) for p in self._all_sources()]
        # 排进队（2026-10-21）：开跑在 `_start_plan`，填好了在 `_on_job_planned`（缺格子时排着轮到的那一条停在待补）
        job = self._new_job("plan", label, multi=True, notes=text, params={
            "src": src, "layout_key": layout_key, "template": template, "notes": text or None,
            "reviewed": reviewed, "sheets": self._sheet_picks(), "unused": unused,
            "file_ids": file_ids,
            # 「其他」那张空白表是什么单据（2026-11-13 放表后的小窗定的），交给填表那一步挑规则
            "template_kind": self._custom_kind if layout_key == _CUSTOM_LAYOUT else ""})
        self._submit(job)

    def _start_plan(self, job) -> None:
        """一条填单据的任务轮到了：起一条 `_DocPlanWorker`（只读任务里存的东西）。"""
        p = job.params
        if p.get("redraw"):
            # 对内 / 对外绘图（2026-12-02 手画图转绘，2026-12-10 分两份）：同一条「读 → 等人确认 → 落文件」的路，读的那一半换成读图
            src = (p.get("src") or [""])[0]
            self._hint.setText("正在读图上的尺寸" if src else "")
            worker = _RedrawPlanWorker(src, str(p.get("name") or ""), self, which=str(p.get("which") or "in"))
            self._export_worker = worker
            job.worker = worker
            self._sync_busy()
            worker.progress.connect(lambda text, j=job: self._on_job_progress(j, text))
            worker.done.connect(lambda plan, why, j=job: self._on_job_planned(j, plan, why))
            worker.finished.connect(lambda w=worker: self._on_worker_finished(w))
            worker.start()
            return
        self._hint.setText("正在读文件内容……")
        worker = _DocPlanWorker(p["src"], self, sheets=dict(p.get("sheets") or {}),
                                layout_key=p["layout_key"], template=p.get("template"),
                                notes=p.get("notes"), reviewed=p.get("reviewed"),
                                template_kind=p.get("template_kind"),
                                order_file_ids=list(p.get("file_ids") or ()))
        self._export_worker = worker
        job.worker = worker
        self._sync_busy()
        worker.progress.connect(lambda text, j=job: self._on_job_progress(j, text))
        worker.done.connect(lambda plan, why, j=job: self._on_job_planned(j, plan, why))
        worker.finished.connect(lambda w=worker: self._on_worker_finished(w))
        worker.start()

    def _on_doc_planned(self, plan, why: str, label: str, notes_unused: bool = False) -> None:
        """填完了。缺了格子就先弹窗问，确认了才渲染（渲染不调模型，主线程上就够快）。

        `plan` 是一串时（几份委外单一起转、一份委外单一份单据，2026-10-16）逐份问、逐份出，结果一起说。
        `notes_unused`：框底下写着临时信息、而这一趟没用它（首页交接直接开跑那一趟，2026-10-05）。
        2026-10-21 起队里的任务走 `_on_job_planned`（缺格子时可能先停在待补），落文件那一半与这里共用 `_land_plan`。"""
        if getattr(self, "_closing", False):
            return                   # 正在退出：排队送到的结果不再弹窗、不再登记产物（2026-10-04 复核）
        self._land_plan(plan, why, label, notes_unused)

    def _land_plan(self, plan, why: str, label: str, notes_unused: bool) -> tuple[list, str]:
        """问缺漏（要问的话）、落文件、摆进右栏。返回 (产物路径, 那一句结果)；没出文件时路径是空的、那一句是原因。"""
        if isinstance(plan, list):
            return self._on_doc_plans(plan, why, label, notes_unused)
        path, said, ok = self._render_planned(plan, why)
        if not ok:
            self._hint.setText(said)
            self._show_handoff_note()
            return [], said
        if getattr(plan, "kind", "") == "redraw":
            # 对内 / 对外绘图出的是 DXF：照转 DXF 那几条的收尾摆进右栏（出口自己按 export 登记过档案）；
            # 客户 CAD 上几片、手画图的公共格式加内部格式，是换行接起来的几份
            self._on_dxf_done(path, said, label)
            return [p for p in path.split("\n") if p], said
        # 「有 N 格没读出来，单据上空着」不再接在结果后面（2026-10-15：结果只说一句）
        said = self._notes_unused_said(path, said, notes_unused)
        self._on_export_done(path, said, label)
        return [path], said

    def _on_doc_plans(self, plans: list, why: str, label: str, notes_unused: bool) -> tuple[list, str]:
        """几份委外单分开出单据（`any_export.plan_docs_with_layout`）：一份一份问缺漏、一份一份落文件，
        哪一份「先不出」就只少那一份；结果一句话里逐份说。返回同 `_land_plan`。"""
        paths, saids = [], []
        for plan in plans:
            if getattr(self, "_closing", False):
                return paths, ""
            no = str(getattr(plan, "outsource_no", "") or "")
            path, said, _ok = self._render_planned(plan, why, outsource_no=no)
            if path:
                paths.append(path)
            saids.append(f"委外单 {no}：{said}" if no else said)
        said = "　".join(x for x in saids if x)
        if not paths:
            self._hint.setText(said)
            self._show_handoff_note()
            return [], said
        said = self._notes_unused_said(paths[0], said, notes_unused)
        self._on_export_done("\n".join(paths), said, label)
        return paths, said

    def _render_planned(self, plan, why: str, outsource_no: str = "") -> tuple[str, str, bool]:
        """一份填好的单据：缺了格子先弹窗问，确认了才渲染。回 (产物路径, 一句话, 出没出成)；
        没出成时那句话就是原因（没填出来 / 人点了先不出 / 写的时候出错）。"""
        if plan is None or not getattr(plan, "ok", False):
            return "", why or getattr(plan, "note", "") or "没填出这份单据。", False
        if getattr(plan, "kind", "") == "redraw":
            return self._render_redraw(plan)
        # 不弹窗时（关了缺漏确认、离屏）也按「我的记忆」补空格（2026-10-06，同对话那条）；弹了窗就以人在窗里的为准
        filled: dict = dict(getattr(plan, "remembered", {}) or {})
        remember: dict = {}
        # 只为缺漏弹窗（2026-10-15：AI 复查那几处不再摆、也不再为它们单独弹窗）
        if plan.asks and self._confirm_missing() and self._exec_dialogs:
            from ui.widgets.missing_info_dialog import MissingInfoDialog

            title = f"{plan.title}（委外单 {outsource_no}）" if outsource_no else plan.title
            dlg = MissingInfoDialog(title, plan.asks, self.dialog_parent(),
                                    remembered=getattr(plan, "remembered", {}) or {},
                                    rememberable=getattr(plan, "rememberable", []) or [],
                                    factory=getattr(plan, "factory", {}) or {},
                                    choices=getattr(plan, "choices", {}) or {})
            if dlg.exec() != QDialog.DialogCode.Accepted:
                # **「先不出」就真的不出**：半份单据比没有单据糟；编号对照图那份临时文件跟着删（2026-10-21 复核）
                from bll.formats.any_export import discard_plan

                discard_plan(plan)
                return "", f"这一次没有出文件：有 {len(plan.asks)} 格没读出来。", False
            filled = dlg.filled()
            remember = dlg.to_remember()
        # 外协单（2026-11-23 用户：「外协单生成的时候要自动弹出让用户进行确认和内容补写，以防工艺审查出问题」）：
        # 落文件之前弹确认窗——哪几片外协由人勾（工艺审核判外协的缺省勾着），外协厂家、工序、日期、备注、单价一起补。
        # 点了取消就真的不出。离屏（`_exec_dialogs=False`）不弹，照工艺审核的缺省出
        outsource = None
        if getattr(plan, "kind", "") == "outsource" and self._exec_dialogs:
            outsource = self._ask_outsource(plan, filled)
            if outsource is None:
                from bll.formats.any_export import discard_plan
                from bll.inbox.outsource_doc import NOT_CONFIRMED_SAID

                discard_plan(plan)
                return "", NOT_CONFIRMED_SAID, False
        from bll.formats.any_export import render_plan

        conn, no_db = self._db_or_why()
        try:
            # `outsource` 只给外协单那一条传（别的版式的落文件不认这个参数）
            extra = {"outsource": outsource or None} if getattr(plan, "kind", "") == "outsource" else {}
            path, said = render_plan(plan, conn=conn, filled=filled, **extra)
            if path and remember:
                said += "　" + self._remember_answers(conn, plan, remember)
        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[format] 落单据异常: {exc!r}", file=sys.stderr, flush=True)
            return "", "写这份单据的时候出错了。", False
        finally:
            if conn is not None:
                conn.close()
        # 这一份是按哪份填好的表出的，`_add_product` 摆进「转出来的文件」时按路径取走（右键「录入 ERP…」要它）。
        # 2026-11-02：原先只在 render_plan 期间设 `_landing_plan`、finally 里还原，`_add_product` 在那之后才跑，读到的恒是 None
        if path:
            erp = self._erp_of(plan)
            if erp is not None:
                if getattr(self, "_erp_by_path", None) is None:
                    self._erp_by_path = {}
                self._erp_by_path[path] = erp
            blank = getattr(plan, "blank", None) if getattr(plan, "kind", "") == "custom" else None
            if blank is not None and getattr(blank, "path", ""):
                # 「其他」那张空白表（2026-12-03）：右键「存成本厂格式」带着它去设置页标记
                if getattr(self, "_blank_by_path", None) is None:
                    self._blank_by_path = {}
                self._blank_by_path[path] = str(blank.path)
        if path and no_db:
            said += f"（这份产物没登记进档案：{no_db}）"
        return path, said, bool(path)

    def _ask_outsource(self, plan, filled: dict):
        """外协单的确认窗（`ui/widgets/outsource_confirm_dialog`）。回人定的那一份；点了取消回 None；
        一行能挑的都没有（没读出逐片明细）不弹、回空字典——照原样往下走，落文件那一步照实说没有可外协的玻璃。"""
        from bll.formats.any_export import outsource_choice
        from ui.widgets.outsource_confirm_dialog import OutsourceConfirmDialog

        choice = outsource_choice(plan, filled)
        if choice is None or not choice.rows:
            return {}
        dlg = OutsourceConfirmDialog(choice, self.dialog_parent())
        try:
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return None
            return dlg.answer()
        finally:
            dlg.deleteLater()

    def _remember_answers(self, conn, plan, remember: dict) -> str:
        """缺漏确认窗里勾了「以后都这样」的那几格记进「我的记忆」（2026-10-06）。跟着人的记成人的，
        跟着客户的记在这一单的需方名下（`memory.rememberable` 已经只给这两类打勾）。返回一句结果。"""
        if conn is None:
            return "勾了「以后都这样」的没记下：连不上公司库。"
        from bll.knowledge import memory

        conf = memory.settings()
        personal = set(conf.get("personal_keys") or ())
        done, failed = [], []
        for key, value in remember.items():
            ok, said = memory.save(conn, key=key, value=value, feature="format",
                                   layout=plan.layout_key,
                                   customer="" if key in personal else plan.customer,
                                   source_ref=f"format:{plan.layout_key}")
            (done if ok else failed).append(said if not ok else value)
        bits = []
        if done:
            bits.append(f"已记进用户记忆 {len(done)} 格。")
        if failed:
            bits.append("没记下：" + "；".join(dict.fromkeys(failed)))
        return "".join(bits)

    def _confirm_missing(self) -> bool:
        """缺漏要不要弹窗问。**代码层缺省是弹**——升级上来的机器读不到新增的配置段
        （`bll/config` 命中第一份就整份返回、不与模板合并），这个坑本仓已经踩过五次。"""
        from bll.formats.content import load_formats_config

        cfg = load_formats_config() or {}
        got = cfg.get("confirm_missing")
        if got is None:
            return True
        return bool(got)

    def _clear_export_worker(self) -> None:
        # 原先接 finished（成功 / 失败 / 异常三条路都走到这里，圈才停得下来）；2026-10-21 起队里的线程收尾走
        # `_on_worker_finished`（认是哪一条线程，别把下一条刚起的那条也清掉），这里留给直接调它的地方
        self._export_worker = None
        self._sync_busy()
        self._resniff_deferred()   # 这条活拿着 pdfium 时落进框的 PDF，现在判（bll/pdfium_guard）
        self._sync_convert_choices()
        self._pump()

    # ------------------------------------------------------------ 转换队列（2026-10-21）
    #
    # 一次「确认转换」= 一条任务（`activity/format_queue.ConvertJob`）。各个出口只在点的那一刻把要用的东西装进
    # `job.params`（`_new_job`）、交给 `_submit`：同一条还没完就不排第二份，否则排到最后，队空着就当场开跑（`_pump`）。
    # 开跑（`_launch`）按种类起线程，**只读 `job.params`**；线程交回结果走原来那几个收尾（`_on_export_done` /
    # `_on_dxf_done` / `_on_sheet_index_done` / `_on_takeoff_done` / `_land_plan`），落进右栏的产物记着是哪一条
    # （`_landing_job`）；线程收尾（finished）才放下一条（`_on_worker_finished`）——在 done 里放的话，下一条的线程
    # 会被上一条迟到的 finished 清掉引用。

    def _source_pairs(self) -> list:
        """框里这几份文件：[(路径, 显示名)]。"""
        return [(p, self._src_box.display_name(p)) for p in self._all_sources()]

    def _job_title(self) -> str:
        """这一次转换叫什么：「转 Excel · 加工承揽合同（附明细表）」（两个框里的显示名）。"""
        title = self._fmt_combo.currentText()
        if self._layout_combo.count():
            title += " · " + self._layout_combo.currentText()
        return title

    def _new_job(self, kind: str, label: str, *, params: dict, fn=None, multi: bool = False,
                 notes: str = ""):
        """把这一刻要用的全装进一条任务（排队那一刻定下来，之后不再读页面）。"""
        pairs = self._source_pairs()
        if not multi and self._source_path:
            pairs = [(self._source_path, self._source_name or self._src_box.display_name(self._source_path))]
        if pairs:
            head = pairs[-1][1] + (f" 等 {len(pairs)} 份" if len(pairs) > 1 else "")
        elif notes:
            head = _NOTES_NAME
        else:
            head = ""
        name = " · ".join(x for x in (head, self._job_title() or label) if x)
        src = params.get("src")
        paths = list(src) if isinstance(src, (list, tuple)) else ([src] if src else [])
        stamps = tuple((self._pkey(p), _file_stamp(p)) for p in paths if p)
        fn_id = (f"{getattr(fn, '__module__', '')}.{getattr(fn, '__qualname__', '')}"
                 if fn is not None else "")
        rest = {k: v for k, v in params.items() if k not in ("src", "fn", "busy_text", "unused")}
        signature = (kind, label, fn_id, stamps, fq.simple_value(rest))
        self._job_seq += 1
        return fq.ConvertJob(seq=self._job_seq, kind=kind, name=name, label=label, params=params,
                             steps=fq.steps_for(kind, fn), sources=pairs, notes=str(notes or ""),
                             signature=signature)

    def _submit(self, job) -> bool:
        """排进队。同一条还没完（排着 / 在转 / 待补）就不排第二份——连点两下「确认转换」只转一次。
        排上了返回 True（队空着时当场开跑）。"""
        if getattr(self, "_closing", False):
            return False             # 正在退出：不再起新的后台活（stop_workers 之后）
        for other in self._jobs:
            if other.is_open() and other.signature == job.signature:
                said = {fq.RUNNING: "这一条正在转。", fq.QUEUED: "这一条已经排着。",
                        fq.AWAITING: "这一条在等补格子。"}.get(other.state, "")
                if said:
                    self._hint.setText(said)
                return False
        job.solo = (not any(j.is_open() for j in self._jobs) and self._export_worker is None
                    and self._sheet_worker is None)
        self._jobs.append(job)
        for gone in fq.prune_finished(self._jobs):
            self._queue.drop_job(gone.seq)
        self._render_job(job)
        self._pump()
        return True

    def _pump(self) -> None:
        """队里第一条排着的，开跑（前一条的线程收尾了才放下一条；同步跑完的那几种接着往下）。"""
        while (not getattr(self, "_closing", False) and self._running_job is None
               and self._export_worker is None and self._sheet_worker is None):
            nxt = next((j for j in self._jobs if j.state == fq.QUEUED), None)
            if nxt is None:
                return
            self._launch(nxt)

    def _launch(self, job) -> None:
        job.start()
        self._running_job = job
        self._render_job(job)
        start = {"export": self._start_export, "dxf": self._start_export, "plan": self._start_plan,
                 "sheet": self._start_sheet, "takeoff": self._start_sheet,
                 "table": self._run_table}.get(job.kind)
        try:
            if start is None:
                raise ValueError(f"认不出的任务种类：{job.kind}")
            start(job)
        except Exception:  # noqa: BLE001 - 细节进日志，界面给人话（铁律 6）；这一条作废，队接着往下
            log.exception("转换任务起不来：%s", job.name)
            self._hint.setText("转换时出错了。")
            self._end_job(job, [], "转换时出错了。")

    def _end_job(self, job, paths, said: str) -> None:
        """这一条完了（转好了 / 没转成 / 停下了），摆上；在转的位子空出来（下一条等线程收尾才起）。"""
        job.finish(paths, said)
        if self._running_job is job:
            self._running_job = None
        self._render_job(job)

    def _on_job_progress(self, job, text: str) -> None:
        """在转的那一条报了一句进度：写上提示条，读完原件那一句把它推到「填表」。"""
        if job is not self._running_job:
            return
        self._hint.setText(text)
        if job.note_progress(text):
            self._render_job(job)

    def _job_result(self, job, path: str, said: str) -> None:
        """`export` / `dxf` 那一条的线程交回结果：照原来那两个收尾落进右栏，再把这一条记成完了。"""
        if getattr(self, "_closing", False):
            return                   # 正在退出：排队送到的结果不再登记产物（同 `_on_export_done`）
        job.got(bool(path))
        self._render_job(job)
        said = self._notes_unused_said(path, said, bool(job.params.get("unused")))
        prev_landing, self._landing_job = self._landing_job, job
        try:
            if job.kind == "dxf":
                self._on_dxf_done(path, said, job.label)
            else:
                self._on_export_done(path, said, job.label)
        finally:
            self._landing_job = prev_landing   # 还原：模态窗里另一条落地过也不串（2026-10-21 复核）
        self._end_job(job, str(path or "").split("\n"), said)

    def _start_sheet(self, job) -> None:
        """图纸清单 / 立面图统计那一条轮到了（同原先 `_export_sheet_index` / `_export_takeoff` 起线程那一段）。"""
        p = job.params
        if job.kind == "sheet":
            self._hint.setText("正在读图纸、整理玻璃清单……")
            worker = _SheetIndexWorker(p["src"], self)
            worker.progress.connect(lambda text, j=job: self._on_job_progress(j, text))
        else:
            self._hint.setText("正在读立面图")
            worker = _TakeoffWorker(p["src"], self)
            worker.progress.connect(lambda text, j=job: self._on_job_progress(j, text))
        self._sheet_worker = worker
        job.worker = worker
        worker.done.connect(lambda path, said, j=job: self._job_sheet_done(j, path, said))
        # 线程整个没了也要停圈：done 目前必发（run 里 try/finally 包着），但转圈不该指望别人的 run 写得对
        worker.finished.connect(lambda w=worker: self._on_worker_finished(w))
        worker.start()
        self._sync_busy()               # 停止键只有它在管

    def _job_sheet_done(self, job, path: str, said: str) -> None:
        if getattr(self, "_closing", False):
            return
        job.got(bool(path))
        unused = bool(job.params.get("unused"))
        self._sheet_notes_unused = unused
        prev_landing, self._landing_job = self._landing_job, job
        try:
            if job.kind == "sheet":
                self._on_sheet_index_done(path, said)
            else:
                self._on_takeoff_done(path, said)
        finally:
            self._landing_job = prev_landing   # 还原：模态窗里另一条落地过也不串（2026-10-21 复核）
        self._end_job(job, [path], self._notes_unused_said(path, said, unused))

    def _on_job_planned(self, job, plan, why: str) -> None:
        """填单据那一条填好了。缺格子时：只有这一条、人就在这一页上 = 当场弹缺漏确认窗（照原先的样子）；
        否则停在「待补 N 格」，人点这一条才弹（`_finish_plan_job`），后面的照常往下转。"""
        if getattr(self, "_closing", False):
            return
        job.plan, job.why = plan, str(why or "")
        plans = plan if isinstance(plan, list) else [plan]
        asks = sum(len(getattr(x, "asks", None) or []) for x in plans
                   if x is not None and getattr(x, "ok", False))
        job.got(any(x is not None and getattr(x, "ok", False) for x in plans))
        ask_missing = bool(asks) and self._confirm_missing()
        # 外协单（2026-11-23）：落文件之前恒要人在确认窗里定（离屏不弹窗时照工艺审核的缺省出）——同缺格子的那一条：
        # 人就在这一页上当场弹，否则停在队里等人点
        # 手画图转绘（2026-12-02）同理：出图之前恒要人在确认窗里对着原图核
        to_confirm = self._exec_dialogs and any(
            x is not None and getattr(x, "ok", False) and getattr(x, "kind", "") in ("outsource", "redraw")
            for x in plans)
        if ask_missing or to_confirm:
            from bll.inbox.outsource_doc import WAITING_TEXT

            job.await_answers(asks, "" if ask_missing else WAITING_TEXT)
            if self._running_job is job:
                self._running_job = None
            self._render_job(job)
            if not self._pop_now(job):
                return
        self._finish_plan_job(job)

    def _pop_now(self, job) -> bool:
        """缺漏确认窗当场弹不弹：这一条是排队那一刻就当场开跑的、现在队里没有别的没完的、人就在这一页上
        （或眼睛的整理小窗借着这一页）。离屏（`_exec_dialogs=False`）本来就不弹窗，照原先的样子当场落文件。"""
        if not job.solo:
            return False
        if any(j is not job and j.is_open() for j in self._jobs):
            return False
        if not self._exec_dialogs:
            return True
        return self._in_view()

    def _in_view(self) -> bool:
        return bool(self._compact) or self.isVisible()

    def _finish_plan_job(self, job) -> None:
        """问缺漏（要问的话）、落文件、摆进右栏，这一条记成完了。人点「先不出」= 这一条作废（没转成）。"""
        prev_landing, self._landing_job = self._landing_job, job
        try:
            paths, said = self._land_plan(job.plan, job.why, job.label, bool(job.params.get("unused")))
        finally:
            self._landing_job = prev_landing   # 还原：模态窗里另一条落地过也不串（2026-10-21 复核）
        self._end_job(job, paths, said)
        self._pump()

    def _on_worker_finished(self, worker) -> None:
        """队里一条线程收尾（接 finished：成功 / 失败 / 异常三条路都走到这里）：放下一条。"""
        if self._export_worker is worker:
            self._export_worker = None
        if self._sheet_worker is worker:
            self._sheet_worker = None
        job = self._running_job
        if job is not None and job.worker is worker:
            if not job.got_result and not getattr(self, "_closing", False):
                # 线程没交回结果就收了（run 里出了没接住的岔子）：这一条作废，队接着往下
                self._end_job(job, [], "转换时出错了。")
            elif self._running_job is job:
                self._running_job = None
        self._sync_busy()
        self._resniff_deferred()   # 这条活拿着 pdfium 时落进框的 PDF，现在判（bll/pdfium_guard）
        self._sync_convert_choices()
        self._pump()

    def _render_job(self, job) -> None:
        queue = getattr(self, "_queue", None)
        if queue is None:
            return
        tone = "warn" if job.state in (fq.AWAITING, fq.FAILED) else ""
        queue.show_job(job.seq, job.name, job.state_text(), job.marks(),
                       "" if job.is_open() else job.said, tone)

    def _job_of(self, seq):
        return next((j for j in self._jobs if j.seq == int(seq)), None)

    def _on_queue_clicked(self, seq: int) -> None:
        """点队里一条：待补的弹缺漏确认窗；转好了的选中「转出来的文件」里那一份。"""
        job = self._job_of(seq)
        if job is None:
            return
        if job.state == fq.AWAITING:
            self._finish_plan_job(job)
        elif job.state == fq.DONE:
            self._select_products_of(job)

    def _on_queue_activated(self, seq: int) -> None:
        """双击转好了的一条：打开它转出来的（第一份）文件，同「转出来的文件」里双击。"""
        job = self._job_of(seq)
        if job is None or job.state != fq.DONE or not job.products:
            return
        from bll.files_open import open_file

        _ok, said = open_file(job.products[0])
        self._hint.setText(said)

    def _select_products_of(self, job) -> None:
        from PySide6.QtCore import QItemSelectionModel

        table = self._products
        rows = [i for i, r in enumerate(self._product_rows) if r.get("job") == job.seq]
        table.clearSelection()
        model = table.selectionModel()
        for i in rows:
            model.select(table.model().index(i, 0),
                         QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        if rows:
            table.scrollTo(table.model().index(rows[0], 0))

    def _queue_menu(self, job):
        """队里一条的右键：对照（转好了的）/ 停止（在转、停得下来的）/ 拿掉（不在转的）。没有这一条就几项全灰。"""
        from PySide6.QtWidgets import QMenu

        menu = QMenu(self.dialog_parent())
        act = menu.addAction("对照", lambda j=job: self._compare_job(j))
        act.setEnabled(bool(job is not None and job.state == fq.DONE and job.products))
        act = menu.addAction("停止", lambda j=job: self._stop_job(j))
        act.setEnabled(bool(job is not None and job.state == fq.RUNNING and hasattr(job.worker, "request_stop")
                            and getattr(job.worker, "stoppable", True)))
        act = menu.addAction("拿掉", lambda j=job: self._drop_job(j))
        act.setEnabled(bool(job is not None and job.state != fq.RUNNING))
        return menu

    def _on_queue_menu(self, seq: int, pos) -> None:
        self._exec_menu(self._queue_menu(self._job_of(seq)), pos)

    def show_queue_menu(self) -> None:
        """队里一条的右键菜单真 exec 一次（自检菜单闸门 `main.selftest_menu_targets` 与 Win7 点击那一关用：
        从队里第一条弹；队空着时几项全灰，照样要真 exec 过）。"""
        menu = self._queue_menu(self._jobs[0] if self._jobs else None)
        self._exec_menu(menu, self._queue.mapToGlobal(self._queue.rect().center()), force=True)

    def _exec_menu(self, menu, pos, *, force: bool = False) -> None:
        if not (self._exec_dialogs or force):
            menu.deleteLater()           # 离屏用例：不真 exec（同「要转的文件」那个菜单）
            return
        try:
            menu.exec(pos)
        finally:
            try:
                menu.deleteLater()
            except RuntimeError:
                pass                     # PySide2 上 Qt 可能已在 exec 里把它删了

    def _stop_job(self, job) -> None:
        """只停在转的这一条（排着的照常往下转）。"""
        worker = job.worker if job is not None else None
        if job is None or job.state != fq.RUNNING or not hasattr(worker, "request_stop") \
                or not getattr(worker, "stoppable", True):
            return
        job.stop_requested = True
        worker.request_stop()
        self._hint.setText("正在停……这一次不会出文件。")
        self._stop_btn.setEnabled(False)
        self._stop_btn.setText("正在停…")

    def _drop_job(self, job) -> None:
        """拿掉一条（排着的就不转了；待补的作废；转完了的从队里收走）。在转的那一条拿不掉（先停）。"""
        if job is None or job.state == fq.RUNNING or job not in self._jobs:
            return
        self._jobs.remove(job)
        self._queue.drop_job(job.seq)
        self._discard_job_plans(job)

    @staticmethod
    def _discard_job_plans(job) -> None:
        """这一条不落文件了（拿掉 / 退出时还待补）：填好的单据挂着的临时文件（编号对照图）删掉。"""
        from bll.formats.any_export import discard_plan

        plan = getattr(job, "plan", None)
        for one in (plan if isinstance(plan, list) else [plan]):
            if one is not None:
                discard_plan(one)

    def unsaved_reason(self) -> str:
        """有排着 / 待补的转换时说一句（壳层的退出确认接它；在转的那一条由「整理页还在转换。」那句说）。"""
        waiting = [j for j in self._jobs if j.state in (fq.QUEUED, fq.AWAITING)]
        if not waiting:
            return ""
        return f"整理页还有 {len(waiting)} 条转换没做完"

    # ---- 对照（2026-10-21）

    def _compare_job(self, job) -> None:
        if job is None or not job.products:
            return
        self._open_compare(job.sources, [(p, Path(p).name) for p in job.products], job.notes, job.name)

    def _product_menu_extra(self, menu, rows) -> None:
        """「转出来的文件」右键：预览、发送到、修改、改名、拿掉、「对照」（左边原件、右边这一份）、存成本厂格式。
        原先还有「录入 ERP…」（2026-10-24，给 ERP 助手插件存待录入单）；插件 2026-12-08 弃用、12-09 删了。
        录进 ERP 只在资源页录这一单「已制合同」里的合同（2026-11-20）。"""
        row = getattr(menu, "anchor_row", None) or (rows[0] if len(rows) == 1 else None)
        menu.addSeparator()
        picked = [r for r in (rows or []) if isinstance(r, dict)] or ([row] if row else [])
        # 预览打在鼠标下那一份上、「发送到」打在选中的那几份上（2026-12-07 第 9 条）；双击照旧是「修改」
        path = str(row.get("src_path") or "") if isinstance(row, dict) else ""
        act = menu.addAction(_ft.PRODUCT_PREVIEW, lambda p=path: self._preview_file(p))
        act.setEnabled(bool(path))
        from activity.save_as import add_entries
        from bll.widgets import folder_text

        sends = [str(r.get("src_path")) for r in picked if r.get("src_path")]
        add_entries(menu, [(folder_text.SEND_TO, bool(sends), self._send_entries(sends, products=True))])
        # 修改 / 改名打在鼠标下那一份上；「从列表里拿掉」打在选中的那几份上（2026-11-23）
        act = menu.addAction(_ft.PRODUCT_EDIT, lambda r=row: self.edit_product(r))
        act.setEnabled(bool(row and row.get("src_path")))
        act = menu.addAction(_ft.PRODUCT_RENAME, lambda r=row: self.rename_product(r))
        act.setEnabled(bool(row and row.get("src_path")))
        act = menu.addAction(_ft.PRODUCT_DROP, lambda rs=picked: self.drop_products(rs))
        act.setEnabled(bool(picked))
        act = menu.addAction("对照", lambda r=row: self._compare_product(r))
        act.setEnabled(bool(row and row.get("src_path")))
        if self._can_save_format():
            # 「其他」那张空白表存成本厂的出单格式（2026-12-03）：去设置页「出单格式」那一组标记、交一版
            act = menu.addAction(_tx_doc.SAVE_AS_FORMAT, lambda r=row: self.save_blank_as_format(r))
            act.setEnabled(bool(isinstance(row, dict) and row.get("blank")))

    @staticmethod
    def _can_save_format() -> bool:
        """「存成本厂格式」摆不摆：设置页「出单格式」那一组这个人用得了（岗位、看得到 AI 规则）才摆。"""
        from bll.auth import features, limits

        return limits.can_view_rules() and features.allowed("settings.doc_templates")

    def save_blank_as_format(self, row) -> str:
        """「存成本厂格式」：带着「其他」那张空白表去设置页「出单格式」，在标记窗里标一遍、交一版（新建格式）。"""
        blank = row.get("blank") if isinstance(row, dict) else ""
        if not blank or not Path(str(blank)).is_file():
            self._hint.setText(_tx_doc.NO_BLANK)
            return _tx_doc.NO_BLANK
        return self.go("settings", {"focus": "doc_templates", "new_from": str(blank)}) or ""

    @staticmethod
    def _erp_of(plan):
        """落好的那一份是按哪种版式、真印出去什么（「存进文件夹」新建文件夹时预填客户与交期用，`to_folder.new_folder_prefill`）；
        不是厂里版式填出来的回 None。
        读 `render_plan` 挂回来的 `final_data / final_values`（人在缺漏确认窗里补过的），没有才退回填表那一刻的 `form.data`。"""
        form = getattr(plan, "form", None)
        data = getattr(plan, "final_data", None)
        if not isinstance(data, dict):
            data = getattr(form, "data", None)
        values = getattr(plan, "final_values", None)
        if not isinstance(values, dict):
            values = getattr(form, "values", None)
        if plan is None or getattr(plan, "kind", "") != "layout" or not isinstance(data, dict):
            return None
        return {"layout": str(getattr(plan, "layout_key", "") or ""), "data": dict(data),
                "values": dict(values) if isinstance(values, dict) else {}}

    # 「录进 ERP」直连录（2026-11-18）原先也在这里（`_erp_push_for`）；2026-11-20 起只录「已制合同」里的合同，
    # 在资源页录（`orders_activity._erp_push_final`），这一页不再开 `ErpPushFlow`

    def _compare_product(self, row) -> None:
        if not row or not row.get("src_path"):
            return
        path = str(row["src_path"])
        self._open_compare(list(row.get("sources") or []), [(path, Path(path).name)],
                           str(row.get("notes") or ""), Path(path).name)

    def _open_compare(self, sources, products, notes: str, title: str = "") -> None:
        """开对照窗（`ui/widgets/compare_dialog.py`，读文件在它自己的线程里）。离屏（`_exec_dialogs=False`）
        只建不 exec，建好的那扇留在 `last_compare` 给用例看。"""
        from ui.widgets.compare_dialog import CompareDialog

        old = getattr(self, "last_compare", None)
        if old is not None:
            try:
                old.shutdown()
                old.deleteLater()
            except RuntimeError:
                pass                     # 已经被 Qt 释放了
        dlg = CompareDialog(self.dialog_parent(), originals=list(sources or []), products=list(products or []),
                            notes=notes, title=title)
        self.last_compare = dlg
        if not self._exec_dialogs:
            return
        try:
            dlg.exec()
        finally:
            self.last_compare = None
            dlg.shutdown()
            dlg.deleteLater()

    def _on_export_done(self, path: str, said: str, fmt: str) -> None:
        if getattr(self, "_closing", False):
            return                   # 正在退出：排队送到的结果不再弹窗、不再登记产物（2026-10-04 复核）
        self._hint.setText(said)
        self._show_handoff_note()
        if path:
            from bll.formats.any_export import DOC_KIND

            # 几份图纸分开转出来的是一串（`_drawings_pdf` 用换行接起来）：一份一行摆进「转出来的文件」
            for one in path.split("\n"):
                if one:
                    self._add_product(one, fmt, doc_kind=DOC_KIND)
            self.notify_stage_changed()

    def _export_underlay(self) -> None:
        """图片 / 扫描件 → 描图底 DXF。扫描件先落一张 PNG（`image_for_cad`），两步都在线程里。"""
        self._run_dxf(_dxf_underlay, "DXF（描图底）")

    def _export_sketch(self) -> None:
        """手画图自动描线成 DXF 参考稿（与 _export_underlay 同口径：不抛，结果写提示条）。"""
        self._run_dxf(_dxf_sketch, "DXF（自动描线）")

    def _export_redraw(self) -> None:
        """对内绘图 / 对外绘图（2026-12-02 手画图转绘，2026-12-10 分两份）：照公司库里那一份绘图标准重画一张 DXF。
        框里有图（手画图 / PDF 图纸 / CAD 图纸）就先读成参数，框空着就从一张空表填起；
        两种都要人在确认窗里定了才出图（`_render_redraw`）。排进队走「读 → 等人确认 → 落文件」那条路。"""
        if getattr(self, "_closing", False):
            return
        which = "out" if self._current_option() == _planner.REDRAW_OUT else "in"
        name_zh = _planner.REDRAW_OUT_NAME if which == "out" else _planner.REDRAW_NAME
        src = self._source_path
        if src:
            src = self._copy_of(self._paged, src) or src      # 选了页的扫描件 PDF 只读那一页
        job = self._new_job("plan", f"DXF（{name_zh}）", params={
            "redraw": True, "which": which, "src": [src] if src else [], "name": self._source_name or "",
            "unused": bool(self._own_notes())})
        self._submit(job)

    def _render_redraw(self, plan) -> tuple[str, str, bool]:
        """弹确认窗（左原图、中参数、右预览），人点了「出图」才画。回 (产物路径, 一句话, 出没出成)。
        离屏（`_exec_dialogs=False`）不弹窗：参数没有待核的、画得出就直接出，否则那一句就是原因。"""
        from bll.dwg import redraw_review
        from bll.formats import redraw

        spec = plan.spec
        # 客户 CAD 上直接读的一片一页（2026-12-12）：「出图」每一片各出一张
        pieces = [(str(p.get("title") or ""), p["spec"]) for p in (getattr(plan, "pages", None) or [])
                  if isinstance(p, dict) and "spec" in p]
        if self._exec_dialogs:
            from ui.widgets.redraw_dialog import RedrawDialog

            dlg = RedrawDialog(spec, plan.std, self.dialog_parent(), image=plan.image, note=plan.note,
                               title=getattr(plan, "title", ""), pages=getattr(plan, "pages", None) or None,
                               std_out=getattr(plan, "std_out", None))
            try:
                if dlg.exec() != QDialog.DialogCode.Accepted:
                    return "", redraw.CANCELLED_SAID, False
                spec = dlg.spec()
                pieces = dlg.specs() or pieces
            finally:
                dlg.deleteLater()
        else:
            for _title, one in (pieces or [("", spec)]):
                status = redraw_review.status(one, plan.std)
                if not status.can_draw:
                    return "", " ".join(s for s in (plan.note, status.said) if s), False
        conn, no_db = self._db_or_why()
        try:
            if pieces:
                path, said = redraw.render_pieces(plan, pieces, conn=conn)
            else:
                path, said = redraw.render_redraw(plan, spec, conn=conn)
        finally:
            if conn is not None:
                conn.close()
        if path and no_db:
            said += f"（这份产物没登记进档案：{no_db}）"
        return path, said, bool(path)

    # ------------------------------------------------------------ 杂项

    def _scan_row_dict(self, i: int) -> dict | None:
        table = self._table_data
        rows = table.detail_rows if table else []
        if not (0 <= i < len(rows)):
            return None
        row = rows[i]
        return {"glass_no": row.get("glass_no"), "index": row.index}

    # ------------------------------------------------------------ 生命周期

    def refresh(self) -> None:
        self._sync_context()
        self._ensure_choices()
        self._carry_inbox()

    def choose_target(self, target: str, option: str = "") -> str:
        """代人选「转成什么格式」与第二个框。成了返回空串；认不得那个目标就说为什么。

        第二个框的值**先记进 `_option_wanted` 再换目标**：换目标会整个重建第二个框，
        重建时认的就是这个「想要哪一条」（那条「选了却被弹回去」的修法，doc 21 §六-6）。
        """
        i = self._fmt_combo.findData(target)
        if i < 0:
            return f"不认识「{target}」这种格式。"
        self._option_wanted = option
        if self._fmt_combo.currentIndex() == i:
            self._on_target_changed()
        else:
            self._fmt_combo.setCurrentIndex(i)
        j = self._layout_combo.findData(option)
        if j >= 0:
            self._layout_combo.setCurrentIndex(j)
        return ""

    def _show_handoff_note(self, keep: bool = False) -> None:
        """把「框里原先的 N 份文件已先拿出去」接在提示条现在那句前面（`apply_params` 交接那一趟）。

        `keep=True`：这一趟还在后台跑，结果那一句（`_on_export_done` / `_on_sheet_index_done` /
        `_on_doc_planned`）出来时再接一次——进度句会把它盖掉，而清掉了几份这件事要一直看得见
        （2026-09-24 复核 #1「清掉了几份要说出来，不许悄悄换掉」）。
        """
        note = getattr(self, "_handoff_note", "")
        if not note:
            return
        text = self._hint.text()
        if not text.startswith(note):
            joined = f"{note}　{text}" if text else note
            if text and text == getattr(self, "_blocked_shown", ""):
                # 还是那句「转不了」：换成能转之后要认得出、撤得掉（`_clear_blocked_note`）
                self._blocked_shown = joined
            self._hint.setText(joined)
        if not keep:
            self._handoff_note = ""

    def _confirm_handed_over(self) -> None:
        """交接那一趟的「确认」。起了后台活就把那句留到结果出来，没起（当场转完 / 当场拦下）就当场接上。"""
        before = list(self._workers())
        # 这一趟框里只能是交过来的那一批：框底下早先写的临时信息不混进去（字照旧留在框里，2026-10-05）
        self._ignore_notes_once = True
        try:
            self._on_confirm()
        finally:
            self._ignore_notes_once = False
        started = any(all(w is not b for b in before) for w in self._workers())
        self._show_handoff_note(keep=started)

    def apply_params(self, params: dict) -> str:
        """`paths` / `target` / `option` / `run` 是 2026-09-24 加的：首页「图纸信息提取」那张卡
        把选好的图纸交过来、选好「转 Excel」、直接开跑。**开跑走的是这一页自己的「确认」**
        （`_on_confirm`），`_convert_blocked` 那十道拦截一道不少；拦下了就说为什么、不开跑。

        2026-09-28 删读图纠错时一并拿掉的：`path` + `drawing_no`（核对页双击图纸类发现跳过来、
        把视野挪到图号上——核对页现在把 DXF 直接交给 CAD 打开，这条路没有调用方了）
        与 `focus="readhints"`。老调用方传进来的这几样落到最后那句缺省话上。

        **返回值是给调用方（AI 回灌、用例）的，提示条上写的是另一句**（2026-09-28
        铁律 12 特例二）：送给模型的话可以带「回资源页…」这类指路，但同一句不许再写到这一页的
        提示条上——提示条只写这一下的结果。首页跳过来之后**不摆**这个返回值（人已经站在这一页上，
        `home_activity.run_quick_action`），所以凡是人得知道的结果都要落在这一页的提示条上：
        「框里原先的 N 份文件已先拿出去」由 `_handoff_note` 写上提示条，一直跟到这一趟转完的
        那句话（`_show_handoff_note`）。
        """
        focus = str(params.get("focus") or "").strip()
        many = [str(p) for p in (params.get("paths") or []) if p]
        target = str(params.get("target") or "").strip()
        # 点名一单（首页「导出合同」「图纸信息提取」先挑云文件夹再直接进这一页，2026-10-07）：钉成这一页的
        # 当前单（`order_context`）。资源页「导出订单/合同」交过来的不带编号——认资源页的当前单，先前钉的作废
        pin_why = ""
        if params.get("order_id") is not None:
            pin_why = self._pin_order(params.get("order_id"))
            if pin_why:
                self._hint.setText(pin_why)
        elif focus == "pick_order_file":
            self._pinned_order = None
            self._sync_context()
        if params.get("order_id") is not None or focus == "pick_order_file":
            self._carry_inbox()             # 当前单换了：收件箱的资料跟着换（进门那一次带的是换之前那一单）
        if many or (target and params.get("run")):
            from PySide6.QtCore import QTimer

            # 交过来一批文件**并且要直接开跑**时，框里只能是这一批（2026-09-24 对抗式复核 #1）：
            # 这个框一个会话里一直留着人放过的文件（那是正常用法），`open_paths` 又只会往里加——
            # 于是框里原先有一份合同 PDF 时，首页「图纸信息提取」交过来的图纸被并在它后面，
            # 开跑的不是图纸清单、是花钱的通用转格式（合同 + 图纸并成一份），还登记成产物。
            # 清框走框自己的 `clear_files`：它发 changed，`_on_source_box_changed` 把
            # `_source_paths / _source_path / _table_data / _reviewed_for` 一并归零，
            # 这一页的状态与框里摆着的东西不会对不上。清掉了几份要说出来，不许悄悄换掉。
            dropped = 0
            if many and params.get("run"):
                # 两边按框自己存路径的写法比（`str(Path(p))`、不分大小写）：文件对话框给的是正斜杠，
                # 框里存的是反斜杠，照字面比会把「交过来的正是框里那份」也数成「拿出去了」
                handed = {str(Path(p)).lower() for p in many}
                dropped = sum(1 for p in self._src_box.paths()
                              if str(Path(p)).lower() not in handed)
                self._src_box.clear_files()
            said = self.open_paths(many) if many else ""
            # 清掉了几份是**这一下的结果**，要写在这一页上、一直跟到这一趟转完的那句话
            # （首页跳过来之后不再摆这一页的返回值——那是回给模型的话，2026-09-28 铁律 12）
            self._handoff_note = f"框里原先的 {dropped} 份文件已先拿出去。" if dropped else ""
            if dropped:
                said = (f"框里原先的 {dropped} 份文件已先拿出去，这一趟只转刚交过来的这 "
                        f"{len(many)} 份。　{said}")
            if target:
                wrong = self.choose_target(target, str(params.get("option") or ""))
                if wrong:
                    self._show_handoff_note()
                    return (f"{said}　{wrong}").strip()
            if params.get("run"):
                why = self._convert_blocked(self._current_target())
                if why:
                    self._show_handoff_note()
                    return (f"{said}　没有开始转：{why}").strip()
                # 同「从这一单的文件里选」那条：排到事件循环下一轮再开跑，别把壳层的切页卡在半路
                self._show_handoff_note(keep=True)
                QTimer.singleShot(0, self._confirm_handed_over)
                # 前面还有一条在转（2026-10-21 转换队列）：这一趟排进队，轮到了才转
                busy = self._running_job is not None or any(j.is_open() for j in self._jobs)
                said = (f"{said}　{'已排进队。' if busy else '已经开始转。'}").strip()
            else:
                self._show_handoff_note()
            return said
        said_bits: list[str] = []
        if pin_why:
            said_bits.append(pin_why)
        if target:
            # 只选好「转成什么格式」与第二个框、不交文件不开跑（2026-10-07：首页两张卡与资源页「导出订单/合同」
            # 进来缺省就落在加工承揽合同 / 玻璃尺寸统计上，原先落在「不指定」）。框里原有的文件不动
            option = str(params.get("option") or "")
            wrong = self.choose_target(target, option)
            if wrong:
                said_bits.append(wrong)
            else:
                chosen = self._fmt_combo.currentText()
                if option and self._current_option() == option:
                    chosen += " · " + self._layout_combo.currentText()
                said_bits.append(f"已选好「{chosen}」。")
        if params.get("files"):
            said_bits.append(self.take_library_files(params.get("files")))
        if focus == "pick_order_file":
            said_bits.append(self._open_order_file_picker())
        said = "　".join(b for b in said_bits if b)
        if said:
            return f"已打开「整理」页。{said}"
        return "已打开「整理」页——手写 / 拍照 / 扫描的料单在这里识别、核对、存为本单料单。"

    def _open_order_file_picker(self) -> str:
        """把「从这一单的文件里选（含云端）」直接端出来（资源页「导出订单/合同」、首页挑了云文件夹之后）。
        返回回给调用方的那句话（提示条上不写——挑文件的窗紧接着就弹出来）。"""
        # 接单页「导出订单/合同」跳过来（2026-09-20 用户拍板）：
        # 把「从这一单的文件里选（含云端）」**直接端出来**——人在接单页已经表达过
        # 「要出这一单的单据」，到了这儿再叫他点一次框、再从菜单里挑一次，就是让他
        # 把同一件事说两遍。
        from PySide6.QtCore import QTimer

        ctx = self.order_context()
        if ctx.get("order_id") is None:
            # 回给 AI 的这句带指路（模型要据此告诉人怎么锁定）；提示条上只写结果
            said = ("还不知道是哪一单："
                    "回资源页双击进那一单的文件夹（或在检索栏「订单号」里填完整订单号），"
                    "再点「导出订单/合同」。")
            self._hint.setText(_NO_CURRENT)
            return said
        if self._exec_dialogs:
            # **要等这一页真的显示出来再弹**：apply_params 还在壳层切页那一串调用里，
            # 当场 exec 会把导航卡在半路——调用方拿不到返回值（接单页那句提示条就写不出来），
            # 而人看到的是一个浮在旧页面上的对话框。singleShot(0) 排到事件循环下一轮。
            QTimer.singleShot(0, lambda: self._choose_order_file("any"))
        # 回给 AI 的；提示条上不写——挑文件的窗紧接着就弹出来，窗关了之后「正在列…」
        # 还挂着就是假话
        return (f"正在列{_ctx_said(ctx)}名下的文件"
                "（认的是库里的记录，不是某个目录；只在云上的会先取回本机）："
                "选一份，再在「导出 Excel 的格式」里选出订单 / 合同 / 明细 / 对账单哪一种。")
