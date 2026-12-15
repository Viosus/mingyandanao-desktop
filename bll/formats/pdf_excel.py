"""PDF → 一模一样的 Excel（2026-10-13 用户：「加一个功能，把pdf转成一模一样的excel，格式字体等等都一样」）。

定位
----
整理页「转 Excel」第二个框里的「照原样排版」。**有文字层的页不经过模型**：PDF 里存的就是每个字在哪、
用什么字体、多大、多粗，每条线在哪、多粗——照着搬进 Excel 是换一种存法，不是识别（同 `bll/dwg/pdf_vector`
那条「唯一不用猜的」）。所以数字一个都不会读错：格子里的字就是 PDF 文字层里的字。
**扫描页**（整页是一张图）没有字可搬，交给 `pdf_excel_scan`：程序找格子线与每一行字的位置，视觉模型逐行认字
（2026-10-13 第二版，用户：「其实是需要视觉模型参与，然后扒出上面的所有文字和排版格式的」）。

怎么搬
------
1. **读**（pdfium，全程在 `bll/pdfium_guard` 的锁里按段拿，长循环里 `breathe()`）：
   - 字：文字页逐字取字、宽松字框（按字宽与上下留白算的那个框，不是墨迹框）、字号、字体名、粗细、颜色、走向；
     **假粗体**——Excel 打 PDF 时宋体没有粗体字形，是用「描边 + 填充」画出来的（渲染模式 2），
     字体名照旧是 SimSun，光看名字认不出来，要看那个字所在文字对象的渲染模式（`samples/` 那份金昌达合同实测：
     宋体 1068 个字里 628 个是这么画的）。隐形字（渲染模式 3，扫描件上的 OCR 层）不搬。
   - 线：路径对象里横平竖直的那几段；**Excel 打出来的格子线大多是填充的细长矩形**（0.96pt 高），按细矩形认成线；
     大块非白的填充认成格子底色。曲线、斜线画不进格子，数出来说一声。
   - 图：图片对象（红章、logo）按它在页上的位置与大小原样贴；**盖住半页以上的底图不贴**——Excel 的图浮在
     格子上面，贴进去会把字盖住——说一声。
2. **排**（纯算术）：
   - 字按「同一条基线、挨着」连成一段；两字之间空出超过 `gap_em` 个字宽、或者中间隔着一条竖线，就分成两段；
   - 一段字四面都有线围着 = 在一个格子里：这个格子只有它一段、又不比一行字高多少时整格合并，左中右、上中下
     按它在格子里的位置定；格子里不止一段时每一段各占一块（保住每一行的上下位置与缩进）；
   - 不在格子里的字（标题、落款）各占一块，从它的起点往右合并到盖住它为止，不越过竖线与别的字；
   - 列边界 = 竖线的位置 + 每段字的起点；行边界 = 横线的位置 + 每段字的上下沿（各留一点空，Excel 才画得下）；
     挨得近的边界并成一条（线的位置说了算）；
   - 列宽、行高按 PDF 上的尺寸换成 Excel 的单位；格子线照线的粗细画边框，没有线的地方不画，网格线关掉；
   - 纯数字存成数字并照原样的小数位设格式（「610.00」显示还是 610.00，也能求和）；超过 11 位的整数、
     带前导零的照文字存（Excel 会把前者变成科学计数法、把后者的 0 吃掉）；
   - 一段字里换了字体（「需方：」宋体、合同号 Times 粗体）就用 Excel 的富文本，一格里几种字照原样；
   - 扫描页另有几条（2026-11-02 对着原格式转换组1 厂里自己的 Excel 校的，`docs/claude/阶段/02-格式.md` 七之六之二）：
     同一格同一行空得不开的两截接成一段（`_join_ink_runs`）；格子外的字、往里缩的字借现成的列边界、写成单元格缩进
     （`_snap_free` / `indent_level`），不另劈细列；页码写成 Excel 的页眉页脚（`_page_number`，文字层也认）；
     划掉的字写删除线（`_Char.strike`）；整数写常规格式。
3. **打印设置照原页**：纸张大小与方向、四边留白、缩到一页；一页 PDF 一张工作表。

做不到的，说在明处（结果那句话里点名，铁律 3）
--------------------------------------------
- **扫描页**（整页是一张图、几乎没有字）：字是视觉模型认的（`GrabbedPage.vision`）；模型用不了、关着（`scan_vision`）
  或这一页没认成，照旧整页贴成一张图片，没认成的原因只进运行记录（`vision_note`）；
- **图纸页**（线段多到不像表格，`max_rules_per_page`）：同样整页贴图；
- **字码抽不出来的字**（字体没有字码对照表，pdfium 抽出来是控制字符；生产任务单 PDF 上折行处的「-」就是）：
  照图交给视觉模型认（`_read_blind`，2026-10-15）；认不出来的、模型用不了的
  按原位置贴成透明小图——不丢、也不报「认不出几个字」（用户：「报告出来没有任何用」）；
- 曲线、斜线、圆不画；字体名照 PDF 里写的换成 Excel 认得的名字（`font_map`），本机没装那款字体时
  Excel 自己换一款相近的——这一条程序管不了。

2026-10-15 用户：「不要出现任何关于ai的工作状况的提醒文字」「检查所有页面上的提醒文字，全删」（铁律 12 延伸）：
结果那句话只说转成了什么、出到哪（只转了前几页时说几页）；「第 N 页是扫描件，字是视觉模型认的，需人工核对」、
没认出字的原因、整页贴成了图片、曲线没画、底图没贴、挤并了几处这些都不再拼上去；工作簿最后那张「说明」
（视觉模型怎么认的每一页）整张删了（`_write_vision_notes`）。每页怎么认的照记在 `GrabbedPage.vision_stats` 上。

零 Qt；有文字层的页零模型、不联网，扫描页只走 llm.yaml 的 vision 段（铁律 9）；参数在 `config/formats.yaml`
的 `pdf_excel` 段，代码层同缺省
（升级上来的机器读不到新增段那个坑）。返回 (路径, 中文说明)，不抛（铁律 6）。
"""

from __future__ import annotations

import ctypes
import io
import math
import re
import sys
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from pathlib import Path

from bll import clock, errtext

#: 登记用的单据类型。**与 `bll.formats.any_export.DOC_KIND` 一样**（交付阶段数的是 export，别改成它；用例钉着两边相等）
DOC_KIND = "converted"

#: PDF 里的字体名（去掉子集前缀与粗斜体后缀之后）→ Excel 认得的名字。大小写不分。
#: 配置里 `pdf_excel.font_map` 写的并到这上面（同名以配置为准，铁律 4）。
FONT_MAP_DEFAULT: dict[str, str] = {
    "SimSun": "宋体",
    "NSimSun": "新宋体",
    "SimHei": "黑体",
    "KaiTi": "楷体",
    "KaiTi_GB2312": "楷体",
    "FangSong": "仿宋",
    "FangSong_GB2312": "仿宋",
    "STSong": "华文宋体",
    "STKaiti": "华文楷体",
    "STFangsong": "华文仿宋",
    "STZhongsong": "华文中宋",
    "STXihei": "华文细黑",
    "MicrosoftYaHei": "微软雅黑",
    "MicrosoftYaHeiUI": "微软雅黑",
    "DengXian": "等线",
    "LiSu": "隶书",
    "YouYuan": "幼圆",
    "TimesNewRoman": "Times New Roman",
    "TimesNewRomanPS": "Times New Roman",
    "Times": "Times New Roman",
    "Arial": "Arial",
    "ArialMT": "Arial",
    "Helvetica": "Arial",
    "ArialNarrow": "Arial Narrow",
    "Arial-Black": "Arial Black",
    "ArialBlack": "Arial Black",
    "Calibri": "Calibri",
    "Cambria": "Cambria",
    "CourierNew": "Courier New",
    "CourierNewPS": "Courier New",
    "Courier": "Courier New",
    "Verdana": "Verdana",
    "Tahoma": "Tahoma",
    "Georgia": "Georgia",
    "Symbol": "Symbol",
    "Wingdings": "Wingdings",
}

DEFAULTS: dict = {
    "max_pages": 200,            # 一份最多转多少页，再多的只说一声
    "max_rules_per_page": 4000,  # 一页的线段超过这么多当图纸看，整页贴图
    "max_images_per_page": 30,   # 一页最多贴几张图（红章、logo）
    "picture_dpi": 150,          # 整页贴图时渲多清楚
    "scan_text_chars": 40,       # 整页被一张图盖住、看得见的字又少于这么多 = 扫描页
    "snap_pt": 1.5,              # 线条、边界离得这么近就并成一条（pt）
    "gap_em": 0.8,               # 同一行两个字之间空出超过几个字宽就分成两格
    "font_map": {},              # 并到 FONT_MAP_DEFAULT 上
    # 扫描页（2026-10-13 第二版）：视觉模型认字、程序找线，见 bll/formats/pdf_excel_scan
    "scan_vision": True,         # 扫描页交给视觉模型认字（关了就照旧整页贴图）
    "scan_max_edge": 2400,       # 渲扫描页的图最长边最多多少像素
    "scan_workers": 4,           # 几页一起认
    "scan_batch": 30,            # 一张清单图排几行字交给模型认
}

#: 中文字体：一个空格算半个字宽（西文字体约四分之一）。拼字串时按空出来的宽度补空格用。
_CJK_FONTS = ("宋体", "新宋体", "黑体", "楷体", "仿宋", "华文", "微软雅黑", "等线", "隶书", "幼圆")

#: 纸张：(短边, 长边) pt → openpyxl / Excel 的纸张代号
_PAPERS = (
    ((595.3, 841.9), 9),     # A4
    ((841.9, 1190.6), 8),    # A3
    ((419.5, 595.3), 11),    # A5
    ((612.0, 792.0), 1),     # Letter
    ((612.0, 1008.0), 5),    # Legal
    ((515.9, 728.5), 13),    # B5 (JIS)
    ((728.5, 1031.8), 12),   # B4 (JIS)
)

_EMU_PER_PT = 12700
#: Excel 单元格里不许有的字符（openpyxl 遇到就整份存不下）
_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
#: 打印时右边、下边多让出的余量（pt），见 `_write_sheet`
_SLACK_PT = 4.0


def _clamp_num(value, default, lo, hi, kind=float):
    try:
        v = kind(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if v != v or v < lo or v > hi:      # NaN、越界一律退回缺省
        return default
    return v


def load_params() -> dict:
    """缺省 ← `config/formats.yaml` 的 `pdf_excel` 段（读不出整段当没写）。"""
    try:
        from bll.config import load_formats_config

        cfg = (load_formats_config() or {}).get("pdf_excel") or {}
    except Exception:                    # noqa: BLE001 - 配置读坏了照缺省转，不拦
        cfg = {}
    if not isinstance(cfg, dict):
        cfg = {}
    out = dict(DEFAULTS)
    for key, lo, hi in (("max_pages", 1, 2000), ("max_rules_per_page", 10, 200000),
                        ("max_images_per_page", 0, 500), ("picture_dpi", 50, 600),
                        ("scan_text_chars", 0, 100000)):
        out[key] = _clamp_num(cfg.get(key), DEFAULTS[key], lo, hi, int)
    for key, lo, hi in (("snap_pt", 0.1, 10.0), ("gap_em", 0.1, 10.0)):
        out[key] = _clamp_num(cfg.get(key), DEFAULTS[key], lo, hi, float)
    for key, lo, hi in (("scan_max_edge", 800, 4000), ("scan_workers", 1, 8), ("scan_batch", 5, 80)):
        out[key] = _clamp_num(cfg.get(key), DEFAULTS[key], lo, hi, int)
    vision = cfg.get("scan_vision", DEFAULTS["scan_vision"])
    out["scan_vision"] = vision if isinstance(vision, bool) else DEFAULTS["scan_vision"]
    fonts = {k.lower(): v for k, v in FONT_MAP_DEFAULT.items()}
    extra = cfg.get("font_map")
    if isinstance(extra, dict):
        fonts.update({str(k).lower(): str(v) for k, v in extra.items() if str(v).strip()})
    out["font_map"] = fonts
    return out


# ---------------------------------------------------------------- 读出来的东西

@dataclass
class _Char:
    ch: str
    x0: float
    x1: float
    top: float
    bottom: float
    size: float
    font: str
    bold: bool
    italic: bool
    color: str          # "" = 黑色；否则 8 位 ARGB（铁律 8）
    deg: int = 0        # 人看到的走向：0 横排，90 从下往上，270 从上往下
    strike: bool = False  # 划掉的字（扫描件上被笔涂掉、横线划过的，写成 Excel 的删除线）

    @property
    def cy(self) -> float:
        return (self.top + self.bottom) / 2


@dataclass
class _Rule:
    horiz: bool
    pos: float          # 横线是 y，竖线是 x
    a: float            # 沿线方向的起点
    b: float            # 沿线方向的终点
    width: float
    color: str


@dataclass
class _Fill:
    x0: float
    top: float
    x1: float
    bottom: float
    color: str


@dataclass
class _Pic:
    x0: float
    top: float
    x1: float
    bottom: float
    png: bytes


@dataclass
class PageGrab:
    """一页 PDF 读出来的东西。坐标一律是人看到的那个方向、y 向下、单位 pt。"""

    width: float = 0.0
    height: float = 0.0
    chars: list = field(default_factory=list)       # list[_Char]
    rules: list = field(default_factory=list)       # list[_Rule]
    fills: list = field(default_factory=list)       # list[_Fill]
    pics: list = field(default_factory=list)        # list[_Pic]
    curves: int = 0          # 画不进格子的曲线、斜线
    blind: list = field(default_factory=list)       # list[_Char]：字码抽不出来的字（ch 空着），照图认（`_read_blind`）
    blind_read: int = 0      # 其中视觉模型照图认出来的个数
    big_pics: int = 0        # 盖住半页以上、没贴的图
    extra_pics: int = 0      # 超过一页上限、没贴的图
    picture: bytes = b""     # 整页贴图时的 PNG
    picture_why: str = ""    # 为什么整页贴图（扫描页 / 图纸页）
    lines: list = field(default_factory=list)       # list[list[_Char]]：现成的一行行字（扫描页），排版不再按字连段
    vision: str = ""         # 这一页的字是视觉模型认的：模型名（扫描页，`pdf_excel_scan`）
    vision_note: str = ""    # 扫描页没让模型认、或没认成的原因（照旧整页贴图）
    vision_stats: dict = field(default_factory=dict)   # 转了几度、扶正几度、认出几行、贴了几块
    scan_ppt: float = 0.0    # 扫描页那张图的原始清晰度（每 pt 几像素）：交给视觉模型时照它渲，不放大也不糊
    sheet_name: str = ""     # 工作表名（扫描页由 `pdf_excel_scan.name_sheets` 起，空 = 「第N页」）


# ---------------------------------------------------------------- 字体名

_SUBSET = re.compile(r"^[A-Z]{6}\+")
_HEX = re.compile(r"#([0-9A-Fa-f]{2})")
_BOLD_WORDS = ("bold", "black", "heavy", "semibold", "demibold", "demi")
_ITALIC_WORDS = ("italic", "oblique")


def excel_font(raw_name: str, font_map: dict) -> tuple[str, bool, bool]:
    """PDF 里的字体名 → (Excel 字体名, 名字里写着粗体, 名字里写着斜体)。

    「LNUHNF+SimSun」→ 宋体；「ESHXQI+TimesNewRomanPS-BoldMT」→ Times New Roman + 粗体；
    「#CB#CE#CC#E5」（GBK 写的「宋体」）→ 宋体。认不出的照原名（去掉子集前缀）——
    本机有这款字体 Excel 就用它，没有就自己换。"""
    name = _SUBSET.sub("", (raw_name or "").strip())
    if "#" in name:
        try:
            data = _HEX.sub(lambda m: chr(int(m.group(1), 16)), name).encode("latin-1")
            for enc in ("gbk", "utf-8"):
                try:
                    name = data.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
        except (UnicodeEncodeError, ValueError):
            pass
    if not name:
        return "宋体", False, False
    low = name.lower()
    if low in font_map:                       # 整个名字就在表里（Arial-Black 这种）
        return font_map[low], False, False
    base, style = name, ""
    for sep in (",", "-"):
        if sep in name:
            base, style = name.split(sep, 1)
            break
    style_low = style.lower()
    bold = any(w in style_low for w in _BOLD_WORDS)
    italic = any(w in style_low for w in _ITALIC_WORDS)
    for cand in (base, re.sub(r"(PSMT|MT|PS)$", "", base)):
        hit = font_map.get(cand.lower())
        if hit:
            return hit, bold, italic
    return base, bold, italic


def _hex_color(r: int, g: int, b: int) -> str:
    if r < 24 and g < 24 and b < 24:
        return ""                             # 黑色 = 缺省，不写
    return f"FF{r:02X}{g:02X}{b:02X}"


def _visible(rgba, *, white_is_invisible: bool) -> bool:
    if rgba is None:
        return False
    r, g, b, a = rgba
    if a <= 8:
        return False
    if white_is_invisible and r >= 248 and g >= 248 and b >= 248:
        return False
    return True


# ---------------------------------------------------------------- 读（pdfium）

def _rotate_page(rotation: int, w: float, h: float):
    """`/Rotate` → 把内容坐标（y 向上）搬到人看到的那个方向。同 `bll/dwg/pdf_vector._rotate_page`。"""
    r = int(rotation) % 360
    if r == 90:
        return lambda x, y: (y, w - x), (h, w)
    if r == 180:
        return lambda x, y: (w - x, h - y), (w, h)
    if r == 270:
        return lambda x, y: (h - y, x), (h, w)
    return lambda x, y: (x, y), (w, h)


def _read_page(doc, index: int, params: dict) -> PageGrab:
    """读一页。调用方已经开好文档；每一段 pdfium 调用都在锁里，取完的东西全是 Python 数。"""
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    from bll import pdfium_guard
    from bll.formats.content import char_code

    grab = PageGrab()
    raw_chars: list = []
    paths: list = []
    images: list = []
    text_page = None
    page = None
    try:
        with pdfium_guard.held():
            page = doc[index]
            rotation = int(raw.FPDFPage_GetRotation(page.raw)) * 90
            # 页框（没转过的、带原点偏移）。**别用 get_width / get_height 推没转过的尺寸**：
            # pypdfium2 5.13 上它们给的就是没转过的那对（/Rotate 90 的 A4 照样 595×842），
            # 照「已经转过」再对调一次，横过来的页就成了竖的（2026-10-13 用例实测）
            box_l, box_b, box_r, box_t = (float(v) for v in page.get_bbox())
        raw_w, raw_h = box_r - box_l, box_t - box_b
        turn, (page_w, page_h) = _rotate_page(rotation, raw_w, raw_h)
        grab.width, grab.height = page_w, page_h

        def place(x: float, y: float) -> tuple[float, float]:
            return turn(x - box_l, y - box_b)

        def vis(x: float, y: float) -> tuple[float, float]:
            xx, yy = place(x, y)
            return xx, page_h - yy

        # ---- 字：文字页逐字取（含 Form 里的字，pdfium 自己展开）
        with pdfium_guard.held():
            text_page = raw.FPDFText_LoadPage(page.raw)
            count = int(raw.FPDFText_CountChars(text_page)) if text_page else 0
            rect = raw.FS_RECTF()
            mat = raw.FS_MATRIX()
            flags = ctypes.c_int()
            cr, cg, cb, ca = (ctypes.c_uint() for _ in range(4))
            name_buf = ctypes.create_string_buffer(256)
            obj_cache: dict = {}
            for j in range(count):
                if raw.FPDFText_IsGenerated(text_page, j) == 1:
                    continue                    # pdfium 自己补的空格与换行，不是页上的字
                # 行尾断字的「-」pdfium 取出来是 0x02：`char_code` 照 pdfium 自己的断字标记给「-」（2026-12-14，
                # 原先落进下面「控制字符」那一支、裁图让模型认；生产任务单 PDF「HNMK-HDMLC20…」就是它）
                code = char_code(raw, text_page, j)
                if code in (0xFFFE, 0xFFFF) or code in (10, 13):
                    continue
                blind = False
                if code == 9:
                    code = 32                   # 制表符当空格
                elif code < 32 or 0x7F <= code < 0xA0:
                    # 控制字符：字体没有字码对照表（ToUnicode）时抽出来就是它，不是页上那个字（写进 Excel 还会
                    # 整份存不下）。原先丢掉过一次、编号拼错了（生产任务单 PDF 实见的 \x02 是行尾断字，
                    # 2026-12-14 起上面 `char_code` 直接认成「-」）。位置、字体照记下来（ch 空着），读完整份之后照图认（`_read_blind`）
                    blind = True
                if not raw.FPDFText_GetLooseCharBox(text_page, j, ctypes.byref(rect)):
                    continue
                obj = raw.FPDFText_GetTextObject(text_page, j)
                key = ctypes.cast(obj, ctypes.c_void_p).value if obj else None
                info = obj_cache.get(key)
                if info is None:
                    mode = int(raw.FPDFTextObj_GetTextRenderMode(obj)) if obj else 0
                    raw.FPDFText_GetFontInfo(text_page, j, name_buf, 256, ctypes.byref(flags))
                    info = (mode, name_buf.value.decode("utf-8", "replace"), int(flags.value),
                            int(raw.FPDFText_GetFontWeight(text_page, j)))
                    obj_cache[key] = info
                mode, fname, fflags, weight = info
                if mode in (3, 7):
                    continue                    # 隐形字（扫描件上的 OCR 层）与只当裁剪的字
                if raw.FPDFText_GetFillColor(text_page, j, ctypes.byref(cr), ctypes.byref(cg),
                                             ctypes.byref(cb), ctypes.byref(ca)):
                    rgba = (cr.value, cg.value, cb.value, ca.value)
                else:
                    rgba = (0, 0, 0, 255)
                if mode == 1:                   # 只描边的字：颜色取描边色
                    if raw.FPDFText_GetStrokeColor(text_page, j, ctypes.byref(cr), ctypes.byref(cg),
                                                   ctypes.byref(cb), ctypes.byref(ca)):
                        rgba = (cr.value, cg.value, cb.value, ca.value)
                # 字号：FPDFText_GetFontSize 给的是没乘矩阵的那个数（金昌达合同里是 240），
                # 要乘这个字的有效矩阵（含 CTM）在竖直方向上的缩放，才是页面上的字号（11.5）
                if raw.FPDFText_GetMatrix(text_page, j, ctypes.byref(mat)):
                    vec = (mat.a, mat.b)
                    scale = math.hypot(mat.c, mat.d) or math.hypot(mat.a, mat.b) or 1.0
                else:
                    vec, scale = (1.0, 0.0), 1.0
                raw_chars.append(("" if blind else chr(code), rect.left, rect.top, rect.right, rect.bottom,
                                  float(raw.FPDFText_GetFontSize(text_page, j)) * scale, fname, fflags,
                                  weight, mode, rgba, vec))
                if not j & 0xFF:
                    pdfium_guard.breathe()

        # ---- 线、底色、图：走页面对象（Form 里的子对象矩阵不含父矩阵，要复合）
        with pdfium_guard.held():
            omat = raw.FS_MATRIX()
            fx, fy = ctypes.c_float(), ctypes.c_float()
            fill_mode = ctypes.c_int()
            stroke = ctypes.c_int()
            sw = ctypes.c_float()
            r_, g_, b_, a_ = (ctypes.c_uint() for _ in range(4))

            def color_of(getter, obj):
                if getter(obj, ctypes.byref(r_), ctypes.byref(g_), ctypes.byref(b_), ctypes.byref(a_)):
                    return (r_.value, g_.value, b_.value, a_.value)
                return None

            def walk(obj, pm) -> None:
                kind = raw.FPDFPageObj_GetType(obj)
                ok = raw.FPDFPageObj_GetMatrix(obj, ctypes.byref(omat))
                m = (omat.a, omat.b, omat.c, omat.d, omat.e, omat.f) if ok else (1, 0, 0, 1, 0, 0)
                comp = (pm[0] * m[0] + pm[2] * m[1], pm[1] * m[0] + pm[3] * m[1],
                        pm[0] * m[2] + pm[2] * m[3], pm[1] * m[2] + pm[3] * m[3],
                        pm[0] * m[4] + pm[2] * m[5] + pm[4], pm[1] * m[4] + pm[3] * m[5] + pm[5])

                def apply(x, y):
                    return vis(comp[0] * x + comp[2] * y + comp[4], comp[1] * x + comp[3] * y + comp[5])

                if kind == raw.FPDF_PAGEOBJ_PATH:
                    raw.FPDFPath_GetDrawMode(obj, ctypes.byref(fill_mode), ctypes.byref(stroke))
                    width = 0.0
                    if raw.FPDFPageObj_GetStrokeWidth(obj, ctypes.byref(sw)):
                        width = float(sw.value) * math.sqrt(abs(comp[0] * comp[3] - comp[1] * comp[2]))
                    subs: list = []
                    cur: list = []
                    curved = False
                    for i in range(raw.FPDFPath_CountSegments(obj)):
                        seg = raw.FPDFPath_GetPathSegment(obj, i)
                        stype = raw.FPDFPathSegment_GetType(seg)
                        raw.FPDFPathSegment_GetPoint(seg, ctypes.byref(fx), ctypes.byref(fy))
                        pt = apply(fx.value, fy.value)
                        if stype == raw.FPDF_SEGMENT_MOVETO:
                            if len(cur) >= 2:
                                subs.append((cur, curved))
                            cur, curved = [pt], False
                        else:
                            if stype == raw.FPDF_SEGMENT_BEZIERTO:
                                curved = True
                            cur.append(pt)
                        if raw.FPDFPathSegment_GetClose(seg) and cur:
                            cur.append(cur[0])
                        if i and not i & 0x7FF:
                            pdfium_guard.breathe()
                    if len(cur) >= 2:
                        subs.append((cur, curved))
                    paths.append((subs, int(fill_mode.value), bool(stroke.value),
                                  color_of(raw.FPDFPageObj_GetFillColor, obj),
                                  color_of(raw.FPDFPageObj_GetStrokeColor, obj), width))
                elif kind == raw.FPDF_PAGEOBJ_FORM:
                    for i in range(raw.FPDFFormObj_CountObjects(obj)):
                        walk(raw.FPDFFormObj_GetObject(obj, i), comp)
                        if i and not i & 0xFF:
                            pdfium_guard.breathe()
                elif kind == raw.FPDF_PAGEOBJ_IMAGE:
                    corners = [apply(0, 0), apply(1, 0), apply(0, 1), apply(1, 1)]
                    xs = [c[0] for c in corners]
                    ys = [c[1] for c in corners]
                    images.append((obj, min(xs), min(ys), max(xs), max(ys)))

            for i in range(raw.FPDFPage_CountObjects(page.raw)):
                walk(raw.FPDFPage_GetObject(page.raw, i), (1, 0, 0, 1, 0, 0))
                if not i & 0xFF:
                    pdfium_guard.breathe()

        _classify_paths(grab, paths)
        _build_chars(grab, raw_chars, params, vis, place)
        page_area = max(1.0, page_w * page_h)
        cover = max(((x1 - x0) * (y1 - y0) for _o, x0, y0, x1, y1 in images), default=0.0) / page_area
        seen_chars = sum(1 for c in grab.chars if c.ch.strip())
        if cover >= 0.8 and seen_chars < int(params["scan_text_chars"]):
            grab.picture_why = "scan"
        elif len(grab.rules) > int(params["max_rules_per_page"]):
            grab.picture_why = "drawing"
        if grab.picture_why:
            dpi = float(params["picture_dpi"])
            with pdfium_guard.held():
                if grab.picture_why == "scan":
                    grab.scan_ppt = _image_ppt(raw, page, images)
                img = pdfium_guard.render_pil(page, scale=dpi / 72.0)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            grab.picture = buf.getvalue()
            grab.chars, grab.rules, grab.fills, grab.blind = [], [], [], []
            return grab

        # ---- 图：小的照原样贴，盖住半页以上的不贴（Excel 的图浮在格子上，会把字盖住）
        limit = int(params["max_images_per_page"])
        for obj, x0, y0, x1, y1 in images:
            w, h = x1 - x0, y1 - y0
            if w < 4 or h < 4:
                continue
            if w * h >= 0.5 * page_area:
                grab.big_pics += 1
                continue
            if len(grab.pics) >= limit:
                grab.extra_pics += 1
                continue
            png = _image_png(pdfium, obj, page, doc, rotation, w, h)
            if png:
                grab.pics.append(_Pic(x0, y0, x1, y1, png))
    finally:
        with pdfium_guard.held():
            if text_page is not None:
                try:
                    raw.FPDFText_ClosePage(text_page)
                except Exception:               # noqa: BLE001
                    pass
            if page is not None:
                pdfium_guard.close_quietly(page)
    return grab


def _image_ppt(raw, page, images: list) -> float:
    """这一页上最大那张图的原始清晰度（每 pt 几像素）；读不出回 0。在锁里调（`images` 是这一页还开着的对象）。
    位置用 `walk` 算好的那份（套在表单对象里的图也算进了外层的变换）。"""
    best = 0.0
    meta = raw.FPDF_IMAGEOBJ_METADATA()
    for obj, x0, y0, x1, y1 in images:
        span = max(x1 - x0, y1 - y0)
        if span <= 1 or not raw.FPDFImageObj_GetImageMetadata(obj, page.raw, ctypes.byref(meta)):
            continue
        pixels = max(int(meta.width), int(meta.height))
        if pixels > 0:
            best = max(best, pixels / span)
    return best


def _image_png(pdfium, obj, page, doc, rotation: int, w_pt: float, h_pt: float) -> bytes:
    """一个图片对象 → PNG（照它在页上显示的样子渲，带透明；页面转过的跟着转）。读不出给空。"""
    from bll import pdfium_guard

    try:
        with pdfium_guard.held():
            image = pdfium.PdfImage(obj, page=page, pdf=doc)
            bitmap = image.get_bitmap(render=True)
            try:
                pil = bitmap.to_pil()
                pil = pil.copy()                # 与 pdfium 的内存脱开
            finally:
                pdfium_guard.close_quietly(bitmap)
    except Exception as exc:                    # noqa: BLE001 - 一张图读不出不拦整页
        print(f"[pdf_excel] 图片读不出: {exc!r}", file=sys.stderr, flush=True)
        return b""
    if rotation % 360:
        pil = pil.rotate(-int(rotation), expand=True)
    # 比显示尺寸的两倍还大的缩下来（一枚红章几百 KB 就够看清）
    want = (max(1, int(w_pt * 96 / 72 * 2)), max(1, int(h_pt * 96 / 72 * 2)))
    if pil.width > want[0] * 1.2 or pil.height > want[1] * 1.2:
        pil = pil.resize(want)
    buf = io.BytesIO()
    pil.save(buf, format="PNG")
    return buf.getvalue()


def _classify_paths(grab: PageGrab, paths: list) -> None:
    """路径 → 线 / 底色 / 画不进格子的曲线。"""
    for subs, fill_mode, stroke, fill_rgba, stroke_rgba, width in paths:
        stroked = stroke and _visible(stroke_rgba, white_is_invisible=True)
        filled = fill_mode != 0 and _visible(fill_rgba, white_is_invisible=True)
        if not stroked and not filled:
            continue
        for pts, curved in subs:
            if curved:
                grab.curves += 1
                continue
            if stroked:
                color = _hex_color(*stroke_rgba[:3])
                for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                    dx, dy = abs(bx - ax), abs(by - ay)
                    if dx < 0.5 and dy < 0.5:
                        continue
                    if dy <= 0.3:
                        grab.rules.append(_Rule(True, (ay + by) / 2, min(ax, bx), max(ax, bx), width, color))
                    elif dx <= 0.3:
                        grab.rules.append(_Rule(False, (ax + bx) / 2, min(ay, by), max(ay, by), width, color))
                    else:
                        grab.curves += 1
            if filled and len(pts) >= 3:
                xs = [p[0] for p in pts]
                ys = [p[1] for p in pts]
                x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
                straight = all(abs(bx - ax) <= 0.3 or abs(by - ay) <= 0.3
                               for (ax, ay), (bx, by) in zip(pts, pts[1:]))
                if not straight:
                    grab.curves += 1
                    continue
                w, h = x1 - x0, y1 - y0
                color = _hex_color(*fill_rgba[:3])
                if min(w, h) <= 2.5:
                    if max(w, h) < 2:
                        continue                # 一个点
                    if w >= h:
                        grab.rules.append(_Rule(True, (y0 + y1) / 2, x0, x1, h, color))
                    else:
                        grab.rules.append(_Rule(False, (x0 + x1) / 2, y0, y1, w, color))
                else:
                    grab.fills.append(_Fill(x0, y0, x1, y1, color or "FF000000"))


def _build_chars(grab: PageGrab, raw_chars: list, params: dict, vis, place) -> None:
    """逐字的原始数 → _Char（坐标搬到人看到的方向；字体名换成 Excel 的）。"""
    font_map = params["font_map"]
    names: dict = {}
    origin = place(0.0, 0.0)
    for ch, left, top, right, bottom, size, fname, fflags, weight, mode, rgba, vec in raw_chars:
        corners = [vis(left, top), vis(right, top), vis(left, bottom), vis(right, bottom)]
        xs = [c[0] for c in corners]
        ys = [c[1] for c in corners]
        # 走向：字矩阵的 x 轴方向搬到人看到的方向（y 向上）
        tip = place(vec[0], vec[1])
        vx, vy = tip[0] - origin[0], tip[1] - origin[1]
        deg = int(round(math.degrees(math.atan2(vy, vx)) / 90.0)) % 4 * 90 if (vx or vy) else 0
        got = names.get(fname)
        if got is None:
            got = names[fname] = excel_font(fname, font_map)
        font, name_bold, name_italic = got
        bold = name_bold or mode == 2 or weight >= 600 or bool(fflags & (1 << 18))
        italic = name_italic or bool(fflags & (1 << 6))
        color = _hex_color(*rgba[:3]) if rgba[3] > 8 else ""
        (grab.chars if ch else grab.blind).append(
            _Char(ch=ch, x0=min(xs), x1=max(xs), top=min(ys), bottom=max(ys), size=max(1.0, float(size)),
                  font=font, bold=bold, italic=italic, color=color, deg=deg))


def read_pdf(path: str | Path, params: dict, *, progress=None,
             should_stop=None) -> tuple[list[PageGrab], int, str, bool]:
    """读整份。返回 (每页读出来的东西, 总页数, 读不了的原因, 停没停)。不抛。"""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return [], 0, "这台机器缺少 pypdfium2，读不了 PDF。", False
    from bll import pdfium_guard

    p = Path(str(path))
    with pdfium_guard.held():
        try:
            doc = pdfium.PdfDocument(str(p))
            fail = ""
        except Exception as exc:                # noqa: BLE001
            doc = None
            low = repr(exc).lower()
            fail = ("这份 PDF 设了打开口令，读不了。" if "password" in low
                    else "这份 PDF 打不开（文件可能已损坏）。")
    if doc is None:
        return [], 0, fail, False
    pages: list = []
    stopped = False
    try:
        with pdfium_guard.held():
            total = len(doc)
        cap = min(total, int(params["max_pages"]))
        for i in range(cap):
            if should_stop is not None and should_stop():
                stopped = True
                break
            if progress is not None:
                progress(f"正在照原样排第 {i + 1} / {cap} 页……")
            pages.append(_read_page(doc, i, params))
    except Exception as exc:                    # noqa: BLE001 - 细节进日志，界面给人话
        print(f"[pdf_excel] 读 {p.name} 出错: {exc!r}", file=sys.stderr, flush=True)
        return [], 0, "读这份 PDF 时出错了。", False
    finally:
        with pdfium_guard.held():
            pdfium_guard.close_quietly(doc)
    if not stopped:
        stopped = _read_scans(p, pages, params, progress=progress, should_stop=should_stop)
    if not stopped:
        stopped = _read_blind(p, pages, params, progress=progress, should_stop=should_stop)
    return pages, total, "", stopped


def _read_scans(path: Path, pages: list, params: dict, *, progress=None, should_stop=None) -> bool:
    """扫描页交给视觉模型认字（`pdf_excel_scan`），认成的换掉整页贴图那一份。回停没停。

    关着（`scan_vision: false`）、模型用不了、这一页没认成：照旧整页贴图，原因记在 `vision_note`。"""
    scans = [i for i, g in enumerate(pages) if g.picture and g.picture_why == "scan"]
    if not scans or not params.get("scan_vision", True):
        return False
    from bll.formats import pdf_excel_scan as scan

    why = scan.vision_unready()
    if why:
        for i in scans:
            pages[i].vision_note = why
        return False
    model = scan.vision_model_name()
    results, stopped = scan.read_scan_pages(path, scans, params, native={i: pages[i].scan_ppt for i in scans},
                                            progress=progress, should_stop=should_stop)
    if stopped:
        return True
    read: list = []
    for i in scans:
        got = results.get(i)
        if got is None:
            continue
        if got.grab is None:
            pages[i].vision_note = got.why or "视觉模型没认成。"
            continue
        got.grab.vision = model or "视觉模型"
        got.grab.vision_stats = {"turn": got.turn, "skew": round(got.skew, 2), "lines": got.lines,
                                 "leftover": got.leftover}
        pages[i] = got.grab
        read.append(got.grab)
    scan.snap_doc_sizes(read)
    for grab, name in zip(read, scan.name_sheets(read, should_stop=should_stop)):
        grab.sheet_name = name
    return False


def _read_blind(path: Path, pages: list, params: dict, *, progress=None, should_stop=None) -> bool:
    """有文字层的页上字码抽不出来的字（`PageGrab.blind`）照图认（`pdf_excel_scan.read_blind`）：认出来的并回
    `chars`，认不出来的、模型用不了的按原位置贴成透明的小图——不丢、也不报「认不出几个字」
    （2026-10-15 用户：「既然它自己意识到没识别出来，就再自己想办法识别。报告出来没有任何用。」）。回停没停。"""
    todo = {i: (g.blind, g.chars) for i, g in enumerate(pages) if g.blind and not g.picture}
    if not todo:
        return False
    from bll.formats import pdf_excel_scan as scan

    results, stopped = scan.read_blind(path, todo, params, progress=progress, should_stop=should_stop)
    if stopped:
        return True
    for i, got in results.items():
        g = pages[i]
        g.chars.extend(got.chars)
        g.pics.extend(got.pics)
        g.blind_read = got.read
        g.blind = []
    return False


# ---------------------------------------------------------------- 排

@dataclass
class _Seg:
    chars: list
    deg: int = 0
    underline: bool = False
    box: tuple | None = None
    x0: float = 0.0
    x1: float = 0.0
    top: float = 0.0
    bottom: float = 0.0
    size: float = 0.0
    last_cx: float = 0.0            # 最后一个看得见的字的中心（判两字之间隔没隔竖线用）
    ink: bool = False               # 扫描页上量墨迹量出来的一行（左右是墨迹的边，不是字框的边）

    def refresh(self) -> None:
        body = [c for c in self.chars if c.ch.strip()] or self.chars
        self.x0 = min(c.x0 for c in body)
        self.x1 = max(c.x1 for c in body)
        self.top = min(c.top for c in body)
        self.bottom = max(c.bottom for c in body)
        self.size = max(c.size for c in body)
        self.last_cx = (body[-1].x0 + body[-1].x1) / 2

    @property
    def cy(self) -> float:
        return (self.top + self.bottom) / 2


@dataclass
class _Cell:
    """一块要写字的地方（合并区）。行列是网格下标，r1 / c1 是开区间。"""

    seg: _Seg
    top: float
    bottom: float
    xs: float                       # 起点（pt）
    xe: float | None                # 终点（pt）；None = 往右伸到盖住字为止
    h: str = "left"
    v: str = "center"
    rot: int = 0
    rank: int = 2                   # 先摆谁：0 整格、1 格子里的一块、2 格子外、3 竖排
    r0: int = 0
    r1: int = 0
    c0: int = 0
    c1: int = 0
    extra: list = field(default_factory=list)   # 挤不下、并进这一格的别的字段
    indent: float = 0.0             # 往里缩多少 pt（写成单元格的缩进，`indent_level`；扫描页借了左边那条列边界）


def _merge_rules(rules: list, tol: float) -> tuple[list, list]:
    """离得近的同向线并成一条：位置按长度加权，沿线方向接得上的连成一段。"""
    out_h: list = []
    out_v: list = []
    for horiz, out in ((True, out_h), (False, out_v)):
        items = sorted((r for r in rules if r.horiz == horiz and r.b - r.a >= 1.5), key=lambda r: r.pos)
        groups: list = []
        for r in items:
            if groups and r.pos - groups[-1][0].pos <= tol:
                groups[-1].append(r)
            else:
                groups.append([r])
        for g in groups:
            weight = sum(max(r.b - r.a, 0.1) for r in g)
            pos = sum(r.pos * max(r.b - r.a, 0.1) for r in g) / weight
            cur = None
            for r in sorted(g, key=lambda r: r.a):
                if cur is not None and r.a <= cur.b + tol:
                    cur.b = max(cur.b, r.b)
                    cur.width = max(cur.width, r.width)
                else:
                    cur = _Rule(horiz, pos, r.a, r.b, r.width, r.color)
                    out.append(cur)
    out_v.sort(key=lambda r: r.pos)
    out_h.sort(key=lambda r: r.pos)
    return out_h, out_v


def _crossing(rules: list, poses: list, lo: float, hi: float, at: float, slack: float = 0.5) -> bool:
    """在 [lo, hi] 之间有没有一条线穿过 `at` 这个位置（竖线判 x 区间 / 横线判 y 区间）。"""
    i = bisect_left(poses, lo - slack)
    j = bisect_right(poses, hi + slack)
    return any(rules[k].a - slack <= at <= rules[k].b + slack for k in range(i, j))


def _is_cjk(font: str) -> bool:
    return any(font.startswith(n) for n in _CJK_FONTS)


def _segments(chars: list, rules_v: list, gap_em: float) -> list:
    """横排的字连成段：同一条基线、挨着、中间没隔竖线。"""
    poses = [r.pos for r in rules_v]
    segs: list = []
    buckets: dict = {}
    for c in sorted((c for c in chars if c.deg in (0, 180)), key=lambda c: c.x0):
        cy = c.cy
        key = int(cy // 4)
        best, best_gap = None, None
        for k in (key - 1, key, key + 1):
            for s in buckets.get(k, ()):
                size = max(s.size, c.size)
                if abs(s.cy - cy) > 0.35 * size:
                    continue
                gap = c.x0 - s.x1
                if gap < -0.5 * size or gap > gap_em * size:
                    continue
                # 两字之间隔着竖线就不连：判「两个字的中心之间」，不判字框边——宽松字框常常压着线
                # （生产任务单左边「加工要求 / 备注」那一栏，「备」的字框盖过了格子线 1.6pt）
                if c.ch.strip() and _crossing(rules_v, poses, s.last_cx, (c.x0 + c.x1) / 2, cy):
                    continue
                if best is None or gap < best_gap:
                    best, best_gap = s, gap
        if best is None:
            if not c.ch.strip():
                continue                        # 段首的空格不起新段
            s = _Seg(chars=[c])
            s.refresh()
            segs.append(s)
            buckets.setdefault(key, []).append(s)
        else:
            best.chars.append(c)
            if c.ch.strip():
                best.x1 = max(best.x1, c.x1)
                best.last_cx = (c.x0 + c.x1) / 2
                best.top = min(best.top, c.top)
                best.bottom = max(best.bottom, c.bottom)
                best.size = max(best.size, c.size)
            else:
                best.x1 = max(best.x1, c.x1)    # 空格把段接长，接得上后面的字；收尾时再剪掉
    for s in segs:
        while s.chars and not s.chars[-1].ch.strip():
            s.chars.pop()
        s.refresh()
    return [s for s in segs if s.chars]


def _vertical_segments(chars: list, gap_em: float) -> list:
    """竖排的字（转了 90 / 270 度）按列连成段。"""
    segs: list = []
    for deg in (90, 270):
        cols: list = []
        for c in sorted((c for c in chars if c.deg == deg), key=lambda c: c.top):
            cx = (c.x0 + c.x1) / 2
            for s in cols:
                sx = (s.x0 + s.x1) / 2
                if abs(sx - cx) <= 0.35 * max(s.size, c.size) and c.top - s.bottom <= gap_em * c.size:
                    s.chars.append(c)
                    s.refresh()
                    break
            else:
                s = _Seg(chars=[c], deg=deg)
                s.refresh()
                cols.append(s)
        segs.extend(s for s in cols if any(c.ch.strip() for c in s.chars))
    return segs


def _mark_underlines(segs: list, rules_h: list, rules_v: list) -> list:
    """紧贴在一段字下面、长短跟字差不多的横线是下划线：给字打下划线，这条线不再当格子线。"""
    keep = []
    vposes = [r.pos for r in rules_v]
    for r in rules_h:
        length = r.b - r.a
        hit = None
        for s in segs:
            if s.deg:
                continue
            width = s.x1 - s.x0
            if not (s.top + 0.6 * s.size <= r.pos <= s.bottom + 0.35 * s.size):
                continue
            overlap = min(r.b, s.x1) - max(r.a, s.x0)
            if overlap < 0.8 * length or length > width + s.size or length < 0.5 * width:
                continue
            hit = s
            break
        # 两头接着竖线的是表格线，不是下划线
        touches = _crossing(rules_v, vposes, r.a, r.a, r.pos, 1.0) or _crossing(rules_v, vposes, r.b, r.b, r.pos, 1.0)
        if hit is not None and not touches:
            hit.underline = True
        else:
            keep.append(r)
    return keep


def _box_of(seg: _Seg, rules_h: list, rules_v: list) -> tuple | None:
    """一段字四面都有线围着就回那个格子 (左, 上, 右, 下)；没围全回 None。"""
    my, mx = seg.cy, (seg.x0 + seg.x1) / 2

    def nearest(rules, lo_ok, hi_ok, cover_at, pick_max):
        best = None
        for r in rules:
            if not (lo_ok(r.pos) and hi_ok(r.pos)):
                continue
            if not (r.a - 1.0 <= cover_at <= r.b + 1.0):
                continue
            if best is None or (r.pos > best.pos if pick_max else r.pos < best.pos):
                best = r
        return best

    # 按头一个字、末一个字的中心判在不在格子里，不按字框边判：宽松字框常常压着线
    # （生产任务单左边那一栏，字框比外框线靠左 1.5pt、「注」的字框盖过中间那条线 3pt）
    body = [c for c in seg.chars if c.ch.strip()] or seg.chars
    first_cx = (body[0].x0 + body[0].x1) / 2
    last_cx = (body[-1].x0 + body[-1].x1) / 2
    left = nearest(rules_v, lambda p: p <= first_cx, lambda p: True, my, True)
    right = nearest(rules_v, lambda p: p >= last_cx, lambda p: True, my, False)
    top = nearest(rules_h, lambda p: p <= my, lambda p: True, mx, True)
    bottom = nearest(rules_h, lambda p: p >= my, lambda p: True, mx, False)
    if not (left and right and top and bottom):
        return None
    L, R, T, B = left.pos, right.pos, top.pos, bottom.pos
    if R - L < 2 or B - T < 2:
        return None

    def cover(rule, lo, hi):
        return (min(rule.b, hi) - max(rule.a, lo)) / max(hi - lo, 0.1)

    if min(cover(top, L, R), cover(bottom, L, R), cover(left, T, B), cover(right, T, B)) < 0.6:
        return None
    return (round(L, 2), round(T, 2), round(R, 2), round(B, 2))


def _cluster(values: list, tol: float) -> list:
    """(值, 是不是线) 并成边界：挨得近的并成一条，有线时取线的位置。"""
    vals = sorted(values)
    reps: list = []
    group: list = []
    for v in vals:
        if group and v[0] - group[0][0] > tol:
            reps.append(group)
            group = []
        group.append(v)
    if group:
        reps.append(group)
    out = []
    for g in reps:
        lines = [v for v, is_line in g if is_line]
        pick = lines if lines else [v for v, _l in g]
        out.append(sum(pick) / len(pick))
    cleaned: list = []
    for v in out:
        if cleaned and v - cleaned[-1] < 0.3:
            continue
        cleaned.append(v)
    return cleaned


#: 一个屏幕像素是多少 pt（96 dpi）。Excel 的行高、列宽都按整像素摆
_PX = 0.75


def _on_pixels(bounds: list) -> list:
    """边界对齐到像素格：从第一条起，每条都落在整像素上（相邻两条至少差一个像素）。

    不对齐的话 Excel 把每一行、每一列各自取整到像素，几十行攒下来整张表比 PDF 高出一截，
    打印设置里的「缩到一页」就把整页缩小（金昌达合同第一版缩了约 6%）。"""
    if not bounds:
        return bounds
    base = bounds[0]
    out = [base]
    for v in bounds[1:]:
        snapped = base + round((v - base) / _PX) * _PX
        if snapped <= out[-1]:
            snapped = out[-1] + _PX
        out.append(snapped)
    return out


def _nearest(bounds: list, value: float) -> int:
    i = bisect_left(bounds, value)
    if i <= 0:
        return 0
    if i >= len(bounds):
        return len(bounds) - 1
    return i if bounds[i] - value < value - bounds[i - 1] else i - 1


@dataclass
class SheetPlan:
    """一张工作表要写的东西（纯数据，写 Excel 的那一步只照着它摆）。"""

    width: float = 0.0
    height: float = 0.0
    xs: list = field(default_factory=list)         # 列边界（pt）
    ys: list = field(default_factory=list)         # 行边界（pt）
    cells: list = field(default_factory=list)      # list[_Cell]
    borders: dict = field(default_factory=dict)    # (行, 列) → {边: (样式, 颜色)}
    fills: dict = field(default_factory=dict)      # (行, 列) → 颜色
    pics: list = field(default_factory=list)       # list[_Pic]
    picture: bytes = b""
    squeezed: int = 0                              # 挤不下、并进旁边那一格的字段
    header: tuple | None = None                    # 页码写成 Excel 的页眉：(左 / 中 / 右, 字, 字号, 离页边 pt)
    footer: tuple | None = None                    # 页码写成 Excel 的页脚：同上


def _centered(left_gap: float, right_gap: float, slack: float = 0.0) -> bool:
    """字在格子里是不是居中：两边空出来的差不多（差不过两边合计的一成，或者 2.5pt 以内，或者 `slack` 以内）。

    别按格子宽度的比例判——一行字几乎占满宽格子时（左边空 3pt、右边空 50pt），按格宽一成算也「居中」，
    左对齐的字就被摆到中间去了（金昌达合同「产品名称：…」那一行第一版就是这样）。

    `slack`：扫描页的一行是按墨迹量的，左右是笔画的边、不是字框的边——「1」左边空得多、「2」右边几乎不空，
    居中的「12」量出来偏右 2.4pt，小字号的序号一半被摆成了右对齐（2026-10-13 真扫描件实见）。那种行传 0.4 个字号。"""
    return abs(left_gap - right_gap) <= max(2.5, 0.1 * (left_gap + right_gap), slack)


def _ink_slack(seg) -> float:
    """量墨迹的那一行判居中时放多宽。划掉的字（压着一道乱笔，墨迹比字宽出一截、偏向一边）放到一个字号：
    2026-11-02 原格式转换组1「飘边涂黑」原件居中，乱笔往右多划出去几个点，判成了右对齐。"""
    if not seg.ink:
        return 0.0
    return (1.0 if any(c.strike for c in seg.chars) else 0.4) * seg.size


def _align_ink_columns(cells: list) -> None:
    """扫描页：同一列（整格合并、格子左右边一样）的格子六成以上居中，剩下几格也居中。

    墨迹量出来的左右空白有一两个点的出入，放宽 `_ink_slack` 之后一列序号里还是偶尔有一格（「16」）被摆成右对齐；
    表格里一列的对齐本来就是一样的。只管量墨迹的那几格（PDF 文字层的照旧逐格判）。"""
    groups: dict = {}
    for c in cells:
        if c.rank == 0 and c.seg.ink and c.seg.box is not None:
            L, _T, R, _B = c.seg.box
            groups.setdefault((round(L, 1), round(R, 1)), []).append(c)
    for members in groups.values():
        if len(members) < 3:
            continue
        if sum(1 for c in members if c.h == "center") * 5 < len(members) * 3:
            continue
        for c in members:
            if c.h != "center":
                c.h, c.xs = "center", c.seg.box[0]


#: 扫描页：同一个格子里、同一行的两截字空出不到这么多个字宽，就接成一段（中间补全角空格）
JOIN_EM = 3.0
#: 格子外的字（`_snap_free`）借现成的列边界时，直接贴过去最多挪这么多（pt）或这么多个字宽（取大的）；
#: 再远、又不过 `SNAP_INDENT_EM` 个字宽的，起点放到边界上、写成缩进
SNAP_FREE_PT = 4.0
SNAP_FREE_EM = 0.6
SNAP_INDENT_EM = 16.0
#: 页码：在最上（下）一条格子线外面、离页边不过页高这么多的一行，整行就是页码
PAGE_NO_BAND = 0.12
_PAGE_NO = re.compile(r"^\s*(?:第\s*(\d+)\s*页\s*[，,、 ]?\s*共\s*(\d+)\s*页|第\s*(\d+)\s*页"
                      r"|共\s*(\d+)\s*页\s*[，,、 ]?\s*第\s*(\d+)\s*页"
                      r"|[Pp]age\s*(\d+)\s*(?:of\s*(\d+))?)\s*$")


def _cjk_char(ch: str) -> bool:
    """中文字或全角标点（同 `pdf_excel_scan._is_cjk_char`；那边 import 这一份，这边不能反过来 import 那边）。"""
    if not ch:
        return False
    code = ord(ch[0])
    return (0x2E80 <= code <= 0x9FFF or 0xF900 <= code <= 0xFAFF or 0xFF00 <= code <= 0xFFEF
            or 0x3000 <= code <= 0x303F)


def _join_ink_runs(segs: list) -> list:
    """扫描页：同一个格子里、同一行、空出不到 `JOIN_EM` 个字宽的几截字接成一段，中间补全角空格。

    2026-11-02 原格式转换组1（信义玻璃外协订单）：「备　注：切割…」「材　料：原片产地…」「订单名称：  TY-朝阳金茂」
    「包装：内销工程箱票，　相同tdn可以合箱」在原件（厂里自己的 Excel）里都是一格，扫描件上字与字之间空得宽，
    按墨迹切成了两截、各占一格，第二截的起点在表格外面凭空多出一条列边界，把上面表格的「种类」「宽W」「编号」
    几列各劈成两列。只接扫描页（PDF 文字层的字本来就按空格连好了段）、只接同一个格子里的（格子外的两截
    多半是两样东西：「电话」「传真」）、空得太开的不接（「制表」与「审核」隔着半张纸）。"""
    groups: dict = {}
    for s in segs:
        if s.ink and not s.deg and s.box is not None:
            groups.setdefault(s.box, []).append(s)
    gone: set = set()
    for members in groups.values():
        if len(members) < 2:
            continue
        lines: list = []
        for s in sorted(members, key=lambda s: s.cy):
            for line in lines:
                if abs(line[0].cy - s.cy) <= 0.5 * max(line[0].size, s.size):
                    line.append(s)
                    break
            else:
                lines.append([s])
        for line in lines:
            line.sort(key=lambda s: s.x0)
            cur = line[0]
            for nxt in line[1:]:
                size = max(cur.size, nxt.size)
                gap = nxt.x0 - cur.x1
                if gap < -0.3 * size or gap > JOIN_EM * size:
                    cur = nxt
                    continue
                # \u4e24\u8fb9\u90fd\u662f\u4e2d\u6587\u57ab\u5168\u89d2\u7a7a\u683c\uff08\u300c\u5907\u3000\u6ce8\u300d\uff09\uff0c\u6328\u7740\u897f\u6587\u57ab\u534a\u89d2\u7a7a\u683c\uff08\u300c\u8ba2\u5355\u540d\u79f0\uff1a  TY-\u671d\u9633\u91d1\u8302\u300d\uff09\uff0c\u7167\u5382\u91cc\u7684\u5199\u6cd5
                both_cjk = _cjk_char(cur.chars[-1].ch) and _cjk_char(nxt.chars[0].ch)
                fill_ch = "\u3000" if both_cjk else " "
                if gap <= 0.4 * size:
                    n = 0
                elif both_cjk:
                    n = max(1, int(gap / max(size, 1.0)))
                else:
                    n = max(1, int(round(gap / max(0.5 * size, 0.5))))
                proto = cur.chars[-1]
                step = max(gap, 0.0) / max(n, 1)
                fill = [_Char(ch=fill_ch, x0=cur.x1 + k * step, x1=cur.x1 + (k + 1) * step, top=proto.top,
                              bottom=proto.bottom, size=proto.size, font=proto.font, bold=proto.bold,
                              italic=proto.italic, color=proto.color, deg=0, strike=proto.strike)
                        for k in range(n)]
                cur.chars = list(cur.chars) + fill + list(nxt.chars)
                cur.refresh()
                gone.add(id(nxt))
    return [s for s in segs if id(s) not in gone]


def _page_number(segs: list, rules_h: list, width: float, height: float) -> tuple[list, tuple | None, tuple | None]:
    """页码（「第1页，共1页」）：在最上（下）一条格子线外面、贴着页边（`PAGE_NO_BAND`）、整行只有页码的一段，
    从格子里拿出来写成 Excel 的页眉 / 页脚（「第&P页，共&N页」）。回 (剩下的段, 页眉, 页脚)。

    原件是 Excel 打出来的：页码本来就是页脚，2026-11-02 原格式转换组1 照原样转出来却放在表格下面的一格里，
    那一格还凭空劈出一条列边界；换一页、加几行，那个「1」也不会跟着变。没有格子线的页不判（分不清正文与页脚）。"""
    if not rules_h:
        return segs, None, None
    top_line = min(r.pos for r in rules_h)
    bottom_line = max(r.pos for r in rules_h)
    header = footer = None
    keep: list = []
    for s in segs:
        text = "".join(c.ch for c in s.chars).strip()
        m = _PAGE_NO.match(text) if (s.box is None and not s.deg) else None
        if m is not None:
            if footer is None and s.top > bottom_line and s.top > (1 - PAGE_NO_BAND) * height:
                footer = (s, m)
                continue
            if header is None and s.bottom < top_line and s.bottom < PAGE_NO_BAND * height:
                header = (s, m)
                continue
        keep.append(s)

    def code(found, edge: float):
        if found is None:
            return None
        s, m = found
        text = "".join(c.ch for c in s.chars).strip()
        order = iter(("&N", "&P") if m.group(4) is not None else ("&P", "&N"))   # 「共 N 页，第 M 页」：先总数
        out = re.sub(r"\d+", lambda d: next(order, d.group(0)), text, count=2)
        return out, s.size, edge

    def align(found) -> str:
        s = found[0]
        mid = (s.x0 + s.x1) / 2
        return "left" if mid < 0.36 * width else ("right" if mid > 0.64 * width else "center")

    h = code(header, header[0].top) if header else None
    f = code(footer, height - footer[0].bottom) if footer else None
    return (keep, (align(header),) + h if h else None, (align(footer),) + f if f else None)


def indent_level(indent_pt: float) -> int:
    """往里缩多少 pt → Excel 单元格的「缩进」级数。OOXML（ECMA-376 第 1 部分 18.8.1）：缩进每一级是缺省样式字体的
    三个空格；缺省字体钉成宋体 12（`_pin_base_font`），一个空格半个字宽 6pt，一级 18pt。**不往字前面垫空格**：
    垫了格子里的值就成了「    CODE」，按值查、按值算都对不上。"""
    if indent_pt <= 0:
        return 0
    return max(0, min(15, int(round(indent_pt / (3 * 0.5 * _BASE_FONT_SIZE)))))


def _snap_free(seg, bounds: list, others: list) -> tuple | None:
    """扫描页格子外的一段字借现成的列边界摆，不另劈一条列边界：起点挪到左边最近那条边界上，空出来的那一截写成
    单元格的缩进（`indent_level`）。回 (起点, 缩进多少 pt) 或 None（照原位）。PDF 文字层的字位置是准的，不借。

    边界离起点近（`SNAP_FREE_*` 以内，或者在起点右边不过 2pt）的直接贴过去不缩进；远一点的（不过 `SNAP_INDENT_EM`
    个字宽）缩进，但那一截里得什么都没有（`others`：别的段落，压着它就不借）。

    2026-11-02 原格式转换组1：表格右上角手写的「007-15」、底下那一行的「审核」起点各劈出一条列边界，把「注意」
    「片数」几列从中间劈开（多出 0.45～1.7 宽的细列）。**别改成右对齐 / 居中摆进两条边界之间**：试过，跨好几列的
    大格子撞上图纸页上别的字，被并进了别人的格子（「设计说明：」跑到了左边那个「8」后面）。"""
    size = seg.size
    tol = max(SNAP_FREE_PT, SNAP_FREE_EM * size)
    near = [b for b in bounds if -tol <= b - seg.x0 <= min(2.0, tol)]
    if near:
        return min(near, key=lambda b: abs(b - seg.x0)), 0.0
    lefts = [b for b in bounds if b < seg.x0 and seg.x0 - b <= SNAP_INDENT_EM * size]
    if not lefts:
        return None
    b = max(lefts)
    for o in others:
        if o is seg:
            continue
        if min(o.bottom, seg.bottom) - max(o.top, seg.top) > 0 and o.x1 > b and o.x0 < seg.x0:
            return None
    return b, seg.x0 - b


def _border_style(width: float) -> str:
    if width >= 2.5:
        return "thick"
    if width >= 1.5:
        return "medium"
    return "thin"


def layout(grab: PageGrab, params: dict) -> SheetPlan:
    """一页读出来的东西 → 一张工作表怎么摆。纯算术，不碰 openpyxl。"""
    plan = SheetPlan(width=grab.width, height=grab.height, picture=grab.picture)
    if grab.picture:
        return plan
    tol = float(params["snap_pt"])
    gap_em = float(params["gap_em"])
    rules_h, rules_v = _merge_rules(grab.rules, tol)
    segs = _segments(grab.chars, rules_v, gap_em)
    for line in grab.lines:
        # 扫描页：一行字是程序按墨迹找出来、模型认出来的一整行，原样当一段（按字重新连段会把挨得近的
        # 上下两行交错成一行——2026-10-13 第一版实见「NMOF:G 1D1W1GB…」）
        if line:
            seg = _Seg(chars=list(line), ink=True)
            seg.refresh()
            segs.append(seg)
    rules_h = _mark_underlines(segs, rules_h, rules_v)
    vsegs = _vertical_segments(grab.chars, gap_em)
    hposes = [r.pos for r in rules_h]

    # ---- 每段字落在哪个格子里
    for s in segs:
        s.box = _box_of(s, rules_h, rules_v)
    segs = _join_ink_runs(segs)
    segs, plan.header, plan.footer = _page_number(segs, rules_h, grab.width, grab.height)
    boxes: dict = {}
    for s in segs:
        if s.box is not None:
            boxes.setdefault(s.box, []).append(s)
    vbounds = sorted({round(r.pos, 2) for r in rules_v})

    cells: list = []
    indent = 6.0
    padx = 1.5
    for box, members in boxes.items():
        L, T, R, B = box
        if len(members) == 1 and (B - T) <= 2.6 * members[0].size + 4:
            s = members[0]
            gl, gr = s.x0 - L, R - s.x1
            gt, gb = s.top - T, B - s.bottom
            lead = 0.0
            if _centered(gl, gr, _ink_slack(s)):
                h, xs = "center", L
            elif gr < gl:
                h, xs = "right", L
            elif gl > indent and s.ink:
                # 扫描页：往里缩的字写成单元格的缩进（`indent_level`），不在格子中间另劈一条列边界（量墨迹差一两个点
                # 就劈出一条细列，2026-11-02 原格式转换组1 第 2 页「注意」那一格）
                h, xs, lead = "left", L, gl - padx
            elif gl > indent:
                h, xs = "left", s.x0 - padx
            else:
                h, xs = "left", L
            v = "center" if abs(gt - gb) <= max(2.0, 0.25 * (B - T)) else ("top" if gt < gb else "bottom")
            cells.append(_Cell(seg=s, top=T, bottom=B, xs=xs, xe=R, h=h, v=v, rank=0, indent=lead))
            continue
        lines: list = []
        for s in sorted(members, key=lambda s: s.cy):
            for line in lines:
                if abs(line[0].cy - s.cy) <= 0.5 * max(line[0].size, s.size):
                    line.append(s)
                    break
            else:
                lines.append([s])
        for line in lines:
            line.sort(key=lambda s: s.x0)
            if len(line) == 1 and _centered(line[0].x0 - L, R - line[0].x1, _ink_slack(line[0])):
                cells.append(_Cell(seg=line[0], top=0, bottom=0, xs=L, xe=R, h="center", rank=1))
                continue
            starts, leads = [], []
            for k, s in enumerate(line):
                if k == 0 and s.x0 - L <= indent:
                    starts.append(L)
                    leads.append(0.0)
                    continue
                # 格子里不止一块（「制表 …… 审核」、标题那一行右上角手写的「007-17」）：扫描页借现成的列边界
                # （格子左边也算），挨着的直接贴、远一点的写成缩进，不另劈一条（见 `_snap_free`）
                got = (_snap_free(s, sorted({L} | {b for b in vbounds if L < b < R}), segs + vsegs)
                       if s.ink else None)
                if got is not None and (not starts or got[0] >= starts[-1]):
                    starts.append(got[0])
                    leads.append(got[1])
                else:
                    starts.append(max(L, s.x0 - padx))
                    leads.append(0.0)
            for k, s in enumerate(line):
                xs = starts[k]
                xe = starts[k + 1] if k + 1 < len(line) else R
                cells.append(_Cell(seg=s, top=0, bottom=0, xs=xs, xe=max(xe, xs + 0.5), rank=1, indent=leads[k]))
    _align_ink_columns(cells)
    for s in segs:
        if s.box is None:
            got = _snap_free(s, vbounds, segs + vsegs) if s.ink else None
            if got is None:
                cells.append(_Cell(seg=s, top=0, bottom=0, xs=s.x0 - padx, xe=None, rank=2))
            else:
                cells.append(_Cell(seg=s, top=0, bottom=0, xs=got[0], xe=None, rank=2, indent=got[1]))
    for s in vsegs:
        rot = 90 if s.deg == 90 else 180
        cells.append(_Cell(seg=s, top=s.top - 1, bottom=s.bottom + 1, xs=s.x0 - 1, xe=s.x1 + 1,
                           h="center", v="center", rot=rot, rank=3))

    # ---- 不是整格的那几块：上下各留一点空（Excel 画字要比字号高一些），不越过线、不压着邻居
    banded = [c for c in cells if c.rank in (1, 2)]
    for c in banded:
        s = c.seg
        pad = 0.18 * s.size + 0.5
        ceiling, floor = -1e9, 1e9
        if s.box is not None:
            ceiling, floor = s.box[1], s.box[3]
        mx = (s.x0 + s.x1) / 2
        i = bisect_right(hposes, s.top + 0.5)
        for k in range(i - 1, -1, -1):
            if rules_h[k].a - 1 <= mx <= rules_h[k].b + 1:
                ceiling = max(ceiling, rules_h[k].pos)
                break
        j = bisect_left(hposes, s.bottom - 0.5)
        for k in range(j, len(rules_h)):
            if rules_h[k].a - 1 <= mx <= rules_h[k].b + 1:
                floor = min(floor, rules_h[k].pos)
                break
        c.top = max(ceiling, s.top - pad)
        c.bottom = min(floor, s.bottom + pad)
    order = sorted(banded, key=lambda c: c.seg.top)
    for i, a in enumerate(order):
        for b in order[i + 1:]:
            if b.seg.top > a.seg.bottom + 3 * a.seg.size:
                break
            if abs(a.seg.cy - b.seg.cy) < 0.5 * min(a.seg.size, b.seg.size):
                continue                # 并排的两块（同一行），不是上下摞着的
            if a.seg.box is not None and b.seg.box is not None and a.seg.box != b.seg.box:
                continue                # 隔着格子线的两块各管各的高（生产任务单「加工要求」那一栏与右边的正文）
            slack = 2 if a.seg.box is None or b.seg.box is None else 0
            if b.seg.x0 >= a.seg.x1 + slack or a.seg.x0 >= b.seg.x1 + slack:
                continue
            if a.bottom > b.top and a.seg.cy < b.seg.cy:
                mid = (a.seg.bottom + b.seg.top) / 2
                a.bottom = min(a.bottom, max(mid, a.seg.cy))
                b.top = max(b.top, min(mid, b.seg.cy))

    # ---- 边界
    lefts = [c.xs for c in cells] + [r.pos for r in rules_v] + [r.a for r in rules_h] + \
        [f.x0 for f in grab.fills] + [p.x0 for p in grab.pics]
    rights = [c.seg.x1 + 1 for c in cells] + [c.xe for c in cells if c.xe is not None] + \
        [r.pos for r in rules_v] + [r.b for r in rules_h] + [f.x1 for f in grab.fills] + [p.x1 for p in grab.pics]
    tops = [c.top for c in cells] + [r.pos for r in rules_h] + [r.a for r in rules_v] + \
        [f.top for f in grab.fills] + [p.top for p in grab.pics]
    bottoms = [c.bottom for c in cells] + [r.pos for r in rules_h] + [r.b for r in rules_v] + \
        [f.bottom for f in grab.fills] + [p.bottom for p in grab.pics]
    if not lefts:
        return plan
    x_vals = [(r.pos, True) for r in rules_v]
    x_vals += [(c.xs, False) for c in cells] + [(c.xe, False) for c in cells if c.xe is not None]
    x_vals += [(min(lefts), False), (max(rights), False)]
    x_vals += [(f.x0, False) for f in grab.fills] + [(f.x1, False) for f in grab.fills]
    y_vals = [(r.pos, True) for r in rules_h]
    y_vals += [(c.top, False) for c in cells] + [(c.bottom, False) for c in cells]
    y_vals += [(min(tops), False), (max(bottoms), False)]
    y_vals += [(f.top, False) for f in grab.fills] + [(f.bottom, False) for f in grab.fills]
    xs = _on_pixels(_cluster(x_vals, tol * 1.4))
    ys = _on_pixels(_cluster(y_vals, tol))
    if len(xs) < 2:
        xs = [xs[0], xs[0] + 10] if xs else [0.0, 10.0]
    if len(ys) < 2:
        ys = [ys[0], ys[0] + 10] if ys else [0.0, 10.0]
    plan.xs, plan.ys = xs, ys
    ncols, nrows = len(xs) - 1, len(ys) - 1
    vposes = [r.pos for r in rules_v]

    def v_rule_at(k: int, r0: int, r1: int) -> bool:
        """第 k 条列边界上，[r0, r1) 这几行里有没有竖线（占这段高的三成以上）。"""
        x = xs[k]
        i = bisect_left(vposes, x - tol)
        j = bisect_right(vposes, x + tol)
        lo, hi = ys[r0], ys[r1]
        need = 0.3 * (hi - lo)
        for q in range(i, j):
            if min(rules_v[q].b, hi) - max(rules_v[q].a, lo) >= need:
                return True
        return False

    # ---- 落到网格上
    for c in cells:
        c.r0 = _nearest(ys, c.top)
        c.r1 = _nearest(ys, c.bottom)
        if c.r1 <= c.r0:
            c.r1 = min(nrows, c.r0 + 1)
            if c.r1 <= c.r0:
                c.r0 = max(0, c.r1 - 1)
        c.c0 = min(_nearest(xs, c.xs), ncols - 1)
        if c.xe is not None:
            c.c1 = max(c.c0 + 1, min(ncols, _nearest(xs, c.xe)))
    starts: set = set()
    for c in cells:
        for r in range(c.r0, c.r1):
            starts.add((r, c.c0))
    occ: dict = {}
    placed: list = []
    for c in sorted(cells, key=lambda c: (c.rank, c.r0, c.c0)):
        if c.xe is None:
            c1 = c.c0 + 1
            while c1 < ncols and xs[c1] < c.seg.x1 - 0.5:
                if v_rule_at(c1, c.r0, c.r1) or any((r, c1) in starts for r in range(c.r0, c.r1)):
                    break
                c1 += 1
            c.c1 = c1
        # 跟已经摆下的块撞了：先往回缩右边，再缩上下，都不行就并进撞上的那一块（字一个不丢）
        hit = next(((r, k) for r in range(c.r0, c.r1) for k in range(c.c0, c.c1) if (r, k) in occ), None)
        if hit is not None:
            first = min(k for r in range(c.r0, c.r1) for k in range(c.c0, c.c1) if (r, k) in occ)
            if first > c.c0:
                c.c1 = first
            else:
                rows = [r for r in range(c.r0, c.r1) if all((r, k) not in occ for k in range(c.c0, c.c1))]
                if rows:
                    c.r0, c.r1 = rows[0], rows[0] + 1
                else:
                    occ[hit].extra.append(c.seg)
                    plan.squeezed += 1
                    continue
        for r in range(c.r0, c.r1):
            for k in range(c.c0, c.c1):
                occ[(r, k)] = c
        placed.append(c)
    plan.cells = placed

    # ---- 边框：每条线只落在离它最近的那一条网格边上（落两条就画成双线），盖过那一格一半的才画
    for rule in rules_h:
        r = _nearest(ys, rule.pos)
        side = (_border_style(rule.width), rule.color)
        for k in range(ncols):
            lo, hi = xs[k], xs[k + 1]
            if min(rule.b, hi) - max(rule.a, lo) < 0.5 * (hi - lo):
                continue
            if r < nrows:
                plan.borders.setdefault((r, k), {})["top"] = side
            if r > 0:
                plan.borders.setdefault((r - 1, k), {})["bottom"] = side
    for rule in rules_v:
        k = _nearest(xs, rule.pos)
        side = (_border_style(rule.width), rule.color)
        for r in range(nrows):
            lo, hi = ys[r], ys[r + 1]
            if min(rule.b, hi) - max(rule.a, lo) < 0.5 * (hi - lo):
                continue
            if k < ncols:
                plan.borders.setdefault((r, k), {})["left"] = side
            if k > 0:
                plan.borders.setdefault((r, k - 1), {})["right"] = side

    # ---- 底色
    for f in grab.fills:
        for r in range(nrows):
            cy = (ys[r] + ys[r + 1]) / 2
            if not (f.top <= cy <= f.bottom):
                continue
            for k in range(ncols):
                cx = (xs[k] + xs[k + 1]) / 2
                if f.x0 <= cx <= f.x1:
                    plan.fills[(r, k)] = f.color
    plan.pics = list(grab.pics)
    return plan


# ---------------------------------------------------------------- 字串、数字

_PLAIN_NUM = re.compile(r"-?\d+(?:\.\d+)?")
_COMMA_NUM = re.compile(r"-?\d{1,3}(?:,\d{3})+(?:\.\d+)?")


def as_number(text: str):
    """纯数字 → (值, 数字格式)；不是、或者存成数字会走样的 → None。"""
    t = text.strip()
    comma = bool(_COMMA_NUM.fullmatch(t))
    if not comma and not _PLAIN_NUM.fullmatch(t):
        return None
    digits = t.lstrip("-").replace(",", "")
    whole, _, frac = digits.partition(".")
    if len(whole) > 11:
        return None                              # 银行账号、长编号：存成数字会变科学计数法
    if len(whole) > 1 and whole.startswith("0"):
        return None                              # 前导零会被吃掉
    value = float(t.replace(",", ""))
    if not comma and not frac:
        # 整数用常规格式（2026-11-02 原格式转换组1：厂里自己的 Excel 里序号、宽高、片数都是「常规」，
        # 写成「0」显示一样，但人一改成小数就被吃掉小数位）
        return int(value), "General"
    head = "#,##0" if comma else "0"
    fmt = head + ("." + "0" * len(frac) if frac else "")
    return (int(value) if not frac else value), fmt


def _runs(seg: _Seg) -> list:
    """一段字 → [(字, 样式)]，样式一样的连成一截；字与字之间空出来的地方按字宽补空格。"""
    out: list = []
    chars = seg.chars if seg.deg == 0 else sorted(seg.chars, key=lambda c: (c.top if seg.deg == 270 else -c.top))
    if seg.deg == 0:
        chars = sorted(chars, key=lambda c: c.x0)
    prev = None
    for c in chars:
        text = c.ch
        if prev is not None and seg.deg == 0 and c.ch.strip() and prev.ch.strip():
            gap = c.x0 - prev.x1
            space_w = (0.5 if _is_cjk(c.font) else 0.27) * c.size
            if gap > 0.6 * space_w:
                text = " " * max(1, min(40, int(round(gap / space_w)))) + text
        style = (c.font, round(c.size * 2) / 2, c.bold, c.italic, c.color, c.strike)
        if not c.ch.strip() and out:
            style = out[-1][1]
        if out and out[-1][1] == style:
            out[-1] = (out[-1][0] + text, style)
        else:
            out.append((text, style))
        prev = c
    return out


# ---------------------------------------------------------------- 写 Excel

def _paper(width: float, height: float):
    short, long = sorted((width, height))
    for (s, l), code in _PAPERS:
        if abs(short - s) <= 0.03 * s and abs(long - l) <= 0.03 * l:
            return code
    return None


#: 工作簿缺省字体（Normal 样式）与它的数字宽（96 dpi 下几像素）。Excel 的列宽单位就是「几个数字宽」，
#: 跟着缺省字体走：openpyxl 原样写的是 Calibri（主题字体），**中文 Excel 打开时实际按宋体算**（2026-10-13
#: 开发机上用 Excel 量过：宽 10 = 60pt = 80 像素，一个数字宽 8 像素），于是按 Calibri 的 7 像素换算，
#: 整张表宽出 13%、打印时缩到一页又把整页缩小。所以把缺省字体钉死（不带主题），换算按 8 像素。
#: **钉宋体 12 不钉 11**：宋体的数字是半个字宽，11 号在 96 dpi 下是 7.33 像素，屏幕上 Excel 取整成 8，
#: 打印时却按真宽 7.33 排，打出来比屏幕上窄 6%、字挤出格子（同日实测）；12 号正好 8 像素（6pt），
#: 120 / 144 dpi 下也是整像素（10 / 12），屏幕与打印一样宽
_BASE_FONT = "宋体"
_BASE_FONT_SIZE = 12
_BASE_DIGIT_PX = 8


def _col_width(width_pt: float) -> float:
    """列宽 pt → Excel 的列宽单位。

    Excel 把列宽换成像素是 `取整((256 × 宽 + 取整(128 / 数字宽)) / 256 × 数字宽)`：宽取 (像素 − 0.4) / 数字宽，
    换回来正好是那么多像素，不多不少（多一个像素，几十列攒下来整张表就宽出一截）。"""
    px = max(1, int(round(width_pt / _PX)))
    return round((px - 0.4) / _BASE_DIGIT_PX, 6)


def _pin_base_font(wb) -> None:
    """把工作簿的缺省字体钉成宋体 12（见 `_BASE_FONT`）。openpyxl 没有公开的办法改 Normal 样式的字体，
    缺省字体是 `_fonts` 里的第 0 个——换掉它（3.1 上实测：styles.xml 里第 0 个字体变成宋体，Excel 认它）。"""
    from openpyxl.styles import Font

    base = Font(name=_BASE_FONT, sz=_BASE_FONT_SIZE, family=3, charset=134)
    fonts = list(wb._fonts)                         # noqa: SLF001 - 见上
    fonts[0] = base
    wb._fonts = type(wb._fonts)(fonts)              # noqa: SLF001
    try:
        wb._named_styles["Normal"].font = base      # noqa: SLF001 - 写出去时 Normal 样式也指着它
    except Exception:                               # noqa: BLE001
        pass


def _write_sheet(wb, title: str, plan: SheetPlan) -> None:
    from openpyxl.cell.rich_text import CellRichText, TextBlock
    from openpyxl.cell.text import InlineFont
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, OneCellAnchor
    from openpyxl.drawing.xdr import XDRPositiveSize2D
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.page import PageMargins

    ws = wb.create_sheet(title)
    ws.sheet_view.showGridLines = False
    if plan.width > plan.height:
        ws.page_setup.orientation = "landscape"
    else:
        ws.page_setup.orientation = "portrait"
    paper = _paper(plan.width, plan.height)
    if paper is not None:
        ws.page_setup.paperSize = paper
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1

    def add_picture(png: bytes, row: int, row_off: float, col: int, col_off: float, w: float, h: float):
        img = XLImage(io.BytesIO(png))
        marker = AnchorMarker(col=col, colOff=int(col_off * _EMU_PER_PT), row=row, rowOff=int(row_off * _EMU_PER_PT))
        img.anchor = OneCellAnchor(_from=marker, ext=XDRPositiveSize2D(int(w * _EMU_PER_PT), int(h * _EMU_PER_PT)))
        ws.add_image(img)

    if plan.picture:
        # 整页贴图：图从 A1 起照页面原大贴，四边留白取 0（图里本来就带着页边）
        ws.page_margins = PageMargins(left=0, right=0, top=0, bottom=0, header=0, footer=0)
        add_picture(plan.picture, 0, 0, 0, 0, plan.width, plan.height)
        return

    xs, ys = plan.xs, plan.ys
    if not xs or not ys:
        return
    for k in range(len(xs) - 1):
        ws.column_dimensions[get_column_letter(k + 1)].width = _col_width(xs[k + 1] - xs[k])
    for r in range(len(ys) - 1):
        ws.row_dimensions[r + 1].height = round(max(_PX, ys[r + 1] - ys[r]), 2)
    inch = 72.0
    # 右边与下边各让出 _SLACK_PT：Excel 量出来的表比我们算的多一两个点（个别很矮的行它撑高了一点），
    # 多出来就触发「缩到一页」把整页缩小；左上不让，内容的起点照原页
    edges = {"header": 0.0, "footer": 0.0}
    for which, spec in (("header", plan.header), ("footer", plan.footer)):
        if not spec:
            continue
        align, text, size, edge = spec
        hf = ws.oddHeader if which == "header" else ws.oddFooter
        part = getattr(hf, align)
        part.text = _ILLEGAL.sub("", text)
        part.size = round(size * 2) / 2
        part.font = f"{_BASE_FONT},Regular"
        edges[which] = max(0.0, edge / inch)
    ws.page_margins = PageMargins(left=max(0.0, xs[0] / inch),
                                  right=max(0.0, (plan.width - xs[-1] - _SLACK_PT) / inch),
                                  top=max(0.0, ys[0] / inch, edges["header"]),
                                  bottom=max(0.0, (plan.height - ys[-1] - _SLACK_PT) / inch, edges["footer"]),
                                  header=edges["header"], footer=edges["footer"])
    ws.print_area = f"A1:{get_column_letter(len(xs) - 1)}{len(ys) - 1}"

    def font_of(style, underline: bool):
        name, size, bold, italic, color, strike = style
        return Font(name=name, size=size, bold=bold or None, italic=italic or None,
                    underline="single" if underline else None, color=color or None, strike=strike or None)

    for c in plan.cells:
        if c.r1 - c.r0 > 1 or c.c1 - c.c0 > 1:
            ws.merge_cells(start_row=c.r0 + 1, start_column=c.c0 + 1, end_row=c.r1, end_column=c.c1)
        runs = [(_ILLEGAL.sub("", t), st) for t, st in _runs(c.seg)]
        for extra in c.extra:
            more = [(_ILLEGAL.sub("", t), st) for t, st in _runs(extra)]
            if more:
                runs.append((" " + more[0][0], more[0][1]))
                runs.extend(more[1:])
        if not runs:
            continue
        cell = ws.cell(row=c.r0 + 1, column=c.c0 + 1)
        text = "".join(t for t, _s in runs)
        cell.font = font_of(runs[0][1], c.seg.underline)
        num = as_number(text) if len(runs) == 1 else None
        if num is not None:
            cell.value = num[0]
            cell.number_format = num[1]
        elif len(runs) > 1:
            blocks = []
            for t, (name, size, bold, italic, color, strike) in runs:
                blocks.append(TextBlock(InlineFont(rFont=name, sz=size, b=bold or None, i=italic or None,
                                                   u="single" if c.seg.underline else None,
                                                   color=color or None, strike=strike or None), t))
            cell.value = CellRichText(blocks)
        else:
            cell.value = text
        level = indent_level(c.indent) if c.h == "left" else 0
        cell.alignment = Alignment(horizontal=c.h, vertical=c.v, wrap_text=False, text_rotation=c.rot,
                                   indent=level or 0)

    side_cache: dict = {}
    border_cache: dict = {}

    def side(spec):
        got = side_cache.get(spec)
        if got is None:
            got = side_cache[spec] = Side(style=spec[0], color=spec[1] or None)
        return got

    for (r, k), sides in plan.borders.items():
        key = tuple(sorted(sides.items()))
        got = border_cache.get(key)
        if got is None:
            got = border_cache[key] = Border(**{name: side(spec) for name, spec in sides.items()})
        ws.cell(row=r + 1, column=k + 1).border = got
    fill_cache: dict = {}
    for (r, k), color in plan.fills.items():
        got = fill_cache.get(color)
        if got is None:
            got = fill_cache[color] = PatternFill(fill_type="solid", fgColor=color)
        ws.cell(row=r + 1, column=k + 1).fill = got

    for pic in plan.pics:
        col = max(0, min(len(xs) - 2, bisect_right(xs, pic.x0) - 1))
        row = max(0, min(len(ys) - 2, bisect_right(ys, pic.top) - 1))
        add_picture(pic.png, row, max(0.0, pic.top - ys[row]), col, max(0.0, pic.x0 - xs[col]),
                    pic.x1 - pic.x0, pic.bottom - pic.top)


_SHEET_BAD = re.compile(r"[\\/?*\[\]:]")


def _sheet_title(name: str, index: int, taken: list) -> str:
    """工作表名：起好的名字（去掉 Excel 不收的字、最多 31 个字）；没有、或者跟前面的重了（Excel 不分大小写）
    就用「第N页」。"""
    title = _SHEET_BAD.sub("", str(name or "")).strip().strip("'")[:31]
    used = {t.lower() for t in taken}
    if not title or title.lower() in used:
        title = f"第{index}页"
    k = 2
    base = title
    while title.lower() in used:
        title = f"{base[:28]}_{k}"
        k += 1
    return title


def build_workbook(pages: list, params: dict):
    """几页读出来的东西 → openpyxl 工作簿（一页一张表）+ 一张统计。"""
    from openpyxl import Workbook

    wb = Workbook()
    _pin_base_font(wb)
    wb.remove(wb.active)
    stats = {"pictures": [], "curves": 0, "big_pics": 0, "extra_pics": 0, "squeezed": 0, "blank": [],
             "vision": [], "vision_failed": [], "model": ""}
    for i, grab in enumerate(pages, start=1):
        plan = layout(grab, params)
        _write_sheet(wb, _sheet_title(grab.sheet_name, i, wb.sheetnames), plan)
        if grab.picture:
            stats["pictures"].append((i, grab.picture_why))
            if grab.vision_note:
                stats["vision_failed"].append((i, grab.vision_note))
        elif not plan.cells and not plan.pics:
            stats["blank"].append(i)
        if grab.vision:
            stats["vision"].append(i)
            stats["model"] = grab.vision
        stats["curves"] += grab.curves
        stats["big_pics"] += grab.big_pics
        stats["extra_pics"] += grab.extra_pics
        stats["squeezed"] += plan.squeezed
    for i, why in stats["vision_failed"]:
        print(f"[pdf_excel] 第{i}页扫描件没认成字，整页贴图：{why}", file=sys.stderr, flush=True)
    return wb, stats


def export_pdf_same_xlsx(src: str | Path, *, conn=None, progress=None, should_stop=None,
                         **_ignored) -> tuple[str, str]:
    """整理页「转 Excel · 照原样排版」那条出口：一份 PDF → 一份版面、字体照原样的 xlsx。"""
    from bll.formats.sniff import sniff

    p = Path(str(src))
    if not p.is_file():
        return "", f"找不到文件：{p.name}"
    got = sniff(p)
    if not got.is_pdf:
        return "", f"「{p.name}」不是 PDF，照原样排版只转 PDF。"
    params = load_params()
    pages, total, why, stopped = read_pdf(p, params, progress=progress, should_stop=should_stop)
    if stopped:
        return "", "已停下，这一次没有出文件。"
    if why:
        return "", why
    if not pages:
        return "", "这份 PDF 一页都没有。"
    try:
        wb, _stats = build_workbook(pages, params)
    except Exception as exc:                     # noqa: BLE001 - 细节进日志，界面给人话
        print(f"[pdf_excel] 排 {p.name} 出错: {exc!r}", file=sys.stderr, flush=True)
        return "", "照原样排这份 PDF 时出错了。"
    if should_stop is not None and should_stop():
        return "", "已停下，这一次没有出文件。"
    try:
        from bll.exports import export_root

        out = Path(export_root()) / f"{p.stem}_照原样_{clock.stamp()}.xlsx"
        wb.save(str(out))
    except OSError as exc:
        return "", f"存不下这份 Excel：{errtext.said(exc)}"
    if conn is not None:
        try:
            from bll.store.stores import register_export

            register_export(conn, str(out), doc_kind=DOC_KIND)
        except Exception as exc:                 # noqa: BLE001 - 登记不进档案不算没转成
            print(f"[pdf_excel] 登记失败: {exc!r}", file=sys.stderr, flush=True)
    if total > len(pages):
        return str(out), f"已照原样转成 Excel：这份 PDF 有 {total} 页，转了前 {len(pages)} 页，一页一张表，出到 {out.name}。"
    return str(out), f"已照原样转成 Excel：{len(pages)} 页，一页一张表，出到 {out.name}。"
