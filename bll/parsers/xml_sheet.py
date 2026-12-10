"""Excel 2003 XML 表格（「XML 电子表格 2003」，老 Excel 与一些 ERP「另存为 XML」出来的那种）读成格子（2026-10-25）。

长这样：`<?xml version="1.0"?><Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" ...>
<Worksheet ss:Name="Sheet1"><Table><Row><Cell><Data ss:Type="String">编号</Data></Cell>…`。
xlrd / openpyxl 都不认它；原先按内容判成「文本」，交给模型的是一整篇 XML 标记。
这里按工作表读成 [(表名, 格子)]：`ss:Index` 跳过的空行 / 空格补上，`ss:MergeAcross` 补空格；格子里的值
**原样**（数字就是文件里写的那串字，日期 `2026-10-27T00:00:00.000` 写成 `2026/10/27`）。
判档在 `bll/formats/sniff.py`（kind `xml_sheet`）。只读、零 Qt、标准库 ElementTree，不抛。
"""

from __future__ import annotations

from pathlib import Path

NS = "urn:schemas-microsoft-com:office:spreadsheet"
_WS = "{%s}Worksheet" % NS
_TABLE = "{%s}Table" % NS
_ROW = "{%s}Row" % NS
_CELL = "{%s}Cell" % NS
_DATA = "{%s}Data" % NS
_NAME = "{%s}Name" % NS
_INDEX = "{%s}Index" % NS
_MERGE = "{%s}MergeAcross" % NS
_TYPE = "{%s}Type" % NS
#: 一张表最多补多少空行 / 空列（防一份写着 Index="1000000" 的坏文件把内存吃光）
_MAX_ROWS = 100000
_MAX_COLS = 1000


def looks_like_xml_sheet(head: str) -> bool:
    """开头这段字是不是 Excel 2003 XML 表格（判档用）。"""
    lowered = head.lstrip()[:512].lower()
    if not lowered.startswith("<?xml") and not lowered.startswith("<workbook"):
        return False
    return NS in head[:4096] or "<workbook" in lowered


def read_xml_sheets(path: str | Path) -> list[tuple[str, list[list[str]]]]:
    """读一份 XML 表格 → [(工作表名, [行][格])]。读不出返回 []，不抛。"""
    import xml.etree.ElementTree as ET

    try:
        tree = ET.parse(str(path))
    except Exception as exc:  # noqa: BLE001 - 坏 XML
        import sys

        print(f"[xml_sheet] 读不了 {path}: {exc!r}", file=sys.stderr, flush=True)
        return []
    root = tree.getroot()
    out: list[tuple[str, list[list[str]]]] = []
    for i, ws in enumerate(root.iter(_WS), start=1):
        name = ws.get(_NAME) or f"Sheet{i}"
        table = ws.find(_TABLE)
        rows: list[list[str]] = []
        if table is not None:
            for row in table.iter(_ROW):
                want = _index(row.get(_INDEX), len(rows) + 1)
                while len(rows) < want - 1 and len(rows) < _MAX_ROWS:
                    rows.append([])
                cells: list[str] = []
                for cell in row.iter(_CELL):
                    at = _index(cell.get(_INDEX), len(cells) + 1)
                    while len(cells) < at - 1 and len(cells) < _MAX_COLS:
                        cells.append("")
                    data = cell.find(_DATA)
                    cells.append(_value(data))
                    merge = _index(cell.get(_MERGE), 0)
                    for _ in range(min(merge, _MAX_COLS)):
                        cells.append("")
                rows.append(cells)
                if len(rows) >= _MAX_ROWS:
                    break
        out.append((name, rows))
    return out


def _index(raw, default: int) -> int:
    try:
        return int(str(raw).strip()) if raw not in (None, "") else default
    except ValueError:
        return default


def _value(data) -> str:
    if data is None:
        return ""
    text = "".join(data.itertext()).strip()
    if (data.get(_TYPE) or "") == "DateTime" and "T" in text:
        day, _t, clock = text.partition("T")
        day = day.replace("-", "/")
        clock = clock.split(".")[0]
        return day if clock in ("", "00:00:00") else f"{day} {clock[:5]}"
    return text
