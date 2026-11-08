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
- 其余（pdf_text / pdf_scan / pdf_vector / pdf_scan_marked / docx / doc / csv / text / image /
  xls_html / unknown）原名照用。

**这份换名只此一处**（`legacy_kind`）：对话卡片 `ui/widgets/file_drop.sniff_fmt` 与核对框
`bll/check/from_files.read_into` 原先各抄了一份，现在都调这里。
魔数常量（`_OLE2_MAGIC` 那几个）与 `dwg_version` 留在本模块：`sniff`、`dwg/service`、`dxf_reader`
与测试都从这里取。
"""

from __future__ import annotations

import re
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
    """矢量 PDF 的第 1 页是不是生产任务单 / 加工承揽合同。读不了就当不是（保守：照图纸说）。

    **只用 pdfium 抽第 1 页文字**（几毫秒到几十毫秒），绝不在这里开 pdfplumber——
    真实矢量图纸上它有 89 秒的记录。判据同两个解析器认单据的抬头：
    任务单 = 「生产任务单」+ JX 任务单号；合同 = 同 `pdf_contract.is_contract_pdf`。
    """
    try:
        import pypdfium2 as pdfium

        from bll import pdfium_guard

        # 开、抽第 1 页、关是锁里的一段（bll/pdfium_guard；对话页放文件判档在界面线程上走到这里）
        with pdfium_guard.held():
            doc = pdfium.PdfDocument(str(p))
            try:
                if len(doc) < 1:
                    return False
                page = doc[0]
                textpage = page.get_textpage()
                try:
                    text = textpage.get_text_range() or ""
                finally:
                    textpage.close()
                    page.close()
            finally:
                pdfium_guard.close_quietly(doc)
    except Exception:  # noqa: BLE001 - 读不出就照图纸说，别让识别层抛
        return False
    text = re.sub(r"\s+", "", text)
    if "生产任务单" in text and _TASK_NO_RE.search(text):
        return True
    if "加工承揽合同" in text:
        return True
    return "合同号" in text and "供方" in text and "需方" in text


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
