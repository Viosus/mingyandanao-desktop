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
  常显的 `_PURPOSE_TEXT` 回答「做订单和合同要哪种格式」，口径照 CLAUDE.md：
  Excel 料单与合同、文字版 PDF 合同在接单页「导入资料」直接入库，不必经过这一页；
  扫描件与图片只能在这里识别，且**恒不自动入库**，必须逐格核对、勾选、走
  「转 Excel 并存为本单料单」。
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
#: 拿得到本体那一刻判一次，结果存在 `self._sniff` 上给中间那棵树用。
_DRAWING_SUFFIXES = (".dxf", ".dwg")

#: 中间那棵「转格式」树：组名 → (内部 key, 界面文字, 说明)。
#: 界面上只出现中文，不放任何图形记号（铁律 5）。**这里只列真的做得出来的**——
#: 2026-09-14 用户要的四组里，凡是本仓没有对应实现的组合一律不摆在这儿充数（铁律 3）。
_CONVERT_GROUPS = (
    ("转 PDF", (
        ("scan_pdf", "料单转 PDF（勾选的行）",
         "把核对勾选过的料单行排版成 PDF，落到导出目录并登记档案"),
    )),
    ("转 Excel", (
        ("scan_xlsx", "料单转 Excel（勾选的行）",
         "把核对勾选过的料单行写成 xlsx，落到导出目录并登记档案"),
        ("save_order", "转 Excel 并存为本单料单（入库并上云）",
         "同上，另外把这份料单入库成当前单的料单并上云，核对页接着就能跑。"
         "要做订单和合同，走的就是这一条"),
        ("drawing_sheets_xlsx", "图纸文字清单（每张小图一行）",
         "把 DWG / DXF 里的文字按「大图里的每一张小图」整理成 Excel：一张小图一行，"
         "带图号/图名/比例/技术要求原文。这一条不经过识别也不猜——小图是图里的图框块或"
         "图纸空间视口，归属是算出来的。尺寸不出（加工图上画的是占位图形），归不上的文字单列"),
        ("any_xlsx", "文件内容整理成 Excel（qwen 整理 + 数字回查）",
         "PDF / Word / txt / 图片 / 扫描件 / DWG 文字：先用代码把文字抽出来（省 token），再让 qwen 整理成"
         "一张表；表里每个数字回原文查一遍，查不到的在「说明」页逐条标出。Excel / CSV 本来就是表，"
         "直接摆、不叫模型。图片没有原文可回查，整张表都要人对着原图核"),
    )),
    ("转 Word", (
        ("scan_docx", "料单转 Word（勾选的行）",
         "把核对勾选过的料单行写成 docx，落到导出目录并登记档案"),
    )),
    ("转 DXF", (
        ("scan_dxf", "编号图 DXF（勾选的行）",
         "按核对过的编号与尺寸画一张标准编号图 DXF"),
        ("underlay_dxf", "图片转描图底 DXF（任何图片 / 扫描件，直接铺底图）",
         "把图铺进 DXF 当参照底图，在 CAD 里照着描。png / jpg / bmp / webp / gif / tif 与扫描件 PDF"
         "（取第一页）都收。图片自动转成准确的 CAD 线条做不到（2026-08-28 实测），描图是最快的路"),
        ("sketch_dxf", "图片自动描线 DXF（参考稿）",
         "把图上的线条自动抽成 DXF 直线段，同一份 DXF 里附原图底图层。收的格式同上一条。"
         "这是参考稿：不定比例、圆弧不抽、会有错线，要在 CAD 里对着底图改"),
        ("pdf_vector_dxf", "PDF 矢量图纸转 DXF",
         "把 CAD 导出的矢量 PDF 图纸原样抽成 DXF。这一条不经过识别——PDF 里存的就是"
         "精确坐标，抽出来是等价变换。不定比例：1 个图形单位 = 1 个 PDF 点，在 CAD 里自己缩放"),
        ("pdf_vector_dxf_scaled", "PDF 矢量图纸转 DXF（按图上的比例）",
         "同上，另外按图签里的比例注记（1:5 这样的）换算成毫米。比例会先回显给你确认，"
         "图上没写或写了两个不一样的，就不给数、退回不定比例那一条"),
    )),
    # 放在最后：树的第一条仍是「料单转 PDF」，拖进一份料单时缺省选中的还是料单那条路
    ("提取文字", (
        ("extract_text", "提取文件里的全部文字（任何格式 → txt）",
         "文字版 PDF / Word / txt / Excel / DWG 直接抽文字层（不花 token）；图片与扫描件由 qwen 视觉"
         "逐字抄录，产物标为识别件、要人对着原图核。产物第一段写明是抽的还是模型抄的"),
    )),
)

#: 从 ScanTable 出发的几条（要先识别 + 逐格核对 + 勾选）
_SCAN_KEYS = ("scan_pdf", "scan_xlsx", "save_order", "scan_docx", "scan_dxf")
#: 直接吃原图的几条（不识别）
_IMAGE_KEYS = ("underlay_dxf", "sketch_dxf")
#: 任何文件都收的两条（qwen 主线：读内容 → qwen 整理 → 数字回查，见 bll/formats/any_export.py）
_ANY_KEYS = ("extract_text", "any_xlsx")
#: 直接吃矢量 PDF 的几条（不识别；判这份 PDF 转不转得了交给 bll，见 _convert_blocked）
_PDF_KEYS = ("pdf_vector_dxf", "pdf_vector_dxf_scaled")
#: 直接吃 DWG/DXF 图纸的几条（不识别；切不切得出小图交给 bll，见 bll/dwg/sheets.py）
_DRAWING_KEYS = ("drawing_sheets_xlsx",)

#: key → 说明（树的 tooltip 底稿）
_CONVERT_TIPS = {k: tip for _g, entries in _CONVERT_GROUPS for k, _l, tip in entries}

#: 常显提示：要拿去做订单和合同，系统需要哪一种格式的文件（2026-09-14 用户第 4 条）。
#: 口径照 CLAUDE.md：能自动读出逐片明细/价表的才算数；扫描件与图片恒不自动入库。
_PURPOSE_TEXT = (
    "这一页能做三类事：提取任何文件里的文字；把 PDF / Word / txt / 图片 / 扫描件的内容整理成 Excel"
    "（qwen 整理，数字回原文核查）；把料单（图片、扫描件、Excel）转成 PDF / Word / DXF 编号图或存为本单料单。"
    "要拿去做订单和合同：系统认的是「能读出逐片明细或价表」的文件——Excel 料单与合同、文字版 PDF 合同"
    "在接单页「导入资料」直接入库；手写、拍照、扫描件识别出来的一律不自动入库，要逐格人工核对、"
    "勾上没问题的行，再用「转 Excel 并存为本单料单」。图片转 CAD 只能出描图底与描线参考稿。"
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
                                                 conn=conn, progress=self._on_progress)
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
                                      **self._kwargs)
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


class _SheetIndexWorker(QThread):
    """把一张图纸切成小图并写出文字清单。不碰任何 Qt 控件（结果经 signal 回主线程）。"""

    done = Signal(str, str)        # (产物路径或空串, 中文说明)

    def __init__(self, path: str, parent=None) -> None:
        super().__init__(parent)
        self._path = path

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
                from bll.dwg.service import _cache_root, convert_dwg_to_dxf
                from bll.dwg.thumbnails import extract_dwg_thumbnail

                try:
                    payload["dxf"] = str(convert_dwg_to_dxf(src))
                except (DwgChannelError, OSError) as exc:
                    thumb = extract_dwg_thumbnail(src, _cache_root() / "thumbs" / f"{src.stem}.png")
                    payload["thumbnail"] = thumb or ""
                    payload["said"] = (f"{exc}　" if str(exc) else "") + (
                        "这张 DWG 没转成 DXF，只能看内嵌缩略图，图层读不出来；配好 CAD 通道再来读。"
                        if thumb else
                        "这张 DWG 没转成 DXF，也没有内嵌缩略图；配好 CAD 通道（设置页）再来读。")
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
    page_title = "格式"

    def _build(self) -> None:
        self._table_data = None          # 当前的 ScanTable
        self._worker: _RecognizeWorker | None = None
        self._drawing_worker: _DrawingWorker | None = None
        self._export_worker: _ExportWorker | None = None
        self._drawing: dict | None = None
        self._source_path = ""
        #: 源文件给人看的名字。云端取回的文件本机叫 <sha256>.xlsx，提示条与核对窗要用库里的原名
        self._source_name = ""
        #: 源文件在 files 表里的 id（从「这一单的文件里选（含云端）」打开的才有；拖进来的本机文件没有）。
        #: 存为本单料单时按它回标 review_status——云端取回的识别件路径是 cache/ 那份，按路径回标必落空
        self._source_file_id: int | None = None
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
        #: 「按图上的比例转 DXF」两步式回显：上一次双击摆出来的比例，再双击一次才用
        self._pending_scale = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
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
        layout.addWidget(self._tabs, stretch=1)
        wire_button_cursors(self)
        self.setAcceptDrops(True)
        self._sync_context()

    # ------------------------------------------------------------ 当前单

    def _sync_context(self) -> None:
        ctx = self.order_context()
        if ctx.get("order_id") is None:
            self._ctx_label.setText("当前单：没有锁定——到接单页检索栏填上合同号（或单据号），"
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
            hint.setText("还没有锁定合同号：先到接单页检索栏填上合同号，这里才知道该看哪个文件夹。")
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
                         "先在接单页把文件拖进去（或点「导入资料」）。")
            return
        from bll.files_open import best_path

        dlg = QDialog(self)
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
        row = rows[lst.currentRow()]
        path, note = best_path(row)
        if not path:
            hint.setText(note or "这份文件已经不在了。")
            return
        if which == "drawing":
            self.load_drawing(path)
        else:
            # 云端取回的文件本机叫哈希名，把库里登记的原名带给框与提示条
            self.open_path(path, name=str(row.get("name") or ""),
                           file_id=int(row["id"]) if row.get("id") is not None else None)

    # ------------------------------------------------------------ 拖放

    # 拖放事件一族（含高亮）在 PageDragFeedback 里
    def on_files_dropped(self, paths: list[str]) -> None:
        self.open_path(paths[0])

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
        return self._accept_source(path, name, file_id)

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
            return (f"{shown} 已收进左边的框，正在读它的图层与文字。"
                    "要出小图清单，中间选「图纸文字清单」再点确认；"
                    "要教系统认图层，去「读图纠错」页签。")
        self._tabs.setCurrentIndex(0)
        kind = self._sniff.kind
        # 只有**真扫描件与图片**才自动去打视觉模型认料单：那才是「拍下来的料单」。
        # 文字版 PDF 的字 0.1 秒就读得出来，送去看图既慢又会认错（2026-09-16 实测）。
        if kind in ("image", "pdf_scan", "pdf_scan_marked"):
            self._recognize_path(path)
            return f"正在识别料单 {shown}（这是{self._sniff.zh}）。"
        if kind in ("sheet", "csv"):
            return self._read_sheet_path(path, shown)
        self._source_path = path
        self._table_data = None
        self._reviewed_for = ""
        self._photo.clear()
        self._grid.setRowCount(0)
        self._show_source(path)
        from bll.formats.content import READABLE_KINDS

        if kind in READABLE_KINDS:
            said = (f"{shown} 是{self._sniff.zh}，已收进左边的框。它的文字读得出来，不用识别——"
                    "中间选「文件内容整理成 Excel」或「提取文字」，点确认就开始。")
            if kind == "pdf_vector":
                said += "要把它转成 CAD，选「PDF 矢量图纸转 DXF」那一条。"
        else:
            said = (f"{shown}：{self._sniff.why or '这种文件这一页还不会读'}"
                    "。认的是 PDF、Word、txt、Excel / CSV、图片、DWG / DXF。")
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
        self._hint = QLabel(
            "把要转的文件拖进左边那个框（或者点一下框，从本单/云端选），"
            "在中间选一种格式，点「确认转换」。转出来的文件出现在右边，可以直接拖出去。")
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)

        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(self._build_source_box(), 4)
        row.addWidget(self._build_convert_box(), 3)
        row.addWidget(self._build_product_box(), 4)
        v.addLayout(row, stretch=1)

        # 「要用于做订单和合同需要哪一种格式」——常显，不随操作变（2026-09-14 用户第 4 条）
        self._purpose = QLabel(_PURPOSE_TEXT)
        self._purpose.setProperty("class", "infoText")
        self._purpose.setWordWrap(True)
        v.addWidget(self._purpose)
        #: 转圈：识别 / 图纸清单跑着的时候在提示条左边转（2026-09-15 用户「加载的时候要有转圈的动画」）
        self._busy = BusyHintRow(self._hint)
        v.addWidget(self._busy)

        # 逐格核对那套（原图 + 表格）挪进一个平时不显示的窗口，见 _ensure_review_dialog。
        # 识别出来的数字**永远要人逐格看过才能落地**，这条没松；松的只是「它是不是一直摆在页面上」。
        self._ensure_review_dialog()
        self._sync_convert_choices()
        return page

    # ---- 左：要转的文件 ----

    def _build_source_box(self) -> QWidget:
        """一个拖放框，一次装一份。

        复用核对页那个 `CheckDropBox`（同一种交互：拖进来、点一下弹菜单），
        但开了 `single=True`——转格式整条链只认一份源文件（`_source_path`），
        框里摆两份却只转一份，是界面说的和实际做的不一样。
        """
        from ui.widgets.check_drop_box import CheckDropBox

        self._src_box = CheckDropBox(
            "要转的文件",
            empty_hint=("把要转格式的文件拖到这里\n"
                        "或者点一下这个框，从本单/云端、电脑上选一份"),
            single=True)
        self._src_box.changed.connect(self._on_source_box_changed)
        self._src_box.clicked.connect(self._show_source_menu)
        return self._src_box

    def _show_source_menu(self) -> None:
        """点左框 → 从哪儿拿文件。**这个菜单进了 `main.py --selftest` 的菜单闸门**：
        Win7 那次就是栽在菜单从没被真正 exec 过（CLAUDE.md Win7 那条）。"""
        from PySide6.QtWidgets import QMenu

        menu = QMenu(self)
        act_order = menu.addAction("从这一单的文件里选（含云端）")
        act_local = menu.addAction("从电脑上选一份")
        menu.addSeparator()
        act_clear = menu.addAction("清空这个框")
        act_clear.setEnabled(bool(self._src_box.paths()))
        if self.order_context().get("order_id") is None:
            act_order.setEnabled(False)
            act_order.setToolTip("还没锁定合同号——到接单页检索栏填上合同号，这里才列得出本单的文件。")
        if not self._exec_dialogs:      # 离屏用例：不真 exec，菜单建出来就算数
            return
        picked = menu.exec(self._src_box.mapToGlobal(self._src_box.rect().center()))
        if picked is act_order:
            self._choose_order_file("any")
        elif picked is act_local:
            path, _ = QFileDialog.getOpenFileName(self, "选一份要转的文件", "", "所有文件 (*)")
            if path:
                self.open_path(path)
        elif picked is act_clear:
            self._src_box.clear_files()

    def _on_source_box_changed(self) -> None:
        """框里的文件变了。`open_path` 自己塞进来的那次不在这里再走一遍（会重复识别）。"""
        if self._filling_box:
            return
        paths = self._src_box.paths()
        if paths:
            self._accept_source(paths[-1])
        else:
            self._source_path = ""
            self._table_data = None
            self._reviewed_for = ""
            self._grid.setRowCount(0)
            self._photo.clear()
            self._sync_convert_choices()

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

        label = QLabel("转成什么格式")
        label.setProperty("class", "infoText")
        bv.addWidget(label)

        # 栏位在按钮**下面**（用户原话：「中间有个确认按钮，下面有栏位选择转化格式」）
        self._fmt_combo = QComboBox()
        for group, entries in _CONVERT_GROUPS:
            for key, text, tip in entries:
                self._fmt_combo.addItem(f"{group} · {text}", key)
                self._fmt_combo.setItemData(self._fmt_combo.count() - 1, tip,
                                            Qt.ItemDataRole.ToolTipRole)
        self._fmt_combo.currentIndexChanged.connect(lambda _i: self._sync_convert_choices())
        bv.addWidget(self._fmt_combo)

        # 2026-09-16 用户：「『转成什么格式』的选择框下面保持干净，不要写任何的备注。
        # 此选择框下面再加一个框，用来选择导出 excel 的格式」。
        # 原先这儿摆着一个 `_fmt_why` 标签，写着这一条的说明 + 转不了的理由；
        # 说明挪进下拉项自己的 tooltip，**理由挪到页面底下那条提示条**——
        # 理由一句都不能少（铁律 6：按钮灰着却不说为什么最糟），只是不摆在这儿。
        label2 = QLabel("导出 Excel 的格式")
        label2.setProperty("class", "infoText")
        bv.addWidget(label2)
        self._layout_combo = QComboBox()
        self._fill_layout_combo()
        self._layout_combo.currentIndexChanged.connect(lambda _i: self._sync_convert_choices())
        bv.addWidget(self._layout_combo)
        bv.addStretch()
        return box

    def _fill_layout_combo(self) -> None:
        """「导出 Excel 的格式」：不指定 + 厂里那几种单据版式（config/formats.yaml 声明，
        列名现读 templates 里那份原版，见 bll/formats/excel_layouts.py）。

        读不出列名的版式**照样摆出来但不给选**，并在名字后面写明为什么——
        悄悄少一项，人只会以为系统没有这个功能（铁律 3/6）。
        """
        from bll.formats.excel_layouts import available

        self._layout_combo.addItem("不指定（qwen 自己看着整理）", "")
        for lay in available():
            if lay.ok:
                self._layout_combo.addItem(lay.title, lay.key)
                self._layout_combo.setItemData(
                    self._layout_combo.count() - 1,
                    "把这种单据的表体列交给 qwen，让它照这几列整理：" + "、".join(lay.columns),
                    Qt.ItemDataRole.ToolTipRole)
            else:
                self._layout_combo.addItem(f"{lay.title}（用不了）", "")
                i = self._layout_combo.count() - 1
                self._layout_combo.setItemData(i, lay.why, Qt.ItemDataRole.ToolTipRole)
                model = self._layout_combo.model()
                item = model.item(i) if hasattr(model, "item") else None
                if item is not None:
                    item.setEnabled(False)

    def _current_layout_key(self) -> str:
        combo = getattr(self, "_layout_combo", None)
        return str(combo.currentData() or "") if combo is not None else ""

    def _current_key(self) -> str:
        data = self._fmt_combo.currentData() if hasattr(self, "_fmt_combo") else None
        return str(data or "")

    # ---- 提示条与转圈：两条后台路（识别 / 转换）共用一条提示条，谁也不许盖掉谁 ----

    def _workers(self) -> list:
        """现在还在跑的后台活。转圈停不停、提示条能不能改，都看它。"""
        return [w for w in (getattr(self, "_worker", None),
                            getattr(self, "_export_worker", None),
                            getattr(self, "_sheet_worker", None)) if w is not None]

    def _sync_busy(self) -> None:
        """还有活在跑就继续转圈。

        2026-09-16 审出来的：原先谁跑完谁就 `set_busy(False)`，于是识别先回来就把圈灭了，
        而「整理成 Excel」还在后台跑一分多钟——页面看着像已经停了。
        """
        self._busy.set_busy(bool(self._workers()))

    def _note_blocked(self, said: str) -> None:
        """写一句「现在转不了」。**后台有活在跑时不写**——那会盖掉进度。"""
        if not self._workers():
            self._hint.setText(said)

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
        """按「框里放了什么、选了哪种格式」刷新两个下拉与确认按钮。

        转不了的理由写进**页面底下那条提示条**，不再摆在下拉框底下
        （2026-09-16 用户「选择框下面保持干净」）。理由一句都没少，只是换了地方——
        按钮灰着却不说为什么，是铁律 6 点名最糟的那种。
        """
        key = self._current_key()
        why = self._convert_blocked(key) if key else "先在下面选一种要转的格式。"
        self._confirm_btn.setEnabled(not why)
        self._confirm_btn.setToolTip(why or _CONVERT_TIPS.get(key, ""))
        # 「导出 Excel 的格式」只对「文件内容整理成 Excel」有用；别的转换项里它不参与，
        # 灰掉免得界面说的和实际做的不一样
        combo = getattr(self, "_layout_combo", None)
        if combo is not None:
            usable = key == "any_xlsx"
            combo.setEnabled(usable)
            combo.setToolTip("这一条用不到导出版式；选「文件内容整理成 Excel」才管用。"
                             if not usable else
                             "选一种厂里单据的版式，就把那套表头交给 qwen，让它照这几列整理。")
        if why and self._source_path:
            # 已经放了文件却转不了：把原因说出来（放文件那一刻的说明别被覆盖掉）
            self._note_blocked(why)

    def _on_confirm(self) -> None:
        """确认转换。识别类的先弹逐格核对窗，核对过才真转。"""
        key = self._current_key()
        why = self._convert_blocked(key)
        if why:
            self._hint.setText(why)
            return
        if key in _SCAN_KEYS and not self._ensure_reviewed():
            return
        handler = {
            "scan_pdf": self._export_pdf,
            "scan_xlsx": self._export_xlsx,
            "scan_docx": self._export_docx,
            "scan_dxf": self._export_dxf,
            "save_order": self._save_to_order,
            "underlay_dxf": self._export_underlay,
            "sketch_dxf": self._export_sketch,
            "pdf_vector_dxf": self._export_pdf_dxf,
            "pdf_vector_dxf_scaled": self._export_pdf_dxf_scaled,
            "drawing_sheets_xlsx": self._export_sheet_index,
            "extract_text": self._export_text,
            "any_xlsx": self._export_any_xlsx,
        }.get(key)
        if handler is not None:
            handler()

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
            return self._review_dlg
        from bll.parsers.scan_table import COLUMNS
        from ui.widgets.image_viewer import ImageViewer
        from ui.widgets.table_menu import install_row_menu

        dlg = QDialog(self)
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

    def _ensure_reviewed(self) -> bool:
        """这份识别件人核对过没有。没核对过就把核对窗弹出来；核对完才返回 True。

        同一份文件核对过一次，接着转第二种格式不再重复弹（`_reviewed_for` 记的就是这个）。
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
                self._hint.setText("取消了，没有转。")
                return False
            self._reviewed_for = self._source_path
        if not any(r.selected for r in table.detail_rows):
            self._hint.setText("一行都没勾上，没有可转的内容——有问题的行改好了才让勾。")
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
        title = QLabel("转出来的文件（可以直接拖出去）")
        title.setProperty("class", "infoText")
        bv.addWidget(title)

        self._products = FileDragTable(0, 3)
        self._products.setHorizontalHeaderLabels(["时间", "格式", "文件名"])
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

        self._product_note = QLabel("这一栏列本次在这一页转出来的文件。还没有转过。")
        self._product_note.setProperty("class", "infoText")
        self._product_note.setWordWrap(True)
        bv.addWidget(self._product_note)
        return box

    def _save_selected_to_order(self) -> str:
        """把右栏选中的文件存进当前单的云文件夹（登记 + 上云，走 stores.register_export）。"""
        paths = self._products.selected_paths()
        if not paths:
            said = "先在右边选中要存的那一份（或几份）。"
            self._hint.setText(said)
            return said
        ctx = self.order_context()
        oid = ctx.get("order_id")
        if oid is None:
            said = ("还没有锁定合同号：先到接单页检索栏填上合同号（或单据号），"
                    "这里才知道该存进哪一单。文件不会替你归到一个编出来的单上。")
            self._hint.setText(said)
            return said
        from bll.store import db, stores

        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库：{exc}"
            self._hint.setText(said)
            return said
        # 每一行按**它自己**的单据类型登记：转换那一刻登的是 converted / drawing_sheets，
        # 这里再登一次若用缺省的 export，就把码改写了——交付阶段数的正是 export，
        # 转一份 PDF 就能把交付判成 done（2026-09-16 审出来的）
        kinds = {str(r.get("src_path")): str(r.get("doc_kind") or "export")
                 for r in self._product_rows}
        ok, failed = 0, []
        try:
            for path in paths:
                if stores.register_export(conn, path, order_id=int(oid),
                                          doc_kind=kinds.get(str(path), "export")) is None:
                    failed.append(Path(path).name)
                else:
                    ok += 1
        finally:
            conn.close()
        said = f"{ok} 份已存进合同号「{ctx.get('order_no') or ''}」名下并上云。"
        if failed:
            said += "没存进去的：" + "、".join(failed) + "（原因见日志）。"
        self._hint.setText(said)
        if ok:
            self.notify_stage_changed()
        return said

    def _recognize_path(self, path: str) -> None:
        if self._worker is not None:
            self._hint.setText("上一张还在识别，等它出来再拖下一张。")
            return
        self._source_path = path
        self._table_data = None
        self._show_source(path)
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
            said = (f"{shown}：{table.note}中间选一种格式、点「确认转换」就直接转"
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

    def _on_recognized(self, table, err: str) -> None:
        # 识别的结果**不许盖掉还在跑的那条转换**（2026-09-16 审出来的：识别先回来
        # 就把提示条改成失败句，而「整理成 Excel」还在后台跑一分多钟）
        busy = self._export_worker is not None

        def say(text: str) -> None:
            if not busy:
                self._hint.setText(text)

        if table is None:
            say(err or "识别失败")
            return
        self._table_data = table
        self._fill_grid()
        if not table.rows:
            say(table.note or "没识别出内容。")
            return
        n_issues = sum(1 for r in table.detail_rows if r.issues)
        say(f"{table.note}　自检发现 {n_issues} 行有问题（已标出、默认不勾选）。"
            "在中间选一种格式、点「确认转换」，会先弹出逐格核对窗——"
            "对着原图核对、把没问题的行勾上，勾完才真转。")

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

    def _convert_blocked(self, key: str) -> str:
        """这一条现在能不能转。能转返回空串，不能转返回中文原因（铁律 6）。

        **一律按内容判，不看后缀**（2026-09-16 用户「不要让后缀影响功能」）：
        判据是 `self._sniff`（放文件那一刻就判好了，PDF 走 pdfium 0.01~0.06 秒）。
        在此之前这里逐条比后缀，于是一份没有后缀、或后缀写错的文件，明明读得出来也被拦住。
        """
        src = self._source_path
        name = (self._source_name or Path(src).name) if src else ""
        got = self._sniff_of(src)
        kind = got.kind if got is not None else ""
        zh = got.zh if got is not None else ""
        if key in _PDF_KEYS:
            # 这一条的可用性不能只看后缀：图纸 PDF 与合同 PDF 后缀一样，扫描件也一样。
            # 判据在 bll（数页面对象，真实 11.5MB 图纸 0.12 秒），转不了时它给的就是人话。
            if not src:
                return "先选一份文件——这两条要的是 CAD 导出的矢量 PDF 图纸。"
            if not got.is_pdf:
                return f"「{name}」是{zh}，不是 PDF。这两条只认 CAD 导出的矢量 PDF 图纸。"
            from bll.formats.exporters import can_convert_pdf

            ok, why = can_convert_pdf(src)
            return "" if ok else why
        if key in _DRAWING_KEYS:
            if not src:
                return "先选一份文件——这一条要的是 DWG 或 DXF 图纸。"
            if kind != "drawing":
                return f"「{name}」是{zh}，不是 CAD 图纸。这一条只认 DWG / DXF。"
            return ""
        if key in _IMAGE_KEYS:
            if not src:
                return "先选一份文件——这两条要的是一张图片或扫描件 PDF。"
            if not got.is_image_like:
                return (f"「{name}」是{zh}，不是图。描图底与自动描线要的是一张图片，"
                        "或者一份扫描件 PDF（取第一页）。")
            return ""
        if key in _ANY_KEYS:
            from bll.formats.content import READABLE_KINDS

            if not src:
                return "左边那个框里还没有文件——拖一份进去，或者点一下框从本单/云端选。"
            if kind not in READABLE_KINDS:
                return (f"「{name}」这种文件还不会读。认的是 PDF、Word（.docx）、txt、Excel / CSV、"
                        "图片、DWG / DXF。")
            if self._export_worker is not None:
                return "上一份还在转，等它出来。"
            return ""
        if not src:
            return "左边那个框里还没有文件——拖一份进去，或者点一下框从本单/云端选。"
        if kind not in ("image", "pdf_scan", "pdf_scan_marked", "sheet", "csv"):
            return (f"「{name}」是{zh}，走不了料单这几条——它们都是从料单表出发的，"
                    "只认图片、扫描件与 Excel 料单。别的文件用「文件内容整理成 Excel」"
                    "或「提取文字」。")
        if self._worker is not None:
            return "还在识别，等它出来。"
        if self._table_data is None or not self._table_data.rows:
            # Excel 读不出明细时 `_read_sheet_path` 也会把空表挂上来（note 里说了为什么）——空表不算读出
            return f"「{name}」还没读出料单表。"
        # **「先勾上无误的行」那道闸门没有取消，是挪进了核对窗**（_ensure_reviewed）：
        # 2026-09-15 重做之后核对表不再常摆在页面上，人没地方勾；在这里拦就成了
        # 「按钮灰着、而让人去勾的那张表根本不在眼前」。点确认 → 弹核对窗 → 勾完才真转。
        return ""

    # ---- 三栏的交互：选文件 / 双击转 / 产物清单 ----

    def _show_source(self, path: str) -> None:
        """换了源文件：刷新中间那两格（按钮能不能点、为什么不能）。

        文件名由左边那个框自己显示（`CheckDropBox` 列的就是框里装着什么），
        这里不再另摆一个标签——两处显示同一件事，迟早有一处忘了更新。
        """
        self._sync_convert_choices()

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
        # 两步式回显：第一次双击只把比例摆出来，再双击一次才真转。
        # 为什么不用 QMessageBox：2026-09-14 实测 `QMessageBox.exec()` 在 PySide2 + offscreen
        # 上必段错误（三种关法都炸，拿现成的 orders_activity._confirm 直接调也炸），
        # 于是 Win7 那一关根本验不到它——本仓所有 QMessageBox 确认框在那一关上都没真 exec 过
        # （详见 tools/win7_dialog_sweep.py 里记的覆盖缺口）。比例错了玻璃就切错，
        # 这一格恰恰最不该靠「没验过的模态」把关，所以改成不走模态的两步式。
        if self._pending_scale != found.mm_per_pt:
            self._pending_scale = found.mm_per_pt
            self._hint.setText(found.say + " 确认无误就再双击一次这一条，按它出图。")
            return
        self._pending_scale = None
        self._export_pdf_dxf(mm_per_pt=found.mm_per_pt)

    def _export_sheet_index(self) -> None:
        """图纸 → 「每张小图一行」的文字清单 xlsx。

        **走后台线程**：真实 20MB 编号图光 ezdxf.readfile 就要 14 秒，在 UI 线程上跑
        就是用户报过的那个「点了没反应」（CLAUDE.md Win7 那条：Qt 槽里卡住/抛异常，
        表现完全一样）。同一时刻只许跑一个，第二次点就如实说还在跑。
        """
        src = self._source_path
        if not src:
            return
        if self._sheet_worker is not None:
            self._hint.setText("上一份清单还在整理，等它出来再点。")
            return
        self._hint.setText("正在按小图整理图纸文字……大图要十几秒。")
        self._busy.set_busy(True)
        self._sheet_worker = _SheetIndexWorker(src, self)
        self._sheet_worker.done.connect(self._on_sheet_index_done)
        # 线程整个没了也要停圈：done 目前必发（run 里 try/finally 包着），
        # 但转圈不该指望别人的 run 写得对——停两次是无害的。
        self._sheet_worker.finished.connect(self._clear_sheet_worker)
        self._sheet_worker.start()

    def _clear_sheet_worker(self) -> None:
        self._sheet_worker = None
        self._sync_busy()

    def _on_sheet_index_done(self, path: str, said: str) -> None:
        self._sheet_worker = None
        self._sync_busy()
        self._hint.setText(said)
        self._add_product(path, "Excel（图纸文字清单）", doc_kind="drawing_sheets")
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
        self._product_note.setText(
            f"这一栏列本次在这一页转出来的文件，共 {self._products.rowCount()} 份。"
            "双击打开；按住一行可以直接拖到资源管理器或聊天窗口；"
            "选中后点「存进本单」会登记进这一单并上云。")

    def _open_product(self, item) -> None:
        path = self._products.path_of(item.row())
        if not path:
            return
        from bll.files_open import open_file

        _ok, said = open_file(str(path))
        self._hint.setText(said)

    # ---- 主出口：存为本单料单（bll/formats/to_order） ----

    def _save_to_order(self) -> str:
        from bll.formats.to_order import save_scan_as_order_material
        from bll.store import db

        if self._table_data is None:
            return ""
        ctx = self.order_context()
        oid = ctx.get("order_id")
        if oid is None:
            said = ("还没有锁定合同号：先到接单页检索栏填上合同号（或单据号），再回来点「存为本单料单」。"
                    "料单必须有归属，这里不会替你编一个合同号。")
            self._hint.setText(said)
            return said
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

        self._run_export(export_text_file, "文字（txt）")

    def _export_any_xlsx(self) -> None:
        from bll.formats.any_export import export_content_xlsx

        key = self._current_layout_key()
        title = self._layout_combo.currentText() if key else ""
        self._run_export(export_content_xlsx,
                         f"Excel（qwen 整理·{title}）" if key else "Excel（qwen 整理）",
                         layout_key=key)

    def _run_export(self, fn, fmt: str, **kwargs) -> None:
        src = self._source_path
        if not src:
            return
        if self._export_worker is not None:
            self._hint.setText("上一份还在转，等它出来。")
            return
        self._hint.setText("正在读文件内容……文字版几秒钟；要叫 qwen 的（图片、扫描件、整理成表）"
                           "要几十秒到一两分钟，进度写在这里。")
        self._export_worker = _ExportWorker(fn, src, self, **kwargs)
        self._sync_busy()
        self._export_worker.progress.connect(self._hint.setText)
        self._export_worker.done.connect(lambda path, said, f=fmt: self._on_export_done(path, said, f))
        self._export_worker.finished.connect(self._clear_export_worker)
        self._export_worker.start()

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
        split.setChildrenCollapsible(False)
        # 左：图（2026-09-08 用户「根本看不到图」）
        self._view = DxfView()
        self._view.setToolTip("滚轮缩放，按住拖动；右边点一层，这一层就亮、其余压暗")
        split.addWidget(self._view)

        right = QSplitter(Qt.Orientation.Vertical)
        right.setChildrenCollapsible(False)
        # 右上：本图的图层清单（点亮 / 显示 / 填含义）
        top = QWidget()
        tv = QVBoxLayout(top)
        tv.setContentsMargins(0, 0, 0, 0)
        tv.setSpacing(4)
        self._layer_note = QLabel("本图图层：先打开一张图纸。")
        self._layer_note.setProperty("class", "infoText")
        self._layer_note.setWordWrap(True)
        tv.addWidget(self._layer_note)
        self._layer_table = QTableWidget(0, len(_LAYER_COLS))
        self._layer_table.setHorizontalHeaderLabels(_LAYER_COLS)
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
        dict_note = QLabel("读图词典（所有图纸共用；含义双击填，「确认选中」后才用于读图）")
        dict_note.setProperty("class", "infoText")
        bv.addWidget(dict_note)
        self._h_table = QTableWidget(0, 6)
        self._h_table.setHorizontalHeaderLabels(
            ("编号", "类型", "模式", "含义（双击填写）", "状态", "出现次数"))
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
            self, "选择图纸", "", "图纸 (*.dxf *.dwg);;所有文件 (*)")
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
        self._layer_note.setText(
            f"本图图层（{src}）：共 {len(rows)} 个，已确认含义 {n_conf} 个、待确认 {n_pend} 个、"
            f"没教过 {n_new} 个。点一行 = 图上只亮这一层；「含义」列双击填写。")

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

    def apply_params(self, params: dict) -> str:
        """`drawing_no` 是 2026-09-14 加的：核对页双击一条图纸类发现跳过来，
        打开这张图并把视野挪到那个图号上（定位不到就如实说，不假装）。"""
        focus = str(params.get("focus") or "").strip()
        path = str(params.get("path") or "").strip()
        drawing_no = str(params.get("drawing_no") or "").strip()
        if path:
            # 读图跑在 QThread 里，`open_path` 返回时图还没画出来——**定位要等读完**，
            # 当场调 center_on_text 必然落空（2026-09-14 踩到）
            if drawing_no and Path(path).suffix.lower() in _DRAWING_SUFFIXES:
                self._pending_drawing_no = drawing_no
            return self.open_path(path)
        if focus == "readhints":
            self._tabs.setCurrentIndex(1)
            self.refresh_hints()
            if self._db_why:
                # 回给 AI 的话：库没打开时「共 0 条读图认知」是假话（2026-09-15）
                return f"已打开格式页的「读图纠错」，但列不出内容：打不开数据库——{self._db_why}"
            n = self._h_table.rowCount()
            pending = sum(1 for r in getattr(self, "_h_rows", [])
                          if r.get("status") == "pending")
            return (f"已打开格式页的「读图纠错」，共 {n} 条读图认知"
                    + (f"，其中 {pending} 条待确认" if pending else "") + "。")
        self._tabs.setCurrentIndex(0)
        return "已打开「格式」页——手写 / 拍照 / 扫描的料单在这里识别、核对、存为本单料单。"
