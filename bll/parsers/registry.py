"""文件格式识别：导入链路认的那套**老格式名**，判据交给 `bll/formats/sniff.py`。

识别的是**格式**不是语义（料单还是合同由调用方按内容/文件名决定）；
判不出来如实返回 "unknown"，不猜（铁律 3）。

2026-10-04（卡顿与瘦身 W09）：`detect_format` 改成 `sniff` 上面的一层薄适配。
在此之前这里自己判一遍——PDF 用 pdfplumber 抽第 1 页文字（2.37MB 的矢量图纸 PDF 实测 4.1~6 秒，
真实 11.5MB 的有 89 秒的记录，而且判成「扫描件」），OLE2 / ZIP 容器看后缀分 xls / doc、xlsx / docx，
DXF 没有魔数就判 unknown、再由调用方按 `.dxf` 后缀补丁。格式页（2026-09-16）与核对框（2026-09-17）
早已换成按内容判档的 `sniff`，导入、对话卡片、文件夹扫描还在走老的这份——同一份文件两边判得不一样
（带扫描 App 水印的扫描件老判据说「文字版」，于是被交给任务单解析器存成空壳任务单）。
现在判据只有 `sniff` 一份，本模块只负责把它的档名换成老词表：

- sheet → xls / xlsx（`sniff.sheet_format` 看容器魔数）；
- drawing → dwg（AC10 魔数）/ dxf；
- 后缀叫 .xls / .xlsx、内容是网页的 → xls_html（老规矩保留：不少 ERP 的「导出 Excel」其实是
  HTML 表格改名，sniff 只认开头 4KB 里带 `<table` 的，带大段样式表的假件靠这一条兜住）；
  sniff 判成 xls_html（开头看得见 `<table`）的不管叫什么名字都照用；
- pdf_vector 但第 1 页写着生产任务单 / 合同抬头的 → pdf_text（画满表格线的单据，见 `legacy_kind`）；
  第 1 页就是一张逐片明细表的（编号 / 宽 / 高 / 数量各占一格的表头、下面一行行写着数，第 1 页或最后一页有「合计」，
  而且第 1 页的矢量内容几乎都是这张表——带明细表的矢量编号图照旧是图纸）同样 → pdf_text（员工那份尺寸表从 Excel
  打成的 PDF，2026-11-09 武清，见 `_looks_like_piece_list`）；
- 其余（pdf_text / pdf_scan / pdf_vector / pdf_scan_marked / docx / doc / csv / text / image /
  xls_html / unknown）原名照用。

**这份换名只此一处**（`legacy_kind`）：对话卡片 `ui/widgets/file_drop.sniff_fmt` 与核对框
`bll/check/from_files.read_into` 原先各抄了一份，现在都调这里。
魔数常量（`_OLE2_MAGIC` 那几个）与 `dwg_version` 留在本模块：`sniff`、`dwg/service`、`dxf_reader`
与测试都从这里取。
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

# DWG 版本魔数（AC1032=2018族, AC1027=2013族, AC1024=2010, AC1021=2007, AC1018=2004, AC1015=2000）
_DWG_MAGIC_PREFIX = b"AC10"
_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ZIP_MAGIC = b"PK\x03\x04"
_PDF_MAGIC = b"%PDF"
_JPEG_MAGIC = b"\xff\xd8\xff"
_PNG_MAGIC = b"\x89PNG"
#: 二进制 DXF 的抬头（AutoCAD 写的固定 22 字节：文字 + CR LF SUB NUL）。DXF 文本版没有魔数，
#: 二进制版有——而且它满是 NUL，按文本认的那条路认不出它（2026-10-04 W09 补）
_BINARY_DXF_MAGIC = b"AutoCAD Binary DXF\r\n\x1a\x00"

#: 后缀是这几个、内容是网页的，才叫「网页表格改名的假 Excel」（老规矩，见文件头）
_XLS_HTML_SUFFIXES = (".xls", ".xlsx")


def detect_format(path: str | Path) -> str:
    """返回老格式名：xls / xlsx / docx / doc / pdf_text / pdf_scan / pdf_vector / pdf_scan_marked /
    dwg / dxf / image / csv / text / xls_html / unknown。永不抛。

    判据是 `bll.formats.sniff.sniff`（只看内容；PDF 交给 pdfium，几毫秒到几十毫秒），
    这里只换名（`legacy_kind`）。
    """
    from bll.formats.sniff import sniff

    try:
        got = sniff(path)
    except Exception:  # noqa: BLE001 - sniff 自己不抛；万一抛了也别让识别层把调用方拖垮
        return "unknown"
    kind = legacy_kind(got, path)
    if kind == "unknown":
        kind = _suffix_fallback(Path(str(path)))
    return kind


def _suffix_fallback(p: Path) -> str:
    """内容上判不出时，导入 / 文件夹扫描这套老词表最后看一眼后缀（老 `detect_format` 就是这么分的）。

    只放在 `detect_format` 里，**不进 `legacy_kind`、更不进 sniff**：格式页与核对框要的是
    「判不出就如实说判不出」（sniff 的 why），导入这边要的是老行为不变——
    - 打不开的压缩包叫 .xlsx / .xlsm / .xls → xlsx，叫 .docx → docx（读的那一侧打不开会自己说）；
    - 叫 .xls / .xlsx、开头是网页标记、编码既不是 UTF-8 也不是 GBK 的 → xls_html
      （sniff 解不出字就判 unknown，老判据只看字节）。
    """
    ext = p.suffix.lower()
    head = _head(p, 512)
    if not head:
        return "unknown"
    if head.startswith(_ZIP_MAGIC):
        if ext in (".xlsx", ".xlsm", ".xls"):
            return "xlsx"
        if ext == ".docx":
            return "docx"
        return "unknown"
    if ext in _XLS_HTML_SUFFIXES and _looks_like_html(head):
        return "xls_html"
    return "unknown"


def legacy_kind(got, path: str | Path | None = None) -> str:
    """把 `sniff` 判出来的档（`got.kind`）换成导入链路那套老格式名。**换名只此一处**。

    `path` 留空就用 `got.path`。sheet 与 drawing 要再看一眼文件头（容器魔数、DWG 魔数），
    xls_html 要看后缀（见文件头）；文件这时读不了就返回 "unknown"，不猜。
    """
    kind = str(getattr(got, "kind", "") or "unknown")
    p = Path(str(path if path is not None else getattr(got, "path", "")))
    if kind == "sheet":
        from bll.formats.sniff import sheet_format

        return sheet_format(p, got) or "unknown"
    if kind == "drawing":
        head = _head(p, 8)
        if head is None:
            return "unknown"
        return "dwg" if head.startswith(_DWG_MAGIC_PREFIX) else "dxf"
    if kind == "xls_html":
        # sniff 自己在开头看见了 <table>：不管叫什么名字都是网页表格（核对框从云端取回的文件
        # 按对象键命名、没有后缀，原先在这里被改判成纯文本，于是整份网页标记被逐行比，复核实见）
        return "xls_html"
    if kind == "text":
        if p.suffix.lower() in _XLS_HTML_SUFFIXES:
            head = _head(p, 512)
            if head is not None and _looks_like_html(head):
                return "xls_html"
        return "text"
    if kind == "pdf_vector" and _pdf_page_one_is_a_document(p):
        # 路径分段过了「图纸」那道线、首页却写着生产任务单 / 合同抬头的，是**画满了表格线的单据**
        # 不是图纸（复核实测：ReportServer.pdf 380 页任务单里 105 页过线，最多 2879 段）。
        # 首页就是一张逐片明细表的同理（2026-11-09 武清：员工尺寸表打成的 PDF 1625 段，原先当图纸读、一行明细都不读）。
        # 判档那道线不动（格式页转 CAD 靠它）；导入、对话卡片、核对框按文字版走
        return "pdf_text"
    if kind == "pdf_vector" and _pdf_page_one_outlined(p):
        # **首页的字是画成线条的**（文字转了曲线，2026-11-08 南玻那份生产加工单）：路径分段过线是因为每个字都是一块
        # 填充的轮廓，不是图纸。照扫描件走——导入只登记、收件箱与核对框渲染成图读（`content._read_pdf` 逐页认）。
        # 判档那道线照旧不动（格式页转 CAD 靠它）
        return "pdf_scan"
    return kind


def _pdf_page_one_outlined(p: Path) -> bool:
    """矢量 PDF 的第 1 页是不是「字画成了线条」（`pdf_classify.outlined_text`）。读不了就当不是（照图纸说）。"""
    try:
        from bll.dwg.pdf_classify import outlined_text, page_stats
        from bll.formats.content import _pdf_text_pages  # noqa: PLC2701 - 同仓，抽字只此一份

        stats = page_stats(p, [1]).get(1)
        if stats is None:
            return False
        pages, _total, _why = _pdf_text_pages(p, 1)
        chars = len((pages[0][1] if pages else "").strip())
        return outlined_text(stats, chars)
    except Exception:  # noqa: BLE001 - 读不出就照图纸说，别让识别层抛
        return False


#: 生产任务单号（同 `pdf_task_sheet._TASK_NO_RE`）
_TASK_NO_RE = re.compile(r"JX\d{9}\.\d+")


def _pdf_page_one_is_a_document(p: Path) -> bool:
    """矢量 PDF 的第 1 页是不是生产任务单 / 加工承揽合同 / 一张逐片明细表。读不了就当不是（保守：照图纸说）。

    **只用 pdfium 抽字**（几毫秒到几十毫秒），绝不在这里开 pdfplumber——
    真实矢量图纸上它有 89 秒的记录。判据同两个解析器认单据的抬头：
    任务单 = 「生产任务单」+ JX 任务单号；合同 = 同 `pdf_contract.is_contract_pdf`。
    逐片明细表（2026-11-09 武清 critic-7）见 `_looks_like_piece_list`：第 1 页的字里先得有那几个表头词，
    才去逐字取位置；「合计」不在第 1 页时多看一眼最后一页（员工那份 2 页，合计在第 2 页末尾）——只抽那一页的字。
    `content._read_pdf_figures` 与 `drawings._add_pdf_figures` 也问这一句（是单据就不按轮廓找玻璃），判据只此一份。
    """
    return bool(_pdf_page_one_kind(p))


def _pdf_page_one_is_a_piece_list(p: Path) -> bool:
    """矢量 PDF 是不是一张打印出来的逐片明细表（只问这一种；写着任务单 / 合同抬头的回 False）。

    给读内容那一侧用（2026-11-09 critic-7）：这种 PDF 照文字版划表、不挂「图上散着的标注」那一句。
    任务单 / 合同那两种照旧由各自的解析器读，别为它们多划几十页表。"""
    return _pdf_page_one_kind(p) == "piece_list"


#: `_pdf_page_one_kind` 的结果按文件的这一版（路径 + 改动时间 + 大小）记几十份（2026-11-09 第二轮）：读一份矢量图纸 PDF 时
#: `legacy_kind`、`content.read_content`（认打印出来的明细表）、按轮廓读之前那一句各问一次，大图纸开一次第 1 页就要一两秒
_KIND_MEMO: dict = {}
_KIND_MEMO_MAX = 64


def _pdf_page_one_kind(p: Path) -> str:
    """"titled"（第 1 页写着生产任务单 / 加工承揽合同的抬头）/ "piece_list"（一张逐片明细表）/ ""（照图纸说）。
    同一份文件的同一版只真读一次（`_KIND_MEMO`）；文件读不了（状态都取不到）就不记。"""
    try:
        st = p.stat()
        key = (str(p), st.st_mtime_ns, st.st_size)
    except OSError:
        key = None
    if key is not None and key in _KIND_MEMO:
        return _KIND_MEMO[key]
    got = _pdf_page_one_kind_read(p)
    if key is not None:
        if len(_KIND_MEMO) >= _KIND_MEMO_MAX:
            _KIND_MEMO.clear()
        _KIND_MEMO[key] = got
    return got


def _pdf_page_one_kind_read(p: Path) -> str:
    """`_pdf_page_one_kind` 真读的那一半。"""
    grab = None
    titled = False
    try:
        import pypdfium2 as pdfium

        from bll import pdfium_guard
        from bll.formats.content import page_text

        # 开、抽第 1 页、关是锁里的一段（bll/pdfium_guard；对话页放文件判档在界面线程上走到这里）
        with pdfium_guard.held():
            doc = pdfium.PdfDocument(str(p))
            try:
                if len(doc) < 1:
                    return ""
                page = doc[0]
                textpage = page.get_textpage()
                try:
                    text = re.sub(r"\s+", "", page_text(textpage))
                    titled = _titled_document(text)
                    if not titled and _piece_list_words(text):
                        grab = _grab_piece_list(doc, page, textpage, text)
                finally:
                    textpage.close()
                    page.close()
            finally:
                pdfium_guard.close_quietly(doc)
    except Exception:  # noqa: BLE001 - 读不出就照图纸说，别让识别层抛
        return ""
    if titled:
        return "titled"
    if grab is None:
        return ""
    try:
        return "piece_list" if _looks_like_piece_list(grab) else ""
    except Exception:  # noqa: BLE001 - 认不出就照图纸说
        return ""


def task_sheet_title(text: str) -> bool:
    """第 1 页（已去空白的字）写着「生产任务单」+ JX 任务单号：厂里 ERP 出的生产任务单（照版式读、不问模型，用户 12-16；
    导入、重解析靠它先分出任务单，`pdf_contract.is_task_sheet_pdf`）。"""
    return "生产任务单" in text and bool(_TASK_NO_RE.search(text))


def _titled_document(text: str) -> bool:
    """第 1 页（已去空白的字）写着生产任务单 / 加工承揽合同的抬头。"""
    if task_sheet_title(text):
        return True
    if "加工承揽合同" in text:
        return True
    return "合同号" in text and "供方" in text and "需方" in text


# ---- 逐片明细表打印成的 PDF（2026-11-09 武清 critic-7）
#
# 员工那份尺寸表（「武清区示范区第一批东立面，下沉庭院.pdf」，比 xlsx 新）是从 Excel 打成的 PDF：表格线把第 1 页的
# 路径分段推到 1625 段，过了「图纸」那道线（`pdf_classify` 的 500），于是当矢量图纸读、一行明细都不读，放进核对框 2
# 报「这一次什么都没核成」。判档那道线不动（格式页转 CAD 靠它），这里认出「它其实是一张表」改判成文字版。
# 认法（五条一起才算，宁可认不出照图纸说，也别把一张图纸认成表）：
# 1. 第 1 页的字里有「宽」「高」「数」，有「编号」或「位置」这类编号列名（`_piece_list_words`，便宜的一道）；
# 2. 第 1 页或最后一页写着「合计」；
# 3. 第 1 页有一行，编号、宽、高、数量各占一格（表头认法是本文件里的 `_header_cell`，只给判档用）；
# 4. 这一行下面至少 `_PIECE_ROWS_MIN` 行宽 / 高 / 数量三列里至少两列写着数，而且这样的行占到第 1 页（除表头外）各行的
#    `_PIECE_ROWS_SHARE`——第 1 页主要就是这张表。一句「编号、宽高、数量以料单为准」的说明（整句是一格）、
#    图纸角上一张小明细表（图上别处的标注、图签占了大半行）都过不了；
# 5. **这一页上的矢量内容几乎都是这张表**（2026-11-09 第二轮，复核 sheetsUi 新问题第 3 条）：第 1 页路径分段里落在这张表里的
#    占 `_PIECE_VECTOR_SHARE` 以上（`_vectors_are_the_table`）。只看字的前四条拦不住一张带「编号 | 宽 | 高 | 数量」明细表的
#    矢量编号图——编号标注排成几行、明细表又占了第 1 页一半以上的字行，于是被认成表、不再按轮廓读出图上的玻璃（复核用
#    reportlab 现画的：12 片带编号的轮廓、800 条线、一张 12 行带合计的明细表，HEAD 读出 12 片、第一轮那一版 0 片）。
#    员工那份尺寸表 1625 段全在表里（1.000），现画的几张带明细表的图纸 0.07～0.24。表的范围先由字定（表头那几格到最后一行
#    写着数的，横向只收表头那一片里的字），再并上压着这片字的路径（表格线、格子；比这片字大出一半以上的不算——图框、
#    整张图的外框会把整页并进来）；路径按它的外框中心算在不在表里，页外画的（跨页的合并格画到了纸外）先裁到页面上。
# 字的位置用 pdfium 的宽松字框（全角括号这种字形窄的字不会把一格断开），按页面的 /Rotate 转到人看到的方向
# （同 `pdf_vector._rotate_page`）；pdfium 在两段文字对象之间补的那个字（IsGenerated）当一格的边界。路径只取第 1 页
# 顶层对象的外框与分段数（表单对象整个算一个，里面的分段加起来），全在 pdfium 里、不开 pdfplumber。
# 这几个数是认表的手感参数，不是业务限值（同上面认抬头的那几个词）。

#: 最后一页（或第 1 页）写着这个词，才算一张打印出来的明细表
_PIECE_TOTAL_WORD = "合计"
#: 表头下面写着数的行：至少这么多行、至少占第 1 页（除表头外）各行的这么多
_PIECE_ROWS_MIN = 2
_PIECE_ROWS_SHARE = 0.5
#: 第 1 页最多逐字取这么多个字：再多就不是一张简单的表（照图纸说），也不让一张满是标注的图纸在锁里取太久
_PIECE_MAX_CHARS = 60000
#: 同一行：两段字的中线差不过字高的这么多；同一格：前后两个字之间空出不到字高的这么多
_SAME_LINE = 0.5
_SAME_CELL = 0.6
#: 表头上一格认不出、和后面紧挨着（空出不到一个字高）的一两格并起来认得出的照并（「数 量/片」被写成了两段）
_MERGE_GAP = 1.0
#: 一格里只有一个数（「3592」「1381.3」「1,234」）
_PLAIN_NUM_RE = re.compile(r"^\d+(?:[.,]\d+)*$")
#: 第 1 页的路径分段至少这么多落在这张表里，才算「这一页的矢量内容几乎都是这张表」（认法第 5 条，2026-11-09）
_PIECE_VECTOR_SHARE = 0.9
#: 压着表里那片字的路径，外框面积比那片字大出这么多倍的不并进表的范围（图框、整张图的外框）
_PIECE_FRAME_GROW = 1.5
#: 第 1 页顶层对象超过这么多个就不逐个量路径（照图纸说）：一张简单的表打成 PDF 不过几千个对象
_PIECE_MAX_OBJECTS = 50000
#: 表单对象往里数分段最多套这么多层
_PIECE_FORM_DEPTH = 8


def _piece_list_words(compact: str) -> bool:
    """第 1 页的字里有没有逐片明细表头会用到的那几个字（只看字，便宜；过了才逐字取位置）。"""
    if not all(ch in compact for ch in ("宽", "高", "数")):
        return False
    if "编号" in compact:
        return True
    return any(w in compact for w in _POSITION_HEADERS)


def _grab_piece_list(doc, page, textpage, first: str) -> dict | None:
    """在锁里调：第 1 页每个字的宽松字框（转到人看到的方向）+ 第 1 页（`first`，已去空白）/ 最后一页有没有「合计」。
    「合计」两页都没有就不逐字取（回 None）。取完全是 Python 数，认表在锁外做。
    同一趟再取第 1 页每个顶层路径的外框与分段数（`_grab_paths`，认法第 5 条用），连同转好方向的页面尺寸。"""
    import pypdfium2.raw as raw

    from bll import pdfium_guard
    from bll.dwg.pdf_vector import _rotate_page  # noqa: PLC2701 - 同仓，/Rotate 的转法只此一份
    from bll.formats.content import char_code, page_text

    total = _PIECE_TOTAL_WORD in first
    if not total and len(doc) > 1:
        last = doc[len(doc) - 1]
        tail = last.get_textpage()
        try:
            total = _PIECE_TOTAL_WORD in re.sub(r"\s+", "", page_text(tail))
        finally:
            tail.close()
            last.close()
    if not total:
        return None
    count = int(textpage.count_chars())
    if count > _PIECE_MAX_CHARS:
        return None
    rotation = int(raw.FPDFPage_GetRotation(page.raw)) * 90
    box_l, box_b, box_r, box_t = (float(v) for v in page.get_bbox())
    turn, size = _rotate_page(rotation, box_r - box_l, box_t - box_b)
    chars: list = []
    for i in range(count):
        if i and i % 4096 == 0:
            pdfium_guard.breathe()
        if raw.FPDFText_IsGenerated(textpage.raw, i) == 1:
            chars.append(None)                          # pdfium 补的空格 / 换行：两段文字对象之间，当一格的边界
            continue
        code = char_code(raw, textpage.raw, i)          # 行尾断字的「-」照「-」认（content._PDFIUM_HYPHEN）
        if not code:
            continue
        ch = chr(code)
        if ch.isspace():
            continue                                    # 原件里写的空格（「数 量」）不断格，交给下面按距离判
        l, b, r, t = textpage.get_charbox(i, loose=True)
        if r <= l or t <= b:
            continue
        x1, y1 = turn(l - box_l, b - box_b)
        x2, y2 = turn(r - box_l, t - box_b)
        chars.append((min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2), ch))
    return {"chars": chars, "paths": _grab_paths(page, turn, box_l, box_b),
            "size": (float(size[0]), float(size[1]))}


def _grab_paths(page, turn, box_l: float, box_b: float) -> list | None:
    """在锁里调：第 1 页每个顶层对象里的路径 → [(左, 下, 右, 上, 分段数)]（转到人看到的方向，同字的那一套）。

    表单对象整个算一个（外框用它自己在页面上的外框，分段数把里面套着的路径都加上）——表单里子对象的外框是表单自己的坐标，
    逐个换算不值当：一张表打成 PDF 时整个表单都在表里，一张图纸包成一个表单时它的外框就是整张图（照图纸说，安全的那一边）。
    对象多过 `_PIECE_MAX_OBJECTS` 回 None（照图纸说）。"""
    import ctypes

    import pypdfium2.raw as raw

    from bll import pdfium_guard

    count = int(raw.FPDFPage_CountObjects(page.raw))
    if count > _PIECE_MAX_OBJECTS:
        return None
    left, bottom = ctypes.c_float(), ctypes.c_float()
    right, top = ctypes.c_float(), ctypes.c_float()

    def segments(obj, depth: int) -> int:
        kind = raw.FPDFPageObj_GetType(obj)
        if kind == raw.FPDF_PAGEOBJ_PATH:
            return max(0, int(raw.FPDFPath_CountSegments(obj)))
        if kind == raw.FPDF_PAGEOBJ_FORM and depth < _PIECE_FORM_DEPTH:
            return sum(segments(raw.FPDFFormObj_GetObject(obj, k), depth + 1)
                       for k in range(int(raw.FPDFFormObj_CountObjects(obj))))
        return 0

    out: list = []
    for i in range(count):
        if i and i % 4096 == 0:
            pdfium_guard.breathe()
        obj = raw.FPDFPage_GetObject(page.raw, i)
        segs = segments(obj, 0)
        if segs <= 0:
            continue
        if not raw.FPDFPageObj_GetBounds(obj, ctypes.byref(left), ctypes.byref(bottom),
                                         ctypes.byref(right), ctypes.byref(top)):
            continue
        x1, y1 = turn(left.value - box_l, bottom.value - box_b)
        x2, y2 = turn(right.value - box_l, top.value - box_b)
        out.append((min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2), segs))
    return out


def _piece_runs(chars: list) -> list[dict]:
    """一格一格：pdfium 补的边界、换了一行、空出半个多字高都断开。每格 {l, r, cy, h, text}（y 向上）。"""
    runs: list[dict] = []
    cur: dict | None = None
    for c in chars:
        if c is None:
            cur = None
            continue
        l, b, r, t, ch = c
        h = t - b
        cy = (b + t) / 2
        if cur is not None:
            size = max(h, cur["h"])
            if (abs(cy - cur["cy"]) > _SAME_LINE * size or l - cur["r"] > _SAME_CELL * size
                    or r < cur["l"]):
                cur = None
        if cur is None:
            cur = {"l": l, "r": r, "cy": cy, "h": h, "text": ch}
            runs.append(cur)
        else:
            cur["text"] += ch
            cur["l"], cur["r"] = min(cur["l"], l), max(cur["r"], r)
    return runs


def _piece_lines(runs: list[dict]) -> list[list[dict]]:
    """按中线分行（从上到下），行里从左到右。"""
    lines: list[list[dict]] = []
    ref: list[tuple[float, float]] = []
    for run in sorted(runs, key=lambda r: -r["cy"]):
        if ref and abs(ref[-1][0] - run["cy"]) <= _SAME_LINE * max(run["h"], ref[-1][1]):
            lines[-1].append(run)
            continue
        lines.append([run])
        ref.append((run["cy"], run["h"]))
    for line in lines:
        line.sort(key=lambda r: r["l"])
    return lines


# ---- 判档用的逐片表头词（2026-12-18 第四笔 B6，从 `piece_table` 挪来）
#
# 为什么词还留在这儿：判档在界面线程上、放文件的当口跑，**不许问模型**（铁律 12 旁的线程规矩），所以「这一行像不像逐片明细的表头」
# 只能按字认；真读表（Excel / PDF / 图片 / 图纸 / Word）一律交模型认列（`bll/formats/column_map`）。这几个词只给下面
# `_header_role` / `_piece_header` / `_piece_list_words` 判「这一页是不是一张打印出来的明细表」用，别处别借，也别再往里加词。

#: 没有「编号」列时当编号的那一列（2026-10-19 比对组组5 客户报价单的「位置」；2026-11-01 比对组组10 下单汇总的「使用部位」，
#: 员工合同编号列写的正是「一区一层东侧」这些）。表上另有「编号」列时让它。
#: **光秃秃的「部位」不认**：程序自己出的「玻璃尺寸统计」表头就是「部位」（「栏板玻璃」这种是哪一类，不是用在哪儿），
#: 而且宽高写「缺数据」的那几行程序读表只收数字、会悄悄丢掉——那张表照旧交给模型
_POSITION_HEADERS = ("位置", "使用部位", "安装部位", "使用位置", "安装位置")
#: 只写一个「高」「宽」字、后面直接是单位或字母的表头（「高（mm）」「宽(mm)」「高H」，2026-11-01 比对组组10）；
#: 「高度」「宽度」开头的照旧另认。「宽边」「高差」这类不算
_HEIGHT_RE = re.compile(r"^高(?:[（(]|[Hh](?![A-Za-z])|$)")
_WIDTH_RE = re.compile(r"^宽(?:[（(]|[Ww](?![A-Za-z])|$)")
#: 我们自己出的图纸清单 / 玻璃尺寸表里异形片分了列（「宽1（mm）」「宽2」「高1」…，2026-11-24）：第一个当宽 / 高那一列，
#: 后面几个记成 `width_mm+<列号>` / `height_mm+<列号>`，读的时候取几格里最大的那一个（= 外接框的宽 / 高，同出表那一边
#: `features.side_lists`）。不认的话那两份产物再放进核对框、整理框，一片都读不回来
_NUMBERED_SIDE_RE = re.compile(r"^(宽|高)([1-9]\d?)(?:[（(].*)?$")


#: 弯钢半径那一列认这几种表头——括号里的单位、结尾的「mm」「R」去掉之后整格等于其中一个（2026-11-09 复核 sheets-10 / checkui-8）。
#: 原先「以『半径』开头或结尾」都算，「圆角半径」「倒角半径」「孔半径」「R角半径」被读成弯钢半径，平的淋浴房玻璃转合同时
#: 编号下写「R50」、配置许写「弯」；表头带单位的「弯钢半径(mm)」又整列不认。
#: 「半径」开头的（「半径值」「半径大小」「半径(mm)」）照旧认，同改动之前（2026-11-09 第二轮：第一轮收成整格相等，这几种被漏掉了）
_RADIUS_HEADERS = ("半径", "弯钢半径", "弯弧半径", "弯曲半径", "曲率半径")
#: 表头里带这两样字的是圆角、倒角、R角、转角、孔的半径，不是弯钢半径（「半径（圆角）」也不算）
_NOT_BENDING_RADIUS_RE = re.compile(r"[角孔]")


def _is_radius_header(compact: str) -> bool:
    name = unicodedata.normalize("NFKC", compact)
    if _NOT_BENDING_RADIUS_RE.search(name):
        return False
    if name.startswith("半径"):
        return True
    name = re.sub(r"\([^()]*\)", "", name)                    # 「(mm)」「(R)」（NFKC 之后全角括号已是半角）
    name = re.sub(r"(?:/?mm|/?毫米)$", "", name, flags=re.IGNORECASE)
    name = re.sub(r"[Rr]$", "", name)                          # 「半径R」「曲率半径R」
    return name in _RADIUS_HEADERS


def _header_cell(compact: str, cols: dict[str, int], c: int) -> None:
    """把一格表头文字归到逻辑列名上（已去空白）。先到先得，不覆盖。"""
    def put(name: str) -> None:
        cols.setdefault(name, c)

    if compact == "序号":
        put("seq")
    elif compact == "标识":                 # 委外单的「标识」：编号优先取它（2026-10-16 比对组，`table_rows._line`）
        put("mark")
    elif compact.endswith("编号"):          # 「编号」/「玻璃编号」
        put("glass_no")
    elif compact in _POSITION_HEADERS:       # 客户报价单的「位置」（「GS-03/MQ4-04」）就是编号，照原样抄（2026-10-19 比对组组5，
        put("glass_no_alt")                 # 员工合同编号列写的正是它）；表上另有「编号」列时让它
    elif compact in ("配置", "玻璃配置", "产品配置"):   # 一行一个配置的表（报价单）；「规格」不算：订货明细上它是压在高度宽度上面的合并表头
        put("config")
    elif _is_radius_header(compact):        # 「半径」「弯钢半径」（2026-11-09 武清员工尺寸表）「弯钢半径(mm)」；圆角半径不算
        put("radius")
    elif (m := _NUMBERED_SIDE_RE.match(compact)):   # 「宽1（mm）」「高2」：见 `_NUMBERED_SIDE_RE`
        base = "height_mm" if m.group(1) == "高" else "width_mm"
        if base in cols:
            cols.setdefault(f"{base}+{c}", c)
        else:
            put(base)
    elif compact.startswith("高度") or _HEIGHT_RE.match(compact):
        put("height_mm")
    elif compact.startswith("宽度") or _WIDTH_RE.match(compact):
        put("width_mm")
    elif compact.startswith(("数量", "片数", "块数", "件数")):   # 「数 量/片」「数量（块）」；委外单写「片数」
        put("qty")
    elif compact.startswith(("面积", "平方米", "平方数", "平方")):   # 报价单写「平方数/㎡」
        put("total_area_m2")
    elif compact.startswith(("客户价", "客户单价")):
        # 报价单上「合同单价」「客户价格」两列并排：单价取合同单价那一列（2026-10-19 用户拍板 5A），这一列不收
        return
    elif compact.startswith(("实际价", "实际单价")):
        # 下单汇总上「合同价」「实际价」两列并排（2026-11-01 比对组组10）：员工合同的单价是合同价那一列；
        # 表上没有合同价 / 单价那一列时才用它
        put("unit_price_alt")
    elif compact.startswith(("单价", "合同单价", "合同价")):
        put("unit_price")
    elif compact.startswith("金额"):
        put("amount")
    elif compact.startswith("备注"):
        put("remark")


def _header_role(text: str) -> str:
    cols: dict[str, int] = {}
    _header_cell(text, cols, 0)
    return next(iter(cols), "")


def _piece_header(line: list[dict]) -> tuple[dict[str, int], list[float], list[tuple[float, float]]] | None:
    """这一行像不像逐片明细的表头。像就回 (逻辑列名 → 第几格, 每一格的中线 x, 每一格的左右)，不像回 None。"""
    cells: list[tuple[str, float, float]] = []
    i = 0
    while i < len(line):
        text = re.sub(r"\s+", "", line[i]["text"])
        left, right, end = line[i]["l"], line[i]["r"], i
        if not _header_role(text):
            joined = text
            for k in (i + 1, i + 2):
                if k >= len(line) or line[k]["l"] - line[k - 1]["r"] > _MERGE_GAP * line[k]["h"]:
                    break
                joined += re.sub(r"\s+", "", line[k]["text"])
                if _header_role(joined):
                    text, right, end = joined, line[k]["r"], k
                    break
        cells.append((text, left, right))
        i = end + 1
    cols: dict[str, int] = {}
    for k, (text, _l, _r) in enumerate(cells):
        _header_cell(text, cols, k)
    if not {"width_mm", "height_mm", "qty"} <= set(cols) or not {"glass_no", "glass_no_alt"} & set(cols):
        return None
    return cols, [(l + r) / 2 for _t, l, r in cells], [(l, r) for _t, l, r in cells]


def _looks_like_piece_list(grab: dict) -> bool:
    """第 1 页是不是一张逐片明细表（认法见上面那一段）。"""
    lines = _piece_lines(_piece_runs(grab.get("chars") or []))
    for idx, line in enumerate(lines):
        head = _piece_header(line)
        if head is None:
            continue
        cols, centers, spans = head
        want = {cols["width_mm"], cols["height_mm"], cols["qty"]}
        below = lines[idx + 1:]
        rows: list[list[dict]] = []
        for row in below:
            hit = set()
            for run in row:
                if not _PLAIN_NUM_RE.match(re.sub(r"\s+", "", run["text"])):
                    continue
                x = (run["l"] + run["r"]) / 2
                col = min(range(len(centers)), key=lambda k: abs(centers[k] - x))
                if col in want:
                    hit.add(col)
            if len(hit) >= 2:
                rows.append(row)
        if (len(rows) >= _PIECE_ROWS_MIN and len(rows) >= _PIECE_ROWS_SHARE * (len(lines) - 1)
                and _vectors_are_the_table(grab, line, rows, sorted(cols.values()), spans)):
            return True
    return False


def _vectors_are_the_table(grab: dict, header: list[dict], rows: list[list[dict]],
                           mapped: list[int], spans: list[tuple[float, float]]) -> bool:
    """认法第 5 条（2026-11-09 第二轮）：第 1 页的路径分段至少 `_PIECE_VECTOR_SHARE` 落在这张表里。

    表的范围：表头里认出列名的最左一格到最右一格（左右各外扩一格宽，收得进合并格溢出来的配置），这片横向范围里表头与
    写着数的那几行的字（`header` / `rows`）圈出一片；再并上压着这片字、又不比它大出 `_PIECE_FRAME_GROW` 倍的路径
    （表格线、每一格的框；图框、整张图的外框不并）。路径先裁到页面上（跨页的合并格画到了纸外），整个在纸外的不算；
    按裁过的外框中心算在不在表里。没量成路径（对象太多）照图纸说。"""
    paths = grab.get("paths")
    if paths is None:
        return False
    width, height = grab.get("size") or (0.0, 0.0)
    shown: list[tuple[tuple[float, float, float, float], int]] = []
    for l, b, r, t, segs in paths:
        box = (max(0.0, l), max(0.0, b), min(width, r), min(height, t))
        if box[0] <= box[2] and box[1] <= box[3]:
            shown.append((box, int(segs)))
    total = sum(s for _box, s in shown)
    if total <= 0:
        return True                    # 纸上一条路径都没有：没有别的东西跟这张表抢
    if not mapped:
        return False
    head_l, head_r = spans[mapped[0]][0], spans[mapped[-1]][1]
    pitch = max(0.0, head_r - head_l) / max(1, mapped[-1] - mapped[0] + 1)
    lo, hi = head_l - pitch, head_r + pitch
    runs = [run for line in [header] + rows for run in line if lo <= (run["l"] + run["r"]) / 2 <= hi]
    if not runs:
        return False
    region = [min(run["l"] for run in runs), min(run["cy"] - run["h"] / 2 for run in runs),
              max(run["r"] for run in runs), max(run["cy"] + run["h"] / 2 for run in runs)]
    area = max(1e-6, (region[2] - region[0]) * (region[3] - region[1]))
    words = tuple(region)
    for (l, b, r, t), _s in shown:
        if r < words[0] or l > words[2] or t < words[1] or b > words[3]:
            continue                   # 不压着表里那片字
        if (r - l) * (t - b) > _PIECE_FRAME_GROW * area:
            continue                   # 图框、整张图的外框：并进来就把整页圈进了表
        region = [min(region[0], l), min(region[1], b), max(region[2], r), max(region[3], t)]
    pad = max(run["h"] for run in header) / 2
    inside = sum(s for (l, b, r, t), s in shown
                 if region[0] - pad <= (l + r) / 2 <= region[2] + pad
                 and region[1] - pad <= (b + t) / 2 <= region[3] + pad)
    return inside >= _PIECE_VECTOR_SHARE * total


def _head(p: Path, n: int) -> bytes | None:
    try:
        with open(p, "rb") as f:
            return f.read(n)
    except OSError:
        return None


def _looks_like_html(head: bytes) -> bool:
    if head.startswith(b"\xef\xbb\xbf"):
        head = head[3:]
    lowered = head.lstrip()[:32].lower()
    return lowered.startswith((b"<html", b"<!doctype", b"<?xml", b"<table"))


def dwg_version(path: str | Path) -> str:
    """DWG 版本号字串（如 AC1032）；非 DWG 返回空串。"""
    try:
        with open(path, "rb") as f:
            head = f.read(6)
    except OSError:
        return ""
    if head.startswith(_DWG_MAGIC_PREFIX):
        return head.decode("ascii", errors="replace")
    return ""
