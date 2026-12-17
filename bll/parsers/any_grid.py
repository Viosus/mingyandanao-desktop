"""任何一份单据摆成格子，再写成一份临时工作簿（2026-12-12）。

由来
----
用户：「已制合同的读取读不了 word 文档，我怀疑压缩包等等也不能读。以及确认一下是否任何模板的合同都能读取，而不是只能读几种。」
合同读法（`bll/rules/contract_diff.read_contract`）读的是工作簿格子：`xls_contract.parse_contract`、`piece_table`、按位置 / 按表头
的补读，全都只认 xlrd 打得开的 .xls / .xlsx。Word、RTF、网页表格改名的假 Excel、Excel 2003 XML、CSV 原先一律在
`xlrd.open_workbook` 那一句抛错，交回「读不出来（出了意外错误），只能比 Excel 合同……」。

这里把它们摆成同样的格子，交给 `book_of` 摆成一份临时工作簿（调用方存成 .xlsx），合同读法照读：
- Word（.docx）：正文按文档先后，一段一行（字在第一格），表格照行照格摆。**合并的格子只在左上角那一格写字**：python-docx 给
  合并格的每一格同一个 `w:tc`，照摆的话大合同「合计—(人民币)：RMB …」那一整句摆七遍、「备注」那一整栏摆十几遍；
- 老版 Word（.doc / .wps）：`doc_io.read_doc` 的 blocks，同样摆法（没有合并信息，合并格只有第一格有字）；
- RTF：一行一行，制表符分格；
- 网页表格改名的假 Excel、Excel 2003 XML、CSV，以及 xlrd 打不开的 .xlsx：`table_read.read_grids`；纯文本一行一格。

`book_of` 摆的时候纯数字的格子写成数（合同读法里定金、价档、合计认的是数字格）；「007」这种前面带 0 的、带千分位的照字留着
（`piece_table` 自己认文字格里的数）。Excel 不收的控制字符去掉，一格最多 32767 个字。

纯 bll、零 Qt、零模型，只写调用方给的那一个文件。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import List

#: 运行时会算的类型别名写 typing 的（Win7 那套是 Python 3.8，`list[list[str]]` 在那上面抛 TypeError）
Grid = List[List[str]]

#: 写成数的格子：整数部分不以 0 开头（「0.5」「0」除外）、不超过 15 位（再长 Excel 存不准，银行账号、税号照字留着）
_NUMBER_RE = re.compile(r"-?(?:0|[1-9]\d{0,14})(?:\.\d{1,10})?")
#: Excel 工作表名不收的字
_BAD_TITLE_RE = re.compile(r"[\[\]:*?/\\]")
#: 一格最多几个字（Excel 的上限）
_CELL_MAX = 32767
#: 按 sniff 的档摆成格子的那几种
GRID_KINDS = ("sheet", "csv", "xls_html", "xml_sheet", "docx", "doc", "rtf", "text")


def _log(msg: str) -> None:
    print(f"[any_grid] {msg}", file=sys.stderr, flush=True)


def grids_of(path, kind: str = "") -> tuple[list[tuple[str, Grid]], str]:
    """一份文件 → ([(表名, 格子)], 读不出时那一句原因)。`kind` 是 `formats.sniff` 判出来的档，不给就现判。永不抛。"""
    p = Path(str(path))
    got = None
    if not kind:
        from bll.formats.sniff import sniff

        got = sniff(p)
        kind = got.kind
    try:
        if kind == "docx":
            return _nonempty([("正文", _docx_grid(p))], p)
        if kind == "doc":
            return _doc_sheets(p)
        if kind == "rtf":
            from bll.parsers.rtf_io import read_rtf

            text, flags = read_rtf(p)
            if not text.strip():
                return [], f"「{p.name}」读不出来（{'；'.join(flags) or '没有字'}）。"
            return _nonempty([("正文", _text_rows(text))], p)
        if kind == "text":
            return _nonempty([("正文", _text_rows(p.read_text(encoding="utf-8-sig", errors="replace")))], p)
        if kind in ("sheet", "csv", "xls_html", "xml_sheet"):
            from bll.check.table_read import read_grids
            from bll.formats.sniff import sheet_format, sniff

            fmt = sheet_format(p, got if got is not None else sniff(p))
            sheets = [(str(t[0] or ""), [[_s(c) for c in row] for row in t[1]]) for t in read_grids(p, fmt=fmt)]
            return _nonempty(sheets, p)
    except Exception as exc:  # noqa: BLE001 - 读不出就说读不出，细节进日志（铁律 6）
        from bll import errtext

        _log(f"读不了 {p.name}: {exc!r}")
        return [], f"「{p.name}」读不出来（{errtext.said(exc)}）。"
    return [], ""


def _s(value) -> str:
    return "" if value is None else str(value).strip()


def _nonempty(sheets, p: Path) -> tuple[list[tuple[str, Grid]], str]:
    kept = [(name, grid) for name, grid in sheets if any(any(c for c in row) for row in grid)]
    return (kept, "") if kept else ([], f"「{p.name}」里没读出字。")


def _text_rows(text: str) -> Grid:
    return [[c.strip() for c in line.split("\t")] for line in str(text or "").splitlines() if line.strip()]


def _docx_grid(p: Path) -> Grid:
    """.docx 正文按文档先后：一段一行，表格照行照格（合并格只在左上角那一格写字）。"""
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = Document(str(p))
    rows: Grid = []
    for child in document.element.body.iterchildren():
        tag = str(child.tag).rsplit("}", 1)[-1]
        if tag == "p":
            text = Paragraph(child, document).text.strip()
            if text:
                rows.append([text])
        elif tag == "tbl":
            rows.extend(_table_rows(Table(child, document)))
    return rows


def _table_rows(table) -> Grid:
    """一张 Word 表照行照格；同一个 `w:tc`（合并格）第二次出现写空。攥着见过的元素，`id` 不会被别的元素复用。"""
    seen: dict[int, object] = {}
    out: Grid = []
    for row in table.rows:
        cells: list[str] = []
        for cell in row.cells:
            tc = cell._tc
            if id(tc) in seen:
                cells.append("")
                continue
            seen[id(tc)] = tc
            cells.append(cell.text.strip())
        out.append(cells)
    return out


def _doc_sheets(p: Path) -> tuple[list[tuple[str, Grid]], str]:
    from bll.parsers.doc_io import read_doc

    got = read_doc(p)
    if not got.ok:
        return [], f"「{p.name}」{got.note.rstrip('。')}。" if got.note else f"「{p.name}」里没读出字。"
    rows: Grid = []
    for kind, block in got.blocks:
        if kind == "p":
            rows.append([str(block)])
        else:
            rows.extend([[_s(c) for c in r] for r in block])
    return _nonempty([("正文", rows)], p)


def _value(text: str):
    """写进格子的值：纯数字写成数，别的照字（去掉 Excel 不收的控制字符）。"""
    s = text.strip()
    if _NUMBER_RE.fullmatch(s):
        number = float(s)
        return int(number) if "." not in s else number
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

    return ILLEGAL_CHARACTERS_RE.sub("", text)[:_CELL_MAX]


def _title(name: str, n: int, used: set) -> str:
    base = _BAD_TITLE_RE.sub("_", str(name or "").strip())[:28] or f"表{n}"
    title, k = base, 2
    while title.casefold() in used:
        title = f"{base[:26]}_{k}"
        k += 1
    used.add(title.casefold())
    return title


def book_of(sheets):
    """[(表名, 格子)] 摆成一个 openpyxl 工作簿（一张表一张工作表，不存盘）。Word 大合同导出时照它记读法
    （`own_reading.laid_out`，读回那一头 `contract_diff.as_workbook` 同一个摆法，2026-12-16）。"""
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    used: set = set()
    for n, (name, grid) in enumerate(sheets or [], start=1):
        ws = wb.create_sheet(_title(name, n, used))
        for r, row in enumerate(grid or [], start=1):
            for c, value in enumerate(row or [], start=1):
                text = _s(value)
                if text:
                    ws.cell(row=r, column=c, value=_value(text))
    if not wb.sheetnames:
        wb.create_sheet("正文")
    return wb
