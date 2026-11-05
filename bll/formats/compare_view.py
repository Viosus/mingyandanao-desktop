"""原件与产物对照：一边要摆的东西怎么读（2026-10-27 网页版第 5 期，从 `ui/widgets/compare_dialog.py` 挪过来）。

电脑版对照窗与网页版「对照」同一份读法：PDF / 图片交回路径（各自的预览窗去渲）、Excel / CSV 读成一张只读表
（产物 xlsx 带合并格）、Word / txt 读成文字、别的说一句为什么摆不出来。只读、不抛、零 Qt。
"""
from __future__ import annotations

from pathlib import Path

#: 只读表最多摆多少行 / 多少列（再多照实写「前 N 行 / 共 M 行」）
MAX_ROWS = 2000
MAX_COLS = 100
#: 只读文字最多摆多少字
MAX_CHARS = 200_000


def cut_note(shown: int, total: int) -> str:
    """一张表只摆了前几行时表下面那一句（数据：「前 N 行 / 共 M 行」）；没截就是空串。
    电脑版对照窗与网页版「对照」同一句（2026-11-05 从 `ui/widgets/compare_dialog.py` 挪过来）。"""
    shown, total = int(shown or 0), int(total or 0)
    return f"前 {shown} 行 / 共 {total} 行" if total > shown else ""


def _read_text_file(path: Path) -> str:
    data = path.read_bytes()[: MAX_CHARS * 4]
    for enc in ("utf-8-sig", "gbk"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


def _xlsx_grid(path: Path) -> dict:
    """产物 xlsx 的第一张工作表：格子 + 合并区（左上那一格放值，其余空着；`spans` 交给表 `setSpan`）。"""
    import io

    from openpyxl import load_workbook

    src = str(path)
    if path.suffix.lower() not in (".xlsx", ".xlsm"):
        src = io.BytesIO(path.read_bytes())
    book = load_workbook(src, data_only=True)
    try:
        ws = book.worksheets[0]
        n_rows, n_cols = int(ws.max_row or 0), int(ws.max_column or 0)
        rows = min(n_rows, MAX_ROWS)
        cols = min(n_cols, MAX_COLS)
        from bll.numfmt import cell_text

        grid = [["" if v is None else cell_text(v) for v in line]
                for line in ws.iter_rows(min_row=1, max_row=rows, max_col=cols, values_only=True)] if rows else []
        spans = []
        for rng in ws.merged_cells.ranges:
            r0, c0, r1, c1 = rng.min_row - 1, rng.min_col - 1, rng.max_row - 1, rng.max_col - 1
            if r0 >= rows or c0 >= cols:
                continue
            r1, c1 = min(r1, rows - 1), min(c1, cols - 1)
            if r1 > r0 or c1 > c0:
                spans.append((r0, c0, r1 - r0 + 1, c1 - c0 + 1))
        return {"grid": grid, "spans": spans, "rows": n_rows, "cols": n_cols, "sheet": ws.title}
    finally:
        try:
            book.close()
        except Exception:  # noqa: BLE001
            pass


def _sheet_grid(path: Path, fmt: str) -> dict:
    """原件的表（xls / xlsx / csv）：第一张工作表的格子。"""
    from bll.check.table_read import read_grids

    got = read_grids(path, max_rows=MAX_ROWS, max_cols=MAX_COLS, fmt=fmt)
    if not got:
        return {}
    sheet, grid, n_rows, n_cols = got[0]
    return {"grid": grid, "spans": [], "rows": n_rows, "cols": n_cols, "sheet": sheet}


def read_side(path: str, *, merges: bool = False) -> tuple[str, object]:
    """读一边要摆的东西。回 (kind, payload)：
    - ("pdf", 路径) / ("image", 路径)
    - ("table", {grid, spans, rows, cols, sheet})
    - ("text", 文字)
    - ("none", 为什么摆不出来)
    不抛。`merges=True`：xlsx 带上合并区（产物那一边）。"""
    p = Path(str(path or ""))
    if not p.is_file():
        return "none", f"文件已经不在了：{p.name or path}"
    try:
        from bll.formats.sniff import sheet_format, sniff

        got = sniff(p)
        kind = got.kind
        if got.is_pdf:
            return "pdf", str(p)
        if kind == "image":
            return "image", str(p)
        if kind in ("sheet", "csv"):
            fmt = sheet_format(p, got)
            table = _xlsx_grid(p) if (merges and fmt == "xlsx") else _sheet_grid(p, fmt)
            if not table:
                return "none", f"读不出 {p.name} 的表格内容。"
            return "table", table
        if kind == "docx":
            from bll.parsers.docx_io import docx_full_text

            return "text", docx_full_text(p)[:MAX_CHARS]
        if kind == "text":
            return "text", _read_text_file(p)[:MAX_CHARS]
        return "none", f"{p.name} 是{got.zh}，这里摆不出来。"
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话（铁律 6）
        import sys

        print(f"[compare] 读 {p.name} 出错：{exc!r}", file=sys.stderr, flush=True)
        return "none", f"读 {p.name} 的时候出错了。"
