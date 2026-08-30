"""文件格式识别与解析分发：按魔数 + 扩展名判格式，给导入链路选解析器。

识别的是**格式**不是语义（料单还是合同由调用方按内容/文件名决定）；
判不出来如实返回 "unknown"，不猜（铁律 3）。
PDF 的文字版/扫描版区分：首页有可提取文字即 text，否则 scan（扫描版走视觉通道）。
"""

from __future__ import annotations

from pathlib import Path

# DWG 版本魔数（AC1032=2018族, AC1027=2013族, AC1024=2010, AC1021=2007, AC1018=2004, AC1015=2000）
_DWG_MAGIC_PREFIX = b"AC10"
_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ZIP_MAGIC = b"PK\x03\x04"
_PDF_MAGIC = b"%PDF"
_JPEG_MAGIC = b"\xff\xd8\xff"
_PNG_MAGIC = b"\x89PNG"


def detect_format(path: str | Path) -> str:
    """返回格式标识：xls / xlsx / docx / pdf_text / pdf_scan / dwg / image /
    xls_html / unknown。"""
    p = Path(path)
    try:
        with open(p, "rb") as f:
            head = f.read(64)
    except OSError:
        return "unknown"

    if head.startswith(_OLE2_MAGIC):
        # OLE2 复合文档：老 xls / 老 doc / wps。按扩展名细分，判不出算 unknown
        ext = p.suffix.lower()
        if ext == ".xls":
            return "xls"
        if ext == ".doc":
            return "doc"
        return "unknown"
    if head.startswith(_ZIP_MAGIC):
        ext = p.suffix.lower()
        # .xlsm（带宏的表）与「内容其实是 xlsx 的假 .xls」都按 xlsx 解析
        # （2026-08-30 实测：xlrd 1.2.0 与我们的解析器都读得了这两种，
        # 原先只认 .xlsx 扩展名，白白把能读的文件判成 unknown 只登记档案）。
        # 宏本身不执行——我们只读单元格值，openpyxl/xlrd 都不会跑 VBA。
        if ext in (".xlsx", ".xlsm", ".xls"):
            return "xlsx"
        if ext == ".docx":
            return "docx"
        return "unknown"
    if _looks_like_html(head):
        # 网页伪装的「假 Excel」：不少 ERP 的「导出 Excel」其实是 HTML 表格改名 .xls。
        # 单独给个标识，让导入链路能说人话（在 Excel 里另存为真 .xlsx 再来）。
        if p.suffix.lower() in (".xls", ".xlsx"):
            return "xls_html"
        return "unknown"
    if head.startswith(_PDF_MAGIC):
        return "pdf_text" if _pdf_has_text(p) else "pdf_scan"
    if head.startswith(_DWG_MAGIC_PREFIX):
        return "dwg"
    if head.startswith(_JPEG_MAGIC) or head.startswith(_PNG_MAGIC):
        return "image"
    return "unknown"


def _looks_like_html(head: bytes) -> bool:
    lowered = head.lstrip()[:32].lower()
    return lowered.startswith((b"<html", b"<!doctype", b"<?xml", b"<table"))


def _pdf_has_text(path: Path) -> bool:
    """首页能提出文字即视为文字版 PDF；打不开/空页按扫描版处理（走视觉通道兜底）。"""
    try:
        import pdfplumber

        with pdfplumber.open(str(path)) as pdf:
            if not pdf.pages:
                return False
            text = pdf.pages[0].extract_text() or ""
            return bool(text.strip())
    except Exception:  # noqa: BLE001 - 损坏 PDF 走扫描/视觉兜底，不在识别层抛
        return False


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
