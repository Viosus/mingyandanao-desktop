"""网页表格（不少 ERP 的「导出 Excel」其实是 HTML 表格改名成 .xls）读成格子（2026-10-25 从 `bll/excel/session.py` 搬来）。

判档在 `bll/formats/sniff.py`（kind `xls_html`：开头是网页标记、里面有 `<table`）。这里只负责把 `<table>` 抽成
[表][行][格文字]：colspan 补空格、`<br>` 当换行、字符实体还原。编码按网页自己声明的 charset 解，没声明的按
utf-8 / gb18030 试（ERP 导出常是 gb2312）。Excel 页「转成 xlsx」、核对框、整理页与明言AI 读文件都走这一份。
零 Qt、标准库 `html.parser`，不抛。
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path


def decode_html(data: bytes) -> str:
    """按声明的 charset 解码；ERP 导出常是 gb2312 / gbk，兜底 gb18030（铁律 7 中文编码坑）。"""
    m = re.search(rb'charset=["\']?\s*([\w-]+)', data[:4096], re.I)
    if m:
        try:
            return data.decode(m.group(1).decode("ascii", "ignore"), "replace")
        except (LookupError, UnicodeDecodeError):
            pass
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("gb18030", "replace")


class HtmlTables(HTMLParser):
    """把 HTML 里的 <table> 抽成 [表][行][格文本]；colspan 按补空格处理，<br> 记为换行。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self._rows: list | None = None
        self._row: list | None = None
        self._cell: list | None = None
        self._colspan = 1

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t == "table":
            self._rows = []
        elif t == "tr" and self._rows is not None:
            self._row = []
        elif t in ("td", "th") and self._row is not None:
            self._cell = []
            span = dict(attrs).get("colspan")
            self._colspan = int(span) if span and span.isdigit() else 1
        elif t == "br" and self._cell is not None:
            self._cell.append("\n")

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in ("td", "th") and self._cell is not None:
            self._row.append("".join(self._cell).strip())
            for _ in range(self._colspan - 1):
                self._row.append("")
            self._cell = None
        elif t == "tr" and self._row is not None:
            self._rows.append(self._row)
            self._row = None
        elif t == "table" and self._rows is not None:
            if any(self._rows):
                self.tables.append(self._rows)
            self._rows = None


def html_tables(text: str) -> list[list[list[str]]]:
    """一段网页 → 里面的几张表。没有表返回 []。"""
    parser = HtmlTables()
    parser.feed(text)
    parser.close()
    return parser.tables


def read_html_tables(path: str | Path) -> list[list[list[str]]]:
    """读一份网页表格文件 → [表][行][格]。打不开、没有表都返回 []，不抛。"""
    try:
        data = Path(str(path)).read_bytes()
    except OSError:
        return []
    try:
        return html_tables(decode_html(data))
    except Exception as exc:  # noqa: BLE001 - 坏网页
        import sys

        print(f"[html_table] 读不了 {path}: {exc!r}", file=sys.stderr, flush=True)
        return []
