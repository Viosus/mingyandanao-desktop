"""格式页：手写 / 拍照 / 扫描的料单 → 识别 → 自检 → 逐格人工核对 → 存为本单料单（第 11 条），
外加「读图纠错」——把图纸画出来、按图层点亮，教系统认识本厂图纸的私有约定（第 16 条）。

第二个业务阶段（接单 → **格式** → 核对 → …）的承载页。两个子页签：

- **料单转换**：把手写 / 拍照 / 扫描（PDF 第一页）的料单交给视觉模型识别成表 → 七类硬约束自检
  （bll/parsers/scan_selfcheck）→ 原图在左、表格在右逐格核对改错 → 勾选无误的行 → 转格式。
  **识别恒不可信**（CLAUDE.md 实测：6 个字段最好只对 1 个），有 issue 的行默认不勾选，
  永远没有「识别直接入库」的路径——入库的是人核对、勾选、双击之后的值。

  2026-09-15 用户又改了一次：「转格式功能长得太复杂了，我们根本不需要预览，也不需要三个栏，
  就左边栏里放进去文件，中间有个确认按钮，下面有栏位选择转化格式，右边栏里出现了文件的
  转化完的文件名字，让这个文件可以直接从框里拖出去或者存进选中的云文件夹。」现在是三个框：
    左 = 一个拖放框（`CheckDropBox`，与核对页同一个控件，开 `single=True` 只装一份
         ——转格式整条链只认一份源文件，框里摆两份却只转一份就是界面骗人）；
         点一下弹菜单：从本单/云端选、从电脑选、清空。
    中 = 「确认转换」按钮 + **按钮下面**那个格式栏位（用户指定的顺序）。转不了时按钮是灰的，
         **理由就写在栏位下面**，不只藏在 tooltip 里（铁律 6）。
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
  xls / 文字版 PDF / DXF 摆进左框只为让人看见文件名，中间那格会说清为什么转不了。
  `_PURPOSE_TEXT` 回答「做订单和合同要哪种格式」，口径照 CLAUDE.md：
  Excel 料单与合同、文字版 PDF 合同在接单页「导入资料」直接入库，不必经过这一页；
  扫描件与图片只能在这里识别，且**恒不自动入库**，必须逐格核对、勾选、走
  「存为本单料单」（2026-09-16 之前是格式下拉里的「转 Excel 并存为本单料单」一条，
  下拉简化后搬成中栏一颗按钮）。**这段话不再常显在页面上**（2026-09-25 用户拍板：
  纯说明文字删掉，结果只说一句短话）——它挂在「要转的文件」那个框的悬停提示里，
  想看的人把鼠标停上去就有，页面本身只剩框、按钮与那一行提示条。
  **眼睛的整理小窗更干净一层**（2026-09-27 用户拍板 #16「只留功能、不留说明文字」）：
  `set_compact_chrome(True)` 把两个文件框里那句「把文件拖到这里…」与提示条上的闲话（`_IDLE_HINT`）
  收掉——话不丢，挪进框与「确认转换」的悬停提示；提示条只剩为什么转不了 / 转出来什么 / 进行到哪。
  「转成什么格式」那行标题**留着**（它是功能标签，提示条上那几句「在「转成什么格式」里选…」指的就是它）。
  小窗还东西之前 `set_compact_chrome(False)` 逐项放回。
  拖一份 DWG/DXF 进来**不再自动跳到「读图纠错」页签**（2026-09-15）：文件是人放进转格式
  那个框的，把人甩到另一个页签会让他以为自己点错了；图照旧读进去，那边要用。

- **读图纠错**：打开一张 DXF（DWG 经 CAD 通道先转），图画在左边，右边列本图的图层：点哪一层
  哪一层亮、其余压暗；含义在清单里双击填、进读图词典（read_hints，pending → confirmed 闭环）；
  confirmed 的认知会拼进读图提示词。**这一步没有 AI 参与**——是人教系统，系统绝不猜（铁律 3），
  页面明白写出读到了什么（图号 / 文字 / 块）、教过的层有几个。

2026-09-08 用户三条意见后的重做：
- 「AI 识别不仅要做图纸的，也要做料单的，有些料单是手写的」：识别本来就在这一页，但产物只能
  导到导出目录、与订单无关，接单页那一单还是没有料单——现在识别件可以从本单文件夹里挑，
  核对完一键存成本单料单，核对页接着跑；扫描件 PDF 也能识别。
- 「格式界面的操作逻辑要修改」：顶部常显当前单（接单页检索栏锁定的那一单），两个页签都能
  「从本单文件里选」要转的文件，也能拖进来或从电脑上选。
- 「读图纠错根本看不到图，光分了图层，根本不知道 AI 到底有没有纠错」：见上。

识别与读图都跑在 QThread（打视觉模型几秒到几十秒、大图展平也要一两秒，不能卡界面；
worker 不碰控件）。
"""

from __future__ import annotations

import logging

from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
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
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from ui.styles.loader import mark_table, set_btn_role, wire_button_cursors
from ui.widgets.busy_spinner import BusyHintRow
from ui.widgets.drag_feedback import PageDragFeedback

log = logging.getLogger(__name__)

#: 识别表的列 = ScanTable 的列 + 前置的勾选列
_CHECK_COL = 0

#: **后缀只用来在「从这一单的文件里选」里粗筛文件名，不再决定任何功能能不能用**
#: （2026-09-16 用户「不要让后缀影响功能，就算我没放『料单』的后缀，也要可以正常转格式」）。
#: 那张列表来自 files 表，绝大多数文件本机没有实体（都在 OSS 上），逐份取回来判内容
#: 等于把整单下载一遍。真正的判据一律是 `bll/formats/sniff.sniff`，在文件落进框、
#: 拿得到本体那一刻判一次，结果存在 `self._sniff` 上给格式框的判据用
#: （`_options_for` / `_convert_blocked`；原先那棵转换树 2026-09-16 已换成下拉）。
_DRAWING_SUFFIXES = (".dxf", ".dwg")

def _shrinkable(combo) -> None:
    """让下拉能跟着栏位缩窄。

    QComboBox 的最小宽度默认由**最长的那一条**撑着，于是一条长文案就能把整页的最小宽度
    顶上去——2026-09-16 用户报的「开对话框时格式界面 ui 有重叠」正是这么来的
    （那条 39 个字的选项一个人要 498px）。改成按「最少显示几个字」算，长的那条在框里
    显示成省略号，全文在 tooltip 里。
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
_TARGETS = (
    ("xlsx", "转 Excel"),
    ("pdf", "转 PDF"),
    ("docx", "转 Word"),
    ("dxf", "转 DXF"),
    ("image", "转图片"),
    ("text", "提取文字"),
)

#: 目标 → 一句说明。挂在确认按钮的 tooltip 上，**不占版面**
#: （用户：「『转成什么格式』的选择框下面保持干净，不要写任何的备注」）
_TARGET_TIPS = {
    "xlsx": "把这份文件的内容整理成一张表出成 Excel。图纸缺省出「玻璃清单 + 每张小图 + 图号对照」"
            "（加工图与编号图一起放进来，图号才对得上），下面选合同 / 订单版式就让 qwen 从图上填单据；"
            "已经认出料单表的，按你勾选的行出。",
    "pdf": "把这份文件的内容整理成一张表出成 PDF。",
    "docx": "把这份文件的内容整理成一张表出成 Word。",
    "dxf": "出 CAD 能打开的 DXF。具体哪一种做法在下面那个框里选——能选哪几种由这份文件本身决定。",
    "image": "出 PNG 图片。CAD 图纸按小图一页一张画出来；PDF 是逐页渲成图。"
             "下面那个框里选怎么分页。",
    "text": "把文件里的文字提取出来。下面那个框选输出的格式：原样纯文字（不花 token），"
            "或让 qwen 按语义整理成分段文字 / Excel 表格 / Word（图纸缺省走整理那条：图上的文字是散着的，"
            "哪条标注属于哪片玻璃要靠语义对应）。图片与扫描件由 qwen 视觉逐字抄录，产物标成识别件。",
}

#: 「提取文字」下面那个框：输出文本的格式（2026-09-22 用户「提取文字这个功能也要过模型，因为需要
#: 整理成表格……也要有框可以选输出文本的格式」）。值 → (落地格式, 右栏显示的名字)。
#: 空串 = 原样纯文字（不经过模型，老行为）；其余三条走 `export_content_as`（qwen 的 `to_document`）。
_TEXT_OPTIONS = {
    "ai_txt": ("txt", "文字（qwen 整理）"),
    "ai_xlsx": ("xlsx", "Excel（qwen 整理）"),
    "ai_docx": ("docx", "Word（qwen 整理）"),
}

#: 图纸转 PDF / 图片时怎么分页（值对上 `bll/dwg/to_pdf.PAGE_MODES`）
_PAGE_MODES = (
    ("auto", "自动分页（有图框就按图框切）",
     "先按图框 / 视口逐张裁；切不出来就退到图纸空间的布局；都没有就整张排一页。"),
    ("tile", "按 A4 平铺切页",
     "没有图框可切、整张又挤得看不清时用这条：按「纸上的字不小于 1.8 毫米」定比例，"
     "把图切成一格一格的 A4，所有页同一个比例，可以拼起来看。"),
    ("layout", "按图纸的布局（整张图纸）",
     "一个布局出一页，出来的是设计师排好的那整张图纸（含图签）。"),
    ("whole", "整张图挤成一页",
     "不分页，整张图缩到一页 A4 上——只适合先看个大概。"),
)

#: 三种「整理成一张表」的目标（版式对这三种都管用——2026-09-16 用户
#: 「excel 转 pdf 的时候也需要可以选择导出的格式」）
_TABLE_TARGETS = ("xlsx", "pdf", "docx")

#: 「其他」：人自己放一张空白表当版式（2026-09-20 用户第 2 条）。
#: **这个字面量与 `bll.formats.any_export.CUSTOM_LAYOUT` 必须一样**，两边不一致时
#: 界面选了「其他」而 bll 认不出，是那种一声不吭的失败。
#: 为什么不直接 import 过来：这个文件**一个模块级的 bll import 都没有**（四十多处全是
#: 函数里现导），而 `any_export` 一进来就拖着 openpyxl / ai_convert / content / excel_layouts
#: ——页面建得起来是在启动路上的事。所以照本仓已有的办法：各写一份 + 用例钉死两边相等
#: （同 `sheets.is_scale_pair is pdf_scale.is_scale_pair` 那条）。
_CUSTOM_LAYOUT = "other"

#: 第二个框的标题，跟着目标变
_OPTION_LABEL = {
    "xlsx": "导出 Excel 的格式",
    "pdf": "导出 PDF 的格式",
    "docx": "导出 Word 的格式",
    "dxf": "转 DXF 的做法",
    "image": "怎么分页",
    "text": "输出文本的格式",
}

#: 「转 DXF」下面那几种做法 → 各自的出口方法名
_DXF_HANDLERS = {
    "numbering": "_export_dxf",
    "underlay": "_export_underlay",
    "sketch": "_export_sketch",
    "pdf_raw": "_export_pdf_dxf",
    "pdf_scaled": "_export_pdf_dxf_scaled",
}

#: 「要拿去做订单和合同，系统需要哪一种格式的文件」（2026-09-14 用户第 4 条）。
#: 口径照 CLAUDE.md：能自动读出逐片明细/价表的才算数；扫描件与图片恒不自动入库。
#: 2026-09-25 起不再作为一段常显文字摆在页面上（用户：纯说明删掉），只挂在
#: 「要转的文件」那个框的悬停提示里；话里点名的按钮名有用例盯着，改按钮名要一起改。
_PURPOSE_TEXT = (
    "这一页能做三类事：提取任何文件里的文字；把 PDF / Word / txt / 图片 / 扫描件的内容整理成 Excel"
    "（qwen 整理，数字回原文核查）；把料单（图片、扫描件、Excel）转成 PDF / Word / DXF 编号图或存为本单料单。"
    "要拿去做订单和合同：系统认的是「能读出逐片明细或价表」的文件——Excel 料单与合同、文字版 PDF 合同"
    "在资源页「导入资料」直接入库；手写、拍照、扫描件先点「按料单识别」，识别出来的一律不自动入库："
    "点「存为本单料单」会先弹逐格核对窗，勾上没问题的行才存。图片转 CAD 只能出描图底与描线参考稿。"
)

#: 本图图层表的列
_LAYER_COLS = ("显示", "图层", "实体数", "含义（双击填写）", "状态")
_LAYER_SHOW, _LAYER_NAME, _LAYER_COUNT, _LAYER_MEANING, _LAYER_STATUS = range(5)


class _RecognizeWorker(QThread):
    """识别一张照片 / 扫描件：读字节 → vision → selfcheck。全程不碰 Qt 控件。"""

    done = Signal(object, str)      # (ScanTable | None, 中文错误)
    image_ready = Signal(bytes)     # 读到的图片字节（PDF 是渲染出的第一页），给左侧原图看
    progress = Signal(str)          # 识别途中的一句进度（中文），给提示条

    #: 进度最快多久刷一次：流式一秒回十几段，段段刷提示条只是闪
    _PROGRESS_EVERY_S = 0.7

    def __init__(self, path: str, parent=None) -> None:
        super().__init__(parent)
        self._path = path
        self._t0 = 0.0
        self._last_progress = 0.0
        self._stop = False

    def request_stop(self) -> None:
        """用户按了「停止」。"""
        self._stop = True

    def _on_progress(self, chars: int, rows: int) -> None:
        # 跑在工作线程里：只发信号，不碰控件。
        import time

        now = time.monotonic()
        if now - self._last_progress < self._PROGRESS_EVERY_S:
            return
        self._last_progress = now
        self.progress.emit(
            f"模型正在回传识别结果：已到第 {rows} 行左右（已收 {chars} 字，"
            f"用时 {now - self._t0:.0f} 秒）……")

    def run(self) -> None:  # noqa: D102
        try:
            import time

            from bll.parsers.scan_material import read_image_bytes, recognize_material_photo
            from bll.parsers.scan_selfcheck import selfcheck
            from bll.store import db

            data, err = read_image_bytes(self._path)
            if err:
                self.done.emit(None, err)
                return
            self.image_ready.emit(bytes(data))
            # 多页扫描件只识别第 1 页。以前这件事**一个字都不说**（函数 docstring 写着
            # 「其余页如实在说明里提醒」，而那句提醒从来没实现过），2026-09-16 补上。
            from bll.parsers.scan_material import pdf_page_count

            pages = pdf_page_count(self._path)
            if pages > 1:
                self.progress.emit(f"这份 PDF 共 {pages} 页，只识别第 1 页；"
                                   "其余页要单独放进来。正在发给模型……")
            try:
                conn = db.connect()
            except OSError as exc:
                # 没登录时原先落进下面那句「识别时出错了，请重试」——重试也一样（2026-09-15）
                self.done.emit(None, f"打不开数据库，没法识别：{exc}")
                return
            try:
                self._t0 = time.monotonic()
                # 不写死秒数：看图那一步 flash 几秒、max 半分钟，模型名由服务器下发的配置定
                self.progress.emit("图片已发给模型，等它看图……看完就逐行回传，进度写在这里。")
                table = recognize_material_photo(data, source_file=self._path,
                                                 conn=conn, progress=self._on_progress,
                                                 should_stop=lambda: self._stop)
                if table.rows:
                    selfcheck(table, conn=conn)
            finally:
                conn.close()
            self.done.emit(table, "")
        except Exception as e:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[format] 识别异常: {e!r}", file=sys.stderr, flush=True)
            self.done.emit(None, "识别时出错了，请重试；若反复出现请联系管理员")


class _ExportWorker(QThread):
    """任何文件 → 文字 / Excel（bll/formats/any_export）：读内容 + 调 qwen + 落文件都在线程里。

    调 qwen 要几十秒到一两分钟，主线程上跑就是「点了没反应」。与 `_RecognizeWorker` 同一套
    约定：只发信号不碰控件；`done` 三条路（成功 / 失败 / 异常）都发，收尾接 `finished`。
    """

    done = Signal(str, str)         # (产物路径，空串=没转成; 中文说明)
    progress = Signal(str)          # 转换途中的一句进度

    def __init__(self, fn, src: str, parent=None, **kwargs) -> None:
        super().__init__(parent)
        self._fn = fn
        self._src = src
        self._kwargs = kwargs           # 例如「导出 Excel 的格式」选的那种版式
        self._stop = False

    def request_stop(self) -> None:
        """用户按了「停止」。流式那一层每收一个分片查一次，断连后按正常结果返回。"""
        self._stop = True

    def run(self) -> None:  # noqa: D102
        try:
            from bll.store import db

            no_db = ""
            try:
                conn = db.connect()
            except OSError as exc:
                conn, no_db = None, str(exc)      # 没登录也能转，只是登记不进档案
            try:
                path, said = self._fn(self._src, conn=conn, progress=self.progress.emit,
                                      should_stop=lambda: self._stop, **self._kwargs)
            finally:
                if conn is not None:
                    conn.close()
            if path and no_db:
                said += f"（这份产物没登记进档案：{no_db}）"
            self.done.emit(path or "", said)
        except Exception as e:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[format] 转换异常: {e!r}", file=sys.stderr, flush=True)
            self.done.emit("", "转换时出错了，请重试；若反复出现请联系管理员")


class _DocPlanWorker(QThread):
    """「填单据」那一半（读文件 + 调 qwen），**不落文件**。

    2026-09-20 用户「如果 ai 转格式遇到缺漏信息，需要弹窗向用户确认」：确认窗只能在
    GUI 线程上弹，而填表要几十秒必须在线程里——所以劈成两半，线程只管填，
    主线程拿着 `plan.asks` 弹一次窗，人补的值并回去再渲染（渲染是纯 openpyxl，快）。
    """

    done = Signal(object, str)      # (DocPlan 或 None, 出岔子时的中文说明)
    progress = Signal(str)

    def __init__(self, src, parent=None, **kwargs) -> None:
        super().__init__(parent)
        self._src = src
        self._kwargs = kwargs
        self._stop = False

    def request_stop(self) -> None:
        self._stop = True

    def run(self) -> None:          # pragma: no cover - 线程体，离屏用例直接调 bll
        try:
            from bll.formats.any_export import plan_doc_with_layout

            plan = plan_doc_with_layout(self._src, progress=self.progress.emit,
                                        should_stop=lambda: self._stop, **self._kwargs)
            self.done.emit(plan, "")
        except Exception as e:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[format] 填单据异常: {e!r}", file=sys.stderr, flush=True)
            self.done.emit(None, "填这份单据的时候出错了，请重试；若反复出现请联系管理员")


class _SheetIndexWorker(QThread):
    """把一份或几份图纸读成「玻璃清单 + 每张小图 + 图号对照」的 xlsx。不碰任何 Qt 控件。

    2026-09-21 起接受几份一起（加工图 + 编号图放一起，图号对照才对得上）。
    """

    done = Signal(str, str)        # (产物路径或空串, 中文说明)

    def __init__(self, path, parent=None) -> None:
        super().__init__(parent)
        self._path = list(path) if isinstance(path, (list, tuple)) else path

    def run(self) -> None:          # pragma: no cover - 线程体，离屏用例直接调 bll
        from bll.formats.drawing_sheets import export_sheet_index_xlsx
        from bll.store import db

        conn = None
        no_db = ""
        try:
            try:
                conn = db.connect()
            except Exception as exc:  # noqa: BLE001 - 连不上库照样能导，只是不登记档案
                conn = None
                no_db = str(exc)
            path, said = export_sheet_index_xlsx(self._path, conn=conn)
            if path and no_db:
                # 导是导出来了，但没登记进档案——不说的话人以为它已经在这一单名下了（2026-09-15）
                said += f"　没登记进档案（打不开数据库：{no_db}）。"
        except Exception as exc:    # noqa: BLE001 - 线程里抛出去没人接（铁律 6）
            log.exception("整理图纸文字清单失败：%s", self._path)
            path, said = "", f"整理不出来：{exc}"
        finally:
            if conn is not None:
                conn.close()
        self.done.emit(path, said)


class _DrawingWorker(QThread):
    """读一张图纸：DWG 先转 DXF → 图层对词典（survey）→ 摊几何 → 读文字/图号。不碰控件。"""

    done = Signal(object, str)      # (payload dict | None, 中文错误)

    def __init__(self, path: str, parent=None) -> None:
        super().__init__(parent)
        self._path = path

    def run(self) -> None:  # noqa: D102
        payload = {"source": self._path, "dxf": "", "thumbnail": "", "survey": None,
                   "geometry": None, "doc": None, "said": ""}
        try:
            src = Path(self._path)
            if src.suffix.lower() == ".dwg":
                from bll.dwg.channels import DwgChannelError
                from bll.dwg.service import _cache_root, channel_hint, convert_dwg_to_dxf
                from bll.dwg.thumbnails import extract_dwg_thumbnail

                try:
                    payload["dxf"] = str(convert_dwg_to_dxf(src))
                except (DwgChannelError, OSError) as exc:
                    thumb = extract_dwg_thumbnail(src, _cache_root() / "thumbs" / f"{src.stem}.png")
                    payload["thumbnail"] = thumb or ""
                    # 原因在前；往哪儿指按通道现状说（2026-09-22 用户「说是要配通道，但是通道已经有了」：
                    # 那次是转换器对这份图吐了半截文件，通道是通的，一句「配好 CAD 通道」把人指错了地方）
                    payload["said"] = (f"{exc}　" if str(exc) else "") + (
                        "这张 DWG 没转成 DXF，只能看内嵌缩略图，图层读不出来。"
                        if thumb else
                        "这张 DWG 没转成 DXF，也没有内嵌缩略图。") + channel_hint()
                    self.done.emit(payload, "")
                    return
            else:
                payload["dxf"] = str(src)

            from bll.dwg.dxf_reader import read_dxf
            from bll.dwg.geometry import extract_geometry
            from bll.readhints.survey import record_survey, survey_dxf
            from bll.store import db

            try:
                conn = db.connect()
            except OSError as exc:
                # 没登录时原先落进「读图时出错了，请重试」（2026-09-15）
                self.done.emit(None, f"打不开数据库，没法读图：{exc}")
                return
            try:
                survey = survey_dxf(conn, payload["dxf"])
                said = survey.note
                if survey.unknown:
                    said += "　" + record_survey(conn, survey)
            finally:
                conn.close()
            payload["survey"] = survey
            from bll.dwg.service import conversion_notes

            # 转换器留下的报告（哪几处实体转换失败）要说在明处：有图不等于图是全的（2026-09-22）
            for note in conversion_notes(payload["dxf"]):
                said = (said + "　" if said else "") + note
            payload["said"] = said
            payload["geometry"] = extract_geometry(payload["dxf"])
            try:
                payload["doc"] = read_dxf(payload["dxf"])
            except ValueError:
                payload["doc"] = None
            self.done.emit(payload, "")
        except Exception as e:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[format] 读图异常: {e!r}", file=sys.stderr, flush=True)
            self.done.emit(None, "读图时出错了，请重试；若反复出现请联系管理员")


class FormatActivity(PageDragFeedback, PageActivity):
    page_key = "format"
    theme_key = "order"
    page_title = "整理"          # 2026-09-24 改版：侧栏上叫「整理」（原「格式」），key 不变
    #: 提示条闲着时那句话——框空了要放回来（2026-09-27：拿掉最后一份之后上一份的话还挂着，是假话）
    _IDLE_HINT = ("把要转的文件放进「要转的文件」那个框（或者点一下它，从本单/云端选），"
                  "在「转成什么格式」里选一种，点「确认转换」。"
                  "转出来的文件出现在「转出来的文件」那一栏，可以直接拖出去。")

    def _build(self) -> None:
        self._table_data = None          # 当前的 ScanTable
        #: 「只留功能、不留说明文字」那副面孔开着没有（2026-09-27 #16，眼睛的整理小窗借这几件时开）。
        #: 判据只此一处：`_idle_text` / `_refresh_confirm_state` / `_sync_convert_choices` 都看它。
        self._compact = False
        self._worker: _RecognizeWorker | None = None
        self._drawing_worker: _DrawingWorker | None = None
        self._export_worker: _ExportWorker | None = None
        self._drawing: dict | None = None
        self._source_path = ""
        #: 框里的**全部**文件（2026-09-18 用户「那就改成接受多份转」）。
        #: `_source_path` 仍然是「主文件」= 最后放进来的那一份，图纸 / 料单识别 /
        #: 转 DXF 这些一次只对一份的事情照旧只看它；只有「提取文字」与
        #: 「转 Excel / PDF / Word」那条内容路会把这一串全部读进去。
        self._source_paths: list[str] = []
        #: 原件路径 → 转正之后那份副本的路径（2026-09-18 用户「pdf 在转换前给用户一个
        #: 自动预览弹窗，让用户确定旋转就行」）。只在 `_run_export` 那一处顶掉原件；
        #: 判档、计数、界面上显示的名字一律仍看原件。
        self._rotated: dict[str, str] = {}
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
        #: 最近一次开库失败的原因（空串 = 上次开成了），apply_params 据此对 AI 说实话
        self._db_why = ""
        #: 这份识别件人逐格核对过没有（存的是核对过的那份文件路径）。同一份核对一次，
        #: 接着转第二种格式不再重复弹核对窗
        self._reviewed_for = ""
        #: `open_path` 自己往左框里塞文件那一下，别让框的 changed 再走一遍（会重复识别）
        self._filling_box = False
        self._layer_rows: list[dict] = []
        #: 离屏测试把它置 False，跳过真正 exec 的模态框（约定同 activity/check_activity.py）
        self._exec_dialogs = True
        self._sheet_worker = None
        #: 「按图上的比例转 DXF」两步式回显：上一次点「确认转换」摆出来的是哪一份图的哪个比例
        #: （(源路径, mm_per_pt)），同一份、同一个数再点一次才用。只记数不记文件的话，
        #: 换一份写着同样比例的图点一次就出图了，那份图上的比例人一眼都没看过（2026-09-25 P9）
        self._pending_scale = None

        layout = QVBoxLayout(self)
        # 左右留白从 24 收到 12（2026-09-16）：页面的最小宽度 = 页签(562) + 左右留白，
        # 24 的时候是 610，超过外壳给工作区的下限，一开对话栏三栏就互相压住。
        # 上下不动，看着还是一样的。
        layout.setContentsMargins(12, 20, 12, 20)
        layout.setSpacing(10)
        head = QHBoxLayout()
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        head.addStretch()
        # 当前单常显（2026-09-08）：识别出的料单归哪一单、从哪个文件夹挑文件，都看它
        self._ctx_label = QLabel("")
        self._ctx_label.setProperty("class", "infoText")
        self._ctx_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        head.addWidget(self._ctx_label)
        layout.addLayout(head)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_convert_tab(), "料单转换")
        self._tabs.addTab(self._build_readhints_tab(), "读图纠错")
        # **页签容器的最小宽度取两页里大的那个**——「读图纠错」那页里有一根左右分栏，
        # 它自己要 670px，于是把常用的「料单转换」也一起卡住：一开对话栏（外壳只给工作区
        # 560px）三栏就互相压在一起，正是用户 2026-09-16 报的「ui 有重叠」。
        # 明确允许它缩：窄的时候读图那页会挤（人可以拖分隔条或收起对话栏），
        # 但不该让一个次要页签把主页面挤坏。
        # **横向尺寸策略必须设成 Ignored，光 setMinimumWidth(0) 没用**：Qt 的 qSmartMinSize
        # 里 minimumSize 只会**抬高**下限，设成 0 与「没设过」没有区别；只有 Ignored 这一档
        # 才真的让它按给多少用多少。
        from PySide6.QtWidgets import QSizePolicy

        hints = self._tabs.widget(1)
        hints.setSizePolicy(QSizePolicy.Policy.Ignored, hints.sizePolicy().verticalPolicy())
        layout.addWidget(self._tabs, stretch=1)
        wire_button_cursors(self)
        self.setAcceptDrops(True)
        self._sync_context()

    # ------------------------------------------------------------ 当前单

    def _sync_context(self) -> None:
        ctx = self.order_context()
        if ctx.get("order_id") is None:
            self._ctx_label.setText("当前单：没有锁定——到资源页点中那一单（或在检索栏填上合同号、单据号），"
                                    "识别出的料单才知道归哪一单。")
            return
        bits = [ctx.get("customer") or "客户未提供", ctx.get("project") or "未命名项目",
                ctx.get("order_no") or "未提供"]
        text = "当前单：" + " / ".join(bits)
        if ctx.get("doc_no"):
            text += f"（单据号 {ctx['doc_no']}）"
        self._ctx_label.setText(text)

    def _order_files(self, which: str) -> tuple[list[dict], str]:
        """当前单名下可转的文件：which='scan' 给料单识别（图片 / PDF），'drawing' 给读图（DXF / DWG）。

        返回 (文件行, 为什么列不出来)。**空列表不等于「没有文件」**——2026-09-15 起公司库要登录
        才连（`db.company_db_login_gate`），没登录时 `db.connect()` 抛 DbUnavailable，原先这里
        `except OSError: return []`，上层就对着一张根本没打开的库说「文件夹里还没有文件」。
        用户当天报「转格式读不了文件」，追到底就是这句错话：真因是没登录，OSS 权限根本没问题。
        连不上库的原因必须原样带给用户（铁律 6），所以多回一个中文说明。
        """
        ctx = self.order_context()
        oid = ctx.get("order_id")
        if oid is None:
            return [], ""
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            return [], f"列不出这一单的文件——{exc}"
        try:
            rows = [dict(r) for r in conn.execute(
                "SELECT id, kind, doc_kind, src_path, archive_path FROM files"
                " WHERE order_id = ? ORDER BY id DESC", (int(oid),))]
        finally:
            conn.close()
        wanted = {"drawing": _DRAWING_SUFFIXES}.get(which)
        out = []
        for r in rows:
            name = Path(str(r.get("archive_path") or r.get("src_path") or "")).name
            # which == "any"：不按后缀筛，左栏要能放这一单名下的任何一份文件
            if wanted is None or Path(name).suffix.lower() in wanted:
                r["name"] = name
                out.append(r)
        return out, ""

    def _choose_order_file(self, which: str) -> None:
        ctx = self.order_context()
        hint = self._hint if which != "drawing" else self._h_hint
        if ctx.get("order_id") is None:
            hint.setText("还没有锁定合同号：先到资源页点中那一单（或在检索栏填上合同号），这里才知道该看哪个文件夹。")
            return
        rows, why = self._order_files(which)
        if why:
            # 库没打开（多半是没登录）——这不是「没有文件」，是「看不到」，两句话不能混
            hint.setText(why)
            return
        if not rows:
            what = {"scan": "图片或扫描件 PDF 料单",
                    "drawing": "DXF / DWG 图纸"}.get(which, "文件")
            hint.setText(f"合同号「{ctx.get('order_no') or ''}」的文件夹里还没有{what}。"
                         "先在资源页把文件拖到这一单的卡片上（或点顶栏的「导入资料」图标）。")
            return
        dlg = QDialog(self.dialog_parent())
        dlg.setWindowTitle("从云库/本单里选文件" if which == "any" else "从本单文件里选")
        v = QVBoxLayout(dlg)
        v.addWidget(QLabel(
            f"合同号「{ctx.get('order_no') or ''}」名下的文件（选一份）。"
            "认的是库里的记录，不是某个目录；只在云上的会先取回本机。"))
        lst = QListWidget()
        for r in rows:
            lst.addItem(f"{r.get('doc_kind') or r.get('kind') or ''}　{r['name']}")
        lst.setCurrentRow(0)
        v.addWidget(lst)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("用这份")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        v.addWidget(buttons)
        lst.itemDoubleClicked.connect(lambda _i: dlg.accept())
        if dlg.exec() != QDialog.DialogCode.Accepted or lst.currentRow() < 0:
            return
        self._fetch_order_file(rows[lst.currentRow()], which)

    def _fetch_order_file(self, row: dict, which: str) -> str:
        """把库里这一条文件取回本机（只在云上的要先下载）再放进框 / 读图。返回中文一句话。

        2026-09-27 #13b：下载跑在 `activity/upload_tasks.UploadTask`（后台线程）上，字节进度交给
        底栏的进度圈——原先 `best_path` 在界面线程上下载，一份大图纸那几秒钟就是「点了没反应」。
        取件口径仍是 `blobs.materialize` 那一处（`files_open.best_path` 只是给它开库的壳），
        这里用任务手上的 conn 直接调它。取回来了才 `open_path` / `load_drawing`（界面线程）。
        真在线程上跑时立刻返回「正在取回」并写进提示条；`upload_tasks.SYNC` 当场跑完时返回的是
        取回之后那句话。
        """
        from activity import upload_tasks

        hint = self._hint if which != "drawing" else self._h_hint
        row = dict(row)
        name = str(row.get("name") or Path(str(row.get("src_path") or "")).name or "")
        fid = int(row["id"]) if row.get("id") is not None else None

        def job(conn, report):
            from bll.store import blobs

            if fid is None:
                # 同 files_open.local_path_for：没带编号的行回不了库，如实说、不看本机
                return "", "这条记录没有带库里的编号，没法按云端取件。到「文件」页签从列表里打开它。", False
            fn = blobs.materialize                 # 调用那一刻才取，用例 monkeypatch 得进来
            path, note = fn(conn, row, **upload_tasks.progress_kwargs(fn, report, name))
            return str(path or ""), str(note or ""), bool(path)

        outcome: list = []

        def on_done(path, note, _ok):
            if not path:                           # 没跑成时 path 是 []（run_task 的口径）
                said = note or "这份文件已经不在了。"
                hint.setText(said)
            elif which == "drawing":
                self.load_drawing(path)
                said = self._h_hint.text()
            else:
                # 云端取回的文件本机叫哈希名，把库里登记的原名带给框与提示条
                said = str(self.open_path(path, name=name, file_id=fid) or "")
            outcome.append(said)

        upload_tasks.run_task(self, job, label="正在取回文件", on_done=on_done)
        if outcome:                                # 当场跑完了（SYNC）
            return outcome[0]
        said = f"正在取回「{name}」，只在云上的要先下载，进度在底栏的进度圈上；取回来会自动放进框里。"
        hint.setText(said)
        return said

    # ------------------------------------------------------------ 拖放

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
            self._src_box.add_paths(paths)
        finally:
            self._filling_box = False
        said = self._accept_source(self._src_box.paths()[-1])
        n = len(self._source_paths)
        return (f"收进 {n} 份文件。「提取文字」与「转 Excel / PDF / Word」会把这 {n} 份"
                f"一起读、并成一份产物；一次只对一份的那几种（转 DXF、图纸转 PDF / 图片、"
                f"按料单识别）只认最后那份。　{said}")

    def open_path(self, path: str, name: str = "", file_id: int | None = None) -> str:
        """页面级入口（拖到页面上、菜单里选、别的页转过来）：把这一份放进左边那个框。

        放进框 → 框发 changed → `_accept_source` 按后缀分流。这里自己先把路由跑一遍
        并返回中文说明，是因为调用方要那句话；`_filling_box` 挡住框的信号，免得跑两遍。
        `name` 是这份文件给人看的名字：从云端取回的文件本机叫 <sha256>.xlsx（内容寻址），
        「从这一单的文件里选」会把库里登记的原名带过来；拖进来的本机文件不用传。
        """
        self._filling_box = True
        try:
            self._src_box.add_paths([path], names={path: name} if name else None)
        finally:
            self._filling_box = False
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
        self._file_ids = {k: v for k, v in self._file_ids.items() if k in keep}

    def _accept_source(self, path: str, name: str = "", file_id: int | None = None) -> str:
        """**按内容**分流：图纸顺带读进「读图纠错」，只有真扫描件才进料单识别。返回中文说明。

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
        from bll.formats.sniff import sniff

        self._source_name = name or self._src_box.display_name(path)
        self._source_file_id = file_id          # 拖进来的本机文件走这里时是 None
        # 框里可能不止这一份：内容那条路要读全部，别的路只认这一份（见 `_source_paths`）
        self._source_paths = list(self._src_box.paths()) or [path]
        self._sniff = sniff(path)
        shown = self._source_name
        if self._sniff.kind == "drawing":
            # 2026-09-15 起**不再自动跳到「读图纠错」页签**：文件是人放进转格式那个框的，
            # 把人甩到另一个页签上，他会以为自己点错了。图仍然读进去（那边要用），
            # 但眼睛留在这一页——「图纸文字清单」这条转换就在这儿。
            self._source_path = path
            self._table_data = None
            self._reviewed_for = ""
            # 这一行是 2026-09-14 补的：在此之前图纸分支**从不设 `_source_path`**
            # （全文件只有识别那两条设过），而中间那棵树第一句就是 `src = self._source_path`
            # ——于是拖一份 DWG 进来，整棵树恒灰、每一条的理由都是「先选一份文件」。
            # 以前没人发现，是因为在此之前没有任何一条转换是吃图纸的。
            self._show_source(path)
            self.load_drawing(path)
            # 说框的名字、不说它在左边（小浮层里这三个框是竖着摆的）；
            # 「读图纠错」那一页签**只有整页上才有**，浮层里指过去等于指了个不存在的地方，
            # 所以那句改成「到格式页」（2026-09-23 对抗式复核点出来的）
            return (f"{shown} 已收进「要转的文件」那个框，正在读它的图层与文字。"
                    "选「转 Excel」出玻璃清单 / 每张小图 / 图号对照（加工图与编号图可以一起放）；"
                    "选「转 PDF」按小图分页画出来；要教系统认图层，到整理页的「读图纠错」页签。")
        self._tabs.setCurrentIndex(0)
        kind = self._sniff.kind
        if kind in ("sheet", "csv"):
            # Excel / CSV 是逐格读出来的（代码解析，毫秒级、零 token），落框就读没有代价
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
        from bll.formats.content import READABLE_KINDS

        if kind not in READABLE_KINDS:
            said = (f"{shown}：{self._sniff.why or '这种文件这一页还不会读'}"
                    "。认的是 PDF、Word、txt、Excel / CSV、图片、DWG / DXF。")
            self._hint.setText(said)
            return said
        # **落框只收下，不自动开工**（2026-09-16 用户反复在说的那件事）。
        # 在此之前图片与扫描件一落框就被送去打一次「玻璃料单」视觉识别：实测 196 秒，
        # 对一份扫描合同还注定认不出；这期间「提取文字」被拦着，识别完闸门又没重算，
        # 按钮索性永远灰着——用户报的「pdf 没法提取文字，我怀疑图片也不能」就是它。
        # 现在：要识别料单，中栏那颗「按料单识别」点一下；别的转换立刻就能用。
        said = f"{shown} 是{self._sniff.zh}，已收进「要转的文件」那个框。"
        if kind in ("image", "pdf_scan", "pdf_scan_marked"):
            said += ("它没有电子文字，内容要靠 qwen 看图认——"
                     "「提取文字」把上面的字抄下来，「转 Excel」整理成表。"
                     "要按玻璃料单逐片认（出编号图、存为本单料单），点那颗「按料单识别」。")
        else:
            said += ("它的文字读得出来，不用识别——在「转成什么格式」里选「转 Excel」把内容整理成表，"
                     "或者「提取文字」把字抄下来，点确认就开始。")
            if kind == "pdf_vector":
                said += "要把它转成 CAD，选「转 DXF」。"
        self._hint.setText(said)
        return said

    # ------------------------------------------------------------ 料单转换页签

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

        # 提示条先建——下面几个框的右键菜单、栏位联动都会往它写字
        # **说框的名字，不说它在左边还是中间**（2026-09-23）：同样这三个框，
        # 眼睛那个小浮层是把它们竖着摆的（见 `compact_parts`），
        # 写「左边那个框」在那儿就是一句对不上的话。同眼睛引导文案那条口径
        # ——「不写按钮长什么样，界面会变」。
        self._hint = QLabel(self._IDLE_HINT)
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

        # 「要用于做订单和合同需要哪一种格式」那段话不摆在这里——2026-09-25 用户拍板纯说明
        # 文字删掉，它挂在「要转的文件」框的悬停提示里（`_build_source_box`）。
        #: 转圈：识别 / 图纸清单跑着的时候在提示条左边转（2026-09-15 用户「加载的时候要有转圈的动画」）
        self._busy = BusyHintRow(self._hint)
        busy_row = QHBoxLayout()
        busy_row.setContentsMargins(0, 0, 0, 0)
        busy_row.addWidget(self._busy, stretch=1)
        # 「停止」：2026-09-16 补。打一次模型要几十秒到几分钟，之前**中途停不掉**
        # （llm_client 早就支持 should_stop，两个调用点一个都没传），人只能干等。
        self._stop_btn = QPushButton("停止")
        set_btn_role(self._stop_btn, "ghost")
        self._stop_btn.setToolTip("停掉正在跑的那一条。已经收到的半截结果不会写成文件——"
                                  "半截产物比没有产物糟。")
        self._stop_btn.clicked.connect(self._on_stop_clicked)
        self._stop_btn.hide()
        busy_row.addWidget(self._stop_btn)
        v.addLayout(busy_row)

        # 逐格核对那套（原图 + 表格）挪进一个平时不显示的窗口，见 _ensure_review_dialog。
        # 识别出来的数字**永远要人逐格看过才能落地**，这条没松；松的只是「它是不是一直摆在页面上」。
        self._ensure_review_dialog()
        self._sync_convert_choices()
        return page

    def compact_parts(self) -> dict:
        """眼睛那个小浮层要借走的那几件，按它从上到下摆的顺序（2026-09-23）。

        用户要的小页面是「一个放文件的框 + 下面转成什么格式的选择框 + 选中格式后的额外框
        + 转换规则按键」——正好就是这一页左边那个框加中间那一栏，竖着摆。
        所以**把这几件借给它，不是照着再写一份**：`_options_for` / `_convert_blocked` /
        `_on_confirm` 这三段判据加起来三百行、读六样页面状态，抄一份就会出现
        「同一份文件，大页面零模型摆表、小页面花几十秒叫 qwen」这种两个答案（铁律 1）。

        借出去期间这一页上就少了这三栏，所以壳层**必须在有人要来这一页之前还回去**
        （`MainWindow._return_dock_for`）。`foot` 那两件（提示条带转圈、停止键）不能省：
        「为什么不能转」那句话就写在提示条上，按钮灰着却不说为什么是铁律 6 点名最糟的那种。
        借走之后小窗再调 `set_compact_chrome(True)` 把说明文字收掉（2026-09-27 #16），
        还回来之前调 `set_compact_chrome(False)` 原样放回。
        """
        return {
            "body": [self._src_box_w, self._convert_box_w, self._product_box_w],
            "foot": [self._busy, self._stop_btn],
        }

    def set_compact_chrome(self, on: bool) -> None:
        """「只留功能、不留说明文字」那副面孔（2026-09-27 用户拍板 #16，与 #10 同一条）。

        眼睛的整理小窗借走这几件之后开它；还回去之前关它。开着时：
        - 「转成什么格式」那行标题**留着**（复核抓到：提示条上那几句「在「转成什么格式」里选…」
          指的就是它，藏了它们就指着一个不存在的东西；它与「导出 Excel 的格式」一样是功能标签，不是说明）；
        - 「要转的文件」框里那句「把文件拖到这里…」藏起来，话挪进框的悬停提示
          （`CheckDropBox.set_hint_visible`）；
        - 提示条不摆那句闲话（`_IDLE_HINT`）——它挪进「确认转换」按钮的悬停提示，
          **只在按钮能点时**（灰着时悬停提示是为什么灰，那句不能被顶掉）；
          提示条只剩不闲的话：为什么转不了、转出来什么、进行到哪——
          「按钮灰着要说为什么」这条一个字没松。
        关掉时逐项放回：标题、框里那句、提示条上什么都没有的话把闲话放回去
        （有别的话——结果、为什么——就留着，那是人正要看的）。
        同一个值调两次是空操作；借走前后调都行——这几件都不是被借的那几个控件本身。
        """
        on = bool(on)
        if on == self._compact:
            return
        self._compact = on
        self._src_box.set_hint_visible(not on)
        # 选「其他」才露出来的那个空白表框同样只留功能（它的那句「把空白表放进来」也进悬停）
        self._tpl_box.set_hint_visible(not on)
        target = self._current_target()
        if on:
            if self._hint.text() == self._IDLE_HINT:
                self._hint.setText("")
            why = self._refresh_confirm_state(target)
            if why and not self._hint.text().strip():
                self._note_blocked(why)
            return
        why = self._refresh_confirm_state(target)
        now = self._hint.text().strip()
        # 框空着时小窗里写上去的那句「为什么」（整页上这时本来摆的是闲话）也换回闲话；
        # 放了文件却转不了的那句在整页上一样要说，留着
        if not now or (not self._source_path and now == why):
            self._hint.setText(self._IDLE_HINT)

    def _idle_text(self) -> str:
        """提示条闲着时该写什么：整页上是 `_IDLE_HINT`，小窗那副面孔下什么都不写。"""
        return "" if self._compact else self._IDLE_HINT

    def _refresh_confirm_state(self, target: str) -> str:
        """算一遍「现在能不能转、为什么不能」，写进确认按钮（能不能点 + 悬停提示）。返回那句为什么，空串 = 能转。

        悬停提示：灰着 = 为什么灰；能点 = 这一种转法的说明；小窗那副面孔下能点时前面再接那句闲话
        （页面上不摆了，它得有个去处）。
        """
        why = self._convert_blocked(target) if target else "先在下面选一种要转的格式。"
        self._confirm_btn.setEnabled(not why)
        tip = why or _TARGET_TIPS.get(target, "")
        if self._compact and not why:
            tip = "\n\n".join(t for t in (self._IDLE_HINT, tip) if t)
        self._confirm_btn.setToolTip(tip)
        return why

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

        self._src_box = CheckDropBox(
            "要转的文件",
            empty_hint=("把要转格式的文件拖到这里（可以放几份）\n"
                        "或者点一下这个框，从本单/云端、电脑上选"))
        # 「做订单和合同要哪种格式」那段话只在悬停里说（2026-09-25 用户：纯说明文字不摆在页面上）
        self._src_box.setToolTip(_PURPOSE_TEXT)
        self._src_box.changed.connect(self._on_source_box_changed)
        self._src_box.clicked.connect(self._show_source_menu)
        return self._src_box

    def _show_source_menu(self) -> None:
        """点左框 → 从哪儿拿文件。**这个菜单进了 `main.py --selftest` 的菜单闸门**：
        Win7 那次就是栽在菜单从没被真正 exec 过（CLAUDE.md Win7 那条）。"""
        from PySide6.QtWidgets import QMenu

        menu = QMenu(self.dialog_parent())
        act_order = menu.addAction("从这一单的文件里选（含云端）")
        act_local = menu.addAction("从电脑上选（可以多选）")
        menu.addSeparator()
        act_clear = menu.addAction("清空这个框")
        act_clear.setEnabled(bool(self._src_box.paths()))
        if self.order_context().get("order_id") is None:
            act_order.setEnabled(False)
            act_order.setToolTip("还没锁定合同号——到资源页点中那一单（或在检索栏填上合同号），这里才列得出本单的文件。")
        if not self._exec_dialogs:      # 离屏用例：不真 exec，菜单建出来就算数
            return
        picked = menu.exec(self._src_box.mapToGlobal(self._src_box.rect().center()))
        if picked is act_order:
            self._choose_order_file("any")
        elif picked is act_local:
            paths, _ = QFileDialog.getOpenFileNames(self.dialog_parent(), "选要转的文件（可以多选）", "",
                                                    "所有文件 (*)")
            if paths:
                self._hint.setText(self.open_paths(list(paths)))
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
            self._file_ids = {}
            self._table_data = None
            self._reviewed_for = ""
            self._grid.setRowCount(0)
            self._photo.clear()
            # 提示条也归零：框空了、按钮灰了，那句「库里的 X 已收进框…」还挂着就是假话（2026-09-27 复核）。
            # 小窗那副面孔下闲话不摆（`_idle_text` 给空串），紧接着 `_sync_convert_choices` 会把
            # 「框里还没有文件」那句为什么写上去——按钮灰着总得说为什么。
            # 后台有活在跑时不动它：那一行写的是进度，小窗那副面孔下闲话是空串，会把进度抹成一片空白（复核抓到）
            if not self._workers():
                self._hint.setText(self._idle_text())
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
        set_btn_role(self._confirm_btn, "primary")
        self._confirm_btn.clicked.connect(self._on_confirm)
        bv.addWidget(self._confirm_btn)

        # 这一行标题在眼睛的整理小窗里也留着（2026-09-27 #16 复核：提示条上那几句「在「转成什么格式」里选…」
        # 指的就是它，藏了就指着一个不存在的东西；小窗收掉的是框里那句与闲话，见 `set_compact_chrome`）
        self._fmt_caption = QLabel("转成什么格式")
        self._fmt_caption.setObjectName("_fmt_caption")
        self._fmt_caption.setProperty("class", "infoText")
        self._fmt_caption.setWordWrap(True)
        bv.addWidget(self._fmt_caption)

        # 栏位在按钮**下面**（用户原话：「中间有个确认按钮，下面有栏位选择转化格式」）
        self._fmt_combo = QComboBox()
        _shrinkable(self._fmt_combo)
        for key, text in _TARGETS:
            self._fmt_combo.addItem(text, key)
        self._fmt_combo.currentIndexChanged.connect(self._on_target_changed)
        bv.addWidget(self._fmt_combo)

        # 2026-09-16 用户两条：「『转成什么格式』的选择框下面保持干净，不要写任何的备注。
        # 此选择框下面再加一个框，用来选择导出 excel 的格式」、
        # 「在没有选到转 excel 的选项时，导出 excel 格式的选择栏不应该出现」。
        # 所以：原先那个写说明与理由的 `_fmt_why` 标签删了（说明挪进确认按钮的 tooltip、
        # 理由挪到页面底下那条提示条——理由一句都不能少，铁律 6），
        # 这个框**没得选的时候连标题一起藏起来**，不是灰着摆在那儿。
        self._option_label = QLabel("")
        self._option_label.setProperty("class", "infoText")
        self._option_label.setWordWrap(True)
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

        self._tpl_box = CheckDropBox(
            "当版式的空白表",
            empty_hint="把要照着填的那张空白表拖到这里（.xlsx），或者点一下从电脑上选",
            single=True)
        self._tpl_box.setMinimumHeight(88)
        self._tpl_box.clicked.connect(self._pick_custom_template)
        self._tpl_box.changed.connect(self._on_custom_template_changed)
        self._tpl_box.hide()
        bv.addWidget(self._tpl_box)
        bv.addStretch()

        # 「存为本单料单」从格式下拉里搬出来（用户「多余的工作可以在文件转出来以后再说」）：
        # 它不是一种格式，是一个**动作**——把核对过的料单入库成当前单的料单，
        # 核对页与报价页接着才有数可用。只在手上真有料单表时才露出来。
        # 「按料单识别」：2026-09-16 起识别不再落框就自动跑（那会白等一两分钟、还挡住别的转换），
        # 改成显式点一下。只在这份文件是图片 / 扫描件时露出来。
        self._recognize_btn = QPushButton("按料单识别")
        set_btn_role(self._recognize_btn, "outline")
        self._recognize_btn.setToolTip("按玻璃料单逐片认这张图（打视觉模型，几十秒到一两分钟）。"
                                       "认完才能出编号图、存为本单料单。"
                                       "只想要文字或一张表的话，直接选上面那几种格式，不用先识别。")
        self._recognize_btn.clicked.connect(self._on_recognize_clicked)
        self._recognize_btn.hide()
        bv.addWidget(self._recognize_btn)

        self._save_order_btn = QPushButton("存为本单料单")
        set_btn_role(self._save_order_btn, "outline")
        self._save_order_btn.setToolTip("把核对勾选过的料单入库成当前这一单的料单并上云，"
                                        "核对页接着就能跑。要做订单和合同，走的就是这一步。")
        self._save_order_btn.clicked.connect(self._save_to_order)
        self._save_order_btn.hide()
        bv.addWidget(self._save_order_btn)

        # 「转换规则」（2026-09-18 用户：「规则需要能在应用里面改，在格式界面里面设置一个按键，
        # 可以打开规则进行修改」）。改的是 config/prompt_doc_format.md ——转成厂里那几种单据时
        # 喂给模型的格式细节。**常驻**，不跟着选了什么格式露出 / 藏起来：人多半是先看见
        # 转出来的东西不对，才想起来去改规矩，那时候他手上未必正选着合同。
        self._rules_btn = QPushButton("转换规则")
        set_btn_role(self._rules_btn, "ghost")
        self._rules_btn.setToolTip("改「转成合同 / 订单 / 对账单」时喂给 AI 的那份格式细节："
                                   "需方和项目名称怎么分、日期写成什么样子、加工要求怎么排。"
                                   "存完下一次转换就按新的来，不用重启。")
        self._rules_btn.clicked.connect(self._open_rules)
        bv.addWidget(self._rules_btn)
        return box

    def _open_rules(self) -> None:
        """打开「转换规则」窗。存过就在提示条里说一句——改完没反馈，人会以为没存上。"""
        from ui.widgets.rules_dialog import RulesDialog

        dlg = RulesDialog(self.dialog_parent())
        dlg.exec()
        if getattr(dlg, "changed", False):
            self._hint.setText("转换规则已经存好了，下一次转换就按新的来。")

    def _on_recognize_clicked(self) -> None:
        """「按料单识别」：显式去打一次视觉模型，认这张图上的玻璃料单。"""
        src = self._source_path
        if not src:
            self._hint.setText("「要转的文件」那个框里还没有文件。")
            return
        got = self._sniff_of(src)
        if got is None or not got.is_image_like:
            self._hint.setText(f"这是{got.zh if got else '认不出的文件'}，没有图可认——"
                               "按料单识别要的是一张图片或扫描件。")
            return
        if self._worker is not None:
            self._hint.setText("还在识别，等它出来。")
            return
        self._recognize_path(src)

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
    def _text_options(kind: str) -> list[tuple[str, str, str, bool]]:
        """「提取文字」下面那个框：输出文本的格式（2026-09-22 用户点名）。

        四条：原样纯文字（不经过模型）、qwen 整理成分段文字 / Excel 表格 / Word。
        **图纸缺省走整理那条**——图上的文字是散着的标注，哪条说明属于哪片玻璃、哪张小图，
        得靠语义对应，原样抽出来只是一堆散句；别的文件缺省仍是原样（文字版直接抽是准的、不花 token）。
        """
        raw = ("", "纯文字 txt（原样，不经过模型）",
               "文字版直接抽出来存成 txt，不花 token；图纸出的是模块读出的玻璃清单加图上散着的文字。", True)
        ai = [
            ("ai_txt", "整理成文字 txt（qwen 按语义分段）",
             "让 qwen 把散着的文字按语义归拢：抬头字段、表格、成段说明各归各处，表格用竖线排成行。"
             "图纸按每张小图与每片玻璃整理。数字回原文查一遍，查不到的写进说明；整理结果要人核对。", True),
            ("ai_xlsx", "整理成表格 Excel（qwen）",
             "同上，落成 Excel：信息 / 内容 / 其余的表 / 文字 / 说明各一页。", True),
            ("ai_docx", "整理成 Word（qwen）",
             "同上，落成 Word：字段与表接在正文里逐条印。", True),
        ]
        return ai + [raw] if kind == "drawing" else [raw] + ai

    def _options_for(self, target: str) -> list[tuple[str, str, str, bool]]:
        """第二个框里该摆哪几条：(值, 显示文字, tooltip, 能不能选)。

        **由目标 + 这份文件是什么一起决定**，不是固定一张表：
        - 转 Excel / PDF / Word：厂里那几种单据版式（图纸走「每张小图一行」那条，没得选）；
        - 转 DXF：手上有料单表就能出编号图、是图就能铺描图底或自动描线、
          是矢量图纸 PDF 就能原样转（定不定比例两种）；
        - 提取文字：没得选。
        返回空列表或只有一条时，调用方把这个框连标题一起藏起来（用户第 2 条）。
        """
        got = self._sniff_of(self._source_path)
        kind = got.kind if got is not None else ""
        has_table = bool(self._table_data and self._table_data.rows)
        if target == "text":
            return self._text_options(kind)
        # 图纸转 PDF / 图片：挑的是**怎么分页**（2026-09-17 用户「dwg 没法转 pdf 和图片」）
        if kind == "drawing" and target in ("pdf", "image"):
            return [(key, zh, tip, True) for key, zh, tip in _PAGE_MODES]
        if target == "image":
            if got is not None and got.is_pdf:
                return []           # PDF 逐页渲图，没什么可挑的
            return []
        if target in _TABLE_TARGETS:
            from bll.formats.any_export import DOC_LAYOUTS

            docs = [lay for lay in self._layouts() if lay.ok and lay.key in DOC_LAYOUTS]
            if kind == "drawing" and target == "xlsx":
                # 2026-09-22 用户「CAD 文件一旦放进转化框，就没有了转化成 excel 合同的选项……CAD 里面的
                # 信息很多是要写进合同的」：此前图纸转 Excel 只有图纸清单那一条、版式框整个藏起来。
                # 现在缺省仍是图纸清单（不经过模型），厂里那几种版式照样摆出来——选了就让 qwen 拿
                # 图上的文字加模块读出的玻璃清单去填真模板。
                tip0 = ("不经过模型：模块按块属性与轮廓读出的「玻璃清单 + 每张小图 + 图号对照」"
                        "（加工图与编号图一起放进来，图号才对得上）。")
                first = ("", "图纸清单（玻璃 / 小图 / 图号对照）", tip0, True)
            else:
                tip0 = "不钉死表头，让 qwen 按原文的样子整理成一张表。"
                first = None
            if target != "xlsx" and docs:
                # 名字从版式清单现取，别再手写一份——加一种单据时手写的那份必然走样
                said = "」「".join(lay.title for lay in docs)
                tip0 += f"（「{said}」这几种版式的模板本身就是 Excel，只出得了 Excel；"
                tip0 += "要 PDF 就先出 Excel 再打印成 PDF。）"
            out = [first or ("", "不指定", tip0, True)]
            for lay in self._layouts():
                if not lay.ok:
                    out.append(("", f"{lay.title}（用不了）", lay.why, False))
                    continue
                # 合同 / 订单 / 对账单是**整份文书**（模板就是 xlsx），只出得了 Excel。
                # 在「转 PDF / 转 Word」下面摆出来是骗人——要 PDF 就先出 Excel 再打印。
                if lay.key in DOC_LAYOUTS and target != "xlsx":
                    continue
                if lay.key in DOC_LAYOUTS:
                    how = ("让 qwen 把原文填成这份单据，再套厂里那份真模板出——"
                           "抬头、合同号、加工要求、合计、条款、落款都在。"
                           "出来的东西要人逐格核对之后才能签。")
                    if kind == "drawing":
                        how = ("让 qwen 拿图上的文字（技术要求、图签）加模块从图上读出的玻璃清单"
                               "（编号 / 数量 / 宽高 / 配置）填成这份单据，再套厂里那份真模板出。"
                               "图上没有的（需方、合同号、单价）会空着或弹窗问你；"
                               "出来的东西要人逐格核对之后才能签。")
                else:
                    how = ("按这几列摆，值取你核对勾选过的那一份，不经过模型："
                           if has_table else "把这几列交给 qwen，让它照这个整理：") + "、".join(lay.columns)
                out.append((lay.key, lay.title, how, True))
            if target == "xlsx":
                # 2026-09-20 用户：「导出格式加一个『其他』，选择『其他』时会出现文件框，
                # 可以把其他格式的文件放进去，让 ai 填写放进去的格式」。
                # **只在转 Excel 下面**：这条是往那张表的副本上逐格写字，产物只能是 xlsx。
                out.append((_CUSTOM_LAYOUT, "其他（自己放一张表当版式）",
                            "下面会多出一个框：把要照着填的那张空白表（.xlsx）放进去，"
                            "qwen 按它的样子逐格填。表上原本印着字的格子一个都不会动，"
                            "数字要在原文里查得到才填——落在哪一格对不对，要你自己看一遍。",
                            True))
            return out
        if target == "dxf":
            out = []
            if has_table:
                out.append(("numbering", "编号图（按勾选的行画）",
                            "按核对过的编号与尺寸画一张标准编号图。", True))
            if got is not None and got.is_image_like:
                out.append(("underlay", "描图底（把原图铺进去，照着描）",
                            "把图铺进 DXF 当参照底图，在 CAD 里照着描。"
                            "图片自动转成准确的 CAD 线条做不到（2026-08-28 实测），描图是最快的路。",
                            True))
                out.append(("sketch", "自动描线（参考稿）",
                            "把图上的线条自动抽成直线段，同一份 DXF 里附原图底图层。"
                            "这是参考稿：不定比例、圆弧不抽、会有错线，要在 CAD 里对着底图改。", True))
            if kind == "pdf_vector":
                out.append(("pdf_scaled", "按图上的比例换算成毫米",
                            "按图签里的比例注记（1:5 这样的）换算。比例会先回显给你确认；"
                            "图上没写或写了两个不一样的，就不给数、退回不定比例那一条。", True))
                out.append(("pdf_raw", "不定比例（1 个单位 = 1 个点）",
                            "原样抽成 DXF，在 CAD 里自己缩放。这一条不经过识别——"
                            "PDF 里存的就是精确坐标，抽出来是等价变换。", True))
            return out
        return []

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
            for value, text, tip, usable in opts:
                combo.addItem(text, value)
                i = combo.count() - 1
                combo.setItemData(i, tip, Qt.ItemDataRole.ToolTipRole)
                if not usable:
                    # 摆出来但点不中，并在 tooltip 里写明为什么——悄悄少一项，
                    # 人只会以为系统没有这个功能（铁律 3/6）
                    model = combo.model()
                    item = model.item(i) if hasattr(model, "item") else None
                    if item is not None:
                        item.setEnabled(False)
            back = -1
            if keep:
                # 换了目标之后这一条可能不在了（合同只在「转 Excel」下面摆），那就不勉强
                for i, opt in enumerate(opts):
                    if opt[0] == keep and opt[3]:
                        back = i
                        break
            if back >= 0:
                combo.setCurrentIndex(back)
            elif combo.count() and not opts[0][3]:
                for i, opt in enumerate(opts):
                    if opt[3]:
                        combo.setCurrentIndex(i)
                        break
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
        """厂里那几种版式。**缓存一次**——available() 每次都要开三个 xlsx 读表头，
        而刷新界面是很频繁的事，每次都读盘会卡。换了模板重启应用即可。"""
        got = getattr(self, "_layouts_cache", None)
        if got is None:
            from bll.formats.excel_layouts import available

            got = available()
            self._layouts_cache = got
        return got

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
        if combo is None or not combo.count():
            return ""
        return str(combo.currentData() or "")

    # ---- 提示条与转圈：两条后台路（识别 / 转换）共用一条提示条，谁也不许盖掉谁 ----

    def _workers(self) -> list:
        """现在还在跑的后台活。转圈停不停、提示条能不能改，都看它。"""
        return [w for w in (getattr(self, "_worker", None),
                            getattr(self, "_export_worker", None),
                            getattr(self, "_sheet_worker", None)) if w is not None]

    def _on_stop_clicked(self) -> None:
        """停掉所有正在跑的后台活。真正停下来要等模型那一侧断开，所以先说一声。"""
        stopped = 0
        for w in self._workers():
            if hasattr(w, "request_stop"):
                w.request_stop()
                stopped += 1
        if stopped:
            self._hint.setText("正在停……收到模型的下一段就断开，这一次不会出文件。")
            self._stop_btn.setEnabled(False)
            self._stop_btn.setText("正在停…")

    def _sync_busy(self) -> None:
        """还有活在跑就继续转圈。

        2026-09-16 审出来的：原先谁跑完谁就 `set_busy(False)`，于是识别先回来就把圈灭了，
        而「整理成 Excel」还在后台跑一分多钟——页面看着像已经停了。
        """
        running = bool(self._workers())
        self._busy.set_busy(running)
        btn = getattr(self, "_stop_btn", None)
        if btn is not None:
            btn.setVisible(running)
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
        """上一次写的「转不了」还挂在提示条上、而现在能转了：换回闲话（小窗那副面孔下是空）。"""
        shown = getattr(self, "_blocked_shown", "")
        if shown and self._hint.text() == shown and not self._workers():
            self._hint.setText(self._idle_text())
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
        from bll.formats.sniff import sniff

        self._sniff = sniff(src)
        return self._sniff

    def _sync_convert_choices(self) -> None:
        """按「框里放了什么、选了哪个目标」刷新两个框、确认按钮与那个入库按钮。

        转不了的理由写进**页面底下那条提示条**与确认按钮的 tooltip，不再摆在下拉框底下
        （2026-09-16 用户「选择框下面保持干净，不要写任何的备注」）。理由一句都没少，
        只是换了地方——按钮灰着却不说为什么，是铁律 6 点名最糟的那种。
        """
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
            # 「存为本单料单」只在真有料单表时露出来：它是动作不是格式
            btn.setVisible(has_table)
        rec = getattr(self, "_recognize_btn", None)
        if rec is not None:
            got = self._sniff_of(self._source_path)
            rec.setVisible(bool(got is not None and got.is_image_like))
            rec.setEnabled(self._worker is None)
            rec.setText("正在识别……" if self._worker is not None
                        else ("重新按料单识别" if has_table else "按料单识别"))
        if why and self._source_path:
            # 已经放了文件却转不了：把原因说出来（放文件那一刻的说明别被覆盖掉）
            self._note_blocked(why)
        elif not why:
            self._clear_blocked_note()
        elif why and self._compact and not self._hint.text().strip():
            # 小窗那副面孔、框还空着：整页上这时摆的是那句闲话（`_IDLE_HINT`），小窗里闲话不摆，
            # 提示条就空了——而按钮灰着，为什么灰的那句得有地方说（铁律 6）。只在提示条空着时写，
            # 别把「空白表已从框里拿掉」「转换规则已经存好了」这类刚说的结果盖掉。
            self._note_blocked(why)

    def _on_confirm(self) -> None:
        """确认转换。用到料单表的先弹逐格核对窗，核对过才真转。"""
        target = self._current_target()
        why = self._convert_blocked(target)
        if why:
            self._hint.setText(why)
            return
        option = self._current_option()
        got = self._sniff_of(self._source_path)
        kind = got.kind if got is not None else ""
        one = len(self._all_sources()) <= 1
        # **方向先确认，再转**（2026-09-18 用户拍板）：躺着的页转出来的表是转置的、
        # 数字可能是倒的，而防幻觉那道闸门拦不住——所以这一步在所有出口之前
        if not self._confirm_pdf_rotation(target):
            return
        # **框里不止一份时，这两条只对一份的捷径要让开**（2026-09-18）：
        # ① 料单表是从**某一份**文件里识别出来的，拿它去摆表就等于把另外几份整份丢掉
        #    （而产物上一个字都不会说）；② 图纸那两条同理。多份一律走内容那条路，
        #    它会把每一份都读进去并标明出处。
        has_table = bool(self._table_data and self._table_data.rows) and one

        if target == "text":
            if option in _TEXT_OPTIONS:
                # 2026-09-22：让 qwen 按语义整理（分段文字 / Excel / Word），走「不指定版式」那条
                from bll.formats.any_export import export_content_as

                fmt, label = _TEXT_OPTIONS[option]
                self._run_export(export_content_as, label, multi=True, fmt=fmt, layout_key="")
                return
            self._export_text()
            return
        if target == "dxf":
            name = _DXF_HANDLERS.get(option)
            if name == "_export_dxf" and not self._ensure_reviewed():
                return
            handler = getattr(self, name, None) if name else None
            if handler is None:
                # **静默 return 是这一页最糟的失败**：按钮亮着、点下去什么都不发生
                self._hint.setText(f"「{self._source_name or '这份文件'}」还没有可用的转 DXF 做法"
                                   "——在「转 DXF 的做法」那个框里挑一条（编号图 / 描图底 / 自动描线 / "
                                   "矢量图纸原样转），挑不出来说明这份文件转不了 DXF。")
                return
            handler()
            return
        if kind == "drawing" and target in ("pdf", "image") and one:
            # 图纸画成 PDF / 图片（2026-09-17）。大图要一两分钟，走后台线程 + 停止键。
            self._export_drawing(target, option or "auto")
            return
        if target == "image" and one:
            self._export_pdf_images()
            return
        if target == "xlsx" and kind == "drawing" and not option and (one or self._drawing_sources()):
            # 一份图纸，或框里**全是**图纸（加工图 + 编号图一起出一份清单，图号对照才对得上）。
            # 选了合同 / 订单这些版式的不走这条（2026-09-22），往下交给 qwen 填真模板。
            self._export_sheet_index()
            return
        from bll.formats.any_export import DOC_LAYOUTS

        if option in DOC_LAYOUTS or option == _CUSTOM_LAYOUT:
            # 合同 / 订单 / 对账单是**整份文书**：一律回原文件让 qwen 填表单再套真模板。
            # 别拿料单表去摆——ScanTable 天生没有单价与金额，摆出来是一份没有钱的「合同」
            # （2026-09-16 审出来的）。「其他」（人自己放的那张版式）同理，也走这条。
            self._export_content(target, option)
            return
        if has_table:
            # 手上有核对过的料单表：**一律用它**，别再去问一遍模型——同一份文件问两遍
            # 得到两个不一样的答案最糟（铁律 1；2026-09-16）
            if not self._ensure_reviewed():
                return
            if option:
                self._export_scan_with_layout(target, option)
            else:
                {"xlsx": self._export_xlsx, "pdf": self._export_pdf,
                 "docx": self._export_docx}[target]()
            return
        self._export_content(target, option)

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

        dlg = QDialog(self.dialog_parent())
        dlg.setWindowTitle("逐格核对识别结果")
        dlg.resize(1100, 680)
        dv = QVBoxLayout(dlg)
        self._review_head = QLabel("")
        self._review_head.setProperty("class", "infoText")
        self._review_head.setWordWrap(True)
        dv.addWidget(self._review_head)

        inner = QSplitter(Qt.Orientation.Horizontal)
        inner.setChildrenCollapsible(False)
        self._photo = ImageViewer(allow_fullscreen=True)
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

        self._issues = QLabel("")
        self._issues.setProperty("class", "infoText")
        self._issues.setWordWrap(True)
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
            dlg = PdfRotateDialog(path, index=i, total=len(pdfs),
                                  display_name=self._src_box.display_name(path),
                                  parent=self.dialog_parent())
            if dlg.exec() != QDialog.DialogCode.Accepted:
                self._hint.setText("这一次没转——你在方向确认那一步点了取消。")
                return False
            turn = dlg.turn()
            if not turn:
                continue
            out, why = pdf_rotate.rotated_copy(path, turn)
            if str(out) != str(path):
                self._rotated[str(path)] = str(out)
            if why:
                said.append(f"{Path(path).name}：{why}")
        if said:
            self._hint.setText("　".join(said))
        return True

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
            self._hint.setText("还没识别出料单表。")
            return False
        if self._reviewed_for != self._source_path:
            dlg = self._ensure_review_dialog()
            n_issues = sum(1 for r in table.detail_rows if r.issues)
            if self._photo.has_image():
                how = ("对着左边的原图逐格核对，把没问题的行勾上——识别恒不可信，"
                       "入库的是你核对、勾选之后的值。")
            else:
                how = ("这份是 Excel，值是代码逐格读出来的（左边没有原图）；"
                       "没问题的行已经勾上，只需处理标出的那几行：改好了再勾，或者不勾。")
            self._review_head.setText(
                f"{self._source_name or Path(self._source_path).name}：{table.note or ''}　"
                f"自检发现 {n_issues} 行有问题（已标出、默认不勾选）。" + how)
            if self._exec_dialogs and dlg.exec() != QDialog.DialogCode.Accepted:
                self._hint.setText(f"取消了，没有{doing}。")
                return False
            self._reviewed_for = self._source_path
        if not any(r.selected for r in table.detail_rows):
            self._hint.setText(f"一行都没勾上，没有可{doing}的内容——有问题的行改好了才让勾。")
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
        title = QLabel("转出来的文件")
        title.setProperty("class", "infoText")
        title.setWordWrap(True)
        bv.addWidget(title)

        self._products = FileDragTable(0, 3)
        self._products.setHorizontalHeaderLabels(["时间", "格式", "文件名"])
        # 怎么用这一栏进 tooltip（2026-09-25 用户拍板：常驻的备注全砍），写在下面那颗键建出来
        # 之后——句里点的名要取键上真写的字；「转了几份」那句结果由 `_add_product` 写进提示条
        self._products.verticalHeader().setVisible(False)
        self._products.setAlternatingRowColors(True)
        self._products.horizontalHeader().setStretchLastSection(True)
        self._products.itemDoubleClicked.connect(self._open_product)
        mark_table(self._products)
        self._product_rows: list[dict] = []
        p_menu = install_row_menu(
            self._products, kind="file", label="转出来的文件",
            row_getter=lambda i: self._product_rows[i] if 0 <= i < len(self._product_rows) else None,
            on_result=lambda t: self._hint.setText(t))
        p_menu.ask_ai.connect(self.ask_ai)
        bv.addWidget(self._products, stretch=1)

        self._save_btn = QPushButton("存进本单（云文件夹）")
        self._save_btn.setToolTip("把选中的文件登记进当前这一单的档案并上云——"
                                  "登记走 stores.register_export，不是往某个目录里拷一份。")
        self._save_btn.clicked.connect(self._save_selected_to_order)
        bv.addWidget(self._save_btn)
        self._products.setToolTip("双击打开；按住一行可以直接拖到资源管理器或聊天窗口；"
                                  f"选中后点「{self._save_btn.text()}」会登记进这一单并上云")
        return box

    def _save_selected_to_order(self) -> str:
        """把右栏选中的文件存进当前单的云文件夹（登记 + 上云，走 stores.register_export）。"""
        paths = self._products.selected_paths()
        if not paths:
            # 叫那一栏的名字、不说「右边」（P9）：眼睛的小浮层把三个框竖着摆，它在最底下
            said = "先在「转出来的文件」那一栏里选中要存的那一份（或几份）。"
            self._hint.setText(said)
            return said
        ctx = self.order_context()
        oid = ctx.get("order_id")
        if oid is None:
            said = ("还没有锁定合同号：先到资源页点中那一单（或在检索栏填上合同号、单据号），"
                    "这里才知道该存进哪一单。文件不会替你归到一个编出来的单上。")
            self._hint.setText(said)
            return said
        from activity import upload_tasks

        # 每一行按**它自己**的单据类型登记：转换那一刻登的是 converted / drawing_sheets，
        # 这里再登一次若用缺省的 export，就把码改写了——交付阶段数的正是 export，
        # 转一份 PDF 就能把交付判成 done（2026-09-16 审出来的）
        kinds = {str(r.get("src_path")): str(r.get("doc_kind") or "export")
                 for r in self._product_rows}
        todo = [(str(p), kinds.get(str(p), "export")) for p in paths]
        order_id = int(oid)
        order_no = str(ctx.get("order_no") or "")

        # 2026-09-27 #13b：登记 + 上云跑在后台线程上，几份的字节进度合成一枚圈（按文件大小平移）
        def job(conn, report):
            from bll.store import stores

            fn = stores.register_export             # 调用那一刻才取，用例 monkeypatch 得进来
            sizes = []
            for p, _kind in todo:
                try:
                    sizes.append(int(Path(p).stat().st_size))
                except OSError:
                    sizes.append(0)
            total = sum(sizes)
            done_before = 0
            ok, failed = 0, []
            for (p, kind), size in zip(todo, sizes):
                name = Path(p).name

                def shifted(sent, _one_total, who, base=done_before):
                    # 这一份自己的 (已发, 总) 平移到整批的位置上，圈才不会每换一份就归零
                    report(min(total, base + max(0, int(sent))), total, who)

                kwargs = {"order_id": order_id, "doc_kind": kind}
                kwargs.update(upload_tasks.progress_kwargs(fn, shifted, name))
                if fn(conn, p, **kwargs) is None:
                    failed.append(name)
                else:
                    ok += 1
                done_before += size
                if total:
                    report(done_before, total, name)   # 这份算完了（传没传都一样，圈别卡在半路）
            said = f"{ok} 份已存进合同号「{order_no}」名下并上云。"
            if failed:
                said += "没存进去的：" + "、".join(failed) + "（原因见日志）。"
            return ok, said, bool(ok)

        outcome: list = []

        def on_done(ok, said, _flag):
            outcome.append(said)
            self._hint.setText(said)
            if ok and not isinstance(ok, list):    # 没跑成时 ok 是 []（run_task 的口径）
                self.notify_stage_changed()

        upload_tasks.run_task(self, job, label="正在存进本单", on_done=on_done)
        if outcome:                                # 当场跑完了（SYNC）
            return outcome[0]
        said = (f"已开始把 {len(todo)} 份文件存进合同号「{order_no}」名下，"
                "进度在底栏的进度圈上；存完这里会说结果。")
        self._hint.setText(said)
        return said

    def _recognize_path(self, path: str) -> None:
        if self._worker is not None:
            self._hint.setText("上一张还在识别，等它出来再拖下一张。")
            return
        self._source_path = path
        self._table_data = None
        self._reviewed_for = ""
        self._photo.clear()
        got = self._sniff_of(path)
        if got is not None and got.kind == "image":   # PDF 的预览由 worker 渲好了再发过来
            pix = QPixmap(str(path))
            if not pix.isNull():
                self._photo.set_pixmap(pix)
        # 2026-09-16 实测（40 行、2560px）：qwen3.8-max 看图 35 秒、之后每行约 1.5 秒，一张几十行
        # 的料单要一两分钟；同日拍板视觉换 qwen3.8-flash（首字 4～7 秒、40 行 42～50 秒）。
        # 原先写「几秒到几十秒」是估的，人等到两分钟只会以为死了——这里只说量级，秒数由进度条说。
        self._hint.setText("正在读图并发给模型……一张几十行的料单要一分钟上下，进度会写在这里。")
        self._busy.set_busy(True)
        self._worker = _RecognizeWorker(path, self)
        self._worker.image_ready.connect(self._show_photo_bytes)
        self._worker.progress.connect(self._hint.setText)
        self._worker.done.connect(self._on_recognized)
        self._worker.finished.connect(self._clear_worker)
        self._worker.start()
        # **起完线程要把界面同步一遍**（2026-09-16 对抗式复核查出）：`_stop_btn` 的可见性
        # 全仓只有 `_sync_busy` 一处在管，而这两行原先只在 `_clear_worker` 里跑
        # ——等于只在识别**结束之后**才对。于是识别那一两分钟里没有「停止」可按
        # （`request_stop` 与 `should_stop` 早就接好了，就是没有按钮去触发），
        # 「按料单识别」也还是可点的、文案没变。
        self._sync_busy()
        self._sync_convert_choices()

    def _read_sheet_path(self, path: str, shown: str = "") -> str:
        """Excel 料单 / 合同表体 → 识别表（代码解析，不经模型；bll/parsers/sheet_scan）。

        2026-09-16 用户「xls 需要能提取内容啊，需要能从 xls 转格式啊」。值是逐格读出来的原文，
        没问题的行已在 bll 里勾上；有问题的行（编号重复、算术对不上）留给核对窗处理——
        全都没问题就不弹核对窗（`_reviewed_for` 直接记上），让人再逐行点一遍勾是把人当校验器用。
        """
        from bll.parsers.sheet_scan import read_sheet_table

        if self._worker is not None:
            self._hint.setText("上一张还在识别，等它出来再放下一份。")
            return self._hint.text()
        self._source_path = path
        self._table_data = None
        self._reviewed_for = ""
        self._photo.clear()
        self._show_source(path)
        table = read_sheet_table(path)
        self._table_data = table
        self._fill_grid()
        shown = shown or self._source_name or Path(path).name
        if not table.rows:
            said = f"{shown}：{table.note}"
            self._hint.setText(said)
            return said
        n_issues = sum(1 for r in table.detail_rows if r.issues)
        if not n_issues:
            self._reviewed_for = path
            said = (f"{shown}：{table.note}在「转成什么格式」里选一种、点「确认转换」就直接转"
                    "（值是从 Excel 逐格读出来的，不用逐格核）。")
        else:
            said = (f"{shown}：{table.note}点「确认转换」会先弹核对窗——有问题的那几行"
                    "改好或者不勾，其余已勾上。")
        self._hint.setText(said)
        return said

    def _show_photo_bytes(self, data: bytes) -> None:
        if self._photo.has_image():
            return
        pix = QPixmap()
        if pix.loadFromData(bytes(data)):
            self._photo.set_pixmap(pix)

    def _clear_worker(self) -> None:
        # 接的是 QThread.finished：**成功、失败、异常三条路都会走到这里**，
        # 只在 _on_recognized 的成功分支里停转圈的话，识别失败时圈会一直转下去。
        self._worker = None
        self._sync_busy()          # 别的活还在跑就继续转（2026-09-16）
        # **识别完了必须把闸门重算一遍**：`_convert_blocked` 在识别期间回的是
        # 「还在识别，等它出来」，识别结束却没有人再算一次，于是确认按钮**永远灰着**、
        # tooltip 还挂着那句话——用户报的「pdf 没法提取文字，我怀疑图片也不能」，
        # 「点不动」那一半就是这一行漏掉造成的（2026-09-16 实测）。
        self._sync_convert_choices()

    def _on_recognized(self, table, err: str) -> None:
        # 识别的结果**不许盖掉还在跑的那条转换**（2026-09-16 审出来的：识别先回来
        # 就把提示条改成失败句，而「整理成 Excel」还在后台跑一分多钟）
        busy = self._export_worker is not None

        def say(text: str) -> None:
            if not busy:
                self._hint.setText(text)

        if table is None:
            # 失败也要把表清空：上一份文件识别出来的行留在格子里，
            # 人会以为那是这一份的（2026-09-16 审出来的）
            self._fill_grid()
            say(err or "识别失败")
            return
        self._table_data = table
        self._fill_grid()
        if not table.rows:
            say(table.note or "没识别出内容。")
            return
        n_issues = sum(1 for r in table.detail_rows if r.issues)
        say(f"{table.note}　自检发现 {n_issues} 行有问题（已标出、默认不勾选）。"
            "在「转成什么格式」里选一种、点「确认转换」，或者点「存为本单料单」，"
            "都会先弹出逐格核对窗——对着原图核对、把没问题的行勾上，勾完才真转、真存。")

    def _fill_grid(self) -> None:
        from bll.parsers.scan_table import COLUMNS

        table = self._table_data
        self._grid.blockSignals(True)
        try:
            rows = table.detail_rows if table else []
            self._grid.setRowCount(len(rows))
            for i, row in enumerate(rows):
                check = QTableWidgetItem()
                check.setFlags(Qt.ItemFlag.ItemIsUserCheckable
                               | Qt.ItemFlag.ItemIsEnabled)
                check.setCheckState(Qt.CheckState.Checked if row.selected
                                    else Qt.CheckState.Unchecked)
                if row.issues:
                    check.setToolTip("；".join(row.issues))
                self._grid.setItem(i, _CHECK_COL, check)
                for c, (key, _zh) in enumerate(COLUMNS, start=1):
                    item = QTableWidgetItem(row.get(key))
                    if row.issues:
                        item.setToolTip("；".join(row.issues))
                    self._grid.setItem(i, c, item)
            self._grid.resizeColumnsToContents()
        finally:
            self._grid.blockSignals(False)
        self._sync_issue_label()
        self._sync_convert_choices()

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
        try:
            conn = db.connect()
            try:
                selfcheck(table, conn=conn)
            finally:
                conn.close()
        except OSError as exc:
            # 没库也自检（算术/量纲那几条不靠库），但要说清词典那几条没跑（2026-09-15）
            selfcheck(table)
            self._hint.setText(f"这次自检没用上库里的词典（打不开数据库：{exc}），只查了算术与量纲。")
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

        **一律按内容判，不看后缀**（2026-09-16 用户「不要让后缀影响功能」）：
        判据是 `self._sniff`（放文件那一刻就判好了，PDF 走 pdfium 0.01~0.06 秒）。
        在此之前这里逐条比后缀，于是一份没有后缀、或后缀写错的文件，明明读得出来也被拦住。

        同日下拉简化成五条之后，这里也从「逐条判十二个 key」改成「判五个目标」——
        具体走哪条出口由 `_on_confirm` 按文件类型决定，不再是人选出来的。
        """
        from bll.formats.content import READABLE_KINDS

        src = self._source_path
        name = (self._source_name or Path(src).name) if src else ""
        got = self._sniff_of(src)
        kind = got.kind if got is not None else ""
        zh = got.zh if got is not None else ""
        if not src:
            return "「要转的文件」那个框里还没有文件——拖一份进去，或者点一下它从本单/云端选。"
        if self._export_worker is not None:
            return "上一份还在转，等它出来。"
        # **「还在识别」只拦真正要用料单表的目标**（2026-09-16）：
        # 原先它拦住所有目标，于是一份扫描件在识别那一两分钟里连「提取文字」都点不动
        # ——而提取文字根本用不上料单表。
        needs_table = (target == "dxf" and self._current_option() == "numbering") or (
            target in _TABLE_TARGETS and bool(self._table_data and self._table_data.rows))
        if self._worker is not None and needs_table:
            return "还在按料单识别，等它出来再用这一条。"
        n = len(self._all_sources())
        if n > 1 and target in ("dxf", "image"):
            # **说清楚，别静默挑一份就转**（2026-09-18）：转 DXF 与转图片都是「一份图对一份
            # 产物」，几份并不起来。挑一份转出来的东西和框里摆着的不是一回事，
            # 而人不会知道转的是哪一份。
            return (f"框里放着 {n} 份文件，而这一条一次只对一份。点一下框选「清空这个框」，"
                    "再只放要转的那一份；「提取文字」和「转 Excel / PDF / Word」"
                    "可以几份一起转成一份。")

        if target == "dxf":
            opts = self._options_for("dxf")
            if not opts:
                return (f"「{name}」是{zh}，转不了 DXF。能转的是：认出料单表的（出编号图）、"
                        "图片或扫描件（铺描图底 / 自动描线）、CAD 导出的矢量 PDF 图纸（原样转）。")
            if self._current_option() in ("pdf_raw", "pdf_scaled"):
                # 这份矢量 PDF 到底转不转得了交给 bll 判（数页面对象，真实 11.5MB 图纸 0.12 秒），
                # 转不了时它给的就是人话
                from bll.formats.exporters import can_convert_pdf

                ok, why = can_convert_pdf(src)
                return "" if ok else why
            return ""

        if kind not in READABLE_KINDS:
            return (f"「{name}」{got.why or '这种文件还不会读'}。"
                    "认的是 PDF、Word、txt、Excel / CSV、图片、DWG / DXF。")
        if target == "text":
            return ""
        if target == "image":
            # 2026-09-17 用户「dwg 没法转 pdf 和图片」：图纸画出来，PDF 逐页渲
            if kind == "drawing" or (got is not None and got.is_pdf):
                return ""
            return (f"「{name}」是{zh}，这一条出不了图片。能出图片的是 CAD 图纸（画出来）"
                    "和 PDF（逐页渲成图）。")
        if target in _TABLE_TARGETS:
            if kind == "drawing":
                if target in ("xlsx", "pdf"):
                    return ""       # Excel = 玻璃清单 + 每张小图 + 图号对照；PDF = 画出来
                from bll.formats.any_export import TABLE_FORMATS

                return (f"「{name}」是 CAD 图纸，出不了 {TABLE_FORMATS.get(target, target)}。"
                        "图纸能出的是 PDF、图片，和「玻璃清单 + 每张小图 + 图号对照」的清单（转 Excel）。")
            # 料单那条路（有料单表）在 _on_confirm 里走，闸门是逐格核对窗（_ensure_reviewed）：
            # 2026-09-15 重做之后核对表不再常摆在页面上，在这里拦就成了
            # 「按钮灰着、而让人去勾的那张表根本不在眼前」。点确认 → 弹核对窗 → 勾完才真转。
            return ""
        return f"还不会转成「{target}」。"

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
            state = f"{len(entries)} 份文件，一起转成一份"
        self._src_box.set_result(state, entries)
        self._sync_convert_choices()

    def _sniff_one(self, path: str):
        """判一份**不是主文件**的档，只为在框里显示它是什么。

        不走 `_sniff_of` 的那份缓存——那份缓存记的是主文件，拿它去判别的文件会把
        主文件的判档结果冲掉（下一次 `_convert_blocked` 就按错的档拦人）。
        """
        from bll.formats.sniff import sniff

        try:
            return sniff(path)
        except Exception:      # noqa: BLE001 - 判不出就只显示文件名，不该拦住这一页
            return None

    def _db_or_why(self):
        """三条「连不上库照样能导」的 DXF 出口共用：返回 (conn 或 None, 连不上的原因)。"""
        from bll.store import db

        try:
            return db.connect(), ""
        except OSError as exc:
            return None, str(exc)

    @staticmethod
    def _note_unregistered(said: str, path: str, no_db: str) -> str:
        """导出来了但没登记进档案，要说出来——不说的话人以为它已经在这一单名下了（2026-09-15）。"""
        if path and no_db:
            return f"{said}　没登记进档案（打不开数据库：{no_db}）。"
        return said

    def _export_pdf_dxf(self, mm_per_pt: float | None = None) -> None:
        """矢量 PDF 图纸 → DXF（与另外两条 DXF 出口同口径：不抛，结果写提示条）。"""
        from bll.formats.exporters import export_pdf_dxf
        from bll.store import db

        src = self._source_path
        if not src:
            return
        conn, no_db = self._db_or_why()
        try:
            path, said = export_pdf_dxf(src, conn=conn, mm_per_pt=mm_per_pt)
        finally:
            if conn is not None:
                conn.close()
        self._hint.setText(self._note_unregistered(said, path, no_db))
        self._add_product(path, "DXF（PDF 图纸）" if mm_per_pt is None else "DXF（PDF 图纸·按比例）")
        if path:
            self.notify_stage_changed()

    def _export_pdf_dxf_scaled(self) -> None:
        """按图上的比例注记转。**比例先回显给人确认才用**（铁律 2）。

        比例错了玻璃就切错，而玻璃是定制品——这是这条链上唯一会害人的一格，
        所以它和别的转换不一样，多一道确认。图上没写、或写了两个不一样的，就不给数，
        如实说并让人走不定比例那一条（铁律 3）。
        """
        from bll.dwg import pdf_scale

        src = self._source_path
        if not src:
            return
        found = pdf_scale.recover_scale(src)
        if not found.found:
            self._hint.setText(found.say)
            self._pending_scale = None
            return
        # 两步式回显：第一次点「确认转换」只把比例摆出来，再点一次才真转。
        # （2026-09-14 定的时候入口是中间那棵树上的一项、双击它；2026-09-16 下拉简化之后
        # 入口是「转 DXF 的做法」选这一条 + 「确认转换」按钮，回显那句话 P9 才跟着改过来。）
        # 为什么不用 QMessageBox：2026-09-14 实测 `QMessageBox.exec()` 在 PySide2 + offscreen
        # 上必段错误（三种关法都炸，拿现成的 orders_activity._confirm 直接调也炸），
        # 于是 Win7 那一关根本验不到它——本仓所有 QMessageBox 确认框在那一关上都没真 exec 过
        # （详见 tools/win7_dialog_sweep.py 里记的覆盖缺口）。比例错了玻璃就切错，
        # 这一格恰恰最不该靠「没验过的模态」把关，所以改成不走模态的两步式。
        shown = (src, found.mm_per_pt)
        if self._pending_scale != shown:
            self._pending_scale = shown
            self._hint.setText(found.say + " 没问题就再点一次「确认转换」，按这个比例出图。")
            return
        self._pending_scale = None
        self._export_pdf_dxf(mm_per_pt=found.mm_per_pt)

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
        src = self._drawing_sources() or ([self._source_path] if self._source_path else [])
        if not src:
            return
        if self._sheet_worker is not None:
            self._hint.setText("上一份清单还在整理，等它出来再点。")
            return
        self._hint.setText("正在读图纸、切小图、按块属性与轮廓整理玻璃清单……大图要十几秒。")
        self._busy.set_busy(True)
        self._sheet_worker = _SheetIndexWorker(src if len(src) > 1 else src[0], self)
        self._sheet_worker.done.connect(self._on_sheet_index_done)
        # 线程整个没了也要停圈：done 目前必发（run 里 try/finally 包着），
        # 但转圈不该指望别人的 run 写得对——停两次是无害的。
        self._sheet_worker.finished.connect(self._clear_sheet_worker)
        self._sheet_worker.start()
        self._sync_busy()               # 同上：停止键只有它在管

    def _clear_sheet_worker(self) -> None:
        self._sheet_worker = None
        self._sync_busy()

    def _on_sheet_index_done(self, path: str, said: str) -> None:
        self._sheet_worker = None
        self._sync_busy()
        self._hint.setText(said)
        self._add_product(path, "Excel（图纸清单：玻璃 / 小图 / 图号对照）", doc_kind="drawing_sheets")
        if path:
            self.notify_stage_changed()

    def _add_product(self, path: str, fmt: str, *, doc_kind: str = "export") -> None:
        """右栏：记一条「转出来的文件」。只记真转成了的（path 非空）。

        `doc_kind` 要跟着这一条转换走（2026-09-16 审出来的）：转换那一刻已经按
        `converted` / `drawing_sheets` 登记过了，右栏原先一律硬写 `export`，
        再点「存进本单」就把它改写成 `export`——交付阶段数的正是那个码，
        转一份 PDF 就能把交付判成 done。
        """
        if not path:
            return
        from bll import clock
        from PySide6.QtWidgets import QTableWidgetItem as _Item

        row = self._products.rowCount()
        self._product_rows.append({"src_path": str(path), "archive_path": "",
                                   "kind": "export", "doc_kind": doc_kind})
        self._products.insertRow(row)
        for col, text in enumerate((clock.now_str(), fmt, Path(path).name)):
            self._products.setItem(row, col, _Item(text))
        self._products.set_row_path(row, str(path))
        self._products.scrollToBottom()
        # 第一份转出来时在提示条**后面接一句**说它在哪儿、能拖走（2026-09-25：原先右栏底下
        # 常驻一条备注说这些，砍了）。接而不是换——调用方刚把这一次转换的结果写在提示条上
        # （含缺项、提货方式认不出这类要人看的话），盖掉它就是「干完了不吱声」的反面。
        if self._products.rowCount() == 1:
            now = self._hint.text().strip()
            said = "转出来的文件已列进「转出来的文件」那一栏，可以直接拖出去。"
            self._hint.setText(f"{now}　{said}" if now else said)

    def _open_product(self, item) -> None:
        path = self._products.path_of(item.row())
        if not path:
            return
        from bll.files_open import open_file

        _ok, said = open_file(str(path))
        self._hint.setText(said)

    # ---- 主出口：存为本单料单（bll/formats/to_order） ----

    def _save_to_order(self) -> str:
        """「存为本单料单」：把核对勾选过的料单入库成当前这一单的料单。

        **先过逐格核对窗**（P9，2026-09-25 补回来的）：2026-09-16 之前它是格式下拉里的一条，
        和别的料单出口一起走 `_SCAN_KEYS` → `_ensure_reviewed`；搬成按钮时那道闸门没跟着搬，
        于是识别完直接点它，没问题的行（默认勾着）就不经人看一眼入了库，识别件还被回标成
        「核对过了」——文件头写着「永远没有」的那条「识别直接入库」。
        先查合同号再弹核对窗：没锁定单就让人核对一遍、最后才说存不进去，是白让人干活。
        """
        from bll.formats.to_order import save_scan_as_order_material
        from bll.store import db

        if self._table_data is None:
            return ""
        ctx = self.order_context()
        oid = ctx.get("order_id")
        if oid is None:
            said = ("还没有锁定合同号：先到资源页点中那一单（或在检索栏填上合同号、单据号），再回来点「存为本单料单」。"
                    "料单必须有归属，这里不会替你编一个合同号。")
            self._hint.setText(said)
            return said
        if not self._ensure_reviewed("存"):
            return self._hint.text()
        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库：{exc}"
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
            self.notify_stage_changed()
        return said

    # ---- 四条导出出口（bll/formats/exporters，全部登记档案） ----

    def _export_with(self, fn, fmt: str = "") -> None:
        from bll.store import db

        if self._table_data is None:
            return
        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{exc}")
            return
        try:
            path, said = fn(self._table_data, conn=conn)
        finally:
            conn.close()
        self._hint.setText(said)
        self._add_product(path, fmt)
        self.notify_stage_changed()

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
        from bll.formats.exporters import export_scan_dxf

        self._export_with(export_scan_dxf, "DXF（编号图）")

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

    def _export_pdf_images(self) -> None:
        """PDF → 图片（逐页渲，不经过模型）。"""
        from bll.formats.any_export import pdf_to_images

        self._run_export(pdf_to_images, "图片（PDF 逐页）")

    def _export_content(self, target: str, option: str) -> None:
        """任何文件 → xlsx / pdf / docx（qwen 主线，跑在线程里）。

        选了厂里版式（合同 / 订单）时走 `export_doc_with_layout`：qwen 填表单 →
        **接单页那条路同一份渲染代码**出真模板。不选版式才是通用的那张表。
        2026-09-16 用户「转化出的 excel 的合同格式完全不对，导出这一步的填表你必须让 ai 来」。
        """
        from bll.formats.any_export import (
            DOC_LAYOUTS,
            TABLE_FORMATS,
            _LAYOUT_ZH,
            export_content_as,
            export_doc_with_layout,
        )

        what = TABLE_FORMATS.get(target, target)
        if option and target == "xlsx" and (option in DOC_LAYOUTS or option == _CUSTOM_LAYOUT):
            # 2026-09-20 起走「填 → 问缺漏 → 落文件」那条（`_run_doc_plan`），
            # 不再一口气跑完 `export_doc_with_layout`——那个函数留给用例与别的调用方。
            zh = ("其他（自己放的版式）" if option == _CUSTOM_LAYOUT
                  else _LAYOUT_ZH.get(option, option))
            self._run_doc_plan(f"Excel（{zh}）", layout_key=option)
            return
        title = self._layout_combo.currentText() if option else ""
        self._run_export(export_content_as,
                         f"{what}（qwen 整理·{title}）" if option else f"{what}（qwen 整理）",
                         multi=True, fmt=target, layout_key=option)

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
                         fmt=target, layout_key=option, scan_table=table,
                         source_name=self._source_name or Path(self._source_path).name)

    def _run_export(self, fn, label: str, *, multi: bool = False, **kwargs) -> None:
        """起一条后台转换。`label` 只是右栏那一列显示的名字；**别叫 fmt**——
        出口自己也有一个 `fmt` 参数（要出 xlsx 还是 pdf），重名会撞成
        「got multiple values for argument」。

        `multi=True`：把**框里全部文件**交给出口（`read_contents` 并成一份内容）。
        只有内容那条路这么传；一次只对一份的那几种照旧传主文件。
        """
        src = self._all_sources() if multi else self._source_path
        if not src:
            return
        # **转正的副本在这里顶掉原件**（2026-09-18）。替换只放这一处：所有后台转换都
        # 从这个漏斗走，放在这儿改一次就够，判档 / 计数那些仍然看原件（不然文件名都变了）。
        src = ([self._rotated.get(p, p) for p in src] if isinstance(src, list)
               else self._rotated.get(src, src))
        if self._export_worker is not None:
            self._hint.setText("上一份还在转，等它出来。")
            return
        self._hint.setText("正在读文件内容……文字版几秒钟；要叫 qwen 的（图片、扫描件、整理成表）"
                           "要几十秒到一两分钟，进度写在这里。")
        self._export_worker = _ExportWorker(fn, src, self, **kwargs)
        self._sync_busy()
        self._export_worker.progress.connect(self._hint.setText)
        self._export_worker.done.connect(
            lambda path, said, f=label: self._on_export_done(path, said, f))
        self._export_worker.finished.connect(self._clear_export_worker)
        self._export_worker.start()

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
        白等一分钟的模型调用之后才告诉他这份表用不了。"""
        path = self._custom_template_path()
        if not path:
            # 空白表被拿掉了：别让「这张表读出来 N 行 × M 列」还挂在提示条上（2026-09-27 复核）
            self._hint.setText("空白表已从框里拿掉；要按自己的表填，再放一张 xlsx 进来。")
            self._sync_convert_choices()
            return
        from bll.formats.custom_form import read_blank_form

        got = read_blank_form(path)
        if not got.ok:
            self._hint.setText(got.why)
        else:
            said = (f"这张表读出来 {got.nrows} 行 × {got.ncols} 列，"
                    f"上面印着字的格子有 {len(got.printed)} 个——那些一个都不会动，"
                    "只往空格里填。")
            self._hint.setText(said + ("　" + got.truncated if got.truncated else ""))
        self._sync_convert_choices()

    # ---------------------------------------------------- 填单据 → 确认缺漏 → 落文件

    def _run_doc_plan(self, label: str, *, layout_key: str) -> None:
        """厂里那几种版式 / 「其他」那条：先填，**缺漏先问人**，确认了才落文件。"""
        src = self._all_sources()
        if not src:
            return
        src = [self._rotated.get(p, p) for p in src]
        if self._export_worker is not None:
            self._hint.setText("上一份还在转，等它出来。")
            return
        template = self._custom_template_path() if layout_key == _CUSTOM_LAYOUT else None
        if layout_key == _CUSTOM_LAYOUT and not template:
            self._hint.setText("选了「其他」，先把当版式的那份空白表放进下面那个框里"
                               "（要 .xlsx，我们会往它的副本上逐格填，表上原有的字一个都不动）。")
            return
        self._hint.setText("正在读文件内容……要叫 qwen 的要几十秒到一两分钟，进度写在这里。")
        self._export_worker = _DocPlanWorker(src, self, layout_key=layout_key,
                                             template=template)
        self._sync_busy()
        self._export_worker.progress.connect(self._hint.setText)
        self._export_worker.done.connect(
            lambda plan, why, f=label: self._on_doc_planned(plan, why, f))
        self._export_worker.finished.connect(self._clear_export_worker)
        self._export_worker.start()

    def _on_doc_planned(self, plan, why: str, label: str) -> None:
        """填完了。缺了格子就先弹窗问，确认了才渲染（渲染不调模型，主线程上就够快）。"""
        if plan is None or not getattr(plan, "ok", False):
            self._hint.setText(why or getattr(plan, "note", "") or "没填出这份单据。")
            return
        filled: dict = {}
        if plan.asks and self._confirm_missing() and self._exec_dialogs:
            from ui.widgets.missing_info_dialog import MissingInfoDialog

            dlg = MissingInfoDialog(plan.title, plan.asks, plan.flags, self.dialog_parent())
            if dlg.exec() != QDialog.DialogCode.Accepted:
                # **「先不出」就真的不出**：半份单据比没有单据糟
                self._hint.setText(f"这一次没有出文件（有 {len(plan.asks)} 格没读出来，"
                                   "你选了先不出）。")
                return
            filled = dlg.filled()
        from bll.formats.any_export import render_plan

        conn, no_db = self._db_or_why()
        try:
            path, said = render_plan(plan, conn=conn, filled=filled)
        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[format] 落单据异常: {exc!r}", file=sys.stderr, flush=True)
            self._hint.setText("写这份单据的时候出错了，请重试；若反复出现请联系管理员")
            return
        finally:
            if conn is not None:
                conn.close()
        if path and no_db:
            said += f"（这份产物没登记进档案：{no_db}）"
        if not filled and plan.asks:
            # 弹窗关掉 / 离屏时也要把「有几格空着」说出来，别只在窗里说过
            said += f"　有 {len(plan.asks)} 格没读出来，单据上空着。"
        self._on_export_done(path, said, label)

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
        # 接 finished：成功 / 失败 / 异常三条路都走到这里，圈才停得下来
        self._export_worker = None
        self._sync_busy()
        self._sync_convert_choices()

    def _on_export_done(self, path: str, said: str, fmt: str) -> None:
        self._hint.setText(said)
        if path:
            from bll.formats.any_export import DOC_KIND

            self._add_product(path, fmt, doc_kind=DOC_KIND)
            self.notify_stage_changed()

    def _image_for_cad(self, src: str) -> tuple[str, str]:
        """扫描件 PDF / gif / tif 先落一张 PNG（bll/formats/any_export.image_for_cad）。"""
        from bll.formats.any_export import image_for_cad

        return image_for_cad(src)

    def _export_underlay(self) -> None:
        from bll.formats.exporters import export_underlay_dxf
        from bll.store import db

        src = self._source_path
        if not src:
            return
        conn, no_db = self._db_or_why()
        try:
            img, why = self._image_for_cad(src)
            path, said = export_underlay_dxf(img, conn=conn) if img else ("", why)
        finally:
            if conn is not None:
                conn.close()
        self._hint.setText(self._note_unregistered(said, path, no_db))
        self._add_product(path, "DXF（描图底）")

    def _export_sketch(self) -> None:
        """手画图自动描线成 DXF 参考稿（与 _export_underlay 同口径：不抛，结果写提示条）。"""
        from bll.formats.exporters import export_sketch_dxf
        from bll.store import db

        src = self._source_path
        if not src:
            return
        conn, no_db = self._db_or_why()
        try:
            img, why = self._image_for_cad(src)
            path, said = export_sketch_dxf(img, conn=conn) if img else ("", why)
        finally:
            if conn is not None:
                conn.close()
        self._hint.setText(self._note_unregistered(said, path, no_db))
        self._add_product(path, "DXF（自动描线）")
        if path:
            self.notify_stage_changed()

    # ------------------------------------------------------------ 读图纠错页签

    def _build_readhints_tab(self) -> QWidget:
        from ui.widgets.dxf_view import DxfView

        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(8)

        bar = QHBoxLayout()
        scan = QPushButton("打开图纸（DXF / DWG）")
        set_btn_role(scan, "primary")
        scan.setToolTip("把图画出来、列出图层；词典里还没有的图层记成待确认，逐条教给系统")
        scan.clicked.connect(self._pick_dxf)
        bar.addWidget(scan)
        from_order = QPushButton("从本单文件里选")
        set_btn_role(from_order, "ghost")
        from_order.setToolTip("在当前单的文件夹里挑一张图纸")
        from_order.clicked.connect(lambda: self._choose_order_file("drawing"))
        bar.addWidget(from_order)
        all_layers = QPushButton("全部图层")
        set_btn_role(all_layers, "ghost")
        all_layers.setToolTip("取消点亮，所有图层恢复原色")
        all_layers.clicked.connect(self._show_all_layers)
        bar.addWidget(all_layers)
        fit = QPushButton("适应窗口")
        set_btn_role(fit, "ghost")
        fit.clicked.connect(lambda: self._view.fit())
        bar.addWidget(fit)
        bar.addStretch()
        confirm = QPushButton("确认选中")
        set_btn_role(confirm, "ghost")
        confirm.setToolTip("词典表里选中的条目标为已确认，之后读图就按这个含义认")
        confirm.clicked.connect(self._confirm_hints)
        delete = QPushButton("删除选中")
        set_btn_role(delete, "fail")
        delete.clicked.connect(self._delete_hints)
        for w in (confirm, delete):
            bar.addWidget(w)
        v.addLayout(bar)

        split = QSplitter(Qt.Orientation.Horizontal)
        # 2026-09-16：允许折叠、两边都能压到很窄。**页面的最小宽度是两个页签里大的那个**，
        # 而这根分栏原先把「读图纠错」顶到 670px，于是连「料单转换」那一页都跟着缩不下去，
        # 一开对话栏（外壳只给工作区 560px）内容就互相压住——用户报的「ui 有重叠」。
        # 窄的时候人可以自己把分隔条拖开，但不能因为它而让整页挤坏。
        split.setChildrenCollapsible(True)
        # 左：图（2026-09-08 用户「根本看不到图」）
        self._view = DxfView()
        self._view.setMinimumWidth(0)
        self._view.setToolTip("滚轮缩放，按住拖动；右边点一层，这一层就亮、其余压暗")
        split.addWidget(self._view)

        right = QSplitter(Qt.Orientation.Vertical)
        right.setChildrenCollapsible(True)
        right.setMinimumWidth(0)
        # 右上：本图的图层清单（点亮 / 显示 / 填含义）
        top = QWidget()
        tv = QVBoxLayout(top)
        tv.setContentsMargins(0, 0, 0, 0)
        tv.setSpacing(4)
        # 开页时空着；读完一张图之后写结果（共几层、几个已确认）——`_fill_layer_table`。
        # 「点一行 = 图上只亮这一层」那类怎么用的话进表的 tooltip（2026-09-25 备注全砍）
        self._layer_note = QLabel("")
        self._layer_note.setProperty("class", "infoText")
        self._layer_note.setWordWrap(True)
        tv.addWidget(self._layer_note)
        self._layer_table = QTableWidget(0, len(_LAYER_COLS))
        self._layer_table.setHorizontalHeaderLabels(_LAYER_COLS)
        self._layer_table.setToolTip("本图的图层：点一行 = 图上只亮这一层；「含义」列双击填写")
        self._layer_table.verticalHeader().setVisible(False)
        self._layer_table.setAlternatingRowColors(True)
        self._layer_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._layer_table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self._layer_table.horizontalHeader().setStretchLastSection(True)
        self._layer_table.itemSelectionChanged.connect(self._on_layer_selection)
        self._layer_table.itemChanged.connect(self._on_layer_item_changed)
        mark_table(self._layer_table)
        from ui.widgets.table_menu import install_row_menu

        l_menu = install_row_menu(
            self._layer_table, kind="read_hint", label="图层",
            row_getter=lambda i: self._layer_rows[i] if 0 <= i < len(self._layer_rows) else None,
            on_result=lambda t: self._h_hint.setText(t))
        l_menu.ask_ai.connect(self.ask_ai)
        tv.addWidget(self._layer_table, stretch=1)
        self._digest = QLabel("")
        self._digest.setProperty("class", "infoText")
        self._digest.setWordWrap(True)
        self._digest.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        tv.addWidget(self._digest)
        right.addWidget(top)

        # 右下：读图词典（全局）
        bottom = QWidget()
        bv = QVBoxLayout(bottom)
        bv.setContentsMargins(0, 0, 0, 0)
        bv.setSpacing(4)
        # 只留名字，说明进 tooltip（2026-09-25 用户拍板：常驻的备注全砍）。
        # 短了之后也不会把整页的最小宽度顶上去——页面的最小宽度是两个页签里大的那个，
        # 而外壳给工作区的下限只有 600px，顶上去就会在开对话栏时内容互相压住（2026-09-16）
        dict_note = QLabel("读图词典")
        dict_note.setProperty("class", "infoText")
        dict_note.setWordWrap(True)
        dict_tip = "所有图纸共用；含义双击填，「确认选中」后才用于读图"
        dict_note.setToolTip(dict_tip)
        bv.addWidget(dict_note)
        self._h_table = QTableWidget(0, 6)
        self._h_table.setHorizontalHeaderLabels(
            ("编号", "类型", "模式", "含义（双击填写）", "状态", "出现次数"))
        self._h_table.setToolTip(dict_tip)
        self._h_table.verticalHeader().setVisible(False)
        self._h_table.setAlternatingRowColors(True)
        self._h_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._h_table.horizontalHeader().setStretchLastSection(True)
        self._h_table.itemChanged.connect(self._on_hint_edited)
        mark_table(self._h_table)
        h_menu = install_row_menu(
            self._h_table, kind="read_hint", label="读图认知",
            row_getter=lambda i: (getattr(self, "_h_rows", []) or [None] * (i + 1))[i]
                                  if 0 <= i < len(getattr(self, "_h_rows", [])) else None,
            on_delete=self._menu_delete_hints,
            on_result=lambda t: self._h_hint.setText(t))
        h_menu.ask_ai.connect(self.ask_ai)
        bv.addWidget(self._h_table, stretch=1)
        right.addWidget(bottom)
        right.setStretchFactor(0, 3)
        right.setStretchFactor(1, 2)
        split.addWidget(right)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        v.addWidget(split, stretch=1)

        self._h_hint = QLabel(
            "客户图纸里的图层名、颜色号是绘图室的私有约定（如「!ZN3-玻璃幕墙-4」）。"
            "打开一张图，点右边的某一层，图上就只亮这一层——看清它是玻璃、副框还是辅助线，"
            "把含义填进去。这里没有 AI 参与：是人教系统，系统不猜。")
        self._h_hint.setProperty("class", "infoText")
        self._h_hint.setWordWrap(True)
        self._h_busy = BusyHintRow(self._h_hint)
        v.addWidget(self._h_busy)
        return page

    def _pick_dxf(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self.dialog_parent(), "选择图纸", "", "图纸 (*.dxf *.dwg);;所有文件 (*)")
        if path:
            self.load_drawing(path)

    def load_drawing(self, path: str) -> None:
        """读一张图纸（后台线程）：画图 + 图层清单 + 词典对照 + 读到了什么。"""
        if self._drawing_worker is not None:
            self._h_hint.setText("上一张图还在读，等它出来再开下一张。")
            return
        if Path(path).suffix.lower() == ".dwg":
            self._h_hint.setText(f"正在读 {Path(path).name}……DWG 第一次要先经转换器转成 DXF，"
                                 "大图可能要半分钟（转过一次后有缓存）。")
        else:
            self._h_hint.setText(f"正在读 {Path(path).name}……大图要一两秒。")
        self._h_busy.set_busy(True)
        self._drawing_worker = _DrawingWorker(path, self)
        self._drawing_worker.done.connect(self._on_drawing_read)
        self._drawing_worker.finished.connect(self._clear_drawing_worker)
        self._drawing_worker.start()

    def _survey_path(self, path: str) -> None:
        """旧入口名（AI 跳转 / 测试用）：同 load_drawing。"""
        self.load_drawing(path)

    def _clear_drawing_worker(self) -> None:
        self._drawing_worker = None
        self._h_busy.set_busy(False)

    def wait_workers(self, timeout_ms: int = 30000) -> None:
        """等后台识别 / 读图跑完并把结果送进界面（离屏测试用；界面上不需要调）。"""
        for w in (self._worker, self._drawing_worker, self._export_worker):
            if w is not None:
                w.wait(timeout_ms)
        app = QApplication.instance()
        if app is not None:
            for _ in range(3):
                app.processEvents()

    def _on_drawing_read(self, payload, err: str) -> None:
        if payload is None:
            self._h_hint.setText(err or "读图失败")
            return
        self._drawing = payload
        geom = payload.get("geometry")
        if geom is not None and geom.ok:
            self._view.load_geometry(geom)
        elif payload.get("thumbnail"):
            self._view.load_image(payload["thumbnail"])
        else:
            self._view.clear()
        self.refresh_hints()
        self._fill_layer_table()
        self._fill_digest()
        said = payload.get("said") or ""
        if geom is not None and geom.note and geom.ok:
            said = (said + "　" if said else "") + geom.note
        # 核对页跳过来时带的图号：图画完了才挪得过去（2026-09-14）
        want = getattr(self, "_pending_drawing_no", "")
        if want:
            self._pending_drawing_no = ""
            _found, note = self._view.center_on_text(want)
            if note:
                said = (said + "　" if said else "") + note
        self._h_hint.setText(said or "已读入。")

    def _hint_index(self) -> dict[tuple[str, str], dict]:
        return {(r["hint_type"], r["pattern"]): r for r in getattr(self, "_h_rows", [])}

    def _fill_layer_table(self) -> None:
        from bll.readhints.library import STATUS_ZH

        payload = self._drawing or {}
        survey = payload.get("survey")
        geom = payload.get("geometry")
        index = self._hint_index()
        rows: list[dict] = []
        if survey is not None:
            for item in survey.items:
                hint = index.get(("layer", item.pattern))
                lg = geom.layers.get(item.pattern) if geom is not None else None
                rows.append({
                    "hint_type": "layer", "pattern": item.pattern, "count": item.count,
                    "id": hint["id"] if hint else None,
                    "meaning": (hint["meaning"] if hint else item.meaning) or "",
                    "status": (hint["status"] if hint else ("confirmed" if item.meaning else "")),
                    "note": item.note,
                    "off": bool(lg.off) if lg is not None else False,
                    "drawn": bool(lg is not None and (lg.polylines or lg.texts)),
                })
        self._layer_rows = rows
        table = self._layer_table
        table.blockSignals(True)
        try:
            table.setRowCount(len(rows))
            for i, r in enumerate(rows):
                show = QTableWidgetItem()
                show.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                visible = self._view.is_layer_visible(r["pattern"]) if r["drawn"] else False
                show.setCheckState(Qt.CheckState.Checked if visible else Qt.CheckState.Unchecked)
                if r["off"]:
                    show.setToolTip("原图里这一层是关闭的（负色号），默认不画；勾上可以看")
                elif not r["drawn"]:
                    show.setToolTip("这一层在图里没有画得出来的东西")
                table.setItem(i, _LAYER_SHOW, show)
                name = QTableWidgetItem(r["pattern"])
                if r["note"]:
                    name.setToolTip(r["note"])
                status = r["status"]
                status_zh = STATUS_ZH.get(status, status) if status else "没教过"
                for c, value in ((_LAYER_NAME, name), (_LAYER_COUNT, QTableWidgetItem(str(r["count"]))),
                                 (_LAYER_MEANING, QTableWidgetItem(r["meaning"])),
                                 (_LAYER_STATUS, QTableWidgetItem(status_zh))):
                    item = value
                    if c != _LAYER_MEANING:
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    table.setItem(i, c, item)
            table.resizeColumnsToContents()
        finally:
            table.blockSignals(False)
        n_conf = sum(1 for r in rows if r["status"] == "confirmed")
        n_pend = sum(1 for r in rows if r["status"] == "pending")
        n_new = len(rows) - n_conf - n_pend
        src = Path(str(payload.get("source") or "")).name
        # 只写结果（怎么用的话在表的 tooltip 里，2026-09-25）
        self._layer_note.setText(
            f"本图图层（{src}）：共 {len(rows)} 个，已确认含义 {n_conf} 个、待确认 {n_pend} 个、"
            f"没教过 {n_new} 个。")

    def _fill_digest(self) -> None:
        payload = self._drawing or {}
        doc = payload.get("doc")
        geom = payload.get("geometry")
        if doc is None and geom is None:
            self._digest.setText("")
            return
        bits = []
        if doc is not None:
            nos = list(doc.drawing_nos)
            shown = "、".join(nos[:8]) + ("…" if len(nos) > 8 else "")
            bits.append(f"读到：文字 {len(doc.texts)} 条、块引用 {len(doc.blocks)} 个、"
                        f"图号 {len(nos)} 个" + (f"（{shown}）" if nos else "（没有认出图号）"))
        if geom is not None and geom.truncated:
            bits.append(geom.note)
        bits.append("读图纠错没有 AI 参与：图层的含义由人在这里填，系统只按确认过的含义认图。")
        self._digest.setText("　".join(bits))

    def _on_layer_selection(self) -> None:
        model = self._layer_table.selectionModel()
        if model is None:
            return
        names = {self._layer_rows[ix.row()]["pattern"] for ix in model.selectedRows()
                 if 0 <= ix.row() < len(self._layer_rows)}
        self._view.highlight(names)

    def _show_all_layers(self) -> None:
        self._layer_table.clearSelection()
        self._view.highlight(None)

    def _on_layer_item_changed(self, item: QTableWidgetItem) -> None:
        r = item.row()
        if not (0 <= r < len(self._layer_rows)):
            return
        row = self._layer_rows[r]
        if item.column() == _LAYER_SHOW:
            self._view.set_layer_visible(row["pattern"], item.checkState() == Qt.CheckState.Checked)
            return
        if item.column() != _LAYER_MEANING:
            return
        meaning = item.text().strip()
        from bll.readhints.library import add_hint, update_hint
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._h_hint.setText(f"打不开数据库：{exc}")
            return
        try:
            if row.get("id") is not None:
                _ok, said = update_hint(conn, int(row["id"]), meaning=meaning)
            else:
                src = Path(str((self._drawing or {}).get("source") or "")).name
                _ok, said = add_hint(conn, "layer", row["pattern"], meaning, scope=src,
                                     status="pending", source_ref=f"survey:{src}")
        finally:
            conn.close()
        self.refresh_hints()
        self._fill_layer_table()
        self._h_hint.setText(said)

    def _open_db(self, hint):
        """开库；连不上就把原因写到 `hint` 上、记进 `_db_why`、返回 None。

        2026-09-15：公司库要登录才连之后，读图纠错页签里四处 `conn = db.connect()` 没包 try，
        没登录时点「确认 / 删除」、改「含义」那一格，异常直接从 Qt 槽里抛——「点了没反应」。
        与词典页同一个小助手（那边同一天同一批修的）。
        """
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            hint.setText(f"打不开数据库：{exc}")
            self._db_why = str(exc)
            return None
        self._db_why = ""
        return conn

    def refresh_hints(self) -> None:
        from bll.readhints.library import HINT_TYPES, STATUS_ZH, list_hints

        conn = self._open_db(self._h_hint)
        if conn is None:
            return
        try:
            rows = list_hints(conn)
        finally:
            conn.close()
        self._h_rows = rows
        self._h_table.blockSignals(True)
        try:
            self._h_table.setRowCount(len(rows))
            for i, r in enumerate(rows):
                values = (str(r["id"]), HINT_TYPES.get(r["hint_type"], r["hint_type"]),
                          r["pattern"], r["meaning"],
                          STATUS_ZH.get(r["status"], r["status"]),
                          str(r["seen_count"]))
                for c, value in enumerate(values):
                    item = QTableWidgetItem(str(value))
                    if c != 3:      # 只有「含义」列可编辑
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    self._h_table.setItem(i, c, item)
            self._h_table.resizeColumnsToContents()
        finally:
            self._h_table.blockSignals(False)

    def _on_hint_edited(self, item: QTableWidgetItem) -> None:
        if item.column() != 3:
            return
        rows = getattr(self, "_h_rows", [])
        if not (0 <= item.row() < len(rows)):
            return
        from bll.readhints.library import update_hint

        conn = self._open_db(self._h_hint)
        if conn is None:
            return
        try:
            _ok, said = update_hint(conn, int(rows[item.row()]["id"]),
                                    meaning=item.text())
        finally:
            conn.close()
        self.refresh_hints()
        if self._drawing is not None:
            self._fill_layer_table()
        self._h_hint.setText(said)

    def _selected_hint_ids(self) -> list[int]:
        rows = getattr(self, "_h_rows", [])
        model = self._h_table.selectionModel()
        sel = model.selectedRows() if model else []
        ids = [int(rows[ix.row()]["id"]) for ix in sel if 0 <= ix.row() < len(rows)]
        if ids:
            return ids
        # 词典表没选时，看本图图层表选了哪些已入词典的层（同一动作两处都能发起）
        lmodel = self._layer_table.selectionModel()
        lsel = lmodel.selectedRows() if lmodel else []
        return [int(self._layer_rows[ix.row()]["id"]) for ix in lsel
                if 0 <= ix.row() < len(self._layer_rows)
                and self._layer_rows[ix.row()].get("id") is not None]

    def _confirm_hints(self) -> None:
        from bll.readhints.library import confirm_hints

        ids = self._selected_hint_ids()
        if not ids:
            self._h_hint.setText("先选中要确认的条目（词典表或本图图层表都行）。")
            return
        conn = self._open_db(self._h_hint)
        if conn is None:
            return
        try:
            said = confirm_hints(conn, ids)
        finally:
            conn.close()
        self.refresh_hints()
        if self._drawing is not None:
            self._fill_layer_table()
        self._h_hint.setText(said)

    def _delete_hints(self) -> None:
        from bll.readhints.library import delete_hints

        ids = self._selected_hint_ids()
        if not ids:
            return
        conn = self._open_db(self._h_hint)
        if conn is None:
            return
        try:
            said = delete_hints(conn, ids)
        finally:
            conn.close()
        self.refresh_hints()
        if self._drawing is not None:
            self._fill_layer_table()
        self._h_hint.setText(said)

    def _scan_row_dict(self, i: int) -> dict | None:
        table = self._table_data
        rows = table.detail_rows if table else []
        if not (0 <= i < len(rows)):
            return None
        row = rows[i]
        return {"glass_no": row.get("glass_no"), "index": row.index}

    def _menu_delete_hints(self, rows: list[dict]) -> str:
        from bll.readhints.library import delete_hints

        ids = [int(r["id"]) for r in rows if r.get("id") is not None]
        conn = self._open_db(self._h_hint)
        if conn is None:
            return self._h_hint.text()
        try:
            said = delete_hints(conn, ids)
        finally:
            conn.close()
        self.refresh_hints()
        if self._drawing is not None:
            self._fill_layer_table()
        return said

    # ------------------------------------------------------------ 生命周期

    def refresh(self) -> None:
        self._sync_context()
        self.refresh_hints()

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

    def apply_params(self, params: dict) -> str:
        """`drawing_no` 是 2026-09-14 加的：核对页双击一条图纸类发现跳过来，
        打开这张图并把视野挪到那个图号上（定位不到就如实说，不假装）。

        `paths` / `target` / `option` / `run` 是 2026-09-24 加的：首页「图纸信息提取」那张卡
        把选好的图纸交过来、选好「转 Excel」、直接开跑。**开跑走的是这一页自己的「确认」**
        （`_on_confirm`），`_convert_blocked` 那十道拦截一道不少；拦下了就说为什么、不开跑。
        """
        focus = str(params.get("focus") or "").strip()
        path = str(params.get("path") or "").strip()
        drawing_no = str(params.get("drawing_no") or "").strip()
        many = [str(p) for p in (params.get("paths") or []) if p]
        target = str(params.get("target") or "").strip()
        if many or target:
            from PySide6.QtCore import QTimer

            self._tabs.setCurrentIndex(0)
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
            if dropped:
                said = (f"框里原先的 {dropped} 份文件已先拿出去，这一趟只转刚交过来的这 "
                        f"{len(many)} 份。　{said}")
            if target:
                wrong = self.choose_target(target, str(params.get("option") or ""))
                if wrong:
                    return (f"{said}　{wrong}").strip()
            if params.get("run"):
                why = self._convert_blocked(self._current_target())
                if why:
                    return (f"{said}　没有开始转：{why}").strip()
                # 同「从这一单的文件里选」那条：排到事件循环下一轮再开跑，别把壳层的切页卡在半路
                QTimer.singleShot(0, self._on_confirm)
                said = (f"{said}　已经开始转，进度写在下面的提示条里。").strip()
            return said
        if path:
            # 读图跑在 QThread 里，`open_path` 返回时图还没画出来——**定位要等读完**，
            # 当场调 center_on_text 必然落空（2026-09-14 踩到）
            if drawing_no and Path(path).suffix.lower() in _DRAWING_SUFFIXES:
                self._pending_drawing_no = drawing_no
            return self.open_path(path)
        if focus == "pick_order_file":
            # 接单页「导出订单/合同」跳过来（2026-09-20 用户拍板）：落到「料单转换」那一页签，
            # 把「从这一单的文件里选（含云端）」**直接端出来**——人在接单页已经表达过
            # 「要出这一单的单据」，到了这儿再叫他点一次框、再从菜单里挑一次，就是让他
            # 把同一件事说两遍。
            from PySide6.QtCore import QTimer

            self._tabs.setCurrentIndex(0)
            ctx = self.order_context()
            if ctx.get("order_id") is None:
                # 这一句和接单页那边说的是同一件事，但**指路不同**：那边人还在能填的地方，
                # 这边得把他指回去（同本仓「措辞不同，指路必须一致」那条）
                said = ("已打开「整理」页，但还不知道是哪一单："
                        "回资源页点中那一行或那张卡片（或在检索栏「合同号」里填完整合同号），"
                        "进它的文件夹再点「导出订单/合同」。")
                self._hint.setText(said)
                return said
            if self._exec_dialogs:
                # **要等这一页真的显示出来再弹**：apply_params 还在壳层切页那一串调用里，
                # 当场 exec 会把导航卡在半路——调用方拿不到返回值（接单页那句提示条就写不出来），
                # 而人看到的是一个浮在旧页面上的对话框。singleShot(0) 排到事件循环下一轮。
                QTimer.singleShot(0, lambda: self._choose_order_file("any"))
            said = (f"已打开「整理」页，正在列合同号「{ctx.get('order_no') or ''}」名下的文件"
                    "（认的是库里的记录，不是某个目录；只在云上的会先取回本机）："
                    "选一份，再在「导出 Excel 的格式」里选出订单 / 合同 / 明细 / 对账单哪一种。")
            self._hint.setText(said)
            return said
        if focus == "readhints":
            self._tabs.setCurrentIndex(1)
            self.refresh_hints()
            if self._db_why:
                # 回给 AI 的话：库没打开时「共 0 条读图认知」是假话（2026-09-15）
                return f"已打开整理页的「读图纠错」，但列不出内容：打不开数据库——{self._db_why}"
            n = self._h_table.rowCount()
            pending = sum(1 for r in getattr(self, "_h_rows", [])
                          if r.get("status") == "pending")
            return (f"已打开整理页的「读图纠错」，共 {n} 条读图认知"
                    + (f"，其中 {pending} 条待确认" if pending else "") + "。")
        self._tabs.setCurrentIndex(0)
        return "已打开「整理」页——手写 / 拍照 / 扫描的料单在这里识别、核对、存为本单料单。"
