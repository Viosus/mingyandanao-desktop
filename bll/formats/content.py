"""读内容：任意一份文件 → 「文字 + 已结构化的表 + 要给视觉模型看的图」（格式页 qwen 主线的第一层）。

定位（2026-09-16 用户：「格式功能需要可以提取所有文件格式里面的文字信息、可以把所有格式的图片
转化成 CAD、可以把 pdf、txt、word、图片内容转化成 excel 格式」；同日补充「必须是 AI（qwen）的
工作为主线，其他模块都是辅助——用于减少 token 消耗，或者用计算防幻觉」；
再补「不要让后缀影响功能，就算我没放『料单』的后缀，也要可以正常转格式」）。

这一层是**省 token 的那种辅助**：凡是文件里本来就有电子文字的（文字版 PDF、Word、txt、
Excel、DWG/DXF），用代码把文字抽出来，只把文字发给模型；只有图片与扫描页才把图交给视觉模型。
它不做任何「理解」——不猜这是什么单据、不改一个字，理解是下一层（`ai_convert`）qwen 的活。

口径（前三条是 2026-09-16 那轮排查逐条实跑修出来的，别退回去）：
- **认文件一律走 `bll/formats/sniff.sniff`，不看后缀**（用户第三条）。
- **PDF 逐页决定，不由第 1 页替整份定性**。原先 `classify_pdf(p)` 只判第 1 页：首页是封面或
  扫描页，整份文字版就被丢给视觉模型；反过来首页有文字、后面几页是扫描图，那几页**一张都不发**
  而 note 还写「N 页都读了」。现在先把每页文字层抽一遍，有字的页走文字、没字的页渲染成图，
  两种页并进同一份 Content，并在 note 里点名哪几页是抽的、哪几页没有文字层、哪几页没处理。
- **文字版 PDF 要带版面**：只抽纯文字层会把**表格的行边界拼没**（真实合同上实测：右边那格的
  下一个「产品名称：」组头被拼到上一条明细的行尾，读的人与模型都会算在上一行头上）。
  所以 `pdf_text` 的页再用 pdfplumber 划一遍表，结果进 `grids`，并以对齐好的行摆进 `text`。
  **只对 `pdf_text` 做**——`pdf_vector`（矢量图纸）上 pdfplumber 有 89 秒的记录（CLAUDE.md）。
- 读不出就说人话，不抛（铁律 6）：`Content.ok=False` + `note` 写清为什么。
- **上限全在 `config/formats.yaml`**（铁律 4）。截了就 `truncated=True`，产物里要写明截到哪儿。
- 中文路径一律字节读（铁律 7）；txt 先按 utf-8-sig 解，解不了退 gbk。
- 纯 bll、零 Qt、零模型调用（模型在 ai_convert 里）。

2026-10-05「临时信息」（用户：「整理功能里面的文件筐里面需要有一个小文本框可以写一些临时得到的信息，
而不是非得写进文件再上传文件」；拍板：当成多一份来源，只有这段字也能转，不存库、不上传）：
`read_contents(paths, notes=…)` 把整理页那个小文本框里的字当成**排在最后的一份**并进来——
标题行同别的份一样写「【第 N 份 / 共 M 份：临时信息】」，模型看得见、数字回查（`check_numbers` /
`form_check`）把它当原文的一部分；只有这段字、一份文件都没有时，交回的就是它自己那一份
（`notes_content`）。几份加起来超上限时**先给临时信息留够位置**：截的是文件那一段的尾巴，
不是人手写的那几句。`notes` 不给或全是空白 = 老行为，一个字节不变。
有临时信息时哪怕只有一份文件也走「几份并起来」那条。
**例外是「一份整页扫描的 PDF + 临时信息」**（2026-10-05 复核改）：第一版在这儿也关掉了整份直发，
改成逐页渲染成图——于是多写一句临时信息，原件反而读得更少（渲染只到 `pdf.max_scan_pages`，缺省 5 页；
直发最多 256 页）也更不准（直发读对合同号、渲染那条把年份抄错一年，2026-09-16 实测）。
现在这一种保留直发：`raw_pdf` 照挂，正文只放临时信息那一段，下游的 `ai_convert.transcribe_first`
先让 qwen 整份读这份 PDF 抄成字、接在临时信息**前面**，之后与别的并法一样按字整理。
几份文件一起时直发仍然关着（直发一次只挂得上一份，第 3 条口径不动）。
临时信息本身很长时**最多占上限的一半**，另一半留给文件——不然文件一个字都进不来，
而说明只写「超出上限的那部分没有进来」（复核实测的假话）。

2026-10-05 用户拍板：临时信息与原件冲突时**以临时信息为准**，结果里说清哪几格按它填的。提示词那一半在
`ai_form` / `ai_convert` / `custom_form`；「哪几格按它填的」由这里的 `notes_filled_line` 确定性地判
（填进去的值在临时信息里有、在文件那几份里没有才算；日期多比一层（月, 日）），**不问模型**（铁律 1）。
`split_notes` 把正文拆回文件与临时信息两半，`notes_beside_files` 判「旁边有没有文件的字」
——只有临时信息时没有谁跟它冲突，提示词不多那一句、结果也不数。

2026-10-11 铁律 12：给人看的 flags 只说事实——矢量图纸那句不再指去一条界面上已经没有的选项（「PDF 矢量图纸转 DXF」），
划表那句改说「整理按的是这几张」；交给模型的那段正文里「以这一份为准」照旧。

2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒（铁律 12 延伸）——note / flags / method 里「交给视觉模型认」
「整份交给 qwen 自己认」「要人核对」这几半句删了，只留读出了什么、哪几页没有文字层这类事实。

2026-10-25 老格式（用户：「解决 AI 对话界面读不了各种老格式的文件的问题，特别是 doc 和一些老 excel 文件」）：
`READABLE_KINDS` 多四档——`doc`（老版 Word 二进制，`bll/parsers/doc_io`，段落与表格；WPS 另存的 .wps 多半也是它）、
`rtf`（`bll/parsers/rtf_io`，纯文字）、`xls_html`（网页表格改名的假 Excel）与 `xml_sheet`（Excel 2003 XML 表格）
——后两种走 `_read_sheet` 同一条路（`table_read` 认 "html" / "xmlss"），逐格读、不叫模型。
原先 .doc 一律回「读不了：另存为 .docx」，假 Excel 回「这种文件还不会读」。加了打开密码的 xls 现在说是加了密
（`_sheet_why`），不再说「可能是空的」。

2026-11-09 武清（用户：员工那张尺寸表打成 PDF 放进核对框，一张图纸都核对不上）：
- **打印出来的逐片明细表照文字版读**：表格线把路径分段推过了「图纸」那道线，判档说它是矢量图纸，原先于是不划表、
  还挂一句「图上散着的标注，本来就不是一张表」。`read_content` 认出它其实是一张表（`registry._pdf_page_one_is_a_piece_list`，
  只用 pdfium，判据同导入与核对框的 `legacy_kind`）就照文字版读；写着任务单 / 合同抬头的那种照旧（别为它们多划几十页表）。
  判档 `classify_pdf` 一点没动，格式页转 CAD 照旧。
- **划表看裁剪框**（`_page_tables`）：一格装不下的字照样写进内容流、只给冒出格子的那几个字套一个就是那一格的裁剪框，
  pdfplumber 不看裁剪框、按字的中心分格，于是配置开头的「1」掉了、结尾的「)」跑进隔壁编号那一格。有字压着格子线的表
  问 pdfium 每个字的裁剪框，裁剪框正好是一格的字归那一格；别的表照旧由 pdfplumber 自己划，一个字都不变。

2026-11-18 压缩包（用户：「现在需要可以在所有功能里面读压缩包」）：`read_contents` 先把压缩包换成里面的文件
（`bll/archive.expand_paths`），再照几份文件那条路读；`read_content` 碰到压缩包交给 `read_contents`。
见 `_read_archive` 上面那一段。
"""

from __future__ import annotations

import io
import sys
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from bll.config import load_formats_config
from bll.formats.sniff import KIND_ZH, Sniff, sheet_format, sniff

#: 整份 PDF 一次最多直发多少页。**平台的硬上限**，不是我们定的：2026-09-16 实测
#: 380 页那份直接 HTTP 400「Too many PDF pages ... cannot exceed the maximum number of
#: images allowed (256)」。页数是硬墙，token 不是（输入实测收下过 90 万 token）。
#: 2026-10-22 再测：有文字层的 380 页、扫描件 257 页都照收了，这道墙今天不在；照文档写的 256 守着，
#: 配置写得再大也不超过 `bll/model_limits.py` 的 `pdf_pages`。真正先撞上的是单个 data URI 的 20 MiB（原件约 15.7 MB，
#: `_fits_direct`）与出第一个字的等待（每页约 0.6 秒，`model_limits.read_timeout` 按页放宽）。
#: 要调小走 `config/formats.yaml` 的 `pdf.max_direct_pages`（铁律 4）。
PDF_DIRECT_MAX_PAGES = 256

#: 整页被一张图盖住时，页上的文字层少于这么多字就当它是扫描 App 的水印，不当文字层用
#: （扫描全能王「扫描全能王 创建」8 字、CamScanner「Scanned by CamScanner」21 字，
#: 加上页码日期也就几十字；一页真正的正文 OCR 不可能只有这么点）。见
#: `_watermark_only_pages`。要调走 `config/formats.yaml` 的 `pdf.scan_watermark_chars`。
PDF_WATERMARK_CHARS = 40

#: 页上的字少到只可能是水印（上面那个数以内）时，**这一页有一张图盖住这么多面积就按扫描页读**（2026-11-08）。
#: 原先借判档那道 0.8（「整页是图」），锦绣前程桶里 FAB 那份第 2 页的孔位图只盖住 61%、页上只有「扫描全能王 创建」
#: 8 个字，于是当成了「抽到文字层」的页，孔位图一个字没读。字多的页不受它影响。要调走 `pdf.scan_watermark_cover`
PDF_WATERMARK_COVER = 0.3

#: Word 里贴的图（2026-11-08）：一份最多交几张、一张至少多少像素才交（小于它的多半是 logo、图标，不交）。
#: 要调走 `config/formats.yaml` 的 `word.max_images` / `word.min_image_pixels`
WORD_MAX_IMAGES = 20
WORD_MIN_IMAGE_PIXELS = 20000

#: 这一页认得的档（`sniff` 的 kind）。认不出的也收下，由 note 说清为什么转不了。
READABLE_KINDS = frozenset({
    "image", "pdf_text", "pdf_vector", "pdf_scan", "pdf_scan_marked",
    "sheet", "csv", "docx", "drawing", "text",
    "doc", "rtf", "xls_html", "xml_sheet",          # 2026-10-25 老格式
    "archive",                                       # 2026-11-18 压缩包：读成里面那几份（`_read_archive`）
    "pptx",                                          # 2026-12-02 PowerPoint（`bll/parsers/pptx_io`）
})

#: 整理页「要转的文件」框里那个小文本框的名字（2026-10-05）。并进内容时它就叫这个——标题行、
#: 产物「来源」那一行、只有它时产物的文件名都用这个词。**整理页那边各写一份**（页面不在模块级 import bll），
#: 用例钉死两边相等（同 `_CUSTOM_LAYOUT` 那条）。
NOTES_NAME = "临时信息"
#: 临时信息那一份的读法（`Content.method`）。`Content.zh` 认它：产物上写「这份文件是：手写的临时信息」，
#: 不说成「文本」——那会让人以为是哪份文本文件
NOTES_METHOD = "整理页上手写的临时信息"


@dataclass
class Content:
    """一份文件读出来的内容。

    `text` 给模型看（或直接当产物）；`grids` 是不用模型也已经是表的东西
    （Excel / CSV / Word 里的表格 / PDF 上划出来的表）；`images` 是要交给视觉模型的图。
    """

    path: str = ""
    kind: str = "unknown"              # sniff 的 kind
    fmt: str = ""                      # 读法：txt / sheet / docx / pdf_text / pdf_scan / pdf_mixed / image / drawing
    text: str = ""
    grids: list[tuple[str, list[list[str]]]] = field(default_factory=list)
    images: list[bytes] = field(default_factory=list)
    pages: int = 0
    ok: bool = False
    truncated: bool = False
    note: str = ""
    #: 怎么读出来的（产物说明里要写：读者得知道这是文字层抽的还是模型认的）
    method: str = ""
    #: 逐页/逐项的如实交代，每条一句人话（产物「说明」页与提示条都用它）
    flags: list[str] = field(default_factory=list)
    #: 没有文字层、但可以**整份交给模型自己 OCR** 的 PDF：(文件名, 字节)。
    #: 2026-09-16 实测：同一份扫描合同，整份直发读对了合同号，而我们渲染成图 + 视觉模型
    #: 那条把年份抄错了一年。平台一次最多 256 页，超了才回落到逐页渲染。
    raw_pdf: tuple[str, bytes] | None = None
    #: 几份并成一份时，**每一份各自的 Content**（只有读出内容的那几份），按放进来的顺序。
    #: 2026-09-23 图纸要单独过一层 prompt：下游得分得出哪几份是图纸、哪几份是料单，
    #: 光看拼好的正文分不出（`bll/formats/drawing_brief.split_parts`）。单份内容这里是空的。
    parts: list = field(default_factory=list)
    #: 图纸上程序按几何数出来的孔、门夹、外形（`bll.dwg.features.FeatureIndex`，2026-10-20 电动门）：
    #: 转合同时按编号并进逐片行、生成附加计费行（`ai_form._apply_drawing_features`）。不是图纸是 None。
    features: object = None
    #: 图纸上每张图里粘附框画在哪几条边（`bll.dwg.frame_strips.FrameStrips`，2026-11-03）：转合同时按料单那一行点名的图
    #: 算副框米数（`frame_text.drawing_edges`）。不是图纸、一张都没认出是 None
    frame_strips: object = None
    #: 扫描 PDF 大到整份直发不了、页数又多过这一次渲染的上限（2026-11-08）：(文件名, 字节)。抄字那一步先把整份交给
    #: 文档解析服务（`bll/formats/parsex.py`）读，读不成才用 `images` 里渲好的那几页。不是这种情形是 None
    remote_pdf: tuple[str, bytes] | None = None
    #: 字画成了线条、按图读的那几页（`pdf_classify.outlined_text`，2026-11-08）
    outlined: list = field(default_factory=list)
    #: 记下了 `remote_pdf` 时，`flags` 里「后面几页没有进来」那几句的原文（2026-11-08）。那几句**照样写进 flags**——
    #: 几份并在一起转时 `remote_pdf` 不跟着并过去（`read_contents`），那时它们就是实话；只有抄字那一步把整份交给
    #: 文档解析服务读成了，才按原文从 flags 里拿掉（`ai_convert.extract_text` / `transcribe_first`）
    remote_cut: list = field(default_factory=list)

    @property
    def zh(self) -> str:
        if self.kind == "text" and self.method == NOTES_METHOD:
            return "手写的临时信息"
        return KIND_ZH.get(self.kind, self.kind)

    @property
    def is_visual(self) -> bool:
        """内容要靠视觉模型认（没有可用的电子文字）。"""
        return bool(self.images) and not self.text.strip()

    @property
    def has_visual_pages(self) -> bool:
        """有一部分内容只能靠视觉模型认（混页 PDF）。"""
        return bool(self.images)


def _cfg() -> dict:
    return load_formats_config() or {}


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "gbk"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _clip_text(text: str, cfg: dict) -> tuple[str, bool]:
    limit = int((cfg.get("text") or {}).get("max_chars", 60000))
    if len(text) <= limit:
        return text, False
    return text[:limit], True


def read_content(path: str | Path, *, known: Sniff | None = None,
                 allow_direct: bool = True, automatic: bool = False,
                 drawing_dims: bool = False, should_stop=None) -> Content:
    """读一份文件。永不抛；读不出在 note 里说清。

    `known`：调用方（格式页）已经判过档就传进来，省一次判档。
    `allow_direct=False`：**不许走「整份 PDF 直发给模型」那条**。几份文件一起转的时候
    要这么传——直发是一次只挂得上一份的，若一份扫描件走了直发，它的内容就既不在
    `text` 里也不在 `images` 里，几份并起来时那一份等于凭空消失（而且不会报错）。
    关掉之后它回落到现成的「扫描页渲染成图」那条路，图能并、也说得清。
    `automatic=True`：这是「自动」那条路（收件箱读订单文件夹，2026-10-04 用户拍板设上限）——
    要解析的 DXF（DWG 就是转出来的那份）超过 `check_rules.yaml` 的 `auto_read.max_dxf_mb`（缺省 80）
    不解析，说一句。PDF 这里本来就只抽前 `pdf.max_text_pages` 页（缺省 60），不另设。人自己点的转换不传。
    `drawing_dims=True`：矢量图纸 PDF 上线条描出来的尺寸数字交给视觉模型认（`bll/dwg/pdf_figures`，2026-10-28
    比对组组9）——要花一次模型，只有整理页转换与明言AI 读文件传；不传时轮廓、异形、编号块数照样由程序读（零模型），
    高宽只在标注本来就是文字时才有。`should_stop`：认数字那一步能停。
    """
    p = Path(str(path))
    got = known if known is not None and known.path == str(p) else sniff(p)
    if got.kind == "pdf_vector" and _printed_piece_list(p):
        # 一张从 Excel 打成的逐片明细表（2026-11-09 武清：员工尺寸表 1625 段表格线过了「图纸」那道线）：照文字版读——
        # 按版面划表、不挂「图上散着的标注」那一句、不按轮廓在表格线里找玻璃。判据只此一份（`registry` 那一句，
        # 导入、核对框、收件箱的 `legacy_kind` 用的也是它）；只认这一种，写着任务单 / 合同抬头的照旧（别为它们多划几十页表）
        from dataclasses import replace

        got = replace(got, kind="pdf_text")
    if got.kind == "archive":
        return _read_archive(p, allow_direct=allow_direct, automatic=automatic, drawing_dims=drawing_dims,
                             should_stop=should_stop)
    out = Content(path=str(p), kind=got.kind)
    if got.kind not in READABLE_KINDS:
        out.note = got.why or f"「{p.name}」这种文件这一页还不会读。"
        return out
    cfg = _cfg()
    try:
        if got.kind == "text":
            _read_text(p, out, cfg)
        elif got.kind in ("sheet", "csv", "xls_html", "xml_sheet"):
            _read_sheet(p, out, cfg, got)
        elif got.kind == "docx":
            _read_docx(p, out, cfg)
        elif got.kind == "doc":
            _read_doc(p, out, cfg)
        elif got.kind == "pptx":
            _read_pptx(p, out, cfg)
        elif got.kind == "rtf":
            _read_rtf(p, out, cfg)
        elif got.kind.startswith("pdf_"):
            _read_pdf(p, out, cfg, got, allow_direct=allow_direct)
            if got.kind == "pdf_vector" and 1 not in out.outlined:
                # 首页的字画成了线条的不是图纸（2026-11-08，`registry.legacy_kind` 同一条判据），不按轮廓找玻璃
                _read_pdf_figures(p, out, cfg, drawing_dims=drawing_dims, should_stop=should_stop)
        elif got.kind == "image":
            _read_image(p, out, cfg)
        elif got.kind == "drawing":
            # drawing_dims 那一路（整理页转换、明言AI 读文件）认不出的 DWG 也让模型读这张图的约定（2026-11-28 第四步）
            _read_drawing(p, out, cfg, automatic=automatic, learn=drawing_dims and not automatic,
                          should_stop=should_stop)
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
        print(f"[content] 读不了 {p}: {exc!r}", file=sys.stderr, flush=True)
        out.ok = False
        out.note = out.note or f"这份文件打不开或读不了（可能损坏或加了密）：{p.name}"
    return out


# ---------------------------------------------------------------- 压缩包（2026-11-18）
#
# 用户「现在需要可以在所有功能里面读压缩包」。压缩包本身不是一份单据：`read_contents` 先把它换成里面的文件
# （`bll/archive.expand_paths`：解到缓存、包里套的接着解，最多 `archive.max_depth` 层），再照几份文件那条路读——
# 每一份照样标出处、读不出的照样点名。只有一份时退回单份那条路（扫描件照样整份直发）。
# 「解开了几份、哪几份没解」那一句排在 `flags` 第一条（结果，不是 AI 的工作状况）。
# 解出来的文件里又冒出压缩包（层数超过上限的那几层）不再解：`_NEST` 记着这一趟是不是已经在一个压缩包里面了。

_NEST = threading.local()


def _nest_depth() -> int:
    return int(getattr(_NEST, "depth", 0) or 0)


@contextmanager
def _inside_archive():
    _NEST.depth = _nest_depth() + 1
    try:
        yield
    finally:
        _NEST.depth = _nest_depth() - 1


def _read_archive(p: Path, *, allow_direct: bool = True, automatic: bool = False,
                  drawing_dims: bool = False, should_stop=None) -> Content:
    """一个压缩包读成里面那几份文件的内容。"""
    if _nest_depth() > 0:
        out = Content(path=str(p), kind="archive")
        out.note = f"「{p.name}」是包里套的压缩包，层数太多，没再解。"
        return out
    return read_contents([p], automatic=automatic, drawing_dims=drawing_dims, should_stop=should_stop,
                         allow_direct=allow_direct)


def _printed_piece_list(p: Path) -> bool:
    """判档说是矢量图纸、其实是一张打印出来的逐片明细表（`registry._pdf_page_one_is_a_piece_list`，只用 pdfium）。
    判不出就当不是（照图纸读，老行为）。"""
    try:
        from bll.parsers.registry import _pdf_page_one_is_a_piece_list  # noqa: PLC2701 - 同仓，判据只此一份

        return bool(_pdf_page_one_is_a_piece_list(p))
    except Exception as exc:  # noqa: BLE001 - 判不出照图纸读
        print(f"[content] 判 {p.name} 是不是明细表没成: {exc!r}", file=sys.stderr, flush=True)
        return False


# ---------------------------------------------------------------- 各格式

def notes_content(notes) -> Content:
    """整理页上手写的那段「临时信息」读成一份内容（2026-10-05）。全是空白时 `ok=False`。

    它本来就是字：kind 记 `text`、读法 `txt`，不经过任何解析；路径写成 `NOTES_NAME`（不是一个
    真文件——下游按读法挑文件的地方（`sheet_facts`）只认 sheet / pdf_text，碰不到它；
    几份并起来时图纸那一层（`drawing_brief.prepare_mixed`）拿路径当标题，于是写的就是「临时信息」）。
    """
    text = str(notes or "").strip()
    out = Content(path=NOTES_NAME, kind="text", fmt="txt", method=NOTES_METHOD)
    if not text:
        out.note = f"{NOTES_NAME}是空的。"
        return out
    out.text, out.truncated = _clip_text(text, _cfg())
    out.ok = True
    out.note = (f"{NOTES_NAME} {len(text)} 字"
                + ("（超过上限，只取前面一段）" if out.truncated else ""))
    return out


def read_contents(paths, *, known: Sniff | None = None, automatic: bool = False,
                  notes: str | None = None, drawing_dims: bool = False, should_stop=None,
                  allow_direct: bool = True, names: dict | None = None) -> Content:
    """几份文件读成**一份**内容（2026-09-18 用户「那就改成接受多份转」）。

    合并的口径，四条：
    1. **每一份都标明出处**：正文里每份前面加一行「第 N 份 / 共 M 份：文件名」，
       表名也贴上文件名。产物里要分得出哪一段来自哪份单据——几份并成一张对账单时，
       人回头核对靠的就是这个。
    2. **读不出来的那几份要点名**，不是少读一份就算了。几份一起转最容易出的事故就是
       「少了一份而没人发现」（同本仓反复记的那类假成功）。全部读不出才 `ok=False`。
    3. **扫描件不走整份直发**（`allow_direct=False`）：直发一次只挂得上一份，走了直发
       的那一份内容既不在 `text` 里也不在 `images` 里，几份并起来时它等于凭空消失，
       而且一句话都不会说。关掉之后回落到现成的「扫描页渲染成图」，图能并、也说得清。
    4. 只有一份时**原样退回单份那条路**（含直发），行为逐字不变。

    `notes`（2026-10-05）：整理页那个小文本框里的字，当成排在最后的一份（见文件头）。
    不给或全是空白就当没有，上面四条一个字不变。有它时：只有它就交回它自己那一份；
    有文件就并起来；文件全读不出时临时信息照样算读出了内容（人写的字是真内容），
    读不出的那几份照第 2 条点名。只有一份整页扫描的 PDF 时保留整份直发（见文件头）。
    """
    items = [Path(str(p)) for p in paths]
    if _nest_depth() == 0 and items:
        # 压缩包换成里面的文件（2026-11-18，见 `_read_archive` 上面那一段）
        from bll import archive as _archive

        exp = _archive.expand_paths(items, names=names)
        if exp.any_archive:
            with _inside_archive():
                return _read_expanded(exp, known=known, automatic=automatic, notes=notes,
                                      drawing_dims=drawing_dims, should_stop=should_stop,
                                      allow_direct=allow_direct)
    return _read_items(items, known=known, automatic=automatic, notes=notes, drawing_dims=drawing_dims,
                       should_stop=should_stop, allow_direct=allow_direct)


def _read_expanded(exp, *, known, automatic, notes, drawing_dims, should_stop, allow_direct) -> Content:
    """压缩包换成里面的文件之后照几份文件读；「解开了几份」那一句排在 flags 第一条，解不开的那几个点名。"""
    items = [Path(f) for f in exp.files if f not in exp.failed]
    if not items and not str(notes or "").strip():
        first = next(iter(exp.failed), "")
        out = Content(path=str(first), kind="archive")
        out.note = exp.said or "压缩包里没有能读的文件。"
        return out
    if known is not None and not (len(items) == 1 and known.path == str(items[0])):
        known = None
    got = _read_items(items, known=known, automatic=automatic, notes=notes, drawing_dims=drawing_dims,
                      should_stop=should_stop, allow_direct=allow_direct)
    if exp.said:
        got.flags.insert(0, exp.said)
        if not got.ok:
            got.note = exp.said + (" " + got.note if got.note else "")
    return got


def _read_items(items: list, *, known, automatic, notes, drawing_dims, should_stop,
                allow_direct: bool = True) -> Content:
    """`read_contents` 去掉压缩包那一步之后的本体（几份文件并成一份，见 `read_contents` 文件头那四条）。"""
    extra = notes_content(notes) if str(notes or "").strip() else None
    if not items:
        return extra if extra is not None else Content(note="一份文件都没有。")
    if len(items) == 1 and extra is None:
        return read_content(items[0], known=known, automatic=automatic, drawing_dims=drawing_dims,
                            should_stop=should_stop, allow_direct=allow_direct)

    total = len(items) + (1 if extra is not None else 0)
    cfg = _cfg()
    first = None
    if len(items) == 1:
        # 一份文件 + 临时信息：先按单份那条读（**许直发**）。直发了就走 `_direct_with_notes`；
        # 没直发的读法与 `allow_direct=False` 逐字相同（直发只在整份没有文字层时才走），
        # 所以下面那个循环直接用这一份，不再读第二遍
        first = read_content(items[0], known=known, automatic=automatic, drawing_dims=drawing_dims,
                             should_stop=should_stop)
        if first.ok and first.raw_pdf is not None:
            return _direct_with_notes(first, extra, items[0], cfg)
    out = Content(path=str(items[0]), kind="multi", fmt="multi")
    chunks: list[str] = []
    #: 与 chunks 一一对应：(第几份, 文件名, 标题行长度)——截断时点名截到了谁（2026-10-06）
    chunk_names: list[tuple[int, str, int]] = []
    methods: list[str] = []
    ok_names: list[str] = []
    bad: list[str] = []
    for i, p in enumerate(items, start=1):
        got = first if first is not None else read_content(p, allow_direct=False,
                                                           automatic=automatic, drawing_dims=drawing_dims,
                                                           should_stop=should_stop)
        head = f"【第 {i} 份 / 共 {total} 份：{p.name}】"
        if not got.ok:
            bad.append(p.name)
            out.flags.append(f"{p.name}：没读出内容——{got.note or '这一份没能读'}")
            continue
        ok_names.append(p.name)
        out.parts.append(got)
        out.pages += got.pages
        out.images.extend(got.images)
        out.truncated = out.truncated or got.truncated
        if got.method and got.method not in methods:
            methods.append(got.method)
        for name, grid in got.grids:
            out.grids.append((f"{p.name}·{name}" if name else p.name, grid))
        if got.text.strip():
            chunks.append(head + "\n" + got.text)
            chunk_names.append((i, p.name, len(head) + 1))
        else:
            # **没有电子文字的那几份，一个字都不往正文里塞**（2026-09-20 用户报
            # 「放进了两张图片，结果没法一起提取文字，也没法一起转成 excel，出的文件全是空，
            # 一个字都没读出来，反而是分别放进去还能读」）。
            # 原先这里写一句「（这一份没有可读的电子文字：…）」当占位——那句话本身**是文字**，
            # 于是两张图片并起来 `text` 有 106 个字、`is_visual` 变成假、抄字那一步早退，
            # 模型收到的就是那两句占位话，出来的产物当然是空的。单张能读，
            # 正因为一份时根本不走这条合并的路。
            # 现在只记在 `flags` 里（人看得见），正文留给真正的内容。
            out.flags.append(f"{p.name}：没有可读的电子文字（{got.note or '只有图'}）")
        out.flags.extend(f"{p.name}：{flag}" for flag in got.flags)

    if not ok_names and extra is None:
        out.note = f"{len(items)} 份文件一份都没读出来：" + "、".join(bad)
        return out
    kept = -1
    if extra is None:
        text, clipped = _clip_text("\n\n".join(chunks), cfg)
        kept = len(text)
    else:
        # 临时信息排在最后、标题同别的份；超上限时**先给它留够位置**，截的是前面文件那一段的尾巴
        out.parts.append(extra)
        out.truncated = out.truncated or extra.truncated
        if extra.method not in methods:
            methods.append(extra.method)
        files_text = "\n\n".join(chunks)
        block = _notes_block(extra, total, cfg, out, beside_files=bool(files_text))
        limit = int((cfg.get("text") or {}).get("max_chars", 60000))
        room = max(0, limit - len(block) - 2)
        clipped = len(files_text) > room
        files_text = files_text[:room] if clipped else files_text
        kept = len(files_text)
        text = (files_text + "\n\n" + block) if files_text else block
    out.text = text
    out.truncated = out.truncated or clipped
    if clipped:
        # 2026-09-28 铁律 12：上限写数（数据），不写「上限在 config/… 的哪一格」那句指路
        limit = int((cfg.get("text") or {}).get("max_chars", 60000))
        who = _clipped_files(chunks, chunk_names, kept)
        out.flags.append(f"几份文件加起来太长，超出上限的那部分没有进来（上限 {limit} 字）"
                         + (f"：{who}" if who else ""))
    out.method = "；".join(methods) or "逐份读出"
    out.ok = True
    bits = [f"{len(items)} 份文件", f"{len(ok_names)} 份读出了内容"]
    if bad:
        bits.append(f"{len(bad)} 份没读出来（" + "、".join(bad) + "）")
    if out.images:
        bits.append(f"{len(out.images)} 页是图片或扫描页")
    if extra is not None:
        bits.append(f"另有{extra.note}")
    out.note = "；".join(bits)
    return out


def _clipped_files(chunks: list[str], names: list[tuple[int, str, int]], kept: int) -> str:
    """截断截到了谁：「第 3 份 X.pdf 从第 1200 字起没进来；第 4 份 Y.xls 整份没进来」（2026-10-06）。

    几份一起转最凶的失败是「少了一份而没人发现」（同 read_contents 文件头第 2 条）；原先截断只说
    「超出上限的那部分没有进来」，不说是哪一份。字数按那一份自己的正文算（不含标题行）。"""
    said: list[str] = []
    start = 0
    for chunk, (idx, name, head_len) in zip(chunks, names):
        end = start + len(chunk)
        if kept < end:
            if kept <= start + head_len:
                said.append(f"第 {idx} 份 {name} 整份没进来")
            else:
                said.append(f"第 {idx} 份 {name} 从第 {kept - start - head_len + 1} 字起没进来")
        start = end + 2                     # 两份之间那个 "\n\n"
    return "；".join(said)


def recap(content: Content, cfg: dict | None = None) -> Content:
    """抄录、图纸先整理这几步往正文里加了东西之后，再按上限控一次字数（2026-10-06）。

    `read_contents` 只在读的时候截一次；之后 `transcribe_first` 接上抄出来的字、`prepare_mixed`
    接上图纸清单与图纸信息，正文可能超过上限，而后面每一步各按各的上限截、截掉的各不相同。
    这里统一截一次，临时信息那一段留住（最多占一半，同 `_notes_block`），截了要说一句。
    没超就原样返回同一个对象。"""
    cfg = _cfg() if cfg is None else cfg
    limit = int((cfg.get("text") or {}).get("max_chars", 60000))
    text = content.text or ""
    if len(text) <= limit:
        return content
    import copy

    out = copy.copy(content)
    at = notes_block_at(content)
    if at >= 0:
        block = text[at:][:limit // 2]
        room = max(0, limit - len(block) - 2)
        out.text = text[:at][:room].rstrip() + "\n\n" + block
    else:
        out.text = text[:limit]
    out.truncated = True
    out.flags = list(content.flags) + [
        f"正文超过上限，后面那部分没有进来（上限 {limit} 字）"]
    return out


def notes_block_at(content: Content) -> int:
    """正文里临时信息那一段从第几个字开始；这份内容不带临时信息就是 -1（2026-10-05）。

    临时信息并进来时永远是最后一份（`parts[-1]`）、正文里最后一段。后来要往正文里补东西的
    （`ai_convert.transcribe_first` 抄出来的字）插在这个位置前面，临时信息仍是最后那一段。
    只有临时信息、没有文件的那种内容（`notes_content`）没有标题行，也用不着往前插，回 -1。
    """
    parts = list(getattr(content, "parts", None) or [])
    if not parts or getattr(parts[-1], "method", "") != NOTES_METHOD:
        return -1
    import re

    text = content.text or ""
    notes = parts[-1].text or ""
    # 认「后面跟着的正是那段临时信息」的那一个标题（可能被截过尾巴，所以比前缀）：
    # 文件里、或人在临时信息里碰巧写了一行长得一样的字，都不会被认错
    for hit in re.finditer(rf"【第 \d+ 份 / 共 \d+ 份：{NOTES_NAME}】\n", text):
        if notes.startswith(text[hit.end():]):
            return hit.start()
    return -1


# ---------------------------------------------------------------- 临时信息与原件冲突时（2026-10-05）
#
# 用户拍板（2026-10-05）：临时信息和放进来的原件说法不一样时（原件写交期 9 月 30 日、临时信息写
# 「交期改 10 月 8 日」）**以临时信息为准**，而且结果里要说清哪几格是按临时信息填的。
# 前一半写在各条提示词里（`ai_form._NOTES_RULES`、`ai_convert._NOTES_HINT`、`custom_form._NOTES_RULE`）；
# 后一半在这里，**确定性地判，绝不问模型它从哪儿取的**（铁律 1：模型自述守了哪几条是自评）。
# 判据：填进去的值（去空白、NFKC 归一）在临时信息里找得到、在文件那几份里找不到，才说它是按临时信息填的。
# 只认「证明得了」的那几格——值在两边都有、或者两边都没有（模型改了写法），一律不点名：
# 这句话是写给签字的人看的，点错一格比少点一格糟。值一个字都不改。

def split_notes(content: Content) -> tuple[str, str]:
    """交给模型的正文拆成（文件那几份的字, 临时信息那一段的字）（2026-10-05）。

    不带临时信息 → (正文, "")；只有临时信息（`notes_content`）→ ("", 正文)。
    临时信息那一段一般是最后一段（`read_contents`），但图纸先单独过一层时
    （`drawing_brief.prepare_mixed`）它后面还跟着图纸清单与图纸信息，所以认「标题行 + 紧跟着的正是
    那段字」，不认位置；标题行本身两边都不算（里面的「第 2 份」不是谁填的值）。
    认不出时当没有临时信息——拆出来是拿去说「哪几格按临时信息填的」，认不准宁可不说。
    """
    text = content.text or ""
    parts = list(getattr(content, "parts", None) or [])
    if not parts and content.kind == "text" and content.method == NOTES_METHOD:
        return "", text
    if not parts or getattr(parts[-1], "method", "") != NOTES_METHOD:
        return text, ""
    import re

    notes = parts[-1].text or ""
    for hit in re.finditer(rf"【第 \d+ 份 / 共 \d+ 份：{NOTES_NAME}】\n", text):
        rest = text[hit.end():]
        if notes.startswith(rest):               # 最后一段（可能被截过尾巴）
            return text[:hit.start()], rest
        if notes and rest.startswith(notes):     # 后面还跟着别的段（图纸先过一层那种）
            return text[:hit.start()] + rest[len(notes):], notes
    return text, ""


def notes_beside_files(content: Content) -> bool:
    """这一趟交给模型的正文里，临时信息旁边还有没有文件的字（2026-10-05）。

    只有它为真时提示词才多那一句「临时信息与文件冲突时以临时信息为准」、结果才去数哪几格按它填的：
    只有临时信息（一份文件都没放、或者放的那几份一个字都没读出来）时没有谁跟它冲突，全是按它填的，
    说一句「这几格按临时信息填的」反而像是别的格子另有来处。不带临时信息时恒为假（老行为一个字节不变）。
    """
    files, notes = split_notes(content)
    return bool(files.strip()) and bool(notes.strip())


def notes_decided(content: Content) -> bool:
    """临时信息里有没有「审单详情里人定的：」那一段（2026-12-12，`bll/inbox/handoff.DECIDED_HEAD`）：人看过几份文件的不同说法
    之后在审单详情里定下的那几项，转换时由程序接在临时信息最后。只有它在场时提示词才多那一条规矩（`ai_form._DECIDED_RULE`），
    没有时逐字节不变。只认临时信息那一半里顶格的那一行（文件里碰巧写了同样几个字不算）。"""
    import re

    from bll.inbox.handoff import DECIDED_HEAD

    _files, notes = split_notes(content)
    return bool(notes) and re.search(rf"(?m)^{re.escape(DECIDED_HEAD)}", notes) is not None


def _squash(text) -> str:
    import unicodedata

    return "".join(unicodedata.normalize("NFKC", str(text or "")).split())


def _found(value: str, text: str) -> bool:
    """`value`（已归一）在 `text`（已归一）里出现过吗。纯数字两边不许紧挨着别的数字
    （「8」不算在「2026.09.18」里出现过）——不然短数字几乎处处都「找得到」。"""
    import re

    if re.fullmatch(r"[\d.,]+", value):
        return re.search(r"(?<![\d.])" + re.escape(value) + r"(?![\d])", text) is not None
    return value in text


def _month_days(text: str, *, loose: bool = False) -> set[tuple[int, int]]:
    """文字里写到的日子，只认到（月, 日）。`loose=True` 时连「9.30」「9/30」这种不带年份的也算。

    为什么要有这一层：日期那几格程序会归一写法（`ai_form._norm_date`：「2026 年 10月 08日」），
    规则库里也要模型那么写，于是填进去的值与临时信息里的「10 月 8 日」逐字对不上。
    比月、日两个数是确定性的（铁律 1），而且只往「少说」那边放宽：文件那一侧用 `loose`
    （多认出几个日子 = 更少被判成「按临时信息填的」），临时信息那一侧只认带「月」或带年份的写法。
    """
    import re
    import unicodedata

    src = unicodedata.normalize("NFKC", str(text or ""))
    pats = [r"(?<!\d)(?:\d{4}|\d{2})\s*[.\-/年]\s*(\d{1,2})\s*[.\-/月]\s*(\d{1,2})(?!\d)",
            r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})(?!\d)"]
    if loose:
        pats.append(r"(?<![\d.])(\d{1,2})\s*[./\-]\s*(\d{1,2})(?![\d.])")
    got: set[tuple[int, int]] = set()
    for pat in pats:
        for m in re.finditer(pat, src):
            month, day = int(m.group(1)), int(m.group(2))
            if 1 <= month <= 12 and 1 <= day <= 31:
                got.add((month, day))
    return got


def _notes_judge(files: str, notes: str):
    """拿两边的字造一个「这个值是不是按临时信息填的」的判官。两边归一与认日子只做一次
    （文件那一段可能有几万字，一格一格重做就是白算）。

    判据（2026-10-05）：临时信息里有、文件那几份里没有。先逐字比（去空白、NFKC）；比不上而这一格是个日子时
    再比（月, 日）——见 `_month_days`。文件里也找得到的一律不算（说不清是谁的）；两边都找不到的也不算
    （模型改了写法，说不清）。"""
    f, n = _squash(files), _squash(notes)
    days_notes, days_files = _month_days(notes), _month_days(files, loose=True)

    def judge(value) -> bool:
        v = _squash(value)
        if not v or v in f:
            return False
        if _found(v, n):
            return True
        day = _month_days(str(value))
        return len(day) == 1 and day <= days_notes and not day & days_files

    return judge


def notes_filled_line(content: Content, pairs) -> str:
    """[(表上的标签, 填进去的值)] → 「这几格按临时信息填的：交货时间、需方。」；一格都证明不了就是空串。

    临时信息旁边没有文件的字（`notes_beside_files` 为假）时恒为空串。标签按给进来的顺序、去重；
    标签是空的那一格不点名（调用方负责给出表上的叫法）。值一个字都不改。
    「审单详情里人定的」那一段（2026-12-12，程序照审单详情接上的，`handoff.without_decided`）不是人写的临时信息，不算：
    只按它填的那几格不点名，只有它时恒为空串。
    """
    from bll.inbox.handoff import without_decided

    files, notes = split_notes(content)
    notes = without_decided(notes)
    if not files.strip() or not notes.strip():
        return ""
    judge = _notes_judge(files, notes)
    labels: list[str] = []
    for label, value in pairs:
        label = str(label or "").strip()
        if label and label not in labels and judge(value):
            labels.append(label)
    return f"这几格按{NOTES_NAME}填的：{'、'.join(labels)}。" if labels else ""


def _notes_block(extra: Content, total: int, cfg: dict, out: Content, *,
                 beside_files: bool) -> str:
    """临时信息那一段：标题行 + 正文。和文件并在一起时**最多占上限的一半**（2026-10-05 复核改）。

    原先只给临时信息留位置、文件拿剩下的：临时信息自己就顶满上限时文件一个字都进不来，
    而说明照旧写「超出上限的那部分没有进来」——那是假话。一半是个对半分的口径，不是调出来的数：
    哪一边都可能是这一趟最要紧的东西，谁也不该把另一边整个挤掉。截了要说一句（铁律 3）。
    """
    head = f"【第 {total} 份 / 共 {total} 份：{NOTES_NAME}】\n"
    limit = int((cfg.get("text") or {}).get("max_chars", 60000))
    cap = max(0, (limit // 2 if beside_files else limit) - len(head))
    text = extra.text
    if len(text) > cap:
        text = text[:cap]
        out.truncated = True
        out.flags.append(f"{NOTES_NAME}太长，只放进了前 {cap} 字（上限 {limit} 字，"
                         + ("一半留给文件）" if beside_files else "含标题行）"))
    return head + text


def _direct_with_notes(got: Content, extra: Content, path: Path, cfg: dict) -> Content:
    """一份整页扫描的 PDF + 临时信息：PDF 照旧整份直发，正文只放临时信息（2026-10-05 复核改）。

    `raw_pdf` 挂着、`text` 是临时信息那一段（标题写「第 2 份 / 共 2 份」）。**这份内容不能拿去
    直接按字整理**——那样 PDF 就被静默丢掉了；下游一律先过 `ai_convert.transcribe_first`
    （判据 `ai_convert.needs_transcribe`），让 qwen 整份读这份 PDF 抄成字、接在临时信息前面。
    """
    out = Content(path=str(path), kind="multi", fmt="multi", pages=got.pages,
                  raw_pdf=got.raw_pdf, truncated=got.truncated or extra.truncated)
    out.parts = [got, extra]
    out.flags = [f"{path.name}：{flag}" for flag in got.flags]
    out.text = _notes_block(extra, 2, cfg, out, beside_files=True)
    out.method = "；".join(m for m in (got.method, extra.method) if m)
    out.ok = True
    out.note = "；".join(b for b in ("1 份文件", got.note, f"另有{extra.note}") if b)
    return out


def _read_text(p: Path, out: Content, cfg: dict) -> None:
    out.fmt = "txt"
    text = _decode(p.read_bytes())
    out.text, out.truncated = _clip_text(text, cfg)
    out.ok = bool(out.text.strip())
    out.method = "文本文件直接读取"
    out.note = (f"读出 {len(text)} 字" + ("（超过上限，只取前面一段）" if out.truncated else "")
                if out.ok else "这份文本文件是空的。")


def _trim_grid(grid) -> list[list[str]]:
    """把 read_grids 补齐到列上限的空格子裁掉，按真正有值的最宽一行算。"""
    rows = [[("" if c is None else str(c)) for c in row] for row in grid]
    rows = [r for r in rows if any(c.strip() for c in r)]
    width = 0
    for r in rows:
        last = 0
        for i, c in enumerate(r):
            if c.strip():
                last = i + 1
        width = max(width, last)
    return [r[:width] + [""] * (width - len(r[:width])) for r in rows]


def _read_sheet(p: Path, out: Content, cfg: dict, got: Sniff | None = None) -> None:
    """Excel / CSV：本来就是表，逐格读出来摆着，不需要模型。

    **按内容判出来的格式要一路交到读的那一步**（2026-09-16 对抗式复核查出）：
    `read_grids` 原先只看 `p.suffix`，于是一份改名成「料单.txt」或从云端取回来
    （按 oss_key 命名、没有后缀）的 xls，判档判对了、读出来是 0 张表，
    note 还说它「是不是网页伪装的假 Excel」——对一份完好的 BIFF8 说假话（铁律 3/6），
    人照着那句去「另存为真 .xlsx」也救不了。
    """
    from bll.check.table_read import read_grids

    out.fmt = "sheet"
    fmt = _sheet_fmt(p, got)
    lines: list[str] = []
    for name, grid, _n_rows, _n_cols in read_grids(p, fmt=fmt):
        cells = _trim_grid(grid)
        if not cells:
            continue
        out.grids.append((name or p.stem, cells))
        if name:
            lines.append(f"【工作表 {name}】")
        lines.extend("\t".join(row) for row in cells)
    out.text, out.truncated = _clip_text("\n".join(lines), cfg)
    out.ok = bool(out.grids)
    out.method = {"html": "网页表格逐格读取", "xmlss": "Excel 2003 XML 表格逐格读取"}.get(
        fmt, "逐格读取（xlrd / openpyxl / csv）")
    out.note = (f"读出 {len(out.grids)} 张表、共 {sum(len(g) for _n, g in out.grids)} 行"
                if out.ok else _sheet_why(p, got))


def _sheet_why(p: Path, got: "Sniff | None") -> str:
    """一张表读不出格子时说什么。

    **「是不是网页伪装的假 Excel」只在真判成那一档时才成立**（2026-09-16 对抗式复核）：
    在此之前它是通用说辞，于是一份完好的 BIFF8（只是没带后缀）、一份 utf-8-sig 的 csv
    都被这么说，还把人往「另存为真 .xlsx」这个解决不了问题的方向指（铁律 3/6）。
    """
    # 2026-09-28 铁律 12：只说读出了什么、可能的原因；「另存为真 .xlsx 再放进来」
    # 「用 Excel 打开看一眼」这两句下一步删了
    if got is not None and got.kind == "xls_html":
        return ("这其实是一张网页表格改了名字（不少 ERP 的「导出 Excel」就是这样），"
                "里面没读出格子。")
    if sheet_format(p, got) == "xls" and _xls_locked(p):
        return "这份 Excel 加了打开密码，程序读不了。"      # 2026-10-25：原先说成「可能是空的」
    return ("这份表格里没读出任何有内容的格子——它可能是空的，"
            "也可能整张表都是图片或公式截图。")


def _xls_locked(p: Path) -> bool:
    """这份老 xls 是不是加了打开密码（xlrd 一开就报 encrypted）。别的错一律当不是。"""
    try:
        import xlrd

        xlrd.open_workbook(str(p), on_demand=True)
    except Exception as exc:  # noqa: BLE001 - 只认加密那一句
        return "encrypted" in str(exc).lower()
    return False


def _sheet_fmt(p: Path, got: "Sniff | None") -> str:
    """这份表是 csv / xls / xlsx 里的哪一种——**看内容，不看后缀**。

    2026-09-17 判据搬去 `bll/formats/sniff.sheet_format`（核对框那边也要用同一句），
    这里只剩委托。名字留着：本模块内几处调用与测试都按这个名字写着。
    """
    return sheet_format(p, got)


def _read_docx(p: Path, out: Content, cfg: dict) -> None:
    from bll.parsers.docx_io import docx_images, read_docx

    out.fmt = "docx"
    data = read_docx(p)
    paragraphs = list(data.get("paragraphs") or [])
    tables = list(data.get("tables") or [])
    lines = list(paragraphs)
    for i, table in enumerate(tables, start=1):
        rows = [list(row) for row in table if any(str(c).strip() for c in row)]
        if not rows:
            continue
        out.grids.append((f"表格{i}", rows))
        lines.append(f"【表格{i}】")
        lines.extend("\t".join(row) for row in rows)
    out.text, out.truncated = _clip_text("\n".join(lines), cfg)
    out.method = "python-docx 读段落与表格"
    _take_word_images(out, docx_images(p), cfg)
    out.ok = bool(out.text.strip() or out.images)
    out.note = _word_note(len(paragraphs), out)


def _word_note(paragraphs: int, out: Content) -> str:
    """Word 读完那一句（2026-11-08 起把贴的图也算上）。铁律 12：只说读出了什么，不接「请先另存为…」。"""
    if out.text.strip():
        said = f"读出 {paragraphs} 段文字、{len(out.grids)} 张表格"
        return said + (f"，还有 {len(out.images)} 张图片" if out.images else "")
    if out.images:
        return f"这份 Word 里没有文字，只有 {len(out.images)} 张图片"
    return "这份 Word 里没读出文字（可能整页是图片）。"


def _take_word_images(out: Content, blobs, cfg: dict) -> None:
    """Word 里贴的图收进 `out.images`（2026-11-08 锦绣前程桶里 4 份截图贴进 Word 的底单，原先一个字都读不出）。

    `blobs`：[(名字, 字节)] 或 [字节]，按文档里的先后。小于 `word.min_image_pixels` 的不收（logo、图标）；
    最多 `word.max_images` 张；PNG / JPEG 原样（照 EXIF 摆正），别的位图转 PNG；EMF / WMF 这类矢量图元程序画不了，
    说一句。收进来的图下游照扫描件那样抄字（`ai_convert.needs_transcribe` 看的就是有没有图）。"""
    word_cfg = cfg.get("word") or {}
    try:
        cap = max(0, int(word_cfg.get("max_images", WORD_MAX_IMAGES)))
        floor = max(0, int(word_cfg.get("min_image_pixels", WORD_MIN_IMAGE_PIXELS)))
    except (TypeError, ValueError):
        cap, floor = WORD_MAX_IMAGES, WORD_MIN_IMAGE_PIXELS
    taken, skipped_vector, over = [], 0, 0
    for item in blobs or []:
        name, data = item if isinstance(item, tuple) else ("", item)
        if str(name).lower().endswith((".emf", ".wmf", ".emz", ".wmz")):
            skipped_vector += 1
            continue
        png = _word_picture(data, floor)
        if png is None:
            continue
        if len(taken) >= cap:
            over += 1
            continue
        taken.append(png)
    out.images.extend(taken)
    if taken:
        out.method = (out.method + "；" if out.method else "") + "读文件里贴的图片"
    if over:
        out.flags.append(f"里面还有 {over} 张图片超过了一次读的上限（{cap} 张），没有进来")
    if skipped_vector:
        out.flags.append(f"里面有 {skipped_vector} 张 Windows 图元文件（EMF / WMF）格式的图，程序画不出来，没有进来")


def _word_picture(data: bytes, floor: int) -> bytes | None:
    """一张贴进 Word 的图：解得出、够大就交回 PNG / JPEG 字节（照 EXIF 摆正），否则 None。"""
    try:
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(data)) as im:
            im.load()
            if im.width * im.height < floor:
                return None
            if im.format in ("JPEG", "PNG"):
                from bll.formats.auto_orient import exif_upright

                return exif_upright(data)
            buf = io.BytesIO()
            ImageOps.exif_transpose(im).convert("RGB").save(buf, format="PNG")
            return buf.getvalue()
    except Exception as exc:  # noqa: BLE001 - 解不出的图不收（细节进日志）
        print(f"[content] Word 里的一张图解不出来: {exc!r}", file=sys.stderr, flush=True)
        return None


def _read_doc(p: Path, out: Content, cfg: dict) -> None:
    """老版 Word 二进制（.doc / .wps）：段落与表格按文档顺序摆（2026-10-25，`bll/parsers/doc_io`）；
    贴的图（2026-11-08，`doc_io.doc_images`）收进 `images`，下游照扫描件那样抄字。"""
    from bll.parsers.doc_io import doc_images, read_doc

    out.fmt = "doc"
    got = read_doc(p)
    blobs = [] if got.encrypted else doc_images(p)
    picture_flag = ("图片或图形",)
    if blobs:
        # doc_io 那句「图上的内容没有进来 / 里面有 N 张图片或图形」是它自己的口径（它不取图）；这里取了图，换成取到的实数
        out.flags.extend(f for f in got.flags if not any(w in f for w in picture_flag))
    else:
        out.flags.extend(got.flags)
    if not got.ok:
        _take_word_images(out, blobs, cfg)
        if not out.images:
            out.note = got.note or "这份 Word 里没读出文字（可能整页是图片）。"
            return
        out.ok = True
        out.note = _word_note(0, out)
        return
    lines: list[str] = []
    for kind, block in got.blocks:
        if kind == "table":
            # 合并格在 Word 里仍各占一个格（空的），去掉全空的行与右边全空的列（同 Excel 那条 `_trim_grid`）
            rows = _trim_grid([[str(c).replace("\n", " ") for c in row] for row in block])
            if not rows:
                continue
            out.grids.append((f"表格{len(out.grids) + 1}", rows))
            lines.append(f"【表格{len(out.grids)}】")
            lines.extend("\t".join(row).rstrip("\t") for row in rows)
        else:
            lines.append(str(block))
    for title, text in got.extra:
        lines.append(f"【{title}】")
        lines.extend(ln for ln in str(text).splitlines() if ln.strip())
    out.text, out.truncated = _clip_text("\n".join(lines), cfg)
    out.method = "读 Word 97-2003 二进制的文字与表格"
    _take_word_images(out, blobs, cfg)
    out.ok = bool(out.text.strip() or out.images)
    out.note = _word_note(len(got.paragraphs), out)


def _read_pptx(p: Path, out: Content, cfg: dict) -> None:
    """PowerPoint（2026-12-02，`bll/parsers/pptx_io`）：一页一段（「【第 N 页】」+ 标题、文字），表进 `grids`；
    页上贴的图照 Word 里贴的图那样收进 `images`（同一个上限与最小尺寸），下游照扫描件抄字——讲义里常有价格表的截图。"""
    from bll.parsers.pptx_io import pptx_images, read_pptx

    out.fmt = "pptx"
    doc = read_pptx(p)
    out.pages = len(doc.slides)
    if not doc.ok:
        out.note = doc.note or "这份 PowerPoint 里没读出任何一页。"
        return
    lines: list[str] = []
    for s in doc.slides:
        lines.append(f"【第 {s.index} 页】" + s.title)
        lines.extend(s.texts)
        for t, spans in zip(s.tables, s.spans):
            rows = _trim_grid([[str(c).replace("\n", " ") for c in row] for row in t])
            if not rows:
                continue
            out.grids.append((f"第{s.index}页表格{len(out.grids) + 1}", rows))
            lines.append(f"【表格{len(out.grids)}】")
            # 横向合并、照写了几遍的同一段字在正文里只摆一次（`grids` 里照旧每格都写着，认表头用）
            shown = _trim_grid([["" if (r, c) in spans else str(v).replace("\n", " ") for c, v in enumerate(row)]
                                for r, row in enumerate(t)])
            lines.extend("\t".join(row).rstrip("\t") for row in shown)
    videos = sum(s.videos for s in doc.slides)
    if videos:
        out.flags.append(f"里面有 {videos} 段视频，没有进来")
    if doc.broken:
        out.flags.append("第 " + "、".join(str(i) for i in doc.broken) + " 页读不出来，没有进来")
    out.text, out.truncated = _clip_text("\n".join(lines), cfg)
    out.method = "读 PowerPoint 每一页的文字与表格"
    _take_word_images(out, pptx_images(p, doc), cfg)
    out.ok = bool(out.text.strip() or out.images)
    said = f"读出 {len(doc.slides)} 页、{len(out.grids)} 张表格"
    out.note = (said + (f"，还有 {len(out.images)} 张图片" if out.images else "")
                if out.ok else "这份 PowerPoint 里没读出文字。")


def _read_rtf(p: Path, out: Content, cfg: dict) -> None:
    """RTF：解成纯文字（2026-10-25，`bll/parsers/rtf_io`）。表格的格子是制表符、行是换行。"""
    from bll.parsers.rtf_io import read_rtf

    out.fmt = "rtf"
    text, flags = read_rtf(p)
    out.flags.extend(flags)
    out.text, out.truncated = _clip_text(text, cfg)
    out.ok = bool(out.text.strip())
    out.method = "RTF 解码成文字"
    out.note = (f"读出 {len(text)} 字" + ("（超过上限，只取前面一段）" if out.truncated else "")
                if out.ok else "这份 RTF 里没读出文字" + (f"（{flags[0]}）" if flags else "") + "。")


# ---------------------------------------------------------------- PDF

def _read_pdf(p: Path, out: Content, cfg: dict, got: Sniff, *,
              allow_direct: bool = True) -> None:
    """PDF：**逐页**决定走文字还是走图，两种页并进同一份 Content。"""
    pdf_cfg = cfg.get("pdf") or {}
    max_text_pages = int(pdf_cfg.get("max_text_pages", 60))
    max_scan_pages = int(pdf_cfg.get("max_scan_pages", 5))
    min_chars = int(pdf_cfg.get("min_page_chars", 8))

    pages, total, why = _pdf_text_pages(p, max_text_pages)
    out.pages = total
    if why and not pages:
        # 判档那边已经说过原因；仍然试过文字层了，抽不出就按扫描件走图
        out.flags.append(why)
    inked = [i for i, t in pages if len(t.strip()) >= min_chars]
    stats = _page_stats(p, inked)
    watermarked = _watermark_only_pages(p, pages, cfg, min_chars, stats=stats)
    outlined = _outlined_pages(pages, stats, skip=watermarked)
    out.outlined = sorted(outlined)
    as_image = set(watermarked) | set(outlined)
    text_pages = [(i, t) for i, t in pages
                  if len(t.strip()) >= min_chars and i not in as_image]
    blank_pages = [i for i, t in pages if len(t.strip()) < min_chars or i in as_image]
    beyond = [i for i in range(len(pages) + 1, total + 1)]

    if text_pages:
        _fill_pdf_text(p, out, cfg, text_pages, got)
    if blank_pages:
        if (allow_direct and _wants_direct(cfg) and not text_pages and total <= _direct_cap(cfg)
                and _fits_direct(p)):
            # 整份没有文字层（真扫描件）：**整份交给模型自己 OCR**，比我们渲染成图再打视觉准
            try:
                out.raw_pdf = (p.name, p.read_bytes())
            except OSError as exc:
                print(f"[content] 读不了 {p}: {exc!r}", file=sys.stderr, flush=True)
        if out.raw_pdf is None:
            _fill_pdf_images(p, out, cfg, blank_pages, max_scan_pages)
            if allow_direct and len(blank_pages) > max_scan_pages and not text_pages:
                # 整份直发不了（太大 / 页太多）、页数又多过这一次渲染的上限（2026-11-08）：抄字那一步先把整份交给
                # 文档解析服务读（它收得下 1 GB），读不成才用上面渲好的那几页。只记下来，这一层不联网。
                # 几份并在一起读（`allow_direct=False`）时不记：同整份直发，并起来的内容只挂得上一份，读进内存也用不上
                _offer_remote_pdf(p, out)

    if not out.text.strip() and not out.images and out.raw_pdf is None:
        out.note = (why or "这份 PDF 里既抽不出文字层，也渲染不出页面。")
        return
    out.ok = True
    out.fmt = ("pdf_text" if text_pages and not out.images and out.raw_pdf is None
               else "pdf_scan" if (out.images or out.raw_pdf) and not text_pages else "pdf_mixed")
    # 判档说它是矢量图纸 / 文字版，读下来却一页文字层都没用上（字画成线条的、只有水印的）：那个叫法就不对了，只说 PDF
    # （为什么按图读，下面那几句 flags 说）
    name = "PDF" if (as_image and not text_pages and got.kind in ("pdf_vector", "pdf_text")) else got.zh
    bits = [f"{name}，共 {total} 页"]
    if text_pages:
        bits.append(f"其中 {len(text_pages)} 页抽到了文字层")
    if out.raw_pdf is not None:
        bits.append("没有文字层")
    if out.images:
        bits.append(f"{len(out.images)} 页没有文字层，渲染成图")
    out.note = "；".join(bits)
    if watermarked:
        # **说在明处**：这几页明明抽到了字，我们却当它没有文字层——不说一句，
        # 人会以为文字层已经用上了（同本仓那条「全程没有一句话说过这不是云库」）。
        sizes = "、".join(f"第 {no} 页 {n} 字" for no, n in sorted(watermarked.items())[:8])
        out.flags.append(f"第 {_page_list(sorted(watermarked))} 页内容是一张图，"
                         f"页上那点文字（{sizes}）是扫描 App 的水印，不是单据内容，"
                         "已按扫描页处理")
    if outlined:
        # 同上：这几页抽到过几个字（多半是后来加的批注），正文却是画成线条的字——不说一句，人会以为那几个字就是全部
        out.flags.append(f"第 {_page_list(sorted(outlined))} 页的字是画成线条的（文字转成了曲线），"
                         "没有文字层，已按图读")
    # **走了整份直发就不该再说这句**：那几页不是「没进来」，是整份直接读了。
    # 记下了交给文档解析服务的那份（`remote_pdf`）**照样说**，原文另记进 `remote_cut`：抄字那一步整份读成了才拿掉。
    # 不说的话，几份并在一起转时（`remote_pdf` 不跟着并过去）这几页就无声无息地丢了
    if out.raw_pdf is None and blank_pages and len(out.images) < len(blank_pages):
        missed = blank_pages[len(out.images):]
        out.truncated = True
        cut = (f"第 {_page_list(missed)} 页没有文字层，也超过了这一次渲染的页数上限"
               f"（{max_scan_pages} 页），这几页的内容没有进来")
        out.flags.append(cut)
        if out.remote_pdf is not None:
            out.remote_cut.append(cut)
    if beyond and out.raw_pdf is None:
        # **走了整份直发就不该说这句**（2026-09-16 对抗式复核查出的第二处，
        # f7ea661 只给上面那一支加了守卫）：整份 70 页都挂给模型了，
        # 而产物上一行刚说完「整份交给 qwen 自己认」，下一行说「第 61 页往后没有进来」
        # ——两行自相矛盾，后一句是假话，人会照着去拆 PDF 重跑或手工补录已经在里面的那几页。
        out.truncated = True
        cut = (f"这份 PDF 共 {total} 页，这一次只处理了前 {len(pages)} 页，"
               f"第 {len(pages) + 1} 页往后没有进来")
        out.flags.append(cut)
        if out.remote_pdf is not None:
            out.remote_cut.append(cut)       # 同上：整份交给文档解析服务读成了才不成立
    out.method = ("pdfium 读 PDF 文字层" + ("（表格另用 pdfplumber 划过行列）" if out.grids else "")
                  if text_pages else "扫描页渲染成图")
    if got.kind == "pdf_vector" and not outlined:
        # 字画成线条的那种是路径分段把它推过了「图纸」那道线，不是图纸（2026-11-08），别再说「被判成矢量图纸」
        out.flags.append("这份被判成矢量图纸，下面的文字是图上散着的标注，本来就不是一张表")


def _read_pdf_figures(p: Path, out: Content, cfg: dict, *, drawing_dims: bool, should_stop=None) -> None:
    """矢量图纸 PDF：程序按轮廓与尺寸标注读出每一片（`bll/dwg/pdf_figures`），清单摆在正文**前面**（同 DWG 那条：
    文字超长被截的是尾巴，而填合同最要紧的正是这几行），交给填表那一步按编号并进逐片行（`Content.features`）。
    一片都没读出来就什么都不加。"""
    from bll.dwg.pdf_figures import read_pdf_figures
    from bll.parsers.registry import _pdf_page_one_is_a_document  # noqa: PLC2701 - 同仓，判据只此一份

    if _pdf_page_one_is_a_document(p):
        return          # 画满表格线的生产任务单 / 合同，不是图纸（同导入那边 `legacy_kind` 的改判）
    try:
        fx = read_pdf_figures(p, read_dims=drawing_dims, should_stop=should_stop)
    except Exception as exc:  # noqa: BLE001 - 细节进日志；读不出就照原来那份文字层走
        print(f"[content] 读 {p.name} 的轮廓出错: {exc!r}", file=sys.stderr, flush=True)
        return
    if not fx.figures:
        return
    out.features = fx
    digest = "\n".join(fx.digest_lines())
    out.text, clipped = _clip_text(digest + ("\n\n" + out.text if out.text else ""), cfg)
    out.truncated = out.truncated or clipped
    out.ok = True
    if fx.note:
        out.note = (out.note + "；" if out.note else "") + fx.note


def _page_stats(p: Path, page_nos: list[int]) -> dict:
    """这几页的 `pdf_classify.PageStats`（图片盖住多少、填充 / 描线路径各多少分段），一次开文档。量不出就是空的
    （调用方照旧按字数判，最保守）。"""
    if not page_nos:
        return {}
    try:
        from bll.dwg.pdf_classify import page_stats

        return page_stats(p, page_nos)
    except Exception as exc:                # noqa: BLE001 - 量不出就照旧按字数判
        print(f"[content] 量不出 {p.name} 的页面: {exc!r}", file=sys.stderr, flush=True)
        return {}


def _outlined_pages(pages: list[tuple[int, str]], stats: dict, *, skip=()) -> dict[int, int]:
    """哪几页的字是画成线条的（`pdf_classify.outlined_text`，2026-11-08）。返回 {页码: 文字层字数}。"""
    from bll.dwg.pdf_classify import outlined_text

    out: dict[int, int] = {}
    for i, t in pages:
        st = stats.get(i)
        if st is None or i in skip:
            continue
        chars = len(t.strip())
        try:
            if outlined_text(st, chars):
                out[i] = chars
        except Exception as exc:            # noqa: BLE001 - 判不出就照文字页读
            print(f"[content] 判不出第 {i} 页的字是不是画成线条的: {exc!r}", file=sys.stderr, flush=True)
    return out


def watermark_cover_floor(cfg: dict | None = None) -> float:
    """字少到只可能是水印的页，有一张图盖住这么多面积就按扫描页读（`pdf.scan_watermark_cover`，缺省 `PDF_WATERMARK_COVER`）。
    `auto_orient` 判「这一页是扫描页、要问方向」用的也是它（2026-11-08 起两边一个数）。"""
    pdf_cfg = ((cfg if cfg is not None else _cfg()).get("pdf") or {})
    try:
        value = float(pdf_cfg.get("scan_watermark_cover", PDF_WATERMARK_COVER))
    except (TypeError, ValueError):
        value = PDF_WATERMARK_COVER
    return min(max(value, 0.0), 1.0)


def _offer_remote_pdf(p: Path, out: Content) -> None:
    """整份直发不了的大扫描件：记下整份字节，抄字那一步交给文档解析服务（`parsex`）。它关着、用不上、文件超过它的上限
    就不记（照旧只读渲好的那几页）。这一层不联网，`available` 只看配置。"""
    try:
        from bll.formats import parsex

        ok, _why = parsex.available()
        if not ok or p.stat().st_size > parsex.max_bytes():
            return
        out.remote_pdf = (p.name, p.read_bytes())
    except Exception as exc:                # noqa: BLE001 - 记不下就照旧只读渲好的那几页
        print(f"[content] 大扫描件没交给文档解析服务 {p.name}: {exc!r}", file=sys.stderr, flush=True)


def _watermark_only_pages(p: Path, pages: list[tuple[int, str]], cfg: dict,
                          min_chars: int, *, stats: dict | None = None) -> dict[int, int]:
    """哪几页「整页就是一张图，页上那几个字只是扫描 App 的水印」。返回 {页码: 字数}。

    2026-09-18 用户「看一看下单资料-青岛沐鑫这个文件，转出一个正常合同」查出来的：
    `min_page_chars` 默认 8，而**扫描全能王的水印「扫描全能王 创建」正好 8 个字符**
    ——顶穿了那道闸门，于是整页是图的扫描件被判成「抽到了文字层」，既不走整份直发、
    也不渲染成图，交给模型的**全部内容就是那 8 个字的水印**。真跑过：这份单据
    （1 行明细 + 7 条加工要求）读出来 `text` 只有 16 字，模型什么都看不见。
    调大 `min_page_chars` 不是办法（别家的水印更长，而调大会把内容稀疏的正文页也当成图）。

    判据：内容在位图里，文字层顶多是水印或不可见 OCR 层（同 2026-09-14 留档：「扫描件 + 不可见 OCR 文字层
    按『有没有文字』判会判成文字版，是错的」）。**字数少到只可能是水印**（`scan_watermark_chars`）**而且页上有一张图
    盖住不少面积**（`scan_watermark_cover`，缺省 0.3）才改判，这样带完整 OCR 文字层的扫描件行为逐字不变——那种页的
    文字层有几百上千字，仍然当文字用，不白扔。
    图的门槛原先借判档那道 0.8（「整页是图」）：2026-11-08 锦绣前程桶里 FAB 那份第 2 页孔位图只盖住 61%，页上只有
    8 个字的水印，于是当成了「抽到文字层」的页，孔位图一个字没读。字只有水印那么点的页，三成的面积是一张图，
    这一页的内容就在图里（真有几十个字的纯文字页没有这么大的图，不受影响）。
    `stats`：调用方已经量过的 `PageStats`（`_read_pdf` 一次开文档量好），不给就自己量。
    """
    if not pages:
        return {}
    pdf_cfg = cfg.get("pdf") or {}
    # 升级上来的机器上 `config/formats.yaml` 里没有这一格（bll/config 命中第一份就整份返回、
    # 不与模板合并），所以**代码层必须有同样的缺省**——这个坑本仓已经踩过三次。
    cap = int(pdf_cfg.get("scan_watermark_chars", PDF_WATERMARK_CHARS))
    suspect = [i for i, t in pages if min_chars <= len(t.strip()) <= cap]
    if not suspect:
        return {}
    if stats is None or any(i not in stats for i in suspect):
        stats = {**(stats or {}), **_page_stats(p, [i for i in suspect if i not in (stats or {})])}
    floor = watermark_cover_floor(cfg)
    sizes = {i: len(t.strip()) for i, t in pages}
    return {i: sizes[i] for i in suspect if i in stats and stats[i].cover >= floor}


def _wants_direct(cfg: dict) -> bool:
    """扫描件要不要整份直发给模型（`config/formats.yaml` 的 `pdf.direct`，铁律 4）。"""
    return bool((cfg.get("pdf") or {}).get("direct", True))


def _direct_cap(cfg: dict) -> int:
    """一次最多直发多少页。缺省取平台的硬上限；配置写得再大也不超过它（`bll/model_limits.py`，2026-10-22）。"""
    from bll import model_limits

    want = int((cfg.get("pdf") or {}).get("max_direct_pages", PDF_DIRECT_MAX_PAGES))
    return min(want, model_limits.pdf_pages_cap())


def _fits_direct(p: Path) -> bool:
    """整份直发的 PDF 原件放不放得进一个 data URI（2026-10-22 实测：base64 之后单个超过 20971520 字节平台就拒收，
    原件约 15.7 MB）。放不下的照扫描页逐页渲染成图那条路走（`max_scan_pages` 页）。"""
    from bll import model_limits

    try:
        return p.stat().st_size <= model_limits.pdf_direct_max_bytes()
    except OSError:
        return False


def _page_list(nums: list[int]) -> str:
    """[3,4,5,9] → 「3、4、5、9」；太多就收成前几个 + 总数（收成一条也要给总数，
    同 CLAUDE.md 核对那条「一边有一边没有的编号收成一条也要给总数与例子」）。"""
    if len(nums) <= 8:
        return "、".join(str(n) for n in nums)
    return "、".join(str(n) for n in nums[:8]) + f" 等共 {len(nums)}"


#: pdfium 认出的**行尾断字**（2026-12-14 实测）：一行末尾紧贴在字母 / 数字后面的「-」、下一行接着写，pdfium 抽整页文字时
#: **自己把两行接上**，只把那个「-」记成 U+FFFE（逐字取码时是 0x02，`FPDFText_IsHyphen` 为真）。本行业里这样折行的几乎全是
#: 编号与图号——samples/ReportServer.pdf 380 页里 87 处，一处不例外：「GL01b-01-07/SQZS-」下一行「LWDBL-05」、
#: 「图号：BLJG-GLV-」下一行「02-a」、「HNMK-」下一行「HDMLC20260723001」——页上印的就是「-」，所以一律换回「-」
#: （换成空串编号就拼错了，同 `pdf_excel` 那条「HNMKHDMLC20」）。
#: 原先只有读图号（`drawings`）与 AI 核对（`check/ai_review`）各自换了一次：整理 / 明言AI / AI审单 / 核对框交给模型的是那个记号本身，
#: 国标导入照原样存进库，照原样排版逐字取到 0x02 还要裁图让模型认。**只此一份**：取整页文字走 `page_text`、逐字取码走 `char_code`；
#: pdfplumber 划的表里同样的折行照同一个口径接（`_cell_text`）。
_PDFIUM_HYPHEN = "\ufffe"


def page_text(textpage) -> str:
    """pdfium 一页的文字（`get_text_range`），行尾断字记号换回「-」（见 `_PDFIUM_HYPHEN`）。调用方拿着 pdfium 锁。"""
    return (textpage.get_text_range() or "").replace(_PDFIUM_HYPHEN, "-")


def char_code(raw, textpage_raw, index: int) -> int:
    """pdfium 逐字取码（`FPDFText_GetUnicode`）；行尾断字的那个「-」（取出来是 0x02）给 0x2D（见 `_PDFIUM_HYPHEN`）。
    `raw` 是 `pypdfium2.raw`，`textpage_raw` 是文字页的句柄；调用方拿着 pdfium 锁。"""
    if raw.FPDFText_IsHyphen(textpage_raw, index) == 1:
        return 0x2D
    return int(raw.FPDFText_GetUnicode(textpage_raw, index) or 0)


def _pdf_text_pages(p: Path, max_pages: int,
                    max_chars: int = 0) -> tuple[list[tuple[int, str]], int, str]:
    """逐页抽文字层。返回 ([(页码, 文字)], 总页数, 读不了的中文原因)。

    `max_chars > 0`：抽够这么多字就停（2026-10-04，AI 核对给模型看的正文本来就只要前 1.2 万字，
    原先把 380 页整份抽完再截）。`max_pages=0` = 只数页数、一页都不抽。
    """
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return [], 0, "这台机器缺少 pypdfium2，读不了 PDF。"
    from bll import pdfium_guard

    # pdfium 不是线程安全的（bll/pdfium_guard）：开、每一页、关各在锁里一段，页与页之间放手
    # ——380 页的任务单整份抽要一两秒，界面线程上的判档不该跟着等完整份
    open_exc = None
    with pdfium_guard.held():
        try:
            doc = pdfium.PdfDocument(str(p))
        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话（下面说）
            doc, open_exc = None, exc
    if doc is None:
        print(f"[content] PDF 打不开 {p}: {open_exc!r}", file=sys.stderr, flush=True)
        return [], 0, _pdf_open_error(open_exc)
    try:
        with pdfium_guard.held():
            total = len(doc)
        out: list[tuple[int, str]] = []
        got = 0
        for i in range(min(total, max_pages)):
            with pdfium_guard.held():     # 一页一段
                page = doc[i]
                try:
                    tp = page.get_textpage()
                    try:
                        text = page_text(tp)
                    finally:
                        tp.close()
                finally:
                    page.close()
            out.append((i + 1, text))
            got += len(text)
            if max_chars and got >= max_chars:
                break
        return out, total, ""
    finally:
        with pdfium_guard.held():
            pdfium_guard.close_quietly(doc)


def _pdf_open_error(exc: Exception) -> str:
    """打不开 PDF 的中文原因。异常类名只进日志（铁律 6）。"""
    text = str(exc).lower()
    if "password" in text or "encrypt" in text:
        # 铁律 12：只说原因（同 pdf_classify），「先用 Acrobat / WPS 去掉口令再放进来」删了
        return "这份 PDF 有打开口令，读不了。"
    return "这份 PDF 打不开——可能没传完、已损坏，或者加了打开口令。"


def _fill_pdf_text(p: Path, out: Content, cfg: dict, pages: list[tuple[int, str]],
                   got: Sniff) -> None:
    """有文字层的页：文字 + （只对 pdf_text）pdfplumber 划出来的表。"""
    from bll.dwg.pdf_vector import _looks_cid_broken  # noqa: PLC2701 - 同仓，共用同一套判据

    broken = [i for i, t in pages if t.strip() and _looks_cid_broken(t)]
    if broken:
        out.flags.append(f"第 {_page_list(broken)} 页的字体缺编码表，抽出来是乱码，"
                         "这几页的文字不可信")        # 铁律 12：不接「把它们截图之后单独放进来」

    # **划不划表看这几页有没有文字层，不看整份判成了什么**（2026-09-16 对抗式复核查出）：
    # 整份的 `got.kind` 由 `classify_pdf` **只看第 1 页**定下来，于是第 1 页是扫描页 /
    # 空白页 / 整页底图时，后面真正的合同正文页一张表都不划——而这条划表正是为了
    # 挡住「只抽纯文字层会把表格的行边界拼没」（本文件头有留档，真实合同上实测过）。
    # 实测：同一页单独放进来划出 12×8，拼在一张扫描页后面就是 0 张。
    # 要挡的只有矢量图纸（pdfplumber 在那上面有 89 秒的记录）。
    tables, tilted = (_pdf_tables(p, cfg, [i for i, _t in pages])
                      if got.kind != "pdf_vector" else ({}, {}))
    chunks: list[str] = []
    for i, text in pages:
        if not text.strip():
            continue
        chunks.append(f"【第 {i} 页】\n{text.rstrip()}")
        for k, grid in enumerate(tables.get(i, []), start=1):
            out.grids.append((f"第{i}页表{k}", grid))
            body = "\n".join("\t".join(cell for cell in row) for row in grid)
            chunks.append(f"【第 {i} 页 · 表 {k}（列已经按版面对齐，以这一份为准）】\n{body}")
    text, clipped = _clip_text("\n".join(chunks), cfg)
    out.text = text
    out.truncated = out.truncated or clipped
    if clipped:
        out.flags.append("文字超过了一次能发出去的上限，后面的内容没有进来")
    if out.grids:
        out.flags.append(f"这份 PDF 上划出了 {len(out.grids)} 张表，列与行已经按版面对齐")
    if tilted:
        # **这句断言只对正立的页成立**，所以躺着 / 倒着的页一张表都不划，并且说出来
        # （2026-09-18 erpf-55 实测报出、本会话用 /Rotate 四向复验）。
        sideways = sorted(i for i, how in tilted.items() if how == "sideways")
        flipped = sorted(i for i, how in tilted.items() if how == "flipped")
        if sideways:
            # 铁律 12：两句都只说结果与原因，「先把方向转正再放进来」那半句删了
            out.flags.append(f"第 {_page_list(sideways)} 页的内容是横躺着的，按版面划出来的表会"
                             "整张转置（行列对调），所以这几页没有划表——纯文字那一份是好的")
        if flipped:
            out.flags.append(f"第 {_page_list(flipped)} 页的内容是倒过来的（上下颠倒），"
                             "这几页没有划表，而且连纯文字都是逐字倒着抽出来的"
                             "（93395.15 会变成 51.59339）——这几页的内容一概不可信")


def _pdf_tables(p: Path, cfg: dict,
                page_nos: list[int]) -> tuple[dict[int, list[list[list[str]]]], dict[int, str]]:
    """用 pdfplumber 逐页划表。**只给 pdf_text 用**（矢量图纸上它有 89 秒的记录）。

    返回 `(逐页的表, 逐页不正的朝向)`。划不出来就返回空——那不是错，很多 PDF 本来就没有表格线。

    **页面不正立的一张都不划**（2026-09-18 erpf-55 实测报出，本会话用同一份真实合同
    造 /Rotate 0/90/180/270 四向复验）：
    - 躺着（90 / 270）：划出来的表**整张转置**（正立 12×8 → 8×18），行列对调；
    - 倒置（180）：形状看着正常（仍是 12×8），但**每一格的字符串逐字倒读**
      （`93395.15` → `51.59339`、`0.00` → `00.0`）。
    要命的地方在于 `ai_convert.check_numbers` 那道防幻觉闸门**拦不住**：倒过来那串本来
    就在 `Content.text` 里（它就是原文抽出来的），回查必然命中——正是 CLAUDE.md 写明的
    盲区「数字回查证明不了行列对不对」。而 `_fill_pdf_text` 原先**无条件**给这几张表贴
    「列与行已经按版面对齐，以这一份为准」，等于模块把没校验过的东西标成权威交给 AI
    （铁律 1 的反面）。所以不正的页不划表、并如实说为什么。

    判据取 pdfplumber 看到的字符朝向（**已经应用过 `/Rotate`**，所以人在预览里把方向转正
    之后这里自然就放行，与「转换前确认方向」那条改动咬合，不是两套判据）：
    `upright=False` 占多数 = 躺着；`upright` 为真但字符矩阵的 a/d 为负 = 倒置。
    `page.chars` 与 `extract_tables` 共享同一份对象缓存，所以这一判几乎不花钱（实测 87ms/页，
    与随后的划表共用）。
    """
    pdf_cfg = cfg.get("pdf") or {}
    if not bool(pdf_cfg.get("tables", True)):
        return {}, {}
    cap = int(pdf_cfg.get("max_table_pages", 20))
    wanted = set(page_nos[:cap])
    out: dict[int, list[list[list[str]]]] = {}
    tilted: dict[int, str] = {}
    try:
        import pdfplumber
    except ImportError:
        return {}, {}
    clips = _CellClips(p)
    try:
        with pdfplumber.open(str(p)) as pdf:
            for i, page in enumerate(pdf.pages, start=1):
                if i not in wanted:
                    continue
                how = _page_tilt(page)
                if how:
                    tilted[i] = how
                    continue
                for raw in _page_tables(page, i, clips):
                    grid = [[_cell_text(c) for c in row] for row in raw]
                    grid = [r for r in grid if any(c for c in r)]
                    if len(grid) >= 2 and len(grid[0]) >= 2:
                        out.setdefault(i, []).append(grid)
    except Exception as exc:  # noqa: BLE001 - 划不出表不该让整份读取失败
        print(f"[content] pdfplumber 划表失败 {p}: {exc!r}", file=sys.stderr, flush=True)
        return {}, {}
    finally:
        clips.close()
    return out, tilted


def _cell_text(cell) -> str:
    """pdfplumber 交回的一格 → 一行字。格里折了行原先一律换成空格，折到下一行的编号中间就多一个空格
    （2026-12-14 ReportServer.pdf：「GL01b-01-07/SQZS- LWDBL-05」「图号：BLJG-GLV- 02-a」，这几张表是标着「以这一份为准」
    交给模型的）。行尾是紧贴在字母 / 数字后面的「-」、下一行以字母 / 数字起头的，照 pdfium 认行尾断字的口径
    （`_PDFIUM_HYPHEN`）直接接上；别的折行照旧换成空格。"""
    import re

    if cell is None:
        return ""
    text = re.sub(r"(?<=[0-9A-Za-z])-[ \t]*\n[ \t]*(?=[0-9A-Za-z])", "-", str(cell))
    return text.replace("\n", " ").strip()


# ---- 被裁进一格的字（2026-11-09 武清员工尺寸表，第二轮 pdf2）
#
# Excel 打 PDF 时，一格装不下的字（合并格里的长配置「12弯钢化Low-e+12Ar+…（双中空全超白玻璃)」）照样整串写进内容流，
# 只给冒出格子的那几个字套一个**裁剪框**（就是那一格），所以纸上看不见它们。pdfplumber 不看裁剪框、只按每个字的中心分格：
# 开头的「1」中心落在表的左边线外面，整个丢掉（「12弯钢化」读成「2弯钢化」，厚度错了）；结尾的「)」中心落进右边编号那一格
# （「)示范区1F-立面玻璃6」「)\n玻璃-17」）。根子是**没看裁剪框**，修法就照 PDF 自己说的：一个字的裁剪框正好是一格，它就是
# 那一格的字（`_CellClips` 问 pdfium 每个字的裁剪框，`_move_into_clip_cells` 归格）。
# 只在一张表里真有字压着格子线（字框越过它那一格的左右边、或一头在表外）时才去问 pdfium（`_cut_at_cells`），别的表照旧交给
# pdfplumber 自己划（`Table.extract`），一个字都不变；裁剪框不是一格那么大的（整页、整张表的裁剪框）不动。
# 不能按「连着写的一串字」整串搬：这份 PDF 里每个字都是单独的文字对象，「)」和后面「示范区…」之间还叠了 0.2 pt，
# 连串必把编号整串搬进配置那一格（复核时实测过）。

#: 字框越过它那一格的左右边（或表的外框）超过字宽 / 字号的这么多，才算压着格子线
_CUT_MARGIN = 0.05
#: 裁剪框四边各放宽这么多 pt 还套得进某一格，才算「裁进了那一格」（pdfplumber 的格子边按线的位置吸附过，差零点几）
_CLIP_TOL = 2.0
#: 两边按内容流的先后逐字对上时，至少要有这么多对、其中这么多原点差一样，才认这一页对上了
_CLIP_PAIRS_MIN = 8
_CLIP_PAIRS_SHARE = 0.6


def _page_tables(page, page_no: int, clips: "_CellClips") -> list:
    """这一页划出的表（同 `page.extract_tables()` 的样子：每格一个字串，合并格空出来的位置是 None）。
    有字被裁进一格的表按裁剪框归格（见上面那一段），别的表原样交给 pdfplumber。"""
    from pdfplumber.table import TableSettings

    tset = TableSettings.resolve(None)
    kwargs = dict(tset.text_settings or {})
    out: list = []
    state: dict = {}
    for table in page.find_tables(tset):
        try:
            grid = _clipped_grid(table, page, page_no, clips, kwargs, state)
        except Exception as exc:  # noqa: BLE001 - 归格这一步出错就照 pdfplumber 原样划，别把整份的表都丢了
            print(f"[content] 第 {page_no} 页按裁剪框归格没成: {exc!r}", file=sys.stderr, flush=True)
            grid = None
        out.append(grid if grid is not None else table.extract(**kwargs))
    return out


def _clipped_grid(table, page, page_no: int, clips: "_CellClips", kwargs: dict, state: dict):
    """这张表有字被裁进一格、而且真挪了字时按裁剪框重拼的格子；不用重拼回 None（调用方照 pdfplumber 原样划）。
    `state` 同一页几张表共用（这一页的字、问到的裁剪框只取一次）。"""
    if "chars" not in state:
        state["chars"] = list(page.chars or [])
    chars = state["chars"]
    rows = table.rows
    where = _char_cells(chars, rows, table.bbox)
    if not _cut_at_cells(chars, where, rows, table.bbox):
        return None
    if "clips" not in state:
        state["clips"] = clips.of_page(page, page_no, chars)
    if not state["clips"] or not _move_into_clip_cells(where, rows, state["clips"]):
        return None
    return _cell_texts(chars, where, rows, kwargs)


def _char_cells(chars: list, rows, tbox) -> list:
    """每个字落在哪一格 (行, 列)，不在表里是 None。判法同 pdfplumber `Table.extract`：字框中心，先看那一行的外框、
    再看格子，左闭右开——没被挪过的字分到哪一格与 pdfplumber 一模一样。"""
    tx0, ttop, tx1, tbottom = tbox
    table_rows = [(row.bbox, [(c, cell) for c, cell in enumerate(row.cells) if cell is not None]) for row in rows]
    out: list = []
    for ch in chars:
        h = (ch["x0"] + ch["x1"]) / 2
        v = (ch["top"] + ch["bottom"]) / 2
        at = None
        if tx0 <= h <= tx1 and ttop <= v <= tbottom:
            for r, (rb, cells) in enumerate(table_rows):
                if not (rb[0] <= h < rb[2] and rb[1] <= v < rb[3]):
                    continue
                for c, cell in cells:
                    if cell[0] <= h < cell[2] and cell[1] <= v < cell[3]:
                        at = (r, c)
                        break
                if at is not None:
                    break
        out.append(at)
    return out


def _cut_at_cells(chars: list, where: list, rows, tbox) -> bool:
    """这张表里有没有字压着格子线：字框越过它那一格的左右边，或者中心在表外、字框却压着表的左右外框（行在表的上下范围里）。"""
    cell_of = {(r, c): cell for r, row in enumerate(rows) for c, cell in enumerate(row.cells) if cell is not None}
    for ch, at in zip(chars, where):
        if not str(ch.get("text") or "").strip():
            continue
        pad = _CUT_MARGIN * max(ch["x1"] - ch["x0"], float(ch.get("size") or 0.0))
        if at is None:
            v = (ch["top"] + ch["bottom"]) / 2
            if tbox[1] <= v <= tbox[3] and ch["x1"] > tbox[0] + pad and ch["x0"] < tbox[2] - pad:
                return True
            continue
        cell = cell_of[at]
        if ch["x0"] < cell[0] - pad or ch["x1"] > cell[2] + pad:
            return True
    return False


def _move_into_clip_cells(where: list, rows, clip_of: dict) -> int:
    """裁剪框正好套得进某一格的字归到那一格（`where` 就地改）。返回挪了几个字。"""
    cells = [((r, c), cell) for r, row in enumerate(rows) for c, cell in enumerate(row.cells) if cell is not None]
    home_of: dict = {}
    moved = 0
    for k, rect in clip_of.items():
        if k >= len(where):
            continue
        key = tuple(round(float(v), 1) for v in rect)
        if key not in home_of:
            home_of[key] = next((at for at, cell in cells
                                 if rect[0] >= cell[0] - _CLIP_TOL and rect[1] >= cell[1] - _CLIP_TOL
                                 and rect[2] <= cell[2] + _CLIP_TOL and rect[3] <= cell[3] + _CLIP_TOL), None)
        home = home_of[key]
        if home is not None and where[k] != home:
            where[k] = home
            moved += 1
    return moved


def _cell_texts(chars: list, where: list, rows, kwargs: dict) -> list:
    """按 `where` 分好的字拼出每一格（拼字同 pdfplumber `Table.extract`：`utils.extract_text`，字照页面上的先后交）。"""
    from pdfplumber import utils as plumb_utils

    buckets: dict = {}
    for ch, at in zip(chars, where):
        if at is not None:
            buckets.setdefault(at, []).append(ch)
    grid: list = []
    for r, row in enumerate(rows):
        line: list = []
        for c, cell in enumerate(row.cells):
            if cell is None:
                line.append(None)
                continue
            got = buckets.get((r, c))
            line.append(plumb_utils.extract_text(got, **kwargs) if got else "")
        grid.append(line)
    return grid


class _CellClips:
    """按需开一次 pdfium，问某一页每个字的裁剪框，换成 pdfplumber 那一页的坐标（只认没转过的页、横着写的字）。

    两边按内容流的先后逐字对上，取出现最多的原点差（页面的 MediaBox 不在原点时两边差一个常数），再按「字 + 原点」配对；
    对不上的字不给裁剪框（照 pdfplumber 原样分格）。pdfium 的每一句都在锁里（`bll/pdfium_guard`），一页一段。"""

    def __init__(self, path: Path) -> None:
        self.path = Path(str(path))
        self.doc = None
        self.failed = False

    def close(self) -> None:
        if self.doc is None:
            return
        from bll import pdfium_guard

        with pdfium_guard.held():
            pdfium_guard.close_quietly(self.doc)
        self.doc = None

    def of_page(self, page, page_no: int, chars: list) -> dict:
        """{pdfplumber 那一页 `chars` 里的下标: (x0, top, x1, bottom) 裁剪框}。问不到就是空的。"""
        if self.failed or int(getattr(page, "rotation", 0) or 0) % 360:
            return {}
        try:
            glyphs = self._glyphs(page_no)
        except Exception as exc:  # noqa: BLE001 - 问不到裁剪框就照 pdfplumber 原样分格
            print(f"[content] 问 {self.path.name} 第 {page_no} 页的裁剪框没成: {exc!r}", file=sys.stderr, flush=True)
            self.failed = True
            return {}
        try:
            return _match_clips(page, chars, glyphs)
        except Exception as exc:  # noqa: BLE001 - 配不上就照 pdfplumber 原样分格
            print(f"[content] {self.path.name} 第 {page_no} 页的裁剪框配不上: {exc!r}", file=sys.stderr, flush=True)
            return {}

    def _glyphs(self, page_no: int) -> list:
        """pdfium 那边这一页每个字：(字, 原点 x, 原点 y, 裁剪框 (左, 下, 右, 上) 或 None)，页面坐标、y 向上。"""
        import ctypes

        import pypdfium2 as pdfium
        import pypdfium2.raw as raw

        from bll import pdfium_guard

        out: list = []
        with pdfium_guard.held():
            if self.doc is None:
                self.doc = pdfium.PdfDocument(str(self.path))
            if not 1 <= page_no <= len(self.doc):
                return out
            page = self.doc[page_no - 1]
            try:
                textpage = page.get_textpage()
                try:
                    x, y = ctypes.c_double(), ctypes.c_double()
                    fx, fy = ctypes.c_float(), ctypes.c_float()
                    seen: dict = {}
                    for i in range(int(textpage.count_chars())):
                        if i and i % 4096 == 0:
                            pdfium_guard.breathe()
                        if raw.FPDFText_IsGenerated(textpage.raw, i) == 1:
                            continue
                        code = char_code(raw, textpage.raw, i)
                        if not code or chr(code).isspace():
                            continue
                        if not raw.FPDFText_GetCharOrigin(textpage.raw, i, ctypes.byref(x), ctypes.byref(y)):
                            continue
                        obj = raw.FPDFText_GetTextObject(textpage.raw, i)
                        oid = ctypes.cast(obj, ctypes.c_void_p).value if obj else None
                        if oid is None:
                            rect = None
                        elif oid in seen:
                            rect = seen[oid]
                        else:
                            rect = seen[oid] = _clip_rect(raw, obj, fx, fy)
                        out.append((chr(code), float(x.value), float(y.value), rect))
                finally:
                    textpage.close()
            finally:
                page.close()
        return out


def _clip_rect(raw, obj, fx, fy):
    """在锁里调：一个页面对象的裁剪框（各条裁剪路径外框的交集，页面坐标、y 向上）；没有裁剪返回 None。
    裁剪路径归页面所有，不用自己释放（pdfium 文档：FPDFPageObj_GetClipPath 交回的句柄关页时一起收）。"""
    import ctypes

    clip = raw.FPDFPageObj_GetClipPath(obj)
    if not clip:
        return None
    box = None
    for pi in range(int(raw.FPDFClipPath_CountPaths(clip))):
        xs: list = []
        ys: list = []
        for si in range(int(raw.FPDFClipPath_CountPathSegments(clip, pi))):
            seg = raw.FPDFClipPath_GetPathSegment(clip, pi, si)
            if seg and raw.FPDFPathSegment_GetPoint(seg, ctypes.byref(fx), ctypes.byref(fy)):
                xs.append(float(fx.value))
                ys.append(float(fy.value))
        if not xs:
            continue
        one = (min(xs), min(ys), max(xs), max(ys))
        box = one if box is None else (max(box[0], one[0]), max(box[1], one[1]),
                                       min(box[2], one[2]), min(box[3], one[3]))
    return box


def _match_clips(page, chars: list, glyphs: list) -> dict:
    """pdfium 的字配上 pdfplumber 的字（同一个字、原点差一个常数），把裁剪框换成 pdfplumber 的坐标。"""
    from collections import Counter

    mine: list = []
    for k, ch in enumerate(chars):
        text = str(ch.get("text") or "")
        m = ch.get("matrix")
        if len(text) != 1 or text.isspace() or not m or len(m) < 6:
            continue
        if abs(float(m[1])) > 1e-6 or abs(float(m[2])) > 1e-6 or float(m[0]) <= 0 or float(m[3]) <= 0:
            continue                                   # 只认横着写、没转过的字
        mine.append((k, text, float(m[4]), float(m[5])))
    theirs = [g for g in glyphs if len(g[0]) == 1]
    if not mine or not theirs:
        return {}
    # 两边按内容流的先后逐字对上（往前看几个字，跳过一边多出来的），数原点差
    diffs: Counter = Counter()
    i = j = 0
    while i < len(mine) and j < len(theirs) and sum(diffs.values()) < 400:
        if mine[i][1] == theirs[j][0]:
            diffs[(round(mine[i][2] - theirs[j][1], 1), round(mine[i][3] - theirs[j][2], 1))] += 1
            i += 1
            j += 1
            continue
        ahead = next((d for d in range(1, 6) if j + d < len(theirs) and theirs[j + d][0] == mine[i][1]), 0)
        if ahead:
            j += ahead
        else:
            i += 1
    pairs = sum(diffs.values())
    if pairs < _CLIP_PAIRS_MIN:
        return {}
    (dx, dy), n = diffs.most_common(1)[0]
    if n < _CLIP_PAIRS_SHARE * pairs:
        return {}
    index: dict = {}
    for text, ox, oy, rect in theirs:
        if rect is not None:
            index.setdefault((text, round(ox + dx, 1), round(oy + dy, 1)), (ox, oy, rect))
    height = float(page.height)
    mb_x0, mb_top = (float(v) for v in page.mediabox[:2])
    out: dict = {}
    for k, text, e, f in mine:
        hit = None
        for ex in (0.0, -0.1, 0.1):
            for fy in (0.0, -0.1, 0.1):
                hit = index.get((text, round(e + ex, 1), round(f + fy, 1)))
                if hit is not None:
                    break
            if hit is not None:
                break
        if hit is None:
            continue
        ox, oy, (cl, cb, cr, ct) = hit
        # 裁剪框相对这个字的原点，搬到 pdfplumber 那个字的原点上，再换成 pdfplumber 的坐标（x 加 MediaBox 左边、y 从上往下量）
        x0 = e + (cl - ox) + mb_x0
        x1 = e + (cr - ox) + mb_x0
        top = (height - (f + (ct - oy))) + mb_top
        bottom = (height - (f + (cb - oy))) + mb_top
        if x0 < x1 and top < bottom:
            out[k] = (x0, top, x1, bottom)
    return out


def _page_tilt(page) -> str:
    """这一页的字符朝向：""（正立）/ "sideways"（横躺）/ "flipped"（上下颠倒）。

    判不出来一律当正立——**这道判据只用来收回一句断言，不该反过来把好页子拦掉**。
    """
    try:
        chars = page.chars or []
    except Exception as exc:                # noqa: BLE001 - 读不了就当正立
        print(f"[content] 读不出第 {getattr(page, 'page_number', '?')} 页的字符: {exc!r}",
              file=sys.stderr, flush=True)
        return ""
    if len(chars) < 8:                      # 字太少判不准（页码、水印那种）
        return ""
    half = len(chars) / 2.0
    if sum(1 for c in chars if not c.get("upright")) > half:
        return "sideways"
    # 倒置的页 `upright` 仍是真（字还是横着写的，只是整页转了 180 度），
    # 要看矩阵：(a, b, c, d) 里 a 与 d 同时为负
    flipped = 0
    for c in chars:
        m = c.get("matrix") or (1, 0, 0, 1, 0, 0)
        if len(m) >= 4 and m[0] < 0 and m[3] < 0:
            flipped += 1
    return "flipped" if flipped > half else ""


def _fill_pdf_images(p: Path, out: Content, cfg: dict, page_nos: list[int],
                     max_pages: int) -> None:
    """没有文字层的页：渲染成 PNG 交给视觉模型。"""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return
    pdf_cfg = cfg.get("pdf") or {}
    dpi = float(pdf_cfg.get("render_dpi", 200))
    max_px = int(pdf_cfg.get("max_render_pixels", 40_000_000))
    from bll import pdfium_guard

    # 每一页渲染各是锁里的一段（bll/pdfium_guard）；PNG 编码在段外做
    with pdfium_guard.held():
        try:
            doc = pdfium.PdfDocument(str(p))
        except Exception:  # noqa: BLE001 - 上面抽文字层时已经说过原因
            doc = None
    if doc is None:
        return
    try:
        for no in page_nos[:max_pages]:
            with pdfium_guard.held():     # 开页一段（稠密的页解析内容流就要零点一秒）
                page = doc[no - 1]
            with pdfium_guard.held():     # 渲染一段
                try:
                    image = _render_page(page, dpi, max_px)
                finally:
                    page.close()
            data = _png_of(image)
            if data:
                out.images.append(data)
    finally:
        with pdfium_guard.held():
            pdfium_guard.close_quietly(doc)


def _render_page(page, dpi: float, max_px: int):
    """渲一页成 PIL 图（**在 `pdfium_guard.held()` 里调**）。页框特别大时自动降倍数，
    别渲出一张谁也打不开的巨图。渲不出返回异常对象（日志在段外由 `_png_of` 写）。"""
    from bll import pdfium_guard

    scale = dpi / 72.0
    width, height = page.get_size()
    px = (width * scale) * (height * scale)
    if max_px and px > max_px:
        scale *= (max_px / px) ** 0.5
    try:
        return pdfium_guard.render_pil(page, scale=scale)
    except Exception as exc:  # noqa: BLE001 - 细节进日志（段外）
        return exc


def _png_of(image) -> bytes:
    """`_render_page` 的结果 → PNG 字节（不碰 pdfium，锁外做）。渲不出 / 编不出返回空字节。"""
    try:
        if isinstance(image, Exception):
            raise image
        buf = io.BytesIO()
        image.convert("RGB").save(buf, format="PNG")
        return buf.getvalue()
    except Exception as exc:  # noqa: BLE001 - 细节进日志
        print(f"[content] 渲染这一页失败: {exc!r}", file=sys.stderr, flush=True)
        return b""


# ---------------------------------------------------------------- 图片 / 图纸

def _read_image(p: Path, out: Content, cfg: dict) -> None:
    out.fmt = "image"
    data = p.read_bytes()
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            if im.format not in ("JPEG", "PNG"):
                # 视觉接口只收 jpeg/png；多帧的取第一帧（转之前先照 EXIF 摆正：转成 PNG 之后方向那一格就没了）
                from PIL import ImageOps

                buf = io.BytesIO()
                ImageOps.exif_transpose(im).convert("RGB").save(buf, format="PNG")
                data = buf.getvalue()
        # 照片带 EXIF 方向的照它摆正（2026-10-14）：交给视觉模型的那张原先是躺着的，而「图片转 CAD」那条路
        # 走 cv2 会照 EXIF 摆正——同一张照片两条路方向不一致（CLAUDE.md 2026-09-18 记过的已知项）
        from bll.formats.auto_orient import exif_upright

        data = exif_upright(data)
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
        print(f"[content] 图片读不了 {p}: {exc!r}", file=sys.stderr, flush=True)
        out.note = "这张图片打不开（格式损坏，或者根本不是图片）。"
        return
    out.images.append(data)
    out.pages = 1
    out.ok = True
    out.method = "读图片"
    out.note = "一张图片"


def _read_drawing(p: Path, out: Content, cfg: dict, *, automatic: bool = False, learn: bool = False,
                  should_stop=None) -> None:
    """图纸：图上文字 + 模块整理的玻璃清单与每张小图（2026-09-21）。

    此前只给图上散着的文字。真实编号图的 194 片玻璃全在图纸空间布局里、一条都没读到；
    读到了也是 900 多条散文字，模型要自己猜哪几条是一片。现在一次解析读全
    （`service.open_drawing_full`），文字后面接上 `drawing_sheets.digest_lines` 整理好的
    「玻璃编号 | 数量 | 宽 | 高 | 配置 | 加工图号 | 所在小图」，**第一行就写着是模块读出、未经核对**。
    """
    from bll.dwg.service import open_drawing_full

    out.fmt = "drawing"
    max_mb = 0.0
    if automatic:
        from bll.drawings import auto_read_limits

        max_mb = float(auto_read_limits().get("max_dxf_mb") or 0)
    read = open_drawing_full(p, max_dxf_mb=max_mb, keep_doc=learn)
    if learn and read.doc is not None:
        # 程序什么都没读出来的图：让模型读这张图的约定、程序核过照着读（`bll/dwg/convention_learn`，2026-11-28）
        try:
            from bll.dwg import convention_learn, conventions

            if conventions.blank(read):
                convention_learn.learn(read, read.ezdoc, name=p.name, src=str(p), should_stop=should_stop)
        except Exception as exc:  # noqa: BLE001 - 学不成：这一份照旧
            print(f"[content] 读 {p.name} 的约定出错：{exc!r}", file=sys.stderr, flush=True)
        read.ezdoc = None               # 文档用完就放（一份大图纸解析出来几百 MB）
    if read.doc is None:
        # **转换刚失败过就别再转一遍**（2026-10-04 卡顿排查）：原先这里退回 `open_any_drawing(p)`，
        # 对 DWG 它会再叫一次转换器（一次最长 180 秒，还可能再按审核修复补一枪），换来的是同一句失败。
        # DWG 只取版本号与缩略图那份说明（不转换），失败原因用 open_drawing_full 已经给的那句；
        # DXF 本身坏了也不再读第二遍。
        texts = []
        warnings = [read.why] if read.why else []
        note_when_empty = read.why
        # 只在**转换本身没成**（没拿到 DXF）时才取「转成 DXF 那一步没成」那份说明。转成了而 DXF
        # 打不开 / 超过上限，原因就是 read.why——再接「转换没成」+ 通道说明就是两句假话（复核 2026-10-04）。
        if _is_dwg_file(p) and not read.dxf_path:
            from bll.drawings import open_any_drawing

            drawing = open_any_drawing(p, fmt="dwg", convert_dwg=False)
            note_when_empty = drawing.note or read.why     # 「转成 DXF 那一步没成」+ channel_hint
            warnings += [w for w in (drawing.warnings or []) if w not in warnings]
    else:
        texts = [str(t.text) for t in read.doc.texts if str(t.text or "").strip()]
        note_when_empty = "这份图纸里没读出文字（天正代理实体或纯线条图）。"
        warnings = list(read.doc.warnings or [])

    from bll.formats.drawing_sheets import digest_lines

    digest = digest_lines(read) if read.doc is not None else []
    # 整理好的清单摆在**前面**、散文字在后面：文字超长被截的是尾巴，而拿图去填合同时最要紧的
    # 正是清单那几行（编号 / 数量 / 宽高 / 配置）——2026-09-22 用户「CAD 里面的信息很多是要写进合同的」
    text = "\n".join(digest)
    if texts:
        text = (text + "\n\n" if text else "") + "【图上的文字（散着的标注，按读到的顺序）】\n" + "\n".join(texts)
    out.text, out.truncated = _clip_text(text, cfg)
    out.ok = bool(texts or digest)
    out.method = "读图纸里的文字实体（TEXT / MTEXT / 块属性，含图纸空间布局）+ 模块按块属性 / 轮廓整理的玻璃清单"
    bits = []
    if texts:
        bits.append(f"图纸里读出 {len(texts)} 条文字")
    if read.pieces is not None and read.pieces.ok:
        bits.append(f"整理出 {len(read.pieces.pieces)} 种玻璃编号共 {read.pieces.total_qty} 片")
    if read.sheets is not None and read.sheets.sheets:
        bits.append(f"切出 {len(read.sheets.sheets)} 张小图")
    fx = getattr(read, "features", None)
    if fx is not None and getattr(fx, "ok", False):
        bits.append(fx.note)
        out.features = fx
    frames = getattr(read, "frames", None)
    if frames is not None and getattr(frames, "ok", False):
        out.frame_strips = frames
    out.note = "，".join(bits) if bits else note_when_empty
    if texts:
        out.flags.append("图纸上的文字是散着的标注，本来就不是一张表")
    if digest:
        out.flags.append("开头那段「玻璃清单 / 每张小图」是程序从块属性与轮廓里读出来的")
    out.flags.extend(w for w in warnings if w not in out.flags)


def _is_dwg_file(p: Path) -> bool:
    try:
        with open(str(p), "rb") as f:
            return f.read(6).startswith(b"AC10")
    except OSError:
        return False


def first_page_png(path: str | Path) -> tuple[bytes, str]:
    """一份文件 → 第一页（张）PNG 字节。给「图片转 CAD」那两条吃 PDF 用。

    **一律渲染第 1 页**，不再去 PDF 里抠最大的那张内嵌图——2026-09-16 实测那样会把
    合同里那枚倒着的公章、价格表里的车间照片当成「第一页」发出去。
    """
    p = Path(str(path))
    got = sniff(p)
    if got.kind == "image":
        c = Content(path=str(p))
        _read_image(p, c, _cfg())
        if not c.images:
            return b"", c.note or "这张图片打不开。"
        return c.images[0], ""
    if not got.is_pdf:
        return b"", got.why or f"「{p.name}」不是图片，也不是 PDF。"
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return b"", "这台机器缺少 pypdfium2，读不了 PDF。"
    from bll import pdfium_guard

    pdf_cfg = _cfg().get("pdf") or {}
    # 开文档、开第 1 页、渲染、关各是锁里的一段（bll/pdfium_guard）：稠密图纸上开页与渲染
    # 各要零点一到零点二秒，并成一段界面线程就得多等一倍；PNG 编码在段外做
    open_exc = image = page = None
    empty = False
    with pdfium_guard.held():
        try:
            doc = pdfium.PdfDocument(str(p))
        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话（下面说）
            doc, open_exc = None, exc
    if doc is None:
        print(f"[content] PDF 打不开 {p}: {open_exc!r}", file=sys.stderr, flush=True)
        return b"", _pdf_open_error(open_exc)
    try:
        with pdfium_guard.held():
            if not len(doc):
                empty = True
            else:
                page = doc[0]
        if page is not None:
            with pdfium_guard.held():
                image = _render_page(page, float(pdf_cfg.get("render_dpi", 200)),
                                     int(pdf_cfg.get("max_render_pixels", 40_000_000)))
    finally:
        with pdfium_guard.held():
            pdfium_guard.close_quietly(page, doc)
    if empty:
        return b"", "这份 PDF 没有页面。"
    data = _png_of(image)
    if not data:
        return b"", "这份 PDF 的第一页渲染不出来。"
    return data, ""
