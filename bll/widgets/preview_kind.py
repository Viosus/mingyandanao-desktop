"""应用内预览：一份本机文件该怎么预览、看字那一种读出什么（2026-12-07 用户第 9 条：「整理功能里面需要有文件预览」）。

判据只此一份：电脑版整理页框里的文件（`activity/file_preview.py`）与网页版整理页的预览都按它分。**看内容不看后缀**
（`bll/formats/sniff`，云端取回的文件按对象键命名、多半没有原后缀）：

- `pdf`：PDF（文字版、扫描件、矢量图纸都算），pdfium 渲页预览；
- `image`：图片；
- `sheet`：表格（xls / xlsx / csv / 网页表格改名的假 Excel / Excel 2003 XML），只读格子；
- `word`：Word、老版 Word、RTF、文本，看字；
- `cad`：DWG / DXF，交给 CAD 程序；
- `other`：别的（压缩包、PowerPoint、认不出的），交给电脑上的程序。

纯 bll、零 Qt；读文件的几个函数只碰文件不碰控件（电脑版在工作线程上调、网页版在接口里调），读不了给空串、不抛。
"""

from __future__ import annotations

from pathlib import Path

PDF, IMAGE, SHEET, WORD, CAD, OTHER = "pdf", "image", "sheet", "word", "cad", "other"

_BY_SNIFF = {
    "pdf_text": PDF, "pdf_vector": PDF, "pdf_scan": PDF, "pdf_scan_marked": PDF,
    "image": IMAGE,
    "sheet": SHEET, "csv": SHEET, "xls_html": SHEET, "xml_sheet": SHEET,
    "docx": WORD, "doc": WORD, "rtf": WORD, "text": WORD,
    "drawing": CAD,
}

#: 看字那一种最多摆多少字（再长的照样能用电脑上的程序打开看全）
MAX_TEXT_CHARS = 200_000


def kind_of(path) -> str:
    """这份文件按哪一种预览（见文件头）。判不出 / 读不了一律 `other`。"""
    from bll.formats.sniff import sniff

    try:
        return _BY_SNIFF.get(sniff(path).kind, OTHER)
    except Exception:  # noqa: BLE001 - 判不出就交给电脑上的程序
        return OTHER


def text_of(path) -> str:
    """看字那一种（Word / 老版 Word / RTF / 文本）的全文；读不出给空串（预览那一步如实说、改用电脑上的程序打开）。"""
    from bll.formats.sniff import sniff

    p = Path(str(path))
    try:
        kind = sniff(p).kind
        if kind == "docx":
            from bll.widgets.viewer_text import docx_text_or_empty

            text = docx_text_or_empty(p)
        elif kind == "doc":
            from bll.parsers.doc_io import doc_full_text

            text = doc_full_text(p)
        elif kind == "rtf":
            from bll.parsers.rtf_io import read_rtf

            text = read_rtf(p)[0]
        elif kind == "text":
            raw = p.read_bytes()[: MAX_TEXT_CHARS * 4]
            text = ""
            for enc in ("utf-8-sig", "gb18030"):
                try:
                    text = raw.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
        else:
            text = ""
    except Exception:  # noqa: BLE001 - 读不了如实说
        return ""
    text = str(text or "")
    return text[:MAX_TEXT_CHARS]


def sheets_of(path, *, max_rows: int = 2000, max_cols: int = 60) -> list[tuple[str, list[list[str]]]]:
    """表格那一种的格子：[(工作表名, 格子)]，每张最多 `max_rows` 行 `max_cols` 列（只读预览，看个样子）。读不出给 []。"""
    from bll.check.table_read import read_grids
    from bll.formats.sniff import sheet_format, sniff

    try:
        got = sniff(path)
        fmt = sheet_format(path, got)
        grids = read_grids(path, max_rows=max_rows, max_cols=max_cols, fmt=fmt)
    except Exception:  # noqa: BLE001 - 读不出如实说
        return []
    return [(str(name or ""), [[str(c) for c in row] for row in cells]) for name, cells, *_rest in grids]
